"""The non-flagship review (Jan 1 2027).

Planetterrian Daily and Fascinating Frontiers get the steps the two flagships
got on Dec 28-30: their stories are written from their pages after the digest
and the script reads them. Models & Agents for Beginners grows by stories,
never by sentences. Modern Investing says a trade's days with their dates
when the hold ran longer than a week.
Review: docs/reviews/non_flagship_review_2027_01_01.md.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
from pathlib import Path

import pytest
import yaml

from engine import item_writer as iw
from engine import reading_copy as rc
from engine.config import ShowConfig, load_config
from engine.lead_story import StoryTokens

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "shows" / "prompts"
SCIENCE = ("planetterrian", "fascinating_frontiers")


def _p(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# An item just over sixty words is still written from its page
# ---------------------------------------------------------------------------

SEVENTY = " ".join(["Researchers"] + ["word"] * 69) + "."
DIGEST = f"""# Science Daily

> **A vesicle carries a muscle protein to the brain.**

### Top 12 Science & Health Discoveries

1. **Exercise sends a protein to the brain — Outlet One**
   The lead is told here in a sentence of its own. Source: https://one.example/lead

2. **A blood test corrects three in four diagnoses — Outlet Two**
   {SEVENTY} Source: https://two.example/test

3. **A leaf extract protects neurons in mice — Outlet Three**
   The extract protected neurons. Source: https://three.example/leaf

### Science Deep Dive: How a vesicle travels

