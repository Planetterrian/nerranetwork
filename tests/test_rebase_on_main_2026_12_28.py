"""A job's commits go on top of main without main's history (Dec 28 2026).

Every job checks out one commit deep. ``git pull --rebase origin main`` then
asks for everything the new tip reaches that this one commit does not, and a
pull request merged with a merge commit reaches the whole history through its
second parent: the video job in flight when #2076 was merged spent 8 minutes in
that fetch, and the show runs' early push is killed at 300 seconds.
``scripts/rebase_on_main.sh`` fetches the tip alone.

Real git throughout, over ``file://`` (a clone by path ignores ``--depth``).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
REBASE = ROOT / "scripts" / "rebase_on_main.sh"
PUSH = ROOT / "scripts" / "push_show_artifacts.sh"
PUSH_PAGES = ROOT / "scripts" / "push_regenerable.sh"

pytestmark = pytest.mark.skipif(shutil.which("git") is None,
                                reason="git not available")


def _git(cwd, *args, check=True):
    return subprocess.run(["git", *args], cwd=str(cwd), check=check,
                          capture_output=True, text=True).stdout.strip()


def _who(repo):
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")


def _commit(repo, message, **files):
    for name, text in files.items():
        (repo / name.replace("__", ".")).write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture(scope="module")
def a_week_of_main(tmp_path_factory):
    """The bare repository every test starts from, made once."""
    top = tmp_path_factory.mktemp("week")
    bare, desk = top / "origin.git", top / "desk"
    for repo, how in ((bare, ["--bare"]), (desk, [])):
        repo.mkdir()
        _git(repo, "init", "-q", *how, "--initial-branch=main")
    _who(desk)
    _commit(desk, "the first commit", base__txt="0\n",
            spacex_podcast__video__rss="<rss>base</rss>\n")
    for n in range(1, 8):
        _commit(desk, f"day {n}", base__txt=f"{n}\n")
    _git(desk, "remote", "add", "origin", str(bare))
    _git(desk, "push", "-q", "origin", "main")
    return top


class Remote:
    """GitHub, the person merging there, and the jobs that clone from it."""

    def __init__(self, week, tmp_path):
        self.tmp = tmp_path
        self.bare = tmp_path / "origin.git"
        self.desk = tmp_path / "desk"
        shutil.copytree(week / "origin.git", self.bare)
        shutil.copytree(week / "desk", self.desk)
        _git(self.desk, "remote", "set-url", "origin", str(self.bare))
        self.first = _git(self.bare, "rev-list", "--max-parents=0", "main")

    def job(self, name="job", ref="main"):
        """A runner's checkout: one commit deep."""
        work = self.tmp / name
        _git(self.tmp, "clone", "-q", "--depth", "1", "--branch", ref,
             f"file://{self.bare}", str(work))
        _who(work)
        assert _git(work, "rev-parse", "--is-shallow-repository") == "true"
        return work

    def merges_an_old_branch(self):
        """The green button on a pull request started days ago."""
        _git(self.desk, "checkout", "-q", "-B", "pr", "main~4")
        _commit(self.desk, "the pull request", feature__txt="new\n")
        _git(self.desk, "checkout", "-q", "main")
        _git(self.desk, "merge", "-q", "--no-ff", "-m", "Merge pull request #1", "pr")
        _git(self.desk, "push", "-q", "origin", "main")

    def lands(self, message, **files):
        """Another job got there first."""
        _git(self.desk, "pull", "-q", "--rebase", "origin", "main")
        _commit(self.desk, message, **files)
        _git(self.desk, "push", "-q", "origin", "main")

    def subjects(self):
        return _git(self.bare, "log", "--format=%s", "main").splitlines()

    def file(self, name):
        return _git(self.bare, "show", f"main:{name}")


@pytest.fixture()
def remote(a_week_of_main, tmp_path):
    # The loops wait between attempts; nothing here needs them to.
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "sleep").write_text("#!/bin/sh\n")
    (tmp_path / "bin" / "sleep").chmod(0o755)
    return Remote(a_week_of_main, tmp_path)


