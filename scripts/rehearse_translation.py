#!/usr/bin/env python3
"""Rehearse a dub: translate one published episode and voice it, publishing nothing.

Dec 8 2026 (translated shows review,
``docs/reviews/translated_shows_review_2026_12_08.md``): ``run_show --rehearse``
lets an operator listen to a prompt change before the slate, but the dubs had
no equivalent. A change to ``engine/translate.py`` or
``shows/translation_overrides.yaml`` could only be heard once the sweep had
already uploaded it to the feeds and the dub channels.

This reads the episode's committed English ``_tts.txt``, runs the SAME
``translate_script`` / ``translate_metadata`` the sweep runs, and (unless
``--text-only``) voices it through the SAME ``render_mastered_track``. Every
file goes under ``--out`` (default ``rehearsal_dubs/``), outside ``digests/``.
It never touches R2, a feed, the summaries JSON, a YouTube channel or git.

    python scripts/rehearse_translation.py tesla --episode 689 --languages ru,fr

Dec 30 2026 (``docs/xai_spending.md``): ``--efforts low,default`` runs the same
episode once per reasoning effort, prints what each arm's calls were billed,
and ``--compare`` puts every arm beside the track that shipped (line for line
when the counts agree). ``--titles`` tries the English YouTube title call the
same way. ``default`` is the published request, each call at its own setting;
``none`` sends no effort at all (the model's own default).
"""
from __future__ import annotations

import argparse
import difflib
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from engine import multilingual, translate, tts  # noqa: E402
from engine.config import load_config  # noqa: E402
from engine.utils import strip_breath_tags, strip_speech_tags  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s",
                    stream=sys.stdout)
logger = logging.getLogger("rehearse_translation")


ARMS = ("default", "none", "low", "medium", "high")


def parse_arms(text: str) -> list:
    """``low,default`` -> the arms to run, in order, each once."""
    arms = []
    for raw in (text or "default").split(","):
        arm = raw.strip().lower()
        if arm and arm in ARMS and arm not in arms:
            arms.append(arm)
    return arms or ["default"]


def set_arm(arm: str) -> None:
    """Point the translation and title calls at one arm. ``default`` removes
    the setting, which leaves each call the effort the sweep sends it with."""
    from engine import youtube_titles
    for name in (translate.EFFORT_ENV, youtube_titles.EFFORT_ENV):
        if arm == "default":
            os.environ.pop(name, None)
        else:
            os.environ[name] = arm


def billed(metas: list) -> dict:
    """Calls, tokens and dollars of a list of call metas (``model`` + ``usage``)."""
    from engine.tracking import record_llm_usage_from_meta
    tracker = {"services": {"grok_api": {}}}
    calls = sum(1 for meta in metas if record_llm_usage_from_meta(tracker, "arm", meta))
    step = tracker["services"]["grok_api"].get("arm") or {}
    return {"calls": calls,
            "prompt_tokens": int(step.get("prompt_tokens", 0) or 0),
            "completion_tokens": int(step.get("completion_tokens", 0) or 0),
            "reasoning_tokens": int(step.get("reasoning_tokens", 0) or 0),
            "usd": round(float(step.get("estimated_cost_usd", 0.0) or 0.0), 4)}


def _lines(text: str) -> list:
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip()]


_NAME = re.compile(r"(?<![.!?…:»\"]\s)(?<!^)\b[A-ZА-ЯЁÀ-Ý][\w'’-]{2,}", re.MULTILINE)


def names_in(text: str) -> set:
    """Capitalised words that do not open a sentence, cut to five letters so
    a Russian case ending does not make two names of one."""
    return {m.group(0)[:5].lower() for ln in _lines(text) for m in _NAME.finditer(ln)}


