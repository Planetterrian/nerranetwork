# Flagship review against the news — Fri Dec 4 2026

Shows: SpaceX Daily Ep182 and Tesla Shorts Time Ep685 (`engine.brand.FLAGSHIP_SHOW_SLUGS`).
Method: each script and digest read against (a) every article the run fetched
(story catalog, `catalog_articles`), (b) the run logs (Actions jobs
`run (spacex)` 47318935556 and `run (tesla)` 47319709923), and (c) a fresh
web search of Dec 3-4 news.

## The day's news

Tesla held its 2026 annual meeting at Giga Texas on Thursday Dec 3. The chair,
Robyn Denholm, told shareholders the company is exploring a merger with
SpaceX and has not reached an agreement ("we cannot guarantee that we will");
the same evening CNBC reported both companies' committees aim to announce a
deal by Christmas. The WSJ had reported on Nov 30 that the companies hoped to
agree a deal by Thursday, so "Thursday came and went with no deal" was the
development. Other news from the meeting: the Fremont Optimus line is
commissioned for 1M a year, a few Cybercabs go on sale in December ($29,990
to select customers), Cybercab Miami on Dec 10, FSD approvals hoped for in the
EU and China this month, Terafab's first test chip around June 2027, a 100 GW
US solar factory, AI4.5 cancelled, the Cybertruck line still running.
For SpaceX: the merger, the Boca Chica State Park sale revived by Texas Parks
and Wildlife with SpaceX's first public statement (briefing Dec 11), Falcon 9
launching MDA's CHORUS radar satellites from the Cape on Friday morning, and
OpenAI's new deal with SpaceX restoring model access for Cursor/Grok Build.

## Determination

Neither flagship told the day's biggest story. Both would have, had the
model seen it the right way; the misses are pipeline selection, not sourcing.
The writing itself is better than a month ago on Tesla and worse than usual on
SpaceX.

### Tesla Ep685 (1,029 words, 14 items) — good writing, wrong lead

- **Missed the merger news.** 21 merger articles were fetched (CNBC x3,
  Reuters, Bloomberg x2, UPI, The Verge, TeslaNorth...). Only two reached the
  prompt (The Cool Down's "20% premium", CNBC's CLSA video) and both carried a
  recurrence note saying the story "may be" the one covered Nov 30 or Oct 27.
- **Why the wires were cut:** every feed article has `relevance_score` 0.0,
  so run_show's 60-article cap (step 5e) sorts by date and keeps the newest.
  108 fetched, 42 dated Dec 4 plus X posts and preferred domains filled the
  cap, and 55 of the 65 Dec-3 articles were cut — exactly the original
  reporting of an evening event. Next-day rewrites (The Cool Down, Digg, 36Kr)
  survived instead.
- **Lead:** UK November registrations (Model 3 top seller). True and sourced,
  but a modest story on the day of the shareholder meeting.
- **Filler that took the cut's places:** a homeowner's dead solar panels (The
  Cool Down), Groktimus playing Diablo (Digg, dated Dec 1), used-Cybertruck
  days on market (The Cool Down).
- **Factual:** the First Principles segment says capital is being freed "by
  winding down Cybertruck production". At the meeting Musk said the line is
  still running and left the door open (Electrek, MLQ, both fetched, both cut
  by the cap). Stated as settled when the news that morning said otherwise.
- **Ordering:** the Fremont race-discrimination ruling (uncapped damages)
  airs last, after a park-land story that belongs to SpaceX.
- **Holding:** no digest expansion, no script retry, 0 duplicate sentences,
  in-sentence attribution, one closing ask, price present. The price line
  reads "up seventeen cents, or zero percent".

### SpaceX Ep182 (1,358 words, 3 items) — thinnest episode in 25

- **Three stories from 41 articles.** Prompt asks for 8-10 Top News items;
  the 24 prior episodes averaged ~7. No AI & Compute section at all, no Also
  Today. `prompt_articles_reported_pct` 9.8, lowest in the window.
- **Missed, all in the prompt:** Tesla-SpaceX merger (The Tech Buzz, Barron's),
  the Boca Chica park sale and SpaceX's statement (Texas Monthly, Reuters,
  @SpaceX — Tesla's show told it, SpaceX's did not), the MDA CHORUS launch
  that morning, OpenAI-SpaceX/Cursor deal, Colossus 2 grid connection, xAI
  renting idle GPUs, Roman on Falcon Heavy.
- **Why:** 29 of 41 articles carried "a story that may be this one was
  covered" notes, several of them false matches (the 1,000-satellite de-orbit
  matched Russia's rival constellation; the CHORUS launch matched a sonic-boom
  item "on 20 recent days"; Boca Chica matched an Oct 20 item). And the prompt
  routes investor/business stories to Market Watch unless "the day's single
  biggest story genuinely IS a market story" — the merger went nowhere.
