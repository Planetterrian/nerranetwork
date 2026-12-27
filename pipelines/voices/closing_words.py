"""How an episode's closing words begin, in turn (Dec 27 2026).

Read side by side, all 36 closes written so far began on what had stayed with
Mira and 33 went on to the tension left open: the prompt's own two headings,
spoken. Either is a fair close once. A prompt that asks for variety writes the
same variation every time, so the code keeps the turn:

* the way in is the one this show has used least recently (``next_way``). It is
  kept with the narration, as ``way_in``;
* a sentence that opens the way three of the show's last six closes did is
  named and asked for again, once (``worn``). What recurs word for word, the
  sign-off and the invitation, is meant to;
* a close that forgot the thank-you or the invitation is asked for again in the
  same breath (``missing``), and the invitation is put in if it is still not
  there (``with_invitation``): it is the one thing the show asks of a listener.

A way in is described here and never quoted: a line in a prompt becomes a line
on the air.

Tried on ten past rooms before it met a guest (``pass_bench.py intro``): the
listener's way in became a health tip after an hour about health, "most people
in this space" was nobody's words, and a question the guest had passed on was
named as still open. So the first is left out of such hours, and the other two
are held to what was said and kept.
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
        "Begin with something that has not happened yet: what the guest expects or means to do next, and by when. "
        "Say that you would like to ask them about it again."),
    "where they differed": (
        "Begin where the guest and the question parted: something the question took for granted that the guest put "
        "right. One sentence for each side, and both sides were said in the room."),
}
#: Something to do this week is advice, after an hour about one of these.
NOT_FOR_THE_LISTENER = {"health", "money", "law"}

INVITATION = ("The Nerra Network is at nerranetwork.com, and anyone with a story, a project or a subject they care "
              "about can apply to be a guest.")
ADDRESS = "The Nerra Network is at nerranetwork.com."
_THANKS = re.compile(r"\bthank", re.I)
_INVITES = re.compile(r"\b(?:anyone|you)\b[^.!?]*\bapply\b|\b(?:apply|be (?:a|our|the next))\b[^.!?]*\bguests?\b"
                      r"|\bapplications? (?:is|are) open\b", re.I)
_ADDRESS = re.compile(r"\bnerra ?network(?:\.| dot )com\b", re.I)


def brief(way: str) -> str:
    """What the edit's prompt is told about the way in."""
    return (WAYS_IN[way] + " It has to be in the transcript, and never something the guest passed on or asked to have "
            "out. If nothing of the kind is there, begin on one sentence of the guest's instead, word for word.")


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


def ways_for(unchecked: Sequence[Dict[str, str]] = ()) -> List[str]:
    """The ways in that suit an hour in which these claims were made
    (``claims_to_check.kept``)."""
    advice = any(c.get("kind") in NOT_FOR_THE_LISTENER for c in unchecked)
    return [way for way in WAYS_IN if way != "the listener" or not advice]


def next_way(closes: Sequence[Dict[str, str]], unchecked: Sequence[Dict[str, str]] = ()) -> str:
    """The way in used least recently; one never used comes first."""
    used = [c["way"] for c in closes]
    return max(ways_for(unchecked), key=lambda way: used.index(way) if way in used else len(used))


def missing(text: str) -> List[str]:
    """What every close carries and this one does not, as the writer is told."""
    gone = [] if _THANKS.search(text or "") else ["thank-you to the guest, by name and for something particular"]
    if not (_INVITES.search(text or "") and _ADDRESS.search(text or "")):
        gone.append("invitation (where the Nerra Network is, and that anyone can apply to be a guest)")
    return gone


def with_invitation(text: str) -> str:
    """The close with the network's address and the invitation in it, put in
    before the sign-off when the writer left one out."""
    text = (text or "").strip()
    line = INVITATION if not _INVITES.search(text) else "" if _ADDRESS.search(text) else ADDRESS
    if not line:
        return text
    at = text.rfind("I'm Mira.")
    at = len(text) if at < 0 else at
    return " ".join(x for x in (text[:at].rstrip(), line, text[at:]) if x)


def worn(text: str, closes: Sequence[Dict[str, str]]) -> List[str]:
    """The sentence openings in *text* that three of *closes* already had."""
    from engine.frame_memory import worn_openers

    def plain(said: str) -> str:            # there, a lone capital is a letter of a ticker
        return re.sub(r"\b[AI]\b", lambda m: m.group().lower(), said)
    return worn_openers(plain(text), [plain(c["text"]) for c in closes])
