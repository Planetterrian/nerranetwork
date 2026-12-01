# The three EN video misses of Dec 1, read video by video

Dec 1 2026. The readout scorecard (`docs/reviews/readouts_2026_12_01.md`)
scored three EN video misses: the hook Short's day-3 median halved (14 → 7),
the long-form average view percentage read 10.4 against 12, and the 5% hold
read 0.48 against 0.50. A separate check found thumbnail v2 on 15 of 26
episodes. Sources: `api/youtube_early_reach.json`, `api/youtube_stats.json`
(with its Oct 4 and Oct 31 snapshots for the channel day series), every
`digests/*/youtube_videos.json`, and the show-run commit times.

## 1. The hook Short: a drop on every arm from Oct 19, on EN only

| EN hook Shorts, day-3 views | Oct 2-18 | Oct 19-Nov 28 |
|---|---|---|
| All (median) | 18 (n=104) | 7 (n=286) |
| SpaceX, Tesla, FF with the motion clip | 50 (n=48) | 21 (n=55) |
| SpaceX, Tesla, FF without it | — | 11 (n=53) |
| The other EN shows (no clip ever) | 11 (n=55) | 5 (n=178) |
| Shorts a day from the other shows | 3.2 | 4.8 |

Three things moved the median, in this order:

1. **Every arm fell by about 55% on Oct 19, on EN only.** RU hook Shorts rose
   from 50 to 77 over the same weeks, and FR fell from 30 to 17. That day is
   when the EN hook Short and long-form began to upload private and wait for
   the show's slot (7:00-9:45 ET, every 15 minutes). Before that, they went
   public on upload, at about 5:30-6:00 ET for the flagships. RU and FR still
   go public on upload. The other Oct 17-25 changes landed in the same
   fortnight: the video job (Oct 18), the map sentence in the audio (Oct 20),
   the long-form in the Short's slot and the pill (Oct 25). The day-by-day
   series is flat at 7-18 until Oct 18 and 3-12 from Oct 19, before the pill
   and before the map reached most episodes. Eleven EN Shorts went public on
   upload after Oct 19, because their runs were late or re-run. They read a
   median **1.5x** their own show's scheduled Shorts (Tesla Ep643 146, FPD
   Ep139 22, UC Ep169 21, SpaceX Ep157 86 and Ep163 263). Four of eleven
   read below their show's median. That is suggestive, not proof, so it
   ships as an A/B (§4b).
2. **The motion clip went to alternate days on Oct 18.** On the same show,
   since then, a hook Short that opens on the clip earns 2.2x the day-3 views
   of one that opens on a still: SpaceX 38.5 vs 17.5, Tesla 41 vs 16.5, and
   FF 12 vs 7 (1.7x). Before Oct 18, every flagship Short had it.
3. **More Shorts came from shows that never had the clip:** 3.2 a day
   before, 4.8 after, at a median of 5 views.

Retention did not fall. EN Short AVP (lifetime, by publish week) was 52% in
late September and 57-62% through November, with AVD 18-21 s. YouTube shows
the Shorts to fewer people. They do not hold viewers worse.

**On the pill** (not changed here): it shipped on Oct 25, into the week after
the slot change and the clip's move to alternate days. EN subscribers per
1,000 Short views fell from 1.22 to 0.29 over the same weeks that per-Short
reach halved. The pill's effect cannot be separated from those two changes.
An alternate-episode A/B on EN, as the readout proposes, is the only clean
read.

## 2. Long-form AVP and the 5% hold: the show mix changed, the videos did not get worse

Lifetime AVP per show, EN long-forms with 5 or more views:

| Show | Sep 20-Oct 11 | Oct 12-31 | Nov 1-24 | Length |
|---|---|---|---|---|
| SpaceX | 15.6% (21) | 14.9% (20) | 15.3% (24) | 9.3 min |
| Tesla | 13.3% (20) | 11.3% (20) | 15.5% (24) | 8.6 min |
| Omni View | 10.5% (16) | 6.4% (18) | 12.1% (21) | 11.6 min |
| FF | 12.2% (21) | 8.3% (17) | 10.6% (21) | 7.9 min |
| M&A | 9.1% (22) | 9.6% (18) | 9.8% (24) | 9.8 min |
| MAB | 11.7% (22) | 7.8% (20) | 8.7% (22) | 7.0 min |
| MIT | 6.5% (22) | 7.1% (17) | 5.7% (22) | 12.8 min |
| AI Chips | — | — | 7.4% (20) | 13.1 min |
| FPD | 24% (3) | 17.7% (1) | 5.5% (16) | 9.7 min |
| UC | 5.0% (2) | 19.1% (3) | 9.3% (17) | 7.4 min |
| MAG 7 | — | — | 11.8% (19) | 10.3 min |
| All EN | 11.9% (152) | 10.5% (139) | 10.6% (239) | |

