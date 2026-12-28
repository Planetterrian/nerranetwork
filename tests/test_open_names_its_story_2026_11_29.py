"""What the videos open on (Nov 29 2026, proposals A-F, operator-approved).

Review: docs/reviews/show_content_for_video_2026_11_29.md. Every video is
built from the episode's opening: the hook Short is its first 35 s, the
long-form loses half its viewers by 30 s, and the title bundle and the
thumbnail are written from the hook. So:

A. The hook names its subject first and keeps its number's qualifier.
B. The lead is the day's biggest nameable story; every title is about it.
C. A one-day share move in a hook or a title is checked against the quote.
D. SpaceX, Tesla, FPD and UC expand only on thin days; Also Today stops at
   five and content farms never reach a prompt.
E. Modern Investing says one reminder sentence up top and the full
   disclaimer before the trade; no TFSA specimen seeds its titles.
F. A story another show on the same YouTube channel led with in the last two
   days is never the lead again (it may still be told).
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "shows" / "prompts"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# --- A + B -------------------------------------------------------------------

class TestTheOpening:
    def test_hook_shape_names_the_subject_and_keeps_the_qualifier(self):
        text = _read("shows/prompts/_shared/hook_shape.txt")
        low = text.lower()
        assert "the subject comes first" in low
        assert "keeps every word the source attached to it" in low
        assert "never move a number earlier by dropping the word that limits it" in low
        assert "[preferred primary source]" in text
        # Shape only: no specimen.
        assert '"' not in text and not re.search(r"\d", text)

    def test_cold_open_chooses_the_biggest_story(self):
        from engine.intros import build_cold_open_spec

        spec = build_cold_open_spec("tesla")
        assert "CHOOSE THE RIGHT STORY" in spec
        assert "biggest story that a viewer would recognise by name" in spec
        assert "never takes the lead from the biggest story" in spec
        assert "the named subject first" in spec
        assert "never move a number earlier by dropping the word that limits it" in spec

    def test_every_title_is_about_the_lead_story(self):
        text = _read("shows/prompts/_shared/youtube_title_bundle.txt")
        assert "Every TITLE is about the LEAD STORY" in text
        assert "never\n  instead of it" in text


# --- C -----------------------------------------------------------------------

class TestPriceMoves:
    QUOTES = {"NVDA": 2.1, "TSLA": 5.22, "META": 3.1, "AMZN": 4.0}

    @pytest.mark.parametrize("text,ticker,pct", [
        ("Nvidia's 34 percent Monday gain after Huang's reinstatement shows "
         "how policy support can override governance questions.", "NVDA", 34.0),
        ("Tesla shares rose 5.2 percent on Friday after the launch.", "TSLA", 5.2),
        ("Meta shares jumped three percent today.", "META", 3.0),
        ("Nvidia shares fell thirty-four percent Monday.", "NVDA", -34.0),
    ])
    def test_a_one_day_move_is_read(self, text, ticker, pct):
        from engine.price_moves import stated_moves

        (m,) = stated_moves(text)
        assert (m.ticker, m.pct) == (ticker, pct)

    @pytest.mark.parametrize("text", [
        "Nvidia stock is up forty-two percent this year.",
        "Apple's China shipments fell 10 percent.",
        "Tesla's deliveries rose 20 percent on Friday.",
        "Canada's main index fell 10 percent from its August peak.",
        "Tesla and Nvidia shares rose 4 percent today.",
    ])
    def test_a_period_or_business_figure_is_never_a_quote(self, text):
        from engine.price_moves import stated_moves

        assert stated_moves(text) == []

    def test_a_contradicted_move_is_a_mismatch(self):
        from engine.price_moves import mismatches

        bad = mismatches("Nvidia's 34 percent Monday gain shows the point.", self.QUOTES)
        assert bad == [{"ticker": "NVDA", "stated_pct": 34.0, "quote_pct": 2.1}]
        assert mismatches("Tesla shares rose 5.2 percent on Friday.", self.QUOTES) == []
        assert mismatches("Meta shares fell three percent today.", self.QUOTES)  # wrong sign

    def test_an_unquoted_ticker_is_unchecked(self):
        from engine.price_moves import checked_count, mismatches

        text = "Apple shares jumped 40 percent today."
        assert mismatches(text, self.QUOTES) == [] and checked_count(text, self.QUOTES) == 0

    def test_titles_with_a_contradicted_move_are_dropped(self):
        from engine.price_moves import drop_mismatched_titles

        titles = ["Nvidia Shares Jump 34 Percent Monday", "Nvidia's Huang Returns as CEO"]
        assert drop_mismatched_titles(titles, self.QUOTES) == ["Nvidia's Huang Returns as CEO"]

    def test_committed_quotes_read_only_fresh_files(self, tmp_path):
        from engine.price_moves import committed_quotes

        api = tmp_path / "api"
        api.mkdir()
        (api / "mag7_quotes.json").write_text(json.dumps({"quotes": [
            {"ticker": "NVDA", "change_pct": 0.8, "bar_date": "2026-11-27"},
            {"ticker": "AAPL", "change_pct": 1.0, "bar_date": "2026-11-01"},
        ]}))
        (api / "tsla.json").write_text(json.dumps(
            {"price": 400.0, "prev_close": 380.0, "fetched_at": "2026-11-29T10:00:00Z"}))
        q = committed_quotes(tmp_path, dt.date(2026, 11, 29))
        assert q == {"NVDA": 0.8, "TSLA": 5.26}

    def test_the_lint_measures_then_fires(self):
        from engine.digest_lint import run_digest_lints

        digest = "**HOOK:** Nvidia's 34 percent Monday gain shows how fast policy moves.\n"
        ctx = {"quotes": self.QUOTES}
        fired, metrics = run_digest_lints(digest, ["hook_price_move_measure"], context=ctx)
        assert fired == [] and metrics["hook_price_move_mismatch"] == 1
        fired, _ = run_digest_lints(digest, ["hook_price_move"], context=ctx)
        assert fired and "NVDA" in fired[0].note

    def test_replay_on_committed_hooks_finds_only_the_known_case(self):
        from engine.digest_lint import hook_line
        from engine.price_moves import stated_moves

        found = []
        for path in (ROOT / "digests").glob("*/*_Ep*_202611*.md"):
            hook = hook_line(path.read_text(encoding="utf-8"))
            found += [(path.parent.name, m.ticker) for m in stated_moves(hook or "")]
        assert len(found) <= 3, found

    def test_wired_on_the_market_shows_and_the_title_path(self):
        for slug in ("mag7", "ai_chips", "modern_investing", "tesla", "spacex"):
            lints = yaml.safe_load(_read(f"shows/{slug}.yaml"))["digest_lints"]
            assert "hook_price_move_measure" in lints, slug
        src = _read("run_show.py")
        assert "drop_mismatched_titles(" in src
        assert 'ctx["quotes"] = committed_quotes(' in src
        assert '"youtube_title_price_move_dropped"' in _read("engine/pipeline.py")


# --- D -----------------------------------------------------------------------

class TestNaturalLength:
    @pytest.mark.parametrize("slug,floor", [
        ("spacex", 640), ("tesla", 1000),
        ("first_principles", 700), ("unintended_consequences", 770),
    ])
    def test_the_floor_is_a_thin_day_tripwire(self, slug, floor):
        show = yaml.safe_load(_read(f"shows/{slug}.yaml"))
        assert show["llm"]["min_digest_words"] == floor
        # Dec 28 2026: off where the pages behind the items write them and a
        # second reader adds the stories a thin digest lacks.
        assert show["llm"]["digest_expand_below_target"] is not bool(show.get("missed_stories"))

    # Dec 9 2026: moved on their own (Patrick's every-day-publishing call).
    @pytest.mark.parametrize("slug,skip", [("first_principles", 720),
                                           ("unintended_consequences", 650)])
    def test_the_pinned_skip_floors_did_not_move(self, slug, skip):
        assert yaml.safe_load(_read(f"shows/{slug}.yaml"))["llm"]["min_podcast_publish_words"] == skip

    def test_also_today_stops_at_five(self):
        text = _read("shows/prompts/_shared/also_today.txt")
        assert "never more than five" in text
        assert "twelve when twelve qualify" not in text

    @pytest.mark.parametrize("url,excluded", [
        ("https://fourweekmba.com/tesla-marketing/", True),
        ("https://www.fourweekmba.com/x", True),
        ("https://finance.biggo.com/news/123", True),
        ("https://cwibc.co.id/stellantis", True),
        ("https://tradersunion.com/news/x", True),
        ("https://example.com/fourweekmba.com-review", False),
        ("https://www.reuters.com/business/autos/", False),
    ])
    def test_content_farms_never_reach_a_prompt(self, url, excluded):
        from engine.utils import NETWORK_EXCLUDE_URL_PATTERNS

        hit = any(re.search(p, url, re.IGNORECASE) for p in NETWORK_EXCLUDE_URL_PATTERNS)
        assert hit is excluded


# --- E -----------------------------------------------------------------------

class TestModernInvestingOpening:
    def test_one_sentence_up_top_the_full_text_before_the_trade(self):
        text = _read("shows/prompts/modern_investing_podcast.txt")
        seg3 = text[text.index("3. [One-sentence reminder"):text.index("4. [Market Pulse")]
        assert "Quick reminder, this show is education and entertainment, not financial advice." in seg3
        assert "simulated" not in seg3.lower()
        seg6 = text[text.index("6. [Practice Investment of the Day"):text.index("7. [")]
        assert ("The Practice Investment of the Day uses simulated trades with no real money. "
                "I'm not a licensed financial advisor and this isn't financial advice.") in seg6
        assert "woven into the first 45 seconds" not in text

    def test_the_reminder_is_found_before_the_map(self):
        from engine.short_furniture import _DISCLAIMER_RE

        assert _DISCLAIMER_RE.search(
            "Quick reminder, this show is education and entertainment, not financial advice.")

    def test_the_pick_chapter_still_skips_the_disclaimer(self):
        from engine.config import load_config

        cfg = load_config(ROOT / "shows" / "modern_investing.yaml")
        (pick,) = [m for m in cfg.chapters.section_markers
                   if m.title == "Practice Investment of the Day"]
        assert not re.search(pick.pattern, "The Practice Investment of the Day uses "
                             "simulated trades with no real money.", re.IGNORECASE)

    @pytest.mark.parametrize("rel", [
        "shows/prompts/modern_investing_podcast.txt",
        "shows/prompts/modern_investing_system.txt",
        "shows/prompts/modern_investing_digest.txt",
    ])
    def test_no_tfsa_specimen(self, rel):
        for q in re.findall(r'"([^"\n]{20,})"', _read(rel)):
            assert "TFSA" not in q, q
        assert "positions in your TFSA" not in _read(rel)


# --- F -----------------------------------------------------------------------

def _digest(root: Path, show_dir: str, name: str, hook: str) -> None:
    d = root / "digests" / show_dir
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(f"**HOOK:** {hook}\n\n### Top News\n", encoding="utf-8")


def _show(root: Path, slug: str, channel: str = "en", enabled: bool = True) -> None:
    (root / "shows").mkdir(exist_ok=True)
    (root / "shows" / f"{slug}.yaml").write_text(yaml.safe_dump({
        "youtube": {"enabled": enabled, "channel": channel},
        "episode": {"output_dir": f"digests/{slug}"},
    }), encoding="utf-8")


class TestSiblingLead:
    HOOK = "The FCC has authorized SpaceX to deploy one million satellites for orbital data centers."

    def test_sibling_hooks_read_the_same_channel_inside_two_days(self, tmp_path):
        from engine.digest_lint import sibling_hooks

        for s, ch, on in (("spacex", "en", True), ("ff", "en", True), ("ru", "ru", True),
                          ("off", "en", False)):
            _show(tmp_path, s, ch, on)
        _digest(tmp_path, "ff", "FF_Ep300_20261126.md", self.HOOK)
        _digest(tmp_path, "ff", "FF_Ep290_20261120.md", "An old story about comets.")
        _digest(tmp_path, "ru", "RU_Ep10_20261126.md", self.HOOK)
        _digest(tmp_path, "off", "OFF_Ep10_20261126.md", self.HOOK)
        _digest(tmp_path, "spacex", "SX_Ep177_20261126.md", self.HOOK)
        got = sibling_hooks(tmp_path, "spacex", "en", dt.date(2026, 11, 27))
        assert got == [("2026-11-26 ff", self.HOOK)]

    def test_the_same_story_fires_a_different_story_does_not(self):
        from engine.digest_lint import run_digest_lints

        ctx = {"sibling_hooks": [("2026-11-26 fascinating_frontiers", self.HOOK)],
               "beat_terms": ["SpaceX", "Starship", "Starlink"]}
        same = ("**HOOK:** FCC approval for up to one million orbital AI satellites lets "
                "SpaceX test constant-solar computing.\n")
        fired, m = run_digest_lints(same, ["hook_led_sibling"], context=ctx)
        assert fired and m["hook_led_sibling"] == 1
        assert "never drop it" in fired[0].note
        other = "**HOOK:** Starship's next flight moved to December after a valve fault.\n"
        fired, m = run_digest_lints(other, ["hook_led_sibling"], context=ctx)
        assert fired == [] and m["hook_led_sibling"] == 0

    def test_wired_on_the_ten_en_video_news_shows(self):
        for slug in ("ai_chips", "fascinating_frontiers", "mag7", "models_agents",
                     "models_agents_beginners", "modern_investing", "omni_view",
                     "planetterrian", "spacex", "tesla"):
            data = yaml.safe_load(_read(f"shows/{slug}.yaml"))
            assert "hook_led_sibling" in data["digest_lints"], slug
            assert (data.get("youtube") or {}).get("enabled"), slug
        assert 'ctx["sibling_hooks"] = sibling_hooks(' in _read("run_show.py")


def test_every_new_lint_is_in_the_closed_vocabulary():
    from engine.digest_lint import CONTEXT_LINTS, LINTS

    for name in ("hook_price_move", "hook_price_move_measure", "hook_led_sibling"):
        assert name in LINTS and name in CONTEXT_LINTS
