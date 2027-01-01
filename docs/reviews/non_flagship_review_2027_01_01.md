# The shows that are not SpaceX or Tesla: review of Jan 1 2027

Patrick, Jan 1 2027: "As we did review the flagships recently and make
improvements, please review all the other shows and make improvements to
them as necessary", and "Continue to make all shows amazing in their
respective fields."

The flagship review is `flagship_depth_review_2026_12_28.md`. This one reads
every other show over its last 14 episodes (to Dec 31 2026), ranks them by
audience and by fault, and changes the four where the fault was clear and the
cure was already proven or deterministic. The rest are listed with what was
found and what would come next.

## 1. How the shows stand

Audit: mean of the daily audit's score over each show's last 14 audited
episodes, and how many of the scored ones it called Repetitive
(`api/editorial_score_history.json`; for a weekly show that window reaches
back to October). Downloads: OP3, 30 days to Dec 30 (`api/op3_stats.json`).
Script: median spoken words over the last 14 episodes against the YAML
target. Second draft: episodes of those 14 whose first script fell under the
publish line and was written again. Digest retry: episodes whose digest was
sent back to be lengthened.

| Show | Downloads 30 d | Audit | Repetitive | Script / target | Second draft | Digest retry |
|---|---|---|---|---|---|---|
| Models & Agents for Beginners | 1,382 | 6.2 | 9 of 13 | 980 / 1,000 | 6 | 13 |
| Models & Agents | 1,082 | 7.0 | 2 of 13 | 1,496 / 1,200 | 0 | 12 |
| Omni View | 621 | 7.0 | 7 of 13 | 2,296 / 1,400 | 0 | 0 |
| Modern Investing | 600 | 6.2 | 8 of 13 | 1,358 / 1,800 | 0 | 5 |
| Fascinating Frontiers | 510 | 6.6 | 7 of 13 | 1,086 / 1,400 | 7 | 12 |
| Planetterrian Daily | 439 | 6.1 | 10 of 13 | 906 / 1,600 | 12 | 14 |
| Unintended Consequences | 423 | 7.3 | 8 of 13 | 825 / 1,100 | 2 | 14 |
| AI Chips & Data Centres | 410 | 7.3 | 7 of 13 | 1,690 / 1,400 | 0 | 2 |
| First Principles Daily | 404 | 6.9 | 6 of 13 | 950 / 1,200 | 1 | 5 |
| MAG 7 Daily | 387 | 7.1 | 6 of 13 | 1,471 / 1,250 | 0 | 0 |
| Vancouver Daily News | 300 | 7.0 | 6 of 14 | 1,438 / 1,450 | 0 | 6 |
| Prediction Markets Daily | 257 | 7.4 | 3 of 13 | 1,535 / 1,400 | 0 | 0 |
| Top World News | 247 | 7.0 | 4 of 13 | 1,591 / 1,750 | 0 | 6 |
| Привет, Русский! | 121 | 6.8 | 2 of 12 | 652 / 800 | 8 | 0 |
| Peptides Weekly | 118 | 7.7 | 2 of 12 | 1,529 / 1,200 | 0 | 1 |
| The DP Pod | 101 | 7.5 | 2 of 12 | 1,865 / 1,550 | 0 | 8 |
| Environmental Intelligence | 65 | 5.5 | 10 of 12 | 783 / 900 | 2 | 8 |
| Финансы Просто | 50 | 5.4 | 7 of 12 | 653 / 1,000 | 12 | 3 |
| Longevity Weekly | 36 | 7.5 | 4 of 13 | 1,668 / 1,200 | 0 | 0 |
| Collingwood Weekly | 14 | 6.8 | 4 of 12 | 1,240 / 1,150 | 2 | 0 |
| Offshore North | 2 | 6.2 | 6 of 11 | 996 / 1,500 | 3 | 7 |

For scale: SpaceX Daily 6,061 downloads, Tesla Shorts Time 2,529. Since their
writers went in on Dec 28-30 SpaceX scored 7, 7, 7 (it had averaged 6.3) and
Tesla 7, 6, 6.

The five regional Omni View desks are not in the table: they are
members-only, have not run since Oct 15 (Ep23) and so have nothing to read.

Two groups fall out of the table.

**The one-call shows hold up.** AI Chips, MAG 7, Prediction Markets,
Vancouver, Top World, Peptides, Longevity, Collingwood and Omni View write
digest and script in one call on grok-4.7. Apart from two Collingwood weeks
none of them wrote a second draft, their scripts reach their length, and all
but Collingwood score 7.0 or better. The audit still calls about half the
episodes of AI Chips, MAG 7, Vancouver and Omni View Repetitive, and there it
quotes one sentence at a time: an item's last line that says its point again
(Vancouver Dec 17: "CBC says she died of her injuries after being struck
earlier this month", after the sentence that said so), or a close that sums
the stories up (MAG 7 Dec 20, Omni View Nov 28). Two other small faults
recur: a name nobody introduced (MAG 7 "Thomas", Vancouver "Junior"), and
about one opening map in fourteen that trips on a segment's name (MAG 7 Ep96:
"with on the calendar at the end"; Omni View Ep283: "After that signature").

