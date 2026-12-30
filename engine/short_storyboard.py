"""A Short is told in pictures of its own story (Dec 28 2026).

WHY: a hook Short is 35 seconds about ONE story, and it was shown with the
day's other stories. Its five vertical pictures were one per digest
headline (``engine.scene_briefs``), so after the first cut Fascinating
Frontiers put Mars and Webb under a spacewalk, and SpaceX a satellite dish
under Starship (docs/reviews/video_pipeline_review_2026_12_28.md, finding
3). The dub channels' second and third Shorts, the largest block of Shorts
views on the network, showed the hook's pictures under another story, in
reverse order.

Here a Short is planned the way an editor would cut it:

1. **Beats.** The narration inside the Short is cut into a few beats at
   sentence ends and clause ends, never in the middle of a name or a number
   (:func:`plan_beats`). The first beat is short, because the first cut is
   what tells a viewer the video is going somewhere.
2. **One picture per beat, all of the same story** (:func:`write_scenes`):
   one Grok text call reads the beats, the hook and what the digest reported,
   and writes a photographable scene for each. It reads Russian and French
   narration too, so a dub's own Short gets its own pictures.
3. **Two framings per picture** (:func:`shot_list`): the whole picture and a
   closer one around its subject (:func:`subject_point`). The delivered pictures are
   1584x2816, so the closer framing still has more pixels than the 1080x1920
   video and costs nothing. A Short changes every three to four seconds from
   five pictures, and no framing is ever shown twice.
4. **Clips never jump back.** A generated clip starts from its beat's
   picture. A still of that picture may lead INTO the clip, never follow it,
   and a clip a little shorter than its beat is slowed to fill it.

A Short that few people watch buys none of this (``youtube.shorts_own_pictures:
false``): ``engine.short_from_long`` tells it in the long video's picture of the
same story, with the beats, the framings and the clips planned here.

Everything is best-effort: any function here returns nothing rather than
raise, and the caller then renders the Short as before.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

#: Pictures in a hook Short, and in a dub channel's own window Short.
HOOK_PICTURES = 5
WINDOW_PICTURES = 4
#: The first beat's length: the opening clip's own (4 s), so the clip fills it.
OPENING_BEAT_S = 4.2
#: A framing is never shorter than this; a beat under twice it stays whole.
MIN_SHOT_S = 1.8
#: A beat with fewer visible seconds than this is not worth a picture.
MIN_BEAT_S = 2.4
#: How much closer the second framing is. 1584 px / 1.35 = 1173 px wide.
CLOSE_ZOOM = 1.35
#: A clip may play this much slower to fill its beat before it looks slow.
MAX_STRETCH = 1.2
#: Whisper's next word starts here or a touch later; the cut lands before it.
_CUT_LEAD_S = 0.08

_SENTENCE_END = (".", "!", "?", "…")
_CLAUSE_END = (",", ";", ":", "—", "–")
#: A token that ends in a full stop without ending a sentence.
_ABBREVIATION_RE = re.compile(
    r"^(?:[A-ZА-ЯЁ]\.)+$|^(?:U\.S|U\.K|Inc|Corp|Co|Ltd|Dr|Mr|Mrs|Ms|St|No|vs|"
    r"approx|est|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec|г|гг|руб|млн|"
    r"млрд|тыс|им|т\.е|т\.д|M|Mme|n°)\.$")
#: Words a new phrase opens on, in the three languages the network speaks.
_PHRASE_OPENERS = frozenset(
    "and but or as while after before because so when where which who that with "
    "for from in on at to by into over under between until since if "
    "и а но или что чтобы который которая которое которые когда где если для в "
    "во на с со из от до по при после перед через между "
    "et mais ou que qui quand où si pour dans sur avec après avant par en entre "
    "depuis jusqu afin car".split())


@dataclass
class Beat:
    """A stretch of the Short that one picture tells."""

    start: float
    end: float
    #: Where its picture stops being seen: the end card covers the last beat.
    visible_end: float
    text: str = ""
    #: Where its framing changes, or ``None`` for one framing throughout.
    cut: Optional[float] = None

    @property
    def seconds(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class Shot:
    """One shot of the Short's background (``engine.video.build_short_video``)."""

    path: Path
    seconds: float
    video: bool = False
    #: 1.0 shows the whole picture; above it, a closer framing around *focus*.
    zoom: float = 1.0
    focus: Tuple[float, float] = (0.5, 0.5)
    #: How much slower a clip plays than it was made (1.0 = as made).
    stretch: float = 1.0
    #: What stands on it: a real photograph's caption and credit.
    label: Tuple[str, ...] = ()
    #: A WIDE picture seen through an upright window that travels: the window's
    #: centre at the first and the last frame, in shares of the picture's width.
    pan: Optional[Tuple[float, float]] = None


