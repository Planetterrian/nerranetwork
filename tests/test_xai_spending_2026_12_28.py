"""Guards for the Dec 28 2026 xAI spending pass (docs/xai_spending.md).

Testing shares the shows' one prepaid balance: every workflow that spends
credit on a test checks the day's allowance first, none starts on a push,
a test spends from the testing key when one is set, and the nightly report
reads xAI's own books without a model call.
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import xai_spend_report as report  # noqa: E402
import xai_test_budget as budget  # noqa: E402

WF = ROOT / ".github" / "workflows"
GATE = "scripts/xai_test_budget.py"


def _wf(name: str) -> dict:
    return yaml.safe_load((WF / name).read_text(encoding="utf-8"))


def _run(minutes: float, **kw) -> dict:
    start = dt.datetime(2026, 12, 28, 10, 0, tzinfo=dt.timezone.utc)
    end = start + dt.timedelta(minutes=minutes)
    run = {"id": kw.pop("id", 1), "status": "completed", "head_branch": "main",
           "event": "workflow_dispatch", "display_title": "",
           "run_started_at": start.isoformat().replace("+00:00", "Z"),
           "updated_at": end.isoformat().replace("+00:00", "Z")}
    run.update(kw)
    return run


class TestEveryTestChecksTheAllowance:
    def test_every_priced_workflow_runs_the_gate(self):
        for name in budget.PRICES:
            assert GATE in (WF / name).read_text(encoding="utf-8"), name

    def test_every_priced_workflow_offers_over_budget(self):
        for name in budget.PRICES:
            on = _wf(name)[True]
            inputs = (on.get("workflow_dispatch") or {}).get("inputs") or {}
            assert "over_budget" in inputs, name

    def test_the_gate_can_read_the_runs(self):
        for name in budget.PRICES:
            perms = _wf(name).get("permissions") or {}
            assert perms.get("actions") in ("read", "write"), name

    def test_no_workflow_that_spends_credit_starts_on_a_push(self):
        for path in WF.glob("*.yml"):
            text = path.read_text(encoding="utf-8")
            if "GROK_API_KEY" not in text:
                continue
            on = yaml.safe_load(text)[True]
            assert "push" not in (on if isinstance(on, dict) else {}), path.name

    def test_a_real_episode_never_runs_the_gate(self):
        steps = _wf("run-show.yml")["jobs"]["run"]["steps"]
        gate = [s for s in steps if GATE in str(s.get("run", ""))][0]
        assert "rehearse" in gate["if"] and "test_mode" in gate["if"]
        assert "github.ref_name != 'main'" in gate["if"]

    def test_the_voices_rehearsal_gates_every_job(self):
        jobs = _wf("nerra_voices_rehearsal.yml")["jobs"]
        for job in ("table_read", "line_bench", "rehearse"):
            assert any(GATE in str(s.get("run", "")) for s in jobs[job]["steps"]), job


class TestTitlesPriceTheRuns:
    def test_run_show_names_a_rehearsal_and_a_test_run(self):
        name = _wf("run-show.yml")["run-name"]
        assert "Rehearsal: {0}" in name and "Test run: {0}" in name

    def test_the_voices_title_carries_the_tier(self):
        assert "Rehearsal: {0}" in _wf("nerra_voices_rehearsal.yml")["run-name"]


class TestTheEstimate:
    def test_a_real_episode_costs_the_allowance_nothing(self):
        assert budget.run_price("run-show.yml", _run(30, display_title="Run Podcast Show: tesla")) == 0

    def test_a_rehearsal_and_a_branch_run_are_priced(self):
        assert budget.run_price("run-show.yml", _run(15, display_title="Rehearsal: spacex (b)")) > 1
        assert budget.run_price("run-show.yml", _run(15, head_branch="claude/x")) > 1

    def test_a_run_the_gate_stopped_is_free(self):
        assert budget.run_price("lead-bench.yml", _run(0.5)) == 0
        assert budget.run_price("lead-bench.yml", _run(5)) == budget.PRICES["lead-bench.yml"]

    def test_the_voices_tier_sets_the_price(self):
        assert budget.run_price("nerra_voices_rehearsal.yml",
                                _run(20, display_title="Rehearsal: line_bench")) == 3.0
        assert budget.run_price("nerra_voices_rehearsal.yml",
                                _run(20, display_title="Rehearsal: room_reader")) == budget.VOICES_OTHER_USD

    def test_only_video_rehearsals_count(self):
        assert budget.run_price("render-video.yml", _run(30, display_title="Render video: tesla 2026-12-28")) == 0
        assert budget.run_price("render-video.yml",
                                _run(30, display_title="Render video: tesla 2026-12-28 (rehearsal)")) == 0.10
        assert budget.run_price("render-video.yml", _run(
            30, display_title="Render video: tesla 2026-12-28 (rehearsal) new pictures")) == 2.0

    def test_the_own_run_is_left_out(self):
        spent, detail = budget.estimate({"item-bench.yml": [_run(5, id=7), _run(5, id=8)]}, exclude_run_id=8)
        assert spent == 2.0 and detail == {"item-bench.yml": (1, 2.0)}

    def test_past_the_budget_stops_unless_over_budget(self):
        assert budget.check(30, {}, budget=25, over_budget=False) is False
        assert budget.check(30, {}, budget=25, over_budget=True) is True
        assert budget.check(10, {}, budget=25, over_budget=False) is True
        assert budget.check(999, {}, budget=0, over_budget=False) is True

    def test_an_unread_count_never_blocks(self, monkeypatch):
        def boom(_since):
            raise OSError("no network")
        monkeypatch.setattr(budget, "fetch_runs", boom)
        assert budget.main(["--over-budget", "false"]) == 0


class TestTheTestingKey:
    def test_tests_prefer_the_testing_key(self):
        for name in list(budget.PRICES):
            text = (WF / name).read_text(encoding="utf-8")
            if "GROK_API_KEY:" in text:
                assert "secrets.GROK_API_KEY_TESTING" in text, name

    def test_a_real_episode_keeps_the_shows_key(self):
        text = (WF / "run-show.yml").read_text(encoding="utf-8")
        assert ("github.event.inputs.rehearse == 'true' || github.event.inputs.test_mode == 'true') "
                "&& secrets.GROK_API_KEY_TESTING || secrets.GROK_API_KEY") in text


class TestTheSpendReport:
    def test_without_a_key_it_reads_nothing(self, monkeypatch):
        monkeypatch.delenv("XAI_MANAGEMENT_KEY", raising=False)
        monkeypatch.setattr(report, "_req", lambda *a, **k: (_ for _ in ()).throw(AssertionError))
        assert report.main() == 0

    def test_the_balance_reads_either_sign(self):
        assert report.balance_usd({"total": {"val": "-1000"}}) == 10.0
        assert report.balance_usd({"total": {"val": "2500"}}) == 25.0

    def test_only_this_months_topups_count(self):
        payload = {"changes": [
            {"changeOrigin": "AUTO_TOPUP", "amount": {"val": "-2500"}, "createTime": "2026-12-28T11:45:00Z"},
            {"changeOrigin": "AUTO_TOPUP", "amount": {"val": "-2500"}, "createTime": "2026-11-30T21:15:00Z"},
            {"changeOrigin": "USAGE", "amount": {"val": "300"}, "createTime": "2026-12-28T12:00:00Z"},
        ]}
        assert report.topups_this_month(payload, dt.date(2026, 12, 28)) == 25.0

    def test_days_left_counts_the_room_under_the_maximum(self):
        assert report.days_left(20, 40, 20) == 3.0
        assert report.days_left(20, None, 20) == 1.0
        assert report.days_left(20, None, 0) is None

    def test_the_report_makes_no_model_call(self):
        src = (ROOT / "scripts" / "xai_spend_report.py").read_text(encoding="utf-8")
        assert "https://api.x.ai" not in src and "management-api.x.ai" in src
