"""The lead story, written once more from all of its articles (Dec 28 2026).

The digest call writes eighteen stories, an essay and a ledger in one answer,
so the day's biggest story gets one eighteenth of its attention. The flagship
depth review (``docs/reviews/flagship_depth_review_2026_12_28.md``) gave that
call the lead from four outlets at 4,000 characters each and a brief that
tells it to use them all; the rehearsals after it still wrote the lead from
one to three outlets, told one fact twice and gave the background as "earlier
coverage". The articles were read and the listener did not hear them.

This step writes ONE item, the way a newsroom does it: a researcher reads and a
writer writes. The first call reads the lead's sources and nothing else, sets
aside a piece that tells another story, and returns every distinct fact with
the words that state it, a note in its own words and a weight. The second call
tells the story from those notes, with the articles beside them to understand
it by.
Code checks both answers, and a third call reads what is left, before a word
replaces the item:

* a fact counts only when its quoted words are in the source it names, and a
  note only when its figures, names, days and quotations are;
* a sentence ships only when it rests on such a fact, every figure, name, date
  and quotation in it is in the sources and stands beside what it belongs to,
  it is not an article's own wording, and it tells something the sentences
  before it did not;
* a checker reads every sentence that stands beside the articles it rests on,
  for what no pattern sees: a cap set in October and admitted in December had
  become one "first admitted in October". What it refuses counts only when the
  words it points to are in an article. A draft with anything to put right goes
  back to the writer once, sentence by sentence with the editor's marks, and
  the draft that tells more is used;
* the new item ships only when it does not tell clearly less than the old one
  and still tells its headline and what the hook promises (a promise that none
  of its articles holds keeps the old item's sentence). Anything else keeps
  the item the digest call wrote, with the reason and the new text logged.

Every shipped sentence leaves a claims-ledger entry with its source and its
supporting words, so the provenance gate reads the new lead like the rest of
the digest. Opt-in per show (``lead_writer: true``); off is byte-identical.
Runs only when the script has not been written yet (a two-pass show), since a
combined script was written from the old item. ⚠️ AUDIO: the script tells
what the item carries.
"""
from __future__ import annotations

import datetime as _dt
import json
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import partial
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple

from engine.digest_lint import _prose, urls_in
from engine.lead_story import MIN_SHARED, LeadStory, StoryTokens
from engine.story_breadth import outlet_key

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PROMPTS = _REPO_ROOT / "shows" / "prompts" / "_shared"
RESEARCH_PROMPT_PATH = _PROMPTS / "lead_research.txt"
PROMPT_PATH = _PROMPTS / "lead_writer.txt"
CHECK_PROMPT_PATH = _PROMPTS / "lead_check.txt"

#: Who makes the calls, each a model and its reasoning effort. The bench
#: (``scripts/lead_bench.py``) reads others beside them.
Who = Tuple[str, Optional[str]]
RESEARCHER: Who = ("grok-4.6", "low")
WRITER: Who = ("grok-4.6", "low")
CHECKER: Who = ("grok-4.6", "low")
#: Asked when one of them gives no answer.
STAND_IN: Who = ("grok-4.3", None)
#: Whether the writer sees the articles beside the notes, and how many drafts
#: it may write.
WRITER_READS_ARTICLES = True
MAX_DRAFTS = 2
RESEARCH_TEMPERATURE = 0.2
WRITER_TEMPERATURE = 0.5
CHECK_TEMPERATURE = 0.0
LEAD_MAX_TOKENS = 8000
#: Three of the first sixteen bench calls died on a dropped connection, so a
#: call that breaks off is made up to three times. One that runs out of time
#: would only do so again: the stand-in is asked instead.
LEAD_TIMEOUT_S = 90.0
LEAD_ATTEMPTS = 3
#: Seconds all calls, their attempts and their rate-limit waits may take
#: together. The item the digest call wrote is on hand, so the episode never
#: waits longer.
LEAD_DEADLINE_S = 240.0

#: Outlets whose pages are read for the call (the digest call reads up to
#: ``lead_story_outlets`` of them first).
LEAD_PAGES = 6
#: Sources handed to the researcher, and the characters of each: the end of a
#: long article is where its background and its other voices are.
MAX_SOURCES = 8
MAX_POSTS = 3
SOURCE_CHARS = 8000
#: A source with less text than this beyond its own headline has no story
#: the others do not (a Google News teaser is the headline again).
MIN_SOURCE_CHARS = 120
#: Below this much reporting in all there is nothing to add to the item.
MIN_TOTAL_CHARS = 1500

MAX_FACTS = 24
MIN_SENTENCES = 4
#: The words are the ceiling. Held to twelve sentences as well, a story with
#: fifteen notes to tell put three of them in one sentence of fifty words.
MAX_SENTENCES = 15
#: The item's length at most, as the writer is told it, and the share by which
#: a draft may run over before a sentence goes: nine words too many are no
#: reason to lose a fact.
MAX_WORDS = 260
WORDS_SLACK = 1.1
#: Past this a sentence is no longer followed by ear.
LONG_SENTENCE = 35
#: A story this many words under its ceiling has room for the notes it left out.
ROOM_WORDS = 60
#: URLs on the item's Source line.
MAX_SOURCE_URLS = 5



@dataclass(frozen=True)
class Depth:
    """How far one story is told, and what it takes to tell it."""

    #: What the writer writes, of the show.
    role: str
    #: Outlets whose pages are read, and sources handed to the researcher.
    pages: int
    sources: int
    #: Characters of reporting below which there is nothing to add.
    min_chars: int
    max_facts: int
    min_sentences: int
    max_sentences: int
    max_words: int
    #: The parts the writer plans it in, and the quotes it may carry.
    parts: str
    quotes: str
    #: A last word on what does not fit.
    room: str = ""


LEAD = Depth(role="the lead story", pages=LEAD_PAGES, sources=MAX_SOURCES, min_chars=MIN_TOTAL_CHARS,
             max_facts=MAX_FACTS, min_sentences=MIN_SENTENCES, max_sentences=MAX_SENTENCES,
             max_words=MAX_WORDS, parts="three to six",
             quotes="One to three direct quotes when the notes hold them")

KINDS = ("event", "meaning", "detail", "cause", "effect", "background", "reaction", "unknown",
         "next")


# ---------------------------------------------------------------------------
# The item in the digest
# ---------------------------------------------------------------------------

_ITEM_HEAD_RE = re.compile(r"^(\s*\d+[.)]\s*)\*\*(.+?)\*\*(.*)$")
_SECTION_RE = re.compile(r"^\s*#{1,6}\s+(.+?)\s*$")
_RULE_RE = re.compile(r"^\s*(?:━+|-{3,}|\*{3,}|_{3,})\s*$")
#: What follows the bold headline on its own line when it is the outlet
#: ("— GuruFocus", ": TSLAming (X)") rather than the item's first sentence.
_OUTLET_REST_RE = re.compile(r"^\s*(?:[—–:-]\s*)?[^.!?]{0,60}$")


@dataclass
class LeadItem:
    """One numbered item, with the lines it occupies."""

    start: int
    end: int
    head: str
    headline: str
    body: str
    urls: List[str] = field(default_factory=list)
    section: str = ""


def numbered_items(digest: str) -> Iterator[LeadItem]:
    """The items of every numbered list under a section header, in order."""
    lines = (digest or "").split("\n")
    section = ""
    for i, line in enumerate(lines):
        header = _SECTION_RE.match(line)
        if header:
            section = header.group(1)
            continue
        m = _ITEM_HEAD_RE.match(line)
        if not (section and m):
            continue
        end = i + 1
        while end < len(lines):
            nxt = lines[end]
            if _ITEM_HEAD_RE.match(nxt) or _SECTION_RE.match(nxt) or _RULE_RE.match(nxt):
                break
            # A bold label or headline alone after a blank line opens the
            # next block (a show that does not number its second list).
            if nxt.lstrip().startswith("**") and not lines[end - 1].strip():
                break
            end += 1
        while end > i + 1 and not lines[end - 1].strip():
            end -= 1
        rest = m.group(3)
        inline = "" if _OUTLET_REST_RE.match(rest) else rest.strip(" —–:-")
        head = line if not inline else f"{m.group(1)}**{m.group(2)}**"
        block = "\n".join(([inline] if inline else []) + lines[i + 1:end])
        prose = " ".join(_prose(block).replace("**", " ").split())
        yield LeadItem(start=i, end=end, head=head, headline=m.group(2).strip(),
                       body=prose, urls=urls_in("\n".join(lines[i:end])), section=section)


def find_lead_item(digest: str) -> Optional[LeadItem]:
    """Item 1 of the first numbered list under a section header."""
    return next(numbered_items(digest), None)


# ---------------------------------------------------------------------------
# The sources
# ---------------------------------------------------------------------------

@dataclass
class LeadSource:
    number: int
    outlet: str
    title: str
    url: str
    text: str
    published: Optional[_dt.date] = None
    post: bool = False


def _norm_url(url: str) -> str:
    return re.sub(r"[?#].*$", "", (url or "").strip()).rstrip("/").lower()


def _is_post(article: dict) -> bool:
    return (article.get("source_kind") == "x_post"
            or "//x.com/" in str(article.get("url") or ""))


def _article_text(article: dict) -> str:
    """The most text this run holds for the article."""
    for key in ("lead_text", "full_text", "content_text", "description", "summary"):
        text = str(article.get(key) or "").strip()
        if text:
            return text
    return ""


def _article_date(article: dict) -> Optional[_dt.date]:
    for key in ("page_published_date", "published_date"):
        try:
            return _dt.date.fromisoformat(str(article.get(key) or "")[:10])
        except ValueError:
            continue
    return None


#: Where one sentence ends and the next begins; "Dr. Ruiz", "U.S. Space Force",
#: "a.m. on Friday" and "on Dec. 23 a rule" are inside one.
_END_RE = re.compile(
    "".join(rf"(?<!\b{a}\.)" for a in (
        "Dr", "Mr", "Ms", "Mrs", "Sen", "Sens", "Rep", "Reps", "Gov", "Gen", "Lt", "Col", "Capt",
        "Sgt", "Maj", "Adm", "Prof", "St", "Jr", "Sr", "No", "vs", "Inc", "Corp", "Co", "Ltd", "ID",
        "[A-Z]", "[ap]\\.m"))
    + "".join(rf"(?!(?<=\b{m}\.)\s+\d)" for m in (
        "Jan", "Feb", "Mar", "Apr", "Jun", "Jul", "Aug", "Sep", "Sept", "Oct", "Nov", "Dec"))
    + r"(?:(?<=[.!?])|(?<=[.!?][”\"])(?!\s+[a-z]))\s+|\n+")


def _lines(text: str) -> List[str]:
    return [" ".join(x.split()) for x in _END_RE.split(text or "") if x.strip()]


_WORD_RE = re.compile(r"[^\W_][\w'’-]*", re.UNICODE)


def _words(text: str) -> List[str]:
    return [w.lower() for w in _WORD_RE.findall(text or "")]


def _adds_to_title(text: str, title: str) -> bool:
    """False for a teaser that is the headline (and the outlet) again."""
    return (len(text) >= MIN_SOURCE_CHARS
            and len(set(_words(text)) - set(_words(title))) >= 12)


def lead_candidates(item: LeadItem, articles: Sequence[dict],
                    story: Optional[LeadStory], tokens: Optional[StoryTokens]) -> List[dict]:
    """The listed articles that may tell item 1's story, best first: the ones
    the item cites, the members of the day's most-carried story when item 1 is
    that story, and any other whose headline shares two story tokens with the
    item's. The members alone left out Bloomberg and Engadget on Dec 23 and
    Breaking Defense on Dec 24 2026. The headlines added 64 articles over a
    month, five in six of them on the story; the researcher sets the rest
    aside."""
    cited_urls = {_norm_url(u) for u in item.urls} - {""}
    cited = [a for a in articles if _norm_url(str(a.get("url") or "")) in cited_urls]
    ranked = list(story.member_articles) if story is not None else []
    if tokens is not None:
        head = tokens.tokens(item.headline)
        scored = [(-len(tokens.tokens(str(a.get("title") or "")) & head), i)
                  for i, a in enumerate(articles) if not a.get("recurrence_exempt")]
        ranked += [articles[i] for shared, i in sorted(scored) if -shared >= MIN_SHARED]
    out: List[dict] = []
    seen: Set[int] = set()
    for art in cited + ranked:
        if id(art) not in seen:
            seen.add(id(art))
            out.append(art)
    return out


def _outlet(name: str, url: str) -> str:
    """The outlet as a person would say it: a feed that names itself by its
    address ("https://www.example.com/") is its site's name."""
    from engine.article_text import speakable_source_name
    if re.match(r"\s*(?:https?://|www\.)", name or "", re.IGNORECASE):
        name = "·"  # no letter to say: the site's own name is used instead
    return speakable_source_name(name, url)


def lead_sources(candidates: Sequence[dict], *, most: int = MAX_SOURCES) -> List[LeadSource]:
    """The numbered sources for the prompt: the read pages first, then the
    teasers and posts that add something to their headline, one per outlet
    until every outlet is in, never one text twice (a wire story syndicated
    under four names is one source)."""
    order = sorted(range(len(candidates)), key=lambda i: (
        0 if candidates[i].get("full_text") else 1, i))
    picked: List[dict] = []
    vocab: List[Set[str]] = []
    outlets: Counter = Counter()
    posts = 0
    for second_round in (False, True):
        for i in order:
            art = candidates[i]
            if any(art is p for p in picked) or len(picked) >= most:
                continue
            key = outlet_key(art)
            if bool(key and outlets[key]) != second_round:
                continue
            text = _article_text(art)
            if not _adds_to_title(text, str(art.get("title") or "")):
                continue
            is_post = _is_post(art)
            if is_post and posts >= MAX_POSTS:
                continue
            words = set(_words(text[:SOURCE_CHARS]))
            if any(len(words & v) >= 0.85 * min(len(words), len(v)) for v in vocab):
                continue
            picked.append(art)
            vocab.append(words)
            outlets[key] += 1
            posts += int(is_post)
    from engine.article_text import clip_text
    out = []
    for n, art in enumerate(picked, 1):
        url = str(art.get("url") or "")
        out.append(LeadSource(
            number=n, title=str(art.get("title") or "").strip(), url=url,
            outlet=_outlet(str(art.get("source_name") or ""), url),
            text=clip_text(_article_text(art), SOURCE_CHARS),
            published=_article_date(art), post=_is_post(art)))
    return out


