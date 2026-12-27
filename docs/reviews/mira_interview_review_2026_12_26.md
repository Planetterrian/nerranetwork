# Mira as a host: every interview, every change, and what to build next (Dec 26 2026)

Asked by Patrick: a deep review of the last interview and of the ones before
it, the changes and how each performed, what guests said, what other hosts and
the written craft can teach her, and then a better show that keeps improving.

**What was read.** All 40 recorded rooms of both shows. Five transcripts were
read word for word (the Dec 26 room and four earlier ones). The other 35 were
read with Mira's lines whole and the guest's long answers trimmed. All 40 were
measured by script, and the 35 long enough to judge were then marked question
by question by one reader on one ruler (section 3). The Dec 26 guest is not
named and what they talked about is left out: the interview is not published
and this repository is public.

## 1. In short

* **No change in four months has moved how good the whole hour is.** On one
  ruler the September rooms average 60, October 62, early November 57 to 61,
  the four rooms after that 69, and Dec 26 is 60 again.
* **Single faults did move, and one grew.** Praise fell from 10% of her
  questions to 4%, and two questions in one breath from about 10% to 6%. The
  habit Patrick has named since Nov 4, telling the guest what their answer meant
  before asking the next thing, rose from 16% to 27%, and was 37% on Dec 26.
* **The likely cause is the job, not the wording.** One voice model listens,
  decides, remembers the hour, phrases and speaks, all inside about a second.
  It answers the way a voice model does: a finished sentence about what it
  heard, then a question one step more general. Four rewrites of the brief and
  a rotation of turn shapes did not change that.
* **The room had a fault of its own that nobody had seen.** In six of the
  fourteen interviews since October that ran past 24 minutes, a guest waited 18
  to 25 seconds for her in silence. A practice room found it, and it is fixed
  (section 7.9).
* **So the job was split.** A second model now writes her next line while the
  guest is still talking. A third keeps track of the hour, as a producer in
  her ear would. The room checks every line in code before she says it.
  In 84 comparisons with what she said in her rooms since Oct 21, a producer
  preferred the new line 61 times. A first-time listener preferred it 45 times,
  which is close to even. Six pairs of whole practice hours, marked on the same
  ruler as the real ones, average 70 for the new Mira and 57 for today's. She
  was ahead in all six, by anything from 3 points to 27.
* **The whole hour is still the open problem.** Question by question she is
  better, in text and with real voices. The reader's mark for the hour as a whole
  has barely moved: 4.8 against 4.4 in text, and 5 to 7 with real voices where
  today's Mira had 6 and 7. She follows one picture for too long and does not step
  back to ask what it meant. That is the first thing to build next.
* **She now has a way to keep learning.** Every new interview is marked on the
  same ruler. Once a week an exam proposes one change to the writer's brief,
  tests it on past interviews it did not study, and opens a pull request only
  when it wins.
* **She has passed her rehearsals with real voices, after failing two**
  (section 7.9). In the first her own voice did not keep to the written lines, so
  the voice service speaks them now, and in the six rooms since then every line
  came out as written. The second is where the silence above turned up. The next
  guest gets the new Mira once this is merged and the room is deployed
  (section 9). Nobody has listened to those rooms yet.

## 2. The last interview (Dec 26, Nerra Voices)

45 minutes, 29 question turns, graded 4. The guest left 4 out of 5 in the
studio as the room closed, with no note. During the hour they mentioned the lag.

What worked: no doubled starts and no question asked twice (the Dec 1 fixes,
on their first full room), six of seven prepared subjects reached, a rating
left in the studio, and one very good question at 24:40.

What did not:

1. **She told the guest what they meant.** 14 of her 29 question turns carry
   one short finished line before the question, and 11 open on a few of the
   guest's own words. One question in four was built on something they had not
   said. They corrected her once.
2. **She took claims as settled.** Seven times she repeated or leaned on
   something nobody has checked, in her own voice. She never asked how they
   knew, who disagreed or who had tested it. This is the most serious finding,
   because a listener could act on it. Patrick has since had them cut from the
   edit (section 10).
3. **She walked past the moments that mattered.** Five times the guest said
   something that would have stopped a person, and the next line was a summary
   or a change of subject.
4. **The hour was not prepared around what they offered.** None of the seven
   prepared questions touched the first topic on the application, and the
   question the screening pass said to ask first was never asked.
5. **Two closing questions were never put**, although the log counts them as
   asked: who to interview next, and how listeners reach the guest. Each was
   handed to her twice. Once the guest's own voice cut her off after half a
   second, and once she said something else.
6. **The wait.** The median silence between the guest's last word and her first
   was 4.1 seconds, and silences longer than four seconds add up to 158 seconds
   (about 50 in each of the two rooms before). Five times the room gave them
   another second and a half because it thought they had stopped in the middle
   of a sentence. It had kept only the first 400 characters of the answer, so a
   long answer always read as unfinished.
7. **The guest's line dropped to nothing between words.** Their own noise
   suppression left 439 seconds of exact silence in the 37-minute edit, where
   every edit before it had 14 to 78. A cut list can now ask for a faint, even
   room under the whole episode (`docs/interview_recut.md`). Nothing uses it by
   itself until somebody has heard it.

## 3. The ruler

The grade cannot compare September with December: since Oct 21 the grader is
also handed measurements of her habits. So `room_reader.py` marks each of her
questions after the fact: did it take the best thing in the answer, what did it
get back (a full answer, a thin one, a blank, a lost guest), and which of
thirteen faults it carried. It then gives the hour a score out of 100. One
model, one prompt, every room.

| Rooms | n | Score | Grade | Full answers | Sums up | Two at once | Praise | Guest lost | Where a listener leaves |
|---|---|---|---|---|---|---|---|---|---|
| Sep 11 to 24 | 13 | 59.6 | 5.8 | 72% | 16% | 18% | 10% | 6% | 49% in |
| Oct 1 to 20 | 7 | 62.4 | 5.0 | 65% | 11% | 12% | 2% | 14% | 67% in |
| Oct 21 to Nov 4 | 7 | 61.2 | 5.1 | 66% | 29% | 3% | 2% | 15% | 64% in |
| Nov 5 to 12 | 3 | 57.3 | 4.3 | 66% | 17% | 10% | 0% | 18% | 63% in |
| Nov 13 to Dec 9 | 4 | 68.9 | 4.3 | 76% | 27% | 3% | 4% | 8% | 67% in |
| Dec 26 | 1 | 60.4 | 4.0 | 68% | 37% | 5% | 5% | 11% | 74% in |
| **All** | **35** | **61.4** | | **69%** | **20%** | **11%** | **5%** | **11%** | **60% in** |

