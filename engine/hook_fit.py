"""An opening line that cannot stand is written again by itself (Dec 28 2026).

The ``**HOOK:**`` line is the episode's first spoken sentence, and one over
``engine.titles.SPOKEN_HOOK_MAX_CHARS`` is never clipped. It used to send the
WHOLE digest back for that one line, and the flagship depth review
(``docs/reviews/flagship_depth_review_2026_12_28.md``) showed the price: a hook
13 characters too long, on the day's six-outlet story told first, came back as
another digest that led on a five-day-old flight and gave the story one line in
Also Today. A digest sent back for another reason could return with a line
over the ceiling, unchecked: SpaceX Ep185 and Ep199 and Tesla Ep697 and Ep698
aired one.

:func:`shorter_hook` makes ONE small call that says the same news in fewer
words, and :func:`with_hook` puts the answer on the hook's own line. An answer
is used only when code finds nothing in it that the old line and its story do
not say (:func:`misfit`); with no such answer the caller sends the digest back
as before.

A line that opens on a story the show has told on earlier days had the same
price, paid more often: SpaceX Daily drew its whole digest again for it on 15
of the 31 days to Dec 28, and the median of the 12 second drafts that shipped
was 15% shorter than the first. :func:`other_opening` writes the line on another
of the digest's stories and puts that story first; every other story stays.
Such a line is new, so the lead's checker reads it beside its story too
(:func:`untrue`): on the bench BYD's 4.6 million vehicles had become as many
pure-electric ones, which no pattern sees.

And every day's line is read that way beside the finished story it opens on
(:func:`true_opening`): 12 of the 60 lines published up to Dec 28 said more than
their story did, a permit to test told as one to run a service, one man's claim
told as done. Such a line is said again as the story has it.
⚠️ AUDIO: the line is read aloud first, word for word.
"""

from __future__ import annotations

import datetime as _dt
import logging
import re
from collections import Counter
from functools import partial
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from engine.lead_writer import (
    _FIRSTS_RE, _MONTHS, _TENS, _UNITS, SMALL_COUNT, Figure, LeadDraft, LeadFact, LeadItem,
    LeadSentence, LeadSource, _content, _lines, _read_object, _words, ask_writer, check_prompt, figures,
    find_lead_item, known_figures, misread, numbered_items, unsupported_figures, unsupported_names)
from engine.titles import SPOKEN_HOOK_MAX_CHARS

logger = logging.getLogger(__name__)

_RULE_PATH = (Path(__file__).resolve().parent.parent
              / "shows" / "prompts" / "_shared" / "hook_shape.txt")
#: Seconds the rest of the episode must still have for the call to be made.
MIN_BUDGET_S = 600.0
#: The length asked for. The ceiling is engine.titles'; asked for "at most 120"
#: the first bench got lines of 70, with the news cut out of them.
HOOK_AIM_CHARS = (90, 140)
#: Characters of the lead story the call reads.
STORY_CHARS = 2400
MIN_HOOK_WORDS = 6
#: Share of the line's content words the old line must have, or it tells
#: something else of the story; and how many show that it tells a clause.
SAME_NEWS_SHARE = 0.5
SAME_CLAUSE_WORDS = 2
#: Words of news a line may not say twice: one of 3,500 published ones did.
SAID_TWICE = 3
#: Share of the news words of the line that has most a line needs to be the one
#: to use.
NEWS_SHARE = 2 / 3
#: Share of an opening line's words the story it opens on has.
OPENS_ON_SHARE = 0.25
#: Stories another opening is chosen from, and the characters it reads of each.
CHOICES = 8
CHOICE_CHARS = 420

