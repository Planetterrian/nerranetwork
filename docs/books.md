# Books — anthology ebooks & audiobooks from the narrative shows

**Shipped:** 2026-08-18 (product B6 in
[`docs/product_opportunities_2026_08.md`](product_opportunities_2026_08.md));
series machinery + Grok art + auto-planner same day (operator-directed).
**Author on every volume: Patrick Novak.**
**Live series (WO-12, Sept 2026):** *Unintended Consequences*, **Volume 1**
(73 chapters from episodes 1–80; volume id `unintended_consequences_collected`)
and *First Principles*, **Volume 1** (58 chapters from episodes 1–60;
`first_principles_collected`). Both were first built as "The Collected
Edition" (volume_number 0); the operator's decision is that they are
Volume 1 of an ongoing series and the planner cuts Volume 2 next (UC from
episode 81, FP from 61). The earlier 20-chapter books (`*_vol1`–`_vol4`,
`_vol1`–`_vol3`) are strict subsets of Volume 1 and are **retired**
(`retired: true`): never listed on any store, hidden from `/books.html`
and the cross-promotion page, ignored by the planner, kept with their R2
objects for provenance. **Naming debt, accepted and documented:** the
Volume 1 configs keep their historical `_collected` volume ids because
`_vol1` is taken by the retired 20-chapter book and the R2 keyspace
`books/<id>/` holds the narration cache and the private masters — renaming
would orphan both. KDP listing for UC (title A1H5JJRA162UHN): title
"Unintended Consequences", subtitle "Seventy-three true stories of good
intentions gone spectacularly wrong: Volume 1", series book 1 — the cover
renders the series title, the subtitle and a VOLUME 1 badge to match.
Every chapter of both Volume 1s carries a verified claim ledger
(`digests/<show>/*_claims.json`; the Sources page lists 293 distinct
sources for UC and 301 for FP as of Sept 2026 — `TestFPLedgerCoverage`
holds the FP floor at 200).

## What the pipeline does

```
books/series/<show>.yaml       SERIES config — author, series title,
        │                      subtitle template, brand colors, Grok art
        │                      style guides, volume_chapters (10-80,
        │                      default 60 — a PRODUCT decision, set once)
        │  plan_next_volumes() cuts the next volume_chapters-episode
        │  volume config automatically as the show publishes
        │  (append-only; published volumes never change; retired
        │  volumes' episodes and numbers are ignored; never volume 0,
        │  never an episode that is already in a live volume)
        ▼
books/volumes/<id>.yaml        thin volume config (episodes + buy links);
        │                      everything else inherits from the series
        │
scripts/build_book.py --volume <id>            (or Actions: "Build Book";
        │                                       monthly cron = planner mode)
        ├─ engine/book_art.py        Grok Imagine (quality tier, pinned):
        │                            one 16:9 editorial illustration PER
        │                            CHAPTER + fresh portrait cover art
        │                            per volume; every image also lands in
        │                            the show's public gallery
        │                            (intended_use book_chapter/book_cover
        │                            — invisible to the video scene
        │                            selector)
        ├─ engine/book_compiler.py   digests → chapters (DETERMINISTIC — no
        │                            LLM) → EPUB 3 with embedded chapter
        │                            art + per-chapter funnel-tagged
        │                            "hear this episode" links + series-
        │                            branded cover (fixed typography
        │                            composited over the fresh art) +
        │                            free-sample EPUB
        ├─ engine/audiobook.py       chapters → Grok TTS (network voice) →
        │                            per-chapter MP3s → chaptered M4B
        ├─ R2 upload                 books/<id>/ keyspace on the audio bucket
        └─ books/catalog.json        committed metadata; /books.html renders
                                     it (generate_html.py --books; also in
                                     --all and the nightly regen)
```

Cost per 20-chapter volume: **$0 ebook text** (pure transform of
committed digests) + **~$0.84 art** (21 images × $0.04 on
`grok-imagine-image-2.0` since Nov 30 2026; `-quality` was retired Nov 2), gated by `--max-image-cost-usd`, default
$5) + **~$2 audiobook** (Grok TTS, gated by `--max-tts-cost-usd`,
default $10). Chapter images are re-encoded to ~1000px JPEGs so a
volume's EPUB stays ~2 MB (Amazon charges per-MB delivery on the 70%
royalty plan).

Rules that bind:

- **No reviewer note ever reaches prose.** `build_epub` runs
  `validate_chapter_prose` (WO-13, Sept 2026) and refuses the volume
  when a chapter body carries a fact-checker parenthetical — "(No
  public source found …; keep it general.)" and the like
  (`engine.claims.find_reviewer_notes`). Five shipped in the first
  Volume 1 builds and were hand-cut from the store files; the fix is
  always the source digest, never the EPUB. The same finder fails the
  episode gate in run_show.
- **Both tables of contents render from one list.** `_nav_entries`
  feeds the EPUB 3 nav and the legacy `toc.ncx` (Draft2Digital warns
  without an NCX); `<spine toc="ncx">`. Validate with epubcheck
  (`pip install epubcheck`, bundles the jar) — both Volume 1s report
  0 errors / 0 warnings.

- **Chapter titles are CURATED, never derived.** Each volume YAML
  carries a `chapter_titles:` map (episode number → 2-5-word title,
  e.g. `1: "The Cobra Bounty"`). The original design clipped the
  episode hook — a full podcast sentence — and every store TOC entry
  read "Delhi's British government paid for dead cobras to…" (the
  2026-08-22 launch blocker). A missing title prints as bare
  "Chapter N" with a loud build warning; the planner scaffolds empty
  placeholders in every new volume, and
  `tests/test_book_compiler.py::TestChapterTitles` requires full
  coverage on committed volumes. Titles still clip through
  `engine.titles.BOOK_CHAPTER_TITLE_MAX` (titles rule).
- **The spoken form is decoupled from the printed title.** Narration
  says only "Chapter N."; the curated title appears in the heading,
  TOC, and M4B chapter markers (metadata). Editing a title therefore
  re-muxes, never re-narrates — title polish is free after the fact.
- ALL reader-facing links are funnel-tagged through `engine.funnel`
  (`kind="book"`, campaign `nn-<show>-en-book-ep<volume>` — every
  chapter ends on a link to its source episode's page, the strongest
  podcast-conversion surface in the book).
