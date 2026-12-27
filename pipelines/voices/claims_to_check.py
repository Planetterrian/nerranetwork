"""What a person should look at before an interview is published (Dec 26 2026).

Every sentence of the news shows is checked against a source. An interview is
one person's word, and until now nothing read it for the sentence a listener
might act on, or for one the host had said back as if it were settled.
Whether that is published is a person's decision, so this pass decides
nothing. It puts the list, with times, at the top of the review email, and
keeps it beside the interview's measurements.

Never raises, never blocks, and the log carries a count, never the words
(Actions logs are public and the episode is not published yet).
"""

from __future__ import annotations

import html
import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger("claims_to_check")

KINDS = {"health": "health", "money": "money", "law": "law", "person": "about somebody not in the room",
         "fact": "a fact worth checking", "off_limits": "something they asked to keep out"}
MIRA = {"repeated": "Mira said it back as if it were settled.", "said_it": "Mira said it herself.",
        "asked": "Mira asked how they know.", "let_stand": ""}
CLAIMS_MAX = 8
#: A claim of one of these kinds is one a listener acts on.
ACTED_ON = frozenset({"health", "money", "law"})
#: So many sentences of ours are read for claims at a time (``ours``).
OURS_MAX = 120
#: An application's own words are a line or two; this is for the one that is not.
OFF_LIMITS_WORDS = 120
#: A time the transcript does not have within this many seconds is invented.
AT_SLACK_SEC = 8
#: A sentence of the narration that has this share of a claim's words says it.
NARRATION_SAYS = 0.6
#: A line of the tape is stamped with the second it starts in, so this much of
#: it has to be in the edit before the email gives it a time there.
LINE_SEC = 3.0
_AT_RE = re.compile(r"^\[(\d{1,3}):(\d{2})\]", re.M)


def _seconds(at: Any) -> Optional[int]:
    m = re.match(r"^\[?(\d{1,3}):(\d{2})\]?$", str(at or "").strip())
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def read(raw: Any, transcript: str) -> List[Dict[str, str]]:
    """The model's list, checked: a known kind, a time that is in the tape."""
    times = [int(a) * 60 + int(b) for a, b in _AT_RE.findall(transcript or "")]
    out: List[Dict[str, str]] = []
    for row in (raw or {}).get("claims") or [] if isinstance(raw, dict) else []:
        if not isinstance(row, dict):
            continue
        at, kind = _seconds(row.get("at")), str(row.get("kind") or "").strip().lower()
        claim = " ".join(str(row.get("claim") or "").split())
        if kind not in KINDS or not claim or at is None or not any(abs(at - t) <= AT_SLACK_SEC for t in times):
            continue
        mira = str(row.get("mira") or "").strip().lower()
        who = "host" if str(row.get("who") or "").strip().lower() in ("host", "mira") else "guest"
        out.append({"at": f"{at // 60:02d}:{at % 60:02d}", "who": who, "kind": kind,
                    "claim": " ".join(claim.split()[:30]), "mira": mira if mira in MIRA else "",
                    "why": " ".join(str(row.get("why") or "").split()[:20])})
    return out[:CLAIMS_MAX]


def find(transcript: str, show: Any, guest: str, off_limits: str = "") -> Optional[List[Dict[str, str]]]:
    """The list, or ``None`` when it could not be made (never the same as [])."""
    try:
        from common import llm, load_prompt, parse_json_lenient
        text = llm(load_prompt("claims_to_check.txt", show=show, show_name=show.name,
                               guest_name=guest, off_limits=(off_limits or "").strip() or "(nothing)",
                               transcript=transcript),
                   temperature=0.2, max_tokens=1800, step="claims_to_check")
        found = read(parse_json_lenient(text), transcript)
        logger.info("%d thing(s) to check before this is published", len(found))
        return found
    except Exception:  # noqa: BLE001 — a person still listens before it goes out
        logger.exception("the claims pass did not run (non-fatal)")
        return None


