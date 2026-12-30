"""LLM-optimized YouTube titles — separate from the spoken episode hook.

The pipeline historically reused the spoken hook verbatim as the YouTube title
(``engine.video_metadata._build_seo_title``). That hook is written for the ear
(it opens the audio), not for the YouTube search/browse surface. This module
generates a click-optimized title (front-loaded keywords, curiosity gap,
honest specificity) via one cheap Grok call, returning best-first candidates so
the runner can ship the top one and stash the rest as A/B "Test & Compare"
variants for the operator.

Design contract:
  - Pure best-effort. Any failure (no API key, network, refusal, empty output)
    returns an empty list; callers fall back to the hook-based title. This
    NEVER raises and NEVER blocks an upload.
  - Touches only metadata (title text), never audio — so it is outside the
    landmine #17 A/B-listen gate.
"""

# Model note (2026-08-19, experiment grok-46-funnel-and-ops): the title
# bundle runs on grok-4.6 — titles/punch text are the network's biggest
# discovery lever, this is one small metadata-only call per episode
# (outside landmine #17), and the 4.6 trial showed materially sharper
# instruction-following on writing tasks. Rollback: flip the three
# ``model:`` defaults below to grok-4.3.

from __future__ import annotations

import logging
import os

# Canonical title limit + clipper live in engine/titles.py (the module
# that owns every title cap — see CLAUDE.md). Aliased for existing
# references.
from engine.titles import YOUTUBE_TITLE_MAX as YOUTUBE_TITLE_HARD_MAX
from engine.titles import clip_words as _clip_words
import re
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PROMPT_PATH = _REPO_ROOT / "shows" / "prompts" / "_shared" / "youtube_title.txt"

# YouTube's hard cap is 100 chars; we aim well under so the title isn't
# truncated mid-word in search/browse. Over-length candidates are clipped
# at a word boundary (the LLM was asked to stay ≤90, so a long line is a
# near-miss, not a failure).


def _clean_title(line: str) -> str:
    """Strip the formatting noise an LLM tends to wrap a title line in."""
    t = line.strip()
    # Drop leading list markers / numbering: "1.", "1)", "-", "*", "•".
    # Never a decimal: "7.7 Quake Hits Panama" lost its "7." and shipped as
    # "7 QUAKE HITS PANAMA" (Omni View Ep202, Oct 11 2026).
    t = re.sub(r"^\s*(?:\d+[.)](?!\d)|[-*•])\s*", "", t)
    # Strip surrounding quotes/backticks.
    t = t.strip().strip('"“”‘’`').strip()
    # Drop a leading "Title:" label if the model added one.
    t = re.sub(r"^(?:title|option|candidate)\s*\d*\s*[:\-]\s*", "", t,
               flags=re.IGNORECASE)
    # YouTube rejects < and > in titles; markdown bold/italic are noise.
    t = t.replace("<", "").replace(">", "")
    t = re.sub(r"\*\*(.*?)\*\*", r"\1", t)
    t = re.sub(r"[#]+", "", t)  # no hashtags in the title itself
    return t.strip()


def _performance_hint(perf_dir: Optional[Path], *, channel: str = "en") -> str:
    """A one-paragraph 'what's been working' steer from past YouTube
    retention, or "" when there's no data yet.

    Read from ``<perf_dir>/youtube_performance.json`` — *perf_dir* is the
    show's own output dir (slug != dir for some shows, e.g. tesla →
    digests/tesla_shorts_time), written by
    ``scripts/update_youtube_performance.py``. Prefers channel-scoped
    hints (``title_hint_en`` / ``title_hint_ru``) when present, else the
    primary ``title_hint``. Pure best-effort — title-only, no audio impact.
    """
    if not perf_dir:
        return ""
    try:
        import json
        path = Path(perf_dir) / "youtube_performance.json"
        if not path.exists():
            return ""
        data = json.loads(path.read_text(encoding="utf-8"))
        channel = (channel or "en").lower()
        # Channel-generic (Aug 2026): the old en/ru two-way branch sent
        # every OTHER channel (fr today) the ENGLISH hint.
        keyed = data.get(f"title_hint_{channel}")
        hint = (keyed or data.get("title_hint") or "").strip()
        # A hint mined from analytics that stopped updating is stale
        # steering — ignore anything older than ~3 weeks.
        try:
            import datetime as _dt
            gen = data.get("generated") or ""
            if gen:
                age = (_dt.datetime.now(_dt.timezone.utc)
                       - _dt.datetime.fromisoformat(gen))
                if age.days > 21:
                    return ""
        except Exception:  # noqa: BLE001 — age gate is best-effort
            pass
        return ("\nWHAT'S WORKING (from this show's recent YouTube retention — "
                "lean toward these angles/keywords if they fit honestly):\n"
                f"{hint}\n") if hint else ""
    except Exception:
        return ""


