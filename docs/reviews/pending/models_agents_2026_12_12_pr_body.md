UTH recovered to 10/10 after the Nov-24 digest presence fix, but 4/10 scripts sit under the live 1200 floor, names-kept is only 3/10 ≥75%, and the Before-we-go Tomorrow Teaser is missing from 5/10 recent episodes.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1906**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| episodes with Under the Hood chapter AND spoken pop-the-hood when digest has ### Under the Hood, last 10 | hit | 10/10 ep253–262 chapters + EN transcripts; Nov-24 required-section regen cleared Nov-14’s 3/10 |
| episodes below live min_podcast_words (1200), last 10 | miss | 4/10 under 1200 (ep256=1199, ep257=1124, ep259=1197, ep262=1123); was 0/10 |
| script_entity_retention_pct ≥75%, last 10 | miss | only 3/10 ≥75% (85/55/85/72/54/68/68/67/73/86); names_to_keep live but needle down vs Nov-14’s 5/10 |
| digest-verbatim median last 10 (grok-4.6 hold) | hit | median ~11.5% (range 5–30%) well under ≤35% |
| "Everyone talks/Most people" UTH opener + keep-an-eye teaser (regression) | hit | 0 contrast-cliché UTH openers; 0 keep-an-eye teasers in ep253–262 |
| ep230-class spoken UTH anchor without Under the Hood chapter row, last 10 | hit | 0/10 — every pop-the-hood body has a UTH chapter row |
| named Model Updates/Agent/Practical section chapter rows forced via digest_section | miss | n/a-lever-not-shipped / do_not_retry — story-auto shape; not a live hope |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/models_agents_podcast.txt`** (prompt) — 5/10 recent EN episodes (ep255, 259–262) drop the Before-we-go teaser entirely and lose the Tomorrow Teaser chapter; brand anchor must stay present (do_not_retry only blocks de-seeding the phrase, not requiring the segment). Shape + mandatory presence, no replacement tease menu (meta-rule). A/B-listen (landmine #17).

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- OPERATOR DECISION (names-kept exhausted after names_to_keep): accept <75% on half the window vs entity-drop rewrite-gate only — no fourth podcast entity paragraph
- Code-side Tomorrow Teaser presence gate mirroring UTH if prompt-only presence still misses ≥3/10 next pass
- Digest-driven / position-aware mid-item chapter titles (network-wide; story autos preferred after Nov-1 rejected section-label wiring)
- RSS title truncation ownership (hook under 120 vs 100-char title cap vs title-bundle optimized title)
- Same-day double publish Ep155+Ep156 prune (operator; renumbering unsafe)
- podcast:transcript from pre-pronunciation text or Whisper post-correct (network-wide LoRA/RAG/Quinn class)
- July-2 selection rebalance A/B (lab product/feature outrank preprints; arXiv ≤40%) — still relevant given Ep260/261 Incoherent on paper-stack days
- Narrative tracker: advance last_mentioned only on headline mentions; seed-only last_major_update nulls (data-side)
- MAB sibling: Big Story / Deep Dive / Cool Stuff / Quick Bits required-anchor treatment
- Sunday weekly_summary_segment must synthesize, not splice dailies’ sentences
- Brand anchors pop the hood / Before we go phrase / pinned closing — do_not_retry de-seed or multi-variant closing re-expand
- Non-UTH digest_section on Model Updates/Agent/Practical — do_not_retry (Nov-1 replay)
- Podcast-side length levers / silent min_digest_words=1600 — do_not_retry
- facts×2 / copied-section tail on dense days — watch before another content_discipline paragraph
- Sep-24 source_integrity / per-ep x.com snapshot fields — instrumentation, not show prompt
- YT long retention ~10.4% — watch; cold-open already at 0 s; no enclosure/path bug this pass

## Drift-guard status
```
============================= test session starts ==============================
collected 14 items

tests/test_models_agents_quality_pass.py ..............                  [100%]

============================== 14 passed in 0.28s ==============================
```

<sub>tokens: 80212 in / 5031 out</sub>