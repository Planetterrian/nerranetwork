"""Pipeline orchestration helpers (May 2026 review - Item 1).

Item 1 (Code Quality & Maintainability) — Pipeline Phase Extraction
==================================================================

This module now serves as the official home for extracted phases from
the former run_show.py monolith.

Completed as part of finishing Item 1:
- Centralized show discovery
- Recursive _deep_merge
- Phase boundaries established in run_show.py
- First extractions moved into this module

Major phases (as of this commit):
- Generation Phase      → run_generation_phase (skeleton)
- Publish Phase         → run_publish_phase

Remaining work for full extraction is now much smaller and can be done
incrementally in follow-up PRs.
"""

from __future__ import annotations

import datetime
import logging
import time
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# Placeholder for future phase result types
PublishResult = Dict[str, Any]


# ---------------------------------------------------------------------------
# Missing-closing guard helpers (June 10 2026; hardened July 2026)
# ---------------------------------------------------------------------------

# Common contractions the LLM expands/collapses when it lightly rewrites the
# supplied closing block. The July 2026 network editorial pass found the
# June-10 missing-closing guard comparing the closing's first-5-words
# signature LITERALLY ("and that's a wrap! if"): the LLM de-contracts to
# "And that is a wrap!", the literal check misses, and the guard appends the
# ENTIRE closing again — 5 of 15 MAB episodes shipped the closing spoken
# twice (Ep075/076/077/079/084, Whisper-confirmed).
_CLOSING_CONTRACTIONS = {
    "that's": "that is",
    "it's": "it is",
    "we're": "we are",
    "you're": "you are",
    "they're": "they are",
    "i'm": "i am",
    "we've": "we have",
    "you've": "you have",
    "i've": "i have",
    "we'll": "we will",
    "you'll": "you will",
    "i'll": "i will",
    "here's": "here is",
    "there's": "there is",
    "what's": "what is",
    "let's": "let us",
    "don't": "do not",
    "doesn't": "does not",
    "didn't": "did not",
    "isn't": "is not",
    "aren't": "are not",
    "wasn't": "was not",
    "won't": "will not",
    "can't": "cannot",
}


