# The shows behind the videos: content review (2026-11-29)

Operator ask (Nov 29): a deep review of every show that feeds the videos, so
that the YouTube long-forms, the Shorts, the X clip and the Apple video feed
are built on content that is excellent, informative and suitably
entertaining. It follows the video review of the same day
([`video_review_2026_11_29.md`](video_review_2026_11_29.md): titles naming a
known subject get about twice the clicks, EN week-one CTR 0.9% median, the
hook-Short motion clip doubled day-3 views) and does not redo it.

Read: the last 14 episodes of the twelve EN shows that publish video
(Tesla, SpaceX, First Principles, Fascinating Frontiers, Modern Investing,
Planetterrian, Omni View, Models & Agents, Beginners, Unintended
Consequences, AI Chips, MAG 7), i.e. 168 digests, their `_tts.txt` scripts,
`metrics_ep*.json` counters and `_claims.json` ledgers; the ten Daily Audit
records Nov 19-28 (fetched from git history, 140 critical findings on these
shows quoted with their sentence); `api/editorial_score_history.json`
(Nov 15-28); `api/youtube_reach.json` and `api/youtube_early_reach.json`.
Full scripts read end to end: Tesla Ep679-680, SpaceX Ep177, Beginners
Ep242, Fascinating Frontiers Ep268, Modern Investing Ep243.

## What the videos take from a show

Every video is cut from the episode's opening. The hook Short is the first
35 s; the long-form loses half its viewers by 30 s (0.47 at 30 s, Nov 24
review); the title bundle is written from the hook and the digest; the
thumbnail subject follows the first title. So four things in a script decide
the video: **the hook sentence, the choice of lead story, the seconds before
the lead story starts, and whether the lead is a story a viewer would know by
name.** The findings are ranked by how much of that they touch.

## 1. The hook is the network's most error-prone sentence, and the one every video uses

Of the 45 FACTUAL_ERRORS findings in the ten audits, **10 quote the hook
sentence**, one sentence out of roughly 80 in a script:

| Episode | Hook | What the body or source says |
|---|---|---|
| UC Ep185 | "Subsidies covering five hundred fifty thousand hectares ..." | 550,000 ha was the target; 163,000 were equipped by 2008 |
| UC Ep179 | "Three point seven six million hectares lost legal logging ..." | 3.76 M was the earlier licensed area |
| FPD Ep170 | "... an MRI whose installed scanner costs two million" | the body prices it at 2.8-4.5 million |
| FF Ep266 | "One point six percent flux offset appears in JWST calibration ..." | the 1.6% is a model difference for one star |
| FF Ep265 | "authorized SpaceX to deploy one million satellites" | up to one million compute modules |
| M&A Ep247 | "Chariot-1 eleven-B model ... while running on phones" | the phone model is the 745M one |
| Beginners Ep232 | "a million words of context" | one million tokens |
| Prediction Markets Ep64, Top World Ep59/61 | (same shape) | |

Every one is the same failure: a number compressed into the first ten words
and its qualifier ("up to", "target", "by 2008", "tokens", which model)
dropped. That is what the hook rule asks for. `_shared/hook_shape.txt`
(included by 18 prompts) and `engine/intros.py` both say *"its concrete
quantity inside the first ten words"*; the newer shows obey it literally:
**number-first hooks on Omni View 10 of 14, AI Chips 8 of 14, MAG 7 6 of
14**, 249 of 1,111 network-wide since Oct 1, including the inverted
"Fourteen percent more performance is what A14 offers, so most customers will
skip TSMC's A16" and "Four of twenty-six points is what aid groups now give
Gaza's peace plan".

The claims gate cannot catch it: it verifies that the quoted number appears
in the source, and the number does; it is the qualifier that went.

Does a number-first hook cost views? The data says probably, but it is
confounded and I would not claim it: EN long-forms whose hook opens on a
number pooled 1.0% week-one CTR (38 videos) against 1.43% (295), and their
hook Shorts a median 3 day-3 views against 9.5, but the number-first hooks
sit on the shows with the smallest reach, and within MAG 7 the comparison
reverses. The accuracy case stands without it.

