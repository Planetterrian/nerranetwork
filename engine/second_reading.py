"""What the digest call wrote itself, read beside its own pages (Dec 30 2026).

On SpaceX Daily and Tesla Shorts Time a checker reads every sentence the
writers give a story (``engine/lead_writer.py``, ``engine/item_writer.py``,
``engine/essay_writer.py``). What they leave alone went out unread: a story
whose new text did not hold up, the posts, the quick run, the Short Spot, the
Counterpoint. The first whole day of the writers (Dec 29 2026) aired two such
sentences on Tesla that their own pages contradict. "China has shipped 50,000
humanoid robots" stood in for a page that says they are expected to ship this
year, and the checker had refused exactly that sentence in the writer's draft a
minute earlier; "BYD sold 2.26 million battery-electric vehicles in 2026" rests
on a page about 2025. Neither had an entry in the claims ledger, so the gate
that follows had nothing to hold against them.

This step runs when every writer is done. Each story with a sentence no writer
vouches for is read, headline and all, beside the pages it cites, by the
writers' checker; the day's posts are read together, and so are the headlines
that stand over the writers' own stories, each beside its story. A line counts
as wrong only when the words that show it stand in the page. It is then put
right from the page (``shows/prompts/_shared/put_right.txt``), held to the
page's figures, names and quotations in code, and read once more with its whole
story. What is still wrong goes back once; after that a sentence goes, and a
story with nothing left goes with its headline.

Opt-in per show (``second_reading: true``); without it nothing here runs.
⚠️ AUDIO: the script reads what the digest says.
"""
from __future__ import annotations

import datetime as _dt
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from engine import lead_writer as lw
from engine import reading_copy as rc
from engine.digest_overlap import _renumber, _split_blocks

logger = logging.getLogger(__name__)

PROMPT_PATH = Path(__file__).resolve().parent.parent / "shows" / "prompts" / "_shared" / "put_right.txt"

#: Seconds the whole step may take. The digest is on hand, so the episode
#: never waits longer.
READING_DEADLINE_S = 180.0
WORKERS = 8
#: Stories read at most, in the digest's order, and pages a story is read beside.
MOST_STORIES = 24
MOST_PAGES = 2
#: Words a line may grow by when it is put right, and the longest run of the
#: page's wording it may hold (more only where the old line held more).
MORE_WORDS = 14
MOST_COPIED = 14
#: Goes the corrector has at a story: what is still wrong goes back once.
ROUNDS = 2
#: The entries the writers put in the claims ledger (``lead_writer.ledger_entries``).
_WRITERS_ID_RE = re.compile(r"(?:lead|item\d+-|essay|reread)\d+(?:-\d+)?")


@dataclass
class Standing:
    """A story of the digest and what it is read beside."""

    #: "" for a story that has none (SpaceX's Counterpoint).
    headline: str
    sentences: List[str]
    #: Those of its lines no writer has had read.
    unread: Set[str]
    sources: List[lw.LeadSource] = field(default_factory=list)
    #: A writer told the story, so only the headline above it is read, beside
    #: the story itself.
    finished: bool = False
    #: The day's first story. It is never left out whole.
    lead: bool = False
    #: ``line -> (what the page says, the words that show it)``.
    wrong: Dict[str, Tuple[str, str]] = field(default_factory=dict)
    #: ``line -> what stands there now``, "" for a line that went.
    mended: Dict[str, str] = field(default_factory=dict)
    #: Why a new line was not used.
    refused: List[Tuple[str, str]] = field(default_factory=list)

    @property
    def lines(self) -> List[str]:
        return ([self.headline] if self.headline else []) + self.sentences

    @property
    def shown(self) -> List[str]:
        """The lines the checker reads."""
        return [self.headline] if self.finished else self.lines

    @property
    def name(self) -> str:
        return (self.headline or self.sentences[0])[:80]


@dataclass
class Reread:
    digest: str
    stories: List[Standing] = field(default_factory=list)
    #: Stories no page of this run can be read beside.
    unseen: List[str] = field(default_factory=list)
    claims: Optional[List[dict]] = None

    @property
    def metrics(self) -> Dict[str, int]:
        changes = [s.mended[line] for s in self.stories for line in s.wrong if line in s.mended]
        return {
            "second_reading_lines": sum(len(s.unread) for s in self.stories),
            "second_reading_unseen": len(self.unseen),
            "second_reading_wrong": sum(len(s.wrong) for s in self.stories),
            "second_reading_corrected": sum(map(bool, changes)),
            "second_reading_left_out": sum(not new for new in changes),
        }


