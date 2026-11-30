#!/usr/bin/env python3
"""Keep tests/live_data_tests.txt true (Nov 30 2026).

A probe run (``pytest -p tests._live_data_probe --live-data-report=R``)
writes one JSON report per xdist worker: ``{nodeid: [generated paths]}``.

  --check R...   exit 1 and name every test that read pipeline output but is
                 not on the list (the merge gate would go red on tomorrow's
                 episode). Entries that no longer read anything are reported
                 as information only: a test that stopped reading live data
                 by design moves back to the gate in a reviewed edit, never
                 automatically.
  --write R...   print the list the reports imply (sorted, test-function
                 level: parametrized cases collapse to their function).

Collection-time reads (``COLLECT::<file>``) are reported separately: a module
that reads live data at import can fail collection, and a marker cannot
deselect a collection error, so such a module must read lazily.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIST = ROOT / "tests" / "live_data_tests.txt"


def load_reports(paths: list[Path]) -> dict[str, list[str]]:
    merged: dict[str, set[str]] = {}
    for p in paths:
        for nodeid, files in json.loads(p.read_text(encoding="utf-8")).items():
            merged.setdefault(nodeid, set()).update(files)
    return {k: sorted(v) for k, v in merged.items()}


def function_ids(report: dict[str, list[str]]) -> set[str]:
    return {k.split("[", 1)[0] for k in report if not k.startswith("COLLECT::")}


def listed() -> set[str]:
    if not LIST.exists():
        return set()
    return {line.strip() for line in LIST.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")}


def covered(nodeid: str, entries: set[str]) -> bool:
    return nodeid in entries or any(nodeid.startswith(e + "::") for e in entries)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    ap.add_argument("reports", nargs="+", type=Path)
    args = ap.parse_args(argv)

    report = load_reports(args.reports)
    readers = function_ids(report)
    collect = sorted(k[len("COLLECT::"):] for k in report if k.startswith("COLLECT::"))

    if args.write:
        for nodeid in sorted(readers):
            print(nodeid)
        return 0

    entries = listed()
    missing = sorted(n for n in readers if not covered(n, entries))
    stale = sorted(e for e in entries
                   if not any(n == e or n.startswith(e + "::") for n in readers))
    for f in collect:
        print(f"::warning::{f} reads pipeline output at import; read it inside the test instead")
    for e in stale:
        print(f"info: listed but read no pipeline output in this run: {e}")
    if missing:
        print(f"::error::{len(missing)} test(s) read pipeline output but are not in "
              f"tests/live_data_tests.txt, so a new episode can turn the merge gate red:")
        for n in missing:
            files = report.get(n) or next(v for k, v in report.items() if k.split('[', 1)[0] == n)
            print(f"  {n}  ({', '.join(files[:3])}{' ...' if len(files) > 3 else ''})")
        return 1
    print(f"ok: {len(readers)} live-data test functions, all listed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
