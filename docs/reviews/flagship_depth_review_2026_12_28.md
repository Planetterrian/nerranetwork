# Flagship depth review — Mon Dec 28 2026

Patrick's ask: the flagships "present a lot of good information, but seem to
miss treating news stories with sufficient depth to present the whole story
with all the important and interesting elements."

Read: SpaceX Daily Ep175-205 and Tesla Shorts Time Ep680-708 (Nov 28 - Dec
27), their metrics files, and each run's prompt listing (the story catalog's
`listed_shows` in the nerra-voices Supabase), replayed through the code.
Register entries: `flagship-lead-depth-2026-12-28` (readout Jan 11),
`story-notes-follow-articles-2026-12-28` and `lead-writer-2026-12-28` (Jan 12).

## The month in numbers

The month is Nov 28 - Dec 27; the thirty days before it are in brackets.

| | SpaceX Daily | Tesla Shorts Time |
|---|---|---|
| Days published | 30 of 30 | 30 of 30 |
| Podcast downloads, four weeks to Dec 26 | 5,660 (5,678) | 2,526 (2,123) |
| ...the latest week | 1,712 | 805 |
| YouTube, English long-form, median views at three days | 18 (44) | 25 (43) |
| YouTube, English hook Short, median views at three days | 14 (27) | 15 (34) |
| Daily audit, mean score of 10 | 6.3 (6.4) | 6.7 (6.2) |
| ...episodes flagged Repetitive | 20 of 30 (13 of 29) | 16 of 30 (21 of 29) |

The podcast audience held on SpaceX and grew by a fifth on Tesla, and the last
week was up by about a third on both. YouTube reach halved on both; that is the
video review's subject (`video_pipeline_review_2026_12_28.md`), not this one's.
On the audit SpaceX is in the bottom three of the fifteen free daily shows and
Tesla is tenth. (Downloads: `api/op3_history.json`; views:
`api/youtube_early_reach.json`, videos published to Dec 24; audit:
`api/editorial_score_history.json`.)

## Determination

Patrick is right, and the problem is concentrated in one place: **the day's
biggest story**. Ordinary items are short because their sources are short
(a median 42 words on SpaceX and 43 on Tesla, nearly always one outlet each),
and the briefs already tell the model to give every fact a source carries.
The lead is different. On a big news day ten to seventeen outlets in the
listing carry it, each with different facts, quotes and context, and the
digest still told it from one or two of them in about a hundred words:

| Day | Story | Outlets in the listing | How it aired |
|---|---|---|---|
| Dec 8, Tesla Ep689 | SpaceX merger talks collapse | 17 | item 1, 109 words, 1 outlet cited |
| Dec 23, SpaceX Ep201 | Starship's first double catch | 14 | item 1, 144 words, 3 outlets; the hook was a Crew Dragon port move |
| Dec 23, Tesla Ep704 | Widow sues over fatal Autopilot crash | 7 | one Also Today sentence |
| Dec 24, Tesla Ep705 | First private Cybercab delivery | 9 | missing from the first draft; the regeneration made it item 1, 93 words, 1 outlet |

Across the month (the same matcher replayed on the listings; headline
matching only, so the first two numbers are floors):

| | SpaceX | Tesla |
|---|---|---|
| Days with a story four or more outlets carried | 23 of 30 | 16 of 30 |
| ...on which item 1 was that story | 11 of 23 | 7 of 16 |
| Outlets item 1 cited (median) | 2 | 1 (one outlet on 15 of 16) |
| Item 1 prose words (median) | 111 | 94 |

So the "whole story" Patrick misses was in the prompt and was not used.

## Why the lead came out thin

Five causes, each verified in code or the committed files.

1. **The model never read most of the lead's outlets.** The full-text fetch
   (`engine.article_text`) gives the biggest story no more slots than any
   other clustered story, clips each page at 2,500 characters and does not
   replace a page that fails or opens on a paywall. Most of the lead's
   outlets reached the prompt as a headline and a teaser.
