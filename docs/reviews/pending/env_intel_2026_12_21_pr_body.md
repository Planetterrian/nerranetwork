Four of the last ten episodes still ship without a Closing chapter, malformed story-headline chapter titles dominate the TOC, Nerra→Narin/Naren garble and spoken absence-of-section lines remain in recent audio, and chronic under-length stays an escalated digest-substrate operator decision—not a podcast-side re-file.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1591**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| transcripts containing spoken absence-of-section lines ('No qualifying…' / 'No specific upcoming deadlines…'), last 10 | miss | ep77 EN still speaks empty Industry/Deep Dive/comment-period/week-ahead absence lines despite absence_sentence_filter: true |
| episodes whose LAST chapter is Closing, last 10 | miss | only 6/10 clean; ep74/79/80/82 end on Deep Dive, flood headline, Action Items, Also Today |
| chapters_ep*.json titles outside known section-title set (no sentence fragments, story headlines, or digest-heading parentheticals), last 10 | miss | ep73–82 still ship story headlines, Practice Spotlight/Compliance Brief H2s, COP17 and cold-open fragments |
| Whisper garble of Nerra/Narin/Narrow in closing promo, last 10 | miss | ep76–79 closings still Narin/Naren/narenetwork; hook still skip_acronyms only |
| transcripts with first-person deep-dive career claims ('mistake I see most often' / 'the common mistake is' / 'experienced assessors' as host voice), last 10 | partial | verbatim career-claim openers cleared in ep76–82 EN; ep77 instead narrates an empty deep-dive slot |
| successor deep-dive opener tic prediction (sixth-generation watch) | partial | career-claim frame receded; empty-slot narration (ep77) is the live failure mode to MEMORY-ban if it spreads |
| episodes below min_podcast_words:900 among ep62+ (carry; lever-gated) | miss | scored n/a against unshipped levers per rule, but measurable floor is 7/10 under in ep73–82 — operator escalation still open |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/env_intel.yaml`** (config) — Metadata-only. ep79/80/82 lose Closing while body/story titles win; ep74 leaks Compliance Brief digest H2; Lead/Regulatory lack digest_section fallback. Closing-first order untouched. Tomorrow Teaser gains the live 'next briefing' cadence so teaser still titles when present.

**`shows/env_intel.yaml`** (config) — Stops story-headline and bare-practice collisions (ep68/74/76/78 class); Practice Spotlight gets a clean title; Action/Week Ahead gain digest_section so thin days still map. Closing-first order and Deep Dive digest_section untouched.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
These prompt/audio changes could not be applied by the agent (reason under each). Apply them yourself, render/listen, then merge if they sound right.

**`shows/prompts/env_intel_podcast.txt`** (prompt) — Locks ep77 absence-of-section lines and residual career-claim shapes still reachable by the podcast stage despite YAML filters. De-seed by shape + verbatim ban; no quotable replacement (do_not_retry). A/B-listen required (landmine #17).
_Not applied: breaks_guards — not applied: turns these guards red: tests/test_env_intel_quality_pass.py::TestChapterPositionalAnchors::test_industry_pattern_excludes_closing_your_practice_
```diff
- NEVER INCLUDE (these will be read aloud by TTS and sound terrible):
- - URLs or links of any kind (e.g. https://..., Source: ..., [link])
- - Exact timestamps or datelines (e.g. "22 February, 2026, 11:30 AM PST")
- - Source attribution lines (e.g. "Source: EPA" on its own line)
- - Production notes, editor comments, or metadata (e.g. "[Note: ...]", "Word count:")
- - Emoji characters or unicode symbols
- - Markdown formatting (** bold **, ### headers, bullet markers)
- - Pet names for the audience (e.g. "buddy", "pal", "bro", "friend", "folks", "gang") — use "you" or "listeners"
- Instead: cite sources naturally ("the Alberta government announced", "according to Nature Climate Change", "Ottawa's latest gazette notice"), use natural dates ("today", "yesterday", "earlier this week").
+ NEVER INCLUDE (these will be read aloud by TTS and sound terrible):
+ - URLs or links of any kind (e.g. https://..., Source: ..., [link])
+ - Exact timestamps or datelines (e.g. "22 February, 2026, 11:30 AM PST")
+ - Source attribution lines (e.g. "Source: EPA" on its own line)
+ - Production notes, editor comments, or metadata (e.g. "[Note: ...]", "Word count:")
+ - Emoji characters or unicode symbols
+ - Markdown formatting (** bold **, ### headers, bullet markers)
+ - Pet names for the audience (e.g. "buddy", "pal", "bro", "friend", "folks", "gang") — use "you" or "listeners"
+ - Absence-of-section narration: any sentence whose only job is to say a section, feed, filter, or document class is empty (shapes like "no qualifying … appeared", "the … slot is empty", "no article supplies a full-text document", "no comment period is identified in today's sources"). If the briefing omitted a section, skip it in the script — do not describe the omission.
+ - First-person practice career claims (shapes like "the mistake I see most often", "in my experience on sites", "clients call me") — authority is the regulation or guidance document and its section numbers only.
+ Instead: cite sources naturally ("the Alberta government announced", "according to Nature Climate Change", "Ottawa's latest gazette notice"), use natural dates ("today", "yesterday", "earlier this week"). When a section is missing from the briefing, flow to the next section that has facts.
```

**`shows/prompts/env_intel_digest.txt`** (prompt) — Digest is the seed surface for ep77-class empty-slot narration the podcast echoes. Aligns omit-not-narrate with Nov-3 sourced-deep-dive lint; no quotable replacement opener. A/B-listen required.
_Not applied: breaks_guards — not applied: turns these guards red: tests/test_env_intel_quality_pass.py::TestChapterPositionalAnchors::test_industry_pattern_excludes_closing_your_practice_
```diff
- This ensures every episode delivers actionable intelligence even on quiet news days. NEVER produce an empty or thin briefing — and never fill one with what did not happen: a section with no qualifying item is LEFT OUT, heading and all, never written as a line saying nothing qualified, and the episode never describes its own sources, filters or selection criteria. The Compliance Brief is still required in this format, built from the Regulatory Calendar; the Deep Dive is the lead. On these days the HOOK must still lead with a concrete forward-looking item (nearest deadline, consultation close, effective date, or the deep-dive topic) — never a sentence announcing that nothing happened. AND: one story may anchor AT MOST TWO sections of the briefing. On thin days recent episodes told the SAME story in the hook, the Compliance Brief, the lead story, and the action item (one certificate story appeared six times in a single episode) — a listener hears that as a single item stretched to fill the show. When content is thin, diversify with the forward calendar, a second jurisdiction, or the deep-dive topic instead of re-telling the one story.
+ This ensures every episode delivers actionable intelligence even on quiet news days. NEVER produce an empty or thin briefing — and never fill one with what did not happen: a section with no qualifying item is LEFT OUT, heading and all, never written as a line saying nothing qualified, and the episode never describes its own sources, filters or selection criteria. Do not write placeholder sentences about empty Industry, Science, Deep Dive, or Week Ahead slots (shapes like "no qualifying announcements appeared", "no full-text document was available", "no deadlines identified in today's sources") — omit the heading entirely. The Compliance Brief is still required in this format, built from the Regulatory Calendar; the Deep Dive is the lead only when a regulation or guidance document was actually read in full in this run — otherwise omit Deep Dive rather than narrating why it is missing. On these days the HOOK must still lead with a concrete forward-looking item (nearest deadline, consultation close, effective date, or the deep-dive topic) — never a sentence announcing that nothing happened. AND: one story may anchor AT MOST TWO sections of the briefing. On thin days recent episodes told the SAME story in the hook, the Compliance Brief, the lead story, and the action item (one certificate story appeared six times in a single episode) — a listener hears that as a single item stretched to fill the show. When content is thin, diversify with the forward calendar, a second jurisdiction, or a Practice Spotlight built from standing obligations — not by re-telling the one story or describing empty sections.
```

## Code/metadata-only proposals (no A/B needed)
- **`shows/hooks/env_intel.py`** (code): Highest-yield garble class (~100% hit historically). Narin/Naren ships in ep76–79 closings because prior hook extensions never applied. Code-only channel; operator confirms pronunciation module key shape — listed for operator apply (not auto-applied to non-prompt paths without review).

## Deferred (carried forward)
- ESCALATE operator decision (Sep-21 + Nov-10 + this pass; repeated post-lever misses): raise min_digest_words further and/or licensed-knowledge section floors for Regulatory Calendar + Practice Spotlight on thin Mondays and/or verify Dec-1 primary feeds actually fill the week — do NOT re-file podcast-side length levers
- Digest-driven / position-aware mid-section chapter titles (shared engine; carried since 2026-06-10) — local marker tighten this pass is a patch only
- Numbers/dates spell-out drift (PM 2.5 comma pause; phase one slash two; digit dates) — landmine #17; A/B before any repair layer; never phonetic injection
- engine/absence_sentences.py paraphrase coverage for 'slot is empty' / 'no article supplies' shapes — code; lint must be true of shipped _tts.txt (Oct 2026 rule); re-run committed replay before widen
- engine/host_experience.py further widen — only with committed replay; ep76–82 career-claims partially cleared
- French-language / QC-SK-Atlantic source coverage gap vs Phase-4 web_search_queries promise (operator/editorial); multilingual FR currently disabled
- OP3 absolute reach (first-week median=2) + YouTube paused — distribution/discoverability operator review, not a prompt change
- Thin-news blog <title> intelligence re-score — HOOK-level absence banned since June-11; residual is section-level absence (P0 this pass)
- Digest-verbatim / fact-free density thresholds — not predictions (Sep 2026 meta-review); monitor only after omit-not-narrate ships

## Drift-guard status
```
=========== test session starts ==============================
collected 23 items

tests/test_env_intel_quality_pass.py ...F...................             [100%]

=================================== FAILURES ===================================
_ TestChapterPositionalAnchors.test_industry_pattern_excludes_closing_your_practice _
tests/test_env_intel_quality_pass.py:101: in test_industry_pattern_excludes_closing_your_practice
    assert regex.search("in practice this changes site closure criteria")
E   AssertionError: assert None
E    +  where None = <built-in method search of re.Pattern object at 0x55b58b7ea940>('in practice this changes site closure criteria')
E    +    where <built-in method search of re.Pattern object at 0x55b58b7ea940> = re.compile('\\bindustry (?:and|&) practice\\b|\\bon the (?:industry|practice) side\\b', re.IGNORECASE).search
=========================== short test summary info ============================
FAILED tests/test_env_intel_quality_pass.py::TestChapterPositionalAnchors::test_industry_pattern_excludes_closing_your_practice - AssertionError: assert None
 +  where None = <built-in method search of re.Pattern object at 0x55b58b7ea940>('in practice this changes site closure criteria')
 +    where <built-in method search of re.Pattern object at 0x55b58b7ea940> = re.compile('\\bindustry (?:and|&) practice\\b|\\bon the (?:industry|practice) side\\b', re.IGNORECASE).search
========================= 1 failed, 22 passed in 0.72s =========================
```

<sub>tokens: 55981 in / 7859 out</sub>