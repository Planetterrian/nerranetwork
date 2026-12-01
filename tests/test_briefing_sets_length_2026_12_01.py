"""Dec 1 2026 script-quality pass: the briefing sets the length.

Four news podcast prompts still demanded a fixed word count after the
Nov 29 natural-length pass lowered their digest floors, so the script stage
stretched a shorter digest back out (Tesla Ep681: a 1,135-word digest became
a 1,563-word script) and the daily audit's REPETITIVE flag followed: MIT 16
of 18 audits Nov 14-Dec 1, Planetterrian 15, Tesla 13. Modern Investing also
ran its digest retry on 13 of 14 episodes against a 1,500-word floor.

Each prompt now carries ONE length rule: the briefing sets the length under
a ceiling, and a sentence that restates is never written. No word floor, no
sentence quota, no "if you finish early, add more" instruction. The skip
floors (60% of ``min_podcast_words``) are unchanged.
"""
from pathlib import Path
import re

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "shows" / "prompts"

CEILINGS = {
    "tesla_podcast.txt": "1,900",
    "spacex_podcast.txt": "1,700",
    "modern_investing_podcast.txt": "2,200",
    "planetterrian_podcast.txt": "2,100",
}

#: Shapes that demand a length floor from the script stage.
FLOOR_SHAPES = [
    r"must be at least [\d,]+ words",
    r"at least [\d,]+ words",
    r"This is the ONE length target",
    r"\(\d,\d{3}[–-]\d,\d{3} words\)",
    r"\d+[–-]\d+ minute episode: [\d,]+",
    r"Total: \d+-\d+\+? sentences",
    r"If you find yourself finishing early",
    r"If you finish early",
    r"length lever",
    r"longer on thin-news days",
]


@pytest.mark.parametrize("name", sorted(CEILINGS))
def test_one_rule_a_ceiling_no_floor(name):
    text = (PROMPTS / name).read_text(encoding="utf-8")
    assert "SETS THE LENGTH" in text
    assert f"past {CEILINGS[name]} spoken words" in text
    for shape in FLOOR_SHAPES:
        assert not re.search(shape, text), (name, shape)


def test_mit_has_no_quoted_specimens_left():
    pod = (PROMPTS / "modern_investing_podcast.txt").read_text(encoding="utf-8")
    sysp = (PROMPTS / "modern_investing_system.txt").read_text(encoding="utf-8")
    # The jobs-report example block, the loss line, the "learning from"
    # frame (7/30 scripts), the "make it memorable" close (the one-word
    # recap aired 13/14) and the system prompt's three specimens.
    for gone in ("two hundred and fifty-three thousand", "here's what I'd adjust",
                 "is learning from [pattern]", "make it memorable",
                 "Here's how I'd think about it", "I've got my eye on",
                 "Occasionally reference your own investing journey"):
        assert gone not in pod + sysp, gone
    assert "Never a first-person story about the host's own trades" in sysp


def test_mit_digest_floor_is_the_first_draft_median():
    cfg = yaml.safe_load((ROOT / "shows" / "modern_investing.yaml").read_text(encoding="utf-8"))
    assert cfg["llm"]["min_digest_words"] == 1100
    # The skip floor is not moved by this pass.
    assert cfg["llm"]["min_podcast_words"] == 1800


def test_planetterrian_example_line_is_gone():
    text = (PROMPTS / "planetterrian_podcast.txt").read_text(encoding="utf-8")
    assert "ETH Zurich" not in text
    assert "A story's last sentence is its last new fact" in text


def test_spacex_deep_dive_is_never_the_hook_story():
    """6 of 14 SpaceX episodes to Dec 1 opened on the Engineering Deep
    Dive's subject, so the lead got one sentence up top and its substance
    at minute six (Ep179: stacking time)."""
    text = (PROMPTS / "spacex_digest.txt").read_text(encoding="utf-8")
    assert "never the story the HOOK and the first Top News item tell" in text
    assert "Top News when it is the HOOK's story" in text
    assert "(Top News OR Engineering Deep Dive OR AI & Compute" not in text


def test_fpd_tools_are_not_recited():
    """The system prompt's definitions aired near verbatim in 7 of 14
    First Principles episodes to Dec 1 ("A ratio near one means ...",
    "It is not a verdict on the people who ...")."""
    sysp = (PROMPTS / "first_principles_system.txt").read_text(encoding="utf-8")
    pod = (PROMPTS / "first_principles_podcast.txt").read_text(encoding="utf-8")
    for gone in ("A ratio near one means", "A large ratio means", "never a verdict on the people"):
        assert gone not in sysp + pod, gone
    assert "HOW THE TOOLS ARE SAID ON AIR" in sysp


class TestExpansionRetryIsBounded:
    """Dec 1 2026: an FPD rehearsal's 898-word draft came back from the
    expansion retry at 2,436 words (2.0x the 1,200 target), one figure
    looped six times and the story told twice, and "longer wins" took it."""

    def test_the_fpd_balloon_is_rejected(self):
        from engine.generator import _expansion_rejection
        assert _expansion_rejection(898, 2436, 1200) == "past_target_ceiling"

    def test_a_new_loop_is_rejected(self):
        from engine.generator import _expansion_rejection
        assert _expansion_rejection(
            898, 1100, 1200, orig_critical=0, new_critical=1,
        ) == "new_repetition_loop"

    def test_a_real_expansion_is_taken(self):
        from engine.generator import _expansion_rejection
        # Tesla Aug 2026: 954 -> 1,119 against a 1,400 target.
        assert _expansion_rejection(954, 1119, 1400) == ""
        # FF Nov 2026 retry outputs all landed under the 1,400 target.
        assert _expansion_rejection(900, 1346, 1400) == ""
        # The Dec 1 FPD branch rehearsal: refusing this clean 1.45x
        # expansion skipped the day, so it must be taken.
        assert _expansion_rejection(836, 1734, 1200) == ""

    def test_under_five_percent_is_still_rejected(self):
        from engine.generator import _expansion_rejection
        assert _expansion_rejection(900, 920, 1200) == "under_5pct_gain"

    def test_the_retry_path_uses_it(self):
        src = (ROOT / "engine" / "generator.py").read_text()
        body = src[src.index("Retrying with expansion instructions"):]
        body = body[:body.index("Publication-floor re-roll")]
        assert "_expansion_rejection(" in body
        assert "word_count2 >= int(word_count * 1.05)" not in body