#: Reasoning effort of the title bundle call: ``low`` since the Dec 30 2026
#: rehearsal. The call thought for about 75,000 tokens a day to write about
#: 1,000; at ``low`` SpaceX Ep207 and Fascinating Frontiers Ep298 got the same
#: lead title as shipped (one identical, one a word apart) for 1 cent against
#: 4, in 7 seconds against 72. ``medium`` cost what the default costs.
TITLE_EFFORT = "low"

#: A REHEARSAL sets this to try the call at another effort (``low`` /
#: ``medium`` / ``high``) or with none sent (``none``). Unset: ``TITLE_EFFORT``.
EFFORT_ENV = "NERRA_YOUTUBE_TITLES_REASONING_EFFORT"

_EFFORTS = ("low", "medium", "high")


def _effort_kwargs() -> dict:
    asked = (os.getenv(EFFORT_ENV) or "").strip().lower()
    if asked == "none":
        return {}
    effort = asked if asked in _EFFORTS else TITLE_EFFORT
    return {"reasoning_effort": effort} if effort in _EFFORTS else {}


def generate_youtube_titles(
    *,
    hook: str,
    digest_text: str,
    show_name: str,
    episode_num: int,
    keywords: Optional[List[str]] = None,
    n: int = 3,
    model: str = "grok-4.6",
    perf_dir: Optional[Path] = None,
    channel: str = "en",
) -> List[str]:
    """Return up to *n* click-optimized title candidates, best first.

    Returns ``[]`` on any failure — callers must fall back gracefully.
    """
    try:
        from engine.generator import _call_grok, load_prompt

        prompt = load_prompt(
            str(_PROMPT_PATH),
            {
                "show_name": show_name or "",
                "episode_num": episode_num,
                "hook": (hook or "").strip(),
                "keywords": ", ".join(keywords or []),
                "digest_excerpt": (digest_text or "")[:2000],
                "performance_hint": _performance_hint(
                    perf_dir, channel=channel),
                "n": n,
            },
        )
        text, _meta = _call_grok(
            prompt,
            model=model,
            temperature=0.8,
            max_tokens=400,
        )
    except Exception as exc:  # noqa: BLE001 — never block an upload
        logger.warning("YouTube title generation failed: %s", exc)
        return []

    candidates: List[str] = []
    seen: set[str] = set()
    for line in (text or "").splitlines():
        cleaned = _clean_title(line)
        if cleaned and len(cleaned) > YOUTUBE_TITLE_HARD_MAX:
            # A near-miss (asked for <=90, got 104) is a usable title —
            # clip at a word boundary rather than discarding it and
            # risking an empty bundle -> hook-derived fallback.
            cleaned = _clip_words(cleaned, YOUTUBE_TITLE_HARD_MAX, ellipsis="")
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        candidates.append(cleaned)
        if len(candidates) >= n:
            break
    return candidates


_BUNDLE_PROMPT_PATH = (
    _REPO_ROOT / "shows" / "prompts" / "_shared" / "youtube_title_bundle.txt"
)
# Punch text renders HUGE on the thumbnail — keep it short and honest.
PUNCH_TEXT_MAX_CHARS = 26
#: Nov 29 2026: the thumbnail's subject line (engine/thumbnail_v2.py).
SUBJECT_TEXT_MAX_CHARS = 18
SHORT_TITLE_MAX_CHARS = 70


