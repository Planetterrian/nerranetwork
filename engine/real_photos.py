"""Photographs of the real thing, for the stories about it (Dec 28 2026).

WHY: every picture in the videos is drawn by an image model, and a model draws
a named spacecraft, rocket, telescope or world wrongly: a rover with six wheels
in the wrong places, a rocket that never flew. In the 35 episodes before this,
173 of 323 Fascinating Frontiers headlines and 185 of 301 SpaceX Daily ones
named something a camera has already seen, and most of those photographs are in
the public domain.

THE LIBRARY is ``site/data/real_photos.json``. Nothing is searched for while an
episode is made: every photograph in it was looked at first (Actions "Find real
photos", ``scripts/find_real_photos.py``) for what it shows, whose it is and
what the crop keeps. Public domain, CC0 and CC BY only. The same job stores each
crop with the network's own files (:data:`STORE`), so a render never depends on
an agency's server; the original is only the fallback.

THE RULES, each kept in code here or by ``tests/test_real_photos_2026_12_28.py``:

* a photograph appears only inside a story that names its subject;
* it is credited on the picture for as long as it is on screen, and again in the
  video's description;
* it is never handed to an image or video model, never uploaded to the gallery
  of generated pictures, and never a video's first picture or its thumbnail;
* nobody in it can be recognised.

The choice is arithmetic on the show and the episode number, so the Russian and
French videos of an episode show the photographs the English one does. Everything
here is best-effort: any failure means the drawn picture is shown as before.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import time
import zlib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

LIBRARY_PATH = Path(__file__).resolve().parent.parent / "site" / "data" / "real_photos.json"

#: What may be shown in a video that carries sponsors. Never share-alike,
#: never non-commercial.
LICENCES = ("public domain", "CC0", "CC BY 2.0", "CC BY 2.5", "CC BY 3.0", "CC BY 4.0")
#: How particular a subject is. A story about a rover on Mars shows the rover.
KINDS = ("craft", "place", "world", "sky")
#: The delivered size of a generated picture, which these are cropped to.
SIZES = {"16:9": (2816, 1584), "9:16": (1584, 2816)}
#: A photograph smaller than this across the crop looks soft on a phone.
MIN_CROP = {"16:9": 1280, "9:16": 900}
#: Photographs in one story of a long video, and in one Short.
PER_STORY = 2
PER_SHORT = 2
#: Where the crops are kept: a prefix of its own in the public bucket.
R2_PREFIX = "photos"
STORE = f"https://audio.nerranetwork.com/{R2_PREFIX}"
#: What a render may fetch from the original's own server (some NASA files
#: are over 100 MB), and what the job that stores the crops may.
MAX_BYTES = 60 * 1024 * 1024
STORE_MAX_BYTES = 400 * 1024 * 1024
MAX_PIXELS = 300_000_000
#: Waits after an original's server says "not now". Commons does, to a burst.
RETRY_WAITS_S = (4, 12)
_HEADERS = {"User-Agent": "photo-library/1.0 (python-requests)"}
_TIMEOUT_S = 45


@dataclass(frozen=True)
class Subject:
    """Something that has been photographed, and the names a story gives it."""

    key: str
    kind: str
    #: As a story writes them; a run of ``#`` is a number ("Flight #").
    names: Tuple[str, ...]
    #: One of these must be in the story too, when the name is also a word.
    beside: Tuple[str, ...] = ()
    #: The name means something else when one of these is there.
    unless: Tuple[str, ...] = ()

    def at(self, text: str, around: str = "") -> int:
        """Where *text* first names it, or -1. *around* is the rest of its
        story, where a ``beside`` word counts too."""
        low = text.lower()
        if any(w.lower() in low for w in self.unless):
            return -1
        hits = [m.start() for name in self.names
                for m in [_name_re(name).search(text)] if m]
        if not hits:
            return -1
        near = f"{low}\n{around.lower()}"
        if self.beside and not any(_name_re(w.lower()).search(near) for w in self.beside):
            return -1
        return min(hits)


@lru_cache(maxsize=None)
def _name_re(name: str) -> "re.Pattern[str]":
    body = re.sub(r"(?:\\#)+", lambda _m: r"\d+", re.escape(name))
    return re.compile(rf"(?<![\w-]){body}(?![\w-])")


@dataclass(frozen=True)
class Photo:
    id: str
    subjects: Tuple[str, ...]
    shows: str
    credit: str
    licence: str
    page: str
    url: str
    #: The middle of what matters in it (0..1), which a crop is built around.
    focus: Tuple[float, float] = (0.5, 0.5)
    #: Another middle for the upright crop, when the subject needs one.
    focus_upright: Optional[Tuple[float, float]] = None
    #: Which ways up it can be shown without losing its subject.
    wide: bool = True
    upright: bool = True
    #: An upright photograph a wide frame shows whole, over a soft dark copy of
    #: itself: a rocket on its pad has no wide crop.
    fit: bool = False
    #: A border or a line of print cut off first: left, top, right, bottom (0..1).
    trim: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)

    @property
    def attribution(self) -> bool:
        """True when the licence asks for its own name and a link."""
        return self.licence.startswith("CC BY")

    @property
    def credit_line(self) -> str:
        """Whose it is, as it stands on the picture."""
        return f"{self.credit}, {self.licence}" if self.attribution else self.credit


@dataclass(frozen=True)
class Library:
    subjects: Mapping[str, Subject]
    photos: Tuple[Photo, ...]

    def of(self, subject: str) -> List[Photo]:
        """The photographs of *subject*, those that are mainly of it first."""
        return ([p for p in self.photos if p.subjects[0] == subject]
                + [p for p in self.photos if subject in p.subjects[1:]])


def _photo(row: dict) -> Photo:
    upright_focus = row.get("focus_upright")
    return Photo(
        id=str(row["id"]), subjects=tuple(row["subjects"]), shows=str(row["shows"]),
        credit=str(row["credit"]), licence=str(row["licence"]), page=str(row["page"]),
        url=str(row["url"]),
        focus=tuple(float(v) for v in row.get("focus") or (0.5, 0.5)),
        focus_upright=(tuple(float(v) for v in upright_focus) if upright_focus else None),
        wide=bool(row.get("wide", True)), upright=bool(row.get("upright", True)),
        fit=bool(row.get("fit", False)),
        trim=tuple(float(v) for v in row.get("trim") or (0, 0, 0, 0)),
    )


@lru_cache(maxsize=4)
def library(path: Optional[Path] = None) -> Library:
    """The library, or an empty one when it cannot be read. Never raises."""
    try:
        data = json.loads(Path(path or LIBRARY_PATH).read_text(encoding="utf-8"))
        subjects = {
            key: Subject(key=key, kind=str(row.get("kind") or "world"),
                         names=tuple(row["names"]), beside=tuple(row.get("beside") or ()),
                         unless=tuple(row.get("unless") or ()))
            for key, row in (data.get("subjects") or {}).items()}
        return Library(subjects, tuple(_photo(r) for r in data.get("photos") or []))
    except Exception as exc:  # noqa: BLE001 - no library, no photographs
        logger.warning("Real photos: the library could not be read (%s)", exc)
        return Library({}, ())


def enabled(config) -> bool:
    """``youtube.real_photos``."""
    return bool(getattr(getattr(config, "youtube", None), "real_photos", False))


# -------------------------------------------------------------- the choice

def subjects_in(text: str, lib: Optional[Library] = None, *, around: str = "") -> List[str]:
    """The subjects *text* names: the most particular kind first (a rover
    before its planet), then in the order they are named. *around* is the
    story *text* belongs to (:meth:`Subject.at`)."""
    lib = lib or library()
    found = []
    for key, subject in lib.subjects.items():
        at = subject.at(text or "", around or "")
        if at >= 0:
            kind = KINDS.index(subject.kind) if subject.kind in KINDS else len(KINDS)
            found.append((kind, at, key))
    return [key for _kind, _at, key in sorted(found)]


def _first_sentences(text: str, limit: int = 2) -> str:
    return " ".join(re.split(r"(?<=[.!?])\s+", " ".join(str(text or "").split()))[:limit])


def _stride(n: int) -> int:
    """A step that visits all *n* photographs before it returns to one."""
    return next((s for s in range(2, n + 2) if math.gcd(s, n) == 1), 1) if n > 2 else 1


class Chooser:
    """One video's photographs: none twice, and a different start each episode."""

    def __init__(self, slug: str, episode: int, lib: Optional[Library] = None):
        self.lib = lib or library()
        self.turn = int(episode) + zlib.crc32(str(slug).encode())
        self.used: set = set()

    def take(self, headline: str, story: str = "", *, limit: int = PER_STORY,
             upright: bool = False) -> List[Photo]:
        """Up to *limit* photographs for one story: of what its headline names,
        else of what its first two sentences name."""
        subjects = subjects_in(headline, self.lib, around=story)
        # The planet a named rover stands on is the same story; a second
        # telescope or rocket named further on is somebody else's.
        for key in subjects_in(_first_sentences(story), self.lib, around=story):
            if key not in subjects and (not subjects or self.lib.subjects[key].kind == "world"):
                subjects.append(key)
        out: List[Photo] = []
        for key in subjects:
            pool = [p for p in self.lib.of(key) if (p.upright if upright else p.wide)]
            if not pool:
                continue
            start = self.turn * _stride(len(pool))
            for i in range(len(pool)):
                photo = pool[(start + i) % len(pool)]
                if photo.id in self.used:
                    continue
                self.used.add(photo.id)
                out.append(photo)
                if len(out) >= limit:
                    return out
        return out


