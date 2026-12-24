#!/usr/bin/env python3
"""Fetch the first-party landing and signup counts into ``api/land_counts.json``.

Dec 8 2026. GA4 runs in Consent Mode, so a first visit that never pressed
"Accept" (the YouTube viewer or podcast listener the Nerra Daily ask is for)
never becomes a GA4 session, and a week of the ask read as 0 clicks. The
gallery Worker now counts, with no cookie and no identifier, every landing
from one of our own tagged links (``nn-...`` and cross-brand ``<x>_x_<y>``
campaigns, with their placement) and every address a show says on air typed
in by hand, plus each brand-new subscriber under their first touch
(``workers/gallery/src/landings.ts``). This reads them.

The file holds integers under campaign ids only (a campaign names a show, an
episode and a surface, never a person). It is committed publicly.

Clean no-op without a token: an existing file is left untouched rather than
overwritten with an empty one, because a host that cannot authenticate must
not look like a network nobody visited.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
log = logging.getLogger("fetch_land_counts")

API_BASE = os.environ.get("PERSONAL_API_BASE", "https://api.nerranetwork.com")
DEFAULT_OUT = REPO_ROOT / "api" / "land_counts.json"
SCHEMA_VERSION = 1
HTTP_TIMEOUT = 60


def fetch(days: int) -> Optional[Dict[str, Any]]:
    token = (os.environ.get("PERSONAL_DEMAND_TOKEN")
             or os.environ.get("PERSONAL_ADMIN_TOKEN") or "").strip()
    if not token:
        log.info("land counts: no counts token in the environment; skipped")
        return None
    import requests
    try:
        resp = requests.get(
            f"{API_BASE}/api/land-counts", params={"days": str(days)},
            headers={"Authorization": f"Bearer {token}"}, timeout=HTTP_TIMEOUT,
        )
    except Exception as exc:  # noqa: BLE001 — a fetch must never fail the night
        log.warning("land counts: request failed: %s", exc)
        return None
    if resp.status_code != 200:
        # 404 until the Worker carrying /api/land-counts is deployed.
        log.warning("land counts: HTTP %s", resp.status_code)
        return None
    try:
        data = resp.json()
    except ValueError:
        log.warning("land counts: unreadable body")
        return None
    return data if data.get("ok") else None


def summarise(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Totals by key over the window, keeping the per-day rows."""
    def totals(by_day: Dict[str, Dict[str, int]]) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for counts in (by_day or {}).values():
            for key, n in (counts or {}).items():
                if isinstance(n, int) and n > 0:
                    out[key] = out.get(key, 0) + n
        return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))

    landings = raw.get("landings") or {}
    signups = raw.get("signups") or {}
    return {
        "schema_version": SCHEMA_VERSION,
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "window_days": raw.get("days"),
        "since": raw.get("since"),
        "landings_by_key": totals(landings),
        "signups_by_key": totals(signups),
        "landings_by_day": landings,
        "signups_by_day": signups,
        "notes": [
            "First-party counts from the gallery Worker: one per tab per tagged "
            "landing or typed spoken address, counted when the visitor first "
            "taps, clicks, types or turns the wheel (a page that is only "
            "loaded, or that only scrolled to its own anchor, is not "
            "counted), and one per brand-new subscriber under their first "
            "touch. No cookie, no identifier.",
            "Keys: '<campaign>~<placement>' for a tagged link, "
            "'spoken:<path>' for an address said on air.",
            "Landing counts start on the day the hand gate went live "
            "(the merge after Dec 23 2026); days before it are absent, not "
            "zero. Dec 16 to that day counted an automated visitor that "
            "opens every new link, and are never read.",
        ],
    }


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--days", type=int, default=90)
    args = ap.parse_args(argv)
    raw = fetch(args.days)
    if raw is None:
        return 0
    data = summarise(raw)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    log.info("land counts: %d landing keys, %d signup keys -> %s",
             len(data["landings_by_key"]), len(data["signups_by_key"]), args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
