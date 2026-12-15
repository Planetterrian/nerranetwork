"""Nerra Personal as a full daily show (Dec 2 2026, operator-directed).

Patrick's brief: every member's edition should be a full, interesting,
informative and entertaining production every day, with personal touches
through the WHOLE episode, so it feels like their own daily news feed —
not a stack of public episodes with thirty seconds of Mira between them.

The classic edition (``engine.personal_edition``) is Mira's intro, the
researched briefs, then the member's shows spliced whole with a hand-off
between each, and a sign-off. Every personal word sits at a seam. The
show format keeps all of that and adds four things, each planned here,
deterministically, from material the builder already holds:

* **Your rundown** — right after the greeting, the stories that are most
  THEIRS today across the lineup (their topics, their stocks, what they
  told Mira, what their recent editions carried, a story two of their
  shows both tell), each with the show and roughly when it plays. The
  "when" is computed from the real splice, never written by the model.
* **Mira inside the shows** — at most :data:`MAX_ASIDES` short asides, one
  per show, spoken at the story-break pause just before a story that is
  theirs ("this next one is the stock you follow"). The insertion point
  is a measured pause between two sentences at the chapter's start — the
  same edge rules a trim uses (``engine.personal_stories``) — or there is
  no aside. Never before a show's lead story (the hand-off sets that up).
* **Elsewhere on Nerra** — one whole story chapter from a show NOT in their
  lineup, chosen because it matches their topics, stocks or note; on a day
  nothing matches, the lead story of a show they do not carry, rotating
  daily. Extracted only when both edges are clean pauses between sentences
  and the transcript shows the chapter is that one story start to finish.
* **Today's question** — Mira asks one question in the rundown whose answer
  is a fact in one of today's episodes, and gives the answer right after
  that show. Kept only when the answer's words are in that episode's text.

Cost rule: no new model or search call per member. The four pieces ride
the ONE existing links call (more output tokens) and add Mira TTS
(~250-350 words a day). The elsewhere clip is audio the network already
published, downloaded once per show per day into the shared cache.

The format is OFF unless asked for (:data:`FORMAT_ENV`, or the builder's
``--format show``): members keep the classic edition until the operator
has listened to a rehearsal (⚠️ AUDIO, landmine #17).

Guards: ``tests/test_personal_show_2026_12_02.py``.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from engine import personal_stories as ps

logger = logging.getLogger(__name__)

#: The switch. Since Dec 15 2026 the show format is the default (operator's
#: go on the review's proposal A); "classic" (argument or env var) is the
#: opt-out and builds the classic edition byte for byte.
FORMAT_ENV = "NERRA_PERSONAL_FORMAT"
CLASSIC = "classic"
SHOW = "show"

MAX_ASIDES = 3
#: An aside never lands in a show's first or last stretch: the opening is
#: the show's own (hook, identity, map) and the end carries its sign-off.
ASIDE_MIN_INTO_SEGMENT = 45.0
ASIDE_MIN_BEFORE_END = 30.0
ASIDE_WORDS = (6, 30)

MAX_RUNDOWN = 4
RUNDOWN_LINE_WORDS = (6, 32)

ELSEWHERE_MIN_SECONDS = 25.0
ELSEWHERE_MAX_SECONDS = 240.0
ELSEWHERE_WORDS = (12, 60)

QUESTION_ASK_WORDS = (6, 32)
QUESTION_ANSWER_WORDS = (5, 40)
#: The answer must share this many salient words with its episode's text.
QUESTION_MIN_SHARED = 2

#: Reason weights: the listener's own subjects outrank memory and repeats;
#: a show's lead story is the floor (it is in the rundown only to fill it).
W_TOPIC, W_TICKER, W_PROFILE, W_MEMORY, W_REPEAT, W_LEAD = 5, 5, 4, 3, 2, 1
#: Dec 15 2026 (proposal G): a story like one they asked for more of, or
#: less of. "Like" is shared salient words with the voted title
#: (VOTE_MIN_SHARED), never the same story only.
W_MORE, W_LESS = 4, -4
VOTE_MIN_SHARED = 2


def edition_format(value: Optional[str] = None) -> str:
    """``SHOW`` unless ``classic`` is asked for (argument first, then env)."""
    raw = value if value is not None else os.environ.get(FORMAT_ENV, "")
    return CLASSIC if str(raw or "").strip().lower() == CLASSIC else SHOW


# ---------------------------------------------------------------------------
# What makes a story theirs
# ---------------------------------------------------------------------------

@dataclass
class StoryHit:
    """One story of today's material and why it belongs to this listener."""

    slug: str
    show: str
    title: str
    chapter: Optional[ps.ShowChapter]
    reasons: List[str] = field(default_factory=list)
    weight: int = 0
    lead: bool = False
    snippet: str = ""
    #: Dec 15 2026: the member asked for less like this (proposal G).
    less: bool = False


