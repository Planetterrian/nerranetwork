#!/usr/bin/env python3
"""Try the lead writer on past lead days before a change to it ships.

``engine/lead_writer.py`` writes a flagship's lead story from every article
the run holds on it: a researcher's facts first, then the story from the
facts. This bench runs that step on past days of SpaceX Daily and Tesla
Shorts Time (Nov 28 - Dec 28 2026, ``tests/fixtures/lead_bench_2026_12.json``):
seventeen whose lead was carried by four or more outlets, and ten quiet ones.
Articles matched to the item by title alone are in it too, and some of those
tell another story. It prints, for each day: the item the show published, the pages
read, the facts found, and per writer the pieces set aside, the new item
sentence by sentence with the facts each stands on and the longest run of a
source's own phrasing in it, what the checks removed and why, and the facts
not told. Read the sentences against those facts and against the published
item; the counts only say where to look.

    python scripts/lead_bench.py                              # the shipped writer
    python scripts/lead_bench.py --days spacex:2026-12-24 --writers grok-4.3+notes,grok-4.6:low/grok-4.3

    python scripts/lead_bench.py --items                       # the other stories
    python scripts/lead_bench.py --exam                        # what the checker catches
    python scripts/lead_bench.py --hooks 30                    # over-long opening lines
    python scripts/lead_bench.py --other 24                    # a line on another story
    python scripts/lead_bench.py --openings 60                 # published lines beside their stories
    python scripts/lead_bench.py --standing 6                  # published lines no writer wrote

``--items`` runs ``engine/item_writer.py`` on eleven days instead
(``tests/fixtures/item_bench_2026_12.json``): every short item with its
published text, its sources, the text written from them and what the checks
removed. ``--exam`` hands the checker sentences whose fault is known, and more
that are right (``tests/fixtures/check_exam_2026_12.json``): a checker that lets
faults through is no use, one that refuses good sentences does harm.
``--hooks`` tries ``engine/hook_fit.py``: the latest digests of the two
shows whose opening line is over the spoken ceiling, each with the shorter
versions the call wrote, what is wrong with each and the one a run would use.
``--other`` takes their latest digests as if each opened on a story told
before, and prints the lines on other stories in the same way. ``--openings``
has the checker read their latest opening lines as published, each beside the
story it opens on. ``--standing`` runs ``engine/second_reading.py`` on their
latest digests as published: the lines no writer told, each beside the page it
cites, and what became of the ones that page contradicts (a post's text is not
kept, so the posts are left out).

A writer is ``model`` or ``model:effort``; ``researcher/writer`` names both,
and ``+notes`` at the end shows the writer the notes and none of the articles.
Each is asked alone, without the stand-in a run has.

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
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache, partial
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import lead_writer as lw  # noqa: E402
from engine.lead_story import LeadStory, StoryTokens  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "lead_bench_2026_12.json"
ITEMS_FIXTURE = ROOT / "tests" / "fixtures" / "item_bench_2026_12.json"
EXAM_FIXTURE = ROOT / "tests" / "fixtures" / "check_exam_2026_12.json"
TRACKERS = {
    "spacex": "digests/spacex/spacex_content_tracker.json",
    "tesla": "digests/tesla_shorts_time/tesla_content_tracker.json",
}
WINDOW_EPISODES = 45
#: Model calls at one time, over every day and writer.
CALLS_AT_ONCE = threading.Semaphore(24)


def window_headlines(show: str, date: str) -> List[str]:
    """The show's headlines over the episodes before *date*, as run_show reads them."""
    path = ROOT / TRACKERS.get(show, "")
    if not path.is_file():
        return []
    episodes = json.loads(path.read_text(encoding="utf-8")).get("episodes", [])
    before = [e for e in episodes if str(e.get("date") or "") < date]
    return [h for e in before[-WINDOW_EPISODES:] for h in e.get("headlines", [])]


def story_of(day: dict) -> Optional[LeadStory]:
    """The day's most-carried story; None on a quiet day."""
    if not day["outlets"]:
        return None
    arts = day["articles"][:day.get("members")]
    return LeadStory(seed=0, members=list(range(len(arts))), outlets=int(day["outlets"]),
                     member_articles=arts)


