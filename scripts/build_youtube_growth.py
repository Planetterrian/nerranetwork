#!/usr/bin/env python3
"""The YouTube growth readout (Nov 24 2026) -> ``api/youtube_growth.json``.

Three questions the Nov 24 review had to answer by hand, answered nightly
from files the nightly already writes (no API call, no secret):

1. **Is each channel growing?** Net subscribers and views per week for the
   last twelve weeks, from ``api/youtube_channel_history.json``.
2. **Same episode, different channel.** The hook Short of one episode is
   published on EN, RU and FR. Its median views at a fixed age, per show per
   channel, says whether a show's reach is the content or the channel.
3. **The long-form map A/B** (``long-form-skip-map-2026-11-24``): long-forms
   rendered without the map sentence against those with it, read at a fixed
   age, with the retention curve at 30 and 60 seconds where one exists.

Honesty rules, as everywhere: an unmeasured number is ``null``, never 0; a
median is printed only over ``MIN_N`` videos; a verdict only over
``AB_MIN_N`` videos in BOTH arms; every video is read at one age.

    python scripts/build_youtube_growth.py            # writes the file
    python scripts/build_youtube_growth.py --print    # prints, writes nothing
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = ROOT / "api" / "youtube_growth.json"

WEEKS = 12
#: A Short is read at this age (days); a long-form at LONG_AGE.
SHORT_AGE = 3
LONG_AGE = 7
#: The same-episode comparison looks this far back.
SAME_EPISODE_DAYS = 28
MIN_N = 5
#: Videos needed in each arm before the A/B prints a verdict.
AB_MIN_N = 20
ARMS = ("map_cut", "map_kept")
#: The cut arm must beat the kept arm by this much retention at 30 s (in
#: points of the audience) to be called; less is "no difference".
AB_MIN_POINTS = 0.04


def _load(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _median(values: Iterable[float], min_n: int = MIN_N) -> Optional[float]:
    vals = [float(v) for v in values if v is not None]
    return round(statistics.median(vals), 2) if len(vals) >= min_n else None


def _analytics_week_views(day_series: Optional[list], end: _dt.date) -> Optional[int]:
    """Views in the seven days ending *end* from the Analytics ``day_series``.

    ``None`` unless all seven days are in the series (it runs ~28 days and
    lags the snapshot by about three days). CLAUDE.md, Sep 9 2026: the
    Analytics ``day_series`` is the view-flow source; ``total_views`` is a
    lower bound that FALLS when videos are deleted.
    """
    by_day = {}
    for row in day_series or []:
        try:
            by_day[str(row["day"])] = int(row["views"])
        except (KeyError, TypeError, ValueError):
            continue
    days = [(end - _dt.timedelta(days=i)).isoformat() for i in range(7)]
    if not all(d in by_day for d in days):
        return None
    return sum(by_day[d] for d in days)


def _analytics_week(day_series: Optional[list], end: _dt.date) -> Optional[tuple]:
    """``(views, net_subscribers)`` for the seven days ending *end*, from the
    Analytics ``day_series``; ``None`` unless all seven days are there."""
    views = _analytics_week_views(day_series, end)
    if views is None:
        return None
    by_day = {}
    for row in day_series or []:
        try:
            by_day[str(row["day"])] = (int(row["subscribersGained"])
                                       - int(row["subscribersLost"]))
        except (KeyError, TypeError, ValueError):
            continue
    days = [(end - _dt.timedelta(days=i)).isoformat() for i in range(7)]
    if not all(d in by_day for d in days):
        return None
    return views, sum(by_day[d] for d in days)


def weekly_series(history: Optional[dict], weeks: int = WEEKS,
                  stats: Optional[dict] = None) -> Dict[str, List[dict]]:
    """Per channel: ``[{week_ending, subscribers, net_subscribers, views}]``.

    A week is the seven days ending on the channel's latest snapshot date,
    stepped back; each row is the difference between two snapshots exactly
    seven days apart. A week missing either snapshot is left out.

    Dec 10 2026: a week whose snapshot difference is negative (videos were
    deleted that week) takes its views from the Analytics ``day_series`` in
    *stats* (``api/youtube_stats.json``) when that covers all seven days, and
    says so in ``views_source``. The Nov 29 RSS-copy removal had left EN's
    week ending Dec 2 null, and with it every four-week views total until
    Dec 30. Weeks that read cleanly keep the snapshot difference: the two
    sources agree within a few percent, and one source per row keeps the
    series comparable with its own history.
    """
    channel_stats = (stats or {}).get("channels") or {}
    by: Dict[str, Dict[str, dict]] = defaultdict(dict)
    for row in (history or {}).get("rows") or []:
        if row.get("channel") and row.get("date"):
            by[str(row["channel"])][str(row["date"])] = row
    out: Dict[str, List[dict]] = {}
    for ch, days in by.items():
        last = _dt.date.fromisoformat(max(days))
        rows = []
        for i in range(weeks):
            end = last - _dt.timedelta(days=7 * i)
            a, b = days.get((end - _dt.timedelta(days=7)).isoformat()), days.get(end.isoformat())
            if not a or not b:
                # Dec 22 2026: the nightly skipped a day (EN has no snapshot on
                # Nov 9, 16, 23 or 30), and a week missing either end used to
                # vanish. The Analytics day_series fills it when it covers all
                # seven days; otherwise the week stays out.
                filled_week = _analytics_week(
                    (channel_stats.get(ch) or {}).get("day_series"), end)
                if filled_week is None:
                    continue
                rows.append({
                    "week_ending": end.isoformat(),
                    "subscribers": int(b["subscribers"]) if b and b.get("subscribers") is not None else None,
                    "net_subscribers": filled_week[1],
                    "views": filled_week[0],
                    "views_source": "analytics",
                })
                continue
            try:
                views = int(b["total_views"]) - int(a["total_views"])
                source = "snapshots"
                if views < 0:
                    filled = _analytics_week_views(
                        (channel_stats.get(ch) or {}).get("day_series"), end)
                    if filled is not None:
                        views, source = filled, "analytics"
                rows.append({
                    "week_ending": end.isoformat(),
                    "subscribers": int(b["subscribers"]),
                    "net_subscribers": int(b["subscribers"]) - int(a["subscribers"]),
                    # Dec 6 2026: the channel total FALLS when videos are
                    # deleted (EN lost 26,533 between Nov 29 and Dec 1, the
                    # RSS-copy removal), and the week read -22,274 views.
                    # A negative difference is not a week's views: null,
                    # never a number (the four-week sums go null with it).
                    "views": views if views >= 0 else None,
                    "views_source": source if views >= 0 else None,
                })
            except (KeyError, TypeError, ValueError):
                continue
        out[ch] = list(reversed(rows))
    return out


def growth_summary(series: List[dict]) -> dict:
    """The last four weeks against the four before them."""
    def _sum(rows, key):
        if len(rows) != 4 or any(r.get(key) is None for r in rows):
            return None
        return sum(r[key] for r in rows)

    # Dec 22 2026: four ROWS are not four weeks. With the weeks ending Nov 9 -
    # Dec 7 missing, "views_4w" summed Dec 21, Dec 14, Nov 2 and Oct 26. A
    # block counts only when its weeks end seven days apart, the recent block
    # ending on the newest week and the prior block the week before it.
    def _block(rows, last_end):
        if len(rows) != 4 or last_end is None:
            return []
        ends = [_dt.date.fromisoformat(r["week_ending"]) for r in rows]
        want = [last_end - _dt.timedelta(days=7 * i) for i in (3, 2, 1, 0)]
        return rows if ends == want else []

    newest = _dt.date.fromisoformat(series[-1]["week_ending"]) if series else None
    recent = _block(series[-4:], newest)
    prior = _block(series[-8:-4], newest - _dt.timedelta(days=28) if newest else None)
    return {
        "net_subscribers_4w": _sum(recent, "net_subscribers"),
        "net_subscribers_prior_4w": _sum(prior, "net_subscribers"),
        "views_4w": _sum(recent, "views"),
        "views_prior_4w": _sum(prior, "views"),
    }


def _at_age(video: dict, field: str, age: int) -> Optional[float]:
    value = (video.get(field) or {}).get(str(age))
    return float(value) if value is not None else None


def same_episode(reach: Optional[dict], today: _dt.date,
                 days: int = SAME_EPISODE_DAYS, age: int = SHORT_AGE) -> Dict[str, dict]:
    """Per show: the hook Short's median views at *age* days on each channel.

    Only the hook Short (``window == "hook_open"``): it is the one clip every
    channel cuts from the same place in the same episode.
    """
    lo = (today - _dt.timedelta(days=days)).isoformat()
    cells: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
    for v in ((reach or {}).get("videos") or {}).values():
        if v.get("kind") != "short" or v.get("window") != "hook_open":
            continue
        if str(v.get("published") or "") < lo:
            continue
        views = _at_age(v, "views_by_age", age)
        if views is None:
            continue
        cells[str(v.get("show") or "?")][str(v.get("channel") or "en")].append(views)
    out: Dict[str, dict] = {}
    for show, chans in sorted(cells.items()):
        if len(chans) < 2:
            continue
        row = {ch: {"n": len(vals), "median_views": _median(vals)}
               for ch, vals in sorted(chans.items())}
        en = (row.get("en") or {}).get("median_views")
        for ch, cell in row.items():
            m = cell["median_views"]
            cell["times_en"] = (round(m / en, 1) if ch != "en" and m is not None and en
                                else None)
        out[show] = row
    return out


def _retention_at(video: dict, seconds: float) -> Optional[float]:
    """The retention ratio at *seconds* from a stats row's curve."""
    curve = video.get("retention_curve") or []
    avd = float(video.get("average_view_duration_s") or 0.0)
    pct = float(video.get("average_view_percentage") or 0.0)
    if not curve or avd <= 0 or pct <= 0:
        return None
    frac = seconds / (avd / (pct / 100.0))
    if frac > 1:
        return None
    point = min(curve, key=lambda p: abs(float(p.get("t", 0.0)) - frac))
    return float(point.get("ratio", 0.0))


