#!/usr/bin/env python3
"""The nightly X read (Dec 1 2026) -> ``api/x_posts.json``. Dormant by default.

Proposal 5 of ``docs/reviews/video_review_2026_11_29.md``: X is the one
surface the network posts to every day and never measures. The clip without
YouTube asks shipped Nov 8 (``x-clip-without-youtube-asks-2026-11-08``) and
could not be read. This reads each post's own numbers back: impressions,
likes, reposts, replies, quotes, bookmarks, link clicks, profile clicks and
the clip's video views.

**It reads nothing unless the repo variable ``X_METRICS_READ`` is ``1``.**
Reading post metrics uses the X API's paid read; turning it on is Patrick's
call. The cost is bounded on purpose: a post is read at three fixed ages
only (:data:`READ_AGES`, days after it went out), ids are batched 100 to a
request, and a night never reads more than :data:`MAX_READS` posts. At the
Nov 18 - Dec 1 rate (185 posts in 14 days on both accounts) that is about 40
post reads a night in a handful of requests.

The posts come from the queue that posted them (Supabase ``x_post_queue``
and ``x_post_replies``, status ``posted``), never from a timeline crawl.

Honesty rules, as everywhere: a number that was not read is absent, never 0;
a summary median is printed only over :data:`MIN_N` posts; a failed read
never overwrites a good file; a post's numbers are kept per age, first read
wins, so a change is judged at a fixed age.

    python scripts/fetch_x_metrics.py            # reads when X_METRICS_READ=1
    python scripts/fetch_x_metrics.py --dry-run  # lists what it would read
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import logging
import os
import re
import statistics
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_PATH = ROOT / "api" / "x_posts.json"
logger = logging.getLogger("fetch_x_metrics")

#: Days after posting at which a post is read. 28 stays inside the 30 days
#: in which X returns a post's non-public metrics (link and profile clicks).
READ_AGES = (1, 7, 28)
#: A read at age N is accepted up to this many days late (a missed night).
AGE_SLACK_DAYS = 2
MAX_READS = 150
BATCH = 100
MIN_N = 5
#: The age the summary reads (every post compared at one age).
SUMMARY_AGE = 7
KEEP_DAYS = 45

_STATUS_RE = re.compile(r"/status/(\d+)")


def enabled() -> bool:
    return os.getenv("X_METRICS_READ", "").strip() == "1"


def status_id(url: str) -> str:
    m = _STATUS_RE.search(str(url or ""))
    return m.group(1) if m else ""


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("posts"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"schema_version": 1, "posts": {}}


def _parse(ts: str) -> Optional[_dt.datetime]:
    try:
        t = _dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def due_age(posted_at: _dt.datetime, now: _dt.datetime, done: Iterable[str]) -> Optional[int]:
    """The READ_AGES entry this post is due for tonight, or None."""
    age = (now - posted_at).total_seconds() / 86400.0
    for a in READ_AGES:
        if str(a) in done:
            continue
        if a <= age <= a + AGE_SLACK_DAYS:
            return a
    return None


def queued_posts(now: _dt.datetime) -> List[dict]:
    """Posted rows from the two queue tables (``[]`` when unconfigured)."""
    try:
        from engine import x_queue
    except Exception as exc:  # noqa: BLE001
        logger.warning("x_queue unavailable: %s", exc)
        return []
    if not os.getenv("X_QUEUE_SUPABASE_URL") or not os.getenv("X_QUEUE_SUPABASE_KEY"):
        logger.info("X queue not configured; nothing to read")
        return []
    since = (now - _dt.timedelta(days=max(READ_AGES) + AGE_SLACK_DAYS + 1)).isoformat()
    out = []
    for table, kind in ((x_queue.TABLE, "post"), (x_queue.REPLY_TABLE, "reply")):
        cols = "show_slug,episode_num,env_prefix,tweet_url,posted_at"
        if kind == "post":
            cols += ",media_kind"
        try:
            rows = x_queue._rest("GET", table, params={
                "select": cols, "status": "eq.posted",
                "posted_at": f"gte.{since}", "order": "posted_at.asc"}) or []
        except Exception as exc:  # noqa: BLE001 — one table never stops the other
            logger.warning("read of %s failed: %s", table, exc)
            continue
        for r in rows:
            sid = status_id(r.get("tweet_url") or "")
            t = _parse(r.get("posted_at") or "")
            if sid and t:
                out.append({**r, "id": sid, "kind": kind, "posted": t})
    return out


def plan_reads(rows: List[dict], data: dict, now: _dt.datetime,
               limit: int = MAX_READS) -> Dict[str, List[dict]]:
    """``{env_prefix: [row + due age]}``, oldest due first, at most *limit*."""
    due = []
    for r in rows:
        done = ((data.get("posts") or {}).get(r["id"]) or {}).get("by_age") or {}
        a = due_age(r["posted"], now, done)
        if a is not None:
            due.append({**r, "age": a})
    due.sort(key=lambda r: r["posted"])
    plan: Dict[str, List[dict]] = {}
    for r in due[:limit]:
        plan.setdefault(r.get("env_prefix") or "NERRANETWORK_X_", []).append(r)
    return plan


def _metrics(tweet, media_by_key: dict) -> dict:
    """One post's numbers. Keys X did not return are left out, never 0."""
    out: dict = {}
    pub = getattr(tweet, "public_metrics", None) or {}
    for src, dst in (("impression_count", "impressions"), ("like_count", "likes"),
                     ("retweet_count", "reposts"), ("reply_count", "replies"),
                     ("quote_count", "quotes"), ("bookmark_count", "bookmarks")):
        if src in pub:
            out[dst] = int(pub[src])
    npm = getattr(tweet, "non_public_metrics", None) or {}
    for src, dst in (("url_link_clicks", "link_clicks"),
                     ("user_profile_clicks", "profile_clicks")):
        if src in npm:
            out[dst] = int(npm[src])
    if "impressions" not in out and "impression_count" in npm:
        out["impressions"] = int(npm["impression_count"])
    keys = ((getattr(tweet, "attachments", None) or {}).get("media_keys") or [])
    for k in keys:
        m = media_by_key.get(k)
        mp = (getattr(m, "public_metrics", None) or {}) if m is not None else {}
        if "view_count" in mp:
            out["video_views"] = out.get("video_views", 0) + int(mp["view_count"])
    return out


