FP still ships 10/10 under-length scripts, live Russian source-scaffold and broken section chapters across ep85–94, with high fact-free density driving Repetitive/Incoherent flags—propose cost-flag off + chapter-pattern broaden only; length stays an escalated operator product decision.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1140**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| spoken Russian source-scaffold lines in FP _tts.txt (Источник… / Информация размещена\|доступна\|поступила\|опубликована… / Подробности доступны на / История опубликована на / bare outlet hosts in Коротко) | miss | Scrub never shipped; ep85/87/89/93 still speak Информация взята/По данным/Сорс/outlet.com hosts in Коротко |
| FP episodes whose chapters omit Практические советы or Коротко when those segments exist in transcript | miss | ep85/88/92/93 collapses or missing sections; ep86/87/94 body-sentence titles; YAML patterns never broadened |
| podcast_expand_below_target true and expand-retry cost spikes on FP | miss | YAML still true; avg $0.211/ep on ep85–94 window |
| episodes using «а теперь моя любимая часть» OR «Подруга спросила меня вчера» OR «не так уж и сложно, правда?» shapes | partial | Old three-shape cluster largely absent in ep85–94; fixed closer chrome still 8/10 |
| Коротко и ясно items with no household-finance hook in sentence one | miss | ep87 Ontario UVIP; ep93 robots + Newfoundland toy charity; ep92 ECB conference still shipped |
| successor deep-dive/transition tic after de-seed (bank-counter «стоите в банке» / «по шагам» / next cute rhetorical Q) | hit | Bank-counter/kitchen-table scene ep87/88/91/93; под капотом ep85/91; step-stack openers ep87/90 |
| median FP _tts.txt words after operator length decision | miss | n/a-lever-not-shipped: operator never chose; median ~751w ep90–94; 10/10 still under 1000w — not a prompt miss |
| spoken source-scaffold lines («Сорс …» / «Source …») in _tts.txt | miss | ep87 still speaks «Сорс – калькинный точка ЦА»; Russian equivalents remain network-open |
| source_integrity_claims median | miss | No integrity-claims metric in snapshot; cannot confirm ≥2 — treat as unscored/pending infrastructure not a show hit |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/finansy_prosto.yaml`** (config) — Cost-only: FP is last podcast-expand holdout; network policy forbids podcast-side length levers; flag burns money without clearing 1000w. NOT a length claim — length stays escalated operator digest-floor / accept-short / restructure decision.

**`shows/finansy_prosto.yaml`** (config) — ep85–94 still omit or mis-title Практические/Коротко because body uses «практическим шагам» / «Практически шаг» / «коротко о других новостях» which current regex misses. Metadata-only chapter fix; no audio change.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- OPERATOR PRODUCT DECISION on length (escalated Sep-14 — identical digest-side lever proposed Aug-6 and Sep-7, never merged; June-16 digest-depth miss; ep85–94 still 10/10 <1000w, median ~751w): (A) ship min_digest_words ~950 + digest expand-below-target with podcast_expand false, or (B) accept ~5–6 min product and lower honest floor/metadata, or (C) restructure segments. Do not re-file podcast word-floor/expand/«пиши длиннее».

## Drift-guard status
```
============================= test session starts ==============================
collected 14 items

tests/test_finansy_prosto_quality_pass.py ..............                 [100%]

============================== 14 passed in 0.66s ==============================
```

<sub>tokens: 42778 in / 4733 out</sub>