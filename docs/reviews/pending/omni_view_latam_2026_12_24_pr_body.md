LatAm desk is chronically short (9/10 scripts under 1650), and Both Sides plus Progress Watch have vanished from ep21–23 after holding through mid-October—format drift and thin digest substrate, not a podcast-side length lever.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1211**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| episodes (first 7) with an item whose subject is outside Central and South America and carries no stated consequence inside it | partial | ep14–23 mostly keep off-region items consequence-tied; original first-7 digests not in this context window |
| Mira claims a body, a home, a trip or an event witnessed (transcript read) | hit | ep14–23 transcripts: AI-host lines only; no embodied/witness claims |
| Both Sides states or implies which side is stronger, or picks a party, government or people | hit | when Both Sides airs (ep14–18) both frames are attributed; no winner-call found |
| Progress Watch carries a promise or announcement of intent instead of a measured result | partial | ep15/18 use explicit none; ep17 is forward confidence survey; later eps often drop the section |
| Across the Region episodes (first 7) carrying an Also Today section on days with >= 8 qualifying articles | hit | Also Today chapter present in 10/10 of ep14–23 |
| episodes with a Lead sourced only to x.com | hit | spoken Leads cite O Globo, La Nación, El País, Infobae, Folha — not X-only |
| digest_lints_fired_after_retry non-empty | miss | Ep22 generate_digest_structural_retry failed; Ep21 Incoherent; audit last-7 5.6 |
| desk digest words vs min_digest_words on days with >= 12 full-text articles | miss | 9/10 scripts still 858–1478 words despite min_digest_words 1500 + expand |
| Progress Watch carrying a measured result or the explicit one-sentence none | miss | ep21–23: no Progress Watch chapter and no spoken sign-of-progress/none close |
| episode run time | miss | sub-1200-word majority ≈5–7 min at desk wpm; only ep22 is long |
| ES/PT publisher articles in the fetch per episode (elpais, folha, oglobo, lanacion, reforma, infobae domains) | hit | O Globo, La Nación, El País, Infobae, Folha dominate sourcing across ep14–23 |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/omni_view_latam_system.txt`** (prompt) — ep21–23 shipped with no Both Sides and no Progress Watch chapters; ep19 folded Both Sides into the Lead. Per-show system gate restores the launch contract without touching shared desk files or podcast length levers.

**`shows/prompts/omni_view_latam_digest.txt`** (prompt) — Digest is the substrate; recent episodes lost Both Sides/Progress Watch before the podcast stage. Shape-only gate (no quotable example sentence) so the model cannot elect a prompt example as the next tic.

**`shows/prompts/omni_view_latam_podcast.txt`** (prompt) — Podcast stage has been dropping the two segments even when length allows (ep21 869 words with neither). Align spoken structure with chapter markers without adding a word-floor or expand-retry (length category ban).

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- Shared omni_desk_digest_body / omni_desk_podcast_body: hard mandatory Both Sides + Progress Watch headers for all five regional desks
- engine/digest_lint.py: both_sides_missing (section absent) distinct from thin-section lints; progress_watch absent ≠ thin
- Re-run check_feeds.py omni_view_latam from a runner and replace any dead ES/PT URLs
- Operator: public-access vs members_only flip; second Nerra Daily desk edition; desk-specific music theme
- Do not set podcast_expand_below_target true or raise min_podcast_words (network length-prediction miss class)
- Do not add phonetic respellings for ES/PT names (landmine #17)

<sub>tokens: 35701 in / 4108 out</sub>