def _title_tokens(title: str) -> frozenset:
    return ps.story_tokens(title)


def topic_matches(title: str, topics: Sequence[str]) -> List[str]:
    """The member's topics a story title carries — all of a one- or
    two-word topic's salient words, or two of a longer one's (the
    interest-pointer rule, engine.personal_stories.interest_highlights)."""
    toks = _title_tokens(title)
    out = []
    for t in topics or []:
        needles = ps.story_tokens(t)
        if not needles:
            continue
        need = len(needles) if len(needles) <= 2 else 2
        if len(needles & toks) >= need:
            out.append(t)
    return out


def profile_matches(title: str, profile: str) -> List[str]:
    toks = _title_tokens(title)
    return [k for k in ps.profile_keywords(profile) if k in toks]


def ticker_matches(title: str, tickers: Sequence[str],
                   quotes: Dict[str, dict]) -> List[str]:
    from engine.personal_edition import _mentions, quote_label

    out = []
    for sym in tickers or []:
        q = quotes.get(sym) or {}
        if _mentions(title, sym, q):
            out.append(quote_label(sym, q).split(",")[0] if q else sym)
    return out


_SNIPPET_STRIP_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)|https?://\S+|[*_#>`]")


def story_snippet(content: str, title: str, limit: int = 320) -> str:
    """The digest's own words right after a story's headline — what the
    model may say about it. Empty when the headline is not found (the
    title alone is then the only fact)."""
    if not content or not title:
        return ""
    want = ps._norm(title)[:40]
    lines = (content or "").splitlines()
    for i, raw in enumerate(lines):
        if want and want in ps._norm(raw):
            out: List[str] = []
            for nxt in lines[i + 1:]:
                s = nxt.strip()
                if not s:
                    if out:
                        break
                    continue
                if s.startswith("#") or re.match(r"(?i)^\**\s*source", s):
                    break
                out.append(_SNIPPET_STRIP_RE.sub(lambda m: m.group(1) or "", s))
                if sum(len(x) for x in out) >= limit:
                    break
            text = re.sub(r"\s+", " ", " ".join(out)).strip()
            return text[:limit].rsplit(" ", 1)[0] if len(text) > limit else text
    return ""


def _story_title(s: ps.SegmentStories, c: ps.ShowChapter) -> str:
    """A chapter's story in words: its title, or the episode's hook for a
    lead chapter whose title is a section label ("Top Story")."""
    return s.hook if (c.lead and c.kind != "headline" and s.hook) else c.title


def show_subject_tickers(titles: Sequence[str], tickers: Sequence[str],
                         quotes: Dict[str, dict]) -> set:
    """Stocks a show is ABOUT — named in at least half its stories (every
    Tesla Shorts Time story names Tesla). Following that stock is why they
    carry the show, not why one story is theirs."""
    out = set()
    if len(titles) < 2:
        return out
    for sym in tickers:
        n = sum(1 for t in titles if ticker_matches(t, [sym], quotes))
        if n * 2 >= len(titles):
            out.add(sym)
    return out


def _score_interests(hit: "StoryHit", title: str, spec, tickers: Sequence[str],
                     quotes: Dict[str, dict]) -> None:
    """Topic, stock and note reasons (the note only when nothing else
    matched: a lone word from it is the weakest evidence)."""
    for t in topic_matches(title, spec.topics):
        hit.reasons.append(f'their topic "{t}"')
        hit.weight += W_TOPIC
    for label in ticker_matches(title, tickers, quotes):
        hit.reasons.append(f"a stock they follow ({label})")
        hit.weight += W_TICKER
    if not hit.reasons:
        for k in profile_matches(title, spec.profile)[:1]:
            hit.reasons.append(f'what they told you about themselves ("{k}")')
            hit.weight += W_PROFILE


