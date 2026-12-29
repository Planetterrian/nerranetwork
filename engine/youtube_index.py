"""Per-show index of published YouTube videos → episode metadata.

The recursive YouTube-feedback loop (``scripts/fetch_youtube_analytics.py``
→ ``scripts/update_youtube_performance.py``) needs to map a bare YouTube
``video_id`` back to *which show, episode, and topic* produced it, so the
analytics it reads (views / retention) can be attributed to content
choices. The Analytics API returns metrics keyed by ``video_id`` only — it
knows nothing about Nerra's shows.

This module maintains ``digests/<slug>/youtube_videos.json`` (one file per
show) as that mapping. Each successful upload appends one record to its own
show's file; the analytics fetcher reads every show's file. It is small (one
row per upload), text-only, and committed with the episode — no media, so it
does not touch landmine #1.

**Per-show, not network-wide, on purpose:** up to a dozen show jobs run
concurrently in the daily matrix. A single shared index would have every job
racing to commit/push the same file — exactly the cross-show push-contention
class fixed in June 2026 (landmine #23 / the blog.rss/network.rss exclusion).
A per-show file is only ever written by that show's own (serialised) job.

Schema (``schema_version`` 1)::

    {
      "schema_version": 1,
      "videos": [
        {
          "video_id": "abc123",
          "show_slug": "tesla",
          "episode": 526,
          "kind": "long" | "short",
          "title": "<the published YouTube title>",
          "hook": "<episode hook / spoken lead>",
          "published": "2026-06-29",
          "watch_url": "https://www.youtube.com/watch?v=abc123",
          "channel": "en" | "ru",
          "variant": "stills" | "grok_video"   # optional; A/B arm — or, on a
                                               # hook Short of a hook_short_motion
                                               # show (Sep 22 2026): "motion_open"
                                               # | "full_motion" (Dec 28 2026)
                                               # | "broll_open" | "hook_stills"
        },
        ...
      ]
    }

Idempotent: re-recording the same ``video_id`` updates the existing row
rather than duplicating it (a re-run of the same episode keeps one entry).
All writes are best-effort — a failure here must never break a publish, so
callers wrap the call defensively (the recorder also swallows its own IO
errors and logs).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_SCHEMA_VERSION = 1
# Per-show index lives in the show's own output dir.
_INDEX_FILENAME = "youtube_videos.json"


def index_path_for(show_slug: str) -> Path:
    """``digests/<slug>/youtube_videos.json`` for *show_slug*."""
    return Path("digests") / (show_slug or "_unknown") / _INDEX_FILENAME


# Keep each show's index from growing without bound — newest-first cap. A
# show ships ≤3 videos/day, so 1000 rows ≈ ~10 months of history, plenty for
# a 30-90 day performance window while staying a small text file.
_MAX_ROWS = 1000


def _load(path: Path) -> dict:
    if not path.exists():
        return {"schema_version": _SCHEMA_VERSION, "videos": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("videos"), list):
            raise ValueError("malformed index")
        return data
    except Exception as exc:  # corrupt file shouldn't lose new data
        logger.warning("youtube_videos.json unreadable (%s) — starting fresh", exc)
        return {"schema_version": _SCHEMA_VERSION, "videos": []}


def record_video(
    *,
    video_id: str,
    show_slug: str,
    episode: int,
    kind: str,
    title: str = "",
    hook: str = "",
    published: str = "",
    watch_url: str = "",
    channel: str = "en",
    variant: str = "",
    window: str = "",
    publish_at: str = "",
    preview_url: str = "",
    video_url: str = "",
    map_cut_s: Optional[float] = None,
    render_duration_s: Optional[float] = None,
    thumbnail: str = "",
    motion: str = "",
    release: str = "",
    story_body: str = "",
    pill: str = "",
    identity: str = "",
    pictures: str = "",
    photos: int = 0,
    index_path: Optional[Path] = None,
) -> bool:
    """Append (or update) one published-video record. Best-effort.

    Returns True when the index was written, False on any no-op/error
    (missing ``video_id``, IO failure). Never raises — callers publish
    regardless of the feedback bookkeeping.
    """
    if not video_id:
        return False
    path = Path(index_path) if index_path else index_path_for(show_slug)
    try:
        data = _load(path)
        videos = data["videos"]
        row = {
            "video_id": video_id,
            "show_slug": show_slug,
            "episode": int(episode) if episode is not None else None,
            "kind": kind,
            "title": (title or "")[:300],
            "hook": (hook or "")[:300],
            "published": published,
            "watch_url": watch_url,
            "channel": channel,
        }
        # Experiment arm (July 2026 Shorts motion A/B). Only written when
        # set, so every historical row and every non-enrolled show keeps
        # its exact existing shape.
        if variant:
            row["variant"] = variant
        # Which window the Short came from (July 31 2026 hook-first
        # directive): "hook_open" | "qualified" | "filled" |
        # "legacy_fallback". Only written when set, same back-compat
        # contract as ``variant`` — analytics reads this to compare the
        # hook Short's performance against smart windows.
        if window:
            row["window"] = window
        # Nov 29 2026: the long-form thumbnail design ("v1" | "v2",
        # engine/thumbnail_v2.py) so week-one CTR can be split by arm.
        # Only written when set.
        if thumbnail:
            row["thumbnail"] = thumbnail
        # Dec 1 2026: the long-form motion-opening arm
        # (engine/long_form_motion.py). Only written when set.
        if motion:
            row["motion"] = motion
        # Dec 1 2026: the long-form story-body arm (engine/story_body.py).
        # Only written when set.
        if story_body:
            row["story_body"] = story_body
        # Dec 1 2026: the EN Shorts subscribe-pill arm ("pill" | "no_pill",
        # engine.long_form_cards.shorts_pill_arm). Only written when set.
        if pill:
            row["pill"] = pill
        # Dec 1 2026: the hook Short's identity-line arm ("identity_cut" |
        # "identity_kept", engine.short_furniture). Only written when set.
        if identity:
            row["identity"] = identity
        # Dec 28 2026: "story" when a Short's pictures were all drawn for its
        # own narration (engine/short_storyboard.py), "long" when it is shown in
        # the long video's (engine/short_from_long.py). Only written when set.
        if pictures:
            row["pictures"] = pictures
        # Dec 28 2026: how many real photographs it shows
        # (engine/real_photos.py). Only written when it shows one.
        if photos:
            row["photos"] = int(photos)
        # Dec 1 2026: the YouTube release arm ("slot" | "upload",
        # engine.release_schedule.youtube_release_for), written only while
        # the A/B runs. Only written when set.
        if release:
            row["release"] = release
        # Oct 18 2026: the exact UTC time a SCHEDULED video goes public
        # (``published`` is the date only). The homepage linked four
        # still-private long-forms for 5-12 hours; a reader skips a row whose
        # publish_at is still ahead. Only written when set.
        if publish_at:
            row["publish_at"] = publish_at
        # Oct 18 2026: a muted ~6 s loop of a Short (engine/short_preview.py)
        # that the homepage's Shorts reel plays in view. Only written when set.
        if preview_url:
            row["preview_url"] = preview_url
        # Dec 20 2026: the network's own copy of a Short (engine/short_copy.py),
        # which the Nerra app plays. Only written when set.
        if video_url:
            row["video_url"] = video_url
        # Nov 1 2026: seconds of the episode's map sentence spliced out of a
        # dub hook Short (engine/short_furniture.py), so the readout can split
        # @NerraRU / @NerraFR hook Shorts with the map from those without.
        # Only written when set.
        if map_cut_s is not None:
            try:
                row["map_cut_s"] = round(float(map_cut_s), 2)
            except (TypeError, ValueError):
                pass
        # Nov 3 2026: seconds the long-form render took, written by the dub
        # paths (engine/ru_dub.py, engine/lang_dub.py) which have no
        # metrics file — run_show records the same number as the episode
        # metric ``long_form_render_duration_s``. The reader is the
        # efficiency readout of the dub long-forms (translate-job minutes
        # by channel) — committed data instead of the runs API. Only
        # written when set.
        if render_duration_s is not None:
            try:
                row["long_form_render_duration_s"] = round(
                    float(render_duration_s), 1)
            except (TypeError, ValueError):
                pass
        # Idempotent upsert keyed on video_id.
        for i, existing in enumerate(videos):
            if existing.get("video_id") == video_id:
                videos[i] = row
                break
        else:
            videos.append(row)
        # Newest-first cap (keep the tail = most recent appends).
        if len(videos) > _MAX_ROWS:
            data["videos"] = videos[-_MAX_ROWS:]
        data["schema_version"] = _SCHEMA_VERSION
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return True
    except Exception as exc:
        logger.warning("Could not record video %s in index: %s", video_id, exc)
        return False


def episode_video_links(path: Path, *, now=None, include_scheduled: bool = False) -> dict:
    """``{episode: {"long": url, "short": url}}`` from a show's own index.

    Oct 28 2026: the blog's "Watch on YouTube" button had reached no post
    (0 of 1,036 flagship posts) — run_show wrote it once and every site
    rebuild re-rendered the post without it, and since Oct 17 the run itself
    skips it whenever the long-form is still scheduled. This is the one
    reading the rebuild uses. A video still private (``publish_at`` ahead)
    is left out; the hook Short wins over any other Short of the episode;
    the most recent row wins for the long-form. Never raises.

    ``include_scheduled`` (Oct 31 2026): a still-private video is kept, with
    its release instant under ``long_at`` / ``short_at``, for a page that
    hides the link until then (the blog post — it is rendered before its
    long-form goes public and nothing rebuilds it at release time, so five
    of the Oct 31 posts never linked their video). A public video of the
    same kind always wins over a scheduled one.
    """
    from engine.release_schedule import is_still_scheduled

    links: dict = {}
    try:
        rows = _load(Path(path)).get("videos") or []
    except Exception:  # noqa: BLE001 — a link never breaks a page
        return links
    for row in rows:
        if not isinstance(row, dict):
            continue
        episode = row.get("episode")
        url = str(row.get("watch_url") or "").strip()
        if not isinstance(episode, int) or not url.startswith("https://"):
            continue
        release = str(row.get("publish_at") or "")
        scheduled = is_still_scheduled(release, now=now)
        if scheduled and not include_scheduled:
            continue
        entry = links.setdefault(episode, {})
        kind = row.get("kind")
        if kind not in ("long", "short"):
            continue
        if scheduled and entry.get(kind) and not entry.get(f"{kind}_at"):
            continue    # a public one already holds the slot
        if kind == "long":
            entry["long"] = url
            if scheduled:
                entry["long_at"] = release
            else:
                entry.pop("long_at", None)
        else:
            hook = row.get("window") == "hook_open"
            if hook or not entry.get("_hook"):
                if hook or "short" not in entry or entry.get("short_at"):
                    entry["short"] = url
                    if scheduled:
                        entry["short_at"] = release
                    else:
                        entry.pop("short_at", None)
            if hook:
                entry["_hook"] = True
    for entry in links.values():
        entry.pop("_hook", None)
    return {ep: e for ep, e in links.items() if e}
