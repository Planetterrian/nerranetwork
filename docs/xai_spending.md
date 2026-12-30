# Where the xAI money goes (Dec 28 2026)

Every show, rehearsal, bench, probe, Mira room and the Producer inbox spend
from ONE prepaid xAI balance. On Dec 28 it ran dry at 12:47 UTC and the shows
that had not run yet were lost.

## What was measured

| | December 1-28 |
|---|---|
| Automatic top-ups (Gmail receipts) | 62, **$1,550** (61 x $25, one $50) |
| November, whole month | 35, $875 |
| Committed credit files (`digests/*/credit_usage_2026-12*.json`) | **$402.50** |

The credit files by service: images $93, text $88, search $83, TTS $62,
Mira's Voice Agent $50, translated tracks $29, motion $28. Before Dec 22 they
left out reasoning tokens (`engine.tracking.billed_usage`); from Dec 22 on that
was a quarter of the recorded cost, so the files missed roughly $60-90 earlier
in the month.

## Where the gap is

Top-ups land when the balance falls under the trigger, so they follow spending
within a day. Matched against the Actions runs of each day:

- **Six testing days took $925 of the $1,550** while their credit files
  recorded about $120: Dec 1 (41 branch rehearsals, 35 extra main runs, 20 Mira
  rehearsal runs; 12 top-ups, $300), Dec 7 (38 branch rehearsals; $125),
  Dec 26-27 (208 Nerra Voices rehearsal and bench runs; $225), Dec 28 (44 bench
  runs, 46 video runs, 15 rehearsals; $100 before the stop) and Dec 16
  ($175, with nothing unusual in this repository: another key on the same
  account, see the Dec 30 reading below).
- **The 22 quiet days took $600** against about $275 recorded: about $15 a day
  that no file records. Part is the reasoning undercount; the rest is work that
  writes no credit file (the Producer inbox, which makes only about 12 model
  calls a day; application screening, hourly; the topic and curriculum restocks; interview
  prep; the Nerra Personal batch).

Rehearsals, benches and probes commit nothing, so nothing counted them and
nothing stopped them. That is most of what the console shows as text tokens.

## What changed (this pass)

- `scripts/xai_test_budget.py`: every workflow that spends credit on a test
  (run-show and render-video rehearsals and test runs, branch runs, the four
  writer benches, the scene bench, every Nerra Voices rehearsal tier, the
  Personal rehearsal, the three probes) prices the last 24 hours of testing
  runs from the Actions API and stops once they reach
  `XAI_TEST_BUDGET_DAILY_USD` (default $25), unless dispatched with
  `over_budget: true`. A real episode never runs it.
- No workflow that spends credit starts on a push (scene bench and the three
  probes did).
- Tests spend from `GROK_API_KEY_TESTING` when that secret exists, so the
  console's Usage explorer can split shows from testing by API key.
- `scripts/xai_spend_report.py` (`xai-spend.yml`, nightly): reads xAI's own
  books through the Management API (balance, top-ups this month, dollars by
  API key and by line item) and warns when fewer than three days of credit are
  left. It needs `XAI_MANAGEMENT_KEY` and `XAI_TEAM_ID`; set
  `XAI_MONTHLY_TOPUP_MAX_USD` to the console's monthly maximum.

Prices per testing run are in `scripts/xai_test_budget.py` (measured where the
comment says so, estimated otherwise). Correct them from the nightly report.

## First reading of xAI's own books (Dec 30)

The keys went in on Dec 29 and the report read the account for Dec 16-29
(Vancouver days; the 29th was still running).

| | 14 days |
|---|---|
| This repository's key | **$625.76** |
| Other keys on the same account | $160.73, of it $149.53 one video model, about $140 in Dec 16-22 |
| Committed credit files, same days | $252.01 |

This repository's key, day by day: $23, $23, $37, $21, $19, $24, $30, $22, $23,
$20, **$148, $70, $141** (Dec 26-28, the testing days), $24.

- **The testing days are real and they are the December overspend**: three days
  took $359, the other eleven $266, about **$24 a day**.
- **Dec 16 is explained, and it was not this repository**: its key spent $23
  that day. The $175 of top-ups followed another key on the account.
- **A quiet day is still about $8 above its credit files** ($24 against $16).
  By line item, this key against the files:

