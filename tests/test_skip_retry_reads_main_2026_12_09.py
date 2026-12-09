"""The chance-skip retry reads "published today" from main (Dec 9 2026).

run_show saves the digest before the script's length check, so a thin-script
skip leaves ``*_<today>.md`` in the run's working tree beside its skip marker.
The retry step read that draft as "the show already published today" and
never dispatched: Unintended Consequences, First Principles and Planetterrian
all skipped thin on Dec 9 and none was retried.
"""
from __future__ import annotations

import datetime as dt
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts import followup_dispatch as fd  # noqa: E402

DAY = dt.date(2026, 12, 9)


def _repo(tmp_path, committed):
    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    out = tmp_path / "digests" / "unintended_consequences"
    out.mkdir(parents=True)
    (out / "keep.txt").write_text("x")
    for name in committed:
        (out / name).write_text("x")
    git("add", "-A")
    git("commit", "-q", "-m", "c")
    return out


def test_the_runs_own_draft_is_not_a_publication(tmp_path, monkeypatch):
    out = _repo(tmp_path, ["Unintended_Consequences_Ep197_20261208.md"])
    (out / "Unintended_Consequences_Ep198_20261209.md").write_text("draft")
    monkeypatch.setattr(fd, "ROOT", tmp_path)
    assert fd.published_on(out, DAY) is True  # the working tree is fooled
    assert fd.published_on(out, DAY, ref="main") is False


def test_a_committed_digest_is_a_publication(tmp_path, monkeypatch):
    out = _repo(tmp_path, ["Unintended_Consequences_Ep198_20261209.md"])
    monkeypatch.setattr(fd, "ROOT", tmp_path)
    assert fd.published_on(out, DAY, ref="main") is True


def test_a_members_digest_counts(tmp_path, monkeypatch):
    out = _repo(tmp_path, [])
    (out / "members").mkdir()
    (out / "members" / "X_Ep1_20261209.md").write_text("x")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "m"], cwd=tmp_path, check=True)
    monkeypatch.setattr(fd, "ROOT", tmp_path)
    assert fd.published_on(out, DAY, ref="main") is True


def test_no_git_answer_falls_back_to_the_working_tree(tmp_path, monkeypatch):
    out = tmp_path / "digests" / "x"
    out.mkdir(parents=True)
    (out / "X_Ep1_20261209.md").write_text("x")
    monkeypatch.setattr(fd, "ROOT", tmp_path)
    assert fd.published_on(out, DAY, ref="origin/main") is True


def test_the_retry_asks_main(monkeypatch):
    seen = {}
    monkeypatch.setattr(fd, "dispatch_workflow", lambda *a, **k: True)
    monkeypatch.setattr(fd, "read_skip_marker", lambda *_: None)
    monkeypatch.setattr(fd, "published_on",
                        lambda out_dir, today, ref="": seen.setdefault("ref", ref) and False)
    fd.main(["retry", "--show", "unintended_consequences", "--run-id", "1"])
    assert seen["ref"] == "origin/main"
