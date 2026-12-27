#!/usr/bin/env python3
"""Interview firing cron (nerra_voices_fire_interview.yml, every 5 min).

Duties per tick:

1. **T-2h SMS reminder** — interviews ~2h out get one SMS from Mira's
   caller ID (``reminder_sent_at`` guards the once-only).
2. **Stage** — compile Mira's system prompt from the brief and create the
   ``interview_runs`` row the browser studio opens when the guest arrives.
   Every interview is the browser studio: phone interviews were retired on
   Oct 27 2026 (the sound is too poor for the show), and nothing here dials
   a guest's phone.
3. **T-5 min** — the guest gets a text and an email: we start in five
   minutes, here is the way in (``start_notice_at``).
4. **T+5 min** — a guest who still hasn't opened the studio: Patrick gets a
   text and an email with their number and a one-click "send them the link
   for their phone" (``late_alert_at``). Oct 16 2026, after Meridan Zerner.

GitHub cron is best-effort (spec §5.2 note): the firing window is computed
here as [now - grace, now + 5 min] so a delayed tick still fires anything
it missed, and the ``interview_runs`` uniqueness check keeps a double tick
from double-calling the guest.
"""

from __future__ import annotations

import datetime as dt
import functools
import os
import re

import requests

from common import (  # noqa: E402
    OPERATOR_EMAIL, carry_the_show_block, cohost_name, load_prompt, logger,
    mira_signature_html, guest_notes_block, guest_agenda_block, pacific_time,
    notify_operator, GUEST_AUDIO_HTML, studio_steps_html,
    operator_phone, render_email, sb_insert, sb_select, sb_update, send_email,
    show_for, to_e164, guest_details, interview_subject, missed_email,
)
from learning import lessons_block, variety_block  # noqa: E402
from address import address_rule, first_name, spoken as spoken_address  # noqa: E402
from interview_shape import planned_minutes, shape_block  # noqa: E402

FIRE_WINDOW_AHEAD_MIN = 5          # the co-host room opens at T-5..T-0 (was also the
                                   # phone-call window until Oct 27 2026)
STUDIO_UNLOCK_AHEAD_MIN = 12       # browser studio: run row (= unlock) at T-12, so
                                   # guests and the co-host can sign in, test the
                                   # mic and be in the room 10 minutes early
                                   # (Patrick, Sept 9 2026 rehearsal)
FIRE_GRACE_BEHIND_MIN = 30   # cron drift tolerance — never leave a guest
                             # waiting; GitHub delivers */5 crons roughly
                             # hourly under load, so 10 min missed real slots
                             # (July 17 2026). Also gives failed-call retries
                             # room: a no-answer run resets the interview to
                             # briefed and later ticks in this window re-fire.
REMINDER_AHEAD = (dt.timedelta(minutes=105), dt.timedelta(minutes=135))
# Oct 16 2026 (Patrick, after Meridan Zerner never opened her studio and
# nobody knew until the no-show email forty minutes later). The Worker
# dispatches this job on its five-minute cron while an interview is near, so
# a run lands a minute or so after :x0 and :x5. Starts sit on five-minute
# marks: the tick five minutes before the start finds it 3 to 5 minutes out,
# the one ten minutes before finds it 8 to 10 out, outside this window.
START_NOTICE_AHEAD = (dt.timedelta(minutes=1), dt.timedelta(minutes=7))
# ...and the tick five minutes after the start finds it 4 to 6 minutes late.
# Twenty minutes at the far end covers a GitHub delay; after that the no-show
# sweep (NO_SHOW_AFTER_MIN) has its own email.
LATE_ALERT_AFTER = (dt.timedelta(minutes=4), dt.timedelta(minutes=20))
# Oct 5 2026 (Jon Cheney): a GitHub Actions outage meant no runner picked up
# the five-minute fire job for over an hour, so his studio never unlocked and
# the page told him he was early until he gave up. A browser interview's run
# is now prepared up to a day ahead, as `staged`, and the Worker opens it
# itself the moment the guest arrives: on the day, nothing waits on GitHub.
STAGE_AHEAD = dt.timedelta(hours=24)

# Phase 2 co-host (Sept 2026, docs/cohost_phase2_contract.md): Patrick is in
# the room on every interview unless the interview row says host_mode=false.
# The block is tokenised so {{cohost_name}} follows env COHOST_NAME.
COHOST_BLOCK = (
    "CO-HOST: {{cohost_name}}, the network's founder, is in the room as your "
    "co-host. Introduce him BY NAME in your opening, before your first "
    "question, and give him a beat to greet the guest himself — a guest who "
    "hears a second voice ten minutes in with no idea who it belongs to has "
    "been ambushed. He may interject with a question, a clarification, or to fix a "
    "technical problem. When he speaks, answer him briefly if he asked you "
    "something, otherwise acknowledge in a few words and hand the floor back "
    "to the guest. He is not the interviewee: never interview {{cohost_first}}, "
    "never ask him the lightning round, and keep the guest as the centre of "
    "the conversation. If {{cohost_first}} asks for a pause, stop talking "
    "and wait for him."
)


def _clip_is_there(url: str) -> bool:
    """A clip the room will play must exist: a consent notice that 404s is no
    consent notice at all, and the guest hears nothing."""
    try:
        import time
        import requests
        # Past the CDN: audio.nerranetwork.com caches a 404 for four hours, so
        # anyone who checked a clip before it was uploaded would otherwise keep
        # it out of every room until the cache expired (Sept 23 2026).
        sep = "&" if "?" in url else "?"
        resp = requests.head(f"{url}{sep}exists={int(time.time())}",
                             timeout=10, allow_redirects=True)
        return resp.status_code == 200
    except Exception:  # noqa: BLE001 — unreachable counts as absent
        return False


def room_clips(show) -> dict:
    """The consent notice and drop apology for this show's room.

    Sept 23 2026. Both columns default, in the database, to clips voiced for
    The Age of AI, so every Nerra Voices guest was greeted with "Hi, this is
    Mira, the AI host for the Age of AI" before Mira introduced herself
    properly as the host of Nerra Voices eleven seconds later. Deploying the
    scenario could never fix that: the words are in an MP3. A show that names
    its own clips gets them — but only once they exist, because the shared
    clip with the wrong show name still tells the guest they are being
    recorded, and a missing one tells them nothing.
    """
    out = {}
    for column, url in (("recording_disclosure_url", getattr(show, "disclosure_clip", "")),
                        ("grok_drop_apology_url", getattr(show, "apology_clip", ""))):
        if not url:
            continue
        if _clip_is_there(url):
            out[column] = url
        else:
            logger.warning("%s: %s not found at %s — the room keeps the shared "
                           "clip", show.slug, column, url)
    return out


def host_mode_enabled(interview: dict, run: dict | None = None) -> bool:
    """Whether the co-host is expected in the room.

    Sept 18 2026: this defaulted ON, and every episode was a three-hander
    whether or not Patrick could make it (Sheldon Poon waited for him for
    forty-eight minutes). Mira carries the room on her own; Patrick, who
    created the network, joins when a guest asked for him on the
    application, which the booking writes onto the interview as
    ``host_mode``. An explicit value on the run or the interview wins;
    nothing set means Mira alone."""
    for row in (run, interview):
        if row is not None and row.get("host_mode") is not None:
            return bool(row.get("host_mode"))
    return False


COHOST_INTRO_STEP = (
    "   In the welcome, introduce {{cohost_name}}, your co-host, by "
    "name: a real person, the founder of the network, who will jump in with "
    "his own questions. If he is already in the room, hand him a beat to say "
    "hello himself before your first question.\n"
)


def cohost_craft(enabled: bool = True, show=None) -> str:
    """What Mira should learn from watching her co-host work.

    Lives in its own prompt file and is loaded only when he is actually in
    the room — an interview with no co-host must not be told to study one.
    """
    if not enabled:
        return ""
    name = cohost_name()
    return (load_prompt("cohost_craft.txt", show=show)
            .replace("{{cohost_name}}", name)
            .replace("{{cohost_first}}", name.split()[0]))


def cohost_intro_step(enabled: bool = True) -> str:
    """Step 3 of the opening, only when there is a co-host to introduce."""
    if not enabled:
        return ""
    return COHOST_INTRO_STEP.replace("{{cohost_name}}", cohost_name())


def cohost_block(enabled: bool = True) -> str:
    if not enabled:
        return ""
    name = cohost_name()
    return (COHOST_BLOCK.replace("{{cohost_name}}", name)
            .replace("{{cohost_first}}", name.split()[0]))


def manage_url(interview: dict) -> str:
    """The guest's own move-or-cancel link, or "" when the row predates it."""
    token = (interview.get("manage_token") or "").strip()
    if not token:
        return ""
    from urllib.parse import quote
    return f"https://api.nerranetwork.com/voices/manage/{quote(token, safe='')}"


def host_link(show, interview_id: str) -> str:
    """Patrick's co-host studio link: the guest studio URL + role=host.

    Room model (Sept 9 2026): no token. Everyone joins the interview room
    the same way; the role only tells Mira who the co-host is and labels
    his recording. The link is the same for the whole session, so it can
    be reused to rejoin after a drop."""
    return f"{show.studio_url(interview_id)}&role=host"


