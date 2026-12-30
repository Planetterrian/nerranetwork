"""What a dub channel's Short is shown with (Dec 28 2026).

The Russian and French Shorts reuse the English episode's upright pictures,
and the December review found two faults in how (docs/reviews/
video_pipeline_review_2026_12_28.md, finding 3):

* the gallery lists an episode's pictures newest first, so every dub Short
  opened on the LAST story's picture (fixed where they are read,
  ``engine.ru_dub.gallery_images_for_episode``);
* a dub channel's second and third Shorts tell other stories than the hook,
  and no picture of those stories had ever been drawn upright. The hook's
  pictures ran under them instead, on the network's most-watched Shorts.

Both publishers (``engine/ru_dub.py``, ``engine/lang_dub.py``) ask
:func:`short_visuals`. The hook Short is cut from the English hook Short's
own storyboard and clips, at no cost; every other Short gets a small
storyboard of its own story (``engine.short_storyboard.picture_window``,
about $0.08). ``youtube.shorts_storyboard`` and ``shorts_storyboard_dubs``
switch it; off, or on any failure, a Short renders as it did before.

An episode whose English Short bought no pictures (``youtube.
shorts_own_pictures: false``) has no upright ones to reuse: its dub Shorts are
shown in upright windows of the long video's first picture, which is the
hook's story (``engine.short_from_long``), and the hook Short in the older
pictures that the English one showed as well (``engine.short_library``).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent

#: The narration's language, as the picture editor is told it.
_LANGUAGE_NAMES = {"ru": "Russian", "fr": "French", "es": "Spanish",
                   "zh": "Chinese", "en": "English"}


@dataclass
class DubVisuals:
    """One dub Short's pictures."""

    #: Keyword arguments for ``engine.video.build_short_video``.
    render: Dict[str, object] = field(default_factory=dict)
    #: The picture its thumbnail is made from.
    thumbnail: Optional[Path] = None
    #: The hook-motion arm it ships (index row ``variant``).
    variant: str = ""
    #: ``"story"`` when every picture is of the Short's own story, ``"long"``
    #: when it is shown in the long video's picture of it.
    pictures: str = ""
    #: The real photographs among them, and the credits its description owes.
    photos: int = 0
    photo_credits: str = ""


@dataclass
class DubSpend:
    """What a dub publish spent on pictures; written once, at the end."""

    tracker: dict
    images: int = 0
    cost_usd: float = 0.0

    @classmethod
    def start(cls, config, episode_num: int) -> "DubSpend":
        from engine.tracking import create_tracker

        return cls(tracker=create_tracker(getattr(config, "name", ""), int(episode_num)))

    def text_cost(self) -> float:
        steps = (self.tracker.get("services") or {}).get("grok_api") or {}
        return sum(float(v.get("estimated_cost_usd") or 0.0)
                   for v in steps.values() if isinstance(v, dict))

    def take_translation_usage(self) -> None:
        """The dub's title and headline calls (``engine.translate``) at what
        xAI billed, into this publish's own record (Dec 30 2026: they were
        recorded nowhere). Never raises."""
        from engine.tracking import record_translation_usage

        record_translation_usage(self.tracker, "dub_titles")

    def save(self, output_dir: Path, date_str: str, episode_num: int) -> Optional[Path]:
        """Add the spend to the episode's dub credit file, the one its audio
        tracks are recorded in (``engine.multilingual._write_ml_usage``), as
        ``services.image_api``: the dashboard's cost rollup reads both. A
        dub that made no picture writes nothing. Never raises."""
        self.take_translation_usage()
        spent = round(self.cost_usd + self.text_cost(), 6)
        if spent <= 0:
            return None
        try:
            path = Path(output_dir) / (f"credit_usage_{str(date_str)[:10]}"
                                       f"_ep{int(episode_num):03d}_multilingual.json")
            data: dict = {}
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
            data.setdefault("date", str(date_str)[:10])
            data.setdefault("show", self.tracker.get("show") or "")
            data.setdefault("episode_number", int(episode_num))
            row = data.setdefault("services", {}).setdefault(
                "image_api", {"provider": "grok-imagine", "images_generated": 0,
                              "estimated_cost_usd": 0.0})
            row["images_generated"] = int(row.get("images_generated") or 0) + self.images
            row["estimated_cost_usd"] = round(
                float(row.get("estimated_cost_usd") or 0.0) + spent, 6)
            newly = float(self.tracker.get("newly_counted_usd") or 0.0)
            if newly > 0:
                data["newly_counted_usd"] = round(
                    float(data.get("newly_counted_usd") or 0.0) + newly, 6)
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                            encoding="utf-8")
            return path
        except Exception as exc:  # noqa: BLE001 — accounting never breaks a publish
            logger.warning("dub Shorts: picture spend not recorded: %s", exc)
            return None


def is_story_set(entries: Sequence[dict]) -> bool:
    """Whether the episode's upright pictures are its hook Short's own
    storyboard (:mod:`engine.short_storyboard`), not one per story of the
    day: every one of their prompts carries the storyboard's framing hint."""
    from engine.short_storyboard import COMPOSITION_HINT

    prompts = [str(e.get("prompt") or "") for e in entries or []]
    return bool(prompts) and all(COMPOSITION_HINT in p for p in prompts)