def vote_matches(title: str, votes: Sequence[Tuple[str, int]]) -> List[Tuple[str, int]]:
    """The member's votes whose story shares VOTE_MIN_SHARED salient words
    with ``title`` (a one-word overlap is a coincidence, not a likeness)."""
    toks = _title_tokens(title)
    out = []
    for voted, v in votes or []:
        if len(ps.story_tokens(voted) & toks) >= VOTE_MIN_SHARED:
            out.append((voted, v))
    return out


def _score_votes(hit: "StoryHit", title: str, spec) -> None:
    """One vote decides (the newest that matches): more like it adds
    W_MORE, less like it W_LESS. A story they asked for less of is never
    in the rundown; the length budget trims it first."""
    matched = vote_matches(title, getattr(spec, "story_votes", None) or [])
    if not matched:
        return
    voted, v = matched[0]
    if v > 0:
        hit.reasons.append(f'they asked for more stories like "{voted}"')
        hit.weight += W_MORE
    else:
        hit.weight += W_LESS
        hit.less = True


def _past_texts(past_rows: Sequence[dict], target_date) -> List[Tuple[str, str, str]]:
    rows = ps._past_rows(past_rows, target_date)
    return [(str(r["date"]), show, t) for r in rows for show, t in ps._row_texts(r)]


def listener_hits(stories: Sequence[ps.SegmentStories], spec, *,
                  quotes: Optional[Dict[str, dict]] = None,
                  past_rows: Sequence[dict] = (),
                  target_date=None,
                  repeats: Sequence[ps.Repeat] = (),
                  contents: Optional[Dict[str, str]] = None,
                  spans: Optional[Dict[str, Sequence[Tuple[float, float]]]] = None,
                  include_less: bool = False,
                  ) -> List[StoryHit]:
    """Every body chapter of today's segments with the reasons it is this
    listener's, plus each segment's lead story (weight W_LEAD when nothing
    else makes it theirs). Counted from their settings and their own
    edition history — nothing guessed. A trimmed chapter is never a hit."""
    from engine.personal_edition import member_tickers

    quotes = quotes or {}
    contents = contents or {}
    spans = spans or {}
    tickers = [t for t in member_tickers(spec) if t in quotes] if (
        spec.tickers or "markets" in spec.effective_addons()) else []
    past = _past_texts(past_rows, target_date) if target_date else []
    matcher = ps.StoryMatcher([t for s in stories for t in s.texts()]
                              + [p[2] for p in past])
    out: List[StoryHit] = []
    for s in stories:
        body = [c for c in s.body_chapters()
                if not ps.chapter_trimmed(c, spans.get(s.slug) or [])]
        titles = [_story_title(s, c) for c in body]
        own = show_subject_tickers(titles, tickers, quotes)
        for c, title in zip(body, titles):
            hit = StoryHit(s.slug, s.show_name, title, c, lead=c.lead)
            _score_interests(hit, title, spec, [t for t in tickers if t not in own], quotes)
            for date, show, text in past:
                if matcher.same(title, text):
                    hit.reasons.append(
                        f"their edition {ps._when(date, target_date)} carried this "
                        f"story, in {show} — today is the update")
                    hit.weight += W_MEMORY
                    break
            for r in repeats:
                if r.later == s.slug and (r.chapter is c or matcher.same(r.later_text, title)):
                    hit.reasons.append(f"{r.earlier_show} told this story earlier "
                                       "in their edition — this show adds to it")
                    hit.weight += W_REPEAT
                    break
            _score_votes(hit, title, spec)
            if hit.less:
                # Proposal G: never their story, whatever else matched. Only
                # the length budget asks for these (story_scores).
                if include_less:
                    out.append(hit)
                continue
            if c.lead and not hit.reasons:
                hit.reasons.append(f"it leads {s.show_name} today")
                hit.weight = W_LEAD
            if hit.weight:
                hit.snippet = story_snippet(contents.get(s.slug, ""), title)
                out.append(hit)
    return out


def story_scores(stories: Sequence[ps.SegmentStories], spec, **kw
                 ) -> Dict[Tuple[str, str], int]:
    """Dec 15 2026 (proposal F): how much each body chapter is this
    listener's, keyed ``(slug, chapter title)`` — the rundown's weights,
    with "less like this" stories negative and stories with no reason
    absent (0). The length budget trims the lowest first."""
    out: Dict[Tuple[str, str], int] = {}
    for h in listener_hits(stories, spec, include_less=True, **kw):
        if h.chapter is not None:
            out[(h.slug, h.chapter.title)] = h.weight
    return out


