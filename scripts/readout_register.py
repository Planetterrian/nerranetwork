#!/usr/bin/env python3
"""Read the experiments register on the reading side — nightly.

``docs/experiments.yaml`` is the discipline "know your readout date before
you ship". By the Nov 3 2026 review it held 194 entries, 118 of them
``reading``/``decide`` and 74 past their readout — the oldest due Oct 15 —
and the dashboard rendered the overdue count as one warning string nothing
acted on. The three readouts that would have changed a decision that month
(the grok-4.6 latency gate, hook-leads-body, Also Today) sat past their
dates until a reader computed them by hand.

This script is the machine on the reading side. For every ``reading`` /
``decide`` entry whose readout date has arrived it prints, and writes to
``api/register_readouts.json``:

* ``with_metric`` — the entry names a live metric the dashboard computes:
  the LIVE value (``scripts.generate_dashboard._experiment_live_metrics``)
  beside ``baseline`` and ``target``, so the readout is one glance;
* ``needs_human_read`` — no metric: the ``target`` text, the
  ``readout_plan`` when the entry has one, and the days overdue.

It also lists, under ``notes_not_experiments``, every entry shipped on or
after ``REGISTER_READABLE_SINCE`` that carries neither a computable metric
nor ``criteria`` plus a ``readout_plan`` naming the file or command that
answers it — the CI rule in ``tests/test_dashboard_growth.py`` binds those
(an entry with neither is a note, not an experiment).

**It reads; the only thing it writes is its own JSON.** It never edits the
register: a readout the script drafts is a DRAFT the next review confirms
(the judgement is human), and the outcome goes into the register by hand.

**Nov 24 2026 — the machine also scores what it can.** 102 of 103 due
readouts were overdue and the 19 with a live metric were never read
against their target, because the target is prose. An entry may now carry
``target_rule`` — one comparison on its own metric, ``">= 0.9"``,
``"<= 0.22"``, ``"> 35"`` — and each due metric row gets a ``verdict``:
``hit`` / ``miss`` when the live value is a number, ``unmeasured`` when it
is null (never a fake miss), ``no_rule`` when the entry states none. The
verdict is still a DRAFT for the record (the outcome goes into the register
by hand), but a miss is now listed under ``misses`` for the Monday review
to act on, and ``stale_no_path`` lists the entries ``STALE_DAYS`` past
readout with neither a metric nor an outcome — candidates to close as
unmeasured, never closed by this script. Entries shipped on/after
``TARGET_RULE_SINCE`` that name a metric must state a ``target_rule``.

``--strict`` exits 1 when any entry is ``STRICT_OVERDUE_DAYS`` (14) or more
days past its readout with neither an ``outcome`` nor a ``metric`` — the
nightly step turns that into a ``::warning::``; the file is written either
way.

Consumers: the Mission Control card "Readouts due" (``management.html``
fetches ``api/register_readouts.json``), and
``tests/test_review_loop_2026_11_03.py``.

Usage::

    python scripts/readout_register.py
    python scripts/readout_register.py --strict --out api/register_readouts.json
    python scripts/readout_register.py --today 2026-11-04 --dry-run
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.readout_audience import AudienceSources  # noqa: E402
from scripts.readout_audience import summary_line as audience_line  # noqa: E402

#: The statuses whose readout can be due. ``done`` is the record.
OPEN_STATUSES = ("reading", "decide")

#: ``--strict`` fails on an entry this many days past its readout with
#: neither an ``outcome`` nor a ``metric``.
STRICT_OVERDUE_DAYS = 14

#: The CI rule's effective date: an entry SHIPPED on or after this date must
#: carry a computable ``metric`` OR ``criteria`` plus a ``readout_plan``.
#: Every entry the six-month review registered on 2026-11-03 carries one or
#: the other; entries before it are never a defect.
REGISTER_READABLE_SINCE = _dt.date(2026, 11, 3)

#: Key under which the register carries a readout's conclusion. An entry
#: with an outcome is read — it may stay ``reading`` while the register's
#: owner moves it to ``done``.
OUTCOME_KEYS = ("outcome", "interim")

#: Nov 24 2026: an entry shipped on/after this date that names a ``metric``
#: must state its success as a ``target_rule`` the machine can score.
TARGET_RULE_SINCE = _dt.date(2026, 11, 24)

#: ``stale_no_path``: days past readout with neither metric nor outcome.
STALE_DAYS = 30

_RULE_RE = re.compile(r"^\s*(<=|>=|<|>|==)\s*(-?\d+(?:\.\d+)?)\s*$")


def parse_target_rule(rule: Any) -> Optional[Tuple[str, float]]:
    """``">= 0.9"`` -> ``(">=", 0.9)``; None when absent; ValueError when
    present but not one comparison against a number."""
    text = _text(rule)
    if not text:
        return None
    m = _RULE_RE.match(text)
    if not m:
        raise ValueError(f"target_rule {text!r} is not '<op> <number>' "
                         "(op one of <=, >=, <, >, ==)")
    return m.group(1), float(m.group(2))


def verdict_for(rule: Any, live: Any) -> str:
    """hit | miss | unmeasured | no_rule | bad_rule for one metric row."""
    try:
        parsed = parse_target_rule(rule)
    except ValueError:
        return "bad_rule"
    if parsed is None:
        return "no_rule"
    if isinstance(live, bool) or not isinstance(live, (int, float)):
        return "unmeasured"
    op, value = parsed
    ok = {"<=": live <= value, ">=": live >= value, "<": live < value,
          ">": live > value, "==": live == value}[op]
    return "hit" if ok else "miss"


def target_rule_defect(entry: Dict[str, Any],
                       since: _dt.date = TARGET_RULE_SINCE) -> Optional[str]:
    """Why an entry's ``target_rule`` is unusable, or None. A malformed rule
    is a defect on any entry; a missing one only on a metric entry shipped
    on/after *since*."""
    try:
        parsed = parse_target_rule(entry.get("target_rule"))
    except ValueError as exc:
        return str(exc)
    if parsed is not None:
        if not _text(entry.get("metric")):
            return "target_rule without a metric to compare it to"
        return None
    shipped = _as_date(entry.get("shipped"))
    if _text(entry.get("metric")) and shipped is not None and shipped >= since:
        return "names a metric but no target_rule the readout can score"
    return None


def _as_date(value: Any) -> Optional[_dt.date]:
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    try:
        return _dt.date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _text(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())


def load_register(path: Path) -> List[Dict[str, Any]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entries = data.get("experiments") if isinstance(data, dict) else data
    return [e for e in (entries or []) if isinstance(e, dict) and e.get("id")]


def has_outcome(entry: Dict[str, Any]) -> bool:
    return any(_text(entry.get(k)) for k in OUTCOME_KEYS)


def awaiting_decision(entry: Dict[str, Any]) -> bool:
    """True when the result was read and a person now has to decide: status
    ``decide`` with an ``outcome``. More reading cannot clear it, so it is
    counted apart from the overdue readouts (Dec 27 2026)."""
    return str(entry.get("status") or "") == "decide" and bool(
        _text(entry.get("outcome")))


#: A repo path inside a readout plan: ``api/x.json``, ``digests/<slug>/y*.json``.
_PLAN_PATH_RE = re.compile(
    r"(?<![\w/.])(?:api|digests|docs|scripts|shows|claims|\.github)/[\w./*<>{},-]+")

#: An entry SHIPPED on or after this date and without a metric must name at
#: least one file in its readout_plan that is in the repository.
PLAN_FILE_SINCE = _dt.date(2026, 12, 27)


def plan_file_defect(entry: Dict[str, Any], root: Path,
                     since: _dt.date = PLAN_FILE_SINCE) -> Optional[str]:
    """Why an entry's ``readout_plan`` cannot be followed, or None.

    Dec 27 2026: several plans pointed at a log or a listen that was never
    recorded, and their entries closed as "never collected" weeks later. A
    plan may still name Actions logs, but at least one path in it must match
    a file in the repository (``<slug>`` and ``{a,b}`` read as wildcards).
    """
    shipped = _as_date(entry.get("shipped"))
    if shipped is None or shipped < since or _text(entry.get("metric")):
        return None
    paths = []
    for raw in _PLAN_PATH_RE.findall(_text(entry.get("readout_plan"))):
        pattern = re.sub(r"<[^>]*>|\{[^}]*\}", "*", raw).rstrip(".,-{<")
        paths.append(pattern)
        try:
            if next(root.glob(pattern), None) is not None:
                return None
        except ValueError:
            continue
    if not paths:
        return "readout_plan names no file in the repository"
    return "readout_plan names only files that do not exist: " + ", ".join(paths)


def readability_defect(entry: Dict[str, Any], computable: Iterable[str],
                       since: _dt.date = REGISTER_READABLE_SINCE) -> Optional[str]:
    """Why an entry shipped on/after *since* is a note, not an experiment.

    None when the entry is readable: it names a ``metric`` the dashboard
    computes, or it carries ``criteria`` AND a ``readout_plan`` naming the
    file or command that answers it. Entries shipped before *since* are
    never a defect (the rule binds new entries only).
    """
    shipped = _as_date(entry.get("shipped"))
    if shipped is None or shipped < since:
        return None
    metric = _text(entry.get("metric"))
    if metric:
        if metric in set(computable):
            return None
        return f"names metric {metric!r} the dashboard does not compute"
    if _text(entry.get("criteria")) and _text(entry.get("readout_plan")):
        return None
    missing = [k for k in ("criteria", "readout_plan") if not _text(entry.get(k))]
    return ("no metric and no " + " + ".join(missing)
            + " — a note, not an experiment")


def build_readouts(entries: List[Dict[str, Any]], live: Dict[str, Any],
                   today: _dt.date, audience: Any = None) -> Dict[str, Any]:
    """The readout record: due entries split by whether a machine can read them.

    *audience* (``scripts.readout_audience.AudienceSources``) adds the
    show's downloads, audit score and retention around the ship date to
    every due row (Dec 1 2026, fix 7); None leaves the rows as before.
    """
    with_metric: List[Dict[str, Any]] = []
    needs_human: List[Dict[str, Any]] = []
    strict_failures: List[str] = []
    notes_not_experiments: List[Dict[str, Any]] = []
    stale_no_path: List[str] = []
    rule_defects: List[Dict[str, Any]] = []
    audience_flags: List[str] = []
    computable = set(live.keys())

    for e in entries:
        defect = readability_defect(e, computable)
        if defect:
            notes_not_experiments.append({
                "id": e["id"], "shipped": str(e.get("shipped")), "defect": defect})

        rule_defect = target_rule_defect(e)
        if rule_defect:
            rule_defects.append({"id": e["id"], "defect": rule_defect})

        status = str(e.get("status") or "reading")
        if status not in OPEN_STATUSES:
            continue
        readout = _as_date(e.get("readout"))
        if readout is None or readout > today:
            continue
        days_overdue = (today - readout).days
        row: Dict[str, Any] = {
            "id": e["id"],
            "title": _text(e.get("title")),
            "area": e.get("area"),
            "status": status,
            "shipped": str(e.get("shipped")),
            "readout": readout.isoformat(),
            "days_overdue": days_overdue,
            "baseline": e.get("baseline"),
            "target": _text(e.get("target")) or None,
            "criteria": _text(e.get("criteria")) or None,
            "outcome": (_text(e.get("outcome")) or _text(e.get("interim")) or None),
            "awaiting_decision": awaiting_decision(e),
        }
        if audience is not None:
            row["audience"] = audience.block(e, today)
            if (row["audience"] or {}).get("flag"):
                audience_flags.append(e["id"])
        metric = _text(e.get("metric"))
        if metric:
            row["metric"] = metric
            # None is "unmeasured" — never a fake zero (the funnel's rule).
            row["live"] = live.get(metric)
            row["target_rule"] = _text(e.get("target_rule")) or None
            row["verdict"] = verdict_for(e.get("target_rule"), row["live"])
            with_metric.append(row)
        else:
            row["readout_plan"] = _text(e.get("readout_plan")) or None
            needs_human.append(row)
        if days_overdue >= STRICT_OVERDUE_DAYS and not metric and not has_outcome(e):
            strict_failures.append(e["id"])
        if days_overdue >= STALE_DAYS and not metric and not has_outcome(e):
            stale_no_path.append(e["id"])

    key = lambda r: (-r["days_overdue"], r["id"])  # noqa: E731
    with_metric.sort(key=key)
    needs_human.sort(key=key)
    due = with_metric + needs_human
    verdicts: Dict[str, List[str]] = {}
    for r in with_metric:
        verdicts.setdefault(r["verdict"], []).append(r["id"])
    return {
        "generated": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "today": today.isoformat(),
        "register": "docs/experiments.yaml",
        "strict_overdue_days": STRICT_OVERDUE_DAYS,
        "due_count": len(due),
        # Same definitions as growth.experiments on the dashboard: readout
        # strictly before today; read-and-waiting-on-a-person apart.
        "overdue_count": sum(1 for r in due if r["days_overdue"] > 0
                             and not r["awaiting_decision"]),
        "awaiting_decision_count": sum(
            1 for r in due if r["days_overdue"] > 0 and r["awaiting_decision"]),
        "with_metric_count": len(with_metric),
        "needs_human_read_count": len(needs_human),
        "strict_failures": strict_failures,
        # Nov 24 2026: the machine's draft verdicts on the metric rows.
        "verdict_counts": {k: len(v) for k, v in sorted(verdicts.items())},
        "misses": verdicts.get("miss", []),
        "hits": verdicts.get("hit", []),
        "stale_days": STALE_DAYS,
        "stale_no_path": sorted(stale_no_path),
        "target_rule_defects": rule_defects,
        # Dec 1 2026: audit up, the show's downloads down beyond the
        # network's (scripts/readout_audience.py). A prompt to look.
        "audience_flags": sorted(audience_flags),
        "with_metric": with_metric,
        "needs_human_read": needs_human,
        "readable_rule_since": REGISTER_READABLE_SINCE.isoformat(),
        "notes_not_experiments": notes_not_experiments,
        "consumers": ["management.html (Readouts due)",
                      "scripts/review_slate.py (misses, audience_flags)",
                      "scripts/review_snapshot.py (readouts for a show)",
                      "tests/test_review_loop_2026_11_03.py",
                      "tests/test_review_loop_automation_2026_11_24.py"],
    }


def live_metrics(root: Path) -> Dict[str, Any]:
    """The dashboard's closed vocabulary of live metrics, read the same way
    the Levers card reads it. Imported lazily — the generator pulls in the
    whole engine."""
    from scripts.generate_dashboard import _experiment_live_metrics
    return _experiment_live_metrics(root)


def _fmt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:g}"
    return _text(value)[:60]


def print_report(doc: Dict[str, Any]) -> None:
    print(f"Register readouts — {doc['today']}: {doc['due_count']} due "
          f"({doc['with_metric_count']} with a live metric, "
          f"{doc['needs_human_read_count']} need a human read); "
          f"{doc['overdue_count']} past their date and unread, "
          f"{doc['awaiting_decision_count']} read and waiting on a decision.\n")
    if doc["with_metric"]:
        print("WITH A LIVE METRIC (verdict · live · baseline · target)")
        for r in doc["with_metric"]:
            print(f"  {r['id']:52} +{r['days_overdue']:>3}d  "
                  f"[{r.get('verdict', '?')}{' ' + r['target_rule'] if r.get('target_rule') else ''}] "
                  f"{r['metric']}: "
                  f"live {_fmt(r['live'])} · baseline {_fmt(r['baseline'])} · "
                  f"target {_fmt(r['target'])}")
            if "audience" in r:
                print(f"  {'':52}        {audience_line(r['audience'])}")
        print()
    if doc["needs_human_read"]:
        print("NEEDS A HUMAN READ (days overdue · target)")
        for r in doc["needs_human_read"]:
            flag = " [outcome drafted]" if r.get("outcome") else ""
            plan = "  plan: " + _fmt(r["readout_plan"]) if r.get("readout_plan") else ""
            print(f"  {r['id']:52} +{r['days_overdue']:>3}d  {_fmt(r['target'])}"
                  f"{plan}{flag}")
            if "audience" in r:
                print(f"  {'':52}        {audience_line(r['audience'])}")
        print()
    if doc["notes_not_experiments"]:
        print(f"SHIPPED ON/AFTER {doc['readable_rule_since']} WITH NO READOUT PATH "
              "(a note, not an experiment)")
        for r in doc["notes_not_experiments"]:
            print(f"  {r['id']:52} {r['defect']}")
        print()
    if doc.get("misses"):
        print("MISSED THEIR TARGET (act on these: revert or a new plan): "
              + ", ".join(doc["misses"]))
        print()
    if doc.get("audience_flags"):
        print("AUDIT UP, AUDIENCE DOWN (look before calling these a hit): "
              + ", ".join(doc["audience_flags"]))
        print()
    if doc.get("target_rule_defects"):
        print("TARGET_RULE DEFECTS")
        for r in doc["target_rule_defects"]:
            print(f"  {r['id']:52} {r['defect']}")
        print()
    if doc.get("stale_no_path"):
        print(f"{len(doc['stale_no_path'])} entries >= {doc['stale_days']} days past readout "
              "with neither metric nor outcome (close as unmeasured, by hand)")
        print()
    if doc["strict_failures"]:
        print(f"STRICT: {len(doc['strict_failures'])} entr"
              f"{'y' if len(doc['strict_failures']) == 1 else 'ies'} >= "
              f"{doc['strict_overdue_days']} days past readout with neither "
              f"outcome nor metric: {', '.join(doc['strict_failures'])}")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    parser.add_argument("--register", type=Path, default=None,
                        help="docs/experiments.yaml (default: under --root)")
    parser.add_argument("--out", type=Path, default=None,
                        help="JSON path (default: <root>/api/register_readouts.json)")
    parser.add_argument("--today", default=None, help="YYYY-MM-DD (tests)")
    parser.add_argument("--strict", action="store_true",
                        help=f"exit 1 when an entry is >= {STRICT_OVERDUE_DAYS} days "
                             "past readout with neither outcome nor metric")
    parser.add_argument("--dry-run", action="store_true", help="print only")
    parser.add_argument("--no-audience", action="store_true",
                        help="leave out the downloads/audit/retention block")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    register = args.register or (root / "docs" / "experiments.yaml")
    out = args.out or (root / "api" / "register_readouts.json")
    today = _as_date(args.today) if args.today else _dt.date.today()
    if today is None:
        print(f"--today must be YYYY-MM-DD, got {args.today!r}", file=sys.stderr)
        return 2

    entries = load_register(register)
    doc = build_readouts(entries, live_metrics(root), today,
                         audience=None if args.no_audience else AudienceSources(root))
    print_report(doc)
    if not args.dry_run:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, indent=2, ensure_ascii=False, default=str) + "\n",
                       encoding="utf-8")
        print(f"wrote {out}")
    if args.strict and doc["strict_failures"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
