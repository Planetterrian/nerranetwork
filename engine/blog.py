"""Blog post generation from episode digest markdown.

Converts podcast episode digests (markdown) into beautiful static HTML blog
posts with SEO metadata, structured data, and source attribution. Each show
gets its own blog with per-show branding.

Public API:
  - extract_blog_metadata(): parse episode markdown for title, date, etc.
  - clean_digest_for_blog(): strip podcast-only formatting
  - convert_md_to_blog_html(): markdown → semantic HTML body
  - generate_blog_post_html(): full pipeline → rendered HTML page
  - generate_blog_index_html(): listing page for all blog posts
  - generate_blog_rss(): blog-specific RSS feed (no audio)
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Optional
from urllib.parse import quote, urlparse

from engine.corrections import corrections_for

from engine.episode_ask import episode_ask_for
from engine.interviews import (
    guest_name_for, interview_body_markdown, interview_context,
    interview_transcript_markdown, is_interview_show,
)
from engine import show_lang as _show_lang
from engine import brand as _brand
from engine import index_policy as _index_policy
from engine.share_prices import strip_quote_displays
from engine.url_utils import strip_tracking

logger = logging.getLogger(__name__)

#: The headline prefix an amending correction adds (engine.corrections
#: ``amend_headline``), per page language.
CORRECTED_TITLE_PREFIX = {"en": "Corrected: ", "ru": "Исправлено: "}


def corrected_title(title: str, *, is_ru: bool = False) -> str:
    """``title`` with the Corrected prefix, applied once."""
    prefix = CORRECTED_TITLE_PREFIX["ru" if is_ru else "en"]
    title = (title or "").strip()
    return title if title.startswith(prefix) else prefix + title

#: How much of a transcript is shown before a reader asks for the rest.
#: Roughly the first three or four lines — enough to tell what the recording
#: is and whether the expand is worth it, short enough that the article's own
#: ending is still on the same screen. The whole transcript stays in the HTML
#: either way: this is a reading decision, not a payload one, and collapsing
#: it behind a fetch would cost the in-page search a reader uses to find a
#: quote (Ctrl-F, and every crawler's view of the page).
TRANSCRIPT_PREVIEW_CHARS = 420


def transcript_preview(text: str, max_chars: int = TRANSCRIPT_PREVIEW_CHARS) -> str:
    """The opening of *text*, cut at a sentence end, or "" if it is short.

    It is a literal excerpt: line breaks are kept and nothing is rewritten or
    re-wrapped. That is a requirement, not tidiness — on the interview shows
    this text is the record a named human being read and approved, and
    ``engine.interviews`` states plainly that their words are never
    reformatted in rendering. An excerpt that paraphrased the opening of a
    conversation would be the same failure in miniature.

    Returns "" when the transcript is already shorter than the preview: there
    is nothing to preview if the box would show the whole thing, and an
    expander that reveals one extra sentence is noise.
    """
    body = (text or "").strip()
    if not body or len(body) <= max_chars:
        return ""

    window = body[:max_chars]
    # Prefer a sentence end, then a line end, then a word end. Anything past
    # 55% of the budget is close enough that the reader sees a real opening
    # rather than three words and an ellipsis.
    floor = int(max_chars * 0.55)
    for candidates in (
        [window.rfind(mark) + len(mark) - 1 for mark in (". ", ".\n", "? ", "! ")],
        [window.rfind("\n")],
        [window.rfind(" ")],
    ):
        cut = max(candidates)
        if cut >= floor:
            return window[: cut + 1].strip()
    return window.strip()


# ---------------------------------------------------------------------------
# Metadata extraction
# ---------------------------------------------------------------------------

# Date patterns found in episode markdowns
_DATE_PATTERNS = [
    # **Date:** March 22, 2026
    re.compile(r"\*\*Date:\*\*\s*(.+)"),
    # **Дата:** March 14, 2026  (Russian shows)
    re.compile(r"\*\*Дата:\*\*\s*(.+)"),
]

# Hook patterns
_HOOK_PATTERNS = [
    re.compile(r"\*\*HOOK:\*\*\s*(.+)"),
    # Dec 22 2026: the Apr 2026 Финансы Просто digests write the label as
    # ``**Заголовок:**``; six posts were titled with the show's own name.
    re.compile(r"\*\*(?:ЗАГОЛОВОК|Заголовок):\*\*\s*(.+)"),
    re.compile(r"\*\*Theme:\*\*\s*(.+)"),
    re.compile(r"\*\*Тема:\*\*\s*(.+)"),
    # PR #292: ``promote_hook_to_blockquote`` wraps the post-scrub hook
    # as ``> **<text>**``. Match that on its own line so blogs / blog
    # listings still find the right hook after the canonical scrub
    # strips ``**HOOK:**``.
    re.compile(r"^>\s*\*\*([^*]+(?:\*[^*]+)*?)\*\*\s*$"),
]

# Episode number from filename: ..._Ep414_20260322.md
_EPISODE_RE = re.compile(r"Ep(\d+)")

# Date from filename: ..._20260322.md → (2026, 03, 22)
_FILENAME_DATE_RE = re.compile(r"(\d{4})(\d{2})(\d{2})\.md$")

# Source URLs in digest text.
# Two formats are used across the network and BOTH must be captured so every
# blog post's "Sources" section is populated (June 2026 fix — Models & Agents,
# MAB, Planetterrian and Omni View list sources as a trailing "## Sources"
# markdown list with NO "Source:" prefix, so the prefix-only regex missed them
# and their Sources section rendered empty):
#   1. inline per-story:   ... Source: https://...   /   Source: [domain](url)
#   2. a trailing section: "## Sources" (or "Read more" / "References")
#                          followed by "- [domain](url)" / bare-URL bullets.
_SOURCE_URL_RE = re.compile(r"(?:Source/Post|Source):\s*(?:\[.*?\]\()?(https?://[^\s\)]+)")
# A heading that introduces the trailing sources list — matched WHOLE-LINE so a
# mid-article "## Sources of funding" story heading is never mistaken for it.
_SOURCES_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s*|\*\*\s*)?(?:sources?|references?|read\s*more(?:\s*\(sources?\))?)\s*:?\s*\**\s*$",
    re.IGNORECASE,
)
_ANY_HEADING_RE = re.compile(r"^\s*#{1,6}\s+\S")
# URL inside a markdown link target, or a bare URL.
_URL_IN_LINE_RE = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)|(https?://[^\s)\]]+)")


# Aggregator hosts whose URLs tell the reader nothing about who reported
# the story. A source card showing "news.google.com" with Google's favicon
# is worse than useless — it hides the outlet AND implies Google is the
# publisher (July 28 2026).
_AGGREGATOR_HOSTS = ("news.google.com", "news.google.co.uk", "news.google.ca")

# The publisher Google News appends to every headline, which the digest
# prompts carry through verbatim. This is the same data
# ``engine/fetcher._publisher_from_entry`` reads from the feed's <source>
# element, preserved in the digest text — which makes it recoverable for
# the 348 already-committed digests without a single network call.
#
# Three item shapes are in use across the network; all three appear in
# episodes shipped this week, so all three are handled:
#   A  **Headline** — Publisher            (SpaceX, Fascinating Frontiers)
#   B  **Headline: Publisher**             (Env Intel, DP Pod, M&A)
#   C  **Headline:** July 28, 2026, Publisher   (Tesla)
_ITEM_BOLD_RE = re.compile(r"\*\*\s*(.+?)\s*\*\*\s*(.*)$")


def _clean_publisher(candidate: str) -> str:
    """Normalise a candidate outlet name, or return "" if implausible."""
    candidate = candidate.strip().strip("*_ ").rstrip(".")
    if not 2 <= len(candidate) <= 45:
        return ""
    # Outlet names are noun phrases; sentence punctuation means we sliced
    # prose, not an attribution.
    if any(ch in candidate for ch in "!?;"):
        return ""
    return candidate


def _split_trailing_publisher(text: str) -> str:
    """Split "Headline — Publisher" on the separator the digest actually used.

    The em/en dash is tried before " - " because outlet names themselves
    contain hyphens ("BASENOR - Tesla Accessories"); splitting on the
    hyphen first would truncate them mid-name.
    """
    for sep in ("—", "–", " - "):
        if sep in text:
            head, _, candidate = text.rpartition(sep)
            # Mirrors the guard in engine/fetcher._publisher_from_entry:
            # a real headline remains in front of a real attribution.
            if len(head.strip()) >= 15:
                cleaned = _clean_publisher(candidate)
                if cleaned:
                    return cleaned
    return ""


# The colon shapes below are the weakest attribution signal: a colon
# inside a bold headline is usually a subtitle ("Starship Block 3: A New
# Era"), not an outlet. Only accept a colon-shape candidate carrying an
# outlet fingerprint — a digit (radio formats like "97.9 the Bruce"), a
# dot (bare domains), or a common outlet word. A false negative degrades
# to the honest raw domain; a false positive misattributes the reporting.
_OUTLET_FINGERPRINT_RE = re.compile(
    r"\d|\."
    r"|\b(?:news|times|post|daily|herald|tribune|journal|gazette|press"
    r"|wire|today|weekly|globe|mail|telegraph|chronicle|observer"
    r"|standard|express|bulletin|nation|media|network|radio|tv|fm"
    r"|insider|verge|reuters|bloomberg|reporter|record|courier|dispatch"
    r"|examiner|sentinel|review|magazine|monitor|beat|blog|week)\b",
    re.IGNORECASE,
)

# Shape C's tail is a date line ("July 28, 2026, Electrek"); requiring
# the date is what separates it from ordinary body prose that happens to
# contain a comma.
_DATE_LED_TAIL_RE = re.compile(r"^[A-Z][a-z]+\.? \d{1,2}, \d{4},\s*(.+)$")


def _publisher_from_headline(line: str) -> str:
    """Recover the outlet named on a digest item's headline line.

    Returns "" when the line carries no headline or no attribution —
    deliberately, because an empty label degrades to the honest raw
    domain while a guessed one would misattribute the reporting.
    """
    match = _ITEM_BOLD_RE.search(line)
    if not match:
        return ""
    bold, tail = match.group(1), match.group(2).strip()

    # A — publisher trails the bold, after a dash.
    if tail:
        dash = re.match(r"^[—–-]\s*([^*]{2,60})$", tail)
        if dash:
            cleaned = _clean_publisher(dash.group(1))
            if cleaned:
                return cleaned

    # A' — same shape, but the dash sits INSIDE the bold.
    inside = _split_trailing_publisher(bold)
    if inside:
        return inside

    # C — publisher trails a date line ("July 28, 2026, Electrek").
    #     Anchored on the date itself: a bold-ending-in-colon followed by
    #     body prose containing a comma must never be mistaken for an
    #     attribution (the last clause of a sentence is not an outlet).
    if bold.endswith(":"):
        date_led = _DATE_LED_TAIL_RE.match(tail)
        if date_led:
            cleaned = _clean_publisher(date_led.group(1))
            if cleaned:
                return cleaned

    # B — publisher sits inside the bold, after the final colon. Guarded
    #     by the outlet fingerprint because this shape is textually
    #     identical to a subtitle ("Starship Block 3: A New Era").
    if ":" in bold and not bold.endswith(":"):
        cleaned = _clean_publisher(bold.rsplit(":", 1)[1])
        if cleaned and _OUTLET_FINGERPRINT_RE.search(cleaned):
            return cleaned

    return ""


def _is_aggregator_url(url: str) -> bool:
    """True when *url* points at a news aggregator rather than a publisher."""
    try:
        host = urlparse(url).netloc.lower()
    except Exception:
        return False
    return host.removeprefix("www.") in _AGGREGATOR_HOSTS


def _publisher_labels_by_url(md_text: str) -> dict[str, str]:
    """Map each source URL to the publisher named on its digest item.

    Digest items are shaped::

        1. **Headline** — San Antonio Express-News
           Body text ... Source: [Google News](https://news.google.com/...)

    so the publisher for a URL is the nearest preceding "— Publisher"
    suffix. Walking the text once and remembering the last publisher seen
    is enough, and it degrades to "no label" rather than a wrong one when
    a show's format doesn't carry the suffix.
    """
    labels: dict[str, str] = {}
    current = ""
    for line in md_text.split("\n"):
        stripped = line.strip()
        # Structural breaks end the item. Without this the last publisher
        # seen leaks onto later sections that carry no attribution of
        # their own — e.g. SpaceX Ep047's "The Counterpoint" source was
        # labelled "Tech Times", the outlet from the item above it. A
        # WRONG publisher is worse than an honest "news.google.com".
        if not stripped or stripped.startswith("#") or set(stripped) <= {"-", "*", "_"}:
            current = ""

        candidate = _publisher_from_headline(line)
        if candidate:
            current = candidate
        if current:
            for m in _URL_IN_LINE_RE.finditer(line):
                url = (m.group(1) or m.group(2) or "").rstrip(").,;")
                if url:
                    labels.setdefault(url, current)
    return labels


#: A narrative show's production label on a heading: "Segment 3 — ".
_SEGMENT_PREFIX_RE = re.compile(r"^\**\s*Segment\s+\d+\s*[—–:\-]\s*", re.IGNORECASE)


def _story_titles_by_url(md_text: str) -> dict[str, str]:
    """Map each source URL to the headline of the aired item that cites it.

    Dec 1 2026: the Sources list printed a domain per card ("x.com",
    "x.com", "tikr.com"), so a reader could not tell which link backed
    which story without opening each one. The digest already pairs every
    ``Source:`` link with its item (:func:`engine.aired_items.extract_aired_items`,
    the one reader of "the stories a digest told"); the first item that
    cites a URL names it. A URL no item cites keeps the bare domain.
    """
    from engine.aired_items import extract_aired_items
    from engine.utils import strip_speech_tags

    titles: dict[str, str] = {}
    try:
        items = extract_aired_items(md_text or "")
    except Exception:  # a malformed digest never costs the page its sources
        return titles
    for item in items:
        title = re.sub(r"\s+", " ", strip_speech_tags(item.title or "")).strip()
        title = title.strip("*_ ").strip()
        if not title:
            continue
        for url in item.urls:
            url = url.rstrip(").,;")
            titles.setdefault(url, title)
            # The page's source URLs are cleaned of tracking parameters
            # (``?ref=yahoofinance``): the path alone also names the story.
            titles.setdefault(_url_without_query(url), title)
    # Nerra Daily's sources are the segment shows' own episode pages
    # (``[Full episode notes](/blog/spacex/ep179.html)`` under
    # ``### SpaceX Daily — <headline>``); its Sources list was eighteen
    # cards all reading "nerranetwork.com". The heading above the link
    # names the segment.
    heading = ""
    for line in (md_text or "").splitlines():
        m = re.match(r"^#{2,4}\s+(.+?)\s*$", line)
        if m:
            heading = re.sub(r"\s+", " ", strip_speech_tags(m.group(1))).strip("*_ ").strip()
            continue
        if not heading:
            continue
        for link in _RUNDOWN_EP_LINK_RE.finditer(line):
            origin = (link.group(1) or "").rstrip("/") or _SITE_ORIGIN
            titles.setdefault(origin + link.group(2), heading)
    return titles


def _url_without_query(url: str) -> str:
    return (url or "").split("#", 1)[0].split("?", 1)[0].rstrip("/")


#: Nerra Daily rundown links each segment show's episode page
#: (``[Full episode notes](/blog/spacex/ep131.html)``). Those ARE the
#: edition's sources — without this, every Nerra Daily page said
#: "No sources listed for this episode".
_RUNDOWN_EP_LINK_RE = re.compile(
    r"\]\((https?://(?:www\.)?nerranetwork\.com)?(/blog/[a-z0-9_/-]+/ep\d+\.html)\)",
    re.IGNORECASE,
)
_SITE_ORIGIN = "https://nerranetwork.com"


def _extract_source_urls(md_text: str) -> list[str]:
    """Collect every source URL from a digest, deduped, in document order.

    Captures both the inline ``Source:`` form and the trailing ``## Sources``
    (markdown-link or bare) list, so the blog "Sources" section is consistent
    across all shows regardless of which format the show's prompt emits.
    Also collects Nerra Daily-style rundown links to sibling episode pages.
    """
    seen: set[str] = set()
    out: list[str] = []

    def add(url: str) -> None:
        url = strip_tracking((url or "").rstrip(").,;"))
        if url and url not in seen:
            seen.add(url)
            out.append(url)

    # 1. Inline "Source:" / "Source/Post:" links.
    for m in _SOURCE_URL_RE.finditer(md_text):
        add(m.group(1))

    # 2. Trailing sources section (until the next heading or EOF).
    in_sources = False
    for line in md_text.split("\n"):
        if _SOURCES_HEADING_RE.match(line):
            in_sources = True
            continue
        if in_sources:
            if _ANY_HEADING_RE.match(line):  # a new section ends the list
                in_sources = False
                continue
            for mm in _URL_IN_LINE_RE.finditer(line):
                add(mm.group(1) or mm.group(2))

    # 3. Rundown / edition links to sibling episode pages (Nerra Daily).
    for m in _RUNDOWN_EP_LINK_RE.finditer(md_text or ""):
        origin = (m.group(1) or "").rstrip("/") or _SITE_ORIGIN
        add(origin + m.group(2))
    return out

# Date string → datetime
_DATE_FORMATS = [
    "%B %d, %Y",      # March 22, 2026
    "%b %d, %Y",      # Mar 22, 2026
    "%Y-%m-%d",        # 2026-03-22
]


def _clip_words(text: str, limit: int) -> str:
    """Word-safe clip. Thin alias over engine.titles.clip_words.

    Kept as a module-local name because this file calls it in several
    places, but the rule itself lives in engine.titles so the website,
    the podcast feed and YouTube cannot drift apart again.
    """
    from engine.titles import clip_words
    return clip_words(text, limit)


def _web_title_lead_max() -> int:
    """The <title> lead budget, from the module that owns every title limit."""
    from engine.titles import WEB_TITLE_LEAD_MAX
    return WEB_TITLE_LEAD_MAX


def _web_page_title(lead: str, show_name: str) -> str:
    """``"<lead> · <Show>"`` from the module that owns every title shape."""
    from engine.titles import web_page_title
    return web_page_title(lead, show_name)


def _topic_hubs_for(show_slug: str) -> list:
    """Topic hubs this show belongs to, for the post's subject links.

    Best-effort: a missing search index means no hubs were generated, so the
    post links none rather than linking pages that do not exist.
    """
    try:
        from generate_html import _build_all_shows_list
        from engine.topic_hubs import hubs_for_show
        return hubs_for_show(show_slug, _build_all_shows_list())
    except Exception:  # noqa: BLE001 — a post is never worth a crash
        return []


def _share_urls(show_slug: str, episode_num: int, blog_url: str) -> dict:
    """Funnel-tagged copies of *blog_url*, one per share destination.

    Keyed by the share button ("x", "linkedin", "facebook", "whatsapp",
    "telegram", "email"). ``engine.funnel`` owns the campaign, so a click
    that arrives from a reader's share is attributable to the episode that
    was shared and to the platform it travelled through — which is the only
    way earned reach can be told apart from direct traffic.
    """
    from engine.funnel import (
        MEDIUM_SHARE, PLACEMENT_BODY, SOURCE_EMAIL_SHARE, SOURCE_FACEBOOK,
        SOURCE_LINKEDIN, SOURCE_TELEGRAM, SOURCE_WHATSAPP, SOURCE_X,
        campaign_id, funnel_link,
    )
    campaign = campaign_id(
        show_slug, episode_num, channel="en", kind="post", variant="share",
    )
    sources = {
        "x": SOURCE_X,
        "linkedin": SOURCE_LINKEDIN,
        "facebook": SOURCE_FACEBOOK,
        "whatsapp": SOURCE_WHATSAPP,
        "telegram": SOURCE_TELEGRAM,
        "email": SOURCE_EMAIL_SHARE,
    }
    return {
        key: funnel_link(
            blog_url, source=source, medium=MEDIUM_SHARE,
            campaign=campaign, placement=PLACEMENT_BODY,
        )
        for key, source in sources.items()
    }


@lru_cache(maxsize=64)
def _show_host_name(show_slug: str) -> str:
    """Host name for *show_slug*, read from the show's YAML.

    The blog byline was hardcoded "By Patrick" in the template, so every
    Offshore North post credited the wrong person — Dan hosts it. The
    show YAML's ``publishing.host_name`` is the network's single source
    of truth for who speaks; this reads it rather than duplicating a map.
    Falls back to the network default when the YAML is unreadable.
    """
    try:
        import yaml
        path = Path(__file__).resolve().parent.parent / "shows" / f"{show_slug}.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        host = ((data.get("publishing") or {}).get("host_name") or "").strip()
        if host:
            return host
    except Exception:  # noqa: BLE001 — a byline must never break a build
        pass
    # Nov 3 2026: a registry-only show (Nerra Daily — no shows/<slug>.yaml by
    # design) fell through to "Patrick" on every one of its 74 posts while
    # Mira anchors it. The registry's ``host`` field is read first.
    registry_host = _registry_host(show_slug)
    if registry_host:
        return _REGISTRY_HOST_NAMES.get(registry_host, registry_host.title())
    return "Patrick"


#: ``shows/network_meta.yaml`` ``host`` values → the byline name and kind.
_REGISTRY_HOST_NAMES = {"mira": "Mira", "patrick": "Patrick", "dan": "Dan"}
_REGISTRY_AI_HOSTS = frozenset({"mira"})


@lru_cache(maxsize=1)
def _registry_hosts() -> dict:
    """slug -> ``host`` from the registry, for shows without a YAML."""
    try:
        import yaml
        path = Path(__file__).resolve().parent.parent / "shows" / "network_meta.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        shows = data.get("shows", data)
        items = shows.items() if isinstance(shows, dict) else (
            (s.get("slug"), s) for s in shows if isinstance(s, dict))
        return {str(slug): str((cfg or {}).get("host") or "").strip().lower()
                for slug, cfg in items if isinstance(cfg, dict) and cfg.get("host")}
    except Exception:  # noqa: BLE001
        return {}


def _registry_host(show_slug: str) -> str:
    return _registry_hosts().get(show_slug, "")


def _show_host_kind(show_slug: str) -> str:
    """``publishing.host_kind`` from the show's YAML — ``"human"`` or
    ``"ai"`` (Mira). The same field run_show reads to pick the spoken
    disclosure, so the provenance line and the audio cannot disagree about
    who hosts. Falls back to ``"human"`` when the YAML is unreadable."""
    try:
        import yaml
        path = Path(__file__).resolve().parent.parent / "shows" / f"{show_slug}.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        kind = ((data.get("publishing") or {}).get("host_kind") or "").strip().lower()
        if kind:
            return kind
    except Exception:  # noqa: BLE001 — a provenance line must never break a build
        pass
    if _registry_host(show_slug) in _REGISTRY_AI_HOSTS:
        return "ai"
    return "human"


# ---------------------------------------------------------------------------
# What a search engine is told about an episode page (Nov 3 2026)
# ---------------------------------------------------------------------------

#: The page that says what the network's authors are. The show Organization
#: is the author of every post — a cloned voice reading model-written text
#: and an AI persona are not Persons who wrote it — and its ``sameAs`` points
#: a search engine at the disclosure that says so. Person entities stay for
#: interview guests, who did say their words.
AI_DISCLOSURE_URL = "https://nerranetwork.com/ai-disclosure.html"

#: The rectangular wordmark PNG the Article/Organization ``publisher.logo``
#: names (``scripts/render_logo_pngs.js`` renders it beside the SVG; the SVG
#: itself is not a logo Google reads). Width and height are read from the
#: file so the ImageObject never states a size the file does not have.
PUBLISHER_LOGO_PATH = "assets/press/nerra-logo-horizontal.png"

#: Curated subjects (``picker_tags.topics``) of shows whose posts are not
#: news reports — a lesson, an interview series, a narrative essay — so they
#: keep ``BlogPosting`` even where the show reads articles for its material.
NOT_NEWS_TOPICS = frozenset({"language-learning", "interviews", "narrative"})

ARTICLE_TYPE_NEWS = "NewsArticle"
ARTICLE_TYPE_BLOG = "BlogPosting"


@lru_cache(maxsize=64)
def _show_yaml_fetches_news(show_slug: str) -> bool:
    """True when ``shows/<slug>.yaml`` fetches articles for its episodes:
    it lists ``sources``, is not a ``narrative_mode`` show and is not a
    two-host dialogue (``tts.dialogue_mode``). A registry-only show (no
    YAML) and an unreadable YAML read False."""
    try:
        import yaml
        path = Path(__file__).resolve().parent.parent / "shows" / f"{show_slug}.yaml"
        if not path.is_file():
            return False
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 — a schema type must never break a build
        return False
    if data.get("narrative_mode"):
        return False
    if (data.get("tts") or {}).get("dialogue_mode"):
        return False
    return bool(data.get("sources"))


def article_schema_type(show_config: dict | None) -> str:
    """``"NewsArticle"`` for a show that reports fetched articles, else
    ``"BlogPosting"`` (narrative, lesson, dialogue and interview shows, and
    the registry-only Nerra Daily)."""
    cfg = show_config or {}
    slug = str(cfg.get("slug") or "")
    topics = set((cfg.get("picker_tags") or {}).get("topics") or [])
    if not slug or topics & NOT_NEWS_TOPICS:
        return ARTICLE_TYPE_BLOG
    return ARTICLE_TYPE_NEWS if _show_yaml_fetches_news(slug) else ARTICLE_TYPE_BLOG


@lru_cache(maxsize=1)
def publisher_logo_ld() -> dict:
    """The network's ``publisher.logo`` as an ImageObject, dimensions read
    from the committed PNG's header (no size keys when unreadable)."""
    logo = {"@type": "ImageObject", "url": f"https://nerranetwork.com/{PUBLISHER_LOGO_PATH}"}
    try:
        import struct
        with (Path(__file__).resolve().parent.parent / PUBLISHER_LOGO_PATH).open("rb") as fh:
            head = fh.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
            width, height = struct.unpack(">II", head[16:24])
            logo["width"] = int(width)
            logo["height"] = int(height)
    except Exception:  # noqa: BLE001 — a logo never breaks a build
        pass
    return logo


def _claims_sidecar_for(md_path) -> Optional[Path]:
    """The committed claims ledger beside a digest, or ``None``.

    The stem rule is ``engine.claims.claims_sidecar_path``; it is imported
    lazily so a blog build does not pay for the gate's dependencies.
    """
    if not md_path:
        return None
    try:
        from engine.claims import claims_sidecar_path
        return claims_sidecar_path(Path(md_path))
    except Exception:  # noqa: BLE001
        return Path(md_path).with_name(Path(md_path).stem + "_claims.json")


def load_verified_claims(md_path) -> tuple[list[dict], dict]:
    """``(claims, claims_summary)`` from the digest's claims sidecar.

    Two sidecar generations (``engine.claims_ledger`` has the full reading):
    a pre-Oct-2026 sidecar commits only the entries that verified, so every
    entry reads as ``verified``; a ``policy_version: 2`` sidecar (``on_failure:
    flag``) commits EVERY entry with a ``status`` — the unverified ones were
    published and marked, never removed — and the panel renders each one
    with its badge. Each claim carries ``status`` / ``status_label`` /
    ``status_meaning`` / ``is_verified``, plus ``verified_at`` and
    ``first_status`` when a nightly re-check upgraded it. ``claims_summary``
    is read from ``gate``: ``total``, ``verified``, ``flagged`` (published
    and marked), ``verified_later``, ``stripped`` (sentences a strip-era
    gate removed) and ``present`` (the sidecar exists) — so a post can tell
    "no ledger" from "ledger with zero claims" and say which. An absent or
    unreadable sidecar is ``([], {present: False, ...zeros})``; it never
    raises.
    """
    summary = {"present": False, "total": 0, "verified": 0, "stripped": 0,
               "flagged": 0, "verified_later": 0}
    path = _claims_sidecar_for(md_path)
    if path is None or not path.is_file():
        return [], summary
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 — a bad sidecar never breaks a build
        logger.warning("claims sidecar unreadable: %s (%s)", path, exc)
        return [], summary
    if not isinstance(data, dict):
        return [], summary
    gate = data.get("gate") if isinstance(data.get("gate"), dict) else {}
    entries = data.get("claims") if isinstance(data.get("claims"), list) else []
    # Legacy = no entry carries a status: only verified entries were
    # committed, so absence means verified (engine.claims.is_verified_status).
    legacy = not any(isinstance(e, dict) and e.get("status") for e in entries)
    from engine.brand import (
        CLAIMS_VERIFIED_STATUSES as _verified_statuses,
        claims_status_label as _status_label, claims_status_meaning as _status_meaning,
    )
    claims: list[dict] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        claim = " ".join(str(entry.get("claim") or "").split())
        url = str(entry.get("source_url") or "").strip()
        if not url.startswith(("http://", "https://")):
            url = ""
        status = "verified" if legacy else (
            str(entry.get("status") or "").strip().lower() or "malformed")
        # A legacy entry without a URL carries nothing a reader can check;
        # a flag-era entry without one is an uncovered sentence, and the
        # point of the panel is to show it marked.
        if not claim or (legacy and not url):
            continue
        first_status = str(entry.get("first_status") or "").strip().lower()
        claims.append({
            "claim": claim,
            "status": status,
            "status_label": _status_label(status),
            "status_meaning": _status_meaning(status),
            "is_verified": status in _verified_statuses,
            "reason": " ".join(str(entry.get("reason") or "").split()),
            "verified_at": str(entry.get("verified_at") or "").strip()[:10],
            "first_status": first_status,
            "first_status_label": _status_label(first_status) if first_status else "",
            "source_url": url,
            "source_domain": _domain_from_url(url) if url else "",
            "source_title": " ".join(str(entry.get("source_title") or "").split()),
        })

    def _int(key: str, fallback: int) -> int:
        try:
            return int(gate.get(key, fallback))
        except (TypeError, ValueError):
            return fallback

    stripped = gate.get("stripped_sentences")
    n_verified = sum(1 for c in claims if c["is_verified"])
    n_flagged = sum(1 for c in claims if not c["is_verified"])
    summary = {
        "present": True,
        "total": _int("claims_total", len(claims)),
        "verified": (_int("claims_verified", n_verified) if legacy
                     else _int("verified_count", n_verified)),
        "flagged": 0 if legacy else _int("flagged_count", n_flagged),
        "verified_later": sum(1 for c in claims if c["status"] == "verified_later"),
        "stripped": len(stripped) if isinstance(stripped, list) else 0,
    }
    return claims, summary


#: How many checked facts the box at the top of an episode post carries.
KEY_FACTS_MAX = 3
_KEY_FACT_MIN_CHARS = 40
_KEY_FACT_MAX_CHARS = 240


def key_facts(claims: list[dict], limit: int = KEY_FACTS_MAX) -> list[dict]:
    """The checked facts a reader sees first on an episode post (Dec 1 2026).

    A phone reader met the H1, a row of buttons and then the whole digest;
    the claims the gate had verified against their sources sat collapsed
    nine screens down. This picks up to *limit* of them for a box under the
    player: VERIFIED entries only (a flagged claim keeps its badge in the
    panel and is never promoted), each carrying a number (the facts a
    reader came for: counts, money, dates), never a stock quote (it is
    stale by the time anyone reads it), one per source first so the box
    is not one article's, in the digest's order. Deterministic, no model.
    """
    from engine.shorts_selector import is_price_line

    def usable(c: dict) -> bool:
        text = c.get("claim") or ""
        return (c.get("is_verified") and bool(c.get("source_url"))
                and _KEY_FACT_MIN_CHARS <= len(text) <= _KEY_FACT_MAX_CHARS
                and bool(re.search(r"\d", text))
                and not is_price_line(text)
                and not re.search(r"previous close|\bvs\.? the prior close", text, re.I))

    pool = [c for c in claims or [] if isinstance(c, dict) and usable(c)]
    picked: list[dict] = []
    seen_domains: set = set()
    seen_text: set = set()
    for c in pool:  # first pass: one per source
        key = c["claim"].lower()
        if c.get("source_domain") in seen_domains or key in seen_text:
            continue
        picked.append(c)
        seen_domains.add(c.get("source_domain"))
        seen_text.add(key)
        if len(picked) >= limit:
            break
    for c in pool:  # then fill from the rest
        if len(picked) >= limit:
            break
        if c["claim"].lower() not in seen_text:
            picked.append(c)
            seen_text.add(c["claim"].lower())
    order = {id(c): i for i, c in enumerate(claims)}
    return sorted(picked, key=lambda c: order.get(id(c), 0))


# The stories at the top of an episode post (Dec 1 2026). A phone reader
# landed on the hook, the player and then the whole digest: Top World's
# ten stories run twelve screens, and the only list of them ("In this
# episode", the chapters) sat under the sources and the claims panel. The
# digest already marks each story with a bold headline, so the list is
# read from the rendered body (no model, no new data) and each headline
# gets an anchor the list links to. A bold LABEL ("Market Pulse:",
# "Action:") is not a story; neither is a named product in a tools
# section. Fewer than three stories and the box is not shown.
STORY_INDEX_MIN = 3
STORY_INDEX_MAX = 15
STORY_INDEX_OPEN = 5
_STORY_TITLE_MAX_CHARS = 200
_STORY_LOOKAHEAD_CHARS = 2500
_STORY_SCAN_RE = re.compile(
    r"<h([234])[^>]*>(?P<heading>.*?)</h\1>"
    r"|<(?P<tag>li|p)><strong>(?P<bold>.*?)</strong>(?P<closed></p>)?",
    re.S,
)
_STORY_SECTION_SKIP_RE = re.compile(
    r"\b(?:tools?|techniques?|resources?|disclaimer|sources?)\b", re.I)


def _story_title(bold_html: str, following: str = "") -> str:
    """The headline a reader sees in the list: the bold text, minus the
    outlet the digest appended to it ("Headline — Outlet", "Headline:
    Outlet"), which the story itself still names.

    A colon tail with no outlet fingerprint ("…: PBS") is cut only when
    the story's own text (*following*) names it too, or its first word is
    in the host of a link the story carries ("Global BC" and
    globalnews.ca), so a subtitle ("Starship Block 3: A New Era") stays
    whole.
    """
    text = html_lib.unescape(re.sub(r"<[^>]+>", "", bold_html)).strip()
    outlet = _publisher_from_headline(f"**{text}**")
    if not outlet and ": " in text:
        tail = _clean_publisher(text.rsplit(": ", 1)[1])
        plain = html_lib.unescape(re.sub(r"<[^>]+>", " ", following))
        first = re.sub(r"[^a-z0-9]", "", tail.split()[0].lower()) if tail else ""
        hosts = [urlparse(u).netloc.lower() for u in
                 re.findall(r'href="(https?://[^"]+)"', following)]
        if tail and len(tail.split()) <= 4 and (
                re.search(r"(?<!\w)" + re.escape(tail) + r"(?!\w)", plain)
                or (len(first) >= 3 and any(first in h for h in hosts))):
            outlet = tail
    if outlet and text.endswith(outlet):
        head = text[: -len(outlet)].rstrip()
        head = re.sub(r"\s*[—–:-]\s*$", "", head).strip()
        if len(head) >= 15:
            text = head
    return text


def story_index(body_html: str) -> tuple[str, list[dict]]:
    """``(body_html with an id on each story, [{"id", "title"}])``.

    A story is a list item that opens on a bold headline, or a paragraph
    that is nothing but one, outside a tools/resources section. The ids
    are ``story-<slug>``, stable across rebuilds so a shared link keeps
    working. An empty list when the body has fewer than
    ``STORY_INDEX_MIN`` stories; the body then comes back unchanged.
    """
    if not body_html:
        return body_html, []
    stories: list[dict] = []
    inserts: list[tuple[int, str]] = []
    used: set = set()
    skip_section = False
    matches = list(_STORY_SCAN_RE.finditer(body_html))
    for idx, m in enumerate(matches):
        if m.group("heading") is not None:
            if m.group(1) == "2":
                skip_section = bool(_STORY_SECTION_SKIP_RE.search(
                    re.sub(r"<[^>]+>", "", m.group("heading"))))
            continue
        if skip_section or len(stories) >= STORY_INDEX_MAX:
            continue
        if m.group("tag") == "p" and not m.group("closed"):
            continue
        raw = html_lib.unescape(re.sub(r"<[^>]+>", "", m.group("bold"))).strip()
        if not raw or raw.endswith(":") or len(raw) > _STORY_TITLE_MAX_CHARS:
            continue
        # The story's own text: up to the next headline, never into it.
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body_html)
        title = _story_title(
            m.group("bold"),
            body_html[m.end():min(end, m.end() + _STORY_LOOKAHEAD_CHARS)])
        base = "story-" + (_slugify(title)[:60].strip("-") or str(len(stories) + 1))
        sid, n = base, 2
        while sid in used:
            sid, n = f"{base}-{n}", n + 1
        used.add(sid)
        stories.append({"id": sid, "title": title})
        # ``<li>`` / ``<p>`` is 4 / 3 characters; the id goes before ">".
        inserts.append((m.start() + len(m.group("tag")) + 1, f' id="{sid}"'))
    if len(stories) < STORY_INDEX_MIN:
        return body_html, []
    out = body_html
    for pos, attr in reversed(inserts):
        out = out[:pos] + attr + out[pos:]
    return out, stories


