"""Every story has a chapter, and its name stays on screen (Dec 28 2026).

A story with no chapter plays under the name of the story before it: in podcast
apps, in YouTube's chapter list, and in the label of the long videos. Most had a
headline over 80 characters, which titled nothing: 1,189 of the 5,740 stories
told since Nov 20 2026, one in three on AI Chips and Models & Agents. Three
smaller causes are guarded here too. Replayed over the last 14 episodes of every
show (391): 3,285 chapters became 3,721, and the share of the stories' words
under another story's name went from 15.9% to 4.3%, most of which is a lead
under its own spoken opening line.

Review: docs/reviews/video_pipeline_review_2026_12_28.md
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import story_body as sb  # noqa: E402
from engine.chapters import _brief_run_heads, _hook_title, parse_chapters  # noqa: E402
from engine.grok_imagine import extract_story_headlines  # noqa: E402
from engine.titles import (  # noqa: E402
    HEADLINE_CHAPTER_TITLE_MAX,
    HOOK_CHAPTER_TITLE_MAX,
    STORY_LABEL_MAX,
    STORY_LABEL_ROW_MAX,
    rundown_rows,
    story_label_rows,
)

LONG = ("Swedish supercomputer Sferical One launches for Ericsson, Saab, SEB and "
        "AstraZeneca members")
HOOK = ("Regulators fined the Arizona chip plant after its coolant spill reached the "
        "Salt River banks")

DIGEST = """# Test Show
> **{hook}**

### Top Story
{lead}

### Top News
1. **Samsung's second Taylor fab is lined up for November — TechPowerUp**
Samsung Austin Semiconductor said construction of the Taylor Fab 2 building starts in November. The building is one and a half times Fab 1. Source: https://example.com/b

2. **{long} — HPCwire**
Sweden launched the sovereign supercomputer Sferical One this week. Founding members include Ericsson, AstraZeneca, Saab and SEB. Source: https://example.com/c

3. **Langdao Silex shows a homegrown EUV laser source — TechPowerUp**
Chinese startup Langdao Silex demonstrated an extreme ultraviolet laser source rated above fifteen watts. Ninety percent of components are domestic. Source: https://example.com/d
"""

LEAD = ("The state environment agency fined the Arizona chip plant after coolant reached "
        "the Salt River banks. Inspectors measured glycol at three sites. "
        "Source: https://example.com/a")

SCRIPT = """{hook}.

This is Test Show, episode one.

The state environment agency fined the plant after coolant reached the Salt River banks.

Inspectors measured glycol at three sites along the river banks near the Arizona plant.

Samsung's second fab in Taylor has a construction start in November, Samsung Austin Semiconductor said.

The Taylor Fab 2 building is one and a half times the size of Fab 1.

Sweden launched the sovereign supercomputer Sferical One this week for its founding members.

Ericsson, AstraZeneca, Saab and SEB are the founding members of Sferical One in Sweden.

Langdao Silex, a Chinese startup, demonstrated an extreme ultraviolet laser source above fifteen watts.

Ninety percent of the Langdao Silex laser components are domestic, the startup said.

