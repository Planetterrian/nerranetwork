"""Dec 21 2026: the script's length is the briefing's facts (repetition-length-anchor-2026-12-21).

The shows the daily audit flagged REPETITIVE most often were the ones whose
podcast prompt named a running time or word range larger than the briefing
holds; the model reached it by saying the last sentence again in new words.
The length sentence now says what Fascinating Frontiers' says, and no
section carries a minutes budget. Planetterrian was rehearsed and left
out: on a 796-word digest its script came to 600 words and the episode
skipped under its hard floor.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = ROOT / "shows" / "prompts"

SHOWS = {
    "spacex_podcast.txt": "briefing",
    "modern_investing_podcast.txt": "briefing",
    "mab_podcast.txt": "briefing",
}

#: A running time or word range stated as what a day "runs".
LENGTH_ANCHORS = [
    r"runs (?:about )?\w+ to \w+ minutes",
    r"one and a fifth times",
    r"— [\d.]+-[\d.]+ minutes\]",
    r"\(about [\d,]+[–-][\d,]+ words\)",
]


@pytest.mark.parametrize("name", sorted(SHOWS))
def test_length_is_the_briefings_facts(name):
    text = (PROMPTS / name).read_text(encoding="utf-8")
    word = SHOWS[name]
    assert f"its length is the {word}'s facts" in text.lower()
    assert f"Every fact the {word} gives is told once".lower() in text.lower()
    for shape in LENGTH_ANCHORS:
        assert not re.search(shape, text), (name, shape)


def test_spacex_skip_floor_is_pinned_under_its_digest():
    cfg = yaml.safe_load((ROOT / "shows" / "spacex.yaml").read_text(encoding="utf-8"))
    llm = cfg["llm"]
    assert llm["min_podcast_words"] == 1300
    assert llm["min_podcast_publish_words"] == 600
