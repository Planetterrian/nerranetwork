# Real photographs in the videos

Since Dec 28 2026 the videos of Fascinating Frontiers, SpaceX Daily and
Planetterrian show real photographs of the real spacecraft, rockets, telescopes
and worlds their stories name, taking turns with the drawn pictures. An image
model draws a named craft wrongly, and an agency has usually photographed it and
given the photograph away. (Review: `docs/reviews/video_pipeline_review_2026_12_28.md`,
finding 2; register `real-photos-2026-12-28`; guards
`tests/test_real_photos_2026_12_28.py`.)

## What a viewer sees

- A photograph appears only inside a story that names its subject.
- Two lines stand on it while it is on screen: what it shows, and whose it is.
  A Russian or French video shows whose it is.
- The video's description lists every photograph with its credit, and says that
  the other pictures are AI-generated.
- The first picture of a video and its thumbnail are never one of these.

At most two in a story, two in a Short and three of one subject in a video
(`PER_STORY`, `PER_SHORT`, `PER_SUBJECT` in `engine/real_photos.py`). Planetterrian
is about biology and medicine, so it will rarely show one.

## The library

`data/real_photos.json` holds the subjects (the names a story gives each thing)
and the photographs. **Nothing is searched for while an episode is made.** Every
photograph in the file was looked at first.

What may go in:

- Public domain, CC0 or CC BY (2.0 to 4.0). Never share-alike or non-commercial:
  the videos carry sponsors.
- Not a company's photograph in NASA's library, which only passes it on.
- Not an artist's concept, a chart, a render or a composite with text on it.
- Nobody who can be recognised, and no logo as the subject.
- The subject is inside both crops, or the shape that loses it is switched off.

A photograph's fields:

| Field | What it is |
|---|---|
| `id`, `page`, `url` | the agency's own name for it, its page, and the file |
| `subjects` | what it shows, the main thing first |
| `shows` | the caption, at most `engine.titles.PHOTO_LABEL_MAX` characters, only what is in the picture |
| `credit`, `licence` | as the agency asks for them |
| `focus`, `focus_upright` | the middle of what matters, 0 to 1 from the left and the top |
| `wide`, `upright` | `false` switches that crop off |
| `fit` | an upright photograph shown whole in a wide frame, over a soft dark copy of itself |
| `trim` | a border or a line of print cut off first: left, top, right, bottom |

## Adding photographs

1. Put what you want in `data/real_photo_wants.json` on a `claude/` branch: a key
   per subject, with searches for `nasa` and `commons`. A Commons search needs
   `haslicense:unrestricted` or `haslicense:attribution`.
2. The push starts **Actions → Find real photos**. The job log holds numbered
   contact sheets and one `CAND {...}` line per candidate. Turn the log back into
   pictures with `python scripts/rehearse_video.py --sheets-from job.log --out sheets/`.
3. Look at them. Add the good ones to `data/real_photos.json` and set the wants
   file back to `{}`.
4. That push prints every crop in the library, wide and upright, in four jobs.
   Look again: is the subject in the frame, is there text or a border at an edge,
   does the caption say only what is there?
5. Merge. On `main` the same workflow stores each new crop in the network's own
   bucket (`photos/`), and the renders read it there. The agency's file is only
   the fallback.

A crop that is too small (under 1,280 pixels wide, or 900 for a Short) is never
enlarged: the check says "failed", and that shape is switched off.

Commons asks tools to take one of its standard copies (3840, 1920, 1280 or 960
pixels wide) and refuses the originals, so those are the addresses the library
holds.

## Switching it off

`youtube.real_photos: false` in the show's YAML. Every failure (no file, a server
that does not answer) ends in the drawn picture, as before.
