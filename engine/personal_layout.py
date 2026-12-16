"""Nerra Personal: lead with what is theirs, then spread it through the
edition (Dec 16 2026, operator-directed).

Patrick's brief: the edition should open on the key item from EVERY
personal setting, then bring the rest of each one back in between the
shows, so the whole episode feels like theirs rather than a block of
personal material at the top followed by a stack of shows.

Before this, the show format spoke every researched piece whole and back
to back after the greeting (city briefs, commute, topics, sports,
markets), then ran the shows. Now, in the show format:

* **Your morning** — right after the greeting (and the rundown), one
  short piece with the KEY ITEM of each setting: the first sentence of
  each city brief (the measured weather, when it is on), the commute, the
  topics round-up, the sports and the markets minute, each turned to in a
  few fixed words.
* **The rest comes back between the shows.** What is left of each piece
  is spoken in a gap between two shows, just before Mira's hand-off, with
  a few fixed words saying which setting it is. The commute is the
  exception: it is about this morning's trip, so its rest follows Your
  morning at once.

No model call and no new words from a model: the key item is the piece's
own first sentence and the rest is the piece's own remaining sentences,
so nothing is said twice and nothing is invented. A piece too short to
split is spoken whole in Your morning; a piece whose first sentence is too
long to be a headline is spoken whole in its gap.

The classic format (``--format classic``) is untouched.

Guards: ``tests/test_personal_layout_2026_12_16.py``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Sequence, Tuple

#: A piece at or under this many words is a headline on its own.
WHOLE_HEADLINE_MAX_WORDS = 30
#: The first sentence is a headline only inside these bounds.
LEAD_WORDS = (4, 45)
#: A rest shorter than this is not worth its own moment: it stays with
#: the headline.
MIN_REST_WORDS = 10

MORNING_CHAPTER_TITLE = "Your morning"
MORNING_OPENER = "First, what's yours this morning."
MORNING_CLOSER = "More on each of those as we go."

#: Kinds, in the order Your morning takes them.
KINDS = ("local", "commute", "topics", "sports", "markets")

#: Abbreviations a sentence never ends on ("St. Louis", "Dr. Ng").
_ABBREV = {"st", "mr", "mrs", "ms", "dr", "jr", "sr", "vs", "no", "mt",
           "ft", "inc", "ltd", "co", "corp", "dept", "gov", "gen", "sen",
           "rep", "prof", "approx", "est", "fig", "jan", "feb", "mar", "apr",
           "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"}
_BOUNDARY_RE = re.compile(r"([.!?][\"”’)]?)\s+(?=[\"“(]?[A-Z0-9])")


def split_sentences(text: str) -> List[str]:
    """Sentences of spoken prose. A full stop after a known abbreviation or
    a single capital letter ("U.S.", "J. K.") is not a boundary."""
    text = " ".join((text or "").split())
    if not text:
        return []
    out: List[str] = []
    start = 0
    for m in _BOUNDARY_RE.finditer(text):
        end = m.end(1)
        before = text[start:m.start(1)].rsplit(" ", 1)[-1]
        word = before.rstrip(".").lower()
        if m.group(1).startswith(".") and (
                word in _ABBREV or re.fullmatch(r"(?:[a-z]\.)*[a-z]", word)):
            continue
        out.append(text[start:end].strip())
        start = m.end()
    tail = text[start:].strip()
    if tail:
        out.append(tail)
    return out


def split_lead(text: str) -> Tuple[str, str]:
    """(headline, rest) of one piece. ``("", text)`` when the first
    sentence is no headline; ``(text, "")`` when the piece is short enough
    to be one."""
    text = " ".join((text or "").split())
    words = len(text.split())
    if not text:
        return "", ""
    if words <= WHOLE_HEADLINE_MAX_WORDS:
        return text, ""
    sentences = split_sentences(text)
    if len(sentences) < 2:
        return "", text
    lead = sentences[0]
    rest = " ".join(sentences[1:])
    lo, hi = LEAD_WORDS
    if not lo <= len(lead.split()) <= hi:
        return "", text
    if len(rest.split()) < MIN_REST_WORDS:
        return text, ""
    return lead, rest


@dataclass(frozen=True)
class Item:
    """One personal piece as the builder made it."""

    key: str          # piece key: local_1, commute, topics, sports, markets
    kind: str         # one of KINDS
    title: str        # its chapter title ("Your Vancouver brief", …)
    text: str
    label: str = ""   # the place, for a city brief


@dataclass(frozen=True)
class Detail:
    """The rest of a piece, and where it plays: gap 0 is right after Your
    morning; gap N is just before the hand-off into show N+1."""

    key: str
    title: str
    text: str
    gap: int


@dataclass
class Layout:
    morning: str = ""
    details: List[Detail] = field(default_factory=list)
    #: Piece keys Your morning covers, in order.
    covered: List[str] = field(default_factory=list)

    def at_gap(self, gap: int) -> List[Detail]:
        return [d for d in self.details if d.gap == gap]


def _turn(kind: str, label: str) -> str:
    """Mira's few fixed words turning to a setting in Your morning."""
    if kind == "local":
        return f"In {label}." if label else "Where you are."
    return {"commute": "On your commute.", "topics": "On your topics.",
            "sports": "Your sports.", "markets": "Your markets."}.get(kind, "")