def notify_host(interview: dict, app: dict, show, *, when: str) -> None:
    """Email + SMS Patrick his co-host link (best-effort, never raises).

    ``when`` is the human phrase for the lead time ("in 2 min", "in about
    2 hours"). Email → OPERATOR_EMAIL (templates/email/voices_host_link.j2);
    SMS → OPERATOR_PHONE when set, from Mira's caller ID.
    """
    guest_name = (app.get("name") or "the guest").strip()
    try:
        url = host_link(show, interview["id"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("Host link not sent for %s: %s", interview["id"], exc)
        notify_operator(show.slack(
            f"co-host link for {guest_name} NOT sent ({exc})"), critical=True)
        return
    try:
        html = render_email(
            "voices_host_link.j2", show=show,
            host_url=url, guest_name=guest_name,
            scheduled_at=pacific_time(interview.get("scheduled_at", "")),
            cohost_name=cohost_name(), when=when,
            interview_id=interview["id"],
        )
        send_email(OPERATOR_EMAIL,
                   f"{show.short_label}: co-host link — {guest_name} {when}",
                   html)
    except Exception:  # noqa: BLE001 — the fire must not fail on this
        logger.exception("Host link email failed (non-fatal)")
    phone = operator_phone()
    if not phone:
        logger.info("OPERATOR_PHONE unset — host link SMS skipped")
        return
    try:
        from voximplant.api_clients.voximplant_client import send_sms
        caller_id = interview.get("caller_id") or os.environ.get(
            "VOXIMPLANT_CALLER_ID", "")
        send_sms(phone, host_sms_text(show, guest_name, url, when),
                 source_number=caller_id or None)
    except Exception:  # noqa: BLE001
        logger.exception("Host link SMS failed (non-fatal)")


def host_sms_text(show, guest_name: str, url: str, when: str) -> str:
    return f"{show.name}: {guest_name} {when}. Your co-host link: {url}"

MIRA_TOOLS = [
    {
        "type": "function",
        "name": "nerra_episode_lookup",
        "description": (
            "Look up the 3 most recent Nerra Network episodes covering a "
            "given topic. Use this when you want to reference what other "
            "Nerra shows have covered on the guest's topic."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "topic": {"type": "string"},
                "show_filter": {"type": "string",
                                "description": "optional show id"},
            },
            "required": ["topic"],
        },
    },
    {
        "type": "function",
        "name": "guest_brief_lookup",
        "description": (
            "Pull the pre-interview research brief on the current guest. "
            "Use this to refresh your memory mid-interview on a specific "
            "topic they wanted to discuss."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "section": {"type": "string",
                            "enum": ["bio", "topics", "past_work",
                                     "predictions"]},
            },
        },
    },
]

# Oct 21 2026 (review of every interview): the fact-check tool is OFF by
# default. Together with a brief that listed "mismatches", it produced the
# examiner's posture on air — a host telling guests she could not verify
# things that were true. It stays available for a guest who asks for figures
# or dates to be checked (``fact_check: true`` on the interview row), and its
# description never asks for a verdict: it adds to the guest's point or it
# says nothing.
FACT_CHECK_TOOL = {
    "type": "function",
    "name": "fact_check_claim",
    "description": (
        "Quietly look for a figure, date or related case that ADDS to "
        "something the guest just said. Returns at once: "
        "carry on talking and say nothing about it. Anything useful arrives later as a "
        "[RESEARCH NOTE] with its source; if nothing arrives, "
        "nothing happened and the guest's point stands. Never use it to test "
        "whether the guest is right."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "claim": {"type": "string"},
            "context": {"type": "string",
                        "description": "what the guest was discussing"},
        },
        "required": ["claim"],
    },
}


def fact_check_enabled(interview: dict | None, app: dict | None = None) -> bool:
    """Whether this interview's room carries the fact-check tool. Off unless
    the interview row (or, failing that, the application) says so."""
    for row in (interview, app):
        if row is not None and row.get("fact_check") is not None:
            return bool(row.get("fact_check"))
    return False


def mira_tools(interview: dict | None = None, app: dict | None = None) -> list:
    """The tools the room gives Mira for this interview."""
    tools = list(MIRA_TOOLS)
    if fact_check_enabled(interview, app):
        tools.append(FACT_CHECK_TOOL)
    return tools


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _parse(value) -> "dt.datetime | None":
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _iso(t: dt.datetime) -> str:
    # Z suffix, not +00:00: these strings go raw into PostgREST query
    # strings, where an unencoded "+" is decoded as a space → 400 (this
    # crashed every fire cron tick until July 17 2026).
    return t.isoformat().replace("+00:00", "Z")


def is_hello_session(interview: dict) -> bool:
    """A five-minute pre-call hello (fork E, Oct 21 2026): Mira meets the
    guest two days before the room, checks their sound and asks what they
    most want the hour to reach."""
    return (interview or {}).get("session_kind") == "hello"


def compile_prompt_for(interview: dict, app: dict, brief: dict | None,
                       writer: bool | None = None) -> str:
    """The prompt for whichever kind of session this is: closing, hello
    (``hello_sessions.compile_hello_prompt`` when that module is present,
    else the ordinary interview prompt), or the interview. ``writer``: whether
    this run's seed carries the line writer, so the brief and the seed agree."""
    if is_closing_session(interview):
        return compile_closing_prompt(interview, app)
    if is_hello_session(interview):
        try:
            from hello_sessions import compile_hello_prompt  # noqa: E402
        except ImportError:
            logger.warning("hello_sessions is not available; a hello session "
                           "gets the interview prompt")
        else:
            return compile_hello_prompt(interview, app)
    return compile_mira_prompt(interview, app, brief or {}, writer=writer)


def compile_closing_prompt(interview: dict, app: dict) -> str:
    """Oct 5 2026 (Piper Martz). A short session that records only the
    closing round of an interview the old time cap cut off; it is spliced
    onto the end of the first recording."""
    show = show_for(interview, app)
    return load_prompt(
        "mira_closing_session.txt", show=show,
        show_name=show.name, guest_name=app["name"],
        guest_address_rule=address_rule(app),
        closing_question=show.closing_question,
        where_we_left_off=where_we_left_off(interview),
        already_answered=already_answered(interview, show.closing_question),
    )


# Oct 14 2026 (Piper Martz). Her first session had reached the lightning
# round, so she had already answered the show's own question ("the one bet
# you're making"), and the closing session asked it again: she made the same
# bet and told the same IKEA story a second time, and the episode had to cut
# it. The closing round is a fixed list, so what the first recording already
# covered is worked out from its transcript and handed to Mira as a list of
# questions she must not ask.
CLOSING_ROUND = (
    ("A book they would recommend, and why",
     re.compile(r"book (you'?d|you would|you) (recommend|suggest)|recommend a book", re.I)),
    ("One person they think you should interview next",
     re.compile(r"interview next|should (i|we) (interview|talk to|speak (to|with)) next", re.I)),
    ("The best piece of advice they were ever given",
     re.compile(r"best (piece of )?advice", re.I)),
    ("The person who has inspired them most",
     re.compile(r"inspired you (the )?most|who inspires you|(person|people) who('?s| has| have) inspired",
                re.I)),
    # Oct 23 2026 (Patrick): how the interview felt and the one improvement
    # are one question, and the last asks for a follow-up interview.
    ("How the experience of being interviewed by an AI was, and one specific improvement",
     re.compile(r"experience of being interviewed|being interviewed by an ai"
                r"|(thing|suggestion).{0,40}improve|could (we|i|be) improve", re.I)),
    ("Whether they would like a follow-up interview in six months to a year",
     re.compile(r"follow-?up (interview|conversation)|interview(ed)? (by me )?again"
                r"|another interview|(do|doing) this again", re.I)),
    # Nov 6 2026 (Patrick): the last question before their last word.
    ("How listeners can reach or follow them if they want to know more",
     re.compile(r"listeners (can )?(reach|follow|find)|(reach|follow|find) you,? or (reach|follow|find) you"
                r"|(where|how) (can|do|should|would) (listeners|people|folks|our audience)"
                r" (reach|follow|find|connect with) you|where (can|do) (i|we|people) find you", re.I)),
)
_ROW = re.compile(r"^\[(\d{1,2}):(\d{2})(?::(\d{2}))?\]\s*([^:]+):\s*(.*)$")
_COMMON = {"what", "what's", "that", "your", "with", "have", "this", "about", "more",
           "from", "they", "their", "there", "which", "would", "could", "you're",
           "when", "were", "been", "into", "than", "then", "them", "these", "those",
           "think", "really", "just"}


def _content_words(text: str) -> set:
    return {w for w in re.findall(r"[a-z']+", (text or "").lower())
            if len(w) >= 4 and w not in _COMMON}


def _asks_show_question(line: str, question: str) -> bool:
    """She rarely reads the show's question word for word ("12 months" for
    "twelve months"), so it counts as asked when most of its words are there."""
    want = _content_words(question)
    if not want:
        return False
    return len(want & _content_words(line)) >= max(2, round(0.6 * len(want)))


def covered_in_transcript(transcript: str, closing_question: str) -> list:
    """The closing-round questions asked AND answered in ``transcript``, in
    the order asked. Answered means the guest spoke after the question and
    Mira spoke again after that: the question the room cut off in the middle
    of is not finished, and stays on her list."""
    rows = []
    for line in (transcript or "").split("\n\n[Closing session]")[0].splitlines():
        m = _ROW.match(line.strip())
        if m:
            rows.append((m.group(4).strip().lower() == "mira", m.group(5)))
    checks = [(f'The show\'s own question: "{closing_question}"',
               lambda text: _asks_show_question(text, closing_question))]
    checks += [(label, rx.search) for label, rx in CLOSING_ROUND]
    covered = []
    for label, asks in checks:
        at = next((i for i, (mira, text) in enumerate(rows) if mira and asks(text)), None)
        if at is None:
            continue
        guest = next((i for i in range(at + 1, len(rows)) if not rows[i][0]), None)
        if guest is not None and any(rows[i][0] for i in range(guest + 1, len(rows))):
            covered.append((at, label))
    return [label for _at, label in sorted(covered)]


def already_answered(interview: dict, closing_question: str) -> str:
    """The ALREADY ANSWERED block of a closing session's prompt."""
    prev = interview.get("continues_interview_id")
    covered = []
    if prev:
        try:
            rows = sb_select("editorial_packages",
                             f"interview_id=eq.{prev}&order=created_at.desc&limit=1"
                             "&select=transcript_raw,transcript_cleaned")
            text = ((rows[0].get("transcript_raw") or rows[0].get("transcript_cleaned") or "")
                    if rows else "")
            covered = covered_in_transcript(text, closing_question)
        except Exception:  # noqa: BLE001 — the session still runs
            logger.exception("could not read what the first recording covered for %s", prev)
    if not covered:
        return "None of the closing round was finished in the first recording."
    return "\n".join(f"- {label}" for label in covered)


