#!/usr/bin/env python3
"""Compare the deployed scheduler Worker's slot table with the committed one.

The Worker fires whatever was last deployed. On 2026-09-24 a redeploy from a
stale checkout left nine newly scheduled shows off the live table; the deploy
output looked healthy, the old slots fired on the minute, and the new shows
simply never ran until GitHub's hours-late cron fallback picked them up. Nothing
watched for it, because every guard compared two files in the repo.

This reads the Worker's ``GET /`` (set the repo variable ``SCHEDULER_STATUS_URL``
to its ``*.workers.dev`` URL; see ``workers/scheduler/README.md``) and diffs its
``slots`` against ``workers/scheduler/src/index.ts`` — both on Eastern wall
time since Oct 17 2026 (a Worker still answering UTC ``"09:16Z"`` rows is
named as deployed before the Eastern schedule). Loud but non-blocking:
a drift prints a ``::warning::`` annotation naming each missing / extra /
changed slot and says how to fix it (``git pull && npx wrangler deploy`` in
``workers/scheduler``). ``--strict`` exits non-zero instead. An unset variable
is a one-line no-op, never a failure.

    python scripts/check_scheduler_deploy.py
    SCHEDULER_STATUS_URL=https://nerra-scheduler.<acct>.workers.dev python scripts/check_scheduler_deploy.py --strict
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.scheduler_slots import (  # noqa: E402
    SLOT_TZ, has_drift, slot_drift, slots_from_status, status_clocks, worker_slots,
)

ENV_VAR = "SCHEDULER_STATUS_URL"
FIX = "cd workers/scheduler && git pull && npx wrangler deploy"


def fetch_status(url: str, timeout: float = 20.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "nerra-deploy-check"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def _fmt(slot) -> str:
    h, m, f = slot
    return f"{h:02d}:{m:02d} ET" + (f" ({f})" if f else "")


def check(payload: dict, committed: Optional[dict] = None) -> tuple[bool, list[str]]:
    """``(ok, lines)`` — pure; the tests drive this with a fake payload."""
    committed = committed if committed is not None else worker_slots()
    live = slots_from_status(payload)
    lines: list[str] = []
    if not live:
        other = {k: v for k, v in status_clocks(payload).items() if k != SLOT_TZ}
        if other:
            clocks = ", ".join(f"{n} on {k}" for k, n in sorted(other.items()))
            lines.append(f"deployed Worker reports its slots on another clock ({clocks}), "
                         f"not {SLOT_TZ} — it predates the Eastern schedule; redeploy")
        else:
            lines.append("deployed Worker returned no slot table (old build, or not the status page)")
        return False, lines
    drift = slot_drift(committed, live)
    for show, slot in sorted(drift["missing_live"].items()):
        lines.append(f"missing on the live Worker: {show} @ {_fmt(slot)}")
    for show, slot in sorted(drift["extra_live"].items()):
        lines.append(f"live but not committed: {show} @ {_fmt(slot)}")
    for show, both in sorted(drift["changed"].items()):
        lines.append(f"changed: {show} committed {_fmt(both['committed'])} live {_fmt(both['live'])}")
    if not has_drift(drift):
        lines.append(f"deployed slot table matches the source ({len(live)} slots)")
        return True, lines
    return False, lines


#: Dispatches that are not SLOTS rows and so are invisible to ``check``.
#: Each is a key the Worker's status page prints once the build that carries
#: it is deployed (Nov 24 2026: the Daily Audit dispatch).
EXTRA_DISPATCH_KEYS = {"AUDIT_DISPATCH": "audit_dispatch",
                       "TIMED_DISPATCHES": "timed_dispatches"}


def missing_extra_dispatches(payload: dict, source: Optional[str] = None) -> list[str]:
    """Constants the committed Worker dispatches that the live one does not
    report. A Worker older than a dispatch simply never fires it, and nothing
    else would say so — the audit would go on arriving hours late."""
    if source is None:
        source = (ROOT / "workers" / "scheduler" / "src" / "index.ts").read_text(encoding="utf-8")
    return [const for const, key in sorted(EXTRA_DISPATCH_KEYS.items())
            if f"const {const} = " in source and not payload.get(key)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--strict", action="store_true", help="exit 1 on drift or an unreachable Worker")
    ap.add_argument("--url", default=None, help=f"override ${ENV_VAR}")
    args = ap.parse_args(argv)
    url = (args.url or os.environ.get(ENV_VAR, "")).strip()
    if not url:
        print(f"{ENV_VAR} is not set — scheduler deploy check skipped (set the repo "
              "variable to the Worker's *.workers.dev URL to enable it)")
        return 0
    try:
        payload = fetch_status(url)
    except Exception as exc:  # noqa: BLE001 — network trouble is a warning, not a failure
        msg = f"scheduler Worker status unreachable at {url}: {exc}"
        print(f"::warning::{msg}")
        return 1 if args.strict else 0
    ok, lines = check(payload)
    for line in lines:
        print(line)
    missing = missing_extra_dispatches(payload)
    if missing:
        print(f"::warning::scheduler Worker deploy drift — the live Worker does not carry "
              f"{', '.join(missing)} from workers/scheduler/src/index.ts, so that "
              f"dispatch never fires; fix: {FIX}")
        ok = False if args.strict else ok
        if args.strict:
            return 1
    if ok:
        return 0
    print(f"::warning::scheduler Worker deploy drift — the live slot table does not match "
          f"workers/scheduler/src/index.ts ({len(lines)} difference(s)); fix: {FIX}")
    return 1 if args.strict else 0


if __name__ == "__main__":
    raise SystemExit(main())
