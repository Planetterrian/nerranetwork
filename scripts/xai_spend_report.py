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

The repository is public and so is this log. The account also pays for work
that is not this repository's, so only the keys named in ``XAI_SPEND_OWN_KEYS``
(a comma-separated list of key names, default ``podcasts``) are printed by
name; every other key is summed into one line with no name and no key
fragment (Dec 30 2026: the first run printed both).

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
DEFAULT_OWN_KEYS = "podcasts"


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


def usage_series(key: str, team: str, groups: "list[str]", start: dt.date,
                 end: dt.date) -> "list[tuple[list[str], list[float]]]":
    """Dollars per day for each combination of ``groups`` (api_key_id,
    description, ...): ``[(labels, days)]``, one label per group."""
    body = {"analyticsRequest": {
        "timeRange": {"startTime": f"{start} 00:00:00", "endTime": f"{end} 00:00:00",
                      "timezone": "America/Vancouver"},
        "timeUnit": "TIME_UNIT_DAY",
        "values": [{"name": "usd", "aggregation": "AGGREGATION_SUM"}],
        "groupBy": list(groups),
        "filters": [],
    }}
    data = _req("POST", f"/v1/billing/teams/{team}/usage", key, body)
    if data.get("limitReached"):
        logger.warning("::warning::xAI usage read hit its limit; the %s breakdown may be partial",
                       " x ".join(groups))
    out: "list[tuple[list[str], list[float]]]" = []
    for series in data.get("timeSeries") or []:
        labels = series.get("groupLabels") or series.get("group") or ["?"]
        labels = [str(x) for x in labels] if isinstance(labels, list) else [str(labels)]
        days = []
        for point in series.get("dataPoints") or []:
            values = point.get("values") or [0]
            try:
                days.append(float(values[0]))
            except (TypeError, ValueError, IndexError):
                days.append(0.0)
        out.append((labels, days))
    return out


def usage_by(key: str, team: str, group: str, start: dt.date, end: dt.date) -> "dict[str, list[float]]":
    """Dollars per day for each value of ``group`` (api_key_id, description, ...)."""
    return {" / ".join(labels): days
            for labels, days in usage_series(key, team, [group], start, end)}


def own_key_names(raw: Optional[str] = None) -> "list[str]":
    """The key names that are this repository's, lower-cased."""
    raw = os.environ.get("XAI_SPEND_OWN_KEYS") if raw is None else raw
    names = [n.strip().lower() for n in (raw or DEFAULT_OWN_KEYS).split(",")]
    return [n for n in names if n]


def own_key(label: str, own: "list[str]") -> Optional[str]:
    """The listed name a key label belongs to, else None. xAI labels a key
    ``<name> (xai-...abcd)``; the name alone is compared and returned, so
    the key fragment never reaches the log."""
    name = str(label).split(" (", 1)[0].strip().lower()
    return name if name in own else None


def split_keys(by_key: "dict[str, list[float]]", own: "list[str]"):
    """``({own name: days}, other days, other key count)``: this repository's
    keys by name and every other key of the account as one unnamed series."""
    mine: "dict[str, list[float]]" = {}
    other: "list[float]" = []
    count = 0
    for label, days in by_key.items():
        name = own_key(label, own)
        if name is None:
            count += 1
            target = other
        else:
            target = mine.setdefault(name, [])
        for i, value in enumerate(days):
            if i < len(target):
                target[i] += value
            else:
                target.append(value)
    return mine, other, count


def items_by_owner(series: "list[tuple[list[str], list[float]]]", own: "list[str]"):
    """Line-item totals of this repository's keys and of every other key,
    from a (key, line item) read: ``({item: usd}, {item: usd})``."""
    mine: "dict[str, float]" = {}
    other: "dict[str, float]" = {}
    for labels, days in series:
        if len(labels) < 2:
            continue
        target = mine if own_key(labels[0], own) is not None else other
        target[labels[1]] = target.get(labels[1], 0.0) + sum(days)
    return mine, other


TRACE_VALUES = ("usd", "units", "transactions")


def usage_table(key: str, team: str, groups: "list[str]", start: dt.date, end: dt.date,
                names: "tuple[str, ...]" = TRACE_VALUES):
    """Several measures at once for each combination of ``groups``:
    ``[(labels, {measure: [per day]})]``. ``units`` are tokens for a token
    line and images, characters or seconds for the others; ``transactions``
    are requests."""
    body = {"analyticsRequest": {
        "timeRange": {"startTime": f"{start} 00:00:00", "endTime": f"{end} 00:00:00",
                      "timezone": "America/Vancouver"},
        "timeUnit": "TIME_UNIT_DAY",
        "values": [{"name": n, "aggregation": "AGGREGATION_SUM"} for n in names],
        "groupBy": list(groups),
        "filters": [],
    }}
    data = _req("POST", f"/v1/billing/teams/{team}/usage", key, body)
    if data.get("limitReached"):
        logger.warning("::warning::xAI usage read hit its limit; the %s table may be partial",
                       " x ".join(groups))
    out = []
    for series in data.get("timeSeries") or []:
        labels = series.get("groupLabels") or series.get("group") or ["?"]
        labels = [str(x) for x in labels] if isinstance(labels, list) else [str(labels)]
        measures: "dict[str, list[float]]" = {n: [] for n in names}
        for point in series.get("dataPoints") or []:
            values = point.get("values") or []
            for i, n in enumerate(names):
                try:
                    measures[n].append(float(values[i]))
                except (TypeError, ValueError, IndexError):
                    measures[n].append(0.0)
        out.append((labels, measures))
    return out


