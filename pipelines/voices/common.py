"""Shared plumbing for the Mira-hosted interview pipelines (The Age of AI,
Nerra Voices).

Every pipeline script imports this first. It provides:

* repo-root sys.path bootstrap (so ``engine.*`` and ``digests.xai_grok``
  import from a checkout regardless of CWD);
* a minimal Supabase REST client (service key; PostgREST conventions);
* transactional email via Resend or Postmark (whichever env var is set —
  spec §11.5 leaves the pick to the operator);
* Slack notification via the existing NOTIFICATION_WEBHOOK_URL pattern
  (falls back to SLACK_WEBHOOK);
* an LLM text call routed through the repo's shared Grok helper.

All functions fail loud (raise) unless documented otherwise — the GitHub
Actions job failing IS the alert channel for pipeline breakage.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import requests

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Registry import goes through the repo-root namespace path, NOT a bare
# ``import shows``: the repo already has a top-level ``shows/`` package
# (``shows.hooks.*``) and a bare import would shadow one or the other
# depending on sys.path order.
from pipelines.voices.shows import (  # noqa: E402,F401
    DEFAULT_SHOW, VoiceShow, get_show, show_for,
)

logger = logging.getLogger("nerra_voices")
logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                    format="%(asctime)s %(levelname)s %(message)s")

# Deprecated (September 2026): the pipeline is show-generic now — resolve
# the show per row with ``show_for(interview, app)``. Kept only so any
# out-of-tree import of the old constant keeps working; it is the DEFAULT
# show's name, never the current row's.
SHOW_NAME = get_show(DEFAULT_SHOW).name

ShowRef = Union[str, VoiceShow, None]


def resolve_show(show: ShowRef = None) -> VoiceShow:
    """Accept a slug, a :class:`VoiceShow`, or ``None`` (→ default show)."""
    if isinstance(show, VoiceShow):
        return show
    return get_show(show)


# ---------------------------------------------------------------------------
# Supabase REST (PostgREST) client
# ---------------------------------------------------------------------------

def _sb_base() -> str:
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    if not url:
        raise RuntimeError("SUPABASE_URL env var is required")
    return url + "/rest/v1"


def _sb_headers(*, prefer: str = "") -> Dict[str, str]:
    key = os.environ.get("SUPABASE_SERVICE_KEY", "")
    if not key:
        raise RuntimeError("SUPABASE_SERVICE_KEY env var is required")
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    return headers


def sb_select(table: str, query: str = "") -> List[Dict[str, Any]]:
    """``query`` is a raw PostgREST query string, e.g.
    ``status=eq.pending&scheduled_for=lte.2026-07-04T18:00:00Z``."""
    url = f"{_sb_base()}/{table}"
    if query:
        url += f"?{query}"
    resp = requests.get(url, headers=_sb_headers(), timeout=30)
    resp.raise_for_status()
    return resp.json()


def sb_insert(table: str, row: Dict[str, Any]) -> Dict[str, Any]:
    resp = requests.post(
        f"{_sb_base()}/{table}",
        headers=_sb_headers(prefer="return=representation"),
        json=row, timeout=30,
    )
    resp.raise_for_status()
    return resp.json()[0]


def sb_update(table: str, query: str, patch: Dict[str, Any]) -> List[Dict[str, Any]]:
    resp = requests.patch(
        f"{_sb_base()}/{table}?{query}",
        headers=_sb_headers(prefer="return=representation"),
        json=patch, timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


# ---------------------------------------------------------------------------
# Email (Resend or Postmark — spec §11.5)
# ---------------------------------------------------------------------------

# `or` rather than a default argument, deliberately. Sept 15 2026: the
# assemble workflow passes OPERATOR_EMAIL from a repository secret that was
# never set, so the env var existed and was empty — os.environ.get returned
# "" and the default never applied. Resend was handed {"to": [""]} and
# answered 422, which is how two finished episodes ended up with nobody
# told about either of them.
FROM_EMAIL = os.environ.get("VOICES_FROM_EMAIL") or "mira@nerranetwork.com"

# Sept 28 2026: every automated email comes from Mira, by name. The bare
# address showed up in inboxes as "mira" (or, from the Producer, as Patrick),
# and a guest could not tell who they were dealing with. The display name is
# forced here, whatever the secret holds, so no configuration can undo it.
MIRA_NAME = "Mira"


def mira_address() -> str:
    """Mira's bare address (mira@nerranetwork.com unless configured)."""
    m = re.search(r"<([^>]+)>", FROM_EMAIL)
    return (m.group(1) if m else FROM_EMAIL).strip()


def mira_from() -> str:
    """The From: header on everything automated: ``Mira <mira@...>``."""
    return f"{MIRA_NAME} <{mira_address()}>"


def mira_title(show: "ShowRef" = None) -> str:
    """The line under her name: "Host of The Age of AI, Nerra Network"."""
    try:
        name = resolve_show(show).name
    except Exception:  # noqa: BLE001 — a signature must never fail a send
        name = ""
    return f"Host of {name}, Nerra Network" if name else "Nerra Network"


def mira_signature_text(show: "ShowRef" = None) -> str:
    """Mira's sign-off for plain-text mail. One wording everywhere."""
    return f"Sincerely,\n\nMira\n{mira_title(show)}"


def mira_signature_html(show: "ShowRef" = None) -> str:
    """Mira's sign-off for HTML mail (safe to drop into a template)."""
    import html as _h
    # Oct 24 2026: the press kit and the sponsorship kit, quietly, under the
    # name in every email (engine.brand owns the addresses).
    try:
        from engine import brand as _brand
        kits = "<br>" + _brand.kits_signature_html()
    except Exception:  # noqa: BLE001 — a signature must never fail a send
        kits = ""
    return ('<p style="margin-top:1.4em">Sincerely,<br><br>Mira<br>'
            f'<span style="color:#4a5568;font-size:.9em">{_h.escape(mira_title(show))} · '
            '<a href="https://nerranetwork.com" style="color:#4a5568">nerranetwork.com</a>'
            f'{kits}</span></p>')


def kits_html(purpose: str = "share", show: "ShowRef" = None) -> str:
    """engine.brand's kits paragraph for HTML mail ("" if it cannot load)."""
    try:
        from engine import brand as _brand
        return _brand.kits_html(purpose)
    except Exception:  # noqa: BLE001 — the kits are a courtesy, never a blocker
        logger.exception("kits paragraph unavailable")
        return ""


