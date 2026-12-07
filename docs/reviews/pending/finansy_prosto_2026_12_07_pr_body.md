Digest-side length lever and chapter-pattern broaden from Dec 1 are live, but scripts remain 10/10 under 1000w, ep95 still ships source-scaffold and body-title chapters, and fact-free density keeps driving Incoherent/Repetitive flags—refine digest floor + chapter markers only; engine scrub and prompt de-seeds stay deferred.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1198**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| podcast_expand_below_target flag on finansy_prosto.yaml | hit | YAML false; avg $0.207/ep ep91–95 with no expand-burn spike |
| FP episodes whose chapters omit Практические советы or Коротко when those segments exist in transcript | partial | Patterns shipped; ep90/91 sometimes mark tips/Коротко but ep95 still body titles and ep88/92/93 collapses |
| spoken Russian source-scaffold lines in FP _tts.txt (track-only until code scrub ships) | miss | Scrub absent; ep95 Согласно <outlet>, ep93 По данным MoneySense/Globe/BNN, ep87 Сорс still on air |
| median FP _tts.txt words after operator length decision | miss | Digest lever live at min_digest_words 800; still 10/10 <1000w, last-5 median ~637w |
| successor scene/transition tic rate (bank-counter / kitchen-table / под капотом openers) | partial | No de-seed shipped; scene/под капотом/step-stack still ep87/88/91/93/94 |
| source_integrity_claims median | miss | No integrity-claims metric in snapshot; cannot confirm >=2 |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/finansy_prosto.yaml`** (config) — ep95 still body-titles mid chapters; transcripts use «практических шагах», numbered советы, «в новостях коротко» which Dec-1 patterns miss. Metadata-only; no audio change.

**`shows/finansy_prosto.yaml`** (config) — Actual cadence and rss_description are weekly; description still claimed daily — discoverability/honesty metadata fix only.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
These prompt/audio changes could not be applied by the agent (reason under each). Apply them yourself, render/listen, then merge if they sound right.

**`shows/finansy_prosto.yaml`** (config) — Dec-1 digest lever at 800 missed length (10/10 still under 1000w, last-5 median ~637w). Network policy = digest-substrate only. Refine floor 800→950 once; A/B because spoken length/content may change. If this window still misses, operator accept-short vs restructure — do not keep bumping.
_Not applied: breaks_guards — not applied: turns these guards red: tests/test_cost_efficiency_pass.py::TestLengthLeverPolicy::test_finansy_prosto_switched_to_the_digest_lever_
```diff
-   digest_expand_below_target: true
-   min_digest_words: 800
+   digest_expand_below_target: true
+   # Dec 2026 review: 800 shipped Dec 1 and scripts stayed ~600–750w;
+   # one-step substrate raise (still digest-only; podcast_expand stays false).
+   min_digest_words: 950
```

## Deferred (carried forward)
- P0 engine Russian source-scaffold scrub (Источник/Информация/По данным/Согласно <outlet>/Сорс/bare outlet hosts) — code in engine/generator.py script-save path; not show-file editable this pass; highest-yield garble class
- Prompt A/B de-seed by shape + last-N MEMORY: bank/kitchen «Представьте…» scene openers, «под капотом», rote numbered step-stacks — no quotable replacement examples; fp_podcast.txt exact body not in this context
- Prompt A/B: every Коротко beat needs a household-finance hook in sentence one; drop pure tech/geo/corp (ep93 robots/NL charity, ep95 NATO/Estonia, ep87 UVIP)
- Prompt A/B: deep-dive must not re-teach the episode main topic
- Operator A/B: fully localized AI-disclosure wording on Olya (garble «с помощью и синтеза» / Иисинта) — no phonetic respelling / speech-tag injection (landmine #17)
- If min_digest_words 950 still leaves 10/10 scripts under 1000w after a full window: operator product decision (accept ~5–6 min + lower honest min_podcast_words metadata vs restructure segments) — do not re-file podcast expand/word-floor
- Optional later: pure-Cyrillic spoken brand «Нерра РУ» if handle garble persists after source scrub (A/B; no respelling)
- Optional: first-use Russian expansion of RRSP/TFSA/FHSA then short Russian name (A/B; no letter-salad Latin)
- YouTube remains paused (Sep-9); re-enable only with YOUTUBE_REFRESH_TOKEN_RU + retention plan
- Closing-pool advisor disclaimer already on most paths; only chase short closer if advisor line drops after other edits

## Drift-guard status
```
============================= test session starts ==============================
collected 14 items

tests/test_finansy_prosto_quality_pass.py ..............                 [100%]

============================== 14 passed in 0.42s ==============================
```

<sub>tokens: 44443 in / 5147 out</sub>