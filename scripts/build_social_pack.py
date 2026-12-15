#!/usr/bin/env python3
"""Write the day's drafted social posts (Dec 15 2026, ``engine.social_pack``).

Reads the committed ``api/personal_front.json`` (each show's newest stories)
and ``api/funnel.json`` (audience by show) and writes:

* ``api/social_pack.json`` — the day's slate: up to eight stories, a posting
  time each (Eastern), and one post per platform (Bluesky, Threads, Mastodon,
  LinkedIn) with its tagged link, picture and alt text;
* ``api/social_pack.csv`` — the same posts one per row, for a scheduler's
  bulk upload.

No model call and no network. Drafts only: nothing here posts anything
(``scripts/post_bluesky.py`` is the one poster, and it ships off).

Usage::

    python scripts/build_social_pack.py                    # today (Eastern)
    python scripts/build_social_pack.py --date 2026-12-14  # another day
    python scripts/build_social_pack.py --stdout           # print, write nothing
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import social_pack  # noqa: E402

logger = logging.getLogger("build_social_pack")

PACK_JSON = ROOT / "api" / "social_pack.json"
PACK_CSV = ROOT / "api" / "social_pack.csv"


def to_csv(pack: dict) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=social_pack.CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in social_pack.pack_rows(pack):
        writer.writerow(row)
    return buf.getvalue()


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date", help="YYYY-MM-DD (default: today, Eastern)")
    ap.add_argument("--stdout", action="store_true", help="print the pack, write nothing")
    args = ap.parse_args(argv)

    day = dt.date.fromisoformat(args.date) if args.date else social_pack.eastern_today()
    pack = social_pack.build_pack(day, root=ROOT)
    if args.stdout:
        for item in pack["items"]:
            print(f"== {item['slot_et']} ET  {item['show']} ep{item['episode']}  ask={item['ask'] or '-'}")
            for platform, post in item["posts"].items():
                print(f"-- {platform} ({post['chars']})\n{post['text']}\n")
        return 0
    if not pack["items"]:
        # An empty day (no English episode yet) keeps yesterday's file: the
        # drafts a person may be working from are not wiped by an early run.
        logger.warning("no eligible story for %s; %s left as it is", day, PACK_JSON.name)
        return 0
    PACK_JSON.write_text(json.dumps(pack, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    PACK_CSV.write_text(to_csv(pack), encoding="utf-8")
    posts = sum(len(i["posts"]) for i in pack["items"])
    logger.info("wrote %d stories, %d posts for %s", len(pack["items"]), posts, day)
    return 0


if __name__ == "__main__":
    sys.exit(main())
