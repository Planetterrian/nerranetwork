# Fact-check of the Dec 1-7 2026 English episodes

121 published episodes across 21 English shows, about 1,900 spoken claims checked against each episode's own digest, sources, claims ledger and the web, with every piece of arithmetic recomputed. Per-show reports with the quoted sentence, evidence and cause for each error are in the project's shared folder (`factcheck-2026-12-08/shows/`); the checkers' brief is `factcheck_2026_12_08_method.md`.

**Result: 47 HIGH, 122 MED, 105 LOW errors.** HIGH means a wrong fact a listener would repeat (wrong person, number, date or direction). Roughly one HIGH error every two and a half episodes. The web-fetch budget shared by the checkers ran out partway, so many checks used search results and the episodes' own records; claims that could not be settled were listed as unverifiable (about 170), never counted as errors.

| Show | HIGH | MED | LOW |
|---|---|---|---|
| Unintended Consequences | 8 | 9 | 5 |
| Modern Investing Techniques | 6 | 14 | 8 |
| Planetterrian Daily | 5 | 11 | 6 |
| SpaceX Daily | 4 | 12 | 10 |
| First Principles Daily | 4 | 6 | 8 |
| Omni View | 3 | 6 | 5 |
| Prediction Markets Daily | 3 | 3 | 4 |
| Fascinating Frontiers | 2 | 11 | 7 |
| Tesla Shorts Time | 2 | 8 | 4 |
| MAG 7 Daily | 2 | 4 | 5 |
| Models & Agents | 2 | 5 | 8 |
| Models & Agents for Beginners | 2 | 7 | 8 |
| Omni View Top World | 1 | 5 | 4 |
| Vancouver Daily News | 1 | 6 | 4 |
| AI Chips & Data Centres | 1 | 5 | 8 |
| Offshore North | 1 | 1 | 2 |
| DP Pod, Env Intel, Peptides, Longevity, Collingwood | 0 | 9 | 9 |

## The worst errors

- **Modern Investing, every episode:** the full-history P&L added the two covered calls at contract size to $1,000 share positions. Dec 1 aired a loss of $708 when the record was a gain of about $98; Dec 5-7 aired +$1,033 for about +$410. A code bug, fixed.
- **Offshore North, every episode since launch:** "the first Canadian to sail alone, non-stop, around the world". Bert terHart did that in 2019-20. The goal is the first Canadian to finish the Vendée Globe. It came from the prompt and the show description; fixed, and the published pages pick it up on the next rebuild.
- **Unintended Consequences:** the central "consequence" was unsourced and made to fit the format in three of seven episodes (rye loans, the 1906 food act "banning" borax, a French "grafting mandate" that never existed).
- **First Principles:** the headline ratio was wrong in two episodes (steel "three to five times" when the cited model gives about 1.25; floating wind 40-50 when its own numbers give 44-68), plus an invented 2,000 t steel figure.
- **Prediction Markets:** two Ninth Circuit rulings against Kalshi aired as "on Kalshi's side".
- **Omni View:** "since 2014, no Muslim minister and no Muslim MP" (false) on two days; a "40-vote" margin between totals 56 apart.
- **SpaceX:** a ground propellant tank presented as Super Heavy hardware for a whole deep dive; a "fourth-root" radiator law that is wrong by a factor of eight; one launch reported twice as two launches.
- **Planetterrian:** a Yale study reported as reproducing anti-ageing effects "without calorie cuts" when its human arm was calorie restriction.
- **Models & Agents (both shows):** the smooth 4D Poincaré conjecture called an open Millennium Prize problem; GPT-6.2 Cyber "shipping" when it was "coming soon"; "OpenAI just turned four" (ChatGPT did).

## The patterns behind them

