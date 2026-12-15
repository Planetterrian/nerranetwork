"""Nerra Personal: the sports a member follows (Dec 15 2026).

A member names the teams, leagues, athletes or events they follow on My
Nerra ("Vancouver Canucks", "Premier League", "Formula 1"). With the
``sports`` add-on on, Mira's edition carries a short "Your sports"
segment: for each one, the last result, the next fixture and one piece of
news, each with its source named aloud.

Cost is the design constraint. The research is about the TEAM, never the
member, so it is done once per team per day and shared:

* one web-search-grounded call per distinct name per day, whoever follows
  it (the prompt carries no member data at all: no name, no city, no
  profile), cached for the whole run and in R2 for the day, so a rebuild
  or a second member following the same club costs nothing;
* a name that came back with nothing to report on several days running
  (an off-season team) is re-checked only every ``QUIET_RECHECK_DAYS``;
* each run researches at most ``RUN_MAX_CALLS`` names, the ones the most
  members follow first;
* the member's segment is COMPOSED from the cached lines in their order
  and at the detail they chose, with no model call of its own.

Honesty follows the field-note rules every researched Personal segment
runs under: every line names its source, an unattributable line is NONE,
a result is reported only inside its freshness window, and a day with
nothing new is no segment at all, never filler.
"""

from __future__ import annotations

import datetime as _dt
import logging
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence

logger = logging.getLogger(__name__)

#: The Worker stores up to SPORTS_STORE_MAX whatever the plan (so an upgrade
#: applies what the member already typed); the builder caps to the tier.
#: Mirrored in workers/gallery/src/personal.ts and the account page
#: (drift-guarded in tests/test_personal_sports_2026_12_15.py).
SPORTS_STORE_MAX = 6
SPORT_NAME_MAX = 60
SPORTS_TIER_MAX: Dict[str, int] = {"personal": 3, "personal_local": 6}

#: How much of each one Mira reads. ``no_scores`` is for a member who
#: watches games later: the next fixture and the news, never a result.
SPORTS_DETAIL: tuple = ("full", "scores", "no_scores")
DEFAULT_SPORTS_DETAIL = "full"

#: The windows the research is held to. A result older than the previous
#: morning's edition is not news; a fixture beyond a week is not "next".
RESULT_WINDOW_HOURS = 36
NEXT_WINDOW_DAYS = 7

#: Cost controls (module docstring).
RUN_MAX_CALLS = 60
QUIET_AFTER_DAYS = 3
QUIET_RECHECK_DAYS = 7

#: Suggestions the account page offers as the member types (a datalist,
#: never a limit: any name works). Leagues and events, plus the Canadian
#: clubs, since most members are in Canada.
SPORTS_IDEAS: tuple = (
    "NHL", "NBA", "NFL", "MLB", "MLS", "WNBA", "CFL", "PWHL",
    "Premier League", "La Liga", "Serie A", "Bundesliga", "Ligue 1",
    "UEFA Champions League", "Canadian Premier League", "FIFA World Cup",
    "Formula 1", "NASCAR Cup Series", "IndyCar", "MotoGP",
    "ATP Tour", "WTA Tour", "PGA Tour", "LPGA Tour", "UFC",
    "Six Nations Rugby", "Cricket World Cup", "Tour de France", "Olympics",
    "NCAA men's basketball", "NCAA football",
    "Toronto Maple Leafs", "Montreal Canadiens", "Vancouver Canucks",
    "Edmonton Oilers", "Calgary Flames", "Ottawa Senators", "Winnipeg Jets",
    "Toronto Raptors", "Toronto Blue Jays", "Toronto FC", "CF Montréal",
    "Vancouver Whitecaps", "BC Lions", "Toronto Argonauts",
    "Saskatchewan Roughriders", "Winnipeg Blue Bombers", "Hamilton Tiger-Cats",
)