def map_ab(reach: Optional[dict], stats: Optional[dict], age: int = LONG_AGE) -> dict:
    """The long-form map A/B, both arms read at *age* days."""
    curves = {}
    for show in ((stats or {}).get("shows") or {}).values():
        for v in show.get("videos") or []:
            if v.get("retention_curve"):
                curves[v.get("video_id")] = v
    arms: Dict[str, dict] = {}
    for arm in ARMS:
        rows = [(vid, v) for vid, v in ((reach or {}).get("videos") or {}).items()
                if v.get("kind") == "long" and (v.get("channel") or "en") == "en"
                and v.get("variant") == arm
                and _at_age(v, "views_by_age", age) is not None]
        views = [_at_age(v, "views_by_age", age) for _, v in rows]
        subs = [_at_age(v, "subs_by_age", age) or 0.0 for _, v in rows]
        total = sum(views)
        r30 = [_retention_at(curves[vid], 30) for vid, _ in rows if vid in curves]
        r60 = [_retention_at(curves[vid], 60) for vid, _ in rows if vid in curves]
        arms[arm] = {
            "n": len(rows),
            "median_views": _median(views),
            "median_avd_s": _median(_at_age(v, "avd_by_age", age) for _, v in rows),
            "median_view_pct": _median(_at_age(v, "avp_by_age", age) for _, v in rows),
            "subs_per_1000_views": (round(1000.0 * sum(subs) / total, 2)
                                    if len(rows) >= MIN_N and total else None),
            "curves": len([x for x in r30 if x is not None]),
            "retention_30s": _median(r30),
            "retention_60s": _median(r60),
        }
    cut, kept = arms["map_cut"], arms["map_kept"]
    verdict = None
    if (min(cut["curves"], kept["curves"]) >= AB_MIN_N
            and cut["retention_30s"] is not None and kept["retention_30s"] is not None):
        diff = cut["retention_30s"] - kept["retention_30s"]
        verdict = ("cut_ahead" if diff >= AB_MIN_POINTS
                   else "kept_ahead" if diff <= -AB_MIN_POINTS else "no_difference")
    return {"age_days": age, "min_n_per_arm": AB_MIN_N, "arms": arms, "verdict": verdict}


