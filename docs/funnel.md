# Funnel instrumentation, the RU SpaceX pilot, and the Shorts motion A/B

*July 2026. Three connected pieces: a measurement layer, a pilot that
uses it, and an experiment it can score.*

---

## 1. Why the funnel could not be measured before

The July 18 2026 network audit concluded that the factory is world-class
(100% run success, ~90 episodes/week in five languages at ~$110-125/mo)
and the **funnel is the product gap**: ~3,900 downloads/30d and 3
newsletter subscribers.

The blocker was never missing analytics. All four systems were live:

| System | What it knew | What it could not say |
|---|---|---|
| YouTube Analytics | views, retention, subs per video | where those viewers went |
| OP3 | downloads per show | who they were |
| GA4 | sessions on the site | which video sent them |
| Buttondown | 3 subscribers | which surface earned them |

The blocker was that **no two of them shared a key**. Three concrete
causes, all fixed:

* `engine/video_metadata.py` hand-rolled `utm_campaign=ep45`. No show
  slug — every show's episode 45 collapsed into one GA4 campaign row.
* `engine/ru_dub.py` linked `https://nerranetwork.com` with **no UTM at
  all**. The network's highest-reach surface (@NerraRU Shorts, ~25,800
  views/30d against ~13,800 on the English channel) was invisible.
* Buttondown captured one undifferentiated `gallery-subscriber` tag, so
  a signup could never be traced back to anything.

## 2. `engine/funnel.py` — one module owns every funnel link

The same rule `engine/titles.py` established for titles: **never build a
funnel URL, campaign id, or capture tag anywhere else.**

The contract is two functions that must stay exact inverses:

```
build:  campaign_id("spacex", 45, channel="ru", kind="short")
        -> "nn-spacex-ru-short-ep045"
parse:  parse_campaign_id("nn-spacex-ru-short-ep045")
        -> Campaign(show="spacex", channel="ru", kind="short", episode=45)
```

Format: `nn-<show>-<channel>-<kind>-ep<NNN>[-<variant>]`. `-` is the
separator and can never appear inside a component (show slugs use
underscores; `_norm()` translates hyphens rather than dropping them, so
`models-agents` and `modelsagents` cannot collide). Placement rides in
`utm_content`, not the campaign, so one campaign aggregates a video's
whole surface area while still breaking down by description / comment.

If the two halves ever drift, **nothing breaks** — `api/funnel.json`
just reports zeros for the changed surfaces, which is exactly the
failure this layer exists to end. `tests/test_funnel.py` therefore
round-trips 1,152 generated shapes and asserts that each real publishing
surface (EN Short, EN long, RU dub, FR dub) emits a parseable campaign.

### Destinations

`funnel.destinations` in a show's YAML, keyed by channel with a
`default` fallback, resolved through `funnel.destination_for()`. Empty =
the show page, i.e. the pre-funnel behaviour. This is what lets @NerraRU
send viewers somewhere Russian while @NerraNetwork keeps its English
show page.

### The pipeline

```
scripts/fetch_youtube_analytics.py ─┐
scripts/fetch_op3_stats.py         ─┤
scripts/fetch_ga4_stats.py         ─┼─> scripts/build_funnel.py -> api/funnel.json
scripts/fetch_buttondown_stats.py  ─┘                              -> dashboard card
```

Nightly, in that order (the funnel joins the four fetches and the
dashboard reads the funnel — the same ordering bug the July 24 lake pass
found).

Two fetchers gained fields:

* **GA4** now pulls `sessionSource / sessionMedium / sessionCampaignName`,
  landing pages, and a `newsletter_signup` conversion report. Without the
  campaign dimension nothing on the site can be traced back to a video.
* **Buttondown** now pulls per-tag `subscriber_count` from `/v1/tags`.
  The total answers "how big is the list"; only the breakdown answers
  "which surface produced this subscriber".

### Honesty rules

A growth number that flatters is worse than none, so:

* Every stage carries `configured`. A missing input reports **null,
  never 0** — "we did not measure" and "it was zero" lead to opposite
  decisions. The dashboard card renders "not measured".
* Rates are **null until the denominator reaches 30**
  (`MIN_DENOMINATOR`). A 1-of-2 sample is not a 50% conversion rate.
