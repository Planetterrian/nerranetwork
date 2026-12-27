"""The turn of the year on the investing show (Dec 27 2026).

Dec 26 and 27 2026 aired "Wall Street closed Friday" with Thursday's figures:
Friday was Christmas, and both prompts said a weekend's levels "are Friday's
closes". New Year's Day 2027 is a Friday too. The same mornings would have
stated the NASDAQ "up zero percent year to date" before any 2027 session had
traded, and slow days would still have asked for "the most recent 2026
developments".
"""

import datetime as dt
import re
from pathlib import Path

import pytest

from engine import slow_news
from shows.hooks import modern_investing as mi

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = [ROOT / "shows/prompts/modern_investing_digest.txt",
           ROOT / "shows/prompts/modern_investing_podcast.txt"]


@pytest.fixture
def clock(monkeypatch):
    """Set the UTC clock the hook and the market calendar read."""
    def _set(iso):
        now = dt.datetime.fromisoformat(iso).replace(tzinfo=dt.timezone.utc)

        class _Date(dt.date):
            @classmethod
            def today(cls):
                return cls(now.year, now.month, now.day)

        class _DateTime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return now.astimezone(tz) if tz else now.replace(tzinfo=None)

        monkeypatch.setattr(dt, "date", _Date)
        monkeypatch.setattr(dt, "datetime", _DateTime)
    return _set


def _tracker(start=23235.63, year=2026):
    t = mi._fresh_tracker()
    t["metadata"].update(inception_date="2026-03-16", nasdaq_inception_close=22374.18,
                         nasdaq_ytd_year=year, nasdaq_ytd_start_close=start)
    return t


def _first_line(monkeypatch, tracker, year_start, current):
    monkeypatch.setattr(mi, "_fetch_nasdaq_close",
                        lambda for_date=None: year_start if for_date else current)
    mi._compute_benchmark_state(tracker)
    return mi._build_benchmark_block(tracker)


class TestWeekendClosesAreNamedByTheirRealDay:
    @pytest.mark.parametrize("now, day", [
        ("2026-12-26T09:30", "Thursday"),   # Christmas was the Friday
        ("2026-12-27T09:30", "Thursday"),
        ("2027-01-02T09:30", "Thursday"),   # New Year's Day is the Friday
        ("2027-01-03T09:30", "Thursday"),
        ("2027-01-09T09:30", "Friday"),     # an ordinary weekend is unchanged
        ("2027-01-10T09:30", "Friday"),
        ("2027-03-27T09:30", "Thursday"),   # Good Friday
        ("2027-01-06T09:30", "Friday"),     # a weekday: the rule is not in play
    ])
    def test_day(self, clock, now, day):
        clock(now)
        assert mi._weekend_close_day() == day

    def test_both_prompts_take_the_day_from_the_calendar(self):
        for path in PROMPTS:
            text = path.read_text(encoding="utf-8")
            line = next(ln for ln in text.splitlines() if "on a saturday or sunday" in ln.lower())
            assert "{weekend_close_day}'s close" in line, path.name
            assert not re.search(r"(these|levels) are friday's closes", text, re.I), path.name

    def test_the_script_stage_has_a_default(self):
        assert 'pod_vars.setdefault("weekend_close_day", "Friday")' in (
            ROOT / "engine/pipeline.py").read_text(encoding="utf-8")


