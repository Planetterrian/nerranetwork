"""Fact-card labels that say what the number measures (Dec 1 2026).

``engine.fact_cards`` reads its label from the words after the spoken
figure, and most of the time nothing there reads: Tesla Ep682 showed
"80%", "$161.58", "4 years" and "$13.73" with no label at all, and
"25 years" over "Celsius and carries a warranty". A number with no subject
tells a viewer nothing, which may be why the Sep 30 fact-card readout found
no effect.

Here one Grok text call per episode names each card's figure in two to six
words taken from the spoken sentence around it. The label is checked, not
trusted:

* every content word must appear in that sentence (prefix match, so
  "deliveries" covers "delivered"), so nothing is invented;
* it must fit ``engine.titles.FACT_CARD_LABEL_MAX`` whole, never clipped;
* it never repeats the figure and never ends on a dangling word.

A label that fails keeps the transcript label. With ``drop_unlabelled`` a
card left with no label at all is dropped: a card names what it counts or it
does not show. ``youtube.fact_card_labels``: ``transcript`` (default, the
module is not called) or ``model``. Render-only; the audio is untouched.
"""

from __future__ import annotations

import json
import logging
import re
from typing import List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

MODES = ("transcript", "model")
_SENTENCE_END = (".", "?", "!")
_STOP = frozenset(
    "a an the of to in on for and or by with from at as its it is are was were "
    "be this that than per into over".split())
_DANGLING = frozenset(
    "a an the of to in on for and or by with from at as than per into over "
    "its their his her our".split())
# Rehearsal (Dec 1): a label held to the sentence's own words came back as a
# clause fragment on about a third of cards ("took in damage", "TSLA closed
# up", "pays SpaceX dollars a month"). A label is a noun phrase: it may add
# ONE generic measuring noun the sentence implies, never ends on a verb, and
# never repeats the unit the card already prints.
MEASURE_NOUNS = frozenset(
    "price cost cap total share odds gain loss rate value revenue capacity "
    "output size power distance range spend damage premium bill fee change "
    "count growth stake valuation order orders deliveries sales".split())
_UNIT_WORDS = frozenset(
    "dollar dollars percent kilowatt kilowatts kwh megawatt megawatts "
    "gigawatt gigawatts hour hours kilometer kilometers kilometre kilometres "
    "mile miles million billion trillion thousand".split())
# Time words are left to the figure check: "units a year" names a rate, while
# "warranty years" under "25 years" repeats the card.
_TIME_UNITS = frozenset("year years month months week weeks day days".split())
_VERB_END = frozenset(
    "up down more less rose fell grew dropped jumped closed sits took pays "
    "need needs supply supplies allows says said is are was were has have "
    "had will can could spent spends booked took takes longer shorter wide "
    "long tall high".split())

Card = Tuple[float, str, str]


def mode(config) -> str:
    raw = str(getattr(getattr(config, "youtube", None), "fact_card_labels", "transcript")
              or "transcript").strip().lower()
    return raw if raw in MODES else "transcript"


def sentence_at(words: Sequence[dict], t: float) -> str:
    """The transcript sentence that is being spoken at *t* seconds."""
    if not words:
        return ""
    k = 0
    for i, w in enumerate(words):
        if float(w.get("start", 0.0)) <= t + 0.05:
            k = i
        else:
            break
    lo = k
    while lo > 0 and not str(words[lo - 1].get("word", "")).strip().endswith(_SENTENCE_END):
        lo -= 1
    hi = k
    while hi < len(words) - 1 and not str(words[hi].get("word", "")).strip().endswith(_SENTENCE_END):
        hi += 1
    return " ".join(str(w.get("word", "")).strip() for w in words[lo:hi + 1]).strip()


def _content(text: str) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower().replace("’", "'"))
            if w not in _STOP]


