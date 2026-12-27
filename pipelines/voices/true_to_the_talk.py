"""What the show writes about a guest, read against the talk (Dec 27 2026).

The introduction, the close, the notes and the posts are written in one go from
an hour of conversation. Read beside the talk, two of ten closes and most of
the packages then waiting for a person told something wrong about the guest:
several weeks of work had become years, a fivefold rise a threefold one, a view
only Mira had put in a question was theirs, and a story they had from a
colleague was simply so. The guest reads all of it, and some of it is read out
in their own episode.

The prompts say not to, and that did not stop it. Whether one sentence is what
was said is an easier question than writing twenty that are, so another model
answers it, one sentence at a time, and gives the words on the tape that show
it (``not_said``). Words that are not on the tape show nothing, and then the
sentence stands. What it names is written again, once, and then left out.

Never raises, and the log carries a count, never the words: Actions logs are
public and the episode is not published yet.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from claims_to_check import OURS_MAX, lines_of

logger = logging.getLogger("nerra_voices")

#: Nobody is waiting for this one, and it has to notice.
MODEL = "grok-4.7"
#: The words it copies from the tape, with a slip or a stumble tidied away.
TAPE_SHARE = 0.8


def _about(app: Dict[str, Any]) -> str:
    from common import guest_links
    rows = [("Name", app.get("name")), ("Title", app.get("title")), ("Organization", app.get("organization")),
            ("In their own words", app.get("bio")),
            ("Links", ", ".join(link["url"] for link in guest_links(app)))]
    return "\n".join(f"{name}: {' '.join(str(said).split())}" for name, said in rows if said) or "(nothing)"


def not_said(value: Any, transcript: str, show: Any, app: Dict[str, Any]) -> List[Dict[str, str]]:
    """The sentences of *value* that are not what was said, each as ``{"claim":
    the sentence, "fault": what is wrong, "tape": the words that show it}``."""
    lines = list(dict.fromkeys(lines_of(value)))[:OURS_MAX]
    if not lines or not (transcript or "").strip():
        return []
    try:
        from common import llm, load_prompt, parse_json_lenient
        from engine.claims import fuzzy_contains
        said = parse_json_lenient(llm(
            load_prompt("true_to_the_talk.txt", show=show, show_name=show.name, guest_name=app.get("name") or "",
                        about_them=_about(app), lines="\n".join(f"[{n}] {line}" for n, line in enumerate(lines, 1)),
                        transcript=transcript),
            temperature=0.1, max_tokens=8000, step="true_to_the_talk", model=MODEL))
        found: List[Dict[str, str]] = []
        for row in said.get("wrong") or []:
            at = int(row.get("line") or 0) if str(row.get("line") or "").isdigit() else 0
            tape, fault = (" ".join(str(row.get(k) or "").split()) for k in ("tape", "fault"))
            if 1 <= at <= len(lines) and fault and (not tape or fuzzy_contains(tape, transcript, TAPE_SHARE)):
                found.append({"claim": lines[at - 1], "kind": "", "fault": fault, "tape": tape})
    except Exception:  # noqa: BLE001 — a person still reads it, and the guest after them
        logger.exception("what we wrote was not read against the talk (non-fatal)")
        return []
    logger.info("%d of %d sentence(s) of ours are not what was said", len(found), len(lines))
    return found
