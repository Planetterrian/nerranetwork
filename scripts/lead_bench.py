#!/usr/bin/env python3
"""Try the lead writer on past lead days before a change to it ships.

``engine/lead_writer.py`` writes a flagship's lead story from every article
the run holds on it: a researcher's facts first, then the story from the
facts. This bench runs that step on sixteen days whose lead was carried by
four or more outlets (SpaceX Daily and Tesla Shorts Time, Nov 28 - Dec 27
2026, ``tests/fixtures/lead_bench_2026_12.json``) and prints, for each day:
the item the show published, the pages read, the facts found, and per writer
the new item sentence by sentence with the facts each stands on and the
longest run of a source's own phrasing in it, what the checks removed and
why, and the facts not told. Read the sentences against those facts and
against the published item; the counts only say where to look.

    python scripts/lead_bench.py                              # the shipped writer
    python scripts/lead_bench.py --days spacex:2026-12-24 --writers grok-4.3+notes,grok-4.6:low

A writer is ``model``, ``model:effort`` or either with ``+notes`` (it sees the
notes and none of the articles).

Prints to the log only and writes nothing. Needs GROK_API_KEY and open
network (Actions "Lead writer bench"). A page a publisher has taken down or
closed since is simply not read, so a bench day can hold fewer sources than
the day itself did.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import lead_writer as lw  # noqa: E402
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


def writer_of(spec: str) -> Tuple[str, Optional[str], bool]:
    """``grok-4.6:low+notes``: the model, its reasoning effort, and whether
    it reads the articles beside the notes."""
    spec, _, mode = spec.partition("+")
    model, _, effort = spec.partition(":")
    return model, effort or None, mode != "notes"


def caller(ask: Callable, model: str, effort: Optional[str], spent: Dict[str, float]):
    from engine.tracking import _estimate_grok_cost

    def _call(prompt: str) -> str:
        t0 = time.time()
        text, meta = ask(prompt, model=model, effort=effort)
        usage = meta.get("usage") or {}
        used = {"prompt": int(usage.get("prompt_tokens") or 0),
                "completion": int(usage.get("completion_tokens") or 0)}
        used["cost"] = _estimate_grok_cost(model, used["prompt"], used["completion"])
        used.update(seconds=time.time() - t0, calls=1)
        for key, value in used.items():
            spent[key] = spent.get(key, 0) + value
        return text

    return _call


def _spent(spent: Dict[str, float]) -> str:
    return (f"{spent.get('calls', 0):.0f} call(s), {spent.get('seconds', 0):.0f} s, "
            f"{spent.get('prompt', 0):.0f} in, {spent.get('completion', 0):.0f} out, "
            f"${spent.get('cost', 0):.4f}")


def report(day: dict, writers: List[str]) -> str:
    out: List[str] = []
    show, date = day["show"], day["date"]
    day = copy.deepcopy(day)
    digest = (ROOT / day["digest"]).read_text(encoding="utf-8")
    item = lw.find_lead_item(digest)
    lw.read_more(day["articles"])
    tokens = StoryTokens(window_headlines(show, date))
    out.append(f"\n=== {show} {date} | {day['outlets']} outlets in the listing | "
               f"{len(day['articles'])} articles on the story")
    out.append(f"--- published: {item.headline}")
    out.append(f"    ({len(item.body.split())} words, {lw._facts_in(item.body)} facts, "
               f"{len(item.urls)} links) {item.body}")
    looked: Dict[str, float] = {}
    answers: List[str] = []

    def _research(prompt: str) -> str:
        # Every writer tells the same facts.
        if not answers:
            answers.append(caller(lw.ask_researcher, lw.RESEARCH_MODEL, None, looked)(prompt))
        return answers[0]

    for writer in writers:
        model, effort, reads = writer_of(writer)
        spent: Dict[str, float] = {}
        try:
            res = lw.rewrite_lead(
                digest, show_name=day["show_name"], episode_date=dt.date.fromisoformat(date),
                articles=day["articles"], story=story_of(day), tokens=tokens, reads_articles=reads,
                research=_research, write=caller(lw.ask_writer, model, effort, spent))
        except Exception as exc:  # noqa: BLE001 - a bench reports, never raises
            out.append(f"--- {writer}: FAILED {type(exc).__name__}: {str(exc)[:300]}")
            continue
        if writer == writers[0]:
            for s in res.sources:
                out.append(f"    [{s.number}] {s.outlet} | {s.published} | {len(s.text)} characters"
                           f"{' | post' if s.post else ''} | {s.title[:90]}")
            out.append(f"--- facts by {lw.RESEARCH_MODEL}: {_spent(looked)}")
            for f in (res.draft.facts if res.draft else []):
                out.append(f"    [{f.n}] {f.kind} {f.weight} | {f.source.outlet} | {f.note}")
                if f.note != f.quote:
                    out.append(f"         “{f.quote}”")
            for quote in (res.draft.unfounded if res.draft else []):
                out.append(f"    quote in no source: {quote}")
        m = res.metrics
        verdict = "WRITTEN" if res.rewritten else f"KEPT THE OLD ITEM ({res.reason})"
        out.append(
            f"--- {writer}: {verdict} | {_spent(spent)} | {m.get('lead_writer_sentences', 0)} sentences, "
            f"{m.get('lead_writer_words_after', 0)} words, facts {m.get('lead_writer_facts_before', 0)}"
            f" -> {m.get('lead_writer_facts_after', 0)}, {m.get('lead_writer_outlets', 0)} outlets, "
            f"told {m.get('lead_writer_facts_told', 0)} of {m.get('lead_writer_facts_found', 0)} found")
        if res.draft is None:
            continue
        for i, s in enumerate(res.draft.sentences, 1):
            run = lw.copied_run(s.text, res.sources)
            facts = ", ".join(str(f.n) if f.n else f"“{f.quote}”" for f in s.facts)
            out.append(f"    {i}. {s.text} [{facts}]" + (f" copies {run}" if run > 6 else ""))
        for text, reason in res.draft.dropped:
            out.append(f"    removed ({reason}): {text}")
            if reason.startswith("quotation"):
                for quote in lw.quotations(text):
                    out.append("        printed as: " + (lw.printed_as(quote, res.sources) or "nowhere"))
        out.append("    not told: " + (", ".join(str(f.n) for f in res.draft.untold) or "nothing"))
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    shipped = lw.WRITER_MODEL + (f":{lw.WRITER_EFFORT}" if lw.WRITER_EFFORT else "")
    ap.add_argument("--writers", default=os.getenv("LEAD_BENCH_WRITERS") or shipped,
                    help="writers side by side: model, model:effort, either with +notes")
    ap.add_argument("--days", default=os.getenv("LEAD_BENCH_DAYS") or "",
                    help="show:date, comma separated (default: every day)")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, stream=sys.stdout)
    writers = [m.strip() for m in args.writers.split(",") if m.strip()]
    wanted = {d.strip() for d in args.days.split(",") if d.strip()}
    days = [d for d in json.loads(FIXTURE.read_text(encoding="utf-8"))["days"]
            if not wanted or f"{d['show']}:{d['date']}" in wanted]
    if not days:
        print(f"No bench day matches {sorted(wanted)}")
        return 1
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for text in pool.map(lambda d: report(d, writers), days):
            print(text, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