#: Dec 1 2026 — the long-form motion opening (engine/long_form_motion.py).
#: A clip that fails ships the still and is labelled long_motion_stills,
#: which neither arm reads.
MOTION_ARMS = ("long_motion_open", "long_motion_control")
#: The motion arm must hold this much more of its audience at 10 s.
MOTION_MIN_POINTS = 0.03


def _arm_cell(rows, curves, age: int) -> dict:
    views = [_at_age(v, "views_by_age", age) for _, v in rows]
    r10 = [_retention_at(curves[vid], 10) for vid, _ in rows if vid in curves]
    r30 = [_retention_at(curves[vid], 30) for vid, _ in rows if vid in curves]
    return {
        "n": len(rows),
        "median_views": _median(views),
        "median_avd_s": _median(_at_age(v, "avd_by_age", age) for _, v in rows),
        "curves": len([x for x in r10 if x is not None]),
        "retention_10s": _median(r10),
        "retention_30s": _median(r30),
    }


def motion_ab(reach: Optional[dict], stats: Optional[dict], age: int = LONG_AGE) -> dict:
    """The long-form motion opening A/B, crossed with the map arms.

    The motion arm is a hash of show and episode, so it falls on both map
    arms; each map arm is also read on its own so one experiment is never
    credited with the other's effect.
    """
    curves = {}
    for show in ((stats or {}).get("shows") or {}).values():
        for v in show.get("videos") or []:
            if v.get("retention_curve"):
                curves[v.get("video_id")] = v
    longs = [(vid, v) for vid, v in ((reach or {}).get("videos") or {}).items()
             if v.get("kind") == "long" and (v.get("channel") or "en") == "en"
             and v.get("motion") in MOTION_ARMS
             and _at_age(v, "views_by_age", age) is not None]
    arms = {arm: _arm_cell([r for r in longs if r[1].get("motion") == arm], curves, age)
            for arm in MOTION_ARMS}
    by_map = {}
    for map_arm in ARMS:
        by_map[map_arm] = {
            arm: _arm_cell([r for r in longs if r[1].get("motion") == arm
                            and r[1].get("variant") == map_arm], curves, age)
            for arm in MOTION_ARMS}
    mo, co = arms["long_motion_open"], arms["long_motion_control"]
    verdict = None
    if (min(mo["curves"], co["curves"]) >= AB_MIN_N
            and mo["retention_10s"] is not None and co["retention_10s"] is not None):
        diff = mo["retention_10s"] - co["retention_10s"]
        verdict = ("motion_ahead" if diff >= MOTION_MIN_POINTS
                   else "still_ahead" if diff <= -MOTION_MIN_POINTS else "no_difference")
    return {"age_days": age, "min_n_per_arm": AB_MIN_N, "arms": arms,
            "by_map_arm": by_map, "verdict": verdict}