def report_error_mailto(show_name: str, episode_num: int, page_url: str) -> str:
    """The "Report an error" link on a post: the ONE contact address from
    ``engine.brand``, subject prefilled with show + episode, body with the
    page URL so the report lands with its context attached."""
    subject = quote(f"Error report: {show_name} Ep{episode_num}")
    body = quote(f"Re: {page_url}\n\nWhat was wrong, and where (timestamp or sentence):\n")
    return f"mailto:{_brand.CONTACT_EMAIL}?subject={subject}&body={body}"


_EPISODE_TITLE_PREFIX_RE = re.compile(r"^\s*(?:Ep|Episode)\s*\d+\s*[:\u2014\u2013-]\s*", re.I)


@lru_cache(maxsize=32)
def _short_titles_for_show(show_slug: str, json_path: str) -> tuple:
    """Map episode number -> short display headline, from the summaries file.

    Shows whose digest prompt emits a ``**TITLE:**`` line (Offshore North)
    get a <=60-char headline distinct from the spoken hook, which is a full
    consequence sentence. The sanitizer strips that line from the canonical
    .md before the blog ever reads it, so the blog fell back to the hook and
    put a whole sentence in the <h1>. The runner persists the headline into
    the summaries record as ``episode_title`` — this is the wire that brings
    it back. Shows without one return an empty map and keep the hook.

    Returned as a tuple of pairs so the lru_cache value stays hashable.
    """
    try:
        data = json.loads(Path(json_path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return ()
    records = data.get("summaries", data) if isinstance(data, dict) else data
    if not isinstance(records, list):
        return ()
    out = []
    for record in records:
        if not isinstance(record, dict):
            continue
        num = record.get("episode_num")
        title = (record.get("episode_title") or "").strip()
        if not isinstance(num, int) or not title:
            continue
        title = _EPISODE_TITLE_PREFIX_RE.sub("", title).strip()
        if title:
            out.append((num, title))
    return tuple(out)


@lru_cache(maxsize=64)
def _show_emits_short_title(show_slug: str) -> bool:
    """True when this show's digest prompt asks for a ``**TITLE:**`` line.

    The opt-in gate. Every show persists ``episode_title`` in its summaries
    record, but for a show without a TITLE spec that value is the CLIPPED
    hook — using it as the <h1> would replace a full headline with a
    truncated one. Only a show whose prompt actually produces a short
    headline may override the hook.
    """
    try:
        path = (
            Path(__file__).resolve().parent.parent
            / "shows" / "prompts" / f"{show_slug}_digest.txt"
        )
        return "**TITLE:**" in path.read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        return False


def _short_title(show_slug: str, episode_num: int) -> str:
    """Short display headline for one episode, or "" when the show has none."""
    if not episode_num or not _show_emits_short_title(show_slug):
        return ""
    try:
        from generate_html import NETWORK_SHOWS
        json_path = (NETWORK_SHOWS.get(show_slug) or {}).get("json_path", "")
    except Exception:  # noqa: BLE001
        return ""
    if not json_path:
        return ""
    for num, title in _short_titles_for_show(show_slug, json_path):
        if num == episode_num:
            return title
    return ""


#: A vocabulary entry of a language lesson: the Russian word and its English
#: meaning, bold labels or plain (``- **Russian (Cyrillic):** космос``).
_VOCAB_RE = re.compile(
    r"^-\s*\**Russian \(Cyrillic\):\**\s*(?P<ru>[^\n]+?)\s*$"
    r"(?P<between>(?:\n(?!\s*-\s*\**Russian \(Cyrillic\))[^\n]*){0,6}?)"
    r"\n\s*(?:-\s*)?\**English(?: meaning)?:\**\s*(?P<en>[^\n(]+)",
    re.M)
_VOCAB_LABEL_RE = re.compile(r"^-\s*\**Russian \(Cyrillic\):")
_LEAD_LABEL_RE = re.compile(r"^(?:#+\s+|HOOK:\s*)+")
LESSON_LEAD_WORDS = 3


def lesson_words(md_text: str, limit: int = LESSON_LEAD_WORDS, *,
                 english: bool = True) -> str:
    """``"космос (space), звезда (star), планета (planet)"`` for a lesson
    whose digest is a vocabulary list; ``""`` when it is not one. Without
    *english* only the Russian words, for a title that names the theme."""
    seen, pairs = set(), []
    for m in _VOCAB_RE.finditer(md_text):
        ru = m.group("ru").strip(" *")
        en = m.group("en").strip(" *.,;")
        if not ru or not en or ru.casefold() in seen:
            continue
        seen.add(ru.casefold())
        pairs.append(f"{ru} ({en})" if english else ru)
        if len(pairs) == limit:
            return ", ".join(pairs)
    return ""


def clean_lead(text: str, show_name: str = "") -> str:
    """A title or hook as a reader should see it, or ``""`` for no lead.

    Dec 22 2026: page titles read ``# Models & Agents · Models & Agents``
    and ``HOOK: Today we're ...`` because a digest's own markup was taken as
    the headline. A leading heading mark or ``HOOK:`` label is dropped, and a
    "lead" that is only the show's name is no lead at all.
    """
    lead = _LEAD_LABEL_RE.sub("", (text or "").strip()).strip()
    if show_name and lead.casefold() == show_name.casefold():
        return ""
    return lead


def _show_name_for(show_slug: str) -> str:
    try:  # lazy: generate_html imports this module
        from generate_html import NETWORK_SHOWS
        return (NETWORK_SHOWS.get(show_slug) or {}).get("name", "")
    except Exception:
        return ""


def extract_blog_metadata(
    md_text: str,
    show_slug: str,
    filename: str,
    file_path: Optional[Path] = None,
) -> dict:
    """Parse episode markdown and return blog metadata dict.

    Returns dict with keys: title, date, date_iso, episode_num, hook,
    source_urls, show_slug, word_count, reading_time_min.
    """
    lines = md_text.split("\n")
    title = ""
    date_str = ""
    hook = ""
    parsed_date: Optional[datetime] = None

    for line in lines[:20]:  # metadata is always in the first ~20 lines
        stripped = line.strip()

        # Title: first heading (# Heading format)
        if not title and stripped.startswith("# "):
            title = stripped[2:].strip()

        # Date
        if not date_str:
            for pat in _DATE_PATTERNS:
                m = pat.search(stripped)
                if m:
                    date_str = m.group(1).strip()
                    break

        # Hook
        if not hook:
            for pat in _HOOK_PATTERNS:
                m = pat.search(stripped)
                if m:
                    raw = m.group(1).strip()
                    # Strip inline HTML (defense — listing template runs
                    # under ``autoescape=False`` and a stray `<table>` from
                    # a legacy episode would tear the page apart).
                    raw = re.sub(r"<[^>]+>", "", raw)
                    # ``> **# Models & Agents**`` is the show's name, not
                    # the hook; the next prose line is (Dec 22 2026).
                    hook = clean_lead(raw, _show_name_for(show_slug))
                    break

    # Fallback: some digests use **Bold Title** instead of # Heading.
    # Variants seen: **Title**, **# Title — Subtitle**, **TITLE**
    if not title:
        for line in lines[:5]:
            stripped = line.strip()
            # Skip lines that are metadata (HOOK:, Date:, etc.)
            if any(stripped.startswith(p) for p in ("**HOOK:", "**Date:", "**Дата:", "**ЗАГОЛОВОК:", "**Theme:", "**Тема:")):
                continue
            m = re.match(r"^\*\*#?\s*([^*]+?)\*\*\s*$", stripped)
            if m:
                title = m.group(1).strip()
                # Clean up "Title — Subtitle" to just "Title"
                if " — " in title and title.split(" — ")[0].strip():
                    title = title.split(" — ")[0].strip()
                break

    # Parse date string
    if date_str:
        for fmt in _DATE_FORMATS:
            try:
                parsed_date = datetime.strptime(date_str, fmt)
                break
            except ValueError:
                continue

    # Fallback: extract date from filename (e.g., Ep046_20260328.md)
    if not parsed_date:
        fd = _FILENAME_DATE_RE.search(filename)
        if fd:
            try:
                parsed_date = datetime(int(fd.group(1)), int(fd.group(2)), int(fd.group(3)))
                date_str = parsed_date.strftime("%B %d, %Y")
            except ValueError:
                pass

    # Last resort: use file modification time so blog RSS always has a pubDate
    if not parsed_date and file_path is not None:
        try:
            mtime = Path(file_path).stat().st_mtime
            parsed_date = datetime.fromtimestamp(mtime)
            date_str = parsed_date.strftime("%B %d, %Y")
            logger.debug("Using file mtime as date fallback for %s", filename)
        except (OSError, ValueError):
            pass

    # Episode number from filename
    ep_match = _EPISODE_RE.search(filename)
    episode_num = int(ep_match.group(1)) if ep_match else 0

    # Fallback: use hook as title (truncated) — much better than generic show name
    if not title and hook:
        title = hook  # full hook: <h1> and cards clamp in CSS, no need to cut

    # June 2026 look-and-feel pass: when the extracted title is just the
    # show name (digests lead with "# <Show Name>"), prefer the unique
    # episode hook — previously normalized only on the post page, so
    # every blog-INDEX card and feed item for a show carried an
    # identical title. Lazy import avoids a module cycle.
    if title and hook:
        try:
            from generate_html import NETWORK_SHOWS
            _show_name = (NETWORK_SHOWS.get(show_slug) or {}).get("name", "")
        except Exception:
            _show_name = ""
        if _show_name and (title == _show_name or title.startswith(_show_name)):
            title = hook

    # A show whose digest emits a short **TITLE:** headline (stripped from
    # the .md by the sanitizer, preserved in the summaries record) uses it
    # for the <h1>, the index card and the blog feed. The hook stays as the
    # hero sub-line, where a full sentence belongs.
    _short = _short_title(show_slug, episode_num)
    if _short:
        title = _short

    # Fallback: derive hook from first substantive content paragraph
    if not hook:
        for line in lines:
            stripped = line.strip()
            # Skip blank lines, headings, metadata, separators
            if not stripped or len(stripped) < 20:
                continue
            if stripped.startswith(("#", "**Date:", "**Дата:", "**HOOK:", "**ЗАГОЛОВОК:",
                                    "**Theme:", "**Тема:",
                                    # Tesla price-line variants — never the hook.
                                    "**REAL-TIME TSLA price:", "**TSLA today:",
                                    # Markdown blockquote — already handled by the
                                    # blockquote pattern in _HOOK_PATTERNS; if we
                                    # got here it didn't match (multiline / weird
                                    # formatting) and we should ignore rather than
                                    # leak a literal ">" into the preview.
                                    ">",
                                    # Inline HTML (e.g. legacy Tesla episodes
                                    # whose canonical .md still has the inline
                                    # <table> for the TSLA price block) —
                                    # `autoescape=False` would inject the raw
                                    # HTML into the listing card and break the
                                    # page structure.
                                    "<",
                                    "━", "─", "═", "---", "***")):
                continue
            if all(c in "━─═" for c in stripped):
                continue
            # Full-line italics are bylines/decorations, never hook prose —
            # Nerra Daily's "*Hosted by Mira · Episode N · …*" byline was
            # elected the hook here, and because the H1 starts with the
            # show name the June-2026 normalization then replaced every
            # post's <title>/<h1>/og:title with it (caught 2026-08-25).
            if re.fullmatch(r"\*[^*].*\*", stripped):
                continue
            # Lines with internal `**...**` bold are decorations / show
            # subtitles ("🌍 **Planetterrian Daily** - Science, Longevity
            # & Health Discoveries"), never the hook prose. The hook is
            # always plain prose without internal bold spans.
            if re.search(r"\*\*[^*]+\*\*", stripped) and not re.fullmatch(
                r"\*\*[^*]+\*\*", stripped
            ):
                continue
            # Found a content paragraph — use it as hook
            # Strip markdown formatting for clean display
            clean = re.sub(r"\*\*(.+?)\*\*", r"\1", stripped)
            clean = re.sub(r"\*(.+?)\*", r"\1", clean)
            clean = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", clean)
            # Defense-in-depth: drop any inline HTML so legacy episodes
            # whose canonical .md still has raw `<...>` tags can never
            # corrupt the listing page (autoescape=False).
            clean = re.sub(r"<[^>]+>", "", clean)
            if not clean_lead(clean, _show_name_for(show_slug)):
                continue
            hook = clean[:200] + ("..." if len(clean) > 200 else "")
            break

    # Dec 22 2026: one headline per post. A vocabulary lesson was titled by
    # its first list entry or its bare theme ("Space (Космос)" four times),
    # so it now names the first words it teaches; a title still holding only
    # the show's name takes the hook, as the post page already does.
    _show = _show_name_for(show_slug)
    _words = lesson_words(md_text)
    if _words and _VOCAB_LABEL_RE.match(hook):
        title = hook = _words
    elif _words and hook and title == hook and "**Theme:**" in md_text[:600]:
        title = f"{hook} · {lesson_words(md_text, english=False)}"
    title = clean_lead(title, _show) or hook or title

    # Source URLs — both inline "Source:" and trailing "## Sources" formats.
    source_urls = _extract_source_urls(md_text)

    # Word count and reading time
    word_count = len(md_text.split())
    reading_time_min = max(1, round(word_count / 220))

    return {
        # June 2026 look-and-feel pass: prefer the unique episode hook as
        # the title HERE (not only in generate_blog_post_html) so blog
        # INDEX cards and feeds stop titling every card with the show
        # name. The post-page normalization remains as idempotent
        # defense (a hook-derived title never equals the show name).
        "title": title,
        "date": date_str,
        "date_iso": parsed_date.strftime("%Y-%m-%d") if parsed_date else "",
        "date_obj": parsed_date,
        "episode_num": episode_num,
        "hook": hook,
        "source_urls": source_urls,
        "show_slug": show_slug,
        "word_count": word_count,
        "reading_time_min": reading_time_min,
        "filename": filename,
    }


#: Companion pages a show's blog posts link to (Sep 19 2026). Keyed by slug;
#: a show without an entry renders no panel. Paths are site-relative and
#: prefixed with ``path_prefix`` in the template.
SHOW_RESOURCES = {
    "offshore_north": {
        "title": "Follow the campaign between episodes",
        "blurb": (
            "Offshore North keeps two companion pages: the campaign dashboard "
            "(EMIRA IV's last known position with its date and source, the "
            "team's tracker, race countdowns and states, results on record, "
            "the Route du Rhum entry list, and every channel the show reads) "
            "and the Plain Sailing glossary (ocean racing explained for people "
            "who have never touched a rope, plus every explainer the show has aired)."
        ),
        "links": [
            {"label": "⛵ Campaign dashboard", "href": "offshore-north-dashboard.html"},
            {"label": "📖 Plain Sailing glossary", "href": "offshore-north-glossary.html"},
            {"label": "Story tracker", "href": "offshore-north-narrative.html"},
        ],
    },
}


def _show_resources(show_slug: str) -> dict:
    return dict(SHOW_RESOURCES.get(show_slug) or {})


def _sister_brand_panel(show_slug: str, episode_num: int, metadata: dict) -> dict:
    """The sister-brand panel for one post, ``{}`` when unpaired or when the
    episode predates the pairing. Never raises."""
    try:
        from engine.sister_brands import blog_panel

        return blog_panel(
            show_slug, int(episode_num or 0),
            on=metadata.get("date_obj") or metadata.get("date_iso") or None,
            language=_show_lang.page_lang(show_slug) or "en",
        )
    except Exception:  # noqa: BLE001 — a panel never blocks a page
        return {}


def _sponsor_panel(show_slug: str, episode_num: int, metadata: dict) -> dict:
    """The booked sponsor's panel for one post (engine.sponsors), ``{}`` when
    nothing is booked for the episode's date. Never raises."""
    try:
        from engine.sponsors import blog_panel

        return blog_panel(
            show_slug, int(episode_num or 0),
            on=metadata.get("date_obj") or metadata.get("date_iso") or None,
            language=_show_lang.page_lang(show_slug) or "en",
        )
    except Exception:  # noqa: BLE001 — a panel never blocks a page
        return {}


# ---------------------------------------------------------------------------
# Markdown cleaning
# ---------------------------------------------------------------------------

def clean_digest_for_blog(md_text: str) -> str:
    """Strip podcast-specific formatting from digest markdown.

    Removes HOOK: labels, unicode box separators, and other podcast-only
    markers while preserving all substantive content. Share-price displays
    go too while there is no licence for them (engine.share_prices).
    """
    lines = strip_quote_displays(md_text).split("\n")
    cleaned = []
    skip_hook_line = False
    in_sources = False

    for line in lines:
        stripped = line.strip()

        # Drop the trailing "## Sources" / "Read more" / "References" list from
        # the article body — the favicon "Sources" section below the article
        # now displays those links (built from the same URLs), so keeping the
        # raw list here would duplicate the heading and dump a long bullet list
        # of URLs into the prose. Ends at the next heading (defensive; the list
        # is normally the final block).
        if _SOURCES_HEADING_RE.match(line):
            in_sources = True
            continue
        if in_sources:
            if _ANY_HEADING_RE.match(line):
                in_sources = False  # fall through to emit this new heading
            else:
                continue

        # Remove unicode box-drawing separators
        if stripped and all(c in "━─═" for c in stripped):
            cleaned.append("")  # blank line as section break
            continue

        # Remove HOOK: / ЗАГОЛОВОК: label prefix but keep the text
        for pat in _HOOK_PATTERNS:
            m = pat.match(stripped)
            if m:
                cleaned.append(f"*{m.group(1)}*")
                skip_hook_line = True
                break
        if skip_hook_line:
            skip_hook_line = False
            continue

        # Remove the trailing social media CTA line
        if stripped.startswith("Hey, let me know what you think"):
            continue
        if stripped.startswith("let me know what you think"):
            continue

        # Nov 11 2026: the digest's "Sign-off:" label is a writer's label,
        # never reader copy (Tesla Ep661 ended on a literal "Sign-off:").
        m = _SIGN_OFF_LABEL_RE.match(line)
        if m:
            line = m.group(1) + m.group(2)
            if not line.strip():
                continue

        # The X Takeover's template intro line is boilerplate the model copies
        # from the format spec; it says nothing and, on a day the section's
        # items were all deduplicated away, it is the section's only line.
        if _TAKEOVER_BOILERPLATE_RE.match(stripped):
            continue

        cleaned.append(line)

    return drop_empty_sections("\n".join(cleaned))


#: Nov 11 2026 (Tesla review).
_SIGN_OFF_LABEL_RE = re.compile(r"^(\s*)(?:\*\*)?Sign-?off:(?:\*\*)?\s*(.*)$", re.IGNORECASE)
_TAKEOVER_BOILERPLATE_RE = re.compile(
    r"^\**\s*Tesla X Takeover\s*[-–—:]\s*What'?’?s breaking", re.IGNORECASE)
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
#: Item sections a show may ship empty after the cross-section dedupe drops
#: their items (engine.digest_overlap keeps the header on purpose, so the
#: validators can see the section is missing). Their empty header is dropped
#: on the page even when a deeper heading follows it.
EMPTY_ITEM_SECTIONS = ("tesla x takeover", "short spot", "also today",
                       "the counterpoint")


def drop_empty_sections(md_text: str) -> str:
    """Remove a heading that has nothing under it.

    Nov 11 2026 (Tesla review): Ep661's page printed "Tesla X Takeover" and
    "Short Spot" with nothing beneath them — the dedupe had removed every
    item and kept the headers. A heading is empty when only blank lines sit
    between it and the next heading (or the end). It is dropped when that
    next heading is at the same or a higher level, or when it names one of
    :data:`EMPTY_ITEM_SECTIONS`; a parent whose content is all in deeper
    sub-headings is kept.
    """
    lines = md_text.split("\n")
    out = []
    for i, line in enumerate(lines):
        m = _MD_HEADING_RE.match(line.strip())
        if m:
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            nxt = _MD_HEADING_RE.match(lines[j].strip()) if j < len(lines) else None
            if j >= len(lines) or nxt:
                level = len(m.group(1))
                name = re.split(r"\s*[:—-]\s", m.group(2).strip("* "), maxsplit=1)[0].lower()
                if j >= len(lines) or len(nxt.group(1)) <= level or name in EMPTY_ITEM_SECTIONS:
                    continue
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out))


