#!/usr/bin/env python3
"""Make a quick blind A/B pair to decide the episode bitrate (Dec 1 2026).

Every episode ships at 192 kbps. 128 kbps would make each download about a
third smaller for listeners on mobile data, but it changes shipped audio, so
it is decided by a listen (landmine #17), never by spectra.

For each published episode named, this downloads the MP3 (never through the
OP3 prefix, so no download is counted), cuts the same window twice and writes:

* the window as shipped (192 kbps), and
* the same window decoded and re-encoded at 128 kbps CBR.

The 128 kbps clip is made from the shipped MP3, so it carries one more
generation of loss than a 128 kbps master would: if it is indistinguishable,
a real 128 kbps encode will be too. The files are labelled A and B in a
random order per episode; ``key.txt`` says which is which. Nothing is
uploaded or committed.

    python scripts/bitrate_ab.py --episode tesla/Tesla_Shorts_Time_Pod_Ep682_20261201.mp3
"""

from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import urllib.request
from pathlib import Path

AUDIO_HOST = "https://audio.nerranetwork.com/"
CANDIDATE_KBPS = 128


def _run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def _duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", str(path)], check=True, capture_output=True, text=True)
    return float(json.loads(out.stdout)["format"]["duration"])


def episode_url(key: str) -> str:
    key = key.strip()
    if key.startswith("http"):
        # Strip an OP3 prefix: the pair must never count as a listen.
        marker = "audio.nerranetwork.com/"
        if marker in key:
            return AUDIO_HOST + key.split(marker, 1)[1]
        return key
    return AUDIO_HOST + key.lstrip("/")


def make_pair(key: str, out_dir: Path, *, start: float, seconds: float,
              rng: random.Random) -> dict:
    url = episode_url(key)
    stem = Path(url).stem
    src = out_dir / f"{stem}.source.mp3"
    # The CDN refuses Python's default user agent (403).
    req = urllib.request.Request(url, headers={"User-Agent": "nerra-bitrate-ab/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310 — our own host
        src.write_bytes(resp.read())
    total = _duration(src)
    start = max(0.0, min(start, total - seconds))
    shipped = out_dir / f"{stem}.192.mp3"
    lower = out_dir / f"{stem}.{CANDIDATE_KBPS}.mp3"
    # Both clips are decoded and encoded the same way at their own rate, so
    # the only difference between them is the bitrate.
    _run(["ffmpeg", "-y", "-ss", f"{start:.2f}", "-t", f"{seconds:.2f}",
          "-i", str(src), "-c:a", "libmp3lame", "-b:a", "192k", str(shipped)])
    _run(["ffmpeg", "-y", "-ss", f"{start:.2f}", "-t", f"{seconds:.2f}",
          "-i", str(src), "-c:a", "libmp3lame", "-b:a", f"{CANDIDATE_KBPS}k",
          str(lower)])
    pair = [shipped, lower]
    rng.shuffle(pair)
    labels = {}
    for letter, path in zip("AB", pair):
        target = out_dir / f"{stem}_{letter}.mp3"
        path.rename(target)
        labels[letter] = "192 kbps (as shipped)" if path == shipped else f"{CANDIDATE_KBPS} kbps"
    src.unlink()
    full_mb_192 = total * 192 / 8 / 1000
    full_mb_low = total * CANDIDATE_KBPS / 8 / 1000
    return {"episode": stem, "window_s": [round(start, 1), round(start + seconds, 1)],
            "labels": labels, "episode_minutes": round(total / 60, 1),
            "download_mb_192": round(full_mb_192, 1),
            "download_mb_candidate": round(full_mb_low, 1)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--episode", action="append", required=True,
                        help="R2 key or URL of a published episode (repeatable)")
    parser.add_argument("--start", type=float, default=0.0,
                        help="window start in seconds (0 = the music-bed opening)")
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--out", type=Path, default=Path("bitrate_ab_out"))
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    results = [make_pair(e, args.out, start=args.start, seconds=args.seconds, rng=rng)
               for e in args.episode]
    lines = ["Blind A/B: listen to A and B of each episode on the device you",
             "usually use, decide which sounds better (or that you cannot tell),",
             "then read the answer below.", "", "", "", "", "", "", "", "", "",
             "Answers:"]
    for r in results:
        lines.append(f"{r['episode']} ({r['window_s'][0]}-{r['window_s'][1]} s): "
                     f"A = {r['labels']['A']}, B = {r['labels']['B']}. Full episode "
                     f"{r['episode_minutes']} min: {r['download_mb_192']} MB -> "
                     f"{r['download_mb_candidate']} MB")
    (args.out / "key.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[-len(results):]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
