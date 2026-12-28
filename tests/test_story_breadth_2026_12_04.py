"""Dec 4 2026 — the flagship news review, round two.

Both flagships missed the Tesla-SpaceX merger reports four wires carried.
The prompt cap was a recency sort, the "already covered" note matched on
function words, and SpaceX told three stories from a 41-article prompt.
Fixture: the titles, outlets and dates of the Dec 4 Tesla prompt pool.
"""
import json
from pathlib import Path

import yaml

from engine import digest_lint as DL
from engine import story_breadth as SB
from engine import story_recurrence as SR
from engine.config import load_config
from engine.newsletter_sanitizer import scrub_scaffold

ROOT = Path(__file__).resolve().parent.parent
POOL = json.loads((ROOT / "tests" / "fixtures" / "tesla_pool_2026_12_04.json").read_text())


def _pool():
    return [{"title": t, "source_name": o, "published_date": d,
             "url": f"https://example.com/{i}", "relevance_score": 0.0}
            for i, (t, o, d) in enumerate(POOL)]


class TestBreadth:
    def test_the_merger_reports_are_one_broad_story(self):
        arts = _pool()
        assert SB.mark_story_breadth(arts) >= 1
        merger = [a for a in arts if SB.is_broad(a) and "merger" in a["title"].lower()]
        outlets = {SB.outlet_key(a) for a in merger}
        assert {"reuters", "upi", "cnbc"} <= outlets

    def test_broad_stories_are_the_meeting_and_the_merger_only(self):
        arts = _pool()
        assert SB.mark_story_breadth(arts) == 2
        leads = {a["story_breadth_lead"] for a in arts if SB.is_broad(a)}
        assert all("merger" in lead.lower() for lead in leads), leads
        # Registration tables and an award joined at a looser threshold.
        for a in arts:
            if SB.is_broad(a):
                assert "registration" not in a["title"].lower(), a["title"]

    def test_a_broad_story_survives_a_recency_cap(self):
        arts = _pool()
        SB.mark_story_breadth(arts)
        # The Dec 3 wire reports are the oldest in the pool.
        for a in arts:
            if "merger" in a["title"].lower():
                a["published_date"] = "2026-12-01"
        n = SB.boost_broad_stories(arts)
        assert 1 <= n <= 2 * 3
        kept = sorted(arts, key=lambda a: (a["relevance_score"], a["published_date"]),
                      reverse=True)[:20]
        assert any("merger" in a["title"].lower() for a in kept)

    def test_the_boost_is_idempotent_and_capped_per_story(self):
        arts = _pool()
        SB.mark_story_breadth(arts)
        first = SB.boost_broad_stories(arts)
        assert SB.boost_broad_stories(arts) == 0
        stories = {}
        for a in arts:
            if a.get("story_breadth_boosted"):
                stories.setdefault(a["story_breadth_lead"], []).append(a)
        assert first == sum(len(v) for v in stories.values())
        for members in stories.values():
            assert len(members) <= SB.KEEP_PER_STORY
            assert len({SB.outlet_key(a) for a in members}) == len(members)

    def test_one_outlet_three_times_is_not_broad(self):
        arts = [{"title": "Tesla recalls Cybertruck over wiper motor fault",
                 "source_name": "Electrek", "url": f"https://e.co/{i}"} for i in range(3)]
        assert SB.mark_story_breadth(arts) == 0
        assert SB.listing_tag(arts[0]) == ""

    def test_the_listing_tag_is_a_fact(self):
        assert SB.listing_tag({"story_outlets": 4}) == " [4 outlets carry this story today]"
        assert SB.listing_tag({"story_outlets": 2}) == ""

    def test_the_switch_and_the_wiring(self):
        assert load_config(ROOT / "shows" / "tesla.yaml").story_breadth is True
        src = (ROOT / "run_show.py").read_text()
        assert "mark_story_breadth(" in src and "boost_broad_stories(" in src