# Oct 1 2026 (Patrick, after Jonathan Bautista's interview fell back to a
# phone call and dropped): every guest email that leads up to an interview
# says the same two things in the same words. Why the computer studio with
# headphones and a good microphone is worth it, and exactly how to get in.
# The Worker's booking email carries a copy (GUEST_AUDIO_HTML in
# workers/voices/src/index.ts); keep the two in step.
GUEST_AUDIO_HTML = (
    '<p style="background:#f0fdfa;border-left:4px solid #0f766e;padding:.7em 1em">'
    "<strong>For the best sound:</strong> please join from a computer, wearing "
    "headphones or earbuds, ideally with a good microphone. A computer with headphones "
    "and a good microphone sounds clear and full, and listeners tell us those are the "
    "interviews they enjoy most. AirPods or a headset connected to your computer work well, and a "
    "USB microphone is even better. Headphones also stop your microphone picking up my "
    "voice from your speakers; without them my questions end up in your recording as if "
    "you had said them.</p>"
)


def guest_audio_html():
    """The audio paragraph, safe to drop into a Jinja template."""
    from markupsafe import Markup
    return Markup(GUEST_AUDIO_HTML)


def studio_steps_html(studio_link: str, *, phone_fallback: bool = True):
    """The three steps into the studio, numbered, and what to do if the
    computer won't cooperate (``phone_fallback``: the phone's BROWSER, never a
    phone call, Oct 27 2026). Safe to drop into a Jinja template."""
    import html as _h
    from markupsafe import Markup
    link = _h.escape(studio_link or "", quote=True)
    out = ("<p><strong>On the day, three steps and we're on:</strong></p><ol>"
           f'<li>Open <a href="{link}">your studio link</a> on your computer, up to fifteen '
           "minutes before we start.</li>"
           "<li>Press <strong>Check my microphone</strong> and read the sentence out loud "
           "until it says <strong>Sounds good</strong>.</li>"
           "<li>Press <strong>Join your interview</strong>. You're in when you hear me "
           "say hello.</li></ol>")
    if phone_fallback:
        # Oct 27 2026: phone interviews are gone (Patrick: the sound is too
        # poor). The Worker's studioStepsHtml carries the same words.
        out += ("<p>If your computer gives you trouble, open the same link on your phone, "
                "earbuds in: it's the same studio and sounds just as good. If neither works, "
                "the studio has a button to pick another time, so nothing is lost. Interviews "
                "happen in the studio only, not by phone call, because a phone line sounds too "
                "thin for the show.</p>")
    return Markup(out)


OPERATOR_EMAIL = os.environ.get("OPERATOR_EMAIL") or "patricknovak1@gmail.com"
# Sept 21 2026: Mira runs the correspondence end to end and Patrick reads it
# at both addresses — the Gmail he lives in and the Planetterrian one that is
# archived with the rest of the business. Every cc_operator=True mail goes to
# both, so "copy Patrick" cannot quietly mean one of them.
OPERATOR_CC = [a.strip() for a in (
    os.environ.get("OPERATOR_CC") or "patrick@planetterrian.com").split(",")
    if a.strip()]

# Oct 8 2026 (Patrick): Dan Perra is copied on guest correspondence as well.
# A cc_operator mail to a guest copies these too unless the caller says
# otherwise (the Producer's pitch threads with publicists do). Mirrors
# guestTeamCc in workers/voices/src/index.ts. Set GUEST_CC empty for nobody.
GUEST_CC = [a.strip() for a in (
    os.environ.get("GUEST_CC", "perra.dan@gmail.com")).split(",") if "@" in a]


def interview_subject(interview: Optional[dict], app: Optional[dict],
                      for_guest: bool = True, limit: int = 280) -> str:
    """One line on what the conversation is about (Oct 8 2026, Patrick:
    booking mail says it). The guest's own topics or the pitch read better to
    the guest than our third-person thesis; for Patrick the thesis comes first.
    Mirrors interviewSubject in workers/voices/src/index.ts."""
    app, interview = app or {}, interview or {}
    topics = app.get("topics")
    if isinstance(topics, str):
        try:
            topics = json.loads(topics)
        except ValueError:
            topics = [topics]
    items = [str(t).strip() for t in (topics if isinstance(topics, list) else [])
             if str(t or "").strip() and str(t).strip() != "[object Object]"]
    from_topics = "; ".join(items[:3])
    pitch = str(app.get("pitch_summary") or "").strip()
    thesis = str(interview.get("episode_thesis") or "").strip()
    order = [from_topics, pitch, thesis] if for_guest else [thesis, pitch, from_topics]
    pick = next((t for t in order if t), "")
    if len(pick) <= limit:
        return pick
    cut = pick[:limit]
    return cut[:cut.rfind(" ")].rstrip(";,: ") + "…"


# Oct 9 2026 (Piper Martz): the no-show email went out with href="" because
# the fire workflow never had CALCOM_BOOKING_URL, and she had missed a
# closing session, which books on its own page. The show's own Cal.com pages
# (shows/<slug>.yaml) are the defaults now; the env vars still override. A
# guest never gets a link that goes nowhere.
def booking_url(show: ShowRef = None, closing: bool = False) -> str:
    """Where a guest picks a (new) time for ``show``. Never empty."""
    s, default = resolve_show(show), resolve_show(None)
    if closing:
        return (os.environ.get("CALCOM_BOOKING_URL_CLOSING", "").strip()
                or getattr(s, "closing_booking_url", "") or default.closing_booking_url)
    env = ("CALCOM_BOOKING_URL" if s.slug == default.slug
           else f"CALCOM_BOOKING_URL_{s.slug.upper()}")
    return (os.environ.get(env, "").strip() or getattr(s, "booking_url", "")
            or os.environ.get("CALCOM_BOOKING_URL", "").strip() or default.booking_url)


def is_closing(interview: Optional[dict]) -> bool:
    return ((interview or {}).get("session_kind") or "interview") == "closing"


def missed_email(interview: dict, app: dict, show: Any, guest_name: str) -> "tuple[str, str]":
    """Mira's "sorry we missed each other" mail, for the studio and the
    phone no-show alike: the right booking page (the closing page for a
    closing session), what the interview is about, and never an empty link."""
    closing = is_closing(interview)
    subject = (f"Sorry we missed each other: pick a new time for your {show.name} closing session"
               if closing else f"Sorry we missed each other: pick a new time for {show.name}")
    html = render_email("voices_interview_reminder.j2", show=show, guest_name=guest_name,
                        missed=True, closing=closing,
                        booking_url=booking_url(show, closing=closing),
                        subject_line=interview_subject(interview, app))
    return subject, html


# Phase 2 co-host (Sept 2026): Patrick sits in the room as co-host on
# every Mira interview. His display name lives in ONE env var so the
# prompt, the transcript labels and the editorial passes all agree.
COHOST_NAME_DEFAULT = "Patrick Novak"


