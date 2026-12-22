#!/usr/bin/env python3
"""Daily episode quality review.

Scans all episodes produced today, runs automated quality checks, records
each reviewed episode's editorial score in api/editorial_score_history.json,
and optionally edits the one rolling GitHub issue ("Daily Review — rolling";
a dated issue only for a critical that repeats on three episodes running).

Usage:
    python review_episodes.py [--date YYYY-MM-DD] [--create-issues] [--show SLUG]

Checks performed:
    - Digest length (too short / too long)
    - Podcast script length vs target duration
    - Audio duration vs expectations
    - Repeated content across today's episodes
    - LLM artifacts leaked into scripts (URLs, metadata, template vars)
    - Missing required sections (per-show validation)
    - Pipeline errors (stages that failed in metrics)
    - Cross-episode duplicate stories (same-day)
    - AI review via Grok for content quality (optional, needs GROK_API_KEY)

Exit codes:
    0 — all episodes OK (or no episodes today)
    1 — OPERATIONAL problem that should page the operator: a missed episode
        (a show that was due but produced no output and has no skip marker).
        The daily-audit workflow red-X's / notifies on this.
    2 — non-paging notices only: editorial-quality criticals (short script,
        repetition, garbles) AND warnings. These are recorded in the GitHub
        issue + api/daily-review.json for review, but do NOT fail the run —
        otherwise the audit pages daily for routine quality notes. (Operator
        decision, May 2026.)
"""

from __future__ import annotations

import argparse
import datetime
import json
import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("review")

PROJECT_ROOT = Path(__file__).resolve().parent


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class Issue:
    show: str
    episode: int
    severity: str  # "critical", "warning", "info"
    title: str
    detail: str
    file_path: str = ""

    @property
    def label(self) -> str:
        return {
            "critical": "severity: critical",
            "warning": "severity: warning",
            "info": "severity: info",
        }.get(self.severity, "severity: info")


@dataclass
class EpisodeReview:
    show_slug: str
    show_name: str
    episode_num: int
    date: str
    digest_path: Optional[Path] = None
    tts_path: Optional[Path] = None
    metrics_path: Optional[Path] = None
    chapters_path: Optional[Path] = None
    #: The pre-pronunciation prose (``*_reader.txt``), when the run wrote one
    #: (Nov 3 2026) — the text the AI review reads, so "ex A I", "Ess Pee
    #: See Ex" and "D N A" are never graded as garbles.
    reader_path: Optional[Path] = None
    #: The committed claims ledger (``*_claims.json``), when the gate wrote
    #: one (Nov 3 2026) — its verified entries are handed to the AI review
    #: as facts not to dispute from memory.
    claims_path: Optional[Path] = None
    digest_text: str = ""
    tts_text: str = ""
    reader_text: str = ""
    metrics: dict = field(default_factory=dict)
    issues: List[Issue] = field(default_factory=list)
    #: The AI review as an instrument (Nov 3 2026): the reviewer's 1-10
    #: (None when the AI layer did not run — never 0), every check the
    #: reply answered YES/NO, and which YES flags quoted a sentence that is
    #: in the text (grounded) or did not (ungrounded, downgraded to info).
    ai_reviewed: bool = False
    quality_score: Optional[int] = None
    flags: Dict[str, bool] = field(default_factory=dict)
    grounded_flags: List[str] = field(default_factory=list)
    ungrounded_flags: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Show registry (maps slug -> config needed for review)
# ---------------------------------------------------------------------------

