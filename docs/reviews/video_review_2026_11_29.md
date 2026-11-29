# Video review: what earns the click, what earns the view, and what to build next (2026-11-29)

Operator ask: a deep review of the YouTube, X and video generation pipeline and
of the viewership and engagement analytics, ending in how to make the videos
more compelling and more beautiful on YouTube, X and Apple Podcasts, and how to
make generation more efficient or move it to better tools. Follows
[`youtube_growth_review_2026_11_24.md`](youtube_growth_review_2026_11_24.md)
(the latest YouTube review, whose decisions Patrick parked until the Dec 15
long-form A/B readout) and [`youtube_review_2026_11_14.md`](youtube_review_2026_11_14.md).

Read from `api/youtube_reach.json` (first full read: Reporting API enabled
since the Nov 24 review, `last_report_day` 2026-11-26), `api/youtube_stats.json`
(Nov 28 22:43 UTC), `api/youtube_early_reach.json`, `api/youtube_growth.json`,
the per-episode `metrics_ep*.json`, the committed code, and the live channel,
four thumbnails and five videos opened in a browser on Nov 29. Frames and
mock-ups are in the project files under `video-review-2026-11-29/`.

## 1. Where the views are (last 28 days)

| Channel / kind | Uploads | Views | Net subs |
|---|---|---|---|
| RU Shorts | 213 | 55,049 | 40 |
| EN long-forms | 296 | 15,990 | 25 |
| EN Shorts | 226 | 5,612 | 5 |
| FR Shorts | 131 | 4,245 | 8 |
| FR long-forms | 65 | 2,322 | 3 |
| EN RSS copies | 166 | 1,983 | 4 |
| RU long-forms | 34 | 1,868 | 6 |

The Russian Shorts are now the network's largest video product: 60% of all
YouTube views and the most subscribers, from a render that opens on library
pictures. RU weekly views went 8,876 → 13,677 → 16,655 → 21,114 over the last
four weeks; EN went 6,803 → 8,165 → 7,146 → 6,634 and gained 5 subscribers
in the week to Nov 28, its lowest since September.

## 2. The click: first read of impressions and CTR

YouTube is showing the English long-forms: 166,178 impressions in their
first week across 215 videos, 773 a video. Almost nobody clicks:

- **EN long-form week-one CTR is 1.3% pooled, 0.91% median per video.**
  Tesla 2.01%, SpaceX 1.94%, AI Chips 1.36%, Planetterrian 1.27%,
  Omni View 1.08%, FF 1.0%, Models & Agents 0.86%, Beginners 0.86%,
  First Principles 0.8%, MAG 7 0.69%, UC 0.63%, Modern Investing 0.54%.
  YouTube's own guidance puts half of all channels between 2 and 10%.
- **The RSS copies take 21% of the channel's impressions** (44,633 of
  210,811) at 0.45% CTR. They are the operator's Studio item since Nov 16;
  this is the first number that says what they cost.
- **Titles that name something people already know get about twice the
  clicks** (observational, not randomised): a title carrying a known name
  (Tesla, SpaceX, Starship, Nvidia, OpenAI, TSMC, Apple and similar) 1.75%
  pooled against 0.88% without; outside Tesla and SpaceX still 1.36% vs
  0.90%. On SpaceX the punch text with the subject in it read 3.79% vs 1.40%.
  The best week-one CTRs are all a named thing doing a concrete thing:
  "SPCX Jumps Overnight as Musk Revives TSMC Terafab Talks" 6.1%, "TSMC
  Halts Chinese Foundry Orders at 16nm" 5.4%, "Tesla Adds Trick or Treat
  Mode" 5.0%. The zeros are abstractions: "TFSA Holders Recheck
  Discretionary After 56% Skip Holidays", "ONE SHARED POOL", "NO NEW FLAWS".
