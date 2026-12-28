"""Bounded real-motion retry on the hook Short (Sep 22 2026).

WHY: the Shorts motion A/B stalled at n=4 and the long-form clip pilot
was retired (~1/3 clip success at ~$0.35 an episode, a render that
crowded the pipeline timeout), so every Short on the flagships opens on
a Ken Burns still. This is the smallest honest retry: ONE ~4 s Grok
video clip on the HOOK Short of the three flagships (the Short that
earns 22-30 views against 6 for the second window), so the Short opens
on motion, and stills from the clip onward.

The whole contract is that a failed treatment can never masquerade as a
treatment: the cost gate runs BEFORE any request, the clip step has its
own wall-clock budget under the pipeline's, a shortfall records
``hook_stills`` with the reason, and a show whose b-roll pool already
opened the Short records ``broll_open`` — never the A/B's ``"stills"``
label, which ``scripts/build_shorts_ab_report.py`` sweeps up fail-open.
The three labels land on the video index (``variant``) and ride into
``api/youtube_early_reach.json`` so the age-matched reach can be sliced
by arm at the readout. Never raises; disabled is a no-op that never
imports the generator.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple

from engine.picture_people import anonymise

logger = logging.getLogger(__name__)

VARIANT_MOTION_OPEN = "motion_open"
VARIANT_HOOK_STILLS = "hook_stills"
VARIANT_BROLL_OPEN = "broll_open"
#: Oct 18 2026: a control day of the alternate-day A/B. Separate labels so
#: a planned control is never read as a failed clip (``hook_stills``).
VARIANT_CONTROL_STILLS = "control_stills"
VARIANT_CONTROL_BROLL = "control_broll"
#: Dec 28 2026: the beats after the opening are clips of their own pictures
#: too (:func:`plan_story_motion`), not only the first four seconds.
VARIANT_FULL_MOTION = "full_motion"
VARIANTS = (VARIANT_MOTION_OPEN, VARIANT_FULL_MOTION, VARIANT_BROLL_OPEN,
            VARIANT_HOOK_STILLS, VARIANT_CONTROL_STILLS, VARIANT_CONTROL_BROLL)
CONTROL_REASON = "alternate-day control"

#: The pipeline must have at least this much wall-clock left before the
#: clip step is attempted — the Shorts render, upload and commit follow.
PIPELINE_BUDGET_FLOOR_S = 300.0
#: Still hold once the opening clip has played, matching the flat Shorts
#: pace (engine.video._SHORT_SCENE_DURATION_SECONDS) so a one-clip hybrid
#: does not park on a single still for the remaining ~30 s.
STILL_MAX_HOLD_S = 7.0

_MOTION_SUFFIX = ", gentle camera motion, no text, no captions, no logos"


@dataclass
class HookMotion:
    """What the hook Short actually opened on, and what it cost."""

    clip_path: Optional[Path] = None
    variant: str = VARIANT_HOOK_STILLS
    fallback_reason: str = ""
    cost_usd: float = 0.0
    seconds: int = 0
    requested: bool = False
    control: bool = False
    #: Nov 29 2026: the model that made the clip, and the scene it animated
    #: (None for a text-to-video clip). A clip made from the Short's first
    #: scene means that still should not follow it straight away.
    model: str = ""
    source_image: Optional[Path] = None
    #: Dec 28 2026: clips in the Short, counted only when there is more than
    #: the opening one (:func:`plan_story_motion`).
    clips: int = 0

    def as_metric(self) -> dict:
        out = {
            "hook_short_motion": self.variant,
            "hook_short_motion_cost_usd": round(float(self.cost_usd), 4),
            "hook_short_motion_reason": self.fallback_reason,
        }
        if self.model:
            out["hook_short_motion_model"] = self.model
        if self.clips > 1:
            out["hook_short_motion_clips"] = int(self.clips)
        return out


def is_enabled(config) -> bool:
    """True when this show opts into the hook-Short motion retry."""
    yt = getattr(config, "youtube", None)
    return bool(getattr(yt, "hook_short_motion", False))


def is_control_day(config, episode_date) -> bool:
    """True on the days the alternate-day A/B ships no clip.

    Oct 18 2026: the clip ($0.28 a Short) ran on every flagship hook Short
    with no same-show control, and the drop-week comparison could not
    separate it from the general recovery. Even calendar days (by date
    ordinal) get the clip, odd days are the control, so each show is its
    own control and both arms see every weekday over a fortnight.
    """
    yt = getattr(config, "youtube", None)
    # Nov 29 2026: the alternate-day split read HIT; one day in N stays a
    # holdout so the arm keeps a same-show control. N > 0 supersedes the
    # alternate flag.
    try:
        every = int(getattr(yt, "hook_short_motion_holdout_every", 0) or 0)
    except (TypeError, ValueError):
        every = 0
    if episode_date is None:
        return False
    try:
        ordinal = episode_date.toordinal()
    except AttributeError:
        return False
    if every > 1:
        return ordinal % every == 0
    if not bool(getattr(yt, "hook_short_motion_alternate", False)):
        return False
    return ordinal % 2 == 1


def motion_prompt(scene_brief: str, hook: str) -> str:
    """The clip prompt: the hook Short's own scene brief, plus motion."""
    subject = anonymise(" ".join(str(scene_brief or hook or "").split()).rstrip("."))
    return f"{subject}{_MOTION_SUFFIX}"