#: The words that limit the figure after them, by what they say about it.
_LIMITS = {
    "over": "more", "above": "more", "more than": "more", "at least": "more",
    "nearly": "almost", "almost": "almost", "close to": "almost", "just under": "almost",
    "under": "less", "below": "less", "less than": "less", "fewer than": "less",
    "up to": "most", "at most": "most", "as many as": "most", "as much as": "most",
    "about": "about", "around": "about", "roughly": "about", "approximately": "about",
    "some": "about", "an estimated": "about", "estimated": "about",
}
_LIMIT_BEFORE_RE = re.compile(
    r"\b(" + "|".join(sorted(_LIMITS, key=len, reverse=True)) + r")\s+(?:US|C)?[$€£]?\s*$",
    re.IGNORECASE)
#: What keeps a plan a plan and a claim a claim (lower case: May is a month).
_OPEN_RE = re.compile(
    r"\b(?:could|may|might|would|should|plans?|planned|planning|propos\w+|aims?|aiming|seeks?|seeking|"
    r"hopes?|expects?|expected|targets?|targeting|reportedly|alleged(?:ly)?|likely|possibl[ey]|"
    r"potential(?:ly)?|consider(?:s|ing)|weigh(?:s|ing)|prepar(?:es|ing)|estimates?|forecasts?|wants?|"
    r"intends?|if|says?|said|claims?|claimed|according|(?:moves?|moving) to)\b")
#: Still to come, and stated as settled: more than a plan, less than done.
_AHEAD_RE = re.compile(r"\b(?:will|(?:set|due|ready|scheduled) to)\b")
_NOT_RE = re.compile(
    r"\b(?:not|no|never|nor|cannot|fail(?:s|ed)?|den(?:y|ies|ied)|refus(?:es|ed)|"
    r"reject(?:s|ed)?|block(?:s|ed)?|halt(?:s|ed)?|delay(?:s|ed)?)\b|n['’]t\b", re.IGNORECASE)
#: An outcome: news only when the hook or its story reports it.
_DONE_RE = re.compile(
    r"\b(?:(approv|grant|launch|land|clear|sign|complet|acquir|recall|crash|kill|settl|bann|clos|"
    r"deliver|recover|destroy|explod)(?:es|s|ed)|(won|bought|sold|caught|sued|fined|died|hit))\b",
    re.IGNORECASE)
#: The same outcome in other words: "won European approval" is "approved".
_APPROVAL_RE = re.compile(
    r"\b(?:won|gained|got|received|secured|obtained)\s+(?:[\w'’.-]+\s+){0,4}?"
    r"(?:approval|clearance|permission|go-ahead)\b", re.IGNORECASE)
#: What a figure counts, when a listener is lost without it.
_COUNTS_RE = {
    "money": re.compile(r"\s*(?:-\s*)?(?:US\s+|U\.S\.\s+|Canadian\s+)?(?:dollars?|euros?|pounds?|yuan|yen)\b",
                        re.IGNORECASE),
    "percent": re.compile(r"\s*(?:-\s*)?(?:%|per\s?cent\b|percentage\b)", re.IGNORECASE),
}
#: A plain number in words: no ordinal, no dozen, no half.
_CARDINAL_RE = re.compile(
    r"(?:(?:" + "|".join([*_UNITS, *_TENS, "hundred", "thousand", "million", "billion", "trillion", "point", "and"])
    + r")(?:[\s-]+|$))+", re.IGNORECASE)
#: "79 percent fewer events than manual driving" without its last three words.
_COMPARED_RE = re.compile(
    r"\b(more|fewer|less|lower|higher|larger|bigger|smaller|greater|faster|slower|cheaper|longer|"
    r"shorter|heavier|lighter|better|worse)\b(.*?\bthan\b)?", re.IGNORECASE)
#: Nothing was said before the first line, so nothing in it can point back.
_POINTS_BACK_RE = re.compile(r"\b(?:those|these|such)\s+(?!who\b|that\b|which\b|as\b)[a-z][\w’'-]+", re.IGNORECASE)
#: A month by its name. "May" and "March" also begin a sentence: with a number.
_MONTH_RE = re.compile(
    r"\b(?:(" + "|".join(m for m in _MONTHS if m not in ("March", "May")) + r")\b|(March|May)\s+\d)")