#: Dec 1 2026 — the story-led long-form body (engine/story_body.py). A
#: shortfall ships today's plan and is labelled story_body_fallback, which
#: neither arm reads.
STORY_ARMS = ("story_body", "story_body_control")
#: The body is past the opening: read the curve at 60 s and 120 s and the
#: average view percentage. The story arm must hold this much more at 120 s.
STORY_MIN_POINTS = 0.03
#: Dec 30 2026: from this day the same test's other days are told with the
#: pictures the show owns (engine/story_library.py), free and under a label of
#: their own. So the videos since then ask what the first test could not: do new
#: pictures, about 58 cents a video, hold more of the audience than owned ones?
NEW_OR_OWNED_ARMS = ("story_body", "story_body_library")
NEW_OR_OWNED_SINCE = "2026-12-30"


def story_body_ab(reach: Optional[dict], stats: Optional[dict],
                  age: int = LONG_AGE) -> dict:
    """The story-body A/B: retention at 60 s and 120 s and AVP, per arm.

    The arm is a hash of show and episode with its own salt, so it crosses
    the map (parity) and motion (hash) arms; ``by_map_arm`` reads it inside
    each map arm so one experiment is never credited with another's effect.
    """
    return _body_ab(reach, stats, age, STORY_ARMS, ("story_ahead", "control_ahead"))


def new_or_owned_ab(reach: Optional[dict], stats: Optional[dict],
                    age: int = LONG_AGE) -> dict:
    """The same reading of new pictures against owned ones, on the videos
    published since the owned ones began."""
    out = _body_ab(reach, stats, age, NEW_OR_OWNED_ARMS, ("new_ahead", "owned_ahead"),
                   since=NEW_OR_OWNED_SINCE)
    out.pop("by_map_arm")               # the map test ended on Dec 11
    return {"since": NEW_OR_OWNED_SINCE, **out}


def _body_ab(reach: Optional[dict], stats: Optional[dict], age: int,
             names: Tuple[str, str], ahead: Tuple[str, str], since: str = "") -> dict:
    curves = {}
    for show in ((stats or {}).get("shows") or {}).values():
        for v in show.get("videos") or []:
            if v.get("retention_curve"):
                curves[v.get("video_id")] = v
    longs = [(vid, v) for vid, v in ((reach or {}).get("videos") or {}).items()
             if v.get("kind") == "long" and (v.get("channel") or "en") == "en"
             and v.get("story_body") in names
             and str(v.get("published") or "") >= since
             and _at_age(v, "views_by_age", age) is not None]

    def cell(rows):
        have = [curves[vid] for vid, _ in rows if vid in curves]
        return {
            "n": len(rows),
            "median_views": _median(_at_age(v, "views_by_age", age) for _, v in rows),
            "curves": len(have),
            "retention_60s": _median(_retention_at(c, 60) for c in have),
            "retention_120s": _median(_retention_at(c, 120) for c in have),
            # AVP at the fixed age, never the current snapshot (Oct 24 2026).
            "median_avp": _median(_at_age(v, "avp_by_age", age) for _, v in rows),
        }

    arms = {a: cell([r for r in longs if r[1].get("story_body") == a]) for a in names}
    by_map = {m: {a: cell([r for r in longs if r[1].get("story_body") == a
                           and r[1].get("variant") == m]) for a in names}
              for m in ARMS}
    sb, co = (arms[a] for a in names)
    verdict = None
    if (min(sb["curves"], co["curves"]) >= AB_MIN_N
            and sb["retention_120s"] is not None and co["retention_120s"] is not None):
        diff = sb["retention_120s"] - co["retention_120s"]
        verdict = (ahead[0] if diff >= STORY_MIN_POINTS
                   else ahead[1] if diff <= -STORY_MIN_POINTS else "no_difference")
    return {"age_days": age, "min_n_per_arm": AB_MIN_N, "arms": arms,
            "by_map_arm": by_map, "verdict": verdict}


RELEASE_ARMS = ("slot", "upload")
#: The upload arm must earn this much more (or less) than the slot, as the
#: median over shows of each show's arm ratio, before a verdict is printed.
RELEASE_MIN_RATIO = 1.3