def spec_of(who: lw.Who) -> str:
    return ":".join(part for part in who if part)


def who_of(spec: str) -> lw.Who:
    model, _, effort = spec.partition(":")
    return model, effort or None


def pair_of(spec: str) -> Tuple[lw.Who, lw.Who, bool]:
    """``grok-4.3/grok-4.6:low+notes``: the researcher (the shipped one when
    none is named), the writer, and whether the writer reads the articles
    beside the notes."""
    spec, _, mode = spec.partition("+")
    first, named, second = spec.partition("/")
    if not named:
        return lw.RESEARCHER, who_of(first), mode != "notes"
    return who_of(first), who_of(second), mode != "notes"


def caller(ask: Callable, who: lw.Who, spent: Dict[str, float]):
    from engine.tracking import _estimate_grok_cost

    def _call(prompt: str) -> str:
        with CALLS_AT_ONCE:
            t0 = time.time()
            text, meta = ask(prompt, who)
        usage = meta.get("usage") or {}
        # Reasoning is billed as output and stands outside the completion count.
        used = {"prompt": int(usage.get("prompt_tokens") or 0),
                "completion": int(usage.get("completion_tokens") or 0) + int(usage.get("reasoning_tokens") or 0)}
        used["cost"] = usage.get("cost_usd") or _estimate_grok_cost(who[0], used["prompt"], used["completion"])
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
    digest = day.get("digest_text") or (ROOT / day["digest"]).read_text(encoding="utf-8")
    item = lw.find_lead_item(digest)
    lw.read_more(day["articles"])
    tokens = StoryTokens(window_headlines(show, date))
    listed = f"{day['outlets']} outlets in the listing" if day["outlets"] else "a quiet day"
    out.append(f"\n=== {show} {date} | {listed} | "
               f"{len(day['articles'])} articles on the story")
    out.append(f"--- published: {item.headline}")
    out.append(f"    ({len(item.body.split())} words, {lw._facts_in(item.body)} facts, "
               f"{len(item.urls)} links) {item.body}")
    # One reading per researcher: its writers tell the same facts.
    researchers = list(dict.fromkeys(pair_of(w)[0] for w in writers))
    looked: Dict[lw.Who, Dict[str, float]] = {r: {} for r in researchers}
    asking = {r: threading.Lock() for r in researchers}
    answers: Dict[lw.Who, str] = {}

    def _write(spec: str):
        researcher, writer, reads = pair_of(spec)
        spent: Dict[str, float] = {}

        def _research(prompt: str) -> str:
            with asking[researcher]:
                if researcher not in answers:
                    answers[researcher] = caller(
                        lw.ask_researcher, researcher, looked[researcher])(prompt)
            return answers[researcher]

        try:
            return spent, lw.rewrite_lead(
                digest, show_name=day["show_name"], episode_date=dt.date.fromisoformat(date),
                articles=day["articles"], story=story_of(day), tokens=tokens, reads_articles=reads,
                research=_research, write=caller(lw.ask_writer, writer, spent),
                check=caller(lw.ask_checker, lw.CHECKER, spent))
        except Exception as exc:  # noqa: BLE001 - a bench reports, never raises
            return spent, exc

    with ThreadPoolExecutor(max_workers=len(writers)) as pool:
        results = list(pool.map(_write, writers))
    drafted = {pair_of(w)[0]: r for w, (_, r) in reversed(list(zip(writers, results)))
               if not isinstance(r, Exception) and r.draft}
    read = next((r for _, r in results if not isinstance(r, Exception)), None)
    for s in sorted(read.sources + read.aside, key=lambda s: s.number) if read else ():
        out.append(f"    [{s.number}] {s.outlet} | {s.published} | {len(s.text)} characters"
                   f"{' | post' if s.post else ''} | {s.title[:90]}")
    for researcher in researchers:
        out.append(f"--- facts by {spec_of(researcher)}: {_spent(looked[researcher])}")
        if researcher not in drafted:
            continue
        for f in drafted[researcher].draft.facts:
            out.append(f"    [{f.n}] {f.kind} {f.weight} | {f.source.outlet} | {f.note}")
            if f.note != f.quote:
                out.append(f"         “{f.quote}”")
        for quote in drafted[researcher].draft.unfounded:
            out.append(f"    quote in no source: {quote}")
    for writer, (spent, res) in zip(writers, results):
        if isinstance(res, Exception):
            out.append(f"--- {writer}: FAILED {type(res).__name__}: {str(res)[:300]}")
            continue
        m = res.metrics
        verdict = "WRITTEN" if res.rewritten else f"KEPT THE OLD ITEM ({res.reason})"
        out.append(
            f"--- {writer}: {verdict} | {_spent(spent)} | {m.get('lead_writer_sentences', 0)} sentences, "
            f"{m.get('lead_writer_words_after', 0)} words, facts {m.get('lead_writer_facts_before', 0)}"
            f" -> {m.get('lead_writer_facts_after', 0)}, {m.get('lead_writer_outlets', 0)} outlets, "
            f"told {m.get('lead_writer_facts_told', 0)} of {m.get('lead_writer_facts_found', 0)} found")
        for s in res.aside:
            out.append(f"    set aside, another story: [{s.number}] {s.outlet} | {s.title[:90]}")
        if res.draft is None:
            continue
        out += told_lines(res)
        out.append("    not told: " + (", ".join(str(f.n) for f in res.draft.untold) or "nothing"))
    return "\n".join(out)