@dataclass
class Storyboard:
    """A Short planned before its pictures exist: its beats, and one scene
    for each of them, in the order they are shown."""

    beats: List[Beat] = field(default_factory=list)
    scenes: List[str] = field(default_factory=list)

    @property
    def contexts(self) -> List[str]:
        """The words each picture was written for."""
        return [b.text for b in self.beats]

    def briefs(self) -> List[str]:
        """The scenes as they lead the image prompts
        (``engine.grok_imagine.build_image_prompts``)."""
        return [f"{s.rstrip('. ')}, {ONE_SCENE_HINT}, {COMPOSITION_HINT}" for s in self.scenes]


@dataclass
class BoardPictures:
    """Pictures made for one Short of a dub channel, and what they cost."""

    board: Storyboard
    pictures: List[Path] = field(default_factory=list)
    cost_usd: float = 0.0


def enabled(config) -> bool:
    """``youtube.shorts_storyboard``."""
    return bool(getattr(getattr(config, "youtube", None), "shorts_storyboard", False))


def end_card_seconds(config) -> float:
    """How long the end card covers a Short's pictures (0 when it has none)."""
    yt = getattr(config, "youtube", None)
    if not bool(getattr(yt, "shorts_end_card_enabled", True)):
        return 0.0
    return float(getattr(yt, "shorts_end_card_duration_seconds", 3.0) or 3.0)


# ------------------------------------------------------------------ the beats

def _clean(token) -> str:
    return str(token or "").strip()


def _is_sentence_end(token: str, following: str) -> bool:
    bare = token.rstrip("\"'”’»)]")
    if not bare.endswith(_SENTENCE_END):
        return False
    if _ABBREVIATION_RE.match(bare):
        return False
    first = following.lstrip("\"'“‘«([")[:1]
    return not first or not first.islower()


def _boundary_cost(token: str, following: str) -> float:
    """How bad a cut between two words is: 0 at a sentence end, highest
    inside a name or a number ("Falcon | 9", "$1.2 | billion")."""
    if _is_sentence_end(token, following):
        return 0.0
    if token.rstrip("\"'”’»)]").endswith(_CLAUSE_END):
        return 0.2
    nxt = following.strip("\"'“‘«([.,;:!?").lower()
    has_digit = any(c.isdigit() for c in token) or any(c.isdigit() for c in following)
    both_names = token[:1].isupper() and following[:1].isupper()
    if nxt in _PHRASE_OPENERS:
        return 0.45
    if has_digit or both_names:
        return 1.4
    return 0.8


@dataclass
class _Boundary:
    t: float
    cost: float
    index: int   # the word that opens after the cut


def _window_words(words, start_s: float, duration_s: float) -> List[Tuple[str, float, float]]:
    """``(token, start, end)`` of the words spoken inside the Short, on its
    own clock (0 = the first frame)."""
    out: List[Tuple[str, float, float]] = []
    for w in words or []:
        try:
            token = _clean(w.get("word"))
            a, b = float(w["start"]) - start_s, float(w["end"]) - start_s
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if not token or b <= 0.0 or a >= duration_s:
            continue
        out.append((token, max(0.0, a), min(duration_s, b)))
    return out


#: The network leaves a full second between two stories
#: (``audio.story_break_seconds``) and under 0.8 s between two sentences.
STORY_PAUSE_S = 0.9
#: What a cut in that pause is worth against the evenness of the beats.
_STORY_PAUSE_COST = -1.5


