"""The xAI savings Patrick picked on Dec 28 2026 (docs/xai_spending.md)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from engine import generator
from engine.config import LLMConfig, load_config

ROOT = Path(__file__).resolve().parent.parent
FEWER_PICTURES = ("omni_view", "planetterrian", "ai_chips", "mag7",
                  "first_principles", "unintended_consequences")


def _show(slug):
    return load_config(ROOT / "shows" / f"{slug}.yaml")


@pytest.mark.parametrize("slug", FEWER_PICTURES)
def test_low_view_long_videos_draw_one_picture_a_story(slug):
    yt = _show(slug).youtube
    assert (yt.long_form_story_body, yt.scenes_per_episode) == ("off", 4)


@pytest.mark.parametrize("slug", ("tesla", "spacex", "models_agents", "fascinating_frontiers"))
def test_the_watched_shows_keep_the_story_body_test(slug):
    assert _show(slug).youtube.long_form_story_body == "ab"


def test_the_network_buys_a_second_draft_only_at_publish_risk():
    assert LLMConfig().rewrite_retries == "all"
    for slug in ("tesla", "planetterrian", "vancouver", "first_principles"):
        assert _show(slug).llm.rewrite_retries == "publish_risk"


def _cfg(mode, **llm):
    base = dict(rewrite_retries=mode, min_podcast_words=1000, min_podcast_publish_words=600)
    return SimpleNamespace(llm=SimpleNamespace(**{**base, **llm}))


def test_risk_is_measured_from_the_publication_floor():
    cfg = _cfg("publish_risk")
    assert generator.digest_risks_publication(cfg, 839)
    assert not generator.digest_risks_publication(cfg, 841)


def test_first_principles_and_thin_planetterrian_days_still_expand():
    """Patrick, Dec 6: every day publishing over capping the padding."""
    fpd, pt = _show("first_principles"), _show("planetterrian")
    assert generator.digest_risks_publication(fpd, fpd.llm.min_digest_words - 1)
    assert generator.digest_risks_publication(pt, 950)


def _generate(monkeypatch, mode, words, repetition=0):
    """How many digest calls one run makes."""
    cfg = _show("vancouver")
    cfg.llm.rewrite_retries = mode
    cfg.llm.combined_generation = False
    calls = []

    def fake(prompt, **_kw):
        calls.append(prompt)
        n = words if len(calls) == 1 else words + 400
        text = " ".join(f"word{i}" for i in range(n)) + "."
        return text, {"usage": {"prompt_tokens": 1, "completion_tokens": 1}}

    monkeypatch.setattr(generator, "_call_grok", fake)
    monkeypatch.setattr(generator, "_validate_llm_output", lambda *a, **k: repetition)
    monkeypatch.setattr(generator, "load_prompt", lambda *a, **k: "prompt", raising=False)
    generator.generate_digest({}, cfg)
    return len(calls)


def test_a_publishable_digest_is_not_written_again(monkeypatch):
    cfg = _show("vancouver")
    floor = generator._publication_floor_for(cfg, cfg.llm.min_podcast_words)
    enough = int(floor * 1.4) + 5
    assert enough < cfg.llm.min_digest_words
    assert _generate(monkeypatch, "all", enough) == 2
    assert _generate(monkeypatch, "publish_risk", enough) == 1
    assert _generate(monkeypatch, "publish_risk", floor) == 2


def test_repeated_phrases_alone_buy_no_second_digest(monkeypatch):
    assert _generate(monkeypatch, "all", 3000, repetition=4) == 2
    assert _generate(monkeypatch, "publish_risk", 3000, repetition=4) == 1


def test_the_script_retries_that_decide_publishing_do_not_read_the_switch():
    src = (ROOT / "engine" / "generator.py").read_text(encoding="utf-8")
    script = src[src.index("def generate_podcast_script"):]
    assert "podcast_script_floor_reroll" in script and "podcast_script_retry" in script
    assert "_publish_risk_only" not in script and "rewrite_retries" not in script
