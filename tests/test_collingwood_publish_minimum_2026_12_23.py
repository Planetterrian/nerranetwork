"""Dec 23 2026: Collingwood publishes from the minimum its config states.

``min_podcast_publish_words: 540`` never applied, because run_show's hard
floor (``min_podcast_word_floor``, 600 when unset) sat above it. The retry
starts under 600 words, so a 600-word draft trimmed to 595 was skipped
without one.
"""
from pathlib import Path

import pytest

from engine.config import load_config
from engine.generator import _podcast_expansion_retry_threshold, _publication_floor_for

ROOT = Path(__file__).resolve().parents[1]
NOT_SHOWS = {"pronunciation_map", "translation_overrides", "network_meta", "scaffold_pending"}
SHOWS = sorted(p.stem for p in (ROOT / "shows").glob("*.yaml")
               if not p.stem.startswith("_") and p.stem not in NOT_SHOWS)

#: The word count run_show skips under, per show, measured before the fix.
#: Update a line here when that show's minimum is changed on purpose.
SKIPS_UNDER = {
    "age_of_ai": 720,
    "ai_chips": 780,
    "dp_pod": 1000,
    "env_intel": 540,
    "fascinating_frontiers": 850,
    "finansy_prosto": 500,
    "first_principles": 720,
    "longevity": 720,
    "mag7": 660,
    "models_agents": 900,
    "models_agents_beginners": 720,
    "modern_investing": 1080,
    "nerra_voices": 720,
    "offshore_north": 700,
    "omni_view": 840,
    "omni_view_africa_mideast": 780,
    "omni_view_asia_pacific": 780,
    "omni_view_europe": 780,
    "omni_view_latam": 780,
    "omni_view_north_america": 780,
    "omni_view_world": 700,
    "peptides": 720,
    "planetterrian": 750,
    "prediction_markets": 660,
    "privet_russian": 550,
    "spacex": 600,
    "tesla": 840,
    "unintended_consequences": 650,
    "vancouver": 720,
}


def _llm(slug):
    return load_config(ROOT / "shows" / f"{slug}.yaml").llm


def _skips_under(slug):
    """run_show's step 8b: the larger of the hard floor and the publish floor."""
    cfg = load_config(ROOT / "shows" / f"{slug}.yaml")
    target = cfg.llm.min_podcast_words
    hard = max(cfg.llm.min_podcast_word_floor or 600, int(target * 0.4))
    return max(hard, _publication_floor_for(cfg, target))


def test_collingwood_publishes_from_its_own_minimum():
    assert _llm("collingwood").min_podcast_publish_words == 540
    assert _skips_under("collingwood") == 540


def test_collingwood_retry_starts_above_the_minimum_and_has_not_moved():
    llm = _llm("collingwood")
    threshold = _podcast_expansion_retry_threshold(
        llm.min_podcast_words, expand_below_target=llm.podcast_expand_below_target,
        publish_floor=llm.min_podcast_publish_words)
    assert threshold == 600          # as before: no draft earns a new paid call
    assert threshold >= int(540 * 1.1)


@pytest.mark.parametrize("slug", [s for s in SHOWS if s != "collingwood"])
def test_no_other_show_moved(slug):
    assert _skips_under(slug) == SKIPS_UNDER[slug]
