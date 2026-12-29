"""Generalized language-dubbed YouTube videos (July 2026 — first language: FR).

The multilingual system already generates translated *audio* tracks per
episode (``engine.multilingual`` → ``.fr.mp3`` / ``.es.mp3`` / … on R2 with
per-language RSS feeds). ``engine.ru_dub`` proved the video layer for Russian
(@NerraRU): turn the existing track into a video, reuse the episode's Grok
scene images (zero image cost), upload to a language-specific channel.

This module is the GENERALIZED engine for every language after Russian.
Design (mirrors the show-memory precedent: Tesla kept its bespoke
``engine/tesla_memory.py`` while ``engine/show_memory.py`` generalized the
pattern for the other shows):

  - ``engine.ru_dub`` stays UNTOUCHED and keeps serving @NerraRU — it is
    proven, drift-guarded, and the operator asked that nothing break. A
    future cleanup could fold RU onto this engine once it has weeks of
    parity in production.
  - Language-NEUTRAL machinery (manifest refresh, scene lookup/download,
    cover resolution, EN-optimized-title lookup, clause-aware title
    trimming) is IMPORTED from ``engine.ru_dub`` — one implementation, no
    drift.
  - Everything language-SPECIFIC lives in a ``DubLanguage`` spec. Adding a
    future language = one registry entry + ``youtube.dub_languages: [xx]``
    in the show YAML + a ``YOUTUBE_REFRESH_TOKEN_XX`` secret + the channel
    seeded in ``scripts/update_youtube_policy.py``.

Contract (identical to ru_dub): runs in the decoupled multilingual workflow,
never the episode critical path; fully best-effort (returns a status dict,
never raises); no-ops cleanly when the show hasn't opted in
(``youtube.dub_languages``), the track doesn't exist, or the channel token
(``YOUTUBE_REFRESH_TOKEN_<CH>``) is unset — which is how the FR pipeline
shipped dormant. **@NerraFR has been live since 2026-07-21**; a future
language stays a clean no-op until its own channel and secret exist.
"""

from __future__ import annotations

import logging
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from engine import dub_long
from engine.ru_dub import _dub_tags
from engine.youtube_policy import MAX_SHORTS_PER_EPISODE
from engine.ru_dub import (  # language-neutral helpers — single source
    PROJECT_ROOT,
    _cap_title,
    _cover_path,
    _download_images,
    _en_optimized_long_title,
    _fresh_manifest_path,
    _hashtags,
    _is_fresh_episode,
    _clause_trim,
    _window_short_headline,
    gallery_entries_for_episode,
    gallery_images_for_episode,
)

logger = logging.getLogger(__name__)

_YT_TITLE_MAX = 100
_SHORTS_SUFFIX = " #Shorts"


@dataclass(frozen=True)
class DubLanguage:
    """Everything language-specific about one dubbed-channel pipeline."""

    code: str                 # multilingual track code, e.g. "fr"
    channel: str              # policy/credentials channel key (usually == code)
    name: str                 # English name, for logs/prompts
    channel_handle: str       # e.g. "@NerraFR" (docs/logs only)
    whisper_language: str     # Whisper language for Short captions
    default_language: str     # YouTube snippet.defaultLanguage
    disclosure: str           # AI-voice disclosure line for descriptions
    end_card_main: str        # Shorts end-card CTA
    end_card_sub: str
    comment_full_episode: str  # "{url}" placeholder; funnel comment on Shorts
    second_short_tail: str    # appended when a 2nd Short needs a fallback title
    caption_track_name: str = ""   # CC track display name (native), e.g. "Français"
    # Leading episode-label to strip when deriving the Short title
    ep_prefix_re: re.Pattern = field(
        default_factory=lambda: re.compile(
            r"^\s*(?:Ep\.?|Episode)\s*#?\s*\d+\s*[:：.\-—]\s*", re.IGNORECASE))


# The registry. Russian deliberately ABSENT — @NerraRU runs on the proven
# bespoke ``engine.ru_dub`` (see module docstring). Add future languages
# here.
DUB_LANGUAGES: Dict[str, DubLanguage] = {
    "fr": DubLanguage(
        code="fr",
        channel="fr",
        name="French",
        channel_handle="@NerraFR",
        whisper_language="fr",
        default_language="fr",
        disclosure=(
            "Divulgation IA : le podcast est préparé par Patrick ; "
            "la voix est générée par synthèse vocale IA."
        ),
        end_card_main="ABONNEZ-VOUS",
        end_card_sub="Ne manquez aucun épisode ↓",
        comment_full_episode=(
            "▶ Épisode complet : {url}\n"
            "🔔 Abonnez-vous — nouveaux épisodes chaque jour"
        ),
        second_short_tail=" — encore un moment",
        caption_track_name="Français",
        ep_prefix_re=re.compile(
            r"^\s*(?:Ép\.?|Épisode|Ep\.?)\s*#?\s*\d+\s*[:：.\-—]\s*",
            re.IGNORECASE),
    ),
}


