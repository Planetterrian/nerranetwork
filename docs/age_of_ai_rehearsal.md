# The Age of AI — rehearsal harness

*Oct 21 2026, from §7.5 of
[`docs/reviews/age_of_ai_review_2026_10_21.md`](reviews/age_of_ai_review_2026_10_21.md).*

Every other audio-affecting change in this network goes through an A/B
listen before a listener hears it. The interview show had no way to make
one: the only person who could sit on the other end of a rehearsal was a
real guest, and the Oct 19 prompt rebuild went into Jon Cheney's room the
same afternoon. This harness gives the show a guest who is not a guest, a
room that runs the real scenario, and a report that says whether a change
is better on the numbers that matter before anyone books it against a
person.

## What it is

- **A fixture guest.** `voximplant/scenarios/age_of_ai_fixture_guest.js` is
  a second Voice Agent that joins an interview room exactly the way a human
  leg does (`callConference("room-<run id>")`, role `guest`, the path the
  room probe already took) and plays a PAST guest. Its persona is rendered
  by `pipelines/voices/rehearsal.py` from the guest's published episode in
  `digests/age_of_ai/` (`pipelines/voices/prompts/fixture_guest.txt`: the
  About section, "What we talked about", and the guest's own transcript
  lines as a register sample — never Mira's lines). It records its leg and
  reports it through `/voices/leg-event` as a guest leg, so post-production's
  transcription reads it like any guest.
- **Three fixtures**, chosen for three registers
  (`pipelines/voices/fixtures/rehearsal_guests.yaml`): `roddy` (Roddy de la
  Garza, a warm storyteller who gives long answers), `vincent` (Vincent
  Rylan, terse, answers in a sentence and waits, says hello before the
  opening), `adrian` (Adrian Wolfberg, analytical, long arcs with pauses
  inside them). A change must hold up on all three.
- **Scheduled behaviours**, the same in every room, so two arms differ only
  in Mira's configuration: at minute two the fixture stops mid-sentence for
  two full seconds; at 3.5 it coughs (a clip played into the leg, repo
  variable `REHEARSAL_COUGH_CLIP`); at five it says "let me think" and
  waits; at 6.5 it pushes back on a question once; at eight it asks who
  someone is when a name is dropped. It never speaks first unless the
  fixture says so, never hosts, answers only the last of two questions, and
  stops when talked over.
- **Two arms.** `proposed` is what `fire_interviews.compile_mira_prompt`
  writes today on the fixture's real application, brief and lessons;
  `current` is the prompt the last completed real interview actually ran on
  (read from `interview_runs`, never from the repo). The proposed arm can
  carry an end-of-turn override, a `reasoning_effort` and a tools setting.
- **The measurement** is `pipelines/voices/audio_metrics.measure_audio` on
  per-speaker Whisper words placed on the room clock with
  `post_interview.room_offsets`: overlap, turn gaps, Mira's turn length, the
  guest's words per answer, self-answered turns, echo-open rate, the
  closing round, seams.

## Running it

Actions → **Nerra Voices — rehearsal**. The defaults are one room of the
proposed arm, fifteen minutes long, on `roddy` (Oct 23 2026). Fifteen is
the shortest room that reaches the closing round: the room reads a planned
length under 15 minutes as its 45-minute default, so the first twelve-minute
test room never opened the round. At fifteen the round is required at minute
ten and takes about three, so one room exercises the opening, the turn
decisions, the scheduled behaviours and the whole round.
Tick `candidate_scenario` to rehearse this branch's room code beside the
live one; `with_hold` adds the phone call at minute four. Choose `both` and
more rooms only for a prompt or setting change, where the two-arm
comparison below is the question.

Before any room is placed the job sends xAI one tiny text request
(`rehearsal.py preflight`): a 401/403, or a 429 that names credit, stops the
run with an error and no room is placed. During the run, a room in which xAI
refused every session (and Mira never answered) is recorded as refused, is
not transcribed, and no further room is placed.

The run attaches every room's JSON (metrics, room log, config, listen link,
transcript) as an artifact and prints the report in the step summary.
Nightly runs happen only while the repo variable `VOICES_REHEARSAL_NIGHTLY`
is `true`; with the defaults that is one room of the live configuration a
night.

Locally:

```
python pipelines/voices/rehearsal.py preflight
python pipelines/voices/rehearsal.py run --arm proposed --fixture roddy
python pipelines/voices/rehearsal.py run --arm proposed --fixture roddy --scenario candidate
python pipelines/voices/rehearsal.py report outputs/rehearsals/<day>
```

`--prompt-file` rehearses a prompt from disk instead of compiling or looking
one up. Results go under `outputs/rehearsals/` (gitignored).

One-time setup: the deploy workflow (**Deploy Voximplant scenario**) uploads
the fixture scenario beside the interview scenario and creates its rule
(`age-of-ai-fixture-guest`, pattern `^fixture-guest-never-dialled$`, so it
can never catch an inbound call). The runner creates a `guest_applications`
+ `interviews` pair per fixture with status `rehearsal` and
`session_kind: rehearsal`, which the fire cron, the screen, the briefs and
the reminders never select.

## What it costs

Every room runs two Voice Agent sessions, Mira and the fixture guest. The
report prints the room minutes and an estimate at
`XAI_VOICE_COST_PER_MIN` (default $0.05 per session minute; check the
voice line in the xAI console). One default room is about 30 session
minutes. The Oct 22-23 pattern (two arms, two or three rooms each, 22
minutes) was 90-130 session minutes per check, and 34 rooms in two days
came to about 870.

## The table read: rehearsing without Voice Agent minutes (Dec 2 2026)

*Patrick, Dec 2: improve Mira without paying for a voice room on every
iteration; keep voice rooms for the tests only a voice can answer.*
November's 20 voice rehearsals cost $30, more than the five real
interviews, and single rooms were too noisy to tell two briefs apart.

**What it is.** `pipelines/voices/table_read.py` (driver
`pipelines/voices/table_read_room.js`) runs the interview scenario itself
in node, started exactly as Voximplant starts it: a `CallAlerting` for the
room, the run row fetched, the guest leg admitted, the Voice Agent created.
Every decision is the room's own code (decideTurn, requestTurn, the plan,
the closing round, holds, time checks, hand-overs, the early sign-off cut).
Only the two voices are replaced, by text calls on `grok-4.3`:

- Mira's words come from a call carrying the session instructions, the
  room's per-turn instructions and the conversation items her voice session
  would have had, and go back through the room's real event listeners;
- the guest is the fixture scenario's own `instructions()` and `beatNote()`,
  read out of `age_of_ai_fixture_guest.js`, so the persona and the cues are
  the voice rehearsal's;
- time is simulated from word counts, and the VAD's stop arrives after the
  run's end-of-turn silence, as the live API sends it.

Each room is measured with the voice rehearsal's own measures
(`audio_metrics.measure_audio`, `rehearsal.room_log`) plus what her words
alone show: a question asked twice, two questions in one breath, a question
answered in her own turn, the room cutting in on a mid-thought pause.
Measures that mean nothing on a simulated clock (overlap, turn gaps,
restarts, turn seconds) are written as None, never as the number the
simulation happens to make.

**Running it.** Actions → *Nerra Voices — rehearsal* → `tier: table_read`.
It reads all three fixtures, `table_read_rooms` rooms per arm each (default
2, so 12 rooms), both arms. The proposed arm is the dispatched branch's
brief and room code; the current arm is the last real interview's prompt
and the room code of the last successful *Deploy Voximplant scenario* run.
Both arms carry the same interview plan. It has its own concurrency queue,
never touches the voice rehearsal budget, and commits one credit file
(`credit_usage_<date>_tableread_<id>.json`). Locally:
`python pipelines/voices/table_read.py run --fixture roddy --fake` is a
free smoke run with scripted voices.

**What it costs.** Measured on the Dec 2 runs: about $0.39 a room on
`grok-4.3` (60-70% of the prompt cached), against about $1.60 for the same
room in Voice Agent time, and a room reads in a few minutes. The default
check (12 rooms) is about $4.70; one room per fixture per arm, for a quick
iteration, about $2.30. It is cheaper, not free: most of the cost is Mira's
brief re-sent on each of her 60-80 turns.

**What its verdict means.** With many rooms per arm, each measure is read
as a difference in means with a 90% bootstrap interval. **FAIL**: a gating
measure (closing round, plan reached, self-answers, repeated or stacked
questions, one-liners, guest words per answer, the room taking a pause) is
clearly worse. **PASS**: something gating is clearly better and nothing is
clearly worse. **NO DIFFERENCE**: neither, at this many rooms; add rooms
before believing a single voice room either way.