# ---------------------------------------------------------------------------
# The rundown
# ---------------------------------------------------------------------------

@dataclass
class RundownItem:
    id: str
    hit: StoryHit


def plan_rundown(hits: Sequence[StoryHit], order: Sequence[str],
                 limit: int = MAX_RUNDOWN) -> List[RundownItem]:
    """The listener's front page: their own stories first (heaviest
    reason), then lead stories to fill it, at most two per show, in the
    order they play. ``order`` is the lineup (slugs)."""
    rank = {slug: i for i, slug in enumerate(order)}
    pool = sorted(hits, key=lambda h: (-h.weight, rank.get(h.slug, 99),
                                       h.chapter.start if h.chapter else 0.0))
    chosen: List[StoryHit] = []
    per_show: Dict[str, int] = {}
    seen_reasons: set = set()
    deferred: List[StoryHit] = []
    for h in pool:
        if per_show.get(h.slug, 0) >= 2:
            continue
        if h.weight <= W_LEAD and per_show.get(h.slug):
            continue
        # Variety: a story whose every reason is already on the page (a
        # third Nvidia story) waits until nothing new is left.
        if h.weight > W_LEAD and set(h.reasons) <= seen_reasons:
            deferred.append(h)
            continue
        chosen.append(h)
        seen_reasons.update(h.reasons)
        per_show[h.slug] = per_show.get(h.slug, 0) + 1
        if len(chosen) >= limit:
            break
    for h in deferred:
        if len(chosen) >= limit:
            break
        if per_show.get(h.slug, 0) < 2:
            chosen.append(h)
            per_show[h.slug] = per_show.get(h.slug, 0) + 1
    chosen.sort(key=lambda h: (rank.get(h.slug, 99),
                               h.chapter.start if h.chapter else 0.0))
    return [RundownItem(f"R{i}", h) for i, h in enumerate(chosen, 1)]


_WHERE_FORMS = (
    "That's in {show}, about {m} minutes in.",
    "{show} has it, around the {m}-minute mark.",
    "You'll find it in {show}, roughly {m} minutes in.",
)


def where_sentence(show: str, seconds: float, k: int, first: bool = False) -> str:
    """When a rundown story plays, from the real splice — fixed copy, never
    the model's. The first show's lead is "first up"."""
    if first or seconds < 90:
        return f"That's {show}, first up."
    m = max(2, int(round(seconds / 60.0)))
    return _WHERE_FORMS[k % len(_WHERE_FORMS)].format(show=show, m=m)


def rundown_text(items: Sequence[RundownItem], lines: Dict[str, str],
                 times: Dict[str, float], first_slug: str,
                 question: Optional[dict] = None) -> str:
    """The rundown piece: each kept line + where it plays, then today's
    question. Items the model wrote no usable line for are left out."""
    parts: List[str] = []
    k = 0
    for it in items:
        line = lines.get(it.id)
        if not line or it.id not in times:
            continue
        first = it.hit.slug == first_slug and it.hit.lead
        parts.append(f"{line} {where_sentence(it.hit.show, times[it.id], k, first)}")
        k += 1
    if question:
        parts.append(f"And today's question: {question['ask']} Listen for it.")
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Mira inside the shows
# ---------------------------------------------------------------------------

@dataclass
class AsideSlot:
    id: str
    hit: StoryHit
    at: float            # insertion point on the segment's (trimmed) timeline


def insertion_point(stories: ps.SegmentStories, chapter: ps.ShowChapter,
                    silences: Sequence[Tuple[float, float]] = ()) -> Optional[float]:
    """Where Mira may cut in before *chapter*: the middle of a measured
    pause (or the story-break word gap) within SNAP_TOLERANCE_SECONDS of
    the chapter's start, between two sentences — else None."""
    pauses = ps.cut_pauses(silences, stories.transcript)
    t = ps.snap_to_silence(chapter.start, pauses)
    if t is None or not ps.at_sentence_boundary(t, stories.transcript):
        return None
    return t