def keep(interview_id: str, found: Optional[List[Dict[str, str]]]) -> None:
    """Beside the interview's measurements, every other note as it was. A tape
    that could not be measured has no row, and the list is kept all the same:
    the review email and the narration read it from here."""
    if found is None:
        return
    try:
        from common import sb_insert, sb_select, sb_update
        rows = sb_select("episode_metrics", f"interview_id=eq.{interview_id}&select=interview_id,notes")
        notes = {**((rows[0].get("notes") or {}) if rows else {}), "claims_to_check": found}
        if rows:
            sb_update("episode_metrics", f"interview_id=eq.{interview_id}", {"notes": notes})
        else:
            sb_insert("episode_metrics", {"interview_id": interview_id, "notes": notes})
    except Exception:  # noqa: BLE001
        logger.exception("the claims list was not kept (non-fatal)")


def kept(interview_id: str) -> List[Dict[str, str]]:
    """The list as it was kept; empty when there is none, or it cannot be read."""
    if not interview_id:
        return []
    try:
        from common import sb_select
        rows = sb_select("episode_metrics", f"interview_id=eq.{interview_id}&select=notes") or []
        found = ((rows[0].get("notes") or {}) if rows else {}).get("claims_to_check") or []
        return [c for c in found if isinstance(c, dict) and c.get("claim")]
    except Exception:  # noqa: BLE001
        logger.exception("the claims list was not read (non-fatal)")
        return []


def asked_out(off_limits: Any) -> str:
    """What the guest asked beforehand to keep out, in their words, for whoever
    writes in the show's voice. The room was told it from the first interview;
    the writers were not, and Dec 26 2026 they wrote what a guest had asked us
    not to. It does not wait for the list: it is there when that failed."""
    said = " ".join(str(off_limits or "").split())
    if said.lower().strip(".") in ("", "none", "no", "n/a", "nothing"):
        return ""
    return ("\nBefore the interview the guest asked for this, and everything you write keeps to it: "
            + " ".join(said.split()[:OFF_LIMITS_WORDS]))


def for_narration(found: List[Dict[str, str]], off_limits: Any = "") -> str:
    """The list as the writer of the introduction and the close is given it."""
    return ("\n".join(f"- ({KINDS.get(c.get('kind') or '', 'to check')}) {c['claim']}" for c in found)
            or "(none were listed)") + asked_out(off_limits)


def for_copy(found: Optional[List[Dict[str, str]]], off_limits: Any = "") -> str:
    """What everything written in the show's voice after an interview is told:
    one text for the notes, the posts, the titles, the clips, the plugs other
    shows read out and the newsletter (Dec 26 2026: the introduction and the
    close were held to it, and the notes beside them opened on the claim)."""
    listed = "\n".join(f"- ({KINDS.get(c.get('kind') or '', 'to check')}, said at {c.get('at') or '?'}) {c['claim']}"
                       for c in found or [])
    return ("WHAT NOBODY HAS CHECKED. These were said in the conversation, and somebody might act on them:\n"
            + (listed or ("(none were listed)" if found is not None else "(the list could not be made)"))
            + asked_out(off_limits)
            + "\nThe guest may say them in the episode. What you write is the show speaking, so leave them out of it, and "
              "anything like them that the list missed: what something does for a body, a purse or a court case, however "
              "you attribute it, and in the guest's own quoted words too. That holds for a title, a takeaway, a pull "
              "quote, the moment a clip is cut from and a post written for the guest. Say what they went through, what "
              "they are building and what is still open. What ended an illness or a pain is one of these even when it was "
              "their own: say that they went through it, never what ended it. Nobody here has seen a guest's records, "
              "results or papers, so never say that anything is proven, documented or backed up. And never say that "
              "something was left out, or what the conversation kept to.")


def _stems(text: str) -> set:
    return {w[:6] for w in re.findall(r"[a-z0-9']+", str(text or "").lower()) if len(w) > 3}


