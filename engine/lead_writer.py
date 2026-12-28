"""The lead story, written once more from all of its articles (Dec 28 2026).

The digest call writes eighteen stories, an essay and a ledger in one answer,
so the day's biggest story gets one eighteenth of its attention. The flagship
depth review (``docs/reviews/flagship_depth_review_2026_12_28.md``) gave that
call the lead from four outlets at 4,000 characters each and a brief that
tells it to use them all; the rehearsals after it still wrote the lead from
one to three outlets, told one fact twice and gave the background as "earlier
coverage". The articles were read and the listener did not hear them.

This step writes ONE item, the way a newsroom does it: a researcher reads and a
writer writes. The first call reads the lead's sources and nothing else and
returns every distinct fact with the words that state it, a note in its own
words and a weight. The second call sees only the notes and tells the story.
(Given the articles and asked for both at once, the model handed back the
articles' own sentences: on the second bench, 95 of 156 copied more than eight words in a row.)
Code checks both answers before a word replaces the item:

* a fact counts only when its quoted words are in the source it names, and a
  note only when its figures, names, days and quotations are;
* a sentence ships only when it rests on such a fact, every figure, name, date
  and quotation in it is in the sources and stands beside what it belongs to,
  and it tells something the sentences before it did not;
* the new item ships only when it carries at least as many facts as the old
  one and still tells its headline and what the hook promises. Anything else
  keeps the item the digest call wrote, with the reason logged.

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
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from engine.digest_lint import _prose, urls_in
from engine.lead_story import MIN_SHARED, STRONG_SHARED, LeadStory, StoryTokens
from engine.story_breadth import outlet_key

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PROMPTS = _REPO_ROOT / "shows" / "prompts" / "_shared"
RESEARCH_PROMPT_PATH = _PROMPTS / "lead_research.txt"
PROMPT_PATH = _PROMPTS / "lead_writer.txt"

#: The two calls. The bench (``scripts/lead_bench.py``) reads other writers
#: beside the shipped one.
RESEARCH_MODEL = "grok-4.3"
WRITER_MODEL = "grok-4.3"
WRITER_EFFORT: Optional[str] = None
RESEARCH_TEMPERATURE = 0.2
WRITER_TEMPERATURE = 0.5
LEAD_MAX_TOKENS = 8000
#: Three of the first sixteen bench calls died on a dropped connection, so
#: each call is made up to three times.
LEAD_TIMEOUT_S = 90.0
LEAD_ATTEMPTS = 3
#: Seconds both calls, their attempts and their rate-limit waits may take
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
MAX_SENTENCES = 12
#: The item's length at most; the least specific sentences go first.
MAX_WORDS = 230
#: URLs on the item's Source line.
MAX_SOURCE_URLS = 5

KINDS = ("event", "detail", "cause", "effect", "background", "reaction", "unknown", "next")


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


def find_lead_item(digest: str) -> Optional[LeadItem]:
    """Item 1 of the first numbered list under a section header."""
    lines = (digest or "").split("\n")
    in_section = False
    for i, line in enumerate(lines):
        if _SECTION_RE.match(line):
            in_section = True
            continue
        m = _ITEM_HEAD_RE.match(line)
        if not (in_section and m):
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
        return LeadItem(start=i, end=end, head=head, headline=m.group(2).strip(),
                        body=prose, urls=urls_in("\n".join(lines[i:end])))
    return None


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


#: Where one sentence ends and the next begins; "Dr. Ruiz", "U.S. Space Force"
#: and "a.m. on Friday" are inside one.
_END_RE = re.compile(
    "".join(rf"(?<!\b{a}\.)" for a in (
        "Dr", "Mr", "Ms", "Mrs", "Sen", "Sens", "Rep", "Reps", "Gov", "Gen", "Lt", "Col", "Capt",
        "Sgt", "Maj", "Adm", "Prof", "St", "Jr", "Sr", "No", "vs", "Inc", "Corp", "Co", "Ltd",
        "[A-Z]", "[ap]\\.m"))
    + r"(?:(?<=[.!?])|(?<=[.!?][”\"]))\s+|\n+")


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
    """The listed articles that tell item 1's story, best first.

    The day's most-carried story brings its members. On a day without one, an
    article belongs when the item cites it, or when its headline shares three
    story tokens with the item's (two, when it also shares two with an article
    the item cites)."""
    cited_urls = {_norm_url(u) for u in item.urls} - {""}
    cited = [a for a in articles if _norm_url(str(a.get("url") or "")) in cited_urls]
    if story is not None:
        ranked = list(story.member_articles)
    elif tokens is not None:
        head = tokens.tokens(item.headline)
        cited_tokens = [tokens.tokens(str(a.get("title") or "")) for a in cited]
        scored = []
        for i, art in enumerate(articles):
            toks = tokens.tokens(str(art.get("title") or ""))
            shared = len(toks & head)
            beside = any(len(toks & c) >= MIN_SHARED for c in cited_tokens)
            if shared >= STRONG_SHARED or (shared >= MIN_SHARED and beside):
                scored.append((-shared, i, art))
        ranked = [art for _s, _i, art in sorted(scored, key=lambda s: s[:2])]
    else:
        ranked = []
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


def lead_sources(candidates: Sequence[dict]) -> List[LeadSource]:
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
            if any(art is p for p in picked) or len(picked) >= MAX_SOURCES:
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
    """What the rest of the digest tells: each other item's headline and the
    opening of each prose section. An item that cites one of the lead's own
    sources and names the same story is left out, so the lead tells its facts
    (the overlap pass then removes the second telling)."""
    lead_urls = {_norm_url(u) for u in list(source_urls) + list(item.urls)} - {""}
    head = tokens.tokens(item.headline) if tokens is not None else frozenset()
    lines = (digest or "").split("\n")
    out: List[str] = []
    section, prose = "", []

    def _flush() -> None:
        text = " ".join(_prose("\n".join(prose)).replace("*", " ").split())
        if section and len(text.split()) >= 40:
            out.append(f"{section}: {text[:700]}")

    i = item.end
    while i < len(lines):
        line = lines[i]
        sec = _SECTION_RE.match(line)
        m = _ITEM_HEAD_RE.match(line)
        if sec:
            _flush()
            section, prose = sec.group(1).strip("* "), []
        elif m:
            j = i + 1
            while j < len(lines) and lines[j].strip() and not (
                    _ITEM_HEAD_RE.match(lines[j]) or _SECTION_RE.match(lines[j])):
                j += 1
            same = (any(_norm_url(u) in lead_urls for u in urls_in("\n".join(lines[i:j])))
                    and tokens is not None
                    and len(tokens.tokens(m.group(2)) & head) >= MIN_SHARED)
            if not same:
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


def research_prompt(*, show_name: str, episode_date: _dt.date, headline: str,
                    sources: Sequence[LeadSource]) -> str:
    blocks = []
    for s in sources:
        kind = "post on X by" if s.post else "published by"
        blocks.append(f"[{s.number}] {s.title}\n({kind} {s.outlet}, "
                      f"{_date_label(s.published)})\n{s.text}")
    return RESEARCH_PROMPT_PATH.read_text(encoding="utf-8").format_map({
        "show_name": show_name,
        "episode_date": _date_label(episode_date),
        "headline": headline,
        "sources": "\n\n".join(blocks),
        "max_facts": MAX_FACTS,
    })


def writer_prompt(*, show_name: str, episode_date: _dt.date, headline: str, hook: str,
                  facts: Sequence["LeadFact"], before: Sequence[str] = (),
                  elsewhere: Sequence[str] = ()) -> str:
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
        "hook": hook or "(none)",
        "notes": "\n".join(f"[{f.n}] {f.kind}; {f.weight}; {f.source.outlet}: {f.note}"
                           for f in facts),
        "told_before": before_block,
        "told_elsewhere": elsewhere_block,
        "min_sentences": MIN_SENTENCES,
        "max_sentences": MAX_SENTENCES,
        "max_words": MAX_WORDS,
    })


def _ask(prompt: str, *, model: str, temperature: float,
         effort: Optional[str] = None) -> Tuple[str, dict]:
    """``(answer, meta)`` from the model. The run and the bench both ask here."""
    from openai import APIConnectionError, InternalServerError
    from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_fixed

    from engine.generator import _call_grok
    for attempt in Retrying(
            stop=stop_after_attempt(LEAD_ATTEMPTS), wait=wait_fixed(5), reraise=True,
            retry=retry_if_exception_type((APIConnectionError, InternalServerError))):
        with attempt:
            return _call_grok(
                prompt, model=model, temperature=temperature, max_tokens=LEAD_MAX_TOKENS,
                timeout=LEAD_TIMEOUT_S, reasoning_effort=effort, stream=True)
    raise RuntimeError("unreachable")  # pragma: no cover - Retrying re-raises


def ask_researcher(prompt: str, *, model: str = RESEARCH_MODEL,
                   effort: Optional[str] = None) -> Tuple[str, dict]:
    return _ask(prompt, model=model, temperature=RESEARCH_TEMPERATURE, effort=effort)


def ask_writer(prompt: str, *, model: str = WRITER_MODEL,
               effort: Optional[str] = WRITER_EFFORT) -> Tuple[str, dict]:
    return _ask(prompt, model=model, temperature=WRITER_TEMPERATURE, effort=effort)


# ---------------------------------------------------------------------------
# The answers
# ---------------------------------------------------------------------------

def parse_answer(text: str, key: str) -> List[dict]:
    """The entries under *key* in the model's JSON; ``[]`` when unreadable."""
    raw = (text or "").strip()
    start, stop = raw.find("{"), raw.rfind("}")
    if start < 0 or stop <= start:
        return []
    raw = raw[start:stop + 1]
    for candidate in (raw, re.sub(r",(\s*[}\]])", r"\1", raw)):
        try:
            data = json.loads(candidate, strict=False)
        except ValueError:
            continue
        entries = data.get(key) if isinstance(data, dict) else None
        return [e for e in entries or [] if isinstance(e, dict)]
    return []


