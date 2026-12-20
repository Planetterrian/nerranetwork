#!/usr/bin/env python3
"""Fetch SpaceX launch data for the public launch dashboard.

Pulls upcoming + previous launches for SpaceX (Launch Library 2, agency
id 121) and writes a compact, dashboard-ready JSON to ``api/spacex_launches.json``.
The dashboard page (``spacex-dashboard.html``) reads this same-origin file
first, so per-visitor traffic never hits the upstream API's rate limit.

Robust by design (mirrors the SPCX price cache, landmine #22):
- A failed/empty fetch NEVER overwrites a previous-good cache.
- All upstream access is best-effort; the dashboard degrades to a
  friendly "data unavailable" state when the file is missing.

Free, no API key. CORS-enabled upstream, so the dashboard can also fall
back to calling the API directly client-side if the cache is stale.

Usage:
    python scripts/fetch_spacex_launches.py [--out api/spacex_launches.json]
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import logging
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("fetch_spacex_launches")

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from engine import spacex_pages  # noqa: E402

_CACHE_PATH = _ROOT / "api" / "spacex_launches.json"
_API_BASE = "https://ll.thespacedevs.com/2.3.0/launches"
_SPACEX_LSP_ID = 121
_UA = {"User-Agent": "NerraNetwork/1.0 (+https://nerranetwork.com)"}
_TIMEOUT = 40  # a detailed 100-launch page is large; 25 s timed out on the runner (Dec 20 2026)


def _get(url: str) -> Optional[Dict[str, Any]]:
    try:
        req = urllib.request.Request(url, headers=_UA)
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            return json.load(resp)
    except Exception as exc:  # network/HTTP/JSON — all non-fatal
        logger.warning("Launch API fetch failed (%s): %s", url, exc)
        return None


# One CelesTrak download (1/2h rate limit) of the full active-payload
# catalogue gives BOTH the total active-satellite population and the
# Starlink subset — so we fetch GROUP=active once and derive both, instead
# of two rate-limited calls.
_CELESTRAK_ACTIVE = (
    "https://celestrak.org/NORAD/elements/gp.php?GROUP=active&FORMAT=json"
)


def _satellite_counts() -> Dict[str, Optional[int]]:
    """Real active-satellite counts from CelesTrak's free catalogue (one
    download / 2h update): total active payloads + the Starlink subset.
    Best-effort: returns Nones on any failure so the dashboard falls back."""
    try:
        req = urllib.request.Request(_CELESTRAK_ACTIVE, headers=_UA)
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            data = json.load(resp)
        if not isinstance(data, list):
            return {"total": None, "starlink": None}
        total = len(data)
        starlink = sum(
            1 for s in data
            if isinstance(s, dict) and str(s.get("OBJECT_NAME", "")).upper().startswith("STARLINK")
        )
        # Sanity bands — total active payloads ~8k-50k this era; Starlink ~1k-60k.
        total_ok = total if 5000 <= total <= 100000 else None
        starlink_ok = starlink if 1000 <= starlink <= 60000 else None
        return {"total": total_ok, "starlink": starlink_ok}
    except Exception as exc:
        logger.info("CelesTrak active-satellite fetch failed (non-fatal): %s", exc)
        return {"total": None, "starlink": None}


def _starlink_active_count() -> Optional[int]:
    """Back-compat thin wrapper — the Starlink subset of the active catalogue."""
    return _satellite_counts().get("starlink")


def _slim_launch(r: Dict[str, Any]) -> Dict[str, Any]:
    """Reduce a Launch Library record to the fields the dashboard needs."""
    pad = r.get("pad") or {}
    loc = pad.get("location") or {}
    rocket = (r.get("rocket") or {}).get("configuration") or {}
    mission = r.get("mission") or {}
    status = r.get("status") or {}
    image = r.get("image")
    image_url = image.get("image_url") if isinstance(image, dict) else image
    webcasts = [
        v.get("url") for v in (r.get("vidURLs") or [])
        if isinstance(v, dict) and v.get("url")
    ]
    # First-stage booster (serial + which flight this is for it) — detailed
    # mode only; powers the reuse "record watch" and per-launch booster line.
    booster = None
    stages = (r.get("rocket") or {}).get("launcher_stage") or []
    if stages:
        launcher = stages[0].get("launcher") or {}
        fn = stages[0].get("launcher_flight_number") or launcher.get("flights")
        if launcher.get("serial_number"):
            booster = {"serial": launcher.get("serial_number"), "flight_number": fn}
    return {
        "id": r.get("id"),
        "booster": booster,
        "name": r.get("name"),
        "net": r.get("net"),  # ISO 8601 UTC "no earlier than" time
        "window_start": r.get("window_start"),
        "window_end": r.get("window_end"),
        "status": status.get("abbrev"),
        "status_name": status.get("name"),
        "rocket": rocket.get("name"),
        "pad": pad.get("name"),
        "location": loc.get("name"),
        "mission": mission.get("name"),
        "mission_type": mission.get("type"),
        "mission_description": mission.get("description"),
        "orbit": (mission.get("orbit") or {}).get("name") if isinstance(mission.get("orbit"), dict) else None,
        "image": image_url,
        "webcast": webcasts[0] if webcasts else None,
        "info_url": (r.get("infoURLs") or [{}])[0].get("url") if r.get("infoURLs") else None,
    }


def _is_spacex(r: Dict[str, Any]) -> bool:
    return (r.get("launch_service_provider") or {}).get("id") == _SPACEX_LSP_ID


def _booster_stats(prev_raw: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Fleet reuse stats from detailed launch records: the most-flown
    boosters (the reuse 'record watch'), recent landing-success rate, and
    the active-fleet size seen in the window."""
    flights: Dict[str, int] = {}
    landings_ok = landings_total = 0
    for r in prev_raw:
        for s in ((r.get("rocket") or {}).get("launcher_stage") or []):
            launcher = s.get("launcher") or {}
            serial = launcher.get("serial_number")
            fn = s.get("launcher_flight_number") or launcher.get("flights")
            if serial and fn:
                try:
                    flights[serial] = max(flights.get(serial, 0), int(fn))
                except (TypeError, ValueError):
                    pass
            landing = (s.get("landing") or {})
            if landing.get("success") is not None:
                landings_total += 1
                if landing.get("success"):
                    landings_ok += 1
    leaders = sorted(flights.items(), key=lambda x: -x[1])[:5]
    return {
        "fleet_leaders": [{"serial": s, "flights": f} for s, f in leaders],
        "most_flown": ({"serial": leaders[0][0], "flights": leaders[0][1]}
                       if leaders else None),
        "landing_success_pct": round(100 * landings_ok / landings_total, 1) if landings_total else None,
        "landings_window": landings_total,
        "active_boosters_window": len(flights),
    }