def _back(kind: str, label: str) -> str:
    """The few fixed words bringing a setting back between shows."""
    if kind == "local":
        return f"Back to {label} for a moment." if label else "Back to where you are."
    return {"commute": "More on your commute.",
            "topics": "Back to your topics.",
            "sports": "More from the sports you follow.",
            "markets": "Back to your markets."}.get(kind, "")


#: The markets minute's own label (engine.personal_edition.build_markets_line).
MARKETS_LABEL = "Your markets minute:"
#: Stocks the markets headline names; the rest come back later.
MARKETS_HEADLINE_STOCKS = 2


def _strip_opener(kind: str, text: str) -> str:
    """A piece's own label, which Your morning's turn already says."""
    if kind == "sports":
        from engine.personal_sports import SEGMENT_OPENER
        if text.startswith(SEGMENT_OPENER):
            return text[len(SEGMENT_OPENER):].strip()
    if kind == "markets" and text.startswith(MARKETS_LABEL):
        rest = text[len(MARKETS_LABEL):].strip()
        return rest[:1].upper() + rest[1:]
    return text


def _split_markets(body: str) -> Tuple[str, str]:
    """The markets minute is one list of stocks then one closing line: the
    headline is its first stocks, the rest is the others and the line."""
    sentences = split_sentences(body)
    if not sentences:
        return "", ""
    stocks = sentences[0].rstrip(".").split("; ")
    tail = " ".join(sentences[1:])
    n = MARKETS_HEADLINE_STOCKS
    if len(stocks) <= n + 1:
        return body, ""
    lead = "; ".join(stocks[:n]) + "."
    rest = "; ".join(stocks[n:]) + "." + (f" {tail}" if tail else "")
    return lead, rest


def plan_layout(items: Sequence[Item], segment_count: int) -> Layout:
    """Your morning and where each rest plays. ``segment_count`` is the
    number of shows (gaps = shows - 1, at least one)."""
    gaps = max(1, segment_count - 1)
    order = {k: i for i, k in enumerate(KINDS)}
    ranked = sorted(items, key=lambda it: order.get(it.kind, len(KINDS)))
    heads: List[str] = []
    covered: List[str] = []
    opening: List[Detail] = []
    later: List[Item] = []
    rests: Dict[str, str] = {}
    for it in ranked:
        body = _strip_opener(it.kind, it.text)
        lead, rest = (_split_markets(body) if it.kind == "markets"
                      else split_lead(body))
        if lead:
            heads.append(f"{_turn(it.kind, it.label)} {lead}".strip())
            covered.append(it.key)
        if rest:
            if lead:
                rests[it.key] = f"{_back(it.kind, it.label)} {rest}"
            elif it.kind in ("sports", "markets"):
                rests[it.key] = it.text          # it carries its own label
            else:
                rests[it.key] = f"{_turn(it.kind, it.label)} {it.text}"
            if it.kind == "commute":
                # About this morning's trip: it cannot wait for a gap.
                opening.append(Detail(it.key, it.title, rests[it.key], 0))
            else:
                later.append(it)
    details = list(opening)
    for i, it in enumerate(later):
        details.append(Detail(it.key, it.title, rests[it.key], (i % gaps) + 1))
    morning = ""
    if heads:
        tail = [MORNING_CLOSER] if later else []
        morning = " ".join([MORNING_OPENER] + heads + tail)
    return Layout(morning=morning, details=details, covered=covered)


def gap_seconds(layout: Layout, durations: Dict[str, float]) -> Dict[int, float]:
    """Seconds of detail audio in each gap (for the rundown's times)."""
    out: Dict[int, float] = {}
    for d in layout.details:
        out[d.gap] = out.get(d.gap, 0.0) + durations.get(f"detail_{d.key}", 0.0)
    return out


__all__ = [
    "Detail",
    "Item",
    "KINDS",
    "Layout",
    "MORNING_CHAPTER_TITLE",
    "gap_seconds",
    "plan_layout",
    "split_lead",
    "split_sentences",
]
