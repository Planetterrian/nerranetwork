# Nerra Network Analytics — the One-Place Contract

Every audience number the network collects lands as JSON under `api/`,
refreshed by the **Nightly Maintenance** workflow
(`.github/workflows/nightly-maintenance.yml`, ~16:45 UTC daily), and is
rolled up into **`api/dashboard.json` → `audience`** by
`scripts/generate_dashboard.py`. That file is the single source of
truth: humans read the dashboard page, and any AI tool working on this
repo (Claude, Cursor, Grok, …) should read `api/dashboard.json` first
and drill into the per-source files below only when it needs raw detail.

Every fetcher follows the same convention: **missing secret → clean
no-op** (one log line, exit 0, previously committed JSON left
untouched). A stale `fetched_at` therefore means the source is
degraded, not deleted — check the secret before assuming data loss.

## Source files

| File | Source | What it holds | Fetcher | Secret(s) |
|------|--------|---------------|---------|-----------|
| `api/op3_stats.json` | [OP3](https://op3.dev) (official API) | RSS **downloads** per show + episode, 7d/30d. Covers Apple Podcasts, Overcast, Pocket Casts and every RSS app — anything that pulls the OP3-prefixed enclosure URLs. **Does NOT see Spotify** (Spotify re-hosts audio). | `scripts/fetch_op3_stats.py` | `OP3_API_TOKEN` |
| `api/youtube_stats.json` | YouTube Analytics API (official) | Per-channel subscribers/views + per-video performance across en/ru/fr channels; feeds the adaptive policy. | `scripts/fetch_youtube_analytics.py` | `YOUTUBE_*` OAuth set |
| `api/youtube_channel_history.json` | derived | Daily subscriber snapshots (7-day deltas). | same | same |
| `api/ga4_stats.json` | GA4 Data API (official) | nerranetwork.com site traffic, 28d: totals, day series, top pages, channels, countries; campaigns, landing pages, conversions, engagement events; since Nov 3 2026 the landing breakdown (page x channel x device x country), `landing_anomalies` (the pages excluded from `totals.sessions_excluding_anomalies`, with `totals.anomaly_exclusion` printed beside the raw total) and real-user `web_vitals`. Property `533581233`. | `scripts/fetch_ga4_stats.py` | `GA4_SERVICE_ACCOUNT_JSON` (+ optional `GA4_PROPERTY_ID`) |
| `api/spotify_stats.json` | Spotify for Podcasters (**unofficial**, cookie-auth) | Per-show followers / streams / listeners + demographics, 30d. Fills the OP3 blind spot. | `scripts/fetch_spotify_stats.py` | `SPOTIFY_SP_DC`, `SPOTIFY_SP_KEY` |
| `api/apple_stats.json` | Apple Podcasts Connect (**unofficial**, cookie-auth) | Apple **engagement**: plays, listeners, followers, time-listened per show, 30d. Apple *downloads* are already in OP3 — this adds the follow/finish signal nothing else measures. Needs `apple_show_id:` in each `shows/<slug>.yaml` (numeric ID from the Podcasts Connect URL). | `scripts/fetch_apple_stats.py` | `APPLE_MYACINFO`, `APPLE_ITCTX` |
| `api/apple_ratings.json` | podcasts.apple.com show pages (**public**, no auth) | Apple **star ratings** per show: `rating_value`, `rating_count`, `review_count`, read from each show page's JSON-LD `aggregateRating` (Apple labels the ratings count `reviewCount`) with the page's serialised `ratings` metadata as the fallback that states an explicit zero. One dated `history` entry per day (max 90) so the dashboard can compute a 7-day ratings delta — the only readout of the on-air "rate us on Apple Podcasts" ask. **null = the page carried no rating block; 0 = the page said zero ratings**; a failed fetch keeps the previous reading tagged `not_refreshed_this_run`. Shows resolve the way the site does: registry `apple_podcasts_url`, else the YAML `apple_show_id`. | `scripts/fetch_apple_ratings.py` | — |
| `api/buttondown_stats.json` | Buttondown API (official) | `subscriber_count`: the readers who can be sent an email, which is everyone on the list minus `nerra-daily-off` (Dec 28 2026). `account_count`: everyone on the list. `email_off_count`: the difference, null when the tags were not read. | `scripts/fetch_buttondown_stats.py` | `BUTTONDOWN_API_KEY` |
| `api/buttondown_history.json` | derived (accumulated) | One row a night (Nov 3 2026): `date`, `subscriber_count`, `tag_counts` (the audience tags, every email show tag, `personal-interest`, `nerra-daily-weekly`, `nerra-daily-off`) and the `nerra_daily` block (last send's recipients; the last seven sends' recipients / opens / clicks / unsubscriptions). A row is never rewritten on a later day; a same-day re-run fills in only what it read. **null = not read that night; a tag's 0 = the counts were read and no subscriber carries it.** Feeds `email_subscribers_delta_7d`, the audience headline's `email` block and the Nerra Daily email tile. Must stay in nightly's add-paths. | `scripts/fetch_buttondown_stats.py` | `BUTTONDOWN_API_KEY` |
| `api/voices_metrics.json` | nerra-voices Supabase (`interviews`, `editorial_packages`, `episode_grades`, `episode_metrics`) + the committed room credit files | Mira's rooms per voices show (Nov 3 2026): `survey` (answered, mean, share ≥ 4, the last 30 days' ratings), the last ten rooms' `grades` (overall, pacing, warmth) and `audio` medians (`audio_metrics.COLUMNS`), `yield` per calendar month from `interviews` (booked, published, cancelled with counts by `cancel_reason` text — never a verdict — missed, no_show, archived; rehearsals and non-interview sessions excluded), `room_to_publish_days` (median, from the committed digest date), `guest_mix` (null until a `guest_kind` column exists), `cost` (the last ten `credit_usage_*_room_*.json` totals, median). **A table the builder could not read is `null` and named in `unreadable`, never 0**; `first_generated_at` is carried forward so `review_snapshot.py` switches to the file only once it has existed a week. The builder also sets `published` on each room credit file from `interviews.status`. | `scripts/build_voices_metrics.py` | `VOICES_SUPABASE_URL`, `VOICES_SUPABASE_SERVICE_KEY` (on the nightly step) |
| `api/op3_history.json` | derived (accumulated) | Weekly download ledger: weeks run **Sunday to Saturday**, keyed by the Monday inside them. OP3 has no all-time endpoint, and its `weeklyDownloads` are four trailing seven-day windows ending on `asof` (not calendar weeks), so the ledger takes them only on the night `asof` is a Saturday (`engine/op3_weeks.py`, Nov 12 2026): each week is written up to four times, then frozen. "All-time" = sum of stored whole weeks, from 2026-06-29 through the last Saturday on file (`all_time_through`); nothing is estimated for the days since. Must stay in nightly's safe-commit-push add-paths (youtube_channel_history landmine class). | `scripts/generate_dashboard.py` | — |
| `api/youtube_policy.json` | derived (nightly) | Adaptive publishing tier per show × channel (A/B/C/D) + the views-per-day velocity behind it; decides long-form on/off and Shorts count. Surfaced in the dashboard's Distribution section. | `scripts/update_youtube_policy.py` | — |
| `docs/podcast_directories.md` | operator-maintained | Directory coverage (Apple, Spotify, Amazon, Podcast Index, Pocket Casts, iHeart, YouTube Music). Apple/Amazon/etc. have **no analytics API**, so this hand-kept status table is the only record of where feeds are actually distributed; the dashboard parses its "Submission Status Tracker" into per-platform coverage + operator follow-ups. | manual (submission passes) | — |
| `api/dashboard.json` | rollup of all of the above | `audience` section: `op3` (incl. `network_downloads_all_time` + `network_weekly_history`), `youtube`, `site` (GA4), `spotify`, `newsletter` — each with `configured: bool` and compact summaries. Plus `catalog` (shows count, episodes to date, news sources / topic-queue runway, capability flags per show), `gallery` (image-library counts + retention-loop status), `content_lake` (lake vitals + `healthy` flag), `distribution` (per-platform directory coverage parsed from the tracker doc), and `youtube_policy` (adaptive publish tiers). **Non-finite floats are nulled on write** — bare `NaN` is invalid JSON and blanks the whole page in the browser. | `scripts/generate_dashboard.py` | — |

