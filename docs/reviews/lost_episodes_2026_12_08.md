# Lost and late episodes, Nov 8 - Dec 7 2026

Asked: why Omni View North America (OVNA) did not publish on Dec 5, fix the
cause, then every other way an episode was lost or late in the last 30 days.
Register `lost-episodes-2026-12-08`; guards
`tests/test_lost_episodes_2026_12_08.py`.

## What was read

* All 1,424 "Run Podcast Show" runs created Nov 7 - Dec 8 (Actions API, in
  five date windows because the API stops at 1,000 results): 1,384 success,
  39 cancelled, 1 failure.
* Every `digests/*/.skip_*.json` on main dated Nov 7 or later, and every
  `Auto-generated: <show> <date>` / `Gate-block skip state` commit since
  Nov 6, joined against the scheduler Worker's `SLOTS` (Eastern wall time)
  to get each show's publish lag per day.
* The OVNA Dec 5 run log (job 145638021543).

## Findings

**Nothing else was lost.** Outside the four members-only desks (which skip
on no member demand by design) every scheduled show published every
scheduled day, with a median lag of 6-21 minutes after its slot and no lag
over 37 minutes, except these five skips:

| Show | Date | Reason | Recovered |
|---|---|---|---|
| Offshore North | Nov 16 | script 693 words, floor 950 (twice) | **never published** |
| Offshore North | Nov 23 | script 830 words, floor 950 | 12 h late, GitHub fallback cron |
| Privet, Russkiy! | Nov 23 | script 542 words, floor 550 | 12 h late, GitHub fallback cron |
| Planetterrian | Dec 2 | thin day | covered by an earlier thread |
| OVNA | Dec 5 | spoken-text gate, both attempts | 8.8 h late, GitHub fallback cron |

The 39 cancelled runs are the `finalize` job's concurrency group
(cancelled pending by design) plus three hand dispatches on Dec 1; the one
failure was a branch rehearsal (Nov 25). SpaceX's Nov 10 markers came from
a hand-typed deep-dive id, not the daily. The Offshore North floor was
already lowered to 700 on Nov 19 (it reached main after the Nov 23 run).

**Nobody retried a skip on purpose.** Each recovery above was GitHub's
fallback cron for the same slot arriving 8-12 hours late and happening to
succeed, after the 7 AM edition. On Nov 16 that second run skipped too. The
same cron dropped whole days on Nov 30 and Dec 1, so the recovery was luck.

### OVNA Dec 5: a correct read of a script that repeats itself

Both synthesis attempts produced audio of the right length (7:10 and 7:08
for a 1,285-word, 7,838-character single-chunk script) and an opening that
matched (0.90), yet measured 323 and 230 "foreign" words at 17-18% and
script coverage of 0.67 and 0.72. The "foreign" snippets were the lead
story's own sentences (the Nidal Hasan execution). A server-side defect
does not repeat; this did, so the gate was measuring something other than
the audio.

The gate aligns the transcript with the script with `difflib`, which pairs
the longest matching block first. When a script tells one passage twice and
Whisper slips a word inside the first telling, the transcript's first
telling is paired with the script's SECOND, and everything between the two
tellings reads as unspoken on one side and foreign on the other. The Dec 5
digest showed the conditions: the expansion retry "repeated itself", the
final-script dedup removed only two near-duplicate sentences, and The
Closer Look restated 42% of the lead. Reproduced on OVNA Ep069's real
transcript: an 80-word passage told twice reads as a 556-word foreign run
(gate FAIL) under the old measure and a 9-word run (PASS) under the new.
The run kept no script or transcript, so the exact Dec 5 text cannot be
replayed; a gate block now keeps both for 14 days.

The same false positive is in the committed record twice: MAB Ep075
(Jun 18, 79 words) and FF Ep112 (Jun 25, 112 words). In both the `_tts.txt`
carries the closing twice and the audio speaks it twice.

## Changes

1. **`engine/spoken_text_gate.py`**: a spoken word the in-order alignment
   leaves unmatched still counts as the script's when it sits in a
   four-word phrase of the script that the alignment did not use
   (`ngram_cover`, counted). Coverage reads the same way from the other
   side. Over all 2,625 committed pairs since June: only MAB Ep075 and FF
   Ep112 change verdict; the English maximum run falls from 112 to 28 with
   Ep605's leak still at 61; the lowest coverage is unchanged (Peptides
   Ep008 0.564 still fails); every other failure is unchanged. A passage the
   audio reads twice while the script tells it once still fails: the
   alignment uses one reading and no unused phrase is left for the other.
2. **One automatic retry** (`engine/skip_retry.py`,
   `scripts/followup_dispatch.py retry`, run-show.yml "Retry a chance skip
   once"): a run that skips for a thin script, a spoken-text block, short
   audio, an LLM refusal or a failed feed fetch dispatches one more run of
   the show at once, after its skip marker is on main, so the episode can
   still make the edition. `skips_today` on the marker caps it at one a day
   whoever ran it; a retry, a deep dive, a rehearsal and a test never
   retry; content decisions (member demand, too few articles, repeats, the
   source-integrity gate, an empty queue) are never retried.
3. **A gate block keeps its evidence**: the marker, the TTS script, the
   transcript and the digest upload as a 14-day artifact.

## The nightly on the Worker clock

Patrick deployed the scheduler Worker on Dec 7 at 14:09 UTC. Nightly
Maintenance ran from a `workflow_dispatch` at 16:45 UTC (11:45 Eastern) and
the late GitHub cron at 05:27 UTC Dec 8 skipped itself as designed.

The other two rows added on Dec 7 can never fire: the Worker ticks every
five minutes and Story Catalog was set for 00:23 and Restock for 08:37
Eastern (the GitHub cron minutes). Neither dispatched (Story Catalog's last
run is still the Dec 7 17:13 UTC cron). They move to 00:25 and 08:35, and a
guard fails any Worker time off the `*/5` tick. **This needs one more
`npx wrangler deploy` in `workers/scheduler` after merge.**

## Not changed

* The script duplication itself (expansion retry and Closer Look restating
  the lead) is a content question for the Omni View family, not a delivery
  one; the gate no longer turns it into a lost day.
* The FR/RU/ZH dub tracks still are not compared with their text
  (landmine #25's open item).
