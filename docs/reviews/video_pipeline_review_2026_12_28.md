# Video pipeline review, Nov 27 - Dec 27 2026

Thread "Upgrade video quality and efficiency" (Patrick, Dec 28): review the
last month of video production and posting in depth, and find ways to make
the videos much better and the work more efficient, using the newest and most
efficient systems. Follows `video_check_2026_12_22.md`. Built in PR #2071
(the faster render, no price cards) and PR #2076 (the ranked plan).

## In one paragraph

The video job is reliable (367 of 367 renders landed) and cheap in money
($122 of images and clips for 362 episodes), but slow and repetitive. Most of
its time goes to rendering English long-forms whose median is under 20 views
on nine of twelve shows, and about a third of the filter time in that render was one
ffmpeg filter running on one core. The pictures are the weakest part: a
long-form shows 8 to 19 pictures, each two to four times; the hook Short cuts
away from its own story after the first picture; eleven pictures in the month
were made-up photos of real public figures; and every SpaceX and Tesla video
still put the share close on screen after the Dec 25 price decision. This
pass makes the render faster at the same look (27-32% locally; 12% on a
runner rehearsal on a slower machine, about 29% allowing for it) and takes
the price cards off; PR #2072, merged the same morning from the app thread,
already keeps real people out of every picture. The ranked plan spends the saved time,
and a little money, where the audience data says it matters: real mission
pictures for the space shows, more pictures per story, Shorts that stay on
their story, and captions that spell names right.

## The month in numbers

**Work.** 367 render-video jobs, every one landed (the 8 runs marked
"cancelled" were only the trailing homepage job); 362 episodes have video.
106.5 job-hours, 70.6 of them inside the long-form render. Over Dec 21-27 the
median long-form render was 661 s (69 renders), 1.49 times the audio (p90
1.71). MAG 7 Ep096 on Dec 27 is typical: a 1,163 s job, of which the
long-form took 850 s, the hook Short 72 s (22 s slideshow, 50 s composite)
and the X clip 65 s (a second full render of the Short without the YouTube
asks).