SHOW_REGISTRY = {
    "tesla": {
        "name": "Tesla Shorts Time",
        "output_dir": "digests/tesla_shorts_time",
        "prefix": "Tesla_Shorts_Time_Pod",
        "min_digest_chars": 3000,
        "max_digest_chars": 20000,
        "min_tts_words": 2200,
        "min_audio_s": 300,
        "max_audio_s": 1800,
        "required_sections": ["Top", "X Takeover", "First Principles"],
        # Schedule: "daily", "odd", "even", "weekday", "odd_weekday"
        "schedule": "daily",
    },
    "omni_view": {
        "name": "Omni View",
        "output_dir": "digests/omni_view",
        "prefix": "Omni_View_Ep",
        "min_digest_chars": 2000,
        "max_digest_chars": 30000,
        "min_tts_words": 1500,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
    "fascinating_frontiers": {
        "name": "Fascinating Frontiers",
        "output_dir": "digests/fascinating_frontiers",
        "prefix": "Fascinating_Frontiers_Ep",
        "min_digest_chars": 2000,
        "max_digest_chars": 18000,
        "min_tts_words": 1500,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
    "planetterrian": {
        "name": "Planetterrian Daily",
        "output_dir": "digests/planetterrian",
        "prefix": "Planetterrian_Ep",
        "min_digest_chars": 2000,
        "max_digest_chars": 18000,
        "min_tts_words": 1500,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
    "env_intel": {
        "name": "Environmental Intelligence",
        "output_dir": "digests/env_intel",
        "prefix": "Env_Intel_Ep",
        "min_digest_chars": 2000,
        "max_digest_chars": 18000,
        "min_tts_words": 1500,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        # July 21 2026: aligned to the production CRON_MAP in
        # .github/workflows/run-show.yml ("15 9 * * 1" = Monday-only).
        # The stale "odd_weekday" belief made the audit flag a phantom
        # "missed episode" on every non-Monday odd weekday AND dispatch an
        # off-schedule episode via the retry path (the July 18 network
        # review's open P0 — same class as FP/PR below).
        "schedule": "monday",
    },
    "models_agents": {
        "name": "Models & Agents",
        "output_dir": "digests/models_agents",
        "prefix": "Models_Agents_Ep",
        "min_digest_chars": 2000,
        "max_digest_chars": 18000,
        "min_tts_words": 1500,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
    "models_agents_beginners": {
        "name": "Models & Agents for Beginners",
        "output_dir": "digests/models_agents_beginners",
        "prefix": "MAB_Ep",
        "min_digest_chars": 2000,
        "max_digest_chars": 18000,
        "min_tts_words": 1100,
        "min_audio_s": 180,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
    "finansy_prosto": {
        "name": "Finansy Prosto",
        "output_dir": "digests/finansy_prosto",
        "prefix": "Finansy_Prosto_Ep",
        "min_digest_chars": 1500,
        "max_digest_chars": 18000,
        "min_tts_words": 800,
        "min_audio_s": 180,
        "max_audio_s": 1200,
        "required_sections": [],
        # Aligned to CRON_MAP Monday-only (July 21 2026, see env_intel note).
        "schedule": "monday",
    },
    "modern_investing": {
        "name": "Modern Investing Techniques",
        "output_dir": "digests/modern_investing",
        "prefix": "Modern_Investing",
        "min_digest_chars": 2500,
        "max_digest_chars": 20000,
        "min_tts_words": 2000,
        "min_audio_s": 300,
        "max_audio_s": 1800,
        "required_sections": ["Strategy Spotlight", "Practice Investment"],
        "schedule": "daily",
    },
    "privet_russian": {
        "name": "Privet Russian",
        "output_dir": "digests/privet_russian",
        "prefix": "Privet_Russian_Ep",
        "min_digest_chars": 1500,
        "max_digest_chars": 18000,
        "min_tts_words": 800,
        "min_audio_s": 180,
        "max_audio_s": 1200,
        "required_sections": [],
        # Aligned to CRON_MAP Monday-only (July 21 2026, see env_intel note).
        "schedule": "monday",
    },
    "spacex": {
        "name": "SpaceX Daily",
        "output_dir": "digests/spacex",
        "prefix": "SpaceX_Daily",
        "min_digest_chars": 2500,
        "max_digest_chars": 18000,
        "min_tts_words": 1700,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": ["Top News", "Engineering Deep Dive"],
        "schedule": "daily",
    },
    "first_principles": {
        "name": "First Principles Daily",
        "output_dir": "digests/first_principles",
        "prefix": "First_Principles",
        "min_digest_chars": 2000,
        "max_digest_chars": 18000,
        # Narrative show, 1,500-word floor in the YAML (the audit reads
        # the live llm.min_podcast_words first; this is the fallback).
        "min_tts_words": 1500,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        "narrative": True,   # topic-queue show — fetches no articles by design
        "schedule": "daily",
    },
    "unintended_consequences": {
        "name": "Unintended Consequences",
        "output_dir": "digests/unintended_consequences",
        "prefix": "Unintended_Consequences_Ep",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 1300,
        "min_audio_s": 300,
        "max_audio_s": 1200,
        "required_sections": [],
        "narrative": True,   # topic-queue show — fetches no articles by design
        # DAILY, not weekday. The cron is "0 9 * * *" with no day gate and
        # the show ships all seven days (3 Saturdays + 3 Sundays in the
        # last 21 episodes). While this said "weekday" the audit treated
        # UC as not-due at weekends, so a MISSED Saturday or Sunday
        # episode raised nothing — under-alerting, the quiet direction of
        # the same bug env_intel had loudly. Found 2026-08-21 by
        # cross-checking every registry schedule against the cron.
        "schedule": "daily",
    },
    # Added 2026-08-21. Both shows had been publishing with NO quality
    # review at all — dp_pod daily since 2026-07-04, offshore_north since
    # its 2026-08-18 launch. The catch-up pass could never reach them
    # because catch-up iterates this same registry, so the coverage file
    # looked healthy (exactly the day's slate, every day) while two shows
    # sat outside the gate entirely. Found by diffing the recorded
    # coverage against what actually shipped on disk.
    "dp_pod": {
        "name": "The DP Pod",
        "output_dir": "digests/dp_pod",
        "prefix": "DP_Pod_Ep",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        # YAML floor is 1550; the audit reads llm.min_podcast_words first
        # and only falls back to this.
        "min_tts_words": 1550,
        "min_audio_s": 300,
        "max_audio_s": 1500,
        "required_sections": [],
        # WEEKLY on Monday since 2026-09-21 (operator-directed). Getting
        # this wrong is the July-18 P0 shape: the audit would flag a missed
        # episode every non-Monday and dispatch an off-schedule run.
        "schedule": "monday",
    },
    "offshore_north": {
        "name": "Offshore North",
        "output_dir": "digests/offshore_north",
        "prefix": "Offshore_North_Ep",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 1500,
        "min_audio_s": 300,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "monday",
    },
    # Sep 2026 new shows — launched 2026-09-23 after all four Episode 1s
    # published and were reviewed (docs/new_shows_plan_2026_09_22.md §8).
    "ai_chips": {
        "name": "AI Chips & Data Centres Daily",
        "output_dir": "digests/ai_chips",
        "prefix": "AI_Chips_Ep",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 1300,
        "min_audio_s": 300,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
    "mag7": {
        "name": "MAG 7 Daily",
        "output_dir": "digests/mag7",
        "prefix": "MAG7_Daily_Ep",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 1100,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
    "peptides": {
        "name": "Peptides Weekly",
        "output_dir": "digests/peptides",
        "prefix": "Peptides_Weekly_Ep",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 1200,
        "min_audio_s": 300,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "thursday",
        # Episode 1 was produced by hand on Wed 2026-09-23; the first
        # scheduled Thursday is a week later.
        "first_run": "2026-10-01",
    },
    "longevity": {
        "name": "Longevity Weekly",
        "output_dir": "digests/longevity",
        "prefix": "Longevity_Weekly_Ep",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 1200,
        "min_audio_s": 300,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "wednesday",
        # Episode 1 was produced by hand on Tue 2026-09-22; the first
        # scheduled Wednesday is Sep 30, never the day after Ep1.
        "first_run": "2026-09-30",
    },
    # Launch-cohort PR C (2026-09-23): the nine shows whose Episode 1s were
    # produced by hand and reviewed; schedules mirror run-show.yml's CRON_MAP.
    "vancouver": {
        "name": "Vancouver Daily News",
        "output_dir": "digests/vancouver",
        "prefix": "Vancouver_Daily",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 900,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
    "collingwood": {
        "name": "Collingwood Weekly",
        "output_dir": "digests/collingwood",
        "prefix": "Collingwood_Weekly",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 600,
        "min_audio_s": 180,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "friday",
        "first_run": "2026-10-02",
    },
    "prediction_markets": {
        "name": "Prediction Markets Daily",
        "output_dir": "digests/prediction_markets",
        "prefix": "Prediction_Markets",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 1000,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
    "omni_view_europe": {
        "name": "Omni View Europe",
        "output_dir": "digests/omni_view_europe",
        "prefix": "Omni_View_Europe",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 900,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
    "omni_view_asia_pacific": {
        "name": "Omni View Asia Pacific",
        "output_dir": "digests/omni_view_asia_pacific",
        "prefix": "Omni_View_Asia_Pacific",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 900,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
    "omni_view_africa_mideast": {
        "name": "Omni View Africa & Middle East",
        "output_dir": "digests/omni_view_africa_mideast",
        "prefix": "Omni_View_Africa_Mideast",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 900,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
    "omni_view_latam": {
        "name": "Omni View Central & South America",
        "output_dir": "digests/omni_view_latam",
        "prefix": "Omni_View_LatAm",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 900,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
    "omni_view_north_america": {
        "name": "Omni View North America",
        "output_dir": "digests/omni_view_north_america",
        "prefix": "Omni_View_North_America",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 900,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
    "omni_view_world": {
        "name": "Omni View Top World News",
        "output_dir": "digests/omni_view_world",
        "prefix": "Omni_View_World",
        "min_digest_chars": 2000,
        "max_digest_chars": 20000,
        "min_tts_words": 1000,
        "min_audio_s": 240,
        "max_audio_s": 1500,
        "required_sections": [],
        "schedule": "daily",
    },
}

# Shows deliberately outside the daily audit. age_of_ai and nerra_voices
# never run through run_show (the Nerra Voices interview pipeline publishes
# both, keyed on the Supabase `show` column), so schedule-based "missed
# episode" detection would fire every single day. Their quality gate is the
# two human review gates in that pipeline instead.
AUDIT_EXEMPT_SLUGS = frozenset({"age_of_ai", "nerra_voices"})

# Shows scaffolded but NOT yet on a cron (Sep 2026 new-shows rollout,
# docs/new_shows_plan_2026_09_22.md §8). A show here is deliberately left
# out of SHOW_REGISTRY: registering it before its cron exists would make
# the audit report a "missed episode" every day and AUTO-DISPATCH a retry
# (scripts/dispatch_audit_retries.py) — publishing Episode 1 before anyone
# has listened to it. Episode 1 is produced by manual workflow_dispatch;
# the show's launch PR moves it from here into SHOW_REGISTRY in the same
# change that adds its CRON_MAP entry (guard:
# tests/test_new_shows_2026_09.py::TestPrelaunchShows).
#: The four Phase 1 shows launched 2026-09-23. Phase 2 (Mira's local shows)
#: joined 2026-09-23 in its A-PR and leaves in its B-PR; Prediction Markets
#: Daily (Phase 2b) the same way.
#: Empty since the launch-cohort PR C (2026-09-23) moved the last nine into
#: SHOW_REGISTRY. A future scaffold adds its slug here in its A-PR.
PRELAUNCH_SLUGS: frozenset = frozenset()


# ---------------------------------------------------------------------------
# Schedule helpers
# ---------------------------------------------------------------------------

def _scheduled_on(info: dict, target_date: datetime.date) -> bool:
    """The show's schedule, honouring a registry ``first_run`` date."""
    first = info.get("first_run")
    if first and target_date.isoformat() < str(first):
        return False
    return _should_run_on(info.get("schedule", "daily"), target_date)


def _should_run_on(schedule: str, target_date: datetime.date) -> bool:
    """Return True if *schedule* means the show should produce an episode on *target_date*."""
    day = target_date.day
    weekday = target_date.weekday()  # 0=Mon .. 6=Sun
    is_weekday = weekday < 5

    if schedule == "daily":
        return True
    if schedule == "odd":
        return day % 2 == 1
    if schedule == "even":
        return day % 2 == 0
    if schedule == "weekday":
        return is_weekday
    if schedule == "odd_weekday":
        return day % 2 == 1 and is_weekday
    if schedule in WEEKDAY_SCHEDULES:
        # Weekly shows name their day (Monday for most; Sep 2026 added the
        # other six so the new weeklies need not all land on Monday).
        return weekday == WEEKDAY_SCHEDULES[schedule]
    return True  # unknown schedule → assume should run


#: Weekly schedule names → ``date.weekday()`` (Monday == 0). Mirrors the
#: run-show gate's WEEKDAY_FILTERS and the scheduler Worker's switch.
WEEKDAY_SCHEDULES = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}


def _read_skip_marker(output_dir: str, target_date: datetime.date) -> Optional[dict]:
    """Read a skip marker file if one exists for the given date.

    Skip markers are written by ``run_show.py`` when the pipeline exits early
    (exit code 2) due to insufficient articles, duplicate content, etc.
    """
    marker_path = PROJECT_ROOT / output_dir / f".skip_{target_date.strftime('%Y%m%d')}.json"
    if not marker_path.exists():
        return None
    try:
        return json.loads(marker_path.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Failed to read skip marker %s: %s", marker_path, exc)
        return None


def _members_episode_exists(output_dir: str, target_date: datetime.date) -> bool:
    members = PROJECT_ROOT / output_dir / "members"
    return any(members.glob(f"*{target_date.strftime('%Y%m%d')}.md"))


# Nov 10 2026: the schedule runs on Eastern time (engine.release_schedule),
# but the default review day was the runner's UTC date. A cron that GitHub
# delivered after 00:00 UTC (the Nov 9 run started 00:13 UTC Nov 10) audited
# a day whose shows had not run yet and paged "Missed episode" on nine of them.
NETWORK_TZ = ZoneInfo("America/New_York")


def network_today(now: Optional[datetime.datetime] = None) -> datetime.date:
    """The network's calendar day: the Eastern date, never the runner's UTC one."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return now.astimezone(NETWORK_TZ).date()


#: Dec 1 2026: the day under audit turns over at the audit's own slot, not
#: at midnight. GitHub delivered the Nov 30 16:15 UTC fallback cron at 06:46
#: UTC Dec 1 (01:46 Eastern); the Eastern date was already Dec 1, no show had
#: reached its slot, and the audit paged "Missed episode" on eight shows while
#: Nov 30 went unaudited. Before 11:15 Eastern (three hours after the last
#: show slot; workers/scheduler AUDIT_DISPATCH) an untargeted audit reads the
#: day before. scripts/audit_gate.py and scripts/dispatch_audit_retries.py
#: carry the same constant (they run without this module);
#: tests/test_audit_day_2026_12_01.py pins all four.
AUDIT_DAY_STARTS = datetime.time(11, 15)


def audit_day(now: Optional[datetime.datetime] = None) -> datetime.date:
    """The network day an untargeted audit reads: today in Eastern time from
    ``AUDIT_DAY_STARTS``, the day before until then."""
    now = (now or datetime.datetime.now(datetime.timezone.utc)).astimezone(NETWORK_TZ)
    day = now.date()
    return day if now.time() >= AUDIT_DAY_STARTS else day - datetime.timedelta(days=1)


def check_missed_episodes(
    target_date: datetime.date,
    found_episodes: List[EpisodeReview],
    show_filter: str = "",
) -> List[Issue]:
    """Detect shows that were scheduled to produce an episode but didn't.

    Returns a list of Issue objects for missing episodes.  If the pipeline
    intentionally skipped an episode (and left a skip marker file), the issue
    is reported as a *warning* instead of *critical* so the daily review can
    distinguish genuine failures from expected skips.
    """
    found_slugs = {ep.show_slug for ep in found_episodes}
    missed: List[Issue] = []

    for slug, info in SHOW_REGISTRY.items():
        if show_filter and slug != show_filter:
            continue
        schedule = info.get("schedule", "daily")
        if not _scheduled_on(info, target_date):
            continue
        if slug in found_slugs:
            continue
        # A members-only episode (engine.access) lands in members/ — it was
        # produced, for Nerra Personal members; never a missed episode.
        if _members_episode_exists(info["output_dir"], target_date):
            continue

        # Check for a skip marker — pipeline ran but intentionally skipped
        marker = _read_skip_marker(info["output_dir"], target_date)
        # Oct 15 2026: a members-only show that no paying member carries is
        # not made, by design (the Omni View desks, five a day). That is the
        # gate working, not a missed or skipped episode; an UNREADABLE demand
        # (member_demand_unknown) still warns below, because it is an
        # operator item.
        if marker and marker.get("reason") == "no_member_demand":
            continue
        # Dec 15 2026: an upstream LLM outage skip ("llm_unavailable") is
        # not a decision about the episode. It is retried once at once
        # (engine.skip_retry); if that retry skipped too, the day is still
        # owed an episode, so it stays a MISSED episode the audit recovers,
        # exactly as the failed run it replaced would have been.
        if marker and marker.get("reason") == "llm_unavailable":
            marker = None
        if marker:
            reason = marker.get("reason", "unknown")
            detail = marker.get("detail", "No detail provided.")
            missed.append(Issue(
                show=slug,
                episode=0,
                severity="warning",
                title=f"Skipped episode: {info['name']} ({reason})",
                detail=(
                    f"{info['name']} was scheduled on "
                    f"{target_date.isoformat()} (schedule: {schedule}) but the "
                    f"pipeline intentionally skipped this episode. "
                    f"Reason: {detail}"
                ),
            ))
        else:
            missed.append(Issue(
                show=slug,
                episode=0,
                severity="critical",
                title=f"Missed episode: {info['name']}",
                detail=(
                    f"{info['name']} was scheduled to produce an episode on "
                    f"{target_date.isoformat()} (schedule: {schedule}) but no output "
                    f"files were found in {info['output_dir']}/ and no skip marker "
                    f"was present. The pipeline may have failed or the workflow did "
                    f"not trigger."
                ),
            ))

    return missed


# ---------------------------------------------------------------------------
# Discovery: find today's episodes
# ---------------------------------------------------------------------------

def discover_episodes(target_date: datetime.date, show_filter: str = "") -> List[EpisodeReview]:
    """Find all episodes generated on *target_date*."""
    date_str = target_date.strftime("%Y%m%d")
    episodes: List[EpisodeReview] = []

    for slug, info in SHOW_REGISTRY.items():
        if show_filter and slug != show_filter:
            continue

        output_dir = PROJECT_ROOT / info["output_dir"]
        if not output_dir.exists():
            continue

        # Find digest .md files matching today's date
        for md_file in sorted(output_dir.glob(f"*{date_str}.md")):
            # Extract episode number from filename
            m = re.search(r"Ep(\d+)", md_file.name)
            if not m:
                continue
            ep_num = int(m.group(1))

            # Find companion files
            stem = md_file.stem  # e.g. Tesla_Shorts_Time_Pod_Ep414_20260322
            tts_file = output_dir / f"{stem}_tts.txt"
            reader_file = output_dir / f"{stem}_reader.txt"
            claims_file = output_dir / f"{stem}_claims.json"
            metrics_file = output_dir / f"metrics_ep{ep_num:03d}.json"
            chapters_file = output_dir / f"chapters_ep{ep_num:03d}.json"

            review = EpisodeReview(
                show_slug=slug,
                show_name=info["name"],
                episode_num=ep_num,
                date=target_date.isoformat(),
                digest_path=md_file if md_file.exists() else None,
                tts_path=tts_file if tts_file.exists() else None,
                reader_path=reader_file if reader_file.exists() else None,
                claims_path=claims_file if claims_file.exists() else None,
                metrics_path=metrics_file if metrics_file.exists() else None,
                chapters_path=chapters_file if chapters_file.exists() else None,
            )

            if review.digest_path:
                review.digest_text = review.digest_path.read_text(encoding="utf-8")
            if review.tts_path:
                review.tts_text = review.tts_path.read_text(encoding="utf-8")
            if review.reader_path:
                try:
                    review.reader_text = review.reader_path.read_text(encoding="utf-8")
                except OSError:
                    review.reader_text = ""
            if review.metrics_path:
                try:
                    review.metrics = json.loads(review.metrics_path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    pass

            episodes.append(review)

    return episodes


# ---------------------------------------------------------------------------
# Automated checks
# ---------------------------------------------------------------------------

def check_digest_length(ep: EpisodeReview, info: dict) -> None:
    """Check digest is within expected length bounds."""
    if not ep.digest_text:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "critical",
            "Missing digest file",
            f"No digest .md found for {ep.show_name} Ep{ep.episode_num}",
        ))
        return

    chars = len(ep.digest_text)
    min_chars = info["min_digest_chars"]
    if chars < min_chars * 0.5:
        # Dangerously short — likely truncated or failed LLM response
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "critical",
            f"Digest too short ({chars} chars)",
            f"Digest is only {chars} characters (minimum: {min_chars}, critical below {int(min_chars*0.5)}). "
            f"The LLM likely returned a truncated or failed response.",
            file_path=str(ep.digest_path),
        ))
    elif chars < min_chars:
        # Below target but not catastrophically — may just be a concise episode
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "warning",
            f"Digest below target length ({chars} chars)",
            f"Digest is {chars} characters (target minimum: {min_chars}). "
            f"Episode may be shorter than usual.",
            file_path=str(ep.digest_path),
        ))
    elif chars > info["max_digest_chars"]:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "warning",
            f"Digest unusually long ({chars} chars)",
            f"Digest is {chars} characters (max expected: {info['max_digest_chars']}). "
            f"May contain duplicate content or LLM rambling.",
            file_path=str(ep.digest_path),
        ))


def _config_min_words(show_slug: str) -> int:
    """The show YAML's enforced word floor (llm.min_podcast_words), or 0.

    June 2026: the registry's hardcoded ``min_tts_words`` desynced from
    the YAMLs every time a quality pass retargeted a show — the audit
    was flagging against stale numbers. The YAML is the single source
    of truth for length; the registry value is only a fallback.
    """
    try:
        from engine.config import load_config
        cfg = load_config(PROJECT_ROOT / "shows" / f"{show_slug}.yaml")
        return int(getattr(cfg.llm, "min_podcast_words", 0) or 0)
    except Exception:
        return 0


def check_tts_script(ep: EpisodeReview, info: dict) -> None:
    """Check podcast script quality."""
    if not ep.tts_text:
        # Not all shows generate a separate _tts.txt
        return

    words = len(ep.tts_text.split())
    min_words = _config_min_words(ep.show_slug) or info["min_tts_words"]

    if words < min_words * 0.5:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "critical",
            f"Podcast script dangerously short ({words} words)",
            f"Script has only {words} words (target: {min_words}+). "
            f"Episode will sound thin and rushed. Consider deletion.",
            file_path=str(ep.tts_path),
        ))
    elif words < min_words:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "warning",
            f"Podcast script below target ({words} words)",
            f"Script has {words} words (target: {min_words}+). "
            f"Episode may feel shorter than usual.",
            file_path=str(ep.tts_path),
        ))


def check_audio_duration(ep: EpisodeReview, info: dict) -> None:
    """Check audio duration from metrics."""
    duration = ep.metrics.get("counters", {}).get("audio_duration_s")
    if duration is None:
        return

    min_s = info["min_audio_s"]
    max_s = info["max_audio_s"]

    if duration < min_s * 0.5:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "critical",
            f"Audio extremely short ({duration:.0f}s)",
            f"Audio is only {duration:.0f}s ({duration/60:.1f} min). "
            f"Minimum is {min_s}s. Episode is likely broken or truncated.",
        ))
    elif duration < min_s:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "warning",
            f"Audio below minimum ({duration:.0f}s)",
            f"Audio is {duration:.0f}s ({duration/60:.1f} min), "
            f"below the {min_s}s minimum.",
        ))
    elif duration > max_s:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "warning",
            f"Audio unusually long ({duration:.0f}s)",
            f"Audio is {duration:.0f}s ({duration/60:.1f} min), "
            f"above the {max_s}s expected maximum.",
        ))


def check_pipeline_errors(ep: EpisodeReview) -> None:
    """Check for pipeline stage failures in metrics."""
    stages = ep.metrics.get("stages", [])
    for stage in stages:
        if not stage.get("success", True):
            error = stage.get("error", "unknown error")
            ep.issues.append(Issue(
                ep.show_slug, ep.episode_num, "critical",
                f"Pipeline stage failed: {stage['name']}",
                f"Stage '{stage['name']}' failed with: {error}",
            ))


def check_leaked_artifacts(ep: EpisodeReview) -> None:
    """Check for LLM artifacts that shouldn't appear in the podcast script."""
    text = ep.tts_text or ep.digest_text
    if not text:
        return

    # Patterns that indicate LLM/prompt leakage or metadata in TTS output
    artifact_patterns = [
        (r"https?://\S+", "URL leaked into script"),
        (r"\{[a-z_]+\}", "Unfilled template placeholder"),
        (r"(?i)word\s*count\s*[:：]", "Word count metadata in script"),
        (r"(?i)character\s*count\s*[:：]", "Character count metadata in script"),
        (r"(?i)^(RULES|NEVER INCLUDE|CONTENT FOCUS)\s*:", "Leaked prompt instructions"),
        (r"(?i)as an AI language model", "AI self-reference leaked"),
        (r"(?i)I('m| am) (an AI|a language model|ChatGPT|Claude)", "AI identity leaked"),
        (r"Source:\s*https?://", "Source URL in podcast script"),
        # Word count and timing targets that leak from prompt into spoken script
        (r"(?i)\b\d{3,4}\s+words?\b", "Word count target leaked into script"),
        (r"(?i)\b\d+\s*[-–]\s*\d+\s*(minute|second)s?\s+(of\s+audio|episode|podcast)\b",
         "Timing target leaked into script"),
        (r"(?i)producing\s+a\s+\d+", "Episode length target leaked into script"),
        (r"(?i)at\s+least\s+\d[\d,]*\s+words", "Minimum word count leaked into script"),
        (r"(?i)target:\s*\d+", "Target directive leaked into script"),
        # Bracketed section labels that should have been stripped
        (r"\[(?:Intro|Hook|Closing|Segment|Market Pulse|Strategy)\s*[-–—]",
         "Bracketed section label in script"),
    ]

    # Only check TTS text for spoken artifacts
    check_text = ep.tts_text if ep.tts_text else text
    for pattern, desc in artifact_patterns:
        matches = re.findall(pattern, check_text, re.MULTILINE)
        if matches:
            # URLs in digest are normal; only flag in TTS script
            if "URL" in desc and not ep.tts_text:
                continue
            sample = matches[0] if isinstance(matches[0], str) else matches[0]
            ep.issues.append(Issue(
                ep.show_slug, ep.episode_num, "warning",
                f"Artifact in script: {desc}",
                f"Found {len(matches)} occurrence(s) of: {desc}. "
                f"Sample: '{str(sample)[:100]}'",
            ))


def check_required_sections(ep: EpisodeReview, info: dict) -> None:
    """Check that required sections are present in the digest.

    Skips the check when the episode was produced in slow news mode, since
    slow news episodes use a different structure (evergreen segments) and
    aren't expected to have the same sections as regular episodes.
    """
    required = info.get("required_sections", [])
    if not required or not ep.digest_text:
        return

    # Skip for slow news episodes — different episode structure
    counters = ep.metrics.get("counters", {}) if ep.metrics else {}
    if counters.get("slow_news_mode"):
        return

    text_lower = ep.digest_text.lower()
    for section in required:
        if section.lower() not in text_lower:
            ep.issues.append(Issue(
                ep.show_slug, ep.episode_num, "warning",
                f"Missing section: {section}",
                f"Required section '{section}' not found in digest. "
                f"Episode may be missing expected content.",
            ))


def check_repetition(ep: EpisodeReview) -> None:
    """Check for excessive repetition within the episode."""
    text = ep.tts_text or ep.digest_text
    if not text:
        return

    words = text.split()
    if len(words) < 100:
        return

    from collections import Counter
    # Check 3-word phrases for repetition
    trigrams = [" ".join(words[i:i+3]).lower() for i in range(len(words) - 2)]
    counts = Counter(trigrams)

    # Skip common phrases, pronunciation expansions (single-letter words from
    # TTS abbreviation splitting like TFSA -> "t f s a"), and intentional
    # repetition in language-learning shows ("repeat after me", host-prefixed
    # variants like "olya: repeat after", and bilingual teaching patterns).
    skip_phrases = {
        "of the the", "in the the", "and the the", "the the the",
        "repeat after me", "repeat after me.", "repeat after me:",
    }
    # Patterns that indicate intentional pedagogical repetition, not LLM loops.
    # Covers host-prefixed variants (e.g. "olya: repeat after") and common
    # language-learning drill phrases.
    _PEDAGOGICAL_PATTERNS = [
        re.compile(r"^\w+: repeat"),             # "olya: repeat after"
        re.compile(r"^repeat after \w+"),          # "repeat after olya"
        re.compile(r"^let's practice"),            # "let's practice saying"
        re.compile(r"^now say"),                   # "now say it"
        re.compile(r"^try saying"),                # "try saying this"
        re.compile(r"^\w+: now let's"),            # "olya: now let's"
        re.compile(r"^\w+: давайте"),              # Russian: "let's"
        re.compile(r"^повторяйте за"),             # Russian: "repeat after"
        # Translation patterns — inherent to bilingual language-learning shows
        re.compile(r"^that means"),               # "that means [translation]"
        re.compile(r"^it means"),                 # "it means [translation]"
        re.compile(r"^\w+: that means"),          # "olya: that means"
        re.compile(r"^\w+: it means"),            # "olya: it means"
        re.compile(r"^means i am"),               # tail of "that means I am..."
        re.compile(r"^means the \w+"),            # tail of "that means the..."
    ]
    # Single-letter trigrams are TTS pronunciation splits (e.g. "f s d", "e s a").
    # Also match "the a i", "an a i", "your t f" — article/pronoun + split abbreviation.
    _SINGLE_LETTER_TRIGRAM = re.compile(r"^[a-z] [a-z] [a-z]$")
    _ABBREV_CONTEXT = re.compile(r"^(?:the|an|a|of|your|my|our|its|and) [a-z] [a-z]$")

    for phrase, count in counts.most_common(10):
        if phrase in skip_phrases:
            continue
        if _SINGLE_LETTER_TRIGRAM.match(phrase):
            continue
        if _ABBREV_CONTEXT.match(phrase):
            continue
        if any(p.match(phrase) for p in _PEDAGOGICAL_PATTERNS):
            continue
        if count >= 5:
            ep.issues.append(Issue(
                ep.show_slug, ep.episode_num, "warning",
                f"Excessive repetition: '{phrase}' ({count}x)",
                f"The phrase '{phrase}' appears {count} times, "
                f"suggesting possible LLM hallucination or loop.",
            ))
            break  # One is enough


def check_cross_episode_duplicates(episodes: List[EpisodeReview]) -> None:
    """Check for duplicate stories across different shows on the same day."""
    if len(episodes) < 2:
        return

    # Extract headlines from each episode
    ep_headlines: dict[str, list[str]] = {}
    for ep in episodes:
        if not ep.digest_text:
            continue
        headlines = []
        for line in ep.digest_text.splitlines():
            line = line.strip()
            # Match numbered items or ### headers
            m = re.match(r"(?:\d+\.\s+\*{0,2})(.+?)(?:\*{0,2}\s*[—–-]|\s*$)", line)
            if m and len(m.group(1)) > 20:
                headlines.append(m.group(1).strip().lower())
            elif line.startswith("### ") and len(line) > 10:
                headlines.append(line[4:].strip().lower())
        ep_headlines[f"{ep.show_slug}:{ep.episode_num}"] = headlines

    # Simple overlap detection (word-based)
    keys = list(ep_headlines.keys())
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            h1 = ep_headlines.get(keys[i], [])
            h2 = ep_headlines.get(keys[j], [])
            duplicates = []
            for a in h1:
                a_words = set(a.split())
                for b in h2:
                    b_words = set(b.split())
                    if len(a_words) < 4 or len(b_words) < 4:
                        continue
                    overlap = len(a_words & b_words) / max(len(a_words | b_words), 1)
                    if overlap > 0.6:
                        duplicates.append((a[:60], b[:60]))

            if len(duplicates) >= 3:
                slug_i = keys[i].split(":")[0]
                ep_i = int(keys[i].split(":")[1])
                slug_j = keys[j].split(":")[0]
                for ep in episodes:
                    if ep.show_slug == slug_i and ep.episode_num == ep_i:
                        ep.issues.append(Issue(
                            ep.show_slug, ep.episode_num, "info",
                            f"Significant story overlap with {slug_j}",
                            f"Found {len(duplicates)} overlapping stories with {slug_j}. "
                            f"Example: '{duplicates[0][0]}...'",
                        ))
                        break


# ---------------------------------------------------------------------------
# Additional quality checks
# ---------------------------------------------------------------------------

def check_transition_duplication(ep: EpisodeReview) -> None:
    """Detect duplicate transition sentences (line N ends with same sentence that line N+1 starts with).

    This is the TST Ep419 bug pattern: the LLM writes a transition tease at the
    end of one paragraph, then repeats it verbatim as the opener of the next.
    """
    text = ep.tts_text or ep.digest_text
    if not text:
        return

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) < 2:
        return

    def _normalize(s: str) -> str:
        # Strip host prefixes and whitespace
        s = re.sub(r"^(?:Host|Olya|Patrick)\s*:\s*", "", s, flags=re.IGNORECASE)
        return s.lower().strip()

    def _sentence_words(s: str) -> set:
        return set(re.findall(r"\b[a-z]+\b", s.lower()))

    dup_count = 0
    for i in range(len(lines) - 1):
        line_a = _normalize(lines[i])
        line_b = _normalize(lines[i + 1])
        if not line_a or not line_b:
            continue

        words_a = _sentence_words(line_a)
        words_b = _sentence_words(line_b)
        if len(words_a) < 4 or len(words_b) < 4:
            continue

        # Case 1: entire line is near-duplicate (high word overlap).
        # Use Jaccard similarity but also check containment — if the shorter
        # line's words are almost entirely in the longer line, it's a dup
        # even if the longer line adds extra words.
        intersection = words_a & words_b
        union = words_a | words_b
        jaccard = len(intersection) / max(len(union), 1)
        smaller = min(len(words_a), len(words_b))
        containment = len(intersection) / max(smaller, 1)
        if jaccard >= 0.75 or (containment >= 0.85 and len(intersection) >= 5):
            dup_count += 1
            continue

        # Case 2: line A ends with a sentence that matches line B's opening
        sentences_a = re.split(r'(?<=[.!?])\s+', line_a)
        if len(sentences_a) >= 2:
            last_sent = sentences_a[-1]
            last_words = _sentence_words(last_sent)
            # Compare last sentence of A to full line B (or first sentence of B)
            sentences_b = re.split(r'(?<=[.!?])\s+', line_b)
            first_b_words = _sentence_words(sentences_b[0])
            if len(last_words) >= 4 and len(first_b_words) >= 4:
                sent_overlap = len(last_words & first_b_words) / max(len(last_words | first_b_words), 1)
                if sent_overlap >= 0.70:
                    dup_count += 1

    if dup_count >= 2:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "warning",
            f"Duplicate transitions ({dup_count} instances)",
            f"Found {dup_count} consecutive line pairs with near-duplicate content. "
            f"The LLM is repeating transition sentences across paragraph boundaries.",
            file_path=str(ep.tts_path or ep.digest_path or ""),
        ))
    elif dup_count == 1:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "info",
            "Possible duplicate transition (1 instance)",
            "One consecutive line pair has near-duplicate content.",
            file_path=str(ep.tts_path or ep.digest_path or ""),
        ))


def check_slow_news_leakage(ep: EpisodeReview) -> None:
    """Detect leaked slow-news-day language in episode text.

    Slow news episodes should be indistinguishable from normal episodes.
    """
    text = ep.tts_text or ep.digest_text
    if not text:
        return

    leakage_patterns = [
        (r"(?i)\bslow\s+news\s+day\b", "slow news day"),
        (r"(?i)\bslow\s+news\s+edition\b", "slow news edition"),
        (r"(?i)\blighter\s+(?:than\s+usual|news\s+day)\b", "lighter than usual"),
        (r"(?i)\bfewer\s+stories?\s+than\s+usual\b", "fewer stories than usual"),
        (r"(?i)\bnews\s+is\s+(?:slow|light|quiet)\b", "news is slow/light/quiet"),
        (r"(?i)\bnot\s+(?:much|a\s+lot\s+of)\s+news\b", "not much news"),
        (r"(?i)\bquiet\s+news\s+day\b", "quiet news day"),
        (r"(?i)\[Slow\s+News", "[Slow News label"),
    ]

    for pattern, desc in leakage_patterns:
        matches = re.findall(pattern, text)
        if matches:
            ep.issues.append(Issue(
                ep.show_slug, ep.episode_num, "warning",
                f"Slow news language leaked: '{desc}'",
                f"Episode contains '{desc}' language ({len(matches)} occurrence(s)). "
                f"Slow news episodes should not reveal they are slow news days.",
                file_path=str(ep.tts_path or ep.digest_path or ""),
            ))
            break  # One is enough


def check_intro_outro(ep: EpisodeReview) -> None:
    """Verify that the podcast script has both an intro and closing section."""
    text = ep.tts_text
    if not text:
        return

    text_lower = text.lower()
    words = text.split()
    if len(words) < 50:
        return  # Too short to meaningfully check

    # Check that the script starts with a proper intro.
    # NOTE: The TTS text has "Host:" prefixes stripped by clean_podcast_script()
    # (they're not meant to be spoken), so we check for intro patterns instead.
    first_lines = text_lower[:500]
    intro_patterns = [
        r"welcome to", r"thanks? for tuning", r"thanks? for joining",
        r"good (morning|afternoon|evening)", r"episode\s+\w+",
        r"it'?s\s+(january|february|march|april|may|june|july|august|september|october|november|december)",
        r"i'?m\s+(patrick|olya)", r"добро пожаловать", r"привет",
        r"здравствуйте", r"let'?s\s+dive",
    ]
    has_intro = any(re.search(p, first_lines) for p in intro_patterns)
    if not has_intro:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "info",
            "Script may be missing intro greeting",
            "The first 500 characters don't contain a recognizable intro pattern "
            "(e.g. 'Welcome to', 'Thanks for tuning in', host name). "
            "The episode may start abruptly.",
            file_path=str(ep.tts_path),
        ))

    # Check the script tail for closing indicators. The window must cover
    # the code-appended post-sign-off tail (rotating network cross-promo +
    # summaries CTA + AI disclosure — up to ~700 chars since July 16 2026),
    # which pushed the real spoken closing out of the old 500-char window
    # and fired this info on 6 of 9 shows in the July 21 audit.
    last_text = text_lower[-1500:]
    closing_indicators = [
        "tomorrow", "next episode", "next time", "see you",
        "until then", "that's it for", "that's all for",
        "thanks for listening", "thanks for tuning",
        "до свидания", "до встречи", "до завтра",
        "subscribe", "follow",
    ]
    has_closing = any(ind in last_text for ind in closing_indicators)
    if not has_closing:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "info",
            "Script may be missing closing section",
            "No closing indicators found in the last 500 characters. "
            "Episode may end abruptly without a proper sign-off.",
            file_path=str(ep.tts_path),
        ))


def check_pipeline_metrics(ep: EpisodeReview) -> None:
    """Check pipeline performance metrics for anomalies."""
    if not ep.metrics:
        return

    counters = ep.metrics.get("counters", {})
    stages = ep.metrics.get("stages", [])

    # Check for excessive LLM retries
    retry_stages = [s for s in stages if "retry" in s.get("name", "").lower()]
    if len(retry_stages) >= 3:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "warning",
            f"Excessive LLM retries ({len(retry_stages)} retry stages)",
            f"The pipeline required {len(retry_stages)} retry stages, "
            f"indicating the LLM struggled to produce acceptable output. "
            f"This may indicate prompt issues or model degradation.",
        ))

    # Check total pipeline duration
    total_duration = counters.get("total_duration_s")
    if total_duration and total_duration > 2400:  # 40 minutes
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "warning",
            f"Pipeline unusually slow ({total_duration:.0f}s)",
            f"Total pipeline took {total_duration:.0f}s ({total_duration/60:.1f} min). "
            f"Normal is under 30 minutes. Check for LLM timeouts or TTS issues.",
        ))

    # Check if slow_news_mode was active — informational
    slow_news = counters.get("slow_news_mode")
    if slow_news:
        trigger = counters.get("slow_news_trigger", "unknown")
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "info",
            f"Slow news mode active (trigger: {trigger})",
            f"This episode was produced in slow news mode (trigger: {trigger}). "
            f"Verify it sounds natural and doesn't reveal the slow news status.",
        ))

    # Check article count — too few may indicate feed issues. Narrative
    # (topic-queue) shows fetch zero articles BY DESIGN — the July 21
    # audit warned "Zero articles fetched: RSS feeds may be down" on
    # First Principles and Unintended Consequences every day.
    if SHOW_REGISTRY.get(ep.show_slug, {}).get("narrative"):
        return
    article_count = counters.get("article_count")
    if article_count is None:
        article_count = counters.get("articles_fetched")
    if article_count is not None and article_count == 0:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "warning",
            "Zero articles fetched",
            "The pipeline fetched zero articles. RSS feeds may be down "
            "or the news sources may have changed their format.",
        ))
    elif article_count is not None and article_count <= 2:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "info",
            f"Very few articles fetched ({article_count})",
            f"Only {article_count} article(s) were available. Content may be thin.",
        ))

    # Grok Imagine generated 0 images while the show was opted in.
    # Operator caught (TST Ep465, May 6 2026) the slideshow silently
    # falling back to the cover when the API rejected the ``size``
    # parameter. The fix landed in PR #322; this check makes any
    # future failure mode (auth lapse, rate limit, model retirement)
    # surface as a daily-review warning instead of needing a manual
    # log dive.
    image_provider = (counters.get("image_provider") or "pexels").lower()
    if image_provider in ("grok", "hybrid"):
        gen_count = counters.get("grok_images_generated")
        if isinstance(gen_count, int) and gen_count == 0:
            failures = counters.get("grok_image_failures") or []
            sample = failures[0] if failures else "(no failure detail)"
            ep.issues.append(Issue(
                ep.show_slug, ep.episode_num, "warning",
                "Grok Imagine produced 0 images (slideshow fell back to cover)",
                f"The show is configured with image_provider={image_provider!r} "
                f"but the Grok Imagine API generated 0 images on this run, so "
                f"the YouTube long-form / Shorts slideshow used only the show "
                f"cover. First failure: {sample}. Check engine.grok_imagine "
                f"logs and the API response shape.",
            ))

    # YouTube upload failures — long-form is the larger surface so a
    # silent failure there matters. ``youtube_long_error`` / `_short_error`
    # are surfaced into metrics by ``_publish_youtube`` so the operator
    # gets daily visibility without log-diving. Operator caught the
    # ``invalidDescription`` regression (May 2026) on a manual metrics
    # check; this check makes it automatic.
    for kind in ("long", "short"):
        err = counters.get(f"youtube_{kind}_error")
        if not err:
            continue
        msg = err.get("message", "")[:200] if isinstance(err, dict) else str(err)[:200]
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "warning",
            f"YouTube {kind}-form upload failed",
            f"The {kind}-form video upload failed: {msg}. Check the "
            f"engine.youtube logs for the full stack trace and the YouTube "
            f"Data API quota dashboard.",
        ))


