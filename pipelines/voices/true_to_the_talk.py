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
it (``Talk.not_said``). Words that are not on the tape show nothing, and then
the sentence stands. Two of them read it, neither knowing what the other said:
one alone missed about one wrong sentence in six. What either names is written
again, and what is wrong still is left out (``mira_says.py`` for what is read
out, ``post_interview.run_editorial_passes`` for what is printed).

Never raises, and the log carries a count, never the words: Actions logs are
public and the episode is not published yet.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from claims_to_check import OURS_MAX, lines_of

logger = logging.getLogger("nerra_voices")

#: Nobody is waiting for this one, and it has to notice.
MODEL = "grok-4.7"
#: Of the 25 sentences that two readings of the same six packages named, 17 were
#: in both: one had missed three of them, the other five.
READERS = 2
#: The words it copies from the tape, with a slip or a stumble tidied away.
TAPE_SHARE = 0.8


def _about(app: Dict[str, Any]) -> str:
    from common import guest_links
    rows = [("Name", app.get("name")), ("Title", app.get("title")), ("Organization", app.get("organization")),
            ("In their own words", app.get("bio")),
            ("Links", ", ".join(link["url"] for link in guest_links(app)))]
    return "\n".join(f"{name}: {' '.join(str(said).split())}" for name, said in rows if said) or "(nothing)"


@dataclass
class Talk:
    """One conversation, and the sentences of ours that have been read against
    it. None is read twice: what was right the first time stays right, and only
    what was written again is asked about again."""
    transcript: str
    show: Any
    app: Dict[str, Any]
    _read: Dict[str, Dict[str, str]] = field(default_factory=dict)

    def not_said(self, value: Any) -> Optional[List[Dict[str, str]]]:
        """The sentences of *value* that are not what was said, each as
        ``{"claim": the sentence, "fault": what is wrong, "tape": the words that
        show it}``. ``None`` when that could not be read, which is never []."""
        lines = list(dict.fromkeys(lines_of(value)))
        new = [line for line in lines if line not in self._read][:OURS_MAX]
        if new:
            found = self._ask(new)
            if found is None:
                return None
            self._read.update({line: found.get(line, {}) for line in new})
            logger.info("%d of %d sentence(s) of ours are not what was said", len(found), len(new))
        return [self._read[line] for line in lines if self._read.get(line)]

    def _ask(self, lines: List[str]) -> Optional[Dict[str, Dict[str, str]]]:
        """What any of the readers names. ``None`` when none of them could read it."""
        with ThreadPoolExecutor(max_workers=READERS) as pool:
            read = [found for found in pool.map(self._reader, [lines] * READERS) if found is not None]
        named: Dict[str, Dict[str, str]] = {}
        for row in (row for found in read for row in found.values()):
            if not named.get(row["claim"], {}).get("tape"):     # the one with the words that show it, where there is one
                named[row["claim"]] = row
        return named if read else None

    def _reader(self, lines: List[str]) -> Optional[Dict[str, Dict[str, str]]]:
        try:
            from address import pronoun_rule
            from common import llm, load_prompt, parse_json_lenient
            from engine.claims import fuzzy_contains
            said = parse_json_lenient(llm(
                load_prompt("true_to_the_talk.txt", show=self.show, show_name=self.show.name,
                            guest_name=self.app.get("name") or "", guest_pronouns=pronoun_rule(self.app),
                            about_them=_about(self.app),
                            lines="\n".join(f"[{n}] {line}" for n, line in enumerate(lines, 1)),
                            transcript=self.transcript),
                temperature=0.1, max_tokens=8000, step="true_to_the_talk", model=MODEL))
            found: Dict[str, Dict[str, str]] = {}
            for row in said["wrong"]:
                at = int(row.get("line") or 0) if str(row.get("line") or "").isdigit() else 0
                tape, fault = (" ".join(str(row.get(k) or "").split()) for k in ("tape", "fault"))
                if 1 <= at <= len(lines) and fault and (not tape or fuzzy_contains(tape, self.transcript, TAPE_SHARE)):
                    found[lines[at - 1]] = {"claim": lines[at - 1], "fault": fault, "tape": tape}
            return found
        except Exception:  # noqa: BLE001 — a person still reads it, and the guest after them
            logger.exception("what we wrote was not read against the talk (non-fatal)")
            return None


def told(row: Dict[str, str]) -> str:
    """One of them, as the writer is told of it."""
    heard = f'; the interview has "{row["tape"]}"' if row.get("tape") else ""
    return f'this is not what was said: "{row["claim"]}" ({row["fault"].rstrip(".")}{heard})'