* GA4 campaigns that do not parse as ours are **summed and reported**
  under `unattributed`, plus an `attribution_coverage_pct`, so the
  report shows how much of the picture it is missing rather than
  implying it sees everything.

### The site is not a funnel stage for video (Nov 3 2026)

The Short's job is written once (`engine/release_schedule.py`,
`docs/youtube_feedback_loop.md`, here). **EN**: the hook Short is the
trailer for a subscriber-fed long-form channel, scored on
`short_subs_per_1k_views_14d_en` and `long_d3_median_en_7d`, never on site
sessions. **RU / FR**: the Shorts feed is the product, scored on
`short_reach_d3_median_<ch>_7d` (`_ru_`, `_fr_`); the only ask is the
YouTube subscribe. Video → site sessions stay in this report as a
measured stage (the link still carries its campaign id), but no Short is
re-aimed to move them, and a Short experiment carries its channel's job
metric or it is not an experiment.

---

## 3. The RU SpaceX pilot

**Why this surface.** @NerraRU carries ~25,800 views/30d — more than the
English channel — and SpaceX's RU Shorts are its strongest performer.
Until now every one of those Shorts pointed at the bare English
homepage: maximum reach into a page its audience cannot read and that
asks nothing of them. Most reach, least to lose.

**One destination.** `ru/spacex.html`, generated by
`generate_ru_landing_page()` from `templates/ru_landing.html.j2`, driven
off `funnel.destinations.ru` so the page that gets BUILT and the URL
every description POINTS AT cannot drift apart (the slug/filename
landmine applied to the funnel; guarded by a test that resolves the
configured URL to a file on disk).

**One reason to give an email** *(retired 2026-11-03)*. «Хроника SpaceX» —
one Russian letter every Sunday: the week's episodes, the next launch
window, links to the audio. Three months on, the form had captured nobody
(`api/funnel.json pilots`: 5,966 views → 6 click sessions, captures null;
the `ru-spacex` tag never had a subscriber), while 89% of @NerraRU's views
came from the Shorts feed. The ask is now the one that audience can act on:
**Subscribe to @NerraRU** (`engine.video_metadata.channel_subscribe_url`)
and **add the Russian RSS to a podcast app**, plus one internal (no UTM)
link to `ru/index.html`. No form, no capture script, no conversion event;
the page is measured by engaged sessions. The site footer's
fifteen-English-show picker is still suppressed via `hide_footer_subscribe`
(default false, so no other page changed). Register:
`ru-spacex-pilot-2026-07-30` (MISS).

**The letter was actually sent** *(retired 2026-11-03)*.
`scripts/send_ru_spacex_weekly.py` stays for one release (module docstring
says so; `TestWeeklyLetter` pins its rules until both go);
`.github/workflows/ru-spacex-weekly.yml` is deleted. It composed entirely
from artifacts that already exist — `translations.ru` in the summaries file
and `api/spacex_launches.json`. Guards, in firing order: no API key -> clean
no-op; no Russian episodes in the window -> **no send** (an empty issue
spends the only attention this pilot has); already sent this ISO week ->
refused.

**Attribution.** The capture form posts `{email, list, source}` to the
existing Cloudflare Worker. `list` and `source` are **allow-listed
server-side** (`resolveSubscribeTags`) — the client names a list, the
server owns the tags, so nobody can add themselves or anyone else to an
arbitrary Buttondown segment. `source` comes from the page's own
`utm_source`, so a capture carries the channel that earned it. The
`ru-spacex` list deliberately does **not** include the English
"SpaceX Daily" tag.

**Also fixed on the way:** @NerraRU sits on a shorts-only tier for most
shows, so `long_url` was empty on nearly every run and the RU funnel
comment — added in July 2026 as the strongest placement after the
description — **posted nothing at all on most days**. It now falls back
to the show's Russian landing page.

### Operator setup

1. `wrangler deploy` in `workers/gallery/` (the subscribe endpoint gained
   the list/source parameters).
2. Confirm the `ru-spacex` tag exists in Buttondown (created on the first
   capture).
3. Set `GA4_SERVICE_ACCOUNT_JSON` if it is not already set — without it
   the click and visit stages stay `configured: false` forever.
4. Optional: mark `newsletter_signup` as a key event in GA4 so it appears
   in Google's own reports as well as ours.

---

