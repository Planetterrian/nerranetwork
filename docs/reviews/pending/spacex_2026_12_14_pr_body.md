Host-ID garble still closes every recent EN episode, Ep190’s why-opener plus term-is-definition cascade drove Repetitive after the Dec-10 glossary ban, audit last-7 fell to 6.0 with Ep190/191 flags, and 9/10 dailies remain under 1300w while length/price-once stay escalated operator decisions.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.2178**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| Whisper/transcript hits for identity garble "patrick and vancouver" in next 10 EN episodes | miss | Ep189–192 EN Whisper all still close "I'm Patrick and Vancouver"; hooks/spacex.py disambiguation never shipped |
| non-special dailies whose body uses glossary/appositive restatement after facts on ≥5 consecutive story beats | partial | Dec-10 ban live; Ep190 still full why+definition cascade (fact-free script 57%, Repetitive); Ep191–192 lighter |
| non-special dailies where Engineering Angle chapter starts before ≥3 Top News stories because a mid-body forward pointer used an anchor phrase | hit | Ep189–192 Engineering chapters sit after body/Top News; no Ep187-class early marker in this week’s chapter JSONs |
| editorial_score last-7 / audit Repetitive\|Incoherent flags on spacex | miss | Snapshot last 7 = 6.0 (21 before 6.7); Ep190 Repetitive; Ep191 Incoherent+Repetitive |
| non-special dailies with mid-body SPCX tape/price and no Market Watch chapter | hit | Ep183–192 known-section chapters clean; MW present on mid-body tape or correctly omitted when price is sign-off-only |
| must-have share_price present on non-special dailies | hit | Ep183–192 all share_price ok in must-haves audit |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/spacex_podcast.txt`** (prompt) — P1: Ep190 (after Dec-10 glossary ban) still shipped why-opener + term-is-definition cascade across nearly every beat; fact-free script 57% vs digest 8%; AI Repetitive. Strengthen by shape only; no quotable example sentence (de-seed-by-shape). A/B-listen landmine #17.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- OPERATOR APPLY (P0 host-ID, sixth miss): shows/hooks/spacex.py change every closing/identity variant from 'Patrick in Vancouver' so TTS cannot confute in→and; A/B-listen first two merged episodes — stop silent seventh re-file
- OPERATOR DECISION (length plateau): accept daily under-1300 vs further digest-substrate only (min_digest_words / full-text utilization / licensed Engineering floors) — do not re-propose podcast expand or conditional 7+/10 length predictions
- OPERATOR DECISION (SPCX price-once since 2026-06-13): Market Watch qualitative + single precise quote only in closing_block; coupled A/B; or accept double price as brand and close the ledger item
- OPERATOR DECISION (mega-story retell): data-side exclusion of headlines already used in AI/Counterpoint/Deep Dive from Top News — do not third-file MEGA-STORY prompt rule
- Code: engine/chapters.py SpaceXAI entity scrub + archive cleanup chapters_ep165.json; Engineering-anchor match should not fire on 'later in this episode' forward pointers
- Code: special-path ### Segment N — strip + special section_markers (Ep158 class); mandatory-anchor/section-order validator for bare Top News lumps (Ep185 class)
- Q2/flight special richer briefs so specials clear deep_dive.min_podcast_words 2400; do not stack time-critical flight specials on the daily publish day
- Entity-discipline body prompt (xAI/SpaceX Memphis/Colossus operator) — regression guard only while body stays clean
- Undated-URL stale articles; pin single closing CTA pack network-wide; shorts_ab status hygiene; NASA public-domain b-roll pool; Sunday weekly_summary scheduler forensics
- Score source_integrity_claims median when sidecar/gate export is in the review bundle

<sub>tokens: 94411 in / 4835 out</sub>