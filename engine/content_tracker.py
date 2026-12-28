"""Cross-episode content tracking for all podcast shows.

Prevents story repetition, quote reuse, and topic clustering across episodes
by maintaining a per-show JSON tracker file.

Each show provides its own section_patterns dict so the tracker can extract
and record section content from generated digests.

Usage:
    from engine.content_tracker import ContentTracker

    tracker = ContentTracker("fascinating_frontiers", output_dir)
    tracker.load()

    # Before generation: get prompt context about recently used content
    summary = tracker.get_summary_for_prompt()

    # Before generation: filter articles already covered recently
    articles = tracker.filter_recent_articles(articles)

    # After generation: extract and record sections from the new digest
    tracker.record_episode(digest_text, section_patterns)
    tracker.save()
"""

import datetime
import fcntl
import json
import logging
import re
from pathlib import Path
from typing import Dict, List, Optional

from engine.titles import clip_words
from engine.utils import calculate_similarity, norm_headline_for_similarity

logger = logging.getLogger(__name__)

#: Oct 21 2026: how long an article the prompt LISTED but the episode did not
#: air stays out of that show's prompt. The long URL window (the tracker's
#: whole retention) exists so an AIRED page can never re-air — the 2013
#: Teslarati page that aired three times. An unused article is only kept off
#: the next couple of prompts; a story that develops comes back. Before this
#: the whole prompt list (up to 60 articles) was recorded as "covered" and
#: blocked for 45 days, and 63-75% of the "already covered" notes cited a
#: story that never aired (docs/reviews/content_lake_and_story_catalog_2026_10_21.md).
LISTED_URL_BLOCK_DAYS = 2

#: Tracker files written before Oct 21 2026 carry no ``aired_schema`` and hold
#: the prompt lists as covered; :meth:`ContentTracker.migrate_to_aired`
#: rewrites them from the committed digests once. Schema 3 (Oct 22 2026):
#: the reader learned untitled one-story sections (the lead "Top Story" on
#: four shows, every deep dive) and full heading titles, so every tracker
#: re-reads its digests once more.
AIRED_SCHEMA = 3

_DIGEST_DATE_RE = re.compile(r"_Ep\d+_(\d{8})\.md$")

# ---------------------------------------------------------------------------
# Default section patterns per show
# ---------------------------------------------------------------------------

TST_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:📰 \*\*Top (?:10 )?News(?: Items)?\*\*|### Top (?:10 )?News(?: Items)?)"
        r"(.*?)"
        r"(?=━━|## Short Spot|📉|### Tesla First Principles|## Tesla X Takeover|🎙️ \*\*Tesla X Takeover)"
    ),
    "takeover_headlines": (
        r"(?:## Tesla X Takeover|🎙️ \*\*Tesla X Takeover[^\n]*)"
        r"(.*?)"
        r"(?=━━|## Short Spot|📉|### Tesla First Principles|$)"
    ),
    "short_spot": (
        r"(?:## Short Spot|📉 \*\*Short Spot\*\*)"
        r"(.*?)"
        r"(?=━━|### Short Squeeze|📈|### Daily Challenge|💪|✨|### Tesla First Principles|🧠|$)"
    ),
    "first_principles": (
        r"(?:### Tesla First Principles|🧠 Tesla First Principles)"
        r"(.*?)"
        r"(?=━━|### Daily Challenge|💪|## Tesla Market Movers|$)"
    ),
    "daily_challenge": (
        r"(?:### Daily Challenge|💪 \*\*Daily Challenge\*\*)"
        r"(.*?)"
        r"(?=━━|✨|\*\*Inspiration Quote\*\*|$)"
    ),
    "inspiration_quote": (
        r"(?:✨ \*\*Inspiration Quote:\*\*|\*\*Inspiration Quote:\*\*|Inspiration Quote:)"
        r"\s*\"([^\"]+)\"\s*[–-]\s*([^,\n]+)"
    ),
    # Deep dive tracking (alias for first_principles)
    "deep_dive": (
        r"(?:### Tesla First Principles|🧠 Tesla First Principles)"
        r"(.*?)"
        r"(?=━━|### Daily Challenge|💪|## Tesla Market Movers|$)"
    ),
}

FF_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### Top 15 Space|### Top \d+ Space)"
        r"(.*?)"
        r"(?=━━|### Cosmic Spotlight|### Cosmic Deep Dive|$)"
    ),
    "cosmic_spotlight": (
        r"(?:### Cosmic Spotlight)"
        r"(.*?)"
        r"(?=━━|### Cosmic Deep Dive|### Daily Inspiration|$)"
    ),
    "deep_dive": (
        r"(?:### Cosmic Deep Dive)"
        r"(.*?)"
        r"(?=━━|### Daily Inspiration|$)"
    ),
    "daily_inspiration": (
        r"(?:### Daily Inspiration)"
        r"(.*?)"
        r"(?=━━|$)"
    ),
}

PT_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### Top 15 Science|### Top \d+ Science)"
        r"(.*?)"
        r"(?=━━|### Planetterrian Spotlight|### Science Deep Dive|$)"
    ),
    "planetterrian_spotlight": (
        r"(?:### Planetterrian Spotlight)"
        r"(.*?)"
        r"(?=━━|### Science Deep Dive|### Daily Inspiration|$)"
    ),
    "deep_dive": (
        r"(?:### Science Deep Dive)"
        r"(.*?)"
        r"(?=━━|### Daily Inspiration|$)"
    ),
    "daily_inspiration": (
        r"(?:### Daily Inspiration)"
        r"(.*?)"
        r"(?=━━|$)"
    ),
}

OV_SECTION_PATTERNS: Dict[str, str] = {
    # July 18 2026 realignment: the digest's story sections are now
    # "Today's lead story (1) / Major world stories (3) / Economy, science
    # & technology (2) / Progress watch (1)". The old `### Top \d+`
    # pattern was ALREADY stale against the previous "## Top stories (5)"
    # headers; both new and legacy forms are matched so old digests keep
    # deduping.
    "headlines": (
        r"(?:#{2,3}\s*Today's lead story|#{2,3}\s*Major world stories|"
        r"#{2,3}\s*Top stories|### Top \d+|### Today's Top)"
        r"(.*?)"
        r"(?=━━|#{2,3}\s*(?:Deep Dive|Understanding the Issue|Closing)|$)"
    ),
    "deep_dive": (
        r"(?:### Understanding the Issue|## Understanding the Issue)"
        r"(.*?)"
        r"(?=━━|## Media-literacy note|$)"
    ),
}