#: A spoken sentence has small words in it; a headline does without.
_SPOKEN_RE = re.compile(r"\b(?:an?|the|its?|their|his|her|this|that)\b", re.IGNORECASE)
_CLAUSE_RE = re.compile(
    r"[,;:—–]|\b(?:while|as|which|that|and|but|so|yet|because|after|before|when)\b", re.IGNORECASE)


def _claims(text: str) -> Set[str]:
    """The firsts and the outcomes *text* states."""
    text = _APPROVAL_RE.sub("approved", text)
    return ({w.lower() for w in _FIRSTS_RE.findall(text)}
            | {(a or b).lower() for a, b in _DONE_RE.findall(text)})


def _limit(text: str, start: int) -> str:
    m = _LIMIT_BEFORE_RE.search(text[:start])
    return _LIMITS[m.group(1).lower()] if m else ""


def _limits_of(text: str, value: float) -> List[str]:
    return [_limit(text, f.start) for f in figures(text) if abs(f.value - value) < 1e-9]


def _counted_in(text: str, f: Figure) -> str:
    """"money" or "percent" when that is what *f* counts in *text*."""
    if f.raw[:1] in "$€£":
        return "money"
    after = text[f.start + len(f.raw):]
    return next((what for what, pattern in _COUNTS_RE.items() if pattern.match(after)), "")


def _compares(text: str) -> Set[str]:
    """The comparisons *text* finishes with a "than"."""
    return {word.lower() for word, than in _COMPARED_RE.findall(text) if than}


def misfit(line: str, hook: str, story: str, *, news: str = "", judged: bool = False) -> str:
    """Why *line* cannot stand for *hook*; "" when it can. *story* is the lead
    item, the only other text it may draw on. Half of its words are the hook's,
    or those of *news* when that is given. A line that is *judged* beside the
    story as well may say it in other words: "driverless", for "with no one in
    the driver's seat"."""
    if len(line) > SPOKEN_HOOK_MAX_CHARS:
        return f"{len(line)} characters"
    if len(line.split()) < MIN_HOOK_WORDS or re.search(r"[*#\[\]]|https?:", line):
        return "not a sentence"
    if len(_lines(line)) != 1 or line.rstrip("”\"'’").endswith("?"):
        return "not one statement"
    said = f"{hook}\n{story}"
    wrong = (unsupported_figures(line, known_figures(said)) + unsupported_names(line, said)
             + ([] if judged else sorted(_claims(line) - _claims(said))))
    if wrong:
        return "says what the story does not: " + ", ".join(wrong)
    dated = [m for pair in _MONTH_RE.findall(line) for m in pair if m and not re.search(rf"\b{m[:3]}", hook)]
    if dated:
        return f"names a date from further down the story: {dated[0]}"
    for f in figures(line):
        now, was = _limit(line, f.start), _limits_of(hook, f.value)
        if (now not in was) if was else (now and now not in _limits_of(story, f.value)):
            return f"changes the word that limits {f.raw}"
        counts = {_counted_in(hook, g) for g in figures(hook) if abs(g.value - f.value) < 1e-9}
        if counts and _counted_in(line, f) not in counts:
            return f"does not say what {f.raw} counts"
        if f.spelled and f.value > SMALL_COUNT and any(
                not g.spelled and abs(g.value - f.value) < 1e-9 for g in figures(said)):
            return f"spells out {f.raw}"
    half = {w.lower() for w, than in _COMPARED_RE.findall(line) if not than} & _compares(hook)
    if half:
        return f"does not say what is {sorted(half)[0]} than what"
    back = _POINTS_BACK_RE.search(line)
    if back and back.group(0).lower() not in hook.lower():
        return f"points back with “{back.group(0)}”"
    twice = [w for w, n in Counter(k for w in _words(line) for k in _content(w)).items() if n > 1]
    if len(twice) >= SAID_TWICE:
        return "says the same thing twice: " + ", ".join(twice)
    words = _content(line)
    if len(words & _content(news or hook)) < SAME_NEWS_SHARE * len(words):
        return "tells something else"
    for clause in () if judged else _CLAUSE_RE.split(hook):
        if len(words & _content(clause)) < SAME_CLAUSE_WORDS:
            continue
        if _OPEN_RE.search(clause) and not _OPEN_RE.search(line):
            return "makes certain what the hook did not"
        if _AHEAD_RE.search(clause) and not (_AHEAD_RE.search(line) or _OPEN_RE.search(line)):
            return "makes done what is still ahead"
        if _NOT_RE.search(clause) and not _NOT_RE.search(line):
            return "makes done what the hook did not"
    return ""


