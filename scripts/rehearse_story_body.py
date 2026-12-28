#!/usr/bin/env python3
"""Rehearse the story-led long-form body on real episodes. Publishes nothing.

For the newest episode of each show named (or ``slug:episode``), from its
published audio, chapters, transcript and gallery pictures, render the FULL
long-form two ways through the real ``engine.video.build_long_form_video``:

- **today**: the episode's own 16:9 pictures plus the library blend,
  planned by ``engine.visual_reuse.long_form_visual_plan`` as production
  plans it;
- **story body**: ``engine.story_body`` writes the shots (one Grok text
  call), Grok Imagine draws them (about $0.02 each), each story shows only
  its own, and the story labels are on.

Writes to ``--out``: a contact sheet per arm (a frame every ``--every``
seconds, each with its time and chapter), a side-by-side sheet, a 40 s
720p excerpt of each arm from the middle of the longest story, and
``report.json`` (render time, slots, distinct pictures, cost).

    python scripts/rehearse_story_body.py ai_chips mag7:70 --out rehearsal_out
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


def _latest_episode(config) -> int:
    out = ROOT / config.episode.output_dir
    eps = sorted(int(m.group(1)) for p in out.glob("chapters_ep*.json")
                 if (m := re.search(r"chapters_ep(\d+)\.json$", p.name)))
    for ep in reversed(eps):
        if list(out.glob(f"*Ep{ep:03d}_*_transcript.json")):
            return ep
    raise SystemExit(f"{config.slug}: no episode with chapters and a transcript")


def _audio_url(config, episode: int) -> str:
    feed = ROOT / Path(str(config.publishing.rss_file)).name
    if not feed.exists():
        feed = ROOT / f"{config.slug}_podcast.rss"
    text = feed.read_text(encoding="utf-8")
    for item in re.findall(r"<item>(.*?)</item>", text, re.S):
        m = re.search(r"<itunes:episode>(\d+)</itunes:episode>", item)
        if m and int(m.group(1)) == episode:
            url = re.search(r'<enclosure[^>]+url="([^"]+)"', item).group(1)
            return re.sub(r"^https://op3\.dev/e[^/]*/", "https://", url)
    raise SystemExit(f"{config.slug}: ep{episode} not in {feed.name}")


def _hook(config, episode: int) -> str:
    path = ROOT / config.episode.output_dir / "youtube_videos.json"
    try:
        for r in json.loads(path.read_text(encoding="utf-8")).get("videos", []):
            if r.get("episode") == episode and r.get("kind") == "long" and r.get("hook"):
                return str(r["hook"])
    except Exception:  # noqa: BLE001
        pass
    return ""


def _gallery_wide(slug: str, episode: int):
    data = json.loads((ROOT / "site" / "data" / "gallery" / f"{slug}.json")
                      .read_text(encoding="utf-8"))
    rows = [i for i in data.get("images", [])
            if i.get("episode_id") == f"ep{episode:03d}"
            and (i.get("width") or 0) > (i.get("height") or 0)]
    rows.sort(key=lambda i: i.get("generated_at") or "")
    return rows


def _chapter_at(chapters, t: float) -> str:
    title = ""
    for c in chapters:
        if float(c.get("startTime", 0)) <= t:
            title = str(c.get("title") or "")
    return title


def _frame(video: Path, t: float, dest: Path):
    from PIL import Image

    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}",
                    "-i", str(video), "-frames:v", "1", "-vf", "scale=480:-2",
                    str(dest)], check=False)
    return Image.open(dest).convert("RGB") if dest.exists() else None


def _grid(title: str, frames, out: Path, cols: int = 6) -> None:
    from PIL import Image, ImageDraw, ImageFont

    from engine.thumbnail_v2 import FONT_CHIP

    fw, fh, g, cap = 480, 270, 10, 44
    rows = (len(frames) + cols - 1) // cols
    sheet = Image.new("RGB", (g + cols * (fw + g), 60 + rows * (fh + cap + g)),
                      (16, 18, 28))
    d = ImageDraw.Draw(sheet)
    big = ImageFont.truetype(str(FONT_CHIP), 26)
    small = ImageFont.truetype(str(FONT_CHIP), 16)
    d.text((g, 14), title[:150], font=big, fill=(240, 240, 245))
    for k, (t, chap, img) in enumerate(frames):
        x = g + (k % cols) * (fw + g)
        y = 60 + (k // cols) * (fh + cap + g)
        if img is not None:
            sheet.paste(img.resize((fw, fh)), (x, y))
        d.text((x, y + fh + 3), f"{int(t // 60)}:{int(t % 60):02d}", font=small,
               fill=(0, 212, 255))
        d.text((x + 50, y + fh + 3), chap[:52], font=small, fill=(200, 200, 210))
    sheet.save(out, "JPEG", quality=84)


def _pairs(title: str, a, b, out: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    from engine.thumbnail_v2 import FONT_CHIP

    fw, fh, g = 480, 270, 10
    sheet = Image.new("RGB", (g + 2 * (fw + g) + 260, 70 + len(a) * (fh + g)),
                      (16, 18, 28))
    d = ImageDraw.Draw(sheet)
    big = ImageFont.truetype(str(FONT_CHIP), 24)
    small = ImageFont.truetype(str(FONT_CHIP), 16)
    d.text((g, 12), title[:120], font=big, fill=(240, 240, 245))
    d.text((g, 42), "Today", font=small, fill=(200, 200, 210))
    d.text((2 * g + fw, 42), "Story body", font=small, fill=(0, 212, 255))
    for k, ((t, chap, ia), (_t, _c, ib)) in enumerate(zip(a, b)):
        y = 70 + k * (fh + g)
        for j, img in enumerate((ia, ib)):
            if img is not None:
                sheet.paste(img.resize((fw, fh)), (g + j * (fw + g), y))
        d.text((g + 2 * (fw + g), y + 6), f"{int(t // 60)}:{int(t % 60):02d}",
               font=big, fill=(0, 212, 255))
        words, line, yy = chap.split(), "", y + 40
        for w in words:
            if len(line) + len(w) > 24:
                d.text((g + 2 * (fw + g), yy), line, font=small, fill=(200, 200, 210))
                yy += 20
                line = ""
            line = (line + " " + w).strip()
        d.text((g + 2 * (fw + g), yy), line, font=small, fill=(200, 200, 210))
    sheet.save(out, "JPEG", quality=84)


def rehearse(spec: str, out: Path, work: Path, every: float) -> dict:
    from engine import gallery_library, story_body
    from engine.audio import get_audio_duration
    from engine.config import load_config
    from engine.grok_imagine import (
        MODEL_COST_USD,
        build_image_prompts,
        extract_story_headlines,
        fetch_scene_images_grok,
    )
    from engine.http_download import download_to
    from engine.video import build_long_form_video
    from engine.visual_reuse import (
        _shift_words,
        load_transcript_words,
        long_form_visual_plan,
    )

    slug, _, ep_s = spec.partition(":")
    config = load_config(ROOT / "shows" / f"{slug}.yaml")
    episode = int(ep_s) if ep_s else _latest_episode(config)
    odir = ROOT / config.episode.output_dir
    chapters_path = odir / f"chapters_ep{episode:03d}.json"
    chapters = json.loads(chapters_path.read_text(encoding="utf-8"))
    transcript = next(odir.glob(f"*Ep{episode:03d}_*_transcript.json"))
    digest = next((p for p in odir.glob(f"*Ep{episode:03d}_*.md")
                   if not p.name.endswith(("_claims.md",))), None)
    digest_text = digest.read_text(encoding="utf-8") if digest else ""
    hook = _hook(config, episode)
    ew = work / slug
    ew.mkdir(parents=True, exist_ok=True)
    audio = ew / f"ep{episode}.mp3"
    download_to(_audio_url(config, episode), audio, label=f"{slug} ep{episode}")
    dur = float(get_audio_duration(str(audio)) or 0.0)
    offset = float(getattr(config.audio, "voice_intro_delay", 0.0) or 0.0)
    words = _shift_words(load_transcript_words(transcript), offset)
    import run_show  # the production cover lookup
    cover = Path(run_show._show_cover_path(config) or ROOT / "missing-cover.jpg")
    for sub in ("today", "story", "library"):
        (ew / sub).mkdir(parents=True, exist_ok=True)
    report = {"show": slug, "episode": episode, "hook": hook, "audio_s": round(dur, 1)}

    # ---- today: the episode's own pictures + the library, planned as production
    rows = _gallery_wide(slug, episode)
    fresh, ctx = [], {}
    for r in rows:
        got = gallery_library._download_entry({"original_url": r["original_url"]}, ew / "today")
        if got:
            fresh.append(Path(got))
            ctx[Path(got)] = str(r.get("prompt") or "")
    if not fresh:
        raise RuntimeError("no gallery pictures downloaded for the today arm")
    if not cover.exists():
        cover = fresh[0]
    plan_today = long_form_visual_plan(
        config, show_slug=slug, episode_id=f"ep{episode:03d}", hook=hook,
        fresh_scenes=fresh, chapters_path=chapters_path, audio_duration_s=dur,
        digests_dir=ROOT / "digests", fresh_scene_context=ctx,
        transcript_words=load_transcript_words(transcript), transcript_offset_s=offset,
        cache_dir=ew / "library")
    report["today"] = {"fresh": len(fresh), "library": plan_today.get("library_count"),
                       "slots": len(plan_today.get("scene_schedule") or []),
                       "distinct": len({str(p) for p, _ in plan_today.get("scene_schedule") or []})}

    fact_cards = None
    if getattr(config.youtube, "fact_cards_enabled", False):
        from engine.fact_cards import fact_cards_for_episode
        fact_cards = fact_cards_for_episode(transcript, chapters_path)

    def render(name, schedule, overlays):
        dest = ew / f"{slug}_ep{episode}_{name}.mp4"
        t0 = time.monotonic()
        build_long_form_video(audio, cover, dest, scene_schedule=schedule, hook=hook or None,
                              show_name=config.name, chapters_path=chapters_path,
                              fact_cards=fact_cards, overlays=overlays)
        return dest, round(time.monotonic() - t0, 1)

    today_mp4, report["today"]["render_s"] = render(
        "today", plan_today.get("scene_schedule"), None)

    # ---- story body
    class _Cfg:  # force the story arm for the rehearsal
        pass
    forced = _Cfg()
    forced.__dict__.update(config.__dict__)
    yt = type("YT", (), {})()
    yt.__dict__.update(config.youtube.__dict__)
    yt.long_form_story_body = "on"
    forced.youtube = yt
    tracker: dict = {}
    sb = story_body.plan(forced, episode_num=episode, chapters=chapters,
                         audio_duration_s=dur,
                         headlines=extract_story_headlines(digest_text, 12),
                         digest_text=digest_text, hook=hook or "", words=words,
                         tracker=tracker)
    report["story"] = {"variant": sb.variant, "reason": sb.reason,
                       "shots": len(sb.briefs), "model_written": sb.model_written,
                       "briefs": [{"chapter": sb.windows[o].title, "brief": b}
                                  for o, b in zip(sb.owners, sb.briefs)]}
    if not sb.active:
        raise RuntimeError(f"story body inactive: {sb.reason}")
    prompts = build_image_prompts(
        hook=hook, image_queries=list(getattr(config.youtube, "image_queries", []) or []),
        aspect="16:9", count=len(sb.briefs),
        show_descriptor=getattr(config.youtube, "grok_image_descriptor", "photorealistic news photo"),
        per_scene_contexts=[], scene_briefs=list(sb.briefs))
    t0 = time.monotonic()
    model = getattr(config.youtube, "grok_image_model", "grok-imagine-image")
    res = fetch_scene_images_grok(work_dir=ew / "story", episode_num=episode, prompts=prompts,
                                  fallback_cover=cover, aspect="16:9", model=model,
                                  max_workers=4)
    report["story"]["image_s"] = round(time.monotonic() - t0, 1)
    report["story"]["image_cost_usd"] = round(res.cost_usd, 3)
    report["story"]["image_failures"] = res.failures
    report["story"]["per_image_usd"] = MODEL_COST_USD.get(model, 0.0)
    shots = story_body.shot_owner_map(res.scene_set.paths(), sb.owners)
    library = [p for p in (plan_today.get("scene_paths") or []) if Path(p) not in set(fresh)]
    sched = story_body.plan_story_schedule(sb.windows, shots, library, dur, transcript_words=words)
    labels = story_body.story_labels(sb.windows)
    report["story"].update({"slots": len(sched), "distinct": len({str(p) for p, _ in sched}),
                            "labels": labels})
    story_mp4, report["story"]["render_s"] = render(
        "story", sched, {"story_labels": labels} if labels else None)

    # ---- sheets and excerpts
    chs = chapters.get("chapters", chapters)
    times = [t for t in (x * every + every / 2 for x in range(int(dur // every))) if t < dur - 2]
    fa = [(t, _chapter_at(chs, t), _frame(today_mp4, t, ew / f"a_{t:.0f}.jpg")) for t in times]
    fb = [(t, _chapter_at(chs, t), _frame(story_mp4, t, ew / f"b_{t:.0f}.jpg")) for t in times]
    head = f"{config.name} Ep {episode}"
    _grid(f"{head} · TODAY · a frame every {every:.0f} s · {report['today']['distinct']} pictures",
          fa, out / f"{slug}_ep{episode}_today_sheet.jpg")
    _grid(f"{head} · STORY BODY · a frame every {every:.0f} s · {report['story']['distinct']} pictures",
          fb, out / f"{slug}_ep{episode}_story_sheet.jpg")
    longest = max(sb.windows, key=lambda w: w.length if w.shots else 0)
    mid = [(t, c, a, b) for (t, c, a), (_t, _c, b) in zip(fa, fb)
           if longest.start - every <= t <= longest.end + every]
    _pairs(f"{head} · {longest.title[:70]}", [(t, c, a) for t, c, a, _b in mid],
           [(t, c, b) for t, c, _a, b in mid], out / f"{slug}_ep{episode}_pairs.jpg")
    s0 = max(0.0, longest.start + longest.length / 2 - 20)
    for name, src in (("today", today_mp4), ("story", story_mp4)):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{s0:.1f}", "-i", str(src),
                        "-t", "40", "-vf", "scale=1280:-2", "-c:v", "libx264", "-crf", "26",
                        "-preset", "veryfast", "-c:a", "aac", "-b:a", "96k",
                        str(out / f"{slug}_ep{episode}_{name}_excerpt.mp4")], check=False)
    report["excerpt_start_s"] = round(s0, 1)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("shows", nargs="+", help="slug or slug:episode")
    ap.add_argument("--out", required=True)
    ap.add_argument("--every", type=float, default=20.0)
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    reports = []
    with tempfile.TemporaryDirectory() as td:
        for spec in args.shows:
            try:
                reports.append(rehearse(spec, out, Path(td), args.every))
            except Exception as exc:  # noqa: BLE001 — one show never stops the rest
                import traceback
                traceback.print_exc()
                reports.append({"show": spec, "error": repr(exc)})
            (out / f"report_{spec.replace(':', '_')}.json").write_text(
                json.dumps(reports[-1], indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps(reports, indent=2, default=str))
    return 0 if any("error" not in r for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
