"""The push-retry path, exercised against real temporary git repos.

Reproduces the 28 July 2026 incident (SpaceX Ep47, run 30354757421): a
content conflict in ``spacex_podcast.video.rss`` sent the episode to
recovery PR #892 after four attempts, because

* the show job and the nightly's ``build_video_feeds.py --all`` both
  write the video feeds, and
* the merge fallback could never succeed — checkout is ``fetch-depth: 1``
  and a shallow clone has no common ancestor, so git answers "refusing
  to merge unrelated histories" every single time.

These tests use real ``git`` rather than mocks, because the failure was
entirely in git's actual behaviour: which side ``--ours`` refers to
during a rebase (inverted from intuition), and what a shallow clone
refuses to do. A mock would have happily passed while production
stranded episodes.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "push_show_artifacts.sh"

pytestmark = pytest.mark.skipif(shutil.which("git") is None,
                                reason="git not available")


def _git(*args, cwd, check=True, **kw):
    return subprocess.run(["git", *args], cwd=str(cwd), check=check,
                          capture_output=True, text=True, **kw)


@pytest.fixture()
def remote_and_clone(tmp_path):
    """A bare 'origin' with one commit, plus a working clone."""
    origin = tmp_path / "origin.git"
    origin.mkdir()
    _git("init", "--bare", "--initial-branch=main", cwd=origin)

    seed = tmp_path / "seed"
    seed.mkdir()
    _git("init", "--initial-branch=main", cwd=seed)
    _git("config", "user.email", "t@example.com", cwd=seed)
    _git("config", "user.name", "T", cwd=seed)
    (seed / "spacex_podcast.video.rss").write_text("<rss>base</rss>\n")
    (seed / "other.txt").write_text("base\n")
    _git("add", "-A", cwd=seed)
    _git("commit", "-m", "seed", cwd=seed)
    _git("remote", "add", "origin", str(origin), cwd=seed)
    _git("push", "-u", "origin", "main", cwd=seed)

    work = tmp_path / "work"
    _git("clone", str(origin), str(work), cwd=tmp_path)
    _git("config", "user.email", "t@example.com", cwd=work)
    _git("config", "user.name", "T", cwd=work)
    return origin, seed, work


def _run_script(work: Path, show: str = "spacex", attempts: str = "2"):
    env = dict(os.environ, SHOW=show, PUSH_ATTEMPTS=attempts)
    return subprocess.run(["bash", str(SCRIPT)], cwd=str(work), env=env,
                          capture_output=True, text=True)


def _advance_origin(seed: Path, path: str, content: str, message: str):
    """Simulate the concurrent writer (another job) landing first."""
    _git("pull", "--rebase", "origin", "main", cwd=seed)
    (seed / path).write_text(content)
    _git("add", "-A", cwd=seed)
    _git("commit", "-m", message, cwd=seed)
    _git("push", "origin", "main", cwd=seed)


class TestCleanPush:
    def test_pushes_when_nothing_else_moved(self, remote_and_clone):
        _, _, work = remote_and_clone
        (work / "digest.md").write_text("ep47\n")
        _git("add", "-A", cwd=work)
        _git("commit", "-m", "spacex ep47", cwd=work)

        result = _run_script(work)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "Push succeeded" in result.stdout

    def test_rebases_over_an_unrelated_concurrent_commit(self, remote_and_clone):
        """The common case: another show pushed first, different files."""
        _, seed, work = remote_and_clone
        (work / "digest.md").write_text("ep47\n")
        _git("add", "-A", cwd=work)
        _git("commit", "-m", "spacex ep47", cwd=work)

        _advance_origin(seed, "other.txt", "tesla moved\n", "tesla ep519")

        result = _run_script(work)
        assert result.returncode == 0, result.stdout + result.stderr
        log = _git("log", "--oneline", "origin/main", cwd=work).stdout
        assert "spacex ep47" in log and "tesla ep519" in log


class TestTheIncident:
    """A conflicting *.video.rss — exactly what stranded Ep47."""

    def test_regenerable_conflict_resolves_instead_of_stranding(
            self, remote_and_clone):
        _, seed, work = remote_and_clone
        (work / "spacex_podcast.video.rss").write_text(
            "<rss>ours: ep47 added</rss>\n")
        _git("add", "-A", cwd=work)
        _git("commit", "-m", "spacex ep47", cwd=work)

        # The nightly's build_video_feeds.py --all rewrote the same file.
        _advance_origin(seed, "spacex_podcast.video.rss",
                        "<rss>nightly rebuild</rss>\n", "nightly feeds")

        result = _run_script(work)
        assert result.returncode == 0, (
            "the exact Ep47 conflict must no longer strand the episode\n"
            + result.stdout + result.stderr)
        assert "resolved regenerable conflict" in result.stdout

    def test_our_episode_survives_the_resolution(self, remote_and_clone):
        """Taking the wrong side of a rebase conflict is the subtle bug
        here: during a rebase --ours is UPSTREAM and --theirs is the
        commit being replayed. Getting it backwards would silently drop
        the new episode and still exit 0."""
        _, seed, work = remote_and_clone
        (work / "spacex_podcast.video.rss").write_text(
            "<rss>ours: ep47 added</rss>\n")
        _git("add", "-A", cwd=work)
        _git("commit", "-m", "spacex ep47", cwd=work)

        _advance_origin(seed, "spacex_podcast.video.rss",
                        "<rss>nightly rebuild</rss>\n", "nightly feeds")

        assert _run_script(work).returncode == 0
        _git("fetch", "origin", cwd=work)
        landed = _git("show", "origin/main:spacex_podcast.video.rss",
                      cwd=work).stdout
        assert "ep47" in landed, f"our episode was discarded: {landed!r}"


    def test_resolved_feed_is_regenerated_not_taken_verbatim(
            self, remote_and_clone):
        """The resolve step promises "correct by construction": after
        taking our side it re-runs build_video_feeds.py so the committed
        bytes match a clean rebuild of the merged state. The stub below
        mirrors the real script's CLI (positional slug — there is no
        --show flag), so a wrong invocation dies in argparse, the
        ``|| true`` swallows it, and this assertion catches the silent
        degradation to take-ours."""
        _, seed, work = remote_and_clone
        stub_dir = work / "scripts"
        stub_dir.mkdir()
        (stub_dir / "build_video_feeds.py").write_text(
            "import argparse, pathlib\n"
            "ap = argparse.ArgumentParser()\n"
            "ap.add_argument('show', nargs='?')\n"
            "ap.add_argument('--all', action='store_true')\n"
            "ap.add_argument('--dry-run', action='store_true')\n"
            "args = ap.parse_args()\n"
            "pathlib.Path(f'{args.show}_podcast.video.rss').write_text(\n"
            "    f'<rss>regenerated {args.show}</rss>\\n')\n")
        (work / "spacex_podcast.video.rss").write_text(
            "<rss>ours: ep47 added</rss>\n")
        _git("add", "-A", cwd=work)
        _git("commit", "-m", "spacex ep47", cwd=work)

        _advance_origin(seed, "spacex_podcast.video.rss",
                        "<rss>nightly rebuild</rss>\n", "nightly feeds")

        assert _run_script(work).returncode == 0
        _git("fetch", "origin", cwd=work)
        landed = _git("show", "origin/main:spacex_podcast.video.rss",
                      cwd=work).stdout
        assert "regenerated spacex" in landed, (
            f"feed was committed take-ours instead of regenerated: {landed!r}")


class TestTheBlogCollision:
    """2026-10-07: the multilingual sweep re-rendered every Fascinating
    Frontiers post while FF's own run was in flight; the run's rebase
    stopped on ep074-ep214 and three flagship episodes went to recovery
    branches, then were produced a second time by the late cron."""

    def _seed_post(self, seed, path, content):
        _git("pull", "--rebase", "origin", "main", cwd=seed)
        (seed / path).parent.mkdir(parents=True, exist_ok=True)
        (seed / path).write_text(content)
        _git("add", "-A", cwd=seed)
        _git("commit", "-m", "seed post", cwd=seed)
        _git("push", "origin", "main", cwd=seed)

    def test_a_rerendered_post_no_longer_strands_the_episode(self, remote_and_clone):
        _, seed, work = remote_and_clone
        post = "blog/fascinating_frontiers/ep213.html"
        self._seed_post(seed, post, "<p>ep213 old render</p>\n")
        _git("pull", "--rebase", "origin", "main", cwd=work)

        # The run re-renders ep213 (its "next" link now points at ep214)
        # and adds ep214.
        (work / post).write_text("<p>ep213 render, next: ep214</p>\n")
        (work / "blog/fascinating_frontiers/ep214.html").write_text("<p>ep214</p>\n")
        _git("add", "-A", cwd=work)
        _git("commit", "-m", "Auto-generated: fascinating_frontiers", cwd=work)

        # The multilingual sweep re-renders the same post first.
        _advance_origin(seed, post, "<p>ep213 render, language switcher</p>\n",
                        "Multilingual: fascinating_frontiers")

        result = _run_script(work, show="fascinating_frontiers")
        assert result.returncode == 0, result.stdout + result.stderr
        assert "resolved regenerable conflict: " + post in result.stdout
        _git("fetch", "origin", cwd=work)
        landed = _git("show", f"origin/main:{post}", cwd=work).stdout
        assert "next: ep214" in landed, f"the run's render was discarded: {landed!r}"
        assert "ep214" in _git("show", "origin/main:blog/fascinating_frontiers/ep214.html",
                               cwd=work).stdout

    def test_the_network_blog_hub_is_not_matched(self):
        body = SCRIPT.read_text()
        assert "blog/*/*.html) return 0 ;;" in body
        # The case pattern needs a show directory; the hub is restored to
        # HEAD by the workflow before the commit and never resolved here.
        import fnmatch
        assert not fnmatch.fnmatch("blog/index.html", "blog/*/*.html")


class TestRefusesToGuess:
    def test_unknown_conflict_is_not_auto_resolved(self, remote_and_clone):
        """A wrong auto-resolution is worse than a recovery PR, because
        nobody reviews a green run. Anything outside the regenerable
        list must fail out to the caller's recovery path."""
        _, seed, work = remote_and_clone
        (work / "other.txt").write_text("ours\n")
        _git("add", "-A", cwd=work)
        _git("commit", "-m", "spacex ep47", cwd=work)

        _advance_origin(seed, "other.txt", "theirs\n", "concurrent edit")

        result = _run_script(work)
        assert result.returncode == 1
        assert "UNRESOLVABLE conflict" in result.stdout
        assert "other.txt" in result.stdout

    def test_leaves_a_clean_tree_for_the_recovery_branch(self, remote_and_clone):
        """create_recovery_pr.sh checks out a new branch; a tree left
        mid-rebase would break it. The June 2026 mass-stranding came from
        exactly this — a dirty tree after a failed resolution."""
        _, seed, work = remote_and_clone
        (work / "other.txt").write_text("ours\n")
        _git("add", "-A", cwd=work)
        _git("commit", "-m", "spacex ep47", cwd=work)
        _advance_origin(seed, "other.txt", "theirs\n", "concurrent edit")

        _run_script(work)
        assert not (work / ".git" / "rebase-merge").exists()
        assert not (work / ".git" / "rebase-apply").exists()
        status = _git("status", "--porcelain", cwd=work).stdout
        assert "UU " not in status, f"unmerged paths remain: {status!r}"


