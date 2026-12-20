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
