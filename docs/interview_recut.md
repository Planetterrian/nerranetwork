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
   log prints counts.
4. **One of Mira's own opening sentences** comes off without word times:
   `"skip_ack": {"line_at": <where her line starts>, "until_sec": <where that
   sentence ends>, "ack": "<the sentence itself>"}`. The assembler starts the
   piece after the pause nearest `until_sec`. When it finds none it starts at
   the piece's own `start`, so put the question's first word there. `ack` has to
   be the sentence as the transcript has it: that is how the edit's transcript
   leaves it out. The log prints only how many words it had.
5. **A guest whose voice switches off to nothing between words** (their own
   noise suppression) can have a faint, even room put under the whole episode:
   `"room_bed_db": -64` beside `cuts`. The number that shows it is
   `episode_metrics.notes.shipped.digital_zero_sec`, normally under 80 seconds
   an episode. Nothing sets it by itself: it is a change to how an episode
   sounds, so it is heard first.
6. **Record, then assemble.** *Voice a narration pickup* with the slug, if the
   recorded text changed, and then *Assemble edited episode* with the slug. The
   second puts the new file on both review pages and emails Patrick.
7. **Check it by its words** before anybody listens: tier `word_times`,
   `<run id> --edit`. Then read the written copy in the package (notes, titles,
   posts, plugs, clips, newsletter, chapters) against what is still in the edit.
   A clip or a quote from a passage that was cut has to go too.