def _read_whole(article: dict) -> bool:
    """True when the run already holds the article's own text to its end (or
    to the length the researcher reads)."""
    if article.get("lead_text"):
        return True
    text = str(article.get("full_text") or "")
    return bool(text) and not text.endswith("[…]")


def read_more(candidates: Sequence[dict], *, pages: int = LEAD_PAGES,
              fetch: Optional[Callable[[str], Tuple[int, str]]] = None) -> int:
    """Open the pages of outlets not read yet, or read only in part, until
    *pages* outlets carry text, in place. Returns how many were added. The
    digest call read up to ``lead_story_outlets`` of them; the researcher has
    room for more."""
    from engine.article_text import enrich_lead_story
    have = {outlet_key(a) for a in candidates if _read_whole(a)} - {""}
    rest: List[dict] = []
    seen = set(have)
    for art in candidates:
        key = outlet_key(art)
        if key and key not in seen and not _read_whole(art):
            seen.add(key)
            rest.append(art)
    if len(have) >= pages or not rest:
        return 0
    return enrich_lead_story(rest, outlets=pages - len(have), fetch=fetch)


# ---------------------------------------------------------------------------
# The prompts
# ---------------------------------------------------------------------------

_TOLD_RE = re.compile(r"“([^“”]{20,400})”")
_TOLD_WHEN_RE = re.compile(
    r"\bon ((?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day, [A-Z][a-z]+ \d{1,2})")


def told_before(notes: Iterable[str]) -> List[str]:
    """``["Tuesday, December 22: <the sentence the show aired>", ...]`` from
    the running-story notes of the lead's articles (at most three)."""
    out: List[str] = []
    for note in notes or []:
        at = str(note).find("what the show said then:")
        if at < 0:
            continue
        m = _TOLD_RE.search(note, at)
        when = _TOLD_WHEN_RE.search(note)
        if m:
            line = (f"{when.group(1)}: " if when else "") + m.group(1).strip()
            if line not in out:
                out.append(line)
    return out[:3]


def told_elsewhere(digest: str, item: LeadItem, tokens: Optional[StoryTokens],
                   source_urls: Iterable[str] = ()) -> List[str]:
    """What the rest of the digest tells: the lead whole, each other item's
    headline and the opening of each prose section. An item that cites one of
    the story's own sources and names the same story is left out, so *item*
    tells its facts (the overlap pass then removes the second telling)."""
    own_urls = {_norm_url(u) for u in list(source_urls) + list(item.urls)} - {""}
    head = tokens.tokens(item.headline) if tokens is not None else frozenset()
    lead = find_lead_item(digest)
    lines = (digest or "").split("\n")
    out: List[str] = []
    section, prose = "", []

    def _flush() -> None:
        text = " ".join(_prose("\n".join(prose)).replace("*", " ").split())
        if section and len(text.split()) >= 40:
            out.append(f"{section}: {text[:700]}")

    i = 0
    while i < len(lines):
        if i == item.start:
            i = item.end
            continue
        line = lines[i]
        sec = _SECTION_RE.match(line)
        m = _ITEM_HEAD_RE.match(line) if section else None
        if sec:
            _flush()
            section, prose = sec.group(1).strip("* "), []
        elif m:
            j = i + 1
            while j < len(lines) and lines[j].strip() and not (
                    _ITEM_HEAD_RE.match(lines[j]) or _SECTION_RE.match(lines[j])):
                j += 1
            same = (any(_norm_url(u) in own_urls for u in urls_in("\n".join(lines[i:j])))
                    and tokens is not None
                    and len(tokens.tokens(m.group(2)) & head) >= MIN_SHARED)
            if lead is not None and i == lead.start:
                out.append(f"{lead.headline}: {lead.body}")
            elif not same:
                out.append(m.group(2).strip())
            i = j
            continue
        elif not _RULE_RE.match(line):
            prose.append(line)
        i += 1
    _flush()
    return out[:24]


def _date_label(day: Optional[_dt.date]) -> str:
    return f"{day:%A}, {day:%B} {day.day}, {day.year}" if day else "date not given"


def _source_blocks(sources: Sequence[LeadSource]) -> str:
    blocks = []
    for s in sources:
        kind = "post on X by" if s.post else "published by"
        blocks.append(f"[{s.number}] {s.title}\n({kind} {s.outlet}, "
                      f"{_date_label(s.published)})\n{s.text}")
    return "\n\n".join(blocks)


def research_prompt(*, show_name: str, episode_date: _dt.date, headline: str,
                    sources: Sequence[LeadSource], told: str = "", depth: Depth = LEAD) -> str:
    """The researcher's prompt. *told* is the item the digest call wrote."""
    return RESEARCH_PROMPT_PATH.read_text(encoding="utf-8").format_map({
        "show_name": show_name,
        "episode_date": _date_label(episode_date),
        "headline": headline,
        "told": (
            "\nTHE SHOW'S FIRST VERSION (a colleague's, not a source: a fact in it that a source "
            f"states is among your entries, one that no source states is not):\n{told}\n")
        if told else "",
        "sources": _source_blocks(sources),
        "max_facts": depth.max_facts,
    })


def writer_prompt(*, show_name: str, episode_date: _dt.date, headline: str, hook: str,
                  facts: Sequence["LeadFact"], articles: Sequence[LeadSource] = (),
                  before: Sequence[str] = (), elsewhere: Sequence[str] = (),
                  returned: str = "", depth: Depth = LEAD) -> str:
    """The writer's prompt. *articles* are shown beside the notes when given;
    *returned* is the first draft with the editor's marks."""
    hook_block = ""
    if hook:
        hook_block = (
            "\nTHE EPISODE'S OPENING LINE (already written; every fact and figure in it that "
            f"you can find below is told in your story too):\n{hook}\n")
    articles_block = ""
    if articles:
        articles_block = (
            "\nTHE ARTICLES (read them to understand the story; the notes say which facts to "
            f"tell)\n{_source_blocks(articles)}\n")
    before_block = ""
    if before:
        before_block = (
            "\nWHAT THIS SHOW ALREADY TOLD ITS LISTENERS (known to them, so at most one "
            "clause of the story, with its date):\n"
            + "\n".join(f"- {b}" for b in before) + "\n")
    elsewhere_block = ""
    if elsewhere:
        elsewhere_block = (
            "\nTOLD ELSEWHERE IN THIS EPISODE (those facts stay there):\n"
            + "\n".join(f"- {e}" for e in elsewhere) + "\n")
    return PROMPT_PATH.read_text(encoding="utf-8").format_map({
        "show_name": show_name,
        "episode_date": _date_label(episode_date),
        "headline": headline,
        "hook": hook_block,
        "notes": "\n".join(f"[{f.n}] {f.kind}; {f.weight}; {f.source.outlet}: {f.note}"
                           for f in facts),
        "reads": (" The articles stand after them, so that you understand the story before you "
                  "tell it.") if articles else "",
        "articles": articles_block,
        "own_fact": (" A fact worth hearing that only an article holds may be told as well: its "
                     "entry then also has \"source\" (the article's number) and \"quote\" (the "
                     "words that state it, copied exactly from it, five to forty words)."
                     ) if articles else "",
        "held": "in the notes or the articles" if articles else "in the notes",
        "returned": f"\n{returned}\n" if returned else "",
        "told_before": before_block,
        "told_elsewhere": elsewhere_block,
        "role": depth.role,
        "parts": depth.parts,
        "quotes": depth.quotes,
        "room": depth.room,
        "min_sentences": depth.min_sentences,
        "max_sentences": depth.max_sentences,
        "max_words": depth.max_words,
    })


def _rests_on(draft: "LeadDraft") -> List[LeadSource]:
    """The articles that the sentences of *draft* rest on."""
    cited = {f.source.number: f.source for s in draft.sentences for f in s.facts}
    return [cited[n] for n in sorted(cited)]


def check_prompt(draft: "LeadDraft", *, show_name: str, episode_date: _dt.date) -> str:
    """The sentences of *draft* and the articles they rest on, whole. Shown
    only the passage around each fact, the checker refused what stood
    elsewhere in the article: three refusals of four on the bench."""
    return CHECK_PROMPT_PATH.read_text(encoding="utf-8").format_map({
        "show_name": show_name,
        "episode_date": _date_label(episode_date),
        "sentences": "\n".join(f"{i}. {s.text}" for i, s in enumerate(draft.sentences, 1)),
        "sources": _source_blocks(_rests_on(draft)),
    })


def _broke_off(exc: BaseException) -> bool:
    from openai import APIConnectionError, APITimeoutError, InternalServerError
    return (isinstance(exc, (APIConnectionError, InternalServerError))
            and not isinstance(exc, APITimeoutError))


def _answer(prompt: str, who: Who, temperature: float) -> Tuple[str, dict]:
    """``(answer, meta)`` from one model."""
    from tenacity import Retrying, retry_if_exception, stop_after_attempt, wait_fixed

    from engine.generator import _call_grok
    model, effort = who
    for attempt in Retrying(stop=stop_after_attempt(LEAD_ATTEMPTS), wait=wait_fixed(5),
                            reraise=True, retry=retry_if_exception(_broke_off)):
        with attempt:
            return _call_grok(
                prompt, model=model, temperature=temperature, max_tokens=LEAD_MAX_TOKENS,
                timeout=LEAD_TIMEOUT_S, reasoning_effort=effort, stream=True)
    raise RuntimeError("unreachable")  # pragma: no cover - Retrying re-raises


def _ask(prompt: str, who: Who, named: Optional[Who], temperature: float) -> Tuple[str, dict]:
    """*who*, and the stand-in when no answer comes. A caller that *named* one
    (the bench) hears from that one alone."""
    if named is not None:
        return _answer(prompt, named, temperature)
    try:
        return _answer(prompt, who, temperature)
    except Exception as exc:  # noqa: BLE001 - whatever it was, the other may answer
        logger.warning("Lead writer: no answer from %s (%s); asking %s", who[0], exc, STAND_IN[0])
    return _answer(prompt, STAND_IN, temperature)


def ask_researcher(prompt: str, who: Optional[Who] = None) -> Tuple[str, dict]:
    return _ask(prompt, RESEARCHER, who, RESEARCH_TEMPERATURE)


def ask_writer(prompt: str, who: Optional[Who] = None) -> Tuple[str, dict]:
    return _ask(prompt, WRITER, who, WRITER_TEMPERATURE)


def ask_checker(prompt: str, who: Optional[Who] = None) -> Tuple[str, dict]:
    return _ask(prompt, CHECKER, who, CHECK_TEMPERATURE)


# ---------------------------------------------------------------------------
# The answers
# ---------------------------------------------------------------------------

def _read_object(text: str) -> dict:
    """The JSON object in the model's answer; ``{}`` when unreadable."""
    raw = (text or "").strip()
    start, stop = raw.find("{"), raw.rfind("}")
    if start < 0 or stop <= start:
        return {}
    raw = raw[start:stop + 1]
    for candidate in (raw, re.sub(r",(\s*[}\]])", r"\1", raw)):
        try:
            data = json.loads(candidate, strict=False)
        except ValueError:
            continue
        return data if isinstance(data, dict) else {}
    return {}


def parse_answer(text: str, key: str) -> List[dict]:
    """The entries under *key* in the model's answer."""
    entries = _read_object(text).get(key)
    return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []


def set_aside(answer: str, sources: Sequence[LeadSource]) -> List[LeadSource]:
    """The sources the researcher read and found to tell another story than
    the headline's. They were gathered by the words of their titles, and the
    parked Cybercabs of Dec 28 brought last week's first delivery with them."""
    named = _read_object(answer).get("other_story")
    numbers = {_int(n) for n in named} if isinstance(named, list) else set()
    return [s for s in sources if s.number in numbers]


def misread(answer: str, draft: "LeadDraft") -> Dict[str, str]:
    """The sentences of *draft* that the checker found to say something else
    than their articles, each with what the articles say. One counts only
    when the words that are to show it are in an article."""
    out: Dict[str, str] = {}
    articles = _rests_on(draft)
    for entry in parse_answer(answer, "wrong"):
        n = _int(entry.get("n"))
        quote = _quoted(entry)
        shown = [p for p in re.split(r"\.\.\.|…", quote) if len(p.split()) >= 3]
        if 1 <= n <= len(draft.sentences) and shown and all(_host(p, 0, articles) for p in shown):
            why = " ".join(str(entry.get("why") or "").split())[:200]
            out[draft.sentences[n - 1].text] = f"{why} (“{' '.join(quote.split()[:40])}”)"
    return out


# --- figures ----------------------------------------------------------------

_SCALES = {"hundred": 1e2, "thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6, "mn": 1e6,
           "billion": 1e9, "bn": 1e9, "b": 1e9, "trillion": 1e12, "tn": 1e12, "t": 1e12,
           "lakh": 1e5, "crore": 1e7}
_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6,
             "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11,
             "twelfth": 12, "thirteenth": 13, "fourteenth": 14, "fifteenth": 15,
             "sixteenth": 16, "seventeenth": 17, "eighteenth": 18, "nineteenth": 19,
             "twentieth": 20, "thirtieth": 30}
_DIGIT_FIGURE_RE = re.compile(
    r"(?<![\w.])[$€£]?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?"
    r"(?:(?:\s|-)?(hundred|thousand|million|billion|trillion|lakh|crore|bn|mn|tn|[kmbt](?![a-z]))\b)?",
    re.IGNORECASE)
_WORD_FIGURE_RE = re.compile(
    r"\b(?:(?:" + "|".join([*_UNITS, *_TENS, *_ORDINALS, "hundred", "thousand", "million",
                            "billion", "trillion", "dozen", "dozens", "half", "quarter",
                            r"point(?=[\s-]+(?:" + "|".join(list(_UNITS)[:10]) + r")\b)"])
    + r")(?:[\s-]+(?:and\s+(?:a\s+)?|a\s+)?|\b))+", re.IGNORECASE)
#: "6:20", and "6.20" where the half of the day follows.
_CLOCK_RE = re.compile(
    r"\b(\d{1,2})(?::(\d{2})(?!\d)"
    r"|\.(\d{2})(?=\s*(?:[ap]\.?m\b|in the (?:morning|afternoon|evening)\b)))", re.IGNORECASE)


