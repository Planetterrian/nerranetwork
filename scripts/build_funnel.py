#!/usr/bin/env python3
"""Join reach, clicks, visits and captures into one funnel — api/funnel.json.

The July 18 2026 audit's verdict was that the factory is world-class and
the funnel is the product gap. The blocker was never missing analytics:
OP3, YouTube Analytics, GA4 and Buttondown all had data. The blocker was
that no two of them shared a key, so nobody could answer the only
question that decides where to spend the next hour of work — *which
surface produces subscribers?*

``engine.funnel`` gave every published link a campaign id that encodes
show / channel / kind / episode / experiment arm. This script reads that
id back out of GA4 and lines the four datasets up into four stages:

    REACH    YouTube views + podcast downloads      (youtube_stats, op3_stats)
    CLICK    sessions attributed to a campaign      (ga4_stats.campaigns)
    VISIT    sessions landing on a funnel page      (ga4_stats.landing_pages)
    CAPTURE  Buttondown subscribers, by tag/source  (buttondown_stats)

and reports the conversion rate between them, per show, per channel, and
for each named pilot.

Honesty rules, because a growth number that flatters is worse than none:

  * Every stage carries ``configured`` and ``fetched_at``. A missing
    input reports ``null``, never ``0`` — "we did not measure" and "it
    was zero" lead to opposite decisions.
  * Rates are ``null`` until the denominator clears
    ``MIN_DENOMINATOR``. A 1-of-2 sample is not a 50% conversion rate.
  * GA4 campaign rows that do not parse as ours are kept, summed, and
    reported under ``unattributed`` rather than dropped, so the report
    shows how much of the picture it is missing.

Usage::

    python scripts/build_funnel.py                  # write api/funnel.json
    python scripts/build_funnel.py --dry-run        # print, write nothing
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from engine import funnel as F  # noqa: E402

logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                    format="%(levelname)s %(message)s")
log = logging.getLogger("build_funnel")

SCHEMA_VERSION = 1

# Below this many at the top of a ratio, the ratio is noise. Reporting
# "100% conversion" off two sessions is how a pilot gets scaled on
# nothing.
MIN_DENOMINATOR = 30

_API = _ROOT / "api"


def _read_json(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — a missing input is a normal state
        return None


def _rate(numerator: Optional[float],
          denominator: Optional[float]) -> Optional[float]:
    """Percentage, or None when the sample is too small to mean anything."""
    if numerator is None or denominator is None:
        return None
    if denominator < MIN_DENOMINATOR or denominator <= 0:
        return None
    return round(100.0 * float(numerator) / float(denominator), 3)


# ---------------------------------------------------------------------------
# Stage 1 — REACH
# ---------------------------------------------------------------------------

def _reach(yt: Optional[dict], op3: Optional[dict],
           window_days: int) -> Dict[str, Any]:
    """Views and downloads, split by the surface that produced them."""
    out: Dict[str, Any] = {
        "configured": bool(yt) or bool(op3),
        "youtube_fetched_at": (yt or {}).get("generated"),
        "op3_fetched_at": (op3 or {}).get("fetched_at"),
        "by_show": {},
        "by_channel": {},
        "totals": {"youtube_views": 0, "podcast_downloads": 0,
                   "subscribers_gained": 0},
    }
    cutoff = (dt.date.today() - dt.timedelta(days=window_days)).isoformat()

    per_show: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {"youtube_views": 0, "youtube_videos": 0,
                 "subscribers_gained": 0, "podcast_downloads_30d": None,
                 "by_channel": defaultdict(
                     lambda: {"views": 0, "videos": 0,
                              "subscribers_gained": 0})})

    for _dir, block in ((yt or {}).get("shows") or {}).items():
        for video in (block or {}).get("videos") or []:
            if (video.get("published") or "") < cutoff:
                continue
            # Nov 3 2026: an RSS-ingested copy (kind ``rss_copy``) carries the
            # feed's description, not a funnel link; it is not a stage here.
            if (video.get("kind") or "") == "rss_copy":
                continue
            slug = video.get("show_slug") or _dir
            channel = (video.get("channel") or "en").lower()
            views = int(video.get("views") or 0)
            gained = int(video.get("subscribers_gained") or 0)
            row = per_show[slug]
            row["youtube_views"] += views
            row["youtube_videos"] += 1
            row["subscribers_gained"] += gained
            ch = row["by_channel"][channel]
            ch["views"] += views
            ch["videos"] += 1
            ch["subscribers_gained"] += gained

    for slug, block in (((op3 or {}).get("shows")) or {}).items():
        per_show[slug]["podcast_downloads_30d"] = (
            (block or {}).get("downloads_30d")
        )

    by_channel: Dict[str, Dict[str, int]] = defaultdict(
        lambda: {"views": 0, "videos": 0, "subscribers_gained": 0})
    for slug, row in per_show.items():
        row["by_channel"] = {k: dict(v) for k, v in row["by_channel"].items()}
        for channel, ch in row["by_channel"].items():
            by_channel[channel]["views"] += ch["views"]
            by_channel[channel]["videos"] += ch["videos"]
            by_channel[channel]["subscribers_gained"] += \
                ch["subscribers_gained"]
        out["totals"]["youtube_views"] += row["youtube_views"]
        out["totals"]["subscribers_gained"] += row["subscribers_gained"]
        if isinstance(row["podcast_downloads_30d"], int):
            out["totals"]["podcast_downloads"] += row["podcast_downloads_30d"]

    out["by_show"] = {k: dict(v) for k, v in sorted(per_show.items())}
    out["by_channel"] = {k: dict(v) for k, v in sorted(by_channel.items())}
    return out


# ---------------------------------------------------------------------------
# Stage 2 + 3 — CLICK / VISIT
# ---------------------------------------------------------------------------

def _clicks(ga4: Optional[dict]) -> Dict[str, Any]:
    """GA4 sessions, attributed back to the asset that earned them."""
    # `configured` means "this stage was actually measured". A
    # ga4_stats.json written before the campaign report existed has no
    # `campaigns` key at all — reporting that as a configured stage with
    # zero sessions would claim the funnel is dead when it has simply not
    # been read yet.
    out: Dict[str, Any] = {
        "configured": isinstance((ga4 or {}).get("campaigns"), list),
        "fetched_at": (ga4 or {}).get("fetched_at"),
        "window_days": (ga4 or {}).get("days"),
        "by_show": {},
        "by_channel": {},
        "by_campaign": {},
        "by_variant": {},
        # Nov 3 2026: sessions per campaign KIND, so the email has a funnel
        # row (``email``) and a paid click (``ad``) is countable apart from
        # the Shorts — until now every kind landed under channel ``en``.
        "by_kind": {},
        # ``null`` until the stage is measured; then the email's own row.
        "email": None,
        "totals": {"sessions": 0, "engaged_sessions": 0},
        # Everything GA4 reported that is NOT one of our campaigns —
        # organic search, direct, referrals, and any surface we have not
        # instrumented yet. Kept visible so the report never implies it
        # can see all of the traffic.
        "unattributed": {"sessions": 0, "top_sources": []},
    }
    if not out["configured"]:
        return out

    per_show: Dict[str, Dict[str, int]] = defaultdict(
        lambda: {"sessions": 0, "engaged_sessions": 0})
    per_channel: Dict[str, Dict[str, int]] = defaultdict(
        lambda: {"sessions": 0, "engaged_sessions": 0})
    per_variant: Dict[str, Dict[str, int]] = defaultdict(
        lambda: {"sessions": 0, "engaged_sessions": 0, "campaigns": 0})
    per_campaign: Dict[str, Dict[str, Any]] = {}
    per_kind: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {"sessions": 0, "engaged_sessions": 0, "_names": set()})
    other: Dict[str, int] = defaultdict(int)

    for row in (ga4.get("campaigns") or []):
        sessions = int(row.get("sessions") or 0)
        engaged = int(row.get("engagedSessions") or 0)
        out["totals"]["sessions"] += sessions
        out["totals"]["engaged_sessions"] += engaged

        name = (row.get("sessionCampaignName") or "").strip()
        parsed = F.parse_campaign_id(name)
        if parsed is None:
            out["unattributed"]["sessions"] += sessions
            source = (row.get("sessionSource") or "(none)").strip()
            medium = (row.get("sessionMedium") or "(none)").strip()
            other[f"{source} / {medium}"] += sessions
            continue

        per_show[parsed.show]["sessions"] += sessions
        per_show[parsed.show]["engaged_sessions"] += engaged
        per_channel[parsed.channel]["sessions"] += sessions
        per_channel[parsed.channel]["engaged_sessions"] += engaged
        per_kind[parsed.kind]["sessions"] += sessions
        per_kind[parsed.kind]["engaged_sessions"] += engaged
        per_kind[parsed.kind]["_names"].add(name)
        if parsed.variant:
            v = per_variant[parsed.variant]
            v["sessions"] += sessions
            v["engaged_sessions"] += engaged
            v["campaigns"] += 1
        entry = per_campaign.setdefault(name, {
            **parsed.as_dict(), "sessions": 0, "engaged_sessions": 0,
        })
        entry["sessions"] += sessions
        entry["engaged_sessions"] += engaged

    # Sessions our campaign ids actually explain. Kept separate from the
    # raw total: "totals.sessions" includes organic/(not set) rows, and
    # presenting it as funnel clicks was the one flattering number in an
    # otherwise honest report.
    out["totals"]["attributed_sessions"] = (
        out["totals"]["sessions"] - out["unattributed"]["sessions"]
    )
    out["by_show"] = {k: dict(v) for k, v in sorted(per_show.items())}
    out["by_channel"] = {k: dict(v) for k, v in sorted(per_channel.items())}
    out["by_variant"] = {k: dict(v) for k, v in sorted(per_variant.items())}
    out["by_kind"] = {
        k: {"sessions": v["sessions"], "engaged_sessions": v["engaged_sessions"],
            "campaigns": len(v["_names"])}
        for k, v in sorted(per_kind.items())
    }
    # The email's funnel row. A measured zero is a zero (the stage was read
    # and no email campaign earned a session); only an unread stage is null.
    email = out["by_kind"].get("email") or {"sessions": 0,
                                            "engaged_sessions": 0,
                                            "campaigns": 0}
    out["email"] = {
        "sessions_28d": email["sessions"],
        "engaged_sessions_28d": email["engaged_sessions"],
        "campaigns": email["campaigns"],
        "window_days": out["window_days"],
    }
    out["by_campaign"] = dict(sorted(
        per_campaign.items(),
        key=lambda kv: kv[1]["sessions"], reverse=True)[:100])
    out["unattributed"]["top_sources"] = [
        {"source_medium": k, "sessions": v}
        for k, v in sorted(other.items(), key=lambda kv: -kv[1])[:10]
    ]
    return out


def _site_sessions(ga4: Optional[dict]) -> Dict[str, Any]:
    """The site's session count as a number of READERS (Nov 3 2026).

    ``fetch_ga4_stats`` names the landing pages whose sessions are not
    readers (``landing_anomalies``: >= 50 sessions and a bounce >= 95% or a
    mean engagement under 3 s — the untagged ad campaign that put 492
    sub-10 s sessions on /personal-interest.html) and totals the rest as
    ``sessions_excluding_anomalies``. This block carries BOTH numbers and
    the sentence that explains the gap; the exclusion is a judgement rule
    and is printed, never applied silently. ``None`` where the breakdown
    report was not read — "492 raw, anomalies unread" is not "492 readers".
    """
    totals = (ga4 or {}).get("totals") or {}
    raw = totals.get("sessions")
    anomalies = (ga4 or {}).get("landing_anomalies")
    out: Dict[str, Any] = {
        "configured": raw is not None,
        "sessions_raw": raw,
        "engaged_sessions_raw": totals.get("engaged_sessions"),
        "anomalous_sessions": None,
        "anomalous_landings": None,
        "sessions": None,
        "exclusion": None,
        "anomalies": None,
    }
    if raw is None or not isinstance(anomalies, list):
        return out
    excluded = sum(int(a.get("sessions") or 0) for a in anomalies)
    out["anomalous_sessions"] = excluded
    out["anomalous_landings"] = len(anomalies)
    out["sessions"] = totals.get("sessions_excluding_anomalies")
    if out["sessions"] is None:
        out["sessions"] = max(0, int(raw) - excluded)
    out["exclusion"] = totals.get("anomaly_exclusion")
    out["anomalies"] = [
        {k: a.get(k) for k in ("path", "sessions", "engaged_sessions",
                                "bounce_rate", "mean_engagement_s", "reasons",
                                "channels", "devices", "countries")}
        for a in anomalies[:10]
    ]
    return out


def _visits(ga4: Optional[dict], destinations: Dict[str, str]) -> Dict[str, Any]:
    """Sessions that landed on a configured funnel destination."""
    out: Dict[str, Any] = {
        "configured": isinstance((ga4 or {}).get("landing_pages"), list),
        "by_destination": {},
        # ``sessions`` is the readers' count: a destination the fetcher
        # names as an anomalous landing is kept in ``sessions_raw`` and
        # flagged on its row, never counted as a visit (Nov 3 2026).
        "totals": {"sessions": 0, "sessions_raw": 0,
                   "excluded_sessions": None, "exclusion": None},
    }
    # The site-wide readers' number and the printed exclusion ride on every
    # answer, like the engagement counts below.
    out["site"] = _site_sessions(ga4)
    # Oct 28 2026: the on-site engagement counts are their own report and
    # say for themselves whether it was read; they ride on every answer, so
    # a consumer never meets a missing key when the landing report is absent.
    out["upsell_clicks"] = _upsell_clicks(ga4)
    out["soft_personal_submits"] = _soft_personal_submits(ga4)
    out["episode_plays"] = _episode_plays(ga4)
    out["directory_clicks"] = _directory_clicks(ga4)
    out["personal_sample_plays"] = _sample_plays(ga4)
    out["checkout_starts"] = _checkout_starts(ga4)
    out["youtube_watch_clicks"] = _site_event_counts(ga4, "watch_on_youtube")
    out["app"] = _app_installs(ga4)
    if not out["configured"]:
        return out
    wanted = {}
    for key, url in destinations.items():
        from urllib.parse import urlparse
        path = urlparse(url).path or "/"
        wanted.setdefault(path, []).append(key)

    anomalies = ga4.get("landing_anomalies")
    anomalous_paths = (
        {str(a.get("path") or ""): a for a in anomalies}
        if isinstance(anomalies, list) else None)
    if anomalous_paths is not None:
        out["totals"]["excluded_sessions"] = 0

    agg: Dict[str, Dict[str, Any]] = {}
    for row in (ga4.get("landing_pages") or []):
        raw = (row.get("landingPagePlusQueryString") or "")
        path = raw.split("?", 1)[0] or "/"
        keys = wanted.get(path)
        if not keys:
            continue
        sessions = int(row.get("sessions") or 0)
        anomalous = bool(anomalous_paths) and path in anomalous_paths
        for key in keys:
            entry = agg.setdefault(key, {
                "path": path, "sessions": 0, "sessions_raw": 0, "users": 0,
                "anomalous": False,
            })
            entry["sessions_raw"] += sessions
            entry["users"] += int(row.get("activeUsers") or 0)
            if anomalous:
                entry["anomalous"] = True
                entry["anomaly_reasons"] = anomalous_paths[path].get("reasons")
            else:
                entry["sessions"] += sessions
        out["totals"]["sessions_raw"] += sessions
        if anomalous:
            out["totals"]["excluded_sessions"] += sessions
        else:
            out["totals"]["sessions"] += sessions
    excluded = out["totals"]["excluded_sessions"]
    if excluded:
        landings = sum(1 for e in agg.values() if e["anomalous"])
        out["totals"]["exclusion"] = (
            f"{excluded:,} sessions on {landings} anomalous funnel landing"
            f"{'' if landings == 1 else 's'} excluded")
    elif excluded == 0:
        out["totals"]["exclusion"] = "no anomalous funnel landings"
    out["by_destination"] = dict(sorted(agg.items()))
    return out


def _site_event_counts(ga4: Optional[dict], event_name: str) -> Dict[str, Any]:
    """One engagement event's count by page, from the GA4 ``site_events``
    report. ``null`` when the report could not be read, ``0`` when it was
    read and nobody fired it — the same rule the rest of this file follows.
    Never folded into the capture stage: an engagement is not a subscriber.
    """
    rows = (ga4 or {}).get("site_events")
    if not isinstance(rows, list):
        return {"configured": False, "total": None, "by_page": {}}
    by_page: Dict[str, int] = {}
    total = 0
    for row in rows:
        if (row.get("eventName") or "") != event_name:
            continue
        count = int(row.get("eventCount") or 0)
        page = row.get("pagePath") or "(unknown)"
        by_page[page] = by_page.get(page, 0) + count
        total += count
    return {
        "configured": True,
        "total": total,
        "by_page": dict(sorted(by_page.items(), key=lambda kv: -kv[1])),
    }


def _app_installs(ga4: Optional[dict]) -> Dict[str, Any]:
    """The web app's installs, and the offer sheet's presses beside them
    (Dec 8 2026).

    ``installed`` is the browser's own ``appinstalled`` (nn-app.js sends
    ``app_installed``), counted like every other engagement event: null
    when the report was not read, 0 when it was read and nobody installed.
    ``sheet`` is the offer sheet by action from ``app_sheet_summary`` — null
    while the ``action`` parameter is not registered on the property, never
    zeros, because the event count alone cannot tell an install press from a
    sheet that was only shown (the markets-mira-app-2026-10-29 readout).
    """
    installed = _site_event_counts(ga4, "app_installed")
    opens = _site_event_counts(ga4, "app_open")
    sheet_events = _site_event_counts(ga4, "app_sheet")
    summary = (ga4 or {}).get("app_sheet_summary")
    sheet = dict(summary) if isinstance(summary, dict) else None
    return {
        "installed": installed.get("total"),
        "installed_by_page": installed.get("by_page") or {},
        "opens": opens.get("total"),
        "sheet_events": sheet_events.get("total"),
        "sheet": sheet,
        "sheet_install_presses": (sheet or {}).get("install") if sheet else None,
        "sheet_shown": (sheet or {}).get("shown") if sheet else None,
    }


def _upsell_clicks(ga4: Optional[dict]) -> Dict[str, Any]:
    """Clicks on an on-site Personal upsell CTA, by page.

    Deliberately not folded into the capture stage: a click on "make this
    yours" is intent toward the PAID product, and adding it to subscriber
    counts would report an intention as a conversion.
    """
    return _site_event_counts(ga4, "select_personal_upsell")


def _soft_personal_submits(ga4: Optional[dict]) -> Dict[str, Any]:
    """Successful Soft Personal interest submits (tips/reminder, no charge).

    Distinct from ``newsletter_signup`` / gallery subscribe / paid join.
    Never folded into capture: Soft is not a newsletter conversion.
    """
    return _site_event_counts(ga4, "soft_personal_interest_submit")


def _episode_plays(ga4: Optional[dict]) -> Dict[str, Any]:
    """First plays of an episode player, by page (``assets/js/tracking.js``
    has sent ``episode_play`` since June 2026; until Oct 28 2026 the fetcher
    never asked for it, so whether a visitor ever pressed play was
    unmeasured on every page)."""
    return _site_event_counts(ga4, "episode_play")


def _directory_clicks(ga4: Optional[dict]) -> Dict[str, Any]:
    """Clicks out to Apple Podcasts / Spotify / an RSS feed, by page
    (``subscribe_click``, sent by tracking.js and read since Oct 28 2026)."""
    return _site_event_counts(ga4, "subscribe_click")


def _sample_plays(ga4: Optional[dict]) -> Dict[str, Any]:
    """Plays of the Nerra Personal sample edition, by page."""
    return _site_event_counts(ga4, "play_personal_sample")


def _checkout_starts(ga4: Optional[dict]) -> Dict[str, Any]:
    """Clicks on a Personal Payment Link, by page — intent to pay, never a
    member (members are counted in api/member_metrics.json)."""
    return _site_event_counts(ga4, "begin_checkout")


# ---------------------------------------------------------------------------
# Stage 4 — CAPTURE
# ---------------------------------------------------------------------------

def _first_touch_breakdown(ft: Optional[dict]) -> Dict[str, Any]:
    """Subscribers by the FIRST visit that brought them (Dec 1 2026).

    ``api/buttondown_stats.json``'s ``first_touch_counts`` holds raw
    first-touch campaign and source strings per subscriber. Here each
    ``nn-...`` campaign is parsed (``engine.funnel.parse_campaign_id``, the
    same inverse the GA4 rows use) into the show and the kind of asset
    (``short`` / ``long`` / ``episode`` ...) that earned the subscriber, and
    a Nerra Daily signup link (variant ``email``) is counted on its own.
    ``None`` (unread), never ``{}``, when the stats carry no first touch, so
    an unread night is not a night with no signups. Subscribers from before
    first touch existed are ``(none)``.
    """
    if not isinstance(ft, dict):
        return {"first_touch_by_source": None, "first_touch_by_show": None,
                "first_touch_by_kind": None, "first_touch_signup_links": None}
    by_show: Dict[str, int] = {}
    by_kind: Dict[str, int] = {}
    signup_links = 0
    for camp, n in (ft.get("campaign") or {}).items():
        n = int(n or 0)
        parsed = F.parse_campaign_id(camp)
        if parsed is None:
            key = "(none)" if camp == "(none)" else "other"
            by_show[key] = by_show.get(key, 0) + n
            by_kind[key] = by_kind.get(key, 0) + n
            continue
        by_show[parsed.show] = by_show.get(parsed.show, 0) + n
        by_kind[parsed.kind] = by_kind.get(parsed.kind, 0) + n
        if parsed.variant == F.SIGNUP_VARIANT:
            signup_links += n
    return {
        "first_touch_by_source": dict(ft.get("source") or {}),
        "first_touch_by_show": dict(sorted(by_show.items(), key=lambda kv: -kv[1])),
        "first_touch_by_kind": dict(sorted(by_kind.items(), key=lambda kv: -kv[1])),
        "first_touch_signup_links": signup_links,
    }


def _captures(bd: Optional[dict], ga4: Optional[dict]) -> Dict[str, Any]:
    """Subscribers, split by the list they joined and the surface that
    sent them."""
    # Buttondown's total alone cannot attribute anything; the stage is
    # only "configured" once the per-tag breakdown is present.
    out: Dict[str, Any] = {
        "configured": isinstance((bd or {}).get("tag_counts"), dict),
        "total_configured": bool(bd),
        "fetched_at": (bd or {}).get("fetched_at"),
        "total_subscribers": (bd or {}).get("subscriber_count"),
        "by_list": (bd or {}).get("tag_counts"),
        "by_source": {},
        # Signup EVENTS from GA4 (windowed, attributable to a campaign)
        # next to Buttondown's all-time subscriber counts. They answer
        # different questions and are deliberately not added together.
        "signup_events_by_campaign": {},
        "signup_events_total": None,
    }
    for tag, count in ((bd or {}).get("source_counts") or {}).items():
        source = F.source_from_tag(tag)
        if source:
            out["by_source"][source] = count
    out.update(_first_touch_breakdown((bd or {}).get("first_touch_counts")))

    events: Dict[str, int] = {}
    total = 0
    have_report = isinstance((ga4 or {}).get("conversions"), list)
    for row in ((ga4 or {}).get("conversions") or []):
        count = int(row.get("eventCount") or 0)
        name = (row.get("sessionCampaignName") or "(direct)").strip()
        events[name] = events.get(name, 0) + count
        total += count
    if have_report:
        out["signup_events_by_campaign"] = dict(sorted(
            events.items(), key=lambda kv: -kv[1])[:50])
        out["signup_events_total"] = total
    return out


# ---------------------------------------------------------------------------
# Pilots
# ---------------------------------------------------------------------------


def _first_party(lc: Optional[dict], window_days: int,
                 today: Optional[dt.date] = None) -> Dict[str, Any]:
    """First-party landing and signup counts (Dec 8 2026).

    GA4's click stage cannot see a first visit that never accepted
    analytics cookies, which is every newcomer from a YouTube description
    or a podcast note. The gallery Worker counts those landings, and each
    new subscriber under their first touch, with no cookie or identifier
    (``scripts/fetch_land_counts.py``). Read over the funnel's own window.
    ``configured`` is False until the Worker answers: unmeasured, never 0.
    """
    if not lc:
        return {"configured": False,
                "reason": "api/land_counts.json missing (Worker /api/land-counts not deployed or no token)"}
    today = today or dt.datetime.now(dt.timezone.utc).date()
    start = today - dt.timedelta(days=window_days - 1)

    def window(by_day: Dict[str, Dict[str, int]]) -> Dict[str, int]:
        out: Dict[str, int] = defaultdict(int)
        for day, counts in (by_day or {}).items():
            try:
                d = dt.date.fromisoformat(day)
            except ValueError:
                continue
            if d < start or d > today:
                continue
            for key, n in (counts or {}).items():
                if isinstance(n, int) and n > 0:
                    out[key] += n
        return dict(out)

    landings = window(lc.get("landings_by_day") or {})
    signups = window(lc.get("signups_by_day") or {})

    def surface(key: str) -> str:
        """``email/long/comment``, ``spoken:/nerra-daily``, ``cross``..."""
        if key.startswith("spoken:"):
            return key
        campaign, _, placement = key.partition("~")
        parsed = F.parse_campaign_id(campaign)
        if parsed is None:
            return "cross" if "_x_" in campaign else "other"
        return "/".join(p for p in (parsed.variant or "-", parsed.kind, placement) if p)

    by_surface: Dict[str, Dict[str, int]] = defaultdict(lambda: {"landings": 0, "signups": 0})
    by_show: Dict[str, Dict[str, int]] = defaultdict(lambda: {"landings": 0, "signups": 0})
    for field, counts in (("landings", landings), ("signups", signups)):
        for key, n in counts.items():
            by_surface[surface(key)][field] += n
            parsed = F.parse_campaign_id(key.partition("~")[0])
            if parsed is not None:
                by_show[parsed.show][field] += n

    def is_email_ask(key: str) -> bool:
        parsed = F.parse_campaign_id(key.partition("~")[0])
        return parsed is not None and parsed.variant == F.SIGNUP_VARIANT

    email_landings = sum(n for k, n in landings.items() if is_email_ask(k))
    email_signups = sum(n for k, n in signups.items() if is_email_ask(k))
    started = min((d for d in list((lc.get("landings_by_day") or {}).keys())
                   + list((lc.get("signups_by_day") or {}).keys())), default=None)
    return {
        "configured": True,
        "fetched_at": lc.get("fetched_at"),
        "window_days": window_days,
        "first_counted_day": started,
        "landings_total": sum(landings.values()),
        "signups_total": sum(signups.values()),
        "email_ask": {
            "landings": email_landings,
            "signups": email_signups,
            "landing_to_signup_pct": _rate(email_signups, email_landings or None),
        },
        "by_surface": dict(sorted(by_surface.items(), key=lambda kv: -kv[1]["landings"])),
        "by_show": dict(sorted(by_show.items(), key=lambda kv: -kv[1]["landings"])),
        "by_key": {
            "landings": dict(sorted(landings.items(), key=lambda kv: -kv[1])[:50]),
            "signups": dict(sorted(signups.items(), key=lambda kv: -kv[1])[:50]),
        },
    }


def _show_funnel_configs() -> Dict[str, Any]:
    """Every show's funnel destinations + capture tag, from the YAMLs."""
    import yaml

    out: Dict[str, Any] = {}
    for path in sorted((_ROOT / "shows").glob("*.yaml")):
        if path.stem.startswith("_") or path.stem in (
                "pronunciation_map", "network_meta", "translation_overrides"):
            continue
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except Exception:  # noqa: BLE001
            continue
        cfg = data.get("funnel") or {}
        dests = cfg.get("destinations") or {}
        if not dests and not cfg.get("capture_tag"):
            continue
        out[path.stem] = {
            "destinations": dests,
            "capture_tag": (cfg.get("capture_tag") or "").strip(),
        }
    return out