# ------------------------------------------------------------- the picture

def crop_box(size: Tuple[int, int], aspect: str, photo: Photo) -> Tuple[int, int, int, int]:
    """The largest *aspect* window of the photograph around its subject."""
    left, top, right, bottom = photo.trim
    x0, y0 = size[0] * left, size[1] * top
    width, height = size[0] * (1 - right) - x0, size[1] * (1 - bottom) - y0
    want = SIZES[aspect][0] / SIZES[aspect][1]
    cw, ch = (width, width / want) if width / height < want else (height * want, height)
    focus = photo.focus_upright if aspect == "9:16" and photo.focus_upright else photo.focus
    x = min(max(size[0] * focus[0] - cw / 2, x0), x0 + width - cw)
    y = min(max(size[1] * focus[1] - ch / 2, y0), y0 + height - ch)
    return (round(x), round(y), round(x + cw), round(y + ch))


def crop_name(photo: Photo, aspect: str) -> str:
    """The crop's file name. It carries the recipe, so a crop whose centre was
    moved is another file and an old one is never served in its place."""
    tall = aspect == "9:16"
    recipe = json.dumps([photo.url, photo.trim, SIZES[aspect],
                         (photo.focus_upright or photo.focus) if tall else photo.focus,
                         photo.fit and not tall])
    safe = re.sub(r"[^A-Za-z0-9]+", "-", photo.id).strip("-")[:60]
    return (f"{safe}-{'tall' if tall else 'wide'}-"
            f"{hashlib.sha1(recipe.encode()).hexdigest()[:8]}.jpg")