def _boundaries(tokens: Sequence[Tuple[str, float, float]]) -> List[_Boundary]:
    out: List[_Boundary] = []
    for i in range(1, len(tokens)):
        prev, cur = tokens[i - 1], tokens[i]
        t = max(prev[2], cur[1] - _CUT_LEAD_S) if cur[1] >= prev[2] else cur[1]
        cost = _boundary_cost(prev[0], cur[0])
        if cost == 0.0 and cur[1] - prev[2] >= STORY_PAUSE_S:
            cost = _STORY_PAUSE_COST          # the voice goes on to another story here
        out.append(_Boundary(t=t, cost=cost, index=i))
    return out


def _even(n: int, visible: float, opening: Optional[float]) -> List[float]:
    """Target lengths of *n* beats: the opening one, then equal shares."""
    if n <= 1:
        return [visible]
    if opening and visible - opening >= (n - 1) * MIN_BEAT_S:
        rest = (visible - opening) / (n - 1)
        if rest >= opening:
            return [opening] + [rest] * (n - 1)
    return [visible / n] * n


#: Weight of the boundary's cost against the evenness of the beats.
_BOUNDARY_WEIGHT = 0.30


def _choose_cuts(bounds: Sequence[_Boundary], targets: Sequence[float],
                 visible: float, opening_max: Optional[float]) -> List[_Boundary]:
    """The ``len(targets) - 1`` cuts whose beats are closest to their targets
    and whose boundaries read best. ``[]`` when no choice keeps every beat at
    :data:`MIN_BEAT_S` or more."""
    n = len(targets)
    cands = [b for b in bounds if MIN_BEAT_S <= b.t <= visible - MIN_BEAT_S]
    if n < 2 or len(cands) < n - 1:
        return []

    def _beat_cost(length: float, k: int) -> Optional[float]:
        if length < MIN_BEAT_S or length > targets[k] * 1.9:
            return None
        if k == 0 and opening_max and length > opening_max:
            return None
        return ((length - targets[k]) / targets[k]) ** 2

    # best[k][j]: the cheapest way to place cut k at candidate j.
    best: List[List[Tuple[float, int]]] = []
    for k in range(n - 1):
        row: List[Tuple[float, int]] = []
        for j, b in enumerate(cands):
            here: Tuple[float, int] = (float("inf"), -1)
            edge = _BOUNDARY_WEIGHT * b.cost
            if k == 0:
                c = _beat_cost(b.t, 0)
                if c is not None:
                    here = (c + edge, -1)
            else:
                for i in range(j):
                    if best[k - 1][i][0] == float("inf"):
                        continue
                    c = _beat_cost(b.t - cands[i].t, k)
                    if c is None:
                        continue
                    total = best[k - 1][i][0] + c + edge
                    if total < here[0]:
                        here = (total, i)
            row.append(here)
        best.append(row)
    end, at = float("inf"), -1
    for j, b in enumerate(cands):
        if best[n - 2][j][0] == float("inf"):
            continue
        c = _beat_cost(visible - b.t, n - 1)
        if c is not None and best[n - 2][j][0] + c < end:
            end, at = best[n - 2][j][0] + c, j
    if at < 0:
        return []
    picks: List[_Boundary] = []
    for k in range(n - 2, -1, -1):
        picks.append(cands[at])
        at = best[k][at][1]
    return picks[::-1]


