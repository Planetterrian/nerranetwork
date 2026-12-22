"""A studio press before Mira's opening never takes her turn (Dec 22 2026).

Dennis Ksendzov's room: "Repeat the question" arrived under a second after he
joined, before Mira had said a word. The press took her first turn, the
opening read that line as her hello, so no greeting and no AI disclosure was
ever said, and he left thirty seconds later.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_PATH = ROOT / "voximplant" / "scenarios" / "age_of_ai_interview.js"
SIM = ROOT / "tests" / "fixtures" / "room_sim.js"
STUDIO = (ROOT / "age-of-ai-studio.html").read_text(encoding="utf-8")
NODE = shutil.which("node")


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
