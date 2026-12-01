"""Dec 1 2026: a turn after her one-line opener is shaped too.

With a cancelled reply cut from her context (Logan's room fix) she stopped
restarting, and her own habit showed: one short line folded from the answer,
then the question. Vincent's one-liner rate was 0.68 in both rehearsal rooms
with the cut (46708804285, 46726307694) against 0.45-0.55 in the deployed room
once its restarts ("fair enough, I'll drop it. Fair enough, I'll drop it.")
are read as one line: the restart had been lengthening her lead by accident.

The room already hands her the shape of every second ordinary turn (Nov 12);
now it also shapes the turn after a line of hers that put one short sentence
before its question. The room sees her last line, a standing brief cannot.
Off for one room: ``grok_session_log.shape_after_one_liner: false``.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "pipelines" / "voices"))

from test_mira_rooms_2026_11_12 import SCENARIO, sim  # noqa: E402

import audio_metrics  # noqa: E402


class TestShapeAfterAOneLiner:
    def test_every_turn_after_a_one_liner_is_shaped(self):
        out = sim("shape_after_one_liner")
        assert [bool(t) for t in out["turns"]] == [True, True, True, True]

    def test_a_line_that_builds_leaves_the_cadence_alone(self):
        out = sim("shape_after_one_liner")
        # The built line came on an odd turn (shaped by the cadence); the
        # turn after it is even and her line built, so it is hers.
        assert out["bare"] == ""

    def test_one_room_can_switch_it_off(self):
        out = sim("shape_after_one_liner_off")
        assert [bool(t) for t in out["turns"]] == [True, False, True, False]

    def test_the_every_second_turn_rotation_is_unchanged(self):
        out = sim("turn_shapes")
        assert [bool(t) for t in out["turns"]] == [True, False, True, False, True, False]

    def test_the_room_and_the_instrument_share_one_bound(self):
        m = re.search(r"const ONE_LINER_MAX_WORDS = (\d+);", SCENARIO)
        assert m and int(m.group(1)) == audio_metrics.ONE_LINER_MAX_WORDS

    def test_the_decision_and_its_preview_agree(self):
        assert "turnShapeOwed = turnShapeTurns % 2 === 1 || shapeAfterOneLiner();" in SCENARIO
        assert "return (turnShapeTurns + 1) % 2 === 1 || shapeAfterOneLiner();" in SCENARIO
