Ep689–698 show no new P0s (chapters clean, fetch-filter 0, no phrase tics) but 10/10 scripts sit under the 1400 floor amid in-flight natural-length/briefing-sets experiments, hook-coverage still misses on 3/10 (Ep690 at 25%), and Repetitive-flagged Ep695 spiked facts×2 to 6 with 41% fact-free body sentences.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1339**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| distinct minute/word length targets in tesla_podcast.txt STRUCTURAL REQUIREMENTS | partial | BRIEFING SETS THE LENGTH landed and 1600–1900 target band is gone; residual 'ten to thirteen minutes' + 'never runs past 1,900' remain — not word-aligned to YAML 1400; briefing-sets-length readout still open |
| First Principles duration guidance conflicts in tesla_podcast.txt | hit | Single '~2.5 minutes' structural FP guidance; prior 60–90 s conflict absent from active tesla_podcast.txt text |
| copied-sections flags on Tesla First Principles, last 10 | hit | Snapshot copied-sections column empty on all Ep689–698 (0/10) |
| hook coverage <50% episode count, last 10 | miss | Still 3/10 under 50% (Ep689 45%, Ep690 25%, Ep696 43%) — identical count to Nov baseline despite hook_item_first |
| excluded-class 13F/fund/aggregator items in last-10 tesla digests | hit | review_snapshot fetch-filter leakage: 0 hits on 12 exclude_title_patterns |
| facts×2 median ≤2 on last 10 after story_clusters | partial | 9/10 episodes at 0–2; Ep695 facts×2=6 with AI Repetitive flag — spike returns |
| script_words vs min_podcast_words 1400 publish floor | miss | 10/10 Ep689–698 under 1400 (median ~980w); natural-length/briefing-sets in flight — do not re-file podcast expand |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/tesla_podcast.txt`** (prompt) — Hook-coverage prediction missed at 3/10 under 50% (Ep690 at 25%) with hook_item_first already on. Ordering the lead item is not enough — the script must bind the cold-open subject to full-depth body coverage. Shape rule only; no quotable exemplar (de-seed-by-shape).

**`shows/prompts/tesla_podcast.txt`** (prompt) — Ep695 shipped AI-Repetitive with facts×2=6 and 41% fact-free body sentences; Ep693 fact-free 53%. Tightens existing once-per-fact rule to once-per-number across segments. Not a density-% gate (do_not_retry). Leaves BRIEFING-SETS / 1900 ceiling untouched while that experiment reads out.

**`shows/prompts/tesla_podcast.txt`** (prompt) — Names-kept hit 55% on Ep698 (and 70/74% on Ep692/696) — same paraphrase-away-the-noun failure as Sep-07. Shape rule to keep digest nouns verbatim; no example phrase that could become a tic.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- OPERATOR LENGTH DECISION after natural-length-2026-11-29 and briefing-sets-length-2026-12-01 readouts: raise digest substrate vs accept ~10 min / lower min_podcast_words vs hard FP digest floor — never podcast_expand_below_target
- Further STRUCTURAL length-anchor hygiene (residual '1,900' ceiling / 'ten to thirteen minutes') — blocked until briefing-sets-length readout
- Expose digest word totals + source_integrity_claims + digest_cross_section_dupes_removed in review_snapshot before re-predicting substrate health
- Digest-driven chapter titles + late chapter-anchoring walk-back in engine/chapters.py (network-scoped; shape clean 10/10)
- Narrative-tracker curated status lag — operator via scripts/update_tesla_narrative.py
- Pure valuation domain excludes (Trefis / Motley Fool / Intellectia / MarketBeat alerts) — operator call
- Weekend closer Friday's close qualifier in shows/hooks/tesla.py — small A/B never merged
- Historical double-publish forensics (June-23 Ep519+520; Aug-28 Ep586+587)
- Hard data-side script paraphrase/copied-section retry gate — FORBIDDEN (removed 2026-09-12; do_not_retry)
- Third prompt-only First Principles do-not-restate-the-body de-seed — FORBIDDEN (do_not_retry); copied-sections already 0/10
- Further RSS minute-count copy edits — only after explicit length decision

## Drift-guard status
```
============================= test session starts ==============================
collected 60 items

tests/test_tesla_quality_pass.py ....................................... [ 65%]
.....................                                                    [100%]

============================== 60 passed in 1.12s ==============================
```

<sub>tokens: 51822 in / 5038 out</sub>