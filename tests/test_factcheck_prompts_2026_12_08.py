"""Dec 8 2026 fact-check pass: prompts that demanded a NUMBER QUOTA or a
fixed sentence slot regardless of what the source held made the model
invent figures.

Evidence (Dec 1-7 fact-check):
* SpaceX Ep181 — the deep dive's "at least five numbers" quota produced a
  "fourth root" radiator law and a "several MW/m²" heat flux from memory;
  Ep185 read a ground propellant tank as Super Heavy hardware.
* Models & Agents Ep252 — Under the Hood's "at least four numbers" pulled
  MatterChat's 32 query vectors into the NCA teardown; the Top Story's fixed
  "what launched / what can you do now" slots aired a "coming soon" model as
  shipping.
* Tesla Ep683/Ep688 — the First Principles essay's "at least five such
  figures" supplied 2.8-litre cells at Brookshire and credited LG Energy
  Solution's Michigan plant to Tesla.
* MAB — a quotable autocomplete specimen opened three of seven Deep Dives;
  forced "exact steps" try-this invented menu labels and sent teens to an
  18+ paid feature.
* Planetterrian Ep261 — "the lab or journal named" turned cell.com into
  "published in Cell"; hedged findings ("most likely") lost the hedge in the
  hook.

The guards pin the absence of the quota/specimen text and the presence of
the shape rule that replaced it.
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "shows" / "prompts"


def _p(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


class TestNoNumberQuotas:
    @pytest.mark.parametrize("fname,quota", [
        ("spacex_digest.txt", "at least five numbers"),
        ("models_agents_podcast.txt", "at least four numbers"),
        ("tesla_digest.txt", "at least five such figures"),
    ])
    def test_quota_is_gone(self, fname, quota):
        assert quota not in _p(fname).lower()

    def test_no_prompt_in_scope_carries_a_count_floor_on_numbers(self):
        import re
        rx = re.compile(r"at least (two|three|four|five|six|\d+) (such )?(numbers|figures)",
                        re.IGNORECASE)
        for name in ("spacex_digest.txt", "models_agents_podcast.txt",
                     "models_agents_digest.txt", "tesla_digest.txt",
                     "tesla_podcast.txt", "planetterrian_digest.txt",
                     "planetterrian_podcast.txt", "mab_digest.txt"):
            assert not rx.search(_p(name)), name


class TestSpaceXDeepDive:
    def test_numbers_come_from_sources(self):
        t = _p("spacex_digest.txt")
        assert "NUMBERS COME FROM THE SOURCES" in t
        assert "only when it is correct and simple" in t
        assert "computed from stated inputs" in t

    def test_hardware_role_from_article_text(self):
        assert "never from a headline's wording" in _p("spacex_digest.txt")


class TestModelsAgents:
    def test_top_story_has_no_fixed_slots(self):
        t = _p("models_agents_digest.txt")
        assert "4-6 sentences:" not in t
        assert "- Sentence 1:" not in t
        assert "- Sentence 5-6:" not in t
        top = t.split("### Top Story", 1)[1].split("Source:", 1)[0]
        assert "Sentence count follows fact count" in top

    def test_announced_is_never_shipping(self):
        assert "never written as shipping, launched or available" in _p("models_agents_digest.txt")
        assert "never as shipping, launched or available now" in _p("models_agents_podcast.txt")

    def test_teardown_numbers_belong_to_their_page(self):
        p = _p("models_agents_podcast.txt")
        assert "Carry the numbers the teardown's own page gives" in p
        assert "a detail belongs only to the paper that states it" in p

    def test_teardown_tradeoff_specimens_removed(self):
        t = _p("models_agents_digest.txt")
        assert "This adds ~200ms latency" not in t
        assert "The quality gain disappears above 70B" not in t

    def test_pop_the_hood_chapter_key_untouched(self):
        assert 'must contain the exact phrase "pop the hood"' in _p("models_agents_podcast.txt")


class TestTeslaFirstPrinciples:
    def test_figures_only_from_articles(self):
        t = _p("tesla_digest.txt")
        assert "carries only the figures the articles give" in t
        assert "numbers of your own" not in t
        assert "a number from memory is left out" in t

    def test_never_credits_tesla_with_anothers_plant(self):
        assert "never credits Tesla with a plant, cell line or product the article attributes to another company" in _p("tesla_digest.txt")


class TestMabDeSeedAndTryThis:
    def test_autocomplete_specimen_removed(self):
        d = _p("mab_digest.txt")
        assert "You know how when you're texting a friend" not in d
        assert "Now imagine that autocomplete got way better" not in d
        assert "smartest autocomplete" not in _p("mab_system.txt")

    def test_mechanism_only_from_source(self):
        assert "Describe only the mechanism the source describes" in _p("mab_digest.txt")

    def test_try_this_steps_only_from_source(self):
        d = _p("mab_digest.txt")
        assert "must be specific and currently working" not in d
        assert "TRY-THIS FROM THE SOURCE" in d
        assert "an age limit (such as 18+)" in d
        assert "Give specific, step-by-step instructions." not in d
        s = _p("mab_system.txt")
        assert "describe the exact steps" not in s
        assert "give steps only when the source gives them" in s
        p = _p("mab_podcast.txt")
        assert "REQUIRED: at least TWO" not in p
        assert "go do this right now" in p  # tests/test_network_quality_pass.py pin


class TestPlanetterrian:
    def test_journal_only_when_named(self):
        p = _p("planetterrian_podcast.txt")
        assert "the finding with its lab or journal," not in p
        assert "with the lab or journal named" not in p
        assert "A journal is named only when the briefing names it" in p
        assert "never inferred from the Source URL's domain" in _p("planetterrian_digest.txt")

    def test_hedges_survive_into_the_hook(self):
        d = _p("planetterrian_digest.txt")
        assert "CERTAINTY AND SCOPE TRAVEL WITH THE FINDING" in d
        hook = next(line for line in d.splitlines() if line.startswith("**HOOK:**"))
        assert "certainty and scope words" in hook
        assert "in the hook and in every sentence that states it" in _p("planetterrian_podcast.txt")


@pytest.mark.parametrize("fname", [
    "spacex_digest.txt", "models_agents_digest.txt", "models_agents_podcast.txt",
    "tesla_digest.txt", "mab_digest.txt", "mab_system.txt", "mab_podcast.txt",
    "planetterrian_digest.txt", "planetterrian_podcast.txt",
])
def test_prompts_still_format(fname):
    """No stray brace was added: every placeholder still parses and fills."""
    import string
    from engine.generator import load_prompt

    raw = load_prompt(str(PROMPTS / fname))
    keys = {f for _, f, _, _ in string.Formatter().parse(raw) if f}
    assert load_prompt(str(PROMPTS / fname), {k: "x" for k in keys})
