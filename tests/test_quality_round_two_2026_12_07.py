"""Dec 7 2026, round two of the weekly-review fixes.

Beginners Ep247 aired a commentator's X post about Swedish electricity
prices as a story: the three general commentators on the show's X list now
keep only posts that name the show's keywords or an AI word
(``on_topic_only`` + ``topic_keywords``); the company accounts stay open.
"""

from __future__ import annotations

from pathlib import Path

from engine.config import load_config
from engine.fetcher import filter_x_posts_on_topic

ROOT = Path(__file__).resolve().parent.parent


def _mab():
    return load_config(ROOT / "shows" / "models_agents_beginners.yaml")


def test_commentators_are_filtered_companies_are_not():
    accounts = {a.handle: a for a in _mab().x_accounts}
    for handle in ("emollick", "LinusEkenstam", "MKBHD"):
        assert accounts[handle].on_topic_only, handle
        assert "ai " in accounts[handle].topic_keywords
    for handle in ("OpenAI", "AnthropicAI", "GoogleAI"):
        assert not accounts[handle].on_topic_only, handle


def test_the_swedish_power_post_is_dropped_and_ai_posts_kept():
    cfg = _mab()
    linus = next(a for a in cfg.x_accounts if a.handle == "LinusEkenstam")
    kws = list(cfg.keywords) + list(linus.topic_keywords)
    posts = [
        {"title": "Sweden's southern electricity prices jumped 8380 percent in one month"},
        {"title": "AI just built a driving simulator so realistic it feels like GTA"},
        {"title": "ChatGPT now runs on a 35-year-old game console"},
    ]
    kept = [p["title"] for p in filter_x_posts_on_topic(posts, kws)]
    assert len(kept) == 2 and not any("Sweden" in t for t in kept)


def test_feeds_dead_from_the_runners_are_replaced():
    """Nov 29 and Dec 6 audits plus the Dec 7 probe: 403/404 every time."""
    dead = ("positive.news/feed", "arabnews.com/rss.xml", "theeastafrican.co.ke/rss.xml")
    for slug in ("dp_pod", "omni_view_africa_mideast"):
        urls = [s.url for s in load_config(ROOT / "shows" / f"{slug}.yaml").sources]
        assert not [u for u in urls if any(d in u for d in dead)], slug
    desk = [s.url for s in load_config(ROOT / "shows" / "omni_view_africa_mideast.yaml").sources]
    assert any("site:arabnews.com" in u for u in desk)
    assert any("site:theeastafrican.co.ke" in u for u in desk)
