"""RSS feed fetching for the podcast generation pipeline.

Provides:
  - fetch_rss_articles(): fetch, filter, and deduplicate articles from RSS feeds
"""

import datetime
import html
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from typing import Dict, List, Optional, Tuple

import requests
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from engine.utils import (
    DEFAULT_HEADERS,
    HTTP_TIMEOUT_SECONDS,
    remove_similar_items,
)
from engine.article_dates import (
    DATE_SOURCE_FEED as _DATE_SOURCE_FEED,
    DATE_SOURCE_INDEX as _DATE_SOURCE_INDEX,
    DATE_SOURCE_MODEL as _DATE_SOURCE_MODEL,
    DATE_SOURCE_UNKNOWN as _DATE_SOURCE_UNKNOWN,
    DATE_SOURCE_URL_PATH as _DATE_SOURCE_URL_PATH,
    DATE_SOURCE_X_POST as _DATE_SOURCE_X_POST,
    parse_date_token as _parse_date_token,
    too_old as _date_too_old,
)


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# HTML stripping helper
# ---------------------------------------------------------------------------

def _strip_html(text: str) -> str:
    """Strip HTML tags and collapse whitespace to produce plain text.

    Google News RSS feeds (and some Reddit feeds) return HTML in the
    description field. This cleans it to plain text.
    """
    if not text or "<" not in text:
        return text
    clean = re.sub(r"<[^>]+>", " ", text)
    # Dec 8 2026: every entity is DECODED. The hand-written list deleted
    # numeric ones ("Tesla&#8217;s" -> "Teslas", "&#8212;" -> nothing) and
    # left &quot; / &#x27; in the prompt and the stored body.
    clean = html.unescape(clean).replace("\xa0", " ")
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean


def _entry_body_text(entry) -> str:
    """Plain text of a feed entry's BODY (``content:encoded``), or ``""``.

    feedparser exposes ``content:encoded`` as ``entry.content[0].value``;
    the fetcher historically read only ``description``/``summary`` (the
    teaser), so a campaign blog post arrived as one line. Returned only
    when it is longer than the description — otherwise there is nothing
    the teaser did not already say.
    """
    try:
        contents = entry.get("content") or []
    except Exception:  # noqa: BLE001 — feedparser quirks never break a feed
        return ""
    best = ""
    for item in contents:
        value = ""
        try:
            value = (item.get("value") if isinstance(item, dict) else getattr(item, "value", "")) or ""
        except Exception:  # noqa: BLE001
            value = ""
        if len(value) > len(best):
            best = value
    if not best:
        return ""
    text = _strip_html(best) if "<" in best else re.sub(r"\s+", " ", best).strip()
    desc = entry.get("description", "") or entry.get("summary", "") or ""
    desc_text = _strip_html(desc) if "<" in desc else desc.strip()
    return text if len(text) > len(desc_text) + 40 else ""


# ---------------------------------------------------------------------------
# Source name mapping
# ---------------------------------------------------------------------------

_SOURCE_MAP: List[tuple] = [
    # Google News (must precede generic patterns)
    ("news.google.com", "Google News"),
    # Reddit — specific subreddits first, then generic fallback
    # (must precede generic patterns like "longevity", "science", etc.)
    ("reddit.com/r/teslamotors", "r/teslamotors"),
    ("reddit.com/r/electricvehicles", "r/electricvehicles"),
    ("reddit.com/r/teslainvestorsclub", "r/teslainvestorsclub"),
    ("reddit.com/r/environment", "r/environment"),
    ("reddit.com/r/climate", "r/climate"),
    ("reddit.com/r/britishcolumbia", "r/britishcolumbia"),
    ("reddit.com/r/spacex", "r/spacex"),
    ("reddit.com/r/space", "r/space"),
    ("reddit.com/r/astronomy", "r/astronomy"),
    ("reddit.com/r/longevity", "r/longevity"),
    ("reddit.com/r/science", "r/science"),
    ("reddit.com/r/biotech", "r/biotech"),
    ("reddit.com/r/worldnews", "r/worldnews"),
    ("reddit.com/r/news", "r/news"),
    ("reddit.com/r/geopolitics", "r/geopolitics"),
    ("reddit.com/r/machinelearning", "r/MachineLearning"),
    ("reddit.com/r/localllama", "r/LocalLLaMA"),
    ("reddit.com/r/artificial", "r/artificial"),
    ("reddit.com/r/chatgpt", "r/ChatGPT"),
    ("reddit.com/r/canadianinvestor", "r/CanadianInvestor"),
    ("reddit.com/r/investing", "r/investing"),
    ("reddit.com/r/stocks", "r/stocks"),
    ("reddit.com/r/personalfinancecanada", "r/PersonalFinanceCanada"),
    ("reddit.com", "Reddit"),
    # Space / Astronomy
    ("nasa.gov", "NASA"),
    ("space.com", "Space.com"),
    ("spaceflightnow", "Spaceflight Now"),
    ("spacenews.com", "SpaceNews"),
    ("astronomy.com", "Astronomy Magazine"),
    ("skyandtelescope", "Sky & Telescope"),
    ("universetoday", "Universe Today"),
    ("esa.int", "European Space Agency"),
    ("roscosmos", "Roscosmos"),
    ("jaxa.jp", "JAXA"),
    ("spacex.com", "SpaceX"),
    ("blueorigin", "Blue Origin"),
    # Science / Medicine
    ("nature.com", "Nature"),
    ("science.org", "Science"),
    ("cell.com", "Cell"),
    ("newscientist", "New Scientist"),
    ("scientificamerican", "Scientific American"),
    ("sciencedaily", "Science Daily"),
    ("sciencenews", "Science News"),
    ("quantamagazine", "Quanta Magazine"),
    ("technologyreview", "MIT Technology Review"),
    ("the-scientist", "The Scientist"),
    # Health / Longevity
    ("longevity", "Longevity Technology"),
    ("lifespan.io", "Lifespan.io"),
    ("healthline", "Healthline"),
    ("medicalnewstoday", "Medical News Today"),
    ("statnews", "STAT News"),
    ("nih.gov", "NIH"),
    ("cdc.gov", "CDC"),
    ("who.int", "WHO"),
    ("fda.gov", "FDA"),
    ("thelancet", "The Lancet"),
    ("jamanetwork", "JAMA"),
    ("nejm", "New England Journal of Medicine"),
    ("bmj.com", "BMJ"),
    ("harvard", "Harvard"),
    ("mayo", "Mayo Clinic"),
    # Finance / Investing
    ("financialpost.com", "Financial Post"),
    ("bnnbloomberg.ca", "BNN Bloomberg"),
    ("theglobeandmail.com", "Globe and Mail"),
    ("moneysense.ca", "MoneySense"),
    ("wealthsimple.com", "Wealthsimple"),
    ("youngandthrifty.ca", "Young and Thrifty"),
    ("finance.yahoo.com", "Yahoo Finance"),
    ("investopedia.com", "Investopedia"),
    ("fool.com", "Motley Fool"),
    ("marketwatch.com", "MarketWatch"),
    ("bankofcanada.ca", "Bank of Canada"),
    ("benzinga.com", "Benzinga"),
    ("finextra.com", "Finextra"),
    ("etfdb.com", "ETF Database"),
    ("etf.com", "ETF.com"),
    ("cointelegraph.com", "CoinTelegraph"),
    ("seekingalpha.com", "Seeking Alpha"),
    ("morningstar.com", "Morningstar"),
    # News / General
    ("reuters.com", "Reuters"),
    ("apnews.com", "AP News"),
    ("bbc.com", "BBC"),
    ("npr.org", "NPR"),
    ("cnbc.com", "CNBC"),
    ("bloomberg.com", "Bloomberg"),
    ("nytimes.com", "New York Times"),
    ("washingtonpost.com", "Washington Post"),
    ("theguardian.com", "The Guardian"),
    ("aljazeera.com", "Al Jazeera"),
    ("foxnews.com", "Fox News"),
    # Tesla-specific
    ("electrek.co", "Electrek"),
    ("teslarati.com", "Teslarati"),
    ("insideevs.com", "InsideEVs"),
    ("tesmanian.com", "Tesmanian"),
    ("notateslaapp.com", "Not a Tesla App"),
    ("torquenews.com", "Torque News"),
    ("cleantechnica.com", "CleanTechnica"),
]


def _get_source_name(feed_url: str, feed_title: str = "Unknown") -> str:
    """Map a feed URL to a human-readable source name."""
    url_lower = feed_url.lower()
    for pattern, name in _SOURCE_MAP:
        if pattern in url_lower:
            return name
    return feed_title if feed_title != "Unknown" else "Unknown"