def episode_headlines(output_dir: Path, episode_num: int) -> List[str]:
    """The episode's story headlines, from its committed digest (English):
    they help the picture editor name things in a translated narration."""
    try:
        from engine.grok_imagine import extract_story_headlines

        name = re.compile(rf"_Ep0*{int(episode_num)}_\d{{8}}\.md$")
        paths = sorted(p for p in Path(output_dir).glob(f"*_Ep*{int(episode_num)}_*.md")
                       if name.search(p.name))
        return (extract_story_headlines(paths[-1].read_text(encoding="utf-8"),
                                        max_count=12) if paths else [])
    except Exception as exc:  # noqa: BLE001 — context, never a gate
        logger.debug("dub Shorts: no headlines (%s)", exc)
        return []


def short_visuals(
    config,
    episode_num: int,
    *,
    short_idx: int,
    window_label: str,
    lang: str,
    words: Sequence[dict],
    start_s: float,
    duration_s: float,
    scenes: Sequence[Path],
    entries: Sequence[dict],
    work_dir: Path,
    cover: Path,
    headline: str = "",
    headlines: Sequence[str] = (),
    end_card_s: float = 3.0,
    spend: Optional[DubSpend] = None,
    wide: Sequence[Path] = (),
) -> DubVisuals:
    """The pictures of one dub Short. Never raises.

    *scenes* are the episode's downloaded upright pictures in story order and
    *entries* their gallery rows; *words* and *start_s* are on the Short's own
    source track. *headline* is the Short's story, in its language. *wide* are
    the long video's pictures, for an episode that has no upright ones.
    """
    from engine import short_from_long, short_library
    from engine import short_storyboard as boards
    from engine.hook_motion_share import dub_short_kwargs, later_clips, photos_for_dub
    from engine.real_photos import ShortPhotos

    scenes = [Path(p) for p in scenes or []]
    windows = ([] if scenes or not short_from_long.enabled(config) else
               short_from_long.cut_windows(short_from_long.own_story(wide),
                                           Path(work_dir) / "short_windows"))
    if windows:
        scenes = [w.path for w in windows]
    out = DubVisuals(
        render={"scene_paths": scenes if len(scenes) >= 2 else None},
        thumbnail=scenes[short_idx % len(scenes)] if scenes else None)
    motion, out.variant = dub_short_kwargs(
        config, episode_num, short_idx, window_label, work_dir)
    try:
        yt = config.youtube
        if not (boards.enabled(config) and getattr(yt, "shorts_storyboard_dubs", True)):
            out.render.update(motion)
            return out
        if short_idx == 0 and window_label == "hook_open":
            # The English hook Short's pictures, in its order, cut to these
            # words. Its clips belong to their pictures one for one, so they
            # are used only when no picture is missing.
            whole = is_story_set(entries) and len(scenes) == len(entries)
            clips: dict = {}
            if (whole or windows) and motion.get("clip_paths"):
                clips = {0: (motion["clip_paths"][0], float(motion["clip_seconds"]))}
                if whole:
                    clips.update(later_clips(config, episode_num, work_dir,
                                             pictures=len(scenes)))
            photos = ShortPhotos(config, lang=lang, episode_num=episode_num,
                                 folder=work_dir, taken=clips,
                                 chosen=photos_for_dub(config, episode_num) or {})
            plan = dict(end_card_s=end_card_s, clips=clips, photos=photos)
            older = short_library.for_dub(config, episode_num,
                                          folder=Path(work_dir) / "short_library")
            shots = (short_from_long.shots_for(windows, words, start_s, duration_s,
                                               older=older, **plan)
                     if windows else
                     boards.shots_for(scenes, words, start_s, duration_s, **plan)
                     if whole else [])
            if not shots:
                out.render.update(motion)
                return out
            if len(clips) > 1:
                from engine.hook_short_motion import VARIANT_FULL_MOTION
                out.variant = VARIANT_FULL_MOTION
            out.render["shots"] = shots
            out.thumbnail, out.pictures = scenes[0], "long" if windows else "story"
            out.photos, out.photo_credits = len(photos.on), photos.shown.description(lang)
            return out
        made = boards.picture_window(
            config, words=words, start_s=start_s, duration_s=duration_s,
            work_dir=work_dir, episode_num=episode_num, cover=cover,
            label=f"{lang}_short{short_idx + 1}", hook=headline, headlines=headlines,
            language=_LANGUAGE_NAMES.get(lang, "English"), end_card_s=end_card_s,
            tracker=spend.tracker if spend is not None else None)
        if made is not None and spend is not None:
            spend.images += len(made.pictures)
            spend.cost_usd += made.cost_usd
        if made is None:
            return out
        # Its narration is not English; the scenes written from it are.
        texts = [boards.scene_of(made.board, p) for p in made.pictures]
        photos = ShortPhotos(config, lang=lang, episode_num=episode_num,
                             folder=work_dir, headline=" ".join(texts), texts=texts)
        shots = boards.shots_for(
            made.pictures, words, start_s, duration_s, end_card_s=end_card_s,
            beats=made.board.beats, photos=photos)
        if shots:
            out.render.update(scene_paths=made.pictures, shots=shots)
            out.thumbnail, out.pictures = made.pictures[0], "story"
            out.photos, out.photo_credits = len(photos.on), photos.shown.description(lang)
        return out
    except Exception as exc:  # noqa: BLE001 — the Short renders as before
        logger.warning("dub Short %d keeps the episode's pictures: %s",
                       short_idx + 1, exc)
        out.render = {"scene_paths": scenes if len(scenes) >= 2 else None, **motion}
        out.pictures = ""
        return out
