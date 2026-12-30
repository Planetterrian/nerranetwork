"""Dec 30 2026: only SpaceX and Tesla read X.

Patrick asked to stop following X accounts and searching the questions
people ask @grok on every show except SpaceX Daily and Tesla Shorts Time
(xAI spend). Each X account is one paid x_search call per run, and the
@grok lead search is several more. This guard fails when any other show
turns either back on without the operator's say-so.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from engine.config import load_config
from engine.fetcher import x_fetch_allowed

SHOWS = Path(__file__).resolve().parent.parent / "shows"
X_SOURCING_SHOWS = {"spacex", "tesla"}


def _show_yamls():
    for p in sorted(SHOWS.glob("*.yaml")):
        if p.name.startswith("_"):
            continue
        try:
            cfg = load_config(str(p))
        except Exception:  # registry-only / non-show YAMLs
            continue
        if getattr(cfg, "slug", None):
            yield p.stem, cfg


ALL = list(_show_yamls())


def test_the_scan_found_the_network():
    slugs = {s for s, _ in ALL}
    assert X_SOURCING_SHOWS <= slugs
    assert len(slugs) > 20


@pytest.mark.parametrize("slug,cfg", ALL, ids=[s for s, _ in ALL])
def test_only_the_flagships_fetch_x_accounts(slug, cfg):
    allowed = x_fetch_allowed(
        cfg.x_accounts, cfg.publishing.x_enabled,
        getattr(cfg, "x_fetch_enabled", None),
    )
    assert allowed is (slug in X_SOURCING_SHOWS), slug


@pytest.mark.parametrize("slug,cfg", ALL, ids=[s for s, _ in ALL])
def test_only_the_flagships_search_grok_questions(slug, cfg):
    assert bool(cfg.grok_leads.enabled) is (slug in X_SOURCING_SHOWS), slug