def check_story_duplication(ep: EpisodeReview) -> None:
    """Detect the same story being told twice within a single episode.

    Uses proper-noun signal extraction to find non-adjacent paragraphs
    covering the same topic.
    """
    text = ep.tts_text or ep.digest_text
    if not text:
        return

    # Split into paragraph blocks (separated by blank lines or host prefixes)
    blocks = re.split(r"\n\s*\n|\n(?=(?:Host|Olya|Patrick)\s*:)", text, flags=re.IGNORECASE)
    blocks = [b.strip() for b in blocks if len(b.strip()) > 100]

    if len(blocks) < 3:
        return

    # Extract proper noun signals from each block
    def _extract_signals(block: str) -> set:
        # Remove host prefixes
        clean = re.sub(r"^(?:Host|Olya|Patrick)\s*:\s*", "", block, flags=re.IGNORECASE | re.MULTILINE)
        # Find multi-word proper noun phrases (consecutive capitalized words)
        phrases = set()
        for m in re.finditer(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\b", clean):
            phrase = m.group(1)
            # Skip generic phrases
            if phrase.lower() not in {"the united states", "new york", "first principles"}:
                phrases.add(phrase.lower())
        # Find individual proper nouns (single capitalized words, 4+ chars)
        for m in re.finditer(r"\b([A-Z][a-z]{3,})\b", clean):
            word = m.group(1).lower()
            if word not in {"this", "that", "host", "today", "here", "well",
                           "just", "first", "they", "their", "there", "these",
                           "before", "after", "about", "also", "still", "really",
                           "episode", "podcast", "next", "last", "meanwhile"}:
                phrases.add(word)
        return phrases

    block_signals = [_extract_signals(b) for b in blocks]

    # Compare non-adjacent blocks (skip intro [0] and outro [-1])
    dup_pairs = 0
    for i in range(1, len(blocks) - 1):
        for j in range(i + 2, len(blocks) - 1):
            if not block_signals[i] or not block_signals[j]:
                continue
            overlap = block_signals[i] & block_signals[j]
            union = block_signals[i] | block_signals[j]
            if len(overlap) >= 3 and len(overlap) / max(len(union), 1) >= 0.5:
                dup_pairs += 1

    if dup_pairs >= 2:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "warning",
            f"Possible story duplication ({dup_pairs} block pairs)",
            f"Found {dup_pairs} pairs of non-adjacent paragraph blocks with "
            f"high proper-noun overlap. The same story may be covered twice.",
            file_path=str(ep.tts_path or ep.digest_path or ""),
        ))