def where_we_left_off(interview: dict) -> str:
    """The last few minutes of the interview this session finishes, from its
    transcript, so Mira picks up exactly where the room cut off."""
    if interview.get("episode_thesis"):
        return str(interview["episode_thesis"])
    prev = interview.get("continues_interview_id")
    if prev:
        try:
            rows = sb_select("editorial_packages",
                             f"interview_id=eq.{prev}&order=created_at.desc&limit=1"
                             "&select=transcript_cleaned")
            tail = (rows[0].get("transcript_cleaned") or "")[-1800:] if rows else ""
            if tail:
                return ("The last few minutes of the first recording, where the room "
                        "cut off:\n" + tail)
        except Exception:  # noqa: BLE001 — the session still runs
            logger.exception("could not read the earlier transcript for %s", prev)
    return "The closing round had just begun when the first recording stopped."


def refresh_staged_prompt(run: dict, interview: dict) -> bool:
    """Recompile a staged run's prompt so it carries what was learned since.

    Oct 19 2026 (review of every graded interview). A run is staged up to a
    day ahead, and the grading pass adopts lessons an hour or so after each
    interview, so the next day's interview went in without the last one's
    lessons: Jason Shumard was staged before Cory O'Daniel had been graded.
    Every tick now brings a staged prompt up to date, and only while the run
    is still staged: once the guest has opened the studio it is left alone.
    """
    if (run or {}).get("status") != "staged" or not run.get("id"):
        return False
    try:
        app = sb_select("guest_applications", f"id=eq.{interview['application_id']}")[0]
        if is_closing_session(interview) or is_hello_session(interview):
            brief = None
        else:
            briefs = sb_select("interview_briefs", f"interview_id=eq.{interview['id']}")
            if not briefs:
                return False
            brief = briefs[0]
        seed = room_log_seed(show_for(interview, app), app, brief, interview)
        prompt = compile_prompt_for(interview, app, brief, writer="line_writer" in seed)
    except Exception:  # noqa: BLE001 — the staged prompt still works
        logger.exception("Refreshing the staged prompt for %s failed (non-fatal)",
                         interview.get("id"))
        return False
    patch: dict = {}
    if prompt and prompt != (run.get("mira_system_prompt") or ""):
        patch["mira_system_prompt"] = prompt
    # Nov 5 2026: and what the room reads off the log when it opens. Luke
    # Miler's run was staged the day before the interview plan existed; his
    # prompt was refreshed to say the room hands her the prepared questions,
    # and the room, reading a log seeded without the plan, never handed one.
    # The seed's keys are brought up to date; nothing else in the log moves.
    log = run.get("grok_session_log") if isinstance(run.get("grok_session_log"), dict) else {}
    merged = {k: v for k, v in log.items() if k not in ROOM_LOG_SEED_KEYS}
    merged.update(seed)
    if merged != log:
        patch["grok_session_log"] = merged
    # The end-of-turn silence travels with the run too (Oct 19 2026: Jason
    # Shumard's run was staged at 1.3 s the day before it moved to 1.8 s).
    if run.get("turn_detection") != turn_detection():
        patch["turn_detection"] = turn_detection()
    if not patch:
        return False
    try:
        sb_update("interview_runs", f"id=eq.{run['id']}&status=eq.staged", patch)
    except Exception:  # noqa: BLE001
        logger.exception("Saving the refreshed prompt for run %s failed (non-fatal)", run["id"])
        return False
    logger.info("Run %s: staged prompt refreshed with the latest lessons", run["id"])
    return True


def is_closing_session(interview: dict) -> bool:
    return (interview.get("session_kind") or "interview") == "closing"


#: End-of-turn silence, ms. Oct 19 2026: 1300 → 1800. Scott Pulcini (Oct 6)
#: and Jon Cheney (Oct 19) said the same thing unprompted: "if I pause too
#: long you're gonna move on to the next question", "the questions came at
#: me pretty quickly". A pause to think is where the good answers come from,
#: and 1.3 s is shorter than one. The prompt cannot fix this: it is the
#: voice API deciding the guest has finished, before Mira hears a word.
TURN_SILENCE_MS = 1800


#: Nov 5 2026: the running order of an interview's prepared questions. The
#: room (voximplant/scenarios/age_of_ai_interview.js, "The shape of the hour")
#: moves Mira to the next one when the thread in play has had its turns.
PLAN_SECTION_ORDER = {"opening": 0, "core": 1, "tension": 2, "forward": 3}
PLAN_MAX = 12
PLAN_TEXT_MAX = 400


def interview_plan(brief: dict | None) -> list:
    """The brief's prepared questions in running order: the opening, the core
    questions, the tension, the forward look; within a section, the order
    they were written in. A question with no known section sits with the
    core. Each item is ``{question, curious, section}``; at most PLAN_MAX."""
    items = []
    for i, q in enumerate((brief or {}).get("likely_questions") or []):
        if isinstance(q, dict):
            text = str(q.get("question") or "").strip()
            curious = str(q.get("curious") or "").strip()
            section = str(q.get("section") or "").strip().lower()
        else:
            text, curious, section = str(q or "").strip(), "", ""
        if not text:
            continue
        rank = PLAN_SECTION_ORDER.get(section, PLAN_SECTION_ORDER["core"])
        items.append((rank, i, {"question": text[:PLAN_TEXT_MAX],
                                "curious": curious[:PLAN_TEXT_MAX],
                                "section": section or "core"}))
    items.sort(key=lambda t: (t[0], t[1]))
    return [item for _, _, item in items][:PLAN_MAX]


#: The grok_session_log keys room_log_seed writes, and only those: a staged
#: run's refresh replaces these and leaves every other key as it is.
ROOM_LOG_SEED_KEYS = ("interview_plan", "local_video", "guest_links", "line_writer")


def room_log_seed(show, app: dict, brief: dict | None = None,
                  interview: dict | None = None) -> dict:
    """What the room reads off grok_session_log when it opens: whether the
    studio records the guest's camera (Oct 28 2026, the show's switch), and
    the guest's own public pages, which tell the room's lookups who this
    guest is (Oct 28 2026: with them the opening lookup found Michael
    Kamins' podcast of six days earlier; without, nothing). Nov 5 2026: and
    the interview's plan, the prepared questions in running order. Dec 26
    2026: and the line writer's brief, once LINE_WRITER_LIVE says so."""
    from common import guest_links
    seed: dict = {}
    plan = interview_plan(brief)
    if len(plan) > 1:
        seed["interview_plan"] = plan
    if getattr(show, "local_video", False):
        seed["local_video"] = True
    try:
        links = [str(link.get("url") or "") for link in guest_links(app or {})]
    except Exception:  # noqa: BLE001 — a malformed links column is no links
        links = []
    links = [u for u in links if u.startswith(("http://", "https://")) and len(u) <= 200][:5]
    if links:
        seed["guest_links"] = links
    if brief and interview and writer_in_room():
        try:
            seed["line_writer"] = line_writer_seed(interview, app, brief)
        except Exception:  # noqa: BLE001 — the interview goes ahead in her own words
            logger.exception("No line writer for interview %s (non-fatal)", interview.get("id"))
    return seed


def turn_detection() -> dict:
    """End-of-turn silence Mira waits for, per run (MIRA_TURN_SILENCE_MS)."""
    try:
        ms = int(os.environ.get("MIRA_TURN_SILENCE_MS") or TURN_SILENCE_MS)
    except ValueError:
        ms = TURN_SILENCE_MS
    return {"silence_duration_ms": max(600, min(2500, ms))}


#: Grok Voice 3.0 transcription key terms: at most this many, each this long
#: (xAI: max 100 terms of up to 50 characters, updatable mid-session).
KEYTERMS_MAX = 100
KEYTERM_MAX_CHARS = 50


def keyterms_for(app: dict, show, cohost: str = "") -> list:
    """The proper nouns the live transcription should get right (Oct 15 2026,
    Grok Voice 3.0 ``audio.input.transcription.keyterms``): the guest's name
    and its parts, their organisation and title, the show, the network, the
    host and the co-host. Deduplicated, in that order, trimmed to the API's
    limits. The words Mira hears — and the fact-check tool reads — spell a
    guest's name the way the guest does, instead of the nearest common word."""
    raw = [
        app.get("name") or "",
        *str(app.get("name") or "").split(),
        app.get("organization") or "",
        app.get("title") or "",
        getattr(show, "name", "") or "",
        "Nerra Network", "Mira",
        cohost or "",
        *str(cohost or "").split(),
    ]
    out: list = []
    for term in raw:
        t = " ".join(str(term).split())[:KEYTERM_MAX_CHARS]
        if len(t) >= 2 and t.lower() not in {o.lower() for o in out}:
            out.append(t)
        if len(out) >= KEYTERMS_MAX:
            break
    return out


# Oct 21 2026: the live interview's reasoning effort is a run setting, read
# by the scenario as ``config.reasoning_effort``. "high" is what every room
# has run since Grok Voice 3.0; the rehearsal harness trials "low" before a
# guest hears it. Env MIRA_REASONING_EFFORT overrides for a deploy.
REASONING_EFFORTS = ("none", "low", "medium", "high")
DEFAULT_REASONING_EFFORT = "high"


def reasoning_effort() -> str:
    value = (os.environ.get("MIRA_REASONING_EFFORT") or "").strip().lower()
    return value if value in REASONING_EFFORTS else DEFAULT_REASONING_EFFORT


# Columns a run row may name before their migration is applied, with the
# migration that adds each. PostgREST refuses a row naming a column the table
# lacks, and a refused insert would cost the interview, so the insert retries
# without the column and names the migration to apply.
_OPTIONAL_RUN_COLUMNS = {
    "keyterms": "20261015_interview_runs_keyterms.sql",
    "reasoning_effort": "20261021_mira_hears_and_asks.sql",
}