def told_lines(res: lw.LeadRewrite) -> List[str]:
    """The sentences of a rewrite with the facts under each, then what went."""
    out: List[str] = []
    for i, s in enumerate(res.draft.sentences, 1):
        run = lw.copied_run(s.text, res.sources)
        facts = ", ".join(str(f.n) if f.n else f"“{f.quote}”" for f in s.facts)
        out.append(f"    {i}. {s.text} [{facts}]" + (f" copies {run}" if run > 6 else ""))
    for text, why in res.misread:
        out.append(f"    the checker refused ({why}): {text}")
    for text, reason in res.draft.dropped:
        if reason.startswith("misread"):
            continue
        out.append(f"    removed ({reason}): {text}")
        if reason.startswith("quotation"):
            for quote in lw.quotations(text):
                out.append("        printed as: " + (lw.printed_as(quote, res.sources) or "nowhere"))
    return out


def items_report(day: dict) -> str:
    """The short items of one day, as published and as written again."""
    from functools import partial

    from engine import item_writer as iw

    show, date = day["show"], day["date"]
    spent: Dict[str, float] = {}
    digest = day.get("digest_text") or (ROOT / day["digest"]).read_text(encoding="utf-8")
    story = next((story_of(d) for d in json.loads(FIXTURE.read_text(encoding="utf-8"))["days"]
                  if (d["show"], d["date"]) == (show, date)), None)
    t0 = time.time()
    res = iw.write_items(
        digest, articles=copy.deepcopy(day["articles"]), most=99, story=story,
        tokens=StoryTokens(window_headlines(show, date)), show_name=day["show_name"],
        episode_date=dt.date.fromisoformat(date),
        research=caller(lw.ask_researcher, lw.RESEARCHER, spent),
        write=caller(lw.ask_writer, lw.WRITER, spent),
        check=caller(lw.ask_checker, lw.CHECKER, spent),
        fetch_more=partial(lw.read_more, pages=iw.ITEM.pages))
    out = [f"\n=== {show} {date} | {len(res.rewritten)} of {len(res.items)} short items written again | "
           f"{time.time() - t0:.0f} s | {_spent(spent)}"]
    for item, r in zip(res.items, res.results):
        out.append(f"--- {iw.report_line(item, r)}")
        out.append(f"    published: {item.body}")
        for s in sorted(r.sources + r.aside, key=lambda s: s.number):
            aside = " | SET ASIDE, another story" if s in r.aside else ""
            out.append(f"    [{s.number}] {s.outlet} | {s.published} | {len(s.text)} characters"
                       f"{' | post' if s.post else ''} | {s.title[:90]}{aside}")
        if r.draft is not None:
            out += [f"    ({f.n}) {f.kind} {f.weight} | {f.note}" for f in r.draft.facts]
            out += told_lines(r)
    return "\n".join(out)


