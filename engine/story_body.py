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
   different distances), written in one Grok text call. Inside a chapter
   only that story's own shots are shown; the intro shows the lead story's;
   a list section (Also Today, the closing) shows the library and the
   stories' first shots. Never another story's picture inside a story.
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
from typing import Dict, List, Optional, Sequence, Tuple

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
VARIANTS = (VARIANT_STORY, VARIANT_CONTROL, VARIANT_FALLBACK, VARIANT_ON)
STORY_LED = (VARIANT_STORY, VARIANT_ON)

#: A chapter shorter than this is not a story with pictures of its own.
MIN_STORY_S = 15.0
#: Default airtime per picture inside a story.
SECONDS_PER_SHOT = 30.0
MAX_SHOTS_PER_STORY = 4
#: Hard ceiling on fresh 16:9 pictures for one episode ($0.02 each).
MAX_TOTAL_SHOTS = 24
#: The lead story (and the intro before it) never has fewer pictures.
LEAD_MIN_SHOTS = 3
#: Slot ceiling for the story plan. The chapter planner's 36
#: (engine.scene_scheduler._MAX_SLIDESHOW_SLOTS) held a 13-minute episode
#: to ~22 s a picture; inputs are deduplicated, so slots cost one zoompan
#: and one crossfade each. Measured in the Dec 1 rehearsal before raising.
MAX_SLOTS = 56

#: Chapters that are not stories (no pictures of their own, no label).
STRUCTURAL_TITLES = frozenset({
    "introduction", "intro", "closing", "outro", "tomorrow teaser", "teaser",
    "also today", "sources", "on the horizon", "before we go", "the tape",
    "quick hits", "week in review", "listener mail", "credits",
})
#: Generic lead labels: a story (it gets pictures) but never a label.
GENERIC_TITLES = frozenset({"top story", "lead", "lead story", "the lead",
                            "top stories", "the ten", "headlines"})

_LABEL_GAP_AFTER_CARD_S = 0.3
#: Matches engine.video._CHAPTER_CARD_SECONDS (a card owns that window).
_CARD_SECONDS = 4.0
_LABEL_MIN_WINDOW_S = 8.0

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOP = frozenset({"the", "a", "an", "of", "to", "in", "on", "for", "and", "with",
                   "as", "at", "by", "from", "is", "its", "it", "new", "over"})


def _norm_title(title: str) -> str:
    return " ".join(str(title or "").lower().split()).rstrip(".:")


def is_structural(title: str) -> bool:
    t = _norm_title(title)
    return not t or t in STRUCTURAL_TITLES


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

    @property
    def length(self) -> float:
        return self.end - self.start


