# The Nerra app for iPhone and iPad

Plan (Dec 20 2026, chosen: native iOS now, Android after Gate B):
[Nerra on iPhone, iPad and Android: app plan](https://claude.ai/artifact/MivYY5h2emYyk2UoEj2DSk).
The app code will live in its own private repository; this file records the
network side, which lives here in the gallery Worker (`workers/gallery/src/app.ts`).

## Worker endpoints (Phase 0)

| Route | Who calls it | What it does |
| --- | --- | --- |
| `POST /api/login-code` with `"client":"app"` | the app | The existing six-digit code sign-in; also returns the session JWT in the body |
| any account route with `Authorization: Bearer <jwt>` | the app | The same session as the website's cookie; the cookie wins when both are sent |
| `POST /api/account/delete` `{"confirm":"delete"}` | the app (and later the site) | Cancels Stripe now, then deletes the member record, feed and weekly tokens, private audio, devices and the Buttondown subscriber. A failed Stripe cancel deletes nothing |
| `POST /api/app/push` `{platform, token, topics}` | the app | Registers a device. Topics: `edition`, `nerra_daily`, `show:<slug>`. No topics = forget the device |
| `GET /api/admin/push-targets?topic=` | the sender (admin token) | Devices for a topic; `edition` comes with the member's feed token, never an email |
| `POST /api/app/play` `{show, event}` | the app | Adds 1 to `appplay:<date>:<show>:<start|finish>`; no device, token or IP is kept |
| `GET /api/app/play-counts?days=` | nightly build (`x-counts-key`) | Those counts by day |
| `POST /api/account/ai-consent` `{"choice":"granted"\|"declined","version":"2026-12-20","via":"app"}` | the app's permission screen (App Store guideline 5.1.2(i)) | Records the member's choice. Declined: the edition is built from their shows alone, with nothing about them sent to xAI. Wording and version: `engine.brand.AI_DATA_CONSENT_*` |
| `GET /api/account` → `member.ai_consent` | the app | `{choice, version, at}` or `null` (never asked). Ask again when the version is newer than the one recorded |
| `POST /api/admin/push-send` `{topic, title, body, url?, time_sensitive?, dry_run?}` | the senders (admin token) | Sends through APNs to every iOS device on the topic and forgets dead tokens. Answers 503 `push_not_configured` until the `APNS_KEY_P8` and `APNS_KEY_ID` secrets exist |

## Public files the app reads

- `api/episodes.json`: every episode; `summary_text` is the clean plain-text summary (no tags or links, at most 280 characters, clipped on words). `summary` stays for older readers.
- `https://nerranetwork.com/digests/<dir>/<Stem>_claims.json`: the claim ledger. `claims[]` entries carry `claim`, `episode_span` (the sentence as written in the episode), `source_url`, `source_title`, `supporting_quote` and `status`. They carry NO timestamps: place a source beside a read-along sentence by matching `episode_span` against `<Stem>_transcript.json` (Whisper words with times), the same way the site does. `gate.flagged_count` > 0 means some sentences are marked, never hidden.

## Switches owned by the site

- `engine.brand.NERRA_APP_LIVE` (off): turns on the show-notes App Store line and the website's Smart App Banner together. Flip it the day the App Store page is public.
- `engine.funnel.APP_STORE_PROVIDER_TOKEN` (empty) and `APP_STORE_PRODUCT_PAGES` (empty): App Analytics campaign token and the per-show custom product page ids, both from App Store Connect.

## Rules

- App Store guideline 5.1.1(v): an app with sign-in must offer account deletion in the app.
- A deleted account never keeps paying. The Worker's restricted Stripe key needs
  **Subscriptions: write** for the cancel; without it a paying member is told to
  cancel from Manage billing first (409 `cancel_billing_first`) or gets 502 and
  nothing is deleted.
- Play counts and push targets never carry an email or a whole feed token in a log.
- Guards: `workers/gallery/test/app_2026_12_20.test.ts`.

## Web links open the app (Dec 20 2026)

`.well-known/apple-app-site-association` lets `https://nerranetwork.com/blog/<show>/ep<N>.html` open that episode in the Nerra app (team `GZ9G6943WH`, bundle `com.planetterrianventures.nerra`). Only episode posts are listed. GitHub Pages serves the dot folder because `.nojekyll` is at the root. Guard: `tests/test_app_site_association_2026_12_20.py`. App Store Connect app: Apple ID 6849902718. App code: the private `Planetterrian/nerra-app`.

## The network's own video files (Dec 20 2026)

The app plays the network's own MP4s, never a YouTube or X embed.

- **Long-form:** the five video podcast feeds (`<audio feed>.video.rss`,
  see `docs/video_podcasts.md`). From Dec 20 a long-form's row in
  `digests/<dir>/youtube_videos.json` also carries `video_url` when the
  network hosts the file. `youtube.app_long_copy: true` keeps the rendered
  long-form for a show with no video feed; it is off by default because
  storage grows with every episode.
- **Shorts:** `engine/short_copy.py` uploads each Short to
  `video/<slug>/shorts/ep<NNN>-short<i>.mp4` and records `video_url` on its
  row (`youtube.app_short_copy`, on by default). Only Shorts published from
  Dec 20 on have a copy; older ones exist on YouTube alone.
- **A reader skips a row whose `publish_at` is still ahead**, as the home
  page does: the copy is uploaded when the Short is, which can be hours
  before it is public.
- The copy is the YouTube render, so it carries the subscribe pill and end
  card where the show ships them.

Guards: `tests/test_short_copy_2026_12_20.py`.

## Studio promotions in the app (Dec 21 2026)

The app shows one labelled card for another Planetterrian product on its
front page and one on a paired show's page. It reads
`https://nerranetwork.com/api/house_ads.json`, written by
`scripts/generate_api.py` from `engine.sister_brands.app_house_ads` and
`shows/contracts/sister_brands.yaml` (the `app:` block).

- `ads[]`: `id`, `brand`, `name`, `language`, `line`, `blurb`, `button`,
  `from`, `until` (or null), `shows[]` and `links{}`. An entry with
  `links.today` may be the front-page card; `links.<show slug>` is that show's
  page. The app shows an entry only between `from` and `until`, and at most
  one card a screen.
- `label`, `heading` and `ad_free_note` come from `engine.brand`; the label
  opens every card.
- The app uses each link exactly as written (`utm_medium=house_ad`,
  convention v1). It never builds or edits one.
- No card in the player, a widget, a Live Activity, a notification, CarPlay,
  The Age of AI's page or a members-only show. No card at all for an active
  paying member or after the app's remove-promotions purchase.
- The file has no timestamp: the same configuration writes the same bytes.
- Guards: `tests/test_house_ads_2026_12_21.py`.

## Nerra Personal bought in the app (Dec 21 2026)

`workers/gallery/src/iap.ts` and `apple.ts`. Off until `APPLE_IAP = "on"` in
`wrangler.toml`; every route answers 503 before that.

| Route | Who calls it | What it does |
| --- | --- | --- |
| `POST /api/app/iap/token` | the app, signed in by code | Returns `app_account_token`, a UUID the app passes to StoreKit as `appAccountToken` so the purchase names this account |
| `POST /api/app/iap` `{transaction, renewal?}` | the app, after a purchase and on launch while one is current | Verifies Apple's signed transaction and activates the membership on the signed-in account. `kind` is `membership` or `remove_ads` (acknowledged, nothing stored) |
| `POST /api/apple/notifications` | Apple (App Store Server Notifications V2) | Renewals, lapses, refunds, upgrades and a cancelled renewal |

Products (the app's list mirrors `IAP_PRODUCT_TIERS`):
`com.planetterrianventures.nerra.personal.monthly` (tier `personal`),
`com.planetterrianventures.nerra.personal_local.monthly` (tier
`personal_local`), and `com.planetterrianventures.nerra.removeads`, which
lives on the device only.

Rules:

- No secret is involved. A transaction is trusted only when its certificate
  chain ends at Apple Root CA - G3 (pinned by fingerprint) and its
  intermediate and leaf carry Apple's markers. The device is never believed.
- One subscription belongs to one account; a purchase named for an account
  is only that account's. Errors the app must handle: `other_account`,
  `web_membership_active`, `expired`, `verify_required`.
- One biller at a time. `GET /api/account` returns `member.billing`
  (`"stripe"`, `"apple"` or null). An Apple membership is changed or
  cancelled in the iPhone's subscription settings; the Stripe portal answers
  409 `billed_by_apple` and Stripe events never end it.
- The feed address never changes when a member moves between the website
  and the app.
- Deleting an account billed by Apple deletes the account and answers
  `billing: "apple"` with a message that the subscription must be cancelled
  on the device. Only Apple can cancel it.
- Sandbox purchases (TestFlight, App Review) are accepted unless
  `APPLE_IAP_SANDBOX = "off"`. Apple's review needs them.
- Before turning the switch on: the products exist in App Store Connect, and
  the app's Server Notifications V2 URL (production and sandbox) is
  `https://api.nerranetwork.com/api/apple/notifications`. Renewals and
  cancellations arrive only there. As a backstop, the batch export leaves
  out an Apple membership a week past its paid period (`apple_lapsed` in the
  response) and deletes nothing.
- Not checked: certificate revocation (OCSP). Not yet verified against a
  real Apple-signed transaction: the tests use an openssl-made chain of the
  same shape (`workers/gallery/test/fixtures/make_iap_fixtures.mjs`).
- Guards: `workers/gallery/test/iap_2026_12_21.test.ts`.

## Following a story (Dec 21 2026)

`api/stories.json` lists each story a listener can follow with the episodes
that told it (`docs/story_catalog.md`, "Stories a listener can follow"). The
app keeps the followed story ids on the device (and in the listener's iCloud
when sync is on), reads this file, and shows a telling it has not seen as
"new on a story you follow". It matches a telling to a chapter by the
telling's title. A story drops off the file 14 days after its last telling;
the app keeps the title it saved and says the story has gone quiet. No model
call, and nothing about who follows what reaches the server.

A shared clip is a link to the episode's page with `#t=<seconds>` (or
`#t=2:08`), for example `/blog/spacex/ep199.html#t=128`. The site's player
(`assets/js/nn-player.js`) shows "Starts at 2:08" on the page's episode card
and starts there on the first press of Play; a listener's saved place is not
overwritten before that. The app opens the same link at the same time.

## The front page's Developing stories and Most played (Dec 22 2026)

The app's Today tab is laid out from the site's published files. Two front
page sections had nothing the app could read.

- **Developing stories.** `api/personal_front.json` carries `developing`
  when the homepage build wrote it: the same threads
  `engine.newsroom.developing_stories` found for the page, written by
  `generate_html.developing_json`. Each row has `days`, `shows` (names),
  `latest` and `earlier`, and a telling is `{headline, url, show_name, day,
  iso}`. `url` is the episode page (for example `blog/spacex/ep199.html`) or
  empty. An empty list means the page shows no developing story today; a
  file with no `developing` key is an older copy. The app shows the section
  only for a list with rows and never runs its own matcher.
- **Most played this week.** `site/data/popular_episodes.json` is the file
  the front page reads: up to 12 rows of `title`, `show_slug`, `show_name`,
  `blog_url`, `audio_url`, `downloads_7d` and `rank`, written nightly from
  the OP3 download counts. The page hides the list when `fetched_at` in
  `api/op3_stats.json` is older than `POPULAR_EPISODES_MAX_AGE_DAYS`; the
  app should apply the same rule and show the order only, not the counts.
