"""Weekly-summary segment synthesis.

Sunday episodes used to short-circuit into a FULL weekly-recap episode
(the news fetch + daily digest were skipped and the whole show became a
"week in review"). That mode was retired in July 2026: Sunday is now a
normal daily episode that simply includes ONE short "week in review"
*segment*. This module builds that compact segment.

When a daily show ticks on a Sunday with ``weekly_summary_segment: true``
in its YAML, the runner generates the ordinary daily digest AND asks this
module for a small host-instruction block summarising the past 7 days of
that show's episodes (pulled from the content lake). That block is appended
to the *podcast-only* copy of the digest (never the published digest), so
the host weaves a brief weekly recap into the episode without any of the
instruction text leaking into the blog / RSS / newsletter.

Returning ``None`` (content lake unavailable, or fewer than two episodes in
the trailing week) is the clean no-op: the runner ships a plain daily
episode with no weekly-summary segment.
"""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Optional

logger = logging.getLogger(__name__)


# Patterns that must not survive into the weekly-summary segment. These come
# from the source daily digests (a "Read more (sources)" line, raw or markdown
# links, a real-time stock-price header) and would read as garbage aloud.
_HTML_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:[^)]+)\)")
_BARE_URL_RE = re.compile(r"https?://\S+")
_READ_MORE_RE = re.compile(r"(?im)^\s*(?:\*+\s*)?read more.*$")
_PRICE_HDR_RE = re.compile(
    r"(?im)^\s*\*{0,2}\s*(?:REAL-?TIME\s+)?TSLA(?:\s+today)?\b.*$"
)


def _sanitize_recap_body(text: str, keep_links: bool = True) -> str:
    """Clean a per-episode hook/body of residue that reads badly aloud.

    Raw HTML anchors, "Read more" lines, stock-price headers, and bare URLs
    read as garbage and are removed. Markdown links (``[label](url)``) are
    kept by default; pass ``keep_links=False`` for plain-text contexts (e.g. a
    story-title line) so ``[Google News](url)`` collapses to ``Google News``.
    """
    if not text:
        return text
    # Protect markdown links from the bare-URL strip (their URLs would match).
    stash: dict[str, str] = {}

    def _hide(m):
        key = f"\0L{len(stash)}\0"
        stash[key] = m.group(0)
        return key

    if keep_links:
        text = _MD_LINK_RE.sub(_hide, text)
    else:
        text = _MD_LINK_RE.sub(r"\1", text)  # [Google News](url) -> Google News
    text = _HTML_TAG_RE.sub("", text)        # drop <a ...>, </a>, etc.
    text = _READ_MORE_RE.sub("", text)       # drop "Read more (sources): ..."
    text = _PRICE_HDR_RE.sub("", text)       # drop "REAL-TIME TSLA price:" lines
    text = _BARE_URL_RE.sub("", text)        # drop any leftover bare URLs
    for key, val in stash.items():           # restore protected markdown links
        text = text.replace(key, val)
    # Collapse the blank lines the removals leave behind.
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


# Dec 8 2026 (fact-check of the Dec 6 Sunday slate): the segment used to
# hand the model one line per episode, "- Ep N (YYYY-MM-DD): <hook>". With
# only a bare date the model computed day words from the episode date (a
# Friday announcement that led Saturday's episode aired as "yesterday" on
# Vancouver Ep075); with only the hook it fused two stories that shared an
# agency and a number into one (two CFTC rulemakings, Prediction Markets
# Ep075), re-aired hook upgrades the items never carried and that later days
# overturned (Tesla Ep687), aired a mid-November milestone as this week's
# (Fascinating Frontiers Ep275), and grouped unrelated hooks under "threads
# that kept returning" because the only grouping signal was a shared entity
# NAME. Each day is now labelled with its weekday, date and distance from
# today, carries its own item headlines and first sentences (from the
# digest the lake already stores; no model call), marks a story the show
# told before the window, and the recurring-threads line names STORIES told
# on two or more days. The entity-name line survives only as the fallback
# when no day yields items, and it says a shared name is not a thread.
RECAP_ITEMS_PER_DAY = 5
RECAP_SENTENCE_MAX = 300
RECAP_PRIOR_DAYS = 21
RECAP_RETURNING_MAX = 4