CHAPTER_TITLE = "Your sports"
#: Words a researched name may take in the segment, and the segment floor:
#: under it there is nothing worth turning to.
WORDS_PER_NAME = 90
MIN_SEGMENT_WORDS = 12

_FREE_TEXT_RE = re.compile(r"[^\w \-.,'’&/()]", re.UNICODE)
_LINE_RE = re.compile(r"^\s*\**\s*(RESULT|NEXT|NEWS)\s*\**\s*:\s*(.*)$", re.I)
_NONE_RE = re.compile(r"^\W*(none|n/?a|nothing)\W*$", re.I)


def _clean(value: object, max_chars: int) -> str:
    """The same scrub as every member free-text field (the Worker's
    cleanList, engine.personal_edition._clean_free_text)."""
    text = re.sub(r"<[^>]*>", " ", str(value or ""))
    text = _FREE_TEXT_RE.sub("", text)
    text = " ".join(text.split())
    return text[:max_chars].strip()


def clean_sports(raw: object, limit: int = SPORTS_STORE_MAX) -> List[str]:
    """A member's followed names: scrubbed, case-insensitive dedupe, in
    their order, at most *limit*."""
    out: List[str] = []
    if not isinstance(raw, list):
        return out
    for v in raw:
        name = _clean(v, SPORT_NAME_MAX)
        if name and name.lower() not in {x.lower() for x in out}:
            out.append(name)
        if len(out) >= limit:
            break
    return out


def clean_detail(raw: object) -> str:
    value = str(raw or "").strip()
    return value if value in SPORTS_DETAIL else DEFAULT_SPORTS_DETAIL


def tier_max(tier: str) -> int:
    return SPORTS_TIER_MAX.get(tier, SPORTS_TIER_MAX["personal"])


def entity_key(name: str) -> str:
    """The cache identity of a followed name: case and spacing folded, so
    "vancouver canucks" and "Vancouver  Canucks" share one call."""
    return " ".join(_clean(name, SPORT_NAME_MAX).lower().split())


def wants_sports(addons: Iterable[str], sports: Sequence[str]) -> bool:
    return bool(sports) and "sports" in set(addons)


# ---------------------------------------------------------------------------
# Research (one call per name per day, shared)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SportReport:
    """What the research found for one name on one day. Empty strings are
    NONE. ``name`` is the spelling of the first member it was researched
    for (the lines name the team themselves)."""

    name: str
    result: str = ""
    next: str = ""
    news: str = ""

    @property
    def empty(self) -> bool:
        return not (self.result or self.next or self.news)

    def to_json(self) -> dict:
        return {"name": self.name, "result": self.result, "next": self.next,
                "news": self.news}

    @classmethod
    def from_json(cls, raw: object) -> Optional["SportReport"]:
        if not isinstance(raw, dict) or not raw.get("name"):
            return None
        return cls(name=str(raw["name"]), result=str(raw.get("result") or ""),
                   next=str(raw.get("next") or ""), news=str(raw.get("news") or ""))


def build_sport_prompt(root: Path, name: str, target_date: _dt.date) -> str:
    """The research prompt for one name. It carries the name and the date
    and nothing about any member."""
    template = (root / "shows" / "prompts" / "nerra_personal_sports.txt"
                ).read_text(encoding="utf-8")
    result_from = target_date - _dt.timedelta(days=1)
    next_until = target_date + _dt.timedelta(days=NEXT_WINDOW_DAYS)
    return template.format(
        date_spoken=target_date.strftime("%A, %B %-d, %Y"),
        name=name,
        result_from=f"the start of {result_from.strftime('%A, %B %-d')}",
        next_until=next_until.strftime("%A, %B %-d"),
    )


