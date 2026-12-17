"""Dec 17 2026: First Principles Daily and Unintended Consequences tell stories.

Review: docs/reviews/fpd_uc_story_2026_12_17.md. Patrick listened
to the last month of both shows and found them "flat and repetitive and
generally uninteresting when the actual topics are quite interesting". The
thirty episodes of each to Dec 16 read as reference articles: a fact per
sentence, the brief's own wording (up to 76% of a script's eight-word runs),
one question per episode (the closing one), hooks that opened on a pressure
or a hectare count, and on 26 of 60 episodes the research list's bookkeeping
read aloud ("Source 5 records ...", a paragraph on why no ratio could be
computed). These guards keep the fix in place.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "shows" / "prompts"


def _p(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


def _queue(slug: str) -> list:
    return yaml.safe_load(
        (ROOT / "shows" / "topic_queues" / f"{slug}.yaml").read_text(encoding="utf-8")
    )["queue"]


class TestTheHookIsAStoryHook:
    def test_both_briefs_take_the_narrative_hook_shape(self):
        for name in ("first_principles_episode.txt",
                     "unintended_consequences_episode.txt"):
            text = _p(name)
            assert "<<include: _shared/hook_shape_narrative.txt>>" in text, name
            assert "<<include: _shared/hook_shape.txt>>" not in text, name

    def test_the_shape_is_described_never_quoted(self):
        shape = _p("_shared/hook_shape_narrative.txt")
        assert "at most twenty words" in shape
        assert "Never a technical unit" in shape
        # De-seed by shape (CLAUDE.md): no quoted specimen hook.
        assert not re.search(r'"[A-Z][^"]{20,}"', shape)

    def test_the_news_shape_is_untouched(self):
        assert "The SUBJECT comes first" in _p("_shared/hook_shape.txt")


class TestThePromptsAskForAStory:
    def test_briefs_gather_the_story_material(self):
        for name in ("first_principles_episode.txt",
                     "unintended_consequences_episode.txt"):
            text = _p(name)
            assert "THE STORY MATERIAL" in text, name
            assert "never refers to a source by its position in the list" in text, name
            assert "copied exactly" in text, name

    def test_scripts_carry_the_craft_block(self):
        for name in ("first_principles_podcast.txt",
                     "unintended_consequences_podcast.txt"):
            text = _p(name)
            assert "WHY ANYONE LISTENS" in text, name
            assert "RETELL, NEVER RECITE" in text, name
            assert "SOURCES ON AIR" in text, name
            # A comparison explains; it never carries a fact of its own.
            assert "never adds a figure" in text or "never add a figure" in text \
                or "it never adds a figure" in text, name

    def test_the_craft_block_keeps_one_telling_per_fact(self):
        for name in ("first_principles_podcast.txt",
                     "unintended_consequences_podcast.txt"):
            text = _p(name)
            assert "ONE TELLING PER FACT" in text or "SAY EACH FACT EXACTLY ONCE" in text

    def test_fpd_leaves_the_tools_out_when_the_sources_cannot_build_them(self):
        brief = _p("first_principles_episode.txt")
        assert "leaves the magic wand number and the First Principles Ratio OUT" in brief
        assert "say that in one sentence and reason about where the gap sits" not in brief
        script = _p("first_principles_podcast.txt")
        assert "never says a figure is missing" in script

    def test_fpd_opportunity_is_not_always_the_rules(self):
        assert "they are not the default answer" in _p("first_principles_episode.txt")


class TestResearchFindsTheStory:
    def test_both_shows_ask_for_sources_that_tell_it_through_people(self):
        from engine.config import load_config
        for slug in ("first_principles", "unintended_consequences"):
            cfg = load_config(ROOT / "shows" / f"{slug}.yaml")
            assert "through the people" in cfg.narrative_research_focus, slug
        fpd = load_config(ROOT / "shows" / "first_principles.yaml")
        assert "PRICES of the raw inputs" in fpd.narrative_research_focus


class TestSourceBookkeepingIsNotSaidOnAir:
    def test_a_lack_sentence_goes(self):
        from engine.narrative_meta import strip_source_bookkeeping
        text = ("Patrick: The copper boiler weighed two tons. The research sources "
                "supplied for this episode contain no figures for the raw steel, so "
                "no magic-wand floor can be calculated from them. Fulton bought the "
                "engine from Boulton and Watt.")
        out, n = strip_source_bookkeeping(text)
        assert n == 1
        assert "research sources" not in out
        assert out.startswith("Patrick: The copper boiler weighed two tons.")
        assert "Fulton bought the engine" in out

    def test_a_numbered_source_is_renamed_and_its_fact_kept(self):
        from engine.narrative_meta import strip_source_bookkeeping
        out, n = strip_source_bookkeeping(
            "Patrick: Source 5 records that the batch kiln burned more coal.")
        assert n == 1
        assert out == "Patrick: One account records that the batch kiln burned more coal."

    def test_i_will_not_invent_goes(self):
        from engine.narrative_meta import strip_source_bookkeeping
        out, n = strip_source_bookkeeping(
            "Patrick: The floor is not in the record. I will not invent one.")
        assert n == 1 and "invent" not in out

    def test_a_named_attribution_and_honest_history_stay(self):
        from engine.narrative_meta import strip_source_bookkeeping
        text = ("Patrick: Bureau of Mines engineers recorded the reagent use. "
                "Contemporary documentation is thin, and the version that has come "
                "down to us may be tidier than the truth. A power source sat in the "
                "basement.")
        out, n = strip_source_bookkeeping(text)
        assert n == 0 and out == text

    def test_an_emptied_paragraph_is_dropped(self):
        from engine.narrative_meta import strip_source_bookkeeping
        text = ("Patrick: First line.\n\nPatrick: The sources do not carry those "
                "prices.\n\nPatrick: Last line.")
        out, n = strip_source_bookkeeping(text)
        assert n == 1 and "sources" not in out and "Last line." in out

    def test_run_show_applies_it_to_narrative_shows_only(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        i = src.index("strip_source_bookkeeping(podcast_script)")
        assert 'getattr(config, "narrative_mode", False)' in src[i - 400:i]
        assert 'metrics.record("script_source_bookkeeping_removed"' in src


class TestTheQueuesHoldStories:
    #: Dec 17 2026: a pending FPD topic that is a gadget teardown or an
    #: encyclopedia entry for a machine tool has no one in it to follow.
    TEARDOWN = re.compile(
        r"\b(earbuds|power banks?|e-readers?|fitness trackers?|game consoles?|"
        r"smartphone screens?|electric scooters?|agricultural drones?)\b", re.I)
    ENCYCLOPEDIA = re.compile(
        r"^The (Lathe|Milling Machine|Drop Forge|Ball Bearing|Arc Welder|"
        r"Hydraulic Press|Conveyor Belt|Cash Register|Plywood|Reinforced Concrete|"
        r"Vacuum Tube|Phonograph|Suspension Bridge|Electric Motor)\b")

    def test_no_pending_fpd_topic_is_a_teardown_or_an_encyclopedia_entry(self):
        for e in _queue("first_principles"):
            if e.get("produced"):
                continue
            assert not self.TEARDOWN.search(e["title"]), e["title"]
            assert not self.ENCYCLOPEDIA.search(e["title"]), e["title"]

    def test_the_hand_written_topics_lead_with_people(self):
        fpd = {e["id"]: e for e in _queue("first_principles")}
        uc = {e["id"]: e for e in _queue("unintended_consequences")}
        for qid, name in (("maudslay-block-mills", "Henry Maudslay"),
                          ("ikea-flat-pack", "Gillis Lundgren"),
                          ("liberty-ships-kaiser", "Henry J. Kaiser"),
                          ("tata-nano", "Ratan Tata")):
            if qid in fpd and not fpd[qid].get("produced"):
                assert name in fpd[qid]["brief"], qid
        for qid, name in (("the-daycare-late-fine", "Uri Gneezy"),
                          ("washington-dc-lead-water", "Marc Edwards"),
                          ("bangladesh-tube-wells-arsenic", "Allan Smith")):
            if qid in uc and not uc[qid].get("produced"):
                assert name in uc[qid]["brief"], qid

    def test_a_premise_the_record_contradicts_is_gone(self):
        # Cyclamate was banned in the US in 1969, so a 1977 "cyclamate
        # rebound" after the saccharin labels cannot have happened.
        for e in _queue("unintended_consequences"):
            if not e.get("produced"):
                assert "cyclamate" not in e["title"].lower(), e["title"]
