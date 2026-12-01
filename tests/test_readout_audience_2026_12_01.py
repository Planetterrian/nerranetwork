"""Fix 7 of the Nov 24 review-loop review: every readout carries what the
audience did around the ship date (scripts/readout_audience.py).

Synthetic fixtures only — no committed analytics file is read here.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from scripts import readout_audience as ra
from scripts.readout_register import build_readouts

D = dt.date


def _week_keys(first_monday: dt.date, n: int):
    return [(first_monday + dt.timedelta(days=7 * i)).isoformat() for i in range(n)]


def _history(show_before, show_after, rest_before, rest_after, ship=D(2026, 10, 15)):
    """Four ledger weeks wholly before *ship*, its week, four wholly after."""
    keys = _week_keys(D(2026, 9, 14), 9)  # Mondays Sep 14 .. Nov 9
    weeks = {}
    for i, k in enumerate(keys):
        if i < 4:
            s, r = show_before, rest_before
        elif i == 4:
            s, r = 999, 999  # the ship week is never read
        else:
            s, r = show_after, rest_after
        weeks[k] = {"tesla": s, "spacex": r, "newshow": 0 if i < 4 else 500}
    return {"weeks": weeks}


def _audit(before, after, show="tesla", ship=D(2026, 10, 15)):
    rows = []
    for i in range(1, 8):
        rows.append({"show": show, "date": (ship - dt.timedelta(days=i)).isoformat(), "score": before})
        rows.append({"show": show, "date": (ship + dt.timedelta(days=i)).isoformat(), "score": after})
    return rows


class TestShowsForEntry:
    def test_explicit_list_wins(self):
        assert ra.shows_for_entry({"id": "spacex-x", "shows": ["tesla"]}) == ["tesla"]

    def test_explicit_network(self):
        assert ra.shows_for_entry({"id": "spacex-x", "title": "SpaceX", "shows": "network"}) == []

    def test_metric_suffix(self):
        assert ra.shows_for_entry({"id": "x", "metric": "editorial_score_14d_omni_view"}) == ["omni_view"]

    def test_title_aliases(self):
        assert ra.shows_for_entry({"id": "fpd-uc-review-2026-11-12", "title": "x"}) == [
            "first_principles", "unintended_consequences"]

    def test_beginners_does_not_name_its_parent(self):
        assert ra.shows_for_entry({"id": "x", "title": "Models & Agents for Beginners: y"}) == [
            "models_agents_beginners"]

    def test_a_desk_does_not_name_omni_view(self):
        assert ra.shows_for_entry({"id": "x", "title": "Omni View Europe gets a map"}) == []

    @pytest.mark.parametrize("eid", ["slate-2026-10-17", "network-review-2026-10-13",
                                     "slate-review-2026-11-13", "six-month-review-2026-11-03",
                                     "review-2026-10-31", "review-24h-2026-10-18"])
    def test_a_slate_is_network_wide(self, eid):
        assert ra.shows_for_entry({"id": eid, "title": "SpaceX price, MIT picks, Tesla"}) == []

    def test_a_show_review_stays_the_shows(self):
        assert ra.shows_for_entry({"id": "omni-view-review-2026-11-13", "title": "x"}) == ["omni_view"]

    def test_too_many_shows_is_network_wide(self):
        title = "Tesla, SpaceX, MIT, Omni View and Planetterrian"
        assert ra.shows_for_entry({"id": "x", "title": title}) == []


class TestDownloads:
    def test_windows_skip_the_ship_week_and_net_out_the_rest(self):
        h = _history(100, 80, 1000, 1100)
        out = ra.download_windows(h, ["tesla"], D(2026, 10, 15), D(2026, 12, 1))
        assert out["weeks_before"] == 4 and out["weeks_after"] == 4
        assert out["show_change_pct"] == -20.0
        # newshow (0 before) is not in the control; spacex +10%.
        assert out["rest_of_network_change_pct"] == 10.0
        assert out["vs_network_pts"] == -30.0

    def test_after_weeks_must_have_ended(self):
        h = _history(100, 80, 1000, 1100)
        out = ra.download_windows(h, ["tesla"], D(2026, 10, 15), D(2026, 10, 30))
        assert out["weeks_after"] == 1

    def test_small_base_is_unmeasured_never_a_huge_rate(self):
        h = _history(4, 80, 1000, 1100)
        out = ra.download_windows(h, ["tesla"], D(2026, 10, 15), D(2026, 12, 1))
        assert out["show_change_pct"] is None and out["vs_network_pts"] is None

    def test_missing_ledger_is_none_not_zero(self):
        out = ra.download_windows({}, ["tesla"], D(2026, 10, 15), D(2026, 12, 1))
        assert out["show_before"] is None and out["network_change_pct"] is None


class TestAuditAndRetention:
    def test_audit_needs_enough_episodes(self):
        rows = _audit(6, 7)[:6]
        out = ra.audit_windows(rows, ["tesla"], D(2026, 10, 15), D(2026, 12, 1))
        assert out["change"] is None

    def test_audit_change(self):
        out = ra.audit_windows(_audit(6, 7), ["tesla"], D(2026, 10, 15), D(2026, 12, 1))
        assert out["change"] == 1.0

    def test_retention_reads_age_seven_en_only_and_waits_for_age(self):
        vids = {}
        for i in range(4):
            vids[f"b{i}"] = {"channel": "en", "kind": "long", "show": "tesla",
                             "published": f"2026-10-0{i + 2}", "avp_by_age": {"7": 10}}
            vids[f"a{i}"] = {"channel": "en", "kind": "long", "show": "tesla",
                             "published": f"2026-10-2{i}", "avp_by_age": {"7": 14}}
            vids[f"r{i}"] = {"channel": "ru", "kind": "long", "show": "tesla",
                             "published": f"2026-10-2{i}", "avp_by_age": {"7": 90}}
        out = ra.retention_windows(vids, ["tesla"], D(2026, 10, 15), D(2026, 12, 1))
        assert out["long"]["change_pts"] == 4.0
        # Read on Oct 25 the after-side videos are not yet seven days old.
        early = ra.retention_windows(vids, ["tesla"], D(2026, 10, 15), D(2026, 10, 25))
        assert early["long"]["after"] is None


class TestFlagAndRegister:
    def _root(self, tmp_path: Path, history, audit):
        (tmp_path / "api").mkdir()
        (tmp_path / "api" / "op3_history.json").write_text(json.dumps(history))
        (tmp_path / "api" / "editorial_score_history.json").write_text(json.dumps({"rows": audit}))
        return tmp_path

    def test_audit_up_audience_down_flags(self, tmp_path):
        src = ra.AudienceSources(self._root(tmp_path, _history(100, 80, 1000, 1100), _audit(6, 7)))
        entry = {"id": "tesla-thing-2026-10-15", "title": "Tesla thing", "shipped": "2026-10-15",
                 "readout": "2026-11-15", "status": "reading", "target": "t"}
        doc = build_readouts([entry], {}, D(2026, 12, 1), audience=src)
        row = doc["needs_human_read"][0]
        assert row["audience"]["flag"] == "audit_up_audience_down"
        assert doc["audience_flags"] == ["tesla-thing-2026-10-15"]

    def test_no_flag_when_audience_held(self, tmp_path):
        src = ra.AudienceSources(self._root(tmp_path, _history(100, 110, 1000, 1100), _audit(6, 7)))
        entry = {"id": "tesla-thing", "title": "Tesla", "shipped": "2026-10-15",
                 "readout": "2026-11-15", "status": "reading"}
        doc = build_readouts([entry], {}, D(2026, 12, 1), audience=src)
        assert doc["audience_flags"] == []

    def test_network_entries_never_flag(self, tmp_path):
        src = ra.AudienceSources(self._root(tmp_path, _history(100, 80, 1000, 1100), _audit(6, 7)))
        entry = {"id": "slate-2026-10-15", "title": "Tesla", "shipped": "2026-10-15",
                 "readout": "2026-11-15", "status": "reading"}
        row = build_readouts([entry], {}, D(2026, 12, 1), audience=src)["needs_human_read"][0]
        assert row["audience"]["scope"] == "network" and row["audience"]["flag"] is None

    def test_without_sources_rows_are_unchanged(self):
        entry = {"id": "x", "shipped": "2026-10-15", "readout": "2026-11-15", "status": "reading"}
        row = build_readouts([entry], {}, D(2026, 12, 1))["needs_human_read"][0]
        assert "audience" not in row

    def test_summary_line_never_prints_zero_for_unmeasured(self):
        line = ra.summary_line({"shows": ["tesla"], "downloads": {}, "audit": {},
                                "retention": {}, "flag": None})
        assert "—" in line and "+0" not in line


def test_the_slate_lists_audience_flags(tmp_path, monkeypatch):
    from scripts import review_slate
    (tmp_path / "api").mkdir()
    (tmp_path / "api" / "register_readouts.json").write_text(json.dumps({
        "misses": [], "audience_flags": ["tesla-thing"],
        "with_metric": [], "needs_human_read": [{"id": "tesla-thing", "audience": {
            "downloads": {"show_change_pct": -20.0, "vs_network_pts": -30.0},
            "audit": {"change": 1.0}}}]}))
    body = review_slate.render([], [], [], tmp_path, D(2026, 12, 4))
    assert "Audit up, audience down" in body and "tesla-thing" in body and "-30.0 pts" in body