def to_e164(raw: str, default_country: str = "1") -> str:
    """Normalise a human-typed phone number to E.164, or "" if unusable.

    Sept 10 2026 (Matt Davis): guests type their number however they like —
    his was stored as "7737240695". Voximplant answered every send with
    "'destination' parameter is invalid" (code 423), so his reminder SMS
    never went out AND the automatic phone fallback would have failed too.
    Nothing normalised the number between the application form and the API.
    """
    digits = re.sub(r"[^\d+]", "", str(raw or "").strip())
    if not digits:
        return ""
    if digits.startswith("+"):
        rest = re.sub(r"\D", "", digits[1:])
        return ("+" + rest) if 8 <= len(rest) <= 15 else ""
    digits = re.sub(r"\D", "", digits)
    if len(digits) == 10:                       # 7737240695 → +17737240695
        return "+" + default_country + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    # 00-prefixed international (0044…) or a plain international number.
    if digits.startswith("00") and 10 <= len(digits) <= 17:
        return "+" + digits[2:]
    return "+" + digits if 8 <= len(digits) <= 15 else ""


def operator_phone() -> str:
    """E.164 operator number for the host-link SMS (empty = no SMS)."""
    return to_e164(os.environ.get("OPERATOR_PHONE", ""))


def cohost_name() -> str:
    """Full co-host name for prompts/emails (env COHOST_NAME)."""
    return os.environ.get("COHOST_NAME", "").strip() or COHOST_NAME_DEFAULT


def cohost_label() -> str:
    """First name — the transcript speaker label (``Patrick:``)."""
    return cohost_name().split()[0]


def package_review_token(package_id: str, admin_token: Optional[str] = None) -> str:
    """Per-package gate-1 token; safe to put in an email.

    Must stay byte-for-byte identical to ``packageReviewToken()`` in the
    Worker: ``hex(HMAC_SHA256(admin_token, "nerra-review:" + id))[:40]``.
    It opens exactly one editorial package and grants nothing else.
    """
    import hashlib
    import hmac
    token = (admin_token if admin_token is not None
             else os.environ.get("ADMIN_TOKEN", "")).strip()
    if not token:
        raise RuntimeError("ADMIN_TOKEN is required to derive review tokens")
    digest = hmac.new(token.encode("utf-8"),
                      f"nerra-review:{package_id}".encode("utf-8"),
                      hashlib.sha256).hexdigest()
    return digest[:40]


# Something between us and Gmail decodes our HTML as quoted-printable
# without our ever having encoded it, so an "=" inside a link is eaten
# together with the two characters after it: "?interview=89fbb824..."
# arrived as "?interview\ufffdfbb824...", and "?token=09447945..." as
# "?token<TAB>447945...". Every link with a query string has been broken
# in Patrick's inbox since the start. An HTML numeric entity survives that
# decode untouched and the browser turns it back into "=" when the link is
# clicked, so we spell "=" that way inside URLs and nowhere else.
_URL_IN_HTML = re.compile(r"https?://[^\s\"'<>]+")


def email_safe_html(html: str) -> str:
    return _URL_IN_HTML.sub(lambda m: m.group(0).replace("=", "&#61;"), html or "")


def mask_email(addr: Any) -> str:
    """An address as it may appear in a log: first letter, stars, the domain.

    The repo is public, so its Actions logs are public; a guest's or a
    publicist's full address never goes into one (security audit 2026-12-01).
    """
    text = str(addr or "")
    if "@" not in text:
        return "***" if text else ""
    local, _, domain = text.rpartition("@")
    return local[:1] + "***@" + domain


def send_email(to: str, subject: str, html_body: str,
               cc_operator: bool = False, cc: Optional[List[str]] = None,
               *, text_body: Optional[str] = None,
               headers: Optional[Dict[str, str]] = None,
               cc_guest_team: Optional[bool] = None) -> None:
    """Send mail as Mira. ``cc_operator=True`` copies Patrick — the July
    2026 oversight process: Mira runs guest comms, the operator sees
    everything without being in the critical path. ``cc`` copies anyone
    else (a publicist, say); empties and duplicates are dropped."""
    to = (to or "").strip()
    if "@" not in to:
        # Better to say which address is missing than to let the provider
        # answer 422 about a payload nobody can see.
        raise RuntimeError(
            f"refusing to send {subject!r}: recipient is {to!r}. Check "
            "OPERATOR_EMAIL — an empty repository secret reads as an empty "
            "string, not as unset.")
    resend_key = os.environ.get("RESEND_API_KEY", "")
    postmark_token = os.environ.get("POSTMARK_TOKEN", "")
    html_body = email_safe_html(html_body)
    payload: dict = {"from": mira_from(), "to": [to], "subject": subject,
                     "reply_to": mira_address()}
    if html_body:
        payload["html"] = html_body
    if text_body:
        payload["text"] = text_body
    if headers:
        # In-Reply-To / References: a reply Mira sends lands in the same
        # thread as the message it answers (the Producer's replies).
        payload["headers"] = {k: v for k, v in headers.items() if v}
    copies: List[str] = []
    if cc_operator:
        copies.append(OPERATOR_EMAIL)
        copies.extend(OPERATOR_CC)
    if cc_operator if cc_guest_team is None else cc_guest_team:
        copies.extend(a for a in GUEST_CC if a.lower() not in {c.lower() for c in copies})
    for addr in cc or []:
        addr = (addr or "").strip()
        if "@" in addr and addr.lower() != to.lower() \
                and addr.lower() not in {c.lower() for c in copies}:
            copies.append(addr)
    copies = [c for c in copies if c.lower() != to.lower()]
    if copies:
        payload["cc"] = copies
    if resend_key:
        resp = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {resend_key}"},
            json=payload,
            timeout=30,
        )
    elif postmark_token:
        resp = requests.post(
            "https://api.postmarkapp.com/email",
            headers={"X-Postmark-Server-Token": postmark_token,
                     "Content-Type": "application/json"},
            json={"From": mira_from(), "To": to, "ReplyTo": mira_address(),
                  "Subject": subject,
                  **({"HtmlBody": html_body} if html_body else {}),
                  **({"TextBody": text_body} if text_body else {}),
                  **({"Headers": [{"Name": k, "Value": v} for k, v in (headers or {}).items() if v]}
                     if headers else {}),
                  **({"Cc": ", ".join(copies)} if copies else {})},
            timeout=30,
        )
    else:
        raise RuntimeError(
            "Neither RESEND_API_KEY nor POSTMARK_TOKEN is set — cannot send "
            f"email to {mask_email(to)!r} ({subject!r})"
        )
    resp.raise_for_status()
    logger.info("Email sent to %s: %s", mask_email(to), subject)


# Sept 30 2026: every time Patrick or a guest reads is in the network's zone
# (Vancouver), with the guest's own clock alongside when we know it.
# Mirrors pacificTime() in workers/voices/src/index.ts.
# Nov 4 2026: B.C. stays on UTC-7 all year from Nov 1 2026 (tzdata 2026c:
# America/Vancouver is "MST"), so Vancouver is no longer "Pacific Time" —
# California guests read "9:30 AM Pacific Time (8:30 AM PST where you are)".
# The label is the city, the computation stays the zone.
VANCOUVER_LABEL = "Vancouver time"
PACIFIC_TZ = "America/Vancouver"


