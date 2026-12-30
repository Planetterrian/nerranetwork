"""The long-form's body follows its stories (Dec 1 2026, A/B behind a switch).

WHY: on Dec 1 2026 the AI Chips Ep71 long-form (13 min 15 s) was watched
frame by frame on YouTube. Its whole body was about seven pictures, each
shown two or three times: a data-centre construction site at 0:20, 3:50 and
8:20; a server aisle at 0:00, 3:00 and 5:50; a cleanroom at 2:20 and 11:00.
A viewer who arrived at 7:30 for the Nvidia export-controls story saw a
construction site, and once the 4 s chapter card had gone nothing on screen
said which story was being told. The metrics say this is every EN show:
7-8 fresh 16:9 pictures (``youtube.scenes_per_episode`` caps at 8) plus
3-5 library pictures for 10-25 minutes of audio across 8-15 chapters, so a
three-minute story cycles through other stories' pictures and the
library's.

Two changes, one switch (``youtube.long_form_story_body``: off / ab / on):

1. **Pictures in proportion to airtime.** Every story chapter gets one
   picture per ``long_form_story_seconds_per_shot`` of its airtime (1 to
   ``long_form_story_max_shots_per_story``), each a DIFFERENT shot of the
   same story (place, object or machine, people at work, a detail, at
   different distances), written in one Grok text call from the words
   spoken while each is on screen (:func:`attach_passages`). Inside a chapter
   only that story's own shots are shown; the intro begins the lead story's;
   a list of short items (Also Today) is drawn item by item from its words;
   the closing looks back at the stories' pictures. Never another story's
   picture inside a story. A story that outlasts its pictures shows them
   again framed closer, never the same frame twice, and one that shows real
   photographs (``engine/real_photos.py``) has that many fewer drawn.
2. **A label that stays.** The chapter title sits small in the top-left
   for the whole of its story, after its card (or from the start when the
   title is too long for a card). Whole or its first clause, never cut
   (``engine.titles.STORY_LABEL_MAX``).

The arm is a hash of show and episode with its own salt, so it crosses the
map-cut (parity) and motion-opening (hash) arms evenly. Render-only: no
audio is touched. Everything here is best-effort and never raises; the
caller keeps the legacy plan whenever this returns nothing.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

MODES = ("off", "ab", "on")
VARIANT_STORY = "story_body"
VARIANT_CONTROL = "story_body_control"
VARIANT_FALLBACK = "story_body_fallback"
#: Story-led pictures on a show that runs them on EVERY episode ("on").
#: Never an A/B arm: scripts/build_youtube_growth.STORY_ARMS leaves it out,
#: so a show taken out of the experiment (UC and FPD, Patrick, Dec 2 2026)
#: never credits the story arm with its own audience.
VARIANT_ON = "story_body_on"
#: A control day whose cuts show the pictures the show owns (Dec 30 2026,
#: engine/story_library.py). The first test's control is the chapter plan, so
#: this is a label of its own, read against the story arm from that day on.
VARIANT_LIBRARY = "story_body_library"
VARIANTS = (VARIANT_STORY, VARIANT_CONTROL, VARIANT_FALLBACK, VARIANT_ON, VARIANT_LIBRARY)
STORY_LED = (VARIANT_STORY, VARIANT_ON)

#: A chapter shorter than this is not a story with pictures of its own. Until
#: Dec 28 2026 it was 15 s, and a story told in one breath (Tesla has one or
#: two an episode, and twice in a week SpaceX's lead) stood under its own
#: headline beside another story's picture.
MIN_STORY_S = 7.0
#: Default airtime per picture inside a story. Dec 28 2026: a story cuts every
#: 8-15 s, and at 30 s a picture each one came back once or twice; at 15 s most
#: cuts have a picture of their own. What is still missing is a closer framing
#: of a picture already shown (:func:`close_up`), never the same frame again.
SECONDS_PER_SHOT = 15.0
MAX_SHOTS_PER_STORY = 6
#: Hard ceiling on fresh 16:9 pictures for one episode ($0.02 each).
MAX_TOTAL_SHOTS = 36
#: The lead story (and the intro before it) never has fewer pictures, and gets
#: more in its first minute, which cuts every 8 s.
LEAD_MIN_SHOTS = 3
LEAD_QUICK_S = 60.0
LEAD_SECONDS_PER_SHOT = 10.0
#: The first minute's longest cut (engine.scene_scheduler._OPEN_MAX_HOLD_S).
LEAD_CUT_S = 8.0
#: Slot ceiling for the story plan. The chapter planner's 36
#: (engine.scene_scheduler._MAX_SLIDESHOW_SLOTS) held a 13-minute episode
#: to ~22 s a picture; inputs are deduplicated, so slots cost one zoompan
#: and one crossfade each. Measured in the Dec 1 rehearsal before raising.
MAX_SLOTS = 56
#: The longest one picture stays up (:func:`longest_hold`).
MAX_HOLD_S = 15.0

#: Chapters that are not stories (no pictures of their own, no label).
STRUCTURAL_TITLES = frozenset({
    "introduction", "intro", "closing", "outro", "tomorrow teaser", "teaser",
    "also today", "sources", "on the horizon", "before we go", "the tape",
    "quick hits", "week in review", "listener mail", "credits",
})
#: Of those, the ones that tell several small stories in a row. Their name says
#: nothing a picture could show, so they have pictures only when the words are
#: known: each is drawn from the item it is shown over.
LIST_TITLES = frozenset({"also today", "quick hits", "on the horizon", "week in review"})
#: Generic lead labels: a story (it gets pictures) but never a label.
GENERIC_TITLES = frozenset({"top story", "lead", "lead story", "the lead",
                            "top stories", "the ten", "headlines"})

_LABEL_GAP_AFTER_CARD_S = 0.3
#: Matches engine.video._CHAPTER_CARD_SECONDS (a card owns that window).
_CARD_SECONDS = 4.0
_LABEL_MIN_WINDOW_S = 8.0
#: A chapter runs on over the stories after it when their own chapters were not
#: found (AI Chips Ep096: 404 s), and its label would name the wrong one. Three
#: in four of December's stories are told in under 75 s.
_LABEL_MAX_S = 75.0

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOP = frozenset({"the", "a", "an", "of", "to", "in", "on", "for", "and", "with",
                   "as", "at", "by", "from", "is", "its", "it", "new", "over"})


def _norm_title(title: str) -> str:
    return " ".join(str(title or "").lower().split()).rstrip(".:")


def is_structural(title: str) -> bool:
    t = _norm_title(title)
    return not t or t in STRUCTURAL_TITLES


def is_list(title: str) -> bool:
    return _norm_title(title) in LIST_TITLES


def _tokens(text: str) -> frozenset:
    return frozenset(w for w in _TOKEN_RE.findall(str(text or "").lower())
                     if len(w) > 2 and w not in _STOP)


# ---------------------------------------------------------------- the switch

def mode(config) -> str:
    yt = getattr(config, "youtube", None)
    value = str(getattr(yt, "long_form_story_body", "off") or "off").strip().lower()
    return value if value in MODES else "off"


def arm_for(slug: str, episode: int) -> bool:
    """True when this episode is in the story-body arm (half and half)."""
    digest = hashlib.sha256(
        f"long-form-story-body:{slug}:{int(episode)}".encode()).digest()
    return digest[-1] % 2 == 0


def wants_story_body(config, episode: int) -> Optional[bool]:
    """None when the experiment is off; else whether this episode gets it."""
    m = mode(config)
    if m == "off":
        return None
    if m == "on":
        return True
    return arm_for(getattr(config, "slug", "") or "", episode)


# ---------------------------------------------------------------- planning

@dataclass
class StoryWindow:
    start: float
    end: float
    title: str
    shots: int = 0          # 0 = not a story (structural)
    context: str = ""       # the story text the briefs are written from
    passages: List[str] = field(default_factory=list)   # said over each shot

    @property
    def length(self) -> float:
        return self.end - self.start


def longest_hold(audio_duration_s: float, max_hold_s: float = MAX_HOLD_S,
                 max_slots: int = MAX_SLOTS) -> float:
    """The longest a picture stays up. A long episode's are held longer, so that
    its plan fits *max_slots* without the cap's merges: a merge keeps the LEFT
    picture, so across a chapter edge it would put one story's picture into the
    next story."""
    if not max_slots:
        return max_hold_s
    return max(max_hold_s, float(audio_duration_s) / max(1, int(max_slots) - 12))


def plan_windows(
    chapters,
    audio_duration_s: float,
    *,
    seconds_per_shot: float = SECONDS_PER_SHOT,
    max_per_story: int = MAX_SHOTS_PER_STORY,
    max_total: int = MAX_TOTAL_SHOTS,
    min_story_s: float = MIN_STORY_S,
    photographed: Optional[Mapping[int, int]] = None,
    lists: bool = False,
    narrative: bool = False,
) -> List[StoryWindow]:
    """The episode's chapter windows, each story with its picture count.

    The counts are ``round(airtime / seconds_per_shot)`` clamped to
    ``[1, max_per_story]`` (more for a story so long that a picture would be
    shown a third time), less the real photographs the story shows
    (*photographed*, by window index: ``engine.real_photos``), never under one
    drawn picture; when they add past ``max_total`` the story with
    the most pictures per second loses one until they fit (a story never
    drops below one while another still has two). *lists* gives the runs of
    short items (:data:`LIST_TITLES`) pictures too. On a *narrative* show the
    whole episode is one story: one with no chapter of its own between its
    opening and its closing is told in its longest part. ``[]`` when the
    chapters are unusable.
    """
    try:
        from engine.scene_scheduler import _chapter_windows

        windows = _chapter_windows(chapters, float(audio_duration_s or 0.0))
    except Exception as exc:  # noqa: BLE001
        logger.info("story body: no chapter windows (%s)", exc)
        return []
    if not windows:
        return []
    out: List[StoryWindow] = []
    # Never more pictures than the schedule will have cuts for.
    spp = max(float(seconds_per_shot or SECONDS_PER_SHOT),
              longest_hold(float(audio_duration_s or 0.0)))
    cap = max(1, int(max_per_story or 1))
    # A picture is shown whole and closer, so a story longer than *cap*
    # pictures can fill gets half as many as it has cuts: none is shown a
    # third time (a five-minute lead on AI Chips showed six, five times each).
    hold = longest_hold(float(audio_duration_s or 0.0))
    for start, end, title in windows:
        w = StoryWindow(float(start), float(end), str(title or ""))
        if w.length >= min_story_s and (not is_structural(w.title)
                                        or (lists and is_list(w.title))):
            most = max(cap, math.ceil(w.length / hold / 2))
            w.shots = max(1, min(most, int(round(w.length / spp))))
        out.append(w)
    if narrative and not any(w.shots for w in out):
        max(out, key=lambda w: w.length).shots = 1      # counted below
    stories = [w for w in out if w.shots]
    # The opening is where viewers decide: the intro speaks the lead
    # story's hook and shows the lead's pictures, so the lead's count
    # covers both windows and is never under LEAD_MIN_SHOTS.
    if stories:
        lead = stories[0]
        intro = out[0] if out and out[0] is not lead and not out[0].shots else None
        air = lead.length + (intro.length if intro is not None and intro.start < 1.0 else 0.0)
        quick = min(air, LEAD_QUICK_S)
        most = max(cap, math.ceil((quick / LEAD_CUT_S + (air - quick) / hold) / 2))
        lead.shots = max(min(LEAD_MIN_SHOTS, cap), min(most, int(round(
            quick / min(spp, LEAD_SECONDS_PER_SHOT) + (air - quick) / spp))))
    for i, w in enumerate(out):
        if w.shots and (photographed or {}).get(i):
            least = min(LEAD_MIN_SHOTS, cap) if w is stories[0] else 1
            w.shots = max(least, w.shots - int(photographed[i]))
    budget = max(1, int(max_total or MAX_TOTAL_SHOTS))
    # Too many stories for the budget: the shortest lose their pictures.
    if len(stories) > budget:
        for w in sorted(stories, key=lambda x: x.length)[:len(stories) - budget]:
            w.shots = 0
        stories = [w for w in out if w.shots]
    while sum(w.shots for w in stories) > budget:
        # The lead gives up its own last: it cuts twice as fast.
        rest = [x for x in stories[1:] if x.shots > 1] or [
            x for x in stories[:1] if x.shots > 1]
        if not rest:
            break
        max(rest, key=lambda x: x.shots / max(x.length, 1.0)).shots -= 1
    return out


#: The story line of a run of short items: its passages are the items.
SHORT_ITEMS = "Several short items, one after another: every passage is its own item"


def attach_story_context(windows: Sequence[StoryWindow],
                         headlines: Sequence[str], digest_text: str = "") -> None:
    """Give each story window the text its pictures are written from.

    The chapter title is usually the digest headline itself; the matching
    headline (most shared words, at least two) adds nothing then, but on a
    generic lead label ("Top Story") the best headline or the digest's first
    sentence under that heading is the story. Mutates *windows*.
    """
    heads = [str(h).strip() for h in (headlines or []) if str(h).strip()]
    lead_used = False
    for w in windows:
        if not w.shots:
            continue
        title = w.title.strip()
        if is_list(title):
            w.context = SHORT_ITEMS
            continue
        if _norm_title(title) in GENERIC_TITLES:
            # The lead label: the lead headline (the first not yet a title).
            titles = {_norm_title(x.title) for x in windows}
            pick = next((h for h in heads if _norm_title(h) not in titles), "")
            if not pick and not lead_used:
                pick = _section_first_sentence(digest_text, title)
            lead_used = True
            w.context = pick or title
            continue
        best, best_n = "", 1
        tt = _tokens(title)
        for h in heads:
            n = len(tt & _tokens(h))
            if n > best_n:
                best, best_n = h, n
        if best and _norm_title(best) != _norm_title(title):
            w.context = f"{title}. {best}"
        else:
            sent = _section_first_sentence(digest_text, title)
            w.context = f"{title}. {sent}" if sent else title


def story_windows(chapters, audio_duration_s: float,
                  headlines: Sequence[str] = (),
                  digest_text: str = "") -> List[StoryWindow]:
    """The episode's stories and the text of each, for a caller that only asks
    where they are (``engine.real_photos``, in the control arm)."""
    windows = plan_windows(chapters, audio_duration_s)
    attach_story_context(windows, headlines, digest_text)
    return windows


#: What follows a headline on its own line is prose from this many words on.
#: Five shows write the outlet there ("**Headline** — Phys.org Space") and the
#: story below it: until Dec 28 2026 four of five stories on Fascinating
#: Frontiers, Planetterrian, Models & Agents, MAG 7 and AI Chips reached the
#: picture writer as a bare headline.
MIN_PROSE_WORDS = 5


def _section_first_sentence(digest_text: str, title: str) -> str:
    """The first prose sentence after *title*: on its own line, else below."""
    if not digest_text or not title:
        return ""
    lines = digest_text.splitlines()
    key = _norm_title(re.sub(r"[*_#`>]", " ", title))
    # A heading or bold line carrying the title first; any line after.
    order = sorted(range(len(lines)), key=lambda k: (
        0 if lines[k].lstrip().startswith(("#", "**", "1", "2", "3", "4", "5",
                                            "6", "7", "8", "9")) else 1, k))
    for i in order:
        line = " ".join(re.sub(r"[*_#`>\[\]]", " ", lines[i]).split())
        at = line.lower().find(key) if key else -1
        if at >= 0:
            # Its names keep their capitals.
            body = line[at + len(key):].strip(" :-–—")
            if len(body.split()) < MIN_PROSE_WORDS:
                body = ""
            j = i + 1
            while not body and j < len(lines):
                body = lines[j].strip()
                j += 1
            body = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", body)
            body = re.sub(r"[*_`#>]", "", body).strip()
            first = re.split(r"(?<=[.!?])\s", body, maxsplit=1)[0].strip()
            return first if MIN_PROSE_WORDS <= len(first.split()) <= 45 else ""
    return ""


# ---------------------------------------------------------------- briefs

_SHOT_FRAMINGS = (
    "wide establishing view",
    "medium shot of the main subject",
    "close-up detail",
    "low-angle view with people at work",
)


#: The same scene from another place: what a camera crew does with a story
#: that has one good location.
_OTHER_VIEWS = (
    "the same place seen from farther back",
    "a close-up of one detail in it",
    "the same subject seen from the other side",
)


def _fallback_shots(story: str, n: int) -> List[str]:
    from engine.scene_briefs import deterministic_briefs

    base = (deterministic_briefs([story], max_n=1) or [story])[0]
    base = " ".join(base.split()[:20])
    return [f"{base}, {_SHOT_FRAMINGS[k % len(_SHOT_FRAMINGS)]}" for k in range(n)]


def _in_place(raw: Sequence[Optional[str]]) -> List[str]:
    """One story's scenes on their own places, ``""`` where one is missing,
    breaks a rule or repeats an earlier one: every picture belongs to the words
    it is shown over, so none may move up."""
    from engine.picture_people import anonymise
    from engine.scene_briefs import _brief_ok, _clean_brief, dedupe_brief_indices

    shots = [anonymise(_clean_brief(x)) if x else "" for x in raw]
    shots = [t if _brief_ok(t) else "" for t in shots]
    kept = set(dedupe_brief_indices(shots))
    return [t if i in kept else "" for i, t in enumerate(shots)]


def _fill_gaps(shots: Sequence[str], fallback: Sequence[str]) -> List[str]:
    """Each missing scene is the nearest written one from another place. The
    bare headline drew a man in a suit with a tablet (Models & Agents Ep276),
    whatever the show's own style line asks for."""
    written = [i for i, t in enumerate(shots) if t]
    if not written:
        return list(fallback)
    out, views = [], {}
    for i, text in enumerate(shots):
        if not text:
            near = min(written, key=lambda j: (abs(j - i), j))
            k = views[near] = views.get(near, -1) + 1
            text = f"{shots[near].rstrip(' .')}, {_OTHER_VIEWS[k % len(_OTHER_VIEWS)]}"
        out.append(text)
    return out


