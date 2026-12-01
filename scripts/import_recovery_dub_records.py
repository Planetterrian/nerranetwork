#!/usr/bin/env python3
"""Copy dub upload records parked on ``recovery/*`` branches into the workspace.

Why this exists
---------------
The multilingual sweep uploads a show's Russian and French dubs to YouTube
and records each upload in ``digests/<dir>/youtube_videos.<lang>.json``. That
file is the ONLY thing that stops the next sweep from uploading the same
episode again (``publish_ru_dubs._already_done`` /
``publish_lang_dubs._already_done``).

When the job's push fails, ``scripts/create_recovery_pr.sh`` parks the commit,
records included, on a ``recovery/<show>-<run>-<ts>`` branch. Main does not
have them. On 2026-12-01 the 08:28 UTC sweep checked out main 16 and 22
minutes after SpaceX Ep179 and Tesla Ep682 were parked (#1792, #1794), found
no record for either episode, and uploaded all ten RU/FR videos a second
time.

What it does
------------
For every ``recovery/*`` branch on origin, read each
``digests/<dir>/youtube_videos*.json`` of this show and append the rows that
carry a ``video_id`` for an episode the local index has NO uploaded row for.
That is exactly the condition under which the publish step would upload, so
an import can only ever prevent an upload, never hide a gap: an episode main
already has rows for is left alone (its uploads happened from main's side,
and the branch's rows are a duplicate set to be reconciled by hand).

Each imported row carries ``imported_from: <branch>`` so the reconciliation
is visible in the committed file. Nothing is deleted and no branch is
touched.

Usage::

    python scripts/import_recovery_dub_records.py spacex
    python scripts/import_recovery_dub_records.py spacex --dry-run
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s",
                    stream=sys.stdout)
logger = logging.getLogger("import_recovery_dub_records")

BRANCH_PREFIX = "recovery/"
INDEX_GLOB = "youtube_videos*.json"


def _git(*args: str, check: bool = True) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True,
                          check=check, cwd=PROJECT_ROOT).stdout


def remote_recovery_branches() -> list[str]:
    out = _git("ls-remote", "--heads", "origin", f"refs/heads/{BRANCH_PREFIX}*")
    branches = []
    for line in out.splitlines():
        parts = line.split("\t", 1)
        if len(parts) == 2 and parts[1].startswith("refs/heads/"):
            branches.append(parts[1][len("refs/heads/"):])
    return sorted(branches)


def uploaded_episodes(data: dict) -> set:
    """Episodes with at least one row carrying a video_id (the publish
    steps' "already recorded" test)."""
    return {v.get("episode") for v in data.get("videos", [])
            if isinstance(v, dict) and v.get("video_id")
            and v.get("kind") in ("long", "short")}


def merge_rows(local: dict, parked: dict, branch: str) -> list[dict]:
    """Append to ``local`` the parked rows for episodes ``local`` has no
    upload for. Returns the rows added."""
    have_eps = uploaded_episodes(local)
    have_ids = {v.get("video_id") for v in local.get("videos", [])
                if isinstance(v, dict)}
    added = []
    for row in parked.get("videos", []):
        if not isinstance(row, dict) or not row.get("video_id"):
            continue
        if row.get("episode") in have_eps or row["video_id"] in have_ids:
            continue
        new = dict(row)
        new["imported_from"] = branch
        added.append(new)
        have_ids.add(row["video_id"])
    if added:
        local.setdefault("videos", []).extend(added)
    return added


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"schema_version": 1, "videos": []}
    return data if isinstance(data, dict) else {"schema_version": 1, "videos": []}


def output_dir_for(show: str) -> str:
    from engine.config import load_config
    cfg = load_config(str(PROJECT_ROOT / "shows" / f"{show}.yaml"))
    return str(Path(cfg.episode.output_dir)).strip("/")


def run(show: str, *, dry_run: bool = False) -> int:
    out_dir = output_dir_for(show)
    branches = remote_recovery_branches()
    if not branches:
        logger.info("No recovery branches on origin — nothing to import.")
        return 0
    total = 0
    for branch in branches:
        ref = f"refs/remotes/origin/{branch}"
        fetched = subprocess.run(
            ["git", "fetch", "--depth=1", "--quiet", "origin",
             f"+refs/heads/{branch}:{ref}"],
            capture_output=True, text=True, cwd=PROJECT_ROOT)
        if fetched.returncode != 0:
            logger.warning("could not fetch %s: %s", branch,
                           fetched.stderr.strip()[:200])
            continue
        names = _git("ls-tree", "--name-only", ref, f"{out_dir}/",
                     check=False).split()
        for name in names:
            if not Path(name).match(INDEX_GLOB):
                continue
            try:
                parked = json.loads(_git("show", f"{ref}:{name}"))
            except (subprocess.CalledProcessError, json.JSONDecodeError):
                continue
            if not isinstance(parked, dict):
                continue
            local_path = PROJECT_ROOT / name
            local = _read_json(local_path)
            added = merge_rows(local, parked, branch)
            if not added:
                continue
            total += len(added)
            eps = sorted({r.get("episode") for r in added}, key=str)
            print(f"::warning::{name}: {len(added)} upload record(s) for "
                  f"episode(s) {eps} exist only on {branch} — imported so "
                  f"this sweep does not upload them again. Merge or close "
                  f"that branch's recovery PR.")
            if not dry_run:
                local_path.parent.mkdir(parents=True, exist_ok=True)
                local_path.write_text(
                    json.dumps(local, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    logger.info("%s: %d record(s) %s from %d recovery branch(es).", show,
                total, "would be imported" if dry_run else "imported",
                len(branches))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("show", help="Show slug (shows/<slug>.yaml)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    return run(args.show, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
