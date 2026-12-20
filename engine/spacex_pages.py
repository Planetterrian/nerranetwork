"""SpaceX's own launch pages, as a source.

Dec 20 2026 (operator): every flight's details are published by SpaceX on
``spacex.com/launches/<mission>``, and the dashboards read none of them. The
launch tracker took everything from Launch Library 2, a community record:
good for the clock (it carries the range's exact time, which SpaceX's launch
list often leaves empty until the day), second-hand for what a flight carries
and what happened on it.

Each launch page is rendered from a public JSON document::

    https://content.spacex.com/api/spacex-website/missions/<missionId>
    https://content.spacex.com/api/spacex-website/launches-page-tiles/upcoming

This module reads them and returns FACTS only: the page's address, how many
satellites SpaceX says the flight carries (before the flight) or deployed
(the recap SpaceX writes afterwards), and which flight of the booster this
is. Outcomes and catches stay curated by hand under the tracker's own rule. SpaceX's prose is never copied into the
cache or onto a page.

Rules that bind:

- **Launch Library keeps the clock.** Nothing here sets a launch time.
- **A plan is not a result.** ``satellites_planned`` comes from a page still
  written in the future tense; ``satellites_deployed`` only from a sentence
  that says "deployed". The Starship record and the satellite estimate count
  the second and never the first.
- **A failed read changes nothing.** Every function returns ``None`` (or the
  launch untouched) on any network, HTTP or shape problem, and the fetcher
  carries the last good reading forward.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.request
from typing import Any, Callable, Dict, Iterable, List, Optional

logger = logging.getLogger(__name__)

CONTENT_API = "https://content.spacex.com/api/spacex-website"
PAGE_BASE = "https://www.spacex.com/launches/"
SOURCE = "spacex.com"
_UA = {"User-Agent": "NerraNetwork/1.0 (+https://nerranetwork.com)",
       "Accept": "application/json"}
_TIMEOUT = 20
# A mission id is a URL path segment; anything else is not requested.
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,80}$")

_STARLINK_GROUP_RE = re.compile(r"Starlink\s+Group\s+(\d+)\s*-\s*(\d+)", re.I)
_STARSHIP_FLIGHT_RE = re.compile(r"Starship\s+(?:Flight|IFT)[\s-]*(\d+)", re.I)

# "24 Starlink V3 satellites", "27 Starlink satellites". The word Starlink is
# required: a page also counts boosters, engines, orbits and earlier flights.
_SATS_RE = re.compile(r"\b(\d{1,3})\s+Starlink\s+(V\d\s+)?satellites\b", re.I)
_DEPLOYED_RE = re.compile(
    r"\bdeployed\s+(?:all\s+)?(\d{1,3})\s+Starlink\s+(V\d\s+)?satellites\b", re.I)
_BOOSTER_FLIGHT_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)\s+flight\s+for\s+the\s+first\s+stage\s+booster", re.I)
# A recap is written in the past tense about its own flight.
_RECAP_RE = re.compile(r"\blifted\s+off\b", re.I)
_MAX_SATS = 60


def page_url(slug: str) -> str:
    return PAGE_BASE + slug


def _fetch_json(url: str) -> Any:
    try:
        req = urllib.request.Request(url, headers=_UA)
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            return json.load(resp)
    except Exception as exc:  # network / HTTP / JSON: all non-fatal
        logger.info("SpaceX page read failed (%s): %s", url, exc)
        return None


def fetch_tiles(fetch: Callable[[str], Any] = _fetch_json) -> List[Dict[str, Any]]:
    """SpaceX's own list of upcoming launches (title + mission id)."""
    data = fetch(f"{CONTENT_API}/launches-page-tiles/upcoming")
    return [t for t in data if isinstance(t, dict)] if isinstance(data, list) else []


def fetch_mission(slug: str, fetch: Callable[[str], Any] = _fetch_json) -> Optional[Dict[str, Any]]:
    if not slug or not _SLUG_RE.match(slug):
        return None
    data = fetch(f"{CONTENT_API}/missions/{slug}")
    return data if isinstance(data, dict) and data.get("missionId") else None


def _norm(text: Any) -> str:
    t = re.sub(r"\bmission\b", " ", str(text or ""), flags=re.I)
    return re.sub(r"[^a-z0-9]+", "", t.lower())