def dub_languages_for(config) -> List[str]:
    """The registry languages this show opts into via
    ``youtube.dub_languages`` (unknown codes are ignored with a warning —
    a typo must not crash a sweep)."""
    yt = getattr(config, "youtube", None)
    wanted = [str(c).lower() for c in
              (getattr(yt, "dub_languages", None) or [])]
    out = []
    for code in wanted:
        if code in DUB_LANGUAGES:
            out.append(code)
        elif code == "ru":
            # RU is handled by engine.ru_dub — silently skip here so a
            # future YAML consolidation can list it without double-publish.
            continue
        else:
            logger.warning("lang_dub: unknown dub language %r in %s — "
                           "skipped (registry: %s)", code,
                           getattr(config, "slug", "?"),
                           sorted(DUB_LANGUAGES))
    return out


def _playlist_id(config, lang: DubLanguage) -> str:
    yt = getattr(config, "youtube", None)
    mapping = getattr(yt, "dub_playlist_ids", None) or {}
    return str(mapping.get(lang.code, "") or "").strip()


def _long_description(config, desc: str, lang: DubLanguage, *,
                      episode_num: int = 0, kind: str = "long",
                      real_photos: str = "") -> str:
    """Description with a funnel-tagged destination for this language.

    Same change the RU dub got: resolve ``funnel.destinations[<lang>]``
    (a localized landing page when the show has one) and fall back to the
    show page, always UTM-tagged so @NerraFR's clicks are countable. A
    show with no localized destination is unchanged apart from the tag.
    *real_photos* are the credits of the photographs it shows
    (``engine.real_photos``).
    """
    from engine import funnel as _funnel

    base_url = getattr(config.publishing, "base_url",
                       "https://nerranetwork.com")
    dest = _funnel.destination_for(config, channel=lang.code) or base_url
    link = _funnel.episode_link(
        dest, getattr(config, "slug", ""), episode_num,
        channel=lang.code, kind=kind,
        placement=_funnel.PLACEMENT_DESCRIPTION,
    ) or dest
    lines = [desc.strip(), "", f"🎧 {link}"]
    if real_photos:
        lines += ["", real_photos]
    lines += ["", lang.disclosure]
    tags = _hashtags(config)
    if tags:
        lines += ["", tags]
    return "\n".join(lines).strip()


def _translate_title(en_title: str, lang: DubLanguage) -> str:
    """Best-effort translation of the EN optimized YouTube title.

    ``translate_metadata`` falls back to the English input on failure. For
    non-Latin scripts (RU/ZH) an echo is detectable by script; for Latin
    targets (FR/ES) the echo check is "result differs from the input" —
    an untranslated echo means no usable translation, and we never ship an
    English title on a language channel. Returns "" on any failure so the
    caller keeps the translated-hook title.
    """
    en_title = (en_title or "").strip()
    if not en_title:
        return ""
    try:
        from engine import translate
        out, _desc = translate.translate_metadata(en_title, "", lang.code)
        out = (out or "").strip()
        if out and out.lower() != en_title.lower():
            return out
    except Exception as exc:  # noqa: BLE001 — best-effort
        logger.warning("lang_dub[%s]: title translation failed (%s)",
                       lang.code, exc)
    return ""


def _short_title(long_title: str, lang: DubLanguage, *,
                 body_limit: int = 70,
                 keep_whole_if_fits: bool = True) -> str:
    """Distinct, punchy Short title derived from the language long title.

    A headline that fits YouTube's cap whole ships whole (Oct 4 2026; see
    ``engine.ru_dub._ru_short_title``)."""
    body = lang.ep_prefix_re.sub("", (long_title or "").strip()).strip()
    # Dec 8 2026: a long title that already ends in "…" was cut by
    # clip_words, so its last words may dangle («…entièrement en #Shorts»,
    # Tesla FR Ep681). Fitting the cap whole is not enough there; the
    # dangling tail is peeled first.
    was_clipped = body.endswith("…")
    body = body.rstrip("…").rstrip()
    cap = _YT_TITLE_MAX - len(_SHORTS_SUFFIX)
    if keep_whole_if_fits and len(body) <= cap:
        if was_clipped:
            body = _clause_trim(body, len(body), lang.code)
        return f"{body}{_SHORTS_SUFFIX}".strip()
    ceiling = min(body_limit, cap)
    # Clause-aware, not just word-aware: 26% of published FR Short titles
    # ended on a dangling preposition or article because a French
    # translation of an English long title routinely overruns 70 chars.
    body = _clause_trim(body, ceiling, lang.code)
    return f"{body}{_SHORTS_SUFFIX}".strip()


