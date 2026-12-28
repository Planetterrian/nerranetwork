"""Dec 28 2026: the stories of the day that the digest call left out.

One call chooses the day's stories and writes them, and its answer comes out
about as long as it always does. On Dec 24 2026 SpaceX Daily had the clearance
for a million data-center satellites in its list and told it nowhere; on Dec 27
Tesla Shorts Time passed over Japan's new rule for cars without a steering
wheel. ``engine/missed_stories.py`` has a second reader name what is missing
and adds it in code. These guards hold which stories may be added, where they
go, and that everything else in the digest stays byte for byte.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import lead_writer as lw  # noqa: E402
from engine import missed_stories as ms  # noqa: E402
from engine.config import load_config  # noqa: E402
from engine.lead_story import StoryTokens  # noqa: E402

DAY = dt.date(2026, 12, 24)

DIGEST = """# Orbit Daily

> **The Pier 4 crane in Westhaven lifted 410 tons on Tuesday.**

### Top News

1. **Pier 4 crane passes its load test**
   The new crane lifted 410 tons on Tuesday and held the load for ten minutes.
   Source: https://two.example/crane

2. **Harbor board raises the ferry's fuel levy**
   Every car pays nine dollars more from February.
   Source: https://three.example/ferry

### Also Today
**Ostby yard hires forty welders:** The yard starts them in January. Source: https://four.example/yard

### Community Buzz
1. **Night shift films the crane**
   A docker posted the lift. Post: https://x.com/docker/status/1

### Engineering Deep Dive

A crane stands because its own weight pulls harder than its load.