def _month_labels(months: int, today: Optional[_dt.date] = None) -> List[str]:
    today = (today or _dt.datetime.now(_dt.timezone.utc).date()).replace(day=1)
    labels: List[str] = []
    y, m = today.year, today.month
    for _ in range(months):
        labels.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    labels.reverse()
    return labels


def _complete_months(previous: List[Dict[str, Any]], now: _dt.datetime) -> int:
    """How many calendar months (ending with the current one) the fetched
    record covers in full. The feed is newest-first, so every month AFTER the
    oldest record's month is complete; the oldest record's own month is not.
    Never fewer than 12 (the charts' window)."""
    nets = [str(r.get("net") or "")[:7] for r in previous if r.get("net")]
    if not nets:
        return 12
    oldest = min(nets)
    try:
        oy, om = int(oldest[:4]), int(oldest[5:7])
    except ValueError:
        return 12
    span = (now.year - oy) * 12 + (now.month - om)  # months after the oldest's
    return max(12, span)


def _monthly_breakdown(previous: List[Dict[str, Any]], months: int = 12,
                       starship_sats: Optional[Dict[str, int]] = None,
                       today: Optional[_dt.date] = None) -> List[Dict[str, Any]]:
    """Per-calendar-month metrics for the last *months*: launch count,
    estimated mass to orbit (t), estimated satellites deployed, and the
    vehicle mix. The single source the cadence chart, the mass-to-orbit
    chart, and the growing metrics time-series are all derived from.

    *starship_sats* maps a Starship flight's date to the satellites the
    curated record says it deployed (the launch record does not count them)."""
    labels = _month_labels(months, today)
    buckets: Dict[str, Dict[str, Any]] = {
        k: {"month": k, "launches": 0, "mass_t": 0.0, "satellites": 0, "vehicles": {}}
        for k in labels
    }
    for r in previous:
        net = r.get("net")
        if not net:
            continue
        b = buckets.get(net[:7])  # YYYY-MM
        if not b:
            continue
        rocket = (r.get("rocket") or "Other").strip()
        is_sl = "starlink" in (r.get("name") or "").lower()
        b["launches"] += 1
        b["mass_t"] += _launch_mass_t(rocket, is_sl)
        b["satellites"] += _satellites_deployed(r, starship_sats)
        b["vehicles"][rocket] = b["vehicles"].get(rocket, 0) + 1
    out = []
    for k in labels:
        b = buckets[k]
        b["mass_t"] = round(b["mass_t"])
        out.append(b)
    return out


def _monthly_cadence(previous: List[Dict[str, Any]], months: int = 12) -> List[Dict[str, Any]]:
    """Launches per calendar month (cadence chart)."""
    return [{"month": b["month"], "count": b["launches"]}
            for b in _monthly_breakdown(previous, months)]