def pacific_time(iso: Any, guest_tz: Optional[str] = None, *,
                 date_only: bool = False) -> str:
    """"Monday, October 5 at 1:45 PM Vancouver time", plus "(4:45 PM EDT where
    you are)" when the guest's zone is known and differs. "" if unparseable."""
    import datetime as _dt
    from zoneinfo import ZoneInfo
    try:
        t = _dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return ""
    if t.tzinfo is None:
        t = t.replace(tzinfo=_dt.timezone.utc)
    p = t.astimezone(ZoneInfo(PACIFIC_TZ))
    day = f"{p:%A}, {p:%B} {p.day}"
    if date_only:
        return day

    def clock(x):
        return f"{x.hour % 12 or 12}:{x:%M} {'AM' if x.hour < 12 else 'PM'}"
    out = f"{day} at {clock(p)} {VANCOUVER_LABEL}"
    if guest_tz:
        try:
            g = t.astimezone(ZoneInfo(str(guest_tz)))
            if g.utcoffset() != p.utcoffset():
                other_day = "" if g.date() == p.date() else f"{g:%A} "
                out += f" ({other_day}{clock(g)} {g.tzname()} where you are)"
        except Exception:  # noqa: BLE001 — an unknown zone never breaks a mail
            pass
    return out


def guest_agenda_block(app: Optional[Dict[str, Any]]) -> str:
    """The subject the guest came for, and the points they asked to cover.

    Sept 29 2026, Chad Law: he came to discuss The Velvet Monopoly and the
    conversation followed his last sentence into biography and a tangent,
    and never came back. His publicist asked for a re-record. The guest's
    subject is the spine of the hour; the points they send are destinations
    Mira reaches in her own words, not a script she reads.

    ``guest_applications.guest_agenda`` = {topic, points: [..]} (from the
    guest by email, filed by the Producer, or set by hand). Without it the
    stated topics and the pitch summary still name the subject."""
    app = app or {}
    agenda = app.get("guest_agenda") if isinstance(app.get("guest_agenda"), dict) else {}
    topic = " ".join(str(agenda.get("topic") or "").split())
    if not topic:
        topics = app.get("topics") if isinstance(app.get("topics"), list) else []
        topic = "; ".join(str(t).strip() for t in topics if str(t).strip())[:400]
    if not topic:
        topic = " ".join(str(app.get("pitch_summary") or "").split())[:400]
    points = [" ".join(str(p).split())[:400] for p in (agenda.get("points") or [])
              if str(p).strip()][:8]
    if not topic and not points:
        return ""
    out = "\nTHE SUBJECT THEY CAME FOR"
    out += f": {topic}\n" if topic else "\n"
    out += ("This is the spine of the hour. Everything else, their story "
            "included, is there to get deeper into it.\n")
    if points:
        out += ("They asked for these to be covered. Every one is reached before "
                "the closing round, in your own words and in whatever order the "
                "conversation allows. They are destinations, not a script: never "
                "read them out, number them or mention that they were sent. Stay "
                "with each long enough for a complete answer.\n"
                + "\n".join(f"- {p}" for p in points) + "\n")
    return out


def guest_notes_block(app: Optional[Dict[str, Any]]) -> str:
    """What the guest wrote to Mira before the interview, for her prompt.

    Sept 28 2026, Elliot Justin: he answered the prep brief with the point
    he most wanted to make (venous leak, not arterial insufficiency, is the
    leading cause) and the Producer answered him as if he were a publicist.
    What a guest sends between booking and the call is the best research
    there is. The Producer files it on the application (``guest_notes``),
    and it reaches Mira here, in the guest's own words."""
    notes = (app or {}).get("guest_notes") or []
    if not isinstance(notes, list):
        return ""
    lines = []
    for n in notes[-6:]:
        text = " ".join(str((n or {}).get("text") or "").split())
        if text:
            lines.append(f"- {text[:900]}")
    if not lines:
        return ""
    return ("\nWHAT THE GUEST SENT YOU BEFORE THE CALL (by email, in reply to your "
            "messages). They took the trouble to write it; bring it into the "
            "conversation, ideally early, and let them make the point in their "
            "own words:\n" + "\n".join(lines) + "\n")


def show_email_context(show: ShowRef = None,
                       interview_id: str = "") -> Dict[str, Any]:
    """The show-branding variables every ``templates/email/voices_*.j2``
    template reads: show_name, show_short_label, brand_color, studio_url,
    apply_url, page_url, sign_off (+ show_slug, closing_question)."""
    s = resolve_show(show)
    return {
        "show_slug": s.slug,
        "show_name": s.name,
        "show_short_label": s.short_label,
        "brand_color": s.brand_color,
        "studio_url": s.studio_url(interview_id or ""),
        "apply_url": s.apply_url,
        "page_url": s.page_url,
        "sign_off": s.sign_off,
        # Mira's signature as markup, for `{{ signature }}` in templates.
        "signature": _markup(mira_signature_html(s)),
        # Oct 24 2026: the press kit and sponsorship kit paragraph, for a
        # template that has a natural place for it ({{ kits_intro }} for
        # someone meeting the network, {{ kits_share }} after recording).
        "kits_intro": _markup(kits_html("intro", s)),
        "kits_share": _markup(kits_html("share", s)),
        "closing_question": s.closing_question,
    }


def _markup(html: str):
    try:
        from markupsafe import Markup
        return Markup(html)
    except ImportError:  # pragma: no cover — jinja2 always ships markupsafe
        return html


def render_email(template_name: str, show: ShowRef = None,
                 **context: Any) -> str:
    """Render a templates/email/*.j2 template with jinja2.

    ``show`` (slug or :class:`VoiceShow`; ``None`` → the default show)
    injects the show branding fields — see :func:`show_email_context`.
    Explicit kwargs win over the injected fields. ``interview_id`` in the
    context is used to build a per-interview ``studio_url``.
    """
    from jinja2 import Environment, FileSystemLoader, select_autoescape
    env = Environment(
        loader=FileSystemLoader(str(ROOT / "templates" / "email")),
        autoescape=select_autoescape(["html", "j2"]),
    )
    merged = show_email_context(show, str(context.get("interview_id") or ""))
    merged.update(context)
    return env.get_template(template_name).render(**merged)


# ---------------------------------------------------------------------------
# Slack / operator notification
# ---------------------------------------------------------------------------

def notify_operator(text: str, *, critical: bool = False) -> None:
    """Best-effort Slack ping (never raises — the pipeline result matters
    more than the ping)."""
    url = (os.environ.get("SLACK_WEBHOOK", "")
           or os.environ.get("NOTIFICATION_WEBHOOK_URL", ""))
    if not url:
        logger.warning("No Slack webhook configured — notification dropped: %s", text)
        return
    prefix = ":rotating_light: " if critical else ":studio_microphone: "
    try:
        requests.post(url, json={"text": prefix + text}, timeout=15).raise_for_status()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Slack notify failed (non-fatal): %s", exc)