EI_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### Lead Story|## Lead Story)"
        r"(.*?)"
        r"(?=━━|### Regulatory|## Regulatory|$)"
    ),
    "regulatory_watch": (
        r"(?:### Regulatory & Policy Watch|## Regulatory & Policy Watch)"
        r"(.*?)"
        r"(?=━━|### Science|## Science|$)"
    ),
    "science_technical": (
        r"(?:### Science & Technical|## Science & Technical)"
        r"(.*?)"
        r"(?=━━|### Industry|## Industry|$)"
    ),
    "industry_practice": (
        r"(?:### Industry & Practice|## Industry & Practice)"
        r"(.*?)"
        r"(?=━━|### Practitioner|## Practitioner|### Action Items|## Action Items|$)"
    ),
    "deep_dive": (
        r"(?:### Practitioner Deep Dive|## Practitioner Deep Dive)"
        r"(.*?)"
        r"(?=━━|### Action Items|## Action Items|$)"
    ),
}

MA_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### Top Story|## Top Story)"
        r"(.*?)"
        r"(?=━━|### Model Updates|## Model Updates|$)"
    ),
    "model_updates": (
        r"(?:### Model Updates|## Model Updates)"
        r"(.*?)"
        r"(?=━━|### Agent|## Agent|$)"
    ),
    "agent_developments": (
        r"(?:### Agent & Tool Developments|## Agent & Tool Developments)"
        r"(.*?)"
        r"(?=━━|### Practical|## Practical|$)"
    ),
    "practical_community": (
        r"(?:### Practical & Community|## Practical & Community)"
        r"(.*?)"
        r"(?=━━|### Under the Hood|## Under the Hood|### Things to Try|## Things to Try|$)"
    ),
    "deep_dive": (
        r"(?:### Under the Hood|## Under the Hood)"
        r"(.*?)"
        r"(?=━━|### Things to Try|## Things to Try|$)"
    ),
}

MAB_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### The Big Story|## The Big Story)"
        r"(.*?)"
        r"(?=━━|### Explain Like|## Explain Like|$)"
    ),
    "explain_like_14": (
        r"(?:### Explain Like I'm 14|## Explain Like I'm 14)"
        r"(.*?)"
        r"(?=━━|### Cool Stuff|## Cool Stuff|### Cool Tools|## Cool Tools|$)"
    ),
    "cool_stuff": (
        r"(?:### Cool Stuff|## Cool Stuff|### Cool Tools|## Cool Tools)"
        r"(.*?)"
        r"(?=━━|### Quick Bits|## Quick Bits|$)"
    ),
    "quick_bits": (
        r"(?:### Quick Bits|## Quick Bits)"
        r"(.*?)"
        r"(?=━━|### Closing|## Closing|$)"
    ),
    # Deep dive tracking (alias for explain_like_14)
    "deep_dive": (
        r"(?:### Explain Like I'm 14|## Explain Like I'm 14)"
        r"(.*?)"
        r"(?=━━|### Cool Stuff|## Cool Stuff|### Cool Tools|## Cool Tools|$)"
    ),
}

FP_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### Главная тема|## Главная тема|главная новость)"
        r"(.*?)"
        r"(?=━━|### Объясни как подруге|## Объясни как подруге|### Как это работает|## Как это работает|### Коротко|## Коротко|$)"
    ),
    "deep_dive": (
        r"(?:### Объясни как подруге|## Объясни как подруге)"
        r"(.*?)"
        r"(?=━━|### Практические советы|## Практические советы|### Коротко|## Коротко|$)"
    ),
    "practical_tips": (
        r"(?:### Практические советы|## Практические советы|попробуйте сами)"
        r"(.*?)"
        r"(?=━━|### Коротко|## Коротко|### Завершение|## Завершение|$)"
    ),
    "quick_news": (
        r"(?:### Коротко и ясно|## Коротко и ясно|быстрые новости)"
        r"(.*?)"
        r"(?=━━|### Завершение|## Завершение|на сегодня всё|$)"
    ),
}

PR_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### Main Topic|## Main Topic|### Главная тема)"
        r"(.*?)"
        r"(?=━━|### Practice|## Practice|### Практика|$)"
    ),
    "deep_dive": (
        r"(?:### Word Origins|## Word Origins|### Происхождение слов)"
        r"(.*?)"
        r"(?=━━|### Cultural Corner|## Cultural Corner|### Practice|## Practice|$)"
    ),
}

MI_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### Strategy Spotlight|## Strategy Spotlight)"
        r"(.*?)"
        r"(?=━━|### Practice Investment|## Practice Investment|$)"
    ),
    # Deep dive tracking (alias for strategy_spotlight / investor_education)
    "deep_dive": (
        r"(?:### Investor Education|## Investor Education|### Strategy Spotlight|## Strategy Spotlight)"
        r"(.*?)"
        r"(?=━━|### Practice Investment|## Practice Investment|### Tools|$)"
    ),
    "market_pulse": (
        r"(?:\*\*Market Pulse:\*\*|### Market Pulse)"
        r"(.*?)"
        r"(?=━━|### Strategy|## Strategy|$)"
    ),
    "practice_investment": (
        r"(?:### Practice Investment|## Practice Investment)"
        r"(.*?)"
        r"(?=━━|### Yesterday|## Yesterday|### Tools|$)"
    ),
    "tools_techniques": (
        r"(?:### Tools & Techniques|## Tools & Techniques)"
        r"(.*?)"
        r"(?=━━|### Quick Hits|## Quick Hits|$)"
    ),
    "quick_hits": (
        r"(?:### Quick Hits|## Quick Hits)"
        r"(.*?)"
        r"(?=━━|### Portfolio|## Portfolio|### TONE|$)"
    ),
}


# Unintended Consequences — narrative show, six segments per episode.
# Each segment header (Hook / Good Intention / Implementation /
# Unintended Consequences / Aftermath / Lesson) lives in the episode
# brief produced by the digest stage; podcast script weaves them into
# flowing narration without literal headers, but the brief itself
# carries the markers below for cross-episode dedup tracking.
UC_SECTION_PATTERNS: Dict[str, str] = {
    "hook": (
        r"(?:### Segment 1 — The Hook|### The Hook)"
        r"(.*?)"
        r"(?=### Segment|### The Good|━━|$)"
    ),
    "good_intention": (
        r"(?:### Segment 2 — The Good Intention|### The Good Intention)"
        r"(.*?)"
        r"(?=### Segment|### The Implementation|━━|$)"
    ),
    "consequences": (
        r"(?:### Segment 4 — The Unintended Consequences|### The Unintended Consequences)"
        r"(.*?)"
        r"(?=### Segment|### The Aftermath|━━|$)"
    ),
    "aftermath": (
        r"(?:### Segment 5 — The Aftermath|### The Aftermath)"
        r"(.*?)"
        r"(?=### Segment|### The Lesson|━━|$)"
    ),
    "lesson": (
        r"(?:### Segment 6 — The Lesson|### The Lesson)"
        r"(.*?)"
        r"(?=━━|$)"
    ),
}


