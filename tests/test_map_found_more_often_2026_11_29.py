"""The hook Short finds the episode's map more often (Nov 29 2026).

Review: docs/reviews/show_content_for_video_2026_11_29.md. 25 of the latest
100 English openings on ten video shows carried a map the detector missed
("... come after", "... are next", "Up next", "Still ahead", a 38-51 word
Omni View map, a map spoken after Modern Investing's disclaimer), so their
hook Shorts read a list of other stories before their own. The wider cues
count only for the line right after the identity line; the chapter code
keeps its own narrower test.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _opening(after_identity: str, *, extra: str = "") -> str:
    lines = ["Tesla lifted the base Model Y range twenty-seven miles.",
             "This is Tesla Shorts Time, episode six hundred seventy-two."]
    if extra:
        lines.append(extra)
    lines += [after_identity,
              "Tesla, Electrek reports, opened rides in Dallas on Monday.",
              "The service covers the downtown core and the airport."]
    return "\n\n".join(lines)


class TestTheOpeningCues:
    @pytest.mark.parametrize("line", [
        "Dallas robotaxi geography, Optimus factory foundations, and First "
        "Principles on cells come after.",
        "Orbital debris tracking, a Cosmic Deep Dive on unseen fragments, and "
        "titanium oxide around a young star are next.",
        "Up next are a Deep Dive on language models and math, Cool Stuff on a "
        "Chat G P T app change, and Quick Bits.",
        "Still ahead, a Deep Dive on an A I that checks its own code, Cool "
        "Stuff and Try This, and Quick Bits.",
        "Why a model can sound brilliant on one subject, what chatbots say you "
        "should never share, and Quick Bits are the later stops.",
    ])
    def test_a_map_right_after_the_identity_line(self, line):
        from engine.short_furniture import map_line_range

        assert map_line_range(_opening(line)) == (2, 3)

    def test_the_wider_cues_are_for_the_opening_only(self):
        from engine.short_furniture import is_map_line

        line = ("Dallas robotaxi geography, Optimus factory foundations, and "
                "First Principles on cells come after.")
        assert is_map_line(line, opening=True)
        assert not is_map_line(line)

    def test_the_chapter_test_is_unchanged(self):
        from engine.chapters import _MAP_CUE_RE

        assert not _MAP_CUE_RE.search("Quick Bits are the later stops.")
        assert not _MAP_CUE_RE.search("Still ahead, a Deep Dive.")

    def test_a_long_omni_view_map(self):
        from engine.short_furniture import map_line_range

        line = ("After this, arrests in Germany over an alleged synagogue plot, "
                "strikes in Gaza, and a refinery fire in Bangkok, then the India "
                "tariff argument, seabirds used as scouts, Sudan's farms, and a "
                "look at why a Russian ship hit far from the front may already "
                "have been stuck.")
        assert 45 < len(line.split()) <= 60
        assert map_line_range(_opening(line)) == (2, 3)

    def test_a_map_after_the_disclaimer(self):
        from engine.short_furniture import map_line_range

        disclaimer = ("Quick reminder — everything we discuss here is for "
                      "education and entertainment. I'm not a licensed financial "
                      "advisor and this isn't financial advice.")
        line = ("We'll take the close, then a two-column method for political "
                "risk, then the Practice Investment of the Day.")
        assert map_line_range(_opening(line, extra=disclaimer)) == (3, 4)

    def test_a_story_is_never_a_map(self):
        from engine.short_furniture import map_line_range

        story = ("Tesla, Bloomberg reports, filed with Germany's antitrust "
                 "authority to buy EMAG, and the next stop is Fremont.")
        assert map_line_range(_opening(story)) is None


class TestOnTheCommittedScripts:
    def test_no_map_before_maps_existed_or_on_the_narrative_shows(self):
        """Oct 1-19 scripts (written before maps) and the narrative shows'
        scripts since Nov 13 (no map by design): measured 0 of 413."""
        from engine.short_furniture import map_line_range
        from engine.utils import strip_speech_tags

        checked = 0
        for tts in (ROOT / "digests").glob("*/*_2026*_tts.txt"):
            m = re.search(r"_(\d{8})_tts\.txt$", tts.name)
            if not m:
                continue
            date = m.group(1)
            narrative = tts.parent.name in ("first_principles", "unintended_consequences")
            if not ("20261001" <= date < "20261020" or (narrative and date >= "20261113")):
                continue
            checked += 1
            script = strip_speech_tags(tts.read_text(encoding="utf-8"))
            assert map_line_range(script) is None, tts.name
        assert checked > 100
