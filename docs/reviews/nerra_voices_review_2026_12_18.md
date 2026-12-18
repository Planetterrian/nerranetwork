# Nerra Voices, The Age of AI and Mira: full review (Dec 18 2026)

Asked by Patrick: question quality, guest experience, Mira's learning loop,
and anything else that makes the shows better for listeners and guests.
Read from the nerra-voices Supabase tables (`episode_grades`,
`episode_metrics`, `show_lessons`, `interview_briefs`, `interviews`,
`guest_applications`, `editorial_packages`), the post-interview and weekly
lessons workflow logs, the prompts under `pipelines/voices/prompts/`, the two
RSS feeds and `api/op3_stats.json`. The room build that Dillon Mohr's
Dec 21 room runs on is handled in its own thread and is not touched here.

## 1. Where the shows stand

| | Age of AI | Nerra Voices |
|---|---|---|
| Published | 18 episodes | 7 episodes |
| Downloads, 30 days (OP3, Dec 16) | 102 | 18 |
| Waiting at gate 1 | 3 | 2 |
| Booked ahead | 1 (Dec 21) | 1 (Feb 18) |

Grades (28 scorecards): median overall 7 in late September, 4 to 5 every
room since Oct 21. The audio numbers moved the right way in the last two
rooms (dead air 140-500 s down to 50 s, reply gap 4.5 s down to 3.6 s,
self-answers 9-14 down to 0-1), so the timing work landed. What did not move
is how she opens a reply: `label_open_rate` sits at 0.33-0.48 in every room
since Oct 29, and the bare-question rate fell to 0.04 on Dec 9 (nearly every
turn carries a preamble). Every grade note since Oct 19 names the same habit.

## 2. Mira's learning loop has not run since it was rebuilt

* `adopt_lessons_weekly.py` (the Monday pass built Oct 21 that adopts,
  merges, drops and retires lessons) sent `created_at=gte.<...+00:00>` to
  PostgREST. The unencoded `+` reads as a space, so both shows got HTTP 400
  on every Monday run (checked Oct 26 through Dec 15). `main()` caught each
  show's exception and returned 0, so all eight runs show green. This is the
  fourth time this exact defect shipped in the voices pipeline
  (fire_interviews in July, guest_survey and generate_briefs in October).
* Result: the last lesson decision in `show_lessons` is Oct 23. Two
  proposals from Nov 11 and Nov 13 have sat unread for five weeks. No lesson
  has been retired by its metric, ever.
* Since Nov 13 the grading pass proposes nothing (0 for Logan and MaryAnn).
  It sees the same faults, finds a standing lesson that already says so,
  and records a relapse. The relapse counts are the loop's real output: the
  "never restate or label the answer" lesson has relapsed 17 times, the
  opening-speech lesson 13 times, the closing lesson 8 times.

So the loop is closed on paper and open in practice. Its design assumes that
a sentence in her prompt changes behaviour; fourteen weeks of relapse counts
say it does not for the faults that matter. Lessons work for content
(who a guest is, what to ask about); they do not work for a speaking habit
of the voice model. Those were moved into the room (turn shapes, the
closing round, the hold rules) or into the edit, and the room moves have
been the ones that worked.

Fixed in this PR: the timestamp is a `Z` instant and a failed show fails the
job. **Merge it after Dillon's room**: the next Monday run (Dec 21, 14:51
UTC, two hours before his 17:00 UTC room) would adopt the two waiting
proposals, both of which ask for a one-sentence reaction after every answer,
the shape Patrick asked to get rid of on Nov 4.

Proposed (not built):

* **L1.** Drop the two waiting proposals by hand before the first working
  run, and point the weekly pass at the relapse counts: a lesson with 5+
  relapses is reported to Patrick as "the prompt cannot fix this; room or
  edit?" instead of staying in her prompt.
* **L2.** Retire the lessons the brief already governs
  (`SUPERSEDED_BY_BRIEF` lists four; `retire_lessons` was never run on
  them).

## 3. Question quality

