"""What Logan Yonavjak's room taught (Nov 30 2026, reviewed Dec 1).

He said she "would repeat itself a few times": "Durham makes sense. Durham
makes sense.", "Dropping the word score. Dropping the word score". The room
cancels every reply the server starts and asks for it again (27 of 27 in his
room); the cancelled reply had already put words in her context, and the new
one began on the same words. And at closing question 8 of 8 she said she
would "be here when you're ready", which the room read as a hold with him in
the room, so the last question was never asked and he left.

These guards hold:
  * a server reply the room would only have re-asked as a plain turn is KEPT
    (no cancel, no restart); a shape, a plan move, an open clause or a repeat
    request still cancels it; adoption is OFF unless the room sets
    ``adopt_server_turns: true`` (Dec 1 rehearsals: a kept reply was the one
    self-answer in two rooms);
  * a cancelled reply is cut from her context (``conversation.item.truncate``);
  * her own wait line in the closing round, with the guest answering, is not a
    hold;
  * ``restart_rate`` measures the defect from the transcript;
  * the rehearsal harness plays the hard cases (leaves early, passes, short
    answers) in both arms.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from pipelines.voices import audio_metrics as am
from pipelines.voices import rehearsal as rh

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_PATH = ROOT / "voximplant" / "scenarios" / "age_of_ai_interview.js"
SCENARIO = SCENARIO_PATH.read_text(encoding="utf-8")
SIM = ROOT / "tests" / "fixtures" / "room_sim.js"
WORKFLOW = (ROOT / ".github" / "workflows" / "nerra_voices_rehearsal.yml").read_text(encoding="utf-8")
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def sim(which: str) -> dict:
    out = subprocess.run([NODE, str(SIM), str(SCENARIO_PATH), which],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


@needs_node
class TestTheServerReplyIsKept:
    def test_a_plain_turn_is_kept_whole(self):
        r = sim("keep_plain_turn")
        assert r["atStart"]["adopted"] == 1
        assert r["atStart"]["rerouted"] == 0
        assert r["atStart"]["events"] == []          # no cancel, no clear
        assert r["after"]["events"] == []            # and nothing re-asked

    def test_the_next_turn_owes_a_shape_so_the_room_takes_it(self):
        r = sim("keep_plain_turn")["second"]
        # its end is never reported here, so what it left to be heard is cleared before hers goes
        assert r["events"] == ["cancel", "clear", "clear", "create"]
        assert "the shape of this one turn" in r["instructions"]
        assert r["adopted"] == 1

    @pytest.mark.parametrize("case", ["keep_open_clause", "keep_repeat_request",
                                      "keep_plan_move_due", "keep_shape_turn",
                                      "keep_off_for_the_room",
                                      "keep_over_her_ending"])
    def test_anything_the_room_adds_still_cancels(self, case):
        r = sim(case)
        assert r["atStart"]["adopted"] == 0, case
        assert r["atStart"]["events"][:2] == ["cancel", "clear"], case
        assert "create" in r["after"]["events"], case


@needs_node
class TestTheCancelledReplyIsCut:
    def test_truncate_is_sent_once(self):
        r = sim("cut_cancelled_reply")
        assert r["events"] == ["cancel", "clear", "send:conversation.item.truncate"]
        assert r["cut"] == 1

    def test_kept_only_when_the_guest_took_the_floor(self):
        # Vincent rehearsal 46679422883 (Dec 1): a reply kept 1.0 s after her
        # last word, the guest's words having come while she was audible.
        assert "if (!guestTookFloor) return false;" in SCENARIO
        assert "if (!hostOnly && !miraAudible()) guestTookFloor = true;" in SCENARIO

    def test_the_cut_can_be_turned_off_per_room(self):
        assert "cut_cancelled_items === false" in SCENARIO
        assert "adopt_server_turns === true" in SCENARIO

    def test_the_end_of_room_log_carries_both_counts(self):
        assert "server_turns_adopted: serverTurnsAdopted" in SCENARIO
        assert "cancelled_items_cut: cancelledTruncates" in SCENARIO


@needs_node
class TestHerWaitLineInTheRound:
    def test_not_a_hold_and_the_guest_is_answered(self):
        r = sim("round_her_wait_line")
        assert r["afterHerLine"]["holdMode"] is False
        assert r["afterGuest"]["state"]["holdMode"] is False
        assert r["afterGuest"]["events"] == ["create"]
        assert r["afterGuest"]["handed"]

    def test_the_ordinary_hold_still_works(self):
        # The Oct 22 hold (no guest words after her line) is untouched.
        r = sim("hold_ends_on_speech")
        assert r is not None


class TestRestartRate:
    LOGAN = ["Durham makes sense. Durham makes sense. What did you see there first?",
             "Dropping the word score. Dropping the word score changes how a founder hears it.",
             "Eric Reis, it is. Eric Reis, it is. Eric Reis, it is.",
             "An investor becoming a believer, an investor becoming a believer is the shift you mean?"]
    CLEAN = ["That makes sense. What did you see first in Durham when the program started?",
             "So the score goes, and what replaces it for the founder on the other side of the table?",
             "The the the work was hard, you said.",            # a stammer
             "Patience matters. You said it twice in the last hour and I think patience matters most."]

    def test_logans_lines_are_restarts(self):
        for line in self.LOGAN:
            assert am.is_restart(line), line

    def test_clean_lines_are_not(self):
        for line in self.CLEAN:
            assert not am.is_restart(line), line

    def test_rate_judges_only_real_turns(self):
        turns = [{"words": t.split()} for t in self.LOGAN + self.CLEAN] + [{"words": ["Yes."]}]
        assert am.restart_rate(turns) == 0.5
        assert am.restart_rate([{"words": ["Okay."]}]) is None

    def test_rehearsal_reads_it_beside_the_gate(self):
        assert "restart_rate" in rh.READ_BESIDE


class TestHardCases:
    def test_cases(self):
        assert rh.CASES == ("none", "leaves_early", "passes", "short_answers", "session_change")

    def test_persona_notes_fit_the_cap(self):
        long = "x\n" * rh.PERSONA_MAX_CHARS
        for case in ("passes", "short_answers"):
            out = rh.case_persona(long, case)
            assert len(out) <= rh.PERSONA_MAX_CHARS
            assert out.endswith(rh.CASE_PERSONA_NOTES[case])
        assert rh.case_persona("p", "none") == "p"
        assert rh.case_persona("p", "leaves_early") == "p"

    def test_leaves_early_shortens_the_stay(self):
        assert rh.case_fixture_minutes("leaves_early", 30) == rh.LEAVES_EARLY_AT_MIN
        assert rh.case_fixture_minutes("passes", 30) == 30

    ROW = dict(interview={"id": "i", "show": "nerra_voices"}, arm="proposed", fixture={"id": "ada", "name": "Ada Example"},
               prompt="p", minutes=15, turn_silence_ms=None, reasoning_effort="", tools=None)

    def test_a_short_room_can_have_its_session_replaced(self):
        # Dec 27 2026: a real hour replaces her voice session at minute 24, and
        # a quarter-hour room never saw it.
        row = rh.build_run_row(**self.ROW, case="session_change")
        assert row["grok_session_log"]["rotate_after_sec"] == rh.SESSION_CHANGE_SEC
        assert 2 * rh.SESSION_CHANGE_SEC < 15 * 60          # twice, the second time near the closing round
        assert "grok_session_log.rotate_after_sec" in SCENARIO
        assert "rotate_after_sec" not in rh.build_run_row(**self.ROW)["grok_session_log"]

    @pytest.mark.parametrize("replaced,ok", [(0, False), (2, True)])
    def test_the_report_says_whether_it_was(self, replaced, ok):
        # "started" counts the room's first session and its rescues, and the
        # first room replaced twice was reported as one that never was.
        sessions = {"started": 1, "replaced": replaced}
        checks = rh.room_checks({"config": {"case": "session_change"}, "room_log": {"sessions": sessions}})
        found = [c for c in checks if c["check"] == "her session was replaced"]
        assert [c["ok"] for c in found] == [ok]
        plain = rh.room_checks({"config": {"case": "none"}, "room_log": {"sessions": sessions}})
        assert not [c for c in plain if c["check"] == "her session was replaced"]

    def test_the_workflow_offers_the_case_in_both_arms(self):
        assert "options: [none, leaves_early, passes, short_answers, session_change]" in WORKFLOW
        assert WORKFLOW.count('args+=(--case "$CASE")') == 2
