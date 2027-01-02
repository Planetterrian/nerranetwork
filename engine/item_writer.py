"""The other stories, each told from its own article (Dec 28 2026).

The digest call writes every story of the day in one answer, and past the lead
most of them come out as the headline and a sentence. Over the month to Dec 27
more than half of the numbered items of SpaceX Daily and Tesla Shorts Time held
under thirty words, and a third of Tesla's told nothing that their headline did
not (``docs/reviews/flagship_depth_review_2026_12_28.md``). The rest of the
story stood on the page the item's own Source line names. The pages a run
reads are chosen before the digest call chooses its stories, so many of those
pages were never opened.

This step runs when the digest is final, after the lead's. It opens the page of
each short item and writes the item again with the lead's calls and the lead's
checks (``engine/lead_writer.py``), in the space of a short item (``ITEM``). An
article tells one item: the one that cites it, else the lead when the lead's
step reads it, else the item whose headline it shares most with. The items are
written side by side, each knowing what the lead tells; a fact the lead or an
earlier item tells is not told again. An item stays as it was when it has no
page or its page cannot be read, when the page holds no more than the item
tells, or when the new text does not hold up.

Opt-in per show (``item_writer: <the most items a run may write again>``);
0 is byte-identical. Like the lead's step it needs a script that is written
after the digest. ⚠️ AUDIO: the script tells what the items carry.
"""
from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Sequence, Set

from engine.digest_overlap import _BRIEF_SECTION_RE
from engine.lead_story import MIN_SHARED, STRONG_SHARED, LeadStory, StoryTokens
from engine.lead_writer import (
    Depth, LeadItem, LeadRewrite, _facts_in, _is_post, _lines, _norm_url, _verdict,
    lead_candidates, ledger_entries, numbered_items, restates, rewrite_item, splice,
)

logger = logging.getLogger(__name__)

#: How far an ordinary item is told: about forty seconds of the episode. Given
#: ten or fourteen notes, the writer squeezed seven or eight of them into its
#: words, and the small words went.
ITEM = Depth(role="one story", pages=2, sources=3, min_chars=500, max_facts=8, min_sentences=2,
             max_sentences=6, max_words=110, parts="two to four",
             quotes="One direct quote when the notes hold one",
             room=" What does not fit is left out whole: a few notes told so that a listener follows "
                  "them are worth more than all of them squeezed into the same words.")
#: Jan 2 2027 (``item_writer_plain_words``, the science shows): a preprint's
#: abstract is written for the field, and the writer, handed nothing else,
#: wrote the abstract again (Planetterrian's rehearsal of Jan 1: four lab
#: names in three sentences). Said by shape, with no specimen sentence.
PLAIN = (" This listener has no training in the field. A gene, a protein, a compound or a laboratory "
         "method is said as what it is or does, in the words an article uses to explain it, and its "
         "laboratory name is left out; where no article explains one, the sentence says what was done, "
         "to whom or to what, and what changed. No sentence holds more than one such name.")
PLAIN_ITEM = replace(ITEM, room=ITEM.room + PLAIN)
#: Jan 2 2027 (``item_writer_papers``, Models & Agents): four in ten of its
#: December items rested on an arXiv page, and the host reads them aloud now.
#: This listener builds with these systems, so the names stay; what goes is
#: the abstract's shape. Said by shape, with no specimen sentence.
PAPER = (" This listener builds with these systems and has not read the paper. The story says what was "
         "built or measured, on what, and what came of it, in that order; the paper's own opening "
         "about its field is left out, and so is a closing line on what the work calls for. A method "
         "is named once and said by what it does. No sentence is a run of specifications, and none "
         "holds more than two figures.")
PAPER_ITEM = replace(ITEM, room=ITEM.room + PAPER)
#: Pages that hold an abstract and nothing written for a reader.
_PREPRINT_RE = re.compile(r"//(?:www\.)?(?:biorxiv|medrxiv|arxiv|researchsquare|preprints|chemrxiv)\.", re.IGNORECASE)
#: An item with this many words of its own was told by the digest call.
TOLD_WORDS = 60
#: Words a new item must add to be worth the change.
MORE_WORDS = 15
#: Articles an item is written from at most, its own first.
MOST_CANDIDATES = 5
#: Seconds the whole step may take: the items on hand are used, never waited for.
ITEMS_DEADLINE_S = 240.0
WORKERS = 8


