"""Nerra Producer — inbox job.

    python -m pipelines.producer.inbox [--dry-run] [--limit N]

For every unprocessed Gmail thread (no ``Producer/Processed`` label, last
30 days, in inbox):

1. skip if ``guest_applications`` already has this ``email_thread_id``;
2. classify the latest inbound message with Grok (``classify.PRODUCER_MODEL``);
3. run the policy (mode + hard exclusions) to get a decision;
4. act: send the in-thread invite / draft it / label only / skip;
5. upsert the ``guest_applications`` row (source=email, status=invited);
6. label the thread processed (plus ``Producer/Hold`` when held).

One thread's failure never aborts the run: errors are collected, reported
to Slack, and the exit code is non-zero only when more than half of the
threads failed. ``--dry-run`` reads everything and writes nothing (no
sends, drafts, labels, or DB rows). Mode ``off`` exits before touching
Gmail at all.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipelines.voices.common import (  # noqa: E402
    has_public_profile, mira_signature_text, notify_operator, sb_insert, sb_select,
    sb_update, show_email_context,
)
from pipelines.voices.shows import get_show  # noqa: E402
from pipelines.producer import classify as _classify  # noqa: E402
from pipelines.producer.gmail_client import GmailClient  # noqa: E402
from pipelines.producer import followup as _followup  # noqa: E402
from pipelines.producer import guest_reply as _guest_reply  # noqa: E402
from pipelines.producer.policy import (  # noqa: E402
    Decision, Policy, decide, decision_log_line, load_policy,
)

logger = logging.getLogger("nerra_producer.inbox")
logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                    format="%(asctime)s %(levelname)s %(message)s")

TEMPLATES = ROOT / "templates" / "email"
INVITE_TEMPLATE = "producer_guest_invite.j2"
KNOWN_TEMPLATE = "producer_known_guest.j2"
HOLD_TEMPLATE = "producer_hold_note.j2"
SPONSOR_REPLY_TEMPLATE = "producer_sponsor_reply.j2"
JOB = "inbox"


# ---------------------------------------------------------------------------
# Rendering (plain text: NO autoescape, unlike common.render_email)
# ---------------------------------------------------------------------------

def render_text(template_name: str, show: Optional[str] = None, **context: Any) -> str:
    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=False,
                      keep_trailing_newline=True)
    merged: Dict[str, Any] = show_email_context(show) if show else {}
    # Plain text: Mira's text signature, not the HTML one the context carries.
    merged["signature"] = mira_signature_text(show)
    merged.update(context)
    return env.get_template(template_name).render(**merged)


def first_name(full: Optional[str]) -> str:
    full = " ".join((full or "").replace(",", " ").split())
    if not full:
        return ""
    token = full.split()[0].strip("\"'")
    if "@" in token or len(token) < 2:
        return ""
    return token


def guest_first(name: Optional[str]) -> str:
    """How the mail refers to the guest after the first mention: "Lena",
    never "Dr." (and the full name when there is nothing better)."""
    full = (name or "").strip()
    text = full.split(",")[0].strip()
    # A doctor or professor keeps the title on second mention, the way a
    # publicist writing about them would: "Dr. Brandt", not "Michael".
    title = re.match(r"^(dr|doctor|prof|professor)\.?\s+", text, flags=re.I)
    text = re.sub(r"^(?:(?:dr|doctor|prof|professor|mr|mrs|ms|mx|sir)\.?\s+)+", "", text, flags=re.I)
    words = [w for w in text.split() if w.strip(".")]
    if title and len(words) >= 2:
        label = "Dr." if title.group(1).lower().startswith("d") else "Professor"
        return f"{label} {words[-1]}"
    first = first_name(text)
    return first if first and first.lower() not in ("your", "the") else (full or "your guest")


def invite_context(classification: Dict[str, Any], sender_name: str,
                   policy: Policy) -> Dict[str, Any]:
    show_slug = classification.get("recommended_show") or "nerra_voices"
    show = get_show(show_slug)
    guest = classification.get("guest_name") or "your guest"
    publicist = first_name(classification.get("publicist_name"))
    if not publicist:
        candidate = first_name(sender_name)
        if candidate and candidate.lower() != first_name(guest).lower():
            publicist = candidate
    booking = _followup.booking_url(show.slug)
    needs_profile = bool(booking) and not has_public_profile(
        {"links": {"urls": list(classification.get("links") or [])}})
    return {
        "show_slug": show.slug,
        "publicist_first_name": publicist or "There",
        "guest_name": guest,
        "guest_first": guest_first(guest),
        "show_name": show.name,
        "show_blurb": policy.blurb(show.slug),
        "apply_url": show.apply_url,
        "page_url": show.page_url,
        # Sept 24 2026: the invite used to end "reply and I'll send a booking
        # link". Forty pitched guests were invited that way and chased twice;
        # none was ever booked. Of those who replied, the link converted.
        # The link now goes in the first email.
        "booking_url": "" if needs_profile else booking,
        # Oct 25 2026: one public profile (X, LinkedIn or a page on their
        # company's site) before the booking link. A pitch that carries one
        # gets the link in the first email as before; one that does not is
        # asked for it, and the follow-up sends the link when it arrives.
        "needs_profile": needs_profile,
        "pitched_show_name": policy.pitched_show_name(classification.get("pitched_show")),
        # Oct 24 2026: the press kit and the sponsorship kit, in plain text
        # (engine.brand.KITS_COPY, "intro").
        "kits_text": _kits_text(),
    }


def _kits_text() -> str:
    try:
        from engine import brand as _brand
        return _brand.kits_text("intro")
    except Exception:  # noqa: BLE001 — the kits are a courtesy, never a blocker
        return ""


def render_invite(classification: Dict[str, Any], sender_name: str,
                  policy: Policy) -> str:
    ctx = invite_context(classification, sender_name, policy)
    return render_text(INVITE_TEMPLATE, ctx["show_slug"], **ctx)


# ---------------------------------------------------------------------------
# Supabase
# ---------------------------------------------------------------------------

APP_COLUMNS = ("id,name,email,show,status,source,pitched_show,publicist_name,"
               "publicist_email,producer_followup_count,producer_action,"
               "producer_acted_at,chase_count,chased_at,email_thread_id")


def render_sponsor_reply(inbound: Dict[str, Any]) -> str:
    """The held reply when a would-be advertiser writes (Oct 21 2026): the
    sponsorship kit and the media kit, and what to send back. Drafted in
    Mira's mailbox like every held reply, never sent automatically: rates
    and terms are Patrick's."""
    from engine import brand as _brand
    return render_text(SPONSOR_REPLY_TEMPLATE,
                       first=first_name(inbound.get("from_name")),
                       sponsor_kit_url=_brand.SPONSOR_KIT_URL,
                       media_kit_url=_brand.MEDIA_KIT_URL)


