# Tests and workflows review (Nov 30 2026)

Operator brief: building on the Nov 23-30 weekly quality review, review every
test and every workflow; make them more efficient and resilient; remove what
is unnecessary, redundant or obsolete; make sure the tools are current and use
the features that make the network better; and make staying current ongoing,
not a one-off.

Read: all 69 workflows, the 595 test files (18,386 tests), every Actions run
of November 1-30 (11,392 runs, 435 distinct workflow/run names), the log of
every failed Run Tests / Curriculum / E2E run (209), the head-commit checks of
all 150 pull requests merged in November, xAI's release notes (updated Nov 24),
and the installed versions of every Python and npm dependency.

## 1. What the record says

**Main was red for ~280 hours in November (39% of the month)** across 14
spells; the longest ran from Nov 16 22:56 UTC for seven days. 51 of 156 push
runs of Run Tests on main failed, and 96 of 191 pull-request runs.

**Almost every red spell was a test reading live output, not a code defect.**
The tests that failed most on main:

| Failures on main | Test | Reads |
|---|---|---|
| 10 | `TestNarrativeQueueRunway::test_first_principles_alternation_stocked` | the live topic queue |
| 5 | `TestRealShowsProduceTheMetadata::test_every_item_gets_a_transcript_and_chapters` | committed transcripts + chapters |
| 5 | `TestNoNetworkRegressionOnCommittedDigests::test_recent_digests_do_not_trigger_regeneration` | the last 60 digests |
| 4 | `TestKnownSectionsOnlyChapters::test_no_committed_chapters_json_outside_known_set` | SpaceX chapter files |
| 4 | `TestTheFleetChapter::test_a_short_line_is_anchored_by_the_lines_after_it` | Offshore North digests |
| 4 | `TestPromoCutHardening::test_every_recent_lineup_transcript_hits_a_frame` | Whisper transcripts |
| 3 | `TestTheLivePolicyAfterTheReset::*` | `api/youtube_policy.json` |
| 3 | `TestRepeats::test_the_gemini_launch_told_by_two_shows_is_found` | committed digests |
| 3 | `TestPredictionMarkets::test_curriculum_restocked` | the live curriculum |
| 2 | `TestTheDubKeepsTheLines`, `TestDeadUrlAudit`, `TestCostLedgerIsRead` | dubs, GA4, cost ledger |

The exceptions were one dependency drift (`test_one_dropped_connection_is_retried_on_the_same_model`,
5 failures: an unpinned `openai` release changed `APIConnectionError`) and one
real code change (the "Vancouver time" wording, 3 failures, fixed the same day).

**47 of the 150 merged pull requests had a failing `test` check on their head
commit and 11 had none** (eight review-agent PRs whose runs were held at
`action_required`, three earlier). `main` has no branch protection and no
ruleset. Once main is red every PR is red, so a red check stopped meaning
anything, and real regressions rode in beside the data failures.

**A per-show smoke failure cost an episode run.** On Nov 25 Omni View's run
died in `run-show.yml`'s smoke step on `test_config.py::TestLoadConfigRealFiles::test_env_intel_show`,
a test of ANOTHER show's YAML that a PR had changed while main was red.

**The review agent's PRs still cannot run CI.** PR #1758 (Nov 26) is open
with Run Tests, Curriculum and E2E all at `action_required`;
`REVIEW_PR_TOKEN` is not set.

**A pinned model was retired under us, silently.** xAI retired
`grok-imagine-image-quality` and `grok-imagine-image-pro` on Nov 2 and routes
both to `grok-imagine-image-2.0-low`. `engine/thumbnail_v2.py`
(`HEADLINE_IMAGE_MODEL`) and the book series pin it, so every headline
thumbnail since Nov 2 has been drawn by the LOW tier of the new model with no
error anywhere. `grok-voice-2.0` (deprecated Oct 14) survives only in the
dormant `nerra_voices_xai_key_check.yml`.

## 2. Fixed in this pass (draft PR; guards `tests/test_ci_resilience_2026_11_30.py`)

1. **Live-data tests leave the merge gate.** `tests/live_data_tests.txt` lists
   every test function that reads pipeline output (measured, not guessed:
   `tests/_live_data_probe.py` records every file a test opens through
   `sys.addaudithook`): 1,060 test functions in 274 files, 1,561 test cases,
   8.5% of the suite, and the slow half of it: locally the gate suite now
   runs 16,819 tests in 6 minutes where the whole suite took 14.
   `conftest.py` gives them the `live_data` marker; Run
   Tests runs `-m "not live_data"`; the new **Data checks** workflow runs them
   twice a day on main, on every PR as an advisory check, and keeps ONE issue
   (label `data-checks`) open while they fail. Mondays the whole suite runs
   under the probe and `scripts/live_data_tests.py --check` fails on any
   unlisted reader, so the list cannot rot.