**Proposal A (prompt; changes every spoken open, so it is a listen):** the
hook names its subject first, as a viewer knows it (company, person, mission,
place, programme), and a number comes after the noun it counts with its
qualifier kept; the hook is the lead story's first fact said plainly, never a
new compression of it. One rule in `_shared/hook_shape.txt` and the matching
line in `engine/intros.py`, by shape, with no quoted example. What it would
have done, in my words (for this review only, never for a prompt):

- UC Ep185: "Morocco's drip-irrigation subsidies, meant to save water,
  raised groundwater use on the farms that took them."
- FF Ep265: "The FCC cleared SpaceX for up to a million orbital computers,
  and astronomers are already objecting."
- AI Chips Ep69: "TSMC says most chip customers will skip its A16 process
  and wait for A14."

## 2. The lead is often not the story the video is sold on

`engine/intros.py` tells every news show to open on "whichever item a
well-informed listener would least expect to be true ... even when it is not
the biggest story". The title bundle (`youtube_title_bundle.txt`) is told
"do NOT just copy" the hook and is not told to stay on its story. On the
quiet days they part ways, and the video's title then promises a story its
first 40 seconds do not tell:

- Tesla Ep679: hook and lead "Norway's wealth fund voted no on Musk's pay
  package"; title "Tesla Starts Optimus Gen 3 Production at Fremont", from
  one sentence in item 2 sourced to a Dealroom note.
- Tesla Ep680: lead "Tesla charges twenty-two cents per kWh at
  Megachargers" (TSLAming); title "Tesla Optimus Gets Samsung Humanoid Rival
  at CES 2027".
- Tesla Ep678: lead manual battery preconditioning; title "Cybertruck Is
  Now America's Fastest-Selling Used Pickup".
- SpaceX Ep177: the lead is Musk agreeing with an investor's post that the
  orbital-compute problems are solved, which the hook states as fact
  ("SpaceX engineers have cleared the core technical barriers"); the
  Washington Post's account of Iranian forces using Starlink against US bases,
  and SpaceX dismissing two executives, ran third.

Hook and first title share almost no words on 10 of the 160 videos (Tesla 3
of its last 3, Beginners 3, AI Chips 2, M&A 1, MAG 7 1). It matters most on
the flagships, which carry the channel's best CTR (Tesla 2.0%, SpaceX 1.9%).

**Proposal B (prompt; a listen on the flagships):** the lead is the day's
biggest story that a viewer would recognise by name, and the surprising item
earns the hook only when it is also that story; the first TITLE is about the
story the episode opens on (later candidates may take another angle). Ship
the two together: making the title follow today's leads without changing how
leads are picked would trade a big story's title for a small one.

## 3. Lead stories from sources nobody checks for plausibility

The lead slot takes whatever item the model ranks first, and on the
flagships that is often an aggregator: SpaceX leads in the window came from
einpresswire, tikr.com, techtimes, advanced-television.com and
keeptrack.space (Ep165's hook, "Exact match on spot-weld judgments by Musk
and top engineer avoids recall risk", is from a press-release wire and does
not parse); Tesla's from TSLAming, Dealroom, aol.com and x.com.

