"""A dub's long video shows the English one's pictures, each at its own moment.

Until Dec 28 2026 the Russian and French long videos ran the episode's pictures
on a timer and began again from the first when they ran out, so most stories
were told under another story's pictures (finding 3 of docs/reviews/
video_pipeline_review_2026_12_28.md, on the long videos). The English video job
knows which picture is on screen at every second, and now writes it down:
``digests/<show dir>/long_pictures.json``, one row an episode, committed before
the dubs are started, as ``engine/hook_motion_share.py`` does for the hook
Short's clip.

A translation keeps the proportions of its original. Over 37 dubs of December
2026 a name or a number was said within 2-3 s (median) of the same share of the
episode, so a picture comes up at the same share of the dub's own length. The
closer framings and the real photographs (``engine/real_photos.py``) come too,
the photographs credited in the dub's language. No model call and no picture is
paid for twice.

Nothing here raises. A dub whose episode has no row, or whose pictures did not
arrive, renders as it did before. ``youtube.long_form_pictures_dubs`` is the
switch.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from engine.real_photos import Shown

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FILENAME = "long_pictures.json"
_SCHEMA_VERSION = 1
#: A dub runs within hours of the English video; two weeks cover a late sweep.
MAX_ROWS = 14
#: A cut's picture is a gallery ``image_id``, or a real photograph's id after this.
PHOTO = "photo:"
#: Seconds a picture may stay up when the one after it did not arrive, before
#: its other framing takes over. The English cuts, stretched, stay under this.
LONGEST_S = 22.0


def wanted(config) -> bool:
    """Whether *config*'s show has dub videos that follow its English one."""
    yt = getattr(config, "youtube", None)
    return bool(getattr(yt, "long_form_pictures_dubs", True)
                and (getattr(yt, "ru_dub_enabled", False)
                     or getattr(yt, "dub_languages", None)))


def record_path(config, project_root: Optional[Path] = None) -> Path:
    return (Path(project_root or PROJECT_ROOT) / config.episode.output_dir
            / FILENAME)


def _rows(path: Path) -> List[dict]:
    try:
        rows = json.loads(Path(path).read_text(encoding="utf-8"))["episodes"]
        return [r for r in rows if isinstance(r, dict)]
    except Exception:  # noqa: BLE001 — absent or corrupt: start fresh
        return []


def row_of(path: Path, episode: int) -> Optional[dict]:
    """The row of *episode* in the record at *path*."""
    return next((r for r in _rows(path) if r.get("episode") == int(episode)), None)


def rows_before(path: Path, episode: int, count: int) -> List[dict]:
    """The *count* newest rows of the record at *path* before *episode*."""
    rows = [r for r in _rows(path) if 0 < (r.get("episode") or 0) < int(episode)]
    return sorted(rows, key=lambda r: r["episode"], reverse=True)[:count]


def save_row(path: Path, row: dict) -> None:
    """Put one episode's *row* into the record at *path*, the newest first."""
    rows = [r for r in _rows(path) if r.get("episode") != row["episode"]] + [row]
    rows.sort(key=lambda r: r.get("episode") or 0, reverse=True)
    # A row a line: forty cuts a day are read by a program, not in a diff.
    lines = ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows[:MAX_ROWS])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(f'{{"schema_version": {_SCHEMA_VERSION}, "episodes": [\n{lines}\n]}}\n',
                   encoding="utf-8")
    os.replace(tmp, path)


def record(config, episode: int, schedule: Optional[Sequence[Tuple[Path, float]]],
           *, photos: Optional[Shown] = None, date: str = "",
           project_root: Optional[Path] = None) -> Optional[dict]:
    """Write down what the English long video shows, and when: for its dubs, and
    for the next days of a show that uses its older pictures again.

    *schedule* is what the video is cut from, ``[(picture, seconds)]``, and
    *photos* the real photographs among them. Returns the row, or None when
    there is nothing to follow. Never raises."""
    try:
        slots = [(Path(p), float(s)) for p, s in schedule or [] if float(s) > 0]
        total = sum(seconds for _picture, seconds in slots)
        from engine import story_library
        from engine.gallery_uploader import compute_image_id
        from engine.story_body import framing_of, whole_picture

        if len(slots) < 2 or not (wanted(config) or story_library.enabled(config)):
            return None

        by_photo = photos.by_path if photos else {}
        ids: Dict[Path, str] = {}
        cuts: List[list] = []
        at = 0.0
        for picture, seconds in slots:
            whole = whole_picture(picture)
            if whole not in ids:
                ids[whole] = (PHOTO + by_photo[whole].id if whole in by_photo
                              else compute_image_id(whole.read_bytes()))
            cuts.append([round(at / total, 5), ids[whole],
                         *([framing_of(picture)] if whole != picture else [])])
            at += seconds
        row = {"episode": int(episode), "date": date,
               "recorded": _dt.datetime.now(_dt.timezone.utc).isoformat(),
               "seconds": round(total, 1), "cuts": cuts}
        save_row(record_path(config, project_root), row)
        return row
    except Exception as exc:  # noqa: BLE001 — the dubs render as before
        logger.warning("[%s] the dubs cannot follow ep%s's long video: %s",
                       getattr(config, "slug", "?"), episode, exc)
        return None