def release_ab(reach: Optional[dict], age_short: int = SHORT_AGE,
               age_long: int = LONG_AGE) -> dict:
    """Dec 1 2026: the EN release A/B (engine.release_schedule).

    Rows carry ``release`` only while the A/B runs. Each arm's hook-Short
    views at day 3 and long views at day 7; the verdict reads the median over
    shows of (upload median / slot median), so a show that publishes more on
    one arm never decides it. ``None`` under ``AB_MIN_N`` Shorts an arm.
    """
    vids = list(((reach or {}).get("videos") or {}).values())
    out: dict = {"short_age_days": age_short, "long_age_days": age_long,
                 "min_n_per_arm": AB_MIN_N, "arms": {}}
    per_show: Dict[str, dict] = {}
    for arm in RELEASE_ARMS:
        shorts = [v for v in vids if v.get("kind") == "short"
                  and (v.get("channel") or "en") == "en"
                  and v.get("window") == "hook_open" and v.get("release") == arm
                  and _at_age(v, "views_by_age", age_short) is not None]
        longs = [v for v in vids if v.get("kind") == "long"
                 and (v.get("channel") or "en") == "en" and v.get("release") == arm
                 and _at_age(v, "views_by_age", age_long) is not None]
        out["arms"][arm] = {
            "shorts": len(shorts),
            "short_median_views": _median(_at_age(v, "views_by_age", age_short) for v in shorts),
            "longs": len(longs),
            "long_median_views": _median(_at_age(v, "views_by_age", age_long) for v in longs),
        }
        for v in shorts:
            per_show.setdefault(v.get("show") or "", {}).setdefault(arm, []).append(
                _at_age(v, "views_by_age", age_short))
    ratios = []
    for arms in per_show.values():
        s = _median(arms.get("slot") or [], min_n=2)
        u = _median(arms.get("upload") or [], min_n=2)
        if s and u is not None:
            ratios.append(u / s)
    _r = _median(ratios, min_n=3)
    out["upload_over_slot_by_show"] = round(_r, 2) if _r is not None else None
    verdict = None
    if (min(out["arms"]["slot"]["shorts"], out["arms"]["upload"]["shorts"]) >= AB_MIN_N
            and out["upload_over_slot_by_show"] is not None):
        r = out["upload_over_slot_by_show"]
        verdict = ("upload_ahead" if r >= RELEASE_MIN_RATIO
                   else "slot_ahead" if r <= 1 / RELEASE_MIN_RATIO else "no_difference")
    out["verdict"] = verdict
    return out


#: Dec 1 2026: the EN Shorts subscribe-pill A/B (engine.long_form_cards).
PILL_ARMS = ("pill", "no_pill")
#: The pill arm must gain this many times the no-pill arm's subscribers per
#: 1,000 views to be called; under this, either way, is "no difference".
PILL_MIN_RATIO = 1.3
#: Subscribers both arms must have gained between them before a ratio of
#: rare events is read at all.
PILL_MIN_SUBS = 10


def pill_ab(reach: Optional[dict], age: int = LONG_AGE,
            age_views: int = SHORT_AGE) -> dict:
    """Dec 1 2026: the EN Shorts subscribe-pill A/B.

    Rows carry ``pill`` only while the A/B runs. Each arm's hook Shorts:
    subscribers per 1,000 views pooled at *age* (the pill's job) and the
    day-3 median views (the pill must not cost reach). ``None`` under
    ``AB_MIN_N`` Shorts an arm or ``PILL_MIN_SUBS`` subscribers in all.
    """
    vids = list(((reach or {}).get("videos") or {}).values())
    out: dict = {"age_days": age, "views_age_days": age_views,
                 "min_n_per_arm": AB_MIN_N, "min_subs": PILL_MIN_SUBS, "arms": {}}
    for arm in PILL_ARMS:
        rows = [v for v in vids if v.get("kind") == "short"
                and (v.get("channel") or "en") == "en"
                and v.get("window") == "hook_open" and v.get("pill") == arm
                and _at_age(v, "views_by_age", age) is not None]
        views = sum(_at_age(v, "views_by_age", age) for v in rows)
        subs = sum(_at_age(v, "subs_by_age", age) or 0.0 for v in rows)
        out["arms"][arm] = {
            "shorts": len(rows),
            "views": int(views),
            "subs": int(subs),
            "subs_per_1000_views": (round(1000.0 * subs / views, 2)
                                    if len(rows) >= MIN_N and views else None),
            "median_views_d3": _median(_at_age(v, "views_by_age", age_views)
                                       for v in rows),
        }
    p, n = out["arms"]["pill"], out["arms"]["no_pill"]
    verdict = None
    if (min(p["shorts"], n["shorts"]) >= AB_MIN_N
            and p["subs"] + n["subs"] >= PILL_MIN_SUBS
            and p["subs_per_1000_views"] is not None
            and n["subs_per_1000_views"] is not None):
        a, b = p["subs_per_1000_views"], n["subs_per_1000_views"]
        if b == 0:
            verdict = "pill_ahead" if a > 0 else "no_difference"
        else:
            r = a / b
            verdict = ("pill_ahead" if r >= PILL_MIN_RATIO
                       else "no_pill_ahead" if r <= 1 / PILL_MIN_RATIO
                       else "no_difference")
    out["verdict"] = verdict
    return out


#: Dec 1 2026: the hook Short's identity-line A/B (engine.short_furniture).
IDENTITY_ARMS = ("identity_cut", "identity_kept")
#: The cut arm must hold this many more seconds of average view duration
#: at day 3 (median, show against show) to be called.
IDENTITY_MIN_AVD_S = 1.0