def vouched(claims: Iterable[dict]) -> Set[str]:
    """The sentences the writers' own checker has read, by their words."""
    return {rc._flat(str(c.get("episode_span") or "")) for c in claims or ()
            if _WRITERS_ID_RE.fullmatch(str((c or {}).get("id") or ""))} - {""}


def _unread(line: str, known: Set[str]) -> bool:
    """False when the writers' sentences make up *line* ("… of a Saturn V.
    After the load …" is one line here and two of theirs)."""
    rest = f" {rc._flat(line)} "
    for told in sorted((k for k in known if f" {k} " in rest), key=len, reverse=True):
        rest = rest.replace(f" {told} ", " ")
    return bool(rest.strip())


def _source(number: int, article: dict) -> Optional[lw.LeadSource]:
    """*article* as the checker reads it, None when it holds next to nothing.
    Its headline alone is something: it can show a year to be wrong."""
    from engine.article_text import clip_text
    text = lw._article_text(article)
    title = str(article.get("title") or "").strip()
    if len(f"{title} {text}".split()) < 4:
        return None
    url = str(article.get("url") or "")
    return lw.LeadSource(
        number=number, title=title, url=url, outlet=lw._outlet(str(article.get("source_name") or ""), url),
        text=clip_text(text, lw.SOURCE_CHARS), published=lw._article_date(article), post=lw._is_post(article))


def _pages_of(story: rc.Story, by_url: Dict[str, dict]) -> List[dict]:
    found: List[dict] = []
    for url in story.urls:
        article = by_url.get(lw._norm_url(url))
        if article is not None and not any(article is a for a in found):
            found.append(article)
    return found[:MOST_PAGES]


def to_read(digest: str, *, claims: Iterable[dict], articles: Sequence[dict],
            fetch_more: Optional[Callable[[List[dict]], Any]] = None) -> Tuple[List[Standing], List[str]]:
    """``(what is read, the stories with no page to be read beside)``."""
    known = vouched(claims)
    by_url: Dict[str, dict] = {}
    for a in articles:
        for key in ("url", "x_url", "resolved_url", "aggregator_url"):
            url = lw._norm_url(str(a.get(key) or ""))
            if url:
                by_url.setdefault(url, a)
    finished: List[Standing] = []
    standing: List[Tuple[rc.Story, Standing]] = []
    stories = [s for section in rc.parse(digest)[0] for s in section.stories]
    for story in stories:
        sentences = lw._lines(story.text)
        unread = {s for s in sentences if _unread(s, known)}
        head = {story.headline} - {""}
        lead = story is stories[0]
        if unread:
            standing.append((story, Standing(story.headline, sentences, unread | head, lead=lead)))
        elif head and sentences:
            finished.append(Standing(story.headline, sentences, head, [lw.LeadSource(
                number=1, outlet="this show", title="", url="", text=story.text)], finished=True, lead=lead))
    standing = standing[:MOST_STORIES]
    pages = [_pages_of(story, by_url) for story, _s in standing]
    if fetch_more is not None:
        rest = [a for group in pages for a in group if not lw._is_post(a) and not lw._read_whole(a)]
        rest = [a for i, a in enumerate(rest) if not any(a is b for b in rest[:i])]
        if rest:
            with ThreadPoolExecutor(max_workers=min(WORKERS, len(rest))) as pool:
                list(pool.map(lambda a: fetch_more([a]), rest))
    out: List[Standing] = []
    unseen: List[str] = []
    for (_story, s), group in zip(standing, pages):
        s.sources = [src for n, a in enumerate(group, 1) if (src := _source(n, a))]
        (out if s.sources else unseen).append(s if s.sources else s.name)
    return finished + out, unseen


def _draft(stories: Sequence[Standing]) -> lw.LeadDraft:
    """What the checker is shown: the lines of *stories*, each resting on its
    own story's pages, all numbered through."""
    out = lw.LeadDraft()
    n = 0
    for s in stories:
        facts = []
        for source in s.sources:
            n += 1
            facts.append(lw.LeadFact(n=0, kind="detail", quote="", source=replace(source, number=n)))
        out.sentences += [lw.LeadSentence(line, facts) for line in s.shown]
    return out