# ---------------------------------------------------------------------------
# LLM helper
# ---------------------------------------------------------------------------

def llm(prompt: str, *, temperature: float = 0.5, max_tokens: int = 3500,
        web_search: bool = False, step: str = "voices_llm", model: str = "") -> str:
    """One model call. Returns the text; the usage goes to the run's
    credit tracker (``pipelines/voices/costs.py``) under ``step``. ``model``
    names another than the network's default for one step (Dec 26 2026).

    Nov 3 2026: this unpacked ``(text, _meta)`` and dropped the meta, so
    every editorial pass, grade, brief and edit the show ever ran was billed
    and recorded nowhere. ``costs.record_llm`` normalises the SDK usage
    object first — ``engine.tracking.record_llm_usage_from_meta`` requires a
    dict and otherwise returns False silently, the $0 path.
    """
    from digests.xai_grok import grok_generate_text
    text, meta = grok_generate_text(
        prompt=prompt, temperature=temperature, max_tokens=max_tokens,
        enable_web_search=web_search, **({"model": model} if model else {}),
    )
    try:
        try:
            import costs
        except ImportError:  # imported as pipelines.voices.common (the producer)
            from pipelines.voices import costs
        costs.record_llm(step, meta)
    except Exception:  # noqa: BLE001 — accounting never breaks a call
        logger.debug("LLM usage not recorded", exc_info=True)
    return (text or "").strip()


def _brand_spoken_claim() -> str:
    """engine.brand.MIRA_SPOKEN_CLAIM, imported lazily so the Voices
    pipeline's import graph stays independent of the site engine."""
    from engine.brand import MIRA_SPOKEN_CLAIM
    return MIRA_SPOKEN_CLAIM


def show_prompt_subs(show: ShowRef = None) -> Dict[str, str]:
    """The show tokens every prompt may use: {{show_name}}, {{show_slug}},
    {{show_short_label}}, {{show_premise}}, {{opening_line}},
    {{closing_question}} — plus the Phase 2 co-host tokens {{cohost_name}}
    (always filled) and {{cohost_block}} (empty unless the caller passes
    the block; see fire_interviews.compile_mira_prompt)."""
    s = resolve_show(show)
    return {
        "show_name": s.name,
        "show_slug": s.slug,
        "show_short_label": s.short_label,
        "show_premise": s.premise,
        "opening_line": s.opening_line,
        "closing_question": s.closing_question,
        "cohost_name": cohost_name(),
        "cohost_block": "",
        # Nov 3 2026: the one clause she may speak about what the show is;
        # engine.brand owns it (the prompts had typed a broader claim).
        "mira_spoken_claim": _brand_spoken_claim(),
    }


def load_prompt(template: str, show: ShowRef = None, **subs: Any) -> str:
    """Load pipelines/voices/prompts/<template> and substitute {{token}} vars.

    ``show`` (slug or :class:`VoiceShow`; ``None`` → the default show)
    picks the per-show override via :meth:`VoiceShow.prompt_path` (falls
    back to the shared prompt) and pre-fills the show tokens from
    :func:`show_prompt_subs`. Explicit ``subs`` win over those.

    First param is deliberately NOT called ``name``: callers pass a
    ``name=<guest name>`` substitution kwarg, which collided with the old
    positional param and made every generate_brief call a TypeError
    (latent since launch — surfaced July 17 2026 on the first real brief).
    """
    s = resolve_show(show)
    text = s.prompt_path(template).read_text(encoding="utf-8")
    merged: Dict[str, Any] = dict(show_prompt_subs(s))
    merged.update(subs)
    for key, value in merged.items():
        # Oct 5 2026: a guest with no title on file was introduced to Mira as
        # "Scott Pulcini, None". A missing value is an empty one.
        text = text.replace("{{" + key + "}}", "" if value is None else str(value))
    return text


def guest_details(app: Dict[str, Any]) -> str:
    """", title at organization" after a guest's name, leaving out whatever
    is not on file ("" when nothing is)."""
    title = str(app.get("title") or "").strip()
    org = str(app.get("organization") or "").strip()
    title = "" if title.lower() == "none" else title
    org = "" if org.lower() == "none" else org
    if title and org:
        return f", {title} at {org}"
    if title:
        return f", {title}"
    return f" ({org})" if org else ""


# ---------------------------------------------------------------------------
# R2 storage (env-driven wrapper over engine.storage.upload_to_r2)
# ---------------------------------------------------------------------------

def _r2_config() -> Dict[str, str]:
    """Bucket + credentials shared by upload/download/read.

    Env names follow the NETWORK standard (R2_ACCESS_KEY_ID /
    R2_SECRET_ACCESS_KEY — see docs/env_var_inventory.md and the existing
    GitHub secrets); the launch code invented R2_ACCESS_KEY/R2_SECRET_KEY
    names that exist nowhere, which failed the first real post-interview
    run (July 17 2026). Old names kept as fallbacks. Bucket/public-base
    default to the network audio bucket like shows/_defaults.yaml.
    """
    bucket = (os.environ.get("VOICES_R2_BUCKET", "")
              or os.environ.get("R2_BUCKET", "")
              or "podcast-audio")
    endpoint = os.environ.get("R2_ENDPOINT_URL", "")
    access = (os.environ.get("R2_ACCESS_KEY_ID", "")
              or os.environ.get("R2_ACCESS_KEY", ""))
    secret = (os.environ.get("R2_SECRET_ACCESS_KEY", "")
              or os.environ.get("R2_SECRET_KEY", ""))
    if not all([bucket, endpoint, access, secret]):
        raise RuntimeError(
            "R2 env vars missing (R2_ENDPOINT_URL/R2_ACCESS_KEY_ID/"
            "R2_SECRET_ACCESS_KEY) — cannot store interview audio"
        )
    return {"bucket": bucket, "endpoint": endpoint,
            "access": access, "secret": secret}


def _r2_client():
    """boto3 S3 client with the same credentials/config as
    ``engine.storage.upload_to_r2`` (which builds its own per call)."""
    import boto3
    from botocore.config import Config as BotoConfig
    cfg = _r2_config()
    return boto3.client(
        "s3",
        endpoint_url=cfg["endpoint"],
        aws_access_key_id=cfg["access"],
        aws_secret_access_key=cfg["secret"],
        config=BotoConfig(signature_version="s3v4",
                          retries={"max_attempts": 3, "mode": "adaptive"}),
    ), cfg["bucket"]


def r2_upload(local_path: Path, remote_key: str, content_type: str = "") -> str:
    """Upload to the network's R2 audio bucket; returns the public URL.

    Uses the same env vars as the show pipeline (R2_* — see
    docs/env_var_inventory.md). VOICES_R2_BUCKET overrides the bucket for
    raw-interview segregation if the operator wants one.
    """
    from engine.storage import upload_to_r2
    cfg = _r2_config()
    return upload_to_r2(
        Path(local_path), remote_key,
        bucket=cfg["bucket"], endpoint_url=cfg["endpoint"],
        access_key=cfg["access"], secret_key=cfg["secret"],
        public_base_url=(os.environ.get("R2_PUBLIC_BASE_URL", "")
                         or "https://audio.nerranetwork.com"),
        content_type=content_type,
    )


