Ep13–14 shipped empty curriculum spotlights and a sub-floor script (ep14=873), with a dead 'one thing worth knowing is that' tic and caveat-stacking that match the Repetitive/Incoherent audit flags.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1239**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| episodes (first 4) containing any dose, schedule, combination, supplier or protocol | miss | Ep2 published spoken 7 mg / 14 mg dose lines past lint; not 0/4 |
| spotlight claims stripped by the claims gate (source_integrity_stripped_sentences in the spotlight) | partial | gate still enforce+flag; stripped-sentence counts absent from this snapshot |
| findings spoken without an evidence level | partial | ep5–14 usually name design/level; first-4 bundle not present to close the launch window |
| weekly episodes skipped for a thin script (first 6) | hit | after Ep1 skip, subsequent weekly publishes continued; no thin-skip streak in ep5+ |
| podcast_script_word_count median, first 6 | hit | ep5–10 all ≥1413 words (median well above 1200); ep14 is a later regression |
| GLP-1 items in The Week in Peptides | miss | multiple later weeks (ep5/6/9/11 transcripts) run more than three distinct GLP-1 items |
| articles_preferred_in_prompt per episode | partial | preferred_domains still live in YAML; per-episode counter not in snapshot |
| x.com Sources per episode | partial | x_posts_as_sources secondary configured; source-line tally not in snapshot |
| episodes produced before their FIRST_SCHEDULED_RUN | hit | scheduler FIRST_RUN fix recorded; no repeat early-fire in current evidence |
| published episodes carrying a dose_terms hit | hit | ep5–14 transcripts show no mg/schedule protocol speech after the blocking lint |
| commas per 100 words in the digest on a grok-4.7 episode | hit | recent density commas ~5–9 per 100w (script/digest), above the 3.0 floor |
| episodes recording llm_model_fallback | partial | no fallback field in snapshot; comma band looks primary-model, not 4.3-thin |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/peptides_digest.txt`** (prompt) — Ep13 antimicrobial and Ep14 sport spotlights had no on-subject material but still ran full-length negation essays; that fed Incoherent/Repetitive and the ep14 under-floor script. Gap short-form is digest-substrate, not a podcast word-floor lever.

**`shows/prompts/peptides_podcast.txt`** (prompt) — Prompt-mandated ≥⅓ spotlight + speak-every-caveat turned empty Ep13/14 briefings into long 'not established' audio; gap short-path removes that pressure without a podcast length retry.

**`shows/prompts/peptides_podcast.txt`** (prompt) — Snapshot: 'one thing worth knowing is that' in 6/10 and 'worth knowing is that' in 7/10 — classic dead rotation; de-seed by shape + verbatim ban, keep chapter anchor.

**`shows/prompts/peptides_podcast.txt`** (prompt) — High script fact-free/caveat shares and Ep13 Repetitive flag track repeated 'not a trial / not proof' loops after the level was already said.

**`shows/prompts/peptides_digest.txt`** (prompt) — Launch prediction on ≤3 GLP-1 items missed on later weeks; tighten selection so overflow cannot hide in Also Today.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- Hook/curriculum: re-pick or skip spotlight when Europe PMC returns <2 on-subject abstracts (shows/hooks/peptides.py / engine/curriculum.py) — root cause of Ep13/14 gap centres
- Do not enable podcast_expand_below_target or raise podcast word floors to fix length (network length rule: digest-substrate only)
- YouTube on only after medical-content policy review (yaml youtube.enabled false)
- Network fact-floor for digest expansion vs word-floor padding (Repetitive predictor)
- Re-grade Peptides journal + ScienceDaily feed freshness from a runner
- Confirm Ep008 mid-spotlight cold-open splice against digests/peptides *_tts.txt before any audio bug filing
- X account prune still pending live per-handle fetch counts from launch deferrals

<sub>tokens: 45711 in / 5407 out</sub>