# --- figures ----------------------------------------------------------------

_SCALES = {"hundred": 1e2, "thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6, "mn": 1e6,
           "billion": 1e9, "bn": 1e9, "b": 1e9, "trillion": 1e12, "tn": 1e12, "t": 1e12}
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
    r"(?:(?:\s|-)?(hundred|thousand|million|billion|trillion|bn|mn|tn|[kmbt](?![a-z]))\b)?",
    re.IGNORECASE)
_WORD_FIGURE_RE = re.compile(
    r"\b(?:(?:" + "|".join([*_UNITS, *_TENS, *_ORDINALS, "hundred", "thousand", "million",
                            "billion", "trillion", "dozen", "dozens", "half", "quarter"])
    + r")(?:[\s-]+(?:and\s+(?:a\s+)?|a\s+)?|\b))+", re.IGNORECASE)
_CLOCK_RE = re.compile(r"\b(\d{1,2})(?::(\d{2})(?!\d)|\.(\d{2})(?=\s*[ap]\.?m\b))", re.IGNORECASE)


def _word_value(phrase: str) -> Optional[float]:
    """The value of a spelled-out number ("two dozen" 24, "eight and a half"
    8.5, "one hundred twenty" 120), or None."""
    total, current, seen = 0.0, 0.0, False
    toks = [t for t in re.split(r"[\s-]+", phrase.lower()) if t and t not in ("and", "a")]
    for t in toks:
        if t in _UNITS or t in _TENS or t in _ORDINALS:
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
            current, seen = 0.0, True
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