def _faults(answer: str, draft: lw.LeadDraft) -> Dict[str, Tuple[str, str]]:
    """``line -> (what its page says, the words that show it)``. Of several
    stories read together, only a line's own page can show it wrong."""
    own = {s.text: [f.source for f in s.facts] for s in draft.sentences}
    out = {}
    for text, why in lw.misread(answer, draft).items():
        m = re.fullmatch(r"(.*?) ?\(“(.*)”\)", why, re.DOTALL)
        said, quote = (m.group(1), m.group(2)) if m else (why, "")
        shown = [p for p in re.split(r"\.\.\.|…", quote) if len(p.split()) >= 3]
        if shown and all(lw._host(p, 0, own[text]) for p in shown):
            out[text] = (said, quote)
    return out


def _numbered(s: Standing) -> List[Tuple[int, str]]:
    """The lines as the corrector sees them, the headline as line 0."""
    return list(enumerate(s.lines, 0 if s.headline else 1))


def put_right_prompt(s: Standing, *, show_name: str, episode_date: _dt.date) -> str:
    lines = []
    for n, line in _numbered(s):
        why = s.wrong.get(line)
        lines.append(f"{n}. {line} " + (f"[WRONG: {why[0]} (“{why[1]}”)]" if why else "[stands]"))
    return PROMPT_PATH.read_text(encoding="utf-8").format_map({
        "show_name": show_name, "episode_date": lw._date_label(episode_date),
        "lines": "\n".join(lines), "sources": lw._source_blocks(s.sources)})


def _not_usable(new: str, old: str, s: Standing, episode_date: _dt.date) -> str:
    """Why the corrected line does not stand, or ""."""
    page = " ".join(f"{x.outlet}. {x.title}. {x.text}" for x in s.sources)
    if len(new.split()) > len(old.split()) + MORE_WORDS or "\n" in new:
        return "longer than the line it replaces"
    figures = lw.unsupported_figures(new, lw.known_figures(page), (episode_date.year,))
    if figures:
        return f"figure: {', '.join(figures)}"
    if old != s.headline:  # every word of a headline has a capital
        names = lw.unsupported_names(new, f"{page} {' '.join(s.lines)}")
        if names:
            return f"name: {', '.join(names)}"
    quotation = lw.bad_quotation(new, s.sources)
    if quotation:
        return f"quotation: {quotation}"
    copied = lw.copied_run(new, s.sources)
    return f"copied: {copied} words" if copied > max(MOST_COPIED, lw.copied_run(old, s.sources)) else ""


def _go(s: Standing, *, show_name: str, episode_date: _dt.date, check: Callable[[str], str],
        write: Callable[[str], str]) -> Tuple[Dict[str, str], Dict[str, Tuple[str, str]]]:
    """One go at the wrong lines of *s*: ``(line -> what stands there now, what
    of that is wrong)``. The corrector may say any unread line again with them:
    a year stands in the headline and in the sentence, and the checker names
    one of the two."""
    ask = {"show_name": show_name, "episode_date": episode_date}
    texts = {lw._int(e.get("n")): " ".join(str(e.get("text") or "").split())
             for e in lw.parse_answer(write(put_right_prompt(s, **ask)), "lines")}
    new: Dict[str, str] = {}
    wrong: Dict[str, Tuple[str, str]] = {}
    for n, line in _numbered(s):
        text, fault = texts.get(n), s.wrong.get(line)
        why = _not_usable(text, line, s, episode_date) if text and text != line and line in s.unread else ""
        if why:
            s.refused.append((text or "", why))
            if fault:
                wrong[line] = (f"{fault[0]} And not this either ({why}): {text}", fault[1])
        elif text and line in s.unread and text != line or fault and text == "" and line != s.headline:
            new[line] = text or ""
        elif fault:
            wrong[line] = fault
    if any(new.values()):
        draft = _draft([_with(s, new)])
        again = _faults(check(lw.check_prompt(draft, **ask)), draft)
        for line in s.unread:
            text = new.get(line, line)
            if text in again:
                wrong[text] = again[text]
                if line in new:
                    s.refused.append((text, f"the page still says something else: {again[text][0]}"))
    return new, wrong


