# Logan Yonavjak's room (Nov 30 2026), reviewed Dec 1

Run `20be5488`, interview `5c14e8c1`, 44 minutes, graded 4 overall
(listening 4, questions 6, pacing 3, turn-taking 5, warmth 4). The grade
holds up against the tape: "Strong research threads and concrete follow-ups
kept the guest talking at length, but mechanical summaries before most
questions, repeated phrases, and a broken close turned the hour into a
checklist rather than a live exchange."

## What worked

- The opening (PR #1738): the first question at about 57 s.
- Reply timing: trace "26 replies; transcript 620 ms, request 833 ms, first
  words 516 ms"; audio turn-gap median 3.72 s (4.0-4.6 s in earlier rooms).
- Self-answers 0, overlap 0, guest words per answer 68, the plan reached 7/7.

## What failed, and why

1. **She repeated herself.** "Durham makes sense. Durham makes sense.",
   "Dropping the word score. Dropping the word score", "Eric Reis, it is" three
   times. The guest's own feedback: "It would repeat itself a few times." A
   transcript measure (`audio_metrics.restart_rate`) reads 0-0.07 for every
   room Oct 20-Nov 20, then 0.2 (Tahir, Nov 23) and 0.143 (Logan).
   Cause: the server starts a reply on its own after every guest turn
   (`server_turns 27`), and the room cancels it and asks again
   (`rerouted 27`). The cancelled reply has already put words into her
   conversation; the re-asked reply begins by saying them again.
2. **The close broke.** At closing question 8 of 8 she said "thank you Logan
   for the hour ... I'll be here when you're ready". `MIRA_HOLD_RE` read that
   as a hold with the guest in the room; the last question was never asked;
   he asked "so are we ending the interview?" and left.
   `closing_round_complete` false, `round_rehanded` 6.
3. Label/summary openings remain the grader's main complaint (label rate
   0.417). The Nov 24 plan's producer-text-model item stays deferred: it adds
   a model call to every turn's latency.
4. Smaller: "Gap in one line." spoken at a shape turn; a sourced brief fact
   presented as if he had said it; a research note misapplied; one talk-over
   after a plan move handed at an unfinished clause.

## What changed (draft PR, not deployed)

- **Keep the server's reply when the room has nothing to add**
  (`adoptServerTurn`). Kept only when the guest's words look finished, no
  shape, plan move, steer, research note, repeat request, hold or closing
  state is owed, and she is silent. Anything else still cancels it. **OFF by
  default since Dec 1** (see "Rehearsals" below); a room opts in with
  `grok_session_log.adopt_server_turns: true`.
- **Cut a cancelled reply from her context** (`cutCancelledItem`, xAI's
  documented `conversation.item.truncate`, `audio_end_ms: 0`), once per
  item. Off per room: `grok_session_log.cut_cancelled_items: false`.
- **Her wait line in the closing round is not a hold** when the guest has
  spoken since; the ordinary hold is unchanged.
- **Instrument**: `restart_rate` / `restart_turns` in the audio metrics and
  the rehearsal's "Read beside the verdict" table.
- **Harness**: `rehearsal --case leaves_early|passes|short_answers` and the
  workflow's `case` input, in both arms.

Studio-panel steers cannot be driven by the fixture guest; they are covered
in the room simulator only (the steer suites still pass). A person test room
(`invite_email`) is the way to check them live.

Rehearsal results are recorded on the PR.

## Rehearsals (Dec 1)

| Run | Fixture / case | Build | Verdict | Restarts (current → proposed) | Notes |
|---|---|---|---|---|---|
| 46671140524 | adrian, both arms | #1796 | PASS | 0.3 → 0.0 | self-answers 2 → 0; guest words 36 → 71; closing 8/8; 3 kept, 10 cut |
| 46679422883 | vincent, both arms | #1796 | FAIL | 0.4 → 0.0 | one self-answer at 03:36, a reply kept 1.0 s after her last word; one-liner rate 0.7 vs 0.3 |
| 46687799578 | adrian, leaves_early | main | room ran: no (by design) | 0.1 | guest left ~6.8 min; room closed in 45 s; no self-answer |
| 46688823429 | vincent, both arms | #1808 (floor check) | FAIL | 0.2 → 0.0 | self-answers 2 → 1, the proposed one in the closing thanks; guest words 17 vs 16.5 |
| 46690563504 | adrian, passes | main + #1808 | FAIL | 0.0 | one self-answer at 02:05, two seconds after a kept reply |
| 46699207466 | vincent, short_answers | main + #1808 | FAIL | 0.0 | three self-answers (08:55, 08:59, 11:02) among ~35 kept replies; one-liner rate 0.8 |
| 46705563848 | adrian, both arms | #1810 (adoption off) | FAIL | 0.2 → 0.0 | one self-answer at 01:11, right after a cut and re-request; guest words 34.5 → 45.5 |
| 46708804285 | vincent, both arms | #1810 | FAIL | 0.3 → 0.0 | one self-answer at 13:08, in the goodbye after the closing thanks; one-liner 0.3 → 0.7 |
| 46726307694 | vincent, both arms | #1810 | FAIL | 0.2 → 0.0 | no self-answer; one talk-over at 10:20; one closing question re-handed; one-liner 0.5 → 0.7 |

The cut removed restarts in every room. A kept reply sat next to the one
self-answer in two rooms, and the one-liner rate rose with it. So adoption
ships OFF and the cut stays on: the build for a booked room is the cut, the
closing-round fix and the instrument, rehearsed again on both fixtures
before deploy.

After #1810 the build fails the gate on a different single event in each
room (a self-answer after a cut, one in the goodbye, one talk-over), while
restarts stay at 0.0 and guest words rise. Vincent's one-liner rate is
higher with the cut in all three rooms (0.7 against 0.3-0.5): the one
consistent cost, and the thing to listen for before deploy.
