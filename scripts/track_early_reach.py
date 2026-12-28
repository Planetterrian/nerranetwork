#!/usr/bin/env python3
"""Accumulate age-matched early reach per video (Sep 12 2026).

Why this exists: on 2026-09-12 the operator read a "significant drop" off
YouTube Studio's rolling views. The channel day series said the opposite
(EN +50-60% week over week on matching weekdays) — the two numbers
disagreed because a three-day run of breakout Shorts (09-04..06) lifted
the channel, and every "current" figure is then compared against that
peak. The only honest comparison is AGE-MATCHED: views a video has at a
fixed age, compared across publish days. ``api/youtube_stats.json`` is a
rolling snapshot, so that comparison could only be made by digging old
copies out of git. This script writes the per-video views observed at
each snapshot age into ``api/youtube_early_reach.json`` nightly, so the
dashboard can show reach-at-day-3 per publish day, by channel and kind.

Contract:
* Reads the committed ``api/youtube_stats.json`` (``generated`` date G;
  per-video ``published``, ``views``, ``subscribers_gained``).
* For every video whose age ``(G - published)`` is 1..``MAX_AGE_DAYS``,
  records ``views_by_age[age]`` (first observation wins, so re-running on
  the same snapshot is a no-op).
* Prunes videos older than ``PRUNE_DAYS``.
* Never raises out of ``main`` — the nightly step is ``|| true`` and the
  file is additive.

Analytics lag: the snapshot on day G carries views through roughly G-2,
so "age 3" is about the first 24-48 h of real exposure. It is a fixed
ruler, not an absolute; compare it against itself.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parent.parent

MAX_AGE_DAYS = 7
#: Oct 28 2026: a long-form's retention settles over two weeks (EN longs read
#: 1.6% at age <= 2, 7.8% at 7-9 and 14.4% at 14-20 on the Oct 23 file), so a
#: long is followed to age 21 and read at a fixed age past the Shorts-feed
#: taps. Shorts stop at 7 — 97% of a Short's views arrive by day 3.
LONG_MAX_AGE_DAYS = 21
PRUNE_DAYS = 60
SCHEMA_VERSION = 1
#: Nov 3 2026: the analytics fetch joins YouTube Podcasts' RSS-ingested
#: copies of the long-form to the shows block as kind ``rss_copy`` (so their
#: views are read); this file records the INDEXED uploads only, or the reach
#: card would grow an unlabelled bucket beside short/long.
SKIPPED_KINDS = ("rss_copy",)
#: The curve's fixed-age open read: audienceWatchRatio nearest these elapsed
#: fractions, recorded per age like views are. Longs only — a Short's 5%
#: point is ~1.6 s and must never pool with a long's.
HOLD_POINTS = {"hold5_by_age": 0.05, "hold25_by_age": 0.25}


def _parse_date(s: Any) -> Optional[_dt.date]:
    try:
        return _dt.date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def load_reach(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("videos"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"schema_version": SCHEMA_VERSION, "updated": None, "videos": {}}


def snapshot_unusable(stats: Dict[str, Any]) -> Optional[str]:
    """Reason a stats snapshot must not be merged, or ``None``."""
    degraded = (stats or {}).get("degraded") or {}
    if degraded.get("failed_queries"):
        return f"{len(degraded['failed_queries'])} analytics quer(ies) failed"
    channels = (stats or {}).get("channels") or {}
    if channels and not any((b or {}).get("day_series") for b in channels.values()):
        return "no channel carries a day series"
    return None


def _curve_holds(curve: Any) -> Dict[str, float]:
    """``{field: ratio}`` at the elapsed fraction nearest each HOLD_POINTS
    entry; {} for a curve that does not parse."""
    try:
        pts = {float(p["t"]): float(p["ratio"]) for p in curve or []}
    except (KeyError, TypeError, ValueError):
        return {}
    if not pts:
        return {}
    out: Dict[str, float] = {}
    for field, t in HOLD_POINTS.items():
        k = min(pts, key=lambda x: abs(x - t))
        out[field] = round(pts[k], 4)
    return out


def merge_snapshot(reach: Dict[str, Any], stats: Dict[str, Any]) -> int:
    """Fold one analytics snapshot into *reach*; returns observations added."""
    gen = _parse_date(stats.get("generated"))
    if gen is None:
        return 0
    videos = reach.setdefault("videos", {})
    added = 0
    for show in (stats.get("shows") or {}).values():
        for v in show.get("videos", []) if isinstance(show, dict) else []:
            vid = v.get("video_id")
            pub = _parse_date(v.get("published"))
            if not vid or pub is None:
                continue
            if (v.get("kind") or "") in SKIPPED_KINDS:
                continue
            age = (gen - pub).days
            max_age = LONG_MAX_AGE_DAYS if v.get("kind") == "long" else MAX_AGE_DAYS
            if age < 1 or age > max_age:
                continue
            rec = videos.setdefault(vid, {
                "published": pub.isoformat(),
                "channel": (v.get("channel") or "en"),
                "kind": v.get("kind") or "",
                "show": v.get("show_slug") or "",
                "window": v.get("window") or "",
                # Sep 22 2026: the arm a hook Short shipped (motion_open |
                # full_motion | broll_open | hook_stills, or the A/B's
                # labels) so the age-matched reach can be sliced by arm at
                # readout.
                "variant": v.get("variant") or "",
                # Dec 1 2026: the long-form motion-opening arm.
                "motion": v.get("motion") or "",
                # Dec 1 2026: the long-form story-body arm.
                "story_body": v.get("story_body") or "",
                # Dec 1 2026: the YouTube release arm (slot | upload).
                "release": v.get("release") or "",
                # Dec 1 2026: the EN Shorts subscribe-pill arm.
                "pill": v.get("pill") or "",
                # Dec 1 2026: the hook Short's identity-line arm.
                "identity": v.get("identity") or "",
                # Dec 28 2026: "story" = the Short's own storyboard.
                "pictures": v.get("pictures") or "",
                "views_by_age": {},
                "subs_by_age": {},
            })
            key = str(age)
            if key not in rec["views_by_age"]:
                rec["views_by_age"][key] = int(v.get("views") or 0)
                rec["subs_by_age"][key] = int(v.get("subscribers_gained") or 0)
                added += 1
            # Oct 24 2026: retention by age. A single ``average_view_percentage``
            # snapshot is not age-neutral — EN long-forms read 1.6% at age
            # <= 2 days, 7.8% at 7-9 and 14.4% at 14-20 on the Oct 23 file,
            # because a new video's views are the Shorts-feed taps that
            # leave in seconds — so a render or prompt change judged on the
            # current snapshot reads as a retention collapse for two weeks.
            # Record the figure at each age, first observation wins, so a
            # change is scored at a FIXED age like reach already is.
            _avp = v.get("average_view_percentage")
            _avd = v.get("average_view_duration_s")
            # Oct 28 2026: a 0% with no watch time is the Analytics lag (6 of
            # 22 EN longs read exactly 0 at age 2), not a video nobody
            # watched — and first-observation-wins would freeze the zero.
            # It is recorded as unmeasured.
            try:
                if (_avp is not None and float(_avp) == 0.0
                        and (_avd is None or float(_avd) == 0.0)):
                    _avp = _avd = None
            except (TypeError, ValueError):
                pass
            if _avp is not None or _avd is not None:
                avp_by_age = rec.setdefault("avp_by_age", {})
                avd_by_age = rec.setdefault("avd_by_age", {})
                if key not in avp_by_age:
                    try:
                        avp_by_age[key] = round(float(_avp), 2) if _avp is not None else None
                    except (TypeError, ValueError):
                        avp_by_age[key] = None
                    try:
                        avd_by_age[key] = int(float(_avd)) if _avd is not None else None
                    except (TypeError, ValueError):
                        avd_by_age[key] = None
            # Nov 3 2026: the open hold at a fixed age, from the curve the
            # fetch stamped TONIGHT (``curve_fetched_at`` = the snapshot's
            # date) — a carried-forward curve is an older age's reading and
            # is never recorded under this one. First observation wins.
            if v.get("kind") == "long" and v.get("retention_curve") \
                    and str(v.get("curve_fetched_at") or "")[:10] == gen.isoformat():
                holds = _curve_holds(v.get("retention_curve"))
                for field, val in holds.items():
                    by_age = rec.setdefault(field, {})
                    if key not in by_age:
                        by_age[key] = val
    cutoff = (gen - _dt.timedelta(days=PRUNE_DAYS)).isoformat()
    for vid in [k for k, r in videos.items() if str(r.get("published") or "") < cutoff]:
        del videos[vid]
    last = reach.get("updated")
    if not last or str(last)[:10] <= gen.isoformat():
        reach["updated"] = gen.isoformat()
    reach["schema_version"] = SCHEMA_VERSION
    return added


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--stats", default=str(ROOT / "api" / "youtube_stats.json"))
    p.add_argument("--out", default=str(ROOT / "api" / "youtube_early_reach.json"))
    args = p.parse_args(argv)
    try:
        stats = json.loads(Path(args.stats).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"::warning::early reach: cannot read {args.stats}: {exc}")
        return 0
    # Sep 17 2026: a partial snapshot (failed Analytics queries, or a
    # channel block with no day series) must not be folded in — the
    # first-observation-wins rule would freeze whatever it carried.
    reason = snapshot_unusable(stats)
    if reason:
        print(f"::warning::early reach: snapshot skipped — {reason}")
        return 0
    out = Path(args.out)
    reach = load_reach(out)
    added = merge_snapshot(reach, stats)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(reach, indent=1, sort_keys=True, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    print(f"early reach: +{added} observations, {len(reach['videos'])} videos tracked "
          f"(snapshot {reach.get('updated')})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