def _word_value(phrase: str) -> Optional[float]:
    """The value of a spelled-out number ("two dozen" 24, "eight and a half"
    8.5, "two point two nine billion" 2.29e9, "twenty twenty-seven" 2027), or
    None."""
    total, current, seen, places = 0.0, 0.0, False, 0
    toks = [t for t in re.split(r"[\s-]+", phrase.lower()) if t and t not in ("and", "a")]
    if len(toks) in (2, 3) and toks[0] in ("nineteen", "twenty") and (
            toks[1] in _TENS or _UNITS.get(toks[1], 0) >= 10):
        year = _word_value(" ".join(toks[1:]))
        return (1900 if toks[0] == "nineteen" else 2000) + (year or 0)
    for t in toks:
        if t == "point":
            places = 1
        elif places and t in _UNITS and _UNITS[t] < 10:
            current += _UNITS[t] / 10 ** places
            places += 1
        elif t in _UNITS or t in _TENS or t in _ORDINALS:
            current += _UNITS.get(t, _TENS.get(t, _ORDINALS.get(t, 0)))
            seen = True
        elif t in ("dozen", "dozens"):
            current = (current or 1) * 12
            seen = True
        elif t == "half":
            current += 0.5
            seen = True
        elif t == "quarter":
            current += 0.25
            seen = True
        elif t == "hundred":
            current = (current or 1) * 100
            seen = True
        elif t in _SCALES:
            total += (current or 1) * _SCALES[t]
            current, seen, places = 0.0, True, 0
    return total + current if seen else None


@dataclass(frozen=True)
class Figure:
    """One number as written: "$2.29-billion" is value 2.29e9, written 2.29."""

    value: float
    written: float
    #: Half of its last written place, at its own scale.
    slack: float
    raw: str
    start: int
    spelled: bool = False


def figures(text: str) -> List[Figure]:
    """Every number in *text*, in digits or spelled out. A clock time is one
    number (6:18 is 618), so a changed minute is a changed figure."""
    out: List[Figure] = []
    rest = text or ""

    def _blank(m: re.Match) -> str:
        return "#" * len(m.group(0))

    for m in _CLOCK_RE.finditer(rest):
        value = float(int(m.group(1)) * 100 + int(m.group(2) or m.group(3)))
        out.append(Figure(value, value, 0.0, m.group(0), m.start()))
    rest = _CLOCK_RE.sub(_blank, rest)
    for m in _DIGIT_FIGURE_RE.finditer(rest):
        written = float(m.group(1).replace(",", "") + "." + (m.group(2) or "0"))
        scale = _SCALES.get((m.group(3) or "").lower(), 1.0)
        out.append(Figure(written * scale, written, 0.5 * 10 ** -len(m.group(2) or "") * scale,
                          m.group(0).strip(), m.start()))
    rest = _DIGIT_FIGURE_RE.sub(_blank, rest)
    for m in _WORD_FIGURE_RE.finditer(rest):
        value = _word_value(m.group(0))
        if value is not None:
            out.append(Figure(value, value, 0.5 if value > 1 else 0.0,
                              m.group(0).strip(" -"), m.start(), spelled=True))
    return out


#: A spelled-out count this small is a word as often as a figure ("the two
#: companies"), and a writer may count names the source lists.
SMALL_COUNT = 10
_APPROX_RE = re.compile(
    r"\b(?:about|around|nearly|almost|roughly|some|over|under|more than|less than|fewer than|"
    r"at least|up to|close to|just)\s+$", re.IGNORECASE)


def _without_dates(text: str) -> str:
    """The text with its dates blanked: a date is read as a day
    (:func:`bad_day`), and "January 14" gives no one fourteen of anything."""
    for pattern in (_DATE_RE, _DATE_DM_RE):
        text = pattern.sub(lambda m: "#" * len(m.group(0)), text or "")
    return text or ""


#: "V3", "B1088": the number a writer may give as "version 3".
_CODE_FIGURE_RE = re.compile(r"(?<=[A-Za-z])\d+\b")


def known_figures(text: str) -> List[Figure]:
    """The numbers the sources give."""
    text = _without_dates(text)
    return figures(text) + [
        Figure(float(m.group(0)), float(m.group(0)), 0.0, m.group(0), m.start())
        for m in _CODE_FIGURE_RE.finditer(text)]


def _missing_figures(sentence: str, known: Sequence[Figure],
                     years: Iterable[int] = ()) -> List[Figure]:
    """The numbers in *sentence* that *known* does not hold. A number equals
    a source's at the precision it is written with; after "about" or "nearly"
    two percent is close enough."""
    fine_years = {float(y) for y in years}
    bad: List[Figure] = []
    sentence = _without_dates(sentence)
    for f in figures(sentence):
        if (f.spelled and f.value <= SMALL_COUNT) or f.value in fine_years:
            continue
        slack = f.slack
        if _APPROX_RE.search(sentence[:f.start]):
            slack = max(slack, 0.02 * f.value)
        if not _gives(known, f.value, slack):
            bad.append(f)
    return bad


def _gives(known: Sequence[Figure], value: float, slack: float) -> bool:
    return any(abs(v - value) <= slack + 1e-9 for k in known for v in (k.value, k.written))


def unsupported_figures(sentence: str, known: Sequence[Figure],
                        years: Iterable[int] = ()) -> List[str]:
    """The numbers in *sentence* that no source gives."""
    return [f.raw for f in _missing_figures(sentence, known, years)]


# --- names ------------------------------------------------------------------

_NAME_RUN_RE = re.compile(
    r"[A-ZÀ-Þ][\w'’.&-]*(?:\s+(?:of|the|and|for|de|van|von|du|la)\s+[A-ZÀ-Þ][\w'’.&-]*|\s+[A-ZÀ-Þ][\w'’.&-]*)*")
_CALENDAR = frozenset(
    "january february march april may june july august september october november december "
    "jan feb mar apr jun jul aug sept sep oct nov dec monday tuesday wednesday thursday friday "
    "saturday sunday".split())
#: Capitalised words that name no one a source has to introduce.
_COMMON_CAPS = frozenset(
    "american americans united states earth internet pacific eastern central atlantic mountain "
    "north south east west i the a an ceo cfo coo u.s u.k us uk eu".split())
#: Words a sentence opens on, or a name follows, that are not part of a name.
_OPENERS = frozenset(
    "the a an in on at by for from to of with after before during since until under over about "
    "as and but or so yet if when while where because although though however meanwhile then "
    "also only both all some many most more several each every no none not one two three four "
    "five six seven eight nine ten first second third its his her their our this that these "
    "those there here it he she they we you once still just nearly almost instead earlier later "
    "last next inside outside across within without between against according besides beyond "
    "despite among along alongside amid through throughout together unlike like except given "
    "even another other such few fewer neither either whether whose who what which how why "
    "again already always never often now today soon later recently currently separately "
    "elsewhere overall above below behind beneath beside toward towards per plus once twice "
    "should had were having using citing asked former rival fellow "
    "i my me us".split())
#: One name written two ways that share too few letters to match by stem.
_SAME_NAME = {
    "senator": ("sen", "sens"), "senators": ("sen", "sens"), "representative": ("rep", "reps"),
    "representatives": ("rep", "reps"), "governor": ("gov",), "general": ("gen",),
    "lieutenant": ("lt",), "colonel": ("col",), "captain": ("capt",), "professor": ("prof",),
    "britain": ("uk", "u.k"), "british": ("uk", "u.k"), "france": ("french",),
    "french": ("france",), "spain": ("spanish",), "spanish": ("spain",), "poland": ("polish",),
    "polish": ("poland",), "denmark": ("danish",), "danish": ("denmark",),
    "netherlands": ("dutch",), "dutch": ("netherlands",), "switzerland": ("swiss",),
    "swiss": ("switzerland",), "kyiv": ("kiev",), "european": ("eu",), "europe": ("eu",),
    "union": ("eu",), "kingdom": ("uk", "u.k"), "nations": ("un", "u.n"), "elon": ("musk",),
}


def _same_stem(a: str, b: str) -> bool:
    """Britain and British, Ukraine and Ukrainian; never Starbase and Starship."""
    need = max(4, min(len(a), len(b)) - 3)
    return len(a) >= 4 and len(b) >= 4 and a[:need] == b[:need]


def _name_words(run: str) -> List[str]:
    out = []
    for w in re.split(r"[\s\-]+", run):
        tok = re.sub(r"['’]s$", "", w).strip(".'’&-")
        if tok[:1].isupper():
            out.append(tok)
    return out


def unsupported_names(sentence: str, source_text: str) -> List[str]:
    """Capitalised words that no source carries.

    A word matches the same word, or one that shares its stem. A name whose
    initials a source prints is that acronym written out, and an acronym whose
    words a source prints is the name shortened: both pass. The word a
    sentence opens on is a name only when another name follows it."""
    known = {w.strip("'’") for w in re.findall(r"[^\W_][\w'’.]*", source_text.lower())}
    known |= {w.rstrip(".") for w in known} | {re.sub(r"['’]s?$", "", w) for w in known}
    by_four: Dict[str, List[str]] = {}
    for w in known:
        by_four.setdefault(w[:4], []).append(w)
    low = source_text.lower()
    acronyms = set(re.findall(r"\b[A-Z]{2,6}\b", source_text.replace(".", "")))
    initials = set()
    for run in _NAME_RUN_RE.findall(source_text):
        caps = "".join(w[0] for w in _name_words(run))
        for a in range(len(caps)):
            initials.update(caps[a:b] for b in range(a + 2, min(len(caps), a + 6) + 1))
    out: List[str] = []
    text = sentence or ""
    for m in _NAME_RUN_RE.finditer(text):
        words = _name_words(m.group(0))
        opens = m.start() == 0 or bool(re.search(r"[.!?:“\"]\s*$", text[:m.start()]))
        if opens and (len(words) == 1 or words[0].lower() in _OPENERS):
            words = words[1:]
        written_out = "".join(w[0] for w in words)
        if len(written_out) >= 3 and written_out in acronyms:
            continue
        for tok in words:
            key = tok.lower()
            if len(tok) < 3 or key in _CALENDAR or key in _COMMON_CAPS or key in known:
                continue
            if tok.isupper() and tok in initials:
                continue
            # A designation is the whole of it: B1088 is not B1087.
            if not re.search(r"\d", tok) and (
                    ("&" in key and key in low)
                    or any(_same_stem(key, w) for w in by_four.get(key[:4], ()))
                    or any(a in known for a in _SAME_NAME.get(key, ()))
                    or (len(key) >= 5 and key in low)):
                continue
            out.append(tok)
    return out


# --- quotations -------------------------------------------------------------

_QUOTE_RE = re.compile(r"[“\"]([^“”\"]{2,400})[”\"]")
_SAYS = (r"(?:said|says|wrote|writes|told|tells|added|adds|posted|tweeted|stated|states|noted|"
         r"explained|argued|called|calls|described|warned|asked)")
_NAME = r"[A-ZÀ-Þ][\w'’.-]*(?:\s+[A-ZÀ-Þ][\w'’.-]*)*"
#: "Shotwell said", "Gwynne Shotwell, the company's president, said",
#: "said Shotwell", "according to Musk".
_SPEAKER_RES = (
    re.compile(r"(" + _NAME + r")(?:,[^.!?]{1,140}?,)?\s+(?:also\s+|then\s+|later\s+|has\s+|had\s+)?" + _SAYS + r"\b"),
    re.compile(r"(?:(?<![A-Za-z]\s)\b" + _SAYS + r"|\baccording to)\s+(" + _NAME + r")"),
)
#: The attribution that follows a closing quotation mark.
_TRAILING_RE = re.compile(
    r"^(?:" + _SAYS + r"|" + _NAME + r"(?:,[^.!?]{1,140}?,)?\s+" + _SAYS + r")\b")
#: How far above a quotation its speaker may be named ("he said").
SPEAKER_WINDOW = 700
#: A quotation this long has a named speaker, and a run of a speaker's words
#: this long in the first person stands between marks.
MIN_SPOKEN_WORDS = 4
MIN_UNMARKED_WORDS = 5


def _flat(text: str) -> str:
    """The words alone: a comma the writer left out is not a misquotation."""
    text = (text or "").replace("’", "'").replace("‘", "'")
    return " ".join(re.sub(r"[^\w\s'%$€£]", " ", text).split()).lower()


def quotations(text: str) -> List[str]:
    return [q.strip() for q in _QUOTE_RE.findall(text or "") if q.strip()]


def _speakers(text: str) -> Set[str]:
    """The surnames (or single names) an attribution in *text* names."""
    out: Set[str] = set()
    for pattern in _SPEAKER_RES:
        for name in pattern.findall(text or ""):
            words = [w for w in _name_words(name) if w.lower() not in _CALENDAR | _OPENERS]
            if words:
                out.add(words[-1].lower())
    return out


#: Someone speaking: our own sentences never say I, we or our.
_FIRST_PERSON_RE = re.compile(
    r"\b(?:[Ww]e|[Oo]ur|[Oo]urs|[Mm]y|us|me|I(?=\s+[a-z]|['’](?:m|ve|ll|d)\b))\b")


#: 'It was prudent to push the date,' as British outlets print it.
_SINGLE_QUOTE_RE = re.compile(r"(?<!\w)['‘]((?:[^'’‘]|['’](?=\w)){2,400})['’](?!\w)")


def _speech(source: LeadSource) -> List[str]:
    """What the source prints as someone's words; a post is its author's."""
    whole = f"{source.title}. {source.text}"
    return (_QUOTE_RE.findall(whole) + _SINGLE_QUOTE_RE.findall(whole)
            + ([source.text] if source.post else []))


#: 'said, “' and 'confirmed: “': without its marks the sentence falls apart.
_INTRODUCED_RE = re.compile(r"\b[a-z]+[,:]\s*$")


def unmark(text: str, sources: Sequence[LeadSource], notes: Sequence[str] = ()) -> str:
    """The marks taken off words that no source prints as anyone's speech:
    they are the reporter's, or our researcher's in *notes*, and nobody said
    them."""
    def _sub(m: re.Match) -> str:
        words = _flat(m.group(1))
        if (_FIRST_PERSON_RE.search(m.group(1)) or _INTRODUCED_RE.search(text[:m.start()])
                or any(words in _flat(said) for s in sources for said in _speech(s))):
            return m.group(0)
        told = [f"{s.title}. {s.text}" for s in sources] + list(notes)
        if any(words in _flat(_QUOTE_RE.sub(" ", t)) for t in told):
            first = m.group(1).split()[0]
            name = re.search(r"[a-z,] " + re.escape(first) + r"\b", " ".join(told))
            if m.start() and not name and first[1:].islower():
                return first.lower() + m.group(1)[len(first):]
            return m.group(1)
        return m.group(0)

    return _QUOTE_RE.sub(_sub, text or "")