def plan_beats(words, start_s: float, duration_s: float, n: int, *,
               end_card_s: float = 0.0,
               opening_s: Optional[float] = OPENING_BEAT_S) -> List[Beat]:
    """The Short's narration cut into *n* beats, or ``[]``.

    *words* are Whisper word dicts and *start_s* the Short's start on the same
    clock. *end_card_s* is how long the end card covers the picture at the
    end; the beats share the time before it, and the last one runs on under
    it. Fewer beats come back when the Short is too short for *n*.
    """
    from engine.captions import join_split_text

    try:
        duration = float(duration_s)
        visible = duration - max(0.0, float(end_card_s or 0.0))
        n = int(n)
        if n < 1 or visible < 2 * MIN_BEAT_S:
            return []
        n = min(n, int(visible // MIN_BEAT_S))
        tokens = _window_words(words, float(start_s), duration)
        if len(tokens) < 2 * n:
            return []
        bounds = _boundaries(tokens)
        cuts: List[_Boundary] = []
        for k in range(n, 0, -1):
            targets = _even(k, visible, opening_s)
            ceiling = (OPENING_BEAT_S * MAX_STRETCH
                       if opening_s and targets[0] < targets[-1] else None)
            cuts = _choose_cuts(bounds, targets, visible, ceiling)
            if not cuts and ceiling:
                cuts = _choose_cuts(bounds, _even(k, visible, None), visible, None)
            if cuts or k == 1:
                break
        edges = [0.0] + [round(c.t, 3) for c in cuts] + [duration]
        firsts = [0] + [c.index for c in cuts] + [len(tokens)]
        beats: List[Beat] = []
        for i in range(len(edges) - 1):
            last = i == len(edges) - 2
            beat = Beat(start=edges[i], end=edges[i + 1],
                        visible_end=visible if last else edges[i + 1],
                        text=join_split_text(" ".join(
                            t[0] for t in tokens[firsts[i]:firsts[i + 1]])))
            beat.cut = _framing_cut(beat, bounds)
            beats.append(beat)
        return beats
    except Exception as exc:  # noqa: BLE001 — the Short renders as before
        logger.warning("Short storyboard: no beats (%s)", exc)
        return []


def _framing_cut(beat: Beat, bounds: Sequence[_Boundary]) -> Optional[float]:
    """Where the beat's picture moves closer: the boundary nearest the middle
    of its visible time, or the middle itself in a pause without words."""
    length = beat.visible_end - beat.start
    if length < 2 * MIN_SHOT_S:
        return None
    mid = beat.start + length / 2.0
    best, best_cost = None, 0.35
    for b in bounds:
        if not (beat.start + MIN_SHOT_S <= b.t <= beat.visible_end - MIN_SHOT_S):
            continue
        cost = abs(b.t - mid) / length + 0.12 * b.cost
        if cost < best_cost:
            best, best_cost = b.t, cost
    return round(best if best is not None else mid, 3)


# ----------------------------------------------------------------- the scenes

def story_text(digest_text: str, hook: str = "", spoken: str = "",
               *, max_chars: int = 1400) -> str:
    """What the digest reported about the Short's own story: the aired item
    sharing the most words with the hook and the narration, or the opening of
    a narrative episode. ``""`` when nothing matches."""
    try:
        from engine.aired_items import extract_aired_items

        items = extract_aired_items(digest_text or "")
        if not items:
            return ""
        want = _tokens(f"{hook} {spoken}")
        best, best_n = None, 1
        for it in items:
            if it.kind == "also_today":
                continue
            n = len(want & _tokens(f"{it.title} {it.body[:600]}"))
            if n > best_n:
                best, best_n = it, n
        if best is None:
            return ""
        return _plain(f"{best.title}. {best.body}")[:max_chars]
    except Exception as exc:  # noqa: BLE001 — context, never a gate
        logger.debug("Short storyboard: no story text (%s)", exc)
        return ""


_TOKEN_RE = re.compile(r"[^\W_]{3,}")
_STOP = frozenset("the and for with that this from has have was were are its his "
                  "her their into will would after before over than then they".split())


def _tokens(text: str) -> frozenset:
    return frozenset(w for w in _TOKEN_RE.findall((text or "").lower()) if w not in _STOP)


def _plain(text: str) -> str:
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text or "")
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"(?im)^\s*\(?source:.*$", "", text)
    return re.sub(r"\s+", " ", re.sub(r"[*_`#>]", "", text)).strip()


#: Said to the image model with every storyboard scene: the captions stand on
#: the lowest quarter of the frame. The dubs know a storyboard's pictures by
#: these words (``engine.dub_shorts.is_story_set``).
COMPOSITION_HINT = "subject in the upper two thirds of the frame"
#: Two pictures of a Tesla rehearsal came back as two photographs, one above
#: the other (Dec 28 2026).
ONE_SCENE_HINT = "one single scene filling the frame"


