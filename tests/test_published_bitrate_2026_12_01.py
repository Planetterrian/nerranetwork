"""Dec 1 2026: a run_show episode publishes at 128 kbps.

The operator chose 128 kbps after the blind A/B (Actions "Bitrate A/B",
Tesla Ep682 and Top World Ep070). Episodes had shipped at ``-q:a 0`` VBR,
a measured 175-190 kbps on the music shows and 140-150 on the voice-only
ones; 128 kbps CBR makes each download about a third smaller.

What binds:

* ``engine.audio.PUBLISHED_MP3_ENCODE_ARGS`` is the ONE owner of the
  published episode's encode, and the three builders whose MP3 is the
  published file use it (the final mix, the voice-only master, the debut
  song append);
* joins of audio that was already published (Nerra Daily, Nerra Personal,
  the back-catalogue re-master) keep ``JOIN_MP3_ENCODE_ARGS``, so a
  128 kbps segment is never encoded at 128 a second time;
* intermediates stay above it, so the published encode is the only step
  at 128.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from engine import audio

ROOT = Path(__file__).resolve().parent.parent


def test_the_published_encode_is_128_kbps_cbr():
    assert audio.PUBLISHED_MP3_ENCODE_ARGS == ["-c:a", "libmp3lame", "-b:a", "128k"]


@pytest.mark.parametrize("cmd", [
    audio._final_mix_cmd("/v.wav", "/m.mp3", "/out.mp3"),
    audio._append_song_cmd("/ep.mp3", "/song.mp3", "/out.mp3"),
])
def test_the_published_builders_end_on_it(cmd):
    n = len(audio.PUBLISHED_MP3_ENCODE_ARGS)
    assert cmd[-1 - n:-1] == audio.PUBLISHED_MP3_ENCODE_ARGS
    assert "-q:a" not in cmd


def test_joins_of_published_audio_keep_the_master_setting():
    from engine.daily_edition import EDITION_ENCODE_ARGS
    assert audio.JOIN_MP3_ENCODE_ARGS == ["-c:a", "libmp3lame", "-q:a", "0"]
    assert EDITION_ENCODE_ARGS[-len(audio.JOIN_MP3_ENCODE_ARGS):] == audio.JOIN_MP3_ENCODE_ARGS


def test_intermediates_stay_above_the_published_rate():
    assert audio._ENCODE_ARGS[audio._ENCODE_ARGS.index("-b:a") + 1] == "192k"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_the_voice_only_master_writes_a_128_kbps_file(tmp_path):
    src = tmp_path / "voice.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "sine=frequency=220:duration=4", "-ar", "48000", "-ac", "1",
                    str(src)], check=True)
    out = audio.master_voice_track(src, tmp_path / "ep.mp3", denoise=False)
    probe = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
         "stream=bit_rate,codec_name", "-of", "json", str(out)],
        check=True, capture_output=True, text=True).stdout)["streams"][0]
    assert probe["codec_name"] == "mp3"
    assert int(probe["bit_rate"]) == 128000