**Money.** $95.26 of Grok Imagine stills and $27.23 of motion clips, $122.49
in all, about $0.34 an episode. Actions minutes cost nothing (public repo), so
render time matters as time to publish and as headroom in the run budget
(Omni View's long-form took 2,234 s on Dec 22 against a 1,949 s estimate).

**Results** (videos published Nov 27 - Dec 24, read Dec 27):

| | videos | views | per video |
|---|---|---|---|
| EN long-forms | 251 | 8,558 | 34 (mean) |
| EN Shorts | 276 | 5,396 | 20 |
| RU Shorts | 226 | 27,048 | 120 |
| FR Shorts | 141 | 6,522 | 46 |

EN long-form medians: Tesla 74.5, SpaceX 43.5, Models & Agents 21, AI Chips
15, Fascinating Frontiers 14.5, MAG 7 14.5, Beginners 12, Modern Investing 9,
Omni View 8.5, First Principles 8.5, Unintended Consequences 4,
Planetterrian 3. The RU Fascinating Frontiers Shorts had a median of 161.5.

Four weeks to Dec 27 (`api/youtube_growth.json`): EN 21,618 views and 43 net
subscribers (prior four weeks 28,620), RU 39,695 and 33 (prior 60,713), FR
11,305 and 17 (prior 6,858); the latest week may still fill in. EN weekly
views averaged about 9,200 in October and 5,400 in December.

## What the videos look like

Frames of the Dec 27 long-forms and Shorts (sampled twice a second for the
holds), plus the gallery manifest's prompts for the month.

1. **Pictures repeat.** A long-form shows 8 to 19 distinct pictures, each
   two to four times. The median hold is 9-14 s on the 6-7 minute shows and
   over 25 s on Models & Agents (15 minutes against the 36-slot cap,
   `engine.scene_scheduler._MAX_SLIDESHOW_SLOTS`). SpaceX Ep205 used 10 fresh
   pictures, 5 from the library and 3 stock b-roll clips for 6 minutes.
2. **Made-up photos of real people.** Eleven gallery prompts named a public
   figure: Musk "seated at a wooden desk signing papers" (SpaceX, Dec 27, in
   the long-form and the Short), Trump twice, Vance and Putin (Omni View),
   Bezos twice (Beginners) and Jensen Huang three times (MAG 7). The picture
   editor's brief allowed a person "when the story is about a person", and
   one prompt was a headline used whole. On a network whose promise is that
   every story is sourced, a photoreal picture of a CEO doing something no
   source reported is the wrong kind of picture, synthetic-media flag or not.
   Fixed on Dec 28 by PR #2072 (see below).
3. **The hook Short leaves its story.** After its first picture the Short
   cycles through the episode's other stories' pictures
   (`engine.visual_reuse.short_visual_extras` takes one fresh scene per
   story plus two library scenes): Mars and Webb pictures under the
   spacewalk story on Fascinating Frontiers, a satellite dish and Musk under
   Starship on SpaceX.
4. **Captions run over the end card.** On 5 of 8 Shorts (Tesla, SpaceX, FF,
   MAG 7, UC) the last words' captions sit on the end card's cover strip.
   The order is deliberate (captions burn after the end card so spoken
   words keep their captions); the layout is what needs to change.
5. **The share close on screen.** Every SpaceX and Tesla video showed the
   close as a fact card ("$410.65 / Down $14.11"), 50 cards in December,
   after the Dec 25 decision took quotes off every page and email.
6. **Image faults the prompts do not stop.** Screens with gibberish UI text
   on Models & Agents and Omni View despite the no-text hint; very dark
   Models & Agents scenes; generic suited men on Omni View and UC.
7. **Names in captions.** Whisper's words differ from the script on 14.3% of
   capitalised words; the Dec 1 caption fix (`engine.caption_text`) brings
   that to 6.8%, and most of the rest are spelled numbers and possessives.
   True misses remain: Cerebras as "Cerebrus", Kimbal as "Kimball", Kalshi
   as "CalShi", Claude as "Clod", Xinhua as "Jinhua", Mladenov as
   "Maladinov". Two shapes are systematic: a name that opens a sentence is
   never respelled (`_takes_script` skips sentence-initial capitals), and
   the hook Short reads the spliced (map-cut) transcript, where the fix
   loses its alignment ("Joshua Kutrick and a Neil Menon" in FF Ep296's
   Short, spelled right in the long-form).

What is not a defect: the "blank amber frame" at 83 s in SpaceX Ep205 is a
blurred real exhaust clip, and "TSLAming" in a Tesla caption is in the
script itself.

## Built in PR #2071

1. **The same picture, rendered faster.** ffmpeg's `vignette` filter
   has no slice threading, so every long-form, Short and X clip graded on one
   core (about 13 ms a 1080p frame) while the other three waited. The Sep 13
   preset trial had already shown the encoder was not where the time was.
   `engine.video._grade` paints the same factor (ffmpeg's own formula) once
   into an alpha mask and lays it on with `overlay`, which is threaded. On
   the real builder (4 cores, a 60 s episode, the same Ken Burns seed): 55-59
   s against 81 s, PSNR 49.2 dB and SSIM 0.994 against the old graph; the
   vignette alone lands within two code values (mean 0.3). Every render path
   was rendered and checked: single pass with and without the opening clip,
   two-stage, the cover fallback, the Short slideshow, the Short cover card.
   On GitHub's runner a rehearsal of MAG 7 Ep096 on the branch (run
   52227156376, nothing published, 27 uploads refused) rendered the long-form
   in 748 s against 850 s for the same episode on main on Dec 27: 12% as
   measured, on a slower machine. The Short's first stage, which this change
   does not touch, took 27 s there against 21.5 s on Dec 27's run; scaled by
   that step the gain is about 29%, in line with the local benchmark. The X
   clip's graded stage took 35 s against 43 s. One pair on two machines
   cannot pin the number, so the register reads a week of production:
   `render-grade-mask-2026-12-28` (661 s to 530 s or under, readout Jan 5).
2. **No share-price cards while prices are off.** `engine.fact_cards` skips
   a spoken quote ("TSLA closed Friday at", "SPC -X is trading at", with
   Whisper's letter-by-letter spellings joined first) and the change
   sentence after it while `engine.share_prices.prices_shown()` is false. A
   deal that "closed at $32 billion" or an offering keeps its card. Across
   December's 430 transcripts it removes 52 quote cards (25 SpaceX, 25 Tesla,
   two from one ETF quote on Modern Investing); other figures take 8 of the
   freed places, so the total goes from 1,952 to 1,908. The host still says
   the close.

Guards: `tests/test_video_pipeline_review_2026_12_28.py`. CLAUDE.md is 38
bytes under its cap, so no line was added there.

**Made-up people: shipped the same day in PR #2072.** The app thread found
the same pictures that morning. Its `engine/picture_people.py` puts the rule
in both picture-editor prompts (scene briefs and story-body shots), takes a
real person's name out of every text that leads a picture or clip prompt
(briefs, subject lines, both motion clips, the thumbnail), and stops the
gallery reusing a picture whose prompt named somebody. This PR's first
version added a hint to every prompt instead; it dropped it when it merged
main, so the rule has one owner.

## The ranked plan

Ranked by what the audience data says matters, then by cost. Patrick, Dec 28:
do all of them. What has shipped, and how it differs from the plan, is under
"Built from the plan" below.

1. **Real mission pictures for the space shows.** Fascinating Frontiers is
   the network's reach engine in Russian (median 161.5 views per RU Short
   against 14.5 for its EN long-forms), and SpaceX and Planetterrian cover
   the same missions. NASA's images and video are generally not under
   copyright in the US; NASA asks for credit, no implied endorsement, no use
   of its logos, and care with identifiable astronauts in commercial use.
   A picker that matches a story's mission names against NASA's image
   library would put real photographs of Artemis, the ISS or Webb where an
   AI render stands now, at no cost, with the credit line the gallery
   already carries for stock imagery (Nov 3). ESA's open images are CC
   BY-SA IGO (share-alike), so they are case by case, and SpaceX's own
   photos need their own licence check. Read: FF retention at a fixed age
   and the RU dub Shorts against the month before.
2. **Hook Shorts that stay on their story.** Give the Short two or three
   vertical pictures of the hook story itself (variants of the same brief)
   instead of one picture per story. About two extra images a Short, $0.04,
   roughly $11 a month across 276 EN Shorts. Read: hook-Short average view
   percentage and day-3 views against the same shows' December.
