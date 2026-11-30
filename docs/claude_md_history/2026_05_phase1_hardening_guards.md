# Phase 1 hardening guards (May 2026)

Moved verbatim from CLAUDE.md on 2026-11-30 (size cap).

**Phase 1 hardening guards (May 2026):** the network-evolution roadmap's first
phase added safety nets that the `run-show.yml` smoke step now runs on every
episode:

- `tests/test_generator.py` — the LLM-call path (`load_prompt` incl. the new
  shared-snippet include mechanism, `_call_grok` request/response shaping,
  refusal detection, fallback-model resolution). Catches a breaking Grok
  request/response change without spending credits.
- `tests/test_show_memory.py` — pins `engine.tesla_memory`'s load/save/build
  contract (and the first-run copy-isolation fix) *before* Phase 3 generalizes
  it to other shows via `engine/show_memory.py`.
- `tests/test_prompt_fidelity.py` — every show's prompts exist, are non-empty,
  and render without a malformed-brace crash.
- `tests/test_episode_validity.py` — (Run Tests only since Oct 18 2026; never the per-show smoke step) the latest committed digest per show meets
  a conservative word floor and isn't a refusal.
- `tests/test_pipeline_safety.py` — the three safety scripts below.