The prepared questions (`question_generation.txt`) are competent and
correctly shaped for the ear, but they are almost all **mechanism
questions** about the guest's product: "How do policy-bound agents pull
alternative data into credit identities...", "How exactly does the scoring
process work from raw dialogue?", "How does vertical industry data give
agents an edge?". A mechanism question gets an explanation, and an
explanation is the least interesting thing a founder can say on a podcast.
Across the five most recent briefs (Tamara, Surendra, Tahir, Logan,
MaryAnn), 18 of 35 questions ask how something works, and one asks for a
particular case (Logan's seed-stage company). Read by hand; the count is a
judgment, not a metric.

What the transcripts show:

* Her best questions are the ones she builds herself from the thread, not
  the handed ones. MaryAnn (Dec 9, 10:20): "Where do you draw the line
  between AI as the engine behind the work and AI as the thing the audience
  meets?" Logan (14:21): "Can you think of a time that gap showed up in
  something an investor was about to do?" Both are tension or instance
  questions; both got the longest answers.
* The handed plan questions read stiffly aloud because they carry the
  brief's jargon ("scores on complexity handling and coachability"); Logan
  asked for the question again at 12:22.
* She still stacks: "The content itself? Or the structure you built around
  it?" (MaryAnn 03:34), "Is it more in how they talk to investors or how
  they talk to their own team?" (Logan 07:51).
* The label habit in its current form is a fragment of the guest's own words
  repeated, sometimes twice: "Gap in one line.", "Sentence structure over
  content. Sentence structure carrying...", "Talking head with an iPhone.
  Talking head with an iPhone in decent audio.", "15% on your own site. 85
  out in the world." The doubling is the cancelled-reply restart that #1796
  fixed (deployed Dec 16; neither room ran on it).
* One survey (Blaine, 2 of 5) and one guest note (Oct 5: the question
  about a previous guest "felt awkward and poorly framed") are the only
  guest feedback on questions.

Proposed:

* **Q1. Rebalance the question set toward stories and stakes.** In
  `question_generation.txt`: at most two "how does it work" questions; at
  least two that ask for a particular moment (a decision, a failure, a
  customer, a day), described by shape, never with a quotable example; the
  tension question asks what the guest is betting against, not "do others
  report a trade-off". Table-read first (the brief change tier), then a
  voice rehearsal; never before a booked room without one.
* **Q2. Strip brief jargon from handed questions.** The ear lint
  (`questions_for_the_ear`) measures length and stacking; add a plain-words
  check that flags a handed question carrying a noun phrase from the
  episode thesis the guest has not said yet.
* **Q3. Make the thesis a listener's sentence.** The thesis drafts are dense
  ("hallucination debt and vibe blur accumulate inside the teams") and they
  become the episode titles (section 5).

## 4. Guest experience

The room itself is far kinder than in October: two-turn opening with the
first question inside a minute, spoken repeat, the closing round, the
cut-short hold on the thank-you, passed questions cut. The open problems sit
before and after the room.

* **Promises past due.** `guest_thanks.py` tells every guest the edit
  reaches them "within about a week" and names the date. Logan (Nov 30) is
  at 18 days and MaryAnn (Dec 9) at 9 days, both at gate 1 with the review
  email sent to Patrick on the day, and neither is on
  `docs/outstanding.md`. Gary and Surendra are held by Patrick's pick 7b;
  Tahir's room was cut short. Nothing tells Patrick when a promised date
  passes.
* **Surveys.** 15 sent since Oct 20, one answered (Blaine, 2 of 5, "the
  laginess between my answers and the next question"). The email a day later
  is the wrong moment.
* **Booking.** 32 approved guests never booked (24 Age of AI, 8 Nerra
  Voices); only one room is booked for the next two months on each show.
  Of the cancelled rooms, 9 were "reschedule requested", and the Nov 5
  request was a time-zone mistake ("I thought I was setting it for 1 pm
  CST").

Proposed:

* **G1. A gate-1 promise alarm.** The daily action list and the producer
  digest list every package whose promised date has passed, with the
  guest's name and the days over; if Patrick cannot listen, the guest gets a
  short "it is taking longer, here is the new date" note from Mira (drafted
  for his approval, never sent automatically).
* **G2. Ask in the room.** The studio page asks one question after the
  closing round, before the guest leaves: a 1-5 and one optional line. It is
  the plan item 5 from Nov 24, still unbuilt; the day-later email stays as
  the fallback.
* **G3. Chase the approved list.** A one-time Mira note to the 32 approved
  guests who never booked, with the Cal link and the guest's own time zone
  stated in words on the booking page.

## 5. Audience

* **Titles are clipped theses.** "Ep18: Blaine Mathieu — A thirty-year
  Silicon Valley operator turned agentic-AI advisor maps why…", "Ep17: Luke
  Miler — A subscription engineering founder shows how pairing senior
  developers". They describe the guest's CV and stop mid-sentence in the
  podcast app; none says what a listener gets. Proposed **A1**: the title is
  the best line the guest said, or the question the episode answers, built
  through `engine.titles` with `fit_first_clause`, never a clipped thesis.
* **The guest mix is one guest.** Of the 18 Age of AI episodes, 15 are
  founders, agency heads or operators describing their own business; a
  novelist (Ep7) and an intelligence scholar (Ep3) are the exceptions. The
  screen rewards "real work behind the application", which they all have. Proposed **A2**:
  the producer's screen adds a show-level balance (a researcher, a skeptic,
  a person affected by AI, a practitioner inside a large organisation) so a
  listener does not hear the same pitch shape every week.
* **Fix the habit for listeners in the edit.** The label opener is the
  grader's top complaint and the one thing a listener hears every minute.
  The edit already cuts by word timestamps on separate tracks and never
  touches her lead-ins. Proposed **A3**: the auto-edit trims a reply's
  opening fragment when it repeats the guest's last words, on her own track
  only, logged on the cut list; the guest heard the room as it was, the
  listener gets the cleaner turn. Audio change: one listen before it ships.

## 6. Smaller findings

* **Narration retakes (fixed in this PR).** Every checkable paragraph of the
  last three episodes' intro and outro "came back at 71-84% of its script"
  and was recorded three times. The check assumes 2.4 words a second; she
  reads at about 3.1. Now 3.0, so a complete read is kept on the first take
  and the cut-off check keeps its margin.
* **Slack is not configured** for the voices workflows ("No Slack webhook
  configured — notification dropped" on every processed room), so every
  notify_operator line, including the weekly pass's summary, goes nowhere.
* **Nerra Voices' audience** is 18 downloads in 30 days. Worth deciding
  whether it stays a separate feed or becomes episodes of one interview show.

## 7. Ranked

1. Merge this PR after Dillon's room (loop runs again; narration stops
   tripling).
2. G1: clear Logan and MaryAnn, or send them a new date (Patrick).
3. L1 + L2: prune the lesson queue so the first working Monday run adopts
   nothing that fights the brief.
4. A1 titles and Q3 thesis (one change, both surfaces).
5. Q1 question rebalance, through table read then voice rehearsal.
6. G2 in-room rating.
7. A3 lead-in trim in the edit (listen first).
8. A2 guest mix, G3 chase.

## 8. Built the same day

Patrick asked for all of it on Dec 18. Dillon Mohr's room on Dec 21 runs on
the build that was rehearsed, so everything that reaches Mira's prompt, a
question set or the studio page is dated from Dec 22 in code, whenever the
PR merges.

| Proposal | What was built | State |
|---|---|---|
| L1 | The weekly pass moves a standing lesson broken five times or more to `beyond_prompt` (out of her prompt, kept on record) and emails its decisions, since Slack is unset. | From the Dec 28 pass. The Dec 21 pass decides nothing. |
| L2 | The same pass retires the four rows the Nov 4 brief replaced. | From Dec 28. |
| Q1, Q2 | `prompts/question_balance.txt`: at most two how-it-works questions, at least two about one particular moment, a tension question about what the guest is betting against, plain words. A question with more than one long or compound word is rewritten for the ear. | Interviews scheduled from Dec 22. |
| Q3 | `prompts/thesis_for_listeners.txt`: the thesis is a sentence for a listener whose first clause stands alone. | Interviews scheduled from Dec 22. |
| A1 | The social pass writes three listener titles from the transcript; publish uses the first that fits whole, and writes them for an older package. A title is never clipped to fit. | On at merge (next publish). |
| G1 | The producer digest lists every edit past the date its guest was promised, with the days over, and says so in the subject. | On at merge. |
| G2 | The studio asks for a 1 to 5 and an optional line as the room ends; the answer fills the survey columns, and the email survey skips a guest who answered. | Studio page from Dec 22; Worker route at deploy. |
| G3 | `rebook_approved.py` and its manual workflow: one note, once, to an approved guest with no interview. | Writes to nobody until run with `send`. |
| A2 | The screening prompt sees the roles of the last eight recorded guests and says how an applicant sits against them. | On at merge. |
| A3 | `auto_edit.echoed_openers` finds a short opening line of Mira's that hands the guest's words back, never her question and never her only line. Every EDL records what it found. | Cut is off (`VOICES_TRIM_ECHO_OPENERS`). |

Not changed: the room (`voximplant/`), Mira's brief, and anything deployed.
CLAUDE.md has no new line because the file is at its size limit; this
section and `docs/outstanding.md` carry the rules.