def insert_interview_run(row: dict) -> dict:
    """``sb_insert("interview_runs", row)`` that survives an optional column
    not being applied yet (``_OPTIONAL_RUN_COLUMNS``)."""
    row = dict(row)
    row.setdefault("reasoning_effort", reasoning_effort())
    for _ in range(len(_OPTIONAL_RUN_COLUMNS) + 1):
        try:
            return sb_insert("interview_runs", row)
        except requests.HTTPError as exc:
            body = (getattr(exc.response, "text", "") or "")[:400]
            status = exc.response.status_code if exc.response is not None else 0
            missing = [c for c in _OPTIONAL_RUN_COLUMNS if c in row and c in body]
            if status not in (400, 404) or not missing:
                raise
            column = missing[0]
            logger.warning(
                "interview_runs has no %s column (apply supabase/migrations/%s); "
                "firing without it: %s", column, _OPTIONAL_RUN_COLUMNS[column], body)
            row = {k: v for k, v in row.items() if k != column}
    return sb_insert("interview_runs", row)


PROMPT_MAX_CHARS = 16000


def filled_prompt(name: str, template: str, show, **subs) -> str:
    """``load_prompt(name)``, or the same substitution on ``template``: the
    words of another version of that file (a bench arm, the file at another
    commit)."""
    if not template:
        return load_prompt(name, show=show, **subs)
    from common import show_prompt_subs
    for key, value in {**show_prompt_subs(show), **subs}.items():
        template = template.replace("{{" + key + "}}", "" if value is None else str(value))
    return template


#: Dec 26 2026: the two briefs she can walk in with. The second goes with the
#: line writer (what a listener now wants to know; most turns the question
#: alone) and a guest gets it only while the writer is on, so one switch
#: turns both on, and both off.
BRIEF_FILE = "mira_system_prompt.txt"
BRIEF_FILE_WITH_WRITER = "mira_system_prompt_next.txt"


def compile_mira_prompt(interview: dict, app: dict, brief: dict, template: str = "",
                        writer: bool | None = None) -> str:
    """Mira's system prompt for this interview, branded for its show.

    The show (name, premise, opening line, closing question) comes from
    ``show_for(interview, app)`` — the ``show`` column on the interview,
    then the application, then the default show for pre-migration rows.
    ``template``: another version of the prompt file (a rehearsal's current
    arm compiles main's for the same guest). ``writer``: whether the line
    writer is on in this room (default: what a guest gets today).
    """
    show = show_for(interview, app)
    minutes = planned_minutes(interview, app)
    writer = writer_in_room() if writer is None else writer
    research = brief.get("bio_research", "")
    # Nov 5 2026: numbered, in the running order the room moves through.
    q_text = "\n".join(f"{n}. {q['question']}"
                       for n, q in enumerate(interview_plan(brief), 1))
    prompt = filled_prompt(
        BRIEF_FILE_WITH_WRITER if writer else BRIEF_FILE, template, show,
        show_name=show.name,
        show_premise=show.premise,
        opening_line=show.opening_line,
        closing_question=show.closing_question,
        guest_name=app["name"],
        guest_address=spoken_address(app),
        guest_address_rule=address_rule(app),
        guest_title=app.get("title") or "",
        guest_details=guest_details(app),
        guest_organization=app.get("organization", ""),
        episode_thesis=interview.get("episode_thesis")
        or brief.get("episode_thesis_draft", ""),
        guest_brief=plain_brief(research) if writer else research,
        likely_questions=q_text,
        guest_notes=guest_notes_block(app),
        guest_agenda=guest_agenda_block(app),
        cohost_name=cohost_name(),
        cohost_first=cohost_name().split()[0],
        cohost_block=cohost_block(host_mode_enabled(interview)),
        cohost_intro_step=cohost_intro_step(host_mode_enabled(interview)),
        cohost_craft=cohost_craft(host_mode_enabled(interview), show),
        planned_minutes=minutes,
        # The lightning round needs about a third of a short interview and a
        # fixed quarter-hour of a long one, or a 20-minute conversation is
        # half lightning round.
        lightning_at=max(4, min(15, round(minutes / 3))),
        guest_shape=shape_block(interview, app),
        # What one previous guest said on this guest's subject, as an offer.
        carry_the_show=carry_the_show_block(show, exclude_email=app.get("email", ""), app=app),
        # Sept 17 2026: the standing lessons go near the TOP, right after the
        # guest, not on the end of four thousand words of craft. The prompt
        # was cut to a third so they carry the weight they are meant to.
        lessons=lessons_block(show.slug),
    ) + variety_block(show.slug)
    # Oct 21 2026: the compiled prompt was 43,000 characters for one guest,
    # under 6,000 of them about that guest. A brief is what a host reads in
    # the minute before the room opens; past this it is a rulebook again.
    if len(prompt) > PROMPT_MAX_CHARS:
        logger.warning("Mira's compiled prompt is %d characters (budget %d) for %s",
                       len(prompt), PROMPT_MAX_CHARS, app.get("name"))
    return prompt


# Dec 26 2026: a research note as a host reads it. The brief's text reached
# Mira's prompt with its citation markup ("[[2]](https://x.com/...)") and
# markdown in it, in every room since the research step began citing.
_CITE_RE = re.compile(r"\s*\[\[\d+\]\]\([^)\s]*\)|\s*\[\d+\](?!\()")
_MD_LINK_RE = re.compile(r"\[([^\]\n]+)\]\((?:https?://|mailto:)[^)\s]*\)")
_BARE_URL_RE = re.compile(r"\s*\(?https?://[^\s)]+\)?")


def plain_brief(text: str, limit: int = 0) -> str:
    """The note without citation marks, links and markdown; with ``limit``,
    cut at the end of a sentence, never inside one."""
    out = _CITE_RE.sub("", str(text or ""))
    out = _MD_LINK_RE.sub(r"\1", out)
    out = _BARE_URL_RE.sub("", out)
    out = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", out)
    out = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", out)
    out = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", out)
    out = re.sub(r"[ \t]+", " ", out)
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    if limit and len(out) > limit:
        head = out[:limit]
        ends = [m.end() for m in re.finditer(r"[.!?][\"')\]]?(?=\s|$)", head)]
        out = head[:ends[-1]].strip() if ends else head.rsplit(" ", 1)[0].strip()
    return out


#: Dec 26 2026: the text model that writes Mira's next line while the guest
#: is still finishing (voximplant/scenarios/age_of_ai_interview.js, "The line
#: writer at work in the room"). ON since Dec 27 2026, after its rehearsals with
#: real voices passed (docs/reviews/mira_interview_review_2026_12_26.md section
#: 7.9). The repo variable VOICES_LINE_WRITER ("1" / "0") overrides without a
#: commit, so it can be stopped before a booked room.
LINE_WRITER_LIVE = True
#: Text, never the voice model: it answers in about a second and a half
#: (line bench, Dec 26: median 1.45-1.66 s). grok-4.7 was as good or better
#: and took over a minute, so it can mark the lines but not write them.
LINE_WRITER_MODEL = "grok-4.3"
LINE_WRITER_EFFORT = "none"
#: "say": the platform speaks the words without the model (xAI's
#: force_message). "hand": her own voice session is told to say them.
#: Rehearsed Dec 27 2026: the platform said 41 of 41 lines as written and the
#: closing round finished; her voice said 6 of 30 and the round was lost.
LINE_WRITER_DELIVERY = "say"
#: The writer reads the whole conversation; the background settles who is
#: talking, so it is an extract and never the file on them. Dec 26 2026, bench
#: h1: a brief with half of it and without the plan lost to this one with a
#: listener (20 of 55) and asked about unheard things more often, not less. The
#: room refuses those lines instead (``writerUnheard``).
LINE_WRITER_BACKGROUND_MAX = 1500
#: The producer in her ear (prompts/producer_note.txt): a slower model that
#: reads the hour while the guest talks and leaves the writer a note on its
#: shape. It has the length of an answer, not a second, so it may reason, and
#: it can use more of the file on them.
PRODUCER_ON = True
PRODUCER_MODEL = "grok-4.6"
PRODUCER_EFFORT = "low"
PRODUCER_BACKGROUND_MAX = 3500


def line_writer_live(default: bool | None = None) -> bool:
    """The switch: VOICES_LINE_WRITER, else ``default`` (this checkout's
    LINE_WRITER_LIVE; a rehearsal's baseline passes main's)."""
    value = (os.environ.get("VOICES_LINE_WRITER") or "").strip().lower()
    if value in ("1", "true", "on", "yes"):
        return True
    if value in ("0", "false", "off", "no"):
        return False
    return LINE_WRITER_LIVE if default is None else default


#: Only a scenario with the line writer in it defines this.
WRITER_MARK = "function writerMessages("


@functools.lru_cache(maxsize=1)
def scenario_has_writer() -> bool:
    """Is the line writer in the scenario the account runs for a guest?
    Asked once a process."""
    try:
        from voximplant.api_clients.voximplant_client import live_scenario_has
        found = live_scenario_has(WRITER_MARK)
    except Exception as exc:  # noqa: BLE001 — unread is "not there": the room stays as it is today
        logger.warning("Line writer off: the deployed scenario could not be read (%s)", type(exc).__name__)
        return False
    if not found:
        logger.warning("Line writer off: the deployed scenario does not have it (run 'Deploy Voximplant scenario')")
    return found


def writer_in_room() -> bool:
    """Does a guest's room get the line writer? The switch says so, and the
    scenario that will answer their call has it (Dec 27 2026). The brief that
    goes with the writer leaves out what the writer does for her, so a room on
    an older scenario would be worse than today's. There, and whenever the
    account cannot be read, everything stays as it is, and merging, deploying
    and switching on can happen in any order."""
    return line_writer_live() and scenario_has_writer()


