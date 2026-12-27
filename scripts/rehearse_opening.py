#!/usr/bin/env python3
"""Rehearse the long-form's opening and pacing on real episodes. Publishes nothing.

For each show named (or ``slug:episode``) this renders the EN long-form the
way the video job renders it today (``run_show._long_form_source`` for the
map-cut arm, the gallery pictures planned by
``engine.visual_reuse.long_form_visual_plan``, the fact cards with the
show's label mode, ``run_show._long_form_overlays`` for the "Coming up" card
and the subscribe pill) and writes to ``--out``:

- ``<slug>_ep<n>_opening.jpg``: a frame every second for the first 40 s,
  each with what is being SAID at that second (the transcript words);
- ``<slug>_ep<n>_opening.mp4``: the first 45 s at 720p, with sound;
- ``<slug>_ep<n>_report.json``: render time, the picture changes over the
  whole video (``ffmpeg`` scene detection), the gaps between them, the
  longest stretch with no change, and the first-40 s timeline of what is on
  screen against what is said.

No story-body arm, no motion opening (both are switched per episode in
production and measured by their own A/Bs). Costs the fact-label call where
a show uses it (under a cent) and nothing else.

    python scripts/rehearse_opening.py ai_chips mag7 --out rehearsal_out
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

OPENING_S = 40
SCENE_THRESHOLD = 0.15


def scene_changes(video: Path, threshold: float = SCENE_THRESHOLD) -> list:
    """Seconds at which the picture changes, by ffmpeg's scene score."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(video), "-an", "-vf",
         f"scale=320:-2,select='gt(scene,{threshold})',showinfo", "-f", "null", "-"],
        capture_output=True, text=True, check=False)
    out: list = []
    for m in re.finditer(r"pts_time:([0-9.]+)", proc.stderr):
        t = round(float(m.group(1)), 2)
        if not out or t - out[-1] > 0.8:   # one dissolve is one change
            out.append(t)
    return out