def _stats(previous: List[Dict[str, Any]], now: _dt.datetime) -> Dict[str, Any]:
    def _parse(net: Optional[str]) -> Optional[_dt.datetime]:
        if not net:
            return None
        try:
            return _dt.datetime.fromisoformat(net.replace("Z", "+00:00"))
        except ValueError:
            return None

    dates = [d for d in (_parse(r.get("net")) for r in previous) if d]
    ytd = sum(1 for d in dates if d.year == now.year)
    last_30 = sum(1 for d in dates if (now - d).days <= 30)
    last_365 = sum(1 for d in dates if (now - d).days <= 365)
    starlink_ytd = sum(
        1 for r in previous
        if (_parse(r.get("net")) or now).year == now.year
        and "starlink" in (r.get("name") or "").lower()
    )
    return {
        "launches_ytd": ytd,
        "launches_last_30d": last_30,
        "launches_last_365d": last_365,
        "starlink_launches_ytd": starlink_ytd,
        "avg_days_between_last_365d": round(365 / last_365, 2) if last_365 else None,
    }


# Friendly short labels for the four active SpaceX pads (LL2 names are long).
_PAD_LABELS = (
    ("39", "Kennedy LC-39A"),
    ("40", "Cape Canaveral SLC-40"),
    ("4e", "Vandenberg SLC-4E"),
    ("4 e", "Vandenberg SLC-4E"),
    ("orbital launch", "Starbase, TX"),
    ("starbase", "Starbase, TX"),
)


def _pad_label(pad: Optional[str], location: Optional[str]) -> str:
    p = (pad or "").lower()
    for needle, label in _PAD_LABELS:
        if needle in p:
            return label
    # Fall back to the raw pad name, or the location, or a generic label.
    return pad or location or "Other"


def _pad_breakdown(previous: List[Dict[str, Any]], now: _dt.datetime) -> List[Dict[str, Any]]:
    """Launch counts by pad over the last 365 days — real, from the LL2
    detailed records (not estimated). Powers the 'Launches by site' chart."""
    def _parse(net: Optional[str]) -> Optional[_dt.datetime]:
        try:
            return _dt.datetime.fromisoformat((net or "").replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            return None

    counts: Dict[str, int] = {}
    for r in previous:
        d = _parse(r.get("net"))
        if not d or (now - d).days > 365:
            continue
        label = _pad_label(r.get("pad"), r.get("location"))
        counts[label] = counts.get(label, 0) + 1
    return [{"site": k, "count": v}
            for k, v in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)]


# Representative payload-to-orbit per vehicle/mission, in tonnes. Used ONLY
# for the clearly-labelled "estimated mass to orbit" headline — SpaceX
# doesn't publish per-flight mass, so these are conservative public
# averages, not measured values.
_MASS_T = {
    "falcon9_starlink": 17.0,   # v2-mini Starlink batch to LEO
    "falcon9_other": 9.0,       # mixed F9 manifest (rideshare/GTO/crew/cargo)
    "falcon_heavy": 26.0,       # representative FH payload
    "starship": 0.0,            # test flights — no payload to orbit yet
}
# Representative Starlink satellites per Falcon 9 launch (v2-mini batches
# run ~21-29; 23 is a conservative public average). Used ONLY when the
# launch record's own mission description does not state the batch size
# ("A batch of 27 satellites ..."), which it does for most Starlink flights.
_SATS_PER_STARLINK_LAUNCH = 23
_BATCH_RE = re.compile(r"\b(\d{1,3})\s+(?:Starlink\s+)?(?:V\d\s+)?satellites\b", re.I)


def _satellites_deployed(launch: Dict[str, Any],
                         starship_sats: Optional[Dict[str, int]] = None) -> int:
    """Satellites a launch put up, for the clearly-labelled estimate.

    Dec 20 2026: every Starlink launch counted a flat 23, so a 27-satellite
    Falcon batch read 23 and a Starship flight counted 23 whatever it carried
    (Flight 15 deployed 26) — and a Starship test without "Starlink" in its
    name counted none even when it deployed real satellites. Now: a Starship
    flight reads the curated record's ``satellites_deployed`` (0 when the
    record gives none — never a Falcon average); a Falcon Starlink launch
    reads its stated batch size and falls back to the average."""
    if _is_starship(launch):
        date = str(launch.get("net") or "")[:10]
        return int((starship_sats or {}).get(date, 0))
    if "starlink" not in (launch.get("name") or "").lower():
        return 0
    # SpaceX's own page, where this run read it (the newest launches only).
    own = launch.get("spacex") if isinstance(launch.get("spacex"), dict) else {}
    for key in ("satellites_deployed", "satellites_planned"):
        if isinstance(own.get(key), int) and 1 <= own[key] <= 60:
            return own[key]
    m = _BATCH_RE.search(str(launch.get("mission_description") or ""))
    if m and 1 <= int(m.group(1)) <= 60:
        return int(m.group(1))
    return _SATS_PER_STARLINK_LAUNCH


