#!/usr/bin/env bash
# Put this job's commits on top of the latest main, without main's history.
#
# Every job checks out one commit deep, and `git pull --rebase origin main`
# then asks GitHub for everything reachable from the new tip that is not
# reachable from that one commit. While main moves by plain commits that is a
# handful. A pull request merged with a merge commit has a second parent, and
# that parent leads around the one commit the job has: git downloads the whole
# history of the repository. On Dec 28 2026 pull request #2076 was merged at
# 09:18 UTC and the video job in flight spent 8 minutes in that fetch (4 to 16
# seconds the day before). The show runs' early push has 300 seconds for
# everything, so a merge at the wrong minute costs an episode its place in the
# day (Top World, Oct 18 2026: killed at 300 s in this same command).
#
# So: note where our commits start, fetch the tip alone, and move them there.
# One commit deep the tip is still a whole tree, so conflicts, `--ours` and
# `--theirs` read exactly as they do in a `git pull --rebase`.
#
# Arguments are passed on to `git rebase` (`--autostash`). A full clone, a
# branch that never knew main, or a fetch that fails takes the old way.
#
# Exit status: that of the rebase. Non-zero with conflicted files means a
# stopped rebase is waiting for the caller, as after `git pull --rebase`.

set -uo pipefail

if [ "$(git rev-parse --is-shallow-repository 2>/dev/null)" = "true" ]; then
  # Where our commits start. Asked of main's reflog first: after an attempt
  # that fetched and then stopped, origin/main is a commit this clone sees no
  # parents of, and only the reflog still knows the one we started from.
  base="$(git merge-base --fork-point refs/remotes/origin/main HEAD 2>/dev/null \
    || git merge-base refs/remotes/origin/main HEAD 2>/dev/null || true)"
  if [ -n "$base" ] && git fetch --depth=1 origin main; then
    tip="$(git rev-parse FETCH_HEAD)"
    git rebase "$@" --onto "$tip" "$base"
    exit $?
  fi
fi
git pull --rebase "$@" origin main