def plan_windows(
    chapters,
    audio_duration_s: float,
    *,
    seconds_per_shot: float = SECONDS_PER_SHOT,
    max_per_story: int = MAX_SHOTS_PER_STORY,
    max_total: int = MAX_TOTAL_SHOTS,
    min_story_s: float = MIN_STORY_S,
) -> List[StoryWindow]:
    """The episode's chapter windows, each story with its picture count.

    The counts are ``round(airtime / seconds_per_shot)`` clamped to
    ``[1, max_per_story]``; when they add past ``max_total`` the story with
    the most pictures per second loses one until they fit (a story never
    drops below one while another still has two). ``[]`` when the chapters
    are unusable.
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
    spp = max(5.0, float(seconds_per_shot or SECONDS_PER_SHOT))
    cap = max(1, int(max_per_story or 1))
    for start, end, title in windows:
        w = StoryWindow(float(start), float(end), str(title or ""))
        if not is_structural(w.title) and w.length >= min_story_s:
            w.shots = max(1, min(cap, int(round(w.length / spp))))
        out.append(w)
    stories = [w for w in out if w.shots]
    # The opening is where viewers decide: the intro speaks the lead
    # story's hook and shows the lead's pictures, so the lead's count
    # covers both windows and is never under LEAD_MIN_SHOTS.
    if stories:
        lead = stories[0]
        intro = out[0] if out and out[0] is not lead and not out[0].shots else None
        air = lead.length + (intro.length if intro is not None and intro.start < 1.0 else 0.0)
        lead.shots = max(min(LEAD_MIN_SHOTS, cap), min(cap, int(round(air / spp))))
    budget = max(1, int(max_total or MAX_TOTAL_SHOTS))
    # Too many stories for the budget: the shortest lose their pictures.
    if len(stories) > budget:
        for w in sorted(stories, key=lambda x: x.length)[:len(stories) - budget]:
            w.shots = 0
        stories = [w for w in out if w.shots]
    while sum(w.shots for w in stories) > budget:
        w = max((x for x in stories if x.shots > 1),
                key=lambda x: x.shots / max(x.length, 1.0), default=None)
        if w is None:
            break
        w.shots -= 1
    return out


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


def _section_first_sentence(digest_text: str, title: str) -> str:
    """The first prose sentence after the line carrying *title*."""
    if not digest_text or not title:
        return ""
    lines = digest_text.splitlines()
    key = _norm_title(re.sub(r"[*_#`>]", " ", title))
    # A heading or bold line carrying the title first; any line after.
    order = sorted(range(len(lines)), key=lambda k: (
        0 if lines[k].lstrip().startswith(("#", "**", "1", "2", "3", "4", "5",
                                            "6", "7", "8", "9")) else 1, k))
    for i in order:
        line = lines[i]
        flat = _norm_title(re.sub(r"[*_#`>\[\]]", " ", line))
        if key and key in flat:
            rest = flat.split(key, 1)[1].strip(" :-–—")
            body = rest or ""
            j = i + 1
            while not body and j < len(lines):
                body = lines[j].strip()
                j += 1
            body = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", body)
            body = re.sub(r"[*_`#>]", "", body).strip()
            first = re.split(r"(?<=[.!?])\s", body, maxsplit=1)[0].strip()
            return first if 5 <= len(first.split()) <= 45 else ""
    return ""


# ---------------------------------------------------------------- briefs

_SHOT_FRAMINGS = (
    "wide establishing view",
    "medium shot of the main subject",
    "close-up detail",
    "low-angle view with people at work",
)


def _fallback_shots(story: str, n: int) -> List[str]:
    from engine.scene_briefs import deterministic_briefs

    base = (deterministic_briefs([story], max_n=1) or [story])[0]
    base = " ".join(base.split()[:20])
    return [f"{base}, {_SHOT_FRAMINGS[k % len(_SHOT_FRAMINGS)]}" for k in range(n)]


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


def generate_shot_briefs(
    stories: Sequence[Tuple[str, int]],
    *,
    show_name: str = "",
    show_descriptor: str = "",
    model: str = "grok-4.3",
    enabled: bool = True,
    tracker: Optional[dict] = None,
) -> Tuple[List[List[str]], bool]:
    """``(briefs per story, model_written)``: ``n`` distinct shots of each story.

    One Grok text call for the whole episode. Each story's shots differ in
    subject and distance but stay on that story. A story the model misses
    (or a failed call) gets the deterministic brief at different framings,
    so the shape of the output always equals the input. Never raises.
    """
    from engine.picture_people import RULE as _NO_REAL_PEOPLE
    from engine.picture_people import anonymise
    from engine.scene_briefs import _brief_ok, _clean_brief, dedupe_briefs

    stories = [(str(s or "").strip(), max(1, int(n))) for s, n in stories
               if str(s or "").strip()]
    if not stories:
        return [], False
    fallback = [_fallback_shots(s, n) for s, n in stories]
    if not enabled:
        return fallback, False
    numbered = "\n".join(f"{i + 1}. ({n} shots) {s}" for i, (s, n) in enumerate(stories))
    prompt = (
        f"You are the picture editor for \"{show_name or 'a daily news podcast'}\". "
        f"House visual style: {show_descriptor or 'photorealistic editorial photography'}.\n\n"
        "Each story below is told on screen for a while, so it needs several "
        "DIFFERENT pictures, the number given in brackets. Every picture must "
        "be recognisably about its own story and no other. Across one story's "
        "pictures, change the subject (the place, the machine or object, the "
        "people at work, a telling detail) and the distance (wide, medium, "
        "close), and give each a setting, a light and a camera angle. Each "
        "picture is one literal, photographable scene of 6-32 words. Rules: "
        "no text, numbers, logos, charts, captions or signage in any scene; "
        f"{_NO_REAL_PEOPLE}; never invent facts beyond the story line.\n\n"
        f"Stories:\n{numbered}\n\n"
        f"Return ONLY a JSON array of {len(stories)} arrays of strings, one "
        "array per story in the same order, each with exactly the number of "
        "pictures asked for."
    )
    try:
        from engine.generator import _call_grok
        from engine.tracking import record_llm_usage_from_meta

        total = sum(n for _s, n in stories)
        text, meta = _call_grok(prompt, model=model, temperature=0.6,
                                max_tokens=90 * total + 300)
        record_llm_usage_from_meta(tracker, "story_shot_briefs", meta)
        data = _parse_nested(text)
        if not data:
            raise ValueError("no JSON array in the shot-brief response")
        out: List[List[str]] = []
        written = 0
        for i, (story, n) in enumerate(stories):
            raw = data[i] if i < len(data) and isinstance(data[i], list) else []
            shots = [anonymise(t) for t in (_clean_brief(x) for x in raw if isinstance(x, str))
                     if _brief_ok(t)]
            shots = dedupe_briefs(shots)[:n]
            written += len(shots)
            k = 0
            while len(shots) < n:
                shots.append(fallback[i][k % len(fallback[i])])
                k += 1
            out.append(shots)
        if written < max(1, total // 2):
            raise ValueError(f"only {written} of {total} shots usable")
        logger.info("story body: %d of %d shots model-written", written, total)
        return out, True
    except Exception as exc:  # noqa: BLE001 — briefs are best-effort
        logger.warning("story body: shot briefs fell back (%s)", exc)
        return fallback, False


# ---------------------------------------------------------------- schedule

def plan_story_schedule(
    windows: Sequence[StoryWindow],
    shots: Dict[int, Sequence[Path]],
    filler: Sequence[Path],
    audio_duration_s: float,
    *,
    max_hold_s: float = 15.0,
    min_hold_s: float = 6.0,
    transcript_words: Optional[Sequence[dict]] = None,
    max_slots: int = MAX_SLOTS,
) -> List[Tuple[Path, float]]:
    """``[(picture, hold), ...]`` where every story shows only its own shots.

    *shots* maps a window's index to its pictures in shot order. A story
    window rotates through its own shots (never the same picture twice in a
    row when it has two). The first window (the intro, which speaks the
    lead story's hook) uses the first story's shots; any other window
    without shots (a list section, the closing) rotates through *filler*
    (the library and each story's first shot). Durations sum to the audio;
    slot cuts snap to sentence ends like the chapter planner's. ``[]`` when
    no story has a picture.
    """
    from engine.scene_scheduler import (
        _OPEN_FAST_WINDOW_S,
        _OPEN_MAX_HOLD_S,
        _cap_slots,
        _sentence_end_times,
        _snap_slots,
        _subdivide,
    )

    own = {int(i): [Path(p) for p in ps] for i, ps in (shots or {}).items() if ps}
    if not own or not windows or not audio_duration_s:
        return []
    lead = own[min(own)]
    fill = [Path(p) for p in (filler or [])]
    firsts = [own[i][0] for i in sorted(own)]
    fill_pool: List[Path] = []
    for p in firsts + fill:
        if p not in fill_pool:
            fill_pool.append(p)
    ends = _sentence_end_times(transcript_words)
    # Size the holds so the plan fits max_slots without the cap's merges:
    # a merge keeps the LEFT picture, so across a chapter edge it would put
    # one story's picture into the next story.
    if max_slots and float(audio_duration_s) / max(1, int(max_slots) - 12) > max_hold_s:
        max_hold_s = float(audio_duration_s) / max(1, int(max_slots) - 12)
        min_hold_s = min(min_hold_s, max_hold_s / 2.0)

    plan: List[Tuple[Path, float]] = []
    last: Optional[Path] = None
    fill_i = 0
    for wi, w in enumerate(windows):
        if w.length <= 1e-6:
            continue
        eff_max = (min(max_hold_s, _OPEN_MAX_HOLD_S)
                   if w.start < _OPEN_FAST_WINDOW_S else max_hold_s)
        slots = _subdivide(w.length, eff_max, min_hold_s)
        if ends and len(slots) > 1:
            slots = _snap_slots(w.start, w.end, slots, ends,
                                min_hold_s=min_hold_s, max_hold_s=eff_max)
        if wi in own:
            pool, k = own[wi], 0
        elif wi == 0:
            pool, k = lead, 0
        else:
            pool, k = fill_pool, fill_i
        for d in slots:
            pick = pool[k % len(pool)]
            if pick == last and len(pool) > 1:
                k += 1
                pick = pool[k % len(pool)]
            k += 1
            plan.append((pick, d))
            last = pick
        if pool is fill_pool:
            fill_i = k
    diff = float(audio_duration_s) - math.fsum(d for _p, d in plan)
    if plan and plan[-1][1] + diff >= 1.0:
        plan[-1] = (plan[-1][0], plan[-1][1] + diff)
    return _cap_slots(plan, max_slots)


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
    long for a card), and ends 0.3 s before the next chapter. The text is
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
        if (not w.shots or not title or _norm_title(title) in GENERIC_TITLES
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
        end = w.end - _LABEL_GAP_AFTER_CARD_S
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


def plan(config, *, episode_num: int, chapters, audio_duration_s: float,
         headlines: Sequence[str], digest_text: str = "",
         tracker: Optional[dict] = None) -> StoryBody:
    """Decide the arm and, in the story arm, write every shot's brief. Never raises."""
    out = StoryBody()
    try:
        want = wants_story_body(config, episode_num)
        if want is None:
            return out
        if not want:
            out.variant, out.reason = VARIANT_CONTROL, "control arm"
            return out
        yt = config.youtube
        # A narrative show tells ONE story in sections, and FPD often has a
        # single section between its intro and closing (Ep179, Dec 2 2026:
        # "Introduction / The First Principle / Closing" fell back on the
        # first day UC and FPD ran "on"). Its sections are all the same
        # story, so one is enough, and a section's pictures are not capped
        # at a news item's four: ~30 s a picture, as on every story.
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
            max_total=max_total,
        )
        stories = [(i, w) for i, w in enumerate(windows) if w.shots]
        if len(stories) < (1 if narrative else 2):
            out.variant = VARIANT_FALLBACK
            out.reason = ("no story chapter" if narrative
                          else "fewer than two story chapters")
            return out
        attach_story_context(windows, headlines, digest_text)
        briefs, model_written = generate_shot_briefs(
            [(w.context or w.title, w.shots) for _i, w in stories],
            show_name=getattr(config, "name", ""),
            show_descriptor=getattr(yt, "grok_image_descriptor",
                                    "photorealistic news photo"),
            enabled=bool(getattr(yt, "scene_briefs_enabled", True)),
            tracker=tracker,
        )
        for (i, w), shot_list in zip(stories, briefs):
            for b in shot_list:
                out.briefs.append(b)
                out.owners.append(i)
                out.contexts.append(f"{w.title} {b}")
        out.windows = list(windows)
        out.model_written = model_written
        out.variant = VARIANT_ON if mode(config) == "on" else VARIANT_STORY
        return out
    except Exception as exc:  # noqa: BLE001 — never block a publish
        logger.warning("story body: plan failed (%s)", exc)
        out.variant, out.reason = VARIANT_FALLBACK, f"plan raised: {exc}"
        out.briefs, out.owners, out.contexts = [], [], []
        return out