3. **More pictures per story, so nothing repeats.** Two pictures for each
   story instead of one (about 9 more per long-form, $0.18, about $45 a
   month), so a 6-minute show needs no picture twice. Do this after the
   story-body readout (Jan 5), which tests shot plans by airtime on the same
   long-forms; if story body wins, this is its next step.
4. **Captions that keep their names.** Respell the full transcript before
   the map cut, so the hook Short keeps the long-form's corrected names, and
   treat a sentence-initial capital as a name when the script uses the same
   word capitalised mid-sentence. No cost. Read: re-run the name check on a
   week of Shorts (residual true misses should fall from about 1 in 15
   capitalised words).
5. **Captions and the end card stop overlapping.** Raise the caption band
   above the end card's cover strip for the last 3 s, or move the strip
   below the band. No cost; one rehearsal render to check.
6. **Fewer renders nobody sees.** Beginners still renders a 350-700 s
   long-form every day for the Apple video feed alone (its YouTube long-form
   is held to Jan 13), and nothing in the repo measures that feed (video
   enclosures carry no OP3 prefix). Either skip that render during the hold
   or measure the feed first. The same question applies to any show the
   Jan 22 long-form readout (`en-long-narrowing-2026-12-15`) takes off
   YouTube. This one is Patrick's call.
7. **Fix the image faults by show.** Models & Agents: brighter scenes and no
   screens (screens are where the gibberish text comes from); Omni View and
   UC: places and objects rather than generic people. Show YAML changes, one
   rehearsal render each.
8. **Try the newer still model on one show.** `grok-imagine-image-2.0` costs
   $0.04 an image against $0.02 today. Under the model playbook: one show
   (FF) for two weeks, read the frame audit (text, darkness, repeats) and
   retention, never a network flip. About $0.22 more per FF episode.
9. **Full-motion hook Shorts on the shows where motion won.** The hook clip
   already runs on `grok-imagine-video-1.5-lite` (image to video, $0.03 a
   second at 720p, the cheapest model the code knows). Animating three or
   four of the Short's pictures instead of the first one would cost about
   $0.50-0.70 a Short, $50-65 a month on Tesla, SpaceX and FF. Only after
   the image-to-video readout (Dec 31) holds its HIT.
10. **The X clip reuses the Short's slideshow.** The X copy renders the
    Short's whole slideshow again (22 s on MAG 7) only to drop the YouTube
    asks from the composite. Small, about 20 s an episode.

