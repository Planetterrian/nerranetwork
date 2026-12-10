"""The YouTube workflow check of Dec 10 2026.

1. The growth readout's weekly views: a week whose channel total fell
   (videos deleted) reads its views from the Analytics ``day_series``
   instead of going null — EN's week to Dec 2 (the Nov 29 RSS-copy removal)
   had nulled every four-week views total until Dec 30.
2. A run that crosses UTC midnight commits under the date it started on:
   First Principles Ep186 (Dec 9) committed as "first_principles 2026-12-10".
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_youtube_growth as g  # noqa: E402


def _history(start=dt.date(2026, 10, 1), days=36, views_per_day=1000):
    return {"rows": [{"date": (start + dt.timedelta(days=i)).isoformat(),
                      "channel": "en", "subscribers": 100 + i,
                      "total_views": views_per_day * i} for i in range(days)]}


def _deleted_on(hist, day, lost=26_000):
    for r in hist["rows"]:
        if r["date"] >= day:
            r["total_views"] -= lost
    return hist


def _day_series(start, days, views=900):
    return [{"day": (start + dt.timedelta(days=i)).isoformat(), "views": views,
             "subscribersGained": 1, "subscribersLost": 0} for i in range(days)]


class TestWeeklyViewsAfterDeletion:
    def test_a_deleted_week_reads_views_from_analytics(self):
        hist = _deleted_on(_history(), "2026-10-29")
        stats = {"channels": {"en": {"day_series": _day_series(dt.date(2026, 10, 1), 36)}}}
        weeks = g.weekly_series(hist, stats=stats)["en"]
        hit = [w for w in weeks if w["views_source"] == "analytics"]
        assert len(hit) == 1 and hit[0]["views"] == 6300
        assert all(w["views"] is not None for w in weeks)
        assert g.growth_summary(weeks)["views_4w"] is not None

    def test_clean_weeks_keep_the_snapshot_difference(self):
        stats = {"channels": {"en": {"day_series": _day_series(dt.date(2026, 10, 1), 36)}}}
        weeks = g.weekly_series(_history(), stats=stats)["en"]
        assert all(w["views"] == 7000 and w["views_source"] == "snapshots" for w in weeks)

    def test_a_partial_day_series_never_fills_a_week(self):
        hist = _deleted_on(_history(), "2026-10-29")
        # The series stops two days short of the deleted week's end (Oct 29).
        stats = {"channels": {"en": {"day_series": _day_series(dt.date(2026, 10, 1), 27)}}}
        weeks = g.weekly_series(hist, stats=stats)["en"]
        bad = [w for w in weeks if w["views"] is None]
        assert len(bad) == 1 and bad[0]["views_source"] is None
        assert g.growth_summary(weeks)["views_4w"] is None

    def test_no_stats_is_the_old_behaviour(self):
        weeks = g.weekly_series(_deleted_on(_history(), "2026-10-29"))["en"]
        assert any(w["views"] is None for w in weeks)

    def test_build_passes_the_stats_file(self):
        src = (ROOT / "scripts" / "build_youtube_growth.py").read_text(encoding="utf-8")
        assert "weekly_series(history, stats=stats)" in src


class TestRunDateIsPinned:
    WF = (ROOT / ".github" / "workflows" / "run-show.yml").read_text(encoding="utf-8")
    CP = (ROOT / "scripts" / "checkpoint_publish.sh").read_text(encoding="utf-8")

    def test_the_date_is_pinned_before_the_pipeline(self):
        pin = self.WF.index('NERRA_RUN_DATE=$(date -u +%Y-%m-%d)" >> "$GITHUB_ENV"')
        assert pin < self.WF.index("- name: Run show pipeline")

    def test_both_commits_use_the_pinned_date(self):
        assert ('git commit -m "Auto-generated: ${{ matrix.show }} '
                '${NERRA_RUN_DATE:-$(date -u +%Y-%m-%d)}"') in self.WF
        assert "${NERRA_RUN_DATE:-$(date -u +%Y-%m-%d)} (audio)" in self.CP
        assert "$(date +%Y-%m-%d)\"" not in self.WF.split("Pin the run's date")[1].split(
            "push_show_artifacts")[0]