class TestNoSilentDataLoss:
    def test_script_never_uses_dash_x_theirs(self):
        """``-X theirs`` silently discards one side of a real conflict.
        The old inline loop used it; on a shallow clone it never ran, so
        the danger was masked rather than absent.

        Checks executable lines only — the script's header explains why
        the flag is avoided, and a naive substring search flags that
        explanation as the very thing it warns against."""
        code = [ln for ln in SCRIPT.read_text().splitlines()
                if ln.strip() and not ln.strip().startswith("#")]
        assert not any("-X theirs" in ln for ln in code), [
            ln for ln in code if "-X theirs" in ln]

    def test_regenerable_list_stays_narrow(self):
        """Every pattern here has its conflicting content REPLACED. A
        file that is not genuinely rebuildable from committed state would
        lose data without a trace."""
        body = SCRIPT.read_text()
        start = body.index("is_regenerable()")
        block = body[start:body.index("}", start)]
        patterns = [ln.strip() for ln in block.splitlines()
                    if not ln.strip().startswith("#") and "return 0" in ln]
        assert patterns == [
            "*.video.rss) return 0 ;;",
            "claims.html|claims/*.html) return 0 ;;",
            "blog/*/*.html) return 0 ;;",
            # Dec 15 2026: a show's own blog feed (Vancouver Ep084, #1961).
            "blog_*.rss) return 0 ;;",
            "*_podcast.??.rss|podcast.??.rss) LANG_FEED_RESOLVED=1; return 0 ;;",
            # Dec 24 2026: the launch cache vs the hourly refresh
            # (SpaceX Ep202, #2032).
            "api/spacex_launches.json|site/data/spacex_metrics.json) return 0 ;;",
        ], patterns