# SpaceX Daily digest sections (June 2026 launch). "deep_dive" keys feed
# the cross-episode deep-dive topic tracker, which backs the digest
# prompt's "Engineering Angle topic differs from recent essays" rule;
# "counterpoint" backs the matching no-repeat rule for The Counterpoint.
SPACEX_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### Top News)"
        r"(.*?)"
        r"(?=━━|### Market Watch|### Engineering Deep Dive|## Community Buzz|$)"
    ),
    "counterpoint": (
        r"(?:## The Counterpoint)"
        r"(.*?)"
        # June 2026 engineering rebalance renamed the flagship essay
        # "Engineering Deep Dive"; keep the old name as a fallback so
        # historical digests still parse. The AI & Compute section was
        # inserted between Counterpoint and the deep dive.
        r"(?=━━|### AI & Compute|### Engineering Deep Dive|### The Engineering Angle|$)"
    ),
    "ai_compute": (
        r"(?:### AI & Compute)"
        r"(.*?)"
        r"(?=━━|### Engineering Deep Dive|### The Engineering Angle|$)"
    ),
    "deep_dive": (
        r"(?:### Engineering Deep Dive|### The Engineering Angle)"
        r"(.*?)"
        r"(?=━━|### Market Watch|$)"
    ),
}


# ---- Sep 2026 new shows (docs/new_shows_plan_2026_09_22.md §4) ----
# Registered on day one: DP Pod / Offshore North / FPD launched without an
# entry and nothing noticed when a show stopped tracking what it covered.
AI_CHIPS_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### Top Story|## Top Story)(.*?)"
        r"(?=### Silicon|## Silicon|$)"
    ),
    "silicon": (
        r"(?:### Silicon|## Silicon)(.*?)"
        r"(?=### Data Cent|## Data Cent|$)"
    ),
    "data_centres": (
        r"(?:### Data Centres & Power|## Data Centres & Power)(.*?)"
        r"(?=### Supply Chain|## Supply Chain|$)"
    ),
    "supply_policy": (
        r"(?:### Supply Chain & Policy|## Supply Chain & Policy)(.*?)"
        r"(?=### The Teardown|## The Teardown|$)"
    ),
    "deep_dive": (
        r"(?:### The Teardown|## The Teardown)(.*?)"
        r"(?=### On the Horizon|## On the Horizon|$)"
    ),
}

MAG7_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### Top News|## Top News)(.*?)"
        r"(?=### Company Desk|## Company Desk|$)"
    ),
    "company_desk": (
        r"(?:### Company Desk|## Company Desk)(.*?)"
        r"(?=### The Counterpoint|## The Counterpoint|$)"
    ),
    "counterpoint": (
        r"(?:### The Counterpoint|## The Counterpoint)(.*?)"
        r"(?=### The Thread|## The Thread|$)"
    ),
    "deep_dive": (
        r"(?:### The Thread|## The Thread)(.*?)"
        r"(?=### The Tape|## The Tape|$)"
    ),
}

PEPTIDES_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### The Week in Peptides|## The Week in Peptides)(.*?)"
        r"(?=### Peptide Spotlight|## Peptide Spotlight|$)"
    ),
    "deep_dive": (
        r"(?:### Peptide Spotlight|## Peptide Spotlight)(.*?)"
        r"(?=### Worth Knowing|## Worth Knowing|### Evidence Ledger|## Evidence Ledger|$)"
    ),
}

LONGEVITY_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### The Week in Longevity|## The Week in Longevity)(.*?)"
        r"(?=### Mechanism of the Week|## Mechanism of the Week|$)"
    ),
    "deep_dive": (
        r"(?:### Mechanism of the Week|## Mechanism of the Week)(.*?)"
        r"(?=### Worth Knowing|## Worth Knowing|### Evidence Ledger|## Evidence Ledger|$)"
    ),
    "trials": (
        r"(?:### Trial Tracker|## Trial Tracker)(.*?)"
        r"(?=$)"
    ),
}

# Prediction Markets Daily (Sep 2026, Phase 2b). The Board is deliberately
# NOT tracked: the same heavily traded market can lead the board for weeks,
# and "recently covered" must never push a live market off it. The news
# sections are tracked so a ruling is not re-told as new.
PREDICTION_MARKETS_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### Top Story|## Top Story)(.*?)"
        r"(?=### The Ecosystem|## The Ecosystem|$)"
    ),
    "ecosystem": (
        r"(?:### The Ecosystem|## The Ecosystem)(.*?)"
        r"(?=### The Board|## The Board|$)"
    ),
    "new_markets": (
        r"(?:### New and Notable|## New and Notable)(.*?)"
        r"(?=### How It Works|## How It Works|$)"
    ),
}

VANCOUVER_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### Top Stories|## Top Stories)(.*?)"
        r"(?=### City & Province|## City & Province|$)"
    ),
    "city_province": (
        r"(?:### City & Province|## City & Province)(.*?)"
        r"(?=### Getting Around|## Getting Around|$)"
    ),
    "sports": (
        r"(?:### Sports|## Sports)(.*?)"
        r"(?=### What's On|## What's On|### Both Sides|## Both Sides|$)"
    ),
    "deep_dive": (
        r"(?:### Both Sides|## Both Sides)(.*?)(?=$)"
    ),
}

COLLINGWOOD_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### The Week's Stories|## The Week's Stories)(.*?)"
        r"(?=### Council & County|## Council & County|### Roads|## Roads|$)"
    ),
    "council": (
        r"(?:### Council & County|## Council & County)(.*?)"
        r"(?=### Roads|## Roads|$)"
    ),
    "deep_dive": (
        r"(?:### Both Sides|## Both Sides)(.*?)(?=$)"
    ),
}

# Registry mapping show slugs to their section patterns.
# New shows should be added here to enable cross-episode content tracking.
SHOW_SECTION_PATTERNS: Dict[str, Dict[str, str]] = {
    "tesla": TST_SECTION_PATTERNS,
    "tesla_shorts_time": TST_SECTION_PATTERNS,
    "fascinating_frontiers": FF_SECTION_PATTERNS,
    "planetterrian": PT_SECTION_PATTERNS,
    "omni_view": OV_SECTION_PATTERNS,
    "env_intel": EI_SECTION_PATTERNS,
    "models_agents": MA_SECTION_PATTERNS,
    "models_agents_beginners": MAB_SECTION_PATTERNS,
    "finansy_prosto": FP_SECTION_PATTERNS,
    "privet_russian": PR_SECTION_PATTERNS,
    "modern_investing": MI_SECTION_PATTERNS,
    "unintended_consequences": UC_SECTION_PATTERNS,
    "spacex": SPACEX_SECTION_PATTERNS,
    "ai_chips": AI_CHIPS_SECTION_PATTERNS,
    "prediction_markets": PREDICTION_MARKETS_SECTION_PATTERNS,
    "mag7": MAG7_SECTION_PATTERNS,
    "peptides": PEPTIDES_SECTION_PATTERNS,
    "longevity": LONGEVITY_SECTION_PATTERNS,
    "vancouver": VANCOUVER_SECTION_PATTERNS,
    "collingwood": COLLINGWOOD_SECTION_PATTERNS,
}