---
Sign-off: Until tomorrow.
"""

BRIDGE = {"title": "Westhaven closes the Mill Bridge after inspectors find cracks", "source_name": "Harbor Post",
          "url": "https://five.example/bridge", "published_date": "2026-12-23",
          "description": "Inspectors found cracks in 12 of the bridge's 40 hangers on Wednesday."}
ARTICLES = [
    {"title": "Pier 4 crane lifts 410 tons", "source_name": "Two", "url": "https://two.example/crane",
     "published_date": "2026-12-23"},
    BRIDGE,
    {"title": "A look back at the harbor's year", "source_name": "x.com/harbor", "url": "https://x.com/harbor/status/2",
     "published_date": "2026-12-23"},
    {"title": "Mill Bridge shut, 9,000 cars a day rerouted", "source_name": "Coast Radio",
     "url": "https://six.example/mill-bridge", "published_date": "2026-12-23"},
    {"title": "Court orders the harbor board to publish its crane contract", "source_name": "Daily Ledger",
     "url": "https://seven.example/contract", "published_date": "2026-12-23"},
]
#: The second reader sees the list without the posts: the bridge is [2] and [3], the court [4].
MISSED = {"articles": [2, 3], "section": "Top News",
          "headline": "Westhaven closes the Mill Bridge over cracks in its hangers",
          "sentence": "Westhaven closed the Mill Bridge on Wednesday after inspectors found cracks in 12 of its 40 hangers."}
COURT = {"articles": [4], "section": "Top News",
         "headline": "Court orders harbor board to publish the crane contract",
         "sentence": "A court has ordered the harbor board to publish the contract it signed for the new crane."}


def _open(found, opened=("https://five.example/bridge",)):
    for art in found:
        if art["url"] in opened:
            art["full_text"] = art.get("description", "") + " The closure lasts until March."
            art["full_text_source"] = "page"


def _complete(*named, digest=DIGEST, most=3, fetch_more=_open, asked=None, recent=(), again=()):
    def _ask(prompt):
        (asked if asked is not None else []).append(prompt)
        if "write both again" in prompt.lower():
            if isinstance(again, Exception):
                raise again
            return json.dumps({"again": [{"story": n, "sentence": line} for n, line in again]})
        return json.dumps({"missed": list(named)})
    return ms.complete(digest, show_name="Orbit Daily", beat="Cranes and harbors", episode_date=DAY,
                       articles=[dict(a) for a in ARTICLES], tokens=StoryTokens(), ask=_ask,
                       fetch_more=fetch_more, most=most, recent=recent)


class TestWhatIsAdded:
    def test_a_story_with_a_page_becomes_the_last_item_of_its_section(self):
        done = _complete(MISSED)
        assert [s.headline for s in done.items] == [MISSED["headline"]] and not done.short
        before, after = DIGEST.split("\n### Also Today")
        assert done.digest == (
            before + f"\n3. **{MISSED['headline']}**\n   {MISSED['sentence']}\n"
            "   Source: https://five.example/bridge, https://six.example/mill-bridge\n\n### Also Today" + after)
        item = list(lw.numbered_items(done.digest))[2]
        assert (item.headline, item.body, item.section) == (MISSED["headline"], MISSED["sentence"], "Top News")
        assert done.metrics == {"missed_stories_named": 1, "missed_stories_added": 1, "missed_stories_short": 0}

    def test_the_item_writer_takes_it_up(self):
        """Told in a sentence here, it is written from its page a step later."""
        from engine.item_writer import item_candidates, short_items
        done = _complete(MISSED)
        items = list(lw.numbered_items(done.digest))
        assert MISSED["headline"] in [i.headline for i in short_items(done.digest, StoryTokens())]
        assert [a["url"] for a in item_candidates(items[2], items, ARTICLES, StoryTokens())][:2] == [
            "https://five.example/bridge", "https://six.example/mill-bridge"]

    def test_one_whose_page_stays_shut_is_a_sentence_in_also_today(self):
        done = _complete(COURT)
        assert not done.items and [s.headline for s in done.short] == [COURT["headline"]]
        line = f"**{COURT['headline']}:** {COURT['sentence']} Source: https://seven.example/contract"
        yard = "**Ostby yard hires forty welders:** The yard starts them in January. Source: https://four.example/yard"
        assert done.digest == DIGEST.replace(yard, f"{yard}\n\n{line}")

    def test_without_that_section_it_is_left_out(self):
        bare = DIGEST[:DIGEST.index("### Also Today")] + DIGEST[DIGEST.index("### Community Buzz"):]
        done = _complete(COURT, digest=bare)
        assert done.digest == bare and [s.left for s in done.left] == ["no page of it opens"]

    def test_the_most_a_run_may_add(self, monkeypatch):
        monkeypatch.setattr(ms, "FEWEST_STORIES", 4)
        done = _complete(MISSED, COURT, most=1)
        assert len(done.items) == 1 and [s.left for s in done.left] == ["enough stories"]

    def test_a_thin_digest_takes_as_many_as_it_lacks(self):
        # SpaceX Ep206, Dec 28: three stories told of 38 articles.
        asked = []
        done = _complete(MISSED, COURT, most=1, asked=asked)
        assert len(done.items) == 1 and len(done.short) == 1
        assert f"holds up to {ms.FEWEST_STORIES - 3} stories" in asked[0]
        assert not _complete(MISSED, most=0).items, "0 is off"

    def test_nothing_missing_changes_nothing(self):
        assert _complete().digest == DIGEST


class TestWhatIsNot:
    @pytest.mark.parametrize("change, why", [
        ({"articles": [1]}, "the digest cites its article"),
        ({"headline": "Pier 4 crane test load lifted in Westhaven"}, "the digest tells it"),
        ({"articles": [9]}, "no article, or nothing told"),
        ({"articles": []}, "no article, or nothing told"),
        ({"sentence": "The bridge is shut."}, "no article, or nothing told"),
        ({"sentence": MISSED["sentence"].replace("12", "17")}, "not in its articles: 17"),
        ({"sentence": MISSED["sentence"].replace("after inspectors", "after Mayor Ruiz")}, "not in its articles: Mayor, Ruiz"),
        ({"headline": "Westhaven and Mayor Ruiz close the Mill Bridge"}, "not in its articles: Mayor, Ruiz"),
    ])
    def test_a_story_its_articles_do_not_bear_out(self, change, why):
        done = _complete({**MISSED, **change})
        assert done.digest == DIGEST
        assert [s.left for s in done.left] == [why]

    #: The place and the office are true, and nowhere in the articles.
    KNOWN = {**MISSED, "sentence": MISSED["sentence"].replace("Westhaven", "Westhaven, Oregon,")}

    def test_a_sentence_that_knows_more_is_written_again(self):
        """Dec 20: a GAO ruling, a launch and a port's new tenant were all left
        out for one word each: NASA, California, Florida."""
        asked = []
        done = _complete(COURT, self.KNOWN, asked=asked, again=[(1, MISSED["sentence"])])
        assert [s.sentence for s in done.items] == [MISSED["sentence"]] and not done.left
        assert len(asked) == 2 and "Not in its articles: Oregon" in asked[1]
        assert BRIDGE["title"] in asked[1] and COURT["sentence"] not in asked[1], "only the one that is wrong"

    @pytest.mark.parametrize("again", [
        [(1, KNOWN["sentence"])], [(1, "The bridge is shut.")], [(7, MISSED["sentence"])], [], TimeoutError("late")])
    def test_and_left_out_when_that_does_not_help(self, again):
        done = _complete(COURT, self.KNOWN, again=again)
        assert [s.left for s in done.left] == ["not in its articles: Oregon"] and len(done.short) == 1

    def test_the_headline_with_it(self):
        named = {**MISSED, "headline": "Westhaven, Oregon closes the Mill Bridge over cracks"}
        asked, story = [], ms.Missed(named["headline"], named["sentence"], articles=[BRIDGE])
        ms.say_again([story], lambda prompt: asked.append(prompt) or json.dumps(
            {"again": [{"story": 1, "headline": MISSED["headline"], "sentence": MISSED["sentence"]}]}))
        assert (story.headline, story.sentence) == (MISSED["headline"], MISSED["sentence"])
        assert named["headline"] in asked[0]

    def test_nothing_wrong_asks_nothing_more(self):
        asked = []
        _complete(MISSED, COURT, asked=asked)
        assert len(asked) == 1

    @pytest.mark.parametrize("name, url, outlet", [
        ("Harbor Post", "https://five.example/bridge", "Harbor Post"),
        # A feed that names itself by its address: the reader is shown the site's name.
        ("https://www.harborpost.org/", "https://www.harborpost.org/bridge", "Harborpost")])
    def test_the_outlet_as_the_reader_was_shown_it_is_no_stranger(self, name, url, outlet):
        article = {**BRIDGE, "source_name": name, "url": url}
        assert outlet in ms.prompt(show_name="", beat="", episode_date=DAY, told=[], recent=[], articles=[article],
                                   names=["Top News"], most=1)
        story = ms.Missed(MISSED["headline"], f"{MISSED['sentence'][:-1]}, the {outlet} reported.",
                          section="Top News", articles=[article])
        assert ms._foreign(story) == ""

    def test_one_story_named_twice_is_added_once(self):
        done = _complete(MISSED, {**MISSED, "articles": [3], "headline": "Mill Bridge closes in Westhaven"})
        assert len(done.items) == 1 and [s.left for s in done.left] == ["the digest tells it"]

    def test_an_unknown_section_is_the_first_one(self):
        assert _complete({**MISSED, "section": "Bridges"}).items[0].section == "Top News"

    def test_an_answer_in_words_adds_nothing(self):
        done = ms.complete(DIGEST, show_name="Orbit Daily", beat="", episode_date=DAY, articles=ARTICLES,
                           tokens=StoryTokens(), ask=lambda _p: "Nothing is missing.", fetch_more=_open, most=3)
        assert done.digest == DIGEST and not done.left


class TestWhatTheSecondReaderSees:
    def test_the_episode_the_past_week_and_the_list(self):
        asked: list = []
        _complete(asked=asked, recent=["Harbor board elects a new chair"])
        prompt = asked[0]
        assert "- Pier 4 crane passes its load test: The new crane lifted 410 tons" in prompt
        assert "- Also Today: Ostby yard hires forty welders: The yard starts them in January." in prompt
        assert "- Engineering Deep Dive: A crane stands" in prompt
        assert "- Harbor board elects a new chair" in prompt
        assert ("[2] Westhaven closes the Mill Bridge after inspectors find cracks | Harbor Post | Wednesday, "
                "December 23, 2026 | Inspectors found cracks in 12") in prompt
        assert "A look back at the harbor" not in prompt, "a post is no article"
        assert "one of: Top News\n" in prompt, "a list built from posts takes no story"
        assert "{" not in prompt.split("The shape of the answer")[0], "every field is filled in"

    def test_no_section_to_join_no_call(self):
        asked: list = []
        assert _complete(MISSED, digest="# Orbit Daily\n\nNo list today.\n", asked=asked).digest.endswith("today.\n")
        assert not asked


class TestTheRun:
    """``run_show._add_missed_stories``: the episode never depends on it."""

    class _Metrics(dict):
        def record(self, key, value):
            self[key] = value

    class _Config:
        name, slug, description, missed_stories = "Orbit Daily", "orbit", "Cranes and harbors", 2

    class _Tracker:
        def get_recent_headlines(self, days, *, exclude_today):
            assert days == 7 and exclude_today, "today's own first draft is no episode of the past"
            return ["Harbor board elects a new chair"]

    @pytest.fixture
    def run(self, monkeypatch):
        import engine.generator as generator
        import run_show
        asked: list = []

        def _call(prompt, **kw):
            asked.append((kw["model"], prompt))
            return json.dumps({"missed": [MISSED]}), {"model": kw["model"], "usage": {}}

        monkeypatch.setattr(generator, "_call_grok", _call)
        monkeypatch.setattr(generator, "peek_combined_script", lambda: None)
        monkeypatch.setattr(run_show, "_pipeline_budget_remaining", lambda: 3600.0)
        monkeypatch.setattr(lw, "read_more", lambda found, **_k: _open(found))

        def _run():
            metrics = self._Metrics()
            return run_show._add_missed_stories(
                DIGEST, self._Config(), metrics, articles=[dict(a) for a in ARTICLES], tokens=StoryTokens(),
                content_tracker=self._Tracker(), episode_date=DAY), metrics

        return _run, asked, monkeypatch

    def test_the_story_is_in_the_digest_the_next_steps_read(self, run):
        _run_it, asked, _mp = run
        digest, metrics = _run_it()
        assert f"3. **{MISSED['headline']}**" in digest
        assert metrics["missed_stories_added"] == 1 and metrics["missed_research_model"] == lw.RESEARCHER[0]
        assert len(asked) == 1 and "Harbor board elects a new chair" in asked[0][1]

    @pytest.mark.parametrize("failing", ["the call", "the time", "the script"])
    def test_the_digest_ships_as_it_was_whatever_fails(self, run, failing):
        import engine.generator as generator
        import run_show
        _run_it, _asked, mp = run

        def _down(*_a, **_k):
            raise RuntimeError("Service temporarily unavailable")

        if failing == "the call":
            mp.setattr(generator, "_call_grok", _down)
        elif failing == "the time":
            mp.setattr(run_show, "_pipeline_budget_remaining", lambda: 1000.0)
        else:
            mp.setattr(generator, "peek_combined_script", lambda: "a script")
        assert _run_it()[0] == DIGEST

    def test_it_runs_before_the_steps_that_tell_the_stories(self):
        source = (ROOT / "run_show.py").read_text(encoding="utf-8")
        calls = [source.index(f"x_thread = {step}(") for step in (
            "_claim_deep_dive_item", "_add_missed_stories", "_write_lead_item", "_write_short_items")]
        assert calls == sorted(calls)
        assert 'if getattr(config, "missed_stories", 0) and not is_deep_dive:' in source

    def test_a_missing_story_no_longer_sends_the_digest_back(self, run, monkeypatch):
        """Its lints ask for what this step does; drawing the whole digest
        again for it lost other stories."""
        import run_show
        from engine import generator
        from engine.digest_lint import LINTS
        from engine.lead_story import LeadStory
        assert set(ms.MENDS) <= set(LINTS)
        lead = LeadStory(seed=0, outlets=5, member_articles=[ARTICLES[0]])
        gone = LeadStory(seed=0, outlets=5, member_articles=[
            {"title": "Comet Arrives Over Patagonia Tonight", "url": "https://far.example/comet"}])

        def mended(config=self._Config(), lead_story=None, tokens=StoryTokens()):
            return run_show._mended_later(DIGEST, config, lead_story, tokens)
        assert mended() == mended(lead_story=lead) == ms.MENDS
        assert mended(lead_story=gone) == (), "the day's lead is missing: that is no addition"
        assert mended(tokens=None) == () and mended(config=object()) == ()
        monkeypatch.setattr(generator, "peek_combined_script", lambda: "a script")
        assert mended() == (), "nothing can be added, so the digest goes back"

    def test_the_lints_on_record_are_the_shipped_digests(self):
        source = (ROOT / "run_show.py").read_text(encoding="utf-8")
        again = source.index("_now_f, _now_m = _lint_again(")
        assert source.index("_judged = x_thread\n") < source.index("x_thread = _add_missed_stories(")
        assert source.index("x_thread, _essay_pages = _write_essay(") < again
        assert again < source.index("# Extract the daily hook (headline) from the digest")
        assert 'metrics.record("digest_lints_shipped", [f.lint for f in _now_f])' in source[again:again + 400]

    def test_only_shows_whose_items_are_written_from_their_pages_opt_in(self):
        """A story added here is one sentence until the item writer tells it."""
        shows = {p.stem: load_config(p) for p in sorted((ROOT / "shows").glob("*.yaml"))
                 if not p.name.startswith("_") and p.stem != "network_meta"}
        for slug, config in shows.items():
            assert not config.missed_stories or config.item_writer > config.missed_stories, slug