def check_content_freshness(episodes: List[EpisodeReview], target_date: datetime.date) -> None:
    """Check for signs of content repetition and stale content using metrics.

    Flags episodes where:
    - cross_episode_repeats is high (content tracker found many recent duplicates)
    - slow_news_mode triggered for 3+ consecutive days (chronic staleness)
    - The same hook/lead story appeared in consecutive episodes
    """
    for ep in episodes:
        counters = ep.metrics.get("counters", {}) if ep.metrics else {}

        # High cross-episode repeats means the LLM is recycling stories
        repeats = counters.get("cross_episode_repeats", 0)
        if repeats >= 5:
            ep.issues.append(Issue(
                ep.show_slug, ep.episode_num, "warning",
                f"High cross-episode repetition ({repeats} stories)",
                f"The content tracker found {repeats} stories in this episode that were "
                f"already covered in recent episodes. This indicates the show may be "
                f"repeating content across days. Check that {{recent_content_summary}} is "
                f"wired into the digest prompt (shows/prompts/{{slug}}_digest.txt) and "
                f"that the content tracker JSON is being updated correctly.\n"
                f"  Config: shows/{ep.show_slug}.yaml\n"
                f"  Prompt: shows/prompts/{ep.show_slug}_digest.txt\n"
                f"  Tracker: digests/{ep.show_slug}/{ep.show_slug}_content_tracker.json",
            ))

        # Check for chronic slow news mode by looking at recent metrics
        if counters.get("slow_news_mode"):
            output_dir = SHOW_REGISTRY.get(ep.show_slug, {}).get("output_dir", "")
            if output_dir:
                metrics_dir = PROJECT_ROOT / output_dir
                recent_slow = 0
                for d in range(1, 6):
                    # NOTE: the glob below is not filtered to this date
                    # (pre-existing; the per-day loop re-reads every file).
                    for mf in metrics_dir.glob("metrics_ep*.json"):
                        try:
                            m = json.loads(mf.read_text())
                            if m.get("counters", {}).get("slow_news_mode"):
                                recent_slow += 1
                                break
                        except Exception:
                            pass
                if recent_slow >= 3:
                    ep.issues.append(Issue(
                        ep.show_slug, ep.episode_num, "warning",
                        f"Chronic slow news mode ({recent_slow + 1} recent episodes)",
                        f"This show has been in slow news mode for {recent_slow + 1} of "
                        f"the last {recent_slow + 1} episodes. This may indicate stale RSS "
                        f"sources, an overly aggressive content tracker, or insufficient "
                        f"source diversity. Consider:\n"
                        f"  - Running a feed audit: python scripts/audit_feeds.py\n"
                        f"  - Adding more RSS sources to shows/{ep.show_slug}.yaml\n"
                        f"  - Expanding slow news segments: shows/segments/{ep.show_slug}.json\n"
                        f"  - Checking content tracker cooldown settings",
                    ))


# ---------------------------------------------------------------------------
# AI-powered review (optional, uses Grok)
# ---------------------------------------------------------------------------

# Known TTS phonetic artifacts — LLM-generated respellings intended as
# pronunciation hints.  These are cosmetic issues in the transcript copy,
# NOT factual errors in the audio (ElevenLabs pronounces the correct
# spelling correctly even when the transcript uses a phonetic form).
KNOWN_TTS_ARTIFACTS = {
    "nassa": "NASA",
    "nay-toe": "NATO",
    "nay toe": "NATO",
    "star-mer": "Starmer",
    "star mer": "Starmer",
    "chwen": "Qwen",
    "chwen three": "Qwen 3",
    "en-vidia": "Nvidia",
    "open-ay-eye": "OpenAI",
}


def flag_tts_artifacts(transcript_text: str) -> List[Dict]:
    """Identify likely TTS pronunciation artifacts in transcript text.

    Returns a list of ``{type, found, correct_spelling, severity}`` dicts.
    Reported at ``info`` severity so they surface in the review log without
    inflating the factual-error / warning counts.
    """
    found: List[Dict] = []
    if not transcript_text:
        return found
    lowered = transcript_text.lower()
    for artifact, correct in KNOWN_TTS_ARTIFACTS.items():
        if artifact in lowered:
            found.append({
                "type": "tts_artifact",
                "found": artifact,
                "correct_spelling": correct,
                "severity": "info",
            })
    return found


def check_tts_artifacts(ep: EpisodeReview) -> None:
    """Report TTS phonetic artifacts as info-level issues on the episode."""
    text = ep.tts_text or ep.digest_text or ""
    artifacts = flag_tts_artifacts(text)
    for art in artifacts:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "info",
            "TTS phonetic artifact",
            f"transcript contains '{art['found']}' (likely phonetic spelling of '{art['correct_spelling']}') — "
            f"cosmetic issue only, audio pronunciation is unaffected",
        ))


def check_hallucination_patterns(ep: EpisodeReview) -> None:
    """
    Static, cheap pattern detection for common LLM hallucinations and artifacts
    observed in production (especially May 29 2026 incidents: fabricated claims,
    garbled names, abrupt scenario shifts, repetition loops).
    This runs on every review and complements the full AI review pass.
    Helps prevent/flag the exact classes of issues that reached listeners.
    """
    text = (ep.tts_text or ep.digest_text or "").lower()
    if not text:
        return

    findings = []

    # Repeated filler phrases that indicate loops (seen across multiple shows)
    fillers = ["now let us", "federal-provincial statements", "impact assessment act"]
    for phrase in fillers:
        count = text.count(phrase)
        if count >= 5:
            findings.append(f"Excessive repetition of '{phrase}' ({count}x) — likely LLM loop/hallucination")

    # Garbled proper nouns that destroy credibility (direct from May 29 review log)
    garbles = [
        ("nay-toe", "NATO"),
        ("nassa", "NASA"),
        ("chwen", "Qwen"),
        ("en-vidia", "Nvidia"),
    ]
    for bad, good in garbles:
        if bad in text:
            findings.append(f"Garble '{bad}' (should be '{good}') — breaks coherence and signals poor generation")

    # Abrupt unexplained mid-episode scenario shifts (Env Intel Ep038)
    if ("client-meeting" in text or "hypothetical client" in text) and len(text) > 3000:
        findings.append("Abrupt mid-episode jump into hypothetical consulting scenario without setup — harms flow (known quality killer)")

    if findings:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "warning",
            "LLM hallucination / generation artifact pattern detected",
            " | ".join(findings) + ". These patterns have previously produced critical review failures and listener-facing problems. Strongly consider re-generation or deletion.",
            file_path=str(ep.tts_path or ep.digest_path),
        ))


def _load_reviewer_settings(show_slug: str) -> tuple[str, int, float]:
    """Return (model, max_tokens, temperature) for reviewing this show.

    Reads the show's YAML so the reviewer inherits ``llm.reviewer_*`` from
    ``shows/_defaults.yaml`` (or any per-show override). Falls back to
    the historical hardcoded values if the config can't be loaded.
    """
    # grok-4.3 with the 2026-08-18 revert of the same-day 4.6 upgrade.
    # The grok-4.3 branch below keeps redirect-parity (effort none) with
    # the retired grok-4-1-fast-non-reasoning slug this replaced.
    default_model = "grok-4.3"
    default_tokens = 1500
    default_temp = 0.3
    try:
        from engine.config import load_config
        cfg = load_config(PROJECT_ROOT / "shows" / f"{show_slug}.yaml")
        llm = cfg.llm
        return (
            getattr(llm, "reviewer_model", "") or default_model,
            int(getattr(llm, "reviewer_max_tokens", 0) or default_tokens),
            float(getattr(llm, "reviewer_temperature", 0.0) or default_temp),
        )
    except Exception:
        return default_model, default_tokens, default_temp


#: Reviewer models that must run at LOW reasoning effort. The audit is a
#: time-boxed job and these models blow the request timeout at their default
#: effort on a task that is a structured YES/NO plus a score. Any successor
#: in this family inherits the setting rather than silently reverting to
#: default — see the 2026-08-21 note at the call site.
_LOW_EFFORT_REVIEWER_PREFIXES = ("grok-4.6", "grok-4.7")

#: Where the reviewer's spend is recorded. Oct 2 2026: the audit reviewed
#: up to CATCH_UP_MAX_PER_RUN episodes a day on Grok and recorded the cost
#: nowhere — the dashboard rollup derives its file list from the show
#: directories, so a cost with no show had no home. ``digests/_review`` is
#: a virtual cost slug (scripts/generate_dashboard.py _VIRTUAL_COST_SLUGS),
#: whitelisted in daily-audit.yml's safe-commit add-paths.
REVIEW_COST_DIR = PROJECT_ROOT / "digests" / "_review"

#: One entry per Grok call made by this process: model + token counts.
_REVIEW_USAGE: List[Dict] = []


def _record_review_call(resp, model: str) -> None:
    """Accumulate one reviewer response's usage for the run's credit file."""
    usage = getattr(resp, "usage", None)
    if usage is None:
        return
    from engine.tracking import billed_usage
    details = getattr(usage, "prompt_tokens_details", None)
    cached = int(getattr(details, "cached_tokens", 0) or 0) if details is not None else 0
    if not cached:
        cached = int(getattr(usage, "cached_tokens", 0) or 0)
    _REVIEW_USAGE.append({
        "model": str(model or ""),
        "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
        "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
        "cached_tokens": cached,
        **billed_usage(usage),
    })


def write_review_credit_file(
    target_date: datetime.date,
    calls: Optional[List[Dict]] = None,
    out_dir: Optional[Path] = None,
    run_day: Optional[datetime.date] = None,
) -> Optional[Path]:
    """Write ONE ``credit_usage_<run day>_review.json`` for this run.

    The file is keyed by the RUN day (the day the spend happened), not the
    reviewed date. A second run on the same day (cron + a manual dispatch)
    MERGES into the existing file — prior token totals are re-recorded,
    this run's calls are added, ``review.runs`` increments — so the day's
    spend is never overwritten and never duplicated. Each Grok call is
    one reviewed episode; ``review.calls`` is the episode count, and the
    dashboard counts the file toward ``review``/``total``, never
    ``episodes``. No calls = no file.
    """
    calls = list(_REVIEW_USAGE if calls is None else calls)
    if not calls:
        return None
    try:
        from engine.tracking import create_tracker, record_llm_usage, save_usage
    except Exception as exc:  # pragma: no cover — engine missing on an odd checkout
        logger.warning("Could not import engine.tracking for review cost: %s", exc)
        return None
    out_dir = Path(out_dir) if out_dir else REVIEW_COST_DIR
    day = run_day or network_today()
    filename = f"credit_usage_{day.isoformat()}_review.json"
    path = out_dir / filename

    tracker = create_tracker("Episode Review", 0)
    tracker["date"] = day.isoformat()
    prior_runs = 0
    prior_calls = 0
    if path.exists():
        try:
            prior = json.loads(path.read_text(encoding="utf-8"))
            prior_review = prior.get("review") or {}
            prior_runs = int(prior_review.get("runs", 0) or 0)
            prior_calls = int(prior_review.get("calls", 0) or 0)
            step = ((prior.get("services") or {}).get("grok_api") or {}).get("episode_review") or {}
            if step.get("prompt_tokens") or step.get("completion_tokens"):
                record_llm_usage(
                    tracker, "episode_review",
                    int(step.get("prompt_tokens", 0) or 0),
                    int(step.get("completion_tokens", 0) or 0),
                    model=str(step.get("model") or ""),
                    cached_tokens=int(step.get("cached_tokens", 0) or 0),
                    billed=step,
                )
                # Keep what the earlier run was billed: re-pricing its tokens
                # would undo xAI's own figure.
                if step.get("billed_calls"):
                    kept = tracker["services"]["grok_api"]["episode_review"]
                    kept["estimated_cost_usd"] = float(step.get("estimated_cost_usd", 0) or 0)
                    kept["billed_calls"] = int(step["billed_calls"])
        except Exception as exc:  # noqa: BLE001 — a corrupt file starts fresh
            logger.warning("Ignoring unreadable %s: %s", path, exc)
            prior_runs = prior_calls = 0
    for call in calls:
        record_llm_usage(
            tracker, "episode_review",
            int(call.get("prompt_tokens", 0) or 0),
            int(call.get("completion_tokens", 0) or 0),
            model=str(call.get("model") or ""),
            cached_tokens=int(call.get("cached_tokens", 0) or 0),
            billed=call,
        )
    tracker["review"] = {
        "runs": prior_runs + 1,
        "calls": prior_calls + len(calls),
        "last_target_date": target_date.isoformat(),
    }
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not create %s: %s", out_dir, exc)
        return None
    return save_usage(tracker, out_dir, filename=filename)


_SOURCE_DOMAIN_RE = re.compile(r"(?im)^\s*(?:[-*]\s*)?\**Source:?\**\s*\[([^\]]{2,60})\]\(https?://")
_BOLD_ITEM_RE = re.compile(r"(?m)^\s*(?:\d+\.\s*)?\*\*([^*\n]{3,110})\*\*")


def _real_names_preamble(digest_text: str, limit: int = 40) -> str:
    """A short list of the names the digest itself vouches for — its Source
    publishers and its bold item titles — so the reviewer does not grade a
    real outlet or a real product name as a garble (Nov 3 2026)."""
    if not digest_text:
        return ""
    names: List[str] = []
    for m in _SOURCE_DOMAIN_RE.finditer(digest_text):
        name = m.group(1).strip()
        if name and name not in names:
            names.append(name)
    for m in _BOLD_ITEM_RE.finditer(digest_text):
        title = m.group(1).strip().rstrip(":")
        outlet = title.rsplit(":", 1)[-1].strip() if ":" in title else ""
        for cand in (outlet,):
            if cand and len(cand) <= 40 and cand not in names:
                names.append(cand)
        if len(names) >= limit:
            break
    if not names:
        return ""
    return ("REAL NAMES IN THIS EPISODE (publishers and titles from the episode's "
            "own sources — not errors, not garbles): " + "; ".join(names[:limit]) + "\n\n")


