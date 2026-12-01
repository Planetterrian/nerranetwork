"""A month's Age of AI rehearsals stay inside a budget (Dec 1 2026 cost pass).

November's 20 rehearsal rooms cost $30 of Voice Agent time, more than the five
real interviews ($11). Each rehearsal commits a credit file
(``digests/age_of_ai/credit_usage_<date>_rehearsal_<id>.json``), so the month
to date is a sum over the committed record, no API call.

The rehearsal workflow runs this before any room. Past the budget it stops
the run with a message, unless the run was dispatched with
``over_budget: true``: a rehearsal before a booked interview is never blocked,
it is only made a deliberate choice.

The budget is the repo variable ``VOICES_REHEARSAL_BUDGET_USD`` (default
``DEFAULT_BUDGET_USD``); ``0`` turns the check off.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import sys
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
CREDIT_DIR = ROOT / "digests" / "age_of_ai"
DEFAULT_BUDGET_USD = 15.0


def _file_cost(path: Path) -> float:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0.0
    total = 0.0
    for svc in (data.get("services") or {}).values():
        if isinstance(svc, dict):
            try:
                total += float(svc.get("estimated_cost_usd") or svc.get("total_cost_usd") or 0)
            except (TypeError, ValueError):
                continue
    return total


def month_to_date(today: dt.date, credit_dir: Path = CREDIT_DIR) -> "tuple[float, int]":
    """Rehearsal spend and room count for ``today``'s calendar month (UTC)."""
    prefix = f"credit_usage_{today:%Y-%m}-"
    files = [p for p in credit_dir.glob(f"{prefix}*_rehearsal_*.json")]
    return round(sum(_file_cost(p) for p in files), 2), len(files)


def budget_usd() -> float:
    raw = (os.environ.get("VOICES_REHEARSAL_BUDGET_USD") or "").strip()
    try:
        return float(raw) if raw else DEFAULT_BUDGET_USD
    except ValueError:
        return DEFAULT_BUDGET_USD


def check(today: dt.date, *, over_budget: bool, budget: float,
          credit_dir: Path = CREDIT_DIR) -> bool:
    """True when the run may go ahead."""
    spent, rooms = month_to_date(today, credit_dir)
    if budget <= 0:
        logger.info("rehearsal budget off; %d room file(s), $%.2f this month", rooms, spent)
        return True
    if spent < budget:
        logger.info("rehearsals this month: $%.2f of $%.2f (%d room files)", spent, budget, rooms)
        return True
    if over_budget:
        logger.warning("rehearsals this month: $%.2f, past the $%.2f budget; "
                       "going ahead because over_budget is set", spent, budget)
        return True
    logger.error("rehearsals this month: $%.2f, past the $%.2f budget (%d room files). "
                 "Re-run with over_budget: true if this rehearsal is needed, for example "
                 "before a booked interview.", spent, budget, rooms)
    return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--over-budget", default="false",
                    help="'true' lets a run past the budget go ahead")
    args = ap.parse_args(argv)
    ok = check(dt.datetime.now(dt.timezone.utc).date(),
               over_budget=str(args.over_budget).lower() == "true",
               budget=budget_usd())
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
