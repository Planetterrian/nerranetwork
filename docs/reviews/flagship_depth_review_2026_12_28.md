# Flagship depth review — Mon Dec 28 2026

Patrick's ask: the flagships "present a lot of good information, but seem to
miss treating news stories with sufficient depth to present the whole story
with all the important and interesting elements."

Read: SpaceX Daily Ep175-205 and Tesla Shorts Time Ep680-708 (Nov 28 - Dec
27), their metrics files, and each run's prompt listing (the story catalog's
`listed_shows` in the nerra-voices Supabase), replayed through the code.
Register entries: `flagship-lead-depth-2026-12-28` (readout Jan 11),
`story-notes-follow-articles-2026-12-28`, `lead-writer-2026-12-28` and
`item-writer-2026-12-28` (Jan 12); from the second half of the day
`spacex-lists-its-day-2026-12-28`, `missed-stories-2026-12-28`,
`essay-writer-2026-12-28`, `opening-line-alone-2026-12-28` and
`map-names-its-segments-2026-12-28` (Jan 12); from Dec 30
`finished-stories-read-2026-12-30` and `second-reading-2026-12-30` (Jan 13).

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

Patrick is right, and it shows in two places.

**The day's biggest story was told from one or two of its many outlets.** On a
big news day ten to seventeen outlets in the listing carry it, each with
different facts, quotes and context, and the digest told it from one or two of
them in about a hundred words:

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

**The other stories were mostly a headline and a sentence.** The numbered items
after the first, over the same thirty digests of each show:

| | SpaceX | Tesla |
|---|---|---|
| Items | 167 | 383 |
| Words under the headline (median) | 27 | 26 |
| ...items under 30 words | 60% | 55% |
| Items that told nothing their headline did not | 23 (14%) | 131 (34%) |

Nearly every one of them names one link, and the rest of its story stands on
that page. Many of those pages were never opened: the twelve pages a run reads
in full are chosen before the digest chooses its stories.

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

**Three calls, item 1 only.** A *researcher* reads every article the run holds on
the story (up to eight, 8,000 characters each, opening up to six pages the run
had not read), sets aside a piece that turns out to tell another story, and
lists each distinct fact: the exact words that state it, a note, its kind, a
weight. A *writer* tells the story from those notes with the articles beside
them. A *checker* reads each sentence beside the whole of the articles it rests
on, for what no pattern sees: a speed cap set in October and admitted in
December had become a cap "first admitted in October". A lead that no four
outlets carry gets the same treatment from the articles the digest cites and
those whose headlines name the same thing, when they hold 1,500 characters or
more.

**Code decides what airs.** A fact counts only when its quoted words are in the
article it names. A sentence ships only when it rests on such a fact, when its
figures, names, days and quotations stand in the articles beside what they
belong to, when it is not an article's own wording (ten words in a row), and
when it tells something the sentences before it did not. A draft with a fault
goes back to the writer once, marked sentence by sentence. The new item
replaces the old one only when it tells no less, still tells its headline,
still tells what the hook promises and has not lost three in ten of its
sentences to these checks; otherwise the digest's own item stays. The checker is
held to the same rule: a refusal counts only when the words it quotes as proof
are in one of the articles. Every shipped sentence leaves an entry in the claims
ledger. The run log prints the item it replaced and every sentence it removed.

**How it was chosen.** Twenty-two bench runs, by the end on seventeen of the
month's lead days and ten quiet ones, on which no four outlets carried item 1
(Actions "Lead writer bench", `scripts/lead_bench.py`; nothing published):

| Tried | What came back |
|---|---|
| One call, grok-4.3 | 13 of 16 written, thin |
| One call, grok-4.6 | twice the facts, and 95 of 156 sentences repeating eight or more words of an article |
| Two calls, the writer sees only the notes | no copying; clipped sentences that did not join into a story |
| Two calls, the articles beside the notes, one round of an editor's marks | reads as one story; now and then two facts joined into something no article says |
| ...and a checker that sees the passage around each fact | three of its four refusals were false |
| ...and a checker that sees the whole articles and must quote them | four sentences refused beside the 399 that shipped in the last two runs, all four rightly; this ships |

The checker has an exam of its own (`scripts/lead_bench.py --exam`): 49
sentences, 18 of them wrong. It caught all 18 and let 29 of the 31 right ones
stand.

The shipped version (run 52265479914; before → after):

