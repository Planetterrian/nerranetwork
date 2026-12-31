Recent episodes recovered length (ep21–22) but dropped Both Sides for four straight shows, spoke null Progress Watch lines, and earned Repetitive flags from fact-restatement loops—not from missing digest substrate.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1212**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| episodes (first 7) with an item whose subject is outside North America and carries no stated consequence inside it | hit | ep13–19 wider-world items state US/Canada consequence; no bare foreign-domestic leads in transcripts |
| Mira claims a body, a home, a trip or an event witnessed (transcript read) | hit | 0 claims in ep13–22; AI-host disclosure every episode |
| Both Sides states or implies which side is stronger, or picks a party, government or people | hit | When present (ep13–18) both sides given in strongest form; no endorsement |
| Progress Watch carries a promise or announcement of intent instead of a measured result | partial | Measured results on ep14/16/17; but ep15/ep19 spoke null PW instead of a result or omit |
| Across the Region episodes (first 7) carrying an Also Today section on days with >= 8 qualifying articles | hit | Also Today chapters present ep13–18 (and through ep21) |
| episodes with a Lead sourced only to x.com | hit | 0/10 window; x_fetch_enabled false; Leads cite Guardian/Hill/NYT/Global/etc. |
| digest_lints_fired_after_retry non-empty | partial | Lints listed in YAML; snapshot has no per-episode lint-fire telemetry to confirm ≤1/7 |
| desk digest words vs min_digest_words on days with >= 12 full-text articles | miss | No digest word counts in snapshot; scripts ep13–19 at 889–1154 imply pre–Oct14 digest ceiling still binding |
| episodes (first 7) with >= 1 Canadian item when the fetch carried one | hit | Quebec, Alberta, BC, Carney, Globe/CBC items across early episodes (was 0/1 on Ep1) |
| consecutive US-federal Both Sides questions | hit | ep13–17 rotate federal/state/Canada; never three US-federal Both Sides in a row |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/omni_view_north_america_system.txt`** (prompt) — Stops spoken null Progress Watch (ep15/ep19), restores missing Both Sides (ep19–22), and breaks the ep20-style fact-restatement loops that earned Repetitive flags—without touching shared desk prompts or podcast length levers.

**`shows/prompts/omni_view_north_america_podcast.txt`** (prompt) — Mirrors system rules at script generation time so chapter markers and spoken audio regain Both Sides, drop null PW stubs, and stop Lead fact-loops; A/B-listen required.

**`shows/prompts/omni_view_north_america_digest.txt`** (prompt) — Digest is the substrate the podcast reads; ep19–22 lost Both Sides/PW at source. Forcing section presence/omission rules here prevents the script stage from freelancing structure. A/B-listen the spoken episode after merge.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- Port Both Sides-required / null-Progress-Watch-omit / one-fact-once rules into _shared/omni_desk_digest_body.txt and _shared/omni_desk_podcast_body.txt for all five Omni desks
- Re-grade feed list from a runner (check_feeds.py omni_view_north_america) — carried from launch ledger
- Second Nerra Daily edition from the desks — operator decision after audience data
- Desk-specific music theme (shared OmniView bed at launch)
- Any podcast-side min_podcast_words raise or podcast_expand_below_target flip — blocked network-wide; length = digest substrate only
- Further min_digest_words raise — only if scripts regress under 1650 after ep23+ with structural fixes in place

<sub>tokens: 35806 in / 4817 out</sub>