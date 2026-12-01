#!/usr/bin/env python3
"""Rehearse the long-form motion opening on real episodes. Publishes nothing.

Proposal 6 of docs/reviews/video_review_2026_11_29.md (held for the Dec 15
map-cut readout). For the newest episode of each show named, from its
published audio and its own gallery pictures:

- the first ``--seconds`` of the long-form as it renders today, and with its
  first scene animated (image to video) for the opening, through the real
  ``engine.video.build_long_form_video`` (single pass, hook title, pills);
- a contact sheet of frames from both at the same instants;
- with ``--full SLUG``, a full-length render of that show both ways, timed,
  so the render cost is measured rather than guessed.

Writes ``report.json``, one sheet per show and the excerpt MP4s to ``--out``.

    python scripts/rehearse_long_form_motion.py spacex tesla --out rehearsal_out
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FRAME_TIMES = (0.3, 2.0, 4.0, 5.6, 7.0, 10.0)


def _episode(slug: str):
    """``(episode_number, title, [wide gallery rows in render order])``."""
    data = json.loads((ROOT / "site" / "data" / "gallery" / f"{slug}.json")
                      .read_text(encoding="utf-8"))
    imgs = [i for i in data.get("images", []) if i.get("episode_id")]
    imgs.sort(key=lambda i: (i.get("episode_date") or "", i.get("generated_at") or ""),
              reverse=True)
    for ep in dict.fromkeys(i["episode_id"] for i in imgs):
        wide = sorted((i for i in imgs if i["episode_id"] == ep
                       and (i.get("width") or 0) > (i.get("height") or 0)),
                      key=lambda i: i.get("generated_at") or "")
        if len(wide) >= 3:
            title = wide[0].get("episode_title") or ""
            return int(ep.lstrip("ep")), title, wide
    raise SystemExit(f"{slug}: no episode with three wide pictures")


def _audio_url(config, episode: int) -> str:
    feed = ROOT / Path(str(config.publishing.rss_file)).name
    if not feed.exists():
        feed = ROOT / f"{config.slug}_podcast.rss"
    text = feed.read_text(encoding="utf-8")
    for item in re.findall(r"<item>(.*?)</item>", text, re.S):
        m = re.search(r"<itunes:episode>(\d+)</itunes:episode>", item)
        if m and int(m.group(1)) == episode:
            url = re.search(r'<enclosure[^>]+url="([^"]+)"', item).group(1)
            # Never through the OP3 prefix (a rehearsal is not a download).
            return re.sub(r"^https://op3\.dev/e[^/]*/", "https://", url)
    raise SystemExit(f"{config.slug}: ep{episode} not in {feed.name}")


def _fetch(url: str, dest: Path) -> Path:
    from engine.http_download import download_to

    download_to(url, dest, label=dest.name)
    return dest


def _picture(row: dict, dest_dir: Path) -> Path:
    from engine import gallery_library

    dest_dir.mkdir(parents=True, exist_ok=True)
    got = gallery_library._download_entry({"original_url": row["original_url"]}, dest_dir)
    if got is None:
        raise RuntimeError(f"could not fetch {row['original_url']}")
    return Path(got)


def _brief(row: dict) -> str:
    return str(row.get("prompt") or "").split(", cinematic")[0].strip()


def _hook(config, episode: int, fallback: str) -> str:
    path = ROOT / config.episode.output_dir / "youtube_videos.json"
    try:
        for r in json.loads(path.read_text(encoding="utf-8")).get("videos", []):
            if r.get("episode") == episode and r.get("kind") == "long" and r.get("hook"):
                return str(r["hook"])
    except Exception:  # noqa: BLE001
        pass
    return fallback.split(":", 1)[-1].strip()


def _render(audio: Path, cover: Path, out: Path, schedule, hook: str, name: str,
            clip=None, clip_s: float = 0.0) -> float:
    from engine.video import build_long_form_video

    t = time.monotonic()
    build_long_form_video(audio, cover, out, scene_schedule=schedule, hook=hook,
                          show_name=name, opening_clip=clip,
                          opening_clip_seconds=clip_s)
    return round(time.monotonic() - t, 1)


def _frames(video: Path, work: Path):
    from PIL import Image

    out = []
    for t in FRAME_TIMES:
        f = work / f"{video.stem}_{t:.1f}.jpg"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}",
                        "-i", str(video), "-frames:v", "1", str(f)], check=False)
        out.append(Image.open(f).convert("RGB") if f.exists() else None)
    return out


def _sheet(title: str, rows, out: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    from engine.thumbnail_v2 import FONT_CHIP

    fw, fh, g = 384, 216, 16
    width = g + len(FRAME_TIMES) * (fw + g)
    height = 70 + 30 + len(rows) * (fh + 50) + g
    sheet = Image.new("RGB", (width, height), (16, 18, 28))
    d = ImageDraw.Draw(sheet)
    big = ImageFont.truetype(str(FONT_CHIP), 28)
    small = ImageFont.truetype(str(FONT_CHIP), 20)
    d.text((g, 16), title[:110], font=big, fill=(240, 240, 245))
    for k, t in enumerate(FRAME_TIMES):
        d.text((g + k * (fw + g), 62), f"{t:.1f} s", font=small, fill=(160, 160, 175))
    y = 100
    for label, frames in rows:
        d.text((g, y), label, font=small, fill=(210, 210, 220))
        for k, fr in enumerate(frames):
            if fr is not None:
                sheet.paste(fr.resize((fw, fh)), (g + k * (fw + g), y + 26))
        y += fh + 50
    sheet.save(out, "JPEG", quality=88)


def rehearse(slug: str, out: Path, work: Path, seconds: float,
             models, full: bool) -> dict:
    from engine import long_form_motion as lfm
    from engine.config import load_config
    from engine.grok_video_clips import generate_short_clips

    config = load_config(ROOT / "shows" / f"{slug}.yaml")
    episode, title, wide = _episode(slug)
    hook = _hook(config, episode, title)
    pics = [_picture(r, work / slug) for r in wide[:4]]
    audio_full = _fetch(_audio_url(config, episode), work / f"{slug}_ep{episode}.mp3")
    audio = work / f"{slug}_excerpt.mp3"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(audio_full),
                    "-t", f"{seconds:.0f}", "-c", "copy", str(audio)], check=True)
    hold = seconds / len(pics)
    schedule = [(p, hold) for p in pics]
    report = {"show": slug, "episode": episode, "hook": hook,
              "first_scene": wide[0]["original_url"], "brief": _brief(wide[0]),
              "clips": {}, "render_s": {}}

    rows = []
    base = out / f"{slug}_ep{episode}_today.mp4"
    report["render_s"]["today_excerpt"] = _render(audio, pics[0], base, schedule, hook,
                                                  config.name)
    rows.append(("Today: the long-form opens on its first still", _frames(base, work)))
    best = None
    for model, res in models:
        clips = generate_short_clips(
            work_dir=work / f"{slug}_{model}_{res}", episode_num=episode,
            contexts=[_brief(wide[0])], hook=hook, show_config=config, count=1,
            seconds=6, resolution=res, aspect="16:9", budget_s=420,
            prompt_override=lfm.animate_prompt(_brief(wide[0]), hook),
            model=model, image_path=pics[0])
        key = f"{model}@{res}"
        entry = {"cost_usd": round(clips.total_cost_usd, 3), "failures": clips.failures}
        if clips.paths:
            clip = Path(clips.paths[0])
            vid = out / f"{slug}_ep{episode}_motion_{model}_{res}.mp4"
            entry["render_s"] = _render(audio, pics[0], vid, schedule, hook,
                                        config.name, clip=clip, clip_s=6.0)
            rows.append((f"Motion opening: {model} {res}, ${clips.total_cost_usd:.2f}",
                         _frames(vid, work)))
            best = best or clip
        report["clips"][key] = entry
    _sheet(f"{config.name} Ep {episode}: {hook}", rows, out / f"{slug}_sheet.jpg")

    if full and best is not None:
        full_sched_hold = 12.0
        from engine.audio import get_audio_duration

        dur = float(get_audio_duration(str(audio_full)) or 0.0)
        n = max(len(pics), int(dur // full_sched_hold))
        sched = [(pics[i % len(pics)], dur / n) for i in range(n)]
        a = work / f"{slug}_full_today.mp4"
        b = work / f"{slug}_full_motion.mp4"
        report["full"] = {
            "audio_s": round(dur, 1),
            "today_render_s": _render(audio_full, pics[0], a, sched, hook, config.name),
            "motion_render_s": _render(audio_full, pics[0], b, sched, hook, config.name,
                                       clip=best, clip_s=6.0),
        }
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("shows", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seconds", type=float, default=30.0)
    ap.add_argument("--compare", default="",
                    help="slug that also tries grok-imagine-video-1.5 and 1080p")
    ap.add_argument("--full", default="", help="slug to render full length both ways")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    reports = []
    with tempfile.TemporaryDirectory() as td:
        for slug in args.shows:
            models = [("grok-imagine-video-1.5-lite", "720p")]
            if slug == args.compare:
                models += [("grok-imagine-video-1.5-lite", "1080p"),
                           ("grok-imagine-video-1.5", "720p")]
            try:
                reports.append(rehearse(slug, out, Path(td), args.seconds, models,
                                        slug == args.full))
            except Exception as exc:  # noqa: BLE001 — one show never stops the rest
                reports.append({"show": slug, "error": repr(exc)})
                print(f"{slug}: {exc!r}", file=sys.stderr)
            (out / "report.json").write_text(json.dumps(reports, indent=2) + "\n",
                                             encoding="utf-8")
    print(json.dumps(reports, indent=2))
    return 0 if any("error" not in r for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