def _verified_claims_preamble(claims_path: Optional[Path], limit: int = 40) -> str:
    """The episode's claims the gate VERIFIED against their cited sources,
    handed to the reviewer as facts it may not dispute from memory (Nov 3
    2026). The model's training data lags the 24-hour cycle; a verified
    claim that contradicts it is the model's error, not the episode's."""
    if not claims_path or not claims_path.exists():
        return ""
    try:
        data = json.loads(claims_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — a malformed ledger is not the review's problem
        return ""
    entries = data.get("claims") if isinstance(data, dict) else data
    if not isinstance(entries, list):
        return ""
    claims: List[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        status = str(entry.get("status") or "")
        text = " ".join(str(entry.get("claim") or "").split())
        if status.startswith("verified") and text and text not in claims:
            claims.append(text)
        if len(claims) >= limit:
            break
    if not claims:
        return ""
    return ("VERIFIED CLAIMS (each checked against its cited source before publication; "
            "do NOT dispute these from memory — a claim here that contradicts what you "
            "remember is newer than your training data):\n"
            + "\n".join(f"- {c}" for c in claims) + "\n\n")


# ---------------------------------------------------------------------------
# The AI review as an instrument (Nov 3 2026)
# ---------------------------------------------------------------------------
#
# The reviewer's 1-10 is the network's only daily editorial number. It read
# flat at 6.1-6.2 from Sep 21, and 12 of 75 INCOHERENT criticals in the 16
# days to Nov 2 were artifacts of the instrument. Every YES now quotes the
# sentence it is about, and the quote must be FOUND in the text the reviewer
# read (engine.claims.fuzzy_contains — string matching, no model call). A
# flag with no quote, or a quote the text does not contain, is downgraded to
# info and counted as ungrounded: a mechanical precision floor.

#: (check, severity when grounded). Order is the reply's order.
AUDIT_FINDING_CHECKS = (
    ("FACTUAL_ERRORS", "warning"),
    ("INCOHERENT", "critical"),
    ("REPETITIVE", "critical"),
    ("OFF_TOPIC", "warning"),
    ("TONE_BREAK", "warning"),
    ("INCOMPLETE", "warning"),
)
#: Every YES/NO the reply carries. FACTUAL_DOUBT is a note by design (the
#: reviewer's memory only) and is never a finding, grounded or not.
AUDIT_CHECKS = tuple(c for c, _ in AUDIT_FINDING_CHECKS) + ("FACTUAL_DOUBT",)
#: A quote shorter than this is a phrase, not the sentence the flag is about
#: — "Spam" is in the text and grounds nothing.
AUDIT_QUOTE_MIN_WORDS = 4

_LEADING_QUOTE_RE = re.compile(
    r"^[\"“„«](?P<q>.+?)[\"”“»]\s*(?:[—–-]\s*.*)?$")
_ANY_DOUBLE_QUOTE_RE = re.compile(r"[\"“„«]([^\"“”„«»\n]{3,800})[\"”“»]")
_ANY_SINGLE_QUOTE_RE = re.compile(r"(?<!\w)['‘]([^'‘’\n]{3,800}?)['’](?!\w)")
_ELLIPSIS_RE = re.compile(r"\s*\[?(?:\.{3}|…)\]?\s*")


def _check_line(review_text: str, check: str) -> Optional[tuple]:
    """``(verdict, rest)`` for one check's line of the reply, or None.

    Tolerates the bold markers a model adds (``**INCOHERENT:** YES``)."""
    m = re.search(
        rf"(?<![A-Z_]){check}\**\s*:\s*\**\s*(YES|NO)\b\**(.*)",
        review_text, re.IGNORECASE)
    if not m:
        return None
    rest = re.sub(r"^[\s*]*(?:[—–:-]\s*)?", "", m.group(2)).strip()
    return m.group(1).upper() == "YES", rest


def _quote_candidates(rest: str) -> List[str]:
    """Every quoted span in a flag's explanation, the leading one first."""
    spans: List[str] = []
    m = _LEADING_QUOTE_RE.match(rest)
    if m:
        spans.append(m.group("q"))
    spans.extend(_ANY_DOUBLE_QUOTE_RE.findall(rest))
    spans.extend(_ANY_SINGLE_QUOTE_RE.findall(rest))
    return spans


def quote_is_grounded(quote: str, text: str) -> bool:
    """True when *quote* is a sentence-sized span found in *text*.

    An elided quote ("first part … last part") is grounded when every
    fragment of three words or more is found; the whole must still reach
    ``AUDIT_QUOTE_MIN_WORDS``."""
    from engine.claims import fuzzy_contains
    fragments = [f.strip(" \"'“”‘’") for f in _ELLIPSIS_RE.split(quote or "")]
    fragments = [f for f in fragments if f]
    if sum(len(f.split()) for f in fragments) < AUDIT_QUOTE_MIN_WORDS:
        return False
    checked = [f for f in fragments if len(f.split()) >= 3]
    return bool(checked) and all(fuzzy_contains(f, text) for f in checked)


def parse_review_reply(review_text: str, reviewed_text: str) -> dict:
    """The reviewer's reply as data: score, summary, YES/NO per check, and
    each YES finding with its quote grounded (or not) in *reviewed_text*.

    Pure — no model call — so a fixture reply can be scored in a test."""
    score: Optional[int] = None
    m = re.search(r"QUALITY_SCORE\**\s*:\s*\**\s*\[?\s*(\d+(?:\.\d+)?)", review_text or "")
    if m:
        value = int(float(m.group(1)) + 0.5)
        score = value if 1 <= value <= 10 else None
    summary_m = re.search(r"SUMMARY\**\s*:\s*\**\s*(.+)", review_text or "")
    flags: Dict[str, bool] = {}
    findings: List[dict] = []
    severity_of = dict(AUDIT_FINDING_CHECKS)
    for check in AUDIT_CHECKS:
        line = _check_line(review_text or "", check)
        if line is None:
            continue
        yes, rest = line
        flags[check] = yes
        if not yes:
            continue
        grounded = any(quote_is_grounded(q, reviewed_text)
                       for q in _quote_candidates(rest))
        findings.append({
            "check": check,
            "severity": severity_of.get(check, "info"),
            "detail": rest,
            "grounded": grounded,
        })
    return {
        "score": score,
        "summary": summary_m.group(1).strip() if summary_m else "",
        "flags": flags,
        "findings": findings,
    }


def apply_review_reply(ep: EpisodeReview, review_text: str, reviewed_text: str) -> None:
    """Record one reviewer reply on the episode: the score, the flags, and
    an Issue per YES — at its severity when its quote is found in the text,
    as info when it is not."""
    parsed = parse_review_reply(review_text, reviewed_text)
    ep.ai_reviewed = True
    ep.quality_score = parsed["score"]
    ep.flags = dict(parsed["flags"])
    summary = parsed["summary"]

    for f in parsed["findings"]:
        check = f["check"]
        label = check.replace("_", " ").title()
        if check == "FACTUAL_DOUBT":
            # Nov 3 2026: a claim that contradicts only the reviewer's memory
            # is a note, never a finding — the claims gate checked it
            # against its source.
            ep.issues.append(Issue(
                ep.show_slug, ep.episode_num, "info",
                "AI review: Factual Doubt (reviewer memory only)",
                f["detail"],
            ))
            continue
        if f["grounded"]:
            ep.grounded_flags.append(check)
            ep.issues.append(Issue(
                ep.show_slug, ep.episode_num, f["severity"],
                f"AI review: {label}", f["detail"],
            ))
        else:
            ep.ungrounded_flags.append(check)
            ep.issues.append(Issue(
                ep.show_slug, ep.episode_num, "info",
                f"AI review: {label} (ungrounded — no quoted sentence found in the text)",
                f["detail"] or "(no explanation given)",
            ))

    quality_score = parsed["score"] or 0
    if quality_score > 0 and quality_score <= 3:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "critical",
            f"AI quality score: {quality_score}/10",
            f"Grok rated this episode {quality_score}/10. {summary}",
        ))
    elif quality_score > 0 and quality_score <= 5:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "warning",
            f"AI quality score: {quality_score}/10",
            f"Grok rated this episode {quality_score}/10. {summary}",
        ))
    elif quality_score > 0:
        ep.issues.append(Issue(
            ep.show_slug, ep.episode_num, "info",
            f"AI quality score: {quality_score}/10",
            summary,
        ))


def ai_review_episode(ep: EpisodeReview) -> None:
    """Use Grok to review episode quality. Requires GROK_API_KEY."""
    api_key = (os.getenv("GROK_API_KEY") or os.getenv("XAI_API_KEY") or "").strip()
    if not api_key:
        return

    # Nov 3 2026: the review reads the PROSE the script was written as, not
    # the TTS-normalised text. In the 16 days to Nov 2, 12 of 75 INCOHERENT
    # criticals named a pronunciation spelling ("ex A I", "Ess Pee See Ex",
    # "D N A"), a real publisher (shattered.io) or a real name (Musk's
    # "Spam" and "Gun Range" clusters) — artifacts of the instrument.
    text = ep.reader_text or ep.tts_text or ep.digest_text
    if not text:
        return
    real_names = _real_names_preamble(ep.digest_text)
    verified_claims = _verified_claims_preamble(ep.claims_path)

    # Truncate to avoid massive prompts — the AI reviewer only needs enough
    # text to assess quality, not the full transcript.  Truncate at a
    # sentence boundary to avoid mid-word cuts that confuse the reviewer.
    # Nov 3 2026: 24,000 — at 12,000, 17 of a week's 113 scripts were cut
    # (six of seven Modern Investing episodes at 83-93%), and the score was
    # a score of the excerpt.
    _REVIEW_CHAR_LIMIT = 24000
    _was_truncated = len(text) > _REVIEW_CHAR_LIMIT
    if _was_truncated:
        # Find the last sentence-ending punctuation before the limit
        truncated = text[:_REVIEW_CHAR_LIMIT]
        for end_char in [". ", ".\n", "! ", "!\n", "? ", "?\n"]:
            last_pos = truncated.rfind(end_char)
            if last_pos > _REVIEW_CHAR_LIMIT * 0.8:  # Don't cut too aggressively
                truncated = truncated[:last_pos + 1]
                break
        text = truncated + "\n\n[END OF REVIEW EXCERPT — full episode continues beyond this point]"

    prompt = (
        f"You are a podcast quality reviewer. Review this episode of '{ep.show_name}' "
        f"(Episode {ep.episode_num}, {ep.date}).\n\n"
        f"IMPORTANT CONTEXT: Today's date is {ep.date}. This is a valid, real date. "
        f"Do NOT flag the date itself as a factual error. These episodes are AI-generated "
        f"daily podcasts — the date and year are correct by definition.\n\n"
        f"CURRENT-REALITY GROUNDING (as of 2026): use these as your reference point "
        f"when judging factual accuracy. Do NOT flag any of the following as errors:\n"
        f"- US President: Donald Trump (inaugurated January 2025 for his second term)\n"
        f"- US Vice President: JD Vance\n"
        f"- UK Prime Minister: Keir Starmer (Labour)\n"
        f"- Canadian Prime Minister: check the episode content — leadership changed in 2025\n"
        f"Focus factual checks on VERIFIABLE content claims: numerical figures, scientific "
        f"facts, company/product details, dates of events, corporate announcements. Political "
        f"figures in their actual current roles are not errors. If a claim simply contradicts "
        f"your pre-2024 training data but is consistent with current 2026 reality, do NOT "
        f"flag it.\n\n"
        f"{'NOTE: The text below is a REVIEW EXCERPT that ends with [END OF REVIEW EXCERPT]. The full episode is LONGER than what you see here. Do NOT flag the episode as incomplete or abruptly ending. ONLY flag INCOMPLETE if the content itself contains obvious signs of being cut off mid-sentence within the body of the text.' if _was_truncated else ''}\n\n"
        f"{real_names}"
        f"{verified_claims}"
        f"TEXT:\n{text}\n\n"
        f"Check for these specific problems and rate each YES or NO:\n"
        f"1. FACTUAL_ERRORS: Does the episode contradict ITSELF, or contradict a source "
        f"it quotes or links, or get arithmetic wrong on its own numbers? "
        f"(Do NOT flag the episode date or year as an error.)\n"
        f"1b. FACTUAL_DOUBT: Does a claim contradict only YOUR OWN knowledge, with no "
        f"source in the episode disagreeing? Name it here, never under FACTUAL_ERRORS: "
        f"the episode is newer than you are and its claims were checked against their sources.\n"
        f"2. INCOHERENT: Are there sentences with no clear referent, or passages "
        f"that do not make sense? A publisher's name, a product or project name, "
        f"a model or code identifier, or a spelled-out acronym is NOT incoherence.\n"
        f"3. REPETITIVE: Is the same point made again in different words inside a "
        f"story, or does a deep-dive section re-tell a story the body already told? "
        f"(Restatement counts; a hook and the body that develops it do not.)\n"
        f"4. OFF_TOPIC: Is significant content unrelated to the show's topic?\n"
        f"5. TONE_BREAK: Are there abrupt tone shifts or inappropriate language?\n"
        f"6. INCOMPLETE: Does the episode feel like it ends abruptly or is missing sections?\n"
        f"7. QUALITY_SCORE: Rate overall quality 1-10. Calibration: 1-3 = "
        f"critical problems a listener would notice (broken audio script, "
        f"major factual errors); 4-5 = significant quality gaps (thin "
        f"coverage, heavy repetition); 6-7 = publishable with minor "
        f"caveats; 8-9 = strong episode; 10 = exemplary, no caveats.\n\n"
        f"EVERY YES MUST QUOTE: after YES, copy the one sentence the problem is in, "
        f"exactly as it appears in the TEXT above, inside double quotes, then say why. "
        f"A YES without a quoted sentence, or with a quote that is not in the TEXT, is "
        f"discarded — if you cannot point at the sentence, answer NO.\n\n"
        f"Format your response EXACTLY like this (one per line):\n"
        f"FACTUAL_ERRORS: YES/NO — [if YES: \"<the sentence, copied from the TEXT>\" — why]\n"
        f"FACTUAL_DOUBT: YES/NO — [if YES: \"<the sentence, copied from the TEXT>\" — why]\n"
        f"INCOHERENT: YES/NO — [if YES: \"<the sentence, copied from the TEXT>\" — why]\n"
        f"REPETITIVE: YES/NO — [if YES: \"<the sentence, copied from the TEXT>\" — why]\n"
        f"OFF_TOPIC: YES/NO — [if YES: \"<the sentence, copied from the TEXT>\" — why]\n"
        f"TONE_BREAK: YES/NO — [if YES: \"<the sentence, copied from the TEXT>\" — why]\n"
        f"INCOMPLETE: YES/NO — [if YES: \"<the sentence, copied from the TEXT>\" — why]\n"
        f"QUALITY_SCORE: [1-10]\n"
        f"SUMMARY: [1-2 sentence overall assessment]\n"
    )

    reviewer_model, reviewer_max_tokens, reviewer_temperature = _load_reviewer_settings(ep.show_slug)
    try:
        from openai import OpenAI
        # max_retries=0: same contract as engine.generator._call_grok
        # (2026-08-18 outage — the SDK's hidden internal retries tripled
        # every hang under the caller's own retry logic). Timeout raised
        # 120 -> 300 for the grok-4.6 reviewer (staged-grok-46-trial):
        # 4.6 reasons before answering, and 120s was tuned for the
        # effort-none 4.3 redirect this call used to ride.
        client = OpenAI(
            api_key=api_key, base_url="https://api.x.ai/v1",
            timeout=float(os.environ.get("NERRA_LLM_TIMEOUT_SECONDS", 300)),
            max_retries=0,
        )
        extra = {}
        if reviewer_model.startswith("grok-4.3"):
            # Parity with the retired-slug redirect this call ran on from
            # 2026-05-15 to 2026-08-18: grok-4-1-fast-non-reasoning mapped
            # to grok-4.3 with reasoning effort "none". Keep effort none so
            # the explicit pin changes nothing about the served review.
            extra["extra_body"] = {"reasoning_effort": "none"}
        elif reviewer_model.startswith(_LOW_EFFORT_REVIEWER_PREFIXES):
            # 2026-08-21: at its default (high) effort the 4.6 reviewer
            # blew the 300s request timeout on ~1/3 of episodes and the
            # 35-min audit job died with no report written. This is a
            # structured YES/NO + score task — "low" keeps the sharper
            # judgment (the 08-19 cross-show read) at a latency the audit
            # can actually afford. Instrument note: FACTUAL_ERRORS rates
            # from 08-21 on are LOW-effort; compare cross-show within a
            # day, never across effort eras.
            #
            # 2026-09-21: this is a PREFIX TUPLE, not a single id, because
            # pinning it to one model is a silent trap. The migration to
            # grok-4.7 left this branch matching nothing, so the reviewer
            # would have quietly gone back to default effort and
            # reproduced the exact 08-21 outage — a model change that
            # looks like one line and is two.
            extra["extra_body"] = {"reasoning_effort": "low"}
        resp = client.chat.completions.create(
            model=reviewer_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=reviewer_temperature,
            max_tokens=reviewer_max_tokens,
            **extra,
        )
        _record_review_call(resp, reviewer_model)
        review_text = resp.choices[0].message.content.strip()
    except Exception as exc:
        logger.warning("AI review failed for %s Ep%d: %s", ep.show_slug, ep.episode_num, exc)
        return

    # Parse the reply: every YES is grounded against the text the reviewer
    # read, and the score and flags persist (Nov 3 2026).
    apply_review_reply(ep, review_text, text)


# ---------------------------------------------------------------------------
# GitHub issue creation
# ---------------------------------------------------------------------------