def _publisher_from_entry(entry, title: str = "") -> Optional[str]:
    """Recover the real publisher for a Google News aggregated item.

    Google News RSS carries the original outlet in the per-item ``<source>``
    element (feedparser → ``entry.source.title``) and appends it to the
    headline as ``Headline - Publisher``. Surfacing it keeps sourcing
    transparent — digests/blogs cite the actual outlet ("Space.com") instead
    of the opaque "Google News" redirect, even when the redirect URL can't be
    resolved from CI egress. Returns None when no reliable publisher is found.
    """
    src = entry.get("source") if hasattr(entry, "get") else None
    if isinstance(src, dict):
        t = (src.get("title") or "").strip()
        if t:
            return t
    # Fallback: parse the trailing " - Publisher" Google News appends. Guard
    # against grabbing a headline clause: publisher names are short and the
    # split must leave a non-trivial headline in front.
    title = title or (entry.get("title", "") if hasattr(entry, "get") else "")
    if " - " in title:
        head, _, cand = title.rpartition(" - ")
        cand = cand.strip()
        if cand and len(cand) <= 40 and len(head.strip()) >= 15:
            return cand
    return None


# ---------------------------------------------------------------------------
# Date parsing
# ---------------------------------------------------------------------------

# /YYYY/MM/ or /YYYY/MM/DD/ inside a publisher URL path (WordPress-style
# permalinks, most newspapers) — parsed by engine.article_dates.url_path_date
# (year bounded so a numeric slug can't masquerade as a date).
_URL_DATE_SLACK = datetime.timedelta(days=1)


def _url_path_date(url: str) -> Optional[datetime.datetime]:
    """Publication date implied by a dated URL path, as a UTC datetime.

    A month-only path (``/2024/08/``) resolves to the LAST day of that
    month so the check below can only ever call an article stale when
    every day of its month is older than the window — never a false
    positive on a recent month. Returns ``None`` when the URL carries no
    date; callers must treat that as "unknown", not "fresh".
    """
    # A day-dated path is the END of that day, not midnight: the first
    # post-merge Planetterrian run (2026-09-04 07:24 UTC, 24 h window)
    # dropped every STAT News / MIT Tech Review article dated /2026/09/03/
    # because midnight 09-03 sat seven hours before the cutoff. A path date
    # can only ever say "no later than this". Oct 17 2026: the parse lives
    # in engine.article_dates (the one owner of an article's date) so the
    # stale gate reads the same date this fetch filter does.
    from engine.article_dates import url_path_date

    return url_path_date(url)


def _parse_entry_date(entry) -> Optional[datetime.datetime]:
    """Extract a UTC datetime from a feedparser entry."""
    for attr in ("published_parsed", "updated_parsed"):
        parsed = getattr(entry, attr, None)
        if parsed:
            try:
                return datetime.datetime(
                    *parsed[:6], tzinfo=datetime.timezone.utc
                )
            except (ValueError, TypeError):
                pass
    return None


#: A feed stamp that names a day and no time (Nature's ``<dc:date>2026-12-16``).
_DAY_ONLY_STAMP_RE = re.compile(r"\s*\d{4}-\d{2}-\d{2}\s*$")


def _latest_possible_time(entry, parsed: datetime.datetime) -> datetime.datetime:
    """The latest moment *entry* can have been published, for the window check.

    Dec 25 2026: a day-only stamp parses as midnight. The Nature journals
    publish in the afternoon, so a paper stamped Wednesday read as 34 hours
    old at Thursday's 10:02 UTC run and had not been published at Wednesday's:
    no daily show could ever see it (Nature, Dec 16: 57 items out, one fetched
    next morning). Read as the END of its day, like a day-dated URL path
    (:func:`_url_path_date`). The article keeps the feed's own date.
    """
    # The same field, in the same order, that _parse_entry_date read.
    used = "published" if getattr(entry, "published_parsed", None) else "updated"
    stamp = entry.get(used) or ""
    if _DAY_ONLY_STAMP_RE.match(str(stamp)):
        return parsed + datetime.timedelta(days=1) - datetime.timedelta(seconds=1)
    return parsed


# ---------------------------------------------------------------------------
# Retry-wrapped HTTP helper
# ---------------------------------------------------------------------------

# Reddit throttles spoofed browser User-Agents from cloud/CI egress IPs
# hard (their API guidelines require a unique, descriptive UA). The
# generic Chrome UA in DEFAULT_HEADERS drew 429s on r/spacex,
# r/electricvehicles, and r/teslainvestorsclub across the July 21 2026
# runs. Send the descriptive UA Reddit asks for on reddit.com hosts only —
# every other feed keeps the browser UA (some publishers block bot-looking
# agents, the opposite failure mode).
_REDDIT_HEADERS = {
    **DEFAULT_HEADERS,
    "User-Agent": "nerranetwork-rss/1.0 (podcast news fetcher; https://nerranetwork.com)",
}


def _headers_for_url(url: str) -> dict:
    try:
        from urllib.parse import urlparse
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        host = ""
    if host == "reddit.com" or host.endswith(".reddit.com"):
        return _REDDIT_HEADERS
    return DEFAULT_HEADERS


# Per-host pacing (Nov 25 2026). The feeds of one show are fetched from a
# thread pool, so a show with five subreddits sent five requests to Reddit
# in the same second from one runner address, and Reddit answered 429 to
# most of them (15 of 19 Reddit feeds across eight shows in the week to Nov
# 24; three tenacity attempts two to ten seconds apart did not clear it).
# Requests to a paced host now leave one at a time, ``seconds`` apart.
_HOST_PACING_S = {"reddit.com": 3.0}
_host_pacing_lock = Lock()
_host_last_request: Dict[str, float] = {}
_pacing_sleep = time.sleep
_pacing_clock = time.monotonic


def _paced_host(url: str) -> Optional[str]:
    try:
        from urllib.parse import urlparse
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return None
    for paced in _HOST_PACING_S:
        if host == paced or host.endswith("." + paced):
            return paced
    return None


def _pace_request(url: str) -> float:
    """Wait this request's turn for a paced host; returns the seconds waited."""
    host = _paced_host(url)
    if host is None:
        return 0.0
    gap = _HOST_PACING_S[host]
    with _host_pacing_lock:
        now = _pacing_clock()
        slot = max(now, _host_last_request.get(host, 0.0) + gap) if host in _host_last_request else now
        _host_last_request[host] = slot
    wait = max(0.0, slot - now)
    if wait:
        _pacing_sleep(wait)
    return wait


class ThrottledError(Exception):
    """A feed answered 429/503 — retryable, unlike other HTTP errors."""


class HostRefusedError(requests.RequestException):
    """A paced host has refused enough feeds this run to stop asking it."""


# Host circuit breaker (Dec 1 2026). Pacing did not get Reddit to answer the
# runners: across 60 show runs from Nov 24 to Dec 1, every one of the 51
# Reddit feed requests that reached a verdict ended in a 429 or a 404, and
# not one returned an article. Each refused feed still cost three paced
# attempts with backoff, and the fetch ladder asked again on every widening
# pass (Modern Investing's r/CanadianInvestor was refused three times in one
# run; that show's fetch took 134 s). Once a paced host has REFUSED
# ``_HOST_REFUSAL_LIMIT`` feeds in this process, its remaining feeds are
# skipped at once, logged, and counted as failed like any other dead feed.
# One answer from the host resets the count, so a host that comes back is
# read in full. Refusal = a throttle or an HTTP error status, never a
# timeout or a connection error.
_HOST_REFUSAL_LIMIT = 2
_host_refusals: Dict[str, int] = {}
_host_refusals_lock = Lock()


def _host_refused(host: str) -> bool:
    with _host_refusals_lock:
        return _host_refusals.get(host, 0) >= _HOST_REFUSAL_LIMIT


def _record_host_answer(host: str, *, refused: bool) -> None:
    with _host_refusals_lock:
        if refused:
            _host_refusals[host] = _host_refusals.get(host, 0) + 1
        else:
            _host_refusals[host] = 0


# Statuses that mean "ask again shortly", as opposed to "this feed is
# broken". Retrying a 404 or 403 is pointless; retrying a 429 usually
# works, and until July 28 2026 we did not try at all.
_RETRYABLE_STATUSES = (429, 503)


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=retry_if_exception_type((
        requests.exceptions.ConnectionError,
        requests.exceptions.Timeout,
        ThrottledError,
    )),
    reraise=True,
)
def _fetch_url_with_retry(url: str) -> requests.Response:
    """GET a URL with automatic retry on transient network errors.

    429 is treated as transient. Reddit throttles per-request from cloud
    egress rather than blocking outright — a live probe on 2026-07-28 got
    200 on r/LocalLLaMA and r/SpaceXLounge and 429 on r/space in the same
    second — but the retry predicate only covered connection errors and
    timeouts, so a throttled feed was dropped on the first refusal with no
    second attempt. Backing off and asking again recovers most of them.
    """
    host = _paced_host(url)
    if host is not None and _host_refused(host):
        raise HostRefusedError(
            f"skipped: {host} refused {_HOST_REFUSAL_LIMIT} feeds this run"
        )
    _pace_request(url)
    response = requests.get(url, headers=_headers_for_url(url), timeout=HTTP_TIMEOUT_SECONDS)
    if response.status_code in _RETRYABLE_STATUSES:
        raise ThrottledError(
            f"HTTP {response.status_code} (throttled) for {url}"
        )
    response.raise_for_status()
    return response