| | 17 lead days | Ten quiet days |
|---|---|---|
| Written on its own | 14 of 17 | 8 of 10 |
| Distinct facts (median) | 4 → 8 | 4 → 8.5 |
| Words (median) | 97 → 224 | 140 → 213 |
| Outlets the sentences rest on (median) | 3 | 2 |

On four of the five other days the articles held too little on the story; on the
fifth the old item already told more.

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

Written on its own from the same day's articles, 254 words and eight facts (same
run):

> On Monday Tesla and SpaceX said in regulatory filings they could not agree
> on merger terms, including how to value the two companies, and Tesla shares
> fell more than 10 percent. Tesla announced the end of the talks first, and
> both firms dissolved the special committees that had examined a deal, ending
> the effort fewer than two months after Elon Musk revealed the committees
> existed. By Friday’s close before the announcement, SpaceX was valued at
> nearly $1.8 trillion and Tesla at about $1.6 trillion. A narrower gap in
> market values complicated agreement on how many SpaceX shares Tesla
> investors would get for each Tesla share in the all-stock deal the market
> had anticipated. Besides valuation, the companies expected regulatory
> scrutiny in places such as China and Europe, and SpaceX’s defense work was a
> further complication. SpaceX said it will keep carrying out its own strategy
> and mission without a combination. Musk holds more than 80% of voting
> control at SpaceX and controls roughly one-fifth of Tesla’s stock. On the
> October 20 SpaceX earnings call, Musk first publicly confirmed that both
> businesses had set up special committees of independent directors. Musk
> supported combining the companies, yet a conflict of interest kept him out
> of the talks. As recently as December 3, Tesla’s chair had said discussions
> were progressing even though an agreement was still out of reach. Shared
> work in AI software, chip design and robotics had driven the idea of
> combining, and they still mean to make chips together under a project called
> Terafab.

**Cost.** 44 seconds and seven cents an episode at the median, 71 seconds and ten
cents at most, inside one four-minute limit; past it the old item ships.

## The other stories, each from its own page

The short items then got the same step (`engine/item_writer.py`; `item_writer: 8`
on SpaceX and Tesla, the most items a run writes again). It opens the page an
item names, with up to four more listed articles on the same thing, and writes
the item with the same three calls and the same checks. Only items under 60
words are tried, and a new one holds at most 110 words and eight facts. A fact
the lead or an earlier item tells is not told twice. An item whose page cannot
be read, or holds no more than the item already says, stays as it was.

On ten past days (Actions "Item writer bench", run 52265479883) 37 of the 54
short items came out fuller; 16 of the other 17 had no readable article on their
story. The 37, before → after: words 38 → 104, distinct facts 1 → 4 (medians).
Two of them:

| As aired | Written from its page |
|---|---|
| The direct-to-cell offering now reaches customers in the island nation. | On Wednesday, SpaceX confirmed that Starlink Mobile, its satellite-to-phone service meant to keep phones connected beyond ordinary cell towers, is now available in Seychelles through Airtel. Starlink said on X that Airtel customers can send texts and use messaging apps even where there is no conventional cellular coverage. People travelling between islands, in remote areas or on the water can stay connected off the tower grid with a compatible phone and a clear view of the sky. Airtel launched the service in Seychelles earlier in December, the third African market after the Democratic Republic of Congo and Uganda. Airtel Africa and SpaceX announced the partnership in December 2025, meant to cover Airtel’s 14 African markets, subject to local approvals. |
| Einride has begun operating the first vehicles from its record order of 500 Tesla Semis. | Einride has put its first Tesla Semi trucks into use in Los Angeles, beginning a 500-truck order with Tesla announced in August. At least eight Tesla Semis are already running in Los Angeles. The order is valued at about $125 million, Tesla’s largest Semi order so far, with trucks going out in phases over 24 months. The trucks will serve Amazon and other Einride customers on freight corridors in California, Texas, New Jersey, Illinois, and Georgia. Einride said most of the 500 electric trucks are expected to enter service in 2027. |

**Cost.** 83 seconds and 18 cents an episode at the median, inside a four-minute
limit of its own. The script grows with the digest, under the ceilings it has
(1,700 and 1,900 spoken words).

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
before. On the 30 latest over-long lines of the two shows 26 had a usable
version. Only on the two lead-story shows, and only when the script has not been
written yet.

## Rehearsals of the new steps (Dec 28, nothing published)