def _pilots(show_funnels: Dict[str, Any], reach: Dict[str, Any],
            clicks: Dict[str, Any], visits: Dict[str, Any],
            captures: Dict[str, Any]) -> Dict[str, Any]:
    """One end-to-end row per configured pilot.

    A pilot is any show that declares a per-channel destination — today
    that is the RU SpaceX pilot, and the shape generalises to the next
    one without a code change.
    """
    out: Dict[str, Any] = {}
    for slug, cfg in show_funnels.items():
        for channel, url in (cfg.get("destinations") or {}).items():
            if channel == "default":
                continue
            key = f"{slug}-{channel}"
            ch_reach = ((reach.get("by_show") or {}).get(slug) or {}) \
                .get("by_channel", {}).get(channel, {})
            views = ch_reach.get("views")
            sessions = ((clicks.get("by_channel") or {})
                        .get(channel, {}).get("sessions"))
            # Show sessions scoped to THIS pilot's channel: by_show[slug]
            # sums the show's campaigns across ALL channels, so once EN
            # spacex campaign traffic exists it would inflate the RU
            # pilot's click-through. by_campaign rows carry the parsed
            # show+channel, so the scoped sum costs nothing extra.
            show_sessions = ((clicks.get("by_show") or {})
                             .get(slug, {}).get("sessions"))
            pilot_sessions = None
            if isinstance(clicks.get("by_campaign"), dict):
                matched = [
                    int(row.get("sessions") or 0)
                    for row in clicks["by_campaign"].values()
                    if row.get("show") == slug
                    and row.get("channel") == channel
                ]
                pilot_sessions = sum(matched) if matched else 0
            landed = ((visits.get("by_destination") or {})
                      .get(key, {}).get("sessions"))
            tag = cfg.get("capture_tag")
            subscribers = ((captures.get("by_list") or {}) or {}).get(tag)
            # Windowed signup EVENTS attributable to this pilot's
            # campaigns — same window as `landed`, so the rate compares
            # like with like. The all-time Buttondown tag count stays in
            # the stages block as the cumulative truth, but dividing it
            # by a windowed session count drifts upward forever (and past
            # 100%), so it no longer feeds a rate.
            pilot_signups = None
            events = captures.get("signup_events_by_campaign")
            if isinstance(events, dict) and captures.get(
                    "signup_events_total") is not None:
                import engine.funnel as _F
                total_ev = 0
                for name, count in events.items():
                    parsed_ev = _F.parse_campaign_id(str(name))
                    if (parsed_ev is not None
                            and parsed_ev.show == slug
                            and parsed_ev.channel == channel):
                        total_ev += int(count or 0)
                pilot_signups = total_ev

            out[key] = {
                "show": slug,
                "channel": channel,
                "destination": url,
                "capture_tag": tag,
                "stages": {
                    "reach_views": views,
                    "clicks_sessions": show_sessions,
                    "visits_sessions": landed,
                    "captures_subscribers": subscribers,
                },
                "rates": {
                    # Reach -> click is the number this pilot exists to
                    # move: how many of the people who watched came.
                    # Channel-scoped sessions over channel-scoped reach.
                    "click_through_pct": _rate(pilot_sessions, views),
                    # Windowed signups over windowed landings.
                    "capture_pct": _rate(pilot_signups, landed),
                },
                "channel_sessions": sessions,
                "show_sessions_all_channels": show_sessions,
            }
    return out