def _plain_line(text: str) -> str:
    """A markdown line reduced to its words, for an equality test."""
    text = re.sub(r"^\s*(?:>\s*)+", "", text or "")
    text = re.sub(r"[*_`]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def drop_leading_repeats(md_text: str, show_name: str, hook: str) -> str:
    """Remove what the hero already printed from the top of the body.

    Oct 7 2026: a reader met the headline three or four times before the
    first fact — the <h1>, the hero sub-line, then the digest's own
    ``# <Show Name>`` heading and its italic/blockquote hook line. Only the
    LEADING block is touched (everything before the first section heading),
    and only a heading that names the show or a line whose words equal the
    hook; the rest of the digest is untouched.
    """
    lines = md_text.split("\n")
    hook_plain = _plain_line(hook)
    show = (show_name or "").strip()
    out: list = []
    seen_content = False
    dropped_heading = dropped_hook = False
    in_lead = True
    for line in lines:
        stripped = line.strip()
        if in_lead and stripped:
            heading = re.match(r"^#{1,3}\s+(.+)$", stripped)
            if heading:
                text = _plain_line(heading.group(1))
                if (not seen_content and not dropped_heading and show
                        and text.startswith(show)):
                    dropped_heading = True
                    continue
                in_lead = False
            elif (hook_plain and not dropped_hook
                    and _plain_line(stripped) == hook_plain):
                dropped_hook = True
                continue
            elif not seen_content and re.fullmatch(r"(?:-{3,}|\*{3,})", stripped):
                # A rule with nothing above it once the repeats are gone.
                continue
            else:
                seen_content = True
        out.append(line)
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Episode audio (the on-page player)
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _repo_file(rel) -> Optional[Path]:
    if not rel:
        return None
    path = Path(rel)
    if not path.is_absolute():
        path = _REPO_ROOT / path
    return path if path.is_file() else None


@lru_cache(maxsize=64)
def _summaries_audio(path: str, _mtime: float) -> dict:
    from engine.summaries_io import load_summaries
    try:
        _, records = load_summaries(Path(path))
    except Exception:  # noqa: BLE001 - a bad file is not this page's crash
        return {}
    return {
        r["episode_num"]: r.get("audio_url", "")
        for r in records
        if isinstance(r, dict) and isinstance(r.get("episode_num"), int)
        and r.get("audio_url")
    }


@lru_cache(maxsize=64)
def _feed_enclosures(path: str, _mtime: float) -> dict:
    try:
        import xml.etree.ElementTree as ET
        root = ET.parse(path).getroot()
    except Exception:  # noqa: BLE001 - a broken feed is not this page's crash
        return {}
    ns = {"itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd"}
    out: dict = {}
    for item in root.findall(".//item"):
        enc = item.find("enclosure")
        url = enc.get("url", "") if enc is not None else ""
        if not url:
            continue
        ep_el = item.find("itunes:episode", ns)
        num = None
        if ep_el is not None and (ep_el.text or "").strip().isdigit():
            num = int(ep_el.text.strip())
        else:
            m = re.match(r"\s*Ep(\d+)\b", item.findtext("title", "") or "")
            if m:
                num = int(m.group(1))
        if num is not None:
            out.setdefault(num, url)
    return out


def episode_audio_url(show_config: dict, episode_num: int) -> str:
    """The published audio for one episode, for the post's player.

    Oct 7 2026: the only ``<audio>`` on a news post lived inside the
    language switcher, so ~2,000 English-only posts had no way to listen
    on the page. The digest carries no audio URL; the summaries record does
    (but keeps only the newest ~30 episodes) and the show's own feed does
    for every episode still in it. Both are what the RSS enclosure was
    built from, so the player plays exactly what a podcast app plays — the
    feed's URL already carries the OP3 prefix and is kept as it is.
    """
    if not episode_num:
        return ""
    for rel, reader in ((show_config.get("json_path"), _summaries_audio),
                        (show_config.get("rss_file"), _feed_enclosures)):
        path = _repo_file(rel)
        if path is None:
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        url = reader(str(path), mtime).get(episode_num, "")
        if url:
            return url
    return ""


# ---------------------------------------------------------------------------
# Markdown → HTML conversion
# ---------------------------------------------------------------------------

def _slugify(text: str) -> str:
    """Convert heading text to a URL-safe slug for anchor IDs."""
    slug = text.lower()
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"-+", "-", slug)
    return slug.strip("-")