@dataclass
class ItemRewrites:
    digest: str
    #: Every item tried, in the digest's order.
    items: List[LeadItem] = field(default_factory=list)
    results: List[LeadRewrite] = field(default_factory=list)

    @property
    def rewritten(self) -> List[LeadRewrite]:
        return [r for r in self.results if r.rewritten]

    @property
    def metrics(self) -> Dict[str, Any]:
        done = self.rewritten

        def _sum(key: str) -> int:
            return sum(int(r.metrics.get(f"lead_writer_{key}") or 0) for r in done)
        return {
            "item_writer_tried": len(self.results),
            "item_writer_rewritten": len(done),
            "item_writer_words_before": _sum("words_before"),
            "item_writer_words_after": _sum("words_after"),
            "item_writer_facts_before": _sum("facts_before"),
            "item_writer_facts_after": _sum("facts_after"),
            "item_writer_misread": sum(len(r.misread) for r in self.results),
        }


def _one_story(a: LeadItem, b: LeadItem, tokens: StoryTokens) -> bool:
    return len(tokens.tokens(a.headline) & tokens.tokens(b.headline)) >= STRONG_SHARED


def for_the_field(item: LeadItem, codes_max: int = 0) -> bool:
    """An item told in its field's words: its page is a preprint's, or it
    carries more lab names than a listener follows
    (``engine.reading_copy.lab_codes``, over *codes_max* when that is set)."""
    from engine.reading_copy import lab_codes
    return (any(_PREPRINT_RE.search(u) for u in item.urls)
            or (codes_max > 0 and len(lab_codes(item.body)) > codes_max))


def is_paper(item: LeadItem) -> bool:
    """An item whose page is a preprint's abstract."""
    return any(_PREPRINT_RE.search(u) for u in item.urls)


_SENT_END_RE = re.compile(r"(?<=[.!?])[\"”’)]*\s+(?=[A-Z0-9“\"])")


def ear_load(text: str) -> float:
    """Words to a sentence, the mean: what a host carries on one breath."""
    sentences = [s for s in _SENT_END_RE.split((text or "").strip()) if s.split()]
    return sum(len(s.split()) for s in sentences) / len(sentences) if sentences else 0.0


def short_items(digest: str, tokens: StoryTokens, told_words: int = 0, *, plain: bool = False,
                codes_max: int = 0, papers: bool = False) -> List[LeadItem]:
    """The items the digest call told in a sentence or two: the lead has its
    own step, a list of one-line stories stays one, and of two items on one
    story only the first is told whole (the overlap pass decides on the
    other). *told_words* is the show's own line (``item_writer_told_words``);
    0 is ``TOLD_WORDS``. With *plain*, an item told in its field's words is
    one of them at any length; with *papers*, an item that rests on a
    preprint's page is."""
    items = list(numbered_items(digest))
    return [item for i, item in enumerate(items) if i
            and (len(item.body.split()) < (told_words or TOLD_WORDS)
                 or (plain and for_the_field(item, codes_max))
                 or (papers and is_paper(item)))
            and not _BRIEF_SECTION_RE.search(item.section)
            and not any(_one_story(item, earlier, tokens) for earlier in items[:i])]


def _url(article: dict) -> str:
    return _norm_url(str(article.get("url") or ""))


def item_candidates(item: LeadItem, items: Sequence[LeadItem], articles: Sequence[dict],
                    tokens: StoryTokens, leads: Set[str] = frozenset()) -> List[dict]:
    """The articles that may tell *item*, its own first. An article that
    another item cites stays with that item unless the two tell one story, one
    the lead is written from (*leads*, their addresses) stays with the lead,
    and any other goes to the item whose headline it shares most with: two
    posts on one feature were told twice from one page (Dec 27 2026). An
    article that no item's headline claims goes to the item whose own words
    hold the most of its headline: the digest call had put a deadline from it
    into an item that credits another page, and the new text, written from
    that page alone, lost the deadline (Dec 28 2026)."""
    own = {_norm_url(u) for u in item.urls}
    others = {_norm_url(u) for o in items if o.start != item.start
              and not _one_story(item, o, tokens) for u in o.urls} | leads
    heads = [tokens.tokens(o.headline) for o in items]
    said = [head | tokens.tokens(o.body) for head, o in zip(heads, items)]

    def _nearest(article: dict) -> bool:
        title = tokens.tokens(str(article.get("title") or ""))
        for least, words in ((MIN_SHARED, [frozenset()] + heads[1:]), (STRONG_SHARED, said)):
            shared = [len(title & w) for w in words]
            best = max(shared)
            if best >= least:
                return items[shared.index(best)].start == item.start
        return False

    free = [a for a in articles
            if _url(a) in own or (_url(a) not in others and _nearest(a))]
    found = lead_candidates(item, free, None, tokens)
    by_words = [a for a in free if not a.get("recurrence_exempt") and not any(a is f for f in found)]
    return (found + by_words)[:MOST_CANDIDATES]