#: The camera move of each beat's clip, by turns, so a Short told in clips
#: is not one push-in after another. The opening keeps the first.
CAMERA_MOVES = (
    "Slow cinematic camera push-in",
    "Slow sideways camera move with depth between the near and the far",
    "Slow arc of the camera around the subject",
    "Slow pull-back of the camera that reveals the place",
)


def animate_prompt(scene_brief: str, hook: str, *,
                   move: str = CAMERA_MOVES[0]) -> str:
    """The prompt when the clip animates the scene itself (image to video).

    The picture already carries the subject, so the prompt asks only for
    motion that suits it, and names the subject so the model moves the
    right thing. A described shape, never a quotable line.
    """
    subject = anonymise(" ".join(str(scene_brief or hook or "").split()).rstrip("."))
    lead = f"Bring this picture to life: {subject}. " if subject else (
        "Bring this picture to life. ")
    return (lead + f"{move}, natural motion in the "
            "scene, keep the composition and lighting of the picture"
            + _MOTION_SUFFIX)


def clip_model(config) -> str:
    """The configured clip model (the text-to-video default when unset)."""
    yt = getattr(config, "youtube", None)
    model = str(getattr(yt, "hook_short_motion_model", "") or "").strip()
    return model or "grok-imagine-video"


def plan_hook_motion(
    config,
    *,
    work_dir: Path,
    episode_num: int,
    scene_brief: str = "",
    hook: str = "",
    budget_s: Optional[float] = None,
    spent_usd: float = 0.0,
    pipeline_budget_left_s: Optional[float] = None,
    episode_date=None,
    source_image: Optional[Path] = None,
) -> HookMotion:
    """Try for ONE opening clip on the hook Short. Never raises.

    Order of gates, cheapest first: disabled → nothing to film →
    pipeline budget floor → cost ceiling (computed from the price table,
    BEFORE any request) → the request itself under its own wall-clock
    budget. Every shortfall returns ``hook_stills`` with the reason.
    """
    result = HookMotion()
    if not is_enabled(config):
        result.fallback_reason = "disabled"
        return result
    if is_control_day(config, episode_date):
        result.control = True
        result.variant = VARIANT_CONTROL_STILLS
        result.fallback_reason = CONTROL_REASON
        logger.info("Hook Short motion: control day — no clip requested")
        return result

    def _stills(reason: str) -> HookMotion:
        result.clip_path = None
        result.variant = VARIANT_HOOK_STILLS
        result.fallback_reason = reason
        logger.warning(
            "Hook Short motion: stills (%s) — the index records the arm "
            "that actually shipped", reason,
        )
        return result

    if not (scene_brief or hook):
        return _stills("no scene brief and no hook to film")

    yt = config.youtube
    try:
        seconds = max(2, min(int(getattr(yt, "hook_short_motion_seconds", 4) or 4), 8))
        max_cost = float(getattr(yt, "hook_short_motion_max_cost_usd", 0.30) or 0.30)
        clip_budget = float(
            budget_s if budget_s is not None
            else (getattr(yt, "hook_short_motion_budget_seconds", 150.0) or 150.0)
        )
    except (TypeError, ValueError) as exc:
        return _stills(f"malformed hook_short_motion config: {exc}")
    result.seconds = seconds

    if (pipeline_budget_left_s is not None
            and float(pipeline_budget_left_s) < PIPELINE_BUDGET_FLOOR_S):
        return _stills(
            f"pipeline budget {float(pipeline_budget_left_s):.0f}s under the "
            f"{PIPELINE_BUDGET_FLOOR_S:.0f}s floor"
        )

    model = clip_model(config)
    result.model = model
    animate = None
    # Cost gate BEFORE any import of the generator or any request.
    try:
        from engine.grok_video import (
            IMAGE_INPUT_COST_USD,
            IMAGE_TO_VIDEO_MODELS,
            video_cost_per_second,
        )
        per_second = video_cost_per_second(model, "720p")
        if (model in IMAGE_TO_VIDEO_MODELS and source_image is not None
                and Path(source_image).exists()):
            animate = Path(source_image)
        image_cost = IMAGE_INPUT_COST_USD if animate else 0.0
    except Exception:  # noqa: BLE001
        per_second, image_cost = 0.07, 0.0
    projected = per_second * seconds + image_cost
    if float(spent_usd) + projected > max_cost:
        return _stills(
            f"cost ceiling (${float(spent_usd):.2f} spent + ${projected:.2f} "
            f"projected > ${max_cost:.2f})"
        )

    try:
        from engine.grok_video_clips import generate_short_clips
    except Exception as exc:  # noqa: BLE001
        return _stills(f"clip module unavailable: {exc}")

    result.requested = True
    try:
        clip_set = generate_short_clips(
            work_dir=Path(work_dir) / "hook_motion",
            episode_num=int(episode_num),
            contexts=[scene_brief or hook],
            hook=hook,
            show_config=config,
            count=1,
            seconds=seconds,
            resolution="720p",
            aspect="9:16",
            budget_s=clip_budget,
            prompt_override=(animate_prompt(scene_brief, hook) if animate
                             else motion_prompt(scene_brief, hook)),
            model=model,
            image_path=animate,
        )
    except Exception as exc:  # noqa: BLE001 — never block a publish
        return _stills(f"clip generation raised: {exc}")

    result.cost_usd = float(getattr(clip_set, "total_cost_usd", 0.0) or 0.0)
    paths = [Path(p) for p in getattr(clip_set, "paths", []) or []]
    paths = [p for p in paths if p.exists() and p.stat().st_size > 0]
    if not paths:
        failures = list(getattr(clip_set, "failures", []) or [])
        return _stills(failures[0] if failures else "no clip landed in budget")

    result.clip_path = paths[0]
    result.variant = VARIANT_MOTION_OPEN
    result.source_image = animate
    logger.info(
        "Hook Short motion: opening on a %ds clip ($%.2f)",
        seconds, result.cost_usd,
    )
    return result


