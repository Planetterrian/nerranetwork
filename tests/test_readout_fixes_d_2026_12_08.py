"""Dec 8 2026 readout fixes (letter d).

1. story-breaks-2026-10-13: a one-line story that opens a NEW SECTION gets a
   beat even between one-liners (Prediction Markets Ep069 had two beats for
   ten stories), and such a beat is only ever added, never moves another.
2. review-24h-2026-10-18: ``drop_empty_sections`` removes the two empty
   shapes that shipped through Nov 28 — Tesla's bare ``## Short Spot`` over
   ``### Tesla First Principles`` (a digest whose top level is ``###``) and
   a ``### … Deep Dive`` heading over a ``---`` rule and the closing line
   (Planetterrian Ep235/239/248, Fascinating Frontiers Ep267).
"""

from engine import story_breaks as sb
from engine.absence_sentences import drop_empty_sections


# ---------------------------------------------------------------------------
# 1. Section turns between one-line stories
# ---------------------------------------------------------------------------

_DIGEST = """# Markets Daily
> **Hook line.**

### Top Story
**Alpha regulator taxes venues ahead of a court fight**
The alpha regulator moved to tax venues across nine states while the supreme court weighs federal preemption of the contracts. Source: [a.com](https://a.com/1)

### The Ecosystem
**Bravo lawmakers propose a betting ban for officials**
Bravo lawmakers proposed barring officials, judges and their staff from trading event contracts on any registered venue. Source: [b.com](https://b.com/1)

**Charlie venue limits users in Utah to closing trades**
Charlie venue now limits Utah users to closing positions only after a state gaming warning letter. Source: [c.com](https://c.com/1)

### Also Today
**Delta survey finds clearing firms must invest heavily**
A delta survey of clearing firms finds members must invest heavily in margin systems before listing longer contracts. Source: [d.com](https://d.com/1)
"""

_SCRIPT = "\n".join([
    "This is Markets Daily, episode nine.",
    "Bravo lawmakers on officials, a Charlie venue limit in Utah and a delta survey of clearing firms come next.",
    "The alpha regulator wants to tax venues across nine states while the supreme court weighs federal preemption of the contracts.",
    "Bravo lawmakers proposed barring officials, judges and their staff from trading event contracts on any registered venue.",
    "Charlie venue now limits Utah users to closing positions only after a state gaming warning letter.",
    "A delta survey of clearing firms finds members must invest heavily in margin systems before listing longer contracts.",
    "That's Markets Daily for today.",
])


class TestSectionTurnBeats:
    def test_one_liners_get_a_beat_where_the_section_changes(self):
        lines = sb.script_lines(_SCRIPT)
        breaks = sb.story_boundary_lines(_SCRIPT, _DIGEST)
        # Line 1 is the map, line 2 the one-line lead. Top Story ->
        # Ecosystem (line 3) and Ecosystem -> Also Today (line 5) are section
        # turns; Bravo -> Charlie is a list under ONE heading and stays
        # without a beat.
        assert breaks == [3, 5], [lines[i][:40] for i in breaks]

    def test_a_section_turn_never_sits_next_to_another_beat(self):
        breaks = sb.story_boundary_lines(_SCRIPT, _DIGEST)
        assert all(b - a > 1 for a, b in zip(breaks, breaks[1:]))

    def test_weak_lines_are_never_a_section_turn(self):
        assert sb.SECTION_TURN_MIN_SCORE == 2 * sb.MIN_ASSIGN_SCORE


# ---------------------------------------------------------------------------
# 2. Empty sections
# ---------------------------------------------------------------------------

class TestEmptySectionShapes:
    def test_tesla_short_spot_over_a_sibling_heading_is_dropped(self):
        text = ("# Tesla Shorts Time\n\n### Top 12 News Items\n1. **Item** body. Source: x\n\n"
                "## Short Spot\n\n### Tesla First Principles\nProse paragraph.\n")
        out, n = drop_empty_sections(text)
        assert n == 1
        assert "## Short Spot" not in out
        assert "### Tesla First Principles\nProse paragraph." in out

    def test_a_digest_that_opens_on_h2_keeps_its_h3_children(self):
        text = ("# Nerra Daily\n\n## Today's rundown\n\n### Show A — story\nBody.\n\n"
                "### Show B — story\nBody.\n")
        out, n = drop_empty_sections(text)
        assert n == 0 and out == text

    def test_deep_dive_over_a_rule_and_the_closing_line_is_dropped(self):
        text = ("# Planetterrian Daily\n\n### Also Today\n**Item**\nBody. Source: x\n---\n---\n"
                "### Science Deep Dive: How modest sunlight changes bone\n---\n"
                "Today's findings show how small differences matter.\n")
        out, n = drop_empty_sections(text)
        assert n == 1
        assert "Deep Dive" not in out
        assert out.rstrip().endswith("Today's findings show how small differences matter.")

    def test_a_ruled_section_with_more_than_one_line_stays(self):
        text = ("# Show\n\n### Top\nBody.\n\n### Deep Dive: Topic\n---\n"
                "First paragraph of the essay.\n\nSecond paragraph of the essay.\n")
        out, n = drop_empty_sections(text)
        assert n == 0 and out == text

    def test_a_ruled_heading_with_one_line_before_another_heading_stays(self):
        text = ("# Show\n\n### Top\nBody.\n\n### Spotlight\n---\nOne line.\n\n"
                "### Market Watch\nPrice line.\n")
        out, n = drop_empty_sections(text)
        assert n == 0 and out == text