def exam_drafts() -> List[Tuple[lw.LeadDraft, List[str]]]:
    """The exam's items, each with what is wrong with its sentences ("" = right)."""
    exam = json.loads(EXAM_FIXTURE.read_text(encoding="utf-8"))
    articles = {
        name: lw.LeadFact(n=0, kind="detail", quote="", source=lw.LeadSource(
            number=n, outlet=a["outlet"], title=a["title"], url="", text=a["text"],
            published=dt.date.fromisoformat(a["published"])))
        for n, (name, a) in enumerate(exam["articles"].items(), 1)}
    return [(lw.LeadDraft(sentences=[
        lw.LeadSentence(s["text"], [articles[name] for name in item["articles"]])
        for s in item["sentences"]]),
        [s["wrong"] for s in item["sentences"]]) for item in exam["items"]]


def exam_report(spec: str) -> str:
    """What the checker *spec* caught, missed and refused for nothing."""
    day = dt.date.fromisoformat(json.loads(EXAM_FIXTURE.read_text(encoding="utf-8"))["episode_date"])
    spent: Dict[str, float] = {}
    ask = caller(lw.ask_checker, who_of(spec), spent)
    exam = exam_drafts()
    with ThreadPoolExecutor(max_workers=len(exam)) as pool:
        answers = list(pool.map(
            lambda e: ask(lw.check_prompt(e[0], show_name="Orbit Daily", episode_date=day)), exam))
    out: List[str] = []
    count = {"caught": 0, "MISSED": 0, "right": 0, "REFUSED FOR NOTHING": 0}
    for (draft, faults), answer in zip(exam, answers):
        found = lw.misread(answer, draft)
        for s, fault in zip(draft.sentences, faults):
            if fault:
                verdict = "caught" if s.text in found else "MISSED"
            else:
                verdict = "REFUSED FOR NOTHING" if s.text in found else "right"
            count[verdict] += 1
            out.append(f"    {verdict}: {s.text}" + "".join(
                f"\n        {who}: {why}" for who, why in (("fault", fault), ("checker", found.get(s.text)))
                if why))
    return (f"=== the checker's exam | {spec} | " + ", ".join(f"{n} {what}" for what, n in count.items())
            + f" | {_spent(spent)}\n" + "\n".join(out))


def digests(count: int, *, over: int = 0) -> List[Path]:
    """The latest *count* digests of the two shows with a hook over *over*
    characters."""
    from engine.digest_lint import hook_line

    found = [p for tracker in TRACKERS.values() for p in (ROOT / tracker).parent.glob("*_Ep*.md")
             if len(hook_line(p.read_text(encoding="utf-8"))) > over]
    return sorted(found, key=lambda p: p.stem.rsplit("_", 1)[-1], reverse=True)[:count]


def long_hooks(count: int) -> List[Path]:
    from engine.titles import SPOKEN_HOOK_MAX_CHARS

    return digests(count, over=SPOKEN_HOOK_MAX_CHARS)


def rehearsed_openings() -> List[Path]:
    """Opening lines a rehearsal once said again badly, each with its story."""
    return sorted((ROOT / "tests" / "fixtures" / "openings").glob("*.md"))


def _keeping(out: List[str], kept: List[str], who: Optional[lw.Who] = None) -> Callable:
    """The run's call, which adds its seconds to *out* and its answer to *kept*."""
    def _call(prompt: str):
        with CALLS_AT_ONCE:
            t0 = time.time()
            text, meta = lw.ask_writer(prompt, who)
        out.append(f"    ({time.time() - t0:.0f} s)")
        kept.append(text)
        return text, meta

    return _call


def hook_report(path: Path) -> str:
    from engine import hook_fit
    from engine.digest_lint import hook_line

    digest = path.read_text(encoding="utf-8")
    hook, story = hook_line(digest), hook_fit.lead_story_text(digest)
    out = [f"\n=== {path.stem} | {len(hook)} characters: {hook}"]
    kept: List[str] = []
    line = hook_fit.shorter_hook(digest, hook, call=_keeping(out, kept))
    for text in kept:
        out += [f"    {len(ln)}: {ln}" + (f"  REFUSED: {why}" if why else "")
                for ln, why in hook_fit.read_answer(text, hook, story)]
    out.append(f"--- used ({len(line)}): {line}" if line else "--- NONE USABLE")
    return "\n".join(out)


