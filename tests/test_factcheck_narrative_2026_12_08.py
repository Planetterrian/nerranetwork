"""Dec 8 2026 fact-check (Dec 1-7 slate) — the prompt causes behind the
narrative and weekly shows' errors.

- FPD Ep179/Ep180: ratios asserted, not built; Ep180's 2,000 t of steel was
  an "estimate" the prompt invited (real reference hull: 3,914 t). Every
  input to the floor is now a source's figure and the brief shows its division.
- FPD Ep183: overalls minutes credited to shirts and to Singer's 1851 machine;
  a table figure names its row and year.
- UC Ep191/193/195: the episode's central consequence was a chain the prompt
  asked the model to "expand"; laws described by what the story needed.
- UC Ep192: the narrative expansion retry's "walk the arithmetic out loud"
  turned "more than two-thirds" into an exact count and "proved" a made-up band.
- Offshore North Ep016: "first Canadian to sail alone, non-stop, around the
  world" — Bert terHart did that in 2019-20; the goal is the Vendée Globe.
- DP Pod: the prompt's worked dialogue example was a quotable seed; the
  anecdote rule binds every segment; the Lever's multiplication needs stated
  inputs ("one percent of listeners -> thousands of hours" had none).
- Env Intel Ep080: a US-state permit fight called "precedent" for the
  Fisheries Act; a deep dive built from an enforcement news release.
"""
from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = ROOT / "shows" / "prompts"


def _p(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


class TestFirstPrinciplesRatioIsBuiltFromSources:
    def test_no_estimate_escape_hatch_for_floor_inputs(self):
        ep = _p("first_principles_episode.txt")
        assert "carried as your own estimate" not in ep
        assert "estimate its rough magic-wand floor" not in ep
        assert "rough commodity values" not in ep
        assert "flag every figure as an estimate" not in ep
        assert "none is estimated from memory or general knowledge" in ep

    def test_brief_shows_the_division(self):
        ep = _p("first_principles_episode.txt")
        assert "The brief shows its working" in ep
        assert "smallest finished price over the largest floor" in ep
        assert "compared number to number" in ep

    def test_table_figures_name_their_row_and_year(self):
        ep = _p("first_principles_episode.txt")
        assert "names the item, row and year it describes" in ep
        assert "credited to that study, never to the record it analysed" in ep

    def test_existing_pins_survive(self):
        ep = _p("first_principles_episode.txt")
        for pin in ("add them up in the prose", "Then divide, once", "THE NUMBERS",
                    "low ends together and the high ends together", "phrased FRESHLY",
                    "{research_sources}", "RESEARCH SOURCES"):
            assert pin in ep, pin
        assert ep.count("never re-tells an event, a figure") == 2


class TestUnintendedConsequencesCentralClaimIsSourced:
    def test_no_expand_from_memory_instruction(self):
        ep = _p("unintended_consequences_episode.txt")
        assert "expand them with verifiable historical detail" not in ep
        assert "must be stated in one of the research sources" in ep
        assert "say what is documented and no more" in ep

    def test_laws_described_by_what_the_source_says(self):
        ep = _p("unintended_consequences_episode.txt")
        assert "described only by what a source says it did" in ep

    def test_existing_pins_survive(self):
        ep = _p("unintended_consequences_episode.txt")
        for pin in ("never re-tells an event, a figure or a finding",
                    "same unit and period the source gives it",
                    "the people the sources name", "{research_sources}"):
            assert pin in ep, pin


class TestNarrativeExpansionArithmetic:
    def test_arithmetic_only_on_exact_figures(self):
        from engine.generator import _build_expansion_retry_prompt
        p = _build_expansion_retry_prompt(896, 1200, "BRIEF", "SCRIPT", narrative=True)
        assert "Walk the arithmetic out loud number by number" not in p
        assert "exact figure" in p
        assert "approximate or qualitative figure" in p
        assert "never make up a range or an input" in " ".join(p.split())
        assert "SAY EACH FACT ONCE" in p

    def test_news_branch_untouched(self):
        from engine.generator import _build_expansion_retry_prompt
        p = _build_expansion_retry_prompt(834, 1600, "DIGEST", "SCRIPT")
        assert "approximate or qualitative" not in p


class TestOffshoreNorthGoalIsTheVendeeGlobe:
    BAD = "first canadian to sail alone"

    def test_no_on_prompt_or_config_claims_the_broad_first(self):
        files = sorted(PROMPTS.glob("offshore_north_*.txt")) + [ROOT / "shows" / "offshore_north.yaml"]
        for f in files:
            assert self.BAD not in f.read_text(encoding="utf-8").lower(), f.name

    def test_quest_line_and_description_name_the_vendee(self):
        pod = _p("offshore_north_podcast.txt")
        block = pod[pod.index("re-anchor the spine"):pod.index("[The Fleet]")]
        assert "first Canadian to finish the Vendée Globe" in block
        assert "never the same phrasing twice" in pod
        desc = yaml.safe_load((ROOT / "shows" / "offshore_north.yaml").read_text(encoding="utf-8"))["description"]
        assert "first Canadian to finish the Vendée Globe" in desc

    def test_agrees_with_the_dashboard(self):
        import json
        dash = json.loads((ROOT / "site/data/offshore_north_dashboard.json").read_text(encoding="utf-8"))
        assert "first Canadian to finish the Vendée Globe" in dash["campaign"]["goal"]


class TestDpPodNoSeedNoInventedMemoryNoInventedScale:
    def test_worked_dialogue_example_removed(self):
        pod = _p("dp_pod_podcast.txt")
        assert "EXAMPLE OF THE IDEAL TURN RHYTHM" not in pod
        assert "printed solar cell" not in pod
        assert "printed-solar promises" not in pod
        assert "THE TURN RHYTHM (described, never shown" in pod

    def test_anecdote_rule_binds_every_segment(self):
        pod = _p("dp_pod_podcast.txt")
        hosts = pod[pod.index("THE DYNAMIC"):pod.index("COMEDY")]
        assert "binds EVERY segment and every turn" in hosts
        assert "NEVER invent specific past personal anecdotes" in pod  # existing pin

    def test_multiplication_needs_stated_inputs(self):
        dig = _p("dp_pod_digest.txt")
        assert "meaningful fraction of listeners" not in dig
        assert "never assume an audience size" in dig
        pod = _p("dp_pod_podcast.txt")
        assert "the multiplication at honest scale" not in pod
        assert "never a listener count" in pod


class TestEnvIntelPrecedentAndDeepDiveDocument:
    def test_quoted_example_removed(self):
        dig = _p("env_intel_digest.txt")
        assert "Phase II ESAs in Alberta should" not in dig

    def test_precedent_only_within_the_same_law(self):
        dig = _p("env_intel_digest.txt")
        assert "called precedent only for later matters under the same law in the same jurisdiction" in dig

    def test_news_release_is_not_the_document(self):
        dig = _p("env_intel_digest.txt")
        dd = dig[dig.index("### Practitioner Deep Dive"):dig.index("### Action Items")]
        assert "is not the document and never qualifies" in dd
        assert "never said to be required by the release" in dd
