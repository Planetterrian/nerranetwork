"""Dec 18 2026: a pause inside one reply is not a self-answer at the gate.

The rehearsal before Dillon Mohr's room failed twice on one "self-answered
turn" each: 1.1 s and 1.7 s after her last word, one request in the room's
trace. ``audio_metrics`` splits a turn at 1.0 s of silence, so a breath
inside a reply read as a second turn. The gate counts a self-answer from
``SELF_ANSWER_MIN_SILENCE_SEC`` up; a shorter span is printed, never hidden.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "voices"))

import audio_metrics as am  # noqa: E402
import rehearsal  # noqa: E402


def _metrics(spans):
    return {"self_answered_spans": spans, "self_answered_turns": len(spans)}


class TestAPauseIsNotASelfAnswer:
    def test_a_short_silence_is_a_pause_and_a_long_one_still_counts(self):
        m = rehearsal.gate_self_answers(_metrics([[425.0, 426.1], [144.3, 146.0], [300.0, 308.5]]))
        assert m["self_answered_turns"] == 1
        assert m["self_answered_spans"] == [[300.0, 308.5]]
        assert m["turn_pauses"] == 2

    def test_the_threshold_sits_between_the_two_kinds_the_rehearsals_showed(self):
        # Nov 9 to Dec 18: nine spans of 1.0-1.7 s, two of 3.7 s and 8.5 s.
        assert 1.7 < rehearsal.SELF_ANSWER_MIN_SILENCE_SEC < 3.7
        assert rehearsal.SELF_ANSWER_MIN_SILENCE_SEC > am.TURN_GAP_SEC

    def test_a_real_self_answer_still_fails_the_room_and_the_gate(self):
        m = rehearsal.gate_self_answers(_metrics([[10.0, 18.5]]))
        assert m["self_answered_turns"] == 1 and m["turn_pauses"] == 0

    def test_an_unmeasured_room_is_left_alone(self):
        m = {"self_answered_turns": None}
        assert rehearsal.gate_self_answers(m) is m

    def test_the_pause_is_printed_and_read_beside_the_verdict(self):
        m = rehearsal.gate_self_answers(_metrics([[425.0, 426.1]]))
        line = rehearsal.where_to_listen(m)
        assert "a pause inside her turn (not counted) at 07:06 (1.1 s)" in line
        assert "her turn again" not in line
        assert "turn_pauses" in rehearsal.READ_BESIDE

    def test_the_episode_metric_still_counts_every_span(self):
        mira = [{"start": 0, "end": 5, "words": ["a"]}, {"start": 6.2, "end": 9, "words": ["b"]}]
        assert am.self_answered(mira_turns=mira, guest_turns=[]) == 1