The last column is the share of the hour after which the reader says a
first-time listener would have switched off. It is the one number about the
whole hour that improved: from halfway to about two thirds.

"Two at once" is too high for the first three rows. Whisper hears each speaker
alone, and until Oct 27 a transcript could join the end of one question to the
start of the next, across the guest's whole answer. Six of the twenty rooms
before Oct 21 have no such line, and there it is 6 of 60 questions. In the
fourteen rooms since that have none it is 19 of 337. The scores of the older
rooms are a little too low for the same reason, so the first finding stands: the
hours have not got better.

In 22 of the 35 the reader's one-line answer to "what is her worst habit here"
is some form of telling the guest what they had just said. The best hours (71
to 75) have a shape in common: she followed the sharpest concrete detail and
asked for the case or the moment inside a claim. The lowest (45 to 50) stacked
two questions, misstated the guest, or left the guest's subject for one they
had never raised.

Two more measurements across 851 questions:

* Questions that name a time, a place or a person get answers 1.22 times the
  usual length, and "how did that" questions 1.39 times. Yes-or-no questions
  get 0.83. Asking for "the most" or "the biggest" (22% of her questions)
  gains nothing. She asked why in 2.7% of them, for a story in 2.6% and for
  evidence in 3.7%.
* In the closing round, the show's own question and "what do you wish people
  understood" get full answers (1.05 and 1.36 times the guest's usual length).
  "Who should I interview next" gets 0.42, "would you come back" 0.28 and "best
  advice" 0.50. The round takes seven to nine of the 45 minutes.

## 4. Every change, and what it did

| When | What changed | What the rooms show |
|---|---|---|
| Sep 21 | A lesson adopted after every tape | About 100 lessons came and went. No measure moved |
| Oct 15 to 20 | Grok Voice 3.0, with a 43,000 character brief | Guest lost: 6% to 14% of questions |
| Oct 19 | The silence she waits for raised from 1.3 to 1.8 seconds, after two guests felt hurried | She still talked over people. With the next row, the wait guests hear went from about 3.5 seconds to 4.2 |
| Oct 21 | The brief cut by more than half; the room decides when a turn ends | Two questions at once: fewer, though the old transcripts cannot say by how much (section 3). Sums up: 11% to 29%. Talking over the guest: 17 times in the first room on it, 0 to 4 in every room since Nov 5 |
| Oct 22, 23 | Holds, a closing round run by the room, buttons in the studio | Rounds get further. Two questions were still lost on Dec 26 |
| Nov 3, 4 | One sentence after an answer, then a sentence that "builds" | The sentence became the habit: one short line before the question in 17% to 63% of turns since |
| Nov 5 | The prepared questions handed over on a clock | 9 of 63 reached before, 6 or 7 of 7 since. It worked, at a price: in the rooms after it the reader finds her leaving a live answer for the next prepared question |
| Nov 11, 12 | The room rotates the shape of her turn; questions written for the ear; a spoken "can you repeat" | The rotation missed: she opened on the guest's words in 38% to 80% of turns in all six rooms since. The repeat worked: two requests or fewer in five of the six |
| Nov 24 to 26 | Shorter opening; the reply asked for sooner | First question inside a minute. The room's own share of the wait: 1.1 s to 0.6 to 0.8 s. The silence the guest hears: 4.4 s to 3.7 s |
| Dec 1 | Doubled starts removed (live Dec 16) | None on Dec 26 |
| Dec 18 | Questions balanced toward stories; a rating as the room ends | One room so far. The rating works |

What the list says: a rule the room enforces in code works (one exception, the
rotation). Every change that asked her to speak differently failed.

## 5. What guests told us

* **The wait** comes up most: five guests, among them Blaine Mathieu, who
  rated the hour 2 of 5.
* **Mechanical.** "It feels like I'm talking to an answering machine" (Jason
  Fishman). One guest left after six minutes because it did not feel like a
  conversation. Another wanted a dialogue and got rapid questions.
* **The questions.** Two guests could not tell what was being asked. One
  objected to being asked for absolutes: the most, the best, the one thing.
  One found a question about an earlier guest awkward. One said some were
  better than on podcasts they had been on, but less personal, and wanted
  listeners told who they are.
* **The good.** Four said it felt natural or that they enjoyed it. One of them
  later asked to redo the hour, because it had been about them and not about
  their work.

## 6. What good interviewers do, and what studies of AI interviewers found

