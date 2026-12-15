#!/usr/bin/env python3
"""Post the day's due Bluesky drafts (Dec 15 2026, ``engine.social_pack``).

Reads ``api/social_pack.json`` (``scripts/build_social_pack.py``) and posts,
for each story whose Eastern slot has come, its Bluesky draft: the text, a
link facet for every short address it shows, a tag facet for every hashtag,
and a link card to the episode page with the episode's picture.

DRY RUN BY DEFAULT: prints what is due and sends nothing. It posts only with
``--post`` AND all of: ``bluesky.post: true`` in ``shows/contracts/social.yaml``,
``BLUESKY_HANDLE`` and ``BLUESKY_APP_PASSWORD`` set. Rails, in firing order:

  1. A pack for another day posts nothing (stale drafts are not news).
  2. A slot not yet due, or more than ``max_late_hours`` past, is skipped.
  3. Already posted (``api/social_posted.json``) is refused, so a retried
     or overlapping run never posts twice.
  4. At most ``max_per_run`` posts a run, newest due slot first.

A failure is logged and the run exits 0: a social post never fails a job.

Usage::

    python scripts/post_bluesky.py            # dry run: what is due now
    python scripts/post_bluesky.py --all      # dry run: every draft today
    python scripts/post_bluesky.py --post     # post (see above)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import social_pack  # noqa: E402

logger = logging.getLogger("post_bluesky")

PACK_JSON = ROOT / "api" / "social_pack.json"
LEDGER = ROOT / "api" / "social_posted.json"
CONFIG = ROOT / "shows" / "contracts" / "social.yaml"
PDS = os.getenv("BLUESKY_PDS", "https://bsky.social").rstrip("/")
#: Bluesky's blob limit for a link-card thumbnail.
THUMB_MAX_BYTES = 1_000_000
LEDGER_KEEP_DAYS = 14


def load_config(path: Path = CONFIG) -> Dict[str, Any]:
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("social.yaml unreadable, posting stays off: %s", exc)
        return {"post": False}
    cfg = dict(data.get("bluesky") or {})
    cfg["post"] = cfg.get("post") is True
    cfg["max_per_run"] = max(0, int(cfg.get("max_per_run") or 1))
    cfg["max_late_hours"] = float(cfg.get("max_late_hours") or 3)
    return cfg


def load_ledger(path: Path = LEDGER) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def prune_ledger(ledger: Dict[str, Any], today: dt.date) -> Dict[str, Any]:
    keep = {}
    for key, row in ledger.items():
        try:
            day = dt.date.fromisoformat(key[:10])
        except ValueError:
            continue
        if (today - day).days <= LEDGER_KEEP_DAYS:
            keep[key] = row
    return keep


def ledger_key(item_id: str, platform: str = social_pack.BLUESKY) -> str:
    return f"{item_id}:{platform}"


def due_items(pack: Dict[str, Any], now: dt.datetime, *, ledger: Dict[str, Any],
              max_late_hours: float, today: Optional[dt.date] = None) -> List[Dict[str, Any]]:
    """Items whose slot has come, not too late, not posted, newest first."""
    today = today or social_pack.eastern_today(now)
    if pack.get("day") != today.isoformat():
        return []
    out = []
    for item in pack.get("items") or ():
        if social_pack.BLUESKY not in (item.get("posts") or {}):
            continue
        if ledger_key(item["id"]) in ledger:
            continue
        try:
            at = dt.datetime.strptime(item["slot_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=dt.timezone.utc)
        except (KeyError, ValueError):
            continue
        if at > now or (now - at).total_seconds() > max_late_hours * 3600:
            continue
        out.append(item)
    out.sort(key=lambda i: i["slot_utc"], reverse=True)
    return out


def facets(text: str, post: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Link facets for the short addresses and tag facets for the hashtags,
    with UTF-8 byte offsets as the protocol requires."""
    raw = text.encode("utf-8")
    out: List[Dict[str, Any]] = []
    taken: List[tuple] = []

    def _span(needle: str, start_at: int = 0):
        b = needle.encode("utf-8")
        i = raw.find(b, start_at)
        return (i, i + len(b)) if i >= 0 else None

    for link in post.get("facet_links") or ():
        span = _span(link["text"])
        if span:
            taken.append(span)
            out.append({"index": {"byteStart": span[0], "byteEnd": span[1]},
                        "features": [{"$type": "app.bsky.richtext.facet#link",
                                      "uri": link["uri"]}]})
    for m in re.finditer(r"(?<![\w#])#([A-Za-z][A-Za-z0-9_]*)", text):
        start = len(text[:m.start()].encode("utf-8"))
        end = start + len(m.group(0).encode("utf-8"))
        if any(a <= start < b for a, b in taken):
            continue
        out.append({"index": {"byteStart": start, "byteEnd": end},
                    "features": [{"$type": "app.bsky.richtext.facet#tag",
                                  "tag": m.group(1)}]})
    return out