# ---------------------------------------------------------------------------
# Stage 5 — PAY (Dec 1 2026)
# ---------------------------------------------------------------------------

def _pay(members: Optional[dict], ga4: Optional[dict]) -> Dict[str, Any]:
    """Paying members and what brought them (Planetterrian convention
    lifecycle stage ``pay``).

    Read from ``api/member_metrics.json`` (``scripts/build_member_metrics.py``,
    counts only). ``by_first_touch_show`` parses each first-touch campaign
    with :func:`engine.funnel.parse_campaign_id`, the same inverse the click
    stage uses, so a membership is credited to the show and asset that first
    brought the member; ``by_last_touch_variant`` names the link that opened
    the checkout page (``personal`` = the Nerra Daily email's card,
    ``welcome_d7`` = the welcome series). Members who paid before checkout
    attribution existed are ``(before capture)``, never direct. Null, never
    0, when the file or the breakdown was not read.
    """
    out: Dict[str, Any] = {
        "configured": False,
        "paid_active_total": None,
        "mrr_usd": None,
        "trialing": None,
        "acquisition_configured": False,
        "by_first_touch_source": None,
        "by_first_touch_show": None,
        "by_last_touch_variant": None,
        "by_checkout_page": None,
        # Intent beside the outcome: Payment Link clicks in the GA4 window.
        "checkout_starts": _checkout_starts(ga4).get("total"),
    }
    if not isinstance(members, dict) or not members.get("configured"):
        return out
    out["configured"] = members.get("paid_active_total") is not None
    out["paid_active_total"] = members.get("paid_active_total")
    out["mrr_usd"] = members.get("mrr_usd")
    out["trialing"] = members.get("trialing")
    acq = members.get("acquisition")
    if not isinstance(acq, dict):
        return out
    out["acquisition_configured"] = True
    out["by_first_touch_source"] = dict(acq.get("by_first_touch_source") or {})
    out["by_checkout_page"] = dict(acq.get("by_checkout_page") or {})

    def _by(counts: Dict[str, Any], field: str) -> Dict[str, int]:
        agg: Dict[str, int] = {}
        for camp, n in (counts or {}).items():
            parsed = F.parse_campaign_id(str(camp))
            if parsed is not None:
                key = getattr(parsed, field) or "(no variant)"
            elif camp in ("(none)", "(before capture)"):
                key = camp
            else:
                key = "other"
            agg[key] = agg.get(key, 0) + int(n or 0)
        return dict(sorted(agg.items(), key=lambda kv: (-kv[1], kv[0])))

    out["by_first_touch_show"] = _by(acq.get("by_first_touch_campaign") or {}, "show")
    out["by_last_touch_variant"] = _by(acq.get("by_last_touch_campaign") or {}, "variant")
    return out


