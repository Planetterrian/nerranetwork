"""Where the xAI money goes, and a warning before it runs out (Dec 28 2026).

On Dec 28 the account stopped answering at 12:47 UTC with no warning, and the
shows that had not run yet were lost. December's top-ups were $1,550 while the
shows' committed credit files added up to about $400: the rest was spent by
work that records no cost (rehearsals, benches, probes, Mira's practice rooms,
the Producer inbox, the private Nerra Personal batch). Only xAI's own books see
every call, so this reads them through the Management API
(https://management-api.x.ai, docs.x.ai "Billing Management"):

- ``GET  /v1/billing/teams/{team}/prepaid/balance``: the balance and its
  changes (the month's top-ups);
- ``POST /v1/billing/teams/{team}/usage``: dollars per day, grouped by API key
  and by line item, for the last ``DAYS`` days.

It warns (a workflow warning and the operator webhook) when the balance plus
what the automatic top-ups may still add this month covers fewer than
``WARN_DAYS`` days of the last week's average spend. The monthly maximum is
not in the API: it is the repo variable ``XAI_MONTHLY_TOPUP_MAX_USD``, the
figure set in the console (Billing, API spend management). Unset, only the
balance counts.

Needs the secrets ``XAI_MANAGEMENT_KEY`` (console, Settings, Management keys)
and ``XAI_TEAM_ID``. Without them it prints how to add them and exits 0: no
model call, nothing spent, nothing written.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import sys
import urllib.error
import urllib.request
from typing import Optional

logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
logger = logging.getLogger(__name__)

BASE = "https://management-api.x.ai"
DAYS = 14
WARN_DAYS = 3.0
TOPUP_ORIGINS = ("TOPUP", "TOP_UP", "AUTO")


def _req(method: str, path: str, key: str, body: Optional[dict] = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{BASE}{path}", data=data, method=method, headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        "User-Agent": "nerra-xai-spend-report"})
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - fixed host
        return json.load(resp)


def _cents(obj) -> float:
    """A ``{"val": "<cents>"}`` field (or a bare value) in dollars."""
    if isinstance(obj, dict):
        obj = obj.get("val")
    try:
        return float(obj) / 100.0
    except (TypeError, ValueError):
        return 0.0


def balance_usd(payload: dict) -> float:
    """The prepaid balance. xAI writes credit as a negative amount (its own
    example invoice shows prepaidCredits "-4500"), so the size is the
    balance whichever sign it arrives with."""
    return abs(_cents(payload.get("total")))


def topups_this_month(payload: dict, today: dt.date) -> float:
    total = 0.0
    for change in payload.get("changes") or []:
        origin = str(change.get("changeOrigin") or "").upper()
        if not any(tag in origin for tag in TOPUP_ORIGINS):
            continue
        when = str(change.get("createTime") or "")[:7]
        if when == f"{today:%Y-%m}":
            total += abs(_cents(change.get("amount")))
    return round(total, 2)


def usage_by(key: str, team: str, group: str, start: dt.date, end: dt.date) -> "dict[str, list[float]]":
    """Dollars per day for each value of ``group`` (api_key_id, description, ...)."""
    body = {"analyticsRequest": {
        "timeRange": {"startTime": f"{start} 00:00:00", "endTime": f"{end} 00:00:00",
                      "timezone": "America/Vancouver"},
        "timeUnit": "TIME_UNIT_DAY",
        "values": [{"name": "usd", "aggregation": "AGGREGATION_SUM"}],
        "groupBy": [group],
        "filters": [],
    }}
    data = _req("POST", f"/v1/billing/teams/{team}/usage", key, body)
    if data.get("limitReached"):
        logger.warning("::warning::xAI usage read hit its limit; the %s breakdown may be partial", group)
    out: "dict[str, list[float]]" = {}
    for series in data.get("timeSeries") or []:
        labels = series.get("groupLabels") or series.get("group") or ["?"]
        name = " / ".join(str(x) for x in labels) if isinstance(labels, list) else str(labels)
        days = []
        for point in series.get("dataPoints") or []:
            values = point.get("values") or [0]
            try:
                days.append(float(values[0]))
            except (TypeError, ValueError, IndexError):
                days.append(0.0)
        out[name] = days
    return out


def days_left(balance: float, topup_room: Optional[float], daily: float) -> Optional[float]:
    if daily <= 0:
        return None
    return (balance + (topup_room or 0.0)) / daily


def _notify(text: str) -> None:
    hook = (os.environ.get("NOTIFICATION_WEBHOOK_URL") or "").strip()
    if not hook:
        return
    try:
        req = urllib.request.Request(hook, data=json.dumps({"text": text}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=15)  # noqa: S310 - operator's own webhook
    except Exception as exc:  # noqa: BLE001
        logger.warning("::warning::low-credit webhook failed: %s", exc)


def _summary(lines: "list[str]") -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    text = "\n".join(lines) + "\n"
    print(text)
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(text)


def main() -> int:
    key = (os.environ.get("XAI_MANAGEMENT_KEY") or "").strip()
    team = (os.environ.get("XAI_TEAM_ID") or "").strip()
    if not key or not team:
        logger.info("No XAI_MANAGEMENT_KEY / XAI_TEAM_ID secret: nothing read. Create a "
                    "management key in the xAI console (Settings, Management keys), add it "
                    "and the team id as repository secrets, and this report and the "
                    "low-credit warning start the next night.")
        return 0
    today = dt.datetime.now(dt.timezone.utc).date()
    start = today - dt.timedelta(days=DAYS)
    try:
        bal = _req("GET", f"/v1/billing/teams/{team}/prepaid/balance", key)
        by_key = usage_by(key, team, "api_key_id", start, today)
        by_item = usage_by(key, team, "description", start, today)
    except (urllib.error.URLError, ValueError) as exc:
        logger.warning("::warning::xAI Management API not read: %s", exc)
        return 0

    balance = balance_usd(bal)
    topped = topups_this_month(bal, today)
    cap_raw = (os.environ.get("XAI_MONTHLY_TOPUP_MAX_USD") or "").strip()
    try:
        cap = float(cap_raw) if cap_raw else None
    except ValueError:
        cap = None
    room = max(0.0, cap - topped) if cap is not None else None
    daily_totals = [sum(day) for day in zip(*by_key.values())] if by_key else []
    week = daily_totals[-7:]
    daily = sum(week) / len(week) if week else 0.0
    left = days_left(balance, room, daily)

    lines = [f"## xAI spend, last {DAYS} days (from xAI's own usage)", "",
             f"- Prepaid balance: ${balance:,.2f}",
             f"- Top-ups this month: ${topped:,.2f}"
             + (f" of the ${cap:,.0f} monthly maximum" if cap is not None else
                " (set XAI_MONTHLY_TOPUP_MAX_USD to the console's maximum to count what is left)"),
             f"- Average day, last 7: ${daily:,.2f}",
             f"- Days of credit left: {left:.1f}" if left is not None else "- Days of credit left: unknown",
             "", "### By API key", ""]
    for name, days in sorted(by_key.items(), key=lambda kv: -sum(kv[1])):
        lines.append(f"- {name}: ${sum(days):,.2f}")
    lines += ["", "### Largest line items", ""]
    for name, days in sorted(by_item.items(), key=lambda kv: -sum(kv[1]))[:20]:
        lines.append(f"- {name}: ${sum(days):,.2f}")
    _summary(lines)

    if left is not None and left < WARN_DAYS:
        msg = (f"xAI credit: about {left:.1f} days left at ${daily:,.2f} a day "
               f"(balance ${balance:,.2f}"
               + (f", ${room:,.2f} of automatic top-ups left this month" if room is not None else "")
               + "). The shows stop when it runs out. Buy credit or raise the monthly "
                 "maximum: console.x.ai, Billing, API spend management.")
        logger.warning("::warning::%s", msg)
        _notify(msg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