def write_scenes(
    beats: Sequence[Beat],
    *,
    n: Optional[int] = None,
    hook: str = "",
    story: str = "",
    headlines: Sequence[str] = (),
    show_name: str = "",
    show_descriptor: str = "",
    language: str = "English",
    model: str = "grok-4.3",
    tracker: Optional[dict] = None,
) -> List[str]:
    """One photographable scene per picture, in the order they are shown.

    *n* pictures tell the beats (default one each); with fewer pictures than
    beats a picture returns for a later beat, and its scene is written for
    both. One Grok text call, and one more when too few of its scenes are
    usable. ``[]`` when that fails too: the caller keeps its own pictures.
    """
    from engine.picture_people import RULE as _NO_REAL_PEOPLE
    from engine.picture_people import anonymise
    from engine.scene_briefs import (
        BY_ITS_LOOKS, EACH_ALONE, NOTHING_TO_READ, _brief_ok, _clean_brief, dedupe_briefs)
    from engine.story_body import _parse_nested

    beats = list(beats or [])
    n = max(1, int(n or len(beats)))
    if not beats:
        return []
    lines = []
    for i in range(n):
        said = " (...) ".join(b.text for b in beats[i::n] if b.text)
        lines.append(f"{i + 1}. {said}")
    told = _plain(story)
    also = "; ".join(_plain(h) for h in list(headlines or [])[:12] if h)
    prompt = (
        f"You direct the pictures of a short vertical video for "
        f"\"{show_name or 'a daily news podcast'}\". House visual style: "
        f"{show_descriptor or 'photorealistic editorial photography'}.\n\n"
        "The video tells ONE story"
        + (f": {hook.strip()}" if (hook or "").strip() else ".")
        + (f"\nWhat was reported: {told}" if told else "")
        + (f"\nThe day's headlines, only to help you name things: {also}"
           if also else "")
        + f"\n\nThe narration ({language}), cut into the {n} passages one "
        "picture each will cover, in order:\n" + "\n".join(lines) + "\n\n"
        f"Write {n} pictures, in English, one per passage and in the same "
        "order. Each shows what its passage says as one literal, "
        "photographable scene of 6-32 words with a setting, a light and a "
        "camera angle, and every one belongs to this story. Only where the "
        "narration itself has gone on to the day's next story does its "
        "picture show that one instead. "
        "Where a passage also names the show, its host, the episode or the "
        "date, leave those words out and stay with the story. "
        "The first picture decides whether somebody scrolling stops: the "
        "story's most striking subject, large in the frame and understood at "
        "a glance with the sound off. From each picture to the next change "
        "both the subject (the place, the machine or object, the work being "
        "done, a telling detail) and the distance (wide, medium, close), so "
        "that no two look alike. One clear subject per picture, never a "
        f"collage. Rules: {NOTHING_TO_READ}; {_NO_REAL_PEOPLE}; "
        f"{BY_ITS_LOOKS}; never invent facts beyond the narration and the "
        "report.\n\n"
        f"Return ONLY a JSON array of {n} strings. {EACH_ALONE}"
    )
    try:
        from engine.generator import _call_grok
        from engine.tracking import record_llm_usage_from_meta

        again, scenes = "", []
        for _attempt in range(2):
            text, meta = _call_grok(prompt + again, model=model, temperature=0.6,
                                    max_tokens=90 * n + 300)
            record_llm_usage_from_meta(tracker, "short_storyboard", meta)
            raw = _parse_nested(text) or []
            scenes = [anonymise(s) for s in (_clean_brief(x) for x in raw if isinstance(x, str))
                      if _brief_ok(s)]
            scenes = dedupe_briefs(scenes)[:n]
            if len(scenes) >= max(2, n - 1):
                break
            again = (" An earlier answer was turned down: pictures were missing, had "
                     "something in them to read, or were alike.")
        else:
            raise ValueError(f"only {len(scenes)} of {n} scenes usable, asked twice")
        logger.info("Short storyboard: %d scenes written: %s", len(scenes),
                    " | ".join(scenes))
        return scenes
    except Exception as exc:  # noqa: BLE001 — the Short keeps its own pictures
        logger.warning("Short storyboard: no scenes (%s)", exc)
        return []


# ------------------------------------------------------------------ the shots

#: Where a subject usually sits in a vertical picture, and how far around it
#: detail counts. The lowest quarter is the captions' and counts for little.
_CENTRE = (0.5, 0.44)
_CAPTION_BAND = 0.76


