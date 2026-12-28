# Flagship depth review — Mon Dec 28 2026

Patrick's ask: the flagships "present a lot of good information, but seem to
miss treating news stories with sufficient depth to present the whole story
with all the important and interesting elements."

Read: SpaceX Daily Ep175-205 and Tesla Shorts Time Ep680-708 (Nov 28 - Dec
27), their metrics files, and each run's prompt listing (the story catalog's
`listed_shows` in the nerra-voices Supabase), replayed through the code.
Register entry: `flagship-lead-depth-2026-12-28` (readout Jan 11).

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

## What changed (draft PR, rehearsed before merge)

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
   missing or over-long hook is still the retry's to fix. On the last 30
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

## Instruments

Per episode, from the next run: `lead_story_outlets`, `lead_story_full_text`
(outlets read), `lead_item_is_lead`, `lead_told_at`,
`lead_item_outlets_cited`, `lead_item_words`, `hook_recurrence_live_outlets`,
`lead_told_at_first_digest` (only when the structural retry fired). The
register entry reads them with the Also Today count, the expansion retry and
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
  the cohort). Once the readout is in, the switch is one line per show.
- The network-wide repeat-hook gate still never asks about today's coverage
  on shows that have not opted in.
- Tesla's expansion retry padded Ep708 by copying an X post's file list; the
  new "never an item" line covers the shape, but the retry itself still
  accepts any growth in words on Tesla.
- The Dec 4 register entry (flagship-story-selection) read a MISS on Tesla:
  a three-outlet story untold on Ep690, Ep691 and Ep699. Whether those were
  one story or two joined was never read; the lead matcher's replay could
  answer it.
