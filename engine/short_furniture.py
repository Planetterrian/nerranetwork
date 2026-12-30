"""The hook Short skips the episode's map (Oct 30 2026).

Since Oct 20 every English episode opens: hook, identity line ("This is
<Show>, episode N."), then THE MAP — one sentence listing the stories that
follow ("Intel's new process node, Japan's self-driving filing, ... then
first principles"). The hook Short is a clip of the episode's opening
(``engine.shorts_selector.hook_first_windows``), so from Oct 20 the Short
told its hook, named the show, then read a list of OTHER stories before it
got back to the one it opened on. Measured at age 5 days on every Short
published Oct 5-29 (stored snapshots): average view duration EN 16.0 ->
13.5 s, FR 16 -> 13, RU 19 -> 17; average view percentage EN 46.5 -> 41.7.

This module finds the map in the committed script, locates it in the
Whisper words, and splices it out of the Short's SOURCE (the final mix and
a matching transcript), so captions, fact cards, sentence-snapped cuts and
the clip all read one consistent timeline. The episode itself, its feed
audio and its long-form video are untouched: this is a render of the
Short, not a change to what the episode says.

Nothing here raises into a render: every failure returns ``None`` and the
Short renders from the unspliced source, exactly as before.

Nov 1 2026: the dubbed hook Shorts (@NerraRU ``engine.ru_dub``, @NerraFR
``engine.lang_dub``) skip the translated map the same way (see "Dub hook
Shorts" below): the translation keeps the English script's lines one for
one, so the dub's map is the dub line at the English map's position, found
in the dub's own Whisper words by its letters.
"""

from __future__ import annotations

import copy
import logging
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

#: The map must start this early in the episode to be the opening's map.
MAP_START_MAX_S = 30.0
#: A cut shorter than this is not worth a splice; longer is not a map.
CUT_MIN_S = 1.0
CUT_MAX_S = 20.0
#: Fade on each side of the splice (the music bed runs under the voice).
SPLICE_FADE_S = 0.03

#: A short follow-on line that finishes the map ("Then first principles.").
_TAIL_RE = re.compile(r"^\W*(?:then|and then|plus|and)\b", re.IGNORECASE)
_TAIL_MAX_WORDS = 8
#: A map is one sentence; a longer line is a story. Nov 29 2026: 60, because
#: Omni View's maps ran 38-51 words (9 of 10 list six or more stories) and
#: every one of them stayed in the Short; ``CUT_MAX_S`` still refuses a cut
#: longer than 20 s, so a story-length line is never spliced out.
MAP_MAX_WORDS = 60
#: Nov 29 2026: sequencing words the episodes' maps use that the chapter
#: test (``engine.chapters._MAP_CUE_RE``) does not list. They count only for
#: the line right after the identity line (``map_line_range``), where a
#: sentence that lists what comes next is the map; the chapter code keeps its
#: own narrower test. 27 of the 100 latest maps on ten EN video shows were
#: missed (Tesla Ep672 "... come after", FF Ep264 "... are next", Beginners
#: Ep236/239/241 "Up next", "Still ahead", "are the later stops"), so those
#: hook Shorts read a list of other stories before their own. Dec 28 2026:
#: "sit next", "sit just behind it", "sits beside". Dec 30 2026: "Next, ..."
#: opens the maps of the shows that read their finished stories.
_POSITION_MAP_CUE_RE = re.compile(
    r"^\W*next,|\b(?:comes? after|(?:are|is|comes?) up next|up next|(?:are|is) next"
    r"|still ahead|ahead (?:are|is|comes?)|later stops?|later on"
    r"|sits? (?:just )?(?:next|beside|behind|ahead of|with))\b",
    re.IGNORECASE)
#: Dec 1 2026: a list that names one of the shows' own SECTIONS is a map in
#: the opening position, cue word or not ("Kimbal Musk on Tesla and SpaceX
#: as one company, Tesla's Powercore for data centers, and First
#: Principles."). Needs two list commas. Measured on the Nov 10 - Dec 1
#: scripts: 13 more maps found (Tesla, FF, MAB, Planetterrian, SpaceX), and
#: on the Oct 1-19 opening lines plus every FPD/UC script one hit, itself a
#: map ("After those design choices, a First Principles Spotlight ...").
_SECTION_MAP_RE = re.compile(
    r"\b(?:deep dive|cosmic spotlight|spotlight|first principles|counterpoint"
    r"|the thread|the calendar|week in review|also today|quick bits?)\b",
    re.IGNORECASE)
#: Modern Investing speaks its financial disclaimer between the identity line
#: and the map; the map is then the line after it.
_DISCLAIMER_RE = re.compile(
    r"\b(?:not (?:a )?licensed financial advis|isn't financial advice"
    r"|is not financial advice|education and entertainment)\b",
    re.IGNORECASE)
#: Dec 21 2026: a map that runs past one sentence goes on with a sequencing
#: opener ("Then the ranking ...", "Later, ...", "After that, ..."). A
#: narrative show's first story paragraph does not: its cue words sit inside
#: a later sentence ("Local people and later government agencies", "the
#: chemical herbicides then flowing into rivers"), and three FPD/UC hook
#: Shorts (FPD Ep192, UC Ep203, Ep207) had that paragraph spliced out as a
#: map. When a later sentence opens any other way, only the first sentence
#: is read for the map's cue.
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")
_MAP_SENTENCE_OPENER_RE = re.compile(
    r"^\W*(?:then|and then|plus|later|after (?:that|this)|after\b|still ahead"
    r"|from (?:there|here|that)|next|finally|and)\b",
    re.IGNORECASE)