#: Nov 3 2026: ONE issue, edited in place with the day's table. The audit
#: had opened a "Daily Review <date>" issue every day since May — 151 were
#: open on Nov 3 and none had ever been closed by a person, so the queue
#: carried no signal. A dated issue now opens only for a critical that
#: repeats on REPEAT_CRITICAL_EPISODES of a show's episodes running.
ROLLING_ISSUE_TITLE = "Daily Review — rolling"
REPEAT_CRITICAL_EPISODES = 3
_REPEAT_TITLE_MARK = "repeated critical — "
#: GitHub refuses an issue body over 65,536 characters.
_ISSUE_BODY_MAX = 60000
#: Superseded dated issues closed per run (see close_superseded_daily_issues).
_SWEEP_MAX_PER_RUN = 60


def critical_key(title: str) -> str:
    """A critical's identity across days: its title with every number
    replaced, so "AI quality score: 3/10" and "AI quality score: 2/10" are
    the same critical."""
    return re.sub(r"\d+(?:[.,]\d+)?", "N", str(title or "")).strip()


class GhIssues:
    """The ``gh`` calls the audit makes on issues. A test passes a fake with
    the same five methods; every call here is best-effort and never raises."""

    def _run(self, args: List[str], timeout: int = 30):
        try:
            return subprocess.run(["gh", *args], capture_output=True,
                                  text=True, timeout=timeout)
        except FileNotFoundError:
            logger.warning("gh CLI not found — skipping issue work")
        except Exception as exc:  # noqa: BLE001 — best-effort
            logger.warning("gh %s failed: %s", " ".join(args[:2]), exc)
        return None

    def ensure_label(self, name: str, color: str) -> None:
        self._run(["label", "create", name, "--color", color, "--force"], timeout=10)

    def list_open(self, label: str, limit: int = 1000) -> List[dict]:
        result = self._run(["issue", "list", "--state", "open", "--label", label,
                            "--json", "number,title,url", "--limit", str(limit)])
        if result is None or result.returncode != 0:
            if result is not None:
                logger.warning("gh issue list failed: %s", result.stderr.strip()[:200])
            return []
        try:
            return json.loads(result.stdout or "[]")
        except json.JSONDecodeError:
            return []

    def create(self, title: str, body: str, labels: List[str]) -> Optional[str]:
        result = self._run(["issue", "create", "--title", title, "--body", body,
                            *[arg for lab in labels for arg in ("--label", lab)]])
        if result is None or result.returncode != 0:
            if result is not None:
                logger.warning("gh issue create failed: %s", result.stderr.strip())
            return None
        return result.stdout.strip()

    def edit(self, number: int, body: str) -> bool:
        result = self._run(["issue", "edit", str(number), "--body", body])
        return result is not None and result.returncode == 0

    def close(self, number: int, comment: str) -> bool:
        result = self._run(["issue", "close", str(number), "--reason", "not planned",
                            "--comment", comment])
        return result is not None and result.returncode == 0


def find_repeated_criticals(
    rows: List[dict], today: str, n: int = REPEAT_CRITICAL_EPISODES,
) -> List[dict]:
    """Criticals that a show's last *n* reviewed episodes ALL carry, when the
    newest of them was reviewed today (so a streak opens its issue once, on
    the day it reaches *n*, and a show that stopped publishing never does).

    On a daily show that is three consecutive days; on a weekly show, three
    weeks. Keys come from ``critical_key`` — numbers never split a streak."""
    by_show: Dict[str, List[dict]] = {}
    for row in rows or []:
        if isinstance(row, dict) and row.get("show"):
            by_show.setdefault(str(row["show"]), []).append(row)
    out: List[dict] = []
    for show, show_rows in sorted(by_show.items()):
        last = sorted(show_rows, key=lambda r: (str(r.get("date") or ""),
                                                int(r.get("episode") or 0)))[-n:]
        if len(last) < n or str(last[-1].get("reviewed_on") or "") != today:
            continue
        common = set(last[0].get("criticals") or [])
        for row in last[1:]:
            common &= set(row.get("criticals") or [])
        for key in sorted(common):
            out.append({
                "show": show,
                "key": key,
                "episodes": [int(r.get("episode") or 0) for r in last],
                "dates": [str(r.get("date") or "") for r in last],
            })
    return out


def _review_issue_body(
    target_date: str,
    episodes: List[EpisodeReview],
    all_issues: List[Issue],
) -> str:
    """The day's review as markdown: missed/skipped, the episodes table
    (with the editorial score and how many YES flags were grounded), and
    the findings."""
    critical = [i for i in all_issues if i.severity == "critical"]
    warnings = [i for i in all_issues if i.severity == "warning"]
    infos = [i for i in all_issues if i.severity == "info"]

    # Separate missed/skipped episode issues from per-episode issues
    _missed = [i for i in all_issues if i.episode == 0 and "Missed episode" in i.title]
    _skipped = [i for i in all_issues if i.episode == 0 and "Skipped episode" in i.title]

    grounded = sum(len(ep.grounded_flags) for ep in episodes)
    ungrounded = sum(len(ep.ungrounded_flags) for ep in episodes)
    scores = [ep.quality_score for ep in episodes if ep.quality_score is not None]

    body_lines = [
        f"## Daily Episode Review — {target_date}\n",
        "_This issue is edited in place by every daily audit. A separate dated "
        f"issue opens only when a critical repeats on {REPEAT_CRITICAL_EPISODES} of "
        "a show's episodes running. The score history is "
        "`api/editorial_score_history.json`._\n",
        f"**Episodes reviewed:** {len(episodes)}",
    ]
    if scores:
        body_lines.append(
            f"**Editorial score (mean of {len(scores)}):** {sum(scores) / len(scores):.2f}/10")
    if grounded + ungrounded:
        body_lines.append(
            f"**AI flags grounded in a quoted sentence:** {grounded} of "
            f"{grounded + ungrounded} (ungrounded flags are listed as info)")
    if _missed:
        body_lines.append(f"**Missed episodes:** {len(_missed)} show(s) failed to produce output")
    if _skipped:
        body_lines.append(f"**Skipped episodes:** {len(_skipped)} show(s) intentionally skipped")
    body_lines.append(
        f"**Issues found:** {len(critical)} critical, {len(warnings)} warning(s), {len(infos)} info\n"
    )

    # Missed episodes section (before the episodes table)
    if _missed:
        body_lines.append("### Missed Episodes\n")
        body_lines.append(
            "These shows were scheduled to produce an episode today but no output was found:\n"
        )
        for issue in _missed:
            show_name = SHOW_REGISTRY.get(issue.show, {}).get("name", issue.show)
            body_lines.append(f"- **{show_name}** (`{issue.show}`): {issue.detail}")
        body_lines.append("")

    # Skipped episodes section
    if _skipped:
        body_lines.append("### Skipped Episodes\n")
        body_lines.append(
            "These shows ran but intentionally skipped episode production:\n"
        )
        for issue in _skipped:
            show_name = SHOW_REGISTRY.get(issue.show, {}).get("name", issue.show)
            body_lines.append(f"- **{show_name}** (`{issue.show}`): {issue.detail}")
        body_lines.append("")

    # Episodes summary table
    body_lines.append("### Episodes Reviewed\n")
    body_lines.append("| Show | Episode | Score | Issues |")
    body_lines.append("|------|---------|-------|--------|")
    for ep in episodes:
        n_crit = sum(1 for i in ep.issues if i.severity == "critical")
        n_warn = sum(1 for i in ep.issues if i.severity == "warning")
        status = ""
        if n_crit:
            status = f"{n_crit} critical"
        if n_warn:
            status += f"{', ' if status else ''}{n_warn} warning(s)"
        if not status:
            status = "OK"
        score = "—" if ep.quality_score is None else f"{ep.quality_score}/10"
        body_lines.append(f"| {ep.show_name} | Ep{ep.episode_num:03d} | {score} | {status} |")

    # Critical issues (exclude missed episodes — they have their own section)
    _ep_critical = [i for i in critical if i not in _missed]
    if _ep_critical:
        body_lines.append("\n### Critical Issues\n")
        body_lines.append("These episodes may need to be removed from the RSS feed:\n")
        for issue in _ep_critical:
            body_lines.append(f"- **[{issue.show} Ep{issue.episode:03d}]** {issue.title}")
            body_lines.append(f"  {issue.detail}")

    # Warnings
    if warnings:
        body_lines.append("\n### Warnings\n")
        body_lines.append("Issues to address in future episodes:\n")
        for issue in warnings:
            body_lines.append(f"- **[{issue.show} Ep{issue.episode:03d}]** {issue.title}")
            body_lines.append(f"  {issue.detail}")

    # Info
    if infos:
        body_lines.append("\n### Info\n")
        for issue in infos:
            body_lines.append(f"- **[{issue.show} Ep{issue.episode:03d}]** {issue.title}")
            body_lines.append(f"  {issue.detail}")

    footer = "\n---\n*Auto-generated by `review_episodes.py`*"
    body = "\n".join(body_lines)
    if len(body) + len(footer) > _ISSUE_BODY_MAX:
        cut = body.rfind("\n", 0, _ISSUE_BODY_MAX - len(footer) - 200)
        body = (body[:cut] + "\n\n_(truncated — the full list is in "
                "`api/daily-review.json`)_")
    return body + footer


def close_superseded_daily_issues(client: "GhIssues", rolling_url: str,
                                  open_issues: Optional[List[dict]] = None) -> int:
    """Close every dated ``Daily Review <date>: …`` issue with one comment
    pointing at the rolling issue, oldest first and at most
    ``_SWEEP_MAX_PER_RUN`` a run (each close is two writes; GitHub's
    secondary rate limit and the audit step's budget both bound it — the
    151 drain over three runs). Idempotent: nothing creates that title shape
    any more, so once drained there is nothing left to close."""
    if open_issues is None:
        open_issues = client.list_open("automated-review")
    dated = sorted((i for i in open_issues or []
                    if _DAILY_TITLE_RE.match(str(i.get("title") or ""))),
                   key=lambda i: int(i.get("number") or 0))[:_SWEEP_MAX_PER_RUN]
    comment = (
        "Superseded by the rolling daily review"
        + (f": {rolling_url}" if rolling_url else "")
        + ". The audit now edits one issue in place every day and opens a dated "
        f"issue only when a critical repeats on {REPEAT_CRITICAL_EPISODES} of a "
        "show's episodes running; the day's findings stay in "
        "`api/daily-review.json` and the score in `api/editorial_score_history.json`."
    )
    closed = 0
    for issue in dated:
        if client.close(int(issue.get("number") or 0), comment):
            closed += 1
    if closed:
        logger.info("Closed %d superseded dated daily-review issue(s)", closed)
    return closed


#: Dec 7 2026: a repeated-critical issue closes itself once the show's
#: next CLEAR_AFTER_EPISODES reviewed episodes, all reviewed after the issue
#: opened, are free of that critical. 24 such issues (Nov 4 - Dec 6) had been
#: opened and never closed, so the list said nothing about which shows were
#: still failing. A critical that returns opens a fresh issue at its next
#: streak, carrying the current episodes.
CLEAR_AFTER_EPISODES = 3
_REPEAT_ISSUE_RE = re.compile(
    r"^Daily Review (\d{4}-\d{2}-\d{2}): " + re.escape(_REPEAT_TITLE_MARK)
    + r"(\S+): (.+)$"
)


def cleared_repeated_criticals(open_issues: List[dict], rows: List[dict],
                               n: int = CLEAR_AFTER_EPISODES) -> List[dict]:
    """The open repeated-critical issues whose show has *n* reviewed episodes
    dated after the issue, the newest *n* of them all free of its critical.
    Each result is the issue dict plus ``show``, ``key`` and ``episodes``."""
    out: List[dict] = []
    for issue in open_issues or []:
        m = _REPEAT_ISSUE_RE.match(str(issue.get("title") or ""))
        if not m:
            continue
        opened, show, key = m.groups()
        later = sorted((r for r in rows or []
                        if isinstance(r, dict) and r.get("show") == show
                        and str(r.get("date") or "") > opened),
                       key=lambda r: (str(r.get("date") or ""), int(r.get("episode") or 0)))
        last = later[-n:]
        if len(last) < n:
            continue
        if any(key in (r.get("criticals") or []) for r in last):
            continue
        out.append({**issue, "show": show, "key": key,
                    "episodes": [int(r.get("episode") or 0) for r in last]})
    return out


def close_cleared_repeated_criticals(client: "GhIssues", rows: List[dict],
                                     open_issues: Optional[List[dict]] = None) -> int:
    """Close each issue ``cleared_repeated_criticals`` returns, with one
    comment naming the clean episodes. Best-effort; returns the count."""
    if open_issues is None:
        open_issues = client.list_open("automated-review")
    closed = 0
    for issue in cleared_repeated_criticals(open_issues, rows):
        eps = ", ".join(f"Ep{e:03d}" for e in issue["episodes"])
        comment = (f"Cleared: {issue['key']} is absent from {issue['show']}'s last "
                   f"{len(issue['episodes'])} reviewed episodes ({eps}). The audit "
                   "opens a fresh issue if the critical repeats again.")
        if client.close(int(issue.get("number") or 0), comment):
            closed += 1
    if closed:
        logger.info("Closed %d cleared repeated-critical issue(s)", closed)
    return closed


def create_github_issue(
    target_date: str,
    episodes: List[EpisodeReview],
    critical_only: bool = False,
    missed_issues: Optional[List[Issue]] = None,
    client: Optional["GhIssues"] = None,
    history_rows: Optional[List[dict]] = None,
    edit_rolling: bool = True,
) -> Optional[str]:
    """Edit the rolling review issue with today's table; open a dated issue
    for each critical that repeats on ``REPEAT_CRITICAL_EPISODES`` of a
    show's episodes running; close the superseded dated issues.

    Returns the rolling issue's URL (None when it could not be written or
    ``edit_rolling`` is False — a single-show run never overwrites the
    day's table)."""
    client = client or GhIssues()
    all_issues: List[Issue] = list(missed_issues or [])
    for ep in episodes:
        all_issues.extend(ep.issues)
    if critical_only:
        all_issues = [i for i in all_issues if i.severity == "critical"]

    _label_colors = {
        "automated-review": "c5def5",
        "severity: critical": "d73a4a",
    }
    for label, color in _label_colors.items():
        client.ensure_label(label, color)

    open_issues = client.list_open("automated-review")

    rolling_url: Optional[str] = None
    if edit_rolling:
        body = _review_issue_body(target_date, episodes, all_issues)
        rolling = sorted((i for i in open_issues
                          if str(i.get("title") or "") == ROLLING_ISSUE_TITLE),
                         key=lambda i: int(i.get("number") or 0))
        if rolling:
            if client.edit(int(rolling[0].get("number") or 0), body):
                rolling_url = str(rolling[0].get("url") or "") or None
                logger.info("Updated the rolling review issue #%s", rolling[0].get("number"))
        else:
            rolling_url = client.create(ROLLING_ISSUE_TITLE, body, ["automated-review"])
            if rolling_url:
                logger.info("Created the rolling review issue: %s", rolling_url)

    rows = history_rows if history_rows is not None else load_editorial_score_history()
    open_titles = {str(i.get("title") or "") for i in open_issues}
    for rep in find_repeated_criticals(rows, target_date):
        mark = f"{_REPEAT_TITLE_MARK}{rep['show']}: {rep['key']}"
        if any(t.endswith(mark) for t in open_titles):
            continue  # this streak already has its issue
        show_name = SHOW_REGISTRY.get(rep["show"], {}).get("name", rep["show"])
        lines = [
            f"## {show_name}: the same critical on {len(rep['episodes'])} episodes running\n",
            f"**Critical:** {rep['key']}\n",
            "| Episode | Date |",
            "|---------|------|",
        ]
        for num, day in zip(rep["episodes"], rep["dates"]):
            lines.append(f"| Ep{num:03d} | {day} |")
        today_detail = [i for ep in episodes if ep.show_slug == rep["show"]
                        for i in ep.issues
                        if i.severity == "critical" and critical_key(i.title) == rep["key"]]
        if today_detail:
            lines.append("\n### Today\n")
            for issue in today_detail:
                lines.append(f"- **[{issue.show} Ep{issue.episode:03d}]** {issue.title}")
                lines.append(f"  {issue.detail}")
        if rolling_url:
            lines.append(f"\nThe day's full review: {rolling_url}")
        lines.append("\n---\n*Auto-generated by `review_episodes.py`*")
        url = client.create(f"Daily Review {target_date}: {mark}", "\n".join(lines),
                            ["automated-review", "severity: critical"])
        if url:
            open_titles.add(f"Daily Review {target_date}: {mark}")
            logger.info("Opened a repeated-critical issue: %s", url)

    close_cleared_repeated_criticals(client, rows, open_issues)
    if edit_rolling and rolling_url:
        close_superseded_daily_issues(client, rolling_url or "", open_issues)
    return rolling_url


