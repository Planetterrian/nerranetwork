Post–Dec 16 fixes, ep14 cleared length and stock mechanism openers but Worth Knowing shifted to the successor framing “It is worth knowing that,” script fact-free stays high enough to keep earning Repetitive flags, and empty-spotlight weeks remain the real under-length risk.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1600**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| podcast _tts.txt word count ≥1200 | partial | min_digest_words already 1600; ep14=1665 hit; ep13=1096 empty-mechanism miss; only one clear post-raise ep |
| Worth Knowing sentences opening with exact stem 'one thing worth knowing is that' | partial | ep13 still uses exact stem; ep14 drops it for successor 'It is worth knowing that'; 10-ep window still 8/10 pre-ban heavy |
| mechanism segment first sentence opening with stock 'this week's mechanism is' | partial | ep14 opens on Metformin name+fact; snapshot still 7/10 on older hinge/open forms |
| fetch-filter leakage rows for disease exclude_title_patterns | partial | 0 new leakage rows on ep8–14; only historical ep7 HIV covariate matches remain in table |
| successor tic: any new identical 6+ word Worth Knowing opener used in ≥5/10 episodes | hit | 'It is worth knowing that' only ep10+ep14 (2/10) — not a ≥5/10 freeze yet |
| episodes with Mechanism of the Week body effectively empty (no findings, only absence) | partial | ep13 empty microbiome centre; ep14 full metformin mechanism; n<6 post-rule |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/longevity_podcast.txt`** (prompt) — Exact-stem ban shipped Dec 16; ep14 elected successor framing 'It is worth knowing that' (also ep10) and ep13 still chains Another/A third is that. Shape ban + verbatim family, no specimen replacement (CLAUDE.md de-seed rules). A/B-listen.

**`shows/prompts/longevity_podcast.txt`** (prompt) — Script fact-free 51–69% and Repetitive flags on ep11/ep13 track pure-limit restatement stacks after evidence level was already said. Shape rule only — not a density % gate. A/B-listen.

**`shows/prompts/longevity_podcast.txt`** (prompt) — ep14 already opens clean; older eps still hinge first sentence on the stock clause (e.g. ep12/13). Tighten open+hinge by shape. A/B-listen.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- Operator decision: prune or keep Ep1 (off-scope lead + hallmark recital + chapter gap) without breaking GUIDs
- Operator decision: empty-spotlight weeks (PMC <2 on-subject abstracts) → skip episode or advance curriculum queue rather than ship hollow Mechanism (ep13 pattern); do not re-raise min_digest_words a third time
- TTS brand garble restore for Longevity/Nerra/Patrick-in-Vancouver without phonetic prompt hacks (landmine #17)
- YouTube enable only after medical-content policy review
- Dedicated music bed (still assets/music/oilers-pride.mp3)
- Per-episode claims-gate strip counter so launch strip prediction can score
- Re-grade RSS list via check_feeds.py longevity on a runner; prune dead X handles from live fetch logs
- Network-wide absence_sentence_filter default (precision not proven on all shows)
- Podcast-side length levers (min_podcast_words pressure / podcast_expand_below_target) — do_not_retry
- Phonetic respellings or speech-tag injection — do_not_retry

<sub>tokens: 52682 in / 4279 out</sub>