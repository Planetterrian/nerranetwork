"""The hook Short's motion clip, shared with the dub hook Shorts (Nov 29 2026).

WHY: the EN hook Short's opening clip doubled its day-3 views
(``hook-short-motion-ab-2026-10-18``, HIT 2.1x), while the RU and FR hook
Shorts, which earn most of the network's YouTube views, opened on library
stills. The clip is already paid for and carries no words, so the dub hook
Short of the same episode can open on it at no model cost.

The show run (or the video job) publishes the clip here; the multilingual
sweep runs after that push and reads it back. The record is
``digests/<show dir>/hook_motion.json``: one row per episode with the arm the
EN hook Short shipped, and the clip's URL when there is one. A control day
writes a row with no URL, so a dub reads the same arm as the EN Short and
the two channels split the same days. The clip lives in R2 under
``video/<slug>/hook_motion/``; ``scripts/prune_video_r2.py`` reads this file,
so a recorded clip is never pruned and an old one is.

Everything here is best-effort and never raises: a dub that cannot fetch the
clip ships stills, exactly as before, and records ``hook_stills``.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import os
from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FILENAME = "hook_motion.json"
_SCHEMA_VERSION = 1
#: A dub runs within hours of the EN Short; a month of rows is ample and
#: lets the prune drop older clips.
MAX_ROWS = 30
#: The R2 folder inside the show's video keyspace.
R2_SUBDIR = "hook_motion"


def record_path(config, project_root: Optional[Path] = None) -> Path:
    return (Path(project_root or PROJECT_ROOT) / config.episode.output_dir
            / FILENAME)


def _load(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("episodes"), list):
            return data
    except Exception:  # noqa: BLE001 — absent or corrupt: start fresh
        pass
    return {"schema_version": _SCHEMA_VERSION, "episodes": []}


def r2_key(config, episode: int, beat: int = 0) -> str:
    """The opening clip's key; a later beat's clip adds ``_bN``."""
    vp = getattr(config, "video_podcast", None)
    prefix = str(getattr(vp, "r2_prefix", "") or "video").strip("/")
    tail = f"_b{int(beat)}" if beat else ""
    return f"{prefix}/{config.slug}/{R2_SUBDIR}/ep{int(episode):03d}{tail}.mp4"


def _upload(clip: Path, config, episode: int, beat: int = 0) -> str:
    """Upload *clip* to R2 and return its public URL ('' on any failure)."""
    storage = getattr(config, "storage", None)
    if not storage or getattr(storage, "provider", "") != "r2":
        return ""
    endpoint = os.getenv(getattr(storage, "endpoint_env", ""), "")
    access_key = os.getenv(getattr(storage, "access_key_env", ""), "")
    secret_key = os.getenv(getattr(storage, "secret_key_env", ""), "")
    if not (endpoint and access_key and secret_key):
        logger.info("[%s] hook motion clip not shared: R2 credentials unset",
                    config.slug)
        return ""
    try:
        from engine.storage import upload_to_r2

        return upload_to_r2(
            Path(clip), r2_key(config, episode, beat),
            bucket=storage.bucket,
            endpoint_url=endpoint,
            access_key=access_key,
            secret_key=secret_key,
            public_base_url=storage.public_base_url,
            content_type="video/mp4",
        ) or ""
    except Exception as exc:  # noqa: BLE001 — sharing is never publish-critical
        logger.warning("[%s] hook motion clip upload failed: %s",
                       config.slug, exc)
        return ""


def publish(config, episode: int, *, variant: str, clip: Optional[Path] = None,
            seconds: float = 0.0, model: str = "", date: str = "",
            more_clips: Optional[Mapping[int, Tuple[Path, float]]] = None,
            pictures: int = 0,
            photos: Optional[Mapping[int, str]] = None,
            project_root: Optional[Path] = None,
            upload: bool = True) -> Optional[dict]:
    """Record the EN hook Short's arm (and share its clip). Never raises.

    *more_clips* (Dec 28 2026) are the later beats' clips of a full-motion
    Short, ``{beat: (path, seconds)}``, and *pictures* how many pictures the
    Short was cut from, so a dub that is missing one never lays a clip over
    another picture's beat. *photos* (``{beat: id}``) are the real photographs
    it shows (``engine.real_photos``). Returns the row written, or None when
    nothing could be written.
    """
    try:
        url = ""
        size = 0
        if clip is not None and Path(clip).exists() and Path(clip).stat().st_size > 0:
            size = Path(clip).stat().st_size
            if upload:
                url = _upload(Path(clip), config, episode)
        row = {
            "episode": int(episode),
            "variant": str(variant or ""),
            "date": date or "",
            "recorded": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        }
        if url:
            row.update({"url": url, "bytes": int(size),
                        "seconds": round(float(seconds or 0.0), 2)})
        if model:
            row["model"] = model
        if pictures:
            row["pictures"] = int(pictures)
        if photos:
            row["photos"] = {str(beat): str(key) for beat, key in photos.items()}
        if url and more_clips:
            row["clips"] = [
                {"beat": int(beat), "url": more_url, "seconds": round(float(secs), 2)}
                for beat, (more, secs) in sorted(more_clips.items())
                for more_url in [_upload(Path(more), config, episode, beat)
                                 if upload and Path(more).exists() else ""]
                if more_url]
        path = record_path(config, project_root)
        data = _load(path)
        rows = [r for r in data["episodes"] if r.get("episode") != int(episode)]
        rows.append(row)
        rows.sort(key=lambda r: r.get("episode") or 0, reverse=True)
        data["schema_version"] = _SCHEMA_VERSION
        data["episodes"] = rows[:MAX_ROWS]
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        os.replace(tmp, path)
        return row
    except Exception as exc:  # noqa: BLE001
        logger.warning("[%s] hook motion record failed for ep%s: %s",
                       getattr(config, "slug", "?"), episode, exc)
        return None


def row_for(config, episode: int,
            project_root: Optional[Path] = None) -> Optional[dict]:
    """The EN hook Short's row for *episode*, or None when none was written."""
    for row in _load(record_path(config, project_root))["episodes"]:
        if row.get("episode") == int(episode):
            return row
    return None


