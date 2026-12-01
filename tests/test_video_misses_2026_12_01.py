"""Dec 1 2026: the three EN video misses, read show by show.

docs/reviews/video_misses_2026_12_01.md. The network medians moved with the
show mix; ``_same_show_shift`` reads each show against itself. The hook-Short
motion clip now opens every EN show's hook Short.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.generate_dashboard import (  # noqa: E402
    _experiment_live_metrics, _same_show_shift)

ANCHOR = dt.date(2026, 12, 1)


def _rec(show, published, value, *, kind="long", field="avp_by_age", age=7,
         channel="en"):
    return {"show": show, "kind": kind, "channel": channel,
            "published": published.isoformat(), field: {str(age): value}}


def _write(tmp_path, recs):
    (tmp_path / "api").mkdir(parents=True, exist_ok=True)
    vids = {f"v{i}": r for i, r in enumerate(recs)}
    (tmp_path / "api" / "youtube_early_reach.json").write_text(
        json.dumps({"videos": vids}), encoding="utf-8")


def _days(start, n):
    return [start + dt.timedelta(days=k) for k in range(n)]


class TestSameShowShift:
    def _mix_change(self, tmp_path):
        # Three shows that each improve by 1 point; in the window two NEW
        # low-AVP shows join. The network median falls, every show rose.
        recs = []
        prior = _days(ANCHOR - dt.timedelta(days=7 + 14 + 20), 6)
        window = _days(ANCHOR - dt.timedelta(days=7 + 10), 6)
        for show, base in (("a", 15.0), ("b", 12.0), ("c", 10.0)):
            recs += [_rec(show, d, base) for d in prior]
            recs += [_rec(show, d, base + 1) for d in window]
        for show in ("new1", "new2"):
            recs += [_rec(show, d, 5.0) for d in window]
        _write(tmp_path, recs)

    def test_a_mix_change_never_reads_as_a_decline(self, tmp_path):
        self._mix_change(tmp_path)
        assert _same_show_shift(tmp_path, ANCHOR, kind="long",
                                field="avp_by_age", age=7, digits=1) == 1.0

    def test_a_show_without_its_own_baseline_is_left_out(self, tmp_path):
        self._mix_change(tmp_path)
        # Only the three shows with a prior count: still 1.0, and with
        # min_shows above three there is no reading at all.
        assert _same_show_shift(tmp_path, ANCHOR, kind="long",
                                field="avp_by_age", age=7, min_shows=4) is None

    def test_ratio_for_reach(self, tmp_path):
        recs = []
        prior = _days(ANCHOR - dt.timedelta(days=3 + 7 + 20), 5)
        window = _days(ANCHOR - dt.timedelta(days=3 + 6), 5)
        for show, base in (("a", 40), ("b", 10), ("c", 6)):
            recs += [_rec(show, d, base, kind="short", field="views_by_age", age=3)
                     for d in prior]
            recs += [_rec(show, d, base / 2, kind="short", field="views_by_age", age=3)
                     for d in window]
        _write(tmp_path, recs)
        assert _same_show_shift(tmp_path, ANCHOR, kind="short",
                                field="views_by_age", age=3, window_days=7,
                                ratio=True) == 0.5

    def test_unread_is_none_never_zero(self, tmp_path):
        assert _same_show_shift(tmp_path, ANCHOR, kind="long",
                                field="avp_by_age", age=7) is None
        _write(tmp_path, [])
        assert _same_show_shift(tmp_path, ANCHOR, kind="long",
                                field="avp_by_age", age=7) is None

    def test_other_channels_never_pool(self, tmp_path):
        recs = []
        prior = _days(ANCHOR - dt.timedelta(days=7 + 14 + 20), 4)
        window = _days(ANCHOR - dt.timedelta(days=7 + 10), 4)
        for show in ("a", "b", "c"):
            recs += [_rec(show, d, 10.0, channel="ru") for d in prior]
            recs += [_rec(show, d, 20.0, channel="ru") for d in window]
        _write(tmp_path, recs)
        assert _same_show_shift(tmp_path, ANCHOR, kind="long",
                                field="avp_by_age", age=7) is None

    def test_the_dashboard_carries_all_three(self, tmp_path):
        self._mix_change(tmp_path)
        (tmp_path / "api" / "youtube_stats.json").write_text(
            json.dumps({"generated": ANCHOR.isoformat() + "T00:00:00Z", "shows": {}}),
            encoding="utf-8")
        (tmp_path / "digests").mkdir()
        out = _experiment_live_metrics(tmp_path)
        assert out["long_avp_age7_same_show_pts_en"] == 1.0
        assert "long_hold5_age7_same_show_pts_en" in out
        assert "short_reach_d3_same_show_ratio_en" in out


class TestHookMotionOnEveryEnShortShow:
    def test_every_en_show_that_uploads_a_hook_short_runs_the_clip(self):
        from engine.config import load_config
        missing = []
        for path in sorted((ROOT / "shows").glob("*.yaml")):
            if path.name.startswith("_"):
                continue
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            yt = raw.get("youtube") or {}
            if not yt.get("enabled"):
                continue
            cfg = load_config(path)
            # The interview show is not a run_show show and the weekly
            # dialogue show renders no hook Short of its own.
            if cfg.slug in ("age_of_ai", "dp_pod"):
                continue
            if (getattr(cfg.youtube, "channel", "en") or "en") != "en":
                continue
            if not cfg.youtube.hook_short_motion:
                missing.append(cfg.slug)
        assert missing == []
