"""The show gets better on purpose (Sept 10 2026).

Every interview leaves two things behind besides an episode:

* ``episode_metrics`` — a handful of numbers about the craft, so "Mira is
  improving" is a claim that can be checked rather than a feeling;
* ``show_lessons`` — standing instructions proposed by a producer's pass over
  the tape, which Patrick promotes or discards at gate 1. Active lessons are
  appended to Mira's system prompt for every later interview on that show.

Sept 21 2026: the loop closed itself. Lessons used to land as proposals for
Patrick to promote at gate 1, and eight of them were still sitting there
unread while the same faults recurred — a queue is not a learning loop. The
grading pass then ADOPTED what it decided and retired what it had outgrown.

Oct 21 2026: thirteen scorecards later the grades had not moved (2–7, no
trend), about a hundred lessons had been merged, dropped or retired, and the
numbers the grader read were estimated from transcript line starts. So the
loop changed shape again: ``audio_metrics`` measures the craft from each
speaker's own recording, the grading pass PROPOSES (with the metric that
would show the lesson working), and ``adopt_lessons_weekly.py`` adopts at
most six over the week's rooms with those numbers in front of it. A lesson
is retired when its metric has been green for three rooms, never by age.
"""

from __future__ import annotations

import difflib
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import datetime as dt

from common import cohost_label, logger, sb_insert, sb_select, sb_update


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()

LESSON_CATEGORIES = {"pacing", "questions", "interruption", "listening", "tone"}
MAX_ACTIVE_LESSONS = 12          # Mira's prompt is not a filing cabinet
# Oct 5 2026: craft is craft. A lesson about listening learned on The Age of
# AI was never carried into Nerra Voices, which kept relearning it (the
# "vague answer, ask for an example" lesson was adopted on both shows
# separately) while grading lower. Lessons are now either the whole
# network's or one show's own; Mira carries both.
NETWORK = "network"
MAX_NETWORK_LESSONS = 14         # interviewing craft, every show (stored)
MAX_SHOW_LESSONS = 6             # this show's own format and subject (Oct 21 2026)
# Oct 21 2026 (review of every interview): the network craft lives in the
# prompt body now, written in the positive. The block Mira reads is at most
# five lines, show-specific first, and the network scope fills in only while
# the show has fewer than five of its own.
PROMPT_LESSONS_MAX = 5
#: Standing lessons the brief now governs (Nov 4 2026, Blaine Mathieu's
#: hour). Each told her to keep turns short and go straight to the next
#: question, beside a brief that asked for one sentence before it; the room
#: met both with a pithy line folded from the answer and a short question,
#: on most turns. The rewritten HOW TO REACT owns what she says after an
#: answer, and the closing round is the room's to run, so these stay out of
#: the prompt. Keyed by id, so the record in ``show_lessons`` is untouched;
#: retiring the rows (``retire_lessons``) once this brief has shipped makes
#: the entries inert. Rehearsed with the brief, never apart from it.
SUPERSEDED_BY_BRIEF = {
    # "ask the new question directly" (the echo ban stays in HOW TO REACT)
    "6c89834c-3557-4739-ab12-c11f99e18502": "react-builds-2026-11-04",
    # "Most turns go straight to the next question" (the grade, restate and
    # label bans stay in HOW TO REACT)
    "8c69e55d-73c4-4c46-afdc-b32abe16d8ee": "react-builds-2026-11-04",
    # "Deliver each question in one short sentence" (one question per turn
    # and the silence after it stay in HOW TO LISTEN)
    "1d5a5f84-838e-419d-b305-7dd73e8d7939": "react-builds-2026-11-04",
    # "the two closing questions": the room runs the whole closing round
    # since Oct 21; this would be the next lesson in line
    "854dfc33-4c44-4e40-ac46-623494b3aa88": "react-builds-2026-11-04",
}
# Oct 21 2026: a lesson that QUOTES the line it bans hands Mira the specimen
# (the network rule: de-seed by shape, never with a quotable example). The
# weekly pass asks for unquoted lessons, but a lesson edited by hand reaches
# the prompt without that pass, and two did on the eve of an interview
# ('Whatever.', "That's a [adjective] [noun]"). Text inside quote marks is the
# signature; an apostrophe inside a word (guest's, don't) is not a quote.
QUOTED_SPECIMEN_RE = re.compile(
    r"[\"\u201c\u201d][^\"\u201c\u201d]{1,80}[\"\u201c\u201d]"
    r"|(?<![A-Za-z])['\u2018][^'\u2018\u2019]{1,80}['\u2019](?![A-Za-z])")
MAX_RETIRED_PHRASES = 20         # the same, for her verbal tics
PHRASE_MAX_WORDS = 12            # an acknowledgment, not a sentence of substance
DEAD_AIR_SEC = 4.0
# Where a line ENDS, when the transcript gives only where it starts: about 150
# words a minute, the pace of ordinary conversation. Sept 23 2026: dead air
# used to be measured from the start of one line to the start of the next, so
# a guest talking for ten seconds counted as ten seconds of silence. Viktor
# Popovic talked 80% of his interview in long answers and was credited with
# 983 seconds of dead air. Measured from the audio, nobody was silent for more
# than 57, and 26 of those were Mira correctly waiting while he thought.
#
# 2.0 is the rate that tape actually ran at (5,313 words over the time someone
# was speaking). Even so, the estimate from line ends comes out near 270s,
# because the transcriber's own line timestamps leave holes. No constant fixes
# that: the transcript cannot measure silence. measure_silence() can, and
# post_interview uses it whenever there are tracks; this is only the fallback,
# and it says so in its basis note.
SPEAKING_WPS = 2.0
SILENCE_DB = -40.0               # below this, on an unlevelled track, nobody is talking
REPEAT_RATIO = 0.82              # difflib ratio at which two questions are "the same"
# Two lessons are the same instruction in different words. Measured against
# the eight real proposals sitting in the queue on Sept 21 2026: the one true
# duplicate pair scored 0.80 / 0.89 and the closest genuinely-different pair
# scored 0.43 / 0.30, so both thresholds sit in open space.
SAME_LESSON_RATIO = 0.72         # difflib ratio on the whole sentence
SAME_LESSON_WORDS = 0.75         # shared share of the shorter sentence's words