def compare(shipped: str, tried: str) -> dict:
    """How a rehearsed track differs from the one that shipped, in numbers a
    reader can check: lines, length, shared wording and names only one has."""
    a, b = _lines(shipped), _lines(tried)
    words_a, words_b = " ".join(a).split(), " ".join(b).split()
    same = difflib.SequenceMatcher(None, words_a, words_b, autojunk=False).ratio()
    names_a, names_b = names_in(shipped), names_in(tried)
    return {"lines_shipped": len(a), "lines_tried": len(b),
            "chars_shipped": len(" ".join(a)), "chars_tried": len(" ".join(b)),
            "shared_wording": round(same, 3),
            "names_only_shipped": sorted(names_a - names_b),
            "names_only_tried": sorted(names_b - names_a)}


def side_by_side(shipped: str, tried: str, english: str) -> str:
    """Each line of the rehearsal under the shipped line and the English one,
    when all three have the same number of lines; else the two texts whole."""
    a, b, en = _lines(shipped), _lines(tried), _lines(english)
    if len(a) == len(b) == len(en):
        return "\n\n".join(f"EN  {e}\nWAS {x}\nNEW {y}" for e, x, y in zip(en, a, b))
    return "WAS (shipped)\n" + "\n".join(a) + "\n\nNEW (rehearsal)\n" + "\n".join(b)


