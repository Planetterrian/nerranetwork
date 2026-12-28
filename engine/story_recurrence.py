"""Story-recurrence memory — inline "already covered" annotations.

The problem (Aug 15 2026 Tesla review): the Fort Bend solar-factory story
ran in 5 of 10 episodes and four times inside Ep573 alone, each time
re-told from scratch as if new. Three defenses already existed and all
three missed it:

* ``content_freshness`` title-similarity dedup (0.72 threshold, 2-day
  lookback) — re-headlined versions ("Tesla plans $10B solar cell
  factory" vs "Tesla seeks Texas tax incentive for USD-10bn solar cell
  factory") score below the threshold, and day-4/6/9 recurrences are
  outside the window entirely.
* ``ContentTracker.get_summary_for_prompt`` — a flat "DO NOT repeat
  these" headline list, 3-day window, placed in a block far from the
  article listing. Blanket-banning is also editorially WRONG for a
  developing story: the new filing deserves coverage — as an UPDATE,
  not a re-telling.
* The within-episode duplicate-headline strip — exact/near matches only.

This module is the DP Pod lever-memory pattern applied to news: the
recurrence signal is computed DATA-side (no LLM calls, no new storage —
it reads the dated headline window ``ContentTracker`` already persists)
and delivered INLINE, attached to the exact article the model is
deciding about, with update-don't-retell framing instead of a ban.

Matching is salient-token overlap with an automatic per-show common-token
filter: tokens appearing in a large share of the window's headlines
("tesla", "spacex", "launch"…) carry no signal and are excluded, so the
brand name can never manufacture a match. Deterministic, cheap, and the
same doc-frequency idea the gallery-retention style miner uses.

Wired in ``run_show.py``: annotations render into the news_section under
each matched article; after the digest ships, the recurrence count of
the SHIPPED stories is recorded as a metric so reviews can score the
lever mechanically (``story_recurrence_in_digest``).
"""

from __future__ import annotations

import logging
import math
import re
from typing import Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