2. **The listing did not see one story.** The outlet count it prints
   (`engine.story_breadth`) comes from a tight title match. On Dec 23 it
   split the double catch into six groups, the largest eight outlets; on
   Tesla's Dec 8 it split the merger collapse into fifteen groups, the
   largest four; the Cybercab delivery into seven, the largest two. The
   model was told, in effect, that the biggest story of the month was a
   two- to four-outlet story.
3. **The repeat-hook gate demoted the story on the days it was news.**
   `HOOK_RECURRENCE_MIN_DAYS` sends back a hook whose story was told on two
   or more earlier days, and never asked whether anyone reports it today.
   During Flight 16 week it fired on SpaceX Ep196-201 and Ep204. On the
   scrub (Dec 21), the first V3 booster catch (Dec 22) and the first double
   catch (Dec 23) the episodes led instead on a propellant-loading test at
   Pad 39A and, twice, a Crew Dragon port move, while the running-story note
   under the same articles told the model the story may lead.
4. **The briefs capped the lead like every other item.** Both item
   templates allow at most six sentences, and both scripts tell every story
   at most six. Tesla's brief went further: a new development in a covered
   story was to be told "in 1-2 sentences" under another lead, and "change
   course" when a sister show had it.
5. **Tesla scattered its big stories.** Its Also Today line said "every other
   qualifying story", against the shared cap of five, and the lists ran 13,
   41 and 32 items on Ep680, Ep698 and Ep706; other outlets' angles on the
   lead and posts about it landed there one sentence at a time (Ep706 had
   several separate Cybercab-delivery lines and the NHTSA Cybercab probe as
   one sentence each, while its Top 12 opened on X-post trivia). Ep708's
   item 8 was a post that only listed four UN document file names.

What is not the cause: the expansion retry does not lengthen the lead (it
fired on about half of Tesla's episodes and six of SpaceX's, and padded the
tail, Ep708 943 → 1,914 words), and the script ceilings (1,700 and 1,900
spoken words) leave room for a longer lead once the count of items drops.

## What changed (merged Dec 28 as #2066, #2068, #2070)

1. **`engine/lead_story.py`** finds the story the most outlets carry today
   with a looser, seed-centred match: story tokens after the show's own
   furniture is removed (tokens in 10% of its recent headlines) and its
   frequent two-word names are folded ("falcon 9", "data center", "model 3",
   "elon musk"), two shared with the seed, strong members only, at least
   four outlets. Its members carry the real outlet count (raised, never
   lowered), so the listing label, the running-story note and the broad-
   story lints see the story at its size, and the prompt gets one fact line
   naming it and its entries. Deterministic, no model call. Opt-in with
   `lead_story_outlets`; 0 is byte-identical.
2. **`engine.article_text.enrich_lead_story`** reads the lead from up to four
   outlets at 4,000 characters each, before the general fetch, replacing a
   failed or short page with the next outlet; the general fetch skips what it
   read, so the other stories keep their twelve slots.
3. **The repeat-hook gate stands down** when three or more outlets carry the
   hook's story in today's listing (`hook_outlets_today`, metric
   `hook_recurrence_live_outlets`). Replayed: the Dec 21 and Dec 23 Flight
   16 hooks read 8 and 14 outlets and would have stood; a Dec 27 retelling of
   the catch reads 2 and a Dec 12 retelling of the merger 0, so the gate still
   sends those back. Only on shows that opt in.
4. **Both briefs: THE LEAD, TOLD WHOLE.** Item 1 is the hook's story, written
   from every outlet that carries it, its length following the distinct facts
   its sources give together (up to twelve sentences), in a described order:
   what happened with its numbers and names; how it unfolded and what was
   different; what led here; named reactions; what is still unknown; the
   dated next step. Each only where a source states it, never from memory,
   and no sentence about what is missing. A detail another outlet adds goes
   into item 1, never into a second item or an Also Today line. The next one
   or two stories may run to eight sentences; every other item keeps the six.
   An entry the fact line names that reports a different event is its own
   story (the matcher is a headline match and can join two stories that share
   words). SpaceX now counts the lead and up to seven more items (was 8-10);
   Tesla the lead and up to nine (was up to 12). SpaceX takes
   `hook_item_first`, so the item that matches the hook is moved to the top
   when the model put it lower (Ep191, Ep201).