def _with(s: Standing, new: Dict[str, str], wrong: Optional[Dict[str, Tuple[str, str]]] = None) -> Standing:
    """*s* as it reads with *new* in it."""
    return replace(s, headline=new.get(s.headline, s.headline), wrong=wrong or {},
                   sentences=[x for x in (new.get(line, line) for line in s.sentences) if x],
                   unread={new.get(line, line) for line in s.unread} - {""})


def _mend(s: Standing, **ask) -> None:
    """Every wrong line of *s* put right, or gone. A headline is never empty: it
    keeps the last wording that came for it."""
    now, item = {line: line for line in s.lines}, s
    for _ in range(ROUNDS):
        try:
            new, wrong = _go(item, **ask)
        except Exception as exc:  # noqa: BLE001 - a line known to be wrong does not ship
            logger.warning("Second reading: %s not put right (%s)", s.name, exc)
            break
        now = {line: new.get(text, text) for line, text in now.items()}
        item = _with(item, new, wrong)
        for line in s.unread:  # one that only the second look found
            if now[line] == line and line in wrong:
                s.wrong.setdefault(line, wrong[line])
        if not wrong:
            break
    s.mended = {line: "" if text in item.wrong and line != s.headline else text for line, text in now.items()}
    s.mended = {line: text for line, text in s.mended.items() if text != line}
    _once(s)


#: Two lines put right from one passage of the page come back saying the same
#: thing, and a line put right can land on what the line beside it already
#: said (Models & Agents' rehearsal of Jan 2 2027: two such pairs in one
#: episode, both read aloud). A run this long of the same words, most of them
#: ordinary ones rather than a name, is one statement made twice.
SAME_RUN_WORDS = 6
SAME_RUN_PLAIN = 4
_RUN_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’.-]*")


def same_run(a: str, b: str) -> bool:
    """True when *a* and *b* share ``SAME_RUN_WORDS`` words in a row, at least
    ``SAME_RUN_PLAIN`` of them written small."""
    wa = [w.strip(".'’-") for w in _RUN_WORD_RE.findall(a or "")]
    wb = [w.strip(".'’-").lower() for w in _RUN_WORD_RE.findall(b or "")]
    runs = {tuple(wb[i:i + SAME_RUN_WORDS]) for i in range(len(wb) - SAME_RUN_WORDS + 1)}
    for i in range(len(wa) - SAME_RUN_WORDS + 1):
        run = wa[i:i + SAME_RUN_WORDS]
        if tuple(w.lower() for w in run) in runs and sum(w[:1].islower() for w in run) >= SAME_RUN_PLAIN:
            return True
    return False


def _once(s: Standing) -> None:
    """Of two lines of *s* that now say one thing, one goes: the line that was
    put right when the other stood as it was, the shorter of two put right."""
    for line in s.sentences:
        new = s.mended.get(line)
        if not new:
            continue
        for other in s.sentences:
            if other == line or s.mended.get(other) == "":
                continue
            there = s.mended.get(other, other)
            if not same_run(new, there):
                continue
            both = other in s.mended
            gone = other if both and len(there.split()) < len(new.split()) else line
            s.refused.append((s.mended[gone], "the line beside it says it"))
            s.mended[gone] = ""
            if gone == line:
                break


def _pattern(line: str) -> str:
    return r"\s+".join(map(re.escape, line.split()))


def _swap(digest: str, old: str, new: str, *, headline: bool = False) -> str:
    """*digest* with *new* where *old* stood; unchanged when *old* is not found
    as it was read (a link inside it, say)."""
    if headline:
        return re.sub(rf"\*\*{_pattern(old)}(:?)\*\*", lambda m: f"**{new}{m.group(1)}**", digest)
    if new:
        return re.sub(_pattern(old), lambda _m: new, digest)
    return re.sub(rf"{_pattern(old)}[ \t]*", "", digest)


def _without(digest: str, s: Standing) -> str:
    """*digest* without the story *s*, none of whose sentences stands, and
    without its section when nothing else stands in it."""
    marks = [_pattern(line) for line in s.sentences] + ([rf"\*\*{_pattern(s.headline)}:?\*\*"] if s.headline else [])
    out: List[str] = []
    for block in _split_blocks(digest):
        if any(re.search(mark, block) for mark in marks):
            block = "\n".join(x for x in block.split("\n") if rc._HEADER_RE.match(x) or rc._RULE_RE.match(x))
            if not block:
                continue
        out.append(block)
    text = "\n\n".join(_renumber(out))
    # A header over nothing: what follows it is a rule, another header or the end.
    return re.sub(r"(?m)^\s*#{2,6} [^\n]+\n(?=\s*(?:(?:━+|[-─═=*_]{3,})\s*(?:\n|\Z)|#{2,6} |\Z))", "", text)


