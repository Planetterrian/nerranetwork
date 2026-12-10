# YouTube workflow check, Dec 10 2026

Follows the Dec 9 check (YouTube and X after the Dec 8 merges). Read from the
committed indexes (`digests/*/youtube_videos*.json`), the per-episode metrics,
the render-video and run-show job lists, and `api/youtube_{policy,growth,reach,stats}.json`.

## How it is working

- **Uploads match the policy, every day Dec 3-9, on all three channels.**
  Every EN show uploaded the long-form and Shorts that `api/youtube_policy.json`
  asked for (`shorts_count_requested == shorts_count_uploaded`, no
  `youtube_*_error` on any episode). MIT, MAG 7 and UC are on the dead-Shorts
  weekly probe by design; Planetterrian is Shorts-only (tier C) with a weekly
  probe long. RU and FR dubs ran daily for SpaceX, Tesla and FF.
- **Render jobs are clean.** Dec 9: eleven video jobs, all green, renders 6-25
  minutes, no warnings beyond the usual apt fallback. The one cancelled job
  (SpaceX, Dec 8) was a duplicate; SpaceX Ep186 uploaded.
- **Skipped episodes.** Dec 9 UC, First Principles and Planetterrian skipped
  thin before #1918 and #1920 merged. UC and FPD were rerun by GitHub's late
  fallback crons at 23:44 and 23:55 UTC and got their videos after midnight
  UTC (public on upload). Planetterrian Dec 9 was not recovered, so it has no
  Short that day. No upload was lost to a render failure.
- **Reach and CTR read every night** (status ok on EN, FR, RU; data to Dec 7).
  EN long-form week-one CTR 1.66% pooled over 236 videos; Tesla 2.25, MAG 7
  2.46, MIT 0.55 the lowest. EN Shorts 1.37%.

## What the experiments say so far (not decided here)

- **Release A/B** (`youtube-release-ab-2026-12-01`, readout Dec 15): already
  `upload_ahead`. Hook Shorts that go public on upload read a median 8 views at
  day 3 against 2 for the morning slot (29 and 21 Shorts; per-show ratio 2.6x).
  The long-form half of the criterion is not readable yet (3 slot longs at day 7).
- **Thumbnail v2** (`thumbnail-v2-ab-2026-11-29`, readout Dec 31): week-one CTR
  3.66% (12 videos) against 2.27% for v1 (7). Far from the 30 an arm.
- **Map cut** (readout Dec 15): retention identical at 30 and 60 s (0.48, 0.34);
  subscribers per 1,000 views 0.79 cut vs 3.71 kept. Verdict still null.
- **Channels:** EN 34 net subscribers in four weeks (54 before), views 25,012
  (34,536 before). RU 50 (37), views 61,902 (35,792). FR 13 (12).

## Fixed in this pass

1. **EN four-week views had gone null until Dec 30.** The Nov 29 deletion of
   2,188 RSS copies lowered the channel total by 26,533, so the week to Dec 2
   read negative and was nulled, and every four-week total containing it with
   it. A week whose snapshot difference is negative now reads its views from
   the Analytics `day_series` (the network's view-flow source) when all seven
   days are there, labelled `views_source: analytics`. Clean weeks keep the
   snapshot difference (the two agree within a few percent).
2. **A run that crosses UTC midnight claimed the next day.** FPD Ep186 (files
   dated 20261209) committed after midnight as `first_principles 2026-12-10`,
   which the gate's same-day guard reads as today's episode already out. The
   on-time scheduler dispatch is not affected (its re-check reads file dates),
   but the GitHub fallback cron for FPD would have been dropped today. Both
   commits now carry the date pinned before the pipeline starts.

Guards: `tests/test_youtube_workflow_2026_12_10.py`.