def r2_download(remote_key: str, local_path: Path) -> Path:
    """Download one R2 object (by KEY, not URL) to ``local_path``.

    Phase 2 co-host: the studio page's local browser recording lands in R2
    via the Worker's ``VOICES_R2`` binding (bucket ``podcast-audio``, keys
    ``<r2_prefix>/local/<run_id>/<role>/<seq>.webm``); the objects are not
    necessarily public, so the pipeline reads them with its own
    credentials. Raises on a missing key (callers decide the fallback).
    """
    s3, bucket = _r2_client()
    local_path = Path(local_path)
    local_path.parent.mkdir(parents=True, exist_ok=True)
    logger.info("Downloading r2://%s/%s → %s", bucket, remote_key, local_path.name)
    s3.download_file(bucket, remote_key, str(local_path))
    return local_path


def r2_list(prefix: str, limit: int = 5000) -> List[str]:
    """Every key under ``prefix`` (paged)."""
    s3, bucket = _r2_client()
    keys: List[str] = []
    token = None
    while len(keys) < limit:
        kwargs = {"Bucket": bucket, "Prefix": prefix, "MaxKeys": 1000}
        if token:
            kwargs["ContinuationToken"] = token
        page = s3.list_objects_v2(**kwargs)
        keys += [o["Key"] for o in page.get("Contents", [])]
        if not page.get("IsTruncated"):
            break
        token = page.get("NextContinuationToken")
    return keys


def r2_put_json(remote_key: str, obj: Any) -> None:
    s3, bucket = _r2_client()
    s3.put_object(Bucket=bucket, Key=remote_key, Body=json.dumps(obj, indent=2).encode(),
                  ContentType="application/json")


def r2_read_json(remote_key: str) -> Optional[Any]:
    """Read + parse a JSON object from R2; ``None`` when the key is absent
    (a local-recording manifest that never got written = no upload-done)."""
    s3, bucket = _r2_client()
    try:
        obj = s3.get_object(Bucket=bucket, Key=remote_key)
    except Exception as exc:  # noqa: BLE001 — NoSuchKey and friends
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
        if code in ("NoSuchKey", "404", "NotFound") or "NoSuchKey" in str(exc):
            return None
        raise
    return json.loads(obj["Body"].read().decode("utf-8"))


# ---------------------------------------------------------------------------
# Misc
# ---------------------------------------------------------------------------

def new_review_token() -> str:
    import secrets
    return secrets.token_urlsafe(32)