def read_again(digest: str, *, claims: Optional[List[dict]], articles: Sequence[dict], show_name: str,
               episode_date: _dt.date, check: Callable[[str], str], write: Callable[[str], str],
               fetch_more: Optional[Callable[[List[dict]], Any]] = None) -> Reread:
    """*digest* with every line its own page contradicts put right or gone, and
    the ledger that goes with it. *check* and *write* take a prompt and return
    the answer's text (``run_show._story_askers``)."""
    out = Reread(digest=digest, claims=claims)
    stories, out.unseen = to_read(digest, claims=claims or (), articles=articles, fetch_more=fetch_more)
    out.stories = stories
    if not stories:
        return out
    together = [[s for s in stories if s.finished], [s for s in stories if all(x.post for x in s.sources)]]
    groups = [g for g in together if g] + [[s] for s in stories if not any(s is t for g in together for t in g)]

    def _read(group: List[Standing]) -> None:
        draft = _draft(group)
        try:
            found = _faults(check(lw.check_prompt(draft, show_name=show_name, episode_date=episode_date)), draft)
            for s in group:
                s.wrong = {line: found[line] for line in s.shown if line in found and line in s.unread}
        except Exception as exc:  # noqa: BLE001 - the rest is still read
            logger.warning("Second reading: %s not read (%s)", group[0].name, exc)

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(_read, groups))
        list(pool.map(lambda s: _mend(s, show_name=show_name, episode_date=episode_date, check=check, write=write),
                      [s for s in stories if s.wrong]))
    for s in stories:
        out.digest, out.claims = _apply(out.digest, out.claims, s)
    return out


def _apply(digest: str, claims: Optional[List[dict]], s: Standing) -> Tuple[str, Optional[List[dict]]]:
    if not s.mended:
        return digest, claims
    if not any(s.mended.get(line, line) for line in s.sentences):
        if s.lead:
            logger.warning("Second reading: nothing of the lead holds up, and it stays: %s", s.name)
            s.mended = {}
            return digest, claims
        return _without(digest, s), lw.merge_ledger(claims, " ".join(s.lines), "", [])
    for n, old in _numbered(s):
        if old not in s.mended:
            continue
        new = s.mended[old]
        changed = _swap(digest, old, new, headline=n == 0)
        if changed == digest:
            logger.warning("Second reading: a wrong line was not found in the digest and stays: %s", old)
            s.refused.append((new or "(left out)", "the old line was not found"))
            del s.mended[old]
            continue
        digest = changed
        if n == 0:
            continue
        # What showed the mistake bears out the line that mends it.
        quote = (s.wrong.get(old) or next(iter(s.wrong.values())))[1]
        source = next((x for x in s.sources if lw._flat(quote) in lw._flat(f"{x.title}. {x.text}")), s.sources[0])
        claims = lw.merge_ledger(claims, old, new, [{
            "id": f"reread{n}", "claim": new, "episode_span": new, "source_url": source.url,
            "source_title": source.title, "supporting_quote": quote, "confidence": "high",
        }] if new and source.url else [])
    return digest, claims


def report_lines(done: Reread) -> List[str]:
    """What the run's log says of it."""
    m = done.metrics
    out = [f"{m['second_reading_lines']} lines read, {m['second_reading_wrong']} wrong, "
           f"{m['second_reading_corrected']} put right, {m['second_reading_left_out']} left out"
           + (f"; no page for: {' | '.join(x[:60] for x in done.unseen)}" if done.unseen else "")]
    for s in done.stories:
        for line, (why, quote) in s.wrong.items():
            out.append(f"WRONG: {line} | {why} (“{quote}”) | " + (
                "it stays" if line not in s.mended else f"now: {s.mended[line]}" if s.mended[line] else "left out"))
        out += [f"  and with it: {line} | now: {now}" for line, now in s.mended.items() if line not in s.wrong]
        out += [f"  not used ({why}): {text}" for text, why in s.refused if text]
    return out
