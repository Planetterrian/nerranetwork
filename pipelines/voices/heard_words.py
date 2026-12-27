"""Put a passage's words back where its speaker was heard saying them.

Dec 27 2026. The transcriber skips the silences on a speaker's own track and
puts its times back afterwards, and a sentence said after a long silence can
come back on the wrong side of it. One line in each of the two interviews
checked word by word was stamped 23 and 37 seconds early, right behind that
speaker's previous line. The transcript a guest approves then had an answer
in front of its question, and a passage a guest marks there would have been
cut out of the wrong place.

The track settles it. Words that lie where their speaker is silent, with
speech after them that has no words, belong to that speech. Nothing else is
touched: a passage moves only when both are true, only forward, and never
past that speaker's next word.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger("nerra.voices.heard_words")

RATE = 16000                # what load_whisper_audio returns
FRAME_SEC = 0.02
# How far under the speaker's own loud level speech can fall, and how far
# above the track's floor it has to be. A track whose two are closer together
# than MIN_RANGE_DB (a steady hiss) cannot answer the question, so nothing on
# it is moved.
UNDER_SPEECH_DB, OVER_FLOOR_DB, MIN_RANGE_DB = 30.0, 8.0, 20.0
UNHEARD_SHARE = 0.15        # a word with less speech under it was not said there
MIN_WORDS = 3               # fewer is a stub; tidy_lines carries those
MIN_MOVE_SEC = 1.5          # under this the line's place does not change
SPEECH_IN_A_SECOND = 0.4    # sustained talk, not a click or a breath
SEC_PER_WORD = (0.12, 0.6)  # the quickest and the slowest a passage is said
PAUSE_SEC = 1.5             # post_interview.SPLIT_PAUSE_SEC: longer is another line


def speech_frames(samples: Any, rate: int = RATE) -> Optional[Any]:
    """One bool per ``FRAME_SEC``: is the speaker talking. None when the
    track cannot say (too short, or no clear floor under the voice)."""
    import numpy as np
    hop = int(rate * FRAME_SEC)
    n = len(samples) // hop
    if n < int(1.0 / FRAME_SEC):
        return None
    x = np.asarray(samples[:n * hop], dtype=np.float32).reshape(n, hop)
    db = 10.0 * np.log10(np.einsum("ij,ij->i", x, x) / hop + 1e-10)
    loud, floor = float(np.percentile(db, 95)), float(np.percentile(db, 10))
    if loud - floor < MIN_RANGE_DB:
        return None
    return db > max(loud - UNDER_SPEECH_DB, floor + OVER_FLOOR_DB)


def talk(samples: Any, rate: int = RATE, join: float = 0.3) -> List[List[float]]:
    """``[from, to]`` in seconds, wherever the speaker is talking."""
    import numpy as np
    frames = speech_frames(samples, rate)
    on = np.flatnonzero(frames) if frames is not None else []
    if not len(on):
        return []
    edges = np.flatnonzero(np.diff(on) * FRAME_SEC > join)
    return [[round(float(on[a]) * FRAME_SEC, 2), round(float(on[b] + 1) * FRAME_SEC, 2)]
            for a, b in zip([0, *(edges + 1)], [*edges, len(on) - 1])]


def _share(frames: Any, a: float, b: float) -> float:
    i = max(0, int(a / FRAME_SEC))
    part = frames[i:max(i + 1, int(round(b / FRAME_SEC)))]
    return float(part.mean()) if len(part) else 0.0


def _next_speech(frames: Any, a: float, until: float) -> Optional[float]:
    """Where the speaker starts talking after ``a``, before ``until``."""
    second = int(1.0 / FRAME_SEC)
    for i in range(max(0, int(a / FRAME_SEC)), min(len(frames), int(until / FRAME_SEC))):
        if frames[i] and float(frames[i:i + second].mean()) >= SPEECH_IN_A_SECOND:
            return i * FRAME_SEC
    return None


def _unheard_runs(words: List[Dict[str, Any]], frames: Any) -> List[tuple]:
    """``(first, last + 1)`` of every run of words with no speech under them.
    One word that touches a noise does not break a run; a pause does, because
    the words after it were said somewhere else."""
    quiet = [_share(frames, float(w["start"]), float(w["end"])) < UNHEARD_SHARE for w in words]
    pause = [False] + [float(b["start"]) - float(a["end"]) > PAUSE_SEC for a, b in zip(words, words[1:])]
    runs, i = [], 0
    while i < len(words):
        if not quiet[i]:
            i += 1
            continue
        j = i + 1
        while j < len(words) and not pause[j] and (quiet[j] or (j + 1 < len(words) and quiet[j + 1])):
            j += 1
        if j - i >= MIN_WORDS:
            runs.append((i, j))
        i = j
    return runs


def place(segments: List[Dict[str, Any]], samples: Any, rate: int = RATE, moves: Optional[List] = None) -> int:
    """Move every misplaced passage in ``segments`` (one speaker's, in order,
    with word times) to where ``samples`` has it. Returns how many moved, and
    adds ``[from, to, words]`` to ``moves`` for each. Anything it cannot read
    leaves the segments as they were."""
    try:
        frames = speech_frames(samples, rate)
        words = [w for seg in segments for w in (seg.get("words") or [])
                 if isinstance(w, dict) and w.get("start") is not None and w.get("end") is not None]
        if frames is None or not words:
            return 0
        import numpy as np
        moved = 0
        for i, j in _unheard_runs(words, frames):
            run, n = words[i:j], j - i
            a, b = float(run[0]["start"]), float(run[-1]["end"])
            until = float(words[j]["start"]) if j < len(words) else len(frames) * FRAME_SEC
            onset = _next_speech(frames, a, until)
            if onset is None or onset - a < MIN_MOVE_SEC or b <= a:
                continue
            # The words end where the talk does: at its first real pause once
            # there has been enough of it to be these words.
            said = np.flatnonzero(frames[int(onset / FRAME_SEC):int(until / FRAME_SEC)])
            enough = int(n * SEC_PER_WORD[0] / FRAME_SEC)
            if len(said) < enough:
                continue
            stops = np.append(np.flatnonzero(np.diff(said) * FRAME_SEC > PAUSE_SEC), len(said) - 1)
            last = int(said[stops[stops >= enough - 1][0]])
            end = min(onset + (last + 1) * FRAME_SEC, onset + n * SEC_PER_WORD[1])
            scale = (end - onset) / (b - a)
            for w in run:
                w["start"] = round(onset + (float(w["start"]) - a) * scale, 2)
                w["end"] = round(onset + (float(w["end"]) - a) * scale, 2)
            moved += 1
            if moves is not None:
                moves.append([round(a, 2), round(onset, 2), n])
        if moved:
            for seg in segments:
                timed = [w for w in (seg.get("words") or [])
                         if isinstance(w, dict) and w.get("start") is not None and w.get("end") is not None]
                if timed:
                    seg["start"], seg["end"] = float(timed[0]["start"]), float(timed[-1]["end"])
        return moved
    except Exception:  # noqa: BLE001 — a transcript is never lost over its times
        logger.exception("the words were left where the transcriber put them (non-fatal)")
        return 0
