"""Security audit, Dec 1 2026: guards for the fixes that shipped with it.

The repo is public. Its Actions run logs and the workflow files are readable by
anyone, and anyone can open a pull request from a fork. These guards keep the
fixes from drifting back:

* a free-text dispatch input or a ``repository_dispatch`` payload reaches a
  ``run:`` block through ``env:`` only, never pasted in as ``${{ }}``;
* the shared commit composite reads every caller-supplied string from env;
* the two workflows that had no ``permissions:`` block get a read-only token;
* no subscriber roster or room session log is printed into a public log;
* a guest's address is masked in the pipelines' logs.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"

# Inputs a person (or a token holder) types freely. Boolean and choice inputs
# are constrained by GitHub and stay inline.
FREE_TEXT = re.compile(
    r"\$\{\{\s*(?:github\.event\.client_payload\.[\w.-]+"
    r"|(?:github\.event\.)?inputs\.(?:volume|max_tts_cost_usd|keep_days|latest|run_id"
    r"|limit|package_id|application_id|show|date|deep_dive))\b")


def _run_blocks(doc):
    for job in (doc.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            if isinstance(step.get("run"), str):
                yield step["run"]


def test_no_free_text_input_is_pasted_into_a_run_block():
    offenders = []
    for path in sorted(WF.glob("*.yml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        on = doc.get(True) or doc.get("on") or {}
        inputs = ((on.get("workflow_dispatch") or {}).get("inputs") or {}
                  if isinstance(on, dict) else {})
        fixed = {n for n, v in inputs.items()
                 if (v or {}).get("type") in ("choice", "boolean")}
        for run in _run_blocks(doc):
            for line in run.splitlines():
                hits = [m for m in FREE_TEXT.finditer(line)
                        if m.group(0).rsplit(".", 1)[-1] not in fixed]
                if hits:
                    offenders.append(f"{path.name}: {line.strip()[:120]}")
    assert not offenders, "use env: and a quoted shell variable:\n" + "\n".join(offenders)


def test_safe_commit_push_reads_caller_strings_from_env():
    doc = yaml.safe_load((ROOT / ".github/actions/safe-commit-push/action.yml")
                         .read_text(encoding="utf-8"))
    for step in doc["runs"]["steps"]:
        run = step.get("run") or ""
        assert "${{ inputs." not in run, step.get("name")


def test_ci_workflows_default_to_a_read_only_token():
    for name in ("test.yml", "e2e.yml"):
        doc = yaml.safe_load((WF / name).read_text(encoding="utf-8"))
        assert doc.get("permissions") == {"contents": "read"}, name


def test_the_review_agent_holds_no_oidc_token():
    doc = yaml.safe_load((WF / "show-review.yml").read_text(encoding="utf-8"))
    assert "id-token" not in (doc.get("permissions") or {})


def test_no_roster_or_session_log_goes_into_a_public_log():
    text = (WF / "buttondown-tag-subscriber.yml").read_text(encoding="utf-8")
    # Nor into an artifact, which anybody signed in to GitHub can download
    # from a public repo (Dec 28 2026).
    for way_out in ("--list-all", "--csv", "upload-artifact"):
        assert way_out not in text, way_out
    # One address, typed by the operator: masked, and in no printed env block.
    assert "::add-mask::$EMAIL" in text and "inputs.email }}" not in text
    text = (WF / "nerra_voices_session_logs.yml").read_text(encoding="utf-8")
    assert "print(log" not in text


def test_guest_addresses_are_masked_in_logs():
    sys.path.insert(0, str(ROOT / "pipelines" / "voices"))
    from pipelines.voices.common import mask_email

    masked = mask_email("jane.doe" + "@" + "nerra.test")
    assert masked == "j***@nerra.test" and "jane" not in masked
    assert mask_email("") == "" and mask_email(None) == ""
    assert mask_email("not-an-address") == "***"
    for rel in ("pipelines/voices/common.py", "pipelines/voices/guest_survey.py",
                "pipelines/producer/mira_mail.py", "pipelines/producer/guest_reply.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        for line in src.splitlines():
            if "logger." in line and " sent to %s" in line:
                assert "mask_email(" in line, f"{rel}: {line.strip()}"
