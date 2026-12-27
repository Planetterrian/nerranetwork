"""Does Mira sound like one person when the platform reads her lines? (Dec 27 2026)

In a room with a line writer most of her turns are words the voice platform
speaks without the model (xAI's ``force_message``); the hello, the goodbye and
a line the writer was late with are the model's own. A listener must never
hear two hosts, and a rehearsal is read by its numbers, so this sets the two
kinds of line from one recording side by side: pitch, how far it moves, pace,
level, and the colour of the voice.

It says whether the two sound alike. It says nothing about whether a line is
said well: that is still somebody's ear.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from audio_metrics import _trace_time, turns
from turn_cues import SR, frame_db, load_audio, pitch_track

#: The trace lines that mean "the platform is speaking these words now".
_WRITTEN_RE = re.compile(r"^(?!late\b)[a-z ]+ \([a-z ]+, \d+ ms")
_CLOSING_RE = re.compile(r"^asked (?:\d+/\d+|for the guest's last word)")
#: Her line begins within this long of the request, and never before it.
LINE_STARTS_WITHIN_SEC = 4.0
#: Less speech than this on either side says nothing about a voice.
MIN_SPEECH_SEC = 8.0
BANDS = 20
_WIN, _HOP = 256, 128      # 32 ms every 16 ms at 8 kHz


def said_by_platform(run: Dict[str, Any]) -> List[float]:
    """When the platform was asked to speak, in seconds on the room's clock.
    Empty in a room where every line was the model's own."""
    writer = (run.get("grok_session_log") or {}).get("line_writer") or {}
    if not writer.get("on") or writer.get("deliver") != "say":
        return []
    events = [e for e in run.get("scenario_trace") or [] if isinstance(e, dict)]
    zero = next((t for t in map(_trace_time, events) if t is not None), None)
    out: List[float] = []
    for e in events:
        kind, text, at = str(e.get("e") or ""), str(e.get("d") or ""), _trace_time(e)
        if "the platform never spoke" in text:
            break                                    # her own voice from here on
        if at is None or zero is None:
            continue
        if (kind == "writer" and _WRITTEN_RE.match(text)) or (kind in ("round", "close") and _CLOSING_RE.match(text)):
            out.append((at - zero).total_seconds())
    return out


def split_lines(words: Sequence[dict], asked: Sequence[float]) -> Tuple[List[dict], List[dict]]:
    """Her turns as ``(her own, the platform's)``."""
    own: List[dict] = []
    platform: List[dict] = []
    for t in turns(words):
        late = [t["start"] - a for a in asked if -0.3 <= t["start"] - a <= LINE_STARTS_WITHIN_SEC]
        (platform if late else own).append(t)
    return own, platform


def _bands(audio: np.ndarray) -> Optional[np.ndarray]:
    """The average level of ``BANDS`` bands of her loud frames, in dB, with the
    overall level taken out: the colour of a voice, not its volume."""
    n = (len(audio) - _WIN) // _HOP
    if n < 10:
        return None
    frames = np.stack([audio[i * _HOP:i * _HOP + _WIN] for i in range(n)]) * np.hanning(_WIN)
    power = np.abs(np.fft.rfft(frames, axis=1)) ** 2 + 1e-12
    level = power.sum(axis=1)
    loud = power[level >= np.quantile(level, 0.5)]
    edges = np.unique(np.geomspace(3, power.shape[1], BANDS + 1).astype(int))
    db = np.array([10 * np.log10(loud[:, a:b].mean()) for a, b in zip(edges[:-1], edges[1:])])
    return db - db.mean()


def sound(audio: np.ndarray, lines: Sequence[dict], shift: float = 0.0, least: float = MIN_SPEECH_SEC) -> Dict[str, Any]:
    """What a set of lines sounds like. ``shift``: the room's clock minus the file's."""
    pieces = [audio[max(0, int((t["start"] - shift) * SR)):int((t["end"] - shift) * SR)] for t in lines]
    pieces = [p for p in pieces if len(p)]
    secs = sum(len(p) for p in pieces) / SR
    out: Dict[str, Any] = {"lines": len(pieces), "sec": round(secs, 1)}
    if secs < least:
        return out
    f0 = np.concatenate([pitch_track(p) for p in pieces])
    f0 = f0[f0 > 0]
    db = np.concatenate([frame_db(p) for p in pieces])
    if len(f0) >= 50:
        lo, mid, hi = (float(v) for v in np.percentile(f0, [10, 50, 90]))
        out["pitch_hz"] = round(mid)
        out["pitch_range_st"] = round(12 * float(np.log2(hi / lo)), 1)
    out["words_per_sec"] = round(sum(len(t["words"]) for t in lines) / secs, 2)
    out["level_db"] = round(float(np.quantile(db, 0.75)), 1)
    colour = _bands(np.concatenate(pieces))
    if colour is not None:
        out["_colour"] = colour
    return out


def _apart(a: Dict[str, Any], b: Dict[str, Any]) -> Optional[float]:
    x, y = a.get("_colour"), b.get("_colour")
    return None if x is None or y is None or len(x) != len(y) else round(float(np.sqrt(np.mean((x - y) ** 2))), 2)


def measure(run: Dict[str, Any], words: Sequence[dict], track: Any, shift: float = 0.0,
            guest: Optional[Tuple[Sequence[dict], Any, float]] = None) -> Dict[str, Any]:
    """``{"own": .., "platform": .., "colour_apart_db": .., "colour_itself_db": .., "colour_guest_db": ..}``.
    The last two are the ruler on this recording: how far one voice is from
    itself (two halves of the same kind of line), and how far hers is from the
    ``guest``'s, given as ``(words, track, shift)``."""
    audio = load_audio(track)
    own, platform = split_lines(words, said_by_platform(run))
    mine, theirs = sound(audio, own, shift), sound(audio, platform, shift)
    most = max((own, platform), key=len)
    halves = [sound(audio, most[i::2], shift, MIN_SPEECH_SEC / 2) for i in (0, 1)]
    out = {"own": mine, "platform": theirs, "colour_apart_db": _apart(mine, theirs),
           "colour_itself_db": _apart(*halves), "colour_guest_db": None}
    if guest and guest[1]:
        other = sound(load_audio(guest[1]), turns(guest[0]), guest[2])
        out["colour_guest_db"] = _apart(mine if "_colour" in mine else theirs, other)
    for side in (mine, theirs):
        side.pop("_colour", None)
    return out


def sentence(m: Dict[str, Any]) -> str:
    """One line for the room's report, or "" when there is nothing to say."""
    def one(s: Dict[str, Any]) -> str:
        return (f"{s.get('pitch_hz', '?')} Hz, range {s.get('pitch_range_st', '?')} semitones, "
                f"{s.get('words_per_sec', '?')} words a second, {s.get('level_db', '?')} dB ({s['lines']} lines)")
    own, platform = (m or {}).get("own") or {}, (m or {}).get("platform") or {}
    if not own.get("lines") and not platform.get("lines"):
        return ""
    if not platform.get("lines"):
        return f"her voice: {one(own)}"
    text = f"her voice, lines the platform spoke: {one(platform)}; her own: {one(own)}"
    if m.get("colour_apart_db") is not None:
        text += f"; colour {m['colour_apart_db']} dB apart"
        ruler = [f"{name}: {m[key]}" for key, name in (("colour_itself_db", "one voice against itself here"),
                                                       ("colour_guest_db", "hers against the guest's")) if m.get(key) is not None]
        text += f" ({'; '.join(ruler)})" if ruler else ""
    return text