def parse_json_lenient(text: str) -> Any:
    """Parse LLM JSON output, tolerating a fenced code block wrapper."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    return json.loads(text)


# ---------------------------------------------------------------------------
# Show memory (July 24 2026) — the interview shows run OUTSIDE run_show,
# so the network's digest-driven narrative memory never fires for them.
# This is their memory surface: the committed episode record, injected
# into brief / thesis / narration prompts so each show behaves like a
# chronicle (continuity, callbacks, no retreading) instead of isolated
# one-offs. Memory is PER SHOW — an Age of AI brief never sees Nerra
# Voices episodes and vice versa.
# ---------------------------------------------------------------------------

def episode_memory_block(limit: int = 10, show: ShowRef = None) -> str:
    """Published-episode memory for prompt injection ({{show_memory}}).

    Reads the show's committed summaries JSON
    (:attr:`VoiceShow.summaries_path`, e.g.
    ``digests/age_of_ai/summaries_age_of_ai.json``) — the durable record of
    what the show has already aired (guest, date, episode framing). Returns
    a labeled block, or ``""`` when no episodes exist yet / on any failure
    — memory must never block an interview.
    """
    try:
        path = resolve_show(show).summaries_path
        if not path.exists():
            return ""
        data = json.loads(path.read_text(encoding="utf-8"))
        episodes = data.get("episodes") or data.get("summaries") or []
        rows = []
        for ep in episodes:
            if not isinstance(ep, dict):
                continue
            num = ep.get("episode") or ep.get("episode_num")
            title = (ep.get("title") or ep.get("hook") or "").strip()
            date = str(ep.get("date") or "")[:10]
            if num and title:
                rows.append((int(num), date, title))
        if not rows:
            return ""
        rows.sort(reverse=True)
        lines = [f"- Ep{n} ({d}): {t}" for n, d, t in rows[:limit]]
        return (
            "THE SHOW'S CHRONICLE SO FAR (episodes already published — do "
            "not retread ground these covered, and never restate an "
            "existing episode's angle as a thesis; a brief, respectful "
            "callback to an earlier episode is welcome when this guest's "
            "world genuinely connects to one):\n" + "\n".join(lines)
        )
    except Exception as exc:  # noqa: BLE001 — memory must never block
        logger.warning("episode_memory_block failed (non-fatal): %s", exc)
        return ""


# ---------------------------------------------------------------------------
# Guest links
#
# A guest's own links are the one thing an episode can give back to them, and
# until Sept 13 2026 they were collected on the application, handed to the
# research pass, and then dropped. They reach the show notes, the feed, the
# site and Mira's sign-off now, which means they have to survive the two
# shapes the column is actually written in: {"raw": "a.com, b.com"} from the
# apply form, and {"urls": [...]} from the producer inbox. Older rows may
# also carry the documented {"website": ..., "twitter": ...} shape.

_LINK_LABELS = {
    "website": "Website", "site": "Website", "homepage": "Website",
    "product": "Product", "app": "App", "demo": "Demo", "docs": "Docs",
    "twitter": "X", "x": "X", "linkedin": "LinkedIn", "github": "GitHub",
    "youtube": "YouTube", "substack": "Substack", "blog": "Blog",
    "scholar": "Google Scholar", "company": "Company",
    "instagram": "Instagram", "tiktok": "TikTok", "facebook": "Facebook",
    "threads": "Threads", "bluesky": "Bluesky", "bsky": "Bluesky",
    "company_linkedin": "LinkedIn (company)", "book": "Book",
}
_SOCIAL_HOSTS = ("twitter.com", "x.com", "linkedin.com", "facebook.com",
                 "instagram.com", "threads.net", "bsky.app", "mastodon",
                 "tiktok.com", "youtube.com")


_HANDLE_HOSTS = {"twitter": "https://x.com/", "x": "https://x.com/",
                 "github": "https://github.com/",
                 "instagram": "https://instagram.com/"}


def _clean_url(value: Any, hint: str = "") -> str:
    text = str(value or "").strip().strip(",;")
    if text.startswith("@") and hint.lower() in _HANDLE_HOSTS:
        return _HANDLE_HOSTS[hint.lower()] + text[1:]
    if not text or " " in text.strip():
        text = text.split()[0] if text.split() else ""
    if not text:
        return ""
    # A phone capitalises the first letter: "Https://acme.com" was printed as
    # "https://Https://acme.com" (Dec 27 2026).
    text = re.sub(r"^https?://", lambda m: m.group(0).lower(), text, flags=re.I)
    if not text.startswith(("http://", "https://")):
        if "." not in text or text.startswith("@"):
            return ""
        text = "https://" + text
    return text.rstrip("/.,")


def _label_for(url: str, hint: str = "") -> str:
    host = re.sub(r"^https?://(www\.)?", "", url).split("/")[0].lower()
    if hint:
        # A guest's own site is best announced as its domain: "gopippa.ai"
        # tells a listener where they are going; "Website" does not.
        # Oct 25 2026: the profile page on their company's site reads the
        # same way, "aampe.com" rather than "Company Profile".
        if hint.lower() in ("website", "site", "homepage", "company_profile"):
            return host
        return _LINK_LABELS.get(hint.lower(), hint.replace("_", " ").title())
    # Match whole host labels, not substrings: "example.com" contains "x"
    # and was being announced to listeners as the guest's X profile.
    parts = host.split(".")
    for key, label in _LINK_LABELS.items():
        if key in parts:
            return label
    return host


def guest_links(app: Dict[str, Any]) -> List[Dict[str, str]]:
    """The guest's links as ``[{"label": ..., "url": ...}]``, de-duplicated.

    Their own site comes first — a listener who follows one link should land
    on the thing the guest controls, not on a social profile.
    """
    raw = app.get("links") or {}
    found: List[Dict[str, str]] = []
    if isinstance(raw, str):
        raw = {"raw": raw}
    if isinstance(raw, list):
        raw = {"urls": raw}
    if not isinstance(raw, dict):
        return []
    for key, value in raw.items():
        values = value if isinstance(value, (list, tuple)) else [value]
        if key in ("raw", "urls", "links"):
            values = [part for item in values
                      for part in re.split(r"[,\n]+", str(item or ""))]
            key = ""
        for item in values:
            url = _clean_url(item, key)
            if url:
                found.append({"label": _label_for(url, key), "url": url})
    seen, out = set(), []
    for link in found:
        if link["url"].lower() in seen:
            continue
        seen.add(link["url"].lower())
        out.append(link)
    out.sort(key=lambda link: any(h in link["url"].lower() for h in _SOCIAL_HOSTS))
    return out


_X_NOT_A_HANDLE = {"home", "i", "intent", "share", "search", "explore", "settings",
                   "messages", "notifications", "hashtag", "login", "signup", "compose"}


def _x_profile(url: str) -> str:
    m = re.match(r"^https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})(?:[/?#]|$)",
                 url or "", re.I)
    if not m or m.group(1).lower() in _X_NOT_A_HANDLE:
        return ""
    return f"https://x.com/{m.group(1)}"


def _linkedin_profile(url: str) -> str:
    m = re.match(r"^https?://(?:[a-z]{2,3}\.|www\.)?linkedin\.com/(in|pub)/([^?#]+?)/?(?:[?#]|$)",
                 url or "", re.I)
    if not m:
        return ""
    path = m.group(2) if m.group(1).lower() == "pub" else m.group(2).split("/")[0]
    return f"https://www.linkedin.com/{m.group(1).lower()}/{path}"


def public_profiles(app: Dict[str, Any]) -> Dict[str, str]:
    """The guest's public profiles: ``{"x", "linkedin", "company_profile"}``,
    only the ones they have.

    Oct 25 2026: the apply form asks for at least one (the Worker's
    publicProfiles writes links.x / links.linkedin / links.company_profile).
    Rows from before then, and rows the Producer made from a pitch, carry the
    same profiles inside free text, so an X or LinkedIn profile anywhere in
    the links counts too. A company page only counts when it was given as
    one: a bare company site says nothing about the person.
    """
    raw = app.get("links") or {}
    out: Dict[str, str] = {}
    if isinstance(raw, dict):
        for key in ("x", "twitter"):
            url = _x_profile(_clean_url(raw.get(key), "x")) if raw.get(key) else ""
            if url:
                out.setdefault("x", url)
        if raw.get("linkedin"):
            url = _linkedin_profile(_clean_url(raw.get("linkedin"), "linkedin"))
            if url:
                out["linkedin"] = url
        if raw.get("company_profile"):
            url = _clean_url(raw.get("company_profile"), "company_profile")
            if url:
                out["company_profile"] = url
    for link in guest_links(app):
        if "x" not in out and _x_profile(link["url"]):
            out["x"] = _x_profile(link["url"])
        if "linkedin" not in out and _linkedin_profile(link["url"]):
            out["linkedin"] = _linkedin_profile(link["url"])
    return out


_URLISH_RE = re.compile(r"(?:https?://|www\.|(?<![\w.])(?:[a-z]{2,3}\.)?(?:linkedin|x|twitter)\.com/)[^\s<>\"')\]]+",
                        re.I)


def profile_links_in(text: str) -> Dict[str, str]:
    """X and LinkedIn profiles written anywhere in ``text`` (an email reply),
    as ``{"x": url, "linkedin": url}``. A company page cannot be told from
    any other link in free text, so it is left to the form or to Patrick."""
    out: Dict[str, str] = {}
    for match in _URLISH_RE.findall(text or ""):
        url = match.rstrip(".,;:!?")
        if not url.lower().startswith("http"):
            url = "https://" + url
        if "x" not in out and _x_profile(url):
            out["x"] = _x_profile(url)
        if "linkedin" not in out and _linkedin_profile(url):
            out["linkedin"] = _linkedin_profile(url)
    return out


def has_public_profile(app: Dict[str, Any]) -> bool:
    return bool(public_profiles(app))


def x_handle(app: Dict[str, Any]) -> str:
    """The guest's X handle without the @, or ``""``."""
    url = public_profiles(app).get("x", "")
    return url.rsplit("/", 1)[-1] if url else ""


def guest_links_markdown(app: Dict[str, Any], heading: str = "") -> str:
    """A links block for show notes, the feed and the site, or ``""``.

    Markdown, because the site renders it through linkify and every podcast
    client shows the bare URL harmlessly if it does not.
    """
    links = guest_links(app)
    if not links:
        return ""
    who = app.get("organization") or app.get("name") or "the guest"
    head = heading or f"Find {who}"
    lines = [f"- {link['label']}: {link['url']}" for link in links]
    return f"{head}:\n" + "\n".join(lines)


# ---------------------------------------------------------------------------
# What the show itself has learned
#
# Sept 15 2026. episode_memory_block reads the PUBLISHED summaries file, which
# gives titles and dates — enough not to retread an angle, and nothing Mira can
# actually say out loud. A host three episodes in should be able to put one
# guest's answer to the next one: John Capobianco built an agent that cannot
# write to a network without a human ticket, and Vincent Rylan spent his
# interview describing the pressure that removes exactly that gate. Neither of
# them knows the other said it. That connection is the show's own contribution
# and it is the thing only this host can make.