def clip_for_dub(config, episode: int, work_dir: Path, *,
                 project_root: Optional[Path] = None):
    """``(clip_path_or_None, variant, seconds)`` for a dub hook Short.

    *variant* is the arm the dub ships: ``motion_open`` when the clip was
    fetched, the EN control label on a control day, ``hook_stills`` when the
    EN Short had a clip the dub could not fetch, and "" when the show
    records no arm for the episode (the dub then records nothing, as before).
    """
    try:
        from engine.hook_short_motion import (
            VARIANT_CONTROL_BROLL,
            VARIANT_CONTROL_STILLS,
            VARIANT_HOOK_STILLS,
            VARIANT_MOTION_OPEN,
        )

        row = row_for(config, episode, project_root)
        if not row:
            return None, "", 0.0
        variant = str(row.get("variant") or "")
        if variant in (VARIANT_CONTROL_STILLS, VARIANT_CONTROL_BROLL):
            # A dub has no b-roll pool of its own: its control is stills.
            return None, VARIANT_CONTROL_STILLS, 0.0
        url = str(row.get("url") or "")
        if not url:
            return None, VARIANT_HOOK_STILLS, 0.0
        from engine.http_download import download_to

        dest = Path(work_dir) / f"hook_motion_ep{int(episode):03d}.mp4"
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists() or dest.stat().st_size == 0:
            download_to(url, dest, label=f"hook motion ep{episode}")
        if dest.exists() and dest.stat().st_size > 0:
            return dest, VARIANT_MOTION_OPEN, float(row.get("seconds") or 4.0)
        return None, VARIANT_HOOK_STILLS, 0.0
    except Exception as exc:  # noqa: BLE001 — the dub ships stills
        logger.warning("[%s] hook motion clip unavailable for the dub: %s",
                       getattr(config, "slug", "?"), exc)
        return None, "hook_stills", 0.0


def later_clips(config, episode: int, work_dir: Path, *, pictures: int = 0,
                project_root: Optional[Path] = None) -> Dict[int, Tuple[Path, float]]:
    """``{beat: (path, seconds)}`` of a full-motion hook Short's later clips
    (Dec 28 2026). ``{}`` when the EN Short had none, when it was cut from
    another number of *pictures* than the dub has, or when any fetch fails: a
    Short is told in clips throughout or not at all, so the arms stay clean.
    Never raises."""
    try:
        from engine.http_download import download_to

        row = row_for(config, episode, project_root) or {}
        if pictures and int(row.get("pictures") or pictures) != int(pictures):
            return {}
        out: Dict[int, Tuple[Path, float]] = {}
        for item in row.get("clips") or []:
            beat = int(item["beat"])
            dest = Path(work_dir) / f"hook_motion_ep{int(episode):03d}_b{beat}.mp4"
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists() or dest.stat().st_size == 0:
                download_to(str(item["url"]), dest, label=f"hook motion ep{episode} b{beat}")
            if not dest.exists() or dest.stat().st_size == 0:
                return {}
            out[beat] = (dest, float(item.get("seconds") or 5.0))
        return out
    except Exception as exc:  # noqa: BLE001 — the dub opens on the first clip alone
        logger.warning("[%s] later hook clips unavailable for the dub: %s",
                       getattr(config, "slug", "?"), exc)
        return {}


def photos_for_dub(config, episode: int, *,
                   project_root: Optional[Path] = None) -> Optional[Dict[int, str]]:
    """``{beat: id}`` of the photographs the EN hook Short shows, ``{}`` when it
    shows none, ``None`` when it recorded nothing. Never raises."""
    try:
        row = row_for(config, episode, project_root)
        return None if row is None else {
            int(beat): str(key) for beat, key in (row.get("photos") or {}).items()}
    except Exception as exc:  # noqa: BLE001 — the dub shows its drawn pictures
        logger.warning("[%s] photographs of ep%s unreadable: %s",
                       getattr(config, "slug", "?"), episode, exc)
        return {}


def dub_short_kwargs(config, episode: int, short_idx: int, window_label: str,
                     work_dir: Path, *,
                     project_root: Optional[Path] = None):
    """``(render_kwargs, variant)`` for one dub Short. Never raises.

    Only the dub's hook Short (index 0, window ``hook_open``) takes the clip.
    Every other Short, a show with the share switched off, or a show that
    recorded no arm, gets ``({}, "")``: the render and the index row are
    byte-identical to before.
    """
    try:
        yt = getattr(config, "youtube", None)
        if not (short_idx == 0 and window_label == "hook_open"
                and bool(getattr(yt, "hook_short_motion", False))
                and bool(getattr(yt, "hook_short_motion_dubs", True))):
            return {}, ""
        clip, variant, seconds = clip_for_dub(
            config, episode, work_dir, project_root=project_root)
        if clip is None:
            return {}, variant
        from engine.hook_short_motion import STILL_MAX_HOLD_S

        return ({"clip_paths": [clip], "clip_seconds": float(seconds or 4.0),
                 "min_clips": 1, "still_max_hold_s": STILL_MAX_HOLD_S},
                variant)
    except Exception as exc:  # noqa: BLE001
        logger.warning("dub hook motion kwargs failed: %s", exc)
        return {}, ""
