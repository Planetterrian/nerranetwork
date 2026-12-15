"""One same-day retry for an episode a run skipped for a chance reason (Dec 8 2026).

In the 30 days to Dec 7 2026 five scheduled episodes were skipped at their
slot (Offshore North Nov 16 and Nov 23, Привет, Русский! Nov 23, Omni View
North America Dec 5, Planetterrian Dec 2). Nothing retried them on purpose.
Three came back only because GitHub's fallback cron for the same slot fired
8-12 hours late and happened to write a long enough script or a clean read;
Offshore North Nov 16 failed that second run too and was never published.
GitHub's cron also drops whole days (Nov 30 and Dec 1), so the "retry" was
luck twice over, and it always landed after the 7 AM Nerra Daily edition.

The causes were chance, not content: a script a few words under its floor
(542 against 550), a spoken-text gate block, a thin draft that a second
generation clears. So a run that skips for one of ``RETRYABLE_SKIP_REASONS``
dispatches ONE more run of the same show at once
(``scripts/followup_dispatch.py retry``), in time for the edition. The skip
marker carries ``skips_today``; a second retryable skip on the same date
never dispatches again, whoever ran it, so there is no loop. A deep dive,
a rehearsal or a test run never retries, and a content decision
(``no_member_demand``, ``insufficient_articles``, ``cross_episode_repeats``,
the source-integrity gate, an empty queue) is never retried: a second run
would decide the same thing or spend a topic.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional, Tuple

#: Skip reasons a second run the same morning can clear: a fresh
#: generation, a fresh synthesis, or a feed that answers on the second try.
RETRYABLE_SKIP_REASONS = frozenset({
    "podcast_script_too_thin",
    "thin_episode",
    "spoken_text_gate",
    "audio_too_short",
    "llm_refusal",
    "rss_fetch_failed",
    # The digest call failed upstream after its own retries (xAI 5xx, a
    # timeout, a dropped connection): FF Dec 15 2026.
    "llm_unavailable",
})

#: Automatic retries per show per date. One: a second skip is a real day,
#: and the late GitHub fallback cron is still there behind it.
MAX_AUTO_RETRIES = 1


def write_skip_marker(marker_path: Path, data: dict) -> dict:
    """Write ``data`` to ``marker_path`` with ``skips_today`` counted.

    ``skips_today`` is how many retryable skips this show has had on this
    date: the previous marker's count (when it is for the same date and a
    retryable reason) plus one for this skip when it is retryable. The
    marker on main comes back with the run's checkout, so the count holds
    across runs. Returns the data written.
    """
    marker_path = Path(marker_path)
    data = dict(data)
    previous = 0
    try:
        old = json.loads(marker_path.read_text(encoding="utf-8"))
        if (isinstance(old, dict) and old.get("date") == data.get("date")
                and old.get("reason") in RETRYABLE_SKIP_REASONS):
            previous = int(old.get("skips_today") or 1)
    except (OSError, ValueError, TypeError):
        previous = 0
    this = 1 if data.get("reason") in RETRYABLE_SKIP_REASONS else 0
    data["skips_today"] = previous + this
    marker_path.parent.mkdir(parents=True, exist_ok=True)
    marker_path.write_text(json.dumps(data, indent=2))
    return data


def retry_decision(marker: Optional[dict], *, today_iso: str,
                   published_today: bool, is_retry: bool = False,
                   deep_dive: bool = False, rehearsal: bool = False
                   ) -> Tuple[bool, str]:
    """``(dispatch, why)`` for one more run of a show that just skipped."""
    if rehearsal:
        return False, "a rehearsal or test run publishes nothing"
    if deep_dive:
        return False, "a deep-dive special is run by hand"
    if is_retry:
        return False, "this run is already the automatic retry"
    if published_today:
        return False, "the show already published today"
    if not isinstance(marker, dict):
        return False, "no skip marker for today (the run did not skip)"
    if marker.get("date") != today_iso:
        return False, f"the skip marker is for {marker.get('date')}, not today"
    reason = marker.get("reason")
    if reason not in RETRYABLE_SKIP_REASONS:
        return False, f"'{reason}' is a content decision, not chance"
    skips = int(marker.get("skips_today") or 1)
    if skips > MAX_AUTO_RETRIES:
        return False, f"already skipped {skips} times today ({reason})"
    return True, f"skipped for '{reason}'; one more run may clear it"
