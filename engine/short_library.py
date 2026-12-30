"""Older pictures in a Short that buys none (Dec 30 2026).

A show that few people watch cuts its hook Short from the long video's picture
of the same story (``engine/short_from_long.py``). On its first whole day MAG 7,
AI Chips, Models & Agents and the Beginners each had one such picture, and it
stood there for 35 seconds in seven framings.

Every show has hundreds of pictures already paid for, and the gallery keeps the
sentence each was drawn from. So here the beats of the Short ask for the one
whose own words are being said, by the rules of the long video
(``engine/story_library.py``): the same subject, no name that the story does not
name, no wreck or court that is not in it. The first beat keeps the day's own
picture, a beat that finds nothing shows the next look at it, and a wide picture
is seen through an upright window that travels across it.

The run writes down what the Short showed (``short_pictures.json`` beside the
episodes, committed by the video job): a dub of it shows the same ones, and
they rest for the next few Shorts. Nothing is bought, no model is asked,
nothing raises. ``youtube.shorts_library_pictures`` is the switch.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from typing import Callable, Collection, Dict, List, Mapping, Optional, Sequence

from engine import dub_long
from engine import story_library as library
from engine.short_storyboard import Beat, Shot

logger = logging.getLogger(__name__)

FILENAME = "short_pictures.json"
#: A wide picture loses two thirds of itself in an upright frame.
WIDE_WORTH = 0.8
#: How much of what is said over an older picture is written down with it.
SAID_MAX = 160
#: The last beat, under the end card, comes back to the day's own picture.
KEEP_LAST = 1


def enabled(config) -> bool:
    return bool(getattr(getattr(config, "youtube", None), "shorts_library_pictures", False))


def record_path(config, project_root: Optional[Path] = None) -> Path:
    return dub_long.record_path(config, project_root).with_name(FILENAME)


def shown_before(config, episode: int, count: int = library.REST_EPISODES,
                 project_root: Optional[Path] = None) -> set:
    """The gallery ids that the last *count* Shorts before *episode* showed."""
    try:
        rows = dub_long.rows_before(record_path(config, project_root), episode, count)
        return {str(key) for row in rows for key in (row.get("older") or {}).values()}
    except Exception as exc:  # noqa: BLE001 — then any of them may come back
        logger.info("[%s] what the last Shorts showed is unreadable: %s",
                    getattr(config, "slug", "?"), exc)
        return set()


def for_episode(config, episode: int, *, folder: Path, headline: str = "", story: str = "",
                project_root: Optional[Path] = None) -> Optional["ShortLooks"]:
    """The English hook Short's older pictures, None where the switch is off."""
    if not enabled(config):
        return None
    return ShortLooks(config, episode_num=episode, folder=folder, headline=headline,
                      story=story, resting=shown_before(config, episode, project_root=project_root))


def for_dub(config, episode: int, *, folder: Path,
            project_root: Optional[Path] = None) -> Optional["ShortLooks"]:
    """What the English hook Short showed, for a dub of it; None when it showed
    nothing older or wrote nothing down."""
    try:
        row = dub_long.row_of(record_path(config, project_root), episode) or {}
        chosen = {int(beat): str(key) for beat, key in (row.get("older") or {}).items()}
    except Exception as exc:  # noqa: BLE001 — the dub shows the day's own picture
        logger.warning("[%s] the older pictures of ep%s's Short are unreadable: %s",
                       getattr(config, "slug", "?"), episode, exc)
        return None
    return (ShortLooks(config, episode_num=episode, folder=folder, chosen=chosen)
            if chosen and enabled(config) else None)


