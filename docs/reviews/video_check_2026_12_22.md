# Video check, Dec 21-22 2026

Thread "Improve video generation and posting" (Patrick, Dec 22). Follows
`youtube_readout_2026_12_15.md` and `youtube_x_check_2026_12_11.md`.

## The last 24 hours

- All 12 render-video jobs for the Dec 22 slate and the three sweeps were
  green. Every upload the policy asked for landed: one hook Short per EN show,
  EN long-forms everywhere except MIT and Beginners (the operator hold to
  Jan 13, `en-long-narrowing-2026-12-15`), RU/FR dubs on FF, SpaceX, Tesla and
  Planetterrian. No `youtube_*_error`, no degraded slideshow, every hook-motion
  clip generated ($0.13 each).
- Every X post went out with a clip (`x_post_media: clip`). Nothing measures
  them: `api/x_posts.json` does not exist while `X_METRICS_READ` is off.
- The site links each episode's videos (today's Planetterrian Short is on the
  front page reel, its long-form on the blog post).
- Omni View's long-form took 2,234 s to render against a 1,949 s budget
  estimate, with 4,138 s of the run budget still free. Not a risk yet.

## What the numbers say (data to about Dec 19)

Four consecutive weeks to Dec 21 (corrected, see below):

| channel | views | net subscribers |
|---|---|---|
| EN | 21,138 | 36 |
| RU | 47,737 | 41 |
| FR | 9,245 | 10 |

RU carries more than twice EN's views. EN weekly views fell from about 9,000 in
October to 4,000-6,000 in December.

- EN hook Shorts outside the flagships sit at a median of 0-5 views at day 3.
- The Planetterrian dubs (live Dec 11) already have a breakout: the RU hook
  Short of Dec 14 reached 1,008 views and the FR one of Dec 16 334.
- Story body A/B (n 63/56): no difference (readout Jan 5).
- Pill A/B: 3.19 vs 1.61 subscribers per 1,000 views, on 5 subscribers in all.
  No verdict yet (readout Dec 29).

## Fixed in this pass

1. **Videos nobody watched were missing from every day-3 read.** The Analytics
   report returns a row only for a video with activity, so a Short with zero
   views never reached `api/youtube_stats.json` and `track_early_reach.py` never
   recorded it at age 3. Day-3 medians were taken over the videos that got
   views. Seven of eight Planetterrian RU hook Shorts were missing at day 3,
   so the dubs' same-episode read (readout Jan 8) had n = 1.
   `fetch_youtube_analytics.quiet_video_zeros` now writes a measured zero
   (`no_activity: true`) for a video in a successful batch, at least 3 days
   old, published inside the window, on a day the report covers for that
   channel (`covered_zeros`). A failed batch fills nothing.
2. **"Four weeks" was four rows.** The nightly skipped the EN snapshots of
   Nov 9, 16, 23 and 30, and `growth_summary` summed Dec 21, Dec 14, Nov 2 and
   Oct 26 as `views_4w` (27,793; the true four weeks are 21,138). Blocks now
   count only when their weeks end seven days apart, and a week missing a
   snapshot is filled from the Analytics day series (`views_source:
   analytics`).
3. **Hook-Short motion on the nine smaller shows read MISS** (register
   `hook-short-motion-all-en-2026-12-01`, 0.5 against 1.5, six days overdue).
   Per its criteria the clip is off where the holdout matched it: AI Chips,
   MAG 7, M&A, Omni View, UC, and MIT (no Shorts under the policy). Kept on FPD
   and MAB, on Planetterrian because its clip also opens the RU/FR dub Shorts,
   and on the flagships.
4. **Two A/Bs that never started.** The long-form motion opening waited on the
   map-cut verdict, which came on Dec 15, and the Short identity cut shipped
   off with a Dec 22 readout and no Shorts to read. Both are `ab` in
   `shows/_defaults.yaml` now, readouts Jan 12. Both were rehearsed on Dec 1.
   The motion clip is planned only when the long-form goes to YouTube (a held
   show's video-podcast render no longer buys one).

Guards: `tests/test_video_check_2026_12_22.py`.

## Proposals (not built)

- **Turn on the X read** (`X_METRICS_READ=1`, register `x-post-read-2026-12-01`,
  readout Dec 29). Every clip post goes out unmeasured; without it no X
  change can be judged.
- **More science dubs** if the Jan 8 Planetterrian readout confirms the Dec 14
  breakout (Longevity stays held for its medical-content review).
