"""Nerra Producer — daily summary email to Patrick.

    python -m pipelines.producer.digest [--dry-run] [--hours 24]

Patrick has no Slack, so this is the Producer's one operator channel:
a single HTML email (Resend, from Mira's address) to ``OPERATOR_EMAIL``
covering the last 24 hours — invitations sent, follow-ups answered,
booking links sent, interviews booked, nudges, lapses, errors, and
everything held for him with a Gmail link to the draft. Reads
``producer_runs`` (the inbox/chase jobs' decision logs), ``guest_applications``
and ``interviews``; writes nothing except a ``producer_runs`` row of
job ``review`` so the send itself is on record.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipelines.voices.common import (  # noqa: E402
    OPERATOR_EMAIL, interview_subject, pacific_time, render_email, sb_insert, sb_select,
    send_email,
)
from pipelines.voices.shows import get_show  # noqa: E402
from pipelines.producer.gmail_client import thread_url  # noqa: E402

logger = logging.getLogger("nerra_producer.digest")
logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                    format="%(asctime)s %(levelname)s %(message)s")

JOB = "review"
BRAND = "#0F766E"


def _iso(dt: datetime) -> str:
    """UTC timestamp for a PostgREST filter. Must not contain '+': an
    unencoded '+00:00' becomes a space in the query string and PostgREST
    answers 400 (first digest run, Sept 7 2026)."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _show_name(slug: Optional[str]) -> str:
    try:
        return get_show(slug or "age_of_ai").name
    except Exception:  # noqa: BLE001
        return slug or "Age of AI"


