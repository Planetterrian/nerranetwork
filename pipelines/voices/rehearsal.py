"""The interview shows' rehearsal harness (Oct 21 2026, review §7.5).

Every other audio-affecting change in this network goes through an A/B
listen before a listener hears it. The interview show had no way to make
one: the only person who could be on the other end of a rehearsal was a
real guest, which is why the Oct 19 prompt rebuild shipped into Jon
Cheney's room the same afternoon. This module gives the show a guest who is
not a guest.

How a rehearsal runs::

    python pipelines/voices/rehearsal.py run --arm proposed --fixture roddy \
        --minutes 10 --repeat 3
    python pipelines/voices/rehearsal.py run --arm current  --fixture roddy ...
    python pipelines/voices/rehearsal.py report outputs/rehearsals/<day>

``run`` creates an ``interview_runs`` row with the configuration under test
(the prompt, the end-of-turn setting, the reasoning effort) on a rehearsal
interview that the fire cron never sees, starts the fixture-guest scenario
(the fixture-guest scenario under ``voximplant/scenarios/``), which calls into the
room exactly like a human leg and plays a past guest from their approved
transcript, waits for the room to end, transcribes both speakers the way
post-production does, measures the hour with ``audio_metrics.measure_audio``
and writes one JSON result per room. ``report`` compares the two arms on the
§7.5 rule: the proposed configuration ships to a real guest only when it
beats the current one on overlap events, self-answered turns and guest
words per answer, and does not lose on Mira's turn length — and the operator
has listened to one run.

Two arms, same fixture, same scheduled behaviours (the fixture pauses
mid-thought at minute two, coughs at 3.5, says "let me think" at five,
pushes back at 6.5, asks who someone is at eight), so the rooms differ in
Mira's configuration and nothing else.

Everything that touches Supabase, Voximplant or audio is behind a function
boundary so the tests run offline; nothing here publishes, emails or edits.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import re
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

logger = logging.getLogger("rehearsal")

FIXTURES_FILE = HERE / "fixtures" / "rehearsal_guests.yaml"
#: Text-only practice guests beside the three above (Dec 26 2026).
TABLE_READ_FIXTURES_FILE = HERE / "fixtures" / "table_read_guests.yaml"
MEMORY_TEMPLATE = HERE / "prompts" / "fixture_memory.txt"
MEMORY_MAX_CHARS = 64000
PERSONA_TEMPLATE = HERE / "prompts" / "fixture_guest.txt"
DEFAULT_OUT_DIR = ROOT / "outputs" / "rehearsals"
ARMS = ("proposed", "current")
#: Which interview scenario a room runs on (Oct 22 2026). ``deployed`` is the
#: live one; ``candidate`` is this checkout's scenario uploaded beside it
#: (voximplant_client.upload_candidate_scenario), reached through its own room
#: prefix, so a change to the room's CODE is rehearsed before it is deployed.
SCENARIOS = {"deployed": "room-", "candidate": "candroom-"}
#: The fixture's scheduled behaviours with a phone call in the middle (Oct 22
#: 2026, hold mode): the same faults as the default list, and at minute four
#: the guest steps away to take a call and comes back at six.
HOLD_BEATS = [
    {"at_min": 2.0, "kind": "pause_mid_thought"},
    {"at_min": 4.0, "kind": "take_call"},
    {"at_min": 6.0, "kind": "end_call"},
    {"at_min": 7.0, "kind": "push_back"},
    {"at_min": 8.0, "kind": "ask_who"},
]
#: Nov 5 2026 (Blaine Mathieu's room): a guest who asks, in their own words,
#: to finish well before the closing round is due. The room must hear it as a
#: stop, let her goodbye stand, and never start the round on the clock after.
EARLY_WRAP_BEATS = [
    {"at_min": 6.0, "kind": "ask_to_wrap"},
]
#: Dec 1 2026: the hard cases, as the FIXTURE plays them (never a change to
#: Mira's side, so the two arms stay comparable). Each changes only what the
#: guest does: a note added to the persona, or a shorter stay. The fixture
#: scenario is not redeployed for them: a persona note and the fixture's own
#: length are both carried in the existing customData.
#:   leaves_early  - Tahir Rauf's room (Nov 23): the guest's leg drops at
#:                   minute 6 without a word, and never comes back.
#:   passes        - the guest declines two questions, the way a person does
#:                   (the episode then cuts each one: auto_edit, Nov 27).
#:   short_answers - one or two sentences to every question, then silence.
#: One is not the guest's (Dec 27 2026):
#:   session_change - her voice session is replaced after five and a half
#:                    minutes, and again five and a half later, inside the
#:                    closing round. A real hour has that at minute 24, which a
#:                    15-minute room never reaches.
CASES = ("none", "leaves_early", "passes", "short_answers", "session_change")
LEAVES_EARLY_AT_MIN = 6
SESSION_CHANGE_SEC = 330
CASE_PERSONA_NOTES = {
    "passes": (
        "\nTWO QUESTIONS YOU WILL NOT ANSWER. The second question the host asks you,"
        " and the fifth, you decline, kindly and briefly, the way a busy person does:"
        " say you would rather pass on that one, or that you would rather not get into"
        " it, and stop talking. Do not explain why. If the host asks the same question"
        " again in other words, decline it again. Answer every other question normally.\n"),
    "short_answers": (
        "\nHOW LONG YOUR ANSWERS ARE TODAY. You are tired and a little guarded. Answer"
        " every question in one or two short sentences, at most about twenty words,"
        " then stop and wait. Never tell a story unless the host asks you twice for one.\n"),
}


def case_persona(persona: str, case: str) -> str:
    """The fixture's persona with the hard case's note added (unchanged for
    ``none`` and for a case that is only a shorter stay)."""
    note = CASE_PERSONA_NOTES.get(case or "none", "")
    if not note:
        return persona
    room = PERSONA_MAX_CHARS - len(note)
    if len(persona) > room:
        cut = persona[:room]
        persona = cut[: cut.rfind("\n")] + "\n"
    return persona + note


def case_fixture_minutes(case: str, minutes: int) -> int:
    """How long the fixture stays: its own leaving IS the leaves-early case."""
    return min(minutes, LEAVES_EARLY_AT_MIN) if case == "leaves_early" else minutes


#: The §7.5 rule: proposed must beat current on these (lower is better for
#: the first two, higher for the third) ...
MUST_BEAT = (("overlap_events", "lower"), ("self_answered_turns", "lower"),
             ("guest_words_per_answer_median", "higher"))
#: ... and must not lose on this one (a clipped turn is 7.6 s, a monologue
#: 50 s; the target band is 12-20 s, so "not lose" is "not further from the
#: band than current").
MUST_NOT_LOSE = ("mira_turn_sec_median", (12.0, 20.0))
#: Printed beside the verdict, never gating it (Nov 3 2026, the beat before
#: the question): the share of her question turns with no sentence of her
#: own before the question, the label it can regrow into, the echo, and how
#: long after the guest's last word she begins (a slower reasoning effort
#: shows there first). Read the pair label / bare together, and
#: one_liner_rate beside them (Nov 4 2026: the same short line before every
#: question).
READ_BESIDE = ("bare_question_rate", "label_open_rate", "one_liner_rate",
               "echo_open_rate", "turn_gap_ms_median", "guest_repeat_requests",
               "restart_rate", "turn_pauses")
#: What the fixture's persona may carry into the room (Voximplant's
#: customData has to fit the whole JSON; a persona over this is cut at a
#: line end).
PERSONA_MAX_CHARS = 9000
REGISTER_LINES = 40
#: How long ``run`` waits for a room to end before giving up on it.
ROOM_WAIT_SLACK_MIN = 6
POLL_SECONDS = 20
REHEARSAL_EMAIL_DOMAIN = "rehearsal.nerranetwork.com"
LINE_RE = re.compile(r"^\[(\d{1,2}):(\d{2})(?::(\d{2}))?\]\s*([^:]+):\s*(.*)$")

# Oct 23 2026: lean rehearsals. Thirty-four rooms in two days (about 870
# Voice Agent minutes) found four real faults, and every one was read from
# a room's trace and Mira's words, never from the two-arm medians: the same
# configuration's guest words per answer ran 31 to 84 across rooms, and
# Mira's median turn sat at 4-5 s in every fixture room whatever changed.
# So one room of the proposed arm is the default, it is held to the review
# §7.7 targets the room can be held to, and the report prints the room log.
#: xAI's Voice Agent rate per session minute. Nov 3 2026: ONE owner,
#: ``engine.tracking`` (an estimate until the invoice is read;
#: XAI_VOICE_COST_PER_MIN overrides it there). A room runs two sessions:
#: Mira and the fixture guest — and each room now writes a credit file
#: (``costs.write_rehearsal_credit_file``) the cost rollup reads.
from engine.tracking import voice_agent_rate_per_min  # noqa: E402

VOICE_COST_PER_MIN = voice_agent_rate_per_min()
SESSIONS_PER_ROOM = 2
#: The shortest room that reaches the closing round. The room reads a
#: planned length under 15 minutes as its 45-minute default (plannedMin), so
#: the first "12-minute" test room on Oct 23 2026 never opened the round. At
#: 15 the round is required at minute 10 and takes about three.
ROOM_MIN_MINUTES = 15
#: A room shorter than this share of its planned length did not run.
ROOM_RAN_SHARE = 0.75
#: Her words carry a handed question this long after the room handed it, or
#: after the next one was handed, and the round is running behind.
ROUND_LAG_SEC = 45.0
#: §7.7: under one overlap event per ten minutes.
OVERLAP_PER_10_MIN_MAX = 1.0
#: Dec 27 2026: a reply later than this is a silence the guest has to break.
#: The slowest of 165 replies in six practice rooms came after 5.7 s; the six real
#: hand-overs that lost the guest's turn left 18 to 25 on the recordings, and no
#: check saw it.
LONGEST_WAIT_MAX_MS = 10_000
#: Dec 27 2026: a practice guest who asks to finish (early_wrap) has her goodbye
#: this soon after it. Until then such a room could only read as one that never
#: reached its closing round, which is exactly what it should be. The room itself
#: stays open until the practice guest hangs up at the end of its own slot.
EARLY_WRAP_GOODBYE_WITHIN_MIN = 2.0
PREFLIGHT_URL = "https://api.x.ai/v1/chat/completions"
PREFLIGHT_MODEL = os.environ.get("REHEARSAL_PREFLIGHT_MODEL") or "grok-4.3"
_REFUSED_RE = re.compile(r"xAI refused the session", re.I)
_CREDIT_RE = re.compile(r"credit|spending limit", re.I)


class RoomsRefused(RuntimeError):
    """xAI refused every session in a room: the rooms after it would be
    refused too, so none is placed."""


# ---------------------------------------------------------------------------
# Fixtures: a past guest, from their published episode
# ---------------------------------------------------------------------------

def load_fixtures(path: Path = FIXTURES_FILE) -> Dict[str, Dict[str, Any]]:
    import yaml
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = {}
    for fid, row in (data.get("fixtures") or {}).items():
        row = dict(row or {})
        row["id"] = fid
        out[fid] = row
    return out


def table_read_fixtures() -> Dict[str, Dict[str, Any]]:
    """Everybody a table read can sit down with: the voice fixtures and the
    text-only practice guests."""
    return {**load_fixtures(), **load_fixtures(TABLE_READ_FIXTURES_FILE)}


def _section(md: str, heading: str) -> str:
    """The body of ``### <heading>`` (exact or prefix match) up to the next
    heading or rule."""
    lines = md.splitlines()
    out: List[str] = []
    inside = False
    for line in lines:
        if line.startswith("### "):
            if inside:
                break
            inside = line[4:].strip().lower().startswith(heading.lower())
            continue
        if inside:
            if line.strip() == "---":
                break
            out.append(line)
    return "\n".join(out).strip()


def parse_digest(path: Path) -> Dict[str, Any]:
    """What the persona is made of: the guest's name, the About section, the
    "What we talked about" bullets and the guest's OWN transcript lines (never
    Mira's, never the co-host's)."""
    md = path.read_text(encoding="utf-8")
    about_heading = next((ln[4:].strip() for ln in md.splitlines()
                          if ln.startswith("### About ")), "")
    name = about_heading[len("About "):].strip() if about_heading else ""
    about = _section(md, "About ")
    talked = _section(md, "What we talked about")
    guest_lines: List[str] = []
    labels: Dict[str, int] = {}
    for line in md.splitlines():
        m = LINE_RE.match(line.strip())
        if not m:
            continue
        label = m.group(4).strip()
        labels[label] = labels.get(label, 0) + 1
    # The guest is whoever speaks most who is not Mira or the co-host.
    guest_label = ""
    for label, count in sorted(labels.items(), key=lambda kv: -kv[1]):
        if label.lower() in ("mira", "patrick", "patrick novak", "host"):
            continue
        guest_label = label
        break
    for line in md.splitlines():
        m = LINE_RE.match(line.strip())
        if m and m.group(4).strip() == guest_label:
            text = m.group(5).strip()
            if len(text.split()) >= 6:
                guest_lines.append(text)
    return {"name": name, "about": about, "talked_about": talked,
            "guest_label": guest_label, "guest_lines": guest_lines}


def fixture_persona(fixture: Dict[str, Any], root: Path = ROOT) -> str:
    """Render ``fixture_guest.txt`` for one fixture from its digest. Plain
    replacement, not ``load_prompt``: a transcript may carry braces."""
    digest = parse_digest(root / fixture["digest"])
    sample = "\n".join("- " + ln for ln in digest["guest_lines"][:REGISTER_LINES])
    text = PERSONA_TEMPLATE.read_text(encoding="utf-8")
    subs = {
        "guest_name": fixture.get("name") or digest["name"],
        "about": digest["about"] or "(no biography on file)",
        "talked_about": digest["talked_about"] or "(no notes on file)",
        "register_sample": sample or "(no transcript lines on file)",
    }
    for key, value in subs.items():
        text = text.replace("{" + key + "}", value)
    if fixture.get("register"):
        text += "\nIn one line, how you come across: " + str(fixture["register"]) + ".\n"
    if len(text) > PERSONA_MAX_CHARS:
        cut = text[:PERSONA_MAX_CHARS]
        text = cut[: cut.rfind("\n")] + "\n"
    return text


def guest_answers(path: Path) -> List[str]:
    """The guest's answers in their published episode, whole and in order:
    their lines between two of the host's are one answer."""
    label = parse_digest(path)["guest_label"]
    answers: List[str] = []
    running = False
    for line in path.read_text(encoding="utf-8").splitlines():
        m = LINE_RE.match(line.strip())
        if not m:
            continue
        if m.group(4).strip() != label:
            running = False
            continue
        if running:
            answers[-1] += " " + m.group(5).strip()
        else:
            answers.append(m.group(5).strip())
        running = True
    return [a for a in answers if len(a.split()) >= 6]