_ATTRIBUTION_RE = re.compile(
    r"\b(?:according to|reports?|reported|said|says|told|announced|wrote)\b",
    re.IGNORECASE)


def is_map_line(line: str, *, opening: bool = False) -> bool:
    """A sentence that lists what comes next.

    ``engine.chapters._looks_like_map``'s test (a sequencing word — "then",
    "follow", "come next", "from there" — and a list comma) without its
    no-digit rule, because a map names models ("Telesat books Falcon 9s",
    "new M6 Macs"); and never a line that attributes a fact or opens as a
    continuation. Measured: 136 of the 173 maps in the Oct 20-30 scripts,
    and 0 of the 368 lines in the same place in the Oct 1-19 scripts,
    written before maps existed (one, "... says ...", is excluded by the
    attribution rule).

    ``opening=True`` is the line right after the identity line (Nov 29
    2026): there the sequencing words of ``_POSITION_MAP_CUE_RE`` count too.
    Measured: 88 of the latest 100 maps on ten EN video shows found (75
    before), and 0 of 413 opening lines in the Oct 1-19 scripts and the
    no-map narrative scripts since Nov 13.
    """
    from engine import story_breaks as sb
    from engine.chapters import _MAP_CUE_RE

    text = (line or "").strip()
    if not text or len(text.split()) > MAP_MAX_WORDS or text.count(",") < 1:
        return False
    if _ATTRIBUTION_RE.search(text):
        return False
    # "Still ahead, ..." opens like a continuation ("still") but is a map.
    if sb.opens_as_continuation(text) and not (
            opening and re.match(r"^\W*still ahead\b", text, re.IGNORECASE)):
        return False
    sentences = _SENTENCE_SPLIT_RE.split(text)
    if len(sentences) > 1 and not all(
            _MAP_SENTENCE_OPENER_RE.match(x) for x in sentences[1:]):
        text = sentences[0]
        if text.count(",") < 1:
            return False
    if opening and _POSITION_MAP_CUE_RE.search(text):
        return True
    if opening and text.count(",") >= 2 and _SECTION_MAP_RE.search(text):
        return True
    return bool(_MAP_CUE_RE.search(text))


def map_position(script: str) -> Optional[int]:
    """The ``script_lines`` index where an opening's map would be: the line
    after the identity line, past a spoken disclaimer. ``None`` without an
    identity line, or when nothing follows that line."""
    from engine import story_breaks as sb

    lines = sb.script_lines(script)
    ident = next((i for i, ln in enumerate(lines[:sb.IDENTITY_SEARCH_LINES])
                  if sb._IDENTITY_RE.search(ln)), None)
    if ident is None or ident + 2 >= len(lines):
        return None
    first = ident + 1
    if _DISCLAIMER_RE.search(lines[first]) and first + 2 < len(lines):
        first += 1
    return first


def map_line_range(script: str) -> Optional[Tuple[int, int]]:
    """``(first, after)`` line indices of the map in ``script_lines``.

    The map is the line right after the identity line when it reads as a
    list of what comes next (:func:`is_map_line`,
    :func:`engine.long_form_cards.lists_the_stories`), plus any short
    "Then ..." line that finishes it. ``None`` for a script without one
    (every episode before Oct 20, and any that wrote its lead there).

    Dec 28 2026: a line after the map that reads like one is the story. Of
    868 maps since Oct 20 the search ran on into the next line five times,
    and four of those were the lead's own first lines, cut out of the Short
    ("Ethan Mollick asked Claude ... to invent a new game or toy and then
    actually build it", Beginners Ep271).
    """
    from engine import story_breaks as sb
    from engine.long_form_cards import lists_the_stories

    lines = sb.script_lines(script)
    first = map_position(script)
    if first is None or not (is_map_line(lines[first], opening=True)
                             or lists_the_stories(lines, first)):
        return None
    after = first + 1
    while after < len(lines) - 1 and _TAIL_RE.search(lines[after]) \
            and len(lines[after].split()) <= _TAIL_MAX_WORDS \
            and not re.search(r"\d", lines[after]):
        after += 1
    return first, after


def map_cut(script: str, transcript: dict,
            rng: Optional[Tuple[int, int]] = None) -> Optional[Tuple[float, float]]:
    """``(cut_from, cut_to)`` on the voice timeline, or ``None``.

    *rng* is the map's line range when the caller found it itself (the
    "Coming up" card); by default :func:`map_line_range` finds it.

    Each edge is the midpoint of the pause before a line: the pause before
    the map and the pause before the first story, so the splice keeps one
    natural sentence gap.
    """
    try:
        from engine import story_breaks as sb

        rng = rng or map_line_range(script)
        if rng is None:
            return None
        first, after = rng
        anchors, unmatched = sb.boundary_anchors(script, [first], transcript)
        if unmatched or len(anchors) != 1:
            return None
        prev_a, start_a = anchors[0]
        end = _line_start_after(script, transcript, first, after, start_a)
        if end is None:
            return None
        cut_from, cut_to = _edges_in_the_pauses((prev_a, start_a), end)
        if start_a > MAP_START_MAX_S or not (CUT_MIN_S <= cut_to - cut_from <= CUT_MAX_S):
            return None
        return round(cut_from, 3), round(cut_to, 3)
    except Exception as exc:  # noqa: BLE001 — never block a render
        logger.warning("Short map cut skipped: %s", exc)
        return None


