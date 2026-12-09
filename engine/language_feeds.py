"""Per-language podcast RSS feeds (June 2026 multilingual distribution).

Background
----------
The multilingual stage (``scripts/generate_translations.py`` +
``engine/translate.py``) renders alternate-language audio tracks of each
finalized English episode and records them on the show's summaries record
under ``translations[<lang>]`` (``audio_url`` / ``title`` / ``description`` /
``duration_sec``). Until now those tracks were surfaced on the website only
(the on-site language player) — never as a subscribable podcast feed.

This module emits a **standalone Apple/Spotify-ready RSS feed per
(show, language)** so each translation track is a real podcast episode in a
real feed: ``<show>_podcast.fr.rss`` next to the canonical English
``<show>_podcast.rss``. Each feed:

* carries a **translated channel title + description** (cached in
  ``digests/<slug>/channel_i18n.json`` so nightly rebuilds cost no Grok
  credits; falls back to an autonym-suffixed English title when no cache and
  no API key),
* declares the correct BCP-47 ``<language>`` so directories shelve it in the
  right locale,
* lists **only** the episodes that actually have a track in that language,
* uses a **stable, deterministic GUID** per (episode, language) so a rebuild
  never re-notifies subscribers or duplicates an episode.

Unlike ``engine.publisher.update_rss_feed`` (incremental, parses+preserves
the prior file per episode), these feeds are rebuilt **fresh from the
canonical summaries JSON** every run — they are fully regenerable, so the
build is idempotent and never depends on the previous feed file.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from engine.feed_categories import apply_categories
from engine.titles import PODCAST_EPISODE_TITLE_MAX, clip_words
from engine.summaries_io import load_summaries

logger = logging.getLogger(__name__)

# BCP-47 code -> (autonym for the channel-title suffix, full locale tag for
# the RSS <language> element). Apple/Spotify shelve a feed by its <language>,
# so we emit a region-qualified tag rather than the bare subtag.
LANGUAGE_META: Dict[str, Tuple[str, str]] = {
    "fr": ("Français", "fr-fr"),
    "ru": ("Русский", "ru-ru"),
    "es": ("Español", "es-es"),
    "zh": ("中文", "zh-cn"),
}

# Advisory enclosure byte-length estimate when a track record predates the
# ``bytes`` field. The network encodes spoken-word+music VBR ~245 kbps
# (~30 KB/s); the enclosure length is advisory only, so an estimate is the
# standard fallback when the exact size is unknown.
_EST_BYTES_PER_SEC = 30_000


def supported_feed_languages() -> Tuple[str, ...]:
    return tuple(LANGUAGE_META.keys())


def language_autonym(lang: str) -> str:
    return LANGUAGE_META.get(lang, (lang, lang))[0]


def feed_locale(lang: str) -> str:
    return LANGUAGE_META.get(lang, (lang, lang))[1]


def feed_filename(english_rss_file: str, lang: str) -> str:
    """``spacex_podcast.rss`` + ``fr`` -> ``spacex_podcast.fr.rss``."""
    name = english_rss_file
    if name.lower().endswith(".rss"):
        return f"{name[:-4]}.{lang}.rss"
    return f"{name}.{lang}.rss"


# ---------------------------------------------------------------------------
# Channel-title/description i18n cache
# ---------------------------------------------------------------------------

def _channel_i18n_path(summaries_path: Path) -> Path:
    return Path(summaries_path).parent / "channel_i18n.json"


def load_channel_i18n(summaries_path: Path) -> Dict[str, dict]:
    path = _channel_i18n_path(summaries_path)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001 — best-effort cache
        logger.warning("Could not read channel i18n cache %s: %s", path, exc)
        return {}


def save_channel_i18n(summaries_path: Path, data: Dict[str, dict]) -> None:
    path = _channel_i18n_path(summaries_path)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def channel_source_sha(en_title: str, en_description: str) -> str:
    """Short fingerprint of the English channel copy a translation came from."""
    import hashlib
    raw = f"{(en_title or '').strip()}\n{(en_description or '').strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def resolve_channel_i18n(
    summaries_path: Path,
    lang: str,
    en_title: str,
    en_description: str,
    *,
    translate_fn: Optional[Callable[[str, str, str], Tuple[str, str]]] = None,
    refresh: bool = False,
) -> Tuple[str, str]:
    """Return ``(channel_title, channel_description)`` for *lang*.

    Uses the on-disk cache first. When the cache is missing for *lang* (or
    *refresh*) and a ``translate_fn`` is supplied, translates once and writes
    the cache. With no cache and no ``translate_fn`` it degrades to an
    autonym-suffixed English title + the English description, so a nightly
    rebuild with no Grok key still produces a valid, shippable feed.

    ``translate_fn`` has the shape ``(title, description, lang) ->
    (title, description)`` — i.e. ``engine.translate.translate_metadata``.
    """
    cache = load_channel_i18n(summaries_path)
    cached = cache.get(lang)
    sha = channel_source_sha(en_title, en_description)
    # Dec 8 2026: an entry is current only while the English it was made
    # from is unchanged. Every cache was written once on June 17 and never
    # again, so the language feeds kept June's copy after the English
    # changed (First Principles Daily's French feed still described the
    # "Indice Idiot" a month after the show renamed it) and kept June's
    # garbles («Увлекательные Frontiers»). An entry with no ``source_sha``
    # is from before this rule: kept when there is no way to translate,
    # replaced when there is.
    current = bool(cached) and cached.get("source_sha") == sha
    if cached and cached.get("title") and not refresh and (current or translate_fn is None):
        return cached["title"], cached.get("description") or en_description

    if translate_fn is not None:
        try:
            t_title, t_desc = translate_fn(en_title, en_description, lang)
            if t_title:
                cache[lang] = {
                    "title": t_title,
                    "description": t_desc,
                    "source_sha": sha,
                    "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
                }
                save_channel_i18n(summaries_path, cache)
                return t_title, t_desc
        except Exception as exc:  # noqa: BLE001 — fall through to autonym
            logger.warning("Channel metadata translation (%s) failed: %s", lang, exc)

    # Deterministic fallback: keep the brand, signal the language.
    return f"{en_title} ({language_autonym(lang)})", en_description


# ---------------------------------------------------------------------------
# Feed construction
# ---------------------------------------------------------------------------

def _records_for_language(records: List[dict], lang: str) -> List[dict]:
    """Episode records that carry a usable track for *lang*, newest first."""
    out: List[dict] = []
    for rec in records:
        tr = (rec.get("translations") or {}).get(lang) or {}
        if tr.get("audio_url"):
            out.append(rec)
    out.sort(key=lambda r: r.get("episode_num") or 0, reverse=True)
    return out


def _pub_datetime(rec: dict) -> _dt.datetime:
    """08:00 UTC on the episode date (matches the English feed convention)."""
    raw = str(rec.get("date") or "").strip()
    try:
        d = _dt.date.fromisoformat(raw[:10])
    except ValueError:
        d = _dt.date.today()
    return _dt.datetime.combine(d, _dt.time(8, 0, 0), tzinfo=_dt.timezone.utc)


def _enclosure_length(track: dict) -> str:
    raw = track.get("bytes")
    if isinstance(raw, int) and raw > 0:
        return str(raw)
    dur = track.get("duration_sec") or 0
    try:
        return str(int(float(dur) * _EST_BYTES_PER_SEC)) if dur else "0"
    except (TypeError, ValueError):
        return "0"


def _normalize_for_compare(feed_bytes: bytes) -> bytes:
    """Feed bytes with the ``<lastBuildDate>`` element blanked.

    ``lastBuildDate`` is the only per-rebuild-varying element, so comparing
    normalized old vs new tells us whether a rebuild carries real content
    (June 2026: every sweep rewrote it, producing ~35-42 pure-churn commits
    a day of which only ~7 carried content)."""
    import re
    return re.sub(rb"<lastBuildDate>[^<]*</lastBuildDate>", b"", feed_bytes)


def dub_feed_disclosure(lang: str) -> str:
    """The language feed's AI disclosure line for *lang* ('' when none)."""
    from engine.brand import DUB_DISCLOSURE
    return (DUB_DISCLOSURE.get(lang) or {}).get("feed", "")