class TestWorkflowWiring:
    def test_workflow_calls_the_script(self):
        wf = (ROOT / ".github" / "workflows" / "run-show.yml").read_text()
        assert "scripts/push_show_artifacts.sh" in wf

    def test_the_dead_merge_fallback_is_gone(self):
        """It could never succeed under fetch-depth: 1 and cost four
        attempts plus 30s of sleeps on every conflict."""
        wf = (ROOT / ".github" / "workflows" / "run-show.yml").read_text()
        assert "refusing to merge unrelated histories" not in wf
        assert "git pull --no-rebase origin main -X theirs" not in wf

    def test_recovery_path_is_still_reachable(self):
        wf = (ROOT / ".github" / "workflows" / "run-show.yml").read_text()
        assert "create_recovery_pr.sh" in wf
        assert 'PUSH_SUCCEEDED' in wf


class TestStaleRebase:
    """Oct 18 2026: a checkpoint killed mid-rebase left .git/rebase-merge,
    every later `pull --rebase` refused to start, and the episode was lost."""

    def test_a_left_over_rebase_dir_does_not_strand_the_push(self, remote_and_clone):
        _, seed, work = remote_and_clone
        (work / "digest.md").write_text("top world ep26\n")
        _git("add", "-A", cwd=work)
        _git("commit", "-m", "omni_view_world ep26", cwd=work)
        _advance_origin(seed, "other.txt", "spacex moved\n", "spacex ep134")
        stale = work / ".git" / "rebase-merge"
        stale.mkdir()
        (stale / "head-name").write_text("refs/heads/main\n")

        result = _run_script(work, show="omni_view_world")
        assert result.returncode == 0, result.stdout + result.stderr
        assert not stale.exists()
        log = _git("log", "--oneline", "origin/main", cwd=work).stdout
        assert "omni_view_world ep26" in log and "spacex ep134" in log