# ---------------------------------------------------------------------------
# Motion through the whole Short (Dec 28 2026)
# ---------------------------------------------------------------------------
#
# The opening clip (Nov 29) more than doubled how long a viewer stays (EN
# hook Shorts at day 3, Dec 27: 21 s watched against 13-15 s on the control
# days) and did not move how many views a Short gets (16.5 against 24-26).
# The rest of the Short is stills, so this asks whether motion that goes on
# holds the viewer further: with ``youtube.hook_short_full_motion`` the
# storyboard's next beats (engine/short_storyboard.py) are clips of their own
# pictures as well. "ab" gives it to half of a show's episodes, by a hash with
# its own salt; the other half keeps the opening clip alone, so the two arms
# differ in nothing else. About $0.48 a Short on 1.5-lite.

FULL_OFF, FULL_AB, FULL_ON = "off", "ab", "on"
#: Clips after the opening one. The last beat stays a still: the end card
#: covers most of it.
FULL_MOTION_CLIPS = 3
#: Fewer landed clips than this and the Short ships as the opening clip alone.
FULL_MOTION_MIN_CLIPS = 2


@dataclass
class StoryMotion:
    """The clips made for the beats after the opening: ``{beat: (path,
    seconds)}``. Empty when the arm did not land, whatever it cost."""

    clips: Dict[int, Tuple[Path, float]] = field(default_factory=dict)
    cost_usd: float = 0.0
    reason: str = ""


