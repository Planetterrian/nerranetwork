# Nerra Personal — accounts, personalized feeds, donations

The member surface (Aug 2026, operator-directed): ONE identity unifies
the newsletter, the gallery gate, member perks (book discounts), and the
paid product — a private daily feed of the subscriber's chosen shows, in
their order, anchored by Mira. Donations live beside it on
`/support.html`. Engine design rules: `engine/personal_edition.py`
docstring. Drift guards: `tests/test_nerra_personal.py`,
`workers/gallery/test/personal.test.ts`.

## The one-identity model

A "Nerra account" IS the existing gallery-subscriber identity (the
Worker's 90-day JWT cookie + Buttondown record). Nothing was forked:

- **Signing up anywhere creates the account.** The footer newsletter
  form and `/join.html` both POST `/api/subscribe` with `list:"member"`
  (tags `nerra-member` + `gallery-subscriber`, plus any per-show
  newsletter tags from the closed `SHOW_NEWSLETTER_TAGS` set). The
  Buttondown-direct embed form is gone — every newsletter signup is now
  an account.
- **Sign-in** is the existing magic-link flow (`/api/login` →
  `/api/magic`). No passwords anywhere.
- **Gallery downloads** already honor this cookie — members get them by
  construction.
- **Perks** render on `/account.html` from `GET /api/account` — today:
  the book discount code (`MEMBER_BOOK_CODE` Worker secret; create the
  matching code in the book store — Gumroad supports codes; KDP does
  not, use its price promotions instead).

## The paid tier (personalized feeds)

| Piece | Where |
|---|---|
| Preferences (shows/order/name/city) | `POST /api/account/preferences` → KV `member:<email>` |
| Billing | Stripe Payment Links (operator-created) + `POST /api/stripe/webhook` |
| Feed token | Minted on `checkout.session.completed`; KV `feedtok:<token>` → email |
| Assembly | `scripts/build_personal_feeds.py` (daily, on a PRIVATE host) |
| Audio + feed storage | R2 bucket `nerra-personal`, keys `personal/<token>/…` |
| Serving | `GET /api/feed/<token>/<file>` — Worker-gated, streams from R2 |
| Revocation | Subscription cancelled → `feedtok:` mapping deleted → feed 404s immediately |

Pricing (operator sets the amounts in Stripe; the pages read the links
from env): **Personal $4.99/mo**, **Personal News Network $8.99/mo** (the
public name since 13 Sep 2026 — see that section below; the internal tier
id stays `personal_local`). Tier is
carried on the Payment Link's `metadata.tier`
(`personal` / `personal_local`), which Stripe copies onto every Checkout
Session the link creates.

That marker is **required**, not a hint. The webhook endpoint receives
every completed checkout in the Stripe account — including the
`/support.html` donations, which live in the same account. An earlier
`amount_total >= $7.99` fallback would have handed a paid feed to anyone
who donated $10 once, so it was removed on 2026-08-23: a session without
a known `tier` is ignored and logged, never activated. Donation links
carry `metadata.kind = "donation"` so the log line says which.

The builder's cost discipline: each show's episode is downloaded and
promo-trimmed ONCE per day into a shared cache (the same
`find_promo_cut` machinery Nerra Daily uses); per-subscriber work is
Mira's links (grok-4.3 + TTS, deterministic fallback), the optional
local brief, and a stream-copy concat. Measured marginal cost
~$0.05–0.07/subscriber/day. Feeds keep the newest 7 episodes
(`PERSONAL_FEED_MAX_EPISODES`); older audio is deleted on prune.

**The local brief** (`personal_local` tier — publicly Personal News Network): Open-Meteo geocoding +
forecast (free, keyless, measured data only) plus ONE
web-search-grounded Grok call for a local story/event — the field-note
honesty contract: source named aloud, `SKIP` when nothing verifiable,
never filler.

**PII rules.** Specs flow Worker → builder as
`{token, shows, tier, first_name, city}` — never an email
(`/api/admin/personal-specs` strips it by construction, bearer-gated by
`PERSONAL_ADMIN_TOKEN`). The builder logs tokens truncated to 8 chars
and never logs names/cities. It must run on a **private host** (VPS
cron or a private repo's Actions) — never in this public repo's
workflows, whose logs are world-readable. Recommended cron:
`30 12 * * *` UTC (after the English slate + Nerra Daily).

## Gated shows — members-only and public-weekly (Oct 13 2026)

A show can now publish only for paying members, or publicly one weekday
with its daily episodes for members. `engine/access.py` owns the decision;
the setting is one block in the show's YAML:

```yaml
access:
  mode: members_only     # public (default) | members_only | public_weekly
  public_weekday: 0      # public_weekly only: 0 = Monday … 6 = Sunday
  min_members: 1         # produce a members day only with >= this many members; 0 = always
  unknown_demand: produce  # when the counts cannot be read: produce (default) | skip
```

**Gated today (Oct 15 2026):** the five Omni View regional desks — Europe,
Asia Pacific, Africa & Middle East, Central & South America, North America —
are `members_only` with `unknown_demand: skip`. They are made only on a day a
paying member carries them; a day with no member is a `no_member_demand` skip
the audit does not report, and a day the counts cannot be read is a
`member_demand_unknown` skip it warns about. Top World News stays public and
still reads the desks from `members/` (headlines and publisher links only). The
desks' public feeds, blogs and show pages keep their back catalogue; the pages
carry the "Members only" badge from the next nightly.

What a members day does:

| Step | What happens |
|---|---|
| Demand | Before any spend, the run asks the Worker (`GET /api/admin/show-demand`, counts only) how many paying members carry the show. Below `min_members` it skips with `no_member_demand` (a normal skip marker — the audit warns, Nerra Daily does not wait). Demand unreadable = the episode is produced anyway, with a warning. |
| Production | Fetch, digest, script, TTS, mix and chapters run unchanged. |
| Audio | Uploaded to the private bucket (`PERSONAL_R2_BUCKET`, default `nerra-personal`), key `shows/<slug>/<file>.mp3`. Never the public audio bucket. |
| Text | The episode's digest, script, transcript, claims and chapters move to `digests/<dir>/members/` (the operator chose to keep text in this public repo; only the audio is private). Every public surface reads the top level of the show directory, so the blog, show page, claims pages, search index, content lake and sibling reads never see it. |
| Ledger | `digests/<dir>/members/episodes.json` records it; episode numbers continue across public and members episodes (a public-weekly feed has gaps). |
| Not reached | RSS, summaries JSON, YouTube, X, newsletter, directory pings, Nerra Daily, the multilingual sweep, the on-air sibling plug. |
| Delivery | The Personal builder discovers it from the ledger (`discover_segments(include_members=True)`) and downloads it from the private bucket; members hear it inside their edition, in their order. |

On the site a gated show keeps its page and card: the card carries a
"Members only" / "Daily for members" badge and the page a band with an
"Add it to Nerra Personal" button. Its back catalogue stays public.

**Flipping a show** is the YAML block plus the guard
`tests/test_personal_gating_2026_10_13.py::TestTheSetting::test_default_is_public_and_every_show_is_public_today`
(it fails on purpose until the change names the show). Then: turn the
show's `youtube.enabled`, `newsletter.enabled`, `publishing.x_enabled`
and `multilingual` off for a members-only show (a members day never
reaches them; the public weekday of a public-weekly show still does).
**A new members-only show** is scaffolded as usual, given the block, and
added to the member vocabulary (`PERSONAL_EXTRA_SHOW_SLUGS` in
`engine/personal_edition.py` and `PERSONAL_SHOWS` in
`workers/gallery/src/personal.ts`, drift-guarded) — otherwise nobody can
select it and its demand is always zero.

One-time setup (until step 1 is done, a show with `unknown_demand: skip` —
the desks — is not made at all, and one with the default is made every day):
1. A random token: `wrangler secret put PERSONAL_DEMAND_TOKEN` in
   `workers/gallery/`, then `wrangler deploy` (the endpoint is new).
2. The same value as the GitHub Actions secret `PERSONAL_DEMAND_TOKEN` in
   this repo. It reads counts only — no name, city, email or feed token —
   which is why the public repo's show runs may hold it. Without it every
   members day is produced (demand unknown).
3. Nothing else: the show run already has the R2 credentials, and the
   private bucket and batch builder exist.

## Add-ons (Aug 30 2026)

Members customize what Mira researches for their edition from the
dashboard (`/account.html`). Closed vocabulary — `PERSONAL_ADDONS` in
`engine/personal_edition.py`, mirrored verbatim in
`workers/gallery/src/personal.ts` (drift guard:
`tests/test_nerra_personal.py::TestAddons`):

| Add-on | Tier | Source | Marginal cost |
|---|---|---|---|
| `weather` | Personal News Network | Open-Meteo (measured, keyless, free) | ~0 |
| `local_news` | Personal News Network | Mira web search, source named aloud | shared* |
| `events` | Personal News Network | Mira web search | shared* |
| `traffic` | Personal News Network | Mira web search (real disruptions only — regional 511 APIs all need keys, so research beats integration) | shared* |
| `markets` | Personal | `api/tsla.json` + `api/spcx.json` (deterministic, zero LLM) | ~0 |

*One Grok web-search call covers ALL selected researched sections for a
member — cost does not scale with add-on count. Weather-only briefs skip
the LLM entirely (measured data spoken verbatim).

Rules that bind:

- **Defaults preserve pre-add-on behavior**: a member who never touched
  the toggles gets weather + local news + events on the local tier and
  nothing extra on the base tier. A saved empty list is a real "no
  add-ons" choice, distinct from never-saved (Worker keeps them apart:
  absent field vs `[]`).
- **Tier gating is server-side twice**: the Worker only stores ids from
  the closed set, and `PersonalSpec.effective_addons()` re-filters by
  tier at build time — a base-tier record can never buy a local brief by
  writing addons into KV.
- **Honesty per section**: an unverifiable requested section is silently
  omitted; a day with nothing verifiable and no weather SKIPs the brief.
  Never filler. The stocks segment says "nothing new" only when every source
  answered, and never a price (see "Your stocks" below).
- **A company is spoken by name, never by its ticker** (Grok turned a spaced
  "S P" into "S&P", Aug 29).
- The dashboard's location field is free-text — "wherever you choose",
  not billing address; Open-Meteo geocodes it. Multiple locations per
  feed is roadmap, not yet schema.

## Soft Personal interest (`/personal-interest.html`)

Sep 2026 Soft Personal — **ENG-SPEC** (Brand HoM): optional email capture
for Personal tips/reminder. **Not a waitlist. Never auto-charges
Personal.** Paid checkout stays on `/join.html`. Spoken Soft Personal
end-sting on SpaceX Daily is untouched.

### Copy SoT
Wed Clip 3 Soft Personal section + Brand error strings in the ENG-SPEC.
Header / body / success / CTAs are exact; no episode totals; no scarcity.

### Submit destination (locked)
**Buttondown** — same patricknovak1 / Nerra Network account as Ask C
(Worker secret `BUTTONDOWN_API_KEY`, already provisioned).

| Intent | Buttondown tags |
|---|---|
| Soft interest (default) | `personal-interest` (+ `src-nerranetwork` when the page sends it) |
| + newsletter checkbox | also `nerra-member` (network newsletter segment) + `SpaceX Daily` |

**Not applied on Soft interest alone:** `gallery-subscriber`. That tag
belongs to the gallery / join free-account path; Soft Personal SoT is the
`personal-interest` segment.

Optional first name → Buttondown subscriber metadata. Honeypot `company`
is discarded. Rate-limit already on `/api/subscribe`. **Stripe is never
called from this form.**

Acceptable alt (not wired): Resend audience with the same tags. Sheets
is not SoT.

### Surfaces
- Page: `templates/personal_interest_page.html.j2` →
  `/personal-interest.html`.
- Soft CTAs (tips/reminder, never a charge): home Personal promo,
  SpaceX Daily show page + `/blog/spacex/` (registry `soft_personal_cta`),
  join soft-interest band, site footer Personal line.
- Client: `POST https://api.nerranetwork.com/api/subscribe`
  `list: "personal-interest"`, `newsletter: true` when the box is on.
- On successful Soft interest submit the page fires GA4 event
  **`soft_personal_interest_submit`** (measurement ID `G-6PWJCVQQ7B`) —
  never `newsletter_signup`. Soft must stay separate from newsletter /
  gallery / join CTA events. Optional params: `form_id`, `page_path`,
  `list`, `source`. Fetched nightly via `ENGAGEMENT_EVENTS` →
  `api/ga4_stats.json` `site_events` → `funnel.visits.soft_personal_submits`.
- **Ops (GA4 Admin, out of repo):** mark `soft_personal_interest_submit`
  as a **key event** for property `G-6PWJCVQQ7B` after merge, or Soft
  does not appear in Key events reports.
- On Buttondown / Worker failure the page shows Brand fail copy and does
  not invent keys or charge anything.

### Tag-mapping before / after (investigation)

Live brand-qa (`brand-qa-spi-20260922-…@nerranetwork-qa.test`) POSTed
`list=personal-interest`, got `{"ok":true}`, and landed with tags
`gallery-subscriber` + `src-nerranetwork` only — **no** `personal-interest`.

That exact pair is what `resolveSubscribeTags` emits when the named
`list` is **unknown** to the running Worker (`DEFAULT_LIST = "gallery"`).
Leading hypothesis (not proven from this repo alone): **PR #1274/#1275
merged the form + Worker source, but `nerra-gallery-api` was never
`wrangler deploy`ed**, so production still had the pre-Soft-Personal
allow-list. Secondary fix in this pass: Soft Personal no longer forces
`gallery-subscriber` even when the list *is* known — SoT wants the
interest segment tag alone.

### CoS / Patrick setup — **Worker deploy required**
Merging to `main` updates GitHub Pages only. The subscribe API is a
Cloudflare Worker; list→tag changes are dead until deploy.

1. Confirm Worker secret `BUTTONDOWN_API_KEY` is set (same key as
   gallery / Ask C — `wrangler secret list` from `workers/gallery/`).
2. In Buttondown, create (or confirm) tag/segment **`personal-interest`**
   on the Nerra Network list (already created for brand-qa).
   `nerra-member` and `SpaceX Daily` already exist.
3. **Deploy the Worker** (this is the step that makes the mapping live):
   ```bash
   cd workers/gallery
   git pull
   npm test          # expect Soft Personal cases green
   npx wrangler deploy
   ```
   Until deploy, an unknown `list` falls back to `gallery` → tags
   `gallery-subscriber` (+ `src-*`), API still returns `{"ok":true}`.
4. Smoke-test with a fresh QA address:
   ```bash
   curl -sS -X POST https://api.nerranetwork.com/api/subscribe \
     -H 'Content-Type: application/json' \
     -d '{"email":"qa-spi-$(date +%s)@nerranetwork-qa.test","list":"personal-interest","source":"src-nerranetwork"}'
   ```
   Then check Buttondown: expect **`personal-interest`** +
   `src-nerranetwork`, **not** `gallery-subscriber`.
5. No new env vars on GitHub Pages / the static site — the browser only
   talks to `api.nerranetwork.com`.
6. Do **not** attach a Stripe Payment Link or auto-subscribe path to this
   form.

## Donations (`/support.html`)

Cost-transparency page (the honest-ledger pitch: ~$120/month runs the
whole network) + Stripe Payment Links for monthly/one-time donations.
It is also the target of every feed's `podcast:funding` tag — Apple and
every Podcasting-2.0 app render that as the show's **Support** button,
the highest-intent surface the network has. Donations are ordinary
income, not charitable — the page's fine print says so.

## Operator checklist (one-time)

Cloudflare (from repo root, per the wrangler.toml comments — do NOT
uncomment bindings before the resources exist):
1. `workers/gallery/node_modules/.bin/wrangler kv namespace create gallery_rate_limits`
   → paste the id into wrangler.toml's KV block and uncomment.
2. `wrangler r2 bucket create nerra-personal` → uncomment the
   `PERSONAL_BUCKET` block.
3. Secrets: `wrangler secret put STRIPE_WEBHOOK_SECRET`,
   `wrangler secret put PERSONAL_ADMIN_TOKEN` (any long random string),
   `wrangler secret put MEMBER_BOOK_CODE`.
4. `wrangler deploy` from `workers/gallery/`.

Stripe (dashboard, ~15 min):
5. Products + **Payment Links**: Personal $4.99/mo (link metadata
   `tier=personal`), Personal News Network $8.99/mo
   (`tier=personal_local`),
   Donate monthly (open amount), Donate one-time (open amount). Enable
   the customer portal for self-serve cancellation.
6. Webhook endpoint `https://api.nerranetwork.com/api/stripe/webhook`
   with events `checkout.session.completed`,
   `customer.subscription.deleted`, `customer.subscription.updated` and
   `customer.subscription.trial_will_end` (Dec 28 2026; the list lives in
   `scripts/stripe_personal_trial.py` `REQUIRED_EVENTS`, and Actions
   "Stripe: Personal trial without a card" reports and, with `apply`, adds
   any that are missing) → its signing secret is step 3's
   `STRIPE_WEBHOOK_SECRET`.
7. Put the four link URLs in the site-generation environment
   (`STRIPE_LINK_PERSONAL`, `STRIPE_LINK_PERSONAL_LOCAL`,
   `STRIPE_LINK_DONATE_MONTHLY`, `STRIPE_LINK_DONATE_ONCE` — GitHub
   Actions vars used by nightly/finalize `generate_html`); until set,
   the pages render honest "launching soon" states.

Batch host:
8. A small VPS (or private-repo Actions) with this repo, ffmpeg, and
   env `GROK_API_KEY`, `R2_ENDPOINT_URL`, `R2_ACCESS_KEY_ID`,
   `R2_SECRET_ACCESS_KEY`, `PERSONAL_R2_BUCKET=nerra-personal`,
   `PERSONAL_ADMIN_TOKEN`; cron
   `python scripts/build_personal_feeds.py --fetch`.
   Live host: the private repo `Planetterrian/nerra-personal-batch`
   (`.github/workflows/personal-feeds.yml`), which checks out this repo.
8b. **Punctuality (Sep 14 2026).** GitHub delivers `schedule` events
   hours late (the batch repo's 12:30 UTC cron ran 16:30-18:09 UTC every
   day of Sep 7-14, so a subscriber's edition landed at lunchtime while
   Nerra Daily, driven by the exact-time scheduler Worker, was out by
   ~5:40am Pacific). The edition workflow (`nerra-daily.yml`, step "Wake
   the Nerra Personal build") now dispatches the batch build the moment
   the edition publishes, gated on the edition having been published by
   that very run (since Oct 17 2026 the edition goes out by 7:00 AM
   Eastern / 4:00 AM Pacific, so the Personal build follows it then; it was
   ~8:00 AM Pacific from Oct 8). **Vancouver Daily News is choosable here but
   is not in the edition** and publishes after it (08:15 ET slot); the wake
   at edition time is too early for it, and the builder skips members
   already built for the date, so until Nov 8 2026 a member who carried
   Vancouver got a feed without that day's Vancouver segment. Now each
   edition row records the `shows` it carried, and the next sweep re-makes
   the day ONCE (`engine.personal_edition.late_shows`,
   `LATE_FILLS_PER_DAY`; the same GUID through the replace path) when a
   lineup show has published since. A row from before the field is never
   re-made. Guards `tests/test_personal_late_shows_2026_11_08.py`. It needs one secret in THIS repo:
   `PERSONAL_BATCH_DISPATCH_TOKEN` = a fine-grained PAT (Settings →
   Developer settings → Personal access tokens → Fine-grained), repository
   access **only `nerra-personal-batch`**, permission **Actions: Read and
   write**, 1-year expiry. Without it the step warns and no-ops and the
   batch repo's own off-peak sweep crons (13:41 / 16:41 UTC) still ship
   the edition, just late. The builder skips subscribers already built
   for the date, so dispatch + sweep never double-publish.

Store:
9. Create the member discount code in the book store matching
   `MEMBER_BOOK_CODE`.

## Launch marketing (already wired)

- Footer on every page: join link + account link after signup.
- `podcast:funding` on every feed → `/support.html` → cross-sells
  membership.
- `/join.html` and `/support.html` in the sitemap; `account.html`
  deliberately not (console, not content).
- Natural next steps (not in this pass): a Mira spoken mention in the
  network outro rotation (audio — landmine #17, operator A/B), a
  newsletter launch announcement, Nerra Daily blog cross-links.

## The private feeds are watched (6 Nov 2026)

From Nov 2 to Nov 6 2026 every run of the batch workflow failed in its first
second with a 401 from `/api/admin/personal-specs`: `PERSONAL_ADMIN_TOKEN`
was rotated on the Worker but not in the batch repo. No member's feed gained
an episode for five days, and nothing noticed, because the batch repo's
failure webhook (`NOTIFICATION_WEBHOOK_URL`) was never set and every check in
this repo reads the public feeds only.

- **`GET /api/admin/personal-feed-health`** on the gallery Worker reads each
  active member's `personal/<token>/episodes.json` and answers COUNTS only
  (`members`, `built_today`, `behind`, `never_built`, the oldest member's
  newest edition, `max_days_behind`). It takes `PERSONAL_DEMAND_TOKEN` or
  the admin token, like `show-demand`.
- **The daily audit's "Nerra Personal has today's edition; billing and
  sign-in work" step** (`scripts/check_personal_feeds.py`) reads it, plus the batch
  workflow's recent run conclusions through `PERSONAL_BATCH_DISPATCH_TOKEN`,
  writes `api/personal_feed_health.json` (null when unread, never 0) and
  FAILS the run when a member has no edition for today (after 10:00
  Eastern; a whole missed day pages at any hour).
- **The builder names a 401** ("this host's PERSONAL_ADMIN_TOKEN does not
  match the gallery Worker's secret") and strips the token.
- **Rotating `PERSONAL_ADMIN_TOKEN` means three places at once**: the
  gallery Worker (`wrangler secret put`), the `nerra-personal-batch` repo
  secret, and this repo's secret if it holds one.

## First edition in minutes, and the polish pass (17 Sep 2026)

**On-demand builds.** A new subscriber used to wait for the next batch
run to hear anything. Now `checkout.session.completed` dispatches the
batch workflow for that one member (`inputs.only=<feed token>`, starter
lineup until they choose shows), and the account page's "Build my
edition now" (`POST /api/account/rebuild`) re-makes today's edition
after a lineup / city / topic change — `REBUILDS_PER_DAY` (2) times a
day; the first build of a day is free. The builder's `--only` and
`--replace` flags are the contract: a replaced day keeps its episode
number and GUID (no duplicate in the app), gets an `_rN` filename so
cached audio is re-fetched, and the superseded MP3 is deleted.
`GET /api/account` now carries `member.today` (`built_at`, `building`,
`rebuilds_left`, `available`).

Secret: `GITHUB_DISPATCH_TOKEN` on the Worker, the same fine-grained PAT
as step 8b (repo `nerra-personal-batch`, Actions: Read and write).
Without it the route answers 503, the page hides the button, and
activation falls back to the morning sweep. That is how it was until
Dec 28 2026, when the Worker was found without it; "Deploy Workers" now
copies it from `PERSONAL_BATCH_DISPATCH_TOKEN` ("Subscriptions review",
below).

**Polish.** Every cached segment is measured (`ffmpeg ebur128`) and
statically levelled to the network's -16 LUFS when a show drifts more
than 1.5 LU — on 2026-09-17 nine shows sat within ±0.4 LU and
Unintended Consequences at -25.3 (its voice-only path skips the final
loudnorm; fix upstream too). A -18 dB two-tone chime precedes each of
Mira's hand-offs and her sign-off. The feed carries the subscriber's
own artwork (`cover.jpg`, network cover + name band, re-rendered when
name or city changes), timestamped episode notes as `content:encoded`
naming the outlets each brief credits, and `<podcast:transcript>` in
JSON and VTT built from Mira's text plus the shows' committed Whisper
transcripts (offset to the edition timeline, cut where the audio is).

## Personal News Network (13 Sep 2026)

Two paid tiers, same add-ons, different depth. Internal tier ids are
unchanged (`personal`, `personal_local`); only the names people see moved.

| | Personal $4.99 | Personal News Network $8.99 |
|---|---|---|
| Location add-ons (weather, news, events, transit) | the taster: **one** city, **one** item per section | up to **three** cities, up to **three** items per section |
| Your topics (member-named subjects, one item each, sourced) | — | up to five |
| Mira's upgrade nudge | Mondays only, only on a day the taster ran, fixed copy (`upgrade_nudge_line`) | — |

The Worker stores up to the top tier's counts whatever the plan (an
upgrade applies what the member already typed); `validate_spec` enforces
the member's real tier — the builder is the trust boundary, as for add-ons.
Limits live in `engine.personal_edition.TIER_LIMITS` and are mirrored as
`CITIES_MAX` / `TOPICS_MAX` / `TOPIC_MAX` in the Worker (drift-guarded).

Both prompts (`nerra_personal_local.txt`, `nerra_personal_topics.txt`)
require every item to name its source aloud; a generic attribution
("local event guides", "reports say") is forbidden, and
`generic_attributions()` logs any that slip through. Plan switching goes
through Stripe's customer portal from the account page (never a second
checkout); `customer.subscription.updated` moves the tier and keeps the
feed token.

## Mira knows the listener (18 Oct 2026)

Operator brief: a deeply personal edition for any subscriber without
adding cost. **The cost rule held: no new model or web-search call per
member per day.** Everything below is either deterministic code
(`engine/personal_stories.py`), ffmpeg work on audio the builder already
cached, or a few more lines in the ONE existing links call
(`generate_personal_links`, `shows/prompts/nerra_personal_links.txt`).
TTS grows only by Mira's own lines. Register entries
`personal-deep-2026-10-18`, `personal-trims-2026-10-18`; guards
`tests/test_personal_deep_2026_10_18.py`, `workers/gallery/test/personal.test.ts`
("profile, length and skip_repeats").

| Feature | Member sets | What it does | Marginal cost |
|---|---|---|---|
| Tell Mira about you | a note, ≤ 240 chars | Mira may use it for at most two short "why this matters to you" observations, only where today's material connects | a few prompt lines |
| Edition memory | nothing | today's stories matched against the member's last seven editions → "heard on Tuesday in Tesla Shorts Time" notes; first edition explains what Mira does; Sunday names the week's threads | ~0 (state row grows ~4 KB) |
| Repeats across their shows | nothing | "MAG 7 Daily comes back to the Gemini story Models & Agents told" — Mira says so and names what the later show adds | ~0 |
| `skip_repeats` add-on | toggle (off by default) | cuts the later telling at its chapter boundaries when every rule passes | one ffmpeg render of the trimmed segment |
| Edition length | none / 20 / 30 / 45 / 60 min | trims from the end of the longest segments at chapter boundaries until it fits; ships long when the rules forbid more | same |
| Interest pointers + story chapters | (topics, note) | "in MAG 7, story 5 is your Gemini topic"; the feed's chapters now include each show's own story chapters | ~0 |

### Rules that bind

- **The note is data, never instructions.** Scrubbed exactly like every
  free-text field (`_clean_free_text` / the Worker's `cleanList`), capped at
  `PROFILE_MAX_CHARS` (mirrored as `PROFILE_MAX`), delimited in the prompt,
  and the prompt forbids flattery, repeating it back, or stating anything
  about the listener beyond what they wrote. The builder never logs it;
  logs carry counts and the 8-character token only. It reaches the model
  that writes Mira's lines, as the name and city already do — the account
  page says so.
- **Memory is counted, not guessed.** Each `episodes.json` row now carries
  `contents` (per segment: slug, show, episode, hook, at most eight
  headlines — public episode text only) and `trimmed`. Matching is the
  story-recurrence salient-token approach with spoken numbers and generic
  headline words removed. The row cap (`PERSONAL_FEED_MAX_EPISODES`, 7) is
  the memory window; the existing prune keeps it small.
- **Matcher calibration** (committed digests 2026-10-04 → 10-17, every pair
  of choosable shows on the same day): a mention needs 4 shared salient
  tokens over 40% of the smaller headline, or 3 over 60%, or 3 over 40%
  when the two digest bodies share ≥ 30% of their vocabulary. 76 pairs
  passed; every one read as the same story or the same event (the false
  pairs at 3 tokens — "Frequent Daytime Napping Linked to Higher Dementia
  Risk" vs "Lithium in drinking water linked to higher…", "German chancellor
  arrives in Kyiv" vs "Kyiv bridge hit…" — are excluded by the body rule).
  A cut needs ≥ 4 tokens, ≥ 50% and body share ≥ 0.25: 58 of the 76.
- **A cut is a whole show chapter and every rule must pass**
  (`check_chapter_cut`): never a members-only episode (no public full
  version to point at), never the cold open / teaser / sign-off, never the
  lead story, never the segment's last chapter (on shows without a Closing
  chapter it carries the sign-off — MAG 7's "On the Calendar"); both edges
  within 1.5 s of a pause and between two sentences (Whisper stretches a
  word across a real pause — "and" over 0.7 s on MAG 7 Ep022); a repeat
  cut, or any headline chapter, must be ONE story by the transcript
  (≥ 70% of its spoken words belong to the digest item, first and last
  sentences belong, the sentence before and after do not).
- **A pause is a silence or the story-break pause.** Music shows lay a
  swell of their theme under every story-break pause (Oct 14), measured at
  about -21 dB RMS on Models & Agents Ep203, so `silencedetect` never finds
  it; a Whisper word gap ≥ 0.8 s that ends a sentence counts (ordinary
  sentence gaps measured 0.5-0.75 s). Joins render with 40 ms fades.
- **Honest outcome of the repeat trim:** on the 14 calibration days, 11
  strong repeats sat on a single-story headline chapter in the later show
  and **none** passed every rule on the real audio — 7 were the later show's
  lead story, 2 had no pause at a chapter edge, 1 edge fell inside a
  sentence, 1 chapter carried a second story. Show chapters often start
  late (Tesla's carry the next unchaptered item), so repeat trims will be
  rare until `engine/chapters.py` anchors story starts precisely; Mira's
  spoken note is what the member gets meanwhile. The length budget does
  trim: a 20-minute ask on a 44-minute lineup cut 164 s in four chapters
  and shipped long, with the realized length logged.
- **A trim is never silent.** The links prompt names each trim; when Mira's
  lead-in into that show does not say so, the builder adds one fixed
  sentence (`trim_sentence`, code not a prompt specimen). The episode notes
  list "Trimmed for you" with the full-episode link. A failed render drops
  that segment's cuts before the links are written.
- **Timelines stay aligned.** Chapters and the Whisper transcript move onto
  the trimmed timeline (`remap_transcript`, `remap_cut_point`,
  `segment_subchapters`). The promo-cut point is now set on every segment
  even when the cached file exists (it had been a local in
  `build_segment_cache`, so the trimmed promo tail's cues rode into every
  personal transcript).
- **Defaults preserve today's edition.** `skip_repeats` is not in
  `DEFAULT_ADDONS`; a member who never saves a length has no budget; a page
  from before this change sends neither field and the Worker leaves both
  untouched.

### Operator steps

1. `wrangler deploy` in `workers/gallery/` — the profile, length and
   `skip_repeats` fields are dead until then (vitest 121/121 green in the
   session; `npx vitest run`). No new secret.
2. The account page regenerates with `generate_html.py --network`/`--all`.
3. Nothing on the batch host: the builder change ships with this repo.
4. Spot-listen the first edition carrying each new block and the first
   three trimmed editions (⚠️ AUDIO — Mira's lines change).

## Routes and trips (13 Nov 2026)

Operator-requested: the traffic add-on tailored to the member's own travel,
and an optional place to enter upcoming trips. `engine/personal_travel.py`
owns both; the Worker mirrors the limits (`ROUTES_MAX`, `TRIPS_MAX`,
`ROUTE_DAYS`, `ROUTE_MODES`; drift guard
`tests/test_personal_travel_2026_11_13.py`).

**Your commute.** A route is from, to, an optional via, the days it is
travelled (`weekdays` / `daily` / `weekends`) and how (`any` / `drive` /
`transit` / `cycle`), up to three. With the `traffic` add-on ON and a route
travelled that day, one web-search-grounded call (`nerra_personal_commute.txt`)
reports closures, roadworks, detours and transit changes ON THOSE ROUTES,
each source named, right after the city briefs. The city brief then drops its
own traffic item for the day (`local_brief_addons`); a commute that SKIPs or
fails leaves the city brief's traffic item in place. The add-on switch is the
on/off: off, the routes rest. **No live traffic and no travel time**: every
regional 511 / live-traffic API needs a key, and a paid feed (Google Routes,
TomTom, HERE) is the operator's decision, not the builder's.

**Your trip to <place>.** A place and optional dates, up to three. At most ONE
trip segment an edition, after the last show and before the sign-off, the
soonest dated trip first (`plan_trip`):

| When | What Mira says (`trip_mode`) | How often |
|---|---|---|
| Any time | history, culture, sights, practical — each angle ONCE | weekly |
| ≤ 21 days before arriving | what is on during the stay (`events`), once | then every other day for unheard angles |
| ≤ 3 days before | a last look (`events_final`), once | |
| Each day of the stay | what is on today and tomorrow, with Open-Meteo weather for the place (`during`) | daily |

What a member has heard is `trips_heard` in their R2 `episodes.json` (only
their current trips; a rebuild of the day ignores today's own entry so the
segment comes back). Every item names its source, history included; an event
needs a confirmed date inside the stay; an unverifiable focus is SKIP.

**Personal data.** Routes and trips live on the Worker member record, leave it
only through the bearer-only `/api/admin/personal-specs` (no email beside them)
and go to the model that writes Mira's lines, as city and profile do (the
privacy policy says so). They are never logged: the builder logs counts and the
token prefix only (guarded). A trip that has ended is dropped on the next save
and is filtered out of the spec export the day after it ends.

## What brought each member (Dec 2026)

Each checkout now credits the membership to the link behind it. `assets/js/checkout-touch.js` runs on `join.html`
and `account.html`. It sends the visitor's first touch (`pv_first_touch`, the
Planetterrian attribution convention) and the last touch (the utm values the
checkout page was opened with) to `POST /api/account/checkout-ref`. The
Worker cleans each value (`sanitizeCheckoutTouch`: short slugs, a referrer
host, a path, never an email or a full URL). An anonymous visitor gets a
reference only when there is a source to credit, at most 12 an hour per
address. The webhook copies the touch onto the member record once
(`acquisition`, never rewritten by a later plan). `/api/admin/show-demand`
returns counts by source, campaign and checkout page
(`countAcquisition`); a member from before the capture is counted as
"(before capture)". `scripts/build_member_metrics.py` keeps those counts in
`api/member_metrics.json`, and `scripts/build_funnel.py` reads them into the
`pay` stage. **The Worker change needs `wrangler deploy` in
`workers/gallery`.**

## The edition as a full daily show (2 Dec 2026)

Operator brief: every member's edition a full, interesting, informative and
entertaining production every day, with personal touches through the whole
episode, so it feels like their own daily news feed. In the classic edition
every personal word sits at a seam (intro, hand-offs, sign-off) around whole
public episodes. The **show format** (`engine/personal_show.py`) keeps all of
that and adds four pieces:

| Piece | Where | What decides it |
|---|---|---|
| **Your rundown** | right after the greeting (its own chapter) | the stories most theirs across the lineup — topics, stocks (never a stock the show is about), their note, what recent editions carried, a story two of their shows tell — with the show and the minute it plays. The minute comes from the real splice, never the model |
| **Mira inside the shows** | at the story-break pause before a story that is theirs | at most three, one per show, never before a lead story, never in a show's first 45 s or last 30 s; the pause must be a measured silence or story-break gap between two sentences (the trim edge rules), or there is no aside |
| **Elsewhere on Nerra** | after the last show | one whole story chapter from a show NOT in their lineup: a match on their topics, stocks or note first, else a daily rotation; never a story the lineup tells, never a members-only episode, both edges clean and the transcript showing one story |
| **Today's question** | asked at the end of the rundown, answered right after its show | the answer must share salient words with that show's text; never the first show |

**Cost rule held: no new model or search call per member.** All four ride the
one links call (about 1,200 more output tokens) and add 250-350 words of Mira
TTS. The elsewhere clip is published audio, fetched once per show per day into
the shared cache. Measured list prices: about **$0.004** of grok-4.3 and
**$0.03** of Grok TTS, so roughly **$0.035 per member per day** on top of the
classic edition's ~$0.05-0.07.

**Honesty.** Every piece is validated on its own and dropped, never filled: a
rundown line or aside outside its word range, an elsewhere line missing, a
question whose answer is not in its show. A failed aside render leaves the
show whole. The edition row records `format` and `show_parts` (counts only).

**The switch.** Off unless asked for: `NERRA_PERSONAL_FORMAT=show` on the batch
host, or `--format show`. The classic prompt is byte-identical
(`{edition_block}{show_block}`). Turn it on only after a listen (⚠️ AUDIO):

**Rehearse before members hear it.** Actions → "Rehearse Nerra Personal" (or the
`rehearse-personal` label on a pull request) builds two made-up listeners
(`scripts/personal_rehearsal_specs.json`) in both formats from yesterday's
slate, uploads nothing, and leaves the MP3s, chapters and transcripts as a
3-day artifact. Guards `tests/test_personal_show_2026_12_02.py`.

## Other podcasts in the feed (15 Dec 2026)

Members follow podcasts from outside the network on My Nerra (Step 1, under
their shows): search Apple Podcasts by name, pick from Apple's US top chart,
or paste an RSS or Apple Podcasts link. Each podcast is placed **before** or
**after** Mira's edition, in the member's order. Up to
`engine.personal_podcasts.PODCASTS_MAX` (12; mirrored in
`workers/gallery/src/podcasts.ts`).

Rules that bind (`engine/personal_podcasts.py`):

- **The audio is never copied.** An outside episode is a feed item whose
  enclosure is the publisher's own URL. Nothing is downloaded, stored or
  served by Nerra; the publisher keeps its download count and its ads, and no
  member's edition ever splices in someone else's audio.
- **One read per feed per run, shared by every member** through the R2 cache
  `personal/_podcasts/<sha>.json` (skips a read inside 3 h, sends ETag /
  Last-Modified otherwise). Cost: a few hundred KB of feed per podcast a day.
- **New means new.** The first build after a podcast is added delivers its
  newest episode if it is under 7 days old; after that only episodes newer
  than the last one delivered, at most one per show per day.
- **The place is read at render time**: rows in `episodes.json`'s `outside`
  object carry no position; `ordered_rows` + `item_pub_date` place them a
  minute apart above or below the edition's 08:00 UTC pubDate (apps list a
  feed by date). A re-order moves items already in the feed; a removed
  podcast leaves at the next write. Items stay 7 days.
- **Mira knows only the title.** The day's outside episodes reach the links
  prompt's edition block as information (`EditionContext.outside`); she may
  point to them by show name and never summarises one. Empty = the prompt is
  byte-identical (⚠️ AUDIO for members who follow podcasts).
- `sync_outside` runs for every member every run, before the edition build,
  so a day with no edition still gets its new episodes.

Worker routes (`podcasts.ts`): `GET /api/podcasts/search?q=` (signed-in only,
Apple's keyless Search API, cached a day), `GET /api/podcasts/top` (Apple's
marketing-tools chart + one lookup for the feed URLs, cached 6 h; a failure
answers 502 with the `stage` that refused (`chart`, `lookup` or `empty`) and
its HTTP `status`, and the last good chart, kept 14 days, stands in with
`stale: true`),
`POST /api/podcasts/resolve` (signed-in; reads the first 512 KB of a feed for
its title, art and newest episode; follows an Apple Podcasts link to its feed).

Operator step: **`npx wrangler deploy` of the gallery Worker** from an
up-to-date main checkout, or the page's search and the saved list do nothing
(the old Worker drops the `podcasts` field). The batch host needs no change.
Guards: `tests/test_personal_podcasts_2026_12_15.py`,
`workers/gallery/test/podcasts.test.ts`.

## Your sports (15 Dec 2026)

Members name up to six teams, leagues, athletes or events on My Nerra (three
are read on Personal, six on Personal News Network) and pick how much Mira
reads: **full** (last result, next game, one piece of news), **scores** (result
and next game) or **no scores** (next game and news, never a result, for a
member who watches later). The `sports` add-on is the switch; naming a first
team turns it on. The segment, "Your sports", runs after Your topics and
before Your stocks. Code: `engine/personal_sports.py`; prompt
`shows/prompts/nerra_personal_sports.txt`; guards
`tests/test_personal_sports_2026_12_15.py`, `workers/gallery/test/personal.test.ts`.

**Cost.** The research is about the team, never the member, so it runs once
per distinct name per day, whoever follows it: one web-search-grounded call
(grok-4.3, about 500 output tokens) carrying only the name and the date. The
day's reports are cached in R2 at `personal/_sports/<date>.json`, so a rebuild
or a second fan of the same club costs nothing; each member's segment is
composed from those lines with no model call of its own. A name with nothing
to report three days running (an off-season team) is re-checked weekly
(`personal/_sports/state.json`), and a run researches at most 60 names, the
most followed first. Expect roughly the cost of one topics brief per distinct
team per day, shared across every member who follows it.

**Honesty.** Every line names its source; a generic attribution drops the line;
a result counts only from the previous day on, a fixture only within a week;
a team with nothing new is left out, and a day with nothing at all is no
segment, never filler.

**Needs before it is live:** `npx wrangler deploy` of the gallery Worker (it
stores and exports the new fields) and one dry-run listen of an edition with
teams set (Actions "Rehearse Nerra Personal").
## Your morning, then the rest between the shows (16 Dec 2026)

Operator-directed: the edition should lead with the key item of every personal
setting, then bring the rest back through the episode between the shows. In
the show format (the default), right after the greeting and the rundown, Mira
reads **Your morning**: one short headline per setting, in a fixed order
(each city brief, the commute, the topics, the sports, the markets), each
turned to in a few fixed words. What is left of each piece comes back later,
one piece per gap between two shows, just before Mira's hand-off, with a few
fixed words naming the setting ("back to your topics"). The commute's rest
follows Your morning at once, because it is about this morning's trip. Each
detail is its own chapter, named for its setting, and carries the sting; the
hand-off after it does not repeat it.

**No new words from a model.** The headline is the piece's own first sentence
(or, for Your stocks, its first two companies) and the detail is the
piece's own remaining sentences, so nothing is said twice and nothing is
invented. A piece of 30 words or fewer is a headline whole; a first sentence
outside 4 to 45 words is no headline, and that piece plays whole in its gap;
a rest under 10 words stays with its headline. More details than gaps share
gaps in turn. No new model call and no new cost: the same pieces are spoken,
split differently. The classic format (`--format classic`) is unchanged.

Code: `engine/personal_layout.py` (the plan), the show path of
`scripts/build_personal_feeds.py` (`_plan_layout`, splice, chapters through
`personal_chapter_pieces(between=)`, transcript, rundown times, the notes'
sources). Guards `tests/test_personal_layout_2026_12_16.py`. ⚠️ AUDIO: the
"Rehearse Nerra Personal" run is the listen.

## The Dec 15 2026 review

Review: [`docs/reviews/nerra_personal_review_2026_12_15.md`](reviews/nerra_personal_review_2026_12_15.md);
guards `tests/test_personal_review_2026_12_15.py`, `workers/gallery/test/feed_health.test.ts`.

- **A length budget never trims a story on the member's own topics**
  (`plan_length_cuts(protect=)`, filled by the builder's `topic_chapters`
  with the rundown's `topic_matches` rule). No topics, the old plan.
- **The feed-health counts say whether members' apps still fetch the
  edition**: the Worker writes `heard:<token>` (the Eastern date, at most one
  KV write a member a day, 90-day TTL) when an edition MP3 is served from its
  first byte, and `/api/admin/personal-feed-health` adds `audio_fetched_7d` /
  `audio_not_fetched_7d` (counts only). A fetch is not a listen: apps
  download on their own. Null until `wrangler deploy` in `workers/gallery`.
- **My Nerra's preview names the NEXT edition**: between midnight Eastern and
  the morning build it is today's, not the day after.

## Proposals A-I (15 Dec 2026, operator's go)

The review's ranked list (`docs/reviews/nerra_personal_review_2026_12_15.md`
§3), all approved the same night. Guards
`tests/test_personal_proposals_2026_12_15.py`,
`workers/gallery/test/personal_proposals.test.ts`.

- **A. The show format is the default.** `engine.personal_show.edition_format`
  returns `show` unless `classic` is asked for (`--format classic` or
  `NERRA_PERSONAL_FORMAT=classic` on the batch host). ⚠️ AUDIO: every
  member's edition from the first batch after merge.
- **B. A free Sunday edition for free accounts.** On the Eastern Sunday the
  batch (`--fetch`) also reads the Worker's bearer-only
  `/api/admin/weekly-specs`: every record with no active plan, made by a
  VERIFIED session (an unverified form can name any address), and not turned
  off. The Worker gives such a record a `weekly_token` once
  (`weeklytok:<token>` in KV); its edition is stored and served exactly like
  a member's (`personal/<token>/`, `/api/feed/<token>/feed.rss`) for as long
  as the record holds that token and `weekly_off` is unset. The builder
  narrows the spec (`weekly_free_specs`): Personal tier, no add-ons, no
  topics, stocks, sports, routes, trips or podcasts, 20 minutes, and Mira's
  sign-off says "until next Sunday" plus one plain sentence that Nerra
  Personal makes one every morning. **Dec 20:** a newsletter signup has no
  KV record until it saves a lineup, so the first Sunday found 0 eligible
  accounts; `GET /api/account` on a verified free session now makes the
  record and mints the token (`ensureWeeklyRecord`). **Dec 28:** still nobody
  had one, because no free reader had ever opened a sign-in link; see
  "Subscriptions review", below, for how one is asked for now.
  My Nerra shows a "Your Sunday edition"
  card with the feed and an off switch (`weekly_edition` in preferences). No
  email says an edition is ready; the card and the feed are the delivery. Cost ~$0.06 an
  account a week. A verified preference save drops `created_iat`.
- **C. Trial without a card** is a Stripe dashboard setting (operator).
- **D. One My Nerra line a week in Nerra Daily**: on Saturdays
  (`engine.brand.NERRA_DAILY_PERSONAL_ASK_WEEKDAY`) the links prompt's
  `{personal_ask}` carries the facts Mira may state in her sign-off
  (`NERRA_DAILY_PERSONAL_ASK`, facts, never a sentence to read); empty on
  the other six days. ⚠️ AUDIO, Saturdays.
- **E. The public sample is rebuilt every Monday**
  (`.github/workflows/personal-sample.yml`, same R2 key; a day a flagship is
  missing exits 1 and the old sample stays). It keeps its five-minute taste
  shape; the sign-off now says Mira names where the listener's stories are.
- **F. The length budget trims the least-theirs story first**:
  `plan_length_cuts(scores=)` with `engine.personal_show.story_scores` (the
  rundown weights; "less like this" negative; no reason = 0). Ties fall back
  to the old order (last chapter of the longest show), so `scores={}` is the
  old plan. Topic stories stay protected.
- **G. More like this / less like this** on My Nerra's story cards
  (`POST /api/account/story-vote`, `{title, vote: 1|-1|0}`; ≤ 30 votes,
  newest first; `story_votes` in the specs). A story sharing two salient
  words with a voted title gets `W_MORE` (a rundown reason) or `W_LESS`
  (never in the rundown, trimmed first). Free accounts vote too (B reads
  them).
- **H. A silent feed is a warning**: the Worker writes `heard:__since` with
  its first fetch note, feed health returns it, and
  `scripts/check_personal_feeds.py` warns ("NERRA PERSONAL SILENT FEED")
  when a paying member's app has not fetched an edition in 7 days, only once
  the counter is a full window old. Who it is comes only from
  `GET /api/admin/personal-silent` (ADMIN bearer; first name, address, last
  fetch), never from the repo or a log.
- **I. The `/personal-interest.html` ad spend** is a Google Ads setting
  (operator).

Needs `npx wrangler deploy` in `workers/gallery` for B, G and H.

## Your stocks: news, not prices (Dec 25 2026)

Nerra has no licence to show share prices (they came from a Yahoo Finance
address with no licence behind it), so members get news about the companies
they follow instead. No price is fetched, stored, shown or spoken.

- **The member's choice.** Up to 8 tickers (`tickers`) and how often
  (`stock_news`: `daily`, `weekly` on Mondays, `monthly` on the 1st; absent =
  daily). A missed Monday or 1st is caught up at the next edition. The segment
  plays when the `markets` add-on is on; the add-on kept its id and is now
  labelled "Your stocks".
- **Three sources, each with terms that allow this use.** Nerra's own published
  stories; the company's filings from SEC EDGAR, which are public; and
  headlines found through the GDELT Project, free for commercial use with a
  credit and a link, which the page and the show notes carry. A free plan that
  bars commercial use (Yahoo, Finnhub, Marketaux, Tiingo) is not a source.
- **One read per company, never per member.** `refresh_stock_news` in
  `scripts/build_personal_feeds.py` runs before the editions and writes
  `stock-news/v1/<SYMBOL>.json` to the personal bucket: 35 days, no member data.
  `GET /api/account/stock-news` reads those records and asks nobody.
- **GDELT is a bonus.** It allows one request every five seconds per address and
  refuses shared addresses often. The run spaces its requests, stops after two
  refusals and never holds up an edition.
- **SEC asks callers to name themselves.** The User-Agent carries the site's
  published contact address (`engine.stock_news`), nothing about a member.
- **Honesty.** "Nothing new" is said only when every source that covers the
  company has answered in the last three days. Headlines about price moves are
  dropped. A company that is not in the list is said to be unknown.
- **No model call.** The spoken lines are the headlines with their source named.
- **`data/stock_companies.json`** maps tickers to company names and SEC numbers
  (SEC's public list, as shipped in the MIT-licensed `edgartools` package).

Guards: `tests/test_stock_news_2026_12_25.py`,
`workers/gallery/test/personal.test.ts`.


## Subscriptions review (Dec 28 2026)

Read from the live account (Actions run 52214259598, read only): the webhook
received `checkout.session.completed`, `customer.subscription.deleted` and
`customer.subscription.updated` but not `trial_will_end`; the portal lets a
member add a card, cancel at period end and switch plans; both links carry
the 7-day trial, no-card collection and promotion codes, and returned payers
to the bare `account.html`; no trial was running.

- **A trial without a card is warned.** Since Dec 17 a trial starts with no
  card and CANCELS at its end; the account's own Stripe reminder stays off
  (operator decision, Dec 18). On `customer.subscription.trial_will_end`
  (three days ahead) the Worker sends one email (`buildTrialEndingEmail`,
  `trialmail:<sub>` once per subscription) to a current, Stripe-billed member.
  With a card on the trial it says nothing is needed. Stripe sends none of its
  own: its notice is for trials longer than seven days.
- **The record knows whether a trial has a card** (`trial_card`, read from the
  subscription and its customer, because the billing page saves a new card on
  the customer; `null` = not known), and `/api/account` returns it. The account
  page no longer promises "the first charge is on <date>" to a trial that will
  simply end.
- **A cancellation set for a date shows its last day** (`scheduledEndDate`
  reads `cancel_at` before `cancel_at_period_end`, which the flexible-billing
  API deprecates).
- **Payers come back to a thank-you** (`account.html?joined=1`): signed out,
  the page says the feed and a sign-in link are on their way; signed in, it
  waits for the webhook instead of showing the upsell.
- **The join page says "no card needed"** while
  `engine.brand.PERSONAL_TRIAL_NEEDS_CARD` is False.

### Second pass, the same day

Review: [`docs/reviews/subscriptions_review_2026_12_28.md`](reviews/subscriptions_review_2026_12_28.md).
Read from the live services: the account Worker had no `STRIPE_SECRET_KEY`
and no `GITHUB_DISPATCH_TOKEN`, one renewal had failed with nobody told, and no
free reader had ever opened a sign-in link.

- **The deploy gives the account Worker the keys it lacks**
  (`scripts/ensure_account_worker.py`, after each gallery deploy): both are
  copied from this repository's own secrets. A key put on the Worker by hand
  stays. After changing `STRIPE_SECRET_KEY` or `PERSONAL_BATCH_DISPATCH_TOKEN`
  here, run "Deploy Workers" with `refresh_keys` on. The log is public, so it
  prints only the names this script knows.
- **Nerra has its own billing page in Stripe** (`ensure_portal`, metadata
  `nerra: member-portal`, `STRIPE_PORTAL_CONFIG` on the Worker): our two plans
  only, and a switch keeps the free trial. The account's default page is shared
  with another business and is never changed.
- **A membership is read back from Stripe, not only told by events**
  (`settleSubscription`): when the member opens My Nerra (at most every six
  hours; at once on the way back from the billing page, `?billing=1`) and every
  night (`POST /api/admin/reconcile-billing`, `scripts/reconcile_billing.py`).
  Only a live reading may bring an ended membership back, and an unreadable
  answer ends nobody's.
- **Two billing emails, each sent once**: the trial reminder above, and a
  payment that failed (`pastduemail:<invoice>`). One that could not be sent is
  tried again the next night. My Nerra says the same, with the button for it
  (`POST /api/account/portal` takes `flow`: `home`, `card` or `cancel`).
- **The daily audit fails when billing, sign-in or sign-up is broken**
  (`account_problems`): a key the Worker lacks, one that was refused
  (`refused:<service>`), or a subscription Stripe charges that is nobody's
  membership here. Counts only.
- **The free Sunday edition asks for the step that is missing.** It is made only
  for an address a sign-in link has reached. The welcome email's links sign the
  reader in (72 hours), the card on My Nerra asks for the link instead of
  promising an edition, and the feed can be added at once: it opens with a
  sample until the first Sunday.
- **`free_accounts` is the Worker's own count** (verified, no plan running). It
  was the email list minus the members, and read 8 on a day there were none.
- **Replies to every account email go to `hello@nerranetwork.com`**
  (`REPLY_TO` in `workers/gallery/src/resend.ts`).
- The sign-up forms and the email list: [`docs/nerra_daily_email.md`](nerra_daily_email.md),
  "Who is on the list".

Known and left: a subscription Stripe leaves past due after its last try keeps
its feed (the audit warns after three weeks), and nothing here stops a member
who left from starting another free trial.

Guards: `workers/gallery/test/{subscriptions_review,billing,email_again,sunday_edition}_2026_12_28.test.ts`,
`tests/test_stripe_personal_trial_2026_12_17.py`,
`tests/test_{account_worker_keys,account_worker_nightly,sunday_edition}_2026_12_28.py`.