5. **Tesla's brief:** Also Today back to five, and a second outlet's version
   of a told story goes into its item; a new development in a covered story
   is told in full with one clause of what was said before, and may lead when
   three or more outlets carry it; "change course" is gone (the Nov 13 rule:
   a sibling's telling is never a reason to skip a story); a post that only
   lists links or file names, or only reacts, is never an item.
6. **Both scripts:** the lead is the one exception to the six-sentence count,
   told at the depth of its digest item.
7. **The structural retry keeps the lead** (after the first rehearsals, below).
   The retry regenerates the whole digest to repair one defect and was kept
   unless it added a lint defect. On a lead-story show it is now also refused
   when it moves the most-carried story off item 1, or when its hook retells a
   story (two or more recent days, under three outlets today) that the
   original's hook did not (`run_show._retry_lead_regressions`,
   `engine.lead_story.lead_kept`). Only when the original's hook is usable: a
   missing hook is still the retry's to fix (an over-long one is said again by
   itself first, below). On the last 30
   episodes the retry fired on 19 of SpaceX's and 17 of Tesla's, and its
   digest shipped on 15 and 12 of them.

All prompt text describes shapes; there is no example sentence to copy.

## Rehearsals (Dec 28, before the first scheduled run)

- **SpaceX, first run** (Actions run 52220446668): the most-carried story was
  the Starshield jamming reports from Ukraine (six outlets, four read) and it
  led, but the 726-word script told it in three sentences. The run printed no
  digest, so the second run printed one.
- **SpaceX, second run** (run 52222917964): the structural retry, sent back
  because the digest left out a three-outlet launch story, led instead on the
  Flight 16 catch, a story the show had told on six recent days, from three
  rehash articles; it told the Starshield story at item 5 and still left the
  launch story out. It was accepted, because acceptance only looked for new
  lint defects. That is change 7. The run also logs the first digest's lead
  reading (`lead_told_at_first_digest`), so the next one shows what the retry
  changed.
- **Tesla, both runs** (runs 52220497926 and 52223206970): no story reached
  four outlets, so the hook's story led: a long X post told in eight
  sentences.

## Found on the way: story notes under the wrong articles

