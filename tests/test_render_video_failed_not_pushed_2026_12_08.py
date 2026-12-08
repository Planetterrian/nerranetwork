"""Dec 8 2026: a render that failed before writing anything is not "pushed".

render-video.yml's commit step wrote pushed=true whenever there was nothing
to commit, so a video step that died before any upload still started the
multilingual sweep for a video that does not exist.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import yaml

WF = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "render-video.yml"


def _commit_step():
    doc = yaml.safe_load(WF.read_text(encoding="utf-8"))
    for job in doc["jobs"].values():
        for step in job.get("steps") or []:
            if step.get("id") == "commit":
                return step
    raise AssertionError("commit step not found")


def _nothing_to_commit_branch(outcome: str, tmp_path: Path) -> str:
    """Run the step's own "nothing staged" branch and return GITHUB_OUTPUT."""
    run = _commit_step()["run"]
    block = run[run.index("if git diff --cached --quiet; then"):]
    # Execute only the if-block, with git diff stubbed to "nothing staged".
    first_fi = block.index("\nfi\n") + len("\nfi\n")
    script = "git() { return 0; }\n" + block[:first_fi]
    out = tmp_path / "out"
    out.write_text("")
    subprocess.run(["bash", "-c", script], check=True,
                   env={"GITHUB_OUTPUT": str(out), "VIDEO_OUTCOME": outcome, "PATH": "/usr/bin:/bin"})
    return out.read_text()


def test_the_step_reads_the_video_outcome():
    assert _commit_step()["env"]["VIDEO_OUTCOME"] == "${{ steps.video.outcome }}"


def test_a_failed_render_with_nothing_staged_is_not_pushed(tmp_path):
    assert _nothing_to_commit_branch("failure", tmp_path).strip() == "pushed=false"


def test_a_successful_render_with_nothing_staged_is_pushed(tmp_path):
    assert _nothing_to_commit_branch("success", tmp_path).strip() == "pushed=true"


def test_the_sweep_still_waits_on_pushed():
    text = WF.read_text(encoding="utf-8")
    assert "steps.commit.outputs.pushed == 'true'" in text