def _claims(found: Optional[List[Dict[str, str]]]) -> tuple:
    """``(the words of each thing nobody has checked, the sentences that are
    wrong as they stand)``. The second are ours, read against the talk
    (``true_to_the_talk.py``): the same sentence put right shares nearly every
    word with the wrong one, so it is that sentence or none."""
    rows = found or []
    return ([c for c in (_stems(r["claim"]) for r in rows if "fault" not in r) if len(c) >= 3],
            {" ".join(r["claim"].split()) for r in rows if "fault" in r})


def _says(sentence: str, claims: tuple) -> bool:
    worded, whole = claims
    mine = _stems(sentence)
    return " ".join(sentence.split()) in whole or any(len(c & mine) / len(c) >= NARRATION_SAYS for c in worded)


_ENDS = re.compile("".join(rf"(?<!\b{short}\.)" for short in ("Dr", "Mr", "Ms", "Mrs", "Prof", "St", "[A-Z]"))
                   + r"(?:(?<=[.!?])|(?<=[.!?][\"\u201d\u2019')]))\s+")
#: What stands in front of the words on a line: a bullet, a quote mark, a number.
_LEAD = re.compile(r"\s*(?:(?:[-*>]|\d+\.)\s+)*")


def sentences_of(text: str) -> List[str]:
    """Where a sentence ends, and "Dr." is not one."""
    return _ENDS.split(str(text or "").strip())


def on_the_list(sentence: str, found: Optional[List[Dict[str, str]]]) -> bool:
    """Whether *sentence* says one of *found*: what ``out_of_narration`` and
    ``out_of_copy`` take out."""
    return _says(sentence, _claims(found))


def lines_of(value: Any) -> List[str]:
    """Every sentence of a piece of copy, cut the way ``out_of_copy`` takes them
    out. A clip is what is written about it: the words in it are the guest's."""
    if isinstance(value, str):
        return [s for line in value.splitlines() for s in sentences_of(line[_LEAD.match(line).end():]) if s]
    if isinstance(value, dict) and "start" in value:
        return [f"{value.get('title') or ''}. {value.get('why') or ''}"]
    return [s for v in (value.values() if isinstance(value, dict) else value if isinstance(value, list) else ())
            for s in lines_of(v)]


def ours(value: Any, found: Optional[List[Dict[str, str]]], show: Any, guest: str) -> List[Dict[str, str]]:
    """What *value*, written in the show's own voice, claims beyond the list, as
    more of the same list.

    Told to leave out "anything like them that the list missed", the writers did
    not. Tried on past rooms on Dec 27 2026, the close of an hour about health
    said what a movement does for a body, the newsletter what a session does,
    and neither was among the eight things the list can hold. Whether one
    sentence is such a claim is a much easier question than never writing one,
    so a second reader answers it.

    Asked only after an hour with a claim in it that somebody acts on, or whose
    list could not be made. Never raises, and the log carries a count."""
    if found is not None and not any(c.get("kind") in ACTED_ON for c in found):
        return []
    lines = list(dict.fromkeys(lines_of(value)))[:OURS_MAX]
    if not lines:
        return []
    try:
        from common import llm, load_prompt, parse_json_lenient
        said = parse_json_lenient(llm(
            load_prompt("claims_in_our_words.txt", show=show, show_name=show.name, guest_name=guest,
                        lines="\n".join(f"[{n}] {line}" for n, line in enumerate(lines, 1))),
            temperature=0.1, max_tokens=800, step="claims_to_check"))
        named = {int(n) for n in said.get("lines") or [] if str(n).isdigit()}
    except Exception:  # noqa: BLE001 — the list and the person who reads it are still there
        logger.exception("our own words were not read for claims (non-fatal)")
        return []
    logger.info("%d of %d sentence(s) of ours claim something", len(named), len(lines))
    return [{"claim": line, "kind": ""} for n, line in enumerate(lines, 1) if n in named]