def read_batch(env_prefix: str, ids: List[str]) -> Dict[str, dict]:
    """``{id: metrics}`` for one account. Raises on an auth or API failure."""
    import tweepy

    from engine.x_post import x_credentials

    creds = x_credentials(env_prefix)
    if not creds:
        raise RuntimeError(f"no credentials under {env_prefix}")
    client = tweepy.Client(**creds)
    resp = client.get_tweets(
        ids=ids, user_auth=True,
        tweet_fields=["public_metrics", "non_public_metrics", "attachments"],
        expansions=["attachments.media_keys"],
        media_fields=["public_metrics", "type"],
    )
    media = {m.media_key: m for m in ((resp.includes or {}).get("media") or [])}
    return {str(t.id): _metrics(t, media) for t in (resp.data or [])}


def _clip_variant(slug: str, episode: int) -> str:
    """The X clip arm the episode recorded (``x_clip_variant``), or ''."""
    try:
        from engine.config import load_config

        cfg = load_config(ROOT / "shows" / f"{slug}.yaml")
        m = json.loads((ROOT / cfg.episode.output_dir / f"metrics_ep{int(episode):03d}.json")
                       .read_text(encoding="utf-8"))
        return str((m.get("counters") or {}).get("x_clip_variant") or "")
    except Exception:  # noqa: BLE001
        return ""


def _median(vals: List[float]) -> Optional[float]:
    vals = [v for v in vals if v is not None]
    return round(statistics.median(vals), 1) if len(vals) >= MIN_N else None


