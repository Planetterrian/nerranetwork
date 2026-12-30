"""A day's testing stays inside an xAI budget (Dec 28 2026 spending review).

December's receipts were $1,550 for 28 days while the shows' committed credit
files added up to about $400. The six days with the most top-ups were the
days threads tested the most: 41 branch rehearsals on Dec 1 ($300 of top-ups
that day), 38 on Dec 7, 208 Nerra Voices rehearsal runs on Dec 26-27 and 44
bench runs on Dec 28, when the account ran dry and the shows stopped.
Rehearsals, benches and probes write nothing to the committed record, so
nothing counted them and nothing stopped them.

Every workflow that spends credit on a test runs this first. It counts the
testing runs of the last 24 hours from the Actions API (no xAI call), prices
each from the measured cost of its kind, and stops the run once the day's
estimate has reached the budget, unless the run was dispatched with
``over_budget: true``. A test is never blocked outright, it is only made a
deliberate choice; a show's real episode never runs this.

The budget is the repo variable ``XAI_TEST_BUDGET_DAILY_USD`` (default
``DEFAULT_BUDGET_USD``); ``0`` turns the check off. The prices are estimates
from runs measured in December 2026 (``docs/xai_spending.md``); a run
shorter than ``FREE_UNDER_MINUTES`` is counted as free, because that is a
run this gate (or a cancel) stopped before it spent anything.
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import os
import sys
from typing import Callable, Iterable, Optional

logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
logger = logging.getLogger(__name__)

DEFAULT_BUDGET_USD = 25.0
WINDOW_HOURS = 24
FREE_UNDER_MINUTES = 2.0

#: Measured or estimated xAI cost of one testing run, by workflow file.
#: A callable prices a run from its title when one workflow runs several kinds.
SHOW_REHEARSAL_USD = 1.60   # run-show rehearse=true, no video (Dec 28 measure: $1.40-1.80)
SHOW_TEST_RUN_USD = 0.60    # run-show test_mode: fetch + digest only (estimate)
VIDEO_REHEARSAL_USD = 2.00  # render-video rehearse=true: scenes + motion (estimate)
VOICES_TIER_USD = {
    "voice": 2.53,        # 15 min of Voice Agent at $0.08/min, both ends (measured)
    "table_read": 2.00,   # a practice pair of hours in text (measured)
    "line_bench": 3.00,   # 60 moments, two arms (measured)
}
VOICES_OTHER_USD = 1.00     # room_reader, question_bench, exams, studies (estimate)


def _voices_price(run: dict) -> float:
    title = str(run.get("display_title") or "")
    for tier, price in VOICES_TIER_USD.items():
        if f"rehearsal: {tier}" in title.lower():
            return price
    if run.get("event") == "schedule":
        return VOICES_TIER_USD["voice"]
    return VOICES_OTHER_USD


def _show_price(run: dict) -> float:
    title = str(run.get("display_title") or "")
    if title.startswith("Rehearsal"):
        return SHOW_REHEARSAL_USD
    if title.startswith("Test run"):
        return SHOW_TEST_RUN_USD
    if run.get("head_branch") not in (None, "", "main"):
        return SHOW_REHEARSAL_USD
    return 0.0  # a real episode: recorded in its credit file, never a test


def _video_price(run: dict) -> float:
    title = str(run.get("display_title") or "")
    if "(rehearsal)" not in title:
        return 0.0
    # Since #2094 a rehearsal shows the episode's own pictures and buys none
    # (measured on Tesla Dec 28 with both dubs: $0.06 of text calls).
    return VIDEO_REHEARSAL_USD if "new pictures" in title else 0.10


DUB_REHEARSAL_USD = 0.60    # multilingual rehearse_episode: two tracks translated and voiced (estimate)


def _dub_price(run: dict) -> float:
    # Only a rehearsal is a test; the sweep's real tracks are in credit files.
    title = str(run.get("display_title") or "")
    return DUB_REHEARSAL_USD if title.startswith("Dub rehearsal") else 0.0


PRICES: "dict[str, float | Callable[[dict], float]]" = {
    "multilingual.yml": _dub_price,
    "run-show.yml": _show_price,
    "render-video.yml": _video_price,
    "nerra_voices_rehearsal.yml": _voices_price,
    "lead-bench.yml": 1.90,
    "item-bench.yml": 2.00,
    "essay-bench.yml": 0.90,
    "missed-stories-bench.yml": 0.25,
    "scene-bench.yml": 0.20,
    "rehearse-personal.yml": 1.00,
    "probe-audio-chain.yml": 0.10,
    "probe-tts-tags.yml": 0.10,
    "probe-x-search.yml": 0.20,
}


def _minutes(run: dict) -> float:
    try:
        start = dt.datetime.fromisoformat(str(run["run_started_at"]).replace("Z", "+00:00"))
        end = dt.datetime.fromisoformat(str(run["updated_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return 0.0
    return max(0.0, (end - start).total_seconds() / 60.0)


def run_price(workflow: str, run: dict) -> float:
    """Estimated xAI cost of one past run of ``workflow``."""
    rule = PRICES.get(workflow)
    if rule is None:
        return 0.0
    if run.get("status") == "completed" and _minutes(run) < FREE_UNDER_MINUTES:
        return 0.0
    return float(rule(run) if callable(rule) else rule)


def estimate(runs_by_workflow: "dict[str, Iterable[dict]]", *,
             exclude_run_id: Optional[int] = None) -> "tuple[float, dict[str, tuple[int, float]]]":
    """The day's testing estimate and a per-workflow (runs, dollars) breakdown."""
    total = 0.0
    detail: "dict[str, tuple[int, float]]" = {}
    for workflow, runs in runs_by_workflow.items():
        n, usd = 0, 0.0
        for run in runs:
            if exclude_run_id is not None and run.get("id") == exclude_run_id:
                continue
            price = run_price(workflow, run)
            if price > 0:
                n += 1
                usd += price
        if n:
            detail[workflow] = (n, round(usd, 2))
        total += usd
    return round(total, 2), detail