def trace_lines(table, own: "list[str]", start: dt.date) -> "list[str]":
    """The trace of this repository's keys alone, for the public log: each
    line item and unit type with its dollars, units and requests, then the
    same dollars day by day. Rows of any other key are left out whole."""
    rows = []
    for labels, measures in table:
        if len(labels) < 3 or own_key(labels[0], own) is None:
            continue
        rows.append((labels[1], labels[2], measures))
    rows.sort(key=lambda r: (r[0], -sum(r[2].get("usd") or [0])))
    n_days = max((len(r[2].get("usd") or []) for r in rows), default=0)
    days = [start + dt.timedelta(days=i) for i in range(n_days)]
    lines = ["## Trace: this repository's keys, by line item and unit type", "",
             "line item | unit type | usd | units | requests", "--- | --- | --- | --- | ---"]
    for item, unit, m in rows:
        lines.append(f"{item} | {unit} | {sum(m.get('usd') or [0]):.2f} | "
                     f"{sum(m.get('units') or [0]):.0f} | {sum(m.get('transactions') or [0]):.0f}")
    for measure, fmt in (("usd", "{:.2f}"), ("units", "{:.0f}"), ("transactions", "{:.0f}")):
        lines += ["", f"### {measure} by day (Vancouver days: {' '.join(f'{d:%m-%d}' for d in days)})", ""]
        for item, unit, m in rows:
            lines.append(f"{item} | {unit} | " + " ".join(fmt.format(v) for v in m.get(measure) or []))
    return lines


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


def _output(state: str, message: str) -> None:
    """Tell the workflow whether credit is low (``low`` / ``ok`` / empty when
    it could not be worked out), so its next step keeps ONE issue open while
    it is: the warning reaches the operator with no webhook set."""
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(f"state={state}\nmessage={message}\n")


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
    if (os.environ.get("XAI_SPEND_TRACE") or "").strip().lower() in ("1", "true", "yes"):
        # Asked for by hand: what each line item is made of (tokens by kind,
        # requests), to set beside the credit files. Nothing else is read.
        try:
            table = usage_table(key, team, ["api_key_id", "description", "unit_type"],
                                start, today)
        except (urllib.error.URLError, ValueError) as exc:
            logger.warning("::warning::xAI trace not read: %s", exc)
            return 0
        print("\n".join(trace_lines(table, own_key_names(), start)))
        return 0
    try:
        bal = _req("GET", f"/v1/billing/teams/{team}/prepaid/balance", key)
        by_key = usage_by(key, team, "api_key_id", start, today)
        by_item = usage_by(key, team, "description", start, today)
    except (urllib.error.URLError, ValueError) as exc:
        logger.warning("::warning::xAI Management API not read: %s", exc)
        return 0

    # The (key, line item) read says which key bought what. It is extra: a
    # refusal of the two-way grouping leaves the rest of the report standing.
    try:
        by_key_item = usage_series(key, team, ["api_key_id", "description"], start, today)
    except (urllib.error.URLError, ValueError) as exc:
        logger.info("xAI usage by key and line item not read (%s)", exc)
        by_key_item = []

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

    own = own_key_names()
    mine, other, other_count = split_keys(by_key, own)
    mine_daily = [sum(day) for day in zip(*mine.values())] if mine else []
    mine_week = mine_daily[-7:]

    lines = [f"## xAI spend, last {DAYS} days (from xAI's own usage)", "",
             f"- Prepaid balance: ${balance:,.2f}",
             f"- Top-ups this month: ${topped:,.2f}"
             + (f" of the ${cap:,.0f} monthly maximum" if cap is not None else
                " (set XAI_MONTHLY_TOPUP_MAX_USD to the console's maximum to count what is left)"),
             f"- Average day, last 7, every key: ${daily:,.2f}"
             + (f" (this repository's keys: ${sum(mine_week) / len(mine_week):,.2f})"
                if mine_week else ""),
             f"- Days of credit left: {left:.1f}" if left is not None else "- Days of credit left: unknown",
             "", "### By API key", ""]
    for name, days in sorted(mine.items(), key=lambda kv: -sum(kv[1])):
        lines.append(f"- {name}: ${sum(days):,.2f}")
    if other_count:
        lines.append(f"- other keys on the account ({other_count}): ${sum(other):,.2f}")
    if mine_daily:
        lines += ["", "### This repository's keys, day by day (oldest first, the last may be part of a day)", "",
                  "- " + "  ".join(f"${v:,.0f}" for v in mine_daily)]
    mine_items, other_items = items_by_owner(by_key_item, own)
    if mine_items or other_items:
        for title, items in (("This repository's keys, by line item", mine_items),
                             ("Other keys, by line item", other_items)):
            if not items:
                continue
            lines += ["", f"### {title}", ""]
            for name, usd in sorted(items.items(), key=lambda kv: -kv[1])[:20]:
                if usd >= 0.005:
                    lines.append(f"- {name}: ${usd:,.2f}")
    else:
        lines += ["", "### Largest line items, every key", ""]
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
        _output("low", msg)
    else:
        _output("ok" if left is not None else "", "")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
