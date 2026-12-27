"""Nobody waits for Mira in silence (Dec 27 2026).

The first practice room that replaced her voice session part-way (every real
hour does, at minute 24) went silent three times, and the guest's last
closing answer was met with nothing at all until they hung up four minutes
later. Two faults, neither of them new:

* The hand-over to a fresh session was made the moment a reply was "done".
  The voice service answers every pause itself, the room cancels that and
  decides the turn, and the cancelled reply is "done" as well: so the
  hand-over came in the half second in which the room was deciding, and the
  decision went with the old session. Of the fourteen interviews since
  Oct 21, six had 18 to 25 seconds of nobody speaking there, measured on the
  recordings. Two guests asked whether she was still there, two pressed "move
  on", one typed to wrap up.
* The voice service's own reply and the room's request started in the same
  instant. The first to be reported was counted as hers, and the one that
  carried her words was cancelled as a turn nobody had asked for.

The simulator drives the handlers the room registers, in the order the
service sends its events.
"""
from __future__ import annotations

import json
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest

import pipelines.voices.rehearsal as rh

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_PATH = ROOT / "voximplant" / "scenarios" / "age_of_ai_interview.js"
SCENARIO = SCENARIO_PATH.read_text(encoding="utf-8")
SIM = ROOT / "tests" / "fixtures" / "room_sim.js"
LINE = "What did your father say when the hull came back in pieces?"
BET = "What's the one bet you're making for the next twelve months that you cannot prove yet?"
BOOK = "What's a book you would recommend, and in a sentence, why?"


