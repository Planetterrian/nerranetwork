#!/usr/bin/env python3
"""Rehearse the scene-pairing fix (Dec 1 2026) on real episodes: the
long-form picture plan as shipped, against the plan with each picture keyed
on the story its brief was written for (and one brief per story).

Before: the episode's own gallery pictures, keyed as production keyed them
(brief i on headline i). After: briefs written again by the fixed
``engine.scene_briefs.generate_scene_briefs`` (one Grok text call), new
pictures for them, keyed on ``stories_out``. Both plans go through the real
``long_form_visual_plan``; the sheets are drawn from the plans (no video
render). Publishes nothing. About $0.16 of images an episode.

    python scripts/rehearse_scene_pairing.py tesla:679 fascinating_frontiers:269 --out out
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import rehearse_story_body as rs  # noqa: E402


def _at(schedule, t):
    acc = 0.0
    for p, h in schedule:
        if acc <= t < acc + h:
            return p
        acc += h
    return schedule[-1][0] if schedule else None


def rehearse(spec: str, out: Path, work: Path, every: float) -> dict:
    from PIL import Image

    import run_show
    from engine import gallery_library
    from engine.config import load_config
    from engine.grok_imagine import (
        build_image_prompts,
        extract_story_headlines,
        fetch_scene_images_grok,
    )
    from engine.scene_briefs import essay_section_leads, generate_scene_briefs
    from engine.visual_reuse import _shift_words, load_transcript_words, long_form_visual_plan

    slug, _, ep_s = spec.partition(":")
    config = load_config(ROOT / "shows" / f"{slug}.yaml")
    episode = int(ep_s) if ep_s else rs._latest_episode(config)
    odir = ROOT / config.episode.output_dir
    chapters_path = odir / f"chapters_ep{episode:03d}.json"
    chapters = json.loads(chapters_path.read_text(encoding="utf-8"))
    chs = chapters.get("chapters", chapters) if isinstance(chapters, dict) else chapters
    transcript = next(odir.glob(f"*Ep{episode:03d}_*_transcript.json"))
    digest = next((p for p in odir.glob(f"*Ep{episode:03d}_*.md")), None)
    digest_text = digest.read_text(encoding="utf-8") if digest else ""
    offset = float(getattr(config.audio, "voice_intro_delay", 0.0) or 0.0)
    raw_words = load_transcript_words(transcript)
    words = _shift_words(raw_words, offset)
    dur = (words[-1]["end"] if words else 600.0) + 25.0
    hook = rs._hook(config, episode)
    yt = config.youtube
    desc = getattr(yt, "grok_image_descriptor", "photorealistic news photo")
    ew = work / slug
    for sub in ("before", "after", "library"):
        (ew / sub).mkdir(parents=True, exist_ok=True)

    heads = extract_story_headlines(digest_text, max_count=12)
    if len(heads) < 6:
        for lead in essay_section_leads(digest_text, max_n=4):
            if lead not in heads:
                heads.append(lead)
    report = {"show": slug, "episode": episode, "hook": hook, "headlines": heads}

    # ---- before: the shipped pictures, keyed as production keyed them
    before_ctx, before = {}, []
    for i, r in enumerate(rs._gallery_wide(slug, episode)):
        got = gallery_library._download_entry({"original_url": r["original_url"]}, ew / "before")
        if not got:
            continue
        prompt = str(r.get("prompt") or "")
        brief = prompt.split(", " + desc)[0]
        story = heads[i] if i < len(heads) else ""
        before.append(Path(got))
        before_ctx[Path(got)] = f"{story} {brief} {prompt}"
    if not before:
        raise RuntimeError("no gallery pictures for the before arm")
    report["before"] = [{"keyed_on": (heads[i] if i < len(heads) else ""),
                         "picture": str(r.get("prompt") or "")[:160]}
                        for i, r in enumerate(rs._gallery_wide(slug, episode))]

    def plan(fresh, ctx):
        return long_form_visual_plan(
            config, show_slug=slug, episode_id=f"ep{episode:03d}", hook=hook,
            fresh_scenes=fresh, chapters_path=chapters_path, audio_duration_s=dur,
            digests_dir=ROOT / "digests", fresh_scene_context=ctx,
            transcript_words=raw_words, transcript_offset_s=offset,
            cache_dir=ew / "library").get("scene_schedule") or []

    sched_before = plan(before, before_ctx)

    # ---- after: briefs again through the fixed path, new pictures, new keys
    stories: list = []
    tracker: dict = {}
    briefs = generate_scene_briefs(
        heads, hook=hook, show_name=config.name, show_descriptor=desc,
        max_n=int(getattr(yt, "scenes_per_episode", 8) or 8),
        enabled=bool(getattr(yt, "scene_briefs_enabled", True)),
        tracker=tracker, stories_out=stories)
    prompts = build_image_prompts(
        hook=hook, image_queries=list(getattr(yt, "image_queries", []) or []),
        aspect="16:9",
        count=max(4, min(int(getattr(yt, "scenes_per_episode", 8) or 8), len(briefs) or 8)),
        show_descriptor=desc, per_scene_contexts=heads, scene_briefs=briefs)
    cover = Path(run_show._show_cover_path(config) or before[0])
    res = fetch_scene_images_grok(
        work_dir=ew / "after", episode_num=episode, prompts=prompts,
        fallback_cover=cover, aspect="16:9",
        model=getattr(yt, "grok_image_model", "grok-imagine-image"), max_workers=4)
    import re
    after_ctx, after = {}, []
    for sp in res.scene_set.paths():
        m = re.match(r"grok_(\d+)\.", Path(sp).name)
        if not m or int(m.group(1)) >= len(prompts):
            continue
        i = int(m.group(1))
        ctx = prompts[i]
        if i < len(briefs):
            ctx = f"{stories[i] if i < len(stories) else ''} {briefs[i]} {ctx}"
        after.append(Path(sp))
        after_ctx[Path(sp)] = ctx
    sched_after = plan(after, after_ctx)
    report["after"] = {"briefs": [{"story": s, "brief": b} for s, b in zip(stories, briefs)],
                       "image_cost_usd": round(res.cost_usd, 3), "failures": res.failures}

    # ---- sheets from the plans
    times = [t for t in (x * every + every / 2 for x in range(int(dur // every))) if t < dur - 2]

    def frames(sched):
        outl = []
        for t in times:
            p = _at(sched, t)
            img = Image.open(p).convert("RGB") if p and Path(p).exists() else None
            outl.append((t, rs._chapter_at(chs, t), img))
        return outl

    fa, fb = frames(sched_before), frames(sched_after)
    head = f"{config.name} Ep {episode}"
    rs._grid(f"{head} · BEFORE (as shipped) · a frame every {every:.0f} s", fa,
             out / f"{slug}_ep{episode}_before_sheet.jpg")
    rs._grid(f"{head} · AFTER (each picture on its own story) · a frame every {every:.0f} s",
             fb, out / f"{slug}_ep{episode}_after_sheet.jpg")
    rs._pairs(f"{head} · before | after", fa[: min(len(fa), 20)], fb[: min(len(fb), 20)],
              out / f"{slug}_ep{episode}_pairs.jpg")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("shows", nargs="+")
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
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                reports.append({"show": spec, "error": repr(exc)})
            (out / f"report_{spec.replace(':', '_')}.json").write_text(
                json.dumps(reports[-1], indent=2, default=str) + "\n", encoding="utf-8")
    return 0 if any("error" not in r for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
