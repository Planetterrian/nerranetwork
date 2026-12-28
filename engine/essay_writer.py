"""The closing analysis, written from pages that explain its subject (Dec 28 2026).

Both flagships end on an essay: SpaceX Daily's Engineering Deep Dive and Tesla
Shorts Time's First Principles. The digest call writes it together with the
day's stories, before anybody has opened a page on its subject. Of the sixty
essays to Dec 27 one was built on an article the run had read, six name a
source, and fifteen of the month's thirty-seven "Repetitive" findings quote one
(``docs/reviews/flagship_depth_review_2026_12_28.md``). Now that the stories are
written from their own pages, an essay on one of them tells less than the story
did, and tells it from memory.

This step runs last, after the lead's (``engine/lead_writer.py``) and the short
items' (``engine/item_writer.py``), when it is known what the episode tells. One
call finds three questions a listener is left with. For the first of them a web
search finds the pages that explain it, at any date, and the listed articles
nearest to it join them; a researcher reads them and says whether they answer
it. When they do not, the next question is looked up. Then the lead's writer
and checker with a prompt of their own, and the lead's code checks on every
sentence. The old essay stays whenever that does not work out.

Opt-in per show (``essay_writer: true``); off is byte-identical. Like the two
steps before it, it needs a script that is written after the digest. ⚠️ AUDIO:
the script tells the essay whole.
"""
from __future__ import annotations

import datetime as _dt
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import partial
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from engine import lead_writer as lw
from engine.article_text import clip_text, enrich_lead_story
from engine.digest_lint import DEEP_DIVE_DISTINCT_SECTIONS, sections, urls_in
from engine.lead_story import STRONG_SHARED, StoryTokens

logger = logging.getLogger(__name__)

QUESTION_PROMPT_PATH = lw._PROMPTS / "essay_question.txt"
SEARCH_PROMPT_PATH = lw._PROMPTS / "essay_search.txt"
RESEARCH_PROMPT_PATH = lw._PROMPTS / "essay_research.txt"
PROMPT_PATH = lw._PROMPTS / "essay_writer.txt"

#: About a minute and a half of the episode.
ESSAY = lw.Depth(role="the closing analysis", pages=6, sources=6, min_chars=2000, max_facts=20,
                 min_sentences=6, max_sentences=14, max_words=240, parts="three or four",
                 quotes="At most one direct quote, when it explains better than you can")
#: The writer's model and effort. An explanation takes more thought than a news
#: item: at the lead writer's effort one essay in three said a thing twice.
WRITER: lw.Who = ("grok-4.6", "medium")
#: Characters read of one page. A page that explains things holds its answer
#: far below what a news article holds; the researcher gets the part of it that
#: is about the question (``lead_writer.SOURCE_CHARS``), after its first lines.
PAGE_CHARS = 60_000
PAGE_BEGINS = 800
#: Facts that help to answer the question; with fewer there is no explanation.
MIN_FACTS = 6
#: Questions looked up until one is answered.
MAX_QUESTIONS = 3
#: Pages asked of one search, and listed articles that may join them.
SEARCH_RESULTS = 8
MOST_LISTED = 3
#: Seconds one search may take, and all calls together.
SEARCH_DEADLINE_S = 75.0
ESSAY_DEADLINE_S = 300.0
#: Sentences a paragraph has at least.
MIN_PARAGRAPH = 3
#: A section without numbered items counts as told from this many words on.
MIN_TOLD_WORDS = 25
#: The latest essays of the show, handed over so that the subject changes.
RECENT = 30

_SIGN_OFF_RE = re.compile(r"^\W*sign[- ]?off\b", re.IGNORECASE)


@dataclass
class EssayRewrite(lw.LeadRewrite):
    question: str = ""
    answer: str = ""
    #: The questions the pages did not answer, each with why.
    tried: List[Tuple[str, str]] = field(default_factory=list)
    #: The pages the run read: the claims gate's copies.
    pages: List[dict] = field(default_factory=list)