# Generic English stopwords + article-title furniture. Deliberately small:
# the doc-frequency filter below handles show-specific noise ("tesla",
# "spacex", "starship") without hand-curation.
_STOPWORDS = frozenset("""
a an and are as at be but by for from has have how in into is it its new
of on or over says say said that the their this to today up was were what
when who will with after amid announces announced report reports reveals
revealed here why you your
""".split())

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:['’][a-z0-9]+)*")

# Words that say nothing about WHICH story a hook tells. Ignored only by
# the hook gate (``hook_match``), which spends a whole digest regeneration
# when it fires: on 2026-10-18 M&A's hook matched an Oct 6 benchmark story
# on {agent, coding, models, real} and an Oct 3 robot story on {just, real,
# single, tasks}, and the regeneration then stalled 1,700 s on a 503.
HOOK_GENERIC = frozenset("""
just real single first now more most still also about than then like
one two three four five six seven eight nine ten hundred thousand million
billion percent year years day days week weeks month months
""".split())
# The hook gate needs a stronger match than an article annotation.
HOOK_MIN_OVERLAP = 4
HOOK_MIN_FRACTION_OVERLAP = 3

# A window headline shares this many salient tokens with an article title
# (or covers this fraction of the smaller token set) => same story.
_MIN_OVERLAP = 3
_MIN_FRACTION = 0.6

# Dec 4 2026 (flagship review): three shared words are not a story. With
# only "tesla" over the 30% common bar, 48 of 86 Dec 4 Tesla titles matched
# the window, on {elon, musk, owners}, {make, way, cybercab}, {2027, more,
# than}; SpaceX carried notes on 29 of 41 prompt articles and wrote three
# items. Each shared token now weighs log(n/df)/log(n) — near 1 for a word
# the window has seen once, ~0.4 for the show's everyday names — and the
# shared set must weigh at least _MIN_WEIGHT. Replay on that pool
# (tests/fixtures/tesla_pool_2026_12_04.json): 48 notes -> 13, the AI4.5
# cancellation, the $29,990 Cybercab, Crystal Sun and the Megapack project
# kept. A missed note costs one re-told story (measured at 2.5% or less of
# items on Dec 1); a false one tells the model a fresh story is old. Windows
# under _MIN_WEIGHT_WINDOW headlines keep the count-only rule (a young
# show's df says nothing).
_MIN_WEIGHT = 2.0
_MIN_WEIGHT_WINDOW = 30
# Function words and headline verbs that say nothing about WHICH story.
# Ignored by ``match`` only; the cluster matcher's tokens are unchanged.
MATCH_GENERIC = frozenset("""
more than just got make makes way could next coming first best most still
also about now back out get gets take takes may can not all one two three
""".split())

# An article this many outlets carry today (``story_outlets``, written by
# engine.story_breadth) gets the running-story note, never update-or-skip.
LIVE_MIN_OUTLETS = 3

# Tokens present in at least this share of window headlines are "common"
# for the show and never count toward an overlap.
_COMMON_DF = 0.30


def salient_tokens(title: str) -> frozenset:
    """Normalized salient tokens of a headline (pre common-token filter)."""
    tokens = _TOKEN_RE.findall((title or "").lower())
    return frozenset(
        t for t in tokens
        if t not in _STOPWORDS and (len(t) >= 3 or t.isdigit())
    )


_OUTLET_TAIL_RE = re.compile(
    r"\s*(?::|\s[—–-])\s*(?:[A-Z@][\w.&'’@-]*\s?){1,6}(?:\([^)]*\))?\s*$")
_DIGIT_GROUP_RE = re.compile(r"(?<=\d)[,.](?=\d)")


def headline_tokens(headline: str) -> frozenset:
    """``salient_tokens`` of a headline with its outlet tail removed and
    digit groups joined.

    Dec 1 2026: Vancouver's window matched "Fencing World Cup moved out of
    Vancouver…: CBC British Columbia" against a pedestrian crash "…: CBC
    British Columbia" on 25 days, and "200,000 GPUs" matched every
    "50,000 cores" through the token "000". An outlet name and a thousands
    separator say nothing about which story a headline tells."""
    text = headline or ""
    head = _OUTLET_TAIL_RE.sub("", text)
    if len(head.split()) >= 3:
        text = head
    return salient_tokens(_DIGIT_GROUP_RE.sub("", text))


def _is_label_headline(headline: str) -> bool:
    """A section field label stored as a headline ("What happened (neutral):")."""
    h = (headline or "").strip().strip("*").strip()
    return h.endswith(":") and len(h.rstrip(":").split()) <= 4


class RecurrenceIndex:
    """Token index over the tracker's recent-episode headline window."""

    def __init__(self, episodes: List[dict], *, exclude_date: str = ""):
        """*episodes* is ``ContentTracker.data["episodes"]`` (dicts with
        ``date`` + ``headlines``). ``exclude_date`` drops that calendar
        day's record — required when scoring today's own digest against
        the window (the FF Ep128 self-match lesson)."""
        self._entries: List[Tuple[str, str, frozenset]] = []
        df: Dict[str, int] = {}
        for ep in episodes or []:
            date = ep.get("date", "")
            if exclude_date and date == exclude_date:
                continue
            for headline in ep.get("headlines", []) or []:
                if _is_label_headline(headline):
                    # Dec 1 2026: "What happened (neutral):", "Context &
                    # perspectives:" and "Read more (sources):" were stored as
                    # Omni View headlines and matched each other daily.
                    continue
                toks = headline_tokens(headline)
                if not toks:
                    continue
                self._entries.append((date, headline, toks))
                for t in toks:
                    df[t] = df.get(t, 0) + 1
        n = len(self._entries)
        self.common: frozenset = frozenset(
            t for t, c in df.items() if n >= 5 and c / n >= _COMMON_DF
        )
        self._df = df

    def weight(self, tokens) -> float:
        """How much a shared token set says about WHICH story (see
        ``_MIN_WEIGHT``). A token the window never held weighs 1."""
        n = len(self._entries)
        if n < 2:
            return float(len(tokens))
        log_n = math.log(n)
        return sum(math.log(n / max(self._df.get(t, 1), 1)) / log_n for t in tokens)

    def __len__(self) -> int:
        return len(self._entries)

    def hook_match(self, hook: str) -> Optional[dict]:
        """``match`` at the hook gate's stricter threshold.

        Oct 18 2026: an OUTCOME is not a re-telling. Vancouver Ep026's first
        draft led on Pete Fry unseating Ken Sim the morning after the
        election, and the gate matched it against four days of campaign
        headlines ("Ken Sim Wants to Be Re-Elected Mayor…") on {ken, sim,
        mayor, elected} and sent it back; the result aired as one sentence.
        A hook whose outcome word appears in none of the window headlines it
        matched is a development, and leads.
        """
        m = self.match(hook, min_overlap=HOOK_MIN_OVERLAP,
                       min_fraction_overlap=HOOK_MIN_FRACTION_OVERLAP,
                       ignore=HOOK_GENERIC, min_weight=0.0)
        if not m:
            return None
        outcome = _outcome_words(hook)
        if not outcome:
            return m
        probe = headline_tokens(hook) - self.common - HOOK_GENERIC
        for _date, headline, toks in self._entries:
            cand = toks - self.common - HOOK_GENERIC
            overlap = len(probe & cand)
            if overlap < 2:
                continue
            if outcome & _outcome_words(headline):
                return m  # the window already reported this outcome
        return None

    def match(self, title: str, *, min_overlap: int = _MIN_OVERLAP,
              min_fraction_overlap: int = 2,
              ignore: frozenset = frozenset(),
              min_weight: Optional[float] = None) -> Optional[dict]:
        """Best window match for *title*, or None.

        Returns ``{"date", "headline", "times"}`` — ``times`` is how many
        DISTINCT DAYS in the window covered the story (a story that ran
        4 days reads differently than one that ran once; counting raw
        headline matches would inflate multi-section coverage).
        """
        if min_weight is None:
            # The article-note path. The hook gate passes 0.0: it has its
            # own stricter overlap and outcome rules, calibrated separately.
            min_weight = (_MIN_WEIGHT
                          if len(self._entries) >= _MIN_WEIGHT_WINDOW else 0.0)
        if min_weight:
            ignore = ignore | MATCH_GENERIC
        probe = headline_tokens(title) - self.common - ignore
        if len(probe) < 2:
            return None
        matches: List[Tuple[str, str, int]] = []
        for date, headline, toks in self._entries:
            cand = toks - self.common - ignore
            if not cand:
                continue
            shared = probe & cand
            overlap = len(shared)
            smaller = min(len(probe), len(cand))
            if overlap >= min_overlap or (
                smaller >= 2 and overlap / smaller >= _MIN_FRACTION
                and overlap >= min_fraction_overlap
            ):
                if min_weight and self.weight(shared) < min_weight:
                    continue
                matches.append((date, headline, overlap))
        if not matches:
            return None
        # Cite the MOST RECENT day the story ran ("most recently on …"
        # must not point at an older copy), quoting that day's
        # highest-overlap headline.
        latest = max(d for d, _h, _o in matches)
        quote = max((m for m in matches if m[0] == latest),
                    key=lambda m: m[2])[1]
        # Dec 1 2026: the CLOSEST telling (highest overlap, newest on a tie)
        # is what the told-sentence note quotes; the newest day's quote can
        # be a weak match while a strong one ran two days earlier.
        best = max(matches, key=lambda m: (m[2], m[0]))
        return {"date": latest, "headline": quote,
                "times": len({d for d, _h, _o in matches}),
                "best_date": best[0], "best_headline": best[1]}


#: Words that report an OUTCOME — the event the earlier coverage was
#: waiting for. Hyphenated forms stay whole, so "re-elected" in a campaign
#: headline never counts as "elected".
OUTCOME_WORDS = frozenset({
    "wins", "won", "elected", "unseats", "unseated", "defeats", "defeated",
    "ousts", "ousted", "concedes", "conceded", "verdict", "convicted",
    "acquitted", "sentenced", "approved", "approves", "rejected", "rejects",
    "signed", "signs", "passes", "passed", "resigns", "resigned", "dies",
    "died", "sworn", "landed", "ruled", "rules", "overturned", "struck",
})


def _outcome_words(text: str) -> set:
    return set(re.findall(r"[a-z]+(?:-[a-z]+)*", (text or "").lower())) & OUTCOME_WORDS


# Dec 1 2026 (content lake + memory review): the note now carries WHAT THE
# SHOW SAID, from the content lake's aired items. Measured on the Nov 24-30
# record: a sample of 60 matched headlines on seven shows was the same story
# 24 times (40%) — "Nvidia unveils Nemotron 4" matched "NVIDIA unveils
# architecture for secure enterprise AI agents" on {nvidia, unveils,
# agents} — and a headline alone gave the model no way to tell. With the
# earlier sentence in front of it the model can see a different story and
# ignore the note, and for the same story it can say what changed against
# what listeners already heard. Callbacks to the show's own coverage ("we
# told you on Tuesday…") were ~0 a week on every show before this.
TOLD_SENTENCE_MAX_CHARS = 240
_TOLD_SENT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9“\"'])")
_TOLD_POINTER_RE = re.compile(
    r"(?i)\b(?:at length|in full|in detail)\s+(?:below|above|later)\b|^this item\b")