def application_for_thread(thread_id: str) -> Optional[Dict[str, Any]]:
    rows = sb_select("guest_applications",
                     f"email_thread_id=eq.{thread_id}&select={APP_COLUMNS}&limit=1")
    return rows[0] if rows else None


def application_exists(thread_id: str) -> bool:
    return application_for_thread(thread_id) is not None


# ---------------------------------------------------------------------------
# Guests we already know (Sept 23 2026)
# ---------------------------------------------------------------------------
# Think Right PR re-pitched John Colascione from a new address on a new
# thread. The only duplicate check was the thread id, so he got the generic
# first-contact invite a second time and a second application row, a month
# after his first one was approved. The same had already happened to John
# Capobianco three times. Publicists rotate senders and threads; the guest's
# name is the thing that stays put.

_TITLES = re.compile(r"^(?:dr|doctor|prof|professor|mr|mrs|ms|mx|sir)\.?\s+", re.I)


def guest_key(name: Optional[str]) -> str:
    """Comparable form of a guest's name: titles, post-nominals after a
    comma, punctuation and case removed. Empty when there is not enough
    of a name to match safely (a first name alone matches too many)."""
    text = (name or "").split(",")[0].strip()
    while True:
        stripped = _TITLES.sub("", text)
        if stripped == text:
            break
        text = stripped
    words = re.sub(r"[^\w\s'-]", " ", text.lower()).split()
    words = [w.strip("'-") for w in words if w.strip("'-")]
    return " ".join(words) if len(words) >= 2 else ""


PUBLISHED = ("published",)
RECORDED = ("editorial_review", "guest_review", "on_hold")
BOOKED = ("scheduled", "briefed")


def _day(iso: Optional[str]) -> str:
    """The day in Vancouver time (a 6 pm Vancouver slot is tomorrow in UTC)."""
    from pipelines.voices.common import pacific_time
    return pacific_time(iso, date_only=True) if iso else ""


