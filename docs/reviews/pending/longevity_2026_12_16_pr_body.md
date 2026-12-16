Ep13 under-length and empty mechanism are digest-substrate misses; the 8/10 “one thing worth knowing is that” opener is a live boilerplate tic; HIV disease-title leakage still hits ep7 digests while chapters and hallmark-one rules hold.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1282**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| ep N podcast _tts.txt word count (post-digest-floor fix) | partial | ep6–12 all ≥1567 words; ep5=1188 and ep13=1096 still below 1200 |
| fetch-filter leakage rows for exclude disease-title patterns | miss | ep7 digest still matches HIV exclude pattern (2 snapshot leakage rows) |
| first chapter startTime Introduction (s) | hit | ep4–13 Introduction startTime 0–8.3s; all ≤25 after ep1 |
| hallmark names listed as a framework recital in digest or script | hit | no full hallmark laundry list in ep4–13 transcripts; one-or-none naming |
| news items not about aging per episode | partial | cold opens in-scope; ep7 HIV covariate lines still leak via clock review text |
| episodes (first 4) presenting an animal or cell result as a human result | hit | ep4–13 transcripts mark mouse/cell/observational vs human trial levels |
| week stories that re-tell a Planetterrian headline from the same week without a new fact | hit | no bare same-week Planetterrian retell tic in sampled transcripts |
| spotlight claims stripped by the claims gate | partial | still no per-episode strip counter in snapshot/metrics — rate not measurable |
| news items not about aging (disease trials not studied as aging) | partial | post-SCOPE episodes lead in-scope; filter leakage persists on ep7 |
| first chapter startTime (s) | hit | Introduction ≤25s on every post-fix episode in the chapter files |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/longevity.yaml`** (config) — Ep13=1096 and ep5=1188 spoken words are digest-ceiling misses (empty/thin mechanism week), not missing podcast retries. Raise digest floor only; podcast_expand stays false (do_not_retry).

**`shows/prompts/longevity_podcast.txt`** (prompt) — Snapshot 8/10 episodes share the exact opener stem; de-seed by shape + verbatim ban, no replacement specimen sentence (CLAUDE.md). frame_memory already on. A/B-listen.

**`shows/prompts/longevity_podcast.txt`** (prompt) — 7/10 still open mechanism on the banned stock stem; ep13 padded an empty spotlight. Shape ban + empty-mechanism honesty; no specimen opener. A/B-listen.

**`shows/prompts/longevity_digest.txt`** (prompt) — ep7 digest still leaked HIV lines matched by exclude_title_patterns inside methylation-clock review text; tighten SCOPE shape so covariate-only disease names drop. A/B-listen (digest→script).

**`shows/prompts/longevity_digest.txt`** (prompt) — Ep13 mechanism had no on-subject measures and the script collapsed to absence sentences while total words fell under 1200. Digest should refuse hollow shells so expand/skip and podcast honesty can work. A/B-listen.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- Operator decision: prune or keep Ep1 (off-scope lead + hallmark recital + chapter gap) without breaking GUIDs
- TTS brand garble restore for Longevity/Nerra without phonetic prompt hacks (landmine #17)
- YouTube enable only after medical-content policy review
- Dedicated music bed (still assets/music/oilers-pride.mp3)
- Per-episode claims-gate strip counter so launch strip prediction can score
- Re-grade RSS list via check_feeds.py longevity on a runner; prune dead X handles from live fetch logs
- Network-wide absence_sentence_filter default (precision not proven on all shows)
- Podcast-side length levers (min_podcast_words pressure / podcast_expand_below_target) — do_not_retry
- Phonetic respellings or speech-tag injection — do_not_retry

<sub>tokens: 48966 in / 5051 out</sub>