Public, display-safe extracts live in `site/data/` (e.g.
`popular_episodes.json`); `api/` is robots-disallowed.

## Reading guide for AI tools

1. Start at `api/dashboard.json` → `audience`. Each sub-key carries
   `configured` and `fetched_at` — treat anything older than ~48h as
   stale and say so rather than presenting it as current.
2. Downloads ≠ listens ≠ views. OP3 counts RSS downloads; Spotify
   counts streams/listeners on its own platform; YouTube counts views.
   Never sum across them — report them side by side.
3. Coverage map: **OP3** = all RSS apps incl. Apple Podcasts;
   **Spotify** = Spotify only; **YouTube** = the three channels
   (@NerraNetwork, @NerraRU, @NerraFR); **GA4** = website;
   **Buttondown** = newsletter.
4. Per-show keys are the `shows/<slug>.yaml` slugs. YouTube per-show
   data keys by digest dir (e.g. `tesla_shorts_time`) — the mapping is
   `episode.output_dir` in each show YAML.

## Known caveats

* **Spotify cookies expire** every few months. Symptom: the nightly log
  prints "cookies have likely EXPIRED" and `api/spotify_stats.json`
  goes stale. Fix: log in at podcasters.spotify.com, copy the `sp_dc`
  and `sp_key` cookies (browser dev tools → Application → Cookies),
  update the two repo secrets. ~5 minutes.
