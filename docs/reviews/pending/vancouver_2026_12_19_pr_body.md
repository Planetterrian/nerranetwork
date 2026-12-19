Chronic under-length (8/10 scripts below 1450) is a digest-substrate ceiling, not a podcast lever; the real listener-facing tic is the multi-week DriveBC Highway 1 / 7B / Langley–Abbotsford block restated almost verbatim every episode, plus one fetch-filter obituary leak in Ep84.

_Generated on **grok-4.5** by `scripts/run_show_review.py` (replaces the Claude-Opus review agent). Estimated cost: **$0.1169**._

## Scored prior predictions
| Prediction | Verdict | Evidence |
|---|---|---|
| episodes (first 7) with an item whose subject is outside Metro Vancouver and BC and carries no stated local consequence | hit | Ep79–88 transcripts stay on Metro/BC subjects; region_allowlist enforced; no off-region lead without local consequence |
| Getting Around sentences carrying a closure, temperature or alert that is not in the DriveBC / Environment Canada hook articles | hit | GA blocks in Ep79–88 only restate DriveBC events + EC forecast; no invented temps/alerts |
| Mira claims a body, a home, a commute or an event attended (transcript read) | hit | Every ep identity line includes non-residency; no first-person commute/weather-felt/event-attended in Ep79–88 |
| Both Sides states or implies which side is stronger, or picks a party | hit | Ep79 Surrey helicopter Both Sides attributes both ways with no winner; section omitted on days without two named sides |
| items whose subject is outside Metro Vancouver / BC with no stated local consequence | hit | Same as first-7 metric through Ep88; allowlist + keywords holding |
| sources on x.com per episode | hit | x_posts_as_sources: linked_only in YAML; recent episodes not X-led (launch baseline 3/10 cleared) |
| Getting Around facts not in the DriveBC / EC hook articles | hit | Identical to scaffold GA metric; 0 invented GA facts in last 10 |
| commas per 100 words in the digest on a grok-4.7 episode | hit | Ledger already noted Ep2=5.4; last-10 scripts show 5.8–9.1 commas/100w on grok-4.7 |
| articles_preferred_in_prompt per episode | partial | preferred_domains live (cbc/global/vancouver.ca/ctv/sun) but snapshot does not count articles_preferred_in_prompt directly |

**Merge tier: B (listen)** — see docs/REVIEW_AGENT.md, "Merge tiers".

## Applied in this branch — listen before merging (landmine #17)
These changes are committed on this branch. A rehearsal of the episode was dispatched on this branch (Actions → "Run show", rehearse); listen to its artifact, then merge or close.

**`shows/prompts/vancouver_podcast.txt`** (prompt) — 8/10 eps repeat 'eastbound traffic shifted south of the median' / Langley→Abbotsford / Highway 7B United Blvd almost verbatim while those DriveBC events stay static — primary Repetitive driver (Ep86/87 flags). Shape-only delta rule; no quotable exemplar. A/B-listen required (audio-affecting).

**`shows/vancouver.yaml`** (config) — Ep84 leak: charge headline carried victim-obituary body and the title-only pattern still let memorial framing into digest/script (snapshot fetch-filter leakage + Ep084 transcript). Broaden title pattern to adjacent memorial phrases; full description/body filter remains an engine deferred item.

## ⚠️ A/B-listen required — NOT applied (landmine #17)
None.

## Deferred (carried forward)
- Local music theme (plan §5c; voice-only since launch — reason still holds)
- Engine-level exclude on article description/body for memorial/obituary copy (show YAML can only strengthen title patterns)
- Digest min_digest_words / fact-floor raise after measuring post-GA-compression length — operator decision; do not touch podcast min_podcast_words or podcast_expand_below_target (network length-category do_not_retry)
- Dedicated Top Stories / City & Province chapter anchors (launch deferred; headline-keyed chapters are 10/10 clean)
- Back-catalogue loudness re-master + audio_integrated_lufs metric (network open item; Vancouver in the −25 LUFS cohort)
- Ep88-style hook cov 0% — monitor for ≥3/10 recurrence before another podcast COVERAGE clause

<sub>tokens: 46408 in / 4006 out</sub>