def _in_digits(line: str, said: str) -> str:
    """*line* with each number that *said* gives in digits written in digits
    too: a call that spells out "two hundred twenty million" has the news right."""
    given = [g for g in figures(said) if not g.spelled]
    for f in sorted(figures(line), key=lambda f: f.start, reverse=True):
        raw = re.sub(r"(?:[\s-]+(?:and|a))+$", "", f.raw, flags=re.IGNORECASE)
        same = [g for g in given if abs(g.value - f.value) < 1e-9]
        if f.spelled and f.value > SMALL_COUNT and same and _CARDINAL_RE.fullmatch(raw):
            line = line[:f.start] + _digits(f.value, same) + line[f.start + len(raw):]
    return line


def _digits(value: float, same: Sequence[Figure]) -> str:
    """*value* as a line writes it: "16.8 billion", "31,000", and a year as one
    of the *same* figures has it."""
    for scale, word in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        times = f"{value / scale:g}"
        if value >= scale and abs(float(times) * scale - value) < 1:
            return f"{times} {word}"
    written = [re.sub(r"[^\d.,]", "", g.raw) for g in same if g.written == g.value]
    return written[0] if written else f"{value:,.0f}" if value == int(value) else f"{value:,g}"


def _clean(raw: str, said: str) -> str:
    """One line of the call's answer without its number, its label and its
    quotes, its figures as *said* writes them."""
    line = re.sub(r"^\s*(?:[-*•]\s+|\d+[.)]\s*)?(?:\*{0,2}HOOK:?\*{0,2}\s*)?", "", raw, flags=re.IGNORECASE)
    line = _in_digits(" ".join(line.strip().strip("*").split()).strip("\"“”"), said)
    return f"{line}." if line and line[-1] not in ".!?" else line


def read_answer(text: str, hook: str, story: str) -> List[Tuple[str, str]]:
    """The lines the call wrote, each with what is wrong with it ("" = usable)."""
    lines = (_clean(raw, f"{hook}\n{story}") for raw in (text or "").splitlines())
    return [(line, misfit(line, hook, story)) for line in lines if line]


def lead_story_text(digest: str) -> str:
    """The item the hook opens on: item 1 of the digest."""
    item = find_lead_item(digest)
    return f"{item.headline}. {item.body}"[:STORY_CHARS] if item else ""


#: How the line is said, in each of the three prompts.
_SAID = (
    "Say it in plain words, the way you would tell it to somebody across a table: a whole sentence "
    "with every article and small word in place, never the way a headline is written. Whatever means "
    "nothing to someone who has not heard the story yet, a term, a name or a condition, is said in "
    "other words or left out. "
)


def build_prompt(hook: str, story: str) -> str:
    low, high = HOOK_AIM_CHARS
    return (
        f"The line below opens today's episode. It is read aloud first, and at {len(hook)} characters "
        f"it is too long to say in one breath. Say the same thing in {low} to {high} characters. The "
        "line decides what the sentence is about; the story under it is only there to check a fact "
        "against.\n\n"
        "Keep the line's subject, its own words where they are plain, the one figure that matters "
        "most with every word that limits it, and what the news changes. Cut the rest: a second "
        "fact, a description, a closing clause. " + _SAID + "A plan stays a plan and a claim stays a "
        "claim.\n\n"
        "The rules for the line:\n" + _RULE_PATH.read_text(encoding="utf-8").strip()
        + f"\n\nThe line:\n{hook}\n\nThe story:\n{story}\n\n"
        "Answer with three versions, one on each line and nothing else, first the one you would say on "
        "air."
    )


