"""When each word was said, for a hand re-cut, kept privately (Dec 26 2026).

A seam inside somebody's answer needs the second each word starts and ends.
Every hand re-cut so far pushed a throwaway Whisper job of its own and printed
the words in a public log, and most interviews are not published yet when they
are cut. This keeps the words in the Voices database (``producer_runs``, job
``word_times``) and prints counts.

Run (Actions "Nerra Voices — rehearsal", tier ``word_times``)::

    python pipelines/voices/word_times.py <run id> --at 6:20-7:00,600-612
    python pipelines/voices/word_times.py <run id> --edit
    python pipelines/voices/word_times.py <run id> --lines

The first is on the room's clock, every voice on its own track: the clock an
EDL's ``start`` and ``end`` use. The second is the edit as it stands, on its
own clock, to check a new cut by its words before anybody listens to it. The
third is the transcript's lines as post-production would stamp them today,
with the passages ``heard_words`` put back where they were said, every word as
the transcriber had placed it, and where each voice is talking.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), str(HERE.parent.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

logger = logging.getLogger("word_times")

JOB = "word_times"
MODEL = "small"          # the size the interview's own transcript is made with
RATE = 16000


def seconds(text: str) -> float:
    """``6:20``, ``1:02:03`` or plain seconds."""
    total = 0.0
    for part in str(text).strip().split(":"):
        total = total * 60 + float(part)
    return total


def windows(spec: str) -> List[Tuple[float, float]]:
    """``6:20-7:00,600-612`` as seconds. A window that runs backwards is an error, not a guess."""
    out = []
    for part in filter(None, (p.strip() for p in (spec or "").split(","))):
        a, _, b = part.partition("-")
        lo, hi = seconds(a), seconds(b)
        if hi <= lo:
            raise SystemExit(f"window {part!r} does not run forwards")
        out.append((lo, hi))
    return out


def sources(run: Dict[str, Any], edit: bool = False) -> List[Tuple[str, str, str]]:
    """``(voice, url, channel)``: the edit, or each person's own track on the room's clock."""
    tracks = (run.get("grok_session_log") or {}).get("tracks") or {}
    if edit:
        url = (tracks.get("edit") or {}).get("url")
        return [("edit", url, "")] if url else []
    sides = tracks.get("processed_channels") or {}
    return [(role, url, str(sides.get(role) or "")) for role, url in (tracks.get("processed") or {}).items() if url]


def decode(path: Path, at: Optional[Tuple[float, float]], channel: str = "") -> Any:
    """16 kHz mono samples of one window (or the whole file), decoded by ffmpeg."""
    import numpy as np
    from assemble_edit import CHANNEL_FILTERS
    cmd = ["ffmpeg", "-v", "error"]
    if at:
        cmd += ["-ss", f"{at[0]:.3f}", "-t", f"{at[1] - at[0]:.3f}"]
    cmd += ["-i", str(path)]
    if channel in CHANNEL_FILTERS:
        cmd += ["-af", CHANNEL_FILTERS[channel]]
    raw = subprocess.run(cmd + ["-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def words_of(model: Any, audio: Any, offset: float = 0.0) -> List[List[Any]]:
    """``[start, end, word]`` for every word heard."""
    segments, _info = model.transcribe(audio, language="en", word_timestamps=True, condition_on_previous_text=False)
    return [[round(offset + w.start, 2), round(offset + w.end, 2), w.word.strip()] for s in segments for w in (s.words or [])]


def measure(run: Dict[str, Any], at: Sequence[Tuple[float, float]], edit: bool, model: Any, work: Path) -> Dict[str, List[List[Any]]]:
    from assemble_edit import _fetch
    heard: Dict[str, List[List[Any]]] = {}
    for role, url, channel in sources(run, edit):
        path = _fetch(url, work / f"{role}.bin", {})
        heard[role] = [w for one in (at or [None])
                       for w in words_of(model, decode(path, one, channel), one[0] if one else 0.0)]
    return heard


def lines(run: Dict[str, Any], work: Path) -> Dict[str, Dict[str, List[List[Any]]]]:
    """Each track transcribed the way ``post_interview.diarized_tracks`` does
    it: ``said`` is ``{voice: [[second, text]]}``, ``moved`` the passages put
    back, ``heard`` the words before that, ``talk`` where the voice is."""
    import wave
    import heard_words
    from assemble_edit import _fetch
    from engine.transcripts import generate_transcript
    from post_interview import _is_hallucination, split_on_pauses
    out: Dict[str, Dict[str, List[List[Any]]]] = {"said": {}, "moved": {}, "heard": {}, "talk": {}}
    for role, url, channel in sources(run):
        samples = decode(_fetch(url, work / f"{role}.bin", {}), None, channel)
        wav = work / f"{role}.wav"
        with wave.open(str(wav), "wb") as f:
            f.setparams((1, 2, RATE, 0, "NONE", ""))
            f.writeframes((samples.clip(-1, 1) * 32767).astype("<i2").tobytes())
        result = generate_transcript(wav, work / "transcripts", role, model_size=MODEL, language="en")
        if result is None:
            raise SystemExit(f"the {role} track could not be transcribed")
        segments = [s for s in json.loads(result.json_path.read_text(encoding="utf-8")).get("segments", [])
                    if (s.get("text") or "").strip() and not _is_hallucination(s, s["text"].strip())]
        out["heard"][role] = [[w["start"], w["end"], str(w.get("word") or "").strip()] for seg in segments for w in seg.get("words") or []]
        out["talk"][role] = heard_words.talk(samples)
        out["moved"][role] = []
        heard_words.place(segments, samples, moves=out["moved"][role])
        out["said"][role] = [[round(at, 2), text] for seg in segments for at, text in split_on_pauses(seg)]
    return out


def keep(run_id: str, clock: str, words: Dict[str, List[List[Any]]], **more: Any) -> None:
    from common import sb_insert
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sb_insert("producer_runs", {"job": JOB, "finished_at": now, "cost_usd": 0, "notes": json.dumps(
        {"label": os.environ.get("GITHUB_RUN_ID") or now, "run": run_id, "clock": clock, "words": words, **more},
        ensure_ascii=False)})


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Word times for a hand re-cut, kept privately")
    ap.add_argument("run_id")
    ap.add_argument("--at", default="", help="windows, e.g. 6:20-7:00,600-612; empty = everything")
    ap.add_argument("--edit", action="store_true", help="the edit as it stands, on its own clock")
    ap.add_argument("--lines", action="store_true", help="the transcript's lines as post-production stamps them today")
    args = ap.parse_args(argv)
    at = windows(args.at)
    from common import sb_select
    rows = sb_select("interview_runs", f"id=eq.{args.run_id}&select=id,grok_session_log")
    if not rows or not sources(rows[0], args.edit):
        raise SystemExit("no such run, or nothing recorded for it yet")
    with tempfile.TemporaryDirectory() as tmp:
        if args.lines:
            got = lines(rows[0], Path(tmp))
            keep(args.run_id, "lines", got.pop("said"), **got)
            for role, moved in got["moved"].items():
                print(f"{role}: {len(got['heard'][role])} words, {len(moved)} passage(s) put back where they were said")
            return 0
        from faster_whisper import WhisperModel
        model = WhisperModel(MODEL, device="cpu", compute_type="int8")
        heard = measure(rows[0], at, args.edit, model, Path(tmp))
    keep(args.run_id, "edit" if args.edit else "room", heard)
    for role, got in heard.items():        # counts only: this log is public
        print(f"{role}: {len(got)} words" + (f" in {len(at)} window(s)" if at else ""))
    print(f"Kept in the private Voices database: producer_runs, job {JOB}.")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    sys.exit(main())