@lru_cache(maxsize=None)
def sim(which: str) -> dict:
    res = subprocess.run(["node", str(SIM), str(SCENARIO_PATH), which],
                         capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def said(out: dict, starts: str) -> int:
    return sum(1 for x in out["trace"] if x["d"].startswith(starts))


class TestAHandOverKeepsTheirTurn:
    @pytest.mark.parametrize("case", ["at_a_pause", "in_the_round", "while_she_is_heard", "after_the_stop"])
    def test_they_are_answered_by_the_new_session(self, case):
        out = sim("session_change_" + case)
        assert out["before"] == 1                    # not on the cancelled reply's "done"
        assert out["sessions"] == 2 and out["asked"] == 1 and out["by"] == 2
        assert out["wait"] <= 1500                   # the half second she decides in, and the new session
        assert out["nudges"] == 0 and out["undecided"] == 0

    def test_the_closing_round_goes_on(self):
        assert sim("session_change_in_the_round")["handed"] == BOOK

    def test_her_question_is_heard_out_first(self):
        out = sim("session_change_while_she_is_heard")
        assert out["due"] and out["audible"]
        assert out["after"] == 1                     # due, heard out, and still waiting for their pause

    def test_nobody_waits_while_the_guest_is_away(self):
        out = sim("session_change_guest_away")
        assert out["before"] == 1 and out["sessions"] == 2 and out["asked"] == 0

    def test_a_guest_still_talking_at_the_limit_is_not_talked_over(self):
        out = sim("session_change_forced_mid_answer")
        assert out["askedWhileTalking"] == 0 and out["asked"] == 1 and out["wait"] <= 700
        done = sim("session_change_forced_and_finished")       # they ended while nobody was listening
        assert done["asked"] == 1 and done["wait"] <= 1500

    def test_a_refused_session_costs_nothing(self):
        out = sim("session_change_refused")
        assert out["sessions"] == 1 and out["asked"] == 1 and out["wait"] <= 1000
        assert out["stillDue"] and out["later"] == {"sessions": 2, "asked": 1, "by": 2, "wait": out["later"]["wait"]}
        assert out["later"]["wait"] <= 1500

    @pytest.mark.parametrize("case,handed", [("dropped_decision", None), ("dropped_in_the_round", BOOK)])
    def test_a_lost_decision_is_made_within_five_seconds(self, case, handed):
        out = sim("session_change_" + case)
        assert out["asked"] == 1 and out["wait"] == 5000 and out["undecided"] == 1 and out["nudges"] == 0
        assert handed is None or out["handed"] == handed


class TestTwoRepliesAtOnce:
    def test_the_decision_waits_for_their_last_words(self):
        out = sim("crossed_last_copy")
        assert out["before"] == 0                    # a second after the pause, their last copy still to come
        assert [(a["at"], a["words"]) for a in out["asks"]] == [(1160, LINE)]
        assert out["crossed"] == 0

    def test_and_not_for_ever(self):
        # 13 of the 86 pauses in the last four interviews had it after 700 ms, three after 1,200.
        assert "const TURN_LAST_COPY_MS = 1200;" in SCENARIO
        assert sim("crossed_a_line")["asks"][0]["at"] == 1200

    def test_a_written_line_goes_again(self):
        out = sim("crossed_a_line")
        assert out["stopped"] == 1 and out["waits"] == 1        # both stopped before hers is asked for again
        assert [a["words"] for a in out["asks"]] == [LINE, LINE]
        assert out["asks"][1]["at"] - out["asks"][0]["at"] < 250
        assert out["lines"][-1] == "Mira: " + LINE and len(out["lines"]) == 2
        assert out["nudges"] == 0 and out["crossed"] == 1
        assert out["blocked"] == 0                              # she did not answer herself

    def test_when_both_have_ended_and_nothing_of_them_is_left_to_hear(self):
        out = sim("crossed_a_line")
        assert out["afterOne"] == 1 and out["order"] == ["clear", "say"]
        out = sim("crossed_one_end_lost")                       # the second end never came
        assert out["afterOne"] == 1 and out["order"] == ["clear", "say"]
        assert 800 <= out["asks"][1]["at"] - out["asks"][0]["at"] <= 900

    def test_the_end_of_the_other_is_not_the_end_of_hers(self):
        out = sim("crossed_own_ended_first")
        assert len(out["said"]) == 1                            # not in her record until she has said it
        assert [a["words"] for a in out["asks"]] == [LINE, LINE] and out["crossed"] == 1
        assert out["asks"][1]["at"] - out["asks"][0]["at"] < 300
        assert out["lines"][1:] == ["Mira: " + LINE]

    def test_a_line_being_heard_is_never_cut_for_a_late_reply(self):
        out = sim("crossed_a_late_one")
        assert out["order"] == ["cancel"] and out["audible"]    # the other is stopped, and her sound is left alone
        assert len(out["asks"]) == 1 and out["lines"][1:] == ["Mira: " + LINE]
        assert out["late"] == 1 and out["crossed"] == 0 and out["blocked"] == 0

    def test_so_does_a_turn_in_her_own_words(self):
        out = sim("crossed_her_own_words")
        assert len(out["asks"]) == 2 and out["asks"][0]["told"] == out["asks"][1]["told"] != ""

    def test_once(self):
        out = sim("crossed_twice")
        assert out["third"] == 2 and out["crossed"] == 1 and out["blocked"] == 1
        assert out["later"] == 1                                # then the dead-air clock has it

    def test_a_guest_who_goes_on_gets_a_line_for_all_of_it(self):
        out = sim("crossed_then_they_go_on")
        assert out["dropped"]["asks"] == 1 and out["dropped"]["waiting"] == ""
        assert out["dropped"]["state"]["pendingTurn"] is False
        assert out["asks"] == [LINE, "Why did he keep the pieces?"]

    def test_a_closing_question_is_not_lost(self):
        out = sim("crossed_in_the_round")
        assert out["asks"] == [BET, BET] and out["lines"][-1] == "Mira: " + BET
        assert out["asked"] == [1, 2] and out["next"] == BOOK and out["rehands"] == 0

    def test_nor_are_her_thanks(self):
        out = sim("crossed_at_the_thanks")
        assert len(out["asks"]) == 2 and out["asks"][0] == out["asks"][1]
        assert out["asks"][1].startswith("The closing round is complete.")
        assert out["thanked"] and out["lines"][-1].startswith("Mira: Thank you")

    def test_a_reply_out_of_nowhere_is_still_stopped(self):
        out = sim("crossed_a_self_answer")
        assert out["asks"] == 1 and out["blocked"] == 1 and out["crossed"] == 0


class TestASoundIsNotAnAnswer:
    def test_her_question_is_still_out(self):
        assert sim("crossed_a_sound")["nudges"] == 1

    def test_nor_does_it_stop_the_closing_round(self):
        assert sim("crossed_a_sound_in_the_round")["asks"] == 1


class TestTheRoomKeepsCount:
    def test_in_the_record_of_the_hour(self):
        body = SCENARIO[SCENARIO.index("async function endRoom(reason)"):]
        body = body[:body.index("\n}\n")]
        for line in ("undecided_pauses: undecidedPauses,", "crossed_turns: crossedTurns,", "late_replies: lateReplies,"):
            assert line in body

    def test_in_the_rehearsal_report(self):
        assert said(sim("crossed_a_line"), "her turn crossed") == 1
        assert said(sim("session_change_dropped_decision"), "their pause was left undecided") == 1
        lines = ["handing over to a fresh session after 337s at a pause (38 lines of transcript, xAI cap 30 min)",
                 "hand-over failed, staying on the current session: busy",
                 "handing over to a fresh session after 368s at a pause (40 lines of transcript, xAI cap 30 min)"]
        trace = [{"t": "2026-12-27T03:00:%02d.000Z" % i, "e": "grok", "d": d} for i, d in enumerate(lines)]
        trace += [{"t": "2026-12-27T03:01:00.000Z", "e": "turn", "d": d} for d in (
            "their pause was left undecided; deciding it now (#1)",
            "her turn crossed with a reply of the voice service's own; both stopped, and hers goes again (#1)")]
        log = rh.room_log(trace)
        assert log["sessions"]["replaced"] == 1
        assert log["turns"]["undecided_pauses"] == 1 and log["turns"]["crossed"] == 1


class TestARoomWithALongWaitDoesNotPass:
    @staticmethod
    def check(gaps, holds=0):
        record = {"metrics": {"turn_gaps_ms": gaps}, "room_log": {"holds": {"entered": holds}}}
        return [(c["ok"], c["detail"]) for c in rh.room_checks(record) if c["check"].startswith("nobody waits")]

    def test_the_silences_no_check_saw(self):
        assert self.check([3800, 21600, 4100, 24000]) == [(False, "2 wait(s), the longest 24.0 s")]

    def test_a_good_room(self):
        assert self.check([3800, 5700]) == [(True, "longest 5.7 s")]

    def test_a_guest_who_stepped_away_is_not_a_wait_for_her(self):
        assert self.check([3800, 168800], holds=1) == [(True, "longest 3.8 s")]
        assert self.check([3800, 168800, 21600], holds=1)[0][0] is False

    def test_an_unmeasured_room_says_nothing(self):
        assert self.check(None) == [] and self.check([]) == []

    def test_a_silence_the_guest_breaks_is_still_a_silence(self, monkeypatch):
        """In two of the six real rooms the guest asked whether she was there,
        and the time before HER answer read as five or six seconds."""
        monkeypatch.syspath_prepend(str(ROOT / "pipelines" / "voices"))
        import audio_metrics as am

        def said(text, start):
            return [{"word": w, "start": start + i * 0.4, "end": start + i * 0.4 + 0.3} for i, w in enumerate(text.split())]
        mira = said("What did you do on the first morning?", 0.0)
        thinking = said("I took the engine out.", mira[-1]["end"] + 12.0)
        asking = said("Are you still there?", thinking[-1]["end"] + 20.0)
        answer = said("I am. What was behind it?", asking[-1]["end"] + 4.0)
        measured = am.measure_audio({"mira": mira + answer, "guest": thinking + asking})
        assert max(measured["turn_gaps_ms"]) == 4000, "her answer did come four seconds after they had asked"
        assert measured["waits_ms"] == [20000, 4000], "the twelve seconds before their answer are theirs"
        checks = {c["check"]: c for c in rh.room_checks({"metrics": measured, "room_log": {}})}
        assert checks["nobody waits over 10 s for her"]["ok"] is False
        assert checks["nobody waits over 10 s for her"]["detail"] == "1 wait(s), the longest 20.0 s"