That's the show for today.
"""

MARKERS = [
    {"pattern": "This is Test Show", "title": "Introduction", "where": "start"},
    {"pattern": "That's the show", "title": "Closing", "where": "end"},
]


def _chapters(long=LONG, hook=HOOK, lead=LEAD, **kw):
    digest = DIGEST.format(hook=hook, long=long, lead=lead)
    script = SCRIPT.format(hook=hook)
    return script, parse_chapters(script, MARKERS, digest_text=digest,
                                  story_headlines=extract_story_headlines(digest), **kw)


class TestALongHeadline:
    def test_it_names_its_own_story_whole(self):
        assert 80 < len(LONG) <= HEADLINE_CHAPTER_TITLE_MAX
        script, chapters = _chapters()
        ch = next(c for c in chapters if c.title == LONG)
        assert script[ch.char_start:].startswith("Sweden launched the sovereign")
        before = chapters[chapters.index(ch) - 1]
        assert before.title.startswith("Samsung") and before.char_end == ch.char_start

    def test_one_past_the_limit_names_nothing_and_is_never_cut(self):
        longer = LONG + ", with a second machine ordered for Gothenburg"
        assert len(longer) > HEADLINE_CHAPTER_TITLE_MAX
        titles = [c.title for c in _chapters(long=longer)[1]]
        assert not any(t.startswith("Swedish") for t in titles), titles


class TestTheSpokenHook:
    """A long hook is a sentence: the story's own names come first, and it
    still beats a bare "Top Story"."""

    def test_it_replaces_only_the_bare_label(self):
        assert HOOK_CHAPTER_TITLE_MAX < len(HOOK) <= HEADLINE_CHAPTER_TITLE_MAX
        assert _chapters()[1][1].title == HOOK
        app = "Arizona Chip Plant Fined Over Coolant Spill"
        assert _chapters(lead_title=app)[1][1].title == app
        # A headline that beats a short hook beats a longer one too.
        head = "Arizona chip plant fined for coolant spill near river banks"
        own = f"**{head} — Local Paper**\n{LEAD}"
        assert _chapters(lead=own)[1][1].title == head

    @pytest.mark.parametrize("hook,title", [
        ("Regulators fined the plant.", "Regulators fined the plant"),
        ("Regulators fined a plant in the U.S.", "Regulators fined a plant in the U.S."),
        ("Is this trading or gambling?", "Is this trading or gambling?"),
    ])
    def test_it_loses_its_full_stop(self, hook, title):
        assert _hook_title(hook) == title


class TestARunOfOneSentenceStories:
    """Tesla Ep702 told three stories in a sentence each. Every one yielded to
    the next, so eighty words ran under the story before them."""

    def test_the_first_keeps_its_chapter_until_it_is_long_enough(self):
        starts = [0, 100, 116, 138, 158, 180]
        assert _brief_run_heads({100, 116, 138, 158}, starts, 300) == {100, 138}

    def test_one_short_story_still_yields_to_a_longer_one(self):
        """SpaceX Ep172, Nov 24 2026."""
        assert _brief_run_heads({100}, [0, 100, 117, 400], 500) == set()

    def test_a_last_one_too_short_to_stand_stays_with_the_one_before(self):
        assert _brief_run_heads({100, 120, 140}, [0, 100, 120, 140, 155], 300) == {100}


ONE_PARAGRAPH = """Regulators fined the Arizona chip plant after its coolant spill.

This is Test Show, episode one.

The state environment agency fined the plant after coolant reached the Salt River banks.

Inspectors measured glycol at three sites along the river banks near the Arizona plant.

{samsung}Samsung's second fab in Taylor has a construction start in November, Samsung Austin Semiconductor said, and the Taylor Fab 2 building is one and a half times the size of Fab 1.

{sweden}

AstraZeneca and SEB joined them as founding members of the sovereign supercomputer, and each one gets a share of its time.

Langdao Silex, a Chinese startup, demonstrated an extreme ultraviolet laser source above fifteen watts, and ninety percent of the components are domestic, the startup said on Friday.

That's the show for today.
"""
SWEDEN = ("Sweden launched the sovereign supercomputer Sferical One this week for Ericsson, "
          "Saab and other founding members.")
TOP_NEWS = {"pattern": "in the news today", "title": "Top News", "where": "any"}


def _one_paragraph(sweden=SWEDEN, samsung="", markers=MARKERS):
    script = ONE_PARAGRAPH.format(sweden=sweden, samsung=samsung)
    digest = DIGEST.format(hook="Regulators fined the Arizona chip plant after its coolant spill",
                           long=LONG, lead=LEAD)
    return script, parse_chapters(script, markers, digest_text=digest,
                                  story_headlines=extract_story_headlines(digest))


class TestAMarkerThatNamesTheNews:
    """MAG 7's "Top News" marker names its first section and is never spoken:
    218 words on a Microsoft discount ran under an Apple iOS fix (Ep092),
    because the section's chapter was taken to be there."""

    def test_a_block_chapter_that_is_not_there_covers_no_story(self):
        script, chapters = _one_paragraph(markers=MARKERS + [TOP_NEWS])
        ch = next(c for c in chapters if c.title == LONG)
        assert script[ch.char_start:].startswith(SWEDEN)

    def test_one_that_is_spoken_still_covers_its_short_stories(self):
        _s, chapters = _one_paragraph(samsung="In the news today, ",
                                      markers=MARKERS + [TOP_NEWS])
        titles = [c.title for c in chapters]
        assert "Top News" in titles and LONG not in titles


