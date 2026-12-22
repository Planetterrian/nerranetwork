"""The start of a studio interview (Dec 22 2026).

Dennis Ksendzov's room: "Repeat the question" arrived under a second after he
joined, before Mira had said a word. The press took her first turn, the
opening read that line as her hello, so no greeting and no AI disclosure was
ever said, and he left thirty seconds later. Four of the seven rooms a guest
joined from Nov 16 ended in the first minutes and none came back. So: a press
before her opening never takes her turn; the steering buttons appear at her
first real question; End in the first five minutes asks why and helps; a
speakers verdict asks for headphones before Join.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_PATH = ROOT / "voximplant" / "scenarios" / "age_of_ai_interview.js"
SIM = ROOT / "tests" / "fixtures" / "room_sim.js"
STUDIO = (ROOT / "age-of-ai-studio.html").read_text(encoding="utf-8")
WORKER = (ROOT / "workers" / "voices" / "src" / "index.ts").read_text(encoding="utf-8")
NODE = shutil.which("node")
SCENARIO = SCENARIO_PATH.read_text(encoding="utf-8")


def sim(which: str) -> dict:
    out = subprocess.run([NODE, str(SIM), str(SCENARIO_PATH), which],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
class TestAPressBeforeTheOpening:
    def test_it_never_takes_her_turn(self):
        out = sim("steer_before_opening")
        assert out["events"] == []
        assert out["instructions"] == []
        assert out["steerQueued"] is False

    def test_the_page_is_told_it_was_early(self):
        out = sim("steer_before_opening")
        assert out["acks"][-1] == {"nn": 1, "ack": "repeat", "status": "early"}
        assert out["feedback"][-1]["early"] is True
        assert out["feedback"][-1]["held"] is True
        assert any("before her opening; not steered" in t["d"] for t in out["trace"])


def test_the_studio_has_words_for_an_early_press():
    assert 'early: "' in STUDIO
    assert 'm.status === "early"' in STUDIO


@pytest.mark.skipif(NODE is None, reason="node is not installed")
class TestTheButtonsAppearAtHerFirstRealQuestion:
    def test_the_human_question_of_beat_one_is_not_enough(self):
        out = sim("steer_ready")
        # Beat 1's easy question, then who she is, then the first real question.
        assert out["steps"] == [0, 0, 1]
        assert any(t["d"] == "steering buttons shown (her first real question)" for t in out["trace"])

    def test_a_timer_stands_behind_it(self):
        out = sim("steer_ready_timer")
        assert (out["before"], out["after"]) == (0, 1)


def test_a_page_that_joins_late_is_told():
    assert 'if (steerReadySent) tellPage(leg, { nn: 1, room: "steer_ready" });' in SCENARIO


def test_the_page_hides_the_panel_until_the_room_says_so():
    assert 'm.room === "steer_ready"' in STUDIO
    assert 'id="fbWait"' in STUDIO
    # The page's own fallback is longer than the room's, so the room decides.
    page_ms = int(re.search(r"STEER_PANEL_FALLBACK_MS = (\d+) \* 1000", STUDIO).group(1))
    room_ms = int(re.search(r"STEER_READY_FALLBACK_MS = (\d+) \* 1000", SCENARIO).group(1))
    assert page_ms > room_ms


class TestEndInTheFirstMinutesAsksFirst:
    def test_the_choices_and_the_window(self):
        for el in ('id="leaveAsk"', 'id="leaveCantHear"', 'id="leaveNotHeard"',
                   'id="leaveStay"', 'id="leaveAnyway"'):
            assert el in STUDIO, el
        assert "var LEAVE_ASK_MS = 5 * 60 * 1000;" in STUDIO
        assert "else if (askBeforeLeaving()) return;" in STUDIO

    def test_the_answers_reach_the_take_and_the_worker_keeps_them(self):
        assert "payload.leave_reasons = rec.leaveReasons" in STUDIO
        for reason in ("cant_hear_mira", "mira_cant_hear_me", "other", "stayed"):
            assert f'noteLeave("{reason}")' in STUDIO, reason
            assert f"  {reason}: " in WORKER, reason
        assert "leave_reasons: leaveReasons(body?.leave_reasons)" in WORKER


def test_a_speakers_verdict_asks_for_headphones_before_join():
    assert 'id="speakersAsk"' in STUDIO
    assert 'echoVerdict === "speakers" && !speakersAccepted' in STUDIO
    assert 'id="speakersJoin"' in STUDIO
