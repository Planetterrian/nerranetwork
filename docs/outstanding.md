# Outstanding: the one tracker for operator and follow-up items

Started 2026-11-04 from the Cowork status handoff
(`Claude outputs/claude_code_status_2026_11_04.md`, on Patrick's Mac, not
committed). Cowork and Claude Code both read and update this file; nothing
else keeps a parallel list. One row per item: **owner**, **status**, the
**date** it was last checked, and the **evidence** that status rests on.
When an item closes, move it to "Closed" with the date and the proof.

Owners: **Patrick** (only he can see or do it), **Claude** (code or docs in
this repo), **Rehearsal** (a prompt or room change: ships only on a passing
rehearsal plus one operator listen, per CLAUDE.md "The Age of AI").

## Patrick

Since Dec 15 2026, the dashboard rows in this table are worked by Claude in the built-in browser on Patrick's Mac (priority list pick 6a/8a). Patrick only approves each site and signs in where a session has expired. Also since Dec 15 (pick 4b), a change that is gated on a listen ships on a passing rehearsal alone. A failed rehearsal still blocks it, and `docs/listens.md` still records only real listens.

| Item | Status | Checked | Evidence / next step |
|---|---|---|---|
| Branch ruleset on `main`: require the `test` check, allow auto-merge | open (Patrick only: the API write is refused from Claude's sessions) | 2026-12-16 | Settings > Rules > Rulesets > New branch ruleset. Target: the default branch. Rule: "Require status checks to pass", check `test` from GitHub Actions. **Bypass list: add the "GitHub Actions" app, or every pipeline push to main (about 100 a day, all `GITHUB_TOKEN`) is refused.** Then, in Settings > General, tick "Allow auto-merge". Until this is done, `scripts/merge_gate.py` remains the only gate. |
| `nerra-personal-batch`: set `NOTIFICATION_WEBHOOK_URL` | open | 2026-11-06 | Its failure alert step has printed "no NOTIFICATION_WEBHOOK_URL set" on every failed run. The daily audit now pages on stale private feeds too (`scripts/check_personal_feeds.py`). |
| Apple stats cookies expired | open | 2026-11-25 | `api/apple_stats.json` last fetched 2026-07-25. Refresh the Apple Podcasts Connect cookies secret (Patrick only; the built-in browser is not signed in to Apple). |
| `REVIEW_PR_TOKEN` repo secret | done | 2026-12-01 | Review-agent PR #1791 (Dec 1) ran Run Tests, lint and Data checks on its own; #1758 (Nov 26) still had none, so it was set between the two. |
| Stripe Radar rule on the one-time donate link | wontfix unless the plan changes | 2026-12-17 | Custom Radar rules need Radar for Fraud Teams (Nov 28); standard Radar has blocked every card-testing attempt. |
| Nerra Personal trial without a card (review proposal C) | done (reminder held) | 2026-12-17 | Done Dec 17: Payment Links write added to the `Nerra_Personal` restricted key; Actions "Stripe: Personal trial without a card" dry run 49985784390 then apply 49986036124 set both links (plink_1U7jIH..., plink_1U7jIJ...) to `payment_method_collection=if_required`, trial end without a card `cancel`. Still held: Stripe's "reminder 7 days before a trial ends" switch, which also moves the whole shared account's payment-update links off the Lil Words legacy links irreversibly. Stripe's own trial-ending email exists only for trials longer than 7 days, so it sends none for ours; the account Worker sends one three days before the end (Dec 28, `docs/nerra_personal.md`, "Subscriptions review"). |
| Remove the RSS-ingested podcast copies on the EN YouTube channel | done | 2026-11-29 | All 11 podcasts disconnected from their RSS feeds (no new copies), then the 2,188 RSS copies (Studio "Released", Feb 26 to Nov 29, none in `digests/*/youtube_videos.json`) deleted forever. Podcast playlists kept (the pipeline adds to them). A full scan afterwards found none of the 2,188 left. Views before: Tesla 153, SpaceX 138, MAB 53, M&A 45, UC 24, FF 9, Planetterrian 9, Env Intel 1, MIT 2, Omni View 0. Left alone: two "Ep N:" uploads marked Published (Jun 23) and about 95 old "Show - Episode N" uploads stuck at Pending. |
| Gate 1: Gary Amaral (NV) and Surendra Goel (AoAI) | listen and approve (held Dec 15, pick 7b; cut again Dec 27 at Patrick's request) | 2026-12-27 | Gary runs 22 minutes instead of 33, Surendra 20 instead of 38. Each has a new introduction and close, and new notes, posts, titles, chapters and clips, read line by line against the new cut. Every join was checked by its words. The newest review email per guest is the one to use. The word to the guest on the review page is started with an apology for the wait and why the episode is shorter: change it or clear it. Nothing reaches a guest before Patrick's approval; the earlier edits are kept. |
| xAI monthly spending limit in console.x.ai, above one slate's spend | open | 2026-12-30 | Dec 28: xAI refused every call from 12:47 UTC until credit was bought by hand at about 23:05 UTC. Most likely the automatic top-ups had reached their own monthly maximum (Billing, API spend management). `docs/xai_spending.md`: the nightly report warns three days ahead once its two secrets are set. |
| "Probe audio chain" (legacy and glue): listen and decide `DEFAULT_VOICE_DYNAMICS` | probe run, listen open | 2026-12-20 | Run 50659662347 (Dec 20) produced both variants as an artifact. Flipping the network default is the listen decision (CLAUDE.md, voice compressor). |
| Google Ads: campaign and ad-group names for `scripts/funnel_link.py` | open | 2026-11-04 | |
| Welcome email for new Nerra Daily subscribers | done | 2026-12-28 | Sent by the gallery Worker through Resend, not Buttondown (Basic plan has no automations): PR #1826 merged Dec 1, Patrick deployed `nerra-gallery-api` (version e5d9460d) and set the `WELCOME_EMAIL` secret the same evening. A secret, not a dashboard variable, because `wrangler.toml` has its own `[vars]` and a deploy would drop a dashboard one. Dec 28: the Worker has sent it, or tried to, for six addresses (its `welcome:` records). Replies to it and to every account email go to `hello@nerranetwork.com`; `WELCOME_REPLY_TO` overrides that and is not needed. |
| Buttondown: send the "Nerra Daily email" test draft | open | 2026-11-04 | None has reached the inbox, so `BUTTONDOWN_WRAPPER_BYTES` is unknown. |
| YouTube Studio: banners, descriptions, RU/FR trailers, end screens (note the start date) | open | 2026-11-04 | RSS-podcast removal is done (Nov 29). |
| YouTube: flag the AI Chips and MAG 7 playlists as podcasts | open (Patrick, or Claude once a cover file can be uploaded) | 2026-12-20 | Playlists created Dec 20 in Studio on @NerraNetwork (`PLT7DKzYZ90sw`, `PLdlhRA4rhtko`) and wired as `podcast_playlist_id`, so uploads land in them. "Set as podcast" needs a square cover upload, which the built-in browser cannot do: Studio > Content > Playlists > ⋮ > Set as podcast, cover from `assets/covers/`. |
| YouTube: RU SpaceX and RU FF long-forms come back on tonight | decide | 2026-11-04 | `api/youtube_policy.json` (Nov 3): both compute tier A on the four-video read, night 1 of 2. Turn on `DUB_LONG_RELATIVE_ENABLED` (C17) if dub longs should stay off. |
| Decisions list and dated items (Nov 10, 16, 17, 18) | unchanged | 2026-11-04 | |
| Podcast Index: add `planetterrian:fr` and `planetterrian:ru` at podcastindex.org/add | open (Patrick: the form has a captcha) | 2026-12-20 | `api/op3_stats.json` (Dec 20) lists these two plus `omni_view_north_america`, which is a members-only desk and needs no listing. The earlier four are resolved. |
| Apple: publish Offshore North (draft; artwork now 3000 px) and submit Nerra Voices | open | 2026-11-25 | `shows/offshore_north.yaml` still has no `apple_show_id`. `docs/podcast_directories.md`. |
| Spotify and iHeart: submit Peptides Weekly to Spotify; no show is on iHeart | open (Patrick) | 2026-12-27 | Checked in public search Dec 27. Feed URLs and the state of every directory are in `docs/podcast_directories.md`. |
| Spotify: SpaceX Daily is listed in Russian | open, Patrick (Spotify support) | 2026-12-17 | `api/spotify_stats.json` (Dec 16) still reads `language: ru` for 033xHlNZZy4OVq1T2CkDNp while `spacex_podcast.rss` says `en-us`. Spotify for Creators has no language setting for a feed-submitted show (checked Dec 17: Settings > General and On Spotify), so this needs a Spotify support request to re-read the feed language. |
| `docs/listens.md`: the Mira-brief listen line | not written | 2026-11-04 | The handoff proposed a line saying Patrick listened to rooms 115ba095 and 036ea51e. It was never committed and is not added here; add it yourself once you have listened. |
| Re-master the quiet back catalogue | done | 2026-12-20 | Applied Dec 20 at Patrick's go (Actions "Re-master Episodes" runs 50661084126, 50661105262, 50661107353, 50663264334, 50663961001): Collingwood 6, Vancouver 42, Unintended Consequences 162, all 210 now at -16 LUFS, same R2 keys, GUIDs kept, feeds and remaster_log.json committed. 26 files first refused for true peak just over -1 dBTP went through on the one lower-ceiling render added in #1995. |
| Interview pages: run `vtt_backfill`, then `refresh_post` for AoAI Ep12–14 and NV Ep3–4 | backfill dispatched | 2026-11-24 | Nov 24: `vtt_backfill` run on main; `refresh_post` only for an episode its log lists as skipped. Was: | Neither `age_of_ai_podcast.rss` (15 items) nor `nerra_voices_podcast.rss` (4) carries `podcast:transcript`. |
| Close Stuart Berkowitz's duplicate application 4484f810 | open | 2026-11-04 | The chase job now closes such rows itself (see Closed); this one can wait for the next chase run or be closed by hand. |
| Re-run the Pyvot correction for Michael Kamins' episode | open | 2026-11-04 | `scripts/apply_corrections.py --show age_of_ai --episode <n> --apply` now also amends `episode_records` (the record was fixed by hand today). |

## Dec 28 2026: the iPhone and iPad app's first App Store review

The steps in order are in `docs/SUBMIT.md` of the private repository `Planetterrian/nerra-app`.

| Item | Owner | Status | Evidence / next step |
|---|---|---|---|
| Two secrets for Apple's reviewer | Patrick | open | Cloudflare > Workers & Pages > `nerra-gallery-api` > Settings > Variables and Secrets, type Secret: `APP_REVIEW_EMAIL` (`appreview-` and random letters `@nerranetwork.com`) and `APP_REVIEW_CODE` (six random digits). Without them Apple can't sign in. `docs/ios_app.md`, "App Review's sign-in". |
| Try build 20 on a real iPhone, with one free test purchase | Patrick | after the upload | A new free account, because an account with a website plan is refused. The server has never seen a real Apple transaction. |
| Submit for review | Patrick | his yes | Everything else in App Store Connect is filled in by Claude and saved as a draft. |
| After approval: `NERRA_APP_LIVE = True` in `engine/brand.py` | Claude | waits for Apple | Turns on the App Store lines on the site and in the show notes. |

## Dec 28 2026: Nerra Personal subscriptions and sign-ups

Review `docs/reviews/subscriptions_review_2026_12_28.md`; the rules, `docs/nerra_personal.md`, "Subscriptions review".

| Item | Owner | Status | Evidence / next step |
|---|---|---|---|
| Open the billing page once, as a paying member | Patrick | open | My Nerra, "Manage plan & billing": it should open Nerra's own Stripe page, with our two plans. The page and the key behind it are live since Dec 28, but no member had pressed the button by 10:40 AM Vancouver time that day, and nobody else can. |
| Does `hello@nerranetwork.com` reach an inbox that is read? | Patrick | open | Replies to every sign-in, welcome, trial and failed-payment email go there. It is already the address on the site, so one test message from another account answers it. |
| The name at the top of the billing page | Patrick | open | The Stripe account is shared with another business, and the name on the page belongs to the account, not to the page. If it is not Nerra's, a member may not know whose page it is. Stripe > Settings > Business > Public details. |
| Stripe's own failed-payment emails | Patrick | open | Stripe > Billing > Revenue recovery > Emails. If "Send emails when card payments fail" is on, a member gets Stripe's email and ours. The switch covers the whole account, the other business too, so leave it as it is. If two is one too many, ours is the one to drop. |
| A payment that never succeeds | Patrick | nothing to do until the audit says so | Stripe tries up to eight times in two weeks, then does what Billing > Revenue recovery > Retries says, for the whole account. If that is "leave past due", the member keeps the feed for nothing. The daily audit says so after three weeks, and cancelling that one subscription in Stripe ends it. |

## Dec 26 2026: Mira, a deep review of every interview

Review `docs/reviews/mira_interview_review_2026_12_26.md`; how to run each tool, `docs/age_of_ai_rehearsal.md`.

| Item | Owner | Status | Evidence / next step |
|---|---|---|---|
| Gate 1: the Nerra Voices edit recorded Dec 26 | Patrick | listen and approve | Cut again on Dec 27 when Patrick asked for great cuts of everything waiting: 14 minutes instead of 25, with a new introduction and close. The lines nobody has checked are out, and so is the question the guest declined. Use the newest review email; the earlier edits are kept (review section 10). |
| Read the first room with the line writer | Claude | Jan 4, 9:45 AM Vancouver time | Deployed Dec 27 (see Closed). Read the "writer" lines at the end of its trace, the wait at "handing over to a fresh session" and the room reader's score (register `mira-line-writer-2026-12-26`, `mira-session-silence-2026-12-27`). `VOICES_LINE_WRITER` = `0` goes back to the old Mira. |
| Leaving a picture sooner, and asking what it meant | Claude | next room change | First on the list in review section 9: it holds the whole-hour mark down. With a prepared subject still to come, nothing but the clock tells her that a scene has had enough (`WRITER_THREAD_MAX` counts only when none is left). Text hours first, then a voice rehearsal on January's budget. |
| A closing round of five questions instead of eight | Patrick | decide | Review section 10. The list is Patrick's own (Oct 23, Nov 6), so nothing changed. |
| The weekly exam's first scheduled Monday with work to do | Claude | the Monday after the Jan 4 room | Ran whole on the branch Dec 26 (run 52012344011): it refused its own proposal, 81 of 155 readings. There has been no interview since, so Dec 28 has nothing to learn from. GitHub starts it hours after 8:43 AM. Read `producer_runs`, job `writer_exam`. |
| The claims list in the review email | Claude | with the next interview after the merge | Check that the gate-1 email carries it, and that the notes, posts, titles and clips leave it out (review section 7.6). |

## Dec 18 2026: Nerra Voices review

Review `docs/reviews/nerra_voices_review_2026_12_18.md`; what was built is in its section 8.

| Item | Owner | Status | Evidence / next step |
|---|---|---|---|
| Gate 1: Logan Yonavjak (Nerra Voices, recorded Nov 30) and MaryAnn Bautista (The Age of AI, Dec 9) | Patrick | open, past the promised week | Cut again on Dec 27: Logan runs 27 minutes instead of 42, MaryAnn 28 instead of 35, with new notes, posts, chapters and clips. Use the newest review email. Both guests were told "within about a week"; the word to the guest on the review page is started with an apology for that and why the episode is shorter. |
| Rebook the approved guests who never picked a time | Patrick | decided Dec 26: do not send | 23 approved guests had no interview that day, and none is written to. The action stays ("Nerra Voices — rebook approved guests", which only lists them unless `send` is on); it is not sent unless Patrick asks for it. |
| Echo-opener trim in the edit | Patrick | built, off | Set the repo variable `VOICES_TRIM_ECHO_OPENERS` to `1` after reading `echo_openers.found` on one edit (each edit's EDL lists what it would cut). |
| Question set and thesis for a listener | Rehearsal | replaced Dec 26 by a newer question set | See the Dec 26 table. A rehearsal can now be prepared with today's questions (`questions: today`), so a stored brief no longer stands in the way. |
| In-room rating | Claude | works | First rating left in the studio on Dec 26 (a 4). |
| Slack webhook for the voices jobs | Patrick | open | `SLACK_WEBHOOK` is unset in GitHub and on the voices Worker (checked Dec 27), so every `notify_operator` line is dropped. The weekly lesson pass emails its decisions, and since Dec 27 so does an episode that is ready to publish; the rest still write to nothing. |

## Nov 24 2026: Age of AI and Nerra Voices

| Item | Owner | Status | Evidence / next step |
|---|---|---|---|
| Blaine Mathieu: his Nov 9 cut requests (4 lines) | Patrick | new cut sent Nov 24; auto-approves Nov 30 | Listen to the new cut, then press "Changes made: send the guest the new cut" on his review page. Was stuck because the assemble never re-ran after Nov 9. |
| John Ossipinsky (NV) | Claude | publish dispatched Nov 24 | Approved by Patrick Nov 13 and the guest Nov 20; produced Nov 20; publishing is a manual dispatch. |
| Gary Amaral (NV, Nov 13), Surendra Goel (AoAI, Nov 20) | Patrick | gate 1, see the Patrick table | Both rooms graded 4/10. Cut again Dec 27; listen and approve from the newest review emails. |
| Tahir Rauf: invite back, drop the 6-minute edit | Patrick | email sent Nov 24 | Re-record as a fresh interview; the 6-minute piece is not publishable. |
| Tamara Laine, Animesh Alang: rebook | Patrick | emails sent Nov 24 | Booking link `cal.com/patrick-novak-lkcqo4/age-of-ai-interview`. |
| Rejoin after a mid-interview drop | Claude | scoped, with the Dec 9 batch | A 3-minute in-room wait is impossible (Voximplant ends an empty session at 60 s). Reopening a room past 5 minutes would overwrite its recordings, so a rejoin is a continuation session spliced onto the first edit, like the closing session (`splice_closing`), with its own prompt: a room change, rehearsed. |
| Latency: hold and release her server turn | Claude | partly done; a room change of its own | The guest waits 3.6 to 4.1 s today. With the line writer on, the room asks for her line 0.5 s after the silence timer runs out (0.7 on Dec 26), and the largest piece is that timer, 1.8 s of our own. Next: a wait learned from each guest's own pauses (24 cut-ins per 100 answers at 2.4 s, where a fixed wait has 32), rehearsed on January's budget. A trained end-of-turn model was tried on 38 tapes on Dec 26 and saves nothing. |
| Producer model drafts her bridge and next question | Rehearsal | built Dec 26, off | See the Dec 26 table. |

## Rehearsal (prompt or room; not shipped, needs a PASS plus one listen)

| Item | Status | Checked | Note |
|---|---|---|---|
| Mira's opening says the AI part twice and in the third person | superseded | 2026-11-24 | PR #1738 (two-turn opening: hello, then who she is in two sentences and the first question); two-arm rehearsals adrian + vincent on Nov 24. Was: | Step 2 today lands as "I'm Mira, the AI who hosts The Age of AI, and on this show an AI asks the questions while the guest decides…". Proposal: step 2 says she is Mira, the AI who hosts {{show_name}}, and that the guest sees the transcript first and decides what is published; the claim stays in WHAT YOU ARE. |
| A standing lesson contradicts the beat rule | proposed | 2026-11-04 | The adopted lesson "Most turns go straight to the next question" (in `show_lessons`, not the repo) contradicts the CRITICAL line asking for one sentence after a real answer. Retire or reword the lesson; lessons are retired by the metric, so cite `bare_question_rate` from the three Nov 4 rooms. |
| The beat is mostly an echo label | measured | 2026-11-04 | Most reactions in the three rooms were 2–4 of the guest's own words. `question_turn_shape` counts these as `label`, never `reaction` (guard `tests/test_handoff_2026_11_04.py::TestEchoLabelsAreNeverReactions`), so read `label_open_rate` beside `bare_question_rate` before calling the beat fixed. |
| Mira's reply after an answer is the same short summary line every turn (Patrick, Blaine Mathieu's room) | shipped, not fixed | 2026-11-24 | Shipped Nov 4 (register `mira-react-builds-2026-11-04`); label openers were still 38–80% in every room to Dec 26. Next: the line writer in the Dec 26 table. Was: | HOW TO REACT rewritten so she builds on one thing said and leads into the question; the three lessons that kept her short (6c89834c, 8c69e55d, 1d5a5f84) and the stale two-closing-questions lesson (854dfc33) stay out of the prompt via `learning.SUPERSEDED_BY_BRIEF`. Rehearse the branch (`arms: both`, fixture `adrian`), read `one_liner_rate` beside label and bare, one listen, then merge; retire the four rows after it ships. Supersedes the "standing lesson contradicts the beat rule" row above. |
| The close skips the site and guest-application line, and says "Take care, Roddy" after "you can hang up now" | proposed | 2026-11-04 | All three rooms. |

## Claude (code and docs)

| Item | Status | Checked | Note |
|---|---|---|---|
| tzdata on runners and Cloudflare | watch | 2026-11-04 | Vancouver times are right only where the runtime has tzdata 2026c (B.C. permanent UTC−7). The test `test_vancouver_is_not_called_pacific_after_bc_left_dst` skips, rather than fails, on older tzdata; if it starts skipping in CI, emails are an hour off. |

## Closed

| Item | Closed | Evidence |
|---|---|---|
| The account Worker's keys, and the first nightly billing check | 2026-12-28 | "Deploy Workers" run 52263938425, after #2075 merged, gave the Worker `STRIPE_SECRET_KEY` and `GITHUB_DISPATCH_TOKEN`, made Nerra's billing page, and ended "billing_page yes, email_list yes, first_edition yes, plan_prices yes, sign_in_email yes, stripe_webhook yes". That day's nightly maintenance (run 52340069060) read both memberships back from Stripe, corrected one, sent one failed-payment email, and found nobody charged without a membership here. The daily audit now fails when either stops working. |
| Deploy the room that has the line writer | 2026-12-27 | "Deploy Voximplant scenario" run 52105587083 on main at 5:05 AM Vancouver time, after #2053 merged. Run 52106010966 read the scenario back out of the account: exactly the script that passed its rehearsal. A live deploy now does that read itself. The Jan 4 room is staged from it. |
| Cut the five interviews waiting at gate 1 again, as a listener would want them | 2026-12-27 | Patrick's request of Dec 27. Together about 111 minutes instead of 173. Out: answers that repeat an earlier one, questions the guest could not use or passed on, Mira saying back what was just said, waits and false starts. The plans are in Supabase (`producer_runs`, job `cut_plan`), the edits in `episode_edits`; how it was done is in `docs/interview_recut.md`. |
| Assemble Logan Yonavjak's and MaryAnn Bautista's edits again | 2026-12-27 | *Assemble edited episode* runs 52116396650 (42 minutes) and 52116390441 (35 minutes). The first builds that morning opened on the wrong sentence and kept a few half-started lines. In these the opening, every seam and the end were checked by their words, and the transcripts and written copy corrected. The earlier edits are kept. |
| `api/voices_metrics.json` on main | 2026-12-27 | Written every night since Nov 4. Its label, bare and one-liner rates were null from Dec 8 to Dec 27 (read one level too high in the notes); fixed, with each room's reader marks and longest silence beside them. |
| Closed review PRs labelled | 2026-12-20 | The only unlabelled closed review PR, #1694 (FPD, Nov 12), is labelled `superseded` (its review merged as #1693); no `do_not_retry` written. |
| First Principles: opportunity_area topics restocked | 2026-12-20 | `shows/topic_queues/first_principles.yaml` holds 113 opportunity_area and 117 concrete_example entries not yet produced (automated restock). |
| Duplicate-dub recovery branches deleted | 2026-12-17 | `recovery/multilingual-tesla-46599806822-1796113583` and `recovery/multilingual-spacex-46598712124-1796112740` deleted on github.com in Patrick's Chrome. |
| `STRIPE_LINK_DONATE_ONCE` repo variable | 2026-12-17 | The Variables tab already holds `https://donate.stripe.com/7sY6oIc9Q0iK2zUbwb0Ba04`. |
| Spotify ids: Nerra Daily and eight shows | 2026-12-17 | PR #1973: Nerra Daily, AI Chips, MAG 7, Collingwood, Longevity, Vancouver, Prediction Markets, Top World, Offshore North (read in Spotify for Creators). Peptides Weekly is not on Spotify; the members-only desks are left out. |
| Google Ads: campaign pointing at `/personal-interest.html` | 2026-12-17 | Planetterrian Ventures account: no enabled campaign, CA$0.00/day ("None of your ads are running"). |
| Dec 1 duplicate RU/FR dubs deleted from YouTube | 2026-12-16 | Claude in the built-in browser, Studio > Delete forever, each confirmed by Studio's "Video successfully deleted": RU `2dpZmWpxDX0` `x8jf4NfMOSI` `Gm0H8G3Siho` `gttVJFrySu0` `7rQfkB0sVHg`; FR `HjWvMXatAz8` `dBZ6g7KP5mE` `zFmNotrPqPY` `8iBZML7XtrY` `TyCWQJAHBsA`. Main's own set kept. `zFmNotrPqPY` (FR, 8-10 GW Short) had no FR twin in main's records; deleted per this list. |
| GA4: key events and custom dimensions | 2026-12-16 | Property 533581233 (G-6PWJCVQQ7B): key events `episode_play`, `newsletter_signup`, `soft_personal_interest_submit`; event-scoped dimensions `web_vital_name` (`name`), `web_vital_rating` (`rating`), `action` (`action`), beside the existing `form_id`, `show`, `source`. `begin_checkout` has no events in 28 days, so GA4 cannot mark it yet; mark it once a checkout fires. |
| Search Console: `news-sitemap.xml` | 2026-12-16 | Already submitted Nov 6; last read Dec 15, status Success. |
| Fact-check (Dec 8): file the HIGH corrections | 2026-12-16 | PR #1967: 42 entries in 16 shows, text amended, audio unchanged (pick 5b: MED-only entries not filed). After the merge, a "Refresh blog archive" dispatch renders the boxes on the older posts. |
| Mira room fixes (#1796, #1810) live on Voximplant | 2026-12-16 | Deployed by "Deploy Voximplant scenario" run 49689107330 (Dec 16 01:02 UTC, success) without a fresh rehearsal, at Patrick's choice (pick 3c). No interview was booked that week. |
| Dependabot Dec 15 batch (#1955-#1959) | 2026-12-16 | Brought up to main after #1960 fixed main's tests, all green, merged through `merge_gate.py`. |
| Worker deploys happen on merge | 2026-12-15 | Patrick added `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`. Deploy Workers run 49603328134 deployed gallery `df437211`, voices `5519b7a4` and scheduler `bc27b5b9`, and the slots check passed. This removes the "run wrangler deploy" rows. |
| Main red Dec 15, Vancouver Ep084 stranded | 2026-12-15 | #1960 (Run Tests) and #1965 (Vancouver landed, FF/Vancouver loss causes) merged at 17:34 UTC; recovery #1961 closed. Run Tests on main green. |
| Daily Audit: the scheduler Worker's 11:15 Eastern dispatch | 2026-12-06 | Patrick redeployed the scheduler Worker by hand on Dec 1. Every day Dec 2 to Dec 6 has a `workflow_dispatch` Daily Audit at 16:15 UTC (11:15 Eastern), and GitHub's late cron run the same day exits in 8 to 17 s without auditing again (weekly review Dec 6). |
| Deploy `workers/gallery` and `workers/voices` with the PR #1804 security fixes | 2026-12-01 | Patrick deployed by hand (deploy-workers.yml still skips: no Cloudflare secrets). Checked from his Mac: `POST /api/login-code` with a text/plain body returns 415, and `GET /voices/guest-brief?run_id=abc` returns `{"error":"run_id required"}`, both PR #1804 behaviour. |
| Revoke the old Cartesia API key (committed Dec 2025 in `LUBECHANGE_SETUP.md`, removed in a later commit, still in git history) | 2026-12-01 | Patrick confirms the key is already dead (Dec 1, answer 2b). Cartesia is unused. |
| Delete the public Actions log that printed the Buttondown roster | 2026-12-01 | Run 37142889050 (Buttondown tag subscriber, Oct 3) held 12 subscriber addresses; its logs were deleted Dec 1 and now return 404. The four April/May runs' logs had already expired. No artifacts. |
| Deploy `workers/scheduler` (Daily Audit dispatch) | 2026-11-25 | Patrick reports the Workers deployed (Nov 25). |
| Deploy `workers/voices` and `workers/gallery` | 2026-11-25 | Patrick reports the Workers deployed (Nov 25). |
| Rotate `PERSONAL_ADMIN_TOKEN` | 2026-11-08 | `api/personal_feed_health.json` read 2 of 2 members built. |
| Deploy `workers/gallery` for `/api/admin/personal-feed-health` | 2026-11-08 | `feeds_error: null`. |
| Unlock @nerranetwork on X | 2026-11-25 | Every "Post queued X posts" run on Nov 25 succeeded (latest 45635781973). UC stays off X (PR #1711). |
| Buttondown open and click tracking | 2026-11-25 | On since Nov 8: `api/buttondown_stats.json` shows opens on every send from Nov 9. |
| Stripe: `STRIPE_SECRET_KEY` | 2026-11-25 | `api/member_metrics.json`: `stripe_configured: true`. That is this repository's secret. The account Worker keeps its own and had none until the Dec 28 2026 review: the deploy now copies this one to it. |
| Google Calendar time zone | 2026-11-25 | The primary calendar is America/Vancouver. |
| Cal.com hello event types: retired | 2026-11-25 | The two-turn opening (PR #1738) does the hello's job; `HELLO_INVITES` stays "0". |
| Worker vitest: `backup_clock.test.ts` "the half-hour jobs read the slot" failed on main | 2026-11-10 | The test now checks the inbox at :30 and the fire tick at the top of the hour; the voices lockfile is regenerated (`npm ci` refused it); new `workers-test.yml` runs both Workers' vitest and `tsc` on every Worker change (project audit PR). |
| Mira's Nov 3 brief (beat line + spoken self-description) rehearsed | 2026-11-04 | Fixture roddy: rooms 894eacef (old) / 115ba095 (new), then candidate room 036ea51e; Patrick reports PASS; text-mode A/B on grok-voice-3.0, 6 sessions, no regression. |
| Hold regex: "I'll hold the silence better" put the room on hold | 2026-11-04 | Commit 0cee8259, deployed 15:25 UTC; guard `test_only_the_waiting_senses_are_a_hold`. |
| Apple: the 13 launch-cohort shows are live | 2026-11-04 | iTunes Search API (handoff); IDs now `apple_show_id` in each show YAML, Nerra Daily's 6805616718 in `shows/network_meta.yaml`. |
| "Pacific Time" label on guest and operator emails | 2026-11-04 | Now "Vancouver time" (`pipelines/voices/common.py`, `workers/voices/src/index.ts`); the Worker side needs the deploy above. |
| Rehearsal `current` arm greeted the fixture by the last real guest's name | 2026-11-04 | `rehearsal.rebind_guest`. |
| Candidate scenario upload was not proven | 2026-11-04 | `voximplant_client.read_back_scenario` reads it back and fails the step when the account copy differs. |
| Producer chased a guest after his interview | 2026-11-04 | `chase.recorded_elsewhere` closes a row whose person (same email) has a recorded interview. |
| A correction did not reach `episode_records` | 2026-11-04 | `scripts/apply_corrections.py` amends the record's text columns for the interview shows. |
| `test_offsets_come_from_the_session_trace` red | 2026-11-04 | Green in CI (Python 3.14); red only on an interpreter before 3.11, where one-digit fractions did not parse. `room_offsets` pads the fraction now. |
| xAI auto-reload | 2026-11-04 | Daily $25 receipts. |
