#!/usr/bin/env python3
"""Merge a pull request only on green checks; list the ones that were not (Nov 30 2026).

In November 2026 47 of the 150 pull requests merged into main had a failing
``test`` check on their head commit and 11 had none at all, so main was red
for ~280 hours and a red check stopped meaning anything. ``main`` has no
branch protection (the pipeline pushes to it ~100 times a day with the
default token), so the gate lives here until a ruleset enforces it.

  merge <number> [--method merge|squash]
      Refuse unless every gating check on the PR's head commit finished
      ``success`` (``skipped``/``neutral`` allowed) and ``test`` ran. Then
      merge through the REST API. Every Claude thread merges through this.
  audit [--days N]
      List merged PRs from the last N days whose head was not green. Exit 0
      always; prints a ``::warning::`` per PR for the nightly log.

Needs ``gh`` on PATH (authenticated). Only REST calls.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone

REPO = "Planetterrian/nerranetwork"
# Job names (check-run names) of the merge gate. ``test`` must be present;
# the others gate when they ran (a paths filter can skip vitest).
REQUIRED = "test"
GATING = {"test", "curriculum", "playwright", "vitest"}
PASSING = {"success", "skipped", "neutral"}


def gh(path: str, *args: str) -> object:
    out = subprocess.run(["gh", "api", path, *args], check=True,
                         capture_output=True, text=True).stdout
    return json.loads(out) if out.strip() else {}


def head_checks(sha: str) -> dict[str, list[str | None]]:
    """{check name: [conclusion of each run]} for the gating names."""
    runs = gh(f"repos/{REPO}/commits/{sha}/check-runs?per_page=100")
    found: dict[str, list[str | None]] = {}
    ordered = sorted(runs.get("check_runs", []),
                     key=lambda r: r.get("started_at") or "", reverse=True)
    for run in ordered:
        name = run.get("name", "")
        base = name.split(" (", 1)[0]  # matrix jobs: "vitest (gallery)"
        if base in GATING:
            found.setdefault(name, []).append(
                run.get("conclusion") if run.get("status") == "completed" else "pending")
    return found


def verdict(checks: dict[str, list[str | None]]) -> list[str]:
    """Reasons the head is not green; empty means green.

    A name is judged by its LAST run: a re-run that passed clears an earlier
    failure on the same commit."""
    problems = []
    if not any(n == REQUIRED for n in checks):
        problems.append(f"'{REQUIRED}' never ran on this commit")
    for name, conclusions in sorted(checks.items()):
        last = conclusions[0]  # newest run first (sorted by started_at)
        if last not in PASSING:
            problems.append(f"{name}: {last}")
    return problems


def cmd_merge(number: int, method: str) -> int:
    pr = gh(f"repos/{REPO}/pulls/{number}")
    if pr.get("merged"):
        print(f"#{number} is already merged")
        return 0
    problems = verdict(head_checks(pr["head"]["sha"]))
    if problems:
        print(f"Refusing to merge #{number}: its checks are not green.")
        for p in problems:
            print(f"  - {p}")
        print("Fix the failure (or, if it is a live-data test, move it to "
              "tests/live_data_tests.txt with a reason) and re-run.")
        return 1
    data = [c for c in gh(f"repos/{REPO}/commits/{pr['head']['sha']}/check-runs?per_page=100")
            .get("check_runs", []) if c.get("name") == "data" and c.get("conclusion") == "failure"]
    if data:
        # Advisory, never blocking: the live-data tests also fail on main
        # whenever an episode trips them. Say so, so the merger compares.
        print("Note: Data checks failed on this PR. If main's latest Data "
              "checks pass, this PR broke a live-data test; look before merging.")
    gh(f"repos/{REPO}/pulls/{number}/merge", "-X", "PUT", "-f", f"merge_method={method}")
    print(f"Merged #{number} on green checks")
    return 0


def cmd_audit(days: int) -> int:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    bad = 0
    for page in range(1, 6):
        pulls = gh(f"repos/{REPO}/pulls?state=closed&sort=updated&direction=desc"
                   f"&per_page=100&page={page}")
        if not pulls:
            break
        for pr in pulls:
            merged = pr.get("merged_at")
            if not merged or datetime.fromisoformat(merged.replace("Z", "+00:00")) < since:
                continue
            problems = verdict(head_checks(pr["head"]["sha"]))
            if problems:
                bad += 1
                print(f"::warning::#{pr['number']} merged {merged[:10]} without green "
                      f"checks: {'; '.join(problems)}")
    print(f"{bad} pull request(s) merged without green checks in the last {days} days")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Merge only on green checks")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("merge")
    m.add_argument("number", type=int)
    m.add_argument("--method", default="merge", choices=("merge", "squash", "rebase"))
    a = sub.add_parser("audit")
    a.add_argument("--days", type=int, default=7)
    args = ap.parse_args(argv)
    if args.cmd == "merge":
        return cmd_merge(args.number, args.method)
    return cmd_audit(args.days)


if __name__ == "__main__":
    sys.exit(main())