CARRY_LIMIT = 6


def _published_interviews(ids: List[str]) -> set:
    """Which of these interviews are published. Anything unknown is not."""
    ids = [i for i in dict.fromkeys(ids) if i]
    if not ids:
        return set()
    try:
        rows = sb_select("interviews",
                         f"id=in.({','.join(ids)})&status=eq.published&select=id")
    except Exception:  # noqa: BLE001 — if in doubt, quote nobody
        logger.exception("could not check which guests are published — "
                         "carrying no one's words this time")
        return set()
    return {r["id"] for r in rows or [] if r.get("id")}


def show_insights(show: ShowRef = None, exclude_email: str = "",
                  limit: int = CARRY_LIMIT) -> List[Dict[str, Any]]:
    """Quotable things previous guests said, newest first.

    ``exclude_email`` drops this guest's own earlier appearances — those
    belong in their brief as a follow-up, not here as someone else's view.
    """
    slug = resolve_show(show).slug
    try:
        rows = sb_select(
            "episode_records",
            f"show=eq.{slug}&order=recorded_on.desc&limit={max(limit * 2, 8)}")
    except Exception:  # noqa: BLE001 — memory never blocks an interview
        logger.exception("show insights unavailable (non-fatal)")
        return []
    # Only a guest who has said yes to their words being public can be quoted
    # to someone else. Sept 22 2026: Mira put Meridan Zerner's line to Viktor
    # Popovic while Meridan's own episode was still waiting for her approval,
    # and the pool also held Rhett Mikols, whose interview was killed. An
    # episode_record is written the moment an interview is cut, before anyone
    # has approved anything; publication is the only state that means consent.
    published = _published_interviews(
        [r.get("interview_id") for r in rows or [] if r.get("interview_id")])
    out: List[Dict[str, Any]] = []
    skip = (exclude_email or "").strip().lower()
    for row in rows or []:
        if row.get("interview_id") not in published:
            continue
        if skip and (row.get("guest_email") or "").lower() == skip:
            continue
        quotes = row.get("quotes") or []
        claims = row.get("claims") or []
        best = None
        if quotes and isinstance(quotes[0], dict):
            best = {"text": quotes[0].get("text"), "why": quotes[0].get("why")}
        elif claims and isinstance(claims[0], dict):
            best = {"text": claims[0].get("quote") or claims[0].get("claim"),
                    "why": claims[0].get("claim")}
        if not best or not best.get("text"):
            continue
        out.append({
            "guest": row.get("guest_name") or "a previous guest",
            "recorded_on": str(row.get("recorded_on") or "")[:10],
            "summary": row.get("summary") or "",
            "quote": best["text"],
            "why": best.get("why") or "",
            "predictions": [p for p in (row.get("predictions") or [])
                            if isinstance(p, dict) and p.get("prediction")][:2],
        })
        if len(out) >= limit:
            break
    return out


_SUBJECT_STOP = {
    "about", "after", "again", "being", "between", "could", "every", "first",
    "from", "guest", "having", "into", "their", "there", "these", "they",
    "thing", "things", "think", "those", "through", "under", "until", "what",
    "when", "where", "which", "while", "with", "would", "years", "people",
    "world", "other", "because", "should", "really", "something", "still",
}
SUBJECT_MATCH_MIN = 2            # shared content words that make two subjects one


def subject_words(*texts: Any) -> set:
    """The content words of a subject: five letters or more, not furniture."""
    out = set()
    for text in texts:
        for word in re.findall(r"[a-z][a-z'-]+", str(text or "").lower()):
            word = word.strip("'-")
            if len(word) >= 5 and word not in _SUBJECT_STOP:
                out.add(word)
    return out


def guest_subject_words(app: Optional[Dict[str, Any]]) -> set:
    """What THIS guest came to talk about: their agenda, topics and pitch."""
    app = app or {}
    agenda = app.get("guest_agenda") if isinstance(app.get("guest_agenda"), dict) else {}
    topics = app.get("topics") if isinstance(app.get("topics"), list) else []
    return subject_words(agenda.get("topic"), *(agenda.get("points") or []),
                         *topics, app.get("pitch_summary"))


def _same_subject(row: Dict[str, Any], guest_words: set) -> bool:
    if not guest_words:
        return False
    theirs = subject_words(row.get("summary"), row.get("quote"), row.get("why"))
    return len(theirs & guest_words) >= SUBJECT_MATCH_MIN


def carry_the_show_block(show: ShowRef = None, exclude_email: str = "",
                         app: Optional[Dict[str, Any]] = None) -> str:
    """One previous guest's answer, offered to this one — or nothing.

    Oct 21 2026 (review of every interview). The block used to hand Mira six
    quotes and the instruction to use one "where it genuinely belongs"; she
    put them to the wrong guest at the wrong moment on six of nine episodes,
    and one guest's complaint was being asked about a stranger she had never
    heard of. Now: at most ONE insight, only when the previous guest's
    subject shares at least ``SUBJECT_MATCH_MIN`` content words with what
    this guest came to discuss, never for a guest who asked to keep the hour
    to the work, and always as an offer in the co-host's shape: who the
    person is in a few words, what they said, and whether it holds from
    where this guest sits. Without the application there is no subject to
    match against, so there is no callback.
    """
    if not app:
        return ""
    from interview_shape import personal_depth  # noqa: E402
    if personal_depth(app) == "none":
        return ""
    guest_words = guest_subject_words(app)
    rows = [r for r in show_insights(show, exclude_email=exclude_email)
            if _same_subject(r, guest_words)]
    if not rows:
        return ""
    row = rows[0]
    lines = ["WHAT A PREVIOUS GUEST SAID ON THIS SUBJECT (a real person, real "
             "words, and yours to use once):",
             f"\n{row['guest']} ({row['recorded_on']}): {row['summary']}",
             f'  In their words: "{row["quote"]}"']
    for pred in row["predictions"][:1]:
        lines.append(f"  They predicted: {pred.get('prediction')}"
                     + (f" (by {pred['due_on']})" if pred.get("due_on") else ""))
    lines.append(
        "\nUSE IT ONCE AT MOST, where this guest is already on that ground, "
        "and only if it genuinely belongs; "
        "a forced callback is worse than none. "
        "HOW TO SAY IT: an offer, in your co-host's shape. One sentence "
        "that names the person and says in a few words who they are, one "
        "that gives their point, and then ask whether it holds from where "
        "this guest sits. Never ask whether the other person was right, do "
        "not put it after a recap of what this guest just said, do not add a "
        "second question, and do not answer it yourself. If the guest asks "
        "whether that was a question to them, it was not clear: "
        "ask it again in one short sentence. Name the person. "
        "Quote them accurately or not at all.")
    return "\n".join(lines)
