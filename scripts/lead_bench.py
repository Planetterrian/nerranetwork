#!/usr/bin/env python3
"""Try the lead writer on past lead days before a change to it ships.

``engine/lead_writer.py`` writes a flagship's lead story from every article
the run holds on it. This bench runs that step on sixteen days whose lead was
carried by four or more outlets (SpaceX Daily and Tesla Shorts Time, Nov 28 -
Dec 27 2026, ``tests/fixtures/lead_bench_2026_12.json``) and prints, for each
day: the item the show published, the pages read, and per model the new item
sentence by sentence with the words each stands on and the longest run it
copies, what the checks removed and why, and the facts found but not told.
Read the sentences against those words and against the published item; the
counts only say where to look.

    python scripts/lead_bench.py                                   # shipped model
    python scripts/lead_bench.py --days spacex:2026-12-24 --models grok-4.3,grok-4.6

Prints to the log only and writes nothing. Needs GROK_API_KEY and open
network (Actions "Lead writer bench"). A page a publisher has taken down or
closed since is simply not read, so a bench day can hold fewer sources than
the day itself did.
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
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import lead_writer as lw  # noqa: E402
from engine.article_text import enrich_lead_story  # noqa: E402
from engine.lead_story import LeadStory, StoryTokens  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "lead_bench_2026_12.json"
TRACKERS = {
    "spacex": "digests/spacex/spacex_content_tracker.json",
    "tesla": "digests/tesla_shorts_time/tesla_content_tracker.json",
}
WINDOW_EPISODES = 45


def window_headlines(show: str, date: str) -> List[str]:
    """The show's headlines over the episodes before *date*, as run_show reads them."""
    path = ROOT / TRACKERS.get(show, "")
    if not path.is_file():
        return []
    episodes = json.loads(path.read_text(encoding="utf-8")).get("episodes", [])
    before = [e for e in episodes if str(e.get("date") or "") < date]
    return [h for e in before[-WINDOW_EPISODES:] for h in e.get("headlines", [])]


def story_of(day: dict) -> LeadStory:
    arts = day["articles"]
    return LeadStory(seed=0, members=list(range(len(arts))), outlets=int(day["outlets"]),
                     member_articles=arts)


def caller(model: str, effort: str, spent: Dict[str, float]):
    from engine.tracking import _estimate_grok_cost

    def _call(prompt: str) -> str:
        t0 = time.time()
        text, meta = lw.ask(prompt, model=model, effort=effort or None)
        usage = meta.get("usage") or {}
        spent.update(
            seconds=time.time() - t0, prompt=int(usage.get("prompt_tokens") or 0),
            completion=int(usage.get("completion_tokens") or 0))
        spent["cost"] = _estimate_grok_cost(model, int(spent["prompt"]), int(spent["completion"]))
        return text

    return _call


def report(day: dict, models: List[str], effort: str, outlets: int) -> str:
    out: List[str] = []
    show, date = day["show"], day["date"]
    digest = (ROOT / day["digest"]).read_text(encoding="utf-8")
    item = lw.find_lead_item(digest)
    enrich_lead_story(story_of(day).member_articles_by_outlet(), outlets=outlets,
                      max_chars=lw.SOURCE_CHARS)
    tokens = StoryTokens(window_headlines(show, date))
    out.append(f"\n=== {show} {date} | {day['outlets']} outlets in the listing | "
               f"{len(day['articles'])} articles on the story")
    out.append(f"--- published: {item.headline}")
    out.append(f"    ({len(item.body.split())} words, {lw._facts_in(item.body)} facts, "
               f"{len(item.urls)} links) {item.body}")
    for model in models:
        spent: Dict[str, float] = {}
        try:
            res = lw.rewrite_lead(
                digest, show_name=day["show_name"], episode_date=dt.date.fromisoformat(date),
                articles=day["articles"], story=story_of(day), tokens=tokens,
                call=caller(model, effort, spent))
        except Exception as exc:  # noqa: BLE001 - a bench reports, never raises
            out.append(f"--- {model}: FAILED {type(exc).__name__}: {str(exc)[:300]}")
            continue
        if model == models[0]:
            for s in res.sources:
                out.append(f"    [{s.number}] {s.outlet} | {s.published} | {len(s.text)} characters"
                           f"{' | post' if s.post else ''} | {s.title[:90]}")
        m = res.metrics
        verdict = "WRITTEN" if res.rewritten else f"KEPT THE OLD ITEM ({res.reason})"
        out.append(
            f"--- {model}: {verdict} | {spent.get('seconds', 0):.0f} s, "
            f"{spent.get('prompt', 0):.0f} in, {spent.get('completion', 0):.0f} out, "
            f"${spent.get('cost', 0):.4f} | {m.get('lead_writer_sentences', 0)} sentences, "
            f"{m.get('lead_writer_words_after', 0)} words, facts {m.get('lead_writer_facts_before', 0)}"
            f" -> {m.get('lead_writer_facts_after', 0)}, {m.get('lead_writer_outlets', 0)} outlets, "
            f"told {m.get('lead_writer_facts_told', 0)} of {m.get('lead_writer_facts_found', 0)} found")
        if res.draft is None:
            continue
        runs = [lw.copied_run(s.text, res.sources) for s in res.draft.sentences]
        out.append(f"    longest run copied: {max(runs, default=0)} words; "
                   f"{sum(r > 8 for r in runs)} of {len(runs)} sentences over 8")
        for i, (s, run) in enumerate(zip(res.draft.sentences, runs), 1):
            out.append(f"    {i}. {s.text}")
            for f in s.facts:
                out.append(f"         {f.kind} | {f.source.outlet} | {f.quote}")
            if run > 8:
                out.append(f"         copies {run} words in a row")
        for text, reason in res.draft.dropped:
            out.append(f"    removed ({reason}): {text}")
        for quote in res.draft.unfounded:
            out.append(f"    quote in no source: {quote}")
        for f in res.draft.untold:
            out.append(f"    not told ({f.kind}, {f.source.outlet}): {f.quote}")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--models", default=os.getenv("LEAD_BENCH_MODELS") or lw.LEAD_MODEL)
    ap.add_argument("--days", default=os.getenv("LEAD_BENCH_DAYS") or "",
                    help="show:date, comma separated (default: every day)")
    ap.add_argument("--effort", default=os.getenv("LEAD_BENCH_EFFORT") or "",
                    help="reasoning effort (low, medium, high); empty leaves the model's own")
    ap.add_argument("--outlets", type=int, default=6, help="pages to read per day")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, stream=sys.stdout)
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    wanted = {d.strip() for d in args.days.split(",") if d.strip()}
    days = [d for d in json.loads(FIXTURE.read_text(encoding="utf-8"))["days"]
            if not wanted or f"{d['show']}:{d['date']}" in wanted]
    if not days:
        print(f"No bench day matches {sorted(wanted)}")
        return 1
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for text in pool.map(lambda d: report(d, models, args.effort, args.outlets), days):
            print(text, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