def _fetch_feed_url(url: str) -> requests.Response:
    """``_fetch_url_with_retry`` plus the paced-host circuit breaker.

    The breaker counts a feed once, after its retries are spent, so one
    refused feed is one refusal however many attempts it took.
    """
    host = _paced_host(url)
    try:
        response = _fetch_url_with_retry(url)
    except HostRefusedError:
        raise
    except (ThrottledError, requests.HTTPError):
        if host is not None:
            _record_host_answer(host, refused=True)
        raise
    if host is not None:
        _record_host_answer(host, refused=False)
    return response


# ---------------------------------------------------------------------------
# Single-feed fetcher
# ---------------------------------------------------------------------------

def _fetch_single_feed(
    feed_url: str,
    cutoff_time: datetime.datetime,
    keywords: Optional[List[str]],
    problematic_feeds: set,
    problematic_feeds_lock: Lock,
    max_articles: int = 0,
    *,
    label: str = "",
) -> Optional[tuple]:
    """Fetch and parse a single RSS feed.

    Returns ``(feed_url, articles, source_name)`` on success, ``None`` on
    error or if the feed produced no usable articles.
    """
    import feedparser

    try:
        response = _fetch_feed_url(feed_url)
        feed = feedparser.parse(response.content)

        if feed.bozo and feed.bozo_exception:
            # Only skip if the feed produced zero entries — many valid feeds
            # trigger bozo on minor XML issues but still have usable entries.
            if not feed.entries:
                with problematic_feeds_lock:
                    if feed_url not in problematic_feeds:
                        problematic_feeds.add(feed_url)
                        logger.warning(
                            "RSS feed parsing failed (no entries): %s — %s",
                            feed_url,
                            str(feed.bozo_exception)[:100],
                        )
                return None
            else:
                logger.debug(
                    "RSS feed has minor XML issues but %d entries parsed OK: %s",
                    len(feed.entries), feed_url,
                )

        # Prefer the YAML ``label`` (stable, operator-curated). Fall back to
        # the feed's own <title>, treating blank titles as missing — Ep537
        # logged ``Feed : parsed 10 entries`` when WhatsUpTesla's RSS title
        # was an empty string (``.get("title", "Unknown")`` does not help).
        feed_title = (feed.feed.get("title") or "").strip() or "Unknown"
        source_name = (label or "").strip() or _get_source_name(feed_url, feed_title)

        articles: List[Dict] = []
        for entry in feed.entries:
            published_time = _parse_entry_date(entry)

            # Skip articles older than the cutoff
            if published_time and _latest_possible_time(entry, published_time) < cutoff_time:
                continue

            title = entry.get("title", "").strip()
            description = (
                entry.get("description", "").strip()
                or entry.get("summary", "").strip()
            )
            link = entry.get("link", "").strip()
            # Feed BODY (WordPress-class ``content:encoded``). Stored
            # separately so no prompt changes unless a show opts into
            # ``fetch_full_text`` (engine/article_text.py) — the digest
            # listing keeps rendering ``description`` exactly as before.
            content_text = _entry_body_text(entry)

            # Strip HTML from descriptions (Google News, Reddit, etc.)
            if description and "<" in description:
                description = _strip_html(description)
            if title and "<" in title:
                title = _strip_html(title)

            if not title or not link:
                continue

            # Sanitize the URL: strip C0/C1 control characters that have
            # leaked from RSS scrapes (the May 2 Omni View daily had
            # `?ito\x14...` literals in href attributes), and resolve
            # Google News redirect URLs to their canonical publisher
            # form so the email body stays under Gmail's 102 KB clip
            # threshold. Both ops are best-effort — `sanitize_url`
            # returns None on malformed URLs so we drop the article;
            # `resolve_google_news_url` returns the input unchanged on
            # network failure so we ship the redirect rather than
            # nothing.
            from engine.url_utils import (
                is_google_news_url,
                resolve_google_news_url,
                sanitize_url,
            )
            link_clean = sanitize_url(link)
            if not link_clean:
                logger.debug(
                    "Dropping article with malformed URL: %s — %s",
                    title[:60], link[:120],
                )
                continue
            link = resolve_google_news_url(link_clean)
            # Google News search feeds re-surface OLD articles under a
            # fresh index date, and nothing downstream checks the
            # publisher page's own date: SpaceX Ep088 (2026-09-02) led
            # with a two-year-old "Falcon 9 completes 23rd flight, new
            # reuse record" and Ep080 spoke a pre-IPO story ten weeks
            # after the listing (Sep 4 2026 flagship pass). When the
            # resolved publisher URL carries a /YYYY/MM[/DD]/ path older
            # than the fetch window, the feed date is the lie — drop it.
            url_date = _url_path_date(link)
            # A full day of slack on top of the window: the guard exists
            # for the two-year-old and ten-week-old cases, never for an
            # article a few hours either side of the cutoff.
            if url_date is not None and url_date < cutoff_time - _URL_DATE_SLACK:
                logger.info(
                    "Dropping stale article re-surfaced by feed (URL dated %s): %s",
                    url_date.date(), title[:80],
                )
                continue
            # Keep the aggregator URL the feed gave us. The digest
            # prompt sees the article list and the LLM sometimes
            # retypes a URL into its Sources section — a 468-char
            # opaque Google News id is retyped WRONG (Ep001 shipped
            # two that differed from the real one by a single
            # character). `repair_aggregator_urls` maps any such
            # stray back to the publisher URL by matching on this.
            aggregator_url = link_clean if link != link_clean else ""

            # Transparent sourcing: when this is a Google News item (the URL
            # is still a redirect, or the feed itself is Google News), cite the
            # real publisher rather than "Google News", and strip the
            # "Headline - Publisher" suffix Google News appends to titles.
            article_source = source_name
            if is_google_news_url(link) or "google news" in source_name.lower():
                publisher = _publisher_from_entry(entry, title)
                if publisher:
                    article_source = publisher
                    suffix = f" - {publisher}"
                    if title.endswith(suffix):
                        title = title[: -len(suffix)].strip()

            # Keyword filtering (if keywords provided).
            #
            # The keywords MUST be lowercased to match the lowercased text.
            # Until 2026-08-05 they were not, so any keyword carrying a
            # capital letter could never match — 149 of the network's 652
            # keywords (23%), and 55 of Offshore North's 79 (70%), were
            # silently dead. Every proper noun a show is ABOUT is
            # capitalised, so the filter was rejecting exactly the articles
            # it existed to keep: a headline reading "Scott Shawyer and
            # Canada Ocean Racing announce IMOCA programme" was dropped by
            # a show whose first three keywords are those three names.
            # Shows written with all-lowercase keywords (tesla, spacex,
            # fascinating_frontiers, omni_view) were unaffected, which is
            # why this stayed invisible. The web-search path at
            # fetch_web_search_articles has always lowercased correctly —
            # that asymmetry is what confirms this side was the bug.
            if keywords:
                text_lower = (title + " " + description).lower()
                if not any(kw.lower() in text_lower for kw in keywords):
                    continue

            # Sep 30 2026 (network review): an entry with no parseable date
            # used to be stamped with the run clock, which sorted it to
            # the TOP of the prompt and printed today's date beside it —
            # an evergreen page or a re-surfaced old story read as the
            # freshest item of the day. Now: the feed date when there is
            # one (an aggregator's date is an INDEX date and is marked so
            # the page probe re-dates it), else the URL path's date, else
            # NO date at all ("" sorts last and renders no date). The
            # cutoff check above already dropped a URL-dated stale entry.
            _is_aggregated = bool(aggregator_url) or is_google_news_url(link) or (
                "google news" in source_name.lower()
            )
            if published_time is not None:
                _pub_iso = published_time.isoformat()
                _date_source = _DATE_SOURCE_INDEX if _is_aggregated else _DATE_SOURCE_FEED
            elif url_date is not None:
                _pub_iso = url_date.isoformat()
                _date_source = _DATE_SOURCE_URL_PATH
            else:
                _pub_iso = ""
                _date_source = _DATE_SOURCE_UNKNOWN

            articles.append(
                {
                    "title": title,
                    "description": description,
                    "url": link,
                    "source_name": article_source,
                    "published_date": _pub_iso,
                    "date_source": _date_source,
                    "relevance_score": 0.0,
                    "author": entry.get("author", ""),
                    "aggregator_url": aggregator_url,
                    "content_text": content_text,
                }
            )

        # Cap per-feed articles to prevent high-volume feeds (e.g. arXiv)
        # from flooding the pipeline with hundreds of entries.
        if max_articles and len(articles) > max_articles:
            logger.info(
                "Capping %s from %d to %d articles",
                source_name, len(articles), max_articles,
            )
            articles = articles[:max_articles]

        # Visibility: a feed that yields 0 usable articles is ambiguous —
        # it could be blocked/empty (0 entries parsed) or simply filtered
        # out (entries parsed but none matched the recency/keyword filters).
        # The old "Fetched 0 articles" log hid the difference, so a feed
        # silently going dark (Cloudflare block returning an empty body)
        # looked identical to a quiet news day. Surface the parsed count.
        if not articles:
            n_entries = len(feed.entries)
            if n_entries == 0:
                logger.warning(
                    "Feed yielded 0 entries (likely blocked/empty/stale URL): %s",
                    source_name,
                )
            else:
                logger.info(
                    "Feed %s: parsed %d entries but 0 passed recency/keyword "
                    "filters", source_name, n_entries,
                )

        return (feed_url, articles, source_name)

    except requests.RequestException as exc:
        with problematic_feeds_lock:
            if feed_url not in problematic_feeds:
                problematic_feeds.add(feed_url)
                logger.warning(
                    "Network error fetching RSS feed: %s — %s", feed_url, exc
                )
        return None
    except Exception as exc:
        with problematic_feeds_lock:
            if feed_url not in problematic_feeds:
                problematic_feeds.add(feed_url)
                logger.warning(
                    "RSS feed error: %s — %s", feed_url, exc
                )
        return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def fetch_rss_articles(
    feed_urls: List[Dict[str, str]],
    cutoff_hours: int = 24,
    keywords: Optional[List[str]] = None,
    *,
    max_workers: int = 10,
    similarity_threshold: float = 0.85,
    max_articles_per_feed: int = 50,
) -> List[Dict]:
    """Fetch, filter, and deduplicate articles from RSS feeds.

    Parameters
    ----------
    feed_urls:
        List of ``{"url": "...", "label": "..."}`` dicts.
    cutoff_hours:
        Only include articles published within the last *cutoff_hours*.
    keywords:
        If provided, only include articles whose title+description
        contain at least one keyword (case-insensitive).
    max_workers:
        Maximum number of concurrent feed fetches.
    similarity_threshold:
        Threshold for deduplication (0.0–1.0).  Articles above this
        similarity are considered duplicates.
    max_articles_per_feed:
        Maximum number of articles to keep from any single feed.
        Prevents high-volume feeds (e.g. arXiv) from flooding the
        pipeline.  Set to 0 to disable the cap.

    Returns
    -------
    list[dict]
        Deduplicated articles sorted newest-first.  Each dict has keys:
        ``title``, ``description``, ``url``, ``source_name``,
        ``published_date``, ``relevance_score``, ``author``.
    """
    cutoff_time = datetime.datetime.now(
        datetime.timezone.utc
    ) - datetime.timedelta(hours=cutoff_hours)

    urls = [fd["url"] for fd in feed_urls]
    url_labels = {
        fd["url"]: (fd.get("label") or "").strip() for fd in feed_urls
    }
    # Per-feed window override (``window_hours`` on the source): a feed
    # may look FURTHER back than the ladder, never less far. Offshore
    # North reads the campaign's own channels on 30 days while the wider
    # press stays on the ladder.
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    url_cutoffs = {}
    for fd in feed_urls:
        try:
            wh = int(fd.get("window_hours") or 0)
        except (TypeError, ValueError):
            wh = 0
        feed_cutoff = now_utc - datetime.timedelta(hours=wh) if wh > 0 else cutoff_time
        url_cutoffs[fd["url"]] = min(feed_cutoff, cutoff_time)
    # Per-feed cap (``max_articles`` on the source, 0 = the run's own cap): a
    # journal that publishes its week in one day does not take the prompt.
    url_caps = {
        fd["url"]: int(fd.get("max_articles") or 0) or max_articles_per_feed
        for fd in feed_urls
    }
    logger.info("Fetching news from %d RSS feeds...", len(urls))

    all_articles: List[Dict] = []
    problematic_feeds: set = set()
    problematic_feeds_lock = Lock()
    successful_feeds = 0

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_to_url = {
            pool.submit(
                _fetch_single_feed,
                url,
                url_cutoffs.get(url, cutoff_time),
                keywords,
                problematic_feeds,
                problematic_feeds_lock,
                url_caps[url],
                label=url_labels.get(url, ""),
            ): url
            for url in urls
        }
        for future in as_completed(future_to_url):
            result = future.result()
            if result:
                _feed_url, feed_articles, source_name = result
                successful_feeds += 1
                logger.info(
                    "Fetched %d articles from %s",
                    len(feed_articles),
                    source_name,
                )
                all_articles.extend(feed_articles)

    raw_count = len(all_articles)
    failed_feeds = len(problematic_feeds)
    logger.info("Fetched %d total articles from RSS feeds", raw_count)
    if problematic_feeds:
        logger.warning(
            "Skipped %d problematic feed(s): %s",
            len(problematic_feeds),
            ", ".join(sorted(problematic_feeds)),
        )

    if not all_articles:
        logger.warning("No articles found from RSS feeds")
        logger.info(
            "RSS fetch summary: %d feeds attempted, %d succeeded, %d failed, "
            "%d raw articles, 0 after dedup",
            len(urls), successful_feeds, failed_feeds, raw_count,
        )
        return []

    # Deduplicate
    before = len(all_articles)
    articles = remove_similar_items(
        all_articles,
        similarity_threshold=similarity_threshold,
        get_text_func=lambda x: f"{x.get('title', '')} {x.get('description', '')}",
    )
    after = len(articles)
    if before != after:
        logger.info(
            "Removed %d similar/duplicate articles", before - after
        )
    logger.info(
        "RSS fetch summary: %d feeds attempted, %d succeeded, %d failed, "
        "%d raw articles, %d after dedup",
        len(urls), successful_feeds, failed_feeds, raw_count, after,
    )

    # Sort newest first
    articles.sort(key=lambda x: x.get("published_date", ""), reverse=True)

    logger.info("Returning %d unique articles", len(articles))
    return articles


