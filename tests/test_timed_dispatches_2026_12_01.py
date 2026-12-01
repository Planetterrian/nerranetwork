"""Dec 1 2026: three time-sensitive jobs leave GitHub's late cron.

Over Nov 17 - Dec 1 every daily cron on this repo arrived a median six to
nine hours late and Nov 30's never came. The Nerra Daily email fallback,
the interview prep briefs and the producer digest now go out on the scheduler Worker's exact clock
(``TIMED_DISPATCHES``); their GitHub crons stay as an idempotent fallback.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKER = (ROOT / "workers" / "scheduler" / "src" / "index.ts").read_text(encoding="utf-8")


def _entries():
    block = WORKER.split("const TIMED_DISPATCHES", 1)[1].split("];", 1)[0]
    return [dict(label=m[0], tz=m[1], time=(int(m[2]), int(m[3])), workflow=m[4], inputs=m[5])
            for m in re.findall(
                r'label: "([^"]+)", tz: "([^"]+)", time: \[(\d+), (\d+)\],\s*'
                r'workflow: "([^"]+)", inputs: (\{[^}]*\})', block)]


def _on(workflow: str) -> dict:
    data = yaml.safe_load((ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8"))
    return data.get(True) or data.get("on")


def test_the_two_jobs_are_dispatched_on_time():
    entries = {e["label"]: e for e in _entries()}
    assert entries["nerra-daily-email"]["workflow"] == "nerra-daily-email.yml"
    assert entries["nerra-daily-email"]["time"] == (7, 25)
    assert entries["nerra-daily-email"]["tz"] == "America/New_York"
    assert '"send"' in entries["nerra-daily-email"]["inputs"]
    assert entries["prep-briefs"]["workflow"] == "nerra_voices_prep_briefs.yml"
    assert entries["prep-briefs"]["time"] == (9, 0)
    assert entries["prep-briefs"]["tz"] == "America/Vancouver"


def test_every_dispatched_workflow_accepts_a_dispatch_and_keeps_its_cron():
    for e in _entries():
        on = _on(e["workflow"])
        assert "workflow_dispatch" in on, e["workflow"]
        assert on.get("schedule"), f"{e['workflow']}: GitHub's cron stays as the fallback"
        declared = (on["workflow_dispatch"] or {}).get("inputs") or {}
        for key in re.findall(r"(\w+):", e["inputs"]):
            assert key in declared, f"{e['workflow']} has no input {key!r}"


def test_the_send_fallback_cannot_send_twice():
    text = (ROOT / ".github" / "workflows" / "nerra-daily-email.yml").read_text(encoding="utf-8")
    assert "group: nerra-daily" in text
    assert "digests/nerra_daily/email/{date}.json" in text


def test_the_producer_digest_is_dispatched_once_a_day():
    entries = {e["label"]: e for e in _entries()}
    assert entries["producer-daily"]["workflow"] == "nerra_producer_daily.yml"
    assert entries["producer-daily"]["time"] == (18, 0)
    assert entries["producer-daily"]["tz"] == "America/Vancouver"
    # The late cron must skip itself after an on-time run, or the operator
    # gets the digest twice.
    data = yaml.safe_load((ROOT / ".github/workflows/nerra_producer_daily.yml").read_text())
    steps = data["jobs"]["daily"]["steps"]
    gate = steps[0]
    assert gate.get("id") == "once" and gate["if"] == "github.event_name == 'schedule'"
    assert "status=success" in gate["run"] and "20 hours ago" in gate["run"]
    assert data["permissions"].get("actions") == "read"
    for step in steps[1:]:
        assert "steps.once.outputs.skip != 'true'" in str(step.get("if", "")), step


def test_the_handler_runs_them_and_the_status_reports_them():
    handler = WORKER.split("async scheduled(", 1)[1]
    assert "for (const d of TIMED_DISPATCHES)" in handler
    assert "timed_dispatches: TIMED_DISPATCHES" in WORKER
    from scripts.check_scheduler_deploy import missing_extra_dispatches
    assert "TIMED_DISPATCHES" in missing_extra_dispatches({"slots": []})
    assert "TIMED_DISPATCHES" not in missing_extra_dispatches(
        {"timed_dispatches": [{"label": "x"}]})