def plan_asides(hits: Sequence[StoryHit], stories: Sequence[ps.SegmentStories],
                silences: Optional[Dict[str, Sequence[Tuple[float, float]]]] = None,
                spans: Optional[Dict[str, Sequence[Tuple[float, float]]]] = None,
                limit: int = MAX_ASIDES) -> List[AsideSlot]:
    """At most one aside per show, *limit* per edition, heaviest reason
    first, only before a story that is theirs for a reason other than
    leading a show, and only at a clean pause inside the show."""
    by_slug = {s.slug: s for s in stories}
    silences = silences or {}
    spans = spans or {}
    pool = sorted((h for h in hits if h.weight > W_LEAD and not h.lead
                   and h.chapter is not None),
                  key=lambda h: -h.weight)
    out: List[AsideSlot] = []
    used = set()
    for h in pool:
        if h.slug in used or h.slug not in by_slug:
            continue
        st = by_slug[h.slug]
        t = insertion_point(st, h.chapter, silences.get(h.slug) or ())
        if t is None:
            continue
        removed = spans.get(h.slug) or []
        mapped = ps.remap_time(t, removed)
        if mapped is None:
            continue
        length = st.duration - sum(b - a for a, b in removed) if st.duration else 0.0
        if mapped < ASIDE_MIN_INTO_SEGMENT:
            continue
        if length and mapped > length - ASIDE_MIN_BEFORE_END:
            continue
        out.append(AsideSlot("", h, round(mapped, 3)))
        used.add(h.slug)
        if len(out) >= limit:
            break
    for i, a in enumerate(out, 1):
        a.id = f"A{i}"
    return out


def split_points_cmds(src, parts_dir, points: Sequence[float], duration: float,
                      stem: str) -> List[Tuple[list, object]]:
    """One ffmpeg command per stretch of *src* between the insertion
    points, with JOIN_FADE_SECONDS fades at every internal edge (the
    points sit in pauses; the fade keeps a theme bed from clicking)."""
    from pathlib import Path

    from engine.daily_edition import PIECE_SUFFIX, SEGMENT_ENCODE_ARGS

    f = ps.JOIN_FADE_SECONDS
    edges = [0.0] + sorted(points) + [duration]
    out = []
    for i in range(len(edges) - 1):
        a, b = edges[i], edges[i + 1]
        chain = f"atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS"
        if i > 0:
            chain += f",afade=t=in:d={f}"
        if i < len(edges) - 2:
            chain += f",afade=t=out:st={max(0.0, b - a - f):.3f}:d={f}"
        dest = Path(parts_dir) / f"{stem}.part{i}{PIECE_SUFFIX}"
        out.append((["ffmpeg", "-y", "-i", str(src), "-af", chain]
                    + SEGMENT_ENCODE_ARGS + [str(dest)], dest))
    return out


def shift_time(t: float, inserts: Sequence[Tuple[float, float]], *,
               own_tolerance: float = ps.SNAP_TOLERANCE_SECONDS) -> float:
    """Segment time → time on the segment with Mira's asides spliced in.
    *inserts* are ``(point, seconds)``. An insert within *own_tolerance*
    AFTER a chapter start... is that chapter's own aside: the chapter then
    begins where the aside does (the aside introduces its story)."""
    shift = 0.0
    for p, d in sorted(inserts):
        if p < t - own_tolerance:
            shift += d
        elif abs(p - t) <= own_tolerance:
            return round(p + shift, 3)
    return round(t + shift, 3)


def shift_transcript(transcript: Optional[dict],
                     inserts: Sequence[Tuple[float, float, str]]) -> Optional[dict]:
    """The show's transcript on the timeline with asides spliced in, plus
    one Mira cue per aside (*inserts* are ``(point, seconds, text)``)."""
    if not inserts:
        return transcript
    segs = []
    for s in (transcript or {}).get("segments") or []:
        try:
            start, end = float(s["start"]), float(s["end"])
        except (KeyError, TypeError, ValueError):
            continue
        shift = sum(d for p, d, _t in inserts if p <= start + 0.05)
        row = dict(s)
        row["start"], row["end"] = round(start + shift, 3), round(end + shift, 3)
        row.pop("words", None)
        segs.append(row)
    for p, d, text in inserts:
        before = sum(dd for pp, dd, _t in inserts if pp < p)
        segs.append({"start": round(p + before, 3), "end": round(p + before + d, 3),
                     "text": text, "_speaker": "Mira"})
    segs.sort(key=lambda r: r["start"])
    out = dict(transcript or {})
    out["segments"] = segs
    return out