Six rounds on both shows. What a round showed was fixed before the next one.
Every script passed the spoken-text gate, at -16.4 to -16.7 LUFS.

| Round | SpaceX Daily | Tesla Shorts Time |
|---|---|---|
| 1 | Kept the old lead, under a rule since relaxed (52239933956) | Lead 123 → 196 words, seven full sentences in the script (52239943219) |
| 2 | Lost its lead to a 163-character opening line, above (52242566093) | Its long opening line cost a second digest too; the lead, one investor's change of mind from one X post, 161 → 186 words (52242568629) |
| 3 | Starshield jamming from four outlets: 93 → 184 words, four facts → eight; seven sentences in the script, where the day's first rehearsal had told it in three (52246184184) | First private Cybercab: 224 → 285 words, nine facts → thirteen; its opening line came back at 120 characters instead of costing a digest (52246187513) |
| 4 | Four facts → nine, ten sentences (52249163376) | Ran a report of 200 parked Cybercabs together with the first private delivery. The researcher now sets aside an article that tells another story, and ten quiet days joined the bench (52249166183) |
| 5 | 84 → 156 words, four facts → six, six outlets. A seventh outlet's piece on the same story was told again as a brief, so the lead now also reads listed articles whose headlines name the same thing (52252822084) | A quiet day: 230 → 253 words, eight facts as before (52252825126) |
| 6, with the other stories and the checker | Starshield jamming from five outlets: 159 → 209 words, six facts → ten. The digest numbered only two stories after it, both long enough, so the item step had nothing to do; eleven others got one line or none (52265542763) | All seven short items written again, 14 → 99 words on average, 6 facts → 24 in all, and the script came to 1,497 words against a month's median of 1,110. The digest had gone back once for a hook told on December 25; its new lead, one X post on 200 parked Cybercabs, had too little reporting and stayed (52265538990) |

The sixth round showed three things the steps do not reach:

- **A story outside the numbered list is never opened.** SpaceX's digest of
  December 28 numbered three of its fourteen stories and gave the rest one bold
  line: the plan to retire Falcon 9 and Crew Dragon, 27 Starlink satellites
  from Vandenberg, a new factory in Southaven. Over the month 9 of 30 SpaceX
  digests numbered five stories or fewer (Tesla: none under eight). The
  numbered list is the digest call's own choice, so this is for the brief.
- **A repeated story took its section's heading with it.** AI & Compute opened
  with the post that Also Today had told; the strip removed the whole block,
  heading included, and the three stories under it read as part of The
  Counterpoint. The heading now stays for the stories after it
  (`engine/generator.py`; none of 220 committed digests from two weeks
  changes).
- **The essay is still written from the headline.** Tesla's First Principles
  took up the U.S. grid security rule and spoke of "compliance metrics" and
  "islanding capability". The item three stories earlier, now written from the
  article, says what the rule is: a bar on equipment from China and other
  countries under an arms embargo.

## The first episodes with the writers (Dec 28)

SpaceX Ep206 and Tesla Ep709 were the first to air with the lead and the item
writers on.

