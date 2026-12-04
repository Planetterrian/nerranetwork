"""Dec 4 2026 flagship review: wire reports survive the prompt cap.

Every feed article scores ``relevance_score`` 0.0, so run_show's 60-article
cap keeps the newest. On Dec 4 Tesla fetched 108 articles and the cap cut 55
of the 65 dated Dec 3, among them CNBC, Reuters and Bloomberg on the
Tesla-SpaceX merger talks; neither flagship told the day's biggest story.
The wire domains are preferred on both flagships now, and the wires' ticker
and "latest" hubs are excluded so the bonus never carries a listing page.
"""
from __future__ import annotations

import re

import pytest

from engine.preferred_sources import is_preferred_url
from engine.utils import NETWORK_EXCLUDE_URL_PATTERNS

WIRES = ("cnbc.com", "reuters.com", "bloomberg.com", "wsj.com", "apnews.com")

#: Real article URLs from the Dec 4 Tesla fetch (story catalog).
ARTICLES = (
    "https://www.cnbc.com/2026/12/03/tesla-spacex-merger-talk.html",
    "https://www.bloomberg.com/news/articles/2026-12-03/tesla-chair-steers-clear-of-spacex-deal",
    "https://www.reuters.com/legal/transactional/tesla-shareholders-set-meet-spacex-merger-talk",
)

#: Listing pages from the same fetch.
HUBS = (
    "https://bloomberg.com/latest/tesla",
    "https://www.reuters.com/markets/companies/TSLA.O/",
    "https://www.bloomberg.com/quote/TSLA:US",
    "https://www.bloomberg.com/profile/company/TESVR:CP",
)


def _excluded(url: str) -> bool:
    return any(re.search(p, url, re.IGNORECASE) for p in NETWORK_EXCLUDE_URL_PATTERNS)


@pytest.mark.parametrize("slug", ["tesla", "spacex"])
def test_flagships_prefer_the_wires(slug):
    from engine.config import load_config

    cfg = load_config(f"shows/{slug}.yaml")
    doms = list(getattr(cfg, "preferred_domains", []) or [])
    for d in WIRES:
        assert d in doms, f"{slug} must prefer {d}"
    for url in ARTICLES:
        assert is_preferred_url(url, doms)


def test_wire_articles_are_not_excluded():
    for url in ARTICLES:
        assert not _excluded(url), url


def test_wire_hubs_are_excluded():
    for url in HUBS:
        assert _excluded(url), url