def _parse_nested(text: str) -> Optional[list]:
    import json

    m = re.search(r"\[[\s\S]*\]", text or "")
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, list) else None


#: ``"3.2": "…"``: the second picture of the third story, as asked for.
_NUMBERED_RE = re.compile(r'"(\d+)\.(\d+)\.?"\s*:\s*"((?:[^"\\]|\\.)*)"')


def _by_number(text: str, counts: Sequence[int]) -> Dict[Tuple[int, int], str]:
    """``{(story, picture): scene}`` of a model's answer, both from 0. Asked for
    under their numbers, so that a scene left out moves none of the others; an
    answer in lists is still read by position."""
    import json

    out: Dict[Tuple[int, int], str] = {}
    for story, picture, raw in _NUMBERED_RE.findall(text or ""):
        try:
            scene = json.loads(f'"{raw}"', strict=False)
        except json.JSONDecodeError:
            scene = raw
        out[(int(story) - 1, int(picture) - 1)] = scene
    if not out:
        data = _parse_nested(text) or []
        if len(data) == sum(counts) and all(isinstance(x, str) for x in data):
            flat = iter(data)
            data = [[next(flat) for _k in range(n)] for n in counts]
        out = {(i, k): scene for i, scenes in enumerate(data) if isinstance(scenes, list)
               for k, scene in enumerate(scenes) if isinstance(scene, str)}
    return {(i, k): scene for (i, k), scene in out.items()
            if 0 <= i < len(counts) and 0 <= k < counts[i]}