class TestNoYearToDateBeforeTheYearHasTraded:
    @pytest.mark.parametrize("now", ["2027-01-01T00:30", "2027-01-01T09:30", "2027-01-02T09:30",
                                     "2027-01-03T09:30", "2027-01-04T09:30"])
    def test_the_year_that_ended_is_stated_instead(self, clock, monkeypatch, now):
        clock(now)
        block = _first_line(monkeypatch, _tracker(), 25187.0, 25187.0)
        line = block.split("\n", 1)[0]
        assert "finished 2026 +8.40% for the year" in line
        assert "no 2027 session has closed yet" in line
        assert "+0.00%" not in line and "YTD" not in block
        assert "+12.57%" in line  # the since-inception figure still stands

    def test_the_figure_survives_the_next_run(self, clock, monkeypatch):
        clock("2027-01-01T09:30")
        tracker = _tracker()
        _first_line(monkeypatch, tracker, 25187.0, 25187.0)
        clock("2027-01-04T09:30")
        assert "finished 2026 +8.40%" in _first_line(monkeypatch, tracker, 25187.0, 25187.0)

    def test_year_to_date_returns_after_the_first_close(self, clock, monkeypatch):
        clock("2027-01-05T09:30")
        line = _first_line(monkeypatch, _tracker(), 25000.0, 25250.0).split("\n", 1)[0]
        assert "YTD +1.00%" in line and "finished 2026" not in line

    def test_december_is_unchanged(self, clock, monkeypatch):
        clock("2026-12-31T09:30")
        line = _first_line(monkeypatch, _tracker(), 0.0, 25187.0).split("\n", 1)[0]
        assert "YTD +8.40%" in line and "session" not in line

    def test_an_unknown_last_year_is_never_guessed(self, clock, monkeypatch):
        clock("2027-01-01T09:30")
        line = _first_line(monkeypatch, _tracker(year=2025), 25187.0, 25187.0).split("\n", 1)[0]
        assert "finished" not in line and "no 2027 session has closed yet" in line


def test_slow_day_directions_name_no_year():
    assert not [h for h in slow_news._VARIATION_HINTS if re.search(r"\b20\d\d\b", h)]


class TestARaceIsNotFinishedTheDayAfterItStarts:
    """Offshore North, Monday 11 January 2027: EMIRA IV's own race starts on
    the Sunday and takes about ten days. The status block said FINISHED."""

    def _line(self, day):
        from engine.offshore_north_status import campaign_status_from_files

        text = campaign_status_from_files(now=dt.datetime(2027, 1, day, 10, tzinfo=dt.timezone.utc))
        return next(ln for ln in text.splitlines() if ln.startswith("- RORC Transatlantic Race start"))

    def test_before_the_start(self):
        assert "NOT STARTED — 6 days to go" in self._line(4)

    @pytest.mark.parametrize("day, ago", [(11, "1 day"), (18, "8 days")])
    def test_the_mondays_it_is_at_sea(self, day, ago):
        line = self._line(day)
        assert "FINISHED" not in line and "ended" not in line
        assert f"STARTED — started {ago} ago" in line and "Treat it as still racing" in line

    def test_a_race_with_a_finish_window_still_finishes(self):
        from engine.offshore_north_status import race_state

        utc = dt.timezone.utc
        assert race_state(dt.datetime(2026, 11, 1, tzinfo=utc), dt.datetime(2026, 11, 30, tzinfo=utc),
                          dt.datetime(2026, 12, 5, tzinfo=utc)) == "FINISHED"

    def test_the_page_counts_to_the_start_and_then_says_started(self):
        """The calendar row keeps no start/end window (a window needs both
        dates, and no finish is on record); its label reads the row's date."""
        from jinja2 import Environment

        src = (ROOT / "templates/offshore_north_dashboard.html.j2").read_text(encoding="utf-8")
        expr = re.search(r'data-date="(\{\{.*?\}\})"', src).group(1)
        render = Environment(autoescape=True).from_string(expr).render
        assert render(e={"date": "2027-01-10", "status": "upcoming"}) == "2027-01-10"
        assert render(e={"date": "2027", "status": "tbc"}) == ""
        assert render(e={"date": "2026-02-16", "status": "done"}) == ""
        assert "st.dataset.start || st.dataset.date" in src
        assert "else if (!e) { st.textContent = 'started'" in src
        assert "isNaN(e) ? 'started' : 'done'" in src
