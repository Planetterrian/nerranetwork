"""Mira's table read: rehearsal rooms with no voice in them (Dec 2 2026).

Operator-directed (Patrick, Dec 2): improve Mira without spending Grok Voice
credits on every iteration, and keep real voice rooms for the tests only a
voice can answer. November's 20 voice rehearsals cost $30, more than the five
real interviews, and single rooms were too noisy to tell two briefs apart.

A table read is a rehearsal room where both voices are TEXT model calls and
everything else is real. ``table_read_room.js`` loads the interview scenario
(the one this checkout would deploy, or any git ref) in a node vm and starts
it exactly as Voximplant does; the room fetches its run row, admits the
guest, opens, decides every turn, moves through the interview plan, runs the
closing round and its holds on a simulated clock. Mira's words come from a
text call carrying the same session instructions, per-turn instructions and
conversation items her voice session would have had; the guest is the
fixture scenario's own instructions and cues. A 15-minute room reads in a
few minutes and costs cents, so a change is judged on many rooms per arm
instead of one.

What a table read can judge (the room's decisions and the brief's effect on
what she says): the plan and closing round, holds and early stops, repeated
and stacked questions, a question answered in her own turn, one-line
reactions and the other turn shapes, how much the guest gets to say.

What it can NOT judge, so a voice room is still required for it
(``voice_room_required``): talking over and end-of-turn timing (the VAD
and the room's timers against real speech), cancelled-reply audio and
restarts, dropped sessions and hand-overs under load, the recorder, the
voice model's own wording habits (a text model stands in), and how it
sounds. A change ships to a booked guest only after the voice rehearsal
the project instructions require; the table read decides which changes
are worth that room.

Usage::

    python pipelines/voices/table_read.py run --fixture roddy --arms both --rooms 6
    python pipelines/voices/table_read.py run --fixture vincent --arms proposed --fake
    python pipelines/voices/table_read.py report outputs/table_reads/<dir>
    python pipelines/voices/table_read.py needs-voice --base origin/main
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import random
import re
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

logger = logging.getLogger("table_read")

DRIVER = HERE / "table_read_room.js"
from voximplant.api_clients.voximplant_client import (  # noqa: E402  the deployed paths, one owner
    _FIXTURE_SCENARIO_PATH as FIXTURE_SCENARIO, _SCENARIO_PATH as SCENARIO)
SCENARIO_REL = SCENARIO.relative_to(ROOT).as_posix()
FIXTURE_PREFIX = FIXTURE_SCENARIO.relative_to(ROOT).as_posix().rsplit(".", 1)[0]
DEFAULT_OUT_DIR = ROOT / "outputs" / "table_reads"
#: The text model both voices are played by. grok-4.3 is the network's
#: cheapest current model (the retired fast slugs bill at 4.3 rates).
DEFAULT_MODEL = os.environ.get("TABLE_READ_MODEL") or "grok-4.3"
DEFAULT_ROOMS = 2
#: A real guest does not get up on the minute the plan ends: the closing round
#: runs past it. How long a text guest stays if nobody thanks them.
STAYS_PAST_PLAN_MIN = 15
#: Mira's question turns are judged on these, as the voice rehearsal is.
MIRA_SPEECH_SEC_PER_WORD = 0.33

#: Measures a table read reports and how a two-arm comparison reads them.
#: (metric, direction, gates): a gating metric that is CLEARLY worse in the
#: proposed arm fails the table read; the rest are read beside it.
COMPARE = (
    ("closing_round_complete", "higher", True),
    ("plan_reached_share", "higher", True),
    ("asked_then_spoke_again", "lower", True),
    ("self_answered_turns", "lower", False),
    ("answers_own_question", "lower", True),
    ("repeated_questions", "lower", True),
    ("stacked_question_rate", "lower", True),
    ("one_liner_rate", "lower", True),
    ("guest_words_per_answer_median", "higher", True),
    ("room_took_the_pause", "lower", True),
    ("bare_question_rate", "lower", False),
    ("label_open_rate", "lower", False),
    ("reaction_open_rate", "higher", False),
    ("echo_open_rate", "lower", False),
    ("mira_words_per_turn_median", None, False),
    # Dec 26 2026: what she asks (craft.measure), read beside the turn shapes.
    ("craft_picks_up_share", "higher", True),
    ("craft_pushback_share", "lower", True),
    ("craft_concrete_share", "higher", False),
    ("craft_closed_share", "lower", False),
    ("craft_long_ask_share", "lower", False),
    ("craft_most_share", "lower", False),
    ("craft_has_lead_share", None, False),
    ("craft_ask_words_median", None, False),
)
#: A voice-room measure that means nothing on a simulated clock: written as
#: None in a table read, never as the number the simulation happens to make.
VOICE_ONLY_METRICS = (
    "overlap_sec", "overlap_events", "overlap_spans", "turn_gap_ms_median",
    "turn_gap_ms_p10", "turn_gap_ms_p90", "turn_gaps_ms", "waits_ms", "interruptions_audio",
    "dead_air_turns_audio", "restart_rate", "restart_turns", "mira_turn_sec_median",
    "mira_turn_sec_p90",
)
BOOTSTRAP_DRAWS = 2000
CI = 0.90

_SENT_RE = re.compile(r"(?<=[.?!])\s+")
_WORD_RE = re.compile(r"[a-z0-9']+")
_STOP = set("""a an the and or but so of to in on at for with about from by as is are was were be
been being it its this that these those you your yours i me my we our they them their he she his her
do does did what how why when where who which would could should can will just really there here
have has had if then than tell more one some any into out up""".split())
#: A guess at the answer straight after her own question: the self-answer
#: shape the voice rooms found (Ep2, Ep5, Ep11) as it reads in text.
_GUESS_RE = re.compile(r"^(?:i (?:imagine|guess|bet|suspect|assume|think it|would guess)|"
                       r"(?:i'?d|my) (?:guess|bet)|probably|perhaps it|maybe it|presumably|"
                       r"it (?:must|probably|was probably)|was it (?:the|because))\b", re.I)


# ---------------------------------------------------------------------------
# Which changes still need a voice room
# ---------------------------------------------------------------------------

#: Scenario constants that set TIMING against real speech: a table read runs
#: them on simulated speech, so a change to one is a voice question.
TIMING_CONSTANT_RE = re.compile(
    r"^[+-]\s*const\s+(TURN_[A-Z_]*|DEAD_AIR_MS|MIRA_MS_PER_WORD|REROUTE_CANCEL_WAIT_MS|"
    r"HOLD_[A-Z_]*MS|[A-Z_]*SILENCE[A-Z_]*|[A-Z_]*VAD[A-Z_]*|REJOIN_GRACE_MS|"
    r"GUEST_SETTLE_MS|[A-Z_]*_SPEECH_MS)\b", re.M)
#: Code paths that only exist on the audio side of the room.
AUDIO_PATH_RE = re.compile(
    r"clearMediaBuffer|responseCancel|conversation\.item\.truncate|cutCancelledItem|"
    r"adoptServerTurn|InputAudioBufferSpeech|rotateAgent|recoverAgent|sendMediaBetween|"
    r"Recorder|turn_detection|turnDetection|sessionAudioConfig|audio_output_rate|"
    r"miraAudible|noteMiraLineSpoken|voice_preset|reasoningEffort")


def voice_room_required(diff: str) -> List[str]:
    """Why a change needs a voice room as well as a table read: one line per
    reason, empty when a table read can judge it alone.

    The rule (docs/age_of_ai_rehearsal.md, "Which tier"):
      - a brief, lesson or question-set change: the table read judges it,
        and ONE voice room is still run before it meets a booked guest;
      - a change to the room's timing, its audio path, the VAD, the voice or
        reasoning settings, or the session hand-over: a voice room judges it,
        because the table read simulates exactly those things;
      - the rehearsal before a booked interview is always a voice room.
    """
    reasons: List[str] = []
    files = re.findall(r"^diff --git a/(\S+)", diff, re.M)
    scenario_hunks = _file_hunks(diff, SCENARIO_REL)
    if TIMING_CONSTANT_RE.search(scenario_hunks):
        reasons.append("it changes a timing constant the table read simulates "
                       "(turn decision, silence, dead air, speech length)")
    changed = "\n".join(ln for ln in scenario_hunks.splitlines()
                        if ln[:1] in "+-" and not ln.startswith(("+++", "---")))
    if AUDIO_PATH_RE.search(changed):
        reasons.append("it touches the room's audio path (barge-in, cancelled replies, "
                       "VAD, the recorder, session hand-overs or voice settings)")
    if any(f.startswith(FIXTURE_PREFIX) for f in files):
        reasons.append("it changes the voice fixture guest itself")
    if any(f.endswith("turn_cues.py") or "audio" in Path(f).name for f in files
           if f.startswith("pipelines/voices/")):
        reasons.append("it changes how the room's audio is measured")
    return reasons


def _file_hunks(diff: str, path: str) -> str:
    parts = re.split(r"(?=^diff --git )", diff, flags=re.M)
    return "\n".join(p for p in parts if p.startswith(f"diff --git a/{path} "))


# ---------------------------------------------------------------------------
# One room
# ---------------------------------------------------------------------------

def scenario_at(ref: Optional[str], out_dir: Path) -> Path:
    """The interview scenario at a git ref (``None``: this checkout)."""
    if not ref:
        return SCENARIO
    text = subprocess.run(["git", "show", f"{ref}:{SCENARIO_REL}"],
                          cwd=ROOT, check=True, capture_output=True, text=True).stdout
    path = out_dir / f"scenario_{re.sub(r'[^A-Za-z0-9]+', '_', ref)[:40]}.js"
    path.write_text(text, encoding="utf-8")
    return path


def build_config(*, arm: str, fixture: Dict[str, Any], prompt: str, minutes: int,
                 plan: Optional[list], case: str, with_hold: bool, early_wrap: bool,
                 run_id: str, writer: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The run row the room reads, built by the voice rehearsal's own
    ``build_run_row`` so the two tiers configure a room the same way."""
    from rehearsal import build_run_row
    row = build_run_row(interview={"id": f"tableread-{fixture['id']}"}, arm=arm, fixture=fixture,
                        prompt=prompt, minutes=minutes, turn_silence_ms=None,
                        reasoning_effort="", tools=[], scenario="table_read",
                        with_hold=with_hold, early_wrap=early_wrap, plan=plan, case=case,
                        writer=writer)
    row["id"] = run_id
    row["grok_session_log"]["table_read"] = True
    # In-call research reaches a live room through the Worker; a table read
    # has no Worker, so it is off rather than half-on.
    row["grok_session_log"]["auto_research"] = False
    return row