def _decisions(runs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for r in runs:
        try:
            notes = json.loads(r.get("notes") or "{}")
        except (TypeError, ValueError):
            continue
        for d in notes.get("decisions") or []:
            d = dict(d)
            d["_job"] = r.get("job")
            out.append(d)
    return out


#: The thank-you note promises the edit "within about a week"
#: (``guest_thanks.EDIT_REACHES_YOU_DAYS``). Kept as a number here so the
#: digest never imports the voices pipeline's audio stack; a guard pins the
#: two together.
EDIT_PROMISED_DAYS = 7
REVIEW_BASE = "https://api.nerranetwork.com/voices/admin/review"


def overdue_edits(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Edits still at gate 1 after the date the guest was promised.

    Dec 18 2026: Logan Yonavjak's edit sat 18 days and MaryAnn Bautista's 9
    past "within about a week", on no list anywhere. A guest who was thanked
    was given a date; one who was not (a room cut short) was promised
    nothing and is not listed. Never raises: the digest is worth more than
    this section."""
    now = now or datetime.now(timezone.utc)
    try:
        rows = sb_select(
            "editorial_packages",
            "status=eq.in_review&thanks_sent_at=not.is.null"
            "&select=id,created_at,thanks_sent_at,"
            "interviews(show,guest_applications(name))"
            "&order=created_at.asc&limit=50") or []
    except Exception as exc:  # noqa: BLE001
        logger.warning("overdue edits not read (non-fatal): %s", exc)
        return []
    out: List[Dict[str, Any]] = []
    for r in rows:
        try:
            recorded = datetime.fromisoformat(str(r.get("created_at")).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        over = (now - recorded).days - EDIT_PROMISED_DAYS
        if over <= 0:
            continue
        iv = r.get("interviews") or {}
        out.append({"name": (iv.get("guest_applications") or {}).get("name") or "guest",
                    "show": _show_name(iv.get("show")),
                    "recorded": pacific_time(r.get("created_at"), date_only=True),
                    "days_over": over, "url": f"{REVIEW_BASE}/{r.get('id')}"})
    return out


def collect(since: datetime, until: Optional[datetime] = None) -> Dict[str, Any]:
    until = until or datetime.now(timezone.utc)
    overdue = overdue_edits(until)
    runs = sb_select("producer_runs",
                     f"started_at=gte.{_iso(since)}&job=in.(inbox,chase)&order=started_at.asc&limit=200")
    decisions = _decisions(runs)
    apps = sb_select("guest_applications",
                     f"producer_acted_at=gte.{_iso(since)}&source=eq.email"
                     "&select=id,name,show,status,pitched_show,producer_action,producer_acted_at,"
                     "email_thread_id,publicist_name,producer_closed_reason&order=producer_acted_at.desc&limit=200")
    booked = sb_select("interviews",
                       f"created_at=gte.{_iso(since)}&select=id,scheduled_at,show,episode_thesis,"
                       "guest_applications(name,topics,pitch_summary)&order=scheduled_at.asc&limit=50")
    invited_total = sb_select("guest_applications", "status=eq.invited&source=eq.email&select=id")
    approved_total = sb_select("guest_applications", "status=eq.approved&select=id")
    scheduled_total = sb_select("interviews", "status=in.(scheduled,briefed)&select=id")

    invited = [{"name": a.get("name"), "show": _show_name(a.get("show")),
                "pitched": a.get("pitched_show") or "", "url": thread_url(a.get("email_thread_id") or "")}
               for a in apps if a.get("producer_action") == "sent"]
    approved = [{"name": a.get("name"), "show": _show_name(a.get("show")),
                 "url": thread_url(a.get("email_thread_id") or "")}
                for a in apps if a.get("status") == "approved" and a.get("producer_action") == "followup_sent"]
    held = []
    for d in decisions:
        if d.get("action") != "draft":
            continue
        held.append({
            "subject": d.get("subject") or "", "guest": d.get("guest_name") or "",
            "sender": d.get("from") or "", "reason": d.get("summary") or d.get("reason") or "",
            "url": thread_url(d.get("thread_id") or ""),
        })
    errors: List[str] = []
    for r in runs:
        for e in (r.get("errors") or []):
            errors.append(f"{r.get('job')}: {e.get('thread_id') or e.get('application_id') or ''} {e.get('error') or ''}".strip())
    booked_rows = []
    for b in booked:
        app = b.get("guest_applications") or {}
        when = pacific_time(b.get("scheduled_at"))
        # Oct 8 2026 (Patrick): say what each booked interview is about.
        booked_rows.append({"name": app.get("name") or "guest", "show": _show_name(b.get("show")), "when": when,
                            "subject": interview_subject(b, app, for_guest=False, limit=220)})
    followups = sum(1 for d in decisions if d.get("kind") == "followup" and d.get("action") == "send")
    guest_answered = [d for d in decisions if d.get("kind") == "guest_reply" and d.get("action") == "send"]
    stats = {
        "invited": len(invited), "followups": followups, "approved": len(approved),
        "guest_answered": len(guest_answered),
        "guest_notes": sum(1 for d in decisions if d.get("kind") == "guest_reply" and d.get("note_filed")),
        "booked": len(booked_rows),
        "chased": sum(1 for d in decisions if d.get("_job") == "chase" and d.get("action") == "sent"),
        "lapsed": sum(1 for d in decisions if d.get("_job") == "chase" and d.get("action") == "lapse"),
        "held": len(held), "errors": len(errors), "runs": len(runs),
        "overdue_edits": len(overdue),
        "invited_total": len(invited_total), "approved_total": len(approved_total),
        "scheduled_total": len(scheduled_total),
    }
    return {"stats": stats, "invited": invited, "approved": approved, "held": held,
            "overdue": overdue,
            "booked": booked_rows, "errors": errors[:20], "since": since, "until": until}


def render(data: Dict[str, Any]) -> str:
    day = pacific_time(data["until"].isoformat(), date_only=True)
    return render_email("producer_daily_digest.j2", "nerra_voices", day=day, s=data["stats"],
                        held=data["held"], overdue=data.get("overdue") or [], booked=data["booked"], approved=data["approved"],
                        invited=data["invited"], errors=data["errors"], brand=BRAND)


def _n(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def subject_line(stats: Dict[str, Any]) -> str:
    """What needs Patrick first, then only what actually happened.

    Oct 22 2026 (Patrick: "emails that don't make sense"): the subject read
    "0 invited, 0 booking links, 0 booked" on a day Mira had answered a
    guest, because it listed three fixed counters whatever they were."""
    bits = []
    if stats.get("held"):
        bits.append(f"{stats['held']} waiting on you")
    if stats.get("overdue_edits"):
        bits.append(_n(stats["overdue_edits"], "edit past the date a guest was promised",
                       "edits past the date guests were promised"))
    if stats.get("errors"):
        bits.append(_n(stats["errors"], "error", "errors"))
    for key, one, many in (("booked", "booked", "booked"),
                           ("approved", "booking link sent", "booking links sent"),
                           ("invited", "invited", "invited"),
                           ("guest_answered", "guest answered", "guests answered"),
                           ("followups", "reply sent", "replies sent"),
                           ("chased", "nudge", "nudges")):
        if stats.get(key):
            bits.append(_n(stats[key], one, many))
    if not bits:
        return "Mira's daily report: a quiet day, nothing needs you"
    return "Mira's daily report: " + ", ".join(bits)


def quiet(stats: Dict[str, Any]) -> bool:
    """Nothing happened and nothing needs Patrick."""
    return not any(stats.get(k) for k in ("held", "overdue_edits", "errors", "booked", "approved", "invited",
                                          "guest_answered", "guest_notes", "followups",
                                          "chased", "lapsed"))


def run_digest(*, hours: int = 24, dry_run: bool = False, to: Optional[str] = None,
               now: Optional[datetime] = None) -> Dict[str, Any]:
    since = (now or datetime.now(timezone.utc)) - timedelta(hours=hours)
    data = collect(since)
    html = render(data)
    subject = subject_line(data["stats"])
    recipient = to or OPERATOR_EMAIL
    # Oct 22 2026: a day with nothing in it is not an email, except on
    # Mondays, so a silent week still says the Producer is running.
    from zoneinfo import ZoneInfo
    monday = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/Vancouver")).weekday() == 0
    if quiet(data["stats"]) and not monday and not to:
        logger.info("digest: a quiet day, not sent")
        return {"subject": subject, "stats": data["stats"], "html": html, "sent": False}
    if dry_run:
        logger.info("[dry-run] would email %s: %s\n%s", recipient, subject, html[:1500])
    else:
        send_email(recipient, subject, html)
        try:
            sb_insert("producer_runs", {"job": JOB, "finished_at": _iso(datetime.now(timezone.utc)),
                                        "notes": json.dumps({"to": recipient, "subject": subject,
                                                             "stats": data["stats"]})})
        except Exception as exc:  # noqa: BLE001
            logger.warning("producer_runs insert failed (non-fatal): %s", exc)
    logger.info("digest: %s", subject)
    return {"subject": subject, "stats": data["stats"], "html": html, "sent": not dry_run}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Nerra Producer daily digest")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--to", default=None)
    args = ap.parse_args(argv)
    run_digest(hours=args.hours, dry_run=args.dry_run, to=args.to)
    return 0


if __name__ == "__main__":
    sys.exit(main())