def _clean_punch(text: str) -> str:
    """Normalize the thumbnail punch text; '' when unusable."""
    t = _clean_title(text).upper()
    # Punch is display text, not a sentence — strip trailing punctuation.
    t = t.strip().rstrip(".!,;:")
    words = t.split()
    if not (1 < len(words) <= 4):
        return ""
    if len(t) > PUNCH_TEXT_MAX_CHARS:
        return ""
    # Never ship the generic hype words the prompt bans.
    banned = {"BREAKING", "SHOCKING", "NEWS", "UNBELIEVABLE"}
    if set(words) & banned and len(words) <= 2:
        return ""
    return t


def _clean_subject(text: str) -> str:
    """Normalize the thumbnail subject line; '' when unusable."""
    t = _clean_title(text).upper().strip().rstrip(".!,;:")
    words = t.split()
    if not (1 <= len(words) <= 3) or len(t) > SUBJECT_TEXT_MAX_CHARS:
        return ""
    if not re.search(r"[A-ZА-ЯЁ]", t):
        return ""  # a bare number is never a subject
    return t


def generate_title_bundle(
    *,
    hook: str,
    digest_text: str,
    show_name: str,
    episode_num: int,
    keywords: Optional[List[str]] = None,
    n: int = 3,
    model: str = "grok-4.6",
    perf_dir: Optional[Path] = None,
    short_window_texts: Optional[List[str]] = None,
    channel: str = "en",
    tracker: Optional[dict] = None,
    usage_out: Optional[dict] = None,
) -> dict:
    """One Grok call → long-form titles + thumbnail punch + Short titles.

    *usage_out* (Dec 30 2026): a dict a rehearsal passes to be handed the
    call's ``model`` and ``usage``; ``None`` changes nothing.

    *tracker* (Oct 2 2026): the episode's credit tracker; when given, the
    call is recorded as the ``youtube_titles`` step. ``None`` is
    byte-identical to the pre-pass behaviour (the call ran unrecorded).

    July 18 2026: extends the optimized-titles call (same cost — still one
    call per episode) to also return a 2-4 word ALL-CAPS thumbnail "punch
    text" (the big-text CTR lever) and a punchy ≤60-char title per Short
    window (Shorts previously shipped raw transcript opening text as their
    headline).

    Returns ``{"titles": [...], "punch_text": str, "short_titles": [...]}``
    — every field may be empty; callers fall back exactly as before
    (hook-based long title, legacy hook thumbnail, opening-text Short
    titles). Never raises, never blocks an upload.
    """
    empty = {"titles": [], "punch_text": "", "short_titles": [],
             "subject_text": ""}
    windows = [w.strip() for w in (short_window_texts or []) if w and w.strip()]
    try:
        from engine.generator import _call_grok, load_prompt

        window_lines = "\n".join(
            f"{i + 1}. \"{w[:200]}\"" for i, w in enumerate(windows)
        ) or "(none)"
        prompt = load_prompt(
            str(_BUNDLE_PROMPT_PATH),
            {
                "show_name": show_name or "",
                "episode_num": episode_num,
                "hook": (hook or "").strip(),
                "keywords": ", ".join(keywords or []),
                "digest_excerpt": (digest_text or "")[:2000],
                "performance_hint": _performance_hint(
                    perf_dir, channel=channel),
                "short_windows": window_lines,
                "n": n,
            },
        )
        text, _meta = _call_grok(
            prompt,
            model=model,
            temperature=0.8,
            max_tokens=500,
            **_effort_kwargs(),
        )
        from engine.tracking import record_llm_usage_from_meta
        record_llm_usage_from_meta(tracker, "youtube_titles", _meta)
        if isinstance(usage_out, dict) and isinstance(_meta, dict):
            usage_out.update(model=_meta.get("model") or model,
                             usage=dict(_meta.get("usage") or {}))
    except Exception as exc:  # noqa: BLE001 — never block an upload
        logger.warning("YouTube title bundle generation failed: %s", exc)
        return empty

    titles: List[str] = []
    punch = ""
    subject = ""
    short_titles: dict = {}
    seen: set = set()
    for raw in (text or "").splitlines():
        line = raw.strip()
        m = re.match(r"^(TITLE|PUNCH|SUBJECT|SHORT(\d+))\s*:\s*(.+)$", line,
                     flags=re.IGNORECASE)
        if not m:
            continue
        label = m.group(1).upper()
        value = m.group(3).strip()
        if label == "TITLE":
            cleaned = _clean_title(value)
            if cleaned and len(cleaned) > YOUTUBE_TITLE_HARD_MAX:
                cleaned = _clip_words(cleaned, YOUTUBE_TITLE_HARD_MAX,
                                      ellipsis="")
            key = cleaned.lower()
            if cleaned and key not in seen and len(titles) < n:
                seen.add(key)
                titles.append(cleaned)
        elif label == "PUNCH" and not punch:
            punch = _clean_punch(value)
        elif label == "SUBJECT":
            if not subject:
                subject = _clean_subject(value)
        else:  # SHORTn
            idx = int(m.group(2)) - 1
            cleaned = _clean_title(value)
            if cleaned and 0 <= idx < max(len(windows), 1):
                short_titles[idx] = _clip_words(
                    cleaned, SHORT_TITLE_MAX_CHARS, ellipsis="").strip()

    return {
        "titles": titles,
        "punch_text": punch,
        "subject_text": subject,
        "short_titles": [short_titles.get(i, "") for i in
                         range(len(windows))],
    }