def _md_inline(text: str) -> str:
    """Convert inline markdown (bold, italic, links, code) to HTML."""
    # Inline code (before bold/italic to avoid conflicts)
    text = re.sub(r"`(.+?)`", r"<code>\1</code>", text)
    # Bold
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    # Italic
    text = re.sub(r"\*(.+?)\*", r"<em>\1</em>", text)
    # Links — strip referral / affiliate / gift-link query params before they become hrefs.
    text = re.sub(
        r"\[([^\]]+)\]\(([^)]+)\)",
        lambda m: (
            f'<a href="{strip_tracking(m.group(2))}" target="_blank" '
            f'rel="noopener">{m.group(1)}</a>'
        ),
        text,
    )
    # Bare URLs on Source: / Source/Post: lines — render as hover-card
    # citation pill (Phase 3.4 of the May 2026 audit). The pill shows
    # the publisher domain inline; on hover/focus, a CSS-only popover
    # reveals the full URL so readers can verify provenance without
    # leaving the page or chasing a tab.
    #
    # The "Source/Post:" prefix was added to the catch May 14 2026
    # after operator caught raw Google News redirect URLs (the long
    # ``news.google.com/rss/articles/CBMiyg...?oc=5`` token streams)
    # bleeding into the rendered Short Spot block on the Tesla blog
    # because Short Spot uses ``Source/Post:`` not ``Source:``.
    text = re.sub(
        r'((?:Source/Post|Source):\s*)(https?://\S+)',
        lambda m: m.group(1) + _cite_html(m.group(2)),
        text,
    )
    # Any bare URL still standing becomes a link (Sept 19 2026: the guest
    # links on the Age of AI posts were plain text). Skip URLs already
    # inside an href or a tag, and leave trailing punctuation outside.
    text = re.sub(
        r'(?<![\w"\'=>/(])(https?://[^\s<>"\')\]]+?)([.,;:!?)\]]*)(?=\s|$|<)',
        lambda m: (
            f'<a href="{strip_tracking(m.group(1))}" target="_blank" '
            f'rel="noopener">{strip_tracking(m.group(1))}</a>{m.group(2)}'
        ),
        text,
    )
    return text