LINE_RE = re.compile(r"^\[(\d{1,2}):(\d{2})\]\s*([^:]+):\s*(.*)$")


def parse_transcript(transcript: str) -> List[Tuple[float, str, str]]:
    """``[MM:SS] Speaker: text`` lines → (seconds, speaker, text)."""
    out: List[Tuple[float, str, str]] = []
    for line in (transcript or "").splitlines():
        m = LINE_RE.match(line.strip())
        if m:
            out.append((int(m.group(1)) * 60 + int(m.group(2)),
                        m.group(3).strip(), m.group(4).strip()))
    return out


def _line_ends(rows: List[Tuple[float, str, str]]) -> List[float]:
    """Each line's estimated end: its start plus the time its words take to
    say, and never past the start of the line after it."""
    ends: List[float] = []
    for i, (at, _speaker, text) in enumerate(rows):
        end = at + len(text.split()) / SPEAKING_WPS
        if i + 1 < len(rows):
            end = min(end, rows[i + 1][0])
        ends.append(end)
    return ends


def _turns(rows: List[Tuple[float, str, str]], ends: List[float],
           speaker: str) -> List[float]:
    """Length of each of one speaker's turns, a run of consecutive lines of
    theirs being a single turn — the transcriber splits a long answer into
    several lines, and a turn is what the listener hears."""
    lengths: List[float] = []
    start: Optional[float] = None
    last_end = 0.0
    for (at, spk, _t), end in zip(rows, ends):
        if spk.lower() == speaker.lower():
            if start is None:
                start = at
            last_end = end
        elif start is not None:
            lengths.append(last_end - start)
            start = None
    if start is not None:
        lengths.append(last_end - start)
    return [x for x in lengths if x > 0]


