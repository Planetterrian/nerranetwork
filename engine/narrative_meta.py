"""Source bookkeeping said on air: the narrative shows' pipeline talk.

Dec 17 2026 (review of the thirty First Principles Daily and Unintended
Consequences episodes to Dec 16). The two story shows write from a numbered
list of research sources, and the scripts kept reading that list's
bookkeeping aloud: "Source 5 records that this batch method ..." (FPD Ep171,
three times), "The research sources supplied for this episode contain no
figures for the raw steel ..." (on nine of thirty FPD episodes, a whole
paragraph explaining that a ratio could not be computed), "I will not divide
a selling price by a floor the sources never itemized." A listener hears a
production note, not a story. The prompts now ban it by shape; this removes
what still gets through, deterministically, on narrative-mode shows only.

Two moves, both narrow:

1. A sentence whose subject is what the sources LACK — "the sources do not
   carry", "no research source states", "cannot be calculated from the
   given figures", "the sources we could check" — is removed whole. It
   carries no fact about the story; the fact is that the brief had nothing.
2. A numbered source ("Source 5", "source two") is renamed "one account",
   and "the (research) sources (supplied) for this episode" becomes "the
   record", so a sentence that DOES carry a fact keeps it.

Attribution to a named person or institution ("Bureau of Mines engineers
recorded ...") is untouched, and so is honest uncertainty about history
("contemporary documentation is thin") that does not name the pipeline's
sources. English only; the narrative shows are English.
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[\"'“A-Z])")

_NUMBERED = re.compile(
    r"\b[Ss]ource\s+(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve)\b")

_SOURCES_NP = (
    r"(?:the|these|our|no|any)\s+(?:(?:research|supplied|available|cited)\s+)?"
    r"sources?(?:\s+(?:supplied|provided|listed|given|available))?"
    r"(?:\s+(?:for|in)\s+(?:this|today'?s)\s+episode)?"
)

#: What the pipeline's sources lack, said on air (move 1).
_LACK = re.compile(
    r"(?:"
    + _SOURCES_NP
    + r"[^.?!]{0,60}?\b(?:do not|does not|don't|doesn't|did not|never|contain no|"
    r"carry no|give no|supply no|record no|list no|offer no|provide no|"
    r"lack|are silent|is silent)\b"
    r"|\bno\s+(?:research\s+)?source\s+(?:in [^.?!]{0,40}?)?(?:states|gives|carries|"
    r"records|lists|supplies|provides)\b"
    r"|\bnot\s+(?:stated|priced|itemi[sz]ed|given|recorded)\s+in\s+the\s+sources\b"
    r"|\bthe\s+sources\s+(?:we|I)\s+could\s+check\b"
    r"|\bcannot\s+be\s+(?:calculated|computed|assembled|built|pinned|stated|added)"
    r"\s+(?:from|with)\s+(?:the|these)\s+(?:given|supplied|research|sources|figures|"
    r"record|material)"
    r"|\bI will not (?:divide|invent|build|force)\b"
    r")",
    re.IGNORECASE,
)

#: "the research sources for this episode" carrying a fact (move 2).
_EPISODE_SOURCES = re.compile(
    r"\bthe\s+(?:research\s+)?sources(?:\s+supplied)?\s+(?:for|in)\s+this\s+episode\b",
    re.IGNORECASE,
)

_SKIP_LINE = re.compile(r"^\s*(?:#|```|Source:|\|)")


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:] if text else text


def _clean_line(line: str) -> Tuple[str, int]:
    prefix = ""
    m = re.match(r"^(\s*[A-Z][A-Za-z ]{0,20}:\s*)", line)
    if m:  # keep a "Patrick:" speaker label
        prefix, line = m.group(1), line[m.end():]
    kept, removed = [], 0
    for sent in _SENT_SPLIT.split(line):
        if not sent.strip():
            continue
        if _LACK.search(sent):
            removed += 1
            continue
        new = _NUMBERED.sub("one account", sent)
        new = _EPISODE_SOURCES.sub("the record", new)
        if new != sent:
            removed += 1
            new = _cap(new)
        kept.append(new)
    return prefix + " ".join(kept), removed


def strip_source_bookkeeping(script: str) -> Tuple[str, int]:
    """Remove or rename on-air talk about the pipeline's research sources.

    Returns ``(script, n)`` where ``n`` counts sentences dropped or renamed.
    A paragraph left empty is dropped with its line. Lines that carry a
    ``Source:`` tail, a header or a table are never touched.
    """
    if not script:
        return script, 0
    out, total = [], 0
    for line in script.split("\n"):
        if not line.strip() or _SKIP_LINE.match(line):
            out.append(line)
            continue
        new, n = _clean_line(line)
        total += n
        body = re.sub(r"^\s*[A-Z][A-Za-z ]{0,20}:\s*", "", new)
        if n and not body.strip():
            continue
        out.append(new)
    return "\n".join(out), total


# ---------------------------------------------------------------------------
# The lesson, read (Jan 2 2027)
# ---------------------------------------------------------------------------
#
# The audit's Repetitive on the two story shows is, half the time, the
# lesson: the case summed up once more before the question. Two instructions
# asked for it. The brief was told to tie each principle to the case "by
# naming its actor and its measure", and 24 of 32 December briefs of
# Unintended Consequences opened the lesson on a sentence of recap; the
# script was told the lesson runs 100 to 160 words while the brief's runs
# about 70 (First Principles: the spoken lesson ran 1.4 times its brief).
# Both instructions are gone. This reads a brief's lesson so the change can
# be counted; it changes nothing.

_LESSON_HEAD = re.compile(r"^#{2,3}[^\n]*\bLesson\b[^\n]*\n(.*?)(?=^#{2,3} |\Z)", re.S | re.M)
#: A sentence a listener can act on: it asks, or says what to check.
_CHECK = re.compile(
    r"\?|\b(?:ask|asks|asking|check|checks|whether|look for|watch|test|question|can|should|would|insist|"
    r"demand|require)\b", re.IGNORECASE)


def lesson_sentences(brief: str) -> List[str]:
    """The sentences of a narrative brief's lesson segment, or []."""
    found = _LESSON_HEAD.search(brief or "")
    if not found:
        return []
    return [s for s in _SENT_SPLIT.split(" ".join(found.group(1).split())) if s.strip()]


def lesson_opens_on_the_case(brief: str) -> Optional[bool]:
    """Whether the lesson's first sentence tells the case again instead of
    saying what a listener can check or ask. None when there is no lesson."""
    sentences = lesson_sentences(brief)
    return None if not sentences else not _CHECK.search(sentences[0])
