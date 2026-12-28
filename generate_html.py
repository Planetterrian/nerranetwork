#!/usr/bin/env python3
"""Generate static HTML pages for the Nerra Network podcast shows.

Uses Jinja2 templates to produce show pages, summaries pages, and the
network landing page — all sharing a common base template and CSS.

Usage:
    python generate_html.py --all           # Generate everything (default)
    python generate_html.py --summaries     # Generate summaries pages only
    python generate_html.py --shows         # Generate show pages only
    python generate_html.py --network       # Generate network page only
    python generate_html.py --dry-run       # Preview without writing files
    python generate_html.py --show tesla    # Generate pages for one show
"""

import argparse
import functools
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import quote, urlparse

from jinja2 import Environment, FileSystemLoader

# Lone-surrogate scrubber lives in engine.utils so every component that
# writes LLM-touched text to disk (digests, TTS scripts, blog posts,
# RSS feeds, network HTML) scrubs at the same boundary. See utils.py
# for the May 7 2026 operator-caught regression that prompted this.
from engine.utils import strip_lone_surrogates as _strip_lone_surrogates
from engine import titles as _titles
from engine import funnel as F
from engine import blog as _blog
from engine import brand as _brand
from engine import index_policy as _index_policy
from engine import summaries_ssr as _summaries_ssr
from engine import show_lang as _show_lang
from engine import public_dashboards as _public_dashboards
from engine import share_prices as _share_prices

ROOT = Path(__file__).resolve().parent
TEMPLATES_DIR = ROOT / "templates"
SHOWS_DIR = ROOT / "shows"
GITHUB_RAW = "https://nerranetwork.com"

# Oct 16 2026 — approved GSC CTR titles + metas (HoM final). Loaded from
# docs/seo-titles-final.md so the approved search copy is the one source
# of truth (and so generate_html.py does not hardcode phrases the
# sponsor-readiness surface ban still scans for). Keyed by committed HTML
# basename (homepage = index.html). Show pages use these EXACTLY: no
# daily-hook injection into <title> / og / twitter. ``&#124;`` = ``|``.
_SEO_URL_TO_FILE = {
    "/": "index.html",
    "/personal-interest.html": "personal-interest.html",
    "/join.html": "join.html",
    "/claims.html": "claims.html",
    "/nerra-voices-apply.html": "nerra-voices-apply.html",
    "/spacex.html": "spacex.html",
    "/tesla.html": "tesla.html",
    "/fascinating-frontiers.html": "fascinating-frontiers.html",
    "/models-agents.html": "models-agents.html",
    "/age-of-ai.html": "age-of-ai.html",
    "/nerra-voices.html": "nerra-voices.html",
    "/ai-chips.html": "ai-chips.html",
    "/mag7.html": "mag7.html",
    "/prediction-markets.html": "prediction-markets.html",
    "/modern-investing.html": "modern-investing.html",
    "/nerra-daily.html": "nerra-daily.html",
    "/omni-view.html": "omni-view.html",
    "/planetterrian.html": "planetterrian.html",
    "/env-intel.html": "env-intel.html",
    "/models-agents-beginners.html": "models-agents-beginners.html",
    "/unintended-consequences.html": "unintended-consequences.html",
    "/first-principles.html": "first-principles.html",
    "/thedppod.html": "thedppod.html",
    "/offshore-north.html": "offshore-north.html",
    "/peptides.html": "peptides.html",
    "/longevity.html": "longevity.html",
    "/vancouver.html": "vancouver.html",
    "/collingwood.html": "collingwood.html",
    "/omni-view-world.html": "omni-view-world.html",
    "/omni-view-europe.html": "omni-view-europe.html",
    "/omni-view-asia-pacific.html": "omni-view-asia-pacific.html",
    "/omni-view-africa-mideast.html": "omni-view-africa-mideast.html",
    "/omni-view-latam.html": "omni-view-latam.html",
    "/omni-view-north-america.html": "omni-view-north-america.html",
}


def _load_seo_page_copy(path: Path | None = None) -> dict[str, tuple[str, str]]:
    """Parse docs/seo-titles-final.md into {basename: (title, meta)}."""
    src = path or (ROOT / "docs" / "seo-titles-final.md")
    rows: dict[str, tuple[str, str]] = {}
    for line in src.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3:
            continue
        url, title, meta = cells[0], cells[1], cells[2]
        if not url.startswith("/") or url in ("URL",) or url.startswith("---"):
            continue
        page = _SEO_URL_TO_FILE.get(url)
        if not page:
            continue
        rows[page] = (
            title.replace("&#124;", "|"),
            meta.replace("&#124;", "|"),
        )
    return rows


SEO_PAGE_COPY: dict[str, tuple[str, str]] = _load_seo_page_copy()

# Newsletter social proof is hidden until the subscriber count clears this
# floor — "Join 23 readers" is anti-proof, "Join 250 readers" converts.
# June 2026 website review: 100 -> 50; fifty real readers is credible
# proof and the badge was invisible through the entire early-growth phase.
MIN_SOCIAL_PROOF_SUBSCRIBERS = 50

# Hide the "Most Played" homepage rail when OP3 data is older than this
# (token unset / fetch stalled leaves a stale JSON that misleads visitors).
POPULAR_EPISODES_MAX_AGE_DAYS = 8
# Homepage "Most Played This Week" rail: cap per show so one flagship
# cannot fill all six slots (Sep 2026: six of six were SpaceX Daily).
POPULAR_EPISODES_MAX_PER_SHOW = 2

# Channel handles for the YouTube CTA on show pages. The handle is
# determined per-show by youtube.channel in the YAML (en → @NerraNetwork,
# ru → @NerraRU).
_YT_CHANNEL_HANDLES = {
    "en": "@NerraNetwork",
    "ru": "@NerraRU",
}


def _blog_url_for_episode(slug: str, title: str = "", episode_num=None) -> str:
    """Return a relative blog post URL when the episode page exists.

    Blog dirs use underscores (``blog/omni_view/``). Age of AI has no
    episodes yet — returns '' so templates can fall back to the show page
    or omit the link.
    """
    ep = episode_num
    if ep is None and title:
        m = re.search(r"(?i)\bep(?:isode)?\s*(\d+)\b", title)
        if m:
            ep = int(m.group(1))
    try:
        ep_i = int(ep) if ep is not None else 0
    except (TypeError, ValueError):
        ep_i = 0
    if ep_i <= 0:
        return ""
    rel = f"blog/{slug}/ep{ep_i:03d}.html"
    # "The file exists" was the proxy for "the article exists", and redirect
    # stubs broke it: a stub IS a file at an epNNN.html path, so this helper
    # started handing out links to episodes that have no article (Age of AI
    # Ep1, whose stub points at the summaries page because it published before
    # the Voices pipeline wrote a digest .md). A stub is not an episode page.
    if rel in redirect_stub_paths():
        return ""
    if (ROOT / rel).exists():
        return rel
    return ""


def _read_show_youtube(slug: str) -> dict:
    """Pull the YouTube fields a show page needs from the show YAML.

    Returns a dict with ``youtube_enabled`` (bool),
    ``youtube_playlist_url`` (or empty string), and
    ``youtube_channel_url`` (or empty string). Cheap on disk — one
    YAML read per show per page render.
    """
    import yaml as _yaml

    yaml_path = SHOWS_DIR / f"{slug}.yaml"
    if not yaml_path.exists():
        return {
            "youtube_enabled": False,
            "youtube_playlist_url": "",
            "youtube_channel_url": "",
        }
    try:
        data = _yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    except _yaml.YAMLError:
        return {
            "youtube_enabled": False,
            "youtube_playlist_url": "",
            "youtube_channel_url": "",
        }
    yt = data.get("youtube") or {}
    enabled = bool(yt.get("enabled"))
    playlist_id = (yt.get("podcast_playlist_id") or "").strip()
    channel_key = (yt.get("channel") or "en").strip().lower()
    handle = _YT_CHANNEL_HANDLES.get(channel_key, _YT_CHANNEL_HANDLES["en"])
    return {
        "youtube_enabled": enabled,
        "youtube_playlist_url": (
            f"https://www.youtube.com/playlist?list={playlist_id}"
            if playlist_id else ""
        ),
        "youtube_channel_url": f"https://www.youtube.com/{handle}",
    }


def _read_show_image_provider(slug: str) -> str:
    """Return the show's YouTube ``image_provider`` setting (``pexels``,
    ``grok``, or ``hybrid``). Defaults to ``pexels`` to match
    run_show.py's default — only shows that opt into ``grok`` produce
    gallery images, so this is the signal the show page uses to
    decide whether to embed the gallery section."""
    import yaml as _yaml

    yaml_path = SHOWS_DIR / f"{slug}.yaml"
    if not yaml_path.exists():
        return "pexels"
    try:
        data = _yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    except _yaml.YAMLError:
        return "pexels"
    yt = data.get("youtube") or {}
    return (yt.get("image_provider") or "pexels").strip().lower() or "pexels"


# Apple accepts a bare numeric show URL and 302s to the canonical
# slugged one, so the ID alone is enough to build a working link. That
# matters here: ``apple_show_id`` is authoritative (it comes straight
# out of Podcasts Connect), whereas the hand-typed
# ``apple_podcasts_url`` strings in NETWORK_SHOWS drift and, for six
# shows, were simply never filled in.
_APPLE_SHOW_URL = "https://podcasts.apple.com/us/podcast/id{show_id}"


@functools.lru_cache(maxsize=None)
def _read_show_apple(slug: str) -> dict:
    """Pull the show's Apple Podcasts IDs from the show YAML.

    Returns ``apple_show_id`` (str), ``apple_podcasts_url_derived``
    (str) and ``apple_video_url`` (str) — the last one set only for the
    five shows that have a separate Apple *video edition*, which is a
    distinct Apple show with its own ID under ``apple_show_ids.video``.

    The derived URL is deliberately kept in its own context key rather
    than overwriting ``apple_podcasts_url``: the registry strings are
    the nicer slugged form and are what existing pages already render,
    so preferring them keeps unchanged pages byte-identical. The
    derived value is a *fallback*, filled in only where the registry
    has nothing.

    Cached because ``_build_all_shows_list()`` asks for every show on
    every page render — without this it is ~900 YAML reads per full
    site build.
    """
    import yaml as _yaml

    empty = {
        "apple_show_id": "",
        "apple_podcasts_url_derived": "",
        "apple_video_url": "",
    }
    yaml_path = SHOWS_DIR / f"{slug}.yaml"
    if not yaml_path.exists():
        return empty
    try:
        data = _yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    except _yaml.YAMLError:
        return empty

    podcast = data.get("podcast") or {}
    show_id = str(data.get("apple_show_id")
                  or podcast.get("apple_show_id") or "").strip()
    extra = data.get("apple_show_ids") or podcast.get("apple_show_ids") or {}
    video_id = str((extra or {}).get("video") or "").strip()

    return {
        "apple_show_id": show_id,
        "apple_podcasts_url_derived": (
            _APPLE_SHOW_URL.format(show_id=show_id) if show_id else ""),
        "apple_video_url": (
            _APPLE_SHOW_URL.format(show_id=video_id) if video_id else ""),
    }


_SPOTIFY_SHOW_URL = "https://open.spotify.com/show/{show_id}"


@functools.lru_cache(maxsize=None)
def _read_show_spotify_id(slug: str) -> str:
    """The show's Spotify show id from its YAML (``spotify_show_id``), or "".

    Sep 22 2026: six shows carried an id here and ``spotify_url: null`` in
    the registry, so their pages rendered no Spotify chip while the show was
    on Spotify — Age of AI, SpaceX, DP Pod, Unintended Consequences, First
    Principles, Environmental Intelligence. Same rule as Apple: the registry
    string wins when set; the id fills the gap.
    """
    import yaml as _yaml

    yaml_path = SHOWS_DIR / f"{slug}.yaml"
    if not yaml_path.exists():
        return ""
    try:
        data = _yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    except _yaml.YAMLError:
        return ""
    podcast = data.get("podcast") or {}
    return str(data.get("spotify_show_id")
               or podcast.get("spotify_show_id") or "").strip()


def _spotify_url_for(slug: str, registry_url) -> str:
    """Registry URL when set, else the URL derived from ``spotify_show_id``."""
    if registry_url:
        return registry_url
    show_id = _read_show_spotify_id(slug)
    return _SPOTIFY_SHOW_URL.format(show_id=show_id) if show_id else ""


def _apple_links_for(slug: str, registry_url) -> dict:
    """Resolve the Apple links a template should render for *slug*.

    ``registry_url`` is whatever ``NETWORK_SHOWS`` holds — a slugged
    URL, ``None``, or missing. Registry wins when set; the ID-derived
    URL fills the gap otherwise.
    """
    apple = _read_show_apple(slug)
    return {
        "apple_podcasts_url": (registry_url or ""
                               or apple["apple_podcasts_url_derived"]),
        "apple_video_url": apple["apple_video_url"],
        "apple_show_id": apple["apple_show_id"],
    }


# Apple's "Listen on Apple Podcasts" lockup is Apple-owned artwork and
# has to be downloaded from toolbox.marketingtools.apple.com and used
# unmodified per the Apple Podcasts Identity Guidelines — it cannot be
# redrawn here. So the template renders the badge only once the file is
# actually present, and falls back to the plain text chip until then.
_APPLE_BADGE_REL = "assets/badges/listen-on-apple-podcasts.svg"


def _apple_badge_asset() -> str:
    """Return the badge's repo-relative path, or "" if not downloaded yet."""
    return _APPLE_BADGE_REL if (ROOT / _APPLE_BADGE_REL).exists() else ""


def _producing_track_languages(slug):
    """The translated tracks a show produces TODAY, from its YAML
    ``multilingual`` block — or ``None`` when the show has no YAML
    (registry-only shows), meaning "do not filter".

    A ZH track needs BOTH ``zh`` in ``languages`` and ``zh_approved``
    (Oct 9 2026: the ZH track was switched off on tesla / spacex / FF and its
    feeds frozen, yet both flagship pages kept a 中文 chip for six weeks
    because the 45-day freshness gate still read the frozen feed as live)."""
    # engine.show_lang owns the rule (Oct 18 2026: the site's language
    # vocabulary — hubs, header menu, hreflang — applies the same function
    # to the same loaded config).
    cfg = _registry_show_config(slug)
    if cfg is None:
        return None
    return set(_show_lang.track_languages_from_config(cfg))


def _collect_language_feeds(rss_file: str, prefix: str, slug: str = "") -> list:
    """Return the per-language podcast feeds that exist for a show.

    Scans for ``<rss_stem>.<lang>.rss`` siblings of the English feed (built
    by ``scripts/build_language_feeds.py``) and returns a list of
    ``{"lang", "label", "url"}`` for the show page / how-to-listen table.
    Empty when no translated feed has been built yet, so the template
    renders nothing for English-only shows.
    """
    from engine.language_feeds import LANGUAGE_META, feed_filename

    # With a *slug* (the show page's "In your language" chips), only the
    # tracks the show produces today: a switched-off track's frozen feed is
    # kept for its existing subscribers (how-to-listen.html still lists it)
    # but is never advertised as a way in.
    producing = _producing_track_languages(slug) if slug else None
    feeds = []
    for lang, (autonym, _locale) in LANGUAGE_META.items():
        if producing is not None and lang not in producing:
            continue
        fname = feed_filename(rss_file, lang)
        if not (ROOT / fname).exists():
            continue
        # Freshness gate (Aug 15 2026): existence alone kept advertising
        # DEAD tracks — the ES feeds stopped updating 2026-06-18 but both
        # flagship pages still rendered an "Español" chip linking a
        # two-month-stale feed. A track whose newest item is >45 days old
        # (generous vs the slowest Monday cadence) is delisted until it
        # publishes again — the chip self-heals on relaunch, no code
        # change needed.
        if _language_feed_is_stale(ROOT / fname):
            continue
        feeds.append({"lang": lang, "label": autonym, "url": f"{prefix}{fname}"})
    return feeds


def _language_feed_is_stale(path, max_age_days: int = 45) -> bool:
    """True when the feed's newest item pubDate is older than *max_age_days*.

    Unparseable dates fail OPEN (not stale) — a parsing regression must
    not silently delist every language overnight.
    """
    import datetime as _dt
    import re as _re
    from email.utils import parsedate_to_datetime as _p2d

    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        dates = []
        for m in _re.finditer(r"<pubDate>([^<]+)</pubDate>", text):
            try:
                dates.append(_p2d(m.group(1)))
            except Exception:
                continue
        if not dates:
            return False
        age = _dt.datetime.now(_dt.timezone.utc) - max(dates)
        return age.days > max_age_days
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Marketing / Analytics configuration
# ---------------------------------------------------------------------------
# GA4 Measurement ID and the Google Ads *tag* ID are committed to the repo
# (both are public — visible in page source). Conversion labels are NOT
# used: GA4 key events are imported into Google Ads, so the site carries
# no ``send_to`` labels.
#
# - GA4_MEASUREMENT_ID: Google Analytics 4 (default: Nerra Network property)
# - GOOGLE_ADS_ID: Google Ads tag ID (default: AW-949617778). Must be the
#   tag ID (AW-XXXXXXXXX), never the Ads *customer* ID. AW-7411462618 is
#   the customer ID and is rejected if a secret still carries it.
# - PLAUSIBLE_DOMAIN: Plausible analytics domain (privacy-focused alternative)
#
# When any GA4/Ads ID is set, gtag.js loads and Google Consent Mode v2 defaults
# to "denied" until the user accepts the cookie banner.

_GA4_DEFAULT = "G-6PWJCVQQ7B"  # Nerra Network GA4 property (533581233)
_ADS_DEFAULT = "AW-949617778"  # Google tag / Ads tag ID (public)
# Customer ID mistaken for a tag ID — never emit on any surface.
_ADS_REJECTED_IDS = frozenset({"AW-7411462618"})


def _resolve_google_ads_id() -> str:
    """Return the Google Ads tag ID, never the customer ID."""
    raw = (os.environ.get("GOOGLE_ADS_ID") or "").strip()
    if not raw or raw in _ADS_REJECTED_IDS:
        return _ADS_DEFAULT
    return raw


MARKETING_CONFIG = {
    # NOTE: `or _GA4_DEFAULT`, not a .get() default — CI passes
    # `GA4_MEASUREMENT_ID: ${{ secrets.GA4_MEASUREMENT_ID }}`, and an UNSET
    # secret arrives as an empty-but-present env var, which defeats a
    # .get() default. That stripped gtag from every CI-regenerated page
    # (homepage/blog indexes had no GA on main while nightly-regenerated
    # tesla.html, built without the env var, kept it) — caught June 2026.
    "ga4_measurement_id": (
        os.environ.get("GA4_MEASUREMENT_ID") or _GA4_DEFAULT
    ).strip(),
    "google_ads_id": _resolve_google_ads_id(),
    # Always empty: conversions are imported from GA4 key events. Kept as
    # a key so templates that still read it render "" rather than KeyError.
    "google_ads_signup_label": "",
    "plausible_domain": os.environ.get("PLAUSIBLE_DOMAIN", "").strip(),
    # Google Search Console verification token (set via GSC_VERIFICATION env var).
    # Obtain from Search Console → Settings → Ownership verification → HTML tag.
    "gsc_verification": os.environ.get("GSC_VERIFICATION", "").strip(),
}

# ---------------------------------------------------------------------------
# Network social accounts
# ---------------------------------------------------------------------------
#
# ONE place for the network's own accounts. Before Sep 2026 the site had no
# network handle at all: the footer listed three SHOW accounts
# (@teslashortstime, @omniviewnews, @planetterrian), the Organization JSON-LD
# listed the same three, and ``twitter:site`` did not exist anywhere in the
# repo — so no card the network has ever shared carried an account.
#
# ``handle`` is what renders; a falsy handle renders NOTHING, so an account
# that does not exist yet is one line away without putting a dead link on
# every page in the meantime. Per-SHOW accounts stay in the registry's
# ``x_account`` field — this is the network speaking as itself.
NETWORK_SOCIAL = {
    "x": {
        "handle": _brand.NETWORK_X_HANDLE,
        "url": "https://x.com/nerranetwork",
        "label": "X",
        "primary": True,
    },
    "youtube_en": {
        "handle": "@NerraNetwork",
        "url": "https://www.youtube.com/@NerraNetwork",
        "label": "YouTube (English)",
    },
    "youtube_ru": {
        "handle": "@NerraRU",
        "url": "https://www.youtube.com/@NerraRU",
        "label": "YouTube (Russian)",
    },
    # Live since 2026-07-21 and missing from the footer until Sep 2026.
    "youtube_fr": {
        "handle": "@NerraFR",
        "url": "https://www.youtube.com/@NerraFR",
        "label": "YouTube (French)",
    },
}


def network_social_links():
    """The accounts that actually exist, primary first, for the chrome."""
    entries = [
        dict(key=key, **value)
        for key, value in NETWORK_SOCIAL.items()
        if (value.get("handle") or "").strip() and (value.get("url") or "").strip()
    ]
    entries.sort(key=lambda e: (not e.get("primary"), e["key"]))
    return entries


def network_social_sameas():
    """``sameAs`` URLs for the Organization JSON-LD."""
    return [e["url"] for e in network_social_links()]


# ---------------------------------------------------------------------------
# Per-show configuration
# ---------------------------------------------------------------------------

NETWORK_SHOWS = {
    "tesla": {
        # Sep 2026 strand grouping (docs/new_shows_plan_2026_09_22.md §2f).
        "strand": "markets",
        "picker_tags": {
            "topics": ["tesla", "ev", "tech", "stocks", "energy"],
            "audience": ["investors", "enthusiasts"],
            "language": ["english"],
        },
        "name": "Tesla Shorts Time",
        "slug": "tesla",
        "display_order": 7,
        "description": "Daily Tesla news digest and podcast.",
        "show_page": "tesla.html",
        "summaries_page": "tesla-summaries.html",
        "json_path": "digests/tesla_shorts_time/summaries_tesla.json",
        "json_format": "wrapped",
        "rss_file": "podcast.rss",
        "podcast_image": "assets/covers/tesla-shorts-time.jpg",
        "x_account": "teslashortstime",
        "brand_color": "#E31937",
        "brand_color_dark": "#C4122E",
        # Nov 11 2026 (Tesla review): the old "Shorting Tesla? Time's Up."
        # promised a bull's show; the show promises honest coverage and one
        # counterpoint a day. Episodes run 7-11 minutes, never ~15.
        "tagline": "Every Tesla story that matters, every day.",
        "hero_tagline": "Every Tesla story that matters, every day.",
        "schedule": "Daily",
        "episode_length": "~10 min",
        "about_text": "Tesla Shorts Time is a daily podcast covering the full Tesla business — vehicles, Robotaxi/Cybercab and FSD, Optimus, Tesla Energy (Megapack/Powerwall), Tesla Solar, Cortex/Dojo AI compute, Supercharging, Semi, and manufacturing — with sources, the real-time TSLA picture, community buzz, one honest counterpoint, and a daily first-principles analysis.",
        "about_host": "Hosted by Patrick, each episode covers breaking news across every Tesla business line: product updates, energy and solar deployments, Optimus and autonomy progress, Cortex compute, and the latest from the broader EV world.",
        "description_long": "Daily podcast covering the whole Tesla business: FSD and Robotaxi milestones, Optimus, Cybertruck and vehicle production, Megapack and Powerwall energy storage, Solar Roof, Cortex/Dojo compute, Supercharging, Semi, TSLA stock context, and one honest counterpoint every day.",
        "related_show": "spacex",
        "related_reason": "If you enjoy Tesla Shorts Time, you might also like SpaceX Daily — the engineering-first daily on SpaceX as a public company.",
        "apple_podcasts_url": "https://podcasts.apple.com/us/podcast/tesla-shorts-time/id1855142939",
        "spotify_url": "https://open.spotify.com/show/7I1DIaUaSlVsYliigOe6sS",
        "theme_color": "#E31937",
        "meta_description": "Daily Tesla Shorts Time podcast — vehicles, Robotaxi, Optimus, Energy, Solar, Cortex compute, TSLA, and first-principles analysis.",
        "meta_keywords": "Tesla podcast, TSLA news, Tesla stock, Optimus, Megapack, Powerwall, Solar Roof, Cortex, Dojo, FSD, Robotaxi, Tesla Shorts Time",
        "audience": "For Tesla owners, TSLA investors, EV enthusiasts, energy-storage followers, and anyone tracking Tesla's full business.",
        "source_highlights": ["Teslarati", "CleanTechnica", "InsideEVs", "The Verge"],
        "resource_categories": [
            {
                "title": "Investor Resources",
                "resources": [
                    {"name": "Tesla Investor Relations", "url": "https://ir.tesla.com", "desc": "Official SEC filings, earnings calls, and shareholder letters"},
                    {"name": "TSLA on Yahoo Finance", "url": "https://finance.yahoo.com/quote/TSLA", "desc": "Real-time stock price, charts, and financial data"},
                    {"name": "Tesla Daily (Rob Maurer)", "url": "https://www.youtube.com/@TeslaDaily", "desc": "Daily TSLA analysis from the most-followed Tesla stock commentator"},
                    {"name": "Hypercharts Tesla", "url": "https://hypercharts.co/tsla", "desc": "Tesla financial data visualizations — revenue, margins, deliveries"},
                    {"name": "Macrotrends TSLA", "url": "https://www.macrotrends.net/stocks/charts/TSLA/tesla/revenue", "desc": "Historical Tesla financials, ratios, and growth metrics"},
                ],
            },
            {
                "title": "News Sources",
                "resources": [
                    {"name": "Teslarati", "url": "https://www.teslarati.com", "desc": "Independent Tesla and SpaceX news — the largest dedicated Tesla news outlet"},
                    {"name": "Not A Tesla App", "url": "https://www.notateslaapp.com", "desc": "Tesla software updates, feature tracking, and release notes"},
                    {"name": "CleanTechnica", "url": "https://cleantechnica.com", "desc": "Clean energy and EV industry analysis and commentary"},
                    {"name": "InsideEVs", "url": "https://insideevs.com", "desc": "Electric vehicle news, reviews, and sales data across all brands"},
                    {"name": "Drive Tesla Canada", "url": "https://driveteslacanada.ca", "desc": "Canadian Tesla ownership news, tips, and community coverage"},
                    {"name": "Electrek", "url": "https://electrek.co", "desc": "Electric transport and clean energy news — Tesla, EVs, solar, and storage"},
                ],
            },
            {
                "title": "Community & Forums",
                "resources": [
                    {"name": "Tesla Motors Club", "url": "https://teslamotorsclub.com", "desc": "The largest Tesla owner forum — 500K+ members discussing ownership, mods, and tips"},
                    {"name": "r/TeslaMotors", "url": "https://www.reddit.com/r/TeslaMotors/", "desc": "Reddit's main Tesla community — news, reviews, and owner discussions"},
                    {"name": "r/TSLALounge", "url": "https://www.reddit.com/r/TSLALounge/", "desc": "Tesla investor community focused on TSLA stock and market analysis"},
                    {"name": "Tesla Owners Online", "url": "https://teslaownersonline.com", "desc": "Owner forum with detailed guides for Model 3, Y, S, X, and Cybertruck"},
                ],
            },
            {
                "title": "Tesla Data & Tools",
                "resources": [
                    {"name": "Tesla Blog", "url": "https://www.tesla.com/blog", "desc": "Official Tesla announcements and product updates"},
                    {"name": "PlugShare", "url": "https://www.plugshare.com", "desc": "Find EV charging stations — Supercharger network and third-party chargers"},
                    {"name": "A Better Route Planner", "url": "https://abetterrouteplanner.com", "desc": "EV trip planner with real-time range estimation for Tesla and other EVs"},
                    {"name": "TeslaFi", "url": "https://teslafi.com", "desc": "Tesla data logger — track efficiency, battery health, trips, and charging"},
                ],
            },
            {
                "title": "Energy, Solar & Compute",
                "resources": [
                    {"name": "Tesla Energy", "url": "https://www.tesla.com/energy", "desc": "Megapack, Powerwall, and utility-scale storage — Tesla's energy business"},
                    {"name": "Tesla Solar", "url": "https://www.tesla.com/solarpanels", "desc": "Solar panels and Solar Roof — residential generation paired with Powerwall"},
                    {"name": "Tesla AI Day Presentations", "url": "https://www.youtube.com/results?search_query=tesla+ai+day", "desc": "Technical presentations on FSD, Optimus, Cortex, and Dojo"},
                    {"name": "Tesla Master Plan", "url": "https://www.tesla.com/blog/master-plan-part-3", "desc": "Tesla's vision for sustainable energy — Master Plan Part 3"},
                ],
            },
            {
                "title": "Learning & Deep Dives",
                "resources": [
                    {"name": "Sandy Munro", "url": "https://www.youtube.com/@MunroLive", "desc": "Engineering teardowns and manufacturing analysis of Tesla vehicles"},
                    {"name": "Third Row Tesla", "url": "https://www.youtube.com/@thirdrowtesla", "desc": "In-depth Tesla interviews and analysis from the community"},
                ],
            },
        ],
        "tools": [
            {"name": "TradingView", "url": "https://www.tradingview.com/symbols/NASDAQ-TSLA/", "desc": "Advanced TSLA charting, technical analysis, and community ideas", "badge": "Free tier"},
            {"name": "Yahoo Finance", "url": "https://finance.yahoo.com/quote/TSLA", "desc": "Real-time TSLA quotes, financials, analyst ratings, and news", "badge": "Free"},
            {"name": "PlugShare", "url": "https://www.plugshare.com", "desc": "Find Superchargers and charging stations anywhere — essential for road trips", "badge": "Free"},
            {"name": "A Better Route Planner", "url": "https://abetterrouteplanner.com", "desc": "Plan EV road trips with accurate range estimates and charging stops", "badge": "Free"},
            {"name": "TeslaFi", "url": "https://teslafi.com", "desc": "Track your Tesla's efficiency, charging, battery degradation, and trip data", "badge": "Paid"},
            {"name": "Optiwatt", "url": "https://getoptiwatt.com", "desc": "Smart Tesla charging — schedule charging for the cheapest electricity rates", "badge": "Free"},
        ],
        "faq": [
            {"q": "What is FSD (Full Self-Driving)?", "a": "FSD is Tesla's advanced driver-assistance system that aims to enable fully autonomous driving. It uses cameras and neural networks to navigate roads, handle intersections, and park. As of 2026, FSD (Supervised) requires driver attention at all times — it's not yet fully autonomous, but Tesla is working toward unsupervised capability with its robotaxi program."},
            {"q": "What does 'shorts' mean in Tesla Shorts Time?", "a": "In stock market terminology, 'shorting' means betting that a stock's price will go down. Tesla has historically been one of the most-shorted stocks on the market. 'Tesla Shorts Time' plays on this — suggesting that time is running out for those betting against Tesla, as the company continues to grow and prove skeptics wrong."},
            {"q": "What is a Gigafactory?", "a": "A Gigafactory is Tesla's term for its massive manufacturing facilities. The name comes from 'giga' (billion) — these factories produce batteries and vehicles at a scale measured in gigawatt-hours. Tesla operates Gigafactories in Nevada, Shanghai, Berlin, and Texas, each producing hundreds of thousands of vehicles per year."},
            {"q": "What is the Tesla Megapack?", "a": "The Megapack is Tesla's utility-scale battery storage product. Each unit stores up to 4 MWh of energy — enough to power about 3,600 homes for one hour. Utilities and grid operators use Megapacks to store renewable energy from solar and wind farms, stabilize the grid, and replace fossil fuel peaker plants."},
            {"q": "What does TSLA's P/E ratio mean?", "a": "The Price-to-Earnings (P/E) ratio shows how much investors pay per dollar of Tesla's earnings. A high P/E (Tesla's is often 50-100+) means investors expect strong future growth. For comparison, traditional automakers trade at P/E ratios of 5-15. Tesla's premium reflects the market pricing in its AI, energy, and robotaxi potential beyond just car sales."},
        ],
        "referral": {
            "url": "https://ts.la/patrick84289",
            "heading": "Buy a Tesla & Get Free Stuff",
            "cta": "Order a Tesla with Free FSD Trial",
            "intro": "Use our referral link when ordering your new Tesla and you'll receive free benefits at no extra cost. It's Tesla's way of rewarding customers who spread the word.",
            "benefits_heading": "Vehicle Benefits",
            "disclosure": "This is a referral link: when you order through it, the show may also receive a referral reward from Tesla.",
            "buyer_benefits": [
                "3 months of Full Self-Driving (Supervised) free — a $297 value",
                "Works on Model 3, Model Y, and Cybertruck orders",
                "No extra cost — the referral discount is applied automatically",
            ],
            "energy_benefits": [
                "$400 rebate on Solar Panels or Solar Roof installations",
                "Rebates available on Powerwall 3 installations",
            ],
            "how_to_steps": [
                "Click our referral link below to visit Tesla.com",
                "Configure your vehicle (Model 3, Model Y, or Cybertruck) or energy product",
                "Place your order — the referral is applied automatically at checkout",
                "Enjoy 3 free months of FSD Supervised when you take delivery",
            ],
            "fine_print": "Referral benefits are subject to Tesla's current program terms and may change. Must be applied at time of order — cannot be added after purchase. Applies to new vehicle and energy product orders only. See Tesla.com for full details.",
        },
    },
    "omni_view": {
        "picker_tags": {
            "topics": ["world-news", "politics", "balanced"],
            "audience": ["professionals", "citizens"],
            "language": ["english"],
        },
        "name": "Omni View",
        "slug": "omni_view",
        "display_order": 3,
        "description": "The day's most important stories worldwide — calm, balanced, in plain language.",
        "show_page": "omni-view.html",
        "summaries_page": "omni-view-summaries.html",
        "json_path": "digests/omni_view/summaries_omni.json",
        "json_format": "wrapped",
        "rss_file": "omni_view_podcast.rss",
        "podcast_image": "assets/covers/omni-view.jpg",
        "x_account": "omniviewnews",
        "brand_color": "#0B6FD6",
        "brand_color_dark": "#0B1B3B",
        "tagline": "See every side. Decide for yourself.",
        "hero_tagline": "See every side. Decide for yourself.",
        "schedule": "Daily",
        "episode_length": "~12 min",
        "about_text": "Omni View is a calm daily briefing on the day's most important stories worldwide — every region, every side of the spectrum, in plain language a curious teenager and a retired professor can both follow. Real disagreements are presented at their strongest with named advocates; gossip and clickbait are left at the door; and every episode includes one story about what's actually being done.",
        "about_host": "Hosted by Patrick in Vancouver. Helping you form your own informed opinions through balanced, multi-perspective coverage.",
        "description_long": "A calm daily briefing on the day's most important stories worldwide — every region, every side, in plain language for everyone from teens to seniors. Genuine disagreements presented at their strongest with named advocates, one progress story every day, and each episode ends by pointing you to a second perspective worth reading — so you can decide for yourself.",
        "related_show": "nerra_daily",
        "related_reason": "If you enjoy Omni View, you might also like Nerra Daily — the network's English shows, in one listen every morning.",
        "apple_podcasts_url": "https://podcasts.apple.com/us/podcast/omni-view-balanced-news-perspectives/id1885661594",
        "spotify_url": "https://open.spotify.com/show/4KuOgvZMm4Mweorshrm2qR",
        "theme_color": "#0B6FD6",
        "meta_description": "Omni View — the day's most important world news, explained calmly from every side. A daily balanced briefing in plain language, without clickbait or spin.",
        "meta_keywords": "world news, daily briefing, balanced perspectives, media literacy, plain language, unbiased reporting",
        "audience": "For anyone — teenagers to seniors — who wants to actually understand the day's news without clickbait, doom, or spin.",
        "source_highlights": ["BBC", "NPR", "WSJ", "Al Jazeera", "Nikkei Asia", "AllAfrica"],
        "resource_categories": [
            {
                "title": "Media Bias & Literacy Tools",
                "resources": [
                    {"name": "AllSides Media Bias Ratings", "url": "https://www.allsides.com/media-bias/ratings", "desc": "See where 800+ news sources fall on the political spectrum — crowd-sourced and editorial ratings"},
                    {"name": "Ad Fontes Media Bias Chart", "url": "https://adfontesmedia.com", "desc": "Interactive chart rating news sources on reliability and political bias"},
                    {"name": "Media Bias/Fact Check", "url": "https://mediabiasfactcheck.com", "desc": "Independent media bias and factual reporting database — 7,000+ sources rated"},
                    {"name": "The News Literacy Project", "url": "https://newslit.org", "desc": "Free tools and lessons for evaluating news credibility — great for students and adults"},
                    {"name": "First Draft News", "url": "https://firstdraftnews.org", "desc": "Research and training on misinformation, disinformation, and media manipulation"},
                ],
            },
            {
                "title": "Wire Services & Neutral Sources",
                "resources": [
                    {"name": "Reuters", "url": "https://www.reuters.com", "desc": "Global wire service known for factual, neutral reporting across politics and business"},
                    {"name": "AP News", "url": "https://apnews.com", "desc": "Non-profit global news wire — one of the most trusted sources for straight news"},
                    {"name": "BBC News", "url": "https://www.bbc.com/news", "desc": "British public broadcaster — comprehensive international coverage with editorial standards"},
                    {"name": "NPR", "url": "https://www.npr.org", "desc": "US public radio — in-depth reporting on politics, culture, science, and economics"},
                    {"name": "PBS NewsHour", "url": "https://www.pbs.org/newshour/", "desc": "US public television news — long-form reporting without commercial pressure"},
                ],
            },
            {
                "title": "Left-Leaning Sources",
                "resources": [
                    {"name": "The Guardian", "url": "https://www.theguardian.com", "desc": "UK-based global coverage with progressive editorial perspective — free, no paywall"},
                    {"name": "The Intercept", "url": "https://theintercept.com", "desc": "Investigative journalism focused on civil liberties, government accountability, and justice"},
                    {"name": "Mother Jones", "url": "https://www.motherjones.com", "desc": "Investigative reporting on politics, environment, and social justice"},
                    {"name": "Vox", "url": "https://www.vox.com", "desc": "Explanatory journalism — complex stories broken down with context and data"},
                ],
            },
            {
                "title": "Right-Leaning Sources",
                "resources": [
                    {"name": "Wall Street Journal", "url": "https://www.wsj.com", "desc": "Business and financial news with center-right editorial perspective"},
                    {"name": "National Review", "url": "https://www.nationalreview.com", "desc": "Conservative commentary and analysis on politics, culture, and policy"},
                    {"name": "The Dispatch", "url": "https://thedispatch.com", "desc": "Fact-based conservative journalism — emphasis on accuracy over outrage"},
                    {"name": "Reason", "url": "https://reason.com", "desc": "Libertarian perspective on politics, culture, and ideas — free markets and individual liberty"},
                ],
            },
            {
                "title": "International Perspectives",
                "resources": [
                    {"name": "Al Jazeera English", "url": "https://www.aljazeera.com", "desc": "Middle East-based global coverage — perspectives often underrepresented in Western media"},
                    {"name": "Deutsche Welle (DW)", "url": "https://www.dw.com/en/", "desc": "Germany's international broadcaster — European perspective on global events"},
                    {"name": "France 24", "url": "https://www.france24.com/en/", "desc": "French international news — European and African coverage with global lens"},
                    {"name": "South China Morning Post", "url": "https://www.scmp.com", "desc": "Hong Kong-based English coverage of China and Asia-Pacific affairs"},
                ],
            },
            {
                "title": "Fact-Checking",
                "resources": [
                    {"name": "FactCheck.org", "url": "https://www.factcheck.org", "desc": "Non-partisan fact-checking from the Annenberg Public Policy Center at UPenn"},
                    {"name": "PolitiFact", "url": "https://www.politifact.com", "desc": "Pulitzer Prize-winning fact-checking — rates claims on a Truth-O-Meter scale"},
                    {"name": "Snopes", "url": "https://www.snopes.com", "desc": "The internet's oldest fact-checking site — urban legends, viral claims, and political checks"},
                    {"name": "Full Fact", "url": "https://fullfact.org", "desc": "UK's independent fact-checking charity — clear verdicts on public claims"},
                ],
            },
        ],
        "tools": [
            {"name": "Ground News", "url": "https://ground.news", "desc": "See how left, center, and right outlets cover the same story side by side", "badge": "Freemium"},
            {"name": "AllSides", "url": "https://www.allsides.com", "desc": "Balanced news feed showing headlines from left, center, and right perspectives", "badge": "Free"},
            {"name": "Feedly", "url": "https://feedly.com", "desc": "Build your own balanced news feed from multiple sources — organize by topic and bias", "badge": "Free tier"},
            {"name": "Perplexity", "url": "https://www.perplexity.ai", "desc": "AI-powered research tool — ask questions and get sourced answers from across the web", "badge": "Free tier"},
            {"name": "Google News", "url": "https://news.google.com", "desc": "Aggregated headlines from thousands of sources — see full coverage of any story", "badge": "Free"},
        ],
        "faq": [
            {"q": "What is media bias?", "a": "Media bias is the tendency of a news outlet to present information in a way that favors a particular political viewpoint, ideology, or narrative. It can appear in story selection (what gets covered), framing (how it's described), word choice, and source selection. Every outlet has some degree of bias — the key is recognizing it and reading multiple perspectives."},
            {"q": "What's the difference between news and opinion?", "a": "News reporting aims to present facts — who, what, when, where, why — with minimal editorial interpretation. Opinion pieces (editorials, columns, op-eds) express the author's views and arguments about those facts. Many outlets mix both, which is why media literacy matters. Look for labels like 'Opinion,' 'Analysis,' or 'Editorial' to distinguish them."},
            {"q": "What is a wire service?", "a": "A wire service (like AP, Reuters, or AFP) is a news organization that gathers and distributes news to other media outlets. They focus on straight factual reporting without editorial slant, because their stories are used by newspapers, TV stations, and websites across the political spectrum. Wire service reports are generally considered among the most reliable news sources."},
            {"q": "How do I identify misinformation?", "a": "Check multiple sources — if only one outlet reports something, be skeptical. Look at the source's track record on fact-checking databases. Check if the story cites primary sources (documents, studies, official statements). Be wary of emotional headlines, anonymous sources without corroboration, and stories that perfectly confirm your existing beliefs. When in doubt, check FactCheck.org or Snopes."},
            {"q": "Why does Omni View cover sources from 'both sides'?", "a": "Because no single perspective has a monopoly on truth. Stories look different depending on which facts are emphasized, which sources are quoted, and what context is provided. By presenting perspectives from across the political spectrum, Omni View helps you see the full picture and form your own informed opinions — rather than having your views shaped by a single outlet's editorial choices."},
        ],
    },
    "fascinating_frontiers": {
        "picker_tags": {
            "topics": ["space", "astronomy", "science"],
            "audience": ["enthusiasts", "students"],
            "language": ["english"],
        },
        "name": "Fascinating Frontiers",
        "slug": "fascinating_frontiers",
        "display_order": 5,
        "description": "Daily space and astronomy news digest.",
        "show_page": "fascinating-frontiers.html",
        "summaries_page": "fascinating-frontiers-summaries.html",
        "json_path": "digests/fascinating_frontiers/summaries_space.json",
        "json_format": "wrapped",
        "rss_file": "fascinating_frontiers_podcast.rss",
        "podcast_image": "assets/covers/fascinating-frontiers.jpg",
        "x_account": "planetterrian",
        "brand_color": "#6B47FF",
        "brand_color_dark": "#4f46e5",
        "tagline": "Journey to the stars with today's discoveries.",
        "hero_tagline": "Journey to the stars with today's discoveries.",
        "schedule": "Daily",
        "episode_length": "~15 min",
        "about_text": "Daily space and astronomy news covering mission updates, cosmic discoveries, exoplanet breakthroughs, and rocket launches. From NASA and ESA to SpaceX and beyond.",
        "about_host": "Hosted by Patrick in Vancouver, bringing the cosmos to your ears.",
        "description_long": "Daily space and astronomy news covering mission updates, cosmic discoveries, exoplanet breakthroughs, and rocket launches. From NASA and ESA to SpaceX and beyond — the universe is more exciting than you think.",
        "related_show": "planetterrian",
        "related_reason": "If you enjoy Fascinating Frontiers, you might also like Planetterrian Daily — daily science, longevity, and health discoveries.",
        "apple_podcasts_url": "https://podcasts.apple.com/us/podcast/fascinating-frontiers/id1864803923",
        "spotify_url": "https://open.spotify.com/show/61S2fHlitcYUZZ0PmCkJYE",
        "theme_color": "#6B47FF",
        "meta_description": "Fascinating Frontiers — Daily space and astronomy news podcast. Mission updates, cosmic discoveries, and rocket launches.",
        "meta_keywords": "space podcast, astronomy news, NASA discoveries, space exploration, Fascinating Frontiers",
        "audience": "For space enthusiasts, amateur astronomers, students, and anyone who looks up and wonders what's out there.",
        "source_highlights": ["NASA", "ESA", "Space.com", "SpaceNews"],
        "resource_categories": [
            {
                "title": "Space Agencies",
                "resources": [
                    {"name": "NASA", "url": "https://www.nasa.gov", "desc": "Official NASA mission updates, images, and research — the world's largest space agency"},
                    {"name": "ESA", "url": "https://www.esa.int", "desc": "European Space Agency — Rosalind Franklin rover, Ariane rockets, and Earth observation"},
                    {"name": "JAXA", "url": "https://global.jaxa.jp", "desc": "Japan Aerospace Exploration Agency — Hayabusa asteroid missions and lunar exploration"},
                    {"name": "ISRO", "url": "https://www.isro.gov.in", "desc": "Indian Space Research Organisation — Chandrayaan lunar missions and Mars Orbiter"},
                    {"name": "CSA", "url": "https://www.asc-csa.gc.ca/eng/", "desc": "Canadian Space Agency — Canadarm, Chris Hadfield's agency, and Arctic Earth observation"},
                ],
            },
            {
                "title": "News & Journalism",
                "resources": [
                    {"name": "Space.com", "url": "https://www.space.com", "desc": "Space news, stargazing guides, and astronomy explainers — the go-to popular source"},
                    {"name": "SpaceNews", "url": "https://spacenews.com", "desc": "Industry-focused space journalism — policy, launches, satellites, and business"},
                    {"name": "Spaceflight Now", "url": "https://spaceflightnow.com", "desc": "Launch tracking, mission updates, and real-time coverage of rocket launches"},
                    {"name": "Universe Today", "url": "https://www.universetoday.com", "desc": "Astronomy and space exploration news written for enthusiasts by enthusiasts"},
                    {"name": "The Planetary Society", "url": "https://www.planetary.org", "desc": "Space exploration advocacy, citizen science, and Carl Sagan's legacy organization"},
                ],
            },
            {
                "title": "Citizen Science & Stargazing",
                "resources": [
                    {"name": "NASA APOD", "url": "https://apod.nasa.gov", "desc": "Astronomy Picture of the Day — a stunning new cosmic image with expert explanation every day"},
                    {"name": "Heavens-Above", "url": "https://www.heavens-above.com", "desc": "Track satellites, ISS passes, and planets for your location — essential for observers"},
                    {"name": "Zooniverse", "url": "https://www.zooniverse.org", "desc": "Citizen science projects — help classify galaxies, discover exoplanets, and hunt asteroids"},
                    {"name": "Globe at Night", "url": "https://www.globeatnight.org", "desc": "Citizen science program measuring light pollution — contribute from your backyard"},
                    {"name": "Sky & Telescope", "url": "https://skyandtelescope.org", "desc": "Observing guides, equipment reviews, and astronomical event calendars for amateur astronomers"},
                ],
            },
            {
                "title": "Telescopes & Missions",
                "resources": [
                    {"name": "Webb Telescope", "url": "https://webbtelescope.org", "desc": "James Webb Space Telescope — the most powerful space telescope ever built, images and science"},
                    {"name": "Hubble Site", "url": "https://hubblesite.org", "desc": "Hubble Space Telescope gallery, news, and 35+ years of iconic cosmic images"},
                    {"name": "NASA Mars Exploration", "url": "https://mars.nasa.gov", "desc": "Perseverance rover, Ingenuity helicopter, and the journey to send humans to Mars"},
                    {"name": "NASA Exoplanet Archive", "url": "https://exoplanetarchive.ipac.caltech.edu", "desc": "Database of 5,700+ confirmed exoplanets — search, filter, and explore alien worlds"},
                    {"name": "SpaceX", "url": "https://www.spacex.com", "desc": "Starship development, Falcon 9 launches, and the mission to make humanity multiplanetary"},
                ],
            },
            {
                "title": "Learning & Courses",
                "resources": [
                    {"name": "Crash Course Astronomy", "url": "https://www.youtube.com/playlist?list=PL8dPuuaLjXtPAJr1ysd5yGIyiSFuh0mIL", "desc": "46 free episodes covering the solar system to cosmology — fun, fast, and accurate"},
                    {"name": "Khan Academy Cosmology", "url": "https://www.khanacademy.org/science/cosmology-and-astronomy", "desc": "Free lessons on stars, galaxies, and the Big Bang — great for students"},
                    {"name": "AstroBites", "url": "https://astrobites.org", "desc": "Graduate students summarize the latest astrophysics papers in plain language — daily"},
                    {"name": "ESA Kids", "url": "https://www.esa.int/kids/en/home", "desc": "Space explained for young learners — games, activities, and mission guides from ESA"},
                ],
            },
        ],
        "tools": [
            {"name": "Stellarium", "url": "https://stellarium-web.org", "desc": "Free planetarium in your browser — see tonight's sky from any location on Earth", "badge": "Free"},
            {"name": "NASA Eyes", "url": "https://eyes.nasa.gov", "desc": "3D visualization of the solar system, Earth, and active NASA missions in real time", "badge": "Free"},
            {"name": "Heavens-Above", "url": "https://www.heavens-above.com", "desc": "Track the ISS, Starlink trains, and bright satellites passing over your city", "badge": "Free"},
            {"name": "SkySafari", "url": "https://skysafariastronomy.com", "desc": "Point your phone at the sky to identify stars, planets, and constellations instantly", "badge": "Freemium"},
            {"name": "SpaceX Launch Tracker", "url": "https://www.spacex.com/launches/", "desc": "Upcoming and past SpaceX launches — schedules, webcasts, and mission details", "badge": "Free"},
            {"name": "Spot The Station", "url": "https://spotthestation.nasa.gov", "desc": "NASA's official ISS sighting tool — get alerts when the station flies over your area", "badge": "Free"},
        ],
        "faq": [
            {"q": "What is an exoplanet?", "a": "An exoplanet is a planet that orbits a star outside our solar system. Over 5,700 exoplanets have been confirmed as of 2026, with thousands more candidates awaiting verification. They range from scorching hot Jupiters to potentially habitable rocky worlds. NASA's TESS and the James Webb Space Telescope are the primary tools for finding and studying them."},
            {"q": "How does the James Webb Space Telescope work?", "a": "JWST is an infrared space telescope with a 6.5-meter gold-coated mirror (compared to Hubble's 2.4m). It orbits the Sun at the L2 Lagrange point, 1.5 million km from Earth, where its sunshield keeps instruments at -233C. By observing in infrared, Webb can see through cosmic dust, study the atmospheres of exoplanets, and detect light from the earliest galaxies formed after the Big Bang."},
            {"q": "What is a light-year?", "a": "A light-year is the distance light travels in one year — about 9.46 trillion kilometers (5.88 trillion miles). It's used because space distances are so vast that kilometers become meaningless. For scale: the nearest star (Proxima Centauri) is 4.24 light-years away. The Milky Way galaxy is about 100,000 light-years across. The observable universe extends 46 billion light-years in every direction."},
            {"q": "What's the difference between NASA, ESA, and SpaceX?", "a": "NASA (US) and ESA (Europe) are government space agencies funded by taxpayers — they do science, exploration, and Earth observation. SpaceX is a private company founded by Elon Musk that builds rockets and spacecraft. SpaceX focuses on making space access cheaper (reusable Falcon 9, Starship), while NASA and ESA define scientific missions. They often work together — SpaceX launches NASA astronauts to the ISS."},
            {"q": "How can I see the ISS?", "a": "The International Space Station is the third brightest object in the night sky (after the Sun and Moon). It looks like a fast-moving bright star crossing the sky in 3-5 minutes. Use NASA's Spot The Station website or the Heavens-Above app to get exact times for your location. Best sightings happen just after sunset or before sunrise when the station catches sunlight against a dark sky."},
        ],
    },
    "planetterrian": {
        # Sep 2026 strand grouping (docs/new_shows_plan_2026_09_22.md §2f).
        "strand": "health",
        "picker_tags": {
            "topics": ["longevity", "biotech", "health", "science"],
            "audience": ["professionals", "enthusiasts"],
            "language": ["english"],
        },
        "name": "Planetterrian Daily",
        "slug": "planetterrian",
        "display_order": 2,
        "description": "Daily science, longevity, and health discoveries.",
        "show_page": "planetterrian.html",
        "summaries_page": "planetterrian-summaries.html",
        "json_path": "digests/planetterrian/summaries_planet.json",
        "json_format": "wrapped",
        "rss_file": "planetterrian_podcast.rss",
        "podcast_image": "assets/covers/planetterrian-daily.jpg",
        "x_account": "planetterrian",
        "brand_color": "#017A99",
        # Hero VML / gradient endpoint — must be DARKER than brand_color
        # so white text on the Outlook fallback (and the gradient's
        # darker stop) clears WCAG AA. The previous #35B5C4 was *lighter*
        # than the brand and white-on-it measured 2.45:1 in May 2026
        # newsletter audits. #005A75 measures 7.72:1.
        "brand_color_dark": "#005A75",
        "tagline": "Science, longevity, and the frontier of human health.",
        "hero_tagline": "Science, longevity, and the frontier of human health.",
        "schedule": "Daily",
        "episode_length": "~15 min",
        "about_text": "Daily discoveries in longevity science, genetics, biotech, CRISPR, neuroscience, and health research. If it could extend your healthspan or change medicine, we cover it.",
        "about_host": "Hosted by Patrick in Vancouver. A tribe of forward-thinking innovators.",
        "description_long": "Daily discoveries in longevity science, genetics, biotech, CRISPR, neuroscience, and health research. If it could extend your healthspan or change medicine, we cover it.",
        # Nov 25 2026 (market review 9c): Longevity Weekly had 48 downloads
        # in 30 days and only Peptides linked to it; Planetterrian's daily
        # longevity listeners are its nearest audience on the network.
        "related_show": "longevity",
        "related_reason": "If you enjoy Planetterrian Daily, you might also like Longevity Weekly — every Wednesday, the week's aging research with each finding's evidence level.",
        "apple_podcasts_url": "https://podcasts.apple.com/us/podcast/planetterrian-daily/id1857782085",
        "spotify_url": "https://open.spotify.com/show/0GgrsEDFLaZfTOQkQm5DI2",
        "theme_color": "#017A99",
        "meta_description": "Planetterrian Daily — Science, longevity, and health discoveries. Genetics, biotech, CRISPR, and more.",
        "meta_keywords": "science podcast, longevity research, health discoveries, Planetterrian Daily, biotech news",
        "audience": "For the health-curious, longevity enthusiasts, biohackers, and anyone who wants tomorrow's medicine explained today.",
        "source_highlights": ["Nature", "Science", "Cell", "New Scientist"],
        "resource_categories": [
            {
                "title": "Journals & Research",
                "resources": [
                    {"name": "Nature", "url": "https://www.nature.com", "desc": "The world's premier multidisciplinary science journal — breakthrough research across all fields"},
                    {"name": "Science (AAAS)", "url": "https://www.science.org", "desc": "Peer-reviewed research and news from the American Association for the Advancement of Science"},
                    {"name": "Cell", "url": "https://www.cell.com", "desc": "Leading journal for molecular biology, genetics, and cell biology research"},
                    {"name": "PubMed", "url": "https://pubmed.ncbi.nlm.nih.gov", "desc": "Free database of 36M+ biomedical research papers — search any health or science topic"},
                    {"name": "Quanta Magazine", "url": "https://www.quantamagazine.org", "desc": "Accessible, beautifully written coverage of math, physics, and biology research"},
                ],
            },
            {
                "title": "Longevity Science",
                "resources": [
                    {"name": "Lifespan.io", "url": "https://www.lifespan.io", "desc": "Longevity research news, rejuvenation science tracker, and clinical trial database"},
                    {"name": "Longevity Technology", "url": "https://longevity.technology", "desc": "Industry news on longevity biotech, startups, and anti-aging interventions"},
                    {"name": "David Sinclair Lab", "url": "https://sinclair.hms.harvard.edu", "desc": "Harvard geneticist's lab — NAD+, sirtuins, and aging reversal research"},
                    {"name": "SENS Research Foundation", "url": "https://www.sens.org", "desc": "Aubrey de Grey's foundation funding damage-repair approaches to aging"},
                    {"name": "ClinicalTrials.gov", "url": "https://clinicaltrials.gov", "desc": "Database of 450,000+ clinical studies — search for longevity, anti-aging, and health trials"},
                ],
            },
            {
                "title": "Health & Nutrition",
                "resources": [
                    {"name": "Examine.com", "url": "https://examine.com", "desc": "Evidence-based supplement and nutrition research — no ads, no hype, just science"},
                    {"name": "Healthline", "url": "https://www.healthline.com", "desc": "Medical information reviewed by doctors — conditions, treatments, and wellness"},
                    {"name": "Nutritionfacts.org", "url": "https://nutritionfacts.org", "desc": "Dr. Michael Greger's free database of nutrition research — video summaries of studies"},
                    {"name": "Harvard Health", "url": "https://www.health.harvard.edu", "desc": "Health information from Harvard Medical School — trusted, peer-reviewed content"},
                    {"name": "Mayo Clinic", "url": "https://www.mayoclinic.org", "desc": "Patient-friendly health information from one of the world's top medical centers"},
                ],
            },
            {
                "title": "Biotech & CRISPR",
                "resources": [
                    {"name": "STAT News", "url": "https://www.statnews.com", "desc": "Health and medicine journalism — biotech, pharma, and life science industry coverage"},
                    {"name": "Genetic Engineering News", "url": "https://www.genengnews.com", "desc": "Biotech industry news — CRISPR, gene therapy, cell therapy, and drug development"},
                    {"name": "The CRISPR Journal", "url": "https://www.liebertpub.com/loi/crispr", "desc": "Peer-reviewed journal dedicated to CRISPR gene editing research and applications"},
                    {"name": "Broad Institute", "url": "https://www.broadinstitute.org", "desc": "MIT-Harvard genomics research institute — home of key CRISPR innovations"},
                ],
            },
            {
                "title": "Mental Health & Neuroscience",
                "resources": [
                    {"name": "Huberman Lab", "url": "https://www.hubermanlab.com", "desc": "Stanford neuroscientist Andrew Huberman's podcast and protocols for brain and body optimization"},
                    {"name": "BrainFacts.org", "url": "https://www.brainfacts.org", "desc": "Neuroscience education from the Society for Neuroscience — brain basics to cutting-edge research"},
                    {"name": "NIMH", "url": "https://www.nimh.nih.gov", "desc": "National Institute of Mental Health — research, statistics, and clinical trial information"},
                    {"name": "Neuroscience News", "url": "https://neurosciencenews.com", "desc": "Daily neuroscience research summaries — psychology, AI, and brain science"},
                ],
            },
        ],
        "tools": [
            {"name": "PubMed", "url": "https://pubmed.ncbi.nlm.nih.gov", "desc": "Search 36M+ biomedical papers — the essential tool for finding health and science research", "badge": "Free"},
            {"name": "Examine.com", "url": "https://examine.com", "desc": "Look up any supplement or nutrient — see what the research actually says, not marketing claims", "badge": "Free tier"},
            {"name": "Cronometer", "url": "https://cronometer.com", "desc": "Track nutrition, micronutrients, and macros with the most detailed food database available", "badge": "Free tier"},
            {"name": "Oura Ring", "url": "https://ouraring.com", "desc": "Sleep, recovery, and readiness tracking — used by longevity researchers for personal data", "badge": "Hardware"},
            {"name": "InsideTracker", "url": "https://www.insidetracker.com", "desc": "Blood biomarker analysis with personalized health recommendations based on your biology", "badge": "Paid"},
        ],
        "faq": [
            {"q": "What is healthspan vs lifespan?", "a": "Lifespan is how long you live. Healthspan is how long you live in good health — free from chronic disease and disability. Longevity researchers increasingly focus on healthspan because living to 100 matters less if the last 20 years are spent in poor health. The goal is to compress morbidity — keeping you healthy and active until very late in life."},
            {"q": "What is CRISPR?", "a": "CRISPR (Clustered Regularly Interspaced Short Palindromic Repeats) is a revolutionary gene-editing tool that allows scientists to precisely cut, delete, or modify DNA sequences. Think of it as molecular scissors with a GPS — you can target a specific gene and change it. It's being used to develop treatments for sickle cell disease, certain cancers, and inherited genetic conditions. The 2020 Nobel Prize in Chemistry was awarded for this technology."},
            {"q": "What are senolytics?", "a": "Senolytics are drugs that selectively destroy senescent cells — 'zombie cells' that have stopped dividing but refuse to die. These cells accumulate with age and secrete inflammatory signals that damage surrounding tissue, contributing to aging and age-related diseases. Senolytic drugs like dasatinib + quercetin and fisetin are being studied in clinical trials. Early results suggest they may improve physical function and reduce inflammation in older adults."},
            {"q": "What is NAD+ and why does it matter?", "a": "NAD+ (Nicotinamide Adenine Dinucleotide) is a coenzyme found in every cell that's essential for energy metabolism, DNA repair, and cellular signaling. NAD+ levels decline with age — by age 50, you may have half the NAD+ you had at 20. Researchers like David Sinclair believe boosting NAD+ (via precursors like NMN or NR) could slow aging. Clinical trials are underway, but results are still preliminary."},
            {"q": "What is a clinical trial?", "a": "A clinical trial is a research study that tests a medical treatment, drug, or intervention in human volunteers. Trials progress through phases: Phase 1 tests safety (small group), Phase 2 tests effectiveness (larger group), Phase 3 compares to existing treatments (thousands of participants), and Phase 4 monitors long-term effects after approval. You can search for trials at ClinicalTrials.gov — some actively recruit participants."},
        ],
    },
    "env_intel": {
        "picker_tags": {
            "topics": ["environment", "climate", "regulatory"],
            "audience": ["professionals"],
            "language": ["english"],
        },
        "name": "Environmental Intelligence",
        "slug": "env_intel",
        "display_order": 8,
        "description": "Weekly environmental regulatory and compliance briefing, every Monday.",
        "show_page": "env-intel.html",
        "summaries_page": "env-intel-summaries.html",
        "json_path": "digests/env_intel/summaries_env_intel.json",
        # env_intel's summaries JSON is in the network-standard wrapped
        # form ``{"podcast": ..., "summaries": [...]}``. This entry was
        # previously ``"array"`` — a mis-pin that made the show page's
        # JS path return an empty list and silently fall back to the
        # RSS-from-file path, which doesn't sort items by pubDate, so
        # the page showed ``Ep 2`` (the OLDEST item in the file) as
        # "Latest Episode" instead of the actual latest ``Ep 35``.
        # Operator caught (May 23 2026 screenshot). Every other show
        # in NETWORK_SHOWS already uses ``"wrapped"``.
        "json_format": "wrapped",
        "rss_file": "env_intel_podcast.rss",
        "podcast_image": "assets/covers/environmental-intelligence.jpg",
        # EI posts via the Tesla X app (see CLAUDE.md) but it is not the
        # show's own handle — the show page was embedding a Tesla timeline
        # under "Latest from @teslashortstime" (Sep 2026 review).
        "x_account": None,
        "brand_color": "#1B5E20",
        "brand_color_dark": "#0D3B0F",
        "tagline": "Environmental regulatory and compliance briefing.",
        "hero_tagline": "Environmental regulatory and compliance briefing.",
        "schedule": "Weekly — Mondays",
        "episode_length": "~10 min",
        "about_text": "Environmental regulatory, science, and compliance briefing for BC professionals. Covers contaminated sites, CEPA, emissions, carbon policy, PFAS, and remediation developments.",
        "about_host": "Hosted by Patrick in Vancouver.",
        "description_long": "Environmental regulatory, science, and compliance briefing for BC professionals. Covers contaminated sites, CEPA, emissions, carbon policy, PFAS, and remediation developments across Canada.",
        "related_show": "offshore_north",
        "related_reason": "If you enjoy Environmental Intelligence, you might also like Offshore North — a weekly show on ocean racing, where weather, routing and the sea itself decide the result.",
        "apple_podcasts_url": None,  # Not yet on Apple Podcasts
        "spotify_url": None,  # Not yet on Spotify
        "theme_color": "#1B5E20",
        "meta_description": "Environmental Intelligence — a weekly environmental regulatory and compliance briefing for BC professionals, every Monday.",
        "meta_keywords": "environmental intelligence, regulatory compliance, environmental briefings, Canadian environment",
        "audience": "For Canadian environmental professionals — contaminated sites consultants, regulators, lawyers, and lab scientists.",
        "source_highlights": ["Canada Gazette", "ECCC", "BC Ministry of Environment", "The Narwhal"],
        "resource_categories": [
            {
                "title": "Federal Regulation",
                "resources": [
                    {"name": "Canada Gazette", "url": "https://www.gazette.gc.ca", "desc": "Official source for proposed and enacted federal regulations — Part I (proposals) and Part II (final)"},
                    {"name": "ECCC", "url": "https://www.canada.ca/en/environment-climate-change.html", "desc": "Environment and Climate Change Canada — federal environmental policy, enforcement, and data"},
                    {"name": "CEPA Registry", "url": "https://www.canada.ca/en/environment-climate-change/services/canadian-environmental-protection-act-registry.html", "desc": "Canadian Environmental Protection Act registry — substance assessments and regulations"},
                    {"name": "Impact Assessment Agency", "url": "https://www.canada.ca/en/impact-assessment-agency.html", "desc": "Federal impact assessments for major projects — pipelines, mines, and infrastructure"},
                    {"name": "CCME", "url": "https://ccme.ca", "desc": "Canadian Council of Ministers of the Environment — national guidelines, standards, and water quality objectives"},
                ],
            },
            {
                "title": "BC & Provincial",
                "resources": [
                    {"name": "BC Site Remediation", "url": "https://www2.gov.bc.ca/gov/content/environment/air-land-water/site-remediation", "desc": "BC contaminated sites registry, CSR protocols, technical guidance, and site profiles"},
                    {"name": "BC ENV", "url": "https://www2.gov.bc.ca/gov/content/environment", "desc": "BC Ministry of Environment — permits, compliance, air/water quality, and wildlife"},
                    {"name": "BC Environmental Assessment Office", "url": "https://www.projects.eao.gov.bc.ca", "desc": "Track BC environmental assessments for major projects — mines, LNG, pipelines"},
                    {"name": "Alberta Energy Regulator", "url": "https://www.aer.ca", "desc": "Alberta's energy and environmental regulator — oil sands, pipelines, and reclamation"},
                    {"name": "Ontario MOE", "url": "https://www.ontario.ca/page/ministry-environment-conservation-parks", "desc": "Ontario environmental regulation — brownfields, air quality, and water resources"},
                ],
            },
            {
                "title": "Professional Associations",
                "resources": [
                    {"name": "CSAP (BC)", "url": "https://csapsociety.bc.ca", "desc": "Contaminated Sites Approved Professionals Society — BC's roster of qualified environmental professionals"},
                    {"name": "ECO Canada", "url": "https://eco.ca", "desc": "Environmental careers, training, and professional development across Canada"},
                    {"name": "APEGA", "url": "https://www.apega.ca", "desc": "Association of Professional Engineers and Geoscientists of Alberta — licensing and practice"},
                    {"name": "EGBC", "url": "https://www.egbc.ca", "desc": "Engineers and Geoscientists BC — professional regulation for BC environmental practitioners"},
                ],
            },
            {
                "title": "Contaminated Sites & Remediation",
                "resources": [
                    {"name": "Federal Contaminated Sites Inventory", "url": "https://www.tbs-sct.canada.ca/fcsi-rscf/home-accueil-eng.aspx", "desc": "Database of 24,000+ federal contaminated sites across Canada — searchable by province"},
                    {"name": "ITRC", "url": "https://www.itrcweb.org", "desc": "Interstate Technology and Regulatory Council — technical guidance on PFAS, vapour intrusion, and remediation"},
                    {"name": "CLU-IN", "url": "https://clu-in.org", "desc": "US EPA's contaminated site cleanup information — technologies, training, and case studies"},
                    {"name": "ASTM Environmental Standards", "url": "https://www.astm.org/products-services/standards-and-publications/standards/environmental-standards.html", "desc": "Phase I/II ESA standards (E1527, E1903) and environmental assessment protocols"},
                    {"name": "RemTech Symposium", "url": "https://www.esaa.org/remtech/", "desc": "Canada's premier remediation technology conference — ESAA annual event in Banff"},
                ],
            },
            {
                "title": "Environmental Science & Journalism",
                "resources": [
                    {"name": "The Narwhal", "url": "https://thenarwhal.ca", "desc": "Independent Canadian environmental investigative journalism — in-depth, evidence-based"},
                    {"name": "Ecojustice", "url": "https://ecojustice.ca", "desc": "Canada's leading environmental law charity — legal actions and policy advocacy"},
                    {"name": "Nature Climate Change", "url": "https://www.nature.com/nclimate/", "desc": "Peer-reviewed journal on climate change science, impacts, and policy"},
                    {"name": "Inside Climate News", "url": "https://insideclimatenews.org", "desc": "Pulitzer Prize-winning climate and energy journalism — US and global coverage"},
                ],
            },
        ],
        "tools": [
            {"name": "BC CSR Database", "url": "https://www2.gov.bc.ca/gov/content/environment/air-land-water/site-remediation/contaminated-sites", "desc": "Search BC's contaminated sites registry — site profiles, risk classifications, and remediation status", "badge": "Free"},
            {"name": "CCME Guidelines", "url": "https://ccme.ca/en/current-activities/canadian-environmental-quality-guidelines", "desc": "Canadian soil, water, and sediment quality guidelines — the foundation for site assessments", "badge": "Free"},
            {"name": "ERIS", "url": "https://www.eris.com", "desc": "Environmental risk information services — Phase I ESA database searches for Canadian and US sites", "badge": "Paid"},
            {"name": "Canada Gazette Alerts", "url": "https://www.gazette.gc.ca/cg-gc/subscribe-abonner-eng.html", "desc": "Subscribe to alerts for new federal environmental regulations and amendments", "badge": "Free"},
            {"name": "ArcGIS Environmental", "url": "https://www.esri.com/en-us/industries/environment/overview", "desc": "GIS mapping for environmental data — contaminated sites, watersheds, and monitoring wells", "badge": "Paid"},
        ],
        "faq": [
            {"q": "What is CEPA?", "a": "The Canadian Environmental Protection Act (CEPA 1999) is Canada's primary federal environmental law. It governs the assessment and management of toxic substances, pollution prevention, and environmental emergencies. CEPA gives the federal government authority to regulate chemicals, fuels, and wastes that pose risks to human health or the environment. It was significantly updated in 2023 (Bill S-5) to recognize the right to a healthy environment."},
            {"q": "What is a contaminated site?", "a": "A contaminated site is land or water where hazardous substances exceed regulatory standards and may pose risks to human health or the environment. Common contaminants include petroleum hydrocarbons (from gas stations), heavy metals (from industrial operations), chlorinated solvents (from dry cleaners), and PFAS (from firefighting foam). In BC, the Contaminated Sites Regulation (CSR) defines standards and the process for investigation, risk assessment, and remediation."},
            {"q": "What are PFAS?", "a": "PFAS (Per- and Polyfluoroalkyl Substances) are a group of 12,000+ synthetic chemicals known as 'forever chemicals' because they don't break down in the environment. Used since the 1950s in non-stick coatings, food packaging, firefighting foam, and waterproof clothing, PFAS contaminate groundwater, soil, and drinking water worldwide. Health concerns include cancer, thyroid disease, and immune system effects. Canada is developing federal PFAS regulations, and remediation is extremely challenging and costly."},
            {"q": "What is the CSR (Contaminated Sites Regulation)?", "a": "BC's Contaminated Sites Regulation sets numerical standards for soil, groundwater, vapour, and sediment quality. It defines when a site is 'contaminated' (exceeds standards) and the process for investigation, risk assessment, and remediation. Key concepts include: site profiles (disclosure triggers), preliminary and detailed site investigations, risk-based standards vs. generic standards, and certificates of compliance issued upon successful remediation."},
            {"q": "What does 'remediation' mean?", "a": "Remediation is the process of cleaning up contaminated land or groundwater to make it safe for its intended use. Methods include: excavation and disposal (dig-and-dump), in-situ treatment (treating contamination in place using bioremediation, chemical oxidation, or thermal treatment), pump-and-treat (extracting and treating groundwater), and risk management (containing contamination with barriers or institutional controls). The approach depends on contaminant type, site geology, and intended land use."},
        ],
    },
    "models_agents": {
        # Sep 2026 strand grouping (docs/new_shows_plan_2026_09_22.md §2f).
        "strand": "ai",
        "picker_tags": {
            "topics": ["ai", "tech", "research"],
            "audience": ["builders", "professionals"],
            "language": ["english"],
        },
        "name": "Models & Agents",
        "slug": "models_agents",
        "display_order": 1,
        "description": "Daily AI briefing on models, agent frameworks, and practical AI.",
        "show_page": "models-agents.html",
        "summaries_page": "models-agents-summaries.html",
        "json_path": "digests/models_agents/summaries_models_agents.json",
        "json_format": "wrapped",
        "rss_file": "models_agents_podcast.rss",
        "podcast_image": "assets/covers/models-agents.jpg",
        "x_account": None,
        "brand_color": "#7C3AED",
        "brand_color_dark": "#6D28D9",
        "tagline": "Daily AI models, agents, and practical developments.",
        "hero_tagline": "Daily AI models, agents, and practical developments.",
        "schedule": "Daily",
        "episode_length": "~10 min",
        "about_text": "Daily AI briefing covering new model releases, agent frameworks, and practical developments. From GPT and Claude to OpenClaw and Agent Zero — stay on top of the most exciting developments of our generation.",
        "about_host": "Hosted by Patrick in Vancouver.",
        "description_long": "Daily AI briefing covering new model releases, agent frameworks, and practical developments. From GPT and Claude to open-source projects — stay on top of the most exciting tech developments of our generation.",
        "related_show": "models_agents_beginners",
        "related_reason": "If you enjoy Models & Agents, you might also like Models & Agents for Beginners — the same AI news explained simply for newcomers.",
        "apple_podcasts_url": "https://podcasts.apple.com/us/podcast/models-agents/id1885231539",
        "spotify_url": "https://open.spotify.com/show/28dfMGTVsgQxPuUs7YoJYD",
        "theme_color": "#7C3AED",
        "meta_description": "Models & Agents — Daily AI briefing on models, agent frameworks, and practical AI developments.",
        "meta_keywords": "AI models, agent frameworks, LLM news, AI briefings, Models and Agents",
        "audience": "For developers building with AI, professionals adopting AI tools, and anyone who wants to stay ahead of the most transformative technology of our generation.",
        "source_highlights": ["OpenAI", "Anthropic", "Hugging Face", "arXiv"],
        "resource_categories": [
            {
                "title": "AI Labs & Research",
                "resources": [
                    {"name": "OpenAI", "url": "https://openai.com/research", "desc": "GPT, DALL-E, and Sora — research and blog posts from the makers of ChatGPT"},
                    {"name": "Anthropic", "url": "https://www.anthropic.com/research", "desc": "Claude model family — constitutional AI, safety research, and responsible scaling"},
                    {"name": "Google DeepMind", "url": "https://deepmind.google/research/", "desc": "Gemini, AlphaFold, and fundamental AI research — one of the world's top AI labs"},
                    {"name": "Meta AI (FAIR)", "url": "https://ai.meta.com/research/", "desc": "Llama open-source models, computer vision, and fundamental research"},
                    {"name": "Mistral AI", "url": "https://mistral.ai", "desc": "European AI lab building efficient open-weight models — Mixtral and Mistral Large"},
                    {"name": "arXiv AI", "url": "https://arxiv.org/list/cs.AI/recent", "desc": "Latest AI research preprints — papers drop here before journal publication"},
                ],
            },
            {
                "title": "Developer Tools & Frameworks",
                "resources": [
                    {"name": "Hugging Face", "url": "https://huggingface.co", "desc": "The GitHub of ML — 500K+ models, datasets, and Spaces demos. Essential for any AI developer"},
                    {"name": "LangChain", "url": "https://www.langchain.com", "desc": "Framework for building LLM-powered applications — chains, agents, and retrieval pipelines"},
                    {"name": "LlamaIndex", "url": "https://www.llamaindex.ai", "desc": "Data framework for LLM apps — connect your data to language models with RAG pipelines"},
                    {"name": "Ollama", "url": "https://ollama.com", "desc": "Run open-source LLMs locally — Llama, Mistral, Phi, and more on your own hardware"},
                    {"name": "Vercel AI SDK", "url": "https://sdk.vercel.ai", "desc": "TypeScript toolkit for building AI-powered web applications with streaming UI"},
                    {"name": "Weights & Biases", "url": "https://wandb.ai", "desc": "ML experiment tracking, model versioning, and dataset management for AI teams"},
                ],
            },
            {
                "title": "Benchmarks & Leaderboards",
                "resources": [
                    {"name": "LM Arena (Chatbot Arena)", "url": "https://lmarena.ai", "desc": "Crowdsourced LLM rankings — users vote on which model gives better responses"},
                    {"name": "Open LLM Leaderboard", "url": "https://huggingface.co/spaces/HuggingFaceH4/open_llm_leaderboard", "desc": "Hugging Face's benchmark for open-source models — MMLU, ARC, HellaSwag scores"},
                    {"name": "Papers With Code", "url": "https://paperswithcode.com", "desc": "ML papers with code implementations and state-of-the-art benchmarks across tasks"},
                    {"name": "Artificial Analysis", "url": "https://artificialanalysis.ai", "desc": "Compare LLM providers on speed, cost, and quality — essential for API selection"},
                ],
            },
            {
                "title": "Newsletters & Analysis",
                "resources": [
                    {"name": "Latent Space", "url": "https://www.latent.space", "desc": "AI engineering podcast and newsletter — deep dives with builders and researchers"},
                    {"name": "The Decoder", "url": "https://the-decoder.com", "desc": "Daily AI news focused on practical developments, model releases, and tools"},
                    {"name": "Import AI", "url": "https://importai.substack.com", "desc": "Jack Clark's weekly AI newsletter — policy, research, and industry analysis"},
                    {"name": "The Batch (deeplearning.ai)", "url": "https://www.deeplearning.ai/the-batch/", "desc": "Andrew Ng's weekly AI newsletter — news, insights, and research highlights"},
                    {"name": "Simon Willison's Weblog", "url": "https://simonwillison.net", "desc": "Prolific AI practitioner's blog — LLM tools, prompt engineering, and practical AI"},
                ],
            },
            {
                "title": "Open-Source Ecosystem",
                "resources": [
                    {"name": "Ollama", "url": "https://ollama.com", "desc": "Run Llama 3, Mistral, Phi, and other open models locally with one command"},
                    {"name": "LM Studio", "url": "https://lmstudio.ai", "desc": "Desktop app for running local LLMs — GUI for model discovery, download, and chat"},
                    {"name": "vLLM", "url": "https://github.com/vllm-project/vllm", "desc": "High-throughput LLM serving engine — the standard for production model deployment"},
                    {"name": "llama.cpp", "url": "https://github.com/ggerganov/llama.cpp", "desc": "Run LLMs on CPU/GPU with minimal resources — the engine behind most local AI apps"},
                    {"name": "Open WebUI", "url": "https://github.com/open-webui/open-webui", "desc": "Self-hosted ChatGPT-like interface for local models — works with Ollama out of the box"},
                ],
            },
        ],
        "tools": [
            {"name": "Claude", "url": "https://claude.ai", "desc": "Anthropic's AI assistant — strong at reasoning, coding, and long-context analysis", "badge": "Free tier"},
            {"name": "ChatGPT", "url": "https://chat.openai.com", "desc": "OpenAI's conversational AI — GPT-4o with vision, code, and browsing capabilities", "badge": "Free tier"},
            {"name": "Cursor", "url": "https://cursor.com", "desc": "AI-first code editor — autocomplete, chat, and codebase-aware assistance built on LLMs", "badge": "Free tier"},
            {"name": "Hugging Face", "url": "https://huggingface.co", "desc": "Try 500K+ models in your browser — text, image, audio, and multimodal demos", "badge": "Free"},
            {"name": "Ollama", "url": "https://ollama.com", "desc": "Run open-source LLMs locally — one command to download and chat with Llama, Mistral, Phi", "badge": "Free"},
            {"name": "Perplexity", "url": "https://www.perplexity.ai", "desc": "AI-powered search engine — asks follow-up questions and cites sources for every answer", "badge": "Free tier"},
        ],
        "faq": [
            {"q": "What is an LLM?", "a": "A Large Language Model (LLM) is an AI system trained on vast amounts of text data to understand and generate human language. Models like GPT-4, Claude, Gemini, and Llama are LLMs. They work by predicting the most likely next token (word piece) in a sequence, but this simple mechanism produces remarkably capable systems that can write code, analyze documents, reason through problems, and hold conversations."},
            {"q": "What is an AI agent?", "a": "An AI agent is a system that uses an LLM as its 'brain' to autonomously plan and execute multi-step tasks. Unlike a simple chatbot that responds to one message at a time, an agent can break down complex goals, use tools (web search, code execution, APIs), observe results, and iterate. Examples include coding agents (Cursor, Claude Code), research agents (Perplexity), and browser agents that navigate websites on your behalf."},
            {"q": "What is RAG?", "a": "Retrieval-Augmented Generation (RAG) is a technique that gives LLMs access to external knowledge by retrieving relevant documents before generating a response. Instead of relying solely on training data, a RAG system searches a database (using vector embeddings), finds relevant passages, and includes them in the LLM's context. This reduces hallucinations and lets you build AI that can answer questions about your own documents, codebase, or data."},
            {"q": "What is fine-tuning?", "a": "Fine-tuning is the process of further training a pre-trained LLM on a specific dataset to specialize it for a particular task or domain. For example, you might fine-tune Llama on medical literature to create a healthcare-specific model. It's more expensive than RAG but can teach the model new behaviors, styles, or domain expertise that prompt engineering alone can't achieve. Most developers start with RAG and only fine-tune when necessary."},
            {"q": "What is MCP (Model Context Protocol)?", "a": "MCP is an open protocol (created by Anthropic) that standardizes how AI models connect to external data sources and tools. Think of it as a USB-C port for AI — instead of building custom integrations for every tool, MCP provides a universal interface. An MCP server can expose databases, APIs, file systems, or any tool, and any MCP-compatible AI client can use them. It's rapidly becoming the standard for agent tool connectivity."},
        ],
    },
    "models_agents_beginners": {
        # Sep 2026 strand grouping (docs/new_shows_plan_2026_09_22.md §2f).
        "strand": "ai",
        "picker_tags": {
            "topics": ["ai", "tech"],
            "audience": ["students", "beginners"],
            "language": ["english"],
        },
        "name": "Models & Agents for Beginners",
        "slug": "models_agents_beginners",
        "display_order": 4,
        "description": "Daily AI podcast for beginners and teens — AI explained simply.",
        "show_page": "models-agents-beginners.html",
        "summaries_page": "models-agents-beginners-summaries.html",
        "json_path": "digests/models_agents_beginners/summaries_models_agents_beginners.json",
        "json_format": "wrapped",
        "rss_file": "models_agents_beginners_podcast.rss",
        "podcast_image": "assets/covers/models-agents-beginners.jpg",
        "x_account": None,
        # MAB brand: orange-700 (#C2410C, 5.18:1 on white). Picked May
        # 2026 to differentiate from Unintended Consequences (which
        # uses the deep amber #B45309) — earlier MAB bump landed on
        # the same #B45309 by coincidence and the two show pills were
        # visually identical across the network grid.
        "brand_color": "#C2410C",
        # Hero VML / gradient endpoint — orange-800 (7.31:1 on white).
        # Must be DARKER than brand_color so white text on the Outlook
        # fallback clears WCAG AA.
        "brand_color_dark": "#9A3412",
        "tagline": "AI explained simply — for beginners and teens.",
        "hero_tagline": "AI explained simply — for beginners and teens.",
        "schedule": "Daily",
        "episode_length": "~10 min",
        "about_text": "A daily AI podcast for beginners and teens. Learn about AI models, agents, and the tools shaping our future — explained simply, with hands-on experiments you can try today. Every expert started as a beginner.",
        "about_host": "Hosted by Patrick in Vancouver.",
        "description_long": "A daily AI podcast for beginners and teens — learn about models, agents, and the AI revolution in plain language. We explain the jargon, encourage experimentation, and help you understand the most exciting technology of our generation.",
        "related_show": "models_agents",
        "related_reason": "If you enjoy Models & Agents for Beginners and want to go deeper, check out Models & Agents — the full daily AI briefing for developers and professionals.",
        "apple_podcasts_url": "https://podcasts.apple.com/us/podcast/models-agents-for-beginners/id1885231582",
        "spotify_url": "https://open.spotify.com/show/7vRUrQAJWzOB729A9aVDd5",
        "theme_color": "#C2410C",
        "meta_description": "Models & Agents for Beginners — Daily AI podcast for beginners and teens. AI models, agents, and tools explained simply.",
        "meta_keywords": "AI for beginners, AI podcast teens, learn AI, beginner AI, Models and Agents for Beginners",
        "audience": "For students, teens, curious parents, career changers, and anyone new to AI who wants to understand what's happening without the jargon.",
        "source_highlights": ["OpenAI", "Google AI", "Hugging Face", "TechCrunch AI"],
        "resource_categories": [
            {
                "title": "Start Here — Free Courses",
                "resources": [
                    {"name": "Google AI Essentials", "url": "https://grow.google/ai-essentials/", "desc": "Free introductory AI course from Google — no experience needed, earn a certificate"},
                    {"name": "Elements of AI", "url": "https://www.elementsofai.com", "desc": "Free online course from University of Helsinki — understand AI concepts without coding"},
                    {"name": "Khan Academy AI", "url": "https://www.khanacademy.org/computing/ai-for-everyone", "desc": "AI for Everyone — free, self-paced lessons from Khan Academy"},
                    {"name": "Crash Course AI", "url": "https://www.youtube.com/playlist?list=PL8dPuuaLjXtO65LeD2p4_Sb5XQ51par_b", "desc": "20 fun video episodes explaining AI concepts — great for visual learners"},
                    {"name": "AI for Everyone (Coursera)", "url": "https://www.coursera.org/learn/ai-for-everyone", "desc": "Andrew Ng's non-technical AI course — understand what AI can and can't do"},
                ],
            },
            {
                "title": "Try AI Right Now",
                "resources": [
                    {"name": "ChatGPT", "url": "https://chat.openai.com", "desc": "The most popular AI chatbot — ask questions, write stories, get homework help, or learn to code"},
                    {"name": "Claude", "url": "https://claude.ai", "desc": "Anthropic's AI assistant — excellent at explaining concepts, writing, and careful reasoning"},
                    {"name": "Google Gemini", "url": "https://gemini.google.com", "desc": "Google's AI — integrated with Search, can analyze images, and create content"},
                    {"name": "Microsoft Copilot", "url": "https://copilot.microsoft.com", "desc": "Free AI assistant from Microsoft — chat, create images, and get help with tasks"},
                    {"name": "Hugging Face Spaces", "url": "https://huggingface.co/spaces", "desc": "Try thousands of AI demos in your browser — image generation, translation, and more"},
                ],
            },
            {
                "title": "Hands-On Projects",
                "resources": [
                    {"name": "Machine Learning for Kids", "url": "https://machinelearningforkids.co.uk", "desc": "Build AI projects with Scratch — teach a computer to recognize images, text, and sounds"},
                    {"name": "Teachable Machine", "url": "https://teachablemachine.withgoogle.com", "desc": "Google's tool to train your own AI model in the browser — no code needed, instant results"},
                    {"name": "AI Experiments with Google", "url": "https://experiments.withgoogle.com/collection/ai", "desc": "Interactive AI demos — draw with AI, make music, play games, and explore neural networks"},
                    {"name": "Runway ML", "url": "https://runwayml.com", "desc": "Create AI-generated videos, images, and effects — the creative playground for AI art"},
                ],
            },
            {
                "title": "YouTube Channels & Creators",
                "resources": [
                    {"name": "3Blue1Brown", "url": "https://www.youtube.com/@3blue1brown", "desc": "Beautiful math visualizations that explain neural networks and machine learning intuitively"},
                    {"name": "Two Minute Papers", "url": "https://www.youtube.com/@TwoMinutePapers", "desc": "Quick, exciting summaries of the latest AI research — 'What a time to be alive!'"},
                    {"name": "Fireship", "url": "https://www.youtube.com/@Fireship", "desc": "Fast-paced tech explainers — AI news in 100 seconds, coding tutorials, and developer culture"},
                    {"name": "Matt Wolfe", "url": "https://www.youtube.com/@maboroshi", "desc": "Weekly AI tool roundups, tutorials, and news — perfect for staying current as a beginner"},
                ],
            },
            {
                "title": "Books & Reading",
                "resources": [
                    {"name": "Life 3.0 (Max Tegmark)", "url": "https://www.goodreads.com/book/show/34272565-life-3-0", "desc": "Accessible exploration of how AI will transform society — great for teens and adults"},
                    {"name": "Hello World (Hannah Fry)", "url": "https://www.goodreads.com/book/show/38212157-hello-world", "desc": "How algorithms are changing our lives — fun, readable, and thought-provoking"},
                    {"name": "AI 2041 (Kai-Fu Lee)", "url": "https://www.goodreads.com/book/show/56377201-ai-2041", "desc": "Ten short stories imagining AI's impact 15 years from now — science fiction meets real science"},
                    {"name": "You Look Like a Thing and I Love You", "url": "https://www.goodreads.com/book/show/44286534", "desc": "Hilarious, illustrated guide to how AI works (and fails) — by AI researcher Janelle Shane"},
                ],
            },
        ],
        "tools": [
            {"name": "ChatGPT", "url": "https://chat.openai.com", "desc": "Start here — ask anything, get homework help, write stories, or learn to code with AI", "badge": "Free"},
            {"name": "Claude", "url": "https://claude.ai", "desc": "Great for learning — ask it to explain any topic like you're a beginner. Patient and thorough", "badge": "Free"},
            {"name": "Google Gemini", "url": "https://gemini.google.com", "desc": "Google's AI — analyze images, get study help, and explore topics with web search built in", "badge": "Free"},
            {"name": "Teachable Machine", "url": "https://teachablemachine.withgoogle.com", "desc": "Train your own AI in minutes — teach it to recognize your face, gestures, or sounds. No code!", "badge": "Free"},
            {"name": "Canva Magic Studio", "url": "https://www.canva.com/ai-image-generator/", "desc": "Generate images, presentations, and designs with AI — great for school projects", "badge": "Free tier"},
        ],
        "faq": [
            {"q": "What is AI?", "a": "Artificial Intelligence (AI) is technology that enables computers to perform tasks that normally require human intelligence — like understanding language, recognizing images, making decisions, and learning from experience. Modern AI systems learn from huge amounts of data rather than following explicit rules. When you use ChatGPT, Google Translate, or Instagram filters, you're using AI."},
            {"q": "What is a 'model'?", "a": "An AI model is the trained 'brain' of an AI system. It's created by feeding a computer program enormous amounts of data and letting it find patterns. For example, a language model like GPT or Claude was trained on billions of pages of text, so it learned how language works. The word 'model' just means 'a simplified representation of something' — an AI model is a simplified representation of human knowledge and reasoning."},
            {"q": "Is AI dangerous?", "a": "Like any powerful technology, AI has risks and benefits. Current AI can spread misinformation, create deepfakes, and be biased against certain groups. Long-term, researchers debate whether very advanced AI could be hard to control. But AI also helps doctors diagnose diseases, scientists discover new medicines, and students learn faster. The key is developing AI responsibly — with safety research, regulation, and public awareness. Understanding AI helps you use it wisely."},
            {"q": "Can AI replace my job?", "a": "AI is more likely to change jobs than eliminate them entirely. It's very good at repetitive, pattern-based tasks (data entry, basic writing, image sorting) but struggles with creativity, empathy, physical dexterity, and complex judgment. Most experts predict AI will become a powerful tool that makes workers more productive — like how calculators didn't replace mathematicians but changed what they focus on. The best strategy is learning to work WITH AI, not compete against it."},
            {"q": "What's the difference between ChatGPT and Google Gemini?", "a": "Both are AI chatbots powered by large language models, but they're made by different companies with different strengths. ChatGPT (by OpenAI) was the first widely popular AI chatbot and is known for creative writing and coding. Gemini (by Google) is integrated with Google Search and services, so it's good at finding current information. Claude (by Anthropic) is known for careful reasoning and safety. Try all three — they're all free to use — and see which you prefer!"},
        ],
    },
    "finansy_prosto": {
        "picker_tags": {
            "topics": ["personal-finance", "investing"],
            "audience": ["newcomers", "families"],
            "language": ["russian"],
        },
        "name": "Финансы Просто",
        "slug": "finansy_prosto",
        # Buttondown rejects non-ASCII tags, so the display name stays
        # Cyrillic while the tag is ASCII.
        #
        # This key is NOT redundant with shows/finansy_prosto.yaml's
        # ``newsletter.tag``, and it is not dead. The blog path renders from
        # the RAW registry entry — generate_blog_posts does
        # ``cfg = NETWORK_SHOWS[slug]`` and engine.blog reads
        # ``show_config.get("newsletter_tag") or show_config["name"]`` — so
        # deleting it falls back to the Cyrillic display NAME and every one of
        # this show's ~79 blog posts ships a signup tag Buttondown refuses.
        # Only the summaries/show-page context goes through
        # _newsletter_tag_for_slug; checking that context alone makes this key
        # look unused (2026-09-21: it did, and a full-tree diff caught it).
        "newsletter_tag": "Finansy Prosto",
        "display_order": 9,
        "description": "Еженедельный подкаст о финансах на русском языке для женщин в Канаде.",
        "show_page": "ru/finansy-prosto.html",
        "summaries_page": "ru/finansy-prosto-summaries.html",
        "json_path": "digests/finansy_prosto/summaries_finansy_prosto.json",
        "json_format": "wrapped",
        "rss_file": "finansy_prosto_podcast.rss",
        "podcast_image": "assets/covers/finansy-prosto.jpg",
        "x_account": None,
        "brand_color": "#BE185D",
        "brand_color_dark": "#9D174D",
        "tagline": "Finances Made Simple.",
        "hero_tagline": "Финансы — просто и понятно.",
        "schedule": "Weekly — Mondays",
        "episode_length": "~12 min",
        "about_text": "Еженедельный подкаст о финансах на русском языке для женщин в Канаде. Ведущая Оля объясняет инвестиции, сбережения, бюджет и финансовую грамотность — просто и понятно.",
        "about_host": "Ведущая — Оля из Ванкувера. Каждый выпуск — практические советы, новости и ресурсы для финансовой независимости.",
        "description_long": "Еженедельный подкаст о финансах на русском языке для женщин в Канаде — инвестиции, сбережения, бюджет и финансовая грамотность просто и понятно.",
        "related_show": "privet_russian",
        "related_reason": "If you enjoy Финансы Просто, you might also like Привет, Русский! — learn Russian through fun, themed episodes.",
        "apple_podcasts_url": "https://podcasts.apple.com/us/podcast/%D1%84%D0%B8%D0%BD%D0%B0%D0%BD%D1%81%D1%8B-%D0%BF%D1%80%D0%BE%D1%81%D1%82%D0%BE/id1885235226",
        "spotify_url": "https://open.spotify.com/show/35jCJTVe3ITGah3ryeKzzM",
        "theme_color": "#BE185D",
        "meta_description": "Финансы Просто — еженедельный подкаст о финансах на русском языке для женщин в Канаде. Инвестиции, сбережения, бюджет.",
        "meta_keywords": "финансы, подкаст, русский, Канада, инвестиции, сбережения, бюджет, финансовая грамотность",
        "audience": "Для русскоговорящих женщин в Канаде, которые хотят разобраться в финансах — от TFSA до ипотеки.",
        "source_highlights": ["MoneySense", "Financial Post", "FinTolk", "Tinkoff Journal"],
        "resource_categories": [
            {
                "title": "Канадские финансы",
                "resources": [
                    {"name": "MoneySense", "url": "https://www.moneysense.ca", "desc": "Канадский портал о финансах — инвестиции, пенсия, ипотека и налоги"},
                    {"name": "Financial Post", "url": "https://financialpost.com", "desc": "Финансовые новости Канады — рынки, экономика и личные финансы"},
                    {"name": "Globe and Mail Investing", "url": "https://www.theglobeandmail.com/investing/", "desc": "Инвестиционные новости и аналитика от ведущей канадской газеты"},
                    {"name": "Canadian Couch Potato", "url": "https://canadiancouchpotato.com", "desc": "Пассивное инвестирование для канадцев — модельные портфели из ETF"},
                    {"name": "Young and Thrifty", "url": "https://youngandthrifty.ca", "desc": "Финансовые советы для молодых канадцев — бюджет, сбережения, инвестиции"},
                ],
            },
            {
                "title": "Инвестиционные платформы",
                "resources": [
                    {"name": "Wealthsimple", "url": "https://www.wealthsimple.com", "desc": "Инвестиционная платформа для канадцев — TFSA, RRSP, торговля без комиссии"},
                    {"name": "Questrade", "url": "https://www.questrade.com", "desc": "Канадский онлайн-брокер — ETF без комиссии, TFSA, RRSP, RESP"},
                    {"name": "Interactive Brokers", "url": "https://www.interactivebrokers.ca", "desc": "Профессиональная торговая платформа — низкие комиссии, доступ к мировым рынкам"},
                    {"name": "EQ Bank", "url": "https://www.eqbank.ca", "desc": "Высокие ставки по сберегательным счетам и GIC — без ежемесячных комиссий"},
                ],
            },
            {
                "title": "Калькуляторы и инструменты",
                "resources": [
                    {"name": "RateHub", "url": "https://www.ratehub.ca", "desc": "Сравнение ипотечных ставок, кредитных карт и сберегательных счетов в Канаде"},
                    {"name": "Borrowell", "url": "https://www.borrowell.com", "desc": "Бесплатная проверка кредитного рейтинга и персональные финансовые рекомендации"},
                    {"name": "Wealthsimple Tax", "url": "https://www.wealthsimple.com/en-ca/tax", "desc": "Бесплатная подача налоговой декларации онлайн — простой и понятный интерфейс"},
                    {"name": "CRA My Account", "url": "https://www.canada.ca/en/revenue-agency/services/e-services/digital-services-individuals/account-individuals.html", "desc": "Личный кабинет в налоговой — проверка возвратов, лимитов TFSA/RRSP"},
                ],
            },
            {
                "title": "Государственные ресурсы",
                "resources": [
                    {"name": "Canada.ca Benefits", "url": "https://www.canada.ca/en/services/benefits.html", "desc": "Государственные пособия — CCB, EI, CPP, OAS, кредиты на детей и налоговые льготы"},
                    {"name": "Financial Consumer Agency", "url": "https://www.canada.ca/en/financial-consumer-agency.html", "desc": "Защита прав потребителей финансовых услуг — жалобы, права и образование"},
                    {"name": "BC Housing", "url": "https://www.bchousing.org", "desc": "Программы доступного жилья в BC — субсидии, аренда, первый дом"},
                    {"name": "Settlement.org", "url": "https://settlement.org/ontario/employment/financial-information/", "desc": "Финансовая информация для иммигрантов — банки, налоги и кредит в Канаде"},
                ],
            },
            {
                "title": "Финансовое образование",
                "resources": [
                    {"name": "Tinkoff Journal", "url": "https://journal.tinkoff.ru", "desc": "Российский портал о финансовой грамотности — инвестиции, налоги, экономика (на русском)"},
                    {"name": "FinTolk", "url": "https://fintolk.pro", "desc": "Финансы простым языком на русском — статьи, калькуляторы и советы"},
                    {"name": "Investopedia", "url": "https://www.investopedia.com", "desc": "Энциклопедия инвестиций и финансов — термины, стратегии и обучение (на английском)"},
                    {"name": "Khan Academy Finance", "url": "https://www.khanacademy.org/economics-finance-domain", "desc": "Бесплатные уроки по экономике и финансам — от базовых до продвинутых тем"},
                ],
            },
        ],
        "tools": [
            {"name": "Wealthsimple", "url": "https://www.wealthsimple.com", "desc": "Инвестируйте без комиссии — TFSA, RRSP, торговля акциями и ETF для начинающих", "badge": "Бесплатно"},
            {"name": "Questrade", "url": "https://www.questrade.com", "desc": "Канадский брокер — покупайте ETF без комиссии, управляйте RRSP и RESP", "badge": "Бесплатно"},
            {"name": "YNAB", "url": "https://www.ynab.com", "desc": "You Need A Budget — лучшее приложение для бюджетирования, помогает контролировать расходы", "badge": "Пробный период"},
            {"name": "Borrowell", "url": "https://www.borrowell.com", "desc": "Бесплатная проверка кредитного рейтинга — следите за вашим Equifax score", "badge": "Бесплатно"},
            {"name": "Wealthsimple Tax", "url": "https://www.wealthsimple.com/en-ca/tax", "desc": "Подайте налоговую декларацию бесплатно — простой интерфейс на английском", "badge": "Бесплатно"},
        ],
        "faq": [
            {"q": "Что такое TFSA?", "a": "Tax-Free Savings Account (TFSA) — это канадский сберегательный счёт, на котором вся прибыль от инвестиций не облагается налогом. Каждый год правительство увеличивает лимит взносов (в 2026 году — $7,000). Вы можете инвестировать в акции, ETF, облигации и GIC внутри TFSA, и все доходы — дивиденды, проценты, прирост капитала — остаются полностью вашими. Это один из лучших инструментов для долгосрочных сбережений в Канаде."},
            {"q": "Что такое RRSP?", "a": "Registered Retirement Savings Plan (RRSP) — это пенсионный сберегательный план. Главное отличие от TFSA: взносы в RRSP уменьшают ваш налогооблагаемый доход в текущем году (вы получаете налоговый возврат), но при снятии денег на пенсии вы платите налог. RRSP выгоден, если сейчас ваш доход (и налоговая ставка) выше, чем будет на пенсии. Лимит взносов — 18% от заработка прошлого года."},
            {"q": "Как начать инвестировать в Канаде?", "a": "Шаг 1: Откройте TFSA (максимально используйте налоговые льготы). Шаг 2: Выберите платформу — Wealthsimple (самая простая для начинающих) или Questrade (больше опций). Шаг 3: Начните с ETF широкого рынка, например XEQT или VGRO — они автоматически диверсифицированы по всему миру. Шаг 4: Инвестируйте регулярно (даже $50-100 в месяц), не пытайтесь угадать рынок. Время на рынке важнее, чем тайминг рынка."},
            {"q": "Что такое GIC?", "a": "Guaranteed Investment Certificate (GIC) — это гарантированный инвестиционный сертификат. Вы вкладываете деньги в банк на фиксированный срок (от 30 дней до 5 лет), и банк гарантирует возврат + проценты. GIC застрахованы CDIC до $100,000. Ставки зависят от срока и банка — сравнивайте на RateHub.ca. GIC подходят для краткосрочных сбережений (на первый взнос, фонд безопасности), но для долгосрочных целей ETF обычно приносят больше."},
            {"q": "Что такое кредитный рейтинг?", "a": "Кредитный рейтинг (credit score) — это число от 300 до 900, показывающее вашу кредитоспособность. В Канаде два бюро — Equifax и TransUnion. Рейтинг выше 700 считается хорошим, выше 750 — отличным. Он влияет на одобрение ипотеки, кредитных карт и процентные ставки. Чтобы улучшить рейтинг: платите вовремя, используйте менее 30% кредитного лимита, не закрывайте старые карты. Проверяйте бесплатно через Borrowell."},
        ],
    },
    "privet_russian": {
        "picker_tags": {
            "topics": ["language-learning"],
            "audience": ["students", "heritage-learners"],
            "language": ["bilingual"],
        },
        "name": "Привет, Русский!",
        "slug": "privet_russian",
        # Buttondown rejects non-ASCII tags, so the display name stays
        # Cyrillic while the tag is ASCII.
        #
        # This key is NOT redundant with shows/privet_russian.yaml's
        # ``newsletter.tag``, and it is not dead. The blog path renders from
        # the RAW registry entry — generate_blog_posts does
        # ``cfg = NETWORK_SHOWS[slug]`` and engine.blog reads
        # ``show_config.get("newsletter_tag") or show_config["name"]`` — so
        # deleting it falls back to the Cyrillic display NAME and every one of
        # this show's ~79 blog posts ships a signup tag Buttondown refuses.
        # Only the summaries/show-page context goes through
        # _newsletter_tag_for_slug; checking that context alone makes this key
        # look unused (2026-09-21: it did, and a full-tree diff caught it).
        "newsletter_tag": "Privet Russian",
        "display_order": 10,
        "description": "Bilingual Russian language learning podcast for English speakers.",
        "show_page": "ru/privet-russian.html",
        "summaries_page": "ru/privet-russian-summaries.html",
        "json_path": "digests/privet_russian/summaries_privet_russian.json",
        "json_format": "wrapped",
        "rss_file": "privet_russian_podcast.rss",
        "podcast_image": "assets/covers/privet-russian.jpg",
        "x_account": None,
        "brand_color": "#4F46E5",
        "brand_color_dark": "#4F46E5",
        "tagline": "Learn Russian — Привет means hello!",
        "hero_tagline": "Learn Russian — Привет means hello!",
        "schedule": "Weekly — Mondays",
        "episode_length": "~10 min",
        "about_text": "A bilingual Russian language learning podcast for English speakers — kids and adult beginners. Host Olya teaches vocabulary, phrases, grammar, and culture through fun, themed episodes.",
        "about_host": "Hosted by Olya from Vancouver. Each episode is a mini lesson you can practice anywhere.",
        "description_long": "A bilingual Russian language learning podcast for English speakers — kids and adult beginners. Vocabulary, phrases, grammar, and culture in fun themed episodes.",
        "related_show": "finansy_prosto",
        "related_reason": "If you enjoy Привет, Русский!, you might also like Финансы Просто — a Russian-language finance podcast for women in Canada.",
        "apple_podcasts_url": "https://podcasts.apple.com/us/podcast/%D0%BF%D1%80%D0%B8%D0%B2%D0%B5%D1%82-%D1%80%D1%83%D1%81%D1%81%D0%BA%D0%B8%D0%B9/id1885236720",
        "spotify_url": "https://open.spotify.com/show/7rB9mPNBp5S6RCpHPKIZbL",
        "theme_color": "#4F46E5",
        "meta_description": "Привет, Русский! — Learn Russian with fun bilingual podcast episodes. Vocabulary, phrases, grammar, and culture for beginners.",
        "meta_keywords": "learn Russian, Russian podcast, Russian for beginners, Russian language, bilingual podcast",
        "audience": "For students, teens, curious parents, career changers, and anyone who wants to learn Russian — no experience needed.",
        "source_highlights": ["BBC News", "NPR", "National Geographic", "Moscow Times"],
        "resource_categories": [
            {
                "title": "Language Learning Apps",
                "resources": [
                    {"name": "Duolingo Russian", "url": "https://www.duolingo.com/course/ru/en/Learn-Russian", "desc": "Free gamified Russian course — 5 minutes a day builds vocabulary and grammar habits"},
                    {"name": "Babbel Russian", "url": "https://www.babbel.com/learn-russian", "desc": "Structured Russian lessons with speech recognition — more grammar-focused than Duolingo"},
                    {"name": "Busuu Russian", "url": "https://www.busuu.com/en/course/learn-russian-online", "desc": "Russian course with native speaker feedback on your writing and speaking exercises"},
                    {"name": "Pimsleur Russian", "url": "https://www.pimsleur.com/learn-russian", "desc": "Audio-first method — learn Russian through listening and speaking, great for car commutes"},
                ],
            },
            {
                "title": "Dictionaries & Grammar",
                "resources": [
                    {"name": "OpenRussian", "url": "https://en.openrussian.org", "desc": "Free Russian dictionary with declensions, conjugations, stress marks, and usage examples"},
                    {"name": "Wiktionary Russian", "url": "https://en.wiktionary.org/wiki/Category:Russian_language", "desc": "Community dictionary with etymologies, pronunciations, and detailed grammar tables"},
                    {"name": "Russian Grammar Tables", "url": "https://www.russianlessons.net/grammar/", "desc": "Clear grammar reference — cases, verb conjugations, and adjective agreements"},
                    {"name": "Reverso Context", "url": "https://context.reverso.net/translation/russian-english/", "desc": "See Russian words used in real sentences — context-based translation with examples"},
                ],
            },
            {
                "title": "Russian Media",
                "resources": [
                    {"name": "Russian With Max", "url": "https://russianwithmax.com", "desc": "Comprehensible input podcast — slow, clear Russian with transcripts for A2-B2 learners"},
                    {"name": "Meduza (English)", "url": "https://meduza.io/en", "desc": "Independent Russian news in English — understand current events and cultural context"},
                    {"name": "Arzamas Academy", "url": "https://arzamas.academy", "desc": "Russian culture and history courses — literature, art, and philosophy (in Russian with subtitles)"},
                    {"name": "Kinopoisk", "url": "https://www.kinopoisk.ru", "desc": "Russia's IMDB — find Russian films and TV shows to practice listening comprehension"},
                ],
            },
            {
                "title": "Practice & Immersion",
                "resources": [
                    {"name": "Forvo Russian", "url": "https://forvo.com/languages/ru/", "desc": "Hear native speakers pronounce any Russian word — essential for mastering pronunciation"},
                    {"name": "Tandem", "url": "https://www.tandem.net", "desc": "Find Russian-speaking language partners for text and voice chat — free language exchange"},
                    {"name": "italki", "url": "https://www.italki.com/en/teachers/russian", "desc": "Book affordable 1-on-1 lessons with native Russian tutors — from $5/hour"},
                    {"name": "Clozemaster", "url": "https://www.clozemaster.com/languages/eng-rus", "desc": "Learn Russian through mass sentence exposure — fill in the blanks in context"},
                ],
            },
            {
                "title": "Culture & History",
                "resources": [
                    {"name": "Russia Beyond", "url": "https://www.rbth.com", "desc": "Russian culture, history, food, and travel — English-language articles about Russia"},
                    {"name": "Moscow Times", "url": "https://www.themoscowtimes.com", "desc": "Independent English-language news about Russia — politics, culture, and society"},
                    {"name": "Russian Life Magazine", "url": "https://russianlife.com", "desc": "Russian culture, travel, and history — beautifully written long-form articles"},
                    {"name": "RussianPod101", "url": "https://www.russianpod101.com", "desc": "Comprehensive Russian learning platform — lessons, vocabulary lists, and cultural notes"},
                ],
            },
        ],
        "tools": [
            {"name": "Duolingo", "url": "https://www.duolingo.com/course/ru/en/Learn-Russian", "desc": "Start learning Russian with 5-minute daily lessons — gamified, fun, and builds habits", "badge": "Free"},
            {"name": "Anki", "url": "https://apps.ankiweb.net", "desc": "Spaced repetition flashcards — the most effective way to memorize Russian vocabulary", "badge": "Free"},
            {"name": "Forvo", "url": "https://forvo.com/languages/ru/", "desc": "Hear any Russian word pronounced by native speakers — type it in, hear it spoken", "badge": "Free"},
            {"name": "Tandem", "url": "https://www.tandem.net", "desc": "Free language exchange app — find native Russian speakers who want to learn English", "badge": "Free"},
            {"name": "Google Translate", "url": "https://translate.google.com/?sl=en&tl=ru", "desc": "Instant English-to-Russian translation — use camera mode to translate signs and menus", "badge": "Free"},
        ],
        "faq": [
            {"q": "How hard is Russian to learn?", "a": "The US Foreign Service Institute rates Russian as a Category III language — harder than Spanish or French, but easier than Chinese, Japanese, or Arabic. For English speakers, the main challenges are the Cyrillic alphabet (learnable in a week), six grammatical cases (takes months to internalize), and verb aspect (perfective vs imperfective). The good news: Russian pronunciation is very regular — if you can read a word, you can pronounce it. With daily practice, expect basic conversational ability in 6-12 months."},
            {"q": "What is the Cyrillic alphabet?", "a": "Cyrillic is the alphabet used to write Russian (and Ukrainian, Bulgarian, Serbian, and others). It has 33 letters — some look and sound like English letters (A, K, M, O, T), some look familiar but sound different (B sounds like V, H sounds like N, P sounds like R, C sounds like S), and some are unique (Ж, Щ, Ы, Э). You can learn all 33 letters in about a week of focused practice. Once you know Cyrillic, you can sound out any Russian word."},
            {"q": "How many cases does Russian have?", "a": "Russian has six grammatical cases: Nominative (subject), Genitive (possession/of), Dative (to/for), Accusative (direct object), Instrumental (by/with), and Prepositional (about/in). Cases change the endings of nouns, adjectives, and pronouns depending on their role in the sentence. English handles this with word order and prepositions; Russian uses endings. It sounds intimidating, but you learn them gradually — start with Nominative and Accusative, then add others as you progress."},
            {"q": "What's the difference between ты and вы?", "a": "Both mean 'you,' but ты (tee) is informal/singular and вы (vee) is formal/plural. Use ты with friends, family, children, and pets. Use вы with strangers, older people, professionals, and in formal situations. Вы (capitalized Вы) is also used as a polite singular 'you' — like saying 'sir' or 'ma'am' in English. Using the wrong form isn't a disaster, but switching from вы to ты with someone signals that you've become friends — it's a meaningful social moment in Russian culture."},
            {"q": "How long does it take to learn Russian?", "a": "It depends on your goals and daily practice. With 30 minutes/day: basic greetings and survival phrases in 1-2 months, simple conversations in 4-6 months, comfortable intermediate level in 12-18 months. The FSI estimates 1,100 classroom hours for professional proficiency. Key accelerators: daily consistency (even 15 minutes beats occasional long sessions), native speaker practice (italki or Tandem), and immersion through media (Russian music, YouTube, Netflix shows with subtitles). This podcast is designed to be one of those daily touchpoints!"},
        ],
    },
    "modern_investing": {
        # Sep 2026 strand grouping (docs/new_shows_plan_2026_09_22.md §2f).
        "strand": "markets",
        "picker_tags": {
            "topics": ["investing", "stocks", "personal-finance"],
            "audience": ["investors", "professionals"],
            "language": ["english"],
        },
        "name": "Modern Investing Techniques",
        "slug": "modern_investing",
        "display_order": 6,
        "description": "AI-driven analysis of investing strategies, market trends, and financial techniques for the modern investor.",
        "show_page": "modern-investing.html",
        "summaries_page": "modern-investing-summaries.html",
        "performance_page": "modern-investing-performance.html",  # Dedicated recursive learning + transparency hub
        "json_path": "digests/modern_investing/summaries_modern_investing.json",
        "json_format": "wrapped",
        "rss_file": "modern_investing_podcast.rss",
        "podcast_image": "assets/covers/modern-investing.jpg",
        "x_account": None,
        "brand_color": "#047857",
        "brand_color_dark": "#047857",
        "tagline": "AI-Powered Market Intelligence",
        # Special: Strong recursive learning + public transparency vs NASDAQ
        "hero_tagline": "AI-Powered Market Intelligence",
        "schedule": "Daily",
        "episode_length": "~12 min",
        "about_text": "Modern Investing Techniques is a daily investing podcast using AI analysis and modern tools to identify opportunities, track simulated trades, and teach strategies that aim to outperform index fund returns. Focused on Canadian and US markets.",
        "about_host": "Hosted by Patrick in Vancouver. Each episode covers market analysis, a strategy spotlight, AI-selected practice trades with real performance tracking, and tools to sharpen your investing edge.",
        "description_long": "Daily investing podcast using AI-driven analysis and modern tools to identify market opportunities, track simulated trades, and teach the strategies behind them. Covering Canadian and US markets with simulated picks, a public trade ledger that includes the losers, and the lessons learned. Educational, not financial advice.",
        "related_show": "tesla",
        "related_reason": "If you're interested in TSLA as an investment, check out Tesla Shorts Time — our daily Tesla and EV analysis show.",
        "apple_podcasts_url": "https://podcasts.apple.com/us/podcast/modern-investing-techniques/id1886870483",
        "spotify_url": "https://open.spotify.com/show/2Txa9atsocnmm91r65Ahy9",
        "theme_color": "#047857",
        "meta_description": "Modern Investing Techniques — AI-powered daily market intelligence with simulated trades, strategy breakdowns, and tools for Canadian and US investors.",
        "meta_keywords": "investing podcast, stock market, ETF, TFSA, RRSP, AI investing, market analysis, modern investing, Canadian investing",
        "audience": "For active investors who want to go beyond buy-and-hold — using AI, modern platforms, and data-driven strategies.",
        "source_highlights": ["Financial Post", "BNN Bloomberg", "Globe and Mail", "Seeking Alpha"],
        "resource_categories": [
            {
                "title": "Canadian Investing Platforms",
                "resources": [
                    {"name": "Wealthsimple Trade", "url": "https://www.wealthsimple.com/en-ca/product/trade/", "desc": "Commission-free trading for Canadian stocks, ETFs, and crypto — TFSA/RRSP/FHSA supported"},
                    {"name": "Questrade", "url": "https://www.questrade.com", "desc": "Canada's largest independent online brokerage — free ETF purchases, low stock commissions"},
                    {"name": "Interactive Brokers", "url": "https://www.interactivebrokers.ca", "desc": "Professional-grade platform with the lowest margin rates — access to global markets"},
                    {"name": "National Bank Direct Brokerage", "url": "https://nbdb.ca", "desc": "Commission-free stock and ETF trading from a Big 5 bank — TFSA/RRSP accounts"},
                ],
            },
            {
                "title": "Market Research & Analysis",
                "resources": [
                    {"name": "TradingView", "url": "https://www.tradingview.com", "desc": "Advanced charting, technical analysis, screeners, and a massive community of traders sharing ideas"},
                    {"name": "Seeking Alpha", "url": "https://seekingalpha.com", "desc": "In-depth stock analysis, earnings call transcripts, and quantitative ratings"},
                    {"name": "Finviz", "url": "https://finviz.com", "desc": "Free stock screener, heatmaps, and market overview — essential for finding trade setups"},
                    {"name": "Yahoo Finance", "url": "https://finance.yahoo.com", "desc": "Free real-time quotes, financials, analyst ratings, and portfolio tracking"},
                ],
            },
            {
                "title": "Learning & Strategy",
                "resources": [
                    {"name": "Investopedia", "url": "https://www.investopedia.com", "desc": "The most comprehensive investing education resource — from basics to advanced strategies"},
                    {"name": "Canadian Couch Potato", "url": "https://canadiancouchpotato.com", "desc": "Index investing strategies for Canadians — the benchmark to beat with active strategies"},
                    {"name": "Rational Reminder", "url": "https://rationalreminder.ca", "desc": "Evidence-based investing from PWL Capital — academic research meets practical Canadian advice"},
                    {"name": "Ben Felix (YouTube)", "url": "https://www.youtube.com/@BenFelixCSI", "desc": "Factor investing, portfolio theory, and Canadian tax optimization explained brilliantly"},
                ],
            },
            {
                "title": "Canadian Tax-Advantaged Accounts",
                "resources": [
                    {"name": "TFSA Guide (CRA)", "url": "https://www.canada.ca/en/revenue-agency/services/tax/individuals/topics/tax-free-savings-account.html", "desc": "Official CRA guide to Tax-Free Savings Account — contribution limits, rules, and eligibility"},
                    {"name": "RRSP Guide (CRA)", "url": "https://www.canada.ca/en/revenue-agency/services/tax/individuals/topics/rrsps-related-plans.html", "desc": "Official guide to Registered Retirement Savings Plans — contribution room, deductions, withdrawals"},
                    {"name": "FHSA Guide (CRA)", "url": "https://www.canada.ca/en/revenue-agency/services/tax/individuals/topics/first-home-savings-account.html", "desc": "First Home Savings Account — the newest tax-advantaged account for first-time homebuyers"},
                    {"name": "Wealthsimple Tax", "url": "https://www.wealthsimple.com/en-ca/product/tax/", "desc": "Free Canadian tax filing — auto-imports slips, tracks TFSA/RRSP contributions"},
                ],
            },
        ],
        "tools": [
            {"name": "TradingView", "url": "https://www.tradingview.com", "desc": "Advanced charting, screeners, alerts, and technical analysis — the gold standard for active traders", "badge": "Free tier"},
            {"name": "Wealthsimple Trade", "url": "https://www.wealthsimple.com/en-ca/product/trade/", "desc": "Commission-free Canadian trading — stocks, ETFs, crypto in TFSA/RRSP/FHSA accounts", "badge": "Free"},
            {"name": "Finviz", "url": "https://finviz.com", "desc": "Stock screener, heatmaps, and market overview — find setups based on technicals or fundamentals", "badge": "Free"},
            {"name": "Yahoo Finance", "url": "https://finance.yahoo.com", "desc": "Real-time quotes, portfolio tracking, earnings calendars, and analyst estimates", "badge": "Free"},
            {"name": "Seeking Alpha", "url": "https://seekingalpha.com", "desc": "Deep stock analysis, quant ratings, earnings transcripts, and dividend data", "badge": "Free tier"},
            {"name": "Portfolio Visualizer", "url": "https://www.portfoliovisualizer.com", "desc": "Backtest portfolios, optimize asset allocation, and analyze historical factor returns", "badge": "Free tier"},
        ],
        "referral": {
            "url": "https://wealthsimple.com/invite/U5JROW",
            "heading": "Start Investing with Wealthsimple",
            "cta": "Get Started with Wealthsimple",
            "intro": "New to investing? Wealthsimple is Canada's most popular investing platform with commission-free trading, automatic contributions, and tax-advantaged accounts. Sign up with our referral link and start building your portfolio today.",
            "benefits_heading": "What you get",
            "disclosure": "This is a referral link: when you sign up through it, the show may also receive a referral reward from Wealthsimple.",
            "buyer_benefits": [
                "Commission-free trading on stocks, ETFs, and crypto",
                "Tax-advantaged accounts — TFSA, RRSP, and FHSA supported",
                "Fractional shares — start investing with as little as $1",
                "Automatic contributions and smart savings features",
            ],
            "how_to_steps": [
                "Click our referral link below to visit Wealthsimple",
                "Create your free account in minutes",
                "Open a TFSA, RRSP, or personal investing account",
                "Fund your account and start investing commission-free",
            ],
            "fine_print": "Wealthsimple referral benefits are subject to Wealthsimple's current terms and may change. This podcast is not financial advice — always do your own research before investing.",
        },
        "faq": [
            {"q": "Are the trades real?", "a": "No — all Practice Investment picks are simulated. We track them as if we invested $1,000 per trade using real market open/close prices, but no actual money is involved. This is purely educational. The podcast is not financial advice. Always do your own research before investing real money."},
            {"q": "What is a TFSA?", "a": "A Tax-Free Savings Account is a Canadian registered account where all investment gains — dividends, interest, and capital gains — are completely tax-free. In 2026, the annual contribution limit is $7,000, with cumulative room of $102,000 if you've been eligible since 2009. It's the most powerful wealth-building tool for most Canadians because you never pay tax on withdrawals."},
            {"q": "What is an ETF?", "a": "An Exchange-Traded Fund is a basket of investments (stocks, bonds, etc.) that trades on a stock exchange like a single stock. ETFs like VFV (S&P 500), XEQT (global equities), or VGRO (balanced growth) let you diversify across hundreds of companies with a single purchase. They typically have much lower fees than mutual funds — often 0.05-0.25% per year vs 2%+ for mutual funds."},
            {"q": "What does 'outperform index funds' mean?", "a": "Index funds like the S&P 500 (which returned ~10% annually over the last century) are the benchmark. 'Outperforming' means earning higher returns through active strategies — momentum trading, sector rotation, value picks, or options. Most active managers fail to beat the index over 10+ years, which is why we track our simulated trades honestly. The goal is education: understanding WHY strategies work or fail."},
            {"q": "Is this show financial advice?", "a": "No. Modern Investing Techniques is for educational and entertainment purposes only. We discuss strategies, analyze markets, and track simulated trades to help you learn — but we are not licensed financial advisors. Your financial situation is unique. Before making investment decisions, consider consulting a fee-only financial planner, especially for tax-advantaged account strategies (TFSA/RRSP/FHSA)."},
        ],
    },
    "unintended_consequences": {
        "picker_tags": {
            "topics": ["history", "policy", "technology", "narrative"],
            "audience": ["enthusiasts", "professionals", "students"],
            "language": ["english"],
        },
        "name": "Unintended Consequences",
        "slug": "unintended_consequences",
        "display_order": 11,
        "description": "Inventions, policies, and systems designed with good intentions — and the surprising results they triggered.",
        "show_page": "unintended-consequences.html",
        "summaries_page": "unintended-consequences-summaries.html",
        "json_path": "digests/unintended_consequences/summaries_unintended_consequences.json",
        "json_format": "wrapped",
        "rss_file": "unintended_consequences_podcast.rss",
        "podcast_image": "assets/covers/unintended-consequences.jpg",
        "x_account": None,
        "brand_color": "#B45309",          # Deep amber — wisdom, caution, gravitas
        "brand_color_dark": "#92400E",
        "tagline": "Good intentions. Surprising results. Real lessons.",
        "hero_tagline": "Good intentions. Surprising results. Real lessons.",
        "schedule": "Daily",
        "episode_length": "~15-18 min",
        "about_text": "A daily narrative podcast profiling case studies of well-intentioned actions that triggered surprising consequences. From the Cobra Effect to social media algorithms, every episode follows a single story through good intentions, implementation, unexpected fallout, and the lessons we can learn.",
        "about_host": "Hosted by Patrick in Vancouver.",
        "description_long": "A daily narrative podcast profiling inventions, policies, and systems that were meant to help — but triggered surprising, unintended consequences. From the Cobra Effect to social media algorithms, every episode follows a single case study through good intentions, implementation, unexpected fallout, and the lessons we can learn.",
        "related_show": "first_principles",
        "related_reason": "If you enjoy Unintended Consequences, you might also like First Principles Daily — the same curiosity pointed the other way: what a thing should cost if you started from the physics.",
        # TODO(uc-launch): paste Apple Podcasts / Spotify URLs once
        # both directories ingest the feed (typically 3-7 days after
        # the first episode ships).
        "apple_podcasts_url": None,
        "spotify_url": None,
        "theme_color": "#B45309",
        "meta_description": "Unintended Consequences — Daily narrative podcast on inventions, policies, and systems that were designed to help but triggered surprising results.",
        "meta_keywords": "unintended consequences, history, policy, technology, narrative podcast, case studies",
        "audience": "For curious listeners who want stories with depth — historians, policy wonks, designers, engineers, and anyone who's ever wondered why a well-meaning fix made things worse.",
        "source_highlights": ["Academic journals", "Government archives", "Investigative journalism", "Retrospective analyses"],
        "resource_categories": [
            {
                "title": "Recommended Reading",
                "resources": [
                    {"name": "Antifragile (Nassim Taleb)", "url": "https://www.penguinrandomhouse.com/books/176227/antifragile-by-nassim-nicholas-taleb/", "desc": "Classic on systems that gain from disorder — and the ones that don't"},
                    {"name": "Seeing Like a State (James C. Scott)", "url": "https://yalebooks.yale.edu/book/9780300078152/seeing-like-a-state/", "desc": "Why centralized planning so often fails the people it tries to help"},
                    {"name": "The Alchemy of Air (Thomas Hager)", "url": "https://www.harmonybooks.com/", "desc": "The Haber-Bosch process — feeding the world, fueling two world wars"},
                    {"name": "Drawdown (Paul Hawken)", "url": "https://drawdown.org", "desc": "Climate solutions evaluated honestly — including ones that backfired"},
                ],
            },
            {
                "title": "Source Archives",
                "resources": [
                    {"name": "Wikipedia (case studies)", "url": "https://en.wikipedia.org", "desc": "Excellent for episode bibliographies and primary-source links"},
                    {"name": "JSTOR", "url": "https://www.jstor.org", "desc": "Peer-reviewed academic papers — many available with free registration"},
                    {"name": "Internet Archive", "url": "https://archive.org", "desc": "Newspapers, government reports, and historical documents"},
                    {"name": "Google Scholar", "url": "https://scholar.google.com", "desc": "Search engine for academic literature across all disciplines"},
                ],
            },
        ],
        "tools": [
            {"name": "Topic Submission", "url": "https://nerranetwork.com/unintended-consequences.html", "desc": "Have a case study you want to hear? Reach out — the topic queue is operator-curated and we welcome suggestions.", "badge": "Free"},
        ],
        "faq": [
            {"q": "Why this show?", "a": "The world is full of cautionary tales about complex systems, well-meaning interventions, and policies that backfired. Most get told as cheap 'look how dumb they were' stories. This show treats the original decision-makers with empathy and extracts general principles you can apply to your own decisions — at work, in policy, in product design."},
            {"q": "How do you choose topics?", "a": "From a curated queue of around 50 case studies organized into themes: classic studies (Cobra Effect, DDT, Prohibition), technology and the internet, policy and law, science and medicine, urban planning, and economics. New topics are added weekly. Listener suggestions are welcome."},
            {"q": "Is this depressing?", "a": "Not the goal. Each episode ends with one to three actionable lessons. Many topics also have happy endings — the ozone layer is healing, leaded gasoline is gone, thalidomide led to modern drug-safety regulation. The point is to learn, not to wallow."},
            {"q": "How long are episodes?", "a": "Each episode is 15-18 minutes — long enough for genuine depth on a single case, short enough for a daily commute. Episodes follow the same six-segment arc: Hook, Good Intention, Implementation, Unintended Consequences, Aftermath, Lesson."},
            {"q": "Do you fact-check?", "a": "Yes. Episodes draw on academic papers, government archives, investigative journalism, and retrospective analyses. When the historical record is uncertain, we hedge rather than fabricate ('estimates suggest…', 'by most accounts…'). Errors are corrected in the show notes when caught."},
        ],
    },
    "first_principles": {
        "picker_tags": {
            "topics": ["engineering", "tech", "innovation", "narrative"],
            "audience": ["builders", "professionals", "enthusiasts"],
            "language": ["english"],
        },
        "name": "First Principles Daily",
        "slug": "first_principles",
        "display_order": 12,
        "description": "Reasoning about the world from first principles — the 'magic wand number' and the 'First Principles Ratio' — applied to the great cost breakthroughs of history and today, and the industries still ripe for one.",
        "show_page": "first-principles.html",
        "summaries_page": "first-principles-summaries.html",
        "json_path": "digests/first_principles/summaries_first_principles.json",
        "json_format": "wrapped",
        "rss_file": "first_principles_podcast.rss",
        "podcast_image": "assets/covers/first-principles-daily.jpg",
        "x_account": None,
        "brand_color": "#0F766E",          # Deep teal — engineering, clarity, depth
        "brand_color_dark": "#115E59",
        "tagline": "Reason from raw materials, not analogy.",
        "hero_tagline": "Reason from raw materials, not analogy.",
        "schedule": "Daily",
        "episode_length": "~10-12 min",
        "about_text": "A daily narrative podcast that reasons from first principles. Each episode alternates between a concrete example of first-principles thinking in action — drawn from across history and modern industry, from Henry Ford and Bessemer steel to solar, batteries, and yes sometimes SpaceX — and a deep exposé on an industry ripe for the same treatment. The recurring tools are the 'magic wand number' (what a thing would cost if you only paid for its raw materials) and the 'First Principles Ratio' (the finished price divided by that raw-material floor). The method is much older and much bigger than any one person.",
        "about_host": "Hosted by Patrick in Vancouver.",
        "description_long": "A daily narrative podcast that takes one idea seriously: most of the world runs on reasoning by analogy, and reasoning from first principles — building up from raw materials and physics — is how the biggest leaps actually happen. Episodes alternate between a concrete example of this thinking in action — historical breakthroughs like the moving assembly line, Bessemer steel, and the shipping container, modern cost curves like solar and batteries, and occasionally one of Musk's teams — and a deep look at an industry where the price sits far above what its materials and physics require.",
        "related_show": "unintended_consequences",
        "related_reason": "If you enjoy First Principles Daily, you might also like Unintended Consequences — what happened after a good idea met the real world.",
        "apple_podcasts_url": None,
        "spotify_url": None,
        "theme_color": "#0F766E",
        "meta_description": "First Principles Daily — a daily podcast that reasons from raw materials, not analogy, using the magic-wand number and the First Principles Ratio on real engineering and the industries ripe for it.",
        "meta_keywords": "first principles, Elon Musk, SpaceX, Tesla, engineering, first principles ratio, cost, manufacturing, innovation",
        "audience": "For engineers, builders, founders, and the endlessly curious — anyone who wants to understand WHY something costs what it costs and where the next 10x is hiding.",
        "source_highlights": ["Primary engineering accounts", "Company technical disclosures", "Reputable trade and science press", "First-principles cost reasoning"],
        "resource_categories": [
            {
                "title": "Foundations",
                "resources": [
                    {"name": "Elon Musk (Walter Isaacson)", "url": "https://www.simonandschuster.com/books/Elon-Musk/Walter-Isaacson/9781982181284", "desc": "Where the 'magic wand number' and the habit of dividing a part's price by its materials are laid out in the subject's own words"},
                    {"name": "The Case for Space (Robert Zubrin)", "url": "https://www.penguinrandomhouse.com/", "desc": "First-principles economics of getting to orbit and beyond"},
                    {"name": "How Big Things Get Done (Bent Flyvbjerg)", "url": "https://www.penguinrandomhouse.com/", "desc": "Why megaprojects blow their budgets — and the few that don't"},
                ],
            },
            {
                "title": "Going Deeper",
                "resources": [
                    {"name": "The Box (Marc Levinson)", "url": "https://press.princeton.edu/books/paperback/9780691170817/the-box", "desc": "How the shipping container — not any one genius — remade the cost of global trade"},
                    {"name": "Construction Physics", "url": "https://www.construction-physics.com/", "desc": "First-principles writing on why building things costs what it does"},
                    {"name": "Works in Progress", "url": "https://worksinprogress.co/", "desc": "Essays on progress, cost disease, and what's actually possible"},
                ],
            },
        ],
        "tools": [
            {"name": "Topic Submission", "url": "https://nerranetwork.com/first-principles.html", "desc": "Know an industry with a very high First Principles Ratio, or a great example of first-principles engineering? The topic queue is operator-curated and suggestions are welcome.", "badge": "Free"},
        ],
        "faq": [
            {"q": "What is this show?", "a": "A daily podcast that reasons about the world from first principles. Each episode either dissects a concrete example of first-principles thinking, from history or modern industry, or makes the case for an industry that's ripe for the same treatment. The tools are the 'magic wand number' (the raw-material cost floor) and the 'First Principles Ratio' (finished cost divided by material cost)."},
            {"q": "What's the cadence?", "a": "Every day, alternating: one day a concrete example, the next an opportunity area. Episode 1 is a longer premiere that introduces the framework with two worked examples — the SpaceX Raptor engine, and an industry ripe for first-principles thinking."},
            {"q": "Where do the numbers come from?", "a": "From the sources each episode's research step reads, listed in the show notes, with every claim's verification status on the public claims page. The First Principles Ratio is built out loud from those inputs, and an estimate is said to be one — the show makes the reasoning visible so you can judge it, and never presents a back-of-the-envelope number as a measured fact."},
            {"q": "How long are episodes?", "a": "About 10 to 12 minutes — long enough to genuinely walk through the reasoning, short enough for a daily commute."},
            {"q": "Is this just Elon Musk fan content?", "a": "No. Musk popularized the 'magic wand number' and his teams are vivid modern examples, but first-principles thinking is old and widespread — the show draws on Henry Ford and the moving assembly line, Bessemer steel, the shipping container, the Haber-Bosch process, and modern cost curves like solar, batteries, and mRNA, as well as the industries (housing, desalination, nuclear, the power grid, and more) where no one has applied it yet. Musk's teams appear as some examples among many, never as the whole show."},
        ],
    },
}


# Complete English nav/footer translation map for standalone pages that
# extend base.html.j2 (dashboard, etc.). Mirrors the inline dicts the
# narrative pages use, with the mobile-nav keys filled in so no label
# renders empty.
_NAV_T = {
    "nav_shows": "Shows", "nav_blog": "Blog", "all_blog_posts": "All Blog Posts",
    "show_blog_suffix": "Blog", "nav_start_here": "Start Here",
    "nav_listen": "How to Listen", "nav_how_to_listen": "How to Listen",
    "nav_about": "About", "nav_player": "Player", "nav_home": "Home",
    "toggle_menu": "Toggle menu", "mobile_all_shows": "All Shows",
    "mobile_blogs": "Blogs", "footer_network_status": "Network Status",
}


# Shows that render a live stock-price pill in the hero. Each show's
# pipeline hook writes the same-origin JSON (the printed build-time value);
# the page JS reads it first and then asks the network's own markets route
# (engine.newsroom.LIVE_MARKETS_API, the gallery Worker) for the live quote.
# Nov 3 2026: it used to fall back to Yahoo Finance through two free CORS
# proxies — every visitor's IP and URL to a third party, on every view.
# Dec 25 2026: drawn only while engine.share_prices.PRICES_LICENSED is on.
_STOCK_WIDGETS: dict = {
    "tesla": {"ticker": "TSLA", "json_path": "/api/tsla.json"},
    "spacex": {"ticker": "SPCX", "json_path": "/api/spcx.json"},
}

# Soft Personal one-field hero form — pages YouTube actually lands on
# (Sep 2026 capture pass). Closed set; not a network-wide banner.
SOFT_PERSONAL_HERO_SLUGS = frozenset({
    "fascinating_frontiers",
    "spacex",
    "tesla",
    "models_agents",
    "models_agents_beginners",
    "age_of_ai",
})


# Curated "best source of <topic> information" resource blocks for
# scaffolded shows (the hardcoded NETWORK_SHOWS entries carry their own;
# this layers rich resources onto shows defined in network_meta.yaml
# without bloating that auto-generated file). Merged in below.
_SCAFFOLD_SHOW_RESOURCES: dict = {
    "spacex": {
        "resource_categories": [
            {
                "title": "SpaceX — Official",
                "resources": [
                    {"name": "SpaceX.com", "url": "https://www.spacex.com", "desc": "The company's official site — vehicles, missions, and capabilities"},
                    {"name": "SpaceX Launches", "url": "https://www.spacex.com/launches/", "desc": "Upcoming and past launches with mission details and webcasts"},
                    {"name": "Starship", "url": "https://www.spacex.com/vehicles/starship/", "desc": "The fully reusable launch system built for the Moon and Mars"},
                    {"name": "Starlink", "url": "https://www.starlink.com", "desc": "SpaceX's satellite-internet constellation — the company's cash engine"},
                    {"name": "SpaceX on X", "url": "https://x.com/SpaceX", "desc": "Official launch announcements, webcasts, and mission updates"},
                    {"name": "SpaceX on YouTube", "url": "https://www.youtube.com/@SpaceX", "desc": "Live launch webcasts and mission replays in full"},
                ],
            },
            {
                "title": "SPCX — Stock, Filings & the IPO",
                "resources": [
                    {"name": "SpaceX S-1 / Prospectus (SEC EDGAR)", "url": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&company=space+exploration+technologies&type=S-1&dateb=&owner=include&count=40", "desc": "The registration statement behind the June 2026 IPO — the numbers, straight from the source"},
                    {"name": "SEC EDGAR — all SpaceX filings", "url": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&company=space+exploration+technologies&type=&dateb=&owner=include&count=40", "desc": "Every public filing as it lands — 10-Ks, 10-Qs, 8-Ks, insider forms"},
                    {"name": "SPCX on Yahoo Finance", "url": "https://finance.yahoo.com/quote/SPCX", "desc": "Real-time quote, charts, financials, and analyst coverage"},
                    {"name": "SPCX on TradingView", "url": "https://www.tradingview.com/symbols/NASDAQ-SPCX/", "desc": "Advanced charting, technicals, and community trade ideas"},
                    {"name": "SPCX on Nasdaq", "url": "https://www.nasdaq.com/market-activity/stocks/spcx", "desc": "Exchange-of-record quote page, volume, and corporate data"},
                ],
            },
            {
                "title": "Spaceflight News & Analysis",
                "resources": [
                    {"name": "NASASpaceflight", "url": "https://www.nasaspaceflight.com", "desc": "The deepest independent launch reporting and Starbase coverage"},
                    {"name": "SpaceNews", "url": "https://spacenews.com", "desc": "Industry, policy, and business of the space sector"},
                    {"name": "Ars Technica — Space", "url": "https://arstechnica.com/space/", "desc": "Eric Berger's authoritative, skeptical spaceflight analysis"},
                    {"name": "Spaceflight Now", "url": "https://spaceflightnow.com", "desc": "Launch schedules and live mission coverage"},
                    {"name": "Eric Berger on X", "url": "https://x.com/SciGuySpace", "desc": "Breaking SpaceX news and reporting from Ars Technica's senior space editor"},
                    {"name": "Michael Sheetz on X", "url": "https://x.com/thesheetztweetz", "desc": "CNBC's space-business reporter — the SPCX investor angle"},
                ],
            },
            {
                "title": "Launch Tracking & Data",
                "resources": [
                    {"name": "Next Spaceflight", "url": "https://nextspaceflight.com", "desc": "Every upcoming launch with countdowns, rockets, and pads"},
                    {"name": "Flight Club", "url": "https://flightclub.io", "desc": "Live trajectory simulations and telemetry for orbital launches"},
                    {"name": "Jonathan's Space Report", "url": "https://planet4589.org/space/jsr/jsr.html", "desc": "Jonathan McDowell's authoritative catalogue of launches and satellites"},
                    {"name": "r/SpaceX", "url": "https://www.reddit.com/r/spacex/", "desc": "The largest SpaceX community — launch threads and technical discussion"},
                    {"name": "r/SpaceXLounge", "url": "https://www.reddit.com/r/SpaceXLounge/", "desc": "Looser SpaceX discussion, speculation, and community analysis"},
                ],
            },
            {
                "title": "AI & Compute — xAI, Grok & the Musk Stack",
                "resources": [
                    {"name": "xAI", "url": "https://x.ai", "desc": "Musk's AI company — the compute/AI-satellite thread that runs through the SpaceX story"},
                    {"name": "xAI News", "url": "https://x.ai/news", "desc": "Official xAI announcements — new Grok models, Colossus compute, and partnerships"},
                    {"name": "xAI API & Docs", "url": "https://docs.x.ai", "desc": "The Grok API — models, pricing, and capabilities (also powers this show)"},
                    {"name": "Grok", "url": "https://grok.com", "desc": "xAI's assistant — the AI that researches and voices this show"},
                    {"name": "Grok on X", "url": "https://x.com/grok", "desc": "Grok updates and the X-platform integration"},
                    {"name": "Cursor", "url": "https://cursor.com", "desc": "The AI code editor (Anysphere) — Grok is selectable in it; a first-class beat of this show's AI & Compute segment"},
                    {"name": "Cursor Changelog", "url": "https://cursor.com/changelog", "desc": "Cursor's latest releases and model integrations, including Grok"},
                    {"name": "Cursor on X", "url": "https://x.com/cursor_ai", "desc": "Official Cursor product updates — agent features, model swaps, and Grok availability"},
                    {"name": "Elon Musk on X", "url": "https://x.com/elonmusk", "desc": "First-hand program updates across SpaceX, xAI, and X"},
                ],
            },
            {
                "title": "Partnerships & Customers",
                "resources": [
                    {"name": "NASA Commercial Crew", "url": "https://www.nasa.gov/humans-in-space/commercial-space/commercial-crew-program/", "desc": "Dragon flies NASA astronauts to the ISS — SpaceX's anchor government partner"},
                    {"name": "NASA Artemis", "url": "https://www.nasa.gov/humans-in-space/artemis/", "desc": "Starship is the human landing system for NASA's return to the Moon"},
                    {"name": "T-Mobile Starlink", "url": "https://www.t-mobile.com/coverage/satellite-phone-service", "desc": "Starlink direct-to-cell — SpaceX's flagship carrier partnership"},
                    {"name": "Space Force / SSC", "url": "https://www.ssc.spaceforce.mil/", "desc": "National-security launch and Starshield contracts"},
                ],
            },
        ],
        "tools": [
            {"name": "SpaceX Launch Dashboard", "url": "https://nerranetwork.com/spacex-dashboard.html", "desc": "Live next-launch countdown, cadence, and fleet & payload stats", "badge": "Free"},
            {"name": "SPCX on TradingView", "url": "https://www.tradingview.com/symbols/NASDAQ-SPCX/", "desc": "Chart SPCX with technicals and alerts", "badge": "Free tier"},
            {"name": "SEC EDGAR Full-Text Search", "url": "https://efts.sec.gov/LATEST/search-index?q=%22space+exploration+technologies%22", "desc": "Search every word of every SpaceX filing", "badge": "Free"},
            {"name": "Next Spaceflight", "url": "https://nextspaceflight.com", "desc": "Never miss a launch — schedules and countdowns", "badge": "Free"},
        ],
        "faq": [
            {"q": "What is SpaceX Daily?", "a": "A daily podcast and blog that tracks SpaceX now that it's a public company (Nasdaq: SPCX). Every day: the day's developments with sources, what the spaceflight community is talking about, one honest counterpoint, a first-principles engineering deep dive, a dedicated AI & Compute segment (the SpaceX↔xAI/Grok thread), and the SPCX market picture. Hosted by Patrick in Vancouver."},
            {"q": "Why does a SpaceX show cover xAI, Grok, and Cursor?", "a": "Because the businesses are increasingly one stack. SpaceX earmarked IPO proceeds for AI compute infrastructure, is developing orbital data centers and 'AI satellites', and Starlink is the backhaul for a planet-wide compute-and-connectivity play. xAI (Grok, the Colossus datacenters) and X sit on the other side of that same Musk compute ecosystem — and Cursor (Anysphere) is where Grok reaches developers day to day. So the show carries a dedicated AI & Compute segment for Grok, xAI, X, Cursor, and the partnerships that show where the models are going."},
            {"q": "What is SPCX?", "a": "SPCX is SpaceX's stock ticker on the Nasdaq. SpaceX held the largest IPO in history in June 2026, pricing at $135 per share and raising about $75 billion at a valuation near $1.8 trillion. A dual-class share structure leaves Elon Musk with a controlling majority of the voting power. Nothing on this show is financial advice."},
            {"q": "Where do the numbers come from?", "a": "Official sources wherever possible — SpaceX announcements, the SEC S-1/prospectus and later filings, and credible reporting from NASASpaceflight, SpaceNews, Ars Technica, and CNBC. Community and social posts are clearly flagged as unverified. The live SPCX price on this page is refreshed every run from market data."},
            {"q": "How long are episodes?", "a": "About 11 to 14 minutes — enough to walk through the day's launches, programs, the engineering, the AI thread, and the market picture, short enough for a commute."},
            {"q": "Is this just Elon Musk fan content?", "a": "No. The show is genuinely balanced: every episode carries an honest counterpoint, and the premiere named the real risks — stretched valuation, Musk's concentrated voting control, and a launch business that still loses money while Starlink carries the profit. Enthusiasm grounded in numbers is the brand."},
        ],
    },
}


def _merge_show_meta(existing: dict, meta: dict) -> None:
    """Fill gaps in a registry entry from its ``network_meta.yaml`` counterpart.

    Per-key, and the curated Python value always wins. The previous version was
    all-or-nothing: ``if slug not in NETWORK_SHOWS`` discarded a YAML entry's
    thirty-odd keys the moment the slug also existed in Python, so a scaffolded
    show could not contribute a single field to a hand-written entry and nothing
    anywhere reported the drop. The two sources happen to be disjoint today
    (twelve slugs in Python, six in YAML), which is exactly why the footgun went
    unnoticed — it costs nothing now and silently eats a whole entry the first
    time someone scaffolds over a hardcoded show.
    """
    for key, value in meta.items():
        existing.setdefault(key, value)


def _merge_scaffolded_network_registry() -> None:
    """Overlay shows/network_meta.yaml (from scaffold_show.py) onto the registry.

    ``picker_tags`` is an ordinary registry key since 2026-09-21 rather than
    being diverted into a parallel ``_SHOW_PICKER_TAGS`` dict that only this
    function could write to — a hardcoded show could not declare tags at all,
    and the tags decide ``/topics/`` hub membership.
    """
    meta_path = SHOWS_DIR / "network_meta.yaml"
    if not meta_path.exists():
        return
    try:
        import yaml as _yaml
        extra = _yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
    except Exception:
        return
    if not isinstance(extra, dict):
        return
    for slug, meta in extra.items():
        if not isinstance(meta, dict):
            continue
        meta = dict(meta)
        # Layer curated resource blocks (resource_categories/tools/faq)
        # onto the scaffolded base metadata — keeps the rich, hand-written
        # link sets in Python instead of the auto-generated YAML.
        if slug in _SCAFFOLD_SHOW_RESOURCES:
            for key, value in _SCAFFOLD_SHOW_RESOURCES[slug].items():
                if not meta.get(key):
                    meta[key] = value
        existing = NETWORK_SHOWS.get(slug)
        if existing is None:
            NETWORK_SHOWS[slug] = meta
        else:
            _merge_show_meta(existing, meta)


# Must run AFTER _SCAFFOLD_SHOW_RESOURCES is defined — the merge layers those
# curated resource blocks onto each scaffolded entry (NameError at import time
# otherwise, which only fires once network_meta.yaml has its first entry).
_merge_scaffolded_network_registry()


def _apply_published_episode_lengths() -> None:
    """Every show dict's ``episode_length`` goes through ``engine.cadence``
    (Nov 3 2026): the hardcoded entries and the network_meta.yaml ones alike.
    A show in ``engine.cadence.COMPUTED_LENGTH_SHOWS`` prints the median of
    its last 14 episodes; every other show keeps its registry string,
    byte-identical, until the operator's yes."""
    from engine.cadence import published_episode_length
    for slug, cfg in NETWORK_SHOWS.items():
        if isinstance(cfg, dict) and "episode_length" in cfg:
            cfg["episode_length"] = published_episode_length(
                slug, str(cfg.get("episode_length") or ""))


_apply_published_episode_lengths()


def _apply_seo_meta_overrides() -> None:
    """Pin approved SEO metas onto registry entries (incl. YAML-sourced shows).

    Titles are applied at render time so the daily hook never rewrites them —
    see generate_show_page.
    """
    by_page = {
        cfg.get("show_page"): cfg
        for cfg in NETWORK_SHOWS.values()
        if isinstance(cfg, dict) and cfg.get("show_page")
    }
    for page, (_title, meta) in SEO_PAGE_COPY.items():
        cfg = by_page.get(page)
        if cfg is not None:
            cfg["meta_description"] = meta


_apply_seo_meta_overrides()


def _collect_dp_levers(limit: int = 6) -> list:
    """Extract recent "The Lever" actions from The DP Pod's digests.

    Each episode's digest carries a ``### The Lever`` section — one concrete
    individual action with honest numbers. The club page surfaces the most
    recent ones as an action board. Returns newest-first
    ``{episode_num, hook, lever_text, blog_url}`` dicts; empty list when no
    episodes exist yet (pre-launch) or parsing fails (never blocks the page).
    """
    import re as _re

    levers = []
    try:
        from engine.blog import extract_blog_metadata
        digest_dir = ROOT / "digests" / "dp_pod"
        if not digest_dir.exists():
            return []
        seen: dict[int, dict] = {}
        for md_file in sorted(digest_dir.glob("*.md")):
            text = md_file.read_text(encoding="utf-8")
            m = _re.search(
                r"###\s*The Lever\s*\n(.*?)(?:\n[━#]|\Z)", text, _re.DOTALL,
            )
            if not m:
                continue
            lever_text = " ".join(m.group(1).split())
            # Strip markdown bold/links for the card blurb; keep it short.
            lever_text = _re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", lever_text)
            lever_text = lever_text.replace("**", "").strip()
            if len(lever_text) > 340:
                cut = lever_text[:340]
                lever_text = cut[: cut.rfind(" ")] + "…"
            meta = extract_blog_metadata(text, "dp_pod", md_file.name, file_path=md_file)
            ep = meta.get("episode_num", 0)
            entry = {
                "episode_num": ep,
                "hook": meta.get("hook", ""),
                "lever_text": lever_text,
                "blog_url": f"blog/dp_pod/ep{ep:03d}.html",
                "filename": md_file.name,
            }
            if ep not in seen or md_file.name > seen[ep]["filename"]:
                seen[ep] = entry
        levers = sorted(seen.values(), key=lambda e: e["episode_num"], reverse=True)[:limit]
    except Exception as e:
        print(f"Warning: could not collect DP Pod levers: {e}")
    return levers


def _collect_dp_mindsets(limit: int = 6) -> list:
    """Extract recent "Think Positive" principles from The DP Pod's digests.

    Each episode's digest carries a ``### Think Positive`` section — one
    attributed mindset principle with a concrete mental rep. The club page
    surfaces the most recent ones as a "Mindset Shelf" so members can revisit
    and practice them between episodes. Returns newest-first
    ``{episode_num, hook, mindset_text, blog_url}`` dicts; empty list
    pre-launch or on parse failure (never blocks the page).
    """
    import re as _re

    mindsets = []
    try:
        from engine.blog import extract_blog_metadata
        digest_dir = ROOT / "digests" / "dp_pod"
        if not digest_dir.exists():
            return []
        seen: dict[int, dict] = {}
        for md_file in sorted(digest_dir.glob("*.md")):
            text = md_file.read_text(encoding="utf-8")
            m = _re.search(
                r"###\s*Think Positive\s*\n(.*?)(?:\n[━#]|\Z)", text, _re.DOTALL,
            )
            if not m:
                continue
            mindset_text = " ".join(m.group(1).split())
            mindset_text = _re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", mindset_text)
            mindset_text = mindset_text.replace("**", "").strip()
            if len(mindset_text) > 340:
                cut = mindset_text[:340]
                mindset_text = cut[: cut.rfind(" ")] + "…"
            meta = extract_blog_metadata(text, "dp_pod", md_file.name, file_path=md_file)
            ep = meta.get("episode_num", 0)
            entry = {
                "episode_num": ep,
                "hook": meta.get("hook", ""),
                "mindset_text": mindset_text,
                "blog_url": f"blog/dp_pod/ep{ep:03d}.html",
                "filename": md_file.name,
            }
            if ep not in seen or md_file.name > seen[ep]["filename"]:
                seen[ep] = entry
        mindsets = sorted(seen.values(), key=lambda e: e["episode_num"], reverse=True)[:limit]
    except Exception as e:
        print(f"Warning: could not collect DP Pod mindsets: {e}")
    return mindsets


def _collect_dp_dispatches(limit: int = 9) -> list:
    """Load operator-curated listener dispatches for The DP Pod's Dispatch Wall.

    Reads ``digests/dp_pod/dispatches.json`` — a file the OPERATOR curates by
    hand from real listener mail (the club charter forbids fabricated
    dispatches, so nothing here is ever generated). Schema per entry:
    ``{"name": "Sarah, Calgary", "date": "2026-07-10", "did": "...",
    "numbers": "...", "shoutout": "...", "episode_num": 3}`` — ``did`` is
    required, everything else optional. Entries missing ``did`` are skipped.
    Returns newest-first (file order preserved within a date); empty list
    when the file is absent/empty (the template renders the how-to state).
    """
    dispatches = []
    try:
        path = ROOT / "digests" / "dp_pod" / "dispatches.json"
        if not path.exists():
            return []
        raw = json.loads(path.read_text(encoding="utf-8"))
        entries = raw.get("dispatches", raw) if isinstance(raw, dict) else raw
        if not isinstance(entries, list):
            return []
        for e in entries:
            if not isinstance(e, dict) or not str(e.get("did", "")).strip():
                continue
            dispatches.append({
                "name": str(e.get("name", "A club member")).strip(),
                "date": str(e.get("date", "")).strip(),
                "did": str(e.get("did", "")).strip(),
                "numbers": str(e.get("numbers", "")).strip(),
                "shoutout": str(e.get("shoutout", "")).strip(),
                "episode_num": e.get("episode_num"),
            })
        dispatches.sort(key=lambda d: d.get("date") or "", reverse=True)
        dispatches = dispatches[:limit]
    except Exception as e:
        print(f"Warning: could not load DP Pod dispatches: {e}")
    return dispatches


def _email_pick_shows() -> list[dict]:
    """``[{slug, name, newsletter_tag}]`` for every show a reader can follow
    in the Nerra Daily email, in the registry's order. Empty on any failure:
    the form still works without its picker."""
    try:
        from engine.nerra_daily_email import email_show_tags

        return [
            {"slug": slug, "name": NETWORK_SHOWS[slug]["name"], "newsletter_tag": tag}
            for slug, tag in email_show_tags().items() if slug in NETWORK_SHOWS
        ]
    except Exception as exc:  # noqa: BLE001
        print(f"Warning: email show picker unavailable: {exc}")
        return []


def _newsletter_tag_for_slug(slug: str, fallback_name: str) -> str:
    """Return the Buttondown tag for a show.

    Reads ``newsletter.tag`` from the show's YAML when available so
    the network signup form posts the same tag string the per-show
    forms use. Falls back to the show's display name. Buttondown
    requires tags to contain at least one ASCII letter or digit, so
    Russian shows now ship ASCII tags ("Privet Russian", "Finansy
    Prosto") rather than their Cyrillic display names.
    """
    import yaml as _yaml

    yaml_path = SHOWS_DIR / f"{slug}.yaml"
    if yaml_path.exists():
        try:
            data = _yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
            tag = ((data.get("newsletter") or {}).get("tag") or "").strip()
            if tag:
                return tag
        except _yaml.YAMLError:
            pass
    return fallback_name


AUDIENCE_HEADLINE_PATH = ROOT / "api" / "audience_headline.json"


def _rank_shows_by_audience(shows, path=None):
    """Return ``shows`` with the most-listened first, for the homepage.

    The homepage hero icons and show grid used ``display_order`` alone,
    which put Tesla 21st and SpaceX 22nd of 31 while the two carry most
    of the network's downloads. The ranking reads 30-day RSS downloads
    from the committed ``api/audience_headline.json`` (the network's
    headline audience number, rebuilt nightly). A show with no measured
    downloads keeps its ``display_order`` place after the ranked ones,
    ties fall back to ``display_order``, and a missing or unreadable file
    returns the list unchanged. Only the homepage uses this: the nav,
    footer and every other page keep ``display_order``.
    """
    path = AUDIENCE_HEADLINE_PATH if path is None else Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        per_show = data.get("shows") or {}
    except (OSError, ValueError, AttributeError):
        return list(shows)
    if not isinstance(per_show, dict):
        return list(shows)

    def _downloads(slug):
        entry = per_show.get(slug)
        value = entry.get("downloads_30d") if isinstance(entry, dict) else None
        return value if isinstance(value, (int, float)) and value > 0 else None

    ranked = [s for s in shows if _downloads(s["slug"]) is not None]
    rest = [s for s in shows if _downloads(s["slug"]) is None]
    # Python's sort is stable, so equal counts keep display_order.
    ranked.sort(key=lambda s: -_downloads(s["slug"]))
    return ranked + rest


FUNNEL_PATH = ROOT / "api" / "funnel.json"


def _channel_views_by_show(lang, path=None):
    """Slug -> 30-day YouTube views on the ``lang`` channel, read from the
    committed ``api/funnel.json`` (``stages.reach.by_show[slug].by_channel
    [lang].views``, rebuilt nightly by scripts/build_funnel.py).

    ``None`` when the file is missing or unreadable — the callers then fall
    back to the English ranking — and ``{}`` when it is readable but no show
    has a row on that channel. A show with no row, or with 0 views, is absent
    from the mapping (never written as 0).
    """
    path = FUNNEL_PATH if path is None else Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        by_show = ((data.get("stages") or {}).get("reach") or {}).get("by_show") or {}
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(by_show, dict):
        return None
    out = {}
    for slug, entry in by_show.items():
        channel = (entry.get("by_channel") or {}).get(lang) if isinstance(entry, dict) else None
        views = channel.get("views") if isinstance(channel, dict) else None
        if isinstance(views, (int, float)) and views > 0:
            out[slug] = views
    return out


def _rank_shows_by_channel_views(shows, lang, path=None):
    """Return ``shows`` ranked by the ``lang`` YouTube channel's own 30-day
    views, for that language's front page (``<lang>/index.html``).

    Nov 3 2026: both language hubs ranked their shows with
    ``_rank_shows_by_audience`` — ENGLISH RSS downloads — so ru/index.html
    put SpaceX and Tesla first and Fascinating Frontiers last while
    @NerraRU's views ran FF 20,074 > SpaceX 5,966 > Tesla 4,901. A show with
    no row on the channel (Modern Investing on ru and fr, the native Russian
    shows) keeps its ``display_order`` place AFTER the ranked ones; ties fall
    back to ``display_order``. A missing or unreadable file, or a file with
    no row for the channel at all, falls back to the English ranking. Only
    the language hubs use this: the English homepage keeps
    ``_rank_shows_by_audience``.
    """
    views = _channel_views_by_show(lang, path)
    if not views:
        return _rank_shows_by_audience(shows)
    ranked = [s for s in shows if s["slug"] in views]
    rest = [s for s in shows if s["slug"] not in views]
    # Python's sort is stable, so equal counts keep display_order.
    ranked.sort(key=lambda s: -views[s["slug"]])
    return ranked + rest


def _build_all_shows_list():
    """Build a list of all shows with metadata needed by templates."""
    shows = [
        {
            "name": cfg["name"],
            "slug": cfg["slug"],
            "show_page": cfg["show_page"],
            "summaries_page": cfg["summaries_page"],
            "podcast_image": cfg["podcast_image"],
            "rss_file": cfg["rss_file"],
            # A feed file only exists once a show has published. Nerra Voices
            # has a page, a registry entry and a feed NAME but no episodes, so
            # the footer's per-show RSS list linked
            # nerra_voices_podcast.rss from every page on the site — the
            # single most-repeated broken link there was. Same rule the Sep 3
            # pass applied to the per-show blog index's RSS button.
            "has_feed": (ROOT / cfg["rss_file"]).exists(),
            "language_feeds": _collect_language_feeds(cfg["rss_file"], ""),
            "brand_color": cfg["brand_color"],
            "tagline": cfg["tagline"],
            "schedule": cfg.get("schedule", "Daily"),
            "episode_length": cfg.get("episode_length", ""),
            "description_long": cfg.get("description_long", cfg["description"]),
            "source_highlights": cfg.get("source_highlights", []),
            "audience": cfg.get("audience", ""),
            "apple_podcasts_url": _apple_links_for(
                cfg["slug"], cfg.get("apple_podcasts_url"))["apple_podcasts_url"],
            "spotify_url": _spotify_url_for(cfg["slug"], cfg.get("spotify_url")),
            "picker_tags": cfg.get("picker_tags") or {},
            # ``strand`` groups shows that share a host or a format so the nav,
            # the footer and the homepage can name the group instead of
            # rendering 18 flat links. Today the only strand is "mira" — the
            # three shows the network's AI host presents, which display_order
            # scatters across the list (0.5, 13, 13.5).
            "strand": cfg.get("strand", ""),
            # The language the show's pages render in (engine.show_lang).
            # The chrome lists the shows of the PAGE's language and sends a
            # reader to the other languages' hubs (Oct 18 2026) — before
            # this the English nav, footer and homepage carried the two
            # Russian shows beside the English ones.
            "page_lang": _show_lang.page_lang(cfg["slug"]),
            # ``host`` (Sep 2026): who presents the show — patrick | dan |
            # mira | patrick_dan. Separate from ``strand`` because Mira also
            # hosts news desks that must NOT inherit the interview claim band
            # (strand "mira" stays the three claim-bearing shows).
            "host": cfg.get("host", ""),
            # The interview shows each have their own guest-application page;
            # sending a Nerra Voices reader to the Age of AI form files their
            # application against the wrong show.
            "apply_page": cfg.get("apply_page", ""),
            "blog_page": f"blog/{cfg['slug']}/index.html",
            "newsletter_tag": _newsletter_tag_for_slug(cfg["slug"], cfg["name"]),
            # Oct 13 2026, Nerra Personal gating: "public" | "members_only" |
            # "public_weekly", read from the show YAML (engine.access) so the
            # badge can never disagree with what the pipeline publishes.
            **_access_card_fields(cfg["slug"]),
            "_order": cfg.get("display_order", 99),
        }
        for cfg in NETWORK_SHOWS.values()
    ]
    shows.sort(key=lambda s: s["_order"])
    return shows


def _public_shows(shows=None):
    """Shows a visitor can listen to for free: public access, feed exists.

    ONE filter for every sentence that counts "free shows" — the homepage
    standfirst, the default meta description and the network share card
    (Oct 18 2026; the card had said 31 beside the homepage's 26).
    """
    from engine import landing_test as _lt
    shows = _build_all_shows_list() if shows is None else shows
    return [
        s for s in shows
        if s.get("access", "public") in _lt.PUBLIC_ACCESS_MODES
        and s.get("has_feed", True)
    ]


def _access_card_fields(slug):
    """``access`` / ``access_label`` for one show's card and page."""
    try:
        from engine.access import _config_for, describe, mode_for_slug

        mode = mode_for_slug(slug, ROOT)
        cfg = _config_for(slug, str(ROOT))
        label = describe(cfg) if (cfg is not None and mode != "public") else ""
    except Exception:  # noqa: BLE001 — an unreadable mode is never "public"
        mode, label = "members_only", "Members only"
    return {"access": mode, "access_label": label}


def _url_encode_image(image_path):
    """URL-encode an image filename for use in OG/meta tags."""
    return quote(image_path, safe="/")


def _path_prefix(html_path):
    """Return a relative prefix to reach the repo root from *html_path*.

    For root-level files (e.g. ``tesla.html``) this returns ``""``.
    For files in subdirectories (e.g. ``ru/finansy-prosto.html``) this
    returns ``"../"``, so that ``{{ path_prefix }}styles/main.css`` resolves
    correctly regardless of page depth.
    """
    depth = html_path.count("/")
    return "../" * depth


def _load_mit_performance_data():
    """Return the Modern Investing performance block for template rendering.

    Tries ``api/dashboard.json`` first (regenerated by ``generate_dashboard.py``
    in CI before this script runs). Falls back to calling the aggregator
    directly so local dev / dry-run also works. Returns ``None`` if neither
    path yields usable data — the template gates on
    ``performance_data and performance_data.available``.
    """
    import json
    dashboard_path = ROOT / "api" / "dashboard.json"
    if dashboard_path.exists():
        try:
            data = json.loads(dashboard_path.read_text(encoding="utf-8"))
            perf = data.get("mit_performance")
            if isinstance(perf, dict) and perf.get("available"):
                return perf
        except (json.JSONDecodeError, OSError):
            pass
    # Fallback to the aggregator so `generate_html.py` works standalone.
    try:
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "scripts"))
        from generate_dashboard import aggregate_mit_performance  # type: ignore
        return aggregate_mit_performance(ROOT)
    except Exception:
        return None


def _mit_chart_data(tracker):
    """Build chart-ready series from the investment tracker for the MIT
    performance page: an equity curve (cumulative % over closed trades by
    date), the win/loss split, and per-sector P&L. Returns {} when the
    tracker is missing so the template's charts simply don't render."""
    import math

    def _fin(v):
        """Finite float or None (guards the yfinance-NaN class so the
        baked JSON never contains NaN/Infinity, which break JSON.parse)."""
        try:
            f = float(v)
            return f if math.isfinite(f) else None
        except (TypeError, ValueError):
            return None

    if not isinstance(tracker, dict):
        return {}
    trades = [t for t in tracker.get("trades", [])
              if isinstance(t, dict) and _fin(t.get("pnl_pct")) is not None and t.get("date")]
    trades.sort(key=lambda t: t.get("date", ""))
    equity, cum = [], 0.0
    for t in trades:
        cum += _fin(t["pnl_pct"])
        equity.append({"date": t["date"], "cum": round(cum, 2),
                       "symbol": t.get("symbol", "")})
    s = tracker.get("summary", {}) or {}
    sectors = tracker.get("sectors", {}) or {}
    sector_pnl = sorted(
        ({"sector": k.replace("_", " "), "pnl": round(_fin(v.get("cumulative_pnl")) or 0.0, 2),
          "trades": v.get("trade_count", 0)}
         for k, v in sectors.items() if (v or {}).get("trade_count", 0) > 0),
        key=lambda x: x["pnl"], reverse=True,
    )
    recent = [{"date": t.get("date", ""), "symbol": t.get("symbol", ""),
               "strategy": t.get("strategy", ""), "pnl": _fin(t.get("pnl_pct"))}
              for t in reversed(trades[-8:])]
    # Monthly P&L (sum of closed-trade % points per calendar month) — same
    # basis as the equity curve, just bucketed; powers a green/red bar chart.
    from collections import OrderedDict
    by_month = OrderedDict()
    for t in trades:
        ym = (t.get("date") or "")[:7]  # YYYY-MM
        if len(ym) == 7:
            by_month[ym] = by_month.get(ym, 0.0) + _fin(t["pnl_pct"])
    monthly_pnl = [{"month": k, "pnl": round(v, 2)} for k, v in by_month.items()]
    return {
        "equity_curve": equity,
        "monthly_pnl": monthly_pnl,
        "winloss": {"wins": s.get("wins", 0), "losses": s.get("losses", 0),
                    "breakeven": s.get("breakeven", 0)},
        "sector_pnl": sector_pnl,
        "recent_trades": recent,
        "headline": {
            "cumulative_pnl": _fin(s.get("cumulative_pnl")),
            "cumulative_alpha": _fin(s.get("cumulative_alpha_vs_nasdaq")),
            "win_rate": _fin(s.get("win_rate_pct")),
            "best": _fin(s.get("best_trade_pct")), "worst": _fin(s.get("worst_trade_pct")),
            "longest_win_streak": s.get("longest_win_streak"),
        },
    }


def _load_tesla_narrative_data():
    """Load the Tesla narrative tracker for the public page."""
    import json
    tracker_path = ROOT / "digests" / "tesla_shorts_time" / "tesla_narrative_tracker.json"
    if not tracker_path.exists():
        return None
    try:
        data = json.loads(tracker_path.read_text(encoding="utf-8"))
        return {
            "available": True,
            "programs": data.get("programs", {}),
            "last_updated": data.get("last_updated", ""),
        }
    except Exception:
        return None


def _with_utm(url, source="nerranetwork", medium="web", campaign=""):
    """Jinja filter: append UTM tracking parameters to an outbound URL.

    Skips empty URLs. Preserves existing query parameters. Used for
    Apple Podcasts / Spotify links so we can attribute subscriber
    acquisition by source.
    """
    if not url:
        return url
    # Don't double-tag URLs that already have utm parameters
    if "utm_source=" in url:
        return url
    sep = "&" if "?" in url else "?"
    parts = ["utm_source=" + quote(source), "utm_medium=" + quote(medium)]
    if campaign:
        parts.append("utm_campaign=" + quote(campaign))
    return url + sep + "&".join(parts)


_PUBLIC_SHOW_COUNT = None


def _public_show_count_cached() -> int:
    global _PUBLIC_SHOW_COUNT
    if _PUBLIC_SHOW_COUNT is None:
        _PUBLIC_SHOW_COUNT = len(_public_shows())
    return _PUBLIC_SHOW_COUNT


def _members_show_count(shows=None) -> int:
    """Shows that publish only for Nerra Personal members (feed exists, not
    public). Oct 18 2026: about/support/explore/how-to-listen/press counted
    these five desks inside "N shows … all free" while the homepage said 26.
    Every "free" sentence uses ``_public_shows``; a page that LISTS these
    shows says how many are members-only instead of calling them free."""
    from engine import landing_test as _lt
    shows = _build_all_shows_list() if shows is None else shows
    return sum(
        1 for s in shows
        if s.get("access", "public") not in _lt.PUBLIC_ACCESS_MODES
        and s.get("has_feed", True)
    )


def _get_jinja_env():
    """Create a shared Jinja2 environment with marketing globals + filters."""
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=False,
        keep_trailing_newline=True,
    )
    # Make marketing config available in every template without
    # threading it through every render() call.
    env.globals["marketing"] = MARKETING_CONFIG
    # Dec 15 2026: base.html.j2 fits every page's own meta description.
    from engine.titles import fit_description as _fit_description
    env.filters["fit_description"] = _fit_description
    # The network's own accounts, so the footer, the share cards and the
    # Organization JSON-LD can never disagree about which handle is ours.
    env.globals["network_social"] = network_social_links()
    env.globals["network_x_handle"] = NETWORK_SOCIAL["x"]["handle"]
    # The capture tag a first-party signup form sends, from the module that
    # owns the closed vocabulary (CLAUDE.md's second standing rule) — never a
    # literal in a template. Until Sep 2026 none of the three site forms sent
    # a source at all, so `api/funnel.json`'s `capture.by_source` was
    # structurally incapable of ever holding a row: the Worker accepted the
    # whole allow-list and nothing exercised it.
    env.globals["capture_source_site"] = F.source_tag(F.SOURCE_SITE)
    # Dec 8 2026: a reason to subscribe you can check first. Every ask for
    # the email lands on a form that described the email but never showed
    # one; the most recent send's public archive copy is the sample.
    env.globals["nerra_daily_recent_email"] = _nerra_daily_recent_email()
    # One listener-facing address, owned by engine.brand (Oct 1 2026: the
    # editorial page said one address and the FAQ/contact pages another).
    from engine.brand import CONTACT_EMAIL as _contact_email
    env.globals["contact_email"] = _contact_email
    from engine.brand import sponsor_policy as _sponsor_policy
    env.globals["sponsor_policy"] = _sponsor_policy()
    # The Mira claim, its basis and its correction invitation. Registered as a
    # global rather than threaded through each generator's context so that
    # every surface renders the same three paragraphs from engine/brand.py —
    # the claim is the network's most quotable and most contestable sentence,
    # and a drifted copy of it is worse than no copy.
    from engine.brand import (
        MIRA_FIRST_CLAIM, MIRA_FIRST_CLAIM_BASIS, MIRA_FIRST_CLAIM_FOOTNOTE,
        MIRA_HOST_NAME, MIRA_NETWORK_ROLE, MIRA_SHORT_DESCRIPTION,
    )
    # The three Mira shows with their real published state, so any page can
    # name them without its generator threading a context key (press.html and
    # the Mira hub both need them). Read at env-creation time from the
    # committed summaries files.
    env.globals["mira_shows"] = _mira_shows()
    # The interview steps, for the Mira hub and any show page that runs them
    # (rendered by the ``mira_steps_list`` macro; ``compact=true`` picks the
    # subset brand.MIRA_INTERVIEW_STEPS_COMPACT names).
    from engine.brand import MIRA_INTERVIEW_STEPS as _steps, MIRA_INTERVIEW_STEPS_COMPACT as _compact
    env.globals["mira_steps"] = list(_steps)
    env.globals["mira_steps_compact"] = [_steps[i] for i in _compact]
    # The claims-and-corrections process (Oct 1 2026): the steps the ledger
    # pages print and the status vocabulary every badge renders from. One
    # owner (engine.brand), registered the way mira_steps is, so a template
    # cannot type its own step title or invent a status colour.
    from engine.brand import (
        CLAIMS_RECHECK_DAYS as _claims_recheck_days,
        CLAIMS_STATUS_LABELS as _claims_status_labels,
        claims_process_steps as _claims_process_steps,
    )
    env.globals["claims_process"] = _claims_process_steps()
    env.globals["claims_status_labels"] = dict(_claims_status_labels)
    env.globals["claims_recheck_days"] = _claims_recheck_days
    # The Nerra app (Dec 20 2026): the Smart App Banner in base.html.j2
    # renders only while engine.brand.NERRA_APP_LIVE is on.
    from engine.brand import NERRA_APP_LIVE as _nerra_app_live
    from engine.funnel import APP_STORE_ID as _app_store_id
    # May a page show a share price? (engine.share_prices, Dec 25 2026)
    env.globals["prices_licensed"] = _share_prices.prices_shown()
    env.globals["nerra_app"] = {"live": _nerra_app_live, "id": _app_store_id}
    env.globals["mira"] = {
        "host_name": MIRA_HOST_NAME,
        "summary": MIRA_SHORT_DESCRIPTION,
        "network_role": MIRA_NETWORK_ROLE,
        "claim": MIRA_FIRST_CLAIM,
        "basis": MIRA_FIRST_CLAIM_BASIS,
        "footnote": MIRA_FIRST_CLAIM_FOOTNOTE,
    }
    # Footer copyright year (Sep 2026 review: "© 2026" was a literal in
    # base.html.j2 and would have rolled over to wrong on Jan 1).
    env.globals["current_year"] = datetime.now(timezone.utc).year
    # Canonical site home. Internal links must point at ``/`` (the homepage
    # canonical), never ``/index.html`` — Sep 2026 Search Console hygiene.
    env.globals["home_url"] = "/"
    # The site's languages (Oct 18 2026): the header's Language menu, the
    # footer and the homepage/hub hreflang group all read these rows.
    # engine.show_lang derives them from the show YAMLs.
    env.globals["site_languages"] = _site_language_links()
    env.globals["site_hreflang"] = _site_hreflang_alternates()
    # Template-side existence check for optional assets (blog RSS feeds).
    # Used so a missing ``blog_<slug>.rss`` is not advertised as a 404 link.
    env.globals["site_file_exists"] = lambda rel: (ROOT / str(rel)).is_file()
    # Oct 29 2026: a content hash on each shared script and stylesheet, so
    # the installed app's service worker (stale-while-revalidate on assets)
    # never pairs a new page with an old script. The hash follows the file's
    # bytes: an unchanged file renders byte-identical pages.
    env.globals["asset_v"] = _asset_version
    # Same-show "More from <show>" links on episode posts (Oct 22 2026 crawl
    # pass). Template-only surface — no engine.blog change — so crawl paths
    # reach older episodes from any post that regenerates.
    env.globals["more_from_show_episodes"] = more_from_show_episodes
    env.globals["BLOG_ARCHIVE_NOINDEX_FROM_PAGE"] = BLOG_ARCHIVE_NOINDEX_FROM_PAGE
    # Oct 18 2026: the tagline and the promise lead every surface that
    # introduces the network; engine.brand owns the words. Visitor-facing
    # ``network_promise`` is count-free (operator Oct 18 follow-up) — never
    # bake a show number into the hero / default meta; pages that still
    # need a live count call ``public_show_count()`` explicitly.
    from engine import brand as _brand_copy
    env.globals["network_tagline"] = _brand_copy.NETWORK_TAGLINE
    env.globals["network_tagline_ru"] = _brand_copy.NETWORK_TAGLINE_RU
    env.globals["network_tagline_fr"] = _brand_copy.NETWORK_TAGLINE_FR
    env.globals["network_promise_short"] = _brand_copy.NETWORK_PROMISE_SHORT

    def _network_promise_visitor(_n=None) -> str:
        return _brand_copy.network_promise_visitor()

    env.globals["network_promise"] = _network_promise_visitor
    # Live count for pages that still name it (explore / how-to-listen /
    # join stats). Never hard-code the number in a template.
    env.globals["public_show_count"] = _public_show_count_cached
    env.globals["members_show_count"] = _members_show_count
    # Oct 18 2026: every page's share card is decided in one place (base.html.j2
    # calls this) — see engine/share_cards.py.
    from engine import share_cards as _share_cards
    env.globals["resolve_og_image"] = lambda og="", canonical="", alt="": (
        _share_cards.resolve_og_image(og, canonical, shows=NETWORK_SHOWS, alt=alt))
    env.filters["with_utm"] = _with_utm
    # Dec 8 2026: structured data for every page that writes none of its own
    # (base.html.j2 block ``page_schema``; engine/page_schema.py).
    from engine import page_schema as _page_schema
    from markupsafe import Markup as _Markup

    def _page_schema_json(canonical_url, page_title="", description="", *,
                          lang="en", items=None, name="", main=True):
        return _Markup(_page_schema.to_script_json(_page_schema.page_schema(
            canonical_url, page_title, description, lang=lang,
            shows=NETWORK_SHOWS, items=items, name=name, main=main)))
    env.globals["page_schema_json"] = _page_schema_json
    # Jinja's default ``tojson`` filter inherits Python's
    # ``ensure_ascii=True``, which escapes Cyrillic to ``Ф...``
    # in rendered HTML. That's bad for SEO (Google parsers prefer
    # readable Unicode) and bad for shareable copy-paste. Override the
    # policy so ``{{ show_name | tojson }}`` for "Финансы Просто"
    # renders as ``"Финансы Просто"`` instead of ``"Фи..."``.
    env.policies["json.dumps_kwargs"] = {
        "sort_keys": True,
        "ensure_ascii": False,
    }
    return env


# ---------------------------------------------------------------------------
# Summaries pages
# ---------------------------------------------------------------------------

#: Markdown links left as text on summaries SSR cards (Nerra Daily emits
#: ``[Full episode notes](/blog/<slug>/epNNN.html)``; engine/summaries_ssr
#: deliberately does not linkify). Without this pass crawlers request the
#: path including the closing ``)``. Mirrors templates/summaries_page.html.j2
#: ``linkify`` for relative + https destinations.
_SUMMARY_MD_LINK_RE = re.compile(
    r"\[([^\]]+)\]\(((?:https?://|/)[^)\s]+)\)"
)


def _linkify_summary_md_links(html: str) -> str:
    """Turn residual ``[label](/path)`` text inside SSR summary HTML into anchors."""
    if not html or "[" not in html:
        return html

    def _repl(match: re.Match) -> str:
        label, href = match.group(1), match.group(2)
        return (
            f'<a href="{href}" target="_blank" rel="noopener">{label}</a>'
        )

    return _SUMMARY_MD_LINK_RE.sub(_repl, html)


def summaries_page_seo(slug: str) -> tuple[str, str]:
    """The ``<title>`` and meta description of a show's summaries page.

    Dec 7 2026 (weekly SEO run): every English summaries page inherited its
    show page's approved meta description through ``**cfg`` and was titled
    "<Show> | Summaries", so 29 pairs of indexed pages (both in
    sitemap.xml) asked Google to choose between two identical snippets for
    the same show query. The show page keeps the approved copy in
    docs/seo-titles-final.md; the summaries page describes what it is, the
    most recent episodes summarised, in the one page-title shape
    (``engine.titles.web_page_title``). A page in another language keeps the
    show's own-language copy until a translated line is written for it.
    """
    cfg = NETWORK_SHOWS[slug]
    name = cfg["name"]
    if _show_lang.page_lang(slug) != "en":
        return f"{name} | Summaries", cfg.get("meta_description", "")
    title = _titles.web_page_title("Latest episodes, summarised", name)
    meta = (
        f"Summaries of the latest {name} episodes, each with a player and "
        f"its sources. Every episode and transcript is in the archive."
    )
    return title, meta


def generate_summaries_page(slug, *, dry_run=False, output_dir=None):
    """Render and write a summaries page for a single show.

    *output_dir* redirects the write so a guard can render the CURRENT
    template into ``tmp_path`` rather than reading a committed page.
    """
    cfg = NETWORK_SHOWS[slug]
    env = _get_jinja_env()
    template = env.get_template("summaries_page.html.j2")

    podcast_logo_url = None
    og_image_url = None
    if cfg.get("podcast_image"):
        podcast_logo_url = f"{GITHUB_RAW}/{_url_encode_image(cfg['podcast_image'])}"
        og_image_url = podcast_logo_url

    prefix = _path_prefix(cfg["summaries_page"])
    page_title, meta_description = summaries_page_seo(slug)

    context = {
        **cfg,
        "path_prefix": prefix,
        "show_name": cfg["name"],
        "show_slug": cfg["slug"],
        "page_title": page_title,
        "meta_description": meta_description,
        "podcast_logo_url": podcast_logo_url,
        "og_image": og_image_url,
        "show_color": cfg["brand_color"],
        "show_color_dark": cfg.get("brand_color_dark", cfg["brand_color"]),
        "canonical_url": f"{GITHUB_RAW}/{cfg['summaries_page']}",
        # Dec 22 2026: a full-text copy of the newest posts is not a page to
        # rank against them (engine/index_policy.py, docs/index_policy.md).
        "robots_tag": _index_policy.summaries_robots_meta(),
        "rss_url": f"{prefix}{cfg['rss_file']}",
        # A show registered before its first episode has a feed NAME but no
        # feed FILE; linking it 404s (Nerra Voices).
        "has_feed": (ROOT / cfg["rss_file"]).exists(),
        "hero_title": cfg["name"],
        # Honest label (Sep 2026 review): the summaries JSON holds the most
        # recent ~30 episodes, not the archive — the blog has every episode.
        "hero_subtitle": f"The most recent {cfg['name']} episodes, summarised with a player for each. The complete archive, with transcripts, is on the blog.",
        "blog_page": f"blog/{cfg['slug']}/index.html",
        "all_shows": _build_all_shows_list(),
        "page_lang": _show_lang.page_lang(slug),
        # Server-rendered cards (Sep 21 2026). This page was 100% built in
        # the browser: with JavaScript off it WAS the sentence "Loading …
        # summaries…", including on nerra-daily-summaries.html, the archive
        # of the network's most-visited show. The script still replaces the
        # whole container on load, so these are a floor rather than a second
        # implementation to keep in sync.
        "ssr_cards": [
            {**card, "summary_html": _linkify_summary_md_links(card.get("summary_html") or "")}
            for card in _summaries_ssr.summary_cards(
                ROOT / cfg.get("json_path", ""), slug)
        ],
        **_read_show_youtube(slug),
    }

    html = template.render(**context)

    out_path = (Path(output_dir) / cfg["summaries_page"] if output_dir
                else ROOT / cfg["summaries_page"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(html):,} bytes)")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path} ({len(html):,} bytes)")
    return out_path


def generate_all_summaries(*, dry_run=False, output_dir=None):
    """Generate summaries pages for every show."""
    paths = []
    for slug in NETWORK_SHOWS:
        result = generate_summaries_page(
            slug, dry_run=dry_run, output_dir=output_dir)
        if result:
            paths.append(result)
    return paths


# ---------------------------------------------------------------------------
# Show pages
# ---------------------------------------------------------------------------

def generate_mit_performance_page(*, dry_run=False):
    """Generate the dedicated Modern Investing Techniques Performance & Lessons page."""
    cfg = NETWORK_SHOWS["modern_investing"]
    env = _get_jinja_env()
    template = env.get_template("mit_performance_page.html.j2")

    performance_data = _load_mit_performance_data()

    # Load richer data directly from tracker for the dedicated page
    tracker_data = None
    try:
        tracker_path = ROOT / "digests" / "modern_investing" / "investment_tracker.json"
        if tracker_path.exists():
            tracker_data = json.loads(tracker_path.read_text(encoding="utf-8"))
    except Exception:
        pass

    _mit_perf_desc = (
        "Modern Investing Techniques' public practice-portfolio record: "
        "every simulated trade with entry and exit dates, alpha versus the "
        "NASDAQ, S&P 500 and TSX, the fixed rulebook, and the downloadable "
        "trade ledger so anyone can verify the numbers."
    )
    context = {
        "show": cfg,
        "performance_data": performance_data,
        "tracker": tracker_data,
        "mit_charts": _mit_chart_data(tracker_data),
        "path_prefix": "",
        # Sep 2026 review: the page rendered ``<title></title>`` and an
        # empty meta description — the template's ``block title`` was
        # never wired into base.html.j2 and no page_title was passed.
        "page_title": "Modern Investing Techniques — Performance & Lessons Learned | Nerra Network",
        "page_description": _mit_perf_desc,
        "meta_description": _mit_perf_desc,
        "meta_keywords": "Modern Investing Techniques performance, practice portfolio, simulated trades, alpha vs NASDAQ, trade ledger",
        "canonical_url": "https://nerranetwork.com/modern-investing-performance.html",
        "og_image": f"https://nerranetwork.com/{cfg.get('podcast_image', 'assets/og-preview.png')}",
        "theme_color": cfg.get("brand_color", "#6B47FF"),
        "show_color": cfg.get("brand_color", ""),
        "show_color_dark": cfg.get("brand_color_dark", cfg.get("brand_color", "")),
        "is_russian": False,
        "t": {
            "nav_shows": "Shows", "nav_blog": "Blog", "all_blog_posts": "All Blog Posts",
            "show_blog_suffix": "Blog", "nav_start_here": "Start Here", "nav_listen": "How to Listen",
            "nav_about": "About", "nav_player": "Player", "nav_home": "Home",
            "footer_network_status": "Network Status"
        },
        "all_shows": _build_all_shows_list(),
        "youtube": _read_show_youtube("modern_investing"),
        "image_provider": _read_show_image_provider("modern_investing"),
    }

    html = template.render(**context)
    out_path = ROOT / cfg["performance_page"]

    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(html):,} bytes)")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote dedicated MIT Performance page: {out_path}")
    return out_path


def generate_tesla_narrative_page(*, dry_run=False):
    """Generate the public Tesla Narrative Tracker / Storylines page."""
    env = _get_jinja_env()
    template = env.get_template("tesla_narrative_page.html.j2")

    narrative_data = _load_tesla_narrative_data()

    context = {
        "narrative": narrative_data,
        # base.html.j2 renders <title>{{ page_title }}</title> — a
        # VARIABLE, not a block. The template's {% block title %} was dead
        # markup, and because this bespoke generator (unlike the generic
        # generate_narrative_page) never passed page_title, the flagship
        # show's Story Tracker shipped with an empty <title></title> and
        # blank og:title/description (Aug 15 2026 review).
        "page_title": "Tesla Shorts Time — Narrative Tracker | Nerra Network",
        "meta_description": (
            "The ongoing storylines Tesla Shorts Time tracks over time — "
            "current status, key open questions, and real progress across "
            "episodes."
        ),
        "canonical_url": "https://nerranetwork.com/tesla-narrative.html",
        "og_image": "https://nerranetwork.com/assets/covers/tesla-shorts-time.jpg",
        "path_prefix": "",
        "is_russian": False,
        "t": {
            "nav_shows": "Shows", "nav_blog": "Blog", "all_blog_posts": "All Blog Posts",
            "show_blog_suffix": "Blog", "nav_start_here": "Start Here", "nav_listen": "How to Listen",
            "nav_about": "About", "nav_player": "Player", "nav_home": "Home",
            "footer_network_status": "Network Status"
        },
        "all_shows": _build_all_shows_list(),
    }

    html = template.render(**context)
    out_path = ROOT / "tesla-narrative.html"

    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return out_path

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote dedicated Tesla Narrative page: {out_path}")
    return out_path


def _load_narrative_data(slug):
    """Load a memory-enabled show's narrative tracker for its public page."""
    import json
    from engine import show_memory
    mcfg = show_memory.get_config(slug)
    if mcfg is None:
        return None
    tracker_path = ROOT / "digests" / slug / mcfg.narrative_filename
    if not tracker_path.exists():
        return None
    try:
        data = json.loads(tracker_path.read_text(encoding="utf-8"))
        return {
            "available": True,
            "programs": data.get("programs", {}),
            "last_updated": data.get("last_updated", ""),
        }
    except Exception:
        return None


def generate_narrative_page(slug, *, dry_run=False, output_dir=None):
    """Generate the public Narrative Tracker page for a memory-enabled show.

    Generic counterpart to generate_tesla_narrative_page (Tesla keeps its own,
    richer page). No-ops cleanly when the show has no memory config or no
    committed tracker yet.

    *output_dir* redirects the write, as in ``generate_show_page``.
    """
    from engine import show_memory
    cfg = NETWORK_SHOWS.get(slug)
    mcfg = show_memory.get_config(slug)
    if cfg is None or mcfg is None:
        return None
    narrative_data = _load_narrative_data(slug)
    if not narrative_data:
        return None

    env = _get_jinja_env()
    template = env.get_template("narrative_page.html.j2")
    context = {
        "narrative": narrative_data,
        "show_name": cfg["name"],
        "show_slug": slug,
        "x_account": cfg.get("x_account") or "",
        "brand_color": cfg.get("brand_color", ""),
        "source_path": f"digests/{slug}/{mcfg.narrative_filename}",
        # In-content way back to the show (Sep 2026 review: the tracker
        # was a dead end — no link to the show page, blog, or feed).
        "show_page": cfg.get("show_page", ""),
        "blog_page": cfg.get("blog_page", f"blog/{slug}/index.html"),
        "summaries_page": cfg.get("summaries_page", ""),
        "rss_file": cfg.get("rss_file", ""),
        "has_feed": bool(cfg.get("rss_file"))
        and (ROOT / cfg["rss_file"]).exists(),
        "page_title": f"{cfg['name']} — Narrative Tracker | Nerra Network",
        "meta_description": (
            f"The ongoing storylines {cfg['name']} tracks over time — current status, "
            "key open questions, and real progress across episodes."
        ),
        "og_image": f"https://nerranetwork.com/{cfg['podcast_image']}" if cfg.get("podcast_image") else "",
        # Sep 2026 review: narrative pages had no canonical (every other
        # generated page does) — social cards also carried a RELATIVE
        # og:image, which share previews reject.
        "canonical_url": "https://nerranetwork.com/" + cfg["show_page"].replace(".html", "-narrative.html"),
        "path_prefix": "",
        "is_russian": False,
        "t": {
            "nav_shows": "Shows", "nav_blog": "Blog", "all_blog_posts": "All Blog Posts",
            "show_blog_suffix": "Blog", "nav_start_here": "Start Here", "nav_listen": "How to Listen",
            "nav_about": "About", "nav_player": "Player", "nav_home": "Home",
            "footer_network_status": "Network Status",
        },
        "all_shows": _build_all_shows_list(),
    }
    html = template.render(**context)
    out_path = (Path(output_dir) if output_dir else ROOT) / cfg["show_page"].replace(
        ".html", "-narrative.html")
    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return out_path
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote narrative page: {out_path}")
    return out_path


def generate_spacex_dashboard(*, dry_run=False):
    """Render the SpaceX Launch Dashboard (spacex-dashboard.html).

    A standalone themed page with a live next-launch countdown, time
    since last launch, launch-cadence chart, SPCX price (only while share
    prices are licensed, ``engine.share_prices``), and the upcoming manifest. All data is read client-side from same-origin caches
    (``api/spacex_launches.json`` + ``api/spcx.json``) with a live
    Launch Library 2 fallback, so the page itself carries no data and
    regenerates cheaply on every site build.
    """
    cfg = NETWORK_SHOWS.get("spacex")
    if cfg is None:
        return None
    env = _get_jinja_env()
    template = env.get_template("spacex_dashboard.html.j2")
    context = {
        "path_prefix": "",
        "page_lang": "en",
        "show_name": "SpaceX Daily",
        "page_title": "SpaceX Launch Dashboard | Nerra Network",
        "meta_description": (
            "Live SpaceX launch dashboard — countdown to the next launch, time "
            "since the last one, launch cadence"
            + (", the upcoming manifest, and the SPCX market picture. "
               if _share_prices.prices_shown() else
               ", the fleet, Starship flights and the upcoming manifest. ")
            + "The companion to the SpaceX Daily podcast."
        ),
        "theme_color": cfg.get("brand_color", "#1A5CFF"),
        "brand_color": cfg.get("brand_color", "#1A5CFF"),
        "canonical_url": f"{GITHUB_RAW}/spacex-dashboard.html",
        "og_image": f"{GITHUB_RAW}/{_url_encode_image(cfg['podcast_image'])}",
        "rss_url": f"{cfg['rss_file']}",
        "recent_episodes": _dashboard_recent_episodes("spacex"),
        "t": _NAV_T,
        "all_shows": _build_all_shows_list(),
    }
    html = template.render(**context)
    out_path = ROOT / "spacex-dashboard.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(html):,} bytes)")
        return out_path
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path} ({len(html):,} bytes)")
    return out_path


def generate_tesla_dashboard(*, dry_run=False):
    """Render the Tesla data dashboard (tesla-dashboard.html).

    Live TSLA market data + a 1-year price chart are read client-side from
    ``api/tesla_dashboard.json`` while share prices are licensed
    (``engine.share_prices``; off since Dec 25 2026); the curated operating metrics
    (deliveries, energy storage, milestones) are baked in from
    ``site/data/tesla_metrics.json`` at generation time, so the page is
    cheap to regenerate and grows as the operator appends new years.
    """
    cfg = NETWORK_SHOWS.get("tesla")
    if cfg is None:
        return None
    metrics = {}
    try:
        import json as _json
        mp = ROOT / "site" / "data" / "tesla_metrics.json"
        if mp.exists():
            metrics = _json.loads(mp.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"Warning: could not load tesla_metrics.json: {exc}")
    env = _get_jinja_env()
    template = env.get_template("tesla_dashboard.html.j2")
    context = {
        "path_prefix": "",
        "page_lang": "en",
        "show_name": "Tesla Shorts Time",
        "page_title": ("Tesla Dashboard — TSLA, Deliveries & Energy | Nerra Network"
                       if _share_prices.prices_shown() else
                       "Tesla Dashboard — Deliveries, Production & Energy | Nerra Network"),
        "meta_description": (
            "Live Tesla dashboard — TSLA price and 1-year chart, market cap and "
            "52-week range, plus annual vehicle deliveries and energy-storage "
            "deployments. The data companion to the Tesla Shorts Time podcast."
            if _share_prices.prices_shown() else
            "Tesla by the numbers — quarterly production and deliveries, "
            "energy-storage deployments, Supercharger growth and the milestones "
            "so far. The data companion to the Tesla Shorts Time podcast."
        ),
        "theme_color": cfg.get("brand_color", "#E31937"),
        "brand_color": cfg.get("brand_color", "#E31937"),
        "canonical_url": f"{GITHUB_RAW}/tesla-dashboard.html",
        "og_image": f"{GITHUB_RAW}/{_url_encode_image(cfg['podcast_image'])}",
        "rss_url": f"{cfg['rss_file']}",
        "deliveries_annual": metrics.get("deliveries_annual", []),
        "deliveries_quarterly": metrics.get("deliveries_quarterly", []),
        "energy_storage_annual_gwh": metrics.get("energy_storage_annual_gwh", []),
        "supercharger_connectors_annual": metrics.get("supercharger_connectors_annual", []),
        "highlights": metrics.get("highlights", []),
        # Shown beside every curated block: the page reads "Live" and the
        # operating metrics are only as current as this date.
        "metrics_updated_at": metrics.get("updated_at"),
        # The scoreboard and the home page read the same function
        # (engine.public_dashboards), so the two can never disagree.
        "latest_quarter": _public_dashboards.tesla_latest_quarter(metrics),
        "recent_episodes": _dashboard_recent_episodes("tesla"),
        "t": _NAV_T,
        "all_shows": _build_all_shows_list(),
    }
    html = template.render(**context)
    out_path = ROOT / "tesla-dashboard.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(html):,} bytes)")
        return out_path
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path} ({len(html):,} bytes)")
    return out_path


def _dashboard_recent_episodes(slug: str, limit: int = 3) -> list:
    """Newest-first episode cards for a show's data dashboard (Nov 11 2026):
    the numbers page links back to what the show said about them. Read from
    the committed summaries JSON; an episode without its article is left out."""
    cfg = NETWORK_SHOWS.get(slug) or {}
    path = ROOT / (cfg.get("json_path") or "")
    if not cfg.get("json_path") or not path.exists():
        return []
    try:
        import json as _json
        data = _json.loads(path.read_text(encoding="utf-8"))
        items = data.get("summaries", data) if isinstance(data, dict) else data
    except Exception as exc:  # noqa: BLE001 — a link row is never worth a build
        print(f"Warning: could not load {slug} summaries: {exc}")
        return []
    rows = [i for i in (items or []) if isinstance(i, dict)]
    rows.sort(key=lambda i: (str(i.get("date") or ""), int(i.get("episode_num") or i.get("episode") or 0)),
              reverse=True)
    out = []
    for item in rows:
        ep = item.get("episode_num") or item.get("episode") or 0
        url = _blog_url_for_episode(slug, episode_num=ep)
        title = (item.get("hook") or item.get("title") or "").strip()
        if not title:
            m = re.search(r"^>\s*\*\*(.+?)\*\*", item.get("content") or "", re.M)
            title = m.group(1).strip() if m else ""
        if not url or not title:
            continue
        out.append({"episode_num": ep, "date": str(item.get("date") or "")[:10],
                    "title": title, "url": url})
        if len(out) >= limit:
            break
    return out


def _offshore_north_recent_episodes(limit: int = 6) -> list:
    """Newest-first episode cards for the Offshore North dashboard, read
    from the committed summaries JSON (the same file the show page uses)."""
    cfg = NETWORK_SHOWS.get("offshore_north") or {}
    path = ROOT / cfg.get("json_path", "digests/offshore_north/summaries_offshore_north.json")
    try:
        import json as _json
        data = _json.loads(path.read_text(encoding="utf-8"))
        items = data.get("summaries", data) if isinstance(data, dict) else data
    except Exception as exc:  # noqa: BLE001
        print(f"Warning: could not load Offshore North summaries: {exc}")
        return []
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        ep = item.get("episode_num") or item.get("episode") or 0
        title = (item.get("title") or item.get("hook") or "").strip()
        if not title:
            content = item.get("content") or ""
            m = re.search(r"^>\s*\*\*(.+?)\*\*", content, re.M)
            title = m.group(1).strip() if m else f"Episode {ep}"
        out.append({
            "episode_num": ep,
            "date": item.get("date", ""),
            "title": title,
            "url": f"blog/offshore_north/ep{int(ep):03d}.html" if ep else "",
        })
    out.sort(key=lambda e: (e.get("date") or "", e.get("episode_num") or 0), reverse=True)
    return out[:limit]


def _offshore_north_plain_sailing() -> list:
    """Every Plain Sailing segment the show has aired, newest first, from
    the committed digests: a word-safe title from the segment's first
    sentence (``engine.titles.PLAIN_SAILING_TITLE_MAX``), a two-sentence
    teaser, the episode page, and the audio URL with a ``#t=`` media
    fragment at the chapter's start so a browser opens the MP3 at the
    segment (the chapters JSON is the same one podcast apps read)."""
    import json as _json
    from engine.titles import PLAIN_SAILING_TITLE_MAX, clip_words

    ddir = ROOT / "digests" / "offshore_north"
    cfg = NETWORK_SHOWS.get("offshore_north") or {}
    audio_by_ep = {}
    try:
        data = _json.loads((ROOT / cfg.get("json_path", "digests/offshore_north/summaries_offshore_north.json")).read_text(encoding="utf-8"))
        for item in (data.get("summaries", data) if isinstance(data, dict) else data) or []:
            if isinstance(item, dict) and item.get("episode_num"):
                audio_by_ep[int(item["episode_num"])] = item.get("audio_url", "")
    except Exception as exc:  # noqa: BLE001
        print(f"Warning: could not read Offshore North summaries for the glossary: {exc}")
    out = []
    for md in sorted(ddir.glob("Offshore_North_Ep*_*.md")):
        m = re.match(r"Offshore_North_Ep(\d+)_(\d{8})\.md$", md.name)
        if not m:
            continue
        ep, ymd = int(m.group(1)), m.group(2)
        try:
            text = md.read_text(encoding="utf-8")
        except Exception:  # noqa: BLE001
            continue
        sec = re.search(r"^#{2,3}\s*Plain Sailing\s*$\n(.*?)(?=^#{2,3}\s|\Z)", text, re.M | re.S)
        if not sec:
            continue
        body = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", sec.group(1))
        body = re.sub(r"\*\*(.+?)\*\*", r"\1", body)
        body = re.sub(r"(?im)^\s*source:.*$", "", body)
        body = re.sub(r"\s+", " ", body).strip()
        if not body:
            continue
        sents = re.split(r"(?<=[.!?])\s+", body)
        title = clip_words(sents[0], PLAIN_SAILING_TITLE_MAX)
        teaser = " ".join(sents[:2])
        at = ""
        try:
            ch = _json.loads((ddir / f"chapters_ep{ep:03d}.json").read_text(encoding="utf-8"))
            for c in ch.get("chapters", []):
                if c.get("title") == "Plain Sailing":
                    secs = int(float(c.get("startTime", 0)))
                    at = f"{secs // 60}:{secs % 60:02d}"
                    break
        except Exception:  # noqa: BLE001
            at = ""
        audio = audio_by_ep.get(ep, "")
        if audio and at:
            audio = f"{audio}#t={int(at.split(':')[0]) * 60 + int(at.split(':')[1])}"
        out.append({
            "episode_num": ep,
            "date": f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}",
            "title": title,
            "teaser": teaser,
            "text": body.lower(),
            "at": at,
            "url": f"blog/offshore_north/ep{ep:03d}.html",
            "audio_url": audio,
        })
    out.sort(key=lambda e: e["episode_num"], reverse=True)
    return out


def generate_offshore_north_glossary(*, dry_run=False):
    """Render offshore-north-glossary.html — the Plain Sailing companion
    (Sep 19 2026): the hand-written glossary in
    ``site/data/offshore_north_glossary.json`` (terms grouped by theme,
    each ending on the sentence a listener could repeat) plus the archive
    of every Plain Sailing segment the show has aired, with a link that
    opens the audio at the segment. "Heard on" links are derived by
    matching each term's keywords against the aired segments — data-side,
    never written by hand.
    """
    cfg = NETWORK_SHOWS.get("offshore_north")
    if cfg is None:
        return None
    import json as _json
    glossary = {}
    try:
        gp = ROOT / "site" / "data" / "offshore_north_glossary.json"
        if gp.exists():
            glossary = _json.loads(gp.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"Warning: could not load offshore_north_glossary.json: {exc}")
    aired = _offshore_north_plain_sailing()
    term_count = 0
    for grp in glossary.get("groups", []):
        for t in grp.get("terms", []):
            term_count += 1
            keys = [k.lower() for k in (t.get("keywords") or []) if k]
            heard = []
            for ps in aired:
                if any(re.search(r"\b" + re.escape(k) + r"\b", ps["text"]) for k in keys):
                    heard.append({"episode_num": ps["episode_num"], "url": ps["url"], "at": ps["at"], "title": ps["title"]})
            t["heard"] = heard[:3]
    env = _get_jinja_env()
    template = env.get_template("offshore_north_glossary.html.j2")
    context = {
        "path_prefix": "",
        "page_lang": "en",
        "show_name": "Offshore North",
        "page_title": "Plain Sailing — the Offshore North glossary of ocean racing | Nerra Network",
        "meta_description": (
            "Ocean racing explained for people who have never touched a rope: what an "
            "IMOCA is, how foils and canting keels work, weather routing, the Southern "
            "Ocean, the Vendée Globe and Route du Rhum, and the money behind the sport — "
            f"{term_count} plain-language entries plus every Plain Sailing explainer the "
            "Offshore North podcast has aired."
        ),
        "theme_color": cfg.get("brand_color", "#0B3C5D"),
        "brand_color": cfg.get("brand_color", "#0B3C5D"),
        "canonical_url": f"{GITHUB_RAW}/offshore-north-glossary.html",
        "og_image": f"{GITHUB_RAW}/{_url_encode_image(cfg['podcast_image'])}",
        "rss_url": f"{cfg['rss_file']}",
        "show_page": cfg.get("show_page", "offshore-north.html"),
        "g": glossary,
        "term_count": term_count,
        "plain_sailing": [{k: v for k, v in ps.items() if k != "text"} for ps in aired],
        "t": _NAV_T,
        "all_shows": _build_all_shows_list(),
    }
    html = template.render(**context)
    out_path = ROOT / "offshore-north-glossary.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(html):,} bytes)")
        return out_path
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path} ({len(html):,} bytes)")
    return out_path


def _next_start_line(countdowns, now=None):
    """The race the "Next start line" cards count to: the nearest start still
    ahead, else the last one on record ({} when there is none).

    One entry used to be marked by hand, so both pages went on counting to the
    Route du Rhum for two months after it started on 1 November 2026. A start
    with no published time (``date_only``) stays next until its day is over."""
    from datetime import datetime, timedelta, timezone

    now = now or datetime.now(timezone.utc)
    starts = []
    for c in countdowns or []:
        if not c.get("start_line"):
            continue
        try:
            when = datetime.fromisoformat(c["when"])
        except (KeyError, TypeError, ValueError):
            continue
        starts.append((when + timedelta(days=1) if c.get("date_only") else when, c))
    starts.sort(key=lambda x: x[0])
    ahead = [c for until, c in starts if until > now]
    return ahead[0] if ahead else (starts[-1][1] if starts else {})


def _offshore_north_campaign_strip():
    """Next start line + last dated fix for the show page hero, from the
    curated record (None when the record is missing — the page renders
    without the strip)."""
    try:
        import json as _json
        d = _json.loads((ROOT / "site" / "data" / "offshore_north_dashboard.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    primary = _next_start_line(d.get("countdowns", []))
    log = [p for p in d.get("position_log", []) if p.get("date")]
    if not primary or not log:
        return None
    last = max(log, key=lambda p: p["date"])
    return {
        "label": primary.get("label", ""),
        "when": primary.get("when", ""),
        "fix_date": last["date"],
        "fix_text": last.get("text", ""),
    }


def generate_offshore_north_dashboard(*, dry_run=False):
    """Render the Offshore North campaign dashboard (offshore-north-dashboard.html).

    The companion page to the podcast for people following Canada Ocean
    Racing's road to the Route du Rhum and the 2028 Vendée Globe: live
    countdowns, the boat's last known position with its date and source,
    the team's own tracker, the season calendar, recent results, the
    Route du Rhum IMOCA entry list, the qualification ledger, the Canadian
    lineage, and every source and social channel the show itself reads.
    Curated facts are baked in from ``site/data/offshore_north_dashboard.json``
    (operator-maintained, dated, sourced); the live half — latest campaign
    posts with excerpts, latest offshore headlines, the newest dated
    position fix — is read client-side from ``api/offshore_north_dashboard.json``
    (``scripts/fetch_offshore_north_dashboard.py``, nightly + after each
    Offshore North run), so the page regenerates cheaply and never hits an
    upstream per visitor. Sep 14 2026 review.
    """
    cfg = NETWORK_SHOWS.get("offshore_north")
    if cfg is None:
        return None
    curated = {}
    try:
        import json as _json
        dp = ROOT / "site" / "data" / "offshore_north_dashboard.json"
        if dp.exists():
            curated = _json.loads(dp.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"Warning: could not load offshore_north_dashboard.json: {exc}")
    env = _get_jinja_env()
    template = env.get_template("offshore_north_dashboard.html.j2")
    context = {
        "path_prefix": "",
        "page_lang": "en",
        "show_name": "Offshore North",
        "page_title": "Offshore North Dashboard — Canada Ocean Racing, EMIRA IV & the road to the Vendée Globe | Nerra Network",
        "meta_description": (
            "Follow Canada Ocean Racing's road to the Route du Rhum and the 2028 "
            "Vendée Globe: countdowns, EMIRA IV's last known position and tracker, "
            "the IMOCA season calendar, recent results, the Route du Rhum entry "
            "list, and every source and social channel worth following. The "
            "companion dashboard to the Offshore North podcast."
        ),
        "theme_color": cfg.get("brand_color", "#0B3C5D"),
        "brand_color": cfg.get("brand_color", "#0B3C5D"),
        "canonical_url": f"{GITHUB_RAW}/offshore-north-dashboard.html",
        "og_image": f"{GITHUB_RAW}/{_url_encode_image(cfg['podcast_image'])}",
        "rss_url": f"{cfg['rss_file']}",
        "show_page": cfg.get("show_page", "offshore-north.html"),
        "d": curated,
        "next_start": _next_start_line(curated.get("countdowns", [])),
        "recent_episodes": _offshore_north_recent_episodes(),
        "t": _NAV_T,
        "all_shows": _build_all_shows_list(),
    }
    html = template.render(**context)
    out_path = ROOT / "offshore-north-dashboard.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(html):,} bytes)")
        return out_path
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path} ({len(html):,} bytes)")
    return out_path


def generate_all_narrative_pages(*, dry_run=False):
    """Generate narrative pages for every memory-configured show (except Tesla,
    which has its own dedicated generator)."""
    from engine import show_memory
    for slug in show_memory.SHOW_MEMORY_CONFIGS:
        generate_narrative_page(slug, dry_run=dry_run)


def _interview_episode_cards(slug, cfg):
    """Guest cards for an interview show's archive rail; [] for the rest.

    The audio URL is routed through the same OP3 prefix the blog player uses,
    so a play started from the show page is counted like one started from a
    podcast app. Never let measurement break the page.

    The article URL is re-resolved HERE because engine.interviews cannot know
    about redirect stubs — it builds ``blog/<slug>/epNNN.html`` from the
    episode number, and Age of AI Ep001 IS a file at that path and IS a stub,
    which is the distinction _blog_url_for_episode exists to make. The rail
    linked it twice per page.
    """
    from engine.interviews import interview_episode_cards

    cards = interview_episode_cards(
        slug,
        ROOT / cfg.get("json_path", ""),
        ROOT / "digests" / _SHOW_DIRS.get(slug, slug),
        rss_path=ROOT / cfg["rss_file"] if cfg.get("rss_file") else None,
    )
    if not cards:
        return []
    for card in cards:
        card["post_url"] = _blog_url_for_episode(
            slug, episode_num=card.get("episode"))
    try:
        from engine.blog import _measured_audio_url
        for card in cards:
            card["audio_url"] = _measured_audio_url(card["audio_url"])
    except Exception:  # pragma: no cover - measurement is never fatal
        pass
    return cards


def _first_run_note(cfg, today=None):
    """"First scheduled episode: <weekday, Month D, YYYY>" while the
    registry's ``first_run`` date is still ahead; "" otherwise. The date is
    the one the run-show gate and the scheduler Worker honour, so the page
    can never promise a day the pipeline will not deliver."""
    import datetime as _dt
    raw = cfg.get("first_run")
    if not raw:
        return ""
    try:
        first = _dt.date.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return ""
    today = today or _dt.date.today()
    if first <= today:
        return ""
    return f"First scheduled episode: {first.strftime('%A, %B')} {first.day}, {first.year}"


# Dec 8 2026: the show page fetched the whole summaries file to draw 13
# cards (423 KB on Tesla: every record's full digest and every translation).
# The page now carries the records it draws, cut to what its script reads.
SHOW_PAGE_EPISODE_RECORDS = 13
_EPISODE_CONTENT_KEEP = 1200  # characters from the hook on; the preview is 200


def _show_page_episode_payload(json_path: str) -> list:
    """The newest records the show page's script renders, slimmed.

    Same records, same order rules as the script (newest by date, then
    episode number); only the fields it reads, and the digest text cut
    after the hook line it previews from. Empty when the file is missing
    or unreadable: the script then fetches the full file as before.
    """
    if not json_path:
        return []
    try:
        data = json.loads((ROOT / json_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    from engine.summaries_ssr import _records

    recs = [r for r in _records(data) if isinstance(r, dict)]

    def _num(r):
        try:
            return int(r.get("episode_num", r.get("episode")) or 0)
        except (TypeError, ValueError):
            return 0

    recs.sort(key=lambda r: (str(r.get("date") or ""), _num(r)), reverse=True)
    out = []
    for r in recs[:SHOW_PAGE_EPISODE_RECORDS]:
        slim = {k: r[k] for k in ("date", "episode_num", "episode",
                                  "episode_title", "title", "audio_url")
                if k in r}
        for key in ("content", "summary"):
            text = r.get(key)
            if isinstance(text, str) and text:
                text = _share_prices.strip_quote_displays(text)
                hook = re.search(r"(?m)^>\s*\S", text)
                start = hook.start() if hook else 0
                slim[key] = text[:start + _EPISODE_CONTENT_KEEP]
        tr = r.get("translations")
        if isinstance(tr, dict) and tr:
            slim["translations"] = {
                code: {k: t[k] for k in ("audio_url", "title", "description")
                       if k in t}
                for code, t in tr.items() if isinstance(t, dict)
            }
        out.append(slim)
    return out


def generate_show_page(slug, *, dry_run=False, output_dir=None):
    """Render and write a show page for a single show.

    *output_dir* redirects the write, so a guard can render the CURRENT
    template into ``tmp_path`` instead of reading a committed page — the
    committed HTML is refreshed by the pipeline, not from a working tree, so
    on any checkout it still carries the previous chrome and a test that
    reads it is testing yesterday.

    A show can declare ``show_page_template`` in its registry entry
    (``shows/network_meta.yaml`` or the hardcoded dict) to swap the shared
    template for a bespoke one — same context, different presentation.
    The DP Pod's club-styled page (``show_page_dp_pod.html.j2``) is the
    first user.
    """
    cfg = NETWORK_SHOWS[slug]
    env = _get_jinja_env()
    template = env.get_template(cfg.get("show_page_template", "show_page.html.j2"))

    podcast_image_url = cfg["podcast_image"]

    # Build related show info for cross-promotion
    related_show_data = None
    related_slug = cfg.get("related_show")
    if related_slug and related_slug in NETWORK_SHOWS:
        rel = NETWORK_SHOWS[related_slug]
        related_show_data = {
            "name": rel["name"],
            "slug": rel["slug"],
            "show_page": rel["show_page"],
            "podcast_image": rel["podcast_image"],
            "tagline": rel["tagline"],
            "reason": cfg.get("related_reason", ""),
        }

    prefix = _path_prefix(cfg["show_page"])

    # Collect latest blog post metadata for the show page
    latest_blog_posts = []
    try:
        from engine.blog import extract_blog_metadata
        digest_dir = ROOT / "digests" / _SHOW_DIRS.get(slug, slug)
        if digest_dir.exists():
            seen_eps: dict[int, dict] = {}
            for md_file in sorted(digest_dir.glob("*.md")):
                md_text = md_file.read_text(encoding="utf-8")
                meta = extract_blog_metadata(md_text, slug, md_file.name, file_path=md_file)
                ep = meta["episode_num"]
                if ep in seen_eps:
                    if md_file.name > seen_eps[ep]["filename"]:
                        seen_eps[ep] = meta
                else:
                    seen_eps[ep] = meta
            all_posts = sorted(seen_eps.values(),
                               key=lambda m: m.get("episode_num", 0),
                               reverse=True)
            latest_blog_posts = all_posts[:3]
            # Resolve each post's URL the one way that knows a redirect stub
            # is not an article. The rail used to build "blog/<slug>/epNNN"
            # in the template, which is the assumption the stubs broke.
            for _post in latest_blog_posts:
                _post["post_url"] = _blog_url_for_episode(
                    slug, episode_num=_post.get("episode_num"))
            latest_blog_posts = [p for p in latest_blog_posts
                                 if p.get("post_url")]
    except Exception as e:
        print(f"Warning: could not collect blog posts for show page: {e}")

    # Collect latest episodes from RSS for static rendering
    static_episodes = []
    try:
        import xml.etree.ElementTree as ET
        from email.utils import parsedate_to_datetime
        rss_path = ROOT / cfg["rss_file"]
        if rss_path.exists():
            tree = ET.parse(rss_path)
            root_el = tree.getroot()
            items = root_el.findall(".//item")
            for it in items:
                title = it.findtext("title", "Episode")
                pub_date_str = it.findtext("pubDate", "")
                enclosure = it.find("enclosure")
                audio_url = enclosure.get("url", "") if enclosure is not None else ""
                pub_date = None
                if pub_date_str:
                    try:
                        pub_date = parsedate_to_datetime(pub_date_str)
                    except Exception:
                        pass
                static_episodes.append({
                    "title": title,
                    "pub_date": pub_date,
                    "pub_date_str": pub_date_str,
                    "date_display": pub_date.strftime("%a, %b %d, %Y") if pub_date else "",
                    "audio_url": audio_url,
                })
            # Sort newest first
            static_episodes.sort(
                key=lambda e: e["pub_date"] or __import__("datetime").datetime.min.replace(
                    tzinfo=__import__("datetime").timezone.utc),
                reverse=True,
            )
            static_episodes = static_episodes[:12]
    except Exception as e:
        print(f"Warning: could not collect episodes from RSS for {slug}: {e}")

    # The combined latest-episode card. Built from the same summaries JSON the
    # page's own script fetches, so the script's render is an update to this
    # rather than a different card replacing a "Loading..." placeholder.
    #
    # The article link is resolved HERE and nowhere else: _blog_url_for_episode
    # knows that a redirect stub is a file at an epNNN.html path and not an
    # article, which is exactly the distinction a client-side f-string cannot
    # make. An episode with no post gets no link, not a link to a 404.
    latest_episode = None
    # episode number -> its article URL, for EVERY episode the page can show.
    # The archive cards are built by the page's script, which cannot tell an
    # article from a redirect stub (a stub IS a file at blog/<slug>/epNNN.html),
    # so the resolution happens here and the script only looks up what it is
    # given. An episode with no article simply has no entry, and its card
    # renders without the link rather than with a broken one.
    episode_post_urls: dict[str, str] = {}
    try:
        from engine.summaries_ssr import SSR_CARD_LIMIT, summary_cards

        _cards = summary_cards(
            ROOT / cfg.get("json_path", ""), cfg["slug"],
            limit=max(SSR_CARD_LIMIT, 40))
        if _cards:
            latest_episode = dict(_cards[0])
            # The summaries JSON stores the bare R2 URL; the feeds carry it
            # through OP3. The page's main player is the most-played surface
            # on the site, so it counts too (Oct 2026 review).
            _lat_url = latest_episode.get("audio_url") or ""
            if _lat_url.startswith("https://audio.nerranetwork.com/"):
                from engine.publisher import apply_op3_prefix as _op3
                latest_episode["audio_url"] = _op3(_lat_url)
            latest_episode["blog_url"] = _blog_url_for_episode(
                cfg["slug"], episode_num=latest_episode.get("episode_num"))
        for _card in _cards:
            _num = _card.get("episode_num")
            if not isinstance(_num, int):
                continue
            _url = _blog_url_for_episode(cfg["slug"], episode_num=_num)
            if _url:
                episode_post_urls[str(_num)] = _url
    except Exception as e:  # pragma: no cover - a card is never worth a build
        print(f"Warning: could not build latest-episode card for {slug}: {e}")

    # Quick-win dynamic metadata (May 2026 review): inject freshest episode title/hook
    # into page_title and meta description so social cards + search snippets reflect
    # the current episode instead of static NETWORK_SHOWS text. RSS parse already
    # happens above for the episodes rail; we just reuse the first item.
    latest_episode_title = None
    if static_episodes:
        latest_episode_title = static_episodes[0].get("title")
        if latest_episode_title:
            # Keep original meta but lead with the fresh episode for better CTR/SEO
            # Page title becomes "Show — Latest Hook Snippet | Nerra Network" (safe length)
            hook_snippet = latest_episode_title.split(":", 1)[-1].strip() if ":" in latest_episode_title else latest_episode_title
            # Titles rule (CLAUDE.md top rule): every truncation goes through
            # engine/titles.py. The old raw slice cut mid-word on published
            # <title>s ("…configuration na…" on spacex.html, 2026-07-31).
            hook_snippet = _titles.clip_words(hook_snippet, _titles.WEB_TITLE_LEAD_MAX)
            page_title = f"{cfg['name']} — {hook_snippet} | Nerra Network"

    # Modern Investing: pull the mock-trade performance block from
    # api/dashboard.json if it's already been generated this run (normal
    # CI flow), or compute it on the fly as a fallback (dev / dry-run).
    performance_data = None
    if slug == "modern_investing":
        performance_data = _load_mit_performance_data()

    # The DP Pod: extract recent "The Lever" actions from committed digests
    # so the club page can render a live action board ("pull a lever, write
    # in"). Empty list pre-launch — the template renders a founding-era
    # empty state.
    dp_levers = []
    dp_mindsets = []
    dp_dispatches = []
    if slug == "dp_pod":
        dp_levers = _collect_dp_levers()
        # Mindset Shelf: recent Think Positive principles members can revisit
        # and practice between episodes.
        dp_mindsets = _collect_dp_mindsets()
        # Dispatch Wall: operator-curated REAL listener dispatches (club
        # charter — never fabricated, never generated).
        dp_dispatches = _collect_dp_dispatches()

    is_russian = _show_lang.is_russian(slug)

    yt_meta = _read_show_youtube(slug)
    # Phase 2 gallery: enable the embedded per-show gallery section
    # only on shows that *also* use Grok Imagine for their YouTube
    # slideshow. The Phase 1 gallery uploader is wired exclusively
    # into the Grok Imagine code path in run_show.py; Pexels-sourced
    # slideshows are stock photography and don't land in the gallery
    # bucket — embedding the section on those pages would render an
    # empty state forever. Switching a show from `image_provider:
    # pexels` to `grok` (or `hybrid`) in its YAML opts it in.
    image_provider = _read_show_image_provider(slug)
    # Oct 7 2026: and only when the slim index the embed loads holds an
    # image. Age of AI passed the YAML test with no slice at all, and its
    # page fetched the whole 22 MB manifest to say "no images yet".
    gallery_enabled = (
        bool(yt_meta.get("youtube_enabled"))
        and image_provider in ("grok", "hybrid")
        and _gallery_index_has_images(slug)
    )

    # Quick-win (May 2026 review): dynamic metadata from the RSS we already
    # parsed for the episodes rail. Makes <title>, meta description, and OG
    # cards reflect the current episode hook instead of static NETWORK_SHOWS text.
    # Oct 16 2026: approved SEO pages keep the exact title + meta — the daily
    # hook was rewriting every show <title> mid-word for social/search and
    # fighting the GSC CTR copy. Other shows keep the dynamic hook.
    latest_episode_title = static_episodes[0]["title"] if static_episodes else None
    _seo = SEO_PAGE_COPY.get(cfg.get("show_page", ""))
    if _seo:
        page_title, meta_description = _seo
    else:
        page_title = f"{cfg['name']} | Nerra Network"
        meta_description = cfg.get("meta_description", "")
        if latest_episode_title:
            hook_snippet = latest_episode_title.split(":", 1)[-1].strip() if ":" in latest_episode_title else latest_episode_title
            # Titles rule: clip through engine/titles.py, never a raw slice (the
            # two slice sites here even disagreed with each other, 67 vs 65).
            hook_snippet = _titles.clip_words(hook_snippet, _titles.WEB_TITLE_LEAD_MAX)
            page_title = f"{cfg['name']} — {hook_snippet} | Nerra Network"
            meta_description = f"Latest: {latest_episode_title}. {cfg.get('meta_description', '')}".strip()
            # Dec 8 2026: with the latest title in front the snippet ran to
            # 223-231 characters (both Russian shows) and Google cut it
            # mid-word. Too long, the show's own description stands alone.
            if not _titles.fits(meta_description, _titles.META_DESCRIPTION_MAX):
                meta_description = _titles.fit_description(cfg.get("meta_description", ""))

    # Phase 3: link to the show's public narrative tracker page when it has one
    # (Tesla has a dedicated page; other shows use the generic generator).
    from engine import show_memory as _sm
    if slug == "tesla":
        narrative_page_url = "tesla-narrative.html"
    elif _sm.get_config(slug) is not None:
        narrative_page_url = cfg["show_page"].replace(".html", "-narrative.html")
    else:
        narrative_page_url = ""
    # Being REGISTERED for memory is not the same as having a tracker page:
    # generate_narrative_page no-ops until the show has a committed tracker
    # JSON, so a show registered before its first episode (Nerra Voices) linked
    # a Story Tracker that 404s.
    if narrative_page_url and not (ROOT / narrative_page_url).exists():
        narrative_page_url = ""

    # Live stock-price pill (Tesla + SpaceX). Each show's pipeline hook
    # writes a same-origin api/<ticker>.json the page JS reads first; the
    # live quote comes from the network's markets route (Nov 3 2026 — the
    # Yahoo-Finance CORS-proxy fallback is gone). SPCX joined when SpaceX
    # IPO'd June 2026.
    stock_widget = _STOCK_WIDGETS.get(slug) if _share_prices.prices_shown() else None
    if stock_widget:
        from engine.newsroom import LIVE_MARKETS_API
        stock_widget = dict(stock_widget, markets_api=LIVE_MARKETS_API)

    # Offshore North (Sep 19 2026): the show page carries the campaign's
    # headline facts from the verified record (see generate_offshore_north_dashboard).
    campaign_strip = _offshore_north_campaign_strip() if slug == "offshore_north" else None

    # The show's public claims ledger (Oct 1 2026): every YAML show has one
    # (generate_claims_pages runs before the show pages in --all, and the
    # list is deterministic, so this is a registry check, not a file check).
    claims_page_url = f"claims/{slug}.html" if slug in claims_page_slugs() else ""

    context = {
        **cfg,
        "narrative_page_url": narrative_page_url,
        "claims_page_url": claims_page_url,
        "campaign_strip": campaign_strip,
        "path_prefix": prefix,
        "show_name": cfg["name"],
        "show_slug": cfg["slug"],
        "stock_widget": stock_widget,
        # Hero copy is the punchy registry blurb; the long about_text is
        # rendered ONCE, in the About section (Sep 2026 review: 12 of 12
        # show pages printed the same ~800-char paragraph twice).
        "show_description": cfg.get("description_long") or cfg.get("about_text") or cfg["description"],
        "summaries_page_url": cfg.get("summaries_page", ""),
        "page_title": page_title,
        "meta_description": meta_description,  # override the static one from **cfg
        "latest_episode_title": latest_episode_title,
        "podcast_image_url": podcast_image_url,
        "og_image": f"{GITHUB_RAW}/{_url_encode_image(cfg['podcast_image'])}",
        "show_color": cfg["brand_color"],
        "show_color_dark": cfg.get("brand_color_dark", cfg["brand_color"]),
        "canonical_url": f"{GITHUB_RAW}/{cfg['show_page']}",
        "schema_web_feed": f"{GITHUB_RAW}/{cfg['rss_file']}",
        "schema_image_url": f"{GITHUB_RAW}/{cfg['podcast_image'].lstrip('/')}",
        "rss_url": f"{prefix}{cfg['rss_file']}",
        "language_feeds": _collect_language_feeds(cfg["rss_file"], prefix, slug),
        # A show registered before its first episode has a feed NAME but no
        # feed FILE; linking it 404s (Nerra Voices).
        "has_feed": (ROOT / cfg["rss_file"]).exists(),
        # Oct 13 2026: a gated show (engine.access) says what it is and how
        # to hear it — a Nerra Personal membership.
        **_access_card_fields(cfg["slug"]),
        # Sep 23 2026 (launch-cohort PR C): a show whose first CRON run is
        # still ahead says so with the DATE, read from the registry's
        # ``first_run`` — never typed into a template or a description.
        "first_run_note": _first_run_note(cfg),
        # The Nerra Personal path, on the show whose promise Personal extends.
        # /nerra-daily.html is the site's #1 landing page and Personal is a
        # personalised Nerra Daily, yet the only route from one to the other was
        # the nav pill labelled "Join". Registry-gated so it never becomes a
        # banner on every show.
        "personal_upsell": bool(cfg.get("personal_upsell")),
        # Soft Personal interest (tips only — never a charge). SpaceX
        # Daily is the Soft Personal spoken surface; registry-gated so the
        # band does not become a network-wide banner.
        "soft_personal_cta": bool(cfg.get("soft_personal_cta")),
        # One-field Soft Personal hero form on the pages YouTube actually
        # lands on (Sep 2026 capture pass). Closed set — not every show.
        "soft_personal_hero": slug in SOFT_PERSONAL_HERO_SLUGS,
        # Nov 24 2026: the shows the email can carry (engine.nerra_daily_email
        # owns the set: public English sections), for the picker in Nerra
        # Daily's hero form. A gated or Russian show is never offered there.
        "email_pick_shows": _email_pick_shows() if slug == "nerra_daily" else [],
        # The strand this show belongs to ("mira" today). Drives the
        # "Hosted by Mira" band and the link to her hub, so the three shows
        # cross-reference each other instead of each being a dead end.
        "strand": cfg.get("strand", ""),
        "host": cfg.get("host", ""),
        "apply_page": cfg.get("apply_page", ""),
        # Members-only series this show teases (Oct 18 2026, engine.specials).
        "member_specials": specials_for_show(slug),
        # Interview shows (Sep 21 2026): the episode rail is a list of
        # GUESTS, not a list of RSS titles. On these shows the RSS title is
        # the digest's whole thesis sentence, so the generic rail gave a
        # visitor 200 characters of abstract prose per episode and no name
        # to recognise. Empty for every other show, which keeps its rail.
        "interview_episodes": _interview_episode_cards(slug, cfg),
        # Who made this and what he actually does on THIS show. Scoped by
        # engine.brand: the "reviews every episode before it publishes"
        # paragraph is only ever handed to a show that has that gate.
        "creator_name": _brand.NETWORK_CREATOR_NAME,
        "creator_credit": _brand.creator_credit(slug),
        "related_show": related_show_data,
        "blog_page": f"blog/{cfg['slug']}/index.html",
        "latest_blog_posts": latest_blog_posts,
        "latest_episode": latest_episode,
        # engine.show_lang owns a show's language; the "More from" grid
        # filters on it instead of a literal pair in the template.
        "ru_show_slugs": [k for k in NETWORK_SHOWS if _show_lang.is_russian(k)],
        "episode_post_urls": episode_post_urls,
        # The script re-renders the card on load and must cut the summary at
        # the same place the server did, or the card flickers into different
        # words. One owner for both numbers.
        "card_preview_chars": _summaries_ssr.CARD_PREVIEW_CHARS,
        "short_hook_chars": _summaries_ssr.SHORT_HOOK_CHARS,
        "static_episodes": static_episodes,
        "episode_payload": _show_page_episode_payload(cfg.get("json_path", "")),
        "dp_levers": dp_levers,
        "dp_mindsets": dp_mindsets,
        "dp_dispatches": dp_dispatches,
        "newsletter_tag": _newsletter_tag_for_slug(cfg["slug"], cfg["name"]),
        "all_shows": _build_all_shows_list(),
        "performance_data": performance_data,
        "page_lang": "ru" if is_russian else "en",
        "hreflang_self": f"ru-{cfg['slug']}" if is_russian else "en",
        "hreflang_alternates": _hreflang_for_show(slug, is_russian_show=is_russian),
        # Per-show embedded gallery (Phase 2).
        "gallery_enabled": gallery_enabled,
        "section_id": "gallery",
        "section_title": "Episode gallery",
        "section_intro": (
            f"AI-generated visuals from recent {cfg['name']} episodes. "
            "Click any image for a larger view; “Show prompt” "
            "reveals the text the image was generated from."
        ),
        "page_size": 24,
        "hide_controls": True,
        **yt_meta,
        # Apple links last: the derived-from-ID fallback must override
        # the ``apple_podcasts_url: None`` that **cfg splatted in above
        # for the six shows the registry never had a URL for.
        **_apple_links_for(cfg["slug"], cfg.get("apple_podcasts_url")),
        "spotify_url": _spotify_url_for(cfg["slug"], cfg.get("spotify_url")),
        "apple_badge_asset": _apple_badge_asset(),
    }

    html = template.render(**context)

    out_path = (Path(output_dir) / cfg["show_page"] if output_dir
                else ROOT / cfg["show_page"])
    # Two shows live under ru/, which exists in the repo but not in a
    # freshly-made tmp_path.
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(html):,} bytes)")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path} ({len(html):,} bytes)")
    return out_path


def generate_all_show_pages(*, dry_run=False):
    """Generate show pages for every show."""
    paths = []
    for slug in NETWORK_SHOWS:
        result = generate_show_page(slug, dry_run=dry_run)
        if result:
            paths.append(result)

    # Russian funnel landing pages (July 2026 pilot). Generated with the
    # show pages because their episode rail has the same daily cadence —
    # and because a landing page that goes stale is a landing page the
    # audience stops trusting.
    paths.extend(generate_all_ru_landing_pages(dry_run=dry_run))

    # Dedicated MIT Performance & Lessons page (best-in-class transparency)
    mit_result = generate_mit_performance_page(dry_run=dry_run)
    if mit_result:
        paths.append(mit_result)

    # Tesla Narrative Tracker page (recursive memory + transparency)
    if "tesla" in NETWORK_SHOWS:
        tesla_narrative = generate_tesla_narrative_page(dry_run=dry_run)
        if tesla_narrative:
            paths.append(tesla_narrative)

    # Phase 3: narrative pages for the other memory-enabled shows.
    from engine import show_memory
    for slug in show_memory.SHOW_MEMORY_CONFIGS:
        result = generate_narrative_page(slug, dry_run=dry_run)
        if result:
            paths.append(result)

    return paths


# ---------------------------------------------------------------------------
# Network landing page
# ---------------------------------------------------------------------------

def _load_popular_episodes():
    """The homepage's "Most Played This Week" list data. Empty when the OP3
    data is missing or stale."""
    # "Most played this week" rail — fed by the nightly OP3 stats fetch
    # (scripts/fetch_op3_stats.py). Renders nothing when the file is
    # missing/empty (OP3_API_TOKEN not configured yet) OR when the
    # companion op3_stats.json is older than POPULAR_EPISODES_MAX_AGE_DAYS
    # (stale rail misleads visitors when the token is unset).
    popular_episodes = []
    try:
        _popular_path = ROOT / "site" / "data" / "popular_episodes.json"
        _op3_path = ROOT / "api" / "op3_stats.json"
        _fresh = True
        if _op3_path.exists():
            try:
                _fetched = (json.loads(_op3_path.read_text(encoding="utf-8"))
                            or {}).get("fetched_at")
                if _fetched:
                    _fetched_dt = datetime.fromisoformat(
                        _fetched.replace("Z", "+00:00"))
                    if _fetched_dt.tzinfo is None:
                        _fetched_dt = _fetched_dt.replace(tzinfo=timezone.utc)
                    _age = datetime.now(timezone.utc) - _fetched_dt
                    if _age > timedelta(days=POPULAR_EPISODES_MAX_AGE_DAYS):
                        _fresh = False
                        print(
                            f"Warning: popular episodes rail hidden — "
                            f"OP3 stats are {_age.days}d old "
                            f"(>{POPULAR_EPISODES_MAX_AGE_DAYS}d)"
                        )
            except Exception as _age_exc:
                print(f"Warning: could not parse OP3 fetched_at: {_age_exc}")
        if _fresh and _popular_path.exists():
            popular_episodes = json.loads(
                _popular_path.read_text(encoding="utf-8")) or []
            for _ep in popular_episodes:
                if not _ep.get("blog_url"):
                    _ep["blog_url"] = _blog_url_for_episode(
                        _ep.get("show_slug") or "",
                        title=_ep.get("title") or "",
                    )
            # At most two per show: on 2026-09-03 the top six were ALL
            # SpaceX Daily, which made a 17-show network's "listener
            # favourites" rail look like a one-show network. Ranks are
            # re-numbered after the cut so the badges stay 1..6.
            _per_show: dict = {}
            _deduped = []
            for ep in popular_episodes:
                if not ep.get("audio_url"):
                    continue
                _slug = ep.get("show_slug") or ep.get("show_name") or ""
                if _per_show.get(_slug, 0) >= POPULAR_EPISODES_MAX_PER_SHOW:
                    continue
                _per_show[_slug] = _per_show.get(_slug, 0) + 1
                _deduped.append(ep)
                if len(_deduped) >= 6:
                    break
            for _i, ep in enumerate(_deduped, 1):
                ep["rank"] = _i
            popular_episodes = _deduped
    except Exception as e:
        print(f"Warning: could not load popular episodes: {e}")
    return popular_episodes


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
# Blog pages
# ---------------------------------------------------------------------------

# Mapping from show slug to digest directory name.  Only "tesla" differs
# (slug "tesla" → directory "tesla_shorts_time").  Used by all blog and
# sitemap functions.  Single source of truth — do NOT duplicate elsewhere.
_SHOW_DIRS = {
    "tesla": "tesla_shorts_time",
    "omni_view": "omni_view",
    "fascinating_frontiers": "fascinating_frontiers",
    "planetterrian": "planetterrian",
    "env_intel": "env_intel",
    "models_agents": "models_agents",
    "models_agents_beginners": "models_agents_beginners",
    "finansy_prosto": "finansy_prosto",
    "modern_investing": "modern_investing",
    "privet_russian": "privet_russian",
    "unintended_consequences": "unintended_consequences",
}


#: "You Might Also Like" reads the post's OWN week (Nov 3 2026): candidates
#: dated from this many days before the post ...
RELATED_WINDOW_BEFORE_DAYS = 7
#: ... to this many days after it (the morning's sibling episodes land on
#: the same date or the next one).
RELATED_WINDOW_AFTER_DAYS = 1
#: The newest candidates the picker samples from.
RELATED_SAMPLE_POOL = 12


def _contemporaneous(candidates, post_date):
    """The candidates a post dated *post_date* (ISO) may recommend: the
    other shows' posts of the same week, NEAREST the post's date first —
    its own day, then the day before it ahead of the day after (the day
    before already existed when the post was first rendered, so a weekday
    post with a dozen same-day siblings is never re-drawn by the next
    morning's episodes; a thin Saturday takes Friday's and Sunday's). A
    post with nothing in its window takes the nearest-dated posts BEFORE
    it (stable: a new episode is always newer than an old post), and the
    network's very first posts, which have nothing before them, take the
    nearest after. An undated candidate cannot be placed and is left out;
    an unparseable *post_date* keeps the undated behaviour."""
    from datetime import date, timedelta

    try:
        day = date.fromisoformat((post_date or "")[:10])
    except ValueError:
        return candidates
    dated = [p for p in candidates if len(p.get("date_iso") or "") >= 10]
    lo = (day - timedelta(days=RELATED_WINDOW_BEFORE_DAYS)).isoformat()
    hi = (day + timedelta(days=RELATED_WINDOW_AFTER_DAYS)).isoformat()
    window = [p for p in dated if lo <= p["date_iso"][:10] <= hi]
    if window:
        def nearness(p):
            try:
                delta = (date.fromisoformat(p["date_iso"][:10]) - day).days
            except ValueError:
                delta = RELATED_WINDOW_BEFORE_DAYS + 1
            return (abs(delta), delta)
        return sorted(window, key=nearness)
    before = [p for p in dated if p["date_iso"][:10] <= day.isoformat()]
    if before:
        return sorted(before, key=lambda p: p["date_iso"][:10],
                      reverse=True)[:RELATED_SAMPLE_POOL]
    return sorted(dated, key=lambda p: p["date_iso"][:10])[:RELATED_SAMPLE_POOL]


def _pick_cross_show_related(slug, cross_show_posts, *, want=3, seed="",
                             post_date=""):
    """Pick up to *want* cross-show posts for a blog post's rec section.

    The show's curated sibling (``NETWORK_SHOWS[slug]["related_show"]``)
    always takes the first slot when it has a recent post, so the
    on-brand recommendation is deterministic; remaining slots are
    sampled from the latest cross-show pool.

    *post_date* (the post's ISO date, Nov 3 2026) narrows the pool to the
    post's own week — ``RELATED_WINDOW_BEFORE_DAYS`` before it to
    ``RELATED_WINDOW_AFTER_DAYS`` after — so an October post recommends
    October's stories and, once its week has passed, never changes again.
    Before this the pool was the network's newest posts whatever the post's
    date, so every post in the network was rewritten every morning: 32,647
    ``blog/`` rewrites in the week to Nov 3, Tesla's plain show commit
    touching 258 old posts whose only change was these three cards. An
    empty *post_date* keeps the undated behaviour for callers without one.
    """
    if not cross_show_posts:
        return []
    import random
    import zlib
    # Seeded per POST, from its own filename stem — the CRC32-of-stem pattern
    # engine/video.py uses for Ken Burns moves. Unseeded, regenerating a show's
    # blog gave every one of its ~200 posts a fresh random draw, so a rebuild
    # that changed nothing still rewrote every file: a diff with no meaning,
    # and no way to prove a refactor was output-neutral. Seeding by slug alone
    # would make every post in a show recommend the identical three, so the
    # seed is the post, not the show.
    #
    # This makes a re-run with the SAME candidate pool byte-identical. With
    # *post_date* the candidate set is the post's own week, so the pool
    # gaining a newer episode changes nothing a post older than a day
    # recommends (Nov 3 2026).
    rng = random.Random(zlib.crc32(seed.encode("utf-8")) if seed else None)
    related = []
    candidates = [p for p in cross_show_posts if p.get("show_slug") != slug]
    if post_date:
        candidates = _contemporaneous(candidates, post_date)
    curated_slug = (NETWORK_SHOWS.get(slug) or {}).get("related_show")
    curated = next(
        (p for p in candidates if p.get("show_slug") == curated_slug),
        None,
    )
    if curated is not None:
        related.append(curated)
        candidates = [p for p in candidates if p is not curated]
    remaining = want - len(related)
    if len(candidates) <= remaining:
        related.extend(candidates[:remaining])
    else:
        related.extend(rng.sample(candidates[:RELATED_SAMPLE_POOL], remaining))
    return related


def _attach_translations(slug, cfg, metas):
    """Merge each episode's summaries record (audio URL + per-language
    translation tracks, June 2026 multilingual) into its blog metadata.

    The episode ``.md`` carries neither the audio URL nor the translations;
    they live in the show's ``summaries_<show>.json``. English stays canonical
    — episodes with no ``translations`` key render exactly as before. Used by
    both the blog-post and blog-index generators so language badges + the
    inline switcher appear consistently.
    """
    records_by_ep: dict[int, dict] = {}
    json_path = cfg.get("json_path")
    if json_path:
        try:
            from engine.summaries_io import load_summaries
            _, recs = load_summaries(ROOT / json_path)
            for r in recs:
                ep = r.get("episode_num")
                if isinstance(ep, int):
                    records_by_ep[ep] = r
        except FileNotFoundError:
            return
        except Exception as exc:  # noqa: BLE001 — never block HTML gen
            print(f"  Warning: could not load summaries for {slug}: {exc}")
            return
    for meta in metas:
        rec = records_by_ep.get(meta.get("episode_num"))
        if not rec:
            continue
        if not meta.get("audio_url"):
            meta["audio_url"] = rec.get("audio_url", "")
        tr = rec.get("translations")
        if isinstance(tr, dict) and tr:
            meta["translations"] = tr


def _plain_text_to_paragraphs(text: str) -> str:
    """Render a plain translated script (blank-line-separated prose) to safe
    HTML paragraphs for embedding as a blog body. No markdown — the translated
    audio script is plain spoken prose."""
    import html as _html
    import re

    blocks = [b.strip() for b in re.split(r"\n\s*\n", text or "") if b.strip()]
    out = []
    for b in blocks:
        # Preserve single newlines within a block as <br> (spoken-line breaks).
        esc = _html.escape(b).replace("\n", "<br>")
        out.append(f"<p>{esc}</p>")
    return "\n".join(out)


def _translated_bodies_for_episode(digest_dir, meta) -> dict:
    """Read each language's saved translated script (``*.<lang>.txt`` next to
    the audio) and render it to HTML paragraphs. Empty when none exist."""
    bodies: dict = {}
    for code, track in (meta.get("translations") or {}).items():
        script_file = (track or {}).get("script_file")
        if not script_file:
            continue
        p = digest_dir / script_file
        if p.exists():
            try:
                bodies[code] = _plain_text_to_paragraphs(p.read_text(encoding="utf-8"))
            except OSError:
                continue
    return bodies


def _recover_translations_from_page(page_path, digest_dir, md_stem) -> dict:
    """The language tracks an episode's committed post already lists.

    Dec 8 2026: ``summaries_<show>.json`` and the language feeds keep only
    the newest 30 episodes, so ``_attach_translations`` finds nothing for an
    older one, and a full rebuild silently dropped its French and Russian
    players and translated text (Tesla Ep649: 3 language pills -> 1). The
    post written while the record was live carries every track in its
    ``nn-i18n-tracks`` block; that block is the archive. The translated
    script beside the digest (``<stem>.<lang>.txt``) supplies the body.
    Empty when the page has no block, or anything in it fails to parse.
    """
    import json as _json
    import re as _re

    try:
        text = Path(page_path).read_text(encoding="utf-8")
    except OSError:
        return {}
    m = _re.search(
        r'<script type="application/json" id="nn-i18n-tracks">\s*(\{.*?\})\s*</script>',
        text, _re.S,
    )
    if not m:
        return {}
    try:
        tracks = _json.loads(m.group(1))
    except ValueError:
        return {}
    out: dict = {}
    for code, track in tracks.items():
        if code == "en" or not isinstance(track, dict) or not track.get("url"):
            continue
        entry = {
            "audio_url": track["url"],
            "title": track.get("title") or "",
            "description": track.get("desc") or "",
        }
        script = f"{md_stem}.{code}.txt"
        if (Path(digest_dir) / script).exists():
            entry["script_file"] = script
        out[code] = entry
    return out


def generate_blog_posts(slug, *, dry_run=False, cross_show_posts=None,
                        output_dir=None, latest=None):
    """Generate blog post HTML pages for all episodes of a show.

    *cross_show_posts*: optional list of dicts from other shows for
    "You might also like" recommendations on each post.

    *output_dir*: write under this root instead of the repo. Generated HTML
    is refreshed by the pipeline and is not committed from a working tree, so
    a guard that wants to assert on a post has to render its own — the
    committed file still carries the previous chrome. Same reason
    ``generate_blog_index`` and ``generate_editorial_page`` take one.

    *latest* (Nov 3 2026): render only the newest *latest* posts by episode
    number plus the post before them — the neighbour whose "next episode"
    link the newest post changed — instead of the whole archive. This is
    the per-show regen every show run, video job and multilingual sweep
    calls (``--show <slug> --blogs --latest 3``). Older posts reach a
    template change through the weekly ``refresh-blog-archive.yml``
    (``scripts/refresh_blog_archive.py``; Dec 8 2026 — before it, nothing
    did: the nightly's ``--all`` is commented out). With it
    the returned list holds only the posts rendered.

    Returns list of (metadata_dict, output_path) tuples.
    """
    from engine.blog import (
        extract_blog_metadata,
        generate_blog_post_html,
    )

    cfg = NETWORK_SHOWS[slug]
    env = _get_jinja_env()

    digest_dir = ROOT / "digests" / _SHOW_DIRS.get(slug, slug)
    if not digest_dir.exists():
        print(f"Warning: digest dir {digest_dir} not found for {slug}")
        return []

    md_files = sorted(digest_dir.glob("*.md"))
    if not md_files:
        print(f"No markdown files found in {digest_dir}")
        return []

    # Extract metadata from all files first
    all_meta = []
    for md_file in md_files:
        md_text = md_file.read_text(encoding="utf-8")
        meta = extract_blog_metadata(md_text, slug, md_file.name, file_path=md_file)
        meta["_md_path"] = md_file
        all_meta.append(meta)

    # Deduplicate by episode number — keep the file with the latest filename
    # (newer date in filename wins, e.g. Ep413_20260322 over Ep413_20260320)
    seen_eps: dict[int, dict] = {}
    for meta in all_meta:
        ep = meta["episode_num"]
        if ep in seen_eps:
            existing = seen_eps[ep]
            if meta["_md_path"].name > existing["_md_path"].name:
                print(f"  Warning: duplicate ep{ep} — keeping {meta['_md_path'].name} over {existing['_md_path'].name}")
                seen_eps[ep] = meta
            else:
                print(f"  Warning: duplicate ep{ep} — keeping {existing['_md_path'].name} over {meta['_md_path'].name}")
        else:
            seen_eps[ep] = meta
    all_meta = list(seen_eps.values())

    # Sort by episode number
    all_meta.sort(key=lambda m: m["episode_num"])

    _attach_translations(slug, cfg, all_meta)

    # The per-show regen (``--show <slug> --blogs``) passes no pool; build it
    # here so its posts recommend too. An explicit [] still means "none".
    if cross_show_posts is None:
        cross_show_posts = _cross_show_pool()

    blog_dir = (Path(output_dir) if output_dir else ROOT) / "blog" / slug
    results = []

    # Oct 28 2026: every rebuild links the episode's public YouTube videos
    # from the show's own index. The regen passed none, so a rebuild removed
    # the "Watch on YouTube" button run_show had written (0 of ~1,000
    # flagship posts carried one).
    from engine.youtube_index import episode_video_links
    _video_links = episode_video_links(digest_dir / "youtube_videos.json",
                                       include_scheduled=True)

    # The newest ``latest`` posts and the one before them (its next-episode
    # nav is what the newest post changed); everything older is untouched.
    first_index = 0
    if latest and latest > 0:
        first_index = max(0, len(all_meta) - latest - 1)

    for i in range(first_index, len(all_meta)):
        meta = all_meta[i]
        prev_post = all_meta[i - 1] if i > 0 else None
        next_post = all_meta[i + 1] if i < len(all_meta) - 1 else None

        md_text = meta["_md_path"].read_text(encoding="utf-8")
        if not meta.get("translations"):
            _recovered = _recover_translations_from_page(
                blog_dir / f"ep{meta['episode_num']:03d}.html",
                digest_dir, meta["_md_path"].stem)
            if _recovered:
                meta["translations"] = _recovered

        # Pick up to 3 posts from other shows for cross-show recs: the
        # post's own week, seeded on this post's own stem so a rebuild is
        # reproducible and a post older than its week never changes.
        _related = _pick_cross_show_related(
            slug, cross_show_posts, seed=meta["_md_path"].stem,
            post_date=meta.get("date_iso", ""))

        html = generate_blog_post_html(
            md_text, meta, cfg, env,
            prev_post=prev_post,
            next_post=next_post,
            related_posts=_related,
            youtube_url=(_video_links.get(meta["episode_num"]) or {}).get("long", ""),
            youtube_short_url=(_video_links.get(meta["episode_num"]) or {}).get("short", ""),
            youtube_release=(_video_links.get(meta["episode_num"]) or {}).get("long_at", ""),
            youtube_short_release=(_video_links.get(meta["episode_num"]) or {}).get("short_at", ""),
            translation_bodies=_translated_bodies_for_episode(digest_dir, meta),
        )

        ep_num = meta["episode_num"]
        out_path = blog_dir / f"ep{ep_num:03d}.html"

        if dry_run:
            print(f"[dry-run] Would write {out_path} ({len(html):,} bytes)")
        else:
            blog_dir.mkdir(parents=True, exist_ok=True)
            out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
            print(f"Wrote {out_path}")

        results.append((meta, out_path))

    return results


def generate_blog_index(slug, *, dry_run=False, posts=None, output_dir=None):
    """Generate a show's blog index, paginated.

    If *posts* is None, scans the digest directory for metadata.
    Returns the path of page 1.
    """
    from engine.blog import (
        extract_blog_metadata,
        generate_blog_index_html,
    )

    cfg = NETWORK_SHOWS[slug]
    env = _get_jinja_env()

    if posts is None:
        digest_dir = ROOT / "digests" / _SHOW_DIRS.get(slug, slug)
        posts = []
        if digest_dir.exists():
            seen_eps: dict[int, dict] = {}
            for md_file in sorted(digest_dir.glob("*.md")):
                md_text = md_file.read_text(encoding="utf-8")
                meta = extract_blog_metadata(md_text, slug, md_file.name, file_path=md_file)
                ep = meta["episode_num"]
                if ep in seen_eps:
                    if md_file.name > seen_eps[ep]["filename"]:
                        seen_eps[ep] = meta
                else:
                    seen_eps[ep] = meta
            posts = list(seen_eps.values())
            _attach_translations(slug, cfg, posts)

    # Sort newest first for index display
    posts_sorted = sorted(posts, key=lambda m: m.get("episode_num", 0), reverse=True)

    # Paginate (Sep 21 2026). Tesla's index was 217 cards and 232 KB, growing
    # by one card a day forever. Page 1 keeps the URL every feed, every nav
    # and every crawler already points at; the rest become page2.html onward,
    # each its own canonical. A show with <= one page renders exactly as
    # before, pager and all absent.
    per_page = _blog.BLOG_INDEX_POSTS_PER_PAGE
    total_pages = _blog.blog_index_page_count(len(posts_sorted), per_page)

    blog_dir = (Path(output_dir) / "blog" / slug if output_dir
                else ROOT / "blog" / slug)
    written = []

    # An interview show's index shows the PERSON on each card — name, role,
    # run time — not the thesis sentence twice and a reading time that means
    # nothing for a conversation. Keyed by episode; {} for every other show,
    # whose index is byte-identical to before (Sep 22 2026).
    interview_cards = {
        c["episode"]: c for c in _interview_episode_cards(slug, cfg)
        if isinstance(c.get("episode"), int)
    }

    # Older posts the index policy keeps in search, linked from page 1. The
    # posts already on pages 1 and 2 (the indexable ones) are not repeated.
    _earned = _index_policy.earned_posts(slug)
    _shown = (BLOG_ARCHIVE_NOINDEX_FROM_PAGE - 1) * per_page
    archive_picks = [p for p in posts_sorted[_shown:]
                     if p.get("episode_num") in _earned]

    for page in range(1, total_pages + 1):
        chunk = posts_sorted[(page - 1) * per_page: page * per_page]
        html = generate_blog_index_html(
            chunk, cfg, env, page=page, total_pages=total_pages,
            interview_cards=interview_cards, archive_picks=archive_picks)
        out_path = blog_dir / Path(
            _blog.blog_index_page_path(slug, page)).name

        if dry_run:
            print(f"[dry-run] Would write {out_path} ({len(html):,} bytes)")
            continue

        blog_dir.mkdir(parents=True, exist_ok=True)
        out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
        print(f"Wrote {out_path}")
        written.append(out_path)

    # Remove pages left behind by a shrunk catalogue (the DP Pod prune
    # removed 19 episodes in one day). A stale page4.html would otherwise
    # stay live, in the sitemap, listing posts that moved.
    if not dry_run and blog_dir.exists():
        for stale in blog_dir.glob("page*.html"):
            try:
                number = int(stale.stem[4:])
            except ValueError:
                continue
            if number > total_pages:
                stale.unlink()
                print(f"Removed stale {stale}")

    if dry_run:
        return None
    # The caller expects the index path; pages are a detail of this function.
    return written[0] if written else None


def generate_network_blog_index(*, dry_run=False, all_posts=None):
    """Generate the network-wide blog index page at blog/index.html.

    If *all_posts* is None, collects posts from all shows by scanning
    their digest directories.
    """
    from engine.blog import (
        extract_blog_metadata,
        generate_network_blog_index_html,
    )

    env = _get_jinja_env()

    if all_posts is None:
        all_posts = []
        for slug in NETWORK_SHOWS:
            digest_dir = ROOT / "digests" / _SHOW_DIRS.get(slug, slug)
            if not digest_dir.exists():
                continue
            cfg = NETWORK_SHOWS[slug]
            seen_eps: dict[int, dict] = {}
            for md_file in sorted(digest_dir.glob("*.md")):
                md_text = md_file.read_text(encoding="utf-8")
                meta = extract_blog_metadata(md_text, slug, md_file.name, file_path=md_file)
                # Fallback: use show name when digest has no title heading
                if not meta.get("title"):
                    meta["title"] = cfg["name"]
                ep = meta["episode_num"]
                if ep in seen_eps:
                    if md_file.name > seen_eps[ep]["filename"]:
                        seen_eps[ep] = meta
                else:
                    seen_eps[ep] = meta
            all_posts.extend(seen_eps.values())

    html = generate_network_blog_index_html(all_posts, NETWORK_SHOWS, env)

    out_path = ROOT / "blog" / "index.html"

    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(html):,} bytes)")
        return None

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def _cross_show_pool():
    """Every published post of every show, newest first, for "You Might
    Also Like".

    One builder for both callers (Oct 7 2026). Only ``generate_all_blogs``
    used to collect a pool, so the per-show regen — the path run_show and the
    Voices publisher take for every new episode — passed ``None`` and every
    post it wrote rendered no recommendations at all.

    Nov 3 2026: the whole archive, not the last six episodes per show. The
    picker reads a post's own week (``_pick_cross_show_related(post_date=)``),
    so an October post needs October's posts in the pool. The walk reads the
    show directories' TOP level only — ``glob`` never descends, and a
    members-only episode's text sits in ``members/`` where no public
    surface reads it (the Oct 13 gated-shows rule). Measured at 0.8 s over
    2,751 digests, so it is not a cost. ``site/data/search-index.json`` was
    measured and NOT used as the source: its title and hook come from the
    content lake's own parser and differ from the posts' on 138 of 2,747
    rows (39 of them the label "What You Need to Know:"), and it is rebuilt
    by the finalize job, a lag behind the morning's episodes; the digests
    are what the posts themselves are rendered from. One row per episode
    (a re-run's later filename wins, as ``generate_blog_posts`` decides).
    """
    from engine.blog import extract_blog_metadata

    pool: list[dict] = []
    for slug, cfg in NETWORK_SHOWS.items():
        digest_dir = ROOT / "digests" / _SHOW_DIRS.get(slug, slug)
        if not digest_dir.exists():
            continue
        rows: dict[int, dict] = {}
        for md_file in sorted(digest_dir.glob("*.md")):  # top level only
            try:
                md_text = md_file.read_text(encoding="utf-8")
                meta = extract_blog_metadata(md_text, slug, md_file.name, file_path=md_file)
                ep = meta.get("episode_num", 0)
                if not ep:
                    continue
                rows[ep] = {
                    "show_slug": slug,
                    "show_name": cfg["name"],
                    "show_color": cfg["brand_color"],
                    "title": meta.get("title", cfg["name"]),
                    "hook": meta.get("hook", ""),
                    "episode_num": ep,
                    "url": f"../../blog/{slug}/ep{ep:03d}.html",
                    "date": meta.get("date", ""),
                    "date_iso": meta.get("date_iso", ""),
                }
            except Exception:
                pass
        for ep, row in rows.items():
            # A recommendation must be a page that exists.
            if _is_redirect_stub(ROOT / "blog" / slug / f"ep{ep:03d}.html"):
                continue
            pool.append(row)
    # Newest first, on the ISO date: the display date is "October 06, 2026",
    # which sorts by month NAME (September after October).
    pool.sort(key=lambda p: p.get("date_iso", ""), reverse=True)
    return pool


def generate_all_blogs(*, dry_run=False):
    """Generate blog posts and index pages for every show, plus network index."""
    # First pass: collect recent posts from all shows for cross-show recs
    _cross_show_posts = _cross_show_pool()

    all_posts = []

    for slug in NETWORK_SHOWS:
        print(f"\n--- Blog: {NETWORK_SHOWS[slug]['name']} ---")
        results = generate_blog_posts(slug, dry_run=dry_run, cross_show_posts=_cross_show_posts)
        posts = [meta for meta, _ in results]
        generate_blog_index(slug, dry_run=dry_run, posts=posts)
        all_posts.extend(posts)

    # Generate network-wide blog index
    print("\n--- Network Blog Index ---")
    generate_network_blog_index(dry_run=dry_run, all_posts=all_posts)

    if not dry_run:
        from engine.blog import regenerate_network_blog_rss, regenerate_show_blog_rss
        for slug, cfg in NETWORK_SHOWS.items():
            regenerate_show_blog_rss(
                slug, cfg["name"], ROOT, channel_image=cfg.get("podcast_image", ""),
            )
        regenerate_network_blog_rss(ROOT, NETWORK_SHOWS)
        print("Blog RSS feeds regenerated for all shows")


# ---------------------------------------------------------------------------
# Sitemap generation
# ---------------------------------------------------------------------------


REDIRECTS_FILE = ROOT / "site" / "redirects.yaml"


def _load_redirects():
    """Read ``site/redirects.yaml`` -> (redirects, accepted_404).

    Missing or malformed file is a clean no-op: the site renders exactly as
    it did before redirect stubs existed rather than failing a whole regen
    over a data file.
    """
    try:
        import yaml
        data = yaml.safe_load(REDIRECTS_FILE.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return [], []
    except Exception as exc:
        print(f"Warning: could not read {REDIRECTS_FILE}: {exc}", file=sys.stderr)
        return [], []
    redirects = [
        r for r in (data.get("redirects") or [])
        if isinstance(r, dict) and r.get("from") and r.get("to")
    ]
    accepted = [
        a for a in (data.get("accepted_404") or [])
        if isinstance(a, dict) and a.get("path")
    ]
    return redirects, accepted


@functools.lru_cache(maxsize=1)
def redirect_stub_paths():
    """The repo-relative paths ``generate_redirect_stubs`` writes.

    ``generate_sitemap`` needs this: its blog loop GLOBS
    ``blog/<show>/ep*.html``, so a stub for a retired episode would otherwise
    be submitted to Google as a real post — advertising a redirect as content.
    """
    redirects, _ = _load_redirects()
    # frozenset: the result is cached and shared, so no caller can mutate it.
    return frozenset(str(r["from"]).strip().lstrip("/") for r in redirects)


def generate_redirect_stubs(*, dry_run=False, output_dir=None):
    """Write a stub page for every entry in ``site/redirects.yaml``.

    A stub never shadows a real page: if ``from`` exists on disk the entry is
    skipped with a warning, because a live page beats a redirect to one every
    time. A ``to`` that does not exist is also skipped — a redirect into a
    404 is worse than the 404 it replaces.

    ``output_dir`` (Oct 18 2026) writes the stubs under another root so a
    guard renders them into ``tmp_path``; the checks still read the repo.
    """
    import os

    redirects, _ = _load_redirects()
    if not redirects:
        return 0

    env = _get_jinja_env()
    template = env.get_template("redirect_stub.html.j2")
    written = 0

    for entry in redirects:
        src = str(entry["from"]).strip().lstrip("/")
        dst = str(entry["to"]).strip().lstrip("/")
        src_path = ROOT / src
        dst_path = ROOT / dst

        if not dst_path.exists():
            print(
                f"Warning: redirect target missing, skipping {src} -> {dst}",
                file=sys.stderr,
            )
            continue
        if src_path.exists() and not _is_redirect_stub(src_path):
            print(
                f"Warning: {src} is a real page — refusing to overwrite it "
                f"with a redirect to {dst}",
                file=sys.stderr,
            )
            continue

        target_rel = os.path.relpath(dst_path, src_path.parent)
        canonical_path = dst
        if dst == "index.html":
            # The homepage's canonical is the bare origin, never /index.html
            # (Sep 2026 Search Console hygiene; Oct 18 2026: the
            # landing-test.html stub pointed its canonical at /index.html
            # while the page it names says "/").
            canonical_path = ""
        label = _redirect_target_label(dst)
        html = template.render(
            target=canonical_path,
            target_rel=target_rel,
            target_label=label,
            message=_redirect_message(entry, label),
        )
        if dry_run:
            print(f"[dry-run] Would write {src} -> {dst}")
        else:
            out_path = (Path(output_dir) / src) if output_dir else src_path
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(html, encoding="utf-8")
        written += 1

    if not dry_run:
        print(f"Generated {written} redirect stub(s)")
    return written


_REDIRECT_STUB_MARK = 'name="robots" content="noindex, follow"'


def _is_redirect_stub(path) -> bool:
    """True when *path* is a stub this generator wrote (so it may be
    rewritten) rather than a real page that happens to sit at that URL."""
    try:
        head = path.read_text(encoding="utf-8", errors="ignore")[:1200]
    except Exception:
        return False
    return 'http-equiv="refresh"' in head and _REDIRECT_STUB_MARK in head


def _redirect_target_label(dst: str) -> str:
    """A human name for the redirect target, drawn from the registry where
    one exists so the stub reads like the site rather than like a path."""
    for cfg in NETWORK_SHOWS.values():
        if dst == cfg.get("show_page"):
            return cfg.get("name", dst)
        if dst == f"blog/{cfg.get('slug', '')}/index.html":
            name = (cfg.get("name") or "").strip()
            # "The DP Pod" already carries its article; "Tesla Shorts Time"
            # does not. Reading "the The DP Pod archive" is the giveaway that
            # a label was assembled without looking at it.
            article = "" if name[:4].lower() == "the " else "the "
            return f"{article}{name} archive"
    return {
        "about.html": "About Nerra Network",
        "account.html": "your account",
        "ai-disclosure.html": "the AI disclosure",
        "books.html": "Books",
        "contact.html": "Contact",
        "data.html": "Data & Dashboards",
        "editorial.html": "the Editorial Process",
        "faq.html": "the FAQ",
        "index.html": "the Nerra Network homepage",
    }.get(dst, dst)


def _redirect_message(entry: dict, label: str) -> str:
    """One honest sentence about why this URL no longer holds a page."""
    reason = (entry.get("reason") or "").lower()
    if "purge" in reason or "prune" in reason:
        return (
            "That episode is no longer published. Taking you to "
            f"{label} instead."
        )
    return f"This page has moved. Taking you to {label}."


# ---------------------------------------------------------------------------
# /mira.html — the Mira hub (Sep 2026 website + growth program, phase 3)
# ---------------------------------------------------------------------------
#
# The three shows Mira hosts are the network's cheapest to produce, its best
# trending, and its most visited show pages — and they were the three with no
# YouTube, no X, no newsletter and no on-air presence. They also had no shared
# home: a reader who landed on nerra-daily.html had no way to learn that the
# same host runs an interview show, and the sentence that says why any of it is
# unusual existed nowhere on the site.
#
# The page is generated, never hand-written, for the reason the Sep 3 review
# gave for the legal pages: hand-written trust pages drift off-brand and
# off-truth. Every number on it is read from the committed record at render
# time, so it cannot claim an episode count the feeds do not have.


@functools.lru_cache(maxsize=32)
def _mira_episode_count_for(json_path: str) -> int:
    """Cached record count for one summaries file.

    ``_get_jinja_env()`` runs once per generator call and registers
    ``mira_shows`` as a global, so an uncached read would re-parse Nerra
    Daily's ~180 KB summaries file on every page. The file does not change
    mid-build.
    """
    import json

    path = ROOT / json_path
    if not json_path or not path.exists():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return 0
    if isinstance(data, list):
        return len(data)
    if not isinstance(data, dict):
        return 0
    for key in ("summaries", "episodes"):
        if isinstance(data.get(key), list):
            return len(data[key])
    for value in data.values():
        if isinstance(value, list):
            return len(value)
    return 0


def _mira_episode_count(cfg):
    """Episodes published for *cfg*, read from its committed summaries file.

    Handles both committed shapes — ``{"summaries": [...]}`` (the network
    standard) and ``{"episodes": [...]}`` (what the Nerra Voices publisher
    writes for Age of AI) — and falls back to any list value rather than
    trusting the registry's ``json_format``, which says ``wrapped`` for both.
    Returns 0 when the file is absent: a show with no episodes is a real
    state here, not an error.
    """
    return _mira_episode_count_for(cfg.get("json_path", "") or "")


def _mira_shows(slugs=None):
    """The Mira shows in introduction order, with their real state attached.

    ``slugs`` defaults to the claim-bearing trio; the Mira page also calls it
    with ``MIRA_NEWS_SHOW_SLUGS`` for the news shows she reads (Sep 23 2026).
    """
    from engine.brand import MIRA_SHOW_SLUGS

    out = []
    for slug in (slugs or MIRA_SHOW_SLUGS):
        cfg = NETWORK_SHOWS.get(slug)
        if not cfg:
            continue
        count = _mira_episode_count(cfg)
        out.append({
            "slug": slug,
            "name": cfg["name"],
            "show_page": cfg["show_page"],
            "summaries_page": cfg.get("summaries_page", ""),
            "podcast_image": cfg.get("podcast_image", ""),
            "tagline": cfg.get("tagline", ""),
            "description": cfg.get("description", ""),
            "schedule": cfg.get("schedule", ""),
            "episode_length": cfg.get("episode_length", ""),
            "brand_color": cfg.get("brand_color", "#6B47FF"),
            "apply_page": cfg.get("apply_page", ""),
            "rss_file": cfg.get("rss_file", ""),
            "has_feed": (ROOT / cfg.get("rss_file", "x")).exists(),
            "apple_podcasts_url": _apple_links_for(
                slug, cfg.get("apple_podcasts_url"))["apple_podcasts_url"],
            "spotify_url": _spotify_url_for(slug, cfg.get("spotify_url")),
            "episode_count": count,
            # The honest label. "0 published" is the state Nerra Voices is
            # actually in, and the page says so rather than rendering an
            # empty rail (the Sep 3 blog-index precedent).
            "episode_label": (
                "Not published yet" if count == 0
                else f"{count} episode{'s' if count != 1 else ''}"
            ),
        })
    return out


# How an interview actually runs. Sep 22 2026: the steps moved to
# engine/brand.py — they are claim copy (two of them say a human decides
# something), and the show page renders them too, so they need one owner
# the way the Mira claim and the creator credit have. The name is kept here
# so callers and guards that read ``generate_html.MIRA_INTERVIEW_STEPS``
# keep working; it is the same list object.
from engine.brand import MIRA_INTERVIEW_STEPS  # noqa: E402, F401  (re-exported)


def generate_mira_page(*, dry_run=False, output_dir=None):
    """Generate ``mira.html`` — the hub for the three shows Mira hosts.

    Everything contestable on this page comes from one place:
    ``engine/brand.py`` owns the claim, its basis and the correction
    invitation; the episode counts are read from the committed summaries
    files; the interview steps are the module-level list above. Nothing is
    typed twice, because the claim is the network's most quotable sentence
    and a drifted copy of it is worse than no copy.
    """
    from engine.brand import (
        MIRA_HOST_NAME, MIRA_NETWORK_ROLE, MIRA_NEWS_ROLE, MIRA_NEWS_SHOW_SLUGS,
        MIRA_PAGE_DESCRIPTION, MIRA_SHORT_DESCRIPTION,
    )

    env = _get_jinja_env()
    template = env.get_template("mira_page.html.j2")

    # engine.brand owns it: the literal here once said "nothing publishes
    # until the guest approves", which gate 2 does not do.
    description = MIRA_PAGE_DESCRIPTION

    context = {
        "path_prefix": "",
        "page_title": "Mira, the Nerra Network's AI host",
        "page_description": description,
        "meta_description": description,
        "meta_keywords": (
            "Mira AI host, AI podcast host, AI interviewer, Nerra Daily, "
            "The Age of AI podcast, Nerra Voices, AI hosted interview show"
        ),
        "theme_color": "#6B47FF",
        "og_image": "",
        "canonical_url": "https://nerranetwork.com/mira.html",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
        "host_name": MIRA_HOST_NAME,
        "host_summary": MIRA_SHORT_DESCRIPTION,
        "host_network_role": MIRA_NETWORK_ROLE,
        "mira_shows": _mira_shows(),
        "host_news_role": MIRA_NEWS_ROLE,
        "mira_news_shows": _mira_shows(MIRA_NEWS_SHOW_SLUGS),
        # The hub's headline CTA points at the show that has episodes; each
        # card below links its own form from the registry.
        "apply_url": "age-of-ai-apply.html",
    }

    html = template.render(**context)
    out_path = Path(output_dir) / "mira.html" if output_dir else ROOT / "mira.html"

    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


#: Language facet labels for /explore.html. The registry's ``picker_tags.language``
#: values are slugs; these are what a reader reads.
_EXPLORE_LANGUAGE_LABELS = {
    "english": "English",
    "russian": "Russian",
    "bilingual": "Bilingual (EN/RU)",
}


def generate_explore_page(*, dry_run=False, output_dir=None):
    """Generate ``explore.html`` — pick a show by subject or language.

    The homepage grid is one list (most-listened first since Oct 2026), so a
    visitor who arrived for one thing had to read eighteen cards to find the
    other seventeen. @NerraNetwork's audience is 99.4% male and 37% over 55
    while the catalogue already holds the shows that would broaden it; this is
    one click to them.

    Two things it deliberately does NOT do:

    * It does not build its own subject vocabulary. Subjects are
      ``engine.topic_hubs.TOPIC_HUBS`` — the curated set — because the union of
      registry ``picker_tags.topics`` is 42 values with 28 singletons and both
      ``tech`` and ``technology``, which is the keyword artifact that module
      exists to avoid. A hub with no shows is skipped; a hub whose PAGE was too
      thin to build still filters here, since a chip is not a link.
    * It does not render client-side. The whole grid is in the HTML and the
      chips only toggle a dim class, so with JavaScript off the page is the
      full catalogue instead of an empty shell.

    Audience is not a facet: those eleven registry values include
    ``heritage-learners`` and ``newcomers`` on one show each, and a filter whose
    options mostly match one show is noise. Subject and language are the two
    that separate the catalogue.
    """
    from engine import topic_hubs as _hubs

    env = _get_jinja_env()
    template = env.get_template("explore_page.html.j2")

    all_shows = _build_all_shows_list()

    subjects = []
    hub_ids_by_slug: dict[str, list[str]] = {}
    for hub in _hubs.TOPIC_HUBS:
        members = _hubs.hub_shows(hub, all_shows)
        if not members:
            continue
        subjects.append({
            "id": hub["id"],
            "heading": hub["heading"],
            "count": len(members),
        })
        for show in members:
            hub_ids_by_slug.setdefault(show["slug"], []).append(hub["id"])

    lang_counts: dict[str, int] = {}
    for show in all_shows:
        for lang in (show.get("picker_tags") or {}).get("language") or []:
            lang_counts[lang] = lang_counts.get(lang, 0) + 1
    languages = [
        {"id": lang, "label": _EXPLORE_LANGUAGE_LABELS.get(lang, lang.title()),
         "count": count}
        for lang, count in sorted(lang_counts.items(), key=lambda kv: -kv[1])
    ]

    description = (
        "Browse the Nerra Network's shows by subject and language: AI, "
        "space, markets, science, climate, world news and language learning. "
        "Free to listen."
    )

    context = {
        "path_prefix": "",
        "page_title": "Explore the shows: browse every Nerra podcast | Nerra",
        "page_description": description,
        "meta_description": description,
        "meta_keywords": (
            "podcast by topic, find a podcast, AI podcast, space podcast, "
            "investing podcast, science podcast, Russian language podcast"
        ),
        "theme_color": "#6B47FF",
        "og_image": "",
        "canonical_url": "https://nerranetwork.com/explore.html",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": all_shows,
        "subjects": subjects,
        "languages": languages,
        "hub_ids_by_slug": hub_ids_by_slug,
    }

    html = template.render(**context)
    out_path = (Path(output_dir) / "explore.html" if output_dir
                else ROOT / "explore.html")

    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


# ---------------------------------------------------------------------------
# /topics/ — evergreen subject hubs (Sep 2026, phase 4)
# ---------------------------------------------------------------------------
#
# The site had 1,952 sitemap URLs and earned 20 organic sessions in 28 days,
# because 1,880 of those URLs are DATED news articles: a headline that was
# right on the day it shipped is not a landing page three weeks later. These
# pages answer the durable query instead ("AI podcast", "space podcast",
# "Canadian investing podcast"), and they are the only part of this program
# that compounds without spend.
#
# engine/topic_hubs.py owns the vocabulary, the copy and the depth bar; this
# function only renders. Two contracts it enforces:
#
#  * The episode lists come from the COMMITTED site/data/search-index.json. If
#    that file is missing or empty, NOTHING is written — a hub page with no
#    episodes is worse than no hub page, and this is the same failure the
#    search index itself shipped ~13x a day until July 2026 (built on a fresh
#    checkout that had never backfilled the gitignored content lake).
#  * A hub below ``MIN_EPISODES_FOR_HUB`` is skipped rather than stubbed.


# ---------------------------------------------------------------------------
# index.html — the homepage, laid out as a news front page
# ---------------------------------------------------------------------------
#
# Built as the Oct 17 2026 landing test (landing-test.html, noindexed) and
# promoted to the homepage on Oct 18 2026 (operator: "make the landing page
# test the new landing page"). Every public show's newest episode laid out the
# way a news front page is (lead story, a Latest list, developing stories,
# top stories, topic sections), each with the episode's own scene art and the
# time it went out, and the rest of the site folded in. engine/landing_test.py
# assembles the stories (and documents the honesty rules), engine/newsroom.py
# the timestamps, developing stories, markets strip, corrections and today's
# schedule; generate_network_page resolves links against the repo and
# renders. landing-test.html is now a redirect stub (site/redirects.yaml).
# Design notes: docs/landing_test.md.

#: Never linked from the landing page: the private join link for a scheduled
#: interview (kept out of the sitemap for the same reason).
_LANDING_NEVER_LINK = frozenset({"age-of-ai-studio.html"})


def _landing_file(rel):
    """*rel* when it is a real, linkable page in the repo; '' otherwise."""
    rel = str(rel or "").strip()
    if (not rel or rel in _LANDING_NEVER_LINK or rel in redirect_stub_paths()
            or not (ROOT / rel.split("#")[0]).is_file()):
        return ""
    return rel


def _load_json_quiet(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _fresh_snapshot(data, key="fetched_at", max_age_days=None):
    """True when a committed snapshot's timestamp is within the rails' rule
    (the homepage's Most played uses the same 8 days)."""
    max_age_days = POPULAR_EPISODES_MAX_AGE_DAYS if max_age_days is None else max_age_days
    raw = (data or {}).get(key) if isinstance(data, dict) else None
    if not raw:
        return False
    try:
        when = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - when <= timedelta(days=max_age_days)


def _feed_items_in_window(rss_files, end, days=7):
    """How many feed items across *rss_files* carry a pubDate in the *days*
    days ending on *end* (a date). Read from the committed feeds — the
    pubDate is when the episode went out, so this is "episodes this week"
    with nothing estimated. ``None`` when no feed could be read."""
    from email.utils import parsedate_to_datetime

    if end is None:
        return None
    start = end - timedelta(days=days - 1)
    read_any, count = False, 0
    for rel in rss_files:
        try:
            text = (ROOT / rel).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        read_any = True
        for raw in re.findall(r"<item>.*?<pubDate>(.*?)</pubDate>", text, re.S):
            try:
                when = parsedate_to_datetime(raw.strip()).date()
            except (TypeError, ValueError):
                continue
            if start <= when <= end:
                count += 1
    return count if read_any else None


def _front_page_sections(shows, public, ranked, page, *, edition=None,
                         live_hubs=(), gallery_root=None, markets=None, now=None):
    """The homepage's whole-site sections (the landing test's v2): the rest
    of the site.

    Every value is read from committed data and every link is checked
    against the repo; a section whose data is missing comes back empty and
    the template renders nothing for it. Design notes and the inventory
    behind each section: docs/landing_test.md, "v2 — the whole site".
    """
    from datetime import date

    from engine import landing_test as _lt
    from engine import topic_hubs as _hubs
    from engine.video_metadata import CHANNEL_HANDLES, channel_subscribe_url

    gallery_root = Path(gallery_root) if gallery_root else ROOT / "site" / "data" / "gallery"
    by_slug = {s["slug"]: s for s in public}
    public_slugs = list(by_slug)
    order = [s["slug"] for s in ranked]
    names = {s["slug"]: s["name"] for s in public}
    out = {}

    def _cover_webp(show):
        cover = show.get("podcast_image") or ""
        base = cover[:-4] if cover.endswith(".jpg") else ""
        return f"{base}-400.webp" if base and (ROOT / f"{base}-400.webp").exists() else ""

    def _record_hook(slug, number):
        cfg = NETWORK_SHOWS.get(slug) or {}
        rec = (_lt.record_by_number(ROOT / cfg["json_path"], number)
               if cfg.get("json_path") and number else None) or {}
        return rec, (_lt.hook_from_markdown(rec.get("content") or "")
                     or (rec.get("hook") or "").strip()
                     or _lt.strip_episode_label(rec.get("episode_title") or rec.get("title") or ""))

    # ---- Conversations (The Age of AI, Nerra Voices) ------------------
    convos, apply_links = [], []
    for slug in _lt.CONVERSATION_SLUGS:
        show = by_slug.get(slug)
        cfg = NETWORK_SHOWS.get(slug)
        if not show or not cfg:
            continue
        apply_rel = _landing_file(cfg.get("apply_page"))
        if apply_rel:
            apply_links.append({"show_name": show["name"], "url": apply_rel,
                                "brand_color": show["brand_color"]})
        for card in _interview_episode_cards(slug, cfg):
            # Only an episode with an article and a named guest is a card.
            if not card.get("post_url") or not (card.get("guest") or "").strip():
                continue
            try:
                when = datetime.strptime(card.get("date") or "", "%b %d, %Y").date()
            except ValueError:
                when = None
            convos.append({
                **card,
                "date_obj": when,
                "slug": slug,
                "show_name": show["name"],
                "show_page": show["show_page"],
                "brand_color": show["brand_color"],
                "cover_url": show.get("podcast_image") or "",
                "cover_webp": _cover_webp(show),
            })
    convos.sort(key=lambda c: ((c["date_obj"] or date.min).toordinal(),
                               c.get("episode") or 0), reverse=True)
    out["conversations"] = convos[:_lt.CONVERSATION_LIMIT]
    out["conversation_links"] = {
        "apply": apply_links if convos else [],
        "mira": _landing_file("mira.html"),
        "guest_picks": _landing_file("guest-picks.html"),
        "hub": (_landing_file(_hubs.hub_page_path("interviews"))
                if "interviews" in set(live_hubs) else ""),
    }

    # ---- Watch (YouTube) -----------------------------------------------
    videos = []
    for slug in public_slugs:
        cfg = NETWORK_SHOWS.get(slug) or {}
        if not cfg.get("json_path"):
            continue
        data = _load_json_quiet((ROOT / cfg["json_path"]).parent / "youtube_videos.json")
        rows = data.get("videos") if isinstance(data, dict) else data
        videos.extend(r for r in (rows or []) if isinstance(r, dict))

    # Pictures already beside a story on this page: a video card shows a
    # DIFFERENT scene of its episode when the episode has one.
    # Oct 28 2026: the flagship band joined this set — Watch had printed the
    # SpaceX and Tesla flagship scenes a second time, two screens below.
    used = {s.get("image_url") for s in [page.get("lead") or {}, *(page.get("top") or []),
                                          *(page.get("flagships") or []),
                                          *(s for sec in page.get("sections") or [] for s in sec["stories"]),
                                          *(page.get("more") or [])] if s and s.get("image_url")}

    def _with_scene(video, portrait):
        slug, number = video["show_slug"], video.get("episode")
        number = number if isinstance(number, int) else None
        rec, _hook = _record_hook(slug, number)
        ep_date = str(rec.get("date") or "")[:10]
        scene = _lt.episode_scene(
            _lt.load_gallery_index(gallery_root, slug), slug, number, ep_date,
            hook=video.get("hook") or video.get("title") or "",
            prompts=_lt.scene_prompts(gallery_root / f"{slug}.json", slug, number, ep_date),
            portrait_first=portrait, avoid_urls=used)
        if scene:
            used.add(scene["url"])
        show = by_slug[slug]
        return {**video, "show_name": show["name"], "show_page": show["show_page"],
                "brand_color": show["brand_color"],
                "image_url": scene["url"] if scene else "",
                "image_orientation": scene["orientation"] if scene else ""}

    longs = [_with_scene(v, False) for v in _lt.pick_videos(
        videos, kind="long", public_slugs=public_slugs, limit=_lt.WATCH_LONG_LIMIT,
        audience_order=order, now=now)]
    # The Shorts reel (Oct 18 2026): one hook Short per show, one per beat
    # first (engine.landing_test.order_shorts_for_discovery). Every card
    # carries what the in-page player needs — the id parsed from the
    # committed watch_url (no id: the card links out), the nocookie embed
    # (loaded only on Play), the optional muted preview loop
    # (engine.short_preview) and the show page / episode article.
    shorts = []
    for v in _lt.order_shorts_for_discovery(
            _lt.pick_videos(videos, kind="short", public_slugs=public_slugs,
                            limit=len(public_slugs) or 1, audience_order=order, now=now),
            hub_for=_lt.hub_by_slug(public), limit=_lt.WATCH_SHORT_LIMIT):
        card = _with_scene(v, True)
        vid = _lt.youtube_video_id(card.get("watch_url") or "")
        number = card.get("episode") if isinstance(card.get("episode"), int) else None
        show = by_slug[card["show_slug"]]
        card.update({
            "video_id": vid,
            "embed_url": _lt.youtube_embed_url(vid),
            "preview_url": _lt.preview_url(card),
            "post_url": _blog_url_for_episode(card["show_slug"], episode_num=number) if number else "",
            "cover_url": show.get("podcast_image") or "",
        })
        shorts.append(card)
    channel_labels = {"en": "English", "ru": "Русский", "fr": "Français"}
    social_urls = {v["url"].split("?")[0] for v in NETWORK_SOCIAL.values()}
    channels = [
        {"handle": handle, "label": channel_labels.get(code, code),
         "lang": "" if code == "en" else code,
         "url": channel_subscribe_url(code)}
        for code, handle in CHANNEL_HANDLES.items()
        # Only a channel the site's own chrome already lists as ours.
        if f"https://www.youtube.com/{handle}" in social_urls
    ]
    out["watch"] = {"longs": longs, "shorts": shorts,
                    "channels": channels if (longs or shorts) else []}

    # ---- Most read (GA4) -----------------------------------------------
    most_read = []
    ga4 = _load_json_quiet(ROOT / "api" / "ga4_stats.json")
    if _fresh_snapshot(ga4):
        for slug, number in _lt.most_read_pages(ga4, public_slugs=public_slugs,
                                                limit=_lt.MOST_READ_LIMIT + 3):
            url = _blog_url_for_episode(slug, episode_num=number)
            rec, hook = _record_hook(slug, number)
            if not url or not hook:
                continue
            # On an interview show the guest IS the episode (the archive
            # rail's rule); the thesis sentence rides underneath.
            guest = (rec.get("guest") or "").strip() if slug in _lt.CONVERSATION_SLUGS else ""
            most_read.append({"show_name": names[slug], "show_page": by_slug[slug]["show_page"],
                              "brand_color": by_slug[slug]["brand_color"],
                              "blog_url": url, "title": guest or hook,
                              "dek": hook if guest else ""})
            if len(most_read) >= _lt.MOST_READ_LIMIT:
                break
    out["most_read"] = most_read
    out["most_read_days"] = (ga4 or {}).get("days") if most_read else None

    # ---- Trust strip (the claims ledger, exactly as claims.html counts) --
    trust = None
    try:
        totals = _claims_network_ledger(shows)["totals"] if public else {}
    except Exception as exc:  # noqa: BLE001 — a trust strip is never worth a build
        print(f"Warning: homepage claims totals unavailable: {exc}")
        totals = {}
    if isinstance(totals.get("claims"), int) and totals["claims"] > 0:
        trust = {"totals": totals}
    out["trust"] = trust
    out["trust_links"] = [
        link for link in (
            {"label": "Claims & corrections ledger", "url": _landing_file("claims.html")},
            {"label": "How corrections work", "url": _landing_file("editorial.html") and "editorial.html#corrections"},
            {"label": "How we use AI", "url": _landing_file("ai-disclosure.html")},
            {"label": "Editorial standards", "url": _landing_file("editorial.html")},
            {"label": "Open data", "url": _landing_file("data.html")},
        ) if link["url"]
    ]

    # ---- Network at a glance --------------------------------------------
    newest = page.get("lead") and max(
        (s["date_obj"] for s in page.get("latest") or [] if s.get("date_obj")),
        default=None)
    out["glance"] = _lt.glance_numbers(
        _load_json_quiet(AUDIENCE_HEADLINE_PATH),
        shows_publishing=len(public),
        episodes_this_week=_feed_items_in_window(
            [s["rss_file"] for s in public if s.get("rss_file")], newest),
        languages=len(_listening_languages())) if public else []

    # ---- Live dashboards + Story Trackers ------------------------------
    dashboards = []
    # Each dashboard's headline numbers, from the same reading the dashboard
    # prints (engine.public_dashboards; a number not on file is left out).
    try:
        dash_stats = _public_dashboards.homepage_facts(ROOT)
    except Exception as exc:  # noqa: BLE001 — a stat row is never worth a build
        print(f"Warning: dashboard headline numbers unavailable: {exc}")
        dash_stats = {}

    def _dash(slug, rel, title, desc, fact="", stats=None):
        if slug not in by_slug or not _landing_file(rel):
            return
        dashboards.append({"title": title, "desc": desc, "url": rel, "fact": fact,
                           "stats": stats or [],
                           "brand_color": by_slug[slug]["brand_color"],
                           "show_name": by_slug[slug]["name"]})

    launches = _load_json_quiet(ROOT / "api" / "spacex_launches.json") or {}
    nxt = launches.get("next") if isinstance(launches, dict) else None
    launch_fact = ""
    if isinstance(nxt, dict) and nxt.get("mission") and nxt.get("net"):
        net_d = _lt._parse_date(str(nxt["net"]))
        upd = _lt._parse_date(str(launches.get("updated_at") or ""))
        if net_d and upd and net_d >= upd:
            launch_fact = (f"Next launch on record: {nxt['mission']}"
                           f"{' · ' + nxt['rocket'] if nxt.get('rocket') else ''}"
                           f" · no earlier than {net_d.strftime('%b')} {net_d.day}")
    _dash("spacex", "spacex-dashboard.html", "SpaceX dashboard",
          "Launch cadence, the fleet, pads and Starship, updated daily.", launch_fact,
          dash_stats.get("spacex"))
    # The strip's own TSLA quote (engine.newsroom.market_strip): a close is
    # dated by its bar, never by the weekend fetch that read it (Oct 18 2026).
    from engine import newsroom as _nr
    tsla_fact = _nr.quote_line(next(
        (q for q in (markets or {}).get("quotes") or [] if q.get("symbol") == "TSLA"),
        None))
    _dash("tesla", "tesla-dashboard.html", "Tesla dashboard",
          ("The stock, deliveries and energy storage, quarter by quarter."
           if _share_prices.prices_shown() else
           "Deliveries, production and energy storage, quarter by quarter."), tsla_fact,
          dash_stats.get("tesla"))
    # MIT's record sits beside the two market dashboards: the three that carry
    # numbers lead the band, the Offshore North pair follows.
    _dash("modern_investing", "modern-investing-performance.html", "Modern Investing record",
          "Every simulated trade published, losers and voided picks included.",
          stats=dash_stats.get("modern_investing"))
    on = _load_json_quiet(ROOT / "api" / "offshore_north_dashboard.json") or {}
    fix = ((on.get("tracker") or {}).get("latest") or {}) if isinstance(on, dict) else {}
    on_fact = ""
    fix_d = _lt._parse_date(str(fix.get("date") or ""))
    if fix_d and (fix.get("place") or fix.get("coords")):
        on_fact = (f"EMIRA IV's last tracker fix: {fix.get('place') or fix.get('coords')}"
                   f" · {fix_d.strftime('%b')} {fix_d.day} ({(on.get('tracker') or {}).get('source') or 'tracker'})")
    _dash("offshore_north", "offshore-north-dashboard.html", "Offshore North campaign",
          "Canada Ocean Racing and EMIRA IV: position, calendar, results.", on_fact)
    gloss = _load_json_quiet(ROOT / "site" / "data" / "offshore_north_glossary.json") or {}
    n_terms = sum(len(g.get("entries") or []) for g in (gloss.get("groups") or [])
                  if isinstance(g, dict)) if isinstance(gloss, dict) else 0
    _dash("offshore_north", "offshore-north-glossary.html", "Plain Sailing glossary",
          "Offshore racing explained for a keen non-expert.",
          f"{n_terms} terms, each with a sentence you could repeat" if n_terms else "")
    out["dashboards"] = dashboards
    out["trackers"] = [
        {"name": s["name"], "url": rel, "brand_color": s["brand_color"]}
        for s in ranked
        for rel in [_landing_file(s["show_page"].replace(".html", "-narrative.html"))]
        if rel
    ]

    # ---- Topics + Explore ----------------------------------------------
    topics = []
    for hub_id in live_hubs:
        hub = _hubs.hub_by_id(hub_id)
        rel = _landing_file(_hubs.hub_page_path(hub_id)) if hub else ""
        if rel:
            topics.append({"heading": hub["heading"], "url": rel})
    out["topics"] = topics
    out["discover_links"] = [
        link for link in (
            {"label": "Explore every show", "url": _landing_file("explore.html")},
            {"label": "New here? Start here", "url": _landing_file("start-here.html")},
            {"label": "All topics", "url": _landing_file("topics/index.html")},
            {"label": "Every article", "url": _landing_file("blog/index.html")},
        ) if link["url"]
    ]

    # ---- Books -----------------------------------------------------------
    books = []
    for vol in books_page_volumes(ROOT / "books" / "catalog.json", ROOT / "books" / "volumes"):
        show = by_slug.get(vol.get("show_slug") or "")
        if not show:
            continue
        books.append({
            "title": vol.get("title") or "", "full_title": vol.get("full_title") or vol.get("title") or "",
            "subtitle": vol.get("subtitle") or "", "author": vol.get("author") or "",
            "chapters": vol.get("chapters") if isinstance(vol.get("chapters"), int) else None,
            "volume_number": vol.get("volume_number"),
            "brand_color": show["brand_color"], "show_name": show["name"],
        })
    out["books"] = books if _landing_file("books.html") else []

    # ---- Gallery strip ---------------------------------------------------
    net_index = _lt.load_gallery_index(gallery_root, "_network")
    out["gallery"] = (_lt.gallery_strip(
        net_index, public_slugs=public_slugs,
        show_names=names, exclude_urls=used) if _landing_file("gallery.html") else [])
    out["gallery_license"] = str((net_index or {}).get("license") or "") if out["gallery"] else ""

    # ---- Newsletter picks ------------------------------------------------
    # Only shows that actually send a newsletter (the YAML's
    # newsletter.enabled — the flag the send path reads), most-listened
    # first. Each value is the show's newsletter_tag, the closed set the
    # Worker's SHOW_NEWSLETTER_TAGS accepts.
    picks = []
    for s in ranked:
        cfg = _registry_show_config(s["slug"])
        news = getattr(cfg, "newsletter", None) if cfg else None
        if news is not None and getattr(news, "enabled", False) and s.get("newsletter_tag"):
            picks.append({"name": s["name"], "tag": s["newsletter_tag"]})
    out["signup_picks"] = picks

    # ---- Nerra Personal --------------------------------------------------
    stripe = os.environ.get("STRIPE_LINK_PERSONAL", "")
    out["personal"] = {
        "join": _landing_file("join.html"),
        "plans": _landing_file("join.html") and "join.html#plans",
        "account": _landing_file("account.html"),
        "support": _landing_file("support.html"),
        "interest": _landing_file("personal-interest.html"),
        # Same rule as join.html: no live Payment Link = "launching soon".
        "live": bool(stripe and stripe != "#"),
        "trial_days": _env_int("STRIPE_TRIAL_DAYS"),
        "trial_no_card": bool(_env_int("STRIPE_TRIAL_DAYS"))
        and not _brand.PERSONAL_TRIAL_NEEDS_CARD,
        # Oct 28 2026: the front page's paid band named no price and offered
        # nothing to hear; the join page's sample is the product's demo.
        "sample_url": PERSONAL_SAMPLE_URL,
    } if _landing_file("join.html") else None

    # ---- Listen everywhere ----------------------------------------------
    platforms = []
    for s in ranked[:6]:
        platforms.append({
            "name": s["name"], "show_page": s["show_page"], "brand_color": s["brand_color"],
            "apple": s.get("apple_podcasts_url") or "",
            "spotify": s.get("spotify_url") or "",
            "rss": _landing_file(s.get("rss_file") or ""),
        })
    lang_counts: dict = {}
    # Only languages the network still produces (a switched-off track's
    # frozen feed stays on how-to-listen.html; it is not advertised here).
    producing = set(_listening_languages())
    for s in public:
        for feed in s.get("language_feeds") or []:
            if feed.get("lang") not in producing:
                continue
            lang_counts.setdefault(feed["lang"], {"label": feed["label"], "count": 0})
            lang_counts[feed["lang"]]["count"] += 1
    out["listen_everywhere"] = {
        "platforms": [p for p in platforms if p["apple"] or p["spotify"] or p["rss"]],
        "languages": [{"lang": k, **v} for k, v in sorted(lang_counts.items())],
        # One hub per non-English site language (engine.show_lang); a hub
        # is linked only once its page exists.
        "hubs": [h for h in _site_language_links() if h["lang"] != "en"
                 and _landing_file(h["path"])],
        "how_to_listen": _landing_file("how-to-listen.html"),
        "player": _landing_file("player.html"),
        "network_rss": _landing_file("network.rss"),
    }

    # ---- Partners --------------------------------------------------------
    out["partners"] = [
        link for link in (
            {"label": "Sponsor the network", "url": _landing_file("sponsor.html")},
            {"label": "Press kit", "url": _landing_file("press.html")},
            *({"label": f"Be a guest on {a['show_name']}", "url": a["url"]} for a in apply_links),
            {"label": "Contact", "url": _landing_file("contact.html")},
        ) if link["url"]
    ]

    # ---- Lead share links + JSON-LD -------------------------------------
    lead = page.get("lead") or {}
    share = {}
    if lead.get("post_url") and isinstance(lead.get("episode_num"), int):
        from engine.blog import _share_urls
        share = _share_urls(lead["slug"], lead["episode_num"],
                            f"https://nerranetwork.com/{lead['post_url']}")
    out["lead_share"] = share
    items = []
    for s in [lead, *(page.get("top") or []),
              *(x for sec in page.get("sections") or [] for x in sec["stories"]),
              *(page.get("more") or [])]:
        if not s or not s.get("hook"):
            continue
        items.append({"@type": "ListItem", "position": len(items) + 1,
                      "url": f"https://nerranetwork.com/{s.get('post_url') or s['show_page']}",
                      "name": s["hook"]})
    out["item_list"] = ({
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": "Nerra Network — the newest story from every show",
        "itemListOrder": "https://schema.org/ItemListOrderDescending",
        "numberOfItems": len(items),
        "itemListElement": items,
    } if items else None)
    return out


def _newsroom_episodes(public, now, *, window_days=None):
    """Every public news episode of the last week, for Developing stories.

    Read from each show's committed summaries JSON — the show directory's top
    level, never ``members/`` — with the hook and the digest's own story
    headlines. Nerra Daily (it re-tells every show) and the interview shows
    (a conversation is not a news thread) are left out.
    """
    from engine import landing_test as _lt
    from engine import newsroom as _nr
    from engine.grok_imagine import extract_story_headlines
    from engine.summaries_ssr import _records

    window_days = window_days or _nr.DEVELOPING_WINDOW_DAYS
    today = now.astimezone(_nr.EASTERN).date()
    out = []
    for show in public:
        slug = show["slug"]
        if slug == _lt.EDITION_SLUG or slug in _lt.CONVERSATION_SLUGS:
            continue
        cfg = NETWORK_SHOWS.get(slug) or {}
        if not cfg.get("json_path"):
            continue
        data = _load_json_quiet(ROOT / cfg["json_path"])
        for record in _records(data) if data is not None else []:
            when = _nr.published_at(record)
            st = _nr.stamp(record.get("date"), when, now)
            day = _lt._parse_date(st["day"]) if st["day"] else None
            if day is None or not 0 <= (today - day).days < window_days:
                continue
            content = record.get("content") or ""
            hook = _lt.hook_from_markdown(content)
            heads = extract_story_headlines(content, max_count=14)
            if not hook and not heads:
                continue
            number = _lt._episode_number(record)
            out.append({
                "slug": slug, "show_name": show["name"], "show_page": show["show_page"],
                "brand_color": show.get("brand_color") or "", "day": day, "stamp": st,
                "post_url": _blog_url_for_episode(slug, episode_num=number) if number else "",
                "headlines": ([hook] if hook else []) + heads,
                "lang": "ru" if _lt.is_cyrillic(hook or (heads[0] if heads else "")) else "",
            })
    return out


def _newsroom_corrections(public):
    """Every filed correction on a public show, with its show and article."""
    from engine import corrections as _corr

    rows = []
    for show in public:
        cfg = NETWORK_SHOWS.get(show["slug"]) or {}
        if not cfg.get("json_path"):
            continue
        for c in _corr.load_corrections((ROOT / cfg["json_path"]).parent):
            rows.append({
                **c, "show_name": show["name"], "show_page": show["show_page"],
                "post_url": _blog_url_for_episode(show["slug"], episode_num=c["episode"]),
            })
    return rows


#: Episodes per show in ``api/personal_front.json``: today's, plus two to
#: catch up on.
PERSONAL_FRONT_PER_SHOW = 3


def personal_front_payload(shows, *, gallery_root, now, root=None):
    """The member front page's data: ``api/personal_front.json``.

    My Nerra (account.html) is a static page that lays out the member's own
    lineup as a front page in the browser, so it reads the homepage's own
    story data from a file instead of a second copy of the rules. Per show:
    its name, colour, cover and page, and the newest
    :data:`PERSONAL_FRONT_PER_SHOW` episodes as :func:`engine.landing_test.story_json`
    rows (full hook, the episode's scene, its other headlines, the feed's
    measured duration). A members-only show gets its card fields and no
    episodes: its digests live in ``members/`` and no public file reads
    them. Every Personal show is listed, public or not, so the page can
    draw a card for every show a member can pick.
    """
    from engine import access as _access
    from engine import landing_test as _lt
    from engine import newsroom as _nr
    from engine.interviews import feed_durations as _feed_durations
    from engine.personal_edition import PERSONAL_SHOW_SLUGS
    from engine.publisher import apply_op3_prefix as _op3
    from engine.youtube_index import episode_video_links as _episode_video_links

    root = Path(root) if root else ROOT
    by_slug = {s["slug"]: s for s in shows}
    public = {s["slug"] for s in _english_shows(_public_shows(shows))}
    hub_for = _lt.hub_by_slug([s for s in shows if s["slug"] in public])

    def _audio(url):
        if url.startswith("https://audio.nerranetwork.com/"):
            return _op3(url)
        return url if url.startswith("https://") else ""

    def _post(slug, number):
        return _blog_url_for_episode(slug, episode_num=number) if number else ""

    order = list(PERSONAL_SHOW_SLUGS) + [s["slug"] for s in shows
                                         if s["slug"] in public
                                         and s["slug"] not in PERSONAL_SHOW_SLUGS]
    out_shows = {}
    for slug in order:
        show = by_slug.get(slug)
        cfg = NETWORK_SHOWS.get(slug) or {}
        if show is None:
            continue
        cover = show.get("podcast_image") or ""
        cover_base = cover[:-4] if cover.endswith(".jpg") else ""
        entry = {
            "name": show.get("name") or slug,
            "brand_color": show.get("brand_color") or "#6B47FF",
            "show_page": show.get("show_page") or "",
            "cover_url": cover,
            "cover_webp": f"{cover_base}-400.webp" if cover_base else "",
            "schedule": show.get("schedule") or "",
            "tagline": show.get("tagline") or "",
            "personal": slug in PERSONAL_SHOW_SLUGS,
            "members_only": False,
            # The show's curated subjects (registry picker_tags), so a
            # member's topic finds the shows ON it, not only headlines that
            # happen to use the word (Oct 31 2026: "science" found nothing
            # while the member followed Planetterrian).
            "topics": [str(t).replace("-", " ")
                       for t in ((cfg.get("picker_tags") or {}).get("topics") or [])],
            "stories": [],
        }
        reg = _registry_show_config(slug)
        if reg is not None:
            try:
                entry["members_only"] = bool(_access.is_gated(reg))
            except ValueError:
                entry["members_only"] = True
        if slug not in public or entry["members_only"] or not cfg.get("json_path"):
            out_shows[slug] = entry
            continue
        durations = _feed_durations(root / cfg["rss_file"]) if cfg.get("rss_file") else {}
        # The episode's public videos (a scheduled one is never listed), so
        # My Nerra and the watch page play them inside the page.
        videos = _episode_video_links(root / Path(cfg["json_path"]).parent / "youtube_videos.json",
                                      now=now)
        _slice = gallery_root / f"{slug}.json"
        gallery = _lt.load_gallery_index(gallery_root, slug)
        for record in _lt.recent_records(root / cfg["json_path"], PERSONAL_FRONT_PER_SHOW):
            story = _lt.build_story(
                show, record, blog_url_for=_post, audio_url_for=_audio,
                gallery=gallery, hub=hub_for.get(slug),
                prompts_for=(lambda n, d, _p=_slice, _s=slug:
                             _lt.scene_prompts(_p, _s, n, d)))
            if story is None:
                continue
            story["stamp"] = _nr.stamp(record.get("date"), _nr.published_at(record), now)
            row = _lt.story_json(story, record=record,
                                 duration_s=durations.get(story.get("episode_num")),
                                 show_dir=root / Path(cfg["json_path"]).parent)
            try:
                links = videos.get(int(story.get("episode_num") or 0)) or {}
            except (TypeError, ValueError):
                links = {}
            row["videos"] = {k: v for k, v in links.items() if k in ("long", "short")}
            entry["stories"].append(row)
        out_shows[slug] = entry
    return {
        "generated_at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "per_show": PERSONAL_FRONT_PER_SHOW,
        "shows": out_shows,
    }


def developing_json(developing):
    """The front page's Developing stories as plain rows for a reader that is
    not the template (the iOS app, Dec 22 2026): the SAME threads
    :func:`engine.newsroom.developing_stories` found for the page, so the
    app never runs a second matcher. Each row: ``days``, ``shows`` (names),
    ``latest`` and ``earlier`` tellings as ``{headline, url, show_name, day,
    iso}``. ``url`` is the episode article or ''. Nothing here is written by
    a model and nothing is clipped."""
    def _telling(t):
        stamp = t.get("stamp") or {}
        return {"headline": str(t.get("headline") or ""),
                "url": str(t.get("url") or ""),
                "show_name": str(t.get("show_name") or ""),
                "day": str(stamp.get("day") or ""),
                "iso": str(stamp.get("iso") or "")}
    rows = []
    for thread in developing or []:
        latest = thread.get("latest") or {}
        if not latest.get("headline"):
            continue
        rows.append({
            "days": int(thread.get("days") or 0),
            "shows": [str(s.get("name") or "") for s in thread.get("shows") or [] if s.get("name")],
            "latest": _telling(latest),
            "earlier": [_telling(t) for t in thread.get("earlier") or [] if t.get("headline")],
        })
    return rows


def write_personal_front(shows, *, gallery_root, now, output_dir=None, developing=None):
    """Write ``api/personal_front.json`` and the watch page built from the
    same rows; never raises (a member page's data is never worth the
    homepage).

    *developing* (Dec 22 2026) is the homepage's own Developing stories
    list; when the homepage build passes it, the file carries it as
    ``developing`` (:func:`developing_json`) so the app shows the threads
    the front page shows. A caller that passes nothing writes no key."""
    try:
        payload = personal_front_payload(shows, gallery_root=gallery_root, now=now)
        if developing is not None:
            payload["developing"] = developing_json(developing)
        out = (Path(output_dir) if output_dir else ROOT) / "api" / "personal_front.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        # Oct 31 2026: a third of the day's rewrites changed only
        # generated_at (a full 90 KB one-line diff and a watch.html rewrite
        # each time). Same rows, same files.
        try:
            before = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            before = None
        if isinstance(before, dict) and {k: v for k, v in before.items() if k != "generated_at"} \
                == {k: v for k, v in payload.items() if k != "generated_at"}:
            print(f"{out} unchanged; not rewritten")
            return out
        out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
                       encoding="utf-8")
        print(f"Wrote {out}")
    except Exception as exc:  # noqa: BLE001
        print(f"::warning::api/personal_front.json not written: {exc}")
        return None
    try:
        generate_watch_page(payload=payload, output_dir=output_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"::warning::watch.html not written: {exc}")
    return out


#: Watch page: at most this many Shorts and this many full episodes.
WATCH_PAGE_MAX_SHORTS = 24
WATCH_PAGE_MAX_LONGS = 24


def watch_page_rows(payload):
    """``(shows_with_video, shorts, longs)`` from the personal_front rows.

    Newest first by the story stamp; one row per video (an episode with a
    Short and a long-form appears in both lists). Only ``https://`` YouTube
    URLs the index recorded are used, and a scheduled video never reaches
    the payload (engine.youtube_index.episode_video_links)."""
    shows_with_video, shorts, longs = [], [], []
    for slug, entry in (payload or {}).get("shows", {}).items():
        has = False
        for st in entry.get("stories") or []:
            vids = st.get("videos") or {}
            stamp = st.get("stamp") or {}
            row = {
                "slug": slug, "show_name": entry.get("name") or slug,
                "brand_color": entry.get("brand_color") or "#6B47FF",
                "hook": st.get("hook") or "", "post_url": st.get("post_url") or "",
                "image_url": st.get("image_url") or st.get("cover_webp") or entry.get("cover_webp") or "",
                "when": stamp.get("label") or st.get("date") or "",
                "iso": stamp.get("iso") or st.get("date_raw") or "",
                "minutes": max(1, round((st.get("duration_s") or 0) / 60)) if st.get("duration_s") else None,
            }
            for kind, bucket in (("short", shorts), ("long", longs)):
                url = str(vids.get(kind) or "")
                if url.startswith("https://www.youtube.com/") or url.startswith("https://youtu.be/"):
                    bucket.append({**row, "url": url})
                    has = True
        if has:
            shows_with_video.append({"slug": slug, "name": entry.get("name") or slug,
                                     "brand_color": entry.get("brand_color") or "#6B47FF"})
    shorts.sort(key=lambda r: r["iso"], reverse=True)
    longs.sort(key=lambda r: r["iso"], reverse=True)
    return shows_with_video, shorts[:WATCH_PAGE_MAX_SHORTS], longs[:WATCH_PAGE_MAX_LONGS]


_ASSET_VERSIONS: dict = {}


def _asset_version(rel: str) -> str:
    """``rel`` with ``?v=<8 hex of its bytes>`` (``rel`` alone when missing)."""
    rel = str(rel)
    if rel not in _ASSET_VERSIONS:
        try:
            digest = hashlib.sha1((ROOT / rel).read_bytes()).hexdigest()[:8]
            _ASSET_VERSIONS[rel] = f"{rel}?v={digest}"
        except OSError:
            _ASSET_VERSIONS[rel] = rel
    return _ASSET_VERSIONS[rel]


def generate_watch_page(*, payload=None, dry_run=False, output_dir=None, now=None):
    """Generate /watch.html — every show's newest public videos, played in
    the page (Oct 28 2026). ``payload`` is the personal_front payload the
    homepage build just wrote; without one it is built here."""
    if payload is None:
        now = now or datetime.now(timezone.utc)
        payload = personal_front_payload(
            _build_all_shows_list(), gallery_root=ROOT / "site" / "data" / "gallery", now=now)
    shows_with_video, shorts, longs = watch_page_rows(payload)
    env = _get_jinja_env()
    ctx = _member_page_context(
        "Watch: today's episodes and Shorts | Nerra Network",
        "Every Nerra Network show's newest full episodes and Shorts in one place, "
        "played right on the page.",
        "https://nerranetwork.com/watch.html")
    ctx.update({"shows_with_video": shows_with_video, "shorts": shorts, "longs": longs,
                "theme_color": "", "og_image": ""})
    html = env.get_template("watch_page.html.j2").render(**ctx)
    out_path = (Path(output_dir) if output_dir else ROOT) / "watch.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def generate_add_feed_page(*, dry_run=False, output_dir=None):
    """Generate /add.html — put a Nerra Personal feed into a podcast app
    (Oct 28 2026). The token arrives in the URL fragment; noindex, never in
    the sitemap."""
    env = _get_jinja_env()
    ctx = _member_page_context("Add your edition to a podcast app | Nerra Network",
                               "Add your private Nerra Personal feed to your podcast app in one tap.",
                               "")
    ctx.update({"theme_color": "", "og_image": ""})
    html = env.get_template("add_feed_page.html.j2").render(**ctx)
    out_path = (Path(output_dir) if output_dir else ROOT) / "add.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def generate_offline_page(*, dry_run=False, output_dir=None):
    """Generate /offline.html — the installed app's page for a dead
    connection (sw.js serves it when a page has no saved copy)."""
    env = _get_jinja_env()
    ctx = _member_page_context("You're offline | Nerra Network",
                               "This page isn't saved on this device yet.", "")
    ctx["theme_color"] = ""
    html = env.get_template("offline_page.html.j2").render(**ctx)
    out_path = (Path(output_dir) if output_dir else ROOT) / "offline.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def generate_app_page(*, dry_run=False, output_dir=None):
    """Generate /app.html (Oct 29 2026): the Nerra app (this site on a Home
    Screen or Dock), what it does and how to add it on each device."""
    env = _get_jinja_env()
    ctx = _member_page_context(
        "Get the Nerra app | Nerra Network",
        "Add Nerra to your Home Screen: one tap to today's stories, the player on "
        "your lock screen, your own shows and edition a tab away. Free, no app store.",
        "app.html")
    html = env.get_template("app_page.html.j2").render(**ctx)
    out_path = (Path(output_dir) if output_dir else ROOT) / "app.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def generate_network_page(*, dry_run=False, output_dir=None, all_shows=None,
                          gallery_dir=None, now=None):
    """Write the homepage, ``index.html``: the network as a news front page.

    Promoted from the Oct 17 2026 landing test on Oct 18 2026. ``output_dir``
    renders into a scratch tree (tests); ``all_shows`` overrides the registry
    list (tests: ``[]`` is the no-stories state); ``gallery_dir`` points at a
    scratch gallery index directory; ``now`` fixes the build clock (every
    timestamp, "Today" marker and freshness rule reads it). Every link is
    resolved against the repo root, which is where the page is served from.
    Design notes: docs/landing_test.md (v1-v3).
    """
    from engine import landing_test as _lt
    from engine import newsroom as _nr
    from engine import topic_hubs as _hubs
    from engine.publisher import apply_op3_prefix as _op3

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    shows = _build_all_shows_list() if all_shows is None else list(all_shows)
    # Every free show counts in the promise ("N free shows"); the PAGE reads
    # English shows only (Oct 18 2026). The Russian shows and their
    # headlines had run in the stories, the grid, the picker and the About
    # text of the English front page; they belong to the Russian hub
    # (ru/index.html), which the header's Language menu and the "In other
    # languages" chips point at.
    public_all = _public_shows(shows)
    public = _english_shows(public_all)
    gallery_root = (Path(gallery_dir) if gallery_dir
                    else ROOT / "site" / "data" / "gallery")
    hub_for = _lt.hub_by_slug(public)

    def _audio(url):
        if url.startswith("https://audio.nerranetwork.com/"):
            return _op3(url)
        return url if url.startswith("https://") else ""

    def _post(slug, number):
        return _blog_url_for_episode(slug, episode_num=number) if number else ""

    stories, edition, today_new = [], None, 0
    for show in public:
        cfg = NETWORK_SHOWS.get(show["slug"]) or {}
        record = _lt.latest_record(ROOT / cfg.get("json_path", "")) \
            if cfg.get("json_path") else None
        if record is None:
            continue
        digest_text = ""
        if not _lt.hook_from_markdown(record.get("content") or ""):
            # The interview shows' records carry a summary, not the digest;
            # their hook lives in the committed digest .md. Top level of the
            # show directory only — never members/.
            num = _lt._episode_number(record)
            if isinstance(num, int):
                for md in sorted((ROOT / cfg["json_path"]).parent.glob(
                        f"*Ep{num:03d}_*.md")):
                    digest_text = md.read_text(encoding="utf-8", errors="replace")
                    break
        _slice = gallery_root / f"{show['slug']}.json"
        story = _lt.build_story(
            show, record, blog_url_for=_post, audio_url_for=_audio,
            gallery=_lt.load_gallery_index(gallery_root, show["slug"]),
            hub=hub_for.get(show["slug"]), digest_text=digest_text,
            # Build-time only: the scene prompts pick which of the episode's
            # scenes depicts the headline. None of it is written to the page.
            prompts_for=(lambda n, d, _p=_slice, _s=show["slug"]:
                         _lt.scene_prompts(_p, _s, n, d)))
        if story is None:
            continue
        # When it went out: the summary record's own time (ET), never the
        # feed pubDate (every item carries 08:00 UTC).
        story["stamp"] = _nr.stamp(record.get("date"), _nr.published_at(record), now)
        if story["stamp"]["is_today"]:
            today_new += 1
        if show["slug"] == _lt.EDITION_SLUG:
            edition = story
        elif show["slug"] in _lt.CONVERSATION_SLUGS:
            # The interviews have their own section (the site's strongest
            # web draw), so they do not also run as news stories.
            continue
        else:
            stories.append(story)

    try:
        _index = _hubs.load_search_index()
        live_hubs = ([c["hub"]["id"] for c in _hubs.renderable_hubs(shows, _index)]
                     if _index else [])
    except Exception:  # noqa: BLE001 — a hub link is never worth a build
        live_hubs = []

    ranked = _rank_shows_by_audience(public)
    from engine import brand as _brand
    page = _lt.assemble(stories, audience_order=[s["slug"] for s in ranked],
                        live_hub_ids=live_hubs,
                        flagships=_brand.FLAGSHIP_SHOW_SLUGS)
    page["today_new"] = today_new

    popular_episodes = []
    if all_shows is None:
        public_slugs = {s["slug"] for s in public}
        for ep in _load_popular_episodes():
            if ep.get("show_slug") not in public_slugs:
                continue
            # Re-resolved here: the committed file carries a precomputed
            # blog_url, and only this helper knows a redirect stub is not
            # an article.
            ep = dict(ep)
            ep["blog_url"] = _blog_url_for_episode(
                ep.get("show_slug") or "", title=ep.get("title") or "")
            # The committed list carries the clipped FEED title ("…with…",
            # or "SpaceX Daily - Episode 125 - October 09, 2026"); the
            # episode's own hook is in its summaries record.
            _num = _lt.episode_number_from_title(ep.get("title") or "")
            _cfg = NETWORK_SHOWS.get(ep.get("show_slug") or "") or {}
            _rec = (_lt.record_by_number(ROOT / _cfg["json_path"], _num)
                    if _num and _cfg.get("json_path") else None)
            ep["title"] = (_lt.hook_from_markdown((_rec or {}).get("content") or "")
                           or _lt.strip_episode_label(ep.get("title") or ""))
            # Oct 28 2026: a week-old headline ("…when earnings land
            # Tuesday") printed with no date read as today's news; each row
            # now says when its episode went out.
            try:
                _d = datetime.strptime(str((_rec or {}).get("date") or "")[:10], "%Y-%m-%d")
                ep["date_label"] = f"{_d.strftime('%b')} {_d.day}"
            except ValueError:
                ep["date_label"] = ""
            popular_episodes.append(ep)

    # Newsletter social proof — fed by the nightly Buttondown stats fetch.
    # Hidden below the threshold so a small number never reads as
    # anti-proof; rounded down to the nearest 10. Not rendered on the
    # homepage since the Oct 9 Soft-only pass (the form it rode on left /);
    # supplied so a later surface can read it.
    newsletter_subscriber_count = None
    try:
        _count = (_load_json_quiet(ROOT / "api" / "buttondown_stats.json")
                  or {}).get("subscriber_count")
        if isinstance(_count, int) and _count >= MIN_SOCIAL_PROOF_SUBSCRIBERS:
            newsletter_subscriber_count = (_count // 10) * 10
    except Exception as e:  # noqa: BLE001
        print(f"Warning: could not load newsletter stats: {e}")

    # ---- Newsroom signals (engine/newsroom.py) ---------------------------
    # The strip comes first: the dashboards card reads its TSLA quote.
    markets = _nr.market_strip(
        mag7=_load_json_quiet(ROOT / "api" / "mag7_quotes.json"),
        spcx=_load_json_quiet(ROOT / "api" / "spcx.json"),
        tsla=_load_json_quiet(ROOT / "api" / "tsla.json"),
        launches=_load_json_quiet(ROOT / "api" / "spacex_launches.json"),
        now=now) if public else {"quotes": [], "groups": [], "launch": None}

    v2 = _front_page_sections(shows, public, ranked, page, edition=edition,
                              live_hubs=live_hubs, gallery_root=gallery_root,
                              markets=markets, now=now)

    try:
        developing = _nr.developing_stories(_newsroom_episodes(public, now), now)
    except Exception as exc:  # noqa: BLE001 — a front-page rail is never worth a build
        print(f"Warning: developing stories unavailable: {exc}")
        developing = []
    # The flagship band: each flagship's own market line, the next launch on
    # SpaceX, and the data pages that exist for it (a link only to a file).
    _shows_by_slug = {sh["slug"]: sh for sh in public}
    for f in page.get("flagships") or []:
        ticker = _nr.SHOW_TICKERS.get(f["slug"])
        f["quote"] = next((q for q in markets.get("quotes") or []
                           if q.get("symbol") == ticker), None) if ticker else None
        f["launch"] = markets.get("launch") if f["slug"] == "spacex" else None
        # The card says what the show covers, the same way for both: the
        # registry meta description (Tesla's hero line is a slogan).
        _sh = {**(NETWORK_SHOWS.get(f["slug"]) or {}), **(_shows_by_slug.get(f["slug"]) or {})}
        f["tagline"] = re.sub(r"\s*Free to listen\.?$", "",
                              _sh.get("meta_description") or "").strip() \
            or _sh.get("hero_tagline") or _sh.get("tagline") or ""
        base = f["show_page"][:-5] if f["show_page"].endswith(".html") else ""
        f["links"] = [{"label": label, "url": url} for label, url in (
            ("Dashboard", f"{base}-dashboard.html"),
            ("Story tracker", f"{base}-narrative.html"),
            ("All episodes", f["show_page"]),
        ) if base and (ROOT / url).is_file()]
        # Nov 10 2026 (growth review): SpaceX Daily and Tesla Shorts Time are
        # ~45% of the network's downloads, and the card offered no way to
        # follow either where people listen. One link per app the show is
        # really on (a resolved URL only), the YouTube one opening the
        # channel's subscribe dialog.
        _apple = _apple_links_for(f["slug"], _sh.get("apple_podcasts_url"))
        _follow = [
            ("Apple Podcasts", _apple.get("apple_podcasts_url") or ""),
            ("Spotify", _spotify_url_for(f["slug"], _sh.get("spotify_url"))),
        ]
        # Both flagships publish to the English channel (YOUTUBE_ENABLED_SHOWS).
        from engine.video_metadata import channel_subscribe_url
        _follow.append(("YouTube", channel_subscribe_url("en")))
        f["follow"] = [{"label": label, "url": url} for label, url in _follow if url]
    corrections = _nr.recent_corrections(_newsroom_corrections(public))
    schedule = _nr.todays_schedule(now) if public else []
    if not _nr.schedule_is_clean(schedule):
        schedule = []

    org_ld = {
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": "Nerra Network",
        "url": "https://nerranetwork.com",
        "description": (
            "Independent news and podcast network: free shows on AI, Tesla, "
            "SpaceX, investing, world news, space, science and more, every "
            "claim checked against its source. Produced in Vancouver, Canada."),
        # Nov 3 2026: the accounts that exist (network_social_sameas fed only
        # about.html) and the wordmark PNG as an ImageObject — the SVG icon
        # string was not a logo a search engine reads.
        "logo": _blog.publisher_logo_ld(),
        "sameAs": network_social_sameas(),
        "hasPart": [
            {k: v for k, v in {
                "@type": "PodcastSeries",
                "name": s["name"],
                "description": s.get("description_long") or s.get("tagline") or "",
                "webFeed": (f"https://nerranetwork.com/{s['rss_file']}"
                            if s.get("has_feed") and s.get("rss_file") else ""),
                "image": f"https://nerranetwork.com/{s['podcast_image']}"
                         if s.get("podcast_image") else "",
                "url": f"https://nerranetwork.com/{s['show_page']}",
            }.items() if v}
            for s in ranked
        ],
    }
    website_ld = {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": "Nerra Network",
        "url": "https://nerranetwork.com/",
        "inLanguage": "en",
        "publisher": {"@type": "Organization", "name": "Nerra Network",
                      "url": "https://nerranetwork.com"},
    }

    _home_title, _home_meta = SEO_PAGE_COPY["index.html"]
    from engine import brand as _brand_home
    # Count-free alt: the share-card manifest still carries a numbered
    # promise (engine/share_cards.py — Patrick's pipeline); override here
    # so /'s og/twitter image alt matches the hero.
    _home_og_alt = (
        f"Nerra Network: {_brand_home.NETWORK_TAGLINE} "
        f"{_brand_home.network_promise_visitor()} "
        "Featuring SpaceX Daily and Tesla Shorts Time.")
    # Christmas 2026 (Dec 13 2026, Patrick): the studio's gift guide and its
    # 12 days of Christmas on planetterrian.com. Built only before the advent
    # offers end (January 6, 2027, Vancouver time); the page's own script
    # drops the card from a visitor's browser at the same moment, in case no
    # homepage build runs that day. Links follow convention v1 through
    # engine.funnel (pv_x_nerra_christmas). Delete after January 6, 2027.
    from engine.funnel import cross_brand_link as _xlink
    _xmas_until = datetime(2027, 1, 7, 8, 0, tzinfo=timezone.utc)
    christmas = None
    if now < _xmas_until:
        christmas = {
            "until": _xmas_until.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "guide": _xlink("https://planetterrian.com/christmas", "planetterrian",
                            medium="house_ad", placement="home_banner", push="christmas"),
            "advent": _xlink("https://planetterrian.com/christmas#advent", "planetterrian",
                             medium="house_ad", placement="home_banner_advent", push="christmas"),
        }
        if not (christmas["guide"] and christmas["advent"]):
            christmas = None
    context = {
        "path_prefix": "",
        "page_title": _home_title,
        "page_description": _home_meta,
        "meta_description": _home_meta,
        "meta_keywords": "news podcast network, daily podcasts, Nerra Network, Tesla, SpaceX, AI, markets, world news, space, science",
        "theme_color": "#6B47FF",
        # The network share card (engine/share_cards.py via base.html.j2): a
        # front page shared anywhere is recognised by its brand, not by
        # whichever AI scene led today. Each story's own post carries its
        # episode card.
        "og_image": "",
        "og_image_alt": _home_og_alt,
        # Bare origin, not /index.html: inbound links, the CNAME and the
        # hreflang tags all resolve to "/" (Sep 2026 review).
        "canonical_url": f"{GITHUB_RAW}/",
        "rss_url": "network.rss",
        "emit_bilingual_hreflang": True,
        "show_color": "",
        "show_color_dark": "",
        # The nav and footer list the whole registry like every page; the
        # page body reads only the public shows.
        "all_shows": shows,
        # Most-listened first (generate_html._rank_shows_by_audience).
        "ranked_shows": ranked,
        "public_show_count": len(public_all),
        "total_episodes": _count_total_episodes(),
        # Computed, not typed (the language registry is the one count).
        "listening_language_count": len(_listening_languages()),
        "page": page,
        "edition": edition,
        "member_specials": _specials_context_rows(),
        "popular_episodes": popular_episodes,
        "newsletter_subscriber_count": newsletter_subscriber_count,
        "masthead": _nr.masthead(now, _nr.newest_story_time(
            page.get("lead"), page.get("flagships") or [], page.get("top") or [],
            page.get("latest") or [])),
        "developing": developing,
        "markets": markets,
        # Oct 19 2026: the strip and the Latest ticker update on the page.
        "live_ticker": {"markets_api": _nr.LIVE_MARKETS_API,
                        "quotes_every_s": _nr.LIVE_QUOTES_REFRESH_S,
                        "headlines_every_s": _nr.LIVE_HEADLINES_REFRESH_S},
        "corrections": corrections,
        "schedule": schedule,
        "org_ld": org_ld,
        "website_ld": website_ld,
        # Homepage Soft-only (Oct 2026): the Soft Personal band is the email
        # ask; suppress the footer per-show newsletter form but keep the
        # Personal sample link. Every other page leaves this unset/false.
        "suppress_footer_newsletter_form": True,
        # Oct 28 2026: the For you band's show picker — the Personal lineup's
        # public shows (a members-only desk is picked inside My Nerra).
        "picker_shows": [s for s in _personal_shows_list() if not s["access_note"]],
        "christmas": christmas,
        **v2,
    }
    html = _get_jinja_env().get_template("network_page.html.j2").render(**context)
    out_path = (Path(output_dir) / "index.html" if output_dir else ROOT / "index.html")
    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(html):,} bytes)")
        return None
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path} ({len(html):,} bytes)")
    # Oct 28 2026: My Nerra lays out each member's own lineup from the same
    # story data, refreshed with every homepage build.
    write_personal_front(shows, gallery_root=gallery_root, now=now,
                         output_dir=output_dir, developing=developing)
    return out_path


def generate_topic_hub_pages(*, dry_run=False, output_dir=None):
    """Render ``topics/index.html`` + one page per topic hub that has depth.

    Returns the list of site-relative paths written (empty when the index is
    unusable), so the sitemap and the caller can both see what exists.
    """
    from engine import topic_hubs as _hubs

    index = _hubs.load_search_index()
    if index is None or not index.get("episodes"):
        print(
            "::warning::topic hubs skipped: site/data/search-index.json is "
            "missing or empty. Run scripts/build_search_index.py (after "
            "scripts/backfill_content_lake.py) first — writing hubs from an "
            "empty index would publish pages with no episodes on them.",
            file=sys.stderr,
        )
        return []

    all_shows = _build_all_shows_list()
    contexts = _hubs.renderable_hubs(all_shows, index)
    if not contexts:
        print("::warning::topic hubs skipped: no hub cleared "
              f"MIN_EPISODES_FOR_HUB={_hubs.MIN_EPISODES_FOR_HUB}",
              file=sys.stderr)
        return []

    env = _get_jinja_env()
    base = Path(output_dir) if output_dir else ROOT
    out_dir = base / _hubs.HUB_DIR
    written = []

    template = env.get_template("topic_hub.html.j2")
    for ctx in contexts:
        hub = ctx["hub"]
        others = [c["hub"] for c in contexts if c["hub"]["id"] != hub["id"]]
        html = template.render(
            path_prefix="../",
            page_title=f"{hub['title']} | Nerra Network",
            page_description=hub["meta_description"],
            meta_description=hub["meta_description"],
            meta_keywords=hub["keywords"],
            theme_color="#6B47FF",
            og_image="",
            canonical_url=f"https://nerranetwork.com/{_hubs.hub_page_path(hub['id'])}",
            show_color="",
            show_color_dark="",
            all_shows=all_shows,
            hub=hub,
            shows=ctx["shows"],
            episodes=ctx["episodes"],
            # Dec 8 2026: the episodes the hub lists, as its ItemList.
            schema_items=[{"name": e.get("title"), "url": e.get("url")}
                          for e in ctx["episodes"]],
            episode_total=ctx["episode_total"],
            other_hubs=others,
        )
        path = out_dir / f"{hub['id']}.html"
        if dry_run:
            print(f"[dry-run] Would write {path}")
        else:
            out_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
        written.append(_hubs.hub_page_path(hub["id"]))

    description = (
        "Every Nerra Network show grouped by subject: AI, space, markets, "
        "Tesla, science, health, climate, world news and more. Free, "
        "with sources named."
    )
    index_html = env.get_template("topics_index.html.j2").render(
        path_prefix="../",
        page_title="Browse podcasts by topic | Nerra Network",
        page_description=description,
        meta_description=description,
        meta_keywords=(
            "podcast topics, AI podcast, space podcast, investing podcast, "
            "science podcast, news podcast, Nerra Network"
        ),
        theme_color="#6B47FF",
        og_image="",
        canonical_url=f"https://nerranetwork.com/{_hubs.HUB_DIR}/index.html",
        show_color="",
        show_color_dark="",
        all_shows=all_shows,
        hubs=contexts,
        schema_items=[{"name": c["hub"]["title"],
                       "url": _hubs.hub_page_path(c["hub"]["id"])}
                      for c in contexts],
        alternatives=_hubs.alternatives_for_thin_hubs(all_shows, index),
    )
    index_path = out_dir / "index.html"
    if dry_run:
        print(f"[dry-run] Would write {index_path}")
    else:
        out_dir.mkdir(parents=True, exist_ok=True)
        index_path.write_text(_strip_lone_surrogates(index_html), encoding="utf-8")
    written.append(f"{_hubs.HUB_DIR}/index.html")

    if not dry_run:
        print(f"Wrote {len(written)} topic page(s) to {out_dir}")
    return written


def generate_llms_txt(*, dry_run=False):
    """Write ``/llms.txt`` — what this network is, for an answer engine.

    ``robots.txt`` already draws the line this network chose: the TRAINING
    crawlers (GPTBot, ClaudeBot, CCBot, Google-Extended …) are disallowed while
    the RETRIEVAL ones (OAI-SearchBot, ChatGPT-User, PerplexityBot, Claude-Web)
    are welcome. Retrieval was already working with no help at all —
    chatgpt.com sent 4 of the site's 243 sessions in the 28 days to
    2026-09-17, against 20 from Google — so it is worth telling those crawlers
    what they are looking at instead of making them infer it from 1,880 dated
    news posts.

    Plain text, stable headings, absolute URLs, and no marketing: an answer
    engine quoting this should end up saying something true.
    """
    from engine.brand import (
        MIRA_FIRST_CLAIM, MIRA_FIRST_CLAIM_BASIS, MIRA_SHORT_DESCRIPTION,
    )

    shows = _build_all_shows_list()
    base = "https://nerranetwork.com"

    from engine.brand import SPONSOR_POLICY_SUMMARY as _SPONSOR_POLICY_SUMMARY

    lines = [
        "# Nerra Network",
        "",
        # Count only shows a listener can actually play (Sep 2026): a
        # pre-launch show has a page but no feed, and an answer engine
        # quoting this count should say something true.
        f"> An independent podcast network of "
        f"{sum(1 for s in shows if s.get('has_feed', True))} shows, "
        "produced in Vancouver, Canada. Every episode is written, narrated and "
        "illustrated by AI under human editorial ownership, and every episode "
        "says so.",
        "",
        "## What to know",
        "",
        "- Free: every episode, every show. Nerra "
        f"Personal ({base}/join.html) is an optional paid membership.",
        f"- Sponsors: {_SPONSOR_POLICY_SUMMARY} Policy: {base}/sponsor.html",
        f"- {MIRA_SHORT_DESCRIPTION}",
        f"- {MIRA_FIRST_CLAIM} {MIRA_FIRST_CLAIM_BASIS}",
        "- How it is made, and what a human does and does not check, is stated "
        f"in full at {base}/ai-disclosure.html — including that no person "
        "reads every episode before it publishes.",
        "- Sources: episodes carry a public claim ledger. A statement the check "
        "cannot confirm is published with its status marked, not removed and "
        "not softened. "
        f"Method: {base}/editorial.html",
        "- Languages: English, plus French and Russian dubs and two "
        "Russian-original shows.",
        "",
        "## Start here",
        "",
        f"- [Start Here — pick a show]({base}/start-here.html)",
        f"- [All shows]({base}/index.html#shows)",
        f"- [Mira, the network's AI host]({base}/mira.html)",
        f"- [Browse by topic]({base}/topics/index.html)",
        f"- [How to listen]({base}/how-to-listen.html)",
        f"- [Every episode, as articles]({base}/blog/index.html)",
        f"- [AI disclosure]({base}/ai-disclosure.html)",
        f"- [Editorial process]({base}/editorial.html)",
        f"- [Press kit]({base}/press.html)",
        f"- [Nerra Personal]({base}/join.html)",
        f"- [Books]({base}/books.html)",
        f"- [Image gallery, CC BY-SA 4.0]({base}/gallery.html)",
        f"- [Public data and dashboards]({base}/data.html)",
        "",
        "## Shows",
        "",
    ]
    for show in shows:
        tagline = (show.get("tagline") or show.get("description") or "").strip()
        schedule = (show.get("schedule") or "").strip()
        suffix = f" ({schedule})" if schedule else ""
        if show.get("has_feed") is False:
            suffix += " — launching soon, no episodes yet"
        lines.append(
            f"- [{show['name']}]({base}/{show['show_page']}){suffix}"
            + (f" — {tagline}" if tagline else "")
        )
    lines += [
        "",
        "## Contact",
        "",
        "- hello@nerranetwork.com (general), press@nerranetwork.com (media)",
        f"- X: {NETWORK_SOCIAL['x']['handle']} — {NETWORK_SOCIAL['x']['url']}",
        "",
    ]

    text = "\n".join(lines)
    out_path = ROOT / "llms.txt"
    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(text)} bytes)")
        return text
    out_path.write_text(text, encoding="utf-8")
    print(f"Wrote {out_path} ({len(text)} bytes)")
    return text


# ---------------------------------------------------------------------------
# Crawl / indexing helpers (Oct 22 2026)
# ---------------------------------------------------------------------------
#
# Google indexes ~1.7K of this site and sends ~14 organic sessions/month;
# Search Console also holds hundreds of "Crawled – currently not indexed"
# rows. These helpers concentrate crawl budget on show hubs and fresh
# episodes, and give episode pages same-show internal links so older posts
# are reachable without depending on deep archive page N.

#: Deep blog-archive pages (page 3+) are thin card lists. Keep them
#: crawlable (``follow``) so Google can discover the posts they list, but
#: do not ask for them to rank — and do not put them in the sitemap.
BLOG_ARCHIVE_NOINDEX_FROM_PAGE = 3

#: Thin utility surfaces that should not compete for crawl budget.
#: Still linked from the site; just not advertised in sitemap.xml.
#: Funnel landers ``join.html`` and ``personal-interest.html`` stay IN the
#: sitemap — they are intentional indexed entry points (Oct 22 2026).
#: ``age-of-ai-apply.html`` and ``nerra-voices-apply.html`` also stay IN
#: the sitemap on purpose: they are application / sign-up landing pages
#: Patrick wants indexed (guest-acquisition surfaces for the interview
#: shows). Do not re-add them here.
SITEMAP_EXCLUDE_UTILITIES = frozenset({
    "support.html",
    "player.html",
})


def more_from_show_episodes(slug: str, episode_num: int, *, limit: int = 5):
    """Nearest same-show episode posts for a "More from <show>" block.

    Picks up to *limit* committed ``blog/<slug>/ep*.html`` neighbours by
    absolute episode distance (never the current episode, never a redirect
    stub). Returns dicts the blog_post template can render without any
    engine.blog change.
    """
    try:
        ep_num = int(episode_num)
    except (TypeError, ValueError):
        return []
    if limit <= 0 or not slug:
        return []

    blog_dir = ROOT / "blog" / slug
    if not blog_dir.is_dir():
        return []

    candidates: list[tuple[int, int, Path]] = []  # (|delta|, -ep, path)
    for ep_file in blog_dir.glob("ep*.html"):
        m = re.fullmatch(r"ep(\d{3})", ep_file.stem)
        if not m:
            continue
        other = int(m.group(1))
        if other == ep_num:
            continue
        if _is_redirect_stub(ep_file):
            continue
        candidates.append((abs(other - ep_num), -other, ep_file))

    candidates.sort()
    out = []
    for _, neg_ep, ep_file in candidates[:limit]:
        other = -neg_ep
        title = f"Episode {other}"
        try:
            head = ep_file.read_text(encoding="utf-8", errors="ignore")[:8000]
        except OSError:
            head = ""
        tm = re.search(r"<title>(.*?)</title>", head, re.S)
        if tm:
            raw = re.sub(r"\s+", " ", tm.group(1)).strip()
            # Titles look like "Hook… — EpN | Show Name"; keep the hook side.
            raw = re.split(r"\s+[—–-]\s+Ep\d+", raw, maxsplit=1)[0].strip()
            if raw:
                title = raw
        out.append({
            "episode_num": other,
            "title": title,
            "url": f"ep{other:03d}.html",
        })
    return out


def blog_archive_page_number(name: str) -> int | None:
    """``page3.html`` → 3; ``index.html`` / anything else → None."""
    m = re.fullmatch(r"page(\d+)\.html", str(name))
    return int(m.group(1)) if m else None


def sitemap_should_include_blog_archive_page(name: str) -> bool:
    """Page 1 is ``index.html``; page 2 stays in the sitemap; page 3+ do not."""
    num = blog_archive_page_number(name)
    if num is None:
        return True
    return num < BLOG_ARCHIVE_NOINDEX_FROM_PAGE


def generate_sitemap(*, dry_run=False, out=None):
    """Write sitemap.xml. *out* overrides the destination (tests only —
    do not regenerate the committed file outside the pipeline; see the
    sitemap landmine in CLAUDE.md).

    Oct 22 2026 crawl pass: show hubs and newest episodes first; deep
    archive pages (page 3+, which are ``noindex,follow``) and thin
    utility surfaces stay out.

    Oct 28 2026 lastmod pass: every ``lastmod`` is derived from working-
    tree *content*, never file mtime and never the build clock. The
    finalize job rewrites generated HTML daily, so mtime/today stamped
    every non-episode URL with the build date forever. Episode pages
    keep ``datePublished`` from JSON-LD; show hubs / summaries / blog
    indexes / page-N archives take the newest episode's datePublished;
    narrative trackers parse ``Last updated YYYY-MM-DD``; claims pages
    take the newest ISO date printed on the page; everything else omits
    ``<lastmod>`` entirely. Do not simplify episode lastmod back to
    mtime (docs/session_2026-07-28.md).
    """
    from xml.sax.saxutils import escape as _esc
    from datetime import datetime, timezone
    from engine.show_memory import get_config as _sm_get_config

    base = "https://nerranetwork.com"
    _dp_re = re.compile(r'"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})')
    _ep_num_re = re.compile(r"^ep(\d+)\.html$", re.I)
    _narr_updated_re = re.compile(r"Last updated\s+(\d{4}-\d{2}-\d{2})")
    _iso_date_re = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")

    # Per-slug cache: each show's highest-numbered episode is read once.
    _show_newest_cache: dict[str, str] = {}

    def _show_newest_episode_date(slug: str) -> str:
        """Newest datePublished among blog/<slug>/ep*.html (by ep number)."""
        if slug in _show_newest_cache:
            return _show_newest_cache[slug]
        show_dir = ROOT / "blog" / slug
        best_num = -1
        best_file = None
        if show_dir.is_dir():
            for ep_file in show_dir.glob("ep*.html"):
                m = _ep_num_re.match(ep_file.name)
                if not m:
                    continue
                num = int(m.group(1))
                if num > best_num:
                    best_num = num
                    best_file = ep_file
        date = ""
        if best_file is not None:
            try:
                head = best_file.read_text(encoding="utf-8", errors="ignore")[:20000]
            except Exception:
                head = ""
            m = _dp_re.search(head)
            if m:
                date = m.group(1)
        _show_newest_cache[slug] = date
        return date

    def _narrative_lastmod(rel: str) -> str:
        try:
            text = (ROOT / rel).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return ""
        m = _narr_updated_re.search(text)
        return m.group(1) if m else ""

    def _claims_lastmod(rel: str, *, ceiling: str = "") -> str:
        """Newest ISO date printed on the page, capped at *ceiling*.

        Prediction-market ledgers print future resolution dates in claim
        text; those are not page-update dates. *ceiling* is the newest
        episode ``datePublished`` on the network (or the show), so a
        lastmod can never outrun real published content.
        """
        try:
            text = (ROOT / rel).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return ""
        dates = _iso_date_re.findall(text)
        if ceiling:
            dates = [d for d in dates if d <= ceiling]
        return max(dates) if dates else ""

    def _post_lastmod(ep_file) -> str:
        """Episode lastmod from JSON-LD datePublished only (no mtime)."""
        try:
            head = ep_file.read_text(encoding="utf-8", errors="ignore")[:20000]
        except Exception:
            return ""
        m = _dp_re.search(head)
        return m.group(1) if m else ""

    # Buckets keep discovery order honest: hubs before the dated archive.
    # lastmod is "" when no content-derived date exists (omit the element).
    hubs: list[tuple[str, str, str]] = []
    secondary: list[tuple[str, str, str]] = []
    episodes: list[tuple[str, str, str]] = []  # sorted newest-first later

    # Landing page — no derivable content date.
    hubs.append((f"{base}/", "1.0", ""))

    # Show hubs first (high priority), then each show's blog index.
    # Summaries / narrative trackers are secondary — useful but not the
    # primary crawl target. Show surfaces change when a new episode lands.
    for slug, cfg in NETWORK_SHOWS.items():
        show_lm = _show_newest_episode_date(slug)
        hubs.append((f"{base}/{cfg['show_page']}", "0.9", show_lm))
        hubs.append((f"{base}/blog/{slug}/index.html", "0.8", show_lm))
        if not _index_policy.summaries_robots_meta():
            secondary.append((f"{base}/{cfg['summaries_page']}", "0.6", show_lm))
        # Paginated archive: page 2 only. Page 3+ are noindex,follow thin
        # lists — advertising them wastes crawl budget (Oct 22 2026).
        for _page in sorted((ROOT / "blog" / slug).glob("page*.html")):
            if not sitemap_should_include_blog_archive_page(_page.name):
                continue
            _rel = f"blog/{slug}/{_page.name}"
            secondary.append((f"{base}/{_rel}", "0.4", show_lm))
        _narr = "tesla-narrative.html" if slug == "tesla" else (
            cfg["show_page"].replace(".html", "-narrative.html")
            if _sm_get_config(slug) else None
        )
        if _narr and (ROOT / _narr).exists():
            secondary.append((f"{base}/{_narr}", "0.5",
                              _narrative_lastmod(_narr)))

    # Network blog hub — no single show date.
    hubs.append((f"{base}/blog/index.html", "0.8", ""))

    # Language hubs (engine.show_lang): one per non-English site language,
    # listed only when the page exists. No content-derived lastmod.
    for _row in _site_language_links():
        _hub = _row["path"]
        if _hub and (ROOT / _hub).exists():
            hubs.append((f"{base}/{_hub}", "0.7", ""))

    # Russian funnel landing pages. High priority on purpose: these are
    # the destination every @NerraRU description points at, so they are
    # the pages a Russian-speaking searcher should find first.
    for _slug in NETWORK_SHOWS:
        _target = _ru_landing_target(_slug)
        if _target and (ROOT / _target).exists():
            hubs.append((f"{base}/{_target}", "0.8", ""))

    # Evergreen topic hubs (Sep 2026). Listed from engine/topic_hubs.py rather
    # than a glob so a hub the generator SKIPPED for thinness can never be
    # advertised to Google as a page that exists.
    try:
        from engine import topic_hubs as _topic_hubs
        _index = _topic_hubs.load_search_index()
        if _index:
            _hub_paths = [
                _topic_hubs.hub_page_path(c["hub"]["id"])
                for c in _topic_hubs.renderable_hubs(
                    _build_all_shows_list(), _index)
            ]
            if _hub_paths:
                _hub_paths.append(f"{_topic_hubs.HUB_DIR}/index.html")
            for _hub_rel in _hub_paths:
                if (ROOT / _hub_rel).exists():
                    hubs.append((f"{base}/{_hub_rel}", "0.7", ""))
    except Exception as exc:  # noqa: BLE001 — a sitemap is never worth a crash
        print(f"Warning: topic hubs not added to sitemap: {exc}", file=sys.stderr)

    # Legal pages — omit lastmod (utility/legal surfaces).
    for legal in ["privacy-policy.html", "terms-of-service.html", "ai-disclosure.html"]:
        if (ROOT / legal).exists():
            secondary.append((f"{base}/{legal}", "0.3", ""))

    # Claims & corrections ledger (Oct 1 2026): listed from the SAME list
    # generate_claims_pages writes (claims_page_paths), never a glob, and
    # only when the file is on disk — a page that was not built is never
    # advertised. lastmod = newest ISO date printed on the page, never
    # newer than the newest episode datePublished (future market dates
    # appear in claim text and are not page updates).
    _claims_ceiling = max(
        (d for d in (_show_newest_episode_date(s) for s in NETWORK_SHOWS) if d),
        default="",
    )
    for _rel in claims_page_paths():
        if (ROOT / _rel).exists():
            _ceil = _claims_ceiling
            if _rel.startswith("claims/") and _rel.endswith(".html"):
                _slug = _rel[len("claims/"):-len(".html")]
                if _slug in NETWORK_SHOWS:
                    _ceil = _show_newest_episode_date(_slug) or _claims_ceiling
            secondary.append((f"{base}/{_rel}", "0.4",
                              _claims_lastmod(_rel, ceiling=_ceil)))

    # Special pages. 404.html is deliberately NOT listed — error pages
    # don't belong in sitemaps (Search Console flags them).
    # mira.html is the Mira hub; the two *-apply.html pages are the
    # guest-application forms, one per interview show — intentionally
    # included so search can find the acquisition surface (Patrick wants
    # them indexed). age-of-ai-studio.html stays OUT deliberately — it is
    # the private join link for a scheduled interview. player / support are
    # reachable from the site but excluded here as thin utility surfaces
    # (Oct 22 2026 crawl pass — see SITEMAP_EXCLUDE_UTILITIES). join.html
    # and personal-interest.html stay listed — funnel landers we want indexed.
    # Dashboard / resource / utility pages omit lastmod.
    for extra in ["modern-investing-resources.html", "start-here.html",
                  "about.html", "how-to-listen.html", "faq.html",
                  "mira.html", "explore.html", "age-of-ai-apply.html",
                  "nerra-voices-apply.html",
                  "press.html", "sponsor.html", "contact.html", "editorial.html",
                  "gallery.html", "books.html", "guest-picks.html", "player.html", "data.html",
                  "join.html", "support.html", "personal-interest.html",
                  "specials.html", "watch.html", "app.html",
                  "modern-investing-performance.html",
                  "spacex-dashboard.html", "tesla-dashboard.html",
                  "offshore-north-dashboard.html",
                  "offshore-north-glossary.html"]:
        if extra in SITEMAP_EXCLUDE_UTILITIES:
            continue
        if (ROOT / extra).exists():
            secondary.append((f"{base}/{extra}", "0.5", ""))

    # Individual blog posts — lastmod from JSON-LD datePublished only.
    # Redirect stubs live at the URLs of retired episodes, so they match the
    # ep*.html glob below. Submitting one to Google would advertise a redirect
    # as an article; skip them (they are noindex besides).
    _stubs = redirect_stub_paths()

    blog_dir = ROOT / "blog"
    if blog_dir.exists():
        for show_dir in sorted(blog_dir.iterdir()):
            if show_dir.is_dir():
                for ep_file in show_dir.glob("ep*.html"):
                    rel = f"blog/{show_dir.name}/{ep_file.name}"
                    if rel in _stubs:
                        continue
                    # Dec 18 2026: a post the index policy has pruned is
                    # noindex, so it is never submitted (engine/index_policy).
                    if not _index_policy.file_is_indexable(ep_file):
                        continue
                    lastmod = _post_lastmod(ep_file)
                    # Prefer calendar proximity: anything in the last ~45 days
                    # reads as "new" for crawl priority. (Clock used for
                    # priority only — never written into lastmod.)
                    try:
                        age_days = (
                            datetime.now(timezone.utc).date()
                            - datetime.strptime(lastmod, "%Y-%m-%d").date()
                        ).days
                    except ValueError:
                        age_days = 999
                    pri = "0.7" if age_days <= 45 else "0.55"
                    episodes.append((f"{base}/{rel}", pri, lastmod))

    # Newest episodes first (real lastmod), after hubs.
    episodes.sort(key=lambda row: row[2], reverse=True)

    urls = hubs + episodes + secondary

    # Build XML
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, priority, lastmod in urls:
        lines.append("  <url>")
        lines.append(f"    <loc>{_esc(loc)}</loc>")
        lines.append(f"    <priority>{priority}</priority>")
        if lastmod:
            lines.append(f"    <lastmod>{_esc(lastmod)}</lastmod>")
        lines.append("  </url>")
    lines.append("</urlset>")
    lines.append("")

    xml = "\n".join(lines)

    out_path = Path(out) if out else ROOT / "sitemap.xml"
    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(urls)} URLs)")
        return None

    out_path.write_text(_strip_lone_surrogates(xml), encoding="utf-8")
    print(f"Wrote {out_path} ({len(urls)} URLs)")
    return out_path


#: Google News reads a news sitemap for articles published in the last two
#: days; older URLs are ignored, so the window is the whole point.
NEWS_SITEMAP_HOURS = 48
NEWS_SITEMAP_PUBLICATION = "Nerra Network"
NEWS_SITEMAP_FILE = "news-sitemap.xml"
_LD_JSON_RE = re.compile(
    r'<script type="application/ld\+json">\s*(.*?)\s*</script>', re.S)


def _post_article_ld(ep_file) -> dict:
    """The article block (NewsArticle / BlogPosting) of a rendered post's
    first ``ld+json`` script, or ``{}`` when the page carries none."""
    try:
        text = ep_file.read_text(encoding="utf-8", errors="ignore")
    except Exception:  # noqa: BLE001
        return {}
    m = _LD_JSON_RE.search(text[:120000]) or _LD_JSON_RE.search(text)
    if not m:
        return {}
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return {}
    blocks = data if isinstance(data, list) else [data]
    for block in blocks:
        if isinstance(block, dict) and block.get("@type") in (
                _blog.ARTICLE_TYPE_NEWS, _blog.ARTICLE_TYPE_BLOG):
            return block
    return {}


def generate_news_sitemap(*, dry_run=False, out=None, now=None, blog_dir=None):
    """Write ``news-sitemap.xml``: the NewsArticle posts published in the
    last ``NEWS_SITEMAP_HOURS`` hours, newest first, in Google's news-sitemap
    extension (publication name + language, publication_date, title).

    Nov 3 2026 (findability): Organic Search was 19 sessions in 28 days on
    2,966 sitemap URLs, and no surface told Google which pages were NEWS,
    or when. Each entry is read from the rendered post's own JSON-LD —
    ``datePublished`` (never file mtime, never the build clock: the sitemap
    lastmod rule), ``headline`` and ``inLanguage`` — and only a post whose
    article block is a ``NewsArticle`` qualifies: a narrative essay, a
    lesson, a dialogue or an interview is not news and is not listed.
    Redirect stubs are skipped. An empty window writes a valid empty
    urlset, so the file always exists and always validates.

    *now* (UTC) and *blog_dir* are for tests; *out* overrides the
    destination the same way ``generate_sitemap`` allows.
    """
    from xml.sax.saxutils import escape as _esc
    from datetime import datetime, timedelta, timezone

    base = "https://nerranetwork.com"
    now = now or datetime.now(timezone.utc)
    today = now.date()
    floor = (now - timedelta(hours=NEWS_SITEMAP_HOURS)).date()
    _stubs = redirect_stub_paths()
    blog_dir = Path(blog_dir) if blog_dir else ROOT / "blog"

    rows: list[tuple[str, str, str, str]] = []  # (loc, date, language, title)
    if blog_dir.is_dir():
        for show_dir in sorted(blog_dir.iterdir()):
            if not show_dir.is_dir():
                continue
            for ep_file in sorted(show_dir.glob("ep*.html")):
                rel = f"blog/{show_dir.name}/{ep_file.name}"
                if rel in _stubs:
                    continue
                # A cheap date read first: the window excludes almost every
                # page before its JSON-LD has to be parsed.
                try:
                    head = ep_file.read_text(encoding="utf-8", errors="ignore")[:20000]
                except Exception:  # noqa: BLE001
                    continue
                m = re.search(r'"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})', head)
                if not m:
                    continue
                try:
                    published = datetime.strptime(m.group(1), "%Y-%m-%d").date()
                except ValueError:
                    continue
                if published < floor or published > today:
                    continue
                article = _post_article_ld(ep_file)
                if article.get("@type") != _blog.ARTICLE_TYPE_NEWS:
                    continue
                title = " ".join(str(article.get("headline") or "").split())
                if not title:
                    continue
                language = str(article.get("inLanguage") or "en").strip() or "en"
                rows.append((f"{base}/{rel}", published.isoformat(), language, title))

    rows.sort(key=lambda r: (r[1], r[0]), reverse=True)

    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"',
             '        xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">']
    for loc, published, language, title in rows:
        lines += [
            "  <url>",
            f"    <loc>{_esc(loc)}</loc>",
            "    <news:news>",
            "      <news:publication>",
            f"        <news:name>{_esc(NEWS_SITEMAP_PUBLICATION)}</news:name>",
            f"        <news:language>{_esc(language)}</news:language>",
            "      </news:publication>",
            f"      <news:publication_date>{published}</news:publication_date>",
            f"      <news:title>{_esc(title)}</news:title>",
            "    </news:news>",
            "  </url>",
        ]
    lines.append("</urlset>")
    lines.append("")
    xml = "\n".join(lines)

    out_path = Path(out) if out else ROOT / NEWS_SITEMAP_FILE
    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(rows)} news URLs)")
        return None
    out_path.write_text(_strip_lone_surrogates(xml), encoding="utf-8")
    print(f"Wrote {out_path} ({len(rows)} news URLs)")
    return out_path


# ---------------------------------------------------------------------------
# 404 page
# ---------------------------------------------------------------------------

def generate_404_page(*, dry_run=False):
    """Generate a custom 404 error page."""
    env = _get_jinja_env()
    template = env.get_template("404.html.j2")

    context = {
        "path_prefix": "",
        "page_title": "Page Not Found | Nerra Network",
        "meta_description": "The page you're looking for doesn't exist.",
        "meta_keywords": "",
        "theme_color": "#6B47FF",
        "og_image": "",  # Falls back to default in base.html.j2
        "canonical_url": "",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
    }

    html = template.render(**context)
    out_path = ROOT / "404.html"

    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def generate_start_here_page(*, dry_run=False):
    """Generate the 'Start Here' guided entry page for new listeners."""
    env = _get_jinja_env()
    template = env.get_template("start_here.html.j2")

    context = {
        "path_prefix": "",
        "page_title": "Start Here | Nerra Network",
        "page_description": "Not sure where to start? Find the perfect show for your interests across AI, news, science, investing, and more.",
        "meta_description": "Find your perfect Nerra Network show covering AI, Tesla, world news, science, investing, and more.",
        "meta_keywords": "podcast recommendations, best podcasts, AI podcasts, Tesla podcasts, science podcasts",
        "theme_color": "#6B47FF",
        "og_image": "",
        "canonical_url": "https://nerranetwork.com/start-here.html",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
    }

    html = template.render(**context)
    out_path = ROOT / "start-here.html"

    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def _count_total_episodes() -> int:
    """Sum episode counts across all podcast RSS feeds (best-effort, cached)."""
    total = 0
    for cfg in NETWORK_SHOWS.values():
        rss = ROOT / cfg.get("rss_file", "")
        if not rss.exists():
            continue
        try:
            text = rss.read_text(encoding="utf-8", errors="ignore")
            total += text.count("<item>")
        except Exception:
            pass
    return total


# ---------------------------------------------------------------------------
# Russian funnel landing pages (July 2026 pilot)
# ---------------------------------------------------------------------------
# Copy per show. Kept here rather than in the show YAML because it is page
# copy, not pipeline config, and because it must be written by someone who
# can read it — an auto-translated landing page is exactly the thing that
# makes an audience distrust it.
#
# Nov 3 2026 (six-month review, register ``ru-spacex-pilot-2026-07-30``:
# MISS): the Sunday letter the page promised («Хроника SpaceX» / «Хроника
# Tesla») captured nobody in three months, while 89% of @NerraRU's views
# arrive from the Shorts feed. The one ask is now the two things that
# audience actually does — subscribe to the channel, add the Russian RSS —
# and no page copy may promise a letter again. The button labels are shared
# (``_RU_LANDING_ASK``); ``ask_title`` / ``ask_description`` are per show.
_RU_LANDING_ASK = {
    "subscribe_label": "Подписаться на @NerraRU",
    "rss_label": "Добавить RSS в приложение",
    "hub_label": "Все подкасты по-русски",
    "ask_note": (
        "Без писем и форм: подписка на YouTube или RSS в вашем "
        "подкаст-приложении — и новые выпуски находят вас сами."
    ),
}

_RU_LANDING_COPY = {
    "spacex": {
        "show_name_ru": "SpaceX по-русски",
        "hero_title": "SpaceX. Каждый день. По-русски.",
        "hero_description": (
            "Starship, Falcon, Starlink, Dragon и рынок SPCX — 10–13 минут "
            "инженерной сути каждый день. Источники названы, один честный "
            "контраргумент в каждом выпуске и никакого пересказа "
            "заголовков."
        ),
        "ask_title": "Новый выпуск — каждый день",
        "ask_description": (
            "Подпишитесь на канал @NerraRU, где каждый выпуск выходит "
            "по-русски, или добавьте RSS-ленту в своё подкаст-приложение."
        ),
        "listen_note": (
            "Русская озвучка выходит вслед за английским выпуском — "
            "тот же сценарий, тот же день."
        ),
        "launches": True,
    },
    # Aug 15 2026 — second rollout of the pilot shape. Tesla's RU Shorts
    # are its highest-reach surface (~19,300 views/90d) and pointed at
    # the English tesla.html until now.
    "tesla": {
        "show_name_ru": "Tesla по-русски",
        "hero_title": "Tesla. Каждый день. По-русски.",
        "hero_description": (
            "Все важные сюжеты Tesla за 10–12 минут в день: FSD и "
            "автономность, Optimus, Cybercab, энергетика и 4680, курс "
            "TSLA и один честный контраргумент в каждом выпуске. "
            "Источники названы, никакого пересказа заголовков."
        ),
        "ask_title": "Новый выпуск — каждый день",
        "ask_description": (
            "Подпишитесь на канал @NerraRU, где каждый выпуск о Tesla "
            "выходит по-русски, или добавьте RSS-ленту в своё "
            "подкаст-приложение."
        ),
        "listen_note": (
            "Русская озвучка выходит вслед за английским выпуском — "
            "тот же сценарий, тот же день."
        ),
        "launches": False,
    },
    # Dec 8 2026 — the shape's third show, and the one that matters most:
    # Fascinating Frontiers' RU Shorts carry 65% of @NerraRU's per-video
    # views (api/youtube_stats.json, Dec 7), yet they were the only one of
    # the three @NerraRU shows with no page of its own, so every link sent a
    # space audience to the Russian hub, whose lead and footer are about
    # Canadian money and learning Russian. NATIVE READ PENDING: this copy
    # goes public on merge, so a native speaker reads it first.
    "fascinating_frontiers": {
        "show_name_ru": "Космос по-русски",
        "hero_title": "Космос. Каждый день. По-русски.",
        "hero_description": (
            "Что нового увидели Webb и Hubble, куда летят зонды, что "
            "запустили и что открыли астрономы — 10–13 минут каждый день. "
            "Источники названы, факты отделены от догадок."
        ),
        "ask_title": "Новый выпуск — каждый день",
        "ask_description": (
            "Подпишитесь на канал @NerraRU, где каждый выпуск о космосе "
            "выходит по-русски, или добавьте RSS-ленту в своё "
            "подкаст-приложение."
        ),
        "listen_note": (
            "Русская озвучка выходит вслед за английским выпуском — "
            "тот же сценарий, тот же день."
        ),
        "launches": True,
    },
    # Dec 11 2026 — Planetterrian joins @NerraRU (dub Shorts, operator-
    # directed). Its Shorts link here, never the English page or the hub.
    # NATIVE READ PENDING: this copy goes public on merge, so a native
    # speaker reads it first.
    "planetterrian": {
        "show_name_ru": "Наука о здоровье по-русски",
        # The eyebrow's icon (the template defaults to the space shows' 🚀).
        "eyebrow_icon": "🧬",
        "hero_title": "Наука о здоровье. Каждый день. По-русски.",
        "hero_description": (
            "Мозг, сон, микробиом, старение клеток и питание — что нашли "
            "исследователи в новых работах из Nature, Science и других "
            "журналов, за 10–12 минут в день. Источники названы, факты "
            "отделены от догадок."
        ),
        "ask_title": "Новый выпуск — каждый день",
        "ask_description": (
            "Подпишитесь на канал @NerraRU, где каждый выпуск о науке "
            "здоровья выходит по-русски, или добавьте RSS-ленту в своё "
            "подкаст-приложение."
        ),
        "listen_note": (
            "Русская озвучка выходит вслед за английским выпуском — "
            "тот же сценарий, тот же день."
        ),
        "launches": False,
    },
}

_RU_AI_DISCLOSURE = (
    "Раскрытие: выпуски готовит Патрик, а озвучка создаётся "
    "ИИ-синтезом голоса. Отбор материалов, анализ и тексты — "
    "человеческая работа по первоисточникам."
)


def _ru_landing_target(slug: str) -> str:
    """The ``ru/<name>.html`` path this show's RU landing page writes to.

    Driven by the show YAML's ``funnel.destinations.ru`` so the page that
    gets BUILT and the URL every @NerraRU description POINTS AT can never
    drift apart — a landing page at a different path than the links is a
    404 on the network's highest-reach surface, and nothing in the
    pipeline fetches its own funnel URL to notice (the same failure shape
    as the slug/filename landmine).

    Returns "" when the show has no on-site Russian destination.
    """
    import yaml as _yaml

    yaml_path = SHOWS_DIR / f"{slug}.yaml"
    if not yaml_path.exists():
        return ""
    try:
        data = _yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    except _yaml.YAMLError:
        return ""
    dest = (((data.get("funnel") or {}).get("destinations") or {})
            .get("ru") or "").strip()
    if not dest:
        return ""
    path = urlparse(dest).path.lstrip("/")
    return path if path.startswith("ru/") and path.endswith(".html") else ""


def _hreflang_alternates(en_path: str, ru_path: str) -> list[dict]:
    """Reciprocal absolute hreflang entries on canonical URLs + x-default.

    ``en_path`` / ``ru_path`` are site-relative paths (``""`` or ``"/"`` for
    the English homepage; ``"ru/index.html"`` for the Russian root; 
    ``"spacex.html"`` / ``"ru/spacex.html"`` for a show pair). Both sides
    of a pair must list the SAME absolute URLs or Google ignores them.
    """
    def _abs(path: str) -> str:
        path = (path or "").lstrip("/")
        return f"{GITHUB_RAW}/" if not path else f"{GITHUB_RAW}/{path}"

    en_href = _abs(en_path)
    ru_href = _abs(ru_path)
    return [
        {"lang": "en", "href": en_href},
        {"lang": "ru", "href": ru_href},
        {"lang": "x-default", "href": en_href},
    ]


def _english_shows(shows):
    """The shows whose pages render in English (``page_lang``), in order.

    A show dict that predates the field (a test double) is English, which is
    what every surface assumed before the field existed.
    """
    return [s for s in shows if (s.get("page_lang") or "en") == "en"]


def _site_language_links() -> list[dict]:
    """The site's languages as menu rows: ``{lang, label, path}``.

    ``path`` is site-relative (``""`` is the English homepage) so a template
    prefixes it with ``path_prefix`` like every other chrome link. Derived
    from the show YAMLs through ``engine.show_lang.site_languages`` — a
    language with neither a native show nor a produced track (es, zh today)
    has no row, which is how the 中文 entry the header offered for weeks
    with no Chinese track behind it went away.
    """
    return [
        {"lang": lang, "label": _show_lang.language_autonym(lang),
         "path": _show_lang.language_hub_path(lang)}
        for lang in _show_lang.site_languages(NETWORK_SHOWS)
    ]


def _site_hreflang_alternates() -> list[dict]:
    """hreflang entries for the homepage and every language hub: one per
    site language, on each page's canonical URL, plus x-default = English.
    Every hub lists the SAME set, as Google requires of a reciprocal group."""
    alts = []
    for row in _site_language_links():
        path = row["path"]
        href = f"{GITHUB_RAW}/{path}" if path else f"{GITHUB_RAW}/"
        alts.append({"lang": row["lang"], "href": href})
    alts.append({"lang": "x-default", "href": f"{GITHUB_RAW}/"})
    return alts


def _hreflang_for_show(slug: str, *, is_russian_show: bool) -> list[dict] | None:
    """EN show page ↔ RU funnel landing, when that pair genuinely exists.

    Native-Russian shows (Финансы Просто, Привет) live under ``ru/`` already
    and have no English equivalent — do not invent a pair for them.
    """
    if is_russian_show:
        return None
    ru_target = _ru_landing_target(slug)
    if not ru_target:
        return None
    en_page = NETWORK_SHOWS.get(slug, {}).get("show_page") or ""
    if not en_page:
        return None
    return _hreflang_alternates(en_page, ru_target)


def _ru_landing_episodes(slug: str, limit: int = 4) -> list:
    """Recent episodes that actually have a Russian audio track."""
    return _track_episodes(slug, "ru", limit=limit)


def _track_episodes(slug: str, lang: str, limit: int = 4) -> list:
    """Recent episodes of *slug* that carry a translated audio track in
    *lang* (the ``translations.<lang>`` block of the summaries record)."""
    yaml_path = SHOWS_DIR / f"{slug}.yaml"
    try:
        import yaml as _yaml
        data = _yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
        summaries_path = ROOT / (data.get("publishing") or {}).get(
            "summaries_json", "")
        payload = json.loads(summaries_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    out = []
    for rec in (payload.get("summaries") or []):
        track = ((rec.get("translations") or {}).get(lang) or {})
        audio = (track.get("audio_url") or "").strip()
        if not audio:
            continue
        out.append({
            "number": rec.get("episode_num"),
            "date": rec.get("date", ""),
            "title": (track.get("description") or track.get("title")
                      or "").strip(),
            "audio_url": audio,
        })
        if len(out) >= limit:
            break
    return out


def generate_ru_landing_page(slug, *, dry_run=False):
    """Render one show's Russian funnel landing page (``ru/<slug>.html``).

    A no-op (returns ``None``) unless the show declares an on-site
    ``funnel.destinations.ru`` AND has hand-written Russian copy, so a
    show can never accidentally ship an English landing page to a Russian
    audience.
    """
    target = _ru_landing_target(slug)
    copy = _RU_LANDING_COPY.get(slug)
    if not target or not copy:
        return None

    cfg = NETWORK_SHOWS.get(slug, {})
    prefix = "../"
    rss_file = cfg.get("rss_file", "")
    ru_feed = ""
    if rss_file:
        candidate = f"{Path(rss_file).stem}.ru.rss"
        if (ROOT / candidate).exists():
            ru_feed = f"{prefix}{candidate}"

    import yaml as _yaml
    try:
        show_yaml = _yaml.safe_load(
            (SHOWS_DIR / f"{slug}.yaml").read_text(encoding="utf-8")) or {}
    except Exception:
        show_yaml = {}
    # The RU edition is a SEPARATE Apple show with its own id — linking
    # the English one would send a Russian listener to English audio.
    apple_ru_id = str(
        (show_yaml.get("apple_show_ids") or {}).get("ru", "")).strip()

    listen_links = []
    if apple_ru_id:
        listen_links.append({
            "label": "Apple Podcasts",
            "url": f"https://podcasts.apple.com/podcast/id{apple_ru_id}",
            "external": True,
        })
    if ru_feed:
        listen_links.append({
            "label": "RSS (любое приложение)", "url": ru_feed,
            "external": False,
        })
    listen_links.append({
        "label": "YouTube · @NerraRU",
        "url": "https://www.youtube.com/@NerraRU",
        "external": True,
    })

    # The one ask (Nov 3 2026): the channel subscribe and the Russian feed.
    # ``channel_subscribe_url`` is the one owner of the subscribe URL; the
    # feed is this show's own RU track; the hub link is internal and so
    # carries no utm_* (engine.funnel's rule). Nothing here posts to the
    # subscribe Worker any more — ``funnel.capture_tag`` in the show YAML
    # stays as data for scripts/build_funnel.py's pilot rows.
    from engine.video_metadata import channel_subscribe_url
    ask_links = [{
        "kind": "subscribe",
        "label": _RU_LANDING_ASK["subscribe_label"],
        "url": channel_subscribe_url("ru"),
        "external": True,
    }]
    if ru_feed:
        ask_links.append({
            "kind": "rss",
            "label": _RU_LANDING_ASK["rss_label"],
            "url": ru_feed,
            "external": False,
        })
    # Dec 8 2026: a Telegram channel beside the subscribe, only once the
    # operator has made it (engine.ru_audience; off = no button).
    from engine.ru_audience import lander_ask_link
    from engine.ru_audience import lander_ask_note as _ru_ask_note
    _tg = lander_ask_link()
    if _tg:
        ask_links.append(_tg)
    hub_path = _show_lang.language_hub_path("ru")
    hub_link = ({"label": _RU_LANDING_ASK["hub_label"],
                 "url": f"{prefix}{hub_path}"} if hub_path else None)

    env = _get_jinja_env()
    template = env.get_template("ru_landing.html.j2")
    context = {
        "path_prefix": prefix,
        "page_lang": "ru",
        "page_title": f"{copy['show_name_ru']} | Nerra Network",
        "page_description": copy["hero_description"],
        # Dec 8 2026: the hero copy runs past the ~160 a result shows.
        "meta_description": _titles.fit_description(copy["hero_description"]),
        "theme_color": cfg.get("brand_color", "#6B47FF"),
        "show_color": cfg.get("brand_color", "#6B47FF"),
        "show_color_dark": cfg.get("brand_color_dark",
                                   cfg.get("brand_color", "#6B47FF")),
        "og_image": f"{GITHUB_RAW}/{_url_encode_image(cfg.get('podcast_image', ''))}",
        "canonical_url": f"{GITHUB_RAW}/{target}",
        "hreflang_alternates": _hreflang_alternates(cfg.get("show_page", ""), target),
        "cover_url": f"{prefix}{cfg.get('podcast_image', '')}",
        "all_shows": _build_all_shows_list(),
        "episodes": _ru_landing_episodes(slug),
        "listen_links": listen_links,
        "ask_links": ask_links,
        "ask_note": _ru_ask_note(_RU_LANDING_ASK["ask_note"]),
        "hub_link": hub_link,
        # One ask per landing page. The footer's show-picker offers
        # fifteen English show names and would tag a Russian visitor
        # onto English dailies — a competing CTA and the wrong one.
        "hide_footer_subscribe": True,
        "launch_feed_url": f"{prefix}api/spacex_launches.json",
        "show_launch_panel": bool(copy.get("launches")),
        "ai_disclosure": _RU_AI_DISCLOSURE,
        **copy,
    }
    html = template.render(**context)
    out_path = ROOT / target
    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(html):,} bytes)")
        return out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path} ({len(html):,} bytes)")
    return out_path


def generate_all_ru_landing_pages(*, dry_run=False):
    """Render every show that has an on-site Russian funnel destination."""
    written = []
    for slug in NETWORK_SHOWS:
        path = generate_ru_landing_page(slug, dry_run=dry_run)
        if path:
            written.append(path)
    return written


# ---------------------------------------------------------------------------
# Language hubs — <lang>/index.html (Oct 18 2026)
# ---------------------------------------------------------------------------
#
# One page per non-English site language (engine.show_lang.site_languages):
# the shows made natively in that language, the English shows that produce a
# translated audio track in it (each a real subscribable feed), the on-site
# landers and the YouTube channel for that language. The English homepage
# lists English shows only and sends a reader here through the header's
# Language menu, the footer and its "In other languages" chips.
#
# ru/index.html had been one of the three HAND-WRITTEN pages (Sep 2026 site
# review) — out of the chrome, with its own copy of the nav, and listing the
# two Russian shows by hand. It is generated from this template now, like
# every other page, and fr/index.html exists for the first time: seven shows
# produce a French track and @NerraFR has been live since July, with no page
# on the site a French speaker could land on.
#
# Every string a reader sees is HAND-WRITTEN in the language, below. A hub
# whose copy is missing is not built: a page in the wrong language is worse
# than no page (the ru_landing rule).

_LANGUAGE_HUB_COPY = {
    "ru": {
        "title": "Nerra Network по-русски | Подкасты на русском языке",
        "meta_description": (
            "Подкасты Nerra Network на русском: Финансы Просто, Привет, "
            "Русский! и русская озвучка SpaceX Daily, Tesla Shorts Time и "
            "других шоу. Бесплатно."),
        "h1": "Подкасты на русском языке",
        "intro": (
            "Два подкаста, которые мы делаем на русском, и русская озвучка наших "
            "англоязычных шоу — тот же выпуск, тот же день, другой язык. "
            "Независимо. Бесплатно. Из Ванкувера, Канада."),
        "native_heading": "Наши подкасты на русском",
        "native_sub": "Сделаны на русском языке. По понедельникам.",
        "latest_label": "Последний выпуск",
        "listen_label": "Слушать",
        "read_label": "Читать",
        "dubbed_heading": "Также по-русски",
        "dubbed_sub": (
            "Русская озвучка наших англоязычных подкастов — тот же сценарий, "
            "тот же день. Каждая ссылка ниже — настоящая RSS-лента, которую "
            "можно вставить в любое приложение для подкастов."),
        "feed_label": "RSS по-русски",
        "lander_label": "Страница по-русски",
        "episode_label": "Выпуск",
        "listen_heading": "Где слушать",
        "youtube_label": "YouTube · {handle}",
        "youtube_sub": "Короткие и полные выпуски с русской озвучкой.",
        "network_rss_label": "RSS всей сети (все шоу, на английском)",
        "english_label": "Полный каталог на английском →",
        "english_sub": (
            "Большинство наших подкастов — на английском языке: Tesla, SpaceX, "
            "ИИ, рынки, мировые новости, космос, наука и экология."),
        "other_languages_label": "Другие языки",
        "ai_note": (
            "Переводы и русская озвучка выполнены с помощью ИИ на основе "
            "оригинального английского выпуска. Nerra Network использует "
            "ИИ-инструменты в производстве контента."),
        "ai_link_label": "Подробнее",
        # Front page (Oct 19 2026)
        "wordmark_suffix": "по-русски",
        "updated_label": "Обновлено",
        "new_today": "Новых выпусков сегодня",
        "today_label": "Сегодня",
        "action_shows": "Наши подкасты",
        "action_listen": "Где слушать",
        "action_english": "Сайт на английском",
        "sections_nav_label": "Разделы страницы",
        "nav_latest": "Свежее",
        "nav_shows": "Подкасты",
        "ticker_label": "Свежее",
        "tape_pause": "Пауза",
        "tape_play": "Пуск",
        "lead_label": "Главный сюжет",
        "latest_heading": "Последние выпуски",
        "every_show_link": "Все подкасты по-русски →",
        "flagships_nav": "SpaceX и Tesla",
        "flagships_heading": "Флагманские шоу",
        "flagships_sub": "Два крупнейших ежедневных шоу сети — их последние выпуски с русской озвучкой.",
        "top_heading": "Главные сюжеты",
        "more_nav": "Ещё",
        "more_heading": "Ещё из сети",
        "read_full_native": "Читать статью",
        "read_full_dubbed": "Читать статью (на английском)",
        "more_from": "Ещё от",
        "play_label": "Слушать выпуск",
        "translated_note": "Аудио на русском · статья и источники на английском.",
        "empty_note": "Пока нет выпусков для показа. Все подкасты — ниже.",
        "shows_heading": "Подкасты на русском языке",
        "shows_sub": "Сделанные на русском — и русская озвучка наших англоязычных шоу.",
        "about_heading": "О Nerra Network",
        "about_text": (
            "Nerra Network — независимая сеть новостей и подкастов из Ванкувера, "
            "Канада: SpaceX, Tesla, ИИ, рынки, мировые новости, космос и наука. "
            "Каждая история опирается на названные источники, каждое утверждение "
            "проверяется по своему источнику, и к каждому выпуску есть статья. "
            "Два подкаста мы делаем на русском; остальные выходят на английском и "
            "получают русскую озвучку в тот же день."),
        "show_blurbs": {
            "spacex": "Starship, Falcon, Starlink, Dragon и рынок SPCX — инженерная суть дня.",
            "tesla": "FSD и автономность, Optimus, Cybercab, энергетика и курс TSLA.",
            "fascinating_frontiers": "Космос и наука: открытия дня, объяснённые понятно.",
            "modern_investing": "Рынки Канады и США, инвестиционные идеи и уроки — ежедневно.",
        },
        "section_headings": {
            "ai": "Искусственный интеллект", "space": "Космос",
            "markets": "Рынки и инвестиции", "tesla": "Tesla", "science": "Наука",
            "health-and-longevity": "Здоровье и долголетие",
            "climate-and-energy": "Климат и энергетика", "world-news": "Мировые новости",
            "interviews": "Интервью", "history-and-consequences": "История и последствия",
            "engineering": "Инженерия", "local-news": "Местные новости",
            "prediction-markets": "Рынки предсказаний", "ai-infrastructure": "Инфраструктура ИИ",
            "sailing": "Океанские гонки", "language-learning": "Изучение языков",
            "good-news": "Хорошие новости",
        },
        "shows": {
            "finansy_prosto": {
                "cadence": "По понедельникам",
                "length": "~10 мин",
                "description": (
                    "Подкаст о финансах на русском языке для женщин в Канаде. "
                    "Ведущая Оля объясняет инвестиции, сбережения, бюджет и "
                    "финансовую грамотность — просто и понятно."),
            },
            "privet_russian": {
                "cadence": "По понедельникам",
                "length": "~8 мин",
                "description": (
                    "Изучение русского языка для англоговорящих — дети и "
                    "взрослые начинающие. Ведущая Оля учит словам, фразам и "
                    "культуре через весёлые тематические уроки."),
            },
        },
    },
    "fr": {
        "title": "Nerra Network en français | Podcasts traduits en français",
        "meta_description": (
            "Les émissions de Nerra Network en français : SpaceX Daily, Tesla "
            "Shorts Time, Models & Agents et d'autres, traduites et lues chaque "
            "jour. Gratuit."),
        "h1": "Nos émissions en français",
        "intro": (
            "Le même épisode que l'original anglais, traduit et lu en français "
            "le jour même : SpaceX, Tesla, l'espace, l'IA, les marchés. Chaque "
            "flux ci-dessous est un vrai podcast à coller dans votre application. "
            "Indépendant. Gratuit. Depuis Vancouver, au Canada."),
        "native_heading": "Nos émissions en français",
        "native_sub": "",
        "latest_label": "Dernier épisode",
        "listen_label": "Écouter",
        "read_label": "Lire",
        "dubbed_heading": "Émissions disponibles en français",
        "dubbed_sub": (
            "Traduites depuis l'anglais et lues en français, publiées le même "
            "jour que l'original. Abonnez-vous au flux français de chaque "
            "émission dans n'importe quelle application de podcasts."),
        "feed_label": "RSS en français",
        "lander_label": "Page en français",
        "episode_label": "Épisode",
        "listen_heading": "Où écouter",
        "youtube_label": "YouTube · {handle}",
        "youtube_sub": "Les épisodes et les Shorts en français.",
        "network_rss_label": "RSS de tout le réseau (toutes les émissions, en anglais)",
        "english_label": "Le catalogue complet, en anglais →",
        "english_sub": (
            "La plupart de nos émissions sont en anglais : Tesla, SpaceX, l'IA, "
            "les marchés, l'actualité mondiale, l'espace, la science et "
            "l'environnement."),
        "other_languages_label": "Autres langues",
        "ai_note": (
            "La traduction et la voix françaises sont produites par IA à partir "
            "de l'épisode anglais original. Nerra Network utilise des outils "
            "d'IA dans la production de ses contenus."),
        "ai_link_label": "En savoir plus",
        # Front page (Oct 19 2026)
        "wordmark_suffix": "en français",
        "updated_label": "Mis à jour à",
        "new_today": "Nouveaux épisodes aujourd'hui",
        "today_label": "Aujourd'hui",
        "action_shows": "Nos émissions",
        "action_listen": "Où écouter",
        "action_english": "Le site en anglais",
        "sections_nav_label": "Sections de la page",
        "nav_latest": "À la une",
        "nav_shows": "Émissions",
        "ticker_label": "À la une",
        "tape_pause": "Pause",
        "tape_play": "Lecture",
        "lead_label": "Article principal",
        "latest_heading": "Derniers épisodes",
        "every_show_link": "Toutes les émissions en français →",
        "flagships_nav": "SpaceX et Tesla",
        "flagships_heading": "Émissions phares",
        "flagships_sub": "Les deux plus grandes émissions quotidiennes du réseau, dans leurs derniers épisodes en français.",
        "top_heading": "Les grands titres",
        "more_nav": "Et aussi",
        "more_heading": "Aussi sur le réseau",
        "read_full_native": "Lire l'article",
        "read_full_dubbed": "Lire l'article (en anglais)",
        "more_from": "Plus de",
        "play_label": "Écouter l'épisode",
        "translated_note": "Audio en français · article et sources en anglais.",
        "empty_note": "Aucun épisode à afficher pour le moment. Toutes les émissions sont ci-dessous.",
        "shows_heading": "Les émissions en français",
        "shows_sub": "Nos émissions anglaises, traduites et lues en français le jour même.",
        "about_heading": "À propos de Nerra Network",
        "about_text": (
            "Nerra Network est un réseau indépendant d'information et de podcasts "
            "de Vancouver, au Canada : SpaceX, Tesla, l'IA, les marchés, l'actualité "
            "mondiale, l'espace et la science. Chaque histoire repose sur des sources "
            "nommées, chaque affirmation est vérifiée contre sa source, et chaque "
            "épisode a son article. Les émissions sont produites en anglais et "
            "traduites en français le jour même."),
        "show_blurbs": {
            "spacex": "Starship, Falcon, Starlink, Dragon et le marché SPCX — l'essentiel technique du jour.",
            "tesla": "FSD et conduite autonome, Optimus, Cybercab, l'énergie et le cours TSLA.",
            "fascinating_frontiers": "L'espace et la science : les découvertes du jour, expliquées clairement.",
            "modern_investing": "Les marchés canadiens et américains, des idées et des leçons d'investissement, chaque jour.",
            "models_agents": "Les modèles et agents d'IA : ce qui change concrètement, chaque jour.",
            "env_intel": "La politique environnementale et la conformité au Canada, chaque semaine.",
            "first_principles": "Raisonner à partir des premiers principes : un exemple ou un secteur à repenser, chaque jour.",
        },
        "section_headings": {
            "ai": "Intelligence artificielle", "space": "Espace",
            "markets": "Marchés et investissement", "tesla": "Tesla", "science": "Science",
            "health-and-longevity": "Santé et longévité",
            "climate-and-energy": "Climat et énergie", "world-news": "Actualité mondiale",
            "interviews": "Entretiens", "history-and-consequences": "Histoire et conséquences",
            "engineering": "Ingénierie", "local-news": "Actualité locale",
            "prediction-markets": "Marchés prédictifs", "ai-infrastructure": "Infrastructure de l'IA",
            "sailing": "Course au large", "language-learning": "Apprentissage des langues",
            "good-news": "Bonnes nouvelles",
        },
        "shows": {},
    },
}


def _load_yaml_quiet(path):
    """``shows/<slug>.yaml`` as a dict, or ``{}`` — a page never crashes on a
    missing or malformed show file."""
    import yaml as _yaml
    try:
        return _yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001
        return {}


def _hub_latest_episode(show, prefix):
    """The newest public episode of a native show, for its hub card."""
    from engine import landing_test as _lt

    cfg = NETWORK_SHOWS.get(show["slug"]) or {}
    rec = (_lt.latest_record(ROOT / cfg["json_path"])
           if cfg.get("json_path") else None)
    if not rec:
        return None
    num = _lt._episode_number(rec)
    hook = (_lt.hook_from_markdown(rec.get("content") or "")
            or (rec.get("hook") or "").strip()
            or _lt.strip_episode_label(rec.get("episode_title")
                                       or rec.get("title") or ""))
    post = _blog_url_for_episode(show["slug"], episode_num=num) if num else ""
    return {
        "number": num,
        "date": rec.get("date", ""),
        "hook": hook,
        "url": f"{prefix}{post}" if post else "",
    }


def generate_language_hub_page(lang, *, dry_run=False, output_dir=None,
                               gallery_dir=None, now=None):
    """Render one language's front page (``<lang>/index.html``); ``None``
    when the language has no hub path or no hand-written copy.

    Since Oct 19 2026 the page is a news front page like ``index.html``
    (engine.language_front: the English assembler over the stories that exist
    in the language), followed by the language's shows, where to listen and
    what the network is. ``now`` fixes the build clock; ``gallery_dir`` points
    at a scratch gallery index directory (tests).
    """
    from engine import newsroom as _newsroom
    from engine import language_front as _front
    from engine import brand as _brand
    from engine.publisher import apply_op3_prefix as _op3
    from engine.video_metadata import CHANNEL_HANDLES

    lang = str(lang or "").strip().lower()
    target = _show_lang.language_hub_path(lang)
    copy = _LANGUAGE_HUB_COPY.get(lang)
    if not target or not copy:
        return None

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    prefix = "../"
    shows = _build_all_shows_list()
    public = _public_shows(shows)
    gallery_root = (Path(gallery_dir) if gallery_dir
                    else ROOT / "site" / "data" / "gallery")

    native = []
    for s in public:
        if s.get("page_lang") != lang:
            continue
        show_copy = (copy.get("shows") or {}).get(s["slug"]) or {}
        native.append({
            **s,
            "latest": _hub_latest_episode(s, prefix),
            "hub_description": (show_copy.get("description")
                                or s.get("description_long") or s.get("tagline") or ""),
            "hub_cadence": show_copy.get("cadence") or s.get("schedule") or "",
            "hub_length": show_copy.get("length") or s.get("episode_length") or "",
        })

    dubbed = []
    for s in _english_shows(public):
        feeds = [f for f in _collect_language_feeds(s["rss_file"], prefix, s["slug"])
                 if f["lang"] == lang]
        if not feeds:
            continue
        lander = _ru_landing_target(s["slug"]) if lang == "ru" else ""
        if lander and not (ROOT / lander).exists():
            lander = ""
        episodes = _track_episodes(s["slug"], lang, limit=1)
        # The translated edition is a SEPARATE Apple show with its own id
        # (``apple_show_ids.<lang>`` in the show YAML); the English Apple
        # link would send this reader to English audio, so it is never used
        # here — no id, no chip (the ru_landing rule).
        raw = _load_yaml_quiet(SHOWS_DIR / f"{s['slug']}.yaml")
        apple_id = str(((raw.get("apple_show_ids") or {}).get(lang) or "")).strip()
        dubbed.append({
            **s,
            "feed_url": feeds[0]["url"],
            "lander": f"{prefix}{lander}" if lander else "",
            "latest_track": episodes[0] if episodes else None,
            "apple_track_url": (f"https://podcasts.apple.com/podcast/id{apple_id}"
                                if apple_id else ""),
        })

    handle = CHANNEL_HANDLES.get(lang, "")
    youtube = {"handle": handle, "url": f"https://www.youtube.com/{handle}"} if handle else None
    others = [{**row, "href": f"{prefix}{row['path']}" if row["path"] else "/"}
              for row in _site_language_links() if row["lang"] != lang]

    # ---- The front page: the English assembler over this language's stories
    def _audio(url):
        if url.startswith("https://audio.nerranetwork.com/"):
            return _op3(url)
        return url if url.startswith("https://") else ""

    def _post(slug, number):
        return _blog_url_for_episode(slug, episode_num=number) if number else ""

    from engine import landing_test as _lt
    in_language = [s for s in public
                   if s.get("page_lang") == lang
                   or (s.get("page_lang") or "en") == "en"
                   and lang in (_show_lang.track_languages(s["slug"]) or ())]
    stories = _front.collect_stories(
        lang, in_language, network_shows=NETWORK_SHOWS, root=ROOT,
        gallery_root=gallery_root, blog_url_for=_post, audio_url_for=_audio,
        now=now, hub_for=_lt.hub_by_slug(in_language))
    # Nov 3 2026: the channel's own views rank this page, and only a show the
    # channel's audience watches (views > 0) or a show made in the language
    # may be the rotated lead — a Canadian markets story from a show with no
    # row on the channel led both hubs on Nov 2. No funnel file: the English
    # ranking and the English rotation, as before.
    channel_views = _channel_views_by_show(lang)
    ranked = _rank_shows_by_channel_views(in_language, lang)
    lead_shows = None
    if channel_views is not None:
        lead_shows = [s["slug"] for s in in_language
                      if s.get("page_lang") == lang or channel_views.get(s["slug"], 0) > 0]
    page = _front.assemble(
        stories, lang=lang, audience_order=[s["slug"] for s in ranked],
        flagships=_brand.FLAGSHIP_SHOW_SLUGS,
        section_headings=copy.get("section_headings") or {},
        lead_shows=lead_shows)
    tagline = {"ru": _brand.NETWORK_TAGLINE_RU, "fr": _brand.NETWORK_TAGLINE_FR}.get(
        lang, _brand.NETWORK_TAGLINE)

    context = {
        "page": page,
        "masthead": _front.masthead(now, lang, _newsroom.newest_story_time(
            page.get("lead"), page.get("flagships") or [], page.get("top") or [],
            page.get("latest") or [])),
        "tagline": tagline,
        "path_prefix": prefix,
        "page_lang": lang,
        "page_title": copy["title"],
        "page_description": copy["meta_description"],
        "meta_description": copy["meta_description"],
        "theme_color": "#6B47FF",
        "show_color": "",
        "show_color_dark": "",
        "og_image": "",
        "canonical_url": f"{GITHUB_RAW}/{target}",
        "hreflang_alternates": _site_hreflang_alternates(),
        "all_shows": shows,
        "hub": copy,
        "hub_lang": lang,
        "native_shows": native,
        "dubbed_shows": dubbed,
        "youtube": youtube,
        "other_languages": others,
        "network_rss": f"{prefix}network.rss",
        # The footer newsletter picker offers the chrome's shows — the
        # native shows here, which have letters. A language with no native
        # show has no letter to offer, so the form is omitted (one ask).
        "hide_footer_subscribe": not native,
        # Oct 19 2026: the Latest row re-reads this page's newest build.
        "live_ticker": {"headlines_every_s": _newsroom.LIVE_HEADLINES_REFRESH_S},
    }
    html = _get_jinja_env().get_template("language_hub.html.j2").render(**context)
    out_path = (Path(output_dir) / target) if output_dir else ROOT / target
    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(html):,} bytes)")
        return out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path} ({len(html):,} bytes)")
    return out_path


def generate_language_hub_pages(*, dry_run=False, output_dir=None):
    """Render the hub of every non-English site language."""
    written = []
    for lang in _show_lang.site_languages(NETWORK_SHOWS):
        if lang == "en":
            continue
        path = generate_language_hub_page(lang, dry_run=dry_run, output_dir=output_dir)
        if path:
            written.append(path)
        else:
            print(f"::warning::language hub for '{lang}' skipped: no hand-written "
                  f"copy in generate_html._LANGUAGE_HUB_COPY (a show produces "
                  f"this language; add the copy so it gets a page).")
    return written


def generate_data_hub_page(*, dry_run=False, output_dir=None):
    """Render the /data.html hub linking every public data dashboard
    (SpaceX, Tesla, Modern Investing performance, gallery) so the audience
    can discover them from one place. Static — no runtime data; the linked
    dashboards read their own same-origin caches client-side."""
    env = _get_jinja_env()
    template = env.get_template("data_hub.html.j2")
    context = {
        "path_prefix": "",
        "page_lang": "en",
        "page_title": "Data & Dashboards | Nerra Network",
        "meta_description": (
            "Live data dashboards from Nerra Network — SpaceX launch countdown "
            "and fleet records, Tesla "
            + ("TSLA price and " if _share_prices.prices_shown() else "production and ")
            + "deliveries, the Offshore "
            "North ocean-racing campaign dashboard, and the Modern Investing "
            "simulated-portfolio performance page."
        ),
        "theme_color": "#6B47FF",
        "og_image": "",  # the page card (assets/share/pages/data.jpg)
        "canonical_url": f"{GITHUB_RAW}/data.html",
        "t": _NAV_T,
        "all_shows": _build_all_shows_list(),
    }
    html = template.render(**context)
    out_path = (Path(output_dir) if output_dir else ROOT) / "data.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path} ({len(html):,} bytes)")
        return out_path
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path} ({len(html):,} bytes)")
    return out_path


def _gallery_index_has_images(slug: str) -> bool:
    """True when ``site/data/gallery/<slug>.index.json`` lists an image.

    That file is exactly what the per-show embed fetches
    (``assets/js/gallery.js``), so a page never mounts a gallery whose data
    does not exist. Missing, unreadable or empty all read as False.
    """
    path = ROOT / "site" / "data" / "gallery" / f"{slug}.index.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return bool(isinstance(data, dict) and data.get("images"))


def generate_gallery_page(*, dry_run=False):
    """Generate the network-wide /gallery.html browse page.

    The page renders an empty mount-point that ``assets/js/gallery.js``
    hydrates client-side from the slim ``site/data/gallery/_network.index.json``
    (derived from the manifest by ``scripts/build_gallery_manifest.py``;
    prompts load per show only when a visitor asks). All filtering,
    sorting, and lightbox UX is client-side.
    """
    env = _get_jinja_env()
    template = env.get_template("gallery_page.html.j2")

    context = {
        "path_prefix": "",
        "page_title": "Gallery — Nerra Network",
        "page_description": (
            "Every AI-generated visual produced for Nerra Network "
            "episodes. Browse by show, search, and download under "
            "CC BY-SA 4.0."
        ),
        "meta_description": (
            "Browse the Nerra Network image gallery — AI-generated "
            "thumbnails, segment cards, and Shorts art from every "
            "episode, filterable by show and date."
        ),
        "meta_keywords": (
            "Nerra Network gallery, AI generated images, podcast "
            "artwork, Grok Imagine, episode thumbnails"
        ),
        "theme_color": "#6B47FF",
        "og_image": "",
        "canonical_url": "https://nerranetwork.com/gallery.html",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
        # Params for the _gallery_section.html.j2 partial. The hero
        # already has a title so the section itself runs untitled.
        "section_id": "gallery",
        "section_title": "",
        "section_intro": "",
        "show_slug": "",
        "page_size": 60,
        "hide_controls": False,
    }

    html = template.render(**context)
    out_path = ROOT / "gallery.html"

    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def books_page_volumes(catalog_path, volumes_dir):
    """Catalog entries the storefront renders.

    Two things are read from the volume YAMLs at render time, so neither
    needs a Build Book run to reach the page: visibility (``unlisted`` /
    ``retired`` — the bigger-books shift and WO-12) and, since WO-15,
    ``buy_links`` — the store links are EDITED in the YAML and only reach
    ``books/catalog.json`` when a build rewrites the entry, which is why
    a links-only PR changed nothing on the live page. The YAML wins per
    key over the catalog; a key the YAML lacks keeps the catalog value.
    """
    catalog_path = Path(catalog_path)
    volumes_dir = Path(volumes_dir)
    if not catalog_path.exists():
        return []
    try:
        volumes = json.loads(
            catalog_path.read_text(encoding="utf-8")).get("volumes", [])
    except (json.JSONDecodeError, OSError) as exc:
        print(f"Warning: books catalog unreadable ({exc}) — "
              "rendering empty Books page", file=sys.stderr)
        return []
    import yaml as _yaml
    hidden = set()
    yaml_links = {}
    for vp in sorted(volumes_dir.glob("*.yaml")):
        try:
            vdata = _yaml.safe_load(vp.read_text(encoding="utf-8")) or {}
        except Exception:  # noqa: BLE001 — visibility is best-effort
            continue
        vid = vdata.get("volume_id")
        if vdata.get("unlisted") or vdata.get("retired"):
            hidden.add(vid)
        if isinstance(vdata.get("buy_links"), dict):
            yaml_links[vid] = {str(k): str(v or "").strip()
                               for k, v in vdata["buy_links"].items()}
    out = []
    for v in volumes:
        vid = v.get("volume_id")
        # A retired catalog entry (WO-12: the superseded 20-chapter books)
        # is hidden even if its YAML were ever lost.
        if vid in hidden or v.get("retired"):
            continue
        merged = dict(v.get("buy_links") or {})
        merged.update(yaml_links.get(vid, {}))
        out.append({**v, "buy_links": merged})
    return out


def generate_books_page(*, dry_run=False, output_dir=None):
    """Generate the /books.html storefront page from books/catalog.json.

    The catalog is written by ``scripts/build_book.py`` (metadata + R2
    artifact URLs); this page renders it statically — no client-side
    hydration, books are few. Missing/empty catalog renders the friendly
    empty state, so wiring this into ``--all`` before the first volume
    ships is a clean no-op page rather than a crash.
    """
    volumes = books_page_volumes(ROOT / "books" / "catalog.json",
                                 ROOT / "books" / "volumes")
    html = render_books_page(volumes)
    out_path = (Path(output_dir) if output_dir else ROOT) / "books.html"

    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def render_books_page(volumes):
    """The /books.html markup for *volumes* (see books_page_volumes)."""
    env = _get_jinja_env()
    template = env.get_template("books_page.html.j2")
    context = {
        "path_prefix": "",
        "page_title": "Books — Nerra Network",
        "page_description": (
            "Anthologies compiled from the network's narrative podcasts — "
            "ebooks and audiobooks of the stories, edited for the page."
        ),
        "meta_description": (
            "Nerra Network books — story anthologies from the Unintended "
            "Consequences and First Principles podcasts, as ebook and "
            "audiobook."
        ),
        "meta_keywords": (
            "Nerra Network books, Unintended Consequences book, podcast "
            "anthology, audiobook"
        ),
        "theme_color": "#6B47FF",
        "og_image": "",
        "canonical_url": "https://nerranetwork.com/books.html",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
        "volumes": volumes,
    }
    return template.render(**context)


#: The public five-minute sample edition (``scripts/build_personal_sample.py``
#: uploads it). One constant: the join, personal-interest and front pages all
#: play it, and the welcome email links it.
PERSONAL_SAMPLE_URL = "https://audio.nerranetwork.com/personal/sample/vancouver.mp3"


def _member_page_context(title, description, canonical):
    import os
    return {
        "path_prefix": "",
        "page_title": title,
        "page_description": description,
        "meta_description": description,
        "meta_keywords": ("Nerra Network membership, personalized podcast, "
                          "Nerra Personal, support Nerra Network"),
        "theme_color": "#00D4FF",
        "og_image": "https://nerranetwork.com/assets/covers/nerra-daily.jpg",
        # Dec 15 2026: a canonical is always absolute; /app.html shipped
        # href="app.html", which search engines ignore.
        "canonical_url": (canonical if canonical.startswith("http")
                          else f"https://nerranetwork.com/{canonical.lstrip('/')}"),
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
        # Stripe links are operator-created (dashboard, no code) and flow
        # in via env so the repo never hardcodes payment URLs. Empty =
        # the templates render their coming-soon states.
        "stripe_personal_url": os.environ.get("STRIPE_LINK_PERSONAL", ""),
        # Free trial (Sep 17 2026): the pages promise a trial ONLY once the
        # Payment Links carry subscription_data.trial_period_days — set the
        # same number here (GitHub Actions var STRIPE_TRIAL_DAYS; the
        # workflows default it to 7, which is what the links carry since
        # 2026-09-17). 0 = no trial copy anywhere.
        "trial_days": _env_int("STRIPE_TRIAL_DAYS"),
        # Dec 28 2026: the trial starts without a card (engine.brand).
        "trial_no_card": bool(_env_int("STRIPE_TRIAL_DAYS"))
        and not _brand.PERSONAL_TRIAL_NEEDS_CARD,
        # The public sample edition scripts/build_personal_sample.py uploads.
        "sample_url": PERSONAL_SAMPLE_URL,
        "stripe_personal_local_url": os.environ.get(
            "STRIPE_LINK_PERSONAL_LOCAL", ""),
        "donate_monthly_url": os.environ.get("STRIPE_LINK_DONATE_MONTHLY", ""),
        "donate_once_url": _donate_once_url(),
        # The support page's whole premise is "here's the real ledger", so the
        # figure has to come from the ledger. Hardcoded at 120 since Aug 2026
        # while api/dashboard.json read $155.85/30d — a page about honesty
        # understating its own costs by 30%.
        **_network_cost_ledger(),
    }


# Nov 16 2026: the one-time donation link was card-tested and replaced; the
# old link is deactivated in Stripe. The repo variable STRIPE_LINK_DONATE_ONCE
# still held it a week later, so every page build put the dead link back on
# support.html. A retired link is never rendered, whatever the variable says;
# the page gets the current link instead (the same one the workflows fall back
# to when the variable is unset).
RETIRED_DONATE_ONCE_LINKS = ("donate.stripe.com/dRm8wQ8XEd5weiC0Rx0Ba03",)
CURRENT_DONATE_ONCE_LINK = "https://donate.stripe.com/7sY6oIc9Q0iK2zUbwb0Ba04"


def _donate_once_url() -> str:
    url = os.environ.get("STRIPE_LINK_DONATE_ONCE", "").strip()
    if any(r in url for r in RETIRED_DONATE_ONCE_LINKS):
        print("::warning::STRIPE_LINK_DONATE_ONCE holds the retired donation "
              "link; rendering the current one. Update or delete the repo "
              "variable.")
        return CURRENT_DONATE_ONCE_LINK
    return url


# Hosting, storage and delivery (R2, Cloudflare, the domain) are paid outside
# the per-episode credit files, so cost_rollup cannot see them. This is the
# operator's standing estimate of that share; everything else is measured.
_HOSTING_SHARE_ESTIMATE = 0.10


def _network_cost_ledger() -> dict:
    """Real monthly spend and its split, read from ``api/dashboard.json``.

    Returns ``monthly_cost_usd`` plus ``cost_split`` — a list of
    ``(label, percent)`` rows that sum to 100. The measured categories are
    scaled to leave room for the hosting estimate, so the page never claims a
    precision it does not have and never publishes a split that does not add
    up. Falls back to the long-standing static figures when the dashboard is
    absent, so a missing data file never blocks a regen.
    """
    fallback = {
        "monthly_cost_usd": 156,
        "cost_split": [
            ("Voice synthesis (every episode, every language)", 29),
            ("Artwork & video imagery", 35),
            ("Writing, research & source models", 26),
            ("Hosting, storage & delivery", 10),
        ],
    }
    try:
        data = json.loads((ROOT / "api" / "dashboard.json").read_text())
        rollup = (data.get("cost_rollup") or {}).get("network_last_30_days") or {}
        total = float(rollup.get("total") or 0)
        if total <= 0:
            return fallback
        # Oct 3 2026: the rollup's total counts multilingual, motion and the
        # reviewer since 10-02, and these three rows did not, so the
        # hosting remainder absorbed ~$57 and the page claimed hosting was
        # 30% of spend — the largest line. Every measured bucket now lands
        # in the row its label names ("every language" is the dub tracks).
        # Nov 5 2026: the rollup gained Mira's live rooms (voice_agent) and
        # their rehearsals, both Voice Agent minutes, and the remainder put
        # hosting at 13%. They are voice spend and land in the voice row.
        tts = (float(rollup.get("tts") or 0) + float(rollup.get("multilingual") or 0)
               + float(rollup.get("voice_agent") or 0) + float(rollup.get("rehearsal") or 0))
        images = float(rollup.get("images") or 0) + float(rollup.get("motion") or 0)
        models = (float(rollup.get("grok") or 0) + float(rollup.get("search") or 0)
                  + float(rollup.get("review") or 0))
    except Exception:
        return fallback

    measured = 1.0 - _HOSTING_SHARE_ESTIMATE
    rows = [
        ("Voice synthesis (every episode, every language)", tts),
        ("Artwork & video imagery", images),
        ("Writing, research & source models", models),
    ]
    split = [
        (label, int(round(amount / total * measured * 100)))
        for label, amount in rows
    ]
    # Absorb any rounding drift into the estimate rather than shipping a
    # column of percentages that does not reach 100.
    split.append((
        "Hosting, storage & delivery",
        max(0, 100 - sum(pct for _, pct in split)),
    ))
    return {
        "monthly_cost_usd": int(round(total)),
        "cost_split": split,
    }


def _personal_shows_list():
    """The pickable Nerra Personal lineup as template-ready cards.

    Shared by the join lander and the member dashboard (Aug 30 2026):
    both render the closed vocabulary from engine.personal_edition with
    real cover art, so the product looks the same before and after
    sign-in.
    """
    from engine import access as _access
    from engine.personal_edition import PERSONAL_SHOW_SLUGS
    personal_shows = []
    for slug in PERSONAL_SHOW_SLUGS:
        meta = NETWORK_SHOWS.get(slug, {})
        cover = meta.get("podcast_image", "")
        cover_base = cover[:-4] if cover.endswith(".jpg") else cover
        # Oct 28 2026: a gated show says so on its card. The lineup's lede
        # promised every card could be heard free first, and the five
        # regional desks publish only inside Personal.
        _access_note = ""
        _cfg = _registry_show_config(slug)
        if _cfg is not None:
            try:
                if _access.is_gated(_cfg):
                    _access_note = _access.describe(_cfg)
            except ValueError:
                _access_note = ""
        personal_shows.append({
            "slug": slug,
            "name": meta.get("name", slug),
            "tagline": meta.get("tagline") or meta.get("description") or "",
            "page": meta.get("show_page", f"{slug.replace('_', '-')}.html"),
            "schedule": meta.get("schedule", ""),
            "cover": cover,
            "cover_webp": f"{cover_base}-400.webp" if cover_base else "",
            "access_note": _access_note,
            "brand_color": meta.get("brand_color") or "#6B47FF",
        })
    return personal_shows


def generate_join_page(*, dry_run=False, output_dir=None):
    """Generate /join.html — the Nerra Personal membership lander."""
    env = _get_jinja_env()
    # The pickable lineup, rendered as real cards (Aug 27 2026): the page
    # used to ASSERT "pick the shows" without ever showing what there is
    # to pick — the closed vocabulary from engine.personal_edition is the
    # product, so show it.
    personal_shows = _personal_shows_list()
    _join_title, _join_meta = SEO_PAGE_COPY["join.html"]
    ctx = _member_page_context(
        _join_title,
        _join_meta,
        "https://nerranetwork.com/join.html")
    # Oct 28 2026 (later): each show's typical episode length, the median of
    # its newest episodes in api/personal_front.json (the file the homepage
    # build just wrote), so the lineup builder's running time is measured,
    # never typed. A show with no measured episode carries none.
    try:
        _front = json.loads((ROOT / "api" / "personal_front.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _front = {}
    for _s in personal_shows:
        _d = sorted(st.get("duration_s") or 0 for st in
                    ((_front.get("shows") or {}).get(_s["slug"], {}).get("stories") or [])
                    if st.get("duration_s"))
        _s["minutes"] = max(1, round(_d[len(_d) // 2] / 60)) if _d else None
    ctx["personal_shows"] = personal_shows
    ctx["total_episodes"] = _count_total_episodes()
    # The hero's player mockup shows a believable edition using real
    # show identities (covers + names) with illustrative durations.
    _by_slug = {s["slug"]: s for s in personal_shows}
    # The preview edition opens on the starter lineup My Nerra uses before
    # a member picks (account_page STARTER), with each show's measured length.
    ctx["mock_lineup"] = [
        {**_by_slug[s], "length": f"{_by_slug[s]['minutes']} min" if _by_slug[s].get("minutes") else ""}
        for s in ("spacex", "tesla", "models_agents", "planetterrian") if s in _by_slug
    ]
    ctx["mock_total"] = sum(s.get("minutes") or 0 for s in ctx["mock_lineup"]) or None
    html = env.get_template("join_page.html.j2").render(**ctx)
    out_path = (Path(output_dir) if output_dir else ROOT) / "join.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def generate_personal_interest_page(*, dry_run=False):
    """Generate /personal-interest.html — Soft Personal email capture.

    ENG-SPEC (Brand HoM, Sep 2026): tips-only signup via
    Buttondown tag ``personal-interest`` — not a waitlist, not paid
    checkout, never auto-charges. Newsletter checkbox adds ``nerra-member``
    + ``SpaceX Daily``. Episode totals are never shown here.
    """
    env = _get_jinja_env()
    _pi_title, _pi_meta = SEO_PAGE_COPY["personal-interest.html"]
    ctx = _member_page_context(
        _pi_title,
        _pi_meta,
        "https://nerranetwork.com/personal-interest.html")
    # Soft page must never carry episode totals (frozen / no FOMO).
    ctx.pop("total_episodes", None)
    html = env.get_template("personal_interest_page.html.j2").render(**ctx)
    out_path = ROOT / "personal-interest.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def account_library_volumes(volumes):
    """The member-library rows: id, display title, subtitle, cover URL,
    list price, EPUB basename — and nothing private. Volumes without a
    built EPUB are skipped rather than shown with a dead link."""
    out = []
    for v in volumes:
        files = v.get("files") or {}
        epub = str(files.get("epub") or "")
        if not epub:
            continue
        basename = epub.rsplit("/", 1)[-1]
        vid = str(v.get("volume_id") or "")
        if not basename.endswith(".epub") or not basename.startswith(vid):
            continue
        out.append({
            "volume_id": vid,
            "title": v.get("full_title") or v.get("title") or vid,
            "subtitle": v.get("subtitle") or "",
            "cover": str(files.get("cover") or ""),
            "price_usd": v.get("price_usd"),
            "epub": basename,
            "chapters": v.get("chapters"),
        })
    return out


def _env_int(name: str) -> int:
    try:
        return max(0, int((os.environ.get(name) or "0").strip() or 0))
    except ValueError:
        return 0


def generate_account_page(*, dry_run=False, output_dir=None):
    """Generate /account.html — "My Nerra", the member dashboard
    (client-side app against api.nerranetwork.com; the page itself is
    static and reads the pipeline's committed api/*.json for content)."""
    env = _get_jinja_env()
    ctx = _member_page_context(
        "My Nerra | Nerra Network",
        "Your member home: today's episodes from your shows, your private "
        "personal feed, add-ons, lineup, and member perks.",
        "https://nerranetwork.com/account.html")
    ctx["personal_shows"] = _personal_shows_list()
    # Add-on catalog (Aug 30 2026): ids + tiers come from the engine's
    # closed vocabulary; display copy lives here. A new addon in the
    # engine without a row here fails the drift guard rather than
    # silently missing from the dashboard.
    from engine.personal_edition import DEFAULT_ADDONS, PERSONAL_ADDONS
    _ADDON_DISPLAY = {
        "weather": ("🌤️", "Measured Open-Meteo forecast for your location, "
                          "read by Mira"),
        "local_news": ("📰", "A local story a resident would care about, "
                             "researched and sourced aloud — up to three on "
                             "Personal News Network"),
        "events": ("🎟️", "A notable local event coming up — up to three on "
                          "Personal News Network"),
        "traffic": ("🚗", "A real closure, strike or disruption changing "
                          "how you get around — on your own routes once "
                          "you add them below"),
        "markets": ("📈", "News on the companies you add under Your stocks "
                          "(Tesla and SpaceX until you add one), daily, weekly "
                          "or monthly — on any paid tier"),
        "skip_repeats": ("✂️", "When a later show retells a story an earlier "
                               "one told, Mira trims it — only at a clean "
                               "story break, and she says so"),
        "sports": ("🏒", "How the teams, leagues and athletes you follow did, "
                         "when they play next and one piece of news, sourced "
                         "aloud — add them below"),
    }
    ctx["personal_addons"] = [
        {"id": aid, "label": meta["label"], "tier": meta["tier"],
         "emoji": _ADDON_DISPLAY[aid][0], "desc": _ADDON_DISPLAY[aid][1]}
        for aid, meta in PERSONAL_ADDONS.items()
    ]
    ctx["default_addons"] = list(DEFAULT_ADDONS)
    # Dec 25 2026: names for the stock box; the full list is
    # data/stock_companies.json, read by the page when the box is used.
    from engine.stock_news import known_names
    ctx["stock_names"] = known_names()
    # Oct 18 2026: "Tell Mira about you" + edition length — limits from the
    # engine (the Worker mirrors them; drift-guarded).
    from engine.personal_edition import PROFILE_MAX_CHARS, TARGET_MINUTES
    ctx["profile_max_chars"] = PROFILE_MAX_CHARS
    # Dec 15 2026: the sports a member follows (engine.personal_sports).
    from engine import personal_sports as _psports
    ctx["sports_max"] = _psports.SPORTS_STORE_MAX
    ctx["sport_name_max"] = _psports.SPORT_NAME_MAX
    ctx["sports_tier_max"] = dict(_psports.SPORTS_TIER_MAX)
    ctx["sports_placeholders"] = (
        ["e.g. Vancouver Canucks", "e.g. Premier League", "e.g. Formula 1"]
        + ["Another team or league"] * (_psports.SPORTS_STORE_MAX - 3))
    ctx["sports_detail_options"] = [
        ("full", "Results, next game and news"),
        ("scores", "Just results and next game"),
        ("no_scores", "No scores (I watch later)"),
    ]
    ctx["sports_ideas"] = list(_psports.SPORTS_IDEAS)
    ctx["target_minutes_options"] = list(TARGET_MINUTES)
    # Dec 15 2026: other podcasts (engine.personal_podcasts; the Worker
    # mirrors the cap, drift-guarded).
    from engine.personal_podcasts import PODCASTS_MAX
    ctx["podcasts_max"] = PODCASTS_MAX
    # Books for members (Sep 14 2026): the library card lists every
    # listed volume; the download link answers only for active PNN
    # members (Worker /api/books). Public metadata only — the private
    # r2:// refs never reach the page, just the basename the Worker
    # re-derives inside its own bucket.
    ctx["library"] = account_library_volumes(
        books_page_volumes(ROOT / "books" / "catalog.json",
                           ROOT / "books" / "volumes"))
    # Nov 1 2026: "Your Nerra Daily email" — the shows a reader can carry in
    # the one network email, in the registry's order (the Worker mirrors the
    # slugs in workers/gallery/src/email.ts EMAIL_SHOW_TAGS).
    from engine.nerra_daily_email import email_show_tags
    ctx["email_shows"] = [
        {"slug": slug, "name": (NETWORK_SHOWS.get(slug) or {}).get("name") or slug}
        for slug in email_show_tags()
    ]
    html = env.get_template("account_page.html.j2").render(**ctx)
    out_path = (Path(output_dir) if output_dir else ROOT) / "account.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def generate_login_page(*, dry_run=False, output_dir=None):
    """Generate /login.html — the passwordless sign-in page (Sep 13 2026).
    Noindexed and kept out of the sitemap like the account console."""
    env = _get_jinja_env()
    ctx = _member_page_context(
        "Sign in | Nerra Network",
        "Sign in to your Nerra account — one email, no password.",
        "https://nerranetwork.com/login.html")
    html = env.get_template("login_page.html.j2").render(**ctx)
    out_path = (Path(output_dir) if output_dir else ROOT) / "login.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def _specials_context_rows():
    """Released members-only series for the site (engine.specials catalog)."""
    from engine import specials as _sp
    rows = []
    for sid, entry in _sp.released_series():
        eps = sorted(entry.get("episodes", {}).values(), key=lambda e: int(e.get("part", 0)))
        host = NETWORK_SHOWS.get(entry.get("host_show"), {})
        rows.append({
            "id": sid, "title": entry.get("title") or sid,
            "subtitle": entry.get("subtitle") or "", "summary": entry.get("summary") or "",
            "teaser": entry.get("teaser") or "",
            "total_parts": entry.get("total_parts") or len(eps),
            "host_name": host.get("name") or entry.get("host_show"),
            "tease_shows": entry.get("tease_shows") or [],
            "trailer_url": (entry.get("trailer") or {}).get("audio_url", ""),
            "episodes": [{"title": f"Part {e.get('part')}: {e.get('title')}",
                          "minutes": int(round(float(e.get("duration_seconds") or 0) / 60))}
                         for e in eps],
            "sources": sum(int(e.get("sources") or 0) for e in eps),
            "claims_verified": sum(int(e.get("claims_verified") or 0) for e in eps),
            "flagged": sum(int(e.get("claims_flagged") or 0) for e in eps),
            "released": entry.get("released_date") or "",
        })
    return rows


def specials_for_show(slug):
    """Released series a show page or post teases (empty when none)."""
    return [r for r in _specials_context_rows() if slug in r["tease_shows"]]


def generate_specials_page(*, dry_run=False, output_dir=None):
    """/specials.html — the released members-only series (Oct 18 2026).
    No page is written until a series is released."""
    rows = _specials_context_rows()
    out_path = (Path(output_dir) if output_dir else ROOT) / "specials.html"
    if not rows:
        return None
    env = _get_jinja_env()
    ctx = _member_page_context(
        "Members-only series — Nerra Network",
        "Long, sourced deep-dive series for Nerra Personal members: "
        + "; ".join(r["title"] for r in rows) + ".",
        "https://nerranetwork.com/specials.html")
    ctx["series"] = rows
    html = env.get_template("specials_page.html.j2").render(**ctx)
    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def generate_support_page(*, dry_run=False, output_dir=None):
    """Generate /support.html — donations + cost transparency. This is
    also the target of every feed's podcast:funding tag."""
    env = _get_jinja_env()
    ctx = _member_page_context(
        "Support the Nerra Network",
        f"{_public_show_count_cached()} shows, most of them daily, all free. "
        "See what the network actually costs to run, and chip "
        "in if you want it to keep existing.",
        "https://nerranetwork.com/support.html")
    # Computed, never typed (Oct 7 2026: "four listening languages" and the
    # registry length, which counts a show with no episodes yet).
    ctx["published_show_count"] = _public_show_count_cached()
    ctx["listening_language_count"] = len(_listening_languages())
    html = env.get_template("support_page.html.j2").render(**ctx)
    out_path = (Path(output_dir) if output_dir else ROOT) / "support.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def generate_about_page(*, dry_run=False, output_dir=None):
    """Generate the About page with founder, mission, and network stats."""
    env = _get_jinja_env()
    template = env.get_template("about.html.j2")

    # Search + social + Organization JSON-LD share one string so cards, the
    # snippet Google prints, and structured data cannot diverge. "of daily
    # shows" / "N free shows" was not true (weekly and interview-ready shows
    # exist); the hedge "most of them daily" is the approved 2026-10-28 copy.
    _about_description = (
        "Nerra Network is an independent podcast network of shows, most of "
        "them daily, made in Vancouver. Every Nerra show stays free."
    )
    context = {
        "path_prefix": "",
        "page_title": "About Nerra Network: independent, free podcasts | Nerra",
        "page_description": _about_description,
        "meta_description": _about_description,
        "org_description": _about_description,
        "meta_keywords": "about Nerra Network, Patrick Novak, independent podcast network, Vancouver podcasts, free podcasts",
        "theme_color": "#6B47FF",
        "og_image": "",
        "canonical_url": "https://nerranetwork.com/about.html",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
        # Stats (shows_count removed as part of count-agnostic brand refresh)
        "total_episodes": _count_total_episodes(),
        "founding_date": _brand_founding_date(),
        "listening_language_count": len(_listening_languages()),
        # Organization sameAs — the network's accounts (the three SHOW
        # handles were the only ones here, which told search engines the
        # network's identity was Tesla Shorts Time's X account).
        "network_sameas": network_social_sameas(),
    }

    html = template.render(**context)
    out_path = (Path(output_dir) if output_dir else ROOT) / "about.html"

    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


#: Oct 21 2026: the brand files a publicist downloads, in the order the kit
#: shows them. Every path is a committed file; the zip is built from them.
MEDIA_KIT_LOGOS = (
    ("assets/nerra-logo-horizontal.svg", "Horizontal logo, for dark backgrounds", "dark"),
    ("assets/nerra-logo-horizontal-light.svg", "Horizontal logo, for light backgrounds", "light"),
    ("assets/nerra-logo-stacked.svg", "Stacked logo", "dark"),
    ("assets/nerra-logo-icon.svg", "Icon", "dark"),
    ("assets/nerra-mark-mono.svg", "One-colour mark", "light"),
    ("assets/age-of-ai-logo.svg", "The Age of AI logo", "dark"),
    ("assets/nerra-voices-logo.svg", "Nerra Voices logo", "dark"),
)
MEDIA_KIT_ZIP = "assets/press/nerra-network-brand-assets.zip"


def _media_kit_png(svg_rel: str) -> str:
    """The PNG rendering of a logo (``scripts/render_logo_pngs.js``). The
    SVGs set words in DM Sans, which a reader's computer may not have; the
    PNG is what the kit previews and recommends."""
    return f"assets/press/{Path(svg_rel).stem}.png"
#: The share image a journalist can run as art (1200x630, committed by
#: scripts/build_share_cards.py).
MEDIA_KIT_ART = "assets/share/network.jpg"
#: How many past guests each interview show lists, newest first.
MEDIA_KIT_GUESTS_MAX = 10
#: How many shows the audience table lists, by 30-day downloads.
MEDIA_KIT_AUDIENCE_ROWS = 10

#: YouTube Analytics answers ISO codes; the kit prints names.
_COUNTRY_NAMES = {
    "US": "United States", "CA": "Canada", "GB": "United Kingdom", "IN": "India",
    "DE": "Germany", "KR": "South Korea", "JP": "Japan", "AU": "Australia",
    "FR": "France", "BE": "Belgium", "CH": "Switzerland", "RU": "Russia",
    "UA": "Ukraine", "KZ": "Kazakhstan", "UZ": "Uzbekistan", "BY": "Belarus",
    "KG": "Kyrgyzstan", "ID": "Indonesia", "BR": "Brazil", "MX": "Mexico",
    "NL": "Netherlands", "SG": "Singapore", "PL": "Poland", "ES": "Spain",
    "IT": "Italy", "SE": "Sweden", "NO": "Norway", "IE": "Ireland",
    "NZ": "New Zealand", "PH": "Philippines", "PK": "Pakistan", "NG": "Nigeria",
}
_CHANNEL_LABELS = {
    "en": ("@NerraNetwork", "English", "https://www.youtube.com/@NerraNetwork"),
    "ru": ("@NerraRU", "Russian", "https://www.youtube.com/@NerraRU"),
    "fr": ("@NerraFR", "French", "https://www.youtube.com/@NerraFR"),
}


def _fmt_count(v):
    """A measured count with separators; a dash, never 0, when unmeasured."""
    return "—" if v is None else f"{int(v):,}"


def _media_kit_audience() -> dict:
    """Measured reach for the media kit, from the committed nightly files.

    Same honesty rules as the dashboard and sponsor page: an unmeasured
    figure is ``None`` (a dash on the page), a week is a COMPLETE OP3 week,
    and a figure under the network's social-proof floor is not printed as
    proof. YouTube demographics are YouTube's signed-in viewers only; gender
    is never printed (small cells are suppressed, which is how the English
    channel reads 100% one gender)."""
    from engine import landing_test as _lt

    head = _load_json_quiet(ROOT / "api" / "audience_headline.json") or {}
    net = head.get("network") or {}
    yt = _load_json_quiet(ROOT / "api" / "youtube_stats.json") or {}
    channels = []
    subs_total = views_total = videos_total = 0
    measured_channels = 0
    for code, (handle, lang, url) in _CHANNEL_LABELS.items():
        ch = (yt.get("channels") or {}).get(code) or {}
        subs, views, vids = ch.get("subscribers"), ch.get("total_views"), ch.get("video_count")
        if subs is None and views is None:
            continue
        measured_channels += 1
        subs_total += int(subs or 0)
        views_total += int(views or 0)
        videos_total += int(vids or 0)
        geo = [g for g in (ch.get("geography") or []) if isinstance(g, dict) and g.get("views")]
        channels.append({
            "handle": handle, "language": lang, "url": url,
            "subscribers": _fmt_count(subs), "views": _fmt_count(views),
            "videos": _fmt_count(vids),
            "countries": [
                {"name": _COUNTRY_NAMES.get(g.get("country"), g.get("country") or ""),
                 "pct": round(float(g.get("pct_of_listed") or 0))}
                for g in geo[:5]],
        })
    en = (yt.get("channels") or {}).get("en") or {}
    ages = ((en.get("demographics") or {}).get("summary") or {}).get("by_age") or {}
    age_rows = [{"band": band.replace("65-", "65+"), "pct": round(float(pct))}
                for band, pct in ages.items() if pct]
    over_35 = sum(float(pct) for band, pct in ages.items()
                  if band in ("35-44", "45-54", "55-64", "65-"))
    ga4 = _load_json_quiet(ROOT / "api" / "ga4_stats.json") or {}
    site_countries = [c.get("country") for c in (ga4.get("countries") or [])
                      if isinstance(c, dict) and c.get("country") not in (None, "", "(not set)")][:5]
    names = {s["slug"]: s for s in _build_all_shows_list()}
    rows = []
    for slug, sh in (head.get("shows") or {}).items():
        meta = names.get(slug)
        if not meta or not meta.get("has_feed", True):
            continue
        if meta.get("access", "public") not in _lt.PUBLIC_ACCESS_MODES:
            continue
        dl = sh.get("downloads_30d")
        if dl is None:
            continue
        rows.append({"name": meta["name"], "page": meta.get("show_page") or "",
                     "sort": dl, "downloads_30d": _fmt_count(dl),
                     "youtube_views": _fmt_count((sh.get("youtube") or {}).get("views"))
                     if (sh.get("youtube") or {}).get("views") else "—"})
    rows.sort(key=lambda r: -r["sort"])
    subs = net.get("newsletter_subscribers")
    yt_net = net.get("youtube") or {}
    short_pct = yt_net.get("short")
    return {
        "as_of": head.get("as_of") or "",
        "downloads_30d": _fmt_count(net.get("downloads_30d")),
        "last_week": _fmt_count(net.get("last_week")),
        "prior_week": _fmt_count(net.get("prior_week")),
        "wow_pct": net.get("wow_pct"),
        "shows_measured": net.get("shows_measured"),
        "youtube_subscribers": _fmt_count(subs_total) if measured_channels else "—",
        "youtube_views": _fmt_count(views_total) if measured_channels else "—",
        "youtube_videos": _fmt_count(videos_total) if measured_channels else "—",
        "youtube_views_28d": _fmt_count(yt_net.get("views")) if yt_net.get("views") else "—",
        "shorts_view_pct": round(short_pct) if isinstance(short_pct, (int, float)) else None,
        "channels": channels,
        "ages": age_rows,
        "pct_over_35": round(over_35) if age_rows else None,
        "site_countries": site_countries,
        "newsletter_subscribers": (_fmt_count(subs) if isinstance(subs, int)
                                   and subs >= MIN_SOCIAL_PROOF_SUBSCRIBERS else None),
        "shows": rows[:MEDIA_KIT_AUDIENCE_ROWS],
    }


def _media_kit_interview_shows() -> list:
    """The two interview shows as a publicist books them: what each is, how
    the hour runs, where the episode goes, and who has been on. Distribution
    is read from each show's YAML (a flag that is off is never promised);
    booking links from the Voices registry, which is what Mira sends."""
    import yaml as _yaml
    from pipelines.voices.shows import get_show
    out = []
    for slug in ("age_of_ai", "nerra_voices"):
        cfg = NETWORK_SHOWS.get(slug)
        if not cfg:
            continue
        try:
            show_yaml = _yaml.safe_load((ROOT / "shows" / f"{slug}.yaml").read_text(encoding="utf-8")) or {}
        except Exception:  # noqa: BLE001
            show_yaml = {}
        try:
            booking = get_show(slug).booking_url
        except Exception:  # noqa: BLE001
            booking = ""
        cards = _interview_episode_cards(slug, cfg)
        links = _apple_links_for(slug, cfg.get("apple_podcasts_url"))
        spotify = _spotify_url_for(slug, cfg.get("spotify_url"))
        where = ["An episode page on nerranetwork.com with the full transcript",
                 "Every podcast app, through the show's public feed"]
        if links.get("apple_podcasts_url"):
            where.append("Apple Podcasts")
        if spotify:
            where.append("Spotify")
        if (show_yaml.get("youtube") or {}).get("enabled"):
            where.append("YouTube, as a full-length video")
        if (show_yaml.get("newsletter") or {}).get("enabled"):
            where.append("The show's email newsletter")
        out.append({
            "slug": slug,
            "name": cfg["name"],
            "tagline": cfg.get("tagline", ""),
            "description": cfg.get("description", ""),
            "show_page": cfg.get("show_page", ""),
            "apply_page": cfg.get("apply_page", ""),
            "podcast_image": cfg.get("podcast_image", ""),
            "episode_length": cfg.get("episode_length", ""),
            "booking_url": booking,
            "episode_count": len(cards),
            "where": where,
            "apple_podcasts_url": links.get("apple_podcasts_url") or "",
            "spotify_url": spotify or "",
            "guests": [{"name": c.get("guest") or "", "identifier": c.get("identifier") or "",
                        "post_url": c.get("post_url") or "", "date": c.get("date") or ""}
                       for c in cards[:MEDIA_KIT_GUESTS_MAX] if c.get("guest")],
        })
    return out


def _media_kit_books() -> list:
    """Live anthology volumes with their store links (never retired ones)."""
    try:
        vols = books_page_volumes(ROOT / "books" / "catalog.json", ROOT / "books" / "volumes")
    except Exception:  # noqa: BLE001
        return []
    out = []
    for v in vols or []:
        if v.get("retired"):
            continue
        links = v.get("buy_links") or {}
        out.append({"title": v.get("full_title") or v.get("title") or "",
                    "subtitle": v.get("subtitle") or "",
                    "chapters": v.get("chapters"),
                    "link": links.get("books2read") or links.get("direct") or "books.html"})
    return out


def _media_kit_trust() -> dict:
    """The claims record the kit quotes: the same totals claims.html prints."""
    try:
        totals = _claims_network_ledger(_build_all_shows_list())["totals"]
    except Exception as exc:  # noqa: BLE001 — a number is never worth a build
        print(f"Warning: media kit claims totals unavailable: {exc}")
        return {}
    if not isinstance(totals.get("claims"), int) or not totals["claims"]:
        return {}
    return {"claims": _fmt_count(totals["claims"]),
            "verified": _fmt_count(totals.get("verified")),
            "verified_pct": totals.get("verified_share_pct"),
            "corrections": totals.get("corrections") or 0,
            "days": totals.get("days") or CLAIMS_PAGES_DAYS,
            "episodes": _fmt_count(totals.get("episodes"))}


def build_media_kit_zip(out_path=None):
    """The brand files as one download, byte-identical while they are.

    Fixed timestamps and a fixed member order, so a nightly regen rewrites
    nothing unless a logo changed. Written only when the bytes differ."""
    import io
    import zipfile
    members = []
    for rel, _label, _bg in MEDIA_KIT_LOGOS:
        members += [rel, _media_kit_png(rel)]
    members.append(MEDIA_KIT_ART)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        readme = (
            "Nerra Network brand assets\n\n"
            "Free to use in coverage of Nerra Network with a link to "
            "https://nerranetwork.com. Please keep the logos unaltered: no "
            "recolouring, stretching or combining with other marks. Use the "
            "PNG files unless your tool has DM Sans installed: the SVGs set "
            "their tagline in that font.\n\n"
            "Colours: purple #6B47FF, cyan #00D4FF, night #0B0F1A.\n"
            "Type: DM Sans (headings), Source Serif 4 (body).\n\n"
            "The full media kit, updated as the network grows: "
            "https://nerranetwork.com/press.html\n")
        info = zipfile.ZipInfo("README.txt", date_time=(2026, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(info, readme)
        for rel in members:
            src = ROOT / rel
            if not src.exists():
                continue
            info = zipfile.ZipInfo(Path(rel).name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, src.read_bytes())
    data = buf.getvalue()
    path = Path(out_path) if out_path else ROOT / MEDIA_KIT_ZIP
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_bytes() != data:
        path.write_bytes(data)
    return path


#: The media kit's growth charts (Oct 21 2026). A rate is printed only over a
#: denominator of at least this many (the funnel report's floor), so a
#: channel that grew from 2 to 26 is never sold as "+1,200%".
MEDIA_KIT_RATE_FLOOR = 30
#: Weeks a chart shows: enough to see the trend, few enough to read on a phone.
MEDIA_KIT_CHART_WEEKS = 16


def _pct(now, then):
    if not isinstance(now, (int, float)) or not isinstance(then, (int, float)):
        return None
    if then < MEDIA_KIT_RATE_FLOOR:
        return None
    return round(100.0 * (now - then) / then)


def _short_date(d) -> str:
    return f"{d.strftime('%b')} {d.day}"


def _bar_chart_svg(points, *, title: str, unit: str) -> str:
    """One series of bars as inline SVG: one hue, a recessive grid, a hover
    title on every bar and a direct label on the last one only. ``points``
    is ``[(label, value), ...]`` in time order. The table view sits beside
    it in the template, so the chart never carries a number alone."""
    import html as _html
    if not points:
        return ""
    w, h = 640, 250
    left, right, top, bottom = 52, 12, 26, 34
    pw, ph = w - left - right, h - top - bottom
    peak = max(v for _l, v in points) or 1
    # A round step (1, 2, 2.5 or 5 times a power of ten) giving at most
    # five gridlines above the baseline, so the tallest bar fills the chart.
    import math
    mag = 10 ** int(math.floor(math.log10(peak)))
    step = next(m * mag for m in (0.2, 0.25, 0.5, 1, 2, 2.5, 5, 10)
                if math.ceil(peak / (m * mag)) <= 5)
    ticks = max(1, math.ceil(peak / step))
    ymax = step * ticks
    n = len(points)
    slot = pw / n
    bar = max(2.0, slot - 2.0)  # a 2px surface gap between bars
    out = [f'<svg class="mk-chart" viewBox="0 0 {w} {h}" role="img" '
           f'aria-label="{_html.escape(title)}">']
    for i in range(ticks + 1):
        y = top + ph - ph * i / ticks
        val = int(step * i)
        out.append(f'<line class="mk-grid-line" x1="{left}" x2="{w - right}" y1="{y:.1f}" y2="{y:.1f}"/>')
        out.append(f'<text class="mk-axis" x="{left - 8}" y="{y + 5:.1f}" text-anchor="end">'
                   f'{_fmt_axis(val)}</text>')
    for i, (label, value) in enumerate(points):
        bh = ph * value / ymax
        x = left + i * slot + (slot - bar) / 2
        y = top + ph - bh
        r = min(4.0, bar / 2, bh)
        # Rounded data end, square at the baseline.
        d = (f"M{x:.1f},{top + ph:.1f} V{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} "
             f"H{x + bar - r:.1f} Q{x + bar:.1f},{y:.1f} {x + bar:.1f},{y + r:.1f} V{top + ph:.1f} Z")
        tip = _html.escape(f"{label}: {value:,} {unit}")
        out.append(f'<path class="mk-bar-mark" d="{d}"><title>{tip}</title></path>')
        if i in (0, n - 1) or (n > 6 and i == n // 2):
            anchor = "start" if i == 0 else ("end" if i == n - 1 else "middle")
            tx = x if i == 0 else (x + bar if i == n - 1 else x + bar / 2)
            out.append(f'<text class="mk-axis" x="{tx:.1f}" y="{h - 6}" text-anchor="{anchor}">'
                       f'{_html.escape(label)}</text>')
    last_label, last_value = points[-1]
    lx = left + (n - 1) * slot + (slot + bar) / 2
    ly = top + ph - ph * last_value / ymax - 8
    out.append(f'<text class="mk-value" x="{lx:.1f}" y="{max(18, ly):.1f}" text-anchor="end">'
               f'{last_value:,}</text>')
    out.append("</svg>")
    return "".join(out)


def _fmt_axis(v: int) -> str:
    if v >= 1000:
        k = v / 1000
        return f"{k:.0f}k" if k == int(k) else f"{k:.1f}k"
    return str(v)


def _media_kit_growth(shows: list) -> dict:
    """How the audience has grown, from the committed history files.

    Podcast downloads are the ledger's whole Sunday to Saturday weeks
    (``engine/op3_weeks.py`` owns the reading; every week on file is
    complete); YouTube subscribers are the nightly channel
    snapshots, carried forward over a missed night per channel. Every rate
    respects :data:`MEDIA_KIT_RATE_FLOOR`; every figure the page prints is
    ``None`` (a dash) when its file is missing."""
    import datetime as _dt
    from engine import brand as _brand

    def _day(value):
        try:
            return _dt.date.fromisoformat(str(value)[:10])
        except (TypeError, ValueError):
            return None

    out: dict = {}

    # Podcast downloads by ledger week (Sunday to Saturday), network-wide.
    from engine import op3_weeks as _op3_weeks
    hist = _load_json_quiet(ROOT / "api" / "op3_history.json") or {}
    weekly = [
        (monday, sum(int(v) for v in row.values() if isinstance(v, (int, float))))
        for monday, row in _op3_weeks.complete_ledger_weeks(hist)
    ]
    out["weekly_downloads"] = [{"week": _short_date(d), "iso": d.isoformat(), "value": v}
                               for d, v in weekly]
    shown = weekly[-MEDIA_KIT_CHART_WEEKS:]
    out["downloads_chart"] = _bar_chart_svg(
        [(_short_date(d), v) for d, v in shown],
        title="Podcast downloads per week, network-wide", unit="downloads")
    last4 = sum(v for _d, v in weekly[-4:]) if len(weekly) >= 8 else None
    prev4 = sum(v for _d, v in weekly[-8:-4]) if len(weekly) >= 8 else None
    out["downloads_4w"] = _fmt_count(last4)
    out["downloads_4w_pct"] = _pct(last4, prev4)
    out["downloads_first"] = ({"week": _short_date(weekly[0][0]), "value": _fmt_count(weekly[0][1])}
                              if weekly else None)
    out["downloads_last"] = ({"week": _short_date(weekly[-1][0]), "value": _fmt_count(weekly[-1][1])}
                             if weekly else None)
    out["downloads_multiple"] = (round(weekly[-1][1] / weekly[0][1], 1)
                                 if len(weekly) >= 2 and weekly[0][1] >= MEDIA_KIT_RATE_FLOOR else None)

    # YouTube subscribers: nightly snapshots per channel, carried forward.
    rows = (_load_json_quiet(ROOT / "api" / "youtube_channel_history.json") or {}).get("rows") or []
    by_day: dict = {}
    for r in rows:
        d = _day(r.get("date"))
        if d is None or not isinstance(r.get("subscribers"), (int, float)):
            continue
        by_day.setdefault(d, {})[r.get("channel")] = int(r["subscribers"])
    series = []
    latest: dict = {}
    for d in sorted(by_day):
        latest.update(by_day[d])
        series.append((d, dict(latest)))
    channel_rows = []
    if series:
        end_day, end = series[-1]
        month_ago = [s for s in series if s[0] <= end_day - _dt.timedelta(days=30)]
        then = month_ago[-1][1] if month_ago else None
        for code, (handle, lang, url) in _CHANNEL_LABELS.items():
            now = end.get(code)
            if now is None:
                continue
            before = (then or {}).get(code)
            channel_rows.append({"handle": handle, "language": lang, "url": url,
                                 "now": now, "gain_30d": (now - before) if before is not None else None,
                                 "pct_30d": _pct(now, before)})
        # One bar per week: the total on the last snapshot of each week.
        weekly_subs = []
        cursor = end_day
        while cursor >= series[0][0] and len(weekly_subs) < MEDIA_KIT_CHART_WEEKS:
            snap = [s for s in series if s[0] <= cursor]
            if not snap:
                break
            weekly_subs.append((snap[-1][0], sum(snap[-1][1].values())))
            cursor -= _dt.timedelta(days=7)
        weekly_subs.reverse()
        out["subs_chart"] = _bar_chart_svg(
            [(_short_date(d), v) for d, v in weekly_subs],
            title="YouTube subscribers across all three channels, by week", unit="subscribers")
        out["weekly_subs"] = [{"week": _short_date(d), "value": v} for d, v in weekly_subs]
        out["subs_now"] = _fmt_count(sum(end.values()))
        out["subs_first"] = {"date": _short_date(series[0][0]),
                             "value": _fmt_count(sum(series[0][1].values()))}
        total_then = sum(then.values()) if then else None
        out["subs_gain_30d"] = (_fmt_count(sum(end.values()) - total_then)
                                if total_then is not None else None)
        out["subs_pct_30d"] = _pct(sum(end.values()), total_then)
        out["as_of"] = end_day.isoformat()
    else:
        out.update({"subs_chart": "", "weekly_subs": [], "subs_now": "—",
                    "subs_first": None, "subs_gain_30d": None, "subs_pct_30d": None})
    out["youtube_channels"] = [dict(r, now=_fmt_count(r["now"]),
                                    gain_30d=(f"{r['gain_30d']:+,}" if r["gain_30d"] is not None else "—"))
                               for r in channel_rows]
    ranked = [r for r in channel_rows if r["pct_30d"] is not None]
    ranked.sort(key=lambda r: -r["pct_30d"])
    out["fastest_channel"] = ranked[0] if ranked else None

    # YouTube views over the Analytics day series (the view-flow source the
    # alarms use; the lifetime counter is a lower bound for Shorts).
    yt = _load_json_quiet(ROOT / "api" / "youtube_stats.json") or {}
    days: set = set()
    views = 0
    for ch in (yt.get("channels") or {}).values():
        for row in ch.get("day_series") or []:
            if isinstance(row, dict) and isinstance(row.get("views"), (int, float)):
                days.add(row.get("day"))
                views += int(row["views"])
    out["youtube_views_window"] = _fmt_count(views) if days else "—"
    out["youtube_window_days"] = len(days)

    # Followers on every channel that reports one; a dash where none does.
    spotify = _load_json_quiet(ROOT / "api" / "spotify_stats.json") or {}
    sp_shows = [v for v in (spotify.get("shows") or {}).values() if isinstance(v, dict)]
    sp_followers = (sum(int(v.get("followers") or 0) for v in sp_shows)
                    if sp_shows else None)
    apple = _load_json_quiet(ROOT / "api" / "apple_ratings.json") or {}
    ap_rows = [v for v in (apple.get("shows") or {}).values() if isinstance(v, dict)]
    ratings = sum(int(v.get("rating_count") or 0) for v in ap_rows) if ap_rows else None
    bd = _load_json_quiet(ROOT / "api" / "buttondown_stats.json") or {}
    newsletter = bd.get("subscriber_count") if isinstance(bd.get("subscriber_count"), int) else None
    head = (_load_json_quiet(ROOT / "api" / "audience_headline.json") or {}).get("network") or {}
    channels = [{"name": f"YouTube {r['handle']}", "url": r["url"], "measure": "subscribers",
                 "now": r["now"], "change": r["gain_30d"]}
                for r in out["youtube_channels"]]
    channels += [
        {"name": "Spotify", "url": "", "measure": "followers, every show listed there",
         "now": _fmt_count(sp_followers), "change": "—"},
        {"name": "Apple Podcasts", "url": "", "measure": "ratings (Apple does not publish follower counts)",
         "now": _fmt_count(ratings), "change": "—"},
        {"name": "Email newsletters", "url": "join.html", "measure": "subscribers",
         "now": _fmt_count(newsletter), "change": "—"},
        {"name": "X @nerranetwork", "url": "https://x.com/nerranetwork", "measure": "followers (not measured yet)",
         "now": "—", "change": "—"},
        {"name": "Podcast apps (RSS)", "url": "how-to-listen.html",
         "measure": "downloads in 30 days (apps do not report subscribers)",
         "now": _fmt_count(head.get("downloads_30d")), "change": "—"},
    ]
    out["channels"] = channels
    followers = [v for v in (sum(r["now"] for r in channel_rows) if channel_rows else None,
                             sp_followers, newsletter) if isinstance(v, int)]
    out["followers_total"] = _fmt_count(sum(followers)) if followers else "—"

    # What comes next: the brand's plans, filled with today's counts.
    def _live_video_feeds() -> int:
        import re as _re
        n = 0
        cutoff = _dt.date.today() - _dt.timedelta(days=45)
        for f in ROOT.glob("*.video.rss"):
            m = _re.search(r"<pubDate>[^<]*?(\d{1,2} \w{3} \d{4})", f.read_text(encoding="utf-8", errors="ignore"))
            if m:
                try:
                    if _dt.datetime.strptime(m.group(1), "%d %b %Y").date() >= cutoff:
                        n += 1
                except ValueError:
                    pass
        return n

    apple_n = sum(1 for s in shows
                  if _apple_links_for(s["slug"], s.get("apple_podcasts_url")).get("apple_podcasts_url"))
    spotify_n = sum(1 for s in shows if _spotify_url_for(s["slug"], s.get("spotify_url")))
    video_n = _live_video_feeds()
    from engine.utils import number_to_words
    fill = {"apple": apple_n, "spotify": spotify_n, "shows": len(shows),
            "video_words": number_to_words(video_n).capitalize() if video_n else ""}
    out["next"] = [{"heading": h, "body": body.format(**fill)}
                   for h, body in _brand.GROWTH_NEXT
                   if not ("{video_words}" in body and not video_n)]
    return out


#: Pages whose share image a partner is most likely to want (Oct 21 2026).
MEDIA_KIT_PAGE_CARDS = (
    ("start-here", "Start here"), ("mira", "Mira, the AI host"),
    ("claims", "Claims and corrections"), ("how-to-listen", "How to listen"),
    ("join", "Join"), ("topics", "Topics"),
)
def _media_kit_marketing(shows: list) -> dict:
    """Everything a partner needs to promote the network: each show's cover
    and share image, page share images, the Apple badge,
    copy-ready posts, links and handles, and the usage rules. Files are
    listed only when they exist in the repo, so a link never 404s."""
    from engine import brand as _brand

    def _exists(rel: str) -> bool:
        return bool(rel) and (ROOT / rel).is_file()

    def _thumb(cover: str) -> str:
        stem = Path(cover).with_suffix("")
        for cand in (f"{stem}-400.webp", cover):
            if _exists(cand):
                return cand
        return ""

    art = []
    ordered = ([s for s in shows if s["slug"] in _brand.FLAGSHIP_SHOW_SLUGS]
               + [s for s in shows if s["slug"] not in _brand.FLAGSHIP_SHOW_SLUGS])
    for s in ordered:
        cover = s.get("podcast_image") or ""
        card = f"assets/share/shows/{s['slug']}.jpg"
        apple = _apple_links_for(s["slug"], s.get("apple_podcasts_url")).get("apple_podcasts_url") or ""
        art.append({
            "name": s["name"], "show_page": s.get("show_page") or "",
            "cover": cover if _exists(cover) else "",
            "thumb": _thumb(cover) if _exists(cover) else "",
            "card": card if _exists(card) else "",
            "feed": f"https://nerranetwork.com/{s['rss_file']}" if s.get("rss_file") else "",
            "apple": apple, "spotify": _spotify_url_for(s["slug"], s.get("spotify_url")) or "",
        })
    pages = [{"label": label, "path": f"assets/share/pages/{stem}.jpg"}
             for stem, label in MEDIA_KIT_PAGE_CARDS
             if _exists(f"assets/share/pages/{stem}.jpg")]
    badge = "assets/badges/listen-on-apple-podcasts.svg"
    return {
        "show_art": art,
        "page_cards": pages,
        "apple_badge": badge if _exists(badge) else "",
        "posts": _brand.marketing_posts(),
        "usage": _brand.BRAND_USAGE,
        "social": network_social_links(),
    }


def generate_press_page(*, dry_run=False, output_dir=None):
    """Generate the media kit (``press.html``; ``media-kit.html`` forwards).

    Oct 21 2026: rebuilt from a static press page into the kit a publicist
    or journalist works from. Every number is read from a committed file at
    render time (audience, YouTube, claims, guests, books), so the nightly
    ``--static-pages`` regen keeps it current as the network grows; every
    claim about the network comes from ``engine.brand``."""
    from engine import brand as _brand

    env = _get_jinja_env()
    template = env.get_template("press.html.j2")
    shows_count = _public_show_count_cached()
    languages = _listening_languages()
    shows = [s for s in _public_shows(_build_all_shows_list())]
    flagships = [s for s in shows if s["slug"] in _brand.FLAGSHIP_SHOW_SLUGS]
    others = [s for s in shows if s["slug"] not in _brand.FLAGSHIP_SHOW_SLUGS]
    audience = _media_kit_audience()
    growth = _media_kit_growth(shows)
    marketing = _media_kit_marketing(shows)
    if not dry_run and output_dir is None:
        build_media_kit_zip()

    context = {
        "path_prefix": "",
        "page_title": "Media Kit — Nerra Network",
        "page_description": ("The Nerra Network media kit: measured audience and growth on every "
                             "channel, how to book a guest with Mira, founder bios, copy-ready "
                             "posts and boilerplate, logos and art to download."),
        "meta_description": (f"Nerra Network media kit. {_brand.NETWORK_TAGLINE} "
                             "Measured audience and growth, guest booking for The Age of AI "
                             "and Nerra Voices, founder bios, copy-ready posts, logos and art."),
        "meta_keywords": "Nerra Network media kit, press kit, podcast media kit, Mira AI host, book a podcast guest, Patrick Novak",
        "theme_color": "#6B47FF",
        "og_image": "",
        "canonical_url": "https://nerranetwork.com/press.html",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
        # Free shows only (Oct 18 2026); the members-only desks are named
        # separately in the template.
        "shows_count": shows_count,
        "members_shows_count": _members_show_count(),
        "total_episodes": _count_total_episodes(),
        "language_names": [_brand.LANGUAGE_NAMES.get(c, c) for c in languages],
        "boilerplate": _brand.network_boilerplate(shows_count, languages),
        "founders": _brand.FOUNDERS,
        "press_email": _brand.PRESS_EMAIL,
        "audience": audience,
        "growth": growth,
        "history": _network_history(),
        "marketing": marketing,
        "interview_shows": _media_kit_interview_shows(),
        "trust": _media_kit_trust(),
        "books": _media_kit_books(),
        "flagship_shows": flagships,
        "kit_shows": others,
        "logos": [{"path": rel, "png": _media_kit_png(rel) if (ROOT / _media_kit_png(rel)).exists() else "",
                   "label": label, "bg": bg}
                  for rel, label, bg in MEDIA_KIT_LOGOS if (ROOT / rel).exists()],
        "zip_path": MEDIA_KIT_ZIP,
        "art_path": MEDIA_KIT_ART,
    }

    html = template.render(**context)
    out_path = (Path(output_dir) if output_dir else ROOT) / "press.html"

    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def _sponsor_audience(max_rows: int = 12) -> dict:
    """Audience figures for ``sponsor.html`` from the committed
    ``api/audience_headline.json`` — the same file the dashboard's first
    tile reads. An unmeasured figure is a dash, never 0; a show appears only
    when at least one of its figures is measured, ordered by 30-day
    downloads."""
    def fmt(v):
        return "—" if v is None else f"{int(v):,}"

    try:
        data = json.loads((ROOT / "api" / "audience_headline.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — the page renders without numbers
        data = {}
    net = data.get("network") or {}
    names = {s["slug"]: s for s in _build_all_shows_list()}
    rows = []
    for slug, s in (data.get("shows") or {}).items():
        meta = names.get(slug)
        if not meta or not meta.get("has_feed", True):
            continue
        dl = s.get("downloads_30d")
        yt = (s.get("youtube") or {}).get("views")
        if dl is None and not yt:
            continue
        rows.append({
            "name": meta["name"], "page": meta.get("show_page") or "",
            "sort": dl or 0,
            "downloads_30d": fmt(dl),
            "youtube_views": fmt(yt) if yt else "—",
        })
    rows.sort(key=lambda r: -r["sort"])
    return {
        "as_of": data.get("as_of") or "—",
        "downloads_30d": fmt(net.get("downloads_30d")),
        "downloads_7d": fmt(net.get("downloads_7d")),
        "youtube_views": fmt((net.get("youtube") or {}).get("views")),
        "shows": rows[:max_rows],
    }


def _brand_founding_date() -> str:
    from engine import brand as _brand
    return _brand.NETWORK_FOUNDING_DATE


def _network_history() -> dict:
    """When the network was named and when measurement began (Oct 21 2026),
    for the two kits: from engine.brand, never typed in a template."""
    from engine import brand as _brand
    return {"named": _brand.NETWORK_NAMED_TEXT,
            "measured": _brand.MEASUREMENT_STARTED_TEXT,
            "note": _brand.network_history_note()}


def _sponsor_package_reach(packages: list) -> list:
    """Each sponsor package with its MEASURED reach and its shows.

    Reach is the sum of the package's shows' 30-day downloads and YouTube
    views from ``api/audience_headline.json`` (the numbers the media kit and
    the dashboard print). A show OP3 has not indexed is counted as
    unmeasured, never as zero, and the page says how many of the package's
    shows were measured. The open-ended package lists the free shows no
    other package names (never an interview show: they carry no sponsor)."""
    from engine import brand as _brand

    def fmt(v):
        return "—" if v is None else f"{int(v):,}"

    data = _load_json_quiet(ROOT / "api" / "audience_headline.json") or {}
    per_show = data.get("shows") or {}
    public = [s for s in _public_shows(_build_all_shows_list())]
    by_slug = {s["slug"]: s for s in public}
    named = {slug for pkg in packages for slug in pkg["shows"]}
    never = set(_brand.HUMAN_REVIEW_SHOW_SLUGS)
    out = []
    for pkg in packages:
        row = dict(pkg)
        slugs = [s for s in pkg["shows"] if s in by_slug]
        if not pkg["shows"]:
            row["show_links"] = [
                {"name": s["name"], "page": s.get("show_page") or ""}
                for s in public if s["slug"] not in named and s["slug"] not in never]
            row["reach"] = None
            out.append(row)
            continue
        downloads = [per_show.get(s, {}).get("downloads_30d") for s in slugs]
        measured = [v for v in downloads if v is not None]
        views = [((per_show.get(s, {}).get("youtube") or {}).get("views") or 0) for s in slugs]
        row["show_links"] = [{"name": by_slug[s]["name"], "page": by_slug[s].get("show_page") or ""}
                             for s in slugs]
        row["reach"] = {
            "downloads_30d": fmt(sum(measured)) if measured else "—",
            "youtube_views": fmt(sum(views)) if any(views) else "—",
            "measured": len(measured),
            "count": len(slugs),
        }
        out.append(row)
    return out


def generate_sponsor_page(*, dry_run=False, output_dir=None):
    """Generate ``sponsor.html`` — the advertising and sponsorship kit.

    Oct 11 2026: the audience and the rules. Oct 21 2026 (operator): the
    full kit beside the media kit, in its voice and from its numbers: the
    landing page's tagline and promise, measured audience and growth, the
    packages and rates from ``engine.brand.SPONSOR_PACKAGES`` with each one's
    measured reach, the terms every booking carries, how a booking runs and
    the rules (``sponsor_policy`` global). The nightly ``--static-pages``
    regen keeps the numbers current; the rates change only in brand."""
    from engine import brand as _brand

    env = _get_jinja_env()
    template = env.get_template("sponsor_page.html.j2")
    shows = [s for s in _public_shows(_build_all_shows_list())]
    kit = _brand.sponsor_kit()
    kit["packages"] = _sponsor_package_reach(kit["packages"])
    context = {
        "path_prefix": "",
        "page_title": "Advertise and sponsor | Nerra Network",
        "page_description": ("The Nerra Network sponsorship kit: measured audience and growth, "
                             "packages and rates for the free shows, and the rules every "
                             "sponsor works under."),
        "meta_description": ("Advertise on the Nerra Network: measured downloads and YouTube views "
                             "by show, sponsorship packages and rates for SpaceX Daily, Tesla "
                             "Shorts Time, Nerra Daily and the AI, science and markets shows, "
                             "and the rules every sponsor accepts."),
        "meta_keywords": ("advertise podcast, podcast sponsorship, Nerra Network sponsor, "
                          "SpaceX podcast sponsor, Tesla podcast sponsor, AI podcast sponsor"),
        "theme_color": "#6B47FF",
        "og_image": "",
        "canonical_url": _brand.SPONSOR_KIT_URL,
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
        # "Every episode is free" follows this number: free shows only.
        "published_show_count": _public_show_count_cached(),
        "listening_language_count": len(_listening_languages()),
        "total_episodes": f"{_count_total_episodes():,}",
        "audience": _sponsor_audience(),
        "growth": _media_kit_growth(shows),
        "kit": kit,
        "history": _network_history(),
        "interview_show_names": [s["name"] for s in _build_all_shows_list()
                                 if s["slug"] in _brand.HUMAN_REVIEW_SHOW_SLUGS],
    }
    html = template.render(**context)
    out_path = (Path(output_dir) if output_dir else ROOT) / "sponsor.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


GUEST_PICKS_SHOWS = ("age_of_ai", "nerra_voices")
GUEST_PICKS_HEADINGS = {
    "age_of_ai": "The bets they can't prove yet",
    "nerra_voices": "What they wish more people understood",
}


def guest_picks_context(data):
    """Template context for ``guest-picks.html`` from the JSON that
    ``pipelines/voices/referrals.py`` writes (see its export_page_data)."""
    from pipelines.voices.shows import get_show
    shows = []
    meta = {}
    for slug in GUEST_PICKS_SHOWS:
        s = get_show(slug)
        meta[slug] = {"slug": slug, "name": s.name, "color": s.brand_color, "page": s.page,
                      "apply_page": s.apply_page, "question": s.closing_question}
        shows.append(meta[slug])
    data = data if isinstance(data, dict) else {}
    episodes = [e for e in (data.get("episodes") or [])
                if isinstance(e, dict) and e.get("show") in meta and isinstance(e.get("picks"), dict)]

    def item(e, **fields):
        return {"show": e["show"], "show_name": meta[e["show"]]["name"],
                "color": meta[e["show"]]["color"], "guest": e.get("guest") or "",
                "episode": e.get("episode"), "url": e.get("url") or "", **fields}

    books, advice, inspiration = [], [], []
    closing = {slug: [] for slug in GUEST_PICKS_SHOWS}
    for e in episodes:
        p = e["picks"]
        b = p.get("book") or {}
        if b.get("title"):
            books.append(item(e, title=b["title"], author=b.get("author") or "", why=b.get("why") or ""))
        a = p.get("advice") or {}
        if a.get("text"):
            advice.append(item(e, text=a["text"], source=a.get("source") or ""))
        i = p.get("inspiration") or {}
        if i.get("who"):
            inspiration.append(item(e, who=i["who"], why=i.get("why") or ""))
        if p.get("bet"):
            closing[e["show"]].append(item(e, text=p["bet"]))
    referrals = []
    for r in data.get("referrals") or []:
        if isinstance(r, dict) and r.get("show") in meta and r.get("name"):
            referrals.append({**r, "color": meta[r["show"]]["color"]})
    return {
        "shows": shows,
        "episodes": episodes,
        "books": books,
        "advice": advice,
        "inspiration": inspiration,
        "closing": [{"slug": slug, "show_name": meta[slug]["name"], "question": meta[slug]["question"],
                     "heading": GUEST_PICKS_HEADINGS[slug], "answers": closing[slug]}
                    for slug in GUEST_PICKS_SHOWS],
        "referrals": referrals,
        "updated": data.get("updated") or "",
    }


def generate_guest_picks_page(*, dry_run=False, output_dir=None, data_path=None):
    """Generate ``guest-picks.html`` (Oct 15 2026): the books, advice,
    inspirations and closing answers of every Age of AI and Nerra Voices
    guest, and the people they recommended Mira interview next. Reads
    ``site/data/guest_picks.json`` (pipelines/voices/referrals.py, daily);
    a missing file renders the empty state."""
    import json as _json
    path = Path(data_path) if data_path else ROOT / "site" / "data" / "guest_picks.json"
    data = {}
    try:
        if path.exists():
            data = _json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"Warning: could not load {path.name}: {exc}")
    env = _get_jinja_env()
    template = env.get_template("guest_picks.html.j2")
    context = {
        "path_prefix": "",
        "page_title": "Guest Picks: books, advice and who to interview next | Nerra Network",
        "page_description": (
            "The books, best advice, inspirations and bets of every guest on The Age of AI "
            "and Nerra Voices, and the people they would have Mira interview next."
        ),
        "meta_description": (
            "Every guest on The Age of AI and Nerra Voices names a book, the best advice "
            "they were ever given, who inspires them, and who Mira should interview next. "
            "Here are all their answers."
        ),
        "meta_keywords": (
            "The Age of AI podcast, Nerra Voices, guest book recommendations, best advice, "
            "podcast guest picks, Mira AI host"
        ),
        "theme_color": "#7C3AED",
        "og_image": "",
        "canonical_url": f"{GITHUB_RAW}/guest-picks.html",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
        **guest_picks_context(data),
    }
    html = template.render(**context)
    out_path = (Path(output_dir) if output_dir else ROOT) / "guest-picks.html"
    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def generate_editorial_page(*, dry_run=False, output_dir=None):
    """Generate ``editorial.html`` — the methodology / editorial-process
    page added in Phase 5 of the May 2026 strategic audit. It's the
    highest-leverage trust artifact for an AI-narrated network because
    listeners can see *how* stories are selected, *how* the LLM is
    constrained, and *how* fallback paths work, separate from the
    AI-disclosure page (which only covers *that* AI is used).

    ``output_dir`` (Sep 2026) lets a test render into a temp directory;
    ``None`` keeps the production path (the repo root) byte-identical.
    """
    env = _get_jinja_env()
    template = env.get_template("editorial.html.j2")

    context = {
        "path_prefix": "",
        "page_title": "Editorial process — Nerra Network",
        "page_description": "How Nerra Network selects, fact-checks, and produces every episode. The editorial process behind our AI-narrated podcasts.",
        "meta_description": "How Nerra Network selects, fact-checks, and produces every episode. The editorial process behind our AI-narrated podcasts.",
        "meta_keywords": "Nerra Network editorial, podcast methodology, AI podcast process, how AI podcasts are made",
        "theme_color": "#6B47FF",
        "og_image": "",
        "canonical_url": "https://nerranetwork.com/editorial.html",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
    }

    html = template.render(**context)
    out_path = Path(output_dir) / "editorial.html" if output_dir else ROOT / "editorial.html"

    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


# ---------------------------------------------------------------------------
# Computed page claims (Oct 7 2026 site review)
# ---------------------------------------------------------------------------
#
# The trust pages typed facts that the registry and the show YAMLs already
# hold, and every one of them had gone stale: the AI disclosure said English
# shows were all voiced by Patrick's clone and "eighteen shows publish
# daily", the FAQ listed cadences from before the June move, support/about
# said "four languages" as a literal. These read the record instead.

#: What each production voice id is, for the AI disclosure. A voice id the
#: map does not know renders as a plain Grok TTS voice, never a guess.
_VOICE_DESCRIPTIONS = {
    "kdif6sqjcyiq": "A custom voice trained on founder Patrick Novak's own speech",
    "0vscf8u8yrxc": "Dan's custom voice, single narrator",
    "0b875ae2": "A custom Russian voice (Olya)",
}


def _published_show_ids() -> list:
    """Registry slugs that have a feed file — the shows that publish. A
    show with no feed yet (Nerra Voices) is not counted as one."""
    return [slug for slug, cfg in NETWORK_SHOWS.items()
            if cfg.get("rss_file") and (ROOT / cfg["rss_file"]).exists()]


@functools.lru_cache(maxsize=None)
def _registry_show_config(slug):
    """The loaded ``shows/<slug>.yaml``, or None (registry-only shows).

    Cached for the process (Oct 18 2026): the homepage render loaded 145
    show YAMLs through the pure-Python loader — 15 of its 18 seconds — and
    the page is rebuilt ~26 times a day by the finalize jobs alone."""
    path = SHOWS_DIR / f"{slug}.yaml"
    if not path.is_file():
        return None
    try:
        from engine.config import load_config
        return load_config(path)
    except Exception:  # noqa: BLE001 — a bad YAML must not break a page
        return None


@functools.lru_cache(maxsize=None)
def _listening_languages() -> list:
    """Every language a listener can hear: each show's page language plus
    every enabled multilingual track. Sorted codes, ``en`` first.
    Cached for the process — it walks every show YAML (Oct 18 2026)."""
    return _show_lang.site_languages(NETWORK_SHOWS)


def _registry_order() -> list:
    return sorted(NETWORK_SHOWS, key=lambda s: NETWORK_SHOWS[s].get("display_order", 999))


def _narration_groups() -> list:
    """Who voices which show, from the YAML ``tts`` blocks: a list of
    ``{"key", "label", "shows": [{"name", "page"}]}``, largest group first.
    Mira's shows come from engine.brand; a dialogue show names its
    speakers from ``tts.dialogue_voices``."""
    from engine.brand import MIRA_NEWS_SHOW_SLUGS, MIRA_SHOW_SLUGS

    groups: dict = {}
    published = set(_published_show_ids())
    for slug in _registry_order():
        if slug not in published:
            continue
        cfg = _registry_show_config(slug)
        tts = getattr(cfg, "tts", None) if cfg else None
        voice = str(getattr(tts, "voice_id", "") or "")
        if slug in MIRA_SHOW_SLUGS or slug in MIRA_NEWS_SHOW_SLUGS or voice == "ara":
            key, label = "mira", (
                "Mira, an AI host persona that introduces herself as one. "
                "On the interview shows the guests are real people speaking "
                "in their own voices.")
        elif tts is not None and getattr(tts, "dialogue_mode", False):
            names = [str(n).title() for n in (getattr(tts, "dialogue_voices", None) or {})]
            key = "dialogue"
            label = ("Two custom voices in conversation"
                     + (f": {' and '.join(names)}" if names else ""))
        elif voice in _VOICE_DESCRIPTIONS:
            key, label = voice, _VOICE_DESCRIPTIONS[voice]
        else:
            key, label = "other", "A Grok text-to-speech voice"
        group = groups.setdefault(key, {"key": key, "label": label, "shows": []})
        group["shows"].append({
            "name": NETWORK_SHOWS[slug]["name"],
            "page": NETWORK_SHOWS[slug].get("show_page", ""),
        })
    return sorted(groups.values(), key=lambda g: -len(g["shows"]))


def _cadence_exceptions() -> list:
    """``[(schedule, [show names])]`` for every publishing show whose
    registry ``schedule`` is not daily, grouped by schedule string in
    registry order. engine.cadence decides what "daily" means."""
    from engine.cadence import cadence_adjective

    out: dict = {}
    published = set(_published_show_ids())
    for slug in _registry_order():
        cfg = NETWORK_SHOWS[slug]
        sched = str(cfg.get("schedule") or "").strip()
        if slug not in published or not sched or cadence_adjective(sched) == "daily":
            continue
        out.setdefault(sched, []).append(cfg["name"])
    return list(out.items())


def _cadence_answer() -> str:
    """The FAQ's "How often" answer, used verbatim by the page and by its
    FAQPage JSON-LD so the two cannot disagree."""
    parts = ["Most shows publish daily, weekends included."]
    exceptions = _cadence_exceptions()
    if exceptions:
        parts.append("The exceptions, by schedule:")
        for sched, names in exceptions:
            parts.append(f"{sched}: {'; '.join(names)}.")
    parts.append("Each show page lists its exact schedule.")
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Legal / trust pages (Sep 2026 website review)
# ---------------------------------------------------------------------------
#
# ai-disclosure.html, privacy-policy.html and terms-of-service.html were
# hand-written files: a different font (Inter), no shared nav/footer, no
# meta description or canonical, and copy that had drifted from the rest
# of the site (the AI disclosure claimed every episode was personally
# reviewed before publication — the editorial page said otherwise). They
# are the pages every footer, every AI badge, and every feed description
# points at, so they now render from templates on the shared chrome.

_LEGAL_PAGES = {
    "ai_disclosure": {
        "template": "ai_disclosure.html.j2",
        "out": "ai-disclosure.html",
        "title": "AI Disclosure — Nerra Network",
        "description": (
            "How Nerra Network uses AI: what is automated (writing, narration, "
            "imagery, translation), what humans own (briefs, sources, "
            "standards, corrections), and the source-integrity safeguards "
            "between the two."
        ),
        "keywords": "AI disclosure, AI podcast transparency, AI-narrated podcast, Nerra Network AI policy",
    },
    "privacy_policy": {
        "template": "privacy_policy.html.j2",
        "out": "privacy-policy.html",
        "title": "Privacy Policy — Nerra Network",
        "description": (
            "What Nerra Network collects (an email address if you subscribe, "
            "consent-gated analytics, anonymised download counts), the services "
            "that process it, and your rights under PIPEDA and CASL."
        ),
        "keywords": "Nerra Network privacy policy, PIPEDA, CASL, podcast privacy",
    },
    "terms_of_service": {
        "template": "terms_of_service.html.j2",
        "out": "terms-of-service.html",
        "title": "Terms of Service — Nerra Network",
        "description": (
            "Terms for using nerranetwork.com, its podcast feeds, newsletters, "
            "memberships and donations, including the investment-content "
            "disclaimer and AI-produced content notice."
        ),
        "keywords": "Nerra Network terms of service, podcast terms, investment disclaimer",
    },
}

# Rendered into each legal page's "Updated" line. Bump when the copy
# changes materially; it is deliberately NOT the build date (a date that
# moves on every regeneration tells readers nothing).
LEGAL_PAGES_UPDATED_LABEL = "October 18, 2026"
#: A page whose copy changed after the shared label (Dec 1 2026: the privacy
#: policy names the first-touch details a signup keeps; Dec 15: the other
#: podcasts a member follows). The others keep the
#: shared label, so a page never says it was reviewed when it was not.
LEGAL_PAGE_UPDATED_OVERRIDES = {
    "privacy_policy": "December 23, 2026",
    "terms_of_service": "December 23, 2026",
}


def generate_legal_page(key, *, dry_run=False, output_dir=None):
    """Render one of the legal / trust pages from ``_LEGAL_PAGES``.

    ``output_dir`` (Oct 2026) renders into a scratch directory for tests;
    ``None`` writes to the repo root."""
    spec = _LEGAL_PAGES[key]
    env = _get_jinja_env()
    template = env.get_template(spec["template"])
    context = {
        "path_prefix": "",
        "page_title": spec["title"],
        "page_description": spec["description"],
        "meta_description": spec["description"],
        "meta_keywords": spec["keywords"],
        "theme_color": "#6B47FF",
        "og_image": "",
        "canonical_url": f"https://nerranetwork.com/{spec['out']}",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
        "updated_label": LEGAL_PAGE_UPDATED_OVERRIDES.get(key, LEGAL_PAGES_UPDATED_LABEL),
    }
    if key == "ai_disclosure":
        # Read from the YAMLs and the registry, never typed (Oct 7 2026).
        context["narration_groups"] = _narration_groups()
        # A Mira show with a page but no feed yet (Nerra Voices) is named as
        # upcoming, never listed as a show she voices today.
        from engine.brand import MIRA_SHOW_SLUGS as _mira_slugs
        _live = set(_published_show_ids())
        context["mira_upcoming"] = [
            {"name": NETWORK_SHOWS[s]["name"], "page": NETWORK_SHOWS[s].get("show_page", "")}
            for s in _mira_slugs if s in NETWORK_SHOWS and s not in _live]
        context["published_show_count"] = len(_published_show_ids())
        context["listening_language_count"] = len(_listening_languages())
    html = template.render(**context)
    out_path = (Path(output_dir) if output_dir else ROOT) / spec["out"]
    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None
    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def generate_legal_pages(*, dry_run=False):
    return [generate_legal_page(k, dry_run=dry_run) for k in _LEGAL_PAGES]


def generate_static_pages(*, dry_run=False):
    """Regenerate every cheap, data-light page in one call.

    Sep 2026 review: the nightly ran ``--start-here --faq --about`` and
    ``--how-to-listen`` but nothing regenerated editorial / press /
    contact / gallery / books / 404 / the legal pages between full
    ``--all`` runs, so template fixes on those pages could sit unpublished
    for weeks. One flag, one list, nothing left out."""
    generate_start_here_page(dry_run=dry_run)
    generate_about_page(dry_run=dry_run)
    generate_faq_page(dry_run=dry_run)
    generate_how_to_listen_page(dry_run=dry_run)
    generate_press_page(dry_run=dry_run)
    generate_sponsor_page(dry_run=dry_run)
    generate_guest_picks_page(dry_run=dry_run)
    generate_contact_page(dry_run=dry_run)
    generate_editorial_page(dry_run=dry_run)
    generate_legal_pages(dry_run=dry_run)
    generate_gallery_page(dry_run=dry_run)
    generate_books_page(dry_run=dry_run)
    generate_404_page(dry_run=dry_run)
    generate_offline_page(dry_run=dry_run)
    generate_add_feed_page(dry_run=dry_run)
    generate_app_page(dry_run=dry_run)
    generate_mira_page(dry_run=dry_run)
    generate_explore_page(dry_run=dry_run)
    generate_topic_hub_pages(dry_run=dry_run)
    generate_personal_interest_page(dry_run=dry_run)
    generate_specials_page(dry_run=dry_run)
    generate_claims_pages(dry_run=dry_run)
    generate_redirect_stubs(dry_run=dry_run)
    generate_language_hub_pages(dry_run=dry_run)
    generate_llms_txt(dry_run=dry_run)


# ---------------------------------------------------------------------------
# Claims & corrections ledger pages (Oct 1 2026)
# ---------------------------------------------------------------------------
#
# Operator-directed: a public, transparent claims-and-corrections process for
# every show. The source-integrity gate's failure policy moved from strip to
# FLAG the same day — a claim the check cannot confirm is published and
# marked, re-checked nightly, never removed — and the record that makes that
# honest is these pages: /claims.html (the process, owned by engine.brand,
# plus every show's totals) and /claims/<slug>.html (one page per show with
# a YAML: every claim's status for the last 30 days, episode by episode, and
# every correction filed). Readers are engine/claims_ledger.py; nothing on
# the page is typed.
#
# Sep 3 contract: both are in generate_static_pages() and --all, and the
# sitemap lists them from claims_page_paths() — the SAME list this generator
# writes — never a glob, so a page that was not built is never advertised.

#: Window every ledger page reports over.
CLAIMS_PAGES_DAYS = 30


def claims_page_slugs() -> list:
    """Every registered show that has a ``shows/<slug>.yaml`` — the shows a
    ``claims/<slug>.html`` is written for, in registry order. Registry-only
    shows (Nerra Daily) appear on the network page as "not applicable" and
    get no page of their own."""
    return [slug for slug in NETWORK_SHOWS if (SHOWS_DIR / f"{slug}.yaml").is_file()]


def claims_page_paths() -> list:
    """The site-relative paths generate_claims_pages writes, network page
    first. The sitemap reads this list."""
    return ["claims.html"] + [f"claims/{slug}.html" for slug in claims_page_slugs()]


def _claims_network_ledger(all_shows, *, days=None, today=None, digests_root=None):
    """The network ledger ``claims.html`` renders: every registered show in
    display order, over the claims pages' window. ONE function so any other
    surface quoting the network's claim counts (the homepage's record
    strip) reads exactly the numbers the claims page prints."""
    from engine import claims_ledger as _ledger

    ordered = [s["slug"] for s in all_shows if s["slug"] in NETWORK_SHOWS]
    ordered += [s for s in NETWORK_SHOWS if s not in ordered]
    return _ledger.network_ledger(
        ordered, days=CLAIMS_PAGES_DAYS if days is None else days,
        today=today, digests_root=digests_root)


def generate_claims_pages(*, dry_run=False, output_dir=None, digests_root=None,
                          today=None, days=CLAIMS_PAGES_DAYS, slugs=None,
                          network_page=True):
    """Write ``claims.html`` and ``claims/<slug>.html`` for every YAML show.

    ``output_dir`` renders into a scratch tree (tests; ``None`` = the repo
    root), ``digests_root`` points the reader at a scratch ``digests/`` tree,
    ``today`` pins the window. ``slugs`` limits the per-show pages written
    (``[]`` = none); ``network_page`` says whether ``claims.html`` is
    rebuilt. Returns the site-relative paths written.

    **The per-show regeneration (``--show <slug>``) must write ONLY its own
    ``claims/<slug>.html``** (2026-10-02). On its first morning this
    function rebuilt the network page on every show run; two show runs
    minutes apart both carried a different ``claims.html``, the commit
    step's rebase could not three-way merge generated HTML, every retry
    failed on that one file, and eleven episodes (Tesla, SpaceX, Omni
    View, MIT, MAB, two desks) were diverted into recovery branches
    instead of main — so Nerra Daily built from four shows and GitHub's
    late cron produced second copies. A file every show run rewrites is a
    file every show run conflicts on. The network page belongs to the
    passes that are serialized or conflict-tolerant: ``--network`` (the
    finalize job, whose commit loop keeps origin's copy on conflict),
    ``--static-pages`` (nightly) and ``--all``.
    """
    from engine import claims_ledger as _ledger

    env = _get_jinja_env()
    template = env.get_template("claims_page.html.j2")
    base = Path(output_dir) if output_dir else ROOT
    all_shows = _build_all_shows_list()
    by_slug = {s["slug"]: s for s in all_shows}
    page_slugs = claims_page_slugs()
    wanted = [s for s in page_slugs if (slugs is None or s in set(slugs))]
    written = []

    def _blog_url(slug, episode):
        return _blog_url_for_episode(slug, episode_num=episode)

    common = {
        "theme_color": "#6B47FF",
        "og_image": "",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": all_shows,
        "updated_label": LEGAL_PAGES_UPDATED_LABEL,
    }

    # Network page: one row per registered show, in display order.
    net = (_claims_network_ledger(all_shows, days=days, today=today,
                                  digests_root=digests_root)
           if network_page else {"shows": [], "totals": {}})
    rows = []
    for s in net["shows"]:
        meta = by_slug.get(s["slug"]) or {}
        rows.append({
            **s,
            "name": meta.get("name") or NETWORK_SHOWS.get(s["slug"], {}).get("name", s["slug"]),
            "show_page": meta.get("show_page", ""),
            "claims_page": f"claims/{s['slug']}.html" if s["slug"] in page_slugs else "",
        })
    _claims_title, description = SEO_PAGE_COPY["claims.html"]
    html = "" if not network_page else template.render(
        mode="network",
        path_prefix="",
        page_title=_claims_title,
        page_description=description,
        meta_description=description,
        meta_keywords="fact checking, claims ledger, corrections, AI podcast transparency, Nerra Network",
        canonical_url="https://nerranetwork.com/claims.html",
        shows=rows,
        totals=net["totals"],
        **common,
    )
    if network_page:
        out = base / "claims.html"
        if dry_run:
            print(f"[dry-run] Would write {out}")
        else:
            base.mkdir(parents=True, exist_ok=True)
            out.write_text(_strip_lone_surrogates(html), encoding="utf-8")
        written.append("claims.html")

    # One page per show with a YAML.
    out_dir = base / "claims"
    for slug in wanted:
        cfg = NETWORK_SHOWS[slug]
        ledger = _ledger.show_ledger(slug, days=days, today=today,
                                     digests_root=digests_root, blog_url_for=_blog_url)
        desc = (
            f"Every factual claim {cfg['name']} made in the last {days} days, "
            "with its verification status and every correction filed."
        )
        html = template.render(
            mode="show",
            path_prefix="../",
            page_title=f"{cfg['name']}: claims & corrections | Nerra Network",
            page_description=desc,
            meta_description=desc,
            meta_keywords=f"{cfg['name']} fact check, claims ledger, corrections, Nerra Network",
            canonical_url=f"https://nerranetwork.com/claims/{slug}.html",
            show_name=cfg["name"],
            show_slug=slug,
            show_page=cfg["show_page"],
            ledger=ledger,
            totals=ledger["totals"],
            **common,
        )
        path = out_dir / f"{slug}.html"
        if dry_run:
            print(f"[dry-run] Would write {path}")
        else:
            out_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
        written.append(f"claims/{slug}.html")

    if not dry_run:
        print(f"Wrote {len(written)} claims page(s) to {base}")
    return written


def generate_contact_page(*, dry_run=False, output_dir=None):
    """Generate the contact page.

    ``output_dir`` lets a test render into a scratch tree without touching
    the committed contact.html.
    """
    env = _get_jinja_env()
    template = env.get_template("contact.html.j2")

    context = {
        "path_prefix": "",
        "page_title": "Contact — Nerra Network",
        "page_description": "Get in touch with Nerra Network. Separate channels for press, partnerships, technical issues, privacy, and general inquiries.",
        "meta_description": "Contact Nerra Network — separate email channels for press, partnerships, technical issues, privacy, and general feedback.",
        "meta_keywords": "contact Nerra Network, press contact, podcast partnership, technical support",
        "theme_color": "#6B47FF",
        "og_image": "",
        "canonical_url": "https://nerranetwork.com/contact.html",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
    }

    html = template.render(**context)
    out_path = (Path(output_dir) if output_dir else ROOT) / "contact.html"

    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def generate_faq_page(*, dry_run=False, output_dir=None):
    """Generate the FAQ page with FAQPage JSON-LD schema."""
    env = _get_jinja_env()
    template = env.get_template("faq.html.j2")

    context = {
        "path_prefix": "",
        "page_title": "FAQ — Nerra Network",
        "page_description": "Common questions about Nerra Network, our shows, our AI-assisted editorial process, and how to support the network.",
        "meta_description": "Nerra Network FAQ — how we use AI, who hosts, when episodes release, how to subscribe and support, and our editorial stance.",
        "meta_keywords": "Nerra Network FAQ, podcast questions, AI podcast disclosure, podcast support",
        "theme_color": "#6B47FF",
        "og_image": "",
        "canonical_url": "https://nerranetwork.com/faq.html",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
        "cadence_answer": _cadence_answer(),
    }

    html = template.render(**context)
    out_path = (Path(output_dir) if output_dir else ROOT) / "faq.html"

    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


def generate_how_to_listen_page(*, dry_run=False, output_dir=None):
    """Generate the How-to-Listen guide page."""
    env = _get_jinja_env()
    template = env.get_template("how_to_listen.html.j2")

    context = {
        "path_prefix": "",
        "page_title": "How to Listen — Nerra Network",
        "page_description": "Subscribe to Nerra Network shows on Apple Podcasts, Spotify, or any RSS-compatible podcast app. Step-by-step guide for every show.",
        "meta_description": "How to subscribe to Nerra Network podcasts on Apple Podcasts, Spotify, and any RSS-compatible app. Complete show directory included.",
        "meta_keywords": "how to listen, subscribe podcast, Apple Podcasts, Spotify, RSS, Nerra Network",
        "theme_color": "#6B47FF",
        "og_image": "",
        "canonical_url": "https://nerranetwork.com/how-to-listen.html",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
    }

    html = template.render(**context)
    out_path = (Path(output_dir) if output_dir else ROOT) / "how-to-listen.html"

    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


#: Characters of plain-text preview per player card (the card clamps it to
#: two lines; the rest would ship in the page for nothing).
PLAYER_PREVIEW_CHARS = 160


def _player_cover_variant(podcast_image: str, suffix: str) -> str:
    """``assets/covers/x.jpg`` -> ``assets/covers/x<suffix>`` when that file
    is committed, else the original image."""
    base = podcast_image[:-4] if podcast_image.endswith(".jpg") else ""
    if base and (ROOT / f"{base}{suffix}").exists():
        return f"{base}{suffix}"
    return podcast_image


def _player_same_text(preview: str, title: str) -> bool:
    """True when one of the two is the other with an "Ep N:" label or a
    trailing ellipsis — the card would print the same sentence twice."""
    def norm(text: str) -> str:
        text = re.sub(r"^\s*Ep\s*\d+\s*[:—-]\s*", "", text, flags=re.I)
        return re.sub(r"\W+", " ", text.replace("...", "")).strip().lower()
    a, b = norm(preview), norm(title)
    return bool(a and b and (a in b or b in a))


def _player_episode_index() -> dict:
    """The player's compact episode index, from the committed summaries.

    Oct 7 2026: player.html fetched every show's summaries JSON (~5.7 MB of
    full digests) to show a title, a date and two lines of preview, and drew
    31 covers at 3000 px for 48 px slots (~10 MB). This is the part the page
    uses — show, id, title, date, audio URL routed through OP3 the way the
    blog player is (``engine.blog._measured_audio_url``), a preview from
    ``engine.summaries_ssr.plain_preview`` and the feed's own duration — and
    each show's 400 px WebP cover. Every summaries shape is read
    (``_records``), so Age of AI's ``{"episodes": [...]}`` file counts, and a
    show with no playable episode gets no entry (and so no filter chip).
    """
    from engine.blog import _measured_audio_url
    from engine.interviews import feed_durations
    from engine.summaries_ssr import _episode_number, _records, plain_preview

    shows: list = []
    episodes: list = []
    for cfg in NETWORK_SHOWS.values():
        slug = cfg["slug"]
        path = ROOT / cfg["json_path"]
        try:
            records = _records(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            records = []
        durations = feed_durations(ROOT / cfg["rss_file"]) if cfg.get("rss_file") else {}
        audio_dir = ""
        count = 0
        for rec in records:
            raw_audio = str(rec.get("audio_url") or "").strip()
            if not raw_audio:
                continue
            num = _episode_number(rec)
            date = str(rec.get("date") or "")
            title = (rec.get("episode_title") or rec.get("title")
                     or (f"Episode {num}" if num is not None else cfg["name"]))
            preview = plain_preview(
                str(rec.get("content") or rec.get("hook") or rec.get("summary") or ""),
                PLAYER_PREVIEW_CHARS,
            )
            # Most titles ARE the hook ("Ep 626: <hook>"), and the preview
            # leads with the hook, so the card would say it twice.
            if _player_same_text(preview, str(title)):
                preview = ""
            if not audio_dir:
                found = re.search(r"audio\.nerranetwork\.com/([^/]+)/", raw_audio)
                audio_dir = found.group(1) if found else ""
            episodes.append({
                # Same id the page has always stored in localStorage queues.
                "id": f"{slug}::{num if num is not None else date}",
                "show": slug,
                "title": str(title),
                "date": date,
                "audio": _measured_audio_url(raw_audio),
                "duration": durations.get(num) if num is not None else None,
                "preview": preview,
            })
            count += 1
        if not count:
            continue
        image = cfg["podcast_image"]
        shows.append({
            "slug": slug,
            "name": cfg["name"],
            "brand_color": cfg["brand_color"],
            "audio_dir": audio_dir,
            "cover": _player_cover_variant(image, "-400.webp"),
            "cover_fallback": image,
            "artwork": _player_cover_variant(image, "-800.webp"),
        })
    return {"shows": shows, "episodes": episodes}


def generate_player_page(*, dry_run=False, output_dir=None):
    """Generate the cross-show podcast player page.

    ``output_dir`` lets a test render into a temp directory (the
    ``generate_editorial_page`` idiom); the index is still read from ROOT.
    """
    from jinja2.utils import htmlsafe_json_dumps

    env = _get_jinja_env()
    template = env.get_template("player_page.html.j2")

    player_index = _player_episode_index()
    # Filter chips: only the shows the index actually has episodes for.
    player_shows = [
        {"slug": s["slug"], "name": s["name"], "brand_color": s["brand_color"]}
        for s in player_index["shows"]
    ]

    context = {
        "path_prefix": "",
        "page_title": "Player | Nerra Network",
        "meta_description": f"Listen to {len(player_shows)} Nerra Network shows in one player. Build your queue, reorder episodes, and discover new content.",
        "meta_keywords": "podcast player, Nerra Network, queue, playlist",
        "theme_color": "#6B47FF",
        "og_image": None,
        "canonical_url": f"{GITHUB_RAW}/player.html",
        "rss_url": "network.rss",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
        "player_shows": player_shows,
        # Compact separators: the index rides in the page (~600 episodes).
        # htmlsafe_json_dumps is what ``|tojson`` uses (escapes < > & ').
        "player_index_json": htmlsafe_json_dumps(
            player_index, separators=(",", ":"), ensure_ascii=False),
    }

    html = template.render(**context)
    out_path = Path(output_dir or ROOT) / "player.html"

    if dry_run:
        print(f"[dry-run] Would write {out_path}")
        return None

    out_path.write_text(_strip_lone_surrogates(html), encoding="utf-8")
    print(f"Wrote {out_path}")
    return out_path


# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Generate static HTML pages for the Nerra Network."
    )
    parser.add_argument(
        "--summaries",
        action="store_true",
        help="Generate summaries pages",
    )
    parser.add_argument(
        "--shows",
        action="store_true",
        help="Generate show pages",
    )
    parser.add_argument(
        "--network",
        action="store_true",
        help="Generate network landing page",
    )
    parser.add_argument(
        "--blogs",
        action="store_true",
        help="Generate blog posts and index pages",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Generate all pages (default if no flags given)",
    )
    parser.add_argument(
        "--show",
        type=str,
        help="Generate pages for a specific show slug (e.g. tesla, omni_view)",
    )
    parser.add_argument(
        "--latest",
        type=int,
        default=None,
        metavar="N",
        help=(
            "With --show --blogs: render only the newest N posts and the "
            "one before them (plus the show's blog index pages), not the "
            "whole archive. The show run, the video job and the multilingual "
            "sweep pass 3 (Nov 3 2026); the weekly refresh-blog-archive.yml "
            "is how a template change reaches the older posts."
        ),
    )
    parser.add_argument(
        "--blog-aggregates",
        action="store_true",
        help=(
            "Regenerate ONLY the cross-show blog aggregates: blog/index.html, "
            "blog.rss, network per-show blog_*.rss. Cheap (no per-post HTML "
            "re-render). Added Aug 15 2026: the run-show finalize job "
            "regenerates these but deliberately EXCLUDES them from its "
            "per-show commit (matrix-race protection), and no other job "
            "committed them — blog.rss served a feed frozen at Jul 28 for "
            "18 days. The nightly runs this and commits the result "
            "(single writer, no contention)."
        ),
    )
    parser.add_argument(
        "--sitemap",
        action="store_true",
        help="Generate sitemap.xml",
    )
    parser.add_argument(
        "--player",
        action="store_true",
        help="Generate the cross-show podcast player page",
    )
    parser.add_argument(
        "--how-to-listen",
        action="store_true",
        help="Generate the How to Listen page",
    )
    parser.add_argument(
        "--start-here",
        action="store_true",
        help="Generate the Start Here onboarding page",
    )
    parser.add_argument(
        "--faq",
        action="store_true",
        help="Generate the FAQ page",
    )
    parser.add_argument(
        "--about",
        action="store_true",
        help="Generate the About page",
    )
    parser.add_argument(
        "--books",
        action="store_true",
        help="Generate the Books page from books/catalog.json",
    )
    parser.add_argument(
        "--guest-picks",
        action="store_true",
        help="Generate guest-picks.html from site/data/guest_picks.json",
    )
    parser.add_argument(
        "--legal",
        action="store_true",
        help="Generate the AI disclosure, privacy policy and terms pages",
    )
    parser.add_argument(
        "--static-pages",
        action="store_true",
        help=(
            "Generate every cheap static page (start-here, about, FAQ, how to "
            "listen, press, contact, editorial, legal, gallery, books, mira, "
            "claims ledger, 404)"
        ),
    )
    parser.add_argument(
        "--topics",
        action="store_true",
        help="Generate the evergreen topic hubs under topics/",
    )
    parser.add_argument(
        "--mira",
        action="store_true",
        help="Generate mira.html, the hub for the three Mira-hosted shows",
    )
    parser.add_argument(
        "--explore",
        action="store_true",
        help="Generate explore.html, the browse-by-subject page",
    )
    parser.add_argument(
        "--homepage",
        action="store_true",
        help=(
            "Regenerate index.html ONLY (the news front page). --network "
            "also rebuilds it, with the claims ledger, dashboards and member "
            "pages; this flag is for a workflow that commits only the "
            "homepage (Nerra Daily, the finalize job's last step)."
        ),
    )
    parser.add_argument(
        "--redirects",
        action="store_true",
        help=(
            "Generate redirect stubs for the URLs listed in "
            "site/redirects.yaml (retired episodes, moved pages)"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview output without writing files",
    )

    args = parser.parse_args()

    # Default to --all if no specific flag
    _any_flag = (
        args.summaries or args.shows or args.network or args.all or args.show
        or args.blogs or args.sitemap or args.player or args.how_to_listen
        or args.start_here or args.faq or args.about or args.blog_aggregates
        or args.books or args.legal or args.static_pages or args.redirects
        or args.mira or args.topics or args.explore or args.guest_picks
        or args.homepage
    )
    if not _any_flag:
        args.all = True

    if args.blog_aggregates:
        generate_network_blog_index(dry_run=args.dry_run)
        if not args.dry_run:
            from engine.blog import (
                regenerate_network_blog_rss,
                regenerate_show_blog_rss,
            )
            for _slug, _cfg in NETWORK_SHOWS.items():
                regenerate_show_blog_rss(
                    _slug, _cfg["name"], ROOT,
                    channel_image=_cfg.get("podcast_image", ""),
                )
            regenerate_network_blog_rss(ROOT, NETWORK_SHOWS)
            print("Blog aggregates regenerated (index + RSS feeds)")

    if args.show:
        if args.show not in NETWORK_SHOWS:
            print(f"Error: unknown show '{args.show}'. Valid: {', '.join(NETWORK_SHOWS)}", file=sys.stderr)
            sys.exit(1)
        # Posts FIRST. Every "Read & transcript" / "Article & transcript"
        # link on the show page is a file-exists check on the post's HTML
        # (_blog_url_for_episode), so the page has to be rendered AFTER the
        # posts are on disk. Until Sep 22 2026 this branch built the page
        # first: the Nerra Voices publish run (which writes only the digest
        # .md and then calls `--show <slug> --blogs`) rendered age-of-ai.html
        # with no link to the episode it had just published, every time —
        # Ep6 and Ep7 both shipped that way and were repaired only by the
        # nightly rebuild. run_show never hit it because it writes the post
        # HTML itself before calling here.
        if args.blogs:
            generate_blog_posts(args.show, dry_run=args.dry_run,
                                latest=args.latest)
        # The show's claims ledger page + the network totals (Oct 1 2026):
        # a new episode adds a row, so the per-episode path refreshes it.
        # Own ledger page ONLY — never the network claims.html (see the
        # function's docstring: a shared page in a per-show commit is a
        # rebase conflict on every concurrent run).
        generate_claims_pages(dry_run=args.dry_run, slugs=[args.show],
                              network_page=False)
        # Always generate the show page and summaries page
        generate_show_page(args.show, dry_run=args.dry_run)
        generate_summaries_page(args.show, dry_run=args.dry_run)

        # Dedicated MIT performance page
        if args.show == "modern_investing":
            generate_mit_performance_page(dry_run=args.dry_run)
        # Tesla Narrative page + Tesla data dashboard
        if args.show == "tesla":
            generate_tesla_narrative_page(dry_run=args.dry_run)
            generate_tesla_dashboard(dry_run=args.dry_run)
        # SpaceX Launch Dashboard
        if args.show == "spacex":
            generate_spacex_dashboard(dry_run=args.dry_run)
        # Offshore North campaign dashboard (Sep 2026)
        if args.show == "offshore_north":
            generate_offshore_north_dashboard(dry_run=args.dry_run)
            generate_offshore_north_glossary(dry_run=args.dry_run)
        # Phase 3 narrative page for other memory-enabled shows (no-op otherwise)
        generate_narrative_page(args.show, dry_run=args.dry_run)
        # Russian funnel landing page (no-op unless the show has one). Must
        # run in the per-show path too: this is the branch the episode
        # pipeline calls, and a landing page whose episode rail only
        # refreshes nightly would show yesterday's show to everyone who
        # arrives from this morning's Short.
        generate_ru_landing_page(args.show, dry_run=args.dry_run)
        if args.blogs:
            generate_blog_index(args.show, dry_run=args.dry_run)
        if args.network:
            generate_network_page(dry_run=args.dry_run)
        return

    if args.all:
        # The ledger pages first: every show page links claims/<slug>.html.
        generate_claims_pages(dry_run=args.dry_run)
        generate_all_show_pages(dry_run=args.dry_run)
        generate_all_summaries(dry_run=args.dry_run)
        generate_all_blogs(dry_run=args.dry_run)
        generate_404_page(dry_run=args.dry_run)
        generate_player_page(dry_run=args.dry_run)
        generate_start_here_page(dry_run=args.dry_run)
        generate_about_page(dry_run=args.dry_run)
        generate_gallery_page(dry_run=args.dry_run)
        generate_books_page(dry_run=args.dry_run)
        generate_guest_picks_page(dry_run=args.dry_run)
        generate_spacex_dashboard(dry_run=args.dry_run)
        generate_tesla_dashboard(dry_run=args.dry_run)
        generate_offshore_north_dashboard(dry_run=args.dry_run)
        generate_offshore_north_glossary(dry_run=args.dry_run)
        generate_data_hub_page(dry_run=args.dry_run)
        # Member surface (Aug 2026): join/support/account are static and
        # cheap; regenerating with the network keeps Stripe-link env
        # changes and lineup names current. account.html is deliberately
        # NOT in the sitemap (it's a console, not content).
        # Soft Personal interest (Sep 2026) sits beside join — tips-only
        # capture, not checkout.
        generate_join_page(dry_run=args.dry_run)
        generate_personal_interest_page(dry_run=args.dry_run)
        generate_support_page(dry_run=args.dry_run)
        generate_account_page(dry_run=args.dry_run)
        generate_login_page(dry_run=args.dry_run)
        generate_how_to_listen_page(dry_run=args.dry_run)
        generate_press_page(dry_run=args.dry_run)
        generate_contact_page(dry_run=args.dry_run)
        generate_editorial_page(dry_run=args.dry_run)
        generate_faq_page(dry_run=args.dry_run)
        generate_legal_pages(dry_run=args.dry_run)
        generate_redirect_stubs(dry_run=args.dry_run)
        generate_llms_txt(dry_run=args.dry_run)
        generate_mira_page(dry_run=args.dry_run)
        generate_topic_hub_pages(dry_run=args.dry_run)
        # The homepage after the pages it links (posts, hubs, claims,
        # dashboards): every link on it is a file-exists check.
        generate_network_page(dry_run=args.dry_run)
        # Three generators used to run ONLY under --show, so a full regen left
        # them stale: the story trackers, the MIT performance page and the RU
        # funnel landers. --all means all.
        generate_all_narrative_pages(dry_run=args.dry_run)
        generate_mit_performance_page(dry_run=args.dry_run)
        generate_all_ru_landing_pages(dry_run=args.dry_run)
        generate_language_hub_pages(dry_run=args.dry_run)
        # Sitemap last so it picks up every page generated above
        generate_sitemap(dry_run=args.dry_run)
        generate_news_sitemap(dry_run=args.dry_run)
        # Regenerate JSON API for mobile app
        try:
            import subprocess
            api_script = ROOT / "scripts" / "generate_api.py"
            if api_script.exists():
                _api_cmd = [sys.executable, str(api_script)]
                if args.dry_run:
                    print(f"[dry-run] Would run: {' '.join(_api_cmd)}")
                else:
                    subprocess.run(_api_cmd, check=True, cwd=str(ROOT))
                    print("API regenerated successfully")
        except Exception as exc:
            print(f"Warning: API regeneration failed (non-fatal): {exc}", file=sys.stderr)
        return

    if args.shows:
        generate_all_show_pages(dry_run=args.dry_run)
    if args.summaries:
        generate_all_summaries(dry_run=args.dry_run)
    if args.network:
        generate_network_page(dry_run=args.dry_run)
        # The network claims ledger refreshes here — the finalize job runs
        # --network after every episode and its commit loop keeps origin's
        # copy on conflict — never from the per-show path.
        generate_claims_pages(dry_run=args.dry_run, slugs=[], network_page=True)
        # The data dashboards are data-light (read same-origin caches at
        # runtime) so they're cheap to regenerate on every network rebuild.
        generate_spacex_dashboard(dry_run=args.dry_run)
        generate_tesla_dashboard(dry_run=args.dry_run)
        generate_offshore_north_dashboard(dry_run=args.dry_run)
        generate_offshore_north_glossary(dry_run=args.dry_run)
        generate_data_hub_page(dry_run=args.dry_run)
        # Member surface (Aug 2026): static + cheap; regenerating with the
        # network keeps Stripe-link env changes and lineup names current.
        generate_join_page(dry_run=args.dry_run)
        generate_personal_interest_page(dry_run=args.dry_run)
        generate_support_page(dry_run=args.dry_run)
        generate_account_page(dry_run=args.dry_run)
        generate_login_page(dry_run=args.dry_run)
        # --network --blogs: regenerate network blog index only (not all posts)
        if args.blogs:
            generate_network_blog_index(dry_run=args.dry_run)
    elif args.blogs:
        generate_all_blogs(dry_run=args.dry_run)
    if args.sitemap:
        generate_sitemap(dry_run=args.dry_run)
        generate_news_sitemap(dry_run=args.dry_run)
    if args.player:
        generate_player_page(dry_run=args.dry_run)
    if args.how_to_listen:
        generate_how_to_listen_page(dry_run=args.dry_run)
    if args.start_here:
        generate_start_here_page(dry_run=args.dry_run)
    if args.faq:
        generate_faq_page(dry_run=args.dry_run)
    if args.about:
        generate_about_page(dry_run=args.dry_run)
    if args.books:
        generate_books_page(dry_run=args.dry_run)
    if args.guest_picks:
        generate_guest_picks_page(dry_run=args.dry_run)
    if args.legal:
        generate_legal_pages(dry_run=args.dry_run)
    if args.static_pages:
        generate_static_pages(dry_run=args.dry_run)
    if args.mira:
        generate_mira_page(dry_run=args.dry_run)
    if args.explore:
        generate_explore_page(dry_run=args.dry_run)
    if args.homepage and not args.network:
        generate_network_page(dry_run=args.dry_run)
    if args.homepage:
        # Oct 31 2026: the language front pages follow the English one. They
        # were rebuilt only by the nightly, so all morning ru/ and fr/ read
        # the previous day's date and stories (~8 s; every workflow that
        # commits index.html commits them too).
        generate_language_hub_pages(dry_run=args.dry_run)
    if args.topics:
        generate_topic_hub_pages(dry_run=args.dry_run)
    if args.redirects:
        generate_redirect_stubs(dry_run=args.dry_run)



def _nerra_daily_recent_email() -> dict:
    """The newest Nerra Daily send's archive copy, or ``{}`` (Dec 8 2026).

    Read from the committed send records (``digests/nerra_daily/email/
    <date>.json``, written by ``scripts/send_nerra_daily_email.py``), so the
    link is only ever to an email that was really scheduled. Never raises.
    """
    try:
        folder = Path(__file__).resolve().parent / "digests" / "nerra_daily" / "email"
        for path in sorted(folder.glob("20??-??-??.json"), reverse=True):
            rec = json.loads(path.read_text(encoding="utf-8"))
            url = str(rec.get("archive_url") or "")
            subject = str(rec.get("subject") or "").replace(" · Nerra Daily", "").strip()
            if url.startswith("https://buttondown.com/") and subject:
                return {"url": url, "subject": subject, "date": str(rec.get("date") or path.stem)}
    except Exception:  # noqa: BLE001 — a sample link must never break a page
        pass
    return {}

if __name__ == "__main__":
    main()
