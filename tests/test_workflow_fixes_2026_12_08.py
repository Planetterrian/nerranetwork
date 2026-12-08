"""Dec 8 2026 workflow fixes: guards for the shapes that failed silently."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"
ACTION = ROOT / ".github" / "actions" / "safe-commit-push" / "action.yml"


def _add_files_script() -> str:
    doc = yaml.safe_load(ACTION.read_text(encoding="utf-8"))
    step = next(s for s in doc["runs"]["steps"] if s.get("name") == "Add files")
    return step["run"]


def _split(paths: str) -> list[str]:
    """Run the action's own path-cleaning pipeline on *paths*."""
    script = _add_files_script()
    start = script.index("printf '%s\\n' \"$ADD_PATHS\"")
    end = script.index("/tmp/paths-clean.txt || true") + len("/tmp/paths-clean.txt || true")
    pipeline = script[start:end] + "\ncat /tmp/paths-clean.txt\n"
    out = subprocess.run(["bash", "-c", pipeline], env={"ADD_PATHS": paths, "PATH": "/usr/bin:/bin"},
                         capture_output=True, text=True, check=True).stdout
    return out.split()


class TestAddPathsSplitsOnSpaces:
    def test_space_separated_line_is_several_paths(self):
        assert _split("digests/modern_investing/ modern_investing_podcast.rss") == [
            "digests/modern_investing/", "modern_investing_podcast.rss"]

    def test_block_scalar_with_indent_still_works(self):
        assert _split("  api/a.json\n  site/b.json\n\n") == ["api/a.json", "site/b.json"]

    def test_no_add_paths_entry_contains_a_path_with_a_space(self):
        # The split is only safe while no committed path has a space in it.
        for f in WF.glob("*.yml"):
            for job in (yaml.safe_load(f.read_text(encoding="utf-8")).get("jobs") or {}).values():
                for step in job.get("steps") or []:
                    ap = (step.get("with") or {}).get("add-paths")
                    if not ap:
                        continue
                    for p in str(ap).split():
                        if "*" not in p:
                            assert " " not in p


class TestRecoveryPrNeedsPermission:
    def test_every_recovery_workflow_can_open_its_pr(self):
        for f in WF.glob("*.yml"):
            text = f.read_text(encoding="utf-8")
            if re.search(r"recovery-on-failure:\s*['\"]?true", text):
                assert "pull-requests: write" in text, f.name


class TestWebhookStepsCanFire:
    def test_no_if_reads_a_step_scoped_secret(self):
        for f in WF.glob("*.yml"):
            assert "if: failure() && env.NOTIFICATION_WEBHOOK_URL" not in f.read_text(encoding="utf-8"), f.name


class TestAgeOfAiPublish:
    TEXT = (WF / "nerra_voices_publish.yml").read_text(encoding="utf-8")

    def test_syncs_to_live_main(self):
        assert "git fetch --depth=1 origin main && git reset --hard origin/main" in self.TEXT

    def test_commit_runs_after_a_partial_failure(self):
        doc = yaml.safe_load(self.TEXT)
        steps = next(iter(doc["jobs"].values()))["steps"]
        commit = next(s for s in steps if s.get("name") == "Commit RSS + summaries + pages")
        assert "!cancelled()" in commit.get("if", "")


def test_finalize_skips_test_mode():
    doc = yaml.safe_load((WF / "run-show.yml").read_text(encoding="utf-8"))
    assert "test_mode != 'true'" in doc["jobs"]["finalize"]["if"]


def test_gallery_manifest_backfills_the_lake_first():
    text = (WF / "build-gallery-manifest.yml").read_text(encoding="utf-8")
    assert text.index("backfill_content_lake.py") < text.index("build_search_index.py --out")