def _missing_figures(sentence: str, known: Sequence[Figure],
                     years: Iterable[int] = ()) -> List[Figure]:
    """The numbers in *sentence* that *known* does not hold. A number equals
    a source's at the precision it is written with; after "about" or "nearly"
    two percent is close enough."""
    fine_years = {float(y) for y in years}
    bad: List[Figure] = []
    # A date is read as a day (``bad_day``), not as a number.
    for pattern in (_DATE_RE, _DATE_DM_RE):
        sentence = pattern.sub(lambda m: "#" * len(m.group(0)), sentence or "")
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
    "last next inside outside across within without between against according".split())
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
                    any(_same_stem(key, w) for w in by_four.get(key[:4], ()))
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
    re.compile(r"\b(?:" + _SAYS + r"|according to)\s+(" + _NAME + r")"),
)
#: The attribution that follows a closing quotation mark.
_TRAILING_RE = re.compile(
    r"^(?:" + _SAYS + r"|" + _NAME + r"(?:,[^.!?]{1,140}?,)?\s+" + _SAYS + r")\b")
#: How far above a quotation its speaker may be named ("he said").
SPEAKER_WINDOW = 700
#: A quotation this long has a named speaker, and a run of a speaker's words
#: this long stands between marks.
MIN_SPOKEN_WORDS = 4
MIN_UNMARKED_WORDS = 6


