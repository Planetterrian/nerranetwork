#!/usr/bin/env bash
# Push one show's generated artifacts to main, surviving concurrent jobs.
#
# Incident, 28 July 2026 (SpaceX Ep47, run 30354757421): the rebase hit a
# content conflict in spacex_podcast.video.rss, the merge fallback failed
# four times with "fatal: refusing to merge unrelated histories", and the
# episode ended up stranded in recovery PR #892.
#
# Two separate defects, and the second is the one that mattered:
#
# 1. Ownership. The show job commits *.video.rss via `git add '*.rss'`,
#    and the nightly runs build_video_feeds.py --all, which rewrites
#    every video feed. Two writers, one file. The workflow already
#    documents this exact failure class for network.rss and blog.rss and
#    excludes them; *.video.rss behaves identically and was never added.
#
# 2. The merge fallback could never work. Checkout is fetch-depth: 1, so
#    a shallow clone has no common ancestor with the fetched tip and git
#    refuses outright. That branch has been dead since it was written —
#    every conflict, of any kind, went straight to a recovery branch
#    after four guaranteed-doomed attempts and 30s of sleeps.
#
# The fix here is to resolve rather than merge. The conflicting feeds are
# DETERMINISTIC: they rebuild exactly from digests/<slug>/video_assets.json
# and the summaries JSON, both of which merge cleanly because concurrent
# shows touch different files. So on conflict we take our side and
# regenerate, which is correct by construction rather than by luck.
#
# `-X theirs` is deliberately NOT used anywhere below. On a real conflict
# it silently discards one side, and "silently discards an episode" is
# strictly worse than "opens a recovery PR".
#
# Environment:
#   SHOW           show slug, used to regenerate its feed after a resolve
#   PUSH_ATTEMPTS  optional, default 4
#
# Exit status: 0 when the push landed, 1 when the caller should fall back
# to the recovery-branch path.

set -uo pipefail

SHOW="${SHOW:-}"
ATTEMPTS="${PUSH_ATTEMPTS:-4}"
LANG_FEED_RESOLVED=0
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# What stopped the push, for scripts/create_recovery_pr.sh to put in the
# PR body. Dec 1 2026: both recovery PRs said "a GitHub server-side error"
# when the cause was a content conflict in two language feeds, and the
# misdiagnosis sent the search to a branch ruleset that did not exist.
FAILURE_FILE="${PUSH_FAILURE_FILE:-${RUNNER_TEMP:-/tmp}/push_failure.txt}"
: > "$FAILURE_FILE" 2>/dev/null || FAILURE_FILE=/dev/null
note_failure() { echo "$1" >> "$FAILURE_FILE" 2>/dev/null || true; }

# Files git cannot three-way merge but this repo can rebuild from
# committed state. Keep this list tight: anything listed here has its
# conflicting content REPLACED, so a file that is not truly regenerable
# would lose data silently.
is_regenerable() {
  case "$1" in
    *.video.rss) return 0 ;;
    # The claims ledger pages are rendered from committed *_claims.json
    # sidecars and refreshed by --network / --static-pages; whichever side
    # wins here is at most one episode stale. On 2026-10-02 claims.html was
    # written by every show run and NOT on this list, so eleven episodes
    # went to recovery branches on an unresolvable conflict in a page
    # nobody needed resolved. The per-show path no longer writes it; this
    # entry is the belt behind that brace.
    claims.html|claims/*.html) return 0 ;;
    # A show's blog posts and its blog index are rendered from committed
    # digests + summaries by the templates. Two writers re-render ALL of a
    # show's posts: the show run, and the multilingual sweep after it
    # translates an episode. On 2026-10-07 the sweep committed Fascinating
    # Frontiers' posts three times while FF's own run was in flight, the
    # run's rebase stopped on ep074-ep214, and FF, First Principles and
    # SpaceX all went to recovery branches (#1376-#1378) — the delayed
    # GitHub cron then produced FF and FPD a SECOND time hours later, and
    # Nerra Daily shipped without them. The run's side is the right one to
    # keep: it carries the new episode's post, the previous post's "next"
    # link and the index entry. Whatever the sweep changed on an older
    # post comes back on the sweep's own next pass, which re-renders every
    # post after it translates this episode. blog/index.html (the network
    # hub) is not matched: it is restored to HEAD before the commit.
    blog/*/*.html) return 0 ;;
    # A show's own blog feed (blog_<show>.rss) is rendered by the same
    # --blogs step from the same committed digests, and the nightly writes
    # it too: every nightly re-renders all 31 of them, which moves only
    # <lastBuildDate>. On 2026-12-15 GitHub's late delivery of the nightly
    # cron landed at 13:25 UTC, mid-way through Vancouver's run; the run's
    # rebase stopped on blog_vancouver.rss (its new item sits two lines
    # under that date) and an episode already on R2 and YouTube was left on
    # recovery PR #1961. The run's side carries the new item; the nightly's
    # side differs by a timestamp. The network aggregate blog.rss is NOT
    # matched (it is restored to HEAD before the commit).
    blog_*.rss) return 0 ;;
    # The per-language podcast feeds (spacex_podcast.fr.rss, and Tesla's
    # root podcast.ru.rss) are rebuilt from digests/<slug>/summaries_*.json
    # by scripts/build_language_feeds.py, and they have two writers: the
    # multilingual sweep after it translates an episode, and the nightly
    # "safety net" rebuild, whose 30-day window drops the oldest item each
    # morning. On 2026-12-01 the nightly committed all eight language feeds
    # at 07:44 UTC while the SpaceX and Tesla translations were in flight;
    # both rebases stopped on spacex_podcast.fr.rss / .ru.rss and podcast.fr.rss
    # eight times running and the episodes went to recovery PRs #1792 and
    # #1794. Resolved by regeneration below, never by picking a side.
    *_podcast.??.rss|podcast.??.rss) LANG_FEED_RESOLVED=1; return 0 ;;
    # The launch-library cache and the monthly metrics derived from it are
    # a fresh read of The Space Devs API, never an edit: the SpaceX show
    # run rewrites both (shows/hooks/spacex.py, beside the episode) and,
    # since Dec 20, "Refresh launch schedule" commits them every hour. On
    # 2026-12-24 that refresh landed at 10:45 UTC while SpaceX Ep202 was
    # in flight; the two sides differed only by their updated_at stamp and
    # the episode, already on R2, went to recovery PR #2032. The run's
    # side is a read made minutes later; the next hourly refresh rewrites
    # it either way.
    api/spacex_launches.json|site/data/spacex_metrics.json) return 0 ;;
    *) return 1 ;;
  esac
}