# ---------------------------------------------------------------------------
# Elsewhere on Nerra
# ---------------------------------------------------------------------------

@dataclass
class ElsewherePick:
    hit: StoryHit
    span: Tuple[float, float]
    matched: bool        # False = the daily rotation, nothing matched


def extract_span(stories: ps.SegmentStories, chapter: ps.ShowChapter,
                 silences: Sequence[Tuple[float, float]] = ()) -> Optional[Tuple[float, float]]:
    """The clean [start, end] of one whole story chapter to play on its
    own, or None: never furniture, never the segment's last chapter (it
    carries the sign-off), never a members-only episode, both edges at a
    pause between sentences, and the transcript must show the chapter is
    that one story start to finish."""
    if stories.private or chapter.kind == "furniture":
        return None
    if stories.chapters and chapter is stories.chapters[-1]:
        return None
    pauses = ps.cut_pauses(silences, stories.transcript)
    a = ps.snap_to_silence(chapter.start, pauses)
    b = ps.snap_to_silence(chapter.end, pauses)
    if a is None or b is None:
        return None
    if not (ELSEWHERE_MIN_SECONDS <= b - a <= ELSEWHERE_MAX_SECONDS):
        return None
    if not (ps.at_sentence_boundary(a, stories.transcript)
            and ps.at_sentence_boundary(b, stories.transcript)):
        return None
    ok, _why = ps.chapter_is_one_story(stories, chapter, a, b)
    return (a, b) if ok else None


def pick_elsewhere(others: Sequence[ps.SegmentStories], today: Sequence[ps.SegmentStories],
                   spec, *, quotes: Optional[Dict[str, dict]] = None,
                   day_ordinal: int = 0,
                   silences: Optional[Dict[str, Sequence[Tuple[float, float]]]] = None,
                   contents: Optional[Dict[str, str]] = None) -> Optional[ElsewherePick]:
    """One story from a show outside the lineup. A match on the member's
    topics, stocks or note wins; else the lead story of a show they do not
    carry, rotating by *day_ordinal*. Never a story their lineup tells
    today, never a chapter that fails :func:`extract_span`."""
    from engine.personal_edition import member_tickers

    quotes = quotes or {}
    silences = silences or {}
    contents = contents or {}
    tickers = [t for t in member_tickers(spec) if t in quotes] if (
        spec.tickers or "markets" in spec.effective_addons()) else []
    told = [t for s in today for t in s.texts()]
    matcher = ps.StoryMatcher(told + [t for s in others for t in s.texts()])

    def fresh(title: str) -> bool:
        return not any(matcher.same(title, t) for t in told)

    best: Optional[Tuple[int, ElsewherePick]] = None
    for s in others:
        body = s.body_chapters()
        titles = [_story_title(s, c) for c in body]
        own = show_subject_tickers(titles, tickers, quotes)
        for c, title in zip(body, titles):
            hit = StoryHit(s.slug, s.show_name, title, c, lead=c.lead)
            _score_interests(hit, title, spec, [t for t in tickers if t not in own], quotes)
            if not hit.weight or (best and best[0] >= hit.weight) or not fresh(title):
                continue
            span = extract_span(s, c, silences.get(s.slug) or ())
            if span is None:
                continue
            hit.snippet = story_snippet(contents.get(s.slug, ""), title)
            best = (hit.weight, ElsewherePick(hit, span, True))
    if best:
        return best[1]
    # Nothing of theirs outside the lineup: a whole story from a show they
    # do not carry, rotating daily — the first one that extracts cleanly
    # (a lead chapter rarely does: it opens on the cold open, no pause).
    public = [s for s in others if not s.private and s.body_chapters()]
    if not public:
        return None
    start = day_ordinal % len(public)
    for k in range(len(public)):
        s = public[(start + k) % len(public)]
        for c in s.body_chapters():
            title = _story_title(s, c)
            if not fresh(title):
                continue
            span = extract_span(s, c, silences.get(s.slug) or ())
            if span is None:
                continue
            hit = StoryHit(s.slug, s.show_name, title, c,
                           [f"a story from {s.show_name}, a show not in their "
                            "lineup — a taste of it"],
                           W_LEAD, c.lead, story_snippet(contents.get(s.slug, ""), title))
            return ElsewherePick(hit, span, False)
    return None