def _flat(text: str) -> str:
    text = (text or "").replace("’", "'").replace("‘", "'")
    text = re.sub(r"[“”\"*_`]", "", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def quotations(text: str) -> List[str]:
    return [q.strip() for q in _QUOTE_RE.findall(text or "") if q.strip()]


def _speakers(text: str) -> Set[str]:
    """The surnames (or single names) an attribution in *text* names."""
    out: Set[str] = set()
    for pattern in _SPEAKER_RES:
        for name in pattern.findall(text or ""):
            words = [w for w in _name_words(name) if w.lower() not in _CALENDAR]
            if words:
                out.add(words[-1].lower())
    return out


def mark_quotations(text: str, sources: Sequence[LeadSource]) -> str:
    """The marks put back around a speaker's words that lost them: a run of
    six words or more that a source prints as speech."""
    if quotations(text):
        return text
    tokens = list(_WORD_RE.finditer(text or ""))
    mine = [t.group(0).lower().replace("’", "'") for t in tokens]
    best = (0, 0)
    for s in sources:
        for said in _QUOTE_RE.findall(f"{s.title}. {s.text}"):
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


def bad_quotation(sentence: str, sources: Sequence[LeadSource], before: str = "") -> str:
    """"" when every quotation is in a source and the sentence gives it to the
    speaker the source names; otherwise ``"misquoted"``, ``"speaker"`` (someone
    else said it) or ``"no speaker"``. *before* is the sentence above, where a
    "she said" may find its name."""
    own = _QUOTE_RE.sub(" ", sentence or "")
    claimed = _speakers(own)
    for quote in quotations(sentence):
        parts = [_flat(p).strip(" ,.;:!?") for p in re.split(r"\.\.\.|…|\[[^\]]*\]", quote)]
        parts = [p for p in parts if p]
        if not parts:
            continue
        found = False
        for s in sources:
            host = " ".join(f"{s.title}. {s.text}".split())
            low = _flat(host)
            if not all(p in low for p in parts):
                continue
            found = True
            if len(quote.split()) < MIN_SPOKEN_WORDS:
                break
            around, above = _attribution(host, " ".join(parts[0].split()[:6]))
            named = _speakers(around)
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
            if not named and any(c in above.lower() for c in claimed):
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
    """The days the sources place their events on, their own publication
    dates among them."""
    days: Set[Tuple[int, int]] = set()
    names: Set[str] = set()
    for s in sources:
        d, n = _days_in(f"{s.title} {s.text}", s.published, episode_date)
        days, names = days | d, names | n
        if s.published is not None:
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

    out, at = [], 0
    for q in _QUOTE_RE.finditer(sentence):
        out += [_RELATIVE_RE.sub(_sub, sentence[at:q.start()]), q.group(0)]
        at = q.end()
    text = "".join(out + [_RELATIVE_RE.sub(_sub, sentence[at:])])
    if gone in text:
        text = re.sub(r"^\s*" + gone + r",?\s*|,?\s*" + gone + r"(?=\s*[.,;:!?])", "", text)
        text = " ".join(text.replace(gone, " ").split())
        text = text[:1].upper() + text[1:]
    return text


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


def out_of_place(text: str, support: List["LeadFact"], sources: Sequence[LeadSource], *,
                 given: str, episode_date: _dt.date, years: Iterable[int] = ()) -> str:
    """The figure or date in *text* that its sources give for something else,
    or "".

    A number that is somewhere in an article can still be the wrong number
    for this sentence (the month one thing began, printed on another). Each
    figure and date must stand in or beside the words the sentence rests on;
    failing that, in a source sentence about the same thing, which then joins
    *support*."""
    near = [(_around(f.quote, f.source), f.source) for f in support]
    known = figures(" ".join([given] + [t for t, _s in near]))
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
        slack = max(f.slack, 0.02 * f.value if _APPROX_RE.search(text[:f.start]) else 0.0)
        if not _joins(lambda line, _s: _gives(figures(line), f.value, slack)):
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


_UNIT_RE = re.compile(
    r"[\s-]+(second|minute|hour|day|week|month|year)s?\s+(after|before|into)\s+"
    r"((?:the |its |their |that |this |a |an )?[\w'’-]+(?:[\s-](?!on\b|in\b|at\b|and\b|as\b|with\b|"
    r"from\b|to\b|for\b|while\b|when\b)[\w'’-]+){0,3})", re.IGNORECASE)
_UNIT_WORDS = r"(?:second|minute|hour|day|week|month|year)s?"
_APPROX_WORDS = (r"(?:about|around|nearly|almost|roughly|approximately|some|over|under|more than|"
                 r"less than|at least|up to|close to|just|only)")
#: One moment under several names.
_SAME_MOMENT = ({"liftoff", "launch", "launching", "launched", "lifted", "lifting", "takeoff"},
                {"landing", "landed", "touchdown", "touched"},
                {"separation", "separated", "separating"})


def _moment(text: str) -> Set[str]:
    words = {re.sub(r"[-'’]", "", w) for w in _words(text)}
    words |= {w for w in _words(text.replace("-", " "))}
    for group in _SAME_MOMENT:
        if words & group:
            words |= group
    return {w for w in words if len(w) >= 4 and w not in _OPENERS}


def uncount(text: str, sources: Sequence[LeadSource]) -> Tuple[str, str]:
    """``(text, removed)``: a length of time counted from an event its source
    does not count it from goes ("six minutes after liftoff", where the source
    says six minutes after separation). The sentence that no longer stands
    without it comes back empty."""
    for f in figures(text):
        m = _UNIT_RE.match(text, f.start + len(f.raw))
        if not m:
            continue
        unit, mine = m.group(1).lower(), _moment(m.group(3))
        known = False
        for s in sources:
            lines = _lines(s.text)
            for i, line in enumerate(lines):
                for g in figures(line):
                    u = re.match(r"[\s-]+" + unit + r"s?\b(\s+(?:after|before|into)\s+)?", line[g.start + len(g.raw):],
                                 re.IGNORECASE)
                    if not u or not _gives([g], f.value, f.slack):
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
        start = f.start
        lead = re.search(r"\b" + _APPROX_WORDS + r"\s+$", text[:start], re.IGNORECASE)
        start = lead.start() if lead else start
        removed, head, tail = text[start:m.end()], text[:start], text[m.end():]
        if tail.lstrip()[:1] not in (".", ",", ";", ""):
            return "", removed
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
    r"\b(?:sources?|articles?|outlets?) (?:differ|disagree|vary)\b", re.IGNORECASE)

