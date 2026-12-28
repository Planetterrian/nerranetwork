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
of the 31 days to Dec 28, and 9 of the 12 second drafts that shipped were
shorter, by 17% at the median. :func:`other_opening` writes the line on another
of the digest's stories and puts that story first; every other story stays.
Such a line is new, so the lead's checker reads it beside its story too
(:func:`untrue`): on the bench BYD's 4.6 million vehicles had become as many
pure-electric ones, which no pattern sees.
⚠️ AUDIO: the line is read aloud first, word for word.
"""

from __future__ import annotations

import datetime as _dt
import logging
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from engine.lead_writer import (
    _FIRSTS_RE, SMALL_COUNT, Figure, LeadDraft, LeadFact, LeadItem, LeadSentence, LeadSource,
    _content, _lines, check_prompt, figures, find_lead_item, known_figures, misread, numbered_items,
    unsupported_figures, unsupported_names)
from engine.titles import SPOKEN_HOOK_MAX_CHARS

logger = logging.getLogger(__name__)

_RULE_PATH = (Path(__file__).resolve().parent.parent
              / "shows" / "prompts" / "_shared" / "hook_shape.txt")
#: The network's digest model: one line needs no reasoning (engine/app_title.py).
HOOK_FIT_MODEL = "grok-4.3"
HOOK_FIT_TIMEOUT_S = 45.0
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
#: "79 percent fewer events than manual driving" without its last three words.
_COMPARED_RE = re.compile(
    r"\b(more|fewer|less|lower|higher|larger|bigger|smaller|greater|faster|slower|cheaper|longer|"
    r"shorter|heavier|lighter|better|worse)\b(.*?\bthan\b)?", re.IGNORECASE)
#: Nothing was said before the first line, so nothing in it can point back.
_POINTS_BACK_RE = re.compile(r"\b(?:those|these|such)\s+(?!who\b|that\b|which\b|as\b)[a-z][\w’'-]+", re.IGNORECASE)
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


def misfit(line: str, hook: str, story: str, *, news: str = "") -> str:
    """Why *line* cannot stand for *hook*; "" when it can. *story* is the lead
    item, the only other text it may draw on. Half of its words are the hook's,
    or those of *news* when that is given."""
    if len(line) > SPOKEN_HOOK_MAX_CHARS:
        return f"{len(line)} characters"
    if len(line.split()) < MIN_HOOK_WORDS or re.search(r"[*#\[\]]|https?:", line):
        return "not a sentence"
    if len(_lines(line)) != 1 or line.rstrip("”\"'’").endswith("?"):
        return "not one statement"
    said = f"{hook}\n{story}"
    wrong = (unsupported_figures(line, known_figures(said)) + unsupported_names(line, said)
             + sorted(_claims(line) - _claims(said)))
    if wrong:
        return "says what the story does not: " + ", ".join(wrong)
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
    words = _content(line)
    if len(words & _content(news or hook)) < SAME_NEWS_SHARE * len(words):
        return "tells something else"
    for clause in _CLAUSE_RE.split(hook):
        if len(words & _content(clause)) < SAME_CLAUSE_WORDS:
            continue
        if _OPEN_RE.search(clause) and not _OPEN_RE.search(line):
            return "makes certain what the hook did not"
        if _AHEAD_RE.search(clause) and not (_AHEAD_RE.search(line) or _OPEN_RE.search(line)):
            return "makes done what is still ahead"
        if _NOT_RE.search(clause) and not _NOT_RE.search(line):
            return "makes done what the hook did not"
    return ""


def _clean(raw: str) -> str:
    """One line of the call's answer without its number, its label and its quotes."""
    line = re.sub(r"^\s*(?:[-*•]\s+|\d+[.)]\s*)?(?:\*{0,2}HOOK:?\*{0,2}\s*)?", "", raw, flags=re.IGNORECASE)
    line = " ".join(line.strip().strip("*").split()).strip("\"“”")
    return f"{line}." if line and line[-1] not in ".!?" else line


def read_answer(text: str, hook: str, story: str) -> List[Tuple[str, str]]:
    """The lines the call wrote, each with what is wrong with it ("" = usable)."""
    return [(line, misfit(line, hook, story)) for line in map(_clean, (text or "").splitlines()) if line]


def lead_story_text(digest: str) -> str:
    """The item the hook opens on: item 1 of the digest."""
    item = find_lead_item(digest)
    return f"{item.headline}. {item.body}"[:STORY_CHARS] if item else ""


def build_prompt(hook: str, story: str) -> str:
    low, high = HOOK_AIM_CHARS
    return (
        f"The line below opens today's episode. It is read aloud first, and at {len(hook)} characters "
        f"it is too long to say in one breath. Say the same thing in {low} to {high} characters. The "
        "line decides what the sentence is about; the story under it is only there to check a fact "
        "against.\n\n"
        "Keep the line's subject, its own words where they are plain, the one figure that matters "
        "most with every word that limits it, and what the news changes. Cut the rest: a second "
        "fact, a description, a closing clause. Write it the way a person says it, with every "
        "article and small word in place, never the way a headline is written. A plan stays a plan "
        "and a claim stays a claim.\n\n"
        "The rules for the line:\n" + _RULE_PATH.read_text(encoding="utf-8").strip()
        + f"\n\nThe line:\n{hook}\n\nThe story:\n{story}\n\n"
        "Answer with three versions, one on each line and nothing else."
    )