def elsewhere_clip_cmd(src, out_path, span: Tuple[float, float]) -> List[str]:
    """The extracted story, short fades at both edges (they sit in pauses)."""
    from engine.daily_edition import SEGMENT_ENCODE_ARGS

    a, b = span
    f = ps.JOIN_FADE_SECONDS
    chain = (f"atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,"
             f"afade=t=in:d={f},afade=t=out:st={max(0.0, b - a - f):.3f}:d={f}")
    return (["ffmpeg", "-y", "-i", str(src), "-af", chain]
            + SEGMENT_ENCODE_ARGS + [str(out_path)])


def clip_transcript(transcript: Optional[dict], span: Tuple[float, float]) -> Optional[dict]:
    """The extracted story's own cues, on the clip's timeline."""
    if not transcript:
        return None
    a, b = span
    segs = []
    for s in transcript.get("segments") or []:
        try:
            start, end = float(s["start"]), float(s["end"])
        except (KeyError, TypeError, ValueError):
            continue
        mid = (start + end) / 2
        if a <= mid <= b:
            row = dict(s)
            row["start"], row["end"] = round(max(0.0, start - a), 3), round(min(b, end) - a, 3)
            row.pop("words", None)
            segs.append(row)
    out = dict(transcript)
    out["segments"] = segs
    return out


def elsewhere_chapter_title(pick: ElsewherePick) -> str:
    from engine.titles import HEADLINE_CHAPTER_TITLE_MAX, clip_words

    return clip_words(f"Elsewhere on Nerra: {pick.hit.show}", HEADLINE_CHAPTER_TITLE_MAX)


# ---------------------------------------------------------------------------
# The prompt block and the reply
# ---------------------------------------------------------------------------

def _why(h: StoryHit) -> str:
    return "; ".join(h.reasons) or "—"


def show_prompt_block(rundown: Sequence[RundownItem], asides: Sequence[AsideSlot],
                      elsewhere: Optional[ElsewherePick], segment_count: int) -> str:
    """The links prompt's extra block in the show format: the planned
    stories, each with WHY it is this listener's (counted) and the
    digest's own words for it (the only facts allowed). Shape-only
    guidance: no example sentence (de-seed by shape)."""
    lines = [
        "",
        "",
        "THIS EDITION IS A FULL PERSONAL SHOW. Everything above still applies. "
        "In this format the intro does NOT land on the first show's detail and "
        "runs 60-110 words — your rundown follows it. Add these keys to the SAME "
        "JSON object:",
    ]
    if rundown:
        lines.append(
            '\n"rundown": an object with one entry per story below, keyed by its id '
            '(R1, R2 ...). Each is ONE sentence of 10-28 words that names the story '
            "in plain spoken words and says, briefly, why it is theirs. Facts only "
            "from the story's title and words given here. Never say which show it is "
            "in or when it plays: that is added after your sentence. Never open two "
            "entries with the same word.")
        for it in rundown:
            h = it.hit
            lines.append(f'{it.id}. {h.show} — "{h.title}"\n   Why it is theirs: {_why(h)}'
                         + (f"\n   The episode's words: {h.snippet}" if h.snippet else ""))
    if asides:
        lines.append(
            '\n"asides": an object keyed A1, A2 ... — Mira cuts into the show for a '
            "moment, at the pause just before this story starts. One or two "
            "sentences, 8-28 words: tell them the next story is theirs and why, the "
            "way a friend leans over. Never summarise the story (the show tells it "
            "next), never use their name, never mention the rundown.")
        for a in asides:
            h = a.hit
            lines.append(f'{a.id}. Inside {h.show}, before "{h.title}"\n   Why it is '
                         f"theirs: {_why(h)}")
    if elsewhere:
        h = elsewhere.hit
        lines.append(
            '\n"elsewhere": ONE string, 25-55 words — after their last show, you play '
            "one story from a show they do NOT carry. Name the show, say why you "
            "picked it for them, and hand over to it. Never summarise the story; it "
            "plays next in that show's own voice.")
        lines.append(f'E1. From {h.show}: "{h.title}"\n   Why you picked it: {_why(h)}'
                     + (f"\n   The episode's words: {h.snippet}" if h.snippet else ""))
    if segment_count >= 2:
        lines.append(
            '\n"question": {"ask": "...", "answer": "...", "show": N} — today\'s '
            "question, asked at the end of the rundown and answered right after "
            "show N. Pick a fact that is stated plainly in show N's material above "
            f"(N is 2 to {segment_count}): ask is ONE question of 8-28 words ending in "
            "a question mark that does not give the answer away; answer is ONE "
            "sentence of 6-30 words stating that fact. Curious, never a trick; "
            "never a number that is not in the material.")
    lines.append(
        "\nRules for these keys: the HARD RULES above apply to every word; never "
        "invent a fact; plain spoken prose only.")
    return "\n".join(lines)