#: "This complicated the talks": what This stands for was a sentence of the
#: source, not one of ours.
_POINTS_BACK_RE = re.compile(
    r"^(?:This|That|These|Those)\s+(?:also\s+|then\s+|now\s+)?(?:complicated|means|meant|leads?|led|follows|"
    r"followed|comes?|came|makes?|made|gives?|gave|allows|allowed|puts?|leaves?|left|raises|raised|"
    r"shows|showed|adds|added|brings|brought|reflects|reflected|requires|required|happened|prompted|"
    r"caused|includes|included|would|could|will|has|had)\b")

#: Share of a sentence's content words an earlier sentence, or all of them
#: together, already said when it brings no new figure, name or quotation.
RESTATED_BY_ONE = 0.65
RESTATED_BY_ALL = 0.75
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


def restates(sentence: str, kept: Sequence[str]) -> bool:
    """True when the sentences before it already said this: it brings no new
    figure, name or quotation, and either their words or one of their amounts
    (the same 50,000 miles, told a second way)."""
    words = _content(sentence)
    if not kept or not words or _new_facts(sentence, " ".join(kept)):
        return False
    earlier = [_content(k) for k in kept]
    if max(len(words & e) for e in earlier) >= RESTATED_BY_ONE * len(words) \
            or len(words & set().union(*earlier)) >= RESTATED_BY_ALL * len(words):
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

    @property
    def untold(self) -> List[LeadFact]:
        told = {f.n for s in self.sentences for f in s.facts}
        return [f for f in self.facts if f.n not in told]


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _note_of(raw: str, quote: str, source: LeadSource, sources: Sequence[LeadSource],
             known: str, known_figures: Sequence[Figure], episode_date: _dt.date) -> str:
    """The researcher's note when every figure, name, day and quotation in it
    is in the sources; otherwise the quoted words, their day words pinned."""
    note = " ".join((raw or "").split())
    years = range(episode_date.year - 1, episode_date.year + 2)
    if (len(note.split()) >= 3
            and not unsupported_figures(note, known_figures, years)
            and not unsupported_names(note, known)
            and bad_quotation(note, sources) != "misquoted"
            and not bad_day(note, sources, episode_date)):
        return note
    return pin_day_words(quote, source.published, episode_date)


