Post–Dec 23 bans, ep15 cleared Worth Knowing openers and mechanism stock hinges and held length, but ep14 still earned a Repetitive flag, digest fact-free hit 71% on ep15, and an every-episode post-identity “After that…” bridge remains the live boilerplate tic.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1635**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| Worth Knowing opens using hollow worth-knowing+that / 'another is that' framing family | partial | ep15 opens on finding with mid-segment worth knowing; ep14 still 'It is worth knowing that'; 10-ep window pre-ban heavy |
| AI audit Repetitive flag on longevity episodes | miss | Ep14 flagged Repetitive 2026-12-23 after caveat rule; Ep13 also flagged; ep15 digest fact-free 71% |
| mechanism first sentence contains stock hinge/open 'this week's mechanism is' | hit | ep14 Metformin name+fact open; ep15 Rapamycin name+fact open; no stock first-sentence hinge |
| podcast _tts.txt word count ≥1200 when Mechanism body has real findings | hit | ep14=1665 full metformin mechanism; ep15=1690 full rapamycin mechanism |
| fetch-filter leakage rows for disease exclude_title_patterns on digests after ep14 | hit | 0 new leakage rows on ep8–15; only historical ep7 HIV covariate matches remain in snapshot |
| successor tic after this ban: any new identical 6+ word Worth Knowing opener in ≥5/10 | hit | no ≥5/10 frozen successor stem; ep15 did not elect a new identical 6+ word WYNK opener |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/longevity_podcast.txt`** (prompt) — Snapshot 8/10 and ep6–15 transcripts open the body with stock 'After that/After the …' cold-open pointers. De-seed by shape + verbatim family ban; no specimen replacement (CLAUDE.md). frame_memory already on. A/B-listen.

**`shows/prompts/longevity_digest.txt`** (prompt) — Ep14 Repetitive flag missed the Dec 23 podcast-only caveat prediction; ep15 digest fact-free 71% is the substrate predictor. Tighten Mechanism limits by shape on the digest (no absence inventories); no third floor raise; no density % gate. A/B-listen (digest→script).

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- Operator decision: prune or keep Ep1 (off-scope lead + hallmark recital + chapter gap) without breaking GUIDs
- Operator decision: empty-spotlight weeks (PMC <2 on-subject abstracts) → skip episode or advance curriculum queue rather than ship hollow Mechanism (ep13 pattern); do not re-raise min_digest_words a third time
- TTS brand garble restore for Longevity/Nerra/Patrick-in-Vancouver without phonetic prompt hacks (landmine #17)
- YouTube enable only after medical-content policy review
- Dedicated music bed (still assets/music/oilers-pride.mp3)
- Per-episode claims-gate strip counter so launch strip prediction can score
- Re-grade RSS list via check_feeds.py longevity on a runner
- Network-wide absence_sentence_filter default (precision not proven on all shows)
- Podcast-side length levers (min_podcast_words pressure / podcast_expand_below_target) — do_not_retry
- Phonetic respellings or speech-tag injection — do_not_retry

<sub>tokens: 55052 in / 4789 out</sub>