def mark_quotations(text: str, sources: Sequence[LeadSource]) -> str:
    """The marks put back around a speaker's words that lost them: a run of
    five words or more in the first person that a source prints as speech.
    (Any other words of theirs may be reported without marks.)"""
    if quotations(text) or not _FIRST_PERSON_RE.search(text or ""):
        return text
    tokens = list(_WORD_RE.finditer(text or ""))
    mine = [t.group(0).lower().replace("’", "'") for t in tokens]
    best = (0, 0)
    for s in sources:
        for said in _speech(s):
            theirs = [w.replace("’", "'") for w in _words(said)]
            if len(theirs) < MIN_UNMARKED_WORDS:
                continue
            m = SequenceMatcher(None, mine, theirs, autojunk=False).find_longest_match(
                0, len(mine), 0, len(theirs))
            if m.size > best[0]:
                best = (m.size, m.a)
    size, at = best
    if size < MIN_UNMARKED_WORDS:
        return text
    start, stop = tokens[at].start(), tokens[at + size - 1].end()
    if not _FIRST_PERSON_RE.search(text[start:stop]):
        return text
    if text[stop:stop + 1] in (",", ".", "!", "?"):
        stop += 1
    return f"{text[:start]}“{text[start:stop]}”{text[stop:]}"


#: "he wrote", "she told reporters": the name is in the sentence above.
_PRONOUN_SAYS_RE = re.compile(r"\b(?:he|she|they)\s+(?:also\s+|then\s+|later\s+)?" + _SAYS + r"\b",
                              re.IGNORECASE)


def _named_in(text: str) -> Set[str]:
    """The words of the names in *text*, lower case."""
    return {w.lower() for run in _NAME_RUN_RE.findall(text or "") for w in _name_words(run)
            if len(w) >= 3} - _CALENDAR - _COMMON_CAPS - _OPENERS


def _attribution(host: str, words: str) -> Tuple[str, str]:
    """``(around, above)`` for speech in a source: the text of the sentence
    that carries the quotation, on both sides of its marks, and what stands
    above it. *words* is the quotation's opening, flattened."""
    for m in _QUOTE_RE.finditer(host):
        if words not in _flat(m.group(0)):
            continue
        left, right = host[:m.start()], host[m.end():]
        opening = _END_RE.split(left)[-1]
        ended = m.group(1).rstrip()[-1:] in ".!?"
        closing = _END_RE.split(right.lstrip(), maxsplit=1)[0]
        if ended and not _TRAILING_RE.match(right.lstrip()):
            closing = ""
        return f"{opening} {closing}", left[:len(left) - len(opening)][-SPEAKER_WINDOW:]
    lines = _lines(host)
    at = next((i for i, line in enumerate(lines) if words in _flat(line)), None)
    if at is None:
        return "", ""
    after = lines[at + 1] if at + 1 < len(lines) else ""
    here = _QUOTE_RE.sub(" ", lines[at])
    if not _speakers(here) and _TRAILING_RE.match(after):
        here = f"{here} {after}"
    return here, " ".join(lines[:at])[-SPEAKER_WINDOW:]


def printed_as(quote: str, sources: Sequence[LeadSource]) -> str:
    """Where the opening words of *quote* stand, for the bench."""
    words = " ".join(_flat(quote).split()[:5])
    for s in sources:
        lines = _lines(f"{s.title}. {s.text}")
        for i, line in enumerate(lines):
            if words and words in _flat(line):
                return f"{s.outlet}: " + " ".join(lines[max(0, i - 1):i + 2])[:400]
    return ""


def bad_quotation(sentence: str, sources: Sequence[LeadSource], before: str = "") -> str:
    """"" when every quotation is in a source and the sentence gives it to the
    speaker the source names; otherwise ``"misquoted"``, ``"speaker"`` (someone
    else said it) or ``"no speaker"``. *before* is the sentence above, where a
    "she said" may find its name."""
    own = _QUOTE_RE.sub(" ", sentence or "")
    claimed = _speakers(own)
    for quote in quotations(sentence):
        parts = [_flat(p) for p in re.split(r"\.\.\.|…|\[[^\]]*\]", quote)]
        parts = [p for p in parts if p]
        if not parts:
            continue
        found = False
        for s in sources:
            host = " ".join(f"{s.title}. {s.text}".split())
            low = f" {_flat(host)} "
            if not all(f" {p} " in low for p in parts):
                continue
            found = True
            if len(quote.split()) < MIN_SPOKEN_WORDS:
                break
            around, above = _attribution(host, " ".join(parts[0].split()[:6]))
            named = _speakers(around)
            if s.post and not named:
                named = {w.lower() for w in _words(s.outlet) if len(w) >= 3}
            if not named and around.rstrip().endswith(":"):
                # "Administrator Joan Teller hailed the catch in a post:"
                runs = [_name_words(r) for r in _NAME_RUN_RE.findall(around)]
                named = {r[-1].lower() for r in runs if len(r) >= 2 and r[0].lower() not in _OPENERS}
            if not claimed:
                near = f"{own} {before}".lower()
                if named and not any(n in near for n in named):
                    return "no speaker"
                if _PRONOUN_SAYS_RE.search(own) and not (
                        _named_in(before) & _named_in(f"{above} {around}")):
                    return "no speaker"
                break
            if any(c in around.lower() or c in named for c in claimed):
                break
            if not named and (any(c in above.lower() for c in claimed)
                              or _speakers(host) <= claimed):
                break
            return "speaker"
        if not found:
            return "misquoted"
    return ""


# --- days -------------------------------------------------------------------

_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December")
_MONTH_NUM = {m.lower(): i for i, m in enumerate(_MONTHS, 1)}
_MONTH_NUM.update({m[:3].lower(): i for i, m in enumerate(_MONTHS, 1)})
_MONTH_NUM["sept"] = 9
_DATE_RE = re.compile(
    r"\b(" + "|".join(sorted(_MONTH_NUM, key=len, reverse=True)) + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b"
    r"(?!\s*(?:percent|%|million|billion))", re.IGNORECASE)
_DATE_DM_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(sorted(_MONTH_NUM, key=len, reverse=True)) + r")\b",
    re.IGNORECASE)
_DAY_NAME_RE = re.compile(r"\b(" + "|".join(_DAYS) + r")s?\b")
#: Day words and how far the day they mean lies from the day they were written.
_RELATIVE = {"today": 0, "tonight": 0, "this morning": 0, "this afternoon": 0,
             "this evening": 0, "yesterday": -1, "last night": -1, "tomorrow": 1}
_RELATIVE_RE = re.compile(r"\b(" + "|".join(sorted(_RELATIVE, key=len, reverse=True)) + r")\b",
                          re.IGNORECASE)


def _month_days(text: str) -> Set[Tuple[int, int]]:
    out = {(_MONTH_NUM[m.group(1).lower()], int(m.group(2))) for m in _DATE_RE.finditer(text or "")
           if m.group(1)[0].isupper()}
    out |= {(_MONTH_NUM[m.group(2).lower()], int(m.group(1))) for m in _DATE_DM_RE.finditer(text or "")
            if m.group(2)[0].isupper()}
    return out


def _days_in(text: str, base: Optional[_dt.date],
             episode_date: _dt.date) -> Tuple[Set[Tuple[int, int]], Set[str]]:
    """The calendar days and the weekdays *text* places things on: dates it
    prints, and weekdays and day words counted from *base*, its own
    publication date."""
    printed, names = _month_days(text), set(_DAY_NAME_RE.findall(text))
    days: Set[_dt.date] = set()
    if base is not None:
        for word in {m.group(1).lower() for m in _RELATIVE_RE.finditer(text)}:
            days.add(base + _dt.timedelta(days=_RELATIVE[word]))
        for name in names:
            gap = (base.weekday() - _DAYS.index(name)) % 7
            days.add(base - _dt.timedelta(days=gap))
            days.add(base + _dt.timedelta(days=(7 - gap) % 7))
    for month, day in printed:
        for year in (episode_date.year - 1, episode_date.year, episode_date.year + 1):
            try:
                d = _dt.date(year, month, day)
            except ValueError:
                continue
            if abs((d - episode_date).days) <= 183:
                days.add(d)
    return ({(d.month, d.day) for d in days} | printed,
            names | {_DAYS[d.weekday()] for d in days})


def _days_meant(sources: Sequence[LeadSource], episode_date: _dt.date) -> Tuple[Set[Tuple[int, int]], Set[str]]:
    """The days the sources place their events on. A post tells of the day it
    was written; the day an article was published is only that."""
    days: Set[Tuple[int, int]] = set()
    names: Set[str] = set()
    for s in sources:
        d, n = _days_in(f"{s.title} {s.text}", s.published, episode_date)
        days, names = days | d, names | n
        if s.post and s.published is not None:
            days.add((s.published.month, s.published.day))
            names.add(_DAYS[s.published.weekday()])
    return days, names


def bad_day(sentence: str, sources: Sequence[LeadSource], episode_date: _dt.date) -> bool:
    """True when the sentence names a date or a weekday no source puts
    anything on."""
    month_days, names = _days_meant(sources, episode_date)
    if _month_days(sentence) - month_days:
        return True
    return bool(set(_DAY_NAME_RE.findall(sentence or "")) - names)


_MONTH_DAY = (r"(?:(?:" + "|".join(_MONTHS) + r")\s+\d{1,2}|\d{1,2}\s+(?:" + "|".join(_MONTHS) + r"))"
              r"(?:st|nd|rd|th)?\b")
#: "On Friday, December 25," at the start; " on Friday morning", "said Friday" inside.
_PLACED_RE = re.compile(
    r"(?:^On\s+|\s+on\s+|(?<=\bsaid)\s+|(?<=\bwrote)\s+|(?<=\bannounced)\s+)"
    r"(?:(?:" + "|".join(_DAYS) + r")\b(?:,?\s+" + _MONTH_DAY + r")?|" + _MONTH_DAY + r")"
    r"(?:\s+(?:morning|afternoon|evening|night)\b)?(?:(?<=\d),|(?<=[a-z]),(?!\s+(?:and|but|which|who)\b))?")


def undated(text: str, sources: Sequence[LeadSource], episode_date: _dt.date) -> str:
    """*text* without a day that only the date above an article gives. Asked
    to say when, the writer takes that one (Dec 26: an update found on
    Wednesday was issued "on Friday"). A day that stands nowhere at all is
    left for :func:`bad_day` to refuse."""
    if not bad_day(text, sources, episode_date):
        return text
    above = [s.published for s in sources if s.published is not None]

    def _cut(m: re.Match) -> str:
        said = m.group(0)
        only_above = (_month_days(said) <= {(d.month, d.day) for d in above}
                      and set(_DAY_NAME_RE.findall(said)) <= {_DAYS[d.weekday()] for d in above})
        return "" if only_above and bad_day(said, sources, episode_date) else said

    out = _unquoted(text, lambda part: _PLACED_RE.sub(_cut, part)).strip()
    return out[:1].upper() + out[1:]


#: "as of today", "until yesterday": the preposition is there already.
_BEFORE_DAY_RE = re.compile(
    r"\b(?:of|by|until|till|since|from|for|before|after|through|on|than|between|and|or)\s+$",
    re.IGNORECASE)
#: "Today marks the first time": the day word is the subject.
_DAY_IS_RE = re.compile(r"\s+(?:marks?|marked|is|was|will be|has been)\b", re.IGNORECASE)
#: A sentence that tells what happened, as against one that says how things are.
_PAST_RE = re.compile(
    r"\b(?:was|were|did|had|said|told|went|came|took|began|made|held|flew|sent|got|gave|left|led|"
    r"won|lost|fell|rose|hit|set|put|cut|met|ran|saw|wrote|spoke|struck|shot|sold|bought|brought|"
    r"broke|grew|drew|paid|kept|built|caught|found|\w{3,}ed)\b", re.IGNORECASE)


def _unquoted(text: str, change: Callable[[str], str]) -> str:
    """*text* with *change* made to everything but its quotations."""
    out, at = [], 0
    for q in _QUOTE_RE.finditer(text):
        out += [change(text[at:q.start()]), q.group(0)]
        at = q.end()
    return "".join(out + [change(text[at:])])


def pin_day_words(sentence: str, published: Optional[_dt.date],
                  episode_date: _dt.date) -> str:
    """"yesterday" as the day it meant when its source was published: its
    weekday, or its date when that is more than six days back. "Today, the
    company holds a permit" says how things are, so there the word goes. A
    word that is still true on the episode's own date stays, and so does one
    inside a quotation: it is the speaker's."""
    if published is None or published == episode_date:
        return sentence
    plain = _QUOTE_RE.sub(" ", sentence)
    gone = "\x00"

    def _sub(m: re.Match) -> str:
        word = m.group(1)
        meant = published + _dt.timedelta(days=_RELATIVE[word.lower()])
        if meant > episode_date + _dt.timedelta(days=6):
            return word
        day = _DAYS[meant.weekday()] if (episode_date - meant).days <= 6 else (
            f"{_MONTHS[meant.month - 1]} {meant.day}")
        if (_DAY_IS_RE.match(m.string, m.end()) or m.string[m.end():m.end() + 2] in ("'s", "’s")
                or _BEFORE_DAY_RE.search(m.string[:m.start()])):
            return day
        if word.lower() == "today" and not _PAST_RE.search(plain):
            return gone
        return f"{'On' if word[0].isupper() else 'on'} {day}"

    text = _unquoted(sentence, lambda part: _RELATIVE_RE.sub(_sub, part))
    if gone in text:
        text = re.sub(r"^\s*" + gone + r",?\s*|,?\s*" + gone + r"(?=\s*[.,;:!?])", "", text)
        text = " ".join(text.replace(gone, " ").split())
        text = text[:1].upper() + text[1:]
    return text


#: "December 5, 2026", "5 December 2026", "in May 2026".
_YEAR_AFTER_RE = re.compile(
    r"\b((?:\d{1,2}(?:st|nd|rd|th)?\s+)?(" + "|".join(_MONTHS) + r")(?:\s+(\d{1,2})(?:st|nd|rd|th)?)?)"
    r",?\s+(20\d\d)\b(,(?=\s+(?:as|at|by|for|from|in|of|on|to|with)\b))?")
#: Days back from the episode over which a month and a day need no year, and
#: days ahead of it.
YEAR_UNSAID_BACK, YEAR_UNSAID_AHEAD = 300, 60


