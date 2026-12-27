"""How an episode's closing words begin, in turn (Dec 27 2026).

Read side by side, all 36 closes written so far began on what had stayed with
Mira and 33 went on to the tension left open: the prompt's own two headings,
spoken. Either is a fair close once. A prompt that asks for variety writes the
same variation every time, so the code keeps the turn:

* the way in is the one this show has used least recently (``next_way``). It is
  kept with the narration, as ``way_in``;
* a sentence that opens the way three of the show's last six closes did is
  named and asked for again, once (``worn``). What recurs word for word, the
  sign-off and the invitation, is meant to.

A way in is described here and never quoted: a line in a prompt becomes a line
on the air.
"""

from __future__ import annotations

import logging
import re
from typing import Dict, List, Sequence

logger = logging.getLogger("nerra_voices")

WINDOW = 6

WAYS_IN = {
    "a scene": (
        "Begin inside one thing the guest described: where it was, who was there, what was in front of them. "
        "Two plain sentences, and no lesson drawn from it."),
    "their line": (
        "Begin on one sentence of the guest's, word for word and with their name on it: the one a listener would "
        "repeat to somebody tomorrow. Then say, in one sentence, what question it answers."),
    "the listener": (
        "Begin with the listener's own week: one thing to look at, count or ask about where they work or live, "
        "which follows from something the guest explained. Say what the guest said that it comes from. Nothing "
        "about a body, money or the law."),
    "what comes next": (
        "Begin with something that has not happened yet: what the guest expects and by when, or the question the "
        "hour never got to. Say that you would like to ask them about it again."),
    "where they differed": (
        "Begin where the guest and the question parted: something the question took for granted that the guest put "
        "right, or something most people in their work would say and this guest does not. One sentence for each side."),
}


def brief(way: str) -> str:
    """What the edit's prompt is told about the way in."""
    return (WAYS_IN[way] + " It has to be in the transcript. If nothing of the kind is there, begin on one sentence "
            "of the guest's instead, word for word.")


def before(show: str, interview_id: str = "") -> List[Dict[str, str]]:
    """The show's last closes, newest first, as ``{"way", "text"}``. One an
    interview, since a second cut of a room is not another episode, and never
    this interview's own. Empty when they cannot be read: a close is still written."""
    from common import sb_select
    try:
        rows = sb_select("episode_edits", "select=interview_id,narration&order=created_at.desc"
                         f"&limit={5 * WINDOW}")
    except Exception:  # noqa: BLE001
        logger.exception("the last closes could not be read (non-fatal)")
        return []
    closes, seen = [], {interview_id}
    for row in rows or []:
        narration = row.get("narration") or {}
        if row.get("interview_id") in seen or narration.get("show") != show:
            continue
        seen.add(row.get("interview_id"))
        text = next((s.get("text") for s in narration.get("segments") or [] if s.get("id") == "outro"), "")
        if text:
            closes.append({"way": str(narration.get("way_in") or ""), "text": str(text)})
    return closes[:WINDOW]


def next_way(closes: Sequence[Dict[str, str]]) -> str:
    """The way in used least recently; one never used comes first."""
    used = [c["way"] for c in closes]
    return max(WAYS_IN, key=lambda way: used.index(way) if way in used else len(used))


def worn(text: str, closes: Sequence[Dict[str, str]]) -> List[str]:
    """The sentence openings in *text* that three of *closes* already had."""
    from engine.frame_memory import worn_openers

    def plain(said: str) -> str:            # there, a lone capital is a letter of a ticker
        return re.sub(r"\b[AI]\b", lambda m: m.group().lower(), said)
    return worn_openers(plain(text), [plain(c["text"]) for c in closes])