def known_guest(guest_name: Optional[str], thread_id: str) -> Optional[Dict[str, Any]]:
    """The guest's history with us, or None when they are new.

    ``standing`` is past_guest (an episode is out), recorded (in review),
    booked (upcoming slot), declined (we said no before: Patrick decides) or
    applied (on file, never booked)."""
    key = guest_key(guest_name)
    if not key:
        return None
    last = key.split()[-1]
    rows = sb_select("guest_applications",
                     f"name=ilike.*{quote(last)}*&select={APP_COLUMNS},created_at"
                     "&order=created_at.asc")
    apps = [r for r in rows
            if guest_key(r.get("name")) == key
            and r.get("email_thread_id") != thread_id
            and r.get("status") != "withdrawn"]
    if not apps:
        return None
    ids = ",".join(r["id"] for r in apps)
    ivs = sb_select("interviews",
                    f"application_id=in.({ids})&select=id,application_id,status,"
                    "scheduled_at,show&order=scheduled_at.desc")
    now = datetime.now(timezone.utc).isoformat()

    def pick(statuses, future=False):
        for iv in ivs:
            if iv.get("status") in statuses and (not future or (iv.get("scheduled_at") or "") > now):
                return iv
        return None

    by_id = {a["id"]: a for a in apps}
    iv = pick(PUBLISHED)
    if iv:
        standing = "past_guest"
    elif pick(RECORDED):
        iv, standing = pick(RECORDED), "recorded"
    elif pick(BOOKED, future=True):
        iv, standing = pick(BOOKED, future=True), "booked"
    elif any(a.get("status") == "declined" for a in apps):
        iv, standing = None, "declined"
    else:
        iv, standing = None, "applied"
    app = by_id.get((iv or {}).get("application_id")) or next(
        (a for a in reversed(apps) if a.get("status") == "approved"), apps[-1])
    episode_url = ""
    if standing == "past_guest":
        recs = sb_select("episode_records",
                         f"interview_id=eq.{iv['id']}&select=episode_url&limit=1")
        episode_url = (recs[0].get("episode_url") or "") if recs else ""
    return {"app": app, "applications": apps, "interview": iv, "standing": standing,
            "episode_url": episode_url}


NEEDS_LINK = ("applied", "past_guest")


def render_known_guest(known: Dict[str, Any], classification: Dict[str, Any],
                       sender_name: str, policy: Policy) -> str:
    ctx = invite_context(classification, sender_name, policy)
    app, iv = known["app"], known.get("interview") or {}
    show = get_show(iv.get("show") or app.get("show") or ctx["show_slug"])
    since = ""
    try:
        since = f"{datetime.fromisoformat(str(app.get('created_at')).replace('Z', '+00:00')):%B}"
    except (TypeError, ValueError):
        pass
    ctx.update(show_slug=show.slug, show_name=show.name, standing=known["standing"],
               episode_url=known.get("episode_url") or "",
               when=_day(iv.get("scheduled_at")), since=since,
               booking_url=_followup.booking_url(show.slug))
    return render_text(KNOWN_TEMPLATE, show.slug, **ctx)


# Mail the network sends itself. Every guest email from mira@ is copied to
# this inbox, and so are the reconciliation reports, so the inbox used to
# classify its own output as "personal_or_business" and hold it for Patrick:
# four of the four held items on Sept 22 were ours.
HOUSE_ADDRESSES = ("mira@nerranetwork.com", "patricknovak1@gmail.com")
HOUSE_DOMAINS = ("nerranetwork.com",)
# A backstop only (Sept 28 2026): the brief's subject changed to "what Mira
# plans to ask" and this list still said "what mira will ask", which is how
# Elliot's reply reached the pitch classifier. Guest replies are recognised
# by sender and thread now (pipelines/producer/guest_reply.py); the subjects
# below only catch a reply from an address we do not know.
PIPELINE_SUBJECTS = re.compile(
    r"(episode is ready|transcript awaits|episode is waiting|interview is booked|"
    r"you're booked|what mira (will|plans to) ask|what i would like to ask|"
    r"interview is coming up|interview is in about|studio is open|rebook your|"
    r"missed each other|thank you for applying|you're invited to|"
    r"call your phone|episode is live|sorry about|"
    r"nerra booking reconciliation|nerra producer daily|mira's daily)", re.I)


def house_mail(inbound: Dict[str, Any]) -> bool:
    addr = (inbound.get("from_email") or "").lower()
    subject = (inbound.get("subject") or "").strip().lower()
    if subject.startswith(("fwd:", "fw:")):
        return False          # Patrick forwarding a pitch is a pitch
    return addr in HOUSE_ADDRESSES or addr.rsplit("@", 1)[-1] in HOUSE_DOMAINS


def reply_to_pipeline_mail(thread: Dict[str, Any], inbound: Dict[str, Any]) -> bool:
    subject = inbound.get("subject") or thread.get("subject") or ""
    return bool(PIPELINE_SUBJECTS.search(subject))


def newest_is_inbound(thread: Dict[str, Any], own_email: str) -> bool:
    """True when the last message in the thread is NOT ours: someone wrote
    back after our invite and is waiting on an answer."""
    msgs = thread.get("messages") or []
    if not msgs:
        return False
    own = _classify._own_set(own_email)
    return (msgs[-1].get("from_email") or "").lower() not in own