**The older two-call shows pad.** Planetterrian, Fascinating Frontiers,
Beginners, Финансы Просто and Привет, Русский! write a digest and then a
script from it in a second call. Their digests are thin, the first script
comes in under the publish line, and the second draft doubles it: 45 of these
five shows' last 70 episodes were written twice.

## 2. What the weakest episodes showed

**Planetterrian Ep290 (Dec 31, audit 4 of 10).** The digest was 729 words: six
items of about 50 to 75 words with no lab, no sample size and no method
("Researchers identified small extracellular vesicles ..."). Its retry was
thrown away (ten facts before, ten after). The first script was 660 words,
under the 750 line, so it was written again, and the second draft reached 980
words by saying nearly every line twice: once in its own words, then in the
digest's (79 percent of its sentences carried no fact of their own). The
Science Deep Dive told one of the numbered items again from the same page. Over 16 December digests the items ran a median of 48 words, the deep
dive cited an item's own page on 3 of 16 days, and the prompt's three-fact
rule for an item had not changed what was written.

**Fascinating Frontiers.** Fuller items (60 to 120 words), but on 5 of
December's 31 days the Cosmic Spotlight or the Cosmic Deep Dive told a
numbered item again from the same page (Ep300: item 7, the Pakistani
astronaut, again as the Spotlight; item 5, the HETDEX map, again as the Deep
Dive). Seven second drafts in fourteen.

**Beginners Ep274 (Dec 31, 5 of 10).** Forty-five articles, five stories. The
digest's own retry lengthened a 605-word draft to about 900 words, and the Big
Story ran ten sentences on two figures (a fifty-fold rise, 1.17 million weekly
users), the second of them said three times. Explain Like I'm 14 and a Cool Stuff
item were the same article. Across Ep252-275 the digest's items held a median
of seven sentences with a fact of their own; the retry fired on 13 of 14 days
and what it added was 53 to 82 percent fact-free. This is the most-heard show
after the flagships, and it tells four or five of the forty to sixty stories
it is handed.