def shown_before(config, episode: int, count: int,
                 project_root: Optional[Path] = None) -> set:
    """The gallery ids that the last *count* long videos before *episode*
    showed. Empty when nothing was written down. Never raises."""
    try:
        return {cut[1] for r in rows_before(record_path(config, project_root), episode, count)
                for cut in r.get("cuts") or []}
    except Exception as exc:  # noqa: BLE001 — then any of them may come back
        logger.info("[%s] what the last long videos showed is unreadable: %s",
                    getattr(config, "slug", "?"), exc)
        return set()


def _row_for(config, episode: int, project_root: Optional[Path]) -> Optional[dict]:
    row = row_of(record_path(config, project_root), episode) if wanted(config) else None
    return row if row and row.get("cuts") else None


def gallery_rows(config, episode: int, manifest_path: Path, *,
                 project_root: Optional[Path] = None) -> List[dict]:
    """The gallery's rows for the pictures the English long video shows, those
    it took from earlier episodes included. ``[]`` when it wrote nothing down."""
    try:
        row = _row_for(config, episode, project_root)
        if row is None:
            return []
        ids = {cut[1] for cut in row["cuts"]}
        data = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        return [image for image in data.get("images") or []
                if image.get("image_id") in ids and image.get("original_url")]
    except Exception as exc:  # noqa: BLE001 — the dub renders as before
        logger.warning("[%s] pictures of ep%s's long video unreadable: %s",
                       getattr(config, "slug", "?"), episode, exc)
        return []


@dataclass
class DubLong:
    """What one dub's long video is cut from; falsy when it renders as before."""

    schedule: List[Tuple[Path, float]] = field(default_factory=list)
    photos: Shown = field(default_factory=Shown)

    def __bool__(self) -> bool:
        return len(self.schedule) >= 2

    def render(self, lang: str) -> dict:
        """Keyword arguments for ``engine.video.build_long_form_video``."""
        if not self:
            return {}
        return {"scene_schedule": self.schedule,
                **({"picture_labels": self.photos.labels(lang)} if self.photos else {})}

    def photo_credits(self, lang: str) -> str:
        """The block its description owes, or ``""``."""
        return self.photos.description(lang) if self else ""


def _cut(cuts: Sequence[Sequence], duration_s: float, have: Mapping[str, Path],
         photographs: Mapping[Path, object]) -> List[Tuple[Path, float]]:
    """*cuts* on a track of *duration_s*, with the pictures that arrived.

    A cut whose picture is missing leaves the one before it up; when that gets
    long its other framing takes the second half (a photograph has no other:
    its credit belongs to the file on screen)."""
    from engine.story_body import MAX_SLOTS, close_up, framed, whole_picture

    kept: List[Tuple[float, Path]] = []
    for share, key, *how in cuts:
        picture = have.get(key)
        if picture is not None:
            view = framed(picture, how[0]) if how else picture
            if not kept or kept[-1][1] != view:
                kept.append((float(share) if kept else 0.0, view))
    ends = [share for share, _view in kept[1:]] + [1.0]
    held = [(view, (end - share) * duration_s)
            for (share, view), end in zip(kept, ends) if end > share]
    room = MAX_SLOTS - len(held)
    out: List[Tuple[Path, float]] = []
    for view, seconds in held:
        if seconds > LONGEST_S and room > 0 and view not in photographs:
            whole = whole_picture(view)
            out += [(view, seconds / 2),
                    (whole if whole != view else close_up(view), seconds / 2)]
            room -= 1
        else:
            out.append((view, seconds))
    return out


def plan(config, episode: int, *, audio: Path, rows: Sequence[dict], folder: Path,
         project_root: Optional[Path] = None) -> DubLong:
    """The pictures for the dub whose finished track is *audio*.

    *rows* are :func:`gallery_rows`; the pictures are fetched into *folder*.
    Falsy when the English video wrote nothing down or when half of what it
    showed did not arrive. Never raises."""
    try:
        row = _row_for(config, episode, project_root)
        if row is None:
            return DubLong()
        from engine import gallery_library, real_photos
        from engine.audio import get_audio_duration

        cuts = row["cuts"]
        have: Dict[str, Path] = {}
        for entry in rows:
            path = gallery_library._download_entry(entry, Path(folder))
            if path is not None:
                have[entry["image_id"]] = Path(path)
        shown = Shown()
        wanted_photos = {cut[1][len(PHOTO):] for cut in cuts if cut[1].startswith(PHOTO)}
        if wanted_photos and real_photos.enabled(config):
            for photo in real_photos.library().photos:
                if photo.id in wanted_photos:
                    path = real_photos.prepare(photo, "16:9", Path(folder))
                    if path is not None:
                        have[PHOTO + photo.id] = path
                        shown.by_path[path] = photo
        duration_s = float(get_audio_duration(Path(audio)) or 0.0)
        arrived = sum(cut[1] in have for cut in cuts)
        if duration_s <= 0 or arrived * 2 < len(cuts):
            logger.warning("[%s] ep%s: %d of the English long video's %d cuts arrived; "
                           "the dub runs its pictures on a timer",
                           config.slug, episode, arrived, len(cuts))
            return DubLong()
        schedule = _cut(cuts, duration_s, have, shown.by_path)
        out = DubLong(schedule, shown.only(p for p, _s in schedule))
        logger.info("[%s] ep%s: the dub's long video follows the English one: %d cuts, "
                    "%d photographs", config.slug, episode, len(schedule),
                    len(out.photos.by_path))
        return out
    except Exception as exc:  # noqa: BLE001 — the dub renders as before
        logger.warning("[%s] ep%s: the dub runs its pictures on a timer (%s)",
                       getattr(config, "slug", "?"), episode, exc)
        return DubLong()