_ITEM_NUM_RE = re.compile(r"^\s*\d+[.)]\s*")
_ITEM_BOLD_HEAD_RE = re.compile(r"^\s*\*\*.+?\*\*:?")
_ITEM_OUTLET_INLINE_RE = re.compile(r"^\s*[\u2014\u2013-]\s*[^:\n]{1,60}:\s+")
_SOURCE_TAIL_RE = re.compile(r"(?is)\bSources?(?:\s*\([^)]*\))?:\s.*$")
_ABBREV_END_RE = re.compile(
    r"(?:\b[A-Z]\.|\b(?:U\.S|U\.K|U\.N|E\.U|St|Dr|Mr|Ms|Mrs|No|Inc|Jr|Sr|vs|Co|"
    r"Corp|Ltd|Gen|Gov|Sen|Rep|Lt|Col|Sgt|Prof|approx|est)\.)$"
)
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"\u201c])")


def _day_label(ep_date: str, today: date) -> str:
    """``Friday 2026-12-04, 2 days before today`` — the weekday, the date and
    the distance from the Sunday the segment airs on. An unparseable date is
    passed through as given."""
    try:
        d = date.fromisoformat((ep_date or "")[:10])
    except ValueError:
        return ep_date or "undated"
    n = (today - d).days
    if n == 0:
        rel = "today"
    elif n == 1:
        rel = "1 day before today"
    elif n > 1:
        rel = f"{n} days before today"
    else:
        rel = f"{-n} days after today"
    return f"{d:%A} {d.isoformat()}, {rel}"


def _first_sentence(item) -> str:
    """The item's first prose sentence, with the bold headline, the outlet
    credit, links and the Source tail removed. Empty for a headline-only
    item."""
    body = item.body or ""
    body = _ITEM_NUM_RE.sub("", body, count=1)
    body = _ITEM_BOLD_HEAD_RE.sub("", body, count=1)
    # The outlet credit after the headline: alone on the headline's line
    # with the prose below it, or "— Outlet: sentence" on one line.
    first, nl, rest = body.partition("\n")
    if (nl and first.strip() and len(first.split()) <= 8
            and not first.rstrip().endswith((".", "!", "?"))):
        body = rest
    elif _ITEM_OUTLET_INLINE_RE.match(body):
        body = _ITEM_OUTLET_INLINE_RE.sub("", body, count=1)
    body = _sanitize_recap_body(body, keep_links=False)
    body = _SOURCE_TAIL_RE.sub("", body)
    body = re.sub(r"\s+", " ", body).strip()
    if not body:
        return ""
    title = re.sub(r"\s+", " ", (item.title or "")).strip().rstrip(".").lower()
    sentence = ""
    for part in _SENT_SPLIT_RE.split(body):
        part = part.strip()
        if not part:
            continue
        if not sentence and part.rstrip(".").lower() == title:
            continue  # a section story whose title IS its first sentence
        sentence = (sentence + " " + part).strip()
        # An abbreviation or an initial is not a sentence end; a fragment
        # shorter than a clause is not a sentence either.
        if len(sentence) >= 60 and not _ABBREV_END_RE.search(sentence):
            break
    from engine.titles import clip_words
    return clip_words(sentence, RECAP_SENTENCE_MAX)


def _episode_items(ep: dict) -> list:
    """The stories the episode's digest told (``engine.aired_items``), or []."""
    digest = ep.get("digest_md") or ""
    if not digest.strip():
        return []
    try:
        from engine.aired_items import extract_aired_items
        return [it for it in extract_aired_items(digest) if (it.title or "").strip()]
    except Exception as exc:  # noqa: BLE001 — the segment never costs an episode
        logger.warning("weekly_summary: item extraction failed (%s)", exc)
        return []


def _tokens(item) -> frozenset:
    try:
        from engine.story_catalog import item_tokens
        return item_tokens(item.title, item.body)
    except Exception:  # noqa: BLE001
        return frozenset()


def _same_story(a: frozenset, b: frozenset) -> bool:
    """The story catalog's own overlap thresholds: enough shared salient
    tokens, and most of the smaller set."""
    from engine.story_catalog import MIN_FRACTION, MIN_OVERLAP
    if not a or not b:
        return False
    shared = len(a & b)
    return shared >= MIN_OVERLAP and shared / min(len(a), len(b)) >= MIN_FRACTION


