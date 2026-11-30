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
        assert len(runs) == 1 and all('-m "not live_data"' in ln for ln in runs)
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
        assert self.gate.verdict({"test": ["success"], "playwright": ["failure"]})


class TestTheReviewAgentGetsCi:
    def test_gating_workflows_accept_a_dispatch(self):
        for wf in ("test.yml", "e2e.yml", "data-checks.yml"):
            assert "workflow_dispatch" in _on(wf), wf

    def test_show_review_dispatches_them_on_its_branch(self):
        text = (WF / "show-review.yml").read_text(encoding="utf-8")
        assert "Run CI on the review branch" in text
        for wf in ("test.yml", "e2e.yml", "data-checks.yml"):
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
        for wf in ("e2e.yml", "workers-test.yml", "deploy-workers.yml"):
            assert 'node-version: "24"' in (WF / wf).read_text(encoding="utf-8"), wf


class TestPythonLock:
    """requirements.txt is the pip-compile lock of requirements.in (Nov 30)."""

    @staticmethod
    def _names(text, pinned=False):
        import re
        out = {}
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            m = re.match(r"^([A-Za-z0-9_.\-]+)\s*(==|>=|<=|<|>|~=)?\s*([^\s;]*)", line)
            if m and m.group(1):
                out[m.group(1).lower().replace("_", "-")] = (m.group(2), line)
        return out

    def test_every_floor_is_pinned_in_the_lock(self):
        floors = self._names((ROOT / "requirements.in").read_text(encoding="utf-8"))
        lock = self._names((ROOT / "requirements.txt").read_text(encoding="utf-8"))
        missing = sorted(n for n in floors if n not in lock)
        assert not missing, f"recompile requirements.txt: {missing}"
        loose = sorted(n for n, (op, _) in lock.items() if op != "==")
        assert not loose, f"every lock line is an exact pin: {loose}"

    def test_the_lock_is_compiled_output(self):
        txt = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        assert "autogenerated by pip-compile" in txt
        assert "requirements.in" in txt

    def test_the_lock_keeps_pyav_below_19(self):
        import re
        txt = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        m = re.search(r"^av==(\d+)\.", txt, re.M)
        assert m and int(m.group(1)) < 19


class TestShardedRunTests:
    """E: three shards plus lint; the job named ``test`` is the required check."""

    def test_the_required_check_needs_lint_and_every_shard(self):
        jobs = yaml.safe_load((WF / "test.yml").read_text(encoding="utf-8"))["jobs"]
        assert set(jobs) == {"lint", "tests", "test"}
        assert jobs["tests"]["strategy"]["matrix"]["shard"] == [1, 2, 3]
        assert jobs["test"]["needs"] == ["lint", "tests"]
        assert jobs["test"]["if"] == "always()"

    def test_shards_cover_every_test_exactly_once(self, tmp_path):
        import importlib
        conftest = importlib.import_module("tests.conftest")

        class Item:
            def __init__(self, nodeid):
                self.nodeid = nodeid

        class Hook:
            def pytest_deselected(self, items):
                pass

        class Config:
            hook = Hook()

        ids = [f"tests/test_{f}.py::test_{i}" for f in "abcdefg" for i in range(ord(f) % 5 + 1)]
        seen = []
        for shard in (1, 2, 3):
            items = [Item(i) for i in ids]
            import os
            old = os.environ.get("NERRA_TEST_SHARD")
            os.environ["NERRA_TEST_SHARD"] = f"{shard}/3"
            try:
                conftest.pytest_collection_modifyitems_shard(Config(), items)
            finally:
                if old is None:
                    os.environ.pop("NERRA_TEST_SHARD")
                else:
                    os.environ["NERRA_TEST_SHARD"] = old
            assert items, shard
            seen += [i.nodeid for i in items]
        assert sorted(seen) == sorted(ids)


class TestCurriculumFoldedIntoDataChecks:
    """G: the queue checks run in Data checks; their code tests in Run Tests."""

    def test_the_curriculum_workflow_is_gone_and_nothing_deselects(self):
        assert not (WF / "curriculum.yml").exists()
        assert "--deselect" not in (WF / "test.yml").read_text(encoding="utf-8")

    def test_the_live_queue_readers_are_listed(self):
        text = (ROOT / "tests" / "live_data_tests.txt").read_text(encoding="utf-8")
        assert "tests/test_network_quality_pass.py::TestNarrativeQueueRunway::test_queue_has_runway" in text
        assert "tests/test_launch_cohort_formats_2026_09_23.py::TestPredictionMarkets::test_curriculum_restocked" in text


class TestSmokeStepNeverCostsAnEpisode:
    """F: the per-show smoke step is advisory and skips live-data tests."""

    def test_advisory(self):
        steps = yaml.safe_load((WF / "run-show.yml").read_text(encoding="utf-8"))
        smoke = [st for job in steps["jobs"].values() for st in job.get("steps", [])
                 if st.get("name") == "Run smoke tests"]
        assert smoke and all(st.get("continue-on-error") is True for st in smoke)
        assert all('-m "not live_data"' in st["run"] for st in smoke)


class TestDormantSchedulesPaused:
    """I: no weekday no-op runs until SnapTrade Phase 0 passes."""

    @pytest.mark.parametrize("wf", ["mit-live-executor.yml", "mit-shadow-executor.yml",
                                    "snaptrade-mirror.yml"])
    def test_dispatch_only(self, wf):
        on = _on(wf)
        assert "schedule" not in on and "workflow_dispatch" in on


class TestWorkersDeployFromCi:
    """J: a push that changes a Worker deploys it after its own checks."""

    def test_every_worker_is_deployed_on_change(self):
        doc = yaml.safe_load((WF / "deploy-workers.yml").read_text(encoding="utf-8"))
        on = doc.get("on", doc.get(True))
        workers = sorted(p.name for p in (ROOT / "workers").iterdir() if (p / "wrangler.toml").exists())
        assert doc["jobs"]["deploy"]["strategy"]["matrix"]["worker"] == ["gallery", "voices", "scheduler"]
        assert sorted(doc["jobs"]["deploy"]["strategy"]["matrix"]["worker"]) == workers
        for w in workers:
            assert f"workers/{w}/**" in on["push"]["paths"]

    def test_tests_run_before_the_deploy_and_no_secret_no_deploy(self):
        steps = yaml.safe_load((WF / "deploy-workers.yml").read_text(encoding="utf-8"))["jobs"]["deploy"]["steps"]
        names = [st["name"] for st in steps]
        assert names.index("Tests") < names.index("Deploy")
        assert names.index("Type check") < names.index("Deploy")
        deploy = steps[names.index("Deploy")]
        assert "steps.creds.outputs.ok == 'true'" in deploy["if"]
