#!/usr/bin/env python3
"""Try the picture editor of the long videos on past episodes, before a change
to it ships.

``engine/story_body.py`` asks one text call for every scene of a long video,
each written from the words it plays over. Its two failures on Dec 28 2026
could only be seen in a rendered rehearsal of half an hour: an answer that held
ten scenes for 22 places, and scenes that drifted into science fiction on a
newer picture model. This bench runs that step alone, on the committed
transcript, chapters and digest of past episodes, in about two minutes and for
about a cent an episode. For each it prints how many scenes the first answer
held, how many were asked for again, how many are the writer's own in the end,
and every scene beside the words it is shown over, then the scenes of its hook
Short. Read the scenes against those words; the counts only say where to look.

    python scripts/scene_bench.py                               # the shows below, 2 each
    python scripts/scene_bench.py --episodes spacex:203,omni_view:278
    python scripts/scene_bench.py --shows mag7,tesla --last 3 --quiet

Prints to the log only and writes nothing. Needs GROK_API_KEY (Actions "Scene
bench"; a push to a session branch that touches the step runs it).
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

#: Every shape an episode has: news shows with many stories, the two narrative
#: shows told in one, and the show on the newer picture model.
SHOWS = ("fascinating_frontiers", "spacex", "tesla", "omni_view", "mag7", "ai_chips",
         "models_agents", "planetterrian", "first_principles", "unintended_consequences")


def _folder(config) -> Path:
    return ROOT / config.episode.output_dir


def latest(show: str, last: int) -> List[int]:
    from engine.config import load_config

    folder = _folder(load_config(str(ROOT / "shows" / f"{show}.yaml")))
    found = sorted(int(re.search(r"ep(\d+)", p.name).group(1))
                   for p in folder.glob("chapters_ep*.json"))
    return found[-last:]


class Calls:
    """The writer's raw answers, by thread: one episode runs in one."""

    def __init__(self, call):
        self._call, self._mine = call, threading.local()

    def start(self) -> None:
        self._mine.answers = []

    def __call__(self, prompt, **kw):
        began = time.monotonic()
        text, meta = self._call(prompt, **kw)
        self.answers.append((text, time.monotonic() - began))
        return text, meta

    @property
    def answers(self) -> List[Tuple[str, float]]:
        if not hasattr(self._mine, "answers"):
            self.start()
        return self._mine.answers


def short(config, heard: Path, words: list, digest: str, hook: str) -> List[str]:
    """The hook Short's scenes, as the video job asks for them: every dub of the
    Short shows these pictures, and the Russian ones are the network's most
    watched videos."""
    from engine import short_from_long
    from engine import short_storyboard as boards
    from engine.grok_imagine import extract_story_headlines
    from engine.scene_briefs import house_style
    from engine.short_furniture import episode_map_cut

    if short_from_long.enabled(config):
        return ["  THE SHORT: shown in the long video's pictures, nothing written"]
    begin, end = episode_map_cut(heard) or (0.0, 0.0)
    told = [w if w["start"] < end else
            {**w, "start": w["start"] - (end - begin), "end": w["end"] - (end - begin)}
            for w in words if not begin <= w["start"] < end]
    board = boards.make_board(
        told, 0.0, float(config.youtube.short_duration_seconds or 35.0), boards.HOOK_PICTURES,
        end_card_s=boards.end_card_seconds(config), digest_text=digest, hook=hook,
        headlines=extract_story_headlines(digest, 12), show_name=config.name,
        show_descriptor=house_style(config.youtube, ""))
    if board is None:
        return ["  THE SHORT: not written"]
    return ["  THE SHORT"] + [f"     0.{i} {scene}\n          <- {beat.text[:150]}"
                              for i, (scene, beat) in enumerate(zip(board.scenes, board.beats), 1)]


