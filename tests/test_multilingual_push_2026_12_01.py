"""Dec 1 2026: two translated episodes parked, then their dubs uploaded twice.

What happened, read from the run logs:

* 07:29 and 07:36 UTC — the multilingual runs for SpaceX Ep179 and Tesla
  Ep682 uploaded their RU and FR dubs, then tried to push.
* 07:44 — nightly maintenance's "safety net" ``build_language_feeds.py --all``
  committed all the language feeds (its 30-day window dropped the oldest
  item). Both runs' rebases stopped on a CONTENT conflict in
  ``spacex_podcast.{fr,ru}.rss`` / ``podcast.{fr,ru}.rss``. The workflow's
  own loop (``pull --rebase && push``, eight times) retried a conflict that
  can never resolve itself, and both commits went to recovery PRs #1792 and
  #1794. No branch ruleset was involved: main had none.
* 08:28 — the scheduled sweep checked out main, which had no upload record
  for either episode (the records were on the recovery branches), and
  uploaded all ten RU/FR videos a second time.

The guards below pin the two fixes: the sweep pushes through
``push_show_artifacts.sh``, which rebuilds a conflicting language feed, and
the sweep imports upload records parked on recovery branches before
anything uploads.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PUSH = ROOT / "scripts" / "push_show_artifacts.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "multilingual.yml"

sys.path.insert(0, str(ROOT / "scripts"))
import import_recovery_dub_records as imp  # noqa: E402

needs_git = pytest.mark.skipif(shutil.which("git") is None,
                               reason="git not available")


def _git(*args, cwd, check=True):
    return subprocess.run(["git", *args], cwd=str(cwd), check=check,
                          capture_output=True, text=True)


# A stand-in for scripts/build_language_feeds.py with the real CLI
# (positional slug): the feed is a pure function of the summaries file, the
# property the resolution relies on.
_FEED_STUB = (
    "import argparse, json, pathlib\n"
    "ap = argparse.ArgumentParser()\n"
    "ap.add_argument('show', nargs='?')\n"
    "ap.add_argument('--all', action='store_true')\n"
    "a = ap.parse_args()\n"
    "eps = json.loads(pathlib.Path('summaries.json').read_text())\n"
    "for lang in ('fr', 'ru'):\n"
    "    pathlib.Path(f'{a.show}_podcast.{lang}.rss').write_text(\n"
    "        '<rss>' + ','.join(str(e) for e in eps) + '</rss>\\n')\n"
)


@pytest.fixture()
def repos(tmp_path):
    origin = tmp_path / "origin.git"
    origin.mkdir()
    _git("init", "--bare", "--initial-branch=main", cwd=origin)
    seed = tmp_path / "seed"
    seed.mkdir()
    _git("init", "--initial-branch=main", cwd=seed)
    _git("config", "user.email", "t@example.com", cwd=seed)
    _git("config", "user.name", "T", cwd=seed)
    (seed / "scripts").mkdir()
    (seed / "scripts" / "build_language_feeds.py").write_text(_FEED_STUB)
    (seed / "summaries.json").write_text("[150, 151]\n")
    for lang in ("fr", "ru"):
        (seed / f"spacex_podcast.{lang}.rss").write_text(
            "<rss>150,151</rss>\n<lastBuildDate>Nov 30</lastBuildDate>\n")
    _git("add", "-A", cwd=seed)
    _git("commit", "-m", "seed", cwd=seed)
    _git("remote", "add", "origin", str(origin), cwd=seed)
    _git("push", "-u", "origin", "main", cwd=seed)
    work = tmp_path / "work"
    _git("clone", "--depth=1", f"file://{origin}", str(work), cwd=tmp_path)
    _git("config", "user.email", "t@example.com", cwd=work)
    _git("config", "user.name", "T", cwd=work)
    return seed, work


@needs_git
class TestTheLanguageFeedConflict:
    def _translate_ep179(self, work):
        (work / "summaries.json").write_text("[150, 151, 179]\n")
        for lang in ("fr", "ru"):
            (work / f"spacex_podcast.{lang}.rss").write_text(
                "<rss>150,151,179</rss>\n<lastBuildDate>Dec 1 07:40</lastBuildDate>\n")
        (work / "SpaceX_Daily_Ep179.fr.txt").write_text("traduction\n")
        _git("add", "-A", cwd=work)
        _git("commit", "-m", "Multilingual: spacex", cwd=work)

    def _nightly_rewrites_the_feeds(self, seed):
        # The nightly's 30-day window drops the oldest item and stamps a
        # new lastBuildDate: the same lines the sweep changed. It does not
        # touch the summaries.
        _git("pull", "--rebase", "origin", "main", cwd=seed)
        for lang in ("fr", "ru"):
            (seed / f"spacex_podcast.{lang}.rss").write_text(
                "<rss>151</rss>\n<lastBuildDate>Dec 1 07:44</lastBuildDate>\n")
        _git("add", "-A", cwd=seed)
        _git("commit", "-m", "Nightly maintenance", cwd=seed)
        _git("push", "origin", "main", cwd=seed)

    def test_the_dec_1_conflict_lands_instead_of_stranding(self, repos):
        seed, work = repos
        self._translate_ep179(work)
        self._nightly_rewrites_the_feeds(seed)
        env = dict(os.environ, SHOW="spacex", PUSH_ATTEMPTS="2")
        result = subprocess.run(["bash", str(PUSH)], cwd=str(work), env=env,
                                capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "resolved regenerable conflict: spacex_podcast.fr.rss" in result.stdout

    def test_the_landed_feed_is_rebuilt_not_taken_from_either_side(self, repos):
        """The committed bytes are a rebuild of the merged state, never
        whichever side of the conflict won."""
        seed, work = repos
        self._translate_ep179(work)
        self._nightly_rewrites_the_feeds(seed)
        env = dict(os.environ, SHOW="spacex", PUSH_ATTEMPTS="2")
        result = subprocess.run(["bash", str(PUSH)], cwd=str(work), env=env,
                                capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
        _git("fetch", "origin", cwd=work)
        for lang in ("fr", "ru"):
            landed = _git("show", f"origin/main:spacex_podcast.{lang}.rss",
                          cwd=work).stdout
            assert landed == "<rss>150,151,179</rss>\n", landed

    def test_an_unknown_conflict_still_goes_to_the_recovery_branch(self, repos):
        seed, work = repos
        self._translate_ep179(work)
        _git("pull", "--rebase", "origin", "main", cwd=seed)
        (seed / "SpaceX_Daily_Ep179.fr.txt").write_text("autre\n")
        _git("add", "-A", cwd=seed)
        _git("commit", "-m", "someone else", cwd=seed)
        _git("push", "origin", "main", cwd=seed)
        failure = work.parent / "push_failure.txt"
        env = dict(os.environ, SHOW="spacex", PUSH_ATTEMPTS="1",
                   PUSH_FAILURE_FILE=str(failure))
        result = subprocess.run(["bash", str(PUSH)], cwd=str(work), env=env,
                                capture_output=True, text=True)
        assert result.returncode == 1
        assert "UNRESOLVABLE conflict: SpaceX_Daily_Ep179.fr.txt" in result.stdout
        # The recovery PR names the conflict instead of blaming GitHub.
        assert "conflict: SpaceX_Daily_Ep179.fr.txt" in failure.read_text()

    def test_the_recovery_pr_body_reads_the_recorded_cause(self):
        body = (ROOT / "scripts" / "create_recovery_pr.sh").read_text()
        assert "PUSH_FAILURE_FILE" in body
        assert "This is not a GitHub outage" in body

    def test_the_root_tesla_feed_is_matched_and_the_video_feed_is_not(self):
        body = PUSH.read_text()
        line = next(ln for ln in body.splitlines()
                    if "LANG_FEED_RESOLVED=1; return 0" in ln)
        assert "podcast.??.rss" in line and "*_podcast.??.rss" in line
        # "video" is five letters: podcast.video.rss never matches ??.
        assert "video" not in line


class TestTheWorkflowUsesTheScript:
    def _commit_step(self):
        text = WORKFLOW.read_text()
        start = text.index("- name: Commit and push ${{ matrix.show }}")
        return text[start:]

    def test_the_commit_step_pushes_through_push_show_artifacts(self):
        step = self._commit_step()
        assert "scripts/push_show_artifacts.sh" in step
        assert 'SHOW="${{ matrix.show }}"' in step

    def test_the_bare_retry_loop_is_gone(self):
        code = [ln for ln in self._commit_step().splitlines()
                if not ln.strip().startswith("#")]
        assert not any("git pull --rebase origin main && git push" in ln
                       for ln in code)

    def test_the_recovery_pr_is_still_the_last_resort(self):
        assert "scripts/create_recovery_pr.sh" in self._commit_step()

    def test_records_are_imported_before_any_dub_uploads(self):
        text = WORKFLOW.read_text()
        imp_at = text.index("scripts/import_recovery_dub_records.py")
        assert imp_at < text.index("scripts/publish_ru_dubs.py")
        assert imp_at < text.index("scripts/publish_lang_dubs.py")


def _row(ep, vid, kind="short"):
    return {"video_id": vid, "episode": ep, "kind": kind, "channel": "ru"}


class TestRecordImport:
    def test_the_0828_sweep_would_have_skipped_ep179(self):
        """main at 08:28 had rows up to Ep178; the branch held Ep179's."""
        main = {"schema_version": 1, "videos": [_row(178, "a")]}
        parked = {"schema_version": 1,
                  "videos": [_row(178, "a"), _row(179, "2dpZmWpxDX0"),
                             _row(179, "x8jf4NfMOSI")]}
        added = imp.merge_rows(main, parked, "recovery/multilingual-spacex-1-2")
        assert [r["video_id"] for r in added] == ["2dpZmWpxDX0", "x8jf4NfMOSI"]
        assert 179 in imp.uploaded_episodes(main)
        assert all(r["imported_from"] == "recovery/multilingual-spacex-1-2"
                   for r in added)

    def test_an_episode_main_already_uploaded_is_left_alone(self):
        """Today's state: main has its own Ep179 set. Importing the parked
        set would record ten duplicates as if they were the episode's."""
        main = {"videos": [_row(179, "DZQisfdN0Uc")]}
        parked = {"videos": [_row(179, "2dpZmWpxDX0")]}
        assert imp.merge_rows(main, parked, "b") == []
        assert [v["video_id"] for v in main["videos"]] == ["DZQisfdN0Uc"]

    def test_status_rows_never_import(self):
        """A deferral or failure row means nothing was uploaded; importing it
        must not make the episode read done."""
        main = {"videos": []}
        parked = {"videos": [{"episode": 179, "kind": "long",
                              "status": "deferred"}]}
        assert imp.merge_rows(main, parked, "b") == []
        assert imp.uploaded_episodes(main) == set()

    @needs_git
    def test_reads_a_real_recovery_branch(self, tmp_path, monkeypatch):
        origin = tmp_path / "origin.git"
        origin.mkdir()
        _git("init", "--bare", "--initial-branch=main", cwd=origin)
        seed = tmp_path / "seed"
        seed.mkdir()
        _git("init", "--initial-branch=main", cwd=seed)
        _git("config", "user.email", "t@example.com", cwd=seed)
        _git("config", "user.name", "T", cwd=seed)
        idx = seed / "digests" / "spacex" / "youtube_videos.ru.json"
        idx.parent.mkdir(parents=True)
        idx.write_text(json.dumps({"schema_version": 1,
                                   "videos": [_row(178, "a")]}))
        _git("add", "-A", cwd=seed)
        _git("commit", "-m", "seed", cwd=seed)
        _git("remote", "add", "origin", str(origin), cwd=seed)
        _git("push", "-u", "origin", "main", cwd=seed)
        _git("checkout", "-b", "recovery/multilingual-spacex-9-9", cwd=seed)
        idx.write_text(json.dumps({"schema_version": 1, "videos": [
            _row(178, "a"), _row(179, "parked")]}))
        _git("commit", "-am", "parked", cwd=seed)
        _git("push", "origin", "recovery/multilingual-spacex-9-9", cwd=seed)

        work = tmp_path / "work"
        _git("clone", "--depth=1", f"file://{origin}", str(work), cwd=tmp_path)
        monkeypatch.setattr(imp, "PROJECT_ROOT", work)
        monkeypatch.setattr(imp, "output_dir_for", lambda show: "digests/spacex")
        assert imp.run("spacex") == 0
        data = json.loads((work / "digests/spacex/youtube_videos.ru.json").read_text())
        assert [v["video_id"] for v in data["videos"]] == ["a", "parked"]
