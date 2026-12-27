"""The conversation opens on a whole word (Dec 26 2026).

The automatic cutter opens an episode's conversation at the stamp of Mira's
first line plus 0.6 s, so the talk before it stays out. The stamp is a whole
second cut down, so the word it belongs to begins anywhere in that second,
and more than half of that second is behind the pad. On three of the ten
episodes whose opening was read back word by word, her first word was cut
into or gone. The audio knows where the word starts; the assembler asks it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipelines" / "voices"))
sys.path.insert(0, str(ROOT))

np = pytest.importorskip("numpy")

import assemble_edit as asm  # noqa: E402
import edit_transcript as et  # noqa: E402

AUTO = (ROOT / "pipelines" / "voices" / "auto_edit.py").read_text(encoding="utf-8")
ASSEMBLE = (ROOT / "pipelines" / "voices" / "assemble_edit.py").read_text(encoding="utf-8")

LINE = 62.0                       # the line's stamp
LO = LINE - 0.5                   # where the probe starts listening


def _frames(*spans):
    """10 ms frames from LO, True inside each (from, to) span of seconds."""
    loud = np.zeros(160, dtype=bool)
    for a, b in spans:
        loud[int(round((a - LO) * 100)):int(round((b - LO) * 100))] = True
    return loud


class TestWhereTheFirstWordBegins:
    def test_a_word_after_a_pause(self):
        assert asm.first_word(_frames((62.2, 63.1)), LO, LINE) == pytest.approx(62.2)

    def test_the_first_of_two_words_not_the_second(self):
        # "Welcome, Rae." with a breath between them.
        assert asm.first_word(_frames((62.1, 62.5), (62.8, 63.1)), LO, LINE) == pytest.approx(62.1)

    def test_the_talk_before_it_stays_out(self):
        # Somebody else finishes a quarter of a second into the stamp.
        assert asm.first_word(_frames((61.5, 62.25), (62.45, 63.1)), LO, LINE) == pytest.approx(62.45)

    def test_a_stamp_a_hair_late(self):
        assert asm.first_word(_frames((61.9, 63.1)), LO, LINE) == pytest.approx(61.9)

    def test_talk_with_no_pause_gives_no_answer(self):
        assert asm.first_word(_frames((61.5, 63.1)), LO, LINE) is None

    def test_silence_gives_no_answer(self):
        assert asm.first_word(_frames(), LO, LINE) is None

    def test_a_catch_inside_a_word_is_not_a_pause(self):
        assert asm.first_word(_frames((61.5, 62.3), (62.4, 63.1)), LO, LINE) is None


class TestThePieceStartsThere:
    def _open(self, monkeypatch, loud, **cut):
        heard = {}

        def frames(src, lo, hi, cut=None):
            heard["from"] = lo
            return loud
        monkeypatch.setattr(asm, "_loud_frames", frames)
        cut = {"from": "mix:clean", "start": 62.6, "end": 300.0, "opens_on": LINE, **cut}
        asm._open_on_the_first_word(cut, "x.wav")
        assert heard.get("from", LO) == pytest.approx(LO)
        return cut["start"]

    def test_just_before_the_word(self, monkeypatch):
        assert self._open(monkeypatch, _frames((62.2, 63.1))) == pytest.approx(62.12)

    def test_never_later_than_the_cutter_said(self, monkeypatch):
        assert self._open(monkeypatch, _frames((62.9, 63.1))) == 62.6

    def test_no_answer_keeps_the_cutters_start(self, monkeypatch):
        assert self._open(monkeypatch, None) == 62.6
        assert self._open(monkeypatch, _frames()) == 62.6

    def test_a_piece_the_cutter_did_not_mark_is_left_alone(self, monkeypatch):
        monkeypatch.setattr(asm, "_loud_frames", lambda *a, **k: pytest.fail("probed"))
        cut = {"from": "mix:clean", "start": 90.0, "end": 300.0}
        asm._open_on_the_first_word(cut, "x.wav")
        assert cut["start"] == 90.0


class TestTheWiring:
    def test_only_the_first_piece_is_marked(self):
        body = AUTO[AUTO.index("def build("):AUTO.index("def _cold_open(")]
        assert body.count("**opens,") == 2
        assert 'at, ack, opens = d["to"], d.get("skip_ack"), {}' in body

    def test_both_beds_ask_the_audio(self):
        assert ASSEMBLE.count("_open_on_the_first_word(cut, ") == 2

    def test_a_passage_the_guest_took_off_the_front_stays_off(self):
        cut = {"from": "mix:clean", "start": 62.6, "end": 120.0, "opens_on": LINE}
        (piece,), _n = et.apply_windows([cut], [{"start_sec": 60.0, "end_sec": 70.0}])
        assert piece["start"] > 69.0 and "opens_on" not in piece
        # A passage from the middle leaves the opening as it was.
        first, _gap, second = et.apply_windows([cut], [{"start_sec": 80.0, "end_sec": 90.0}])[0]
        assert first["opens_on"] == LINE and "opens_on" not in second

    def test_the_greeting_it_opens_on_is_in_the_transcript(self):
        room = "[01:02] Mira: Welcome, Rae.\n[01:03] Mira: What did you sell first?\n"
        cut = {"from": "mix:clean", "start": 62.12, "end": 100.0, "opens_on": LINE}
        lines = et.transcript_of_the_edit(room, [cut], [37.88]).splitlines()
        assert lines == ["[00:00] Mira: Welcome, Rae.", "[00:01] Mira: What did you sell first?"]
        # The cutter's clock can sit behind the room's.
        late = {**cut, "start": 58.12, "end": 96.0, "opens_on": LINE - 4.0}
        assert et.transcript_of_the_edit(room, [late], [37.88], room_offset_sec=4.0).splitlines() == lines


class TestThePublicLog:
    """The assemble job's log is public and the episode may not be out."""

    def test_a_sentence_taken_off_the_front_is_not_printed(self, monkeypatch, caplog):
        said = "You told me your brother never came back."
        cut = {"from": "mix:clean", "start": 194.0, "end": 300.0,
               "skip_ack": {"line_at": 194.0, "until_sec": 196.2, "ack": said}}
        found = np.array([True] * 200 + [False] * 30 + [True] * 200)
        with caplog.at_level("INFO"):
            for loud in (found, np.array([True] * 400)):
                monkeypatch.setattr(asm, "_loud_frames", lambda *a, loud=loud, **k: loud)
                asm._start_after_the_ack(dict(cut), "x.wav")
        assert "8 words" in caplog.text and "brother" not in caplog.text