def identity_ab(reach: Optional[dict], age: int = SHORT_AGE) -> dict:
    """Dec 1 2026: does the hook Short hold longer without "This is <Show>,
    episode N."? Each arm's EN hook Shorts at *age*: median views and
    average view duration; the verdict reads the median over shows of
    (cut AVD - kept AVD), so one show's mix never decides it. ``None``
    under ``AB_MIN_N`` Shorts an arm."""
    vids = list(((reach or {}).get("videos") or {}).values())
    out: dict = {"age_days": age, "min_n_per_arm": AB_MIN_N, "arms": {}}
    per_show: Dict[str, dict] = {}
    for arm in IDENTITY_ARMS:
        rows = [v for v in vids if v.get("kind") == "short"
                and (v.get("channel") or "en") == "en"
                and v.get("window") == "hook_open" and v.get("identity") == arm
                and _at_age(v, "views_by_age", age) is not None]
        out["arms"][arm] = {
            "shorts": len(rows),
            "median_views": _median(_at_age(v, "views_by_age", age) for v in rows),
            "median_avd_s": _median(_at_age(v, "avd_by_age", age) for v in rows),
        }
        for v in rows:
            avd = _at_age(v, "avd_by_age", age)
            if avd is not None:
                per_show.setdefault(v.get("show") or "", {}).setdefault(arm, []).append(avd)
    diffs = []
    for arms in per_show.values():
        c = _median(arms.get("identity_cut") or [], min_n=2)
        k = _median(arms.get("identity_kept") or [], min_n=2)
        if c is not None and k is not None:
            diffs.append(c - k)
    _d = _median(diffs, min_n=3)
    out["avd_gain_s_by_show"] = _d
    verdict = None
    if (min(out["arms"]["identity_cut"]["shorts"],
            out["arms"]["identity_kept"]["shorts"]) >= AB_MIN_N and _d is not None):
        verdict = ("cut_ahead" if _d >= IDENTITY_MIN_AVD_S
                   else "kept_ahead" if _d <= -IDENTITY_MIN_AVD_S else "no_difference")
    out["verdict"] = verdict
    return out


#: Dec 28 2026: Shorts told in pictures of their own story
#: (engine/short_storyboard.py). Rows carry ``pictures: story``; those shown in
#: the long video's instead (engine/short_from_long.py) carry ``long``.
STORYBOARD_START = "2026-12-29"
STORYBOARD_BASELINE_DAYS = 28
#: Points of the Short held (view-weighted average view percentage, show
#: against show) that call the change on a channel.
STORYBOARD_MIN_POINTS = 4.0


def _held_pct(rows: list, age: int) -> Optional[float]:
    """Average view percentage at *age* over *rows*, weighted by views: a
    Short with two views never counts as much as one with two hundred."""
    pairs = [(_at_age(v, "views_by_age", age), _at_age(v, "avp_by_age", age)) for v in rows]
    pairs = [(w, a) for w, a in pairs if w and a is not None]
    total = sum(w for w, _ in pairs)
    return (round(sum(w * a for w, a in pairs) / total, 1)
            if len(pairs) >= MIN_N and total else None)


def storyboard_shift(reach: Optional[dict], start: str = STORYBOARD_START,
                     age: int = SHORT_AGE, pictures: str = "story") -> dict:
    """Dec 28 2026: did Shorts hold longer once their pictures were their own
    story's?

    A before-and-after, not an A/B: every Short changed on one day. Each
    show is compared with itself, per channel, for the hook Short and for the
    others, at *age* days; the figure per cell is the median over its shows.
    Shorts of the full-motion arm are left out (:func:`full_motion_ab` reads
    those). ``None`` under ``MIN_N`` Shorts on either side of a show.
    *pictures* ``"long"`` asks the same of the Shorts that buy none.
    """
    since = (_dt.date.fromisoformat(start)
             - _dt.timedelta(days=STORYBOARD_BASELINE_DAYS)).isoformat()
    cells: Dict[str, Dict[str, Dict[str, list]]] = {}
    for v in ((reach or {}).get("videos") or {}).values():
        pub = str(v.get("published") or "")
        if (v.get("kind") != "short" or pub < since or not v.get("show")
                or v.get("variant") == "full_motion"
                or _at_age(v, "views_by_age", age) is None):
            continue
        told = v.get("pictures") == pictures
        if told == (pub < start):
            continue        # Dec 28 went live in the middle of that day's slate
        side = "after" if told else "before"
        cell = "{}_{}".format(v.get("channel") or "en",
                              "hook" if v.get("window") == "hook_open" else "other")
        cells.setdefault(cell, {}).setdefault(v["show"], {}).setdefault(side, []).append(v)
    out: dict = {"start": start, "age_days": age, "cells": {}}
    for cell, shows in sorted(cells.items()):
        ratios, points, rows = [], [], {}
        for show, sides in sorted(shows.items()):
            b, a = sides.get("before") or [], sides.get("after") or []
            row = {side: {"n": len(vs),
                          "median_views": _median(_at_age(v, "views_by_age", age) for v in vs),
                          "held_pct": _held_pct(vs, age)}
                   for side, vs in (("before", b), ("after", a))}
            rows[show] = row
            if row["before"]["median_views"] and row["after"]["median_views"] is not None:
                ratios.append(row["after"]["median_views"] / row["before"]["median_views"])
            if None not in (row["before"]["held_pct"], row["after"]["held_pct"]):
                points.append(row["after"]["held_pct"] - row["before"]["held_pct"])
        gain = _median(points, min_n=1)
        n_after = sum(len(s.get("after") or []) for s in shows.values())
        out["cells"][cell] = {
            "shows": rows,
            "views_ratio_by_show": _median(ratios, min_n=1),
            "held_points_by_show": gain,
            "verdict": (None if n_after < AB_MIN_N or gain is None
                        else "holds_longer" if gain >= STORYBOARD_MIN_POINTS
                        else "holds_shorter" if gain <= -STORYBOARD_MIN_POINTS
                        else "no_difference"),
        }
    return out


