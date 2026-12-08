"""Spoken-text gate: what the TTS engine SPOKE must be the script we SENT.

Tesla Shorts Time Ep605 (2026-09-14) opened with forty-five seconds of
Grok TTS reading its own text-normalizer's reasoning aloud — "One thing,
the input has line breaks, preserve them. The text ends abruptly ...
Rules. Do not convert at sign in code ... So the output should be the
entire text unchanged" — in place of the hook, the identity line and
the first two sentences. The saved ``_tts.txt`` was clean; the defect
was injected server-side, between our request and the audio. Every
check the pipeline ran on that episode passed: the tag-leak detector
looks for a fixed registry of tag WORDS, the opt-in transcription
validator (off everywhere) scores the WHOLE episode (the leak replaced
~50 of 1,083 words, so it would have read ~0.9 and passed), and nothing
compared the opening of the audio with the opening of the script. The
episode shipped to RSS, both YouTube Shorts (the hook-first Short IS
the leaked passage), the Apple video feed and Nerra Daily Ep025.

This module is the structural check that was missing. It is
deterministic (``difflib`` only, no model call, no network) and it
reads the Whisper transcript the pipeline already produces for every
episode, so it costs nothing per episode.

Two measures, either one fails the gate:

* ``opening_match`` — the share of the first ``opening_words`` spoken
  words that are found, in order, inside the script's opening. A leak
  of the Ep605 shape scores ~0.1; every healthy English episode since
  June 2026 scores >= 0.5 (calibrated on 1,137 committed pairs).
* ``longest_unmatched_run`` — after aligning the whole transcript
  against the whole script, the longest run of spoken words that the
  script does not contain (single matched words such as "the" do not
  break a run). Ep605's leak measures 61; the legitimate maximum since
  June is 22 (benchmark numbers Whisper writes as digits), so the
  threshold of 40 has roughly 2x margin on both sides.

A third measure catches the opposite failure, audio that STOPS early:

* ``script_coverage`` — the share of script words the aligned transcript
  speaks. Peptides Weekly Ep008 (2026-11-05) derailed at a bracketed
  chemical name ("sodium N-[8-(2-hydroxybenzoyl) amino caprylate"),
  re-read its own opening for a few seconds and stopped: the last ~40% of
  the script, the sign-off and the AI disclosure never reached the audio.
  Its opening matched (0.93) and nothing foreign was spoken (run 19), so
  both measures above passed. It scored 0.564; the lowest healthy English
  episode since June scored 0.749 (n=2,016), so the floor of 0.65 has
  ~0.1 margin on both sides. French dubs reach 0.65 legitimately, so the
  floor is applied only where a caller passes it (the English master).

Two Whisper artifacts are filtered BEFORE scoring, because a Whisper
failure must never block an episode:

* a segment whose word rate is implausible for speech (Models & Agents
  Ep140 carried 70 words inside a 2.3 s segment — a hallucination over
  a stretch Whisper could not decode; the audio was fine);
* a repetition loop (Modern Investing Ep162's transcript wrote
  "S&P-S&P-S&P-…" forty times at a segment boundary where the audio
  says "the S&P 500 closed at"; collapsed to one copy).

Russian-language shows run the gate in SHADOW mode: Whisper transcribes
Привет, Русский!'s English halves as Cyrillic sound-alikes and sometimes
translates Финансы Просто into English, so the measures are not
trustworthy there yet. The runner records the numbers and warns; it
never blocks on them.
"""

from __future__ import annotations

import difflib
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

