"""What Mira asks, measured from the words alone (Dec 26 2026).

``audio_metrics`` measures a room's timing and the shape of her turns. This
module measures the QUESTIONS: whether one can be answered at all, whether it
grows out of what the guest just said, whether it asks for something that
happened, a reason or how they know. Every measure is a share of her question
turns in the conversation proper (the opening and the closing round are the
show's own questions and are left out), so rooms of any length compare.

Read across forty rooms (docs/reviews/mira_interview_review_2026_12_26.md):
22% of her questions asked for a superlative, 2.7% asked why, 2.6% asked for
something that happened, 3.7% asked how they knew; guests asked what she meant
three times as often in November as in September.

Pure functions, no model calls. ``line_bench`` scores a proposed line with the
same ones, so a change is judged on the measures a real room is judged on.
"""

from __future__ import annotations

import hashlib
import re
import statistics
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
_LINE_RE = re.compile(r"^\[(\d+):(\d+)\]\s*([^:]{1,60}):\s*(.*)$")

STOP = frozenset("""a an the and or but so of to in on at for with about from by as is are was were be
been being it its this that these those you your yours i me my we our us they their them he his she her
do does did what how why when where who which would could should can will just really there here have
has had if then than tell more one some any into out up like know think say said thing things people
get got make made going want lot very much also because not no yes yeah well okay right actually
kind sort mean""".split())

MOST_RE = re.compile(
    r"\bthe (?:\w+ )?(?:most|best|biggest|hardest|worst|greatest|toughest|single|one thing)\b"
    r"|\b(?:surprised|matters|worried|scared|changed|struck) you (?:the )?most\b|\bmatters most\b", re.I)
WHY_RE = re.compile(r"\bwhy\b|\bwhat made you\b|\bhow come\b", re.I)
STORY_RE = re.compile(
    r"\bwhat happened\b|\btell me about (?:the|a|that|one)\b|\b(?:take|walk) me (?:back|through)\b"
    r"|\bthe (?:day|night|morning|moment|first time)\b|\bthat (?:day|night|morning|moment)\b"
    r"|\bone (?:time|day|person|case|customer|patient|moment)\b|\bwho was\b|\bwhat did (?:you|he|she|they) (?:do|say)\b"
    r"|\bwent through your (?:mind|head)\b|\bgoing through your (?:mind|head)\b", re.I)
EVIDENCE_RE = re.compile(
    r"\bhow (?:do|did|can|could|would) (?:you|we|they|anyone|someone) (?:know|tell|check|test|measure|prove)\b"
    r"|\bwhat (?:did|do) you (?:see|measure|find|test)\b|\bwho (?:has |have )?(?:checked|tested|measured|disagrees?|reviewed)\b"
    r"|\bchange your mind\b|\bprove(?:s|d)? (?:you|it|that)\b.{0,20}\bwrong\b|\bwhat (?:is|'s) the evidence\b"
    r"|\bevidence\b|\bcompared (?:to|with) what\b|\bwhat would (?:a|the|your) (?:sceptic|skeptic|critic)s?\b", re.I)
EXPLAIN_RE = re.compile(
    r"\bwhat (?:is|are|'s) (?:a|an|that|this|those|these|the)?\s?\w+(?:\s\w+){0,3}\?$|\bwhat does (?:that|it|\w+) mean\b"
    r"|\bin (?:plain|everyday|simple) (?:words|terms|english)\b|\bfor someone who(?:'s| has| is)?\b"
    r"|\bhow does (?:that|it|this) (?:actually )?work\b", re.I)
CLOSED_RE = re.compile(
    r"^(?:(?:and|but|so|then|now|well|okay)[, ]+)?(?:is|are|was|were|do|does|did|has|have|had|can|could|would|will|should|"
    r"isn'?t|aren'?t|wasn'?t|don'?t|doesn'?t|didn'?t|haven'?t)\b", re.I)