def source_name(photo: Photo) -> str:
    """The file its original is fetched to, once for both of its crops."""
    return f"{hashlib.sha1(photo.url.encode()).hexdigest()[:12]}.source"


def _fetch(url: str, path: Path, max_bytes: int) -> Path:
    """*url*, an image, saved at *path*. Raises when it is anything else."""
    import requests

    for wait in (*RETRY_WAITS_S, None):
        with requests.get(url, headers=_HEADERS, timeout=_TIMEOUT_S, stream=True) as resp:
            if resp.status_code in (429, 500, 502, 503) and wait is not None:
                time.sleep(wait)
                continue
            resp.raise_for_status()
            if not str(resp.headers.get("content-type") or "").startswith("image/"):
                raise ValueError(f"not an image: {resp.headers.get('content-type')}")
            part, size = path.with_name(path.name + ".part"), 0
            with part.open("wb") as fh:
                for chunk in resp.iter_content(1 << 18):
                    size += len(chunk)
                    if size > max_bytes:
                        raise ValueError(f"over {max_bytes >> 20} MB")
                    fh.write(chunk)
        part.replace(path)
        return path
    raise RuntimeError("unreachable")


def _whole(im):
    """An upright photograph, whole, in the middle of a wide frame over a soft,
    dark copy of itself."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    height = min(SIZES["16:9"][1], im.height) // 2 * 2
    width = round(height * SIZES["16:9"][0] / SIZES["16:9"][1])
    back = ImageOps.fit(im, (width // 8, height // 8), Image.BILINEAR).filter(
        ImageFilter.GaussianBlur(height / 8 / 14))
    frame = ImageEnhance.Brightness(back).enhance(0.42).resize((width, height), Image.BICUBIC)
    im = im.resize((round(im.width * height / im.height), height), Image.LANCZOS)
    # Its sides melt into the copy over a few pixels: no hard card on a blur.
    soft = max(8, height // 40)
    ramp = Image.linear_gradient("L").rotate(90).resize((soft, height))
    mask = Image.new("L", im.size, 255)
    mask.paste(ramp, (0, 0))
    mask.paste(ImageOps.mirror(ramp), (im.width - soft, 0))
    frame.paste(im, ((width - im.width) // 2, 0), mask)
    return frame


def _cut(source: Path, photo: Photo, aspect: str):
    """The crop itself, at most the size of a generated picture and never
    enlarged. Raises when there is too little of the photograph for it."""
    from PIL import Image, ImageOps

    target = SIZES[aspect]
    with Image.open(source) as im:
        if im.width * im.height > MAX_PIXELS:
            raise ValueError(f"{im.width}x{im.height} is too large to open")
        # A JPEG can be read at a half or a quarter: enough, and quick.
        im.draft("RGB", (target[0] * 2, target[1] * 2))
        im = ImageOps.exif_transpose(im).convert("RGB")
        if photo.fit and aspect == "16:9":
            left, top, right, bottom = photo.trim
            im = _whole(im.crop((round(im.width * left), round(im.height * top),
                                 round(im.width * (1 - right)),
                                 round(im.height * (1 - bottom)))))
        else:
            im = im.crop(crop_box(im.size, aspect, photo))
    if im.width < MIN_CROP[aspect]:
        raise ValueError(f"only {im.width} px across the crop")
    return im.resize(target, Image.LANCZOS) if im.width > target[0] else im


def prepare(photo: Photo, aspect: str, folder: Path, *, stored: bool = True,
            max_bytes: int = MAX_BYTES) -> Optional[Path]:
    """The photograph cropped for *aspect* and saved in *folder*: the network's
    stored crop, else one made from the original. ``None`` on any failure."""
    folder = Path(folder)
    out = folder / f"real_{crop_name(photo, aspect)}"
    if out.exists() and out.stat().st_size:
        return out
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if stored:
            try:
                return _fetch(f"{STORE}/{crop_name(photo, aspect)}", out, MAX_BYTES)
            except Exception as exc:  # noqa: BLE001 - the original is next
                logger.info("Real photos: no stored crop of %s (%s)", photo.id, exc)
        source = folder / f"real_{source_name(photo)}"
        if not (source.exists() and source.stat().st_size):
            _fetch(photo.url, source, max_bytes)
        part = out.with_name(out.name + ".part")
        _cut(source, photo, aspect).save(part, format="JPEG", quality=92)
        part.replace(out)
        return out
    except Exception as exc:  # noqa: BLE001 - the drawn picture stays
        logger.warning("Real photos: %s not used (%s)", photo.id, exc)
        return None


# ---------------------------------------------------------------- a video

@dataclass
class Shown:
    """The photographs one video shows, by the picture file on screen."""

    by_path: Dict[Path, Photo] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.by_path)

    @property
    def photos(self) -> List[Photo]:
        return list(dict.fromkeys(self.by_path.values()))

    def windows(self, shots: Sequence[Tuple[Path, float]], *, until: Optional[float] = None,
                lang: str = "en") -> List[Tuple[float, float, Tuple[str, ...]]]:
        """``[(start, end, lines)]``: the :func:`label` of each photograph among
        *shots* (``(picture, seconds)`` in screen order), none past *until*."""
        out: List[Tuple[float, float, Tuple[str, ...]]] = []
        at = 0.0
        for path, seconds in shots:
            photo = self.by_path.get(Path(path))
            end = at + float(seconds)
            if photo is not None:
                stop = end if until is None else min(end, float(until))
                if stop - at >= 0.8:
                    text = label(photo, lang)
                    if out and out[-1][2] == text and at - out[-1][1] < 0.05:
                        out[-1] = (out[-1][0], stop, text)
                    else:
                        out.append((at, stop, text))
            at = end
        return out

    def only(self, shots: Sequence[Tuple[Path, float]]) -> "Shown":
        """Those of them that *shots* really shows."""
        on = {Path(p) for p, _s in shots}
        return Shown({p: ph for p, ph in self.by_path.items() if p in on})

    def ids(self) -> str:
        return " ".join(p.id for p in self.photos)

    def description(self, lang: str = "en") -> str:
        """The block of credits for the video's description, or ``""``."""
        if not self.by_path:
            return ""
        lines = [_HEADING.get(lang, _HEADING["en"])]
        for photo in self.photos:
            line = f"{photo.shows}: {photo.credit_line}"
            if photo.attribution:
                line += f", cropped, {photo.page}"
            lines.append(line)
        return "\n".join(lines)


