"""A motion opening on the EN long-form (Dec 1 2026, held for the Dec 15 readout).

WHY: the hook Short's opening clip doubled its day-3 views
(``hook-short-motion-ab-2026-10-18``, HIT 2.1x), and the Nov 29 builds moved
that clip to image-to-video, so it animates the episode's own picture
instead of inventing a second one. The long-form still opens on a Ken Burns
still, and its retention curve loses 15% of the audience in the first ten
seconds (0.85 at 10 s, Nov 24 review). Proposal 6 of
``docs/reviews/video_review_2026_11_29.md``: animate the long-form's own
first scene for its first few seconds and read the curve.

The clip is drawn OVER the slideshow for its first seconds
(``engine.video`` ``opening_clip``), fading into the same still it was made
from, so the scene schedule, the chapter cuts, the cards and the single-pass
render are all unchanged. Nothing here touches audio.

The arm is a hash of show and episode with its own salt. Never episode
parity: the map A/B (``long_form_skip_map: ab``) owns odd and even, and on a
daily show parity and date move together. A hash crosses both map arms about
evenly, so the readout is a 2x2 (``scripts/build_youtube_growth.py``).

Everything is best-effort and never raises: a shortfall ships the still and
records ``long_motion_stills`` with the reason, never the control label.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

MODES = ("off", "ab", "on")
VARIANT_MOTION = "long_motion_open"
VARIANT_CONTROL = "long_motion_control"
VARIANT_STILLS = "long_motion_stills"
VARIANTS = (VARIANT_MOTION, VARIANT_CONTROL, VARIANT_STILLS)

#: The render, upload and commit follow the clip; never start it with less.
PIPELINE_BUDGET_FLOOR_S = 900.0
#: The clip fades into the still it animates over this many seconds.
FADE_S = 0.6

#: Dec 28 2026: never a real person's likeness, as in every still
#: (engine.grok_imagine.NO_REAL_PEOPLE_HINT).
_SUFFIX = ", no text, no captions, no logos, no real or recognisable person"


@dataclass
class LongFormMotion:
    clip_path: Optional[Path] = None
    variant: str = ""
    reason: str = ""
    cost_usd: float = 0.0
    seconds: float = 0.0
    model: str = ""

    def as_metric(self) -> dict:
        if not self.variant:
            return {}
        out = {
            "long_form_motion": self.variant,
            "long_form_motion_cost_usd": round(float(self.cost_usd), 4),
        }
        if self.reason:
            out["long_form_motion_reason"] = self.reason
        if self.model and self.variant == VARIANT_MOTION:
            out["long_form_motion_model"] = self.model
        return out


def mode(config) -> str:
    yt = getattr(config, "youtube", None)
    value = str(getattr(yt, "long_form_motion_open", "off") or "off").strip().lower()
    return value if value in MODES else "off"


def arm_for(slug: str, episode: int) -> bool:
    """True when this episode is in the motion arm of the A/B (half and half)."""
    digest = hashlib.sha256(
        f"long-form-motion:{slug}:{int(episode)}".encode()).digest()
    return digest[-1] % 2 == 0


def wants_clip(config, episode: int) -> Optional[bool]:
    """None when the experiment is off; else whether this episode gets a clip."""
    m = mode(config)
    if m == "off":
        return None
    if m == "on":
        return True
    return arm_for(getattr(config, "slug", "") or "", episode)


def animate_prompt(scene_brief: str, hook: str) -> str:
    """Motion for the long-form's first scene. A described shape, no quotable line."""
    subject = " ".join(str(scene_brief or hook or "").split()).rstrip(".")
    lead = f"Bring this picture to life: {subject}. " if subject else (
        "Bring this picture to life. ")
    return (lead + "Slow, steady cinematic camera push-in with natural motion "
            "inside the scene; keep the composition, colours and lighting of "
            "the picture" + _SUFFIX)


