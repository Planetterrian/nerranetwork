Market Pulse chapters hold after the Nov 24 matcher, but EN closes still garble Nerra→Narin/Narrow every episode despite the Nov 28 lock, Invalidation still splits, lifetime March-2026 totals remain daily PP color (operator A/B/C only—do not re-strip), and fact-free/Repetitive pressure stays high on the digest substrate.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.2288**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| EN close/network mentions written as exact 'Nerra Network' / 'nerranetwork.com' (no Narin/Narrow/naren) | miss | Ep242–245 every close still Narin/Narrow/narennetwork despite 11-28 PRODUCTION NOTES lock (Ep245 also Narrow Daily) |
| EN _tts.txt incidents of 'In validation' split for Invalidation | miss | Ep242 'In validation is a cut…'; Ep245 'earnings in validation' — split remains |
| operator decision recorded on daily lifetime PP sentence (accept vs weekly gate vs strip) | miss | No A/B/C in ledger; Ep242–245 still air 111–112-trade / −$8xx cumulative beside era alpha every PP |
| AI audit Repetitive flag rate last-7 | miss | Ep242/243/244 flagged Repetitive; fact-free script still 37–62% in density audit |
| mit_non_medium_share_10ep sustained on dashboard | partial | Prior hand window had FNV High + CLSK Low; Ep245 MFC Medium — variety alive, full 10-ep dashboard series not in packet |
| episodes whose chapter JSON includes a Market Pulse (or index-tape) chapter title | hit | Ep241–245 chapters all title Market Pulse after Nov 24 #1734 matcher |
| Portfolio Performance airings that speak March-2026 lifetime trade count or cumulative P&L as scoreboard color | miss | Ep242–245 every PP still speaks full March-2026 history beside era alpha; operator decision still open |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/modern_investing_podcast.txt`** (prompt) — P0: Ep242–245 still garble Nerra every close and still split Invalidation after the 11-28 production-notes lock. Strengthen bans with observed wrong forms (incl. Ep245 Narrow Daily) and keep locks next to fidelity rules; A/B-listen (landmine #17).

**`shows/prompts/modern_investing_digest.txt`** (prompt) — P1: fact-free script still 37–62% with Repetitive on Ep242–244 after the first density note. Tighten ownership to claim-sentences in named sections; digest substrate only (podcast expand do_not_retry). A/B-listen for padding vs real claims.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
These prompt/audio changes could not be applied by the agent (reason under each). Apply them yourself, render/listen, then merge if they sound right.

**`shows/prompts/modern_investing_podcast.txt`** (prompt) — 
_Not applied: old_not_found — the old text is not in the file as written_
```diff
- [Closing] Sign off warmly as Modern Investing Techniques.
+ [Closing] Sign off warmly as Modern Investing Techniques. In the close and any network cross-promo, the network name and domain are verbatim locks only: "Nerra Network" and "nerranetwork.com" — never Narin, Narrow, Naren, or any altered daily/email product name. Say the domain at most once. Do not invent parallel brand strings.
```

## Deferred (carried forward)
- OPERATOR DECISION (escalate, fourth miss): daily Portfolio Performance lifetime March-2026 trade count / cumulative $ — (A) accept one labelled history sentence as house style and retire 0/10 predictions, (B) data-side gate to ≤1×/week or when era n changes, (C) strip from on-air prompt context (performance page only). Do not file a fifth identical prompt-only ban.
- Operator: run scripts/recompute_mit_benchmarks.py --apply after adjudicating 8 unreconciled pre-era trades (history cleanup; era on-air alpha already isolated)
- Operator: significance-qualifier accept-or-abandon (third miss; no fourth mechanism — do_not_retry)
- Operator: SnapTrade Phase-0 verification; keep LIVE_TRADING_ENABLED dormant until clean shadow+sim record
- Operator decision: volume>20-day multi-segment tic — data-side recent-episode MEMORY vs accept as house style (do not file a third prompt-only de-seed)
- Options cadence / live strike+expiry+mid on air — only if operator still wants post-Ep224; zero estimated premium unchanged
- Confidence mechanical grade only if forced High/Low variation carries no information after ~20 post-budget picks
- Listener feedback loop (inbox + triage) — product decision from Aug 20
- Feed measured shadow slippage into sim cost model once ~20 matched round trips
- HPS.A Ep150 flash open with no entry bar since 08-26 — needs void path
- Long-form YouTube retention ~8.6% and −42% WoW downloads — network video/discovery problem, not MIT-only prompt tweak
- Closing-price lesson family — already filtered as hygiene; leave retired
- Podcast-side length expand/retries — permanent do_not_retry network-wide
- Ep243-class Strategy-before-Market-Pulse order — monitor one more window before further yaml pattern churn

<sub>tokens: 101159 in / 4418 out</sub>