# The Omni View regional desks (Sep 2026, Phase 3) share one format.
OMNI_DESK_SECTION_PATTERNS: Dict[str, str] = {
    "headlines": (
        r"(?:### Lead|## Lead)(.*?)"
        r"(?=### The Region and the World|## The Region and the World|### Both Sides|## Both Sides|$)"
    ),
    "region_world": (
        r"(?:### The Region and the World|## The Region and the World)(.*?)"
        r"(?=### Both Sides|## Both Sides|$)"
    ),
    "deep_dive": (
        r"(?:### Both Sides|## Both Sides)(.*?)(?=### Progress Watch|## Progress Watch|$)"
    ),
}
for _slug in (
    "omni_view_europe", "omni_view_asia_pacific", "omni_view_africa_mideast",
    "omni_view_latam", "omni_view_north_america",
):
    SHOW_SECTION_PATTERNS.setdefault(_slug, OMNI_DESK_SECTION_PATTERNS)

SHOW_SECTION_PATTERNS.setdefault("omni_view_world", {
    "headlines": r"(?:### The Ten|## The Ten)(.*?)(?=### Both Sides|## Both Sides|$)",
    "deep_dive": r"(?:### Both Sides|## Both Sides)(.*?)(?=### Progress Watch|## Progress Watch|$)",
})


# Slur/profanity fragments that must never enter the tracker: recorded
# headlines are committed to git, publicly fetchable via GitHub Pages,
# and re-injected into every digest prompt as "recently covered stories".
_TITLE_BLOCKLIST = ("retard", "nigger", "faggot", "tranny", "kike", "spic")


def _is_dedupe_worthy_title(title: str) -> bool:
    """Filter junk out of titles recorded for cross-episode dedup.

    June 2026: raw fetched X/Reddit post titles like "Laughing Emojis
    🤣🤣", "Video post", and worse ("NY is full of liberal retards 🤣")
    were being merged into the tracker via ``source_titles`` — polluting
    a public JSON and the daily prompt. A title needs at least three
    alphabetic words to carry any dedup signal, and slurs are dropped
    unconditionally.
    """
    if not title:
        return False
    if len(re.findall(r"[A-Za-z]{2,}", title)) < 3:
        return False
    lowered = title.lower()
    if any(p in lowered for p in _TITLE_BLOCKLIST):
        return False
    return True


def _extract_bold_headlines(text: str, max_items: int = 20) -> List[str]:
    """Extract headlines from a digest section.

    Tries bold-formatted headlines first (``**text**``).  Falls back to
    numbered list items (``1. text``) and markdown header lines
    (``### text``) so that cross-episode dedup works regardless of the
    LLM's formatting choices.
    """
    headlines: List[str] = []

    # Primary: bold-formatted headlines
    for m in re.finditer(r"\*{2}([^*]{10,})\*{2}", text):
        t = m.group(1).strip()
        if t and len(t) > 15 and t not in headlines:
            headlines.append(t)
        if len(headlines) >= max_items:
            return headlines

    # Fallback 1: numbered list items  (e.g. "1. Some headline text")
    if not headlines:
        for m in re.finditer(r"^\s*\d{1,2}\.\s+(.{15,})", text, re.MULTILINE):
            t = m.group(1).strip().rstrip(".")
            # Strip residual markdown bold if partially formatted
            t = re.sub(r"\*{1,2}", "", t).strip()
            if t and t not in headlines:
                headlines.append(t)
            if len(headlines) >= max_items:
                return headlines

    # Fallback 2: markdown sub-headers  (### Headline)
    if not headlines:
        for m in re.finditer(r"^#{2,4}\s+(.{15,})", text, re.MULTILINE):
            t = m.group(1).strip()
            if t and t not in headlines:
                headlines.append(t)
            if len(headlines) >= max_items:
                return headlines

    # Fallback 3: pure prose sections (e.g. MAB's "The Big Story" — no
    # bold, no numbered list, no sub-headers, just a paragraph). Use
    # the first substantive sentence as a topic signature so cross-
    # episode dedup catches "we covered this story yesterday" via
    # proper-noun overlap. Operator caught (MAB Ep031, May 7 2026)
    # the LLM retelling the Perplexity Personal Computer story in
    # blocks 2 AND 4 of the same episode — cross-episode dedup
    # silently missed yesterday's mention because The Big Story
    # extracts to zero headlines.
    if not headlines:
        # Strip leading list markers / metadata lines that aren't real
        # prose; first sentence ending in . ! ? wins.
        cleaned = re.sub(r"^\s*(\d+\.\s+|[-*]\s+)", "", text, flags=re.MULTILINE)
        sentence_match = re.search(r"([A-ZА-Я][^.!?\n]{30,200}[.!?])", cleaned)
        if sentence_match:
            t = sentence_match.group(1).strip()
            # Strip inline markdown that survived (bold, italic, code).
            t = re.sub(r"[*_`]+", "", t).strip()
            if t and t not in headlines:
                headlines.append(t)

    if not headlines:
        logger.warning(
            "Could not extract any headlines from digest section (%d chars). "
            "Cross-episode dedup may miss repeated stories.",
            len(text),
        )

    return headlines


def _normalize_url_for_dedup(url: str) -> str:
    """Strip query params, fragments, trailing slashes, and protocol for URL-based dedup.

    Different sources may syndicate the same story under different UTM
    parameters, http vs https, or with/without trailing slashes.
    We compare netloc + path only, lowercased and normalized.
    """
    from urllib.parse import parse_qsl, urlparse

    p = urlparse(url.strip().lower())
    # Strip 'www.' prefix so www.example.com and example.com match
    netloc = p.netloc.removeprefix("www.")
    key = (netloc + p.path).rstrip("/")
    # Oct 23 2026: a page whose identity IS its query string keeps it. Every
    # PLOS One paper (article?id=…), AEA article (articles?id=…), YouTube
    # video (watch?v=…) and PIB release (…aspx?PRID=…) had one key, so the
    # tracker's 45-day URL window could drop a different paper as "already
    # covered". Tracking parameters (utm_*, maca, oc, feature) still go.
    ident = sorted((k, v) for k, v in parse_qsl(p.query) if k in _IDENTITY_QUERY_KEYS and v)
    if ident:
        key += "?" + "&".join(f"{k}={v}" for k, v in ident)
    return key


#: Query parameters that name the page rather than track the click.
_IDENTITY_QUERY_KEYS = frozenset({"id", "v", "p", "prid", "doi", "articleid", "article",
                                  "storyid", "newsid", "nid", "docid"})


#: Characters kept of an untitled essay's first sentence.
ESSAY_SUBJECT_MAX = 200
_TO_THE_LISTENER_RE = re.compile(r"\b(?:you|your|you['’]re|imagine|вы|вам|вас|представьте)\b", re.IGNORECASE)


def _is_deep_dive_key(key: str) -> bool:
    return any(name in key for name in ("deep_dive", "first_principles", "explain_like"))


