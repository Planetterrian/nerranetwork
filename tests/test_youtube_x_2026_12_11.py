"""Dec 11 2026 YouTube + X check (docs/reviews/youtube_x_check_2026_12_11.md).

Release on upload, the map-cut A/B stopped, and a follow-up day's YouTube
title leads with what changed.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from engine.youtube_titles import (
    is_repeat_title,
    prefer_fresh_title,
    recent_long_titles,
)

ROOT = Path(__file__).resolve().parent.parent


def _defaults():
    return yaml.safe_load((ROOT / "shows" / "_defaults.yaml").read_text(encoding="utf-8"))


class TestReadoutSwitches:
    def test_release_on_upload_and_map_kept(self):
        yt = _defaults()["youtube"]
        assert yt["youtube_release_mode"] == "upload"
        assert yt["long_form_skip_map"] == "off"

    def test_register_records_both_outcomes(self):
        reg = yaml.safe_load((ROOT / "docs" / "experiments.yaml").read_text(encoding="utf-8"))
        rows = {e["id"]: e for e in reg["experiments"]} if isinstance(reg, dict) else {
            e["id"]: e for e in reg}
        for eid in ("youtube-release-ab-2026-12-01", "long-form-skip-map-2026-11-24"):
            assert rows[eid]["status"] == "done"
            assert "2026-12-11" in rows[eid]["outcome"]
        assert "youtube-title-fresh-2026-12-11" in rows


class TestFreshTitle:
    TESLA_YESTERDAY = ["Tesla Cybercab Rides Launch in Miami Public Test"]
    TESLA_TODAY = [
        "Tesla Cybercab Rides Launch in Miami With 200 Cabs",
        "Tesla Robotaxi Hits Second State as Miami Cybercabs Go Live",
        "Tesla Registers 215 Cybercabs in Florida for Unsupervised Rides",
    ]

    def test_tesla_dec_11_ships_the_change(self):
        out = prefer_fresh_title(self.TESLA_TODAY, self.TESLA_YESTERDAY,
                                 show_name="Tesla Shorts Time")
        assert out[0] == "Tesla Robotaxi Hits Second State as Miami Cybercabs Go Live"
        assert sorted(out) == sorted(self.TESLA_TODAY)

    def test_a_different_story_on_the_same_subject_is_not_a_repeat(self):
        assert not is_repeat_title(
            "Anthropic Raises Frontier Misalignment Risk to Low",
            ["Anthropic Links Pretraining Data to Misalignment"],
            show_name="Models & Agents")

    def test_unchanged_when_all_repeat_or_nothing_recent(self):
        v = ["Tesla SpaceX Merger Talks End Over Valuation Dispute"]
        assert prefer_fresh_title(v, ["Tesla SpaceX Merger Talks End Over Valuation Differences"]) == v
        assert prefer_fresh_title(self.TESLA_TODAY, []) == self.TESLA_TODAY

    def test_never_rewrites_a_candidate(self):
        out = prefer_fresh_title(self.TESLA_TODAY, self.TESLA_YESTERDAY)
        assert set(out) == set(self.TESLA_TODAY)

    def test_recent_titles_read_the_index_window(self, tmp_path):
        rows = [
            {"kind": "long", "published": "2026-12-10", "title": "A"},
            {"kind": "short", "published": "2026-12-10", "title": "S"},
            {"kind": "long", "published": "2026-12-11", "title": "today"},
            {"kind": "long", "published": "2026-12-01", "title": "old"},
            {"kind": "long", "published": "2026-12-09", "title": "B"},
        ]
        (tmp_path / "youtube_videos.json").write_text(json.dumps({"videos": rows}))
        assert recent_long_titles(tmp_path, today="2026-12-11") == ["A", "B"]
        assert recent_long_titles(tmp_path / "missing", today="2026-12-11") == []


class TestWiring:
    def test_run_show_and_metric(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert "prefer_fresh_title(yt_title_variants" in src
        assert '"youtube_title_repeat_demoted"' in (ROOT / "engine" / "pipeline.py").read_text(
            encoding="utf-8")
