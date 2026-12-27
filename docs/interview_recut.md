# Cutting an interview again by hand

For when Patrick or a guest asks for something out, or when one of the two
lists in the review email (claims to check, weakest stretches) is worth acting
on. The automatic cut is `pipelines/voices/auto_edit.py`; this is the other way.

**Nothing about an unpublished interview goes in the repository.** It is
public, and so are the Actions logs. The cut list and the recorded text live in
the Voices database, and every step below reads them from there.

1. **Write the new version as a new row** in `episode_edits`, with a slug that
   does not name the guest: `narration` (what Mira records: `lead`, `intro`,
   `outro`) and `edl` (the pieces, in order). Copy the row that is there now
   and change it. The old row and its file stay, so the old edit can come back.
2. **Mind the clocks.** `start` and `end` in a cut list are on the room's
   clock, the one `transcript_raw` is stamped with. The times in the review
   email are on the edit's clock. `interview_runs.grok_session_log.tracks.edit.clock`
   lists the edit piece by piece as `[room from, room to, edit at]`.
3. **Cut where the turn changes** when that is possible. Inside an answer, get
   the words first: Actions → *Nerra Voices — rehearsal*, tier `word_times`,
   `bench_args` `<run id> --at 6:20-7:00,600-612`. It takes about three
   minutes, the words are kept in `producer_runs` (job `word_times`) and the
   log prints counts. Where she says a line twice or breaks off and starts
   again, ask for ten seconds around the place and start a second before it: in
   a longer window the transcriber tidies the first try away. A short sound of
   hers a second or two before a line is usually that line, broken off. The
   transcriber can end a word a fifth of a second early, so a cut inside a
   sentence goes in one of the stops kept beside the words, under `talk`.
4. **One of Mira's own opening sentences** comes off without word times:
   `"skip_ack": {"line_at": <where her line starts>, "until_sec": <where that
   sentence ends>, "ack": "<the sentence itself>"}`. The assembler starts the
   piece after the pause nearest `until_sec`. When it finds none it starts at
   the piece's own `start`, so put the question's first word there. `line_at` has
   to be within half a second of the line's stamp in the transcript, and `ack` has
   to be the sentence as the transcript has it: that is how the edit's transcript
   leaves it out. The log prints only how many words it had. To skip only a false
   start, leave `ack` empty: the line stays in the transcript whole.
5. **Check that the opening clip plays the words under it**: `<run id> --clip`
   finds the sentence on the guest's own track and keeps the times it should
   have. The transcript's times for a line can be ten seconds out. The automatic
   edit has done this itself since Dec 27 2026 (`opening_clip.py`).
6. **A guest whose voice switches off to nothing between words** (their own
   noise suppression) can have a faint, even room put under the whole episode:
   `"room_bed_db": -64` beside `cuts`. The number that shows it is
   `episode_metrics.notes.shipped.digital_zero_sec`, normally under 80 seconds
   an episode. Nothing sets it by itself: it is a change to how an episode
   sounds, so it is heard first.
7. **Record, then assemble.** Copy the package row into `producer_runs` (job
   `package_backup`) first: assembling writes the edit's transcript afresh, over
   any correction made by hand. *Voice a narration pickup* with the slug, if the
   recorded text changed, and then *Assemble edited episode* with the slug. The
   second puts the new file on both review pages and emails Patrick.
8. **Check it by its words** before anybody listens: tier `word_times`,
   `<run id> --edit`. Then read the written copy in the package (notes, titles,
   posts, plugs, clips, newsletter, chapters) against what is still in the edit.
   A clip or a quote from a passage that was cut has to go too.
9. **Read the edit's transcript too**, at every seam: it is what the guest
   approves. It is cut by the transcript's lines, and the audio by the second,
   so a line half cut is printed whole or not at all. In an interview recorded
   before Dec 27 2026, look also for an answer that stands before its question:
   about one line an hour was stamped up to 40 seconds early
   (`heard_words.py`). `<run id> --lines` gives the lines as they are stamped
   today. Correct the words in `editorial_packages.edit_transcript`.
10. **He, she or they.** Copy written before Dec 27 2026 took it from the guest's
    first name. If the application does not say (`address.pronouns`), look for the
    guest's own page, and without one use the name or "they". `Pronouns: she/her` in
    the application's private `notes` settles it for everything written later.
11. **After Patrick's yes the guest has a week.** When they approve, or when the
    week passes in silence, Patrick gets an email that the episode is ready to
    publish, with the link and the id to paste. The file on the review page is
    the one that goes out, and nothing publishes it but a person.

## A listener's cut

The automatic edit is the whole conversation, less the false starts and the
questions a guest passed on. On Dec 27 2026 Patrick asked for great cuts of the
five interviews waiting for his yes, and each was cut again to the part worth
hearing: about 111 minutes in place of 173. The five plans are in
`producer_runs`, job `cut_plan`, and they are the examples to copy.

* **Read it once from start to end as a listener, before any cut list.** Keep
  what only this guest could say: a case, a mistake, a number they stand behind,
  a disagreement. Leave out an answer that repeats an earlier one, a question
  the guest could not use, Mira saying back what was just said, trouble with the
  sound, and the invitation to come back.
* **Mira's introduction, close and opening clip are written again** for what is
  left. So is all the copy: read every sentence of it beside the new transcript.
* **Get the words of the whole room once** (`<run id>` alone, 5 to 14 minutes) to
  choose the pieces. That pass is up to 0.6 seconds out, and it hides two things:
  a question Mira started twice, and the last word before a pause inside a
  sentence. A word that lasts far longer than its letters is the sign of the
  first.
* **So before building, ask for windows that begin and end exactly where the
  pieces do.** What such a window hears is what a listener will hear at the join.
* **When the edge of a piece moves, move the stamp of the line beside it.** The
  printed transcript keeps the lines whose stamp falls inside a piece, so a line
  that was cut can come back, and one that was kept can vanish.
* **End a suggested clip just inside the guest's last piece.** An end that falls
  in a stretch that was cut runs on into whatever comes next.
* **Then compare the finished file's words with the printed transcript,** all of
  it (`<run id> --edit`), before Patrick is told that it is ready.
* **Look up the figures a guest gives as facts about the world,** and tell him
  which hold, with the page that shows it, and which do not. A wrong one is still
  the guest's own sentence: they can correct it when they get the transcript, and
  nothing we write repeats it.
* **Look up who the guest is on the company's own page, the day the cut is made.** A
  guest who booked without applying gave only a name and an address, and a company
  can change its name after the talk. Mira says the name, the role and the site as
  that page has them, and the same facts go on the guest's application (title,
  company, links, a sentence about them), because the episode's page prints them
  from there. Both review pages show them in boxes. What the guest changes is what
  is printed, and the email with their choice tells Patrick when the recording or
  the notes still say it the old way.
* **Read the top of the page as one piece.** The title, the line under it
  (`social_copy.hook`) and the first paragraph of the notes stand one above the
  other, so the notes open on something the headline has not told already.
* **The mail to the guest owes them two facts,** and the review page now starts the
  word to the guest with them: an apology when the day Mira named in her thank-you
  note is past, and how long the talk and the episode are when the episode is
  clearly the shorter. Patrick changes it or clears it, and his Approve sends it.
  The guest's own page gives both lengths too, and says how to ask for something to
  go back in.