def check_facts(raw: Sequence[dict], sources: Sequence[LeadSource], *, headline: str = "",
                episode_date: _dt.date) -> Tuple[List[LeadFact], List[str]]:
    """``(facts, unfounded)``: the facts whose quoted words are in a source,
    and the quoted words that are in none."""
    from engine.claims import fuzzy_contains
    known = " ".join([f"{s.outlet} {s.title} {s.text}" for s in sources] + [headline])
    known_figures = figures(known)
    facts: List[LeadFact] = []
    unfounded: List[str] = []
    taken: Set[int] = set()
    for i, f in enumerate(raw, 1):
        quote = " ".join(str(f.get("quote") or "").split()).strip("“”\"")
        n = _int(f.get("n")) or i
        if len(quote.split()) < 3 or n in taken:
            continue
        named = _int(f.get("source"))
        order = sorted(sources, key=lambda s: s.number != named)
        host = next((s for s in order if fuzzy_contains(quote, f"{s.title}. {s.text}")), None)
        if host is None:
            unfounded.append(quote)
            continue
        kind = str(f.get("kind") or "").strip().lower()
        taken.add(n)
        facts.append(LeadFact(
            n=n, kind=kind if kind in KINDS else "detail", source=host, quote=quote,
            note=_note_of(str(f.get("note") or ""), quote, host, sources, known, known_figures,
                          episode_date),
            weight=min(3, max(1, _int(f.get("weight")) or 2))))
    return facts, unfounded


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


