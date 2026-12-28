#!/usr/bin/env python3
"""Try the essay writer on past days before a change to it ships.

``engine/essay_writer.py`` writes a flagship's closing analysis from pages
that explain its subject. This bench runs the step on twelve past days of
SpaceX Daily and Tesla Shorts Time (Dec 16 - 27 2026,
``tests/fixtures/essay_bench_2026_12.json``) and prints, for each: the
published essay, the questions the first call asked and which of them was
answered, the pages the search found, the facts, the new essay sentence by
sentence with the facts each stands on, what the checks removed and why, and
the essay as the digest would carry it. Read the question first: an essay on
the wrong one is well made for nothing. Then read each sentence against its
facts. With several writers each writes from the same question, pages and
facts, so that their essays can be read side by side.

    python scripts/essay_bench.py
    python scripts/essay_bench.py --days spacex:2026-12-24,tesla:2026-12-27
    python scripts/essay_bench.py --writers grok-4.6:low,grok-4.6:medium

Prints to the log only and writes nothing. Needs GROK_API_KEY and open
network (Actions "Essay writer bench"). The search is live, so two runs of
one day may read different pages.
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

from engine import essay_writer as ew  # noqa: E402
from engine import lead_writer as lw  # noqa: E402
from engine.content_tracker import ContentTracker  # noqa: E402
from engine.lead_story import StoryTokens  # noqa: E402
from scripts.lead_bench import TRACKERS, _spent, caller, told_lines, window_headlines  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "essay_bench_2026_12.json"


def recent_essays(show: str, date: str) -> List[str]:
    """The subjects of the show's essays before *date*, as a run reads them."""
    path = ROOT / TRACKERS[show]
    tracker = ContentTracker(show, path.parent)
    tracker.data = json.loads(path.read_text(encoding="utf-8"))
    return tracker.get_recent_deep_dive_topics(max_items=ew.RECENT, before=date)


def _written(res: ew.EssayRewrite, name: str, seconds: float, spent: Dict[str, float]) -> List[str]:
    """One writer's essay."""
    m = res.metrics
    out = [f"--- {name}: {'WRITTEN' if res.rewritten else f'KEPT THE OLD ESSAY ({res.reason})'} | "
           f"{seconds:.0f} s | {_spent(spent)}",
           f"    words {m.get('essay_writer_words_before', 0)} -> {m.get('essay_writer_words_after', 0)}, "
           f"facts {m.get('essay_writer_facts_before', 0)} -> {m.get('essay_writer_facts_after', 0)}, "
           f"told {m.get('essay_writer_facts_told', 0)} of {m.get('essay_writer_facts_found', 0)} found, "
           f"{m.get('essay_writer_outlets', 0)} outlet(s)"]
    if res.draft is not None:
        out += told_lines(res)
        out.append("    not told: " + (", ".join(str(f.n) for f in res.draft.untold) or "nothing"))
    if res.rewritten:
        essay = ew.find_essay(res.digest)
        out.append("--- THE ESSAY\n" + "\n".join(res.digest.split("\n")[essay.start:essay.end]))
    return out


def report(day: dict, writers: List[str]) -> str:
    show, date = day["show"], day["date"]
    answers: List[str] = []
    found: List[List[dict]] = []
    searched: List[str] = []
    articles = [dict(a) for a in day["articles"]]
    digest = (ROOT / day["digest"]).read_text(encoding="utf-8")
    recent = recent_essays(show, date)
    out = [f"\n=== {show} {date} | {len(articles)} articles listed"]
    for name in writers:
        spent: Dict[str, float] = {}
        ask = caller(lw.ask_researcher, lw.RESEARCHER, spent)
        first = not answers

        def _research(prompt: str) -> str:
            answers.append(ask(prompt))
            return answers[-1]

        def _search(question: str, words: str) -> List[dict]:
            t0 = time.time()
            pages = ew.search_pages(question, words)
            searched.append(f"{len(pages)} page(s) in {time.time() - t0:.0f} s for: {words}")
            found.append(pages)
            return pages

        # The next writers get the first one's question, pages and facts.
        told, had = iter(list(answers)), iter(list(found))
        t0 = time.time()
        try:
            res = ew.rewrite_essay(
                digest, show_name=day["show_name"], episode_date=dt.date.fromisoformat(date),
                articles=articles, tokens=StoryTokens(window_headlines(show, date)), recent=recent,
                research=_research if first else lambda _p, told=told: next(told),
                search=_search if first else lambda _q, _w, had=had: next(had),
                read=ew.read_pages if first else lambda *_a: None,
                write=caller(lw.ask_writer, (name.split(":")[0], name.partition(":")[2] or None), spent),
                check=caller(lw.ask_checker, lw.CHECKER, spent))
        except Exception as exc:  # noqa: BLE001 - a bench reports, never raises
            out.append(f"--- {name}: FAILED {type(exc).__name__}: {str(exc)[:300]}")
            continue
        if first:
            out.append(f"--- published: {res.old_text}")
            out += [f"    recent: {line[:140]}" for line in recent[:5]]
            for question, words in ew.questions(answers[0]) if answers else []:
                out.append(f"    a question: {question} ({words})")
            out += [f"    not answered ({why}): {question}" for question, why in res.tried]
            out.append(f"--- THE QUESTION: {res.question}")
            out.append(f"    the answer: {res.answer}")
            out += [f"    search: {line}" for line in searched]
            for page in res.pages:
                out.append(f"    page: {page.get('source_name')} | {lw._article_date(page) or 'no date'} | "
                           f"{len(page.get('full_text') or '')} characters, {len(lw._article_text(page))} read | "
                           f"{page.get('url')}")
            for s in sorted(res.sources + res.aside, key=lambda s: s.number):
                aside = " | SET ASIDE" if s in res.aside else ""
                out.append(f"    [{s.number}] {s.outlet} | {s.published} | {len(s.text)} characters | "
                           f"{s.title[:90]}{aside}")
            for f in res.draft.facts if res.draft else []:
                out.append(f"    ({f.n}) {f.kind} {f.weight} | {f.source.outlet} | {f.note}")
        out += _written(res, name, time.time() - t0, spent)
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--days", default=os.getenv("ESSAY_BENCH_DAYS") or "",
                    help="show:date, comma separated (default: every day)")
    ap.add_argument("--writers", default=os.getenv("ESSAY_BENCH_WRITERS") or ":".join(filter(None, ew.WRITER)),
                    help="model:effort, comma separated; the first one's pages and facts serve them all")
    ap.add_argument("--workers", type=int, default=12, help="days at one time")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, stream=sys.stdout)
    wanted = {d.strip() for d in args.days.split(",") if d.strip()}
    days = [d for d in json.loads(FIXTURE.read_text(encoding="utf-8"))["days"]
            if not wanted or f"{d['show']}:{d['date']}" in wanted]
    if not days:
        print(f"No bench day matches {sorted(wanted)}")
        return 1
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for text in pool.map(partial(report, writers=args.writers.split(",")), days):
            print(text, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
