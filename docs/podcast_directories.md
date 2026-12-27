# Podcast Directory Submission Guide

This document covers how to submit each show in the Tesla Shorts Time podcast
network to the major podcast directories.

## Prerequisites

Before submitting, ensure:
- RSS feed is valid (use [Cast Feed Validator](https://castfeedvalidator.com/))
- At least 3 episodes published
- Podcast artwork meets requirements (3000x3000 px recommended, min 1400x1400)
- Show description is filled in

## RSS Feed URLs

English shows:

| Show | RSS Feed URL |
|------|-------------|
| Tesla Shorts Time | `https://nerranetwork.com/podcast.rss` |
| SpaceX Daily | `https://nerranetwork.com/spacex_podcast.rss` |
| Fascinating Frontiers | `https://nerranetwork.com/fascinating_frontiers_podcast.rss` |
| Modern Investing | `https://nerranetwork.com/modern_investing_podcast.rss` |
| Omni View | `https://nerranetwork.com/omni_view_podcast.rss` |
| Planetterrian Daily | `https://nerranetwork.com/planetterrian_podcast.rss` |
| Environmental Intelligence | `https://nerranetwork.com/env_intel_podcast.rss` |
| Models & Agents | `https://nerranetwork.com/models_agents_podcast.rss` |
| Models & Agents for Beginners | `https://nerranetwork.com/models_agents_beginners_podcast.rss` |
| First Principles | `https://nerranetwork.com/first_principles_podcast.rss` |
| Unintended Consequences | `https://nerranetwork.com/unintended_consequences_podcast.rss` |
| The DP Pod | `https://nerranetwork.com/dp_pod_podcast.rss` |
| Age of AI | `https://nerranetwork.com/age_of_ai_podcast.rss` |
| Nerra Voices | `https://nerranetwork.com/nerra_voices_podcast.rss` |

Russian-native shows (@NerraRU):

| Show | RSS Feed URL |
|------|-------------|
| Финансы Просто | `https://nerranetwork.com/finansy_prosto_podcast.rss` |
| Привет, Русский! | `https://nerranetwork.com/privet_russian_podcast.rss` |

September 2026 launch cohort (Apple, Spotify and Amazon submitted 2026-10-03; Podcast Index still to do — see the tracker note):

| Show | RSS Feed URL |
|------|-------------|
| AI Chips & Data Centres Daily | `https://nerranetwork.com/ai_chips_podcast.rss` |
| MAG 7 Daily | `https://nerranetwork.com/mag7_podcast.rss` |
| Peptides Weekly | `https://nerranetwork.com/peptides_podcast.rss` |
| Longevity Weekly | `https://nerranetwork.com/longevity_podcast.rss` |
| Vancouver Daily News | `https://nerranetwork.com/vancouver_podcast.rss` |
| Collingwood Weekly | `https://nerranetwork.com/collingwood_podcast.rss` |
| Prediction Markets Daily | `https://nerranetwork.com/prediction_markets_podcast.rss` |
| Omni View Top World News | `https://nerranetwork.com/omni_view_world_podcast.rss` |
| Omni View North America | `https://nerranetwork.com/omni_view_north_america_podcast.rss` |
| Omni View Europe | `https://nerranetwork.com/omni_view_europe_podcast.rss` |
| Omni View Asia Pacific | `https://nerranetwork.com/omni_view_asia_pacific_podcast.rss` |
| Omni View Africa & Middle East | `https://nerranetwork.com/omni_view_africa_mideast_podcast.rss` |
| Omni View Central & South America | `https://nerranetwork.com/omni_view_latam_podcast.rss` |

Language dub feeds (second-pass submissions — same artwork family,
localized names; see `assets/youtube/fr_podcasts/`, `ru_podcasts/`):

| Show | FR feed | RU feed |
|------|---------|---------|
| Tesla | `podcast.fr.rss` | `podcast.ru.rss` |
| SpaceX | `spacex_podcast.fr.rss` | `spacex_podcast.ru.rss` |
| Fascinating Frontiers | `fascinating_frontiers_podcast.fr.rss` | `fascinating_frontiers_podcast.ru.rss` |
| Modern Investing | `modern_investing_podcast.fr.rss` | `modern_investing_podcast.ru.rss` |
| Models & Agents | `models_agents_podcast.fr.rss` | — |
| First Principles Daily | `first_principles_podcast.fr.rss` | — |
| Environmental Intelligence | `env_intel_podcast.fr.rss` | — |

(All relative to `https://nerranetwork.com/`. `es`/`zh` variants exist
for most shows but are not yet in the submission plan; the ZH tracks were
switched off 2026-10-09.)

**Oct 9 2026 — the three French-only feeds above go to Podcast Index
FIRST (review item 12).** Models & Agents, First Principles and
Environmental Intelligence each pay ~$3.70/month for a French track that
OP3 has never seen: OP3 resolves a feed through Podcast Index, and these
three were never submitted, so each reads `resolved: false` on the
language card and a feed with no listeners looks exactly like one that
was never measured. Submit each at podcastindex.org/add (public form,
hCaptcha, about a minute each), wait two complete weeks of OP3 data, and
only then decide whether a track with zero downloads is switched off
(`multilingual.languages` in the show YAML). Deciding on an unmeasured
feed is the silent-number class.

## Directory Submission Steps

### Apple Podcasts

1. Go to [Podcasts Connect](https://podcastsconnect.apple.com/)
2. Sign in with Apple ID
3. Click "+" to add a new show
4. Paste the RSS feed URL
5. Apple validates the feed — fix any issues
6. Submit for review (typically 24-48 hours)
7. Once approved, the show appears in Apple Podcasts and gets an Apple Podcasts URL

### Spotify

1. Go to [Spotify for Podcasters](https://podcasters.spotify.com/)
2. Sign in or create account
3. Click "Get Started" → "I have a podcast"
4. Paste the RSS feed URL
5. Verify ownership (usually via the email in the RSS feed)
6. Submit — usually live within a few hours

### Google Podcasts / YouTube Music

Google Podcasts was deprecated in April 2024. Podcasts are now on YouTube Music.

1. Go to [YouTube Studio](https://studio.youtube.com/)
2. Navigate to Settings → Channel → Advanced → Podcast RSS feed
3. Paste the RSS feed URL
4. Verify and sync

### Amazon Music / Audible

1. Go to [Amazon Music for Podcasters](https://podcasters.amazon.com/)
2. Sign in with Amazon account
3. Click "Add Your Podcast"
4. Paste the RSS feed URL
5. Verify email ownership
6. Submit — typically live within 24-48 hours

### Podcast Index

1. Go to [Podcast Index](https://podcastindex.org/add)
2. Paste the RSS feed URL
3. Submit — indexed quickly
4. This also enables discoverability in apps that use the Podcast Index API
   (Fountain, Podfriend, CurioCaster, etc.)

### iHeartRadio

1. Go to [iHeartRadio Podcast Submission](https://www.iheart.com/content/submit-your-podcast/)
2. Fill in podcast details + RSS feed URL
3. Submit — review may take 1-2 weeks

### Samsung Podcasts

1. Distributed via Spotify — no separate submission needed
2. If already on Spotify, shows should appear automatically

### Overcast (Manual Add)

Overcast doesn't have a submission portal — listeners can manually add via
RSS URL. Being in Apple Podcasts is sufficient for Overcast discoverability.

### Pocket Casts

1. Go to [Pocket Casts Submit](https://pocketcasts.com/submit)
2. Paste the RSS feed URL
3. Submit — usually indexed within 24-48 hours

## Artwork Requirements

| Platform | Min Size | Max Size | Format | Ratio |
|----------|----------|----------|--------|-------|
| Apple Podcasts | 1400x1400 | 3000x3000 | JPEG or PNG | 1:1 |
| Spotify | 1400x1400 | 3000x3000 | JPEG or PNG | 1:1 |
| Amazon Music | 1400x1400 | 3000x3000 | JPEG or PNG | 1:1 |
| General | 3000x3000 recommended | — | JPEG or PNG | 1:1 |

## Submission Status Tracker

| Show | Apple | Spotify | YouTube Music | Amazon | Podcast Index | Pocket Casts | iHeart |
|------|-------|---------|---------------|--------|---------------|--------------|--------|
| Tesla Shorts Time | LIVE | LIVE | LIVE (playlist, 2026-12-27) | LIVE (2026-10-03, claimed under another account) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| SpaceX Daily | LIVE | LIVE | LIVE (playlist, 2026-12-27) | PENDING (2026-07-23, not confirmed) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| Fascinating Frontiers | LIVE | LIVE | LIVE (playlist, 2026-12-27) | LIVE (2026-10-03, claimed under another account) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| Modern Investing | LIVE | LIVE | LIVE (playlist, 2026-12-27) | PENDING (2026-07-23, not confirmed) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| Omni View | LIVE | LIVE | LIVE (playlist, 2026-12-27) | PENDING (2026-07-23, not confirmed) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| Planetterrian Daily | LIVE | LIVE | LIVE (playlist, 2026-12-27) | LIVE (2026-10-03, claimed under another account) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| Environmental Intelligence | LIVE | LIVE | n/a (video off) | LIVE (2026-12-27) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| Models & Agents | LIVE | LIVE | LIVE (playlist, 2026-12-27) | LIVE (2026-12-27) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| Models & Agents for Beginners | LIVE | LIVE | LIVE (playlist, 2026-12-27) | PENDING (2026-07-23, not confirmed) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| First Principles | LIVE | LIVE | LIVE (playlist, 2026-12-27) | PENDING (2026-07-23, not confirmed) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| Unintended Consequences | LIVE | LIVE | LIVE (playlist, 2026-12-27) | PENDING (2026-07-23, not confirmed) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| The DP Pod | LIVE (2026-07-23) | LIVE | n/a (Shorts only) | PENDING (2026-07-23, not confirmed) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| Age of AI | LIVE (2026-07-23) | LIVE | LIVE (playlist, 2026-12-27) | LIVE (2026-12-27) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| Nerra Voices | PENDING (2026-11-04, not yet submitted) | PENDING (2026-11-04, not yet submitted) | n/a (no video) | PENDING (2026-11-04, not yet submitted) | LIVE (OP3 resolves, 2026-12-26) | -- | -- |
| Финансы Просто | LIVE | LIVE | LIVE (playlist, 2026-12-27) | PENDING (2026-07-23, not confirmed) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| Привет, Русский! | LIVE | LIVE | LIVE (playlist, 2026-12-27) | PENDING (2026-07-23, not confirmed) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| FR dub feeds (4) | LIVE (2026-07-23) | LIVE | n/a (playlists) | PENDING (2026-07-23, not confirmed) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| RU dub feeds (4) | LIVE (2026-07-23) | LIVE (all 4 as of 2026-08-16) | n/a (playlists) | PENDING (2026-07-23, not confirmed) | LIVE (2026-07-27) | LIVE (2026-12-27) | -- |
| AI Chips & Data Centres Daily | LIVE (verified 2026-11-04) | LIVE (2026-12-17) | -- (playlist not set as a podcast, 2026-12-27) | PENDING (2026-10-03, confirm email) | LIVE (OP3 resolves, 2026-11-03) | LIVE (2026-12-27) | -- |
| MAG 7 Daily | LIVE (verified 2026-11-04) | LIVE (2026-12-17) | -- (playlist not set as a podcast, 2026-12-27) | PENDING (2026-10-03, confirm email) | LIVE (OP3 resolves, 2026-11-03) | LIVE (2026-12-27) | -- |
| Peptides Weekly | LIVE (verified 2026-11-04) | -- (not on Spotify, 2026-12-17) | n/a (no video) | PENDING (2026-10-03, confirm email) | LIVE (OP3 resolves, 2026-11-03) | LIVE (2026-12-27) | -- |
| Longevity Weekly | LIVE (verified 2026-11-04) | LIVE (2026-12-17) | n/a (no video) | PENDING (2026-10-03, confirm email) | LIVE (OP3 resolves, 2026-11-03) | LIVE (2026-12-27) | -- |
| Vancouver Daily News | LIVE (verified 2026-11-04) | LIVE (2026-12-17) | n/a (no video) | PENDING (2026-10-03, confirm email) | LIVE (OP3 resolves, 2026-11-03) | LIVE (2026-12-27) | -- |
| Collingwood Weekly | LIVE (verified 2026-11-04) | LIVE (2026-12-17) | n/a (no video) | PENDING (2026-10-03, confirm email) | LIVE (OP3 resolves, 2026-11-03) | LIVE (2026-12-27) | -- |
| Prediction Markets Daily | LIVE (verified 2026-11-04) | LIVE (2026-12-17) | n/a (no video) | PENDING (2026-10-03, confirm email) | LIVE (OP3 resolves, 2026-11-03) | LIVE (2026-12-27) | -- |
| Omni View Top World News | LIVE (verified 2026-11-04) | LIVE (2026-12-17) | n/a (no video) | PENDING (2026-10-03, confirm email) | LIVE (OP3 resolves, 2026-11-03) | LIVE (2026-12-27) | -- |
| Omni View North America | LIVE (verified 2026-11-04) | n/a (members only) | n/a (no video) | n/a (members only) | n/a (members only) | LIVE (2026-12-27) | n/a (members only) |
| Omni View Europe | LIVE (verified 2026-11-04) | n/a (members only) | n/a (no video) | n/a (members only) | LIVE (OP3 resolves, 2026-11-03) | LIVE (2026-12-27) | n/a (members only) |
| Omni View Asia Pacific | LIVE (verified 2026-11-04) | n/a (members only) | n/a (no video) | n/a (members only) | LIVE (OP3 resolves, 2026-11-03) | LIVE (2026-12-27) | n/a (members only) |
| Omni View Africa & Middle East | LIVE (verified 2026-11-04) | n/a (members only) | n/a (no video) | n/a (members only) | LIVE (OP3 resolves, 2026-11-03) | LIVE (2026-12-27) | n/a (members only) |
| Omni View Central & South America | LIVE (verified 2026-11-04) | n/a (members only) | n/a (no video) | n/a (members only) | LIVE (OP3 resolves, 2026-11-03) | LIVE (2026-12-27) | n/a (members only) |
| Offshore North | -- (draft: artwork was 1200 px) | LIVE (2026-12-17) | n/a (no video) | PENDING (2026-10-03, confirm email) | LIVE (OP3 resolves, 2026-12-26) | -- | -- |
| Nerra Daily | LIVE (id 6805616718) | LIVE (2026-12-17) | n/a (no video) | LIVE (2026-12-27) | LIVE (OP3 resolves, 2026-11-03) | LIVE (2026-12-27) | -- |

Status check, 2026-12-27: the table is corrected from what can be opened without
signing in, plus the ids recorded in #1973. How each column was read:
- **Apple:** the lookup service returns all 29 shows; Offshore North and Nerra
  Voices are not in its search.
- **Pocket Casts:** it takes its catalogue from Apple. `pca.st/itunes/<apple id>`
  opens a page for every one of the 29, and for the seven dub feeds tried.
  Nothing to submit; the last two follow once Apple has them.
- **YouTube Music:** a show is in it when its playlist sits on the channel's
  Podcasts tab. 13 do. AI Chips and MAG 7 have a playlist since Dec 20 that
  is not set as a podcast (Studio, on the playlist: Set as podcast). Never submit an RSS
  feed there: that is what made the duplicate videos removed in November.
- **Amazon:** pages were found by web search for Nerra Daily, Age of AI,
  Environmental Intelligence and Models & Agents. Amazon's own search needs a
  browser, so "not confirmed" means submitted and not seen, not missing.
- **Podcast Index:** OP3 finds every public English feed, Offshore North and
  Nerra Voices included (`api/op3_stats.json`, Dec 26). Still missing: the two
  Planetterrian dub feeds.
- **iHeart:** ten shows searched by name, none there.
- **Members-only desks:** closed to the public since Oct 15 2026, so nothing is
  submitted for them.

Apple 2026-07-23 publish pass: the last 7 drafts (The DP Pod, Age of AI,
Le Temps des Shorts Tesla, SpaceX Quotidien, Frontières Fascinantes,
Techniques d'investissement modernes, SpaceX Daily RU) were published in
Podcasts Connect — content rights declared "no third-party content",
Update Frequency set (Daily; Age of AI = No Set Schedule). All shows now
show status "Available". Apple show IDs visible on each show page
(e.g. Age of AI 6794048682, FR Tesla 6794047703, FR SpaceX 6794048213,
FR Frontiers 6794048504, FR Investing 6794048326, RU SpaceX 6794048451).
Spotify 2026-07-23: all feeds indexed; every `spotify_show_id` (plus
`spotify_show_ids:` fr/ru dub maps) is recorded in the show YAMLs, so
the nightly Spotify analytics fetch is active. Exception, now closed: the RU
SpaceX feed (spacex_podcast.ru.rss) had never indexed on Spotify. It was
resubmitted 2026-08-16 via creators.spotify.com and went live the same
day — show ID `0347V0gqJTXeWlk114Lbng`, recorded as
`spotify_show_ids.ru` in shows/spacex.yaml, which is what turns on the
nightly analytics fetch for it. The likely reason the earlier attempt
never stuck is that it predates the 2026-08-15 channel `<title>`
localisation to «SpaceX Ежедневно» (the feed announced itself in English
on a Russian-language listing). Verification code goes to the feed's
`itunes:email`, patrick@planetterrian.com — not the Gmail account.
Amazon Music 2026-07-23: the 16 missing feeds were submitted and all
ownership-confirmation emails were clicked the same day — shows go
LIVE as Amazon ingests them. iHeart: not yet submitted (manual form).

Podcast Index 2026-07-27 — CORRECTION (column updated 2026-10-01 to match this note; the table had still read `--` for every indexed feed). The earlier note here said the
API keys were "stale (HTTP 401); refresh ... then re-run". That was a
misdiagnosis and cost a round of key regeneration. Fresh keys return the
same 401, because Podcast Index's own API spec says of the endpoint:

    /add/byfeedurl — NOTE: this endpoint requires an API Key with the
    write permission.

Self-service developer keys are read-only, so `add_to_podcast_index()`
can never succeed with them. Do not regenerate keys for this again.

None of it mattered: Podcast Index is an open, public index and feeds
are NOT owned by an API key or account. All 23 audio feeds are already
indexed and crawled continuously — Tesla Shorts Time is feed 7776625 and
was carrying same-day episodes when checked. Losing the account the keys
were issued under had no effect on any of them.

To add a feed that genuinely is missing, use the public form at
podcastindex.org/add — no key required, hCaptcha-gated so it is a manual
step. The five video-edition feeds were added that way on 2026-07-27.

Housekeeping: a stale duplicate "Tesla Shorts Time Daily" is also in the
index alongside the live entry; worth removing so apps don't surface
both.

Note: on YouTube the dub shows are distributed as native uploads +
podcast playlists on @NerraRU/@NerraFR (not RSS ingestion), so the
YouTube Music column doesn't apply to them.

Spotify show IDs: once a feed is live on Spotify, record its 22-char
show ID as `spotify_show_id:` in `shows/<slug>.yaml` — that enables the
nightly Spotify analytics fetch (`docs/analytics.md`).

Legend: -- = not submitted, PENDING = submitted awaiting review, LIVE = live and verified,
n/a = does not apply (no video, Shorts only, or members only)

Launch cohort, 2026-10-01 audit: the thirteen shows launched in September
2026 (rows above from AI Chips to Omni View Central & South America) have
never been submitted anywhere — not to Apple, Spotify, Podcast Index or
Amazon. Until this table carried their rows, Mission Control reported
Apple and Spotify coverage at 100% over 17 shows while thirteen live
feeds with 2–10 episodes each were findable only on nerranetwork.com.
Consequences today: OP3 has no entry for any of them (OP3 resolves a feed
through Podcast Index, so an unindexed feed records no downloads however
many people press play), so `api/audience_headline.json` reads
`shows_measured: 16` and none of the thirteen can ever appear in the
first-week table, the dashboard audience card, or the Most Played rail.
Operator steps, in order, per show (feed URLs in the RSS table above):
1. podcastindex.org/add (public form, hCaptcha — ~1 min each). This is
   the one that turns OP3 measurement on; do it first.
2. Podcasts Connect: add show, declare no third-party content, set Update
   Frequency (Daily / Weekly), publish. Record the Apple show URL as
   `apple_url` in `shows/network_meta.yaml` so the show page renders the
   Apple chip.
3. creators.spotify.com: add by feed URL; verification mail goes to the
   feed's `itunes:email`. Record `spotify_show_id` in `shows/<slug>.yaml`
   (turns on the nightly Spotify analytics fetch and the Spotify chip).
4. Flip the row here from `--` to `PENDING`, then `LIVE (date)`; the
   dashboard's distribution card reads this table nightly.
Collingwood Weekly's first scheduled episode is 2026-10-02; Apple's
three-episode guideline means it and the two health weeklies (2 episodes
each on 10-01) may be rejected until mid-October — submit the daily shows
now and the weeklies when they reach three episodes.


Directory pass, 2026-10-03 (operator, through each dashboard; nothing
committed that day):
- **Apple:** the 13 cohort shows were added by feed, content rights set
  to "no third-party content", Update Frequency set (Weekly for Peptides,
  Longevity, Collingwood, Offshore North; Daily otherwise) and published;
  all 13 read "Available" (in Apple review). When each is approved,
  record its public URL as `apple_url` in `shows/network_meta.yaml` (the
  show-page chip, the rating asks and `scripts/fetch_apple_ratings.py`
  read it) and flip the row to LIVE. AI Chips is Apple ID 6818850243.
- **Apple, Offshore North:** saved as a draft; Publish refused the
  1200 px artwork. `assets/covers/offshore-north.jpg` is 3000x3000 RGB
  since 2026-10-04 (a Lanczos upscale of the same artwork — no vector
  source survives). Next: Refresh Feed in Connect, then Publish.
- **Apple, "Models & Agents for Beginners — Video Edition":** shows
  Removed (Issue Found). Its feed is structurally identical to the four
  video feeds that are fine and every enclosure answered 200 with the
  declared length on 2026-10-04, so the reason is Apple's, stated in
  Connect (the status link) and in the email to the feed owner.
- **Spotify:** 15 submitted (the 13, Nerra Daily and Offshore North —
  neither of the last two had ever been on Spotify). Record each
  `spotify_show_id` in `shows/<slug>.yaml` once live.
- **Amazon:** claim emails sent for the 13, Offshore North, Nerra Daily
  and the RU feeds of SpaceX, Models & Agents and First Principles; each
  needs Confirm Ownership clicked within 24 h. Tesla, Fascinating
  Frontiers and Planetterrian answered "already claimed by its owner" —
  they are on Amazon under a different Amazon account; find which before
  expecting Amazon analytics for them.
- **Podcast Index:** a `hub/pubnotify` ping does not ADD a feed (it only
  refreshes one already indexed); the 13 are not in the index yet. Use the
  public form (podcastindex.org/add, hCaptcha). Apple-approved shows are
  often picked up by the index within days, so check `api/op3_stats.json`
  for `resolved: true` first.

Status check, 2026-11-04 (Nov 4 handoff, iTunes Search API + `api/op3_stats.json`
of Nov 3): **all 13 cohort shows are LIVE on Apple**; their IDs are now
`apple_show_id` in each `shows/<slug>.yaml`, and Nerra Daily's
(6805616718) is `apple_podcasts_url` in `shows/network_meta.yaml`. Still
not on Apple: Offshore North (draft) and Nerra Voices (never submitted).
**Podcast Index is missing six feeds, not fifteen**: OP3 resolves every
English feed except `nerra_voices`, `offshore_north` and
`omni_view_north_america`, plus the French-only feeds `env_intel:fr`,
`first_principles:fr` and `models_agents:fr`. Add those six at
podcastindex.org/add; the rest already resolve. Tracked in
[`docs/outstanding.md`](outstanding.md).


## Post-Submission Checklist

For each show, verify:
- [ ] Apple Podcasts: submitted and approved
- [ ] Spotify: submitted and live
- [ ] YouTube Music: RSS synced
  (Nov 3 2026: this ingestion is what put an "Ep N: <hook>" copy of every
  rendered long-form on the channel — 12 RSS podcasts of 402-616 episodes
  on the Podcasts tab, half the EN channel's videos unknown to the repo.
  `scripts/fetch_youtube_analytics.py` reconciles the uploads nightly
  (`unindexed_recent`, `kind: rss_copy`); removing the RSS podcasts for the
  shows that render their own long-form, and setting the API-fed playlist as
  the podcast instead, is a Studio step for the operator on Nov 16 — see
  `docs/youtube_feedback_loop.md`.)
- [ ] Amazon Music: submitted and live
- [ ] Podcast Index: indexed
- [ ] Pocket Casts: submitted
- [ ] iHeartRadio: submitted