def _normalize_closing_text(text: str) -> str:
    """Normalize text for closing-signature comparison.

    Lowercases, expands common contractions (so "that's" == "that is"),
    strips punctuation, and collapses whitespace — the three drift classes
    (contraction, punctuation, casing) the LLM applies when it "quotes"
    the supplied closing block.
    """
    text = text.lower().replace("’", "'")
    for contraction, expanded in _CLOSING_CONTRACTIONS.items():
        text = re.sub(r"\b" + re.escape(contraction) + r"\b", expanded, text)
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def closing_block_present(
    podcast_script: str,
    closing_block: str,
    *,
    sig_words: int = 10,
    threshold: float = 0.8,
) -> bool:
    """True when the supplied closing block already appears in the script tail.

    Fuzzy by design: both sides are normalized (lowercase, contractions
    expanded, punctuation stripped) and the closing's first *sig_words*
    tokens must reach *threshold* token-overlap with some same-length
    window of the script's tail. A genuinely absent closing (PT Ep081/084
    class) stays below the threshold and the caller appends the block;
    a lightly rewritten closing ("And that is a wrap!" for "And that's a
    wrap!") counts as present so the guard never double-appends (MAB
    Ep075-084 class).
    """
    if not closing_block or not podcast_script:
        return False
    # Drop a leading "Host:"-style speaker prefix from the closing.
    closing = re.sub(r"^\s*\w+:\s*", "", closing_block.strip())
    sig_tokens = _normalize_closing_text(closing).split()[:sig_words]
    if not sig_tokens:
        return True  # nothing meaningful to check — treat as present
    tail = podcast_script[-max(len(podcast_script) // 4, 600):]
    tail_tokens = _normalize_closing_text(tail).split()
    if not tail_tokens:
        return False
    # Fast path: exact normalized containment.
    if " ".join(sig_tokens) in " ".join(tail_tokens):
        return True
    n = len(sig_tokens)
    sig_counts = Counter(sig_tokens)
    windows = (
        [tail_tokens]
        if len(tail_tokens) < n
        else [tail_tokens[i:i + n] for i in range(len(tail_tokens) - n + 1)]
    )
    for window in windows:
        overlap = sum((sig_counts & Counter(window)).values())
        if overlap / n >= threshold:
            return True
    return False


def trim_partial_closing(podcast_script: str, closing_block: str,
                         *, min_tokens: int = 3) -> str:
    """Drop a final line that is only the OPENING of the supplied closing.

    Oct 12 2026 (MIT Ep198): the model wrote the closing's first sentence,
    emitted a stop token and ended. The presence check (correctly) found
    no closing, the guard appended the whole block, and "That's Modern
    Investing Techniques for today." aired twice. A last line whose
    normalized tokens are a prefix of the closing's is that half-written
    closing; it goes, and the caller appends the block once.
    """
    if not podcast_script or not closing_block:
        return podcast_script
    closing = re.sub(r"^\s*\w+:\s*", "", closing_block.strip())
    closing_tokens = _normalize_closing_text(closing).split()
    body = podcast_script.rstrip()
    head, sep, last = body.rpartition("\n")
    last_tokens = _normalize_closing_text(
        re.sub(r"^\s*\w+:\s*", "", last)).split()
    if (len(last_tokens) >= min_tokens
            and len(last_tokens) < len(closing_tokens)
            and closing_tokens[:len(last_tokens)] == last_tokens):
        return head.rstrip() if sep else ""
    return podcast_script


def record_youtube_outcomes(
    metrics: Any,
    youtube_urls: Dict[str, Any],
    publish_duration_s: float,
    *,
    config: Any,
) -> None:
    """Record YouTube publishing outcomes + related metrics.

    This was previously an inline block inside run_show.py after
    _publish_youtube. Extracted here as the first small step toward
    phase extraction (item 1 of the review plan).

    Kept as a free function for now so the call site in run_show.py
    stays simple while we decide on the right class-based phase API.
    """
    try:
        metrics.record("youtube_publish_duration_s", round(publish_duration_s, 2))
        metrics.record("youtube_long_form_uploaded", bool(youtube_urls.get("long_url")))
        metrics.record("youtube_short_uploaded", bool(youtube_urls.get("short_url")))
        metrics.record(
            "youtube_enabled",
            bool(getattr(getattr(config, "youtube", None), "enabled", False)),
        )

        if youtube_urls.get("long_error"):
            metrics.record("youtube_long_error", youtube_urls["long_error"])
        if youtube_urls.get("short_error"):
            metrics.record("youtube_short_error", youtube_urls["short_error"])

        # Optimized title + its A/B candidates (June 2026). Persisted so the
        # operator's Studio "Test & Compare" variants survive past the
        # Actions log (previously they existed nowhere else).
        # East-coast release schedule (Oct 17 2026): when the long-form and
        # the hook Short go PUBLIC (UTC), absent = published at upload.
        # engine/release_schedule.py owns the slots; these say what shipped.
        # Oct 18 2026: the muted loops the homepage's Shorts reel plays.
        if youtube_urls.get("short_preview_urls"):
            metrics.record("short_previews_uploaded",
                           len(youtube_urls["short_preview_urls"]))
        # Dec 20 2026: the network's own copies of the Shorts, which the
        # Nerra app plays (engine/short_copy.py). Read from the run's log.
        if youtube_urls.get("short_copy_urls"):
            metrics.record("short_copies_uploaded",
                           len(youtube_urls["short_copy_urls"]))
        if youtube_urls.get("long_copy_url"):
            metrics.record("long_copy_uploaded", 1)
        for key in ("long_publish_at", "short_publish_at"):
            if youtube_urls.get(key):
                metrics.record(f"youtube_{key}", str(youtube_urls[key]))
        if youtube_urls.get("youtube_title"):
            metrics.record("youtube_title", str(youtube_urls["youtube_title"]))
        if youtube_urls.get("youtube_title_variants"):
            metrics.record("youtube_title_variants", list(youtube_urls["youtube_title_variants"]))

        # Nov 29 2026: title candidates dropped for a share move the quote
        # contradicts (engine/price_moves.py). Consumer: the register entry
        # hook-price-move-2026-11-29.
        if youtube_urls.get("youtube_title_price_move_dropped"):
            metrics.record("youtube_title_price_move_dropped",
                           int(youtube_urls["youtube_title_price_move_dropped"]))
        if youtube_urls.get("youtube_title_repeat_demoted"):
            metrics.record("youtube_title_repeat_demoted",
                           int(youtube_urls["youtube_title_repeat_demoted"]))

        # Rich YouTube feature metrics (May 2026 improvements observability)
        metrics.record("pexels_photos_filtered", int(youtube_urls.get("pexels_photos_filtered", 0) or 0))
        metrics.record("grok_image_cost_usd", float(youtube_urls.get("grok_image_cost_usd", 0.0) or 0.0))
        metrics.record("grok_images_generated", int(youtube_urls.get("grok_images_generated", 0) or 0))
        # Delivered source resolution (Sep 3 2026): run_show sets these
        # from the real image bytes; this allowlist is the only way a
        # result key reaches the metrics file, so a key missing here is a
        # metric that never existed (grok_image_px_max shipped 09-03 and
        # recorded nothing for six days).
        for key in ("grok_image_px_max", "grok_image_px_min", "grok_image_light"):
            if youtube_urls.get(key) is not None:
                metrics.record(key, int(youtube_urls[key]))
        # Long-form render cost and the budget guard that skips it (Sep 11
        # 2026, Tesla Ep602). Same allowlist rule as above: a key missing
        # here is a metric that never existed. `long_form_render_duration_s`
        # is what makes LONG_FORM_RENDER_BUDGET_SECONDS tunable from the
        # distribution instead of from a single orphaned episode.
        if youtube_urls.get("long_form_render_duration_s") is not None:
            metrics.record("long_form_render_duration_s",
                           float(youtube_urls["long_form_render_duration_s"]))
        # Oct 15 2026: the time the guard estimated the render would need
        # (audio x the measured ratio, never under the floor), recorded on
        # every episode that reached the guard so the ratio stays measurable.
        if youtube_urls.get("long_form_render_need_s") is not None:
            metrics.record("long_form_render_need_s",
                           float(youtube_urls["long_form_render_need_s"]))
        if youtube_urls.get("long_form_skipped_budget"):
            metrics.record("long_form_skipped_budget", True)
            metrics.record("long_form_render_budget_s",
                           float(youtube_urls.get("long_form_render_budget_s") or 0.0))
        if youtube_urls.get("fact_cards_rendered") is not None:
            metrics.record("fact_cards_rendered", int(youtube_urls["fact_cards_rendered"]))
        for _k in ("fact_card_labels_model", "fact_card_labels_dropped"):
            if youtube_urls.get(_k) is not None:
                metrics.record(_k, int(youtube_urls[_k]))
        # Sep 22 2026 — Shorts fact cards + punch frame (a result key is
        # not a metric until it is here).
        if youtube_urls.get("shorts_fact_cards_rendered") is not None:
            metrics.record("shorts_fact_cards_rendered",
                           int(youtube_urls["shorts_fact_cards_rendered"]))
        if youtube_urls.get("shorts_map_cut_s") is not None:
            metrics.record("shorts_map_cut_s", float(youtube_urls["shorts_map_cut_s"]))
        # Nov 24 2026 — the long-form map A/B (a result key is not a metric
        # until it is here).
        if youtube_urls.get("long_form_map_arm"):
            metrics.record("long_form_map_arm", str(youtube_urls["long_form_map_arm"]))
        if youtube_urls.get("long_form_map_cut_s") is not None:
            metrics.record("long_form_map_cut_s",
                           float(youtube_urls["long_form_map_cut_s"]))
        if youtube_urls.get("shorts_identity_arm"):
            metrics.record("shorts_identity_arm", str(youtube_urls["shorts_identity_arm"]))
        if youtube_urls.get("shorts_identity_cut_s") is not None:
            metrics.record("shorts_identity_cut_s", float(youtube_urls["shorts_identity_cut_s"]))
        if youtube_urls.get("shorts_subscribe_pill_arm"):
            metrics.record("shorts_subscribe_pill_arm",
                           str(youtube_urls["shorts_subscribe_pill_arm"]))
        if youtube_urls.get("shorts_subscribe_pill_rendered") is not None:
            metrics.record("shorts_subscribe_pill_rendered",
                           bool(youtube_urls["shorts_subscribe_pill_rendered"]))
        # Nov 8 2026 — the long-form's "Coming up" card and subscribe pill,
        # and which copy of the hook Short went to X.
        if youtube_urls.get("long_form_rundown_items") is not None:
            metrics.record("long_form_rundown_items",
                           int(youtube_urls["long_form_rundown_items"]))
        if youtube_urls.get("long_form_rundown_absent"):
            metrics.record("long_form_rundown_absent",
                           str(youtube_urls["long_form_rundown_absent"]))
        if youtube_urls.get("long_form_subscribe_pills") is not None:
            metrics.record("long_form_subscribe_pills",
                           int(youtube_urls["long_form_subscribe_pills"]))
        if youtube_urls.get("x_clip_variant"):
            metrics.record("x_clip_variant", str(youtube_urls["x_clip_variant"]))
        if youtube_urls.get("shorts_punch_frame_rendered") is not None:
            metrics.record("shorts_punch_frame_rendered",
                           bool(youtube_urls["shorts_punch_frame_rendered"]))
        # Sep 22 2026 — the retention flywheel's audience note reached the
        # scene-brief prompt this episode.
        if youtube_urls.get("scene_brief_style_feedback"):
            metrics.record("scene_brief_style_feedback", True)
        metrics.record("image_provider", youtube_urls.get("image_provider", "pexels"))
        metrics.record("gallery_attempted", int(youtube_urls.get("gallery_attempted", 0) or 0))
        metrics.record("gallery_uploaded", int(youtube_urls.get("gallery_uploaded", 0) or 0))
        if youtube_urls.get("gallery_skipped_reason"):
            metrics.record("gallery_skipped_reason", youtube_urls["gallery_skipped_reason"])

        # Smart Shorts selector + multi-Shorts (May 2026)
        if "shorts_start_mode_resolved" in youtube_urls:
            metrics.record("shorts_start_mode_resolved", str(youtube_urls["shorts_start_mode_resolved"]))
        # Default 0, not 1 (Aug 27 2026): YouTube-disabled shows (dp_pod,
        # offshore_north) return an empty publish result, and the old
        # default recorded a phantom "1 Short requested / 0 uploaded"
        # every episode — polluting the multi-Shorts hit-rate the
        # dashboard plots. No key = nothing was requested.
        metrics.record("shorts_count_requested", int(youtube_urls.get("shorts_count_requested", 0) or 0))
        metrics.record("shorts_count_uploaded", int(youtube_urls.get("shorts_count_uploaded", 0) or 0))
        if "shorts_start_offset" in youtube_urls:
            metrics.record("shorts_start_offset", float(youtube_urls["shorts_start_offset"]))
        if youtube_urls.get("shorts_start_offsets"):
            metrics.record("shorts_start_offsets", youtube_urls["shorts_start_offsets"])
        if youtube_urls.get("shorts_selector_scores"):
            metrics.record("shorts_selector_scores", youtube_urls["shorts_selector_scores"])

        # July 18 2026 growth pass observability (recorder previously
        # dropped these three result keys — the fill/punch/comment layers
        # were shipping invisibly): per-Short fill modes
        # (qualified|filled|legacy_fallback), the thumbnail punch text
        # actually used, and how many auto-comments posted.
        if youtube_urls.get("shorts_fill_modes"):
            metrics.record("shorts_fill_modes", list(youtube_urls["shorts_fill_modes"]))
        if youtube_urls.get("short_durations"):
            metrics.record("short_durations", list(youtube_urls["short_durations"]))
        if youtube_urls.get("thumbnail_punch_text"):
            metrics.record("thumbnail_punch_text", str(youtube_urls["thumbnail_punch_text"]))
        # Nov 29 2026: the thumbnail A/B arm and its subject line
        # (engine/thumbnail_v2.py).
        # Dec 1 2026 — the long-form story-body arm (engine/story_body.py).
        for key in ("long_form_story_body", "long_form_story_body_reason",
                    "long_form_story_shots", "long_form_story_stories",
                    "long_form_story_briefs_model", "long_form_story_slots",
                    "long_form_story_labels", "caption_names_respelled",
                    # Dec 29 2026 (engine/story_library.py): the older
                    # pictures a long-form shows beside the day's four.
                    "long_form_library_body", "long_form_library_body_reason",
                    "long_form_library_pictures",
                    # Dec 30 2026 (engine/short_library.py): the same in a
                    # hook Short that buys no pictures of its own.
                    "shorts_library_pictures"):
            if youtube_urls.get(key) is not None:
                metrics.record(key, youtube_urls[key])
        if youtube_urls.get("thumbnail_design"):
            metrics.record("thumbnail_design", str(youtube_urls["thumbnail_design"]))
        if youtube_urls.get("thumbnail_subject_text"):
            metrics.record("thumbnail_subject_text",
                           str(youtube_urls["thumbnail_subject_text"]))
        # Dec 1 2026: the YouTube release arm (slot | upload) while the A/B
        # runs (engine.release_schedule.youtube_release_for).
        if youtube_urls.get("youtube_release_arm"):
            metrics.record("youtube_release_arm", str(youtube_urls["youtube_release_arm"]))
        if youtube_urls.get("yt_comments_posted"):
            metrics.record("yt_comments_posted", int(youtube_urls["yt_comments_posted"]))
        # Oct 18 2026: a comment on a still-private video is QUEUED for the
        # sweep; the count was set on the result and recorded nowhere.
        if youtube_urls.get("yt_comments_queued"):
            metrics.record("yt_comments_queued", int(youtube_urls["yt_comments_queued"]))

        # Video podcast (July 2026 pilot). The hosted MP4's real byte size
        # is the only honest input to the R2 storage-cost projection — the
        # long-form render is a mostly-static slideshow, so its bitrate
        # can't be assumed from the encoder settings alone. Recorded per
        # episode so the projection is measured, never guessed.
        if youtube_urls.get("video_podcast"):
            _vp = youtube_urls["video_podcast"]
            metrics.record("video_podcast_uploaded", True)
            metrics.record("video_podcast_bytes", int(_vp.get("bytes", 0) or 0))
        # Sep 22 2026: a policy shorts-only day still renders the long-form
        # for the video feed (no YouTube upload) — that is the signal worth
        # recording; the never-written ``video_podcast_skipped`` is gone.
        if youtube_urls.get("video_podcast_render_only"):
            metrics.record("video_podcast_render_only", True)
        # Oct 17 2026: an episode too long for X's 20-minute post limit
        # gets no full-episode reply (x_long_form_reply is the outcome).
        if youtube_urls.get("x_long_skipped"):
            metrics.record("x_long_skipped", youtube_urls["x_long_skipped"])

        # Thumbnail + hook overlay autofit decisions (for drift monitoring)
        if "thumbnail_autofit_font_size" in youtube_urls:
            metrics.record("thumbnail_autofit_font_size", int(youtube_urls["thumbnail_autofit_font_size"]))
        if "hook_overlay_autofit_font_size" in youtube_urls:
            metrics.record("hook_overlay_autofit_font_size", int(youtube_urls["hook_overlay_autofit_font_size"]))

        # Caption generation mode for Shorts (per-word ASS vs legacy SRT)
        if "shorts_caption_mode" in youtube_urls:
            metrics.record("shorts_caption_mode", str(youtube_urls["shorts_caption_mode"]))
        # Long-form caption TRACK outcome (Sep 18 2026). Since Sep 9 the
        # uploaded track is the ONLY caption layer on long-form, and the
        # publish step had set these two keys on the result since July
        # without either being on this allowlist — so no episode ever
        # recorded a refusal (Omni View Ep179 shipped captionless on a
        # transient 403 and the metrics said nothing). Same class as
        # grok_image_px_max above: a result key is not a metric until it
        # is recorded here.
        if youtube_urls.get("caption_track_uploaded") is not None:
            metrics.record("caption_track_uploaded",
                           bool(youtube_urls["caption_track_uploaded"]))
        if youtube_urls.get("caption_track_error"):
            metrics.record("caption_track_error",
                           str(youtube_urls["caption_track_error"])[:300])

        # End card (CTA) generation
        metrics.record("shorts_end_card_enabled", bool(youtube_urls.get("shorts_end_card_enabled", True)))
        if youtube_urls.get("shorts_end_card_generated") is not None:
            metrics.record("shorts_end_card_generated", bool(youtube_urls["shorts_end_card_generated"]))

        # Visual reuse + chapter-aligned scenes (June 2026 — engine/visual_reuse).
        # visual_mode ∈ story_schedule | story_library | chapter_schedule |
        # uniform | cover | library_fallback | recap_pool; the counts let the dashboard plot how much of each
        # episode's imagery was fresh vs recycled from the gallery.
        if youtube_urls.get("visual_mode"):
            metrics.record("visual_mode", str(youtube_urls["visual_mode"]))
        # Visual-era counter (July 31 2026 render pass) — segments
        # retention analytics by render look, alongside visual_mode.
        if youtube_urls.get("render_look_version") is not None:
            metrics.record("render_look_version",
                           int(youtube_urls["render_look_version"]))
        # Long-form burn-in caption mode (per-word ASS vs SRT fallback);
        # present only when youtube.long_form_burn_in_captions is on.
        if youtube_urls.get("long_form_captions_path"):
            metrics.record("long_form_captions_path",
                           str(youtube_urls["long_form_captions_path"]))
        if youtube_urls.get("shorts_ab_windows_swapped") is not None:
            metrics.record("shorts_ab_windows_swapped",
                           bool(youtube_urls["shorts_ab_windows_swapped"]))
        if "scene_fresh_count" in youtube_urls:
            metrics.record("scene_fresh_count", int(youtube_urls.get("scene_fresh_count", 0) or 0))
        # Oct 2 2026 — the 9:16 set was skipped because nothing would
        # render it (no Short planned, no dub channel, no multi-platform).
        if youtube_urls.get("short_scenes_skipped_no_consumer"):
            metrics.record("short_scenes_skipped_no_consumer", True)
        # Oct 9 2026 — the dead-Shorts probe tier drew its (capped) count
        # of portrait scenes; the value is the count.
        if "short_scenes_probe_capped" in youtube_urls:
            metrics.record("short_scenes_probe_capped",
                           int(youtube_urls.get("short_scenes_probe_capped") or 0))
        if "scene_library_count" in youtube_urls:
            metrics.record("scene_library_count", int(youtube_urls.get("scene_library_count", 0) or 0))
        if "broll_clips_used" in youtube_urls:
            metrics.record("broll_clips_used", int(youtube_urls.get("broll_clips_used", 0) or 0))
        # Real-footage Shorts (Aug 2026): pool clips per Short, in upload
        # order — [2, 2] means both Shorts carried footage, [0, 0] means
        # the pool was missing/unfetchable and stills shipped.
        if "shorts_broll_counts" in youtube_urls:
            metrics.record("shorts_broll_counts",
                           list(youtube_urls.get("shorts_broll_counts") or []))
        # Sep 22 2026 — hook-Short motion retry: the arm that shipped and
        # what it cost (engine/hook_short_motion.py).
        if youtube_urls.get("hook_short_motion"):
            metrics.record("hook_short_motion", str(youtube_urls["hook_short_motion"]))
            metrics.record("hook_short_motion_cost_usd",
                           float(youtube_urls.get("hook_short_motion_cost_usd") or 0.0))
            if youtube_urls.get("hook_short_motion_reason"):
                metrics.record("hook_short_motion_reason",
                               str(youtube_urls["hook_short_motion_reason"]))
            # Nov 29 2026: which clip model the arm ran on (1.0 text to
            # video, or 1.5 animating the Short's own scene).
            if youtube_urls.get("hook_short_motion_model"):
                metrics.record("hook_short_motion_model",
                               str(youtube_urls["hook_short_motion_model"]))
            # Dec 28 2026: clips in the Short when it has more than the
            # opening one (variant full_motion).
            if youtube_urls.get("hook_short_motion_clips"):
                metrics.record("hook_short_motion_clips",
                               int(youtube_urls["hook_short_motion_clips"]))
        # Dec 28 2026 — the long-form's opening clip, the same way: the arm
        # that shipped and what it cost (engine/long_form_motion.py).
        if youtube_urls.get("long_form_motion"):
            metrics.record("long_form_motion", str(youtube_urls["long_form_motion"]))
            metrics.record("long_form_motion_cost_usd",
                           float(youtube_urls.get("long_form_motion_cost_usd") or 0.0))
            for key in ("long_form_motion_reason", "long_form_motion_model"):
                if youtube_urls.get(key):
                    metrics.record(key, str(youtube_urls[key]))
        # Dec 28 2026 — the hook Short's storyboard (engine/short_storyboard):
        # beats planned, pictures that arrived, and the shots cut from them.
        # Beats with no shots = planned, and shipped the old way. A Short that
        # buys no pictures (engine/short_from_long) counts the long video's
        # pictures it is shown in instead.
        for key in ("shorts_storyboard_beats", "shorts_storyboard_pictures",
                    "shorts_storyboard_shots", "shorts_long_pictures"):
            if youtube_urls.get(key) is not None:
                metrics.record(key, int(youtube_urls[key]))
        # Dec 28 2026 — the real photographs (engine/real_photos.py) that the
        # long-form and the hook Short show, by id. An empty list = looked,
        # and no story named anything in the library.
        for key in ("real_photos_long", "real_photos_short"):
            if youtube_urls.get(key) is not None:
                metrics.record(key, [str(i) for i in youtube_urls[key]])
        # Dec 28 2026 — the share of the long-form's cuts that repeat a frame.
        if youtube_urls.get("long_form_repeat_share") is not None:
            metrics.record("long_form_repeat_share",
                           float(youtube_urls["long_form_repeat_share"]))
        # Shorts-only scene saving (July 2026): 16:9 scenes are only worth
        # generating when a long-form video is actually produced.
        if "scene_long_form_produced" in youtube_urls:
            metrics.record("scene_long_form_produced",
                           bool(youtube_urls["scene_long_form_produced"]))
        if "scene_fresh_long_requested" in youtube_urls:
            metrics.record("scene_fresh_long_requested",
                           int(youtube_urls.get("scene_fresh_long_requested", 0) or 0))
        if youtube_urls.get("thumbnail_base"):
            metrics.record("thumbnail_base", str(youtube_urls["thumbnail_base"]))
        # Oct 18 2026: "scene" when the episode's share card was redrawn on
        # its own scene (engine/share_cards.py); absent = the art card stands.
        if youtube_urls.get("share_card"):
            metrics.record("share_card", str(youtube_urls["share_card"]))
        if youtube_urls.get("thumbnail_variant_urls"):
            metrics.record("thumbnail_variant_urls", list(youtube_urls["thumbnail_variant_urls"]))

        if youtube_urls.get("yt_long_form_hold"):
            # Dec 15 2026: the operator long-form hold applied to this run.
            metrics.record("yt_long_form_hold", True)
        # Adaptive publishing policy decision (July 2026 — engine/
        # youtube_policy). Present only when a policy entry actually applied
        # to this show; absent keys mean legacy YAML behavior ran.
        if "yt_policy_tier" in youtube_urls:
            metrics.record("yt_policy_tier", str(youtube_urls["yt_policy_tier"]))
            metrics.record("yt_policy_long_skipped", bool(youtube_urls.get("yt_policy_long_skipped")))
            # Sep 22 2026: the real value — a 0 (dead-Shorts tier, not the
            # probe day) used to be coerced to 1 and was invisible.
            _yps = youtube_urls.get("yt_policy_shorts")
            metrics.record("yt_policy_shorts", int(_yps) if _yps is not None else 1)
        if youtube_urls.get("yt_policy_shorts_skipped"):
            metrics.record("yt_policy_shorts_skipped", True)
    except Exception:
        # Never let metrics recording break a publish
        logger = __import__("logging").getLogger(__name__)
        logger.warning("record_youtube_outcomes failed (non-fatal)", exc_info=True)


def run_publish_phase(
    config: Any,
    *,
    episode_num: int,
    today: datetime.date,
    today_str: str,
    hook: str,
    digest_text: str,
    final_mp3: Path,
    digests_dir: Path,
    metrics: Any,
    args: Any,
    r2_audio_url: Optional[str] = None,
) -> Dict[str, Any]:
    """High-level publishing & distribution phase (post audio mix).

    This is the second major extraction step toward breaking up
    run_show.py (item 1 of the review plan).

    Responsibilities (will grow in follow-up extractions):
    - R2 upload + OP3 prefix
    - YouTube long-form + Shorts
    - Basic outcome recording

    Returns a dict with URLs and outcomes for downstream use
    (RSS, blog, X, etc.).
    """
    from engine.storage import upload_episode
    from engine.publisher import apply_op3_prefix

    outcomes: Dict[str, Any] = {}

    # R2 upload
    if final_mp3 and final_mp3.exists():
        r2_audio_url = upload_episode(final_mp3, config)
        if r2_audio_url:
            outcomes["r2_audio_url"] = r2_audio_url
        elif getattr(config.storage, "provider", None) == "r2":
            # Dec 8 2026: no credentials (a local or --test run) is not a
            # failed upload. Only a real failure is critical; run_show
            # refuses to write a feed item for it (``r2_upload_failed``
            # had no reader, so the feed fell back to a Pages URL that
            # 404s: MP3s under digests/ are never committed).
            from engine.storage import r2_credentials_present
            if r2_credentials_present(config):
                outcomes["r2_upload_failed"] = True
            else:
                outcomes["r2_credentials_missing"] = True

    # OP3 prefix
    rss_audio_url = outcomes.get("r2_audio_url")
    if getattr(config.analytics, "enabled", False) and rss_audio_url:
        rss_audio_url = apply_op3_prefix(rss_audio_url, config.analytics.prefix_url)
        outcomes["rss_audio_url"] = rss_audio_url

    return outcomes


# ---------------------------------------------------------------------------
# Generation Phase
# ---------------------------------------------------------------------------

def build_podcast_template_vars(
    config: Any,
    *,
    episode_num: int,
    today_str: str,
    effective_hook: str,
    extra_context: Optional[dict] = None,
    args: Any = None,
    template_vars: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Every variable the podcast prompt needs EXCEPT ``digest`` — the
    intro line, the closing block (with the network promo appended), the
    cold-open and delivery specs, the hook-failure defaults — merged over
    the caller's rich ``template_vars``.

    Extracted from run_generation_phase on Sep 12 2026 so combined
    generation can render the podcast prompt BEFORE the digest exists
    (run_show calls it with the PART-1 hook placeholder); the two-pass
    path calls it from run_generation_phase exactly as before. The
    returned dict also carries ``_pod_vars`` (the podcast-only subset)
    for the closing-block guard.
    """
    from engine.intros import (
        build_intro_line,
        build_closing_block,
        has_show_personality,
        build_cold_open_spec,
        build_delivery_spec,
        _maybe_append_youtube_cta,
        _RUSSIAN_SPOKEN_SHOWS,
    )

    extra_context = extra_context or {}
    template_vars = dict(template_vars or {})

    # YouTube handle for closing blocks
    _yt_handle = ""
    if getattr(config, "youtube", None) and getattr(config.youtube, "enabled", False):
        _yt_handle = (
            "@NerraRU" if getattr(config.youtube, "channel", "") == "ru" else "@NerraNetwork"
        )

    # Podcast script template vars (pod_vars are a subset used by the podcast prompt)
    pod_vars = {
        "hook": effective_hook,
        "date": today_str,
        "show_name": config.name,
        "episode_num": episode_num,
    }
    pod_vars.update(extra_context)

    if episode_num == 1:
        # The debut intro no longer carries the hook (Sep 23 2026): every
        # podcast prompt already opens on {hook} (the July 30 cold-open
        # pass), so the intro re-read it — MAG 7 Ep1 spoke its hook twice,
        # and the final dedup cut the repeat at "U.S." and aired that one
        # word as the episode's opening line.
        _slug = getattr(config, "slug", "") or (getattr(args, "show", "") if args is not None else "")
        if getattr(getattr(config, "tts", None), "dialogue_mode", False):
            # Dialogue shows (The DP Pod): the generic single-host Ep1 text
            # fights the dialogue prompt's speaker-label + exact-sign-off
            # rules — BOTH DP Pod Ep001 renders aired the truncated
            # "please subscribe..." literal from this block (run_show builds
            # its own pod_vars but never passes them into
            # run_generation_phase; THIS block is the live path). Debut with
            # a labeled intro from the personality's lead host + the
            # personality's own labeled closing (subscribe ask included,
            # ends with the exact sign-off).
            from engine.intros import get_show_host as _get_show_host
            _lead = _get_show_host(_slug)
            pod_vars.setdefault(
                "intro_line",
                f"{_lead}: Welcome to the very first episode of {config.name}! "
                f"Today is {today_str}.",
            )
            pod_vars.setdefault(
                "closing_block",
                build_closing_block(
                    _slug,
                    episode_num=episode_num,
                    today_str=today_str,
                    date=__import__("datetime").date.today(),
                    extra_context=extra_context,
                    youtube_channel_handle=_yt_handle,
                ),
            )
        elif has_show_personality(_slug):
            # Aug 2026: a show with its own personality debuts on ITS OWN
            # closing. The generic block below says "we'll see you TOMORROW
            # for episode two" and uses we/us/our — wrong on any weekly or
            # solo show, and it omits the show's fixed sign-off line, which
            # is what the Sign-Off chapter marker keys on. Offshore North
            # Ep1 (2026-08-18) shipped exactly that: a weekly, single-host
            # premiere promising a daily follow-up. The debut INTRO stays
            # generic on purpose ("the very first episode of…"), which the
            # per-show debut templates are written around.
            #
            # Sep 23 2026: on an AI-hosted show the debut line keeps the
            # personality's identity tail ("I'm Mira, the Nerra Network's AI
            # host."). The generic line had replaced the identity line, so
            # Vancouver and Collingwood Ep1 never said Mira's name until the
            # closing and disclosed the AI only because the model improvised
            # it — the plan requires the disclosure in the first 30 seconds.
            _ep1_intro = (
                f"Welcome to the very first episode of {config.name}! "
                f"Today is {today_str}."
            )
            if getattr(getattr(config, "publishing", None), "host_kind", "") == "ai":
                from engine.intros import _SHOW_PERSONALITIES
                _tail = str((_SHOW_PERSONALITIES.get(_slug) or {}).get("identity_tail") or "")
                if _tail:
                    _ep1_intro = f"{_ep1_intro} {_tail}"
            pod_vars.setdefault("intro_line", _ep1_intro)
            pod_vars.setdefault(
                "closing_block",
                build_closing_block(
                    _slug,
                    episode_num=episode_num,
                    today_str=today_str,
                    date=__import__("datetime").date.today(),
                    extra_context=extra_context,
                    youtube_channel_handle=_yt_handle,
                ),
            )
        else:
            pod_vars.setdefault(
                "intro_line",
                f"Welcome to the very first episode of {config.name}! "
                f"Today is {today_str}.",
            )
            _ep1_close = (
                f"That wraps up our very first episode of {config.name}! "
                f"If you enjoyed this, please subscribe on Apple Podcasts, "
                f"Spotify, or wherever you listen — and a rating or review "
                f"really helps new listeners find us. Thanks for joining us, "
                f"and we'll see you tomorrow for episode two."
            )
            # Route the YouTube call-out through the shared helper so the "@" is
            # stripped (no "at at" stutter) and the EN handle is split to the spaced
            # "Nerra Network" — matching every other episode's closing.
            _ep1_is_ru = getattr(config, "slug", "") in _RUSSIAN_SPOKEN_SHOWS
            _ep1_close = _maybe_append_youtube_cta(_ep1_close, _yt_handle, is_ru=_ep1_is_ru)
            pod_vars.setdefault("closing_block", _ep1_close)
    else:
        if args is not None:
            pod_vars.setdefault(
                "intro_line",
                build_intro_line(
                    args.show,
                    episode_num=episode_num,
                    today_str=today_str,
                    date=__import__("datetime").date.today(),
                    extra_context=extra_context,
                ),
            )
            pod_vars.setdefault(
                "closing_block",
                build_closing_block(
                    args.show,
                    episode_num=episode_num,
                    today_str=today_str,
                    date=__import__("datetime").date.today(),
                    extra_context=extra_context,
                    youtube_channel_handle=_yt_handle,
                ),
            )
        else:
            # Safe fallback when args not supplied
            pod_vars.setdefault("intro_line", f"Welcome back to {config.name}.")
            pod_vars.setdefault("closing_block", "Thanks for listening.")

    pod_vars.setdefault("tone_hint", "natural and conversational")
    pod_vars.setdefault("nerra_network_context", "")

    # Frame rotation memory (Sep 30 2026, engine/frame_memory.py): the
    # openers this show leaned on across its last scripts, as a ban list
    # for today. Opt-in per show (``frame_memory: true``); "" otherwise,
    # so a show that has not opted in renders the shared snippets
    # byte-identically. Best-effort — the module never raises.
    if getattr(config, "frame_memory", False):
        from engine.frame_memory import build_recent_frames_block, supplied_text_for
        pod_vars["recent_frames_block"] = build_recent_frames_block(
            config, exclude_contains=f"Ep{int(episode_num):03d}_",
            supplied_text=supplied_text_for(pod_vars, template_vars))
    pod_vars.setdefault("recent_frames_block", "")
    # Names to keep (Nov 1 2026, engine/names_to_keep.py): filled from the
    # finished digest in run_generation_phase; "" here so the combined path
    # (which renders before the digest exists) and every show that has not
    # opted in render the prompt without it.
    pod_vars.setdefault("names_to_keep_block", "")

    # Hook-failure safety. A memory show's pre-fetch hook normally injects
    # {narrative_memory_section} (and Привет, Русский! injects
    # {vocab_review_section}) through extra_context. If the hook fails to
    # load, the prompt still references the placeholder and
    # str.format_map raises — the same KeyError class that took the
    # network down on 2026-07-30. Degrade to an empty section instead.
    #
    # These defaults existed only in run_show.py's discarded pod_vars, so
    # the invariant was never actually enforced;
    # tests/test_memory_lake_expansion.py passed by counting occurrences
    # in that dead block. setdefault means a working hook is unaffected.
    pod_vars.setdefault("narrative_memory_section", "")
    pod_vars.setdefault("hook_context", "")
    pod_vars.setdefault("vocab_review_section", "")
    # Offshore North (Sep 19 2026): {campaign_status} in both prompts.
    pod_vars.setdefault("campaign_status", "")
    # Oct 30 2026: Offshore North's dated list of aired explainers.
    pod_vars.setdefault("recent_plain_sailing", "")
    # Nov 8 2026: Offshore North's dated list of past leads.
    pod_vars.setdefault("recent_leads", "")
    # Modern Investing (Oct 13 2026): {nasdaq_benchmark_line} in the
    # podcast prompt's Market Pulse; empty when the hook did not run.
    pod_vars.setdefault("nasdaq_benchmark_line", "")
    # The day a weekend episode's closes belong to (Dec 27 2026).
    pod_vars.setdefault("weekend_close_day", "Friday")
    # Tesla's bespoke memory module injects three placeholders of its own
    # (the generalized shows share {narrative_memory_section} above). A
    # tesla hook-load failure would KeyError the podcast prompt exactly
    # like the 2026-07-30 cold_open_spec outage — same guard, same
    # setdefault semantics (a working hook is untouched).
    pod_vars.setdefault("tesla_narrative_status_block", "")
    pod_vars.setdefault("tesla_performance_signals_block", "")
    pod_vars.setdefault("tesla_theme_context_block", "")

    # Cold-open + delivery specs (July 30 2026 retention pass). These were
    # wired into run_show.py's pod_vars — which, as the Ep1 comment above
    # records, is NOT the live path: run_show builds that dict and never
    # passes it into run_generation_phase. So all 14 podcast prompts gained
    # {cold_open_spec} and 17 gained {delivery_spec} while nothing supplied
    # either, and the next run of EVERY show died in load_prompt with
    # `KeyError: 'cold_open_spec'` (SpaceX Ep50, 2026-07-30 20:54 UTC — the
    # first show to tick over after the change merged).
    #
    # setdefault, not assignment: a show whose pre-fetch hook supplies its
    # own spec via extra_context keeps it.
    _spec_slug = getattr(config, "slug", "") or (
        getattr(args, "show", "") if args is not None else ""
    )
    _spec_is_ru = _spec_slug in _RUSSIAN_SPOKEN_SHOWS
    _reads = bool(getattr(config, "reading_copy", False))  # finished stories (Dec 30 2026)
    pod_vars.setdefault(
        "cold_open_spec", build_cold_open_spec(
            _spec_slug, is_ru=_spec_is_ru,
            narrative=bool(getattr(config, "narrative_mode", False)), reads_stories=_reads),
    )
    pod_vars.setdefault(
        "delivery_spec", build_delivery_spec(_spec_slug, is_ru=_spec_is_ru, reads_stories=_reads),
    )

    # Resolve the show slug once — Ask A (SpaceX) and the network promo
    # both need it, and Ask A must run BEFORE the promo so the spoken
    # order is: main close → Ask A → sister-show / network promo.
    _promo_date = datetime.date.today()
    _show_slug = getattr(config, "slug", "") or (
        getattr(args, "show", "") if args is not None else ""
    )

    # Dec 1 2026 (Patrick's pick 10a): ONE ask after the last story.
    # engine.closing_tail strips the closing's own asks and adds one that
    # rotates by date; None keeps the old tail (Russian, dialogue, off-roster).
    _one_ask = None
    if _show_slug:
        try:
            from engine.closing_tail import one_ask_closing
            from engine.sister_brands import spoken_read
            # Off unless a pairing sets spoken_every (a rehearsal listen first,
            # landmine #17). It stands in for the ask, never beside it.
            _one_ask = one_ask_closing(
                str(pod_vars.get("closing_block", "")), _show_slug, _promo_date,
                read=spoken_read(_show_slug, int(episode_num or 0), on=_promo_date))
        except Exception as exc:  # noqa: BLE001 — never break a run
            logger.warning("One-ask closing failed (non-fatal): %s", exc)
            _one_ask = None
    if _one_ask is not None:
        pod_vars["closing_block"] = _one_ask

    # SpaceX Daily Ask A end-sting (CMO-approved 2026-09-19). After the
    # main close, before sister-show / network promo. Exact copy lives in
    # ``engine.intros.SPACEX_ASK_A_END_STING`` — do not paraphrase. SpaceX
    # only; other shows keep their existing embedded rating CTAs.
    if _show_slug == "spacex" and _one_ask is None:
        try:
            from engine.intros import SPACEX_ASK_A_END_STING
            _close = str(pod_vars.get("closing_block", "")).rstrip()
            if _close and SPACEX_ASK_A_END_STING not in _close:
                pod_vars["closing_block"] = (
                    f"{_close} {SPACEX_ASK_A_END_STING}"
                ).strip()
        except Exception as exc:  # noqa: BLE001 — Ask A must never break a run
            logger.warning("SpaceX Ask A append failed (non-fatal): %s", exc)

    # Append the rotating Nerra Network cross-promo to the spoken closing.
    # Done HERE (after closing_block is resolved from any source) so it covers
    # every path: build_closing_block, the episode-1 closing, AND shows whose
    # pre-fetch hook supplied closing_block via extra_context (e.g. Tesla). The
    # promo is English-only and varies by day + show so every English sibling
    # eventually gets advertised. Russian shows get "" → no change.
    if _show_slug and _one_ask is None:
        try:
            from engine.network_promo import build_network_promo
            _promo = build_network_promo(_show_slug, _promo_date, episode_num)
            if _promo:
                _close = str(pod_vars.get("closing_block", "")).rstrip()
                # Idempotent — don't double-append if already present.
                if "nerranetwork.com" not in _close.lower():
                    pod_vars["closing_block"] = f"{_close} {_promo}".strip()
        except Exception as exc:  # noqa: BLE001 — promo must never break a run
            logger.warning("Network promo append failed (non-fatal): %s", exc)
        # Sister-brand read (Dec 1 2026, engine.sister_brands). Ships OFF:
        # "" unless a pairing sets spoken_every > 0, which changes the audio
        # and so waits for a rehearsal listen (landmine #17).
        try:
            from engine.sister_brands import spoken_read
            _lang = str(getattr(getattr(config, "tts", None), "language_code", "") or "en")
            _read = spoken_read(_show_slug, int(episode_num or 0),
                                on=_promo_date, language=_lang)
            if _read:
                _close = str(pod_vars.get("closing_block", "")).rstrip()
                if _read not in _close:
                    pod_vars["closing_block"] = f"{_close} {_read}".strip()
        except Exception as exc:  # noqa: BLE001 — a read never breaks a run
            logger.warning("Sister-brand read append failed (non-fatal): %s", exc)

    # Merge pod_vars into the main template_vars for the podcast prompt
    # (the podcast prompt expects many of the same keys + digest, etc.)
    template_vars_for_script = dict(template_vars)
    template_vars_for_script.update(pod_vars)
    template_vars_for_script["_pod_vars"] = pod_vars
    return template_vars_for_script


def run_generation_phase(
    config: Any,
    *,
    episode_num: int,
    today_str: str,
    hook: str,
    x_thread: str = "",
    extra_context: Optional[dict] = None,
    template_vars: Optional[Dict[str, Any]] = None,
    args: Any = None,
    tracker: Optional[dict] = None,
    podcast_digest: str = "",
) -> tuple[str, str, list, str]:
    """
    Run the digest + podcast script generation phase (correctly wired).

    This is the extracted implementation. It uses the canonical calling
    convention for the generator functions:
        generate_digest(template_vars_dict, config, tracker=..., prompt_suffix=...)
        generate_podcast_script(template_vars_dict, config, tracker=...)

    If a rich ``template_vars`` is supplied by the caller (preferred), it is
    used as-is (preserving news_section, content tracker summaries, hook
    data from pre-fetch hooks, slow-news context, cross-show context, etc.).

    If ``x_thread`` is already populated, the digest generation step is
    skipped (the caller already produced it).

    Returns:
        (x_thread, podcast_script, episode_chapters, effective_hook)
    """
    from engine.generator import generate_digest, generate_podcast_script

    extra_context = extra_context or {}
    # Dec 8 2026: no raw first line here. run_show always passes the digest,
    # so ``x_thread.split("\n")[0]`` -- often a "# Show — Daily Digest"
    # header -- became the spoken {hook} and the sanitised fallback below
    # (written after DP Pod Ep001 spoke a markdown header) never ran.
    effective_hook = hook or ""

    # Build or use the provided template_vars.
    # The caller (run_show.py) normally builds a rich one containing
    # episode_num, today_str, news_section, recent_* summaries, slow_news_context,
    # cross_show_context, plus hook data via .update(extra_context).
    if template_vars is None:
        template_vars = {
            "today_str": today_str,
            "date_human": today_str,
            "episode_num": episode_num,
            "hook": effective_hook,
        }
        template_vars.update(extra_context)
        # Provide safe fallbacks for keys that many prompts reference
        template_vars.setdefault("news_section", "")
        template_vars.setdefault("lead_story_section", "")
        template_vars.setdefault("sections_json", "")
        template_vars.setdefault("recent_content_summary", "")
        template_vars.setdefault("recent_leads", "")
        template_vars.setdefault("recent_plain_sailing", "")
        template_vars.setdefault("recent_deep_dive_topics", "")
        template_vars.setdefault("slow_news_context", "")
        template_vars.setdefault("cross_show_context", "")
        template_vars.setdefault("nerra_network_context", "")
        if getattr(config, "narrative_mode", False):
            # Minimal narrative fallbacks; real values should come from caller
            template_vars.setdefault("topic_title", "")
            template_vars.setdefault("topic_brief", "")
            template_vars.setdefault("topic_category", "")

    # If the caller already generated the digest (usual path), reuse it.
    # Only generate here if we were not given a non-empty x_thread.
    if not x_thread or not x_thread.strip():
        try:
            x_thread = generate_digest(template_vars, config, tracker=tracker)
        except Exception:
            # Let the normal tenacity / caller retry logic handle real failures
            raise

    if not effective_hook:
        # Fallback: first substantive line of the digest — but SANITIZED.
        # DP Pod Ep001 v4 spoke a raw markdown header on air ("# The DP Pod:
        # The Do Positive Podcast") because the debut brief had no **HOOK:**
        # line and this fallback grabbed line one verbatim. Skip markdown
        # scaffolding lines and strip md decorations from whatever is used.
        effective_hook = hook or ""
        if x_thread:
            import re as _re
            for _line in x_thread.splitlines():
                _line = _line.strip()
                if not _line or _line.startswith(("#", "━", "---", "===")):
                    continue
                # Bold first, then the edges: stripping "**" from the left
                # first left the closing pair on a whole-bold line.
                _line = _re.sub(r"\*\*(.+?)\*\*", r"\1", _line)
                _line = _line.strip(">* ").strip()
                if len(_line) < 20:
                    continue
                effective_hook = _line[:120]
                break

    template_vars_for_script = build_podcast_template_vars(
        config,
        episode_num=episode_num,
        today_str=today_str,
        effective_hook=effective_hook,
        extra_context=extra_context,
        args=args,
        template_vars=template_vars,
    )
    pod_vars = template_vars_for_script.pop("_pod_vars")
    # {digest} for the podcast prompt. ``podcast_digest`` is run_show's
    # podcast-only copy (URL/emoji cleanup, the Sunday weekly-summary
    # segment — landmine #19 — and the 100%-duplicate-headline strip).
    # From 2026-07-30 to 2026-07-31 that copy was computed and read by
    # nothing (its only consumer was the deleted dead pod_vars dict), so
    # none of those three layers had EVER reached a podcast script —
    # wired 2026-07-31 at operator request. Empty → the raw x_thread,
    # which is byte-for-byte the previous behaviour.
    template_vars_for_script["digest"] = podcast_digest or x_thread
    if getattr(config, "names_to_keep", False):
        from engine.names_to_keep import build_names_block
        template_vars_for_script["names_to_keep_block"] = build_names_block(
            template_vars_for_script["digest"])

    # Combined generation (Sep 12 2026): generate_digest may have written
    # the script in the same call as the digest. It ships only when the
    # digest it was written from is the digest we have now (a REPLACEMENT
    # regeneration — validation, slow-news, structural — fails the line
    # test; trims pass it). Otherwise the script stage runs as before.
    from engine.generator import combined_script_matches_digest, take_combined_script
    podcast_script = None
    generation_path = "two_pass"
    _stash = take_combined_script()
    if _stash and _stash.get("script"):
        if combined_script_matches_digest(_stash.get("digest", ""), x_thread):
            podcast_script = _stash["script"]
            generation_path = "combined"
        else:
            generation_path = "combined_stale"
            from engine.generator import combined_digest_line_shares
            _fwd, _back = combined_digest_line_shares(_stash.get("digest", ""), x_thread)
            logger.warning(
                "Combined script discarded: the digest was regenerated after "
                "the script was written (%.0f%% of the stash's sentences "
                "survive, %.0f%% of the current digest's sentences were in "
                "it) — running the script stage", 100 * _fwd, 100 * _back,
            )
    _script_stage_s = None
    if podcast_script is None:
        # Timed (Oct 4 2026): the script call was the one LLM stage the
        # model-trial report listed and nothing recorded, so a script-stage
        # model pin (llm.podcast_model) could never be gated on latency.
        _t0 = time.monotonic()
        podcast_script = generate_podcast_script(
            template_vars_for_script, config, tracker=tracker
        )
        _script_stage_s = time.monotonic() - _t0
    if template_vars is not None:
        template_vars["_generation_path"] = generation_path
        if _script_stage_s is not None:
            template_vars["_script_stage_s"] = _script_stage_s

    # Missing-closing guard (June 10 2026, Planetterrian review): PT
    # Ep081/Ep084 shipped without the supplied closing block — Ep084
    # ended mid-teaser with no sign-off, no CTA, and no Closing chapter.
    # The prompts say "use this exact closing (do not rewrite it)" but
    # the LLM occasionally omits it. If the resolved closing's opening
    # signature isn't in the script's tail, append the block verbatim so
    # every episode ends properly (and the Closing chapter always parses).
    # July 2026 hardening: the presence check is FUZZY (contractions,
    # punctuation, casing normalized) — the old literal first-5-words
    # check missed the LLM's de-contracted "And that is a wrap!" and
    # double-appended the closing on 5 of 15 MAB episodes. See
    # closing_block_present().
    _closing = str(pod_vars.get("closing_block", "")).strip()
    if _closing and podcast_script:
        if not closing_block_present(podcast_script, _closing):
            logger.warning(
                "Podcast script is missing the supplied closing block — "
                "appending it verbatim (script ended: %r)",
                podcast_script.rstrip()[-80:],
            )
            podcast_script = trim_partial_closing(podcast_script, _closing)
            podcast_script = podcast_script.rstrip() + "\n\n" + _closing

    # Chapter parsing (if enabled for the show)
    episode_chapters: list = []
    if (getattr(config, "chapters", None)
            and getattr(config.chapters, "enabled", False)
            and getattr(config.chapters, "section_markers", None)):
        from engine.chapters import parse_chapters
        try:
            from engine.grok_imagine import extract_story_headlines as _ch_heads
            _chapter_headlines = _ch_heads(x_thread or "", max_count=12)
        except Exception:
            _chapter_headlines = []
        episode_chapters = parse_chapters(
            podcast_script,
            config.chapters.section_markers,
            show_name=config.name,
            story_headlines=_chapter_headlines,
            digest_text=x_thread or "",
        )

    return x_thread, podcast_script, episode_chapters, effective_hook