def _extract_deep_dive_topic(text: str) -> Optional[str]:
    """Extract the topic from a deep-dive section for cross-episode dedup.

    Looks for common patterns like:
    - "### Deep Dive: Topic Name"
    - "### Explain Like I'm 14: How X Works"
    - "**The Fundamental Question:** ..."
    - First meaningful header or bold text after the section marker
    """
    # Pattern 1: "### Section Title: Topic" or "## Section Title: Topic"
    m = re.search(
        r"#{2,4}\s+[^:\n]+:\s*(.{10,120})",
        text,
    )
    if m:
        topic = m.group(1).strip().rstrip(".")
        # Strip trailing source references
        topic = re.sub(r"\s*Source:.*$", "", topic, flags=re.IGNORECASE)
        if len(topic) > 10:
            return topic

    # Pattern 2: "**The Fundamental Question:**" (TST First Principles style)
    m = re.search(r"\*\*(?:The )?Fundamental Question:\*\*\s*(.{10,200})", text)
    if m:
        return m.group(1).strip().rstrip("?").strip()[:120]

    # Pattern 3: First bold text in the section (likely the topic name)
    m = re.search(r"\*\*([^*]{10,100})\*\*", text)
    if m:
        candidate = m.group(1).strip()
        # Skip generic labels
        if not re.match(r"(?:HOOK|Date|Source|What|Why|How)\b", candidate, re.IGNORECASE):
            return candidate[:120]

    # Pattern 4 (Dec 28 2026): an essay in plain prose has no title, so its
    # first sentence stands for its subject. Both flagships write theirs that
    # way, and none of their 92 tracked episodes had a topic: the writer read
    # "no previous deep dives" every day, and SpaceX Daily explained the tower
    # catch five times in a month. A sentence that speaks to the listener sets
    # a scene and names no subject.
    prose = " ".join(re.sub(r"(?m)^\s*#+[^\n]*$", " ", text).split())
    first = re.split(r"(?<=[a-z0-9%)”\"][.?!])\s+(?=[A-Z“\"])", prose, maxsplit=1)[0]
    if len(first.split()) < 6 or _TO_THE_LISTENER_RE.search(first):
        return None
    return clip_words(first, ESSAY_SUBJECT_MAX)


def _extract_quote_author(text: str) -> Optional[str]:
    """Extract the author from a quote section."""
    # Match: "quote text" – Author Name  or  quote text – Author Name
    m = re.search(r'["""]?[^"""\n]+["""]?\s*[–—-]\s*([A-Z][^\n,]{2,40})', text)
    if m:
        return m.group(1).strip()
    return None


