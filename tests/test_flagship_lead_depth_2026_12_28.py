"""Flagship depth review, Dec 28 2026: the lead story, told whole.

Review: ``docs/reviews/flagship_depth_review_2026_12_28.md``; register
``flagship-lead-depth-2026-12-28``.

The month's biggest stories on SpaceX Daily and Tesla Shorts Time were told
in four to eight sentences from one to three outlets while ten to seventeen
outlets in the prompt listing carried them, and the repeat-hook gate sent
the Flight 16 hooks back on the days the flight was news. These guards pin:

* ``engine.lead_story`` finds the day's most-carried story on the frozen
  listings (tests/fixtures/lead_story_pools_2026_12.json) and nothing on a
  quiet day; an X post never seeds it; its count is raised on its members,
  never lowered;
* ``engine.article_text.enrich_lead_story`` reads the lead from up to N
  outlets, replacing a failed or paywalled page with the next outlet, and the
  general pass never re-reads or re-clips what it read;
* the repeat-hook exemption only stands down for a story three or more
  outlets carry today;
* the flagships opt in, every other show stays byte-identical, and the two
  briefs and scripts carry the lead rule while keeping the six-sentence count
  for every other item.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from engine.article_text import (
    LEAD_MIN_CHARS,
    enrich_articles_with_full_text,
    enrich_lead_story,
)
from engine.lead_story import (
    MIN_OUTLETS,
    StoryTokens,
    find_lead_story,
    hook_outlets_today,
    mark_lead_story,
    measure_lead_item,
    render_lead_story_block,
)
from engine.story_breadth import mark_story_breadth
from engine.story_recurrence import LIVE_MIN_OUTLETS

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "shows" / "prompts"
FIXTURE = json.loads(
    (ROOT / "tests" / "fixtures" / "lead_story_pools_2026_12.json").read_text(encoding="utf-8"))


def _day(show: str, date: str):
    data = FIXTURE[show]
    return [dict(a) for a in data["days"][date]], StoryTokens(data["window"])


def _lead(show: str, date: str):
    arts, tokens = _day(show, date)
    return arts, tokens, find_lead_story(arts, tokens)


# --- the matcher on the month's real listings ------------------------------

class TestTheMonthsLeads:
    def test_starship_first_double_catch_is_one_story_of_fourteen_outlets(self):
        arts, _tk, story = _lead("spacex", "2026-12-23")
        assert story is not None
        assert story.outlets == 14
        titles = [arts[j]["title"] for j in story.members]
        assert all(re.search(r"catch|both stages|stage rocket recovery", t, re.I)
                   for t in titles), titles

    def test_the_flight_16_scrub_is_one_story(self):
        arts, _tk, story = _lead("spacex", "2026-12-21")
        assert story is not None and story.outlets == 8
        assert all(re.search(r"leak|abort|delay", arts[j]["title"], re.I)
                   for j in story.members)

    def test_tesla_merger_collapse_is_one_story_of_seventeen_outlets(self):
        arts, _tk, story = _lead("tesla", "2026-12-08")
        assert story is not None and story.outlets == 17
        assert all(re.search(r"merger|talks|combination|deal", arts[j]["title"], re.I)
                   for j in story.members)

    def test_first_private_cybercab_delivery_is_one_story(self):
        arts, _tk, story = _lead("tesla", "2026-12-24")
        assert story is not None and story.outlets == 9
        assert all("cybercab" in arts[j]["title"].lower() for j in story.members)

    @pytest.mark.parametrize("show,date", [("spacex", "2026-12-27"), ("tesla", "2026-12-12")])
    def test_a_quiet_day_has_no_lead(self, show, date):
        # Tesla Dec 12: two different door lawsuits shared their words across
        # three outlets; MIN_OUTLETS keeps that from being named the story.
        _arts, _tk, story = _lead(show, date)
        assert story is None

    def test_the_tight_match_split_the_double_catch(self):
        # Why the module exists: story_breadth's title match labelled the
        # double catch at eight outlets at most, in six separate groups.
        arts, _tk, story = _lead("spacex", "2026-12-23")
        mark_story_breadth(arts, window_headlines=FIXTURE["spacex"]["window"])
        tight = {int(arts[j].get("story_outlets") or 1) for j in story.members}
        assert max(tight) < story.outlets


class TestTokens:
    def test_a_frequent_two_word_name_is_one_token(self):
        window = ["Orbital data center plan number %d advances" % i for i in range(30)]
        window += ["Unrelated headline about rockets %d" % i for i in range(30)]
        tk = StoryTokens(window)
        assert "data_center" in tk.tokens("Nvidia builds a data center in orbit")

    def test_the_shows_furniture_never_counts(self):
        verbs = ["builds", "tests", "flies", "ships", "files", "hires",
                 "moves", "wins", "loses", "plans", "opens", "closes"]
        window = ["SpaceX %s widget%d" % (verbs[i % 12], i) for i in range(60)]
        tk = StoryTokens(window)
        assert "spacex" in tk.common
        assert "spacex" not in tk.tokens("SpaceX launches a satellite")

    def test_a_short_window_keeps_every_token(self):
        tk = StoryTokens(["SpaceX launches"] * 10)
        assert tk.common == frozenset() and tk.rounds == []
        assert "spacex" in tk.tokens("SpaceX launches")


def _art(title, outlet, **extra):
    return {"title": title, "source_name": outlet, "url": f"https://{outlet}.example/{abs(hash(title))}", **extra}


class TestFindLeadStory:
    TOKENS = StoryTokens([])

    def _pool(self):
        return [
            _art("Volcano erupts near Reykjavik airport closing runways", "a"),
            _art("Reykjavik volcano eruption closes airport runways", "b"),
            _art("Airport runways shut as volcano erupts by Reykjavik", "c"),
            _art("Volcano near Reykjavik erupts, airport closed", "d"),
            _art("Unrelated chip factory opens in Ohio", "e"),
        ]

    def test_four_outlets_make_a_lead(self):
        story = find_lead_story(self._pool(), self.TOKENS)
        assert story is not None and story.outlets == 4
        assert 4 not in story.members

    def test_below_min_outlets_is_none(self):
        assert MIN_OUTLETS == 4
        assert find_lead_story(self._pool()[:3], self.TOKENS) is None

    def test_an_x_post_never_seeds(self):
        pool = [_art("Volcano erupts near Reykjavik airport closing runways and more", "X",
                     source_kind="x_post")]
        pool += [_art("Chip factory opens in Ohio %d" % i, "o%d" % i) for i in range(4)]
        story = find_lead_story(pool, self.TOKENS)
        assert story is None or story.seed != 0

    def test_a_recurrence_exempt_article_is_never_a_member(self):
        pool = self._pool()
        pool[1]["recurrence_exempt"] = True
        story = find_lead_story(pool, self.TOKENS)
        assert story is None or 1 not in story.members

    def test_one_article_per_outlet_in_fetch_order(self):
        pool = self._pool() + [_art("Reykjavik volcano erupts again, airport runways shut", "a")]
        story = find_lead_story(pool, self.TOKENS)
        by_outlet = story.member_articles_by_outlet()
        assert len(by_outlet) == story.outlets
        assert len({a["source_name"] for a in by_outlet}) == story.outlets


class TestMarking:
    def test_the_count_is_raised_never_lowered(self):
        pool = TestFindLeadStory()._pool()
        pool[0]["story_outlets"] = 9
        pool[0]["story_breadth_lead"] = "kept"
        story = find_lead_story(pool, StoryTokens([]))
        marked = mark_lead_story(pool, story)
        assert marked == len(story.members)
        assert pool[0]["story_outlets"] == 9 and pool[0]["story_breadth_lead"] == "kept"
        for j in story.members[1:]:
            assert pool[j]["story_outlets"] == story.outlets
            assert pool[j]["lead_story"] is True
        assert "lead_story" not in pool[4]

    def test_none_marks_nothing(self):
        assert mark_lead_story([{"title": "x"}], None) == 0


class TestHookOutletsToday:
    """The repeat-hook gate stands down only for a story several outlets
    carry today (run_show, ``hook_recurrence_live_outlets``)."""

    def _marked(self, show, date):
        arts, tk = _day(show, date)
        mark_story_breadth(arts, window_headlines=FIXTURE[show]["window"])
        mark_lead_story(arts, find_lead_story(arts, tk))
        return arts, tk

    def test_the_double_catch_hook_is_news_today(self):
        arts, tk = self._marked("spacex", "2026-12-23")
        hook = ("SpaceX caught both Starship stages for the first time, recovering "
                "the Super Heavy booster and Ship 43 at Starbase.")
        assert hook_outlets_today(hook, arts, tk) >= LIVE_MIN_OUTLETS

    def test_the_scrub_hook_is_news_today(self):
        arts, tk = self._marked("spacex", "2026-12-21")
        hook = ("SpaceX scrubbed Starship Flight 16 after a propellant leak on the pad, "
                "and the next attempt is set for Monday.")
        assert hook_outlets_today(hook, arts, tk) >= LIVE_MIN_OUTLETS

    def test_a_stale_retelling_is_still_sent_back(self):
        arts, tk = self._marked("spacex", "2026-12-27")
        hook = ("SpaceX achieved its first full Starship recovery on Flight 16, "
                "returning both the booster and ship intact.")
        assert hook_outlets_today(hook, arts, tk) < LIVE_MIN_OUTLETS

    def test_old_merger_news_is_still_sent_back(self):
        arts, tk = self._marked("tesla", "2026-12-12")
        hook = "Tesla shares fell after the SpaceX merger talks ended over valuation."
        assert hook_outlets_today(hook, arts, tk) < LIVE_MIN_OUTLETS

    def test_an_empty_hook_matches_nothing(self):
        arts, tk = self._marked("spacex", "2026-12-23")
        assert hook_outlets_today("", arts, tk) == 0


class TestTheFactLine:
    def test_it_states_a_fact_and_names_entries_and_full_text(self):
        arts, tk, story = _lead("spacex", "2026-12-23")
        mark_lead_story(arts, story)
        first = story.member_articles[0]
        first["full_text"] = "x" * 800
        block = render_lead_story_block(story, {id(a): i for i, a in enumerate(arts, 1)})
        assert block.startswith("TODAY'S MOST-CARRIED STORY (a fact about today's fetch): 14 outlets")
        assert "Its entries in the list:" in block
        assert f"Full article text is printed under {arts.index(first) + 1}." in block
        assert "and 2 more" in block
        # A fact, never an instruction (Oct 24 2026 rule).
        assert not re.search(r"\b(must|should|lead with|always|never)\b", block, re.I)

    def test_an_unlisted_member_is_left_out(self):
        arts, tk, story = _lead("tesla", "2026-12-24")
        keep = story.member_articles[:2]
        block = render_lead_story_block(story, {id(a): i for i, a in enumerate(keep, 1)})
        assert "Its entries in the list: 1 and 2." in block

    def test_nothing_to_say_is_empty(self):
        assert render_lead_story_block(None, {}) == ""
        arts, tk, story = _lead("tesla", "2026-12-24")
        assert render_lead_story_block(story, {}) == ""


class TestTheInstrument:
    """``measure_lead_item`` (metrics lead_item_*, lead_told_at): what the
    register entry reads per episode."""

    def _story(self):
        pool = TestFindLeadStory()._pool()
        return pool, find_lead_story(pool, StoryTokens([]))

    def test_item_one_citing_two_member_outlets(self):
        pool, story = self._story()
        digest = (
            "### Top News\n\n"
            "1. **Volcano erupts near Reykjavik, airport runways closed: Outlet A**\n"
            "   Lava reached the airport perimeter road at 04:10. Two runways closed.\n"
            f"   Source: [a]({pool[0]['url']}) · [b]({pool[1]['url']})\n\n"
            "2. **Chip factory opens in Ohio: Outlet E**\n"
            "   It employs 3,000 people.\n"
            f"   Source: [e]({pool[4]['url']})\n"
        )
        m = measure_lead_item(digest, story, StoryTokens([]))
        assert m["lead_item_is_lead"] == 1 and m["lead_told_at"] == 1
        assert m["lead_item_outlets_cited"] == 2
        assert 10 <= m["lead_item_words"] <= 30

    def test_the_lead_told_lower_down(self):
        pool, story = self._story()
        digest = (
            "### Top News\n\n"
            "1. **Chip factory opens in Ohio: Outlet E**\n   It employs 3,000 people.\n"
            "   Source: [e](https://e.example/x)\n\n"
            "2. **Airport shut as volcano erupts by Reykjavik: Outlet C**\n   Runways closed.\n"
            "   Source: [c](https://c.example/y)\n"
        )
        m = measure_lead_item(digest, story, StoryTokens([]))
        assert m["lead_item_is_lead"] == 0 and m["lead_told_at"] == 2

    def test_no_story_records_nothing(self):
        assert measure_lead_item("### Top News\n\n1. **A: B**\n   x.\n", None, StoryTokens([])) == {}


# --- the structural retry keeps the lead -----------------------------------

_LEAD_FIRST = (
    "> **Lava closes Reykjavik airport runways.**\n\n### Top News\n\n"
    "1. **Volcano erupts near Reykjavik, airport runways closed: Outlet A**\n"
    "   Lava reached the airport perimeter road at 04:10.\n"
    "   Source: [a](https://a.example/1)\n\n"
    "2. **Chip factory opens in Ohio: Outlet E**\n   It employs 3,000 people.\n"
    "   Source: [e](https://e.example/5)\n"
)
_LEAD_MOVED = (
    "> **A chip factory opens in Ohio with 3,000 jobs.**\n\n### Top News\n\n"
    "1. **Chip factory opens in Ohio: Outlet E**\n   It employs 3,000 people.\n"
    "   Source: [e](https://e.example/5)\n\n"
    "2. **Volcano erupts near Reykjavik, airport runways closed: Outlet A**\n"
    "   Lava reached the airport perimeter road at 04:10.\n"
    "   Source: [a](https://a.example/1)\n"
)


class _Window:
    """A recurrence index that has seen the given hook on ``times`` days."""

    def __init__(self, retold: str, times: int):
        self.retold, self.times = retold, times

    def hook_match(self, hook):
        return {"times": self.times, "date": "2026-12-23", "headline": hook} \
            if self.retold in hook else None


class TestTheRetryKeepsTheLead:
    """Dec 28 2026 rehearsal: SpaceX's structural retry, sent back for a
    missing three-outlet launch story, led on a five-day-old Starship flight
    and told the six-outlet story of the day at item 5."""

    def _story(self):
        return TestTheInstrument()._story()[1]

    def test_a_retry_that_moves_the_lead_off_item_one_is_refused(self):
        from engine.lead_story import lead_kept
        story = self._story()
        assert lead_kept(_LEAD_FIRST, _LEAD_FIRST, story, StoryTokens([])) is True
        assert lead_kept(_LEAD_FIRST, _LEAD_MOVED, story, StoryTokens([])) is False

    def test_nothing_to_keep_keeps_the_retry(self):
        from engine.lead_story import lead_kept
        story = self._story()
        # The original did not lead with it: the retry is no worse.
        assert lead_kept(_LEAD_MOVED, _LEAD_MOVED, story, StoryTokens([])) is True
        assert lead_kept(_LEAD_MOVED, _LEAD_FIRST, story, StoryTokens([])) is True
        assert lead_kept(_LEAD_FIRST, _LEAD_MOVED, None, StoryTokens([])) is True

    def test_the_run_show_check_names_what_the_retry_did(self):
        from run_show import _retry_lead_regressions
        story = self._story()
        arts = [{"title": "Chip factory opens in Ohio", "story_outlets": 1}]
        assert _retry_lead_regressions(
            _LEAD_FIRST, _LEAD_FIRST, story, StoryTokens([]), None, arts) == []
        assert _retry_lead_regressions(
            _LEAD_FIRST, _LEAD_MOVED, story, StoryTokens([]), None, arts) == ["lead_story_moved"]
        # A retold hook the original did not lead with, nobody reports today.
        window = _Window("chip factory", 3)
        assert _retry_lead_regressions(
            _LEAD_FIRST, _LEAD_MOVED, story, StoryTokens([]), window, arts) == [
                "lead_story_moved", "hook_recurrence"]

    def test_a_retry_that_lost_stories_is_refused(self):
        from run_show import _retry_lead_regressions
        more = "".join(f"\n{n}. **Story number {n}: Outlet {n}**\n   It has a fact.\n"
                       f"   Source: [s](https://s.example/{n})\n" for n in range(3, 9))
        full, shorter, thin = _LEAD_FIRST + more, _LEAD_FIRST + more[:more.index("\n7.")], _LEAD_FIRST

        def lost(retry):
            return _retry_lead_regressions(full, retry, self._story(), StoryTokens([]), None, [])
        assert lost(shorter) == [], "six of eight: a retold story may fold into one"
        assert lost(thin) == ["stories_lost"]

    def test_a_retold_hook_that_is_news_today_or_told_once_passes(self):
        from run_show import _retry_lead_regressions
        live = [{"title": "Chip factory opens in Ohio", "story_outlets": LIVE_MIN_OUTLETS}]
        assert _retry_lead_regressions(
            _LEAD_MOVED, _LEAD_MOVED, None, StoryTokens([]), _Window("chip factory", 3), live) == []
        quiet = [{"title": "Chip factory opens in Ohio", "story_outlets": 1}]
        assert _retry_lead_regressions(
            _LEAD_MOVED, _LEAD_MOVED, None, StoryTokens([]), _Window("chip factory", 1), quiet) == []
        # No index (the original's own hook failed the gate): no hook check.
        assert _retry_lead_regressions(
            _LEAD_MOVED, _LEAD_MOVED, None, StoryTokens([]), None, quiet) == []

    def test_wired_into_the_structural_retry(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        block = src[src.index("_new_lints = new_lint_names(_lint_findings, _after)"):
                    src.index('"Structural retry introduced lint defect(s) the "')]
        assert "_retry_lead_regressions(" in block
        # Only a usable original is kept; a missing or long hook is the retry's.
        assert "and _hook_now and not _hook_too_long" in block
        # The hook check runs only when the original's hook passed the gate.
        assert "_recurrence_index if _hook_recurrence is None else None" in block
        assert 'metrics.record("lead_told_at_first_digest"' in src


# --- reading the lead from several outlets ---------------------------------

def _page(n):
    return "Sentence %d about the event with a figure and a name. " % n * 40


class TestEnrichLeadStory:
    def _members(self):
        return [
            _art("Story one", "a"),
            _art("Story two", "b"),
            _art("Story three", "c"),
            _art("Story four", "d"),
            _art("Story five", "e"),
        ]

    def test_a_failed_or_paywalled_page_is_replaced_by_the_next_outlet(self):
        members = self._members()
        bad = {members[0]["url"]: (403, ""), members[1]["url"]: (200, "<p>Subscribe to read.</p>")}

        def fetch(url):
            if url in bad:
                return bad[url]
            return 200, "<html><body><article><p>%s</p></article></body></html>" % _page(1)

        got = enrich_lead_story(members, outlets=3, max_chars=4000, fetch=fetch)
        assert got == 3
        read = [a["source_name"] for a in members if a.get("lead_full_text")]
        assert read == ["c", "d", "e"]
        assert all(len(a["full_text"]) >= LEAD_MIN_CHARS for a in members if a.get("lead_full_text"))
        assert all(len(a["full_text"]) <= 4200 for a in members if a.get("lead_full_text"))

    def test_a_feed_body_serves_without_a_fetch(self):
        members = self._members()
        members[0]["content_text"] = _page(2)
        calls = []

        def fetch(url):
            calls.append(url)
            return 200, "<html><body><article><p>%s</p></article></body></html>" % _page(3)

        assert enrich_lead_story(members, outlets=2, fetch=fetch) == 2
        assert members[0]["full_text_source"] == "feed"
        assert members[0]["url"] not in calls

    def test_x_posts_are_skipped_and_the_budget_holds(self):
        members = [_art("Post", "X", source_kind="x_post")] + self._members()
        calls = []

        def fetch(url):
            calls.append(url)
            return 500, ""

        assert enrich_lead_story(members, outlets=1, fetch=fetch) == 0
        assert members[0]["url"] not in calls
        assert len(calls) <= 3  # LEAD_ATTEMPTS_PER_OUTLET per outlet asked for

    def test_off_reads_nothing(self):
        assert enrich_lead_story(self._members(), outlets=0) == 0
        assert enrich_lead_story([], outlets=4) == 0

    def test_the_general_pass_never_re_reads_or_re_clips_the_lead(self):
        arts = self._members()
        arts[0].update(full_text="L" * 3800, full_text_source="page", lead_full_text=True)
        calls = []

        def fetch(url):
            calls.append(url)
            return 200, "<html><body><article><p>%s</p></article></body></html>" % _page(4)

        enrich_articles_with_full_text(arts, max_articles=2, max_chars=2500, fetch=fetch)
        assert arts[0]["full_text"] == "L" * 3800
        assert arts[0]["url"] not in calls
        # The lead took no slot: two OTHER articles were read.
        assert sum(1 for a in arts[1:] if a.get("full_text")) == 2


# --- configuration and wiring ------------------------------------------------

class TestConfiguration:
    def test_off_by_default(self):
        from engine.config import ShowConfig
        assert ShowConfig.__dataclass_fields__["lead_story_outlets"].default == 0

    @pytest.mark.parametrize("slug", ["spacex", "tesla"])
    def test_the_flagships_opt_in(self, slug):
        from engine.config import load_config
        cfg = load_config(ROOT / "shows" / f"{slug}.yaml")
        assert cfg.lead_story_outlets >= 2
        assert cfg.lead_story_chars >= 2500
        assert cfg.fetch_full_text > 0
        assert cfg.hook_item_first is True

    def test_no_other_show_opts_in(self):
        for yml in sorted((ROOT / "shows").glob("*.yaml")):
            # Jan 1 2027: the two science shows opted in (non-flagship review).
            # Jan 2 2027: Models & Agents (tests/test_open_items_2027_01_02.py).
            if yml.stem.startswith("_") or yml.stem in ("spacex", "tesla", "planetterrian", "fascinating_frontiers",
                                                        "models_agents"):
                continue
            assert "lead_story_outlets" not in yml.read_text(encoding="utf-8"), yml.name

    def test_run_show_supplies_the_placeholder_on_every_run(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert '"lead_story_section": _lead_block,' in src
        assert '_lead_block = ""' in src
        # The repeat-hook exemption needs the show's opt-in (its tokens) and
        # LIVE_MIN_OUTLETS outlets today.
        assert "if _hook_recurrence and _lead_tokens is not None:" in src
        assert "_hr_live >= LIVE_MIN_OUTLETS" in src
        assert 'metrics.record("lead_story_outlets"' in src
        assert 'metrics.record("lead_story_full_text"' in src
        assert 'metrics.record("hook_recurrence_live_outlets"' in src


# --- the briefs and the scripts ---------------------------------------------

def _p(name):
    return (PROMPTS / name).read_text(encoding="utf-8")


class TestPrompts:
    @pytest.mark.parametrize("name", ["spacex_digest.txt", "tesla_digest.txt"])
    def test_the_digest_carries_the_fact_line_and_the_lead_rule(self, name):
        d = _p(name)
        assert "{news_section}\n\n{lead_story_section}\n\n" in d
        assert "THE LEAD, TOLD WHOLE:" in d
        assert "up to twelve sentences, never a fixed count" in d
        assert "never supplied from memory or by inference" in d
        assert "an entry there that reports a different event is told as its own story" in d
        assert "passes the selection rules, it is usually the lead" in d
        assert "Item 1, the lead, follows THE LEAD, TOLD WHOLE" in d

    def test_every_other_item_has_a_count_of_its_own(self):
        assert "as many sentences as the source gives distinct facts, at most six" in _p("tesla_digest.txt")
        # SpaceX lists the stories; their pages are read afterwards.
        assert "Every other item is one or two sentences:" in _p("spacex_digest.txt")

    @pytest.mark.parametrize("name", ["spacex_podcast.txt", "tesla_podcast.txt"])
    def test_the_script_tells_the_lead_whole(self, name):
        p = _p(name)
        assert "THE LEAD, TOLD WHOLE: the lead story" in p
        assert "is the first story after the map and is read to its last sentence" in p
        # The Dec 28 rehearsal: "filmed a gold Cybercab after Elon Musk wrote",
        # where the digest had the post sharing the film.
        assert "<<include: _shared/finished_stories.txt>>" in p
        assert "two facts that stand side by side are not joined by a because, so, after or while" in _p(
            "_shared/finished_stories.txt")

    @pytest.mark.parametrize("name", ["spacex_podcast.txt", "tesla_podcast.txt"])
    def test_the_script_says_who_the_opening_line_meant_and_rounds_its_figures(self, name):
        """The first real Tesla episode of Dec 28: the hook sold "a private
        buyer", and the story began on a name and that person's club, never
        saying that this was the buyer. It read 2,975,910 and $32,299.88 out in
        full. Since Dec 30 both flagships read one rule for it, and the copy
        they read from comes with its figures rounded."""
        assert "<<include: _shared/finished_stories.txt>>" in _p(name)
        rule = _p("_shared/finished_stories.txt")
        assert "gets the name there, tied to the very word the line used for them" in rule
        # The Dec 28 rehearsals: "Ukraine is the country where Space X...", "the
        # National Highway Traffic Safety Administration is the agency on the case".
        assert "whoever or whatever that line left unnamed" not in _p(name) + rule
        from engine.reading_copy import build
        copy = build("### Top News\n1. **Cars counted** — CBS News\nThe agency counts 2,975,910 cars.\n").text
        assert "about 3 million cars" in copy

    def test_teslas_last_word_is_about_tesla(self):
        # Dec 28: "Uber's early-February report is the next read on its rides business".
        assert "a next step of Tesla's own, or a decision about Tesla" in _p("tesla_podcast.txt")

    @pytest.mark.parametrize("slug", ["spacex", "tesla"])
    def test_a_link_shortener_is_no_publisher(self, slug):
        from engine.config import load_config
        from engine.utils import exclude_sources_for, is_excluded_source
        never = exclude_sources_for(load_config(ROOT / "shows" / f"{slug}.yaml"))
        assert is_excluded_source({"source_name": "Howl.Link", "url": "https://t.co/0Z"}, never)
        assert not is_excluded_source({"source_name": "SpaceX (X)", "url": "https://t.co/0Z"}, never)

    def test_spacex_counts_the_lead_then_seven(self):
        d = _p("spacex_digest.txt")
        assert "### Top News (the lead told whole, then up to seven more items)" in d
        assert "8–10 items" not in d

    def test_spacex_gives_every_story_an_article_tells_a_page(self):
        """The Dec 28 rehearsal numbered three stories and gave eleven one
        line; only a numbered item has its page read (engine/item_writer.py).
        Asked for every story as an item at full length, the digest call told
        six stories and dropped eight: it lists them, and the pages tell them."""
        d = _p("spacex_digest.txt")
        assert "is a numbered item, up to eight in Top News and the xAI, Grok, X and Cursor ones" in d
        assert "a story that you leave out of the list is lost to the listener" in d
        assert "an item is never lengthened here" in d
        for asks_for_length in ("over 10 thin ones", "Extract every concrete fact", "may run up to eight sentences"):
            assert asks_for_length not in d
        for title in ("## Community Buzz\n", "\n### AI & Compute\n"):
            block = d.split(title, 1)[1].split("━━", 1)[0]
            assert "in the Top News format (numbered from 1, the headline in bold on that line" in block

    def test_tesla_counts_the_lead_then_nine_and_caps_also_today(self):
        d = _p("tesla_digest.txt")
        assert "### Top 12 News Items   (the lead told whole, then up to nine more items" in d
        line = next(ln for ln in d.splitlines() if ln.strip().startswith("### Also Today   ("))
        assert "never more than five" in line
        assert "goes into that item, never a line here" in line
        assert "every other qualifying story" not in d

    def test_tesla_no_longer_demotes_a_running_story(self):
        d = _p("tesla_digest.txt")
        assert "change course" not in d
        assert "1-2 sentences and lead with something else" not in d
        assert "Must feature a DIFFERENT story than recent episode hooks" not in d
        assert "never re-leads a story with nothing new since an earlier hook" in d

    def test_no_quotable_example_of_a_lead(self):
        # De-seed by shape: the rule names elements, never a specimen.
        for name in ("spacex_digest.txt", "tesla_digest.txt"):
            block = _p(name).split("THE LEAD, TOLD WHOLE:", 1)[1].split("\n\n", 1)[0]
            assert '"' not in block and "“" not in block, name