# ---------------------------------------------------------------------------
# Auto-close stale missed-episode issues
# ---------------------------------------------------------------------------

# Issue title shapes created by ``create_github_issue``:
#   ``Daily Review YYYY-MM-DD: N critical issue(s) across M show(s)``
#   ``Daily Review YYYY-MM-DD: N warning(s) across M show(s)``
_DAILY_TITLE_RE = re.compile(
    r"^Daily Review (\d{4}-\d{2}-\d{2}): \d+ "
    r"(?:critical issue|warning)\(s\) across \d+ show\(s\)"
)

# Body shape used by ``create_github_issue`` for missed-episode lines:
#   ``- **Show Name** (`slug`): detail text...``
# Captures the slug — matching only when the show was reported as missed
# (not just any boldface mention).
_MISSED_SHOW_RE = re.compile(r"^- \*\*[^*]+\*\* \(`([^`]+)`\):", re.MULTILINE)


def _has_per_episode_findings(body: str) -> bool:
    """Heuristic: did the issue body include any per-episode rows?

    The Episodes Reviewed section uses a markdown table; an issue with no
    per-episode findings has the header row but no data rows. We look for
    a row that starts with ``| `` and is not the header / separator.
    """
    in_episodes_section = False
    for line in body.splitlines():
        stripped = line.strip()
        if "Episodes Reviewed" in stripped:
            in_episodes_section = True
            continue
        if in_episodes_section and stripped.startswith("|"):
            # Skip header (`| Show | …`) and divider (`|---|---|---|`).
            if stripped.startswith("| Show ") or set(stripped) <= set("|-: "):
                continue
            return True
    return False


