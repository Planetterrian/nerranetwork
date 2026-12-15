# The social pack (Dec 15 2026)

The network posts on X and nowhere else. Its web traffic is a few engaged
sessions a week and its email list single digits, while Bluesky, Threads,
Mastodon and LinkedIn are free, take links, and are read by the people the
shows are for. The social pack drafts the day's posts for those four
platforms from what the shows already published, every morning, with no
model call.

## What it makes

`scripts/build_social_pack.py` (run by `.github/workflows/social-pack.yml`
at 12:50 UTC, after Nerra Daily and the morning slate) reads
`api/personal_front.json` and `api/funnel.json` and writes:

| File | What |
|---|---|
| `api/social_pack.json` | Up to eight stories, one per show: Nerra Daily, SpaceX and Tesla first when they published, then the rest by audience (podcast downloads plus a tenth of EN YouTube views). Each has an Eastern posting time (7:30 AM to 6:00 PM, every 90 minutes) and one post per platform with its link, picture and alt text. |
| `api/social_pack.csv` | The same posts, one per row (`date, time_et, platform, show, episode, text, link, image_url`), for a scheduler's bulk upload. |

| `api/social/<platform>.xml` | One RSS feed per platform (`bluesky`, `threads`, `mastodon`, `linkedin`) holding the last three days of posts: the title is the show and the hook, the link is that platform's tagged episode link, the description is the full drafted post, the picture is the enclosure. Served at `https://nerranetwork.com/api/social/<platform>.xml`. |

Each post is the show's name, the episode's hook, and on LinkedIn the deck,
up to three more headlines, the source outlets and one line on how the shows
are made (`engine.brand.SOCIAL_AI_NOTE`). Hashtags come from the hook's named
entities and the show's curated topics.

## Asks and house ads

At most one ask a post, chosen by the episode number so a feed never reads
as a billboard:

* every third episode, and every Nerra Daily post: the free Nerra Daily email
  (`engine.brand.NERRA_DAILY_SIGNUP_LINE`, link from
  `engine.funnel.nerra_daily_signup_link`);
* the next: a sister brand, when the show's pairing in
  `shows/contracts/sister_brands.yaml` lists the `social` surface
  (convention v1, `utm_medium=social`, the show slug as `utm_content`);
* the third: none.

When no story on the slate lands on a sister-brand turn, the last slot goes
to the biggest show with a live `social` pairing and carries its ad, so the
studio's other products get one placement a day. Today that is Novelky on
First Principles and Unintended Consequences, Super Pools on Prediction
Markets, MAG 7 and (to the Super Bowl) SpaceX Daily and Tesla Shorts Time,
and Lil Words on Models & Agents for Beginners.

A hook is never cut below 110 characters to make room: hashtags go first,
then the full tagged ask (Threads and the others then show the short
address, e.g. `nerranetwork.com/nerra-daily`), then the ask itself.

## Attribution

Every episode link is `engine.funnel.episode_link(..., kind="post",
source=<platform>, medium="social")`, so GA4 reads it as
`nn-<show>-en-post-epNNN` from `bluesky`, `threads`, `mastodon` or `linkedin`.
The gallery Worker's capture allow-list carries `src-bluesky`,
`src-threads` and `src-mastodon`, so a signup from a post keeps its source.
Bluesky shows short addresses in the text and carries the tagged URL in a
link facet and the link card.

## Posting

Drafting is always on. Posting is per platform and ships OFF.

**Bluesky** (`scripts/post_bluesky.py`, the hourly `post` job):

1. Create the account (suggested handle: `nerranetwork.com`, verified by a
   DNS TXT record) and an app password (Settings, Privacy and security, App
   passwords).
2. Add the Actions secrets `BLUESKY_HANDLE` and `BLUESKY_APP_PASSWORD`.
3. Set the repository variable `SOCIAL_BLUESKY` to `on` (until then the job
   is skipped and costs no minutes).
4. Read a few days of `api/social_pack.json`, then set `bluesky.post: true`
   in `shows/contracts/social.yaml` in a reviewed change.

The poster posts the newest due slot, one a run, never a slot more than
three hours late and never twice (`api/social_posted.json`). A dry run
(`python scripts/post_bluesky.py --all`) prints the day's drafts.

**Threads, Mastodon, LinkedIn**: drafts only, and three ways to use them.
The one that needs no daily step: give a scheduler that posts from a feed
(Buffer, dlvr.it, IFTTT, Zapier, Make and most others) the platform's feed
address, `https://nerranetwork.com/api/social/linkedin.xml` and so on. It
then publishes each new item as "title, link" with the picture, the link
already tagged for that platform, and nothing in this repo needs a secret or
an approved app. Set the tool to at most one item per check so the day's
eight stories spread out rather than arriving together (the feed is written
once each morning; each item's date is its intended Eastern slot). Or upload
`api/social_pack.csv` to a scheduler's bulk import, or paste. Threads and LinkedIn posting APIs need an approved
app; Mastodon needs only an access token and is the natural second poster.

## Readout

Register `social-pack-2026-12-15` in `docs/experiments.yaml`: the clock starts
when the first platform is switched on.
