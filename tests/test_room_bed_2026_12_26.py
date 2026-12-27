"""A faint room under an edit whose guest arrived with none (Dec 26 2026)."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipelines" / "voices"))

import assemble_edit as ae  # noqa: E402
import audio_metrics as am  # noqa: E402

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


def test_without_it_the_master_is_the_one_it_was():
    plain = ae._master_cmd([Path("a.wav"), Path("b.wav")], Path("e.mp3"))
    assert plain[plain.index("-filter_complex") + 1] == f"[0:a][1:a]concat=n=2:v=0:a=1,{ae.LOUDNESS}[out]"
    src = (ROOT / "pipelines" / "voices" / "assemble_edit.py").read_text(encoding="utf-8")
    assert '_master_cmd(pieces, episode, spec.get("room_bed_db"))' in src
    # Asked for by hand, in one cut list: the automatic edit never sets it.
    assert "room_bed_db" not in (ROOT / "pipelines" / "voices" / "auto_edit.py").read_text(encoding="utf-8")


def test_the_level_is_kept_inside_what_a_room_measures():
    def gain(level):
        cmd = ae._master_cmd([Path("a.wav")], Path("e.mp3"), level)
        return float(re.search(r"volume=(-?[\d.]+)dB\[bed\]", cmd[cmd.index("-filter_complex") + 1]).group(1))
    assert gain(-64) == -46.0
    assert gain(-20) == ae.ROOM_BED_LIMITS[1] - ae.ROOM_BED_RAW_DB and gain(-120) == ae.ROOM_BED_LIMITS[0] - ae.ROOM_BED_RAW_DB


def _measure(path: Path, what: str, start: float | None = None, length: float | None = None) -> float:
    cmd = ["ffmpeg", "-hide_banner"] + ([] if start is None else ["-ss", str(start), "-t", str(length)]) + [
        "-i", str(path), "-af", "ebur128" if what == "I" else "astats=measure_perchannel=none", "-f", "null", "-"]
    text = subprocess.run(cmd, capture_output=True, text=True).stderr
    pattern = r"I:\s+(-?[\d.]+) LUFS" if what == "I" else r"RMS level dB:\s+(-?[\d.]+|-inf)"
    return float(re.findall(pattern, text)[-1])


@needs_ffmpeg
def test_the_nothing_between_the_words_is_gone_and_the_voice_is_as_loud(tmp_path):
    talk = tmp_path / "talk.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-t", "12", "-i",
                    "sine=f=220:r=48000,volume='if(lt(mod(t,2),1.2),0.5,0)':eval=frame",
                    "-ac", "1", "-c:a", "pcm_s16le", str(talk)], check=True)
    made = {}
    for name, bed in (("without", None), ("with", -64)):
        out = tmp_path / f"{name}.mp3"
        subprocess.run(ae._master_cmd([talk], out, bed), check=True)
        made[name] = out
    assert am.digital_zero_sec_of(made["without"]) > 3 and am.digital_zero_sec_of(made["with"]) < 0.1
    assert abs(_measure(made["with"], "I") - _measure(made["without"], "I")) < 0.3
    assert abs(ae._duration(made["with"]) - ae._duration(made["without"])) < 0.1
    # Between two bursts there is only the room, where it was asked to be.
    assert -67 < _measure(made["with"], "RMS", 3.4, 0.4) < -61