def _show_and_day(path: Path) -> Tuple[str, dt.date]:
    return (next(s for s in TRACKERS if path.stem.lower().startswith(s)),
            dt.datetime.strptime(path.stem.rsplit("_", 1)[-1], "%Y%m%d").date())


def standing_report(path: Path) -> str:
    """What the second reading makes of one published digest."""
    from engine import reading_copy as rc
    from engine import second_reading as sr
    from engine.config import load_config

    show, day = _show_and_day(path)
    digest = path.read_text(encoding="utf-8")
    ledger = path.with_name(f"{path.stem}_claims.json")
    claims = json.loads(ledger.read_text(encoding="utf-8"))["claims"] if ledger.is_file() else []
    urls = dict.fromkeys(url for section in rc.parse(digest)[0] for story in section.stories
                         for url in story.urls if "//x.com/" not in url)
    # The page's own headline is not kept either; its address nearly always spells it.
    articles = [{"url": url, "source_name": url, "title": max(url.rstrip("/").split("/")[3:] or [""], key=len)
                 .partition(".html")[0].replace("-", " ").capitalize()} for url in urls]
    spent: Dict[str, float] = {}
    t0 = time.time()
    done = sr.read_again(
        digest, claims=claims, articles=articles, show_name=load_config(ROOT / "shows" / f"{show}.yaml").name,
        episode_date=day, check=caller(lw.ask_checker, lw.CHECKER, spent),
        write=caller(lw.ask_writer, lw.WRITER, spent), fetch_more=partial(lw.read_more, pages=1))
    out = [f"\n=== {path.stem} | {time.time() - t0:.0f} s | {_spent(spent)}"]
    out += [f"    {line}" for line in sr.report_lines(done)]
    for s in done.stories:
        beside = "its own sentences" if s.finished else ", ".join(f"{x.outlet} ({len(x.text)} characters)" for x in s.sources)
        out.append(f"--- {s.name} | beside {beside}")
        if not s.finished:
            out += [f"    {'read' if line in s.unread else 'told by a writer'}"
                    f"{', WRONG' if line in s.wrong else ''}: {line}" for line in s.lines]
    return "\n".join(out)


def _checked(path: Path, spent: Dict[str, float]) -> Tuple[str, str, Callable]:
    """The show and the date of the digest at *path*, and the checker that reads
    its opening lines (engine/hook_fit.py, ``untrue``), once each."""
    from engine import hook_fit
    from engine.config import load_config

    show, day = _show_and_day(path)
    return show, day.isoformat(), partial(
        hook_fit.untrue, show_name=load_config(ROOT / "shows" / f"{show}.yaml").name, episode_date=day,
        check=lru_cache(maxsize=None)(caller(lw.ask_checker, lw.CHECKER, spent)))


def opening_report(path: Path, writers: List[str]) -> str:
    from engine import hook_fit
    from engine.digest_lint import hook_line
    from engine.hook_item import promote_hook_item

    digest = promote_hook_item(path.read_text(encoding="utf-8"))[0]
    hook, item = hook_line(digest), hook_fit.story_of(digest, hook_line(digest))
    spent: Dict[str, float] = {}
    judge = _checked(path, spent)[2]
    show_name = judge.keywords["show_name"]
    false = (judge([(hook, item)]) or {}).get(hook, "") if item else ""
    out = [f"=== {path.stem} | {'UNTRUE' if false else 'right'} | {_spent(spent)} | {hook}"]
    if not item:
        return f"{out[0]}\n    NO STORY OF ITS OWN"
    if not false:
        return out[0]
    out += [f"    the checker: {false}", f"    its story: {item.headline}. {item.body}"]
    for spec in writers:
        took: List[str] = []
        kept: List[str] = []
        first = [{hook: false}]  # it is read once for all of the writers
        line = hook_fit.true_opening(
            digest, hook, show_name=show_name, judge=lambda lines: first.pop() if first else judge(lines),
            call=_keeping(took, kept, who_of(spec)))[1]
        out += [f"    {len(ln)}: {ln}" + (f"  REFUSED: {why}" if why else "") for text in kept
                for ln, _, why in hook_fit.read_choices(text, [item], lambda _: False, judge, show_name)]
        out.append(f"--- {spec}{took[0].strip() if took else ''} "
                   + (f"used ({len(line)}): {line}" if line else "NONE USABLE"))
    return "\n".join(out)