**Modern Investing Ep277 and Ep279 (6 of 10).** Both aired a closed trade as
held "from the Monday open to the Tuesday close after five sessions", and the
audit called both a factual error. The figures were right: the hold ran
December 21 to 29 across Christmas and the Boxing Day closure. The trade
review block hands the model two weekday names and a session count, and
nothing says they are eight days apart. The show's other flags are of another
kind: pictures forced onto a lesson ("a margin ticket on a recent AI name
would hit that figure before it hits the bid"), a referent nobody set up, and
the record's own vocabulary on air.

**The weekly shows.** Environmental Intelligence and Offshore North tell
their lead a second time in the explainer that follows it. Финансы Просто
leaves a bank unnamed and ran an off-topic item on Dec 7. Привет, Русский!
gave a wrong stress and a false word origin.

**The two narrative shows** score 7 to 8; the audit's Repetitive there is the
closing moral, said once more.

## 3. What changed

### 3.1 Planetterrian Daily and Fascinating Frontiers: the stories are finished before the script

The cure the flagships got, with nothing new in it. Once the digest is final:

1. The lead is written again from every outlet on its story
   (`lead_story_outlets: 4`, `lead_writer: true`).
2. Every other numbered item under ninety words is written from its own page,
   in about a hundred words, and checked sentence by sentence beside that page
   (`item_writer: 8`, and a new per-show line, `item_writer_told_words: 90`;
   the flagships stay at the module's sixty).
3. Every line no writer wrote is read beside the page it cites
   (`second_reading: true`).
4. The script is handed those stories as a reading copy and reads them
   (`reading_copy: true`, `_shared/finished_stories.txt`), in one call without
   an outline.

No step searches the web: the pages are the day's own articles
(`fetch_full_text` was already on). The essay writer stays off, because it
does search, and that is a cost decision (section 5).

One new rule, for a show whose essay still comes from the digest call
(`reading_copy_essay_once: true`): an essay that rests only on the page a
story was told from is left out of the reading copy, and of two essays from
one page the fuller is read. The host reads an essay
whole, so this is the case that put one story on air twice. Replayed on
December: Planetterrian 4 of 30 days, Fascinating Frontiers 6 of 31. The page
keeps the essay; the episode is shorter by it that day.

Both script briefs were rewritten for a reader: 2,700 words of rules on how to
write a story (sentence quotas, a padding list, three recap shapes) became
1,600 on what to read and in which order. What a reader still needs stayed:
the certainty words of a finding, the journal rule, Planetterrian's chapter
words, Fascinating Frontiers' plain-words sentence for an unfamiliar term and
its day-word rule. Both digest briefs gained the lead-story block and one
line: an item's first sentence names its own subject, because the heading is
never read on air (Ep290's third item began "Leaves contain higher levels
..."). After the first rehearsal both also ask for every sentence, the quick
run included, to be written for a listener with no training in the field, and
for a preprint that cannot be told that way to be left out: a script that
reads the stories reads their vocabulary too.

Three more rules came out of Planetterrian's second rehearsal, all in code:

- **What a checker leaves of an essay is not an essay.** Under the same line,
  an essay with fewer than forty words is not read. Replayed on December: two
  days on each show, all four a single sentence (one was the digest's own
  closing line standing under a Deep Dive heading).
- **A story in lab codes stays on the page** (`reading_copy_codes_max: 2`,
  Planetterrian only). A lab code is a token with two capitals and a digit
  (a gene, a variant, a compound number); the ones a listener has heard said
  are exempt, and the lead is never left out. Replayed on December: 3 of 274
  stories, each a preprint's abstract as written. Fascinating Frontiers is
  left off, because a space story is full of designations (none of its 275
  stories carried three).
- **An outlet by the name people say.** The reading copy called Phys.org
  "Phys" and Earth.com "Earth", and Phys.org is the outlet of 259 of
  Planetterrian's 430 items in November and December. Feed names for one
  section of a site ("NASA Breaking", "Phys.org Space", "ScienceDaily Space &
  Time") are now said as the site.

Planetterrian's digest brief also says its Deep Dive ends on what is still
uncertain, with no advice the article does not give (6 of December's 30
digests carry a "One practical ..." sentence of the model's own).

The length retries were left as they are: the fact-counting digest retry
stays on, and the second draft still exists for a day the pages cannot be
read. Patrick's choice of Dec 6 stands; the aim is that it has nothing to do.

### 3.2 Models & Agents for Beginners: the show grows by stories

- The digest brief asked for "4-6 articles" and "800-1200 words TOTAL". It now
  asks for every story of the day a beginner can follow (one Big Story, up to
  three Cool Stuff items, a Quick Bit for each story that remains) and has no
  word target.
- Explain Like I'm 14 is never built on the article of a Cool Stuff or Quick
  Bits item.
- The digest retry is as it was. I had moved it to the fact count
  (`llm.min_digest_facts`) and took that back out: its own register entry
  read MISS on Planetterrian on Dec 27 (the retry still fired every day and
  the padding did not fall), and its guard holds other shows until it reads a
  hit. With more stories a first draft should clear the 750-word line by
  itself; the readout counts how often it does.
- The script brief carries every Quick Bit instead of "2-3".
- From the rehearsal: an article that gives nothing beyond its headline is
  not a story, and a Quick Bit is one to three sentences in which each carries
  something the one before did not.

### 3.3 Modern Investing: a hold longer than a week is told with its dates

`shows/hooks/modern_investing.py`: when a hold ran seven days or more by the
calendar the trade review names each day with its date ("Monday, December 21
open → Tuesday, December 29 close") and says in one fact line that the hold
ran longer than a week, across a market holiday where there was one. With a
five-session horizon that happens only when a holiday stretches the hold. A
shorter hold reads as before: Wednesday to the next Tuesday says itself.

## 4. Rehearsals

All on Jan 1 2027, on this branch, with `rehearse: true` (nothing committed,
nothing published). Each was read whole, and what it showed was fixed before
the next one.

**Planetterrian, run 53143548473.** The digest came in at 1,055 words and
needed no retry. The lead went from 66 to 218 words, 4 of 6 short items were
written again from their pages, and the second reading found 5 wrong lines
and put them right (one of them, "two kidney cancers" for a kidney cancer and
a soft-tissue cancer, is in the day's real episode). The script was 1,411
words in one draft; the real Ep291 of the same morning was 919 words on its
second. Two faults: the Spotlight and the Deep Dive told the same history of
sleep from the same page (hence the rule that the fuller essay is read), and
the quick run read preprint abstracts as the digest wrote them (hence the
digest briefs' line on writing for a listener with no training).

**Fascinating Frontiers, run 53145209786: failed.** The digest call left the
"Top 12" header off its list, the reading copy read only the three stories
under the headers that were there, and the script was 457 words: too thin to
publish. That digest habit is not new (15 of the show's last 60 digests have
no list header; Planetterrian's, 0 of 60) but the old script did not depend on
it. Three fixes: the copy reads a numbered list above the first header as the
day's stories; the run hands the script the whole digest when a copy holds
under half of the numbered stories; and the Frontiers digest brief puts the
header straight after the rule, as Planetterrian's does.

**Fascinating Frontiers, run 53146407249.** Twelve stories in the copy, the
Spotlight left to the page (it re-told a numbered item), a script of 1,244
words in one draft (the 14-episode median was 1,086, half of them second
drafts), and 8 wrong lines caught by the second reading. One fault: the tease
repeated January's sky events a minute after the quick run had read them, so
the tease is now "one sentence, or none".

**Beginners, run 53147835531.** Eight stories from 41 articles (four or five on the
days before), a Big Story told whole, and a script of 1,163 words in one draft.
The digest's first draft was 725 words and its retry still fired, to 1,052.
Two faults, both in the digest brief now: one item said only that a site had
compared two chatbots, and three Quick Bits said their one fact twice.

**Planetterrian again, run 53151366165,** on the fixes from its first. One
draft of 1,071 words from a thinner digest (seven numbered stories). The lead
went from 111 to 193 words and 5 of 6 short items were written again. The
second reading earned its place: the digest had written its Spotlight about
an Alzheimer's blood test from an article about cancer detection, and the
three wrong lines were taken out before the script saw them. Three faults
got through, and each is now a rule in code (section 3.1): the one line left
of that Spotlight was read as if it were a segment; a preprint was read in
its abstract's words, four lab codes in three sentences, although the digest
brief now asks for plain ones, and the item writer's own version from the
same page was no plainer; and the host said "Phys reports". The three were
checked by replaying that rehearsal's digest and December's through the
reading copy, not by a third rehearsal.

**Modern Investing, run 53149032038.** The trade under review was the one
this change is for: five sessions that took seven calendar days, with
Christmas inside them. The digest wrote "Wednesday, December 23 open →
Wednesday, December 30 close" and the script said both dates; the two
episodes before it had said a bare weekday for each end. Nothing else in the
episode moved: the script was 1,375 words on its second draft against a
target of 1,800, as this show's scripts have been all month (section 5).

## 5. Open, not built

In the order I would take them.

1. **The essay writer on the two science shows.** It would give each day a
   deep dive written from pages found for it, instead of none on the days the
   digest's essay repeats a story. It makes one web search an episode, about
   10 cents, and searches were cut on every show but the flagships on Dec 29.
   `find_essay` also takes the first essay section in the digest, which here
   is the Spotlight, so it needs a small change first.
2. **A preprint told in plain words.** The lab-code rule catches the worst
   case and leaves it out. An abstract written in long words instead of codes
   still reads as an abstract, the digest brief's line did not stop one on
   the day it was rehearsed, and the item writer writes from the same
   abstract. The cure is a writer told who is listening, and a change to a
   writer's prompt is read on its bench first (about $2).
3. **Modern Investing's script brief.** 4,800 words of rules, the largest in
   the network, and the flags it still draws (forced pictures, lost referents,
   the record's vocabulary) are what a rulebook produces. It wants the
   treatment the Mira brief got: a brief, with the rules a program can enforce
   moved into code. A pass of its own, with its own rehearsals.
4. **Финансы Просто and Привет, Русский!** pad the same way as Planetterrian
   did (12 and 8 second drafts in 14 episodes). Their digests are not lists of sourced
   items, so the writers do not fit as they stand, and new Russian copy needs
   a native read before it ships.
5. **Environmental Intelligence and Offshore North**: the explainer that
   re-tells the lead. Both have a measuring lint (`explainer_distinct`,
   `deep_dive_distinct_measure`); the reading copy's essay rule would carry
   over once either show reads finished stories.
6. **The one-call shows' last sentences and maps.** An item's closing line
   that repeats its point is the flag on about half of AI Chips, MAG 7,
   Vancouver and Omni View; about one map in fourteen names a segment by its
   opening words. Both live in text twenty shows share, so a change there
   should be rehearsed on three of them first.
7. **Models & Agents** (1,082 downloads, 7.0) was left alone: its Nov 1 pass
   set its length and it has not slipped. It is the natural third show for the
   writers after the Jan 11-13 flagship readouts, with Omni View.
8. **The two narrative shows**: the closing moral said twice. Their Dec 17
   story rewrite reads out separately.

## 6. Predictions

Read on Jan 15 2027 over the episodes from the first slate on these changes.
They are in the four shows' ledgers (`docs/reviews/ledger/planetterrian.yaml`,
`fascinating_frontiers.yaml`, `models_agents_beginners.yaml`,
`modern_investing.yaml`) and on the register as
`stories-from-their-pages-2027-01-01`,
`beginners-stories-not-padding-2027-01-01` and
`mit-dated-trade-window-2027-01-01`.
