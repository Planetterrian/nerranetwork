# Content lake and show memory review (Dec 1 2026)

Question: do the content lake and the show memory make episodes better?
Judged on the committed record (3,249 episodes in a rebuilt
`data/content_lake.db`, every `metrics_ep*.json`, the four weekly feed
audits Nov 8 to 29, and four days of run-show dedupe annotations).
Starts from the Nov 13 review (PR #1699): decision A shipped (#1700),
B's titles merged (#1753), C (a windowed theme block) was not built and
is not needed now (below).

## 1. What was measured

**Retelling across episodes is low.** Content sentences restated from the
show's own previous 7 days: at most 2.5% on any show (Offshore North
2.5%, SpaceX 1.9%); most repeats are boilerplate lines. Same-story items
within 7 days: SpaceX 23%, Tesla 18%, FF 15%, Vancouver 14%, and few of
them carry fewer than 3 new facts. Restated-number share on recurring
items is 10 to 30%. The update-don't-retell machinery works.

**Callbacks are absent.** A running story is updated, but the show never
says what it told the listener last time ("on Tuesday we reported...").
About 0 such callbacks per episode on every show. The recurrence note
gave the model a date and a headline, never what was said.

**The recurrence note is imprecise.** Hand-labelled sample of 60 notes:
24 were the same story (40%). The false matches came from outlet tails in
the headline ("CBC British Columbia", "Space.com"), from "200,000"
tokenising to a shared "000", and from short label headlines ("Market
Pulse:"). Fixing tokenisation lifts it to about 45%; the remaining
misses share real words (two different Starship stories). The told
sentence is the precision tool: shown what was said, the model can see a
different story and ignore the note.

**The cross-section dedupe was emptying features.** About 20 of about 50
removals in four days took the only item of a feature section, because
the feature told the same story as an earlier headline item:
Planetterrian Spotlight x4, MIT Tools & Techniques x4, FF Spotlight x3
and Deep Dive x2, Omni View North America Closer Look x2, and one each on
DP Pod's Lever, Offshore North's Plain Sailing and Models & Agents' Under
the Hood. SpaceX's AI & Compute lost to Top News x6 and is absent from 11
of its last 14 digests. FF Ep270 (Dec 1) shipped a one-sentence Deep
Dive. Stub features in committed digests: FF Deep Dive 4 of 17,
Planetterrian Deep Dive 1 of 17, Tesla Short Spot 2 of 14. (Omni View
World's Progress Watch is a Source-only stub 3 of 12 times; that one is
the model, not the dedupe.) The Nov 13 fix let named sections claim
their story; it reached only the shows that listed them.

**The lake reaches little of the prompt.** `prompt_articles_reported_pct`
runs 7 to 37%; Env Intel 9.8% (21 articles in, 3.2 aired).

**Follow-up on due events:** 36 of 51 events the shows said were due in
November were followed up. A "due today" block is a candidate (section 4).

**Dead feeds:** 28 of 531 feeds were dead in all four audits. Most are
Reddit (needs API credentials). The rest: arXiv cs.CL and VentureBeat
(Models & Agents), etfdb (MIT), the Canada Ocean Racing blog feed and
courseaularge (Offshore North), asia.nikkei (Omni View), Arab News and
Haaretz (Africa & Middle East), a ScienceDirect journal (Peptides),
Endpoints and Fierce Biotech (Planetterrian), the big-tech antitrust
Google News query (MAG 7).

**Env Intel sources (report only, not changed):** the news.gov.bc.ca
environment and water-land feeds are about 69 days stale, the CleanBC
feed 404s, and the Canada Gazette Part I feed is a firehose. There is no
ECCC, Impact Assessment Agency, BC EAO, Alberta Energy Regulator or
Ontario ERO source.

## 2. What changed

1. **A feature keeps its story** (`engine/digest_overlap.py`). A feature
   is a section holding one item of at least two claim sentences, not a
   numbered list and not a brief section (Also Today, Quick Hits, The
   Tape...). When a feature and an earlier item tell the same story, the
   feature claims it and the earlier item goes, as configured claiming
   sections already did. When the feature is a different angle on the
   lead (under half its sentences restate the lead), both stay; a second
   telling of the lead still goes. Metric `digest_feature_angles_kept`.
2. **The recurrence note says what the show said** (`engine/story_recurrence.py`,
   `ToldLookup`). One lake query per run reads the matched day's item and
   puts its first told sentence in the note, dated in words ("Tuesday,
   December 1"), with "if today's article is a different story, ignore
   this note". No lake or `story_recurrence_told: false` gives the old
   note byte for byte. Metric `story_recurrence_told`.
3. **Cleaner matching**: outlet tails stripped, digit groups joined,
   label headlines skipped.

Guards: `tests/test_lake_memory_2026_12_01.py`. Register
`lake-memory-2026-12-01`.

## 3. Rehearsal evidence

Rehearsals (Actions "Run show", `rehearse: true`, nothing committed) on
Dec 1, main against this branch on the same day's fetch:

| Show | Notes with what the show said, main | Branch, first cut | Branch, final |
|---|---|---|---|
| SpaceX | 0 of 19 (no told sentence on main) | 8 of 12 | 12 of 12 |
| Models & Agents | 0 of 18 | 8 of 12 | not re-run |
| Omni View North America | 0 of 15 | 0 of 12 (desk not in the lake) | 9 of 12 |
| Vancouver | 0 of 25 | 7 of 12 | not re-run |
| Fascinating Frontiers | 0 of 11 | 4 of 12 | 11 of 12 |
| Planetterrian | 0 of 8 | 2 of 8 | not re-run |

(The log prints the first 12 notes; the counts above are of those.) The
first cut's gaps came from three causes, all fixed on the branch and
replayed offline: the lookup covered 21 days while the headline window
runs about 40; the desks write to `members/`, which the lake skips; and
the tracker keeps the article's headline while the lake keeps the
digest's rewritten title. Replayed over the last five days of every
recurrence show, 585 of 645 notes on the running shows now carry the
sentence (the four dormant desks stop on Oct 15 and are excluded).

What it changes on air, one example: SpaceX's first-cut rehearsal retold
the Mexico airspace story ("Mexico has requested formal talks...") under
a headline-only note; the note now quotes the Nov 28 sentence ("Mexican
President Claudia Sheinbaum said her government has asked the US Embassy
for talks..."), so the model sees it is the same story and needs a new
development. A false match is visible too: "Mark Carney warns of AI-based
cyberattacks" matched an unrelated Carney auto-workers headline on main
and branch alike (the North America branch rehearsal then left the
cyberattack story out, main kept one sentence); with the told sentence
the model can see the earlier story was about auto workers.

The dedupe: no rehearsal emptied a feature. FF and Planetterrian dropped
an Also Today line that repeated the Spotlight, as configured. SpaceX's
AI & Compute lost one item that repeated a Top News item and kept its
Cursor item (a section with two items is not a feature, so a repeat in
it still goes). The deterministic case is the FF Ep270 reconstruction in
the guards: the old code leaves a one-sentence Deep Dive, the new code
keeps the essay and drops the Also Today line.

All rehearsals finished green. Scripts are in the run logs ("Print the
rehearsal script").

## 4. Decisions for Patrick

1. Env Intel's sources: add ECCC, the Impact Assessment Agency, BC EAO,
   the AER and Ontario's ERO; drop or filter the Gazette firehose and the
   dead BC feeds.
2. Replace the eleven dead non-Reddit feeds listed above.
3. Reddit: provide API credentials, or remove the Reddit feeds.
4. A rare-token precision filter on the recurrence match (fewer notes,
   fewer misses), if the told share and listens show the note still
   misleads.
5. A "due today" block from the shows' own dated promises.
6. The four dormant desks (Europe, Asia Pacific, Africa & Middle East,
   Latin America) have not run since Oct 15; their recurrence notes are
   untested on members-only output until they run again.
7. Nov 13 decision C (windowed theme block): not needed; the measured
   retelling is low and the told sentence covers the callback gap.

## 5. Round two (same day, after #1819 merged)

**The 60 notes with no quote.** 42 of them named a headline the digest had
rewritten (the tracker keeps the article's headline: "NASA's Europa
Clipper zooming by Earth on way to Jupiter's icy moon"; the digest aired
"Europa Clipper Swings Past Earth Toward Jupiter"). The lookup now accepts
a third of the words when no other item that day comes within two words.
Eight more were items whose title is their whole first sentence; the
quote no longer drops the only line it has. Replayed over five days:
603 of 645 notes quote the show (585 before). The rest are rewrites with
too little in common, plus ten copies of one Omni View North America
"headline" that is a whole paragraph in the tracker.

**Running-story threads.** A note quoted the closest earlier telling and
asked for "what changed since" that day, even when the story ran again
later. When the newest telling differs, it is quoted too ("Most recently,
on Saturday, November 28: ...") and the update is measured from that day.

**Freshness.** In the digests from Nov 15 to Dec 1, a sentence restated
from two or more days earlier appears 158 times in 15,231 (1%), and only
16 of those carry a time word ("today", "on Monday"); all 16 are sign-offs
or host boilerplate. Facts are not being copied forward stale. The new
risk was the note itself: 61 of 603 quoted sentences carry a time word
from the day they aired. Those notes now say the time words meant that
day, not today.

**Lake reach.** Prompts list about 76 stories per episode and air about 12
(16%; `story_catalog_articles` and `_aired` over 645 episodes). Of what a
show aired from Nov 10 to Nov 24, 12% was quoted back to it by a later
note (AI Chips and Prediction Markets 20%, Planetterrian and Collingwood
6%). Other routes from the lake to a script: the cross-show block (1.9
matches an episode), the Sunday week in review (180 effective of 224),
and the slow-news topic check. The lake reaches the script mainly as
memory of what was already said, which is what the notes now carry.

**Decisions 1 and 2 as their own PRs.** Dead-feed replacements: #1821.
Env Intel sources: their own draft PR with a rehearsal.
