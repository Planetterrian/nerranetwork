"""Fact-check Dec 1-7 2026: dates, moves and figures that aired wrong.

Each class pins one fix from the Dec 8 fact-check pass:

* Vancouver Ep070/Ep071: Environment Canada's previous night was read as
  "tonight" on the morning show (``engine.local_conditions``).
* Prediction Markets Ep074-Ep076: Polymarket's "in 24 hours" move came from
  a different price field than the probability printed beside it
  (``engine.prediction_board._poly_move``); a prompt instruction was read on
  air; a ruling's side and a halt's start date were reversed.
* MAG 7: the podcast prompt had no episode date at all.
* Fascinating Frontiers, AI Chips, Omni View: day words, counts, calendar
  dates, widened background and disagreeing figures (prompt shapes).
* Tesla Ep684/Ep685: "up thirteen cents, or zero percent".
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = ROOT / "shows" / "prompts"


def _prompt(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


# ----------------------------------------------------------------- Vancouver --
def _feed(*periods: str, issued: str = "Forecast issued 4:00 PM PST Monday 30 November 2026") -> str:
    entries = "".join(
        f"<entry><title>{name}: x</title><updated>x</updated>"
        f'<summary type="html">{name} text. {issued}</summary></entry>'
        for name in periods)
    return ("<feed><entry><title>No watches or warnings in effect, Vancouver</title>"
            "<updated>x</updated><summary>No watches or warnings in effect.</summary></entry>"
            + entries + "</feed>")


# Tue Dec 1 2026, 12:15 UTC = 05:15 in Vancouver (the show's slot).
TUESDAY_RUN = dt.datetime(2026, 12, 1, 12, 15, tzinfo=dt.timezone.utc)


class TestPastForecastPeriods:
    def test_local_date_is_the_episode_day_in_vancouver_and_collingwood(self):
        from engine.local_conditions import local_date_for
        assert local_date_for(-123.115, TUESDAY_RUN) == dt.date(2026, 12, 1)
        assert local_date_for(-80.22, TUESDAY_RUN) == dt.date(2026, 12, 1)
        # 03:00 UTC Tuesday is still Monday evening in Vancouver.
        late = dt.datetime(2026, 12, 1, 3, 0, tzinfo=dt.timezone.utc)
        assert local_date_for(-123.115, late) == dt.date(2026, 11, 30)

    def test_yesterdays_night_is_dropped_on_the_morning_show(self):
        """Ep070: 'Monday night' on the Tuesday episode aired as 'tonight'."""
        from engine.local_conditions import weather_article
        xml = _feed("Monday night", "Tuesday", "Tuesday night", "Wednesday")
        art = weather_article(49.245, -123.115, "Vancouver", fetch=lambda url: xml,
                              now=TUESDAY_RUN)
        body = art["content_text"]
        assert "- Monday night:" not in body
        assert "- Tuesday:" in body and "- Tuesday night:" in body
        assert art["description"].startswith("Tuesday:")

    def test_yesterdays_day_period_is_dropped_too(self):
        from engine.local_conditions import drop_past_periods
        kept = drop_past_periods([("Monday", "a"), ("Monday night", "b"), ("Tuesday", "c")],
                                 dt.date(2026, 12, 1))
        assert [k[0] for k in kept] == ["Tuesday"]

    def test_today_and_tonight_follow_the_issue_stamp(self):
        from engine.local_conditions import is_past_period
        today = dt.date(2026, 12, 1)
        assert is_past_period("Tonight", today, dt.date(2026, 11, 30))
        assert not is_past_period("Tonight", today, dt.date(2026, 12, 1))
        assert not is_past_period("Today", today, None)

    def test_a_later_weekday_is_never_past(self):
        from engine.local_conditions import is_past_period
        today = dt.date(2026, 12, 1)  # Tuesday
        for name in ("Tuesday", "Tuesday night", "Wednesday", "Sunday night"):
            assert not is_past_period(name, today)

    def test_the_last_period_is_never_dropped(self):
        from engine.local_conditions import drop_past_periods
        kept = drop_past_periods([("Monday night", "b")], dt.date(2026, 12, 1))
        assert kept == [("Monday night", "b")]

    def test_issue_stamp_is_read(self):
        from engine.local_conditions import _issue_date
        assert _issue_date(_feed("Tuesday")) == dt.date(2026, 11, 30)
        assert _issue_date("<feed/>") is None

    def test_prompts_keep_the_periods_day_name(self):
        pod = _prompt("vancouver_podcast.txt")
        dig = _prompt("vancouver_digest.txt")
        assert "keeps the day name the briefing gives it" in pod
        assert "a period for a day before the episode's date is left out" in pod
        assert "under the day name the weather article gives it" in dig


# --------------------------------------------------------- Prediction Markets --
def _poly_event(markets):
    return {"title": "Will X happen?", "slug": "will-x", "volume24hr": 500000,
            "volume": 2000000, "startDate": "2026-09-20T00:00:00Z",
            "endDate": "2027-01-01T00:00:00Z", "tags": [], "markets": markets}


NOW = dt.datetime(2026, 12, 6, 11, 7, tzinfo=dt.timezone.utc)


class TestPolymarketMoveBasis:
    def test_move_is_measured_on_the_displayed_price(self):
        """24h ago on the trade basis is last - change (0.39); the move printed
        is the displayed 22% minus that, never the raw trade-price change."""
        from engine.prediction_board import _poly_move
        m = {"oneDayPriceChange": -0.14, "lastTradePrice": 0.25}
        assert _poly_move(m, 0.22) == pytest.approx(0.22 - (0.25 + 0.14))

    def test_wide_book_states_no_move(self):
        from engine.prediction_board import polymarket_articles
        ev = _poly_event([{"groupItemTitle": "", "outcomePrices": '["0.22", "0.78"]',
                           "oneDayPriceChange": -0.14, "lastTradePrice": 0.35}])
        arts = polymarket_articles(fetch=lambda url: [ev], now=NOW)
        assert arts and "in 24 hours" not in arts[0]["content_text"]

    def test_consistent_move_is_printed_from_the_displayed_price(self):
        from engine.prediction_board import polymarket_articles
        ev = _poly_event([{"groupItemTitle": "", "outcomePrices": '["0.22", "0.78"]',
                           "oneDayPriceChange": -0.08, "lastTradePrice": 0.23}])
        body = polymarket_articles(fetch=lambda url: [ev], now=NOW)[0]["content_text"]
        # 24h ago on the trade basis = 0.31; displayed 0.22 => -9.0 points,
        # the same subtraction a listener does from yesterday's 31%.
        assert "-9.0 points in 24 hours" in body

    def test_without_last_trade_the_venue_change_stands(self):
        from engine.prediction_board import _poly_move
        assert _poly_move({"oneDayPriceChange": 0.04}, 0.455) == pytest.approx(0.04)
        assert _poly_move({}, 0.455) is None

    def test_a_past_close_date_is_not_scheduled(self):
        """Ep075 aired a close date six weeks past as 'scheduled to close'."""
        from engine.prediction_board import polymarket_articles
        ev = _poly_event([{"groupItemTitle": "", "outcomePrices": '["0.40", "0.60"]'}])
        ev["endDate"] = "2026-10-28T00:00:00Z"
        body = polymarket_articles(fetch=lambda url: [ev], now=NOW)[0]["content_text"]
        assert "Scheduled to close" not in body
        assert "(2026-10-28) has already passed" in body


class TestPredictionMarketsPrompt:
    def test_the_phrase_limit_cannot_be_read_aloud(self):
        """Ep074 aired 'the one place in this segment to hear the phrase implied probability'."""
        p = _prompt("prediction_markets_podcast.txt")
        assert 'Say "implied probability"' not in p
        assert "no sentence talks about the wording, the segment or how it is built" in p

    def test_ruling_side_and_order_dates_are_copied(self):
        p = _prompt("prediction_markets_podcast.txt")
        assert "ruled for or against" in p
        assert "a start date is never told as an end date" in p


# ---------------------------------------------------------------- date prompts --
class TestEpisodeDateInPodcastPrompts:
    @pytest.mark.parametrize("name", ["mag7_podcast.txt", "fascinating_frontiers_podcast.txt"])
    def test_prompt_carries_the_episode_date(self, name):
        assert "{date}" in _prompt(name)

    def test_the_date_placeholder_is_supplied_to_every_podcast_prompt(self):
        """``{date}`` is a pod_var in build_podcast_template_vars — both the
        combined and the two-pass path render the podcast prompt from it."""
        src = (ROOT / "engine" / "pipeline.py").read_text(encoding="utf-8")
        assert '"date": today_str,' in src

    @pytest.mark.parametrize("slug", ["mag7", "fascinating_frontiers"])
    def test_prompt_renders_with_the_date(self, slug):
        from engine.config import load_config
        from engine.generator import load_prompt
        from engine.pipeline import build_podcast_template_vars
        cfg = load_config(str(ROOT / "shows" / f"{slug}.yaml"))
        v = build_podcast_template_vars(cfg, episode_num=5, today_str="December 08, 2026",
                                        effective_hook="H",
                                        template_vars={"today_str": "December 08, 2026"})
        v.pop("_pod_vars")
        v["digest"] = "D"
        assert "December 08, 2026" in load_prompt(cfg.llm.podcast_prompt_file, v)

    def test_mag7_day_word_rule(self):
        p = _prompt("mag7_podcast.txt")
        assert "computed from the item's own date against the episode's date" in p
        assert "never turned into a count of days, months or years" in p

    def test_fascinating_frontiers_timing_and_count_rules(self):
        d = _prompt("fascinating_frontiers_digest.txt")
        assert "**WHEN, AGAINST THE EPISODE'S DATE**" in d
        assert "never tomorrow, and never named by its own weekday" in d
        assert "**A COUNT KEEPS ITS NOUN**" in d
        p = _prompt("fascinating_frontiers_podcast.txt")
        assert "released before dawn that day" in p
        assert "a candidate is never told as confirmed" in p

    def test_ai_chips_calendar_dates_are_copied(self):
        assert "never re-derived from a weekday" in _prompt("ai_chips_digest.txt")
        assert "never recomputed from a weekday" in _prompt("ai_chips_podcast.txt")

    @pytest.mark.parametrize("name", ["omni_view_digest.txt", "omni_view_world_digest.txt"])
    def test_omni_view_scope_and_arithmetic(self, name):
        d = _prompt(name)
        assert "never extended into a span of years" in d
        assert "equal" in d and "arithmetic of the totals" in d


# ---------------------------------------------------------------------- Tesla --
class TestTeslaFlatMove:
    def test_sub_tenth_percent_keeps_two_decimals(self):
        from shows.hooks.tesla import _pct_text
        assert _pct_text(0.0306) == "0.03%"
        assert _pct_text(-0.04) == "0.04%"
        assert _pct_text(3.43) == "3.4%"
        assert _pct_text(0.05) == "0.1%"

    def test_spoken_flat_for_either_form(self):
        from shows.hooks.tesla import _format_change_for_speech as f
        assert f("▲ $0.13 (0.03%)") == "up thirteen cents, essentially flat"
        assert f("▲ $0.17 (0.0%)") == "up seventeen cents, essentially flat"
        assert "zero" not in f("▼ $0.03 (0.01%)")
        assert f("▲ $13.73 (3.4%)").endswith("or three point four percent")

    def test_change_str_uses_the_helper(self):
        src = (ROOT / "shows" / "hooks" / "tesla.py").read_text(encoding="utf-8")
        assert "({_pct_text(pct)})" in src
        assert "({abs(pct):.1f}%)" not in src


def test_x_post_listing_carries_its_own_date_for_day_words():
    """SpaceX Dec 1-7: "today"/"tonight" copied from X posts made the day
    before the episode (5 errors). The prompt listing stamps an X post's
    own date beside its text so a day word is read against that date."""
    from pathlib import Path

    src = Path(__file__).resolve().parents[1].joinpath("run_show.py").read_text()
    assert 'art.get("source_kind") == "x_post"' in src
    assert "X post published {pub}" in src
