Saturday single-story still broken (Ep082/Ep089), bare chapter title "The Ten" still ships (Ep084/Ep085), format-vs-1750 remains an undecided third miss; propose YAML net-worth narrow plus digest-side Progress Watch and Both Sides scope tightens only.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1364**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| Saturday editions (date weekday==5) whose digest The Ten / The Story section is a single developed story (not ≥5 ranked items) | miss | Ep082 (20261213) and Ep089 (20261220) both multi-item Tens + week-in-review; Saturday lint never shipped |
| chapter JSON titles exactly equal to 'The Ten' | miss | chapters_ep084.json and chapters_ep085.json both title "The Ten" (2/10 in window) |
| digests retained / shipped whose title or lead matches exclude_title_patterns \bnet worth\b for wealth-tax/proposition ballots | partial | 0 fetch-filter hits in last 10; pattern still broad \bnet worth\b in YAML — fix never narrowed |
| operator format-vs-promise decision recorded (lower floors+RSS minutes OR deepen/cut story format) | miss | min_podcast_words still 1750; RSS still "twelve minutes"; 8/10 scripts under floor; no decision recorded |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/omni_view_world.yaml`** (config) — Ep042-class false positive: Prop 40 'tax on net worth' is civic news, not paparazzi churn. Narrow to celebrity/profile net-worth shapes so wealth-tax and ballot headlines survive. No audio change.

**`shows/prompts/omni_view_world_digest.txt`** (prompt) — Ep083 PW was a Meta app outage clear; Ep086 PW was a Wayne County election audit — thin 'progress' that still passed. Shape gate (no quotable example sentence) so the next tic is not the prompt's own wording. A/B-listen required.

**`shows/prompts/omni_view_world_digest.txt`** (prompt) — Ep087 Both Sides was a South Toms River NJ mayoral right-in (441–440) — municipal scope on a world ranking show. Consequence floor by shape; omit rather than pad. Ties to Ep086/Ep088 Repetitive audits. A/B-listen required.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- OPERATOR DECISION (Saturday, fourth miss class Ep019/025/040/082/089): ship deterministic Saturday single-story lint in engine/digest_lint.py + opt-in on omni_view_world.yaml, or formally retire the Saturday The Story edition — do not file another prompt-only edition_note
- OPERATOR DECISION (chapters): filter bare title 'The Ten' in engine/chapters.py (Ep023/025/037/084/085) — metadata-only, no TTS field changes
- OPERATOR DECISION (third miss): format vs 1750/12-min promise — lower min_podcast_words + RSS minutes to ~1200–1500/~10 min OR deepen items 6–10 / cut to 8 stories; no podcast-side length lever (do_not_retry)
- 8-story vs 10-story cut after first-week download data (median still ~0 — too thin)
- Re-grade world feeds from a runner (check_feeds.py omni_view_world)
- YouTube enable is a data decision (plan §7; youtube.enabled still false)
- Surface desks_live_at_publish on the management dashboard (members-only desks)
- Code-side progress_watch_thin thresholds aligned to outage-restore / single-name earnings / routine-audit shapes
- Any prompt-only write-longer / podcast_expand_below_target / word-floor pressure (do_not_retry)

<sub>tokens: 54072 in / 4706 out</sub>