def _window(n=40):
    """A Tesla-shaped window: every headline names the company and its chief."""
    eps = []
    for i in range(n):
        eps.append({"date": f"2026-11-{(i % 28) + 1:02d}", "headlines": [
            f"Elon Musk says Tesla owners get update number {i} soon",
            f"Tesla Model {i} owners report charging change",
        ]})
    eps.append({"date": "2026-11-30", "headlines": [
        "Tesla and SpaceX boards form committees to study merger"]})
    return eps


class TestRecurrencePrecision:
    def test_names_every_headline_carries_are_no_match(self):
        idx = SR.RecurrenceIndex(_window())
        assert idx.match("Elon Musk tells Tesla owners about a solar roof") is None

    def test_a_rare_shared_subject_still_matches(self):
        idx = SR.RecurrenceIndex(_window())
        m = idx.match("Tesla chair says no SpaceX merger agreement from committees yet")
        assert m is not None and "merger" in m["headline"].lower()

    def test_a_small_window_is_unchanged(self):
        eps = [{"date": "2026-11-30", "headlines": ["Elon Musk says Tesla owners get update"]}]
        idx = SR.RecurrenceIndex(eps)
        assert idx.match("Elon Musk says Tesla owners get another update") is not None

    def test_several_outlets_today_is_a_development(self):
        idx = SR.RecurrenceIndex(_window())
        arts = [{"title": "Tesla chair says no SpaceX merger agreement from committees yet",
                 "story_outlets": 4},
                {"title": "Tesla chair says no SpaceX merger agreement from committees yet"}]
        notes = SR.annotate_articles(arts, idx)
        assert notes[0].lstrip().startswith("[RUNNING-STORY NOTE")
        assert "4 outlets" in notes[0] and "full item" in notes[0]
        assert "RUNNING-STORY NOTE" not in notes[1]

    def test_neither_note_reaches_a_reader(self):
        idx = SR.RecurrenceIndex(_window())
        note = SR.annotate_articles(
            [{"title": "Tesla chair says no SpaceX merger agreement from committees yet",
              "story_outlets": 3}], idx)[0]
        text = "**Item** body [3 outlets carry this story today]\n" + note.strip() + "\nNext line."
        out = scrub_scaffold(text)
        assert "outlets carry" not in out and "RUNNING-STORY" not in out
        assert "Next line." in out


DIGEST = """**HOOK:** Starship's next booster rolled to the pad overnight.

### Top News
1. **Booster 19 rolls to the pad: NASASpaceflight**
SpaceX moved Booster 19 to the orbital launch mount. Source: https://example.com/b19

2. **Starlink adds a ground station: SpaceNews**
A new gateway opened in Alaska. Source: https://example.com/gw

### Engineering Deep Dive
Why hot staging changes the interstage mass budget, with numbers.
"""


def _ctx(n=40):
    arts = [{"title": f"Unrelated filler headline number {i}", "url": f"https://f.co/{i}"}
            for i in range(n)]
    for o in ("Reuters", "CNBC", "upi"):
        arts.append({"title": "Tesla and SpaceX yet to agree on merger terms",
                     "source_name": o, "url": f"https://{o.lower()}.com/merger",
                     "story_outlets": 3,
                     "story_breadth_lead": "Tesla and SpaceX yet to agree on merger terms"})
    return {"articles": arts}


