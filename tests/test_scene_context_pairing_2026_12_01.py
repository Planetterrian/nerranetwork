"""Dec 1 2026: each picture's chapter context is the story its brief was
written for. The hook leads the brief list and a repeated brief drops, so
pairing brief i with headline i put every picture's context one story late
(AI Chips Ep71: the CXMT memory picture was keyed on the Israel GPU story).
"""
from __future__ import annotations

import json
from pathlib import Path

import engine.generator as gen
from engine import scene_briefs as sb

_ROOT = Path(__file__).resolve().parents[1]

HEADLINES = [
    "CXMT starts 32 Gb DDR5 memory volume production in Hefei",
    "Neighbors of the proposed TSMC fab site in Arizona speak out",
    "Nvidia adds new cloud checks to China export controls",
]
HOOK = "Nvidia partners plan 200,000 GPUs in Israel by 2030"


def _model(monkeypatch, briefs):
    def fake(prompt, **kw):
        return json.dumps(briefs), {}
    monkeypatch.setattr(gen, "_call_grok", fake)


class TestStoriesOut:
    def test_hook_leads_and_each_brief_keeps_its_story(self, monkeypatch):
        _model(monkeypatch, [
            "Wide view of a data hall in Israel with rows of GPU racks under spotlights",
            "Close-up of DDR5 memory wafers moving through a fab line in blue light",
            "Residents at a fence watching earthmovers at a desert fab site at dusk",
            "Customs officer inspecting crated server boards in a warehouse at night",
        ])
        stories: list = []
        briefs = sb.generate_scene_briefs(HEADLINES, hook=HOOK, stories_out=stories)
        assert len(briefs) == len(stories) == 4
        assert stories[0] == HOOK
        assert stories[1] == HEADLINES[0] and "DDR5" in briefs[1]
        assert stories[3] == HEADLINES[2] and "server boards" in briefs[3]

    def test_a_dropped_repeat_does_not_shift_the_rest(self, monkeypatch):
        same = "Wide view of a data hall with rows of GPU racks under bright spotlights"
        _model(monkeypatch, [
            same, same,
            "Residents at a fence watching earthmovers at a desert fab site at dusk",
            "Customs officer inspecting crated server boards in a warehouse at night",
        ])
        stories: list = []
        briefs = sb.generate_scene_briefs(HEADLINES, hook=HOOK, stories_out=stories)
        assert len(briefs) == len(stories) == 3
        assert stories == [HOOK, HEADLINES[1], HEADLINES[2]]

    def test_fallback_path_is_aligned_too(self, monkeypatch):
        def boom(prompt, **kw):
            raise RuntimeError("down")
        monkeypatch.setattr(gen, "_call_grok", boom)
        stories: list = []
        briefs = sb.generate_scene_briefs(HEADLINES, hook=HOOK, stories_out=stories)
        assert len(briefs) == len(stories)
        for st, b in zip(stories, briefs):
            assert b == sb.deterministic_briefs([st], max_n=1)[0]

    def test_without_stories_out_the_briefs_are_unchanged(self, monkeypatch):
        out = ["Wide view of a data hall in Israel with rows of GPU racks under spotlights",
               "Close-up of DDR5 memory wafers moving through a fab line in blue light"]
        _model(monkeypatch, out)
        assert sb.generate_scene_briefs(HEADLINES[:1], hook=HOOK) == out


class TestRunShowPairsByStory:
    def test_context_reads_the_brief_story_not_the_headline_index(self):
        src = (_ROOT / "run_show.py").read_text(encoding="utf-8")
        assert "stories_out=_brief_stories" in src
        assert "_story = (_brief_stories[_idx]" in src
        assert "_story = (_scene_contexts[_idx]" not in src


class TestOneStoryOneBrief:
    def test_the_hook_and_its_headline_forms_are_one_story(self):
        stories = sb._distinct_stories([
            "Norway’s wealth fund voted no on Musk’s Tesla pay package for the second time.",
            "Norway’s wealth fund voted no on Musk’s Tesla pay package for the second time",
            "Norway’s Wealth Fund Again Votes No to Musk’s Tesla Pay Package",
            "Tesla Files to Buy German Gear-Maker EMAG to Unblock Optimus",
            "Tesla’s New AI5 Chip May Not Reach Cars Until 2028",
        ])
        assert len(stories) == 3
        assert stories[1].startswith("Tesla Files") and stories[2].startswith("Tesla’s New AI5")

    def test_the_show_name_alone_never_merges_two_stories(self):
        heads = ["Tesla opens its first V4 Supercharger in Seoul",
                 "Tesla Cybertruck gets a lower lease price",
                 "Tesla files plans for a robotaxi depot in Austin"]
        assert sb._distinct_stories(heads) == heads