def record(post: Dict[str, Any], now: dt.datetime, thumb: Optional[dict] = None) -> Dict[str, Any]:
    text = post["text"]
    external = {
        "uri": post["link"],
        "title": post.get("link_title") or "",
        "description": post.get("link_description") or "",
    }
    if thumb:
        external["thumb"] = thumb
    return {
        "$type": "app.bsky.feed.post",
        "text": text,
        "createdAt": now.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "langs": ["en"],
        "facets": facets(text, post),
        "embed": {"$type": "app.bsky.embed.external", "external": external},
    }


class Client:
    """The three XRPC calls this needs, over plain HTTPS."""

    def __init__(self, handle: str, password: str):
        import requests

        self.http = requests.Session()
        r = self.http.post(f"{PDS}/xrpc/com.atproto.server.createSession",
                           json={"identifier": handle, "password": password}, timeout=30)
        r.raise_for_status()
        body = r.json()
        self.did = body["did"]
        self.http.headers["Authorization"] = f"Bearer {body['accessJwt']}"

    def thumb(self, url: str) -> Optional[dict]:
        if not url:
            return None
        try:
            import requests

            img = requests.get(url, timeout=30)  # the gallery is public: no token
            img.raise_for_status()
            data = img.content
            if not data or len(data) > THUMB_MAX_BYTES:
                return None
            ctype = img.headers.get("content-type", "image/jpeg").split(";")[0]
            r = self.http.post(f"{PDS}/xrpc/com.atproto.repo.uploadBlob", data=data,
                               headers={"Content-Type": ctype}, timeout=60)
            r.raise_for_status()
            return r.json().get("blob")
        except Exception as exc:  # noqa: BLE001 — a card without a picture still posts
            logger.warning("thumbnail skipped: %s", exc)
            return None

    def create(self, rec: Dict[str, Any]) -> str:
        r = self.http.post(f"{PDS}/xrpc/com.atproto.repo.createRecord",
                           json={"repo": self.did, "collection": "app.bsky.feed.post",
                                 "record": rec}, timeout=30)
        r.raise_for_status()
        return r.json().get("uri", "")


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--post", action="store_true", help="post for real (see the rails)")
    ap.add_argument("--all", action="store_true", help="dry run: list every draft, due or not")
    args = ap.parse_args(argv)

    now = dt.datetime.now(dt.timezone.utc)
    cfg = load_config()
    try:
        pack = json.loads(PACK_JSON.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("no social pack: %s", exc)
        return 0
    ledger = load_ledger()

    if args.all:
        items = [i for i in pack.get("items") or () if social_pack.BLUESKY in i.get("posts", {})]
    else:
        items = due_items(pack, now, ledger=ledger, max_late_hours=cfg["max_late_hours"])
    if not items:
        logger.info("nothing due for Bluesky (%s pack, %s)", pack.get("day"), now.isoformat())
        return 0

    handle = os.getenv("BLUESKY_HANDLE", "").strip()
    password = os.getenv("BLUESKY_APP_PASSWORD", "").strip()
    live = args.post and cfg["post"] and handle and password and not args.all
    if args.post and not live:
        logger.warning("posting refused: switch %s, handle %s, password %s",
                       "on" if cfg["post"] else "OFF", "set" if handle else "MISSING",
                       "set" if password else "MISSING")
    if not live:
        for item in items:
            post = item["posts"][social_pack.BLUESKY]
            print(f"[dry run] {item['slot_et']} ET {item['id']}\n{post['text']}\n-> {post['link']}\n")
        return 0

    try:
        client = Client(handle, password)
    except Exception as exc:  # noqa: BLE001
        logger.error("Bluesky sign-in failed, nothing posted: %s", exc)
        return 0
    posted = 0
    for item in items[: cfg["max_per_run"]]:
        post = item["posts"][social_pack.BLUESKY]
        try:
            uri = client.create(record(post, now, client.thumb(post.get("image_url", ""))))
        except Exception as exc:  # noqa: BLE001
            logger.error("Bluesky post %s failed: %s", item["id"], exc)
            continue
        ledger[ledger_key(item["id"])] = {"at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "uri": uri}
        posted += 1
        logger.info("posted %s -> %s", item["id"], uri)
    if posted:
        ledger = prune_ledger(ledger, social_pack.eastern_today(now))
        LEDGER.write_text(json.dumps(ledger, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