def _in_focus(grey, size: Tuple[int, int]) -> Tuple[List[float], bytes]:
    """``(sharp, drawn)`` for every spot of *grey* (a small copy, 640 px long):
    how sharp it is beside the picture's sharpest, 0 to 1, and how much is
    drawn there at all. An out of focus edge has coarse contrast and no fine
    one, so a blurred classroom behind a pupil weighs next to nothing and a
    picture that is sharp from end to end weighs the same all over."""
    from PIL import Image, ImageChops, ImageFilter

    def spots(a, b, gain: int) -> bytes:
        return (ImageChops.difference(a, b).point(lambda v: min(255, v * gain))
                .resize(size, Image.Resampling.BOX)
                .filter(ImageFilter.GaussianBlur(1.2)).tobytes())

    soft, softer = (grey.filter(ImageFilter.GaussianBlur(r)) for r in (1, 4))
    fine, coarse = spots(grey, soft, 8), spots(soft, softer, 4)
    ratio = [f / (c + 6) for f, c in zip(fine, coarse)]
    drawn = sorted(r for r, c in zip(ratio, coarse) if c >= 12)
    sharpest = drawn[int(len(drawn) * 0.9)] if drawn else 0.0
    if sharpest <= 0:
        return [1.0] * len(ratio), coarse
    return [min(1.0, max(0.0, (r / sharpest - 0.25) / 0.35)) for r in ratio], coarse


@dataclass(frozen=True)
class Standout:
    """A small copy of a picture, read spot by spot (row after row)."""

    w: int
    h: int
    #: How much a spot stands out: contrast and detail, near the middle of the
    #: frame and in focus.
    weights: List[float]
    #: As :func:`_in_focus` gives them.
    sharp: List[float]
    drawn: bytes