class TestTheLaunchCacheCollision:
    """Dec 24 2026: "Refresh launch schedule" committed the launch cache at
    10:45 UTC while SpaceX Ep202 was in flight. The run had rewritten the
    same two files (they differed only by ``updated_at``), the rebase
    stopped on both, and an episode already on R2 went to recovery PR
    #2032."""

    def test_the_hourly_refresh_no_longer_strands_the_episode(
            self, remote_and_clone):
        _, seed, work = remote_and_clone
        for d in (seed, work):
            (d / "api").mkdir(exist_ok=True)
            (d / "site" / "data").mkdir(parents=True, exist_ok=True)
        (seed / "api" / "spacex_launches.json").write_text(
            '{"updated_at": "base"}\n')
        (seed / "site" / "data" / "spacex_metrics.json").write_text(
            '{"updated_at": "base"}\n')
        _git("add", "-A", cwd=seed)
        _git("commit", "-m", "seed cache", cwd=seed)
        _git("push", "origin", "main", cwd=seed)
        _git("pull", "--rebase", "origin", "main", cwd=work)

        (work / "api" / "spacex_launches.json").write_text(
            '{"updated_at": "10:47"}\n')
        (work / "site" / "data" / "spacex_metrics.json").write_text(
            '{"updated_at": "10:47"}\n')
        (work / "ep202.md").write_text("SpaceX Daily Ep202\n")
        _git("add", "-A", cwd=work)
        _git("commit", "-m", "Auto-generated: spacex", cwd=work)

        _git("pull", "--rebase", "origin", "main", cwd=seed)
        (seed / "api" / "spacex_launches.json").write_text(
            '{"updated_at": "10:45"}\n')
        (seed / "site" / "data" / "spacex_metrics.json").write_text(
            '{"updated_at": "10:45"}\n')
        _git("add", "-A", cwd=seed)
        _git("commit", "-m", "Auto-generated: launch schedule", cwd=seed)
        _git("push", "origin", "main", cwd=seed)

        result = _run_script(work)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "UNRESOLVABLE" not in result.stdout
        _git("pull", "--rebase", "origin", "main", cwd=seed)
        assert (seed / "ep202.md").exists()
        assert "<<<<<<<" not in (seed / "api" / "spacex_launches.json").read_text()