_TOLD_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)|https?://\S+")
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
             "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December")


def speakable_date(iso: str) -> str:
    """``2026-11-24`` -> ``Tuesday, November 24`` (unchanged when unparseable)."""
    import datetime as _dt
    try:
        d = _dt.date.fromisoformat((iso or "")[:10])
    except ValueError:
        return iso or ""
    return f"{_WEEKDAYS[d.weekday()]}, {_MONTHS[d.month - 1]} {d.day}"


def first_told_sentence(body: str, title: str = "") -> str:
    """The first claim sentence of an aired item's body, plain text.

    The headline line, Source tails, links and markdown are removed; a
    sentence is cut at a word boundary when longer than
    ``TOLD_SENTENCE_MAX_CHARS``."""
    # "**Headline:** text" on one line: the bold label goes, the text stays.
    m = re.match(r"\s*(?:\d+\.\s*)?\*\*[^*\n]+\*\*[:\s—–-]*([^\n]*)", body or "")
    labelled = bool(m and len(m.group(1).split()) >= 8)
    if labelled:
        body = m.group(1) + (body or "")[m.end():]
    lines = (body or "").split("\n")
    if title and lines and not labelled:
        head_toks = salient_tokens(title)
        first = lines[0]
        rest = "\n".join(lines[1:])
        if head_toks and len(salient_tokens(first) & head_toks) >= max(2, int(0.8 * len(head_toks))) \
                and len(salient_tokens(re.sub(r"(?im)^\s*Source.*$|https?://\S+", " ", rest))) >= 4:
            lines = lines[1:]
    text = re.sub(r"(?im)^\s*Source(?:/Post)?\s*:.*$", " ", "\n".join(lines))
    text = re.sub(r"\(?\bSource(?:/Post)?\s*:\s*\S+\)?", " ", text)
    text = _TOLD_LINK_RE.sub(lambda m: m.group(1) or " ", text)
    text = re.sub(r"(?m)^\s*-{3,}\s*$", " ", text)
    text = re.sub(r"[*_#>`]+", "", text)
    text = " ".join(text.split())
    for sent in _TOLD_SENT_RE.split(text):
        sent = sent.strip()
        if _TOLD_POINTER_RE.search(sent):
            continue  # "This item is developed at length below." is no telling
        if len(salient_tokens(sent)) >= 4:
            if len(sent) > TOLD_SENTENCE_MAX_CHARS:
                sent = sent[:TOLD_SENTENCE_MAX_CHARS].rsplit(" ", 1)[0].rstrip(",;:") + "…"
            return sent
    return ""