- Art style guides in the series configs BAN text inside generated
  images (typography is composited separately so series branding stays
  identical across volumes while every cover's art is new).

## Building volumes

- **One volume:** Actions → **Build Book** → volume id
  (e.g. `first_principles_volume2`). Series volumes from Volume 2 on are
  `<series>_volume<N>` wherever the retired 20-chapter books already hold
  `<series>_vol<N>` (both series, vol2–vol4) — a volume id is the R2
  keyspace, catalog key and EPUB identity, so a retired id is never
  reused (`engine.book_compiler._free_volume_id`, Oct 4 2026).
- **Planner dry run:** `python scripts/build_book.py --plan-series
  unintended_consequences --plan-series first_principles --plan-preview`
  prints, per series, the next volume number, the first uncollected
  episode, the pending count and whether a full volume is ready — with
  no side effects. (Sept 2026: UC → Volume 2 from ep 81, FP → Volume 2
  from ep 61, both waiting on 60 chapters.)
- **Planner mode:** leave the volume input empty (or let the monthly
  cron run) — plans the next volume for every series with ≥
  `volume_chapters` uncollected episodes AND builds every committed volume
  whose catalog entry has no artifacts (the 2026-08-22 fix: planner
  mode originally built only volumes created in that same run, so the
  first live dispatch went green having built nothing). A volume that
  was already built is NOT rebuilt by planner mode — to rebuild one
  (new titles), dispatch it by name. **A plain re-run does NOT
  re-roll the cover:** `cover_art_prompt()` is deterministic and
  Grok Imagine returns the byte-identical image for the same prompt
  (verified — UC Vol 1's cover matched md5 across two cold-cache CI
  runs), so a re-run reproduces the same cover and re-bills for it.
  To actually re-roll, set/bump `cover_variant:` in the volume YAML
  (`--cover-variant` for local iteration — the shipped value must be
  committed so the cover stays reproducible), then dispatch. Note:
  any edit to the series `cover_art_style` (e.g. the Aug 2026
  anti-signage clause) changes EVERY volume's cover prompt, so the
  next rebuild regenerates all covers — the operator cover review
  before store submission is the gate.
- **Locally without credentials** the EPUB + branded cover still build
  (text-only, flat-color cover):
  `python scripts/build_book.py --volume <id> --skip-audio --skip-images --no-upload`.
  A build that uploads nothing never touches `books/catalog.json` —
  the catalog records what SHIPPED.

Artifacts land in `outputs/books/<id>/` (gitignored) and on R2 under
`books/<id>/`. Narrated tracks + text-hash sidecars persist to R2 at
`books/<id>/audio/track_NNN.mp3` — this is what makes CI re-runs
genuinely resumable (an ephemeral runner restores the cache and only
re-bills tracks whose narration text changed), and it doubles as the
per-chapter MP3 delivery audiobook stores ingest. The workflow commits
`books/catalog.json`, any new volume YAMLs the planner wrote, and
`books.html`, then verifies every claimed artifact answers 200 on R2
(`scripts/verify_book_catalog.py` — the original verify step passed on
a zero-output run).

**Listen and look before you ship.** The audiobook is new spoken audio
and the cover/chapter art is fresh generation — spot-listen two
chapters and eyeball the cover + a few illustrations of every volume
before submitting to stores (the landmine-#17 habit applies to paid
product more, not less). A weak cover: delete
`outputs/books/<id>/art/cover_art.png` and rebuild for a fresh roll, or
drop in your own art at that path.

## Adding a new series

Copy a file in `books/series/`, set the show, author, subtitle
template, brand colors (match the show page's brand color), and the two
art style guides. The planner picks it up on the next run. Series files
are the branding contract — editing one rebrands every FUTURE build of
that series.

## Store submission checklist (operator work, per volume)

The build gives you: `uc_vol1.epub` (store-ready EPUB 3),
`uc_vol1.m4b` (chaptered audiobook), `cover.png` (1600×2560), per-chapter
MP3s in `outputs/books/<id>/audio/` (aggregator ingest format), and the
free sample EPUB.

**EPUB payload budget (Sept 2026).** The EPUB embeds a *display-size*
copy of every image — chapter art at 720 px wide under a ~45 KB
per-image budget, the cover as a 1200×1920 JPEG — and deflates its
documents; the full-resolution art lives on R2 and in the gallery for
the audiobook and site. A fully illustrated 73-chapter collected
edition packs under 4 MB, and `build_epub` refuses to write anything
over 5 MB (`engine.book_compiler.EPUB_MAX_BYTES`, measured size in the
error). Why it is a hard rule: KDP charges **$0.15/MB delivery per
sale** on the 70% royalty plan — the first collected-edition build
shipped at 15.4 MB (96% images, a 4.8 MB PNG cover), which is $2.25 per
copy, $1.26 of royalty on a $7.99 book — and KDP's browser upload
rejects files over 10 MB, so an oversized EPUB cannot be submitted by
automation at all. Tune `engine.book_art`'s `EPUB_*` constants, never
the cap.

**Store links live in the volume YAML — nowhere else (WO-15).** As
each listing goes live, paste its URL into `books/volumes/<id>.yaml` →
`buy_links`. `/books.html` reads `buy_links` from the YAML at render
time (`generate_html.books_page_volumes`, the YAML winning per key over
`books/catalog.json`), so the nightly regen / `generate_html.py --books`
shows the button without a Build Book run; the catalog copy is only
refreshed when a build rewrites the entry — never hand-edit it for
links (PR #1185 changed nothing on the live page because the page read
the catalog; PR #1187 hand-edited the catalog; both are the reason this
rule exists). Keys: `direct` (Payhip ebook — "Buy direct"),
`audiobook_direct` (Payhip audiobook — "Buy the audiobook"; leave empty
until the product exists, the button and the combined direct-sales copy
appear the moment it is set), `books2read` (the Books2Read universal
link Draft2Digital issues — one "Apple, Kobo, B&N and more" button; UC
`https://books2read.com/u/mBDDaR`, FP `https://books2read.com/u/bWVVnq`),
`amazon`, `apple_books`, `google_play`, `kobo`, `spotify`.

## Audiobook delivery export (WO-15, Sept 2026)

The paid audio masters live only in the private `nerra-books` bucket,
and the browser tooling that fills in store forms cannot upload files
over 10 MB — so the store uploads happen from the operator's Mac, and
**Actions → Export audiobook** (`.github/workflows/export-audiobook.yml`,
`scripts/export_audiobook.py --volume <id>`, manual dispatch only, one
volume per run, the `build-book` concurrency group so it never races a
build) is how the files get there:

1. pulls `books/<id>/audio/track_*.mp3` from the private bucket
   (opening credits = `track_000`, one file per chapter, closing
   credits = the last track — separate files, never baked into
   chapter 1; narration text is never touched, a text change re-bills
   TTS for that track);
2. adds what Voices by INaudio wants beside them: `retail_sample.mp3`
   (the first ~3.5 minutes of chapter 1, after the credits, 1-second
   fade-out; INaudio accepts 1–5 min), `cover.jpg` (3000×3000 square)
   plus `cover_portrait.jpg` (the 1600×2560 store cover), `manifest.csv`
   (track number, chapter title, duration, sha256) and a README;
3. zips it all in order to
   `books/<id>/export/<id>_audiobook_tracks.zip` on the **private**
   bucket;
4. attaches the zip and the M4B to the run as **artifacts**
   (`actions/upload-artifact`, 3-day retention, no re-compression —
   downloadable only with read access to the repo, the same audience
   as the run page) and writes a size + sha256 table with the artifact
   names to the run's **step summary**. Nothing else ever carries the
   files: never a URL in the summary or the log, never a committed
   file, never the public bucket (`test_workflow_publishes_artifacts_not_links`,
   `test_export_never_touches_the_public_bucket`, and the catalog guard
   `test_paid_masters_are_never_published_at_a_public_url` stays green).
   Download the two artifacts from the run page into `~/Downloads`,
   unzip GitHub's artifact wrapper, verify each sha256 against the
   summary, upload to the store. The durable copies stay on the private
   bucket (`books/<id>/export/…zip`, `books/<id>/<id>.m4b`).

**Why artifacts and not links (WO-15b, 12 Sep 2026).** The first
version minted 7-day presigned R2 links into the step summary. GitHub
masks every occurrence of a secret's value in the job summary as well
as in the log, and `R2_ENDPOINT_URL` (`https://<account>.r2.cloudflarestorage.com`)
is a secret — so each link lost its scheme and host and rendered as a
dead relative link on the run page (the signature survived, which is
why a test that only looked for the signature passed). Presigning now
exists only as `scripts/export_audiobook.py --volume <id> --print-url`,
a **local** mode that prints the links to the terminal and refuses to
run under `GITHUB_ACTIONS`.

The `audio/` files were meant to be INaudio's codec spec (192 kbps CBR
44.1 kHz — `engine.audiobook.MP3_ARGS` since 2026-08-23), but the
narration cache reuses a track whenever its text hash matches, so both
Volume 1 builds still carry the earlier 48 kHz / ~128 kbps encode and
the export logs a warning saying so (12 Sep 2026 runs). Whether to
conform them at export time (a transcode; no TTS spend) is an open
operator decision. Digital narration is declared on every store form;
the credits carry no spoken disclosure line (WO-8) and the export
changes nothing in them.

## Payhip store (live 12 Sep 2026)

Store: <https://payhip.com/nerranetwork>. Products: `TKVCl`
(Unintended Consequences, Volume 1 — EPUB) and `4Vpby` (First
Principles, Volume 1 — EPUB); the audiobook products are added once the
export bundle above has been uploaded, and their URLs go into
`audiobook_direct`. Stripe connected 12 Sep 2026; card statement
descriptor **PAYHIP\*NERRA BOOKS**. Payhip is merchant-of-record and
holds its own copy of every file — the network never serves the paid
product.

**AI disclosure is mandatory and non-optional at every store below** —
both the AI-assisted text production and the digital-voice narration.
The book's copyright page and the audiobook's opening/closing credits
already carry it; the store forms ask separately. Policies move — verify
each at submission time.

1. **Amazon KDP** (ebook + paperback) — kdp.amazon.com, free.
   - KDP requires declaring AI-generated content at upload. Declare it.
   - Ebook: upload EPUB + cover; price $2.99–9.99 keeps the 70% royalty
     band; enroll the series so Vol 2 links automatically.
   - Paperback: KDP will want an interior PDF — a future `--paperback`
     flag can render one; not built yet.
   - Audiobook: Audible/ACX **does not accept third-party AI narration**
     (their "virtual voice" program is Amazon's own tool only). Do not
     submit the M4B there; sell audio through the channels below.
2. **Apple Books** — via Draft2Digital (easiest, no Mac needed) or
   directly with an Apple Books Connect account. D2D takes ~10% of net
   and also lands Kobo, Barnes & Noble, and library channels (OverDrive)
   from one upload. Apple accepts digitally narrated audiobooks through
   approved aggregators with narration labelled as digital.
3. **Google Play Books** — play.google.com/books/publish, free, accepts
   EPUB directly and accepts uploaded audiobooks (including digital
   narration, labelled). Also offers its own auto-narration — ignore it,
   ours is the network voice.
4. **Kobo Writing Life** — direct or via D2D; Kobo also takes audiobooks
   via Kobo/Findaway paths.
5. **Spotify (Findaway Voices)** — the audiobook aggregator route with
   explicit digital-narration acceptance (disclosure required). Ingests
   per-chapter MP3s — the `audio/` directory is already in their format
   (192k CBR 44.1kHz mono).
6. **Direct on nerranetwork.com** — /books.html lists volumes with buy
   buttons + the free sample EPUB (email-capture lead magnet). Direct
   *sales* go through Payhip as merchant-of-record (see "Direct sales"
   below): Payhip holds its own copy of the EPUB/M4B and delivers it to
   the buyer, so the network never serves the paid files itself.

## Where the artifacts live (two buckets, on purpose)

| Artifact | Bucket | Reachable by |
|---|---|---|
| `cover.png`, `<id>_sample.epub` | `podcast-audio` (public, audio.nerranetwork.com) | anyone — these are the marketing assets |
| `<id>.epub`, `<id>.m4b`, `audio/track_*.mp3` | `nerra-books` (private, no public hostname) | credentialed clients only |

The catalog records public assets as https URLs and paid masters as
`r2://nerra-books/<key>` references — a location, not a promise that
anyone can fetch it. `scripts/verify_book_catalog.py` checks the first
kind with an HTTP HEAD and the second with `head_object`, and fails the
build if a paid master ever carries an https URL again.

**Why the split exists.** Until 2026-08-26 everything went to the public
bucket and every URL was committed to `books/catalog.json` in this
*public* repo: 596 objects, 3.1 GB — nine volumes of finished EPUBs,
audiobooks and per-chapter masters, free to anyone who opened the JSON,
months before the first one went on sale. The lost sales were the
smaller half of the problem: Amazon price-matches against a cheaper copy
found anywhere else and then pays 70% of the *matched* price, so a
single public master can zero out KDP royalties across the whole
catalogue. Drift guards:
`tests/test_book_compiler.py::TestBuildPipelineIntegrity::test_paid_masters_are_never_published_at_a_public_url`
and its sibling that reads `build_book.py` itself.

Pricing guidance (from the product doc's market research): $4.99–6.99
ebook, $9.99–14.99 audiobook. The audiobook's unit economics are absurd
in a good way (~$4 to produce), so price for perceived value, not cost.

## Drift guards

`tests/test_book_compiler.py` — digest→chapter parsing on both digest
eras (real Ep005 + Ep093 fixtures), titles-rule compliance, EPUB 3
structural validity (mimetype-first, XML well-formedness, nav/spine
coverage), narration text cleanliness (no markdown, no speech tags),
AI-disclosure presence in both credits, M4B chapter-offset math and
ffmpeg command shape, funnel round-trip for `kind="book"`, catalog
upsert idempotence, volume-config episode existence, and the workflow's
wiring.

## Direct sales (WO-9; live since 12 Sep 2026 — see "Payhip store")

Paste a live Payhip product URL into a volume YAML's `buy_links.direct`
and the Books page renders a "Buy direct" button plus the
formats/sideloading/refunds section (and loads payhip.js). No URL =
nothing renders. Until a volume carries `audiobook_direct` the section's
copy says the direct purchase is the EPUB only; with it set, the
combined EPUB-or-audiobook copy renders (WO-15). Net on a $4.99 ebook: ~$4.26
direct vs ~$3.49 retail; on a $9.99 audiobook ~$8.82 vs $5.00 (Spotify)
— audiobooks are where direct selling roughly doubles the economics.

**Non-negotiable operating rules:**

1. **Never price direct below the retail list price.** Amazon's terms
   allow price-matching at 70% of the *matched* price — a $2.99 direct
   sale can cost ~$1.33 on every Amazon sale until reversed.
   Differentiate on bundles and formats, never price.
2. **Plain KDP only. Never KDP Select** — Select forbids distributing
   "anywhere else, including on your website."

**Before going live (Patrick, not Claude Code):** get written
confirmation from Payhip of which jurisdictions they act as
merchant-of-record for (their marketing page and help centre
contradict each other); book an hour with a Canadian accountant on the
CAD $30,000 *worldwide* small-supplier threshold (zero-rated exports
count) and whether retailer royalties count toward it. EU digital VAT
has no registration threshold for non-EU sellers; UK zero-rates ebooks
but standard-rates audiobooks at 20%. A merchant-of-record platform
absorbs registration/filing/remittance/liability; raw Stripe does not.