#: Words a question leans on when it asks about an idea of the guest's story
#: rather than the story. A count, never a verdict on one question.
ABSTRACT_RE = re.compile(
    r"\b(?:reveal|reshape|redefine|reframe|embod|signif|underl|tension|calculus|lens|landscape|dynamic|"
    r"paradigm|threshold|trajectory|narrative|resonat|manifest|inform(?:s|ed)? (?:how|your|the)|"
    r"shift(?:s|ed)? (?:how|the|in)|look(?:s)? like (?:when|in|for|once)|necessary)\w*", re.I)
#: The guest telling her the question did not land, or that she has them wrong.
PUSHBACK_RE = re.compile(
    r"\b(?:what do you mean|(?:can|could|would) you (?:please )?(?:repeat|rephrase|say (?:that|it) again|clarify)"
    r"|(?:not|n'?t) (?:sure|understand(?:ing)?) (?:what|if|the question|your question|that question)"
    r"|(?:that'?s|this is|it'?s) not (?:what i|quite|exactly|really|true|right|correct|accurate)"
    r"|i (?:didn'?t|did not|never) (?:say|said)|let me correct|to correct|come again|what was the question"
    r"|i don'?t (?:think|believe) (?:that'?s|it'?s|so)|no,? (?:actually|not really))\b", re.I)

#: Her line that opens the closing round: everything from there is the show's.
CLOSING_RE = re.compile(
    r"(one bet you'?re making|bet you'?re making for the next|cannot prove yet|can'?t prove yet|"
    r"wish more people understood|book you(?:'d| would) recommend|recommend a book|interview next|"
    r"lightning round|quick-?fire round|best (?:piece of )?advice|inspired you (?:the )?most)", re.I)
OPENING_TURNS = 2           # her first question turns are the hello and the way in
MIN_ANSWER_WORDS = 25       # an answer with something in it to pick up


def brief_id(text: str) -> str:
    """Which words a brief is made of, in eight characters: on the run row, in
    every exam and beside every reading, so rooms can be lined up by the brief
    that wrote their questions (Dec 26 2026)."""
    return hashlib.sha1(text.strip().encode("utf-8")).hexdigest()[:8]


def sentences(text: str) -> List[str]:
    return [s.strip() for s in _SENTENCE_RE.split(str(text or "").strip()) if s.strip()]


def stems(text: str) -> set:
    out = set()
    for w in re.findall(r"[a-z0-9][a-z0-9'\-]{2,}", str(text or "").lower().replace("’", "'")):
        if w not in STOP:
            out.add(re.sub(r"(?:ing|ed|es|s|'s)$", "", w))
    return out


def split_turn(text: str) -> Tuple[str, str]:
    """(what she said before her first question, the question or questions)."""
    lead: List[str] = []
    ask: List[str] = []
    for s in sentences(text):
        if ask or s.rstrip("\"')").endswith("?"):
            ask.append(s)
        else:
            lead.append(s)
    return " ".join(lead), " ".join(ask)


def profile(line: str, answer: str = "", earlier: Iterable[str] = ()) -> Optional[Dict[str, Any]]:
    """One question turn of hers, measured; ``None`` when it asks nothing."""
    lead, ask = split_turn(line)
    if not ask:
        # "Tell me about the night of the fire." asks as plainly as a question.
        last = (sentences(line) or [""])[-1]
        if not re.match(r"(?i)(?:tell|take|walk|describe|explain|give|show|talk) (?:me|us)\b", last):
            return None
        ask = last
        lead = " ".join(sentences(line)[:-1])
    asks = [s for s in sentences(ask) if "?" in s] or [ask]
    q = asks[-1]
    said = stems(answer)
    return {
        "lead_words": len(lead.split()),
        "has_lead": bool(lead.strip()) and len(lead.split()) >= 2,
        "ask_words": len(ask.split()),
        "questions": len(asks),
        "closed": bool(CLOSED_RE.match(q.strip())),
        "most": bool(MOST_RE.search(ask)),
        "why": bool(WHY_RE.search(ask)),
        "story": bool(STORY_RE.search(ask)),
        "evidence": bool(EVIDENCE_RE.search(ask)),
        "explain": bool(EXPLAIN_RE.search(ask)),
        "abstract": bool(ABSTRACT_RE.search(ask)),
        "picks_up": bool(said and (stems(ask) & said)),
    }