def drop_year(text: str, episode_date: _dt.date) -> str:
    """The date without its year where a listener knows it: within ten months
    back or two ahead, unless it is the next year's and stands beside a later
    one ("January 30 for new models and September 1, 2028"). A quotation keeps
    its words."""
    def _sub(m: re.Match) -> str:
        try:
            meant = _dt.date(int(m.group(4)), _MONTH_NUM[m.group(2).lower()], int(m.group(3) or 15))
        except ValueError:
            return m.group(0)
        back = (episode_date - meant).days
        if not -YEAR_UNSAID_AHEAD <= back <= YEAR_UNSAID_BACK or (
                meant.year > episode_date.year and len(set(re.findall(r"\b20\d\d\b", m.string))) > 1):
            return m.group(0)
        # The comma after a year is the year's own, but for "Friday, December 25, 2026, from".
        paired = re.search(r"(?:" + "|".join(_DAYS) + r"),\s+$", m.string[:m.start()])
        return m.group(1) + (m.group(5) or "" if paired else "")

    return _unquoted(text or "", lambda part: _YEAR_AFTER_RE.sub(_sub, part))


#: "Thursday, December 4", "Thursday, 4 December 2026".
_WEEKDAY_DATE_RE = re.compile(
    r"\b(" + "|".join(_DAYS) + r")(,?\s+(?:the\s+)?(?:(" + "|".join(_MONTHS) + r")\s+(\d{1,2})|"
    r"(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(_MONTHS) + r"))(?:st|nd|rd|th)?\b(?:,?\s+(20\d\d)\b)?)")
#: "Tuesday through Friday, December 8 to 12": the date is the first day's.
_DAY_RANGE_RE = re.compile(r"\b(?:" + "|".join(_DAYS) + r")\s*(?:to|through|until|and|or|[-–])\s*$")


def right_weekday(text: str, episode_date: _dt.date) -> str:
    """The weekday beside a date as the calendar has it. The date is the
    source's and the weekday the researcher's own count, which was one day
    out for the same Friday in five tests of eight ("Thursday, December 4")."""
    def _sub(m: re.Match) -> str:
        if _DAY_RANGE_RE.search(m.string[:m.start()]):
            return m.group(0)
        month = _MONTH_NUM[(m.group(3) or m.group(6)).lower()]
        day = int(m.group(4) or m.group(5))
        years = [int(m.group(7))] if m.group(7) else range(episode_date.year - 1, episode_date.year + 2)
        for year in years:
            try:
                meant = _dt.date(year, month, day)
            except ValueError:
                continue
            if m.group(7) or -YEAR_UNSAID_AHEAD <= (episode_date - meant).days <= YEAR_UNSAID_BACK:
                return _DAYS[meant.weekday()] + m.group(2)
        return m.group(0)

    return _unquoted(text or "", lambda part: _WEEKDAY_DATE_RE.sub(_sub, part))


# --- a figure or a date beside what it belongs to ----------------------------

_MONTH_WORD = r"(" + "|".join(sorted(_MONTH_NUM, key=len, reverse=True)) + r")"
#: "in September", "since late May", "October 2026": a month without its day.
_MONTH_ONLY_RE = re.compile(
    r"(?:\b(?:in|since|by|until|from|of|during|through|before|after|early|mid|late|last|next|this)[\s-]+"
    + _MONTH_WORD + r"\b(?!\.?\s+\d{1,2}\b))|(?:\b" + _MONTH_WORD + r"\.?,?\s+20\d\d\b)", re.IGNORECASE)
_MONTHS_AGO = {"last month": -1, "a month ago": -1, "this month": 0, "next month": 1}
#: Content words a source sentence shares with ours when both are about the
#: same thing.
SAME_THING_WORDS = 2


def _months_in(text: str, base: Optional[_dt.date]) -> Set[int]:
    out = {month for month, _day in _month_days(text)}
    out |= {_MONTH_NUM[w.lower()] for w in re.findall(r"\b" + _MONTH_WORD + r"\b", text or "", re.IGNORECASE)
            if w[0].isupper()}
    if base is not None:
        out |= {(base.month - 1 + n) % 12 + 1 for words, n in _MONTHS_AGO.items()
                if words in (text or "").lower()}
    return out


def _around(quote: str, source: LeadSource) -> str:
    """The source's sentence that holds *quote*, with the one on each side."""
    lines = _lines(source.text)
    words = _content(quote)
    if not lines or not words:
        return quote
    at = max(range(len(lines)), key=lambda i: len(words & _content(lines[i])))
    return " ".join([quote] + lines[max(0, at - 1):at + 2])


def _counts_the_same(text: str, f: Figure, note: str) -> bool:
    """Whether *note* counts by the figure what *text* counts by it ("27-country"
    and "all 27 countries"). A unit vouches for nothing: three months are three
    months of anything."""
    m = re.match(r"[\s-]+([a-z]{3,})", text[f.start + len(f.raw):])
    if m is None or re.fullmatch(_UNIT_WORDS + r"|percent|dollars?|euros?|pounds?|miles?|"
                                 r"kilomet(?:er|re)s?|met(?:er|re)s?|feet|mph", m.group(1)):
        return False
    return any(_same_stem(m.group(1), noun) for noun in re.findall(
        rf" {re.escape(_flat(f.raw))} (\w+)", f" {_flat(note)} "))


def out_of_place(text: str, support: List["LeadFact"], sources: Sequence[LeadSource], *,
                 given: str, episode_date: _dt.date, years: Iterable[int] = (),
                 notes: Sequence[str] = ()) -> str:
    """The figure or date in *text* that its sources give for something else,
    or "".

    A number that is somewhere in an article can still be the wrong number
    for this sentence (the month one thing began, printed on another). Each
    figure and date must stand in or beside the words the sentence rests on,
    or count in one of the *notes* what it counts here; failing that, it must
    be in a source sentence about the same thing, which then joins *support*."""
    near = [(_around(f.quote, f.source), f.source) for f in support]
    known = known_figures(" ".join([given] + [t for t, _s in near]))
    words = _content(text)

    def _joins(gives: Callable[[str, LeadSource], bool]) -> bool:
        best: Tuple[int, Optional[LeadFact]] = (SAME_THING_WORDS - 1, None)
        for s in sources:
            for line in _lines(s.text):
                shared = len(words & _content(line))
                if shared > best[0] and gives(line, s):
                    best = (shared, LeadFact(n=0, kind="detail", source=s, quote=line))
        if best[1] is None:
            return False
        support.append(best[1])
        return True

    for f in _missing_figures(text, known, years):
        if any(_counts_the_same(text, f, n) for n in notes):
            continue
        slack = max(f.slack, 0.02 * f.value if _APPROX_RE.search(text[:f.start]) else 0.0)
        if not _joins(lambda line, _s: _gives(known_figures(line), f.value, slack)):
            return f.raw
    days: Set[Tuple[int, int]] = set(_month_days(given))
    months: Set[int] = _months_in(given, None)
    for t, s in near:
        days |= _days_in(t, s.published, episode_date)[0]
        months |= _months_in(t, s.published)
        if s.published is not None:
            days.add((s.published.month, s.published.day))
    for month, day in sorted(_month_days(text) - days):
        if not _joins(lambda line, s: (month, day) in _days_in(line, s.published, episode_date)[0]):
            return f"{_MONTHS[month - 1]} {day}"
    for m in _MONTH_ONLY_RE.finditer(text):
        month = _MONTH_NUM[(m.group(1) or m.group(2)).lower()]
        if month not in months and not _joins(lambda line, s: month in _months_in(line, s.published)):
            return _MONTHS[month - 1]
    return ""


#: Share of a sentence's content words a source sentence must use to vouch
#: for a name the notes do not carry.
SAME_EVENT_SHARE = 0.4


def stray_names(text: str, facts: Sequence["LeadFact"], support: List["LeadFact"],
                sources: Sequence[LeadSource], *, given: str) -> List[str]:
    """The names in *text* that stand near none of the facts.

    A launch pad somewhere in an article is not the pad of this launch. A name
    has to be in a note, beside the words a fact quotes, or in a source
    sentence about the same event, which then joins *support*."""
    near = " ".join([given] + [f"{s.outlet} {s.title}" for s in sources]
                    + [f"{f.note} {_around(f.quote, f.source)}" for f in [*facts, *support]])
    words = _content(text)
    out: List[str] = []
    for name in unsupported_names(text, near):
        need = max(SAME_THING_WORDS + 1, SAME_EVENT_SHARE * len(words))
        best: Tuple[float, Optional[LeadFact]] = (need, None)
        for s in sources:
            for line in _lines(s.text):
                shared = len(words & _content(line))
                if shared >= best[0] and not unsupported_names(f"at {name}", line):
                    best = (shared + 0.5, LeadFact(n=0, kind="detail", source=s, quote=line))
        if best[1] is None:
            out.append(name)
        else:
            support.append(best[1])
    return out


#: "In 2026", "this year", "over the past two weeks": a span holds many events.
_SPAN_RE = re.compile(
    r"\b(?:(?:in|during|through|throughout|over|since)\s+20\d\d|this year|"
    r"(?:over|in|during) the (?:past|last|first) (?:[\w-]+ )?(?:weeks|months|years?))\b", re.IGNORECASE)


def two_events(text: str, support: Sequence["LeadFact"]) -> str:
    """"September 28 and November 14" when *text* tells notes that are placed
    on different days and names neither a day nor a span, or "". Told that way
    they are one event: the ship caught in November had not carried
    September's satellites (Dec 27 2026)."""
    if (_month_days(text) or _DAY_NAME_RE.search(text) or _MONTH_ONLY_RE.search(text)
            or _SPAN_RE.search(text)):
        return ""
    dated = [days for days in (_month_days(f.note) for f in support) if days]
    for i, days in enumerate(dated):
        for others in dated[i + 1:]:
            if not days & others:
                return " and ".join(f"{_MONTHS[month - 1]} {day}"
                                    for month, day in (min(days), min(others)))
    return ""


#: Counts and clocks that a listener in North America does not live by.
_FAR_UNIT_RE = re.compile(
    r"\b(?:(?i:lakhs?|crores?)|FY\s?\d{2,4}"
    r"|(?<=[\dm.] )(?:IST|CET|CEST|BST|MSK|JST|KST|SGT|HKT|AEST|AEDT|NZDT))\b")

_UNIT_RE = re.compile(
    r"[\s-]+(second|minute|hour|day|week|month|year)s?\s+(after|before|into)\s+"
    r"((?:the |its |their |that |this |a |an )?[\w'’-]+(?:[\s-](?!on\b|in\b|at\b|and\b|as\b|with\b|"
    r"from\b|to\b|for\b|while\b|when\b|the\b|its\b|their\b|a\b|an\b|it\b|they\b)[\w'’-]+){0,3})",
    re.IGNORECASE)
_OFF_THE_PAD_RE = re.compile(r"\b(?:leaving|(?:it |they )?left|clearing|(?:it )?cleared)\s+(?:the|its)\s+"
                             r"(?:launch\s+)?(?:pad|tower)\b", re.IGNORECASE)
_UNIT_WORDS = r"(?:second|minute|hour|day|week|month|year)s?"
_APPROX_WORDS = (r"(?:about|around|nearly|almost|roughly|approximately|some|over|under|more than|"
                 r"less than|at least|up to|close to|just|only|as \w+ as)")
#: The words a length of time hangs on; without it they hang in the air.
_HANGING_RE = re.compile(
    r"(?:[\s,]+(?:for|in|within|by|until|till|from|between|at|of|to|and|or|only|just|lasting|starting))+\s*$",
    re.IGNORECASE)
#: One moment under several names.
_SAME_MOMENT = ({"liftoff", "launch", "launching", "launched", "lifted", "lifting", "takeoff"},
                {"landing", "landed", "touchdown", "touched"},
                {"separation", "separated", "separating"})


def _moment(text: str) -> Set[str]:
    text = _OFF_THE_PAD_RE.sub("liftoff", text)
    words = {re.sub(r"[-'’]", "", w) for w in _words(text)}
    words |= {w for w in _words(text.replace("-", " "))}
    for group in _SAME_MOMENT:
        if words & group:
            words |= group
    return {w for w in words if len(w) >= 4 and w not in _OPENERS}


def _range_start(text: str, start: int) -> int:
    """Where the range opens that closes on the figure at *start*: "for 5 to
    12 minutes before it fades" lost its second half and kept "for 5 to"."""
    join = re.search(r"(?:\s+(?:to|and|or)\s+|\s*[-–]\s*)$", text[:start], re.IGNORECASE)
    if join:
        for f in figures(text[:join.start()]):
            if f.start + len(f.raw) == join.start():
                return f.start
    return start


def uncount(text: str, sources: Sequence[LeadSource]) -> Tuple[str, str]:
    """``(text, removed)``: a length of time counted from an event its source
    does not count it from goes ("six minutes after liftoff", where the source
    says six minutes after separation). A sentence that holds it in its middle
    no longer stands without it and comes back empty."""
    for f in figures(text):
        m = _UNIT_RE.match(text, f.start + len(f.raw))
        if not m:
            continue
        off = _OFF_THE_PAD_RE.match(text, m.start(3))
        unit, mine = m.group(1).lower(), _moment(off.group() if off else m.group(3))
        end = off.end() if off else m.end()
        known = False
        for s in sources:
            lines = _lines(s.text)
            for i, line in enumerate(lines):
                for g in figures(line):
                    u = re.match(r"[\s-]+" + unit + r"s?\b(\s+(?:after|before|into)\s+|\s+(?:ahead|in advance)\b)?",
                                 line[g.start + len(g.raw):], re.IGNORECASE)
                    if not u or not _gives([g], f.value, f.slack):
                        continue
                    if (u.group(1) or "").strip().lower() in ("ahead", "in advance"):
                        if m.group(2).lower() == "before":  # of what the sentence is about
                            return text, ""
                        continue
                    if u.group(1):
                        theirs = line[g.start + len(g.raw) + u.end():]
                    else:
                        # "about six minutes later": counted from the sentence above.
                        above = lines[i - 1] if i else ""
                        theirs = f"{line} " + re.sub(
                            r"[^\s,]+\s+" + _UNIT_WORDS + r"\s+(?:after|before)\s+[^,.;]+", " ", above)
                    known = True
                    if mine & _moment(theirs):
                        return text, ""
        if not known:
            continue
        start = _range_start(text, f.start)
        lead = re.search(r"\b" + _APPROX_WORDS + r"\s+$", text[:start], re.IGNORECASE)
        start = lead.start() if lead else start
        removed, head, tail = text[start:end], text[:start], text[end:]
        if head.strip() and tail.strip(" .;!?"):
            return "", removed
        head = _HANGING_RE.sub("", head)
        if not head.strip():
            tail = tail.lstrip(" ,;")
            tail = tail[:1].upper() + tail[1:]
        rest = re.sub(r"\s+(?=[.,;])", "", " ".join(f"{head.rstrip()} {tail}".split()))
        return (rest if len(rest.split()) >= 5 else ""), removed
    return text, ""


