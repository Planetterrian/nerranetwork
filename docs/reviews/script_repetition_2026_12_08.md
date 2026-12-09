# Script repetition on the weakest shows — Dec 8 2026

Register `script-repetition-2026-12-08`; guards
`tests/test_script_repetition_2026_12_08.py`. ⚠️ AUDIO on four shows.

## Why

The daily audit's REPETITIVE flag over the 14 days to Dec 7
(`repetitive_share_14d_<slug>`, new on the dashboard this pass):

| Show | Repetitive share | Mean score |
|---|---|---|
| Planetterrian | 0.92 (12 of 13) | 6.20 |
| Omni View | 0.77 | 7.00 |
| First Principles | 0.77 | 6.80 |
| Tesla, MIT, Beginners | 0.69 | 6.4-6.7 |
| Fascinating Frontiers | 0.62 | 6.27 |
| Unintended Consequences | 0.62 | 6.87 |

Every episode of Planetterrian, Omni View and UC from Nov 23 to Dec 7 was
read with its digest and metrics (FF and ten other shows from Nov 30 on, with
a paragraph-containment heuristic checked by hand: 59% precision). The audit
asks whether "the same point is made again in different words inside a story,
or a deep-dive section re-tells a story". All of it is paraphrase: lexical
duplicate counters (`script_duplicate_sentences`, `script_repeated_facts`)
read 0-2 on the worst episodes, which is why earlier passes never saw it.

The three shows repeat for three different reasons.

## Planetterrian (and its twin, Fascinating Frontiers): the SCRIPT tells it twice

The digests of Ep262, 263, 266 and 267 tell each story once; the scripts tell
it again. Shapes, per episode, Ep253-267:

- **R1, a recap after the story** (every episode, 1-12 per episode): a short
  label and a colon re-reading the story's nouns, a sentence announcing the
  story "as a whole" and re-reading it, a fact turned into a cleft about what
  caused what. Ep267 had six.
- **R2/R3, the second telling**: the writer's sentence and then the digest's
  sentence for the same fact; the digest headline spoken beside the body; the
  whole item a second time one fact per sentence (Ep262, 263, 266; FF Ep269
  and Ep270 told some facts three times).
- **R4, the deep dive on a body story** (12 of 15): the digest prompt asked
  for "preferably" an unused article but also said the deep dive "may be
  sparked by today's coverage", and its 6-8 sentence framework fought the
  450-550 words above it. FF had already fixed this with its entity lock.
- **R5, the roll-call**: the digest's "[1-2 sentence sign-off]" read aloud and
  grown into a list of every story (Ep264, 267).
- **R6, the teaser**: "Before we go" re-read a next step its story had already
  given (8 of 15). FF's script prompt made the teaser "never optional", so on
  a day with no new date it had to re-read one.

Severity followed the script running longer than its digest with fewer stories
(Ep266 1.86x, Ep267 1.59x the digest prose, six or seven items) after Dec 1's
"fewer stories, each explained". The digest expansion is not the separator
(the one clean episode had none, but two flagged ones had none either).