| Line item | xAI's books | Credit files |
|---|---|---|
| Text models (4.3, 4.6, 4.7, 4.5), searches included | $431.74 | $105.36 (text $61.21, search $44.15) |
| Pictures (both models) | $66.30 | $45.68 |
| Mira's voice rooms | $50.94 | $39.75 |
| Text-to-Speech | $50.59 | $30.25 |
| Motion clips | $26.18 | $15.84 |
| Translated tracks (text and speech, inside the first and fourth rows on xAI's side) | | $15.13 |

  Text is the gap: over $300 in the fortnight, most of it on the three testing
  days. What is left on quiet days is work that writes no credit file. One such
  call is fixed here (below); the translated tracks are priced by a formula that
  leaves out reasoning tokens (`engine/multilingual.py`), and the review agent,
  the restocks, interview prep and the private Personal batch write none.

What changed on Dec 30:

- **The log is public, so it names only this repository's keys.** The first run
  printed the name and a fragment of every key on the account. Keys listed in
  the repo variable `XAI_SPEND_OWN_KEYS` (default `podcasts`) print by name;
  every other key is one unnamed line, and no key fragment is printed.
- **Which key bought what**: a second read grouped by key and line item, and a
  day-by-day line for this repository's keys.
- **A low balance opens one issue** (label `xai-credit`, closed when there is
  room again). `NOTIFICATION_WEBHOOK_URL` is not set, so the workflow warning
  alone reached nobody.
- **The script's repetition redraw records itself**
  (`podcast_script_repetition_retry`): a whole second script call at a lower
  temperature that was billed and never reached the credit file.

Guards: `tests/test_xai_spend_report_2026_12_30.py`.

## What each line is made of (the Dec 30 trace)

Actions "xAI spend report" with `trace` ticked prints, for this repository's
keys only, every line item by unit type (prompt, cached prompt, completion and
reasoning tokens, X posts fetched, web searches, characters, images, clips)
with its dollars, units and requests, in total and day by day. It reads xAI's
billing and makes no model call.

Set beside the credit files, the daily gap is two different things.

- **Dec 16 to 21: about $9.60 a day, nearly all of it reasoning.** xAI reports
  reasoning outside the completion count and bills it as output. The credit
  files did not count it until Dec 22 (`engine.tracking.billed_usage`), and it
  ran at about $5.90 a day. Over the fortnight reasoning was $176.55 of the
  $431.74 the text models cost: on grok-4.6 it is four fifths of the bill.
- **Dec 23, 24, 25 and 29 (quiet days, after that fix): about $4 a day.**

| A quiet day, average of those four | xAI | Credit files |
| --- | --- | --- |
| grok-4.3 tokens, X posts and web searches | $5.94 | $5.43 |
| grok-4.6 tokens | $4.76 | $2.51 |
| grok-4.7 tokens | $3.34 | $3.16 |
| Text-to-Speech, translated tracks included | $3.34 | $3.17 |
| Pictures | $3.08 | $3.08 |
| Motion clips | $1.85 | $1.08 |
| Voice rooms and grok-4.5 | $0.07 | $0.00 |
| **Total** | **$22.38** | **$18.42** |

What the $4 was:

- **Translation, about $2.25 a day.** The Russian and French tracks and the
  dubs' titles run on grok-4.6 with no effort set. xAI showed about 66
  requests and 300,000 reasoning tokens a day that no file held; the track
  file priced the text by a formula (characters / 4, no reasoning) at about
  12 cents a day. `engine.translate` keeps each reply's usage now and the
  track file, the dub publish and the show run record it at what was billed
  (`services.multilingual.llm`, steps `dub_titles` and `short_title`).
- **Motion clips, about 75 cents a day.** On Dec 23 and 24 xAI billed 13
  clips a day and the files hold 6. The two agree before Dec 23 and on
  Dec 29; which job made the others is not traced yet.
- **About 50 cents on grok-4.3 and 30 cents of speech**: the Producer inbox,
  the restocks and the private Nerra Personal batch write no credit file.

Where the recorded text money goes on a quiet day ($6.42): the digests on
grok-4.7 $2.08, the scripts on grok-4.6 $1.14 and their retries $0.47, the
YouTube titles $0.51, the daily review $0.39, the digests on grok-4.3 $0.38.
The scripts on grok-4.6 spend 154,000 reasoning tokens a day to write 9,000,
and the titles 75,000 to write 1,000.

Guards: `tests/test_translation_usage_2026_12_30.py`,
`tests/test_xai_spend_report_2026_12_30.py::TestTheTraceIsThisRepositorysAlone`.

## Less thinking: the Dec 30 rehearsal

The trace above showed grok-4.6 thinking far more than it writes, so the
translation and title calls were rehearsed at lower reasoning effort on two
published episodes (SpaceX Ep207 and Fascinating Frontiers Ep298, Dec 29),
text only, and every line was read beside what shipped. About $1.10 of
testing.

| One episode | Default (none sent) | Medium | Low |
|---|---|---|---|
| One translated track | 19 to 20 cents, 28,000 reasoning tokens, 6 to 8 min | 11 cents, 14,000 to 15,000, 4 min | 2 cents, 100 to 650, 1 min |
| A dub's title and Short headline (2 calls) | 7 to 9 cents | 4 to 5 cents | 1 to 2 cents |
| English YouTube title bundle | 4.3 cents, 72 s | 3.9 cents, 50 s | 0.9 cents, 7 s |

What the reading found:

- **Titles hold at low.** The English bundle's lead title was identical to
  the shipped one on Fascinating Frontiers and a word apart on SpaceX; the
  Russian and French titles and Short headlines read as well as the default
  arm's. Medium costs what the default costs.
- **French tracks do not hold at low.** In one 40-line script: a misspelt
  word the voice would stumble on, a wrong gender, a telescope survey
  translated as an opinion poll, a year read the English way, and English
  institution names left in place. On SpaceX, the rocket's upper stage became
  an "upper spacecraft".
- **Russian tracks at low are accurate but plainer**, with detail dropped (a
  core stage became a stage, a named building lost its name) and one tangled
  sentence an episode.
- **Low loses the paragraph breaks** on three tracks of four. The translation
  still has every line, but `_localize_closing_ask` needs the line counts to
  match, so it skips, and the dub closes by recommending an English show.
- **Medium is close to shipped** and keeps the breaks, with two small faults
  in one French track, for under half the saving.
- A fresh default arm matched the shipped track closely (93% shared wording
  in French), so the difference is the effort and not the luck of one run.

What this sets: `engine.translate.TITLE_EFFORT`
and `engine.youtube_titles.TITLE_EFFORT` are `low`; `engine.translate.SCRIPT_EFFORT`
is empty, the model's own default. A rough saving of $35 to $40 a month.

To rehearse another setting: Actions "Generate Multilingual Audio" with
`rehearse_episode`, `rehearse_efforts` (for example `low,none`) and
`rehearse_text_only`, from the branch that holds the change. The log prints
what each arm was billed and each line under the shipped one. Register
`title-calls-low-effort-2026-12-30`; guards
`tests/test_translation_effort_rehearsal_2026_12_30.py`.

## Savings Patrick picked (Dec 28)

- **B. Pictures.** `long_form_story_body: "off"` on Omni View, Planetterrian,
  AI Chips, MAG 7, First Principles and Unintended Consequences: four pictures
  a long video, one a story, not one for every cut (24 to 36). The other cuts
  show older pictures of the show that fit the words (`engine/story_library.py`,
  Dec 29), which costs nothing.
- **C. Second drafts.** `llm.rewrite_retries: publish_risk`, network-wide. A
  finished digest is expanded only when it is under 1.4 times the show's
  publication floor, and never redrawn for repeated phrases. Replayed on
  December: it stops 43 of 214 expansions, the expensive ones (47% of their
  cost), and every redraw for repetition. KEPT, because they decide whether an
  episode publishes: `podcast_script_retry` and `podcast_script_floor_reroll`.
  Kept as well: the one regeneration of a digest with a defect a listener
  would hear (a missing section, an old story as the lead), about $17 a month.
- **D. The hook Short's own pictures**: built with the video pipeline, in its
  own pull request.
- **I. The Producer inbox** sorts on `grok-4.3`; replies to guests stay on the
  newest model. Two days of logs (Dec 26-27) show 24 model calls, so this is a
  few dollars a month, not the hidden cost it was taken for.

## What the X and web searches bring (option A, not built)

December 1-28, links in the published digests of the four shows:

| Show | Search cost a week | Links to X posts | Episodes with one |
|---|---|---|---|
| Tesla | $5.07 | 122 of 604 | 28 of 28 |
| SpaceX | $5.38 | 72 of 368 | 24 of 28 |
| Models & Agents | $4.06 | 35 of 423 | 20 of 28 |
| AI Chips | $3.99 | 6 of 488 | 5 of 28 |

The searches are two things: one call per followed account (about $0.03 each,
estimated from MAG 7 and Omni View, which run nothing else), and the `@grok`
question search with its page searches (`grok_leads`), the larger half: AI Chips
spent $0.51 on Dec 28 with four accounts that had posted nothing. The regular
web search is a fallback and did not run on any of the four that day.