# --- one sentence against the rest ------------------------------------------

#: A sentence about the coverage instead of the event.
_META_RE = re.compile(
    r"\b(?:earlier|previous|prior|recent|other|media|press|news) coverage\b|"
    r"\bcoverage (?:of|has|have|from|describes?|notes?)\b|"
    r"\bthe (?:sources?|articles?|reports?|outlets?|coverage) (?:do(?:es)? not|did not|"
    r"don['’]t|doesn['’]t|give no|gives no|offers? no|leaves?|says? nothing)\b|"
    r"\bno (?:further|additional|other) details\b|"
    r"\b(?:sources?|articles?|outlets?) (?:differ|disagree|vary)\b|"
    r"^(?:media |press |news )?report(?:s|ing) (?:ties?|tied|links?|linked|says?|said|suggests?|"
    r"suggested|indicates?|indicated|shows?|showed|describes?|described)\b|"
    r"\baccording to (?:media |press |news )?reports\b", re.IGNORECASE)

#: "This complicated the talks": what This stands for was a sentence of the
#: source, not one of ours.
_POINTS_BACK_RE = re.compile(
    r"^(?:This|That|These|Those)\s+(?:also\s+|then\s+|now\s+)?(?:complicated|means|meant|leads?|led|follows|"
    r"followed|comes?|came|makes?|made|gives?|gave|allows|allowed|puts?|leaves?|left|raises|raised|"
    r"shows|showed|adds|added|brings|brought|reflects|reflected|requires|required|happened|prompted|"
    r"caused|includes|included|would|could|will|has|had)\b")

#: "He added", "those terms": words that take their meaning from the sentence
#: before.
_PRONOUN_OPENS_RE = re.compile(r"^(he|she|they|it|his|her|their|its)\b", re.IGNORECASE)
_THOSE_RE = re.compile(
    r"\b(?:[Tt]hose|[Tt]hese|[Ss]uch|[Tt]hat|[Tt]his)\s+(?:[A-Z]{2,5}\s+)?([a-z][\w’'-]{2,})")

#: Share of a sentence's content words an earlier sentence, or all of them
#: together, already said when it brings no new figure, name or quotation.
RESTATED_BY_ONE = 0.65
RESTATED_BY_ALL = 0.75
#: The same for a sentence that tells a fact of its own: naming the subject
#: again is not telling it again.
RESTATED_OWN_FACT = 0.8
#: Content words two sentences share when they tell one amount twice.
SAME_AMOUNT_WORDS = 3
#: Share of a sentence's content words its sources must use.
MIN_VOCABULARY = 0.5
#: Words of a source's own phrasing in one run, outside a quotation.
MAX_COPIED_WORDS = 10


def _content(text: str) -> Set[str]:
    from engine.script_audit import _fact_salient
    return _fact_salient(text or "")


#: "6:18 a.m.", "4 p.m.", "11:18 UTC".
_TIME_RE = re.compile(r"\b\d{1,2}(?:[:.](\d{2}))?\s*(?:[ap]\.?\s?m\b\.?|(?:UTC|GMT)\b)", re.IGNORECASE)
#: The first, the only, the largest: a fact though no figure or name carries it.
_FIRSTS_RE = re.compile(
    r"\b(?:first(?![\s-]+(?:stage|quarter|half|officer|lady|name|class))|only|never|record|largest|biggest|"
    r"highest|lowest|fastest|slowest|longest|shortest|oldest|youngest|fewest)\b", re.IGNORECASE)


def _sums(text: str) -> Set[float]:
    """The sums of money in *text*."""
    return {f.value for f in figures(text)
            if f.raw[:1] in "$€£" or re.match(r"[\s-]*(?:US\s+)?(?:dollars?|euros?|pounds?)\b",
                                              text[f.start + len(f.raw):], re.IGNORECASE)}


def _new_facts(sentence: str, earlier: str) -> bool:
    """A number, a name, a first or a quotation the earlier sentences do not
    have. One moment on another time zone's clock is not one."""
    if quotations(sentence):
        return True
    minutes = {m.group(1) or "00" for m in _TIME_RE.finditer(earlier)}
    if any((m.group(1) or "00") not in minutes for m in _TIME_RE.finditer(sentence)):
        return True
    said = {f.value for f in figures(_TIME_RE.sub(" ", earlier))}
    if any(f.value > 1 and f.value not in said for f in figures(_TIME_RE.sub(" ", sentence))):
        return True
    if {w.lower() for w in _FIRSTS_RE.findall(sentence)} - {w.lower() for w in _FIRSTS_RE.findall(earlier)}:
        return True
    return bool(unsupported_names(_TIME_RE.sub(" ", sentence), earlier))


def _amounts(text: str) -> Set[float]:
    """The figures that count or measure something. The number of a flight, a
    ship or a launch pad is a name."""
    out: Set[float] = set()
    for f in figures(text):
        before = (text or "")[:f.start].rstrip().split(" ")[-1]
        named = (before[:1].isupper() and before.lower() not in _OPENERS
                 and not f.raw.startswith(("$", "€", "£")))
        if f.value >= SMALL_COUNT and not named and not text[:f.start].endswith("-"):
            out.add(f.value)
    return out


def leans_on(text: str, gone: str, kept: Sequence[str] = ()) -> bool:
    """True when *text* is not understood without *gone*, the sentence that
    stood before it: it opens on a pronoun for someone or something named
    there, or on that sentence's noun ("those terms")."""
    plain = _QUOTE_RE.sub(" ", text).strip()
    if _PRONOUN_OPENS_RE.match(plain) and not _PRONOUN_OPENS_RE.match(gone):
        return True
    only_there = _content(gone).difference(*map(_content, kept))
    return any(_content(noun) & only_there for noun in _THOSE_RE.findall(plain))


def restates(sentence: str, kept: Sequence[str], *, own_fact: bool = False,
             outlets: Sequence[str] = ()) -> bool:
    """True when the sentences before it already said this: it brings no new
    figure, name or quotation, and either their words or one of their amounts
    (the same 50,000 miles, told a second way). One sum of money paid for one
    thing is one fact, whatever month a second outlet puts it in.

    With *own_fact* the sentence tells a fact none of them told, so only a
    sentence it nearly repeats is held against it."""
    words = _content(sentence)
    if not kept or not words:
        return False
    earlier = [_content(k) for k in kept]
    sums = _sums(sentence)
    if any(sums & _sums(k) and len(words & e) >= SAME_AMOUNT_WORDS for k, e in zip(kept, earlier)):
        return True
    if _new_facts(sentence, " ".join([*kept, *outlets])):
        return False
    share = max(len(words & e) for e in earlier) / len(words)
    if own_fact:
        return share >= RESTATED_OWN_FACT
    if share >= RESTATED_BY_ONE:
        return True
    if len(words & set().union(*earlier)) >= RESTATED_BY_ALL * len(words):
        return True
    amounts = _amounts(sentence)
    return any(amounts & _amounts(k) and len(words & e) >= SAME_AMOUNT_WORDS
               for k, e in zip(kept, earlier))


def copied_run(sentence: str, sources: Sequence[LeadSource]) -> int:
    """How many words of a source's own phrasing the sentence takes over in
    one run, its quotations aside. Names and figures inside the run are not
    counted: there is one way to write "Space Launch Complex 4 East"."""
    best = 0
    texts = [" " + " ".join(_words(f"{s.title}. {s.text}")) + " " for s in sources]
    for part in _QUOTE_RE.split(sentence or "")[::2]:
        tokens = _WORD_RE.findall(part)
        mine = [t.lower() for t in tokens]
        plain = [int(t[:1].islower()) for t in tokens]
        for text in texts:
            stop = 0
            for start in range(len(mine)):
                stop = max(stop, start)
                while stop < len(mine) and f" {' '.join(mine[start:stop + 1])} " in text:
                    stop += 1
                best = max(best, sum(plain[start:stop]))
    return best


# ---------------------------------------------------------------------------
# Checking the answer
# ---------------------------------------------------------------------------

@dataclass
class LeadFact:
    n: int
    kind: str
    source: LeadSource
    quote: str
    #: The researcher's own wording, all the writer sees of the fact.
    note: str = ""
    #: 3 the story cannot be told without it ... 1 it completes the record.
    weight: int = 2


@dataclass
class LeadSentence:
    text: str
    facts: List[LeadFact] = field(default_factory=list)


