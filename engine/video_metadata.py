"""Build YouTube title / description / tag payloads from existing show data.

Mirrors the role :func:`run_show._build_teaser` plays for X — same data
sources (digest, hook, episode number, chapters), different output. Pure
functions so the unit tests don't need a network or a populated repo.

YouTube enforces three hard limits we respect:

  - Title: 100 characters (we truncate with an ellipsis).
  - Description: 5000 characters (we trim trailing chunks if needed).
  - Combined tag length: 500 characters when joined with commas (we
    drop tags from the tail until we fit).
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Repo root — two levels up from engine/
_REPO_ROOT = Path(__file__).resolve().parent.parent


YOUTUBE_TITLE_MAX = 100
YOUTUBE_DESC_MAX = 5000
YOUTUBE_TAG_TOTAL_MAX = 500


# ---------------------------------------------------------------------------
# Markdown stripping (matches the spirit of publisher.format_digest_for_x)
# ---------------------------------------------------------------------------

def _strip_markdown(text: str) -> str:
    """Strip the markdown that shows up in our digests.

    Keeps URLs as bare text, removes header markers, bold/italic, and
    inline code fences. Also drops leading blockquote markers and
    strips raw ``<`` / ``>`` characters because YouTube's ``videos.insert``
    API rejects descriptions that contain either character (HTTP 400
    ``invalidDescription``). This was hitting every long-form upload
    in May 2026 because the daily digest opens with a
    ``> **Hook**`` blockquote — bold strip left a literal ``>`` at
    the start of the description, killing the YouTube upload while
    the Shorts upload (which uses a separate metadata path) still
    succeeded.
    """
    if not text:
        return ""
    # Defense-in-depth: scrub Grok TTS speech tags before any YouTube
    # surface (title, description, chapter labels) sees the text. The
    # podcast script intentionally carries ``[breath]`` / ``<emphasis>``
    # / etc. for the TTS path; readers should never see them.
    from engine.utils import strip_speech_tags
    text = strip_speech_tags(text)
    # Strip code fences first so their contents aren't mis-parsed.
    text = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    # Headers
    text = re.sub(r"^#+\s+", "", text, flags=re.MULTILINE)
    # Blockquote markers at line start — these are the chief source of
    # stray ``>`` characters in our descriptions (every digest opens
    # with ``> **Hook**``).
    text = re.sub(r"^[ \t]*>[ \t]*", "", text, flags=re.MULTILINE)
    # Bold + italic
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"\1", text)
    text = re.sub(r"__(.*?)__", r"\1", text)
    # Inline code
    text = re.sub(r"`([^`]+)`", r"\1", text)
    # Markdown links → keep the LABEL only, drop the URL.
    #
    # Operator caught (Tesla Ep459-465 long-form, May 2-5 2026)
    # YouTube rejecting every Tesla long-form upload with
    # ``invalidDescription``. Tesla digests embed Google News redirect
    # URLs of the form
    # ``https://news.google.com/rss/articles/CBMimgFBVV95cUx...?oc=5``
    # — 200+ char base64-encoded paths. Five such URLs in the body
    # paragraphs trips YouTube's "looks-like-spam" classifier on
    # ``body.snippet.description``. Shorts uploads (which use a
    # separate metadata path with no body content) were unaffected.
    #
    # The chapters block + subscribe link + audio URL still ship
    # clean URLs to listeners; readers don't lose navigation. The
    # source citations remain in the digest .md / blog post / RSS,
    # which is where readers actually click them.
    text = re.sub(r"\[([^\]]+)\]\(https?://[^\)]+\)", r"\1", text)
    # Belt-and-braces: strip any bare URL longer than 80 chars that
    # survived (e.g. a non-markdown raw URL pasted into the digest).
    text = re.sub(r"https?://[^\s)]{80,}", "", text)
    # Final defense-in-depth: drop any remaining ``<`` / ``>`` so
    # YouTube doesn't 400 on stray angle-bracket content (math like
    # ``<2030``, escaped speech tags that survived earlier passes,
    # decorative arrows, etc.).
    text = text.replace("<", "").replace(">", "")
    return text


def _truncate(text: str, max_len: int) -> str:
    """Trim *text* to ``max_len`` characters, never cutting a word in half.

    Was ``text[: max_len - 3] + "..."``, which produced YouTube titles
    ending mid-word. Delegates to engine.titles so the video path, the
    podcast feed and the website all clip by the same rule — see that
    module for why this is centralised.
    """
    from engine.titles import clip_words
    return clip_words(text, max_len)


def _build_seo_title(hook: str, show_name: str, *, suffix: str = "") -> str:
    """Build a search-optimised YouTube title that FRONT-LOADS the hook.

    YouTube weights the first words of a title most heavily for search and
    viewers scan the start, so the keyword-rich episode hook leads — not the
    show name + "Ep N" (which wasted the most valuable real estate and isn't
    searched). Shape: ``"<hook> | <show>[ <suffix>]"``, trimmed to fit
    ``YOUTUBE_TITLE_MAX``. If the hook alone is too long the hook wins (keywords
    matter most) and the show-name tail is dropped; a ``suffix`` like
    ``#Shorts`` (the Shorts classifier hint) is preserved when possible.
    """
    hook = (hook or "").strip().rstrip(".")
    show = (show_name or "").strip()
    suffix = (suffix or "").strip()
    if not hook:
        base = f"{show} {suffix}".strip()
        return _truncate(base, YOUTUBE_TITLE_MAX)
    tail = f" | {show}" if show else ""
    if suffix:
        tail = f"{tail} {suffix}" if tail else f" {suffix}"
    if len(hook) + len(tail) <= YOUTUBE_TITLE_MAX:
        return (hook + tail).strip()
    # Hook + show won't both fit. Drop the show name before the suffix:
    # "#Shorts" is a classifier hint YouTube reads, so losing it can cost
    # the video its Shorts placement, whereas the show name is already on
    # the channel. Previously the suffix was kept only when the untrimmed
    # hook happened to leave room — a long hook silently dropped #Shorts.
    # Now the suffix is reserved first and the hook clips around it.
    if suffix:
        return f"{_truncate(hook, YOUTUBE_TITLE_MAX - len(suffix) - 1)} {suffix}"
    return _truncate(hook, YOUTUBE_TITLE_MAX)


# ---------------------------------------------------------------------------
# Chapter formatting
# ---------------------------------------------------------------------------

def _format_chapter_timestamp(seconds: float) -> str:
    """``H:MM:SS`` for hour-long content, ``MM:SS`` otherwise.

    YouTube requires the **first** chapter to start at ``0:00`` for the
    description-driven chapter feature to activate.
    """
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _read_chapters(chapters_path: Optional[Path]) -> List[Dict]:
    """Load a ``chapters_ep*.json`` file. Returns an empty list on error."""
    if not chapters_path or not chapters_path.exists():
        return []
    try:
        data = json.loads(chapters_path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Could not read chapters file %s: %s", chapters_path, exc)
        return []
    chapters = data.get("chapters") if isinstance(data, dict) else data
    if not isinstance(chapters, list):
        return []
    return chapters


# YouTube requires a chapter block to start at 0:00 and each chapter to
# run >= 10 s or it silently ignores the whole block. Every committed
# chapters_ep*.json starts AFTER the music intro (0 of 1,333 files began
# at 0:00 when measured 2026-08-12), so the old "return '' unless the
# first stamp is 0:00" guard discarded every chapter block the network
# ever generated — the description slot existed, the formatter existed,
# and no episode ever shipped seek-bar chapters. Synthesize the missing
# intro line instead of giving up.
_MIN_FIRST_CHAPTER_S = 10.0
_INTRO_LABELS = {"en": "Intro", "ru": "Вступление", "fr": "Intro"}


def _drop_leading_hook(body: str, hook: str) -> str:
    """*body* without an opening paragraph that repeats *hook*."""
    hook_norm = " ".join(_strip_markdown(hook or "").split()).strip(" .")
    if not hook_norm or not body:
        return body
    paragraphs = body.strip().split("\n\n")
    first = " ".join(paragraphs[0].split()).strip(" .")
    if first.lower() == hook_norm.lower():
        return "\n\n".join(paragraphs[1:]).strip()
    return body


def _format_chapter_block(chapters: List[Dict], *, language: str = "en") -> str:
    """Render chapters as the YouTube-compatible ``0:00 Title`` block.

    The list is :func:`_chapter_lines`'. Returns an empty string only when
    fewer than 2 real chapters render.
    """
    return _render_chapter_lines(_chapter_lines(chapters, language=language))


def _render_chapter_lines(lines: List[tuple]) -> str:
    """``0:00 Title`` lines, or ``""`` for a list that does not open at 0:00."""
    rendered = [f"{_format_chapter_timestamp(s)} {t}" for s, t in lines]
    if not rendered or not rendered[0].startswith("0:00"):
        return ""
    return "\n".join(rendered)


def _chapter_lines(chapters: List[Dict], *, language: str = "en") -> List[tuple]:
    """``[(start_seconds, title), …]`` as YouTube accepts them, or ``[]``.

    A chapter list that starts after 0:00 (the network's normal shape —
    chapter 1 begins after the music intro) gets a synthetic ``0:00
    Intro`` line prepended; when chapter 1 starts inside the first 10 s
    it is clamped to 0:00 instead, because a sub-10 s opening chapter
    makes YouTube ignore the whole block.
    """
    if not chapters or len(chapters) < 2:
        return []

    parsed: List[tuple] = []
    for ch in chapters:
        if not isinstance(ch, dict):
            continue
        title = (ch.get("title") or "").strip()
        start = ch.get("startTime", ch.get("start_time", ch.get("start")))
        if start is None or not title:
            continue
        try:
            start_f = float(start)
        except (TypeError, ValueError):
            continue
        parsed.append((start_f, title))

    if len(parsed) < 2:
        return []
    parsed.sort(key=lambda pair: pair[0])

    first_start = parsed[0][0]
    if 0 < first_start < _MIN_FIRST_CHAPTER_S:
        # Chapter 1 begins almost immediately — clamp it to 0:00 rather
        # than shipping a sub-10 s Intro chapter YouTube would reject.
        parsed[0] = (0.0, parsed[0][1])
    elif first_start >= _MIN_FIRST_CHAPTER_S:
        label = _INTRO_LABELS.get((language or "en").lower()[:2], "Intro")
        parsed.insert(0, (0.0, label))

    parsed = _merge_short_chapters(parsed)
    return parsed if len(parsed) >= 2 else []


def _merge_short_chapters(parsed: List[tuple]) -> List[tuple]:
    """Drop every chapter that would run under ``_MIN_FIRST_CHAPTER_S``.

    YouTube's rule is not only about the opening chapter: ANY chapter
    shorter than 10 seconds makes the player ignore the whole block, and
    the first-chapter clamp above never looked past it. Measured Oct 24
    2026: 141 of the last 400 committed chapter files carried a later
    sub-10 s gap — Tesla's "Tomorrow Teaser" sits 7-9 s before "Closing"
    on every episode, and "Introduction" at 10 s is followed by "Top
    Stories" at 19 s — so 59% of long-forms since Oct 10 shipped a
    chapter list the seek bar never showed.

    The chapter whose span is too short is the EARLIER one of the pair
    (its span ends where the next begins), so it is the one dropped and
    the chapter before it runs on. The 0:00 anchor is the exception: it
    must stay at 0:00, so a chapter inside its first 10 s is dropped
    instead. Titles are never rewritten.
    """
    kept: List[tuple] = []
    for start, title in parsed:
        if kept and start - kept[-1][0] < _MIN_FIRST_CHAPTER_S:
            if kept[-1][0] == 0.0:
                continue
            kept[-1] = (start, title)
            continue
        kept.append((start, title))
    return kept


# ---------------------------------------------------------------------------
# Tag handling
# ---------------------------------------------------------------------------

def _episode_date(today_str: str):
    """The episode's own date, parsed from the date string it was built with.

    ``run_show`` formats it as ``"%B %d, %Y"``. The surface rotation has to
    key off THIS date rather than ``date.today()``: the spoken outro picks its
    surface at generation time, and a render that finishes after midnight —
    or a re-render of an older episode — would otherwise advertise a
    different surface in the description than the one the audio names.

    An unparseable or empty string falls back to today, which is the old
    behaviour and is never worse than it.
    """
    import datetime as _dt

    for fmt in ("%B %d, %Y", "%Y-%m-%d", "%b %d, %Y"):
        try:
            return _dt.datetime.strptime((today_str or "").strip(), fmt).date()
        except ValueError:
            continue
    return _dt.date.today()


def _load_description_body_from_template(
    config: Any,
    *,
    episode_num: int,
    today_str: str,
    hook: str,
) -> str:
    """Optional YouTube-specific description intro from a prompt file."""
    yt = getattr(config, "youtube", None)
    rel = (getattr(yt, "description_prompt_file", None) or "").strip()
    if not rel:
        return ""
    path = Path(rel)
    if not path.is_file():
        path = _REPO_ROOT / rel
    if not path.exists():
        logger.warning("youtube.description_prompt_file missing: %s", path)
        return ""
    template = path.read_text(encoding="utf-8").strip()
    rss_title = (
        getattr(config.publishing, "rss_title", "")
        or getattr(config, "name", "")
    )
    try:
        body = template.format(
            hook=(hook or "").strip(),
            episode_num=episode_num,
            today_str=today_str,
            show_name=rss_title,
            rss_link=getattr(config.publishing, "rss_link", "") or "",
        )
    except KeyError as exc:
        logger.warning("description template format error: %s", exc)
        return ""
    return _strip_markdown(body)


def _quoted_tag_cost(tags: List[str]) -> int:
    """YouTube's real accounting: a tag containing a space is stored
    quoted (+2 chars), and the commas between tags count too. A naive
    ``len(",".join(tags))`` under-counts space-y tag sets and ships a
    400 invalidTags on the whole upload."""
    if not tags:
        return 0
    per = [len(t) + (2 if " " in t else 0) for t in tags]
    return sum(per) + (len(tags) - 1)



#: Oct 1 2026: the one network-wide ``synthetic_disclosure`` says the show
#: "is curated by Patrick" — false on every Mira show (the six desks,
#: Vancouver, Collingwood, Nerra Daily), where the HOST is the AI. The RSS
#: path already branches on ``host_kind``; the YouTube description does too.
_AI_HOST_DISCLOSURE = (
    "AI Disclosure: {host} is an AI host. This episode's narration is "
    "AI-generated voice (xAI Grok TTS) and its editorial selection, "
    "summaries and analysis are written from primary sources by the Nerra "
    "Network, with Patrick Novak as editor. Learn more: "
    "https://nerranetwork.com/ai-disclosure"
)


def video_disclosure_for(config) -> str:
    """The AI disclosure line for a video description: the show's own
    ``youtube.synthetic_disclosure`` when it names no human curator, or the
    AI-host form when ``host_kind`` is ``ai`` and the configured text still
    says "curated by Patrick"."""
    text = (getattr(getattr(config, "youtube", None), "synthetic_disclosure", "") or "").strip()
    publishing = getattr(config, "publishing", None)
    host_kind = str(getattr(publishing, "host_kind", "") or getattr(config, "host_kind", "") or "").lower()
    if host_kind == "ai" and "curated by patrick" in text.lower():
        host = (getattr(getattr(config, "publishing", None), "host_name", "") or "Mira").strip() or "Mira"
        return _AI_HOST_DISCLOSURE.format(host=host)
    return text


#: YouTube channel handles by dub channel; the subscribe-confirm link form.
CHANNEL_HANDLES = {"en": "@NerraNetwork", "ru": "@NerraRU", "fr": "@NerraFR"}


def channel_subscribe_url(channel: str = "en") -> str:
    handle = CHANNEL_HANDLES.get((channel or "en").lower(), CHANNEL_HANDLES["en"])
    return f"https://www.youtube.com/{handle}?sub_confirmation=1"

def email_signup_line(config, episode_num: int, *, channel: str = "en",
                      kind: str = "long",
                      placement: str = "description",
                      typed: bool = False) -> str:
    """The Nerra Daily email ask for one video surface, or ``""``.

    Dec 1 2026: ~89,000 YouTube views a month and no description, Short or
    comment had ever asked a viewer for the email; the only ask was in the
    podcast notes. The words are ``engine.brand.NERRA_DAILY_SIGNUP_LINE``
    and the link ``engine.funnel.nerra_daily_signup_link``, credited to
    this episode's *kind* (``long`` / ``short`` / comment placement) so
    ``api/funnel.json`` can say which surface earned a signup.

    English channel and shows on the one network email only
    (``newsletter.delivery: nerra_daily``): the dub channels' viewers read
    Russian or French and Nerra Daily is English; the Russian shows send
    their own email. Never raises.

    ``typed=True`` (Dec 8 2026) is for a Short: YouTube does not make links
    in a Short's description or comments tappable (since Aug 2023), so the
    tagged URL there was dead text nobody would copy. A Short gives the
    short address a viewer can type, the one the shows already say on air
    (a typed extensionless address is counted as ``spoken:/nerra-daily``),
    and points at the channel page's own link, the one tappable link a
    Shorts viewer has (``engine.funnel.channel_profile_signup_link``).
    """
    try:
        if (channel or "en").lower() != "en":
            return ""
        newsletter = getattr(config, "newsletter", None)
        if str(getattr(newsletter, "delivery", "") or "").lower() != "nerra_daily":
            return ""
        from engine.brand import NERRA_DAILY_SIGNUP_LINE
        from engine.funnel import NERRA_DAILY_TYPED_ADDRESS, nerra_daily_signup_link
        if typed:
            return (f"📬 {NERRA_DAILY_SIGNUP_LINE}: {NERRA_DAILY_TYPED_ADDRESS} "
                    "(the tappable link is on our channel page)")
        url = nerra_daily_signup_link(
            getattr(config, "slug", "") or "", episode_num, channel="en",
            kind=kind, placement=placement,
        )
        if not url:
            return ""
        return f"📬 {NERRA_DAILY_SIGNUP_LINE}: {url}"
    except Exception:  # noqa: BLE001 — an ask must never block an upload
        return ""


def build_tags(
    extra: List[str],
    keywords: List[str],
    *,
    network_tags: List[str],
    max_tags: int = 30,
) -> List[str]:
    """Build a deduped tag list inside YouTube's 500-char cap.

    Public since Aug 2026 so the RU/FR dub upload paths can stop passing
    raw ``config.keywords`` with no length guard (modern_investing's dub
    tag set measured 40 chars from a 400 on every upload).
    """
    seen = set()
    ordered: List[str] = []
    for tag in list(extra) + list(network_tags) + list(keywords):
        if not tag:
            continue
        clean = str(tag).strip().lower()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        ordered.append(clean)
        if len(ordered) >= max_tags:
            break

    # Trim from the tail while the QUOTED cost exceeds the cap.
    while ordered and _quoted_tag_cost(ordered) > YOUTUBE_TAG_TOTAL_MAX:
        ordered.pop()
    return ordered


# Backwards-compatible alias for in-module callers.
_build_tags = build_tags


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def _live_search_terms(config) -> List[str]:
    """Live YouTube search queries matched to this show (best-effort).

    Written by scripts/update_youtube_performance.py into the show's
    youtube_performance.json from the Analytics search-terms report —
    the literal queries already reaching the channel (EN measured 15%
    of views from search, 2026-08-17). Prepending them as upload tags
    aims the videos at demand that provably exists. [] on any failure.
    """
    try:
        out_dir = Path(getattr(config.episode, "output_dir", "") or "")
        path = (_REPO_ROOT / out_dir / "youtube_performance.json"
                if not out_dir.is_absolute()
                else out_dir / "youtube_performance.json")
        data = json.loads(path.read_text(encoding="utf-8"))
        terms = [str(t).strip() for t in (data.get("search_terms") or [])]
        return [t for t in terms if 3 <= len(t) <= 60][:6]
    except Exception:  # noqa: BLE001 — tags must never block an upload
        return []


def build_pinned_comment_text(
    config, *, hook: str = "", episode_num: int = 0, today_str: str = "",
    rss_link: str = "", audio_url: str = "",
) -> str:
    """Render the show's pinned-comment template, or "" when unset.

    July 18 2026: extracted from the long-form description builder so the
    same text can ALSO be posted as a real channel comment via
    ``engine.youtube.post_video_comment`` (the API cannot pin it — the
    operator pins manually — but the channel's own comment surfaces near
    the top). One template, two surfaces.
    """
    pinned = (getattr(config.youtube, "pinned_comment_template", None) or "").strip()
    if not pinned:
        return ""
    # Oct 18 2026: the network template names {show_name}, which this call
    # never supplied, and a KeyError returned the RAW template — every
    # long-form comment and description since July 18 carried literal
    # "{show_page_url}" / "{show_name}". Every field is supplied now, and an
    # unknown one renders empty instead of shipping the template.
    page = rss_link or "https://nerranetwork.com"
    try:
        from engine import funnel as _funnel
        page = _funnel.episode_link(
            page, getattr(config, "slug", ""), episode_num,
            channel="en", kind="long", placement=_funnel.PLACEMENT_COMMENT,
        ) or page
    except Exception:  # noqa: BLE001 — a tag must never cost the comment
        pass
    values = _PinnedFields(
        hook=(hook or "").strip(),
        episode_num=episode_num,
        today_str=today_str,
        show_page_url=page,
        full_episode_url=audio_url or "",
        show_name=getattr(config, "name", "") or "",
    )
    try:
        pinned = pinned.format_map(values)
    except (ValueError, IndexError):
        logger.warning("pinned_comment_template is malformed; comment skipped")
        return ""
    # Dec 1 2026: the channel's own comment asks for the email too. Added in
    # code, not in the template, so it carries the right link or nothing.
    # Dec 8 2026: first, not last. A pinned comment shows its first lines
    # and folds the rest behind "Read more"; at the bottom the ask was the
    # line nobody unfolded to.
    email = email_signup_line(config, episode_num, channel="en", kind="long",
                              placement="comment")
    if email and "nerra-daily.html" not in pinned:
        pinned = email + "\n\n" + pinned.strip()
    return pinned.strip()


class _PinnedFields(dict):
    """format_map values: a field the template names and the caller lacks
    renders as "" (logged once per name), never as the raw ``{field}``."""

    def __missing__(self, key):
        logger.warning("pinned_comment_template field {%s} has no value", key)
        return ""


def build_long_form_metadata(
    config,
    *,
    episode_num: int,
    today_str: str,
    hook: str,
    digest_text: str,
    audio_url: str,
    chapters_path: Optional[Path] = None,
    photo_attribution: Optional[List[str]] = None,
    footage_attribution: Optional[List[str]] = None,
    real_photos: str = "",
    optimized_title: Optional[str] = None,
    channel: str = "en",
) -> Dict:
    """Assemble the YouTube metadata payload for a long-form upload.

    Parameters
    ----------
    optimized_title:
        Optional LLM-generated, click-optimized title (from
        ``engine.youtube_titles``). When provided it is used verbatim (capped
        to the YouTube limit) instead of the hook-derived SEO title; the
        hook-based path remains the fallback when it's empty.
    photo_attribution:
        Optional list of one-line photographer credits (e.g. from the
        Pexels slideshow). When non-empty, a "Photos:" block is
        appended to the description above the AI disclosure footer.
    footage_attribution:
        Optional list of one-line b-roll credits (from
        ``engine.gallery_library.broll_attributions_for``). NOT
        cosmetic when present: CC BY-licensed footage (SpaceX YouTube
        back-catalog) legally requires the credit wherever the video
        ships, so this block must survive any description refactor.
    real_photos:
        The credits of the real photographs the video shows
        (``engine.real_photos.Shown.description``), reserved like the
        footage's: some are CC BY.

    Returns
    -------
    dict
        ``{"title": str, "description": str, "tags": List[str],
        "category_id": int, "default_language": str}``
    """
    rss_title = (
        getattr(config.publishing, "rss_title", "")
        or getattr(config, "name", "")
    )
    # Prefer the LLM-optimized title (click-tuned, separate from the spoken
    # hook). Fall back to the front-loaded keyword-rich hook, then to the
    # generic show + episode + date title.
    if optimized_title and optimized_title.strip():
        title = _truncate(optimized_title.strip(), YOUTUBE_TITLE_MAX)
    elif hook:
        title = _build_seo_title(hook, rss_title)
    else:
        title = _truncate(f"{rss_title} — Ep {episode_num} — {today_str}".strip(),
                          YOUTUBE_TITLE_MAX)

    base_url = getattr(config.publishing, "base_url",
                       "https://nerranetwork.com").rstrip("/")
    rss_link = getattr(config.publishing, "rss_link", "") or base_url
    # Funnel-tagged destination. ``engine.funnel`` owns the campaign
    # taxonomy for the whole network — the previous hand-rolled
    # ``utm_campaign=ep{n}`` carried no show slug, so every show's
    # episode 42 collapsed into one unattributable GA4 row.
    from engine import funnel as _funnel

    utm_link = _funnel.episode_link(
        _funnel.destination_for(config, channel=channel) or rss_link,
        getattr(config, "slug", ""), episode_num,
        channel=channel, kind="long",
        placement=_funnel.PLACEMENT_DESCRIPTION,
    ) or rss_link

    template_body = _load_description_body_from_template(
        config,
        episode_num=episode_num,
        today_str=today_str,
        hook=hook,
    )
    if template_body:
        body = template_body
        # Oct 24 2026: the template opened on ``{hook}`` and the pieces
        # list below opens on the hook too, so every long-form description
        # since July began with the same sentence twice. A body that starts
        # with the hook loses it here, whatever template a show points at.
        body = _drop_leading_hook(body, hook)
    else:
        body_source = _strip_markdown(digest_text or "")
        paragraphs = [p.strip() for p in body_source.split("\n\n") if p.strip()]
        body = "\n\n".join(paragraphs[:4]).strip()

    chapters_block = _format_chapter_block(
        _read_chapters(chapters_path),
        language=getattr(config.youtube, "default_language", "en") or "en",
    )

    # Order matters: YouTube only shows the first ~150 chars above the
    # "Show more" fold on mobile, so the subscribe link goes right
    # after the hook so it's always visible. Body/chapters/credits
    # follow.
    show_label = rss_title or getattr(config, "name", "this show")
    # Oct 1 2026: the description's only "subscribe" pointed at the
    # website; nothing asked for the channel subscribe YouTube ranks on.
    # The ``?sub_confirmation=1`` link opens the confirm dialog directly.
    # Oct 24 2026: this line is now the SECOND line of the description,
    # directly under the hook — the one place a phone shows without "Show
    # more" — and the website line that carried the same ``utm_link``
    # twice (🎧 "Subscribe … on the Nerra Network" and 🌐 "Show page") is
    # one line now: the show page, labelled for what it is.
    subscribe_line = (
        f"🔔 Subscribe to {show_label} on YouTube: "
        f"{channel_subscribe_url(channel)}"
    )
    # Show-page line at the top of the description. This USED to carry
    # the bare canonical URL (readability rationale in git history) with
    # only the subscribe line tagged — but the Aug 15 2026 funnel audit
    # found 100% of GA4 site sessions unattributed (58 youtube.com
    # referrals, 0 with a campaign): the above-the-fold line is the one
    # viewers actually click, and every click on it was invisible.
    # Attribution now outranks URL aesthetics; the canonical bare URL
    # still lives on directories/flyers, not here.
    show_page_line = f"🌐 Show page: {utm_link}"

    # Rotating network-discovery line (gallery / blogs / trackers / …) —
    # metadata-only, no audio. Same date-deterministic surface rotation
    # as the spoken outro and X reply (engine.network_promo).
    #
    # Sep 21 2026 — two bugs, both invisible by construction.
    #
    # (1) This line hand-built ``https://nerranetwork.com/{url}``, UNTAGGED.
    # It passed the network's ban on hand-rolled UTMs only because a bare URL
    # carries no ``utm_campaign`` at all, so ~125k views a month of
    # description clicks were unattributable — the same hole the Sep 21
    # capture pass closed on the signup forms. It now goes through
    # ``engine.funnel.network_link``, which puts the surface id in the
    # campaign's variant slot, so "which plug earns clicks" is answerable.
    #
    # (2) It picked the surface from ``date.today()``, the RENDER date. The
    # spoken outro picks from the GENERATION date (engine/pipeline.py), so a
    # render that slipped past midnight — or any re-render of an older
    # episode — advertised a surface the episode never says out loud. The
    # episode's own date is what both must agree on.
    discovery_line = ""
    try:
        from engine.network_promo import pick_featured_surface
        _slug = getattr(config, "slug", "") or ""
        _surface = pick_featured_surface(_slug, _episode_date(today_str))
        if _surface:
            _surface_url = _funnel.network_link(
                _surface["url"], _slug, episode_num,
                surface=_surface.get("id", ""),
                source=_funnel.channel_source(channel),
                medium=_funnel.MEDIUM_LONG,
                placement=_funnel.PLACEMENT_DESCRIPTION,
            ) or f"https://nerranetwork.com/{_surface['url']}"
            discovery_line = (
                f"✨ {_surface['x_line'].replace('More from the Nerra Network: ', '')} "
                f"— {_surface_url}"
            )
    except Exception:  # noqa: BLE001 — never block a YouTube upload
        discovery_line = ""

    # Hashtags early: YouTube surfaces the first 3 as clickable topic links
    # above the title. July 2026 — moved above the fold (was buried after
    # body/chapters) so discovery tags aren't lost under "Show more".
    _hashtag_line = ""
    try:
        from engine.shorts_hashtags import extract_hashtags, format_hashtag_line
        _extracted = extract_hashtags(
            hook, show_keywords=list(getattr(config, "keywords", []) or []),
            max_hashtags=5,
        )
        _hashtag_line = format_hashtag_line(_extracted, ("#podcast",))
    except Exception:  # noqa: BLE001 — hashtags must never block an upload
        _hashtag_line = ""

    # What the episode is actually ABOUT, directly under the hook.
    # Previously the first thing after the hook was three promotional
    # link lines, so the topics a viewer (or YouTube's indexer) most
    # needs sat below "Show more" behind boilerplate that is identical
    # on every upload. These headlines are the day's stories, already
    # extracted for the slideshow — no new call, no new cost.
    _topics_block = ""
    try:
        from engine.grok_imagine import extract_story_headlines
        _stories = [
            _truncate(_strip_markdown(s), 110)
            for s in extract_story_headlines(digest_text or "", max_count=5)
        ]
        # Drop a headline that merely restates the hook — the hook is
        # the line immediately above it.
        _hook_key = " ".join((hook or "").lower().split())[:60]
        _stories = [
            s for s in _stories
            if s and " ".join(s.lower().split())[:60] != _hook_key
        ]
        if _stories:
            _topics_block = "In this episode:\n" + "\n".join(
                "• " + s for s in _stories[:4]
            )
    except Exception:  # noqa: BLE001 — never block an upload
        _topics_block = ""

    # Dec 1 2026: the free email. Dec 8 2026: moved from fifth (after the
    # subscribe line, hashtags, the topic list and the show page, i.e. below
    # "...more" on every screen) to second, right under the hook, where the
    # collapsed description still shows it. A week at fifth earned no
    # measured click. The head is clipped to fit before the tail, so it is
    # never the line lost.
    _email_line = email_signup_line(config, episode_num, channel=channel,
                                    kind="long", placement="description")
    pieces: List[str] = []
    if hook:
        pieces.append(hook.strip())
    if _email_line:
        pieces.append(_email_line)
    pieces.append(subscribe_line)
    if _hashtag_line:
        pieces.append(_hashtag_line)
    if _topics_block:
        pieces.append(_topics_block)
    pieces.append(show_page_line)
    # The rotation's own Nerra Daily plug would link the same page twice.
    if discovery_line and not (_email_line and "nerra-daily.html" in discovery_line):
        pieces.append(discovery_line)
    if body:
        pieces.append(body)

    # Tail blocks are assembled separately and RESERVED: the footage
    # credit is a license obligation (CC BY requires attribution
    # wherever the video ships) and the AI disclosure is a policy
    # commitment — both used to sit last in one flat list, so a long
    # digest body pushed them past YOUTUBE_DESC_MAX and the tail-side
    # truncation silently deleted them. Now the head (hook → body) is
    # clipped to whatever room the tail leaves, never the reverse.
    tail_pieces: List[str] = []
    if chapters_block:
        tail_pieces.append("Chapters:\n" + chapters_block)
    if audio_url:
        tail_pieces.append(f"Direct audio: {audio_url}")
    if photo_attribution:
        # Nov 3 2026: every description credited "Photos via Pexels:" over
        # two identical Grok lines (run_show appends the Grok credit at two
        # sites; no show has used Pexels since June). Label the block by
        # its source and say each credit once.
        cleaned: List[str] = []
        for line in photo_attribution:
            line = (line or "").strip()
            if line and line not in cleaned:
                cleaned.append(line)
        generated = [c for c in cleaned if "grok" in c.lower()]
        photos = [c for c in cleaned if c not in generated]
        if generated:
            tail_pieces.append("Imagery:\n" + "\n".join(generated))
        if photos:
            tail_pieces.append("Photos via Pexels:\n" + "\n".join(photos))
    if footage_attribution:
        cleaned = [line.strip() for line in footage_attribution
                   if line.strip()]
        if cleaned:
            tail_pieces.append("Footage:\n" + "\n".join(cleaned))
    if real_photos:
        tail_pieces.append(real_photos)
    # Sources (Oct 1 2026): the description cited nothing — the digest's
    # links are stripped above for the body — so the one trust surface a
    # YouTube viewer sees named no publisher. Same line the RSS notes carry.
    try:
        from engine.show_notes import sources_footer as _sources_footer
        _src_line = _sources_footer(digest_text or "", language=(
            getattr(config.youtube, "default_language", "en") or "en"))
        if _src_line:
            tail_pieces.append(_strip_markdown(_src_line))
    except Exception:  # noqa: BLE001 — never block an upload on a footer
        pass
    # Sponsor (Dec 8 2026, engine.sponsors): a booked sponsor's labelled
    # line, English long-forms only, dated by the EPISODE so a re-render of
    # an older episode never gains one. "" when nothing is booked.
    if (channel or "en") == "en":
        try:
            from engine.sponsors import description_line as _sponsor_line
            _sl = _sponsor_line(
                getattr(config, "slug", "") or "", episode_num,
                surface="youtube", on=_episode_date(today_str),
                language=getattr(config.youtube, "default_language", "en") or "en",
            )
            if _sl:
                tail_pieces.append(_sl)
        except Exception:  # noqa: BLE001 — never block an upload on a footer
            pass
    # Sister brand (Dec 1 2026, engine.sister_brands): one labelled line for
    # the studio product paired with this show, dated by the EPISODE so a
    # re-render of an older episode never gains it. English long-forms only;
    # the Russian dubs carry their channel's line in engine.ru_dub.
    if (channel or "en") == "en":
        try:
            from engine.sister_brands import description_line as _brand_line
            _bl = _brand_line(
                getattr(config, "slug", "") or "", episode_num,
                surface="youtube", on=_episode_date(today_str),
                language=getattr(config.youtube, "default_language", "en") or "en",
            )
            if _bl:
                tail_pieces.append(_bl)
        except Exception:  # noqa: BLE001 — never block an upload on a footer
            pass
    disclosure = video_disclosure_for(config)
    if disclosure:
        tail_pieces.append(disclosure)
    # Oct 24 2026: the description used to END on "Suggested pinned
    # comment:" followed by the comment text — an operator note shipped to
    # every viewer since July. run_show posts the real comment through
    # ``build_pinned_comment_text`` itself; the description carries none.

    # Final safety strip — YouTube rejects any description containing
    # ``<`` or ``>`` with HTTP 400 ``invalidDescription``. ``_strip_markdown``
    # already cleans the body, but the hook + chapter titles flow into
    # the description verbatim, so we belt-and-braces strip again here.
    def _clean(text: str) -> str:
        return text.strip().replace("<", "").replace(">", "")

    head = _clean("\n\n".join(pieces))
    tail = _clean("\n\n".join(tail_pieces))
    if tail:
        head_budget = YOUTUBE_DESC_MAX - len(tail) - 2  # "\n\n" join
        if head_budget >= 200:
            description = _truncate(head, head_budget) + "\n\n" + tail
        else:
            # Pathological tail — fall back to the old whole-string clip
            # rather than shipping a description that is all boilerplate.
            description = _truncate(head + "\n\n" + tail, YOUTUBE_DESC_MAX)
    else:
        description = _truncate(head, YOUTUBE_DESC_MAX)

    # Per-episode entity tags: prepend the day's specific entities (from the
    # hook) ahead of the show's static tags, so each upload's tag set reflects
    # its actual topic. Applies to any YouTube-enabled show.
    try:
        from engine.shorts_hashtags import extract_entity_phrases
        _entity_tags = extract_entity_phrases(
            hook, show_keywords=list(getattr(config, "keywords", []) or []),
            max_phrases=8,
        )
    except Exception:  # noqa: BLE001 — tags must never block an upload
        _entity_tags = []
    tags = _build_tags(
        _live_search_terms(config) + _entity_tags
        + list(config.youtube.tags or []),
        list(getattr(config, "keywords", []) or []),
        network_tags=[],  # already merged into youtube.tags via _defaults.yaml
    )

    return {
        "title": title,
        "description": description,
        "tags": tags,
        "category_id": int(config.youtube.category_id or 28),
        "default_language": (config.youtube.default_language or "en").lower(),
    }


def build_short_metadata(
    config,
    *,
    episode_num: int,
    today_str: str,
    hook: str,
    long_form_url: str = "",
    optimized_title: Optional[str] = None,
    channel: str = "en",
    variant: str = "",
    topic_hook: str = "",
    real_photos: str = "",
) -> Dict:
    """Assemble the YouTube metadata payload for a Shorts upload.

    Title gets ``#Shorts`` appended (the most reliable way to get the
    auto-classifier to treat the upload as a Short). The description is
    deliberately brief so the disclosure footer remains visible above
    the "Show more" fold on mobile. *optimized_title* (from
    ``engine.youtube_titles``), when present, is used as the headline in
    place of the spoken hook.

    *topic_hook*, when set, is what hashtags and entity tags are
    extracted from — for Shorts #2/#3 the *hook* argument is a
    mid-episode window excerpt that often carries no proper nouns, so
    without a separate topic source the clickable hashtag row above the
    Shorts title collapsed to ``#Shorts #podcast`` and the per-episode
    entity tags to the show's static keywords. Pass the episode-level
    hook here; falls back to *hook* when empty.

    *real_photos* are the credits of the real photographs the Short shows
    (``engine.real_photos.Shown.description``).
    """
    if optimized_title and optimized_title.strip():
        headline = optimized_title.strip()
    elif hook:
        headline = hook.strip()
    else:
        headline = f"Ep {episode_num} highlight"
    # Headline + #Shorts only (Sep 2026): the " | <show>" tail is gone
    # on Shorts. The Shorts player shows the channel name beside the
    # clip already, the UI truncates titles around 40 chars, and the
    # 45-day cut of top- vs bottom-quartile Shorts on every channel
    # showed the winners were the SHORTER titles (RU 66 vs 70, EN 74
    # vs 81 median chars). Front-loading the headline is what's left.
    title = _build_seo_title(headline, "", suffix="#Shorts")

    # Hashtags immediately after the headline so the first 3 become
    # clickable topic links above the Shorts title (discovery lever).
    tag_source = (topic_hook or "").strip() or hook
    from engine.shorts_hashtags import extract_hashtags, format_hashtag_line
    extracted = extract_hashtags(
        tag_source,
        show_keywords=list(getattr(config, "keywords", []) or []),
        max_hashtags=5,
    )
    hashtag_line = format_hashtag_line(extracted, ("#Shorts", "#podcast"))

    base_url = getattr(config.publishing, "base_url",
                       "https://nerranetwork.com").rstrip("/")
    rss_link = getattr(config.publishing, "rss_link", "") or base_url

    pieces: List[str] = [headline]
    if hashtag_line:
        pieces.append(hashtag_line)
    if long_form_url:
        pieces.append(f"▶ Full episode: {long_form_url}")
    else:
        # Shorts-only policy days used to drop the "Full episode" line
        # entirely — the description's strongest funnel placement gone
        # on exactly the tiers that have nothing BUT Shorts. Point it at
        # the funnel-tagged show destination instead (the comment path
        # already did this; see the ru_dub fallback note).
        from engine import funnel as _short_funnel

        _fallback = _short_funnel.episode_link(
            _short_funnel.destination_for(config, channel=channel) or rss_link,
            getattr(config, "slug", ""), episode_num,
            channel=channel, kind="short", variant=variant,
            placement=_short_funnel.PLACEMENT_DESCRIPTION,
        )
        if _fallback:
            pieces.append(f"▶ Full episode: {_fallback}")
    # Funnel-tagged destination (see engine/funnel.py). ``variant`` rides
    # in the campaign id so the Shorts motion A/B can be read straight
    # out of GA4 without a second join.
    from engine import funnel as _funnel

    utm_link = _funnel.episode_link(
        _funnel.destination_for(config, channel=channel) or rss_link,
        getattr(config, "slug", ""), episode_num,
        channel=channel, kind="short", variant=variant,
        placement=_funnel.PLACEMENT_DESCRIPTION,
    ) or rss_link
    # Tagged for the same reason as the long-form show-page line: the
    # Aug 15 2026 funnel audit found 0 attributed sessions network-wide —
    # a bare link here is a click the funnel can never see.
    pieces.append(f"🌐 Show page: {utm_link}")
    # Dec 1 2026: the free email (English channel only; see
    # ``email_signup_line``). Shorts carry most of the network's views.
    _email_line = email_signup_line(config, episode_num, channel=channel,
                                    kind="short", placement="description",
                                    typed=True)
    if _email_line:
        pieces.append(_email_line)
    if real_photos:
        pieces.append(real_photos)
    disclosure = video_disclosure_for(config)
    if disclosure:
        pieces.append(disclosure)

    # Same ``invalidDescription`` defense as build_long_form_metadata —
    # YouTube rejects ``<`` / ``>`` even though Shorts hasn't tripped
    # this in production yet (the headline is the only user-supplied
    # field and hooks rarely contain angle brackets). Belt-and-braces.
    description = "\n\n".join(pieces).strip().replace("<", "").replace(">", "")
    description = _truncate(description, YOUTUBE_DESC_MAX)

    try:
        from engine.shorts_hashtags import extract_entity_phrases
        _entity_tags = extract_entity_phrases(
            tag_source,
            show_keywords=list(getattr(config, "keywords", []) or []),
            max_phrases=8,
        )
    except Exception:  # noqa: BLE001
        _entity_tags = []
    tags = _build_tags(
        _live_search_terms(config) + _entity_tags
        + list(config.youtube.tags or []) + ["shorts", "podcast clip"],
        list(getattr(config, "keywords", []) or []),
        network_tags=[],
    )

    return {
        "title": title,
        "description": description,
        "tags": tags,
        "category_id": int(config.youtube.category_id or 28),
        "default_language": (config.youtube.default_language or "en").lower(),
    }