class ContentTracker:
    """Per-show cross-episode content tracker.

    Maintains a JSON file tracking:
    - headlines: news story headlines from recent episodes
    - section content: spotlight topics, short spots, quotes, challenges
    - quote authors: to enforce author diversity
    """

    def __init__(
        self,
        show_slug: str,
        output_dir: Path,
        max_days: int = 14,
        quote_author_cooldown_days: int = 30,
    ):
        self.show_slug = show_slug
        self.output_dir = Path(output_dir)
        self.max_days = max_days
        self.quote_author_cooldown_days = quote_author_cooldown_days
        self.tracker_file = self.output_dir / f"{show_slug}_content_tracker.json"
        self.data: Dict = {
            "show": show_slug,
            "last_updated": None,
            "aired_schema": AIRED_SCHEMA,
            "episodes": [],
        }
        #: True in a rehearsal: nothing is written back to the file.
        self.read_only = False

    def rehearse(self) -> None:
        """Ready the loaded tracker for ``--rehearse``: today's record is set
        aside and the file stays as it is. A rehearsal after the day's episode
        used to get only the news that episode had left (Dec 28 2026: nine
        articles on SpaceX Daily, which usually has 46)."""
        today = datetime.date.today().isoformat()
        self.data["episodes"] = [ep for ep in self.data["episodes"] if ep.get("date") != today]
        self.read_only = True

    def load(self) -> None:
        """Load tracker from JSON file with shared lock."""
        if self.tracker_file.exists():
            try:
                with open(self.tracker_file, "r", encoding="utf-8") as f:
                    fcntl.flock(f.fileno(), fcntl.LOCK_SH)
                    try:
                        loaded = json.load(f)
                    finally:
                        fcntl.flock(f.fileno(), fcntl.LOCK_UN)
                if isinstance(loaded, dict) and "episodes" in loaded:
                    self.data = loaded
                    self._prune_old_episodes()
                    ep_count = len(self.data["episodes"])
                    logger.info(
                        "Loaded content tracker for '%s': %d episodes tracked",
                        self.show_slug,
                        ep_count,
                    )
                    if ep_count == 0:
                        logger.warning(
                            "Content tracker for '%s' has ZERO episodes — "
                            "cross-episode dedup is effectively DISABLED. "
                            "All articles will pass through without "
                            "repetition checks.",
                            self.show_slug,
                        )
                    return
            except Exception as e:
                logger.warning("Failed to load content tracker for %s: %s", self.show_slug, e)
        logger.info("Starting fresh content tracker for '%s'", self.show_slug)

    def save(self) -> None:
        """Persist tracker to JSON file with file locking.

        Uses ``fcntl.flock()`` to prevent concurrent writes from
        parallel show runs corrupting the tracker JSON.
        """
        if self.read_only:
            return
        self._prune_old_episodes()
        self.data["last_updated"] = datetime.date.today().isoformat()
        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            with open(self.tracker_file, "w", encoding="utf-8") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                try:
                    json.dump(self.data, f, indent=2, ensure_ascii=False)
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            logger.info("Saved content tracker to %s", self.tracker_file)
        except Exception as e:
            logger.error("Failed to save content tracker: %s", e)

    def _prune_old_episodes(self) -> None:
        """Remove episodes older than max_days."""
        cutoff = (datetime.date.today() - datetime.timedelta(days=self.max_days)).isoformat()
        self.data["episodes"] = [
            ep for ep in self.data["episodes"]
            if ep.get("date", "") >= cutoff
        ]

    # ----- Querying recent content -----

    def get_recent_headlines(
        self,
        days: Optional[int] = None,
        *,
        exclude_today: bool = False,
    ) -> List[str]:
        """Return headlines from recent episodes for cross-day dedup.

        ``exclude_today=True`` drops the current calendar day's episode
        record. Required for post-generate validation: ``run_show`` used
        to ``record_episode`` *before* ``validate_digest``, so
        ``get_recent_headlines(days=7)`` included the digest under test
        and every headline flagged as a 100% "BLOCKING cross-episode
        repeat" against itself (FF Ep128 2026-07-11 — 15 false positives
        that also fed the exact-dup stripper and gutted the podcast body).
        """
        today = datetime.date.today().isoformat()
        cutoff = (
            datetime.date.today() - datetime.timedelta(days=days or self.max_days)
        ).isoformat()
        headlines = []
        for ep in self.data["episodes"]:
            ep_date = ep.get("date", "")
            if ep_date < cutoff:
                continue
            if exclude_today and ep_date == today:
                continue
            headlines.extend(ep.get("headlines", []))
        return headlines

    def get_recent_urls(self, days: Optional[int] = None) -> set:
        """Return normalized article URLs from recent episodes."""
        cutoff = (
            datetime.date.today() - datetime.timedelta(days=days or self.max_days)
        ).isoformat()
        urls: set = set()
        for ep in self.data["episodes"]:
            if ep.get("date", "") >= cutoff:
                for u in ep.get("urls", []):
                    norm = _normalize_url_for_dedup(u)
                    if norm:
                        urls.add(norm)
        return urls

    def migrate_to_aired(self, section_patterns: Dict[str, str]) -> bool:
        """Rewrite a pre-Oct-21 tracker as what AIRED, from the committed
        digests next to it (``scripts/rebuild_tracker_aired.py`` explains the
        rules). Runs once per file: a migrated tracker carries
        ``aired_schema``. Returns True when it rewrote anything."""
        if int(self.data.get("aired_schema") or 0) >= AIRED_SCHEMA:
            return False
        by_date: Dict[str, List[Path]] = {}
        for d in (self.output_dir, self.output_dir / "members"):
            if not d.is_dir():
                continue
            for p in d.glob("*_Ep*_*.md"):
                m = _DIGEST_DATE_RE.search(p.name)
                if m:
                    iso = f"{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:]}"
                    by_date.setdefault(iso, []).append(p)
        before = sum(len(ep.get("urls", [])) for ep in self.data.get("episodes", []))
        for ep in self.data.get("episodes", []):
            date = ep.get("date", "")
            old_urls = list(ep.get("urls", [])) + list(ep.get("listed_urls", []))
            scratch = ContentTracker(self.show_slug, self.output_dir)
            for path in sorted(by_date.get(date, [])):
                try:
                    text = path.read_text(encoding="utf-8")
                except OSError:
                    continue
                scratch.record_episode(text, section_patterns, date=date, record_aired=True)
            scratch.record_episode("", {}, date=date, record_aired=False, source_urls=old_urls)
            rec = scratch.data["episodes"][0]
            ep["headlines"] = rec.get("headlines", [])
            ep["urls"] = rec.get("urls", [])
            ep["listed_urls"] = rec.get("listed_urls", [])
        self.data["aired_schema"] = AIRED_SCHEMA
        after = sum(len(ep.get("urls", [])) for ep in self.data.get("episodes", []))
        logger.info(
            "Content tracker for '%s' migrated to aired-only: %d -> %d covered URLs "
            "(the rest are listed-only)", self.show_slug, before, after)
        return True

    def get_recent_listed_urls(self, days: int = LISTED_URL_BLOCK_DAYS) -> set:
        """Normalized URLs a recent prompt listed and the episode did not air."""
        cutoff = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
        urls: set = set()
        for ep in self.data["episodes"]:
            if ep.get("date", "") >= cutoff:
                for u in ep.get("listed_urls", []):
                    norm = _normalize_url_for_dedup(u)
                    if norm:
                        urls.add(norm)
        return urls

    def get_recent_quote_authors(self, window_days: int = 30) -> List[str]:
        """Return quote authors used within the window."""
        cutoff = (datetime.date.today() - datetime.timedelta(days=window_days)).isoformat()
        authors = []
        for ep in self.data["episodes"]:
            if ep.get("date", "") >= cutoff:
                author = ep.get("quote_author")
                if author:
                    authors.append(author)
        return authors

    def get_recent_section_content(self, section_key: str, max_items: int = 7) -> List[str]:
        """Return recent content for a named section (e.g., 'cosmic_spotlight')."""
        items = []
        for ep in reversed(self.data["episodes"]):
            content = ep.get("sections", {}).get(section_key)
            if content:
                items.append(content[:500])
            if len(items) >= max_items:
                break
        return items

    def get_recent_deep_dive_topics(self, max_items: int = 14, before: str = "") -> List[str]:
        """Return deep dive topics from recent episodes for freshness enforcement.

        Looks for a ``deep_dive_topic`` field on each episode record (set by
        ``record_episode`` when a deep-dive section pattern matches). *before*
        (an ISO date) leaves out the episodes from that day on: a run records
        its own draft before the later steps read this list.
        """
        topics: List[str] = []
        for ep in reversed(self.data["episodes"]):
            if before and str(ep.get("date") or "") >= before:
                continue
            # Records from before a topic could be read carry the section.
            topic = ep.get("deep_dive_topic") or next(filter(None, (
                _extract_deep_dive_topic(body) for key, body in (ep.get("sections") or {}).items()
                if _is_deep_dive_key(key))), None)
            if topic:
                topics.append(topic)
            if len(topics) >= max_items:
                break
        return topics

    def get_recent_segment_ids(self, days: Optional[int] = None) -> List[str]:
        """Return slow-news segment IDs used in recent episodes.

        IDs are returned in chronological order (oldest first) so that
        ``select_segments()`` can pick least-recently-used when all are
        on cooldown.
        """
        cutoff = (
            datetime.date.today()
            - datetime.timedelta(days=days or self.max_days)
        ).isoformat()
        ids: List[str] = []
        for ep in self.data["episodes"]:
            if ep.get("date", "") >= cutoff:
                ids.extend(ep.get("slow_news_segments", []))
        return ids

    def get_segment_history(
        self, segment_id: str, limit: int = 3
    ) -> List[Dict]:
        """Return past usages of a specific evergreen segment.

        Each entry is ``{"date": "...", "summary": "..."}``, ordered
        most-recent-first.  Used by ``build_slow_news_prompt_context()``
        to inform the LLM of previous angles so it generates fresh content.
        """
        results: List[Dict] = []
        for ep in reversed(self.data["episodes"]):
            seg_ids = ep.get("slow_news_segments", [])
            if segment_id in seg_ids:
                summaries = ep.get("slow_news_segment_summaries", {})
                summary = summaries.get(segment_id, "")
                results.append({
                    "date": ep.get("date", ""),
                    "summary": summary,
                })
                if len(results) >= limit:
                    break
        return results

    def get_summary_for_prompt(self, limits: Optional[Dict[str, int]] = None) -> str:
        """Generate a 'RECENTLY USED...' block for inclusion in the Grok prompt.

        This tells Grok what was used recently so it can avoid repetition.
        """
        if not limits:
            limits = {}

        parts = []

        # Recent headlines
        recent_headlines = self.get_recent_headlines(days=3)
        if recent_headlines:
            hl_limit = limits.get("headlines", 40)
            hl_text = "\n".join(f"- {h[:120]}" for h in recent_headlines[-hl_limit:])
            parts.append(
                f"RECENTLY COVERED NEWS STORIES (DO NOT repeat these — pick DIFFERENT stories):\n{hl_text}"
            )

        # Recent quote authors
        recent_authors = self.get_recent_quote_authors(window_days=self.quote_author_cooldown_days)
        if recent_authors:
            auth_text = ", ".join(set(recent_authors))
            parts.append(
                f"RECENTLY USED QUOTE AUTHORS (use a DIFFERENT author): {auth_text}"
            )

        # Section-specific content
        section_labels = {
            "short_spot": "SHORT SPOTS",
            "first_principles": "FIRST PRINCIPLES TOPICS",
            "daily_challenge": "DAILY CHALLENGES",
            "cosmic_spotlight": "COSMIC SPOTLIGHT TOPICS",
            "planetterrian_spotlight": "PLANETTERRIAN SPOTLIGHT TOPICS",
            "regulatory_watch": "REGULATORY & POLICY WATCH TOPICS",
            "science_technical": "SCIENCE & TECHNICAL TOPICS",
            "industry_practice": "INDUSTRY & PRACTICE TOPICS",
            "explain_like_14": "EXPLAIN LIKE I'M 14 TOPICS",
            "counterpoint": "COUNTERPOINT TOPICS",
            "ai_compute": "AI & COMPUTE TOPICS",
        }
        for key, label in section_labels.items():
            items = self.get_recent_section_content(key, max_items=limits.get(key, 7))
            if items:
                items_text = "\n".join(f"- {item[:200]}..." for item in items)
                parts.append(
                    f"RECENTLY USED {label} (DO NOT REPEAT — create something COMPLETELY DIFFERENT):\n{items_text}"
                )

        # Deep dive topic tracking (applies to all shows with a deep dive section)
        deep_dive_topics = self.get_recent_deep_dive_topics(max_items=14)
        if deep_dive_topics:
            topics_text = "\n".join(f"- {t}" for t in deep_dive_topics)
            parts.append(
                f"RECENTLY USED DEEP DIVE TOPICS (DO NOT REPEAT — choose a COMPLETELY DIFFERENT topic):\n{topics_text}"
            )

        # Recently used evergreen segments (slow-news mode)
        recent_segs = self.get_recent_segment_ids(days=30)
        if recent_segs:
            segs_text = ", ".join(recent_segs)
            parts.append(
                f"RECENTLY USED EVERGREEN SEGMENTS (DO NOT REPEAT): {segs_text}"
            )

        if parts:
            return (
                "\n\n".join(parts)
                + "\n\nCRITICAL: Generate COMPLETELY NEW, FRESH content for ALL sections. "
                "Avoid ANY similarity to the above.\n"
            )
        return ""

    def filter_recent_articles(
        self,
        articles: List[Dict],
        similarity_threshold: float = 0.65,
        days: Optional[int] = None,
        url_days: Optional[int] = None,
    ) -> List[Dict]:
        """Filter out articles that are too similar to recently covered stories.

        Uses two complementary checks:
        1. **URL match** — exact normalized-URL match means the *same article*
           was re-fetched (publishers keep stories in their RSS feed for days,
           so the same URL re-surfaces). This has zero false-positive risk, so
           it uses a WIDER window (``url_days``, default 7 — matching the
           validation-time cross-episode check ``get_recent_headlines(days=7)``).
           Previously this used the same narrow 3-day window as title
           similarity, so a story lingering in a feed for 4-7 days re-shipped
           and was only caught (non-blocking) at validation. (FF Ep087.)
        2. **Title similarity** — fuzzy, so it stays on the narrower ``days``
           window to avoid dropping legitimately-distinct follow-up stories.

        More aggressive than the in-episode dedup (0.85 threshold) because
        cross-episode repetition is more noticeable to listeners.
        """
        day_window = days or 3
        # Sep 30 2026: the URL window is the whole retention window, not
        # 7 days. The same URL is never news twice, and the file already
        # held the URLs the 7-day query could not reach — Tesla aired one
        # 2013 Teslarati page three times (08-17, 09-08, 09-23) with its
        # exact URL sitting in the tracker each time.
        url_window = url_days or max(day_window, 7, int(self.max_days or 0))
        recent_headlines = self.get_recent_headlines(days=day_window)
        recent_urls = self.get_recent_urls(days=url_window) | self.get_recent_listed_urls()

        if (not recent_headlines and not recent_urls) or not articles:
            return articles

        recent_norm = [norm_headline_for_similarity(h) for h in recent_headlines if h]
        filtered = []
        url_dropped = 0
        title_dropped = 0
        for article in articles:
            # URL-based check (exact path match ignoring query params)
            article_url = (article.get("url") or "").strip()
            if article_url and recent_urls:
                norm_url = _normalize_url_for_dedup(article_url)
                if norm_url and norm_url in recent_urls:
                    url_dropped += 1
                    logger.debug(
                        "Filtering article by URL match: %s...", article_url[:80]
                    )
                    continue

            title = (article.get("title") or "").strip()
            if not title:
                filtered.append(article)
                continue
            norm_title = norm_headline_for_similarity(title)
            is_repeat = False
            for r in recent_norm:
                if not r:
                    continue
                if calculate_similarity(norm_title, r) >= similarity_threshold:
                    is_repeat = True
                    title_dropped += 1
                    logger.debug(
                        "Filtering recently-covered article: %s...", title[:60]
                    )
                    break
            if not is_repeat:
                filtered.append(article)

        dropped = url_dropped + title_dropped
        if dropped:
            logger.info(
                "Filtered %d articles similar to recently covered stories "
                "(%d by URL ≤%dd, %d by title ≤%dd)",
                dropped, url_dropped, url_window, title_dropped, day_window,
            )
        return filtered

    # ----- Recording new episodes -----

    def record_episode(
        self,
        digest_text: str,
        section_patterns: Dict[str, str],
        date: Optional[str] = None,
        source_urls: Optional[List[str]] = None,
        source_titles: Optional[List[str]] = None,
        *,
        record_aired: bool = True,
        source_articles: Optional[List[Dict]] = None,
    ) -> None:
        """Record an episode: what it AIRED, and what its prompt only listed.

        Multiple calls on the same date MERGE (never replace), so a same-day
        re-run keeps the earlier run's context.

        Oct 21 2026 — the tracker records what aired. ``headlines`` and
        ``urls`` hold only the stories the digest told (``engine.aired_items``)
        and the section-pattern headlines; those feed the 45-day URL block,
        the title filter, the "RECENTLY COVERED" list, the ALREADY-COVERED
        notes and the hook gate. The prompt's article list (``source_urls`` /
        ``source_titles`` / ``source_articles``) goes to ``listed_urls``,
        blocked for :data:`LISTED_URL_BLOCK_DAYS` only. Before this the whole
        prompt list was merged into ``headlines``/``urls`` as if it had aired.

        Args:
            digest_text: The digest markdown.
            section_patterns: Section name -> regex (per show).
            date: Episode date (ISO). Defaults to today.
            source_urls / source_titles: the prompt's article list (listed,
                not aired — kept for the short listed-URL block only).
            record_aired: False on a FIRST DRAFT (run_show records the draft
                for its sections and the listed articles, and records what
                aired once the final digest is on disk).
            source_articles: the prompt's articles as ``{"url", "title"}``
                dicts. An article whose URL an aired item cites contributes
                its original title to ``headlines`` (title matching is more
                reliable on the publisher's headline than the model's).
        """
        from engine.aired_items import extract_aired_items

        ep_date = date or datetime.date.today().isoformat()

        episode_record: Dict = {
            "date": ep_date,
            "headlines": [],
            "urls": [],
            "listed_urls": [],
            "quote_author": None,
            "sections": {},
        }

        listed: List[str] = [u for u in (source_urls or []) if u]
        for a in source_articles or []:
            u = (a or {}).get("url") or ""
            if u:
                listed.append(u)
        listed_titles = list(source_titles or [])

        if record_aired:
            # Source URLs the digest cites (aired by definition).
            for url_match in re.finditer(r"Source:\s*(https?://[^\s)\]]+)", digest_text):
                url = url_match.group(1).strip().rstrip(",.")
                if url:
                    episode_record["urls"].append(url)
            aired = extract_aired_items(digest_text)
            seen_urls = set(episode_record["urls"])
            for item in aired:
                for u in item.urls:
                    if u not in seen_urls:
                        episode_record["urls"].append(u)
                        seen_urls.add(u)

            # Headlines: the section-pattern extraction (unchanged), then
            # every aired item's title.
            headlines_pattern = section_patterns.get("headlines")
            if headlines_pattern:
                m = re.search(headlines_pattern, digest_text, re.DOTALL | re.IGNORECASE)
                if m:
                    episode_record["headlines"] = _extract_bold_headlines(m.group(1))
            takeover_pattern = section_patterns.get("takeover_headlines")
            if takeover_pattern:
                m = re.search(takeover_pattern, digest_text, re.DOTALL | re.IGNORECASE)
                if m:
                    episode_record["headlines"].extend(_extract_bold_headlines(m.group(1)))
            existing_norm = {
                norm_headline_for_similarity(h) for h in episode_record["headlines"] if h
            }

            def _add_headline(t: str) -> None:
                if not _is_dedupe_worthy_title(t):
                    return
                n = norm_headline_for_similarity(t)
                if n and n not in existing_norm:
                    episode_record["headlines"].append(t)
                    existing_norm.add(n)

            for item in aired:
                if item.kind != "essay":
                    _add_headline(item.title)

            # The publisher's own headline for each article an aired item
            # cites (the model rewrites headlines; the source title matches
            # tomorrow's re-surfaced copy far better).
            cited = {_normalize_url_for_dedup(u) for u in episode_record["urls"]}
            cited.discard("")
            for a in source_articles or []:
                a = a or {}
                if _normalize_url_for_dedup(a.get("url") or "") in cited:
                    _add_headline(a.get("title") or "")

        aired_norm = {_normalize_url_for_dedup(u) for u in episode_record["urls"]}
        seen_listed: set = set()
        for u in listed:
            n = _normalize_url_for_dedup(u)
            if n and n not in aired_norm and n not in seen_listed:
                episode_record["listed_urls"].append(u)
                seen_listed.add(n)
        # ``listed_titles`` stay unrecorded: a title the episode did not air
        # must never read as covered (the ALREADY-COVERED notes and the hook
        # gate count days from ``headlines``).
        del listed_titles

        # Extract named sections
        for key, pattern in section_patterns.items():
            if key in ("headlines", "takeover_headlines"):
                continue

            m = re.search(pattern, digest_text, re.DOTALL | re.IGNORECASE)
            if m:
                content = m.group(0).strip()[:500]
                episode_record["sections"][key] = content

                # Special handling for quote/inspiration sections
                if "quote" in key or "inspiration" in key:
                    author = _extract_quote_author(m.group(0))
                    if author:
                        episode_record["quote_author"] = author

                # Extract deep dive topic from deep-dive-style sections
                if _is_deep_dive_key(key):
                    topic = _extract_deep_dive_topic(m.group(0))
                    if topic:
                        episode_record["deep_dive_topic"] = topic

        # Merge with existing same-date entry instead of replacing it.
        existing = [ep for ep in self.data["episodes"] if ep.get("date") == ep_date]
        if existing:
            prev = existing[0]
            prev.setdefault("headlines", [])
            prev.setdefault("urls", [])
            prev.setdefault("listed_urls", [])
            prev.setdefault("sections", {})
            prev_headlines = set(prev["headlines"])
            for h in episode_record["headlines"]:
                if h not in prev_headlines:
                    prev["headlines"].append(h)
                    prev_headlines.add(h)
            prev_urls = set(prev["urls"])
            for u in episode_record["urls"]:
                if u not in prev_urls:
                    prev["urls"].append(u)
                    prev_urls.add(u)
            aired_now = {_normalize_url_for_dedup(u) for u in prev["urls"]}
            merged_listed = []
            seen_l: set = set()
            for u in prev["listed_urls"] + episode_record["listed_urls"]:
                n = _normalize_url_for_dedup(u)
                if n and n not in aired_now and n not in seen_l:
                    merged_listed.append(u)
                    seen_l.add(n)
            prev["listed_urls"] = merged_listed
            # Keep sections from the latest run (most current)
            prev["sections"].update(episode_record["sections"])
            if episode_record["quote_author"]:
                prev["quote_author"] = episode_record["quote_author"]
            if episode_record.get("deep_dive_topic"):
                prev["deep_dive_topic"] = episode_record["deep_dive_topic"]
            logger.info(
                "Merged same-day episode %s: now %d aired headlines, %d aired urls, "
                "%d listed-only urls, %d sections",
                ep_date, len(prev["headlines"]), len(prev["urls"]),
                len(prev["listed_urls"]), len(prev["sections"]),
            )
        else:
            self.data["episodes"].append(episode_record)
            logger.info(
                "Recorded episode %s: %d aired headlines, %d aired urls, "
                "%d listed-only urls, %d sections, quote by %s",
                ep_date, len(episode_record["headlines"]), len(episode_record["urls"]),
                len(episode_record["listed_urls"]), len(episode_record["sections"]),
                episode_record["quote_author"] or "unknown",
            )

    def check_quote_reuse(self, quote_text: str, window_days: int = 30) -> bool:
        """Check if a quote's author has been used within the window.

        Returns True if the author has been used recently (i.e., it's a repeat).
        """
        author = _extract_quote_author(quote_text)
        if not author:
            return False

        recent_authors = self.get_recent_quote_authors(window_days)
        for recent_author in recent_authors:
            if calculate_similarity(author.lower(), recent_author.lower()) >= 0.8:
                logger.debug("Quote author '%s' reused (similar to '%s')", author, recent_author)
                return True
        return False