# ---------------------------------------------------------------------------
# X / Twitter account fetcher (via xAI Grok x_search)
# ---------------------------------------------------------------------------

def x_fetch_allowed(
    x_accounts: list,
    x_enabled: bool,
    x_fetch_enabled: Optional[bool] = None,
) -> bool:
    """Whether to fetch X posts as a *content source* for this show.

    Decouples X *sourcing* from X *posting*. A show with curated
    ``x_accounts`` can read them for content even when it never posts to X
    (``x_enabled: false``) — set ``x_fetch_enabled: true`` in its YAML.

    Resolution:
      - no ``x_accounts`` → never fetch.
      - ``x_fetch_enabled`` explicitly set (True/False) → honour it.
      - otherwise default to ``x_enabled`` (preserves the pre-existing
        behaviour where X fetch piggy-backed on the X-posting flag, so
        every other show is byte-for-byte unchanged).
    """
    if not x_accounts:
        return False
    if x_fetch_enabled is not None:
        return bool(x_fetch_enabled)
    return bool(x_enabled)


def rotate_x_accounts(x_accounts: list, per_run: int,
                      today: "datetime.date") -> list:
    """The accounts one run reads when ``x_accounts_per_run`` caps the list.

    Oct 9 2026: every X account is one xAI search call. Rather than cut a
    show's curated list, read ``per_run`` of them each day on a rotation
    seeded by the day number, so the whole list is covered every
    ``ceil(n / per_run)`` days and the same day reads the same accounts on
    a re-run. ``per_run`` of 0 (or at least the list length) reads them all.
    """
    accounts = list(x_accounts or [])
    n = len(accounts)
    if per_run <= 0 or per_run >= n:
        return accounts
    start = (today.toordinal() * per_run) % n
    return [accounts[(start + i) % n] for i in range(per_run)]


def filter_x_posts_on_topic(posts: List[Dict], keywords: Optional[List[str]]) -> List[Dict]:
    """Keep the posts whose headline or text names one of *keywords*.

    For an X account marked ``on_topic_only`` (Nov 19 2026): a broad account
    such as @elonmusk posts about every subject, and before this nothing
    applied the show's keywords to X posts at all — ``fetch_x_posts`` took a
    ``keywords`` argument and never read it. Tesla Ep666-669 put Starship
    catches, a Crisco joke and a reply about catch-arm lubrication in the
    Tesla X Takeover; SpaceX Ep164 aired a Musk post on Hong Kong's birth
    rate. Same substring test as the RSS keyword filter. No keywords = no
    filter (an empty list must never empty the intake).
    """
    kws = [k.lower() for k in (keywords or []) if str(k).strip()]
    if not kws:
        return list(posts)
    kept = []
    for p in posts:
        text = f"{p.get('title') or ''} {p.get('description') or ''} {p.get('text') or ''}".lower()
        if any(k in text for k in kws):
            kept.append(p)
    return kept


