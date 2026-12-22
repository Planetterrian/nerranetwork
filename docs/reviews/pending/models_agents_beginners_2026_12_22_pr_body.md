Nov 15 fact-free and hook-phonetics fixes never shipped: script fact-free median still ~70% with REPETITIVE audits on Ep262/264, stale SOTA/LoRA/ONNX phonetics remain in the hook, and 4/10 scripts sit under the 1000-word floor after the Dec 7 digest-floor cut—while Closing/identity and prior tic bans hold at 10/10.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1132**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| script fact-free sentence share median, last 10 (density audit) | miss | median ≈70% on ep256–265 (51–84%); Nov 15 one-analogy prompt never shipped; Ep262/264 flagged REPETITIVE |
| hook phonetic jargon entries (SOTA/LoRA/ONNX/GGUF class) in pronunciation_overrides | miss | still in shows/hooks/models_agents_beginners.py: so-tah/laura/cue-laura/gee-guff/onyx/vee-ram |
| episodes with Closing chapter + identity line near open (last 10) | hit | 10/10 chapters_ep256–265 have Welcome+Closing; 10/10 transcripts speak identity line after hook |
| "okay now for my favorite part" / "stops feeling like magic" / "Here's something that…change" (last 10) | hit | 0/10 in ep256–265 Whisper transcripts |
| median _tts.txt words vs min_podcast_words 1000 (last 10) | partial | median ≈1051 clears floor but 4/10 under 1000 (ep257/260/261/263) after Dec 7 min_digest_words 750 cut |

**Merge tier: A (record)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
None.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
These prompt/audio changes could not be applied by the agent (reason under each). Apply them yourself, render/listen, then merge if they sound right.

**`shows/hooks/models_agents_beginners.py`** (code) — Nov 15 prediction miss: stale Fish-era phonetics still in hook despite docstring letter-spell-only policy. Remove-only align with sister M&A; keep AI/GPT expansions and foreign names. A/B-listen one episode.
_Not applied: not_allowed — outside the agent's allowlist (its own show's prompts and YAML)_
```diff
-             # Acronyms that need a phonetic / letter hint on the voice
-             "SOTA": "so-tah",
-             "LoRA": "laura",
-             "LoRAs": "lauras",
-             "QLoRA": "cue-laura",
-             "GGUF": "gee-guff",
-             "ONNX": "onyx",
-             "VRAM": "vee-ram",
-             "FP16": "F P sixteen",
+             # Letter-spell / version expansions only. Fish-era jargon phonetics
+             # (SOTA/LoRA/ONNX/GGUF/VRAM → so-tah/laura/onyx/…) removed Nov/Dec 2026
+             # review: landmine #17 forbids phonetics on the Grok custom voice; beginner
+             # show rejects that jargon anyway. Keep FP/INT and benchmark letter-spells.
+             "FP16": "F P sixteen",
```

## Deferred (carried forward)
- Podcast prompt: one-analogy-per-beat + every body sentence carries a fresh digest fact/name/date/try-step; ban stacked spectator metaphors and ban reading digest section labels aloud (P1.1 — needs exact mab_podcast.txt snippet; not in this context bundle)
- Operator decision: raise min_digest_words / licensed-knowledge floors if longer beginner eps wanted, OR formally accept thin-day ~800–1100 word eps under Dec 7 policy — never podcast_expand_below_target or prompt word-pressure (network do_not_retry; multiple prior misses)
- Network digest-driven / position-aware chapter titles (long-term lever; scrubber clean this window)
- Try this items ineligible unless tool NAMED in source (July 2; intermittent)
- Quick Bits ≤3 sentences / every sentence a new fact (July 2 A/B, not applied)
- Analogy-stem variety (think of it like / picture / the way you / this one's a bit tricky) only if one stem >6/10 next window — shape ban, no replacement seed
- NVIDIA identity override in MAB hook vs network pronunciation_map — listen-test only
- MAB hook full align with sister M&A beyond jargon-phonetics removal (letter-spell policy already in docstring)

<sub>tokens: 44864 in / 3906 out</sub>