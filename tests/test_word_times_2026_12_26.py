"""Word times for a hand re-cut stay out of the public log (Dec 26 2026)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipelines" / "voices"))

import word_times  # noqa: E402

RUN = {"id": "r1", "grok_session_log": {"tracks": {
    "processed": {"mira": "https://x/mira.wav", "guest": "https://x/guest.wav"},
    "processed_channels": {"guest": "left"}, "edit": {"url": "https://x/edit.mp3"}}}}


def test_windows_are_read_as_minutes_or_seconds():
    assert word_times.windows("6:20-7:00, 600-612.5") == [(380.0, 420.0), (600.0, 612.5)]
    assert word_times.windows("") == []
    with pytest.raises(SystemExit):
        word_times.windows("7:00-6:20")


def test_the_room_is_every_voice_on_its_own_track_and_the_edit_is_one_file():
    assert word_times.sources(RUN) == [("mira", "https://x/mira.wav", ""), ("guest", "https://x/guest.wav", "left")]
    assert word_times.sources(RUN, edit=True) == [("edit", "https://x/edit.mp3", "")]
    assert word_times.sources({"grok_session_log": None}) == []


def test_the_words_go_to_the_database_and_the_log_gets_counts(monkeypatch, capsys):
    import assemble_edit
    import common
    kept = []
    monkeypatch.setattr(common, "sb_select", lambda table, query: [RUN])
    monkeypatch.setattr(common, "sb_insert", lambda table, row: kept.append((table, row)))
    monkeypatch.setattr(assemble_edit, "_fetch", lambda url, dest, cache: dest)
    monkeypatch.setattr(word_times, "decode", lambda path, at, channel="": path.name)
    said = [SimpleNamespace(words=[SimpleNamespace(start=0.5, end=0.9, word=" secret"),
                                   SimpleNamespace(start=1.0, end=1.4, word=" word")])]
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(
        WhisperModel=lambda *a, **k: SimpleNamespace(transcribe=lambda audio, **kw: (said, None))))
    assert word_times.main(["r1", "--at", "10-20"]) == 0
    out = capsys.readouterr().out
    assert "secret" not in out and "guest: 2 words in 1 window(s)" in out
    (table, row), = kept
    note = json.loads(row["notes"])
    assert (table, row["job"], note["clock"]) == ("producer_runs", "word_times", "room")
    assert note["words"]["guest"] == [[10.5, 10.9, "secret"], [11.0, 11.4, "word"]]       # on the room's clock


def test_a_cut_inside_a_sentence_can_be_put_in_a_stop(monkeypatch, tmp_path):
    """The words say which sentence; where the voice stops says where to cut."""
    import assemble_edit
    import numpy as np
    rng = np.random.default_rng(3)
    x = rng.normal(0, 0.0005, 4 * word_times.RATE).astype(np.float32)
    for a, b in ((0.5, 1.5), (1.62, 3.0)):
        i, j = int(a * word_times.RATE), int(b * word_times.RATE)
        x[i:j] = rng.normal(0, 0.1, j - i)
    monkeypatch.setattr(assemble_edit, "_fetch", lambda url, dest, cache: dest)
    monkeypatch.setattr(word_times, "decode", lambda *_a: x)
    model = SimpleNamespace(transcribe=lambda audio, **kw: ([], None))
    _words, talk = word_times.measure(RUN, [(100.0, 104.0)], False, model, tmp_path)
    assert talk["guest"] == [pytest.approx([100.5, 101.5], abs=0.03), pytest.approx([101.62, 103.0], abs=0.03)]


def test_a_short_take_is_logged_by_its_length_never_by_its_words(monkeypatch):
    """Mira's introduction to an unpublished episode names the guest, and the
    job that records it runs in public Actions logs."""
    import narrate
    text = "That's Ada, who boiled a powder in a harbour kitchen and sold the first jars from a ferry in the rain."
    for seconds, said in ((0.1, text), (0.05, "Ada boiled a powder.")):
        monkeypatch.setattr(narrate, "_duration", lambda _p, s=seconds: s)
        with pytest.raises(RuntimeError) as err:
            narrate._check_not_truncated(Path("take.mp3"), said)
        assert "Ada" not in str(err.value) and "powder" not in str(err.value) and "words" in str(err.value)
    src = (ROOT / "pipelines" / "voices" / "narrate.py").read_text(encoding="utf-8")
    assert "%.60s" not in src and "text[:60]" not in src and "len(para.split()))" in src