def fetch_x_posts(
    x_accounts: list,
    keywords: Optional[List[str]] = None,
    lookback_hours: int = 24,
) -> List[Dict]:
    """Fetch recent posts from X accounts via per-account parallel API calls.

    Each account gets its own Responses API call with
    ``x_search(allowed_x_handles=[handle])``.  Calls run in parallel via
    ThreadPoolExecutor so total wall-clock time ≈ one call.  Results are
    deduped across accounts (same story from two sources → keep first).
    """
    import datetime as _dt
    import os
    from concurrent.futures import ThreadPoolExecutor, as_completed

    if not x_accounts:
        return []

    api_key = (os.getenv("GROK_API_KEY") or os.getenv("XAI_API_KEY") or "").strip()
    if not api_key:
        logger.warning("No GROK_API_KEY — skipping X account fetch")
        return []

    handle_list = ", ".join(f"@{a.handle.lstrip('@')}" for a in x_accounts)
    logger.info("Fetching X posts from %d accounts (%s) via parallel per-account calls ...", len(x_accounts), handle_list)

    from digests.xai_grok import grok_generate_text

    def _fetch_one(account) -> List[Dict]:
        handle = account.handle.lstrip("@")
        label = account.label or f"@{handle}"
        max_posts = getattr(account, "max_posts", 10) or 10
        # 24 renders the exact prompt every daily show has always sent; the
        # weekly shows (Peptides/Longevity) read the week they cover.
        window = f"{int(lookback_hours or 24)} hours"

        prompt = (
            f"Search X/Twitter for the most recent posts from @{handle} "
            f"in the last {window}.\n\n"
            f"Return ONLY a structured list of their posts, formatted exactly like this "
            f"(one block per post, separated by blank lines):\n\n"
            f"POST_TITLE: [A short headline summarizing the post, max 100 chars]\n"
            f"POST_TEXT: [The full text of the post]\n"
            f"POST_URL: [The URL, e.g. https://x.com/{handle}/status/...]\n"
            f"POST_LINK: [The full URL of the article or page the post links "
            f"to, if it links one; otherwise the single word none]\n"
            f"POST_DATE: [The date the post was published, as YYYY-MM-DD]\n\n"
            f"Rules:\n"
            f"- Up to {max_posts} posts maximum\n"
            f"- Only posts from the last {window}\n"
            f"- Skip retweets — only original posts and quote tweets\n"
            f"- SUBSTANTIVE posts only: skip posts that are just emoji, a "
            f"single reaction word, a bare link/photo/video with no text, "
            f"or insults — a post must carry a concrete fact, claim, "
            f"announcement, or observation worth quoting in a news digest\n"
            f"- If no recent posts, return exactly: NO_RECENT_POSTS\n"
            f"- POST_TEXT is the post's own words only: never its view, like, "
            f"repost or reply counts, the author's follower count, or the time "
            f"of day it was posted\n"
            f"- No commentary — just the structured list\n"
        )

        try:
            text, meta = grok_generate_text(
                prompt=prompt,
                enable_x_search=True,
                x_handles=[handle],
                max_turns=5,
                cache_key="nerra-fetch-x",
            )
        except Exception as exc:
            logger.error("X fetch @%s failed: %s — %s", handle, type(exc).__name__, exc)
            return []

        if not text or "NO_RECENT_POSTS" in text:
            logger.info("No recent posts from @%s", handle)
            return []

        now_iso = _dt.datetime.now(_dt.timezone.utc).isoformat()
        labels_map = {handle.lower(): label}
        posts = _parse_x_posts_multi(text, [handle], labels_map, now_iso)

        if not posts:
            logger.warning(
                "X @%s returned %d chars but parser extracted 0 posts. First 300: %s",
                handle, len(text), text[:300].replace("\n", " | "),
            )
            return []

        posts = posts[:max_posts]
        if getattr(account, "on_topic_only", False):
            kept = filter_x_posts_on_topic(
                posts, list(keywords or []) + list(getattr(account, "topic_keywords", []) or []))
            if len(kept) < len(posts):
                logger.info(
                    "X @%s: dropped %d of %d post(s) naming none of the show's "
                    "keywords (on_topic_only)", handle, len(posts) - len(kept), len(posts),
                )
            posts = kept
        logger.info("X @%s: %d posts fetched", handle, len(posts))
        return posts

    # Run all account fetches in parallel
    all_posts: List[Dict] = []
    with ThreadPoolExecutor(max_workers=min(len(x_accounts), 5)) as pool:
        futures = {pool.submit(_fetch_one, acc): acc for acc in x_accounts}
        for future in as_completed(futures):
            try:
                posts = future.result(timeout=60)
                all_posts.extend(posts)
            except Exception as exc:
                acc = futures[future]
                logger.error("X fetch @%s timed out or crashed: %s", acc.handle, exc)

    # X-to-X dedup: if two accounts post about the same story, keep the first
    from engine.utils import calculate_similarity
    deduped: List[Dict] = []
    for p in all_posts:
        p_title = (p.get("title") or "")[:200]
        is_dup = any(
            calculate_similarity(p_title, d.get("title", "")[:200]) >= 0.65
            for d in deduped
        ) if p_title else False
        if is_dup:
            logger.info("X-to-X dedup: dropped '%s' (dup of earlier X post)", p_title[:60])
        else:
            deduped.append(p)
    all_posts = deduped

    if all_posts:
        by_author: Dict[str, list] = {}
        for p in all_posts:
            by_author.setdefault(p.get("author", "?"), []).append(p)
        breakdown = ", ".join(f"{a}: {len(ps)}" for a, ps in sorted(by_author.items()))
        logger.info("X fetch: %d posts total (%s)", len(all_posts), breakdown)
    else:
        logger.error("X fetch produced 0 posts from %d account(s)", len(x_accounts))

    return all_posts


def _parse_x_posts_multi(
    text: str,
    handles: List[str],
    labels: Dict[str, str],
    now_iso: str,
) -> List[Dict]:
    """Parse X posts from LLM response — handles multiple output formats.

    Tries structured POST_AUTHOR/POST_TITLE/POST_URL blocks first, then
    falls back to extracting any x.com/*/status/* URLs with surrounding text.
    """

    # --- Attempt 1: structured POST_TITLE/POST_URL blocks ---
    posts = _parse_structured_blocks(text, handles, labels, now_iso)
    if posts:
        return posts

    # --- Attempt 2: extract any x.com status URLs with context ---
    posts = _parse_url_extraction(text, handles, labels, now_iso)
    if posts:
        logger.info("Fallback URL parser extracted %d posts from response", len(posts))
    return posts


def _parse_structured_blocks(
    text: str,
    handles: List[str],
    labels: Dict[str, str],
    now_iso: str,
) -> List[Dict]:
    """Parse POST_AUTHOR/POST_TITLE/POST_TEXT/POST_URL blocks."""
    import re

    posts: List[Dict] = []
    blocks = re.split(r"(?=POST_(?:AUTHOR|TITLE)\s*:)", text.strip())
    # Lowercased like a POST_AUTHOR line below and like every caller's
    # ``labels`` keys. Dec 8 2026: the live path never asks for POST_AUTHOR,
    # so a YAML handle with a capital ("BBCAfrica", "Teslarati") missed its
    # curated label and the post was credited to the raw "@BBCAfrica".
    current_author = handles[0].lower() if handles else "unknown"

    for block in blocks:
        block = block.strip()
        if not block:
            continue

        author_m = re.search(r"POST_AUTHOR\s*:\s*@?(\S+)", block)
        if author_m:
            current_author = author_m.group(1).strip().lower()
            if "POST_TITLE" not in block:
                continue

        title_m = re.search(r"POST_TITLE\s*:\s*(.+?)(?:\n|$)", block)
        text_m = re.search(r"POST_TEXT\s*:\s*(.+?)(?=POST_URL|POST_AUTHOR|\Z)", block, re.DOTALL)
        url_m = re.search(r"POST_URL\s*:\s*(https?://\S+)", block)
        link_m = re.search(r"POST_LINK\s*:\s*(https?://\S+)", block)
        date_m = re.search(r"POST_DATE\s*:\s*(.+?)(?:\n|$)", block)

        title = title_m.group(1).strip() if title_m else ""
        desc = text_m.group(1).strip() if text_m else ""

        if not url_m:
            continue
        url = url_m.group(1).strip()

        if not title and not desc:
            continue

        label = labels.get(current_author, f"@{current_author}")
        posts.append(_x_post_entry(
            title=title, desc=desc, url=url,
            link=link_m.group(1) if link_m else "",
            post_date=date_m.group(1) if date_m else "",
            label=label, handle=current_author, now_iso=now_iso,
        ))

    return posts


def _x_post_entry(
    *, title: str, desc: str, url: str, link: str, post_date: str,
    label: str, handle: str, now_iso: str,
) -> Dict:
    """One X post as an article dict — the ONE builder both parsers use.

    Sep 30 2026 (network review): ``_parse_x_posts`` learned on Sep 23 to
    credit a newsroom's post to the ARTICLE it links (``POST_LINK``), but
    the live fetch path (``fetch_x_posts`` → ``_parse_x_posts_multi`` →
    ``_parse_structured_blocks``) never called it, so no post was ever
    ``x_linked`` in production: every ``linked_only`` desk dropped 100% of
    its posts (``x_posts_dropped_unlinked`` 4-8 = all of them) and the
    six-outlets-credited-to-x.com defect the fix was written for stayed.
    Both parsers now build the entry here.

    Dates: the post's date is what the model REPORTED (``date_source``
    ``x_post``), never the run clock; a post the model does not date is
    undated. A linked article whose URL path dates it outside the window
    is not promoted — the post stays a post (and ``linked_only`` drops it),
    because a fresh post about a two-year-old explainer is not a fresh
    article. ``now_iso`` is kept for the legacy call shape only.
    """
    link = (link or "").strip().rstrip(".,)")
    if link and _X_POST_HOSTS_RE.match(link):
        link = ""
    link_date = _url_path_date(link) if link else None
    link_stale = link_date is not None and _date_too_old(link_date, max_age_hours=72)
    if link_stale:
        logger.info(
            "X post from @%s links an article dated %s — not credited as a "
            "fresh source: %s", handle, link_date.date(), (title or desc)[:80],
        )
        link = ""
    when = _parse_date_token(post_date)
    # Oct 10 2026: engagement counts are search metadata, not the post —
    # Tesla Ep629 aired "with eighteen views" three times. Removed here so
    # no prompt ever sees them (engine.listener_noise also guards the text
    # that ships).
    from engine.listener_noise import strip_engagement_noise
    from engine.titles import X_ITEM_TITLE_MAX, clip_words
    title = strip_engagement_noise(title or "")[0].strip()
    desc = strip_engagement_noise(desc or "")[0].strip()
    # Nov 3 2026: a whole post is never a heading — the title is clipped
    # word-safe through engine.titles (the one owner of every limit); the
    # post's full text stays in ``description`` for the item body.
    return {
        "title": clip_words(title or desc, X_ITEM_TITLE_MAX),
        "description": desc,
        "url": link or url,
        "x_url": url,
        "source_name": f"{label} (X)" if not link else label,
        "published_date": when.isoformat() if when is not None else "",
        "date_source": _DATE_SOURCE_X_POST if when is not None else _DATE_SOURCE_UNKNOWN,
        "relevance_score": 0.7,
        "author": f"@{handle}",
        "source_kind": "x_post",
        "x_linked": bool(link),
    }