# ------------------------------------------------- follow-up-day titles --
# Dec 11 2026 (docs/reviews/youtube_x_check_2026_12_11.md): Tesla's Dec 10
# and Dec 11 long-forms shipped as "Tesla Cybercab Rides Launch in Miami
# Public Test" and "... Miami With 200 Cabs": a subscriber saw what looked
# like the same video twice, while the bundle's second candidate ("Tesla
# Robotaxi Hits Second State as Miami Cybercabs Go Live") led with what
# changed. The candidates are re-ordered, never rewritten and never clipped:
# the first one that does not restate a recent title of the show's ships.

#: Days of the show's own long-form titles a candidate is compared with.
RECENT_TITLE_DAYS = 3
#: Share of the shorter title's salient words two titles must share to
#: count as the same title (show-name words excluded).
REPEAT_OVERLAP = 0.6


def _title_words(title: str, ignore: frozenset) -> frozenset:
    from engine.story_recurrence import headline_tokens

    return frozenset(t for t in headline_tokens(title) if t not in ignore)


def recent_long_titles(digests_dir: Path, *, today: str,
                       days: int = RECENT_TITLE_DAYS) -> List[str]:
    """The show's EN long-form titles published in the *days* before *today*
    (``YYYY-MM-DD``), newest first. Unreadable index = ``[]``."""
    import datetime as _dt
    import json

    try:
        data = json.loads((Path(digests_dir) / "youtube_videos.json").read_text(encoding="utf-8"))
        day = _dt.date.fromisoformat(str(today)[:10])
    except Exception:  # noqa: BLE001 — never block a publish
        return []
    floor = (day - _dt.timedelta(days=days)).isoformat()
    rows = data.get("videos") if isinstance(data, dict) else data
    out = []
    for v in rows or []:
        if not isinstance(v, dict) or v.get("kind") != "long":
            continue
        published = str(v.get("published") or "")[:10]
        if floor <= published < day.isoformat() and v.get("title"):
            out.append((published, str(v["title"])))
    return [t for _, t in sorted(out, reverse=True)]


def is_repeat_title(candidate: str, recent: List[str], *, show_name: str = "") -> bool:
    """True when *candidate* shares ``REPEAT_OVERLAP`` of its (or a recent
    title's, whichever is shorter) salient words with a recent title."""
    ignore = _title_words(show_name, frozenset()) if show_name else frozenset()
    mine = _title_words(candidate, ignore)
    if len(mine) < 2:
        return False
    for other in recent:
        theirs = _title_words(other, ignore)
        if len(theirs) < 2:
            continue
        if len(mine & theirs) / min(len(mine), len(theirs)) >= REPEAT_OVERLAP:
            return True
    return False


def prefer_fresh_title(variants: List[str], recent: List[str], *,
                       show_name: str = "") -> List[str]:
    """*variants* with the first one that is not a repeat moved to the front.

    Order is otherwise kept; when every candidate repeats (or there is no
    recent title) the list comes back unchanged."""
    if not variants or not recent:
        return list(variants)
    for i, title in enumerate(variants):
        if not is_repeat_title(title, recent, show_name=show_name):
            return [title] + [t for j, t in enumerate(variants) if j != i]
    return list(variants)