#: An edge sits no further than this from the word it follows or precedes. A
#: gap longer than twice it is not a pause: Whisper wrote no words over some
#: speech, and the middle of the hole cut the first 3.5 s of a story away
#: (Omni View Ep264, Dec 12 2026).
_EDGE_MAX_S = 0.75
#: How many words an edge may move to stand where a sentence starts.
_EDGE_SNAP_WORDS = 2
#: A word that closes a sentence; never "U.S." or an initial.
_CLOSING_WORD_RE = re.compile(r"[^\W\d_]{3,}[.!?…][\"'”’)]*$")


def _edges_in_the_pauses(before: Tuple[float, float],
                         after: Tuple[float, float]) -> Tuple[float, float]:
    """``(cut_from, cut_to)`` from the ``(previous word's end, next word's
    start)`` around each edge: the middle of each pause, so the splice keeps
    one natural sentence gap."""
    (prev_a, start_a), (prev_b, start_b) = before, after
    return (start_a - min((start_a - prev_a) / 2.0, _EDGE_MAX_S),
            prev_b + min((start_b - prev_b) / 2.0, _EDGE_MAX_S))


def _at_a_sentence(words: List[dict], anchor: Tuple[float, float],
                   line: str) -> Tuple[float, float]:
    """*anchor*, the start of *line*, moved to the sentence start within two
    words of it when the word it stands on is not the line's own first word.

    The line matcher counts letters, and a story that opens on a number
    ("The seventeen-story Ship" heard as "The 17th story ship") put its start
    one word early: the hook Short of three episodes in a month kept the
    map's last word, "dive." or "follow.", before its story."""
    at = next((i for i, w in enumerate(words)
               if float(w.get("start", 0.0)) >= anchor[1] - 0.001), None)
    if at is None:
        return anchor
    heard = dub_norm(words[at].get("word", ""))
    written = dub_norm((line.split() or [""])[0])
    if (str(words[at - 1].get("word", "")).strip().endswith((".", "!", "?"))
            or SequenceMatcher(None, heard, written, autojunk=False).ratio() >= 0.6):
        return anchor
    for step in range(1, _EDGE_SNAP_WORDS + 1):
        for i in (at + step, at - step):
            if 0 < i < len(words) and _CLOSING_WORD_RE.search(
                    str(words[i - 1].get("word", "")).strip()):
                return float(words[i - 1].get("end", 0.0)), float(words[i].get("start", 0.0))
    return anchor


def _line_start_after(script, transcript, first, after, map_start):
    """``(prev_word_end, start)`` of the line after the map.

    Its own opening when the matcher finds it; otherwise the first word
    after the map's last sentence end in the Whisper words (one sentence
    end per map line), because a story can open on a name Whisper spells
    its own way ("CNews") while the map's full stop is still there.
    """
    from engine import story_breaks as sb

    words = [w for seg in transcript.get("segments") or [] for w in seg.get("words") or []]
    anchors, unmatched = sb.boundary_anchors(script, [first, after], transcript)
    if not unmatched and len(anchors) == 2:
        return _at_a_sentence(words, anchors[1], sb.script_lines(script)[after])
    need = after - first
    for i, w in enumerate(words):
        if float(w.get("start", 0.0)) < map_start - 0.01:
            continue
        if str(w.get("word", "")).strip().endswith((".", "!", "?")):
            need -= 1
            if need == 0:
                if i + 1 >= len(words):
                    return None
                return float(w.get("end", 0.0)), float(words[i + 1].get("start", 0.0))
    return None


def splice_transcript(transcript: dict, cut_from: float, cut_to: float) -> dict:
    """The transcript with ``[cut_from, cut_to)`` removed and later times
    moved earlier by the cut, words and segments alike."""
    gap = cut_to - cut_from

    def _t(x: float) -> float:
        return x - gap if x >= cut_to else x

    out = copy.deepcopy(transcript)
    segments: List[dict] = []
    for seg in out.get("segments") or []:
        words = seg.get("words") or []
        kept = [w for w in words
                if not (cut_from <= float(w.get("start", 0.0)) < cut_to)]
        if words and not kept:
            continue
        if not words:
            s, e = float(seg.get("start", 0.0)), float(seg.get("end", 0.0))
            if cut_from <= s < cut_to:
                continue
            seg["start"], seg["end"] = _t(s), _t(e)
            segments.append(seg)
            continue
        for w in kept:
            w["start"] = round(_t(float(w.get("start", 0.0))), 3)
            w["end"] = round(_t(float(w.get("end", 0.0))), 3)
        seg["words"] = kept
        seg["start"] = kept[0]["start"]
        seg["end"] = kept[-1]["end"]
        if len(kept) != len(words):
            seg["text"] = "".join(str(w.get("word", "")) for w in kept)
        segments.append(seg)
    out["segments"] = segments
    return out


def splice_audio_cmd(src: Path, dst: Path, cut_from: float, cut_to: float,
                     *, fade: float = SPLICE_FADE_S) -> List[str]:
    """ffmpeg command: *src* without ``[cut_from, cut_to)``, short fades at
    the join, lossless out (the Short render encodes once)."""
    a_end = max(0.0, cut_from)
    graph = (
        f"[0:a]atrim=0:{a_end:.3f},asetpts=PTS-STARTPTS,"
        f"afade=t=out:st={max(0.0, a_end - fade):.3f}:d={fade:.3f}[a];"
        f"[0:a]atrim=start={cut_to:.3f},asetpts=PTS-STARTPTS,"
        f"afade=t=in:st=0:d={fade:.3f}[b];"
        f"[a][b]concat=n=2:v=0:a=1[out]"
    )
    return ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
            "-filter_complex", graph, "-map", "[out]", "-c:a", "flac", str(dst)]


