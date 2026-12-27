"""What Mira says around an interview, checked part by part (Dec 27 2026).

The line before the opening clip, the introduction and the close are written by
the plan (``auto_edit.plan``) with everything else about the edit, and asking
for a thing is not having it. On ten past rooms, asked the way the pipeline
asks, three introductions never said the show's name or hers, three closes
thanked nobody after a second try, two spoke the guest's words as though they
were Mira's, and after an hour about health she said what a movement does for a
body. The second try also wrote the whole plan again, so a part that had been
right could come back wrong, and the cut could move.

So each part is read by itself (``Room.wrong_with``). One with something wrong
is written again, twice at most, with what it said and what was wrong with it in
front of the writer, and is kept only when less is wrong with it (``mended``).
What a listener must hear, and is still not there, is put in (``finished``).

An edit is never lost to any of this, and the log carries counts, never words:
Actions logs are public and the episode is not published yet.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

import claims_to_check
import closing_words
import true_to_the_talk
from address import GUESSED, first_name, guessed, honorific, spoken, surname

logger = logging.getLogger("nerra_voices")

Parts = Dict[str, str]


def parts_of(plan: Dict[str, Any]) -> Parts:
    """The three things she reads out, each as one text."""
    clip = plan.get("cold_open")
    return {"lead": str(clip.get("lead") or "").strip() if isinstance(clip, dict) else "",
            "intro": str(plan.get("intro") or "").strip(), "outro": closing_words.whole(plan.get("outro"))}


def _with(plan: Dict[str, Any], parts: Parts) -> Dict[str, Any]:
    out = {**plan, "intro": parts["intro"], "outro": parts["outro"]}
    if isinstance(plan.get("cold_open"), dict):
        out["cold_open"] = {**plan["cold_open"], "lead": parts["lead"]}
    return out


def unsaid(intro: str, show_name: str) -> Dict[str, str]:
    """What a listener has to hear before the conversation starts and does not,
    each with the plain sentence that says it."""
    ours = re.sub(re.escape(show_name), " ", intro, flags=re.I)         # one of the shows has "AI" in its name
    an_ai = re.search(r"\bMira\b", ours) and re.search(r"\bAI\b|\bartificial intelligence\b", ours, re.I)
    return {**({} if show_name.lower() in intro.lower() else
               {"the show's name": f"This is {show_name}, from the Nerra Network."}),
            **({} if an_ai else {"that you are Mira, an AI": "I'm Mira, an AI."})}


def with_the_show(intro: str, show_name: str) -> str:
    """The introduction with those sentences in it, after its first."""
    gone = unsaid(intro, show_name)
    if not gone:
        return intro
    first = claims_to_check.sentences_of(intro)[0]
    return " ".join(x for x in (first, *gone.values(), intro.strip()[len(first):].strip()) if x)


@dataclass
class Room:
    """What the three are read against."""
    show: Any
    app: Dict[str, Any]
    cohost: str
    closes: Sequence[Dict[str, str]]                    # closing_words.before
    unchecked: Sequence[Dict[str, str]]                 # claims_to_check.kept
    theirs: Callable[[str], bool]                       # is this sentence the guest's own, on the tape?
    talk: Optional[true_to_the_talk.Talk] = None        # what was said, to read hers against
    _claims: Dict[str, bool] = field(default_factory=dict)      # sentences of hers that have been read

    @property
    def names(self) -> List[str]:
        return [first_name(self.app), surname(self.app)]

    @property
    def guest(self) -> str:
        """Their name as she would say it the first time."""
        return spoken(self.app) if honorific(self.app) else str(self.app.get("name") or first_name(self.app))

    def not_hers(self, parts: Parts) -> Dict[str, Dict[str, str]]:
        """``{part: {sentence: why it is not hers to say}}``. It is on the list of
        what nobody has checked, it says what something does for a body, a purse
        or a court case though the list has not got it (``claims_to_check.ours``),
        or it is not what was said (``true_to_the_talk.py``).

        ``finished`` takes each of them out, so the writer is told of each of
        them first: a close lost its whole opening to one the writer had not
        heard of. No sentence is read twice."""
        said = {part: claims_to_check.sentences_of(text) for part, text in parts.items()}
        if new := [s for lines in said.values() for s in lines if s and s not in self._claims]:
            found = {c["claim"] for c in claims_to_check.ours(new, list(self.unchecked), self.show, self.guest)}
            self._claims.update({s: s in found or claims_to_check.on_the_list(s, list(self.unchecked)) for s in new})
        untrue = {row["claim"]: true_to_the_talk.told(row) for row in (self.talk.not_said(parts) if self.talk else None) or []}

        def why(s: str) -> str:
            return (f"this is not the show's to say, however it is attributed: {s}" if self._claims.get(s)
                    else untrue.get(s, ""))
        return {part: {s: why(s) for s in lines if why(s)} for part, lines in said.items()}

    def wrong_with(self, parts: Parts) -> Dict[str, List[str]]:
        """``{part: [what is wrong, as the writer is told]}``; a part that is
        fine, or is not there, is not in it."""
        found = {part: [GUESSED] if guessed([text], self.app, self.cohost) else [] for part, text in parts.items()}
        found["intro"] += [f"it never says {what}" for what in unsaid(parts["intro"], self.show.name)]
        found["outro"] += [f"a sentence opens the way it did in several of the last episodes ({opener}): say that part "
                           "another way" for opener in closing_words.worn(parts["outro"], self.closes)]
        found["outro"] += [f"it has no {what}" for what in closing_words.missing(parts["outro"])]
        if closing_words.nameless(parts["outro"], self.names):
            found["outro"].append("it begins without saying whose words or whose story it is: the guest's name goes "
                                  "in the first sentence, before any words of theirs")
        for part, lines in self.not_hers(parts).items():
            found[part] += lines.values()
        return {part: faults for part, faults in found.items() if faults and (parts[part] or part != "lead")}


_AS_JSON = {"lead": '"lead": "..."', "intro": '"intro": "..."',
            "outro": '"outro": {' + ", ".join(f'"{part}": "..."' for part in closing_words.PARTS) + "}"}


#: How often what is wrong is asked for again. After one more try, two of five
#: past rooms still had a sentence nobody had said, and taking it out left a close
#: without its opening, or "My guest is ..." and nothing more before the clip.
ASKS = 2
#: Said the last time only. One close was written three times over, and each time
#: it gave the guest a line they had quoted from somebody else.
ANOTHER = (" What is still wrong for what it says does not come right in other words: leave that line, and tell "
           "something else the guest said or did.")


def _again(parts: Dict[str, Any], wrong: Dict[str, List[str]], last: bool = False) -> str:
    """What the writer is told, after the whole of the first prompt."""
    said = "\n".join(
        f"- {part}: {json.dumps(parts[part], ensure_ascii=False)}\n"
        f"  Wrong with it, or with a try before it: {'. And '.join(faults)}." for part, faults in wrong.items())
    return ("\n\nSTRICT RETRY. The plan is made and the cut stays as it is. This is what you wrote for Mira to say, "
            f"and what is wrong with it:\n{said}\nWrite {'that' if len(wrong) == 1 else 'those'} again by the rules "
            "above. Change what is wrong, keep what is not, and add nothing the transcript does not say."
            f"{ANOTHER if last else ''} Return one JSON object with this in it and nothing else: {{{', '.join(_AS_JSON[part] for part in wrong)}}}")


def mended(plan: Dict[str, Any], room: Room, write: Callable[[str], str]) -> Dict[str, Any]:
    """*plan* with every part that has something wrong with it asked for again, by
    *write*, ``ASKS`` times at most. One that comes back no better, or not at
    all, stays, and the next time the writer hears what was wrong with that try
    too: one had come back as the same claim in other words."""
    parts, outro = parts_of(plan), plan.get("outro")            # the close as it was written, in its four parts
    wrong, tried = room.wrong_with(parts), {part: [] for part in parts}
    for ask in range(ASKS):
        if not wrong:
            break
        told = {part: list(dict.fromkeys([*faults, *tried[part]])) for part, faults in wrong.items()}
        try:
            from common import parse_json_lenient
            got = parse_json_lenient(write(_again({**parts, "outro": outro}, told, last=ask == ASKS - 1)))
            new = parts_of({"intro": got.get("intro"), "cold_open": {"lead": got.get("lead")}, "outro": got.get("outro")})
            new = {part: new[part] or parts[part] for part in wrong}
            still = room.wrong_with({**parts, **new})
        except (Exception, SystemExit):  # noqa: BLE001
            logger.exception("what Mira says was not written again (non-fatal)")
            break
        better = [part for part in wrong if len(still.get(part, [])) < len(wrong[part])]
        logger.info("asked again for %d of the 3 things Mira says; %d came back better", len(wrong), len(better))
        parts.update({part: new[part] for part in better})
        outro = got.get("outro") if "outro" in better else outro
        tried.update({part: [*told[part], *still.get(part, [])] for part in wrong})
        wrong = {part: faults for part in wrong if (faults := still.get(part, []) if part in better else wrong[part])}
    return _with(plan, parts)


def finished(plan: Dict[str, Any], room: Room, only_theirs: Callable[[str], str]) -> Dict[str, Any]:
    """*plan* as it is recorded: no address but the guest's own (*only_theirs*),
    nothing nobody has checked, and what a listener must hear put in."""
    parts = parts_of(plan)
    not_hers = room.not_hers(parts)
    opened = claims_to_check.sentences_of(parts["intro"])[0]
    for part in ("intro", "outro"):
        parts[part] = only_theirs(claims_to_check.out_of_narration(
            parts[part], [*room.unchecked, *({"claim": line, "fault": why} for line, why in not_hers[part].items())]))
    # Who is speaking in the clip is said twice, and plainly when it cannot be said another way.
    parts["lead"] = f"My guest is {room.guest}." if not_hers["lead"] else only_theirs(parts["lead"])
    if opened in not_hers["intro"] and not parts["intro"].startswith(opened):
        parts["intro"] = f"That's {room.guest}. {parts['intro']}".strip()
    parts["intro"] = with_the_show(parts["intro"], room.show.name)
    parts["outro"] = closing_words.complete(parts["outro"], room.guest, room.names, room.theirs)
    return _with(plan, parts)
