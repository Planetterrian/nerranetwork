"""Output sanitizer for newsletter bodies.

Two layers of defense against LLM scaffold leaks ending up in subscribers'
inboxes (the May 2 daily emails shipped with literal labels like
``**HOOK:**``, ``**Date:**``, ``**Theme:**``, ``ЗАГОЛОВОК:``,
``**The Surprising Truth:**`` and box-drawing horizontal rules).

Public API:

  - ``scrub_scaffold(text)`` — soft layer; strips every known label /
    box-rule / production-note artefact from the rendered body before it
    reaches the email wrapper. Idempotent.

  - ``find_scaffold_leaks(text) -> list[str]`` — hard layer; returns the
    list of patterns that survived ``scrub_scaffold``. Caller raises
    ``ScaffoldLeakError`` to block-send.

  - ``ScaffoldLeakError`` — raised by ``send_show_newsletter`` when leaks
    are detected after scrubbing. Operator surfaces this via the run
    log so a human can fix the prompt or extend the blocklist.

The patterns are also exposed as ``SCAFFOLD_PATTERNS`` so tests can
assert coverage when new labels appear in the LLM output.
"""

from __future__ import annotations

import logging
import re
from typing import List, Pattern, Tuple

logger = logging.getLogger(__name__)


class ScaffoldLeakError(RuntimeError):
    """Raised when the post-scrub body still contains LLM scaffold.

    Attributes
    ----------
    leaks:
        List of human-readable descriptions of what survived. Includes
        the matched substring (truncated to 80 chars) so the operator
        can locate the offender in the digest source.
    """

    def __init__(self, leaks: List[str]) -> None:
        self.leaks = leaks
        joined = "\n  - ".join(leaks)
        super().__init__(
            f"Newsletter body contains LLM scaffold leaks "
            f"(blocking send):\n  - {joined}"
        )


# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

# Each entry: (compiled-regex, replacement-string, human-readable-name).
# Replacement defaults to "" — patterns matched against the whole label
# line including the trailing newline, so removing the line outright
# usually works. Some labels are part of an editorial section header
# we want to keep but strip the "label:" prefix from — those use a
# replacement that preserves the content after the colon.
#
# Order matters: more specific patterns run first so a generic
# fallback doesn't eat a structured one.