The prompt marks an article whose story the show has told before ("already
told on Tuesday"), a running story, and an article that is the same story as
another in the list. Those notes were stored by position. After they were
written the date probe re-sorted the list and the stale gate dropped articles,
and the prompt printed each note under whatever article had moved into that
place: a new story could be marked as already told and the old one left
unmarked, and the check that a story is not told as two items read the wrong
articles too. From Nov 28 to Dec 27 both steps ran on nearly every episode of
all 18 shows that carry notes (30 of 30 on Tesla, SpaceX and Vancouver).

Notes now belong to the article and are placed again just before the prompt is
written. Rehearsed on three shows (Dec 28, nothing published; every script
passed the spoken-text gate): 19 of 21 noted articles had moved on Omni View
Top World (run 52229979725), 3 of 3 on Tesla (52229977089) and 2 of 3 on
SpaceX (52229974719). Register entry: `story-notes-follow-articles-2026-12-28`
(readout Jan 12).

## The lead, written on its own

The rehearsals of the changes above still told the lead thinly. With four
outlets read and a brief that asks for all of them, item 1 cited one to three,
told one fact twice and gave the background as "earlier coverage". One model
call writes eighteen stories, an essay, two lists and a claims ledger, and the
day's biggest story gets one share of its attention whatever the brief says.
So the lead is now a step of its own (`engine/lead_writer.py`; `lead_writer:
true` on SpaceX and Tesla), run after the digest is final and before the script
is written from it.

**Two calls, item 1 only.** A *researcher* reads every article the run holds on
the story (up to eight, 8,000 characters each, opening up to six pages the run
had not read), sets aside a piece that turns out to tell another story, and
lists each distinct fact: the exact words that state it, a note, its kind, a
weight. A *writer* tells the story from those notes with the articles beside
them. A lead that no four outlets carry gets the same treatment from the
articles the digest cites and those whose headlines name the same thing, when
they hold 1,500 characters or more.

**Code decides what airs.** A fact counts only when its quoted words are in the
article it names. A sentence ships only when it rests on such a fact, when its
figures, names, days and quotations stand in the articles beside what they
belong to, when it is not an article's own wording (ten words in a row), and
when it tells something the sentences before it did not. A draft with a fault
goes back to the writer once, marked sentence by sentence. The new item
replaces the old one only when it tells no less, still tells its headline,
still tells what the hook promises and has not lost a quarter of its sentences
to these checks; otherwise the digest's own item stays. Every
shipped sentence leaves an entry in the claims ledger. The run log prints the
item it replaced and every sentence it removed.

**How it was chosen.** Seventeen bench runs on the month's sixteen lead days
(Actions "Lead writer bench", `scripts/lead_bench.py`; nothing published):

| Tried | What came back |
|---|---|
| One call, grok-4.3 | 13 of 16 written, thin |
| One call, grok-4.6 | twice the facts, and 95 of 156 sentences repeating eight or more words of an article |
| Two calls, the writer sees only the notes | no copying; clipped sentences that did not join into a story |
| Two calls, the articles beside the notes, one round of an editor's marks | reads as one story; this ships |

The shipped version wrote 15 of the 16 (run 52252824238; Tesla's Nov 30 item is
an analyst's upgrade and its articles are about the merger, so the old item
stays):

| | As published | Written on its own |
|---|---|---|
| Distinct facts (median) | 4 | 9 |
| Words (median) | 100 | 258 |
| Outlets the sentences rest on (median) | | 3 |

**Quiet days.** Ten more days, on which no four outlets carried item 1, came
later, after a rehearsal ran two stories together (below). There the step has
less to work with and more often leaves the item alone: it rewrote four (a
median of 4 facts to 8.5; Starbase's tax agreement went from three facts to
nine). The other six kept the digest's item: two held too little reporting once
an article on another story was set aside, and four drafts failed a check.

**One day, before and after** (Tesla, Dec 8, the merger collapse, sixteen
outlets in the listing). As aired, 93 words and two facts:

> Both companies disclosed the decision in Form 8-K filings dated December 7,
> confirming that their respective board-level special committees had been
> dissolved following the breakdown of negotiations. The filings stated the
> special committees had been negotiating a potential business combination but
> were unable to reach agreement on the terms, including valuation. Tesla added
> that the talks had been terminated, its special committee dissolved and its
> advisers' engagements ended. The announcement came four days after Tesla's
> annual meeting, where chair Robyn Denholm had said discussions were
> progressing but no agreement had been reached.

Written on its own from the same day's articles, 277 words and ten facts
(bench run 52246891790):

> On Monday, Tesla and SpaceX said in regulatory filings they could not agree
> on merger terms, including how to value the two companies. Tesla was first to
> announce the talks had ended, and both firms dissolved the special committees
> that had studied a deal, ending the effort fewer than two months after Elon
> Musk said the committees existed. By Friday's close before the announcement,
> SpaceX was valued at nearly $1.8 trillion and Tesla at about $1.6 trillion.
> Tesla shares had climbed about 19% over the two weeks ending Friday, which
> closed the gap with SpaceX's market value. On Monday, Tesla closed down
> $42.53, or 10.36%, at $368.12, and SpaceX closed down $3.81, or 2.89%, at
> $128.20. Talks were also complicated by a surge in Tesla stock, expected
> regulatory scrutiny in markets such as China and Europe, and SpaceX's role as
> a prominent defense contractor. Elon Musk holds more than 80% of voting
> control at SpaceX and roughly one-fifth of Tesla's stock. On SpaceX's October
> 20 earnings call, Musk first confirmed publicly that both businesses had set
> up special committees of independent directors. Musk supported combining the
> companies but said a conflict of interest kept him from taking part in the
> talks. Tesla's chair said as recently as December 3 that discussions were
> progressing, though an agreement was still out of reach. Commentators had
> called the idea a multitrillion-dollar combination, potentially the biggest
> corporate merger ever. Overlap in AI software, chip design and robotics had
> driven the idea of combining, and the firms still plan to make chips together
> in a project called Terafab. SpaceX said it would keep pursuing its own
> strategy and mission on its own.

**Cost.** 45 seconds and six cents an episode at the median, 54 seconds and eight
cents at most (three small calls), inside one four-minute limit; past it the
old item ships.

## The opening line that cost a lead

A rehearsal of the lead writer on SpaceX (run 52242566093) opened its first
digest on the day's most-carried story, the Starshield jamming reports, from
all four outlets read. Its opening line was 163 characters, 13 over the spoken
ceiling, and the pipeline sent the whole digest back for that one line. The
second digest led on the Dec 22 Flight 16 recovery from three rehash articles
and gave the Starshield story one sentence in Also Today.

An over-long line has sent 120 digests back since Sep 22 (Modern Investing 31,
Omni View 26, First Principles 15, Models & Agents 13, Planetterrian 9, Tesla 5,
SpaceX 4). The other half of the gap: a digest sent back for a different reason
was accepted with a new line of any length. That is how SpaceX Ep185 and Ep199
and Tesla Ep697 and Ep698, all in this review's month, opened on lines of 159 to
178 characters.

`engine/hook_fit.py` now says the line again by itself: one small call writes
three shorter versions, and one is used only when code finds nothing in it that
the old line and its story do not say (no new figure, name, first or outcome; a
limit on a number, a plan and a "not" stay what they were; at least half its
words are the old line's). With no usable version the digest goes back as
before. On the 30 latest over-long lines of the two shows 27 had a usable
version. Only on the two lead-story shows, and only when the script has not been
written yet.

## Rehearsals of the lead writer (Dec 28, nothing published)

- **First version.** Tesla (run 52239943219): item 1 went from 123 words to
  196 and the script told it in seven full sentences. SpaceX (run 52239933956)
  kept the old item, under a rule since relaxed.
- **Second version.** SpaceX (run 52242566093) lost its lead to the opening
  line, above. Tesla (run 52242568629) had an over-long line too and was sent
  back; its lead, one investor's change of mind from one X post, went from 161
  words to 186 and ran ten sentences in the script.
- **Shipped version, SpaceX** (run 52246184184): one digest, not sent back. The
  Starshield jamming reports (six outlets, four read) led it and stayed there.
  Item 1 went from 93 words and four facts to 184 words and eight facts from
  four outlets: what Kyiv says is jamming the terminals, what Starshield is,
  the volunteer who raised the alarm, the regiment said to have been cut off,
  the reported earlier limit on the service's speed, and why Ukraine studies
  the jamming. The script tells it in seven sentences; the first rehearsal of
  the day told the same story in three. Spoken-text gate passed, -16.4 LUFS.
- **Shipped version, Tesla** (run 52246187513): one digest again. Its opening
  line was 151 characters, one over the ceiling, and came back at 120; before
  this change that would have been a second digest. No story reached four
  outlets, so the hook's own story led: the first Cybercab in private hands,
  from three outlets. Item 1 went from 224 words and nine facts to 285 words
  and thirteen: what the owner paid, that the car stops if the monthly fee
  does, that none of the owner's four home chargers fits it, where it may
  drive, what Tesla can do if it is sold on, and the safety agency's probe.
  The script tells it in twelve sentences. Spoken-text gate passed, -16.5 LUFS.

Two small fixes came after these two runs and were read on the bench, not in a
rehearsal: a draft that never says what its headline says is handed back once
(it wrote a lead the bench run before had kept), and a shortened opening line
must say what a figure counts, finish its comparison, keep a target a target
and not point back at something nobody has said yet.

## Instruments

Per episode, from the next run: `lead_story_outlets`, `lead_story_full_text`
(outlets read), `lead_item_is_lead`, `lead_told_at`,
`lead_item_outlets_cited`, `lead_item_words`, `hook_recurrence_live_outlets`,
`lead_told_at_first_digest` (only when the structural retry fired). All of
them read item 1 as it airs, after the lead has been written on its own. The
lead writer records `lead_writer_rewritten` with its `lead_writer_reason` when
the old item stayed, the articles set aside as another story
(`lead_writer_other_story`), the facts found and told, the facts and words
before and after, the outlets, the drafts and the sentences removed;
`digest_hook_shortened` says whether an over-long opening line was said again.
The register entry reads them with the Also Today count, the expansion retry and
the daily audit's Repetitive flag. Predictions (scored at the Jan 11
readout): item 1 is the lead on at least 70% of lead days on both shows;
item 1 cites a median of three or more outlets; item 1 runs a median of at
least 160 prose words; no lost episode; Repetitive no higher than Dec 14-27
(SpaceX 10 of 14, Tesla 6 of 14).

## Risks and what to watch

- **A longer lead can be a restated lead.** The lead's length is bounded by
  its sources' distinct facts and the one-owner-per-fact rule; the
  Repetitive flag on the lead is the check. Two open SpaceX readouts
  (repetition-length-anchor, Jan 4; retry-asks-what-the-digest-holds, Jan 6)
  overlap this window; their entries now say so.
- **Tesla's Also Today cap can shorten a digest under its 1,000-word floor**
  and fire the expansion retry more often. The longer lead should offset it;
  read `digest_expansion_fired` at the readout.
- **False joins.** On the month's listings the matcher picked the right story
  on every big day; on quieter days it occasionally pulls in one article from
  a neighbouring story (Tesla Dec 19: a Dallas launch beside the Round Rock
  crash; SpaceX Dec 2: the FCC approval's aftermath beside the Nvidia
  platform, joined on "orbital data center" before that phrase was frequent
  enough to fold). The four-outlet floor keeps three-outlet coincidences (Dec
  12's two different door lawsuits) from being named at all, and the brief
  tells the model an entry reporting a different event is its own story.
- **Off-beat leads.** Tesla's Dec 10 most-carried story was Rivian's autonomy
  day (eight outlets). The brief makes the most-carried story the usual lead
  only when it passes the show's selection rules.

## Open, not built

- The same lead problem very likely exists on the other news shows (Omni View,
  the cohort). Once the readouts are in, the switches are two lines per show
  (`lead_story_outlets`, `lead_writer`); a show whose digest and script are
  written in one call needs its script written after the digest first.
- Items 2 and 3 are still written by the digest call. On SpaceX about one more
  item a day has three or more outlets, so the step could take a second story
  there; what it costs in length is for the readout to say.
- The shorter opening line runs on the two flagships only. Modern Investing
  sends the most digests back for one (31 since Sep 22), and every show still
  accepts a retry's over-long line unchecked.
- The network-wide repeat-hook gate still never asks about today's coverage
  on shows that have not opted in.
- Tesla's expansion retry padded Ep708 by copying an X post's file list; the
  new "never an item" line covers the shape, but the retry itself still
  accepts any growth in words on Tesla.
- The Dec 4 register entry (flagship-story-selection) read a MISS on Tesla:
  a three-outlet story untold on Ep690, Ep691 and Ep699. Whether those were
  one story or two joined was never read; the lead matcher's replay could
  answer it.