def check_story(raw: Sequence[dict], facts: Sequence[LeadFact], sources: Sequence[LeadSource],
                *, headline: str, hook: str, episode_date: _dt.date,
                before: Sequence[str] = ()) -> LeadDraft:
    """Every sentence of the story held against the facts and the sources."""
    draft = LeadDraft(facts=list(facts))
    by_n = {f.n: f for f in facts}
    known = " ".join([f"{s.outlet} {s.title} {s.text}" for s in sources]
                     + [headline, hook, *before])
    known_words = _content(known) | _content(" ".join(f.note for f in facts))
    known_figures = figures(known)
    years = range(episode_date.year - 1, episode_date.year + 2)
    kept: List[str] = []
    for entry in raw:
        text = " ".join(str(entry.get("text") or "").replace("**", "").split())
        if len(text.split()) < 3:
            continue
        numbers = entry.get("facts")
        numbers = numbers if isinstance(numbers, list) else [numbers]
        support = [by_n[k] for k in dict.fromkeys(_int(x) for x in numbers) if k in by_n]
        if not support:
            found = _found_support(text, sources)
            support = [found] if found else []
        if support:
            text = pin_day_words(text, support[0].source.published, episode_date)
        text = mark_quotations(text, sources)
        counted, removed = uncount(text, sources)
        if removed:
            draft.dropped.append((removed, "counted from something else"))
            if not counted:
                draft.dropped.append((text, "counted from something else"))
                continue
            text = counted
        words = _content(text)
        reason = ""
        if not support:
            reason = "no source"
        elif _META_RE.search(text):
            reason = "about the coverage"
        elif unsupported_figures(text, known_figures, years):
            reason = "figure: " + ", ".join(unsupported_figures(text, known_figures, years))
        elif unsupported_names(text, known):
            reason = "name: " + ", ".join(unsupported_names(text, known))
        elif bad_quotation(text, sources, kept[-1] if kept else ""):
            reason = "quotation: " + bad_quotation(text, sources, kept[-1] if kept else "")
        elif bad_day(text, sources, episode_date):
            reason = "day"
        elif words and len(words & known_words) < MIN_VOCABULARY * len(words):
            reason = "wording no source uses"
        elif _POINTS_BACK_RE.match(text):
            reason = "points back"
        elif restates(text, kept):
            reason = "said already"
        elif copied_run(text, sources) > MAX_COPIED_WORDS:
            reason = f"copied: {copied_run(text, sources)} words"
        else:
            stray = out_of_place(text, support, sources, episode_date=episode_date, years=years,
                                 given=" ".join([headline, hook, *before]))
            reason = f"out of place: {stray}" if stray else ""
        if reason:
            draft.dropped.append((text, reason))
            continue
        if text[-1] not in ".!?”\"":
            text += "."
        kept.append(text)
        draft.sentences.append(LeadSentence(text=text, facts=support))
    trim(draft)
    return draft


def _weight(sentence: LeadSentence) -> Tuple[int, int, float]:
    """What a listener loses with it: the weight the researcher gave its
    facts, then whether it only fills in (detail and background), then how
    much of it is figures and names."""
    fills_in = {f.kind for f in sentence.facts} <= {"detail", "background"}
    words = sentence.text.split()
    names = [w for w in words[1:] if w[:1].isupper()]
    return (max(f.weight for f in sentence.facts), 0 if fills_in else 1,
            (len(figures(sentence.text)) + len(names)) / len(words))


def trim(draft: LeadDraft) -> None:
    """Hold the story to its ceiling. The end of a story is what comes next,
    so what weighs least goes, wherever it stands, never simply the tail."""
    while len(draft.sentences) > MIN_SENTENCES and (
            len(draft.sentences) > MAX_SENTENCES
            or sum(len(s.text.split()) for s in draft.sentences) > MAX_WORDS):
        least = min(draft.sentences[1:], key=_weight)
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
    metrics: Dict[str, Any] = field(default_factory=dict)


def _facts_in(text: str) -> int:
    from engine.script_audit import fact_sentences, fact_states
    return sum(1 for s in fact_states(fact_sentences(text)) if s)


def _hook_losses(hook: str, old: str, new: str) -> List[str]:
    """What the hook promises, the old item told and the new one does not."""
    from engine.digest_lint import figure_matches, figures_in, hook_figures, hook_names
    lost: List[str] = []
    for fig in hook_figures(hook):
        if figure_matches(fig, figures_in(old)) and not figure_matches(fig, figures_in(new)):
            lost.append(fig)
    for name in hook_names(hook):
        key = name.lower().rstrip("s")
        if key in old.lower() and key not in new.lower():
            lost.append(name)
    return lost


#: Share of the headline's content words the new text must tell.
MIN_HEADLINE_TOLD = 0.5


def headline_told(headline: str, text: str) -> float:
    words = _content(headline)
    return len(words & _content(text)) / len(words) if words else 1.0


def _source_urls(item: LeadItem, sentences: Sequence[LeadSentence]) -> List[str]:
    urls: List[str] = []
    for url in [f.source.url for s in sentences for f in s.facts] + list(item.urls):
        if url and _norm_url(url) not in {_norm_url(u) for u in urls}:
            urls.append(url)
    return urls[:MAX_SOURCE_URLS]