def mission_slug(launch: Dict[str, Any],
                 tiles: Optional[Iterable[Dict[str, Any]]] = None) -> Optional[str]:
    """The spacex.com mission id for a launch-record entry, or None.

    Two families follow a fixed pattern (``sl-15-21``, ``starship-flight-16``).
    Anything else is found in SpaceX's own launch list by its title, and only
    on an exact match of the name with punctuation and the word "Mission"
    removed: a near miss links the wrong flight's page, so it links none."""
    text = f"{launch.get('name') or ''} {launch.get('mission') or ''}"
    m = _STARSHIP_FLIGHT_RE.search(text)
    if m:
        return f"starship-flight-{int(m.group(1))}"
    m = _STARLINK_GROUP_RE.search(text)
    if m:
        return f"sl-{int(m.group(1))}-{int(m.group(2))}"
    want = _norm(launch.get("mission") or str(launch.get("name") or "").split("|")[-1])
    if len(want) < 4:
        return None
    for tile in tiles or []:
        link = str(tile.get("link") or "")
        if _SLUG_RE.match(link) and _norm(tile.get("title")) == want:
            return link
    return None


def _paragraphs(mission: Dict[str, Any]) -> List[str]:
    out = []
    for p in mission.get("paragraphs") or []:
        if isinstance(p, dict) and isinstance(p.get("content"), str):
            # Strip markup; the text is only ever matched, never shown.
            out.append(re.sub(r"<[^>]+>", " ", p["content"]))
    return out


def _count(match: Optional[re.Match]) -> Optional[int]:
    if not match:
        return None
    n = int(match.group(1))
    return n if 1 <= n <= _MAX_SATS else None


def read_mission(mission: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The facts on one mission page. No sentence of the page is returned."""
    if not isinstance(mission, dict):
        return None
    slug = str(mission.get("missionId") or "")
    if not _SLUG_RE.match(slug):
        return None
    paras = _paragraphs(mission)
    text = "\n".join(paras)
    out: Dict[str, Any] = {"source": SOURCE, "url": page_url(slug)}
    recap = bool(_RECAP_RE.search(text))
    deployed = None
    kind = None
    for p in paras:
        m = _DEPLOYED_RE.search(p)
        if _count(m) is not None:
            deployed, kind = _count(m), m.group(2)
            break
    planned = None
    if deployed is None and not recap:
        for p in paras:
            m = _SATS_RE.search(p)
            if _count(m) is not None:
                planned, kind = _count(m), m.group(2)
                break
    if deployed is not None:
        out["satellites_deployed"] = deployed
    if planned is not None:
        out["satellites_planned"] = planned
    if deployed is not None or planned is not None:
        n = deployed if deployed is not None else planned
        out["payload"] = f"{n} Starlink {(kind or '').strip() + ' ' if kind else ''}satellites"
    m = _BOOSTER_FLIGHT_RE.search(text)
    if m:
        out["booster_flight"] = int(m.group(1))
    if recap:
        out["recap"] = True
    return out


def enrich(launches: Iterable[Optional[Dict[str, Any]]],
           last_good: Optional[Dict[str, Dict[str, Any]]] = None,
           fetch: Callable[[str], Any] = _fetch_json,
           tiles: Optional[List[Dict[str, Any]]] = None) -> Dict[str, int]:
    """Attach ``launch["spacex"]`` to each launch, in place.

    One request per distinct mission. A launch whose page cannot be read keeps
    the reading it had in *last_good* (keyed by the launch record's id), so a
    blocked hour never blanks a page or churns the committed cache."""
    last_good = last_good or {}
    if tiles is None:
        tiles = fetch_tiles(fetch)
    cache: Dict[str, Optional[Dict[str, Any]]] = {}
    stats = {"read": 0, "kept": 0, "none": 0}
    for launch in launches:
        if not isinstance(launch, dict):
            continue
        slug = mission_slug(launch, tiles)
        facts = None
        if slug:
            if slug not in cache:
                cache[slug] = read_mission(fetch_mission(slug, fetch))
            facts = cache[slug]
        if facts:
            launch["spacex"] = dict(facts)
            stats["read"] += 1
        elif launch.get("id") in last_good:
            launch["spacex"] = dict(last_good[launch["id"]])
            stats["kept"] += 1
        else:
            stats["none"] += 1
    return stats


def last_good_from(payload: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Every SpaceX reading in a previously written cache, by launch id."""
    out: Dict[str, Dict[str, Any]] = {}
    if not isinstance(payload, dict):
        return out
    pool = [payload.get("next"), payload.get("previous")]
    pool += list(payload.get("upcoming") or []) + list(payload.get("recent") or [])
    for launch in pool:
        if isinstance(launch, dict) and launch.get("id") and isinstance(launch.get("spacex"), dict):
            out[launch["id"]] = launch["spacex"]
    return out