def _format_timestamp(seconds: float) -> str:
    """Seconds -> ``M:SS`` (or ``H:MM:SS`` past an hour)."""
    total = int(round(seconds or 0))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _load_chapters(md_path, episode_num: int) -> list[dict]:
    """Read the episode's committed chapter markers for on-page navigation.

    Returns ``[{"seconds", "time", "title"}]`` in start order, or ``[]``
    when the episode has no chapter file (older episodes, or a run where
    parsing produced too few markers). Never raises — chapters are a
    navigation nicety and must not be able to break a blog build.
    """
    if not md_path or not episode_num:
        return []
    try:
        chapters_path = Path(md_path).parent / f"chapters_ep{episode_num:03d}.json"
        if not chapters_path.exists():
            return []
        data = json.loads(chapters_path.read_text(encoding="utf-8"))
        out = []
        for entry in data.get("chapters") or []:
            title = (entry.get("title") or "").strip()
            start = entry.get("startTime")
            if not title or not isinstance(start, (int, float)):
                continue
            out.append({
                "seconds": float(start),
                "time": _format_timestamp(start),
                "title": title,
            })
        return sorted(out, key=lambda c: c["seconds"])
    except Exception:  # noqa: BLE001 — never break a build over chapters
        return []


def _domain_from_url(url: str) -> str:
    """Extract display domain from a URL."""
    try:
        parsed = urlparse(url)
        domain = parsed.netloc
        if domain.startswith("www."):
            domain = domain[4:]
        return domain
    except Exception:
        return url


def _cite_html(url: str) -> str:
    """Render a citation as a hover-card pill.

    The visible chip shows the publisher domain; the popover (revealed
    on hover or keyboard focus by the CSS in templates/blog_post.html.j2)
    shows the full URL. Pure CSS — no JavaScript required.

    ``aria-describedby`` ties the pill to the popover so screen readers
    announce the full URL when the pill receives focus.
    """
    url = strip_tracking(url)
    domain = _domain_from_url(url)
    return (
        f'<span class="cite">'
        f'<a class="cite-pill" href="{url}" '
        f'target="_blank" rel="noopener" '
        f'aria-describedby="cite-card">{domain}</a>'
        f'<span class="cite-card" id="cite-card" role="tooltip">{url}</span>'
        f'</span>'
    )


_CITE_PAIR_RE = re.compile(
    r'aria-describedby="cite-card">(.*?)<span class="cite-card" id="cite-card"',
    re.S,
)


def _number_cite_cards(html: str) -> str:
    """Give every citation pill its OWN popover id (Dec 8 2026).

    ``_cite_html`` writes ``id="cite-card"`` on every pill, so a post with
    sixteen sources had sixteen elements with one id and every pill's
    ``aria-describedby`` pointed at the FIRST popover: a screen reader read
    the first source's URL on every pill. Numbered in document order.
    """
    counter = iter(range(1, 10_000))

    def _sub(m: re.Match) -> str:
        n = next(counter)
        return (
            f'aria-describedby="cite-card-{n}">{m.group(1)}'
            f'<span class="cite-card" id="cite-card-{n}"'
        )

    return _CITE_PAIR_RE.sub(_sub, html)


def convert_md_to_blog_html(md_text: str) -> tuple[str, list[dict]]:
    """Convert cleaned markdown to semantic HTML body content.

    Returns (html_body, toc_entries) where toc_entries is a list of
    {"id": "slug", "text": "heading text", "level": 2} dicts.
    """
    lines = md_text.split("\n")
    html_parts: list[str] = []
    toc: list[dict] = []
    in_list = False
    list_type = ""  # "ul" or "ol"

    # Heading levels are NESTED, not shifted (Oct 7 2026). The page's <h1> is
    # the template's, so the body starts at <h2> — but the digests use
    # whichever markdown levels they like (most write "# Show Name" then
    # "### Section"; Tesla drops one "## Short Spot" between its "###"
    # sections), and a fixed one-level demotion produced h2 then h4 with no
    # h3 on nearly every post. A heading is h2 plus the number of OPEN
    # shallower headings above it, so a level is never skipped (capped h4).
    _open_levels: list = []
    _used_heading_ids: set = set()
    in_code_block = False
    code_block_lines: list[str] = []
    in_blockquote = False

    # A list item stays open until the next item or the end of the list,
    # so its indented continuation paragraphs are INSIDE it. Closing the
    # <li> at once put them directly in the <ol> (invalid HTML: the item's
    # body could not be spaced or grouped with its headline, Oct 7 2026).
    li_open = False

    def close_li():
        nonlocal li_open
        if li_open:
            html_parts.append("</li>")
            li_open = False

    def close_list():
        nonlocal in_list, list_type
        close_li()
        if in_list:
            html_parts.append(f"</{list_type}>")
            in_list = False
            list_type = ""

    def close_blockquote():
        nonlocal in_blockquote
        if in_blockquote:
            html_parts.append("</blockquote>")
            in_blockquote = False

    for idx, line in enumerate(lines):
        stripped = line.strip()

        # Fenced code blocks
        if stripped.startswith("```"):
            if in_code_block:
                # Close code block
                from html import escape as _html_escape
                html_parts.append("<pre><code>" + _html_escape("\n".join(code_block_lines)) + "</code></pre>")
                code_block_lines = []
                in_code_block = False
            else:
                close_list()
                close_blockquote()
                in_code_block = True
            continue
        if in_code_block:
            code_block_lines.append(line)
            continue

        if not stripped:
            # Look ahead: don't close the list if the next content line
            # continues the same list type (handles blank-line-separated items).
            if in_list:
                next_stripped = ""
                for future in lines[idx + 1:]:
                    ns = future.strip()
                    if ns:
                        next_stripped = ns
                        break
                if list_type == "ol" and re.match(r"^\d+\.\s+", next_stripped):
                    continue
                if list_type == "ul" and next_stripped.startswith("- "):
                    continue
            close_list()
            close_blockquote()
            continue

        # Blockquotes
        if stripped.startswith("> "):
            close_list()
            if not in_blockquote:
                html_parts.append("<blockquote>")
                in_blockquote = True
            html_parts.append(f"<p>{_md_inline(stripped[2:])}</p>")
            continue
        if stripped == ">":
            # Empty blockquote continuation line
            if not in_blockquote:
                html_parts.append("<blockquote>")
                in_blockquote = True
            continue
        # Close blockquote if we hit non-blockquote content
        close_blockquote()

        # Headings — nested to h2/h3/h4 (``_open_levels`` above), so the page
        # h1 stays in the template and the outline never skips a level.
        _hm = re.match(r"^(#{1,3})\s+(\S.*)$", stripped)
        if _hm:
            close_list()
            text = _hm.group(2).strip()
            md_level = len(_hm.group(1))
            while _open_levels and _open_levels[-1] >= md_level:
                _open_levels.pop()
            level = min(2 + len(_open_levels), 4)
            _open_levels.append(md_level)
            slug = _slugify(text)
            # Dec 8 2026: two headings with the same text ("Also Today" in
            # the digest and again in the Sunday segment) gave two elements
            # the same id, so the table of contents' second link landed on
            # the first. The first keeps the bare slug (no old link breaks).
            if slug in _used_heading_ids:
                n = 2
                while f"{slug}-{n}" in _used_heading_ids:
                    n += 1
                slug = f"{slug}-{n}"
            _used_heading_ids.add(slug)
            # Dec 1 2026: the narrative shows' headings carry the writer's
            # running order ("Segment 3 — The Implementation"); a reader
            # sees the section's name. The anchor keeps the full text so
            # no link to an old ``#segment-3-…`` id breaks.
            shown = _SEGMENT_PREFIX_RE.sub("", text) or text
            toc.append({"id": slug, "text": shown, "level": level})
            html_parts.append(f'<h{level} id="{slug}">{_md_inline(shown)}</h{level}>')
            continue

        # Horizontal rules
        if stripped.startswith("---") or stripped.startswith("***"):
            close_list()
            html_parts.append("<hr>")
            continue

        # Bullet lists
        if stripped.startswith("- "):
            if not in_list or list_type != "ul":
                close_list()
                html_parts.append("<ul>")
                in_list = True
                list_type = "ul"
            close_li()
            html_parts.append(f"<li>{_md_inline(stripped[2:])}")
            li_open = True
            continue

        # Numbered lists
        m = re.match(r"^(\d+)\.\s+(.+)", stripped)
        if m:
            content = m.group(2)
            if not in_list or list_type != "ol":
                close_list()
                html_parts.append("<ol>")
                in_list = True
                list_type = "ol"
            close_li()
            html_parts.append(f"<li>{_md_inline(content)}")
            li_open = True
            continue

        # Indented continuation (belongs to previous list item)
        if in_list and line.startswith("   "):
            html_parts.append(f"<p class=\"blog-list-cont\">{_md_inline(stripped)}</p>")
            continue

        # Regular paragraph
        close_list()
        html_parts.append(f"<p>{_md_inline(stripped)}</p>")

    close_list()
    close_blockquote()
    # Close any unclosed code block
    if in_code_block and code_block_lines:
        from html import escape as _html_escape
        html_parts.append("<pre><code>" + _html_escape("\n".join(code_block_lines)) + "</code></pre>")
    return _number_cite_cards("\n".join(html_parts)), toc


# ---------------------------------------------------------------------------
# Schema.org JSON-LD
# ---------------------------------------------------------------------------

_OP3_MEASURED_HOST = "https://audio.nerranetwork.com/"


def _measured_audio_url(url: str) -> str:
    """Route the blog player through the OP3 prefix the RSS enclosure uses.

    Sep 4 2026 flagship pass: the blog ``<audio>`` played the bare R2 URL,
    so every play from a blog post (the page search sends readers to) was
    invisible to OP3 while the same file in a podcast app counted. Only
    the network's own audio host is prefixed, an already-prefixed URL is
    left alone, and any other host (a guest recording, an external
    embed) is untouched.
    """
    url = (url or "").strip()
    if not url.startswith(_OP3_MEASURED_HOST):
        return url
    try:
        from engine.publisher import apply_op3_prefix
        return apply_op3_prefix(url)
    except Exception:  # pragma: no cover - never let measurement break a page
        return url


