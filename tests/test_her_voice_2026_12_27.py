"""Dec 27 2026: with a line writer the voice platform speaks most of Mira's
lines and the model speaks the rest. A listener must not hear two hosts, so a
rehearsal sets the two side by side from its own recording."""

from __future__ import annotations

import sys
import wave
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT), str(ROOT / "pipelines" / "voices")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import her_voice as hv  # noqa: E402

SR = hv.SR


def voice(seconds: float, pitch: float, tilt: float = 1.0) -> np.ndarray:
    """A voiced sound: harmonics that fall away, with a slow wobble in the pitch."""
    t = np.arange(int(seconds * SR)) / SR
    phase = 2 * np.pi * np.cumsum(pitch * (1 + 0.05 * np.sin(2 * np.pi * 0.7 * t))) / SR
    x = sum(np.sin(k * phase) / k ** tilt for k in range(1, 12) if k * pitch < SR / 2)
    rng = np.random.default_rng(3)
    return (0.1 * x + 0.001 * rng.standard_normal(len(t))).astype(np.float32)


def words(start: float, end: float) -> list:
    n = int((end - start) / 0.4)
    return [{"start": start + i * 0.4, "end": start + i * 0.4 + 0.38, "word": f"w{i}"} for i in range(n)]


def a_room(platform_pitch: float, tilt: float = 1.0, deliver: str = "say"):
    """Four lines of her own and four the platform spoke, twelve seconds apart."""
    audio, heard, trace = np.zeros(int(100 * SR), dtype=np.float32), [], [{"t": "2026-12-27T01:00:00.000Z", "e": "room", "d": "opened"}]
    for i in range(8):
        a, theirs = 2.0 + i * 12, i % 2 == 1
        audio[int(a * SR):int((a + 4) * SR)] = voice(4, platform_pitch if theirs else 200.0, tilt if theirs else 1.0)
        heard += words(a, a + 4)
        if theirs:
            at = a - 0.6
            trace.append({"t": f"2026-12-27T01:{int(at // 60):02d}:{at % 60:06.3f}Z", "e": "writer", "d": "why (stopped, 1629 ms)"})
    return audio, heard, {"scenario_trace": trace, "grok_session_log": {"line_writer": {"on": True, "deliver": deliver}}}


@pytest.fixture()
def wav(tmp_path):
    def write(audio):
        path = tmp_path / "her.wav"
        with wave.open(str(path), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(SR)
            f.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
        return path
    return write


def test_the_same_voice_measures_as_one(wav):
    audio, heard, run = a_room(200.0)
    m = hv.measure(run, heard, wav(audio))
    assert m["own"]["lines"] == m["platform"]["lines"] == 4
    assert abs(m["own"]["pitch_hz"] - m["platform"]["pitch_hz"]) <= 4
    assert m["colour_apart_db"] <= m["colour_itself_db"] + 0.5


def test_a_second_host_shows(wav):
    audio, heard, run = a_room(120.0, tilt=2.2)
    m = hv.measure(run, heard, wav(audio))
    assert m["own"]["pitch_hz"] - m["platform"]["pitch_hz"] > 60
    assert m["colour_apart_db"] > 3 * max(m["colour_itself_db"], 0.5)
    assert "the platform spoke" in hv.sentence(m) and "apart" in hv.sentence(m)


def test_the_guest_is_the_other_end_of_the_ruler(wav, tmp_path):
    """0.5 dB or 5 dB means nothing alone: one voice against itself is one end,
    and hers against the guest's the other."""
    audio, heard, run = a_room(200.0)
    other, said, _ = a_room(120.0, tilt=2.2)
    guest = tmp_path / "guest"
    guest.mkdir()
    hers = wav(audio)
    theirs = hers.rename(tmp_path / "hers.wav")
    m = hv.measure(run, heard, theirs, guest=([w for w in said if int((w["start"] - 2) // 12) % 2 == 1], wav(other), 0.0))
    assert m["colour_guest_db"] > 3 * max(m["colour_apart_db"], m["colour_itself_db"])
    assert "one voice against itself here" in hv.sentence(m) and "hers against the guest's" in hv.sentence(m)


def test_a_recording_that_starts_later_than_the_room(wav):
    audio, heard, run = a_room(200.0)
    shift = 1.5
    m = hv.measure(run, heard, wav(audio[int(shift * SR):]), shift)
    assert m["own"]["pitch_hz"] == pytest.approx(200, abs=8)


@pytest.mark.parametrize("deliver, on", [("hand", True), ("say", False)])
def test_where_the_platform_said_nothing_every_line_is_hers(wav, deliver, on):
    audio, heard, run = a_room(200.0, deliver=deliver)
    run["grok_session_log"]["line_writer"]["on"] = on
    m = hv.measure(run, heard, wav(audio))
    assert m["platform"]["lines"] == 0 and m["own"]["lines"] == 8
    assert hv.sentence(m).startswith("her voice: ")


def test_what_counts_as_the_platform_speaking():
    log = {"line_writer": {"on": True, "deliver": "say"}}
    at = "2026-12-27T01:00:{:02d}.000Z"
    trace = [{"t": at.format(i), "e": e, "d": d} for i, (e, d) in enumerate([
        ("room", "opened"), ("writer", "why (stopped, 1629 ms)"), ("writer", "late (1953 ms, started stopped); her own words"),
        ("round", "asked 2/8: a book they would recommend"), ("round", "answered 2/8"),
        ("close", "asked for the guest's last word; waiting"), ("writer", "instance (quiet, 1603 ms, with a sentence first: own)"),
        ("writer", "the platform never spoke the words; she says them, and every line from here"), ("writer", "why (stopped, 1100 ms)")])]
    assert hv.said_by_platform({"scenario_trace": trace, "grok_session_log": log}) == [1.0, 3.0, 5.0, 6.0]


def test_too_little_speech_says_nothing_about_a_voice(wav):
    audio, heard, run = a_room(200.0)
    m = hv.measure(run, [w for w in heard if w["start"] < 20], wav(audio))
    assert "pitch_hz" not in m["platform"] and m["colour_apart_db"] is None


def test_a_check_that_breaks_never_costs_a_room():
    import rehearsal
    assert rehearsal.her_voice({}, {"words_by_role": {}, "mira_track": "/nowhere.wav"}) == {}


def test_the_rooms_report_carries_it():
    import rehearsal
    text = rehearsal.room_markdown({"arm": "proposed", "fixture": "f", "run_id": "r", "room_log": {}, "metrics": {
        "her_voice": {"own": {"lines": 3, "pitch_hz": 200}, "platform": {"lines": 30, "pitch_hz": 201},
                      "colour_apart_db": 1.1, "colour_itself_db": 0.9}}})
    assert "her voice, lines the platform spoke: 201 Hz" in text and "colour 1.1 dB apart" in text