@dataclass
class LeadDraft:
    """The checked answer."""

    facts: List[LeadFact] = field(default_factory=list)
    sentences: List[LeadSentence] = field(default_factory=list)
    #: ``(sentence, reason)`` for every sentence that was not kept.
    dropped: List[Tuple[str, str]] = field(default_factory=list)
    #: Facts whose quoted words are in no source.
    unfounded: List[str] = field(default_factory=list)
    #: Every sentence in the order it was written, kept or not.
    written: List[str] = field(default_factory=list)
    #: The story's own first sentence was one of those not kept.
    opening_lost: bool = False
    #: The numbers of the facts a refused sentence told.
    refused_facts: Set[int] = field(default_factory=set)
    #: Sentences of the old item that stay (``carry_over``).
    carried: List[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(s.text for s in self.sentences)

    @property
    def untold(self) -> List[LeadFact]:
        told = {f.n for s in self.sentences for f in s.facts}
        return [f for f in self.facts if f.n not in told]

    @property
    def lost(self) -> List[LeadFact]:
        """The facts the story cannot do without that went with a refused
        sentence."""
        return [f for f in self.untold if f.weight >= 3 and f.n in self.refused_facts]


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _note_of(raw: str, quote: str, source: LeadSource, sources: Sequence[LeadSource],
             known: str, given: Sequence[Figure], episode_date: _dt.date) -> str:
    """The researcher's note when every figure, name, day and quotation in it
    is in the sources; otherwise the quoted words, their day words pinned."""
    note = right_weekday(unmark(_plain_figures(" ".join((raw or "").split())), sources), episode_date)
    note = undated(drop_year(note, episode_date), sources, episode_date)
    years = range(episode_date.year - 1, episode_date.year + 2)
    if (len(note.split()) >= 3
            and not unsupported_figures(note, given, years)
            and not unsupported_names(note, known)
            and bad_quotation(note, sources) != "misquoted"
            and not bad_day(note, sources, episode_date)):
        return note
    return drop_year(pin_day_words(quote, source.published, episode_date), episode_date)


def _host(quote: str, number: int, sources: Sequence[LeadSource]) -> Optional[LeadSource]:
    """The source that prints *quote*: the one named, else any other."""
    from engine.claims import fuzzy_contains
    if len(quote.split()) < 3:
        return None
    order = sorted(sources, key=lambda s: s.number != number)
    return next((s for s in order if fuzzy_contains(quote, f"{s.title}. {s.text}")), None)


def _quoted(entry: dict) -> str:
    return " ".join(str(entry.get("quote") or "").split()).strip("“”\"")


def check_facts(raw: Sequence[dict], sources: Sequence[LeadSource], *, headline: str = "",
                episode_date: _dt.date) -> Tuple[List[LeadFact], List[str]]:
    """``(facts, unfounded)``: the facts whose quoted words are in a source,
    and the quoted words that are in none."""
    known = " ".join([f"{s.outlet} {s.title} {s.text}" for s in sources] + [headline])
    given_figures = known_figures(known)
    facts: List[LeadFact] = []
    unfounded: List[str] = []
    taken: Set[int] = set()
    for i, f in enumerate(raw, 1):
        quote = _quoted(f)
        n = _int(f.get("n")) or i
        if len(quote.split()) < 3 or n in taken:
            continue
        host = _host(quote, _int(f.get("source")), sources)
        if host is None:
            unfounded.append(quote)
            continue
        kind = str(f.get("kind") or "").strip().lower()
        taken.add(n)
        note = _note_of(str(f.get("note") or ""), quote, host, sources, known, given_figures,
                        episode_date)
        if _in_common(note, quote) < SAME_THING_WORDS:
            # The words copied beside it say something else (Dec 24: the lifted
            # limit, quoted from the sentence after): the source's own
            # sentence on it is its evidence.
            says_it = _found_support(note, [host]) or _found_support(note, sources)
            if says_it is not None:
                host, quote = says_it.source, says_it.quote
        facts.append(LeadFact(
            n=n, kind=kind if kind in KINDS else "detail", source=host, quote=quote, note=note,
            weight=min(3, max(1, _int(f.get("weight")) or 2))))
    return facts, unfounded


def _in_common(a: str, b: str) -> int:
    """The content words and the figures two texts share."""
    return len(_content(a) & _content(b)) + len(
        {f.value for f in figures(a)} & {f.value for f in figures(b)})


def _found_support(sentence: str, sources: Sequence[LeadSource]) -> Optional[LeadFact]:
    """The source sentence that says most of what *sentence* says, for a
    sentence whose own facts did not check out."""
    words = _content(sentence)
    if len(words) < 3:
        return None
    best: Tuple[float, Optional[LeadFact]] = (0.0, None)
    for s in sources:
        for line in _lines(s.text):
            share = len(words & _content(line)) / len(words)
            if share > best[0]:
                best = (share, LeadFact(n=0, kind="detail", source=s, quote=line))
    return best[1] if best[0] >= 0.5 else None


#: Fewer words than this beside a semicolon are an entry in a list.
MIN_CLAUSE_WORDS = 5


#: "$40 million US", as Canadian outlets print it: the sign says dollars.
_US_AFTER_RE = re.compile(
    r"(\$[\d.,]*\d(?:[\s-](?:thousand|million|billion|trillion))?)\s+USD?\b(?=\s+[a-z]|\s*[.,;:)]|\s*$)")


#: "costed at 15.6-billion-euro", "is 2-million-square-foot": the shape such a
#: measure has before a noun, where no noun follows.
_HYPHENED_RE = re.compile(
    r"(?<![\w-])(\d[\d.,]*)-(?:(million|billion|trillion)-)?(euro|dollar|pound|acre|mile|square-foot)"
    r"(?=\s*(?:[.,;:)]|$)|\s+(?:and|as|at|but|by|for|from|in|of|on|or|to|which|while|with)\b)")


def _plain_figures(text: str) -> str:
    """Sums and rough numbers as they are said, whatever shape an outlet
    prints them in."""
    text = re.sub(r"\$\s+(?=\d)", "$", text.replace("US$", "$"))
    text = _unquoted(text, lambda part: _HYPHENED_RE.sub(
        lambda m: " ".join(filter(None, (m[1], m[2], {"square-foot": "square feet"}.get(m[3], f"{m[3]}s")))), part))
    text = re.sub(r"\b([Aa])n? ~\s?(?=[$€£]?\d)", r"\1 roughly ", text)
    text = re.sub(r"~\s?(?=[$€£]?\d)", "about ", text)
    return _unquoted(text, lambda part: _US_AFTER_RE.sub(r"\1", part))


def _one_each(raw: Sequence[dict]) -> List[dict]:
    """The story's entries, each of them one sentence: two that a semicolon
    joins are two to a listener."""
    out: List[dict] = []
    for entry in raw:
        text = _plain_figures(" ".join(str(entry.get("text") or "").replace("**", "").split()))
        parts = [x.strip() for x in _unquoted(
            text, lambda part: part.replace("; ", "\x00")).split("\x00")]
        if ":" in parts[0] or min(len(x.split()) for x in parts) < MIN_CLAUSE_WORDS:
            parts = [text]
        parts = parts[:1] + [re.sub(r"^and\s+", "", x) for x in parts[1:]]
        for x in parts[:-1]:
            out.append({**entry, "text": f"{x[:1].upper()}{x[1:]}."})
        out.append({**entry, "text": parts[-1][:1].upper() + parts[-1][1:] if parts[1:] else text})
    return out


def check_story(raw: Sequence[dict], facts: Sequence[LeadFact], sources: Sequence[LeadSource],
                *, headline: str, hook: str, episode_date: _dt.date,
                before: Sequence[str] = (), taken: Sequence[str] = (),
                wrong: Optional[Dict[str, str]] = None, trimmed: bool = True,
                depth: Depth = LEAD) -> LeadDraft:
    """Every sentence of the story held against the facts and the sources.
    *taken* are the sentences another item of the episode already tells,
    *wrong* what the checker found (``misread``); not *trimmed*, the story is
    as long as it was written."""
    draft = LeadDraft(facts=list(facts))
    wrong = {text.rstrip("."): why for text, why in (wrong or {}).items()}
    by_n = {f.n: f for f in facts}
    given = " ".join([headline, hook, *before])
    outlets = [s.outlet for s in sources]
    notes = [f.note for f in facts]
    known = " ".join([f"{s.outlet} {s.title} {s.text}" for s in sources] + [given])
    known_words = _content(known) | _content(" ".join(notes))
    given_figures = known_figures(known)
    years = range(episode_date.year - 1, episode_date.year + 2)
    kept: List[str] = []
    told: Set[int] = set()
    gone = ""  # what was refused since the last sentence that was kept
    for i, entry in enumerate(_one_each(raw)):
        text = str(entry.get("text") or "")
        if len(text.split()) < 3:
            continue
        numbers = entry.get("facts")
        numbers = numbers if isinstance(numbers, list) else [numbers]
        support = [by_n[k] for k in dict.fromkeys(_int(x) for x in numbers) if k in by_n]
        own = {f.n for f in support}
        host = _host(_quoted(entry), _int(entry.get("source")), sources)
        if host is not None:
            support.append(LeadFact(n=0, kind="detail", source=host, quote=_quoted(entry)))
        if not support:
            found = _found_support(text, sources)
            support = [found] if found else []
        if support:
            text = pin_day_words(text, support[0].source.published, episode_date)
        text = mark_quotations(unmark(text, sources, notes), sources)
        text = drop_year(right_weekday(text, episode_date), episode_date)
        text = month_first(house_capitals(undated(text, sources, episode_date)))

        def _refuse(sentence: str, why: str) -> None:
            nonlocal gone
            gone = f"{gone} {sentence}".strip()
            draft.written.append(sentence)
            draft.dropped.append((sentence, why))
            draft.refused_facts.update(own)
            draft.opening_lost = draft.opening_lost or i == 0

        counted, removed = uncount(text, sources)
        if removed:
            if not counted:
                _refuse(text, "counted from something else")
                continue
            draft.dropped.append((removed, "counted from something else"))
            text = counted
        words = _content(text)
        reason = ""
        if not support:
            reason = "no source"
        elif text.rstrip(".") in wrong:
            reason = f"misread: {wrong[text.rstrip('.')]}"
        elif _META_RE.search(text):
            reason = "about the coverage"
        elif _FIRST_PERSON_RE.search(_QUOTE_RE.sub(" ", text)):
            reason = "someone else's words"
        elif unsupported_figures(text, given_figures, years):
            reason = "figure: " + ", ".join(unsupported_figures(text, given_figures, years))
        elif unsupported_names(text, known):
            reason = "name: " + ", ".join(unsupported_names(text, known))
        elif bad_quotation(text, sources, kept[-1] if kept else ""):
            reason = "quotation: " + bad_quotation(text, sources, kept[-1] if kept else "")
        elif bad_day(text, sources, episode_date):
            reason = "day"
        elif words and len(words & known_words) < MIN_VOCABULARY * len(words) and not any(
                _in_common(text, f"{f.note} {f.quote}") >= SAME_THING_WORDS for f in support):
            reason = "wording no source uses"
        elif _POINTS_BACK_RE.match(text):
            reason = "points back"
        elif _FAR_UNIT_RE.search(_QUOTE_RE.sub(" ", text)):
            reason = "far unit: " + _FAR_UNIT_RE.search(_QUOTE_RE.sub(" ", text)).group(0)
        elif two_events(text, support):
            reason = "two events: " + two_events(text, support)
        elif gone and leans_on(text, gone, kept):
            reason = "leans on what went"
        elif restates(text, kept, own_fact=bool(own - told), outlets=outlets):
            reason = "said already"
        elif taken and restates(text, taken, own_fact=True, outlets=outlets):
            reason = "another item tells it"
        elif copied_run(text, sources) > MAX_COPIED_WORDS:
            reason = f"copied: {copied_run(text, sources)} words"
        else:
            stray = (out_of_place(text, support, sources, given=given, episode_date=episode_date,
                                  years=years, notes=notes)
                     or ", ".join(stray_names(text, facts, support, sources, given=given)))
            reason = f"out of place: {stray}" if stray else ""
        if reason:
            _refuse(text, reason)
            continue
        gone = ""
        if text[-1] not in ".!?”\"":
            text += "."
        kept.append(text)
        draft.written.append(text)
        told |= own
        draft.sentences.append(LeadSentence(text=text, facts=support))
    if trimmed:
        trim(draft, depth)
    return draft


#: What an editor would tell the writer about a refused sentence. A second
#: telling and a sentence over the ceiling are not faults to put right.
_WHY = {
    "no source": "no article says it",
    "wording no source uses": "no article says it",
    "about the coverage": "it is about the coverage, not about the event",
    "someone else's words": "these are a person's spoken words, told as if they were ours",
    "points back": "it opens on This or That for something said before it",
    "leans on what went": "it is not understood without the sentence before it, which was refused",
    "counted from something else": "the length of time is counted from another event in the articles",
    "day": "no article puts anything on that day",
    "quotation: misquoted": "no article prints the words between the marks",
    "quotation: speaker": "the articles give these words to someone else",
    "quotation: no speaker": "the sentence does not name who said the quoted words",
}


def _why(reason: str) -> str:
    """The plain words for *reason*, or "" when there is nothing to put right."""
    if reason in _WHY:
        return _WHY[reason]
    kind, _, what = reason.partition(": ")
    return {
        "figure": f"no article gives the figure {what}",
        "name": f"no article names {what}",
        "out of place": f"in the articles, {what} belongs to something else",
        "two events": f"it tells what happened on {what} as one event",
        "far unit": f"its listener does not count or tell time in {what}: say it in full, or leave it out",
        "misread": f"the articles say something else: {what}",
        "copied": f"it repeats {what} in a row of an article's own wording",
    }.get(kind, "")


def _taken_in(sentence: LeadSentence) -> List[LeadFact]:
    """The facts a listener takes from it. Three notes packed into one
    sentence of fifty words are heard as one at most."""
    facts = list({(f.n, f.quote): f for f in sentence.facts}.values())
    if facts and len(sentence.text.split()) > LONG_SENTENCE:
        return [max(facts, key=lambda f: f.weight)]
    return facts


def _weight(sentence: LeadSentence) -> Tuple[bool, int, bool, float]:
    """What a listener loses with it: a fact the story cannot be told without,
    then what its facts weigh together, then whether it does more than fill in
    (detail and background), then how much of it is figures and names."""
    facts = _taken_in(sentence)
    words = sentence.text.split()
    names = [w for w in words[1:] if w[:1].isupper()]
    return (any(f.weight >= 3 for f in facts), sum(f.weight for f in facts if f.n) or 2,
            not {f.kind for f in facts} <= {"detail", "background"},
            (len(figures(sentence.text)) + len(names)) / len(words))


def trim(draft: LeadDraft, depth: Depth = LEAD) -> None:
    """Hold the story to its ceiling. The end of a story is what comes next,
    so what weighs least goes, wherever it stands, never simply the tail."""
    while len(draft.sentences) > depth.min_sentences and (
            len(draft.sentences) > depth.max_sentences
            or sum(len(s.text.split()) for s in draft.sentences) > WORDS_SLACK * depth.max_words):
        rest = draft.sentences[1:]
        free = [s for s, after in zip(rest, [*rest[1:], None])
                if after is None or not leans_on(after.text, s.text, [
                    x.text for x in draft.sentences if x is not s and x is not after])]
        least = min(free or rest, key=_weight)
        draft.sentences.remove(least)
        draft.dropped.append((least.text, "over the ceiling"))


# ---------------------------------------------------------------------------
# The new item
# ---------------------------------------------------------------------------

@dataclass
class LeadRewrite:
    #: The digest, rewritten or untouched.
    digest: str
    rewritten: bool = False
    #: Why the item was kept ("" when it was rewritten).
    reason: str = ""
    old_text: str = ""
    new_text: str = ""
    headline: str = ""
    entries: List[dict] = field(default_factory=list)
    draft: Optional[LeadDraft] = None
    sources: List[LeadSource] = field(default_factory=list)
    #: What the researcher read and found to tell another story.
    aside: List[LeadSource] = field(default_factory=list)
    #: ``(sentence, what its passages say)`` for every one the checker refused,
    #: in either draft.
    misread: List[Tuple[str, str]] = field(default_factory=list)
    metrics: Dict[str, Any] = field(default_factory=dict)


def _facts_in(text: str) -> int:
    from engine.script_audit import fact_sentences, fact_states
    return sum(1 for s in fact_states(fact_sentences(text)) if s)


def _specifics(text: str) -> int:
    """The distinct figures and names in *text*: what two texts of unlike
    sentences are compared by."""
    return len({f.value for f in figures(text)}) + len(_named_in(text))


def _hook_losses(hook: str, old: str, new: str) -> List[str]:
    """What the hook promises, the old item told and the new one does not."""
    from engine.digest_lint import figure_matches, figures_in, hook_figures, hook_names
    lost: List[str] = []
    in_new = figures_in(new) + [f"{f.written:g}" for f in figures(new)]
    for fig in hook_figures(hook):
        if figure_matches(fig, figures_in(old)) and not figure_matches(fig, in_new):
            lost.append(fig)
    for name in hook_names(hook):
        key = name.lower().rstrip("s")
        if key in old.lower() and key not in new.lower():
            lost.append(name)
    return lost


#: Share of the headline's content words the new text must tell, and of those
#: a first sentence that was not written as one.
MIN_HEADLINE_TOLD = 0.5
MIN_OPENING_TOLD = 0.3
#: Share of the old item's facts the new one must reach. Short of all of
#: them, because the count takes a fact the old item told twice for two.
MIN_FACTS_KEPT = 0.8
#: A draft that loses this share of its sentences to the checks, and at least
#: this many, is no longer the story that was written: the rest speaks of
#: "that crossing" and "Phase 2" (Nov 28 on the bench, eight of eighteen). At
#: a quarter it threw away ten sentences that held up, because two more had an
#: article's wording and one was misread (Dec 16).
MAX_REFUSED = 0.3
MIN_REFUSED = 3


def house_capitals(text: str) -> str:
    """"Nasa" and "Nato" as this network prints them: British and Indian
    outlets write a spoken abbreviation like a name."""
    return re.sub(r"\b(?:Nasa|Esa|Jaxa|Nato|Isro)\b", lambda m: m.group(0).upper(), text)


#: "On 14 November", "Wednesday, 23 December 2025". A bare "14 November" can
#: count something ("flew 14 November missions") or end a range ("3 to 14
#: November"), so the word before it has to place an event.
_DAY_FIRST_RE = re.compile(
    r"((?:^|\b(?:[Oo]n|[Bb]y|[Uu]ntil|[Ss]ince|[Bb]efore|[Aa]fter|" + "|".join(_DAYS) + r"),?\s+))"
    r"(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(" + "|".join(_MONTHS) + r")\b"
    r"(?:,?\s+(20\d\d)\b)?")


def month_first(text: str) -> str:
    """"On November 14" where a British outlet prints "On 14 November"; a
    quotation keeps its words."""
    def _sub(m: re.Match) -> str:
        day = f"{m.group(1)}{m.group(3)} {int(m.group(2))}"
        return f"{day}, {m.group(4)}" if m.group(4) else day

    return _unquoted(text, lambda part: _DAY_FIRST_RE.sub(_sub, part))


def headline_told(headline: str, text: str) -> float:
    """The share of the headline's words and figures, its year aside, that
    *text* has."""
    def _told(t: str) -> Set[Any]:
        return {f.value for f in figures(t) if f.value > 1} | _content(t.replace("-", " "))
    named = _told(headline) - {float(y) for y in range(1990, 2100)}
    return len(named & _told(text)) / len(named) if named else 1.0


#: Share of the headline's words an article's title has when it is the same one.
SAME_TITLE = 0.8


#: Share of the old item's first sentence a text has when both tell one story:
#: 0.38 to 0.61 on the benches where only the headline's words were other ones
#: ("annual" for "per year"), at most 0.08 where the story was another.
SAME_STORY = 1 / 3


def tells_headline(draft: LeadDraft, headline: str, old: str = "") -> bool:
    """The text has the headline's words, or those of the *old* item's first
    sentence, which tells the same news, or it opens on the news of an
    article that bears this headline and has its figures: "back on top in race
    to be Europe's best-seller" came out as "moved ahead of the Dacia Sandero
    for 2026 so far" and was thrown away for it."""
    if headline_told(headline, draft.text) >= MIN_HEADLINE_TOLD:
        return True
    news = next(iter(_lines(old)), "")
    if _content(news) and headline_told(news, draft.text) >= SAME_STORY:
        return True
    counts = {f.value for f in figures(headline) if f.value > 1 and not 1990 <= f.value < 2100}
    return (counts <= {f.value for f in figures(draft.text)}
            and any(f.kind == "event" and f.weight >= 3 and headline_told(headline, f.source.title) >= SAME_TITLE
                    for s in draft.sentences[:1] for f in s.facts))


def _source_urls(item: LeadItem, sentences: Sequence[LeadSentence]) -> List[str]:
    urls: List[str] = []
    for url in [f.source.url for s in sentences for f in s.facts] + list(item.urls):
        if url and _norm_url(url) not in {_norm_url(u) for u in urls}:
            urls.append(url)
    return urls[:MAX_SOURCE_URLS]


def ledger_entries(sentences: Sequence[LeadSentence], name: str = "lead") -> List[dict]:
    """One claims-ledger entry per sentence and source it stands on."""
    out: List[dict] = []
    for i, s in enumerate(sentences, 1):
        seen: Set[str] = set()
        for f in s.facts:
            if not f.source.url or f.source.url in seen:
                continue
            seen.add(f.source.url)
            out.append({
                "id": f"{name}{i}" + ("" if len(seen) == 1 else f"-{len(seen)}"),
                "claim": s.text,
                "episode_span": s.text,
                "source_url": f.source.url,
                "source_title": f.source.title,
                "supporting_quote": f.quote,
                "confidence": "high",
            })
    return out


def merge_ledger(claims: Optional[List[dict]], old_text: str, new_text: str,
                 entries: Sequence[dict]) -> List[dict]:
    """The digest's ledger with the old item's entries replaced."""
    from engine.claims import fuzzy_contains
    kept = []
    for c in claims or []:
        span = str((c or {}).get("episode_span") or (c or {}).get("script_span") or "").strip()
        if span and fuzzy_contains(span, old_text, threshold=0.8) \
                and not fuzzy_contains(span, new_text, threshold=0.8):
            continue
        kept.append(c)
    return kept + list(entries)


def splice(digest: str, item: LeadItem, sentences: Sequence[LeadSentence]) -> str:
    """The digest with the item's body and Source line replaced; every other
    byte is unchanged."""
    lines = digest.split("\n")
    urls = _source_urls(item, sentences)
    block = [item.head.rstrip(), "   " + " ".join(s.text for s in sentences)]
    if urls:
        block.append("   Source: " + ", ".join(urls))
    return "\n".join(lines[:item.start] + block + lines[item.end:])


HEADLINE_LOST = "it no longer tells its headline"


def _verdict(draft: LeadDraft, item: LeadItem, hook: str, depth: Depth = LEAD) -> str:
    """Why the old item is the better one, or ""."""
    text = draft.text
    old_facts, new_facts = _facts_in(item.body), _facts_in(text)
    # The headline is printed above either text, so what it names is told.
    lost = _hook_losses(hook, item.body, f"{item.headline} {text}")
    if len(draft.sentences) < depth.min_sentences:
        return f"only {len(draft.sentences)} sentences held up"
    refused = sum(bool(_why(why)) for s, why in draft.dropped if s in draft.written)
    if refused >= MIN_REFUSED and refused >= MAX_REFUSED * len(draft.written):
        return f"it came apart, {refused} of its {len(draft.written)} sentences were refused"
    if new_facts < MIN_FACTS_KEPT * old_facts and _specifics(text) < _specifics(item.body):
        return f"{new_facts} facts against the item's {old_facts}"
    if lost:
        return "the hook's " + ", ".join(lost) + " went missing"
    if not tells_headline(draft, item.headline, item.body):
        return HEADLINE_LOST
    if draft.opening_lost and headline_told(
            item.headline, draft.sentences[0].text) < MIN_OPENING_TOLD:
        return "its opening did not hold up"
    return ""


def carry_over(draft: LeadDraft, item: LeadItem, hook: str, sources: Sequence[LeadSource]) -> None:
    """The opening line can promise what none of these articles holds (the
    digest call read it in an entry of its own). No draft can tell that, so
    the old item's sentence stays, beside the one it has most in common with;
    its claims entry stays with it."""
    from engine.digest_lint import figure_matches, figures_in

    def _tells(text: str, thing: str) -> bool:
        if thing[:1].isdigit():
            return figure_matches(thing, figures_in(text) + [f"{f.written:g}" for f in figures(text)])
        return thing.lower().rstrip("s") in text.lower()

    known = " ".join(f"{s.title} {s.text}" for s in sources)
    for lost in _hook_losses(hook, item.body, f"{item.headline} {draft.text}"):
        told = [s.text for s in draft.sentences]
        line = next((x for x in _lines(item.body) if _tells(x, lost)), "")
        if _tells(known, lost) or not line or not told or line in told or restates(line, told):
            continue
        at = max(range(len(told)), key=lambda i: _in_common(line, told[i]))
        draft.sentences.insert(at + 1, LeadSentence(text=line))
        draft.carried.append(line)


def _told_weight(draft: LeadDraft) -> int:
    """What a listener takes from the draft, each fact at the weight the
    researcher gave it."""
    return sum({(f.n, f.quote): f.weight for s in draft.sentences for f in _taken_in(s)}.values())


def editors_note(draft: LeadDraft, verdict: str, depth: Depth = LEAD) -> str:
    """The first draft as an editor hands it back, or "" when nothing in it
    can be put right: every sentence in its place with what is wrong with it,
    so that a second draft mends the first and does not start another."""
    wrong = dict(draft.dropped)
    lines, marked = [], 0
    for i, text in enumerate(draft.written, 1):
        mark = _why(wrong.get(text, ""))
        if mark:
            mark = f"REFUSED: {mark}"
        elif wrong.get(text) == "over the ceiling":
            mark = "NO ROOM"
        elif text in wrong:
            mark = "OUT: said already"
        elif len(text.split()) > LONG_SENTENCE:
            mark = f"TOO LONG to follow by ear, {len(text.split())} words"
        marked += bool(mark) and not mark.startswith("OUT")
        lines.append(f"{i}. {text} [{mark or 'stands'}]")
    for text, reason in draft.dropped:  # a phrase taken out of a sentence that stands
        if text not in draft.written:
            lines.append(f"Taken out of a sentence: “{text}”, because {_why(reason)}")
    if verdict.startswith("the hook's "):
        marked += 1
        lines.append(f"Missing: {verdict}, and the opening line promises it")
    elif verdict == HEADLINE_LOST:
        marked += 1
        lines.append("Missing: what the item's headline says happened, which a listener hears only from you")
    room = depth.max_words - len(draft.text.split())
    untold = [str(f.n) for f in draft.untold if f.weight >= 2 and f.n not in draft.refused_facts]
    if room >= ROOM_WORDS and len(untold) >= 3 and len(draft.sentences) < depth.max_sentences:
        marked += 1
        lines.append(f"Missing: there is room for {room} more words, and the notes {', '.join(untold)} are not told")
    if not marked:
        return ""
    return ("Your first draft came back from the editor:\n" + "\n".join(lines) + "\nReturn the whole "
            "story again. What stands may stay as it is. What was refused is put right, or left out "
            f"where it cannot be. The story still has room for {depth.max_words} words and no more: where "
            "there was no room, choose anew what a listener would least want to miss, and never "
            "stretch a sentence to fit more in.")


def sections_of_one(digest: str) -> List[str]:
    """The sections that hold one item or none (a Short Spot, a deep dive),
    brief lists aside: the item is the section, so the overlap pass after a
    rewrite leaves it."""
    from engine.digest_lint import items, sections
    from engine.digest_overlap import _BRIEF_SECTION_RE
    return [title for title, body in sections(digest)
            if title and len(items(body)) <= 1 and not _BRIEF_SECTION_RE.search(title)]


def rewrite_lead(
    digest: str,
    *,
    articles: Sequence[dict],
    story: Optional[LeadStory] = None,
    tokens: Optional[StoryTokens] = None,
    **how: Any,
) -> LeadRewrite:
    """Item 1 of *digest* written from every listed article on its story.
    *story* is the day's most-carried story when item 1 tells it, else None;
    the rest is ``rewrite_item``'s."""
    item = find_lead_item(digest)
    if item is None or not item.body:
        return LeadRewrite(digest=digest, reason="no numbered lead item")
    return rewrite_item(digest, item, lead_candidates(item, articles, story, tokens),
                        tokens=tokens, **how)


def rewrite_item(
    digest: str,
    item: LeadItem,
    candidates: Sequence[dict],
    *,
    show_name: str,
    episode_date: _dt.date,
    tokens: Optional[StoryTokens] = None,
    notes: Optional[Dict[int, str]] = None,
    research: Callable[[str], str],
    write: Callable[[str], str],
    check: Optional[Callable[[str], str]] = None,
    fetch_more: Optional[Callable[[List[dict]], None]] = None,
    reads_articles: bool = WRITER_READS_ARTICLES,
    taken: Sequence[str] = (),
    depth: Depth = LEAD,
) -> LeadRewrite:
    """*item* of *digest* written from *candidates*, the articles that may
    tell its story, best first.

    *notes* maps an article's ``id()`` to its running-story note. *research*,
    *write* and *check* take a prompt and return the answer's text; *write* is
    called a second time when the first draft lost something the story needs,
    and *check* reads each draft.
    *fetch_more* may read the pages of candidates that carry no full text yet,
    in place. *taken* are sentences another item of the episode tells.
    """
    from engine.digest_lint import hook_line

    out = LeadRewrite(digest=digest, old_text=item.body, headline=item.headline)
    if fetch_more is not None and candidates:
        fetch_more(candidates)

    def _too_little() -> bool:
        total = sum(len(s.text) for s in out.sources)
        out.metrics.update(lead_writer_sources=len(out.sources), lead_writer_source_chars=total)
        if total < depth.min_chars:
            out.reason = f"only {total} characters of reporting on the story"
        return total < depth.min_chars

    out.sources = lead_sources(candidates, most=depth.sources)
    if _too_little():
        return out
    hook = hook_line(digest)
    if tokens is not None and len(tokens.tokens(hook) & tokens.tokens(item.headline)) < MIN_SHARED:
        hook = ""  # it opens the episode on another story
    found = research(research_prompt(
        show_name=show_name, episode_date=episode_date, headline=item.headline,
        sources=out.sources, told=item.body, depth=depth))
    out.aside = set_aside(found, out.sources)
    out.metrics["lead_writer_other_story"] = len(out.aside)
    out.sources = sources = [s for s in out.sources if s not in out.aside]
    if out.aside and _too_little():
        return out
    # The writer reads the articles too, so what was set aside is gone from
    # its prompt with everything that was known by it.
    gone = {s.number for s in out.aside}
    gone_urls = {_norm_url(s.url) for s in out.aside}
    before = told_before([(notes or {}).get(id(a), "") for a in candidates
                          if _norm_url(str(a.get("url") or "")) not in gone_urls])
    facts, unfounded = check_facts(
        [f for f in parse_answer(found, "facts") if _int(f.get("source")) not in gone],
        sources, headline=item.headline, episode_date=episode_date)
    out.metrics["lead_writer_facts_found"] = len(facts)
    if len(facts) < depth.min_sentences:
        out.reason = f"only {len(facts)} facts found"
        return out
    elsewhere = told_elsewhere(digest, item, tokens, [s.url for s in sources])
    sound: Set[str] = set()  # sentences the checker has read and let stand

    def _checked(raw: List[dict]) -> LeadDraft:
        hold = partial(check_story, raw, facts, sources, headline=item.headline, hook=hook,
                       episode_date=episode_date, before=before, taken=taken, depth=depth)
        wrong: Dict[str, str] = {}
        whole = hold(trimmed=False) if check is not None else None
        if whole is not None and whole.sentences:
            try:
                wrong = misread(check(check_prompt(
                    whole, show_name=show_name, episode_date=episode_date)), whole)
                wrong = {text: why for text, why in wrong.items() if text not in sound}
                sound.update(s.text for s in whole.sentences if s.text not in wrong)
            except Exception as exc:  # noqa: BLE001 - it held up against every check in code
                logger.warning("Lead writer: a draft was not read beside its articles (%s)", exc)
        out.misread += wrong.items()
        out.metrics["lead_writer_misread"] = len(out.misread)
        return hold(wrong=wrong)

    drafts: List[Tuple[LeadDraft, str]] = []
    returned = ""
    for attempt in range(MAX_DRAFTS):
        try:
            answer = write(writer_prompt(
                show_name=show_name, episode_date=episode_date, headline=item.headline, hook=hook,
                facts=facts, articles=sources if reads_articles else (), before=before,
                elsewhere=elsewhere, returned=returned, depth=depth))
        except Exception as exc:  # noqa: BLE001 - the first draft is on hand
            if not drafts:
                raise
            logger.warning("Lead writer: no second draft (%s); the first one is used", exc)
            break
        out.metrics["lead_writer_drafts"] = attempt + 1
        raw_story = parse_answer(answer, "story")
        if not raw_story:
            continue
        draft = _checked(raw_story)
        draft.unfounded = unfounded
        carry_over(draft, item, hook, sources)
        drafts.append((draft, _verdict(draft, item, hook, depth)))
        returned = editors_note(*drafts[-1], depth)
        if not returned:
            break
    if not drafts:
        out.reason = "the answer could not be read"
        return out
    draft, out.reason = max(drafts, key=lambda d: (
        not d[1], -len(d[0].lost), not d[0].opening_lost, _told_weight(d[0])))
    out.draft, out.new_text = draft, draft.text
    outlets = {_domain(f.source.url) for s in draft.sentences for f in s.facts} - {""}
    out.metrics.update({
        "lead_writer_facts_told": len(draft.facts) - len(draft.untold),
        "lead_writer_sentences": len(draft.sentences),
        "lead_writer_dropped": len(draft.dropped),
        "lead_writer_outlets": len(outlets),
        "lead_writer_words_before": len(item.body.split()),
        "lead_writer_words_after": len(draft.text.split()),
        "lead_writer_facts_before": _facts_in(item.body),
        "lead_writer_facts_after": _facts_in(draft.text),
    })
    if out.reason:
        return out
    out.digest = splice(digest, item, draft.sentences)
    out.entries = ledger_entries(draft.sentences)
    out.rewritten = True
    return out


def _domain(url: str) -> str:
    from urllib.parse import urlsplit
    host = urlsplit(url or "").netloc.lower()
    return host[4:] if host.startswith("www.") else host
