#!/usr/bin/env python3
"""Rehearse the Nov 29 2026 video builds on real episodes. Publishes nothing.

For the newest episode of each show named, from its own committed record and
its gallery pictures:

- the long-form thumbnail as it ships today (v1), the redesign over the same
  scene, and the redesign over one picture drawn for the headline
  (``grok-imagine-image-quality``, $0.05);
- the hook Short's motion clip animated from the Short's own first scene on
  ``grok-imagine-video-1.5`` and on ``grok-imagine-video-1.5-lite`` (4 s at
  720p: $0.57 and $0.13 with the input image), beside the text-to-video
  clip in production today (``grok-imagine-video``, $0.28) for comparison.

Writes one contact sheet per show (thumbnails on top, four frames of each
clip under them) and ``report.json`` to ``--out``; with R2 credentials the
clips go to ``video/<slug>/rehearsal/`` so they can be watched (nothing
links them, and the nightly prune removes them).

    python scripts/rehearse_video_builds.py tesla spacex fascinating_frontiers --out rehearsals/x
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MODELS = ("grok-imagine-video-1.5", "grok-imagine-video-1.5-lite",
          "grok-imagine-video")


def _download(url: str, dest: Path) -> Path:
    """A gallery original through the gallery's own fetcher.

    Originals sit behind the gallery's gate and 403 from a runner; the
    fetcher reads them from the gallery bucket with the R2 keys.
    """
    from engine import gallery_library

    got = gallery_library._download_entry({"original_url": url}, dest.parent)
    if got is None:
        raise RuntimeError(f"could not fetch {url}")
    return Path(got)


def _episode_pictures(slug: str):
    """``(episode_id, title, long_url, short_url)`` for the newest episode."""
    data = json.loads((ROOT / "site" / "data" / "gallery" / f"{slug}.json")
                      .read_text(encoding="utf-8"))
    imgs = [i for i in data.get("images", []) if i.get("episode_id")]
    imgs.sort(key=lambda i: (i.get("episode_date") or "", i.get("generated_at") or ""),
              reverse=True)
    for ep in dict.fromkeys(i["episode_id"] for i in imgs):
        own = sorted((i for i in imgs if i["episode_id"] == ep),
                     key=lambda i: i.get("generated_at") or "")
        wide = [i for i in own if (i.get("width") or 0) > (i.get("height") or 0)]
        tall = [i for i in own if (i.get("height") or 0) > (i.get("width") or 0)]
        if wide and tall:
            return ep, own[0].get("episode_title") or "", wide[0]["original_url"], tall[0]["original_url"]
    raise SystemExit(f"{slug}: no episode with both a wide and a tall picture")


def _long_title(config, episode: int) -> str:
    path = ROOT / config.episode.output_dir / "youtube_videos.json"
    try:
        for row in json.loads(path.read_text(encoding="utf-8")).get("videos", []):
            if row.get("episode") == episode and row.get("kind") == "long":
                return str(row.get("title") or "")
    except Exception:  # noqa: BLE001
        pass
    return ""


def _frames(clip: Path, out_dir: Path, n: int = 4):
    from PIL import Image

    dur = 4.0
    try:
        dur = float(subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(clip)], text=True).strip() or 4.0)
    except Exception:  # noqa: BLE001
        pass
    frames = []
    for k in range(n):
        t = min(dur - 0.05, dur * k / (n - 1)) if n > 1 else 0.0
        f = out_dir / f"{clip.stem}_f{k}.jpg"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{max(0.0, t):.2f}",
                        "-i", str(clip), "-frames:v", "1", str(f)], check=False)
        if f.exists():
            frames.append(Image.open(f).convert("RGB"))
    return frames, dur


def _sheet(title: str, thumbs, clip_rows, out: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    from engine.thumbnail_v2 import FONT_CHIP

    tw, th = 640, 360
    fw, fh = 202, 360
    g = 24
    cols = max(3, len(thumbs))
    width = max(cols * (tw + g) + g, 4 * (fw + g) + g + 300)
    height = 70 + (th + 60) + len(clip_rows) * (fh + 60) + g
    sheet = Image.new("RGB", (width, height), (16, 18, 28))
    d = ImageDraw.Draw(sheet)
    big = ImageFont.truetype(str(FONT_CHIP), 34)
    small = ImageFont.truetype(str(FONT_CHIP), 22)
    d.text((g, 18), title, font=big, fill=(240, 240, 245))
    y = 70
    for i, (label, img) in enumerate(thumbs):
        x = g + i * (tw + g)
        d.text((x, y), label, font=small, fill=(200, 200, 210))
        if img is not None:
            sheet.paste(img.resize((tw, th)), (x, y + 32))
    y += th + 60
    for label, frames in clip_rows:
        d.text((g, y), label, font=small, fill=(200, 200, 210))
        for k, fr in enumerate(frames):
            fr = fr.copy()
            fr.thumbnail((fw, fh))
            sheet.paste(fr, (g + k * (fw + g), y + 32))
        y += fh + 60
    sheet.save(out, "JPEG", quality=86)


def rehearse(slug: str, out: Path, work: Path, *, models=MODELS,
             clips_only: bool = False) -> dict:
    from PIL import Image

    from engine import thumbnail_v2 as t2
    from engine.config import load_config
    from engine.publisher import generate_episode_thumbnail
    from engine.youtube_titles import generate_title_bundle

    config = load_config(ROOT / "shows" / f"{slug}.yaml")
    ep_id, ep_title, long_url, short_url = _episode_pictures(slug)
    episode = int(ep_id.lstrip("ep"))
    hook = ep_title.split(":", 1)[-1].strip()
    title = _long_title(config, episode) or hook
    wide = _download(long_url, work / f"{slug}_wide{Path(long_url).suffix}")
    tall = _download(short_url, work / f"{slug}_tall{Path(short_url).suffix}")

    bundle = generate_title_bundle(hook=hook, digest_text=hook, show_name=config.name,
                                   episode_num=episode)
    punch = bundle.get("punch_text") or ""
    subject = bundle.get("subject_text") or ""
    report = {"show": slug, "episode": episode, "title": title, "hook": hook,
              "subject": subject, "punch": punch, "clips": {}}

    thumbs = []
    if clips_only:
        # Dec 1 2026: the hook-Short clip alone (the thumbnails are live).
        return _clip_rows_and_sheet(slug, config, episode, title, hook, tall,
                                    out, work, report, thumbs, models)
    v1 = work / f"{slug}_v1.jpg"
    generate_episode_thumbnail(wide, episode_num=episode, date_str="",
                               output_path=v1, hook=hook, show_name=config.name,
                               punch_text=punch)
    thumbs.append(("Today (v1)", Image.open(v1).convert("RGB") if v1.exists() else None))
    lines = t2.thumbnail_lines(subject, punch)
    color = t2.show_color(slug)
    v2s = t2.render(wide, work / f"{slug}_v2_scene.jpg", subject=lines[0],
                    payoff=lines[1], show_name=config.name, color=color)
    thumbs.append(("v2 on the episode's own scene", Image.open(v2s).convert("RGB")))
    head, cost = t2.generate_headline_image(work, episode, title=title, hook=hook,
                                            descriptor=str(getattr(
                                                config.youtube, "grok_image_descriptor", "") or ""))
    report["headline_image_cost_usd"] = cost
    if head is not None:
        v2h = t2.render(head, work / f"{slug}_v2_headline.jpg", subject=lines[0],
                        payoff=lines[1], show_name=config.name, color=color, side="left")
        thumbs.append(("v2 on a picture drawn for the headline", Image.open(v2h).convert("RGB")))
        Image.open(v2h).save(out / v2h.name, "JPEG", quality=90)
    for p in (v1, v2s):
        if p.exists():
            Image.open(p).save(out / p.name, "JPEG", quality=90)

    return _clip_rows_and_sheet(slug, config, episode, title, hook, tall,
                                out, work, report, thumbs, models)


def _clip_rows_and_sheet(slug, config, episode, title, hook, tall, out, work,
                         report, thumbs, models):
    from PIL import Image

    from engine import hook_short_motion as hm
    from engine.grok_video_clips import generate_short_clips

    brief = hook
    clip_rows = [("Today: the Short's first scene (still)", [Image.open(tall).convert("RGB")])]
    for model in models:
        i2v = model != "grok-imagine-video"
        clips = generate_short_clips(
            work_dir=work / model, episode_num=episode, contexts=[brief], hook=hook,
            show_config=config, count=1, seconds=4, resolution="720p", aspect="9:16",
            budget_s=420,
            prompt_override=(hm.animate_prompt(brief, hook) if i2v
                             else hm.motion_prompt(brief, hook)),
            model=model, image_path=tall if i2v else None)
        entry = {"cost_usd": clips.total_cost_usd, "failures": clips.failures}
        if clips.paths:
            clip = Path(clips.paths[0])
            frames, dur = _frames(clip, work)
            entry["seconds"] = round(dur, 2)
            label = (f"{model} ({'animates the scene' if i2v else 'text to video, today'})"
                     f" ${clips.total_cost_usd:.2f}")
            clip_rows.append((label, frames))
            url = _maybe_upload(clip, config, f"ep{episode:03d}_{model}.mp4")
            if url:
                entry["url"] = url
        report["clips"][model] = entry
        if clips.paths:
            import shutil
            shutil.copy(clip, out / f"{slug}_ep{episode:03d}_{model}.mp4")

    _sheet(f"{config.name} — Ep {episode}: {title}", thumbs, clip_rows,
           out / f"{slug}_sheet.jpg")
    return report


def _maybe_upload(clip: Path, config, name: str) -> str:
    try:
        from engine.storage import upload_to_r2

        storage = config.storage
        env = {k: os.getenv(getattr(storage, k, ""), "") for k in
               ("endpoint_env", "access_key_env", "secret_key_env")}
        if not all(env.values()):
            return ""
        return upload_to_r2(
            clip, f"video/{config.slug}/rehearsal/{name}", bucket=storage.bucket,
            endpoint_url=env["endpoint_env"], access_key=env["access_key_env"],
            secret_key=env["secret_key_env"], public_base_url=storage.public_base_url,
            content_type="video/mp4") or ""
    except Exception as exc:  # noqa: BLE001
        print(f"upload failed: {exc}", file=sys.stderr)
        return ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("shows", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--models", default=",".join(MODELS),
                    help="comma-separated clip models (default: all three)")
    ap.add_argument("--clips-only", action="store_true",
                    help="only the hook-Short clip, no thumbnails")
    args = ap.parse_args(argv)
    models = tuple(m.strip() for m in args.models.split(",") if m.strip())
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    reports = []
    with tempfile.TemporaryDirectory() as td:
        for slug in args.shows:
            try:
                reports.append(rehearse(slug, out, Path(td), models=models,
                                       clips_only=args.clips_only))
            except Exception as exc:  # noqa: BLE001 — one show never stops the rest
                reports.append({"show": slug, "error": repr(exc)})
                print(f"{slug}: {exc!r}", file=sys.stderr)
    (out / "report.json").write_text(json.dumps(reports, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(reports, indent=2))
    return 0 if any("error" not in r for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