# Thresholds — calibrated 2026-09-14 on every committed English episode
# since 2026-06-01 (n=1,137). See ``scripts/audit_spoken_text.py`` to
# re-run the calibration before moving any of them.
DEFAULT_OPENING_WORDS = 30
DEFAULT_MIN_OPENING_MATCH = 0.5
DEFAULT_MAX_UNMATCHED_RUN = 40
# Truncation floor (Nov 5 2026, Peptides Weekly Ep008): the share of the
# script the aligned transcript speaks. Calibrated on the English master
# only; the dub gate does not pass it.
DEFAULT_MIN_SCRIPT_COVERAGE = 0.65
# A single matched word inside a foreign passage ("hello", "the") does
# not end the passage. Two consecutive matched words do.
UNMATCHED_RUN_BRIDGE = 1
# Whisper hallucination filter: real speech on this network runs
# 2-3.5 words/s; the Ep140 artifact ran 30 words/s.
MAX_WORDS_PER_SECOND = 6.0
# Repetition-loop filter: an n-gram (n <= 3) repeated more than this
# many times back to back is collapsed to one copy before scoring.
MAX_LOOP_REPEATS = 3
# Order-free confirmation (Dec 5 2026, Omni View North America Ep068): a
# word the in-order alignment leaves unmatched still counts as the
# script's when it sits in a phrase of this many words the other side
# says (counted, so a re-read passage is still caught). Four words: long
# enough that a leaked sentence does not borrow the script's phrases.
CONFIRM_NGRAM = 4

GATE_MODES = ("enforce", "shadow", "off")

#: Transcript languages the thresholds are calibrated for (Oct 11 2026).
#: French joined English after the dub shadow readout: 1 failure in 101
#: tracks over Sep 22 – Oct 11, a figure-dense passage Whisper wrote as
#: digits while the script spelled the numbers out. Russian stays in shadow
#: (3 of 65 failed the opening on Whisper's Cyrillic spellings of the English
#: show names) and Chinese is uncalibrated (the matcher splits on spaces).
CALIBRATED_LANGUAGES = ("en", "fr")

_TAG_RE = re.compile(r"<[^>]+>|\[[^\]]+\]")
_NON_WORD_RE = re.compile(r"[^\w\s']", flags=re.UNICODE)
_APOSTROPHES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u02bc": "'"})


def normalize_words(text: str) -> List[str]:
    """Lower-case word tokens with speech tags and punctuation removed.

    Both sides of every comparison go through this, so casing,
    punctuation and the ``<fast>`` / ``[pause]`` tags never count as
    differences. Digits are kept: the script spells most numbers out
    and Whisper writes digits, which produces SHORT mismatches the
    thresholds tolerate.
    """
    if not text:
        return []
    text = _TAG_RE.sub(" ", text.lower())
    # Dec 8 2026: one apostrophe. Scripts carry the typographic ’ and
    # Whisper writes ', so "didn’t" split into "didn t" against "didn't" —
    # every contraction counted as a mismatch (Fascinating Frontiers Ep112
    # failed on it alone).
    text = text.translate(_APOSTROPHES)
    text = _NON_WORD_RE.sub(" ", text)
    return text.split()


def filter_segments(segments: Iterable[dict],
                    max_words_per_second: float = MAX_WORDS_PER_SECOND,
                    ) -> Tuple[List[str], int]:
    """Return the transcript's words with hallucinated segments dropped.

    A segment is dropped when its word rate exceeds
    ``max_words_per_second`` — impossible for speech, characteristic of
    Whisper emitting text over audio it could not decode. Returns
    ``(words, dropped_count)``.
    """
    words: List[str] = []
    dropped = 0
    for seg in segments:
        seg_words = normalize_words(str(seg.get("text", "")))
        if not seg_words:
            continue
        try:
            span = float(seg.get("end", 0.0)) - float(seg.get("start", 0.0))
        except (TypeError, ValueError):
            span = 0.0
        if span > 0 and len(seg_words) / span > max_words_per_second:
            dropped += 1
            continue
        words.extend(seg_words)
    return words, dropped


