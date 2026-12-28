"""The day's lead story, read from every outlet that carries it (Dec 28 2026).

The flagship depth review (``docs/reviews/flagship_depth_review_2026_12_28.md``)
read a month of SpaceX Daily and Tesla Shorts Time against the coverage each
run had in its prompt. The month's biggest stories were told thinly while the
listing carried them from many outlets: Tesla's merger collapse (Dec 8,
seventeen outlets by this module's count) and its first private Cybercab
delivery (Dec 24, nine) were each told in four or five sentences from one
outlet; Starship's first double catch (Dec 23, fourteen) got eight sentences
from three, under a hook about a Crew Dragon port move. Three parts of the
pipeline made a thin lead the expected output:

* the full-text fetch (``engine.article_text``) gives the day's biggest story
  no more slots than any other clustered story, clips each page at 2,500
  characters and does not replace a page that fails or opens on a paywall,
  so how much of the lead the model could read was left to chance;
* the outlet count the listing prints (``engine.story_breadth``) comes from a
  tight title match that splits one story's headline variants ("SpaceX scores
  its first double catch", "SpaceX recovers both stages of Starship rocket")
  into separate stories: six groups on Dec 23, the largest eight outlets, and
  fifteen groups on Tesla's Dec 8, the largest four;
* the repeat-hook gate in run_show never asked whether anyone reports the
  story today, so it sent back the Flight 16 hooks on Dec 21-23 while the
  running-story note under the same articles said the story may lead.

This module finds the story the most outlets carry today with a looser,
seed-centred match, writes the count on its members (so the listing label,
the running-story note and the broad-story lints see the story at its real
size) and hands the full-text fetch an outlet list to read for it. It is
deterministic and calls no model. Opt-in per show with
``lead_story_outlets: N`` (outlets read in full); 0 is a byte-identical
no-op.

Calibrated on the prompt listings of SpaceX and Tesla, Nov 28 - Dec 27 2026
(the story catalog's ``listed_shows``; replay in the review doc): a member
shares two story tokens with the seed after the show's furniture is removed
(tokens in 10% of the show's recent headlines) and after a phrase the window
prints as one name ("falcon 9", "data center", "model 3", "elon musk") is
counted as one token, which is what kept Mississippi pollution stories out of
the Starbase tax deal.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Sequence, Tuple

from engine.story_breadth import outlet_key
from engine.story_recurrence import (
    HOOK_GENERIC, MATCH_GENERIC, _DIGIT_GROUP_RE, _OUTLET_TAIL_RE, _STOPWORDS,
)

#: A lead story is one at least this many distinct outlets carry today. One
#: above the running-story note's ``LIVE_MIN_OUTLETS``: on the month's
#: three-outlet days the "lead" was a launch-day sonic-boom notice or two
#: different lawsuits that shared words, and a fact line naming either as
#: the day's story would have been a nudge, not a fact.
MIN_OUTLETS = 4
#: A member shares at least this many story tokens with the seed.
MIN_SHARED = 2
#: A member that shares exactly MIN_SHARED with the seed must also share
#: MIN_SHARED with this many members of the neighbourhood, the seed
#: included ("strong"), or share STRONG_SHARED with the seed. A two-token brush with the seed alone is a
#: neighbour, never labelled and never read for the lead.
STRONG_SHARED = 3
STRONG_SUPPORT = 3
#: A token in at least this share of the window's headlines is the show's
#: furniture ("spacex", "starship", "tesla", "fsd") and never counts.
COMMON_DF = 0.10
#: Two tokens printed side by side in at least this share of the window's
#: headlines (and at least PAIR_MIN_COUNT of them) are one name.
PAIR_MIN_SHARE = 0.01
PAIR_MIN_COUNT = 6
#: Rounds of name joining (two-word names, then three- and four-word ones).
NAME_ROUNDS = 2
#: The window must hold this many headlines before its statistics count;
#: below it the matcher keeps every token apart and nothing is common.
MIN_WINDOW = 50

#: Words that say nothing about WHICH story a headline tells: the hook gate's
#: and the note matcher's lists, plus newsroom furniture.
GENERIC = HOOK_GENERIC | MATCH_GENERIC | frozenset("""
watch live livestream video videos breaking update updates officially
exclusive analysis opinion explained here's company companies elon musk
stock stocks share shares price prices nasdaq nyse inc tsla spcx target targets
prediction forecast
""".split())

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:['’][a-z0-9]+)*")


def _stem(word: str) -> str:
    """A light suffix strip so "catches", "catch" and "launched", "launch"
    meet. Deliberately crude: it only has to make a headline's inflections
    agree with each other."""
    w = word.replace("’", "'")
    if w.endswith("'s"):
        w = w[:-2]
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    for suf in ("ing", "ed"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            w = w[: -len(suf)]
            break
    else:
        if w.endswith(("ches", "shes", "sses", "xes")) and len(w) > 5:
            w = w[:-2]
        elif w.endswith("s") and not w.endswith("ss") and len(w) > 4:
            w = w[:-1]
    if w.endswith("e") and len(w) > 4:
        w = w[:-1]
    return w


def _sequence(text: str) -> List[Optional[str]]:
    """A headline's stemmed tokens in order; a dropped word leaves ``None``
    so two tokens it separated are never read as one name."""
    raw = text or ""
    head = _OUTLET_TAIL_RE.sub("", raw)
    if len(head.split()) >= 3:
        raw = head
    out: List[Optional[str]] = []
    for tok in _TOKEN_RE.findall(_DIGIT_GROUP_RE.sub("", raw).lower()):
        tok = tok.replace("’", "'")
        if tok in _STOPWORDS or tok in GENERIC or not (len(tok) >= 3 or tok.isdigit()):
            out.append(None)
            continue
        stem = _stem(tok)
        out.append(None if stem in GENERIC else stem)
    return out


class StoryTokens:
    """Story tokens for one show: its furniture and its two-word names are
    read from the show's recent headline window."""

    def __init__(self, window_headlines: Iterable[str] = ()):
        seqs = [_sequence(h) for h in (window_headlines or []) if h]
        n = len(seqs)
        self.window_size = n
        #: One set of names per round: a two-word name first ("data center"),
        #: then a name that grows from it ("orbital data center").
        self.rounds: List[frozenset] = []
        if n >= MIN_WINDOW:
            floor = max(PAIR_MIN_COUNT, math.ceil(n * PAIR_MIN_SHARE))
            for _ in range(NAME_ROUNDS):
                pair_df: Counter = Counter()
                for s in seqs:
                    pair_df.update({(a, b) for a, b in zip(s, s[1:]) if a and b})
                names = frozenset(p for p, c in pair_df.items() if c >= floor)
                if not names:
                    break
                self.rounds.append(names)
                seqs = [self._join(s, names) for s in seqs]
        common: frozenset = frozenset()
        if n >= MIN_WINDOW:
            tok_df: Counter = Counter()
            for s in seqs:
                tok_df.update({t for t in s if t})
            common = frozenset(t for t, c in tok_df.items() if c / n >= COMMON_DF)
        self.common = common

    @staticmethod
    def _join(seq: Sequence[Optional[str]], names: frozenset) -> List[Optional[str]]:
        out: List[Optional[str]] = []
        i = 0
        while i < len(seq):
            a = seq[i]
            b = seq[i + 1] if i + 1 < len(seq) else None
            if a is not None and b is not None and (a, b) in names:
                out.append(f"{a}_{b}")
                i += 2
                continue
            out.append(a)
            i += 1
        return out

    def _merged(self, seq: Sequence[Optional[str]]) -> List[str]:
        for names in self.rounds:
            seq = self._join(seq, names)
        return [t for t in seq if t]

    def tokens(self, text: str) -> frozenset:
        """The story tokens of a headline or a sentence."""
        return frozenset(self._merged(_sequence(text))) - self.common