# Rebuild the feeds we resolved by fiat, so the committed bytes match
# what a clean run would produce rather than whichever side won.
regenerate_feeds() {
  [ -n "$SHOW" ] || return 0
  if [ -f scripts/build_video_feeds.py ]; then
    python scripts/build_video_feeds.py "$SHOW" >/dev/null 2>&1 || true
    git add -- '*.video.rss' 2>/dev/null || true
  fi
  # Only when a language feed was actually resolved: the show run's path
  # never writes these, so it never pays for the rebuild. The rebuild reads
  # the summaries JSON as merged by this rebase, so the feed carries both
  # this run's new episode and whatever the other writer changed.
  if [ "$LANG_FEED_RESOLVED" = "1" ] && [ -f scripts/build_language_feeds.py ]; then
    python scripts/build_language_feeds.py "$SHOW" >/dev/null 2>&1 \
      || echo "::warning::Language-feed rebuild after a resolved conflict failed for $SHOW; the side carrying this run's episode was kept"
    # One pathspec per add: git refuses the WHOLE add when any pathspec
    # matches nothing, and only Tesla has a root podcast.<lang>.rss.
    git add -- '*_podcast.??.rss' 2>/dev/null || true
    git add -- 'podcast.??.rss' 2>/dev/null || true
  fi
}

# Returns 0 only when EVERY conflicted path was regenerable. A single
# unknown conflict means we must not continue — a wrong auto-resolution
# is worse than a recovery PR, because nobody reviews a green run.
resolve_conflicts() {
  local conflicted
  conflicted="$(git diff --name-only --diff-filter=U)"
  [ -n "$conflicted" ] || return 1

  local unresolved=0 f
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    if is_regenerable "$f"; then
      # During a rebase, --theirs is the commit being replayed (ours),
      # and --ours is upstream. The naming is inverted from intuition;
      # we want the version carrying this run's new episode.
      git checkout --theirs -- "$f" 2>/dev/null \
        || git checkout --ours -- "$f" 2>/dev/null || true
      git add -- "$f" 2>/dev/null || true
      echo "  resolved regenerable conflict: $f"
    else
      echo "  UNRESOLVABLE conflict: $f"
      note_failure "conflict: $f"
      unresolved=1
    fi
  done <<< "$conflicted"

  [ "$unresolved" -eq 0 ]
}

# A rebase left in progress by a killed process (the audio-first checkpoint
# timing out, Oct 18 2026) makes every `git pull --rebase` refuse to start,
# which the loop below would read as a conflict on every attempt.
clear_stale_rebase() {
  local gd
  gd="$(git rev-parse --git-dir 2>/dev/null || echo .git)"
  if [ -d "$gd/rebase-merge" ] || [ -d "$gd/rebase-apply" ]; then
    echo "Clearing a rebase left in progress by an earlier process"
    git rebase --abort 2>/dev/null || true
    rm -rf "$gd/rebase-merge" "$gd/rebase-apply"
  fi
}

for attempt in $(seq 1 "$ATTEMPTS"); do
  clear_stale_rebase
  if bash "$HERE/rebase_on_main.sh"; then
    if git push origin main; then
      echo "Push succeeded on attempt $attempt (rebase)"
      exit 0
    fi
    note_failure "push refused after a clean rebase (attempt $attempt)"
  else
    echo "Rebase hit a conflict on attempt $attempt — inspecting..."
    if resolve_conflicts; then
      regenerate_feeds
      if GIT_EDITOR=true git rebase --continue; then
        if git push origin main; then
          echo "Push succeeded on attempt $attempt (rebase + regenerated feeds)"
          exit 0
        fi
      else
        echo "rebase --continue failed — aborting to a clean tree"
        git rebase --abort 2>/dev/null || true
      fi
    else
      echo "Conflict is not auto-resolvable — aborting rebase"
      git rebase --abort 2>/dev/null || true
    fi
  fi

  if [ "$attempt" -lt "$ATTEMPTS" ]; then
    echo "Push failed on attempt $attempt, retrying in $((attempt * 5))s..."
    sleep $((attempt * 5))
  fi
done

echo "All direct push attempts to main exhausted."
exit 1