def _run(script, work, *args, **env):
    path = f"{work.parent / 'bin'}{os.pathsep}{os.environ['PATH']}"
    return subprocess.run(["bash", str(script), *args], cwd=str(work),
                          env={**os.environ, "PATH": path, "SHOW": "spacex",
                               "PUSH_ATTEMPTS": "2", **env},
                          capture_output=True, text=True)


def _has(work, sha):
    return subprocess.run(["git", "cat-file", "-e", sha], cwd=str(work),
                          capture_output=True).returncode == 0


class TestAMergeWhileTheJobRuns:
    @pytest.mark.parametrize("script", [PUSH, PUSH_PAGES])
    def test_the_episode_lands_and_the_history_stays_where_it_is(self, remote, script):
        work = remote.job()
        _commit(work, "episode", ep__md="ep\n")
        remote.merges_an_old_branch()
        done = _run(script, work)
        assert done.returncode == 0, done.stdout + done.stderr
        assert remote.subjects()[:2] == ["episode", "Merge pull request #1"]
        assert remote.file("feature.txt") == "new"
        assert not _has(work, remote.first)
        assert _git(work, "rev-list", "--count", "HEAD") == "2"

    def test_the_old_command_brought_all_of_it(self, remote):
        """The reason for the script, so that nobody takes it back out."""
        work = remote.job()
        _commit(work, "episode", ep__md="ep\n")
        remote.merges_an_old_branch()
        _git(work, "pull", "-q", "--rebase", "origin", "main")
        assert _has(work, remote.first)


class TestTheLoopsAroundIt:
    def test_a_push_that_lost_the_race_starts_again_from_where_it_stood(self, remote):
        work = remote.job()
        _commit(work, "episode", ep__md="ep\n")
        remote.lands("tesla", tesla__md="t\n")
        # Someone lands between the rebase and the push, once.
        hook = work / ".git" / "hooks" / "pre-push"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\n[ -e .git/raced ] && exit 0\ntouch .git/raced\n"
                        f"cd {remote.desk} && unset GIT_DIR GIT_WORK_TREE\n"
                        "git pull -q --rebase origin main && echo o > omni.md && git add -A"
                        " && git commit -q -m omni && git push -q origin main\n")
        hook.chmod(0o755)
        done = _run(PUSH, work)
        assert done.returncode == 0, done.stdout + done.stderr
        assert "Push succeeded on attempt 2" in done.stdout
        assert remote.subjects()[:3] == ["episode", "omni", "tesla"]

    def test_a_feed_two_writers_wrote_still_keeps_our_episode(self, remote):
        work = remote.job()
        _commit(work, "episode", spacex_podcast__video__rss="<rss>ours</rss>\n")
        remote.merges_an_old_branch()
        remote.lands("nightly", spacex_podcast__video__rss="<rss>nightly</rss>\n")
        done = _run(PUSH, work)
        assert done.returncode == 0, done.stdout + done.stderr
        assert "resolved regenerable conflict: spacex_podcast.video.rss" in done.stdout
        assert remote.file("spacex_podcast.video.rss") == "<rss>ours</rss>"

    def test_a_conflict_nobody_may_resolve_is_the_same_one_on_every_attempt(self, remote):
        """The first attempt moves origin/main to a commit this clone sees no
        parents of. The second must still know which commit is ours, or it
        replays the whole tree and every file reads as a conflict."""
        work = remote.job()
        ours = _commit(work, "episode", base__txt="ours\n")
        remote.lands("theirs", base__txt="theirs\n", other__md="o\n")
        done = _run(PUSH, work)
        assert done.returncode == 1
        assert re.findall(r"UNRESOLVABLE conflict: (\S+)", done.stdout) == ["base.txt"] * 2
        assert _git(work, "rev-parse", "HEAD") == ours
        assert _git(work, "status", "--porcelain") == ""

    def test_a_job_pushes_twice(self, remote):
        """The audio first, then the video, each over somebody else's commit."""
        work = remote.job()
        _commit(work, "audio", ep__md="ep\n")
        remote.lands("tesla", tesla__md="t\n")
        assert _run(PUSH, work).returncode == 0
        _commit(work, "video", ep__md="ep with links\n")
        remote.lands("omni", omni__md="o\n")
        done = _run(PUSH, work)
        assert done.returncode == 0, done.stdout + done.stderr
        assert remote.subjects()[:4] == ["video", "omni", "audio", "tesla"]
        assert remote.file("ep.md") == "ep with links"