def full_motion(config, episode_num) -> bool:
    """Whether this episode's hook Short is told in clips throughout."""
    import hashlib

    yt = getattr(config, "youtube", None)
    mode = getattr(yt, "hook_short_full_motion", FULL_OFF)
    mode = FULL_ON if mode is True else str(mode or FULL_OFF).strip().lower()
    if mode == FULL_ON:
        return True
    if mode != FULL_AB:
        return False
    try:
        digest = hashlib.sha256(
            f"hook-full-motion:{config.slug}:{int(episode_num)}".encode()).digest()
    except (AttributeError, TypeError, ValueError):
        return False
    return digest[-1] % 2 == 0


def plan_story_motion(
    config,
    *,
    work_dir: Path,
    episode_num: int,
    pictures: Mapping[int, Path],
    scenes: Mapping[int, str],
    hook: str = "",
    pipeline_budget_left_s: Optional[float] = None,
) -> StoryMotion:
    """Animate the beats after the opening, all at once. Never raises.

    *pictures* maps a beat to its picture and *scenes* to the scene it was
    drawn from. The cost is checked against the price table before any
    request, as for the opening clip.
    """
    out = StoryMotion()

    def _skip(reason: str) -> StoryMotion:
        out.clips, out.reason = {}, reason
        logger.warning("Hook Short full motion: the opening clip alone (%s)", reason)
        return out

    try:
        yt = config.youtube
        beats = [b for b in sorted(pictures)
                 if b > 0 and Path(pictures[b]).exists()][:FULL_MOTION_CLIPS]
        if len(beats) < FULL_MOTION_MIN_CLIPS:
            return _skip(f"{len(beats)} pictures to animate")
        if (pipeline_budget_left_s is not None
                and float(pipeline_budget_left_s) < PIPELINE_BUDGET_FLOOR_S):
            return _skip("under the pipeline budget floor")
        from engine.grok_video import (IMAGE_INPUT_COST_USD, IMAGE_TO_VIDEO_MODELS,
                                       video_cost_per_second)
        from engine.grok_video_clips import generate_short_clips

        model = clip_model(config)
        if model not in IMAGE_TO_VIDEO_MODELS:
            return _skip(f"{model} does not animate a picture")
        seconds = max(3, min(int(getattr(yt, "hook_short_full_motion_seconds", 5) or 5), 8))
        ceiling = float(getattr(yt, "hook_short_full_motion_max_cost_usd", 0.60) or 0.60)
        projected = len(beats) * (
            video_cost_per_second(model, "720p") * seconds + IMAGE_INPUT_COST_USD)
        if projected > ceiling:
            return _skip(f"cost ceiling (${projected:.2f} projected > ${ceiling:.2f})")

        def _one(beat: int):
            return beat, generate_short_clips(
                work_dir=Path(work_dir) / f"hook_motion_b{beat}",
                episode_num=int(episode_num), contexts=[scenes.get(beat) or hook],
                hook=hook, show_config=config, count=1, seconds=seconds,
                resolution="720p", aspect="9:16",
                budget_s=float(getattr(
                    yt, "hook_short_full_motion_budget_seconds", 180.0) or 180.0),
                prompt_override=animate_prompt(
                    scenes.get(beat) or "", hook,
                    move=CAMERA_MOVES[beat % len(CAMERA_MOVES)]),
                model=model, image_path=Path(pictures[beat]))

        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=len(beats)) as pool:
            made = list(pool.map(_one, beats))
        for beat, clip_set in made:
            out.cost_usd += float(getattr(clip_set, "total_cost_usd", 0.0) or 0.0)
            paths = [Path(p) for p in getattr(clip_set, "paths", []) or []]
            paths = [p for p in paths if p.exists() and p.stat().st_size > 0]
            if paths:
                out.clips[beat] = (paths[0], float(seconds))
        out.cost_usd = round(out.cost_usd, 4)
        if len(out.clips) < FULL_MOTION_MIN_CLIPS:
            return _skip(f"{len(out.clips)} of {len(beats)} clips landed")
        logger.info("Hook Short full motion: %d more clips ($%.2f)",
                    len(out.clips), out.cost_usd)
        return out
    except Exception as exc:  # noqa: BLE001 — never block a publish
        return _skip(f"failed: {exc}")