def shipped_titles(output_dir: Path, episode: int, suffix: str = "") -> list:
    """The titles this episode's videos went out with (``youtube_videos*.json``)."""
    path = output_dir / f"youtube_videos{suffix}.json"
    try:
        videos = json.loads(path.read_text(encoding="utf-8")).get("videos") or []
    except (OSError, ValueError, AttributeError):
        return []
    return [f"{v.get('kind')}: {v.get('title')}" for v in videos
            if str(v.get("episode")) == str(episode)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("show", help="Show slug (e.g. tesla)")
    ap.add_argument("--episode", type=int, required=True)
    ap.add_argument("--languages", default="ru,fr")
    ap.add_argument("--out", default="rehearsal_dubs")
    ap.add_argument("--text-only", action="store_true",
                    help="Translate only; no TTS call")
    ap.add_argument("--efforts", default="default",
                    help="Reasoning efforts to try, comma list of: " + ", ".join(ARMS))
    ap.add_argument("--compare", action="store_true",
                    help="Print each arm beside the track that shipped")
    ap.add_argument("--titles", action="store_true",
                    help="Also try the English YouTube title call per arm")
    args = ap.parse_args()
    arms = parse_arms(args.efforts)

    config = load_config(f"shows/{args.show}.yaml")
    output_dir = PROJECT_ROOT / config.episode.output_dir
    tts_file = multilingual.find_tts_file(output_dir, args.episode)
    if not tts_file:
        logger.error("No _tts.txt for Ep%s in %s", args.episode, output_dir)
        return 1
    out = Path(args.out)
    if not out.is_absolute():
        out = PROJECT_ROOT / out
    if out.resolve().is_relative_to((PROJECT_ROOT / "digests").resolve()):
        logger.error("--out must be outside digests/ (nothing here is a record)")
        return 1
    out.mkdir(parents=True, exist_ok=True)

    english = strip_breath_tags(tts_file.read_text(encoding="utf-8")).strip()
    en_title = ""
    _wrapper, records = multilingual.load_summaries(PROJECT_ROOT / config.publishing.summaries_json)
    rec = next((r for r in records if r.get("episode_num") == args.episode), {}) or {}
    en_title = rec.get("episode_title", "") or ""
    en_desc = multilingual.english_hook(output_dir, args.episode) or en_title

    api_key = "" if args.text_only else multilingual.grok_api_key()
    voice_id = "" if args.text_only else multilingual.resolve_multilingual_voice(config)
    if not args.text_only and not voice_id:
        logger.error("No voice_id: set the show's tts.voice_id or GROK_CLONED_VOICE_ID")
        return 1
    max_chars = config.tts.max_chars or tts.GROK_MAX_CHARS_PER_REQUEST

    failed = 0
    report = []
    for arm in arms:
        set_arm(arm)
        translate.drain_usage()
        stem = f"rehearsal_{args.show}_ep{args.episode:03d}"
        if arms != ["default"]:
            stem += f"_{arm}"
        for lang in [c.strip() for c in args.languages.split(",") if c.strip()]:
            started = time.monotonic()
            try:
                translated = translate.translate_script(english, lang)
                script_cost = billed(translate.drain_usage())
                title, desc = translate.translate_metadata(en_title, en_desc, lang)
                excerpt = " ".join(_lines(strip_speech_tags(translated))[3:5])[:220]
                short_title = translate.headline_from_excerpt(excerpt, lang) if excerpt else ""
                title_cost = billed(translate.drain_usage())
            except translate.TranslationError as exc:
                logger.error("[%s %s] translation rejected: %s", arm, lang, exc)
                translate.drain_usage()
                failed += 1
                continue
            seconds = time.monotonic() - started
            clean = strip_speech_tags(translated).strip()
            (out / f"{stem}.{lang}.txt").write_text(
                f"TITLE: {title}\nDESCRIPTION: {desc}\nSHORT TITLE: {short_title}\n\n"
                + clean + "\n", encoding="utf-8")
            logger.info("[%s %s] %d lines (English %d) in %.0f s", arm, lang,
                        len(translated.splitlines()), len(english.splitlines()), seconds)
            row = {"arm": arm, "lang": lang, "seconds": round(seconds),
                   "script": script_cost, "titles": title_cost,
                   "title": title, "short_title": short_title}
            if args.compare:
                was_text = multilingual.track_script_text(output_dir, args.episode, lang)
                if was_text:
                    was = strip_speech_tags(was_text).strip()
                    row["compare"] = compare(was, clean)
                    (out / f"{stem}.{lang}.side_by_side.txt").write_text(
                        side_by_side(was, clean, strip_speech_tags(english)) + "\n",
                        encoding="utf-8")
                    row["shipped_titles"] = shipped_titles(output_dir, args.episode, f".{lang}")
            report.append(row)
            if args.text_only:
                continue
            mp3 = out / f"{stem}.{lang}.mp3"
            multilingual.render_mastered_track(translated, lang, voice_id, api_key, mp3, max_chars)
            logger.info("[%s %s] %s (%.0f s)", arm, lang, mp3.name,
                        multilingual.ffprobe_duration(str(mp3)) or 0.0)
        if args.titles:
            report.append(_title_arm(arm, args, config, output_dir, en_desc))
    set_arm("default")
    if arms != ["default"] or args.compare or args.titles:
        (out / f"rehearsal_{args.show}_ep{args.episode:03d}.report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        for row in report:
            logger.info("REPORT %s", json.dumps(row, ensure_ascii=False))
    return 1 if failed else 0


def _title_arm(arm: str, args, config, output_dir: Path, hook: str) -> dict:
    """The English YouTube title call for this episode, at this arm."""
    from engine.youtube_titles import generate_title_bundle
    digest = ""
    for p in sorted(output_dir.glob(f"*_Ep{args.episode:03d}_*.md")):
        digest = p.read_text(encoding="utf-8")
    usage: dict = {}
    started = time.monotonic()
    bundle = generate_title_bundle(
        hook=hook or "", digest_text=digest, show_name=config.name,
        episode_num=args.episode, keywords=list(getattr(config, "keywords", []) or []),
        n=3, perf_dir=output_dir, short_window_texts=[hook or ""],
        channel=getattr(config.youtube, "channel", "en") or "en", usage_out=usage)
    return {"arm": arm, "lang": "en-titles", "seconds": round(time.monotonic() - started),
            "titles": billed([usage] if usage else []),
            "bundle": bundle,
            "shipped_titles": shipped_titles(output_dir, args.episode)}


if __name__ == "__main__":
    raise SystemExit(main())