def _ask(prompt: str, *, tracker: Optional[dict], budget_left_s: Optional[float], call: Any) -> str:
    """The call's answer, or "" when there is no time for it or it fails: the
    digest is then sent back, as it was before."""
    if budget_left_s is not None and budget_left_s < MIN_BUDGET_S:
        logger.info("Opening line stays: %.0fs of pipeline budget left", budget_left_s)
        return ""
    try:
        if call is None:
            from engine.generator import _call_grok as call
        text, meta = call(prompt, model=HOOK_FIT_MODEL, temperature=0.4,
                          max_tokens=600, timeout=HOOK_FIT_TIMEOUT_S)
        from engine.tracking import record_llm_usage_from_meta
        record_llm_usage_from_meta(tracker, "hook_fit", meta)
    except Exception as exc:  # noqa: BLE001 - see above
        logger.warning("Opening line not written again (%s)", exc)
        return ""
    return text or ""


def shorter_hook(digest: str, hook: str, *, tracker: Optional[dict] = None,
                 budget_left_s: Optional[float] = None, call: Any = None) -> Optional[str]:
    """The same news in a line that fits, or ``None``. Of the versions that
    pass, a spoken one before a headline, then the one that keeps most of the
    old line's words."""
    story = lead_story_text(digest)
    if not hook or not story:
        return None
    answers = read_answer(_ask(build_prompt(hook, story), tracker=tracker, budget_left_s=budget_left_s,
                               call=call), hook, story)
    for line, wrong in answers:
        if wrong:
            logger.info("Shorter hook refused (%s): %s", wrong, line)
    usable = [line for line, wrong in answers if not wrong]
    return max(usable, default=None, key=lambda line: (
        bool(_SPOKEN_RE.search(line)), len(_content(line) & _content(hook))))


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
        f"Write the line that opens on it, in {low} to {high} characters, from that story's own "
        "words and figures and nothing else. A figure stands in digits and counts what it counts "
        "in the story. Write it the way a person says it, with every article "
        "and small word in place, never the way a headline is written. A plan stays a plan and a "
        "claim stays a claim, with the name of who makes it.\n\n"
        "The rules for the line:\n" + _RULE_PATH.read_text(encoding="utf-8").strip()
        + f"\n\nThe story, by its number:\n{stories}\n\n"
        f"Answer with four lines and nothing else: {answer}. Begin each line with the number of its "
        "story in square brackets."
    )


#: What is untrue of some lines, each read beside its story (:func:`untrue`).
Judge = Callable[[Sequence[Tuple[str, LeadItem]]], Dict[str, str]]


def untrue(choices: Sequence[Tuple[str, LeadItem]], *, show_name: str, episode_date: _dt.date,
           check: Callable[[str], str]) -> Dict[str, str]:
    """The lines that say something else than their story, each with what the
    story says, as the lead's checker reads them (engine/lead_writer.py). No
    answer from it refuses nothing."""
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
    except Exception as exc:  # noqa: BLE001 - the checks in code have passed
        logger.warning("Opening line not read by the checker (%s)", exc)
        return {}
    return misread(answer, draft)


def read_choices(text: str, items: List[LeadItem], told: Callable[[str], bool],
                 judge: Optional[Judge] = None) -> List[Tuple[str, LeadItem, str]]:
    """The lines the call wrote, each with its story and what is wrong with it
    ("" = usable)."""
    out: List[Tuple[str, LeadItem, str]] = []
    for raw in (text or "").splitlines():
        m = re.match(r"\W*(?:\d+[.)]\s*)?\[(\d+)\]\s*(.+)", raw)
        if not m or not 0 < int(m.group(1)) <= len(items):
            continue
        item, line = items[int(m.group(1)) - 1], _clean(m.group(2))
        story = f"{item.headline}. {item.body}"[:STORY_CHARS]
        begins = f"{item.headline}. {' '.join(_lines(item.body)[:2])}"
        out.append((line, item, misfit(line, begins, story, news=story)
                    or ("tells a story the show has told" if told(line) else "")))
    false = judge([(line, item) for line, item, wrong in out if not wrong]) if judge else {}
    return [(line, item, wrong or false.get(line, "")) for line, item, wrong in out]


def other_opening(digest: str, hook: str, *, told: Callable[[str], bool], times: int, lead: int = 0,
                  judge: Optional[Judge] = None, tracker: Optional[dict] = None,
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
                 call=call), items, told, judge):
        if wrong:
            logger.info("Other opening refused (%s): %s", wrong, line)
            continue
        new = with_hook(promote_item(digest, item.headline), hook, line)
        if new:
            return new, line
    return None


def with_hook(digest: str, hook: str, line: str) -> Optional[str]:
    """*digest* with *line* where its hook stands, above the first section;
    ``None`` when the hook is not there word for word."""
    head = re.search(r"(?m)^\s*#{2,}\s", digest or "")
    cut = head.start() if head else len(digest or "")
    if not hook or hook not in digest[:cut]:
        return None
    return digest[:cut].replace(hook, line) + digest[cut:]
