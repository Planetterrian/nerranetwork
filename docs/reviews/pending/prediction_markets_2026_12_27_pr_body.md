Posture, chapters, and Sunday-only week wraps hold, but three under-floor scripts (worse than the prior ≤1/10 watch), spoken list-index leaks in ep93/ep95, residual weak hook-cov, and a Board day-move tic are the next-tier fixes; downloads are up modestly with YouTube still off.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1468**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| weekday episodes (non-Sunday) whose body contains a multi-sentence 'past seven days' / week-circle recap before closing | hit | Only Sunday ep89 and ep96 speak past-week beats; no weekday week-circle freelance in ep87–96 |
| episodes whose first Host paragraph after the identity line shares zero concrete cold-open anchors (named party/court/bill/dollar) | partial | No hook cov under 30% now; ep89 still 33%, ep88 43%, ep95 50% — anchor rule absent from live podcast prompt |
| scripts under min_podcast_words 1400 | miss | 3/10 under floor: ep92 1046, ep93 1361, ep95 1385 (worse than prior 1/10 baseline) |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/prediction_markets_podcast.txt`** (prompt) — P0: ep93 and ep95 Whisper show spoken '1.' / '3.' list indices in HIW/body; strip enumeration bleed without phonetics.

**`shows/prompts/prediction_markets_podcast.txt`** (prompt) — P1: hook cov still soft (ep89 33%); prior anchor proposal never landed in the live prompt; data-side anchor requirement, not a coverage-% target.

**`shows/prompts/prediction_markets_podcast.txt`** (prompt) — Pins the Nov week-wrap class that stayed green this window but is still ungarded in the live podcast file; Sunday-only, no length lever.

**`shows/prompts/prediction_markets_podcast.txt`** (prompt) — P1: 'points in a day' lands in 7/10 episodes — de-seed by shape + frequency cap, not a quotable example phrase (successor-tic watch next pass).

**`shows/prompts/prediction_markets_digest.txt`** (prompt) — Upstream of P0 ordinal leaks in ep93/ep95: stop numbering item prose in the digest so the script stage has nothing to copy.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- Operator decision on 3/10 under-floor scripts (second miss vs Nov ≤1/10 watch): raise min_digest_words / fetch depth vs accept thin-news shorter episodes — no podcast length lever
- Restock shows/curricula/prediction_markets.yaml before unproduced runway <7 (carry/escalate; not a prompt filing)
- Re-grade feeds from a runner (check_feeds.py prediction_markets); verify per-handle X yield
- Expose articles_preferred_in_prompt / board_venues in review snapshot for mechanical scoring
- Named-critic beat vs first-week downloads experiment
- YouTube enable decision for prediction_markets (currently false)
- Any podcast-side min-word floor, expand-retry, or ceiling-trim lever (network length do_not_retry class)
- Phonetic respellings for Kalshi/Polymarket/Nerra/Ossoff (landmine #17)
- Enforcing max_podcast_words with trim/retry (record-only today; audio-risk)

<sub>tokens: 49193 in / 4493 out</sub>