@dataclass
class LeadStory:
    """The story the most outlets carry in the listing today."""

    seed: int
    #: Strong members, best first (overlap with the seed, then support), as
    #: indices into the list ``find_lead_story`` read.
    members: List[int] = field(default_factory=list)
    outlets: int = 0
    outlet_names: List[str] = field(default_factory=list)
    tokens: frozenset = frozenset()
    #: The same members as article dicts. run_show re-sorts and filters its
    #: list after marking (the date probe, the stale gate), so everything
    #: downstream holds the articles themselves, never the indices.
    member_articles: List[dict] = field(default_factory=list)

    def member_articles_by_outlet(self) -> List[dict]:
        """The members, best first, one per outlet — the order the
        full-text fetch reads them in."""
        out: List[dict] = []
        seen: set = set()
        for art in self.member_articles:
            key = outlet_key(art)
            if key in seen:
                continue
            seen.add(key)
            out.append(art)
        return out


def _is_post(article: dict) -> bool:
    if article.get("source_kind") == "x_post":
        return True
    name = str(article.get("source_name") or "").strip().lower()
    return name == "x" or name.endswith("(x)")


def find_lead_story(
    articles: Sequence[dict],
    tokens: StoryTokens,
    *,
    min_outlets: int = MIN_OUTLETS,
) -> Optional[LeadStory]:
    """The story the most distinct outlets carry, or None.

    A seed is any article that is not an X post (a post's text is long and
    brushes every headline). Its neighbourhood is every article sharing
    MIN_SHARED story tokens with it; the seed whose neighbourhood spans the
    most outlets wins. The members kept are the strong ones (see
    STRONG_SHARED / STRONG_SUPPORT), and the outlet count is theirs.
    """
    toks = [tokens.tokens(str(a.get("title") or "")) for a in articles]
    best: Optional[Tuple[int, int, int]] = None  # (outlets, size, -index)
    best_hood: List[int] = []
    for i, art in enumerate(articles):
        if _is_post(art) or len(toks[i]) < MIN_SHARED or art.get("recurrence_exempt"):
            continue
        hood = [j for j in range(len(articles))
                if j == i or (not articles[j].get("recurrence_exempt")
                              and len(toks[i] & toks[j]) >= MIN_SHARED)]
        outlets = {outlet_key(articles[j]) for j in hood} - {""}
        key = (len(outlets), len(hood), -i)
        if best is None or key > best:
            best, best_hood = key, hood
    if best is None:
        return None
    seed = -best[2]
    scored: List[Tuple[int, int, int, int]] = []
    for j in best_hood:
        overlap = len(toks[seed] & toks[j]) if j != seed else 99
        support = sum(1 for k in best_hood
                      if k != j and len(toks[j] & toks[k]) >= MIN_SHARED)
        if j == seed or overlap >= STRONG_SHARED or support >= STRONG_SUPPORT:
            pref = 1 if articles[j].get("preferred_source") else 0
            scored.append((overlap, support, pref, j))
    scored.sort(key=lambda s: (-s[0], -s[1], -s[2], s[3]))
    members = [s[3] for s in scored]
    names: List[str] = []
    seen: set = set()
    for j in members:
        key = outlet_key(articles[j])
        if key and key not in seen:
            seen.add(key)
            names.append(str(articles[j].get("source_name") or key).strip())
    if len(seen) < min_outlets:
        return None
    return LeadStory(seed=seed, members=members, outlets=len(seen),
                     outlet_names=names, tokens=toks[seed],
                     member_articles=[articles[j] for j in members])