_HEADING = {
    "en": "Real photographs in this video (the other pictures are AI-generated):",
    "ru": "Настоящие фотографии в этом видео (остальные изображения созданы ИИ):",
    "fr": "Photographies réelles dans cette vidéo (les autres images sont générées par IA) :",
}
_PHOTO_WORD = {"en": "Photo:", "ru": "Фото:", "fr": "Photo :"}


def label(photo: Photo, lang: str = "en") -> Tuple[str, ...]:
    """The lines that stand on the picture: what it shows, then whose it is. A
    dub's viewers do not read English, so theirs says whose it is alone. Every
    line in the library fits ``engine.titles.PHOTO_LABEL_MAX``."""
    credit = f"{_PHOTO_WORD.get(lang, _PHOTO_WORD['en'])} {photo.credit_line}"
    return (photo.shows, credit) if lang == "en" else (credit,)


def for_windows(config, windows, *, episode_num: int, folder: Path,
                per_story: int = PER_STORY) -> Tuple[Dict[int, List[Path]], Shown]:
    """The photographs of a long video's stories: ``{window index: pictures}``.

    *windows* are ``engine.story_body.StoryWindow``: ``title`` is the chapter,
    ``context`` its story, ``shots`` zero for what is not a story. The lead
    story gets one more, for the opening that speaks its headline. Never raises.
    """
    own: Dict[int, List[Path]] = {}
    shown = Shown()
    if not enabled(config):
        return own, shown
    try:
        chooser = Chooser(getattr(config, "slug", ""), episode_num)
        lead = next((i for i, w in enumerate(windows) if w.shots), None)
        for i, window in enumerate(windows):
            if not window.shots:
                continue
            for photo in chooser.take(window.title, window.context,
                                      limit=per_story + (1 if i == lead else 0)):
                path = prepare(photo, "16:9", folder)
                if path is not None:
                    own.setdefault(i, []).append(path)
                    shown.by_path[path] = photo
        logger.info("Real photos: %d for %d stories of the long video",
                    len(shown.by_path), len(own))
    except Exception as exc:  # noqa: BLE001 - the drawn pictures stay
        logger.warning("Real photos: none for the long video (%s)", exc)
    return own, shown