class ToldLookup:
    """What a show said about a headline it aired, from the content lake.

    Loads the show's aired items for the window once (one query). ``get``
    returns the first claim sentence of the item whose title best matches
    the headline on that date, or "" when the lake has no such item (an
    empty or missing lake leaves every note exactly as before)."""

    def __init__(self, items: List[dict]):
        self._by_date: Dict[str, List[Tuple[frozenset, str, str]]] = {}
        for it in items or []:
            body = it.get("body") or ""
            title = it.get("title") or ""
            if not body:
                continue
            # The tracker keeps the ARTICLE's headline and the lake the
            # digest's rewritten title ("starts build-out of its launch site"
            # vs "Begins Construction"), so the body's opening is matched too.
            self._by_date.setdefault(str(it.get("date", ""))[:10], []).append(
                (salient_tokens(title) | salient_tokens(body[:400]), body, title))

    @classmethod
    def from_lake(cls, show_slug: str, start_date: str, end_date: str,
                  db_path=None) -> "ToldLookup":
        try:
            from engine.content_lake import DB_PATH, query_items
            path = db_path or DB_PATH
            from pathlib import Path as _P
            if not _P(path).exists():
                return cls([])
            return cls(query_items(start_date, end_date, show_slug=show_slug,
                                   db_path=path))
        except Exception as exc:  # noqa: BLE001 — memory never blocks a run
            logger.warning("told-sentence lookup unavailable: %s", exc)
            return cls([])

    @classmethod
    def from_digests(cls, digest_dir, start_date: str, end_date: str) -> "ToldLookup":
        """The same lookup read from the show's own committed digests.

        The fallback for a show the lake does not hold: the members-only
        desks write to ``members/``, which the lake skips on purpose (its
        search docs are public), so their notes carried a headline only.
        The text never leaves this run's prompt."""
        import re as _re
        from pathlib import Path as _P
        try:
            from engine.aired_items import extract_aired_items
            base = _P(digest_dir)
            items: List[dict] = []
            for path in sorted(list(base.glob("*_Ep*_*.md")) +
                               list((base / "members").glob("*_Ep*_*.md"))):
                m = _re.search(r"_Ep\d+_(\d{4})(\d{2})(\d{2})\.md$", path.name)
                if not m:
                    continue
                date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
                if not (start_date <= date <= end_date):
                    continue
                for it in extract_aired_items(path.read_text(encoding="utf-8")):
                    items.append({"date": date, "title": it.title, "body": it.body})
            return cls(items)
        except Exception as exc:  # noqa: BLE001 — memory never blocks a run
            logger.warning("told-sentence digest lookup unavailable: %s", exc)
            return cls([])

    def fill_missing_dates(self, other: "ToldLookup") -> "ToldLookup":
        """Adds *other*'s days this lookup has none of (the desks' lake rows
        stop on Oct 15, the day they went members-only)."""
        for date, rows in other._by_date.items():
            if not self._by_date.get(date):
                self._by_date[date] = list(rows)
        return self

    def __len__(self) -> int:
        return sum(len(v) for v in self._by_date.values())

    def get(self, date: str, headline: str) -> str:
        cands = self._by_date.get((date or "")[:10]) or []
        probe = salient_tokens(headline)
        if not cands or not probe:
            return ""
        ranked = sorted(cands, key=lambda c: len(probe & c[0]), reverse=True)
        best = ranked[0]
        ov = len(probe & best[0])
        second = len(probe & ranked[1][0]) if len(ranked) > 1 else 0
        # Dec 1 2026: the digest rewrites the article's headline ("Europa
        # Clipper Swings Past Earth" for "NASA's Europa Clipper zooming by
        # Earth on way to Jupiter's icy moon"), so a third of the words is
        # enough when no other item that day comes within two words of it.
        if ov < max(2, len(probe) // 2) and not (
                ov >= 3 and 3 * ov >= len(probe) and ov - second >= 2):
            return ""
        return first_told_sentence(best[1], best[2])