def _numbers(places: Sequence[Tuple[int, int]]) -> str:
    return ", ".join(f"{i + 1}.{k + 1}" for i, k in places)


#: Dec 28 2026: with a picture for every passage, two pictures in three of a
#: Models & Agents video were things lying on a desk, a table or a windowsill.
SOMETHING_HAPPENS = (
    "Show it happening: the people who make it, use it or feel it, where they do; "
    "the machine at work; the place itself. A scene that would suit any other "
    "story is no picture of this one. What the house style rules out is never the "
    "picture, whatever the passage names, and things laid out on a desk, a table "
    "or a shelf are the last resort, one picture in ten at the most."
)


def _told_in_pictures(stories: Sequence[Tuple[str, int]],
                      passages: Sequence[Sequence[str]], one_story: str,
                      language: str) -> str:
    """The editor's brief when the words over every picture are known."""
    blocks = []
    for i, ((story, n), said) in enumerate(zip(stories, passages)):
        lines = "\n".join(f"   {i + 1}.{k + 1} {said[k] or '(no words)'}" for k in range(n))
        blocks.append(f"{i + 1}. {story}\n{lines}")
    return (
        (f"The episode tells ONE story, in {len(stories)} part(s): {one_story}\n\n"
         if one_story else "")
        + f"Below is every {'part' if one_story else 'story'} of the episode in "
        f"order, and under it the narration ({language}) cut into the passages "
        "one picture each will cover:\n\n" + "\n".join(blocks) + "\n\n"
        "Write one picture for every numbered passage, in the same order. It "
        "shows what its own passage says, so that somebody who joins at that "
        "moment sees what is being talked about, as one literal, photographable "
        "scene of 6-32 words with a setting, a light and a camera angle. The "
        "passage decides the subject, also where it has moved on from the line "
        "above it or is about something the house style does not name, and the "
        "time and the place are the narration's own. Where a "
        "passage says only a rule, a figure or an opinion, show the thing it is "
        f"about. {SOMETHING_HAPPENS} Where it greets the listener, names the show, its host or the "
        "date, or lists what is still to come, leave those words out and stay "
        "with the story. The very first "
        "picture is the video's poster: the story's most striking subject, large "
        "in the frame and understood at a glance. From each picture to the next "
        "change both the subject (the place, the machine or object, the work "
        "being done, a telling detail) and the distance (wide, medium, close), "
        "so that no two look alike. One clear subject per picture, never a "
        "collage. "
    )