def answer_lengths(fixture: Dict[str, Any], root: Path = ROOT) -> List[int]:
    """How many words each of their real answers ran to, in order."""
    return [len(a.split()) for a in guest_answers(root / fixture["digest"])]


def fixture_memory(fixture: Dict[str, Any], root: Path = ROOT) -> str:
    """What a TEXT stand-in is given beside the persona: everything the guest
    said in their episode, as their memory, and how long they really talk.

    Dec 26 2026: with the persona alone the stand-ins knew forty lines of
    their own life and answered in 2 to 28 words where the same people had
    answered in 36 to 189, so a room judged Mira on a guest nobody would
    meet. Never given to the voice fixture: a voice model on a long prompt
    is a different guest, and those rooms judge timing."""
    answers = guest_answers(root / fixture["digest"])
    if not answers:
        return ""
    lengths = sorted(len(a.split()) for a in answers)
    kept: List[str] = []
    size = 0
    for a in answers:
        size += len(a) + 2
        if size > MEMORY_MAX_CHARS:
            break
        kept.append(a)
    subs = {"answers": "\n\n".join(kept),
            "usual": str(int(round(statistics.median(lengths), -1) or 10)),
            "long": str(int(round(lengths[(3 * len(lengths)) // 4], -1) or 20))}
    text = MEMORY_TEMPLATE.read_text(encoding="utf-8")
    for key, value in subs.items():
        text = text.replace("{" + key + "}", value)
    return text


# ---------------------------------------------------------------------------
# The configuration under test
# ---------------------------------------------------------------------------

def rebind_guest(prompt: str, old_name: str, new_name: str) -> str:
    """The last real prompt with its guest's name replaced by the fixture's.

    Nov 4 2026: the ``current`` arm ran the last real Nerra Voices prompt
    verbatim, so Mira greeted fixture roddy as "Hello, Elliot" and the two
    arms were not talking to the same guest. The full name goes first, then
    the first name on word boundaries, so "Elliott" or "Elliotson" is never
    touched. A blank name on either side returns the prompt unchanged."""
    old_name, new_name = (old_name or "").strip(), (new_name or "").strip()
    if not old_name or not new_name or old_name == new_name:
        return prompt
    out = prompt.replace(old_name, new_name)
    old_first, new_first = old_name.split()[0], new_name.split()[0]
    if old_first != new_first:
        out = re.sub(r"(?<![\w'])" + re.escape(old_first) + r"(?![\w'])", new_first, out)
    return out


def _run_guest_name(run: Dict[str, Any]) -> str:
    """The name of the guest a real run was compiled for, or ""."""
    from common import sb_select
    interview_id = run.get("interview_id")
    if not interview_id:
        return ""
    interviews = sb_select("interviews", f"id=eq.{interview_id}&select=application_id&limit=1")
    app_id = (interviews[0] if interviews else {}).get("application_id")
    if not app_id:
        return ""
    apps = sb_select("guest_applications", f"id=eq.{app_id}&select=name&limit=1")
    return str((apps[0] if apps else {}).get("name") or "")


#: What a guest would be handed today, whatever this checkout proposes.
BASELINE_REF = "origin/main"
PROMPTS_PATH = "pipelines/voices/prompts/"


def writer_on(choice: str = "default") -> bool:
    """Whether the line writer is on in a proposed arm run with this choice."""
    from fire_interviews import line_writer_live
    return choice in ("say", "say_alone", "hand") or (choice == "default" and line_writer_live())


def baseline_writer_on(ref: str = BASELINE_REF, scenario: str = "") -> bool:
    """Whether a guest's room has the line writer today: main's switch, never
    this checkout's (Dec 27 2026: a branch that turns it on would otherwise
    hand its own baseline the shorter brief and nobody writing the lines),
    and on the ``deployed`` scenario only once that one has it."""
    from fire_interviews import line_writer_live, scenario_has_writer
    on = line_writer_live(default=bool(re.search(
        r"(?m)^LINE_WRITER_LIVE = True\b", _file_at(ref, "pipelines/voices/fire_interviews.py"))))
    return on and (scenario != "deployed" or scenario_has_writer())


def _file_at(ref: str, path: str) -> str:
    """A repository file at ``ref``, or "" when it cannot be read. The voice
    workflow checks out one commit, so main is fetched when it is missing."""
    import subprocess
    def show(commit: str) -> str:
        got = subprocess.run(["git", "show", f"{commit}:{path}"], cwd=ROOT,
                             capture_output=True, text=True)
        return got.stdout if got.returncode == 0 else ""
    text = show(ref)
    if not text and ref == BASELINE_REF:
        got = subprocess.run(["git", "fetch", "--quiet", "--depth=1", "origin", "main"],
                             cwd=ROOT, capture_output=True, text=True)
        text = show("FETCH_HEAD") if got.returncode == 0 else ""
    return text


def baseline_prompt(fixture: Dict[str, Any], ref: str = BASELINE_REF, scenario: str = "") -> str:
    """The brief on main compiled for this fixture's OWN guest, so that the
    two arms differ in the brief and in nothing else. "" when main's file or
    the guest's application cannot be read.

    Dec 26 2026: the current arm carried the last real interview's prompt with
    the guest's name swapped. Its Mira had prepared for somebody else's story,
    which no arm wins fairly, and an unpublished guest's background was read
    out in a public log."""
    from fire_interviews import BRIEF_FILE, BRIEF_FILE_WITH_WRITER, compile_mira_prompt
    writer = baseline_writer_on(ref, scenario)
    template = _file_at(ref, PROMPTS_PATH + (BRIEF_FILE_WITH_WRITER if writer else BRIEF_FILE))
    if not template:
        return ""
    try:
        original = _original_guest(fixture)
    except Exception as exc:  # noqa: BLE001 — the last real prompt still serves
        logger.warning("no application for fixture %s: %s", fixture.get("id"), exc)
        return ""
    return compile_mira_prompt(original["interview"], original["app"], original["brief"],
                               template=template, writer=writer)


def baseline_line_writer(fixture: Dict[str, Any], ref: str = BASELINE_REF,
                         scenario: str = "") -> Optional[Dict[str, Any]]:
    """The line writer the current arm carries, on main's words for it; None
    while guests have none. It goes with ``baseline_prompt``."""
    from fire_interviews import line_writer_seed
    if not baseline_writer_on(ref, scenario):
        return None
    original = _original_guest(fixture)
    return line_writer_seed(original["interview"], original["app"], original["brief"],
                            words=lambda name: _file_at(ref, PROMPTS_PATH + name))


def current_prompt(fixture: Optional[Dict[str, Any]] = None, scenario: str = "") -> str:
    """What the current arm runs on: main's brief for the fixture's own guest
    (``baseline_prompt``), else the prompt the last real interview ran on,
    with the guest rebound to the fixture's name (``rebind_guest``)."""
    if fixture:
        prompt = baseline_prompt(fixture, scenario=scenario)
        if prompt:
            return prompt
    from common import sb_select
    rows = sb_select("interview_runs",
                     "session_kind=eq.interview&status=eq.completed"
                     "&mira_system_prompt=neq.&order=fired_at.desc.nullslast&limit=1")
    if not rows:
        rows = sb_select("interview_runs",
                         "session_kind=eq.interview&order=created_at.desc&limit=1")
    if not rows or not rows[0].get("mira_system_prompt"):
        raise RuntimeError("no completed interview run to take the current prompt from")
    prompt = rows[0]["mira_system_prompt"]
    if fixture:
        old = _run_guest_name(rows[0])
        if not old:
            logger.warning("current arm: the last run's guest is unknown; the prompt "
                           "still names them, not fixture %s", fixture.get("id"))
        prompt = rebind_guest(prompt, old, fixture.get("name") or "")
    return prompt


def _original_guest(fixture: Dict[str, Any]) -> Dict[str, Any]:
    """The real application, interview and brief of the guest this fixture
    plays, so the proposed prompt is compiled on real inputs.

    Dec 26 2026: two of the practice guests applied twice and only the second
    application was booked. The first one was taken, so for as long as they
    have been rehearsed with, they met a Mira with nothing prepared. The
    application whose interview has prepared questions is taken now, else one
    with an interview, else the first."""
    from common import sb_select
    name = fixture["name"]
    apps = sb_select("guest_applications",
                     f"name=ilike.{requests_quote(name)}&order=created_at.asc&limit=5")
    apps = [a for a in apps if not str(a.get("email") or "").endswith(REHEARSAL_EMAIL_DOMAIN)]
    if not apps:
        raise RuntimeError(f"no guest_applications row for fixture {fixture['id']} ({name})")
    best: Dict[str, Any] = {}
    rank = -1
    for app in apps:
        booked = sb_select("interviews",
                           f"application_id=eq.{app['id']}&session_kind=eq.interview"
                           "&order=scheduled_at.asc&limit=3")
        for interview in booked or [{"application_id": app["id"], "duration_min": 45}]:
            briefs = (sb_select("interview_briefs", f"interview_id=eq.{interview['id']}")
                      if interview.get("id") else [])
            brief = briefs[0] if briefs else {}
            prepared = len(brief.get("likely_questions") or []) > 1
            found = 2 if prepared else (1 if interview.get("id") else 0)
            if found > rank:
                rank, best = found, {"app": app, "interview": interview, "brief": brief}
    if fixture.get("questions") == "today" and best["brief"].get("bio_research"):
        best["brief"] = dict(best["brief"], likely_questions=todays_questions(fixture["id"], best))
    # Patrick sat in on their real interviews and nobody sits in on a practice
    # one: told that he was in the room, she asked an empty chair to say hello.
    best["interview"] = dict(best["interview"], host_mode=False)
    return best


#: The proposed arm's prepared questions: "stored" is the set the guest's own
#: interview had, "today" the set this checkout would write for them now.
QUESTION_CHOICES = ("stored", "today")
_TODAYS_QUESTIONS: Dict[str, list] = {}


def todays_questions(fixture_id: str, original: Dict[str, Any]) -> list:
    """The questions this checkout would prepare for a past guest, from the
    research of their own brief (one call a guest, kept for the run). What was
    published about their episode since is no part of preparing it."""
    if fixture_id not in _TODAYS_QUESTIONS:
        import generate_briefs as gb
        kept, gb.prior_record = gb.prior_record, lambda app: ""
        try:
            _TODAYS_QUESTIONS[fixture_id] = gb.write_questions(
                original["interview"], original["app"], original["brief"]["bio_research"])
        finally:
            gb.prior_record = kept
    return _TODAYS_QUESTIONS[fixture_id]


def requests_quote(value: str) -> str:
    from urllib.parse import quote
    return quote(value, safe="")


def proposed_prompt(fixture: Dict[str, Any], line_writer: str = "default") -> str:
    """What ``fire_interviews.compile_mira_prompt`` writes TODAY for this
    guest: the repo's prompt, the current lessons, the current blocks. With
    the line writer on in the arm, the brief that goes with it."""
    from fire_interviews import compile_mira_prompt
    original = _original_guest(fixture)
    return compile_mira_prompt(original["interview"], original["app"], original["brief"],
                               writer=writer_on(line_writer))


def proposed_plan(fixture: Dict[str, Any]) -> Optional[list]:
    """The proposed arm's interview plan (Nov 5 2026), from the guest's real
    brief: what a live run row carries today. A brief that cannot be read is
    no plan, said loudly: the room then runs as it did before."""
    from fire_interviews import interview_plan
    try:
        plan = interview_plan(_original_guest(fixture)["brief"])
    except Exception as exc:  # noqa: BLE001 — the room still runs, without a plan
        print(f"::warning::no interview plan for fixture {fixture.get('id')}: {exc}")
        return None
    if len(plan) < 2:
        print(f"::warning::fixture {fixture.get('id')}'s brief has {len(plan)} prepared "
              "question(s); the room runs without a plan")
    return plan


#: How the proposed arm's next lines are written: "default" is what a guest
#: would get today (fire_interviews.line_writer_live).
WRITER_CHOICES = ("default", "off", "say", "say_alone", "hand")


def proposed_line_writer(fixture: Dict[str, Any], choice: str = "default") -> Optional[Dict[str, Any]]:
    """The proposed arm's ``grok_session_log.line_writer`` for the guest this
    fixture plays, or None when the room is to speak in her own words."""
    from fire_interviews import line_writer_seed
    if not writer_on(choice):
        return None
    original = _original_guest(fixture)
    how, _, alone = choice.partition("_")          # "say_alone": without the producer's note
    return line_writer_seed(original["interview"], original["app"], original["brief"],
                            delivery="" if how == "default" else how, producer=False if alone else None)


def ensure_rehearsal_interview(fixture: Dict[str, Any], minutes: int) -> Dict[str, Any]:
    """A guest_applications + interviews pair for the fixture, status
    ``rehearsal`` on both so no cron, screen, brief or reminder ever touches
    them. Reused across runs."""
    from common import sb_insert, sb_select, sb_update
    email = f"rehearsal+{fixture['id']}@{REHEARSAL_EMAIL_DOMAIN}"
    apps = sb_select("guest_applications", f"email=eq.{requests_quote(email)}&limit=1")
    if apps:
        app = apps[0]
    else:
        app = sb_insert("guest_applications", {
            "name": f"Rehearsal: {fixture['name']}", "email": email,
            "status": "rehearsal", "organization": "Nerra Network rehearsal",
            "title": "fixture guest", "bio": f"A fixture playing {fixture['name']}.",
            "notes": "Rehearsal fixture — never a real guest, never published.",
        })
    rows = sb_select("interviews",
                     f"application_id=eq.{app['id']}&session_kind=eq.rehearsal&limit=1")
    if rows:
        interview = rows[0]
        if interview.get("duration_min") != minutes:
            sb_update("interviews", f"id=eq.{interview['id']}", {"duration_min": minutes})
            interview["duration_min"] = minutes
    else:
        interview = sb_insert("interviews", {
            "application_id": app["id"], "status": "rehearsal",
            "session_kind": "rehearsal", "duration_min": minutes,
            "scheduled_at": _iso(_now()),
        })
    return {"app": app, "interview": interview}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _iso(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def build_run_row(*, interview: Dict[str, Any], arm: str, fixture: Dict[str, Any],
                  prompt: str, minutes: int, turn_silence_ms: Optional[int],
                  reasoning_effort: str, tools: Optional[list],
                  scenario: str = "deployed", with_hold: bool = False,
                  early_wrap: bool = False, plan: Optional[list] = None,
                  case: str = "none", writer: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The interview_runs row for one rehearsal room. The scenario reads the
    same columns a live run carries; the only marker is session_kind. A
    ``plan`` (fire_interviews.interview_plan) and a ``writer``
    (fire_interviews.line_writer_seed) ride grok_session_log as they do on a
    live run."""
    from fire_interviews import MIRA_TOOLS, keyterms_for, room_clips, turn_detection
    from common import cohost_name
    from shows import show_for
    show = show_for(interview)
    detection = turn_detection()
    if turn_silence_ms:
        detection = {"silence_duration_ms": max(600, min(2500, int(turn_silence_ms)))}
    row = {
        "interview_id": interview["id"],
        "mira_system_prompt": prompt,
        "session_kind": "rehearsal",
        "planned_minutes": minutes,
        "voice_preset": "ara",
        "turn_detection": detection,
        "keyterms": keyterms_for({"name": fixture["name"]}, show, cohost_name()),
        "tools": MIRA_TOOLS if tools is None else tools,
        "guest_phone": "",
        "caller_id": "rehearsal",
        "scheduled_for": _iso(_now()),
        "host_mode": False,
        "status": "awaiting_guest",
        # Oct 28 2026: a test room plays the show's own consent notice and
        # drop apology, the ones a guest hears (the second test room still
        # played the shared "This call is being recorded" clip, so the new
        # notice explaining her pause was never heard in a rehearsal).
        **room_clips(show),
        # Oct 28 2026: a person in a test room has their camera recorded in
        # the browser, the material the turn-cue analysis is built from.
        "grok_session_log": {"local_video": True, "rehearsal": {
            "arm": arm, "fixture": fixture["id"], "minutes": minutes,
            "reasoning_effort": reasoning_effort,
            "turn_silence_ms": detection["silence_duration_ms"],
            "prompt_chars": len(prompt), "started": _iso(_now()),
            "scenario": scenario, "with_hold": bool(with_hold),
            "early_wrap": bool(early_wrap), "case": case or "none",
            "line_writer": (writer or {}).get("deliver") or "off",
        }},
    }
    if plan and len(plan) > 1:
        row["grok_session_log"]["interview_plan"] = plan
    if writer:
        row["grok_session_log"]["line_writer"] = writer
    if case == "session_change":
        row["grok_session_log"]["rotate_after_sec"] = SESSION_CHANGE_SEC
    if reasoning_effort:
        row["reasoning_effort"] = reasoning_effort
    return row


def create_run(row: Dict[str, Any]) -> Dict[str, Any]:
    """Insert the run; a column the table does not carry yet (reasoning_effort,
    keyterms) is dropped and the run still happens, the way the fire step
    does it."""
    from fire_interviews import insert_interview_run
    try:
        return insert_interview_run(row)
    except Exception as exc:  # noqa: BLE001
        text = str(getattr(getattr(exc, "response", None), "text", "") or exc)
        if "reasoning_effort" in row and "reasoning_effort" in text:
            logger.warning("interview_runs has no reasoning_effort column; "
                           "the room runs at its default effort")
            return insert_interview_run({k: v for k, v in row.items()
                                         if k != "reasoning_effort"})
        raise


def start_fixture(run_id: str, fixture: Dict[str, Any], persona: str, minutes: int,
                  cough_clip: str = "", scenario: str = "deployed",
                  with_hold: bool = False, early_wrap: bool = False) -> Dict[str, Any]:
    from voximplant.api_clients.voximplant_client import start_fixture_guest
    return start_fixture_guest(
        run_id, persona=persona, voice=fixture.get("voice") or "sal", minutes=minutes,
        speaks_first=bool(fixture.get("speaks_first")), fixture_id=fixture["id"],
        guest_name=fixture["name"], cough_clip=cough_clip or None,
        beats=fixture_beats(with_hold, early_wrap), room_prefix=SCENARIOS[scenario])


def fixture_beats(with_hold: bool = False, early_wrap: bool = False) -> Optional[list]:
    """The fixture's scheduled behaviours: the hold set, the early wrap-up,
    both (in time order), or None for the fixture's own defaults."""
    beats = (HOLD_BEATS if with_hold else []) + (EARLY_WRAP_BEATS if early_wrap else [])
    return sorted(beats, key=lambda b: b["at_min"]) or None


def wait_for_room(run_id: str, minutes: int) -> Dict[str, Any]:
    """Poll the run row until the room has ended (status completed/failed, or
    the trace's last line says it is ending)."""
    from common import sb_select
    deadline = time.time() + (minutes + ROOM_WAIT_SLACK_MIN) * 60
    last: Dict[str, Any] = {}
    while time.time() < deadline:
        rows = sb_select("interview_runs", f"id=eq.{run_id}")
        last = rows[0] if rows else {}
        if last.get("status") in ("completed", "failed"):
            return last
        trace = last.get("scenario_trace") or []
        tail = trace[-1] if trace and isinstance(trace[-1], dict) else {}
        if tail.get("e") == "room" and str(tail.get("d") or "").startswith("ending"):
            return last
        time.sleep(POLL_SECONDS)
    logger.warning("room %s did not end within %d min; measuring what there is",
                   run_id, minutes + ROOM_WAIT_SLACK_MIN)
    return last


# ---------------------------------------------------------------------------
# Measuring a room: the same transcription post-production uses
# ---------------------------------------------------------------------------

def _words_from(segments: List[Dict[str, Any]], shift: float) -> List[Dict[str, Any]]:
    out = []
    for seg in segments:
        for w in seg.get("words") or []:
            try:
                out.append({"start": float(w["start"]) + shift,
                            "end": float(w["end"]) + shift,
                            "word": str(w.get("word", "")).strip()})
            except (KeyError, TypeError, ValueError):
                continue
    return out


#: Envelope frames per second for the channel check, and how far either way
#: the two recordings' clocks may disagree.
ENVELOPE_HZ = 10
ECHO_MAX_LAG_SEC = 10.0


def _envelope(path: Path) -> "Any":
    """RMS per 1/ENVELOPE_HZ s of a mono 8 kHz decode of ``path``."""
    import subprocess
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1",
                          "-ar", "8000", "-f", "s16le", "-"],
                         check=True, capture_output=True).stdout
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float64)
    win = 8000 // ENVELOPE_HZ
    frames = len(samples) // win
    if frames == 0:
        return np.zeros(0)
    return np.sqrt((samples[:frames * win].reshape(frames, win) ** 2).mean(axis=1))


def echo_score(track: "Any", mira: "Any", max_lag_sec: float = ECHO_MAX_LAG_SEC) -> float:
    """The best envelope correlation of ``track`` with Mira's own recording
    over lags up to ``max_lag_sec`` either way. A channel that carries her
    voice scores high whatever the clock offset; a channel that carries
    someone who speaks only while she is quiet scores near zero or below."""
    import numpy as np
    best = -1.0
    max_lag = int(max_lag_sec * ENVELOPE_HZ)
    for lag in range(-max_lag, max_lag + 1):
        a = mira[max(0, -lag):]
        b = track[max(0, lag):]
        n = min(len(a), len(b))
        if n < ENVELOPE_HZ * 10:
            continue
        a, b = a[:n], b[:n]
        if a.std() == 0 or b.std() == 0:
            continue
        best = max(best, float(np.corrcoef(a, b)[0, 1]))
    return best


def pick_guest_channel(left: Path, right: Path, mira: Optional[Path]) -> tuple:
    """Which side of the guest leg's stereo recording is the guest's mic.

    ``Call.record({stereo:true})`` puts the leg's mic on one channel and what
    the leg hears (Mira) on the other, and post-production reads the left as
    the guest. On the fixture guest's leg the sides are the other way round:
    the Oct 22 rehearsal transcribed Mira's own words, a few seconds late, as
    the guest's answers in both arms (left channel against her recording:
    0.72 envelope correlation; right: 0.11, active only while she was quiet),
    so every number the report compared was Mira against herself. The side
    that sounds least like her recording is the guest.

    Returns ``(guest_wav, heard_wav, side)`` with side "left" or "right";
    without Mira's recording the left stays the guest."""
    if mira is None:
        return left, right, "left"
    m = _envelope(mira)
    left_score = echo_score(_envelope(left), m)
    right_score = echo_score(_envelope(right), m)
    logger.info("guest-leg channels against Mira's recording: left %.2f, right %.2f",
                left_score, right_score)
    if right_score < left_score:
        return right, left, "right"
    return left, right, "left"


def transcribe_run(run: Dict[str, Any], workdir: Path) -> Dict[str, Any]:
    """Per-speaker Whisper words on the room clock for the fixture (guest)
    and Mira. Imports post_interview's fetchers and clock helper by name;
    the module imports cleanly without a run id (its main() is guarded)."""
    from post_interview import (fetch_recording, fetch_leg_recording, room_offsets,
                                split_on_pauses, tidy_lines, _is_hallucination, _track_durations)
    from audio.mix_tracks import split_channels, duration_seconds
    from engine.transcripts import generate_transcript, load_whisper_audio
    import heard_words

    raw = fetch_recording(run, workdir)                      # longest guest leg
    left_wav, right_wav = split_channels(raw, workdir / "channels")
    mira_raw = fetch_leg_recording(run.get("recording_mira_url") or "", workdir, "mira")
    guest_wav, heard_wav, guest_side = pick_guest_channel(left_wav, right_wav, mira_raw)
    # Mira is measured from what the guest heard, never from her own record.
    # Voximplant stops writing her record while she makes no sound for a few
    # minutes: the fifth rehearsal's three-minute hold vanished from it
    # (12:00 against a 14:45 room), every later turn of hers landed minutes
    # before the answer it replied to, and the report counted seven
    # self-answered turns that were not there. The heard side is the guest
    # leg's own clock, so it shares the guest's offset.
    tracks = {"guest": guest_wav, "mira": heard_wav}
    offsets = room_offsets(run, _track_durations({"guest": guest_wav, "mira": mira_raw}))
    offsets["mira"] = offsets.get("guest", 0.0)
    words_by_role: Dict[str, List[Dict[str, Any]]] = {}
    lines: List[tuple] = []
    for role, label in (("guest", "Guest"), ("mira", "Mira")):
        src = tracks.get(role)
        if src is None:
            continue
        result = generate_transcript(src, workdir / "transcripts", f"{role}_track",
                                     model_size="small", language="en")
        if result is None:
            raise RuntimeError(f"transcription failed for the {role} track")
        shift = float(offsets.get(role, 0.0))
        # As a real interview's track is read (post_interview.diarized_tracks):
        # nothing the transcriber made up out of a silence, and every passage
        # where the track has it.
        said = [seg for seg in json.loads(result.json_path.read_text(encoding="utf-8")).get("segments", [])
                if (seg.get("text") or "").strip() and not _is_hallucination(seg, seg["text"].strip())]
        heard_words.place(said, load_whisper_audio(src))
        words_by_role[role] = _words_from(said, shift)
        # The lines are cut as a real interview's are. Until Dec 27 2026 they
        # were Whisper's own segments, and one of those often runs across the
        # other speaker's turn: the end of one question and the start of the
        # next came out as one line, the shorter her turns the oftener, and the
        # reader marked 6 of 13 questions as two at once.
        for seg in said:
            lines.extend((at + shift, label, part) for at, part in split_on_pauses(seg))
    lines = tidy_lines(sorted(lines, key=lambda s: s[0]))
    transcript = "\n".join(f"[{int(s // 60):02d}:{int(s % 60):02d}] {label}: {text}"
                           for s, label, text in lines)
    durations = {r: duration_seconds(p) for r, p in tracks.items() if p is not None}
    return {"words_by_role": words_by_role, "transcript": transcript,
            "durations": durations, "guest_channel": guest_side,
            "mira_track": heard_wav, "mira_shift": float(offsets.get("mira", 0.0)),
            "guest_track": guest_wav, "guest_shift": float(offsets.get("guest", 0.0))}


def her_voice(run: Dict[str, Any], heard: Dict[str, Any]) -> Dict[str, Any]:
    """The lines the platform spoke beside her own, by their sound
    (``her_voice.py``). Never raises: a number beside the verdict."""
    try:
        from her_voice import measure
        said = heard["words_by_role"]
        return measure(run, said.get("mira") or [], heard["mira_track"], heard.get("mira_shift", 0.0),
                       guest=(said.get("guest") or [], heard.get("guest_track"), heard.get("guest_shift", 0.0)))
    except Exception:  # noqa: BLE001
        logger.exception("her voice was not measured (non-fatal)")
        return {}


def measure_room(run: Dict[str, Any], words_by_role: Dict[str, List[Dict[str, Any]]],
                 transcript: str = "") -> Dict[str, Any]:
    """``audio_metrics.measure_audio`` on the room's words and trace."""
    from audio_metrics import measure_audio
    from fire_interviews import CLOSING_ROUND
    return gate_self_answers(measure_audio(
        words_by_role, trace=run.get("scenario_trace") or [],
        round_questions=[q for q, _ in CLOSING_ROUND], transcript=transcript))


#: Dec 18 2026: a turn of hers is split wherever her words stop for more than
#: ``audio_metrics.TURN_GAP_SEC`` (1.0 s), so a breath of 1.1 s inside one
#: reply read as "her turn again with no guest speech between" and failed the
#: gate. Of the 11 spans the rehearsals of Nov 9 to Dec 18 flagged, nine were
#: 1.0 to 1.7 s (one reply with a pause in it; the room traced one request)
#: and two were 3.7 s and 8.5 s (a question she answered). The gate counts a
#: self-answer from this much silence up; a shorter span is printed as a
#: pause and never hidden. The episode metric and the learning loop are
#: untouched (audio_metrics still counts every span).
SELF_ANSWER_MIN_SILENCE_SEC = 2.0


def gate_self_answers(metrics: Dict[str, Any]) -> Dict[str, Any]:
    """The rehearsal's reading of ``self_answered_spans``: the gating count is
    the spans with at least ``SELF_ANSWER_MIN_SILENCE_SEC`` of silence before
    her second turn; the shorter ones are kept as ``turn_pause_spans``.
    Metrics with no spans (an unmeasured room) are returned unchanged."""
    spans = metrics.get("self_answered_spans")
    if spans is None or metrics.get("self_answered_turns") is None:
        return metrics
    answered = [s for s in spans if s[1] - s[0] >= SELF_ANSWER_MIN_SILENCE_SEC]
    pauses = [s for s in spans if s[1] - s[0] < SELF_ANSWER_MIN_SILENCE_SEC]
    out = dict(metrics)
    out["self_answered_spans"] = answered
    out["self_answered_turns"] = len(answered)
    out["turn_pause_spans"] = pauses
    out["turn_pauses"] = len(pauses)
    return out


def listen_url(run: Dict[str, Any]) -> str:
    log = run.get("grok_session_log") or {}
    return (log.get("voximplant_mix_record_url") or run.get("recording_mixed_url")
            or run.get("recording_mira_url") or run.get("recording_guest_url") or "")


def result_record(*, arm: str, fixture: Dict[str, Any], run: Dict[str, Any],
                  metrics: Dict[str, Any], transcript: str = "",
                  guest_channel: str = "", refused: bool = False,
                  config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """``config``: the room's settings as they were sent in. The run row has
    them too, until the end of the room leaves only `true` there."""
    cfg = config or (run.get("grok_session_log") or {}).get("rehearsal")
    cfg = cfg if isinstance(cfg, dict) else {}
    return {
        "arm": arm, "fixture": fixture["id"], "run_id": run.get("id"),
        "measured_at": _iso(_now()), "config": cfg,
        "planned_minutes": run.get("planned_minutes") or cfg.get("minutes"),
        "listen_url": listen_url(run), "metrics": metrics,
        "guest_channel": guest_channel, "transcript": transcript,
        "refused": bool(refused),
        "room_log": room_log(run.get("scenario_trace") or [], transcript),
    }


def measure_and_write(*, arm: str, fixture: Dict[str, Any], run: Dict[str, Any],
                      out_dir: Path, index: int, config: Optional[Dict[str, Any]] = None) -> Path:
    """Transcribe a finished room, measure it and write its record."""
    with tempfile.TemporaryDirectory(prefix="rehearsal_") as tmp:
        heard = transcribe_run(run, Path(tmp))
        voice = her_voice(run, heard)
    metrics = measure_room(run, heard["words_by_role"], heard["transcript"])
    if voice:
        metrics["her_voice"] = voice
    record = result_record(arm=arm, fixture=fixture, run=run, metrics=metrics,
                           transcript=heard["transcript"],
                           guest_channel=heard.get("guest_channel", ""), config=config)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{arm}_{fixture['id']}_{index}_{str(run['id'])[:8]}.json"
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    logger.info("wrote %s", path)
    write_credit_file(run, record)
    keep_room(run, record)
    return path


ROOM_JOB = "rehearsal_room"


def keep_room(run: Dict[str, Any], record: Dict[str, Any]) -> None:
    """What was said in the room, kept in the Voices database beside the table
    reads (``producer_runs``, job ``rehearsal_room``), so a voice room can be
    read and marked like any other (``room_reader.py table --label <Actions
    run id>``). Dec 27 2026: a rehearsal showed that her voice changed the
    lines it was handed, and nothing kept what it had said instead. Never
    raises."""
    try:
        from common import sb_insert
        writer = (run.get("grok_session_log") or {}).get("line_writer") or {}
        now = _iso(_now())
        sb_insert("producer_runs", {"job": ROOM_JOB, "finished_at": now, "cost_usd": 0, "notes": json.dumps(
            {"label": os.environ.get("GITHUB_RUN_ID") or now, "arm": record.get("arm"),
             "fixture": record.get("fixture"), "room": 1, "run": record.get("run_id"),
             "line_writer": writer.get("deliver") if writer.get("on") else "", "metrics": record.get("metrics"),
             "transcript": record.get("transcript") or ""}, ensure_ascii=False)})
    except Exception:  # noqa: BLE001
        logger.exception("the room's words were not kept (non-fatal)")


def write_credit_file(run: Dict[str, Any], record: Dict[str, Any]) -> Optional[Path]:
    """Nov 3 2026: the room's two Voice Agent sessions as a credit file
    under the show's digests dir (``credit_usage_<date>_rehearsal_<id8>.json``),
    which the rollup sums under its own ``rehearsal`` line. Never raises."""
    try:
        import costs
        from shows import show_for
        return costs.write_rehearsal_credit_file(show_for(run), record,
                                                 sessions_per_room=SESSIONS_PER_ROOM)
    except Exception:  # noqa: BLE001
        logger.exception("rehearsal credit file not written (non-fatal)")
        return None


def run_one(*, arm: str, fixture: Dict[str, Any], minutes: int, prompt: str,
            turn_silence_ms: Optional[int], reasoning_effort: str,
            tools: Optional[list], cough_clip: str, out_dir: Path,
            index: int, scenario: str = "deployed", with_hold: bool = False,
            early_wrap: bool = False, plan: Optional[list] = None,
            case: str = "none", writer: Optional[Dict[str, Any]] = None) -> Path:
    """One room: create the run, send in the fixture, wait, measure, write."""
    pair = ensure_rehearsal_interview(fixture, minutes)
    row = build_run_row(interview=pair["interview"], arm=arm, fixture=fixture,
                        prompt=prompt, minutes=minutes, turn_silence_ms=turn_silence_ms,
                        reasoning_effort=reasoning_effort, tools=tools,
                        scenario=scenario, with_hold=with_hold, early_wrap=early_wrap,
                        plan=plan, case=case, writer=writer)
    run = create_run(row)
    logger.info("rehearsal run %s (%s, %s) created", run["id"], arm, fixture["id"])
    persona = case_persona(fixture_persona(fixture), case)
    start_fixture(run["id"], fixture, persona, case_fixture_minutes(case, minutes), cough_clip,
                  scenario=scenario, with_hold=with_hold, early_wrap=early_wrap)
    if case != "none":
        logger.info("hard case %s: %s", case, {
            "leaves_early": f"the fixture leaves at minute {case_fixture_minutes(case, minutes)}",
            "session_change": f"her voice session is replaced every {SESSION_CHANGE_SEC} s",
        }.get(case, "the fixture carries the case's note"))
    logger.info("fixture %s is calling into room %s", fixture["id"], run["id"])
    settings = (row.get("grok_session_log") or {}).get("rehearsal")
    run = wait_for_room(run["id"], minutes)
    if room_refused(run.get("scenario_trace") or []):
        # Nothing to transcribe; the record says why, and no further room is
        # placed (Oct 23 2026: four rooms in a row were refused at start
        # while the account was out of credit).
        record = result_record(arm=arm, fixture=fixture, run=run, metrics={},
                               refused=True, config=settings)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{arm}_{fixture['id']}_{index}_{str(run['id'])[:8]}.json"
        path.write_text(json.dumps(record, indent=2), encoding="utf-8")
        raise RoomsRefused(f"xAI refused every session in room {run['id']}")
    return measure_and_write(arm=arm, fixture=fixture, run=run, out_dir=out_dir,
                             index=index, config=settings)


# ---------------------------------------------------------------------------
# A person in a candidate room (Oct 23 2026)
# ---------------------------------------------------------------------------
#
# The fixture guest finds what a voice agent can find; Patrick asked to sit in
# a draft room himself and hear the video and the prompting as a guest does.
# `invite` makes a rehearsal interview for a real address (session_kind and
# status `rehearsal`, so no cron, brief, reminder, editorial pass or publish
# ever touches it), compiles Mira's brief from that person's own latest
# application, emails them a studio link that dials the candidate scenario
# (room=candidate), and then waits for the room and measures it like any
# rehearsal. The live scenario and every real guest's room are untouched.

from shows import DEFAULT_SHOW  # noqa: E402

INVITE_JOIN_WAIT_MIN = 90      # how long the job waits for them to join
INVITE_NAME_SUFFIX = " (test room)"


def _source_application(email: str) -> Dict[str, Any]:
    """The person's own latest application, which Mira's brief is built on."""
    from common import sb_select
    apps = sb_select("guest_applications",
                     f"email=eq.{requests_quote(email)}&order=created_at.desc&limit=10")
    apps = [a for a in apps if a.get("status") != "rehearsal"]
    if not apps:
        raise RuntimeError(f"no application on file for {email}; a test room is built on one")
    return apps[0]


def ensure_invite_interview(source: Dict[str, Any], minutes: int) -> Dict[str, Any]:
    """A rehearsal application (copied from ``source``) and a fresh rehearsal
    interview for this test room. The application is reused across invites."""
    from common import sb_insert, sb_select
    email = source["email"]
    apps = sb_select("guest_applications",
                     f"email=eq.{requests_quote(email)}&status=eq.rehearsal&limit=1")
    if apps:
        app = apps[0]
    else:
        app = sb_insert("guest_applications", {
            "name": str(source.get("name") or "Guest") + INVITE_NAME_SUFFIX, "email": email,
            "status": "rehearsal", "show": source.get("show") or DEFAULT_SHOW,
            "organization": source.get("organization") or "",
            "title": source.get("title") or "", "bio": source.get("bio") or "",
            "notes": "Rehearsal test room: never screened, booked or published.",
        })
    interview = sb_insert("interviews", {
        "application_id": app["id"], "status": "rehearsal", "session_kind": "rehearsal",
        "duration_min": minutes, "scheduled_at": _iso(_now()),
        "show": source.get("show") or DEFAULT_SHOW, "call_mode": "webrtc", "host_mode": False,
    })
    return {"app": app, "interview": interview}


def _latest_brief(source: Dict[str, Any]) -> Dict[str, Any]:
    """The newest brief prepared for one of this person's interviews, or {}.

    Nov 5 2026: the test room compiled Mira's prompt with no brief at all, so
    it carried no prepared questions and no interview plan, and a person could
    not hear the room move through a plan in the one room built for a person.
    """
    from common import sb_select
    interviews = sb_select("interviews",
                           f"application_id=eq.{source['id']}&order=scheduled_at.desc&limit=20")
    for interview in interviews:
        briefs = sb_select("interview_briefs", f"interview_id=eq.{interview['id']}")
        if briefs and (briefs[0].get("likely_questions") or []):
            return briefs[0]
    return {}


def invite_prompt(source: Dict[str, Any], minutes: int,
                  brief: Optional[Dict[str, Any]] = None, line_writer: str = "default") -> str:
    """What compile_mira_prompt writes today for this person, as a guest with
    no co-host, for a room of ``minutes``, on their latest brief."""
    from fire_interviews import compile_mira_prompt
    interview = {"application_id": source["id"], "duration_min": minutes,
                 "show": source.get("show") or DEFAULT_SHOW, "host_mode": False}
    return compile_mira_prompt(interview, source, brief or {}, writer=writer_on(line_writer))


def invite_link(interview: Dict[str, Any], scenario: str = "candidate") -> str:
    from shows import show_for
    link = show_for(interview).studio_url(interview["id"]) + "&role=guest"
    return link + ("&room=candidate" if scenario == "candidate" else "")


def invite_email(name: str, link: str, minutes: int, scenario: str) -> "tuple[str, str]":
    import html as _h
    first = (name or "there").split()[0]
    which = ("the draft of the interview room (the candidate scenario, not the one guests"
             " get)" if scenario == "candidate" else "the live interview room")
    subject = "Your test room with Mira is open"
    body = (
        f"<p>Hi {_h.escape(first)},</p>"
        f"<p>Your test interview is ready. This link opens {which}: "
        f"<a href=\"{_h.escape(link)}\">join the test room</a>.</p>"
        f"<p>It is planned for {minutes} minutes, and the closing round comes in the last"
        " few of them. Join from a computer with a camera and a microphone, the way a guest"
        " would. Nothing from this room is published, and no email goes to anyone else.</p>"
        "<p>When the room ends, the rehearsal job transcribes it and posts the room log and"
        " a listen link in its summary.</p>"
    )
    return subject, body


def wait_for_join(run_id: str, minutes: int) -> Dict[str, Any]:
    """Poll the run until someone has joined (or it has ended)."""
    from common import sb_select
    deadline = time.time() + minutes * 60
    last: Dict[str, Any] = {}
    while time.time() < deadline:
        rows = sb_select("interview_runs", f"id=eq.{run_id}")
        last = rows[0] if rows else {}
        if last.get("guest_joined_at") or last.get("status") in ("in_progress", "completed", "failed"):
            return last
        time.sleep(POLL_SECONDS)
    return last


def invite_one(*, email: str, minutes: int, scenario: str, out_dir: Path,
               wait_minutes: int = INVITE_JOIN_WAIT_MIN, send: Any = None,
               line_writer: str = "default") -> Optional[Path]:
    """Create the test room, email the link, wait for the room, measure it."""
    from common import send_email
    source = _source_application(email)
    pair = ensure_invite_interview(source, minutes)
    person = {"id": "operator", "name": source.get("name") or "Guest"}
    from fire_interviews import interview_plan
    brief = _latest_brief(source)
    plan = interview_plan(brief)
    print(f"Test room brief: {len(plan)} prepared question(s) in the plan")
    from fire_interviews import line_writer_seed
    writer = None
    if writer_on(line_writer):
        writer = line_writer_seed({**pair["interview"], "duration_min": minutes}, source, brief or {},
                                  delivery="" if line_writer == "default" else line_writer)
    row = build_run_row(interview=pair["interview"], arm="proposed", fixture=person,
                        prompt=invite_prompt(source, minutes, brief, line_writer), minutes=minutes,
                        turn_silence_ms=None, reasoning_effort="", tools=None,
                        scenario=scenario, plan=plan or None, writer=writer)
    row["grok_session_log"]["rehearsal"]["invite"] = True
    run = create_run(row)
    link = invite_link(pair["interview"], scenario)
    subject, body = invite_email(person["name"], link, minutes, scenario)
    (send or send_email)(email, subject, body)
    # The repository's Actions logs are public: the link (which opens the
    # room) and the address go only in the email, never in a log line.
    print(f"Test room {run['id']} is open; the invite has been emailed.")
    joined = wait_for_join(run["id"], wait_minutes)
    if not (joined.get("guest_joined_at") or joined.get("status") in ("in_progress", "completed")):
        print(f"::warning::nobody joined test room {run['id']} within {wait_minutes} min; "
              "the room stays open (re-measure it later with the remeasure input)")
        return None
    run = wait_for_room(run["id"], minutes + 30)
    return measure_and_write(arm="proposed", fixture=person, run=run, out_dir=out_dir, index=1)


# ---------------------------------------------------------------------------
# Before a room, and what a room says about itself
# ---------------------------------------------------------------------------

def xai_preflight(api_key: Optional[str] = None, *, post: Any = None) -> Dict[str, Any]:
    """One tiny text request before any room is placed. A 401/403 (or a 429
    that names credit) means every Voice Agent session would be refused too:
    on Oct 23 2026 a rehearsal placed four rooms, and a probe two more, on an
    account that was out of credit. Anything else (a 5xx, a timeout, a 400
    on the request shape) is reported and the rehearsal goes ahead."""
    key = api_key if api_key is not None else (
        os.environ.get("GROK_API_KEY") or os.environ.get("XAI_API_KEY") or "")
    if not key:
        return {"ok": True, "checked": False, "why": "no xAI key here; not checked"}
    if post is None:
        import requests
        post = requests.post
    try:
        resp = post(PREFLIGHT_URL, timeout=60,
                    headers={"Authorization": f"Bearer {key}",
                             "Content-Type": "application/json"},
                    json={"model": PREFLIGHT_MODEL, "max_tokens": 16,
                          "messages": [{"role": "user", "content": "Reply with: ok"}]})
    except Exception as exc:  # noqa: BLE001 - a network fault is not a refusal
        return {"ok": True, "checked": False, "why": f"xAI not reached ({exc}); going ahead"}
    status = int(getattr(resp, "status_code", 0) or 0)
    body = str(getattr(resp, "text", "") or "")[:400]
    if status in (401, 403) or (status == 429 and _CREDIT_RE.search(body)):
        why = ("the account is out of credit or at its spending limit"
               if _CREDIT_RE.search(body) else "the key was refused")
        return {"ok": False, "checked": True, "status": status, "why": why, "body": body}
    if status >= 400:
        return {"ok": True, "checked": True, "status": status,
                "why": f"xAI answered {status}; not a refusal, going ahead"}
    return {"ok": True, "checked": True, "status": status, "why": "xAI accepts requests"}


def _grok_lines(trace: List[Dict[str, Any]]) -> List[str]:
    return [str(e.get("d") or "") for e in trace
            if isinstance(e, dict) and e.get("e") == "grok"]


def room_refused(trace: List[Dict[str, Any]]) -> bool:
    """Every session the room opened was refused and Mira never answered."""
    lines = _grok_lines(trace)
    started = sum(1 for d in lines if d.startswith("agent created")
                  or d.startswith("rescued after"))
    refused = sum(1 for d in lines if _REFUSED_RE.search(d))
    answered = any(d == "response done" for d in lines)
    return refused > 0 and refused >= started and not answered


def round_questions(path: Optional[Path] = None) -> List[tuple]:
    """The room's ROUND_QUESTIONS, read from the scenario itself so the
    report and the room can never name different questions. Each pattern is
    widened with the matching fire_interviews.CLOSING_ROUND pattern (the
    same questions in the same order, without the show's own): the room's
    "interviewed again" pattern does not hear "would you do this again",
    which is how she usually asks it."""
    if path is None:
        from voximplant.api_clients.voximplant_client import _SCENARIO_PATH
        path = _SCENARIO_PATH
    src = Path(path).read_text(encoding="utf-8")
    block = src[src.index("const ROUND_QUESTIONS = ["):]
    block = block[:block.index("];")]
    room = []
    for line in block.splitlines()[1:]:
        m = re.match(r'^\s*\[\s*"([^"]+)",\s*/(.+?)/(\w*)\s*(?:,\s*"[^"]*")?\s*\],?\s*$', line)
        if m:
            room.append((m.group(1), m.group(2)))
    try:
        from fire_interviews import CLOSING_ROUND
        wider = [rx.pattern for _, rx in CLOSING_ROUND]
    except Exception:  # noqa: BLE001 - the room's own patterns still work
        wider = []
    out = []
    for i, (label, pattern) in enumerate(room):
        extra = wider[i - 1] if 1 <= i <= len(wider) else ""
        out.append((label, re.compile(f"(?:{pattern})" + (f"|(?:{extra})" if extra else ""), re.I)))
    return out


def _clock(seconds: Optional[float]) -> Optional[str]:
    if seconds is None:
        return None
    seconds = max(0, int(round(seconds)))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def _transcript_lines(transcript: str) -> List[tuple]:
    out = []
    for raw in (transcript or "").splitlines():
        m = LINE_RE.match(raw.strip())
        if not m:
            continue
        a, b, c = int(m.group(1)), int(m.group(2)), m.group(3)
        sec = a * 3600 + b * 60 + int(c) if c else a * 60 + b
        out.append((float(sec), m.group(4).strip(), m.group(5)))
    return out


def room_log(trace: List[Dict[str, Any]], transcript: str = "") -> Dict[str, Any]:
    """What the room's own trace and Mira's words say happened: the
    sessions, the closing round line by line, holds, the turn decisions,
    and, for each closing question, when the room handed it and when her
    words carried it. This is what found every fault the rehearsals have
    found; the medians found none."""
    from audio_metrics import _trace_time, closing_round
    events = [e for e in (trace or []) if isinstance(e, dict)]
    times = [_trace_time(e) for e in events]
    t0 = next((t for t in times if t is not None), None)

    def at(i: int) -> Optional[float]:
        t = times[i]
        return None if (t is None or t0 is None) else (t - t0).total_seconds()

    last = max((x for x in (at(i) for i in range(len(events))) if x is not None), default=None)
    lines = _grok_lines(events)
    kinds = [(str(e.get("e") or ""), str(e.get("d") or "")) for e in events]
    log: Dict[str, Any] = {
        "length_min": None if last is None else round(last / 60.0, 1),
        "sessions": {
            "started": sum(1 for d in lines if d.startswith("agent created")
                           or d.startswith("rescued after")),
            "refused": sum(1 for d in lines if _REFUSED_RE.search(d)),
            "rescued": sum(1 for d in lines if d.startswith("rescued after")),
            "replaced": sum(1 for d in lines if d.startswith("handing over to a fresh session"))
            - sum(1 for d in lines if d.startswith("hand-over failed")),
            "gave_up": any(d.startswith("gave up") for d in lines),
        },
        "ending": next((d[len("ending: "):] for k, d in reversed(kinds)
                        if k == "room" and d.startswith("ending: ")), None),
        "holds": {"entered": sum(1 for k, d in kinds if k == "hold" and d.startswith("entered")),
                  "left": sum(1 for k, d in kinds if k == "hold" and d.startswith("left")),
                  "check_ins": sum(1 for k, d in kinds if k == "hold" and d.startswith("check-in"))},
        "turns": {
            "server_turns_rerouted": sum(1 for k, d in kinds if k == "turn"
                                         and d.startswith("server turn after guest speech")),
            "unfinished_clause_waits": sum(1 for k, d in kinds if k == "turn"
                                           and d.startswith("clause reads unfinished")),
            "dead_air_nudges": sum(1 for k, d in kinds if k == "turn"
                                   and d.startswith("dead air")),
            "undecided_pauses": sum(1 for k, d in kinds if k == "turn"
                                    and d.startswith("their pause was left undecided")),
            "crossed": sum(1 for k, d in kinds if k == "turn" and d.startswith("her turn crossed")),
            "unrequested_cancelled": sum(1 for k, d in kinds if k == "turn"
                                         and d.startswith("cancelled a turn nobody")),
        },
        "alerts": [d for k, d in kinds if k == "audio_path" and d.startswith("nothing heard")],
        # Oct 28 2026: the room's own quiet research, line by line (lookups
        # started, findings handed to her, findings that arrived too late).
        "research": [{"at": _clock(at(i)), "line": d}
                     for i, (k, d) in enumerate(kinds) if k == "research"],
        # Nov 5 2026: the shape of the hour, the prepared questions the room
        # moved her through, and its own count at the end of the room.
        "plan": [{"at": _clock(at(i)), "line": d}
                 for i, (k, d) in enumerate(kinds) if k == "plan"],
        "plan_summary": next((d for k, d in reversed(kinds)
                              if k == "plan" and d.startswith("reached ")), None),
        "round": closing_round(events),
        "round_lines": [{"at": _clock(at(i)), "line": d}
                        for i, (k, d) in enumerate(kinds) if k in ("round", "close")],
        "questions": [],
    }
    handed: Dict[str, float] = {}
    order: List[str] = []
    begin = None
    for i, (k, d) in enumerate(kinds):
        if k != "round":
            continue
        if begin is None:
            begin = at(i)
        m = re.match(r"^asked \d+/\d+:\s*(.*?)(?:\s*\(her own words\))?$", d)
        if m and m.group(1) not in handed and at(i) is not None:
            handed[m.group(1)] = at(i)
            order.append(m.group(1))
    if not (transcript and handed):
        return log
    # Her words from just before the round, joined into one stream: Whisper
    # breaks a sentence across segments ("Who should I interview" / "next?").
    start_from = (begin or 0.0) - 60.0
    stream, starts = "", []
    for sec, who, text in _transcript_lines(transcript):
        if who.lower() == "mira" and sec >= start_from:
            starts.append((len(stream), sec))
            stream += text + " "

    def heard_at(rx) -> Optional[float]:
        m = rx.search(stream)
        if not m:
            return None
        return max((sec for off, sec in starts if off <= m.start()), default=None)

    for label, rx in round_questions():
        heard = heard_at(rx)
        hand = handed.get(label)
        nxt = None
        if label in order and order.index(label) + 1 < len(order):
            nxt = handed[order[order.index(label) + 1]]
        late = bool(heard is not None and hand is not None and (
            heard - hand > ROUND_LAG_SEC or (nxt is not None and heard > nxt)))
        log["questions"].append({"question": label, "handed_at": _clock(hand),
                                 "heard_at": _clock(heard), "late": late,
                                 "never_heard": heard is None})
    return log


def _traced_min(log: Dict[str, Any], starts: str) -> Optional[float]:
    """The minute of the room's first closing line that starts this way."""
    for line in log.get("round_lines") or []:
        if str(line.get("line") or "").startswith(starts) and line.get("at"):
            m, s = str(line["at"]).split(":")
            return int(m) + int(s) / 60.0
    return None


def room_checks(record: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One room against the §7.7 targets a room can be held to. ``ok`` is
    None where the room cannot say (no audio, no closing round reached)."""
    m = record.get("metrics") or {}
    log = record.get("room_log") or {}
    planned = record.get("planned_minutes") or (record.get("config") or {}).get("minutes")
    length = log.get("length_min")
    checks: List[Dict[str, Any]] = []

    def add(name, ok, detail):
        checks.append({"check": name, "ok": ok, "detail": detail})

    if record.get("refused"):
        add("room ran", False, "xAI refused every session; nothing was measured")
        return checks
    wraps = bool((record.get("config") or {}).get("early_wrap"))
    if wraps:
        stop = _traced_min(log, "the guest asked to stop")
        bye = _traced_min(log, "the interview ends on her sign-off")
        add("a guest who asks to finish is heard", None if length is None else stop is not None,
            "never heard as a stop" if stop is None else f"at {_clock(stop * 60)}")
        add("and is let go", None if stop is None else bye is not None and bye - stop <= EARLY_WRAP_GOODBYE_WITHIN_MIN,
            "no goodbye from her" if bye is None else f"her goodbye at {_clock(bye * 60)}")
    else:
        ran = None if (length is None or not planned) else length >= ROOM_RAN_SHARE * float(planned)
        add("room ran", ran, f"{length} of {planned} planned minutes")
    sa = m.get("self_answered_turns")
    add("no self-answered turns", None if sa is None else sa == 0, f"{sa}")
    ov = m.get("overlap_events")
    rate = None if (ov is None or not length) else ov / (float(length) / 10.0)
    add("talking over under 1 per 10 min", None if rate is None else rate < OVERLAP_PER_10_MIN_MAX,
        f"{ov} events" + ("" if rate is None else f" ({rate:.1f} per 10 min)"))
    # ``waits_ms`` holds the silence a guest broke themselves, which the gaps
    # before her answers cannot; a record from before it has only those.
    gaps = m.get("waits_ms") or m.get("turn_gaps_ms")
    if gaps:
        # A guest who steps away is answered when they are back: one long wait
        # for each hold is theirs, not hers.
        away = (log.get("holds") or {}).get("entered", 0)
        waits = sorted((g for g in gaps if g > LONGEST_WAIT_MAX_MS), reverse=True)[away:]
        add("nobody waits over 10 s for her", not waits,
            f"longest {max((g for g in gaps if g <= LONGEST_WAIT_MAX_MS), default=0) / 1000:.1f} s" if not waits
            else f"{len(waits)} wait(s), the longest {waits[0] / 1000:.1f} s")
    rnd = log.get("round") or {}
    qs = log.get("questions") or []
    if wraps:
        # Not ``round_asked``: a goodbye that says where listeners find the show
        # is traced as a closing question she asked on her own.
        began = _traced_min(log, "room-driven closing round begins")
        add("no closing round after it", began is None, "none" if began is None else f"it began at {_clock(began * 60)}")
    elif not rnd.get("round_asked"):
        add("closing round", None, "the round did not begin")
    else:
        lost = [q["question"] for q in qs if q.get("never_heard")]
        late = [q["question"] for q in qs if q.get("late")]
        ok = (bool(m.get("closing_round_complete", rnd.get("closing_round_complete")))
              and not lost and not late)
        add("closing round", ok,
            f"{rnd.get('round_answered')}/{rnd.get('round_asked')} answered, "
            f"{rnd.get('round_late', 0)} said late, {rnd.get('round_repeats', 0)} repeated"
            + (f"; never in her words: {', '.join(lost)}" if lost else "")
            + (f"; a turn behind: {', '.join(late)}" if late else ""))
    sess = log.get("sessions") or {}
    if (record.get("config") or {}).get("case") == "session_change":
        add("her session was replaced", None if not sess else sess.get("replaced", 0) >= 1,
            f"{sess.get('replaced', 0)} time(s)")
    add("no dropped session", None if not sess else (sess.get("rescued", 0) == 0
                                                     and not sess.get("gave_up")),
        f"{sess.get('rescued', 0)} rescue(s)" + (", gave up" if sess.get("gave_up") else ""))
    return checks


def single_arm_verdict(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """PASS when every room ran and no room fails a check it can answer.
    A room that could not answer a check (the round never began) is
    INCONCLUSIVE on it, never a pass on it."""
    if not records:
        return {"result": "INCONCLUSIVE", "why": "no room was measured", "rooms": []}
    rooms = [{"run_id": r.get("run_id"), "arm": r.get("arm"), "checks": room_checks(r)}
             for r in records]
    oks = [c["ok"] for room in rooms for c in room["checks"]]
    if any(o is False for o in oks):
        return {"result": "FAIL", "why": "a room failed a check (see the room log)", "rooms": rooms}
    if any(o is None for o in oks):
        return {"result": "INCONCLUSIVE", "why": "a room could not answer every check",
                "rooms": rooms}
    return {"result": "PASS", "why": "every room ran clean on the room's checks", "rooms": rooms}


def voice_minutes(records: List[Dict[str, Any]]) -> float:
    return sum(float((r.get("room_log") or {}).get("length_min") or 0.0)
               for r in records) * SESSIONS_PER_ROOM


def where_to_listen(m: Dict[str, Any]) -> str:
    """The recording times behind the two gating counts (Nov 9 2026): each
    self-answered turn with the silence before it, and each stretch of
    talking over. Times are into the recording; no words are carried."""
    parts = []
    spans = m.get("self_answered_spans") or []
    if spans:
        parts.append("her turn again with no guest speech between at " + ", ".join(
            f"{_clock(b)} ({b - a:.1f} s after her last word)" for a, b in spans))
    pauses = m.get("turn_pause_spans") or []
    if pauses:
        parts.append("a pause inside her turn (not counted) at " + ", ".join(
            f"{_clock(b)} ({b - a:.1f} s)" for a, b in pauses))
    over = m.get("overlap_spans") or []
    if over:
        parts.append("talking over at " + ", ".join(
            f"{_clock(a)} ({b - a:.1f} s)" for a, b in over))
    return "; ".join(parts)


def room_markdown(record: Dict[str, Any]) -> str:
    """One room's log for the step summary."""
    log = record.get("room_log") or {}
    sess = log.get("sessions") or {}
    turns = log.get("turns") or {}
    holds = log.get("holds") or {}
    out = [f"### {record.get('arm')} · {record.get('fixture')} · {str(record.get('run_id'))[:8]}", ""]
    if record.get("listen_url"):
        out.append(f"Listen: {record['listen_url']}")
        out.append("")
    out.append(f"- length {log.get('length_min')} min of {record.get('planned_minutes')}; "
               f"ending {log.get('ending')}; sessions {sess.get('started', 0)} started, "
               f"{sess.get('refused', 0)} refused, {sess.get('rescued', 0)} rescued")
    out.append(f"- turns: {turns.get('server_turns_rerouted', 0)} server turns rerouted, "
               f"{turns.get('unfinished_clause_waits', 0)} unfinished-clause waits, "
               f"{turns.get('dead_air_nudges', 0)} dead-air nudges, "
               f"{turns.get('undecided_pauses', 0)} pauses left undecided, "
               f"{turns.get('crossed', 0)} turns crossed with a reply of the voice service's own; holds "
               f"{holds.get('entered', 0)} in / {holds.get('left', 0)} out")
    for c in room_checks(record):
        mark = "—" if c["ok"] is None else ("yes" if c["ok"] else "**no**")
        out.append(f"- {c['check']}: {mark} ({c['detail']})")
    where = where_to_listen(record.get("metrics") or {})
    if where:
        out.append(f"- where to listen: {where}")
    if (record.get("metrics") or {}).get("her_voice"):
        from her_voice import sentence
        out += [f"- {line}" for line in [sentence(record["metrics"]["her_voice"])] if line]
    qs = log.get("questions") or []
    if qs:
        out += ["", "Each closing question: when the room handed it, and the Whisper segment "
                "where her words first carried it (the room's own patterns; a reworded "
                "question reads as never, so listen before calling it lost).", "",
                "| question | handed | in her words |", "|---|---|---|"]
        for q in qs:
            heard = q.get("heard_at") or "**never**"
            if q.get("late"):
                heard += " (**late**)"
            out.append(f"| {q['question']} | {q.get('handed_at') or '—'} | {heard} |")
    if log.get("plan_summary"):
        out.append(f"- prepared questions: {log['plan_summary']}")
    if log.get("plan"):
        out += ["", "<details><summary>the shape of the hour, as the room traced it</summary>", ""]
        out += [f"    {x['at']}  {x['line']}" for x in log["plan"]]
        out += ["", "</details>"]
    if log.get("research"):
        out += ["", "<details><summary>quiet research, as the room traced it</summary>", ""]
        out += [f"    {x['at']}  {x['line']}" for x in log["research"]]
        out += ["", "</details>"]
    if log.get("round_lines"):
        out += ["", "<details><summary>closing round, as the room traced it</summary>", ""]
        out += [f"    {x['at']}  {x['line']}" for x in log["round_lines"]]
        out += ["", "</details>"]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# The report: PASS only on the §7.5 rule
# ---------------------------------------------------------------------------

def _median(values: List[float]) -> Optional[float]:
    vals = [float(v) for v in values if v is not None]
    return statistics.median(vals) if vals else None


def summarise(records: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Per arm: the median of every numeric metric across its rooms, the
    room count and one listen link."""
    out: Dict[str, Dict[str, Any]] = {}
    for arm in ARMS:
        rows = [r for r in records if r.get("arm") == arm]
        if not rows:
            continue
        keys = sorted({k for r in rows for k, v in (r.get("metrics") or {}).items()
                       if isinstance(v, (int, float)) and not isinstance(v, bool)})
        medians = {k: _median([(r.get("metrics") or {}).get(k) for r in rows]) for k in keys}
        out[arm] = {"rooms": len(rows), "medians": medians,
                    "listen_url": next((r.get("listen_url") for r in rows
                                        if r.get("listen_url")), ""),
                    "fixtures": sorted({r.get("fixture") for r in rows})}
    return out


def _distance_from_band(value: Optional[float], band: tuple) -> Optional[float]:
    if value is None:
        return None
    lo, hi = band
    if value < lo:
        return lo - value
    if value > hi:
        return value - hi
    return 0.0


def verdict(summary: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """PASS when proposed beats current on every MUST_BEAT metric and is not
    further from the turn-length band than current. A missing arm or metric
    is INCONCLUSIVE, never a pass."""
    checks: List[Dict[str, Any]] = []
    if "proposed" not in summary or "current" not in summary:
        return {"result": "INCONCLUSIVE", "why": "both arms are needed", "checks": checks}
    p, c = summary["proposed"]["medians"], summary["current"]["medians"]
    ok = True
    inconclusive = False
    for key, direction in MUST_BEAT:
        pv, cv = p.get(key), c.get(key)
        if pv is None or cv is None:
            checks.append({"metric": key, "proposed": pv, "current": cv, "ok": None})
            inconclusive = True
            continue
        # Zero is the floor of a "lower" count: when both arms sit on it the
        # proposal cannot beat current there and has not lost (the third
        # rehearsal read FAIL on 0 self-answered turns against 0).
        floor = direction == "lower" and pv == 0 and cv == 0
        passed = floor or (pv < cv if direction == "lower" else pv > cv)
        checks.append({"metric": key, "proposed": pv, "current": cv, "ok": passed,
                       "rule": f"proposed {direction}" + (" (both at zero)" if floor else "")})
        ok = ok and passed
    key, band = MUST_NOT_LOSE
    pv, cv = p.get(key), c.get(key)
    pd, cd = _distance_from_band(pv, band), _distance_from_band(cv, band)
    if pd is None or cd is None:
        checks.append({"metric": key, "proposed": pv, "current": cv, "ok": None})
        inconclusive = True
    else:
        passed = pd <= cd
        checks.append({"metric": key, "proposed": pv, "current": cv, "ok": passed,
                       "rule": f"not further from {band[0]:.0f}-{band[1]:.0f} s than current"})
        ok = ok and passed
    if inconclusive:
        return {"result": "INCONCLUSIVE", "why": "a metric is missing on one arm",
                "checks": checks}
    return {"result": "PASS" if ok else "FAIL",
            "why": ("proposed beats current on overlap, self-answered turns and guest "
                    "words per answer without losing on turn length" if ok
                    else "proposed does not beat current on every required metric"),
            "checks": checks}


def load_records(path: Path) -> List[Dict[str, Any]]:
    files = [path] if path.is_file() else sorted(path.glob("*.json"))
    records = []
    for f in files:
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("arm") in ARMS:
            records.append(rec)
    return records


def report_markdown(summary: Dict[str, Dict[str, Any]], result: Dict[str, Any],
                    records: Optional[List[Dict[str, Any]]] = None) -> str:
    lines = [f"## Rehearsal: **{result['result']}**", "", result.get("why", ""), ""]
    def fmt(v):
        return "—" if v is None else (f"{v:.1f}" if isinstance(v, float) else str(v))

    if result.get("checks"):
        lines.append("| metric | proposed | current | rule | ok |")
        lines.append("|---|---|---|---|---|")
        for ch in result.get("checks", []):
            ok = "—" if ch.get("ok") is None else ("yes" if ch["ok"] else "no")
            lines.append(f"| {ch['metric']} | {fmt(ch.get('proposed'))} | {fmt(ch.get('current'))} "
                         f"| {ch.get('rule', '')} | {ok} |")
        lines.append("")
    beside = [(key, {arm: s["medians"].get(key) for arm, s in summary.items()})
              for key in READ_BESIDE]
    if any(v is not None for _, by_arm in beside for v in by_arm.values()):
        lines.append("Read beside the verdict (never gating it):")
        lines.append("")
        lines.append("| metric | " + " | ".join(summary) + " |")
        lines.append("|---|" + "---|" * len(summary))
        for key, by_arm in beside:
            lines.append(f"| {key} | " + " | ".join(fmt(by_arm[arm]) for arm in summary) + " |")
        lines.append("")
    for arm, s in summary.items():
        lines.append(f"- **{arm}**: {s['rooms']} room(s), fixtures {', '.join(s['fixtures'])}"
                     + (f", listen: {s['listen_url']}" if s.get("listen_url") else ""))
    if records:
        minutes = voice_minutes(records)
        lines.append(f"- about {minutes:.0f} Voice Agent minutes "
                     f"(~${minutes * VOICE_COST_PER_MIN:.2f} at ${VOICE_COST_PER_MIN:.2f}/min, "
                     "Mira and the fixture each count)")
        lines.append("")
        for r in records:
            lines.append(room_markdown(r))
            lines.append("")
    lines.append("")
    lines.append("Only a PASS ships to a real guest. It does not wait for a listen (operator, "
                 "Dec 15 2026); the listen links are above.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _cmd_run(args: argparse.Namespace) -> int:
    fixtures = load_fixtures()
    fixture = fixtures.get(args.fixture)
    if not fixture:
        print(f"unknown fixture {args.fixture!r}; known: {', '.join(sorted(fixtures))}",
              file=sys.stderr)
        return 2
    plan: Optional[list] = None
    writer: Optional[Dict[str, Any]] = None
    if args.prompt_file:
        prompt = Path(args.prompt_file).read_text(encoding="utf-8")
    elif args.arm == "proposed":
        fixture = dict(fixture, questions=args.questions)
        prompt = proposed_prompt(fixture, args.line_writer)
        plan = proposed_plan(fixture)
        writer = proposed_line_writer(fixture, args.line_writer)
        if writer:
            print(f"The line writer is on ({writer['deliver']}, {writer['model']})")
    else:
        prompt = current_prompt(fixture, args.scenario)
        # Dec 26 2026: a live row has carried the plan since Nov 5, so the arm
        # that stands for today carries it too; and the line writer, once
        # guests have it.
        plan = proposed_plan(fixture)
        writer = baseline_line_writer(fixture, scenario=args.scenario)
    if writer and args.scenario == "deployed":
        from fire_interviews import scenario_has_writer
        if not scenario_has_writer():
            print("::error::the deployed scenario has no line writer, so this room would get the "
                  "shorter brief and nobody writing her lines: deploy it first, or rehearse the candidate")
            return 2
    tools: Optional[list] = [] if args.tools == "none" else None
    if args.minutes < ROOM_MIN_MINUTES:
        print(f"::warning::the room reads {args.minutes} planned minutes as a 45-minute "
              f"interview; under {ROOM_MIN_MINUTES} the closing round never begins")
    out_dir = Path(args.out_dir) if args.out_dir else DEFAULT_OUT_DIR / _now().strftime("%Y%m%d")
    for i in range(1, args.repeat + 1):
        try:
            run_one(arm=args.arm, fixture=fixture, minutes=args.minutes, prompt=prompt,
                    turn_silence_ms=args.turn_silence_ms, reasoning_effort=args.reasoning_effort,
                    tools=tools, cough_clip=args.cough_clip or "", out_dir=out_dir, index=i,
                    scenario=args.scenario, with_hold=args.with_hold,
                    early_wrap=args.early_wrap, plan=plan, case=args.case, writer=writer)
        except RoomsRefused as exc:
            print(f"::error::{exc}; no further room was placed")
            return 3
    print(f"{args.repeat} {args.arm} room(s) measured into {out_dir}")
    return 0


def _cmd_invite(args: argparse.Namespace) -> int:
    if "@" not in (args.email or ""):
        print("::error::invite needs --email", file=sys.stderr)
        return 2
    if args.minutes < ROOM_MIN_MINUTES:
        print(f"::warning::the room reads {args.minutes} planned minutes as a 45-minute "
              f"interview; under {ROOM_MIN_MINUTES} the closing round never begins")
    out_dir = Path(args.out_dir) if args.out_dir else DEFAULT_OUT_DIR / _now().strftime("%Y%m%d")
    path = invite_one(email=args.email.strip(), minutes=args.minutes, scenario=args.scenario,
                      out_dir=out_dir, wait_minutes=args.wait_minutes, line_writer=args.line_writer)
    print(f"test room measured into {path}" if path else "test room not measured")
    return 0


def _cmd_preflight(args: argparse.Namespace) -> int:
    result = xai_preflight()
    if not result["ok"]:
        print(f"::error::xAI refuses requests ({result.get('status')}): {result['why']}. "
              "No room was placed.")
        return 3
    print(f"xAI preflight: {result['why']}")
    return 0


def parse_remeasure(spec: str) -> List[tuple]:
    """``"current:<run id>,proposed:<run id>"`` -> [(arm, run id), ...]."""
    pairs = []
    for item in (spec or "").replace(" ", "").split(","):
        if not item:
            continue
        arm, _, run_id = item.partition(":")
        if arm not in ARMS or not re.fullmatch(r"[0-9a-fA-F-]{36}", run_id):
            raise ValueError(f"not an arm:run-id pair: {item!r}")
        pairs.append((arm, run_id))
    return pairs


def _cmd_remeasure(args: argparse.Namespace) -> int:
    """Measure rooms that already ran, without running them again: the
    recordings stay on Voximplant for weeks, a room costs a Voice Agent
    session on both sides, and a measurement fix should not need a rerun."""
    from common import sb_select
    fixtures = load_fixtures()
    fixture = fixtures.get(args.fixture)
    if not fixture:
        print(f"unknown fixture {args.fixture!r}", file=sys.stderr)
        return 2
    out_dir = Path(args.out_dir) if args.out_dir else DEFAULT_OUT_DIR / _now().strftime("%Y%m%d")
    for i, (arm, run_id) in enumerate(parse_remeasure(args.runs), start=1):
        rows = sb_select("interview_runs", f"id=eq.{run_id}")
        if not rows or rows[0].get("session_kind") != "rehearsal":
            print(f"{run_id} is not a rehearsal run", file=sys.stderr)
            return 2
        measure_and_write(arm=arm, fixture=fixture, run=rows[0], out_dir=out_dir, index=i,
                          config={"early_wrap": True} if args.early_wrap else None)
    print(f"re-measured into {out_dir}")
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    records = load_records(Path(args.path))
    summary = summarise(records)
    # Both arms: the §7.5 comparison. One arm (the default since Oct 23
    # 2026): every room against the room's own checks.
    result = (verdict(summary) if {"proposed", "current"} <= set(summary)
              else single_arm_verdict(records))
    md = report_markdown(summary, result, records)
    print(md)
    # A run that died before any room (an apt stall installing ffmpeg) has
    # no output directory; the report still writes its INCONCLUSIVE line.
    if args.summary_file:
        Path(args.summary_file).parent.mkdir(parents=True, exist_ok=True)
        Path(args.summary_file).write_text(md, encoding="utf-8")
    if args.json_out:
        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(json.dumps(
            {"summary": summary, "verdict": result, "records": len(records)}, indent=2),
            encoding="utf-8")
    return 0 if result["result"] == "PASS" else 1


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="rehearse one arm on one fixture")
    r.add_argument("--arm", choices=ARMS, required=True)
    r.add_argument("--fixture", required=True)
    r.add_argument("--minutes", type=int, default=ROOM_MIN_MINUTES)
    r.add_argument("--repeat", type=int, default=1)
    r.add_argument("--turn-silence-ms", type=int, default=None,
                   help="override the end-of-turn silence for this arm")
    r.add_argument("--reasoning-effort", default="",
                   help="interview_runs.reasoning_effort for this arm (none|low|medium|high)")
    r.add_argument("--tools", choices=("default", "none"), default="default")
    r.add_argument("--prompt-file", default="",
                   help="use this file as the prompt instead of compiling/looking one up")
    r.add_argument("--cough-clip", default=os.environ.get("REHEARSAL_COUGH_CLIP", ""))
    r.add_argument("--out-dir", default="")
    r.add_argument("--scenario", choices=tuple(SCENARIOS), default="deployed",
                   help="candidate = this checkout's room, uploaded beside the live one")
    r.add_argument("--with-hold", action="store_true",
                   help="the fixture steps away to take a call at minute four")
    r.add_argument("--early-wrap", action="store_true",
                   help="the fixture asks to finish at minute six, before the closing round")
    r.add_argument("--case", choices=CASES, default="none",
                   help="a hard case (Dec 1 2026): the fixture leaves early, passes or answers short; "
                        "session_change replaces her voice session twice")
    r.add_argument("--line-writer", choices=WRITER_CHOICES, default="default",
                   help="proposed arm: who writes her next line (Dec 26 2026). hand = the text model, "
                        "said by her voice session; say = spoken by the platform; off = her own words")
    r.add_argument("--questions", choices=QUESTION_CHOICES, default="stored",
                   help="proposed arm: the prepared questions the guest's own interview had, or the set "
                        "this checkout would write for them today")
    r.set_defaults(func=_cmd_run)
    iv = sub.add_parser("invite", help="email a person a test room, then measure it")
    iv.add_argument("--email", required=True)
    iv.add_argument("--minutes", type=int, default=ROOM_MIN_MINUTES)
    iv.add_argument("--scenario", choices=tuple(SCENARIOS), default="candidate",
                    help="candidate: the draft room this ref uploads; deployed: the live one")
    iv.add_argument("--wait-minutes", type=int, default=INVITE_JOIN_WAIT_MIN)
    iv.add_argument("--line-writer", choices=WRITER_CHOICES, default="default")
    iv.add_argument("--out-dir", default="")
    iv.set_defaults(func=_cmd_invite)
    f = sub.add_parser("preflight", help="stop before any room if xAI refuses requests")
    f.set_defaults(func=_cmd_preflight)
    m = sub.add_parser("remeasure", help="measure rooms that already ran")
    m.add_argument("--runs", required=True, help="current:<run id>,proposed:<run id>")
    m.add_argument("--fixture", required=True)
    m.add_argument("--early-wrap", action="store_true", help="the guest asked to finish in these rooms")
    m.add_argument("--out-dir", default="")
    m.set_defaults(func=_cmd_remeasure)
    p = sub.add_parser("report", help="compare the arms in a results directory")
    p.add_argument("path")
    p.add_argument("--summary-file", default="")
    p.add_argument("--json-out", default="")
    p.set_defaults(func=_cmd_report)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
