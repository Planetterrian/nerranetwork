"""A Short shown in the long video's own pictures (Dec 28 2026).

Patrick, Dec 28 2026, on the xAI bill: "we should really get this under
control". On ten English shows the hook Short is watched by one to six
people, and it bought five upright pictures of its own every day
(engine/short_storyboard.py), about $25 a month. With
``youtube.shorts_own_pictures: false`` it buys none.

The episode has already paid for a wide picture of the same story: the scene
writer puts the hook's story first, and on a day without a long video it is
the one picture that is drawn. It arrives 2816x1584, and an upright window of
its full height is a third of its width, so one wide picture holds three
upright ones side by side:

1. :func:`own_story` picks the long video's pictures of the Short's own story:
   the first, and any other whose words the Short itself speaks. Never a
   picture of the day's other stories, which is what a Short showed before the
   storyboard.
2. :func:`windows` cuts each into the upright windows where most is to be
   seen, the best first.
3. :func:`shots_for` lays them over the narration: a window, closer on its
   subject, then a slow travel across the wide picture to the next one. No
   framing is shown twice, and every change falls on the end of a phrase.

Every function returns nothing rather than raise, and the caller then falls
back to the show's library pictures, as it does when a picture fails.
"""

from __future__ import annotations

import itertools
import logging
import math
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Collection, Dict, List, Mapping, Optional, Sequence, Tuple

from engine.short_storyboard import (
    CLOSE_ZOOM,
    Beat,
    Shot,
    _clip_shots,
    _tokens,
    plan_beats,
    standout,
    subject_point,
)

logger = logging.getLogger(__name__)

#: The most wide pictures one Short shows.
MAX_PICTURES = 5
#: Upright windows cut from each and looks at each, by how many pictures the
#: Short has: seven to ten looks in all, one every three to five seconds.
_WINDOWS_PER_PICTURE = {1: 3, 2: 2, 3: 2}
_LOOKS_PER_PICTURE = {1: 7, 2: 4, 3: 3}
#: Two windows of one picture stand at least this far apart (shares of its
#: width; a window is 0.32 of it), so they never show the same thing.
MIN_APART = 0.21
#: A window holds at least this share of what the best one holds, and is at
#: least this sharp beside it. Where the rest of the picture is empty or out of
#: focus (a pupil before a blurred classroom, Dec 29 2026: eight seconds of
#: blur), the others keep the subject in the frame, to one side, this far apart.
MIN_CONTENT = 0.45
MIN_SHARP = 0.8
NEAR_APART = 0.11
#: The travel: this share of the picture's width a second, and no more than
#: this in one shot. Slow enough that nothing smears on a phone.
PAN_PER_SECOND = 0.05
PAN_MAX = 0.26
#: This share of a picture's own words has to be spoken in the Short.
SPOKEN_SHARE = 0.55


def enabled(config) -> bool:
    """Whether the show's hook Short buys no pictures of its own."""
    return not bool(getattr(getattr(config, "youtube", None),
                            "shorts_own_pictures", True))


@dataclass(frozen=True)
class Window:
    """An upright picture cut out of a wide one."""

    path: Path
    #: The wide picture, and where the window stands on it (the centre, in
    #: shares of the width).
    source: Path
    centre: float


def own_story(pictures: Sequence[Path], contexts: Sequence[str] = (), said: str = "",
              *, whole_episode: bool = False) -> List[Path]:
    """The long video's *pictures* of the Short's own story, in story order.

    *contexts* are the words or the headline each was drawn for, by the number
    in its name (``grok_03.jpeg`` is the fourth). A narrative episode is one
    story, so every picture of it is the Short's (*whole_episode*). Otherwise
    it is the first, which the scene writer draws for the hook, and those whose
    words are among the ones *said* in the Short.
    """
    pics = [Path(p) for p in pictures or [] if p and Path(p).exists()]
    if whole_episode:
        return pics[:MAX_PICTURES]
    spoken = _tokens(said)
    kept = pics[:1]
    for pic in pics[1:]:
        m = re.match(r"grok_(\d+)\.", pic.name)
        index = int(m.group(1)) if m else -1
        words = _tokens(contexts[index]) if 0 <= index < len(contexts) else frozenset()
        if len(words) >= 3 and len(words & spoken) >= SPOKEN_SHARE * len(words):
            kept.append(pic)
    return kept[:MAX_PICTURES]


