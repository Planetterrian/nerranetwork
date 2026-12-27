"""Dec 27 2026: two alerts that named work nobody could do, and a rule that
keeps an unreadable experiment out of the register.

* The DP Pod publishes Shorts only and leaves its playlist ID unset on
  purpose; the dashboard called that critical every night.
* An experiment that was read and waits on a decision was still counted as
  overdue, so reading more could never bring the number down.
* Some readout plans pointed at a log or file that never existed.
"""

import datetime as dt
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from scripts import generate_dashboard as gd
from scripts import readout_register as rr

ROOT = Path(__file__).resolve().parent.parent


def _show(slug, **youtube):
    return {"slug": slug, "cfg": SimpleNamespace(youtube=SimpleNamespace(**youtube))}


class TestPlaylistAlert:
    def test_a_shorts_only_show_needs_no_playlist(self):
        item = gd.item_13_youtube_health([
            _show("tesla", enabled=True, publish_long_form=None, podcast_playlist_id="PL1"),
            _show("dp_pod", enabled=True, publish_long_form=False, podcast_playlist_id=None),
        ])
        assert item["status"] == "ok"
        assert item["evidence"]["shorts_only"] == ["dp_pod"]
        assert "dp_pod" in item["details"]

    @pytest.mark.parametrize("long_form", [None, True])
    def test_a_show_with_full_episodes_still_fails_without_one(self, long_form):
        item = gd.item_13_youtube_health([
            _show("tesla", enabled=True, publish_long_form=long_form, podcast_playlist_id=""),
        ])
        assert item["status"] == "fail" and item["evidence"]["missing"] == ["tesla"]


REGISTER = {"experiments": [
    {"id": "unread", "status": "reading", "shipped": dt.date(2026, 9, 1),
     "readout": dt.date(2026, 9, 20)},
    {"id": "decide-unread", "status": "decide", "shipped": dt.date(2026, 9, 1),
     "readout": dt.date(2026, 9, 20)},
    {"id": "reading-with-outcome", "status": "reading", "shipped": dt.date(2026, 9, 1),
     "readout": dt.date(2026, 9, 20), "outcome": "READ: read again on a full clone"},
    {"id": "read-and-waiting", "status": "decide", "shipped": dt.date(2026, 9, 1),
     "readout": dt.date(2026, 9, 20), "outcome": "READ: MISS. The operator decides."},
    {"id": "closed", "status": "done", "shipped": dt.date(2026, 9, 1),
     "readout": dt.date(2026, 9, 20), "outcome": "READ: HIT"},
]}


class TestReadAndWaitingIsNotOverdue:
    def test_dashboard(self, tmp_path):
        (tmp_path / "docs").mkdir()
        (tmp_path / "docs" / "experiments.yaml").write_text(
            yaml.safe_dump(REGISTER), encoding="utf-8")
        section = gd.build_experiments_section(tmp_path)
        rows = {r["id"]: r for r in section["experiments"]}
        assert section["overdue_count"] == 3
        assert section["awaiting_decision_count"] == 1
        assert rows["read-and-waiting"]["awaiting_decision"]
        assert not rows["read-and-waiting"]["overdue"]
        assert not rows["closed"]["awaiting_decision"]

    def test_register_agrees_with_the_dashboard(self):
        doc = rr.build_readouts(REGISTER["experiments"], {}, dt.date(2026, 12, 27))
        assert doc["due_count"] == 4
        assert (doc["overdue_count"], doc["awaiting_decision_count"]) == (3, 1)

    def test_the_page_shows_the_two_apart(self):
        page = (ROOT / "management.html").read_text(encoding="utf-8")
        assert "exps.awaiting_decision_count" in page and "r.awaiting_decision" in page


def _entry(plan, shipped="2026-12-27", **extra):
    return {"id": "x", "shipped": shipped, "criteria": "c", "readout_plan": plan, **extra}


class TestThePlanNamesAFileThatExists:
    def test_the_committed_register_passes(self):
        bad = {e["id"]: d for e in rr.load_register(ROOT / "docs" / "experiments.yaml")
               if (d := rr.plan_file_defect(e, ROOT))}
        assert not bad, f"readout_plan must name a file in the repository: {bad}"

    @pytest.mark.parametrize("plan", [
        "Read api/here.json on the day.",
        "The Actions log, and digests/<slug>/metrics_ep*.json.",
        "digests/{tesla,spacex}/metrics_ep*.json (share).",
    ])
    def test_a_plan_with_a_real_file_passes(self, tmp_path, plan):
        (tmp_path / "api").mkdir()
        (tmp_path / "api" / "here.json").write_text("{}")
        (tmp_path / "digests" / "tesla").mkdir(parents=True)
        (tmp_path / "digests" / "tesla" / "metrics_ep001.json").write_text("{}")
        assert rr.plan_file_defect(_entry(plan), tmp_path) is None

    def test_a_plan_nobody_can_follow_is_refused(self, tmp_path):
        assert "names no file" in rr.plan_file_defect(
            _entry("Read the scheduler's log."), tmp_path)
        assert "api/gone.json" in rr.plan_file_defect(
            _entry("Read api/gone.json."), tmp_path)

    def test_older_and_metric_entries_are_left_alone(self, tmp_path):
        assert rr.plan_file_defect(_entry("a log", shipped="2026-12-26"), tmp_path) is None
        assert rr.plan_file_defect(_entry("", metric="m"), tmp_path) is None