class TestTheStepItself:
    def test_files_still_being_written_are_handed_back(self, remote):
        """The early push runs while the job works (`rebase.autoStash`), and the
        shared commit action pulls before it stages (`--autostash`)."""
        remote_env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "rebase.autoStash",
                      "GIT_CONFIG_VALUE_0": "true"}
        for name, args, env in (("flag", ["--autostash"], {}), ("config", [], remote_env)):
            work = remote.job(name)
            (work / "base.txt").write_text("half written\n")
            remote.lands(f"tesla {name}", **{f"tesla_{name}__md": "t\n"})
            done = _run(REBASE, work, *args, **env)
            assert done.returncode == 0, done.stdout + done.stderr
            assert (work / "base.txt").read_text() == "half written\n"
            assert (work / f"tesla_{name}.md").exists()
            assert _git(work, "log", "-1", "--format=%s") == f"tesla {name}"

    def test_after_a_step_that_moved_origin_main_on_its_own(self, remote):
        """run-show's duplicate check fetches the tip before the episode is
        committed; the commit still starts from the checkout."""
        work = remote.job()
        remote.lands("tesla", tesla__md="t\n")
        _git(work, "fetch", "-q", "--depth=1", "origin", "main")
        _commit(work, "episode", ep__md="ep\n")
        remote.lands("omni", omni__md="o\n")
        done = _run(REBASE, work)
        assert done.returncode == 0, done.stdout + done.stderr
        assert _git(work, "log", "--format=%s").splitlines() == ["episode", "omni"]

    def test_nothing_new_on_main_is_a_success(self, remote):
        work = remote.job()
        _commit(work, "episode", ep__md="ep\n")
        assert _run(REBASE, work).returncode == 0
        assert _git(work, "log", "-1", "--format=%s") == "episode"

    def test_a_branch_that_never_knew_main_takes_the_old_way(self, remote):
        _git(remote.desk, "push", "-q", "origin", "main~2:refs/heads/side")
        work = remote.job(ref="side")
        _commit(work, "on the side", side__md="s\n")
        done = _run(REBASE, work)
        assert done.returncode == 0, done.stdout + done.stderr
        assert _git(work, "log", "--format=%s", "-2").splitlines() == ["on the side", "day 7"]


def test_nothing_in_a_job_pulls_on_its_own():
    """A bare pull in a job is the 8 minutes back."""
    files = [*(ROOT / ".github").rglob("*.yml"), *(ROOT / "scripts").glob("*.sh")]
    bare = [f"{path.relative_to(ROOT)}: {line.strip()}"
            for path in files if path != REBASE
            for line in path.read_text(encoding="utf-8").splitlines()
            if re.search(r"\bgit pull\b", line) and not line.lstrip().startswith("#")]
    assert bare == []


@pytest.mark.parametrize("shallow", [True, False])
def test_a_dub_reads_the_picture_list_from_the_tip_alone(tmp_path, monkeypatch, shallow):
    """The dub jobs refresh the gallery's list with a 60-second fetch."""
    from engine import ru_dub

    (tmp_path / ".git").mkdir()
    if shallow:
        (tmp_path / ".git" / "shallow").write_text("0" * 40)
    ran = []
    monkeypatch.setattr(ru_dub, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(ru_dub.subprocess, "run", lambda cmd, **_k: ran.append(cmd) or
                        subprocess.CompletedProcess(cmd, 1, b"", b""))
    ru_dub._fresh_manifest_path(tmp_path, manifest_path=tmp_path / "site" / "list.json")
    # A full clone (a person's machine) must never be cut short.
    assert ("--depth=1" in ran[0]) is shallow