def weave(schedule: Sequence[Tuple[Path, float]], windows,
          own: Mapping[int, Sequence[Path]]) -> List[Tuple[Path, float]]:
    """*schedule* with each story's photographs taken in turn with its drawn
    pictures: drawn, photograph, drawn, photograph. The cuts do not move. A
    story shown in one shot shows its photograph; the video's first shot is
    never one. The opening before the lead story, which speaks its headline,
    shows the lead's first photograph and the lead story the rest."""
    slots = [(Path(p), float(s)) for p, s in schedule or []]
    if not slots or not own:
        return slots
    spans = [(float(w.start), float(w.end)) for w in windows]
    lead = min(own)
    own = {i: [Path(p) for p in ps] for i, ps in own.items() if ps}
    first_story = next((i for i, w in enumerate(windows) if w.shots), None)
    if lead == first_story and lead > 0 and own.get(lead):
        opening = [i for i in range(lead) if not windows[i].shots]
        if opening == list(range(lead)):
            own[0] = own[lead][:1]
            own[lead] = own[lead][1:] or own[lead]
    members: Dict[int, List[int]] = {}
    at = 0.0
    for n, (_p, seconds) in enumerate(slots):
        middle = at + seconds / 2
        at += seconds
        for i, (start, end) in enumerate(spans):
            if start <= middle < end:
                members.setdefault(i, []).append(n)
                break
    out = list(slots)
    for i, photos in own.items():
        idx = members.get(i) or []
        if not idx or not photos:
            continue
        drawn = list(dict.fromkeys(slots[n][0] for n in idx))
        if len(idx) == 1 and idx[0] > 0:
            order = photos[:1]
        else:
            order = [p for pair in _turns(drawn, photos) for p in pair]
        for k, n in enumerate(idx):
            pick = order[k % len(order)]
            if n > 0 and pick == out[n - 1][0] and len(order) > 1:
                pick = order[(k + 1) % len(order)]
            out[n] = (pick, slots[n][1])
    return out