def _several_shots(stories: Sequence[Tuple[str, int]]) -> str:
    """The editor's brief when only the stories are known."""
    numbered = "\n".join(
        f"{i + 1}. {s}\n   pictures {_numbers([(i, k) for k in range(n)])}"
        for i, (s, n) in enumerate(stories))
    return (
        "Each story below is told on screen for a while, so it needs several "
        "DIFFERENT pictures, numbered under it:\n\n" + numbered + "\n\n"
        "Every picture must be recognisably about its own story and no other. "
        "Across one story's pictures, change the subject (the place, the machine "
        "or object, the people at work, a telling detail) and the distance "
        "(wide, medium, close), and give each a setting, a light and a camera "
        "angle. Each picture is one literal, photographable scene of 6-32 words. "
        f"{SOMETHING_HAPPENS} "
    )


#: Up to this many missing scenes are the neighbours' from another place; more
#: than that are asked for once more.
_BORROWED_AT_MOST = 2


def generate_shot_briefs(
    stories: Sequence[Tuple[str, int]],
    *,
    passages: Optional[Sequence[Sequence[str]]] = None,
    one_story: str = "",
    language: str = "English",
    show_name: str = "",
    show_descriptor: str = "",
    model: str = "grok-4.3",
    enabled: bool = True,
    tracker: Optional[dict] = None,
) -> Tuple[List[List[str]], bool]:
    """``(briefs per story, model_written)``: ``n`` distinct shots of each story.

    One Grok text call for the whole episode, and one more when it left scenes
    out: Fascinating Frontiers Ep294 (Dec 28 2026 rehearsal) got ten scenes for
    its 22 places, and the ten were thrown away with the rest. *passages* holds,
    story by story, what is said over each of its pictures, and each is written
    from its own words; without them a story's shots differ in subject and
    distance and stay on that story. *one_story* is the line of an episode whose
    stories are all parts of one. A place still empty gets one of its story's
    own scenes from another place; a story with none (or a failed call) gets the
    deterministic brief at different framings, so the shape of the output always
    equals the input. Never raises.
    """
    from engine.picture_people import RULE as _NO_REAL_PEOPLE
    from engine.scene_briefs import BY_ITS_LOOKS, EACH_ALONE, NOTHING_TO_READ

    said = [list(p or []) for p in passages or []]
    said += [[]] * (len(stories) - len(said))
    kept = [i for i, (line, _n) in enumerate(stories) if str(line or "").strip()]
    said = [said[i] for i in kept]
    stories = [(str(stories[i][0]).strip(), max(1, int(stories[i][1]))) for i in kept]
    if not stories:
        return [], False
    fallback = [_fallback_shots(s, n) for s, n in stories]
    if not enabled:
        return fallback, False
    # Every picture has its place in the narration, or none has.
    told = any(any(p) for p in said) and all(
        len(p) == n for p, (_s, n) in zip(said, stories))
    prompt = (
        f"You are the picture editor for \"{show_name or 'a daily news podcast'}\". "
        f"House visual style: {show_descriptor or 'photorealistic editorial photography'}.\n\n"
        + (_told_in_pictures(stories, said, (one_story or "").strip(), language)
           if told else _several_shots(stories))
        + f"Rules: {NOTHING_TO_READ}; nobody hurt or dead; "
        f"{_NO_REAL_PEOPLE}; {BY_ITS_LOOKS}; never invent facts beyond "
        f"{'the narration' if told else 'the story line'}.\n\n"
    )
    counts = [n for _s, n in stories]
    everything = [(i, k) for i, n in enumerate(counts) for k in range(n)]
    shots: List[List[str]] = [[""] * n for n in counts]

    def missing() -> List[Tuple[int, int]]:
        return [(i, k) for i, k in everything if not shots[i][k]]

    def ask(wanted: Sequence[Tuple[int, int]], already: str = "") -> None:
        from engine.generator import _call_grok
        from engine.tracking import record_llm_usage_from_meta

        text, meta = _call_grok(
            prompt + already + f"Return ONLY a JSON object with exactly {len(wanted)} "
            f"entries, one for each of the numbers {_numbers(wanted)}: the number is "
            f"the key and its picture, one string, is the value. {EACH_ALONE}",
            model=model, temperature=0.6, max_tokens=90 * len(wanted) + 300)
        record_llm_usage_from_meta(tracker, "story_shot_briefs", meta)
        answer = _by_number(text, counts)
        for i, story in enumerate(shots):
            shots[i] = _in_place([t or answer.get((i, k), "") for k, t in enumerate(story)])

    try:
        ask(everything)
        left = missing()
        if len(left) > _BORROWED_AT_MOST or not all(any(story) for story in shots):
            logger.info("story body: %d of %d scenes missing from the first answer "
                        "(%s), asked for once more", len(left), len(everything),
                        _numbers(left))
            written = "\n".join(f"{i + 1}.{k + 1} {shots[i][k]}"
                                for i, k in everything if shots[i][k])
            ask(left, (f"Already written, not to be repeated:\n{written}\n\n"
                       if written else "")
                + "A picture still asked for here was left out, had something in "
                "it to read, or was like another one.\n\n")
    except Exception as exc:  # noqa: BLE001 — briefs are best-effort
        logger.warning("story body: writing the scenes stopped (%s)", exc)
    total, written = len(everything), len(everything) - len(missing())
    if written:
        logger.info("story body: %d of %d shots model-written%s", written, total,
                    " from their own words" if told else "")
    else:
        logger.warning("story body: no scene was written, the headlines stand in")
    return ([_fill_gaps(story, fallback[i]) for i, story in enumerate(shots)],
            written * 2 >= total)


