#!/usr/bin/env python3
"""Try the script step of a show that reads its finished stories, on past days.

On SpaceX Daily and Tesla Shorts Time the stories are finished before the
script is written, and the script reads them (``engine/reading_copy.py``,
``shows/prompts/_shared/finished_stories.txt``; Dec 30 2026). This bench runs
that one step on committed digests and prints, for each: the copy the script
call was handed, the script, the words in it that are not the copy's, what of
the copy it did not tell, its length, its time and its price. Read the script
aloud first, as a listener hears it, and only then beside the copy.

    python scripts/script_bench.py
    python scripts/script_bench.py --days spacex:2026-12-29,tesla:2026-12-29
    python scripts/script_bench.py --days spacex:2026-12-30r,tesla:2026-12-30r
    python scripts/script_bench.py --models grok-4.6:low,grok-4.3:low

An "r" after the date is the digest a rehearsal of that day wrote
(``tests/fixtures/flagship_rehearsals``).

Prints to the log only and writes nothing. Needs GROK_API_KEY and open
network (Actions "Essay writer bench" with "scripts" on). A Sunday gets its
week in review, from the week's committed digests. The price, the memory blocks
and the day's articles are not in the record, so the closing says a stand-in
price, the memory is empty, and an outlet the digest does not name beside its
story is named from ``NAMES`` below. Digests before Dec 30 2026 do not print
the question their essay answers; ``QUESTIONS`` has two from the runs' logs.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import List, Tuple
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import reading_copy as rc  # noqa: E402
from engine.config import load_config  # noqa: E402
from engine.essay_writer import find_essay  # noqa: E402
from engine.generator import generate_podcast_script  # noqa: E402
from engine.lead_writer import _lines  # noqa: E402
from engine.pipeline import build_podcast_template_vars  # noqa: E402
from engine.tracking import create_tracker  # noqa: E402
from engine.weekly_recap import build_weekly_summary_segment  # noqa: E402

DIGESTS = {"spacex": ROOT / "digests" / "spacex", "tesla": ROOT / "digests" / "tesla_shorts_time"}
REHEARSED = ROOT / "tests" / "fixtures" / "flagship_rehearsals"
PREFIX = {"spacex": "SpaceX_", "tesla": "Tesla_"}
DAYS = "spacex:2026-12-28,spacex:2026-12-29,tesla:2026-12-28,tesla:2026-12-29"
#: What the feeds call the outlets of these days (a run has its articles).
NAMES = {
    "starlust.org": "Starlust", "cbsnews.com": "CBS News", "tikr.com": "TIKR.com", "kfgo.com": "Reuters",
    "nasaspaceflight.com": "NASASpaceflight", "satnews.com": "SatNews", "vcstar.com": "Ventura County Star",
    "azcentral.com": "AZ Central", "mlq.ai": "MLQ.ai", "technology.org": "Technology.org",
    "teslanorth.com": "Tesla North", "emergent.sh": "Emergent", "finance.yahoo.com": "Yahoo Finance",
    "spaceflightnow.com": "Spaceflight Now", "spacenews.com": "SpaceNews", "hromadske.ua": "Hromadske",
}
QUESTIONS = {
    ("spacex", "2026-12-29"): "How does the crawler keep a 212-foot rocket stack level while climbing the pad ramp?",
    ("tesla", "2026-12-29"): "Why do electronic door latches run only on the 12-volt battery once the "
                             "high-voltage pack is off?",
}
CLOSINGS = {
    "spacex": "That's the day at SpaceX. SPCX closed at one hundred fifty-four dollars and forty-seven cents, "
              "down zero point four percent. I'm Patrick in Vancouver. I'll see you tomorrow.",
    "tesla": "And that's everything worth knowing about Tesla today. TSLA closed at three hundred eighty-five "
             "dollars and eighty-three cents, down two percent. I'm Patrick in Vancouver. I'll see you tomorrow.",
}


def digest_path(show: str, date: str) -> Path:
    folder = REHEARSED if date.endswith("r") else DIGESTS[show]
    found = [p for p in sorted(folder.glob(f"{PREFIX[show]}*_{date.strip('r').replace('-', '')}.md"))
             if "_formatted" not in p.name]
    if not found:
        raise FileNotFoundError(f"no committed digest of {show} on {date}")
    return found[-1]


def handed_over(show: str, date: str) -> Tuple[rc.ReadingCopy, str, int]:
    """The reading copy, the opening line and the episode number of a day."""
    path = digest_path(show, date)
    digest = path.read_text(encoding="utf-8")
    essay = find_essay(digest)
    if essay and (show, date) in QUESTIONS and "?" not in essay.body[:200]:
        lines = digest.split("\n")
        digest = "\n".join([*lines[:essay.start], QUESTIONS[show, date], "", *lines[essay.start:]])
    ledger = path.with_name(f"{path.stem}_claims.json")
    claims = json.loads(ledger.read_text(encoding="utf-8")).get("claims", []) if ledger.exists() else []
    articles = [{"url": url, "source_name": name} for url in rc.urls_in(digest)
                for host, name in NAMES.items() if re.search(rf"//(?:www\.)?{re.escape(host)}/", url)]
    copy = rc.build(digest, ledger=claims, articles=articles, date=dt.date.fromisoformat(date.strip("r")))
    return copy, hook_of(digest), int(re.search(r"_Ep(\d+)_", path.name).group(1))


def hook_of(digest: str) -> str:
    found = re.search(r"^> \*\*(.+?)\*\*\s*$", digest, re.MULTILINE)
    return found.group(1).strip() if found else ""


def week_in_review(show: str, name: str, day: dt.date) -> str:
    """What a Sunday run adds to the briefing (``run_show``), "" on any other day."""
    if day.weekday() != 6:
        return ""

    def _episodes(_slug: str, first: str, last: str) -> List[dict]:
        out, at = [], dt.date.fromisoformat(first)
        while at <= dt.date.fromisoformat(last):
            try:
                path = digest_path(show, at.isoformat())
            except FileNotFoundError:
                path = None
            if path:
                digest = path.read_text(encoding="utf-8")
                out.append({"date": at.isoformat(), "episode_num": re.search(r"_Ep(\d+)_", path.name).group(1),
                            "hook": hook_of(digest), "digest_md": digest})
            at += dt.timedelta(days=1)
        return out

    with patch("engine.content_lake.query_show_range", _episodes):
        return build_weekly_summary_segment(show, name, day) or ""


def _key(sentence: str) -> frozenset:
    """The words a sentence is known by, digits and number words aside."""
    words = re.findall(r"[a-z][a-z'’]{3,}", sentence.lower())
    return frozenset(w.replace("’", "'") for w in words if w not in _NUMBER_WORDS)


_NUMBER_WORDS = frozenset("""three four five seven eight nine eleven twelve thirteen fourteen fifteen sixteen seventeen
    eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million billion trillion
    point percent about nearly""".split())


def unlike(sentences: List[str], others: List[str], share: float = 0.6) -> List[str]:
    """Those of *sentences* whose words stand together nowhere in *others*
    (one sentence, or two side by side)."""
    keys = [_key(o) for o in others]
    keys += [a | b for a, b in zip(keys, keys[1:])]
    return [s for s in sentences if len(_key(s)) >= 3
            and max((len(_key(s) & k) / len(_key(s)) for k in keys), default=0) < share]


def report(show: str, date: str, model: str) -> str:
    config = load_config(ROOT / "shows" / f"{show}.yaml")
    if model:
        config.llm.podcast_model, _, config.llm.podcast_reasoning_effort = model.partition(":")
    copy, hook, number = handed_over(show, date)
    day = dt.date.fromisoformat(date.strip("r"))
    extra = {"tone_hint": "steady day, natural and conversational", "closing_block": CLOSINGS[show]}
    if show == "spacex":
        from shows.hooks.spacex import _ENGINEERING_ANCHORS
        extra.update(ipo_debut_section="", narrative_memory_section="",
                     engineering_anchor=_ENGINEERING_ANCHORS[day.toordinal() % len(_ENGINEERING_ANCHORS)])
    values = build_podcast_template_vars(
        config, episode_num=number, today_str=f"{day:%B} {day.day}, {day.year}", effective_hook=hook,
        extra_context=extra, args=SimpleNamespace(show=show))
    values.pop("_pod_vars", None)
    week = week_in_review(show, config.name, day)
    values["digest"] = "\n\n".join(filter(None, [copy.text, week]))
    tracker = create_tracker(config.name, number)
    out = [f"\n=== {show} {date} | {config.llm.podcast_model} {config.llm.podcast_reasoning_effort} | the copy: "
           f"{copy.stories} stories, {copy.credits} credited, {len(copy.text.split())} words"
           + (f", and a week in review ({len(week.split())} words of notes)" if week else "")]
    t0 = time.time()
    try:
        script = rc.years_as_said(generate_podcast_script(values, config, tracker=tracker), copy.text)
    except Exception as exc:  # noqa: BLE001 - a bench reports, never raises
        return "\n".join(out + [f"--- FAILED {type(exc).__name__}: {str(exc)[:300]}"])
    used = tracker["services"]["grok_api"]["podcast_script_generation"]
    out.append(f"--- {len(script.split())} words in {time.time() - t0:.0f} s | {used.get('model')} | "
               f"{used['prompt_tokens']} in, {used['completion_tokens']} out, {used.get('reasoning_tokens', 0)} of "
               f"thought | ${used['estimated_cost_usd']:.4f}")
    told = [s for line in script.split("\n") for s in _lines(re.sub(r"^\s*Patrick:\s*", "", line)) if s.strip()]
    read = [s for line in copy.text.split("\n") if not re.match(r"(?:STORY|ITEM) \d+|===|DATE:", line)
            for s in _lines(line)]
    out += ["--- THE COPY", copy.text, "--- THE SCRIPT", script]
    out += [f"    its own words: {s}" for s in unlike(told, read)]
    out += [f"    not told: {s}" for s in unlike(read, told)]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--days", default=os.getenv("SCRIPT_BENCH_DAYS") or DAYS, help="show:date, comma separated")
    ap.add_argument("--models", default=os.getenv("SCRIPT_BENCH_MODELS") or "",
                    help="model:effort, comma separated (default: the show's own)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, stream=sys.stdout)
    jobs = [(*day.strip().split(":", 1), model.strip()) for day in args.days.split(",") if day.strip()
            for model in args.models.split(",")]
    with ThreadPoolExecutor(max_workers=8) as pool:
        for text in pool.map(lambda job: report(*job), jobs):
            print(text, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