def out_of_narration(text: str, found: List[Dict[str, str]]) -> str:
    """An introduction or a close without the sentences that say one of them.

    The guest may say it on the tape. Read out by Mira, even as something they
    said, it is the show telling a listener. Dec 26 2026: a close written for
    the edit did that, and then gave the address of the guest's site. What a
    listener has to hear is put back in afterwards (``mira_says.finished``)."""
    claims, sentences = _claims(found), sentences_of(text)
    left = [s for s in sentences if not _says(s, claims)]
    if len(left) == len(sentences):
        return text
    logger.warning("%d of %d sentence(s) taken out of the narration", len(sentences) - len(left), len(sentences))
    return " ".join(left)


def _prose_without(text: str, claims: tuple) -> str:
    """Notes or a post without the sentences that say one. The lines, the
    bullets and the link a sentence carried stay as they were."""
    out: List[str] = []
    quote_gone = False
    for line in str(text or "").splitlines():
        lead = _LEAD.match(line).group(0)
        if quote_gone and lead.strip() == ">" and re.match(r"[-\u2013\u2014]", line[len(lead):]):
            continue                      # the name under a quote that is no longer there
        said = sentences_of(line[len(lead):])
        left = [x if not _says(x, claims) else ("{episode_url}" if "{episode_url}" in x else "") for x in said]
        quote_gone = left != said and not any(left) and lead.strip() == ">"
        if left == said:
            out.append(line)
        elif any(left):
            out.append(lead + " ".join(x for x in left if x))
    return "\n".join(out)


def out_of_copy(value: Any, found: Optional[List[Dict[str, str]]]) -> Any:
    """An editorial pass's output without what nobody has checked: prose loses
    the sentences that say it, a list of clips the ones cut from such a moment,
    titles and plugs the ones that are one. Unchanged when nothing is there."""
    claims = _claims(found)
    if not found or not value:
        return value
    if isinstance(value, str):
        return _prose_without(value, claims) if any(_says(x, claims) for x in lines_of(value)) else value
    if isinstance(value, list):
        if any(isinstance(x, dict) and "start" in x for x in value):
            times = [t for t in (_seconds(c.get("at")) for c in found) if t is not None]
            return [x for x in value if not _says(f"{x.get('title') or ''}. {x.get('why') or ''}", claims)
                    and not any(float(x["start"]) - LINE_SEC < t < float(x["end"]) for t in times)]
        return [x for x in value if not (isinstance(x, str) and any(_says(y, claims) for y in (x, *lines_of(x))))]
    if isinstance(value, dict):
        return {k: out_of_copy(v, found) for k, v in value.items()}
    return value


def _when(at: str, clock: Any) -> str:
    """Where in the episode a line of the room's tape is heard. ``clock``: the
    edit's own (``edit_transcript.edit_clock``); without one, the tape's time."""
    t = _seconds(at)
    if not clock or t is None:
        return at
    from edit_transcript import room_to_edit, stamp
    if not any(float(s[0]) < t + LINE_SEC and t < float(s[1]) for s in clock):
        return "not in this edit"
    there = room_to_edit(clock, t)
    return "not in this edit" if there is None else stamp(there).strip("[]")


def for_email(interview_id: str, clock: Any = None) -> str:
    """The list as it stands in the review email, above everything about craft,
    with the times of the episode the email links to."""
    found = kept(interview_id)
    if not found:
        return ""
    items = "".join(
        f"<li><b>{html.escape(_when(c['at'], clock))}</b> ({html.escape(KINDS.get(c['kind'], c['kind']))}): "
        f"{html.escape(c['claim'])}{'' if c['claim'].endswith(('.', '?', '!')) else '.'}"
        + (f" {html.escape(MIRA[c['mira']])}" if MIRA.get(c.get("mira") or "") else "")
        + (f" <span style='color:#555'>{html.escape(c['why'])}</span>" if c.get("why") else "") + "</li>"
        for c in found)
    return ("<div style='background:#FEF3C7;border-left:4px solid #D97706;padding:.8em 1em;margin:0 0 1em'>"
            "<b>Before you approve, decide about these.</b> They were said on the tape and nobody has checked them. "
            f"Times are {'in the episode linked above' if clock else 'from the start of the recording, before the edit'}."
            f"<ul style='margin:.4em 0 0 1.1em;padding:0'>{items}</ul></div>")