2. **Run Tests reports every failure**: `--maxfail=25` replaces `-x` (one
   failure hid the rest; the Nov 24 pass found two red tests behind one).
3. **A merge gate in code until GitHub enforces one**:
   `scripts/merge_gate.py merge <n>` refuses unless `test` ran and every
   gating check (`test`, `curriculum`, `playwright`, `vitest`) is green on the
   head commit; CLAUDE.md now says every Claude merge goes through it.
   `merge_gate.py audit` runs nightly and names any merge that skipped it.
4. **The review agent's PRs get CI without approval**: `show-review.yml`
   dispatches Run Tests, Curriculum, E2E and Data checks on its branch
   (`workflow_dispatch` is allowed with the default token, and the checks
   attach to the same commit). With `REVIEW_PR_TOKEN` set it steps aside.
5. **Every pinned xAI id is checked nightly**: `scripts/check_model_ids.py`
   reads every `grok-*` literal in the code and the show YAML, asks xAI's
   `/models`, `/language-models` and `/image-generation-models`, and writes
   `api/model_currency.json` with `unserved` (a warning each) and
   `new_models` (a notice each). Unread is `null`, never empty.
6. **actionlint is pinned** (`actionlint-py==1.7.12.25`) instead of
   `curl .../main/scripts/download-actionlint.bash | bash -s -- latest`: the
   merge gate no longer runs whatever an upstream branch holds that minute.
7. **Node 24 (current LTS) in E2E and the Workers tests**; Playwright's
   browser is cached and its install retried (an apt exit 100 failed it three
   times in November).
8. **Dependabot covers every lockfile**: `workers/voices` and
   `workers/scheduler` (both stuck on wrangler 4.151.1, current 4.169.1) and
   `e2e/` (Playwright 1.64.1, current 1.65.1) join pip, actions and gallery.
9. **A next-Python lane**: Mondays the code suite also runs on Python 3.15
   (released October) as an advisory job; its summary is the to-do list before
   the network moves.

## 3. Proposals awaiting the operator (ranked)

**Needs Patrick's hands in GitHub**

A. **A ruleset that requires green checks to merge.** Settings → Rules →
   Rulesets → New branch ruleset: target `main`; enforcement Active; rules
   "Require a pull request before merging" (0 approvals) and "Require status
   checks to pass" with `test`, `curriculum` and `playwright`; bypass list:
   **GitHub Actions** (the pipeline pushes episodes straight to main ~100
   times a day and must keep doing so). Do not add Repository admin to the
   bypass list, or merges made with your token skip the gate. If GitHub
   Actions cannot be added as a bypass actor on a personal repository, keep
   the code gate in §2.3 and skip this.

B. **`REVIEW_PR_TOKEN`** (fine-grained PAT, this repository, Contents and
   Pull requests read/write) as an Actions secret. Optional now that §2.4
   dispatches CI, but it lets the PR's own runs start.

**Build next (Claude, on a go)**

C. **Lock the Python dependencies.** `requirements.txt` is floors only
   (`>=`), so every run installs whatever PyPI published that hour; that is
   how `openai` broke Run Tests on Nov 24 and how PyAV 19 cost a day of
   transcripts on Oct 8. Proposal: `requirements.in` keeps the floors,
   `requirements.txt` becomes the `pip-compile` output with exact pins,
   Dependabot's pip updater (it reads pip-compile files) opens ONE grouped
   PR a week that must pass the gate. Production then changes only through a
   tested PR, and staying current is that weekly PR.

D. **Restore the headline thumbnail model** to a served id:
   `grok-imagine-image-2.0` at the quality the old tier bought, through the
   model-upgrade playbook (one show first, look at a week of thumbnails),
   plus the book series config. Cost per image changes; your call.

E. **Shard Run Tests across three jobs** (10-20 minutes today on one
   four-core runner; ~5 minutes sharded). Public repository, so no cost;
   the trade is three more concurrent jobs against the 20-job limit at
   slate time.

