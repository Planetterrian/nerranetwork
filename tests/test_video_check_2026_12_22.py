"""Dec 22 2026 video check (docs/reviews/video_check_2026_12_22.md).

* A video the Analytics report left out of a successful batch is a measured
  zero, so the day-3 reads stop counting only the videos that got views.
* The growth readout's four-week totals are four CONSECUTIVE weeks, and a
  week missing a snapshot is filled from the Analytics day series.
* The hook-Short motion clip is off where its readout read MISS; the
  long-form motion opening and the Short's identity cut run as A/Bs.
"""

from __future__ import annotations

import datetime as _dt
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_youtube_growth as growth  # noqa: E402
import fetch_youtube_analytics as fya  # noqa: E402


def _row(vid, published):
    return {"video_id": vid, "published": published}


class TestQuietVideosAreMeasuredZeros:
    def test_missing_from_a_good_batch_is_zero(self):
        rows = [_row("a", "2026-12-10"), _row("b", "2026-12-10")]
        got = {"a": {"views": 12}}
        out = fya.quiet_video_zeros(rows, ["a", "b"], got, "2026-11-22", "2026-12-20")
        assert set(out) == {"b"}
        assert out["b"]["views"] == 0 and out["b"]["no_activity"] is True

    def test_too_young_or_outside_the_window_is_not_filled(self):
        rows = [_row("young", "2026-12-18"), _row("old", "2026-10-01"),
                _row("undated", "")]
        out = fya.quiet_video_zeros(rows, ["young", "old", "undated"], {},
                                    "2026-11-22", "2026-12-20")
        assert out == {}

    def test_age_three_is_the_first_filled_day(self):
        rows = [_row("x", "2026-12-17")]
        assert "x" in fya.quiet_video_zeros(rows, ["x"], {}, "2026-11-22", "2026-12-20")

    def test_only_days_the_report_covers(self):
        rows = [_row("seen", "2026-12-15"), _row("q1", "2026-12-14"),
                _row("q2", "2026-12-16")]
        quiet = {"q1": {"views": 0}, "q2": {"views": 0}}
        out = fya.covered_zeros(rows, quiet, {"seen": {"views": 3}})
        assert set(out) == {"q1"}
        # A night the report answered nothing covers nothing.
        assert fya.covered_zeros(rows, quiet, {}) == {}

    def test_the_fetch_fills_only_after_a_successful_query(self):
        src = (ROOT / "scripts" / "fetch_youtube_analytics.py").read_text(encoding="utf-8")
        assert "if len(_FAILED_QUERIES) == _failed_before:" in src
        # Joined after the curve queries: a zero never spends a curve.
        assert src.index("metrics_by_video.setdefault(_vid, _zero)") > \
            src.index("curve = _retention_curve(")


def _week(end, views=100, subs=1):
    return {"week_ending": end, "views": views, "net_subscribers": subs,
            "subscribers": 500, "views_source": "snapshots"}


class TestFourWeeksAreConsecutive:
    def test_a_gap_is_not_summed_as_four_weeks(self):
        series = [_week(d) for d in ("2026-10-26", "2026-11-02", "2026-12-14", "2026-12-21")]
        s = growth.growth_summary(series)
        assert s["views_4w"] is None and s["net_subscribers_4w"] is None

    def test_consecutive_weeks_sum(self):
        series = [_week(d) for d in ("2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21")]
        assert growth.growth_summary(series)["views_4w"] == 400

    def test_prior_block_must_end_the_week_before(self):
        ends = ["2026-10-19", "2026-10-26", "2026-11-02", "2026-11-09",
                "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21"]
        s = growth.growth_summary([_week(d) for d in ends])
        assert s["views_4w"] == 400 and s["views_prior_4w"] is None

    def test_a_missing_snapshot_week_is_filled_from_analytics(self):
        end = _dt.date(2026, 12, 7)
        days = [{"day": (end - _dt.timedelta(days=i)).isoformat(), "views": 10,
                 "subscribersGained": 2, "subscribersLost": 1} for i in range(28)]
        history = {"rows": [
            {"channel": "en", "date": "2026-12-14", "subscribers": 600, "total_views": 9000},
            {"channel": "en", "date": "2026-12-07", "subscribers": 590, "total_views": 8000},
            # 2026-11-30 missing: the week ending Dec 7 has no start.
        ]}
        stats = {"channels": {"en": {"day_series": days}}}
        rows = growth.weekly_series(history, stats=stats)["en"]
        filled = [r for r in rows if r["week_ending"] == "2026-12-07"]
        assert filled and filled[0]["views"] == 70 and filled[0]["net_subscribers"] == 7
        assert filled[0]["views_source"] == "analytics"


MOTION_OFF = ("ai_chips", "mag7", "models_agents", "modern_investing",
              "omni_view", "unintended_consequences")
MOTION_KEPT = ("tesla", "spacex", "fascinating_frontiers", "planetterrian",
               "first_principles", "models_agents_beginners")


def _yt(slug):
    return (yaml.safe_load((ROOT / "shows" / f"{slug}.yaml").read_text(encoding="utf-8"))
            or {}).get("youtube") or {}


class TestVideoSwitches:
    def test_hook_motion_off_where_the_holdout_matched_it(self):
        for slug in MOTION_OFF:
            assert _yt(slug).get("hook_short_motion") is False, slug
        # Kept: the flagships, and Planetterrian, whose clip also opens its
        # RU/FR dub Shorts (engine/hook_motion_share.py).
        for slug in MOTION_KEPT:
            assert _yt(slug).get("hook_short_motion") is True, slug

    def test_long_form_motion_and_identity_cut_run_as_ab(self):
        d = yaml.safe_load((ROOT / "shows" / "_defaults.yaml").read_text(encoding="utf-8"))
        assert d["youtube"]["long_form_motion_open"] == "ab"
        assert d["youtube"]["shorts_skip_identity"] == "ab"

    def test_long_form_motion_only_for_a_long_youtube_will_show(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        i = src.index("# ---- Long-form motion opening (Dec 1 2026")
        block = src[i:i + 1200]
        assert "if _policy_publish_long:" in block
        assert "or config.video_podcast.enabled" not in block

    def test_the_register_carries_the_readouts(self):
        reg = yaml.safe_load((ROOT / "docs" / "experiments.yaml").read_text(encoding="utf-8"))
        items = reg if isinstance(reg, list) else reg.get("experiments", reg)
        by_id = {e.get("id"): e for e in items}
        assert by_id["hook-short-motion-all-en-2026-12-01"].get("outcome")
        assert by_id["long-form-motion-open-2026-12-01"]["status"] == "reading"
        assert by_id["shorts-skip-identity-2026-12-01"]["status"] == "reading"