class ShortLooks:
    """One Short's older pictures: asked for by ``short_from_long.shots_for``
    once its beats are cut, then read by the metrics and the Short's dubs.

    *headline* and *story* are what the Short is about, in English. *chosen*
    (``{beat: gallery id}``) is for a dub: exactly what the English Short shows.
    *resting* are the ids that the last Shorts showed."""

    def __init__(self, config, *, episode_num: int, folder: Path, headline: str = "",
                 story: str = "", chosen: Optional[Mapping[int, str]] = None,
                 resting: Collection[str] = (), manifest: Optional[Mapping] = None,
                 fetch: Optional[Callable[[dict], Optional[Path]]] = None):
        self.config, self.episode, self.folder = config, int(episode_num), Path(folder)
        self.headline, self.story, self.chosen = headline, story, chosen
        self.resting, self.manifest, self._fetch = resting, manifest, fetch
        #: ``{beat: gallery id}`` of what it shows, once it has been asked, and
        #: the words said on those beats.
        self.on: Dict[int, str] = {}
        self.said: Dict[int, str] = {}

    def __call__(self, beats: Sequence[Beat], taken: Collection[int] = ()) -> Dict[int, Shot]:
        try:
            from engine import gallery_library

            if self.manifest is None:
                self.manifest = gallery_library.load_manifest()
            if self._fetch is None:
                self.folder.mkdir(parents=True, exist_ok=True)
                self._fetch = lambda entry: gallery_library._download_entry(entry, self.folder)
            free = [i for i in range(1, len(beats) - KEEP_LAST) if i not in taken]
            shots = self._chosen(free) if self.chosen is not None else self._fitting(beats, free)
            self.said = {i: beats[i].text for i in shots}
            return {i: shots[i] for i in sorted(shots)}
        except Exception as exc:  # noqa: BLE001 — the day's own picture is there
            logger.warning("[%s] ep%s: no older pictures in the Short (%s)",
                           getattr(self.config, "slug", "?"), self.episode, exc)
            self.on = {}
            return {}

    def record(self, *, date: str = "", project_root: Optional[Path] = None) -> Optional[dict]:
        """Write down what the Short shows, nothing older included: then its
        dubs show nothing older either. Never raises."""
        try:
            shown = sorted(self.on.items())
            row = {"episode": self.episode, "date": date,
                   "older": {str(beat): key for beat, key in shown},
                   # For a look by eye (scripts/shown_pictures.py).
                   "said": {str(beat): self.said.get(beat, "")[:SAID_MAX] for beat, _ in shown}}
            dub_long.save_row(record_path(self.config, project_root), row)
            return row
        except Exception as exc:  # noqa: BLE001 — a record is never publish-critical
            logger.warning("[%s] ep%s: the Short's older pictures are not written down (%s)",
                           getattr(self.config, "slug", "?"), self.episode, exc)
            return None

    def _shot(self, entry: Mapping) -> Optional[Shot]:
        """One look at the picture of a gallery row, whole."""
        path = self._fetch(entry)
        if path is None:
            return None
        if entry.get("intended_use") != "segment_card":
            return Shot(Path(path), 0.0)
        from engine.short_from_long import windows

        # The travel ends where the most is to be seen, and is short enough
        # that its subject is in the window all the way.
        places = windows(Path(path), 2)
        return Shot(Path(path), 0.0, pan=(places[1], places[0])) if len(places) == 2 else None

    def _chosen(self, free: Sequence[int]) -> Dict[int, Shot]:
        ids = {str(k): int(i) for i, k in (self.chosen or {}).items() if int(i) in free}
        shots: Dict[int, Shot] = {}
        for row in (self.manifest.get("images") or []) if ids else []:
            beat = ids.get(str(row.get("image_id") or ""))
            shot = self._shot(row) if beat is not None and beat not in shots else None
            if shot is not None:
                shots[beat] = shot
                self.on[beat] = str(row["image_id"])
        return shots

    def _fitting(self, beats: Sequence[Beat], free: Sequence[int]) -> Dict[int, Shot]:
        cuts = []
        for beat in beats:
            plain = library._plain(beat.text)
            cuts.append(library.Cut(0, beat.start, beat.seconds,
                                    library._also(library._roots(plain)),
                                    library._also(library._content(plain))))
        said = frozenset().union(*(c.said for c in cuts))
        told = library._also(library._content(library._plain(self.headline)), library._PLACE_OF)
        story = library.Story(
            library._also(library._roots(library._plain(f"{self.headline} {self.story}")),
                          library._PLACE_OF), told, said, told | said)
        stock: List[library.Picture] = []
        seen: set = set()       # a scene drawn upright and wide is one picture
        for use, worth in (("social", 1.0), ("segment_card", WIDE_WORTH)):
            stock += [replace(p, worth=p.worth * worth) for p in library.older_pictures(
                self.config, self.episode, self.manifest, resting=self.resting,
                use=use, seen=seen)]
        today = library._picture(self.headline)
        placed: library.Placed = {i: (today, Path()) for i in range(len(beats)) if i not in free}
        shots: Dict[int, Shot] = {}

        def fetch(entry: dict) -> Optional[Path]:
            shot = self._shot(entry)
            made[str(entry.get("image_id"))] = shot
            return shot.path if shot is not None else None

        made: Dict[str, Optional[Shot]] = {}
        for i in library._place_older(
                cuts, {0: story}, stock, placed,
                bool(getattr(self.config, "narrative_mode", False)), fetch):
            picture = placed[i][0]
            shots[i], self.on[i] = made[picture.id], picture.id
            logger.info("Short: %4.1fs %s <- %s", beats[i].start, picture.text[:90],
                        beats[i].text[:80])
        return shots