- **The punch text is a number without its subject.** 203 of 287 punch
  texts carry a digit ("456 LAUNCHES/YEAR", "GUIDE CUT 89%", "DEATHS 7.2
  TO 8.6%"); pooled CTR 1.05% against 1.89% for the 84 without. Confounded
  by show, but it points the same way as the title result.

### What the thumbnail looks like

The four thumbnails opened on Nov 29 (project files) share one template:
DejaVu Sans Bold white capitals centred over the lower half, a 10-pixel
show name in the corner and "Ep N — date" in the footer. Three defects show:

1. **A hard horizontal line across every thumbnail at 42% of the height**
   (`_draw_bottom_scrim` started its shade at full strength on one row);
   visible through the sky on SpaceX Ep177 and the wafer on AI Chips Ep69.
   **Fixed in this pass** (`thumbnail_seam_fix.jpg`).
2. **The picture is not always the story.** Tesla Ep679 "Tesla Starts
   Optimus Gen 3 Production" shows a boardroom with car brochures and no
   robot; the thumbnail is the first long-form scene, chosen for the first
   chapter, not for the headline.
3. **No show identity and none of the brand.** The brand guidelines give
   every show an accent colour and set statements in Poppins / DM Sans; the
   video code uses neither (DejaVu Sans everywhere, white only). A viewer
   scrolling home cannot tell a Tesla thumbnail from a peat-bog one.

## 3. The view: Shorts motion is a HIT

`hook-short-motion-ab-2026-10-18` (overdue since Nov 15) reads clearly. EN
hook Shorts Oct 18 - Nov 25, motion clip on even dates, stills on odd:

| | Motion open | Control | Ratio |
|---|---|---|---|
| All three shows, median views day 3 | 23 (n=52) | 11 (n=53) | 2.1 |
| Tesla | 41 | 16.5 | 2.5 |
| SpaceX | 29.5 | 17.5 | 1.7 |
| Fascinating Frontiers | 9 | 7 | 1.3 |
| Day 7, all | 28 | 12.5 | 2.2 |

The rule was ≥ 1.2. Average view percentage is no better (56 vs 60) and
day-7 subscribers are 0 vs 2: the clip wins the swipe, not the watch. It
costs about $0.28 a Short (4 s of `grok-imagine-video` 1.0 at 720p,
text-to-video, not of the episode's own scene).

## 4. Long-forms

Retention was read in the Nov 24 review (0.85 at 10 s, 0.47 at 30 s) and the
map-cut A/B shipped then; its first arms reach age 7 on Dec 2 and the verdict
needs 20 curves an arm (readout Dec 15). Nothing in this pass changes the
opening. What the frames show: a slideshow of 12-17 stills at about one every
12 s with a slow zoom, the show and URL pills on every frame, three fact
cards. The stills are usually handsome (Starship at sunset, a wafer in a
robot hand); one in four is generic or muddy (the Models & Agents OCR episode
opens on a dark double-exposed server).

## 5. X and Apple Podcasts

- **X is unmeasured.** The clip without YouTube asks shipped Nov 8
  (`x-clip-without-youtube-asks-2026-11-08`, readout Nov 22) and there is
  still no read of post metrics; the Nov 14 plan was to add one after a
  clean week of no locks. It has been two weeks. Without it nothing about
  the X clip can be judged.
- **Apple video is unmeasured.** Five shows publish a video feed (Tesla,
  SpaceX, FF, Models & Agents, Beginners) from the same MP4; the feeds carry
  no OP3 prefix by design and nothing reads Apple Podcasts Connect's video
  numbers. Whatever improves the YouTube long-form improves Apple's copy.

## 6. Efficiency and tools

Per episode, median of the last 14 runs: the long-form renders in 1.6-2.2x
the audio's length (SpaceX 837 s for 495 s of audio; Modern Investing 1,234 s
for 616 s), the whole video job takes 19-32 minutes, images cost $0.10-0.30
(6-13 Grok images at $0.02, the cheapest model), the motion clip $0.28 on
three shows. The network's whole visual spend is about $3.50 a day. Runner
time is free (the repo is public, `actions-minutes-billing`). **Spend is not
the constraint; the look is.** Moving the render to a faster engine would
save minutes nobody pays for; moving 30 cents more per episode into the
picture is where the return is.

Video models on Nov 27 (dev.to and revid.ai price indexes; xAI's page):

| Model | 720p $/s | 1080p $/s | Notes |
|---|---|---|---|
| grok-imagine-video (1.0, in use) | 0.07 | — | text-to-video, 720p max |
| grok-imagine-video-1.5 | 0.14 | 0.25 | image-to-video, first/last frame pinning, up to 15 s |
| grok-imagine-video-1.5-lite | 0.03 | 0.14 (upscaled) | cheapest on the market |
| Veo 3.1 Fast | 0.10 | 0.12 | 4-8 s; another vendor and key |
| Kling 3.0 | 0.08-0.13 | 0.11 | |
| Seedance 2.5 | 0.23 | 0.57 | top quality, most expensive |

Sora 2's API was shut down Sep 24 2026. Staying on xAI keeps one key, one
billing account and the existing cost gates; **1.5's image-to-video is the
upgrade that matters**, because it can animate the episode's own scene
instead of inventing a second picture. Image side: `grok-imagine-image-quality`
is $0.05 against $0.02; using it for the one thumbnail image costs $0.03 an
episode.

## 7. Built in this pass (draft PR)

| Change | Why | Guard |
|---|---|---|
| Thumbnail shade eases in; no seam | A hard line crossed every long-form thumbnail | `tests/test_thumbnail_scrim_seam_2026_11_29.py` |
| `hook-short-motion-ab-2026-10-18` scored HIT | Section 3 | `docs/experiments.yaml` |
| `youtube-reach-instrument-2026-11-14` scored HIT | 215 EN longs with week-one CTR (target 30) | `docs/experiments.yaml` |

## 8. Ranked proposals for the operator

1. **Give the RU and FR hook Shorts the motion open, at no model cost.**
   The EN clip is already paid for; upload it to the gallery under its own
   `intended_use` (never matched by the scene selector) and let the dub hook
   Short of the same episode open on it. RU Shorts are 60% of all views.
   Read with the same alternate-day split on the dubs.
2. **Redesign the long-form thumbnail and test it on CTR.** Subject-first
   two-line text (the named thing in the show's colour, the payoff under it),
   the brand's DM Sans / Inter weights with a stroke instead of DejaVu with a
   shadow, a show-colour edge and chip, no "Ep N — date" footer, text on the
   side of the frame away from the subject. Mock-ups on five real episodes:
   `thumbnails_today_vs_proposed.jpg` and `thumbnails_phone_size.png`.
   Ship as an A/B whose arm is a hash of show and episode (on a daily
   show, episode parity and date parity move together, so neither may be
   reused without confounding the map-cut A/B on odd episodes) and read
   `ctr_week1_pct` at 30 videos an arm. The title bundle's punch prompt
   changes with it: the subject first, a number only after its noun.
3. **Draw the thumbnail picture for the headline.** One extra image per
   episode from the hook (not chapter 1), on `grok-imagine-image-quality`
   ($0.05), used only for the thumbnail. Fixes the Optimus-in-a-boardroom
   class.
4. **Move the motion clip to grok-imagine-video-1.5 image-to-video, from the
   episode's own first scene.** The opener then matches the thumbnail and
   the rest of the Short. 4 s at 720p is $0.56 on 1.5 or $0.12 on 1.5 Lite;
   rehearse both on three episodes and listen/watch before choosing. End the
   alternate-day control and keep a one-day-in-five holdout.
5. **A nightly X read** (impressions, video views, link clicks per post into
   `api/x_posts.json`) now that two weeks have passed without a lock. Uses
   the X API's paid read; the operator's call.
6. **After Dec 15 only:** a 5-8 s motion opening on the long-form (same
   1.5 image-to-video from the first scene), read against the map-cut arms.
   Not before the map-cut verdict, per the Nov 24 decision.

Operator items still open, with today's evidence: remove the RSS copies
(21% of impressions at a third of the CTR); upload the banners
`scripts/build_youtube_banners.py` writes (the live @NerraNetwork banner
still reads "100% AD-FREE" and lists ZH, both retired; Nov 4 item).