def other_report(path: Path) -> str:
    from engine import hook_fit
    from engine.digest_lint import hook_line
    from engine.lead_story import MIN_SHARED
    from engine.story_recurrence import RecurrenceIndex

    digest = path.read_text(encoding="utf-8")
    hook = hook_line(digest)
    spent: Dict[str, float] = {}
    show, date, judge = _checked(path, spent)
    show_name = judge.keywords["show_name"]
    episodes = json.loads((ROOT / TRACKERS[show]).read_text(encoding="utf-8")).get("episodes", [])
    index = RecurrenceIndex([e for e in episodes if str(e.get("date") or "") < date])
    tokens = StoryTokens(window_headlines(show, date))
    old = tokens.tokens(hook)

    def _told(line: str) -> bool:
        return (len(old & tokens.tokens(line)) >= MIN_SHARED
                or int((index.hook_match(line) or {}).get("times", 0)) > 1)

    items = hook_fit.other_stories(digest, _told)
    out = [f"\n=== {path.stem} | {len(items)} other stories | not to open on: {hook}"]
    kept: List[str] = []
    done = hook_fit.other_opening(digest, hook, told=_told, times=3, judge=judge, show_name=show_name,
                                  call=_keeping(out, kept))
    for text in kept:
        out += [f"    {len(line)}: {line}" + (f"  REFUSED: {why}" if why else "") + f"  [{item.headline}]"
                for line, item, why in hook_fit.read_choices(text, items, _told, judge, show_name)]
    out.append(f"    the checker: {_spent(spent)}")
    out.append(f"--- used ({len(done[1])}): {done[1]}\n    item 1 now: "
               f"{hook_fit.find_lead_item(done[0]).headline}" if done else "--- NONE USABLE")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--writers", default=os.getenv("LEAD_BENCH_WRITERS") or spec_of(lw.WRITER),
                    help="side by side: model, model:effort, researcher/writer, any with +notes")
    ap.add_argument("--days", default=os.getenv("LEAD_BENCH_DAYS") or "",
                    help="show:date, comma separated (default: every day)")
    ap.add_argument("--workers", type=int, default=16, help="days at one time")
    ap.add_argument("--hooks", type=int, default=0,
                    help="shorten this many past over-long hooks instead")
    ap.add_argument("--other", type=int, default=0,
                    help="open this many past digests on another of their stories instead")
    ap.add_argument("--openings", type=int, default=0,
                    help="read this many past opening lines beside their stories instead")
    ap.add_argument("--standing", type=int, default=0,
                    help="read the lines no writer told in this many past digests instead")
    ap.add_argument("--items", action="store_true",
                    help="write the short items of past days again instead")
    ap.add_argument("--exam", action="store_true",
                    help="hand the checker sentences whose fault is known instead")
    ap.add_argument("--checkers", default=spec_of(lw.CHECKER),
                    help="who sits the exam: model or model:effort, comma separated")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, stream=sys.stdout)
    writers = [m.strip() for m in args.writers.split(",") if m.strip()]
    if args.hooks or args.other or args.openings or args.standing:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            for text in (pool.map(hook_report, long_hooks(args.hooks)) if args.hooks
                         else pool.map(other_report, digests(args.other)) if args.other
                         else pool.map(standing_report, digests(args.standing)) if args.standing
                         else pool.map(lambda p: opening_report(p, writers),
                                       digests(args.openings) + rehearsed_openings())):
                print(text, flush=True)
        return 0
    if args.exam:
        for spec in args.checkers.split(","):
            print(exam_report(spec.strip()), flush=True)
        return 0
    wanted = {d.strip() for d in args.days.split(",") if d.strip()}
    fixture = ITEMS_FIXTURE if args.items else FIXTURE
    days = [d for d in json.loads(fixture.read_text(encoding="utf-8"))["days"]
            if not wanted or f"{d['show']}:{d['date']}" in wanted]
    if not days:
        print(f"No bench day matches {sorted(wanted)}")
        return 1
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for text in pool.map(items_report if args.items else lambda d: report(d, writers), days):
            print(text, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