SHARES = ("has_lead", "closed", "most", "why", "story", "evidence", "explain", "abstract", "picks_up")


def summarise(profiles: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """The shares over a set of question turns ({} for none)."""
    rows = [p for p in profiles if p]
    if not rows:
        return {}
    n = len(rows)
    out: Dict[str, Any] = {"question_turns": n}
    for key in SHARES:
        out[f"{key}_share"] = round(sum(1 for r in rows if r[key]) / n, 3)
    out["stacked_share"] = round(sum(1 for r in rows if r["questions"] > 1) / n, 3)
    out["ask_words_median"] = statistics.median(r["ask_words"] for r in rows)
    out["long_ask_share"] = round(sum(1 for r in rows if r["ask_words"] > 22) / n, 3)
    # A question that asks for something the guest can only answer from what
    # they lived or know: what happened, why, how they know, what it is.
    out["concrete_share"] = round(
        sum(1 for r in rows if r["story"] or r["why"] or r["evidence"] or r["explain"]) / n, 3)
    return out


def turns(transcript: str) -> List[Dict[str, Any]]:
    """``[MM:SS] Name: words`` lines, consecutive lines of one speaker joined."""
    out: List[Dict[str, Any]] = []
    for raw in str(transcript or "").splitlines():
        m = _LINE_RE.match(raw.strip())
        if not m:
            continue
        at, who, text = int(m.group(1)) * 60 + int(m.group(2)), m.group(3).strip(), m.group(4).strip()
        if not text:
            continue
        if out and out[-1]["who"].lower() == who.lower():
            out[-1]["text"] += " " + text
            out[-1]["end"] = at
        else:
            out.append({"at": at, "end": at, "who": who, "text": text})
    return out


def is_host(turn: Dict[str, Any], host_label: str = "Mira") -> bool:
    return turn["who"].lower().startswith(host_label.lower())


def exchanges(transcript: str, host_label: str = "Mira") -> List[Dict[str, Any]]:
    """Each of her question turns in the conversation proper, with the answer
    it follows and the answer it got: ``{i, at, until, line, answer,
    next_answer}``. ``until``: when her next question, or the tape's last
    line, begins."""
    ts = turns(transcript)
    out: List[Dict[str, Any]] = []
    asked = 0
    for i, t in enumerate(ts):
        if not is_host(t, host_label):
            continue
        if asked > OPENING_TURNS and CLOSING_RE.search(t["text"]):
            break
        if profile(t["text"]) is None:
            continue
        asked += 1
        if asked <= OPENING_TURNS:
            continue
        answer: List[str] = []
        j = i - 1
        while j >= 0 and not is_host(ts[j], host_label):
            answer.insert(0, ts[j]["text"])
            j -= 1
        got: List[str] = []
        k = i + 1
        while k < len(ts) and not (is_host(ts[k], host_label) and profile(ts[k]["text"]) is not None):
            if not is_host(ts[k], host_label):
                got.append(ts[k]["text"])
            k += 1
        out.append({"i": i, "at": t["at"], "until": ts[k]["at"] if k < len(ts) else ts[-1]["end"],
                    "line": t["text"], "answer": " ".join(answer),
                    "next_answer": " ".join(got)})
    return out


def measure(transcript: str, host_label: str = "Mira") -> Dict[str, Any]:
    """A whole room's question craft, or ``{}`` when it holds no conversation."""
    ex = exchanges(transcript, host_label)
    rows = [profile(e["line"], e["answer"]) for e in ex]
    out = summarise(rows)
    if not out:
        return {}
    # The guest's first words after her question: did it land?
    out["pushback_share"] = round(
        sum(1 for e in ex if PUSHBACK_RE.search(" ".join(e["next_answer"].split()[:30]))) / len(ex), 3)
    answers = [len(e["next_answer"].split()) for e in ex if e["next_answer"]]
    out["answer_words_median"] = statistics.median(answers) if answers else None
    return out