def close_resolved_missed_episode_issues(today: datetime.date) -> int:
    """Close prior daily-review issues whose missed shows have since shipped.

    Operator caught (May 7 2026) issue #330 staying open after the
    underlying infrastructure bug was fixed and tomorrow's runs would
    have re-shipped the missed shows. Manual issue cleanup is busywork;
    auto-close keeps the issue queue meaningful.

    Conservative gates:
      * Title must match the daily-review template.
      * Issue must be from a date strictly BEFORE *today* — never auto-
        close today's issue (today's review is happening now).
      * Body must have NO per-episode findings (only missed-episode lines).
        Per-episode issues might still need human action even if the show
        replayed; leave them.
      * Every missed slug listed in the body must now have at least one
        ``*{date}.md`` file in its output directory (i.e. the run replayed).

    Returns the number of issues closed.
    """
    if not subprocess:  # pragma: no cover — defensive
        return 0

    try:
        # gh issue list returns JSON with at most 30 issues by default.
        # We only need open daily-review issues, so the label filter
        # keeps the page small.
        result = subprocess.run(
            [
                "gh", "issue", "list",
                "--state", "open",
                "--label", "automated-review",
                "--json", "number,title,body,createdAt",
                "--limit", "50",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            logger.warning(
                "gh issue list failed (auto-close skipped): %s",
                result.stderr.strip()[:200],
            )
            return 0
        items = json.loads(result.stdout or "[]")
    except FileNotFoundError:
        logger.info("gh CLI not found — skipping auto-close.")
        return 0
    except (json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
        logger.warning("Auto-close lookup failed: %s", exc)
        return 0

    closed = 0
    for issue in items:
        title = issue.get("title") or ""
        match = _DAILY_TITLE_RE.match(title)
        if not match:
            continue

        # Only consider issues from BEFORE today.
        try:
            issue_date = datetime.date.fromisoformat(match.group(1))
        except ValueError:
            continue
        if issue_date >= today:
            continue

        body = issue.get("body") or ""
        if _has_per_episode_findings(body):
            continue  # Real per-episode finding survives — don't close.

        missed_slugs = _MISSED_SHOW_RE.findall(body)
        if not missed_slugs:
            continue  # Nothing concrete to verify — leave it.

        # Did every missed slug now produce output for its date?
        date_str = match.group(1).replace("-", "")
        all_replayed = True
        for slug in missed_slugs:
            info = SHOW_REGISTRY.get(slug)
            if not info:
                all_replayed = False
                break
            output_dir = PROJECT_ROOT / info["output_dir"]
            if not (list(output_dir.glob(f"*{date_str}.md"))
                    or list((output_dir / "members").glob(f"*{date_str}.md"))):
                all_replayed = False
                break

        if not all_replayed:
            continue

        number = issue.get("number")
        comment = (
            f"Auto-closing — every missed show ({', '.join(missed_slugs)}) "
            f"on {match.group(1)} now has output committed to "
            f"`digests/<slug>/`. Resolved by replay or infrastructure fix."
        )
        try:
            close_result = subprocess.run(
                [
                    "gh", "issue", "close", str(number),
                    "--reason", "completed",
                    "--comment", comment,
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if close_result.returncode == 0:
                logger.info("Auto-closed resolved issue #%s (%s)", number, match.group(1))
                closed += 1
            else:
                logger.warning(
                    "gh issue close failed for #%s: %s",
                    number, close_result.stderr.strip()[:200],
                )
        except Exception as exc:  # pragma: no cover — best-effort
            logger.warning("Failed to close issue #%s: %s", number, exc)

    if closed:
        logger.info("Auto-closed %d stale missed-episode issue(s)", closed)
    return closed


# ---------------------------------------------------------------------------
# Claude Code output format
# ---------------------------------------------------------------------------

def format_for_claude(
    target_date: str,
    episodes: List[EpisodeReview],
    missed_issues: Optional[List[Issue]] = None,
) -> str:
    """Format review results as a prompt you can paste directly into Claude Code.

    Groups issues by type with file paths and actionable instructions.
    """
    missed_issues = missed_issues or []
    all_issues: List[tuple[EpisodeReview, Issue]] = []
    for ep in episodes:
        for issue in ep.issues:
            all_issues.append((ep, issue))

    if not all_issues and not missed_issues:
        return (
            f"# Episode Review — {target_date}\n\n"
            f"All {len(episodes)} episodes passed review. No issues found."
        )

    critical = [(ep, i) for ep, i in all_issues if i.severity == "critical"]
    warnings = [(ep, i) for ep, i in all_issues if i.severity == "warning"]
    _missed_critical = [i for i in missed_issues if i.severity == "critical"]
    _missed_warnings = [i for i in missed_issues if i.severity == "warning"]

    lines = [
        f"Fix the following issues found by the daily episode review for {target_date}.",
        f"There are {len(critical) + len(_missed_critical)} critical and "
        f"{len(warnings) + len(_missed_warnings)} warning-level issues.",
        "",
    ]

    # Missed episodes section (genuine failures — no skip marker)
    if _missed_critical:
        lines.append("## Missed Episodes")
        lines.append("")
        for issue in _missed_critical:
            show_name = SHOW_REGISTRY.get(issue.show, {}).get("name", issue.show)
            lines.append(f"- **[CRITICAL] {show_name}** — {issue.detail}")
        lines.append("")
        lines.append(
            "Investigate the CI workflow logs for the above shows to determine "
            "why they failed. Check GitHub Actions run history, RSS feed health, "
            "and news source availability."
        )
        lines.append("")

    # Skipped episodes section (intentional skips — skip marker present)
    if _missed_warnings:
        lines.append("## Skipped Episodes")
        lines.append("")
        for issue in _missed_warnings:
            show_name = SHOW_REGISTRY.get(issue.show, {}).get("name", issue.show)
            lines.append(f"- **[WARNING] {show_name}** — {issue.detail}")
        lines.append("")

    # Group by issue type for efficient fixing
    issue_groups: dict[str, list[tuple[EpisodeReview, Issue]]] = {}
    for ep, issue in all_issues:
        if issue.severity == "info":
            continue
        key = issue.title.split(":")[0].strip() if ":" in issue.title else issue.title
        # Normalize similar titles
        if "word count" in key.lower() or "artifact" in key.lower():
            key = "LLM artifacts leaked into scripts"
        elif "missing section" in key.lower():
            key = "Missing required sections"
        elif "repetition" in key.lower():
            key = "Excessive repetition"
        elif "too short" in key.lower() or "below target" in key.lower() or "dangerously short" in key.lower():
            key = "Script/digest too short"
        elif "too long" in key.lower() or "unusually long" in key.lower():
            key = "Digest too long"
        elif "pipeline" in key.lower():
            key = "Pipeline failures"
        elif "audio" in key.lower():
            key = "Audio duration issues"
        elif "AI quality" in key.lower() or "AI review" in key.lower():
            key = "AI review findings"
        issue_groups.setdefault(key, []).append((ep, issue))

    for group_name, items in issue_groups.items():
        lines.append(f"## {group_name}")
        lines.append("")

        for ep, issue in items:
            severity_tag = "CRITICAL" if issue.severity == "critical" else "WARNING"
            lines.append(f"- **[{severity_tag}] {ep.show_name} Ep{ep.episode_num:03d}**")
            lines.append(f"  {issue.detail}")

            # Add file path for direct editing
            if issue.file_path:
                lines.append(f"  File: `{issue.file_path}`")
            elif ep.tts_path and ("script" in issue.title.lower() or "artifact" in issue.title.lower()):
                lines.append(f"  File: `{ep.tts_path}`")
            elif ep.digest_path:
                lines.append(f"  File: `{ep.digest_path}`")
            lines.append("")

    # Add context about what these episodes are
    lines.append("## Episodes reviewed")
    lines.append("")
    for ep in episodes:
        n_issues = len([i for i in ep.issues if i.severity != "info"])
        status = f"{n_issues} issue(s)" if n_issues else "OK"
        duration = ep.metrics.get("counters", {}).get("audio_duration_s")
        dur_str = f", {duration:.0f}s audio" if duration else ""
        lines.append(f"- {ep.show_name} Ep{ep.episode_num:03d} ({ep.date}{dur_str}): {status}")

    lines.append("")
    lines.append("## Fix Instructions")
    lines.append("")
    lines.append("For each issue above:")
    lines.append("1. Read the file listed for that issue")
    lines.append("2. Determine if the content is salvageable or needs regeneration")
    lines.append("3. For **LLM artifacts** (word counts, timing targets, section labels): "
                 "Edit the TTS script to remove the leaked text, then check if the same "
                 "pattern exists in the show's podcast prompt (shows/prompts/{slug}_podcast.txt) "
                 "and add it to the PRODUCTION NOTES 'do not include' list if missing")
    lines.append("4. For **cross-episode repetition**: Verify that {recent_content_summary} "
                 "is present in the show's digest prompt (shows/prompts/{slug}_digest.txt). "
                 "If missing, add it near the freshness instructions section")
    lines.append("5. For **broken RSS sources**: Remove the dead URL from the show's YAML "
                 "config (shows/{slug}.yaml) and add it to shows/_blocked_sources.yaml")
    lines.append("6. For **missed episodes**: Check GitHub Actions workflow logs for the "
                 "show's cron trigger. Common causes: pipeline timeout, LLM refusal, "
                 "repetition detector false positive, broken RSS sources")
    lines.append("7. For **critical quality issues** (score <=3, incoherent, extremely short): "
                 "Consider removing the episode from the RSS feed using edit-rss-episode.py")
    lines.append("")
    lines.append("Key files:")
    lines.append("- Show configs: shows/*.yaml")
    lines.append("- Digest prompts: shows/prompts/*_digest.txt")
    lines.append("- Podcast prompts: shows/prompts/*_podcast.txt")
    lines.append("- Content tracker: digests/{slug}/{slug}_content_tracker.json")
    lines.append("- Slow news segments: shows/segments/{slug}.json")
    lines.append("- Blocked sources: shows/_blocked_sources.yaml")
    lines.append("- Pipeline code: run_show.py, engine/generator.py, engine/validation.py")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _review_exit_code(
    operational_critical: int,
    editorial_critical: int,
    total_warnings: int,
) -> int:
    """Map review tallies to a process exit code.

    Operator decision (May 2026): the daily audit should PAGE (red-X /
    notify) only for OPERATIONAL problems — a show that was due but produced
    no episode (``operational_critical``). Editorial-quality criticals
    (short script, repetition, garbles) and warnings are recorded in the
    GitHub issue + ``api/daily-review.json`` but must NOT fail the run, or
    the audit pages daily for routine notes.

      1 — operational problem (missed episode): page.
      2 — editorial criticals and/or warnings only: recorded, non-paging.
      0 — clean.
    """
    if operational_critical > 0:
        return 1
    if editorial_critical > 0 or total_warnings > 0:
        return 2
    return 0


REVIEW_COVERAGE_PATH = PROJECT_ROOT / "api" / "review_coverage.json"
CATCH_UP_DAYS = 3
# Bound per run: the AI review calls Grok once per episode, and the first
# run after this shipped found a 32-episode backlog. Draining it over a
# few days costs the same in total but never spikes a single run, and the
# oldest are taken first so nothing is starved.
CATCH_UP_MAX_PER_RUN = 16  # 10 was sized for 15 shows; 28 run_show shows since 2026-09-23
_COVERAGE_RETENTION_DAYS = 14


def _load_coverage() -> dict:
    try:
        return json.loads(REVIEW_COVERAGE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"reviewed": {}}


def _save_coverage(state: dict, today: datetime.date) -> None:
    """Persist which episodes have been content-reviewed, pruned to 14 days."""
    cutoff = (today - datetime.timedelta(days=_COVERAGE_RETENTION_DAYS)).isoformat()
    state["reviewed"] = {
        k: v for k, v in (state.get("reviewed") or {}).items()
        if k.split("|")[-1] >= cutoff
    }
    try:
        REVIEW_COVERAGE_PATH.parent.mkdir(parents=True, exist_ok=True)
        REVIEW_COVERAGE_PATH.write_text(
            json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as exc:
        logger.warning("Could not persist review coverage: %s", exc)


def _episode_day(ep: "EpisodeReview", fallback: datetime.date) -> datetime.date:
    """The date an episode belongs to, from its ``date`` field.

    Accepts both the ISO and compact forms the discovery path produces;
    a mangled value falls back to the run date rather than raising, since
    coverage bookkeeping must never break a review.
    """
    raw = str(getattr(ep, "date", "") or "")
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return fallback


def _coverage_key(slug: str, day: datetime.date) -> str:
    return f"{slug}|{day.isoformat()}"


def find_catch_up_episodes(
    target_date: datetime.date, show_filter: str = "",
    days: int = CATCH_UP_DAYS,
) -> List[EpisodeReview]:
    """Episodes from recent days that were never content-reviewed.

    The audit runs on a fixed daily cron, but shows finish at wildly
    different times — MIT's episodes have landed anywhere from 09:32 to
    19:41 UTC. Anything finishing after the audit was recorded as
    "critical: Missed episode" and then auto-closed the next day by
    confirming the FILE EXISTS, so its digest, script and audio were
    never actually checked. On 2026-08-19 that was four shows at once
    (modern_investing, fascinating_frontiers, models_agents,
    models_agents_beginners) — a quality loop that reported itself
    healthy while reviewing nothing.

    Returns episodes that now exist, were scheduled, and carry no
    coverage mark.
    """
    covered = (_load_coverage().get("reviewed") or {})
    caught: List[EpisodeReview] = []
    for back in range(1, max(1, days) + 1):
        day = target_date - datetime.timedelta(days=back)
        for ep in discover_episodes(day, show_filter):
            if covered.get(_coverage_key(ep.show_slug, day)):
                continue
            info = SHOW_REGISTRY.get(ep.show_slug, {})
            if not _scheduled_on(info, day):
                continue
            caught.append(ep)
    # Oldest first, then capped — a starved episode would otherwise sit
    # behind newer ones forever.
    caught.sort(key=lambda e: (str(getattr(e, "date", "")), e.show_slug))
    if len(caught) > CATCH_UP_MAX_PER_RUN:
        logger.info(
            "Catch-up backlog is %d episodes; taking the oldest %d this run.",
            len(caught), CATCH_UP_MAX_PER_RUN,
        )
        caught = caught[:CATCH_UP_MAX_PER_RUN]
    return caught


#: Nov 3 2026: the editorial score persists. It had lived only in an issue
#: title and the day's daily-review.json (overwritten every run), so no
#: surface could show a show's score over time: SpaceX's 5.38 over Oct
#: 18-Nov 2 (the lowest daily show) was recomputed by hand from git history.
#: One row per reviewed episode; the dashboard reads the 14-day window
#: (scripts/generate_dashboard.py build_editorial_score_section). Committed
#: by daily-audit.yml (on its add-paths whitelist).
EDITORIAL_SCORE_HISTORY_PATH = PROJECT_ROOT / "api" / "editorial_score_history.json"
EDITORIAL_SCORE_RETENTION_DAYS = 90


def load_editorial_score_history(path: Optional[Path] = None) -> List[dict]:
    """The committed rows, [] when the file is absent or unreadable."""
    path = Path(path) if path else EDITORIAL_SCORE_HISTORY_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = data.get("rows") if isinstance(data, dict) else None
    return [r for r in (rows or []) if isinstance(r, dict)]


def _editorial_row(ep: EpisodeReview, target_date: datetime.date) -> dict:
    return {
        "date": _episode_day(ep, target_date).isoformat(),
        "show": ep.show_slug,
        "episode": int(ep.episode_num),
        "score": ep.quality_score,
        "flags": {c: ep.flags[c] for c in AUDIT_CHECKS if c in ep.flags},
        # None when the AI layer did not run — "no flags grounded" and "not
        # measured" are different facts.
        "grounded": list(ep.grounded_flags) if ep.ai_reviewed else None,
        "ungrounded": list(ep.ungrounded_flags) if ep.ai_reviewed else None,
        "critical": sum(1 for i in ep.issues if i.severity == "critical"),
        "criticals": sorted({critical_key(i.title) for i in ep.issues
                             if i.severity == "critical"}),
        "reviewed_on": target_date.isoformat(),
    }


def append_editorial_score_history(
    target_date: datetime.date,
    episodes: List[EpisodeReview],
    path: Optional[Path] = None,
) -> List[dict]:
    """Add one row per reviewed episode, prune past the retention window,
    write the file, and return every kept row.

    A re-review of the same episode (a second run the same day) replaces
    its row — unless the new run had no AI layer and the old row did, in
    which case the scored row stands. One row per line, so the daily commit
    is a few lines of diff."""
    path = Path(path) if path else EDITORIAL_SCORE_HISTORY_PATH
    rows: Dict[tuple, dict] = {}
    for row in load_editorial_score_history(path):
        rows[(row.get("show"), row.get("episode"), row.get("date"))] = row
    for ep in episodes:
        new = _editorial_row(ep, target_date)
        key = (new["show"], new["episode"], new["date"])
        old = rows.get(key)
        if (old and not ep.ai_reviewed
                and (old.get("score") is not None or old.get("flags"))):
            continue
        rows[key] = new
    cutoff = (target_date - datetime.timedelta(days=EDITORIAL_SCORE_RETENTION_DAYS)).isoformat()
    kept = sorted((r for r in rows.values() if str(r.get("date") or "") >= cutoff),
                  key=lambda r: (str(r.get("date") or ""), str(r.get("show") or ""),
                                 int(r.get("episode") or 0)))
    body = ",\n".join("    " + json.dumps(r, ensure_ascii=False) for r in kept)
    text = (
        "{\n"
        f'  "retention_days": {EDITORIAL_SCORE_RETENTION_DAYS},\n'
        f'  "updated": "{target_date.isoformat()}",\n'
        + ('  "rows": [\n' + body + "\n  ]\n" if kept else '  "rows": []\n')
        + "}\n"
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as exc:
        logger.warning("Could not write %s: %s", path, exc)
    return kept


def run_review(
    target_date: datetime.date,
    create_issues: bool = False,
    show_filter: str = "",
    output_format: str = "log",
) -> int:
    """Run the full review pipeline. Returns exit code."""
    logger.info("=== Episode Review for %s ===", target_date.isoformat())

    # Close any stale "missed episode" issues from prior days where the
    # affected shows have since shipped output. Operator caught (May 7
    # 2026) the queue accumulating issues that were resolved the next
    # morning; humans don't need to chase the cleanup. Best-effort —
    # failures here never block the actual review.
    if create_issues and not show_filter:
        try:
            close_resolved_missed_episode_issues(target_date)
        except Exception as exc:  # pragma: no cover — defensive
            logger.warning("Auto-close encountered an error: %s", exc)

    episodes = discover_episodes(target_date, show_filter)

    # Catch-up: episodes that finished after a previous run's audit window
    # and have therefore never been content-reviewed (see
    # find_catch_up_episodes). Without this a late show is permanently
    # invisible to the quality loop.
    try:
        catch_up = find_catch_up_episodes(target_date, show_filter)
    except Exception as exc:  # pragma: no cover — never block the review
        logger.warning("Catch-up discovery failed: %s", exc)
        catch_up = []
    if catch_up:
        logger.info(
            "Catch-up: %d episode(s) from previous days were never reviewed "
            "(finished after their audit window): %s",
            len(catch_up),
            ", ".join(f"{e.show_slug} Ep{e.episode_num:03d}" for e in catch_up),
        )
        episodes = episodes + catch_up

    # --- Missed episode detection ---
    missed_issues = check_missed_episodes(target_date, episodes, show_filter)
    if missed_issues:
        for issue in missed_issues:
            if issue.severity == "critical":
                logger.error("[CRITICAL] %s: %s", issue.title, issue.detail)
            else:
                logger.warning("[%s] %s: %s", issue.severity.upper(), issue.title, issue.detail)

    if not episodes and not missed_issues:
        logger.info("No episodes found for %s (and none expected)", target_date.isoformat())
        return 0

    logger.info("Found %d episode(s) to review", len(episodes))

    # Run all automated checks
    for ep in episodes:
        info = SHOW_REGISTRY.get(ep.show_slug, {})
        logger.info("Reviewing %s Ep%03d ...", ep.show_name, ep.episode_num)

        check_digest_length(ep, info)
        check_tts_script(ep, info)
        check_audio_duration(ep, info)
        check_pipeline_errors(ep)
        check_leaked_artifacts(ep)
        check_required_sections(ep, info)
        check_repetition(ep)
        check_transition_duplication(ep)
        check_slow_news_leakage(ep)
        check_intro_outro(ep)
        check_pipeline_metrics(ep)
        check_story_duplication(ep)
        check_tts_artifacts(ep)
        check_hallucination_patterns(ep)  # New: detect common LLM fabrication patterns from past incidents (e.g. May 29 2026)

    # Mark every episode reviewed in this run, so the catch-up pass never
    # re-reports the same one and a late show is caught exactly once.
    if not show_filter:
        try:
            state = _load_coverage()
            reviewed = state.setdefault("reviewed", {})
            for ep in episodes:
                day = _episode_day(ep, target_date)
                reviewed[_coverage_key(ep.show_slug, day)] = True
            _save_coverage(state, target_date)
        except Exception as exc:  # pragma: no cover — never block the review
            logger.warning("Could not record review coverage: %s", exc)

    # Cross-episode checks
    check_cross_episode_duplicates(episodes)
    check_content_freshness(episodes, target_date)

    # Optional AI review — under a wall-clock budget (2026-08-21: with a
    # 20-episode catch-up backlog and several reviews timing out at 300s
    # each, the loop alone blew the 35-minute job limit and the audit
    # died WITHOUT writing daily-review.json or the GitHub issue. The
    # budget guarantees the report always ships: episodes past the budget
    # keep every structural check and simply skip the AI layer, loudly.
    if os.getenv("GROK_API_KEY") or os.getenv("XAI_API_KEY"):
        import time as _time
        _ai_budget = float(os.getenv("REVIEW_AI_BUDGET_SECONDS", "1200"))
        _ai_started = _time.monotonic()
        _ai_skipped = 0
        for ep in episodes:
            if _time.monotonic() - _ai_started > _ai_budget:
                _ai_skipped += 1
                continue
            ai_review_episode(ep)
        if _ai_skipped:
            logger.warning(
                "AI-review budget (%ds) exhausted — %d of %d episodes "
                "got structural checks only (their AI layer is skipped "
                "for good; coverage marks them reviewed).",
                int(_ai_budget), _ai_skipped, len(episodes),
            )
    else:
        logger.info("Skipping AI review (no GROK_API_KEY)")

    # The run's Grok spend, as one dated credit file the dashboard rollup
    # reads (Oct 2 2026). Best-effort — never blocks the report.
    try:
        _credit_path = write_review_credit_file(target_date)
        if _credit_path:
            logger.info("Review cost recorded to %s", _credit_path)
    except Exception as exc:  # pragma: no cover — defensive
        logger.warning("Could not record review cost: %s", exc)

    # Report. Two buckets of "critical":
    #   - operational_critical: a show that was due but didn't ship (missed
    #     episode, no skip marker). This is the only thing that should PAGE
    #     the operator (exit 1) — an episode is actually missing.
    #   - editorial_critical: content-quality problems on episodes that DID
    #     ship (short script, repetition, garbles). Recorded in the issue +
    #     JSON, but does NOT page (exit 2) — otherwise the audit fails daily
    #     for routine notes. (Operator decision, May 2026.)
    operational_critical = sum(1 for i in missed_issues if i.severity == "critical")
    editorial_critical = 0
    total_warnings = sum(1 for i in missed_issues if i.severity == "warning")
    for ep in episodes:
        n_crit = sum(1 for i in ep.issues if i.severity == "critical")
        n_warn = sum(1 for i in ep.issues if i.severity == "warning")
        n_info = sum(1 for i in ep.issues if i.severity == "info")
        editorial_critical += n_crit
        total_warnings += n_warn

        if ep.issues:
            logger.info(
                "%s Ep%03d: %d critical, %d warning(s), %d info",
                ep.show_name, ep.episode_num, n_crit, n_warn, n_info,
            )
            for issue in ep.issues:
                level = {"critical": logging.ERROR, "warning": logging.WARNING, "info": logging.INFO}
                logger.log(level.get(issue.severity, logging.INFO),
                           "  [%s] %s: %s", issue.severity.upper(), issue.title, issue.detail)
        else:
            logger.info("%s Ep%03d: OK", ep.show_name, ep.episode_num)

    total_critical = operational_critical + editorial_critical

    # Claude Code output
    if output_format == "claude":
        print("\n" + "=" * 72)
        print("COPY BELOW THIS LINE INTO CLAUDE CODE")
        print("=" * 72 + "\n")
        print(format_for_claude(target_date.isoformat(), episodes, missed_issues))
        print("\n" + "=" * 72)
        print("COPY ABOVE THIS LINE INTO CLAUDE CODE")
        print("=" * 72)

    # The editorial score persists, one row per reviewed episode (Nov 3
    # 2026). Before the issue step: the repeated-critical rule reads it.
    history_rows: Optional[List[dict]] = None
    try:
        history_rows = append_editorial_score_history(target_date, episodes)
    except Exception as exc:  # pragma: no cover — never block the report
        logger.warning("Could not record the editorial score history: %s", exc)

    # The rolling GitHub issue, edited in place with the day's table (Nov 3
    # 2026); a dated issue only for a critical that repeats. A single-show
    # run never overwrites the day's table.
    if create_issues:
        try:
            create_github_issue(target_date.isoformat(), episodes,
                                missed_issues=missed_issues,
                                history_rows=history_rows,
                                edit_rolling=not show_filter)
        except Exception as exc:  # pragma: no cover — never block the report
            logger.warning("GitHub issue step failed: %s", exc)

    # Always write structured JSON for automation + dashboard + daily-audit workflow
    json_path = PROJECT_ROOT / "api" / "daily-review.json"
    try:
        write_review_json(target_date, episodes, missed_issues, json_path)
    except Exception as exc:
        logger.warning("Failed to write daily-review.json: %s", exc)

    # Summary
    n_missed = sum(1 for i in missed_issues if i.severity == "critical")
    n_skipped = sum(1 for i in missed_issues if i.severity == "warning")
    parts = [f"{len(episodes)} episode(s)"]
    if n_missed:
        parts.append(f"{n_missed} missed")
    if n_skipped:
        parts.append(f"{n_skipped} skipped")
    parts.extend([f"{total_critical} critical", f"{total_warnings} warning(s)"])
    logger.info("=== Review complete: %s ===", ", ".join(parts))

    # Exit 1 ONLY for operational problems (a missed episode) so the daily
    # audit pages the operator when something genuinely didn't ship. Editorial
    # criticals + warnings return 2 (recorded, non-paging). See module docstring.
    return _review_exit_code(operational_critical, editorial_critical, total_warnings)


def write_review_json(
    target_date: datetime.date,
    episodes: List[EpisodeReview],
    missed_issues: List[Issue],
    output_path: Path,
) -> None:
    """Write a machine-readable summary for automation and the dashboard."""
    all_issues = list(missed_issues)
    for ep in episodes:
        all_issues.extend(ep.issues)

    critical = [i for i in all_issues if i.severity == "critical"]
    warnings = [i for i in all_issues if i.severity == "warning"]

    # Identify shows that should be auto-retried (missed with no skip marker)
    retry_candidates = []
    for issue in missed_issues:
        if issue.severity == "critical" and "Missed episode" in issue.title:
            retry_candidates.append(issue.show)

    # Nov 3 2026: the audit's own precision floor. A YES flag is grounded
    # when it quoted a sentence the text contains; the share is null when
    # no flag was raised (unmeasured, never 0 or 1).
    grounded = sum(len(ep.grounded_flags) for ep in episodes)
    ungrounded = sum(len(ep.ungrounded_flags) for ep in episodes)
    scores = [ep.quality_score for ep in episodes if ep.quality_score is not None]

    data = {
        "date": target_date.isoformat(),
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "summary": {
            "episodes_reviewed": len(episodes),
            "critical_issues": len(critical),
            "warning_issues": len(warnings),
            "missed_episodes": len([i for i in missed_issues if i.severity == "critical"]),
            "skipped_episodes": len([i for i in missed_issues if i.severity == "warning"]),
            "ai_reviewed": sum(1 for ep in episodes if ep.ai_reviewed),
            "ai_scored": len(scores),
            "quality_score_mean": (round(sum(scores) / len(scores), 2) if scores else None),
            "audit_flags_grounded": grounded,
            "audit_flags_ungrounded": ungrounded,
            "audit_flags_grounded_share": (
                round(grounded / (grounded + ungrounded), 3)
                if grounded + ungrounded else None),
        },
        "remediation": {
            "auto_retry_shows": sorted(set(retry_candidates)),
            "recommendation": (
                "Run `gh workflow run run-show.yml -f show=<slug>` for the shows above "
                "if they are not intentionally skipped."
            ) if retry_candidates else "No automatic retries recommended.",
        },
        "missed_and_skipped": [
            {
                "show": i.show,
                "severity": i.severity,
                "title": i.title,
                "detail": i.detail,
            }
            for i in missed_issues
        ],
        "episodes": [
            {
                "show": ep.show_slug,
                "episode_num": ep.episode_num,
                "date": _episode_day(ep, target_date).isoformat(),
                "critical": len([i for i in ep.issues if i.severity == "critical"]),
                "warnings": len([i for i in ep.issues if i.severity == "warning"]),
                # None when the AI layer did not run — never 0.
                "quality_score": ep.quality_score,
                "flags": {c: ep.flags[c] for c in AUDIT_CHECKS if c in ep.flags},
                "grounded_flags": list(ep.grounded_flags),
                "ungrounded_flags": list(ep.ungrounded_flags),
                "issues": [
                    {"severity": i.severity, "title": i.title, "detail": i.detail}
                    for i in ep.issues
                ],
            }
            for ep in episodes
        ],
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    logger.info("Wrote structured review summary to %s", output_path)


def main():
    parser = argparse.ArgumentParser(description="Daily episode quality review")
    parser.add_argument(
        "--date",
        type=lambda s: datetime.date.fromisoformat(s),
        default=audit_day(),
        help="Date to review (YYYY-MM-DD, default: today in Eastern time from "
             "11:15, the day before until then)",
    )
    parser.add_argument(
        "--create-issues",
        action="store_true",
        help="Create GitHub issues for problems found",
    )
    parser.add_argument(
        "--show",
        default="",
        help="Review only a specific show (slug)",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=["log", "claude"],
        default="log",
        help="Output format: 'log' (default) or 'claude' (paste-ready prompt for Claude Code)",
    )
    args = parser.parse_args()

    sys.exit(run_review(args.date, args.create_issues, args.show, args.output_format))


if __name__ == "__main__":
    main()