def plan(config, *, work_dir: Path, episode_num: int, source_image: Optional[Path],
         scene_brief: str = "", hook: str = "", spent_usd: float = 0.0,
         pipeline_budget_left_s: Optional[float] = None) -> LongFormMotion:
    """Try for the long-form's opening clip. Never raises."""
    out = LongFormMotion()
    want = wants_clip(config, episode_num)
    if want is None:
        return out
    if not want:
        out.variant = VARIANT_CONTROL
        out.reason = "control arm"
        return out

    def _stills(reason: str) -> LongFormMotion:
        out.clip_path = None
        out.variant = VARIANT_STILLS
        out.reason = reason
        logger.warning("Long-form motion: still opening (%s)", reason)
        return out

    yt = config.youtube
    try:
        seconds = max(3, min(int(getattr(yt, "long_form_motion_seconds", 6) or 6), 8))
        model = str(getattr(yt, "long_form_motion_model", "") or
                    "grok-imagine-video-1.5-lite").strip()
        resolution = str(getattr(yt, "long_form_motion_resolution", "720p") or "720p")
        max_cost = float(getattr(yt, "long_form_motion_max_cost_usd", 0.30) or 0.30)
        budget = float(getattr(yt, "long_form_motion_budget_seconds", 180.0) or 180.0)
    except (TypeError, ValueError) as exc:
        return _stills(f"malformed long_form_motion config: {exc}")
    out.model = model
    if source_image is None or not Path(source_image).exists():
        return _stills("no first scene to animate")
    if (pipeline_budget_left_s is not None
            and float(pipeline_budget_left_s) < PIPELINE_BUDGET_FLOOR_S):
        return _stills(f"pipeline budget {float(pipeline_budget_left_s):.0f}s "
                       f"under the {PIPELINE_BUDGET_FLOOR_S:.0f}s floor")
    try:
        from engine.grok_video import (
            IMAGE_INPUT_COST_USD,
            IMAGE_TO_VIDEO_MODELS,
            video_cost_per_second,
        )
        if model not in IMAGE_TO_VIDEO_MODELS:
            return _stills(f"{model} cannot animate a picture")
        projected = video_cost_per_second(model, resolution) * seconds + IMAGE_INPUT_COST_USD
    except Exception as exc:  # noqa: BLE001
        return _stills(f"price table unavailable: {exc}")
    if float(spent_usd) + projected > max_cost:
        return _stills(f"cost ceiling (${float(spent_usd):.2f} spent + "
                       f"${projected:.2f} projected > ${max_cost:.2f})")
    try:
        from engine.grok_video_clips import generate_short_clips

        clips = generate_short_clips(
            work_dir=Path(work_dir) / "long_motion",
            episode_num=int(episode_num), contexts=[scene_brief or hook],
            hook=hook, show_config=config, count=1, seconds=seconds,
            resolution=resolution, aspect="16:9", budget_s=budget,
            prompt_override=animate_prompt(scene_brief, hook),
            model=model, image_path=Path(source_image),
        )
    except Exception as exc:  # noqa: BLE001 — never block a publish
        return _stills(f"clip generation raised: {exc}")
    out.cost_usd = float(getattr(clips, "total_cost_usd", 0.0) or 0.0)
    paths = [Path(p) for p in getattr(clips, "paths", []) or []
             if Path(p).exists() and Path(p).stat().st_size > 0]
    if not paths:
        failures = list(getattr(clips, "failures", []) or [])
        return _stills(failures[0] if failures else "no clip landed in budget")
    out.clip_path = paths[0]
    out.seconds = float(seconds)
    try:
        from engine.audio import get_audio_duration

        real = float(get_audio_duration(str(paths[0])) or 0.0)
        if real > 1.0:
            out.seconds = min(real, float(seconds) + 1.0)
    except Exception:  # noqa: BLE001 — the nominal length stands
        pass
    out.variant = VARIANT_MOTION
    logger.info("Long-form motion: opening on a %.1fs clip ($%.2f)",
                out.seconds, out.cost_usd)
    return out


def first_scene(visual_plan: Optional[dict], fallback_scenes=()) -> Optional[Path]:
    """The picture the long-form opens on (the schedule's first, else the list's)."""
    plan_ = visual_plan or {}
    sched = plan_.get("scene_schedule") or []
    if sched:
        return Path(sched[0][0])
    for p in list(plan_.get("scene_paths") or []) + list(fallback_scenes or []):
        return Path(p)
    return None