The worst case reached a title. **Modern Investing Ep243's hook and title
say Nvidia gained 34 percent on a Monday** ("Nvidia 34% Gain Flags AI Policy
for TFSA Holders"). The only source is an Unusual Whales news blurb; the same
digest's Market Pulse has the NASDAQ down 0.6% that day. A 34% one-day move
in a company that size would be the largest in its history and every outlet
would lead on it. The claim is `verified_from_fetched`, correctly by the
gate's rules: the page says it. The gate checks that a page says a thing, not
that the thing is plausible.

**Proposal C (code, no audio change):** a deterministic check that any
single-day percent move a hook or title states for a ticker is within a few
points of the move in the quote data the run already has (MIT's index and
pick quotes, `api/mag7_quotes.json`, the Tesla and SpaceX quotes), recorded
as a metric for a week and then made a regeneration trigger through
`engine.digest_lint`. And the lead slot prefers `preferred_domains` and
first-party sources when one is in the day's articles.

## 4. Padding: the retry that doubles the digest fires on almost every flagship episode

`digest_expansion_fired` on the last seven episodes: **SpaceX 7 of 7 (first
draft a median 674 words, expanded to ~1,380), First Principles 7/7, Modern
Investing 7/7, Beginners 7/7, Tesla 6/7, UC 6/7, M&A 6/7**; Omni View, MAG 7
0/7 and AI Chips 2/7, which run long instead. The audit's REPETITIVE flag
sits on the same shows: FPD 14 of 14 audits, MIT 13, Planetterrian 11, Tesla,
UC and Beginners 10. Nearly all the quoted sentences are restatements ("this
restates, in new wording, the point already made"), the shape padding
produces. A caution: Planetterrian's fact floor halved its expansion rate and
its Repetitive count did not fall (`digest-fact-floor-2026-11-03`), so
padding is not the only cause.

What it sounds like: Tesla Ep680 runs 2,047 words, and its last third is
fourteen one-line headlines in a row ("Tesla's marketing strategy relies on
buzz without ads, FourWeekMBA reports"; "Stellantis and Tesla face different
financial challenges in twenty twenty-seven, cwibc dot co.id reports"), plus
two Chinese-market Toyota and Hyundai launches and a Powerwall competitor
spec list. That is the Oct 19 "Also Today" rule doing what it says.

**Proposal D (length and format: Patrick's call):** let SpaceX, Tesla and
the narrative shows run at the length the day's news supports, by moving
their expansion floor to facts (as Planetterrian) or lowering
`min_digest_words` to the first-draft median, with the publish floor
unchanged; and cap the Also Today run (five lines, never a site on the
news-farm list). Read on the Repetitive share and the long-form's 30-second
retention.

## 5. Thirty-five seconds before Modern Investing says anything

Words before the lead story's first fact, median of the last ten scripts
(about 2.7 words a second): FPD and UC 9 s, FF 13 s, Tesla and Beginners
16 s, most shows 18-19 s, **Modern Investing 35 s**: hook, identity, a
four-sentence disclaimer, then the map. The long-form's whole first-30-second
window, and most of a 35 s hook Short, is the disclaimer. MIT has the
network's lowest CTR (0.54%) and puts "TFSA holders" in 10 of 14 titles.

**Proposal E (wording of a disclaimer: Patrick's call):** one sentence ("this
is education, not financial advice") before the lead, the full text right
before the Practice Investment, where the simulated trade is. Separately,
two quoted TFSA specimens in `modern_investing_system.txt` and
`modern_investing_podcast.txt` break the de-seed rule and are the likely
source of the title formula.

Omni View's map lists six to nine stories on 9 of 10 episodes (the rule is
"never more than three") and runs 38 words; its script still runs 2,357-3,406
words against the twelve-minute ceiling of PR #1713, and the `<fast>` wrap
was dropped on 6 of 7.

## 6. One story, three thumbnails

On Nov 26-27 the FCC's Starmind licence led SpaceX Ep174, Fascinating
Frontiers Ep265 and Omni View Ep249, three long-forms on one EN channel with
the same subject in the same two days. `engine/story_clusters.py` annotates a
story a sibling told; nothing stops it leading on a second show.

**Proposal F (code):** a story that led a sibling on the same YouTube channel
in the last two days may be told, never lead (Omni View's Nov 13 rule that a
sibling's story is never skipped stays).

## 7. Fixed in this pass (draft PR)

**The hook Short finds the episode's map more often.** 25 of the latest 100
openings on these ten shows carried a map the detector missed: maps that say
"come after", "are next", "Up next", "Still ahead", "the later stops"; Omni
View's 38-51 word maps; Modern Investing's map, which follows the disclaimer.
Those hook Shorts read a list of other stories before their own (the Oct 30
review measured that as 2.5 s of average view duration). Now 88 of 100 are
found; 0 of 413 opening lines in the scripts written before maps existed and
in the no-map narrative scripts match. The wider words count only for the
line right after the identity line; the chapter code keeps its own test.
Render-only: no episode, feed or chapter file changes.

One interaction: the long-form map-cut A/B (`long-form-skip-map-2026-11-24`,
readout Dec 15) uses the same detector to decide which episodes are in it.
Both arms gain the newly found episodes equally (the arm is episode parity),
so the comparison stays clean; the cut arm's population grows from about 75
to about 88 in 100.

Guard: `tests/test_map_found_more_often_2026_11_29.py`. Register:
`map-found-more-often-2026-11-29`.

## 8. What this month's fixes changed, show by show

| Show | Audit mean (Nov 15-28) | What held | What did not |
|---|---|---|---|
| Tesla | 6.57 | Counterpoint and First Principles present; market move explained | lead choice on quiet days (§2); Also Today lists (§4); 1,065-2,030 words |
| SpaceX | 6.79 | market move reason found (Ep177 +4.8%, Musk's share pledge, four reports); on-beat leads | expansion 7/7 from a 674-word draft; aggregator leads (§3) |
| First Principles | 6.00 | concrete cost-gap hooks; no map | Repetitive 14 of 14; expansion 7/7; 2-4 claims a ledger |
| Fascinating Frontiers | 6.43 | Reddit gone from Sources | hook qualifiers (§1); reads as a wire list, little wonder |
| Modern Investing | 6.36 | the simulated record and its rules are spoken plainly | 35 s before the lead (§5); Nvidia 34% (§3); arithmetic slips in trade lines (Ep238, Ep241) |
| Planetterrian | 6.79 | fact floor halved expansion | jargon hooks (Cas12m, CASS4, Superb-seq) on the shows with the least reach |
| Omni View | 7.14 | best desk-style sourcing, no expansion | 2,400-3,400 words, map of 6-9 stories, wrap dropped 6/7 |
| Models & Agents | 7.21 | best audit score with MAG 7 | hooks are spec sheets ("2.4T parameters into a 71B-active MoE") |
| Beginners | 6.36 | the network's best ear: one story, an analogy, a try-this | vague hooks with no name ("A major company just dropped ..."); expansion 7/7 |
| UC | 7.00 | strong historical cases | hook qualifiers (Ep179, Ep185); Repetitive 10 of 14 |
| AI Chips | 7.36 | highest audit mean | number-first and inverted hooks (§1); 1,600-2,250 words over its ceiling |
| MAG 7 | 7.21 | big-name subjects every day | number-first hooks; dangling-referent sentences (Ep59, Ep62, Ep65) |

## 9. Ranked plan

1. **Proposal A + B together** (hook names its subject and keeps its
   qualifier; the lead is the biggest nameable story and the first title
   follows it). Touches every video's first seconds and title. Rehearse on
   Tesla, SpaceX and AI Chips, listen, then ship.
2. **Proposal C** (price-move plausibility on hooks and titles). Code only.
3. **Proposal E** (MIT disclaimer placement), the cheapest 20 seconds in the
   network.
4. **Proposal D** (natural length on SpaceX, Tesla and the narrative shows,
   Also Today capped).
5. **Proposal F** (one lead per story per channel per two days).

## 10. Built (Nov 29, operator: "Do all recommendations please")

All six proposals shipped together in one draft PR, each with a register
entry in `docs/experiments.yaml` and guards in
`tests/test_open_names_its_story_2026_11_29.py`.

- **A + B** (`open-names-its-story-2026-11-29`): `_shared/hook_shape.txt`
  puts the named subject first, keeps every word the source attached to a
  number, and sends the hook to the lead's primary source (the
  `[preferred primary source]` tag no prompt had ever explained).
  `engine/intros.py` now chooses the day's biggest nameable story and the
  surprising detail within it; a smaller surprise never takes the lead.
  The title bundle makes every TITLE about the lead story.
- **C** (`hook-price-move-2026-11-29`): `engine/price_moves.py` reads a
  one-day share move from a hook or title and checks it against the fresh
  quote files. 1 of 3,124 committed hooks states such a move (MIT Ep243).
  The hook lint runs in measure form for a week on MAG 7, AI Chips, MIT,
  Tesla and SpaceX; a contradicted title candidate is dropped now.
- **D** (`natural-length-2026-11-29`): expansion floors at the 25th
  percentile of the last 14 first drafts (SpaceX 640, Tesla 1,000, FPD 700,
  UC 770; skip floors unchanged). Also Today stops at five. FourWeekMBA,
  finance.biggo.com, cwibc.co.id and tradersunion.com never reach a prompt.
- **E** (`mit-disclaimer-2026-11-29`): one reminder sentence after the
  identity line; the full disclaimer opens the Practice Investment; the
  three TFSA specimens are gone.
- **F** (`sibling-lead-2026-11-29`): `hook_led_sibling` regenerates a hook
  that re-leads a story another EN-channel show led with in the last two
  days. The story is still told. Replay: 4 of 355 hooks.

Not done: CLAUDE.md is 28 bytes under its cap, so no line was added there;
the rules live in the register and the guards.