## 4. The Shorts motion A/B

**The question.** Every Short the network ships is a Ken Burns pan over
stills. Nobody knows whether generated *motion* converts better.

**The design.** SpaceX publishes two Shorts a day. Short #1 stays
exactly as it ships today (stills, control); Short #2 renders over Grok
Imagine video clips (treatment). Same episode, same audio window logic,
same channel, same day — the confounders that would wreck a
between-episode or between-channel comparison (news cycle, upload time,
thumbnail luck, audience mix) apply equally to both arms.

**This is not the retired June 2026 pilot.** That was a *long-form*
experiment, switched off for cost (~1/3 clip success, ~$0.35/ep, and a
render that crowded the 40-minute pipeline timeout). `video_clips_enabled`
stays `false` everywhere. Three differences make this one safe:

1. **Scope** — a 35 s Short needs ~3 clips, not a 12-minute slideshow,
   and the clip step runs after the audio has already published, so an
   overrun costs a render, never an episode.
2. **A hard cost ceiling** — `shorts_ab_max_cost_usd`, checked *before*
   each request, so the experiment cannot drift into the ~$50/episode
   line item that got full Grok Video switched off.
3. **Honest fallback** — below `shorts_ab_min_clips` usable clips the
   Short ships as stills and is **recorded as stills**. A treatment arm
   quietly containing control episodes is worse than no experiment.

**Cost:** ~$1.05/episode on the treatment Short, ~$32/month. Real money
against a ~$110-125/mo network. **This experiment is meant to be read
and ended, not left running.**

**Reading it.** `scripts/build_shorts_ab_report.py` -> `api/shorts_ab.json`,
nightly. It refuses to compare until **both** arms reach 14 Shorts
(~2 weeks), reports a 95% confidence interval on the difference (Welch,
unequal variances) rather than a p-value — the decision is "is the effect
worth $32/month", which an interval answers directly — and says
`no_measurable_difference` when that interval contains zero. Shorts
published before the experiment carry no `variant` and are excluded
entirely rather than being treated as control.

**Deciding.** After ~14 episodes per arm, read
`comparisons.average_view_percentage` (retention is the strongest public
signal for a Short):

* `treatment_better` -> consider raising `shorts_ab_video_indexes`, or
  rolling motion out to the RU dubs where reach is highest.
* `control_better` or `no_measurable_difference` -> set
  `shorts_ab_enabled: false`. The answer is worth the $32 either way;
  paying it a second month is not.

---

## 5. The site's number becomes a number of readers (Nov 3 2026)

`api/ga4_stats.json` read 999 sessions in 28 days, 898 of them Direct; 492
landed on `/personal-interest.html` at a 98.8% bounce, one session per
user, 0.6-9.4 s a visit, in eight spikes (288 on Oct 15). The privacy
policy says "We run Google ads" and the page carries the Ads conversion
tag, but the ads' final URLs carried no campaign id, and Consent Mode
denies `ad_storage` by default — so every paid click arrived as Direct,
while `utm_*` survives whatever the consent state. Every site decision
since Sep 25 was read through that denominator.

**Paid links go through the one owner.** `engine.funnel` gained
`KIND_AD = "ad"`, `MEDIUM_CPC = "cpc"` and `SOURCE_GOOGLE_ADS =
"google_ads"`. An ad belongs to no show, and `campaign_id` coerces a
missing slug to `unknown`, so the shape is fixed:

```
nn-<product>-en-ad-ep<NNN>[-<ad_group>]
  product   one of AD_PRODUCTS: personal | network   (what the ad sells)
  ep<NNN>   the Ads account's campaign NUMBER
  ad_group  the ad-group slug, normalised like every variant
```

`ad_link("personal-interest.html", 1, "personal-tips")` builds the final
URL; `parse_campaign_id` is unchanged and stays the exact inverse. Every
link the operator places by hand gets its URL from the CLI:

```
python scripts/funnel_link.py ad   --campaign 1 --variant personal-tips --to personal-interest.html
python scripts/funnel_link.py post --show spacex --episode 150 --source x
python scripts/funnel_link.py parse "<any url>"      # what the funnel would read
```