def _build_jsonld(metadata: dict, show_name: str, blog_url: str,
                   show_config: dict | None = None,
                   *, transcript_url: str = "", audio_url: str = "",
                   translations: dict | None = None,
                   guest_name: str = "",
                   guest_image: str = "",
                   guest_same_as: list | None = None,
                   image_url: str = "",
                   corrections: list | None = None) -> str:
    """Build Schema.org JSON-LD: the article + PodcastEpisode (as array).

    The article is a ``NewsArticle`` on a show that reports fetched articles
    and a ``BlogPosting`` everywhere else (:func:`article_schema_type`).
    Either way the author is the show ORGANIZATION with ``sameAs`` on the
    AI-disclosure page — never a Person: a cloned voice reading model-written
    text is not an author, and ``ai-disclosure.html`` says so. *image_url*
    is the episode's own share card (the page's og:image); the cover is the
    fallback. ``dateModified`` is the newest correction filed against the
    episode (*corrections*, from ``engine.corrections``) when one is newer
    than ``datePublished``, else ``datePublished`` — never the build clock,
    the same rule as the sitemap's lastmod.

    PodcastEpisode enables Google's podcast features in Search results, links
    each episode to its PodcastSeries, and surfaces episode number / duration
    in rich results.
    """
    in_language = _show_lang.page_lang(
        show_config.get("slug") if show_config else None)

    date_published = metadata.get("date_iso", "")
    date_modified = max(
        [date_published] + [str(c.get("date") or "") for c in (corrections or [])
                            if isinstance(c, dict)]
    )
    show_page = (show_config or {}).get("show_page", "")
    blog_posting = {
        "@context": "https://schema.org",
        "@type": article_schema_type(show_config),
        "headline": metadata.get("title", ""),
        "description": metadata.get("hook", ""),
        "datePublished": date_published,
        "dateModified": date_modified,
        "wordCount": metadata.get("word_count", 0),
        "articleSection": show_name,
        "inLanguage": in_language,
        # A public post is always free to read: a members-only episode never
        # renders one (engine/access.py moves its text under members/, and
        # every public surface reads the top level).
        "isAccessibleForFree": True,
        "author": {
            "@type": "Organization",
            "name": show_name,
            "url": f"https://nerranetwork.com/{show_page}" if show_page else "https://nerranetwork.com",
            "sameAs": [AI_DISCLOSURE_URL],
        },
        "publisher": {
            "@type": "Organization",
            "name": "Nerra Network",
            "url": "https://nerranetwork.com",
            "logo": publisher_logo_ld(),
        },
        "url": blog_url,
        "mainEntityOfPage": blog_url,
    }
    if image_url:
        blog_posting["image"] = image_url
    elif show_config and show_config.get("podcast_image"):
        blog_posting["image"] = f"https://nerranetwork.com/{show_config['podcast_image']}"
    if show_config and show_config.get("meta_keywords"):
        blog_posting["keywords"] = show_config["meta_keywords"]
    # An interview is ABOUT a person, and the person is what a reader
    # searches for. Named on both blocks; the author stays the show.
    guest_entity = {"@type": "Person", "name": guest_name} if guest_name else None
    # Oct 25 2026: the photo from their public profile and the profiles
    # themselves, so a search engine can tell which person this is.
    if guest_entity and guest_image:
        guest_entity["image"] = guest_image
    if guest_entity and guest_same_as:
        guest_entity["sameAs"] = list(guest_same_as)
    if guest_entity:
        blog_posting["about"] = guest_entity

    podcast_episode = {
        "@context": "https://schema.org",
        "@type": "PodcastEpisode",
        "name": metadata.get("title", ""),
        "description": metadata.get("hook", ""),
        "datePublished": metadata.get("date_iso", ""),
        "url": blog_url,
        "inLanguage": in_language,
        "episodeNumber": metadata.get("episode_num", 0),
    }
    if guest_entity:
        podcast_episode["about"] = guest_entity
    if show_config:
        podcast_episode["partOfSeries"] = {
            "@type": "PodcastSeries",
            "name": show_config.get("name", show_name),
            "url": f"https://nerranetwork.com/{show_config.get('show_page', '')}",
        }
        if show_config.get("podcast_image"):
            podcast_episode["image"] = f"https://nerranetwork.com/{show_config['podcast_image']}"

    # Transcript + audio (supplied by generate_blog_post_html once the TTS
    # transcript has been loaded). Emitted only when present so the JSON stays
    # tight. This is the single canonical PodcastEpisode for the page.
    if transcript_url:
        podcast_episode["transcript"] = transcript_url
    if audio_url:
        # The English track plus any per-language audio versions (June 2026
        # multilingual). Listing each track with its inLanguage lets search
        # engines surface the episode's FR/RU/ES/ZH availability. Single track
        # stays a lone object (back-compat); multiple becomes a list.
        media = [{"@type": "MediaObject", "contentUrl": audio_url, "inLanguage": in_language}]
        for code, track in (translations or {}).items():
            t_url = (track or {}).get("audio_url")
            if t_url:
                media.append({"@type": "MediaObject", "contentUrl": t_url, "inLanguage": code})
        podcast_episode["associatedMedia"] = media if len(media) > 1 else media[0]
        if len(media) > 1:
            # availableLanguage advertises every language the episode plays in.
            podcast_episode["availableLanguage"] = [m["inLanguage"] for m in media]

    # ``ensure_ascii=False`` so Cyrillic show names ("Финансы Просто",
    # "Привет, Русский!") render as readable Unicode in the page source
    # instead of as ``Фи...`` escape sequences. Better for
    # SEO indexing and shareable copy-paste.
    return json.dumps(
        [blog_posting, podcast_episode], indent=2, ensure_ascii=False
    )


# ---------------------------------------------------------------------------
# High-level generators
# ---------------------------------------------------------------------------

def next_episode_placeholder(schedule: str, *, is_ru: bool = False) -> dict:
    """Copy for the latest post's "next episode" nav slot, from the show's
    registry ``schedule`` string (``shows/network_meta.yaml`` /
    ``NETWORK_SHOWS``).

    Daily shows keep "New episode tomorrow"; a weekly show names its day
    ("New episode Monday"); alternate cadences and the interview shows get
    a cadence-neutral line, never a promise the show cannot keep. Returns
    ``{"label": ..., "title": ...}``; every branch is a safe default so a
    missing or unrecognised schedule never breaks a render.
    """
    sched = (schedule or "").strip().lower()
    if is_ru:
        # The two Russian shows are alternate-day; keep the neutral line.
        return {"label": "Следующий выпуск →", "title": "Новый выпуск скоро"}
    if not sched or sched.startswith("daily"):
        return {"label": "Tomorrow →", "title": "New episode tomorrow"}
    days = ("monday", "tuesday", "wednesday", "thursday", "friday",
            "saturday", "sunday")
    for day in days:
        if day in sched:
            return {"label": "Next episode →", "title": f"New episode {day.title()}"}
    if "weekly" in sched:
        return {"label": "Next week →", "title": "New episode next week"}
    if "weekday" in sched:
        return {"label": "Next episode →", "title": "New episode next weekday"}
    return {"label": "Next episode →", "title": "New episode coming"}


def show_follow_links(show_slug: str, show_config: dict | None) -> list[dict]:
    """Where a reader can follow *show_slug*: ``[{label, url, kind}]``.

    The same resolution the show page uses (registry URL, else the id in the
    show YAML), so a post never links an app the show page does not. Empty
    for a gated show (members-only shows never ask for a follow), for a show
    with no feed on disk (no surface advertises something that does not
    exist) and on any failure: a post is never worth less for a missing row.
    """
    cfg = show_config or {}
    try:
        from engine import access as _access
        from generate_html import (
            ROOT as _root, _apple_links_for, _read_show_youtube,
            _spotify_url_for,
        )

        if _access.mode_for_slug(show_slug) != "public":
            return []
        rss = cfg.get("rss_file") or ""
        if not rss or not (_root / rss).exists():
            return []
        links: list[dict] = []
        apple = _apple_links_for(show_slug, cfg.get("apple_podcasts_url"))
        if apple.get("apple_podcasts_url"):
            links.append({"label": "Apple Podcasts", "kind": "apple",
                          "url": apple["apple_podcasts_url"]})
        spotify = _spotify_url_for(show_slug, cfg.get("spotify_url"))
        if spotify:
            links.append({"label": "Spotify", "kind": "spotify", "url": spotify})
        yt = _read_show_youtube(show_slug)
        if yt.get("youtube_enabled") and yt.get("youtube_playlist_url"):
            links.append({"label": "YouTube", "kind": "youtube",
                          "url": yt["youtube_playlist_url"]})
        links.append({"label": "RSS", "kind": "rss", "url": rss})
        return links
    except Exception:  # noqa: BLE001 - never block a post on a follow row
        return []


def _blog_meta_description(metadata: dict, show_config: dict) -> str:
    """A description that is not just a copy of the <title>.

    Previously this was the raw hook while the <title> was that same hook
    truncated — so 99% of posts shipped a description that was a prefix of
    their own title. Google gains nothing from the repeat and often
    rewrites the snippet instead. The hook is a complete sentence, so it
    stays the spine; the show name is appended for context when there is
    room inside the ~160 chars a result actually shows.
    """
    hook = (metadata.get("hook") or "").strip()
    if not hook:
        return (show_config.get("description") or "").strip()
    suffix = f" {show_config['name']}, episode {metadata.get('episode_num', 0)}."
    if len(hook) + len(suffix) <= 160:
        # Keep a hook's own terminal ?/!/… — appending "." after them
        # shipped "scary?." in 24 live descriptions.
        if hook[-1] in "?!…":
            return hook + suffix
        return hook.rstrip(" .") + "." + suffix
    return hook


def _blog_index_description(show_config: dict) -> str:
    """A show blog index's meta description, inside the ~160 a result shows.

    Dec 8 2026: ``"Read all <Show> episodes as blog posts. <description>"``
    ran to 404 characters on 22 of the indexes, so Google cut every one of
    them mid-word. The lead sentence stays; the show's own description
    follows as whole sentences, or its first clause when no sentence fits
    (``engine.titles.fit_description`` owns the budget).
    """
    from engine.titles import META_DESCRIPTION_MAX, fit_description

    lead = f"Read all {show_config['name']} episodes as blog posts."
    desc = " ".join((show_config.get("description") or "").split())
    if not desc:
        return lead
    whole = fit_description(f"{lead} {desc}")
    if whole != lead:
        return whole
    rest = fit_description(desc, META_DESCRIPTION_MAX - len(lead) - 1)
    return f"{lead} {rest}".strip()


def _interview_page_title(interview: dict, show_config: dict, ep_num: int) -> str:
    """``<title>`` for an interview episode, or "" when it is not one.

    Clipped through ``engine.titles`` like every other truncation on the site
    (CLAUDE.md's first standing rule): the identifier is the part that gives,
    because the guest's name must survive intact.
    """
    name = (interview or {}).get("guest_name", "").strip()
    if not name:
        return ""
    lead = name
    identifier = (interview or {}).get("guest_identifier", "").strip()
    if identifier:
        budget = _web_title_lead_max() - len(name) - 3
        if budget > 12:
            lead = f"{name} — {_clip_words(identifier, budget)}"
    return _web_page_title(lead, show_config["name"])


def _episode_og_image(metadata: dict, show_config: dict, ep_num) -> str:
    """The episode's share card URL (``digests/<dir>/share_cards.json``), or
    the show cover — base.html.j2 maps a cover to the show's card."""
    md_path = metadata.get("_md_path")
    if md_path and ep_num:
        try:
            from engine.share_cards import episode_card_url
            url = episode_card_url(Path(md_path).parent, ep_num)
            if url:
                return url
        except Exception:  # noqa: BLE001 - a preview image never breaks a post
            pass
    return f"https://nerranetwork.com/{show_config.get('podcast_image', '')}"


def _episode_og_alt(metadata: dict, show_config: dict, ep_num) -> str:
    hook = (metadata.get("hook") or metadata.get("title") or "").strip()
    name = show_config.get("name", "")
    if hook and ep_num:
        return f"{name}, episode {ep_num}: {hook}"
    return name


