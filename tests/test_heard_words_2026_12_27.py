"""A line is stamped where its speaker was heard saying it (Dec 27 2026).

The transcriber skips silences and puts its times back afterwards. In each of
the two interviews checked word by word, one sentence said after a long
silence came back stamped before it, right behind that speaker's previous
line: the guest read an answer in front of its question, and marking that
line would have cut the wrong passage.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / "pipelines" / "voices")):
    if p not in sys.path:
        sys.path.insert(0, p)

import heard_words  # noqa: E402

RATE = heard_words.RATE


def track(*talk, length=60.0, floor=0.0005):
    """A quiet track with a voice on it from a to b, for every (a, b)."""
    rng = np.random.default_rng(7)
    x = rng.normal(0, floor, int(length * RATE)).astype(np.float32)
    for a, b in talk:
        i, j = int(a * RATE), int(b * RATE)
        x[i:j] = rng.normal(0, 0.1, j - i)
    return x


def seg(text, at, step=0.4):
    words = [{"word": w, "start": round(at + i * step, 2), "end": round(at + i * step + step - 0.05, 2)}
             for i, w in enumerate(text.split())]
    return {"text": text, "start": words[0]["start"], "end": words[-1]["end"], "words": words}


BEFORE, ANSWER, AFTER = "That is where we looked.", "I think it goes back to what we measure.", "And then we knew."


def room():
    """The answer is said at 30 s and stamped at 12.3, behind the line before it."""
    return [seg(BEFORE, 10.0), seg(ANSWER, 12.3), seg(AFTER, 40.0)], track((9.9, 12.1), (30.0, 33.8), (39.9, 41.7))


def test_a_sentence_left_before_the_silence_goes_to_where_it_was_said():
    segments, samples = room()
    assert heard_words.place(segments, samples) == 1
    moved = segments[1]
    assert moved["start"] == pytest.approx(30.0, abs=0.1) and moved["end"] <= 33.9
    assert moved["start"] == moved["words"][0]["start"]
    assert [w["start"] for w in moved["words"]] == sorted(w["start"] for w in moved["words"])
    assert (segments[0]["start"], segments[2]["start"]) == (10.0, 40.0)      # the lines that were right stay


def test_words_over_speech_are_left_alone():
    segments, samples = [seg(BEFORE, 10.0), seg(ANSWER, 30.0), seg(AFTER, 40.0)], room()[1]
    was = copy.deepcopy(segments)
    assert heard_words.place(segments, samples) == 0 and segments == was


@pytest.mark.parametrize("samples", [
    track((9.9, 12.1), (39.9, 41.7)),                          # nothing more was said: the words were made up
    track((9.9, 12.1), (30.0, 30.3), (39.9, 41.7)),            # a cough is not nine words
    track((9.9, 12.1), (30.0, 33.8), (39.9, 41.7), floor=0.05),        # a hiss under the voice hides the silences
    "no decoder on this machine",
])
def test_a_track_that_does_not_settle_it_moves_nothing(samples):
    segments = room()[0]
    was = copy.deepcopy(segments)
    assert heard_words.place(segments, samples) == 0 and segments == was


def test_speech_that_has_its_own_words_is_not_given_others():
    segments = [seg(BEFORE, 10.0), seg("Words nobody said at all.", 13.0), seg(ANSWER, 30.0)]
    assert heard_words.place(segments, track((9.9, 12.1), (29.9, 33.8))) == 0


@pytest.mark.parametrize("at", [11.6, 11.9, 12.0, 12.15])
def test_a_sentence_crammed_onto_the_end_of_the_line_before_is_not_split(at):
    """Nine words in a third of a second, some of them over the last word of
    the line before: all nine go to where they were said, and it keeps its own."""
    segments, samples = room()
    segments[1] = seg(ANSWER, at, step=0.035)
    for w in segments[1]["words"]:
        w["end"] = w["start"] + 0.03
    before = copy.deepcopy(segments[0])
    assert heard_words.place(segments, samples) == 1
    assert segments[1]["start"] == pytest.approx(30.0, abs=0.1) and segments[0] == before
    assert segments[1]["words"][-1]["start"] > 31.0


def test_quick_talk_with_its_own_speech_under_it_stays():
    segments = [seg(BEFORE, 10.0), seg("and it was all of a piece with that", 12.05, step=0.06), seg(AFTER, 40.0)]
    was = copy.deepcopy(segments)
    assert heard_words.place(segments, track((9.9, 12.7), (39.9, 41.7))) == 0 and segments == was


def test_words_either_side_of_a_pause_are_two_passages():
    """Moved as one, the words after the pause landed inside the talk before it."""
    segments = [seg(BEFORE, 10.0), seg("We went back.", 13.0), seg("Twice again.", 19.0), seg(AFTER, 40.0)]
    samples = track((9.9, 12.1), (16.0, 17.2), (25.0, 25.8), (39.9, 41.7))
    moves = []
    assert heard_words.place(segments, samples, moves=moves) == 1
    assert moves == [[13.0, pytest.approx(16.0, abs=0.1), 3]] and segments[2]["start"] == 19.0


@pytest.fixture()
def tracks(monkeypatch, tmp_path):
    """Mira asks at 20 s; the guest's answer is said at 30 and stamped at 12.3,
    and the transcriber puts a "You" in the silence."""
    import engine.transcripts as transcripts
    guest, guest_track = room()
    guest.insert(2, {**seg("You", 25.0), "avg_logprob": -0.9})       # made up out of the silence between
    heard = {"guest": (guest, guest_track), "mira": ([seg("What did you measure?", 20.0)], track((19.9, 21.6)))}

    def whisper(wav, out, name, **_kw):
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps({"segments": heard[Path(wav).stem][0]}))
        return type("R", (), {"json_path": path})()
    monkeypatch.setattr(transcripts, "generate_transcript", whisper)
    monkeypatch.setattr(transcripts, "load_whisper_audio", lambda wav: heard[Path(wav).stem][1])
    return tmp_path


IN_ORDER = ["[00:10] Guest: " + BEFORE, "[00:20] Mira: What did you measure?",
            "[00:30] Guest: " + ANSWER, "[00:40] Guest: " + AFTER]


def test_the_guest_reads_the_answer_after_its_question(tracks):
    import post_interview as pi
    words = {}
    transcript, _confidence = pi.diarized_tracks(
        [("Guest", tracks / "guest.wav"), ("Mira", tracks / "mira.wav")], tracks, words_out=words)
    assert transcript.splitlines() == IN_ORDER
    assert not [w for w in words["Guest"] if 13 < w["start"] < 29]           # the room's measures read the same times


def test_a_rehearsal_is_measured_the_same_way(tracks, monkeypatch):
    import post_interview as pi
    import rehearsal
    from audio import mix_tracks
    monkeypatch.setattr(pi, "fetch_recording", lambda run, d: tracks / "raw.mp3")
    monkeypatch.setattr(pi, "fetch_leg_recording", lambda url, d, name: None)
    monkeypatch.setattr(pi, "_track_durations", lambda t: {})
    monkeypatch.setattr(pi, "room_offsets", lambda run, durations: {})
    monkeypatch.setattr(mix_tracks, "split_channels", lambda raw, d: (tracks / "guest.wav", tracks / "mira.wav"))
    monkeypatch.setattr(mix_tracks, "duration_seconds", lambda p: 60.0)
    got = rehearsal.transcribe_run({}, tracks)
    assert got["transcript"].splitlines() == IN_ORDER
    assert not [w for w in got["words_by_role"]["guest"] if 13 < w["start"] < 29]


def test_the_instrument_keeps_what_another_rule_would_be_tried_on(tracks, monkeypatch, capsys):
    """Word times come back a little different each time, so the recording that
    shows the fault has to be kept as it was heard: `word_times.py --lines`."""
    import assemble_edit
    import common
    import engine.transcripts as transcripts
    import word_times
    kept = []
    sides = {role: f"https://x/{role}.wav" for role in ("guest", "mira")}
    monkeypatch.setattr(common, "sb_select", lambda *_a: [{"id": "r1", "grok_session_log": {"tracks": {"processed": sides}}}])
    monkeypatch.setattr(common, "sb_insert", lambda _table, row: kept.append(json.loads(row["notes"])))
    monkeypatch.setattr(assemble_edit, "_fetch", lambda _url, dest, _cache: dest)
    monkeypatch.setattr(word_times, "decode", lambda path, _at, _channel="": transcripts.load_whisper_audio(path))
    assert word_times.main(["r1", "--lines"]) == 0
    note, = kept
    (was, now, count), = note["moved"]["guest"]
    assert (was, count) == (12.3, 9) and now == pytest.approx(30.0, abs=0.1) and note["moved"]["mira"] == []
    assert note["heard"]["guest"][5][0] == 12.3 and [text for _at, text in note["words"]["guest"]] == [BEFORE, ANSWER, AFTER]
    assert note["talk"]["guest"][0] == pytest.approx([9.9, 12.1], abs=0.05) and len(note["talk"]["guest"]) == 3
    out = capsys.readouterr().out
    assert "1 passage(s) put back where they were said" in out and "measure" not in out


def test_a_track_that_cannot_say_has_no_talk_on_it():
    assert heard_words.talk(track((10.0, 20.0), floor=0.05)) == [] == heard_words.talk(np.zeros(10))