def mark_lead_story(articles: List[dict], story: Optional[LeadStory]) -> int:
    """Write the lead story's size on its members. Returns members marked.

    ``story_outlets`` and ``story_breadth_lead`` are RAISED, never lowered,
    so the listing label (``engine.story_breadth.listing_tag``), the
    running-story note (``engine.story_recurrence.LIVE_MIN_OUTLETS``) and the
    broad-story lints read the story at the size the looser match found.
    ``lead_story`` marks membership for the full-text fetch and the prompt's
    fact block.
    """
    if story is None:
        return 0
    lead_title = str(articles[story.seed].get("title") or "")
    for art in story.member_articles:
        art["lead_story"] = True
        if int(art.get("story_outlets") or 0) < story.outlets:
            art["story_outlets"] = story.outlets
            art["story_breadth_lead"] = lead_title
    return len(story.members)


def hook_outlets_today(hook: str, articles: Sequence[dict], tokens: StoryTokens) -> int:
    """How many outlets carry the HOOK's story in today's listing.

    The largest ``story_outlets`` among listed articles that share
    MIN_SHARED story tokens with the hook line, the outlets the article's own
    breadth count already vouches for. 0 when nothing matches.
    """
    probe = tokens.tokens(hook or "")
    if len(probe) < MIN_SHARED:
        return 0
    best = 0
    for art in articles:
        n = int(art.get("story_outlets") or 0)
        if n <= best:
            continue
        if len(probe & tokens.tokens(str(art.get("title") or ""))) >= MIN_SHARED:
            best = n
    return best