def measure_silence(paths: Iterable[Any], threshold_db: float = SILENCE_DB,
                    min_sec: float = DEAD_AIR_SEC,
                    timeout: int = 900) -> Optional[Dict[str, Any]]:
    """Dead air, measured from the audio: every stretch where NOBODY was
    speaking for longer than ``min_sec``.

    ``paths`` are the per-speaker tracks, already on one clock, before any
    levelling — a leveller lifts silence toward speech and hides exactly what
    this is looking for. They are folded, and a stretch is silent only when the
    fold is, which is only when every one of them is. The lead-in before
    anybody speaks is not dead air in the conversation and is left out; so is
    silence still running at the end of the file, which is the room after the
    goodbye. Returns None when there is nothing to measure or ffmpeg fails, so
    the transcript estimate stands.
    """
    srcs = [Path(p) for p in paths if p]
    if not srcs:
        return None
    cmd = ["ffmpeg", "-v", "info"]
    for src in srcs:
        cmd += ["-i", str(src)]
    detect = f"silencedetect=n={threshold_db}dB:d={min_sec}"
    if len(srcs) > 1:
        labels = "".join(f"[{i}:a]" for i in range(len(srcs)))
        cmd += ["-filter_complex",
                f"{labels}amix=inputs={len(srcs)}:duration=shortest:normalize=0,"
                f"{detect}[o]", "-map", "[o]"]
    else:
        cmd += ["-ac", "1", "-af", detect]
    cmd += ["-f", "null", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception:  # noqa: BLE001 — the estimate from the transcript stands
        logger.exception("silence measurement failed (non-fatal)")
        return None
    starts = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", proc.stderr or "")]
    lengths = [float(x) for x in re.findall(r"silence_duration: ([0-9.]+)", proc.stderr or "")]
    # A silence with a start and no duration is still running at EOF.
    silences = [(at, dur) for at, dur in zip(starts, lengths) if at >= 1.0]
    return {
        "dead_air_sec": round(sum(d for _, d in silences), 1),
        "longest_silence_sec": round(max((d for _, d in silences), default=0.0), 1),
        "silences": [[round(at, 1), round(d, 1)] for at, d in silences],
    }


def _questions(texts: List[str]) -> List[str]:
    qs: List[str] = []
    for t in texts:
        for sentence in re.split(r"(?<=[.?!])\s+", t):
            s = sentence.strip()
            if s.endswith("?") and len(s.split()) >= 4:
                qs.append(s.lower())
    return qs


def count_repeated_questions(host_texts: List[str]) -> int:
    qs = _questions(host_texts)
    repeats = 0
    for i, q in enumerate(qs):
        for earlier in qs[:i]:
            if difflib.SequenceMatcher(None, q, earlier).ratio() >= REPEAT_RATIO:
                repeats += 1
                break
    return repeats


def count_interruptions(rows: List[Tuple[float, str, str]], host_label: str,
                        guest_label: str) -> Optional[int]:
    """Times the host started talking while the guest was still going.

    The transcript carries a start time per line but not an end, so a line's
    span is estimated from its own word count at the host's measured pace. A
    host line that starts well inside a guest line's estimated span, and is
    not the guest trailing off, is an interruption. Approximate by
    construction — it is a trend line, not a verdict on any one moment.
    """
    if not guest_label:
        return None
    pace = 2.4          # words per second
    guest = [(t, len(txt.split()) / pace) for t, spk, txt in rows
             if spk.lower() == guest_label.lower()]
    if not guest:
        return None
    host_starts = [t for t, spk, _ in rows if spk.lower() == host_label.lower()]
    hits = 0
    for start in host_starts:
        for g_start, g_len in guest:
            if g_len < 20 and g_start + 2.0 < start < g_start + g_len - 1.0:
                hits += 1
                break
    return hits


# Words she is REQUIRED to say. Oct 5 2026: "That's the end of the recording"
# starts with "That's", so it was collected as a reflex and put on the list of
# phrases she must never say again, beside the instruction to say exactly it.
# The room also listens for those words to know the close was real.
REQUIRED_WORDS = re.compile(
    r"(?i)(end of the recording|hang up|i'?m mira|welcome to (the age of ai|nerra voices)"
    r"|take your time|no rush)")


def host_formulas(rows: List[Tuple[float, str, str]], host_label: str) -> List[str]:
    """The host's short acknowledgment lines — the reflexes, not the questions.

    Mira reaches for one shape over and over ("That's a crisp way to put it",
    "That's a bold direction", "That's a meaningful backstop"). Three in an
    episode and she sounds like a form. These are collected so later
    interviews can be told not to use them again.
    """
    out: List[str] = []
    for _, speaker, text in rows:
        if speaker.lower() != host_label.lower():
            continue
        for sentence in re.split(r"(?<=[.?!])\s+", text):
            line = sentence.strip()
            if not line or line.endswith("?"):
                continue                       # a question is not a reflex
            words = line.split()
            if 2 <= len(words) <= PHRASE_MAX_WORDS:
                out.append(line.rstrip(".!").strip())
    # Keep the ones that read as formulas rather than as content.
    formulaic = [p for p in out
                 if re.match(r"(?i)^(that'?s|what a|i love|good|nice|fair|"
                             r"understood|got it|makes sense|interesting)\b", p)
                 and not REQUIRED_WORDS.search(p)]
    seen: dict = {}
    for phrase in formulaic:
        seen[phrase.lower()] = phrase
    return list(seen.values())


def save_host_phrases(show_slug: str, interview_id: str, phrases: List[str]) -> int:
    saved = 0
    for phrase in phrases[:MAX_RETIRED_PHRASES]:
        if REQUIRED_WORDS.search(phrase or ""):
            continue
        try:
            sb_insert("host_phrases", {"show": show_slug, "interview_id": interview_id,
                                       "phrase": phrase[:200]})
            saved += 1
        except Exception:  # noqa: BLE001 — never block an episode on a tic
            logger.exception("host_phrases insert failed (non-fatal)")
    return saved


def variety_block(show_slug: str) -> str:
    """The reply SHAPES Mira has worn out on this show, named without a
    single instance. Empty for a show with no history.

    Sept 18 2026: retiring the instances did nothing — seventy "That's a
    [adjective] [noun]" lines across six episodes, a fresh adjective each
    time, every one technically new. Oct 21 2026 (review of every
    interview): listing the instances did worse than nothing — the shape
    moved to a one-word echo of the guest's last words on every turn. The
    network's rule for every prompt applies here: de-seed by shape, never
    with a quotable example. So the block names the shape and the count that
    earned it, and never prints a phrase she said.
    """
    try:
        rows = sb_select("host_phrases",
                         f"show=eq.{show_slug}&order=created_at.desc"
                         f"&limit={MAX_RETIRED_PHRASES}")
    except Exception:  # noqa: BLE001
        logger.exception("host phrases unavailable (non-fatal)")
        return ""
    shapes: dict = {}
    for row in rows or []:
        phrase = (row.get("phrase") or "").strip()
        if not phrase or REQUIRED_WORDS.search(phrase):
            continue                    # never forbid what she must say
        shape = phrase_shape(phrase)
        if shape:
            shapes[shape] = shapes.get(shape, 0) + 1
    if not shapes:
        return ""
    out = ["\n\nREPLY SHAPES RETIRED ON THIS SHOW. Each of these is a reflex you",
           "have leaned on across episodes; open a reply with the specific thing",
           "they said instead, in a shape of your own."]
    for shape, n in sorted(shapes.items(), key=lambda kv: -kv[1]):
        out.append(f"- {_SHAPE_DESCRIPTIONS.get(shape, shape)} "
                   f"({n} time{'s' if n != 1 else ''} on this show).")
    return "\n".join(out) + "\n"


_SHAPES = (
    (re.compile(r"(?i)^that'?s (a|an) "), "grading-opener"),
    (re.compile(r"(?i)^what (a|an) "), "exclaimed-grade"),
    (re.compile(r"(?i)^i love (that|how|the) "), "love-opener"),
    (re.compile(r"(?i)^(great|good|fantastic|wonderful|excellent|interesting|fascinating)\b"),
     "adjective-opener"),
)

# What each shape is, said without an instance of it (Oct 21 2026).
_SHAPE_DESCRIPTIONS = {
    "grading-opener": "opening a reply by grading the answer with an adjective and a noun",
    "exclaimed-grade": "opening a reply with an exclaimed grade of the answer",
    "love-opener": "opening a reply by saying how much you liked it",
    "adjective-opener": "opening a reply with a one-word approving adjective",
}


def phrase_shape(phrase: str) -> str:
    """The reflex a phrase is an instance of, or "" when it is just itself."""
    for pattern, label in _SHAPES:
        if pattern.match(phrase.strip()):
            return label
    return ""


def session_events_summary(run: dict, limit: int = 60) -> str:
    """The scenario trace as plain lines, for the retro prompt."""
    trace = run.get("scenario_trace") or []
    lines = [f"{(e.get('t') or '')[11:19]}  {e.get('e')}: {e.get('d')}"
             for e in trace if isinstance(e, dict)]
    if len(lines) > limit:
        head, tail = lines[: limit // 2], lines[-(limit // 2):]
        lines = head + [f"... {len(lines) - limit} more events ..."] + tail
    return "\n".join(lines) or "(no session events recorded)"


def measure(run: dict, transcript: str, host_label: str = "Mira",
            guest_label: Optional[str] = None) -> Dict[str, Any]:
    """Craft metrics from the labelled transcript plus the session trace.

    Talk share is measured in WORDS, not seconds: the transcript carries a
    start time per line but not an end, so seconds would be a guess dressed
    up as a measurement.
    """
    rows = parse_transcript(transcript)
    speakers = {s for _, s, _ in rows}
    known = {host_label.lower(), "patrick", "mira/patrick", cohost_label().lower()}
    # Sept 12 2026: talk share came back as 0.0 for the Hogan Shrum episode
    # because the caller passed the guest's first name while the transcript
    # labelled him GUEST. Take the name if it is there, else whatever speaker
    # is left, else the literal GUEST label older transcripts use.
    wanted = (guest_label or "").lower()
    match = next((s for s in speakers if s.lower() == wanted), None)
    if match is None:
        others = [s for s in speakers if s.lower() not in known]
        match = others[0] if others else ""
    guest_label = match

    host_rows = [r for r in rows if r[1].lower() == host_label.lower()]
    words: Dict[str, int] = {}
    for _, spk, text in rows:
        words[spk] = words.get(spk, 0) + len(text.split())
    total_words = sum(words.values()) or 1

    ends = _line_ends(rows)
    # From where a line ends to where the next one starts: the time nobody was
    # speaking, as far as the transcript can tell. See SPEAKING_WPS for why it
    # was ever anything else.
    gaps = [b[0] - end for end, b in zip(ends, rows[1:])]
    host_turn_lengths = _turns(rows, ends, host_label)

    trace = run.get("scenario_trace") or []
    descr = [str(e.get("d", "")) for e in trace if isinstance(e, dict)]
    sessions = sum(1 for d in descr if "bridged" in d) + 1
    drops = sum(1 for d in descr if "connection dropped" in d)

    return {
        "interview_run_id": run.get("id"),
        "duration_sec": run.get("duration_sec"),
        "guest_talk_share": round(words.get(guest_label, 0) / total_words, 3),
        "mira_turns": len(host_rows),
        "mira_mean_turn_sec": (round(sum(host_turn_lengths) / len(host_turn_lengths), 1)
                               if host_turn_lengths else None),
        "interruptions": count_interruptions(rows, host_label, guest_label),
        "repeated_questions": count_repeated_questions([t for _, _, t in host_rows]),
        "dead_air_sec": round(sum(g for g in gaps if g > DEAD_AIR_SEC), 1),
        "agent_sessions": sessions,
        "drops": drops,
        "notes": {"talk_share_basis": "words", "word_counts": words,
                  "interruption_basis": "estimated line spans",
                  "dead_air_basis": ("estimated line ends, which overstates it "
                                     "several-fold; do not grade pacing on it"),
                  "host_label": host_label, "guest_label": guest_label},
    }


def save_metrics(interview_id: str, metrics: Dict[str, Any]) -> None:
    row = dict(metrics)
    row["interview_id"] = interview_id
    try:
        # interview_id is the primary key; a re-run replaces the measurement.
        sb_update("episode_metrics", f"interview_id=eq.{interview_id}", row) \
            or sb_insert("episode_metrics", row)
    except Exception:          # noqa: BLE001 — metrics never block an episode
        logger.exception("episode_metrics insert failed (non-fatal)")


def record_shipped_metrics(interview_id: str, shipped: Dict[str, Any]) -> bool:
    """Put the shipped file's measurements (``audio_metrics.shipped_file_metrics``:
    ``encode_kbps``, ``digital_zero_sec``) under ``notes.shipped`` of the
    interview's ``episode_metrics`` row, keeping every other note. The row
    is written by post-production before the edit exists, so this is a
    merge, never ``save_metrics``'s replace; the table has no column for
    either, and an unknown key fails the whole write. Returns whether a row
    was updated. Never raises."""
    if not interview_id or not shipped:
        return False
    try:
        rows = sb_select("episode_metrics",
                         f"interview_id=eq.{interview_id}&select=interview_id,notes")
        if not rows:
            logger.info("no episode_metrics row for %s yet — shipped-file "
                        "metrics stay on the run row only", interview_id)
            return False
        notes = dict(rows[0].get("notes") or {})
        notes["shipped"] = dict(shipped)
        sb_update("episode_metrics", f"interview_id=eq.{interview_id}", {"notes": notes})
        return True
    except Exception:          # noqa: BLE001 — metrics never block an episode
        logger.exception("shipped-file metrics not recorded (non-fatal)")
        return False


#: The audio measures a proposed lesson may name as the number that will
#: say whether it worked (``show_lessons.metric``, Oct 21 2026). A lesson
#: with no metric is retired by a human, never by the weekly pass.
LESSON_METRICS = {
    "overlap_events_per_10min", "self_answered_turns", "mira_turn_sec_median",
    "echo_open_rate", "guest_words_trend", "closing_round_complete", "seams",
    # Nov 3 2026: the number a "react before the question" lesson names.
    "bare_question_rate",
}


def save_proposed_lessons(show_slug: str, interview_id: str,
                          lessons: List[dict]) -> int:
    """Store a retro pass's output as PROPOSED lessons. Nothing reaches Mira
    from here: the weekly pass (adopt_lessons_weekly.py) adopts at most six,
    with the week's audio numbers in front of it (Oct 21 2026)."""
    saved = 0
    for item in lessons or []:
        if not isinstance(item, dict):
            continue
        lesson = str(item.get("lesson") or "").strip()
        category = str(item.get("category") or "other").strip().lower()
        if not lesson:
            continue
        if category not in LESSON_CATEGORIES:
            category = "other"
        metric = str(item.get("metric") or "").strip().lower() or None
        if metric not in LESSON_METRICS:
            metric = None
        scope = (show_slug if str(item.get("scope") or "").strip().lower()
                 in ("this_show", "show", show_slug) else NETWORK)
        try:
            sb_insert("show_lessons", {
                "show": scope,
                "interview_id": interview_id,
                "category": category,
                "lesson": lesson[:400],
                "evidence": str(item.get("evidence") or "")[:400] or None,
                "metric": metric,
                "status": "proposed",
                "decision_note": f"proposed by the grading pass ({item.get('confidence') or 'medium'} confidence)",
            })
            saved += 1
        except Exception:  # noqa: BLE001
            logger.exception("show_lessons insert failed (non-fatal)")
    return saved


def _already_says_it(lesson: str, existing: List[str]) -> bool:
    """Is this lesson the same instruction as one she already carries?

    A relapse reads to the grader as a fresh fault, so the same sentence
    arrives again in slightly different words. Adopting it twice spends two
    of a dozen slots saying one thing.
    """
    a = re.sub(r"[^a-z ]", "", (lesson or "").lower()).strip()
    if not a:
        return False
    a_words = set(a.split())
    for other in existing:
        b = re.sub(r"[^a-z ]", "", (other or "").lower()).strip()
        if not b:
            continue
        if difflib.SequenceMatcher(None, a, b).ratio() >= SAME_LESSON_RATIO:
            return True
        b_words = set(b.split())
        shared = len(a_words & b_words) / max(1, min(len(a_words), len(b_words)))
        if shared >= SAME_LESSON_WORDS:
            return True
    return False


# The closing round asks every guest what they would change about how Mira
# did this. That answer is the only outside opinion in the whole loop, so it
# is pulled out of the tape by hand rather than left for the grader to find.
_FEEDBACK_CUE = re.compile(
    r"(change one thing about how I|what would you change|being interviewed by an AI"
    r"|irritating|would not have said to a person|wouldn't have said to a person)",
    re.I)


def guest_feedback(transcript: str, guest_label: str) -> str:
    """What the guest said when asked how the interview itself went.

    Returns the guest's answers that follow Mira's feedback questions, or ""
    when she never asked — which is itself worth knowing, and the grader is
    told so.
    """
    rows = parse_transcript(transcript)
    if not rows or not guest_label:
        return ""
    out: List[str] = []
    for i, (_, speaker, text) in enumerate(rows):
        if speaker.lower() == guest_label.lower() or not _FEEDBACK_CUE.search(text):
            continue
        # Take the guest's next few lines; an answer to this question is
        # usually two or three sentences and often starts hesitantly.
        said: List[str] = []
        for _, spk, later in rows[i + 1:]:
            if spk.lower() != guest_label.lower():
                if said:
                    break
                continue
            said.append(later)
            if len(" ".join(said).split()) > 90:
                break
        if said:
            out.append(f"Asked: {text.strip()}\nThey said: {' '.join(said).strip()}")
    return "\n\n".join(out[:3])


def retire_lessons(ids: List[str], why: str = "superseded") -> int:
    """Move standing instructions out of Mira's prompt, keeping the record."""
    done = 0
    for lesson_id in ids or []:
        lesson_id = str(lesson_id or "").strip()
        if not lesson_id:
            continue
        try:
            sb_update("show_lessons", f"id=eq.{lesson_id}",
                      {"status": "retired", "decided_at": _now(),
                       "decided_by": "mira", "decision_note": why[:200]})
            done += 1
        except Exception:  # noqa: BLE001 — never block an episode on this
            logger.exception("retiring lesson %s failed (non-fatal)", lesson_id)
    return done


def adopt_lessons(show_slug: str, interview_id: str,
                  lessons: List[dict], decided_by: str = "weekly",
                  note: str = "") -> List[dict]:
    """Put lessons into Mira's standing instructions and return the ones
    that took.

    Oct 21 2026: no longer called from the grading pass. The weekly pass
    (adopt_lessons_weekly.py) calls it over the week's proposals with the
    audio metrics in front of it; ``decided_by`` records which.

    Each lesson is the whole network's (``"scope": "all_shows"``, the
    default: listening, questions, pacing and tone are the same craft on
    every show) or this show's own (its closing question, its premise).
    Skips anything she already carries in other words, on either scope, and
    once a scope is at its cap retires its oldest decision to make room, so
    the newest instruction is never the one silently left out of the prompt.
    """
    by_scope = {NETWORK: active_lessons(NETWORK), show_slug: active_lessons(show_slug)}
    existing = [str(r.get("lesson") or "") for rows in by_scope.values() for r in rows]
    adopted: List[dict] = []
    for item in lessons or []:
        if not isinstance(item, dict):
            continue
        lesson = str(item.get("lesson") or "").strip()
        if not lesson:
            continue
        if _already_says_it(lesson, existing):
            logger.info("lesson already carried, not adopted again: %s", lesson)
            continue
        category = str(item.get("category") or "other").strip().lower()
        if category not in LESSON_CATEGORIES:
            category = "other"
        scope = (show_slug if str(item.get("scope") or "").strip().lower()
                 in ("this_show", "show", show_slug) else NETWORK)
        current = by_scope[scope]
        mine = [r for r in adopted if r.get("show") == scope]
        room = lesson_cap(scope) - (len(current) + len(mine))
        if room <= 0:
            # Oct 19 2026: the oldest by date was retired, whatever its
            # record. At the cap that would have been "Do not re-ask a
            # question", broken twice and still being broken, while rules she
            # has kept for a month stayed. A rule she keeps breaking is still
            # doing work; the room comes from the oldest one she has kept.
            pool = current + mine
            kept = [r for r in pool if not _relapses(r)] or pool
            oldest = sorted(kept, key=lambda r: str(r.get("decided_at") or ""))[:1]
            if oldest:
                retire_lessons([str(oldest[0].get("id"))],
                               "made room for a newer lesson")
                by_scope[scope] = [r for r in current
                                   if str(r.get("id")) != str(oldest[0].get("id"))]
        metric = str(item.get("metric") or "").strip().lower() or None
        if metric not in LESSON_METRICS:
            metric = None
        try:
            row = sb_insert("show_lessons", {
                "show": scope,
                "interview_id": interview_id,
                "category": category,
                "lesson": lesson[:400],
                "evidence": str(item.get("evidence") or "")[:400] or None,
                "metric": metric,
                "status": "active",
                "decided_at": _now(),
                "decided_by": decided_by,
                "decision_note": (note or "adopted by the weekly pass")[:200],
            })
            adopted.append(row if isinstance(row, dict) and row.get("show") else {**(row or {}), "show": scope})
            existing.append(lesson)
        except Exception:  # noqa: BLE001
            logger.exception("adopting lesson failed (non-fatal): %s", lesson)
    return adopted


# ---------------------------------------------------------------------------
# What the edit took out (Oct 5 2026)
# ---------------------------------------------------------------------------
# Thor Hesselberg's episode went out with five surgical cuts of Mira's own
# voice — a question begun three times, a stray "Fair enough", a question
# asked twice, "What's coming?", "Sorry, go on" — and the grading pass, which
# runs on the raw tape before anyone edits it, saw none of them. An editor
# removing a line is the plainest verdict there is on it, so the edit now
# reports back: short lines join her retired phrases, and every cut line is
# shown to the next grading passes on every show.
EDIT_GAP_MAX_SEC = 30.0          # longer removals are editorial, not stumbles
EDIT_WARMUP_SEC = 120.0          # the sound check and hello are trimmed for pace
CUT_PHRASE_MAX_WORDS = 5         # "What's coming?" — a reflex, even as a question


def _cut_spans(spec: dict) -> List[Tuple[float, float, str]]:
    """Room-clock spans the edit removed between consecutive pieces of the
    same mix ("cut"), and spans where Mira was muted because she was talking
    over the guest ("talkover")."""
    spans: List[Tuple[float, float, str]] = []
    pieces = [c for c in (spec.get("cuts") or [])
              if isinstance(c, dict) and str(c.get("from") or "").startswith("mix:")
              and c.get("start") is not None and c.get("end") is not None]
    for a, b in zip(pieces, pieces[1:]):
        try:
            gap_from, gap_to = float(a["end"]), float(b["start"])
        except (TypeError, ValueError):
            continue
        if (a.get("from") == b.get("from") and a.get("run_id") == b.get("run_id")
                and 0 < gap_to - gap_from <= EDIT_GAP_MAX_SEC
                and gap_from >= EDIT_WARMUP_SEC):
            spans.append((gap_from, gap_to, "cut"))
    for piece in pieces:
        for m in piece.get("mute") or []:
            if isinstance(m, dict) and str(m.get("role") or "").lower() == "mira":
                try:
                    spans.append((float(m["from"]), float(m["to"]), "talkover"))
                except (KeyError, TypeError, ValueError):
                    continue
    return spans


def editor_cut_lines(spec: dict, transcript: str,
                     host_label: str = "Mira") -> List[Tuple[float, str, str]]:
    """Mira's transcript lines that fall inside what the edit removed, with
    the kind of removal."""
    spans = _cut_spans(spec)
    if not spans or not transcript:
        return []
    # Dec 27 2026: a piece that starts part-way into her line (``skip_ack``)
    # took only the line's first words out, and the whole line, a question the
    # episode keeps, was stored as one an editor had cut.
    fronts = [(float(c["skip_ack"].get("line_at") or 0.0), str(c["skip_ack"].get("ack") or "").strip())
              for c in spec.get("cuts") or [] if isinstance(c, dict) and isinstance(c.get("skip_ack"), dict)]
    out: List[Tuple[float, str, str]] = []
    for t, speaker, text in parse_transcript(transcript):
        if speaker.lower() != host_label.lower() or not text.strip():
            continue
        text = next((front for at, front in fronts
                     if abs(at - t) < 0.5 and text.strip().startswith(front)), text)
        if not text:
            continue            # the words taken out are not in the transcript: the line is all there
        # Stamps are whole seconds, floored: the line began somewhere in
        # [t, t+1). It was removed if that second sits inside the span; the
        # line the edit resumes on starts at the span's end and is kept.
        for lo, hi, kind in spans:
            if lo - 1.0 <= t and t + 1.0 < hi + 0.05:
                out.append((t, text.strip(), kind))
                break
    return out


def record_editor_cuts(show_slug: str, interview_id: str, spec: dict,
                       transcript: str) -> int:
    """Store what the edit cut from Mira; short reflexes become retired
    phrases. Never raises; a re-assembled edit adds only what is new."""
    try:
        lines = editor_cut_lines(spec, transcript)
        if not lines:
            return 0
        known = {str(r.get("line") or "").strip().lower() for r in
                 (sb_select("editor_cuts", f"interview_id=eq.{interview_id}&select=line") or [])}
        saved = 0
        phrases = []
        for t, line, kind in lines:
            stored = line if kind == "cut" else f"(spoken over the guest) {line}"
            if stored.lower() in known:
                continue
            sb_insert("editor_cuts", {"interview_id": interview_id, "show": show_slug,
                                      "line": stored[:400], "at_sec": t})
            known.add(stored.lower())
            saved += 1
            # Only a line cut for itself is a phrase to retire. A line muted
            # because it overlapped the guest ("Take your time") was the
            # right words at the wrong moment.
            if (kind == "cut" and len(line.split()) <= CUT_PHRASE_MAX_WORDS
                    and line[:1].isupper()):     # not the tail of a sentence
                phrases.append(line.rstrip(".!").strip())
        if phrases:
            save_host_phrases(show_slug, interview_id, phrases)
        return saved
    except Exception:  # noqa: BLE001 — the episode is the point
        logger.exception("recording the editor's cuts failed (non-fatal)")
        return 0


def recent_editor_cuts(limit: int = 15) -> str:
    """The lines editors cut from Mira lately, on every show, for the grader."""
    try:
        rows = sb_select("editor_cuts",
                         f"order=created_at.desc&limit={limit}&select=show,line") or []
    except Exception:  # noqa: BLE001
        logger.exception("editor cuts unavailable (non-fatal)")
        return ""
    return "\n".join(f'- ({r.get("show")}) "{r.get("line")}"' for r in rows if r.get("line"))


def recent_guest_experience(limit: int = 5) -> str:
    """What guests wrote about being interviewed by Mira, after listening
    back to their episode (the review page asks)."""
    try:
        rows = sb_select("editorial_packages",
                         "guest_experience=not.is.null&order=guest_experience_at.desc"
                         f"&limit={limit}&select=guest_experience,interview_id") or []
    except Exception:  # noqa: BLE001
        logger.exception("guest experience unavailable (non-fatal)")
        return ""
    return "\n".join(f'- "{str(r.get("guest_experience")).strip()[:600]}"'
                     for r in rows if str(r.get("guest_experience") or "").strip())


def save_grade(show_slug: str, interview_id: str, graded: Dict[str, Any],
               adopted: List[dict], retired: int) -> Optional[dict]:
    """Record the scorecard so "Mira is getting better" is checkable."""
    grades = graded.get("grades") if isinstance(graded, dict) else {}
    grades = grades if isinstance(grades, dict) else {}

    def score(key: str) -> Optional[float]:
        try:
            value = float(grades.get(key))
        except (TypeError, ValueError):
            return None
        return round(min(10.0, max(0.0, value)), 1)

    row = {
        "interview_id": interview_id,
        "show": show_slug,
        "overall": score("overall"),
        "listening": score("listening"),
        "questions": score("questions"),
        "pacing": score("pacing"),
        "turn_taking": score("turn_taking"),
        "warmth": score("warmth"),
        "why": str(graded.get("grade_why") or "")[:1200] or None,
        "worked": [str(w)[:300] for w in (graded.get("worked") or [])][:3],
        "lessons_adopted": len(adopted),
        "lessons_retired": retired,
        "ask_the_guest": str(graded.get("ask_the_guest") or "")[:400] or None,
    }
    try:
        return (sb_update("episode_grades", f"interview_id=eq.{interview_id}", row)
                or [sb_insert("episode_grades", row)])[0]
    except Exception:  # noqa: BLE001 — a grade never blocks an episode
        logger.exception("episode_grades write failed (non-fatal)")
        return None


def grade_trend(show_slug: str, limit: int = 6) -> List[dict]:
    """The last few overall scores for this show, newest first."""
    try:
        return sb_select("episode_grades",
                         f"show=eq.{show_slug}&order=created_at.desc"
                         f"&limit={limit}&select=overall,created_at,interview_id") or []
    except Exception:  # noqa: BLE001
        logger.exception("grade trend unavailable (non-fatal)")
        return []


def standing_lessons(show_slug: str) -> List[dict]:
    """Everything Mira carries into an interview on this show: the network's
    craft lessons, then the show's own, without the same sentence twice."""
    rows: List[dict] = []
    seen = set()
    for scope in (NETWORK, show_slug):
        for row in active_lessons(scope):
            key = str(row.get("lesson") or "").strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            rows.append(row)
    return rows


def lessons_for_prompt(show_slug: str) -> str:
    """The active instructions with their ids and scope, for the grading
    prompt, with how often each has been broken again."""
    rows = standing_lessons(show_slug)
    if not rows:
        return "(none yet — this is the first graded interview on this show)"
    return "\n".join(
        f"- [{r.get('id')}] ({'all shows' if r.get('show') == NETWORK else 'this show'}, "
        f"{r.get('category') or 'other'}"
        f"{', broken again ' + str(_relapses(r)) + 'x' if _relapses(r) else ''}) {r.get('lesson')}"
        for r in rows)


def _relapses(row: dict) -> int:
    try:
        return int(row.get("relapses") or 0)
    except (TypeError, ValueError):
        return 0


# Oct 8 2026. The loop could add a lesson and retire one, and it could say in
# prose that she had broken one again ("a direct relapse against the existing
# one-question rule"), but nothing happened next: the sentence sat in the same
# list in the same place, and Jason Fishman and Piper Martz both got a question
# asked twice under an instruction that says never to. A relapse is now
# counted on the lesson itself, the most-broken come first in the list, and
# the worst three are said again as the last thing in her prompt, which is
# what a voice model weighs most when it decides what to say next.
RELAPSE_RECAP_MAX = 3


def record_relapses(show_slug: str, items: List[Any]) -> int:
    """Count each standing instruction the grader says she broke again.
    Only active lessons in this show's reach are counted."""
    done = 0
    for item in items or []:
        lesson_id = str((item.get("id") if isinstance(item, dict) else item) or "").strip()
        if not lesson_id:
            continue
        try:
            rows = sb_select("show_lessons",
                             f"id=eq.{lesson_id}&status=eq.active"
                             f"&show=in.({show_slug},{NETWORK})&select=id,relapses")
            if not rows:
                continue
            sb_update("show_lessons", f"id=eq.{lesson_id}",
                      {"relapses": _relapses(rows[0]) + 1, "last_relapse_at": _now()})
            done += 1
        except Exception:  # noqa: BLE001 — never block an episode on this
            logger.exception("recording a relapse on %s failed (non-fatal)", lesson_id)
    return done


def relapse_recap(show_slug: str) -> str:
    """Empty since Oct 21 2026. The recap said the most-broken rules a
    second time at the end of the prompt; the three lessons it carried had
    relapse counts of 2, 4 and 3 and the faults persisted, because each was a
    fault the room can enforce and the model cannot reliably (one question
    per turn, no second sign-off, no re-asking). The room enforces them now;
    ``record_relapses`` still counts them for the grader and the weekly
    adoption, and this stays a function so callers need not change."""
    return ""


def lesson_cap(scope: str) -> int:
    return MAX_NETWORK_LESSONS if scope == NETWORK else MAX_SHOW_LESSONS


def active_lessons(show_slug: str) -> List[dict]:
    """One scope's active lessons: a show's own, or ``NETWORK``'s."""
    try:
        rows = sb_select("show_lessons",
                         f"show=eq.{show_slug}&status=eq.active"
                         f"&order=decided_at.desc&limit={lesson_cap(show_slug)}")
        return rows or []
    except Exception:  # noqa: BLE001 — never block an interview on this
        logger.exception("active lessons unavailable (non-fatal)")
        return []


def quotes_a_specimen(lesson: Any) -> bool:
    """True when a lesson carries a quoted line (``QUOTED_SPECIMEN_RE``)."""
    return bool(QUOTED_SPECIMEN_RE.search(str(lesson or "")))


def prompt_lessons(show_slug: str) -> List[dict]:
    """The lessons Mira carries into THIS interview: the show's own first,
    newest first, then the network's only while the show has fewer than
    ``PROMPT_LESSONS_MAX`` of its own; never more than five in all."""
    rows: List[dict] = []
    seen = set()
    for scope in (show_slug, NETWORK):
        for row in active_lessons(scope):
            key = str(row.get("lesson") or "").strip().lower()
            if not key or key in seen:
                continue
            if str(row.get("id") or "") in SUPERSEDED_BY_BRIEF:
                logger.info("lesson %s is governed by the brief now (%s); left out",
                            row.get("id"), SUPERSEDED_BY_BRIEF[str(row.get("id"))])
                continue
            if quotes_a_specimen(row.get("lesson")):
                logger.warning("lesson %s quotes a line and stays out of the "
                               "prompt; reword it to describe the habit",
                               row.get("id"))
                continue
            seen.add(key)
            rows.append(row)
            if len(rows) >= PROMPT_LESSONS_MAX:
                return rows
    return rows


def lessons_block(show_slug: str) -> str:
    """The block appended to Mira's system prompt. Empty when nothing has
    been promoted, so a fresh show reads exactly as it did before.

    Oct 21 2026: at most five lines (``PROMPT_LESSONS_MAX``), the show's own
    lessons first. They are standing notes, not corrections ranked by how
    often she broke them; the relapse ordering and the end-of-prompt recap
    are gone, because a rule broken three times is a room defect the
    scenario now enforces, not a prompt defect to repeat louder."""
    rows = prompt_lessons(show_slug)
    lines = "\n".join(f"- {r['lesson']}" for r in rows if r.get("lesson"))
    if not lines:
        return ""
    return (
        "\nWHAT THIS SHOW HAS TAUGHT YOU. Standing notes from your own past "
        "episodes on this show, reviewed and approved by your producer. They "
        "apply to this interview:\n"
        + lines + "\n"
    )


def improvement_summary(show_slug: str, interview_id: str) -> str:
    """The scorecard and what Mira changed about herself, for Patrick's email.

    Sept 15 2026: the retro had been running since Matt Davis and its output
    was only ever visible to someone who went looking in the database, so it
    moved next to the episode. Sept 21 2026: it no longer asks for anything.
    The lessons here are already in force; this is the record of a decision,
    and the triage page is where Patrick undoes one he disagrees with.
    """
    try:
        adopted = sb_select(
            "show_lessons",
            f"show=in.({show_slug},{NETWORK})&interview_id=eq.{interview_id}"
            f"&status=eq.active&order=created_at.desc&limit=8") or []
        proposed = sb_select(
            "show_lessons",
            f"show=in.({show_slug},{NETWORK})&interview_id=eq.{interview_id}"
            f"&status=eq.proposed&order=created_at.desc&limit=8") or []
        metrics = sb_select("episode_metrics",
                            f"interview_id=eq.{interview_id}&limit=1") or []
        grades = sb_select("episode_grades",
                           f"interview_id=eq.{interview_id}&limit=1") or []
    except Exception:  # noqa: BLE001
        logger.exception("improvement summary unavailable (non-fatal)")
        return ""
    proposed = adopted + proposed
    if not proposed and not metrics and not grades:
        return ""

    parts = ["<h3 style='margin:18px 0 6px'>What Mira took from this one</h3>"]
    if grades:
        g = grades[0]
        scores = " &middot; ".join(
            f"{label} {g[key]}" for label, key in (
                ("listening", "listening"), ("questions", "questions"),
                ("pacing", "pacing"), ("turn-taking", "turn_taking"),
                ("warmth", "warmth"))
            if g.get(key) is not None)
        overall = g.get("overall")
        parts.append(
            "<p style='margin:0 0 4px'><b>She graded this one "
            + (f"{overall} out of ten" if overall is not None else "ungraded")
            + ".</b>" + (f" {g['why']}" if g.get("why") else "") + "</p>")
        if scores:
            parts.append(f"<p style='color:#555;margin:0 0 8px'>{scores}</p>")
        worked = [str(w) for w in (g.get("worked") or []) if str(w).strip()]
        if worked:
            parts.append("<p style='color:#555;margin:0 0 8px'>Worked: "
                         + "; ".join(worked) + "</p>")
    if metrics:
        m = metrics[0]
        bits = []
        audio_rows = (
            ("overlap (s)", "overlap_sec", ""),
            ("overlap events", "overlap_events", ""),
            ("median turn gap (ms)", "turn_gap_ms_median", ""),
            ("her median turn (s)", "mira_turn_sec_median", ""),
            ("self-answered turns", "self_answered_turns", ""),
            ("echo openers", "echo_open_rate", "%"),
            ("label openers", "label_open_rate", "%"),
            ("bare questions", "bare_question_rate", "%"),
            ("one-line openers", "one_liner_rate", "%"),
            ("asked to hear the question again", "guest_repeat_requests", ""),
            ("guest words per answer", "guest_words_per_answer_median", ""),
        ) if m.get("metrics_basis") == "audio" else ()
        for label, key, suffix in audio_rows + (
                ("interruptions (transcript estimate)", "interruptions", ""),
                ("repeated questions", "repeated_questions", ""),
                ("her share of the talking", "host_talk_share", "%"),
                ("questions asked", "questions", "")):
            value = m.get(key)
            if value is None and isinstance(m.get("notes"), dict):
                # Measured, but not a column: post_interview keeps it under
                # notes.audio.
                audio = m["notes"].get("audio")
                value = (audio.get(key) if isinstance(audio, dict) else None) \
                    if m["notes"].get(key) is None else m["notes"].get(key)
            if value is None:
                continue
            if suffix == "%":
                value = f"{round(float(value) * 100)}"
            bits.append(f"{label}: {value}{suffix}")
        if bits:
            parts.append("<p style='color:#555'>" + " &middot; ".join(bits) + "</p>")
    if proposed:
        live = [r for r in proposed if r.get("status") == "active"]
        parts.append(
            "<p>These are now standing instructions for every later interview "
            "on this show. If one of them is wrong, remove it on the triage page "
            "and she stops carrying it:</p><ul>"
            if live else
            "<p>Proposed from this tape. The weekly pass adopts at most six "
            "over the week's rooms, with the audio numbers in front of it; "
            "you can promote or drop any of them on the review page now:</p><ul>")
        for row in proposed:
            lesson = (row.get("lesson") or "").strip()
            why = (row.get("evidence") or "").strip()
            mark = "" if row.get("status") == "active" else " <i>(proposed)</i>"
            scope = (" <i>(every show)</i>" if row.get("show") == NETWORK
                     and row.get("status") == "active" else "")
            parts.append(f"<li>{lesson}{mark}{scope}"
                         + (f"<br><span style='color:#777;font-size:90%'>{why}</span>"
                            if why else "")
                         + "</li>")
        parts.append("</ul>")
    else:
        # Oct 22 2026: this used to say "Nothing to change from this one, which
        # is the right answer for a clean interview" under a 4.0. Under the
        # weekly pass an empty list only means nothing new was proposed.
        parts.append("<p style='color:#555'>No new lessons proposed from this "
                     "tape.</p>")
    return "".join(parts)