def ledger_entries(sentences: Sequence[LeadSentence]) -> List[dict]:
    """One claims-ledger entry per sentence and source it stands on."""
    out: List[dict] = []
    for i, s in enumerate(sentences, 1):
        seen: Set[str] = set()
        for f in s.facts:
            if not f.source.url or f.source.url in seen:
                continue
            seen.add(f.source.url)
            out.append({
                "id": f"lead{i}" + ("" if len(seen) == 1 else f"-{len(seen)}"),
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
    show_name: str,
    episode_date: _dt.date,
    articles: Sequence[dict],
    story: Optional[LeadStory] = None,
    tokens: Optional[StoryTokens] = None,
    notes: Optional[Dict[int, str]] = None,
    research: Callable[[str], str],
    write: Callable[[str], str],
    fetch_more: Optional[Callable[[List[dict]], None]] = None,
) -> LeadRewrite:
    """Item 1 of *digest* written from every listed article on its story.

    *story* is the day's most-carried story when item 1 tells it, else None.
    *notes* maps an article's ``id()`` to its running-story note. *research*
    and *write* take a prompt and return the answer's text. *fetch_more* may
    read the pages of candidates that carry no full text yet, in place.
    """
    from engine.digest_lint import hook_line

    out = LeadRewrite(digest=digest)
    item = find_lead_item(digest)
    if item is None or not item.body:
        out.reason = "no numbered lead item"
        return out
    out.old_text, out.headline = item.body, item.headline
    candidates = lead_candidates(item, articles, story, tokens)
    if fetch_more is not None and candidates:
        fetch_more(candidates)
    sources = lead_sources(candidates)
    out.sources = sources
    total = sum(len(s.text) for s in sources)
    out.metrics = {"lead_writer_sources": len(sources), "lead_writer_source_chars": total}
    if total < MIN_TOTAL_CHARS:
        out.reason = f"only {total} characters of reporting on the lead"
        return out
    hook = hook_line(digest)
    before = told_before([(notes or {}).get(id(a), "") for a in candidates])
    facts, unfounded = check_facts(
        parse_answer(research(research_prompt(
            show_name=show_name, episode_date=episode_date, headline=item.headline,
            sources=sources)), "facts"),
        sources, headline=item.headline, episode_date=episode_date)
    out.metrics["lead_writer_facts_found"] = len(facts)
    if len(facts) < MIN_SENTENCES:
        out.reason = f"only {len(facts)} facts found"
        return out
    raw_story = parse_answer(write(writer_prompt(
        show_name=show_name, episode_date=episode_date, headline=item.headline, hook=hook,
        facts=facts, before=before,
        elsewhere=told_elsewhere(digest, item, tokens, [s.url for s in sources]))), "story")
    if not raw_story:
        out.reason = "the answer could not be read"
        return out
    draft = check_story(raw_story, facts, sources, headline=item.headline, hook=hook,
                        episode_date=episode_date, before=before)
    draft.unfounded = unfounded
    out.draft = draft
    new_text = " ".join(s.text for s in draft.sentences)
    out.new_text = new_text
    old_facts, new_facts = _facts_in(item.body), _facts_in(new_text)
    outlets = {_domain(f.source.url) for s in draft.sentences for f in s.facts} - {""}
    out.metrics.update({
        "lead_writer_facts_told": len(draft.facts) - len(draft.untold),
        "lead_writer_sentences": len(draft.sentences),
        "lead_writer_dropped": len(draft.dropped),
        "lead_writer_outlets": len(outlets),
        "lead_writer_words_before": len(item.body.split()),
        "lead_writer_words_after": len(new_text.split()),
        "lead_writer_facts_before": old_facts,
        "lead_writer_facts_after": new_facts,
    })
    lost = _hook_losses(hook, item.body, new_text)
    if len(draft.sentences) < MIN_SENTENCES:
        out.reason = f"only {len(draft.sentences)} sentences held up"
    elif new_facts < old_facts:
        out.reason = f"{new_facts} facts against the item's {old_facts}"
    elif lost:
        out.reason = "the hook's " + ", ".join(lost) + " went missing"
    elif headline_told(item.headline, new_text) < MIN_HEADLINE_TOLD:
        out.reason = "it no longer tells its headline"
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