- **Factual:** "SpaceX will de-orbit one thousand Starlink satellites to
  comply with updated safety regulations... new orbital debris mitigation
  requirements". The source (indiantelevision.com) says SpaceX tightened its
  OWN rule (continuous ground contact) and names no regulator; the plan was
  announced Dec 1. The deep dive then builds on "the tighter post-mission
  lifetime cap".
- **Padding:** the digest was 506 words, expanded to 876; the script was 685,
  under the publication-floor threshold, and the re-roll doubled it to 1,335.
  The extra length is a deep dive on the hook's own story (the Dec 1 rule
  forbids it; SpaceX carries only the measure lint) told as a glossary:
  "Gigabay is the factory", "Propellant-load is filling the tanks", every
  claim stated twice ("A hold on heat-shield work on one ship does not freeze
  the other vehicle. An engine installation delay on one booster does not
  freeze the other booster."). `script_fact_free_pct` 85.6.
- **Repetition:** the Counterpoint re-tells the India item; Community Buzz
  re-tells Top News item 1; sourcing narration ("A YouTube report shows",
  "On X,", "in Indian Television's account") is the network review's P0-1 shape.
- **Holding:** price and closing present (Nov 24 hook-timeout fix), one
  closing ask, -16.4 LUFS, spoken-text gate pass.

## Ranked recommendations

1. **Shipped (draft PR):** the wire desks (cnbc, reuters, bloomberg, wsj, ap)
   join both flagships' `preferred_domains`, so the cap keeps them; wire ticker,
   "latest" and profile hubs are excluded network-wide. Rehearsed on Tesla.
2. **Decision — rank the cap by story breadth, every news show.** The cap is a
   recency sort. Proposal: cluster the full candidate pool before the cap and
   guarantee the two best members of any story at least three outlets carry.
   Generalises (1); changes selection network-wide, so rehearse three shows.
3. **Decision — recurrence notes that say "update" only when it is the same
   story.** 60-71% of flagship prompt articles carried notes today; the Dec 1
   lake review measured ~40% precision. Proposal: a note needs a shared named
   entity outside the show's furniture, and an article dated after the matched
   item that names a new event (vote, ruling, deal deadline, launch) is told.
   Measure precision on 14 days of replay before shipping.
4. **Decision (SpaceX brief) — corporate control is Top News.** A merger,
   acquisition, land deal or licence that changes what SpaceX owns or may do is
   Top News, never Market Watch. Rehearse before merge (landmine #17).
5. **Decision (SpaceX) — `deep_dive_distinct` firing form**, as Tesla took on
   Nov 11 (regen ~$0.03, ~3 min), and a thin-selection lint: under five Top
   News items from 30+ prompt articles rides the existing structural regen.
6. **Small:** the price line says "flat" under 0.05%; SpaceX's "Idiot Index"
   becomes "First Principles Ratio" if Patrick wants the FPD rename everywhere.

## Built the same day (round two)

Patrick asked for the fixes. Recommendations 2 to 6 are in the same PR:

- **The cap ranks by breadth** (`engine/story_breadth.py`, on by default for
  every show; `story_breadth: false` is a no-op). The fetched pool is
  clustered on titles before the entity dedup; the two best members of any
  story three outlets carry get a bonus and a listing tag. On the Dec 4 Tesla
  pool the broad stories are the shareholder meeting and the "no merger deal
  yet" reports (UPI, Reuters, CNBC), with no false join.
- **Recurrence notes need a rare shared subject** (`engine/story_recurrence.py`):
  on a window of 30 or more headlines a match needs 2.0 of inverse-frequency
  weight. Replay on the Dec 4 Tesla prompt: 48 notes become 13. An article
  three outlets carry today gets a RUNNING-STORY note that says tell today's
  development as a full item.
- **Lints** (`engine/digest_lint.py`): `broad_story_told` fires on both
  flagships and names the untold headline; eight other news shows carry the
  measure form for a week of readings. SpaceX also takes `thin_selection`
  (under five items from 30 or more articles; 1 of the last 14 digests) and
  the firing `deep_dive_distinct` (6 of the last 21).
- **SpaceX brief**: ownership and deal news is its own Top News item; only
  investor minutiae go to Market Watch; a different story beats a longer one.
- **Tesla price line**: a move that rounds to 0.0% is "essentially flat".

Not done: the "Idiot Index" rename on SpaceX (Patrick's call). Register
`flagship-story-selection-2026-12-04`, readout Dec 18.

## What this does not claim

The CHORUS launch happened ~55 minutes after the 12:00 UTC release, so the
episode could only preview it. Stock closes were not independently checked.