* **Apple Podcasts — correction, 25 July 2026.** This file previously
  said Apple has "no official analytics API". That is wrong, and the
  claim also sat in `requirements.txt`. Apple ships **Reporter**, a
  command-line tool that returns `apShowListening`,
  `apEpisodeListening`, `apChannelListening` and `apProviderListening`
  reports (Daily / Weekly / Monthly) against an access token valid for
  **180 days** — no cookies, no browser session. That is exactly the
  durable, scriptable source the cookie scraper below is a workaround
  for.

  **Tested end to end on 27 July 2026. Result: blocked, not broken.**
  Setup all works — do not redo it:

  * Reporter is a `.jar`; macOS ships no Java. `brew install --cask temurin`.
  * `Sales.generateToken` cannot do 2FA. It needs an **app-specific
    password** created at appleid.apple.com **while signed in as the
    Apple Account that owns Podcasts Connect** — that is
    `patrick@avvizo.com`, *not* the personal gmail. An app-specific
    password made under the wrong Apple ID fails with the same generic
    "please create an app-specific password" message, which is what
    cost us a round trip.
  * `generateToken` prints the token; it does **not** write it to
    `Reporter.properties`. Paste it in yourself. Lost it? `Sales.viewToken`
    reprints it — do not re-run `generateToken`, which invalidates the
    old token (one active token per Apple Account).
  * **The token expires 180 days after issue.** This one was issued in
    late July 2026, so it dies around **late January 2027** — worth a
    calendar entry, because the failure is silent *by design*:
    `fetch_apple_reporter.py` leaves the store untouched when every
    request fails (stale-but-real beats empty), so a dead token yields a
    green nightly job and a dashboard still showing plausible numbers.
    `scripts/check_apple_reporter_freshness.py` runs nightly and raises a
    `::warning::` once `api/apple_reporter.json` stops advancing for 3
    days; that annotation is the only thing that will tell you. To
    rotate: `Sales.generateToken`, paste the value into the
    `APPLE_REPORTER_TOKEN` secret, and confirm the next nightly run
    reports "Apple Reporter fresh".
  * The parameter list takes **no spaces**:
    `Sales.getReport 92749973,apShowListening,Summary,Daily,20260726`.
    Spaces after the commas make the shell split it and Reporter reports
    a bogus "Invalid vendor number".
  * The Apple ID sees four accounts. `Sales.getAccounts` →
    `Planetterrian, 128317151` (the podcast provider) and
    `PlanetTerrian Ventures Inc, 126848014` (the corporate entity), plus
    two personal App Store accounts.

  And the result:

  * `Sales.getStatus` → "Sales and Trends Reporter is currently available".
    So the service is up and the token authenticates.
  * `Sales.getVendors` under **128317151 returns nothing** — the podcast
    provider has no reporting vendor.
  * Under 126848014 it returns `92749973` and `93654549`, but `getReport`
    rejects both as invalid: they are App Store vendors with no podcast
    data behind them.
  * `93825591`, visible on the Business tab, is **not** a vendor number.
    An earlier revision of this file said it was. It is not.

  The gate is the **Apple Podcasters Program agreement, which reads
  "Pending User Info"** (Podcasts Connect → Business): missing a bank
  account and the Canadian GST/HST form; the two U.S. W-8 forms are
  already Active. Apple issues no reporting vendor until the agreement
  completes, and separately documents these reports as requiring at
  least one active subscription — we have zero.

  **To retry** (after the agreement flips to Active), from the Reporter
  directory with a valid `AccessToken` and `Account=128317151`:

  ```
  java -jar Reporter.jar p=Reporter.properties Sales.getVendors
  java -jar Reporter.jar p=Reporter.properties \
      Sales.getReport <vendor>,apShowListening,Summary,Daily,YYYYMMDD
  ```

  A vendor number appearing is the signal. If one appears but
  `getReport` still refuses, the remaining gate is the subscription
  requirement, and the open question becomes whether one nominal
  subscription offering is worth it to unlock provider-wide reporting.
  Decide that with the error in hand, not before.

  If those return data, Reporter becomes the primary Apple source and
  the cookie path below drops to fallback.