def _worth_it(res: LeadRewrite, item: LeadItem, *, plain: bool = False, codes_max: int = 0,
              papers: bool = False) -> str:
    """Why the old item stays, or "". With *plain*, an item that was told in
    its field's words is worth the change when the new one is plainer, with
    fewer facts too, and never when it is still in lab names. With *papers*,
    a paper's item is worth it when its sentences are no longer to say."""
    reason = _verdict(res.draft, item, "", ITEM)
    if reason:
        return reason
    text = res.draft.text
    if plain:
        from engine.reading_copy import lab_codes
        after = len(lab_codes(text))
        if codes_max > 0 and after > codes_max:
            return "it is still told in lab names"
        if for_the_field(item, codes_max) and after <= len(lab_codes(item.body)):
            return ""
    if papers and is_paper(item) and len(item.body.split()) >= TOLD_WORDS:
        return "" if ear_load(text) <= ear_load(item.body) else "its sentences are no shorter to say"
    if (len(text.split()) < len(item.body.split()) + MORE_WORDS
            or _facts_in(text) < _facts_in(item.body)):
        return "it tells no more than the item did"
    return ""


def write_items(
    digest: str,
    *,
    articles: Sequence[dict],
    tokens: StoryTokens,
    most: int,
    story: Optional[LeadStory] = None,
    told_words: int = 0,
    plain: bool = False,
    codes_max: int = 0,
    papers: bool = False,
    **how: Any,
) -> ItemRewrites:
    """The short items of *digest* that have a page to read, up to *most* of
    them, each written again from its own articles. *story* is the day's
    most-carried story when item 1 tells it; ``how`` is ``rewrite_item``'s."""
    out = ItemRewrites(digest=digest)
    items = list(numbered_items(digest))
    if not items:
        return out
    leads = {_url(a) for a in lead_candidates(items[0], articles, story, tokens)}
    lead = tokens.tokens(items[0].headline)
    pages = {item.start: item_candidates(item, items, articles, tokens, leads)
             for item in short_items(digest, tokens, told_words, plain=plain, codes_max=codes_max,
                                     papers=papers)
             # The lead's story once more, from a page the lead was written from.
             if not (len(tokens.tokens(item.headline) & lead) >= MIN_SHARED
                     and any(_norm_url(u) in leads for u in item.urls))}
    out.items = [item for item in items
                 if not all(map(_is_post, pages.get(item.start, ())))][:max(0, most)]
    if not out.items:
        return out
    told = _lines(items[0].body)

    def _one(item: LeadItem) -> LeadRewrite:
        try:
            return rewrite_item(
                digest, item, pages[item.start], tokens=tokens, taken=told,
                depth=PLAIN_ITEM if plain else PAPER_ITEM if papers and is_paper(item) else ITEM,
                **how)
        except Exception as exc:  # noqa: BLE001 - the item the digest call wrote is on hand
            return LeadRewrite(digest=digest, old_text=item.body, headline=item.headline,
                               reason=f"error: {type(exc).__name__}: {str(exc)[:120]}")

    with ThreadPoolExecutor(max_workers=min(WORKERS, len(out.items))) as pool:
        out.results = list(pool.map(_one, out.items))
    # Written side by side, so two of them can hold one fact: the first keeps it.
    earlier: List[str] = []
    for item, res in zip(out.items, out.results):
        if res.rewritten:
            again = [s for s in res.draft.sentences
                     if earlier and restates(s.text, earlier, own_fact=True)]
            res.draft.sentences = [s for s in res.draft.sentences if s not in again]
            res.draft.dropped += [(s.text, "another item tells it") for s in again]
            res.new_text = res.draft.text
            res.reason = _worth_it(res, item, plain=plain, codes_max=codes_max, papers=papers)
            res.rewritten = not res.reason
        earlier += ([s.text for s in res.draft.sentences] if res.rewritten else _lines(item.body))
    # From the last to the first, so that every item stands where it was found.
    for item, res in reversed(list(zip(out.items, out.results))):
        if res.rewritten:
            number = next(n for n, it in enumerate(items, 1) if it.start == item.start)
            res.entries = ledger_entries(res.draft.sentences, f"item{number}-")
            out.digest = splice(out.digest, item, res.draft.sentences)
    return out


def report_line(item: LeadItem, res: LeadRewrite) -> str:
    """One item of the run's log."""
    m: Dict[str, Any] = res.metrics
    return (f"{item.headline[:90]}: "
            f"{'written again' if res.rewritten else 'stays (' + (res.reason or '') + ')'}; "
            f"words {len(item.body.split())} -> {len(res.new_text.split())}, "
            f"facts {m.get('lead_writer_facts_before', 0)} -> {m.get('lead_writer_facts_after', 0)}, "
            f"told {m.get('lead_writer_facts_told', 0)} of {m.get('lead_writer_facts_found', 0)} found, "
            f"{m.get('lead_writer_sources', 0)} source(s)")