def _parse_url_extraction(
    text: str,
    handles: List[str],
    labels: Dict[str, str],
    now_iso: str,
) -> List[Dict]:
    """Fallback: extract x.com/*/status/* URLs and nearby text as posts."""
    import re

    posts: List[Dict] = []
    seen_urls: set = set()

    for m in re.finditer(r"https?://(?:x\.com|twitter\.com)/(\w+)/status(?:es)?/(\d+)\S*", text):
        url = m.group(0).split(")")[0].rstrip(".,;")
        if url in seen_urls:
            continue
        seen_urls.add(url)

        author_handle = m.group(1).lower()

        # Extract surrounding text as description (100 chars before, 200 after)
        start = max(0, m.start() - 150)
        end = min(len(text), m.end() + 300)
        context = text[start:end]

        # Try to extract a meaningful line near the URL
        lines = context.split("\n")
        desc_parts = []
        for line in lines:
            stripped = line.strip().strip("-*•#>").strip()
            if stripped and "http" not in stripped and len(stripped) > 15:
                desc_parts.append(stripped)
        desc = " ".join(desc_parts[:3])[:300] if desc_parts else ""
        # Nov 3 2026: the heading is clipped through engine.titles, never a
        # slice (the same rule as ``_x_post_entry``).
        from engine.titles import X_ITEM_TITLE_MAX, clip_words
        title = clip_words(desc, X_ITEM_TITLE_MAX) if desc else f"Post by @{author_handle}"

        label = labels.get(author_handle, f"@{author_handle}")
        # Sep 30 2026: a post the fallback parser could not date is undated,
        # never stamped with the run clock (``now_iso`` kept for the call shape).
        posts.append({
            "title": title,
            "description": desc,
            "url": url,
            "x_url": url,
            "source_name": f"{label} (X)",
            "published_date": "",
            "date_source": _DATE_SOURCE_UNKNOWN,
            "relevance_score": 0.7,
            "author": f"@{author_handle}",
            "source_kind": "x_post",
            "x_linked": False,
        })

    return posts


def _parse_x_posts(
    text: str,
    handle: str,
    label: str,
    now_iso: str,
) -> List[Dict]:
    """Parse structured POST_TITLE/POST_TEXT/POST_URL blocks from Grok output."""
    import re

    posts: List[Dict] = []
    # Split on POST_TITLE to find individual post blocks
    blocks = re.split(r"(?=POST_TITLE\s*:)", text.strip())

    for block in blocks:
        block = block.strip()
        if not block.startswith("POST_TITLE"):
            continue

        title_m = re.search(r"POST_TITLE\s*:\s*(.+?)(?:\n|$)", block)
        text_m = re.search(r"POST_TEXT\s*:\s*(.+?)(?=POST_URL|\Z)", block, re.DOTALL)
        url_m = re.search(r"POST_URL\s*:\s*(https?://\S+)", block)
        link_m = re.search(r"POST_LINK\s*:\s*(https?://\S+)", block)

        title = title_m.group(1).strip() if title_m else ""
        desc = text_m.group(1).strip() if text_m else ""

        if not url_m:
            logger.debug(
                "Dropping X post with no real URL from @%s: %s",
                handle, (title or desc)[:60],
            )
            continue
        url = url_m.group(1).strip()

        if not title and not desc:
            continue

        # Sep 23 2026: a newsroom's post about its own article is credited
        # to the ARTICLE. The post URL stays on ``x_url``; ``url`` is the
        # linked page when the post carries one that is not itself on X
        # (Omni View Africa & Middle East Ep1 credited 6 of 6 sources to
        # x.com — BBC Africa, Al Jazeera and Arab News posting their own
        # stories). A post with no link keeps the x.com URL and is dropped
        # or demoted by the show's ``x_posts_as_sources`` setting.
        date_m = re.search(r"POST_DATE\s*:\s*(.+?)(?:\n|$)", block)
        posts.append(_x_post_entry(
            title=title, desc=desc, url=url,
            link=link_m.group(1) if link_m else "",
            post_date=date_m.group(1) if date_m else "",
            label=label, handle=handle, now_iso=now_iso,
        ))

    return posts


# ---------------------------------------------------------------------------
# Web search fetcher (via xAI Grok web_search)
# ---------------------------------------------------------------------------