# ---------------------------------------------------------------- schedule

#: How much closer a picture's second framing is. At the size the pictures are
#: delivered (2816 px across) what is left is still a full HD frame.
CLOSE_UP = 1.45
#: And its left and its right part, for a picture that has to tell more than two
#: shots (engine/story_library.py, engine/dub_long.py): 1656 px across.
SIDE = 1.7
#: What each framing's file is called beside its picture's.
_FRAMING_NAMES = {"closer": "_close", "left": "_left", "right": "_right"}
#: The framings a picture has besides its whole, in the order they are taken.
FRAMINGS = tuple(_FRAMING_NAMES)


def framing_of(picture: Path) -> str:
    """Which of :data:`FRAMINGS` a file is, or ``""`` for a whole picture."""
    stem = Path(picture).stem
    return next((how for how, name in _FRAMING_NAMES.items() if stem.endswith(name)), "")


def whole_picture(picture: Path) -> Path:
    """The picture a :func:`framed` one was cut from, or *picture* itself."""
    picture = Path(picture)
    how = framing_of(picture)
    if not how:
        return picture
    stem = picture.stem[:-len(_FRAMING_NAMES[how])]
    return next((p for p in sorted(picture.parent.iterdir()) if p.stem == stem), picture)


def framed(picture: Path, how: str) -> Path:
    """*picture* framed as *how* says (:data:`FRAMINGS`), saved beside it:
    closer around what stands out in it, or its left or right part at that
    height. The picture itself when that cannot be made. Never raises."""
    picture = Path(picture)
    if how not in _FRAMING_NAMES:
        return picture
    out = picture.with_name(f"{picture.stem}{_FRAMING_NAMES[how]}.jpg")
    try:
        if not (out.exists() and out.stat().st_size):
            from PIL import Image

            from engine.short_storyboard import subject_point

            zoom = CLOSE_UP if how == "closer" else SIDE
            fx, fy = subject_point(picture, zoom)
            fx = {"left": 0.5 / zoom, "right": 1 - 0.5 / zoom}.get(how, fx)
            with Image.open(picture) as im:
                w, h = im.size
                cw, ch = w / zoom, h / zoom
                x = min(max(fx * w - cw / 2, 0.0), w - cw)
                y = min(max(fy * h - ch / 2, 0.0), h - ch)
                im.convert("RGB").crop(
                    (round(x), round(y), round(x + cw), round(y + ch))
                ).save(out, format="JPEG", quality=93)
        return out
    except Exception as exc:  # noqa: BLE001 - the picture comes back as it was
        logger.info("story body: no %s framing of %s (%s)", how, picture.name, exc)
        return picture