#: Time words in a quoted earlier sentence: they meant the day it aired.
_TOLD_TIME_WORD_RE = re.compile(
    r"\b(?:today|yesterday|tonight|tomorrow|this (?:week|morning|afternoon|evening)"
    r"|last night|next week|on (?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday))\b",
    re.I)


def live_annotation_for(match: dict, outlets: int, told: str = "") -> str:
    """The note under an article several outlets carry TODAY (Dec 4 2026).

    A story three outlets report this morning is a development, whatever
    the window holds: on Dec 4 the Tesla chair's "no agreement yet" carried
    the update-or-skip note because the show had covered the merger talks
    on Nov 30, and the day's biggest story was not told. Shape only.
    """
    when = speakable_date(match.get("best_date") or match["date"])
    said = f"; what the show said then: “{told}”" if told else ""
    return (
        f"   [RUNNING-STORY NOTE — instruction, not content: {outlets} outlets "
        f"report this today, so it is a new development in a story the show "
        f"last covered on {when} (“{(match.get('best_headline') or match['headline'])[:90]}”)"
        f"{said}. Tell today's development as a full item, and it may be the "
        f"lead. The earlier coverage is one clause of context at most, never "
        f"re-told.]"
    )


def annotation_for(match: dict, told: str = "", latest: str = "") -> str:
    """The inline note rendered under a matched article in news_section.

    Instruction-shaped, not content-shaped: nothing here should be
    quotable as digest prose (de-seed rule), and a scrub guard in
    ``engine.newsletter_sanitizer`` removes the marker if the model ever
    echoes it. ``told`` is the sentence the show aired that day (Dec 1
    2026); with it the note says what listeners already heard.
    """
    times = match.get("times", 1)
    seen = (f"covered on {times} recent days, most recently "
            if times > 1 else "covered ")
    if not told:
        return (
            f"   [ALREADY-COVERED NOTE — instruction, not content: this story was "
            f"{seen}on {match['date']} "
            f"(“{match['headline'][:90]}”). Include it ONLY if today's "
            f"item adds a genuinely NEW development beyond that coverage; if so, "
            f"cover it as a short UPDATE — one clause of recap at most, lead with "
            f"what changed — never re-tell the story from scratch, and do not "
            f"make it the hook again. If nothing is new, pick a different story.]"
        )
    when = speakable_date(match.get("best_date") or match["date"])
    headline = match.get("best_headline") or match["headline"]
    also = (f" (stories like it ran on {times} recent days)" if times > 1 else "")
    # Dec 1 2026, round two: a running story's thread. When it ran again
    # after the closest telling, the newest sentence is quoted too and the
    # update is measured from that day, not the older one.
    since = when
    thread = ""
    if latest:
        since = speakable_date(match["date"])
        thread = f" Most recently, on {since}: “{latest}”"
    timed = ""
    if _TOLD_TIME_WORD_RE.search(told + " " + latest):
        timed = (" Time words in those sentences (“today”, “on Monday”) "
                 "meant the day each one aired, not today.")
    return (
        f"   [ALREADY-COVERED NOTE — instruction, not content: a story that may "
        f"be this one was covered on {when} (“{headline[:90]}”){also}; "
        f"what the show said then: “{told}”{thread}{timed} If today's article "
        f"is a different story, ignore this note. If it is the same story, "
        f"include it ONLY if today's item adds a genuinely NEW development: "
        f"cover it as a short UPDATE that leads with what changed since "
        f"{since.split(',')[0]} "
        f"— the earlier sentence is at most one clause of context, never "
        f"re-tell it, and do not make it the hook again. If nothing is new, "
        f"pick a different story.]"
    )