def fetch_web_search_articles(
    queries: List[str],
    keywords: Optional[List[str]] = None,
    max_results_per_query: int = 10,
    max_age_hours: int = 72,
    window_hours: int = 24,
) -> List[Dict]:
    """Fetch recent news articles using xAI's web_search tool.

    Supplements RSS feeds on slow news days by searching the web for
    articles matching the provided queries.

    Parameters
    ----------
    queries:
        List of search query strings (e.g. ``["Tesla news today"]``).
    keywords:
        Optional keyword filter applied after retrieval.
    max_results_per_query:
        Maximum articles to extract per query.
    window_hours:
        How far back the search is ASKED to look. 24 (the default) renders
        the prompt byte-for-byte as before. A show on a wider fetch ladder
        (Offshore North, weekly, ``fetch_expansion_hours: [168]``) passes
        its widest window: on 2026-11-23 its eight queries were all asked
        for "the last 24 hours" on a Monday morning, all eight answered
        NO_RECENT_ARTICLES, and the episode skipped as too thin. The
        age drop below never cuts inside the window that was asked for.

    Returns
    -------
    list[dict]
        Articles with standard keys: ``title``, ``description``, ``url``,
        ``source_name``, ``published_date``, ``relevance_score``, ``author``.
    """
    import os
    import re

    window_hours = max(int(window_hours or 24), 24)
    if window_hours > 24:
        _days = max(round(window_hours / 24), 2)
        _window_phrase = f"last {_days} days"
        max_age_hours = max(int(max_age_hours), window_hours)
    else:
        _window_phrase = "last 24 hours"

    if not queries:
        return []

    api_key = (os.getenv("GROK_API_KEY") or os.getenv("XAI_API_KEY") or "").strip()
    if not api_key:
        logger.warning("No GROK_API_KEY — skipping web search fetch")
        return []

    all_articles: List[Dict] = []
    # Sep 30 2026: results the model dates outside the window are dropped
    # (counted here for the log); an undated result is undated, not "now".
    stale_dropped = 0
    # Nov 24 2026: a query the model ANSWERED with the empty sentinel is not
    # an outage. Counted apart from calls that raised, so the summary below
    # can tell "nothing in the window" from "the search is down".
    answered_empty = 0
    failed = 0

    for query in queries:
        logger.info("Web search: querying '%s' ...", query)
        try:
            from digests.xai_grok import grok_generate_text

            extraction_prompt = (
                f"Search the web for recent news articles ({_window_phrase}) about: {query}\n\n"
                f"Return ONLY a structured list of articles, formatted exactly like this "
                f"(one block per article, separated by blank lines):\n\n"
                f"ARTICLE_TITLE: [exact headline]\n"
                f"ARTICLE_URL: [full URL]\n"
                f"ARTICLE_DESCRIPTION: [2-3 sentence summary]\n"
                f"ARTICLE_SOURCE: [publication name]\n"
                f"ARTICLE_DATE: [the article's publication date as YYYY-MM-DD, "
                f"or the single word unknown]\n\n"
                f"Rules:\n"
                f"- Include up to {max_results_per_query} articles maximum\n"
                f"- Only include articles from the {_window_phrase}\n"
                f"- ARTICLE_DATE is the date the article was PUBLISHED, read from "
                f"the page or the search result — never today's date by default\n"
                f"- Skip opinion pieces, editorials, and social media posts\n"
                f"- If no recent articles found, return exactly: NO_RECENT_ARTICLES\n"
                f"- Do NOT add any commentary — just the structured list\n"
            )

            text, _meta = grok_generate_text(
                prompt=extraction_prompt,
                enable_web_search=True,
                max_turns=5,
                cache_key="nerra-fetch-web",
            )

            # The sentinel check must not discard real results: on the
            # 2026-08-16 offshore_north run the model returned a valid
            # ARTICLE_TITLE/URL block (a Toronto Star feature on the very
            # campaign the query asked about) FOLLOWED by a stray
            # NO_RECENT_ARTICLES, and the old `in text` check threw the
            # whole response away. Treat the sentinel as "empty" only when
            # no article block accompanies it.
            if not text or (
                "NO_RECENT_ARTICLES" in text and "ARTICLE_TITLE" not in text
            ):
                logger.info("Web search: no recent articles for '%s'", query)
                if text:
                    answered_empty += 1
                else:
                    failed += 1
                continue

            # Parse structured response
            blocks = re.split(r"(?=ARTICLE_TITLE\s*:)", text.strip())
            query_articles = 0
            for block in blocks:
                block = block.strip()
                if not block.startswith("ARTICLE_TITLE"):
                    continue

                title_m = re.search(r"ARTICLE_TITLE\s*:\s*(.+?)(?:\n|$)", block)
                url_m = re.search(r"ARTICLE_URL\s*:\s*(https?://\S+)", block)
                desc_m = re.search(
                    r"ARTICLE_DESCRIPTION\s*:\s*(.+?)(?=ARTICLE_SOURCE|\Z)",
                    block, re.DOTALL,
                )
                source_m = re.search(r"ARTICLE_SOURCE\s*:\s*(.+?)(?:\n|$)", block)
                date_m = re.search(r"ARTICLE_DATE\s*:\s*(.+?)(?:\n|$)", block)

                title = title_m.group(1).strip() if title_m else ""
                url = url_m.group(1).strip() if url_m else ""
                desc = desc_m.group(1).strip() if desc_m else ""
                source = source_m.group(1).strip() if source_m else "Web"

                if not title or not url:
                    continue

                # Sep 30 2026: a search result used to be stamped with the
                # run clock. The URL path's date is trusted; the date the
                # model reports is recorded as the model's claim; neither
                # means "today" when absent. A result the model itself
                # dates outside the window is dropped here — it was asked
                # for the last 24 hours and answered with something older.
                url_date = _url_path_date(url)
                model_date = _parse_date_token(date_m.group(1) if date_m else "")
                if url_date is not None:
                    pub_iso, date_source = url_date.isoformat(), _DATE_SOURCE_URL_PATH
                elif model_date is not None:
                    pub_iso, date_source = model_date.isoformat(), _DATE_SOURCE_MODEL
                else:
                    pub_iso, date_source = "", _DATE_SOURCE_UNKNOWN
                if _date_too_old(url_date or model_date, max_age_hours=max_age_hours):
                    stale_dropped += 1
                    logger.info(
                        "Web search: dropping result dated %s (older than %dh): %s",
                        (url_date or model_date).date(), max_age_hours, title[:80],
                    )
                    continue

                all_articles.append({
                    "title": title,
                    "description": desc,
                    "url": url,
                    "source_name": f"{source} (web)",
                    "published_date": pub_iso,
                    "date_source": date_source,
                    "relevance_score": 0.0,
                    "author": "",
                })
                query_articles += 1

            logger.info("Web search: %d articles from '%s'", query_articles, query)

        except Exception as exc:
            logger.warning("Web search failed for '%s': %s", query, exc)
            failed += 1
            continue

    if stale_dropped:
        logger.info("Web search: dropped %d result(s) dated outside the %dh window",
                    stale_dropped, max_age_hours)

    # Keyword filter
    if keywords and all_articles:
        kw_lower = [k.lower() for k in keywords]
        before = len(all_articles)
        all_articles = [
            a for a in all_articles
            if any(
                kw in (a.get("title", "") + " " + a.get("description", "")).lower()
                for kw in kw_lower
            )
        ]
        if before != len(all_articles):
            logger.info("Web search keyword filter: %d → %d articles", before, len(all_articles))

    # Dedup
    if all_articles:
        all_articles = remove_similar_items(
            all_articles,
            similarity_threshold=0.80,
            get_text_func=lambda x: f"{x.get('title', '')} {x.get('description', '')}",
        )

    # Escalate to ERROR when we tried N queries and got zero results — a
    # clean zero on a non-empty query list is almost always a Grok/API issue.
    # Nov 24 2026: when every query came back with the model's own "nothing
    # recent" answer the search RAN — saying it "may be down" sent the reader
    # to the wrong place (Offshore North, 2026-11-23: eight 200 responses).
    if queries and not all_articles and answered_empty == len(queries):
        logger.warning(
            "Web search ran but found nothing: all %d quer(y|ies) answered "
            "'no recent articles' inside the %s — the search worked; the "
            "window or the queries are too narrow for this run",
            len(queries), _window_phrase,
        )
    elif queries and not all_articles:
        logger.error(
            "Web search produced 0 articles from %d quer(y|ies) — Grok "
            "web_search may be down or credentials rejected",
            len(queries),
        )
    else:
        logger.info("Web search summary: %d queries, %d articles returned", len(queries), len(all_articles))
    return all_articles


# ---------------------------------------------------------------------------
# Campaign channel freshness (Aug 2026 — offshore_north verified-absence rule)
# ---------------------------------------------------------------------------

#: Characters of the newest post carried into the freshness block. Enough
#: to know what a post SAID (the Sept 2 2026 "heading back to Europe" line
#: sat ~600 characters in); short enough that three channels stay compact.
FRESHNESS_EXCERPT_CHARS = 900


def _freshness_excerpt(entry) -> str:
    """Clipped plain text of a feed entry's body (or teaser) for the
    freshness block. ``""`` when the entry carries neither."""
    if entry is None:
        return ""
    text = _entry_body_text(entry)
    if not text:
        desc = entry.get("description", "") or entry.get("summary", "") or ""
        text = _strip_html(desc) if "<" in desc else re.sub(r"\s+", " ", desc).strip()
    if not text:
        return ""
    if len(text) <= FRESHNESS_EXCERPT_CHARS:
        return text
    head = text[:FRESHNESS_EXCERPT_CHARS]
    cut = head.rfind(". ")
    if cut > FRESHNESS_EXCERPT_CHARS // 2:
        head = head[: cut + 1]
    return head.rstrip() + " […]"


def collect_feed_freshness(sources) -> str:
    """Report the newest entry on each ``freshness_report``-flagged feed.

    Returns formatted lines like::

        - Canada Ocean Racing: newest post 2026-08-09 — "EMIRA IV departs..."

    for every source whose ``freshness_report`` attribute is true —
    REGARDLESS of the recency window, which is the whole point: the digest
    prompt's verified-absence rule needs "this channel was last updated on
    [date], with [subject]" even (especially) when that update is older
    than the episode's window and therefore invisible in the fetched
    articles. An unreachable feed is reported as unreachable rather than
    silently dropped — an absence claim built on a fetch failure is the
    exact error class this exists to prevent.

    Returns ``""`` when no source carries the flag, so shows without it
    produce an empty ``{campaign_freshness}`` block and are untouched.
    """
    import feedparser

    flagged = [s for s in (sources or []) if getattr(s, "freshness_report", False)]
    if not flagged:
        return ""

    lines: list[str] = []
    for src in flagged:
        label = getattr(src, "label", "") or src.url
        try:
            response = _fetch_url_with_retry(src.url)
            feed = feedparser.parse(response.content)
            newest_date, newest_title, newest_entry = None, "", None
            for entry in feed.entries or []:
                dt = _parse_entry_date(entry)
                if dt is not None and (newest_date is None or dt > newest_date):
                    newest_date = dt
                    newest_title = (getattr(entry, "title", "") or "").strip()
                    newest_entry = entry
            if newest_date is None:
                lines.append(
                    f"- {label}: reachable, but no dated entries found this run "
                    "(do not interpret as an absence of posts)"
                )
            else:
                line = (
                    f"- {label}: newest post {newest_date.date().isoformat()} — "
                    f"\"{newest_title[:120]}\""
                )
                # WHAT the update said, not only WHEN (Sep 14 2026 review,
                # fix 4): the newest post's body/teaser, clipped, so the
                # digest can report the content of a post that sits
                # outside the week's window instead of its timestamp.
                excerpt = _freshness_excerpt(newest_entry)
                if excerpt:
                    line += f"\n  What it said: {excerpt}"
                link = (getattr(newest_entry, "link", "") or "").strip()
                if link:
                    line += f"\n  URL: {link}"
                lines.append(line)
        except Exception as exc:  # noqa: BLE001 — freshness must never break a run
            logger.warning("Freshness check failed for %s: %s", label, exc)
            lines.append(
                f"- {label}: UNREACHABLE this run (fetch failed — say nothing "
                "about this channel's recent activity)"
            )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Wire-service credit (Sep 23 2026)