def standout(path: Path) -> Standout:
    """What stands out in the picture at *path*."""
    from PIL import Image, ImageFilter

    with Image.open(path) as im:
        upright = im.height >= im.width
        grey = im.convert("L").resize((360, 640) if upright else (640, 360))
        small = im.convert("L").resize((36, 64) if upright else (64, 36))
    w, h = small.size
    sharp, drawn = _in_focus(grey, small.size)
    luma = small.filter(ImageFilter.GaussianBlur(1)).tobytes()
    edge = small.filter(ImageFilter.FIND_EDGES).filter(
        ImageFilter.GaussianBlur(2)).tobytes()
    ground = sorted(luma)[len(luma) // 2]
    weights: List[float] = []
    for y in range(h):
        for x in range(w):
            i = y * w + x
            cx, cy = (x + 0.5) / w, (y + 0.5) / h
            near = max(0.0, 1.0 - ((cx - _CENTRE[0]) / 0.62) ** 2
                       - ((cy - _CENTRE[1]) / 0.55) ** 2)
            if cy > _CAPTION_BAND:
                near *= 0.2
            weights.append((abs(luma[i] - ground) + 1.5 * edge[i]) * near
                           * (0.1 + 0.9 * sharp[i]))
    return Standout(w, h, weights, sharp, drawn)


def subject_point(path: Path, zoom: float = CLOSE_ZOOM) -> Tuple[float, float]:
    """The centre (0..1) of the closer framing: the middle of what stands out
    in the picture, by contrast and by detail, near the middle of the frame.
    Kept far enough from the edges for a window ``1 / zoom`` of the picture.
    :data:`_CENTRE` when the picture cannot be read."""
    half = 0.5 / max(1.0, float(zoom))
    try:
        seen = standout(path)
        weights, w, h = seen.weights, seen.w, seen.h
        # Only what stands out: the strongest quarter of the picture.
        floor = sorted(weights)[int(len(weights) * 0.75)]
        mass = sx = sy = 0.0
        for i, value in enumerate(weights):
            value -= floor
            if value > 0:
                mass += value
                sx += value * ((i % w) + 0.5) / w
                sy += value * ((i // w) + 0.5) / h
        if mass <= 0:
            return _CENTRE
        return (round(min(1.0 - half, max(half, sx / mass)), 3),
                round(min(1.0 - half, max(half, sy / mass)), 3))
    except Exception as exc:  # noqa: BLE001 — the middle is a good framing too
        logger.debug("Short storyboard: focus skipped for %s (%s)", path, exc)
        return _CENTRE


def _clip_shots(picture: Optional[Path], clip: Path, clip_s: float,
                beat: Beat, focus: Tuple[float, float], *,
                lead_in: bool) -> List[Shot]:
    """A beat told by a clip: slowed or trimmed to fill it, or led into by a
    closer still of the same picture. Never followed by that still."""
    length = beat.seconds
    if clip_s <= 0:
        return []
    if length <= clip_s * MAX_STRETCH:
        return [Shot(Path(clip), length, video=True,
                     stretch=max(1.0, round(length / clip_s, 4)))]
    if lead_in and picture is not None and length - clip_s >= MIN_SHOT_S * 0.6:
        return [Shot(Path(picture), length - clip_s, zoom=CLOSE_ZOOM, focus=focus),
                Shot(Path(clip), clip_s, video=True)]
    return []


def shot_list(
    beats: Sequence[Beat],
    pictures: Sequence[Path],
    *,
    clips: Optional[Mapping[int, Tuple[Path, float]]] = None,
    photos: Optional[Mapping[int, Tuple[Path, Sequence[str]]]] = None,
) -> List[Shot]:
    """The Short's background, shot by shot, adding up to its length.

    ``pictures[i]`` tells beat ``i`` (and every ``len(pictures)`` beats after
    it when there are fewer pictures). *clips* maps a beat to ``(clip,
    seconds)`` made from its picture. *photos* maps a beat to ``(photograph,
    label)`` (``engine.real_photos``), which it shows in place of its second
    framing. ``[]`` when nothing can be planned.
    """
    pics = [Path(p) for p in pictures or [] if p and Path(p).exists()]
    beats = list(beats or [])
    if not beats or not pics:
        return []
    clips = dict(clips or {})
    photos = dict(photos or {})
    focus = {p: subject_point(p) for p in dict.fromkeys(pics)}
    shots: List[Shot] = []
    for i, beat in enumerate(beats):
        pic = pics[i % len(pics)]
        row = clips.get(i)
        if row and Path(row[0]).exists():
            made = _clip_shots(pic, Path(row[0]), float(row[1]), beat, focus[pic],
                               lead_in=i > 0)
            if made:
                shots.extend(made)
                continue
            if i == 0 and beat.seconds > float(row[1]):
                # An opening beat the clip cannot fill: the clip opens and
                # the NEXT picture comes early, so nothing jumps back.
                shots.append(Shot(Path(row[0]), float(row[1]), video=True))
                nxt = pics[1 % len(pics)]
                shots.append(Shot(nxt, beat.seconds - float(row[1]),
                                  zoom=CLOSE_ZOOM, focus=focus[nxt]))
                continue
        whole = Shot(pic, beat.seconds)
        if beat.cut is None:
            shots.append(whole)
            continue
        a, b = beat.cut - beat.start, beat.end - beat.cut
        if i in photos and Path(photos[i][0]).exists():
            shots.extend([Shot(pic, a), Shot(Path(photos[i][0]), b,
                                             label=tuple(photos[i][1]))])
            continue
        close = dict(zoom=CLOSE_ZOOM, focus=focus[pic])
        # Whole then close, close then whole, by turns: two pictures in a row
        # never change with the same move. A picture shown a second time
        # starts on the framing it did not start on before.
        if (i + i // len(pics)) % 2 == 0:
            shots.extend([Shot(pic, a), Shot(pic, b, **close)])
        else:
            shots.extend([Shot(pic, a, **close), Shot(pic, b)])
    return shots


# ------------------------------------------------------------- the whole plan

def make_board(words, start_s: float, duration_s: float, n: int, *,
               end_card_s: float = 0.0, digest_text: str = "",
               hook: str = "", **scene_kwargs) -> Optional[Storyboard]:
    """Beats and scenes for one Short, or ``None`` (the caller keeps its own
    pictures). *hook* is the Short's headline; *digest_text* is the episode's
    digest, from which the Short's own item is read."""
    beats = plan_beats(words, start_s, duration_s, n, end_card_s=end_card_s)
    if len(beats) < 2:
        return None
    spoken = " ".join(b.text for b in beats)
    scenes = write_scenes(beats, hook=hook,
                          story=story_text(digest_text, hook, spoken),
                          **scene_kwargs)
    if not scenes:
        return None
    if len(scenes) < len(beats):
        beats = plan_beats(words, start_s, duration_s, len(scenes),
                           end_card_s=end_card_s)
        if len(beats) < 2:
            return None
        scenes = scenes[:len(beats)]
    return Storyboard(beats=beats, scenes=scenes)


def shots_for(pictures: Sequence[Path], words, start_s: float, duration_s: float, *,
              end_card_s: float = 0.0, beats: Sequence[Beat] = (),
              clips: Optional[Mapping[int, Tuple[Path, float]]] = None,
              photos: Optional[Callable[[Sequence[Beat]], Mapping[
                  int, Tuple[Path, Sequence[str]]]]] = None) -> List[Shot]:
    """The shots of a Short whose *pictures* are all of its own story, in
    story order: one beat for each. *beats* are the ones the pictures were
    written for, kept when they still fit (a picture that never arrived
    leaves one beat fewer, so the words are cut again). *photos* is asked,
    with the beats as they were cut, for the real photographs to show
    (:func:`shot_list`). ``[]`` without word timings or pictures: the caller
    renders the Short as before."""
    pics = [Path(p) for p in pictures or [] if p and Path(p).exists()]
    if len(pics) < 2:
        return []
    plan = list(beats or [])
    if len(plan) != len(pics) or abs(plan[-1].end - float(duration_s)) > 0.05:
        plan = plan_beats(words, start_s, duration_s, len(pics),
                          end_card_s=end_card_s)
    if len(plan) < 2:
        return []
    return shot_list(plan, pics[:len(plan)], clips=clips,
                     photos=photos(plan) if photos else None)


def scene_of(board: Optional[Storyboard], picture) -> str:
    """The scene a generated picture was drawn from (``grok_NN.jpeg`` is
    scene NN), or ``""``."""
    m = re.match(r"grok_(\d+)\.", Path(str(picture or "")).name)
    index = int(m.group(1)) if m else -1
    if board is None or not 0 <= index < len(board.scenes):
        return ""
    return board.scenes[index]


def picture_window(config, *, words, start_s: float, duration_s: float,
                   work_dir: Path, episode_num: int, cover: Path, label: str,
                   digest_text: str = "", hook: str = "",
                   headlines: Sequence[str] = (), language: str = "English",
                   end_card_s: Optional[float] = None,
                   tracker: Optional[dict] = None) -> Optional[BoardPictures]:
    """Pictures of a window Short's OWN story, made for it.

    A dub channel's second and third Shorts tell other stories than the
    episode's hook, and nothing had ever drawn those stories upright. ``None``
    when no scene could be written; fewer than two ``pictures`` means the
    caller keeps the episode's, and ``cost_usd`` is what was spent either
    way. Never raises.
    """
    try:
        from engine.grok_imagine import (
            build_image_prompts,
            fetch_scene_images_grok,
            picture_model,
        )
        from engine.scene_briefs import house_style

        yt = config.youtube
        board = make_board(
            words, start_s, duration_s, WINDOW_PICTURES,
            end_card_s=(end_card_seconds(config) if end_card_s is None
                        else float(end_card_s)),
            digest_text=digest_text, hook=hook, headlines=headlines,
            show_name=config.name,
            show_descriptor=house_style(yt, ""),
            language=language, tracker=tracker)
        if board is None:
            return None
        briefs = board.briefs()
        prompts = build_image_prompts(
            hook=hook or "", image_queries=[], aspect="9:16", count=len(briefs),
            show_descriptor=str(getattr(yt, "grok_image_descriptor", "") or ""),
            scene_briefs=briefs)
        made = fetch_scene_images_grok(
            work_dir=Path(work_dir), episode_num=int(episode_num), prompts=prompts,
            fallback_cover=Path(cover), aspect="9:16", label_suffix=f"_{label}",
            model=picture_model(config, int(episode_num)),
            max_workers=WINDOW_PICTURES)
        pictures = [] if made.scene_set.is_fallback else [
            Path(p) for p in made.scene_set.paths()]
        logger.info("Short storyboard %s: %d of %d pictures ($%.2f)", label,
                    len(pictures), len(briefs), made.cost_usd)
        return BoardPictures(board=board, pictures=pictures,
                             cost_usd=float(made.cost_usd or 0.0))
    except Exception as exc:  # noqa: BLE001 — the Short keeps the episode's pictures
        logger.warning("Short storyboard %s: no pictures (%s)", label, exc)
        return None