def label_ok(label: str, sentence: str, figure: str) -> bool:
    from engine.titles import FACT_CARD_LABEL_MAX, fits

    lab = " ".join((label or "").split()).strip(" .,;:")
    if not lab or not fits(lab, FACT_CARD_LABEL_MAX):
        return False
    words = lab.split()
    if not 2 <= len(words) <= 6:
        return False
    last = words[-1].lower()
    if last in _DANGLING or words[0].lower() in _DANGLING:
        return False
    if any(w.lower() in _VERB_END or w.lower().endswith("ing") for w in words):
        return False   # a clause, not a noun phrase
    if any(w.lower() in _UNIT_WORDS for w in words):
        return False   # the unit is already on the card
    # A word of the figure's own unit ("25 years" over "warranty years").
    fig = {f[:5] for f in re.findall(r"[a-z]+", (figure or "").lower()) if len(f) > 2}
    fig |= {u[:5] for u in _TIME_UNITS if u[:5] in fig}
    if any(w.lower()[:5] in fig for w in words):
        return False
    if re.search(r"\d", lab):
        return False   # the figure is already on the card
    said = _content(sentence)
    added = 0
    for w in _content(lab):
        stem = w[:5]
        if any(s == w or (len(w) > 4 and s.startswith(stem)) for s in said):
            continue
        if w in MEASURE_NOUNS and added == 0:
            added += 1
            continue
        return False
    return True


def _parse(text: str) -> Optional[list]:
    m = re.search(r"\[.*\]", text or "", re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, list) else None


def label_cards(
    cards: Optional[Sequence[Card]],
    words: Sequence[dict],
    *,
    show_name: str = "",
    model: str = "grok-4.3",
    tracker: Optional[dict] = None,
    drop_unlabelled: bool = True,
) -> Tuple[Optional[List[Card]], dict]:
    """``(cards, stats)``. Never raises; a failed or unreadable call returns
    the cards as they came. Only an answered call drops an unlabelled card
    (with *drop_unlabelled*)."""
    stats = {"asked": 0, "model_labels": 0, "kept_transcript": 0, "dropped": 0}
    if not cards:
        return (list(cards) if cards is not None else None), stats
    cards = [(float(s), str(f), str(lab or "")) for s, f, lab in cards]
    sentences = [sentence_at(words, s) for s, _f, _l in cards]
    labels: List[str] = ["" for _ in cards]
    answered = False
    try:
        stats["asked"] = len(cards)
        lines = "\n".join(
            f'{i + 1}. figure "{f}" in: "{sent}"'
            for i, ((_s, f, _l), sent) in enumerate(zip(cards, sentences)))
        prompt = (
            f"You label on-screen number cards for the video of "
            f"\"{show_name or 'a news podcast'}\". For each figure, write a "
            f"2-6 word NOUN PHRASE naming what the figure measures, the way a "
            f"chart axis is titled: the thing measured, with its subject when "
            f"the sentence names one. Never a clause or a verb phrase, and "
            f"never end on a verb, preposition or article. Use the words of "
            f"that figure's sentence; you may add at most one plain measuring "
            f"noun the sentence implies (price, cost, cap, total, share, odds, "
            f"gain, damage). Do not repeat the number or its unit (no "
            f"dollars, percent, years, kilowatts). No punctuation. If no "
            f"clean noun phrase says what the figure measures, return an "
            f"empty string for it.\n\n{lines}\n\n"
            f"Return ONLY a JSON array of {len(cards)} strings, in order.")
        from engine.generator import _call_grok
        text, meta = _call_grok(prompt, model=model, temperature=0.2,
                                max_tokens=40 * len(cards) + 120)
        from engine.tracking import record_llm_usage_from_meta
        record_llm_usage_from_meta(tracker, "fact_card_labels", meta)
        data = _parse(text)
        if data is None:
            raise ValueError("no JSON array in the label response")
        answered = True
        for i, item in enumerate(data[:len(cards)]):
            if isinstance(item, str):
                labels[i] = " ".join(item.split()).strip(" .,;:")
    except Exception as exc:  # noqa: BLE001 — labels are best-effort
        logger.warning("fact card labels: model call failed (%s); transcript labels", exc)
    out: List[Card] = []
    for (s, f, old), sent, new in zip(cards, sentences, labels):
        if new and label_ok(new, sent, f):
            out.append((s, f, new))
            stats["model_labels"] += 1
        elif old and (not answered or label_ok(old, sent, f)):
            # After an answered call the transcript label must pass the same
            # check ("On a Falcon Heavy" under "2028 launch" does not).
            out.append((s, f, old))
            stats["kept_transcript"] += 1
        elif drop_unlabelled and answered:
            stats["dropped"] += 1
        else:
            out.append((s, f, old))
    return out, stats