#: Dec 28 2026: a hook Short told in clips throughout against one that only
#: opens on a clip (engine.hook_short_motion.plan_story_motion).
FULL_MOTION_ARMS = ("full_motion", "motion_open")
#: Points of the Short held at day 7, pooled over views, that call it.
FULL_MOTION_MIN_POINTS = 5.0


def full_motion_ab(reach: Optional[dict], start: str = STORYBOARD_START,
                   age: int = LONG_AGE, age_views: int = SHORT_AGE) -> dict:
    """Dec 28 2026: the full-motion hook-Short A/B, per channel.

    Only shows that shipped both arms count, from *start*, so the arms differ
    in nothing but the later beats. The dub hook Shorts ship the same arm as
    the English one, so each channel is a read of its own.
    """
    vids = [v for v in ((reach or {}).get("videos") or {}).values()
            if v.get("kind") == "short" and v.get("window") == "hook_open"
            and str(v.get("published") or "") >= start
            and v.get("variant") in FULL_MOTION_ARMS]
    enrolled = {v.get("show") for v in vids if v["variant"] == "full_motion"}
    out: dict = {"start": start, "age_days": age, "views_age_days": age_views,
                 "min_n_per_arm": AB_MIN_N, "channels": {}}
    for channel in sorted({v.get("channel") or "en" for v in vids}):
        arms = {}
        for arm in FULL_MOTION_ARMS:
            rows = [v for v in vids if (v.get("channel") or "en") == channel
                    and v["variant"] == arm and v.get("show") in enrolled]
            week = [v for v in rows if _at_age(v, "views_by_age", age) is not None]
            arms[arm] = {
                "shorts": len(week),
                "median_views": _median(_at_age(v, "views_by_age", age_views) for v in rows),
                "median_avd_s": _median(_at_age(v, "avd_by_age", age) for v in week),
                "held_pct": _held_pct(week, age),
            }
        full, opening = arms["full_motion"], arms["motion_open"]
        verdict = None
        if (min(full["shorts"], opening["shorts"]) >= AB_MIN_N
                and None not in (full["held_pct"], opening["held_pct"])):
            gain = full["held_pct"] - opening["held_pct"]
            verdict = ("full_ahead" if gain >= FULL_MOTION_MIN_POINTS
                       else "opening_ahead" if gain <= -FULL_MOTION_MIN_POINTS
                       else "no_difference")
        out["channels"][channel] = {"arms": arms, "verdict": verdict}
    return out


#: Dec 15 2026: the EN long-form narrowing test. From this date the shows
#: carrying ``youtube.long_form_hold_until`` publish no EN long-form.
NARROWING_START = "2026-12-16"
#: The days before the start that make the baseline.
NARROWING_BASELINE_DAYS = 28
#: The other shows' week-1 impressions per long-form must rise by this ratio,
#: show against show, to be called; under 1/ratio is a fall.
NARROWING_MIN_RATIO = 1.2


