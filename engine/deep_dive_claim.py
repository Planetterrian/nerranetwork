"""The deep dive keeps the story it re-tells; the body item goes.

Dec 8 2026 (the readout review): Tesla's ``deep_dive_distinct`` lint fired
on 9 of the 34 digests Ep655-688 and the one-shot structural regeneration
cleared it ONCE (Ep671). On the other eight the regenerated First
Principles still re-told a body item (containment 0.52-0.71), and on Ep669
and Ep685 a regeneration asked for something else INTRODUCED it, so the
retry was rejected. The regeneration cannot fix this: the prompt asks for an
essay grounded in a fetched article, and the fetched articles are the day's
stories, so a second draft picks a story from the same list. Each attempt
cost ~3 minutes and ~$0.03, and twice it brought in a new defect
(``hook_supported`` on Ep658 and Ep668).

So this is the data-side answer the Tesla ledger's ``do_not_retry`` asks for
(no third prompt-only de-seed): when the shipped digest's essay carries at
least ``DEEP_DIVE_DISTINCT_MAX`` of a body item's vocabulary, the essay is
the telling the show built a segment for, so the BODY item is removed from
the digest, and its earlier telling in the combined script is removed with
it. The story is still told once, in the deep dive, the same rule the Short
Spot follows (``digest_overlap_claiming_sections``, Nov 24 2026).

Never removed: the lead item (position 1 of the first item run), the item
the hook was written from, an item in a section the show exempts, and
anything at all when the essay cannot be found in the script. In the script
only whole lines before the essay's first line are removed, never one of
the first three lines (hook, identity, map), and never more than
``MAX_SCRIPT_LINES`` of them; a line is the item's only when most of its
long sentences carry an item sentence. Opt-in per show
(``deep_dive_claims_item: true``); off is byte-identical. ⚠️ AUDIO.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional

from engine.digest_lint import (
    DEEP_DIVE_DISTINCT_MAX,
    deep_dive_item_containment,
    deep_dive_section,
)
from engine.digest_overlap import (
    _SENT_SPLIT_RE,
    _renumber,
    _salient_tokens,
    _split_blocks,
    _telling_tokens,
)
from engine.hook_item import MIN_SHARED_TOKENS, _item_tokens, digest_hook

#: Never more script lines than this are removed for one item (a Tesla item
#: is told in one to three lines; a larger match is something else).
MAX_SCRIPT_LINES = 4
#: The script's opening lines (hook, identity line, the map) are never touched.
PROTECTED_OPENING_LINES = 3
#: A script line is the essay's when at least this share of its vocabulary is
#: the essay's, and the essay is at least ``ESSAY_MIN_LINES`` such lines.
ESSAY_LINE_MIN_SHARE = 0.45
ESSAY_MIN_LINES = 3


#: A numbered item block whose head line carries a bold title.
_ITEM_BLOCK_RE = re.compile(r"^\s*\d+[.)]\s[^\n]*\*\*")


@dataclass
class DeepDiveClaim:
    text: str
    script: Optional[str] = None
    #: The removed item's title ("" when nothing was removed).
    item_title: str = ""
    share: float = 0.0
    script_lines_removed: int = 0
    #: Why nothing was removed ("" when an item was removed).
    reason: str = ""
    removed_lines: List[str] = field(default_factory=list)


def _sentence_targets(text: str) -> List[frozenset]:
    out = []
    for sent in _SENT_SPLIT_RE.split(" ".join((text or "").split())):
        toks = _telling_tokens(sent)
        if len(toks) >= 4:
            out.append(toks)
    return out


def _carries(sent_tokens: frozenset, targets: List[frozenset]) -> bool:
    return any(len(sent_tokens & t) >= max(3, int(0.5 * len(t))) for t in targets)


def _best_share(line: str, targets: List[frozenset]) -> float:
    toks = _telling_tokens(line)
    return max((len(toks & t) / len(t) for t in targets), default=0.0)


def _trim_item_head(lines: List[str], start: int, item_targets: List[frozenset],
                    essay_targets: List[frozenset]) -> int:
    """When the item is told just before the essay, its lines join the
    essay's run (they share its vocabulary). Lines at the head of the run
    that carry an item sentence more closely than any essay sentence are the
    item's, so the essay starts after them."""
    moved = 0
    i = start
    while i < len(lines) and moved < MAX_SCRIPT_LINES:
        if not lines[i].strip():
            i += 1
            continue
        if _best_share(lines[i], item_targets) > _best_share(lines[i], essay_targets):
            i += 1
            moved += 1
            continue
        break
    return i


