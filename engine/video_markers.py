"""Whether a video job's done marker covers a pending handoff (Dec 8 2026).

The handoff and done markers are named by DATE
(``.video_pending_<date>.json`` / ``.video_done_<date>.json``), so a second
episode on the same date (a special, a deep dive, a same-day rerun) wrote
its pending handoff beside the first episode's done marker and every
reader took the done marker as its own: SpaceX Ep158 (the Flight 15
preview, Nov 10) never got its video. A done marker covers a handoff only
when both name the same episode; a marker without an episode number (or an
unreadable one) keeps the old by-date meaning.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional


def _episode(path: Path) -> Optional[int]:
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("episode_num")
        return int(value) if value is not None else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def done_covers(done: Path, pending: Path) -> bool:
    """True when *done* exists and finished the episode *pending* hands over."""
    if not done.exists():
        return False
    if not pending.exists():
        return True
    finished, waiting = _episode(done), _episode(pending)
    if finished is None or waiting is None:
        return True
    return finished == waiting