Not proposed: switching video vendors. None of the alternatives priced for
this review (Google's Veo 3.1 Lite and Fast, Kling, Seedance, Sora, LTX) is
meaningfully cheaper than xAI's 1.5-lite at 720p for a comparable clip, and
the network's clip, image and brief calls already run on one xAI key with
pinned models. Not proposed either: another opening-cut experiment (the map
cut read no difference, Dec 15).

## Built from the plan

PR #2076, merged on Dec 28 at 09:19 UTC, in the middle of that morning's slate:
Unintended Consequences and First Principles of Dec 28 were made without it,
the shows after them with it. Dec 29 is the first whole day, and every readout
below counts from there.

**Rows 2, 4, 5, 9 and 10** (registers `shorts-storyboard-2026-12-28`, readout
Jan 14, and `hook-short-full-motion-2026-12-28`, readout Jan 25; guards
`tests/test_shorts_storyboard_2026_12_28.py`).

- **Row 2 went further than planned.** Two or three extra pictures would still
  have been cut at even intervals. `engine/short_storyboard.py` cuts the
  narration into five beats at sentence and clause ends (never inside a name
  or a number), one text call writes a scene for each, and every picture is
  shown whole and closer, which is free at 1584x2816: about ten hard cuts in
  35 seconds, each on a word. It runs on every show and all three channels.
- **Found on the way: the dub channels showed the wrong pictures.** The gallery
  manifest lists the newest picture first and the dub publishers read it as it
  stood, so every Russian and French long-form, thumbnail and Short opened on
  the LAST story's picture. And a dub's second and third Shorts tell other
  stories, for which no upright picture existed, so they showed the hook's in
  reverse. The hook Shorts now take the English pictures in order, at no cost;
  the others get four pictures of their own story (`engine/dub_shorts.py`,
  about $0.08 each, some $22 a month: not in the plan's estimate).
- **Row 4.** Names are respelled against the script before the map is cut out
  of the transcript, not after, and a name that opens a sentence counts as a
  name when the script capitalises it elsewhere: 179 more words put right over
  December's 242 English episodes, all of them read. Three map edges in a
  month kept the map's last word ("dive.", "follow.") in front of the story;
  they are snapped to the sentence.
- **Row 5.** The end card is a panel, not a full frame: the show's cover, the
  subscribe button and the network's other shows, above the captions, while
  the story's last picture keeps moving behind it.
- **Row 9 shipped as an A/B, because its gate was only half met.** On Dec 27
  the opening clip's day-3 views were no better than the holdout's (median
  16.5 against 26 and 24) while the share held at day 7 was far better (64%
  against 46% and 41%). So half the hook Shorts on Tesla, SpaceX and
  Fascinating Frontiers have beats 2 to 4 animated as well ($0.48 a Short),
  and the other half keep the opening clip.
- **Row 10.** The X copy is composed over the Short's own picture track.

**Row 1: real photographs** (`engine/real_photos.py`, `data/real_photos.json`,
[`docs/real_photos.md`](../real_photos.md); register `real-photos-2026-12-28`).

- A library looked at by hand, one photograph at a time, and not a live search
  as the plan had it: a search by mission name returns artist's concepts, logos
  and astronauts' faces. 436 photographs of 73 missions, craft, telescopes,
  worlds and launch sites; 381 are in the public domain, 18 CC0 and 37 CC BY,
  and 349 of them are NASA's. Left out: anything share-alike (ESA's open
  images) or non-commercial (SpaceX's own photographs since 2019), a company's
  photograph that NASA's library only passes on, artist's concepts, and anyone
  who can be recognised.
- A story gets one only when it is about that subject. Each is captioned and
  credited on screen and in the description, never opens a video, and never
  goes to a picture model or the gallery. In a replay of Nov 27 - Dec 27,
  Fascinating Frontiers would have shown 256 in 31 episodes and SpaceX 171 in
  31. **Planetterrian would have shown 6 in 30**: its stories are mostly
  health and biology, so it stays with drawn pictures.
- NASA's photograph of Booster 24 on its way to pad 39A, taken Dec 17, stands
  in the rehearsed SpaceX Short about that booster.

**Row 3: a picture for every cut** (`engine/story_body.py`; register
`picture-for-every-cut-2026-12-28`; in the story arm of the running test, and
on Unintended Consequences and First Principles every day).

- A story has a picture for every 15 seconds, every 10 in the lead's first
  minute, and one that has to come back comes back closer. In a replay of 120
  episodes on twelve shows a long video has 26.8 pictures for 40.4 cuts and
  spends 0.6% of its time on a frame already seen (about 65% of its cuts
  before).
- **Found by rehearsing it: the pictures did not say what was being said.**
  They were written from the chapter's heading, and a chapter can run over
  several stories: one on AI Chips lasted eight minutes and showed six
  pictures of its first subject three and four times each. Now the schedule
  is planned first, the words spoken over each picture are collected, and one
  text call writes every picture from its own words, told what the machine or
  the place looks like, because the picture model draws a made-up craft for a
  name it does not know.
- **One answer in twenty was mostly missing.** In a rehearsal of Fascinating
  Frontiers the call sent ten scenes for 22 places; ten was under half, so all
  of them were thrown away and the video was drawn from its headlines. Scenes
  are now asked for and read by the number of the passage they belong to, what
  was written always stays, and the missing numbers are asked for once more.
  Actions "Scene bench" (`scripts/scene_bench.py`) runs that call on the last
  two episodes of ten shows in two minutes for about 20 cents: 554 scenes for
  554 places, 15 of them (all SpaceX Ep204) only on the second asking.
- **First Principles had never had its own long pictures.** An episode is one
  story, and the video job threw a plan away unless two stories had pictures,
  so its long videos ran on pictures from earlier episodes. Fixed.
- **The Russian and French long videos follow the English one**
  (`engine/dub_long.py`; guards `tests/test_dub_long_2026_12_28.py`). They ran
  the pictures on a timer and began again from the first. The English job now
  writes down what is on screen when, and a dub shows it at the same share of
  its own length: over 37 dubs a name is said within 2-3 s (median) of the
  same share. No cost.

**Row 6: Beginners' long render pauses with its YouTube hold.** Measured first,
in Cloudflare's request logs for the seven days to Dec 28: Apple's app fetched
SpaceX's video feed every day (16 to 605 requests), Tesla's on two days,
Fascinating Frontiers' on one, and Beginners' and Models & Agents' never.
`engine.video_feed.renders_alone` stops a long render that only the video feed
would use; the feed stays as it is and the long render comes back with the
long-forms on Jan 13. Saves 350-700 s a day.

**Row 7: pictures by show** (register `picture-direction-2026-12-28`). Eleven
shows say what belongs in their pictures: daylight, real places and things, no
screens full of code, server halls or boardrooms. Some of the faults were in
the shows' own style lines (Tesla's asked for software on screens, Models &
Agents' for dramatic lighting). On every video the dark corners are much
lighter now (`RENDER_LOOK_VERSION` 3): with the brighter pictures they were
the darkest thing on screen.

**Row 8: the newer picture model on half of Fascinating Frontiers** (register
`picture-model-ff-2026-12-28`), by a hash of the episode number. The first
rehearsal was the most beautiful of the set and the least true: a fleet of
starships, a Space Shuttle over Mars for the word "orbiter". The show now asks
for real craft, telescope views and sunlit worlds, in both halves.

**Captions, again.** Read over a month of episodes, names the first pass still
missed (ChatGPT, GLP-1, Qwen3, Omni View, Multi-AZ) are put right too, and a
word is left alone where the script writes it both ways. A rehearsed SpaceX
Short then showed "For starlink group 313" on its fact card: names keep their
capital now, in captions and on cards, 19 of them an episode over 427 English
episodes of December, and on the dubs where the script never writes the word
without one.

**Then the first live videos, watched.** Two more faults of the captions, and
both had been there all year.

- *Ordinary words.* The name rule left "cord or" for corridor and "Keeve" for
  Kyiv when the machine heard a plain word. The script is what was spoken (the
  audio gate checks it), so where the two sound alike the script's words are
  shown now (`engine/same_sounds.py`: the consonants, voiced and voiceless
  alike, 0.8 the same). Over 120 random episodes of Dec 10-28: 35 caption lines
  an episode change, and of 70 read by hand every one was for the better. The
  machine also writes "and" for "in" about once an episode (91 times in 72 of
  them, its own mistake in all 45 read), so a lone "in", "an" or "and" follows
  the script too.
- *The Russian lesson.* Привет, Русский! speaks two languages and its captions
  were in neither: "Roo, bashka", "yana sure rubashko", and Russian letters for
  English words. Its whole script is laid over what was heard by sound, on all
  22 episodes there are, so a learner reads `рубашка` and `ru-BASH-ka` as they
  are said.
- A caption comes on with its own first word (a long passage used to share its
  time out evenly), and the transcript in the podcast feeds takes the same
  words: only Whisper's record, which the audio gate reads, stays as heard.
- *Writing in pictures.* One drawing in the lesson had three garments with
  gibberish labels, because the scene asked for "labeled garments". The scene
  writers are told that nothing in a picture is there to be read, and a scene
  that still asks for it (labels, handwriting, a price chart, a code page) is
  turned down and asked for again: 26 of 2,216 on past benches.
- *The next story.* About one hook Short in twenty outlasts its story by a few
  seconds, and those seconds were told over the first story's last picture:
  Planetterrian spoke of an ultrasound study over sleeping mice. The picture
  now changes in the pause between two stories (32 of the 37 in December that
  have one; 17 before) and shows the story being told.
- *The day's other stories first.* A hook Short leaves out the one line that
  lists the day's other stories, and it missed the line when it had no "then"
  or "after that": Fascinating Frontiers opened its Short by reading out
  Hubble, Artemis III and rings before its own rocket. The "Coming up" card had
  a better eye for that line since Dec 27, so both use one test now, and a list
  without such a word counts when the script goes on to tell two of its stories:
  362 of December's episodes are cut where 328 were, and none of the 466
  openings without a list. Five of 868 cuts had also run on into the story
  itself (Beginners lost the first two lines of its lead that morning); the cut
  is that one line now.
- *The show's own name.* The Russian Tesla Shorts opened on the caption "Это
  Тесла Short-Stime, выпуск 700-8". The line with a dub's show name and number
  was wrong on 87 of December's 203 tracks and is on about 5 now; addresses
  ("нерранетворк точка ком", "ФИС.org") and spelled letters ("l'O-N-U") read as
  written.
- *A dub's captions in the script's own words.* A dub is its script read aloud
  by a machine, and Whisper's small model is weak in both languages: about ten
  Russian and sixteen French words an episode were still not what the voice had
  said ("net charge par ciel" for "nettes charges partielles", "Universe 2D"
  for Universe Today, "20 d'un berg" for Vandenberg, «Гавни 182» for
  hafnium-182). Every short run the two do not share is the script's now, and a
  figure too: a third of the wrong Russian ones were the year of the news (2008
  for 2028). The script writes numbers out for the voice, so
  `engine/spoken_numbers.py` reads them back in both languages, cases,
  decimals and ordinals included. Read over all 208 dubs of December: about one
  such word an episode is left.
- *Two Russian Shorts under another story's title.* The check for names only
  the machine had heard refused «на Луне» and «в США» on its first day and put
  the episode's own headline on two Shorts about other stories. It knows a
  declined name and a country's letters now, and
  `retitle_youtube_videos.py --titles` corrected both the same morning.
- *A photograph over another story.* The second French Short of Fascinating
  Frontiers Ep297 showed a real Artemis I launch over a story about a planet.
  A photograph stands on a passage that names its subject, or on one that is
  still telling the Short's own story, by the share of its words the first
  report has (0.75 for its own story, 0.07 for the next ones, 42 episodes).
- *"The car".* From its second picture on, a Tesla Short's scenes spoke of "the
  same sedan", and the painter, who is given one picture's words and nothing
  else, drew a gold saloon of no make. Each scene names its machine in full,
  which the prompt says last, where it is heeded, and what a scene says is
  absent is cut ("no wires visible" paints wires).
- *Things on a desk.* A picture for every passage showed what the writer of
  scenes does when a story has no look of its own: of the last two episodes'
  scenes on each show, 54% of Models & Agents' were things lying on a desk, a
  table or a windowsill, 47% of MAG 7's, and 39% of MAG 7's were screens (the
  other shows 0-17%). The writer is now told to show the thing happening, and
  the two shows' directions give a story about software, a price or a rule one
  bold physical comparison and stay in that one world until the next story: a
  smaller model beating a bigger one is a light aircraft leading a heavy one.
  On the last of seven scene benches: Models & Agents 0%, MAG 7 5% on a table
  and 5% screens.
- *Empty streets.* Omni View's direction had asked for places and allowed
  people, and half of the 72 scenes on the first bench were empty, quiet,
  closed or shuttered. It asks for the life in a place now, people at work or
  going about their day at a distance or from behind, and an empty street only
  when that is the news: 36 of 178.
- *A factory behind every car.* The one style line that still named things
  ("real vehicles, factories, roads and charging", Tesla) put a smoking plant
  and a row of chargers on the horizon of all 41 pictures of Dec 28, a family's
  street and a mountain road included. A style line is a look now, on every
  show with a direction, and a guard keeps it one.
- *Machines the picture model has never seen.* One in seven of December's Tesla
  pictures names the Cybercab, and it came out as a grey, a black and a gold
  four-door saloon in one Short; a Powerwall was a black television and a
  Starlink terminal a round dish on a mast. `engine/picture_looks.py` holds what
  five machines look like, and a prompt that names one is sent with that
  sentence. "The Ship" and "Booster 24", drawn as a space shuttle and as a
  rocket with wings, are sent as the Starship upper stage and the Super Heavy
  booster, which it knows. The stored prompt stays the scene's own words, which
  the chapter matcher and the gallery search read.
- *What a dub's script writes for the voice.* Where the machine had written it
  the same way it stayed on screen: «Спейс-Экс» in 15 of December's 105 Russian
  dubs, and numbers in words («две целых девяносто три сотых»). A viewer reads
  SpaceX and 2,93 now, and "J.W.S.T.," as JWST. Old against new on all 212
  December dubs: 112 places changed, each read, none for the worse.
- *A cost nobody counted.* The long video's opening clip, $0.19 each and about
  $27 a month, was in the job's log and in no cost file since Dec 1. It is in
  the episode's cost and on the dashboard now.

**Found while watching the first videos post: a merge during the slate cost
every running job up to 8 minutes.** Jobs clone one commit. `git pull --rebase`
then asks for all that main's new tip reaches and this one commit does not, and
a pull request merged with a merge commit reaches the whole history through its
second parent: 586,137 objects, over 4 GB. On Dec 28, with seven pull requests
merged between 09:14 and 09:47 UTC, three episodes and two videos waited 331 to
498 s to be pushed and two refreshes of the shared pages over 420 s, against 4
to 16 s on Dec 27. An episode's early push is stopped at 300 s, which is where
Top World's stopped on Oct 18, a morning with two merges just before it.
`scripts/rebase_on_main.sh` fetches the tip alone (2.6 s against the merges of
Dec 28) and every push loop goes through it (guard
`tests/test_rebase_on_main_2026_12_28.py`).

**What it costs, measured on the first day.** Dec 28's pictures, clips and
scene writing came to $7.64, against $4.20 a day from Dec 1 to 27: about $100 a
month more, with two of the eight long videos in the control arm and two shows
still on the morning's old code. With everything on for every episode it is
about $135 a month, just over the $115-130 estimated:

| | a month |
| --- | --- |
| Long videos' pictures | $80 |
| Shorts' pictures, the dubs' among them | $27 |
| Clips throughout, on half of three shows' hook Shorts | $14 |
| The newer model, on half of Fascinating Frontiers | $11 |
| Scene writing | $3 |

The long videos are the difference: the plan was two pictures a story ($45-50),
and what was built is a picture for every cut, 21 to 36 a video and 29 on
average, where the story arm had 19. If the Jan 5 readout holds on the flagships
and not on the software and news shows (up to 36 pictures, medians under 20
views), 24 pictures there save about $20 a month. The photographs, the captions,
the dubs' long videos and row 7 cost nothing; row 6 saves a little. A day's
total is `image_api` and `motion_api` in the credit files, one file a run and
one a dub job.

Building them took 33 video rehearsals and 14 scene benches on Dec 28, about
$26 of xAI credit in no credit file. A push started a bench on any session
branch that merged main in; it now asks whether the branch itself changes the
picture step.

**Then the xAI bill.** Patrick, that evening, picked four savings
(`docs/xai_spending.md`). Two of them change these videos:

- *A Short that few people watch buys no pictures* (#2095, register
  `shorts-from-long-pictures-2026-12-28`). On ten shows the hook Short is shown
  in upright windows of the long video's picture of the same story, seven to
  ten looks at it and none twice (`engine/short_from_long.py`).
- *Six shows draw four pictures for a long video, not one for every cut*
  (#2093): AI Chips, MAG 7, Omni View, Planetterrian, First Principles and
  Unintended Consequences.

By itself the second sent those videos back to what this review started from:
seven pictures, three of them older ones that shared two words with a chapter
title, and 77 to 89% of the cuts a repeat. Those shows have 300 to 1,100
full-size wide pictures each, paid for, and the gallery keeps the sentence every
one was drawn from. So each cut now shows the picture whose own words are being
said over it (`engine/story_library.py`, register
`long-form-library-body-2026-12-29`), and what still repeats is framed another
way. No picture and no model call is bought. Eight days in a row replayed on
each show with their real narration, and a dozen of the videos looked at cut by
cut beside the words:

| | pictures a video (middle day) | cuts that repeat a look | shown most |
| --- | --- | --- | --- |
| Before, all six | 7 | 77-89% | up to 13 times |
| AI Chips | 19-34 (28) | 0-6% | 7 |
| MAG 7 | 10-28 (19) | 0-12% | 8 |
| Omni View | 22-40 (33) | 0-4% | 6 |
| Planetterrian | 7-18 (14) | 0-16% | 7 |
| First Principles, Unintended Consequences | 4-7 (4) | 16-48% | 8 |

The two narrative shows tell one story, and an older picture rarely belongs in
it, so they keep to their own four, whole, closer and from either side. What it
took to fit: words that say how a picture is lit or framed count for nothing; a
company or a place in the picture has to be named in the story; a wreck, a
fire, soldiers or a court need one there; and a picture with a sign or a placard
in it is left out, because the painter cannot spell. `scripts/build_spoken_words.py`
counts which words every show says (`data/spoken_words.json`), so a match rests
on particular ones. A picture rests for three episodes after it is shown.

The first whole video made this way (Omni View Ep279, on a session's own
machine) also showed that the closer and sideways crops would have been
committed every day. A render's folder now keeps only the two pictures the site
shows (`.gitignore`), whatever a later step leaves in it.

**The first whole day, looked at (Dec 29).** All 14 video jobs and six dub runs
finished. Pictures cost $3.57 and clips $2.75, $6.32 in all against $7.53 the
day before. Read from the published files, for nothing: the six shows' long
videos cut by cut beside their words, and nine shows' Shorts.

- *A library of one show is too small.* MAG 7 told a bill of Congress with a
  lorry while Omni View had drawn the Capitol the day before. Shows on the same
  subjects now share (`KIN` in `engine/story_library.py`); a lent picture is
  worth a little less than the show's own and has to be nearer.
- *A shared word is not a shared subject.* A river bank answered for the central
  bank. `engine/word_sense.py` reads what a word is about from the company it
  keeps in the network's own texts (13,369 words, 565 KB, rebuilt in half a
  minute by `scripts/build_word_sense.py`, no model call), and a picture that
  shares words and not meaning is refused.
- *The library brought back what the new look rules out.* Each show's direction
  (row 7 above) names what never belongs in its pictures, and 83% of the older
  ones that MAG 7 showed were just that: desks, monitors, papers, rows of dark
  servers. The library now reads the same sentence (`_never`), so a show gets
  back only what it would draw today. MAG 7 has fewer pictures for it, all of
  them wanted, and gains one with every day drawn in the new look.
- *A country is not a subject either.* A story on chips for China got a Turkish
  prison door, cars in a Korean port and crates of food being inspected: other
  shows' pictures that shared a country's name with it. A lent picture that fits
  by its place alone has to be of the place. Of rooms where a parliament or a
  court sits, which all look alike, a story shows one.

  The same five days, before and after:

  | | pictures a video before | older ones the show's direction rules out | pictures now |
  | --- | --- | --- | --- |
  | MAG 7 | 13-25 (18) | 83% | 8-14 (11) |
  | AI Chips | 23-32 (29) | 17% | 30-34 (32) |
  | Omni View | 29-35 (31) | 19% | 30-41 (34) |
  | Planetterrian | 8-17 (13) | 7% | 10-20 (15) |

- *Nine shows' Shorts stood on one picture for 35 seconds.* They now ask the
  same library, upright pictures first, for the beats between the first and the
  last look (`engine/short_library.py`, register
  `shorts-library-pictures-2026-12-30`). Five days replayed, older pictures
  among the seven looks: Omni View 3 to 5, AI Chips 2 to 5, Planetterrian 1 to
  5, MAG 7 and Beginners 0 to 4, none on the narrative shows and hardly any on
  Models & Agents, whose own rules leave little of its old look. The dubs show
  the same ones at the same places.
- *The upright windows cut people in half and showed blur.* What is out of focus
  counts for little now, the first window holds its subject whole, and where
  nothing else is in focus the others stay with it.
- *Half of the 53 figure cards on 45 days of Shorts told nothing*: a year, a
  serial number, a clock time, or the number the opening text had just shown.
  29 cards now, none while that text is up and none that repeats it.
- *NASA's Moon rocket was two Space Shuttles and an Ariane.* `picture_looks.py`
  says what it looks like, whole and in parts.
- *Nothing in Models & Agents' pictures said AI.* Its one comparison a story had
  become lorries, ports and gates. Robots now play each story at a job people
  know, in a real place that changes with the story. Two past episodes on the
  scene bench (about 4 cents in all): robots in 64 of 64 scenes.

`python scripts/shown_pictures.py mag7 --out sheets` draws what the newest
published video showed, each picture above the words said over it. It reads
committed files and the gallery's public previews, so a look costs nothing.
Guards `tests/test_network_picture_library_2026_12_30.py`,
`tests/test_fact_cards.py`, `tests/test_picture_looks_2026_12_28.py`.

**The poorest videos were then the flagships' (Dec 30).** Tesla, SpaceX,
Fascinating Frontiers and Models & Agents buy a picture for every cut on half of
their episodes, for the test. The other half had stayed on the plan of before:
on Dec 29 Tesla Ep710 told 36 cuts with 11 pictures and repeated a look on 69%
of them, Models & Agents Ep279 on 69% and SpaceX Ep207 on 53%. Those days now
use the library too, at no cost, and so would a day whose picture plan broke
before it bought anything. The last five days replayed:

| | pictures a video | cuts that repeat a look |
| --- | --- | --- |
| Tesla | 25-52 (37) | 0% |
| SpaceX | 20-33 (26) | 0% |
| Fascinating Frontiers | 28-37 (33) | 0% |
| Models & Agents | 6-8 (7) | 41-56%, framed another way |

- *Machines drawn before the image model was told what they look like stay out*
  (`drawn_as_it_looks`): a Cybercab that is a four-door saloon, a Powerwall that
  is a television, a Starship with wings. That is 17% of Tesla's older pictures
  and 8% of SpaceX's, and MAG 7 and AI Chips borrow from Tesla.
- *Models & Agents gets little back*, because its own words now ask for robots at
  work by day and rule out dark rooms and rows of servers, which is what it had
  drawn until then. Four robot scenes in four framings beat a dark circuit board.
- *The test asks a better question from here.* Its first one, a picture for every
  story against seven pictures shown whole, found no difference in 181 videos at
  a week old. Since Dec 30 it is new pictures, about 58 cents a video, against
  owned ones for nothing (`new-or-owned-pictures-2026-12-30`, Jan 21). If the
  audience cannot tell them apart, the four shows stop buying: $35 a month.

**The name on screen was often another story's.** The label on a long video
names the chapter, and a story with no chapter of its own plays under the name
of the story before it, in podcast apps and in YouTube's chapter list too. On
the last 14 episodes of every show (391) that was 16% of the words the stories
got: a third on AI Chips, half on Peptides and Longevity, a quarter on Tesla and
MAG 7. It is 4% now, most of that a lead under its own spoken opening line, and
3,285 chapters became 3,721. Some 150 of the new ones, and every one that went,
were read beside the words spoken there. What is left is a paragraph that runs
several one-line stories together: its chapter names one of them.

- *A headline over 80 characters titled nothing* (one story in five since Nov
  20). The limit is 120, whole or not at all; a longer label takes two rows.
  Cutting a long headline at its first clause was tried and dropped: it left
  stubs, and some meant something else.
- *A section's marker that is never spoken.* MAG 7's "Top News" was taken to
  cover the stories under it, so one told straight after a one-paragraph story
  got no chapter (218 words on Microsoft under Apple's name, Ep92).
- *A map that names a Falcon 9 or a GLP-1 drug was not seen as a map*, so a
  chapter could start on it (SpaceX Ep201).
- *Three one-sentence stories in a row* each gave way to the next and all three
  ran under the story before them (Tesla Ep702).

A one-sentence story in front of a longer one still has no chapter: YouTube
wants ten seconds. Guard `tests/test_every_story_has_a_chapter_2026_12_28.py`.

**Spotify wants thirty.** It reads chapters only from an episode's notes: at
least three, the first at 0:00, [30 seconds between one start and the next](https://support.spotify.com/us/creators/article/creating-and-managing-chapters/).
The notes followed YouTube's ten, so 338 of the 391 lists broke its rule, and
more chapters means more short ones. The notes are thinned to thirty now
(`engine.audio_chapters.space_out`), 386 of the 391 meet the rule, and the set
kept is the one that leaves the least speech under another story's name: 2%,
against 8% for dropping the short ones as they come. Nerra Daily writes its own
list, and on 23 of its last 40 days a field note of 18 to 28 seconds broke the
rule; it goes through the same step. YouTube's list, the MP3 and the chapters
file keep every chapter. Nobody has seen it in Spotify yet. Guard
`tests/test_spotify_chapters_2026_12_28.py`.

The video rehearsal prints a contact sheet of every file into its log and can
rehearse the dub channels (`dubs: ru,fr`), so a change to what a video looks
like can be looked at before it ships.

## The newest systems, as of Dec 28

- **Stills:** `grok-imagine-image` ($0.02) is in use; `grok-imagine-image-2.0`
  is $0.04 at 1K (to $0.08 at 2K), takes image input for edits ($0.01 an
  input image). Every request asks for one image (`"n": 1`).
- **Motion:** `grok-imagine-video-1.5-lite` at $0.02/$0.03/$0.14 a second for
  480p/720p/1080p, text or image in; `grok-imagine-video-1.5` at $0.08/$0.14/
  $0.25. The hook Shorts on the flagships, FF, Planetterrian, FPD and
  Beginners already use 1.5-lite; the long-form motion open does too.
- **Rendering:** ffmpeg 8 on `ubuntu-26.04` runners (4 vCPU). The remaining
  single-threaded stage is `zoompan`, which the 2x supersample needs as a
  measured judder guard; after this pass the render uses about 3.1 of 4
  cores.
- **API host:** xAI's documentation and API moved to `docs.grok.com` /
  `api.grok.com`; the code calls `api.x.ai`, which still answers. Worth one
  line in the model-currency check when it next changes.
- **Policy:** YouTube's "inauthentic content" rule for the Partner Program
  judges a channel's uploads as a pattern; mass-produced, templated videos
  are the risk it names, which is one more reason for items 1-3.

## Readouts this plan waits on

- Thumbnail v2 A/B: Dec 31.
- Hook-Short image-to-video: Dec 31.
- Story body A/B: Jan 5 (its videos end with Dec 29). New pictures or the ones
  a show owns, on the same four shows: Jan 21.
- Planetterrian dubs: Jan 8.
- Long-form motion open and the Shorts identity cut: Jan 12.
- EN long-form narrowing (MIT, Beginners): Jan 22.

## Sources

- NASA images and media usage guidelines:
  https://nasa.gov/nasa-brand-center/images-and-media
- ESA Open Access and Creative Commons:
  https://esa.int/About_Us/Digital_Agenda/Open_Access_and_Creative_Commons
- xAI model pages: https://docs.grok.com/developers/models/grok-imagine-image-2.0,
  https://docs.grok.com/developers/models/grok-imagine-video-1.5-lite
- Veo 3.1 Lite announcement (Mar 31 2026):
  https://blog.google/innovation-and-ai/technology/ai/veo-3-1-lite/