def _second_short_title(long_title: str, lang: DubLanguage) -> str:
    """Fallback title for a non-hook Short: headline + tail + #Shorts.

    Oct 3 2026: the tail used to be appended after ``_short_title``'s
    " #Shorts" (see ``engine.ru_dub._ru_second_short_title``).
    """
    body = _short_title(long_title, lang, body_limit=52,
                        keep_whole_if_fits=False)
    tag = _SHORTS_SUFFIX.strip()
    if body.endswith(tag):
        body = body[: -len(tag)].rstrip()
    return f"{body}{lang.second_short_tail}{_SHORTS_SUFFIX}".strip()


def _policy_plan(config, lang: DubLanguage) -> Dict[str, object]:
    """Adaptive-publishing decision for this show on the language channel.

    New channels are seeded SHORTS-ONLY in ``scripts/update_youtube_policy``
    (the RU lesson: dubbed long-form earned ~9% retention while Shorts
    carried all the views) — the Monday probe + velocity data let long-form
    earn its way in. Best-effort: any failure resolves to shorts-only-with-
    long (legacy) so a policy problem can never block a dub."""
    legacy: Dict[str, object] = {"publish_long": True, "shorts": 1,
                                 "tier": "", "applied": False, "reason": ""}
    try:
        from engine.youtube_policy import load_policy, resolve_publish_plan
        return resolve_publish_plan(
            load_policy(PROJECT_ROOT / "api" / "youtube_policy.json"),
            slug=config.slug,
            channel=lang.channel,
            yaml_publish_long=True,
            yaml_shorts=1,            # policy may raise (capped at 2 below)
            smart_mode=True,          # Shorts run the smart selector on the
                                      # language transcript (RU parity)
            adaptive_enabled=bool(getattr(
                getattr(config, "youtube", None), "adaptive_publishing", True,
            )),
            # Aug 2026 operator-directed dub long-form probe (see ru_dub).
            force_long=(lang.channel in (getattr(
                getattr(config, "youtube", None),
                "dub_force_long_channels", []) or [])),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("lang_dub[%s]: policy resolution failed (%s) — "
                       "legacy behavior", lang.code, exc)
        return legacy


def index_path(config, lang_code: str) -> Path:
    return (PROJECT_ROOT / config.episode.output_dir
            / f"youtube_videos.{lang_code}.json")


def _resolve_audio(config, episode_num: int, track: dict,
                   lang: DubLanguage, dest_dir: Path) -> Optional[Path]:
    """Local path to the language mp3 — fresh local render if present, else
    downloaded from the track's R2 ``audio_url``."""
    output_dir = PROJECT_ROOT / config.episode.output_dir
    local = sorted(output_dir.glob(
        f"*_Ep{episode_num:03d}_*.{lang.code}.mp3"))
    if local:
        return local[-1]
    url = track.get("audio_url", "")
    if not url:
        return None
    try:
        import requests
        resp = requests.get(url, timeout=120)
        resp.raise_for_status()
        p = dest_dir / f"{lang.code}_audio_ep{episode_num:03d}.mp3"
        p.write_bytes(resp.content)
        return p
    except Exception as exc:  # noqa: BLE001
        logger.warning("lang_dub[%s]: could not fetch audio %s: %s",
                       lang.code, url, exc)
        return None


def publish_lang_dub(
    config, episode_num: int, lang_code: str, *,
    build_short: bool = True,
    dry_run: bool = False,
) -> Dict[str, object]:
    """Build + upload the language-dubbed long-form (and Shorts) for one
    episode. Returns a status dict; never raises. Mirrors
    ``engine.ru_dub.publish_ru_dub`` exactly, parameterized by language."""
    result: Dict[str, object] = {"status": "skip", "lang": lang_code}
    lang = DUB_LANGUAGES.get((lang_code or "").lower())
    if lang is None:
        result["status"] = "unknown_language"
        return result
    yt = getattr(config, "youtube", None)
    if lang.code not in dub_languages_for(config):
        return result
    ml = getattr(config, "multilingual", None)
    if not (ml and ml.enabled and lang.code in (ml.languages or [])):
        result["status"] = f"no_{lang.code}_lang"
        return result

    # The audio track must already exist (the multilingual sweep makes it).
    from engine.summaries_io import load_summaries
    summaries_path = PROJECT_ROOT / config.publishing.summaries_json
    try:
        _w, records = load_summaries(summaries_path)
    except Exception as exc:  # noqa: BLE001
        logger.warning("lang_dub[%s]: cannot read summaries: %s",
                       lang.code, exc)
        return result
    rec = next((r for r in records
                if r.get("episode_num") == episode_num), None)
    if not rec:
        result["status"] = "no_record"
        return result
    track = (rec.get("translations", {}) or {}).get(lang.code)
    if not track:
        result["status"] = f"no_{lang.code}_track"
        return result

    title = _cap_title(track.get("title")
                       or rec.get("episode_title") or "")
    # Prefer the EN *optimized* YouTube long-form title translated to the
    # target language (RU parity — the translated hook ships mid-sentence-
    # truncated; the optimized title is a complete keyword-led line).
    en_long_title = _en_optimized_long_title(config, episode_num)
    if en_long_title:
        opt = _translate_title(en_long_title, lang)
        if opt:
            title = _cap_title(opt)
    desc = track.get("description") or title

    plan = _policy_plan(config, lang)
    publish_long = bool(plan.get("publish_long", True))
    if not publish_long:
        result["policy_long_skipped"] = True
        result["policy_tier"] = str(plan.get("tier") or "")
        if not (build_short and getattr(yt, "publish_shorts", True)):
            result["status"] = "policy_skip"
            return result

    if dry_run:
        result.update(status="dryrun", title=title,
                      short_title=_short_title(title, lang),
                      policy_long=publish_long)
        return result

    from engine.youtube import get_channel_credentials_from_env
    creds = get_channel_credentials_from_env(lang.channel)
    if creds is None:
        # Dormant until the operator adds YOUTUBE_REFRESH_TOKEN_<CH>.
        result["status"] = f"no_{lang.channel}_credentials"
        return result

    cover = _cover_path(config)
    if cover is None:
        logger.warning("lang_dub[%s]: no cover art for %s — skip",
                       lang.code, config.slug)
        result["status"] = "no_cover"
        return result

    # Scene availability gate (RU parity): refresh the manifest from
    # origin/main; defer a FRESH scene-less episode rather than shipping a
    # cover-only dub.
    date_str = (rec.get("date") or "")[:10]
    with tempfile.TemporaryDirectory() as mtd:
        manifest_path = _fresh_manifest_path(Path(mtd))
        long_urls = gallery_images_for_episode(
            config.slug, episode_num, intended_use="segment_card",
            manifest_path=manifest_path)
        short_entries = gallery_entries_for_episode(
            config.slug, episode_num, intended_use="social",
            manifest_path=manifest_path)
        long_rows = dub_long.gallery_rows(config, episode_num, manifest_path)
    short_urls = [e["original_url"] for e in short_entries]
    if len(long_urls) < 2 and _is_fresh_episode(date_str):
        logger.info("lang_dub[%s]: %s Ep%s has %d scene(s) and is fresh — "
                    "deferring until the manifest catches up",
                    lang.code, config.slug, episode_num, len(long_urls))
        result["status"] = "no_scenes_yet"
        result["scene_count"] = len(long_urls)
        return result

    from engine.video import build_long_form_video, build_short_video
    from engine.youtube import (add_video_to_playlist, post_video_comment,
                                upload_video)
    from engine.youtube_index import record_video

    idx_path = index_path(config, lang.code)
    playlist = _playlist_id(config, lang)

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        audio = _resolve_audio(config, episode_num, track, lang, tmp)
        if audio is None:
            result["status"] = f"no_{lang.code}_audio"
            return result

        long_scenes = (_download_images(long_urls, tmp)
                       if (long_urls and publish_long) else [])
        # Oct 11 2026: the thumbnail base is the episode's own 16:9 scene,
        # never the square cover centre-cropped to 16:9 (it sliced the
        # cover's own wordmark in half on @NerraRU and drew the title over
        # the cover's baked-in show name on @NerraFR). Under a shorts-only
        # policy one scene is fetched for it — the Short's end card reuses
        # this thumbnail. Cover stays the fallback.
        _thumb_scenes = (long_scenes or (
            _download_images(long_urls[:1], tmp) if long_urls else []))
        thumb_base = _thumb_scenes[0] if _thumb_scenes else cover

        # Long-form thumbnail — generated even under a shorts-only policy
        # (the Short's end-card reuses it). Legacy hook rendering (no punch
        # text — punch is EN-only for now; see the July 18 growth pass).
        try:
            from engine.publisher import generate_episode_thumbnail
            thumb = tmp / f"{lang.code}_thumb.jpg"
            generate_episode_thumbnail(
                thumb_base, episode_num, date_str, thumb,
                hook=title, show_name=config.name)
            thumb_path = thumb if thumb.exists() else None
        except Exception as exc:  # noqa: BLE001
            logger.warning("lang_dub[%s]: thumbnail failed (%s)",
                           lang.code, exc)
            thumb_path = None

        # --- Long-form render + upload (policy-gated) ---
        long_url = ""
        if not publish_long:
            logger.warning(
                "lang_dub[%s]: yt policy — %s tier %s: long-form skipped "
                "(Short still publishes)",
                lang.code, config.slug, plan.get("tier") or "?")
            result["status"] = "policy_long_skipped"
        else:
            long_mp4 = tmp / f"{lang.code}_long_ep{episode_num:03d}.mp4"
            # Site-showcase outro card (Aug 2026) — localized copy keyed
            # on the dub channel, QR to that channel's funnel destination.
            outro_card = None
            if bool(getattr(yt, "outro_card_enabled", True)):
                try:
                    from engine import funnel as _funnel
                    from engine.promo_card import generate_outro_card

                    _dest = _funnel.destination_for(
                        config, channel=lang.channel)
                    _link = (
                        _funnel.episode_link(
                            _dest, config.slug, episode_num,
                            channel=lang.channel, kind="long",
                            placement=_funnel.PLACEMENT_OUTRO,
                        ) if _dest else ""
                    )
                    outro_card = generate_outro_card(
                        tmp / f"{lang.code}_outro_ep{episode_num:03d}.png",
                        show_slug=config.slug, show_name=config.name,
                        channel=lang.channel, link_url=_link)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("lang_dub[%s]: outro card failed (%s)",
                                   lang.code, exc)
                    outro_card = None
            # Nov 3 2026: the render is timed (RU parity) and the number
            # rides the index row — committed data for the dub readout.
            _long_render_started = time.monotonic()
            # Dec 28 2026: the English video's pictures, at its moments.
            _long = dub_long.plan(config, episode_num, audio=audio,
                                  rows=long_rows, folder=tmp)
            try:
                build_long_form_video(
                    audio, cover, long_mp4,
                    scene_paths=(long_scenes
                                 if len(long_scenes) >= 2 else None),
                    **_long.render(lang.code),
                    show_name=config.name,
                    outro_card_path=outro_card,
                    outro_card_duration=float(getattr(
                        yt, "outro_card_duration_seconds", 6.0) or 6.0))
            except Exception as exc:  # noqa: BLE001
                logger.error("lang_dub[%s]: long render failed Ep%s: %s",
                             lang.code, episode_num, exc)
                result["status"] = "render_failed"
                return result
            result["long_form_render_duration_s"] = round(
                time.monotonic() - _long_render_started, 1)
            logger.info("lang_dub[%s]: long-form render took %.0fs",
                        lang.code, result["long_form_render_duration_s"])
            try:
                up = upload_video(
                    long_mp4, credentials=creds,
                    title=title,
                    description=_long_description(
                        config, desc, lang, episode_num=episode_num, kind="long",
                        real_photos=_long.photo_credits(lang.code)),
                    tags=_dub_tags(config, title),
                    category_id=int(getattr(yt, "category_id", 28)),
                    default_language=lang.default_language,
                    privacy_status=getattr(yt, "privacy_status", "public"),
                    thumbnail_path=thumb_path,
                )
                long_url = up.watch_url
                long_video_id = up.video_id
                result["long_url"] = long_url
                record_video(
                    video_id=up.video_id, show_slug=config.slug,
                    episode=episode_num, kind="long", title=title,
                    hook=title, published=date_str, watch_url=long_url,
                    channel=lang.channel,
                    render_duration_s=result["long_form_render_duration_s"],
                    pictures="story" if _long else "",
                    photos=len(_long.photos.by_path),
                    index_path=idx_path)
                if playlist:
                    try:
                        add_video_to_playlist(credentials=creds,
                                              video_id=up.video_id,
                                              playlist_id=playlist)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("lang_dub[%s]: playlist add "
                                       "failed: %s", lang.code, exc)
            except Exception as exc:  # noqa: BLE001
                logger.error("lang_dub[%s]: long upload failed Ep%s: %s",
                             lang.code, episode_num, exc)
                result["status"] = "upload_failed"
                return result
            result["status"] = "done"

        # --- Shorts (best-effort; RU parity incl. the July 18 multi-Short
        # + fill-to-requested behavior) ---
        if build_short and getattr(yt, "publish_shorts", True):
            # Bound from the shared plan contract, not a local literal —
            # see MAX_SHORTS_PER_EPISODE in engine.youtube_policy.
            n_shorts = max(1, min(MAX_SHORTS_PER_EPISODE,
                                  int(plan.get("shorts", 1) or 1)))
            short_scenes: List[Path] = []
            try:
                short_scenes = (_download_images(short_urls, tmp)
                                if short_urls else [])
            except Exception as exc:  # noqa: BLE001
                logger.warning("lang_dub[%s]: scene download failed (%s)",
                               lang.code, exc)
            short_dur = float(getattr(yt, "short_duration_seconds", 35.0))
            base_offset = float(getattr(yt, "shorts_start_offset", 0.0) or 0.0)

            tr_json = None
            _dub_script = ""
            windows: list = []
            try:
                from engine.audio import get_audio_duration
                from engine.shorts_selector import (
                    pick_top_n_engaging_windows,
                )
                from engine.transcripts import generate_transcript
                # Sep 22 2026: the multilingual sweep already Whispered this
                # track for the spoken-text gate — reuse its JSON.
                from engine.multilingual import track_transcript_path
                _reuse = track_transcript_path(
                    PROJECT_ROOT / config.episode.output_dir, episode_num, lang.code)
                if _reuse is not None:
                    tr_json = _reuse
                else:
                    tr = generate_transcript(
                        audio, tmp, f"{lang.code}_ep{episode_num:03d}",
                        language=lang.whisper_language)
                    if tr and tr.json_path.exists():
                        tr_json = tr.json_path
                # Dec 26 2026: the Shorts (window choice, titles, burned-in
                # captions) read the transcript as the script spells it, like
                # the long-form track. They used Whisper's own words, and
                # titles shipped «…стоит 1990 долларов» for $29,990 and a
                # president's name nobody has.
                if tr_json is not None:
                    from engine.multilingual import (
                        dub_caption_transcript, track_script_text)
                    _dub_script = track_script_text(
                        PROJECT_ROOT / config.episode.output_dir, episode_num, lang.code) or ""
                    tr_json = dub_caption_transcript(
                        config, tr_json, episode_num, lang.code, tmp)
                if tr_json is not None:
                    total_dur = get_audio_duration(audio) or 0.0
                    windows = pick_top_n_engaging_windows(
                        tr_json, n=n_shorts,
                        audio_offset=base_offset,
                        audio_duration=total_dur,
                        window_duration=short_dur,
                        min_start_final=base_offset,
                        fill_to_n=True)
            except Exception as exc:  # noqa: BLE001
                logger.warning("lang_dub[%s]: transcript/selection failed "
                               "(%s) — voice-start short without captions",
                               lang.code, exc)

            # Caption track on the dub long-form (Aug 2026 parity): the
            # Whisper transcript exists in-process — one captions.insert
            # gives the dub a CC button, auto-translate into 100+
            # locales, and caption search indexing. Best-effort.
            if tr_json is not None and result.get("long_url"):
                try:
                    from engine.captions import transcript_to_srt
                    from engine.youtube import upload_caption_track
                    _srt = tmp / f"{lang.code}_ep{episode_num:03d}_long.srt"
                    transcript_to_srt(
                        tr_json, _srt, audio_offset_seconds=base_offset)
                    if _srt.exists() and _srt.stat().st_size > 0:
                        _cc_ok = upload_caption_track(
                            credentials=creds, video_id=long_video_id,
                            srt_path=_srt,
                            language=lang.default_language,
                            name=(lang.caption_track_name
                                  or lang.default_language.upper()))
                        result["caption_track_uploaded"] = bool(_cc_ok)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("lang_dub[%s]: caption-track upload "
                                   "failed (%s) — ships without CC",
                                   lang.code, exc)

            # Hook-first (July 31 2026 operator directive, all channels):
            # Short #1 is the dub's opening hook sequence — same rule as
            # the EN + RU paths (the dub track translates the same
            # cold-open script, so t~=0 is the hook here too).
            if bool(getattr(yt, "shorts_first_is_hook", True)):
                from engine.shorts_selector import hook_first_windows
                windows = hook_first_windows(
                    list(windows or []), n=max(1, n_shorts),
                    hook_start=base_offset, window_duration=short_dur,
                )

            if windows:
                short_plan = [
                    (w.start_seconds, (w.opening_text or "").strip(),
                     ("hook_open" if w.score == float("inf")
                      else "qualified" if getattr(w, "qualified", True)
                      else "filled"))
                    for w in windows[:n_shorts]
                ]
            else:
                short_plan = [(base_offset, "", "legacy_fallback")]
            # Each window's spoken text, aligned with short_plan (Oct 3 2026).
            short_window_texts = [
                (getattr(w, "window_text", "") or "").strip()
                for w in (windows or [])[:len(short_plan)]
            ] if windows else [""]

            end_card_png = None
            try:
                from engine.publisher import generate_shorts_end_card
                _site_panel = None
                if bool(getattr(yt, "shorts_end_card_site_panel", True)):
                    try:
                        from engine.promo_card import short_site_panel
                        _site_panel = short_site_panel(
                            config.slug, lang.channel)
                    except Exception:  # noqa: BLE001 — best-effort
                        _site_panel = None
                ec = tmp / f"{lang.code}_endcard_ep{episode_num:03d}.png"
                generate_shorts_end_card(
                    cover, ec, show_name=config.name,
                    main_text=lang.end_card_main,
                    sub_text=lang.end_card_sub,
                    site_image_path=_site_panel)
                if ec.exists():
                    end_card_png = ec
            except Exception as exc:  # noqa: BLE001
                logger.warning("lang_dub[%s]: end-card failed (%s)",
                               lang.code, exc)

            # Staggered Shorts (Aug 2026): Short #1 publishes now; later
            # Shorts upload private with publishAt at this language
            # audience's evening slots. Failure = legacy publish-all-now.
            _stagger_times: list = []
            if len(short_plan) > 1 and bool(
                getattr(yt, "shorts_stagger_enabled", False)
            ):
                try:
                    from engine.shorts_stagger import (
                        resolve_slot_hours,
                        stagger_publish_times,
                    )
                    import datetime as _sdt
                    _stagger_times = stagger_publish_times(
                        _sdt.datetime.now(_sdt.timezone.utc),
                        len(short_plan) - 1,
                        slot_hours=resolve_slot_hours(yt, lang.channel),
                    )
                    logger.info(
                        "lang_dub[%s]: Shorts stagger — #1 now, %d scheduled "
                        "at %s", lang.code, len(_stagger_times),
                        ", ".join(t.strftime("%Y-%m-%dT%H:%MZ")
                                  for t in _stagger_times))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("lang_dub[%s]: stagger scheduling failed "
                                   "— all Shorts publish immediately: %s",
                                   lang.code, exc)
                    _stagger_times = []

            short_urls_out: List[str] = []
            # Dec 28 2026: a Short that tells another story than the hook gets
            # pictures of its own (engine/dub_shorts.py), and what they cost.
            from engine.dub_shorts import DubSpend, episode_headlines, short_visuals
            _spend = DubSpend.start(config, episode_num)
            _headlines = episode_headlines(
                PROJECT_ROOT / config.episode.output_dir, episode_num)
            # Oct 28 2026: the dub's own Whisper words, so each Short ends on
            # its last full sentence like the EN Shorts (a fixed 35 s cut
            # mid-word before).
            _dub_words: list = []
            if tr_json is not None:
                try:
                    from engine.visual_reuse import load_transcript_words
                    _dub_words = load_transcript_words(tr_json)
                except Exception:  # noqa: BLE001 — best-effort
                    _dub_words = []
            for short_idx, (start_offset, opening_text,
                            window_label) in enumerate(short_plan):
                try:
                    suffix = "" if short_idx == 0 else f"_{short_idx + 1}"
                    short_mp4 = (tmp / f"{lang.code}_short_ep"
                                       f"{episode_num:03d}{suffix}.mp4")
                    # Nov 1 2026: the hook Short skips the translated map
                    # (engine/short_furniture.py, youtube.shorts_skip_map);
                    # every other Short, and any failure, reads the track.
                    from engine.short_furniture import dub_short_source
                    _src_audio, _src_tx, _src_words = dub_short_source(
                        yt, short_idx, window_label, audio, tr_json, _dub_words,
                        PROJECT_ROOT / config.episode.output_dir, episode_num,
                        lang.code, tmp / f"{lang.code}_short_source{suffix}",
                        result)
                    _map_cut_s = (result.get("shorts_map_cut_s")
                                  if _src_audio is not audio else None)
                    from engine.shorts_selector import end_on_sentence
                    this_dur = end_on_sentence(
                        _src_words, start_offset, short_dur, audio_offset_s=0.0)

                    _window_body = ""
                    if short_idx == 0 or not opening_text:
                        st = _short_title(title, lang)
                        if short_idx > 0:
                            st = _second_short_title(title, lang)
                    else:
                        # Aug 2026: window openings are mid-sentence slices
                        # by construction — ask Grok for a complete headline
                        # from the excerpt first (never-invent, same-language
                        # validated); any failure keeps the legacy
                        # clause-trim. Title-only metadata.
                        # Oct 3 2026: written from the window's speech,
                        # and never a fragment — the episode headline with
                        # the language's second-Short tail stands in.
                        _limit = min(70, _YT_TITLE_MAX - len(_SHORTS_SUFFIX))
                        _wtext = (short_window_texts[short_idx]
                                  if short_idx < len(short_window_texts)
                                  else "")
                        body = _window_short_headline(
                            _wtext, opening_text, lang.code, _limit,
                            script=_dub_script)
                        if body:
                            _window_body = body
                            st = f"{body}{_SHORTS_SUFFIX}".strip()
                        else:
                            st = _second_short_title(title, lang)
                    # Oct 28 2026: the 0-3 s on-screen headline is the
                    # SHORT's story; a window Short no longer opens on the
                    # episode's lead headline over another story's audio.
                    _overlay = title if short_idx == 0 else (_window_body or None)

                    ass_path = None
                    if _src_tx is not None:
                        try:
                            from engine.captions import (
                                transcript_to_ass_window,
                            )
                            cand = (tmp / f"{lang.code}_short_ep"
                                          f"{episode_num:03d}{suffix}.ass")
                            transcript_to_ass_window(
                                _src_tx, cand,
                                window_start_seconds=start_offset,
                                window_duration_seconds=this_dur,
                                audio_offset_seconds=0.0)
                            if (cand.exists() and cand.stat().st_size > 0
                                    and "Dialogue:" in cand.read_text(
                                        encoding="utf-8",
                                        errors="replace")):
                                ass_path = cand
                                result["short_captions"] = "ass"
                        except Exception as exc:  # noqa: BLE001
                            logger.warning(
                                "lang_dub[%s]: captions failed for short "
                                "%d (%s)", lang.code, short_idx + 1, exc)

                    # The pictures (engine/dub_shorts.py). The hook Short is
                    # shown with the EN hook Short's own, clips included (Nov
                    # 29 2026, no model cost), and records the same arm;
                    # every other Short with pictures of its own story.
                    _visuals = short_visuals(
                        config, episode_num, short_idx=short_idx,
                        window_label=window_label, lang=lang.code,
                        words=_src_words, start_s=start_offset,
                        duration_s=this_dur, scenes=short_scenes,
                        entries=short_entries, work_dir=tmp, cover=cover,
                        headline=(_overlay or opening_text or ""),
                        headlines=_headlines, spend=_spend,
                        wide=_thumb_scenes[:1])
                    _motion_variant = _visuals.variant
                    build_short_video(
                        _src_audio, cover, short_mp4,
                        start_offset=start_offset,
                        duration=this_dur,
                        hook=_overlay,
                        show_name=config.name,
                        subtitles_path=ass_path,
                        end_card=True,
                        end_card_main_text=lang.end_card_main,
                        end_card_sub_text=lang.end_card_sub,
                        end_card_image_path=end_card_png,
                        **_visuals.render)
                    if _motion_variant:
                        result["hook_short_motion"] = _motion_variant

                    _publish_at = (
                        _stagger_times[short_idx - 1]
                        if short_idx >= 1
                        and (short_idx - 1) < len(_stagger_times)
                        else None
                    )
                    # Custom Short thumbnail (Aug 2026 parity with EN):
                    # otherwise YouTube auto-picks a frame, frequently a
                    # mid-crossfade blur on a slideshow render. Made from the
                    # Short's own first picture.
                    _short_thumb = None
                    if _visuals.thumbnail is not None:
                        try:
                            from engine.publisher import (
                                generate_shorts_thumbnail,
                            )
                            _cand = (tmp / f"{lang.code}_short"
                                     f"{short_idx + 1}_thumb.jpg")
                            # Oct 28 2026: the call was missing the episode
                            # number and date, raised TypeError into the except
                            # below, and no dub Short ever got this thumbnail.
                            generate_shorts_thumbnail(
                                _visuals.thumbnail,
                                episode_num=episode_num, date_str=date_str,
                                output_path=_cand,
                                hook=_overlay or title,
                                show_name=config.name)
                            if _cand.exists():
                                _short_thumb = _cand
                        except Exception as exc:  # noqa: BLE001
                            logger.warning("lang_dub[%s]: Short %d thumbnail "
                                           "failed (%s)", lang.code,
                                           short_idx + 1, exc)
                            _short_thumb = None
                    sup = upload_video(
                        short_mp4, credentials=creds,
                        title=st,
                        description=_long_description(
                            config, desc, lang, episode_num=episode_num,
                            kind="short", real_photos=_visuals.photo_credits),
                        tags=_dub_tags(config, opening_text or title),
                        category_id=int(getattr(yt, "category_id", 28)),
                        default_language=lang.default_language,
                        privacy_status=getattr(yt, "privacy_status",
                                               "public"),
                        thumbnail_path=_short_thumb,
                        publish_at=_publish_at)
                    short_urls_out.append(sup.watch_url)
                    record_video(
                        video_id=sup.video_id, show_slug=config.slug,
                        episode=episode_num, kind="short", title=st,
                        # Scheduled Shorts go public at publishAt — record
                        # that date so policy vpd math stays honest.
                        hook=title,
                        published=(f"{_publish_at:%Y-%m-%d}"
                                   if _publish_at else date_str),
                        watch_url=sup.watch_url,
                        channel=lang.channel, window=window_label,
                        map_cut_s=_map_cut_s,
                        variant=_motion_variant,
                        pictures=_visuals.pictures,
                        photos=_visuals.photos,
                        index_path=idx_path)
                    # Shorts never join the podcast playlist (YouTube
                    # Music ingests it as the show's podcast) — same fix
                    # as the EN + RU paths, Aug 2026.
                    # Funnel comment — only when a language long exists
                    # this run (never link a different-language video).
                    if long_url and bool(getattr(yt, "auto_comment", True)):
                        try:
                            _cmt_text = lang.comment_full_episode.format(
                                url=long_url)
                            if _publish_at is not None:
                                # Can't comment on a private (scheduled)
                                # video — queue for the post-publish sweep.
                                from engine.shorts_stagger import (
                                    queue_comment,
                                )
                                queue_comment(
                                    PROJECT_ROOT
                                    / config.episode.output_dir,
                                    video_id=sup.video_id,
                                    channel=lang.channel,
                                    text=_cmt_text,
                                    publish_at=_publish_at)
                            else:
                                post_video_comment(
                                    credentials=creds,
                                    video_id=sup.video_id,
                                    text=_cmt_text)
                        except Exception:  # noqa: BLE001
                            pass
                    result["status"] = "done"
                except Exception as exc:  # noqa: BLE001
                    logger.warning("lang_dub[%s]: Short %d failed Ep%s "
                                   "(non-fatal): %s", lang.code,
                                   short_idx + 1, episode_num, exc)
                    result["short_error"] = str(exc)

            _spend.save(PROJECT_ROOT / config.episode.output_dir, date_str,
                        episode_num)
            if short_urls_out:
                result["short_url"] = short_urls_out[0]
                result["short_urls"] = short_urls_out

    return result