def summarise(data: dict, age: int = SUMMARY_AGE) -> dict:
    """Per account and per show: medians at *age* days (null under MIN_N)."""
    groups: Dict[str, List[dict]] = {}
    for p in (data.get("posts") or {}).values():
        m = (p.get("by_age") or {}).get(str(age))
        if not m or p.get("kind") != "post":
            continue
        for key in (f"account:{p.get('account')}", f"show:{p.get('show')}",
                    f"clip:{p.get('clip_variant') or 'unrecorded'}"):
            groups.setdefault(key, []).append(m)
    out = {}
    for key, ms in sorted(groups.items()):
        impr = [m["impressions"] for m in ms if "impressions" in m]
        clicks = [m["link_clicks"] for m in ms if "link_clicks" in m and "impressions" in m]
        impr_c = [m["impressions"] for m in ms if "link_clicks" in m and "impressions" in m]
        out[key] = {
            "posts": len(ms),
            "median_impressions": _median(impr),
            "median_video_views": _median([m["video_views"] for m in ms if "video_views" in m]),
            "median_likes": _median([m["likes"] for m in ms if "likes" in m]),
            "link_clicks_per_1000_impressions": (
                round(1000.0 * sum(clicks) / sum(impr_c), 2)
                if len(clicks) >= MIN_N and sum(impr_c) else None),
        }
    return {"age_days": age, "min_n": MIN_N, "groups": out}


def run(now: Optional[_dt.datetime] = None, out_path: Path = OUT_PATH,
        dry_run: bool = False, rows: Optional[List[dict]] = None,
        reader=read_batch) -> dict:
    now = now or _dt.datetime.now(_dt.timezone.utc)
    data = _load(out_path)
    rows = queued_posts(now) if rows is None else rows
    plan = plan_reads(rows, data, now)
    n_due = sum(len(v) for v in plan.values())
    logger.info("X read: %d post(s) due across %d account(s)", n_due, len(plan))
    if dry_run:
        for acct, rs in plan.items():
            for r in rs:
                logger.info("  would read %s %s ep%s %s at age %d", acct, r.get("show_slug"),
                            r.get("episode_num"), r["kind"], r["age"])
        return {"due": n_due, "read": 0}
    read = 0
    errors = {}
    for acct, rs in plan.items():
        for i in range(0, len(rs), BATCH):
            chunk = rs[i:i + BATCH]
            try:
                got = reader(acct, [r["id"] for r in chunk])
            except Exception as exc:  # noqa: BLE001 — one account never stops the other
                errors[acct] = str(exc)[:300]
                logger.warning("X read failed for %s: %s", acct, exc)
                break
            for r in chunk:
                m = got.get(r["id"])
                if not m:
                    continue
                p = data["posts"].setdefault(r["id"], {
                    "show": r.get("show_slug") or "",
                    "episode": r.get("episode_num"),
                    "account": acct,
                    "kind": r["kind"],
                    "media_kind": r.get("media_kind") or "",
                    "posted_at": r["posted"].isoformat(),
                    "clip_variant": _clip_variant(r.get("show_slug") or "",
                                                  r.get("episode_num") or 0),
                    "by_age": {},
                })
                p["by_age"].setdefault(str(r["age"]), {**m, "read_at": now.date().isoformat()})
                read += 1
    if read == 0 and errors:
        logger.warning("X read: nothing read; %s left as it was", out_path.name)
        return {"due": n_due, "read": 0, "errors": errors}
    cutoff = (now - _dt.timedelta(days=KEEP_DAYS)).isoformat()
    data["posts"] = {k: v for k, v in data["posts"].items()
                     if str(v.get("posted_at") or "") >= cutoff}
    data["generated"] = now.date().isoformat()
    data["read_ages_days"] = list(READ_AGES)
    data["last_run"] = {"due": n_due, "read": read, "errors": errors or None}
    data["summary"] = summarise(data)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                        encoding="utf-8")
    return {"due": n_due, "read": read, "errors": errors}


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", default=str(OUT_PATH))
    args = ap.parse_args(argv)
    if not enabled() and not args.dry_run:
        logger.info("X read is off (repo variable X_METRICS_READ is not 1); nothing read")
        return 0
    print(json.dumps(run(out_path=Path(args.out), dry_run=args.dry_run), default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
