"""Share prices on the public site: one switch, off until a licensed source.

Dec 25 2026 (operator): the site shows share prices only from a source
licensed for display, and none is connected. Until one is, it leaves out the
front page's strip and flagship quotes,
the pill on the Tesla and SpaceX pages, both dashboards' price panels, the
price line that opened a Tesla article, MAG 7's "The Tape", the quote that
opens SpaceX's "Market Watch", and the price tiles in the emails.

**To bring them back:** set ``PRICES_LICENSED = True`` here once a licensed
source fills the files the pages read (``api/tsla.json``, ``api/spcx.json``,
``api/mag7_quotes.json``, ``api/tesla_dashboard.json``) and the markets route.
Templates read the switch as ``prices_licensed``; while it is off the pages
carry no quote markup and no script that asks for one.

What this does NOT touch: what a show says aloud, a story that reports a price
as news, and Modern Investing's simulated-trade record.
"""
from __future__ import annotations

import re

#: THE switch. One line, one meaning: may a Nerra page show a share price?
PRICES_LICENSED = False

#: The Tesla digest's own quote line ("**REAL-TIME TSLA price:** $393.52 ▼
#: $0.50 (0.1%)"), and the HTML table one old episode carries instead of it.
_TSLA_LINE_RE = re.compile(
    r"^\s*\W{0,3}\s*\*\*(?:REAL-TIME\s+)?TSLA\s+(?:today|price)\s*:?\s*\*\*"
    r"|^\s*<table\b.*\bTSLA today</div>", re.IGNORECASE)
#: MAG 7's reader-only line of seven closes, a section of its own.
_TAPE_HEADING_RE = re.compile(r"^\s*#{1,6}\s+\**The Tape\**:?\s*$", re.IGNORECASE)
_WATCH_HEADING_RE = re.compile(r"^\s*#{1,6}\s+\**Market Watch\**:?\s*$", re.IGNORECASE)
#: SpaceX's Market Watch opens on the quote the code handed the writer. Only a
#: sentence in that exact place is a quote display; the rest of the section
#: is news and stays. (A full stop inside a number does not end a sentence.)
_SPCX_SENTENCE_RE = re.compile(
    r"^\s*SPCX\s+(?:is|was|closed|opened|ended|finished|traded|last\s+traded)\b"
    r"(?=(?:[^.]|\.(?=\d))*(?:\d|dollars))"
    r"(?:[^.]|\.(?=\d))*\.(?=\s|$)\s*", re.IGNORECASE)
_HEADING_RE = re.compile(r"^\s*#{1,6}\s+\S")
_RULE_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|[━─═]{3,})\s*$")


def prices_shown() -> bool:
    """May a page, feed card or email display a share price right now?"""
    return bool(PRICES_LICENSED)


def strip_quote_displays(md: str) -> str:
    """A digest's markdown without the quote displays the pipeline put in it.

    Unchanged when prices are licensed. The committed digest keeps every line
    (the shows read it); this is applied where a page or an email is drawn.
    ``_macros.html.j2``'s ``quote_filter_js`` is the same walk for the
    summaries page, whose script draws the cards from the JSON itself.
    """
    if prices_shown() or not md:
        return md
    lines = md.split("\n")
    out: list = []
    in_tape = False
    watch = False  # the next line with text is the first of Market Watch
    for i, line in enumerate(lines):
        if in_tape:
            if not (_HEADING_RE.match(line) or _RULE_RE.match(line)):
                continue
            in_tape = False
        if _TAPE_HEADING_RE.match(line):
            in_tape = True
            continue
        if _TSLA_LINE_RE.match(line):
            continue
        if _WATCH_HEADING_RE.match(line):
            watch = True
            out.append(line)
            continue
        if watch and line.strip():
            watch = False
            rest = _SPCX_SENTENCE_RE.sub("", line, count=1)
            if rest != line:
                if rest.strip():
                    out.append(rest)
                elif not _sourced_text_follows(lines[i + 1:]):
                    # Nothing but the quote was in the section: the heading
                    # goes too, and a sign-off below it closes the article.
                    while out and not out[-1].strip():
                        out.pop()
                    out.pop()
                    out.append("")
                continue
        out.append(line)
    return "\n".join(out)


def _sourced_text_follows(lines: list) -> bool:
    """True when the section goes on with a story (one that links a source)."""
    for line in lines:
        if _HEADING_RE.match(line) or _RULE_RE.match(line):
            return False
        if "http" in line:
            return True
    return False