def line_writer_seed(interview: dict, app: dict, brief: dict, delivery: str = "",
                     producer: bool | None = None, words=None) -> dict:
    """The run row's ``grok_session_log.line_writer``: the briefs and the
    settings, exactly as the scenario's ``writerCfg`` reads them. ``producer``:
    whether the note on the shape of the hour is written too (default:
    ``PRODUCER_ON``). ``words``: reads a prompt file by name from somewhere
    else (a rehearsal's baseline reads main's)."""
    from craft import brief_id
    words = words or (lambda name: "")
    mine = words("line_writer.txt")
    seed = {
        "on": True,
        "brief": compile_line_writer(interview, app, brief, template=mine),
        # which version wrote this room, for the weekly exam
        "brief_id": brief_id(mine or show_for(interview, app).prompt_path("line_writer.txt").read_text(encoding="utf-8")),
        "round_brief": compile_round_writer(interview, app, template=words("round_writer.txt")),
        "model": LINE_WRITER_MODEL,
        "effort": LINE_WRITER_EFFORT,
        "deliver": delivery if delivery in ("hand", "say") else LINE_WRITER_DELIVERY,
    }
    if PRODUCER_ON if producer is None else producer:
        seed["producer"] = {"brief": compile_producer(interview, app, brief, template=words("producer_note.txt")),
                            "model": PRODUCER_MODEL, "effort": PRODUCER_EFFORT}
    return seed


def _hour_notes(interview: dict, app: dict, brief: dict) -> dict:
    """What the writer and the producer are both told about the hour."""
    from common import guest_details as _details
    thesis = str(interview.get("episode_thesis") or brief.get("episode_thesis_draft") or "").strip()
    limits = " ".join(str(app.get("off_limits") or "").split())
    return {
        "host_name": "Mira",
        "guest_line": f"{app.get('name') or 'The guest'}{_details(app)}.",
        "episode_thesis": f"What this conversation is for: {thesis}" if thesis else "",
        "claims": f"They asked us to keep to this: {limits}" if limits and limits.lower() not in ("none", "no", "n/a") else "",
    }


def compile_producer(interview: dict, app: dict, brief: dict, plan: list | None = None,
                     template: str = "") -> str:
    """The brief of the model that keeps the shape of the hour while the guest
    talks (prompts/producer_note.txt; the room's ``producerMessages``)."""
    items = plan if plan is not None else interview_plan(brief)
    lines = []
    for n, q in enumerate(items, 1):
        text = q["question"] if isinstance(q, dict) else str(q)
        curious = str(q.get("curious") or "").strip() if isinstance(q, dict) else ""
        lines.append(f"{n}. {text}" + (f" (to find out: {curious})" if curious else ""))
    topics = [" ".join(str(t).split()) for t in (app.get("topics") or []) if str(t).strip()]
    asked = f"The guest asked to talk about: {'; '.join(topics)}.\n" if topics else ""
    subs = dict(_hour_notes(interview, app, brief),
                background=plain_brief(brief.get("bio_research") or "", PRODUCER_BACKGROUND_MAX),
                plan=(asked + "Prepared subjects, by number:\n" + "\n".join(lines)) if lines else asked.strip())
    text = filled_prompt("producer_note.txt", template, show_for(interview, app), **subs)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def compile_round_writer(interview: dict, app: dict, template: str = "") -> str:
    """The brief for the one sentence between a closing answer and the next
    fixed closing question (prompts/round_writer.txt)."""
    from common import guest_details as _details
    text = filled_prompt("round_writer.txt", template, show_for(interview, app), host_name="Mira",
                         guest_line=f"{app.get('name') or 'The guest'}{_details(app)}.")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def compile_line_writer(interview: dict, app: dict, brief: dict, plan: list | None = None,
                        template: str = "") -> str:
    """The brief of the text model that writes Mira's next line (Dec 26 2026;
    the room's ``writerMessages`` sends it, the line bench scores it).
    ``plan``: the prepared questions as text (default: this brief's own).
    ``template``: other words for the prompt file, for the bench."""
    show = show_for(interview, app)
    questions = plan if plan is not None else [q["question"] for q in interview_plan(brief)]
    planned = ""
    if questions:
        planned = ("Subjects prepared for the hour, in order; the note at the end says which is next:\n"
                   + "\n".join(f"{n}. {q}" for n, q in enumerate(questions, 1)))
    subs = dict(_hour_notes(interview, app, brief), plan=planned,
                background=plain_brief(brief.get("bio_research") or "", LINE_WRITER_BACKGROUND_MAX))
    text = filled_prompt("line_writer.txt", template, show, **subs)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def when_text(iso: str, guest_tz: str = "") -> str:
    """Same wording as the prep brief: Vancouver time (the network's zone), with
    the guest's own clock alongside when the booking told us their zone."""
    return pacific_time(iso, guest_tz or None)


def reminder_email(interview: dict, app: dict, show, manage: str,
                   soon: bool = False) -> "tuple[str, str]":
    """Mira's reminder, in her own voice (Sept 28 2026). ``soon`` is the
    short-notice version sent when the studio opens."""
    import html as _h
    studio = show.studio_url(interview["id"]) + "&role=guest"
    when = when_text(interview.get("scheduled_at", ""), interview.get("guest_timezone") or "")
    first = _h.escape(first_name(app))
    closing = is_closing_session(interview)
    if soon:
        subject = f"Your {show.name} studio is open"
        lead = ("The studio is open and I'm ready when you are. We start in about "
                "ten minutes.")
    else:
        # Oct 22 2026: named, so two guests' reminders never share a thread.
        subject = (f"{first_name(app)}, our closing session for {show.name} is in about two hours"
                   if closing else
                   f"{first_name(app)}, our interview on {show.name} is in about two hours")
        lead = (f"We're on for {_h.escape(when)}, about two hours from now."
                if when else "We're on in about two hours.")
    parts = [f"<p>Hi {first},</p>", f"<p>{lead}</p>"]
    # Oct 8 2026 (Patrick): every interview email says what it's about.
    about = "" if soon else interview_subject(interview, app)
    if about:
        label = "The conversation we're finishing" if closing else "What we'll talk about"
        parts.append(f"<p><strong>{label}:</strong> {_h.escape(about)}</p>")
    if soon:
        # Oct 1 2026: the last email before the interview repeats the way in,
        # step by step. Jonathan had the page open and never got past step 2.
        parts.append("<p>Headphones on, and from your computer for the best sound.</p>")
        parts.append(str(studio_steps_html(studio)))
    else:
        parts.append(GUEST_AUDIO_HTML)
        check = interview.get("setup_check") or {}
        if isinstance(check, dict) and check.get("mic") == "ok":
            parts.append("<p>Your setup test passed, thank you. Use the same computer, "
                         "browser and headphones today and you're all set.</p>")
        else:
            parts.append(
                '<p style="background:#fffbeb;border-left:4px solid #d97706;padding:.7em 1em">'
                f'<strong>Please take 30 seconds now:</strong> <a href="{studio}&test=1">run '
                "the setup test</a> on the computer, browser and headphones you'll use. It "
                "confirms I'll hear you clearly, and anything it finds is easy to fix now and "
                "hard to fix at the start time.</p>")
        parts.append(str(studio_steps_html(studio)))
        # Nov 11 2026: how the hour goes, in writing (engine.brand owns it),
        # so the spoken opening never has to carry it. A closing session is
        # a short finish, not an hour, and keeps its own email.
        if not closing:
            from engine.brand import mira_hour_html
            parts.append(mira_hour_html())
    if manage and not soon:
        parts.append(f'<p>If today doesn\'t work after all, <a href="{manage}">move or '
                     "cancel it here</a>. One tap, no explanation needed; I would much "
                     "rather know.</p>")
    parts.append(mira_signature_html(show))
    return subject, "".join(parts)


def send_guest_reminder(interview: dict, app: dict, show, manage: str,
                        soon: bool = False) -> None:
    subject, body = reminder_email(interview, app, show, manage, soon=soon)
    # Oct 9 2026: the two-hour reminder is guest correspondence like the
    # rest, so Patrick, Dan and the publicist see it. The studio-open nudge
    # ten minutes out stays between Mira and the guest.
    if soon:
        send_email(app.get("email", ""), subject, body)
    else:
        send_email(app.get("email", ""), subject, body, cc_operator=True,
                   cc=[str(app.get("publicist_email") or "")])


def xai_credit_stop() -> str:
    """The provider's words when the xAI account is out of credit, else "".

    Oct 23 2026: the account ran dry at 09:45 UTC and an interview was booked
    for 20:45 the same day. Mira's live room is a Grok Voice session on that
    account, so a guest would have joined a room nobody could speak in. One
    one-token completion at the T-2h reminder is enough to know; any other
    failure (network, a bad key) answers "" — only a billing stop, read by
    the same matcher the show runs use, raises the alarm."""
    key = os.environ.get("GROK_API_KEY") or os.environ.get("XAI_API_KEY") or ""
    if not key:
        return ""
    try:
        r = requests.post(
            "https://api.x.ai/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": "grok-4.3", "max_tokens": 1,
                  "messages": [{"role": "user", "content": "ok"}]},
            timeout=30)
    except Exception:  # noqa: BLE001 — a blip is not a billing stop
        return ""
    if r.status_code < 400:
        return ""
    from engine.provider_quota import is_quota_exhausted
    return r.text[:400] if is_quota_exhausted(r.text) else ""


def credit_alert(interview: dict, app: dict, show, stop: str) -> None:
    """Tell Patrick the room cannot run, while there is time to fix it."""
    when = pacific_time(interview.get("scheduled_at") or "")
    guest = app.get("name") or "the guest"
    text = (f"{show.name}: the xAI account is out of credit and {guest}'s "
            f"interview starts {when}. Mira's room runs on that account — add "
            "credits or raise the spending limit at console.x.ai → Billing "
            "now, or reschedule the guest. Provider said: " + stop)
    notify_operator(text, critical=True)
    try:
        send_email(OPERATOR_EMAIL, f"Mira cannot run {guest}'s interview: xAI out of credit",
                   f"<p>{text}</p>")
    except Exception:  # noqa: BLE001
        logger.exception("credit alert email failed")