In November, AI Chips, MAG 7, FPD and UC added about 70 longs at 5-12%. The
network median stayed near 10.5 while SpaceX, Tesla and Omni View rose. Read
each show against its own prior 28 days at age 7 (the new
`long_avp_age7_same_show_pts_en`), and **the median show is up 2.0 points**:
Omni View +8.3, AI Chips +6.0, MAB +4.5, FPD +3.0, Tesla +2.1, SpaceX +2.0,
UC −5.3, MIT −0.8. The 5% hold, read the same way, is **up 0.037**
(`long_hold5_age7_same_show_pts_en`). Under the network target, the shows
dragging are MIT (0.3), FPD (0.4), M&A, AI Chips and Omni View (0.42). The
flagships sit at 0.49-0.57.

**The opening 30 seconds, worst against best** (median of 177 EN retention
curves, the share of viewers still there):

| Show | at 10 s | at 30 s | at 60 s | at 2 min |
|---|---|---|---|---|
| Omni View | 0.90 | 0.57 | 0.38 | 0.29 |
| FF | 0.83 | 0.53 | 0.33 | 0.21 |
| SpaceX | 0.84 | 0.50 | 0.30 | 0.21 |
| Tesla | 0.84 | 0.50 | 0.33 | 0.20 |
| M&A | 0.95 | 0.42 | 0.25 | 0.13 |
| MAB | 0.77 | 0.35 | 0.21 | 0.08 |
| UC | 0.69 | 0.30 | 0.20 | 0.13 |

Every show loses about half its audience by 30 s. The gap between the best
and worst is made between 10 s and 30 s, after the hook and the identity line:

- **Omni View Ep253** (best). The hook is a number with its consequence
  ("ninety-three percent renewable … changing who can meet rising demand").
  The map is one line, and the lead's next sentence adds a new fact (gas
  plants, batteries).
- **M&A Ep251.** The hook is a decision ("Anthropic delayed its next model …
  shifted one hundred staff to safety"). The lead then turns to four
  lattice-cryptography papers. The second and third sentences after the map
  are about post-quantum math, not the delay the hook promised.
- **UC Ep189.** The hook is a finding ("seventy-seven percent rise in high
  forest"). The next 25 seconds are two authors' names, a department founded
  in 1925 and a 1970s theory, before the story returns to the forest.
- **FF Ep269.** After the map, the lead says three times that Voyager's
  light takes a day to reach Earth, and names its outlet three times, in its
  first eight sentences. That is the expansion pass padding the first story
  (docs/reviews/show_content_for_video_2026_11_29.md, finding C).

None of these is a video fault. Each is the script's first story not
following its own hook. They are listed here for the show reviews, not
changed in this pass.

## 3. Thumbnail v2 on 15 of 26: the A/B working as built

Every EN long-form since Nov 30 carries the arm its hash assigns
(`engine.thumbnail_v2.arm_for`): 13 v2 and 9 v1 of 22 on Nov 30-Dec 1, with
no v2-arm episode recorded as v1, so no render failed. Half the episodes are
the control by design (thumbnail-v2-ab-2026-11-29). Nothing to fix.

## 4. What this pass builds

**a. The motion clip on every EN hook-Short show** (shipped on). AI Chips,
FPD, MAG 7, M&A, MAB, MIT, Omni View, Planetterrian and UC get
`hook_short_motion: true` on `grok-imagine-video-1.5-lite`. The clip
animates the Short's own first scene, at $0.13 a clip and about $1.20 a day.
The 1-in-5 holdout in `_defaults.yaml` keeps a same-show control on each.
Register `hook-short-motion-all-en-2026-12-01`, readout Dec 15. Rehearsal
(Dec 1, `scripts/rehearse_video_builds.py --clips-only`): the clip landed
first time on all six shows tried (M&A Ep251, Omni View Ep247, AI Chips
Ep71, UC Ep190, FPD Ep178, Planetterrian Ep260), $0.13 each, 4.0 s, and
each one moves the Short's own first picture (a push-in on the server racks,
the beetles crawling on the branch, the night city's windows) without
inventing a new scene.

**b. The release A/B** (shipped off). `youtube.youtube_release_mode`: `slot`
(today), `upload` (before Oct 17) or `ab`, a hash of show and episode with
its own salt. On the upload arm, the hook Short and the long-form go public
on upload together. X, the newsletter and Nerra Daily keep their slots. The
arm rides on the index to `api/youtube_growth.json` `release_ab`, which reads
each show against itself. The Oct 17 schedule was operator-directed, so
switching it on is Patrick's call. Register `youtube-release-ab-2026-12-01`.

**c. Same-show reads on the dashboard.** `long_avp_age7_same_show_pts_en`,
`long_hold5_age7_same_show_pts_en` and `short_reach_d3_same_show_ratio_en`
read each show against its own prior 28 days and take the median of the
shows. A show that starts or stops publishing never moves them. The network
medians stay; these sit beside them so a mix change is not scored as a
content change again. Today: +2.0, +0.037 and 1.12.

Guards: `tests/test_video_misses_2026_12_01.py`,
`tests/test_hook_short_motion.py`.