def fetch_runs(since: dt.datetime) -> "dict[str, list[dict]]":
    """Runs of every priced workflow created since ``since`` (Actions API)."""
    import json
    import urllib.error
    import urllib.parse
    import urllib.request

    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "xai-test-budget"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    created = since.strftime(">=%Y-%m-%dT%H:%M:%SZ")
    out: "dict[str, list[dict]]" = {}
    for workflow in PRICES:
        runs: "list[dict]" = []
        for page in range(1, 11):
            query = urllib.parse.urlencode({"created": created, "per_page": 100, "page": page})
            req = urllib.request.Request(
                f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/runs?{query}",
                headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - fixed host
                    batch = json.load(resp).get("workflow_runs") or []
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    break
                raise
            runs.extend(batch)
            if len(batch) < 100:
                break
        out[workflow] = runs
    return out


def budget_usd() -> float:
    raw = (os.environ.get("XAI_TEST_BUDGET_DAILY_USD") or "").strip()
    try:
        return float(raw) if raw else DEFAULT_BUDGET_USD
    except ValueError:
        return DEFAULT_BUDGET_USD


def check(spent: float, detail: dict, *, budget: float, over_budget: bool) -> bool:
    """True when the run may go ahead."""
    lines = ", ".join(f"{wf} {n} (${usd:.2f})" for wf, (n, usd) in sorted(detail.items()))
    if budget <= 0:
        logger.info("xAI testing budget off; last %dh: $%.2f (%s)", WINDOW_HOURS, spent, lines or "none")
        return True
    if spent < budget:
        logger.info("xAI testing in the last %dh: about $%.2f of the $%.2f daily budget (%s)",
                    WINDOW_HOURS, spent, budget, lines or "none")
        return True
    if over_budget:
        logger.warning("::warning::xAI testing in the last %dh is about $%.2f, past the $%.2f "
                       "budget; going ahead because over_budget is set (%s)",
                       WINDOW_HOURS, spent, budget, lines)
        return True
    logger.error("::error::xAI testing in the last %dh is about $%.2f, past the $%.2f daily "
                 "budget (%s). The shows and the tests share one xAI balance. Re-run with "
                 "over_budget: true if this test is needed today, for example before a booked "
                 "interview or a merge that cannot wait.", WINDOW_HOURS, spent, budget, lines)
    return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--over-budget", default="false",
                    help="'true' lets a run past the budget go ahead")
    args = ap.parse_args(argv)
    over = str(args.over_budget).strip().lower() == "true"
    budget = budget_usd()
    now = dt.datetime.now(dt.timezone.utc)
    try:
        runs = fetch_runs(now - dt.timedelta(hours=WINDOW_HOURS))
    except Exception as exc:  # noqa: BLE001 - an unread count never blocks a test
        logger.warning("::warning::xAI testing budget not checked: could not read the "
                       "Actions runs (%s)", exc)
        return 0
    own = os.environ.get("GITHUB_RUN_ID")
    spent, detail = estimate(runs, exclude_run_id=int(own) if own and own.isdigit() else None)
    return 0 if check(spent, detail, budget=budget, over_budget=over) else 1


if __name__ == "__main__":
    raise SystemExit(main())
