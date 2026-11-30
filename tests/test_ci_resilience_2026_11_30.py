"""Guards for the Nov 30 2026 tests-and-workflows review.

Main's Run Tests was red ~280 h in November: tests that read live pipeline
output went red on new episodes, and 47 of 150 merges went in on red. The
fixes: a ``live_data`` marker that moves those tests to Data checks, a merge
gate script, CI the review agent can start without approval, and a nightly
check of every pinned xAI model id.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _on(workflow: str) -> dict:
    doc = yaml.safe_load((WF / workflow).read_text(encoding="utf-8"))
    return doc.get("on", doc.get(True))


class TestTheMergeGateExcludesLiveData:
    def test_run_tests_deselects_live_data_on_every_path(self):
        text = (WF / "test.yml").read_text(encoding="utf-8")
        runs = [ln for ln in text.splitlines() if "python -m pytest tests/" in ln]
        assert len(runs) == 2 and all('-m "not live_data"' in ln for ln in runs)
        assert " -x " not in text

    def test_data_checks_runs_exactly_the_live_data_tests(self):
        text = (WF / "data-checks.yml").read_text(encoding="utf-8")
        assert "-m live_data" in text
        on = _on("data-checks.yml")
        assert "schedule" in on and "pull_request" in on and "workflow_dispatch" in on
        assert "scripts/live_data_tests.py --check" in text

    def test_the_list_exists_and_every_entry_names_a_test_file(self):
        lines = [ln.strip() for ln in (ROOT / "tests" / "live_data_tests.txt")
                 .read_text(encoding="utf-8").splitlines()
                 if ln.strip() and not ln.lstrip().startswith("#")]
        assert lines, "the live-data list is empty"
        for entry in lines:
            assert (ROOT / entry.split("::", 1)[0]).is_file(), entry

    def test_the_marker_is_applied_from_the_list(self, pytestconfig):
        assert any("live_data" in m for m in pytestconfig.getini("markers"))


class TestTheProbe:
    probe = _load("live_data_probe", "tests/_live_data_probe.py")

    @pytest.mark.parametrize("rel,expected", [
        ("digests/tesla_shorts_time/x.md", True),
        ("api/youtube_policy.json", True),
        ("site/data/search-index.json", True),
        ("tesla_podcast.rss", True),
        ("index.html", True),
        ("blog/tesla/ep1.html", True),
        ("data/content_lake.db", True),
        ("data/probe_urls.txt", False),
        ("shows/tesla.yaml", False),
        ("templates/base.html.j2", False),
        ("tests/fixtures/x.json", False),
    ])
    def test_generated_paths(self, rel, expected):
        assert self.probe.is_generated(rel) is expected


class TestTheListChecker:
    tool = _load("live_data_tests", "scripts/live_data_tests.py")

    def test_an_unlisted_reader_fails_the_check(self, tmp_path, monkeypatch, capsys):
        listfile = tmp_path / "live.txt"
        listfile.write_text("tests/test_a.py::TestX\n", encoding="utf-8")
        monkeypatch.setattr(self.tool, "LIST", listfile)
        report = tmp_path / "r.json"
        report.write_text(json.dumps({
            "tests/test_a.py::TestX::test_one[spacex]": ["digests/spacex/a.md"],
            "tests/test_b.py::test_two": ["api/x.json"],
        }), encoding="utf-8")
        assert self.tool.main(["--check", str(report)]) == 1
        out = capsys.readouterr().out
        assert "  tests/test_b.py::test_two" in out
        assert "  tests/test_a.py::TestX::test_one" not in out

    def test_a_listed_reader_passes(self, tmp_path, monkeypatch):
        listfile = tmp_path / "live.txt"
        listfile.write_text("tests/test_b.py::test_two\n", encoding="utf-8")
        monkeypatch.setattr(self.tool, "LIST", listfile)
        report = tmp_path / "r.json"
        report.write_text(json.dumps({"tests/test_b.py::test_two": ["api/x.json"]}),
                          encoding="utf-8")
        assert self.tool.main(["--check", str(report)]) == 0


class TestTheMergeGate:
    gate = _load("merge_gate", "scripts/merge_gate.py")

    def test_green_needs_test_to_have_run(self):
        assert self.gate.verdict({}) == ["'test' never ran on this commit"]
        assert self.gate.verdict({"test": ["success"], "playwright": ["skipped"]}) == []

    def test_the_newest_run_of_a_check_decides(self):
        assert self.gate.verdict({"test": ["success", "failure"]}) == []
        assert self.gate.verdict({"test": ["failure", "success"]}) == ["test: failure"]

    def test_a_pending_or_failed_gating_check_blocks(self):
        assert self.gate.verdict({"test": ["success"], "vitest (voices)": ["pending"]})
        assert self.gate.verdict({"test": ["success"], "curriculum": ["failure"]})


class TestTheReviewAgentGetsCi:
    def test_gating_workflows_accept_a_dispatch(self):
        for wf in ("test.yml", "curriculum.yml", "e2e.yml", "data-checks.yml"):
            assert "workflow_dispatch" in _on(wf), wf

    def test_show_review_dispatches_them_on_its_branch(self):
        text = (WF / "show-review.yml").read_text(encoding="utf-8")
        assert "Run CI on the review branch" in text
        for wf in ("test.yml", "curriculum.yml", "e2e.yml", "data-checks.yml"):
            assert wf in text


class TestPinnedModelIds:
    tool = _load("check_model_ids", "scripts/check_model_ids.py")

    def test_the_scan_finds_the_pinned_thumbnail_model(self):
        pinned = self.tool.pinned_ids()
        assert any("engine/thumbnail_v2.py" in files for files in pinned.values())
        assert "grok-4.3" in pinned

    def test_unserved_is_reported_and_the_price_table_is_not(self):
        pinned = {"grok-4.7": ["engine/config.py"],
                  "grok-imagine-image-quality": ["engine/thumbnail_v2.py"],
                  "grok-4-1-fast-reasoning": ["engine/tracking.py"],
                  "grok-latest": ["pipelines/producer/classify.py"]}
        rec = self.tool.build_record(pinned, {"grok-4.7", "grok-imagine-image-2.0"},
                                     {"served": ["grok-4.7"]})
        assert rec["unserved"] == ["grok-imagine-image-quality"]
        assert rec["price_table_only"] == ["grok-4-1-fast-reasoning"]
        assert rec["new_models"] == ["grok-imagine-image-2.0"]

    def test_an_unread_list_is_null_never_empty(self):
        rec = self.tool.build_record({"grok-4.7": ["engine/config.py"]}, None, None)
        assert rec["served"] is None and rec["unserved"] is None

    def test_the_first_record_announces_nothing_as_new(self):
        rec = self.tool.build_record({}, {"grok-4.7"}, None)
        assert rec["new_models"] == []

    def test_nightly_runs_it_and_commits_the_record(self):
        text = (WF / "nightly-maintenance.yml").read_text(encoding="utf-8")
        assert "scripts/check_model_ids.py --out api/model_currency.json" in text
        assert "            api/model_currency.json\n" in text


class TestToolsStayCurrent:
    def test_every_npm_lockfile_is_on_dependabot(self):
        cfg = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
        npm_dirs = {u["directory"] for u in cfg["updates"] if u["package-ecosystem"] == "npm"}
        for lock in ROOT.glob("**/package-lock.json"):
            if "node_modules" in lock.parts or not (lock.parent / "package.json").exists():
                continue
            assert "/" + lock.parent.relative_to(ROOT).as_posix() in npm_dirs, lock

    def test_actionlint_is_pinned_not_fetched_from_a_branch(self):
        text = (WF / "test.yml").read_text(encoding="utf-8")
        assert "download-actionlint.bash" not in text
        assert 'actionlint-py==' in text

    def test_node_is_the_current_lts_in_ci(self):
        for wf in ("e2e.yml", "workers-test.yml"):
            assert 'node-version: "24"' in (WF / wf).read_text(encoding="utf-8"), wf