def _essay_start(lines: List[str], essay_body: str) -> Optional[int]:
    """Index of the script line that opens the essay.

    The script paraphrases the essay, so no single sentence is a reliable
    anchor (Ep662's script opens it on a sentence the digest does not
    carry). The essay is the LAST run of lines whose vocabulary is mostly
    the essay's (``ESSAY_LINE_MIN_SHARE``), read backwards past the closing
    lines and allowing one low line inside the run; ``None`` when the run is
    shorter than ``ESSAY_MIN_LINES``."""
    essay = _telling_tokens(essay_body)
    if not essay:
        return None
    rows = []
    for i, line in enumerate(lines):
        toks = _telling_tokens(line)
        if len(toks) >= 4:
            rows.append((i, len(toks & essay) / len(toks)))
    k = len(rows) - 1
    while k >= 0 and rows[k][1] < ESSAY_LINE_MIN_SHARE:
        k -= 1
    if k < 0:
        return None
    start, count, gap = rows[k][0], 0, 0
    while k >= 0:
        i, share = rows[k]
        if share >= ESSAY_LINE_MIN_SHARE:
            start, count, gap = i, count + 1, 0
        else:
            gap += 1
            if gap > 1:
                break
        k -= 1
    nonblank = [i for i, ln in enumerate(lines) if ln.strip()]
    if count < ESSAY_MIN_LINES or start in nonblank[:PROTECTED_OPENING_LINES]:
        return None
    return start


def _item_lines(lines: List[str], end: int, targets: List[frozenset],
                own: frozenset, others: List[frozenset]) -> List[int]:
    """Script lines before ``end`` that tell the item: most of their long
    (eight words or more) sentences carry one of the item's sentences, and
    the line's vocabulary is closer to this item than to any other item
    (Ep684: the Hong Kong registrations lines carried the Korea item's
    sentence shape and belonged to item 1)."""
    hits = []
    # The opening lines are counted without the blank lines between them
    # (Ep656's map sentence was raw line 4).
    nonblank = [i for i, ln in enumerate(lines) if ln.strip()]
    first = nonblank[PROTECTED_OPENING_LINES] if len(nonblank) > PROTECTED_OPENING_LINES else len(lines)
    for i in range(first, end):
        sents = [s for s in _SENT_SPLIT_RE.split(lines[i].strip())
                 if len(s.split()) >= 8]
        if not sents:
            continue
        carried = sum(1 for s in sents if _carries(_telling_tokens(s), targets))
        if not carried or carried * 2 < len(sents):
            continue
        toks = _telling_tokens(lines[i])
        mine = len(toks & own)
        if any(len(toks & o) >= mine for o in others):
            continue
        hits.append(i)
    return hits


def claim_deep_dive_item(
    digest: str, script: Optional[str] = None, *,
    max_share: float = DEEP_DIVE_DISTINCT_MAX,
) -> DeepDiveClaim:
    """Remove the body item the deep dive re-tells (see module doc)."""
    best = deep_dive_item_containment(digest or "")
    if best is None or best.share < max_share:
        return DeepDiveClaim(digest, script, reason="distinct")
    head = (best.item_text or "").strip().splitlines()[0].strip() if best.item_text else ""
    if not head:
        return DeepDiveClaim(digest, script, share=best.share, reason="item_not_found")
    hook = digest_hook(digest)
    if hook and len(_item_tokens(best.item_text) & _salient_tokens(hook)) >= MIN_SHARED_TOKENS:
        return DeepDiveClaim(digest, script, share=best.share, reason="hook_item")

    blocks = _split_blocks(digest)
    idx = next((i for i, b in enumerate(blocks) if b.strip().startswith(head)), None)
    if idx is None:
        return DeepDiveClaim(digest, script, share=best.share, reason="item_not_found")
    # The lead: the first numbered/bold item block of the digest.
    first_item = next((i for i, b in enumerate(blocks) if _ITEM_BLOCK_RE.match(b)), None)
    if idx == first_item:
        return DeepDiveClaim(digest, script, share=best.share, reason="lead_item")

    new_script = script
    removed_lines: List[str] = []
    if script:
        found = deep_dive_section(digest)
        lines = script.split("\n")
        start = _essay_start(lines, found[1]) if found else None
        if start is not None:
            start = _trim_item_head(lines, start, _sentence_targets(best.item_text),
                                    _sentence_targets(found[1]))
        if start is None:
            # The essay cannot be found in the script: removing the item from
            # the digest alone would leave the two telling different stories.
            return DeepDiveClaim(digest, script, share=best.share,
                                 reason="essay_not_in_script")
        others = [_telling_tokens(b) for i, b in enumerate(blocks)
                  if i != idx and _ITEM_BLOCK_RE.match(b)]
        # The headline is a target of its own: a script often opens the item
        # on a paraphrase of it (Ep651), and the head line's first "sentence"
        # runs on into the body, too long for the half-share test.
        targets = _sentence_targets(best.item_text)
        title_toks = _telling_tokens(best.item_title)
        if len(title_toks) >= 4:
            targets.append(title_toks)
        hit = _item_lines(lines, start, targets,
                          _telling_tokens(best.item_text), others)
        if not hit:
            # The item's telling cannot be found in the script: the digest
            # alone would lose a story the audio still tells.
            return DeepDiveClaim(digest, script, share=best.share,
                                 reason="item_not_in_script")
        if len(hit) > MAX_SCRIPT_LINES:
            return DeepDiveClaim(digest, script, share=best.share,
                                 reason="script_match_too_wide")
        removed_lines = [lines[i] for i in hit]
        kept = [ln for i, ln in enumerate(lines) if i not in set(hit)]
        new_script = re.sub(r"\n{3,}", "\n\n", "\n".join(kept))

    del blocks[idx]
    return DeepDiveClaim(
        "\n\n".join(_renumber(blocks)), new_script,
        item_title=best.item_title, share=best.share,
        script_lines_removed=len(removed_lines), removed_lines=removed_lines,
    )