* Apple *download* traffic is covered by OP3; the Apple-only
  engagement metrics (followers, plays, time listened) are now fetched
  via the community
  [apple-connector](https://github.com/openpodcast/apple-connector) into
  `api/apple_stats.json`, authenticated with `myacinfo`/`itctx` session
  cookies — the same unofficial trade-off already accepted for Spotify.
  **Both cookie integrations expire** and degrade to stale data (never a
  red nightly); the fetcher logs a loud re-auth hint when every show
  fails. Turning it on takes two secrets plus an `apple_show_id:` per
  show YAML.
* **OP3 history** starts the day the prefix went live — no backfill of
  earlier listens.
* **A show only appears in OP3 once OP3 knows the feed.** The lookup is
  `GET /shows/<base64 feed URL>`, and per OP3's docs a 404 means "OP3
  doesn't know about the show" — not that there were no downloads. New
  feeds therefore 404 for a while after launch (`op3: <slug> fetch
  failed: 404` in the nightly log) while their prefixed downloads are
  still being recorded; they attach retroactively once OP3 indexes the
  feed. Observed 2026-07-25 for `dp_pod` and `age_of_ai`, both of which
  had only gone LIVE on Apple two days earlier. **A 404 that persists
  for weeks is different** — check the feed's enclosures actually carry
  the `https://op3.dev/e/` prefix before assuming it's an indexing lag.
  **Since 2026-10-01 an unindexed show is WRITTEN, not skipped:** its
  `shows` entry is `{"resolved": false, "note": …, "rss_file": …,
  "feed_url": …, "downloads_7d": null, "downloads_30d": null}` (the
  thirteen September launch-cohort shows were simply absent before,
  indistinguishable from "never fetched"). A show that resolved on an
  earlier run and fails this one keeps its previous entry tagged
  `not_refreshed_this_run`. Every consumer must check `resolved` (or
  `fetch_op3_stats.is_resolved_show_entry`) before reading download keys:
  the dashboard lists these under `audience.op3.unindexed` and renders
  "not indexed" on the show card (never "—", never 0), and the audience
  headline keeps them out of `shows_measured` and names them in
  `network.shows_unindexed`.
* **The prefix is applied by each publish path, not by
  `update_rss_feed`.** `run_show.py`, `engine/pipeline.py`,
  `engine/language_feeds.py` and `pipelines/voices/publish_episode.py`
  each call `apply_op3_prefix` themselves. Age of AI publishes outside
  run_show and was missing that call, so its Ep001 enclosure is
  unprefixed and its downloads were never counted (fixed 2026-07-25 for
  new episodes; the published Ep001 URL is deliberately left alone —
  rewriting a live enclosure re-downloads the episode for every
  subscriber). Any future show that bypasses `run_show` must apply the
  prefix in its own publish step.
* **Both cookie connectors are runtime-bounded.** `spotifyconnector`
  and `appleconnector` retry a failing endpoint 6 times with unbounded
  exponential backoff (~124s per endpoint). A registered feed with no
  plays yet returns `500` on `/metadata` and `/aggregate` *every* night,
  so this is a stable cost, not a transient one: with 18 of 24 Spotify
  feeds in that state the nightly fetch step ran for over an hour
  (measured 2026-07-25) before the rest of maintenance could start.
  `engine/connector_budget.py` clamps the retry constants (3 attempts,
  1s base ≈ 6s per dead endpoint) and enforces a wall-clock budget
  (`SPOTIFY_FETCH_BUDGET_SECONDS` / `APPLE_FETCH_BUDGET_SECONDS`,
  default 900s); shows not reached before the budget expires keep their
  previous entry, tagged `not_refreshed_this_run`, so the file never
  silently shrinks. Watch for the `::warning::…budget…expired`
  annotation — it means the platform got slower, not that a feed died.
* **YouTube quota** is shared between publishing and analytics;
  `scripts/backfill_dub_playlists.py` (manual workflow) also spends it —
  50 units per playlist insert.
* GA4 numbers are consent-gated (Consent Mode v2) — they undercount
  visitors who decline analytics cookies.

## Claim ledger — verified share and flagged claims

`api/dashboard.json` → **`claims`** (built by
`build_claims_section` in `scripts/generate_dashboard.py`) rolls up every
committed `digests/**/*_claims.json` sidecar (the source-integrity gate's
public record, `engine/claims.py`) over the last **7** and **30** days,
dated from each sidecar's filename (`_EpNNN_YYYYMMDD_claims.json`), never
its mtime. Per window and per show:

* `sidecars` — episodes with a ledger; `claims_total` — ledger entries
  plus uncovered citation-shaped sentences (the denominator the shares
  use); `verified` / `verified_share` — entries that verified at publish
  time or later; `flagged` / `flagged_share` — unverified entries, broken
  down in `flagged_by_reason` (`unreachable` 403/429/5xx/transport,
  `not_found` 404, `quote_mismatch` page resolved but the quote failed
  the 0.9 check, `uncovered` citation shape with no covering claim,
  `malformed` entry missing a required key); `verified_later` — entries
  the nightly re-verification flipped after publication; `by_mode` —
  sidecars per failure policy (`flag` / `strip` / `block` / `shadow`).
* **Honesty:** a window with no sidecar is `null` on every number, never
  0 (the page renders "—"); a sidecar with zero claims is a measured 0.
  Legacy (pre-Oct 2026) sidecars carry no per-entry status, so their
  reasons are derived from the gate record (`pre_strip` on strip-mode
  sidecars, else `failed_verifications` / `uncovered_shapes` /
  `shape_errors`).

Since **2026-10-01** the network's failure policy is **`on_failure:
flag`** (`shows/_defaults.yaml`): nothing is removed from a digest or a
script; every entry carries a `status`; the episode publishes; and
`scripts/reverify_claims.py --apply --days 7` (nightly, right after the
audience fetches) re-runs the mechanical check on every re-checkable
unverified entry and marks the ones that now verify `verified_later`
(`first_status` keeps the original failure, `verified_at` the date). It
never downgrades a verified claim, never raises, paces one second
between requests to the same host, and is idempotent. The sidecar glob
`digests/**/*_claims.json` is in nightly's safe-commit `add-paths`
whitelist — remove it and the rewrite is discarded every night.

## Directory / distribution status

Where each show is submitted (Apple, Spotify, Amazon, …) is tracked in
`docs/podcast_directories.md`. Spotify show IDs, once assigned, are
recorded as `spotify_show_id:` in each `shows/<slug>.yaml` — that key
is what turns on the Spotify fetcher for a show.

## Cost rollup — what is counted

`api/dashboard.json` → `cost_rollup` (built by
`scripts/generate_dashboard.py::aggregate_costs`) reads every
`digests/<dir>/credit_usage_*.json` for the show directories plus the
virtual cost slugs (`_VIRTUAL_COST_SLUGS`: `nerra_daily`, `_review`).
Each 7d/30d window carries these buckets; a bucket's source is one key in
the credit file. Added 2026-10-02 after the rollup was found to report
~$192/30d with four real lines missing (multilingual ~$58/30d, motion
clips ~$25/mo at full rate, two YouTube-stage LLM calls per video
episode, the daily-audit reviewer). Rule: **a result key or a metric is
not a cost until a credit file carries it and this table names it.**

| Bucket | Credit-file source key | Written by | Notes |
|--------|------------------------|------------|-------|
| `grok` | `services.grok_api.total_cost_usd` | `engine.tracking.save_usage` (sum of every recorded LLM step) | Steps include `x_thread_generation`, `podcast_script_generation`, retries, and since 2026-10-02 `scene_briefs` and `youtube_titles` (`engine.tracking.record_llm_usage_from_meta`, tracker threaded through `run_show._publish_youtube`). |
| `tts` | `services.tts_api.estimated_cost_usd` | `save_usage` from `record_tts_usage` characters × `TTS_PROVIDER_PRICING` | Grok TTS list price $15.00/1M chars — verified 2026-10-02 at https://docs.x.ai/docs/models (CLAUDE.md's "$4.20/M" is the promo-era figure). |
| `images` | `services.image_api.estimated_cost_usd` | `record_image_usage` (Grok Imagine stills) | July 28 2026. |
| `search` | `services.search_api.estimated_cost_usd` | `record_search_usage` (xAI x_search / web_search, per call) | July 29 / Aug 18 2026. |
| `multilingual` | `services.multilingual.estimated_cost_usd` | `engine/multilingual.py` sidecar `credit_usage_<date>_ep<N>_multilingual.json` | The sidecar has NO file-level total, so before 2026-10-02 it summed as $0 and counted as an episode. Counts toward `multilingual` + `total` + `files`, never `episodes`. |
| `motion` | `services.motion_api.estimated_cost_usd` | `record_motion_clip_usage` (hook-Short Grok Imagine video clip), wired in `run_show` after `_publish_youtube` from `hook_short_motion_cost_usd` | The per-episode METRIC `hook_short_motion_cost_usd` is unchanged; it is now also a cost line. A billed request that landed no clip still counts. |
| `review` | the whole `total_estimated_cost_usd` of `digests/_review/credit_usage_<run day>_review.json` | `review_episodes.write_review_credit_file` (one file per run day; a second run the same day merges) | Each Grok call is one reviewed episode (`review.calls`). Counts toward `review` + `total` + `files`, never `episodes`. Whitelisted in `daily-audit.yml` add-paths. |
| `voice_agent` | `services.voice_agent.estimated_cost_usd` of a room file `digests/<voices show>/credit_usage_<date>_room_<run id[:8]>.json` | `pipelines/voices/costs.py` (`post_interview.py` writes it: the editorial passes' and retrospective's Grok tokens via `common.llm(step=…)`, the room's Voice Agent minutes × `engine.tracking.voice_agent_rate_per_min()`, `research_lookups` as search calls; `narrate.py` adds the narration takes) | Nov 3 2026. The rate is an ESTIMATE until the xAI invoice is read (`basis: estimated`; `XAI_VOICE_COST_PER_MIN` overrides). A room counts toward `episodes` only when the file carries `published: true`, which the nightly metrics builder sets from `interviews.status`. |
| `rehearsal` | the whole `total_estimated_cost_usd` of `credit_usage_<date>_rehearsal_<run id[:8]>.json` | `rehearsal.py` → `costs.write_rehearsal_credit_file` (two Voice Agent sessions per room) | Nov 3 2026. Counts toward `rehearsal` + `total` + `files`, never `episodes` and never `voice_agent` — a fixture room is not show cost. Both files are committed by the Voices workflows' own commit steps. |
| `total` | `total_estimated_cost_usd`, else the sum of the lines above | `save_usage` | `episodes` counts episode files only; `files` counts every credit file read. `projections.avg_cost_per_episode_usd` divides the window total by `episodes`, so dub tracks and the reviewer are spread across the episodes they serve. |

Not counted (no credit file carries them): Cloudflare R2 storage/egress,
GitHub Actions minutes, Buttondown, Voximplant (Age of AI — the telephony,
not the Voice Agent minutes, which are counted since Nov 3 2026), the
Nerra Voices Whisper runner minutes, and any Grok call that returns
without a `usage` object.