class TestLints:
    def test_an_untold_broad_story_fires_and_names_the_headline(self):
        fired, metrics = DL.run_digest_lints(DIGEST, ["broad_story_told"], _ctx())
        assert [f.lint for f in fired] == ["broad_story_told"]
        assert "yet to agree on merger" in fired[0].note and "3 outlets" in fired[0].note
        assert metrics["broad_stories_untold"] == 1

    def test_told_by_url_or_by_words_passes(self):
        by_url = DIGEST.replace("https://example.com/gw", "https://cnbc.com/merger")
        fired, metrics = DL.run_digest_lints(by_url, ["broad_story_told"], _ctx())
        assert not fired and metrics["broad_stories_untold"] == 0
        by_words = DIGEST.replace(
            "2. **Starlink adds a ground station: SpaceNews**",
            "2. **Tesla, SpaceX have not agreed merger terms: Reuters**")
        fired, _ = DL.run_digest_lints(by_words, ["broad_story_told"], _ctx())
        assert not fired

    def test_the_measure_form_never_fires(self):
        fired, metrics = DL.run_digest_lints(DIGEST, ["broad_story_told_measure"], _ctx())
        assert not fired and metrics["broad_stories_untold"] == 1

    def test_no_broad_story_means_nothing_to_measure(self):
        fired, metrics = DL.run_digest_lints(
            DIGEST, ["broad_story_told"], {"articles": [{"title": "x", "url": "u"}]})
        assert not fired and "broad_stories_untold" not in metrics

    def test_thin_selection_fires_only_on_a_full_prompt(self):
        fired, metrics = DL.run_digest_lints(DIGEST, ["thin_selection"], _ctx())
        assert [f.lint for f in fired] == ["thin_selection"]
        assert metrics["thin_selection_items"] == 2
        fired, metrics = DL.run_digest_lints(DIGEST, ["thin_selection"], _ctx(n=5))
        assert not fired and metrics["thin_selection"] == 0

    def test_no_note_carries_a_quotable_sentence(self):
        fired, _ = DL.run_digest_lints(DIGEST, ["thin_selection"], _ctx())
        assert "“" not in fired[0].note and '"' not in fired[0].note


class TestOptIns:
    def test_the_flagships_fire(self):
        for slug in ("spacex", "tesla"):
            assert "broad_story_told" in load_config(ROOT / "shows" / f"{slug}.yaml").digest_lints
        sx = load_config(ROOT / "shows" / "spacex.yaml").digest_lints
        # Dec 28 2026: deep_dive_distinct is out, the essay is written last
        # (engine/essay_writer.py).
        assert "thin_selection" in sx and "deep_dive_distinct" not in sx

    def test_the_other_news_shows_measure_first(self):
        for slug in ("models_agents", "ai_chips", "mag7", "omni_view", "omni_view_world",
                     "fascinating_frontiers", "planetterrian", "modern_investing"):
            lints = yaml.safe_load((ROOT / "shows" / f"{slug}.yaml").read_text())["digest_lints"]
            assert "broad_story_told_measure" in lints, slug
            assert "broad_story_told" not in lints, slug

    def test_every_listed_lint_exists(self):
        for name in ("broad_story_told", "broad_story_told_measure", "thin_selection"):
            assert name in DL.LINTS and name in DL.CONTEXT_LINTS

    def test_spacex_brief_sends_company_news_to_top_news(self):
        text = (ROOT / "shows" / "prompts" / "spacex_digest.txt").read_text()
        assert "genuinely IS a market story" not in text
        assert "merger, acquisition or ownership change" in text
        assert "its own Top News item" in text


class TestFlatPrice:
    def test_a_move_that_rounds_to_zero_is_flat(self):
        from shows.hooks.tesla import _format_change_for_speech as f
        assert f("▲ $0.17 (0.0%)") == "up seventeen cents, essentially flat"
        assert "zero" not in f("▼ $0.03 (0.0%)")
        assert f("▲ $0.57 (0.1%)").endswith("zero point one percent")


class TestSpaceXNamesTheRatio:
    def test_the_spacex_briefs_say_first_principles_ratio(self):
        # Dec 4 2026 (operator): the same name First Principles Daily uses.
        for name in ("spacex_digest.txt", "spacex_podcast.txt"):
            text = (ROOT / "shows" / "prompts" / name).read_text()
            assert "Idiot Index" not in text, name
            assert "First Principles Ratio" in text, name
