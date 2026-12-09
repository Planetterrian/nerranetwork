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
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from engine import multilingual, translate, tts  # noqa: E402
from engine.config import load_config  # noqa: E402
from engine.utils import strip_breath_tags, strip_speech_tags  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s",
                    stream=sys.stdout)
logger = logging.getLogger("rehearse_translation")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("show", help="Show slug (e.g. tesla)")
    ap.add_argument("--episode", type=int, required=True)
    ap.add_argument("--languages", default="ru,fr")
    ap.add_argument("--out", default="rehearsal_dubs")
    ap.add_argument("--text-only", action="store_true",
                    help="Translate only; no TTS call")
    args = ap.parse_args()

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

    stem = f"rehearsal_{args.show}_ep{args.episode:03d}"
    failed = 0
    for lang in [c.strip() for c in args.languages.split(",") if c.strip()]:
        try:
            translated = translate.translate_script(english, lang)
            title, desc = translate.translate_metadata(en_title, en_desc, lang)
        except translate.TranslationError as exc:
            logger.error("[%s] translation rejected: %s", lang, exc)
            failed += 1
            continue
        (out / f"{stem}.{lang}.txt").write_text(
            f"TITLE: {title}\nDESCRIPTION: {desc}\n\n"
            + strip_speech_tags(translated).strip() + "\n", encoding="utf-8")
        logger.info("[%s] %d lines (English %d)", lang,
                    len(translated.splitlines()), len(english.splitlines()))
        if args.text_only:
            continue
        mp3 = out / f"{stem}.{lang}.mp3"
        multilingual.render_mastered_track(translated, lang, voice_id, api_key, mp3, max_chars)
        logger.info("[%s] %s (%.0f s)", lang, mp3.name,
                    multilingual.ffprobe_duration(str(mp3)) or 0.0)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
