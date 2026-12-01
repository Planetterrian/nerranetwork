"""The day under audit turns over at the audit's own slot (Dec 1 2026).

GitHub delivered the Nov 30 16:15 UTC fallback cron at 06:46 UTC Dec 1
(01:46 Eastern). The Eastern date was already Dec 1, no show had reached
its slot, and the audit paged "Missed episode" on eight shows while Nov 30
went unaudited. Before 11:15 Eastern an untargeted audit reads the day
before; the gate and the retry dispatcher agree.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _load(rel: str, name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # a dataclass resolves its module by name
    spec.loader.exec_module(mod)
    return mod


re_mod = _load("review_episodes.py", "review_episodes_audit_day")
gate = _load("scripts/audit_gate.py", "audit_gate_audit_day")
retries = _load("scripts/dispatch_audit_retries.py", "dispatch_audit_retries_audit_day")

UTC = dt.timezone.utc
DEC1_LATE_CRON = dt.datetime(2026, 12, 1, 6, 46, tzinfo=UTC)   # 01:46 Eastern
DEC1_WORKER_SLOT = dt.datetime(2026, 12, 1, 16, 15, tzinfo=UTC)  # 11:15 Eastern
DEC1_EVENING = dt.datetime(2026, 12, 2, 1, 30, tzinfo=UTC)      # 20:30 Eastern Dec 1


@pytest.mark.parametrize("now,day", [
    (DEC1_LATE_CRON, "2026-11-30"),
    (DEC1_WORKER_SLOT, "2026-12-01"),
    (DEC1_EVENING, "2026-12-01"),
])
def test_audit_day(now, day):
    assert re_mod.audit_day(now).isoformat() == day
    assert gate.audit_day(now).isoformat() == day


def test_the_late_cron_audits_the_day_it_belongs_to():
    run, reason = gate.decide(input_date="", input_show="", force=False,
                              report_date="2026-11-29", now=DEC1_LATE_CRON)
    assert run and "2026-11-30" in reason


def test_a_day_already_audited_is_not_audited_again_by_the_late_cron():
    run, _ = gate.decide(input_date="", input_show="", force=False,
                         report_date="2026-11-30", now=DEC1_LATE_CRON)
    assert not run


def test_the_late_report_is_never_retried_and_never_called_stale():
    assert retries.report_verdict("2026-11-30", DEC1_LATE_CRON) == "late"
    assert retries.report_verdict("2026-11-29", DEC1_LATE_CRON) == "stale"
    assert retries.report_verdict("2026-12-01", DEC1_WORKER_SLOT) == "fresh"


def test_the_four_clocks_agree():
    worker = (ROOT / "workers" / "scheduler" / "src" / "index.ts").read_text(encoding="utf-8")
    m = re.search(r"AUDIT_DISPATCH\s*=\s*\{[^}]*time:\s*\[(\d+),\s*(\d+)\]", worker)
    assert m, "AUDIT_DISPATCH.time not found in the scheduler Worker"
    slot = dt.time(int(m.group(1)), int(m.group(2)))
    assert re_mod.AUDIT_DAY_STARTS == gate.AUDIT_DAY_STARTS == retries.AUDIT_DAY_STARTS == slot


def test_the_contracts_check_reads_the_same_day():
    src = (ROOT / "scripts" / "check_show_contracts.py").read_text(encoding="utf-8")
    assert "audit_day()" in src
