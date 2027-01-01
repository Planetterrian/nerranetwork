Post–Jan 1 reading_copy launch, ep282–291 stay ~900 words with Repetitive audits on ep288–290, ep290’s Deep Dive still retells the exercise lead, and ep291 ships a new every-story “I am moving to” handoff tic; chapters are clean and keep-an-eye-on is gone—escalate length/scope, de-seed the new handoff only.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1879**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| editorial_score_14d_planetterrian, read Jan 15 | partial | Audit still 6.1 last-7 (6.0 prior-21); Repetitive on ep288–290 — no lift yet ahead of full Jan 15 window |
| REPETITIVE audit flags in the 14 audited episodes from Jan 2 | miss | Ep288, Ep289, Ep290 all AI-review Repetitive; script fact-free 61–79% on ep288–291 |
| episodes whose first script was written again (podcast_script_retry), 14 episodes from Jan 2 | partial | No retry counters in snapshot; cannot confirm ≤3/14 — carry instrument to next pass |
| numbered items told in under 60 words, per digest, 14 episodes from Jan 2 | partial | item_writer/reading_copy on in YAML but per-item digest word medians not in snapshot — unscored pending raw digest pass |
| episodes under 1600-word floor, last 10 | hit | 10/10 ep282–291 under 1600 (median ~915) as predicted with no new digest length lever |
| fetch-filter leakage matches in last 10 digests | partial | 1 comets-class hit on ep289 Apollo/terrestrial-water story; not a multi-hit regression |
| transcripts with sole teaser lead-in keep an eye on / practical takeaway family | hit | Snapshot repeated-phrase detector: none above threshold across last 10 transcripts |
| episodes with Science Deep Dive spanning >50% runtime or missing Introduction | hit | 10/10 clean chapters; Dive bounded on ep288–291 (no ep201-class body swallow) |
| life-science / longevity items in Top 15 if digest scope floor ships | miss | n/a-lever-not-shipped + ep289 still rock-ML / paleontology / space-weather heavy |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/planetterrian_podcast.txt`** (prompt) — Ep291 EN transcript bridges seven stories with 'I am moving to …' after the reading_copy rewrite — classic successor tic. Meta-review: de-seed by shape + verbatim ban, never a quotable example list; successor-tic prediction logged.

**`shows/prompts/planetterrian_podcast.txt`** (prompt) — P0 ep290: lead and Dive both tell exercise→vesicle→memory protein (transcript + copied_sections). reading_copy_essay_once did not stop the double-tell; podcast-side omit-when-same-mechanism is the residual guard without reviving script retries (do_not_retry).

**`shows/prompts/planetterrian_podcast.txt`** (prompt) — Ep291 ends the science body with 'Today's findings show how small changes in material behavior or experimental design can open measurable improvements…' before closing — roll-up shape the prompt already forbids; tighten so reading_copy days do not invent a coda.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- OPERATOR DECISION on chronic under-length after repeated misses with digest_expand, min_digest_facts, fetch_full_text, item_writer, reading_copy already on: (a) deeper full-text / fact floors only after a clean item_writer week, (b) lower min_podcast_words to honest ~900–1100 reading_copy ceiling (keep publish floor 750), (c) accept short dense days and stop scoring 1600, (d) essay_writer web-search deep dive — do NOT re-propose podcast_expand_below_target or podcast word-pressure
- OPERATOR DECISION on longevity brand vs general-science firehose (ep289 rock-ML / paleontology / space-weather lead): enforce at fetch keywords / selection floor vs accept twin-of-FF breadth — identical digest scope-floor prompt filed July–Oct and never merged; escalate only, no third identical filing
- Jan 1 deferred: essay_writer for a deep dive from pages found for it (web search) — still operator decision
- Jan 1 deferred: digest fact-retry daily fire rate — re-read after first full post–item_writer week
- Garbage mid-body LLM auto-segment chapter titles — shared Tesla/M&A class; mild in ep282–291
- Network pronunciation of Nerra / Planetterrian (Whisper Planetarian / Narra) — no phonetic respelling (landmine #17)
- Engine-level chapter split after Dive — body-swallow not present this window; keep deferred unless regression returns
- Confirm items_without_source + show_notes_sources on feed still ≥5 on 10/10 (not re-pulled this snapshot)

## Drift-guard status
```
============================= test session starts ==============================
collected 12 items

tests/test_planetterrian_quality_pass.py ............                    [100%]

============================== 12 passed in 0.77s ==============================
```

<sub>tokens: 66920 in / 5373 out</sub>