def script_for_transcript(transcript_path: Path) -> Optional[Path]:
    """The committed spoken script beside a ``*_transcript.json``."""
    name = transcript_path.name
    if not name.endswith("_transcript.json"):
        return None
    path = transcript_path.with_name(name[: -len("_transcript.json")] + "_tts.txt")
    return path if path.exists() else None


# ---------------------------------------------------------------------------
# The hook Short also skips the identity line (Dec 1 2026)
# ---------------------------------------------------------------------------
#
# After the map was cut (Oct 30) the hook Short still says "This is <Show>,
# episode N." about six seconds in: 3.1 s (median of 173 EN episodes, Nov 20
# - Dec 1) at the moment a Shorts viewer decides whether to stay, naming a
# show the pill on screen already names and an episode number a Short viewer
# has no use for. ``youtube.shorts_skip_identity`` (off | ab | on) cuts the
# identity line together with the map, in one splice, from the hook Short
# only; ``ab`` takes half the episodes by a hash of show and episode with its
# own salt (never the date parity of the motion A/B or the episode parity of
# the long-form map cut). The long-form, the feed audio and every other Short
# keep the line. A show that speaks a disclaimer after the identity line
# (Modern Investing) keeps both, and an identity line that discloses the AI
# host (Mira's shows) is never cut.

#: ``youtube.shorts_skip_identity`` values and the arms recorded on the
#: hook Short's index row (``identity``).
IDENTITY_OFF, IDENTITY_AB, IDENTITY_ON = "off", "ab", "on"
ARM_IDENTITY_CUT, ARM_IDENTITY_KEPT = "identity_cut", "identity_kept"
#: The identity line plus the map is one cut; never longer than this.
IDENTITY_CUT_MAX_S = CUT_MAX_S + 6.0
#: An identity line that also discloses the AI host ("I'm Mira, the Nerra
#: Network's A I host") is never cut: the disclosure is not furniture.
_HOST_DISCLOSURE_RE = re.compile(r"\bA\.? ?I\.? host\b|\bI'?m Mira\b|\bMira here\b",
                                 re.IGNORECASE)


def shorts_identity_arm(mode, slug: str, episode_num) -> str:
    """``identity_cut``, ``identity_kept`` or ``""`` (off) for an episode."""
    import hashlib

    if mode is True:
        mode = IDENTITY_ON
    mode = str(mode or "").strip().lower()
    if mode == IDENTITY_ON:
        return ARM_IDENTITY_CUT
    if mode != IDENTITY_AB:
        return ""
    try:
        digest = hashlib.sha256(
            f"shorts-skip-identity:{slug}:{int(episode_num)}".encode()).digest()
    except (TypeError, ValueError):
        return ""
    return ARM_IDENTITY_CUT if digest[-1] % 2 == 0 else ARM_IDENTITY_KEPT


def identity_cut(script: str, transcript: dict) -> Optional[Tuple[float, float]]:
    """``(cut_from, cut_to)`` covering the identity line and the map after it
    (or the identity line alone in an episode without a map), on the voice
    timeline; ``None`` when there is no hook before the identity line, a
    disclaimer follows it, or the lines cannot be found."""
    try:
        from engine import story_breaks as sb

        lines = sb.script_lines(script)
        ident = next((i for i, ln in enumerate(lines[:sb.IDENTITY_SEARCH_LINES])
                      if sb._IDENTITY_RE.search(ln)), None)
        if ident is None or ident < 1 or ident + 2 >= len(lines):
            return None
        if _DISCLAIMER_RE.search(lines[ident + 1]):
            return None
        if _HOST_DISCLOSURE_RE.search(lines[ident]):
            return None   # Mira's AI-host disclosure rides the identity line
        rng = map_line_range(script)
        after = rng[1] if rng is not None else ident + 1
        anchors, unmatched = sb.boundary_anchors(script, [ident], transcript)
        if unmatched or len(anchors) != 1:
            return None
        prev_a, start_a = anchors[0]
        end = _line_start_after(script, transcript, ident, after, start_a)
        if end is None:
            return None
        cut_from, cut_to = _edges_in_the_pauses((prev_a, start_a), end)
        if (start_a > MAP_START_MAX_S
                or not (CUT_MIN_S <= cut_to - cut_from <= IDENTITY_CUT_MAX_S)):
            return None
        return round(cut_from, 3), round(cut_to, 3)
    except Exception as exc:  # noqa: BLE001 — never block a render
        logger.warning("Short identity cut skipped: %s", exc)
        return None


def episode_map_cut(transcript_path: Path) -> Optional[Tuple[float, float]]:
    """``(cut_from, cut_to)`` of the map in a committed episode (voice
    timeline), from its ``*_transcript.json`` and the ``_tts.txt`` beside
    it. ``None`` when there is no map or anything fails. Reads only."""
    try:
        import json

        from engine.utils import strip_speech_tags

        script_path = script_for_transcript(Path(transcript_path))
        if script_path is None:
            return None
        transcript = json.loads(Path(transcript_path).read_text(encoding="utf-8"))
        script = strip_speech_tags(script_path.read_text(encoding="utf-8"))
        return map_cut(script, transcript)
    except Exception as exc:  # noqa: BLE001 — never block a render
        logger.warning("Map lookup skipped: %s", exc)
        return None