def find_essay(digest: str) -> Optional[lw.LeadItem]:
    """The show's closing analysis: the first section that bears one of the
    deep-dive names, from the line after its heading to the next heading, rule
    or sign-off. Its ``headline`` is the section's name."""
    names = {n.lower(): n for n in DEEP_DIVE_DISTINCT_SECTIONS}
    lines = (digest or "").split("\n")
    for i, line in enumerate(lines):
        header = lw._SECTION_RE.match(line)
        name = names.get(header.group(1).split(":")[0].strip("* ").lower()) if header else None
        if not name:
            continue
        start = end = i + 1
        while end < len(lines) and not (lw._SECTION_RE.match(lines[end]) or lw._RULE_RE.match(lines[end])
                                        or _SIGN_OFF_RE.match(lines[end])):
            end += 1
        while start < end and not lines[start].strip():
            start += 1
        while end > start and not lines[end - 1].strip():
            end -= 1
        block = "\n".join(lines[start:end])
        prose = " ".join(lw._prose(block).replace("**", " ").split())
        if prose:
            return lw.LeadItem(start=start, end=end, head=line, headline=name, body=prose,
                               urls=urls_in(block), section=name)
    return None


def told_stories(digest: str, essay: lw.LeadItem) -> List[str]:
    """What the listener has heard when the essay begins: every numbered item,
    and every other section that says something, one line each."""
    numbered = lw.numbered_items(digest)
    out = [f"{item.headline}: {item.body}" for item in numbered]
    listed = {item.section.lower() for item in numbered}
    for name, body in sections(digest):
        prose = " ".join(lw._prose(body).replace("*", " ").split())
        if (name and name != essay.section and not any(s.startswith(name.lower()) for s in listed)
                and len(prose.split()) >= MIN_TOLD_WORDS):
            out.append(f"{name}: {prose}")
    return out


def _bullets(lines: Sequence[str]) -> str:
    return "\n".join(f"- {line}" for line in lines) or "- none"


def question_prompt(*, show_name: str, episode_date: _dt.date, stories: Sequence[str], draft: str,
                    recent: Sequence[str] = ()) -> str:
    return QUESTION_PROMPT_PATH.read_text(encoding="utf-8").format_map({
        "show_name": show_name, "episode_date": lw._date_label(episode_date),
        "stories": _bullets(stories), "draft": draft,
        "recent": _bullets([" ".join(r.split())[:200] for r in recent][:RECENT])})


def research_prompt(*, show_name: str, episode_date: _dt.date, question: str,
                    told: Sequence[str], sources: Sequence[lw.LeadSource]) -> str:
    return RESEARCH_PROMPT_PATH.read_text(encoding="utf-8").format_map({
        "show_name": show_name, "episode_date": lw._date_label(episode_date),
        "question": question, "told": _bullets(told), "sources": lw._source_blocks(sources),
        "max_facts": ESSAY.max_facts})


def writer_prompt(*, show_name: str, episode_date: _dt.date, question: str, answer: str,
                  told: Sequence[str], facts: Sequence[lw.LeadFact], sources: Sequence[lw.LeadSource],
                  returned: str = "") -> str:
    return PROMPT_PATH.read_text(encoding="utf-8").format_map({
        "show_name": show_name, "episode_date": lw._date_label(episode_date),
        "question": question, "answer": answer, "told": _bullets(told),
        "notes": "\n".join(f"[{f.n}] {f.kind}; {f.weight}; {f.source.outlet}: {f.note}" for f in facts),
        "articles": lw._source_blocks(sources),
        "returned": f"\n{returned}\n" if returned else "",
        "held": "in the notes or on the pages",
        "role": ESSAY.role, "parts": ESSAY.parts, "quotes": ESSAY.quotes,
        "min_sentences": ESSAY.min_sentences, "max_sentences": ESSAY.max_sentences,
        "max_words": ESSAY.max_words})


def questions(answer: str) -> List[Tuple[str, str]]:
    """``(question, words to look up)`` of the first call, best first."""
    out: List[Tuple[str, str]] = []
    for entry in lw.parse_answer(answer, "questions"):
        question, words = (" ".join(str(entry.get(k) or "").split()) for k in ("question", "search"))
        if len(question.split()) >= 4:
            out.append((question, words or question))
    return out[:MAX_QUESTIONS]


