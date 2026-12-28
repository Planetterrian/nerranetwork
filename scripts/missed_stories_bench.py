#!/usr/bin/env python3
"""Which stories past days left out, as the second reader names them.

``engine/missed_stories.py`` compares a finished digest with the day's list of
articles and adds the stories it left out. This bench runs that step on the
thirteen days of the essay bench (SpaceX Daily and Tesla Shorts Time, Dec 16 - 28
2026) and prints, for each: what the episode told, one line each, the stories
named with their articles, and what became of them: a numbered item, a sentence
in Also Today, or left out and why. Read the added stories first: would a
listener of this show have minded not hearing them? Then the list for what the
second reader passed over too (``--list`` prints it).

    python scripts/missed_stories_bench.py
    python scripts/missed_stories_bench.py --days spacex:2026-12-24 --list

Prints to the log only and writes nothing. Needs GROK_API_KEY and open
network (Actions "Missed stories bench"). The fixture holds headlines without
the articles' first lines, so a real run knows more than this one.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import lead_writer as lw  # noqa: E402
from engine import missed_stories as ms  # noqa: E402
from engine.config import load_config  # noqa: E402
from engine.lead_story import StoryTokens  # noqa: E402
from scripts.essay_bench import FIXTURE  # noqa: E402
from scripts.lead_bench import TRACKERS, _spent, caller, window_headlines  # noqa: E402


def headlines_before(show: str, date: str, days: int = 7) -> List[str]:
    """The headlines of the show's episodes in the week before *date*."""
    first = (dt.date.fromisoformat(date) - dt.timedelta(days=days)).isoformat()
    episodes = json.loads((ROOT / TRACKERS[show]).read_text(encoding="utf-8"))["episodes"]
    return [h for ep in episodes if first <= str(ep.get("date") or "") < date for h in ep.get("headlines", [])]


def report(day: dict, most: int, whole_list: bool) -> str:
    show, date = day["show"], day["date"]
    config = load_config(ROOT / "shows" / f"{show}.yaml")
    digest = (ROOT / day["digest"]).read_text(encoding="utf-8")
    articles = [dict(a) for a in day["articles"]]
    spent: Dict[str, float] = {}
    out = [f"\n=== {show} {date} | {len(articles)} articles listed"]
    out += [f"    told: {line[:150]}" for line in ms.told_lines(digest)]
    if whole_list:
        out += [f"    listed: {a.get('source_name')} | {a.get('title')}" for a in articles if not lw._is_post(a)]
    t0 = time.time()
    try:
        done = ms.complete(
            digest, show_name=day["show_name"], beat=config.description,
            episode_date=dt.date.fromisoformat(date), articles=articles, most=most or config.missed_stories,
            tokens=StoryTokens(window_headlines(show, date)), recent=headlines_before(show, date),
            ask=caller(lw.ask_researcher, lw.RESEARCHER, spent), fetch_more=partial(lw.read_more, pages=ms.PAGES))
    except Exception as exc:  # noqa: BLE001 - a bench reports, never raises
        return "\n".join(out + [f"--- FAILED {type(exc).__name__}: {str(exc)[:300]}"])
    out.append(f"--- {len(done.items)} item(s), {len(done.short)} in Also Today, {len(done.left)} left out | "
               f"{time.time() - t0:.0f} s | {_spent(spent)}")
    return "\n".join(out + [f"    {line}" for line in ms.report_lines(done)])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--days", default=os.getenv("MISSED_BENCH_DAYS") or "",
                    help="show:date, comma separated (default: every day)")
    ap.add_argument("--most", type=int, default=0,
                    help="stories one run may add (default: the show's own missed_stories)")
    ap.add_argument("--list", action="store_true", help="print every listed article too")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, stream=sys.stdout)
    wanted = {d.strip() for d in args.days.split(",") if d.strip()}
    days = [d for d in json.loads(FIXTURE.read_text(encoding="utf-8"))["days"]
            if not wanted or f"{d['show']}:{d['date']}" in wanted]
    if not days:
        print(f"No bench day matches {sorted(wanted)}")
        return 1
    with ThreadPoolExecutor(max_workers=6) as pool:
        for text in pool.map(lambda day: report(day, args.most, args.list), days):
            print(text, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