def bench(show: str, episode: int, calls: Calls, quiet: bool) -> dict:
    from engine import story_body
    from engine.caption_text import captioned_transcript
    from engine.config import load_config
    from engine.grok_imagine import extract_story_headlines
    from engine.visual_reuse import _shift_words, load_transcript_words

    config = load_config(str(ROOT / "shows" / f"{show}.yaml"))
    config.youtube.long_form_story_body = "on"          # both arms are read
    folder, tag = _folder(config), f"Ep{episode:03d}_"
    chapters = json.loads((folder / f"chapters_ep{episode:03d}.json").read_text("utf-8"))
    digest = next(p for p in sorted(folder.glob(f"*{tag}*.md"))).read_text("utf-8")
    heard = next(folder.glob(f"*{tag}*_transcript.json"))
    script = next(folder.glob(f"*{tag}*_reader.txt")).read_text("utf-8")
    with tempfile.TemporaryDirectory() as tmp:   # in the script's words, as the video job reads them
        words = load_transcript_words(captioned_transcript(heard, script, tmp)[0])
    line = re.search(r"\*\*HOOK:\*\*\s*(.+)", digest)
    hook = line.group(1).strip() if line else re.split(r"(?<=[.!?])\s", script.strip(), maxsplit=1)[0]
    calls.start()
    out = story_body.plan(
        config, episode_num=episode, chapters=chapters,
        audio_duration_s=chapters["chapters"][-1]["endTime"],
        headlines=extract_story_headlines(digest, 12), digest_text=digest,
        hook=hook,
        words=_shift_words(words, float(config.audio.voice_intro_delay or 0)))
    told = [w for w in out.windows if w.shots]
    counts = [w.shots for w in told]
    firsts = story_body._by_number(calls.answers[0][0], counts) if calls.answers else {}
    lines = [
        f"== {show} Ep{episode} · {len(told)} stories, {len(out.briefs)} pictures · "
        f"first answer {len(firsts)} scenes · {len(calls.answers)} call(s), "
        + ", ".join(f"{s:.0f} s" for _t, s in calls.answers)
        + ("" if out.model_written else " · NOT WRITTEN: " + (out.reason or "headlines"))]
    if not quiet:
        scenes = iter(out.briefs)
        for i, w in enumerate(told, 1):
            lines.append(f"  {i}. {w.title}")
            for k in range(w.shots):
                said = (w.passages[k] if k < len(w.passages) else "")[:150]
                lines.append(f"     {i}.{k + 1} {next(scenes, '')}\n          <- {said}")
        lines += short(config, heard, words, digest, hook)
    print("\n".join(lines), flush=True)
    return {"pictures": len(out.briefs), "first": len(firsts),
            "again": len(calls.answers) > 1, "written": out.model_written}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--episodes", default="", help="show:episode, comma separated")
    ap.add_argument("--shows", default=",".join(SHOWS))
    ap.add_argument("--last", type=int, default=2, help="episodes a show")
    ap.add_argument("--quiet", action="store_true", help="the counts only")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    from engine import generator

    calls = generator._call_grok = Calls(generator._call_grok)
    if args.episodes:
        todo = [(s, int(n)) for s, n in (x.split(":") for x in args.episodes.split(","))]
    else:
        todo = [(s, n) for s in args.shows.split(",") for n in latest(s, args.last)]

    def one(item):
        try:
            return bench(*item, calls, args.quiet)
        except Exception as exc:  # noqa: BLE001 — one episode never stops the bench
            print(f"== {item[0]} Ep{item[1]} · not read: {exc!r}", flush=True)
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = [r for r in pool.map(one, todo) if r]
    print(f"\n{len(rows)} of {len(todo)} episodes read · "
          f"{sum(r['first'] for r in rows)} of {sum(r['pictures'] for r in rows)} scenes in "
          f"the first answers · {sum(r['again'] for r in rows)} asked again · "
          f"{sum(not r['written'] for r in rows)} not written")
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
