# Russian-dubbed YouTube videos (@NerraRU) — June 2026

Publishes Russian-language videos of the English shows to the **@NerraRU**
channel, built from the Russian **audio** track the multilingual pipeline
already generates for every English show. No new audio, and the English
episode's own images; only a Short that tells another story than the hook gets
a few pictures of its own (Dec 28 2026).

## What it does

For a show with `youtube.ru_dub_enabled: true`, the decoupled multilingual
workflow, after generating the episode's `ru` audio track, also:

1. Pulls the episode's **already-generated Grok scene images** from the gallery
   manifest's public R2 URLs (`segment_card` = 16:9 long-form, `social` = 9:16
   Short) — **zero extra image-generation cost**. The manifest lists the
   newest image first; `gallery_entries_for_episode` puts them back in story
   order and keeps the newest set when an episode was rendered twice.
2. Renders a long-form video (RU audio + those scenes) and its Shorts. The
   long-form shows the English one's pictures at the same share of its own
   length, its closer framings and real photographs included
   (`engine/dub_long.py`; the English video job writes them down in
   `digests/<slug>/long_pictures.json`). Without that row it runs the episode's
   scenes on a timer. Switch `youtube.long_form_pictures_dubs`.
   `engine/dub_shorts.py` decides what a Short is shown with: the hook Short
   takes the English hook Short's pictures and clips in the same order, cut to
   the Russian words; every other Short gets four pictures of its own story
   (`engine/short_storyboard.py`, about $0.08, recorded in the episode's
   `credit_usage_*_multilingual.json` under `image_api`). Where the English
   Short buys no pictures (`youtube.shorts_own_pictures: false`, Planetterrian
   among the dubbed shows), the hook Short is shown in upright windows of the
   long video's first picture instead (`engine/short_from_long.py`), free.
3. Uploads both to **@NerraRU** (`channel: ru` token) with the Russian
   title/description from the translation record + the Russian AI-voice
   disclosure, and adds them to the show's @NerraRU playlist.
4. Records each upload in a **per-show** `digests/<slug>/youtube_videos.ru.json`
   index (per-show → no cross-show push contention; also feeds the analytics
   loop).

```
multilingual.yml (decoupled — off the episode critical path)
  generate_translations.py  → digests/<slug>/…​.ru.mp3 + summaries `ru` track
  publish_ru_dubs.py        → engine.ru_dub.publish_ru_dub
        gallery images (R2)  +  ru.mp3  →  long-form + Short  →  @NerraRU
```

### Why the decoupled workflow, not the episode pipeline

The English episode pipeline is timeout-bounded; adding RU TTS + a second
render there is exactly what caused the partial-publish landmine that pushed
multilingual into its own workflow. The RU dub lives in that same off-critical
workflow, so it can never delay or break an English publish.

### Why reuse gallery images instead of regenerating

Every Grok scene is already uploaded to the `nerra-gallery` R2 bucket with a
committed manifest keyed by `show_slug` + `episode_id`. Fetching those public
URLs costs nothing and keeps the RU video visually identical to the English
one. If the manifest hasn't been rebuilt for the newest episode yet, the dub
falls back to the cover-only slideshow and a later idempotent sweep picks up
the real scenes.

## Enabled shows (June 2026)

`tesla`, `spacex`, `fascinating_frontiers`, `modern_investing` —
long-form + 1 Short each. Every other show is `ru_dub_enabled: false`
(byte-for-byte no-op).

## Operator one-time setup

1. **@NerraRU OAuth token** — `YOUTUBE_REFRESH_TOKEN_RU` must be set (run
   `scripts/youtube_oauth_bootstrap.py` signed into the @NerraRU account; the
   token now includes `yt-analytics.readonly` too). Until it's set, the dub
   step logs `no_ru_credentials` and no-ops.
2. **Playlists** (optional but recommended, landmine #15) — create one playlist
   per show on @NerraRU in Studio, flag it as a podcast, and put its ID in the
   show YAML's `youtube.ru_podcast_playlist_id`. Uploads still publish without
   it (a warning is logged); they just aren't added to a playlist.

## Cost & cadence

- Incremental cost per episode ≈ the RU translation+TTS that **already runs**
  today (~$0.18) + a cheap slideshow render. Image cost is **$0** (reused).
- @NerraRU gains 4 long-form + 4 Shorts/day on top of the 2 native RU shows —
  well under the channel's 200k quota and the ~30/day authenticity soft-cap.

## Verifying

```bash
# Dry-run (resolves the RU track + title, renders/uploads nothing):
python scripts/publish_ru_dubs.py all --dry-run

# One episode for real (needs YOUTUBE_REFRESH_TOKEN_RU + ffmpeg):
python scripts/publish_ru_dubs.py tesla --episode <N>
```

Idempotent: an episode already in `youtube_videos.ru.json` is skipped unless
`--force`.

## Shorts parity with the EN channel (July 2026)

The RU Shorts now match the EN Shorts' polish. The RU dub audio is
transcribed with faster-whisper (`language="ru"`, word timestamps), then:

- **Russian burned-in captions** — per-word ASS captions via
  `transcript_to_ass_window` (the caption font, DejaVu Sans, covers Cyrillic).
- **Smart engaging-beat start** — `pick_engaging_window` on the RU transcript
  picks where the Short begins (falls back to the configured offset when no
  beat scores above threshold; the scorer's cue phrases are English, so RU
  falls back more often — the captions are the bigger win).
- **End-card CTA** — a Russian "СМОТРЕТЬ ВЫПУСК / Подпишись ↗" card on the last
  3 s, same as the EN "WATCH FULL EPISODE" card.

Every piece is best-effort — the Short still ships if transcription or a caption
step fails. The multilingual workflow caches the Whisper model
(`whisper-faster-base-v1`, same key as `run-show.yml`) so the download is
one-time. The EN Shorts already carried crossfades (PR #733), per-word
captions, smart-start, end cards, and entity hashtags — this brings RU up to
that bar.

## Deliberately left for later

- **Russian chapters** on the RU long-form — the English chapter markers don't
  match the Russian script; a Russian-aware chapter pass (reusing the same RU
  Whisper transcript) is the next follow-up.

Drift guards: `tests/test_ru_dub.py`.
