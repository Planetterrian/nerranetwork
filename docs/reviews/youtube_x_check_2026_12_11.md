# YouTube and X check, Dec 11 2026 (the 48 hours from Dec 9 15:00 UTC)

Follows the Dec 9 check and `youtube_workflow_check_2026_12_10.md`. The Dec 10
and Dec 11 slates are the first on #1918 (X teaser waits for its clip, the
chance-skip retry reads main), #1920 (lower thin-day floors) and #1923 (growth
views after deletions, run date pinned). Read from `digests/*/metrics_ep*.json`,
`digests/*/youtube_videos*.json`, the Actions run lists and x-queue logs,
`api/youtube_{growth,reach,stats,policy}.json`, `api/ga4_stats.json`, and the
three public X profiles.

**What the data can and cannot say yet.** YouTube Analytics in the repo runs to
Dec 7 and the Reporting API (impressions, CTR) to Dec 8, so the videos published
in these 48 hours have no numbers of their own yet: day-3 views read from about
Dec 13, week-one CTR from Dec 17-18. This check is about whether the pipelines
did their job, plus what the longer series now say.

## The pipelines (Dec 10 and Dec 11 slates)

- **Every workflow run green**: run-show 89, render-video 30, x-queue 65,
  multilingual 10, nightly 4. No failure, no cancellation.
- **Every daily show published both days**, including UC, First Principles and
  Planetterrian, which had skipped thin on Dec 9. UC and FPD committed at about
  09:10 UTC on their own slot both days instead of from the late fallback cron.
  First slate on #1920: no thin-day skip in 48 hours.
- **Every upload the policy asked for landed**: 41 EN videos (long-forms on all
  long-tier shows, one hook Short each, MIT and MAG 7 on the dead-Shorts probe,
  Planetterrian Shorts-only), 16 RU and 12 FR. `shorts_count_requested ==
  shorts_count_uploaded` on every episode; no `youtube_*_error`.
- **#1923 worked**: the Dec 10 nightly reads EN four-week views again (23,394,
  prior four weeks 33,617).
- **X: 26 posts, all landed, every teaser with its clip** (#1918). One
  Cloudflare 403 on SpaceX Ep189 at 13:06 UTC Dec 11; the queue retried and it
  posted. UC and Models & Agents for Beginners post nothing by design.
- Small: the motion clip's control days now come one in five (Dec 10 was one,
  network-wide) but the metric still says "alternate-day control". Label only.

## What the longer series say

**YouTube channels (four weeks to Dec 10 vs the four before):**

| Channel | Views | Prior | Net subs | Prior |
|---|---|---|---|---|
| EN | 23,394 | 33,617 | 31 | 53 |
| RU | 62,635 | 36,739 | 51 | 38 |
| FR | 8,469 | 8,822 | 13 | 11 |

EN weekly views keep sliding (7,549, 5,514, 5,442, 4,889 for the last four
weeks). RU is off its Nov 26 peak (21,619) at 11,439 but still twice EN.

**Where the views come from (videos published Nov 20 - Dec 7, as of Dec 10):**

- RU Fascinating Frontiers Shorts: 63 Shorts, 25,015 views, median 251, 18 net
  subs. That one line is most of the network's YouTube reach and the largest
  single source of subscribers. RU SpaceX Shorts median 39, RU Tesla 27.5, so it
  is the subject (space and science wonder), not only the Russian market.
- EN: Tesla long median 87, SpaceX long 38, Tesla and SpaceX Shorts about 33.
  Every other EN show sits at a median of 3 to 18 views a video.

**Experiments (readouts not decided here):**

- **Release A/B** (readout Dec 15): Shorts that go public on upload, median 7.5
  views at day 3 (36 Shorts, 5 subs) against 2 for the morning slot (24 Shorts,
  0 subs). Long-forms now readable at age 7: 29 vs 32 median, no difference.
- **Map cut** (readout Dec 15): views 1,789 cut vs 1,884 kept, retention the
  same at 30 s (0.47 both). The subs-per-1,000 gap (0.76 vs 3.72) is 3
  subscribers against 6: too few to mean anything.
- **Thumbnail v2** (readout Dec 31): week-one CTR 2.50% (20 videos) vs 2.06%
  (10). The gap has narrowed from 3.66 vs 2.27 a day ago. Still thin.
- **Story body**: median 53 views vs 13 at age 7 (9 videos an arm); show mix
  differs between arms. Encouraging, far from readable.
- Long-form motion opening and Shorts identity cut: still off (n = 0).

**Week-one CTR on EN long-forms** (236 videos, 1.73% pooled): Tesla 2.33,
MAG 7 2.58, SpaceX 1.98; Modern Investing 0.59 the lowest of 21 videos,
then UC 0.98 and Beginners 1.04.

**X.** The pipeline works; the audience is not there. @nerranetwork has 6
followers and 1,089 posts; the Dec 11 morning posts show 0 or 1 view, and the
pinned post has 30 views since Oct 11. The older accounts are not much larger:
@teslashortstime has 48 followers and @planetterrian 38. GA4 counts 1 session from
X in 28 days. The nightly X read (`scripts/fetch_x_metrics.py`) is still off
(`X_METRICS_READ`), so there is no per-post series.

## Recommendations, ranked

Supported by the data:

1. **Put every hook Short public on upload** at the Dec 15 release readout.
   Shorts meet the arm size and lead 7.5 to 2; long-forms show no difference
   either way, so the simplest rule is "public on upload" for both.
2. **Grow the RU (and FR) dubbed Shorts with science content** at the Dec 15
   decision you set on Nov 24. Fascinating Frontiers' RU Shorts are the
   network's best performer by an order of magnitude. Planetterrian and
   Longevity are the closest in subject.
3. **Close the map-cut A/B as no effect and keep the map**: equal views, equal
   retention, and a subscriber gap of three people.
4. **Stop adding to X until it is measured.** Either turn on the nightly X read
   for two weeks (bounded at 150 post reads a night) or post only the
   flagship clips. On today's numbers X reaches almost no one.

Hunches (cheap to try, no data yet):

5. **Follow-up days need a new title.** Tesla's Dec 10 and Dec 11 long-forms
   are "Tesla Cybercab Rides Launch in Miami Public Test" and "... With 200
   Cabs"; a subscriber sees what looks like the same video twice. When the lead
   continues yesterday's story, the title should lead with what changed.
6. **Modern Investing's long-form packaging**: 0.59% CTR over 21 videos is a
   third of the network's. Worth a look at its thumbnails and titles before
   any other long-form change.
7. The English channel's views sit on Tesla and SpaceX; the Nov 24 option to
   narrow EN long-forms stays yours, and nothing here changes it.
