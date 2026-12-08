# Fact-check brief (Dec 1-7 2026 episodes, Nerra Network)

Repo: /home/user/nerranetwork (read-only for you: DO NOT edit, commit or push anything there).
Your output file: /home/user/factcheck/<show_slug>.md (write ONLY that file).

## Files per episode (in digests/<show_dir>/, date stamp 20261201..20261207)
- `*_tts.txt`  = the script that was SPOKEN (primary target; this is what listeners heard)
- `*.md`       = the digest (written news items with `Source:` URLs) — the episode's own sources
- `*_claims.json` = the claims ledger: each entry has claim, episode_span, source_url, supporting_quote, status
- `*_reader.txt` = web/blog prose. Ignore `.fr`/`.ru`/`.zh` files.
Prompts that produced them: shows/prompts/<slug>_{system,digest,podcast,episode}.txt and shows/prompts/_shared/; show config shows/<slug>.yaml.

## Task
For EVERY episode of your show(s) dated Dec 1-7 2026, check the factual claims in the spoken script: numbers, dates and
weekdays, relative days ("yesterday", "last Tuesday"), names and titles of people, company/agency attributions, who-said-what,
places, units/conversions, and any arithmetic the script performs (percentages, differences, ratios, "X times bigger", scale
analogies). Prioritise claims a listener would repeat. Aim to check at least 10-15 concrete claims per episode.

How:
1. Compare each script claim to the digest item and its Source URL, and to the claims ledger's supporting_quote. Note drift between
   source and script (e.g. "objects" became "stars", "up to" dropped, million vs billion, wrong year, wrong person).
2. Fetch the source URL with WebFetch where the ledger/digest is not conclusive (many sources fetch fine; if a fetch fails, try
   WebSearch). Use WebSearch for claims with no source (background facts, history, "first ever", records, analogies).
3. Recompute every piece of arithmetic yourself.
4. Episode dates: the episode date is in the filename; a "today"/"yesterday"/weekday statement must agree with that date
   (Dec 1 2026 = Tuesday, Dec 2 = Wed, Dec 3 = Thu, Dec 4 = Fri, Dec 5 = Sat, Dec 6 = Sun, Dec 7 = Mon).
Your knowledge cutoff is earlier than these episodes: a recent event you don't know is NOT an error. Only call something wrong when a
source or the web contradicts it, or arithmetic/logic proves it. Mark "unverifiable" separately; don't pad the error list.
Keep web use free (WebFetch/WebSearch only); never call any paid API or run the show pipeline.

## For each ERROR, record
- episode (Ep number + date), the exact script sentence (quote), what is wrong, the correct fact, evidence (URL or arithmetic)
- severity: HIGH (wrong fact a listener would repeat / wrong person/number/date), MED (misleading drift, overstatement), LOW (nitpick)
- where it entered: SOURCE (the source itself was wrong), DIGEST (digest already wrong vs source), SCRIPT (script drifted from a
  correct digest), LEDGER-MISS (ledger 'verified' a claim the source doesn't support)
- category, one of: source-drift (paraphrase changed meaning), memory-fact (background fact from model memory, not in sources),
  arithmetic, scale-analogy, relative-date/weekday, attribution (wrong outlet/person/org), name/title, unit/conversion,
  stale-fact (was true earlier), overclaim (record/first/only), other
- likely cause: which prompt instruction or pipeline step made it likely (quote the prompt line and file if you can find it)

## Output format (/home/user/factcheck/<show_slug>.md)
# <Show name> — fact-check Dec 1-7
Episodes checked: N (list Ep numbers). Claims checked: ~N. Errors: HIGH n / MED n / LOW n. Unverifiable: n.
## Errors
(one block per error with the fields above)
## Patterns
3-6 bullets: what kinds of errors recur on this show and why (prompt/pipeline causes), with counts.
## Fix suggestions
Concrete prompt or code changes (file + the line to change, and the proposed wording/logic). Remember the repo's rules:
prompts must describe a SHAPE and never include a quotable example sentence; do not propose podcast-side length retries.
## Ledger observations
Any claims ledger entries marked verified that the quote doesn't actually support, or flagged claims that were actually fine.

When done, reply with a 5-line summary: counts by severity, the top 2 patterns, the file path.