def collapse_loops(words: Sequence[str],
                   max_repeats: int = MAX_LOOP_REPEATS,
                   ) -> Tuple[List[str], int]:
    """Collapse back-to-back repetition of 1-3 word n-grams.

    ``s p s p s p s p …`` (Whisper's rendering of its own "S&P-S&P-…"
    loop) becomes ``s p``. Returns ``(words, loops_collapsed)`` where the
    count is the number of loops found, not the words removed. No
    script on the network legitimately repeats a phrase more than
    ``max_repeats`` times in a row.
    """
    out: List[str] = list(words)
    collapsed = 0
    for n in (1, 2, 3):
        i = 0
        result: List[str] = []
        while i < len(out):
            gram = out[i:i + n]
            if len(gram) < n:
                result.extend(gram)
                break
            repeats = 1
            j = i + n
            while out[j:j + n] == gram:
                repeats += 1
                j += n
            if repeats > max_repeats:
                result.extend(gram)
                collapsed += 1
                i = j
            else:
                result.append(out[i])
                i += 1
        out = result
    return out, collapsed


def opening_match(script_words: Sequence[str], spoken_words: Sequence[str],
                  opening_words: int = DEFAULT_OPENING_WORDS) -> float:
    """Share of the first ``opening_words`` spoken words found, in order,
    in the script's opening (the first ``1.5 * opening_words`` script
    words, so a slightly slower Whisper start still aligns)."""
    spoken = list(spoken_words[:opening_words])
    if not spoken:
        return 0.0
    script = list(script_words[:int(opening_words * 1.5)])
    matcher = difflib.SequenceMatcher(None, script, spoken, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return round(matched / len(spoken), 3)


def ngram_cover(words: Sequence[str], reference: Sequence[str],
                n: int = CONFIRM_NGRAM, *,
                words_used: Optional[Sequence[bool]] = None,
                reference_used: Optional[Sequence[bool]] = None) -> List[bool]:
    """Which of ``words`` sit inside an ``n``-word phrase ``reference`` says.

    Order-free, and COUNTED: a phrase the reference says once covers one
    occurrence. ``words_used`` / ``reference_used`` mark words the in-order
    alignment already paired; a phrase touching one of them is neither
    looked for nor offered, so one script passage can never vouch for two
    spoken readings (a closing spoken twice, MAB Ep075, still measures as
    a foreign passage).

    This is the confirmation behind the in-order alignment (Dec 5 2026,
    Omni View North America Ep068): ``difflib`` aligns greedily, longest
    block first, and when a script tells one passage twice the
    transcript's first telling can be paired with the script's SECOND.
    Everything between the two tellings then reads as unspoken on one side
    and foreign on the other: 230-323 "foreign" words and coverage
    0.67-0.72 on a correct read, on both synthesis attempts, and the
    episode was blocked.
    """
    from collections import Counter

    w = list(words)
    ref = list(reference)
    covered = [False] * len(w)
    if n <= 0 or len(w) < n or len(ref) < n:
        return covered
    wu = list(words_used) if words_used is not None else [False] * len(w)
    ru = list(reference_used) if reference_used is not None else [False] * len(ref)
    avail = Counter(
        tuple(ref[i:i + n]) for i in range(len(ref) - n + 1)
        if not any(ru[i:i + n])
    )
    for i in range(len(w) - n + 1):
        if any(wu[i:i + n]):
            continue
        gram = tuple(w[i:i + n])
        if avail[gram] > 0:
            avail[gram] -= 1
            for k in range(i, i + n):
                covered[k] = True
    return covered


def _aligned_flags(a: Sequence[str], b: Sequence[str]) -> Tuple[List[bool], List[bool]]:
    """Per-word "matched in order" flags for ``a`` and ``b`` (difflib)."""
    fa = [False] * len(a)
    fb = [False] * len(b)
    matcher = difflib.SequenceMatcher(None, list(a), list(b), autojunk=False)
    for block in matcher.get_matching_blocks():
        for k in range(block.size):
            fa[block.a + k] = True
            fb[block.b + k] = True
    return fa, fb


def script_coverage(script_words: Sequence[str],
                    spoken_words: Sequence[str]) -> float:
    """Share of the script's words that the transcript speaks.

    A word counts when the in-order alignment matches it OR it sits in a
    phrase the transcript says (``ngram_cover``), so a misalignment on a
    script that repeats itself never reads as audio that stopped early.
    Audio that really stops early (Peptides Ep008) never says the missing
    phrases, so it reads exactly as before.
    """
    a = list(script_words)
    if not a:
        return 0.0
    aligned, aligned_spoken = _aligned_flags(a, spoken_words)
    phrased = ngram_cover(a, spoken_words, words_used=aligned,
                          reference_used=aligned_spoken)
    matched = sum(1 for x, y in zip(aligned, phrased) if x or y)
    return round(matched / len(a), 3)


def longest_unmatched_run(script_words: Sequence[str],
                          spoken_words: Sequence[str],
                          bridge: int = UNMATCHED_RUN_BRIDGE,
                          ) -> Tuple[int, str, float]:
    """Longest run of spoken words the script does not contain.

    Returns ``(run_length, snippet, position)`` where ``position`` is
    the run's start as a fraction of the transcript (0.0 = the opening).
    A matched stretch of at most ``bridge`` words inside a run does not
    end it.

    A spoken word is "contained" when the in-order alignment matches it
    or it sits in a phrase the script says (``ngram_cover``, counted). A
    leak of the Ep605 shape says no phrase of the script, so it measures
    exactly as before; a correct read of a script that tells a passage
    twice no longer measures as hundreds of foreign words.
    """
    a = list(script_words)
    b = list(spoken_words)
    if not b:
        return 0, "", 0.0
    aligned_script, aligned = _aligned_flags(a, b)
    phrased = ngram_cover(b, a, words_used=aligned, reference_used=aligned_script)
    matched = [x or y for x, y in zip(aligned, phrased)]
    best = 0
    best_start = 0
    cur = 0
    cur_start: Optional[int] = None
    j = 0
    while j < len(b):
        k = j
        while k < len(b) and matched[k] == matched[j]:
            k += 1
        if matched[j]:
            if (k - j) <= bridge and cur > 0:
                cur += k - j
            else:
                if cur > best:
                    best, best_start = cur, cur_start or 0
                cur, cur_start = 0, None
        else:
            if cur_start is None:
                cur_start = j
            cur += k - j
        j = k
    if cur > best:
        best, best_start = cur, cur_start or 0
    snippet = " ".join(b[best_start:best_start + 14])
    return best, snippet, round(best_start / len(b), 3)


@dataclass(frozen=True)
class SpokenTextReport:
    """Result of one gate evaluation. ``passed`` is the verdict; the
    numbers are recorded as per-episode metrics either way."""

    passed: bool
    reasons: Tuple[str, ...]
    opening_match: float
    longest_unmatched_run: int
    unmatched_snippet: str
    unmatched_position: float
    script_words: int
    spoken_words: int
    segments_dropped: int
    loops_collapsed: int
    script_coverage: float = 1.0
    thresholds: dict = field(default_factory=dict)

    def summary(self) -> str:
        verdict = "PASS" if self.passed else "FAIL"
        parts = [
            f"spoken-text gate {verdict}",
            f"opening_match={self.opening_match:.2f}",
            f"longest_unmatched_run={self.longest_unmatched_run}",
            f"script_coverage={self.script_coverage:.2f}",
        ]
        if self.reasons:
            parts.append("reasons=" + ",".join(self.reasons))
        if self.longest_unmatched_run:
            parts.append(
                f"at {self.unmatched_position:.0%}: {self.unmatched_snippet!r}"
            )
        if self.segments_dropped or self.loops_collapsed:
            parts.append(
                f"whisper_artifacts(dropped_segments={self.segments_dropped},"
                f" loops={self.loops_collapsed})"
            )
        return " ".join(parts)


def check_spoken_text(
    script_text: str,
    *,
    segments: Optional[Iterable[dict]] = None,
    transcript_text: Optional[str] = None,
    opening_words: int = DEFAULT_OPENING_WORDS,
    min_opening_match: float = DEFAULT_MIN_OPENING_MATCH,
    max_unmatched_run: int = DEFAULT_MAX_UNMATCHED_RUN,
    min_script_coverage: Optional[float] = None,
) -> SpokenTextReport:
    """Compare what was spoken (``segments`` from the Whisper JSON, or a
    plain ``transcript_text``) with the ``script_text`` sent to TTS.

    Prefer ``segments``: only they carry the timings the hallucination
    filter needs. ``transcript_text`` is the fallback for callers that
    only have the ``.txt`` file. ``min_script_coverage`` (None = not
    enforced) fails audio that stops before the script does.
    """
    script_words = normalize_words(script_text)
    if segments is not None:
        spoken, dropped = filter_segments(segments)
    else:
        spoken, dropped = normalize_words(transcript_text or ""), 0
    spoken, loops = collapse_loops(spoken)

    reasons: List[str] = []
    if not script_words:
        reasons.append("empty_script")
    if not spoken:
        reasons.append("empty_transcript")

    opening = opening_match(script_words, spoken, opening_words) if spoken else 0.0
    run, snippet, position = longest_unmatched_run(script_words, spoken)
    coverage = script_coverage(script_words, spoken) if spoken else 0.0

    if spoken and script_words:
        if opening < min_opening_match:
            reasons.append("opening_mismatch")
        if run >= max_unmatched_run:
            reasons.append("foreign_passage")
        if min_script_coverage is not None and coverage < min_script_coverage:
            reasons.append("script_not_spoken")

    return SpokenTextReport(
        passed=not reasons,
        reasons=tuple(reasons),
        opening_match=opening,
        longest_unmatched_run=run,
        unmatched_snippet=snippet,
        unmatched_position=position,
        script_words=len(script_words),
        spoken_words=len(spoken),
        segments_dropped=dropped,
        loops_collapsed=loops,
        script_coverage=coverage,
        thresholds={
            "opening_words": opening_words,
            "min_opening_match": min_opening_match,
            "max_unmatched_run": max_unmatched_run,
            "min_script_coverage": min_script_coverage,
        },
    )


def load_segments(json_path: Path) -> Optional[List[dict]]:
    """Segments from a committed ``*_transcript.json`` (None if unreadable)."""
    try:
        data = json.loads(Path(json_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.debug("spoken-text gate: cannot read %s: %s", json_path, exc)
        return None
    segs = data.get("segments") if isinstance(data, dict) else None
    return segs if isinstance(segs, list) else None


def check_transcript_files(script_text: str, json_path: Path,
                           txt_path: Optional[Path] = None, **thresholds,
                           ) -> SpokenTextReport:
    """Convenience for the runner and the audit script: JSON segments
    when present, the plain transcript otherwise."""
    segments = load_segments(json_path)
    if segments is not None:
        return check_spoken_text(script_text, segments=segments, **thresholds)
    text = ""
    if txt_path is not None:
        try:
            text = Path(txt_path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
    return check_spoken_text(script_text, transcript_text=text, **thresholds)


def resolve_gate_mode(configured: str, transcript_language: str) -> str:
    """The mode the runner actually applies.

    ``enforce`` downgrades to ``shadow`` for any transcript language other
    than English: the measures are not calibrated there (see the module
    docstring), and a gate that blocks on its own instrument's noise
    would cost a Russian show its episode. ``off`` and ``shadow`` pass
    through unchanged; an unknown value is treated as ``shadow`` so a
    YAML typo can neither disable nor weaponize the gate.
    """
    mode = (configured or "").strip().lower()
    if mode not in GATE_MODES:
        logger.warning(
            "spoken_text_gate: unknown mode %r — running in shadow", configured,
        )
        mode = "shadow"
    if mode == "enforce" and (transcript_language or "en").lower() not in CALIBRATED_LANGUAGES:
        logger.info(
            "spoken_text_gate: transcript language %r is not calibrated — "
            "enforce downgraded to shadow", transcript_language,
        )
        mode = "shadow"
    return mode