def spliced_short_source(final_mp3: Path, transcript_path: Path, work_dir: Path,
                         *, audio_offset: float = 0.0,
                         suffix: str = "_short_source", identity: bool = False):
    """``(audio, transcript_json, cut_seconds)`` for the hook Short, or
    ``None`` when the episode has no map to remove or anything fails.

    *audio_offset* is where the voice sits in the mix (``voice_intro_delay``):
    the cut is made on the mix at the voice time plus it, and the spliced
    transcript stays on the voice timeline like the original. *suffix* names
    the two files (the long-form's copy is ``_long_source``, Nov 24 2026).
    *identity* (Dec 1 2026) cuts the identity line with the map
    (:func:`identity_cut`); ``None`` when that cut cannot be made.
    """
    try:
        import json
        import subprocess

        from engine.utils import strip_speech_tags

        script_path = script_for_transcript(Path(transcript_path))
        if script_path is None:
            return None
        transcript = json.loads(Path(transcript_path).read_text(encoding="utf-8"))
        script = strip_speech_tags(script_path.read_text(encoding="utf-8"))
        cut = identity_cut(script, transcript) if identity else map_cut(script, transcript)
        if cut is None:
            return None
        cut_from, cut_to = cut
        work_dir.mkdir(parents=True, exist_ok=True)
        audio = work_dir / (final_mp3.stem + suffix + ".flac")
        tx = work_dir / (Path(transcript_path).stem + suffix + ".json")
        subprocess.run(
            splice_audio_cmd(final_mp3, audio, cut_from + audio_offset, cut_to + audio_offset),
            check=True, timeout=300, capture_output=True)
        spliced = splice_transcript(transcript, cut_from, cut_to)
        # The caption builder respells names against the whole script, which
        # it can only line up with the whole transcript.
        spliced["spliced"] = {"source": str(transcript_path), "cut": [cut_from, cut_to]}
        tx.write_text(json.dumps(spliced), encoding="utf-8")
        return audio, tx, round(cut_to - cut_from, 2)
    except Exception as exc:  # noqa: BLE001 — never block a render
        logger.warning("Short map splice skipped (the Short keeps the map): %s", exc)
        return None


# ---------------------------------------------------------------------------
# The long-form opens on the story (Nov 24 2026)
# ---------------------------------------------------------------------------
#
# The EN long-form loses 17 points of its audience between 10 and 20 seconds
# and 35 between 10 and 30 (median of 141 retention curves, Sep 16 - Nov 21:
# 0.85 at 10 s, 0.63 at 20 s, 0.47 at 30 s). Seconds 8-22 are the identity
# line and the map: a viewer who clicked a headline hears the hook, then a
# list of other stories and section names. The hook Short lost 2.5 s of
# average view duration to the same sentence (Oct 30). On odd episode numbers
# the YouTube long-form is rendered from a copy of the mix with the map
# spliced out; even numbers keep it. Captions, scene cuts, fact cards and the
# description's chapters all read the spliced timeline. The episode, its
# feed audio and the podcast chapters JSON are never touched.

#: ``youtube.long_form_skip_map`` values.
LONG_MAP_OFF, LONG_MAP_AB, LONG_MAP_ON = "off", "ab", "on"
#: The arm recorded on the video's index row (``variant``) and the metric.
ARM_MAP_CUT, ARM_MAP_KEPT = "map_cut", "map_kept"
LONG_SOURCE_SUFFIX = "_long_source"


def long_form_map_arm(mode, episode_num) -> str:
    """The arm an episode is in: ``map_cut``, ``map_kept`` or ``""`` (off).

    ``ab`` cuts on ODD episode numbers. Episode parity, not the date: the
    hook-Short motion A/B runs on date parity, and a show's episode parity
    against the date differs from show to show, so the two do not line up.
    An unknown mode is off (YAML ``on``/``off`` unquoted load as booleans).
    """
    if mode is True:
        mode = LONG_MAP_ON
    mode = str(mode or "").strip().lower()
    if mode == LONG_MAP_ON:
        return ARM_MAP_CUT
    if mode == LONG_MAP_AB:
        try:
            return ARM_MAP_CUT if int(episode_num) % 2 == 1 else ARM_MAP_KEPT
        except (TypeError, ValueError):
            return ""
    return ""


def shift_chapters(data: dict, cut_from: float, cut_to: float) -> dict:
    """A chapters JSON (mix timeline) with ``[cut_from, cut_to)`` removed.

    A start inside the cut moves to its opening; a later one moves earlier
    by the cut. The 0:00 chapter never moves, and a chapter whose start
    lands on the previous one (both inside the cut) is dropped.
    """
    gap = cut_to - cut_from
    out = copy.deepcopy(data)
    kept: List[dict] = []
    for ch in out.get("chapters") or []:
        for key in ("startTime", "endTime"):
            if key not in ch or ch[key] is None:
                continue
            t = float(ch[key])
            if t >= cut_to:
                t -= gap
            elif t > cut_from:
                t = cut_from
            ch[key] = round(t, 3)
        if kept and "startTime" in ch and \
                float(ch["startTime"]) <= float(kept[-1].get("startTime", -1.0)):
            continue
        kept.append(ch)
    out["chapters"] = kept
    return out