def render_lead_story_block(story: Optional[LeadStory], positions: dict) -> str:
    """The fact line naming today's most-carried story for the digest prompt.

    A fact about the fetch, never an instruction (Oct 24 2026: a prompt-block
    label states a fact). ``positions`` maps ``id(article)`` to its 1-based
    number in the rendered listing; a member no longer listed (the stale gate
    dropped it) is left out, and members that carry full text are named.
    """
    if story is None:
        return ""
    listed = sorted(positions[id(a)] for a in story.member_articles if id(a) in positions)
    if not listed:
        return ""
    full = sorted(positions[id(a)] for a in story.member_articles
                  if id(a) in positions and a.get("full_text"))
    names = ", ".join(story.outlet_names[:12])
    more = len(story.outlet_names) - 12
    if more > 0:
        names += f" and {more} more"
    entries = _number_list(listed)
    text_line = (f" Full article text is printed under {_number_list(full)}."
                 if full else "")
    return (
        "TODAY'S MOST-CARRIED STORY (a fact about today's fetch): "
        f"{story.outlets} outlets in the list above carry one story — {names}. "
        f"Its entries in the list: {entries}.{text_line}"
    )


def _number_list(numbers: Sequence[int]) -> str:
    """``"3"``, ``"3 and 7"``, ``"3, 7 and 12"`` (entries are numbered
    ``N.`` in the listing)."""
    items = [str(n) for n in numbers]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _domain(url: str) -> str:
    from urllib.parse import urlsplit
    host = urlsplit(url or "").netloc.lower()
    return host[4:] if host.startswith("www.") else host


def measure_lead_item(digest: str, story: Optional[LeadStory], tokens: StoryTokens) -> dict:
    """How the digest told the day's lead story (the register entry
    ``flagship-lead-depth-2026-12-28`` reads these per episode).

    ``lead_item_is_lead``: item 1 of the first numbered list cites one of the
    lead's member URLs or its headline shares MIN_SHARED story tokens with a
    member's headline; ``lead_told_at``: the first item that does (0 = none);
    ``lead_item_outlets_cited``: distinct domains on item 1's Source lines;
    ``lead_item_words``: item 1's words without URLs or Source tails. An
    instrument only: nothing here changes the digest. ``{}`` with no story.
    """
    if story is None or not digest:
        return {}
    from engine.digest_lint import _NUMBERED_ITEM_RE, _prose, items, sections, urls_in

    numbered: List[str] = []
    for _title, body in sections(digest):
        run = [b for b in items(body) if _NUMBERED_ITEM_RE.match(b.splitlines()[0])]
        if run:
            numbered = run
            break
    if not numbered:
        return {"lead_item_is_lead": 0, "lead_told_at": 0,
                "lead_item_outlets_cited": 0, "lead_item_words": 0}
    member_urls = {str(a.get("url") or "").rstrip("/") for a in story.member_articles} - {""}
    member_tokens = [tokens.tokens(str(a.get("title") or "")) for a in story.member_articles]

    def _is_lead(block: str) -> bool:
        if any(u.rstrip("/") in member_urls for u in urls_in(block)):
            return True
        head = tokens.tokens(re.sub(r"[*_]", "", block.splitlines()[0]))
        return any(len(head & mt) >= MIN_SHARED for mt in member_tokens)

    told_at = next((k for k, b in enumerate(numbered, 1) if _is_lead(b)), 0)
    first = numbered[0]
    return {
        "lead_item_is_lead": 1 if told_at == 1 else 0,
        "lead_told_at": told_at,
        "lead_item_outlets_cited": len({_domain(u) for u in urls_in(first)} - {""}),
        "lead_item_words": len(_prose(first).split()),
    }


def lead_kept(original: str, retry: str, story: Optional[LeadStory],
              tokens: StoryTokens) -> bool:
    """False when a regeneration moved the day's most-carried story off item 1.

    The structural retry regenerates the whole digest to repair one defect —
    a missing story, an empty section, a retold hook — and nothing asks it to
    change the lead. Dec 28 2026 rehearsal: SpaceX's retry, sent back for a
    three-outlet launch story, led on a five-day-old Starship flight from
    three rehash articles, told the six-outlet story of the day at item 5,
    and still left the launch story out. True when there is no lead story,
    when the original did not tell it at item 1, or when the retry still does.
    """
    if story is None:
        return True
    if not measure_lead_item(original, story, tokens).get("lead_item_is_lead"):
        return True
    return bool(measure_lead_item(retry, story, tokens).get("lead_item_is_lead"))

