#!/usr/bin/env python3
"""Fetch GA4 website analytics into ``api/ga4_stats.json``.

Closes the last first-party loop in the audience picture: the site has
carried GA4 (property 533581233, tag G-6PWJCVQQ7B — see
``generate_html.py``) since launch, but nothing ever read the data back
into the repo. This script pulls a compact 28-day summary via the
official GA4 Data API so ``scripts/generate_dashboard.py`` (and any
human or AI reading ``api/``) can see site traffic next to podcast
downloads, YouTube subs, and newsletter counts.

Auth: a Google Cloud service account with the *Viewer* role granted on
the GA4 property (GA Admin → Property access management → add the
service-account email). The full JSON key lives in the
``GA4_SERVICE_ACCOUNT_JSON`` secret. No new dependencies — uses the
``google-auth`` stack already required by the YouTube pipeline, talking
REST to ``analyticsdata.googleapis.com``.

Clean no-op when ``GA4_SERVICE_ACCOUNT_JSON`` is unset: logs one line,
exits 0, leaves any previously committed output untouched — same
convention as every other optional integration in this repo.

Usage::

    python scripts/fetch_ga4_stats.py                # write api/ga4_stats.json
    python scripts/fetch_ga4_stats.py --dry-run      # print, write nothing
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("fetch_ga4_stats")

DEFAULT_PROPERTY_ID = "533581233"  # Nerra Network GA4 (see generate_html.py)
API = "https://analyticsdata.googleapis.com/v1beta"
SCOPES = ["https://www.googleapis.com/auth/analytics.readonly"]

# The two event vocabularies this fetcher reads, named because an event a
# template fires is not a metric until it is listed here — the same class as
# `grok_image_px_max` and `caption_track_uploaded`, which were set on a result
# for months and recorded nothing. Add the event here when you add the gtag
# call, or it fires into GA4 and is never read back.
#
# They are deliberately SEPARATE reports, not one wider filter.
# ``build_funnel._captures()`` sums every row of ``conversions`` into
# ``signup_events_total``, so an engagement event in that list would silently
# inflate the number of people who subscribed.
# Oct 11 2026: gallery_subscribe added — the gallery's email gate has fired
# it since Phase 3 and nothing read it. footer-subscribe.js now fires
# newsletter_signup on every first-party form's success.
CONVERSION_EVENTS = ["newsletter_signup", "generate_lead", "gallery_subscribe"]
# Soft Personal interest submit is INTENT toward tips/reminder (no charge),
# never a newsletter conversion — keep it out of CONVERSION_EVENTS so
# build_funnel._captures() does not count Soft as a subscriber signup.
# Oct 18 2026: the homepage Shorts reel (assets/js/shorts-reel.js) fires
# play_short when its in-page player starts a Short and select_short_show
# when a visitor follows a Short to its show page — the reel's discovery
# outcome; play_short_unavailable when YouTube refuses to play one embedded
# (the player then offers "Watch on YouTube"). Engagement, never a capture.
# Oct 28 2026: episode_play (first play of any episode player) and
# subscribe_click (out to Apple / Spotify / RSS) have been sent by
# assets/js/tracking.js since June 2026 and were never asked for, so
# whether a visitor listened was unmeasured everywhere — the fifth "a result
# key is not a metric" instance. play_personal_sample is the Personal sample
# edition's player (join + personal-interest pages); begin_checkout is a
# click on a Personal Payment Link (intent, never a member — the member count
# is api/member_metrics.json). watch_on_youtube is a click from the site to
# an episode's video (the blog's Watch button and any other YouTube link).
ENGAGEMENT_EVENTS = ["select_personal_upsell", "soft_personal_interest_submit",
                     "play_short", "select_short_show", "play_short_unavailable",
                     "episode_play", "subscribe_click", "play_personal_sample",
                     "begin_checkout", "watch_on_youtube",
                     # Oct 28 2026: the web app (assets/js/nn-player.js,
                     # nn-app.js, for-you.js, join.html, add.html).
                     "play_video", "build_lineup_start", "personal_feed_add",
                     "app_install_prompt", "app_installed", "app_open",
                     # Oct 29 2026: the app offer sheet (nn-app.js).
                     "app_sheet",
                     # Nov 24 2026: the phone share sheet on an episode post
                     # (templates/blog_post.html.j2), method "native".
                     "share",
                     # Nov 3 2026: real-user vitals (assets/js/tracking.js) —
                     # one web_vital event per metric per page (LCP, CLS,
                     # INP) with params name / rating / page_type. Every
                     # speed number the network had was a lab number. It is
                     # an engagement row, never a capture; the per-rating
                     # read is the ``web_vitals`` report below.
                     "web_vital",
                     # Dec 8 2026: "See one first" under the Nerra Daily
                     # signup form (templates/_macros.html.j2).
                     "newsletter_sample_open",
                     # Dec 16 2026: the newest email offered in the status
                     # line right after a Nerra Daily signup
                     # (assets/js/footer-subscribe.js offerLatestEmail).
                     "newsletter_first_read"]

# ---- Landing anomalies (Nov 3 2026) -----------------------------------------
# A landing page whose sessions are not readers. 492 of the 999 sessions in
# the 28 days to Nov 2 landed on /personal-interest.html at a 98.8% bounce,
# one session per user, 0.6-9 s a visit, in eight spikes (288 on Oct 15) —
# the untagged Google Ads campaign that targets the page, arriving as Direct
# under denied ad_storage. Every site decision since Sep 25 was read through
# that denominator. A page is ANOMALOUS when it took at least
# ``ANOMALY_MIN_SESSIONS`` in the window and either bounced at or above
# ``ANOMALY_BOUNCE`` (GA4's bounce is 1 - engaged/sessions) or held visitors
# under ``ANOMALY_ENGAGEMENT_S`` on average. The funnel's visit stage and the
# dashboard's site headline SUBTRACT those sessions and PRINT the exclusion
# with the raw total beside it — a judgement rule is never applied silently.
ANOMALY_MIN_SESSIONS = 50
ANOMALY_BOUNCE = 0.95
ANOMALY_ENGAGEMENT_S = 3.0
# How many labels of each dimension an anomaly row carries (channel, device,
# country), so the operator can see WHAT hit the page.
ANOMALY_MIX_TOP = 3
# A share or a rate is null under this many sessions — the funnel's floor.
RATE_FLOOR = 30


def _mix(counts: Dict[str, int], total: int) -> List[Dict[str, Any]]:
    rows = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:ANOMALY_MIX_TOP]
    return [{"label": label, "sessions": n,
             "share_pct": round(100.0 * n / total, 1) if total else None}
            for label, n in rows]


def landing_anomalies(rows: Any, *, min_sessions: int = ANOMALY_MIN_SESSIONS,
                      bounce: float = ANOMALY_BOUNCE,
                      engagement_s: float = ANOMALY_ENGAGEMENT_S
                      ) -> Any:
    """Landing pages whose sessions are not readers, from the
    ``landing_breakdown`` report (landing page x channel x device x country
    with sessions, engagedSessions, averageSessionDuration).

    ``None`` when the report was not read (never ``[]`` — an empty list says
    "measured, every landing page looks human"). Each row carries the page's
    sessions, engaged sessions, bounce, mean engagement, the rules it failed,
    and its channel / device / country mix, sorted by sessions.
    """
    if not isinstance(rows, list):
        return None
    pages: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        raw = str(row.get("landingPagePlusQueryString") or "")
        path = raw.split("?", 1)[0] or "/"
        try:
            sessions = int(row.get("sessions") or 0)
        except (TypeError, ValueError):
            sessions = 0
        if sessions <= 0:
            continue
        try:
            engaged = int(row.get("engagedSessions") or 0)
        except (TypeError, ValueError):
            engaged = 0
        try:
            avg = float(row.get("averageSessionDuration") or 0.0)
        except (TypeError, ValueError):
            avg = 0.0
        page = pages.setdefault(path, {
            "path": path, "sessions": 0, "engaged_sessions": 0, "_dur": 0.0,
            "channels": {}, "devices": {}, "countries": {},
        })
        page["sessions"] += sessions
        page["engaged_sessions"] += min(engaged, sessions)
        page["_dur"] += sessions * avg
        for key, dim in (("channels", "sessionDefaultChannelGroup"),
                         ("devices", "deviceCategory"),
                         ("countries", "country")):
            label = str(row.get(dim) or "(not set)")
            page[key][label] = page[key].get(label, 0) + sessions

    out: List[Dict[str, Any]] = []
    for page in pages.values():
        n = page["sessions"]
        if n < min_sessions:
            continue
        bounce_rate = 1.0 - page["engaged_sessions"] / n
        mean_s = page["_dur"] / n
        reasons = []
        if bounce_rate >= bounce:
            reasons.append(f"bounce {round(100 * bounce_rate)}% (floor {round(100 * bounce)}%)")
        if mean_s < engagement_s:
            reasons.append(f"mean engagement {mean_s:.1f} s (under {engagement_s:g} s)")
        if not reasons:
            continue
        out.append({
            "path": page["path"],
            "sessions": n,
            "engaged_sessions": page["engaged_sessions"],
            "bounce_rate": round(bounce_rate, 4),
            "mean_engagement_s": round(mean_s, 1),
            "reasons": reasons,
            "channels": _mix(page["channels"], n),
            "devices": _mix(page["devices"], n),
            "countries": _mix(page["countries"], n),
        })
    out.sort(key=lambda r: (-r["sessions"], r["path"]))
    return out


def exclusion_sentence(anomalies: Any) -> Any:
    """The one line both the funnel and the dashboard print beside the raw
    total: ``"492 sessions on 1 anomalous landing excluded"``. ``None`` when
    the anomalies were not read; a measured clean window says so."""
    if not isinstance(anomalies, list):
        return None
    if not anomalies:
        return "no anomalous landing pages in the window"
    sessions = sum(int(a.get("sessions") or 0) for a in anomalies)
    n = len(anomalies)
    return (f"{sessions:,} sessions on {n} anomalous landing"
            f"{'' if n == 1 else 's'} excluded")


# ---- Real-user vitals (Nov 3 2026) -------------------------------------------
WEB_VITALS = ("LCP", "CLS", "INP")
WEB_VITAL_RATINGS = ("good", "needs-improvement", "poor")


def web_vitals_summary(rows: Any) -> Any:
    """Per vital: counts by rating and the good share (null under
    ``RATE_FLOOR`` samples), from the ``web_vitals`` report (``name`` x
    ``rating`` x eventCount). ``None`` when the report was not read."""
    if not isinstance(rows, list):
        return None
    out: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        name = str(row.get("customEvent:name") or row.get("name") or "").upper()
        rating = str(row.get("customEvent:rating") or row.get("rating") or "").lower()
        if name not in WEB_VITALS or rating not in WEB_VITAL_RATINGS:
            continue
        try:
            count = int(row.get("eventCount") or 0)
        except (TypeError, ValueError):
            count = 0
        vital = out.setdefault(name, {r: 0 for r in WEB_VITAL_RATINGS})
        vital[rating] += count
    for vital in out.values():
        total = sum(vital[r] for r in WEB_VITAL_RATINGS)
        vital["total"] = total
        vital["good_share_pct"] = (round(100.0 * vital["good"] / total, 1)
                                   if total >= RATE_FLOOR else None)
    return out


# ---- The app offer sheet (Dec 8 2026) ---------------------------------------
# assets/js/nn-app.js sends ``app_sheet`` with ``action`` = shown | install |
# how | dismiss. The engagement report counts the event by page only, so the
# readout of markets-mira-app-2026-10-29 saw 25 app_sheet events and could
# not tell one install press from a sheet that was merely shown. ``action``
# is queryable only as ``customEvent:action`` once it is registered as an
# event-scoped custom dimension on the property — until then the report is
# None ("not read"), never zeros.
APP_SHEET_ACTIONS = ("shown", "install", "how", "dismiss")
APP_SHEET_UNREGISTERED_HINT = (
    "register the app_sheet event parameter 'action' as an event-scoped "
    "custom dimension (GA Admin -> Custom definitions -> Create custom "
    "dimension, scope Event, event parameter action)")


def app_sheet_summary(rows: Any) -> Any:
    """Counts of the app offer sheet by ``action`` from the
    ``app_sheet_actions`` report, plus ``other`` (GA4's "(not set)" and any
    action the sheet does not send) and ``total``. ``None`` when the report
    was not read, so an unregistered dimension never reads as "nobody
    installed"."""
    if not isinstance(rows, list):
        return None
    out: Dict[str, int] = {a: 0 for a in APP_SHEET_ACTIONS}
    out["other"] = 0
    for row in rows:
        action = str(row.get("customEvent:action") or row.get("action") or "").lower()
        try:
            count = int(row.get("eventCount") or 0)
        except (TypeError, ValueError):
            count = 0
        out[action if action in APP_SHEET_ACTIONS else "other"] += count
    out["total"] = sum(out[a] for a in (*APP_SHEET_ACTIONS, "other"))
    return out


