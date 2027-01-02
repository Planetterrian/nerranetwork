# The eight open items of the non-flagship review (Jan 2 2027)

The Jan 1 review ([`non_flagship_review_2027_01_01.md`](non_flagship_review_2027_01_01.md))
closed with eight items it had found and not built. The operator asked for
all eight. This is what each became, what it was measured against before it
was built, how it rehearsed, and what was left and why.

Guards: `tests/test_open_items_2027_01_02.py`. Register: seven entries dated
`2027-01-02` in `docs/experiments.yaml`. Readout Jan 16.

The eight items merged as PR #2124 on Jan 2 (02:04 UTC), while rehearsals
were still running. What the later rehearsals showed, these notes, the
register and ledger entries, and three guards that were red on main after
that merge (two closed lists of the shows on a writer step that did not yet
name Models & Agents, and a book planner guard that had typed the next
volume's number) are in the pull request that follows it.

## 1. What was built

| # | Item | What it became | Where |
|---|---|---|---|
| 1 | Essay writer on the two science shows | Writes the Deep Dive only on a day the digest's own cannot be read | `engine/essay_writer.py`, both YAMLs |
| 2 | A preprint in plain words | The item writer is told who is listening; a preprint's item is written again at any length | `engine/item_writer.py` (`PLAIN`) |
| 3 | Modern Investing's script brief | No sentence counts, no clocks, no invented pictures; a thing is named before it is pointed at | `shows/prompts/modern_investing_podcast.txt` |
| 4 | Финансы Просто, Привет, Русский! | The script retry bar follows a show's own hard floor; a word's origin and stress are the lesson plan's | `engine/generator.py`, `privet_russian_podcast.txt` |
| 5 | Environmental Intelligence, Offshore North | An explainer built around a story the brief already told is sent back | `engine/digest_lint.py` |
| 6 | The one-call shows' maps and closing lines | The map is one grammatical sentence; MAG 7's items lose a two-sentence floor | `engine/intros.py`, `mag7_digest.txt` |
| 7 | Models & Agents, then Omni View | Models & Agents gets the whole chain, with a paper mode; Omni View was not built | `shows/models_agents.yaml`, both prompts, `engine/item_writer.py` (`PAPER`) |
| 8 | The narrative shows' closing moral | The lesson is the brief's, said once, with no length to reach | three prompts, `engine/narrative_meta.py` |

One fix came out of a rehearsal and reaches five shows: the second reading
no longer leaves two corrected lines that say the same thing
(`engine/second_reading.py`, `same_run`).

## 2. Each item

### 2.1 The essay writer, only when the digest's own essay cannot be read

`reading_copy_essay_once` leaves an essay out when it re-tells a story from
the same page, and an essay under forty words is not read. On those days
the show had no Deep Dive. `essay_writer_when_retold` runs the essay writer
on exactly those days and on no other, and once more after the second
reading when that step took most of the essay. `find_essay` takes the show's
own section name (`essay_writer_section`), because the first essay section
in a Planetterrian digest is the Spotlight.

December replay, committed digests: it would have fired on 3 of
Planetterrian's 30 days and 8 of Fascinating Frontiers' 31. One web search
on those days, about ten cents each. It cannot be forced in a rehearsal.

### 2.2 A preprint told to someone outside the field

Planetterrian's Jan 1 rehearsal read a bioRxiv abstract as it stood: the
digest brief's line asking for plain words did not stop it, and the item
writer, handed the abstract and nothing else, wrote the abstract again. The
writer now has a second room (`PLAIN`, said by shape, with no specimen
sentence): the listener has no training in the field, a gene or a method is
said as what it does, and no sentence holds more than one such name. With
`item_writer_plain_words` an item on a preprint's page, or one over the
show's lab-name limit, is a candidate at any length, and the new item is
kept when it is plainer even though it tells less. A rewrite still in lab
names is refused.

### 2.3 Modern Investing's script brief

The review asked for the treatment the Mira brief got: a short brief, with
the rules a program can enforce moved into code. **That is not what was
built, and the brief is still about 4,750 words (4,817 before).** Almost every
long rule in it answers a logged incident and is pinned by a guard in one of
21 test files; taking them out is a design pass with its own A/B listens,
not a morning's edit.

What was built aims at the three flags the audit keeps raising on this show
(a picture forced onto a lesson, a referent nobody set up, a mechanism told
backwards), each of which traces to a line that asked for it:

- "Expand it as if you're sharing insider knowledge with a friend over
  drinks", "make the listener feel like they're in the trade", "make the
  abstract concrete", "CONTRAST creates interest — pair a win with a loss",
  "Connect to historical context with a dated example": all gone. In their
  place: a picture, a comparison, an order imagined on a named security or
  a historical parallel is spoken only when the briefing gives it.
- "Connect each tool to the day's strategy in your own words" became: a tool
  is tied to the strategy only where the briefing ties it. Ep280's audit
  note was a "bolted-on" tool aside.
- New: a thing is named before it is pointed at; a mechanism keeps the
  direction the briefing gives it (Ep279 aired higher funding costs
  "feeding" a margin they compress).
- The per-segment sentence counts, the clock on every segment label, the
  fourteen-minute pacing block and "Spend 5-8 sentences on each major
  segment" are gone. The brief had said for a month that the briefing sets
  the length, and these said otherwise.
- The specimen "this is a simulated trade for learning purposes" is no
  longer supplied: Ep280 spoke it word for word inside its pick. The full
  disclaimer that opens the segment is unchanged.

A lexical count of imagined scenes (sentences opening on "Picture",
"Think of it as" and the like) finds 3 in 31 December episodes. That is too
few to be a metric, so the readout is the audit's own flags.

### 2.4 Финансы Просто and Привет, Русский!

No Russian copy was written or changed.

**Финансы Просто.** Its length lever moved to the digest on Dec 1 and its
floors are pinned to the show's real shape (hard 450 words, publish 500).
The script retry still fired at an absolute 600, above both, so a 560-word
draft the show's own floors would have published was sent back to be
lengthened: two of its four Mondays since Dec 1 (credit files:
`podcast_script_retry` on Dec 7 and Dec 21). The bar is now the show's hard
floor plus ten percent, never over 600, never under the publish line plus
ten percent: 550 here. Collingwood and Environmental Intelligence move from
600 to 594; every other show is unchanged, and so is the default.

The rehearsal found the same absolute 600 a second time, in the band of the
publication re-roll (the one last call made when a script would otherwise be
skipped). At 567 words the retry stayed quiet and the re-roll fired. The
band now calls the retry bar's own function, so the two cannot differ again.

**Привет, Русский!** The audit's flags are a wrong stress and a false word
origin. The brief asked for both: "Expand it into a fun spoken story that
makes the word unforgettable", "Tell the word's journey like a mini-adventure
story", "Give a memory hook connecting to English". Word Origins is now told
as the plan tells it with nothing added to a word's history, a stress the
plan does not mark is not guessed, and a memory hook is never a claim about
where a word comes from. Its retry bar stays at 600 because its hard floor
is 550.

Still open on both, as the Dec 8 translated-shows review left them: a
grok-4.7 trial on Привет, and a native read of anything new in Russian.

### 2.5 An explainer built around a story already told

`explainer_distinct` (Offshore North) fired when 40 percent of the
explainer's salient words were the Fleet's. The two weeks the audit flagged
(Ep016, Ep017) passed it: the explainer had its own vocabulary and still
told two of the week's stories again. Both lints now count sentences that
re-tell a sentence of an earlier section (`retold_sentences`, on
`engine.lead_writer.restates`); two such sentences send the digest back
once, with a note naming the first. Environmental Intelligence gets the
same test as a new lint, `deep_dive_retold`.

Replay over the committed briefs: Offshore North, 19 briefs, fires on 7
(5 by the old rule; the two new ones are Ep016 and Ep017). Environmental
Intelligence, last 19, fires on Ep080 only. A lint fires only on such a
week, so neither can be rehearsed on demand.

### 2.6 The one-call shows

**The map.** About one map in fourteen set a segment's name into the
sentence bare ("with on the calendar at the end"). The shared map text now
says the map is one grammatical sentence and that a segment whose name is
not a noun is said by what it holds.

**MAG 7.** The Company Desk asked for "at least two sentences" an item; an
item with one fact got a second sentence that said it again. It now asks for
as many sentences as the article gives facts, and a one-fact story goes to
the Also Today run.

**Closing sentences, measured and left.** The audit's flag on about half of
AI Chips, MAG 7, Vancouver and Omni View is an item's last line repeating
its point. A lexical test (`restates`) found 2 of about 8 flagged sentences
and raised false hits on weather lines. The shared
`_shared/content_discipline.txt` already bans the sentence. No cut was
built: it would have removed good lines to catch a quarter of the bad ones.

### 2.7 Models & Agents reads its stories; Omni View does not yet

December, 31 digests: 414 items, 154 under forty words, 20 a headline with
no body; 203 of 482 sourced items rested on an arXiv page and were the
abstract in the abstract's sentences; the audit flagged a factual error on
6 of 20 days.

- The digest numbers its items (the writers find a story by its number) and
  the Top Story gets a headline line.
- `lead_writer`, `item_writer: 10`, `second_reading`, `reading_copy`,
  `reading_copy_essay_once`. No web search.
- `item_writer_papers`: an item on a preprint's page is written again at any
  length for someone who builds with these systems and has not read the
  paper (`PAPER`: what was built or measured, on what, and what came of it;
  the abstract's opening about its field is left out). It is kept only when
  its sentences are no longer to say than the ones it replaces
  (`ear_load`). The laboratory-name rule of 2.2 is not used here: a model's
  name is what this listener came for.
- The script brief is a reading brief. Its chapter anchor ("pop the hood")
  and its teaser anchor ("Before we go") stay. Ceiling 1,600 to 1,800:
  December's reading copies ran to a median of 1,209 words and past 1,600
  on five days of 22.

**Omni View was not built.** Its items are five labelled parts each (what
happened, context and perspectives, contested views, questions, sources)
drawn from several outlets at once. The lead writer and the item writer
write one story from its pages as a single telling; run on Omni View they
would flatten the parts that are the show. It needs a writer of its own
that writes each part from the outlets that hold it. That is a new step
with its own bench, and it should wait for the flagship readouts of
Jan 11-13, which say whether the chain earns its cost.

### 2.8 The lesson, said once

December's briefs opened the lesson on the case again in 23 of Unintended
Consequences' 31 and 21 of First Principles' 31. The brief's lesson ran
about 70 to 82 words; both script prompts then asked for 100 to 160, so the
script said the brief's lesson and then said it again. The lesson now has
no length to reach: it is the brief's, in its order, and no sentence sums
the case up or is a maxim. The Unintended Consequences brief opens the
lesson on the check a listener can make, with the case's actor inside that
sentence. `engine.narrative_meta.lesson_opens_on_the_case` measures it,
read-only. No December script was within 50 words of its publish floor.

### 2.9 Out of the rehearsal: two corrected lines that say one thing

Models & Agents' rehearsal read two pairs like this aloud: the second
reading found two wrong lines in one story, put both right from the same
passage of the page, and both came back stating the same fact. Of two lines
of a story that now share six words in a row (four of them ordinary words,
so a long product name does not count), the line put right beside a
standing one goes, or the shorter of two put right. This runs on all five
shows that have the second reading.

## 3. Rehearsals

All on this branch with `rehearse: true`: nothing committed, nothing
published. One show at a time, inside the $25 a day testing allowance.

| Show | Run | Result |
|---|---|---|
| Unintended Consequences | 53227841314 | PASS. The brief's lesson opens on the check and is three sentences; the script speaks those three and stops. 778 words against a 650 floor. |
| First Principles | 53229205421 | PASS on the lesson: the brief's three sentences, said once. The first draft was 735 words, under the retry bar of 792, and the retry took it to 1,087; the retry did not touch the lesson. |
| Models & Agents | 53231929767 | PASS. Lead written from two outlets (17 of 18 facts found); 4 of 6 short items written again (about 50 words to about 105 each); second reading read 47 lines, found 7 wrong and put all 7 right; reading copy 15 stories, 1,572 words; script 1,713 words, every story in order, both anchors present. No paper among the short items that day, so the paper mode did not run. It showed the doubled lines of 2.9. |
| Modern Investing | 53233547760 | PASS on what the change aimed at. No imagined scene, no tool tied to the strategy by force, the specimen sentence not spoken, every segment and both disclaimers present, 1,244 words (Ep280 the day before: 1,310). It showed one more forced link: an oil producer's pick "borrowing the retained-cash screen" the Spotlight had taught on two property trusts, because the brief told the pick to name the Spotlight's technique. The brief now ties the two only when the briefing does. Its map was three topics with no verb; a clause asking the shared map text for a verb was tried and withdrawn after Vancouver (below). |
| MAG 7 | 53234765299 | PASS. The map is a sentence with a verb and says what the calendar segment holds instead of setting its name in bare. The Company Desk item is told whole and no item carries a second sentence that says its first again. 1,766 words. One thing it showed that is not changed here: on a day with one story that ran through two companies, The Thread (which the brief builds from the day's own articles) told the Company Desk item's facts a second time. By the new measure The Thread shares two or more sentences with the stories on 30 of the last 30 days, which is the segment's design and not a fault the lint can separate; it is listed in section 4. |
| Planetterrian | 53236296121 | PASS on the essay. The digest's Deep Dive told the lead again (bacteria and the body's clocks); the step saw it, and the essay written in its place explains how bitter-taste receptors in the gut raise GLP-1, which the green tea story only asserted. The script read it once, beside that story. No preprint was among the day's short items, so the plain-words room did not run: it is still unrehearsed. No "I am moving to" handoff. Two things it showed that are not changed here: the essay rests on one page, a wellness clinic's (section 4); and the outlet's credit landed on the sentence that says who led the work, which the script then said twice. 851 words after the length retry (747 first), as before. |
| Vancouver | 53238056649 | PASS on the map as merged: the segment whose name begins with a verb was said as what it holds ("getting around before Monday's bridge work"), in the map and when the script reached it. The clause added after Modern Investing, asking for a verb in the map, did not hold: this map opened on a word of order and listed three topics with no verb. It read well aloud, so the clause was taken out again instead of being kept as a rule the model does not follow. 1,201 words, every story in order, Mira's disclosure intact. |
| Финансы Просто | 53239561340 | PASS on the bar, and it found the bar's twin. The first draft was 567 words, above the show's own bar of 550, and was not sent back for more. Then the publication re-roll fired at an absolute 600 of its own and spent a call on a draft every floor of the show would publish (its draft was shorter and the first was kept). The re-roll band now reads the same rule as the retry bar, so one rule decides both. Read whole in Russian: complete, both disclaimers, no padding. One fault that is the show's and not the bar's: the lead says the Bank of Canada published its rate decision "today", from a press-release feed item on a Saturday rehearsal, with no figure; the claims gate flagged the sentence. It is listed in section 4. |
| Привет, Русский! | 53241239494 | PASS on the script's rule. Word Origins is told in the plan's own steps and adds none, no stress is guessed, and the memory hook claims nothing beyond the plan. 626 words, no retry. What it showed is upstream: the plan's own history of the word for house came from the digest call's memory and was loose (it calls the English word a true cognate where it is a borrowing from the Latin one, and gives the root two meanings where it has one). The script now repeats the plan faithfully, so the plan is where a history has to be right. Section 4. |

## 4. What was not built, in one place

- **Omni View's writer** (2.7).
- **Modern Investing's brief as a short brief with its rules in code**
  (2.3). What shipped removes what asked for the faults; the rulebook is
  still there.
- **A cut for the one-call shows' closing sentences** (2.6).
- **Anything in Russian**, and the grok-4.7 trial on Привет (2.4).
- **MAG 7's Thread on a one-story day.** The Jan 2 rehearsal's Thread told
  the Company Desk item's facts a second time. The Thread is built from the
  day's articles by design, so the re-told measure cannot tell that day from
  any other (30 of 30). What would: the story The Thread is built on is not
  also a Company Desk item. A brief change for its own pass.
- **Which pages an essay on a health question may rest on.** The search
  brief the essay writer shares with the flagships leaves out shops and
  forums and was written for engineering questions. The Jan 2 Planetterrian
  essay was right in its facts and rested on a clinic's page. The brief
  should leave out, on a question about the body, the pages of clinics,
  practitioners and sellers of a treatment. It is a writer's prompt, so it
  goes on the essay bench first (90 cents), on a science show's day.
- **The plain-words room on a real preprint day.** Neither science
  rehearsal had a preprint among its short items. Read the first slate day
  that does.
- **Финансы Просто's "today".** The Jan 2 rehearsal led with a Bank of
  Canada decision as today's news from a press-release feed item, with no
  rate in it. A lead needs the item's own date and its figure; the change is
  to a Russian brief and waits for the native read with the rest.
- **Where Привет's word histories come from.** The script no longer adds
  to the plan's history, and the plan's history is still written from the
  model's memory. Either the digest brief states only the steps a
  dictionary agrees on and calls a borrowing a borrowing, or the history is
  read from a page (an etymological dictionary entry) like any other
  sourced item. The second is the real fix and a small piece of code.
- **The paper lead.** When the day's first story is itself a paper with one
  page, the lead writer has one abstract to write from and the paper room
  is the item writer's, not the lead's.

## 5. Predictions (read Jan 16, 14 episodes from the first slate)

| Metric | Baseline | Expected |
|---|---|---|
| Models & Agents audit score, 14 days | 7.0 | at or above 7.0, no lower |
| Models & Agents FACTUAL_ERRORS and INCOHERENT flags | 2 and 3 of the last 14 (6 factual of the last 20) | at most 1 of 14 each |
| Models & Agents `second_reading_wrong` per episode | 7 in the one rehearsal | a median of 3 or more: the step keeps finding them |
| Unintended Consequences and First Principles REPETITIVE flags | 9 and 6 of the last 14, most quoting the closing moral | at most 5 and 4 of 14 |
| First Principles script retries | not counted before | no more than before; if the thinner lesson pushes first drafts under 792 on more than half the days, the lesson rule is the cause |
| Modern Investing INCOHERENT flags | 7 of the last 14 (audit 6.15) | at most 4 of 14 |
| Modern Investing script words | median 1,358 | within 10 percent: the counts that left were ceilings |
| Финансы Просто `podcast_script_retry` | 2 of 4 Mondays since Dec 1 | at most 1 of the next 4 |
| Offshore North and Environmental Intelligence: explainer re-tells a story | 7 of 19 and 1 of 19 by replay | the lint fires and the regenerated brief clears it on at least half its firings |
| Maps that set a segment name in bare | about 1 in 14 | none in the three rehearsed shows' next 14 |
| Essay written on a retold day (science shows) | 0 | fires on 2 to 5 of 28 episodes, each with a Deep Dive that is read |