Changes: both script prompts ban R1-R3 by shape (no quoted specimen: a guard
fails if any prompt quotes one of the five aired openers), skip the digest's
sign-off and any roll-call, and the teaser names only a step no story spoke
(FF's teaser is no longer mandatory). Planetterrian's digest chooses its deep
dive's article first and never from a listed story, Spotlight or Also Today
line (FF's lock, ported), and both digests' sign-off "never lists or sums up
the stories above".

**The outline.** Planetterrian, FF and UC run `podcast_chain`: a grok-4.3
call writes an outline that is prepended to the script prompt as "follow this
structure". It asked for two or three key points, an angle and a transition
idea per story, a second summary of every story beside the digest. Ep267's
"From X to Y." bridges are its transition ideas; the recap labels match its
"angle". The evidence is suggestive, not proven (only Ep267 has the bridges),
so it is a per-show switch: `llm.podcast_outline: facts` makes the outline a
fact plan (every fact once, under the one story or section that tells it;
later sections list only what no story owns; no angle, no transition). On for
PT, FF and UC; `legacy` is byte-identical and the default everywhere else.
The plan is printed in the job log beside the rehearsal script.

## Omni View: the DIGEST template has slots with nothing new to hold

Every shape is already in the digest; the script reads it nearly sentence for
sentence (combined generation, one call). Length is not the driver: the
expansion fired 0 of 15 times. The contested-story template asks for shared
ground, each side's best reason, each side's limit and a "what to watch, by
when" question, and the articles rarely carry new material for those slots,
so each was filled with What happened read back under a holder's name:

- **Go deeper**, spoken just before the sign-off, 46-95% the lead's
  vocabulary: present in 7 episodes, all 7 flagged (Ep259's flag quoted it).
- **Camp-as-recap** (17 sentences): a side's "case" is the item's facts.
- **The limit** (13 of 45): a cost already reported re-read as a concession.
- **The shared-ground opener**, asked for by the system prompt ("clarify the
  factual ground before presenting interpretations") and the script's
  structure (a).
- **The question** (16 of 18 re-cite the story's number and deadline).
- **Two counts set side by side twice**.

Changes: Go deeper, Read more and the media-literacy note are reader-only and
never spoken (the digest keeps the line, which now names only what differs);
"a side argues, it does not re-report" in both prompts (a reason, a value, a
precedent or evidence; a reported fact is at most named; a limit is new; no
shared-ground opener); a question never re-cites a number, date or deadline
(the quoted specimen question is gone); two sources' figures are given once,
in one sentence. Omni View's scripts also ran over their 1,900-word ceiling on
13 of 13 recorded episodes; removing restatement is the first lever on that,
and nothing here trims or retries.

## Unintended Consequences: the BRIEF states its verdict four times

Shapes A-C are in the brief, by rule; D is the script's publication-floor
retry.

- **The verdict** (all 15): what was counted and what was not, said in the
  Cold Open, again closing Segment 4, in the Aftermath and in the Lesson. The
  Lesson rule asked each principle to name "the actor, the measure or rule,
  and what it rewarded", which is the verdict again.
- **The hook's figure three times**: the hook, the Cold Open turn ("with the
  brief's own figure", added Dec 1) and the body.
- **The rationale said four ways** (Ep184: five consecutive "they believed /
  expected / calculated" sentences): Segment 2's 7-9 sentence quota and
  "establish empathy" on three to eight sources.
- **The digest expansion** fired on 9 episodes and 7 were flagged (2 of 6
  without it). Its narrative branch asked to "spell the arithmetic out number
  by number" and answer "the obvious objection" with only a verbatim guard;
  the podcast branch got SAY EACH FACT ONCE on Dec 1 and this one never did.

Changes: the Cold Open is the one verdict (Segment 4 shows the chain and ends
on its last link; the Aftermath and Lesson never explain the mechanism again;
a principle names the case's actor and measure in a few words and says what a
listener can check); the hook's figure is traced once in the body and not
repeated in the turn; Segments 2-5 are ceilings ("up to N, as many as the
sources give facts"); the reasoning is given once; the narrative digest
expansion adds what the research sources carry that the brief left out and
says each fact once (this also reaches First Principles' digest retry, which
fired on 2 of 8).

**Not touched, on purpose:** the podcast publication-floor re-roll (shape D,
"walk the arithmetic out loud") is the thin-day retry Patrick decided on Dec 6-7
to leave as it is on Planetterrian and First Principles; it is the same code
path for UC. It fired on 4 of 15 UC episodes, 3 flagged. Its wording is a
decision for Patrick, not this pass.

## Other shows

- First Principles (0.77) and MIT (0.69) have no local recaps; their flags are
  long-range thesis restatement (FPD) and not yet identified (MIT). Not in
  this pass.
- Tesla shows a mild form of R1 (Ep681). The fact-plan outline is ready for
  Tesla, SpaceX, MIT, FPD and MAG 7 (all chained) once the three-show readout
  is in.

## Instrument

`repetitive_share_14d_<slug>` (scripts/generate_dashboard.py, beside
`editorial_score_14d_<slug>`): the share of a show's reviews in the last 14
days the audit flagged REPETITIVE, null under the mean's own floor. A lexical
recap counter was prototyped and dropped: on the corpus it separated flagged
from clean episodes at AUC 0.52.

## Rehearsals

All on Dec 8 news, `rehearse: true` (nothing committed). Scripts and the fact plan print to the run-show job log.

| Show | Branch | Main (same day) |
|---|---|---|
| Unintended Consequences | PASS, 1,071 words, -16.9 LUFS. The fact plan gave the Lesson "nothing new". First draft 818, so the frozen retry fired (818 -> 1,059) and its additions are the remaining restatements ("A fair objection...", "Take that survey at its own wording..."). | not run |
| Omni View | PASS, 2,461 words (over the 1,900 ceiling, as on 13 of 13 recent episodes). No spoken Go deeper; sides argue from reasons. Left: a quoted side paraphrased again as its reason, the deep-dive close repeating a story's question. Both fixed in the follow-up commit (not re-rehearsed). | not run |
| Fascinating Frontiers | PASS. First draft 799, retry 799 -> 1,359, and the retry's additions doubled the deep dive. | PASS. First draft 895, retry 895 -> 963. |
| Planetterrian | SKIP, thin digest (13 facts): first draft 646, retry 789, re-roll 657, final 686 < 850. | SKIP too: first draft 694, retry 811, re-roll 681, final 664 < 850. |

Reading: the Planetterrian skip is today's thin news, not the change; main skips the same day by the same path. The fact plan and the one-telling rule do not make the final script shorter than main on the same digest size. The frozen short-script retry (Patrick, Dec 6-7: leave it) fired in every rehearsal on both branches and is where most of the remaining restatement comes from; this pass does not touch it.

## Part two: every other English show (same day)

The audit's REPETITIVE quotes for Nov 24 to Dec 7 (Nov 9 for the weeklies) were
read against each show's `_tts.txt`, digest and prompts. The causes, and the
edit that removes each one, by show:

| Show | Share | Cause found | Change |
|---|---|---|---|
| First Principles | 0.77 | Cost stages told in Segment 2, again as the gap's slices in Segment 3, again as Segment 4's levers; each objection answered twice; a short line re-saying the number just given | Segment 3 sizes the stages Segment 2 named by name and number only; each move names its stage in a clause; one answer per objection; the "Not" fragment ban covers every short re-saying line; `podcast_outline: facts` |
| Tesla | 0.69 | The First Principles essay's "5-7 sentences each, 400-500 words" quota met by restating its thesis; Also Today retelling an item from a second outlet; teaser re-reading a next step; empty story slots filled by paraphrase | Essay at most three paragraphs, as long as its figures; built from an item's facts never; Also Today excludes stories already told; teaser only a step not yet spoken; a slot the source leaves empty is skipped |
| MIT | 0.69 (0 of the 4 since Dec 1) | One lesson said in the pick, as the Trade Review rule and in Portfolio Performance; Risk restating the stop; Why This Teaches re-explaining the Confidence factors | The lesson has one home; the other sections name it in a clause; the stop is not restated |
| Beginners | 0.69 | Explain Like I'm 14 on the Big Story's own concept (6 of 7 such days flagged); a second analogy for one idea; link-back and payoff re-saying the mechanism; sentence quotas with a "so what" slot | The deep dive is never the Big Story's mechanism; one analogy per idea (two quoted specimens removed); steps as many as the mechanism has; the payoff names no part of the mechanism again |
| MAG7 | 0.62 | Calendar re-reading dates the body gave; Counterpoint restating the lead's caveat; the Thread built from the lead's article; one figure from two sources kept twice | Calendar never a date already given (omitted when none is left); Counterpoint only from facts the lead lacks; the Thread's article is no item's source; a figure two sources give is stated once |
| SpaceX | 0.46 | Deep dive with a "250-350 words, do not ship a short stub" floor retelling the body; Counterpoint repeating a Top News item | Deep dive ends when its numbers run out; Counterpoint from an article no other section uses, else no Counterpoint |
| AI Chips | 0.38 | On the Horizon re-reading body dates; the Teardown re-walking its own figures | Horizon never a date already given; the mechanism carries no figure, each figure said once in the worked example |
| Prediction Markets | 0.31 | How It Works telling the mechanism, then a worked example re-telling it when the paper has no figures | No worked example without the source's figures; the dispute part needs a fact not yet given |
| Models & Agents | 0.31 | A fact said again as its mechanism or result; Under the Hood's close re-saying the tradeoff (one quoted specimen) | The per-item rule covers any re-saying sentence, not only the closer; the close adds a condition not yet stated |
| Env Intel | weekly | Practitioner Deep Dive built from the Lead's own release (Ep80) | Never the page an item is told from |
| Offshore North | weekly | The item's own "why it matters" re-naming its credentials; Plain Sailing on the lead's boat | Why-it-matters from a consequence not yet stated; Plain Sailing never on the lead's boat, team or skipper |
| Vancouver | 0.25 | A one-fact item filling the five-slot shape by saying its fact twice | An empty slot is left out |
| Longevity | weekly | Worth Knowing "restates by design" | It never restates; omitted when every meaning is said |
| DP Pod | weekly | "the other repeats or sharpens it" | The other host adds a comparison or consequence |
| Top World | 0.31 | Every Saturday flagged: the single-story edition stretched to the ten-story length | Its length is the story's facts |

Shared: the news word-floor branch of the DIGEST expansion retry (not the
podcast retry Patrick kept) told the explainer to "LENGTHEN THAT SECTION
first" and allowed "a mechanism in general terms"; the added sentences were
the audit's repeats on AI Chips Ep65, Prediction Markets Ep75 and MIT
Ep250-251. It now says each fact once and grows the explainer only by
mechanism steps not yet given, like the fact-floor branch already did.

Where the frozen short-script retry fired in the window it accounts for few
flags outside Planetterrian/FF/FPD: Tesla 1 of 10, SpaceX 1 of 6, Beginners
1 of 10, M&A/MIT/MAG7/AI Chips/PM 0. Its trace is the `podcast_script_retry`
row in `credit_usage_*.json`; the metrics files carry no flag for it.

### Part two rehearsals (Dec 8)

All passed, `rehearse: true`. Lesson: on a show near its short-script retry
line, removing a length floor (SpaceX's deep-dive floor, Tesla's essay quota)
drafted under the line (SpaceX 785/858, Tesla 771/924), and the frozen retry
then wrote the restatement back in. Those floors are restored with only the
"never a second telling" rule added; both re-runs drafted above the line.
Beginners drafts under its line on main as well today (720 vs 681 on the
branch), so that is the thin day, not this change.
