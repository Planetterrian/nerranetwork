"""One note from Mira to a guest who was approved and never picked a time
(Dec 18 2026 review, G3).

Thirty-two approved guests had no interview on Dec 18, the oldest from July.
The producer's chase (``pipelines/producer/chase.py``) only follows guests it
INVITED by email; a guest who applied on the form, or was referred, was sent
the booking link once and never heard from the show again.

Rules:

* **Dry run by default.** The job prints who would be written to. A guest
  is only written to with ``--send``, which the operator passes by hand.
* **Once.** ``chase_count`` is read first and stamped on a send; a guest
  already chased (by this job or by the producer) is never written to again.
* **The person, not the row** (Nov 4 2026): a guest with any interview under
  the same address is skipped.
* Only an approval at least ``REBOOK_AFTER_DAYS`` old, so the note never
  lands on top of the approval itself, and at most ``REBOOK_BATCH`` a run.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from common import (  # noqa: E402
    booking_url, logger, render_email, sb_select, sb_update, send_email,
    show_for,
)

REBOOK_AFTER_DAYS = 14
REBOOK_BATCH = 10
TEMPLATE = "voices_rebook_note.j2"
COLUMNS = "id,name,email,show,source,created_at,chase_count,chased_at"


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _when(value: Any) -> Optional[dt.datetime]:
    try:
        return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def has_interview(app: Dict[str, Any]) -> bool:
    """True when this person has an interview under any application."""
    ids = [str(app["id"])]
    address = (app.get("email") or "").strip().lower()
    if address:
        ids += [str(a["id"]) for a in sb_select(
            "guest_applications",
            f"email=ilike.{quote(address, safe='')}&select=id&limit=20")]
    found = sb_select("interviews",
                      f"application_id=in.({','.join(sorted(set(ids)))})"
                      "&select=id&limit=1")
    return bool(found)


def due(apps: List[Dict[str, Any]], now: dt.datetime) -> List[Dict[str, Any]]:
    """The approvals old enough to follow up and never chased, newest first
    so the most recent interest is written to first."""
    out = []
    for app in apps:
        made = _when(app.get("created_at"))
        if not made or (now - made).days < REBOOK_AFTER_DAYS:
            continue
        if int(app.get("chase_count") or 0) > 0 or app.get("chased_at"):
            continue
        if not (app.get("email") or "").strip():
            continue
        out.append(app)
    return sorted(out, key=lambda a: str(a.get("created_at")), reverse=True)


def first_name(name: Any) -> str:
    parts = str(name or "").strip().split()
    return parts[0] if parts else "there"


def note(app: Dict[str, Any]) -> Tuple[str, str]:
    show = show_for(app)
    url = booking_url(show)
    if not url:
        raise RuntimeError(f"no booking link configured for {show.slug}")
    subject = f"Still glad to have you on {show.name}"
    body = render_email(TEMPLATE, show=show, guest_name=first_name(app.get("name")),
                        booking_url=url)
    return subject, body


def run(*, send: bool = False, limit: int = REBOOK_BATCH,
        now: Optional[dt.datetime] = None) -> Dict[str, Any]:
    now = now or _now()
    apps = sb_select("guest_applications",
                     f"status=eq.approved&select={COLUMNS}"
                     "&order=created_at.desc&limit=300")
    report: Dict[str, Any] = {"send": send, "considered": len(apps),
                              "due": [], "sent": 0, "failed": 0}
    for app in due(apps, now):
        if len(report["due"]) >= limit:
            break
        if has_interview(app):
            continue
        report["due"].append({
            "application_id": app["id"], "name": app.get("name"),
            "show": app.get("show"), "source": app.get("source"),
            "approved": str(app.get("created_at"))[:10]})
        if not send:
            continue
        try:
            subject, body = note(app)
            send_email(app["email"], subject, body, cc_operator=True)
            sb_update("guest_applications", f"id=eq.{app['id']}",
                      {"chase_count": 1,
                       "chased_at": now.strftime("%Y-%m-%dT%H:%M:%SZ")})
            report["sent"] += 1
        except Exception as exc:  # noqa: BLE001
            logger.exception("rebook note failed for %s: %s", app["id"], exc)
            report["failed"] += 1
    return report


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--send", action="store_true",
                    help="send the notes (default: print who is due)")
    ap.add_argument("--limit", type=int, default=REBOOK_BATCH)
    args = ap.parse_args(argv)
    report = run(send=args.send, limit=args.limit)
    print(json.dumps(report, indent=2, default=str))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