**What it cannot see.** Talking over, end-of-turn timing against real
speech, cancelled-reply audio and restarts (Logan's "Durham makes sense"
twice), dropped sessions, the recorder, how anything sounds, and the voice
model's own wording habits: a text model stands in for Grok Voice, so its
one-liner and echo rates are a proxy that moves with the brief, not her
live numbers. In-call research is off (it needs the Worker).

### Which tier

| change | tier |
|---|---|
| the brief, a lesson, the question set, the closing round's words | table read to iterate; one voice room before it meets a booked guest |
| a room decision (plan moves, round logic, holds, stop rules) | table read to iterate; one voice room with `candidate_scenario` before deploy |
| a timing constant, the VAD or `turn_detection`, barge-in or cancelled replies, hand-overs, the recorder, voice or reasoning settings | voice room: the table read simulates exactly these |
| the rehearsal before a booked interview | always a voice room (project rule) |

`table_read.py needs-voice --base origin/main` reads a branch's diff and
says which; every table-read report prints the same lines.

## The room log

Each room's report section is read from the room's own trace and Mira's
transcribed words (`rehearsal.room_log`):

- the room's length against its plan, how it ended, sessions started,
  refused and rescued;
- the turn decisions (server turns rerouted, unfinished-clause waits,
  dead-air nudges) and holds entered and left;
- the closing round line by line as the room traced it, and a table of
  each closing question: when the room handed it and when her words first
  carried it. A question her words carry after the next one was handed, or
  more than 45 s after it was handed, is a turn behind; a question her
  words never carry is lost (the match uses the room's own patterns, so a
  reworded question reads as lost: listen before calling it);
- the room's quiet research (Oct 28 2026) line by line: each lookup it
  started (the guest, or an answer named only by its length), each finding
  it handed her, and each one that arrived in a hold or the closing round
  and was kept back. The end-of-room webhook stores the findings as
  `research_notes`; listen for whether she used one, and how.

Every fault the rehearsals found on Oct 22-23 (the silent hold exit, dead
air after a rescue, the repeated welcome, the round a turn behind) was
read here, not from the medians.

## What PASS means

**One arm (the default).** Every room is held to the checks a room can be
held to, from the review's §7.7 targets:

| check | rule |
|---|---|
| room ran | at least 75% of its planned length, not refused |
| self-answered turns | none |
| talking over | under one overlap event per ten minutes |
| closing round | complete (each question once, none said late, none repeated, all answered) and every question in her words, none a turn behind |
| dropped session | none rescued, none given up |

A failed check is **FAIL**; a check a room cannot answer (the round never
began) is **INCONCLUSIVE**, never a pass.

**Two arms** (`both`). The report takes the median of each metric over an
arm's rooms and prints **PASS** only when the proposed arm:

| metric | rule |
|---|---|
| `overlap_events` | lower than current |
| `self_answered_turns` | lower than current |
| `guest_words_per_answer_median` | higher than current |
| `mira_turn_sec_median` | not further from the 12–20 s band than current |

Read it with care: the same configuration's guest words per answer ran 31
to 84 across rooms, so a two-room median moves on the fixture, not only on
the change.

**The rule that binds:** a change to the room, the prompt, the end-of-turn
setting, the reasoning effort or the rotation policy ships to a real guest
only on a PASS *and* after the operator has listened to the room (the
listen link is in the report). A measurement is not a listen — the Oct 20
`[breath]` tag measured cleanest and was heard as too prominent.

## What it cannot do

- A fixture is a model playing a person: it will not be surprised, bored or
  moved. It tests turn-taking, pace, echo and the closing round; it does
  not grade warmth or whether a question landed with a human.
- The cough is a clip; without `REHEARSAL_COUGH_CLIP` that beat is skipped.
- The co-host is never in a rehearsal room.
- The fixture guest has no camera. The video version (Oct 28 2026) is
  tested in a test room with a person on camera: every rehearsal run row
  carries `grok_session_log.local_video: true`, so the studio records the
  camera there whatever the show's switch says.
- The Worker must treat a `session_kind: rehearsal` run as one to record and
  leave alone (no editorial passes, no gate-1 email, no guest email). Until
  it does, a rehearsal room's completion webhook would dispatch
  post-interview processing like a real one.