# ---------------------------------------------------------------------------
# Google News resolves a syndicated wire story to whichever affiliate page
# ranked (Omni View Europe Ep1 credited Italy's nuclear vote to "The Mighty
# 790 KFGO", a Fargo radio station carrying the Reuters copy). The page's
# own dateline names the wire; when it does, the article is credited to the
# wire and the affiliate stays on ``syndicated_via``. Deterministic; a page
# without a dateline is untouched. Dec 30 2026: a page the run read has its
# headline, its byline and its date above the dateline, and its feed entry has
# none, so Tesla Ep710 led on a Reuters story "kfgo reported".

_WIRE = r"\((?P<wire>AP|Reuters|AFP|The Canadian Press|CP|Bloomberg)\)\s*[—–-]"
_DATELINE_WIRE_RE = re.compile(r"^.{0,120}?" + _WIRE, re.DOTALL)
#: How far down a page that was read its dateline may stand.
DATELINE_WITHIN = 800
_PAGE_DATELINE_WIRE_RE = re.compile(r"^.{0,%d}?%s" % (DATELINE_WITHIN, _WIRE), re.DOTALL)
_WIRE_NAMES = {"AP": "Associated Press", "CP": "The Canadian Press"}

_X_POST_HOSTS_RE = re.compile(r"^https?://(?:www\.|mobile\.)?(?:x\.com|twitter\.com)/", re.I)


def credit_wire_datelines(articles: List[Dict]) -> int:
    """Re-credit syndicated copies to the wire named in their dateline.
    Returns the number of articles re-credited."""
    n = 0
    for art in articles or []:
        text = str(art.get("content_text") or art.get("description") or "")
        page = str(art.get("lead_text") or art.get("full_text") or "")
        m = _DATELINE_WIRE_RE.match(text.lstrip()) or _PAGE_DATELINE_WIRE_RE.match(page.lstrip())
        if not m:
            continue
        wire = _WIRE_NAMES.get(m.group("wire"), m.group("wire"))
        if str(art.get("source_name") or "").strip() == wire:
            continue
        art["syndicated_via"] = art.get("source_name", "")
        art["source_name"] = wire
        n += 1
    return n


def apply_x_source_policy(articles: List[Dict], policy: str) -> Tuple[List[Dict], int]:
    """Apply a show's ``x_posts_as_sources`` setting to merged articles.

    ``any`` — unchanged. ``linked_only`` — an X post that carries no linked
    article is dropped (a newsroom's post about its own article was already
    re-credited to the article by ``_parse_x_posts``). ``secondary`` — X
    posts are moved behind every other article so they cannot lead the
    digest's article list. Returns ``(articles, dropped)``."""
    policy = (policy or "any").strip().lower()
    if policy not in ("linked_only", "secondary"):
        return articles, 0
    def _is_x(a: Dict) -> bool:
        return a.get("source_kind") == "x_post" or bool(_X_POST_HOSTS_RE.match(str(a.get("url") or "")))
    if policy == "linked_only":
        kept = [a for a in articles if not _is_x(a) or a.get("x_linked")]
        return kept, len(articles) - len(kept)
    non_x = [a for a in articles if not _is_x(a)]
    x = [a for a in articles if _is_x(a)]
    return non_x + x, 0


#: ``source_kind`` of an article the narrative research step retrieved —
#: the claims gate verifies these against the fetched PAGE, never against
#: the search model's own summary (engine.claims.build_local_texts).
SOURCE_KIND_RESEARCH = "research"


def fetch_topic_research_articles(
    topic_title: str,
    topic_brief: str = "",
    *,
    max_results: int = 8,
    focus: str = "",
) -> List[Dict]:
    """One web search for the sources behind a NARRATIVE topic.

    Oct 9 2026. The two topic-queue shows (Unintended Consequences, First
    Principles) wrote from a brief and nothing else: no article ever reached
    their digest prompt, their ``Source:`` lines were empty, and UC verified
    zero claims across eight episodes. ``fetch_web_search_articles`` cannot
    serve them — it asks for the last 24 hours and drops anything older
    than ``max_age_hours`` — and a 1935 cane-toad introduction or a 2018
    cost study is exactly what these shows cite. This asks for the
    authoritative sources on the topic at ANY date (primary documents,
    journals, the institutions involved, reference works, long-form
    reporting), parses the same ``ARTICLE_*`` blocks, keeps every dated or
    undated result, and marks each ``exempt_stale`` so a future stale gate
    never drops a historical source. The search model's summary goes into
    ``description`` for the prompt; the claims gate does not read it (see
    ``SOURCE_KIND_RESEARCH``). Search spend is billed by the process
    accumulator like every other search call. Any failure returns ``[]``:
    an empty result never skips an episode.
    """
    import os
    import re

    title = (topic_title or "").strip()
    if not title or max_results <= 0:
        return []
    api_key = (os.getenv("GROK_API_KEY") or os.getenv("XAI_API_KEY") or "").strip()
    if not api_key:
        logger.warning("No GROK_API_KEY — skipping topic research")
        return []

    brief = " ".join((topic_brief or "").split())[:1200]
    prompt = (
        f"Research the following podcast topic and find the sources a careful "
        f"writer would cite for it.\n\nTOPIC: {title}\n"
        + (f"BACKGROUND: {brief}\n" if brief else "")
        + "\nReturn ONLY a structured list, formatted exactly like this (one "
        "block per source, separated by blank lines):\n\n"
        "ARTICLE_TITLE: [exact page title]\n"
        "ARTICLE_URL: [full URL]\n"
        "ARTICLE_DESCRIPTION: [2-3 sentences on what THIS page establishes "
        "about the topic — the specific facts, figures, dates or names it "
        "carries]\n"
        "ARTICLE_SOURCE: [publisher or institution]\n"
        "ARTICLE_DATE: [publication date as YYYY-MM-DD, or the single word "
        "unknown]\n\n"
        "Rules:\n"
        f"- Up to {max_results} sources, best first\n"
        "- ANY date is fine: this is history and engineering, not news. Prefer "
        "primary documents, peer-reviewed papers, the institutions or companies "
        "involved, encyclopedias and long-form reporting over aggregators\n"
        "- Among them, when the record has one: a source that NAMES the "
        "people involved (who decided, built, measured or lived with it) and "
        "what each did, and, for a topic about what something costs, a source "
        "carrying the prices and quantities themselves (a cost study, a "
        "teardown, a regulator's or agency's breakdown)\n"
        + (f"- {' '.join(focus.split())}\n" if (focus or "").strip() else "")
        + "- Every URL must be a real page you found, never a guess\n"
        "- Skip social media posts, forums and video pages\n"
        "- If nothing credible is found, return exactly: NO_SOURCES_FOUND\n"
        "- Do NOT add any commentary — just the structured list\n"
    )
    try:
        from digests.xai_grok import grok_generate_text

        text, _meta = grok_generate_text(
            prompt=prompt, enable_web_search=True, max_turns=5,
            cache_key="nerra-topic-research",
        )
    except Exception as exc:  # noqa: BLE001 — never block a narrative run
        logger.warning("Topic research failed for %r: %s", title[:80], exc)
        return []
    if not text or ("NO_SOURCES_FOUND" in text and "ARTICLE_TITLE" not in text):
        logger.info("Topic research: no sources for %r", title[:80])
        return []

    out: List[Dict] = []
    for block in re.split(r"(?=ARTICLE_TITLE\s*:)", text.strip()):
        block = block.strip()
        if not block.startswith("ARTICLE_TITLE"):
            continue
        title_m = re.search(r"ARTICLE_TITLE\s*:\s*(.+?)(?:\n|$)", block)
        url_m = re.search(r"ARTICLE_URL\s*:\s*(https?://\S+)", block)
        desc_m = re.search(r"ARTICLE_DESCRIPTION\s*:\s*(.+?)(?=ARTICLE_SOURCE|\Z)",
                           block, re.DOTALL)
        source_m = re.search(r"ARTICLE_SOURCE\s*:\s*(.+?)(?:\n|$)", block)
        date_m = re.search(r"ARTICLE_DATE\s*:\s*(.+?)(?:\n|$)", block)
        a_title = title_m.group(1).strip() if title_m else ""
        url = url_m.group(1).strip() if url_m else ""
        if not a_title or not url:
            continue
        url_date = _url_path_date(url)
        model_date = _parse_date_token(date_m.group(1) if date_m else "")
        if url_date is not None:
            pub_iso, date_source = url_date.isoformat(), _DATE_SOURCE_URL_PATH
        elif model_date is not None:
            pub_iso, date_source = model_date.isoformat(), _DATE_SOURCE_MODEL
        else:
            pub_iso, date_source = "", _DATE_SOURCE_UNKNOWN
        out.append({
            "title": a_title,
            "description": " ".join((desc_m.group(1) if desc_m else "").split()),
            "url": url,
            "source_name": f"{(source_m.group(1).strip() if source_m else 'Web')} (research)",
            "published_date": pub_iso,
            "date_source": date_source,
            "source_kind": SOURCE_KIND_RESEARCH,
            "exempt_stale": True,
            "relevance_score": 0.0,
            "author": "",
        })
        if len(out) >= max_results:
            break
    if out:
        out = remove_similar_items(
            out, similarity_threshold=0.80,
            get_text_func=lambda x: f"{x.get('title', '')} {x.get('description', '')}",
        )
    logger.info("Topic research: %d source(s) for %r", len(out), title[:80])
    return out