def _ask(prompt: str, *, tracker: Optional[dict], budget_left_s: Optional[float], call: Any) -> str:
    """The lead writer's answer, or "" when there is no time for it or it
    fails: the line then stays, or the digest is sent back, as before. The
    digest's own model wrote lines like headlines ("limit for FSD parking")."""
    if budget_left_s is not None and budget_left_s < MIN_BUDGET_S:
        logger.info("Opening line stays: %.0fs of pipeline budget left", budget_left_s)
        return ""
    try:
        text, meta = (call or ask_writer)(prompt)
        from engine.tracking import record_llm_usage_from_meta
        record_llm_usage_from_meta(tracker, "hook_fit", meta)
    except Exception as exc:  # noqa: BLE001 - see above
        logger.warning("Opening line not written again (%s)", exc)
        return ""
    return text or ""


def _best(lines: Sequence[str], *news: str) -> str:
    """The line to use of those that pass, "" of none. The call puts the one it
    would say on air first: that one, unless it reads like a headline beside
    others that do not, or misses the *news*, each text in turn: more than a
    third of its words that another line has."""
    lines = [line for line in lines if _SPOKEN_RE.search(line)] or list(lines)
    for text in news:
        has = [len(_content(line) & _content(text)) for line in lines]
        lines = [line for line, n in zip(lines, has) if n >= NEWS_SHARE * max(has)]
    return lines[0] if lines else ""


def shorter_hook(digest: str, hook: str, *, tracker: Optional[dict] = None,
                 budget_left_s: Optional[float] = None, call: Any = None) -> Optional[str]:
    """The same news in a line that fits, or ``None``."""
    story = lead_story_text(digest)
    if not hook or not story:
        return None
    answers = read_answer(_ask(build_prompt(hook, story), tracker=tracker, budget_left_s=budget_left_s,
                               call=call), hook, story)
    for line, wrong in answers:
        if wrong:
            logger.info("Shorter hook refused (%s): %s", wrong, line)
    headline = find_lead_item(digest).headline
    return _best([line for line, wrong in answers if not wrong], headline, f"{headline} {hook}") or None


def other_stories(digest: str, told: Callable[[str], bool], lead: int = 0) -> List[LeadItem]:
    """The stories an episode can open on: those of its first section that
    *told* does not know from earlier days, or number *lead* of the section
    alone, when that is the story most outlets carry today."""
    items = list(numbered_items(digest))
    first = [i for i in items if i.section == items[0].section]
    return [i for i in (first[lead - 1:lead] if lead else first)
            if i.body and not told(i.headline)][:CHOICES]


def build_other_prompt(hook: str, items: List[LeadItem], times: int) -> str:
    low, high = HOOK_AIM_CHARS
    stories = "\n".join(f"[{n}] {i.headline}. {i.body[:CHOICE_CHARS]}" for n, i in enumerate(items, 1))
    if len(items) == 1:
        which, answer = "the story below.", "four versions of it"
    else:
        which = ("another of today's stories, below. Choose the one its listeners would mind most not "
                 "having heard. Something that happened, was built, measured or decided goes before "
                 "something said about it, and neither a share price nor an analyst's view opens an "
                 "episode while there is anything else.")
        answer = "two versions for the story you chose, then two for the next best"
    return (
        "The first line of an episode is read aloud before anything else. The one written for today "
        f"opens on a story this show has already told on {times} recent days:\n{hook}\n\n"
        f"The episode opens on {which}\n\n"
        f"Write the line that opens on it, in {low} to {high} characters, from what that story says "
        "and nothing else. " + _SAID + "Every name and figure is the story's, a figure in digits and "
        "counting what it counts there. A plan stays a plan and a claim stays a claim, with the name "
        "of who makes it.\n\n"
        "The rules for the line:\n" + _RULE_PATH.read_text(encoding="utf-8").strip()
        + f"\n\nThe story, by its number:\n{stories}\n\n"
        f"Answer with four lines and nothing else: {answer}. Begin each line with the number of its "
        "story in square brackets."
    )