#: Nov 3 2026: the credit stop that killed the Oct 23 slate (16 failed + 11
#: cancelled show runs, 4 of 21 published on time) was found by the first
#: show's pre-flight, hours after the account ran dry; the only earlier
#: check was Mira's T-2h reminder above. This tick holds GROK_API_KEY, so at
#: the 03:00 ET slot — an hour before the first show of the Eastern schedule
#: (UC, 04:00 ET) — it sends the same one-token ping and, on the provider's
#: quota wording, posts the quota message to the operator webhook and emails
#: him. The Voices Worker holds no xAI key and runs UTC, which is why the
#: ping lives here and not there. The slot is the TOP OF THE HOUR because
#: that is the one tick the Worker dispatches unconditionally (its hourly
#: catch-all, ``hourTop`` in workers/voices/src/index.ts); every other
#: five-minute tick runs only while an interview is near its slot, and
#: GitHub's own */5 cron arrives hours late — a half-hour slot would have
#: been pinged almost never. The window is fifteen minutes so a run queued
#: behind a live fire tick (the job's 15-minute cap) still lands inside it;
#: a second tick in the window (an interview near, or GitHub's fallback
#: cron) can at worst repeat the alert, never miss it.
CREDIT_PING_TZ = "America/New_York"
CREDIT_PING_SLOT = (3, 0)
CREDIT_PING_SLOT_MINUTES = 15
FIRST_SHOW_SLOT_EASTERN = "04:00"


def credit_ping_due(now: "dt.datetime | None" = None) -> bool:
    """True inside the 03:00-03:15 Eastern slot (wall time, never UTC)."""
    from zoneinfo import ZoneInfo
    t = (now or _now()).astimezone(ZoneInfo(CREDIT_PING_TZ))
    hour, minute = CREDIT_PING_SLOT
    return t.hour == hour and minute <= t.minute < minute + CREDIT_PING_SLOT_MINUTES


def slate_credit_alert(stop: str) -> None:
    """Tell Patrick before the slate what the first show would find."""
    from engine.provider_quota import quota_message
    text = (f"xAI credit stop before the slate: the first show runs at "
            f"{FIRST_SHOW_SLOT_EASTERN} ET and every show after it would fail at "
            "its pre-flight ping.\n\n" + quota_message("xAI", stop))
    notify_operator(text, critical=True)
    try:
        send_email(OPERATOR_EMAIL, "xAI out of credit before this morning's slate",
                   "<p>" + text.replace("\n", "<br>") + "</p>")
    except Exception:  # noqa: BLE001
        logger.exception("slate credit alert email failed")


def check_credit_before_slate(now: "dt.datetime | None" = None) -> str:
    """At the 03:00 ET slot, one ping. Returns the provider's words when it
    is a billing stop (and alerts), else ""."""
    if not credit_ping_due(now):
        return ""
    stop = xai_credit_stop()
    if stop:
        slate_credit_alert(stop)
    else:
        logger.info("credit check before the slate: xAI accepts requests")
    return stop


def send_reminders() -> None:
    lo, hi = _now() + REMINDER_AHEAD[0], _now() + REMINDER_AHEAD[1]
    due = sb_select(
        "interviews",
        "status=eq.briefed&reminder_sent_at=is.null"
        f"&scheduled_at=gte.{_iso(lo)}&scheduled_at=lte.{_iso(hi)}",
    )
    for interview in due:
        try:
            app_rows = sb_select("guest_applications",
                                 f"id=eq.{interview['application_id']}")
            app = app_rows[0] if app_rows else {}
            show = show_for(interview, app)
            # Claim the reminder FIRST. Sept 10 2026 (Matt Davis): the guest
            # SMS threw on an un-normalised number, so reminder_sent_at was
            # never written and every 5-minute tick re-ran this block —
            # Patrick got five copies of the co-host email. A reminder is
            # best-effort; it must never be retried in a loop.
            sb_update("interviews", f"id=eq.{interview['id']}",
                      {"reminder_sent_at": _iso(_now())})
            stop = xai_credit_stop()
            if stop:
                credit_alert(interview, app, show, stop)
            # Phase 2: Patrick's T-2h co-host link goes out first (his own
            # SMS/email, never to the guest) — it does not depend on the
            # guest having a phone on file.
            if host_mode_enabled(interview):
                notify_host(interview, app, show, when="in about 2 hours")
            # Sept 15 2026 (Erica Sell): the only reminder was an SMS with a
            # studio link and no way to say "not today". A guest who cannot
            # make it has to either reply to an email nobody is watching or
            # simply not turn up, and not turning up is what they choose. The
            # reminder now offers the other door, in the message and in the
            # text, two hours out — which is early enough to be useful.
            manage = manage_url(interview)
            try:
                send_guest_reminder(interview, app, show, manage)
            except Exception:  # noqa: BLE001 — the SMS is the primary reminder
                logger.exception("Reminder email failed for %s (non-fatal)",
                                 interview["id"])
            phone = to_e164(app.get("phone"))
            if not phone:
                logger.warning("Interview %s: no usable phone (%r) — guest "
                               "reminder SMS skipped", interview["id"],
                               app.get("phone"))
                notify_operator(show.slack(
                    f"{app.get('name') or 'guest'} has no usable phone number "
                    f"({app.get('phone')!r}) — no reminder texts for this "
                    "interview; the emailed studio link still works."))
                continue
            from voximplant.api_clients.voximplant_client import send_sms
            caller_id = interview.get("caller_id") or os.environ.get(
                "VOXIMPLANT_CALLER_ID", "")
            # Oct 27 2026: every interview is the studio; no "I'll call you".
            text = (
                f"Mira here, from {show.name} (Nerra Network). Your "
                "interview starts in about two hours. For the best sound, "
                "join from a computer with headphones and a good mic. "
                "Open your link, press Check my microphone until it says "
                f"Sounds good, then Join: {show.studio_url(interview['id'])}"
                + (f" — can't make it? {manage}" if manage else "")
                + " — Mira"
            )
            send_sms(phone, text, source_number=caller_id or None)
            logger.info("Reminder SMS sent for interview %s", interview["id"])
        except Exception:  # noqa: BLE001 — a reminder failure must not stop firing
            logger.exception("Reminder failed for %s (non-fatal)",
                             interview["id"])


