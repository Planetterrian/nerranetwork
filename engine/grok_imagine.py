"""Grok Imagine API wrapper for the YouTube long-form / Shorts pipeline.

Sibling to :mod:`engine.visual_assets` (the Pexels path). Operator-driven
opt-in via each show's ``youtube.image_provider`` config knob:

  ``pexels``  — existing free Pexels search (default)
  ``grok``    — generate fresh images per episode for long-form AND
                Shorts via Grok Imagine, prompted from the day's hook
  ``hybrid``  — Pexels for long-form, Grok for Shorts (cheaper test)

Pricing (verified against xAI docs, June 2026 — see CLAUDE.md landmine):

  ``grok-imagine-image``           $0.02 / image  (300 req/min, alias …-2026-03-02)
  ``grok-imagine-image-quality``   $0.05 / image  (300 req/min, released 2026-04-03;
                                   ``grok-imagine-image-pro`` is now an alias of it)

At 8 images per format × 2 formats × ~52 episodes/month for Tesla + MAB
(the only YouTube-enabled shows) the standard model lands at ~$17/mo.

Endpoint: ``POST https://api.x.ai/v1/images/generations`` — OpenAI-
compatible request shape. Reuses the existing ``GROK_API_KEY`` /
``XAI_API_KEY`` env var (no new auth surface).

Failure mode: best-effort. If the API call fails, the run-show pipeline
falls back to the show cover as a single scene — same graceful
behaviour as the Pexels path. The exception is logged and surfaced in
metrics.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

import requests
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from engine.picture_looks import with_looks
from engine.picture_people import anonymise

# Re-export Scene / SceneSet so the runner can hold a single result type
# regardless of which provider returned it.
from engine.visual_assets import Scene, SceneSet  # noqa: F401

logger = logging.getLogger(__name__)


GROK_IMAGINE_ENDPOINT = "https://api.x.ai/v1/images/generations"
DEFAULT_MODEL = "grok-imagine-image"
DEFAULT_TIMEOUT_S = 60

# Per-image USD cost. Keep in sync with the model identifier in
# ``MODEL_COST_USD`` so cost tracking stays accurate when the operator
# flips between standard and pro.
MODEL_COST_USD = {
    "grok-imagine-image": 0.02,
    # Higher-quality tier (released 2026-04-03). xAI made the old
    # "-pro" id an alias of "-quality" and dropped the price 0.07 -> 0.05
    # at the higher 300 req/min rate.
    # Aug 28 2026 release; the headline thumbnail and the book art since
    # Nov 30 ("auto" quality). The two ids below were RETIRED Nov 2 2026
    # and route to grok-imagine-image-2.0-low; kept so an old cost record
    # still prices.
    "grok-imagine-image-2.0": 0.04,
    "grok-imagine-image-quality": 0.05,
    "grok-imagine-image-quality-latest": 0.05,
    "grok-imagine-image-pro": 0.05,
    # Aliases the operator might type in YAML.
    "grok-imagine-standard": 0.02,
    "grok-imagine-quality": 0.05,
    "grok-imagine-pro": 0.05,
}


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------

# Headline-extractor regexes — one per markdown shape used across the
# network. Order matters: blockquote hooks first (they're the lead),
# then numbered list items, then numbered H3 sections.
_HEADLINE_PATTERNS = (
    # Tesla / FF / PT lead hook: ``> **Hook line.**``
    re.compile(r"^>\s*\*\*([^*\n]+)\*\*", re.MULTILINE),
    # Tesla / FF Top-N + X-Takeover items: ``1. **Headline**: ...``
    # also matches ``1. **Headline** - ...``.
    re.compile(r"^\s*\d+\.\s+\*\*([^*\n]+)\*\*", re.MULTILINE),
    # Omni View top stories: ``### 1) Headline`` / ``### 1. Headline``
    re.compile(r"^###\s+\d+[.)]\s+(.+?)\s*$", re.MULTILINE),
    # MAB / M&A item heads: ``**[Title]: source**``
    re.compile(r"\*\*\[([^\]\n]+)\]"),
    # AI Chips / Peptides / Longevity item heads: ``**Title:** Outlet`` — the
    # bold ends at the colon and the outlet follows it (Oct 8 2026). These
    # digests returned only the hook, so their chapters fell back to clipped
    # spoken fragments ("January through September to…") and their scene
    # prompts reused the hook. The tail must read as an outlet name (at most
    # six words, no closing full stop) so a bold label introducing a
    # sentence ("**What You Need to Know:** Samsung said…") never matches.
    # The outlet starts with a letter and carries no price symbols, so
    # Tesla's "**REAL-TIME TSLA price:** $380.68 ▲ $1.95" is not a story.
    re.compile(r"^\s*\*\*([^*\n]{8,}?):\*\*[ \t]+(?=[^\n]{1,45}$)"
               r"(?=[^\W\d_])(?![^\n]*[$%€£¥▲▼])"
               r"(?:\S+[ \t]?){1,6}(?<![.])$", re.MULTILINE),
    # M&A / MIT / MAB item heads: a line that is ENTIRELY one bold span
    # (``**Qwen3.8-Flash-Next Release Day: r/LocalLLaMA**``). Added Aug 27
    # 2026: these shows' digests carry their story titles this way (plain
    # bold under ### section headings, not numbered), so the extractor
    # returned only the hook — story_recurrence_in_digest was structurally
    # pinned to 0-1, every slideshow image reused the hook as its context,
    # and headline-anchored chapters had nothing to anchor. The trailing
    # ``: Source`` tail is stripped by ``_strip_bold_line_source_tail``;
    # short label-only bolds (``**Portfolio Performance**``) are dropped by
    # the >=3-token guard in the extraction loop (real 3-token titles like
    # "Qwen3.8-Flash-Next Release Day" must survive).
    re.compile(r"^\s*\*\*([^*\n]+)\*\*\s*$", re.MULTILINE),
)

# The standalone-bold pattern (last entry above) needs its own guards; the
# other patterns must keep their existing behaviour byte-for-byte.
_BOLD_LINE_PATTERN_INDEX = len(_HEADLINE_PATTERNS) - 1
_BOLD_COLON_PATTERN_INDEX = _BOLD_LINE_PATTERN_INDEX - 1


# ``[label](url)`` inside a headline. The M&A digest writes X-sourced items
# as ``**Title: [@handle](https://x.com/handle)**`` (22 digests by Sep
# 2026); the link is longer than any outlet name, so the tail survived the
# outlet check below and ``rpartition(":")`` then split INSIDE the URL —
# Ep161 shipped the chapter title "Training a Misaligned Reward Seeker:
# [@AnthropicAI](https" (2026-09-04 flagship pass). Flatten links to
# their label before any tail logic runs.
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\((?:[^)\s]*)\)")


def flatten_markdown_links(text: str) -> str:
    """Replace every ``[label](url)`` in *text* with ``label``."""
    return _MD_LINK_RE.sub(lambda m: m.group(1), text or "")


def _strip_bold_line_source_tail(headline: str) -> str:
    """Drop a trailing ``: Source`` tail from a bold-line item title.

    The M&A convention is ``Title: Source`` where Source is a short outlet
    name (``r/LocalLLaMA``, ``MarkTechPost``, ``arXiv NLP``). Only strip
    when the tail looks like an outlet — at most 3 words and 25 chars —
    and a substantial title remains, so titles whose colon introduces real
    content ("Starlink update: 42 new satellites") survive intact.
    """
    headline = flatten_markdown_links(headline).strip()
    if ":" not in headline:
        return headline
    if re.search(r"\d:\d[^:]*$", headline):
        # Dec 25 2026: a clock time or a ratio, never an outlet. SpaceX Ep202
        # shipped the chapter title "… now targets December 26 at 19" from
        # "… at 19:18 UTC".
        return headline
    head, _, tail = headline.rpartition(":")
    head, tail = head.strip(), tail.strip()
    if tail.endswith(("?", "!")):
        # Oct 22 2026: "Cursor vs GitHub Copilot 2027: Which Is Better?" — a
        # question is the headline's own subtitle; no outlet ends in one.
        return headline
    if tail and len(tail) <= 25 and len(tail.split()) <= 3 and len(head) >= 12:
        return head
    return headline


def _strip_source_suffix(headline: str) -> str:
    """Drop a trailing ``- Publisher`` / ``— Publisher`` / ``| Publisher``
    segment from an extracted headline.

    Digest headlines often carry the outlet name (Google-News "Headline -
    Publisher" style, e.g. "…Vandenberg rocket launch - The Desert Sun"). As a
    per-scene image context that publisher name is noise — it's not part of what
    the slide should depict and nudges Grok toward rendering the outlet name as
    on-image text. Strip it conservatively: only when the trailing segment is
    short (publisher-length) and a substantial headline remains in front, so
    headlines with meaningful internal dashes are left intact.
    """
    for sep in (" — ", " - ", " | "):
        if sep in headline:
            head, _, tail = headline.rpartition(sep)
            head = head.strip()
            tail = tail.strip()
            if tail and len(tail) <= 35 and len(head) >= 20:
                return head
    return headline


def extract_story_headlines(digest_text: str, max_count: int = 12) -> List[str]:
    """Pull per-story headlines out of an episode digest's markdown.

    Operator caught (Tesla YouTube long-form + Shorts, May 7 2026) every
    Grok-generated slide rendering the same headline as a text banner —
    because :func:`build_image_prompts` repeated the episode's lead hook
    in every prompt. Real episodes have 5–11 distinct stories; using each
    one as its own per-image context makes the slideshow visually
    diverse (and, paired with an explicit "no text" instruction, removes
    the duplicated banner).

    Recognises the markdown shapes used across the network:

      * Tesla / FF / PT lead-hook blockquote (``> **...**``)
      * Numbered bold list items (``1. **Headline**: ...``)
      * Numbered H3 sections (``### 1) Headline``)
      * MAB bracketed item titles (``**[Title]: source**``)

    Returns up to *max_count* distinct headlines in document order. Empty
    list if nothing matches — caller falls back to hook-only behaviour.
    """
    if not digest_text:
        return []

    headlines: List[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> bool:
        # Strip a leaked "Title:" label first — digest FORMATTING templates
        # show the heading shape literally and the model periodically
        # reproduces it (SpaceX Ep58/60/66/68/70). Without this, the junk
        # flows into scene prompts and chapter titles downstream.
        raw = re.sub(r"^(?:title|headline)\s*\d*\s*[:\-—]\s*", "",
                     flatten_markdown_links(raw).strip(), flags=re.IGNORECASE)
        # Oct 22 2026: Top World writes ``**1. Title: Outlet**`` — the item
        # number sat INSIDE the bold, so every chapter title opened "1.".
        raw = re.sub(r"^\d{1,2}[.)]\s+", "", raw)
        if raw.startswith("#"):
            # A markdown heading pasted into a headline slot (M&A Ep148's
            # blockquote hook was literally "# Models & Agents") is the
            # show name, not a story — it shipped as a chapter title.
            return False
        h = _strip_source_suffix(raw).rstrip(":.,;").strip()
        # Drop obvious junk: too short, too long, or already seen
        # (case-insensitive — same story sometimes appears in two
        # sections with slight casing changes).
        key = h.lower()
        if 8 <= len(h) <= 200 and key not in seen:
            seen.add(key)
            headlines.append(h)
        return len(headlines) >= max_count

    for i, pattern in enumerate(_HEADLINE_PATTERNS):
        for match in pattern.finditer(digest_text):
            raw = match.group(1)
            if i == _BOLD_COLON_PATTERN_INDEX and len(raw.split()) < 3:
                continue  # a label ("Trade Type:", "Sector:"), not a story
            if i == _BOLD_LINE_PATTERN_INDEX:
                # Standalone-bold lines carry ``Title: Source`` tails and
                # can also be bare section labels ("Portfolio Performance")
                # — strip the outlet tail, then require a sentence-like
                # title (>=4 tokens) so labels never become "headlines".
                raw = raw.strip()
                if raw.endswith(":"):
                    # A trailing colon marks a label introducing content
                    # ("Read more (sources):", "STEEL-MAN THE
                    # DISAGREEMENT:"), never a story title.
                    continue
                _untailed = _strip_bold_line_source_tail(raw)
                # Oct 12 2026: a line that carried a ``: Outlet`` tail is a
                # headline by construction (the bold hook has no outlet),
                # so it may run longer. The desks' lead titles run 70-100
                # chars and every one was dropped, so their lead chapter
                # fell back to a clipped HOOK on 5 of 6 desks.
                _max = 110 if _untailed != raw else 70
                raw = _untailed
                if len(raw.split()) < 3 or len(raw) > _max:
                    # Too short = section label. Too long = the digest's
                    # bold HOOK line — a full lead sentence. Omni View
                    # Ep160 (2026-08-30): the 130-char hook won a
                    # chapter's headline match and the 60-char chapter
                    # clipper shipped "Leaders from Russia, China, India
                    # and Iran meet in Central…" as a listener-facing
                    # title.
                    continue
            if _add(raw):
                return headlines

    return headlines



# The prompt boilerplate every image carries (Sep 22 2026: hoisted to
# module constants so scripts/build_gallery_retention.py can exclude
# EXACTLY these phrases from the style tags — pooled over both kinds
# they were every show's "top tags", because the 9:16 framing hint
# rides on the Shorts and Shorts hold ~60% against ~15% on long-form).
FRAMING_HINT_VERTICAL = (
    "vertical 9:16 framing, single subject, mobile-first composition"
)
FRAMING_HINT_WIDE = "wide cinematic 16:9 framing, photojournalism style"
# Network-wide visual-quality cue (June 14 2026; retuned July 2026):
# polished editorial photo, not a flat stock render or title card.
QUALITY_HINT = (
    "dramatic natural lighting, rich depth of field, sharp focus, "
    "high detail, vivid color grading, professional editorial photography, "
    "cinematic atmosphere, beautiful and enticing"
)
# Hard no-text contract. Operator review (July 2026): dumping the full
# episode headline after ``depicting:`` made Grok paint white chyron
# text onto nearly every gallery image. We now pass only short visual
# subject phrases (see ``_visual_subject_phrase``) and reinforce the
# ban with an explicit negative.
NO_TEXT_HINT = (
    "clean photographic composition with ZERO text, letters, words, "
    "captions, logos, watermarks, or typography of any kind in the frame"
)

# Smallest image set an episode with story briefs is topped up to with the
# show's static image_queries (Oct 11 2026; see build_image_prompts).
MIN_STORY_SET = 4


def build_image_prompts(
    *,
    hook: str,
    image_queries: List[str],
    aspect: str = "16:9",
    count: int = 8,
    show_descriptor: str = "",
    per_scene_contexts: Optional[List[str]] = None,
    narrative_keywords: Optional[List[str]] = None,
    scene_briefs: Optional[List[str]] = None,
) -> List[str]:
    """Build *count* image prompts that combine each query with a context.

    *scene_briefs* (Sep 2026 — engine.scene_briefs): when provided, each
    prompt LEADS with a concrete, story-specific scene description and
    the static ``image_queries`` are demoted to a fill for any remaining
    slots. This is the fix for "the pictures don't match what's being
    said": the old shape led with the generic query ("cybertruck") and
    tacked an 8-word headline slice on the end, so every episode of a
    show shipped the same four pictures regardless of its stories.

    Image queries are the show's curated phrases (Tesla → "tesla
    factory", "tesla cybertruck on highway", etc.).

    *per_scene_contexts* (NEW, May 2026): when provided, each prompt
    uses its own per-scene context cycled from the list, so the
    slideshow shows a different story per slide instead of every slide
    repeating the episode's lead hook. ``run_show.py`` passes the output
    of :func:`extract_story_headlines` here. Falls back to *hook* for
    every prompt when *per_scene_contexts* is empty / None.

    Aspect is encoded in the prompt as a hint; Grok Imagine's actual
    output dimensions depend on the ``size`` parameter sent at the API
    layer, but including ``vertical 9:16 framing`` in the prompt
    nudges composition. ``show_descriptor`` is an optional one-liner
    (e.g. "high-energy news photo") that the show's prompt template
    may want to inject for tone consistency.
    """
    # No picture shows a real person, whichever text led the prompt.
    briefs = [anonymise(b.strip().rstrip(".")) for b in (scene_briefs or []) if b and b.strip()]
    if not image_queries and not briefs:
        return []

    is_vertical = aspect.startswith("9:") or aspect == "vertical"
    framing_hint = FRAMING_HINT_VERTICAL if is_vertical else FRAMING_HINT_WIDE
    quality_hint = QUALITY_HINT
    no_text_hint = NO_TEXT_HINT

    safe_hook = (hook or "").strip().rstrip(".")
    descriptor = (show_descriptor or "photorealistic news photo").strip()

    # Normalise per-scene contexts. Drop empties. If empty/missing, every
    # prompt uses the lone hook (legacy behaviour).
    contexts: List[str] = [
        c.strip().rstrip(".")
        for c in (per_scene_contexts or [])
        if c and c.strip()
    ]

    def _context_for(i: int) -> str:
        if contexts:
            return contexts[i % len(contexts)]
        return safe_hook

    prompts: List[str] = []

    narrative_boost = ""
    if narrative_keywords:
        narrative_boost = " | focus on: " + ", ".join(narrative_keywords[:4])

    # Brief-first pass: the story's own scene leads; style follows.
    for b in briefs:
        if len(prompts) >= count:
            break
        prompts.append(", ".join([
            b, descriptor, framing_hint, quality_hint, no_text_hint]))
    if prompts and len(prompts) >= count:
        return prompts
    if not image_queries:
        return prompts
    # Oct 11 2026: when the stories supplied briefs, the static
    # image_queries only top the set up to MIN_STORY_SET, never to *count*.
    # SpaceX Ep127 (two numbered items) filled 9 of 15 prompts with
    # "Raptor engine static fire" / "booster tower catch" on a day about a
    # Dragon cargo launch — off-story pictures with the worst AI artifacts
    # of the day. Scene cycling already keeps a short set from holding long.
    if prompts:
        count = min(count, max(len(prompts), MIN_STORY_SET))

    # First pass: one image per query, up to count.
    for raw_query in image_queries:
        if len(prompts) >= count:
            break
        q = (raw_query or "").strip()
        if not q:
            continue
        parts = [q, descriptor, framing_hint, quality_hint, no_text_hint]
        subject = anonymise(_visual_subject_phrase(_context_for(len(prompts))))
        if subject:
            parts.append(f"visual subject: {subject}")
        if narrative_boost:
            parts.append(narrative_boost)
        prompts.append(", ".join(parts))

    # Second pass: cycle queries until we hit count. Per-scene contexts
    # keep advancing through the headline list, so recycled queries still
    # produce different images.
    while 0 < len(prompts) < count:
        idx = len(prompts) % len(image_queries)
        q = (image_queries[idx] or "").strip()
        if not q:
            break
        parts = [q, descriptor, framing_hint, quality_hint, no_text_hint, f"variant {len(prompts) + 1}"]
        subject = anonymise(_visual_subject_phrase(_context_for(len(prompts))))
        if subject:
            parts.append(f"visual subject: {subject}")
        if narrative_boost:
            parts.append(narrative_boost)
        prompts.append(", ".join(parts))

    return prompts


def _visual_subject_phrase(raw: str, *, max_words: int = 8) -> str:
    """Compress a headline into a short visual-subject phrase.

    Full-sentence hooks after ``depicting:`` were being painted as on-image
    text by Grok Imagine. Keep only the first ``max_words`` content-ish
    tokens so the model gets a subject cue without a quotable caption.
    """
    text = (raw or "").strip()
    if not text:
        return ""
    # Drop trailing clause noise that reads as caption copy.
    for sep in (" — ", " - ", ": ", "; ", ". "):
        if sep in text:
            text = text.split(sep, 1)[0].strip()
            break
    words = [w for w in text.split() if w]
    if len(words) <= max_words:
        return " ".join(words)
    return " ".join(words[:max_words])


# ---------------------------------------------------------------------------
# API client
# ---------------------------------------------------------------------------


class GrokImagineError(RuntimeError):
    """Raised on a non-recoverable Grok Imagine API failure."""


def _api_size_for_aspect(aspect: str) -> str:
    """Translate a human aspect string to the API's ``size`` parameter.

    xAI's ``/v1/images/generations`` expects an ``WIDTHxHEIGHT`` string
    similar to OpenAI's image API. The endpoint supports up to 2K
    resolution; we keep things modest at 1024×x for cost and speed
    (the YouTube slideshow downscales these anyway). Vertical Shorts
    use a portrait size matched to YouTube Shorts' 1080×1920 guidance.
    """
    if aspect.startswith("9:") or aspect == "vertical":
        return "1152x2048"
    if aspect == "1:1":
        return "1024x1024"
    return "2048x1152"


# Sep 2026: the request size moved to the endpoint's 2K ceiling. The
# 16:9 render prescales every still to 3840x2160 for Ken Burns, so a
# 1792-wide source was a 2.1x upsample before any zoom — the softness
# viewers describe. 2048 wide is the largest the endpoint documents; the
# request ladder below falls back to the legacy size, then to no size,
# so a revision that rejects 2K can never cost an image.
_LEGACY_SIZE_FOR = {
    "2048x1152": "1792x1024",
    "1152x2048": "1024x1792",
}

# Sep 3 2026: the endpoint IGNORES ``size``. Every image the network has
# ever received (7,500+ committed gallery sidecars, dimensions probed
# from the real bytes) is 1280x720 / 720x1280 on ``grok-imagine-image``
# regardless of the WIDTHxHEIGHT requested — the 2K request above
# changed nothing. The documented controls (xai-sdk ``image.sample``)
# are ``aspect_ratio`` ("16:9", "9:16", "1:1", ...) and ``resolution``
# ("1k" | "2k"). ``size`` stays only as the request ladder's fallback
# for a revision that rejects the new fields.
DEFAULT_RESOLUTION = "2k"


def _api_aspect_ratio(aspect: str) -> str:
    """Translate a human aspect string to the API's ``aspect_ratio``."""
    if aspect.startswith("9:") or aspect == "vertical":
        return "9:16"
    if aspect == "1:1":
        return "1:1"
    return "16:9"


def picture_model(config, episode_num: int) -> str:
    """The model that draws this episode's pictures: the show's own
    (``youtube.grok_image_model``) or, on half its episodes, the one it is
    trying (``youtube.grok_image_model_trial``). The arm is a hash of show and
    episode with its own salt; the gallery and the credit file record the model
    that drew."""
    yt = config.youtube
    trial = str(getattr(yt, "grok_image_model_trial", "") or "").strip()
    if trial:
        key = f"picture-model:{getattr(config, 'slug', '')}:{int(episode_num)}"
        if hashlib.sha256(key.encode()).digest()[-1] % 2 == 0:
            return trial
    return str(getattr(yt, "grok_image_model", "") or DEFAULT_MODEL)


def picture_light(image_bytes: bytes) -> Optional[float]:
    """How light a picture is: its mean brightness, 0 to 255. ``None`` when it
    cannot be read. Never raises."""
    try:
        import io

        from PIL import Image, ImageStat
        with Image.open(io.BytesIO(image_bytes)) as im:
            im.draft("L", (256, 256))
            return round(ImageStat.Stat(im.convert("L").resize((64, 64))).mean[0], 1)
    except Exception:  # noqa: BLE001 — diagnostics only
        return None


def probe_image_size(image_bytes: bytes) -> tuple:
    """``(width, height)`` of *image_bytes*, or ``(0, 0)`` if Pillow can't
    read them. Best-effort — never raises."""
    try:
        import io
        from PIL import Image
        with Image.open(io.BytesIO(image_bytes)) as im:
            return int(im.size[0]), int(im.size[1])
    except Exception:  # noqa: BLE001 — diagnostics only
        return 0, 0


def _post_image_request(
    payload: dict,
    api_key: str,
    timeout_s: int,
) -> requests.Response:
    """One-shot POST. Caller decides whether to retry / fall back."""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    return requests.post(
        GROK_IMAGINE_ENDPOINT,
        headers=headers,
        json=payload,
        timeout=timeout_s,
    )


class ImageThrottledError(requests.exceptions.RequestException):
    """The image endpoint answered 429/503: retried like a network error."""


# Dec 1 2026: scene images are requested this many at a time. Serially, an
# episode's 5-8 long-form and 5 Shorts images took a median 124 s of every
# video job (about 11 s each across 69 render logs). Results are collected
# by prompt index, so the files, their order and the log lines are exactly
# what the serial loop produced. NERRA_IMAGE_CONCURRENCY=1 restores it.
DEFAULT_IMAGE_CONCURRENCY = 3


def _image_concurrency() -> int:
    raw = os.getenv("NERRA_IMAGE_CONCURRENCY", "").strip()
    try:
        value = int(raw) if raw else DEFAULT_IMAGE_CONCURRENCY
    except ValueError:
        value = DEFAULT_IMAGE_CONCURRENCY
    return max(1, min(value, 6))


@retry(
    retry=retry_if_exception_type(requests.exceptions.RequestException),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    reraise=True,
)
def _request_one_image(
    prompt: str,
    *,
    api_key: str,
    model: str,
    size: str,
    timeout_s: int = DEFAULT_TIMEOUT_S,
    aspect_ratio: Optional[str] = None,
    resolution: Optional[str] = None,
) -> bytes:
    """POST a single prompt to ``/v1/images/generations`` and return
    the raw image bytes. Wrapped in tenacity retry for transient
    network errors. Caller is responsible for swallowing
    ``GrokImagineError`` if it wants to fall back to a different
    provider.

    Resilient against the two most common 400-class request-format
    issues with xAI's image endpoint:

      - ``size`` parameter not accepted (some xAI image revisions only
        return a fixed 1024×1024 — when the first call fails with
        ``invalid request`` and ``size`` in the message, we retry
        without ``size``).
      - ``response_format`` not accepted (some endpoints only return
        URLs, not base64 — when the first call returns ``url`` data
        instead of ``b64_json`` we follow the URL and download).
    """
    payload = {
        "model": model,
        "prompt": with_looks(prompt),  # the stored prompt stays the scene's own words
        "n": 1,
        "response_format": "b64_json",
    }
    if aspect_ratio:
        # The documented controls. ``size`` is deliberately NOT sent
        # alongside them — it is ignored at best and a second, possibly
        # conflicting, shape hint at worst.
        payload["aspect_ratio"] = aspect_ratio
        if resolution:
            payload["resolution"] = resolution
    else:
        payload["size"] = size
    resp = _post_image_request(payload, api_key, timeout_s)

    # Request ladder on a 400. Cover the two plausible error shapes —
    # error.message or top-level message.
    if resp.status_code == 400:
        body_text = resp.text.lower()
        if aspect_ratio and any(
            k in body_text for k in ("aspect_ratio", "resolution", "invalid_request")
        ):
            # A revision that does not know the documented fields:
            # fall back to the legacy WIDTHxHEIGHT request.
            payload.pop("aspect_ratio", None)
            payload.pop("resolution", None)
            payload["size"] = size
            resp = _post_image_request(payload, api_key, timeout_s)
            body_text = resp.text.lower() if resp.status_code == 400 else ""
        if resp.status_code == 400 and (
            "size" in body_text or "invalid_request" in body_text
        ):
            # Ladder: 2K -> legacy size -> no size. A rejected 2K request
            # must never degrade straight to the endpoint's 1024 default.
            legacy = _LEGACY_SIZE_FOR.get(payload.get("size", ""))
            if legacy:
                payload["size"] = legacy
                resp = _post_image_request(payload, api_key, timeout_s)
            if resp.status_code == 400:
                payload.pop("size", None)
                resp = _post_image_request(payload, api_key, timeout_s)

    if resp.status_code in (429, 503):
        # Dec 1 2026: requests now go out a few at a time, so a throttle is
        # asked again after a backoff (tenacity retries RequestException)
        # instead of costing the episode that image.
        raise ImageThrottledError(
            f"Grok Imagine HTTP {resp.status_code} (throttled)"
        )
    if resp.status_code >= 400:
        # Surface the API error message; HTTP 4xx isn't retried by
        # tenacity (only RequestException) so a bad prompt fails fast.
        raise GrokImagineError(
            f"Grok Imagine HTTP {resp.status_code}: {resp.text[:300]}"
        )

    body = resp.json()
    try:
        first = body["data"][0]
    except (KeyError, IndexError) as exc:
        raise GrokImagineError(
            f"Grok Imagine response missing data: {body!r}"
        ) from exc

    # Prefer b64_json (single round-trip). Fall back to ``url`` if
    # the endpoint returned URLs instead — happens on some xAI
    # revisions that ignore ``response_format``.
    if "b64_json" in first and first["b64_json"]:
        return base64.b64decode(first["b64_json"])
    if "url" in first and first["url"]:
        url_resp = requests.get(first["url"], timeout=timeout_s)
        if url_resp.status_code >= 400:
            raise GrokImagineError(
                f"Grok Imagine URL fetch HTTP {url_resp.status_code}"
            )
        return url_resp.content

    raise GrokImagineError(
        f"Grok Imagine response had neither b64_json nor url: {first!r}"
    )


# ---------------------------------------------------------------------------
# Public fetch helper — mirrors visual_assets.fetch_scene_images
# ---------------------------------------------------------------------------


@dataclass
class GrokSceneResult:
    """Wraps a SceneSet plus the cost it incurred — kept separate so
    the runner can record cost into the metrics file without coupling
    it to the visual_assets layer (which has no concept of cost)."""

    scene_set: SceneSet
    cost_usd: float = 0.0
    images_generated: int = 0
    failures: List[str] = field(default_factory=list)
    # Sep 3 2026: delivered pixel widths, probed from the real bytes —
    # the only way to know what the endpoint actually returned (a
    # requested size is not a delivered size; see ``DEFAULT_RESOLUTION``).
    widths: List[int] = field(default_factory=list)
    # Dec 28 2026: how light each one is (:func:`picture_light`).
    lights: List[float] = field(default_factory=list)


def fetch_scene_images_grok(
    *,
    work_dir: Path,
    episode_num: int,
    prompts: List[str],
    fallback_cover: Path,
    aspect: str = "16:9",
    label_suffix: str = "",
    model: str = DEFAULT_MODEL,
    api_key: Optional[str] = None,
    resolution: str = DEFAULT_RESOLUTION,
    max_workers: int = 1,
) -> GrokSceneResult:
    """Generate one image per prompt and persist to the per-episode
    scenes directory.

    ``max_workers`` (Dec 1 2026, engine/story_body.py): above 1 the requests
    run that many at a time; the files, order, cost and failures are the
    same as the sequential loop's. 1 (the default) is the loop unchanged.

    ``label_suffix`` differentiates the cache directory between the
    long-form set and the Shorts set so they don't clobber each other:
    long-form goes to ``scenes_ep<NNN>/`` and Shorts to
    ``scenes_ep<NNN>_short/``.

    Returns a ``GrokSceneResult`` with a ``SceneSet`` (always at least
    one scene — falls back to *fallback_cover* on failure) plus the
    USD cost spent during generation. Per-image cost is taken from
    ``MODEL_COST_USD``; if the model identifier isn't recognised,
    cost is recorded as 0 and the operator should update the table.
    """
    if api_key is None:
        api_key = (
            os.getenv("GROK_API_KEY", "").strip()
            or os.getenv("XAI_API_KEY", "").strip()
        )

    out_dir = work_dir / f"scenes_ep{episode_num:03d}{label_suffix}"
    out_dir.mkdir(parents=True, exist_ok=True)

    if not api_key:
        logger.info(
            "GROK_API_KEY/XAI_API_KEY not set — Grok Imagine path "
            "falling back to cover for ep%s%s",
            episode_num, label_suffix,
        )
        return GrokSceneResult(
            scene_set=SceneSet(
                scenes=[Scene(path=fallback_cover)],
                is_fallback=True,
            ),
        )

    if not prompts:
        logger.warning(
            "Grok Imagine called with no prompts for ep%s — falling back",
            episode_num,
        )
        return GrokSceneResult(
            scene_set=SceneSet(
                scenes=[Scene(path=fallback_cover)],
                is_fallback=True,
            ),
        )

    size = _api_size_for_aspect(aspect)
    aspect_ratio = _api_aspect_ratio(aspect)
    per_image_cost = MODEL_COST_USD.get(model, 0.0)

    scenes: List[Scene] = []
    failures: List[str] = []
    widths: List[int] = []
    lights: List[float] = []
    images_generated = 0
    cost_usd = 0.0

    def _generate(idx_prompt):
        idx, prompt = idx_prompt
        try:
            return idx, _request_one_image(
                prompt, api_key=api_key, model=model, size=size,
                aspect_ratio=aspect_ratio, resolution=resolution or None,
            ), None
        except Exception as exc:  # noqa: BLE001 — reported per prompt below
            return idx, None, exc

    workers = min(max(_image_concurrency(), int(max_workers or 1)), len(prompts))
    if workers > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(_generate, enumerate(prompts)))
    else:
        outcomes = [_generate(item) for item in enumerate(prompts)]

    for idx, img_bytes, error in outcomes:
        out_path = out_dir / f"grok_{idx:02d}.jpeg"
        try:
            if error is not None:
                raise error
            out_path.write_bytes(img_bytes)
            w, h = probe_image_size(img_bytes)
            if w:
                widths.append(w)
                logger.info(
                    "Grok Imagine ep%s%s prompt %d delivered %dx%d "
                    "(requested %s @ %s)",
                    episode_num, label_suffix, idx, w, h,
                    aspect_ratio, resolution or "default",
                )
            light = picture_light(img_bytes)
            if light is not None:
                lights.append(light)
            scenes.append(Scene(
                path=out_path,
                photographer="Grok Imagine (xAI)",
                photographer_url="https://x.ai/imagine",
            ))
            images_generated += 1
            cost_usd += per_image_cost
        except Exception as exc:
            # Best-effort: log and continue. As long as we end up with
            # at least 2 scenes the slideshow path stays useful.
            failures.append(f"prompt[{idx}]: {exc}")
            logger.warning(
                "Grok Imagine generation failed for ep%s prompt %d: %s",
                episode_num, idx, exc,
            )

    if not scenes:
        logger.warning(
            "Grok Imagine produced no images for ep%s%s — fallback to cover",
            episode_num, label_suffix,
        )
        return GrokSceneResult(
            scene_set=SceneSet(
                scenes=[Scene(path=fallback_cover)],
                is_fallback=True,
            ),
            cost_usd=round(cost_usd, 4),
            images_generated=images_generated,
            failures=failures,
            widths=widths,
        )

    logger.info(
        "Grok Imagine generated %d images for ep%s%s (cost=$%.2f, max width %s px)",
        images_generated, episode_num, label_suffix, cost_usd,
        max(widths) if widths else "?",
    )
    return GrokSceneResult(
        scene_set=SceneSet(scenes=scenes, is_fallback=False),
        cost_usd=round(cost_usd, 4),
        images_generated=images_generated,
        failures=failures,
        widths=widths,
        lights=lights,
    )