def held_long_shows(shows_dir: Path) -> List[str]:
    """Slugs whose YAML carries ``youtube.long_form_hold_until`` (any date:
    the held set stays readable after the hold has run out)."""
    out = []
    try:
        import yaml
    except ImportError:  # pragma: no cover - the nightly always has it
        return out
    for path in sorted(shows_dir.glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        try:
            cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except Exception:  # noqa: BLE001 - one bad file never stops the readout
            continue
        if str(((cfg.get("youtube") or {}).get("long_form_hold_until")) or "").strip():
            out.append(str(cfg.get("slug") or path.stem))
    return out


def _week1_reach(days: dict, published: str, today: _dt.date,
                 age: int = LONG_AGE) -> Optional[Tuple[float, float]]:
    """(impressions, clicks) over a video's first ``age`` days, or None while
    the week is not over or the reports do not reach its end."""
    try:
        pub = _dt.date.fromisoformat(published[:10])
    except ValueError:
        return None
    end = pub + _dt.timedelta(days=age - 1)
    if end >= today or not days or max(days) < end.isoformat():
        return None
    impr = clicks = 0.0
    for day, row in days.items():
        if pub.isoformat() <= day <= end.isoformat():
            impr += row[0]
            clicks += row[1]
    return impr, clicks


def narrowing_test(reach: Optional[dict], reach_file: Optional[dict],
                   held: List[str], today: _dt.date,
                   start: str = NARROWING_START) -> dict:
    """Dec 15 2026: did the OTHER EN shows' long-forms get shown more once
    two shows stopped uploading theirs?

    Week-1 impressions per EN long-form of every show that is not held,
    for videos published in the ``NARROWING_BASELINE_DAYS`` before ``start``
    against those published from it. The verdict reads the median over
    shows of (after per-video / before per-video), so one large show never
    decides it; ``None`` under ``AB_MIN_N`` videos in the after window. A
    video whose reach was not read is left out, never counted as 0.
    """
    meta = (reach or {}).get("videos") or {}
    reads = (reach_file or {}).get("videos") or {}
    start_d = _dt.date.fromisoformat(start)
    since = (start_d - _dt.timedelta(days=NARROWING_BASELINE_DAYS)).isoformat()
    cells: Dict[str, Dict[str, list]] = {}
    for vid, m in meta.items():
        if m.get("kind") != "long" or (m.get("channel") or "en") != "en":
            continue
        show, pub = m.get("show") or "", str(m.get("published") or "")
        if not show or show in held or pub < since:
            continue
        week = _week1_reach((reads.get(vid) or {}).get("days") or {}, pub, today)
        if week is None:
            continue
        cells.setdefault(show, {}).setdefault(
            "after" if pub >= start else "before", []).append(week)

    def _cell(rows: list) -> dict:
        impr = sum(r[0] for r in rows)
        clicks = sum(r[1] for r in rows)
        return {
            "videos": len(rows),
            "impressions_per_video": round(impr / len(rows)) if rows else None,
            "ctr_pct": round(100 * clicks / impr, 2) if impr >= 100 else None,
        }

    out: dict = {"start": start, "held_shows": sorted(held), "age_days": LONG_AGE,
                 "min_n_after": AB_MIN_N, "shows": {}}
    ratios = []
    pooled: Dict[str, list] = {"before": [], "after": []}
    for show, arms in sorted(cells.items()):
        b, a = _cell(arms.get("before") or []), _cell(arms.get("after") or [])
        out["shows"][show] = {"before": b, "after": a}
        for key in pooled:
            pooled[key].extend(arms.get(key) or [])
        if (b["videos"] >= MIN_N and a["videos"] >= MIN_N
                and b["impressions_per_video"]):
            ratios.append(a["impressions_per_video"] / b["impressions_per_video"])
    out["before"], out["after"] = _cell(pooled["before"]), _cell(pooled["after"])
    ratio = _median(ratios, min_n=3)
    out["after_over_before_by_show"] = round(ratio, 2) if ratio is not None else None
    verdict = None
    if out["after"]["videos"] >= AB_MIN_N and ratio is not None:
        verdict = ("more_reach" if ratio >= NARROWING_MIN_RATIO
                   else "less_reach" if ratio <= 1 / NARROWING_MIN_RATIO
                   else "no_difference")
    out["verdict"] = verdict
    return out


def reach_instrument(reach_file: Optional[dict]) -> dict:
    """Whether impressions and click-through are being read at all."""
    chans = (reach_file or {}).get("channels") or {}
    status = {ch: str((b or {}).get("status") or "unread") for ch, b in sorted(chans.items())}
    # A file written before the status existed carries the raw 403.
    for ch, b in chans.items():
        if "has not been used in project" in str((b or {}).get("error") or ""):
            status[ch] = "api_disabled"
    return {
        "channels": status,
        "videos_with_data": len((reach_file or {}).get("videos") or {}),
        "blocked": bool(status) and all(s in ("api_disabled", "error") for s in status.values()),
    }


def build(root: Path = ROOT, today: Optional[_dt.date] = None) -> dict:
    api = root / "api"
    history = _load(api / "youtube_channel_history.json")
    reach = _load(api / "youtube_early_reach.json")
    stats = _load(api / "youtube_stats.json")
    today = today or _dt.datetime.now(_dt.timezone.utc).date()
    reach_file = _load(api / "youtube_reach.json")
    series = weekly_series(history, stats=stats)
    return {
        "schema_version": 1,
        "generated": today.isoformat(),
        "channels": {ch: {"weeks": rows, **growth_summary(rows)}
                     for ch, rows in sorted(series.items())},
        "same_episode_hook_short": {
            "age_days": SHORT_AGE, "window_days": SAME_EPISODE_DAYS,
            "shows": same_episode(reach, today),
        },
        "long_form_map_ab": map_ab(reach, stats),
        "long_form_motion_ab": motion_ab(reach, stats),
        "long_form_story_body_ab": story_body_ab(reach, stats),
        "long_form_new_or_owned_ab": new_or_owned_ab(reach, stats),
        "release_ab": release_ab(reach),
        "shorts_pill_ab": pill_ab(reach),
        "shorts_identity_ab": identity_ab(reach),
        "shorts_storyboard": storyboard_shift(reach),
        "shorts_from_long": storyboard_shift(reach, pictures="long"),
        "hook_full_motion_ab": full_motion_ab(reach),
        "en_long_narrowing": narrowing_test(
            reach, reach_file, held_long_shows(root / "shows"), today),
        "reach_instrument": reach_instrument(reach_file),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(OUT_PATH))
    parser.add_argument("--print", action="store_true", dest="show")
    args = parser.parse_args(argv)
    data = build()
    text = json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True)
    if args.show:
        print(text)
        return 0
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