class TestAStoryThatOpensLikeAContinuation:
    """MAG 7 Ep085 opens a new story on "This is a second multi-year,
    multi-billion-dollar engagement", and Omni View Ep268 on "The Group of
    Twenty": 208 and 159 words under the story before them."""

    def test_two_lines_that_are_surely_its_own_open_a_chapter(self):
        opening = ("This is a sovereign supercomputer launched in Sweden this week, Sferical "
                   "One, for Ericsson, Saab and other founding members.")
        script, chapters = _one_paragraph(sweden=opening)
        ch = next(c for c in chapters if c.title == LONG)
        assert script[ch.char_start:].startswith(opening)

    def test_a_line_that_only_leans_that_way_does_not(self):
        """A pronoun and two shared words are the story before, still."""
        _s, chapters = _one_paragraph(sweden="It also sells to a founding customer in Sweden.")
        assert all(not c.opening.startswith("It also") for c in chapters)


class TestTheMapNamesNumberedThings:
    """24 of 347 maps name a Falcon 9, a GLP-1 drug or a Hardware 4 car. The
    digit hid them, so a chapter could start on the map (SpaceX Ep201: the
    Crew-13 title for seven seconds, then two minutes of that story under the
    Starship title)."""

    MAP = "Samsung's Taylor Fab 2 and a Falcon 9 from Vandenberg, then the laser."

    def test_no_chapter_starts_on_it(self):
        from engine.chapters import _is_opening_map, _looks_like_map
        assert _is_opening_map(self.MAP) and not _looks_like_map(self.MAP)
        # The digest's hook is the Samsung story; the script leads on the fine.
        digest = DIGEST.format(hook="Samsung's second fab in Taylor starts construction in "
                                    "November, Samsung Austin Semiconductor said on Friday",
                               long=LONG, lead=LEAD)
        script = SCRIPT.format(hook=HOOK).replace(
            "This is Test Show, episode one.\n",
            f"This is Test Show, episode one.\n\n{self.MAP}\n")
        chapters = parse_chapters(script, MARKERS, digest_text=digest,
                                  story_headlines=extract_story_headlines(digest))
        assert all(not c.opening.startswith("Samsung's Taylor Fab 2") for c in chapters)
        samsung = next(c for c in chapters if c.title.startswith("Samsung"))
        assert samsung.opening.startswith("Samsung's second fab in Taylor has")

    @pytest.mark.parametrize("line", [
        "A Super Heavy catch at the tower, Ship 43 still on orbit, and a station "
        "cooling-loop shutdown, then the engineering deep dive.",
        "After that oral-peptide trial, a breast-cancer association, GLP-1 side effects, "
        "and a tirzepatide strength finding, then this week’s spotlight on oxytocin.",
    ])
    def test_two_that_aired(self, line):
        from engine.chapters import _is_opening_map
        assert _is_opening_map(line)

    def test_a_lead_is_not_a_map(self):
        from engine.chapters import _is_opening_map
        assert not _is_opening_map("Tesla delivered 479,600 vehicles in the fourth quarter, "
                                   "Reuters reported, and the stock then fell 3 percent.")


class TestTheNameOnScreen:
    def test_any_chapter_title_is_shown_whole(self):
        assert STORY_LABEL_MAX == HEADLINE_CHAPTER_TITLE_MAX
        w = sb.StoryWindow(60.0, 120.0, LONG, shots=3)
        assert [t for _s, _e, t in sb.story_labels([w])] == [LONG]

    @pytest.mark.parametrize("text", [
        LONG, HOOK, "Short one", "",
        "Kenya approves $350 million rescue to get grounded planes flying as "
        "national airline faces $941 million debt overhaul",
        "Mitochondria-derived extracellular vesicles mediate Alzheimer's disease "
        "pathology through transmitting microglial Ggt1",
    ])
    def test_two_rows_at_most_and_every_word(self, text):
        rows = story_label_rows(text)
        assert " ".join(rows) == text and len(rows) == (0 if not text else
                                                        1 if len(text) <= STORY_LABEL_ROW_MAX else 2)
        assert all(len(r) <= STORY_LABEL_ROW_MAX + 6 for r in rows)

    def test_each_row_is_drawn_by_itself_and_they_come_and_go_together(self):
        from engine.video import _long_form_overlays_stage

        chain, _ = _long_form_overlays_stage("[v]", {"story_labels": [(10.0, 40.0, LONG)]})
        first, second = story_label_rows(LONG)
        assert chain.count("drawtext=") == 2 and "\n" not in chain
        assert f"text='{first}'" in chain and f"text='{second}'" in chain
        assert chain.count("between(t,10.00,40.05)") == 2
        assert "y=112:" in chain and "y=165:" in chain

    def test_the_coming_up_card_breaks_where_it_did(self):
        item = "a proposed rule on foreign grid equipment that reaches the Megapack line"
        assert rundown_rows(item) == ["a proposed rule on foreign grid",
                                      "equipment that reaches the Megapack line"]