#: What is untrue of some lines, each read beside its story (:func:`untrue`).
Judge = Callable[[Sequence[Tuple[str, LeadItem]]], Optional[Dict[str, str]]]


def untrue(choices: Sequence[Tuple[str, LeadItem]], *, show_name: str, episode_date: _dt.date,
           check: Callable[[str], str]) -> Optional[Dict[str, str]]:
    """The lines that say something else than their story, each with what the
    story says, as the lead's checker reads them (engine/lead_writer.py);
    ``None`` when it gives no answer that can be read."""
    stories: Dict[str, LeadFact] = {}
    for _, item in choices:
        stories.setdefault(item.headline, LeadFact(n=0, kind="event", quote="", source=LeadSource(
            number=len(stories) + 1, outlet=show_name, title=item.headline, url="", text=item.body,
            published=episode_date)))
    draft = LeadDraft(sentences=[LeadSentence(line, [stories[item.headline]]) for line, item in choices])
    if not draft.sentences:
        return {}
    try:
        answer = check(check_prompt(draft, show_name=show_name, episode_date=episode_date))
    except Exception as exc:  # noqa: BLE001 - the checks in code are on hand
        logger.warning("Opening line not read by the checker (%s)", exc)
        return None
    return misread(answer, draft) if _read_object(answer) else None


def read_choices(text: str, items: List[LeadItem], told: Callable[[str], bool],
                 judge: Optional[Judge] = None, show_name: str = "") -> List[Tuple[str, LeadItem, str]]:
    """The lines the call wrote, each with its story and what is wrong with it
    ("" = usable). A line on the only story there is needs no number. What
    *judge* does not read has to keep the story's own words. The company
    *show_name* carries may be named where the story does not: the one on
    Europe's parking rules said FSD, and never Tesla."""
    found: List[Tuple[str, LeadItem, Callable[..., str]]] = []
    for raw in (text or "").splitlines():
        m = re.match(r"\W*(?:\d+[.)]\s*)?\[(\d+)\]\s*(.+)", raw)
        said, number = (m.group(2), int(m.group(1))) if m else (raw, 0)
        item = items[0] if len(items) == 1 else items[number - 1] if 0 < number <= len(items) else None
        if not said.strip() or item is None:
            continue
        story = f"{item.headline}. {item.body}"[:STORY_CHARS]
        line = _clean(said, story)
        begins = f"{item.headline}. {' '.join(_lines(item.body)[:2])}"
        found.append((line, item, partial(misfit, line, begins, f"{story}\n{show_name}", news=story)))

    def _read(judged: bool) -> List[Tuple[str, LeadItem, str]]:
        return [(line, item, wrong(judged=judged) or ("tells a story the show has told" if told(line) else ""))
                for line, item, wrong in found]

    out = _read(judged=True)
    false = judge([(line, item) for line, item, wrong in out if not wrong]) if judge else None
    if false is None:
        return _read(judged=False)
    return [(line, item, wrong or false.get(line, "")) for line, item, wrong in out]


