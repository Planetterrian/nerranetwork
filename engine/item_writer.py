"""The other stories, each told from its own article (Dec 28 2026).

The digest call writes every story of the day in one answer, and past the lead
most of them come out as the headline and a sentence. Over the month to Dec 27
half of the numbered items of SpaceX Daily and Tesla Shorts Time held under
thirty words, and three in ten of Tesla's told nothing that their headline did
not (``docs/reviews/flagship_depth_review_2026_12_28.md``). The rest of the
story stood on the page the item's own Source line names. The pages a run
reads are chosen before the digest call chooses its stories, so many of those
pages were never opened.

This step runs when the digest is final, after the lead's. It opens the page of
each short item and writes the item again with the lead's two calls and the
lead's checks (``engine/lead_writer.py``), in the space of a short item
(``ITEM``). The items are written side by side, each knowing what the others
tell; a fact the lead or an earlier item tells is not told again. An item
stays as it was when its page cannot be read, when the page holds no more than
the item tells, or when the new text does not hold up.

Opt-in per show (``item_writer: <the most items a run may write again>``);
0 is byte-identical. Like the lead's step it needs a script that is written
after the digest. ⚠️ AUDIO: the script tells what the items carry.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

from engine.digest_overlap import _BRIEF_SECTION_RE
from engine.lead_story import STRONG_SHARED, StoryTokens
from engine.lead_writer import (
    Depth, LeadItem, LeadRewrite, _facts_in, _lines, _norm_url, _verdict, lead_candidates,
    ledger_entries, numbered_items, restates, rewrite_item, splice,
)

logger = logging.getLogger(__name__)

#: How far an ordinary item is told: about half a minute of the episode.
ITEM = Depth(role="one story", pages=2, sources=3, min_chars=700, max_facts=14, min_sentences=2,
             max_sentences=6, max_words=100, parts="two to four",
             quotes="One direct quote when the notes hold one")
#: An item with this many words of its own was told by the digest call.
TOLD_WORDS = 60
#: Words a new item must add to be worth the change.
MORE_WORDS = 15
#: Articles an item is written from at most, its own first.
MOST_CANDIDATES = 5
#: Seconds the whole step may take: the items on hand are used, never waited for.
ITEMS_DEADLINE_S = 180.0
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
        }


def _one_story(a: LeadItem, b: LeadItem, tokens: StoryTokens) -> bool:
    return len(tokens.tokens(a.headline) & tokens.tokens(b.headline)) >= STRONG_SHARED


def short_items(digest: str, tokens: StoryTokens) -> List[LeadItem]:
    """The items the digest call told in a sentence or two: the lead has its
    own step, a list of one-line stories stays one, and of two items on one
    story only the first is told whole (the overlap pass decides on the
    other)."""
    items = list(numbered_items(digest))
    return [item for i, item in enumerate(items) if i
            and len(item.body.split()) < TOLD_WORDS
            and not _BRIEF_SECTION_RE.search(item.section)
            and not any(_one_story(item, earlier, tokens) for earlier in items[:i])]


def item_candidates(item: LeadItem, items: Sequence[LeadItem], articles: Sequence[dict],
                    tokens: StoryTokens) -> List[dict]:
    """The articles that may tell *item*, its own first. Another item's
    article stays with that item, unless the two tell one story."""
    own = {_norm_url(u) for u in item.urls}
    others = {_norm_url(u) for o in items if o.start != item.start
              and not _one_story(item, o, tokens) for u in o.urls} - own
    free = [a for a in articles if _norm_url(str(a.get("url") or "")) not in others]
    return lead_candidates(item, free, None, tokens)[:MOST_CANDIDATES]


def _worth_it(res: LeadRewrite, item: LeadItem) -> str:
    """Why the old item stays, or ""."""
    reason = _verdict(res.draft, item, "", ITEM)
    if reason:
        return reason
    text = res.draft.text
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
    research: Callable[[str], str],
    write: Callable[[str], str],
    **how: Any,
) -> ItemRewrites:
    """The short items of *digest*, up to *most* of them, each written again
    from its own articles; ``how`` is ``rewrite_item``'s."""
    out = ItemRewrites(digest=digest)
    items = list(numbered_items(digest))
    out.items = short_items(digest, tokens)[:max(0, most)]
    if not out.items:
        return out
    told = _lines(items[0].body)

    def _one(item: LeadItem) -> LeadRewrite:
        try:
            return rewrite_item(
                digest, item, item_candidates(item, items, articles, tokens), tokens=tokens,
                research=research, write=write, taken=told, depth=ITEM, **how)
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
            res.reason = _worth_it(res, item)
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


def new_text(res: LeadRewrite) -> Optional[str]:
    return res.new_text if res.rewritten else None