def pacing(changes: list, duration: float, chapters: list) -> dict:
    edges = [0.0] + [c for c in changes if 0 < c < duration] + [duration]
    gaps = [round(b - a, 2) for a, b in zip(edges, edges[1:]) if b > a]
    gaps_sorted = sorted(gaps)
    longest = max(range(len(gaps)), key=lambda i: gaps[i]) if gaps else None
    per_chapter = []
    for i, c in enumerate(chapters):
        s = float(c.get("startTime", 0))
        e = float(chapters[i + 1].get("startTime", duration)) if i + 1 < len(chapters) else duration
        n = len([x for x in changes if s <= x < e])
        per_chapter.append({"title": str(c.get("title") or "")[:80], "start": round(s, 1),
                            "length_s": round(e - s, 1), "changes": n,
                            "seconds_per_change": round((e - s) / max(1, n), 1)})
    return {
        "changes": len(changes),
        "median_gap_s": gaps_sorted[len(gaps_sorted) // 2] if gaps_sorted else None,
        "p90_gap_s": gaps_sorted[int(len(gaps_sorted) * 0.9)] if gaps_sorted else None,
        "longest_gap_s": gaps[longest] if longest is not None else None,
        "longest_gap_at_s": round(edges[longest], 1) if longest is not None else None,
        "first_change_s": changes[0] if changes else None,
        "changes_first_30s": len([c for c in changes if c < 30]),
        "per_chapter": per_chapter,
    }


def spoken_at(words: list, t: float, span: float = 1.0) -> str:
    return " ".join(str(w.get("word", "")).strip() for w in words
                    if t <= float(w.get("start", 0)) < t + span)


def opening_sheet(title: str, video: Path, words: list, out: Path, work: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    from engine.thumbnail_v2 import FONT_CHIP

    cols, fw, fh, g, cap = 5, 384, 216, 8, 58
    rows = (OPENING_S + cols - 1) // cols
    sheet = Image.new("RGB", (g + cols * (fw + g), 56 + rows * (fh + cap + g)), (16, 18, 28))
    d = ImageDraw.Draw(sheet)
    big = ImageFont.truetype(str(FONT_CHIP), 24)
    small = ImageFont.truetype(str(FONT_CHIP), 14)
    d.text((g, 14), title[:160], font=big, fill=(240, 240, 245))
    for k in range(OPENING_S):
        t = k + 0.5
        dest = work / f"o_{k:02d}.jpg"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(video),
                        "-frames:v", "1", "-vf", f"scale={fw}:-2", str(dest)], check=False)
        x = g + (k % cols) * (fw + g)
        y = 56 + (k // cols) * (fh + cap + g)
        if dest.exists():
            sheet.paste(Image.open(dest).convert("RGB").resize((fw, fh)), (x, y))
        d.text((x, y + fh + 2), f"0:{k:02d}", font=small, fill=(0, 212, 255))
        said = spoken_at(words, float(k))
        line1, line2 = said[:52], said[52:104]
        d.text((x + 36, y + fh + 2), line1, font=small, fill=(210, 210, 220))
        d.text((x, y + fh + 20), line2, font=small, fill=(210, 210, 220))
    sheet.save(out, "JPEG", quality=84)


def rehearse(spec: str, out: Path, work: Path) -> dict:
    import run_show
    from engine import gallery_library
    from engine.audio import get_audio_duration
    from engine.config import load_config
    from engine.http_download import download_to
    from engine.video import build_long_form_video
    from engine.visual_reuse import load_transcript_words, long_form_visual_plan
    from scripts.rehearse_story_body import _audio_url, _gallery_wide, _hook, _latest_episode

    slug, _, ep_s = spec.partition(":")
    config = load_config(ROOT / "shows" / f"{slug}.yaml")
    episode = int(ep_s) if ep_s else _latest_episode(config)
    odir = ROOT / config.episode.output_dir
    chapters_path = odir / f"chapters_ep{episode:03d}.json"
    transcript = next(odir.glob(f"*Ep{episode:03d}_*_transcript.json"))
    hook = _hook(config, episode)
    ew = work / slug
    (ew / "today").mkdir(parents=True, exist_ok=True)
    (ew / "library").mkdir(parents=True, exist_ok=True)
    audio = ew / f"ep{episode}.mp3"
    download_to(_audio_url(config, episode), audio, label=f"{slug} ep{episode}")
    result: dict = {}
    audio, tx, chapters_path = run_show._long_form_source(
        config, episode, audio, transcript, chapters_path, ew, result)
    tx = Path(tx)
    dur = float(get_audio_duration(str(audio)) or 0.0)
    offset = float(getattr(config.audio, "voice_intro_delay", 0.0) or 0.0)
    report = {"show": slug, "episode": episode, "hook": hook, "audio_s": round(dur, 1),
              "map_arm": result.get("long_form_map_arm"),
              "map_cut_s": result.get("long_form_map_cut_s")}
    cover = Path(run_show._show_cover_path(config) or ROOT / "missing-cover.jpg")
    fresh, ctx = [], {}
    for r in _gallery_wide(slug, episode):
        got = gallery_library._download_entry({"original_url": r["original_url"]}, ew / "today")
        if got:
            fresh.append(Path(got))
            ctx[Path(got)] = str(r.get("prompt") or "")
    if not fresh:
        raise RuntimeError("no gallery pictures downloaded")
    if not cover.exists():
        cover = fresh[0]
    words = load_transcript_words(tx)
    plan = long_form_visual_plan(
        config, show_slug=slug, episode_id=f"ep{episode:03d}", hook=hook,
        fresh_scenes=fresh, chapters_path=chapters_path, audio_duration_s=dur,
        digests_dir=ROOT / "digests", fresh_scene_context=ctx,
        transcript_words=words, transcript_offset_s=offset, cache_dir=ew / "library")
    fact_cards = None
    if getattr(config.youtube, "fact_cards_enabled", False):
        from engine.fact_cards import fact_cards_for_episode
        fact_cards = fact_cards_for_episode(tx, chapters_path)
        try:
            from engine import fact_labels
            if fact_cards and fact_labels.mode(config) == "model":
                fact_cards, _ = fact_labels.label_cards(fact_cards, words,
                                                        show_name=config.name, tracker={})
        except Exception as exc:  # noqa: BLE001
            report["fact_label_error"] = repr(exc)
    overlays = run_show._long_form_overlays(config, transcript_path=tx, episode_s=dur,
                                            result=result)
    report["overlays"] = {k: result.get(k) for k in ("long_form_rundown_items", "long_form_rundown_absent",
                                                     "long_form_subscribe_pills")}
    report["fact_cards"] = [{"t": round(float(c[0]), 1), "figure": c[1], "label": c[2]}
                            for c in (fact_cards or [])]
    dest = ew / f"{slug}_ep{episode}.mp4"
    t0 = time.monotonic()
    build_long_form_video(audio, cover, dest, scene_schedule=plan.get("scene_schedule"),
                          broll_clips=plan.get("broll_clips"), hook=hook or None,
                          show_name=config.name, chapters_path=chapters_path,
                          fact_cards=fact_cards, overlays=overlays)
    report["render_s"] = round(time.monotonic() - t0, 1)
    sched, at = [], 0.0
    for p, hold in plan.get("scene_schedule") or []:
        sched.append({"start": round(at, 1), "hold_s": round(float(hold), 1),
                      "picture": Path(str(p)).name})
        at += float(hold)
    report["schedule"] = sched
    vdur = float(get_audio_duration(str(dest)) or dur)
    chs = json.loads(Path(chapters_path).read_text(encoding="utf-8"))
    chs = chs.get("chapters", chs) if isinstance(chs, dict) else chs
    changes = scene_changes(dest)
    report["pacing"] = pacing(changes, vdur, chs)
    report["opening_changes_s"] = [c for c in changes if c < OPENING_S]
    report["opening_said"] = [{"s": k, "said": spoken_at(words, float(k))} for k in range(OPENING_S)]
    opening_sheet(f"{config.name} Ep {episode} · first {OPENING_S} s · map {report['map_arm'] or 'n/a'}"
                  f" · changes at {report['opening_changes_s']}",
                  dest, words, out / f"{slug}_ep{episode}_opening.jpg", ew)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(dest), "-t", "45",
                    "-vf", "scale=1280:-2", "-c:v", "libx264", "-crf", "26", "-preset", "veryfast",
                    "-c:a", "aac", "-b:a", "96k", str(out / f"{slug}_ep{episode}_opening.mp4")],
                   check=False)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("shows", nargs="+", help="slug or slug:episode")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    reports = []
    with tempfile.TemporaryDirectory() as td:
        for spec in args.shows:
            try:
                reports.append(rehearse(spec, out, Path(td)))
            except Exception as exc:  # noqa: BLE001 — one show never stops the rest
                import traceback
                traceback.print_exc()
                reports.append({"show": spec, "error": repr(exc)})
            (out / f"report_{spec.replace(':', '_')}.json").write_text(
                json.dumps(reports[-1], indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps([{k: r.get(k) for k in ("show", "episode", "map_arm", "pacing", "error")}
                      for r in reports], indent=2, default=str))
    return 0 if any("error" not in r for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