def spliced_long_source(final_mp3: Path, transcript_path: Path,
                        chapters_path: Optional[Path], work_dir: Path,
                        *, audio_offset: float = 0.0):
    """``(audio, transcript_json, chapters_json_or_None, cut_seconds)`` for
    the long-form without its map, or ``None`` (the long-form renders from
    the episode as before). The chapters copy is written only when the
    episode has a chapters file; a chapters failure refuses the whole splice,
    because a description whose timestamps are off is worse than a map."""
    try:
        import json

        cut = episode_map_cut(Path(transcript_path))
        if cut is None:
            return None
        chapters_out: Optional[Path] = None
        if chapters_path is not None and Path(chapters_path).exists():
            data = json.loads(Path(chapters_path).read_text(encoding="utf-8"))
            shifted = shift_chapters(data, cut[0] + audio_offset, cut[1] + audio_offset)
            work_dir.mkdir(parents=True, exist_ok=True)
            chapters_out = work_dir / (Path(chapters_path).stem + LONG_SOURCE_SUFFIX + ".json")
            chapters_out.write_text(json.dumps(shifted, ensure_ascii=False), encoding="utf-8")
        spliced = spliced_short_source(final_mp3, Path(transcript_path), work_dir,
                                       audio_offset=audio_offset,
                                       suffix=LONG_SOURCE_SUFFIX)
        if spliced is None:
            return None
        audio, tx, cut_s = spliced
        return audio, tx, chapters_out, cut_s
    except Exception as exc:  # noqa: BLE001 — never block a render
        logger.warning("Long-form map splice skipped (the long-form keeps the map): %s", exc)
        return None


# ---------------------------------------------------------------------------
# Dub hook Shorts (Nov 1 2026)
# ---------------------------------------------------------------------------
#
# The @NerraRU and @NerraFR hook Shorts are clips of the dub track's opening,
# which carries the translated map. The English tests cannot find it there:
# ``is_map_line``'s cues are English words, and ``story_breaks._norm`` folds
# accents to ASCII and so drops every Cyrillic letter. Two facts make the dub
# map findable without a language model:
#
# - the translation keeps the English script's lines one for one (every
#   committed RU/FR script of Oct 20-Nov 1 has its English script's line
#   count), so the dub's map is the dub line at the English map's index:
#   ``map_line_range`` on the English ``_tts.txt`` says where;
# - the dub's own Whisper words carry the timing. Each edge line is found by
#   its letters (Cyrillic transliterated, accents folded, digits dropped
#   because Whisper writes "144" where the script spells the number), then
#   the whole span between the two edges must read as the map's text.
#
# Every test is a refusal, never a guess: no English map, a line count that
# differs, an edge Whisper did not hear, or a span that does not read as the
# map returns ``None`` and the Short renders from the dub track as before.

#: Cyrillic to Latin, close enough for letter matching (both sides use it).
_CYR_LATIN = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "i", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "і": "i", "ї": "i", "є": "e", "ґ": "g",
}
#: Words of a line's opening compared with the dub transcript.
DUB_PROBE_WORDS = 8
#: An edge counts as found at this similarity of letters (Whisper misspells
#: names: "Сванденберга", "Valèse-Marineris"). Measured on the 99 mapped
#: RU/FR openings of Oct 20-Nov 1: every found edge 0.64-1.00; the two
#: openings where Whisper wrote no words over the map (a 17-18 s hole while
#: the audio speaks) best 0.45 (M&A Ep220 FR) and 0.31 (SpaceX Ep148 RU).
DUB_EDGE_MIN_RATIO = 0.6
#: The words between the two edges must read as the map's own text at this
#: similarity (every found span measured 0.88-1.00).
DUB_SPAN_MIN_RATIO = 0.75
#: A probe shorter than this many letters matches anywhere.
DUB_PROBE_MIN_CHARS = 12
#: The edge snaps to a sentence start within this many words of the best
#: letter match (Whisper splits "650 -1." and runs "au programme" on).
_DUB_SNAP_WORDS = 2
_SENTENCE_END_RE = re.compile(r"[.!?…][\"'»”)\]]*$")
#: How far past the map's start the next line may begin (the longest dub map
#: measured ran 18.5 s).
_DUB_NEXT_LINE_MAX_S = CUT_MAX_S + 5.0


