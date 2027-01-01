"""Dec 8 2026: one telling per fact on the four shows the audit flagged most.

Review: docs/reviews/script_repetition_2026_12_08.md. Register
``script-repetition-2026-12-08``.

The daily audit flagged Planetterrian Repetitive on 12 of its last 13 reviews,
Omni View on 10 of 13, Unintended Consequences and Fascinating Frontiers on 8
of 13. Reading the fifteen episodes of each found a different cause on each:

* Planetterrian / FF: the SCRIPT told stories twice (a recap paragraph after
  the facts, the writer's sentence and then the digest's, the whole item a
  second time), read the digest's sign-off as a roll-call, and the deep dive
  took a story the list had told on 12 of 15 days.
* Omni View: the DIGEST template's slots had nothing new to hold, so the
  sides, the limits, the questions and the spoken Go deeper re-read the
  story's facts.
* UC: the brief stated its verdict in four segments by rule, sentence quotas
  outran thin sources, and the narrative digest expansion asked for the
  arithmetic "number by number".

Every rule is a SHAPE, never a quotable line (CLAUDE.md, de-seed by shape).
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _prompt(name: str) -> str:
    return (ROOT / "shows" / "prompts" / name).read_text(encoding="utf-8")


# Phrases the recap paragraphs actually aired with (Planetterrian Ep255-267).
# They are described in the prompts by shape; a prompt that QUOTES one would
# seed it (the de-seed rule), so none may appear in any prompt.
AIRED_RECAP_OPENERS = (
    "Put simply:",
    "The sequence is direct",
    "The call is specific",
    "That is the full set of numbers",
    "The contrast is geographic",
)


class TestNoPromptSeedsTheRecapShapes:
    def test_no_prompt_quotes_an_aired_recap_opener(self):
        hits = []
        for path in sorted((ROOT / "shows" / "prompts").rglob("*.txt")):
            text = path.read_text(encoding="utf-8")
            hits += [f"{path.name}: {p}" for p in AIRED_RECAP_OPENERS if p in text]
        assert not hits, hits


class TestPlanetterrianAndFrontiersTellEachFactOnce:
    @pytest.mark.parametrize("name", ["planetterrian_podcast.txt",
                                      "fascinating_frontiers_podcast.txt"])
    def test_the_three_recap_shapes_are_banned(self, name):
        # Jan 1 2027 (non-flagship review): the three shapes were written by a
        # script that told the digest again, and stayed after this rule (the
        # audit: Repetitive on 10 of Planetterrian's next 14 episodes). Both
        # shows now READ stories finished before the script
        # (tests/test_non_flagship_review_2027_01_01.py), and the rule is the
        # reader's: what has been heard is not said again.
        text = _prompt(name)
        assert "<<include: _shared/finished_stories.txt>>" in text
        assert "ONE TELLING PER FACT, INSIDE A STORY TOO" not in text
        shared = _prompt("_shared/finished_stories.txt")
        assert "What the listener has already heard is not said again." in shared
        assert "A finished sentence is never rewritten" in shared

    @pytest.mark.parametrize("name", ["planetterrian_podcast.txt",
                                      "fascinating_frontiers_podcast.txt"])
    def test_no_roll_call_before_the_closing(self, name):
        text = _prompt(name)
        # Jan 1 2027: the sign-off never reaches the script now
        # (engine/reading_copy.py leaves it out of the copy).
        assert "no roll-call of subjects" in text

    @pytest.mark.parametrize("name", ["planetterrian_podcast.txt",
                                      "fascinating_frontiers_podcast.txt"])
    def test_the_teaser_never_re_reads_a_story_next_step(self, name):
        assert "It names only a step no story has already spoken" in _prompt(name)

    def test_frontiers_teaser_is_no_longer_mandatory(self):
        text = _prompt("fascinating_frontiers_podcast.txt")
        assert "The teaser is never optional" not in text
        assert "still closes the news" not in text

    @pytest.mark.parametrize("name", ["planetterrian_digest.txt",
                                      "fascinating_frontiers_digest.txt"])
    def test_the_sign_off_never_lists_the_stories(self, name):
        text = _prompt(name)
        assert "It never lists or sums up the stories above." in text
        assert "Keep it punchy" not in text

    def test_planetterrian_deep_dive_is_chosen_first_from_an_unused_article(self):
        text = _prompt("planetterrian_digest.txt")
        assert "ONE TELLING PER STORY, CHOSEN FIRST" in text
        assert "no item, Also Today line or Spotlight above uses" in text
        assert "preferably ONE article" not in text
        assert "may be sparked by today's coverage" not in text
        # The 6-8 sentence framework fought the 450-550 word section.
        assert "Write 6-8 sentences" not in text

    def test_frontiers_deep_dive_is_never_sparked_by_a_listed_story(self):
        assert "may be sparked by today's coverage" not in _prompt(
            "fascinating_frontiers_digest.txt")


class TestTheOutlineIsAFactPlan:
    def test_legacy_outline_is_byte_identical(self):
        from engine.generator import build_podcast_outline_prompt
        text = build_podcast_outline_prompt("DIGEST BODY", "legacy")
        assert text == (
            "Read the digest below and produce a concise story-by-story outline "
            "for a podcast episode.  For each story include:\n"
            "1. Story title (one line)\n"
            "2. Key points to cover (2-3 bullets)\n"
            "3. Suggested angle (business, technology, science, human interest, etc.)\n"
            "4. Transition idea to the next story\n\n"
            "Order stories from most to least important.  Include any special "
            "segments (Spotlight, Counterpoint, First Principles, etc.) if present "
            "in the digest.\n\nDIGEST:\nDIGEST BODY"
        )

    def test_facts_outline_has_one_owner_per_fact_and_no_angle(self):
        from engine.generator import build_podcast_outline_prompt
        text = build_podcast_outline_prompt("DIGEST BODY", "facts")
        assert "exactly ONE story or section" in text
        assert "'nothing new'" in text
        assert "Suggested angle" not in text
        assert "Transition idea" not in text
        assert text.endswith("DIGEST:\nDIGEST BODY")

    def test_unknown_style_reads_as_legacy(self):
        from engine.generator import build_podcast_outline_prompt
        assert build_podcast_outline_prompt("D", "bogus") == build_podcast_outline_prompt("D", "legacy")

    def test_default_is_legacy_and_the_three_shows_opt_in(self):
        from engine.config import load_config
        assert load_config(ROOT / "shows" / "tesla.yaml").llm.podcast_outline == "legacy"
        for slug in ("planetterrian", "fascinating_frontiers", "unintended_consequences"):
            cfg = load_config(ROOT / "shows" / f"{slug}.yaml")
            assert cfg.llm.podcast_outline == "facts", slug
        assert load_config(ROOT / "shows" / "unintended_consequences.yaml").llm.podcast_chain is True
        # Jan 1 2027: the two science shows read finished stories, in one call
        # without an outline; the setting stays for a day the copy cannot be built.
        for slug in ("planetterrian", "fascinating_frontiers"):
            assert load_config(ROOT / "shows" / f"{slug}.yaml").llm.podcast_chain is False, slug

    def test_the_fact_plan_is_generated_on_the_facts_style(self, monkeypatch, tmp_path):
        import engine.generator as gen
        seen = {}

        def fake_call(prompt, **kw):
            if "FACT PLAN" in prompt and "produce the episode's FACT PLAN" in prompt:
                return "1. Story A\n- fact", {"finish_reason": "stop"}
            seen["prompt"] = prompt
            return "Patrick: hello.", {"finish_reason": "stop"}

        monkeypatch.setattr(gen, "_call_grok", fake_call)
        llm = SimpleNamespace(model="grok-4.3", podcast_outline="facts",
                              digest_temperature=0.3)
        cfg = SimpleNamespace(llm=llm, name="Test", slug="test")
        monkeypatch.setattr(gen, "_show_cache_key", lambda c: None)
        monkeypatch.setattr(gen, "_llm_reasoning_effort", lambda c: None)
        out = gen._generate_podcast_outline("DIGEST", cfg)
        assert out.startswith("1. Story A")
        assert gen._outline_style(cfg) == "facts"


class TestOmniViewSlotsHoldOnlyWhatIsNew:
    PODCAST = _prompt("omni_view_podcast.txt")
    DIGEST = _prompt("omni_view_digest.txt")

    def test_go_deeper_is_never_spoken(self):
        assert "[Go deeper" not in self.PODCAST
        assert "the go-deeper sentence" not in self.PODCAST
        assert "Go deeper line, its Read more links and its Media-literacy note are for readers and are never spoken" in self.PODCAST
        assert "ONE line for readers (never spoken)" in self.DIGEST

    def test_a_side_argues_it_does_not_re_report(self):
        for text in (self.PODCAST, self.DIGEST):
            assert "A SIDE ARGUES, IT DOES NOT RE-REPORT" in text
        assert "lead with the empirical ground both sides accept" not in self.PODCAST
        assert "the empirical ground first" not in self.DIGEST

    def test_a_question_never_re_cites_the_story(self):
        for text in (self.PODCAST, self.DIGEST):
            assert "does not re-cite a number, a date or a deadline the story already gave" in text
        # The quoted specimen question is gone (de-seed by shape).
        assert "watch whether the treaty text is published by Friday" not in self.PODCAST

    def test_the_system_prompt_no_longer_asks_for_a_shared_ground_opener(self):
        system = _prompt("omni_view_system.txt")
        assert "clarify the factual ground before presenting interpretations" not in system


class TestUnintendedConsequencesStatesItsVerdictOnce:
    EPISODE = _prompt("unintended_consequences_episode.txt")
    PODCAST = _prompt("unintended_consequences_podcast.txt")

    def test_the_cold_open_is_the_one_verdict(self):
        assert "This is the ONE place the episode states its verdict" in self.EPISODE
        assert "never closes on a sentence that states the verdict again" in self.EPISODE
        assert "This turn is the one place the episode states its verdict" in self.PODCAST

    def test_the_hook_figure_is_not_said_three_times(self):
        assert "with the figure the hook carries" not in self.EPISODE
        assert "with the brief's own figure" not in self.PODCAST
        assert "Every number in the HOOK is traced ONCE in the body" in self.EPISODE

    def test_sentence_counts_are_ceilings(self):
        # Segments 2-5 were quotas (7-9, 14-18) that thin sources filled
        # with restatement; the cold open and the lesson keep their ranges.
        assert "7–9 sentences" not in self.EPISODE
        assert "14–18 sentences" not in self.EPISODE
        assert self.EPISODE.count("as many as the sources give facts") >= 4

    def test_the_reasoning_is_given_once(self):
        assert "Their reasoning is given ONCE" in self.EPISODE
        assert "what the planners believed, expected or calculated is said one time" in self.PODCAST

    def test_the_lesson_never_explains_the_mechanism_again(self):
        assert "Each principle names THIS case's mechanism" not in self.EPISODE
        assert "is never explained again" in self.EPISODE


class TestNarrativeDigestExpansionSaysEachFactOnce:
    def test_narrative_branch(self):
        from engine.generator import _build_digest_expansion_retry_prompt
        text = _build_digest_expansion_retry_prompt(700, 900, "BRIEF", narrative=True)
        assert "SAY EACH FACT ONCE" in text
        assert "number by number" not in text
        assert "but what about" not in text
        assert "Keep the exact same structure, segment markers, and HOOK line" in text


class TestRepetitiveShareIsALiveMetric:
    def test_share_per_show_is_null_under_the_floor(self, tmp_path):
        import datetime as dt
        import json
        import sys
        sys.path.insert(0, str(ROOT / "scripts"))
        import generate_dashboard as g
        today = dt.date(2026, 12, 8)
        rows = [
            {"date": "2026-12-05", "show": "a", "score": 6,
             "flags": {"REPETITIVE": True}},
            {"date": "2026-12-06", "show": "a", "score": 7,
             "flags": {"REPETITIVE": False}},
            {"date": "2026-12-07", "show": "b", "score": 7,
             "flags": {"REPETITIVE": True}},
        ]
        (tmp_path / "api").mkdir()
        (tmp_path / "api" / "editorial_score_history.json").write_text(
            json.dumps({"rows": rows}), encoding="utf-8")
        section = g.build_editorial_score_section(tmp_path, today=today)
        assert section["shows"]["a"]["repetitive_share"] == 0.5
        assert section["shows"]["b"]["repetitive_share"] is None

    def test_the_register_entry_reads_it(self):
        import yaml
        reg = yaml.safe_load((ROOT / "docs" / "experiments.yaml").read_text(encoding="utf-8"))
        entries = reg["experiments"] if isinstance(reg, dict) else reg
        e = next(x for x in entries if x.get("id") == "script-repetition-2026-12-08")
        assert e["metric"] == "repetitive_share_14d_planetterrian"
        assert e["target_rule"] == "<= 0.5"
