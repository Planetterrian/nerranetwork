#!/usr/bin/env python3
"""Rehearse the hook Short's identity-line cut on real episodes. Publishes nothing.

For the newest episode of each show named, from its published audio and
committed transcript and script, writes the first 30 s of the hook Short's
source two ways (``map``: today's map-only splice; ``identity``: the
identity line and the map in one splice, ``engine.short_furniture``) as
MP3s, and a report with each cut's edges and the words either side of it.

    python scripts/rehearse_short_identity.py spacex tesla --out rehearsal_out
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def rehearse(spec: str, out: Path, work: Path) -> dict:
    from engine import short_furniture as sf
    from engine.config import load_config
    from engine.http_download import download_to
    from scripts.rehearse_story_body import _audio_url, _latest_episode

    slug, _, ep_s = spec.partition(":")
    config = load_config(ROOT / "shows" / f"{slug}.yaml")
    episode = int(ep_s) if ep_s else _latest_episode(config)
    odir = ROOT / config.episode.output_dir
    tx = next(odir.glob(f"*Ep{episode:03d}_*_transcript.json"))
    audio = work / f"{slug}_{episode}.mp3"
    download_to(_audio_url(config, episode), audio, label=f"{slug} ep{episode}")
    offset = float(getattr(config.audio, "voice_intro_delay", 0.0) or 0.0)
    report = {"show": slug, "episode": episode,
              "arm_if_ab": sf.shorts_identity_arm("ab", slug, episode)}
    for name, identity in (("map", False), ("identity", True)):
        res = sf.spliced_short_source(audio, tx, work / name, audio_offset=offset,
                                      suffix=f"_{name}", identity=identity)
        if res is None:
            report[name] = None
            continue
        src, stx, cut_s = res
        words = [w for s in json.loads(Path(stx).read_text())["segments"]
                 for w in s.get("words") or []]
        report[name] = {"cut_s": cut_s,
                        "first_20s": " ".join(str(w["word"]).strip() for w in words
                                              if float(w["start"]) < 20)}
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-t", "30",
                        "-c:a", "libmp3lame", "-q:a", "2",
                        str(out / f"{slug}_ep{episode}_{name}.mp3")], check=False)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("shows", nargs="+")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    reports = []
    with tempfile.TemporaryDirectory() as td:
        for spec in args.shows:
            try:
                reports.append(rehearse(spec, out, Path(td)))
            except Exception as exc:  # noqa: BLE001
                reports.append({"show": spec, "error": repr(exc)})
    (out / "report.json").write_text(json.dumps(reports, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(reports, indent=2))
    return 0 if any("error" not in r for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