def windows(picture: Path, count: int = 3) -> List[float]:
    """Where up to *count* upright windows stand on a wide picture (centres,
    in shares of its width): first the one that holds its subject whole, then
    the ones that add most to what has been shown. ``[]`` when the picture is
    not wide or cannot be read."""
    from PIL import Image

    try:
        with Image.open(picture) as im:
            share = (im.height * 9 / 16) / im.width
        if not 0.0 < share < 0.6:
            return []
        seen = standout(Path(picture))
        w, h = seen.w, seen.h
        # Only what stands out, as subject_point reads it.
        floor = sorted(seen.weights)[int(len(seen.weights) * 0.6)]
        columns = [sum(max(0.0, seen.weights[y * w + x] - floor) for y in range(h))
                   for x in range(w)]
        drawn = [sum(seen.drawn[y * w + x] for y in range(h)) for x in range(w)]
        crisp = [sum(seen.drawn[y * w + x] * seen.sharp[y * w + x] for y in range(h))
                 for x in range(w)]
        size = max(1, round(share * w))
        places = [range(x, x + size) for x in range(0, w - size + 1)]
        # What stands at the edge of a window is cut in two: it counts less.
        inner = [math.sin(math.pi * (k + 0.5) / size) ** 1.5 for k in range(size)]

        def worth(*chosen: range) -> float:
            held: Dict[int, float] = {}
            for place in chosen:
                for k, x in enumerate(place):
                    held[x] = max(held.get(x, 0.0), columns[x] * inner[k])
            return sum(held.values())

        def sharp(place: range) -> float:
            return sum(crisp[x] for x in place) / max(1.0, sum(drawn[x] for x in place))

        first = max(places, key=worth)

        def again(place: range) -> float:
            return sum(columns[x] for x in place if x in first)

        full = [p for p in places if worth(p) >= MIN_CONTENT * worth(first)
                and sharp(p) >= MIN_SHARP * sharp(first)]
        same = [p for p in places if again(p) >= MIN_CONTENT * again(first)]
        # The others show something new, further off or nearer by; where there
        # is nothing else to see, the subject again from its two sides.
        ways = ((full, MIN_APART, lambda s: worth(first, *s)),
                (full, NEAR_APART, lambda s: worth(first, *s)),
                (same, NEAR_APART, lambda s: sum(again(p) for p in s)))
        for more in range(min(count, 3) - 1, 0, -1):
            for among, gap, value in ways:
                sets = [s for s in itertools.combinations(among, more)
                        if all(abs(p.start - q.start) >= gap * w
                               for p, q in itertools.combinations((first, *s), 2))]
                if sets:
                    others = sorted(max(sets, key=value), key=worth, reverse=True)
                    return [round((p.start + size / 2) / w, 3) for p in (first, *others)]
        return [round((first.start + size / 2) / w, 3)]
    except Exception as exc:  # noqa: BLE001 — the caller has a fallback
        logger.warning("Short from the long video: no windows in %s (%s)", picture, exc)
        return []


def cut_windows(pictures: Sequence[Path], folder: Path) -> List[Window]:
    """The upright pictures of a Short, cut from the wide ones and saved in
    *folder*, in story order and the best of each picture first. ``[]`` when
    fewer than two could be cut: a Short never stands on one still."""
    from PIL import Image

    pics = [Path(p) for p in pictures or []]
    out: List[Window] = []
    try:
        Path(folder).mkdir(parents=True, exist_ok=True)
        for i, pic in enumerate(pics):
            centres = windows(pic, _WINDOWS_PER_PICTURE.get(len(pics), 1))
            if not centres:
                continue
            with Image.open(pic) as im:
                wide = im.convert("RGB")
            size = round(wide.height * 9 / 16)
            for k, centre in enumerate(centres):
                left = min(max(0, round(centre * wide.width - size / 2)), wide.width - size)
                path = Path(folder) / f"window_{i:02d}_{k}.jpeg"
                wide.crop((left, 0, left + size, wide.height)).save(path, quality=95)
                out.append(Window(path, pic, centre))
    except Exception as exc:  # noqa: BLE001 — the caller has a fallback
        logger.warning("Short from the long video: windows not cut (%s)", exc)
        return []
    return out if len(out) >= 2 else []