def _session():
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession

    raw = os.getenv("GA4_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        return None
    info = json.loads(raw)
    creds = service_account.Credentials.from_service_account_info(
        info, scopes=SCOPES)
    return AuthorizedSession(creds)


def _run_report(session, prop: str, body: Dict[str, Any]) -> Dict[str, Any]:
    resp = session.post(f"{API}/properties/{prop}:runReport",
                        json=body, timeout=60)
    resp.raise_for_status()
    return resp.json()


def _rows(report: Dict[str, Any]) -> List[Dict[str, Any]]:
    dims = [d["name"] for d in report.get("dimensionHeaders", [])]
    mets = [m["name"] for m in report.get("metricHeaders", [])]
    out = []
    for row in report.get("rows", []):
        rec: Dict[str, Any] = {}
        for name, v in zip(dims, row.get("dimensionValues", [])):
            rec[name] = v.get("value")
        for name, v in zip(mets, row.get("metricValues", [])):
            val = v.get("value")
            try:
                rec[name] = float(val) if "." in str(val) else int(val)
            except (TypeError, ValueError):
                rec[name] = val
        out.append(rec)
    return out


def fetch(prop: str, days: int) -> Dict[str, Any]:
    session = _session()
    if session is None:
        raise RuntimeError("unconfigured")

    date_range = [{"startDate": f"{days}daysAgo", "endDate": "today"}]
    # Nov 3 2026: ``engagedSessions`` beside ``sessions`` — 733 of the
    # headline 999 sessions in the 28 days to Nov 2 were eight spike days of
    # 0.6-9 s visits to one page (/personal-interest.html, 98.8% bounce,
    # one session per user). GA4's engaged session (10 s, a conversion or a
    # second page) is the human floor; the dashboard prints both.
    core_metrics = [{"name": "activeUsers"}, {"name": "sessions"},
                    {"name": "engagedSessions"},
                    {"name": "screenPageViews"},
                    {"name": "averageSessionDuration"}]

    day_series = _rows(_run_report(session, prop, {
        "dateRanges": date_range,
        "dimensions": [{"name": "date"}],
        "metrics": core_metrics,
        "orderBys": [{"dimension": {"dimensionName": "date"}}],
    }))
    top_pages = _rows(_run_report(session, prop, {
        "dateRanges": date_range,
        "dimensions": [{"name": "pagePath"}],
        "metrics": [{"name": "screenPageViews"}, {"name": "activeUsers"}],
        "orderBys": [{"metric": {"metricName": "screenPageViews"},
                      "desc": True}],
        "limit": 15,
    }))
    channels = _rows(_run_report(session, prop, {
        "dateRanges": date_range,
        "dimensions": [{"name": "sessionDefaultChannelGroup"}],
        "metrics": [{"name": "sessions"}, {"name": "activeUsers"}],
        "orderBys": [{"metric": {"metricName": "sessions"}, "desc": True}],
    }))
    countries = _rows(_run_report(session, prop, {
        "dateRanges": date_range,
        "dimensions": [{"name": "country"}],
        "metrics": [{"name": "activeUsers"}],
        "orderBys": [{"metric": {"metricName": "activeUsers"}, "desc": True}],
        "limit": 10,
    }))

    # ---- Funnel attribution (July 2026) -----------------------------
    # The three reports that turn GA4 from a traffic counter into the
    # middle of a funnel. Without `sessionCampaignName` nothing on the
    # site can be traced back to the video that produced it, which is
    # exactly why the network could measure reach and captures but never
    # the step between them.
    campaigns = _rows(_run_report(session, prop, {
        "dateRanges": date_range,
        "dimensions": [{"name": "sessionSource"}, {"name": "sessionMedium"},
                       {"name": "sessionCampaignName"}],
        "metrics": [{"name": "sessions"}, {"name": "activeUsers"},
                    {"name": "engagedSessions"},
                    {"name": "userEngagementDuration"}],
        "orderBys": [{"metric": {"metricName": "sessions"}, "desc": True}],
        # Rows are source x medium x campaign triples. Per-episode
        # campaigns accrue at ~13 shows x 30 eps x channels, so a 200-row
        # cap would silently truncate the tail within weeks — shifting
        # totals.sessions and attribution_coverage_pct without any signal.
        "limit": 2000,
    }))
    # Landing pages, so a funnel destination's own performance is visible
    # even for visits GA4 could not attribute to a campaign.
    landing_pages = _rows(_run_report(session, prop, {
        "dateRanges": date_range,
        "dimensions": [{"name": "landingPagePlusQueryString"}],
        "metrics": [{"name": "sessions"}, {"name": "activeUsers"},
                    {"name": "bounceRate"}],
        "orderBys": [{"metric": {"metricName": "sessions"}, "desc": True}],
        "limit": 50,
    }))
    # Nov 3 2026: the report above has ONE dimension, so a burst on a page
    # could not be read beside its source, device or country. This one
    # carries the mix; ``landing_anomalies`` names the pages whose sessions
    # are not readers (see the constants above). Best effort: None when
    # unread, so a failed report can never read as "no anomalies".
    try:
        landing_breakdown = _rows(_run_report(session, prop, {
            "dateRanges": date_range,
            "dimensions": [{"name": "landingPagePlusQueryString"},
                           {"name": "sessionDefaultChannelGroup"},
                           {"name": "deviceCategory"},
                           {"name": "country"}],
            "metrics": [{"name": "sessions"}, {"name": "engagedSessions"},
                        {"name": "averageSessionDuration"}],
            "orderBys": [{"metric": {"metricName": "sessions"},
                          "desc": True}],
            "limit": 300,
        }))
    except Exception as exc:  # noqa: BLE001 — never fail the whole fetch
        logger.warning("GA4 landing breakdown unavailable: %s", exc)
        landing_breakdown = None
    anomalies = landing_anomalies(landing_breakdown)
    # Conversions by campaign. `newsletter_signup` is fired by the funnel
    # landing pages' capture form (templates/ru_landing.html.j2), so this
    # is the only GA4 view that reports the funnel's last step. Best
    # effort: an unconfigured or empty event name is a normal state
    # before the first capture, not an error.
    try:
        conversions = _rows(_run_report(session, prop, {
            "dateRanges": date_range,
            "dimensions": [{"name": "eventName"},
                           {"name": "sessionCampaignName"}],
            "metrics": [{"name": "eventCount"}],
            "dimensionFilter": {
                "filter": {
                    "fieldName": "eventName",
                    "inListFilter": {
                        "values": CONVERSION_EVENTS,
                    },
                },
            },
            "orderBys": [{"metric": {"metricName": "eventCount"},
                          "desc": True}],
            "limit": 100,
        }))
    except Exception as exc:  # noqa: BLE001 — never fail the whole fetch
        logger.warning("GA4 conversion report unavailable: %s", exc)
        # None, not [] — an empty list means "measured, zero conversions"
        # and build_funnel reports it as a fact; a failed report must
        # surface as "not measured" (null) or the funnel claims nobody
        # converted on a day it simply couldn't read the data.
        conversions = None

    # On-site engagement events, reported separately from conversions above.
    # Today: (1) the Nerra Personal upsell band on show pages
    # (templates/show_page.html.j2) and (2) Soft Personal interest submits on
    # /personal-interest.html (soft_personal_interest_submit — tips/reminder,
    # no charge; must not ride in CONVERSION_EVENTS). Split by page so each
    # placement is attributable.
    try:
        site_events = _rows(_run_report(session, prop, {
            "dateRanges": date_range,
            "dimensions": [{"name": "eventName"},
                           {"name": "pagePath"}],
            "metrics": [{"name": "eventCount"}],
            "dimensionFilter": {
                "filter": {
                    "fieldName": "eventName",
                    "inListFilter": {
                        "values": ENGAGEMENT_EVENTS,
                    },
                },
            },
            "orderBys": [{"metric": {"metricName": "eventCount"},
                          "desc": True}],
            # episode_play fires on every blog post and show page, so the
            # event x page rows outgrow 100 quickly (Oct 28 2026).
            "limit": 1000,
        }))
    except Exception as exc:  # noqa: BLE001 — never fail the whole fetch
        logger.warning("GA4 engagement report unavailable: %s", exc)
        # Same null-vs-empty rule as conversions: [] is "measured, nobody
        # clicked", None is "we could not read it".
        site_events = None

    # Real-user vitals (Nov 3 2026): web_vital events by vital and rating.
    # The event parameters ``name`` and ``rating`` are queryable only once
    # they are registered as event-scoped custom dimensions on the property
    # (GA Admin -> Custom definitions); until then the API answers 400 and
    # this reads None — "not read", never "no vitals".
    try:
        web_vitals = _rows(_run_report(session, prop, {
            "dateRanges": date_range,
            "dimensions": [{"name": "customEvent:name"},
                           {"name": "customEvent:rating"}],
            "metrics": [{"name": "eventCount"}],
            "dimensionFilter": {
                "filter": {
                    "fieldName": "eventName",
                    "stringFilter": {"value": "web_vital"},
                },
            },
            "limit": 100,
        }))
    except Exception as exc:  # noqa: BLE001 — never fail the whole fetch
        logger.warning("GA4 web vitals report unavailable (register the "
                       "web_vital parameters name and rating as event-scoped "
                       "custom dimensions): %s", exc)
        web_vitals = None

    # The app offer sheet by action (Dec 8 2026; see APP_SHEET_ACTIONS).
    try:
        app_sheet_actions = _rows(_run_report(session, prop, {
            "dateRanges": date_range,
            "dimensions": [{"name": "customEvent:action"}],
            "metrics": [{"name": "eventCount"}],
            "dimensionFilter": {
                "filter": {
                    "fieldName": "eventName",
                    "stringFilter": {"value": "app_sheet"},
                },
            },
            "limit": 50,
        }))
    except Exception as exc:  # noqa: BLE001 — never fail the whole fetch
        logger.warning("GA4 app_sheet action report unavailable (%s): %s",
                       APP_SHEET_UNREGISTERED_HINT, exc)
        app_sheet_actions = None

    totals = {
        "active_users": sum(int(r.get("activeUsers", 0)) for r in day_series),
        "sessions": sum(int(r.get("sessions", 0)) for r in day_series),
        # None (never 0) when the rows carry no engagedSessions column.
        "engaged_sessions": (sum(int(r.get("engagedSessions", 0)) for r in day_series)
                             if any("engagedSessions" in r for r in day_series) else None),
        "page_views": sum(int(r.get("screenPageViews", 0))
                          for r in day_series),
    }
    # The readers' number beside the raw one (Nov 3 2026). None, never 0,
    # when the breakdown report was not read; the sentence is what the
    # funnel's visit stage and the dashboard print beside the raw total.
    excluded = (sum(int(a.get("sessions") or 0) for a in anomalies)
                if isinstance(anomalies, list) else None)
    totals["anomalous_landing_sessions"] = excluded
    totals["sessions_excluding_anomalies"] = (
        max(0, totals["sessions"] - excluded) if excluded is not None else None)
    totals["anomaly_exclusion"] = exclusion_sentence(anomalies)
    return {
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(
            timespec="seconds"),
        "property_id": prop,
        "days": days,
        "totals": totals,
        "day_series": day_series,
        "top_pages": top_pages,
        "channels": channels,
        "countries": countries,
        # v2 additions — consumed by scripts/build_funnel.py.
        "campaigns": campaigns,
        "landing_pages": landing_pages,
        "conversions": conversions,
        # v3 — on-site engagement, kept out of `conversions` on purpose (see
        # CONVERSION_EVENTS / ENGAGEMENT_EVENTS above).
        "site_events": site_events,
        # v4 (Nov 3 2026) — the landing mix, the pages excluded from the
        # readers' count, and real-user vitals. None when unread.
        "landing_breakdown": landing_breakdown,
        "landing_anomalies": anomalies,
        "web_vitals": web_vitals,
        "web_vitals_summary": web_vitals_summary(web_vitals),
        # v5 (Dec 8 2026) — the app offer sheet by action. None when unread.
        "app_sheet_actions": app_sheet_actions,
        "app_sheet_summary": app_sheet_summary(app_sheet_actions),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(REPO_ROOT / "api"
                                             / "ga4_stats.json"))
    parser.add_argument("--days", type=int, default=28)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not os.getenv("GA4_SERVICE_ACCOUNT_JSON", "").strip():
        logger.info("GA4_SERVICE_ACCOUNT_JSON unset — skipping GA4 fetch "
                    "(clean no-op)")
        return 0

    prop = os.getenv("GA4_PROPERTY_ID", DEFAULT_PROPERTY_ID).strip()
    try:
        data = fetch(prop, args.days)
    except Exception as exc:  # noqa: BLE001 — nightly must not go red
        logger.error("GA4 fetch failed (leaving previous output "
                     "untouched): %s", exc)
        return 0

    if args.dry_run:
        print(json.dumps(data, indent=2)[:4000])
        return 0
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    logger.info("wrote %s (%d-day window, %d sessions)",
                out, args.days, data["totals"]["sessions"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