def fire_due_interviews() -> int:
    lo = _now() - dt.timedelta(minutes=FIRE_GRACE_BEHIND_MIN)
    unlock_hi = _now() + dt.timedelta(minutes=max(FIRE_WINDOW_AHEAD_MIN, STUDIO_UNLOCK_AHEAD_MIN))
    hi = _now() + STAGE_AHEAD
    # status=in.(briefed,scheduled): short-notice bookings (inside the daily
    # prep cron's 12-36h lookahead) arrive still `scheduled` with no brief —
    # they get an inline brief below instead of silently never firing
    # (July 2026: booking opened to 24/7 with 15-min notice).
    due = sb_select(
        "interviews",
        f"status=in.(briefed,scheduled)"
        f"&scheduled_at=gte.{_iso(lo)}&scheduled_at=lte.{_iso(hi)}",
    )
    failures = 0
    for interview in due:
        when = _parse(interview["scheduled_at"])
        # Oct 27 2026: every interview is the browser studio. A row that
        # still says pstn (set by hand, or from before today) is staged as a
        # studio like any other; nothing here dials a phone.
        if (interview.get("call_mode") or "webrtc") != "webrtc":
            logger.warning("Interview %s says call_mode=%r; phone interviews are "
                           "retired, staging the studio", interview["id"],
                           interview.get("call_mode"))
        # An interview without a co-host is staged ahead and opened by the
        # Worker when the guest arrives; one with a co-host opens at T-12.
        studio = not host_mode_enabled(interview)
        in_window = not when or when <= unlock_hi
        if not studio and not in_window:
            continue
        # Idempotency: a delayed/parallel tick must not double-call.
        # A run that was cancelled or failed is history, not an active run:
        # a guest who rebooked onto the same interview row must still be
        # fired (Sept 24 2026: Dr. Brandt sat in the studio because his
        # cancelled Sept 22 run blocked the new slot).
        active = sb_select("interview_runs",
                           f"interview_id=eq.{interview['id']}"
                           f"&status=not.in.(failed,cancelled)") or []
        # Oct 8 2026: a run staged for a slot the guest has since moved
        # (Jason Shumard and Priyanka Sharma were staged on Oct 6 for Oct 7
        # and rebooked to the 13th and 20th) would open a week later with a
        # week-old prompt: none of the lessons adopted in between, no
        # end-of-turn setting. Stage it again for the new time instead.
        stale = [r for r in active if r.get("status") == "staged"
                 and r.get("scheduled_for") and when
                 and _parse(r["scheduled_for"]) != when]
        for r in stale:
            sb_update("interview_runs", f"id=eq.{r['id']}&status=eq.staged",
                      {"status": "cancelled",
                       "disconnect_reason": "re-staged: the interview moved"})
            logger.info("Run %s was staged for %s; the interview moved to %s, "
                        "staging it again", r["id"], r["scheduled_for"],
                        interview["scheduled_at"])
        if [r for r in active if r not in stale]:
            logger.info("Interview %s already has an active run — skipping",
                        interview["id"])
            for r in active:
                if r not in stale:
                    refresh_staged_prompt(r, interview)
            if studio and in_window and not interview.get("reminder_sent_at"):
                start_time_email(interview)
            continue
        show = show_for(interview)
        try:
            app = sb_select("guest_applications",
                            f"id=eq.{interview['application_id']}")[0]
            show = show_for(interview, app)
            brief_rows = sb_select("interview_briefs",
                                   f"interview_id=eq.{interview['id']}")
            if is_closing_session(interview):
                brief = {}
            elif not brief_rows:
                # Short-notice booking: the daily prep cron never saw this
                # interview. Generate the brief inline (same code path as
                # the T-1d workflow) so Mira still calls; the guest gets
                # the prep email immediately instead of a day ahead.
                from generate_briefs import email_brief_to_guest, generate_brief
                logger.warning(
                    "Interview %s due with no brief (short-notice booking) — "
                    "generating inline", interview["id"])
                brief = generate_brief(interview, app)
                try:
                    email_brief_to_guest(interview, app, brief)
                except Exception:  # noqa: BLE001 — email is best-effort here
                    logger.exception("Inline brief email failed (non-fatal)")
                sb_update("interviews", f"id=eq.{interview['id']}",
                          {"status": "briefed",
                           "episode_thesis": brief["episode_thesis_draft"]})
            else:
                brief = brief_rows[0]
            # Sept 15 2026 (Erica Sell): the only reminder was an SMS with a
            # studio link and no way to say "not today". A guest who cannot
            # make it has to either reply to an email nobody is watching or
            # simply not turn up, and not turning up is what they choose. The
            # reminder now offers the other door, in the message and in the
            # text, two hours out — which is early enough to be useful.
            manage = manage_url(interview)
            # Sept 28 2026: this used to send the "in about two hours" email a
            # second time, ten minutes before the start. Only a guest who never
            # got the two-hour reminder (a short-notice booking) hears from Mira
            # here, and what they hear is true: we start in a few minutes.
            if in_window and not interview.get("reminder_sent_at"):
                try:
                    send_guest_reminder(interview, app, show, manage, soon=True)
                    sb_update("interviews", f"id=eq.{interview['id']}",
                              {"reminder_sent_at": _iso(_now())})
                except Exception:  # noqa: BLE001 — never blocks the fire
                    logger.exception("Start-time email failed for %s (non-fatal)",
                                     interview["id"])
            phone = to_e164(app.get("phone"))
            if not phone:
                # A missing or bad number only costs the reminder texts.
                logger.warning("Interview %s: guest phone %r unusable — no "
                               "reminder texts", interview["id"], app.get("phone"))
            # Mira's number sends the reminder texts; no call is placed from it.
            # Oct 27 2026: it is no longer required to stage a studio.
            caller_id = interview.get("caller_id") or os.environ.get(
                "VOXIMPLANT_CALLER_ID", "")
            host_mode = host_mode_enabled(interview)
            # Oct 28 2026: the studio records the guest's camera in the browser
            # when the show says so (Worker studio-state reads it off the log).
            # Dec 27 2026: built before the prompt, because the brief that goes
            # with the line writer is only for a run that carries one.
            run_log = room_log_seed(
                show, app, None if is_hello_session(interview) or is_closing_session(interview) else brief,
                interview)
            run = insert_interview_run({
                "interview_id": interview["id"],
                "mira_system_prompt": compile_prompt_for(interview, app, brief, writer="line_writer" in run_log),
                "session_kind": interview.get("session_kind") or "interview",
                # The length the guest asked for, in the room as well as in
                # the prompt: the scenario's time checks and hard cap read it.
                "planned_minutes": planned_minutes(interview, app),
                "voice_preset": "ara",
                # Oct 8 2026: the scenario has always read this off the run row
                # and nothing ever wrote it, so every interview ran on its 1.1 s
                # default. About ten interruptions an hour at 1.1 s, and Scott
                # Pulcini felt hurried; 1.3 s waits out a breath between clauses.
                "turn_detection": turn_detection(),
                # Oct 15 2026 (Grok Voice 3.0): the proper nouns the live
                # transcription should spell right. Read by the scenario into
                # audio.input.transcription.keyterms; [] sends nothing.
                "keyterms": keyterms_for(app, show, cohost_name()),
                "tools": mira_tools(interview, app),
                "guest_phone": phone,
                "caller_id": caller_id or "",
                "scheduled_for": interview["scheduled_at"],
                # Phase 2 co-host: the scenario dials this Voximplant user
                # into the conference (host_user column, migration
                # 20260906_cohost_conference.sql).
                "host_mode": host_mode,
                "host_user": os.environ.get("VOX_HOST_USER", "").strip() or "host",
                **room_clips(show),
                **({"grok_session_log": run_log} if run_log else {}),
                **({"status": "staged"} if studio else {"status": "awaiting_guest"}),
            })
            if host_mode:
                notify_host(interview, app, show, when="in 10 min")

            if studio:
                logger.info("Interview %s (run %s, %s) staged; the studio opens "
                            "when the guest arrives: %s", interview["id"], run["id"],
                            show.slug, show.studio_url(interview["id"]))
                continue
            # No outbound dial, ever. The run row is the studio's green
            # light: the guest's browser polls /voices/studio-state, sees
            # ready, and joins; the scenario starts on the inbound call
            # (CallAlerting) and flips the run to in_progress itself.
            logger.info(
                "Interview %s (run %s, %s) awaiting guest in the studio: "
                "%s", interview["id"], run["id"], show.slug,
                show.studio_url(interview["id"]))
        except Exception as exc:  # noqa: BLE001
            if not in_window:
                # Staging hours ahead: the next tick tries again. Only a
                # failure at the start time is the operator's problem.
                logger.exception("Staging failed for interview %s (will retry)",
                                 interview["id"])
                continue
            failures += 1
            logger.exception("Firing failed for interview %s", interview["id"])
            sb_update("interviews", f"id=eq.{interview['id']}",
                      {"status": "failed"})
            notify_operator(
                show.slack(f"interview {interview['id']} FAILED to fire: {exc}"),
                critical=True,
            )
    return failures


def start_time_email(interview: dict) -> None:
    """The "we start in a few minutes" email for a guest who never had the
    two-hour reminder (a short-notice booking), sent once, at the start."""
    try:
        app = sb_select("guest_applications", f"id=eq.{interview['application_id']}")[0]
        show = show_for(interview, app)
        send_guest_reminder(interview, app, show, manage_url(interview), soon=True)
        sb_update("interviews", f"id=eq.{interview['id']}",
                  {"reminder_sent_at": _iso(_now())})
    except Exception:  # noqa: BLE001 — never blocks anything
        logger.exception("Start-time email failed for %s (non-fatal)", interview["id"])


def _latest_run(interview_id: str) -> "dict | None":
    runs = sb_select("interview_runs",
                     f"interview_id=eq.{interview_id}&order=created_at.desc&limit=1")
    return runs[0] if runs else None


def _claim(interview_id: str, column: str) -> bool:
    """Set ``column`` only if it is still empty: two ticks never both send."""
    rows = sb_update("interviews", f"id=eq.{interview_id}&{column}=is.null",
                     {column: _iso(_now())})
    return bool(rows)


def start_notice_email(interview: dict, app: dict, show) -> "tuple[str, str]":
    """Five minutes before the start (Oct 16 2026, Patrick)."""
    import html as _h
    studio = show.studio_url(interview["id"]) + "&role=guest"
    when = when_text(interview.get("scheduled_at", ""), interview.get("guest_timezone") or "")
    what = "closing session" if is_closing_session(interview) else "interview"
    first = _h.escape(first_name(app))
    subject = f"We start in 5 minutes: your {show.name} studio is open"
    body = (f"<p>Hi {first},</p><p>Our {what} starts in about five minutes"
            + (f" ({_h.escape(when)})" if when else "")
            + ", and the studio is open. I'm ready when you are.</p>"
            f'<p style="font-size:1.1em"><a href="{studio}"><strong>Join your interview here</strong></a></p>'
            "<p>Headphones on, and from your computer for the best sound.</p>"
            + str(studio_steps_html(studio)))
    body += ("<p>One reminder: it's your hour. Skip anything, take me anywhere, start "
             "any answer again, and anything you'd rather not have in the episode comes "
             "out afterwards.</p>"
             "<p>If anything gets in the way, just reply to this email and I'll see it.</p>"
             + mira_signature_html(show))
    return subject, body


def start_notice_sms(interview: dict, show, caller_id: str = "") -> str:
    studio = show.studio_url(interview["id"])
    what = "closing session" if is_closing_session(interview) else "interview"
    return (f"Mira here, from {show.name}. Our {what} starts in about 5 minutes and the "
            f"studio is open: {studio} Headphones on, press Check my microphone, then "
            "Join. See you there. Mira")


def send_start_notices() -> int:
    """T-5: a text and an email to every guest who isn't already in the room."""
    lo, hi = _now() + START_NOTICE_AHEAD[0], _now() + START_NOTICE_AHEAD[1]
    due = sb_select("interviews",
                    "status=in.(briefed,scheduled)&start_notice_at=is.null"
                    f"&scheduled_at=gte.{_iso(lo)}&scheduled_at=lte.{_iso(hi)}")
    sent = 0
    for interview in due:
        try:
            run = _latest_run(interview["id"])
            if run and run.get("guest_joined_at"):
                continue                       # already with Mira
            if not _claim(interview["id"], "start_notice_at"):
                continue
            app_rows = sb_select("guest_applications", f"id=eq.{interview['application_id']}")
            app = app_rows[0] if app_rows else {}
            show = show_for(interview, app)
            if app.get("email"):
                subject, html = start_notice_email(interview, app, show)
                try:
                    # Like the studio-open nudge: between Mira and the guest.
                    send_email(app["email"], subject, html)
                except Exception:  # noqa: BLE001 — the text still goes
                    logger.exception("T-5 email failed for %s", interview["id"])
            phone = to_e164(app.get("phone"))
            if phone:
                from voximplant.api_clients.voximplant_client import send_sms
                caller_id = interview.get("caller_id") or os.environ.get("VOXIMPLANT_CALLER_ID", "")
                send_sms(phone, start_notice_sms(interview, show, caller_id),
                         source_number=caller_id or None)
            logger.info("T-5 notice for %s (%s)", interview["id"],
                        "email and text" if phone else "email only, no usable phone")
            sent += 1
        except Exception:  # noqa: BLE001 — a notice never stops the firing
            logger.exception("T-5 notice failed for %s", interview.get("id"))
    return sent


