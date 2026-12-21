"""The network's own copy of each Short (Dec 20 2026).

A Short used to exist in two places only: on YouTube, and for a few seconds
on the runner before ``run_show`` deleted it. The Nerra app plays the
network's own video files (no YouTube embed: its player stops when the
screen locks, carries YouTube's ads and cannot be downloaded), so a Short
needs a home the network controls.

:func:`upload_short_copy` puts the rendered MP4 on R2 at
``video/<slug>/shorts/ep<NNN>-short<i>.mp4`` (the ``video/`` keyspace the
long-form video podcast files already use, outside every audio enclosure)
and returns its public URL. ``run_show`` records that URL as ``video_url``
on the Short's row in ``digests/<dir>/youtube_videos.json``, which is the
file the app reads. A reader must still honour the row's ``publish_at``:
a copy is uploaded when the Short is, which can be hours before the Short
is public.

Best-effort like ``engine.short_preview``: R2 credentials unset or any
failure returns ``""`` and the publish goes on. ``youtube.app_short_copy``
is the per-show switch (on by default).
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from engine.short_preview import CONTENT_TYPE, R2_BUCKET, R2_PUBLIC_BASE

logger = logging.getLogger(__name__)

#: Same keyspace as the long-form video podcast files (``video/<slug>/``).
R2_PREFIX = "video"

#: A 35 s 1080x1920 Short measures a few MB. Anything past this is not a
#: Short and is not uploaded.
SHORT_COPY_MAX_BYTES = 60_000_000


def short_copy_r2_key(show_slug: str, episode: int, index: int = 1) -> str:
    """``video/tesla/shorts/ep638-short1.mp4``."""
    return f"{R2_PREFIX}/{show_slug}/shorts/ep{int(episode):03d}-short{int(index)}.mp4"


def upload_short_copy(path: Path, show_slug: str, episode: int, index: int = 1) -> str:
    """Upload a Short's MP4 and return its public URL, or ``""``. Never raises."""
    try:
        path = Path(path)
        if not (show_slug and path.is_file() and int(episode) > 0):
            return ""
        size = path.stat().st_size
        if not size or size > SHORT_COPY_MAX_BYTES:
            logger.warning("short copy: %s is %d bytes, not uploaded", path.name, size)
            return ""
        endpoint = os.getenv("R2_ENDPOINT_URL", "").strip()
        access = os.getenv("R2_ACCESS_KEY_ID", "").strip()
        secret = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
        if not (endpoint and access and secret):
            logger.info("short copy: R2 credentials unset, not uploaded")
            return ""
        from engine.storage import upload_to_r2
        url = upload_to_r2(path, short_copy_r2_key(show_slug, episode, index),
                           bucket=R2_BUCKET, endpoint_url=endpoint,
                           access_key=access, secret_key=secret,
                           public_base_url=R2_PUBLIC_BASE, content_type=CONTENT_TYPE)
        return url if isinstance(url, str) and url.startswith("https://") else ""
    except Exception as exc:  # noqa: BLE001 — a copy never blocks a publish
        logger.warning("short copy upload failed (non-fatal): %s", exc)
        return ""


def long_copy_r2_key(show_slug: str, filename: str) -> str:
    """``video/vancouver/Vancouver_Daily_Ep090_20261220.mp4`` (the key shape
    ``engine.video_feed.video_r2_key`` gives a video podcast episode)."""
    return f"{R2_PREFIX}/{show_slug}/{filename}"


def upload_long_copy(path: Path, show_slug: str) -> str:
    """Upload a long-form MP4 for the app and return its URL, or ``""``.

    For a show with no video podcast feed (``youtube.app_long_copy``); a show
    with one already hosts this file. Never raises.
    """
    try:
        path = Path(path)
        if not (show_slug and path.is_file() and path.stat().st_size):
            return ""
        endpoint = os.getenv("R2_ENDPOINT_URL", "").strip()
        access = os.getenv("R2_ACCESS_KEY_ID", "").strip()
        secret = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
        if not (endpoint and access and secret):
            logger.info("long copy: R2 credentials unset, not uploaded")
            return ""
        from engine.storage import upload_to_r2
        url = upload_to_r2(path, long_copy_r2_key(show_slug, path.name),
                           bucket=R2_BUCKET, endpoint_url=endpoint,
                           access_key=access, secret_key=secret,
                           public_base_url=R2_PUBLIC_BASE, content_type=CONTENT_TYPE)
        return url if isinstance(url, str) and url.startswith("https://") else ""
    except Exception as exc:  # noqa: BLE001 — a copy never blocks a publish
        logger.warning("long copy upload failed (non-fatal): %s", exc)
        return ""


def video_url(row: dict) -> str:
    """A Short row's own-file URL when it is an https MP4, else ``""``."""
    url = str((row or {}).get("video_url") or "").strip()
    return url if url.startswith("https://") and url.split("?")[0].endswith(".mp4") else ""