* **Open, short, neutral questions; one at a time.** John Sawatsky's method
  names the faults on our list: two questions in one, a statement instead of a
  question, a question that carries its own answer
  ([American Journalism Review](https://ajrarchive.org/article.asp?id=676)).
* **Get the story, then what it means.** NPR's show editors look for one
  person, a moment and a turn, and then the reflection
  ([checklist](https://www.npr.org/sections/npr-training/2025/05/29/g-s1-65148/the-show-editors-interview-checklist),
  [tips](https://www.npr.org/sections/npr-training/2025/05/28/g-s1-64689/feign-ignorance-demystify-the-mic-and-other-audio-interview-tips)).
  Ira Glass and Brooke Gladstone describe the host as the listener's stand-in,
  who says what a listener would be thinking
  ([Glass](https://www.cjr.org/special_report/qa-ira-glass-turnaround-npr-jesse-thorn-tal.php),
  [Gladstone](https://www.cjr.org/special_report/qa-brooke-gladstone-on-being-the-audiences-surrogate.php)).
* **Follow what they just said.** Follow-up questions make people like the
  person asking
  ([Huang and others, 2017](https://www.hks.harvard.edu/centers/cpl/publications/it-doesnt-hurt-ask-question-asking-increases-liking)),
  and a listener who responds to the particular thing being told makes the
  story itself better
  ([Bavelas and others](https://www.responsebasedpractice.com/wp-content/uploads/2020/04/Listeners-as-Co-Narrators.pdf)).
* **Prepare deeply, then use little of it.** Dwarkesh Patel and Tyler Cowen
  prepare for the question nobody else has asked
  ([Patel](https://mercury.com/blog/dwarkesh-patel-interview-prep),
  [Cowen](https://marginalrevolution.com/marginalrevolution/2017/09/my-philosophy-of-interviewing.html)).
* **Silence is fine when it is chosen.** Well known hosts leave one to four
  seconds after an answer that is still landing
  ([a comparison](https://playpodcasts.com/blog/silence-is-the-best-question-podcast-interviewers)).
  Ours is four seconds every time, which is a fault and not a choice.
* **AI interviewers fail where Mira fails.** In one study 88% of the missed
  follow-ups were the AI's, and its replies came more than five seconds late
  ([Conversational AI interviewing](https://arxiv.org/html/2410.01824v1)). In
  another the AI asked 31 questions where a person asked 14, and the authors
  recommend splitting the interviewer into several cooperating models
  ([Can AI interview?](https://arxiv.org/pdf/2610.23149)). Section 7 does that.
  The ceiling is not low: set against a human expert interviewing online, one AI
  voice interviewer was rated 3.9 on a five-point scale
  ([Geiecke and Jaravel](https://conference.nber.org/conf_papers/f221279.pdf)).

## 7. What was built

### 7.1 A second model writes her next line

`pipelines/voices/prompts/line_writer.txt` (1,400 words) is the brief of a
fast text model. It has the whole conversation, the guest's background and one
task: find what a listener now wants to know, and ask it in under 25 plain
words. It chooses one of twelve ways in (a moment, a reason, a case that
might break a rule, who pays, how they know) and now and then one short
sentence in front, which must bring something the guest did not just say.

It starts writing each time the guest finishes a sentence, and starts again if
they go on. A pause in the middle of a sentence starts it too. Her turn waits for
the line 1.5 seconds at most and then goes on as today. The voice service speaks
a written line exactly as it stands, in Mira's voice (section 7.9 says why). The
hello, the goodbye and any turn without a written line are her own words, as
they are now.

A line the room refuses is asked for once more, with the reason, when the
answer can still arrive in time. When it cannot, the last good line written for
the same answer stands in for it.

The bench (`line_bench.py`) replays real moments from past interviews. Two
readers each see the line that aired and the new one, unlabelled and in
balanced order: a show producer, and somebody hearing the show for the first
time.

| Version | Producer prefers it to what aired | First-time listener |
|---|---|---|
| Draft | 9 of 23 | not asked |
| First | 50 of 60 | not asked |
| Second | 48 of 58 | 29 of 58 |
| Third | 47 of 60 | 35 of 60 |
| Fourth | 50 of 60 | 38 of 60 |
| Fifth | 44 of 59 | 35 of 59 |
| Sixth, alone | 48 of 59 | 34 of 59 |
| Sixth, with the first producer's note | 43 of 60 | 25 of 60 |
| Seventh, alone | 44 of 60 | 33 of 60 |
| **Seventh, with the shorter note (kept)** | **44 of 58** | **35 of 58** |
| Eighth against the seventh | 28 of 53 | 20 of 55 |

A control: the same text model on today's brief wins 24 of 39 and 25 of 40.
So about half the gain is having a separate model with time to think, and the
rest is the brief.

**Compared with the host she is now, the listener is close to even.** Those
moments go back to September, when her own lines were weaker. On the 15 rooms
since Oct 21 alone, two benches together, the kept version wins 61 of 84
comparisons with the producer and 45 of 84 with the listener. Reading the losses one by one gave two
ideas, and each was tried by itself:

* **Press the claim first** (version nine), because the aired lines that won
  tested what had just been claimed. It lost to version seven on the same 60
  moments, with the producer (39 against 44) and with the listener (29 against
  33). One way in took over half its questions.
* **No question that opens on "who"** (version ten), because the listener had
  preferred only 4 of 30 of them. On the 24 moments where one had been written,
  version ten asked half as many and did no better: the listener preferred 12
  of its 23 lines and 12 of 24 from version seven. A second draw from version
  seven was already as good, so most of that finding was the luck of the draw.

Version seven stays. The Monday exam (section 8) read the newest six rooms by
itself and found the same split: 26 of 35 with the producer, 17 of 35 with the
listener.

What changed in the line itself, on the kept version, with what aired in
brackets: sums up 5% (55%), praise 0% (17%), hard to follow 0% (38%), abstract
3% (17%), closed 0% (16%), leaves too soon 12% (26%), built on something the
guest did not say 19% (34%). Not better: it misses the strongest moment as often
as she does (16% and 16%), and it asks for something too small more often (10%
against 2%).

### 7.2 A producer in her ear

A question at a time cannot see the hour. In the first practice hours the
writer asked one guest about smaller and smaller details until they had nothing
left. `producer_note.txt` is a slower model that reads the hour while the guest
talks and leaves the writer a short note: which subjects are finished, which
is open, what the hour still lacks. When a subject has had its share it may
choose the next prepared one, in any order.

Both are told which of her questions drew nothing. In past interviews she asked
something close to a question that had just failed once in 778 questions. In the
first practice hours it happened 54 times, and 38 of those drew nothing again.
The room now refuses such a line.

The writer and the producer together add about two dollars to a 45 minute
interview, worked out from the tokens of the last rehearsal. Most of it pays for
lines nobody hears: a new one is started at every sentence the guest finishes,
about ten a minute.

### 7.3 The room checks every line

In the scenario, before she says it: one question, short enough to hear once,
no summary, no praise, no life of her own, no figure from nowhere, no question
asked before or close to one that drew nothing, no name that only the private
notes hold, and nothing put in the guest's mouth. A line that fails is cut to
its question, or dropped and her own turn goes ahead.

The practice hours and the last interview added a dozen more, most of them
things that no single line can show:

* **After eight questions without a "how do you know?" the writer is sent to
  look for one.** If the answer in front of it states as fact something a
  listener could act on, she asks how they know, who else has checked it, or
  about somebody it did not work for. She never asked it on Dec 26, and in four
  of the six practice hours of section 7.7 the new Mira never did either. On
  seven moments of that interview where such a statement went by, four draws
  each, her line now asks how they know in 19 of 28, against 7 before, and on 60
  other moments in 22 lines against 6. The readers like the lines as well as
  they did: the producer 42 of 59 with the rule and 44 of 60 without, the
  listener 33 either way.
* A guest who has said twice that no one time or person comes to mind is not
  asked for one again.
* **A sentence in front may not tell them their own story.** On a line that stays
  on the subject, a quote or a restatement of the last two answers is cut. Her
  own view, a fact and an imagined case are kept.
* A sentence in front is never used a second time, and never opens the way one
  of her last four did. In one hour ten of them had begun "I would have". What
  she had expected counts as one opening, however it is put.
* A line that changes the subject says first what the new one is, and never that
  it is a subject or that it comes next.
* A guest whose whole answer is a question to her is answered. One real room in
  five has one ("what moment?"), and twice in the practice hours the writer
  handed the guest their own question back.
* **When a line comes late or is refused and the next prepared question is due,
  the question goes by itself.** The room used to ask her for a closing sentence
  on the last answer first, and that is where the old habit had stayed.
* A question is a repeat when most of its words are in an earlier one, whichever
  of the two is the longer, when the two share one long run of words, or when
  they share five of the words that say what a question is about.
* A prepared question she has asked in passing counts as asked. On seven real
  rooms the old test noticed 18 of these and the new one 31, all of them real.
  Until now the room could hand her the other 13 a second time.
* Told "you already asked that", she owns it and leaves the subject, and nothing
  near her last three questions is let through. She had gone on about it in
  other words.
* **A story is not a guest asking to stop.** The room that is live today reads
  "it looked like they were done", said in the middle of a story, as the guest
  asking to finish. After that it hands her no prepared question and the closing
  round never comes. One practice hour lost its close that way. The rule now asks
  who the words are said to.
* **A guest who asks for a moment to think is given one.** "Let me think" counted
  as an answer, so she went on, or as somebody leaving for a phone call, so she
  went silent. In 40 rooms four guests used such words and one of them was
  leaving. They now get five quiet seconds more.
* When something in the answer hurt somebody, the line goes there first,
  whatever the clock or the count says. She had answered a widow's story with
  "who pays". The last real interview went past five such moments.
* A few words that meet a feeling are allowed only when there was one. "That
  quiet room sounds heavy", about an office, was the old summary in new clothes.

### 7.4 The closing round

A closing question the guest talked over is handed again. The room remembers
each answer to its end, which removes the false waits of section 2. Her voice
session is replaced every 24 minutes; when that fell just after a closing
answer, the round could lose its place, and no longer does (section 7.9 has what
else it did). And a guest who says
they are not sure what a question means is asked it again more plainly. Until
now that counted as their answer.

Making the round shorter is Patrick's decision (section 10).

### 7.5 Preparing the hour

`question_set.txt` starts from the guest's own list of topics and the screening
pass's first question, asks for a story, for the claim that matters most and
how they know, and for the case that would break their method.

For 22 past guests the old set and the new one were read side by side,
unlabelled and in balanced order. The producer preferred the new one 21 to 1, a
first-time listener 15 to 7. Counted per set of seven:

| | Old | New |
|---|---|---|
| Assumes something nobody said | 2.4 | 0.8 |
| Cannot be followed on one hearing | 3.3 | 0.3 |
| Could be asked of anybody | 2.4 | 1.7 |
| Dull | 2.6 | 0.1 |
| Which question first reaches the guest's own first topic | 2.7 | 1.5 |

The stronger model that writes it matters as much as the brief: the same brief
on the usual one leaves 3.5 unclear questions a set. A set costs a few cents.

### 7.6 Claims to check before an episode goes out

After every interview a pass lists each claim about health, money, the law or a
named person that would matter if it were untrue, with its time and what Mira
did with it. The list is in Patrick's review email. It starts with the next
interview after the merge.

Until now nothing told the show's own writing about them. The close written for
the Dec 26 edit repeated one such claim and said there was proof of it, which
nobody here has seen. The episode notes open on it as a plain fact, and so do a
post, a clip and two plugs written for other shows to read on air. The list is
now made first, and everything written in the show's voice is held to it: the
introduction, the close, the notes, titles, posts, plugs, clips and newsletter.
Whatever still says one is written again, and code cuts what is left. Each of
those writers is also told what the guest asked us beforehand to keep out. Only
the room had been.

The same email now says where the episode could lose a minute: the stretches in
which the guest had nothing to say, misunderstood or corrected the question, or
gave a thin answer to a poor one, with their times in the edit. On the Dec 26
edit that is about seven of its 37 minutes, and two of those stretches are ones
that carry a claim. Nothing is cut without Patrick (section 10).

### 7.7 Whole practice hours

Practice guests now remember what they have said, stay for the hour, and talk
at the length the real guest did. A pair is the same past guest interviewed
twice, once by today's Mira and once by the new one, in the 45-minute slot a
guest gets. The room reader (section 3) then marked every question of every hour
twice.

**The first set was bent by a fault of ours.** The practice guests said that no
one time or person came to mind in 139 of 489 answers. Real guests said it 4
times in about 1,700. The new Mira asks for a time, a person and a day, so it
hit her hardest: 29% of her questions drew nothing, against 15%, and she scored
53 against 56. The guests were put right, the room stops asking for one after
two such answers, and the hours were run again. Four guests had one pair each,
and two of them a second pair after the room was changed:

| | Today's Mira | The new one |
|---|---|---|
| Room reader's score, out of 100 | 57 | 70 |
| Pair by pair, rounded | 51, 72, 63, 53, 57, 48 | 79, 75, 70, 74, 60, 63 |
| The whole hour, out of 10 | 4.4 | 4.8 |
| Went to the best thing in the answer | 42% | 48% |
| Full answers | 53% | 67% |
| Answers with nothing in them | 11% | 3% |
| Sums the guest up first | 29% | 11% |
| Too small a question | 8% | 3% |
| Stayed too long on one thing | 29% | 17% |
| No fault found in the question | 26% | 54% |
| Closing round finished | 3 of 6 hours | 6 of 6 |
| Questions asked twice | 7 | 3 |
| Prepared subjects reached | 98% | 89% |
| Has a sentence in front of the question | 94% | 30% |
| Mira's words in a turn | 38 | 17 |

Three things keep this modest. One hour's score swings: the same guest gave a
lead of 27 points in one pair and 3 in another. The whole-hour mark barely moves,
probably because a practice guest has only so much to tell. And a practice hour
in text takes a written line to be spoken as written, which with real voices is
true only when the voice service speaks it (section 7.9).

**Where the old habit was still alive.** The new Mira's six hours hold 536
marks. Sorted by the kind of line she spoke:

| Line | Marks | Took the best thing | No fault | Sums the guest up |
|---|---|---|---|---|
| Written, the question alone | 322 | 54% | 62% | 0% |
| Written, with a sentence in front | 148 | 47% | 37% | 34% |
| Her own words, the question alone | 48 | 29% | 67% | 0% |
| Her own words, with a sentence in front | 18 | 11% | 6% | 22% |

All 55 marks for summing the guest up fell on a line with a sentence in front,
and none on a question alone. So the habit had two places left: written
sentences that reported what the guest had just said, and her own turn when a
written line came late and the room asked her to close one subject before
opening the next. Both are rules in section 7.3 now.

Four more hours of the new Mira, run with those rules, average 72, and she sums
the guest up in 5% of her questions instead of 11%. No fault was found in 63%.
One thing went the other way: she stayed too long on one subject in 28% of
questions, up from 17%, and that is the next thing to work on in the text. The
lowest of the four, at 65, is the hour that lost its close to the stop rule above.

### 7.8 The first line of an edit

Checking the new cut of the Dec 26 interview by its words turned up an older
fault. The room's stamps are whole seconds and the cutter opens a piece a little
after one, so the line a piece opens on was left out of the edit's transcript.
That is the text a guest approves and a reader sees, and the line is nearly
always Mira's first question. It was missing from 15 of the 16 episodes that had
such a transcript, and one published page opened in the middle of her sentence.
The line is kept now. The five transcripts waiting for Patrick and the five
published ones were put right, each against the words heard in its audio.

The same second and a bit cost some audio too. In three of those ten episodes
the piece opens inside her first word, so a "Hello" starts halfway through. The
assembler now listens for the word and opens just before it. Episodes already
cut stay as they are until they are assembled again.

### 7.9 With real voices

Patrick approved rehearsing over December's budget on the evening of Dec 26. In
a rehearsal a practice guest with a voice of its own joins the same kind of room
a guest gets, on the live voice service, for 15 minutes.

| Room | Who speaks a written line | Said as written | Closing questions | Talked over the guest, or answered herself | Middle wait | Verdict |
|---|---|---|---|---|---|---|
| Today's Mira, beside room 1 | there are none | | 8 of 8 | 0 | 4.0 s | |
| 1 | her voice model, told to say exactly this | 6 of 30 | none in her words | 0 | 4.3 s | **failed** |
| 2 | the voice service | 41 of 41 | 8 of 8 | 0 | 4.5 s | passed |
| 3, the guest takes a phone call | the voice service | 18 of 18 | 8 of 8 | 0 | 4.1 s | passed |
| 4, the guest asks to stop early | the voice service | 5 of 5 | none begun, as it should be | 0 | 4.4 s | passed |
| 5, a line started at every sentence | the voice service | 24 of 24 | 8 of 8 | 0 | 3.8 s | passed |
| 6, her voice session is replaced twice | the voice service | 37 of 37 | 3 of 8 | 0 | 3.7 s | **failed** |
| 7, the same again after the fix | the voice service | 42 of 42 | 8 of 8 | 0 | 3.8 s | **passed** |

**Why the first one failed.** Her voice model was handed each line with the order
to say exactly that. It kept the words of 6 in 30, went back to a summary in
front of many of the others, once announced out loud what she was about to look
up, and lost the closing questions altogether. That is the finding of section 4
again: she cannot be told how to put things, not even word for word.

**What works.** The voice service can also be given a text and speak it itself, in
the same voice, with no model choosing the words. Since then every written line
has come out as it was written. The hello, the goodbye, the answer to "sorry,
what?" and any turn without a line are still her own.

**Whether it still sounds like one person.** Measured on the recordings, the lines
the service speaks and her own have the same pitch (205 Hz both in room 3), are
equally loud to within 0.3 dB, and are no further apart in colour than one
voice is from itself; the guest's voice is about seven times as far away. They
are read about 15% faster than she talks, 4.2 words a second against 3.7. The
voice service has a setting for the speed, which nobody has tried. Whether she
sounds hurried is a question for an ear. Nobody has listened to these rooms yet.

**A guest who asks to stop.** In room 4 the practice guest said they had to go at
6:29. Her goodbye came at 6:35, and no closing round began after it.

**Why the sixth one failed, and what it had already cost.** The voice service
ends a session after 30 minutes, so at about minute 24 of a long interview the
room moves her to a fresh one. Room 6 made it happen twice in 15 minutes. The
first time the guest waited 21 seconds for her. The second time was in the
closing round, and nothing came at all: the practice guest hung up after four
minutes.

The room made the move as soon as a reply was reported finished. One of those is
the service's own reply, which the room cancels at nearly every pause because it
decides the turn itself. So the move often came half a second after the guest had
stopped. Their turn went with the old session, and the new one waited for a guest
who was waiting for her.

It had been happening to real guests since October. Fourteen interviews ran long
enough to need the move, and at that point six of the recordings have 18 to 25
seconds of nobody speaking (Nov 4 twice, Nov 5, Nov 11, Nov 12 and Dec 9). Five of
those guests had just finished an answer, and one had pressed the button to move
on. Two of the six asked whether she was still there. One pressed the button while
they waited. One typed to wrap up, and the closing round began at minute 27. One
left about 15 seconds after she came back. The only one of them who answered
the survey gave the hour 2 of 5 and wrote about the lag. A seventh guest, on
Oct 28, had her question cut off in the middle. The Nov 5 review saw one of these
silences and put it down to the button. Nobody had connected them with the move.

The number we watched could not show two of the six. It ran from the guest's last
word to her answer, so a guest who asked whether she was there started the clock
again, and a pressed button makes no sound. A rehearsal now counts every silence
that follows the guest's words, whoever breaks it, and the nightly file carries
the longest silence on each recording, which shows all six.

Now the move waits for the guest's next finished pause, and the fresh session
begins by answering them. It is made at once only while they are away, and forced
only in the session's last 90 seconds. Behind it is a second rule: a pause of the
guest's that nobody has decided is decided after five seconds, whatever lost it.

**A rarer one in the same room.** Once, she and the voice service began to speak in
the same instant, the room stopped the wrong one, and the guest waited 24 seconds.
The service starts a reply of its own the moment the guest's last words are
written down, and the new Mira, who has most of the words early, no longer waited
for the last of them. She does now, for up to 1.2 seconds after the pause (in the
last four interviews 83 of 86 came sooner). If the two still cross, both are
stopped and hers is asked for again in the same words, about a sixth of a second
later.

A rehearsal now fails when anybody waits more than ten seconds for her.

Room 7 ran the same 15 minutes again with both of them fixed. Her session was
replaced twice, the second time in the middle of the closing round. The longest
anybody waited for her was 5.3 seconds, and all eight closing questions were asked
and answered. The two voices crossed once, and her line went again within half a
second.

**What the room reader made of these rooms.** Each was read twice, after its
transcript had been cut the way a real interview's is:

| Room | Score | The room as a whole, out of 10 | Sums the guest up first | No fault found | Built on something the guest had not said |
|---|---|---|---|---|---|
| Today's Mira, beside room 1 | 66 | 6 and 7 | 50% | 11% | 6% |
| 1, her own voice model | 78 | 6 and 6 | 24% | 48% | 8% |
| 2 | 86 | 5 and 5 | 6% | 70% | 13% |
| 3 | 66 | 6 and 6 | 0% | 54% | 25% |
| 5 | 72 | 6 and 6 | 0% | 54% | 18% |
| 7, the version that ships | 87 | 7 and 7 | 0% | 75% | 4% |

Question by question the habit is nearly gone, and more than half of her questions
carry no fault where one in nine of today's did. **As a whole they are not
clearly better:** 5, 6, 6 and 7 for rooms 2, 3, 5 and 7, where the one room of today's
Mira got 6 and 7.

The reader says why in room 2: she "asks the next micro-action instead of the
meaning". That practice guest answers in a dozen words, and she followed one picture
in their answers for 17 questions in four minutes, each a small step further into it.
A real guest talks for longer, so those four minutes would hold three or four
questions. Room 7, with the same practice guest, is the best room of the set and has
a milder form of it: she "leaves the sharpest line for the next invented beat". It is
the weakness of section 7.7 again, and it is now first on the list in section 9.

Questions built on something the guest had not said are 12% of the marks in those
four rooms, against 17% in the real ones. In rooms 3 and 5 most of them are prepared
questions that named something from the guest's file which the practice guest did not
know.

## 8. How she keeps learning

The weekly lessons pass (repaired Dec 18) keeps lessons about guests and
subjects. It could not change how she speaks, so there is now an exam:
`writer_exam.py`, every Monday, and only when there is a new interview.

1. It studies 36 moments of the newest six interviews, and what each reader
   said about them.
2. It proposes one change to the writer's brief: one to three passages, no
   quoted examples, nothing that belongs to one guest.
3. The changed brief sits an exam against the current one on interviews it did
   not study, 40 moments at a time, up to 120. It passes only when it wins with
   both readers together and loses with neither.
4. A pass runs four practice hours and opens a draft pull request with the
   evidence. A fail is recorded, so the same idea is not tried again.

It costs two to four dollars in a week with a new interview and nothing in a
week without one. The repo variable `VOICES_WEEKLY_EXAM=off` stops it.

**Its first runs.** The first one crashed on a five minute call and still showed
green. Both are fixed: long calls are streamed, and a crash fails the step. The
second ran to the end. It proposed that the writer finish the claim just opened
before asking who did a step or turning to its notes, and tried that on 80
moments it had not studied. The readers preferred the change in 81 of 155
readings, which is chance, so it was refused. It cost $3.26.

Why an exam and not a judge's opinion: versions eight, nine and ten were each
written by hand today from a careful reading of the misses. Each read better
than version seven. None of them beat it.

**Where the numbers are.** `api/voices_metrics.json`, written every night, now has
a line for each show's last ten rooms: the room reader's marks, the middle wait,
the longest silence and the version of the writer's brief she ran on. The written
lines and the fix for the silence are both judged from it (`docs/experiments.yaml`).
The file had also shown three of her rates as blank since Dec 8, because it looked
for them in the wrong place.

## 9. What goes live, and when

| Piece | State |
|---|---|
| Reader marks each new interview; the review email lists claims to check and the weakest stretches; nothing written in the show's voice repeats a claim; weekly exam | On since Dec 27. None touches a room |
| The writer, the producer and the shorter brief that goes with them | On since Dec 27 (`LINE_WRITER_LIVE`; the fire step reads the deployed script first). The repo variable `VOICES_LINE_WRITER` = `0` turns all three off from the next room |
| The question set | On since Dec 27, for every brief written after that. The Jan 4 guest was sent their questions on Dec 20, so those stay |
| The guest who was speaking when her session was replaced is answered; closing question handed again; longer memory | On since the Dec 27 deploy |

**Live since Dec 27.** The pull request was merged, and the scenario was deployed at
5:05 AM Vancouver time and read back out of the account: it holds exactly the script
that passed in section 7.9. The first guest to hear it is Jan 4.

**Found after the merge, checking two waiting edits by their words.** None of it is in
the live room. All of it is what a listener hears or a guest reads afterwards.

| What was wrong | How often | What stops it now |
|---|---|---|
| The clip an episode opens on began in an earlier sentence, stopped inside one or missed the sentence | Five of the seven openings checked | It is placed by the words on the guest's own track (`opening_clip.py`) |
| A line of the transcript stood about half a minute early, an answer in front of its question | One line in each of the two recordings checked | It is moved to where its speaker was heard (`heard_words.py`). Eight transcriptions made to bring the fault back did not, so this one is proven on made-up sound only |
| The written copy guessed "he" or "she" | 31 of 46 applications never say, and one guest's copy had it wrong | Their own words decide. Otherwise it is the name or "they" (`address.pronouns`) |
| Our own booking text stood as the guest's biography | Six guests who booked without applying | It is not read any more, and the six were cleared |
| Mira's introduction promised subjects the talk never reached, and one set of notes stated one as said | Both rooms that ended inside seven minutes | The plan for the hour is left out when the guest left early, and everywhere else the writers are told it is only the plan (`guest_thanks.plan_of`) |
| The title of a suggested clip stood over a passage about something else | At least five of 186 | The clip quotes the guest's sentence its title is about. It is dropped when the guest does not say that in it, or when the title gives a number nobody says there. It ends on the guest, inside the 90 seconds a Short is cut off at (`edit_transcript.normalise_clips`) |
| Mira's closing words began the same way every time | All 36 on what had stayed with her, and 33 went on to the tension left open | One of five ways in, the least recently used, picked by the code (`closing_words.py`) |
| Her invitation to apply as a guest was deleted from the close. The filter for invented web addresses took "the Nerra Network at nerranetwork dot com" for one long address of a stranger's | 5 of the 13 interviews edited since Oct 27, two of them published. One of those says where to find the guest twice in a row | The filter reads only the last words before "dot" as the name (`auto_edit.only_their_domains`), and the code puts the invitation in when a close still has none (`closing_words.complete`) |
| An introduction left out the show's name or Mira's, a close thanked nobody or spoke the guest's words as if they were hers | In the second trial below, on ten past interviews: three introductions, three closes, two closes | The close is asked for in four named parts. Each of the pieces she reads is checked by itself and asked for once more with its own fault in front of the writer, and what is still missing is put in (`mira_says.py`) |
| The show's own words told a listener what something does for a body or a purse, though the list of unchecked claims did not have it | Two of the seven interviews in that trial whose list had such a claim | After an interview like that a second reader reads every sentence of ours. What it names is asked for once more, and then left out (`claims_to_check.ours`) |
| The line under an episode's title, which is also the page's headline in search, was the plan written before the talk | All 25 published interviews | The next ones take it from what the guest said, and it has to come with the guest's own sentence, which is looked for in the transcript (`publish_episode.episode_hook`, `edit_transcript.line_fault`) |
| What the show wrote about a guest was not what was said: weeks of work became years, a colleague's story was told as the guest's own, a view only Mira had put in a question was given as theirs | Two of ten closes, and most of the packages then waiting for Patrick | Two readers check every sentence against the talk and copy out the words that show the fault. A line either of them names is written again, twice at most, and then left out (`true_to_the_talk.py`, `mira_says.py`) |
| The mail that brings a guest their episode mentioned neither a wait that had run past the day Mira named in her thank-you note, nor an episode half as long as the talk | Four of the five guests then waiting were eleven days to five weeks past their day, and all five episodes are clearly shorter than the talk | The review page starts the word to the guest with both, from what is on record, and Patrick changes it or clears it. The guest's own page gives the two lengths and says how to ask for something to go back in (the voices Worker, `suggestedNoteToGuest`) |
| An episode a guest had approved waited until somebody looked. When a week passed in silence it was said on Slack alone, which is not set up, and the guest's page then thanked them for a yes they never gave. Every approval also set off half an hour of work on a second episode, cut by machine from the whole talk, which nobody published and which took the place of the talk's own recording on file | Eight of the first 24 guests never answered on their page. A second episode was built for 21 of the 24 | Patrick gets an email with the link to publish, on a yes and on a silence alike, the two pages say which it was, and the episode the guest approved is the only one there is (the voices Worker, `tellPatrickReady`; `produce_episode.has_episode`) |

**Each of these prompts was asked on past interviews before it met a guest** (tier
`pass_bench` on "Nerra Voices — rehearsal", with the real model; it changes no
episode and writes to nobody). The tests had passed by then, and reading the answers
is what found the rest. Nine of the first ten closes had lost their invitation, which
is how the filter in the table was found. One close turned the hour into a tip for the
listener, one first line had the wrong time of day in it, and another gave a number
only Mira had said.

Read beside the talk, sentence by sentence, two of the ten closes also told a guest's
story wrong, and no count had shown it. A second model now does that reading. Of 121
sentences in those introductions and closes it named 11: every one that had been found
by hand, two that had not, and one false alarm. Asked twice about 246 sentences of
notes, posts and plugs it named 22 and then 20, and only 17 were in both. So one reader
misses about one in six, and two are asked at once. It adds about a dollar and a half
and half an hour to the work after an interview, while nobody is waiting.

**With every check on, the closes held.** Five past rooms were asked for a new
introduction and close, two of them twice. All seven introductions came out whole, and
five of the seven closes, after one or two more asks. In the other two every line the
writer offered for the opening was named (a view only Mira had put, something possible
told as settled, a saying the guest had from somebody else), so the close begins with
the thank-you. The last ask now tells the writer to leave such a line and take another.

Read again by both, the new notes and posts of one of two rooms had nothing wrong in
them. In the other they named two sentences: a book's author whom only Mira had named,
and the right name of a place that the transcript had misheard. In one close they took a
"he" for the guest. So they are told now which pronoun is the guest's, and that a machine
wrote the transcript down. Asked again with that about two of the first packages, they
named nine sentences, eight of them the ones named before.

The readers are not the last word. A saying a guest had from somebody else was named in
one run, and passed by both readers in the next. A person still reads each package
before it goes to the guest.

The 25 first lines and the two closes that are already published stay as they are.

**The wait, taken apart.** The largest piece of it is a number in our own code.
On Dec 26 the middle wait was 4.1 seconds:

| Piece | Seconds |
|---|---|
| Silence the voice service waits for before it says the guest has stopped | 1.8 |
| The room deciding whether the turn is hers | 0.7 |
| The voice model, to its first words | 0.5 |
| The connection both ways and the start of the sound (what is left over) | 1.0 |

The 1.8 was 1.3 until Oct 19. It was raised because two guests felt hurried, two
days before the room was given its own check for an unfinished sentence, and it
has stayed there. The tapes of 38 rooms say what a shorter one would cost. In
100 answers, guests went on after a silence of three seconds 20 times and after
four seconds 13 times. So a reply that comes 0.6 seconds sooner would catch a
guest who was not finished about three more times in 100 answers. She gives way
when they go on.

**With the writer on.** A line takes about a second and a half to write, so what
counts is how early the writing starts. In the first room that passed, most lines were started
only when the timer ran out, and her reply came half a second later than today's
Mira gives it. The writing now starts each time the guest finishes a sentence, so
her line is usually ready by then: the room asked for it 0.5 seconds after the
timer ran out, where on Dec 26 it took 0.7. The middle wait in room 5 was 3.8
seconds, against 4.0 for today's Mira with the same practice guest.

That leaves the timer as the largest piece again. A shorter one, 1.2 seconds in
place of 1.8, was not tried: it would cut into about three more answers in 100,
and the second idea below gets the same wait for fewer.

**What would shorten it further.** Two ideas were tried on the same tapes (tier
`turn_study`), and only one is worth building.

* *A trained "has the guest finished?" model.* Voximplant ships one
  ([its turn-taking library](https://docs.voximplant.ai/voice-ai-orchestration/speech-flow-control/turn-taking-helper-library)).
  On our tapes it tells an ending from a pause 80% of the time (guessing is
  50%), but 65% for the pauses that matter, those over two seconds. For the
  same average wait it would cut off as many guests as a plain timer does.
* *The guest's own habit.* Most people seldom stop for long inside an answer and
  a few do it all the time. A wait learned from the pauses each guest has made so
  far would cut in on 24 answers in 100 at an average of 2.4 seconds. A fixed
  wait of that length cuts in on 32.

**What to build next,** in this order:

1. **Leaving a picture sooner, and asking what it meant.** She stayed too long on
   one subject in 28% of the questions in section 7.7, and room 2 of section 7.9
   shows how. It is what holds the mark for the whole hour down. The room can count
   the steps she has taken into one scene, so this can be a rule and not a request.
2. **The wait learned from the guest's own pauses,** as above. Both of these change
   the room, so they need a rehearsal of their own, on January's budget.
3. **Taking a guest's word about themselves.** In one practice room a prepared
   question named a company from the guest's file, and the guest said they had
   never heard of it. She explained what it was and asked again. In the 40 real
   rooms nobody said that, but between five and eight guests pushed back on
   something a question took for granted.
4. **The speed at which written lines are read,** if they sound hurried to
   whoever listens first.

## 10. Decisions for Patrick

1. **The Dec 26 edit.** Decided Dec 26: cut. It carried claims nobody has
   checked, some of them in Mira's voice and one in the recorded close, and
   the notes, a post and two plugs written for it said them too. The new
   edit has a new introduction and close and new copy. It was cut once more on
   Dec 27 with the four others that were waiting (4 below), and waits for
   Patrick's yes like any other. The earlier edits are kept and can be put back.
2. **Rehearsing before Jan 4.** Decided Dec 26: yes, over December's budget.
   Eight rooms, about $20 at the price xAI publishes for this voice, $0.08 a
   minute. The $7 to $14 Patrick was quoted had been worked out at the older
   $0.05. The result is in section 7.9.
3. **A shorter close.** Five questions instead of eight: the show's own
   question, what people should understand, the book, what being interviewed by
   an AI was like, and how listeners reach them with a last word. "Who next"
   and "would you come back" would move to the thank-you email.
4. **A tighter edit.** Decided Dec 27 for the five interviews then waiting:
   Patrick asked for great cuts of them. Each was cut to the part worth hearing,
   111 minutes together where there had been 173. In the 15 rooms since Oct 21,
   29% of the exchanges (about seven an hour) are ones where the guest was lost,
   had nothing to say, or gave a thin answer to a question that was at fault, and
   those are most of what went. It is still work by hand
   (`docs/interview_recut.md`, "A listener's cut"): a new interview gets the
   automatic edit first, the whole conversation less the false starts and the
   questions a guest passed on, and the review email lists the weak exchanges
   with their times.

## 11. How far to trust this

* The readers on the bench are models. Against her rooms since Oct 21 the
  producer prefers the new line in 73% of moments and the first-time listener
  in 54%, which could be chance. The listener also reads the last eight lines
  of the real conversation, so a line in the rhythm she already has may sound
  more natural to it.
* The bench judges one line at a time. The practice hours judge a whole hour,
  but with practice guests. Neither is a listener. The show has too few
  downloads for an audience number to decide anything yet.
* One interview is one interview: the period averages in section 3 rest on one
  to thirteen rooms.
* Cost of this review: about $90 of text models, most of it whole practice hours
  and line comparisons, and about $20 for eight rooms with real voices.

## 12. Do not try again

* Asking her, in the brief, to react differently. Four rewrites.
* Handing her voice model a written line and telling it to say exactly that. It
  kept 6 lines in 30 and lost the closing questions.
* Rotating the shape of her turn. Six rooms.
* A stronger warning to the writer that its notes are private, with the plan
  taken away: it asked about unheard things more often, not less.
* A producer's note that tells the writer what to do next: it took a first-time
  listener's preference from 58% to 42%. A note may say what is finished and
  what the hour still lacks.
* A sentence in front that argues the other side: two wins in nine.
* Telling the writer to press the claim before anything else (version nine).
  A fixed order of preference turns one good way in into a formula.
* A ban on questions that open on "who" (version ten). No better on the moments
  it was written for.
* A claim picked by the producer and handed to the writer to ask about. It found
  one at 48 of 60 moments, most of them no longer what the guest was talking
  about, and the readers preferred those lines in 25 and 18 of 60.
* A longer silence timer. It was tried twice in October and made every wait
  longer without stopping her from talking over anyone.