def annotate_articles(articles: List[dict],
                      index: "RecurrenceIndex",
                      told: Optional["ToldLookup"] = None) -> Dict[int, str]:
    """Map article-list index -> annotation line for matched articles."""
    notes: Dict[int, str] = {}
    if not len(index):
        return notes
    for i, art in enumerate(articles):
        title = art.get("title") or ""
        if not title or art.get("recurrence_exempt"):
            # Oct 17 2026: a live market reading (Prediction Markets' Board)
            # is new every day even when its question is not.
            continue
        m = index.match(title)
        if m:
            said = (told.get(m.get("best_date") or m["date"],
                             m.get("best_headline") or m["headline"])
                    if told is not None else "")
            _outlets = int(art.get("story_outlets") or 0)
            if _outlets >= LIVE_MIN_OUTLETS:
                notes[i] = live_annotation_for(m, _outlets, said)
                continue
            latest = ""
            if said and told is not None and m.get("best_date") \
                    and m["date"] > m["best_date"]:
                latest = told.get(m["date"], m["headline"])
                if latest == said:
                    latest = ""
            notes[i] = annotation_for(m, said, latest=latest)
    return notes


def follow_notes(notes: Dict[int, str], noted: Sequence[dict],
                 listed: Sequence[dict]) -> Dict[int, str]:
    """*notes* re-keyed from the list they were written on to the list the
    prompt prints.

    Dec 28 2026 (flagship depth review): the notes are written before the
    date probe and the stale gate, which re-sort the list and drop articles
    from it, and the listing read them back by position. The probe had dated
    20-30 of the 60 articles on nearly every episode since the first of
    October, so a note ("covered on Tuesday, include it only if something is
    new, do not make it the hook again") stood under whichever article had
    moved into its place. *noted* is the list as it was when the notes were
    written; both lists hold the same article dicts. A dropped article takes
    its note with it.
    """
    by_id = {id(noted[i]): note for i, note in notes.items() if 0 <= i < len(noted)}
    return {i: by_id[id(a)] for i, a in enumerate(listed) if id(a) in by_id}


def told_share(notes: Dict[int, str]) -> Tuple[int, int]:
    """(notes carrying what the show said, all notes) — for the metric."""
    with_told = sum(1 for n in notes.values() if "what the show said then" in n)
    return with_told, len(notes)


def recurrence_in_digest(digest_text: str,
                         index: "RecurrenceIndex") -> int:
    """How many of the shipped digest's story headlines match the window.

    THE scoreable metric for this lever: the annotations aim to convert
    re-tellings into brief updates and drop no-news repeats, so this
    count (recorded as ``story_recurrence_in_digest``) should fall
    relative to the Aug-2026 baseline (Fort Bend class: same story in
    5 of 10 Tesla episodes).
    """
    if not digest_text or not len(index):
        return 0
    from engine.grok_imagine import extract_story_headlines

    count = 0
    for headline in extract_story_headlines(digest_text, max_count=24):
        if index.match(headline):
            count += 1
    return count
