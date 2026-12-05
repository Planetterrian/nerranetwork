Post–Dec-4 window still ships REPETITIVE audio from deep-dive body retells and a digest 450–550w deep-dive quota that fights fact-only growth, 0/10 Tomorrow Teaser chapters (scripts often omit the beat), and 10/10 under-floor length—remove the deep-dive word quota, require a real teaser line, and broaden chapter metadata without re-filing already-applied Dec-4 bans/filters.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1886**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| Episodes with Tomorrow Teaser immediately before Closing in chapters_ep*.json | miss | 0/10 chapters_ep265–274.json include Tomorrow Teaser; body/Also Today/Dive → Closing |
| intra-episode repeated fact blocks (same name+date+finding spoken ≥3 times) in EN _tts.txt | partial | ep269/270 facts×2=6/7; ep271–274 facts×2=1 — loops cooled mid-window, not absent |
| deep dive restating a body-covered named sample/mission/paper (manual) | miss | Ep272 Bennu phosphoesters body+dive; Ep273 Winchcombe sulfonates body+dive |
| spoken section titles (Cosmic Spotlight, Cosmic Deep Dive, Top 12/15, Also Today as labels) | miss | Ep272 EN ‘then cosmic spotlight’; Ep273 EN ‘then the cosmic deep dive’ |
| pure retail-merch / LEGO / calendar-only (solstice, supermoon-as-event, named-shower peak) items | partial | ep265 LEGO chapter + ep271 Geminids/solstice/supermoon still in window; live YAML has excludes; ep274 clean |
| REPETITIVE AI-audit flags in next 10 audited episodes | miss | Ep271, Ep272, Ep273 all flagged Repetitive (Ep273 also Incoherent) |
| episodes below 1400-word floor (digest ceiling; no podcast lever) | hit | 10/10 ep265–274 under 1400w (957–1366) |
| successor teaser-tic single-shape rate ≥6/10 | hit | No single teaser opener ≥6/10; several episodes omit teaser line entirely |
| 0 market-action items / 0 launch false-drops (June-16 lineage) | hit | No SPCX/IPO/funding ticker in EN window; Falcon/mission coverage retained |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/fascinating_frontiers_digest.txt`** (prompt) — Ep272/273 still retell Bennu/Winchcombe in the dive after Dec-4 entity lock; the remaining 450–550w quota fights fact-only growth and is the digest-side pressure left after Nov-13 removed scale-seed padding. Fact-driven length only.

**`shows/prompts/fascinating_frontiers_digest.txt`** (prompt) — Ep272 EN aired CTV/Let’s Talk Science student ISS call and Expedition milestone nostalgia; Ep274 EN aired Rice center opening and Italian Space Day briefing logistics — weak science-briefing substrate (same family as prior museum/expo curation).

**`shows/prompts/fascinating_frontiers_podcast.txt`** (prompt) — 0/10 Teaser chapters; Ep271/272/274 EN omit any teaser line so markers cannot fire. Dec-4 regex alone cannot title a missing beat. Shape-only mandate, no quotable example phrase (de-seed rule).

**`shows/fascinating_frontiers.yaml`** (config) — Ep273 speaks “Tomorrow's Cape Canaveral liftoff will show whether both radar spacecraft made it into orbit” but chapters_ep273.json still has no Teaser row despite Dec-4 anchors. Metadata-only: unanchored Tomorrow + made-it-into-orbit/both-radar alternates; Closing stays listed before Teaser with where:end.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- OPERATOR DECISION (since 2026-06-12): Cosmic Deep Dive thin-day fetched-depth enforcement vs accept ~900–1400w podcasts — only sanctioned length path; no podcast-side word pressure (do_not_retry)
- OPERATOR DECISION (Aug-9→Dec multi-pass): full NO SKY-ALMANAC / NO THIS-DAY-IN-HISTORY digest backstop beside NO STOCK (narrow title excludes already live)
- OPERATOR DECISION: promote deep_dive_distinct measure→fire when digest_structural_regen_share_7d allows; rescore deep_dive_contains_body_item with sidecars (prompt entity lock missed on-air again Ep272/273)
- OPERATOR DECISION: if spoken section-label rundowns remain ≥3/10 after Dec-4 ban, data-side scrub/lint — do not re-file identical prompt ban
- Align min_podcast_words cosmetically if ops want fewer below-target flags — does not add facts
- Mid-section digest-driven chapter titles (network lever)
- Theme residual science nasa (low-harm adjacency)
- Curated narrative-tracker status pass (operator: scripts/update_tesla_narrative.py --slug fascinating_frontiers)
- review_snapshot missing-Teaser-before-Closing detector (Ep265–274 false clean) — network tooling
- Data-side teaser-frame memory if a successor opener later hits ≥6/10
- Routine comsat/Falcon cadence de-prioritization vs SpaceX Daily (editorial monitor)
- Score digest_expansion_fired and source_integrity_claims with sidecars next pass

## Drift-guard status
```
============================= test session starts ==============================
collected 17 items

tests/test_fascinating_frontiers_quality_pass.py .................       [100%]

============================== 17 passed in 0.43s ==============================
```

<sub>tokens: 78729 in / 5184 out</sub>