_ITUNES_NS = "http://www.itunes.com/dtds/podcast-1.0.dtd"


def _carried_items(out_path: Path, guid_prefix: str, lang: str,
                   keep_guids: set) -> List[dict]:
    """Episodes the feed on disk lists that the summaries no longer hold.

    Dec 8 2026: the summaries file keeps the newest 30 records
    (``save_summary_to_github_pages``), and this feed was rebuilt from it
    alone, so every translated episode older than that LEFT its feed --
    ``spacex_podcast.ru.rss`` listed Ep156-185 while Russian tracks exist
    from Ep007, and Apple de-lists what leaves a feed (the problem
    ``engine.video_index`` already solves for the video feed). An item this
    feed published once is carried forward as it was published: same GUID,
    same enclosure (already OP3-prefixed), same text.
    """
    if not out_path.exists():
        return []
    import email.utils
    import xml.etree.ElementTree as ET

    try:
        root = ET.parse(out_path).getroot()
    except (ET.ParseError, OSError) as exc:
        logger.warning("[%s] could not read %s to carry old episodes: %s",
                       lang, out_path.name, exc)
        return []
    ours = f"{guid_prefix}-{lang}-"
    out: List[dict] = []
    for item in root.iter("item"):
        guid = (item.findtext("guid") or "").strip()
        if not guid.startswith(ours) or guid in keep_guids:
            continue
        enc = item.find("enclosure")
        if enc is None or not enc.get("url"):
            continue
        try:
            pub = email.utils.parsedate_to_datetime(item.findtext("pubDate") or "")
        except (TypeError, ValueError):
            continue
        try:
            num = int(item.findtext(f"{{{_ITUNES_NS}}}episode") or 0)
        except ValueError:
            num = 0
        out.append({
            "guid": guid, "pub": pub, "num": num,
            "title": item.findtext("title") or "",
            "description": item.findtext("description") or "",
            "summary": item.findtext(f"{{{_ITUNES_NS}}}summary") or "",
            "duration": item.findtext(f"{{{_ITUNES_NS}}}duration") or "",
            "url": enc.get("url"), "length": enc.get("length") or "0",
            "type": enc.get("type") or "audio/mpeg",
        })
    out.sort(key=lambda d: d["pub"], reverse=True)
    return out


