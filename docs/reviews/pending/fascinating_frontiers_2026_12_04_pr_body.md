Post–Nov-13 episodes still ship REPETITIVE audio (Ep270 fact-loops; Ep272–273 deep dives retelling body stories), 10/10 missing Tomorrow Teaser chapters, spoken section labels in rundowns, and calendar/merch filler—while every script stays under the digest ceiling.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1866**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| REPETITIVE flags over the first 14 audited episodes after Nov-13 merge | miss | Ep270, Ep271, Ep272 all flagged AI review Repetitive; Ep270 EN is multi-loop restatement of Shenzhou/McDowell/JSR blocks |
| deep_dive_contains_body_item median over first 14 after Nov-13 | miss | Ep272 Bennu phosphoesters in body then deep dive; Ep273 Winchcombe sulfonates in body then deep dive |
| reddit.com Source lines in first 14 digests after Nov-13 | hit | exclude_sources lists reddit.com; Ep270–273 EN audio has no Reddit attribution |
| FACTUAL_ERRORS flags over first 14 audited episodes after Nov-13 | partial | Bundle only reports Repetitive for Ep270–272 — FACTUAL_ERRORS rate not fully scored |
| digest_expansion_fired over first 14 after Nov-13 | miss | n/a-lever-not-scored: fire counts absent from snapshot bundle |
| Episodes with Tomorrow Teaser immediately before Closing | miss | 0/10 chapters_ep264–273.json include Tomorrow Teaser; all end body/Also Today/Deep Dive → Closing |
| spoken digest section labels in next 10 _tts.txt | miss | Ep272 speaks 'then cosmic spotlight'; Ep273 'then the cosmic deep dive'; ep269 density label row |
| title-pattern / almanac residual (night-sky, shower peak, solstice, supermoon) | miss | Ep271 EN speaks Geminids peak, winter solstice, supermoon package |
| successor teaser-tic single-shape rate ≥6/10 | hit | No single teaser opener ≥6/10; several episodes omit teaser line entirely |
| episodes below length floor (digest-ceiling trajectory; no podcast-side lever) | hit | 10/10 ep264–273 under 1400w (991–1366); ceiling still digest-side |
| 0 market-action items / 0 launch false-drops (June-16 lineage) | hit | No SPCX/IPO/funding ticker in Ep270–273 EN; Falcon/mission coverage retained |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/fascinating_frontiers.yaml`** (config) — 0/10 ep264–273 chapters lack Tomorrow Teaser; Ep273 spoken teaser 'Tomorrow's Cape Canaveral liftoff will show…' matches none of the June-24 anchors. Metadata-only; Closing stays listed before Teaser with where:end.

**`shows/fascinating_frontiers.yaml`** (config) — Ep265 shipped Blue Origin New Glenn LEGO merch; Ep271 aired Geminids/solstice/supermoon calendar package. Narrow title excludes without bare planet names or bare 'passes near' (June-16 Falcon-9 lesson). Full almanac digest backstop remains operator-escalated.

**`shows/prompts/fascinating_frontiers_podcast.txt`** (prompt) — Ep270 EN repeatedly speaks x.com, english.news.cn, Planet4589.org and re-loops the same Shenzhou and McDowell facts; audit Repetitive. Hardens existing ban with shape + one-telling without length pressure.

**`shows/prompts/fascinating_frontiers_podcast.txt`** (prompt) — Ep272 rundown ends 'then cosmic spotlight'; Ep273 'then the cosmic deep dive'. Different angle from escalated identical WHAT-TO-SKIP lists: ban section-titled contents previews only.

**`shows/prompts/fascinating_frontiers_podcast.txt`** (prompt) — Ep272/273 deep dives re-expanded Bennu phosphoesters and Winchcombe sulfonates after the body already told them (Nov-13 deep_dive_contains_body_item miss). Entity lock without podcast word floors.

**`shows/prompts/fascinating_frontiers_digest.txt`** (prompt) — Digest-side dual fix: Ep265 LEGO merch + Ep271 calendar package substrate; Ep272/273 body+deep-dive same-entity collisions that claiming-sections alone did not stop on air. Same dual-layer pattern as June-16 stock fix for calendar/merch; entity lock backs Nov-13 one-telling.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- OPERATOR DECISION (since 2026-06-12): Cosmic Deep Dive thin-day fetched-depth enforcement vs accept ~900–1400w podcasts — only sanctioned length path; no podcast-side word pressure (do_not_retry)
- OPERATOR DECISION (Aug-9→Nov multi-pass non-merge): full NO SKY-ALMANAC / NO THIS-DAY-IN-HISTORY digest backstop beside NO STOCK for viewing calendars, shower-peak guides, pure anniversaries, monthly night-sky packages
- OPERATOR DECISION: promote deep_dive_distinct measure→fire when digest_structural_regen_share_7d allows; rescore deep_dive_contains_body_item with sidecars
- Align min_podcast_words cosmetically if ops want fewer below-target flags — does not add facts
- Mid-section digest-driven chapter titles (network lever; Spotlight/Deep Dive markers rarely fire because prompt forbids announcing them)
- Theme residual science nasa (low-harm adjacency)
- Curated narrative-tracker status pass (operator: scripts/update_tesla_narrative.py --slug fascinating_frontiers)
- review_snapshot.py missing-Teaser-before-Closing detector (Ep209/219/264–273 false clean) — network tooling
- Data-side teaser-frame memory extension if a successor opener later hits ≥6/10
- Routine comsat/Falcon cadence de-prioritization vs SpaceX Daily (editorial monitor)
- Score digest_expansion_fired and source_integrity_claims with sidecars next pass

## Drift-guard status
```
============================= test session starts ==============================
collected 17 items

tests/test_fascinating_frontiers_quality_pass.py .................       [100%]

============================== 17 passed in 0.44s ==============================
```

<sub>tokens: 77049 in / 5411 out</sub>