def dub_norm(word: str) -> str:
    """Letters of *word* for matching a dub script against its Whisper words.

    Accents fold, Cyrillic transliterates, digits and punctuation drop: the
    scripts spell numbers out and Whisper writes digits, in both languages.
    """
    s = unicodedata.normalize("NFKD", str(word or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = "".join(_CYR_LATIN.get(c, c) for c in s)
    return re.sub(r"[^a-z]", "", s)


def dub_map_line_range(english_script: str, dub_script: str) -> Optional[Tuple[int, int]]:
    """``(first, after)`` of the map in the dub's ``script_lines``, or ``None``.

    The English map's position (:func:`map_line_range`), carried over only
    when the dub keeps the English script's lines one for one.
    """
    from engine import story_breaks as sb

    rng = map_line_range(english_script)
    if rng is None:
        return None
    en = sb.script_lines(english_script)
    dub = sb.script_lines(dub_script)
    if len(en) != len(dub) or rng[1] >= len(dub):
        return None
    return rng


def _dub_words(transcript: dict) -> List[Tuple[str, float, float, str]]:
    out: List[Tuple[str, float, float, str]] = []
    for seg in (transcript or {}).get("segments") or []:
        for w in seg.get("words") or []:
            raw = str(w.get("word", ""))
            out.append((dub_norm(raw), float(w.get("start", 0.0)),
                        float(w.get("end", 0.0)), raw))
    return out


def _dub_locate(line: str, words: Sequence[Tuple[str, float, float, str]],
                lo: int, max_start: float) -> Optional[int]:
    """Index of the transcript word where *line* starts, searched from *lo*
    among words starting no later than *max_start*; ``None`` when no
    position's letters are close enough."""
    toks = [t for t in (dub_norm(x) for x in (line or "").split()) if t]
    target = "".join(toks[:DUB_PROBE_WORDS])
    if len(target) < DUB_PROBE_MIN_CHARS:
        return None
    scored: List[Tuple[float, int]] = []
    for h in range(max(1, lo), len(words)):
        if words[h][1] > max_start:
            break
        if not words[h][0]:
            continue
        stream = ""
        k = h
        while len(stream) < len(target) and k < len(words):
            stream += words[k][0]
            k += 1
        ratio = SequenceMatcher(None, target, stream[:len(target)], autojunk=False).ratio()
        scored.append((round(ratio, 4), h))
    if not scored:
        return None
    # Equal letters, first letter decides: with the digits dropped, "эпизод
    # [140,] полет …" scores the same from "эпизод" as from "полет" (SpaceX
    # Ep140 RU), and a line is said as written from its first letter.
    best_ratio, _fl, neg_h = max(
        (round(r, 2), words[h][0][:1] == target[:1], -h) for r, h in scored)
    best_h = -neg_h
    if best_ratio < DUB_EDGE_MIN_RATIO:
        return None
    # A line starts a sentence: prefer the nearest position after a sentence
    # end whose letters score almost as well. A position may be a number
    # Whisper wrote as digits ("15 -й полёт" for "Пятнадцатый полёт", "5
    # -летняя" for "Пятилетнее"): it has no letters, so it scores as the
    # first word with letters after it. Without this SpaceX Ep137 RU cut at
    # the map's last word and kept "разбор" in the Short.
    ratio_at = {h: r for r, h in scored}
    near: List[Tuple[int, int]] = []
    for j in range(max(1, lo, best_h - _DUB_SNAP_WORDS),
                   min(len(words), best_h + _DUB_SNAP_WORDS + 1)):
        if not _SENTENCE_END_RE.search(words[j - 1][3].strip()):
            continue
        k = j
        while k < len(words) and k - j < _DUB_SNAP_WORDS and not words[k][0]:
            k += 1          # a number in digits: no letters, score what follows
        r = ratio_at.get(k)
        if r is not None and r >= best_ratio - 0.1:
            near.append((abs(j - best_h), j))
    if near:
        return min(near)[1]
    return best_h


def dub_map_cut(english_script: str, dub_script: str,
                transcript: dict) -> Optional[Tuple[float, float]]:
    """``(cut_from, cut_to)`` of the map on the dub track, or ``None``.

    Same edges as :func:`map_cut`: the midpoint of the pause before the map
    and of the pause before the first story.
    """
    try:
        from engine import story_breaks as sb

        rng = dub_map_line_range(english_script, dub_script)
        if rng is None:
            return None
        first, after = rng
        lines = sb.script_lines(dub_script)
        words = _dub_words(transcript)
        if len(words) < 3:
            return None
        ha = _dub_locate(lines[first], words, 1, MAP_START_MAX_S)
        if ha is None:
            return None
        hb = _dub_locate(lines[after], words, ha + 1, words[ha][1] + _DUB_NEXT_LINE_MAX_S)
        if hb is None or hb <= ha:
            return None
        target = "".join(dub_norm(x) for x in " ".join(lines[first:after]).split())
        heard = "".join(w[0] for w in words[ha:hb])
        if SequenceMatcher(None, target, heard, autojunk=False).ratio() < DUB_SPAN_MIN_RATIO:
            return None
        cut_from = (words[ha - 1][2] + words[ha][1]) / 2.0
        cut_to = (words[hb - 1][2] + words[hb][1]) / 2.0
        if words[ha][1] > MAP_START_MAX_S or not (CUT_MIN_S <= cut_to - cut_from <= CUT_MAX_S):
            return None
        return round(cut_from, 3), round(cut_to, 3)
    except Exception as exc:  # noqa: BLE001 — never block a render
        logger.warning("Dub Short map cut skipped: %s", exc)
        return None


#: An edge moves into the track's own silence when one sits this close
#: (``story_breaks.ANCHOR_WINDOW``: Whisper's word times abut across real
#: pauses — SpaceX Ep143 RU's map ends on "разбор" at 29.98 s by Whisper and
#: at 30.11 s in the audio).
DUB_SILENCE_WINDOW_S = 0.6


def snap_cut_to_silence(cut: Tuple[float, float],
                        silences: Sequence[Tuple[float, float]],
                        *, window: float = DUB_SILENCE_WINDOW_S) -> Tuple[float, float]:
    """Each edge of *cut* moved to the middle of the silence it sits in, or
    of the nearest silence within *window* seconds; an edge with no silence
    near it stays where it is."""
    def _snap(t: float) -> float:
        best = None
        for s0, s1 in silences:
            dist = 0.0 if s0 <= t <= s1 else min(abs(t - s0), abs(t - s1))
            if dist > window:
                continue
            if best is None or dist < best[0]:
                best = (dist, (s0 + s1) / 2.0)
        return t if best is None else best[1]

    a, b = _snap(float(cut[0])), _snap(float(cut[1]))
    if not (CUT_MIN_S <= b - a <= CUT_MAX_S):
        return cut
    return round(a, 3), round(b, 3)


def _opening_silences(audio: Path, until_s: float) -> List[Tuple[float, float]]:
    """Silences in the first *until_s* seconds of *audio* (ffmpeg
    silencedetect, the story-break thresholds)."""
    import subprocess

    from engine import story_breaks as sb

    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-t", f"{until_s:.1f}", "-i", str(audio),
         "-af", f"silencedetect=noise={sb.SILENCE_NOISE_DB}dB:d={sb.SILENCE_MIN_SECONDS}",
         "-f", "null", "-"],
        capture_output=True, text=True, timeout=120)
    return sb.parse_silencedetect(proc.stderr)