def _words_ok(text: str, bounds: Tuple[int, int]) -> bool:
    n = len(text.split())
    return bounds[0] <= n <= bounds[1]


def parse_show_reply(text: str, rundown: Sequence[RundownItem],
                     asides: Sequence[AsideSlot], elsewhere: Optional[ElsewherePick],
                     segments: Sequence, contents: Optional[Dict[str, str]] = None,
                     ) -> dict:
    """The show-format keys of the links reply, each validated on its own:
    a missing or malformed piece is dropped (never filled), the rest
    stands. Returns {"rundown": {id: line}, "asides": {id: text},
    "elsewhere": str, "question": dict | None}."""
    from engine.daily_edition import sanitize_spoken

    out = {"rundown": {}, "asides": {}, "elsewhere": "", "question": None}
    m = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not m:
        return out
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return out
    if not isinstance(data, dict):
        return out

    def clean(v) -> str:
        s = sanitize_spoken(str(v or ""))
        return "" if ("http" in s.lower() or "{" in s) else s

    raw = data.get("rundown")
    if isinstance(raw, list):   # tolerate [{"id","line"}] or a bare list
        raw = {str(r.get("id")): r.get("line") for r in raw if isinstance(r, dict)} \
            if all(isinstance(r, dict) for r in raw) else \
            {it.id: r for it, r in zip(rundown, raw)}
    if isinstance(raw, dict):
        for it in rundown:
            line = clean(raw.get(it.id))
            if line and _words_ok(line, RUNDOWN_LINE_WORDS):
                out["rundown"][it.id] = line
    raw = data.get("asides")
    if isinstance(raw, dict):
        for a in asides:
            line = clean(raw.get(a.id))
            if line and _words_ok(line, ASIDE_WORDS):
                out["asides"][a.id] = line
    if elsewhere:
        line = clean(data.get("elsewhere"))
        if line and _words_ok(line, ELSEWHERE_WORDS):
            out["elsewhere"] = line
    q = data.get("question")
    if isinstance(q, dict):
        ask, answer = clean(q.get("ask")), clean(q.get("answer"))
        try:
            n = int(q.get("show"))
        except (TypeError, ValueError):
            n = 0
        contents = contents or {}
        if (ask.endswith("?") and _words_ok(ask, QUESTION_ASK_WORDS)
                and _words_ok(answer, QUESTION_ANSWER_WORDS)
                and 2 <= n <= len(segments)):
            seg = segments[n - 1]
            body = ps.story_tokens(contents.get(seg.slug) or seg.content or "")
            shared = ps.story_tokens(answer) & body
            if len(shared) >= QUESTION_MIN_SHARED:
                out["question"] = {"ask": ask, "answer": answer, "show": n,
                                   "slug": seg.slug, "show_name": seg.show_name}
            else:
                logger.info("today's question dropped: its answer is not in "
                            "show %d's text", n)
    return out


def answer_sentence(question: dict) -> str:
    """Fixed copy around the model's answer (code, not a prompt specimen)."""
    return f"The answer to today's question: {question['answer']}"


__all__ = [
    "CLASSIC",
    "FORMAT_ENV",
    "SHOW",
    "AsideSlot",
    "ElsewherePick",
    "RundownItem",
    "StoryHit",
    "answer_sentence",
    "clip_transcript",
    "edition_format",
    "elsewhere_chapter_title",
    "elsewhere_clip_cmd",
    "extract_span",
    "insertion_point",
    "listener_hits",
    "parse_show_reply",
    "pick_elsewhere",
    "plan_asides",
    "plan_rundown",
    "rundown_text",
    "shift_time",
    "shift_transcript",
    "show_prompt_block",
    "split_points_cmds",
    "story_snippet",
    "where_sentence",
]
