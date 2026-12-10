Host-ID garble still ships on every recent EN close, Ep187’s glossary-style fact restatements drove Repetitive/Incoherent audit flags and a false early Engineering chapter, and 8/10 dailies remain under 1300w while length/price-once stay escalated operator decisions.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.2197**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| Whisper/transcript hits for identity garble "patrick and vancouver" in next 10 EN episodes | miss | Ep185–188 EN Whisper all still say "I'm Patrick and Vancouver"; hook disambiguation never shipped |
| chapters_ep*.json titles matching /SpaceXAI/ (entity bleed) in next 10 | hit | 0 SpaceXAI titles in Ep179–188 chapters; Ep165 archive only |
| non-special dailies with mid-body SPCX tape/price and no Market Watch chapter | hit | Ep179–188 fire MW on mid-body tape or correctly omit when price is sign-off-only (Closing wins) |
| editorial_score last-7 / editorial_score_14d_spacex | miss | Snapshot last 7 = 6.1 (21 before 6.7); Ep186–188 Repetitive/Incoherent flags |
| must-have share_price present on non-special dailies | hit | Ep179–188 all share_price ok |
| Flight/earnings special episodes with copied_sections naming Segment N or chapters collapsed to <6 markers | miss | Stripper/special markers never shipped; no new special in Ep179–188 — item stays open |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/spacex_podcast.txt`** (prompt) — P1: Ep187 facts×2=17 and Repetitive flag from definition-echo after every beat ("One million is the ceiling…"; "Vandenberg is the site…"); Ep186/188 also Repetitive. Shape + verbatim ban; no quotable example sentence (de-seed-by-shape). A/B-listen landmine #17.

**`shows/prompts/spacex_podcast.txt`** (prompt) — P0/P1: Ep187 chapters fired Engineering Angle at 36.3s because the body said "engineering deep dive later in this episode" (chapters_ep187.json + EN transcript). Shape rule only; no new example sentence. A/B-listen landmine #17.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- OPERATOR APPLY (P0 host-ID, fifth miss): shows/hooks/spacex.py change every closing/identity variant from 'Patrick in Vancouver' so TTS cannot confute in→and; A/B-listen first two merged episodes — stop silent sixth re-file
- OPERATOR DECISION (length plateau): accept daily under-1300 vs further digest-substrate only (min_digest_words / full-text utilization / licensed Engineering floors) — do not re-propose podcast expand or conditional 7+/10 length predictions
- OPERATOR DECISION (SPCX price-once since 2026-06-13): Market Watch qualitative + single precise quote only in closing_block; coupled A/B; or accept double price as brand and close the ledger item
- OPERATOR DECISION (mega-story retell): data-side exclusion of headlines already used in AI/Counterpoint/Deep Dive from Top News — do not third-file MEGA-STORY prompt rule
- Code: engine/chapters.py SpaceXAI entity scrub + archive cleanup chapters_ep165.json; Engineering-anchor match should not fire on 'later in this episode' forward pointers
- Code: special-path ### Segment N — strip + special section_markers (Ep158 class); mandatory-anchor/section-order validator for bare Top News lumps (Ep179/Ep185)
- Q2/flight special richer briefs so specials clear deep_dive.min_podcast_words 2400; do not stack time-critical flight specials on the daily publish day
- Entity-discipline body prompt (xAI/SpaceX Memphis/Colossus operator) — regression guard only while body stays clean
- Undated-URL stale articles; pin single closing CTA pack network-wide; shorts_ab status hygiene; NASA public-domain b-roll pool; Sunday weekly_summary scheduler forensics
- Score source_integrity_claims median when sidecar/gate export is in the review bundle

<sub>tokens: 94861 in / 4990 out</sub>