def close_up(picture: Path) -> Path:
    """*picture* framed closer around what stands out in it."""
    return framed(picture, "closer")


def _paces(window: StoryWindow, ends: Sequence[float],
           min_hold_s: float) -> List[Tuple[float, float, bool]]:
    """``(start, end, quick)``: a window that begins in the quick first minute
    and outlasts it keeps the quick cuts for that minute only. Until Dec 28
    2026 it kept them to its end, and a lead of five minutes showed its six
    pictures up to five times each."""
    from engine.scene_scheduler import _OPEN_FAST_WINDOW_S as minute

    if window.start >= minute:
        return [(window.start, window.end, False)]
    turn = min((e for e in ends if abs(e - minute) <= 5.0),
               key=lambda e: abs(e - minute), default=minute)
    if turn - window.start < min_hold_s or window.end - turn < min_hold_s:
        return [(window.start, window.end, True)]
    return [(window.start, turn, True), (turn, window.end, False)]


def running_order(pictures: int, cuts: int) -> List[Tuple[int, bool]]:
    """``(picture, closer)`` for each of a story's *cuts*.

    A story goes forward through its *pictures*, so that each is up while its
    own part is told. Where they are fewer than the cuts the last ones are seen
    again closer, two at a time (three once when their number is odd), so a
    picture comes back soon and never straight after itself."""
    if pictures < 1 or cuts < 1:
        return []
    again = min(pictures, max(0, cuts - pictures))
    if again == 1 and pictures > 1:
        order = [(k, False) for k in range(pictures)] + [(pictures - 2, True)]
    else:
        k = pictures - again
        order = [(j, False) for j in range(k)]
        while k < pictures:
            group = range(k, k + (3 if (pictures - k) % 2 and pictures - k > 1
                                  else min(2, pictures - k)))
            order += [(j, False) for j in group] + [(j, True) for j in group]
            k = group.stop
    return [order[c % len(order)] for c in range(cuts)]


def _cuts(windows: Sequence[StoryWindow], with_pictures: Sequence[int],
          audio_duration_s: float, *, max_hold_s: float, min_hold_s: float,
          transcript_words: Optional[Sequence[dict]],
          max_slots: int) -> List[Tuple[Optional[int], float]]:
    """``(story, seconds)`` for every cut: a window's index when it is a story
    *with_pictures*, the first of those for the intro, None for a look back."""
    from engine.scene_scheduler import (
        _OPEN_MAX_HOLD_S,
        _sentence_end_times,
        _snap_slots,
        _subdivide,
    )

    ends = _sentence_end_times(transcript_words)
    max_hold_s = longest_hold(audio_duration_s, max_hold_s, max_slots)
    min_hold_s = min(min_hold_s, max_hold_s / 2.0)
    out: List[Tuple[Optional[int], float]] = []
    for wi, w in enumerate(windows):
        if w.length <= 1e-6:
            continue
        story = (wi if wi in with_pictures
                 else min(with_pictures) if wi == 0 else None)
        for start, end, quick in _paces(w, ends, min_hold_s):
            eff_max = min(max_hold_s, _OPEN_MAX_HOLD_S) if quick else max_hold_s
            slots = _subdivide(end - start, eff_max, min_hold_s)
            if ends and len(slots) > 1:
                slots = _snap_slots(start, end, slots, ends,
                                    min_hold_s=min_hold_s, max_hold_s=eff_max)
            out += [(story, d) for d in slots]
    return out


