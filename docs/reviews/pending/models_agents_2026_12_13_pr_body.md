UTH and brand-anchor regressions stay clear, but the Dec-12 required Tomorrow Teaser still misses on 5/10 episodes, 4/10 scripts sit under the live 1200 floor, names-kept remains 3/10 ≥75%, and the last-7 audit still carries two Incoherent flags plus one Repetitive.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1944**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| episodes with Under the Hood chapter AND spoken pop-the-hood when digest has ### Under the Hood, last 10 | hit | 10/10 ep254–263 chapters + EN transcripts; Nov-24 gate holds |
| episodes with spoken Before-we-go Tomorrow Teaser beat AND Teaser chapter row, last 10 | miss | still 5/10 missing (ep255/259–262) after Dec-12 required-teaser prompt |
| episodes below live min_podcast_words (1200), last 10 | miss | still 4/10 under 1200 (ep256=1199, ep257=1124, ep259=1197, ep262=1123) |
| script_entity_retention_pct ≥75%, last 10 | miss | only 3/10 ≥75% (ep255/262/263); names_to_keep lever exhausted |
| digest-verbatim median last 10 (grok-4.6 hold) | hit | median ~14% (range 5–30%) well under ≤35% |
| "Everyone talks/Most people" UTH opener + keep-an-eye teaser (regression) | hit | 0 contrast-cliché UTH openers; 0 keep-an-eye teasers in ep254–263 |
| AI-review Incoherent flags in last 7 audit window | miss | still 2 Incoherent (Ep260, Ep261) plus Ep262 Repetitive |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/models_agents_podcast.txt`** (prompt) — Dec-12 required-presence text is live but teaser body+chapter still miss on 5/10 (ep255/259–262 EN go UTH→sign-off with zero Before-we-go). Different lever from presence alone: closing-order constraint, no replacement tease menu (meta-rule). If next cohort still ≥3/10 missing, stop prompt filings and ship deferred code gate. A/B-listen (landmine #17).

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- Code-side Tomorrow Teaser presence gate mirroring UTH — escalate if closing-order prompt still misses ≥3/10 next pass (Dec-12 presence prompt already missed at 5/10)
- OPERATOR DECISION (names-kept exhausted after names_to_keep): accept <75% on half the window vs entity-drop rewrite-gate only — no fourth podcast entity paragraph
- OPERATOR DECISION (selection coherence): if AI-review Incoherent stays ≥2 per 7-ep window, pick July-2 lab-product-over-preprint / arXiv≤40% rebalance explicitly — no silent selection prompt hope
- Digest-driven / position-aware mid-item chapter titles (network-wide; story autos preferred after Nov-1 rejected section-label wiring)
- RSS title truncation ownership (hook under 120 vs 100-char title cap vs title-bundle optimized title)
- Same-day double publish Ep155+Ep156 prune (operator; renumbering unsafe)
- podcast:transcript from pre-pronunciation text or Whisper post-correct (network-wide LoRA/RAG/Quinn class)
- Narrative tracker: advance last_mentioned only on headline mentions; seed-only last_major_update nulls (data-side)
- MAB sibling: Big Story / Deep Dive / Cool Stuff / Quick Bits required-anchor treatment
- Sunday weekly_summary_segment must synthesize, not splice dailies’ sentences
- Brand anchors pop the hood / Before we go phrase / pinned closing — do_not_retry de-seed or multi-variant closing re-expand
- Non-UTH digest_section on Model Updates/Agent/Practical — do_not_retry (Nov-1 replay)
- Podcast-side length levers / silent min_digest_words=1600 — do_not_retry
- facts×2 / copied-section tail on dense days — watch before another content_discipline paragraph
- Sep-24 source_integrity / per-ep x.com snapshot fields — instrumentation, not show prompt
- YT long retention ~8.8% — watch; cold-open already at 0 s; no enclosure/path bug this pass

## Drift-guard status
```
============================= test session starts ==============================
collected 14 items

tests/test_models_agents_quality_pass.py ..............                  [100%]

============================== 14 passed in 0.32s ==============================
```

<sub>tokens: 81415 in / 5268 out</sub>