def dub_scripts_for(output_dir: Path, episode_num: int,
                    lang: str) -> Optional[Tuple[Path, Path]]:
    """``(english_tts, dub_script)`` the multilingual sweep committed for an
    episode (``<stem>_tts.txt`` and ``<stem>.<lang>.txt``), or ``None``."""
    try:
        for dub in sorted(Path(output_dir).glob(f"*_Ep{int(episode_num):03d}_*.{lang}.txt")):
            stem = dub.name[: -len(f".{lang}.txt")]
            tts = dub.with_name(stem + "_tts.txt")
            if tts.exists():
                return tts, dub
    except Exception:  # noqa: BLE001
        return None
    return None


def spliced_dub_short_source(dub_audio: Path, transcript_path: Path,
                             output_dir: Path, episode_num: int, lang: str,
                             work_dir: Path):
    """``(audio, transcript_json, cut_seconds)`` for a dub hook Short, or
    ``None`` when the episode has no map to remove or anything fails.

    The dub track is voice only (no music bed), so the cut is made on the
    track at the transcript's own times. *output_dir* is the show's digest
    directory, which holds the English and translated scripts.
    """
    try:
        import json
        import subprocess

        from engine.utils import strip_speech_tags

        scripts = dub_scripts_for(Path(output_dir), episode_num, lang)
        if scripts is None:
            return None
        tts_path, dub_path = scripts
        transcript = json.loads(Path(transcript_path).read_text(encoding="utf-8"))
        cut = dub_map_cut(strip_speech_tags(tts_path.read_text(encoding="utf-8")),
                          strip_speech_tags(dub_path.read_text(encoding="utf-8")),
                          transcript)
        if cut is None:
            return None
        try:
            cut = snap_cut_to_silence(
                cut, _opening_silences(Path(dub_audio), cut[1] + DUB_SILENCE_WINDOW_S + 2.0))
        except Exception as exc:  # noqa: BLE001 — the Whisper edges stand
            logger.info("Dub Short map cut: no silence read (%s); Whisper edges kept", exc)
        cut_from, cut_to = cut
        work_dir = Path(work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)
        audio = work_dir / f"{lang}_ep{int(episode_num):03d}_short_source.flac"
        tx = work_dir / f"{lang}_ep{int(episode_num):03d}_short_source.json"
        subprocess.run(splice_audio_cmd(Path(dub_audio), audio, cut_from, cut_to),
                       check=True, timeout=300, capture_output=True)
        tx.write_text(json.dumps(splice_transcript(transcript, cut_from, cut_to),
                                 ensure_ascii=False), encoding="utf-8")
        return audio, tx, round(cut_to - cut_from, 2)
    except Exception as exc:  # noqa: BLE001 — never block a render
        logger.warning("Dub Short map splice skipped (the Short keeps the map): %s", exc)
        return None


def dub_short_source(yt, short_idx: int, window_label: str, audio: Path,
                     tr_json: Optional[Path], dub_words: list, output_dir: Path,
                     episode_num: int, lang: str, work_dir: Path, result: dict):
    """``(audio, transcript, words)`` a dub Short is cut from.

    The dub sibling of ``run_show._short_source``: the hook Short (Short #1,
    ``hook_open``) renders from the dub track with the translated map spliced
    out when ``youtube.shorts_skip_map`` is on; every other Short, and any
    failure, renders from the dub track itself. Records ``shorts_map_cut_s``
    on *result*. Never raises.
    """
    source = (audio, tr_json, dub_words)
    try:
        if not (short_idx == 0 and window_label == "hook_open"
                and tr_json is not None
                and bool(getattr(yt, "shorts_skip_map", False))):
            return source
        spliced = spliced_dub_short_source(audio, Path(tr_json), output_dir,
                                           episode_num, lang, work_dir)
        if spliced is None:
            return source
        s_audio, s_tx, cut_s = spliced
        words: list = []
        try:
            from engine.visual_reuse import load_transcript_words
            words = load_transcript_words(s_tx)
        except Exception:  # noqa: BLE001 — the Short ends on the grid
            words = []
        result["shorts_map_cut_s"] = cut_s
        logger.info("%s hook Short: the map (%.1f s) is cut from the clip", lang, cut_s)
        return s_audio, s_tx, words
    except Exception as exc:  # noqa: BLE001 — never block a render
        logger.warning("Dub Short map splice skipped (the Short keeps the map): %s", exc)
        return source
