"""Mira's table read: rehearsals without Voice Agent minutes (Dec 2 2026).

Patrick (Dec 2): improve Mira without paying for a Grok Voice room on every
iteration, and keep voice rooms for the tests only a voice can answer.

pipelines/voices/table_read.py runs the REAL interview scenario in a node vm
(pipelines/voices/table_read_room.js) with both voices replaced by text
calls. These guards run it with the scripted stand-ins (no model calls) and
pin what makes it worth trusting: the room is the scenario's own code, the
guest is the fixture scenario's own instructions, a simulated clock never
reports a voice-only measure, and the rule for when a voice room is still
needed reads the change.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipelines" / "voices"))

import table_read  # noqa: E402


@pytest.fixture(scope="module")
def fake_room(tmp_path_factory):
    out = tmp_path_factory.mktemp("tableread")
    from rehearsal import load_fixtures
    fixture = dict(load_fixtures()["roddy"], id="roddy")
    plan = [{"question": "How did you start?"}, {"question": "What changed?"},
            {"question": "What comes next?"}]
    return table_read.run_room(arm="proposed", fixture=fixture, prompt="You are Mira, the host.",
                               minutes=15, plan=plan, fake=True, out_dir=out, seed=5)


class TestTheRoomIsTheRealRoom:
    def test_the_driver_runs_the_scenario_file_itself(self):
        src = (ROOT / "pipelines" / "voices" / "table_read_room.js").read_text(encoding="utf-8")
        assert "input.scenario" in src and "CallAlerting" in src
        assert table_read.SCENARIO.name == "age_of_ai_interview.js"

    def test_a_fake_room_opens_runs_its_plan_and_its_round(self, fake_room):
        assert fake_room["ok"], fake_room.get("error")
        lines = [(e["e"], e.get("d", "")) for e in _trace(fake_room)]
        assert any(k == "opening" for k, _ in lines)
        assert any(k == "plan" and d.startswith("reached ") for k, d in lines)
        assert fake_room["room_log"]["round"]["round_asked"] >= 7
        assert fake_room["metrics"]["plan_reached_share"] == 1.0
        assert fake_room["sim_minutes"] >= 14

    def test_it_costs_nothing_and_records_no_voice_minutes(self, fake_room):
        assert fake_room["cost_usd"] == 0
        assert fake_room["sessions"] == 1

    def test_the_guest_is_the_fixture_scenarios_own_guest(self):
        src = (ROOT / "pipelines" / "voices" / "table_read_room.js").read_text(encoding="utf-8")
        assert 'vm.runInContext("instructions()", fctx)' in src
        assert "beatNote(__k)" in src and "DEFAULT_BEATS" in src


def _trace(record):
    return json.loads(Path(record["room_file"]).read_text(encoding="utf-8"))["trace"]


class TestASimulatedClockNeverReportsAVoiceMeasure:
    def test_voice_only_measures_are_none(self, fake_room):
        for key in table_read.VOICE_ONLY_METRICS:
            assert fake_room["metrics"].get(key) is None, key
        assert fake_room["metrics"]["metrics_basis"] == "table_read"

    def test_talking_over_is_not_a_table_read_check(self, fake_room):
        names = {c["check"] for c in fake_room["checks"]}
        assert not any("talking over" in n for n in names)


class TestHerWords:
    def test_a_question_asked_twice(self):
        m = table_read.text_measures([
            {"role": "mira", "text": "What drew you to building tools for farmers in Kenya?"},
            {"role": "guest", "text": "My grandfather."},
            {"role": "mira", "text": "So what drew you to building tools for the farmers in Kenya?"},
        ])
        assert m["repeated_questions"] == 1

    def test_a_question_answered_in_her_own_turn(self):
        m = table_read.text_measures([
            {"role": "mira", "text": "Why did the first pilot fail? I imagine it was the price."}])
        assert m["answers_own_question"] == 1

    def test_asking_then_speaking_again_before_the_guest(self):
        m = table_read.text_measures([
            {"role": "mira", "text": "That is a long road."},
            {"role": "mira", "text": "What kept you on it?"},
            {"role": "mira", "text": "Was it the money?"},
            {"role": "guest", "text": "Stubbornness."}])
        assert m["asked_then_spoke_again"] == 1

    def test_two_questions_in_one_breath(self):
        m = table_read.text_measures([
            {"role": "mira", "text": "What happened next? And how did your team take it?"},
            {"role": "mira", "text": "That is a hard winter. What kept you going?"}])
        assert m["stacked_question_rate"] == 0.5
        assert m["answers_own_question"] == 0


class TestManyRoomsReadTheNoise:
    def _rec(self, arm, value):
        return {"arm": arm, "ok": True, "metrics": {"one_liner_rate": value}}

    def test_clearly_worse_fails(self):
        recs = [self._rec("proposed", v) for v in (0.7, 0.75, 0.8, 0.72, 0.78, 0.74)] + \
               [self._rec("current", v) for v in (0.3, 0.35, 0.32, 0.28, 0.31, 0.33)]
        out = table_read.compare(recs)
        assert out["result"] == "FAIL" and "one_liner_rate" in out["why"]

    def test_overlapping_rooms_are_no_difference(self):
        recs = [self._rec("proposed", v) for v in (0.3, 0.7, 0.5, 0.4, 0.6, 0.5)] + \
               [self._rec("current", v) for v in (0.6, 0.4, 0.5, 0.3, 0.7, 0.5)]
        assert table_read.compare(recs)["result"] == "NO DIFFERENCE"

    def test_one_room_is_never_a_reading(self):
        recs = [self._rec("proposed", 0.2), self._rec("current", 0.8)]
        row = next(r for r in table_read.compare(recs)["rows"] if r["metric"] == "one_liner_rate")
        assert row["reading"] == "not enough rooms"


class TestWhichTier:
    def _diff(self, path, body):
        return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n{body}\n"

    def test_a_brief_change_is_a_table_read(self):
        d = self._diff("pipelines/voices/prompts/mira_system.txt", "-old line\n+new line")
        assert table_read.voice_room_required(d) == []

    def test_a_room_decision_change_is_a_table_read(self):
        d = self._diff("voximplant/scenarios/age_of_ai_interview.js",
                       "-  if (due) queuePlanMove(due);\n+  if (due && spoke) queuePlanMove(due);")
        assert table_read.voice_room_required(d) == []

    def test_a_timing_constant_needs_a_voice_room(self):
        d = self._diff("voximplant/scenarios/age_of_ai_interview.js",
                       "-const TURN_DECIDE_MS = 500;\n+const TURN_DECIDE_MS = 700;")
        assert table_read.voice_room_required(d)

    def test_the_audio_path_needs_a_voice_room(self):
        d = self._diff("voximplant/scenarios/age_of_ai_interview.js",
                       "+    agent.responseCancel();")
        assert table_read.voice_room_required(d)


class TestTheReportIsPublic:
    """Dec 26 2026: a practice guest fills in the particulars of a real
    person's life, and this repository's logs and artifacts are public."""

    def _records(self, fake_room):
        rec = json.loads(json.dumps(fake_room))
        rec["metrics"]["self_answered_spans"] = [[60.0, 63.0]]
        rec["examples"] = {"repeated": ["Which client walked out?"], "stacked": [], "answers_own_question": []}
        return [rec]

    def _spoken(self, fake_room):
        lines = [ln.split(": ", 1)[1] for ln in fake_room["transcript"].splitlines() if ": " in ln]
        return [w for w in lines if len(w.split()) > 5]

    def test_kept_privately_it_holds_no_word_of_the_room(self, fake_room):
        md = table_read.report_markdown(self._records(fake_room), kept_as="42")
        assert "label `42`" in md and "Which client walked out?" not in md
        assert self._spoken(fake_room) and not any(w[:40] in md for w in self._spoken(fake_room))

    def test_a_read_nobody_kept_still_shows_its_room(self, fake_room):
        md = table_read.report_markdown(self._records(fake_room))
        assert "Which client walked out?" in md and self._spoken(fake_room)[0][:40] in md

    def test_the_words_go_to_the_private_database(self, fake_room, monkeypatch):
        import common
        rows = []
        monkeypatch.setattr(common, "sb_insert", lambda table, row: rows.append((table, row)))
        table_read.save_private(self._records(fake_room), "42", {"rooms": 1})
        table, row = rows[0]
        note = json.loads(row["notes"])
        assert table == "producer_runs" and row["job"] == "table_read" and note["label"] == "42"
        assert note["transcript"] == fake_room["transcript"] and note["examples"]["repeated"]

    def test_the_workflow_uploads_the_numbers_only(self):
        wf = yaml.safe_load((ROOT / ".github" / "workflows" / "nerra_voices_rehearsal.yml").read_text(encoding="utf-8"))
        up = [s for s in wf["jobs"]["table_read"]["steps"] if "upload-artifact" in str(s.get("uses"))]
        assert len(up) == 1
        assert [p.rsplit("/", 1)[1] for p in up[0]["with"]["path"].splitlines()] == ["report.md", "summary.json"]


class TestCost:
    def test_text_cost_bills_reasoning_as_output(self):
        usage = {"by_model": {"grok-4.3": {"prompt_tokens": 1_000_000, "cached_tokens": 0,
                                           "completion_tokens": 0, "total_tokens": 1_100_000}}}
        assert table_read.text_cost(usage) == pytest.approx(1.25 + 0.25, abs=1e-6)

    def test_a_table_read_never_spends_the_voice_rehearsal_budget(self, tmp_path):
        sys.path.insert(0, str(ROOT / "scripts"))
        import datetime as dt
        import rehearsal_budget
        (tmp_path / "credit_usage_2026-12-02_tableread_abc.json").write_text(
            json.dumps({"services": {"grok_api": {"total_cost_usd": 5}}}))
        spent, rooms = rehearsal_budget.month_to_date(dt.date(2026, 12, 2), tmp_path)
        assert (spent, rooms) == (0, 0)