# Bracketed production-notes blocks — strip wholesale. Several Russian
# prompts end production notes with a heading line that's inadvertently
# emitted ("[PRODUCTION NOTES — DO NOT READ ALOUD]" ... continues into
# the script body even though the whole block was meant to be silent).
_RAW_RULES: List[Tuple[str, str, str]] = [
    # Inline bracketed production-notes paragraphs the LLM sometimes
    # echoes back after the closing bracket. Catches both English and
    # Russian variants; the closing token is `[END PRODUCTION NOTES]`.
    (
        r"\[PRODUCTION NOTES[^\]]*\][\s\S]*?\[END PRODUCTION NOTES\]\s*",
        "",
        "production-notes block",
    ),
    # Tesla / generic single-line labels at the top of a daily digest.
    # Match the whole line including a trailing newline.
    (r"(?im)^\s*\*\*HOOK:\*\*\s*", "", "**HOOK:**"),
    # **TITLE:** is a whole-line strip, unlike **HOOK:** (whose text doubles
    # as the content lead): the short display title is pure metadata
    # (offshore_north v2 prompt) and must vanish entirely from body text.
    (r"(?im)^\s*\*{0,2}TITLE:\*{0,2}[^\n]*\n?", "", "**TITLE:** line"),
    (r"(?im)^\s*\*\*Date:\*\*[^\n]*\n?", "", "**Date:** line"),
    (r"(?im)^\s*\*\*Theme:\*\*[^\n]*\n?", "", "**Theme:** line"),
    (r"(?im)^\s*\*\*Episode:\*\*[^\n]*\n?", "", "**Episode:** line"),
    # Russian (Cyrillic) header label — same role as **HOOK:**
    (r"(?im)^\s*\*\*ЗАГОЛОВОК:\*\*\s*", "", "**ЗАГОЛОВОК:**"),
    (r"(?im)^\s*\*\*ТЕМА:\*\*\s*", "", "**ТЕМА:**"),
    # Tesla First Principles — keep the section but strip the labeled
    # bullets, leaving prose paragraphs.
    (
        r"(?im)^\s*\*\*The Surprising Truth:\*\*\s*",
        "",
        "**The Surprising Truth:**",
    ),
    (
        r"(?im)^\s*\*\*The Fundamental Question:\*\*\s*",
        "",
        "**The Fundamental Question:**",
    ),
    (r"(?im)^\s*\*\*The Data Says:\*\*\s*", "", "**The Data Says:**"),
    (r"(?im)^\s*\*\*The Tesla Approach:\*\*\s*", "", "**The Tesla Approach:**"),
    (r"(?im)^\s*\*\*The Bottom Line:\*\*\s*", "", "**The Bottom Line:**"),
    # Prompt-template instruction headers occasionally echoed verbatim.
    # These are the worst kind of leak: pure prompt scaffold the LLM
    # mistakenly mirrored into the output. Strip the entire line
    # (including any trailing instruction text on the same line).
    (
        r"(?im)^\s*\*\*TOPIC SELECTION:\*\*[^\n]*\n?",
        "",
        "**TOPIC SELECTION:** ... line",
    ),
    (
        r"(?im)^\s*\*\*TOPIC FRESHNESS\b[^\n]*\n?",
        "",
        "**TOPIC FRESHNESS:** ... line",
    ),
    (
        r"(?im)^\s*\*\*WHAT TO SKIP\b[^\n]*\n?",
        "",
        "**WHAT TO SKIP:** ... line",
    ),
    (
        r"(?im)^\s*\*\*LENGTH TARGET\b[^\n]*\n?",
        "",
        "**LENGTH TARGET:** ... line",
    ),
    # Tesla Short Spot ``**Catchy Title: <real title>...**`` — the LLM
    # mirrored the prompt's placeholder ``Catchy Title:`` instead of
    # replacing it with an actual title. Strip the placeholder prefix
    # but keep the real title that follows. Capture group 1 is the
    # rest of the bold line (the title + dateline + source).
    (
        r"(?im)\*\*\s*Catchy Title:\s*([^*\n]+?)\s*\*\*",
        r"**\1**",
        "**Catchy Title: ...**",
    ),
    # M&AB / Russian-language-show labels.
    (r"(?im)^\s*\*\*What's Cool Today:\*\*\s*", "", "**What's Cool Today:**"),
    (r"(?im)^\s*\*\*What's today's hot story:\*\*\s*", "", "**What's today's hot story:**"),
    (
        r"(?im)^\s*\*\*Vocabulary List \([^)]+\):\*\*\s*",
        "",
        "**Vocabulary List (..):**",
    ),
    (r"(?im)^\s*\*\*Memory hook:\*\*\s*", "", "**Memory hook:**"),
    # Stray tagline echoed by the X-takeover prompt.
    (
        r"(?im)^\s*🎙️\s*Tesla X Takeover\s*-\s*What's breaking in the Tesla world today!\s*\n?",
        "",
        "Tesla X Takeover subtitle",
    ),
    # First-principles intro tagline that Grok still echoes on TST.
    (
        r"(?im)^\s*🧠\s*Tesla First Principles\s*-\s*Cutting Through the Noise\s*\n?",
        "",
        "First Principles subtitle",
    ),
    # Source attribution leaks. The fetcher attaches a real URL but the
    # LLM occasionally outputs literal placeholder text instead.
    (r"(?im)^\s*Source:\s*General concept\s*\n?", "", "Source: General concept"),
    (r"\(full URL from pre-fetched:\s*[^)]*\)", "", "(full URL from pre-fetched: …)"),
    (r"\(full URL from pre[ -]?fetched\s*[^)]*\)", "", "(full URL from pre-fetched: variant)"),
    # MAB "Cool Stuff" title template used to end ``: Source Name`` — the
    # model echoed the literal placeholder (committed in MAB Ep056 + the
    # Ep057 retry). The prompt no longer carries it; this scrubs any that
    # already leaked or slip through (``Title:** Source Name`` / ``Title: Source Name``).
    (r"(?i)\s*:\*{0,2}\s*Source Name\b", "", "': Source Name' placeholder"),
    (r"(?im)^\s*\*{0,2}Source Name\*{0,2}\s*$", "", "bare 'Source Name' line"),
    # Digest FORMATTING templates show the Top News heading shape as the
    # literal ``1. **Title: Source Name**`` and the model periodically
    # reproduces the ``Title:`` label instead of substituting — SpaceX
    # shipped it on Ep55/57/58/60/66/68/70 (blog <li> items read
    # "Title: SpaceX knocks out 50th launch…"), DP Pod on Ep35. Strips
    # the label wherever a numbered/bulleted bold heading starts with it;
    # the headline text itself is untouched. (The Ep70 mutation — the
    # model substituting the PUBLISHER for the headline — cannot be
    # repaired here; that's the prompt-side fix.)
    (r"(?im)^(\s*(?:\d+\.|[-*•])?\s*\*\*)\s*Title\s*[:\-—]\s*", r"\1",
     "'**Title:' heading label"),
    # Tesla digest production-notes item names and template placeholders
    # (Sep 4 2026 flagship pass): Ep590 ended with the literal line
    # "Sign-off paragraph" (the checklist item name, rendered as a blog
    # paragraph); Ep584's Short Spot title carried the template's
    # ``: @username/Source`` / ``[@username](https://x.com/username)``
    # placeholder (a live link to x.com/username on the blog); and the
    # ``Source/Post:`` label shape rendered verbatim on 8/10 posts where
    # every other show writes ``Source:``.
    (r"(?im)^\s*\*{0,2}Sign-off paragraph\*{0,2}\s*\.?\s*$\n?", "",
     "'Sign-off paragraph' checklist echo"),
    (r"(?i)\s*\[@username\]\(https?://x\.com/username/?\)", "",
     "'[@username](https://x.com/username)' placeholder link"),
    (r"(?im)\s*[:\-—]\s*@username(?:/Source)?(?=\*{0,2}\s*$)", "",
     "': @username/Source' placeholder tail"),
    (r"(?im)\bSource/Post:", "Source:", "'Source/Post:' label"),
    # The digest FORMATTING block's ``### DEPTH OVER BREADTH (news items)``
    # instruction heading was reproduced as a real heading in 4/10 M&A
    # digests and rendered as an <h4> + TOC entry on 17 blog posts (Sep 4
    # 2026 flagship pass). The prompt no longer states it as a heading;
    # this scrubs any echo, with or without the "(news items)" tail.
    (r"(?im)^\s*#{1,6}\s*DEPTH OVER BREADTH\b[^\n]*\n?", "",
     "'### DEPTH OVER BREADTH' instruction heading"),
    # Story-recurrence annotations (Aug 2026, engine/story_recurrence.py)
    # are instruction text injected into the digest prompt's article
    # listing — if the model ever echoes one into the digest body, strip
    # the whole line before any reader surface sees it.
    (r"(?im)^\s*\[?ALREADY-COVERED NOTE\b.*(?:\n|$)", "",
     "'[ALREADY-COVERED NOTE' echo"),
    # Dec 4 2026: the running-story note (same module) and the breadth
    # label (engine/story_breadth.py) are prompt text too.
    (r"(?im)^\s*\[?RUNNING-STORY NOTE\b.*(?:\n|$)", "",
     "'[RUNNING-STORY NOTE' echo"),
    (r"\s*\[\d+ outlets carry this story today\]", "",
     "'[N outlets carry this story today]' echo"),
    # Nov 3 2026: the Tesla digest FORMATTING block's bracketed sign-off
    # placeholder ("[Brief 1-sentence sign-off inviting feedback at ...]")
    # was reproduced verbatim in two digests in fourteen days and reached
    # the blog (Ep643, Ep653). The prompt describes the sentence's shape
    # now; this scrubs any bracketed instruction line that still arrives.
    (r"(?im)^\s*\[(?:Brief|Add|Insert|Write|Include)\b[^\]\n]{0,160}\]\s*$\n?", "",
     "'[Brief ... sign-off ...]' bracketed instruction line"),
    # NOTE: box-drawing horizontal rules (━━━ / ─── / ═══) are NOT
    # scrubbed here — they're converted to proper ``<hr>`` separators
    # by ``engine.newsletter_body.replace_box_rules_with_hr`` in the
    # body-transform stage. Stripping them here would leave the
    # transform with nothing to convert. The pattern-coverage test
    # in ``tests/test_newsletter_sanitizer.py`` keeps the name in
    # the required-list so a future regression to "strip them
    # entirely" is caught.
]