def application_row(*, thread: Dict[str, Any], inbound: Dict[str, Any],
                    classification: Dict[str, Any], action: str) -> Dict[str, Any]:
    show_slug = classification.get("recommended_show") or "nerra_voices"
    sender_name = inbound.get("from_name") or inbound.get("from_email") or "unknown"
    clean = {k: v for k, v in classification.items() if not k.startswith("_")}
    return {
        "name": classification.get("guest_name") or sender_name,
        "email": classification.get("publicist_email") or inbound.get("from_email") or "",
        "organization": classification.get("guest_title_org"),
        "show": show_slug,
        "status": "invited",
        "source": "email",
        "pitched_show": classification.get("pitched_show"),
        "publicist_name": classification.get("publicist_name") or (
            sender_name if classification.get("guest_name") else None),
        "publicist_email": classification.get("publicist_email") or inbound.get("from_email"),
        "pitch_summary": classification.get("topic_summary"),
        # Pre-filled from the pitch so a guest who never opens the form
        # still gets a real prep brief (Sept 2026: most never do).
        "bio": classification.get("bio"),
        "topics": classification.get("topics") or None,
        "links": ({"urls": classification["links"]} if classification.get("links") else None),
        "producer_classification": clean,
        "producer_action": action,
        "producer_acted_at": _now(),
        "email_thread_id": thread["id"],
        "referrer": f"producer:{thread['id']}",
        "notes": f"Producer inbox: {thread.get('subject') or ''}"[:500],
    }


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RunLog:
    """One ``producer_runs`` row per tick; no-op in dry-run."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled
        self.id: Optional[str] = None
        self.decisions: List[Dict[str, Any]] = []

    def start(self, notes: str = "") -> None:
        if not self.enabled:
            return
        try:
            row = sb_insert("producer_runs", {"job": JOB, "notes": notes})
            self.id = row.get("id")
        except Exception as exc:  # noqa: BLE001 — observability must not block
            logger.warning("producer_runs insert failed (non-fatal): %s", exc)

    def record(self, line: Dict[str, Any]) -> None:
        self.decisions.append(line)
        logger.info("decision %s", json.dumps(line, default=str))

    def finish(self, summary: Dict[str, Any], errors: List[Dict[str, Any]]) -> None:
        if not self.enabled or not self.id:
            return
        try:
            sb_update("producer_runs", f"id=eq.{self.id}", {
                "finished_at": _now(),
                "messages_seen": summary["seen"],
                "messages_acted": summary["sent"] + summary["drafted"],
                "drafts_created": summary["drafted"],
                "sent": summary["sent"],
                "errors": errors or None,
                "notes": json.dumps({"summary": summary, "decisions": self.decisions},
                                    default=str),
            })
        except Exception as exc:  # noqa: BLE001
            logger.warning("producer_runs update failed (non-fatal): %s", exc)


# ---------------------------------------------------------------------------
# Per-thread processing
# ---------------------------------------------------------------------------

def already_replied(thread: Dict[str, Any], own_email: str) -> bool:
    own = _classify._own_set(own_email)
    return any((m.get("from_email") or "").lower() in own
               for m in thread.get("messages") or [])


def process_thread(thread_id: str, *, gmail: GmailClient, policy: Policy,
                   run: RunLog, summary: Dict[str, Any],
                   dry_run: bool) -> Dict[str, Any]:
    thread = gmail.get_thread(thread_id)
    inbound = _classify.latest_inbound(thread, gmail.user)
    known: Optional[Dict[str, Any]] = None
    if inbound is None:
        # Only our own messages in the thread: nothing to answer.
        decision = Decision("skip", "no inbound message in thread")
        classification: Dict[str, Any] = {"category": None, "confidence": None}
    else:
        in_db = False
        app_row: Optional[Dict[str, Any]] = None
        if not dry_run or os.environ.get("SUPABASE_URL"):
            try:
                app_row = application_for_thread(thread_id)
                in_db = app_row is not None
            except Exception as exc:  # noqa: BLE001
                if dry_run:
                    logger.warning("[dry-run] duplicate check skipped: %s", exc)
                else:
                    raise
        producer_convo = bool(
            in_db and app_row and ((app_row.get("source") or "email") == "email"
                                   or app_row.get("producer_action") == "known_guest")
            and already_replied(thread, gmail.user)
            and newest_is_inbound(thread, gmail.user))
        # Sept 28 2026 (Elliot Justin): a guest writing to Mira is recognised
        # by who they are and by the thread, never by its subject line, and
        # is never classified as a pitch. The guest themselves always gets
        # the guest path; a publicist on a thread the Producer started keeps
        # the follow-up path below.
        guest = None
        if not house_mail(inbound):
            try:
                guest = _guest_reply.find_guest(inbound.get("from_email", ""))
            except Exception as exc:  # noqa: BLE001
                if not dry_run:
                    raise
                logger.warning("[dry-run] guest lookup skipped: %s", exc)
            # The thread itself says it: Mira wrote in it (her mail copies
            # patrick@planetterrian.com, so her message is in this inbox).
            # A subject is only a backstop, and only on a reply ("Re: ..."):
            # Spotify's "Your episode is live" is not a guest.
            subject = (inbound.get("subject") or thread.get("subject") or "").strip()
            to_mira = (_guest_reply.thread_has_mira(thread)
                       or (subject.lower().startswith("re:")
                           and reply_to_pipeline_mail(thread, inbound)))
            if (guest and guest.get("role") == "guest") or \
                    (not producer_convo and (guest or to_mira)):
                line = _guest_reply.handle_guest_reply(
                    thread=thread, inbound=inbound, guest=guest, gmail=gmail,
                    policy=policy, dry_run=dry_run)
                key = {"send": "guest_replies_sent", "draft": "guest_replies_held",
                       "label": "guest_replies_filed"}.get(line.get("action"))
                if key:
                    summary[key] = summary.get(key, 0) + 1
                run.record(line)
                return line
        if producer_convo:
            # They wrote back after our invite: the follow-up conversation
            # (pipelines/producer/followup.py) — booking link, FAQ answer,
            # or a hold for Patrick.
            line = _followup.handle_followup(thread=thread, inbound=inbound, app=app_row,
                                             gmail=gmail, policy=policy, dry_run=dry_run)
            key = {"send": "followups_sent", "draft": "followups_held"}.get(line["action"])
            if key:
                summary[key] = summary.get(key, 0) + 1
            if line["action"] == "send" and line.get("intent") == "ready_to_book":
                summary["approved"] = summary.get("approved", 0) + 1
            run.record(line)
            return line
        if not in_db and house_mail(inbound):
            decision = Decision("label", "our own mail (Mira or Patrick); nothing to answer")
            classification = {"category": None, "confidence": None}
        elif in_db:
            classification = {"category": None, "confidence": None}
            decision = decide(classification, policy=policy,
                              sender_email=inbound.get("from_email", ""),
                              already_replied=False, already_in_db=True,
                              sends_so_far=summary["sent"])
        else:
            classification = _classify.classify_thread(thread, gmail.user)
            decision = decide(
                classification, policy=policy,
                sender_email=inbound.get("from_email", ""),
                already_replied=already_replied(thread, gmail.user),
                already_in_db=False, sends_so_far=summary["sent"],
            )
            if decision.draft_invite and classification.get("guest_name"):
                try:
                    known = known_guest(classification.get("guest_name"), thread_id)
                except Exception as exc:  # noqa: BLE001
                    if not dry_run:
                        raise
                    logger.warning("[dry-run] known-guest check skipped: %s", exc)
                if known and known["standing"] == "declined":
                    decision = Decision("draft", "guest was declined before: Patrick decides",
                                        notify=True, draft_invite=True)
                elif known and known["standing"] in NEEDS_LINK and decision.action == "send" \
                        and not _followup.booking_url(known["app"].get("show") or ""):
                    decision = Decision("draft", "known guest but no booking link configured",
                                        notify=True, draft_invite=True)

    line = decision_log_line(thread_id, classification, decision)
    line["subject"] = thread.get("subject")
    line["from"] = (inbound or {}).get("from_email")

    if decision.action in ("none", "defer"):
        if decision.action == "defer":
            summary["deferred"] = summary.get("deferred", 0) + 1
        run.record(line)
        return line

    invite_body = ""
    if (decision.action == "draft" and inbound is not None
            and classification.get("category") == "sponsor_inquiry"):
        invite_body = render_sponsor_reply(inbound)
    if decision.draft_invite and inbound is not None:
        if known and known["standing"] != "declined":
            invite_body = render_known_guest(known, classification,
                                             inbound.get("from_name", ""), policy)
            line["known_guest"] = {"standing": known["standing"], "application": known["app"]["id"]}
        else:
            invite_body = render_invite(classification, inbound.get("from_name", ""), policy)

    reply_kwargs = dict(
        thread_id=thread_id,
        to=(inbound or {}).get("from") or (inbound or {}).get("from_email", ""),
        subject=thread.get("subject") or (inbound or {}).get("subject", ""),
        in_reply_to=(inbound or {}).get("message_id", ""),
        references=(inbound or {}).get("references", ""),
    )

    draft_created = False
    if decision.action == "send":
        gmail.send_reply(body_text=invite_body, **reply_kwargs)
        summary["sent"] += 1
        summary["by_show"][classification["recommended_show"]] = (
            summary["by_show"].get(classification["recommended_show"], 0) + 1)
        line["show"] = classification["recommended_show"]
    elif decision.action == "draft":
        if invite_body:
            gmail.create_draft(body_text=invite_body, **reply_kwargs)
            draft_created = True
        summary["drafted"] += 1
        gmail.add_label(thread_id, policy.hold_label)
        if decision.notify:
            show_slug = classification.get("recommended_show")
            note = render_text(
                HOLD_TEMPLATE,
                reason=decision.reason,
                category=classification.get("category"),
                confidence=float(classification.get("confidence") or 0.0),
                guest_name=classification.get("guest_name"),
                recommended_show_name=get_show(show_slug).name if show_slug else "",
                sender=(inbound or {}).get("from", ""),
                subject=thread.get("subject", ""),
                topic_summary=classification.get("topic_summary", ""),
                draft_created=draft_created,
                thread_url=thread.get("url", ""),
            )
            if dry_run:
                logger.info("[dry-run] would post Slack hold note:\n%s", note)
            else:
                notify_operator(note)
    else:
        summary["skipped"] += 1

    # DB row for anything that produced an invite (sent or drafted).
    if decision.action in ("send", "draft") and decision.draft_invite and inbound is not None:
        action_word = "sent" if decision.action == "send" else "drafted"
        if known:
            # No second application: the conversation moves to the row we
            # already have, so a reply here reaches the follow-up path.
            app = known["app"]
            patch = {"email_thread_id": thread["id"], "producer_action": "known_guest",
                     "producer_acted_at": _now()}
            if not app.get("publicist_email") and classification.get("publicist_email"):
                patch["publicist_email"] = classification["publicist_email"]
            if dry_run:
                logger.info("[dry-run] would move thread %s to application %s (%s)",
                            thread["id"], app["id"], known["standing"])
            else:
                sb_update("guest_applications", f"id=eq.{app['id']}", patch)
                line["application"] = app["id"]
            gmail.add_label(thread_id, policy.processed_label)
            run.record(line)
            return line
        row = application_row(thread=thread, inbound=inbound,
                              classification=classification, action=action_word)
        if dry_run:
            logger.info("[dry-run] would insert guest_applications row: %s",
                        json.dumps({k: row[k] for k in ("name", "email", "show", "status",
                                                        "pitched_show", "email_thread_id")}))
        else:
            sb_insert("guest_applications", row)
            line["application"] = True

    gmail.add_label(thread_id, policy.processed_label)
    run.record(line)
    return line


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Mira's own mailbox (Sept 28 2026). Everything the Producer and the
# pipelines send comes from mira@, so a guest or publicist who presses
# "reply" rather than "reply all" writes only to her. Those messages were
# read by nobody. The window is short on purpose: the first run must not
# answer weeks-old mail as if it had just arrived.
MIRA_INBOX_QUERY = os.environ.get("MIRA_INBOX_QUERY") or "newer_than:3d in:inbox"


def addressed_to_main_inbox(inbound: Dict[str, Any], main: GmailClient) -> bool:
    """True when the main inbox got its own copy (To/Cc), so it answers."""
    import email.utils as _eu
    main_addrs = {a for a in _classify._own_set(main.user)} - {_mira_address()}
    rcpts = {addr.lower() for _n, addr in _eu.getaddresses(
        [inbound.get("to") or "", inbound.get("cc") or ""])}
    return bool(rcpts & main_addrs)


def _mira_address() -> str:
    from pipelines.producer.gmail_client import mira_mailbox
    return mira_mailbox()


def open_application_for_contact(addr: str) -> Optional[Dict[str, Any]]:
    """The one open Producer conversation this address is the contact on."""
    addr = (addr or "").strip().lower()
    if "@" not in addr:
        return None
    q = quote(f'"{addr}"', safe="@.")
    rows = sb_select("guest_applications",
                     f"or=(publicist_email.ilike.{q},email.ilike.{q})&source=eq.email"
                     f"&status=in.(invited,approved)&select={APP_COLUMNS}")
    return rows[0] if len(rows) == 1 else None


def process_mira_thread(thread_id: str, *, mira: GmailClient, main: GmailClient,
                        policy: Policy, run: RunLog, summary: Dict[str, Any],
                        dry_run: bool) -> Dict[str, Any]:
    thread = mira.get_thread(thread_id)
    inbound = _classify.latest_inbound(thread, mira.user)
    line: Dict[str, Any] = {"thread_id": thread_id, "mailbox": "mira",
                            "subject": thread.get("subject"),
                            "from": (inbound or {}).get("from_email")}
    if inbound is None or house_mail(inbound) or addressed_to_main_inbox(inbound, main):
        line.update(action="label", reason="nothing new for Mira's mailbox to answer")
        mira.add_label(thread_id, policy.processed_label)
        run.record(line)
        return line
    guest = _guest_reply.find_guest(inbound.get("from_email", ""))
    if guest:
        line = _guest_reply.handle_guest_reply(thread=thread, inbound=inbound, guest=guest,
                                               gmail=mira, policy=policy, dry_run=dry_run)
        line["mailbox"] = "mira"
        key = {"send": "guest_replies_sent", "draft": "guest_replies_held",
               "label": "guest_replies_filed"}.get(line.get("action"))
        if key:
            summary[key] = summary.get(key, 0) + 1
        run.record(line)
        return line
    app = open_application_for_contact(inbound.get("from_email", ""))
    if app:
        line = _followup.handle_followup(thread=thread, inbound=inbound, app=app,
                                         gmail=mira, policy=policy, dry_run=dry_run)
        line["mailbox"] = "mira"
        run.record(line)
        return line
    if inbound.get("auto_submitted"):
        mira.add_label(thread_id, policy.processed_label)
        line.update(action="label", reason="autoresponder")
        run.record(line)
        return line
    classification = _classify.classify_thread(thread, mira.user)
    if classification.get("category") in ("guest_pitch", "guest_followup"):
        mira.add_label(thread_id, policy.hold_label)
        _guest_reply.tell_patrick(
            guest_name=classification.get("guest_name") or inbound.get("from_name") or "Someone",
            show_name="the network", inbound=inbound,
            reason=("the pitch came to my address directly, not to patrick@planetterrian.com, "
                    "so it has no conversation on file. Forward it to "
                    "patrick@planetterrian.com and I'll answer it from there"),
            suggestion="", thread_url=thread.get("url", ""), dry_run=dry_run)
        line.update(action="draft", reason="pitch sent to Mira's address")
    else:
        line.update(action="label", reason=f"category={classification.get('category')}")
    mira.add_label(thread_id, policy.processed_label)
    run.record(line)
    return line


def run_inbox(*, gmail: Optional[GmailClient] = None, policy: Optional[Policy] = None,
              dry_run: bool = False, limit: int = 50,
              mira_gmail: Optional[GmailClient] = None) -> Dict[str, Any]:
    policy = policy or load_policy()
    summary: Dict[str, Any] = {"mode": policy.mode, "dry_run": dry_run, "seen": 0,
                               "sent": 0, "drafted": 0, "skipped": 0, "failed": 0, "seen_processed": 0,
                               "by_show": {}, "errors": []}
    if policy.mode == "off":
        logger.info("PRODUCER_MODE=off: inbox job does nothing")
        return summary

    if gmail is None:
        gmail = GmailClient.from_env(dry_run=dry_run, processed_label=policy.processed_label)
        if mira_gmail is None:
            mira_gmail = GmailClient.for_mira(dry_run=dry_run,
                                              processed_label=policy.processed_label)
            summary["mira_mailbox"] = "connected" if mira_gmail else "not reachable"
    run = RunLog(enabled=not dry_run)
    run.start(notes=f"mode={policy.mode} limit={limit}")

    thread_ids = gmail.list_unprocessed_threads(policy.inbox_query, max_results=limit)
    summary["seen"] = len(thread_ids)
    logger.info("Producer inbox: %d unprocessed thread(s), mode=%s, dry_run=%s",
                len(thread_ids), policy.mode, dry_run)

    for tid in thread_ids:
        if summary["sent"] >= policy.max_sends_per_run:
            # Send cap reached: stop classifying entirely (each classification
            # costs a Grok call and every remaining pitch would only be
            # deferred anyway). The next tick starts fresh.
            summary["deferred"] = summary.get("deferred", 0) + (len(thread_ids) - summary["seen_processed"])
            logger.info("send cap %d reached; leaving %d thread(s) for the next tick",
                        policy.max_sends_per_run, len(thread_ids) - summary["seen_processed"])
            break
        summary["seen_processed"] = summary.get("seen_processed", 0) + 1
        try:
            process_thread(tid, gmail=gmail, policy=policy, run=run,
                           summary=summary, dry_run=dry_run)
        except Exception as exc:  # noqa: BLE001 — one thread never aborts the run
            logger.exception("thread %s failed: %s", tid, exc)
            summary["failed"] += 1
            summary["errors"].append({"thread_id": tid, "error": f"{type(exc).__name__}: {exc}"[:500]})

    if mira_gmail is not None:
        for tid in mira_gmail.list_unprocessed_threads(MIRA_INBOX_QUERY, max_results=limit):
            summary["seen"] += 1
            summary["seen_processed"] = summary.get("seen_processed", 0) + 1
            try:
                process_mira_thread(tid, mira=mira_gmail, main=gmail, policy=policy, run=run,
                                    summary=summary, dry_run=dry_run)
            except Exception as exc:  # noqa: BLE001 — one thread never aborts the run
                logger.exception("Mira's mailbox: thread %s failed: %s", tid, exc)
                summary["failed"] += 1
                summary["errors"].append({"thread_id": tid, "mailbox": "mira",
                                          "error": f"{type(exc).__name__}: {exc}"[:500]})

    run.finish(summary, summary["errors"])

    by = summary["by_show"]
    text = (f"Producer inbox: {summary['seen']} seen, {summary['sent']} invited "
            f"(age_of_ai {by.get('age_of_ai', 0)} / nerra_voices {by.get('nerra_voices', 0)}), "
            f"{summary['drafted']} drafted, {summary['skipped']} skipped, "
            f"{summary.get('followups_sent', 0)} follow-ups answered "
            f"({summary.get('approved', 0)} sent a booking link), "
            f"{summary.get('followups_held', 0)} awaiting Patrick, "
            f"guest emails: {summary.get('guest_replies_sent', 0)} answered by Mira / "
            f"{summary.get('guest_replies_held', 0)} for Patrick / "
            f"{summary.get('guest_replies_filed', 0)} filed")
    if summary["failed"]:
        text += f", {summary['failed']} FAILED"
    if dry_run:
        text = "[dry-run] " + text
    logger.info(text)
    if not dry_run:
        notify_operator(text, critical=bool(summary["failed"]))
    return summary


# ---------------------------------------------------------------------------
# Release held invites (Sept 6 2026: "invite everyone")
# ---------------------------------------------------------------------------

RELEASABLE_CATEGORIES = ("guest_pitch", "guest_followup")


def release_held(*, gmail: Optional[GmailClient] = None, policy: Optional[Policy] = None,
                 dry_run: bool = False, limit: int = 50) -> Dict[str, Any]:
    """Send the invites the Producer only drafted because of the old
    confidence gate or the guest_followup rule. Skips anything held for a
    real reason (money/legal, blocked domain, hold categories, Patrick
    already in the thread). Re-renders the invite from the stored
    classification, sends it in-thread, flips the row to ``sent`` and
    removes the stale Gmail draft."""
    policy = policy or load_policy()
    summary: Dict[str, Any] = {"considered": 0, "sent": 0, "skipped": 0, "failed": 0, "errors": []}
    if policy.mode != "auto":
        logger.info("PRODUCER_MODE=%s: release_held only runs in auto mode", policy.mode)
        return summary
    gmail = gmail or GmailClient.from_env(dry_run=dry_run, processed_label=policy.processed_label)
    rows = sb_select("guest_applications",
                     "source=eq.email&producer_action=eq.drafted&status=eq.invited"
                     "&select=id,name,show,publicist_name,publicist_email,email,email_thread_id,"
                     "producer_classification&order=producer_acted_at.asc&limit=200")
    for app in rows:
        if summary["sent"] >= limit:
            break
        summary["considered"] += 1
        cls = app.get("producer_classification") or {}
        try:
            reason = _release_block_reason(cls, app, policy)
            if reason:
                summary["skipped"] += 1
                logger.info("release: keep held %s (%s)", app.get("name"), reason)
                continue
            thread = gmail.get_thread(app["email_thread_id"])
            if already_replied(thread, gmail.user):
                summary["skipped"] += 1
                logger.info("release: keep held %s (thread already answered)", app.get("name"))
                continue
            inbound = _classify.latest_inbound(thread, gmail.user)
            if inbound is None:
                summary["skipped"] += 1
                continue
            body = render_invite(cls, inbound.get("from_name", ""), policy)
            gmail.send_reply(
                thread_id=thread["id"],
                to=inbound.get("from") or inbound.get("from_email", ""),
                subject=thread.get("subject") or inbound.get("subject", ""),
                body_text=body,
                in_reply_to=inbound.get("message_id", ""),
                references=inbound.get("references", ""),
            )
            gmail.delete_drafts_in_thread(thread["id"])
            if not dry_run:
                sb_update("guest_applications", f"id=eq.{app['id']}", {
                    "producer_action": "sent", "producer_acted_at": _now(),
                    "producer_last_outbound_at": _now()})
            summary["sent"] += 1
            logger.info("release: invited %s (%s)", app.get("name"), app.get("show"))
        except Exception as exc:  # noqa: BLE001
            logger.exception("release failed for %s: %s", app.get("id"), exc)
            summary["failed"] += 1
            summary["errors"].append({"application_id": app.get("id"),
                                      "error": f"{type(exc).__name__}: {exc}"[:400]})
    logger.info("release_held: %d considered, %d sent, %d kept held, %d failed",
                summary["considered"], summary["sent"], summary["skipped"], summary["failed"])
    return summary


def _release_block_reason(cls: Dict[str, Any], app: Dict[str, Any], policy: Policy) -> str:
    if cls.get("category") not in RELEASABLE_CATEGORIES:
        return f"category={cls.get('category')}"
    if cls.get("mentions_money_or_legal"):
        return "mentions money or legal"
    if float(cls.get("confidence") or 0.0) < policy.min_confidence:
        return f"confidence {float(cls.get('confidence') or 0.0):.2f} < {policy.min_confidence:.2f}"
    from pipelines.producer.policy import domain_blocked, sender_domain
    dom = sender_domain(app.get("publicist_email") or app.get("email") or "")
    if domain_blocked(dom, policy.never_auto_reply_domains):
        return f"domain {dom} never auto-replied"
    return ""


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Nerra Producer inbox job")
    ap.add_argument("--dry-run", action="store_true",
                    help="read Gmail and classify, but never send/draft/label/write")
    ap.add_argument("--limit", type=int, default=int(os.environ.get("PRODUCER_LIMIT", "50")),
                    help="max threads per run")
    ap.add_argument("--release-held", action="store_true",
                    help="send the invites previously held only for confidence / follow-up "
                         "reasons, then run the inbox as usual")
    args = ap.parse_args(argv)
    if args.release_held:
        release_held(dry_run=args.dry_run, limit=max(1, args.limit))
    summary = run_inbox(dry_run=args.dry_run, limit=max(1, args.limit))
    seen = summary["seen"]
    if seen and summary["failed"] * 2 > seen:
        logger.error("More than half of the threads failed: %s", summary["errors"])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
