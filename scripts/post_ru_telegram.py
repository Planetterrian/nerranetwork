#!/usr/bin/env python3
"""Compose (and, only when asked, post) the day's Russian Telegram post.

Dec 8 2026, ``engine.ru_audience``. The post is built entirely from what the
pipeline already commits: each @NerraRU show's Russian description and audio
(``translations.ru`` in its summaries file) and the day's first RU Short
(``youtube_videos.ru.json``). No model call, no new data source.

DRY RUN BY DEFAULT: it prints the post and sends nothing. It sends only with
``--send`` AND all of: the Telegram switch on (``TELEGRAM_RU_CHANNEL``),
``TELEGRAM_BOT_TOKEN`` and ``TELEGRAM_RU_CHAT`` set. Rails, in firing order:

  1. No Russian episode for the date -> nothing composed, nothing sent (an
     empty post spends the attention the channel has).
  2. Already posted for the date (``digests/_ru_telegram_posted.json``) ->
     refused, so a retried run cannot post twice.

No workflow runs this yet: the channel does not exist. The operator steps
are in ``docs/ru_audience.md``.

Usage::

    python scripts/post_ru_telegram.py                    # today, dry run
    python scripts/post_ru_telegram.py --date 2026-12-07  # a past day, dry run
    python scripts/post_ru_telegram.py --send             # post (see above)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import sys
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import ru_audience  # noqa: E402

logger = logging.getLogger("post_ru_telegram")

#: The shows @NerraRU publishes, with their summaries file and output dir.
SHOWS = {
    "fascinating_frontiers": ("digests/fascinating_frontiers/summaries_space.json",
                              "digests/fascinating_frontiers"),
    "spacex": ("digests/spacex/summaries_spacex.json", "digests/spacex"),
    "tesla": ("digests/tesla_shorts_time/summaries_tesla.json",
              "digests/tesla_shorts_time"),
}

MARKER = ROOT / "digests" / "_ru_telegram_posted.json"


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _first_short(out_dir: Path, slug: str, episode) -> str:
    payload = _load(out_dir / "youtube_videos.ru.json") or {}
    for v in payload.get("videos") or []:
        if (v.get("show_slug") == slug and v.get("episode") == episode
                and v.get("kind") == "short" and v.get("watch_url")):
            return v["watch_url"]
    return ""


def items_for(date: str, root: Path = ROOT) -> List[dict]:
    """The day's Russian episodes, in the order of :data:`SHOWS`."""
    items = []
    for slug, (summaries, out_dir) in SHOWS.items():
        payload = _load(root / summaries) or {}
        for rec in payload.get("summaries") or []:
            if rec.get("date") != date:
                continue
            ru = (rec.get("translations") or {}).get("ru") or {}
            items.append({
                "slug": slug,
                "description": ru.get("description") or "",
                "audio_url": ru.get("audio_url") or "",
                "watch_url": _first_short(root / out_dir, slug,
                                          rec.get("episode_num")),
            })
            break
    return items


def _already_posted(date: str) -> bool:
    return date in ((_load(MARKER) or {}).get("dates") or [])


def _record(date: str) -> None:
    data = _load(MARKER) or {}
    dates = sorted(set((data.get("dates") or []) + [date]))[-60:]
    MARKER.write_text(json.dumps({"dates": dates}, indent=2) + "\n", encoding="utf-8")


def _send(text: str, token: str, chat: str) -> None:
    import requests

    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      json={"chat_id": chat, "text": text,
                            "disable_web_page_preview": False},
                      timeout=30)
    r.raise_for_status()


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="%(message)s")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--date", default=dt.datetime.now(dt.timezone.utc).date().isoformat())
    ap.add_argument("--send", action="store_true")
    args = ap.parse_args(argv)

    text = ru_audience.compose_daily_post(items_for(args.date))
    if not text:
        logger.info("No Russian episode on %s: nothing to post.", args.date)
        return 0
    print(text)
    if not args.send:
        logger.info("\n(dry run: nothing sent)")
        return 0
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_RU_CHAT", "").strip()
    if not (ru_audience.telegram_on() and token and chat):
        logger.info("Telegram switch off or TELEGRAM_BOT_TOKEN/TELEGRAM_RU_CHAT "
                    "unset: nothing sent.")
        return 0
    if _already_posted(args.date):
        logger.info("Already posted for %s: refused.", args.date)
        return 0
    _send(text, token, chat)
    _record(args.date)
    logger.info("Posted for %s.", args.date)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