1. **Quotas and fixed slots make the model invent.** "Carry at least five numbers" (SpaceX deep dive, Tesla essay), "at least four numbers" (Models & Agents teardown), fixed sentence slots for thin sources, "exact try-this steps" for every item (Beginners), "a dated example" and "name the pricing tier" (Modern Investing), "estimate" raw-material inputs (First Principles), "expand with names, dates and numbers" (Unintended Consequences). When the source has no such figure, the model supplies one. This was the largest single cause, about a quarter of HIGH errors. The deep-dive analogy cause found on Fascinating Frontiers in November has moved: Fascinating Frontiers' scale comparisons are now all correct, but the same pressure shows up wherever a prompt still demands a quantity.
2. **Day words are not anchored to the episode date.** "Today/tonight" copied from X posts made the day before, "tomorrow" for a launch the same morning, "yesterday" for a Friday story on a Sunday, a forecast for last night read as "tonight", and MAG 7's script prompt had no date at all. About 25 errors on 10 shows.
3. **The Sunday week-in-review is built from one-line hooks.** It fused separate stories, repeated claims later events had overturned, upgraded teases to "confirmed" and mislabelled days on six shows.
4. **Compression drops qualifiers.** "Up to", "nearly", "possible", "in mice", "the state's" and "most likely" fall off in the hook and in one-line items, and a source's domain becomes a journal ("published in Cell" for a press page).
5. **Arithmetic on approximate figures.** Long-hand arithmetic is right when the inputs are exact; it goes wrong when the narrative retry tells the model to "walk the arithmetic out loud" over "more than two-thirds" or a ratio range, so it invents inputs to make the sum fit.
6. **The claims ledger passes more than it checks.** Many "verified" entries rest on a headline or on a quote that lacks the claimed number; the hook's causal claim and the context paragraphs are rarely in the ledger; flag mode ships flagged claims (by design). Not changed in this pass.
7. **Shows contradict themselves across days** (a figure right on Saturday, wrong on Monday; Nepal's toll; game numbers). Nothing compares today's facts with the show's own past week. Not changed in this pass.

## What the draft PR changes

- Modern Investing: the history P&L puts every trade on the $1,000 basis; open option positions are described with the option rules from the trade record; source-free slots are filled only from what an article states.
- Prompts: the number quotas are removed on SpaceX, Tesla and Models & Agents; Beginners loses its quotable autocomplete seed and its forced try-this steps; Planetterrian names a journal only when the source does and keeps hedges; First Principles computes the ratio from sourced inputs; Unintended Consequences states only consequences a source states; Omni View, AI Chips, Fascinating Frontiers, Prediction Markets, DP Pod, Env Intel and Vancouver get shape rules for the specific failures above.
- Code: the Sunday recap reads each day's stories with the weekday and date; X posts carry their own date beside the text; past forecast periods are dropped; Polymarket's daily move matches the displayed price; Tesla's flat-day percent no longer says "zero percent"; the narrative retry does arithmetic only on exact figures.

## Left for later

A ledger status for headline-only quotes, covering the hook's causal claim and context paragraphs in the ledger, a cross-episode consistency check for figures and dates, an FPD ratio lint, and a same-launch-twice guard on SpaceX. Each is a larger change worth its own pass.

## The week before (Nov 24-30): the causes hold

The same check on 120 episodes from Nov 24-30 found **33 HIGH, 109 MED and 101 LOW errors**. The three main causes recur: fixed slots and quotas filled from memory (the largest group again), day words not anchored to the episode date (MAG 7, Top World, SpaceX, Prediction Markets), and the Sunday recap re-reading hooks. Fascinating Frontiers, Models & Agents and Beginners had no day-word errors that week.

New causes found in that week, now fixed in the same PR:
- **Prediction Markets, Friday Week's Board (code):** the matcher treated "Democratic 2028 nominee" and "Republican 2028 nominee" as the same market, so Vance's Republican price aired as leading the Democratic race. It also missed "vs"/"versus" and read nested date buckets as a leadership change. Markets now match by their own id first.
- **Modern Investing:** a forced daily "what's priced in" line invented a Bank of Canada cut, then a hold, then easing, after the Bank had raised rates. The 14-day callback invented lessons that contradicted the trade's own alpha. Both now come from sources and the trade record.
- **Models & Agents "On the Horizon":** a fixed three-to-four forecast slot produced about 11 invented dates or forecasts. Each bullet now needs a source.
- **Offshore North tracker (code):** the newest position was always called a berth, so a boat at sea off Morocco was reported as arrived.
- **Unit expansion (code):** "km" after any word became "kilometers", which garbled a First Nation's name on Vancouver. Units now expand only after a quantity (⚠️ AUDIO).
- **AI Chips calendar (code):** a stamp-stripping regex deleted the dates from dated calendar bullets in the written digest on 10 episodes since Oct 1. The spoken script was unaffected.