def build_language_feed(
    *,
    slug: str,
    lang: str,
    summaries_path: Path,
    out_path: Path,
    guid_prefix: str,
    channel_title: str,
    channel_description: str,
    channel_link: str,
    channel_author: str,
    channel_email: str,
    channel_image: str = "",
    channel_category: str = "Technology",
    channel_subcategory: str = "",
    channel_category2: str = "",
    channel_subcategory2: str = "",
    base_url: str = "https://nerranetwork.com",
    analytics_prefix_url: str = "",
) -> Optional[Tuple[Path, int]]:
    """Write ``out_path`` as a podcast RSS feed of *lang* tracks.

    Returns ``(out_path, episode_count)`` on success, or ``None`` when the
    show has no episodes translated into *lang* yet (no feed is written —
    we never publish an empty feed). When the rendered feed differs from
    the existing file only by ``<lastBuildDate>``, the file is left
    untouched so a no-content rebuild never produces a commit.

    ``analytics_prefix_url`` (the show's OP3 prefix, same value the English
    feed uses) wraps each enclosure URL so per-language plays show up in
    analytics; GUIDs are unaffected.
    """
    from feedgen.feed import FeedGenerator

    from engine.audio import format_duration
    from engine.publisher import _inject_podcast_locked_tag, _markdown_to_rss_html

    if lang not in LANGUAGE_META:
        raise ValueError(f"Unsupported feed language {lang!r}")

    _wrapper, records = load_summaries(summaries_path)
    targets = _records_for_language(records, lang)
    if not targets:
        logger.info("[%s/%s] no translated episodes — skipping feed", slug, lang)
        return None

    _ch_disclosure = dub_feed_disclosure(lang)
    if _ch_disclosure and _ch_disclosure not in (channel_description or ""):
        channel_description = f"{(channel_description or '').rstrip()} {_ch_disclosure}".strip()

    fg = FeedGenerator()
    fg.load_extension("podcast")
    fg.title(channel_title)
    fg.description(channel_description)
    fg.language(feed_locale(lang))

    rss_self_url = f"{base_url.rstrip('/')}/{out_path.name}"
    fg.link(href="https://pubsubhubbub.appspot.com/", rel="hub")
    fg.link(href=rss_self_url, rel="self")
    fg.link(href=channel_link or base_url)
    fg.copyright(f"Copyright {_dt.date.today().year}")
    fg.podcast.itunes_author(channel_author)
    fg.podcast.itunes_summary(channel_description)
    fg.podcast.itunes_owner(name=channel_author, email=channel_email)
    if channel_image:
        fg.podcast.itunes_image(channel_image)
    apply_categories(fg, channel_category, channel_subcategory,
                     channel_category2, channel_subcategory2)
    fg.podcast.itunes_explicit("no")
    # Dec 8 2026: the English and video feeds state it; the 36 language
    # feeds were the only ones that left Apple to infer the show type.
    try:
        fg.podcast.itunes_type("episodic")
    except Exception:  # noqa: BLE001 — advisory tag, never fatal
        pass

    for rec in targets:
        track = rec["translations"][lang]
        num = int(rec.get("episode_num") or 0)
        pub = _pub_datetime(rec)
        # Deterministic GUID: stable across rebuilds so subscribers are never
        # re-notified and the platform never double-lists the episode.
        guid = f"{guid_prefix}-{lang}-ep{num:03d}-{pub:%Y%m%d}"

        # ``targets`` is newest-first; append (not the feedgen default
        # prepend) so the emitted order stays newest-first like the
        # English feed and what podcast clients expect.
        fe = fg.add_entry(order="append")
        fe.id(guid)
        fe.guid(guid, permalink=False)
        # The translated title runs 15-20% longer than its English source;
        # engine/titles.py owns the limit (Nov 3 2026 — a raw title here).
        title = clip_words(track.get("title") or rec.get("episode_title") or f"Episode {num}",
                           PODCAST_EPISODE_TITLE_MAX)
        desc = track.get("description") or title
        # Dec 8 2026: the language feeds were the one surface with no AI
        # disclosure (every item was a single translated sentence). The line
        # says the track is a machine translation in a synthesized voice;
        # engine.brand owns it.
        disclosure = dub_feed_disclosure(lang)
        if disclosure and disclosure not in desc:
            desc = f"{desc.rstrip()}\n\n{disclosure}"
        fe.title(title)
        fe.description(_markdown_to_rss_html(desc))
        enclosure_url = track["audio_url"]
        if analytics_prefix_url:
            from engine.publisher import apply_op3_prefix
            enclosure_url = apply_op3_prefix(enclosure_url, analytics_prefix_url)
        fe.enclosure(enclosure_url, _enclosure_length(track), "audio/mpeg")
        fe.published(pub)
        fe.podcast.itunes_title(title)
        fe.podcast.itunes_summary(desc)
        fe.podcast.itunes_episode(num)
        fe.podcast.itunes_episode_type("full")
        fe.podcast.itunes_explicit("no")
        dur = track.get("duration_sec")
        if dur:
            try:
                fe.podcast.itunes_duration(format_duration(float(dur)))
            except Exception:  # noqa: BLE001 — duration is advisory
                pass

    new_guids = {f"{guid_prefix}-{lang}-ep{int(r.get('episode_num') or 0):03d}-{_pub_datetime(r):%Y%m%d}"
                 for r in targets}
    carried = _carried_items(out_path, guid_prefix, lang, new_guids)
    for old in carried:
        fe = fg.add_entry(order="append")
        fe.id(old["guid"])
        fe.guid(old["guid"], permalink=False)
        fe.title(old["title"])
        fe.description(old["description"])
        fe.enclosure(old["url"], old["length"], old["type"])
        fe.published(old["pub"])
        fe.podcast.itunes_title(old["title"])
        if old["summary"]:
            fe.podcast.itunes_summary(old["summary"])
        if old["num"]:
            fe.podcast.itunes_episode(old["num"])
        fe.podcast.itunes_episode_type("full")
        fe.podcast.itunes_explicit("no")
        if old["duration"]:
            fe.podcast.itunes_duration(old["duration"])
    total = len(targets) + len(carried)

    fg.lastBuildDate(_dt.datetime.now(_dt.timezone.utc))

    import os
    import tempfile

    tmp_fd, tmp_path = tempfile.mkstemp(suffix=".rss", dir=str(out_path.parent))
    os.close(tmp_fd)
    try:
        fg.rss_file(tmp_path, pretty=True)
        _inject_podcast_locked_tag(Path(tmp_path), channel_email or "patrick@planetterrian.com")
        if out_path.exists():
            new_bytes = Path(tmp_path).read_bytes()
            old_bytes = out_path.read_bytes()
            if _normalize_for_compare(new_bytes) == _normalize_for_compare(old_bytes):
                logger.info("[%s/%s] %s unchanged (%d episodes) — skipping write",
                            slug, lang, out_path.name, total)
                return out_path, total
        os.replace(tmp_path, str(out_path))
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    logger.info("[%s/%s] wrote %s (%d episodes, %d carried from the feed)",
                slug, lang, out_path.name, total, len(carried))
    return out_path, total