def _prior_story_tokens(query, show_slug: str, start: date) -> list:
    """``(date, tokens)`` for every item the show told in the
    ``RECAP_PRIOR_DAYS`` before the window — so a story it already told is
    never re-aired as this week's news."""
    lo = (start - timedelta(days=RECAP_PRIOR_DAYS)).isoformat()
    hi = (start - timedelta(days=1)).isoformat()
    try:
        prior = query(show_slug, lo, hi) or []
    except Exception as exc:  # noqa: BLE001
        logger.info("weekly_summary: prior-window query failed (%s)", exc)
        return []
    out = []
    for ep in prior:
        d = (ep.get("date") or "")[:10]
        if not d or d >= start.isoformat():
            continue
        for it in _episode_items(ep):
            toks = _tokens(it)
            if toks:
                out.append((d, toks))
    return out


def build_weekly_summary_segment(
    show_slug: str,
    show_name: str,
    week_ending: date,
) -> Optional[str]:
    """Build a COMPACT weekly-summary segment for a Sunday episode.

    Unlike the retired full weekly-recap mode (which replaced the entire
    Sunday episode), this returns a short host-instruction block that the
    runner appends to the *podcast-only* copy of the daily digest so the host
    weaves ONE brief "week in review" segment into an otherwise-normal daily
    episode.

    Returns ``None`` when the content lake is unavailable or has fewer than
    two episodes in the trailing 7-day window (no meaningful week to
    summarise) — the runner then ships a plain daily episode with no segment.
    """
    try:
        from engine.content_lake import query_show_range
    except Exception as exc:  # pragma: no cover — content lake optional in tests
        logger.warning(
            "weekly_summary: content lake unavailable (%s) — no segment", exc,
        )
        return None

    start_date = (week_ending - timedelta(days=6)).isoformat()
    end_date = week_ending.isoformat()

    try:
        episodes = query_show_range(show_slug, start_date, end_date) or []
    except Exception as exc:  # pragma: no cover
        logger.warning("weekly_summary: query_show_range failed (%s)", exc)
        return None

    if len(episodes) < 2:
        logger.info(
            "weekly_summary: only %d episode(s) in window for %s — no segment",
            len(episodes), show_slug,
        )
        return None

    # Sort by date ascending so the highlights read chronologically.
    episodes = sorted(
        episodes,
        key=lambda ep: (ep.get("date") or "", ep.get("episode_num") or 0),
    )

    # Each day's own material: the label (weekday, date, distance from
    # today), the hook as that day's compressed lead, and the headline plus
    # first sentence of each story the digest told — so two stories that
    # share an agency or a number stay two stories, and a preview stays a
    # preview unless a later day carries its outcome.
    prior = _prior_story_tokens(query_show_range, show_slug, week_ending - timedelta(days=6))
    days: list[dict] = []
    for ep in episodes:
        ep_hook = _sanitize_recap_body((ep.get("hook") or "").strip(), keep_links=False)
        items = _episode_items(ep)[:RECAP_ITEMS_PER_DAY]
        if not ep_hook and not items:
            continue
        days.append({
            "num": ep.get("episode_num") or "?",
            "date": (ep.get("date") or "")[:10],
            "label": _day_label(ep.get("date") or "", week_ending),
            "hook": ep_hook,
            "items": [(it, _tokens(it)) for it in items],
        })
    days = days[-7:]
    if not days:
        return None
    have_items = any(d["items"] for d in days)

    # A story counts as returning only when the SAME story (the story
    # catalog's token overlap) was told on two or more different days.
    returning: list[str] = []
    if have_items:
        groups: list[dict] = []
        for d in days:
            for it, toks in d["items"]:
                if not toks:
                    continue
                for g in groups:
                    if any(_same_story(toks, t) for t in g["tokens"]):
                        g["tokens"].append(toks)
                        g["days"].append(d["label"].split(",")[0])
                        break
                else:
                    groups.append({"title": _sanitize_recap_body(it.title, keep_links=False).rstrip(" .:"),
                                   "tokens": [toks], "days": [d["label"].split(",")[0]]})
        for g in groups:
            seen = list(dict.fromkeys(g["days"]))
            if len(seen) >= 2:
                returning.append(f"{g['title']} (told {', '.join(seen)})")
        returning = returning[:RECAP_RETURNING_MAX]

    blocks: list[str] = []
    for d in days:
        lines_ = [f"{d['label']} (Ep {d['num']}):"]
        if d["hook"]:
            lines_.append(f"- That day's one-line hook (a compression of its lead): {d['hook']}")
        for it, toks in d["items"]:
            title = _sanitize_recap_body(it.title, keep_links=False).rstrip(" .:")
            sentence = _first_sentence(it)
            line = f"- Story: {title}" + (f": {sentence}" if sentence else " (headline only)")
            earlier = sorted(pd for pd, pt in prior if _same_story(toks, pt))
            if earlier:
                line += (f" [already told by this show on {_day_label(earlier[0], week_ending)}"
                         " — before this week]")
            lines_.append(line)
        blocks.append("\n".join(lines_))

    # Deterministic grounding for the fallback only (no day yielded items):
    # a name covered on several days. A name is not a story.
    recurring_threads: list[str] = []
    if not have_items:
        from collections import Counter
        _ent_days: Counter = Counter()
        for ep in episodes:
            ents = ep.get("entities") or []
            if isinstance(ents, list):
                for ent in {str(e).strip() for e in ents if str(e).strip()}:
                    _ent_days[ent] += 1
        recurring_threads = [ent for ent, n in _ent_days.most_common() if n >= 2][:4]

    # Oct 4 2026: the instruction used to offer "a brief beat just after the
    # intro" as one of two spots. That contradicts the cold-open rule (the
    # body opens on the story the open sold — engine.intros, Oct 3), and the
    # model took the early spot on 13 of 19 Sunday scripts on Sep 27 and on
    # 3 of 19 (Tesla, AI Chips, MAG 7) on Oct 4: the listener who clicked
    # for the hook heard last week first. One spot now, before the close.
    parts: list[str] = [
        "━━━━━━━━━━━━━━━━━━━━",
        "## WEEKLY SUMMARY SEGMENT (host instructions — do not read this heading aloud)",
        (
            "Today is Sunday. This is a NORMAL daily episode built on today's "
            "news above — that stays the main focus. In ADDITION, the episode "
            "MUST include ONE short 'week in review' segment (about 45-90 "
            "seconds, 3-5 sentences) placed AFTER today's stories, right "
            "before the closing — never between the cold open and the first "
            "story: the body opens on the story the cold open just sold. "
            "This segment is "
            "REQUIRED on Sundays — a script without it is incomplete and "
            "fails the episode spec; do not skip it even on a busy news day. "
            "Signpost it plainly: its first sentence makes unmistakable that "
            "the episode is now turning to the past seven days, built from "
            "this week's own subject rather than a stock lead-in (one shared "
            "opening clause had begun the segment on 12 shows over two "
            "Sundays). In it, catch listeners up on the 2-3 biggest stories "
            "of the PAST WEEK and where each stands as of the latest day "
            "below that carried it, in a warm, plain "
            "register. Keep it TIGHT — this is a segment, not "
            "the whole episode. Do NOT re-report today's stories inside it, "
            "and never read URLs aloud. Name every person and organisation "
            "exactly as this week's episodes named them: a surname alone is "
            "not a name, and a first name the coverage carried is never "
            "dropped."
        ),
        (
            "How to read the material below. Each day is labelled with its "
            "weekday, its date and how many days before today it was; that "
            "label is the day the show REPORTED the story, not necessarily "
            "the day it happened. Any day word or weekday you speak is "
            "computed from those labels and from an event date the day's own "
            "text gives, counted back from today; a story whose text gives no "
            "event date gets no day word narrower than the week itself. Each "
            "line under a day is a separate story: two stories that share a "
            "person, an agency, a company or a number stay two stories, are "
            "never joined into one sentence, and neither is described as "
            "following from or causing the other unless the day's text says "
            "so. A story counts as one that kept returning only when it is "
            "listed below as told on two or more days; a story told once is "
            "one story, and stories that share only a name are not a thread. "
            "Nothing is stated more firmly than the day's text stated it: a "
            "plan, preview, proposal, tease, target or expected date stays "
            "exactly that unless a later day's text reports the outcome, and "
            "where a later day reports a change, the later day is where the "
            "story stands. The hook is that day's compressed lead; where it "
            "is firmer, bigger or more specific than that day's story lines, "
            "the story lines stand and the hook's extra is left out. A story "
            "marked as already told before this week is not this week's news: "
            "only what a day this week added to it may appear, told as an "
            "update to an earlier story, and an earlier milestone is never "
            "placed inside the past seven days."
        ),
    ]
    if returning:
        parts.append(
            "Stories told on two or more days this week (the only recurring "
            "threads): " + "; ".join(returning) + "."
        )
    elif recurring_threads:
        parts.append(
            "Names that appeared in 2+ episodes this week (a shared name alone "
            "does not make recurring threads — only the same story told on "
            "two or more days does): " + ", ".join(recurring_threads) + "."
        )
    parts.append("This week's episodes, oldest first (for your reference):")
    parts.append("\n\n".join(blocks))

    return "\n\n".join(parts)