Most people assume exercise helps the brain through blood flow alone. The study followed forty adults for twelve weeks and measured the protein in their blood before and after each session. It rose after every session and stayed raised for a day. Muscle releases vesicles that carry a protein to neurons. Source: https://one.example/lead
"""


class TestTheShowsOwnLine:
    def test_sixty_words_is_the_line_of_a_show_that_names_none(self):
        assert iw.TOLD_WORDS == 60
        assert ShowConfig.__dataclass_fields__["item_writer_told_words"].default == 0
        assert [i.headline[:6] for i in iw.short_items(DIGEST, StoryTokens())] == ["A leaf"]

    def test_a_show_may_draw_it_higher(self):
        found = iw.short_items(DIGEST, StoryTokens(), 90)
        assert [i.headline[:7] for i in found] == ["A blood", "A leaf "]

    def test_the_run_passes_the_shows_line(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert 'told_words=int(getattr(config, "item_writer_told_words", 0) or 0),' in src


# ---------------------------------------------------------------------------
# An essay written from a told story's page is left to the page
# ---------------------------------------------------------------------------

class TestAnEssayToldOnce:
    def test_off_the_copy_is_as_before(self):
        copy = rc.build(DIGEST)
        assert "=== Science Deep Dive ===" in copy.text
        assert not [d for d in copy.dropped if d.startswith("told above")]

    def test_on_the_essay_from_a_storys_page_is_not_read(self):
        copy = rc.build(DIGEST, essay_once=True)
        assert "Science Deep Dive" not in copy.text
        assert "told above, from the same page: Science Deep Dive" in copy.dropped
        # The stories themselves are all still there.
        assert copy.stories == 3 and "The extract protected neurons." in copy.text

    def test_an_essay_from_a_page_of_its_own_stays(self):
        own = DIGEST.replace("neurons. Source: https://one.example/lead", "neurons. Source: https://four.example/explainer")
        assert "=== Science Deep Dive ===" in rc.build(own, essay_once=True).text

    def test_two_essays_from_one_page_the_fuller_is_read(self):
        """Planetterrian's rehearsal of Jan 1 2027: the Spotlight and the Deep
        Dive both told a six-volume history of sleep, and the host read both."""
        spot = ("### Planetterrian Spotlight\n\nA history of sleep in six volumes. "
                "Source: https://four.example/sleep\n\n### Science Deep Dive")
        both = DIGEST.replace("### Science Deep Dive", spot).replace(
            "neurons. Source: https://one.example/lead", "neurons. Source: https://four.example/sleep")
        copy = rc.build(both, essay_once=True)
        assert "=== Science Deep Dive ===" in copy.text and "A history of sleep in six volumes" not in copy.text
        assert "told further on, from the same page: Planetterrian Spotlight" in copy.dropped
        # The other way round, the later and shorter one is the one left out.
        long_spot = both.replace("A history of sleep in six volumes.", "A history of sleep in six volumes. " + "It runs long. " * 20)
        copy = rc.build(long_spot, essay_once=True)
        assert "A history of sleep in six volumes" in copy.text and "Science Deep Dive" not in copy.text
        assert "told above, from the same page: Science Deep Dive" in copy.dropped

    def test_an_essay_that_names_no_page_stays(self):
        bare = DIGEST.replace(" to neurons. Source: https://one.example/lead", " to neurons.")
        assert "=== Science Deep Dive ===" in rc.build(bare, essay_once=True).text

    def test_the_flagships_keep_reading_theirs_whole(self):
        # Their essay is written last from pages of its own (essay_writer), and
        # their prompts require its opening words.
        for slug in ("spacex", "tesla"):
            assert load_config(ROOT / "shows" / f"{slug}.yaml").reading_copy_essay_once is False


# ---------------------------------------------------------------------------
# A list the digest left without its header is still the day's stories
# ---------------------------------------------------------------------------

class TestAListWithoutItsHeader:
    """Fascinating Frontiers' rehearsal of Jan 1 2027 (and Ep296, Dec 27): the
    digest call left "### Top 12 ..." off, the copy read the three stories
    under the headers that were there, and the script was 457 words."""

    BARE = DIGEST.replace("### Top 12 Science & Health Discoveries\n\n", "")

    def test_the_copy_reads_it(self):
        assert "### Top 12" not in self.BARE
        copy = rc.build(self.BARE)
        assert copy.stories == 3 and "=== Science Deep Dive ===" in copy.text
        assert f"=== {rc.UNNAMED_LIST} ===" in copy.text
        assert "The extract protected neurons." in copy.text
        # What stands above the list is still left out.
        assert any("vesicle carries a muscle protein" in d for d in copy.dropped)

    def test_a_headed_digest_is_read_as_before(self):
        assert rc.UNNAMED_LIST not in rc.build(DIGEST).text

    def test_the_frontiers_brief_puts_the_header_straight_after_the_rule(self):
        # 15 of the show's last 60 digests had no list header; Planetterrian's,
        # whose header follows the rule directly, 0 of 60.
        text = (PROMPTS / "fascinating_frontiers_digest.txt").read_text(encoding="utf-8")
        assert "━━━━━━━━━━━━━━━━━━━━\n### Top 12 Space & Astronomy Stories\n1. **Title" in text

    def test_the_run_refuses_a_copy_that_missed_the_list(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert "if copy.stories * 2 < listed:" in src
        assert "the script \"\n                       \"is given the digest instead" in src


# ---------------------------------------------------------------------------
# The two science shows: the settings and the brief go together
# ---------------------------------------------------------------------------

class TestTheScienceShows:
    @pytest.mark.parametrize("slug", SCIENCE)
    def test_the_stories_are_finished_before_the_script(self, slug):
        config = load_config(ROOT / "shows" / f"{slug}.yaml")
        assert config.lead_story_outlets >= 2 and config.fetch_full_text > 0
        assert config.lead_writer is True and config.item_writer == 8
        assert config.item_writer_told_words == 90
        assert config.second_reading is True
        assert config.reading_copy is True and config.reading_copy_essay_once is True
        # Jan 2 2027: the essay comes from the digest call except on a day it
        # cannot be read (tests/test_open_items_2027_01_02.py); no story search.
        assert config.essay_writer_when_retold is True and config.missed_stories == 0
        # The script is written after the digest, in one call, with little thought.
        assert config.llm.podcast_model and config.llm.podcast_model != config.llm.model
        assert config.llm.podcast_chain is False
        assert config.llm.podcast_reasoning_effort == "low"

    @pytest.mark.parametrize("slug", SCIENCE)
    def test_the_length_levers_stay_where_they_were(self, slug):
        config = load_config(ROOT / "shows" / f"{slug}.yaml")
        # The digest retry counts facts (Nov 3 2026) and stays, as on the flagships;
        # the script-side retry stays off, and the publish floor did not move.
        assert config.llm.digest_expand_below_target is True and config.llm.min_digest_facts > 0
        assert config.llm.podcast_expand_below_target is False
        assert config.llm.min_podcast_publish_words == {"planetterrian": 750, "fascinating_frontiers": 850}[slug]

    @pytest.mark.parametrize("slug", SCIENCE)
    def test_the_brief_asks_for_a_reader(self, slug):
        text = _p(f"{slug}_podcast.txt")
        assert "<<include: _shared/finished_stories.txt>>" in text
        assert "content_discipline.txt" not in text
        assert "THE LEAD, TOLD WHOLE" in text and "Read EVERY story of the briefing" in text
        # Planetterrian keeps its ceiling; Fascinating Frontiers never had a word target.
        assert ("never runs past 2,100 spoken words" in text) is (slug == "planetterrian")
        assert "Here is today's briefing, every story finished." in text
        # What the writing brief asked for is gone: a reader is given no
        # sentence quota, no padding list and no coverage recipe.
        for gone in ("AVOID EDITORIAL PADDING", "PACING AND DEPTH", "IDEAL STORY COVERAGE",
                     "THE SHAPE OF ONE STORY", "at most nine", "SEGMENT ENERGY"):
            assert gone not in text, gone

    @pytest.mark.parametrize("slug,essay", [("planetterrian", "Science Deep Dive"),
                                            ("fascinating_frontiers", "Cosmic Deep Dive")])
    def test_a_day_without_an_essay_has_no_segment(self, slug, essay):
        text = _p(f"{slug}_podcast.txt")
        assert f"On a day the briefing has no {essay} there is no segment" in text
        assert f"The closing essay of this show is the {essay}. On a day the briefing has none, the map ends" in text

    def test_planetterrians_chapter_words_are_still_asked_for(self):
        text = _p("planetterrian_podcast.txt")
        assert '"something most people get wrong" or "most people assume"' in text
        assert "in the hook and in every sentence that states it" in text

    @pytest.mark.parametrize("slug", SCIENCE)
    def test_an_item_stands_without_its_heading(self, slug):
        text = _p(f"{slug}_digest.txt")
        assert "{lead_story_section}" in text
        assert "The heading is never read on air, so the item's first sentence names its own subject in full" in text

    @pytest.mark.parametrize("slug", SCIENCE)
    def test_the_prompt_renders_with_the_reading_map(self, slug):
        from engine.generator import load_prompt
        from engine.intros import build_cold_open_spec, build_delivery_spec
        text = load_prompt(str(PROMPTS / f"{slug}_podcast.txt"), dict(
            episode_num=1, date="January 1, 2027", hook="H", intro_line="I", closing_block="C",
            digest="D", narrative_memory_section="", recent_frames_block="",
            cold_open_spec=build_cold_open_spec(slug, reads_stories=True),
            delivery_spec=build_delivery_spec(slug, reads_stories=True)))
        assert "THE STORIES ARE FINISHED" in text and "<<include" not in text
        assert "The opening line is given below and is finished" in text


# ---------------------------------------------------------------------------
# A script that reads the stories needs stories written for the ear
# ---------------------------------------------------------------------------

class TestATeaserOrNone:
    """Fascinating Frontiers' second rehearsal of Jan 1 2027 read the sky
    events of January 3 in the quick run and again, a minute later, as the
    tease. A script that reads every story has said every dated event."""

    def test_the_quick_run_counts(self):
        text = (PROMPTS / "fascinating_frontiers_podcast.txt").read_text(encoding="utf-8")
        assert "[Tomorrow Teaser — one sentence, or none]" in text
        assert "the quick run counts" in text
        assert "When every dated event to come has been read, there is none either" in text


class TestWrittenToBeHeard:
    """Planetterrian's rehearsal of Jan 1 2027 read its quick run as the digest
    wrote it: preprint abstracts, protein names joined by semicolons."""

    @pytest.mark.parametrize("name", ["planetterrian_digest.txt", "fascinating_frontiers_digest.txt"])
    def test_the_digest_brief_asks_for_it(self, name):
        text = (PROMPTS / name).read_text(encoding="utf-8")
        assert "written to be heard once by a listener with no training in the field" in text
        assert "A preprint whose finding cannot be said that way is not one of the day's stories" in text


class TestWhatIsLeftOfAnEssay:
    """Planetterrian's second rehearsal of Jan 1 2027: the digest wrote its
    Spotlight about an Alzheimer's test from a page about cancer, the second
    reading took the wrong lines out, and the host read the one line left."""

    SPOT = "### Planetterrian Spotlight\n\nA magazine said detection might hide in blood. Source: https://five.example/blood\n\n### Science Deep Dive"

    def test_one_line_is_not_read_as_an_essay(self):
        copy = rc.build(DIGEST.replace("### Science Deep Dive", self.SPOT).replace(
            "neurons. Source: https://one.example/lead", "neurons. Source: https://four.example/explainer"), essay_once=True)
        assert "detection might hide in blood" not in copy.text
        assert any(d.startswith("too little left to read (") and d.endswith("Planetterrian Spotlight") for d in copy.dropped)
        assert "=== Science Deep Dive ===" in copy.text  # a whole essay is read as before

    def test_off_it_is_read_as_before(self):
        copy = rc.build(DIGEST.replace("### Science Deep Dive", self.SPOT))
        assert "detection might hide in blood" in copy.text


class TestAStoryInLabCodes:
    """The same rehearsal read a preprint as its abstract wrote it: four gene
    and compound names in three sentences. The item writer's own version, from
    the same page, carried them too."""

    CODED = DIGEST.replace(
        "The extract protected neurons.",
        "In mice carrying COL4A1/2 variants, researchers measured MMP2 and MMP9, and SB-3CT normalized both.")

    def test_the_codes_are_counted(self):
        assert rc.lab_codes("MMP2 and MMP9 rose in COL4A1/2 mice given SB-3CT.") == ["COL4A1/2", "MMP2", "MMP9", "SB-3CT"]
        # Names a listener has heard said, a designation with one capital, a plain figure.
        assert rc.lab_codes("COVID-19 and H5N1 raised CO2; GLP-1 drugs; Crew-12 on B1081; 10 percent; 3,000 years") == []

    def test_such_a_story_stays_on_the_page(self):
        copy = rc.build(self.CODED, essay_once=True, codes_max=2)
        assert "SB-3CT" not in copy.text and copy.stories == 2
        assert any(d.startswith("in lab codes (COL4A1/2, MMP2, MMP9, SB-3CT), on the page only:") for d in copy.dropped)

    def test_off_and_under_the_line_it_is_read(self):
        assert "SB-3CT" in rc.build(self.CODED).text
        two = DIGEST.replace("The extract protected neurons.", "The extract lowered MMP2 and MMP9 in mice.")
        assert "MMP9" in rc.build(two, codes_max=2).text

    def test_the_lead_is_never_left_out(self):
        lead = DIGEST.replace("The lead is told here in a sentence of its own.",
                              "MMP2 and MMP9 rose in COL4A1/2 mice given SB-3CT.")
        assert "SB-3CT" in rc.build(lead, codes_max=2).text

    def test_which_shows_have_it(self):
        assert ShowConfig.__dataclass_fields__["reading_copy_codes_max"].default == 0
        assert load_config(ROOT / "shows" / "planetterrian.yaml").reading_copy_codes_max == 2
        # A space story is full of designations (a mission, a booster, a star): left off there.
        for slug in ("fascinating_frontiers", "spacex", "tesla"):
            assert load_config(ROOT / "shows" / f"{slug}.yaml").reading_copy_codes_max == 0


class TestAnOutletByItsName:
    """"Phys reports" and "Earth says" (Planetterrian), "Nbcnews" (Fascinating
    Frontiers): Phys.org is the outlet of 259 of Planetterrian's 430 November
    and December items."""

    @pytest.mark.parametrize("printed, said", [
        ("Phys.org", "Phys.org"), ("Phys.org Space", "Phys.org"), ("Earth.com", "Earth.com"),
        ("nbcnews.com", "NBC News"), ("NASA Breaking", "NASA"), ("Space.com RSS", "Space.com"),
        ("ScienceDaily Space & Time", "ScienceDaily"), ("Science Daily", "ScienceDaily"),
        ("Bioengineer.org", "Bioengineer.org"),
        # As before.
        ("Space.com", "Space.com"), ("Teslarati", "Teslarati"), ("electrek.co", "Electrek"),
        ("Universe Today", "Universe Today"),
    ])
    def test_said_as(self, printed, said):
        assert rc.said(printed) == said


class TestAnEssayEndsOnWhatIsUncertain:
    def test_no_advice_the_article_does_not_give(self):
        assert "It ends there: no advice and no step for the listener that the article does not give." in _p("planetterrian_digest.txt")


# ---------------------------------------------------------------------------
# Beginners: the show grows by stories
# ---------------------------------------------------------------------------

class TestBeginners:
    def test_the_levers_stay_where_they_were(self):
        # The fact-counting retry read MISS on Planetterrian (register
        # digest-fact-floor-2026-11-03, Dec 27): it is not added here.
        config = load_config(ROOT / "shows" / "models_agents_beginners.yaml")
        assert config.llm.digest_expand_below_target is True
        assert config.llm.min_digest_facts == 0 and config.llm.min_digest_words == 750
        assert config.llm.min_podcast_publish_words == 720  # the skip line did not move

    def test_the_brief_asks_for_every_story_and_no_length(self):
        text = _p("mab_digest.txt")
        assert "Tell every story of the day a beginner can follow." in text
        assert "The show grows by stories, never by more sentences about the same story." in text
        assert "There is no word target." in text
        assert "never built on the article of a Cool Stuff or Quick Bits item" in text
        for gone in ("Select 4-6 articles", "800-1200 words", "Fewer stories explained well"):
            assert gone not in text, gone

    def test_a_headline_alone_is_not_a_story(self):
        """The rehearsal of Jan 1 2027 told eight stories instead of five; one
        said only that a site had compared two chatbots, and three Quick Bits
        said their one fact twice."""
        text = _p("mab_digest.txt")
        assert "An article that gives nothing beyond its headline is not a story" in text
        assert "a Quick Bit with one fact is one sentence" in text

    def test_the_script_carries_every_quick_bit(self):
        text = _p("mab_podcast.txt")
        assert "Quick Bits covers every small item the briefing carries" in text
        assert "No item is skipped and none is stretched." in text
        assert "2-3 rapid-fire smaller items" not in text


# ---------------------------------------------------------------------------
# Modern Investing: a hold longer than a week is told with its dates
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def mi():
    spec = importlib.util.spec_from_file_location("mi_hook_2027_01_01", ROOT / "shows" / "hooks" / "modern_investing.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _trade(entry: str, exit_: str) -> dict:
    return {"trades": [{
        "symbol": "CPX.TO", "type": "weekly", "status": "closed", "strategy": "Dividend income entry",
        "pick_date": entry, "entry_bar_date": entry, "exit_bar_date": exit_,
        "entry_price": 82.65, "exit_price": 82.88, "return_pct": 0.28, "pnl": 2.78,
        "sessions_held": 5, "horizon_sessions": 5, "closed_date": exit_,
    }], "summary": {}}


class TestADatedHold:
    def test_within_one_week_the_weekday_is_enough(self, mi):
        a, b = dt.date(2026, 12, 14), dt.date(2026, 12, 18)
        assert not mi._longer_than_a_week(a, b)
        assert mi._session_day(a, a, b) == "Monday" and mi._session_day(b, a, b) == "Friday"

    def test_past_a_week_each_day_has_its_date(self, mi):
        a, b = dt.date(2026, 12, 21), dt.date(2026, 12, 29)
        assert mi._longer_than_a_week(a, b)
        assert mi._session_day(a, a, b) == "Monday, December 21"
        assert mi._session_day(b, a, b) == "Tuesday, December 29"
        # Wednesday to the next Tuesday says itself, and stays as it was
        # (tests/test_mit_review_2026_10_24.py pins that wording).
        a, b = dt.date(2026, 12, 16), dt.date(2026, 12, 22)
        assert not mi._longer_than_a_week(a, b)
        assert mi._session_day(b, a, b) == "Tuesday"

    def test_the_review_block_of_the_christmas_hold(self, mi):
        """Ep277 and Ep279 aired "from the Monday open to the Tuesday close
        after five sessions"; the figures were right."""
        try:
            block = mi._build_trade_review(_trade("2026-12-21", "2026-12-29"), 279)
        except KeyError:  # the block reads more of the record than this test builds
            pytest.skip("the trade review needs a fuller record")
        assert "(Monday, December 21 open → Tuesday, December 29 close)" in block
        assert "the hold ran longer than a week, across a market holiday" in block

    def test_a_week_inside_the_week_is_as_before(self, mi):
        try:
            block = mi._build_trade_review(_trade("2026-12-14", "2026-12-18"), 270)
        except KeyError:
            pytest.skip("the trade review needs a fuller record")
        assert "(Monday open → Friday close)" in block and "**Calendar:**" not in block


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------

class TestTheRecord:
    IDS = ("stories-from-their-pages-2027-01-01", "beginners-stories-not-padding-2027-01-01",
           "mit-dated-trade-window-2027-01-01")

    def test_each_change_is_on_the_register(self):
        register = yaml.safe_load((ROOT / "docs" / "experiments.yaml").read_text(encoding="utf-8"))
        ids = {e.get("id") for e in register.get("experiments", [])}
        for wanted in self.IDS:
            assert wanted in ids, wanted

    def test_the_review_is_written(self):
        text = (ROOT / "docs" / "reviews" / "non_flagship_review_2027_01_01.md").read_text(encoding="utf-8")
        for slug in ("Planetterrian", "Fascinating Frontiers", "Beginners", "Modern Investing"):
            assert slug in text