The Worker allow-list (`workers/gallery/src/handlers.ts` `SOURCE_TAGS`)
and the client map (`assets/js/footer-subscribe.js` `UTM_SOURCE_TAGS`)
carry `src-google-ads`, so a signup that arrived from an ad is
attributable. An account made in the iPhone or iPad app carries `src-app`
(`engine.funnel.SOURCE_APP`, Dec 28 2026): the Worker sets it from the app's
`X-Nerra-Client` header, no link ever carries it, and it is deliberately not in
`SOURCES`, the vocabulary links are built from. **Operator:** set each Google Ads final URL to the CLI's
URL (`wrangler deploy` in `workers/gallery` for the tag); read the
campaign's placements for the spike days.

**Landing anomalies are excluded and printed.** `fetch_ga4_stats.py`
runs a second landing report (landing page x channel x device x country;
sessions, engagedSessions, averageSessionDuration; limit 300) ->
`landing_breakdown`, and `landing_anomalies` names the pages with >= 50
sessions and a bounce >= 95% or a mean engagement under 3 s, each row
carrying its mix. `totals.sessions_excluding_anomalies` and
`totals.anomaly_exclusion` ("492 sessions on 1 anomalous landing
excluded") sit beside the raw total. `build_funnel.py`'s visit stage
carries the same in `stages.visit.site`, flags an anomalous funnel
destination on its row and keeps it out of `totals.sessions`
(`sessions_raw` kept), and the dashboard's site headline leads with the
readers' count, the raw count beside it, the sentence and the anomaly
rows under it. `None` wherever the breakdown was not read — "999 raw,
anomalies unread" is never printed as 999 readers. The exclusion is a
judgement rule: it is never applied silently and never hidden.

**The email has a funnel row.** `stages.click.by_kind` counts sessions
and engaged sessions per campaign kind (`email`, `post`, `short`, `long`,
`ad`, ...), and `stages.click.email` is `{sessions_28d,
engaged_sessions_28d, campaigns, window_days}`. `_captures()` reads
`CONVERSION_EVENTS` only, so an ad click or an email click never counts
as a subscriber.

**Real-user vitals are events.** `assets/js/tracking.js` observes LCP,
CLS and INP with the browser's `PerformanceObserver` (no library) and
sends one `web_vital` event per metric per page when the page is hidden
(`name`, `rating` good / needs-improvement / poor, `page_type`,
`metric_value`). `web_vital` is in `ENGAGEMENT_EVENTS`; the `web_vitals`
report (`customEvent:name` x `customEvent:rating`) and
`web_vitals_summary` (good share per vital, null under 30 samples) feed
the Website card. **Operator:** register the event parameters `name` and
`rating` as event-scoped custom dimensions on the GA4 property; until
then the report reads `None`, never "no vitals".

Guards: `tests/test_funnel_denominator_2026_11_03.py`;
`tests/test_funnel.py::TestCampaignRoundTrip` covers every kind.

## Files

| Path | Role |
|---|---|
| `engine/funnel.py` | campaign ids, funnel URLs, capture tags — the only builder |
| `engine/shorts_ab.py` | variant assignment + treatment assets + fallbacks |
| `scripts/build_funnel.py` | joins the four datasets -> `api/funnel.json` |
| `scripts/build_shorts_ab_report.py` | scores the A/B -> `api/shorts_ab.json` |
| `scripts/send_ru_spacex_weekly.py` | «Хроника SpaceX» (retired 2026-11-03; one release) |
| `templates/ru_landing.html.j2` | the Russian landing page |
| `workers/gallery/src/handlers.ts` | `resolveSubscribeTags` (server-side allow-list) |
| `tests/test_funnel.py` | build/parse round-trip + every surface is tagged |
| `tests/test_shorts_ab.py` | control preserved, fallbacks honest, no early verdicts |
| `tests/test_ru_spacex_pilot.py` | page exists where it is linked, letter sends |

## Pay (Dec 2026)

`stages.pay` in `api/funnel.json` reads `api/member_metrics.json`. Fields:
`paid_active_total`, `mrr_usd`, `trialing`, and the counts of memberships by
first-touch source, first-touch SHOW (parsed from the campaign with
`parse_campaign_id`), last-touch variant (`personal`, `welcome_d7`...) and
checkout page. Beside them is GA4 `begin_checkout` for the window. Anything
unread is null, never 0. `acquisition_configured` is false until the Worker
that records touches is deployed. See `docs/nerra_personal.md`.

## First-party landing counts (Dec 8 2026)

GA4 runs in Consent Mode v2 (Advanced). A visitor who has not pressed
Accept sends only cookieless pings, which never become a session in GA4's
reports, and that visitor is exactly the newcomer from a YouTube
description or a podcast note. A week after the Nerra Daily ask went into
every description, `click.by_campaign` held 0 sessions on any `-email`
campaign: that read could not tell "nobody clicked" from "unmeasured".

Now, with no cookie and no identifier:

- `assets/js/footer-subscribe.js` sends one beacon per tab to
  `POST /api/land`, on the visitor's first tap, click, key press or turn of the wheel, when the page was opened from one of our own tagged links
  (an `nn-...` campaign or a cross-brand `<x>_x_<y>` campaign, with its
  `utm_content` placement) or from an address a show says on air typed in
  by hand (extensionless `/nerra-daily`, `/join`... with no referrer; every
  link on the site ends in `.html`). Nothing under Global Privacy Control.
- The gallery Worker (`workers/gallery/src/landings.ts`) adds one to
  `landh:<day>:<campaign>~<placement>` or `landh:<day>:spoken:<path>`, and a
  brand-new subscriber adds one to `landsub:<day>:<key>` for their first
  touch. Counts live in `SUB_COUNTS` when bound, else `RATE_LIMIT_KV`
  (which also turns on the old `subs:` counters that never had a namespace).
- `scripts/fetch_land_counts.py` (nightly, counts-only token) writes
  `api/land_counts.json`; `scripts/build_funnel.py` reads it into
  `stages.click.first_party` (by surface, by show, the email ask's landings
  and signups) and `stages.capture.first_party_signups`. Beside GA4's
  numbers, never added to them. `configured: false` until the Worker is
  deployed: unmeasured, never 0.

**A landing is a visit that touched the page (Dec 17 2026).** The counter
went live on Dec 15. On Dec 16, its first full day, `api/land_counts.json`
held 125 landings on 69 keys: every link published that day (description,
pinned comment, each language, each Short) opened once or twice, on a site
GA4 gives about four real visits a day. Something that runs JavaScript was
following each new link. So the beacon now waits for the first scroll, tap
or key press, never fires under `navigator.webdriver` or a crawler's user
agent, and carries `touch: 1`; the Worker ignores a beacon without it (a
cached copy of the old script) and keeps the counts under `landt:`. The
`land:` keys from Dec 15 to the merge are never read. A person who opens a
link and leaves without touching the page is not counted: the number is a
floor on people, which is what a house ad or the email ask is judged on.
Signup counts are unchanged.

**A scroll is not a touch (Dec 23 2026).** The Dec 17 gate changed nothing:
the file read 33 to 46 landings a day for a week, 62 of 100 links at exactly
2, no sign-up. The gallery Worker's request logs (Workers Observability,
`POST /api/land`, seven days) say who: 347 beacons, 346 of them between
09:00 and 12:00 UTC when the shows publish; in pairs a second apart, from
two addresses in one country that changes each day (Japan, Sweden, Canada,
the United States), nearly all on home internet providers and every one a
Windows Chrome; four in five within half a second of the page's first
request. It got through the gate because every link we publish ends in
`#show-nerra_daily-hero-newsletter`: the browser jumps to the anchor as the
page loads and fires a `scroll` event with nobody there. So `scroll` is no
longer one of the events. A landing needs a hand: `pointerdown`,
`touchstart`, `mousedown`, `keydown` or `wheel` (a phone that scrolls sends
`touchstart` first, a mouse sends `wheel`). The beacon carries `hand: 1`,
the Worker ignores one without it, and the counts moved to `landh:`; the
`landt:` days (Dec 17 to the merge) are never read. Cloudflare's own bot
score called these visits human (99), so a score is not a gate.

How to check a counter like this again: group the Worker's request logs by
network, country and hour, and set each beacon against the same address's
first request for the page. People do not arrive in pairs inside one
second, and they do not touch a page in the half second it takes to load.

The spoken path counts start without changing a word of audio: the promos
already say `nerranetwork.com/nerra-daily` and `/join`. Guards:
`tests/test_land_counts_2026_12_08.py`, `workers/gallery/test/landings.test.ts`.