def generate_blog_post_html(
    md_text: str,
    metadata: dict,
    show_config: dict,
    template_env,
    *,
    prev_post: Optional[dict] = None,
    next_post: Optional[dict] = None,
    related_posts: Optional[list] = None,
    youtube_url: str = "",
    youtube_short_url: str = "",
    youtube_release: str = "",
    youtube_short_release: str = "",
    translation_bodies: Optional[dict] = None,
) -> str:
    """Generate a complete blog post HTML page from digest markdown.

    Parameters
    ----------
    md_text : str
        Raw episode digest markdown.
    metadata : dict
        Output of extract_blog_metadata().
    show_config : dict
        Show entry from NETWORK_SHOWS.
    template_env :
        Jinja2 Environment.
    prev_post / next_post :
        Optional metadata dicts for prev/next navigation.
    """
    show_slug = show_config["slug"]
    ep_num = metadata.get("episode_num", 0)

    # An interview post promotes the guest, the player and the talking points
    # into the hero, so the body drops those sections rather than printing
    # them a second time. Every other show reads the whole digest as before.
    _body_md = (
        interview_body_markdown(md_text)
        if is_interview_show(show_slug) else md_text
    )
    cleaned = clean_digest_for_blog(_body_md)
    if not is_interview_show(show_slug):
        # The hero prints the show name and the hook; the body need not
        # open on both again (an interview body is already restructured).
        cleaned = drop_leading_repeats(
            cleaned, show_config["name"], metadata.get("hook", ""))
    body_html, toc = convert_md_to_blog_html(cleaned)
    stories: list[dict] = []
    if not is_interview_show(show_slug):
        body_html, stories = story_index(body_html)
    blog_url = f"https://nerranetwork.com/blog/{show_slug}/ep{ep_num:03d}.html"

    # Per-episode title (SEO): digests lead with a "# <Show Name>" heading, so
    # the extracted title is almost always just the show name — which would make
    # every post's <title>, <h1>, and schema headline identical (terrible for
    # per-episode SEO and discovery). Prefer the unique episode hook whenever the
    # extracted title is empty or is just the show name. Fall back to the show
    # name only when there is no hook either.
    _extracted = (metadata.get("title") or "").strip()
    _hook = (metadata.get("hook") or "").strip()
    _show = show_config["name"]
    # Match the show-name fallback without over-reaching: equality or a
    # leading "# <Show Name> — subtitle" heading. Deliberately NOT a bare
    # substring check, so a genuinely unique title that merely *mentions* the
    # show name mid-sentence keeps its own title.
    _is_show_name = (
        not _extracted
        or _extracted == _show
        or _extracted.startswith(_show)
    )
    if _is_show_name and _hook:
        metadata["title"] = _hook
    elif not _extracted:
        metadata["title"] = _show

    # Source cards for the "Sources" section. Dedupe by URL (not by domain) so
    # every DISTINCT article is linked — shows that cite many articles from one
    # publisher (e.g. several reddit.com threads) keep all of them instead of
    # collapsing to a single card. Same URL cited by multiple stories still
    # shows once.
    #
    # For aggregator URLs the domain is "news.google.com", which names
    # the redirector instead of the outlet that did the reporting. The
    # digest already carries the real publisher on the item's headline
    # line, so recover it from there — no network call, and it works
    # retroactively for every already-committed digest.
    publisher_labels = _publisher_labels_by_url(md_text)
    story_titles = _story_titles_by_url(md_text)
    source_domains = []
    seen_urls = set()
    for url in metadata.get("source_urls", []):
        if url in seen_urls:
            continue
        seen_urls.add(url)
        domain = _domain_from_url(url)
        card = {"url": url, "domain": domain, "publisher": "", "aggregator": False,
                "story": story_titles.get(url) or story_titles.get(_url_without_query(url), "")}
        if _is_aggregator_url(url):
            card["aggregator"] = True
            publisher = publisher_labels.get(url, "")
            if publisher:
                # Show who reported it. The href stays the Google link —
                # it is the only URL we have that reaches the article,
                # and it does resolve in a browser.
                card["publisher"] = publisher
                card["domain"] = publisher
        source_domains.append(card)

    # Load on-page transcript. Prefer *_reader.txt (pre-pronunciation
    # canonical spelling — July 2026 improvements pack) so blog/SEO never
    # shows TTS respellings ("koo-dah", number-words). Fall back to
    # *_tts.txt for historical episodes. Speech tags are stripped either way.
    transcript_text = ""
    try:
        _md_path = metadata.get("_md_path")
        if _md_path:
            _digest_dir = Path(_md_path).parent
            from engine.utils import strip_speech_tags
            _reader_files = sorted(
                _digest_dir.glob(f"*_Ep{ep_num:03d}_*_reader.txt")
            )
            _tts_files = sorted(
                _digest_dir.glob(f"*_Ep{ep_num:03d}_*_tts.txt")
            )
            _src = (_reader_files[-1] if _reader_files
                    else (_tts_files[-1] if _tts_files else None))
            if _src is not None:
                _raw = _src.read_text(encoding="utf-8").strip()
                transcript_text = strip_speech_tags(_raw)
    except Exception:
        pass  # Non-fatal — transcript is optional

    # Interview shows have neither file: `run_show` writes *_reader.txt and
    # *_tts.txt, and the Nerra Voices pipeline bypasses run_show. Their
    # transcript is the digest's own `### Transcript` section, which
    # interview_body_markdown stops printing open in the article. It wins
    # outright if both were ever present — it is the text a named human being
    # read and approved, and the TTS script is not.
    if is_interview_show(show_slug):
        _interview_transcript = interview_transcript_markdown(md_text)
        if _interview_transcript:
            transcript_text = _interview_transcript

    # Chapters (July 28 2026). These have been generated, committed and
    # shipped in the podcast feeds for months, but the website surfaced
    # them nowhere — a reader arriving from search saw a wall of
    # transcript with no way to tell what the episode covers. The data is
    # already on disk at build time, so this costs nothing to generate.
    chapters = _load_chapters(metadata.get("_md_path"), ep_num)

    # Verified claims + provenance (Oct 1 2026). The source-integrity gate has
    # committed a ``<stem>_claims.json`` beside every digest since Aug 2026
    # and no reader surface rendered it: the AI badge said "transparently"
    # and the page offered nothing to check. The panel lists each verified
    # claim with its source; the provenance line states the episode's own
    # numbers (sources, claims checked, sentences removed) from the same
    # files, never typed. Both are read-only on the sidecar.
    verified_claims, claims_summary = load_verified_claims(metadata.get("_md_path"))
    _host_kind = _show_host_kind(show_slug)
    # "Written from N sources" counts every distinct URL the episode cites:
    # the Sources cards plus the ledger's source URLs (a verified claim's
    # source is a source the episode was written from, whether or not the
    # digest also carried it as a Source: line).
    _source_urls_cited = {c["url"] for c in source_domains} | {
        c["source_url"] for c in verified_claims}
    episode_provenance = _brand.episode_provenance_parts(
        len(_source_urls_cited), claims_summary["verified"],
        claims_summary["stripped"], _host_kind,
        flagged=claims_summary.get("flagged", 0),
    )
    # The show's page on the public claims ledger (Oct 1 2026). Every show
    # with a YAML gets one from generate_claims_pages; a registry-only show
    # (Nerra Daily) links the network page instead. Internal link: no UTM.
    _shows_dir = Path(__file__).resolve().parent.parent / "shows"
    claims_page_url = (
        f"claims/{show_slug}.html" if (_shows_dir / f"{show_slug}.yaml").is_file()
        else "claims.html"
    )
    # Corrections filed against this episode (engine.corrections) render as
    # a dated box at the top of the article. Empty on the ordinary day.
    _md_path_for_corrections = metadata.get("_md_path")
    corrections = (
        corrections_for(Path(_md_path_for_corrections).parent, ep_num)
        if _md_path_for_corrections else []
    )
    # A correction that amends the headline (Oct 14 2026): the title the
    # page, the <title> and the social card carry says so up front.
    if any(c.get("amend_headline") for c in corrections) and metadata.get("title"):
        metadata = dict(metadata)
        metadata["title"] = corrected_title(metadata["title"], is_ru=_show_lang.is_russian(show_slug))

    # Interview shows (Sep 21 2026). The Age of AI and Nerra Voices commit a
    # digest with a named guest, a one-line identifier and their own links,
    # and none of it reached this page: the guest's name first appeared as an
    # <h4> a third of the way down and there was no player at all, because
    # extract_blog_metadata finds no audio_url in an interview digest. Read
    # the structure back out and put the identity and the audio above the
    # fold. Returns {} for every other show, so nothing else changes.
    interview = interview_context(
        md_text, show_slug, ep_num,
        summaries_path=show_config.get("json_path", ""),
        rss_path=show_config.get("rss_file", ""),
    )
    # The player and the PodcastEpisode contentUrl want the same URL, and the
    # summaries record is the one the RSS enclosure was built from. Set it on
    # the metadata before the JSON-LD is built so search engines get it too.
    if interview.get("audio_url") and not metadata.get("audio_url"):
        metadata["audio_url"] = interview["audio_url"]
    # Every caller gets the player, not only the ``--blogs`` path that merges
    # the summaries record first (run_show, the per-show regen, a recovery
    # script all build the metadata from the digest alone).
    if not metadata.get("audio_url"):
        metadata["audio_url"] = episode_audio_url(show_config, ep_num)
    if interview:
        # Talking points are model prose with markdown emphasis; render it
        # the way the body renders it rather than printing the asterisks.
        for key in ("talking_points", "closing_notes"):
            interview[f"{key}_html"] = [
                _md_inline(str(p)) for p in interview.get(key) or []]
        # The chapter section reads a chapters_epNNN.json these shows never
        # write; the record's chapters (already gated by the transcript in
        # engine.interviews) take its place, in the shape the section wants.
        if not chapters and interview.get("chapters"):
            chapters = sorted(
                ({"seconds": float(c.get("start", 0)),
                  "time": _format_timestamp(float(c.get("start", 0))),
                  "title": str(c.get("title", "")).strip()}
                 for c in interview["chapters"]
                 if isinstance(c, dict) and c.get("title")),
                key=lambda c: c["seconds"],
            )
        # Name the neighbours. "Episode 3" tells a reader nothing about
        # whether they want it; "Adrian Wolfberg" is the whole proposition.
        _sp = show_config.get("json_path", "")
        interview["prev_guest"] = guest_name_for(
            _sp, (prev_post or {}).get("episode_num"))
        interview["next_guest"] = guest_name_for(
            _sp, (next_post or {}).get("episode_num"))
        interview["apply_page"] = show_config.get("apply_page", "")

    # Build JSON-LD now that the transcript is known, so the (single, canonical)
    # PodcastEpisode block can carry the transcript + audio links.
    _transcript_url = f"{blog_url}#transcript" if transcript_text else ""
    _audio_url = _measured_audio_url(metadata.get("audio_url", ""))
    jsonld = _build_jsonld(
        metadata, show_config["name"], blog_url, show_config,
        transcript_url=_transcript_url, audio_url=_audio_url,
        translations=metadata.get("translations", {}) or {},
        guest_name=(interview or {}).get("guest_name", ""),
        guest_image=(interview or {}).get("guest_photo", ""),
        # sameAs is for pages that ARE the person (their X account, their
        # LinkedIn profile), not their company's site or its socials.
        guest_same_as=[link["url"] for link in (interview or {}).get("guest_links") or []
                       if re.match(r"^https://(?:www\.)?(?:x\.com/[A-Za-z0-9_]{1,15}/?$|"
                                   r"linkedin\.com/in/)", str(link.get("url", "")))],
        # Nov 3 2026: the share card the page already names as og:image, and
        # the corrections filed against this episode (dateModified).
        image_url=_episode_og_image(metadata, show_config, ep_num),
        corrections=corrections,
    )

    # A show can swap the post template from its registry entry, the same way
    # ``show_page_template`` swaps the show page. Same context either way.
    template = template_env.get_template(
        show_config.get("blog_post_template", "blog_post.html.j2"))

    from generate_html import _build_all_shows_list, _path_prefix

    # A caller that passes no recommendations (run_show writes today's post
    # through here directly) gets the same seeded picks the regen gives it,
    # so the newest post — the one a reader is most likely on — is not the
    # one post with no "You Might Also Like". An explicit [] means none.
    if related_posts is None:
        try:
            from generate_html import _cross_show_pool, _pick_cross_show_related
            _md_stem = Path(metadata.get("_md_path") or metadata.get("filename") or "").stem
            related_posts = _pick_cross_show_related(
                show_slug, _cross_show_pool(), seed=_md_stem,
                post_date=metadata.get("date_iso", ""))
        except Exception:  # noqa: BLE001 - recommendations never block a post
            related_posts = []

    path_key = f"blog/{show_slug}/ep{ep_num:03d}.html"

    context = {
        "path_prefix": _path_prefix(path_key),
        # <title> and description must not be the same string. The full
        # headline lives in the <h1>, the schema headline and the
        # description; the <title> carries a word-safe lead plus the
        # episode and brand, so the part Google actually renders (~60
        # chars) is a readable phrase rather than a severed word.
        # An interview's <title> names the PERSON. The generic title is a
        # word-safe lead off the digest's thesis sentence, which for these
        # episodes reads "A marketing founder scaling PIPPA tests whether…" —
        # a search result that never says "Hogan Shrum", the one string
        # anybody looking for this episode would actually type.
        # Nov 3 2026: "<lead> · <Show>", no episode number — the show name
        # now begins inside the ~60 characters a result displays
        # (engine.titles.web_page_title owns the shape and the budget).
        "page_title": (
            _interview_page_title(interview, show_config, ep_num)
            or _web_page_title(metadata["title"], show_config["name"])
        ),
        "meta_description": _blog_meta_description(metadata, show_config),
        "meta_keywords": show_config.get("meta_keywords", ""),
        "theme_color": show_config.get("theme_color", ""),
        # Oct 18 2026: the episode's own share card when run_show recorded
        # one; else the cover, which base.html.j2 turns into the show card.
        "og_image": _episode_og_image(metadata, show_config, ep_num),
        "og_image_alt": _episode_og_alt(metadata, show_config, ep_num),
        "canonical_url": blog_url,
        "show_color": show_config["brand_color"],
        "show_color_dark": show_config.get("brand_color_dark", show_config["brand_color"]),
        "all_shows": _build_all_shows_list(),
        # Blog-specific
        # Subject links (Sep 2026, phase 4): every post points at the
        # evergreen hub for its topics. Without these the hubs are orphans
        # reachable only from the nav, and an orphan page does not rank.
        "topic_hubs": _topic_hubs_for(show_slug),
        # Guest identity, talking points and links for an interview episode;
        # empty dict for every other show (the template gates on it).
        "interview": interview,
        # The credit and the one-line provenance (Sep 22 2026), interview
        # posts only — engine.brand scopes the review paragraph to the shows
        # that have the gate, and a news post keeps its shape untouched.
        "creator_name": _brand.NETWORK_CREATOR_NAME if interview else "",
        "creator_credit": _brand.creator_credit(show_slug) if interview else [],
        "interview_provenance": (
            _brand.interview_provenance(
                interview.get("guest_name", ""), interview.get("cohost_name", ""))
            if interview else []
        ),
        "blog_author": _show_host_name(show_slug),
        "show_name": show_config["name"],
        "show_slug": show_slug,
        # Nov 24 2026: where to follow the show, in the post's own hero. An
        # episode post is where a search or a shared link lands, and it
        # linked no podcast app at all on a phone.
        "follow_links": show_follow_links(show_slug, show_config),
        "podcast_image": show_config.get("podcast_image", ""),
        "episode_title": metadata.get("title", ""),
        "episode_num": ep_num,
        "episode_date": metadata.get("date", ""),
        "episode_date_iso": metadata.get("date_iso", ""),
        # Dec 18 2026: "" for an indexable post, the noindex tag for a news
        # post past its fresh window (engine/index_policy.py owns the rule).
        "robots_tag": _index_policy.robots_meta(
            show_slug, ep_num, metadata.get("date_iso", "")),
        "hook": metadata.get("hook", ""),
        "reading_time_min": metadata.get("reading_time_min", 1),
        "word_count": metadata.get("word_count", 0),
        "blog_body": body_html,
        "toc": toc,
        "source_domains": source_domains,
        "source_urls": metadata.get("source_urls", []),
        # The verified-claims panel + the one-line provenance (Oct 1 2026).
        # ``claims_summary.present`` tells the template whether a ledger
        # exists at all; ``total`` 0 renders the honest one-liner.
        "verified_claims": verified_claims,
        "key_facts": key_facts(verified_claims),
        "story_index": stories,
        "story_index_open": STORY_INDEX_OPEN,
        "claims_summary": claims_summary,
        "claims_page_url": claims_page_url,
        "episode_provenance": episode_provenance,
        "host_kind": _host_kind,
        # The one listener-facing address (engine.brand.CONTACT_EMAIL) and
        # the prefilled "Report an error" link built from it.
        "contact_email": _brand.CONTACT_EMAIL,
        "report_error_mailto": report_error_mailto(
            show_config["name"], ep_num, blog_url),
        "corrections": corrections,
        "chapters": chapters,
        "jsonld": jsonld,
        "prev_post": prev_post,
        "next_post": next_post,
        "rss_file": show_config.get("rss_file", ""),
        # Sep 19 2026: a show's companion resources, rendered as a panel
        # under the episode nav (Offshore North: the campaign dashboard and
        # the Plain Sailing glossary). Empty for every other show.
        "show_resources": _show_resources(show_slug),
        # Dec 1 2026: the studio product paired with this show
        # (engine.sister_brands), keyed by the EPISODE's date so the nightly
        # rebuild never adds it to a page published before the pairing.
        "sister_brand": _sister_brand_panel(show_slug, ep_num, metadata),
        # Dec 8 2026: a booked sponsor's panel (engine.sponsors), keyed by the
        # episode's date like the sister brand. {} when nothing is booked.
        "sponsor": _sponsor_panel(show_slug, ep_num, metadata),
        # Sep 2026: per-show rating/review ask (SpaceX Ask B from Ep 99).
        # Owned by engine.episode_ask so RSS show notes and the blog footer
        # cannot drift. None for shows/episodes without an entry.
        "episode_ask": episode_ask_for(show_slug, ep_num),
        "blog_rss_url": f"https://nerranetwork.com/blog_{show_slug}.rss",
        "show_page": show_config.get("show_page", ""),
        "summaries_page": show_config.get("summaries_page", ""),
        # Public story-tracker page for narrative-memory shows (June 2026
        # review: the tracker page was only linked from the show page —
        # linking it from every episode post turns each post into an
        # entry point to the binge surface).
        "narrative_page": (
            show_config.get("show_page", "").replace(".html", "-narrative.html")
            if show_slug in ("tesla", "models_agents", "fascinating_frontiers", "planetterrian", "spacex")
            and show_config.get("show_page")
            else ""
        ),
        "blog_index_url": f"../../blog/{show_slug}/index.html",
        # Share-row destinations (Sep 2026). These are the ONE place on the
        # website where a reader hands our own URL to someone else, so they
        # are the only site links whose campaign the funnel report can read.
        # They used to be tagged in the template with
        # ``utm_campaign=blog``, which parse_campaign_id() rejects — every
        # click earned by a share was counted as unattributed traffic.
        "share_urls": _share_urls(show_slug, ep_num, blog_url),
        "tagline": show_config.get("tagline", ""),
        "transcript": transcript_text,
        # The collapsed transcript box shows this much before a reader opens
        # it, and says how long the whole thing is. Empty preview = a
        # transcript short enough that the box has nothing to hide.
        "transcript_preview": transcript_preview(transcript_text),
        "transcript_word_count": len(transcript_text.split()),
        # PodcastEpisode JSON-LD fields. These were referenced by the template
        # but never supplied, so url/datePublished/contentUrl/transcript all
        # rendered empty. Populate them from the data we already have. The
        # transcript lives inline on this page, so the transcript URL is this
        # page's #transcript anchor (only when a transcript is actually present).
        "page_url": blog_url,
        "date": metadata.get("date_iso", "") or metadata.get("date", ""),
        "audio_url": _audio_url,
        # Per-language audio tracks (June 2026 multilingual). Empty/absent for
        # English-only episodes → the template renders no switcher.
        "translations": metadata.get("translations", {}) or {},
        # Per-language readable BODY (rendered from each translated audio
        # script). Empty when no translated script is on disk → English only.
        "translation_bodies": translation_bodies or {},
        "transcript_url": f"{blog_url}#transcript" if transcript_text else "",
        # Russian shows render UI strings (incl. the AI badge) in Russian.
        "_is_ru": _show_lang.is_russian(show_slug),
        "related_posts": related_posts or [],
        # The show's Buttondown newsletter tag. NOTE this reads the RAW
        # registry entry: generate_blog_posts passes NETWORK_SHOWS[slug]
        # straight through, so the value is the registry's ``newsletter_tag``
        # and NOT the one _newsletter_tag_for_slug resolves for the summaries
        # and show-page context. The fallback is the display NAME, which is
        # Cyrillic on the two Russian shows and which Buttondown rejects — so
        # those two registry entries must keep their ASCII tag. Guarded by
        # tests/test_registry_pass_2026_09_21.py.
        "newsletter_tag": show_config.get("newsletter_tag")
            or show_config["name"],
        # Cadence-aware "next episode" placeholder on the latest post
        # (Sep 14 2026 Offshore North review, fix 12): the template said
        # "New episode tomorrow" on every show, weekly ones included.
        "next_episode_nav": next_episode_placeholder(
            show_config.get("schedule", ""),
            is_ru=_show_lang.is_russian(show_slug),
        ),
        "page_lang": _show_lang.page_lang(show_slug),
        # YouTube cross-posting — when present, the template renders a
        # "Watch on YouTube" button next to the existing podcast/summaries CTAs.
        "youtube_url": youtube_url or metadata.get("youtube_url", ""),
        "youtube_short_url": youtube_short_url or metadata.get("youtube_short_url", ""),
        # Oct 31 2026: a video that is still private carries its release
        # instant; the button is rendered hidden and the site script shows
        # it once that time has passed (assets/js/nn-app.js).
        "youtube_release": youtube_release,
        "youtube_short_release": youtube_short_release,
        # For structured data in the blog post template (PodcastEpisode JSON-LD).
        # Falls back gracefully so | tojson never receives Undefined.
        "summary": metadata.get("hook", "") or metadata.get("title", ""),
    }

    return template.render(**context)