def _starship_sats_by_date(starship: Dict[str, Any]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for f in (starship or {}).get("flights") or []:
        n = f.get("satellites_deployed") if isinstance(f, dict) else None
        if isinstance(n, int) and n >= 0 and f.get("date"):
            out[str(f["date"])] = n
    return out


def _launch_mass_t(rocket: str, is_starlink: bool) -> float:
    rl = (rocket or "").lower()
    if "heavy" in rl:
        return _MASS_T["falcon_heavy"]
    if "starship" in rl:
        return _MASS_T["starship"]
    if "falcon" in rl:
        return _MASS_T["falcon9_starlink"] if is_starlink else _MASS_T["falcon9_other"]
    return _MASS_T["falcon9_other"]


# The growing, committed metrics dataset. Each run merges the freshest
# 12-month window into this persistent time-series, so months lock in and
# the history accumulates over time (the foundation for multi-year growth
# charts). Schema is intentionally extensible — the `infrastructure` block
# is reserved for operator-curated compute/GPU/datacenter milestones
# (xAI Colossus etc.) that aren't available from a launch API.
_METRICS_PATH = _ROOT / "site" / "data" / "spacex_metrics.json"


def _update_metrics_timeseries(monthly: List[Dict[str, Any]], now: _dt.datetime,
                               path: Path = _METRICS_PATH) -> int:
    try:
        existing = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception:
        existing = {}
    if not isinstance(existing, dict):
        existing = {}
    months: Dict[str, Any] = existing.get("months") or {}
    for b in monthly:
        # Refresh the last-12 window each run; older months stay locked.
        # Guard: as the date advances, the oldest month in the breakdown ages
        # out of the LL2 detailed window and comes back with 0 launches. Never
        # let that zero overwrite a previously-locked, non-zero month — that
        # would corrupt the accumulated history (it did, for 2025-07).
        prev_month = months.get(b["month"])
        if (b.get("launches", 0) == 0 and isinstance(prev_month, dict)
                and prev_month.get("launches", 0) > 0):
            continue
        months[b["month"]] = {
            "launches": b["launches"],
            "mass_t": b["mass_t"],
            "satellites": b["satellites"],
            "vehicles": b["vehicles"],
        }
    # Cumulative satellites-deployed (estimated) across the recorded series.
    ordered = sorted(months.items())
    cum = 0
    cumulative = {}
    for k, v in ordered:
        cum += v.get("satellites", 0)
        cumulative[k] = cum
    payload = {
        "version": 1,
        "updated_at": now.isoformat(),
        "note": ("Monthly SpaceX metrics (estimated mass/satellites from public "
                 "per-vehicle averages; launch counts/vehicle mix from the launch "
                 "record). Grows over time as new months lock in."),
        "months": dict(ordered),
        "cumulative_satellites_est": cumulative,
        # Reserved for operator-curated compute/infrastructure milestones
        # (e.g. xAI Colossus GPU counts, datacenter buildouts). Preserved
        # across runs so it accrues without being overwritten by the fetch.
        "infrastructure": existing.get("infrastructure", []),
        # Curated Starship integrated flight-test record (operator-maintained;
        # outside the Falcon launch window). Preserved across runs.
        "starship_flights": existing.get("starship_flights", {}),
        # Curated annual launch totals (the long-arc growth story, predating the
        # 13-month detailed window). Preserved across runs.
        "annual_launches": existing.get("annual_launches", {}),
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        logger.info("Updated metrics time-series %s (%d months)", path, len(months))
    except Exception as exc:
        logger.warning("Could not write metrics time-series (non-fatal): %s", exc)
    # Return the latest cumulative total + the ordered cumulative series
    # (so the dashboard can chart growth-over-time from one file).
    cumulative_series = [{"month": k, "total": cumulative[k]} for k, _ in ordered]
    return cum, cumulative_series


def _starship_flights(path: Path = _METRICS_PATH) -> Dict[str, Any]:
    """Read the curated Starship flight-test record from the committed metrics
    file (operator-maintained; not derivable from the Falcon launch window)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        sf = data.get("starship_flights") if isinstance(data, dict) else None
        if isinstance(sf, dict) and isinstance(sf.get("flights"), list):
            return sf
    except Exception as exc:
        logger.warning("Could not read starship_flights (non-fatal): %s", exc)
    return {"flights": []}


def _annual_launches(path: Path = _METRICS_PATH) -> Dict[str, Any]:
    """Read the curated annual launch totals (long-arc growth story) from the
    committed metrics file. Predates the 13-month detailed window."""
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        al = data.get("annual_launches") if isinstance(data, dict) else None
        if isinstance(al, dict) and isinstance(al.get("years"), list):
            return al
    except Exception as exc:
        logger.warning("Could not read annual_launches (non-fatal): %s", exc)
    return {"years": []}


# ---------------------------------------------------------------------------
# The two curated series that went stale (Nov 11 2026): the Starship record
# ended at IFT-9 (May 2025) beside a launch record holding Flights 10-14, and
# the annual totals ended at 2024. Both are now EXTENDED from the launch
# record each run: a curated entry is never edited or removed (its milestone
# text stays the operator's), a flight the record holds and the list lacks is
# appended, and the current year's total is counted, never typed.
# ---------------------------------------------------------------------------

_FLIGHT_NO_RE = re.compile(r"(?:Flight|IFT)[\s-]*(\d+)", re.I)


def _is_starship(launch: Dict[str, Any]) -> bool:
    return "starship" in f"{launch.get('rocket') or ''} {launch.get('name') or ''}".lower()


def _flight_number(text: Any) -> Optional[int]:
    m = _FLIGHT_NO_RE.search(str(text or ""))
    return int(m.group(1)) if m else None


def _outcome_from_status(launch: Dict[str, Any]) -> Optional[str]:
    """Launch Library's status as the tracker's three outcomes; None while
    the flight has no result yet (it is never listed before it flies)."""
    s = f"{launch.get('status') or ''} {launch.get('status_name') or ''}".lower()
    if "partial" in s:
        return "partial"
    if "fail" in s:
        return "failure"
    if "success" in s:
        return "success"
    return None


def _first_sentence(text: Any, limit: int = 220) -> str:
    t = " ".join(str(text or "").split())
    if not t:
        return ""
    m = re.match(r"(.+?[.!?])(\s|$)", t)
    t = m.group(1) if m else t
    if len(t) > limit:
        t = t[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "\u2026"
    return t


def merge_starship_record(curated: Dict[str, Any], launches: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Return the curated Starship record extended with every flown Starship
    flight in *launches* (slim records) that the list does not hold yet.

    A flight is matched by its number (``IFT-9`` / ``Flight 9``) or its date,
    so a curated entry is never duplicated; appended entries carry
    ``"source": "launch_record"`` and the record's own first sentence."""
    out = dict(curated or {})
    flights = [dict(f) for f in (out.get("flights") or []) if isinstance(f, dict)]
    numbers = {_flight_number(f.get("flight")) for f in flights} - {None}
    dates = {str(f.get("date") or "") for f in flights}
    added = 0
    for launch in launches or []:
        if not _is_starship(launch):
            continue
        outcome = _outcome_from_status(launch)
        date = str(launch.get("net") or "")[:10]
        if not outcome or not date:
            continue
        num = _flight_number(launch.get("name")) or _flight_number(launch.get("mission"))
        if (num is not None and num in numbers) or date in dates:
            continue
        flights.append({
            "flight": f"IFT-{num}" if num is not None else str(launch.get("name") or "Starship"),
            "date": date,
            "outcome": outcome,
            "milestone": (_first_sentence(launch.get("mission_description"))
                          or "Result from the Launch Library record."),
            "source": "launch_record",
        })
        if num is not None:
            numbers.add(num)
        dates.add(date)
        added += 1
    # What SpaceX's own recap says a flight deployed (engine.spacex_pages):
    # filled where the record gives no count, never over a curated one. A
    # page still written before the flight states a plan and fills nothing.
    by_date = {str(la.get("net") or "")[:10]: la.get("spacex") for la in launches or []
               if _is_starship(la) and isinstance(la.get("spacex"), dict)}
    for f in flights:
        own = by_date.get(str(f.get("date") or "")) or {}
        if "satellites_deployed" not in f and isinstance(own.get("satellites_deployed"), int):
            f["satellites_deployed"] = own["satellites_deployed"]
            f["satellites_source"] = own.get("url")
        if own.get("url") and not f.get("source_url"):
            f["source_url"] = own["url"]
    flights.sort(key=lambda f: str(f.get("date") or ""))
    out["flights"] = flights
    if added:
        logger.info("Starship record: appended %d flight(s) from the launch record", added)
    return out


def _counts_toward_annual(launch: Dict[str, Any]) -> bool:
    """The annual series counts orbital launches: a suborbital Starship test
    is a flight, not an orbital launch (the curated 2018-2024 totals)."""
    if _is_starship(launch):
        return "orbit" in str(launch.get("orbit") or "").lower() and "sub" not in str(launch.get("orbit") or "").lower()
    return True


def merge_annual_launches(curated: Dict[str, Any], launches: List[Dict[str, Any]],
                          now: _dt.datetime) -> Dict[str, Any]:
    """Return the curated annual totals extended from the launch record.

    A year is counted only when the record reaches back to its 1 January.
    A finished year is ADDED when missing (a curated total wins); the current
    year is always recounted and flagged ``ytd`` so the page labels it."""
    out = dict(curated or {})
    years = [dict(y) for y in (out.get("years") or []) if isinstance(y, dict)]
    flown = [x for x in launches or [] if _outcome_from_status(x) and str(x.get("net") or "")[:4].isdigit()]
    if not flown:
        out["years"] = years
        return out
    oldest = min(str(x["net"])[:10] for x in flown)
    counts: Dict[str, int] = {}
    excluded: Dict[str, int] = {}
    for launch in flown:
        y = str(launch["net"])[:4]
        if _counts_toward_annual(launch):
            counts[y] = counts.get(y, 0) + 1
        else:
            excluded[y] = excluded.get(y, 0) + 1
    by_year = {str(y.get("year")): y for y in years}
    for y in sorted(counts):
        if oldest > f"{y}-01-01":
            continue  # the record does not reach this year's start
        current = int(y) == now.year
        row = by_year.get(y)
        if row is None:
            row = {"year": y}
            years.append(row)
            by_year[y] = row
        elif not (current or row.get("ytd")):
            continue  # a finished year's total is never rewritten
        row["launches"] = counts[y]
        if current:
            row["ytd"] = True
            row["through"] = now.date().isoformat()
            # The page's launches-YTD tile counts every flight; this series
            # counts orbital launches only. Say how many it left out, so the
            # two numbers on one page reconcile (Dec 20 2026: 139 vs 137).
            row["suborbital_excluded"] = excluded.get(y, 0)
        else:
            row.pop("ytd", None)
            row.pop("through", None)
            row.setdefault("source", "launch_record")
    years.sort(key=lambda y: str(y.get("year")))
    out["years"] = years
    return out


def _persist_curated_merges(starship: Dict[str, Any], annual: Dict[str, Any],
                            path: Path = _METRICS_PATH) -> None:
    """Write the extended series back so they accrue past the 400-day
    window (a flight the window drops is still in the committed record)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(data, dict):
            return
        data["starship_flights"] = starship
        data["annual_launches"] = annual
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except Exception as exc:  # non-fatal: the page still renders the payload
        logger.warning("Could not persist curated merges (non-fatal): %s", exc)


def _fleet_payload(previous: List[Dict[str, Any]], now: _dt.datetime,
                   starship_sats: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
    """Accurate fleet stats + clearly-estimated mass/satellite headlines for
    the dashboard, computed over the last 365 days of fetched launches."""
    def _parse(net):
        try:
            return _dt.datetime.fromisoformat((net or "").replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            return None

    recent = [r for r in previous if (_parse(r.get("net")) and (now - _parse(r.get("net"))).days <= 365)]
    by_vehicle: Dict[str, int] = {}
    starlink = 0
    est_mass = 0.0
    est_sats = 0
    decided = 0
    successes = 0
    last_failure = None
    for r in recent:
        rocket = (r.get("rocket") or "Other").strip()
        by_vehicle[rocket] = by_vehicle.get(rocket, 0) + 1
        name = (r.get("name") or "").lower()
        is_starlink = "starlink" in name
        if is_starlink:
            starlink += 1
        est_sats += _satellites_deployed(r, starship_sats)
        # mass estimate
        rl = rocket.lower()
        if "heavy" in rl:
            est_mass += _MASS_T["falcon_heavy"]
        elif "starship" in rl:
            est_mass += _MASS_T["starship"]
        elif "falcon" in rl:
            est_mass += _MASS_T["falcon9_starlink"] if is_starlink else _MASS_T["falcon9_other"]
        else:
            est_mass += _MASS_T["falcon9_other"]
        # success rate (only count launches with a decided status)
        abbr = (r.get("status") or "").lower()
        if abbr in ("success", "failure", "partial failure"):
            decided += 1
            if abbr == "success":
                successes += 1
            else:
                d = _parse(r.get("net"))
                if d and (last_failure is None or d > last_failure):
                    last_failure = d
    total_recent = len(recent)
    return {
        "window_days": 365,
        "by_vehicle": by_vehicle,
        "starlink_launches": starlink,
        "starlink_share_pct": round(100 * starlink / total_recent) if total_recent else None,
        "est_mass_to_orbit_tonnes": round(est_mass),
        "est_satellites_deployed": est_sats,
        "success_rate_pct": round(100 * successes / decided, 1) if decided else None,
        "days_since_last_failure": (now - last_failure).days if last_failure else None,
        "estimated": True,  # mass + satellite figures are estimates
    }


# Set by _fetch_previous_paginated: False when a page of history failed before
# the walk reached its cutoff. Dec 20 2026: page two timed out on the first
# hourly run and the cache was written from 100 launches, so the dashboard read
# "100 launches this year" for 139 and March fell from 15 launches to 1.
_history_complete = True
_PAGE_RETRIES = 2
_PAGE_RETRY_WAIT_S = 8


def _fetch_previous_paginated(now: _dt.datetime, max_pages: int = 5) -> tuple[List[Dict[str, Any]], Optional[int]]:
    """Walk the previous-launches feed until ~13 months of history is
    covered (SpaceX flies ~12-15/month, so a true 12-month cadence chart
    + accurate 365-day stats need well over 100 records). Capped at
    *max_pages* (100/page) to bound API calls."""
    # Reach back to 1 January of LAST year too, so the annual series can
    # count a finished year from the record (merge_annual_launches).
    cutoff = min(now - _dt.timedelta(days=400),
                 _dt.datetime(now.year - 1, 1, 1, tzinfo=_dt.timezone.utc))
    collected: List[Dict[str, Any]] = []
    total: Optional[int] = None
    url = (
        f"{_API_BASE}/previous/?lsp__id={_SPACEX_LSP_ID}"
        f"&limit=100&ordering=-net&mode=detailed"
    )
    global _history_complete
    _history_complete = True
    for _ in range(max_pages):
        page = _get(url)
        for _retry in range(_PAGE_RETRIES):
            if page:
                break
            time.sleep(_PAGE_RETRY_WAIT_S)
            page = _get(url)
        if not page:
            # A page of history is missing: everything counted from it would
            # be short. The caller keeps the last good counts.
            _history_complete = False
            break
        if total is None:
            total = page.get("count")
        results = [r for r in page.get("results", []) if _is_spacex(r)]
        collected.extend(results)
        # Stop once we've walked past the 13-month cutoff.
        oldest = results[-1].get("net") if results else None
        if oldest:
            try:
                if _dt.datetime.fromisoformat(oldest.replace("Z", "+00:00")) < cutoff:
                    break
            except ValueError:
                pass
        url = page.get("next")
        if not url:
            break
    return collected, total


def build_payload() -> Optional[Dict[str, Any]]:
    now = _dt.datetime.now(_dt.timezone.utc)

    up = _get(
        f"{_API_BASE}/upcoming/?lsp__id={_SPACEX_LSP_ID}"
        f"&limit=6&ordering=net&mode=detailed"
    )
    prev_results, prev_total = _fetch_previous_paginated(now)
    if not up and not prev_results:
        return None

    up_results = [r for r in (up or {}).get("results", []) if _is_spacex(r)]

    # "Next" = soonest upcoming whose net is in the future. LL2 sometimes
    # leaves a just-flown launch in the upcoming feed for a beat; skip any
    # whose net is already in the past.
    next_launch = None
    for r in up_results:
        net = r.get("net")
        try:
            net_dt = _dt.datetime.fromisoformat((net or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if net_dt > now:
            next_launch = _slim_launch(r)
            break

    previous_launch = _slim_launch(prev_results[0]) if prev_results else None
    upcoming_list = [_slim_launch(r) for r in up_results][:5]
    # Most-recent launched missions (with outcome) for the "recently flown"
    # panel. prev_results is newest-first.
    recent_list = [_slim_launch(r) for r in prev_results][:6]

    slim_prev = [_slim_launch(r) for r in prev_results]
    # SpaceX's own launch pages for the launches a reader sees (what is next,
    # what is coming, what just flew): the page address, the satellite count
    # SpaceX states, the booster's flight. Launch Library keeps the clock.
    try:
        prior = json.loads(_CACHE_PATH.read_text(encoding="utf-8")) if _CACHE_PATH.exists() else None
    except Exception:
        prior = None
    shown = [next_launch, previous_launch] + upcoming_list + recent_list + slim_prev[:6]
    # Recent Starship flights too: SpaceX writes a flight's recap days later.
    shown += [la for la in slim_prev[6:60] if _is_starship(la)]
    pages = spacex_pages.enrich(shown, spacex_pages.last_good_from(prior))
    logger.info("SpaceX launch pages: %(read)d read, %(kept)d kept from the last "
                "good file, %(none)d with no page", pages)
    if not _history_complete and isinstance(prior, dict) and prior.get("stats"):
        # The schedule is fresh; the history was only partly read. Every
        # count, series and the metrics file stay as the last full read left
        # them (nothing here is written to site/data).
        logger.warning("Launch history only partly read (%d launches): keeping the "
                       "last good counts and series.", len(slim_prev))
        out = {k: prior.get(k) for k in _HISTORY_KEYS}
        out.update({
            "next": next_launch,
            "previous": previous_launch or prior.get("previous"),
            "upcoming": upcoming_list,
            "recent": recent_list or prior.get("recent"),
            "source": "thespacedevs_ll2",
            "history_as_of": prior.get("history_as_of") or prior.get("updated_at"),
            "updated_at": now.isoformat(),
        })
        return out
    starship = merge_starship_record(_starship_flights(), slim_prev)
    sats_by_date = _starship_sats_by_date(starship)
    # Every month the fetched record covers in full is recomputed (the fetch
    # reaches back to 1 January of last year), so a change to the estimate
    # reaches the whole tracked series, not only the newest twelve months.
    full = _monthly_breakdown(slim_prev, _complete_months(slim_prev, now), sats_by_date)
    monthly = full[-12:]
    # Merge the fresh window into the growing committed dataset.
    cumulative_sats, cumulative_series = _update_metrics_timeseries(full, now)
    fleet = _fleet_payload(slim_prev, now, sats_by_date)
    fleet["cumulative_satellites_est"] = cumulative_sats
    sat_counts = _satellite_counts()  # one CelesTrak call → both numbers
    fleet["starlink_active"] = sat_counts.get("starlink")  # real count, or None
    fleet["total_active_satellites"] = sat_counts.get("total")  # real, or None
    fleet["boosters"] = _booster_stats(prev_results)  # reuse record watch
    annual = merge_annual_launches(_annual_launches(), slim_prev, now)
    _persist_curated_merges(starship, annual)
    return {
        "next": next_launch,
        "previous": previous_launch,
        "upcoming": upcoming_list,
        "recent": recent_list,
        "cadence_monthly": [{"month": b["month"], "count": b["launches"]} for b in monthly],
        "mass_monthly": [{"month": b["month"], "tonnes": b["mass_t"]} for b in monthly],
        "sats_cumulative_monthly": cumulative_series,
        "stats": _stats(slim_prev, now),
        "pads": _pad_breakdown(slim_prev, now),
        "fleet": fleet,
        "starship": starship,
        "annual_launches": annual,
        "total_launches": prev_total,
        "source": "thespacedevs_ll2",
        "updated_at": now.isoformat(),
    }


# What the hourly schedule refresh compares (Dec 20 2026): the cache is
# rewritten between pipeline runs only when the SCHEDULE moved. Timestamps and
# the live satellite counts change on every read and are not a reason to
# commit; the pipeline's own runs (no --if-changed) refresh those.
# What is counted from the launch HISTORY (the paginated read). A partial read
# never rewrites these.
_HISTORY_KEYS = ("cadence_monthly", "mass_monthly", "sats_cumulative_monthly", "stats",
                 "pads", "fleet", "starship", "annual_launches", "total_launches")

_SCHEDULE_KEYS = ("next", "previous", "upcoming", "recent", "stats", "cadence_monthly",
                  "starship", "annual_launches", "total_launches")


def schedule_fingerprint(payload: Optional[Dict[str, Any]]) -> str:
    """The parts of a payload a reader would notice changing, as one string."""
    if not isinstance(payload, dict):
        return ""
    return json.dumps({k: payload.get(k) for k in _SCHEDULE_KEYS}, sort_keys=True)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="api/spacex_launches.json")
    ap.add_argument("--if-changed", action="store_true",
                    help="Write nothing (cache and metrics left byte-identical) "
                         "unless the schedule itself changed.")
    args = ap.parse_args()

    out_path = _ROOT / args.out
    metrics_before = _METRICS_PATH.read_bytes() if _METRICS_PATH.exists() else None
    payload = build_payload()

    if args.if_changed and payload and out_path.exists():
        try:
            old = json.loads(out_path.read_text(encoding="utf-8"))
        except Exception:
            old = None
        if old is not None and schedule_fingerprint(old) == schedule_fingerprint(payload):
            # build_payload rewrote the metrics file's timestamp; put it back.
            if metrics_before is not None:
                _METRICS_PATH.write_bytes(metrics_before)
            logger.info("Schedule unchanged since %s; nothing written.", old.get("updated_at"))
            return 0

    if not payload or (not payload.get("next") and not payload.get("previous")):
        # Keep last-good cache; never overwrite with an empty result.
        if out_path.exists():
            logger.warning("Launch fetch empty — keeping existing %s", out_path)
            return 0
        logger.error("Launch fetch empty and no existing cache to keep.")
        return 0  # non-fatal: dashboard shows a friendly empty state

    # Keep last-good for the live CelesTrak counts: it rate-limits (1 dl / 2h),
    # so a transient None must not wipe previously-fetched real numbers.
    if out_path.exists():
        try:
            prev = json.loads(out_path.read_text(encoding="utf-8"))
            prev_fleet = prev.get("fleet") or {}
            for key in ("starlink_active", "total_active_satellites"):
                if (payload.get("fleet") or {}).get(key) is None and prev_fleet.get(key):
                    payload["fleet"][key] = prev_fleet[key]
                    logger.info("Kept last-good %s: %s", key, prev_fleet[key])
        except Exception:
            pass

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    nxt = payload.get("next") or {}
    logger.info(
        "Wrote %s — next: %s (%s), ytd: %s launches",
        out_path, nxt.get("name"), nxt.get("net"),
        payload.get("stats", {}).get("launches_ytd"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
