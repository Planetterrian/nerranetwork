# Nerra Personal review (Dec 15 2026)

Operator brief: review Nerra Personal in detail and find the fixes and
improvements that make it a service people want to sign up for and get great
value from. Sports and outside podcasts are being built in their own threads
and are left out here.

## 1. Where it stands (committed data, Dec 14)

| Measure | Value | Source |
|---|---|---|
| Paying members | 2 (both monthly), MRR $13.98 | `api/member_metrics.json` |
| On a trial / cancelling | 0 / 0 | same |
| Free accounts | 6 (8 newsletter subscribers) | same |
| Shows each member carries | 16 to 22 of 26 | `shows_chosen` |
| Private feeds built today | 2 of 2, batch healthy | `api/personal_feed_health.json` |
| `/join.html` views, 28 days | under 5 (not in GA4's top 15, whose floor is 5) | `api/ga4_stats.json` |
| `/personal-interest.html` views, 28 days | 947 sessions at 100% bounce (ad or bot traffic), 3 submits | same |

**Verdict.** The product is deep and it works. Tonight's dry-run rehearsal
(Actions run 49466943706, two made-up listeners, Dec 13 slate) built all four
editions cleanly: every segment within 0.2 LU of -16 LUFS, the local brief,
the markets minute and the topics block ran, and the show format produced its
rundown 4 of 4, both asides, Elsewhere on Nerra and the daily question
(classic 41.1 and 38.0 min; show format 43.8 and 40.3 min). What it does not
have is people: almost nobody reaches the page that sells it, nobody hears an
edition made for them before paying, and the strongest version of the product
(the show format) has been built and switched off since Dec 2. The Nov 3
network review already said "freeze Personal feature work until the free
list passes a floor"; since then routes, trips and the show format shipped
and the member count did not move. The two features in flight (sports,
outside podcasts) should be the last before the funnel items below.

## 2. Fixed in this pass

1. **A length budget cut the member's own topics.** `plan_length_cuts`
   trimmed from the end of the longest show with no view of the listener, so
   a member who asked for 20 minutes and named "Nvidia" lost the Nvidia story
   whenever it sat late in a long show. Stories matching their topics are now
   protected (`protect=`, `topic_chapters`); no topics, the old plan.
2. **Nothing could tell whether a member still listens.** The Worker serves
   every edition MP3 and recorded none of it. It now keeps one date per
   member (`heard:<token>`, at most one KV write a day) and the feed-health
   counts carry `audio_fetched_7d` / `audio_not_fetched_7d`. A fetch is not
   a listen (apps download on their own), but an app that stopped fetching
   is a member about to cancel. Needs `wrangler deploy`.
3. **My Nerra's preview named the wrong day.** "Tomorrow, <date>" was always
   Eastern-today plus one, so a Vancouver member after 9 PM saw the lineup for
   two mornings ahead. It now names the next edition (today's until it is
   built).
4. **The markets add-on said "TSLA + SPCX closes"** although members choose
   up to eight stocks; the copy now says so.

## 3. Ranked improvements (all approved Dec 15; A, B, D-H built, C and I are dashboard steps; see docs/nerra_personal.md "Proposals A-I")

| # | Change | Why | Cost |
|---|---|---|---|
| A | **Turn on the show format** after one listen (`NERRA_PERSONAL_FORMAT=show` on the batch host) | It is the difference between a playlist with greetings and a show made for one person: a rundown of their stories with the minute each plays, Mira inside the shows, one story from outside their lineup, a question answered later. Built and rehearsed; off since Dec 2. | ~$0.035 a member a day ($0.07 today) |
| B | **A free weekly edition for every free account** (Sunday, their My Nerra shows, about 15 minutes, ending on one line about Personal) | Nobody buys a personalized podcast unheard, and the public sample is someone else's ("Alex"). The free account already stores shows and name; the builder already makes editions from a spec. | ~$0.06 an account a week ($0.36 a week today) |
| C | **Trial without a card**: Payment Links set to collect a payment method only if required, with Stripe's trial-ending reminder on | The trial asks for a card before the listener has heard anything. Could not be checked here (the Stripe connector in this session is a different account); 0 trials in the record. | Dashboard only |
| D | **Ask where the listeners are**: one Mira line a week in Nerra Daily's audio (1,195 downloads in 30 days, the network's closest product) | The site gets ~10 human sessions a day; podcast apps carry the audience. ⚠️ AUDIO, landmine #17 A/B. | One line of TTS |
| E | **Refresh the public sample weekly, in the show format** | `scripts/build_personal_sample.py` is run by hand and makes the classic format. A scheduled workflow keeps it current. | ~$0.10 a week |
| F | **"Your 20 minutes" ranked by interest**: the length budget cuts the least relevant story first (the rundown's weights), not the end of the longest show | Both members carry 16+ shows (two-hour editions). A ranked budget turns that into the briefing they would choose. | ~0 (no model call) |
| G | **More like this / less like this** on My Nerra story cards, feeding the rundown weights and F | The only signal today is what they typed once. | ~0 |
| H | **Alert on a silent feed** once item 2 is live (no fetch in 7 days) | An early churn warning; with 2 members, a personal note from Patrick is the right response. | ~0 |
| I | **Stop the `/personal-interest.html` ad spend** or move it to Search only | 947 sessions, 100% bounce, 3 submits in 28 days. Already on the operator list. | Saves money |

## 4. Operator steps

- `npx wrangler deploy` in `workers/gallery` (item 2; nothing else in this
  pass needs it).
- Listen to the rehearsal before it expires on Dec 18: Actions run
  [49466943706](https://github.com/Planetterrian/nerranetwork/actions/runs/49466943706),
  artifact `nerra-personal-rehearsal` (classic and show format for both
  listeners). Then decide A.
- Decide B to I.
