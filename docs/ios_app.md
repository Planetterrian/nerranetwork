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
