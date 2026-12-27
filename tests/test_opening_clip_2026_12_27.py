"""An episode opens on the sentence that was picked for it (Dec 27 2026).

The automatic edit took the opening clip's times from the transcript, where a
time is the start of a line and a line holds several sentences. Two of seven
openings checked by their words played what had been picked: the others began a
sentence early or stopped inside one, and one never reached it.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / "pipelines" / "voices")):
    if p not in sys.path:
        sys.path.insert(0, p)

import opening_clip  # noqa: E402

LINE = ("We kept goats back then. The river froze in one night and we walked them over it. "
        "Nobody had ever tried that before. After that we moved.")
PICKED = "The river froze in one night and we walked them over it."


def spoken(text, at=100.0, step=0.4, pause=0.6):
    """``[start, end, word]``, with a pause after every sentence."""
    out = []
    for word in text.split():
        out.append([round(at, 2), round(at + step - 0.05, 2), word])
        at += step + (pause if word[-1] in ".?!" else 0.0)
    return out


def clip(text=PICKED, start=99.9, end=108.0):
    return {"from": "track:guest", "start": start, "end": end, "gaps": False, "trim_edges": True, "text": text}


def played(got, words):
    return " ".join(w for a, b, w in words if got["start"] <= (a + b) / 2 <= got["end"])


@pytest.mark.parametrize("start, end", [(99.9, 104.0), (99.9, 101.4), (118.0, 124.0)])
def test_the_clip_plays_the_sentence_that_was_picked(start, end):
    """Its times began a sentence early, never reached it, or were past it."""
    words = spoken(LINE)
    got = opening_clip.on_its_words(clip(start=start, end=end), words)
    assert played(got, words) == PICKED == got["text"]
    first, last = words[5], words[16]
    assert -0.01 < first[0] - got["start"] < 0.11 and -0.01 < got["end"] - last[1] < 0.31
    assert got["trim_edges"] and got["from"] == "track:guest"


def test_a_sentence_that_runs_on_from_the_one_before_starts_on_its_own_word():
    words = spoken(LINE, pause=0.0)
    assert opening_clip.on_its_words(clip(), words)["start"] == pytest.approx(words[5][0], abs=0.04)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_the_last_word_has_room_and_what_follows_it_fades(tmp_path):
    """A word's end is known to a fifth of a second, so the clip runs that much
    further, under the fade the assembler puts there."""
    import subprocess
    import wave
    import numpy as np
    from assemble_edit import EDGE_TRIM
    words = spoken(LINE, pause=0.0)
    got = opening_clip.on_its_words(clip(), words)
    assert got["end"] == pytest.approx(words[16][1] + opening_clip.FADE_SEC, abs=0.01)
    assert f"afade=t=in:d={opening_clip.FADE_SEC:g},areverse" in EDGE_TRIM

    def level(samples):
        """Loudness of every 20 ms after the trim."""
        for name in ("in", "out"):
            path = tmp_path / f"{name}.wav"
            if name == "in":
                with wave.open(str(path), "wb") as f:
                    f.setparams((1, 2, 16000, 0, "NONE", ""))
                    f.writeframes((samples * 32767).astype("<i2").tobytes())
            else:
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(tmp_path / "in.wav"), "-af", EDGE_TRIM, str(path)], check=True)
        with wave.open(str(path)) as f:
            x = np.frombuffer(f.readframes(f.getnframes()), "<i2") / 32767
        return np.sqrt(np.mean(x[:len(x) // 320 * 320].reshape(-1, 320) ** 2, axis=1))
    voice = np.random.default_rng(5).normal(0, 0.1, 2 * 16000)
    cut_short = level(voice)
    assert cut_short[-1] < 0.02 and cut_short[-15] > 0.08        # the end goes down; the voice before it does not
    pause = np.zeros(16000)
    whole = level(np.concatenate([pause, voice, pause]))
    assert min(whole[6:104]) > 0.08                              # in a pause there is nothing to fade


def test_a_word_heard_differently_is_no_reason_to_lose_the_clip():
    words = spoken(LINE.replace("froze", "rose").replace("over it", "over at"))
    got = opening_clip.on_its_words(clip(), words)
    assert played(got, words) == "The river rose in one night and we walked them over at."


def test_a_long_one_stops_where_a_sentence_does_and_quotes_what_it_plays():
    long = " ".join(f"This is number {n} of the things we carried over the ice that day." for n in range(1, 7))
    words = spoken("Before that. " + long)
    got = opening_clip.on_its_words(clip(long), words)
    assert got["end"] - got["start"] <= opening_clip.LONGEST_SEC + 0.5
    assert got["text"] == played(got, words) and got["text"].endswith("day.") and long.startswith(got["text"])


@pytest.mark.parametrize("words", [[], spoken("Something else was said here, about the price of a boat and its sails.")])
def test_words_that_are_not_there_mean_no_clip(words):
    assert opening_clip.on_its_words(clip(), words) is None


def test_a_clip_that_quotes_nothing_is_left_alone():
    old = {"from": "track:guest", "start": 5.0, "end": 12.0}
    assert opening_clip.on_its_words(old, spoken(LINE)) == old


@pytest.mark.parametrize("heard, start, end, drops, there", [
    (lambda *_a: spoken(LINE), 0.0, 900.0, [], True),
    (lambda *_a: spoken(LINE), 0.0, 900.0, [{"from": 104.0, "to": 106.0}], False),      # the guest asked for it to come out
    (lambda *_a: spoken(LINE), 110.0, 900.0, [], False),                                # before the episode begins
    (lambda *_a: 1 / 0, 0.0, 900.0, [], False),                                         # the track could not be read
])
def test_the_clip_is_in_the_episode_or_there_is_none(monkeypatch, heard, start, end, drops, there):
    monkeypatch.setattr(opening_clip, "heard", heard)
    assert (opening_clip.place({}, clip(), start, end, drops) is not None) == there


@pytest.fixture()
def cut(monkeypatch, tmp_path):
    """``auto_edit.build`` on a made-up interview: the edit it stores."""
    import auto_edit
    tracks = {"processed": {"guest": "https://x/g.wav", "mira": "https://x/m.wav"}, "alignment": {}}
    ctx = {"run": {"id": "r1", "duration_sec": 900, "grok_session_log": {"tracks": tracks}},
           "interview": {"id": "i1"}, "app": {"name": "Ada Boatwright", "show": "nerra_voices"},
           "package": {"transcript_raw": "[00:30] Mira: What happened to the goats?\n[01:40] Guest: " + LINE}}
    decided = {"start_sec": 30, "end_sec": 100, "end_why": "", "drop": [], "intro": "That's Ada, who kept goats.",
               "outro": "Goodbye.", "cold_open": {"from_sec": 100, "to_sec": 108, "quote": PICKED, "lead": "Ada kept goats."}}
    stored = []
    for name, value in {"_context": lambda _run: ctx, "plan": lambda _ctx: decided, "_interruptions": lambda *_a: [],
                        "recorded_on": lambda *_a: dt.date(2026, 12, 27), "_remember": lambda *_a: None,
                        "sb_select": lambda *_a: [], "sb_insert": lambda _table, row: stored.append(row),
                        "NARRATION_DIR": tmp_path / "narration", "EDL_DIR": tmp_path / "edl"}.items():
        monkeypatch.setattr(auto_edit, name, value)

    def run(words):
        monkeypatch.setattr(opening_clip, "heard", lambda *_a: words)
        auto_edit.build("r1")
        return stored.pop()
    return run


def test_the_automatic_edit_opens_on_the_words(cut):
    words = spoken(LINE)
    row = cut(words)
    lead, _gap, first = row["edl"]["cuts"][:3]
    assert lead == {"from": "narration:lead"} and played(first, words) == PICKED
    assert json.loads(json.dumps(row))["narration"]["segments"][0]["text"] == "Ada kept goats."


def test_without_them_it_opens_on_her_introduction_and_says_so(cut):
    row = cut(spoken("Something else entirely was said."))
    assert [c.get("from") for c in row["edl"]["cuts"]][0] == "narration:intro"
    assert [s["id"] for s in row["narration"]["segments"]] == ["intro", "outro"]
    assert row["narration"]["segments"][0]["text"] == "My guest is Ada, who kept goats."        # "That's Ada" points at a clip
    assert "No opening clip" in row["rationale"]


def test_every_stored_edit_can_be_checked_and_the_log_gets_seconds(monkeypatch, capsys):
    """``word_times.py <run id> --clip``: edits cut before today have the old times."""
    import common
    import word_times
    kept = []
    run = {"id": "r1", "grok_session_log": {"tracks": {"processed": {"guest": "https://x/g.wav"}}}}
    edits = [{"edl": {"cuts": [{"from": "narration:lead"}, clip(), {"from": "mix:clean", "start": 1, "end": 2}]}},
             {"edl": {"cuts": [{"from": "narration:intro"}]}}]
    monkeypatch.setattr(common, "sb_select", lambda table, _q: edits if table == "episode_edits" else [run])
    monkeypatch.setattr(common, "sb_insert", lambda _table, row: kept.append(json.loads(row["notes"])))
    monkeypatch.setattr(opening_clip, "heard", lambda *_a: spoken(LINE))
    assert word_times.main(["r1", "--clip"]) == 0
    out = capsys.readouterr().out
    assert out.count("opening clip: 99.9-108.0 -> ") == 1 and "river" not in out
    (one,), = [note["clips"] for note in kept]
    assert one["now"]["text"] == PICKED and one["now"]["start"] > one["was"]["start"]