def _turns(drawn: Sequence[Path], photos: Sequence[Path]) -> List[List[Path]]:
    return [[*drawn[i:i + 1], *photos[i:i + 1]] for i in range(max(len(drawn), len(photos)))]


def for_short(config, beats, *, episode_num: int, headline: str, story: str,
              folder: Path, taken: Sequence[int] = (),
              limit: int = PER_SHORT) -> Tuple[Dict[int, Path], Shown]:
    """The photographs of a Short: ``{beat index: picture}``.

    A photograph is a beat's second framing, on the beat whose words name its
    subject when there is one, else on the next free beat after the first.
    *taken* are beats told by a clip. Never raises.
    """
    own: Dict[int, Path] = {}
    shown = Shown()
    if not enabled(config):
        return own, shown
    try:
        lib = library()
        free = [i for i, beat in enumerate(beats)
                if beat.cut is not None and i not in set(taken)]
        for photo in Chooser(getattr(config, "slug", ""), episode_num, lib).take(
                headline, story, limit=limit, upright=True):
            if not free:
                break
            named = [i for i in free if set(photo.subjects) & set(subjects_in(beats[i].text, lib))]
            later = [i for i in free if i > 0]
            at = (named or later or free)[0]
            path = prepare(photo, "9:16", folder)
            if path is None:
                continue
            free.remove(at)
            own[at] = path
            shown.by_path[path] = photo
        logger.info("Real photos: %d in the Short (%s)", len(own), shown.ids() or "none")
    except Exception as exc:  # noqa: BLE001 - the drawn pictures stay
        logger.warning("Real photos: none for the Short (%s)", exc)
    return own, shown
