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


MOTION_OFF_2026_12_22 = ("ai_chips", "mag7", "models_agents", "modern_investing",
                         "omni_view", "unintended_consequences")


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
            # Dec 22 2026: the readout read MISS and the clip came off where
            # the holdout matched it (tests/test_video_check_2026_12_22.py).
            if cfg.slug in MOTION_OFF_2026_12_22:
                continue
            if (getattr(cfg.youtube, "channel", "en") or "en") != "en":
                continue
            if not cfg.youtube.hook_short_motion:
                missing.append(cfg.slug)
        assert missing == []


class TestReleaseAb:
    def test_shipped_on_the_slot(self):
        # The dataclass stays on the slot; the network runs the A/B from the
        # defaults (Patrick, Dec 1 2026: two weeks, readout Dec 15).
        from engine.config import YouTubeConfig
        assert YouTubeConfig().youtube_release_mode == "slot"
        defaults = yaml.safe_load((ROOT / "shows" / "_defaults.yaml").read_text(encoding="utf-8"))
        assert defaults["youtube"]["youtube_release_mode"] == "upload"  # decided Dec 11 2026
        for path in (ROOT / "shows").glob("*.yaml"):
            if path.name.startswith("_"):
                continue
            yt = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("youtube") or {}
            assert "youtube_release_mode" not in yt, path.name

    def test_the_arm_is_a_hash_half_and_half_with_its_own_salt(self):
        from engine.long_form_motion import arm_for as motion_arm
        from engine.release_schedule import youtube_release_arm
        from engine.thumbnail_v2 import arm_for as thumb_arm
        arms = [youtube_release_arm("tesla", ep) for ep in range(600, 800)]
        assert set(arms) == {"slot", "upload"}
        assert 80 <= arms.count("upload") <= 120
        assert youtube_release_arm("tesla", 683) == youtube_release_arm("tesla", 683)
        # Not the thumbnail's or the motion's split.
        same_t = sum((youtube_release_arm("tesla", e) == "upload")
                     == (thumb_arm("tesla", e) == "v2") for e in range(600, 800))
        same_m = sum((youtube_release_arm("tesla", e) == "upload")
                     == (motion_arm("tesla", e) == "long_motion_open") for e in range(600, 800))
        assert same_t < 140 and same_m < 140

    def test_modes(self):
        from types import SimpleNamespace as NS

        from engine.release_schedule import youtube_release_arm, youtube_release_for
        def cfg(mode):
            return NS(slug="spacex", youtube=NS(youtube_release_mode=mode))
        assert youtube_release_for(cfg("slot"), 180) == "slot"
        assert youtube_release_for(cfg("upload"), 180) == "upload"
        assert youtube_release_for(cfg("bogus"), 180) == "slot"
        assert youtube_release_for(cfg("ab"), 180) == youtube_release_arm("spacex", 180)

    def test_run_show_turns_the_slot_off_only_on_the_upload_arm(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert "_release_on = _release_arm == _RELEASE_SLOT" in src
        assert src.count("release=_release_arm,") == 2
        pipe = (ROOT / "engine" / "pipeline.py").read_text(encoding="utf-8")
        assert 'metrics.record("youtube_release_arm"' in pipe

    def test_the_arm_rides_to_the_readout(self):
        for rel in ("scripts/fetch_youtube_analytics.py", "scripts/track_early_reach.py"):
            assert '"release"' in (ROOT / rel).read_text(encoding="utf-8"), rel
        from engine.youtube_index import record_video
        import inspect
        assert "release" in inspect.signature(record_video).parameters

    def test_readout_reads_each_show_against_itself(self):
        from scripts.build_youtube_growth import release_ab
        vids = {}
        k = 0
        for show, base in (("a", 40), ("b", 10), ("c", 6)):
            for arm, mult in (("slot", 1), ("upload", 2)):
                for _ in range(8):
                    k += 1
                    vids[f"s{k}"] = {"kind": "short", "channel": "en", "window": "hook_open",
                                     "show": show, "release": arm,
                                     "views_by_age": {"3": base * mult}}
        out = release_ab({"videos": vids})
        assert out["upload_over_slot_by_show"] == 2.0
        assert out["verdict"] == "upload_ahead"
        assert out["arms"]["slot"]["shorts"] == 24

    def test_readout_is_none_until_both_arms_have_enough(self):
        from scripts.build_youtube_growth import release_ab
        out = release_ab({"videos": {}})
        assert out["verdict"] is None and out["upload_over_slot_by_show"] is None
