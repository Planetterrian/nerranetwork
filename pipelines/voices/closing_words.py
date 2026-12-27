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
* the plan gives the close in four parts with names (``whole``). Asked for as
  one text, seven of ten came without a thank-you, and three still had none
  after a second try;
* one that forgot the thank-you or the invitation all the same (``missing``), or
  that begins on somebody's words without saying whose (``nameless``), is
  written again, and what is still not there is put in (``complete``). The
  invitation is the one thing the show asks of a listener, and a guest's
  sentence in Mira's voice, with no name to it, is Mira's.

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
from typing import Any, Callable, Dict, List, Sequence

from claims_to_check import ACTED_ON, sentences_of

logger = logging.getLogger("nerra_voices")

WINDOW = 6

#: The close as the plan gives it, in the order it is read out.
PARTS = ("opening", "thanks", "find_them", "invitation")
SIGN_OFF = "I'm Mira. Until next time \u2014 the next voice could be yours."

WAYS_IN = {
    "a scene": (
        "Begin inside one thing the guest described: where it was, who was there, what was in front of them. "
        "Two plain sentences, and no lesson drawn from it."),
    "their line": (
        "Begin with the guest's name and one sentence of theirs, word for word: the one a listener would repeat to "
        "somebody tomorrow. Then say, in one sentence, what question it answers."),
    "the listener": (
        "Begin with the listener's own week: one thing to look at, count or ask about where they work or live, "
        "which follows from something the guest explained. Say what the guest said that it comes from. Nothing "
        "about a body, money or the law."),
    "what comes next": (
        "Begin with something that has not happened yet in the guest's own work: what they expect or mean to do "
        "next, and by when. Coming back on the show is not it. Say that you would like to ask them about it again."),
    "where they differed": (
        "Begin where the guest and the question parted: something the question took for granted that the guest put "
        "right. One sentence for each side, and both sides were said in the room."),
}
INVITATION = ("The Nerra Network is at nerranetwork.com, and anyone with a story, a project or a subject they care "
              "about can apply to be a guest.")
ADDRESS = "The Nerra Network is at nerranetwork.com."
_THANKS = re.compile(r"\bthank", re.I)
_INVITES = re.compile(r"\b(?:anyone|you)\b[^.!?]*\bapply\b|\b(?:apply|be (?:a|our|the next))\b[^.!?]*\bguests?\b"
                      r"|\bapplications? (?:is|are) open\b", re.I)
_ADDRESS = re.compile(r"\bnerra ?network(?:\.| dot )com\b", re.I)


def brief(way: str) -> str:
    """What the edit's prompt is told about the way in."""
    return (WAYS_IN[way] + " The guest's name is in the first sentence, before any words of theirs. It has to be in the "
            "transcript, and never something the guest passed on or asked to have out. If nothing of the kind is there, "
            "begin with their name and one sentence of theirs instead, word for word.")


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
    (``claims_to_check.kept``). After one that somebody acts on, something to do
    this week is advice."""
    advice = any(c.get("kind") in ACTED_ON for c in unchecked)
    return [way for way in WAYS_IN if way != "the listener" or not advice]


def next_way(closes: Sequence[Dict[str, str]], unchecked: Sequence[Dict[str, str]] = ()) -> str:
    """The way in used least recently; one never used comes first."""
    used = [c["way"] for c in closes]
    return max(ways_for(unchecked), key=lambda way: used.index(way) if way in used else len(used))


def whole(close: Any) -> str:
    """The close as she reads it out: its four parts, and the sign-off, which is
    ours and never the model's to word."""
    if not isinstance(close, dict):
        return str(close or "").strip()
    said = [re.split(r"\bI['\u2019]m Mira\b", " ".join(str(close.get(part) or "").split()))[0].strip() for part in PARTS]
    return " ".join([text for text in said if text] + [SIGN_OFF])


def _named(text: str, names: Sequence[str]) -> bool:
    return any(name and re.search(rf"\b{re.escape(name)}\b", text, re.I) for name in names)


def nameless(text: str, names: Sequence[str]) -> bool:
    """It begins without the guest's name, or on a quotation with the name after it."""
    return not _named(re.split(r"[\"\u201c]", sentences_of(text)[0], maxsplit=1)[0], names)


def missing(text: str) -> List[str]:
    """What every close carries and this one does not, as the writer is told."""
    gone = [] if _THANKS.search(text or "") else ["thank-you to the guest, by name and for something particular"]
    if not (_INVITES.search(text or "") and _ADDRESS.search(text or "")):
        gone.append("invitation (where the Nerra Network is, and that anyone can apply to be a guest)")
    return gone


def _before_the_sign_off(text: str, line: str) -> str:
    at = text.rfind("I'm Mira.")
    return " ".join(x for x in (text[:at].rstrip(), line, text[at:]) if x)


def complete(text: str, guest: str, names: Sequence[str], theirs: Callable[[str], bool]) -> str:
    """The close with what it still lacks put in, in plain words: the network's
    address and the invitation, thanks to *guest*, and their name in front of an
    opening that is their own words (*theirs* says whether a sentence is one)."""
    text = (text or "").strip()
    first = sentences_of(text)[0]
    if not _named(first, names) and (first[:1] in ("\"", "\u201c") or theirs(first)):
        text = f"{guest} said, {text}"
    if "I'm Mira." not in text:
        text = f"{text} {SIGN_OFF}".strip()
    if not _INVITES.search(text):
        text = _before_the_sign_off(text, INVITATION)
    elif not _ADDRESS.search(text):
        text = _before_the_sign_off(text, ADDRESS)
    return text if _THANKS.search(text) else _before_the_sign_off(text, f"My thanks to {guest} for this conversation.")


def worn(text: str, closes: Sequence[Dict[str, str]]) -> List[str]:
    """The sentence openings in *text* that three of *closes* already had."""
    from engine.frame_memory import worn_openers

    def plain(said: str) -> str:            # there, a lone capital is a letter of a ticker
        return re.sub(r"\b[AI]\b", lambda m: m.group().lower(), said)
    return worn_openers(plain(text), [plain(c["text"]) for c in closes])