def other_opening(digest: str, hook: str, *, told: Callable[[str], bool], times: int, lead: int = 0,
                  judge: Optional[Judge] = None, show_name: str = "", tracker: Optional[dict] = None,
                  budget_left_s: Optional[float] = None, call: Any = None) -> Optional[Tuple[str, str]]:
    """``(digest, line)`` with the digest opening on another of its stories,
    which comes first, or ``None``. *told* says whether a line is about a story
    the show told on earlier days, *times* on how many it told this one, *lead*
    where the digest tells the day's most-carried story (0: nowhere), and
    *judge* which lines say something else than their story."""
    from engine.hook_item import promote_item

    items = other_stories(digest, told, lead)
    if not hook or not items:
        return None
    for line, item, wrong in read_choices(
            _ask(build_other_prompt(hook, items, times), tracker=tracker, budget_left_s=budget_left_s,
                 call=call), items, told, judge, show_name):
        if wrong:
            logger.info("Other opening refused (%s): %s", wrong, line)
            continue
        new = with_hook(promote_item(digest, item.headline), hook, line)
        if new:
            return new, line
    return None


def story_of(digest: str, hook: str) -> Optional[LeadItem]:
    """The item *hook* opens on: the one that has most of its words, or ``None``
    when none has OPENS_ON_SHARE of them."""
    words = _content(hook)

    def _shared(item: LeadItem) -> int:
        return len(words & _content(f"{item.headline}. {item.body}"))

    item = max(numbered_items(digest), default=None, key=_shared)
    return item if item and words and _shared(item) >= OPENS_ON_SHARE * len(words) else None


def build_true_prompt(hook: str, item: LeadItem, wrong: str) -> str:
    low, high = HOOK_AIM_CHARS
    return (
        "Today's episode opens on the story below. Its first line is read aloud before anything else, "
        "to people who know nothing of the story yet. Someone read that line beside the finished "
        f"story and found that it says something else.\n\nThe line:\n{hook}\n\n"
        f"What is wrong with it:\n{wrong}\n\nThe story:\n{item.headline}. {item.body[:STORY_CHARS]}\n\n"
        f"Write the line again, in {low} to {high} characters. It tells what is new today, as the "
        "story's first sentences have it, never an earlier step from further down. And it says no more "
        "than the story does: what is planned is told as planned, a test as a test, a part not as the "
        "whole, and what someone claims with who claims it, by name when everyone knows the name and by "
        "what they are when not. What was right in the line stays where it explains itself. " + _SAID
        + "Every name and figure is the story's, a figure in digits and counting what it counts there."
        "\n\nThe rules for the line:\n" + _RULE_PATH.read_text(encoding="utf-8").strip()
        + "\n\nAnswer with four versions, one on each line and nothing else. Build each as a sentence of "
        "its own, not the one before it with a word changed, and put first the one you would say on air."
    )


def true_opening(digest: str, hook: str, *, judge: Judge, show_name: str = "", tracker: Optional[dict] = None,
                 budget_left_s: Optional[float] = None, call: Any = None) -> Tuple[str, str]:
    """``(wrong, line)``: what is untrue of *hook* beside the finished story it
    opens on, as *judge* reads the two, and the line to say in its place. Both
    are "" when nothing is wrong, the line alone when no usable one came."""
    item = story_of(digest, hook)
    wrong = (judge([(hook, item)]) or {}).get(hook, "") if item else ""
    if not wrong:
        return "", ""
    usable = []
    for line, _, why in read_choices(
            _ask(build_true_prompt(hook, item, wrong), tracker=tracker, budget_left_s=budget_left_s,
                 call=call), [item], lambda _: False, judge, show_name):
        if why:
            logger.info("Truer opening refused (%s): %s", why, line)
        else:
            usable.append(line)
    return wrong, _best(usable, item.headline)


def with_hook(digest: str, hook: str, line: str) -> Optional[str]:
    """*digest* with *line* where its hook stands, above the first section;
    ``None`` when the hook is not there word for word."""
    head = re.search(r"(?m)^\s*#{2,}\s", digest or "")
    cut = head.start() if head else len(digest or "")
    if not hook or hook not in digest[:cut]:
        return None
    return digest[:cut].replace(hook, line) + digest[cut:]
