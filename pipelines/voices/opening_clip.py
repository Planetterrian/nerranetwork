"""The clip an episode opens on plays the sentence it was picked for (Dec 27 2026).

The automatic edit picks a sentence of the guest's for the top of the episode
and takes its times from the transcript, where a time is the start of a LINE
and a line holds several sentences. Of seven openings checked by their words,
two played what had been picked. The rest began in an earlier sentence or
stopped inside one, and one never reached the sentence at all. The transcript
of an edit prints the sentence that was picked, so reading it showed nothing.

The guest's own track settles it: the words around those times are heard
again, and the clip runs from the first word of the sentence to its last. One
that is too long stops where an earlier sentence in it does. When the words
are not there the episode opens on Mira's introduction, as it did before it
had a clip.
"""
from __future__ import annotations

import logging
import re
import tempfile
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger("nerra.voices.opening_clip")

REACH_SEC = 60.0            # how far from the line's stamp the sentence is looked for
SHORTEST_SEC, LONGEST_SEC = 2.5, 25.0
FOUND_SHARE = 0.6           # of the sentence's words, heard in order
SLACK_WORDS = 6
PAD_BEFORE, PAD_AFTER = 0.1, 0.3
FADE_SEC = 0.2              # assemble_edit.EDGE_TRIM's, over whatever follows the last word
_SENTENCE_END = re.compile(r"[.?!\u2026][\"'\u201d\u2019)]*$")

Word = Sequence[Any]        # [start, end, word]


def _key(word: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(word).lower())


def _where(want: List[str], got: List[str]) -> Optional[Tuple[int, int, List[Tuple[int, int]]]]:
    """``(first, last, pairs)``: the stretch of ``got`` that says ``want``, and
    which word answers which. None when too few of them are there."""
    i, j, n = SequenceMatcher(None, want, got, autojunk=False).find_longest_match()
    lo, hi = max(0, j - i - SLACK_WORDS), min(len(got), j - i + len(want) + SLACK_WORDS)
    blocks = [(a, lo + b, size) for a, b, size in
              SequenceMatcher(None, want, got[lo:hi], autojunk=False).get_matching_blocks() if size]
    pairs = [(a + k, b + k) for a, b, size in blocks for k in range(size)]
    if n < 2 or len(pairs) < max(3, FOUND_SHARE * len(want)):
        return None
    # A lone word can match a neighbour's; an edge is where two in a row do.
    firm = [block for block in blocks if block[2] > 1]
    first = max(0, firm[0][1] - firm[0][0])
    last = min(len(got) - 1, firm[-1][1] + len(want) - 1 - firm[-1][0])
    return first, last, pairs


def on_its_words(clip: Dict[str, Any], words: Sequence[Word]) -> Optional[Dict[str, Any]]:
    """``clip`` from the first word of its ``text`` to the last, as ``words``
    has them. A clip that quotes nothing comes back as it was; None when the
    words are not there, or no whole sentence of them fits."""
    said = str(clip.get("text") or "").split()
    want = [(i, _key(w)) for i, w in enumerate(said) if _key(w)]
    if not want:
        return clip
    words = [w for w in words if _key(w[2])]
    found = _where([k for _i, k in want], [_key(w[2]) for w in words]) if words else None
    if found is None:
        return None
    first, last, pairs = found
    a, whole = float(words[first][0]), last
    while last > first and float(words[last][1]) - a > LONGEST_SEC:
        last -= 1
        while last > first and not _SENTENCE_END.search(str(words[last][2])):
            last -= 1
    b = float(words[last][1])
    if b - a < SHORTEST_SEC:
        return None
    before = float(words[first - 1][1]) if first else a - 2 * PAD_BEFORE
    after = float(words[last + 1][0]) if last + 1 < len(words) else b + 2 * PAD_AFTER
    out = {**clip, "start": round(max(0.0, a - PAD_BEFORE, min(a, (before + a) / 2)), 2),
           "end": round(b + min(PAD_AFTER, max(FADE_SEC, (after - b) / 2)), 2)}
    if last != whole:
        kept = max((i for i, j in pairs if j <= last), default=len(want) - 1)
        out["text"] = " ".join(said[:want[kept][0] + 1])
    return out


def heard(run: Dict[str, Any], a: float, b: float) -> List[List[Any]]:
    """``[start, end, word]`` for what the guest says from ``a`` to ``b``, on
    their own track and the room's clock."""
    import requests
    import word_times
    from faster_whisper import WhisperModel
    url, side = next((url, side) for role, url, side in word_times.sources(run) if role == "guest")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "guest.bin"
        with requests.get(url, stream=True, timeout=900) as r, path.open("wb") as fh:
            r.raise_for_status()
            for chunk in r.iter_content(1 << 20):
                fh.write(chunk)
        model = WhisperModel(word_times.MODEL, device="cpu", compute_type="int8")
        return word_times.words_of(model, word_times.decode(path, (a, b), side), a)


def place(run: Dict[str, Any], clip: Dict[str, Any], start: float, end: float,
          drops: Sequence[Dict[str, Any]] = ()) -> Optional[Dict[str, Any]]:
    """The clip on its words, or None: they could not be heard, they are
    outside the episode, or they are in a passage that is coming out of it."""
    was = (float(clip["start"]), float(clip["end"]))
    try:
        clip = on_its_words(clip, heard(run, max(0.0, was[0] - REACH_SEC), was[1] + REACH_SEC))
    except Exception:  # noqa: BLE001
        logger.exception("the opening clip could not be checked against the guest's track")
        clip = None
    if clip is None:
        logger.warning("opening clip at %.1f-%.1f: its words were not found, so the introduction stands alone", *was)
        return None
    if not (start <= clip["start"] and clip["end"] <= end) or any(
            clip["start"] < float(d["to"]) and float(d["from"]) < clip["end"] for d in drops):
        logger.warning("opening clip at %.1f-%.1f is not in the episode, so the introduction stands alone",
                       clip["start"], clip["end"])
        return None
    logger.info("opening clip %.1f-%.1f put on its words: %.1f-%.1f", *was, clip["start"], clip["end"])
    return clip