# ---------------------------------------------------------------------------

def build(window_days: int = 30) -> Dict[str, Any]:
    yt = _read_json(_API / "youtube_stats.json")
    op3 = _read_json(_API / "op3_stats.json")
    ga4 = _read_json(_API / "ga4_stats.json")
    bd = _read_json(_API / "buttondown_stats.json")

    show_funnels = _show_funnel_configs()
    destinations: Dict[str, str] = {}
    for slug, cfg in show_funnels.items():
        for channel, url in (cfg.get("destinations") or {}).items():
            destinations[f"{slug}-{channel}"] = url

    reach = _reach(yt, op3, window_days)
    clicks = _clicks(ga4)
    visits = _visits(ga4, destinations)
    captures = _captures(bd, ga4)
    pay = _pay(_read_json(_API / "member_metrics.json"), ga4)
    # Dec 8 2026: the consent-independent counts ride beside GA4's, never
    # merged into its totals (they count different things).
    first_party = _first_party(_read_json(_API / "land_counts.json"), window_days)
    clicks["first_party"] = first_party
    captures["first_party_signups"] = {
        "configured": first_party.get("configured", False),
        "total": first_party.get("signups_total"),
        "email_ask": (first_party.get("email_ask") or {}).get("signups"),
    }

    # Null-vs-0 rule applied precisely: only an UNMEASURED input (or a
    # denominator below the floor) yields null — a measured zero in the
    # NUMERATOR is a real rate of 0. The previous `x or None` on the
    # numerators made 0% coverage (the honest launch state: campaigns
    # exist, none parse yet) unrepresentable — it rendered as "not
    # measured", the exact inversion the honesty rules forbid.
    _clicks_measured = bool(clicks.get("configured"))
    _attributed = (
        clicks["totals"]["attributed_sessions"] if _clicks_measured else None
    )
    network_rates = {
        # Attributed sessions only: dividing ALL site sessions (organic
        # included) by YouTube views flattered the funnel.
        "reach_to_click_pct": _rate(
            _attributed,
            reach["totals"]["youtube_views"] or None),
        "visit_to_capture_pct": _rate(
            captures.get("signup_events_total"),
            visits["totals"]["sessions"] or None),
        # How much of GA4's traffic our campaign ids can explain. A low
        # number here means the funnel report is describing a minority of
        # reality and should be read as such.
        "attribution_coverage_pct": _rate(
            _attributed,
            clicks["totals"]["sessions"] if _clicks_measured else None),
    }

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(
            timespec="seconds"),
        "window_days": window_days,
        "min_denominator": MIN_DENOMINATOR,
        "stages": {
            "reach": reach,
            "click": clicks,
            "visit": visits,
            "capture": captures,
            "pay": pay,
        },
        "network_rates": network_rates,
        "pilots": _pilots(show_funnels, reach, clicks, visits, captures),
        "notes": [
            "Rates are null until the denominator reaches "
            f"{MIN_DENOMINATOR}; a small sample is reported as unknown, "
            "not as a percentage.",
            "A stage with configured=false was never measured — read it "
            "as unknown, not as zero.",
        ],
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(_API / "funnel.json"))
    parser.add_argument("--window-days", type=int, default=30)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    data = build(window_days=args.window_days)
    if args.dry_run:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    stages = data["stages"]
    missing = [name for name, block in stages.items()
               if not block.get("configured")]
    log.info("wrote %s (reach=%s views, click=%s sessions, capture=%s subs)",
             out, stages["reach"]["totals"]["youtube_views"],
             stages["click"]["totals"]["sessions"],
             stages["capture"].get("total_subscribers"))
    site = (stages["visit"].get("site") or {})
    if site.get("exclusion"):
        # The exclusion is printed wherever the number is: a judgement rule
        # that moves the headline by half is never applied silently.
        log.info("site sessions: %s raw -> %s readers (%s)",
                 site.get("sessions_raw"), site.get("sessions"),
                 site["exclusion"])
    elif site.get("configured"):
        log.info("site sessions: %s raw; landing anomalies not read "
                 "(readers' count null)", site.get("sessions_raw"))
    if missing:
        log.warning("::warning::funnel stages with no data source: %s — "
                    "those stages report null, not zero", ", ".join(missing))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
