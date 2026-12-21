"""Nerra Personal — other podcasts in a member's feed (Dec 15 2026).

A member follows podcasts from outside the network (an RSS URL, or a pick
from the Apple Podcasts search and chart on My Nerra). Each new episode
joins their private feed at the next build, in the place they chose:
before Mira's edition or after it, in their own order.

Contracts that bind:

* **The audio is never copied.** An outside episode is a feed item whose
  enclosure is the PUBLISHER's own URL: nothing is downloaded, re-encoded,
  stored or served by Nerra, the publisher keeps its download count and its
  ads, and a member's edition never carries someone else's audio. That is
  also what makes the feature nearly free (one feed read per podcast a day).
* **One read per feed per day, shared.** Feeds are read once per unique URL
  per run, through a small shared R2 cache (``personal/_podcasts/``) that
  skips a feed read inside :data:`FEED_REFRESH_HOURS` and sends the
  validators back (ETag / Last-Modified), so a sweep re-run costs nothing.
* **New means new.** The first build after a podcast is added delivers its
  newest episode if it came out in the last :data:`FIRST_LOOKBACK_DAYS`;
  after that only episodes newer than the last one delivered, at most
  :data:`EPISODES_PER_SHOW_PER_DAY` a show a day (a news podcast that
  publishes hourly never floods the feed).
* **The place is the member's, read at render time.** Rows carry no
  position; the feed orders them from the member's current list, so a
  re-order on My Nerra moves items already in the feed. Ordering works
  through pubDate around the edition's (apps list a feed by date).
* **A podcast the member removed leaves the feed** at the next write.
* Nothing here is logged with a URL next to a token: a member's list is
  personal data. Feed reads log the host only.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import html
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

#: How many outside podcasts a member may follow. Mirrored as PODCASTS_MAX
#: in workers/gallery/src/podcasts.ts (drift-guarded).
PODCASTS_MAX = 12
#: Where a podcast's new episodes sit relative to Mira's edition. Mirrored
#: as PODCAST_POSITIONS in the Worker (drift-guarded).
POSITIONS: Tuple[str, ...] = ("before", "after")
DEFAULT_POSITION = "after"
PODCAST_URL_MAX = 500
PODCAST_TITLE_MAX = 120
EPISODES_PER_SHOW_PER_DAY = 1
FIRST_LOOKBACK_DAYS = 7
#: How long an outside episode stays in the member's feed — the same depth
#: as their editions (engine.personal_edition.PERSONAL_FEED_MAX_EPISODES).
KEEP_DAYS = 7
FEED_REFRESH_HOURS = 3
FEED_MAX_BYTES = 25 * 1024 * 1024
FEED_TIMEOUT_S = 20
CACHE_PREFIX = "personal/_podcasts"
#: Episodes per feed kept in the shared cache (newest first).
CACHE_EPISODES = 5
USER_AGENT = "NerraPersonal/1.0 (+https://nerranetwork.com/join.html)"
DESCRIPTION_MAX = 600

_HOST_RE = re.compile(r"^[a-z0-9.-]+$")
_PRIVATE_HOST_RE = re.compile(
    r"^(localhost|.*\.local|.*\.internal|\d+\.\d+\.\d+\.\d+|\[.*\])$")
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


@dataclass
class OutsidePodcast:
    """One podcast a member follows, as the builder sees it."""

    url: str
    title: str = ""
    position: str = DEFAULT_POSITION


@dataclass
class OutsideEpisode:
    guid: str
    title: str
    audio_url: str
    audio_type: str = "audio/mpeg"
    audio_bytes: int = 0
    published: str = ""          # ISO 8601, UTC
    duration_seconds: int = 0
    description: str = ""
    link: str = ""
    image: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class FeedInfo:
    url: str
    title: str = ""
    author: str = ""
    image: str = ""
    episodes: List[OutsideEpisode] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Validation (the trust boundary between the Worker's record and the build)
# ---------------------------------------------------------------------------

def clean_feed_url(value: object) -> str:
    """An https feed URL on a public host, or "". Same rule as the Worker's
    cleanFeedUrl (drift-guarded)."""
    url = str(value or "").strip()
    if not url or len(url) > PODCAST_URL_MAX:
        return ""
    if url.lower().startswith("feed:"):
        url = url[5:].lstrip("/")
        if not url.lower().startswith("http"):
            url = "https://" + url
    if url.lower().startswith("http://"):
        url = "https://" + url[7:]
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    host = (parts.hostname or "").lower()
    if (parts.scheme != "https" or not host or "." not in host
            or not _HOST_RE.match(host) or _PRIVATE_HOST_RE.match(host)
            or parts.username or parts.password or parts.port not in (None, 443)):
        return ""
    return url


def _clean_title(value: object) -> str:
    text = _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", str(value or "")))).strip()
    return text[:PODCAST_TITLE_MAX]


def clean_podcasts(raw: object) -> List[OutsidePodcast]:
    """The member's list as the Worker stores it, re-validated: https URLs
    only, duplicates dropped, at most PODCASTS_MAX, in their order."""
    out: List[OutsidePodcast] = []
    if not isinstance(raw, list):
        return out
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        url = clean_feed_url(item.get("url"))
        if not url or url.lower() in seen:
            continue
        seen.add(url.lower())
        position = str(item.get("position") or DEFAULT_POSITION)
        if position not in POSITIONS:
            position = DEFAULT_POSITION
        out.append(OutsidePodcast(url=url, title=_clean_title(item.get("title")),
                                  position=position))
        if len(out) >= PODCASTS_MAX:
            break
    return out


def feed_key(url: str) -> str:
    """A stable short id for a feed URL (cache keys, state keys, GUIDs)."""
    return hashlib.sha1(url.strip().lower().encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Reading a feed
# ---------------------------------------------------------------------------

def _duration_seconds(value: object) -> int:
    text = str(value or "").strip()
    if not text:
        return 0
    try:
        if ":" in text:
            total = 0
            for part in text.split(":"):
                total = total * 60 + int(float(part or 0))
            return max(0, total)
        return max(0, int(float(text)))
    except ValueError:
        return 0


def _plain(text: object, limit: int) -> str:
    plain = _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", str(text or "")))).strip()
    if len(plain) <= limit:
        return plain
    cut = plain[:limit].rsplit(" ", 1)[0]
    return cut.rstrip(" ,.;:") + "…"


def _published(entry) -> str:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return ""
    try:
        return _dt.datetime(*parsed[:6], tzinfo=_dt.timezone.utc).isoformat()
    except (TypeError, ValueError):
        return ""


def parse_feed(url: str, body: bytes) -> Optional[FeedInfo]:
    """Parse a podcast feed; None when it is not one (no audio anywhere).

    Episodes come back newest first, only those with an audio enclosure
    and a publish date."""
    import feedparser

    parsed = feedparser.parse(body)
    feed = parsed.get("feed") or {}
    image = ""
    img = feed.get("image") or {}
    if isinstance(img, dict):
        image = img.get("href") or img.get("url") or ""
    episodes: List[OutsideEpisode] = []
    for entry in parsed.get("entries") or []:
        audio = None
        for enc in entry.get("enclosures") or []:
            kind = str(enc.get("type") or "")
            href = str(enc.get("href") or "")
            if href and (kind.startswith("audio/") or kind.startswith("video/")
                         or re.search(r"\.(mp3|m4a|aac|ogg|opus|mp4)(\?|$)", href, re.I)):
                audio = enc
                break
        published = _published(entry)
        if audio is None or not published:
            continue
        # Kept as the publisher wrote it, http included: an https rewrite
        # of a host with no certificate would be a dead link.
        href = str(audio.get("href"))
        try:
            length = int(audio.get("length") or 0)
        except (TypeError, ValueError):
            length = 0
        ep_image = ""
        if isinstance(entry.get("image"), dict):
            ep_image = entry["image"].get("href") or ""
        guid = str(entry.get("id") or entry.get("guid") or href)
        episodes.append(OutsideEpisode(
            guid=guid[:300],
            title=_plain(entry.get("title"), 200) or "New episode",
            audio_url=href,
            audio_type=str(audio.get("type") or "audio/mpeg"),
            audio_bytes=max(0, length),
            published=published,
            duration_seconds=_duration_seconds(entry.get("itunes_duration")),
            description=_plain(entry.get("summary") or entry.get("description"),
                               DESCRIPTION_MAX),
            link=str(entry.get("link") or ""),
            image=ep_image,
        ))
    if not episodes and not feed.get("title"):
        return None
    episodes.sort(key=lambda e: e.published, reverse=True)
    return FeedInfo(url=url, title=_plain(feed.get("title"), PODCAST_TITLE_MAX),
                    author=_plain(feed.get("author") or feed.get("itunes_author"), 120),
                    image=image, episodes=episodes)


def fetch_feed_bytes(url: str, *, etag: str = "", last_modified: str = "",
                     timeout: int = FEED_TIMEOUT_S) -> Tuple[Optional[bytes], dict]:
    """GET a feed with the cache validators. Returns (body or None on 304,
    response headers). Raises on any other failure; the body is capped at
    FEED_MAX_BYTES."""
    import requests

    headers = {"User-Agent": USER_AGENT,
               "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.5"}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    with requests.get(url, headers=headers, timeout=timeout, stream=True,
                      allow_redirects=True) as resp:
        if resp.status_code == 304:
            return None, dict(resp.headers)
        resp.raise_for_status()
        chunks, size = [], 0
        for chunk in resp.iter_content(64 * 1024):
            size += len(chunk)
            if size > FEED_MAX_BYTES:
                raise ValueError(f"feed over {FEED_MAX_BYTES // (1024 * 1024)} MB")
            chunks.append(chunk)
        return b"".join(chunks), dict(resp.headers)


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "?").lower()


def read_feeds(
    urls: Iterable[str],
    *,
    now: Optional[_dt.datetime] = None,
    cache_get: Optional[Callable[[str], Optional[dict]]] = None,
    cache_put: Optional[Callable[[str, dict], None]] = None,
    fetch: Callable[..., Tuple[Optional[bytes], dict]] = fetch_feed_bytes,
) -> Dict[str, FeedInfo]:
    """Read every unique feed once. *cache_get*/*cache_put* read and write
    the shared cache (R2 in production; None in a dry run). A feed that
    fails is left out — its followers simply get nothing new from it today."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    out: Dict[str, FeedInfo] = {}
    for url in sorted({u for u in urls if u}):
        key = f"{CACHE_PREFIX}/{feed_key(url)}.json"
        cached = None
        if cache_get is not None:
            try:
                cached = cache_get(key)
            except Exception:  # noqa: BLE001 — a cache miss is not a failure
                cached = None
        if cached and cached.get("url") == url:
            try:
                fetched = _dt.datetime.fromisoformat(str(cached.get("fetched_at")))
            except ValueError:
                fetched = None
            if fetched and now - fetched < _dt.timedelta(hours=FEED_REFRESH_HOURS):
                out[url] = _info_from_cache(cached)
                continue
        try:
            body, headers = fetch(
                url, etag=str((cached or {}).get("etag") or ""),
                last_modified=str((cached or {}).get("last_modified") or ""))
        except Exception as exc:  # noqa: BLE001 — one feed never sinks the batch
            logger.warning("outside podcast: %s unreadable (%s)", _host(url), exc)
            if cached and cached.get("url") == url:
                out[url] = _info_from_cache(cached)
            continue
        if body is None and cached:
            info = _info_from_cache(cached)
        else:
            try:
                info = parse_feed(url, body or b"")
            except Exception as exc:  # noqa: BLE001 — Dec 21 2026: a parse
                # failure (or a missing feedparser) cost every member their
                # edition; one unreadable feed never sinks the batch.
                logger.warning("outside podcast: %s unparseable (%s)", _host(url), exc)
                if cached and cached.get("url") == url:
                    out[url] = _info_from_cache(cached)
                continue
            if info is None:
                logger.warning("outside podcast: %s is not a podcast feed", _host(url))
                continue
        out[url] = info
        if cache_put is not None:
            lower = {k.lower(): v for k, v in (headers or {}).items()}
            try:
                cache_put(key, {
                    "url": url, "fetched_at": now.isoformat(),
                    "etag": lower.get("etag", ""),
                    "last_modified": lower.get("last-modified", ""),
                    "title": info.title, "author": info.author, "image": info.image,
                    "episodes": [e.to_dict() for e in info.episodes[:CACHE_EPISODES]],
                })
            except Exception as exc:  # noqa: BLE001
                logger.warning("outside podcast: cache write failed (%s)", exc)
    logger.info("outside podcasts: %d feed(s) read", len(out))
    return out


def _info_from_cache(cached: dict) -> FeedInfo:
    eps = []
    for e in cached.get("episodes") or []:
        try:
            eps.append(OutsideEpisode(**{k: e[k] for k in OutsideEpisode.__dataclass_fields__
                                         if k in e}))
        except TypeError:
            continue
    return FeedInfo(url=str(cached.get("url") or ""), title=str(cached.get("title") or ""),
                    author=str(cached.get("author") or ""),
                    image=str(cached.get("image") or ""), episodes=eps)


# ---------------------------------------------------------------------------
# What a member gets today
# ---------------------------------------------------------------------------

def _parse_iso(value: str) -> Optional[_dt.datetime]:
    try:
        when = _dt.datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=_dt.timezone.utc)


def deliver(
    podcasts: Sequence[OutsidePodcast],
    feeds: Dict[str, FeedInfo],
    state: Optional[dict],
    target_date: _dt.date,
    *,
    now: Optional[_dt.datetime] = None,
) -> Tuple[dict, List[dict]]:
    """Add today's new outside episodes to the member's state.

    *state* is ``episodes.json``'s ``outside`` object: ``{"rows": [...],
    "seen": {feed_key: last_delivered_published_iso}}``. Returns (new state,
    the rows added today). Rows older than KEEP_DAYS and rows of podcasts the
    member no longer follows are dropped."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    state = dict(state or {})
    rows: List[dict] = list(state.get("rows") or [])
    seen: Dict[str, str] = dict(state.get("seen") or {})
    following = {feed_key(p.url): p for p in podcasts}
    oldest = target_date - _dt.timedelta(days=KEEP_DAYS - 1)
    rows = [r for r in rows if r.get("feed") in following
            and str(r.get("date") or "") >= oldest.isoformat()]
    seen = {k: v for k, v in seen.items() if k in following}
    have = {(r.get("feed"), r.get("guid")) for r in rows}
    added: List[dict] = []
    for p in podcasts:
        info = feeds.get(p.url)
        if info is None:
            continue
        fk = feed_key(p.url)
        last = _parse_iso(seen.get(fk, "")) if seen.get(fk) else None
        floor = last or (now - _dt.timedelta(days=FIRST_LOOKBACK_DAYS))
        fresh = []
        for ep in info.episodes:
            pub = _parse_iso(ep.published)
            if pub is None or pub <= floor or pub > now + _dt.timedelta(hours=1):
                continue
            if (fk, ep.guid) in have:
                continue
            fresh.append(ep)
        fresh = fresh[:EPISODES_PER_SHOW_PER_DAY]
        for ep in fresh:
            row = {"feed": fk, "date": target_date.isoformat(),
                   "show": info.title or p.title or _host(p.url),
                   "show_image": info.image, "author": info.author,
                   **ep.to_dict()}
            rows.append(row)
            added.append(row)
            have.add((fk, ep.guid))
        newest = max((e.published for e in info.episodes if e.published), default="")
        if newest and (not seen.get(fk) or newest > seen[fk]):
            # Advance even when nothing was delivered (first add, all old):
            # the next build waits for a genuinely new episode.
            seen[fk] = newest
    state["rows"] = rows
    state["seen"] = seen
    return state, added


def ordered_rows(podcasts: Sequence[OutsidePodcast], rows: Iterable[dict]
                 ) -> List[Tuple[dict, str, int]]:
    """(row, position, rank) for every row of a podcast still followed, in
    the member's order. Rank counts within the position, from 0."""
    order = {feed_key(p.url): (i, p.position) for i, p in enumerate(podcasts)}
    kept = [r for r in rows if r.get("feed") in order]
    kept.sort(key=lambda r: (order[r["feed"]][0], str(r.get("published") or "")))
    ranks: Dict[str, int] = {}
    out = []
    for r in kept:
        pos = order[r["feed"]][1]
        out.append((r, pos, ranks.get(pos, 0)))
        ranks[pos] = ranks.get(pos, 0) + 1
    return out


def item_pub_date(date_iso: str, position: str, rank: int,
                  edition_hour: int = 8) -> _dt.datetime:
    """The pubDate that puts an outside item in its place around the
    edition's (``edition_hour`` UTC on the same date — what
    build_personal_feed_xml gives every edition). Apps list newest first,
    so "before" items are a minute apart ABOVE the edition, in the member's
    order from the top, and "after" items a minute apart below it."""
    try:
        base = _dt.datetime.fromisoformat(date_iso).replace(
            hour=edition_hour, tzinfo=_dt.timezone.utc)
    except ValueError:
        base = _dt.datetime.now(_dt.timezone.utc)
    if position == "before":
        return base + _dt.timedelta(minutes=PODCASTS_MAX + 1 - rank)
    return base - _dt.timedelta(minutes=1 + rank)


def item_guid(token: str, row: dict) -> str:
    """Stable per member and episode, so a rebuild never re-notifies."""
    digest = hashlib.sha1(f"{row.get('feed')}|{row.get('guid')}".encode("utf-8")
                          ).hexdigest()[:16]
    return f"personal-{token[:8]}-pod-{digest}"


def mira_lines(podcasts: Sequence[OutsidePodcast], added: Iterable[dict]) -> List[str]:
    """One line per outside episode new in the feed today, for the links
    prompt: where it sits and what it is. Titles are the publisher's."""
    order = {feed_key(p.url): p.position for p in podcasts}
    lines = []
    for r in added:
        where = ("just above this edition" if order.get(r.get("feed")) == "before"
                 else "right after this edition")
        lines.append(f'{r.get("show")}: "{r.get("title")}" — {where} in their feed')
    return lines


def state_json(state: dict) -> str:
    return json.dumps(state, sort_keys=True)