def plan_story_schedule(
    windows: Sequence[StoryWindow],
    shots: Dict[int, Sequence[Path]],
    filler: Sequence[Path],
    audio_duration_s: float,
    *,
    max_hold_s: float = MAX_HOLD_S,
    min_hold_s: float = 6.0,
    transcript_words: Optional[Sequence[dict]] = None,
    max_slots: int = MAX_SLOTS,
    closer: Optional[Callable[[Path], Path]] = None,
) -> List[Tuple[Path, float]]:
    """``[(picture, hold), ...]`` where every story shows only its own shots.

    *shots* maps a window's index to its pictures in shot order. A story goes
    through them in :func:`running_order`: each once, and when it runs on
    longer than they last, some again as *closer* frames them (:func:`close_up`;
    without it the same picture). The first window (the intro, which speaks the
    lead story's hook) begins the first story's shots and that story goes on
    from there; any other window without shots (the closing) looks back at the
    stories' first pictures, framed closer, and then at *filler*. Durations sum
    to the audio; slot cuts snap to sentence ends like the chapter planner's.
    ``[]`` when no story has a picture.
    """
    from engine.scene_scheduler import _cap_slots

    own = {int(i): [Path(p) for p in ps] for i, ps in (shots or {}).items() if ps}
    if not own or not windows or not audio_duration_s:
        return []
    again = closer or (lambda picture: picture)
    cuts = _cuts(windows, sorted(own), audio_duration_s, max_hold_s=max_hold_s,
                 min_hold_s=min_hold_s, transcript_words=transcript_words,
                 max_slots=max_slots)
    order = {i: running_order(len(ps), sum(1 for story, _d in cuts if story == i))
             for i, ps in own.items()}
    # A look back begins where the stories did, with framings nobody has seen.
    near = [(i, k, True) for k in range(max(map(len, own.values())))
            for i in sorted(own) if k < len(own[i])]
    seen = {(i, k, True) for i, ks in order.items() for k, close in ks if close}
    back: list = ([x for x in near if x not in seen] + [Path(p) for p in filler or []]
                  + [x for x in near if x in seen])

    plan: List[Tuple[Path, float]] = []
    turn: Dict[Optional[int], int] = {}
    for story, seconds in cuts:
        k = turn.get(story, 0)
        turn[story] = k + 1
        pick = back[k % len(back)] if story is None else (story, *order[story][k])
        if isinstance(pick, tuple):
            i, n, close = pick
            pick = again(own[i][n]) if close else own[i][n]
        plan.append((pick, seconds))
    diff = float(audio_duration_s) - math.fsum(d for _p, d in plan)
    if plan and plan[-1][1] + diff >= 1.0:
        plan[-1] = (plan[-1][0], plan[-1][1] + diff)
    return _cap_slots(plan, max_slots)


def attach_passages(windows: Sequence[StoryWindow], audio_duration_s: float,
                    words: Optional[Sequence[dict]],
                    photographed: Optional[Mapping[int, int]] = None) -> None:
    """Give each story what is said while each of its pictures is on screen.

    The schedule is planned with stand-ins, exactly as it will be with the
    pictures (*photographed*: how many real photographs each story shows, which
    take turns with them), so the narration is cut where the screen is. A
    picture no cut would show is not drawn. Mutates *windows*.

    Until Dec 28 2026 every picture of a story was written from its headline
    and first sentence. That is most of a news item; First Principles tells
    eight minutes under two headings, and its film about a loom of 1924 was
    drawn from "The Opportunity".
    """
    from engine.real_photos import weave

    for _round in range(3):         # fewer pictures can move the ones left
        for w in windows:
            w.passages = []
        stand_in = {i: [Path(f"{i}-{k}") for k in range(w.shots)]
                    for i, w in enumerate(windows) if w.shots}
        if not stand_in:
            return
        lead = min(stand_in)
        plan = weave(
            plan_story_schedule(windows, stand_in, [], audio_duration_s,
                                transcript_words=words,
                                closer=lambda p: p.with_suffix(".close")),
            windows, {i: [Path(f"photo-{i}-{k}") for k in range(n)]
                      for i, n in (photographed or {}).items() if n})
        said: Dict[int, Dict[int, List[str]]] = {i: {} for i in stand_in}
        at = 0.0
        for picture, seconds in plan:
            start, at = at, at + seconds
            m = re.fullmatch(r"(\d+)-(\d+)(?:\.close)?", picture.name)
            if not m:
                continue
            i, k = int(m.group(1)), int(m.group(2))
            here = next((j for j, w in enumerate(windows)
                         if w.start <= (start + at) / 2 < w.end), None)
            if here == i or (here == 0 and i == lead):      # not a look back
                said[i].setdefault(k, []).append(_words_between(words, start, at))
        spare = False
        for i, w in enumerate(windows):
            if w.shots:
                spare = spare or w.shots > max(1, len(said[i]))
                w.shots = max(1, len(said[i]))
                w.passages = [" (...) ".join(t for t in said[i][k] if t)
                              for k in sorted(said[i])] or [""]
        if not spare:
            return


def _words_between(words: Optional[Sequence[dict]], start: float, end: float) -> str:
    from engine.captions import join_split_text

    out = []
    for w in words or []:
        try:
            if start <= (float(w["start"]) + float(w["end"])) / 2 < end:
                out.append(str(w.get("word") or "").strip())
        except (KeyError, TypeError, ValueError):
            continue
    return join_split_text(" ".join(t for t in out if t))    # "25 ,846" is one number


def shot_owner_map(paths: Sequence[Path], owners: Sequence[int]) -> Dict[int, List[Path]]:
    """Pair generated pictures (``grok_NN`` = prompt NN) back to their window."""
    out: Dict[int, List[Path]] = {}
    for p in paths or []:
        m = re.match(r"grok_(\d+)\.", Path(p).name)
        if not m:
            continue
        idx = int(m.group(1))
        if 0 <= idx < len(owners):
            out.setdefault(int(owners[idx]), []).append(Path(p))
    return out


# ---------------------------------------------------------------- labels