def search_pages(question: str, words: str) -> List[dict]:
    """The pages one web search finds to explain *question*, at any date. The
    date of a page is the one it carries itself, never the search model's."""
    from digests.xai_grok import grok_generate_text

    text, _meta = grok_generate_text(
        prompt=SEARCH_PROMPT_PATH.read_text(encoding="utf-8").format_map(
            {"question": question, "search": words, "most": SEARCH_RESULTS}),
        enable_web_search=True, cache_key="nerra-essay-search")
    out: List[dict] = []
    for page in lw.parse_answer(text, "pages"):
        url = str(page.get("url") or "").strip()
        if re.match(r"https?://[^\s/]+\.[^\s/]+", url) and not url.lower().endswith(".pdf"):
            out.append({"title": " ".join(str(page.get("title") or "").split()), "url": url,
                        "source_name": " ".join(str(page.get("publisher") or "").split())})
    if not out:
        logger.warning("Essay writer: the search for %r found no page: %s", words, (text or "")[:300])
    return out[:SEARCH_RESULTS]


def ask_writer(prompt: str, who: Optional[lw.Who] = None) -> Tuple[str, dict]:
    return lw._ask(prompt, WRITER, who, lw.WRITER_TEMPERATURE)


def passage(text: str, about: str, limit: int = lw.SOURCE_CHARS) -> str:
    """The part of a long page that is about *about*: its first lines, and the
    paragraphs in a row that hold most of the question's words, a word the more
    the rarer it is on the page."""
    if len(text) <= limit:
        return text
    limit -= len(" […]")
    begins = clip_text(text, PAGE_BEGINS)
    room = limit - len(begins) - 2
    wanted = lw._content(about)
    parts = [p for p in text.split("\n") if p.strip()]
    held = [lw._content(p) & wanted for p in parts]
    on = Counter(word for words in held for word in words)
    worth = [sum(math.log((len(parts) + 1) / on[word]) for word in words) for words in held]
    spans: List[Tuple[float, int, int]] = []
    end = size = 0
    for start, part in enumerate(parts):
        while end < len(parts) and (end == start or size + len(parts[end]) < room):
            size += len(parts[end]) + 1
            end += 1
        spans.append((round(sum(worth[start:end]), 6), start, end))
        size -= len(part) + 1
    best = max(total for total, _s, _e in spans)
    if not best:
        return clip_text(text, limit)
    nearest = [(start, end) for total, start, end in spans if total == best]
    start, end = nearest[len(nearest) // 2]
    if not start:
        return clip_text(text, limit)
    return f"{begins}\n\n" + clip_text("\n".join(parts[start:end]), room)


def read_pages(pages: Sequence[dict], question: str, words: str, *,
               fetch: Optional[Callable[[str], Tuple[int, str]]] = None) -> None:
    """Open the pages in place, the first ``ESSAY.pages`` that open, and keep
    of each what is about the question."""
    enrich_lead_story([p for p in pages if not lw._read_whole(p)], outlets=ESSAY.pages,
                      max_chars=PAGE_CHARS, fetch=fetch)
    for page in pages:
        if page.get("lead_text"):
            page["lead_text"] = passage(page["lead_text"], f"{question} {words}")


def candidates(question: str, words: str, articles: Sequence[dict], found: Sequence[dict],
               tokens: StoryTokens) -> List[dict]:
    """The pages the search found, then the listed articles whose headline
    shares three story words with the question."""
    wanted = tokens.tokens(f"{question} {words}")
    near = sorted(((-len(tokens.tokens(str(a.get("title") or "")) & wanted), i)
                   for i, a in enumerate(articles) if not lw._is_post(a)))
    listed = [articles[i] for shared, i in near if -shared >= STRONG_SHARED][:MOST_LISTED]
    out = [a for a in found if not lw._is_post(a)]
    have = {lw._norm_url(str(a.get("url") or "")) for a in out}
    return out + [a for a in listed if lw._norm_url(str(a.get("url") or "")) not in have]


def paragraphs(draft: lw.LeadDraft, plan: Sequence[dict]) -> List[str]:
    """The essay's sentences, a new paragraph where the plan takes its next step."""
    step_of: Dict[int, int] = {}
    for step, part in enumerate(plan):
        for n in part.get("notes") or []:
            step_of.setdefault(lw._int(n), step)
    out: List[List[str]] = [[]]
    at: Optional[int] = None
    for i, s in enumerate(draft.sentences):
        step = next((step_of[f.n] for f in s.facts if f.n in step_of), at)
        if (at is not None and step != at and len(out[-1]) >= MIN_PARAGRAPH
                and len(draft.sentences) - i >= MIN_PARAGRAPH):
            out.append([])
        at = step
        out[-1].append(s.text)
    return [" ".join(p) for p in out if p]


def _why_not(draft: lw.LeadDraft, question: str) -> str:
    """Why the old essay is the better one, or ""."""
    if len(draft.sentences) < ESSAY.min_sentences:
        return f"only {len(draft.sentences)} sentences held up"
    refused = sum(bool(lw._why(why)) for s, why in draft.dropped if s in draft.written)
    if refused >= lw.MIN_REFUSED and refused >= lw.MAX_REFUSED * len(draft.written):
        return f"it came apart, {refused} of its {len(draft.written)} sentences were refused"
    if draft.opening_lost and lw.headline_told(question, draft.sentences[0].text) < lw.MIN_OPENING_TOLD:
        return "its opening did not hold up"
    return ""


def _answered(out: EssayRewrite, question: str, pages: List[dict], *, research: Callable[[str], str],
              told: Sequence[str], show_name: str, episode_date: _dt.date) -> Tuple[List[lw.LeadFact], List[str], str]:
    """``(facts, unfounded quotes, why not)``: what the *pages* say that
    answers *question*, or why they do not."""
    def _too_little() -> str:
        total = sum(len(s.text) for s in out.sources)
        return f"only {total} characters that explain it" if total < ESSAY.min_chars else ""

    out.question, out.answer, out.aside = question, "", []
    out.sources = lw.lead_sources(pages, most=ESSAY.sources)
    if _too_little():
        return [], [], _too_little()
    found = research(research_prompt(show_name=show_name, episode_date=episode_date,
                                     question=question, told=told, sources=out.sources))
    out.aside = lw.set_aside(found, out.sources)
    out.sources = [s for s in out.sources if s not in out.aside]
    if out.aside and _too_little():
        return [], [], _too_little()
    gone = {s.number for s in out.aside}
    listed, unfounded = lw.check_facts(
        [f for f in lw.parse_answer(found, "facts") if lw._int(f.get("source")) not in gone],
        out.sources, headline=question, episode_date=episode_date)
    facts: List[lw.LeadFact] = []
    for fact in listed:  # two pages explain one thing, and the writer tells both
        if not lw.restates(fact.note, [f.note for f in facts]):
            facts.append(fact)
    out.answer = " ".join(str(lw._read_object(found).get("answer") or "").split())
    if len(facts) < MIN_FACTS:
        return facts, unfounded, f"only {len(facts)} facts that explain it"
    return facts, unfounded, "" if out.answer else "the pages explain something near it"


def rewrite_essay(
    digest: str,
    *,
    show_name: str,
    episode_date: _dt.date,
    articles: Sequence[dict],
    tokens: StoryTokens,
    research: Callable[[str], str],
    write: Callable[[str], str],
    check: Callable[[str], str],
    search: Callable[[str, str], List[dict]],
    read: Callable[[List[dict], str, str], None] = read_pages,
    recent: Sequence[str] = (),
) -> EssayRewrite:
    """The closing analysis of *digest* written from pages that explain its
    subject. *research*, *write* and *check* take a prompt and return the
    answer's text; *search* takes the question and the words to look up and
    returns articles, which *read* opens in place; *recent* are the show's
    latest essays."""
    out = EssayRewrite(digest=digest)
    essay = find_essay(digest)
    if essay is None:
        out.reason = "no closing analysis"
        return out
    out.old_text, out.headline = essay.body, essay.section
    told = told_stories(digest, essay)
    facts: List[lw.LeadFact] = []
    unfounded: List[str] = []
    out.reason = "no question"
    for question, words in questions(research(question_prompt(
            show_name=show_name, episode_date=episode_date, stories=told, draft=essay.body, recent=recent))):
        try:
            found = search(question, words)
        except Exception as exc:  # noqa: BLE001 - the next question has a search of its own
            logger.warning("Essay writer: the search for %r failed: %s", words, exc)
            found = []
        pages = candidates(question, words, articles, found, tokens)
        read(pages, question, words)
        out.pages += pages
        facts, unfounded, out.reason = _answered(
            out, question, pages, research=research, told=told, show_name=show_name, episode_date=episode_date)
        if not out.reason:
            break
        out.tried.append((question, out.reason))
    out.metrics.update({"essay_writer_questions": len(out.tried) + (not out.reason),
                        "essay_writer_sources": len(out.sources), "essay_writer_facts_found": len(facts)})
    if out.reason:
        return out
    sources = out.sources
    taken = [line for story in told for line in lw._lines(story)]
    sound: set = set()  # sentences the checker has read and let stand

    def _checked(raw: List[dict]) -> lw.LeadDraft:
        hold = partial(lw.check_story, raw, facts, sources, headline=out.question, hook="",
                       episode_date=episode_date, taken=taken, depth=ESSAY)
        whole = hold(trimmed=False)
        wrong: Dict[str, str] = {}
        if whole.sentences:
            try:
                wrong = lw.misread(check(lw.check_prompt(
                    whole, show_name=show_name, episode_date=episode_date)), whole)
                wrong = {text: why for text, why in wrong.items() if text not in sound}
                sound.update(s.text for s in whole.sentences if s.text not in wrong)
            except Exception as exc:  # noqa: BLE001 - it held up against every check in code
                logger.warning("Essay writer: a draft was not read beside its pages (%s)", exc)
        out.misread += wrong.items()
        return hold(wrong=wrong)

    drafts: List[Tuple[lw.LeadDraft, str, List[dict]]] = []
    returned = ""
    for _ in range(lw.MAX_DRAFTS):
        try:
            answer = write(writer_prompt(
                show_name=show_name, episode_date=episode_date, question=out.question, answer=out.answer,
                told=told, facts=facts, sources=sources, returned=returned))
        except Exception as exc:  # noqa: BLE001 - the first draft is on hand
            if not drafts:
                raise
            logger.warning("Essay writer: no second draft (%s); the first one is used", exc)
            break
        raw = lw.parse_answer(answer, "story")
        if not raw:
            continue
        draft = _checked(raw)
        draft.unfounded = unfounded
        drafts.append((draft, _why_not(draft, out.question), lw.parse_answer(answer, "plan")))
        returned = lw.editors_note(*drafts[-1][:2], ESSAY)
        if not returned:
            break
    if not drafts:
        out.reason = "the answer could not be read"
        return out
    draft, out.reason, plan = max(drafts, key=lambda d: (
        not d[1], not d[0].opening_lost, lw._told_weight(d[0])))
    out.draft, out.new_text = draft, draft.text
    out.metrics.update({
        "essay_writer_words_before": len(essay.body.split()),
        "essay_writer_words_after": len(draft.text.split()),
        "essay_writer_facts_before": lw._facts_in(essay.body),
        "essay_writer_facts_after": lw._facts_in(draft.text),
        "essay_writer_facts_told": len(draft.facts) - len(draft.untold),
        "essay_writer_outlets": len({lw._domain(f.source.url) for s in draft.sentences for f in s.facts} - {""}),
        "essay_writer_misread": len(out.misread),
    })
    if out.reason:
        return out
    lines = digest.split("\n")
    block = "\n\n".join(paragraphs(draft, plan)).split("\n")
    urls = list(dict.fromkeys(f.source.url for s in draft.sentences for f in s.facts if f.source.url))
    if urls:
        block.append("Source: " + ", ".join(urls))
    out.digest = "\n".join(lines[:essay.start] + block + lines[essay.end:])
    out.entries = lw.ledger_entries(draft.sentences, "essay")
    out.rewritten = True
    return out