def parse_sport_reply(text: str, name: str) -> Optional[SportReport]:
    """The labelled reply → a report. SKIP, or a reply with no labelled
    line at all, is None (nothing to say, and nothing cached as quiet)."""
    from engine.daily_edition import sanitize_spoken
    from engine.personal_edition import generic_attributions

    raw = (text or "").strip()
    if not raw or raw.upper().startswith("SKIP"):
        return None
    found: Dict[str, str] = {}
    current = ""
    for line in raw.splitlines():
        m = _LINE_RE.match(line)
        if m:
            current = m.group(1).lower()
            found[current] = m.group(2).strip()
        elif current and line.strip():
            found[current] = (found[current] + " " + line.strip()).strip()
    if not found:
        return None
    clean: Dict[str, str] = {}
    for label in ("result", "next", "news"):
        value = found.get(label, "")
        if not value or _NONE_RE.match(value):
            clean[label] = ""
            continue
        value = sanitize_spoken(value)
        words = len(value.split())
        # A line is one or two sentences: anything far past that is the
        # model writing an article, and a line with only a generic
        # attribution breaks the named-source rule.
        if not 4 <= words <= 60 or generic_attributions(value):
            logger.info("sports: %s line for one name dropped (%d words)",
                        label, words)
            clean[label] = ""
            continue
        clean[label] = value
    return SportReport(name=name, **clean)