#: Posts per page on a SHOW's blog index. Matches the network hub's own
#: page size so the two archives read the same way.
#:
#: Sep 21 2026: the per-show indexes were complete lists. Tesla's was 217
#: cards and 232 KB — every card carrying a date, an episode number, a
#: reading time, a 160-character hook and a language rail — served to a
#: phone that wanted the latest episode, growing by one card a day forever.
#: The Sep 3 pass capped the network hub for exactly this reason and left
#: the per-show ones "complete"; completeness is now pages, which is the
#: same promise with a bounded first byte.
BLOG_INDEX_POSTS_PER_PAGE = 24


def blog_index_page_count(total_posts: int,
                          per_page: int = BLOG_INDEX_POSTS_PER_PAGE) -> int:
    """How many pages *total_posts* needs. Always at least one."""
    if per_page <= 0:
        return 1
    return max(1, -(-int(total_posts) // per_page))


def blog_index_page_path(show_slug: str, page: int) -> str:
    """Site-relative path of one page of a show's index.

    Page 1 is ``index.html`` and NOT ``page1.html``: it is the URL the whole
    site, every feed and every search engine already points at, and moving it
    would retire ~18 live URLs to save a branch.
    """
    return (f"blog/{show_slug}/index.html" if page <= 1
            else f"blog/{show_slug}/page{page}.html")


def generate_blog_index_html(
    posts: list[dict],
    show_config: dict,
    template_env,
    *,
    page: int = 1,
    total_pages: int = 1,
    interview_cards: dict | None = None,
    archive_picks: list[dict] | None = None,
) -> str:
    """Generate one page of a show's blog index.

    Parameters
    ----------
    posts : list[dict]
        Metadata dicts for THIS PAGE only, newest first.
    show_config : dict
        Show entry from NETWORK_SHOWS.
    template_env :
        Jinja2 Environment.
    page, total_pages :
        Which page this is and how many there are. The defaults render a
        single unpaginated page, byte-identical to the previous behaviour.
    interview_cards :
        ``{episode_num: card}`` from ``engine.interviews.interview_episode_cards``
        for an interview show, so each card can lead with the guest. Empty
        or ``None`` renders the news-show card exactly as before.
    archive_picks :
        Older posts the index policy keeps in search (``earned``), as
        metadata dicts, linked by title under page 1's cards. Without this
        list some of them were linked only from pages Google is told to drop.
    """
    from generate_html import _build_all_shows_list, _path_prefix

    show_slug = show_config["slug"]
    blog_url = f"https://nerranetwork.com/blog/{show_slug}/index.html"
    path_key = f"blog/{show_slug}/index.html"

    template = template_env.get_template("blog_index.html.j2")

    context = {
        "path_prefix": _path_prefix(path_key),
        "page_title": f"{show_config['name']} Blog",
        "meta_description": _blog_index_description(show_config),
        "meta_keywords": show_config.get("meta_keywords", ""),
        "theme_color": show_config.get("theme_color", ""),
        "og_image": f"https://nerranetwork.com/{show_config.get('podcast_image', '')}",
        "canonical_url": blog_url,
        "show_color": show_config["brand_color"],
        "show_color_dark": show_config.get("brand_color_dark", show_config["brand_color"]),
        "all_shows": _build_all_shows_list(),
        # Blog index specific
        "show_name": show_config["name"],
        "show_slug": show_slug,
        "podcast_image": show_config.get("podcast_image", ""),
        "tagline": show_config.get("tagline", ""),
        "description": show_config.get("description", ""),
        "posts": posts,
        # Dec 8 2026: the posts this page lists, as the page's ItemList
        # (base.html.j2 block page_schema, engine/page_schema.py).
        "schema_items": [
            (p.get("title") or f"{show_config['name']} episode {p.get('episode_num')}",
             f"blog/{show_slug}/ep{int(p['episode_num']):03d}.html")
            for p in posts if p.get("episode_num") is not None
        ],
        "interview_cards": interview_cards or {},
        "archive_picks": (archive_picks or []) if page == 1 else [],
        "blog_rss_url": f"https://nerranetwork.com/blog_{show_slug}.rss",
        # Soft Personal interest band (registry soft_personal_cta). SpaceX
        # Daily blog was join-only; tips/reminder path never implies a charge.
        "soft_personal_cta": bool(show_config.get("soft_personal_cta")),
        # Pagination. total_pages == 1 renders no pager at all, so a show
        # with one page is unchanged.
        "page": page,
        "total_pages": total_pages,
        "prev_page_url": (Path(blog_index_page_path(show_slug, page - 1)).name
                          if page > 1 else ""),
        "next_page_url": (Path(blog_index_page_path(show_slug, page + 1)).name
                          if page < total_pages else ""),
        "page_urls": [Path(blog_index_page_path(show_slug, n)).name
                      for n in range(1, total_pages + 1)],
    }

    # Page 2 onward is its own canonical URL. Pointing them all at page 1
    # would tell a crawler the deep archive does not exist, which is the
    # opposite of why the pages are here.
    if page > 1:
        context["canonical_url"] = (
            f"https://nerranetwork.com/{blog_index_page_path(show_slug, page)}")
        context["page_title"] = (
            f"{show_config['name']} Blog — page {page}")
        # Dec 22 2026: page 2 carried page 1's description on every show.
        context["meta_description"] = (
            f"Page {page} of {total_pages}. {context['meta_description']}")

    return template.render(**context)


# How many posts the network blog hub renders inline (ten pages at the
# template's 24-per-page). Per-show indexes remain complete; the hub
# links them from its archive rail. See generate_network_blog_index_html.
NETWORK_BLOG_INDEX_MAX_POSTS = 240


def generate_network_blog_index_html(
    posts: list[dict],
    show_configs: dict,
    template_env,
) -> str:
    """Generate the network-wide blog index page aggregating all shows.

    Parameters
    ----------
    posts : list[dict]
        All posts across all shows, each with ``show_slug`` set.
        Will be sorted by date (newest first).
    show_configs : dict
        The full NETWORK_SHOWS dict.
    template_env :
        Jinja2 Environment.
    """
    from datetime import date as _date, datetime as _datetime
    from generate_html import _build_all_shows_list, _path_prefix

    # Sort by date_obj descending; normalize to date for consistent comparison
    def _sort_key(p):
        d = p.get("date_obj")
        if isinstance(d, _datetime):
            return d.date()
        if isinstance(d, _date):
            return d
        return _date.min

    sorted_posts = sorted(posts, key=_sort_key, reverse=True)

    # Enrich posts with show metadata for template rendering
    for post in sorted_posts:
        slug = post.get("show_slug", "")
        cfg = show_configs.get(slug, {})
        post["show_name"] = cfg.get("name", slug)
        post["show_color"] = cfg.get("brand_color", "#6B47FF")

    # Build show filter list (only shows that have posts)
    slugs_with_posts = {p.get("show_slug") for p in sorted_posts}
    shows_for_filter = [
        {"slug": cfg["slug"], "name": cfg["name"], "color": cfg["brand_color"]}
        for cfg in show_configs.values()
        if cfg["slug"] in slugs_with_posts
    ]
    shows_for_filter.sort(key=lambda s: s["name"])

    # Sep 2026 website review: the hub rendered EVERY post ever (1,674
    # cards, 1.7 MB of HTML) and hid all but 24 with client-side
    # pagination — every visitor paid the full download for a page of
    # 24 cards, and it grows by ~13 posts a day. The hub now renders the
    # most recent ``NETWORK_BLOG_INDEX_MAX_POSTS`` inline (still ten
    # pages at 24/page) and an archive rail that links each show's own
    # index — which stays complete — with its post count and latest date.
    total_posts = len(sorted_posts)
    recent_posts = sorted_posts[:NETWORK_BLOG_INDEX_MAX_POSTS]
    archive = []
    for cfg in show_configs.values():
        show_posts = [p for p in sorted_posts if p.get("show_slug") == cfg["slug"]]
        if not show_posts:
            continue
        archive.append({
            "slug": cfg["slug"],
            "name": cfg["name"],
            "color": cfg.get("brand_color", "#6B47FF"),
            "count": len(show_posts),
            "latest_date": show_posts[0].get("date", ""),
            "podcast_image": cfg.get("podcast_image", ""),
        })
    archive.sort(key=lambda s: s["count"], reverse=True)

    path_key = "blog/index.html"

    template = template_env.get_template("network_blog_index.html.j2")

    context = {
        "path_prefix": _path_prefix(path_key),
        "page_title": "Nerra Network Blog",
        "meta_description": "The latest articles from all Nerra Network podcast shows.",
        "meta_keywords": "podcast, blog, news, AI, technology, finance",
        "theme_color": "",
        # PNG, not the SVG mark: Facebook/LinkedIn/X/Slack all reject SVG
        # for og:image, so every share of the hub rendered imageless.
        "og_image": "https://nerranetwork.com/assets/og-preview.png",
        "canonical_url": "https://nerranetwork.com/blog/index.html",
        "show_color": "",
        "show_color_dark": "",
        "all_shows": _build_all_shows_list(),
        # Network blog specific
        "posts": recent_posts,
        "total_posts": total_posts,
        "archive": archive,
        "shows": shows_for_filter,
        "blog_rss_url": "https://nerranetwork.com/blog.rss",
    }

    return template.render(**context)


# ---------------------------------------------------------------------------
# Blog RSS regeneration
# ---------------------------------------------------------------------------

# Slug → digest subdirectory (only ``tesla`` differs from its slug).
_DIGEST_DIRS = {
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


def blog_rss_item_title(meta: dict, show_name: str) -> str:
    """Title for blog RSS items — prefer hook over generic show-name headings."""
    title = (meta.get("title") or "").strip()
    hook = (meta.get("hook") or "").strip()
    if hook and (not title or title == show_name.strip()):
        return _clip_words(hook, 120)
    return title or hook or show_name


def collect_blog_posts_from_digests(
    show_slug: str,
    show_name: str,
    digest_dir: Path,
    *,
    max_files: int = 200,
) -> list[dict]:
    """Build blog-RSS post dicts from committed episode markdown files."""
    if not digest_dir.is_dir():
        return []

    md_files = sorted(digest_dir.glob("*.md"), reverse=True)[:max_files]
    posts: list[dict] = []
    for md_file in md_files:
        try:
            md_text = md_file.read_text(encoding="utf-8")
            meta = extract_blog_metadata(
                md_text, show_slug, md_file.name, file_path=md_file,
            )
            meta["show_slug"] = show_slug
            meta["title"] = blog_rss_item_title(meta, show_name)
            posts.append(meta)
        except Exception as exc:
            logger.warning("Skipping %s for blog RSS: %s", md_file.name, exc)
    return posts


def regenerate_show_blog_rss(
    show_slug: str,
    show_name: str,
    project_root: Path,
    *,
    channel_image: str = "",
) -> Path | None:
    """Regenerate ``blog_{slug}.rss`` from digest markdown on disk."""
    from engine.publisher import update_blog_rss

    digest_dir = project_root / "digests" / _DIGEST_DIRS.get(show_slug, show_slug)
    posts = collect_blog_posts_from_digests(show_slug, show_name, digest_dir)
    if not posts:
        logger.warning("No blog posts found for %s — skipping blog RSS", show_slug)
        return None

    rss_path = project_root / f"blog_{show_slug}.rss"
    update_blog_rss(
        rss_path,
        posts,
        channel_title=f"{show_name} Blog",
        channel_link=f"https://nerranetwork.com/blog/{show_slug}/",
        channel_description=f"Blog posts from {show_name} podcast episodes.",
        channel_image=channel_image,
        base_url="https://nerranetwork.com",
        show_slug=show_slug,
    )
    return rss_path


def regenerate_network_blog_rss(
    project_root: Path,
    network_shows: dict,
) -> Path | None:
    """Regenerate aggregated ``blog.rss`` across all shows."""
    from engine.publisher import update_blog_rss

    all_posts: list[dict] = []
    for slug, cfg in network_shows.items():
        show_name = cfg.get("name", slug)
        digest_dir = project_root / "digests" / _DIGEST_DIRS.get(slug, slug)
        for meta in collect_blog_posts_from_digests(slug, show_name, digest_dir):
            all_posts.append(meta)

    if not all_posts:
        logger.warning("No posts for network blog RSS")
        return None

    rss_path = project_root / "blog.rss"
    update_blog_rss(
        rss_path,
        all_posts,
        channel_title="Nerra Network — Blog",
        channel_link="https://nerranetwork.com/blog/",
        channel_description="Blog posts from all Nerra Network podcast shows.",
        channel_image="assets/nerra-logo-icon.svg",
        base_url="https://nerranetwork.com",
        sort_by_date=True,
    )
    return rss_path


def regenerate_blog_rss_for_show_slug(
    show_slug: str,
    project_root: Path,
) -> Path | None:
    """Regenerate per-show (+ network) blog RSS using ``NETWORK_SHOWS`` metadata."""
    try:
        from generate_html import NETWORK_SHOWS
    except ImportError:
        logger.warning("generate_html not importable — cannot regenerate blog RSS")
        return None

    if show_slug not in NETWORK_SHOWS:
        return None

    cfg = NETWORK_SHOWS[show_slug]
    per_show = regenerate_show_blog_rss(
        show_slug,
        cfg["name"],
        project_root,
        channel_image=cfg.get("podcast_image", ""),
    )
    regenerate_network_blog_rss(project_root, NETWORK_SHOWS)
    return per_show
