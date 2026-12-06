# Weekly review: everything that ran Nov 29 to Dec 6, 2026

Requested by Patrick on Dec 6: review every show and workflow run of the last
seven days and decide what needs fixing in the shows, website, workflows,
YouTube, X, the video pipelines and the network. This builds on the Nov 19
weekly review, the Nov 24 workflow review, the Nov 30 tests and workflows
review, the Dec 1 readouts, script-quality, video and performance passes, and
the Dec 4 flagship review; items those already own are reported as status,
not re-proposed.

## What was read

- 3,024 Actions runs created Nov 29 to Dec 6 (the API's 600-a-day page cap
  hides about 240 of Dec 1's 838), with the failing jobs' logs.
- Every show directory for episodes and skip markers, 128 run metrics files,
  `api/editorial_score_history.json` and the daily audit's committed reviews.
- Nerra Daily Ep101 to Ep108 metrics (the promo trim on every segment).
- The X queue in the nerra-voices Supabase (`x_post_queue`).
- `digests/*/youtube_videos*.json`, `api/youtube_policy.json`,
  `api/youtube_growth.json`, `api/youtube_channel_history.json`.
- Every committed RSS feed and the Dec 6 feed audit.
- `api/register_readouts.json` and `docs/experiments.yaml`.

The live site could not be fetched from this session (the proxy refuses
nerranetwork.com); the site checks below are the E2E suite and the committed
pages and feeds.

## Headline

Publishing was clean. Every daily show published on all eight days, every
weekly on its day, Nerra Daily went out at 6:44 to 6:46 Eastern every day,
128 of 128 episodes passed the spoken-text gate, loudness ran -17.1 to
-15.6 LUFS (median -16.3), 108 of 109 queued X posts went out (the last
waits for its slot today), and
the Daily Audit now runs at 11:15 Eastern from the scheduler Worker every
day. Downloads were 3,426 in the week to Dec 4 (+2.6%).

The problems are in what the episodes say, not whether they ship:
Repetitive was flagged on 75 of the week's audited episodes and real
factual errors reached air on about a dozen, two of them in numbers the
pipeline itself writes.

## Fixed in this PR

1. **Nerra Daily aired two shows' asks today.** Whisper heard "Prefer
   reading. Using today's…" (Models & Agents Ep256) and "The due positive
   pod…" (Unintended Consequences Ep195), so both segments fell to the
   disclosure-only trim and Ep108 carried a blog plug and a DP Pod plug.
   The one-ask matcher now anchors on "prefer reading" and on
   do/due/dew/doo "positive pod"; both transcripts cut at the sign-off.
   This also turns Data checks green again.
2. **"France vingt-quatre" on two English shows.** Omni View Ep258 and Top
   World Ep075 both spoke the broadcaster's name in French today while the
   digests said "France 24". Added to `fix_phonetic_garbles` (no English
   use; 100 other scripts carry "France 24" as digits).
3. **The YouTube growth readout printed -22,274 views for EN's week.**
   EN's channel total fell 26,533 between Nov 29 and Dec 1, the day of the
   RSS-copy deletion, and the readout subtracts snapshots. A negative week is
   now null and the four-week sum goes null with it, never a number. (Why
   the drop is that large is unexplained: the deleted copies showed only a
   few hundred views in Studio. Worth one look in Studio Analytics.)
4. **Six workflows committed a literal `$(date +%Y-%m-%d)`.** The Dec 1
   hardening passes the message through the environment, so the shell never
   expands it ("Feed audit report $(date +%Y-%m-%d)" landed today). The
   action now fills `{date}`, `{month}` and `{stamp}`; the six callers use
   them and a guard fails any `$(` in a commit message.
5. **Modern Investing reviewed an option as a share trade.** Ep252's IBM
   covered call came to the script as "Saturday open", a 20-session hold
   beside "the rule is 5", and "$+1490.00 on $1,000 position" for $24,500 of
   committed capital; the episode aired "the Saturday open" and the audit
   called the arithmetic wrong. The trade review block now says the entry
   is the contract's quote, the hold runs to expiry, and the result is on
   the capital committed. Share trades are unchanged. ⚠️ AUDIO (prompt
   context; the next options review is the listen).
6. **The book seam guard failed on a real citation** ("Dr. S. B. Schryver,
   D.Sc., on…", UC Ep195). Degree abbreviations join the allowed list.

Also: `docs/outstanding.md` closes the Daily Audit dispatch item (five days
on time since Patrick's Dec 1 deploy).

## Ranked: what needs Patrick

1. **Planetterrian's fact floor makes every episode a padded one.** The
   Nov 3 fact floor (`min_digest_facts: 18`) fired on 8 of 8 episodes this
   week; first drafts carry about 10 facts and the retry adds about 3, so it
   can never pass and runs daily. Planetterrian is the lowest-scoring daily
   show (mean 6.29, Repetitive on 13 of its last 14), its script is about
   73% fact-free, and the briefing-sets-length change (#1815) did not move
   it. The register entry `digest-fact-floor-2026-11-03` (target: the retry
   fires on thin days only, about 15%) is a MISS. Recommendation: set the
   floor at the show's own median (about 11) or turn it off. ⚠️ AUDIO.
2. **Models & Agents for Beginners expands every day too** (8 of 8; drafts
   777 to 963 words against a 1,000 floor), and its scores are the second
   lowest (6.43, Repetitive 9 of 14). This is the "Beginners restatement"
   decision from Dec 1, now with a week's numbers. Recommendation: lower the
   digest floor to about 850 so the retry fires on thin days only.
3. **Numbers the pipeline or the model computes are wrong on air.** First
   Principles' ratio arithmetic was wrong twice this week (Ep180, Ep182:
   "143 over 323 is about four tenths"); AI Chips Ep72 said a 215 to 350
   mile orbit is a 25 to 60 ms round trip; Omni View Ep255 said 40 votes for
   a 56-vote gap. Recommendation: compute the First Principles Ratio in code
   from the two figures the episode states (the hook already has the quote
   files pattern) rather than asking the model; a proposal, since it
   changes the show's central segment.
4. **Merge only on green, enforced.** 14 main pushes on Dec 1 and one on
   Dec 3 landed with red Run Tests (CLAUDE.md over its cap, a cost-tracker
   test, the AI Chips wording). `scripts/merge_gate.py` exists but nothing
   forces it: main still has no ruleset (Nov 30 proposal A, Patrick's by
   hand).
5. **GitHub's late cron still decides when the nightly runs.** Nightly
   Maintenance ran at 22:54, 14:09, 18:29, 23:32 and 22:51 UTC and not at
   all on Nov 30 or Dec 1, so `api/*` and the dashboards were two days stale
   at the start of the week. Restock Topic Queues and Story Catalog have the
   same shape. Recommendation: put the three on the scheduler Worker's
   `TIMED_DISPATCHES` like the email fallback (needs one `wrangler deploy`).
6. **The register is 106 readouts behind.** `api/register_readouts.json`:
   109 due, 106 overdue, 92 need a person's read, 66 past the 14-day strict
   line. Readouts due this week that can be read from the repo are below;
   the rest need a scoring pass (or retire the ones nobody will read).
7. **Spoken stock ticker: "Ess Pee See Ex".** The SpaceX price line spells
   the ticker that way by design (Aug 27 TTS fix) and the audit reads it as
   Virgin Galactic's SPCE three times this week. Listeners may too. A
   listen decision: "S P C X" was dropped because the TTS merged it into
   "S&P CX"; "SpaceX shares, ticker S-P-C-X" is a candidate.
8. **Unchanged, still waiting:** ruleset (above); Cloudflare secrets for
   `deploy-workers.yml` (the Dec 3 voices change logged "NOT deployed");
   Logan room fixes merged but not deployed, and Brette's room Tuesday runs
   the rehearsed Nov 26 build as planned; long-form motion opening, nightly
   X read and `NERRA_PERSONAL_FORMAT` all merged off; Omni View story
   ceiling; the four members-only desks (skipped all eight days, by
   design); the Spotify SpaceX language; the duplicate RU/FR dubs from
   Dec 1; and the rest of `docs/outstanding.md`.

## Readouts this week that the repo can answer

- `weekly-review-2026-11-19` (due Dec 3): **INCONCLUSIVE**. Offshore North
  published Nov 23 and Nov 30, both from first drafts under 900 words
  (621, 661). First Principles Repetitive on 11 of 14 (MISS line is 12), UC
  on 9 of 14. SpaceX Ep170's OFF_TOPIC flag on a reporter's X post blocks
  the HIT.
- `pipeline-hardening-2026-11-24` (due Dec 8): audit timing **on track**
  (Dec 2 to Dec 6 all at 16:15 UTC, no day audited twice; Nov 30 and Dec 1
  had no audit, before the Worker deploy). Offshore North Nov 30 published;
  Dec 7 is tomorrow.
- `hook-price-move-2026-11-29` (due Dec 6): **INCONCLUSIVE**. No hook on the
  five shows stated a one-day move this week, so the measure form recorded
  nothing to check. Keep it in measure form another week.
- `digest-fact-floor-2026-11-03` (overdue): **MISS**, see item 1.
- `flagship-story-selection-2026-12-04` (due Dec 18): early read only.
  `broad_story_told` fired twice; SpaceX scored 5, 5 on Dec 3 and 4 and 7,
  7 after the Dec 4 merge; Tesla 8 today.

## Everything else, by area

**Workflows.** Run Podcast Show: 367 succeeded, 9 cancelled (concurrency,
no lost episode). Data checks red Dec 2 to 3 (fixed by #1846/#1853) and
today (fixed here). The two cancelled render jobs (MIT Nov 29, MAG 7 Dec 3)
are the homepage job losing a concurrency race; both videos published. The
Nerra Voices rehearsal failures (9) are Dec 1 to 2 branch work. Pages:
one failed build on Dec 1, none since.

**Shows.** No skips except the four members-only desks. Mean audit 6.87 over 127 scored episodes.
Expansion retry fired on 47 of 125 episodes; no episode needed a second
synthesis for the spoken-text gate. One structural retry timed out
(FF Dec 3, shipped the first draft). MIT Ep251 cited "posts on X" alone for
an Anthropic Nasdaq-100 inclusion, and Beginners Ep247 ran an X post about
Swedish power prices with no AI angle: both are X-as-source on shows set to
`secondary`, worth a look in the Dec 18 flagship readout.

**Nerra Daily.** 14 to 17 segments, 1 h 57 min to 2 h 18 min, -16 LUFS.
Dec 2 trimmed every segment on the disclosure only (the one-ask closing's
first day; fixed Dec 3); since then every segment trims on its ask except
today's two (fixed here).

**YouTube.** 83 EN longs and 78 EN Shorts, 67 RU and 38 FR Shorts, 12 RU
and 21 FR longs. The policy's per-show Shorts counts match
`api/youtube_policy.json` (MIT and MAG 7 on the weekly probe). EN net
subscribers +40 over four weeks (prior +57); RU views doubled (63,518 vs
33,194). The A/Bs merged Dec 1 have no arm at day 7 yet.

**X.** 109 queued posts: 108 posted about 7 minutes after their slot and
one (Vancouver, today) waits for its slot; one (MAG 7 Ep72, Dec 3) went out
without its clip. UC stays off X.

**Website and feeds.** E2E green on main all week. 114 feeds checked:
every live feed's newest item is on schedule; the ES and ZH feeds are
frozen as intended. The Dec 6 feed audit has 62 stale or dead source feeds
(122 on Nov 29); the dead ones are HPCwire, positive.news, JPL, Arab News,
Haaretz, Endpoints (403), The EastAfrican (404) and MercoPress (timeout),
for the "Probe URLs" workflow.