F. **Scope `run-show.yml`'s smoke step to code guards only**: drop
   `test_config.py::TestLoadConfigRealFiles` (other shows' YAML) from it, or
   make the step advisory once the ruleset (A) is on, so one PR can never
   stop another show's episode again.

G. **Fold Curriculum invariants into Data checks.** It runs on every push to
   main (382 runs in November) to watch queues that change once a day; Data
   checks' two daily runs cover it.

H. **Pages from Actions, not the branch.** "pages build and deployment" ran
   3,087 times in November (1,878 cancelled as superseded, 15 failed). A
   Pages workflow at the end of finalize would publish once per slate step
   and publish only site files. Larger change; worth a separate thread.

I. **Pause dormant schedules**: `mit-live-executor` (twice each weekday),
   `mit-shadow-executor` and `snaptrade-mirror` run clean no-ops until the
   SnapTrade Phase-0 to-do is done. Keep `workflow_dispatch`.

J. **Workers deploy from CI.** Every Worker change waits for a manual
   `wrangler deploy` (three rows in `docs/outstanding.md` this month;
   landmine #24 is "what fires is what was last deployed"). A deploy job on
   merge, gated on the Workers tests, with a `CLOUDFLARE_API_TOKEN` secret.
   Also: gallery and voices run on `compatibility_date = "2024-12-01"`; bump
   with the tests.

**Removals (need your confirmation)**

| Remove | Why |
|---|---|
| `capture-site-screens.yml`, `scripts/capture_site_screens.py`, `assets/site_screens/` (2.2 MB) | Nothing reads the screens since Nov 3 (`engine/promo_card.py` renders from data); the monthly job still runs |
| `build-broll-pool.yml`, `share-cards-backfill.yml`, `nerra_voices_backfill_videos.yml` | Never run once |
| `backfill-dub-playlists.yml`, `backfill-video-feeds.yml`, `submit-podcast-directories.yml` | One-off backfills, last run July |
| `nerra_voices_xai_key_check.yml` | One run (Sep 10); names the deprecated `grok-voice-2.0` |
| `probe-x-search.yml`, `probe-tts-tags.yml`, `verify-youtube-analytics.yml` | One-off probes, last run Oct |
| root `package-lock.json` | Empty, no `package.json` beside it |

Each removal also edits the guard tests that name the file.

## 4. Staying current, ongoing

What now runs without anyone remembering to:

- **Weekly**: Dependabot PRs for pip, actions and all four npm trees (and, with
  C, exact Python pins), each gated by Run Tests.
- **Nightly**: the pinned-model check (`api/model_currency.json`): a retired
  id warns the night after, a newly served model is announced the night it
  appears, and the model-upgrade playbook decides the rest.
- **Weekly**: the next-Python lane and the live-data probe in Data checks.
- **Proposed**: a "tools" target in the review rotation once a quarter that
  reads `api/model_currency.json`, the next-Python summary and the open
  Dependabot PRs together and writes one ranked list like this one.

The latest network review is Nov 5; the weekly quality review's third fix (a
network review on a schedule) is still open.

## 5. "Do all recommendations" (operator, Nov 30 2026)

Built in the same pull request:

- **C** `requirements.in` holds the floors; `requirements.txt` is the
  `pip-compile` lock (Python 3.14, 97 exact pins). The whole code suite
  passed on a fresh 3.14 install of the lock. Guard `TestPythonLock`.
- **D** `engine/thumbnail_v2.HEADLINE_IMAGE_MODEL` and both book series pin
  `grok-imagine-image-2.0` ($0.04, "auto" quality). Look at the first week
  of headline thumbnails; published book volumes keep their art.
- **E** Run Tests is a `lint` job, three `tests (n/3)` shards (whole files,
  balanced by test count, `NERRA_TEST_SHARD`) and the `test` job that
  passes only when all of them did. `test` stays the required check name.
- **F** The per-show smoke step is advisory (`continue-on-error`) and skips
  live-data tests; the blocking "Validate config before run" step still
  checks the show's own config.
- **G** `curriculum.yml` is gone. Its queue and curriculum assertions are on
  the live-data list (Data checks, twice a day); its restock code tests run
  in Run Tests; the 45 `--deselect` lines are gone.
- **I** The schedules of `mit-live-executor`, `mit-shadow-executor` and
  `snaptrade-mirror` are commented out until SnapTrade Phase 0; dispatch
  still works.
- **J** `deploy-workers.yml` deploys a Worker on a push to main that changes
  it, after its type check and tests, once `CLOUDFLARE_API_TOKEN` and
  `CLOUDFLARE_ACCOUNT_ID` are repository secrets (until then it warns and
  deploys nothing). wrangler is 4.169.1 in all three Workers. The
  `compatibility_date` bump was NOT made: the Workers' tests run in Node,
  not workerd, so they cannot vouch for it; it needs a deploy someone
  watches.
- **Removals**: in their own pull request. Kept after a second look:
  `probe-tts-tags.yml` (CLAUDE.md's story-tags rule waits on it),
  `probe-x-search.yml` (CLAUDE.md: read before changing an x_search
  request) and `verify-youtube-analytics.yml` (a live guard).
- **A** GitHub refused a ruleset write from this session; the operator
  creates it by hand (the required checks are now `test` and `playwright`;
  `curriculum` no longer exists). **B** and **H** remain open.