def run_room(*, arm: str, fixture: Dict[str, Any], prompt: str, minutes: int,
             plan: Optional[list], case: str = "none", with_hold: bool = False,
             early_wrap: bool = False, scenario: Path = SCENARIO, model: str = DEFAULT_MODEL,
             fake: bool = False, seed: int = 1, out_dir: Path = DEFAULT_OUT_DIR,
             room_no: int = 1, writer: Optional[Dict[str, Any]] = None,
             memory: bool = True) -> Dict[str, Any]:
    """Read one room and measure it. Writes ``<arm>_<fixture>_<n>.json``."""
    from rehearsal import (answer_lengths, case_fixture_minutes, case_persona, fixture_beats, fixture_memory,
                           fixture_persona)
    out_dir.mkdir(parents=True, exist_ok=True)
    run_id = f"tableread-{arm}-{fixture['id']}-{room_no}-{seed}"
    config = build_config(arm=arm, fixture=fixture, prompt=prompt, minutes=minutes, plan=plan,
                          case=case, with_hold=with_hold, early_wrap=early_wrap, run_id=run_id,
                          writer=writer)
    persona = case_persona(fixture_persona(fixture), case)
    payload = {
        "scenario": str(scenario), "fixture_scenario": str(FIXTURE_SCENARIO),
        "config": config, "seed": seed,
        "fixture": {"persona": persona, "memory": fixture_memory(fixture) if memory else "",
                    "lengths": answer_lengths(fixture) if memory else [],
                    "stays_min": (minutes + STAYS_PAST_PLAN_MIN) if memory and case == "none" else 0,
                    "guest_name": fixture["name"],
                    "speaks_first": bool(fixture.get("speaks_first")),
                    "minutes": case_fixture_minutes(case, minutes),
                    "beats": fixture_beats(with_hold, early_wrap)},
        "llm": {"mode": "fake" if fake else "xai", "mira_model": model, "guest_model": model},
    }
    stem = f"{arm}_{fixture['id']}_{room_no}"
    in_path = out_dir / f"{stem}.input.json"
    raw_path = out_dir / f"{stem}.room.json"
    in_path.write_text(json.dumps(payload), encoding="utf-8")
    env = dict(os.environ)
    env.setdefault("XAI_API_KEY", os.environ.get("GROK_API_KEY", ""))
    proc = subprocess.run(["node", str(DRIVER), str(in_path), str(raw_path)], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=3600)
    if proc.returncode != 0 or not raw_path.exists():
        raise RuntimeError(f"table read driver failed: {proc.stderr[-2000:]}")
    room = json.loads(raw_path.read_text(encoding="utf-8"))
    record = measure_room(room, planned_minutes=minutes)
    record.update({"arm": arm, "fixture": fixture["id"], "room": room_no, "case": case,
                   "with_hold": with_hold, "early_wrap": early_wrap, "model": model,
                   "line_writer": (writer or {}).get("deliver") or "off", "memory": memory,
                   "fake": fake, "seed": seed, "scenario": str(scenario),
                   "planned_minutes": minutes, "prompt_chars": len(prompt),
                   "room_file": str(raw_path),
                   "measured_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    record["cost_usd"] = text_cost(room.get("usage") or {})
    record["checks"] = room_checks(record)
    (out_dir / f"{stem}.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    in_path.unlink(missing_ok=True)
    return record


def words_by_role(utterances: Iterable[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """Word timestamps from the simulated clock, spread evenly through each
    utterance, in the shape Whisper gives ``audio_metrics``."""
    out: Dict[str, List[Dict[str, Any]]] = {"mira": [], "guest": []}
    for u in utterances:
        words = str(u.get("text") or "").split()
        if not words or u.get("role") not in out:
            continue
        start, end = float(u["start"]), float(u["end"])
        step = max(0.05, (end - start) / len(words))
        for i, w in enumerate(words):
            out[u["role"]].append({"start": round(start + i * step, 3),
                                   "end": round(start + (i + 1) * step - 0.02, 3), "word": w})
    return out


def transcript_text(utterances: Iterable[Dict[str, Any]]) -> str:
    lines = []
    for u in utterances:
        sec = int(float(u.get("start") or 0))
        who = "Mira" if u.get("role") == "mira" else "Guest"
        lines.append(f"[{sec // 60:02d}:{sec % 60:02d}] {who}: {u.get('text', '')}")
    return "\n".join(lines)


def _content_words(text: str) -> set:
    return {w for w in _WORD_RE.findall(text.lower()) if w not in _STOP and len(w) > 2}


def question_sentences(text: str) -> List[str]:
    return [s.strip() for s in _SENT_RE.split(text or "") if s.strip().endswith("?")]


def text_measures(utterances: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """What her words alone show: questions asked twice, two questions in one
    breath, a question answered in her own turn, how long her turns run."""
    mira = [u for u in utterances if u.get("role") == "mira" and u.get("text")]
    asked: List[set] = []
    repeated = stacked = own = judged = 0
    examples: Dict[str, List[str]] = {"repeated": [], "answers_own_question": [], "stacked": []}
    for u in mira:
        text = str(u["text"])
        qs = question_sentences(text)
        if not qs:
            continue
        judged += 1
        if len(qs) >= 2:
            stacked += 1
            if len(examples["stacked"]) < 3:
                examples["stacked"].append(text[:240])
        for q in qs:
            cw = _content_words(q)
            if len(cw) >= 3 and any(len(cw & old) / max(1, len(cw | old)) >= 0.6 for old in asked):
                repeated += 1
                if len(examples["repeated"]) < 3:
                    examples["repeated"].append(q[:200])
            if cw:
                asked.append(cw)
        sentences = [s.strip() for s in _SENT_RE.split(text) if s.strip()]
        for i, s in enumerate(sentences[:-1]):
            if s.endswith("?") and _GUESS_RE.match(sentences[i + 1]):
                own += 1
                if len(examples["answers_own_question"]) < 3:
                    examples["answers_own_question"].append(" ".join(sentences[i:i + 2])[:240])
                break
    # She asked, then spoke again before the guest said a word: the self-answer
    # a guest hears. (self_answered_turns also counts her reaction followed by
    # the question the room hands after it, which is the room working.)
    spoken = [u for u in utterances if u.get("text")]
    asked_again = sum(1 for a, b in zip(spoken, spoken[1:])
                      if a.get("role") == "mira" and b.get("role") == "mira" and "?" in str(a["text"]))
    lengths = [len(str(u["text"]).split()) for u in mira]
    return {
        "repeated_questions": repeated,
        "answers_own_question": own,
        "asked_then_spoke_again": asked_again,
        "stacked_question_rate": round(stacked / judged, 3) if judged else None,
        "mira_words_per_turn_median": statistics.median(lengths) if lengths else None,
        "mira_turns": len(mira),
        "examples": examples,
    }


def measure_room(room: Dict[str, Any], *, planned_minutes: int) -> Dict[str, Any]:
    """The voice rehearsal's measures, read from the table read's record,
    with every measure a simulated clock cannot make set to None."""
    from audio_metrics import measure_audio
    from rehearsal import room_log
    utterances = room.get("utterances") or []
    trace = room.get("trace") or []
    words = words_by_role(utterances)
    transcript = transcript_text(utterances)
    metrics = measure_audio(words, trace=trace, transcript=transcript)
    for key in VOICE_ONLY_METRICS:
        if key in metrics:
            metrics[key] = None
    metrics["metrics_basis"] = "table_read"
    text = text_measures(utterances)
    examples = text.pop("examples")
    metrics.update(text)
    from craft import measure as craft_measure
    metrics.update({f"craft_{k}": v for k, v in craft_measure(transcript).items()})
    hers = [u for u in utterances if u.get("role") == "mira"]
    metrics["written_share"] = round(sum(1 for u in hers if u.get("written")) / len(hers), 3) if hers else None
    events = room.get("events") or []
    metrics["room_took_the_pause"] = sum(1 for e in events if e.get("kind") == "room_took_the_pause")
    metrics["mira_cut_mid_line"] = sum(1 for e in events if e.get("kind") == "mira_cut_mid_line")
    log = room_log(trace, transcript)
    plan = _plan_reached(trace)
    metrics["plan_reached"] = plan[0] if plan else None
    metrics["plan_questions"] = plan[1] if plan else None
    metrics["plan_reached_share"] = round(plan[0] / plan[1], 3) if plan and plan[1] else None
    return {"ok": bool(room.get("ok")), "error": room.get("error"), "metrics": metrics,
            "room_log": log, "examples": examples, "transcript": transcript,
            "sim_minutes": room.get("sim_minutes"), "usage": room.get("usage"),
            "sessions": room.get("sessions")}


def writer_lines(record: Dict[str, Any]) -> List[str]:
    """What the room's own trace says about the line writer, its two closing
    lines and anything that went wrong; [] when it was off."""
    lines = [str(e.get("d") or "") for e in _room_file(record).get("trace") or [] if e.get("e") == "writer"]
    return [d for d in lines if re.match(r"asked \d+ \(|producer: |moves: |no answer|off for|late |refused |not said|the platform", d)][-14:]


def _plan_reached(trace: Sequence[Dict[str, Any]]) -> Optional[tuple]:
    """(reached, of) from the room's own plan lines; the last word wins."""
    best = None
    for e in trace:
        if e.get("e") != "plan":
            continue
        m = re.search(r"(?:reached|handed|to) (\d+)\s*/\s*(\d+)", str(e.get("d") or ""))
        if m:
            best = (int(m.group(1)), int(m.group(2)))
    return best


def text_cost(usage: Dict[str, Any]) -> float:
    """Dollars for the text calls, at engine.tracking's list prices."""
    from engine.tracking import GROK_PRICING
    total = 0.0
    for model, u in (usage.get("by_model") or {}).items():
        price = GROK_PRICING.get(model) or GROK_PRICING.get("grok-4.3") or {}
        prompt = int(u.get("prompt_tokens") or 0)
        cached = min(prompt, int(u.get("cached_tokens") or 0))
        out = int(u.get("completion_tokens") or 0)
        if u.get("total_tokens"):
            out = max(out, int(u["total_tokens"]) - prompt)   # reasoning tokens bill as output
        total += (prompt - cached) * price.get("input_per_1m", 0) / 1e6
        total += cached * price.get("cached_input_per_1m", price.get("input_per_1m", 0)) / 1e6
        total += out * price.get("output_per_1m", 0) / 1e6
    return round(total, 4)


def room_checks(record: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One room against the checks a table read can answer. ``ok`` None is
    "this room cannot say" (the round never began), never a pass."""
    m = record.get("metrics") or {}
    log = record.get("room_log") or {}
    checks: List[Dict[str, Any]] = []

    def add(name, ok, detail):
        checks.append({"check": name, "ok": ok, "detail": detail})

    if not record.get("ok"):
        add("room ran", False, record.get("error") or "the driver failed")
        return checks
    planned = float(record.get("planned_minutes") or 15)
    last = log.get("length_min")
    add("room ran", None if last is None else last >= 0.75 * planned, f"{last} of {planned:g} minutes")
    add("no self-answered turns", (m.get("asked_then_spoke_again") or 0) == 0
        and (m.get("answers_own_question") or 0) == 0,
        f"{m.get('asked_then_spoke_again')} asked then spoke again, "
        f"{m.get('answers_own_question')} answered in her own turn")
    add("no repeated question", (m.get("repeated_questions") or 0) == 0, f"{m.get('repeated_questions')}")
    rnd = log.get("round") or {}
    if record.get("case") == "leaves_early":
        add("closing round", None, "the guest leaves before it")
    elif not rnd.get("round_asked"):
        add("closing round", None, "the round did not begin")
    else:
        lost = [q["question"] for q in (log.get("questions") or []) if q.get("never_heard")]
        add("closing round", bool(m.get("closing_round_complete")) and not lost,
            f"{rnd.get('round_answered')}/{rnd.get('round_asked')} answered"
            + (f"; never in her words: {', '.join(lost)}" if lost else ""))
    return checks


# ---------------------------------------------------------------------------
# Many rooms: the comparison
# ---------------------------------------------------------------------------

def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    return float(v) if isinstance(v, (int, float)) else None


def bootstrap_diff(a: Sequence[float], b: Sequence[float], *, draws: int = BOOTSTRAP_DRAWS,
                   ci: float = CI, seed: int = 7) -> Optional[tuple]:
    """(mean(a) - mean(b), low, high): a percentile bootstrap of the
    difference in means. Rooms are the unit, so more rooms narrow it."""
    if len(a) < 2 or len(b) < 2:
        return None
    rng = random.Random(seed)
    diffs = []
    for _ in range(draws):
        sa = [a[rng.randrange(len(a))] for _ in a]
        sb = [b[rng.randrange(len(b))] for _ in b]
        diffs.append(sum(sa) / len(sa) - sum(sb) / len(sb))
    diffs.sort()
    lo = diffs[int((1 - ci) / 2 * draws)]
    hi = diffs[min(draws - 1, int((1 + ci) / 2 * draws))]
    return round(sum(a) / len(a) - sum(b) / len(b), 4), round(lo, 4), round(hi, 4)


def compare(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Proposed against current, metric by metric, over every room."""
    arms = {arm: [r for r in records if r.get("arm") == arm and r.get("ok")]
            for arm in ("proposed", "current")}
    rows = []
    for metric, direction, gates in COMPARE:
        vals = {arm: [x for x in (_num((r.get("metrics") or {}).get(metric)) for r in rs)
                      if x is not None] for arm, rs in arms.items()}
        diff = bootstrap_diff(vals["proposed"], vals["current"])
        reading = "not enough rooms"
        if diff is not None:
            _, lo, hi = diff
            if direction is None:
                reading = "read beside"
            elif lo > 0 or hi < 0:
                up = lo > 0
                good = up if direction == "higher" else not up
                reading = "better" if good else "worse"
            else:
                reading = "no clear difference"
        rows.append({"metric": metric, "gates": gates, "direction": direction,
                     "proposed_mean": _mean(vals["proposed"]), "current_mean": _mean(vals["current"]),
                     "rooms": [len(vals["proposed"]), len(vals["current"])],
                     "diff": diff, "reading": reading})
    worse = [r["metric"] for r in rows if r["gates"] and r["reading"] == "worse"]
    better = [r["metric"] for r in rows if r["gates"] and r["reading"] == "better"]
    if not arms["proposed"] or not arms["current"]:
        result = "INCONCLUSIVE"
        why = "both arms need rooms that ran"
    elif worse:
        result = "FAIL"
        why = "clearly worse on " + ", ".join(worse)
    elif better:
        result = "PASS"
        why = "clearly better on " + ", ".join(better) + "; nothing clearly worse"
    else:
        result = "NO DIFFERENCE"
        why = "nothing clearly better or worse at this many rooms"
    return {"result": result, "why": why, "rows": rows}


def _mean(vals: Sequence[float]) -> Optional[float]:
    return round(sum(vals) / len(vals), 3) if vals else None


def single_arm(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """One arm: every room against its checks, and how often each fails."""
    rooms = [r for r in records if r.get("arm") == "proposed"] or records
    fails: Dict[str, int] = {}
    for r in rooms:
        for c in r.get("checks") or []:
            if c["ok"] is False:
                fails[c["check"]] = fails.get(c["check"], 0) + 1
    if not rooms:
        return {"result": "INCONCLUSIVE", "why": "no room ran", "fails": {}}
    if fails:
        return {"result": "FAIL", "why": "; ".join(f"{k} in {v} of {len(rooms)} rooms"
                                                   for k, v in sorted(fails.items())), "fails": fails}
    return {"result": "PASS", "why": f"every check held in {len(rooms)} rooms", "fails": {}}


def report_markdown(records: List[Dict[str, Any]], *, voice_reasons: Sequence[str] = (),
                    kept_as: str = "") -> str:
    """The read, for whoever compares the arms. ``kept_as`` is the label the
    rooms' words are kept under in the private database: the report then holds
    numbers only, because it goes to a public log and a practice guest fills in
    the particulars of a real person's life (Dec 26 2026)."""
    cost = round(sum(float(r.get("cost_usd") or 0) for r in records), 2)
    minutes = round(sum(float(r.get("sim_minutes") or 0) for r in records), 1)
    lines = ["# Mira table read", ""]
    arms = sorted({r.get("arm") for r in records})
    lines.append(f"{len(records)} rooms ({', '.join(arms)}), {minutes} simulated minutes, "
                 f"text model cost ${cost:.2f}. The same rooms in voice would be about "
                 f"${voice_equivalent(minutes):.2f} of Voice Agent time.")
    lines.append("")
    if {"proposed", "current"} <= set(arms):
        cmp = compare(records)
        lines += [f"**Verdict: {cmp['result']}** ({cmp['why']}).", "",
                  "| measure | proposed | current | difference (90% interval) | reading |",
                  "|---|---|---|---|---|"]
        for row in cmp["rows"]:
            d = row["diff"]
            span = "" if d is None else f"{d[0]:+.3f} ({d[1]:+.3f} to {d[2]:+.3f})"
            mark = "" if row["gates"] else " (read beside)"
            lines.append(f"| {row['metric']}{mark} | {row['proposed_mean']} | {row['current_mean']} "
                         f"| {span} | {row['reading']} |")
    one = single_arm(records)
    lines += ["", f"**Room checks (proposed): {one['result']}** ({one['why']}).", ""]
    if voice_reasons:
        lines += ["**This change still needs a voice room:**", ""]
        lines += [f"- {r}" for r in voice_reasons]
    else:
        lines += ["**A table read can judge this change.** Run one voice room on it before it "
                  "meets a booked guest (the project rule), not one per iteration."]
    lines += ["", "## Rooms", ""]
    for r in sorted(records, key=lambda x: (x.get("arm"), x.get("fixture"), x.get("room"))):
        m = r.get("metrics") or {}
        bad = [c["check"] for c in r.get("checks") or [] if c["ok"] is False]
        lines.append(f"- {r.get('arm')} {r.get('fixture')} #{r.get('room')}: "
                     f"{r.get('sim_minutes')} min, round complete {m.get('closing_round_complete')}, "
                     f"plan {m.get('plan_reached')}/{m.get('plan_questions')}, "
                     f"one-liners {m.get('one_liner_rate')}, repeats {m.get('repeated_questions')}, "
                     f"own answers {m.get('answers_own_question')}, ${r.get('cost_usd')}"
                     + (f" — FAILS: {', '.join(bad)}" if bad else ""))
        u = (r.get("usage") or {}).get("by_model") or {}
        for model, t in u.items():
            lines.append(f"  - {model}: {t.get('calls')} calls, prompt {t.get('prompt_tokens')} "
                         f"(cached {t.get('cached_tokens')}), output {t.get('completion_tokens')}, "
                         f"total {t.get('total_tokens')}")
        for d in writer_lines(r):
            lines.append(f"  - writer: {d[:260]}")
        rnd = (r.get("room_log") or {}).get("round") or {}
        if rnd:
            lines.append(f"  - round: {json.dumps(rnd)}")
        if rnd and not rnd.get("closing_round_complete"):
            for d in _round_faults(r)[:8]:
                lines.append(f"    - room: {d}")
        empties = [e for e in _room_file(r).get("events") or [] if e.get("kind") == "mira_empty_reply"]
        if rnd and not rnd.get("closing_round_complete"):
            for u in [u for u in _room_file(r).get("utterances") or []
                      if not kept_as and u.get("role") == "mira" and "[ROUND" in (u.get("room_said") or "")][:12]:
                said = u.get("room_said") or ""
                lines.append(f"    - {_mmss(u.get('start'))} handed: \"{' '.join(said[said.rfind('[ROUND'):].split())[-260:]}\""
                             f" / she said: \"{(u.get('text') or '')[:200]}\"")
        silent = [e for e in _room_file(r).get("events") or [] if e.get("kind") == "guest_silent"]
        if silent:
            lines.append(f"  - the guest chose silence {len(silent)} times, at "
                         + ", ".join(_mmss(e.get("t")) for e in silent[:6]))
        if empties:
            lines.append(f"  - {len(empties)} of her replies came back empty "
                         f"(finish: {', '.join(sorted({str(e.get('detail')) for e in empties}))})")
        spans = (r.get("metrics") or {}).get("self_answered_spans") or []
        for s0, s1 in spans[:3]:
            lines.append(f"  - two of her turns with no guest between, at {_mmss(s0)}"
                         + ("" if kept_as else f": \"{_said_near(r.get('transcript') or '', s0)}\""))
        for kind, ex in ({} if kept_as else r.get("examples") or {}).items():
            for e in ex[:1]:
                lines.append(f"  - {kind}: \"{e}\"")
    if kept_as:
        lines += ["", f"What was said is in the private Voices database: `producer_runs`, job `table_read`, label `{kept_as}`."]
    for arm in () if kept_as else ("proposed", "current"):
        first = next((r for r in records if r.get("arm") == arm and r.get("transcript")), None)
        if first:
            lines += ["", f"## One {arm} room in full ({first.get('fixture')} #{first.get('room')})", "",
                      "```", first["transcript"][:12000], "```"]
    lines += ["", "What a table read cannot judge: talking over, end-of-turn timing, cancelled-reply "
              "audio and restarts, dropped sessions, the voice model's own wording, and the sound. "
              "Those need a voice room (pipelines/voices/rehearsal.py)."]
    return "\n".join(lines) + "\n"


_ROUND_ROUTINE = re.compile(r"^(asked \d+/\d+: |answered \d+/\d+$)")


def _room_file(record: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return json.loads(Path(record["room_file"]).read_text(encoding="utf-8"))
    except (KeyError, OSError, ValueError):
        return {}


def _round_faults(record: Dict[str, Any]) -> List[str]:
    """The room's own round lines other than a plain ask and answer."""
    trace = _room_file(record).get("trace") or []
    return [str(e.get("d"))[:200] for e in trace
            if e.get("e") == "round" and not _ROUND_ROUTINE.match(str(e.get("d") or ""))]


def _mmss(sec: Any) -> str:
    sec = int(float(sec or 0))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def _said_near(transcript: str, sec: Any) -> str:
    """Her two lines around ``sec`` in the transcript, for the report."""
    target = int(float(sec or 0))
    rows = []
    for line in transcript.splitlines():
        m = re.match(r"^\[(\d+):(\d+)\] (\w+): (.*)$", line)
        if m:
            rows.append((int(m.group(1)) * 60 + int(m.group(2)), m.group(3), m.group(4)))
    idx = min(range(len(rows)), key=lambda i: abs(rows[i][0] - target)) if rows else None
    if idx is None:
        return ""
    near = rows[max(0, idx - 1): idx + 2]
    return " / ".join(f"{who}: {text[:110]}" for _, who, text in near)


def voice_equivalent(sim_minutes: float) -> float:
    from engine.tracking import voice_agent_rate_per_min
    return round(sim_minutes * 2 * voice_agent_rate_per_min(), 2)


def load_records(path: Path) -> List[Dict[str, Any]]:
    out = []
    for p in sorted(Path(path).glob("*.json")):
        if p.name.endswith((".room.json", ".input.json")) or p.name == "summary.json":
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(data, dict) and "metrics" in data and "arm" in data:
            out.append(data)
    return out


def save_private(records: List[Dict[str, Any]], label: str, summary: Dict[str, Any]) -> None:
    """Every room's words, kept where only the Voices database's owner reads
    them (``producer_runs``, job ``table_read``; the Actions log and its files
    are public and carry numbers only). One row a room, so a version can be
    read beside the version before it. Never fails a read."""
    try:
        from common import sb_insert
        from craft import brief_id
        now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        words = brief_id((HERE / "prompts" / "line_writer.txt").read_text(encoding="utf-8"))
        for n, r in enumerate(records):
            room = _room_file(r)
            note = {"label": label, "part": n, "arm": r.get("arm"), "fixture": r.get("fixture"),
                    "room": r.get("room"), "line_writer": r.get("line_writer"), "ok": r.get("ok"),
                    "brief": words if r.get("line_writer") not in (None, "", "off") else "",
                    "metrics": r.get("metrics"), "writer": writer_lines(r), "transcript": r.get("transcript"),
                    "examples": r.get("examples"), "round_faults": _round_faults(r),
                    "written": [round(float(u.get("start") or 0)) for u in room.get("utterances") or []
                                if u.get("role") == "mira" and u.get("written")]}
            if n == 0:
                note["summary"] = summary
            sb_insert("producer_runs", {"job": "table_read", "finished_at": now,
                                        "cost_usd": r.get("cost_usd") or 0,
                                        "notes": json.dumps(note, ensure_ascii=False)})
        print(f"saved privately: table_read {label}")
    except Exception:  # noqa: BLE001
        logger.exception("table read not saved to the Voices database (non-fatal)")


def write_credit_file(records: List[Dict[str, Any]], label: str) -> Optional[Path]:
    """One credit file for the whole table read: text calls only, recorded
    where every other Voices cost is (never in the voice rehearsal budget)."""
    try:
        from costs import _save, digests_dir
        from engine.tracking import create_tracker, record_llm_usage
        from shows import get_show
        show = get_show()
        t = create_tracker(getattr(show, "name", "") or "Nerra Voices", 0)
        t["kind"] = "table_read"
        t["published"] = False
        t["table_read"] = {"rooms": len(records), "label": label,
                           "sim_minutes": round(sum(float(r.get("sim_minutes") or 0) for r in records), 1)}
        for r in records:
            for model, u in ((r.get("usage") or {}).get("by_model") or {}).items():
                prompt = int(u.get("prompt_tokens") or 0)
                out = max(int(u.get("completion_tokens") or 0), int(u.get("total_tokens") or 0) - prompt)
                record_llm_usage(t, "table_read", prompt, out, model=model,
                                 cached_tokens=int(u.get("cached_tokens") or 0))
        name = f"credit_usage_{t['date']}_tableread_{re.sub(r'[^A-Za-z0-9]', '', label)[:12]}.json"
        return _save(t, digests_dir(show), name)
    except Exception:  # noqa: BLE001 — accounting never fails a rehearsal
        logger.exception("table read credit file not written (non-fatal)")
        return None


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

#: The offline smoke run's writer: on, with a brief long enough for the room
#: to accept and no guest in it.
FAKE_WRITER = {"on": True, "brief": "Write her next line as JSON. " * 20,
               "round_brief": 'Reply {"answered": true, "before": ""}.',
               "model": DEFAULT_MODEL, "effort": "none", "deliver": "say"}


def _prompts(fixture: Dict[str, Any], fake: bool, prompt_file: Optional[str],
             line_writer: str = "default", questions: str = "stored") -> Dict[str, Any]:
    """The prompt, plan and line writer each arm runs on. Proposed: what this
    checkout's ``compile_mira_prompt`` writes for the fixture's real
    application; current: main's brief for the same guest
    (``rehearsal.current_prompt``), with the line writer only once guests have
    it (``rehearsal.baseline_line_writer``). Both arms carry the
    plan of the guest's own interview (live run rows have carried one since
    Nov 5), so the arms differ in the brief, the room's code and the writer;
    with ``questions`` "today" the proposed arm is prepared as this checkout
    would prepare the guest now. ``--fake`` needs no database."""
    if fake:
        plan = [{"question": q} for q in ("How did you start?", "What changed?", "What next?")]
        how, _, alone = line_writer.partition("_")
        writer = dict(FAKE_WRITER, deliver=how) if how in ("hand", "say") else None
        if writer and not alone:
            writer["producer"] = {"brief": 'Reply {"finished": [], "point": ""}. ' * 20, "model": DEFAULT_MODEL, "effort": "low"}
        return {"proposed": ("You are Mira, the host.", plan, writer), "current": ("You are Mira.", plan, None)}
    from rehearsal import (baseline_line_writer, current_prompt, proposed_line_writer, proposed_plan,
                           proposed_prompt)
    mine = dict(fixture, questions=questions)
    proposed = (Path(prompt_file).read_text(encoding="utf-8") if prompt_file
                else proposed_prompt(mine, line_writer))
    return {"proposed": (proposed, proposed_plan(mine), proposed_line_writer(mine, line_writer)),
            "current": (current_prompt(fixture), proposed_plan(fixture), baseline_line_writer(fixture))}


def _cmd_run(args: argparse.Namespace) -> int:
    from rehearsal import table_read_fixtures
    fixtures = table_read_fixtures()
    names = [f.strip() for f in args.fixture.split(",") if f.strip()]
    for n in names:
        if n not in fixtures:
            raise SystemExit(f"unknown fixture {n}; known: {', '.join(sorted(fixtures))}")
    arms = ["proposed", "current"] if args.arms == "both" else [args.arms]
    out_dir = Path(args.out or DEFAULT_OUT_DIR / dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S"))
    out_dir.mkdir(parents=True, exist_ok=True)
    current_scenario = scenario_at(args.current_scenario_ref or None, out_dir)
    jobs = []
    for name in names:
        fixture = dict(fixtures[name], id=name)
        prompts = _prompts(fixture, args.fake, args.prompt_file, args.line_writer, args.questions)
        for arm in arms:
            prompt, plan, writer = prompts[arm]
            scenario = SCENARIO if arm == "proposed" else current_scenario
            for n in range(1, args.rooms + 1):
                jobs.append(dict(arm=arm, fixture=fixture, prompt=prompt, minutes=args.minutes,
                                 plan=plan, case=args.case, with_hold=args.with_hold,
                                 early_wrap=args.early_wrap, scenario=scenario, model=args.model,
                                 fake=args.fake, seed=1000 * n + len(jobs), out_dir=out_dir, room_no=n,
                                 writer=writer, memory=args.memory))
    records: List[Dict[str, Any]] = []

    def one(job):
        try:
            return run_room(**job)
        except Exception as exc:  # noqa: BLE001 — one failed room is a failed room, not a failed read
            logger.error("room %s %s #%s failed: %s", job["arm"], job["fixture"]["id"], job["room_no"], exc)
            return {"arm": job["arm"], "fixture": job["fixture"]["id"], "room": job["room_no"],
                    "ok": False, "error": str(exc), "metrics": {}, "checks": [
                        {"check": "room ran", "ok": False, "detail": str(exc)[:200]}]}

    with ThreadPoolExecutor(max_workers=max(1, args.parallel)) as pool:
        records = list(pool.map(one, jobs))
    reasons = voice_room_required(_diff(args.base)) if args.base else []
    label = args.label or out_dir.name
    md = report_markdown(records, voice_reasons=reasons, kept_as=label if args.save and not args.fake else "")
    (out_dir / "report.md").write_text(md, encoding="utf-8")
    summary = {"rooms": len(records), "cost_usd": round(sum(float(r.get("cost_usd") or 0) for r in records), 4),
               "compare": compare(records) if len(arms) == 2 else None,
               "single_arm": single_arm(records), "voice_room_reasons": reasons}
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    if not args.fake and args.credit_file:
        write_credit_file(records, out_dir.name)
    if not args.fake and args.save:
        save_private(records, label, summary)
    print(md)
    return 0


def _diff(base: str) -> str:
    try:
        return subprocess.run(["git", "diff", f"{base}...HEAD"], cwd=ROOT, check=True,
                              capture_output=True, text=True).stdout
    except (subprocess.CalledProcessError, OSError) as exc:
        logger.warning("could not diff against %s: %s", base, exc)
        return ""


def _cmd_report(args: argparse.Namespace) -> int:
    records = load_records(Path(args.path))
    print(report_markdown(records))
    return 0


def _cmd_needs_voice(args: argparse.Namespace) -> int:
    reasons = voice_room_required(_diff(args.base))
    if reasons:
        print("A voice room is needed for this change:")
        for r in reasons:
            print(f"- {r}")
    else:
        print("A table read can judge this change; one voice room before a booked guest.")
    return 0


def _flag(value: str) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="read rooms and compare")
    r.add_argument("--fixture", default="roddy", help="one fixture or several, comma-separated")
    r.add_argument("--arms", choices=("proposed", "current", "both"), default="both")
    r.add_argument("--rooms", type=int, default=DEFAULT_ROOMS, help="rooms per arm per fixture")
    r.add_argument("--minutes", type=int, default=15)
    r.add_argument("--case", default="none", choices=("none", "leaves_early", "passes", "short_answers"))
    r.add_argument("--with-hold", "--hold", dest="with_hold", type=_flag, nargs="?", const=True,
                   default=False, help="the fixture takes a call at minute four")
    r.add_argument("--early-wrap", "--wrap-early", dest="early_wrap", type=_flag, nargs="?",
                   const=True, default=False, help="the fixture asks to finish at minute six")
    r.add_argument("--model", default=DEFAULT_MODEL)
    r.add_argument("--prompt-file", default="", help="proposed arm: this prompt instead of the compiled one")
    r.add_argument("--line-writer", default="default", choices=("default", "off", "say", "say_alone", "hand"),
                   help="proposed arm: who writes her next line (default: what a guest gets today)")
    r.add_argument("--questions", default="stored", choices=("stored", "today"),
                   help="proposed arm: the prepared questions of the guest's own interview, or the set this "
                        "checkout would write for them today")
    r.add_argument("--no-memory", dest="memory", action="store_false",
                   help="the practice guest knows only their persona, as before Dec 26 2026")
    r.add_argument("--current-scenario-ref", default="",
                   help="current arm: the room code at this git ref (default: this checkout)")
    r.add_argument("--base", default="", help="diff base for the voice-room rule (e.g. origin/main)")
    r.add_argument("--parallel", type=int, default=4)
    r.add_argument("--fake", action="store_true", help="scripted voices, no model calls (a free smoke run)")
    r.add_argument("--no-credit-file", dest="credit_file", action="store_false")
    r.add_argument("--no-save", dest="save", action="store_false",
                   help="do not keep the rooms' words in the Voices database")
    r.add_argument("--label", default="", help="the name this read is kept under")
    r.add_argument("--out", default="")
    r.set_defaults(func=_cmd_run)
    rp = sub.add_parser("report", help="report rooms already read")
    rp.add_argument("path")
    rp.set_defaults(func=_cmd_report)
    nv = sub.add_parser("needs-voice", help="does this branch's change need a voice room?")
    nv.add_argument("--base", default="origin/main")
    nv.set_defaults(func=_cmd_needs_voice)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