| | SpaceX Ep206 | Tesla Ep709 |
|---|---|---|
| The lead, before → after | 161 → 183 words, seven facts → nine | 180 → 210 words, 14 of the 18 facts its articles hold |
| Numbered stories | 3 | 12 |
| ...in 60 words or more | 3 | 8 (the month's median: 2) |
| Short items written again | none to write | 4 of 6 |
| Script | 1,042 words | 1,516 words |
| Claims | 17, all verified | 30, all verified |

Tesla's is the episode this review asked for. Its household power launch in
Britain, the recalls in China and an import ban proposed in Argentina went from
18 words each to 64, 112 and 108. SpaceX's is not. Its digest numbered three
stories of the 38 articles in its prompt; the factory it bought in Southaven,
Musk's claims for Grok at chip design and a bill to pause its federal funds went
untold. The next five sections are what the two episodes led to.

## What the digest leaves out

Asked for eight stories and for each of them in full, in one answer, the digest
call tells three or four and gives the rest a bold line or nothing. Three
changes:

1. **SpaceX's brief asks for the list** and leaves the telling to the pages:
   every story with an article behind it, up to eight in Top News and the AI
   ones in AI & Compute, one or two sentences each. The item writer takes up to
   twelve of them (`item_writer: 12`, was 8).
2. **A second reader names what is missing** (`engine/missed_stories.py`;
   `missed_stories: 3` on SpaceX, 2 on Tesla). One call reads the listed
   articles beside the finished digest and names the stories it does not tell.
   Code checks each name and figure against the article, and that no item and
   no recent headline of the show tells the story. A story that names something
   its articles do not is written once more without it: on Dec 20 one such word
   each (NASA, California, Florida) had cost all three. One whose page opens becomes
   an item, which the item writer then tells; one whose page does not open gets
   a sentence in Also Today. A digest of fewer than eight stories is filled up
   to eight.
3. **The expansion retry stands by.** It asks a thin digest for more words and
   had fired on 14 of Tesla's last 31 episodes and six of SpaceX's. On Dec 28 it
   took SpaceX from 581 words to 943 on the same three stories, too long for the
   item writer to touch. Its floors are now 500 and 700 words (were 640 and
   1,000), under every first draft of the month.

On thirteen past days (Actions "Missed stories bench", run 52294561716) the second
reader added 19 items and six sentences, at least one on every day, for two cents
and under half a minute a day. Read by hand, about two in three are plainly worth
their place: Germany's Assisted Driving rollout, $250 billion of Nvidia chips,
public Cybercab rides in Dallas. The rest are small.

## One fault, and the whole day drawn again

A digest with a structural fault is sent back once, and what comes back is
another draw of everything: it mends the fault it was asked to and loses
stories nobody asked about. Over the month SpaceX drew 19 of its 30 digests
again and Tesla 17. SpaceX's usual reason, on 15 days, was an opening line on a
story the show had told on two or more earlier days; the second draft shipped on
twelve of them, and the median was 15% shorter than the first. The first
rehearsal of the steps above lost its episode that way (run 52283056009): the
second draft came back at 4,237 characters for 6,943, and the script fell under
the floor.

- **The opening line moves by itself.** `engine/hook_fit.py` (`other_opening`)
  writes it on another of the day's stories, that story goes first, and nothing
  else in the digest changes. On a day with a most-carried story, only that one
  can take the line. On 24 past days (Actions "Lead writer bench", run
  52297044478) all 24 had a usable line, each read beside its story.
- **A missing story is added, not asked for again.** The second reader does it,
  unless the story is the one most outlets carry.
- **A second draft that keeps under three quarters of the first one's stories is
  refused.**

Of the month's 36 second draws these would have left about two on SpaceX and
six on Tesla.

## An opening line that says more than its story

The opening line is written with the digest, before any story is told in full,
and it is the one sentence every listener hears. The lead's checker read the
last 60 published ones, each beside the story it opened. It refused 19; read by
hand, 12 of those do say more than the story:

| Aired | Its own story |
|---|---|
| "Arizona clears Tesla to run driverless Robotaxis in eight Phoenix-area cities [...]" (Tesla, Dec 18) | cleared to test them with no one in the driver's seat |
| "SpaceX engineers have cleared the core technical barriers to orbital compute [...]" (SpaceX, Nov 29) | Elon Musk says they have |
| "SpaceX caught both the Super Heavy booster and Ship sequentially in one mission, proving full orbital recovery is now operational." (SpaceX, Dec 26) | a first, and nothing about operational |

Every day's line is now read that way once its story is finished, and one that
says something else is written again as the story has it (`true_opening`). It
tells the news of the story's first sentences: a rehearsal had put a true line in
place of an untrue one, but of a step two months old. A line stays as it was when
no truer one passes the same checks. The episode's title is written with the old
line and often says the same ("Orbital Compute Cleared"), so it is asked for
again with the new one. On the last bench (run 52297044478)
17 of 61 lines, one of them that rehearsal's, said more than their story and 16
got one that does not, in ten to twenty seconds. None came for Europe's parking
rules, a story that says FSD and never Tesla: all four were refused for "Tesla".
The company a show is named after may now be named.

## The closing essay

Both shows end on an essay (Tesla First Principles, SpaceX's Engineering Deep
Dive). It is about a fifth of the digest and was written in the digest call. Of
the month's sixty, one rested on an article the run had read, and 15 of the
audit's 37 Repetitive flags quote one. SpaceX explained the tower catch on five
days (Nov 28, Nov 30, Dec 16, 24 and 27): the record of what a show has explained
keeps titles, and these essays have none.

`engine/essay_writer.py` (`essay_writer: true` on both) now runs when it is
known what the episode tells. One call asks three questions a listener is left
with: how or why something in the day's stories works. A web search finds pages
that explain the first, and the second and third are tried when those pages do
not hold the answer. One writer reads the pages and explains the answer step by
step, under the lead's checker and its checks in code. Past essays are now
remembered by their first sentence.

| Tried on eleven to thirteen past days | What came back |
|---|---|
| A researcher's notes, and a writer who sees only the notes | true, and a list of facts nobody could follow by ear |
| The same with the pages beside the notes, told to explain | half of eleven worth hearing |
| The same at medium effort | every call over its time limit |
| One writer who reads the pages, finds the answer and explains it | 12 of 13 written, 116 to 200 words; this ships (run 52287710482) |

It takes 80 seconds and seven cents a day at the median. One of them (Dec 22).
As aired:

> The ISS external cooling loops use ammonia as the working fluid to transport
> heat from internal systems to external radiators. Loop B’s unexpected pump
> shutdown forced immediate load shedding to Loop A, which continued to handle
> life-support and critical hardware. [...]

Written from pages on the subject:

> The International Space Station has to throw away the heat that people,
> computers and experiments make, or the air inside would get too hot to live
> in. In the vacuum around the station there is no air to carry heat away, so
> big radiator panels on the outside shine the heat into space as infrared
> light. Inside the living modules, water loops pick up that heat because water
> holds a lot of heat and is not poisonous. Those water pipes cannot run outside,
> because the station swings from baking sun to deep shadow and water would
> freeze in the lines. So the water only goes as far as metal heat exchangers on
> the hull, where it hands the heat to a second loop that stays outside. That
> outside loop is filled with ammonia because ammonia stays liquid even when it
> is extremely cold, so the pumps can still move it. [...]

## Where a listener loses the thread

Smaller faults, found by reading the two episodes and the rehearsals as someone
who hears them once:

- **A map of names nobody hears again.** The sentence after the opening told
  what is coming, segments included ("then the Counterpoint"), while the scripts
  are told not to announce a segment. Over two weeks of news shows 64 of 90
  such names were never spoken again. A segment is now named only when the
  script says its name later (`engine/intros.py`, every news show).
- **An opening line that names nobody.** Tesla's opened on the first private
  buyer of a Cybercab; its first story then began with Matt Holm, president of
  the Tesla Owners Club, and never said he is that buyer. The first sentence
  now names the one at the centre of the opening line. Asked to name whatever
  the line had left out, two rehearsals opened on "Ukraine is the country where"
  and "is the agency on the certification case", so it asks for that one only.
- **A car without wheels.** Tesla's episode of the day opened on "its first
  wheel-less Cybercab", short for one with no steering wheel. The word is mended
  before the opening line is read, which also titles the video and the feed item.
- **Seven digits read out.** A figure of more than three digits that matter is
  rounded in the script; years, dates, model numbers and the share price stay.
- **A second article on the story, not read.** The deadline for Tesla's British
  power licence, March 11, stood in a second article whose headline shared too
  few words with the item's. An article that no other item claims is now read
  with the item that holds three or more of its words.
- **Two outlets that disagree.** One had Tesla selling power in Britain, the
  other had it still to start, and the item said both. The researcher and the
  writer now tell one of the two, and the checker refuses a thing told as done
  that another article shows is still to come.
- **A name that is no outlet.** "Howl dot link" was read out as a source: it is
  Google News's name for pages behind a link shortener. Such an entry carries
  no publisher and no page. The two flagships no longer take them; over 45 days
  they were 88 of the listed articles on twelve shows, 17 of them aired.

## Rehearsals of all of it (Dec 28, nothing published)

| Run | What came back |
|---|---|
| Tesla 52269830397, SpaceX 52271919993 | The second reader and the essay writer on for the first time: both passed, scripts of 1,370 and 1,142 words |
| SpaceX 52283056009 | Skipped: a second draft of the whole digest, above |
| Tesla 52283059183 | Passed on 955 words. A rehearsal after the day's episode saw only the news the episode had left over; it now reads the news as the episode did (`content_tracker.rehearse`) |
| SpaceX 52287729321 | Passed on the full day's news. Lead 135 → 281 words, five facts → nine; three short items 13 to 26 words → 96 to 118; one missing story added (Grok on chip design); an essay on why a Starlink dish loses the satellite when it moves too fast; all 36 claims verified; script 957 words, -16.3 LUFS |
| Tesla 52287732442 | Passed. Lead 176 → 220 words from four outlets; nine of eleven stories told in depth; two missing stories added (1,375 reported U.S. robotaxi crashes, recalls in China counted twice); an essay on how a railroad crossing's lights know a car is waiting, after the day's rail-crossing story; 43 of 45 claims verified; script about 1,740 words, -16.6 LUFS |
| SpaceX 52292950173 | Passed, with the opening line read beside its story for the first time. Lead 101 → 271 words, four facts → ten; two short items 21 and 17 words → 106 and 94; two missing stories added (the Southaven factory, Starbase's tax deal); an essay on why the crawler that carries Starship moves at one mile an hour; script 1,052 words, -16.4 LUFS. The corrected opening line told a step two months old |
| Tesla 52292953506 | Passed. Lead 208 → 243 words, 15 of the 21 facts its articles hold; three of five short items written again; two missing stories added (a U.S. rule on foreign grid batteries, the share of recalls in China counted twice); an essay on counting the empty squares past a crossing before driving on; script 1,372 words, -16.6 LUFS |
| SpaceX 52297064631, Tesla 52297068356 | Neither finished: xAI refused every call from 12:47 UTC. What changed since the two above (how the opening line is written and chosen, and the words mended before it is read) has been read on the bench and in the tests only |

Read as someone who hears them once, the leads of the last complete pair hold the
whole story and are still a flat run of facts, one sentence as long as the next.
Tesla also told its British power licence twice in Also Today.

## The first whole day (Dec 29)

SpaceX Ep207 and Tesla Ep710 were the first to air with every step on.

| | SpaceX Ep207 | Tesla Ep710 |
|---|---|---|
| The lead, before → after | 107 → 284 words, four facts → thirteen | 175 → 213 words, all 11 facts its articles hold |
| Numbered stories | 5 (Ep206: 3) | 11 |
| ...in 60 words or more | 4 | 10 (the month's median: 2) |
| Short items written again | 4 of 5, 93 → 434 words | 7 of 8, 158 → 702 words |
| Stories the digest had left out, added | 2 | 1 |
| Script | 1,316 words | 1,614 words |
| Claims | 38 of 40 verified | 53, all verified |

On the page this is what Patrick asked for. Two things went wrong between the
page and the listener.

**The script wrote the finished stories again.** Its prompt still held the rule of
the days when a digest was notes: source material, not a draft, write every
sentence yourself. It thought for four minutes about how to say clear sentences
differently. "The buyer is Matt Holm, a Texas real estate agent" aired as "Matt
Holm, CarScoops reports, is a Texas real estate agent …, the private buyer who
took that first steering-wheel-less Cybercab", and sixteen of Tesla's stories had
their outlet wedged between two commas after the subject, the only place the rules
had left it. The two flagships now hand the script a copy to read from
(`engine/reading_copy.py`): every story by its sentences, who reported it said
once in one of them, figures rounded to what an ear can hold, the day's fullest
posts and no others. The prompt asks for it to be read
(`_shared/finished_stories.txt`) and leaves the script its own few sentences: the
map, the first of the lead, the teaser, a Sunday's look back. A digest's words in
the script were a fault from Sep 5 to 12, when they were notes; here they are the
point, so `script_digest_overlap_pct` goes from 10 and 22 to over 50 on these two
shows. Four scripts of Dec 28 and 29 written that way (run 52660498741) told the
stories in order and nearly word for word, in 21 to 45 seconds each.

**What no writer had touched, nobody had read.** Tesla told its listeners that
China has shipped 50,000 humanoid robots; the page says that many are expected to
ship this year, and the checker had refused exactly that sentence in the writer's
draft a minute before the old item, which said the same, was kept. It also gave
BYD's 2.26 million electric cars to 2026; they were sold in 2025. (Both are
corrected on every page and feed; the audio keeps them, with the correction in
the next show notes.) The checker read only what the writers wrote. Now every
other line of the finished digest is read beside the page it cites, headlines and
posts included (`engine/second_reading.py`), and a line the page contradicts is
written again from it, checked, and left out when that fails twice.

On the digests of Dec 27 to 29 (run 52662242003) that was 145 lines, of which 22
were found wrong. About fifteen would have left a listener with something false: a
satellite of the Pentagon's network told as a Starlink, a facility "is rewriting"
that was already rebuilt, an "oncoming" truck that was not, a first-ever claim the
page does not make. Four were pedantic, and three came from pages rewritten since.
It takes 17 to 37 seconds and about nine cents a digest. Which lines it can judge
depends on which pages open that day: on two runs over one SpaceX digest it found
three faults and none, because a page that opened the first time did not the second.

### Rehearsals of the two (Dec 30, nothing published)

One of each show, read whole:
[SpaceX](https://github.com/Planetterrian/nerranetwork/actions/runs/52664110309),
[Tesla](https://github.com/Planetterrian/nerranetwork/actions/runs/52664113121).

| | SpaceX | Tesla |
|---|---|---|
| Lines the second reading read | 21 | 39 |
| ...found wrong, and put right from the page | 1 | 4 |
| Claims verified | 30 of 30 | 45 of 45 |
| Script | 951 words, 6:42 | 1,481 words, 9:45 |
| Spoken-text gate | pass (0.90) | pass (0.97) |
| Loudness, true peak | -16.3 LUFS, -1.1 dBTP | -16.5 LUFS, -1.8 dBTP |

Every story was read in its order and to its end. The five lines put right would
have aired: SpaceX "will add" 37% of the country's new data-center capacity where the
analyst says it could, Tesla's plant "advances with tax incentives" that are only
recommended, 13,000 yuan for first-time buyers that any individual buyer gets,
after-tax pay called average wages, and (a small one) when the app asks about
Bluetooth. SpaceX had a thin day of news, so its script is the shorter for it.

What the copy itself did wrong was mended after them, each with a test on the
sentence that showed it: an outlet's name put inside Musk's quotation; "$29,990"
rounded to the $30,000 it was being compared with; "Tesla's proposed about 3.1
billion dollar"; "the post states" and "the article examines", where a listener has
no page in front of them; two posts with nothing in them; and a lead whose first
sentence kept only the higher of the two figures the change ran between. On 119
digests since November the mended copy reads 12 differently, all of them as meant.
Four scripts written from it (run 52667296104) keep every story whole; one sentence
of some 250 is missing. The year is now said one way: the scripts had alternated
between "two thousand twenty-six" and "twenty twenty-six" from day to day, so code
settles it.

### The first episodes read from their finished stories (Dec 30)

| | SpaceX Ep208 | Tesla Ep711 |
|---|---|---|
| The lead | 245 words, 10 facts, five outlets | 240 words, 8 facts, three outlets |
| Short items written again | 1 of 3 | 5 of 6, 129 → 552 words |
| Lines the second reading found wrong, all put right | 0 of 20 | 6 of 37 |
| Claims verified | 28 of 28 | 48 of 48 |
| Script | 1,006 words, 6:53 | 1,591 words, 10:42 |

Both read their stories in order, in the digest's own sentences. Two slips aired on
Tesla. The prompt let the reader keep "only the part that is new" of a sentence that
repeats something, and it cut the 3.7 million the opening line had given out of the
middle of one: "The agency estimates that as nearly every Tesla sold". A sentence
with anything new in it is now read whole. And "the poster believes" was read without
a name; the copy now says whose post it is. Both hold in a test script of each
episode (run 52748266885, about 7 cents).

Still thin: two SpaceX items stayed at one or two sentences, because the page of one
gave no facts and the other rests on a single post on X.

## Instruments

Per episode, from the next run: `lead_story_outlets`, `lead_story_full_text`
(outlets read), `lead_item_is_lead`, `lead_told_at`,
`lead_item_outlets_cited`, `lead_item_words`, `hook_recurrence_live_outlets`,
`lead_told_at_first_digest` (only when the structural retry fired). All of
them read item 1 as it airs, after the lead has been written on its own. The
lead writer records `lead_writer_rewritten` with its `lead_writer_reason` when
the old item stayed, the articles set aside as another story
(`lead_writer_other_story`), the facts found and told, the facts and words
before and after, the outlets, the drafts, the sentences removed and those the
checker refused (`lead_writer_misread`); the other stories record
`item_writer_tried`, `item_writer_rewritten` and the same words, facts and
refusals summed over the items; `digest_hook_shortened` says whether an
over-long opening line was said again. The later steps record
`missed_stories_named`, `_added` and `_short`; `essay_writer_rewritten` with its
reason, questions, sources and words; `digest_hook_moved` for an opening line
that went to another story; and `digest_hook_untrue` and
`digest_hook_corrected` for one read beside its story.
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
- **Fuller items make a longer script.** Nine or ten items of about a hundred
  words are 500 words more than before. The script ceilings hold the episode;
  what gives way under them is for the first week's listens.
- **A page can be wrong, or older than its headline.** The step tells what the
  page says and nothing else; it does not weigh one outlet against another.
- **A thin day has less behind it.** The expansion retry no longer pads a
  digest above 500 (SpaceX) or 700 words (Tesla); the second reader fills it
  with stories instead. Should it find none, the script is short, and under 600
  or 840 words the episode is skipped. Read the script's words and
  `missed_stories_added` on the shortest days.
- **More steps after the digest.** The five of them take about five minutes on a
  usual day and sixteen in the worst case. Each stops at its own time limit and
  leaves what it was given, and none starts when the episode's own budget is
  short.
- **False joins.** On the month's listings the matcher picked the right story
  on every big day; on quieter days it occasionally pulls in one article from
  a neighbouring story (Tesla Dec 19: a Dallas launch beside the Round Rock
  crash; SpaceX Dec 2: the FCC approval's aftermath beside the Nvidia
  platform, joined on "orbital data center" before that phrase was frequent
  enough to fold). The four-outlet floor keeps three-outlet coincidences (Dec
  12's two different door lawsuits) from being named at all, and the brief
  tells the model an entry reporting a different event is its own story. The
  lead writer's researcher sets such an article aside, and code refuses a
  sentence that runs two dated events together.
- **Off-beat leads.** Tesla's Dec 10 most-carried story was Rivian's autonomy
  day (eight outlets). The brief makes the most-carried story the usual lead
  only when it passes the show's selection rules.

## Open, not built

- The same lead problem very likely exists on the other news shows (Omni View,
  the cohort). Once the readouts are in, the switches are two lines per show
  (`lead_story_outlets`, `lead_writer`) and a third for the other stories
  (`item_writer`); a show whose digest and script are written in one call needs
  its script written after the digest first.
- **The day's second-biggest story** gets an item's 110 words from up to five
  pages, not a lead's 260 from eight. On a day with two big stories the second
  could be told as a lead is.
- The Counterpoint and Tesla's Short Spot are still the digest call's own text,
  read beside their page since Dec 30 and no longer than before.
- About three short items in ten name a page the run cannot read. A search for
  another outlet on the same story could fill them.
- The digest call still writes an essay that the essay writer then replaces. A
  shorter brief for it would leave the call more room for the stories.
- A line whose page does not open is still read beside its headline only, about
  one story in five.
- Four slips of the digest writers' own grammar and dates aired on Dec 29 ("Reality
  View the visualization of the road", a launch "later this year" that is in 2027).
  Each sentence was true to its page; nothing reads them for sense alone.
- **A sentence can lose its neighbour.** The checker takes out a sentence and
  leaves the next one, which may have leaned on it ("Guided sales of $33 billion to
  $37 billion", whose the refused sentence said). The second reading already knows
  how to write a line again from its page; the item writer could ask it for these.
- A corrected headline can lose its subject ("37% of 2027 U.S. additions").
- The lead still takes a specification list whole (the names of six orbits), and an
  essay said silicon where its page said quartz.
- The opening line's three checks (too long, already told, says more than its
  story) run on the two flagships only. Modern Investing sends the most digests
  back for an over-long one (31 since Sep 22), and every other show still
  accepts a retry's unchecked.
- Two faults still send a whole flagship digest back: a story told as two items,
  which code could join, and an opening line a sister show led with.
- Google News's link-shortener entries are off on the two flagships only; ten
  other shows still list them.
- **The claims gate can miss a quote that is there.** `engine.claims.fuzzy_contains`
  slides its window by half the quote's length, so whether an almost exact quote
  is found depends on where in the page it stands: with one stray mark in it, 76
  of 240 simulated quotes were not. It is every show's gate, so it wants its own
  change with a replay. It marked 71 of the last month's 5,400 claims
  `unverified_quote_mismatch`; how many of those are this is not known.
- The network-wide repeat-hook gate still never asks about today's coverage
  on shows that have not opted in.
- Tesla's expansion retry padded Ep708 by copying an X post's file list; the
  new "never an item" line covers the shape, but the retry itself still
  accepts any growth in words on Tesla.
- The Dec 4 register entry (flagship-story-selection) read a MISS on Tesla:
  a three-outlet story untold on Ep690, Ep691 and Ep699. Whether those were
  one story or two joined was never read; the lead matcher's replay could
  answer it.