class SportsDesk:
    """One run's shared research. ``fetch(prompt) -> text`` is the grounded
    model call; ``load(key)`` / ``save(key, data)`` are the optional R2
    cache (None in a dry run: the in-memory cache still dedupes)."""

    def __init__(self, root: Path, target_date: _dt.date,
                 fetch: Callable[[str], str],
                 load: Optional[Callable[[str], Optional[dict]]] = None,
                 save: Optional[Callable[[str, dict], None]] = None,
                 max_calls: int = RUN_MAX_CALLS):
        self.root = root
        self.date = target_date
        self.fetch = fetch
        self.load = load
        self.save = save
        self.max_calls = max_calls
        self.calls = 0
        self.reports: Dict[str, Optional[SportReport]] = {}
        self.allowed: Optional[set] = None
        self._state: Optional[dict] = None
        self._state_dirty = False
        self._day: Optional[Dict[str, dict]] = None

    # The R2 layout: one file per day holding every name researched that
    # day, and one small state file for the off-season back-off.
    def _day_key(self) -> str:
        return f"_sports/{self.date.isoformat()}.json"

    STATE_KEY = "_sports/state.json"

    def _load_day(self) -> Dict[str, dict]:
        if self._day is None:
            self._day = {}
            if self.load is not None:
                try:
                    self._day = dict((self.load(self._day_key()) or {}).get("reports") or {})
                except Exception:  # noqa: BLE001 — the cache never sinks a build
                    self._day = {}
        return self._day

    def _state_map(self) -> dict:
        if self._state is None:
            self._state = {}
            if self.load is not None:
                try:
                    self._state = dict(self.load(self.STATE_KEY) or {})
                except Exception:  # noqa: BLE001
                    self._state = {}
        return self._state

    def plan(self, follow_lists: Iterable[Sequence[str]]) -> None:
        """Decide which names this run may research: the most-followed first,
        capped at ``max_calls``. Names already cached for the day are free
        and always allowed."""
        counts: Counter = Counter()
        for names in follow_lists:
            for n in names:
                counts[entity_key(n)] += 1
        ranked = [k for k, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
        self.allowed = set(ranked[:self.max_calls])
        if len(ranked) > self.max_calls:
            logger.warning("sports: %d names followed, researching the %d most "
                           "followed today", len(ranked), self.max_calls)

    def _is_quiet(self, key: str) -> bool:
        row = self._state_map().get(key) or {}
        try:
            since = _dt.date.fromisoformat(row.get("quiet_since", ""))
            checked = _dt.date.fromisoformat(row.get("checked", ""))
        except (TypeError, ValueError):
            return False
        return ((self.date - since).days >= QUIET_AFTER_DAYS
                and (self.date - checked).days < QUIET_RECHECK_DAYS)

    def _note(self, key: str, report: Optional[SportReport]) -> None:
        state = self._state_map()
        row = dict(state.get(key) or {})
        row["checked"] = self.date.isoformat()
        if report is not None and report.empty:
            row.setdefault("quiet_since", self.date.isoformat())
        else:
            row.pop("quiet_since", None)
        state[key] = row
        self._state_dirty = True

    def report(self, name: str) -> Optional[SportReport]:
        key = entity_key(name)
        if not key:
            return None
        if key in self.reports:
            return self.reports[key]
        cached = self._load_day().get(key)
        if cached is not None:
            rep = SportReport.from_json(cached)
            self.reports[key] = rep
            return rep
        if self._is_quiet(key):
            logger.info("sports: one name is in its quiet stretch — not researched")
            self.reports[key] = None
            return None
        if self.allowed is not None and key not in self.allowed:
            self.reports[key] = None
            return None
        if self.calls >= self.max_calls:
            self.reports[key] = None
            return None
        self.calls += 1
        rep: Optional[SportReport] = None
        try:
            text = self.fetch(build_sport_prompt(self.root, name, self.date))
            rep = parse_sport_reply(text, name)
        except Exception as exc:  # noqa: BLE001 — one name never sinks a build
            logger.info("sports: research failed (%s) — that name skipped", exc)
            self.reports[key] = None
            return None
        self.reports[key] = rep
        if rep is not None:
            self._note(key, rep)
            self._persist(key, rep)
        return rep

    def _persist(self, key: str, rep: SportReport) -> None:
        if self.save is None:
            return
        try:
            day = self._load_day()
            day[key] = rep.to_json()
            self.save(self._day_key(), {"date": self.date.isoformat(), "reports": day})
            if self._state_dirty:
                self.save(self.STATE_KEY, self._state_map())
                self._state_dirty = False
        except Exception as exc:  # noqa: BLE001
            logger.info("sports: cache write failed (%s)", exc)


# ---------------------------------------------------------------------------
# The member's segment (composed, no model call)
# ---------------------------------------------------------------------------

#: Mira's turn into the segment — fixed copy: the research lines name each
#: team themselves, and a model call per member to write one sentence
#: would cost more than the whole segment's research.
SEGMENT_OPENER = "Now, the sports you follow."


def lines_for(report: SportReport, detail: str) -> List[str]:
    if detail == "no_scores":
        return [x for x in (report.next, report.news) if x]
    if detail == "scores":
        return [x for x in (report.result, report.next) if x]
    return [x for x in (report.result, report.next, report.news) if x]


def compose_segment(reports: Sequence[Optional[SportReport]],
                    detail: str = DEFAULT_SPORTS_DETAIL) -> Optional[str]:
    """The member's "Your sports" segment, from the day's shared reports in
    the member's order. None when nothing has anything to say."""
    detail = clean_detail(detail)
    parts: List[str] = []
    for rep in reports:
        if rep is None:
            continue
        body = " ".join(lines_for(rep, detail))
        words = body.split()
        if len(words) > WORDS_PER_NAME:
            continue   # a runaway reply is dropped whole, never cut mid-sentence
        if body:
            parts.append(body)
    if not parts:
        return None
    text = " ".join([SEGMENT_OPENER] + parts)
    if len(text.split()) - len(SEGMENT_OPENER.split()) < MIN_SEGMENT_WORDS:
        return None
    return text


def segment_for(desk: SportsDesk, sports: Sequence[str], detail: str) -> Optional[str]:
    return compose_segment([desk.report(n) for n in sports], detail)


__all__ = [
    "CHAPTER_TITLE",
    "DEFAULT_SPORTS_DETAIL",
    "SPORTS_DETAIL",
    "SPORTS_STORE_MAX",
    "SPORTS_TIER_MAX",
    "SPORT_NAME_MAX",
    "SportReport",
    "SportsDesk",
    "build_sport_prompt",
    "clean_detail",
    "clean_sports",
    "compose_segment",
    "entity_key",
    "lines_for",
    "parse_sport_reply",
    "segment_for",
    "tier_max",
    "wants_sports",
]