SCAFFOLD_PATTERNS: List[Tuple[Pattern[str], str, str]] = [
    (re.compile(pat), repl, name) for pat, repl, name in _RAW_RULES
]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def scrub_scaffold(text: str) -> str:
    """Apply every blocklist substitution in order, return cleaned text.

    Idempotent — running this twice produces the same result as once.
    Empty / None input is a no-op.
    """
    if not text:
        return text
    out = text
    for pat, repl, _name in SCAFFOLD_PATTERNS:
        out = pat.sub(repl, out)
    # Collapse the 3+ blank lines a removed-line scrub can leave behind.
    out = re.sub(r"\n{4,}", "\n\n\n", out)
    return out


def find_scaffold_leaks(text: str) -> List[str]:
    """Return descriptions of every blocklist pattern still present.

    Used as the hard send-block: the operator runs ``scrub_scaffold``
    first (which removes everything we know how to fix automatically),
    then this function as a tripwire that catches anything which slipped
    through. A leak after scrubbing means the prompt regressed or a new
    label appeared — extend ``SCAFFOLD_PATTERNS`` and re-run.
    """
    if not text:
        return []
    leaks: List[str] = []
    for pat, _repl, name in SCAFFOLD_PATTERNS:
        m = pat.search(text)
        if m:
            sample = m.group(0).strip().replace("\n", " ")
            if len(sample) > 80:
                sample = sample[:77] + "..."
            leaks.append(f"{name}: {sample!r}")
    # Generic catch-all: any line that's literally `**Anything Capitalized:**`
    # at the start of a line is suspicious — but ONLY when nothing
    # follows on the next line.
    #
    # A bare `**Label:**` line followed by a bullet, a paragraph, a sub-
    # header, or any other content is a legitimate Markdown section
    # header — multiple show prompts define them deliberately:
    #
    #   Omni View    : ``**Questions to consider:**`` then ``- bullet``
    #   Modern Inv.  : ``**AI Analysis:**`` then ``- **Catalyst:** ...``
    #   Privet Rus.  : ``**Grammar Spotlight:**`` then prose paragraph
    #
    # The May 2026 send pipeline was hard-blocking those three shows
    # ("haven't seen buttondown newsletters lately" — operator) because
    # the regex didn't distinguish "header with content below" from
    # "orphaned scaffold leak."
    #
    # New behaviour: only flag a label as scaffold when the next
    # non-blank line is itself empty, another bare label, the end of the
    # text, or another structural divider (i.e. nothing real underneath
    # to render). A label with bullets / prose / a sub-header /
    # blockquote / code on the next non-blank line is a legitimate
    # section break and ships.
    bare_label = re.compile(r"(?m)^[ \t]*\*\*[A-Z][\w '-]{2,40}:\*\*[ \t]*$")
    lines = text.splitlines()
    for m in bare_label.finditer(text):
        # Find which line the match starts on so we can inspect what
        # comes after it. ``count`` is the line index of the label.
        line_idx = text[:m.start()].count("\n")
        # Scan forward for the next non-blank line.
        follower: str | None = None
        for nxt in lines[line_idx + 1:]:
            stripped = nxt.strip()
            if stripped:
                follower = stripped
                break
        # No follower at all → label is truly orphaned at end of text.
        is_orphan = follower is None
        # Follower is also a bare label → cluster of scaffolding.
        is_cluster = bool(
            follower and bare_label.fullmatch(follower)
        )
        if not (is_orphan or is_cluster):
            # A real follower (bullet, prose, sub-header) means this is
            # a legitimate section header, not scaffold. Skip.
            continue
        sample = m.group(0).strip()
        if len(sample) > 80:
            sample = sample[:77] + "..."
        leaks.append(f"bare-label line: {sample!r}")
    return leaks


def assert_clean(text: str) -> None:
    """Raise ``ScaffoldLeakError`` if any leaks remain after scrubbing.

    Convenience wrapper: scrub first, then check. The caller passes the
    *post-scrub* text to ``send_newsletter`` so the email goes out clean
    even if the assertion is ever silenced.
    """
    leaks = find_scaffold_leaks(scrub_scaffold(text))
    if leaks:
        raise ScaffoldLeakError(leaks)