def text_guest_link(interview_id: str) -> str:
    """Patrick's one-click "send them the link for their phone" (Oct 27 2026;
    it replaced "have Mira call them" when phone interviews were retired).
    Must match textGuestLink() in workers/voices/src/index.ts:
    hex(HMAC_SHA256(ADMIN_TOKEN, "text-guest:" + id))[:40]. "" without
    ADMIN_TOKEN."""
    import hashlib
    import hmac
    token = os.environ.get("ADMIN_TOKEN", "").strip()
    if not token:
        return ""
    sig = hmac.new(token.encode("utf-8"), f"text-guest:{interview_id}".encode("utf-8"),
                   hashlib.sha256).hexdigest()[:40]
    return f"https://api.nerranetwork.com/voices/admin/text-guest?interview={interview_id}&sig={sig}"


def late_alert(interview: dict, app: dict, show, minutes: int) -> "tuple[str, str, str]":
    """(subject, html, sms) for Patrick: the guest hasn't opened the studio."""
    import html as _h
    who = (app.get("name") or "The guest").strip()
    when = pacific_time(interview.get("scheduled_at", ""))
    phone = to_e164(app.get("phone")) or ""
    studio = show.studio_url(interview["id"]) + "&role=guest"
    send_link = text_guest_link(interview["id"])
    notice = "the five-minute text and email" if interview.get("start_notice_at") else "the reminders"
    subject = f"{show.short_label}: {who} hasn't opened the studio, {minutes} minutes in"
    parts = [f"<p>Hi Patrick,</p><p>{_h.escape(who)}'s interview was at {_h.escape(when)}. "
             f"{minutes} minutes in, they still haven't opened their studio link, after "
             f"{notice}.</p><p>What you can do now:</p><ul>"]
    if phone:
        parts.append(f'<li>Call or text them yourself: <a href="tel:{phone}">{_h.escape(phone)}</a></li>')
    if send_link:
        parts.append(f'<li><a href="{send_link}">Send them their studio link for their phone</a> '
                     "(a text and an email), in case the computer is the problem.</li>")
    if app.get("email"):
        parts.append(f"<li>Email them: {_h.escape(app['email'])}</li>")
    parts.append(f'<li>Their studio link, to send on: <a href="{studio}">{studio}</a></li></ul>'
                 f"<p>If nobody arrives, I'll send them the reschedule email {NO_SHOW_AFTER_MIN} "
                 "minutes after the start.</p><p>Mira</p>")
    sms = (f"{show.short_label}: {who} hasn't opened the studio, {minutes} min after the start."
           + (f" Phone {phone}." if phone else " No phone on file."))
    return subject, "".join(parts), sms


def send_late_alerts() -> int:
    """T+5: Patrick hears at once about a guest who never opened the studio.
    A guest who opened it and is stuck is the studio page's own alert
    (setup_check.stuck_alerted_at), so it is not sent twice."""
    now = _now()
    lo, hi = now - LATE_ALERT_AFTER[1], now - LATE_ALERT_AFTER[0]
    due = sb_select("interviews",
                    "status=in.(briefed,scheduled)&late_alert_at=is.null"
                    f"&scheduled_at=gte.{_iso(lo)}&scheduled_at=lte.{_iso(hi)}")
    sent = 0
    for interview in due:
        try:
            run = _latest_run(interview["id"])
            if run and (run.get("guest_joined_at")
                        or run.get("status") not in ("staged", "awaiting_guest")):
                continue
            check = interview.get("setup_check") if isinstance(interview.get("setup_check"), dict) else {}
            stuck_at = _parse(check.get("stuck_alerted_at"))
            start_at = _parse(interview.get("scheduled_at"))
            # Oct 27 2026: only an alert raised for THIS slot counts; one from
            # before the interview moved used to silence this one for good.
            if stuck_at and (not start_at or stuck_at >= start_at - dt.timedelta(minutes=15)):
                continue                       # the page already told him
            # Oct 27 2026: "awaiting_guest" only meant the page was opened
            # once (a tab closed at T-10 stayed "open" forever, and a co-host
            # run is created awaiting_guest). The page polls every ten
            # seconds and the Worker stamps studio_seen_at; a page seen in the
            # last two minutes is open, and its own stuck alert covers it.
            seen = _parse(interview.get("studio_seen_at"))
            if seen and now - seen < dt.timedelta(minutes=2):
                continue
            if not _claim(interview["id"], "late_alert_at"):
                continue
            app_rows = sb_select("guest_applications", f"id=eq.{interview['application_id']}")
            app = app_rows[0] if app_rows else {}
            show = show_for(interview, app)
            start = _parse(interview.get("scheduled_at"))
            minutes = max(1, round((now - start).total_seconds() / 60)) if start else 5
            subject, html, sms = late_alert(interview, app, show, minutes)
            try:
                send_email(OPERATOR_EMAIL, subject, html, cc_guest_team=False)
            except Exception:  # noqa: BLE001
                logger.exception("late-guest email failed for %s", interview["id"])
            phone = operator_phone()
            if phone:
                from voximplant.api_clients.voximplant_client import send_sms
                send_sms(phone, sms, source_number=interview.get("caller_id")
                         or os.environ.get("VOXIMPLANT_CALLER_ID", "") or None)
            notify_operator(show.slack(f"{app.get('name') or 'guest'} hasn't opened the "
                                       f"studio, {minutes} min after the start"))
            sent += 1
        except Exception:  # noqa: BLE001
            logger.exception("late-guest alert failed for %s", interview.get("id"))
    return sent


NO_SHOW_AFTER_MIN = 40


def sweep_browser_no_shows() -> int:
    """Oct 5 2026, Stan Lewis. A browser interview whose guest never opened
    the studio left its run at awaiting_guest forever: nobody wrote to him,
    nobody told Patrick, and the interview sat at "briefed". Forty minutes
    after the start with no one in, it is a no-show. Oct 27 2026: a guest who
    WAS in the room, and did not come back after it was reopened, is not."""
    cutoff = _iso(_now() - dt.timedelta(minutes=NO_SHOW_AFTER_MIN))
    oldest = _iso(_now() - dt.timedelta(days=2))
    due = sb_select("interviews",
                    "status=in.(briefed,scheduled)"
                    f"&scheduled_at=lte.{cutoff}&scheduled_at=gte.{oldest}")
    handled = 0
    for interview in due:
        try:
            runs = sb_select("interview_runs",
                             f"interview_id=eq.{interview['id']}&order=created_at.desc&limit=1")
            run = runs[0] if runs else None
            if not run or run.get("status") not in ("awaiting_guest", "staged"):
                continue
            app_rows = sb_select("guest_applications", f"id=eq.{interview['application_id']}")
            app = app_rows[0] if app_rows else {}
            show = show_for(interview, app)
            asked = _parse(interview.get("studio_reschedule_sent_at"))
            start_at = _parse(interview.get("scheduled_at"))
            if asked and start_at and asked >= start_at - dt.timedelta(minutes=30):
                # Oct 27 2026: the guest pressed "Pick another time" in the
                # studio and has their move link. Not a no-show: no email, no
                # strike. The interview waits for the new time they pick.
                sb_update("interview_runs", f"id=eq.{run['id']}",
                          {"status": "failed", "disconnect_reason": "reschedule_requested"})
                notify_operator(show.slack(
                    f"{app.get('name') or 'guest'} asked for another time from the studio and "
                    "hasn't picked one yet; their move link is in their inbox."))
                handled += 1
                continue
            if run.get("guest_joined_at"):
                # Oct 27 2026: the guest WAS in the room. The run was reopened
                # (a dropped connection or a fault on our side) and they did
                # not come back. That is not a no-show: nothing goes to the
                # guest, and Patrick decides.
                sb_update("interview_runs", f"id=eq.{run['id']}",
                          {"status": "failed", "disconnect_reason": "abandoned_after_join"})
                sb_update("interviews", f"id=eq.{interview['id']}", {"status": "missed"})
                notify_operator(show.slack(
                    f"{app.get('name') or 'guest'} was in the room earlier, but it closed and they "
                    "didn't come back. Nothing was sent to them; the recording so far is kept on "
                    "the run. Decide whether to reschedule."), critical=True)
                handled += 1
                continue
            sb_update("interview_runs", f"id=eq.{run['id']}",
                      {"status": "failed", "disconnect_reason": "no_show"})
            no_shows = int(interview.get("no_show_count") or 0) + 1
            status = "missed" if no_shows < 2 else "cancelled"
            sb_update("interviews", f"id=eq.{interview['id']}",
                      {"status": status, "no_show_count": no_shows})
            if no_shows < 2 and app.get("email"):
                subject, html = missed_email(interview, app, show, first_name(app))
                send_email(app["email"], subject, html, cc_operator=True,
                           cc=[str(app.get("publicist_email") or "")])
                notify_operator(show.slack(
                    f"{app.get('name') or 'guest'} didn't come into the studio "
                    f"(no-show #{no_shows}); Mira sent the reschedule email"))
            else:
                if app.get("id"):
                    sb_update("guest_applications", f"id=eq.{app['id']}", {"status": "lapsed"})
                notify_operator(show.slack(
                    f"{app.get('name') or 'guest'} second no-show; application lapsed"))
            handled += 1
        except Exception:  # noqa: BLE001 — one guest never stops the sweep
            logger.exception("no-show sweep failed for %s", interview.get("id"))
    return handled


def main() -> int:
    try:
        check_credit_before_slate()
    except Exception:  # noqa: BLE001 — never stops a fire
        logger.exception("credit check before the slate failed")
    send_reminders()
    try:
        sweep_browser_no_shows()
    except Exception:  # noqa: BLE001 — firing matters more
        logger.exception("no-show sweep failed")
    failed = fire_due_interviews()
    # After the fire, so a run that has just been created is the one checked.
    for job in (send_start_notices, send_late_alerts):
        try:
            job()
        except Exception:  # noqa: BLE001 — never fails the fire job
            logger.exception("%s failed", job.__name__)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
