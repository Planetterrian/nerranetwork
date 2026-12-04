"""Story breadth — how many outlets carry a story today (Dec 4 2026).

The flagship review found the prompt cap was a recency sort. Every feed
article scores ``relevance_score`` 0.0, so run_show kept the newest 60: on
Dec 4 Tesla fetched 108 articles and the cap cut 55 of the 65 dated Dec 3,
among them every wire report of the Tesla-SpaceX merger talks, while one
homeowner's solar panels and a video-game demo reached the prompt and aired.
The day's biggest story is the one the most outlets carry, and nothing in
the pipeline counted that.

This module counts it, data-side and before generation, with no model call:

* :func:`mark_story_breadth` clusters the fetched pool on TITLES (the
  ``engine.story_clusters`` matcher at a tighter threshold) and writes
  ``story_outlets`` (distinct outlets carrying the story) and
  ``story_breadth_lead`` (the cluster's lead title) on every member. It
  runs before the entity dedup, which keeps two articles per entity and
  would otherwise hide how widely a story ran.
* :func:`boost_broad_stories` adds :data:`BREADTH_BONUS` to the best
  :data:`KEEP_PER_STORY` members of every story at least
  :data:`MIN_OUTLETS` outlets carry, so they survive the prompt cap.
* :func:`listing_tag` is the label the article's prompt listing carries.
  A fact about the fetch, never an instruction and never quotable prose.

Nothing is dropped and nothing is reordered here; run_show's existing
relevance sort does the rest. ``story_breadth: false`` in a show YAML is a
byte-identical no-op.

Calibrated on the Dec 4 Tesla pool (``tests/fixtures/tesla_pool_2026_12_04.json``):
at 3 shared title tokens and half the smaller title, the merger reports
cluster across UPI, Reuters and CNBC and no cluster joins two stories; at
0.35 the UK and Australian registration tables and an Edmunds award joined.
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Sequence
from urllib.parse import urlparse

from engine.story_clusters import cluster_articles

#: A story is "broad" when at least this many distinct outlets carry it.
MIN_OUTLETS = 3
#: Members of a broad story that get the bonus (the rest still compete on
#: date like any article; the SAME-STORY notes fold them into one item).
KEEP_PER_STORY = 2
#: Added to ``relevance_score``. Feed articles start at 0.0, X posts at 0.7,
#: a preferred publisher adds 1.0; any positive value clears the feed pool.
BREADTH_BONUS = 0.5
#: Title-only matching thresholds (see the calibration note above).
MIN_SHARED = 3
MIN_SHARE = 0.5

_OUTLET_NOISE_RE = re.compile(r"\s*\((?:x|twitter)\)\s*$|^@|\.com$|^www\.", re.I)
_AGGREGATOR_HOSTS = ("news.google.com", "t.co")


def outlet_key(article: dict) -> str:
    """One key per publisher: the source name, else the URL's host."""
    name = str(article.get("source_name") or article.get("outlet") or "").strip().lower()
    name = _OUTLET_NOISE_RE.sub("", name).strip()
    if name and name != "unknown":
        return name
    try:
        host = (urlparse(str(article.get("url") or "")).netloc or "").lower()
    except Exception:  # noqa: BLE001 — a malformed URL names no outlet
        return ""
    if host.startswith("www."):
        host = host[4:]
    return "" if host in _AGGREGATOR_HOSTS else host


def mark_story_breadth(
    articles: Sequence[dict],
    *,
    window_headlines: Optional[Iterable[str]] = None,
) -> int:
    """Write ``story_outlets`` / ``story_breadth_lead`` on every member of a
    same-story cluster. Returns the number of broad stories found."""
    if len(articles) < MIN_OUTLETS:
        return 0
    titles_only = [
        {"title": a.get("title") or "",
         "recurrence_exempt": a.get("recurrence_exempt")}
        for a in articles
    ]
    broad = 0
    for group in cluster_articles(
        titles_only, window_headlines=window_headlines,
        min_shared=MIN_SHARED, min_share=MIN_SHARE,
    ):
        outlets = {outlet_key(articles[i]) for i in group} - {""}
        lead = str(articles[group[0]].get("title") or "")
        for i in group:
            articles[i]["story_outlets"] = len(outlets)
            articles[i]["story_breadth_lead"] = lead
        if len(outlets) >= MIN_OUTLETS:
            broad += 1
    return broad


def is_broad(article: dict) -> bool:
    return int(article.get("story_outlets") or 0) >= MIN_OUTLETS


def boost_broad_stories(articles: List[dict]) -> int:
    """Bonus for the best members of each broad story. Idempotent.

    "Best" is a preferred publisher first, then the newest. Returns the
    number of articles boosted.
    """
    stories: Dict[str, List[dict]] = {}
    for art in articles:
        if isinstance(art, dict) and is_broad(art):
            stories.setdefault(str(art.get("story_breadth_lead") or ""), []).append(art)
    n = 0
    for members in stories.values():
        members.sort(
            key=lambda a: (bool(a.get("preferred_source")),
                           str(a.get("published_date") or "")),
            reverse=True,
        )
        seen_outlets: set = set()
        kept = 0
        for art in members:
            if kept >= KEEP_PER_STORY:
                break
            key = outlet_key(art)
            if key in seen_outlets:
                continue
            seen_outlets.add(key)
            kept += 1
            if art.get("story_breadth_boosted"):
                continue
            art["story_breadth_boosted"] = True
            art["relevance_score"] = float(art.get("relevance_score") or 0.0) + BREADTH_BONUS
            n += 1
    return n


def listing_tag(article: dict) -> str:
    """The label on a broad story's prompt listing, or ``""``."""
    if not is_broad(article):
        return ""
    return f" [{int(article['story_outlets'])} outlets carry this story today]"