def _looks(row: Sequence[Window], count: int, *, clipped: bool = False) -> List[Shot]:
    """Up to *count* looks at one wide picture, in the order they are shown and
    each once (their ``seconds`` are set later): its best window, closer on the
    subject, on to the next window, closer there, the last window, and back to
    where it began. *clipped*: a clip made from the first window has just
    played, so nothing of that window follows until the way back."""
    def close(win: Window) -> Shot:
        return Shot(win.path, 0.0, zoom=CLOSE_ZOOM, focus=subject_point(win.path))

    def travel(a: Window, b: Window) -> Shot:
        return Shot(a.source, 0.0, pan=(a.centre, b.centre))

    first, others = row[0], list(row[1:])
    start = [Shot(first.path, 0.0), close(first)]
    middle = [travel(first, others[0]), close(others[0])] if others else []
    for win in others[1:]:
        middle += [Shot(win.path, 0.0), close(win)]
    if clipped:
        back = [travel(others[-1], first), close(first)] if others else []
        return (middle + back)[:count - 1]
    return (start + middle + ([travel(others[-1], first)] if others else []))[:count]


def _timed(look: Shot, seconds: float) -> Shot:
    """*look* with its length. A travel ends where it was going and goes only
    as far as its time allows, so it never opens on the framing before it."""
    pan = look.pan
    if pan is not None:
        reach = min(PAN_MAX, PAN_PER_SECOND * seconds, abs(pan[1] - pan[0]))
        pan = (round(pan[1] - (reach if pan[1] >= pan[0] else -reach), 4), pan[1])
    return replace(look, seconds=seconds, pan=pan)


def shots_for(row: Sequence[Window], words, start_s: float, duration_s: float, *,
              end_card_s: float = 0.0,
              clips: Optional[Mapping[int, Tuple[Path, float]]] = None,
              photos: Optional[Callable[[Sequence[Beat]], Mapping[
                  int, Tuple[Path, Sequence[str]]]]] = None,
              older: Optional[Callable[[Sequence[Beat], Collection[int]],
                                       Mapping[int, Shot]]] = None) -> List[Shot]:
    """The Short's background from *row* (:func:`cut_windows`), one look to a
    beat, adding up to its length. *words*, *start_s* and *duration_s* as in
    ``engine.short_storyboard.plan_beats``. *clips* may hold the opening
    beat's, made from the first window. *photos* is asked, with the beats, for
    the real photographs that stand in for a look, and *older* for the show's
    older pictures (``engine.short_library``). ``[]`` without word timings: the
    caller shows the windows on a timer."""
    row = [w for w in row or [] if Path(w.path).exists() and Path(w.source).exists()]
    if len(row) < 2:
        return []
    try:
        pictures: Dict[Path, List[Window]] = {}
        for win in row:
            pictures.setdefault(win.source, []).append(win)
        clip = dict(clips or {}).get(0)
        clip = clip if clip and Path(clip[0]).exists() else None
        count = _LOOKS_PER_PICTURE.get(len(pictures), 2)
        looks = [look for i, group in enumerate(pictures.values())
                 for look in _looks(group, count, clipped=bool(clip) and i == 0)]
        beats = plan_beats(words, start_s, duration_s, len(looks) + (1 if clip else 0),
                           end_card_s=end_card_s)
        if len(beats) < 2:
            return []
        stands_in = {i: Shot(Path(path), 0.0, label=tuple(label)) for i, (path, label)
                     in (photos(beats) or {} if photos else {}).items()}
        if older:
            stands_in = {**older(beats, {0, *stands_in}), **stands_in}
        shots: List[Shot] = []
        for i, beat in enumerate(beats):
            left = beat.seconds
            if i == 0 and clip:
                made = _clip_shots(None, Path(clip[0]), float(clip[1]), beat, (0.5, 0.5),
                                   lead_in=False)
                shots += made or [Shot(Path(clip[0]), float(clip[1]), video=True)]
                left -= sum(s.seconds for s in shots)
                if left < 0.05:
                    continue
                # The clip cannot fill its beat: the next look comes early.
            other = stands_in.get(i)
            if other and Path(other.path).exists():
                shots.append(_timed(other, left))
            elif looks:
                shots.append(_timed(looks.pop(0), left))
            else:
                shots[-1] = replace(shots[-1], seconds=shots[-1].seconds + left)
        return shots
    except Exception as exc:  # noqa: BLE001 — the windows still play on a timer
        logger.warning("Short from the long video: no shots (%s)", exc)
        return []