def story_labels(windows: Sequence[StoryWindow]) -> List[Tuple[float, float, str]]:
    """``[(start, end, text)]`` for the label that stays with each story.

    It starts when the chapter card ends (or 0.3 s in when the title is too
    long for a card), and ends 0.3 s before the next chapter or after
    ``_LABEL_MAX_S``, whichever comes first. The text is
    the title whole, or its first clause whole; a title that has neither
    under ``STORY_LABEL_MAX`` gets no label. Generic lead labels and
    structural chapters get none.
    """
    from engine.titles import (
        CHAPTER_CARD_MAX,
        CLAUSE_BREAK_WORDS,
        CLAUSE_STUB_TAIL_WORDS,
        ELLIPSIS,
        STORY_LABEL_MAX,
        fit_first_clause,
        fits,
    )

    out: List[Tuple[float, float, str]] = []
    for w in windows or []:
        title = " ".join(str(w.title or "").split())
        if (not w.shots or is_structural(title) or _norm_title(title) in GENERIC_TITLES
                or title.endswith((ELLIPSIS, "..."))):
            continue
        text = fit_first_clause(title, STORY_LABEL_MAX, ellipsis=ELLIPSIS)
        if not text or text.endswith(ELLIPSIS):
            continue
        # A label that ends on "with" / "the" reads as cut, even when the
        # chapter title itself was (MAG 7 Ep70): whole or absent.
        last = text.rstrip(" .,;:").rsplit(" ", 1)[-1].lower()
        if last in CLAUSE_BREAK_WORDS or last in CLAUSE_STUB_TAIL_WORDS:
            continue
        card = w.start >= 5.0 and fits(title, CHAPTER_CARD_MAX)
        start = w.start + (_CARD_SECONDS if card else 0.0) + _LABEL_GAP_AFTER_CARD_S
        end = min(w.end - _LABEL_GAP_AFTER_CARD_S, start + _LABEL_MAX_S)
        if end - start >= _LABEL_MIN_WINDOW_S:
            out.append((round(start, 2), round(end, 2), text))
    return out


# ---------------------------------------------------------------- result

@dataclass
class StoryBody:
    variant: str = ""
    reason: str = ""
    windows: List[StoryWindow] = field(default_factory=list)
    briefs: List[str] = field(default_factory=list)      # flat, prompt order
    owners: List[int] = field(default_factory=list)      # window index per brief
    contexts: List[str] = field(default_factory=list)    # scheduler context per brief
    spoken: List[str] = field(default_factory=list)      # said over each brief's picture
    model_written: bool = False

    @property
    def active(self) -> bool:
        return self.variant in STORY_LED and bool(self.briefs)

    def as_metric(self) -> dict:
        if not self.variant:
            return {}
        out = {"long_form_story_body": self.variant}
        if self.reason:
            out["long_form_story_body_reason"] = self.reason
        if self.variant in STORY_LED:
            out["long_form_story_shots"] = len(self.briefs)
            out["long_form_story_stories"] = len({o for o in self.owners})
            out["long_form_story_briefs_model"] = bool(self.model_written)
        return out


def least_stories(config) -> int:
    """How many stories must have pictures for the story plan to be used. A
    narrative show tells ONE in sections, and First Principles often has a
    single section between its intro and closing, or none."""
    return 1 if getattr(config, "narrative_mode", False) else 2


def plan(config, *, episode_num: int, chapters, audio_duration_s: float,
         headlines: Sequence[str], digest_text: str = "", hook: str = "",
         words: Optional[Sequence[dict]] = None,
         tracker: Optional[dict] = None,
         photographed: Optional[Mapping[int, int]] = None) -> StoryBody:
    """Decide the arm and, in the story arm, write every shot's brief: fewer
    for a story that shows real photographs (*photographed*, their number by
    window index). *words* is the narration on the video's timeline: with it a
    picture is written from what is said over it. Never raises."""
    out = StoryBody()
    try:
        want = wants_story_body(config, episode_num)
        if want is None:
            return out
        if not want:
            out.variant, out.reason = VARIANT_CONTROL, "control arm"
            return out
        from engine.scene_briefs import house_style

        yt = config.youtube
        # On a narrative show a section's pictures are not capped at a news
        # item's: the same airtime a picture as on every story.
        narrative = bool(getattr(config, "narrative_mode", False))
        max_total = int(getattr(yt, "long_form_story_max_shots",
                                MAX_TOTAL_SHOTS) or MAX_TOTAL_SHOTS)
        per_story = int(getattr(yt, "long_form_story_max_shots_per_story",
                                MAX_SHOTS_PER_STORY) or MAX_SHOTS_PER_STORY)
        windows = plan_windows(
            chapters, audio_duration_s,
            seconds_per_shot=float(getattr(yt, "long_form_story_seconds_per_shot",
                                           SECONDS_PER_SHOT) or SECONDS_PER_SHOT),
            max_per_story=max_total if narrative else per_story,
            max_total=max_total, photographed=photographed,
            lists=bool(words), narrative=narrative,
        )
        stories = [(i, w) for i, w in enumerate(windows) if w.shots]
        if sum(not is_list(w.title) for _i, w in stories) < least_stories(config):
            out.variant = VARIANT_FALLBACK
            out.reason = ("no story chapter" if narrative
                          else "fewer than two story chapters")
            return out
        attach_story_context(windows, headlines, digest_text)
        if words:
            attach_passages(windows, audio_duration_s, words, photographed)
        briefs, model_written = generate_shot_briefs(
            [(w.context or w.title, w.shots) for _i, w in stories],
            passages=[w.passages for _i, w in stories],
            one_story=(hook or "").strip() if narrative else "",
            show_name=getattr(config, "name", ""),
            show_descriptor=house_style(yt),
            enabled=bool(getattr(yt, "scene_briefs_enabled", True)),
            tracker=tracker,
        )
        for (i, w), shot_list in zip(stories, briefs):
            logger.info("story body: %s: %s", w.title, " | ".join(shot_list))
            for k, b in enumerate(shot_list):
                out.briefs.append(b)
                out.owners.append(i)
                out.contexts.append(f"{w.title} {b}")
                out.spoken.append(w.passages[k] if k < len(w.passages) else "")
        out.windows = list(windows)
        out.model_written = model_written
        out.variant = VARIANT_ON if mode(config) == "on" else VARIANT_STORY
        return out
    except Exception as exc:  # noqa: BLE001 — never block a publish
        logger.warning("story body: plan failed (%s)", exc)
        out.variant, out.reason = VARIANT_FALLBACK, f"plan raised: {exc}"
        out.briefs, out.owners, out.contexts, out.spoken = [], [], [], []
        return out
