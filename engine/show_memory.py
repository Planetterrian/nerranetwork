"""Generalized recursive narrative-memory engine (Phase 3).

This generalizes ``engine.tesla_memory`` so any show can maintain the same
three recursive-improvement loops Tesla Shorts Time pioneered:

1. **Narrative memory**  — major ongoing programs/threads the show tracks
   (status, open questions, confidence, notable claims).
2. **Performance feedback** — engagement signals used to bias emphasis/hooks.
3. **Theme mining** — recurring themes auto-extracted from the show's own
   digests over time.

A show plugs in via a :class:`MemoryConfig` (its slug, a human label for the
prompt block header, a filename prefix, its starter programs, and the keyword
list theme-mining scans for). ``engine.tesla_memory`` is the first consumer —
it wraps this module with Tesla's config so its public API + on-disk format +
rendered block text stay byte-for-byte identical (guarded by
``tests/test_show_memory.py``).

The on-disk trackers live in the show's ``output_dir`` as
``<prefix>_narrative_tracker.json`` / ``<prefix>_performance_tracker.json`` /
``<prefix>_theme_history.json``.
"""

from __future__ import annotations

import copy
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

# Shared template/news-boilerplate stopword set — vocabulary that must
# never count as a "theme". The pre-June-2026 code mined bigrams from the
# narrative TEMPLATE on every episode, so "open questions" / "questions
# show" / "show following" reached counts of 96/72/72 on Models & Agents,
# Fascinating Frontiers, AND Planetterrian while real topics (dark
# matter, gene editing) sat in the 20s. ``_extract_bigrams`` is shared so
# the echo filter below sees exactly what the miner produces.
from engine.tesla_memory import (
    _JUNK_BIGRAMS,
    _THEME_STOPWORDS,
    THEME_BLOCK_IN_PROMPT,
    _extract_bigrams,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Per-show configuration
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class MemoryConfig:
    """Everything show-specific about a memory instance.

    slug:           show slug (e.g. "models_agents") — informational.
    label:          uppercase header shown in the narrative prompt block
                    (e.g. "MODELS & AGENTS" -> "### MODELS & AGENTS PROGRAM
                    NARRATIVE MEMORY"). For Tesla this is "TESLA" so the
                    rendered block is byte-identical to the legacy module.
    file_prefix:    prefix for the three JSON tracker filenames.
    default_programs: starter ``programs`` dict for a brand-new narrative
                    tracker (same shape as Tesla's).
    theme_keywords: lowercased substrings theme-mining counts in each digest.
    """
    slug: str
    label: str
    file_prefix: str
    default_programs: Dict[str, Any] = field(default_factory=dict)
    theme_keywords: List[str] = field(default_factory=list)

    # ---- filenames -------------------------------------------------------
    @property
    def narrative_filename(self) -> str:
        return f"{self.file_prefix}_narrative_tracker.json"

    @property
    def performance_filename(self) -> str:
        return f"{self.file_prefix}_performance_tracker.json"

    @property
    def theme_filename(self) -> str:
        return f"{self.file_prefix}_theme_history.json"


# ---------------------------------------------------------------------------
# Default tracker templates (programs are filled from the MemoryConfig)
# ---------------------------------------------------------------------------

def default_narrative_tracker(cfg: MemoryConfig) -> Dict[str, Any]:
    return {
        "version": 1,
        "last_updated": "",
        "programs": copy.deepcopy(cfg.default_programs),
    }


def default_performance_tracker() -> Dict[str, Any]:
    return {
        "version": 1,
        "last_updated": "",
        "recent_signals": {
            "strong_topics_last_30d": [],
            "strong_hook_styles": [],
            "shorts_winners": [],
            # Empty by default so a brand-new show injects no performance block
            # (and thus no noise) until real signals are recorded.
            "notes": "",
        },
    }


def default_theme_history() -> Dict[str, Any]:
    return {
        "version": 1,
        "last_updated": "",
        "recurring_themes": {},
        "theme_evolution": [],
    }


# ---------------------------------------------------------------------------
# Low-level load/save helpers
# ---------------------------------------------------------------------------

def _load_json(path: Path, default: Dict[str, Any]) -> Dict[str, Any]:
    # deepcopy (not .copy()) so callers that mutate nested dicts (e.g. a
    # brand-new show recording its first narrative update before any file
    # exists) can never corrupt a shared default template.
    if not path.exists():
        return copy.deepcopy(default)
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
            if data.get("version", 0) < default.get("version", 1):
                logger.info("Upgrading %s schema", path.name)
            return data
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to load %s (%s) — using default", path.name, exc)
        return copy.deepcopy(default)


def _save_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    tmp.replace(path)


# ---------------------------------------------------------------------------
# Public load/save API
# ---------------------------------------------------------------------------

def _merge_missing_programs(
    tracker: Dict[str, Any], defaults: Dict[str, Any],
) -> Dict[str, Any]:
    """Seed any default programs missing from an on-disk tracker.

    Operator-curated ``status`` / claims on existing keys are never
    overwritten — only brand-new program keys from ``default_programs``
    are added. Lets coverage expansions (e.g. Cursor on SpaceX, Energy
    on Tesla via the sibling module) land without a one-shot JSON edit.
    """
    programs = tracker.setdefault("programs", {})
    for key, prog in defaults.items():
        if key not in programs:
            programs[key] = copy.deepcopy(prog)
    return tracker


def load_narrative_tracker(output_dir: Path, cfg: MemoryConfig) -> Dict[str, Any]:
    tracker = _load_json(
        Path(output_dir) / cfg.narrative_filename, default_narrative_tracker(cfg),
    )
    return _merge_missing_programs(tracker, cfg.default_programs)


def save_narrative_tracker(tracker: Dict[str, Any], output_dir: Path, cfg: MemoryConfig) -> None:
    tracker["last_updated"] = datetime.now().isoformat()
    _save_json(Path(output_dir) / cfg.narrative_filename, tracker)


def load_performance_tracker(output_dir: Path, cfg: MemoryConfig) -> Dict[str, Any]:
    return _load_json(Path(output_dir) / cfg.performance_filename, default_performance_tracker())


def save_performance_tracker(tracker: Dict[str, Any], output_dir: Path, cfg: MemoryConfig) -> None:
    tracker["last_updated"] = datetime.now().isoformat()
    _save_json(Path(output_dir) / cfg.performance_filename, tracker)


def load_theme_history(output_dir: Path, cfg: MemoryConfig) -> Dict[str, Any]:
    return _load_json(Path(output_dir) / cfg.theme_filename, default_theme_history())


def save_theme_history(history: Dict[str, Any], output_dir: Path, cfg: MemoryConfig) -> None:
    history["last_updated"] = datetime.now().isoformat()
    _save_json(Path(output_dir) / cfg.theme_filename, history)


# ---------------------------------------------------------------------------
# Prompt-ready context builders
# ---------------------------------------------------------------------------

def build_narrative_status_block(tracker: Dict[str, Any], label: str) -> str:
    """Render the narrative-memory block injected into the show's prompt.

    Byte-identical to the legacy Tesla block when ``label == "TESLA"``.
    """
    programs = tracker.get("programs", {})
    if not programs:
        return ""

    lines = [
        f"### {label} PROGRAM NARRATIVE MEMORY",
        "This block exists for ACCURACY and for at most one callback — it is not a storytelling layer.",
        "CONTINUITY BUDGET — at most ONE audible continuity callback in the whole episode",
        "(across all programs). Prefer the date ('yesterday' / the covered date). NEVER write",
        "'Ep141', 'Ep 141', 'ep141', or any 'EpN' abbreviation — those get voiced as letter-soup.",
        "If a number is truly needed, write 'episode <number in words>' once. Shape of a good",
        "callback: name the specific prior development in your own words, then what today adds —",
        "never a generic 'we covered <program name> yesterday' sentence, and never a callback to",
        "a program that only appears in this memory block rather than in a recent episode.",
        "Everything below is background so a status is not contradicted or re-announced as new.",
        "Do NOT add 'where this fits in the bigger arc', 'what this means for the program',",
        "open-question recaps, or 'what to watch next' framing to stories: a fact that moves a",
        "tracked question is stated as the fact, once, and the episode moves on.",
        "If the show covered the same program YESTERDAY, do not re-explain it — say only what is NEW today.",
        "",
        "Tracked programs (with current status and open questions):",
    ]

    for key, prog in programs.items():
        name = prog.get("display_name", key.title())
        status = prog.get("status", "Status not yet tracked.")
        last_ep = prog.get("last_major_update_episode")
        last_date = prog.get("last_major_update_date", "")
        # Speak-friendly refs only — never "EpN" (July 2026: FF Ep142
        # echoed "on Ep141" three times from this block's old wording).
        when = ""
        if last_ep:
            when = f" (status last reviewed: {last_date or 'date unknown'}; episode {last_ep})"
        # Auto-tracked freshness (June 2026, ported from the Tesla fix):
        # when the show last actually discussed this program on air —
        # kept current by auto_update_narrative_from_digest, unlike the
        # operator-curated status above.
        ment_ep = prog.get("last_mentioned_episode")
        ment_date = prog.get("last_mentioned_date", "")
        if ment_ep and ment_ep != last_ep:
            when += (
                f" (last covered on air: {ment_date or 'date unknown'}; "
                f"episode {ment_ep})"
            )

        lines.append(f"\n**{name}**{when}")
        if prog.get("status_from_ledger"):
            # Nov 13 2026: written by the run from that episode's
            # verified claims ledger (show_memory.apply_ledger_statuses).
            lines.append(f"Latest verified fact: {status}")
        else:
            lines.append(f"Current status: {status}")

        questions = prog.get("key_open_questions", [])
        if questions:
            lines.append("Key open questions the show is following:")
            for q in questions:
                lines.append(f"  - {q}")

    lines.append("\n--- End of narrative memory ---")
    return "\n".join(lines)


def build_performance_signals_block(perf: Dict[str, Any]) -> str:
    signals = perf.get("recent_signals", {})
    if not any(signals.values()):
        return ""

    lines = ["### AUDIENCE PERFORMANCE SIGNALS (use to shape emphasis and hooks)"]
    if signals.get("strong_topics_last_30d"):
        lines.append("Topics that have recently driven strong engagement: " + ", ".join(signals["strong_topics_last_30d"][:5]))
    if signals.get("strong_hook_styles"):
        lines.append("Hook styles that have performed well lately: " + ", ".join(signals["strong_hook_styles"][:3]))
    if signals.get("notes"):
        lines.append(f"Notes: {signals['notes']}")

    lines.append("When a story aligns with a strong recent topic or hook style, consider leading with the most surprising or visual angle if the news supports it.")
    return "\n".join(lines)


def build_theme_context_block(theme_history: Dict[str, Any], lookback_days: int = 30) -> str:
    themes = theme_history.get("recurring_themes", {})
    if not themes:
        return ""

    top = sorted(themes.items(), key=lambda x: x[1], reverse=True)[:6]
    if not top:
        return ""

    lines = ["### RECURRING THEMES (last ~30 days)"]
    lines.append("These themes have been prominent recently. When a story aligns with one, consider whether it deserves extra depth or a connection back to the larger conversation.")
    for theme, count in top:
        lines.append(f"- {theme} (appeared in ~{count} recent episodes)")
    return "\n".join(lines)


def get_memory_context(output_dir: Path, cfg: MemoryConfig) -> Dict[str, str]:
    """One-call helper for hooks. Returns generic-keyed prompt blocks.

    Keys: ``narrative_status_block`` / ``performance_signals_block`` /
    ``theme_context_block``. Empty strings when the trackers are empty, so a
    show that has just enabled memory (no programs/themes yet) injects nothing.
    """
    narrative = load_narrative_tracker(output_dir, cfg)
    perf = load_performance_tracker(output_dir, cfg)
    themes = load_theme_history(output_dir, cfg)
    return {
        "narrative_status_block": build_narrative_status_block(narrative, cfg.label),
        "performance_signals_block": build_performance_signals_block(perf),
        "theme_context_block": build_theme_context_block(themes),
    }


# ---------------------------------------------------------------------------
# Post-episode update helpers
# ---------------------------------------------------------------------------

def record_narrative_update(output_dir: Path, cfg: MemoryConfig, program_key: str,
                            new_status: str, episode_num: int, date_str: str) -> None:
    tracker = load_narrative_tracker(output_dir, cfg)
    if program_key not in tracker.get("programs", {}):
        logger.warning("Unknown narrative program key for %s: %s", cfg.slug, program_key)
        return
    prog = tracker["programs"][program_key]
    prog["status"] = new_status
    prog["last_major_update_episode"] = episode_num
    prog["last_major_update_date"] = date_str
    save_narrative_tracker(tracker, output_dir, cfg)
    logger.info("Updated %s narrative tracker for %s (Ep%s)", cfg.slug, program_key, episode_num)


def record_performance_signal(output_dir: Path, cfg: MemoryConfig, signal_type: str, value: Any) -> None:
    perf = load_performance_tracker(output_dir, cfg)
    signals = perf.setdefault("recent_signals", {})
    if signal_type == "strong_topic":
        lst = signals.setdefault("strong_topics_last_30d", [])
        if value not in lst:
            lst.append(value)
    elif signal_type == "hook_style":
        lst = signals.setdefault("strong_hook_styles", [])
        if value not in lst:
            lst.append(value)
    save_performance_tracker(perf, output_dir, cfg)


def update_performance_from_op3(output_dir: Path, cfg: MemoryConfig,
                                op3_show_stats: Dict[str, Any]) -> int:
    """Refresh a show's performance tracker from real OP3 download data.

    June 10 2026 (ported from tesla_memory): the performance loop was
    dead network-wide — ``record_performance_signal`` had no production
    callers, so the performance block injected static (usually empty)
    text. Derives ``strong_topics_last_30d`` from tracked-program
    mentions in the most-downloaded recent episodes' titles (titles are
    hook-first), REPLACING the list wholesale so stale entries can't
    accumulate. Returns the number of strong topics recorded.
    """
    episodes = (op3_show_stats or {}).get("episodes") or []
    scored = [e for e in episodes if isinstance(e, dict) and e.get("title")]
    if not scored:
        logger.info("[%s] no OP3 episode data — performance tracker unchanged", cfg.slug)
        return 0

    def _downloads(e: Dict[str, Any]) -> int:
        for k in ("downloads_30d", "downloads_7d", "downloads_all_time"):
            v = e.get(k)
            if isinstance(v, (int, float)) and v > 0:
                return int(v)
        return 0

    scored.sort(key=_downloads, reverse=True)
    top = [e for e in scored[:5] if _downloads(e) > 0]

    narrative = load_narrative_tracker(output_dir, cfg)
    programs = narrative.get("programs", {})

    strong_topics: List[str] = []
    top_titles: List[str] = []
    for e in top:
        title = str(e.get("title", ""))
        top_titles.append(f"{title[:80]} ({_downloads(e)} dl)")
        lowered = title.lower()
        for key, prog in programs.items():
            name = prog.get("display_name", key.title())
            if _program_mentioned(key, prog, lowered) and name not in strong_topics:
                strong_topics.append(name)

    perf = load_performance_tracker(output_dir, cfg)
    signals = perf.setdefault("recent_signals", {})
    signals["strong_topics_last_30d"] = strong_topics[:5]
    signals["top_episodes"] = top_titles
    signals["notes"] = (
        "Auto-derived nightly from OP3 download data "
        "(scripts/update_performance_trackers.py). Topics = tracked "
        "programs mentioned in the hooks of the most-downloaded episodes."
    )
    save_performance_tracker(perf, output_dir, cfg)
    logger.info(
        "[%s] performance tracker refreshed from OP3: %d strong topics (%s)",
        cfg.slug, len(strong_topics), ", ".join(strong_topics) or "none",
    )
    return len(strong_topics)


def _narrative_prose_bigrams(output_dir: Path, cfg: MemoryConfig) -> set:
    """Bigrams occurring in the narrative tracker's own prose.

    June 10 2026 fix (ported from tesla_memory): the digest-only mining
    fix wasn't enough — the narrative status block is injected into every
    digest prompt and the LLM echoes its wording into continuity
    sentences, so tracker prose was re-mined as a "theme" daily. The
    signature: chains of overlapping bigrams with identical counts.
    Filtering bigrams that appear verbatim in tracker status/questions/
    claims text breaks the echo loop.
    """
    tracker = load_narrative_tracker(output_dir, cfg)
    texts: List[str] = []
    for prog in tracker.get("programs", {}).values():
        texts.append(str(prog.get("display_name", "")))
        texts.append(str(prog.get("status", "")))
        texts.extend(str(q) for q in prog.get("key_open_questions", []) or [])
        texts.extend(str(c) for c in prog.get("notable_claims", []) or [])
    return set(_extract_bigrams(" ".join(texts).lower()))


def _self_reference_bigrams(cfg: MemoryConfig) -> set:
    """Bigrams formed from the show's OWN name/slug — never useful themes.

    June 12 2026 fix (Fascinating Frontiers review): the four-show prose
    filter (June 10) caught tracker-prose echo but missed the show-name
    echo. The digest template header repeats the show name ("# Fascinating
    Frontiers", "Fascinating Frontiers - Space & Astronomy News"), so
    "fascinating frontiers" was mined as a top theme every episode — FF
    Ep97/98/99 all led their top_themes with it. A show's own name is never
    a "recurring theme deserving extra depth". Only the full multi-word name
    is filtered, NOT its component tokens: "models"/"agents" are legitimate
    themes for Models & Agents.
    """
    terms: set = set()
    terms |= set(_extract_bigrams((cfg.label or "").lower()))
    terms |= set(_extract_bigrams((cfg.slug or "").replace("_", " ")))
    return terms


def update_theme_history_from_digest(output_dir: Path, cfg: MemoryConfig,
                                     digest_text: str, episode_num: int) -> None:
    """Theme extraction from the just-generated digest CONTENT only.

    June 2026 fix (ported from tesla_memory): never mine the narrative
    status block — it's our own prompt template and re-counts the same
    phrases every episode. June 10 follow-up (also ported): filter
    narrative-prose ECHO (the LLM repeats tracker wording in continuity
    sentences), strip URLs before mining, and make the update idempotent
    per episode. Existing polluted histories are scrubbed on update.
    """
    history = load_theme_history(output_dir, cfg)
    themes = history.setdefault("recurring_themes", {})
    evolution = history.setdefault("theme_evolution", [])

    if any(e.get("episode") == episode_num for e in evolution):
        logger.info(
            "[%s] theme history already has Ep%s — skipping duplicate mining run",
            cfg.slug, episode_num,
        )
        return

    echo_bigrams = _narrative_prose_bigrams(output_dir, cfg)
    self_ref_bigrams = _self_reference_bigrams(cfg)

    # One-time scrub of pre-fix noise entries (exempting curated
    # keywords): keys containing ANY stopword can only be legacy (the
    # miner filters stopwords before pairing), echo bigrams came from our
    # own tracker prose, and self-reference bigrams are the show's own name.
    for noise_key in list(themes.keys()):
        if noise_key in cfg.theme_keywords:
            continue
        words_in_key = noise_key.split()
        if words_in_key and any(w in _THEME_STOPWORDS for w in words_in_key):
            del themes[noise_key]
        elif noise_key in echo_bigrams or noise_key in self_ref_bigrams:
            del themes[noise_key]
        elif noise_key in _JUNK_BIGRAMS or (
            len(words_in_key) == 2 and words_in_key[0] == words_in_key[1]
        ):
            # Generic-prose / doubled-word artifacts (July 24 2026:
            # "need know" x78 on M&A, "google google" x109 on Tesla).
            del themes[noise_key]

    # Strip source attributions before mining. Digests format sources as
    # "Source: [Google News](https://…)" markdown links; the bare-URL strip
    # below missed the LABEL ("Google News", "nasa.gov", "reddit.com"), so
    # the repeated source name paired with the next story's first word into
    # junk bigrams — "google spacex" ranked #1 on SpaceX Daily, with "science
    # nasa" / "reddit localllama" the same artifact on the sibling memory
    # shows. Remove the whole [label](url) construct first, then any bare URL
    # that survives (e.g. a plain "Source: https://…" with no markdown).
    _no_links = re.sub(r"\[[^\]]*\]\([^)]*\)", " ", digest_text or "")
    text_lower = re.sub(r"https?://\S+", " ", _no_links.lower())
    # Bare domains survive the protocol strip and pair into junk bigrams
    # (Tesla "google notateslaapp" class, Aug 27 2026) — same strip as the
    # bespoke Tesla module.
    text_lower = re.sub(r"\b[\w-]+\.(?:com|org|net|io|dev|ai|app)\b", " ",
                        text_lower)
    for kw in cfg.theme_keywords:
        if kw in text_lower:
            themes[kw] = themes.get(kw, 0) + 1

    # Bigram themes from the DIGEST content (never the template, never
    # tracker-prose echo).
    for bigram in _extract_bigrams(text_lower):
        if (bigram in echo_bigrams or bigram in cfg.theme_keywords
                or bigram in self_ref_bigrams):
            continue
        themes[bigram] = themes.get(bigram, 0) + 1

    sorted_themes = dict(sorted(themes.items(), key=lambda x: x[1], reverse=True)[:30])
    history["recurring_themes"] = sorted_themes
    evolution.append({
        "episode": episode_num,
        "top_themes": list(sorted_themes.keys())[:8],
    })
    save_theme_history(history, output_dir, cfg)


def _program_mention_keywords(key: str, prog: Dict[str, Any]) -> List[str]:
    """Derive on-air mention keywords for a program from its key and
    display name (e.g. ``starship_mars`` / "Starship & Mars" →
    ["starship", "mars"]). Tokens under 4 chars are dropped except
    well-known short acronyms."""
    tokens: set[str] = set()
    for part in re.split(r"[_\s&/]+", key.lower()):
        if len(part) >= 4 or part in {"llm", "ai", "jwst", "fsd"}:
            tokens.add(part)
    for part in re.split(r"[_\s&/]+", str(prog.get("display_name", "")).lower()):
        part = part.strip("()")
        if len(part) >= 4 or part in {"llm", "ai", "jwst", "fsd"}:
            tokens.add(part)
    return [t for t in tokens if t not in _THEME_STOPWORDS]


def _program_mentioned(key: str, prog: Dict[str, Any], text_lower: str) -> bool:
    """Word-boundary program detection (June 10 2026, ported from Tesla).

    The previous substring matching advanced freshness on partial-word
    hits ("mars" inside "marsupial", "agent" inside "reagent") — and
    these matches now drive on-air "last covered" callbacks, so false
    positives produce wrong spoken lines. Plurals still match via an
    optional trailing "s"/"es".

    When a program carries ``mention_pattern`` (compiled as a case-
    insensitive regex against the already-lowercased digest), that
    pattern is the sole detector — used for collision-prone names like
    Cursor where a bare token would false-positive.
    """
    custom = prog.get("mention_pattern")
    if custom:
        try:
            return bool(re.search(custom, text_lower, flags=re.IGNORECASE))
        except re.error:
            logger.warning("Invalid mention_pattern for program %s — falling back", key)
    for kw in _program_mention_keywords(key, prog):
        if re.search(rf"\b{re.escape(kw)}(?:e?s)?\b", text_lower):
            return True
    return False


def auto_update_narrative_from_digest(
    output_dir: Path, cfg: MemoryConfig, digest_text: str,
    episode_num: int, date_str: str,
) -> List[str]:
    """Auto-advance per-program ``last_mentioned`` freshness from a digest.

    Ported from the Tesla June 2026 fix: the M&A/FF/PT narrative trackers
    were seeded May 29 and NO program was ever updated (every
    ``last_major_update_episode`` still None) — the continuity anchors
    the prompt block promises were empty. This records
    ``last_mentioned_episode/date`` when the digest demonstrably
    discusses a tracked program; the operator-curated ``status`` text is
    never touched. Returns the program keys detected.
    """
    text_lower = (digest_text or "").lower()
    if not text_lower.strip():
        return []

    tracker = load_narrative_tracker(output_dir, cfg)
    programs = tracker.get("programs", {})
    mentioned: List[str] = []
    for key, prog in programs.items():
        if _program_mentioned(key, prog, text_lower):
            prog["last_mentioned_episode"] = episode_num
            prog["last_mentioned_date"] = date_str
            mentioned.append(key)

    if mentioned:
        save_narrative_tracker(tracker, output_dir, cfg)
        logger.info(
            "[%s] narrative tracker: recorded mentions in Ep%s for %s",
            cfg.slug, episode_num, ", ".join(mentioned),
        )
    return mentioned


# ---------------------------------------------------------------------------
# Statuses written from the episode's verified claims (Nov 13 2026)
# ---------------------------------------------------------------------------
# The memory, books and lake review found 22 of 23 trackers had never had a
# status written: every "Current status" line was the seed sentence typed
# when the show enabled memory, under a rule that "a status is never
# contradicted". Each run now replaces a tracked program's status with the
# first VERIFIED claim in its own ledger that names the program — a sentence
# the claims gate has already traced to a source, so no new model call and
# nothing unverified ever becomes memory. A program the episode has no
# verified claim about keeps its previous status and date.

#: A claim longer than this is not a status line (it is a paragraph).
LEDGER_STATUS_MAX_CHARS = 320


def find_episode_ledger(output_dir: Path, episode_num: int) -> Path | None:
    """The claims sidecar for episode *episode_num* in *output_dir* (or its
    ``members/`` folder), newest first; ``None`` when there is none."""
    output_dir = Path(output_dir)
    # Dec 1 2026 (readout of memory-statuses-from-claims-2026-11-13): the
    # episode files are written ``Ep{num:03d}`` and this glob asked for the
    # bare number, so on every show still under episode 100 (AI Chips, MAG 7,
    # Prediction Markets, Vancouver, the five desks, Longevity, Peptides,
    # Collingwood, Env Intel, Offshore North, DP Pod) no ledger was ever found
    # and no status was ever written: 20 of 95 programs on the daily memory
    # shows carried one at the readout, all of them on shows past Ep100.
    # Both spellings are read; for 100 and above they are the same name.
    names = {f"*_Ep{int(episode_num):03d}_*_claims.json",
             f"*_Ep{int(episode_num)}_*_claims.json"}
    hits: List[Path] = []
    for folder in (output_dir, output_dir / "members"):
        found = set()
        for pattern in names:
            found.update(folder.glob(pattern))
        hits.extend(sorted(found))
    return hits[-1] if hits else None


def verified_ledger_claims(ledger_path: Path | None) -> List[Dict[str, Any]]:
    """Verified entries of a claims sidecar, in ledger order."""
    if not ledger_path or not Path(ledger_path).exists():
        return []
    from engine.claims import is_verified_status
    try:
        payload = json.loads(Path(ledger_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("memory: unreadable claims ledger %s: %s", ledger_path, exc)
        return []
    claims = payload.get("claims") if isinstance(payload, dict) else None
    out = []
    for c in claims or []:
        if not isinstance(c, dict) or not is_verified_status(c.get("status")):
            continue
        text = " ".join(str(c.get("claim") or "").split())
        if text and len(text) <= LEDGER_STATUS_MAX_CHARS:
            out.append(c)
    return out


def _claim_is_about(key: str, prog: Dict[str, Any], text_lower: str) -> bool:
    """Stricter than ``_program_mentioned``: a status must be ABOUT the
    program, so a claim needs two of the program's keywords (or all of them
    when it has one, or its ``mention_pattern``). One shared word wrote the
    Vatican's travel plans under "Argentina economy" and a border fire under
    "China economy" in the replay over the last 14 ledgers."""
    custom = prog.get("mention_pattern")
    if custom:
        try:
            return bool(re.search(custom, text_lower, flags=re.IGNORECASE))
        except re.error:
            pass
    kws = _program_mention_keywords(key, prog)
    if not kws:
        return False
    hits = sum(1 for kw in kws
               if re.search(rf"\b{re.escape(kw)}(?:e?s)?\b", text_lower))
    return hits >= min(2, len(kws))


def apply_ledger_statuses(tracker: Dict[str, Any], claims: List[Dict[str, Any]],
                          episode_num: int, date_str: str) -> List[str]:
    """Write each tracked program's status from the first verified claim
    that names it. Mutates *tracker*; returns the program keys updated."""
    updated: List[str] = []
    for key, prog in (tracker.get("programs") or {}).items():
        for c in claims:
            text = " ".join(str(c.get("claim") or "").split())
            if not _claim_is_about(key, prog, text.lower()):
                continue
            if not prog.get("status_from_ledger") and "seed_status" not in prog:
                prog["seed_status"] = prog.get("status", "")
            prog["status"] = text
            prog["status_from_ledger"] = True
            prog["status_source_url"] = str(c.get("source_url") or "")
            prog["last_major_update_episode"] = episode_num
            prog["last_major_update_date"] = date_str
            updated.append(key)
            break
    return updated


def update_statuses_from_ledger(output_dir: Path, cfg: MemoryConfig,
                                episode_num: int, date_str: str) -> List[str]:
    """Load this episode's ledger and write the statuses it supports."""
    claims = verified_ledger_claims(find_episode_ledger(output_dir, episode_num))
    if not claims:
        return []
    tracker = load_narrative_tracker(output_dir, cfg)
    updated = apply_ledger_statuses(tracker, claims, episode_num, date_str)
    if updated:
        save_narrative_tracker(tracker, output_dir, cfg)
        logger.info("[%s] narrative tracker: statuses written from Ep%s's "
                    "verified claims for %s", cfg.slug, episode_num,
                    ", ".join(updated))
    return updated


# ---------------------------------------------------------------------------
# Composed prompt section (single placeholder, empty == true no-op)
# ---------------------------------------------------------------------------

# Sep 5 2026 (network delivery review): this used to read "MANDATORY
# CONTINUITY ... add 1-2 natural sentences of where today's development fits
# in the ongoing arc" — on EVERY story touching a tracked program, in every
# memory-enabled prompt. The status block above says "at most ONE callback";
# the model obeyed the mandatory line, and the audible result was the
# arc-framing sentence that adds no fact (Omni View Ep164 "fits into the
# broader Russia-Ukraine war tracked since last month", MIT Ep159/160,
# M&A 5/5 callbacks re-tells). Memory is for accuracy; one callback, and only
# with a delta.
_SECTION_INSTRUCTIONS = (
    "HOW TO USE THIS MEMORY (do not read aloud): it is background so today's facts are "
    "stated accurately against what the show already knows — a status is never "
    "contradicted, and never re-announced as if new. At most ONE audible callback in the "
    "whole episode, and only when it carries a delta: the specific thing that changed "
    "since the prior coverage (a number that moved, a claim confirmed or refuted). No "
    "'where this fits in the arc' sentences, no open-question recaps, no program names "
    "read as a list. A story with nothing new against the memory gets no callback at all."
)


def build_memory_section(output_dir: Path, cfg: MemoryConfig) -> str:
    """Compose the full narrative-memory section for prompt injection.

    Returns a single string (header + non-empty blocks + continuity
    instructions), or ``""`` when nothing is tracked yet. Because it collapses
    to an empty string, a show with memory disabled or with empty trackers
    injects *nothing* — the prompt renders exactly as before.
    """
    ctx = get_memory_context(output_dir, cfg)
    # The theme block stays out of the prompt (see
    # engine.tesla_memory.THEME_BLOCK_IN_PROMPT for the measurements).
    parts = [b for b in (
        ctx["narrative_status_block"],
        ctx["performance_signals_block"],
        ctx["theme_context_block"] if THEME_BLOCK_IN_PROMPT else "",
    ) if b]
    if not parts:
        return ""
    header = f"### {cfg.label} NARRATIVE & PERFORMANCE MEMORY (high priority — continuity + listener value)"
    return "\n".join([header, "", *parts, "", _SECTION_INSTRUCTIONS])


# ---------------------------------------------------------------------------
# Generic hook helpers (thin per-show hooks call these)
# ---------------------------------------------------------------------------

# The single template-var key the digest/podcast prompts reference.
SECTION_VAR = "narrative_memory_section"


def memory_pre_fetch(config, slug: str) -> Dict[str, str]:
    """Return ``{SECTION_VAR: <section>}`` for a show's pre_fetch hook.

    Always returns the key (empty string when memory is disabled / unconfigured /
    empty) so the prompt's ``{narrative_memory_section}`` placeholder never
    KeyErrors. Gated on ``config.memory_enabled``.
    """
    if not getattr(config, "memory_enabled", False):
        return {SECTION_VAR: ""}
    cfg = get_config(slug)
    if cfg is None:
        return {SECTION_VAR: ""}
    try:
        out_dir = Path(config.episode.output_dir)
        return {SECTION_VAR: build_memory_section(out_dir, cfg)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("%s memory pre_fetch failed (non-fatal): %s", slug, exc)
        return {SECTION_VAR: ""}


def memory_post_generate(config, slug: str, digest_text: str, episode_num: int) -> None:
    """Mine themes from the just-generated digest into the show's theme history.

    No-op unless ``config.memory_enabled`` and the show is configured.
    """
    if not getattr(config, "memory_enabled", False):
        return
    cfg = get_config(slug)
    if cfg is None:
        return
    try:
        out_dir = Path(config.episode.output_dir)
        update_theme_history_from_digest(out_dir, cfg, digest_text, episode_num)
        # Auto-advance per-program "last covered on air" freshness (June
        # 2026, ported from Tesla) — curated status text stays
        # operator-only via scripts/update_tesla_narrative.py --slug.
        from datetime import date as _date
        auto_update_narrative_from_digest(
            out_dir, cfg, digest_text, episode_num, _date.today().isoformat(),
        )
        update_statuses_from_ledger(
            out_dir, cfg, episode_num, _date.today().isoformat(),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("%s memory post_generate failed (non-fatal): %s", slug, exc)


# ---------------------------------------------------------------------------
# Per-show memory configuration registry
# ---------------------------------------------------------------------------

def get_config(slug: str):
    """Return the MemoryConfig for a show slug, or None if it has none."""
    return SHOW_MEMORY_CONFIGS.get(slug)


def _prog(
    display_name: str,
    status: str,
    questions: List[str],
    confidence: str = "medium",
    *,
    mention_pattern: str | None = None,
) -> Dict[str, Any]:
    prog: Dict[str, Any] = {
        "display_name": display_name,
        "status": status,
        "last_major_update_episode": None,
        "last_major_update_date": "",
        "key_open_questions": questions,
        "show_confidence": confidence,
        "notable_claims": [],
    }
    # Optional precision override for collision-prone names (e.g. "Cursor"
    # matching mouse-cursor prose). Stored on the program so the live
    # tracker JSON carries it after merge-on-load.
    if mention_pattern:
        prog["mention_pattern"] = mention_pattern
    return prog


SHOW_MEMORY_CONFIGS: Dict[str, MemoryConfig] = {
    "models_agents": MemoryConfig(
        slug="models_agents",
        label="MODELS & AGENTS",
        file_prefix="models_agents",
        default_programs={
            "frontier_llms": _prog(
                "Frontier Models",
                "Closed frontier models (GPT, Claude, Gemini, Grok) trading capability and price leads.",
                ["Next frontier release cadence", "Capability gains vs cost trajectory"],
            ),
            "open_weights": _prog(
                "Open-Weight Models",
                "Open-weight families (Llama, Mistral, Qwen, DeepSeek, Gemma) narrowing the gap with closed frontier.",
                ["Open vs closed performance gap", "Licensing / commercial terms"],
            ),
            "agentic_systems": _prog(
                "Agents & Tool Use",
                "Autonomous agents, tool use, and the MCP / interoperability layer maturing.",
                ["Reliability of long-horizon agents", "Standardization of agent/tool protocols"],
                confidence="low-medium",
            ),
            "reasoning_models": _prog(
                "Reasoning Models",
                "Reasoning / 'thinking' models and test-time compute.",
                ["Reasoning cost vs benefit", "Benchmark gains vs real-world value"],
            ),
            "ai_compute": _prog(
                "AI Compute & Inference",
                "AI hardware and inference economics (NVIDIA, custom silicon, falling token costs).",
                ["Inference cost curve", "Compute supply constraints"],
            ),
            "ai_safety_policy": _prog(
                "Safety & Policy",
                "AI safety, evaluation, and regulation.",
                ["US/EU regulatory trajectory", "Evaluation / safety standardization"],
                confidence="low",
            ),
        },
        theme_keywords=[
            "gpt", "claude", "gemini", "grok", "llama", "mistral", "qwen", "deepseek",
            "agent", "mcp", "reasoning", "inference", "fine-tun", "open-weight", "open weight",
            "benchmark", "multimodal", "context window", "rag", "embedding", "nvidia", "gpu",
            "safety", "alignment", "training", "tokens", "open source",
        ],
    ),
    "fascinating_frontiers": MemoryConfig(
        slug="fascinating_frontiers",
        label="FASCINATING FRONTIERS",
        file_prefix="fascinating_frontiers",
        default_programs={
            "starship_mars": _prog(
                "Starship & Mars",
                "SpaceX Starship development and the long path toward Mars.",
                ["Orbital refueling + rapid reuse cadence", "Crewed Mars timeline"],
                confidence="low-medium",
            ),
            "artemis_moon": _prog(
                "Artemis & the Moon",
                "NASA Artemis and the crewed return to the Moon.",
                ["Crewed landing schedule", "Lander + Gateway readiness"],
            ),
            "jwst_exoplanets": _prog(
                "JWST & Exoplanets",
                "JWST observations and exoplanet / atmosphere characterization.",
                ["Biosignature detection prospects", "Early-universe galaxy findings"],
            ),
            "commercial_spaceflight": _prog(
                "Commercial Spaceflight",
                "Commercial LEO, constellations, and private crewed flight.",
                ["Commercial station succession to ISS", "Launch cadence + cost"],
            ),
            "deep_space_probes": _prog(
                "Robotic Exploration",
                "Robotic exploration: Mars rovers, sample return, and outer-planet missions.",
                ["Mars Sample Return path", "Ocean-world (Europa/Enceladus) findings"],
            ),
            "cosmology_astrophysics": _prog(
                "Cosmology & Astrophysics",
                "Cosmology, black holes, gravitational waves, and dark matter/energy.",
                ["Hubble-tension resolution", "Dark matter / energy constraints"],
                confidence="low",
            ),
        },
        theme_keywords=[
            "starship", "spacex", "mars", "artemis", "moon", "lunar", "nasa", "jwst", "webb",
            "exoplanet", "telescope", "rocket", "launch", "orbit", "satellite", "rover",
            "asteroid", "comet", "black hole", "galaxy", "gravitational wave", "dark matter",
            "dark energy", "cosmolog", "probe", "mission", "astronaut", "neutron star",
        ],
    ),
    "spacex": MemoryConfig(
        slug="spacex",
        label="SPACEX",
        file_prefix="spacex",
        default_programs={
            "starship": _prog(
                "Starship",
                "Flight-test campaign ongoing at Starbase; booster catch and full reuse remain the program's central goals.",
                ["Full and rapid reuse cadence", "Orbital refueling demonstration timeline"],
                confidence="low-medium",
            ),
            "starlink": _prog(
                "Starlink",
                "Constellation expanding; direct-to-cell service rolling out with carrier partners.",
                ["Subscriber growth and profitability", "Direct-to-cell capability ramp"],
            ),
            "falcon_reuse": _prog(
                "Falcon Launch Cadence & Reuse",
                "Falcon 9 flying at record cadence; booster reuse counts keep climbing.",
                ["Annual launch-rate ceiling", "Booster life limits"],
            ),
            "dragon_crew": _prog(
                "Dragon & Crew Missions",
                "Crew and cargo rotations continuing; private and commercial missions in the manifest.",
                ["Commercial-station support role", "Dragon fleet life-extension"],
            ),
            "raptor_engines": _prog(
                "Raptor Engine Program",
                "Raptor iterations driving cost and thrust improvements for Starship.",
                ["Production rate vs Starship demand", "Cost-per-engine trajectory"],
            ),
            "mars_program": _prog(
                "Mars Ambitions",
                "Uncrewed Mars mission targets discussed; architecture depends on Starship + refueling milestones.",
                ["First uncrewed launch window attempt", "ISRU and landing-site progress"],
                confidence="low",
            ),
            "public_markets": _prog(
                "SPCX & Public Markets",
                "Listed on Nasdaq June 12, 2026 (SPCX) at $135/share — the largest IPO in history (~$75B raised, ~$1.8T valuation at pricing); closed day one around $161 (+19%). Dual-class structure leaves Musk a controlling majority of voting power; prospectus showed ~$18.7B 2025 revenue with Starlink ~2/3 of it and profitable, launch/Starship still loss-making.",
                ["First earnings report as a public company", "Index inclusion timeline", "Lockup expiry and insider-sale dates"],
            ),
            "xai_grok_compute": _prog(
                "xAI / Grok / Colossus",
                "xAI's Grok models and Colossus-class datacenters sit on the Musk compute stack increasingly fused with SpaceX/Starlink (orbital data centers, AI satellites, IPO AI-infrastructure spend).",
                [
                    "How Starlink/SpaceX backhaul and orbital compute tie into xAI training/inference",
                    "Colossus power, interconnect, and next-cluster scale",
                    "Grok capability and distribution moves that matter to the SpaceX stack",
                ],
                confidence="low-medium",
                mention_pattern=(
                    r"\bxai\b|\bgrok\b|\bcolossus\b|\borbital data center\b|"
                    r"\bai satellites?\b|\bmusk compute\b"
                ),
            ),
            "cursor_ai": _prog(
                "Cursor / Anysphere",
                "Cursor (Anysphere) is the AI code editor where Grok and other frontier models reach developers — a distribution and product window into the xAI/Grok side of the SpaceX↔compute story.",
                [
                    "Grok (and other model) availability and quality inside Cursor",
                    "Cursor product/agent releases that change how xAI models are used",
                    "Any SpaceX/xAI/Anysphere partnership or distribution news",
                ],
                confidence="low-medium",
                # Bare "cursor" false-positives on mouse-cursor prose — require
                # AI/editor/Anysphere/Grok context or cursor.com.
                mention_pattern=(
                    r"\banysphere\b|\bcursor\.com\b|"
                    r"\bcursor\b.{0,48}\b(?:ai|anysphere|editor|grok|agent|tab|composer)\b|"
                    r"\b(?:ai|anysphere|editor|grok)\b.{0,48}\bcursor\b"
                ),
            ),
            "starshield_gov": _prog(
                "Starshield & National Security",
                "Government/national-security Starlink variant and related contracts.",
                ["Contract awards and constellation role", "Civil vs government constellation separation"],
                confidence="low-medium",
            ),
            "launch_infrastructure": _prog(
                "Launch Infrastructure",
                "Pads, towers, Gigabay, Mechazilla, and production tooling that set cadence.",
                ["Pad/tower readiness vs flight rate", "Gigabay and production bottlenecks"],
                confidence="medium",
            ),
        },
        theme_keywords=[
            "starship", "starbase", "starlink", "falcon", "dragon", "raptor",
            "booster", "launch", "landing", "catch", "orbit", "refueling",
            "mars", "faa", "pad", "merlin", "fairing", "direct-to-cell",
            "xai", "grok", "colossus", "starshield", "cursor", "anysphere",
            "gigabay", "mechazilla",
        ],
    ),
    "planetterrian": MemoryConfig(
        slug="planetterrian",
        label="PLANETTERRIAN",
        file_prefix="planetterrian",
        default_programs={
            "aging_biology": _prog(
                "Aging & Longevity Biology",
                "Cellular aging, senescence, and interventions that target the biology of aging.",
                ["Which interventions translate to humans", "Reliable aging biomarkers"],
                confidence="low-medium",
            ),
            "neuroscience_brain": _prog(
                "Neuroscience & the Brain",
                "Cognition, brain aging, and neurodegeneration.",
                ["Alzheimer's mechanism + therapy progress", "How reversible is brain aging"],
            ),
            "microbiome": _prog(
                "Microbiome",
                "The gut microbiome and its links to health and disease.",
                ["Causation vs correlation", "Therapeutic microbiome modulation"],
                confidence="low",
            ),
            "regenerative_medicine": _prog(
                "Regenerative Medicine",
                "Stem cells, cellular reprogramming, and tissue regeneration.",
                ["Partial-reprogramming safety", "Organ/tissue regeneration timelines"],
                confidence="low",
            ),
            "sleep_metabolic": _prog(
                "Sleep, Circadian & Metabolic Health",
                "Sleep, circadian biology, and metabolic health.",
                ["Sleep's causal role in aging/disease", "Circadian interventions that work"],
            ),
            "genetics_genomics": _prog(
                "Genetics & Genomics",
                "Genetics, gene editing, and the genomics of health.",
                ["In-vivo gene-editing safety/efficacy", "Polygenic risk in practice"],
            ),
        },
        theme_keywords=[
            "aging", "longevity", "senescen", "senolytic", "neuroscience", "brain", "cogniti",
            "alzheimer", "neurodegenerat", "microbiome", "gut", "stem cell", "reprogramming",
            "regenerat", "sleep", "circadian", "metabolic", "genetic", "genom", "gene editing",
            "crispr", "epigenetic", "mitochond", "inflammation", "nutrition", "clinical trial",
        ],
    ),
    # July 24 2026 expansion — the three shows without narrative memory.
    # MIT keeps its bespoke investment_tracker (trades/lessons) untouched;
    # this layer tracks the MARKET NARRATIVES the show teaches against, the
    # dimension the trade ledger can't hold. Seeded conservatively per the
    # Phase-3 rule: factual program status, no speculative claims.
    "modern_investing": MemoryConfig(
        slug="modern_investing",
        label="MODERN INVESTING",
        file_prefix="modern_investing",
        default_programs={
            "rate_cycle": _prog(
                "Central-Bank Rate Cycle",
                "Fed and Bank of Canada policy path — the macro backdrop every "
                "episode's Market Pulse reads against.",
                ["Timing and size of the next Fed/BoC moves",
                 "How rate-sensitive sectors reprice on each decision"],
            ),
            "ai_infrastructure_trade": _prog(
                "AI-Infrastructure Trade",
                "The AI capex build-out (chips, data centers, power) as a "
                "market-leadership theme.",
                ["Whether AI capex momentum persists or unwinds",
                 "Which second-order names benefit next"],
                confidence="low-medium",
            ),
            "canadian_wealth_mechanics": _prog(
                "Canadian Wealth Mechanics",
                "TFSA/RRSP/FHSA mechanics and TSX dynamics — the show's "
                "Canadian-listener education spine.",
                ["Annual contribution-room changes",
                 "TSX sector leadership shifts"],
                confidence="high",
            ),
            "crypto_adoption": _prog(
                "Crypto & Digital Assets",
                "Bitcoin/crypto market structure and mainstream adoption.",
                ["ETF flows and institutional adoption",
                 "Regulatory clarity in the US and Canada"],
                confidence="low",
            ),
            "practice_portfolio": _prog(
                "Practice Portfolio Journey",
                "The show's own simulated $1,000-per-trade record — the "
                "longitudinal teaching artifact (results live in the "
                "investment tracker; this tracks the STORY arc).",
                ["Whether the matched-window alpha becomes significant",
                 "Which taught rules prove to have real edge"],
                confidence="high",
            ),
        },
        theme_keywords=[
            "tfsa", "rrsp", "fhsa", "etf", "dividend", "rate cut", "rate hike",
            "earnings", "tsx", "nasdaq", "s&p", "crypto", "bitcoin", "bank of canada",
            "fed", "inflation", "recession", "momentum", "volatility", "stop-loss",
            "diversif", "index fund", "options", "bond", "yield",
        ],
    ),
    "dp_pod": MemoryConfig(
        slug="dp_pod",
        label="THE DP POD",
        file_prefix="dp_pod",
        default_programs={
            "clean_energy_buildout": _prog(
                "Clean-Energy Build-Out",
                "The global renewables/storage build-out — the show's most "
                "recurrent progress arc.",
                ["Grid-scale storage cost curve",
                 "Which regions hit renewable-majority milestones next"],
            ),
            "global_health_progress": _prog(
                "Global Health Progress",
                "Disease elimination, vaccine rollouts, and clinical "
                "breakthroughs with named actors and numbers.",
                ["Malaria/polio elimination timelines",
                 "Which trial results translate into deployed care"],
            ),
            "conservation_recoveries": _prog(
                "Conservation Recoveries",
                "Species rebounds and ecosystem restoration wins.",
                ["Which recovery programs sustain their gains",
                 "Marine protection expansion"],
                confidence="low-medium",
            ),
            "science_frontier": _prog(
                "Science Frontier",
                "Fundamental science advances the hosts unpack for agency — "
                "materials, space, computing.",
                ["Which lab results reach real deployment",
                 "Fusion / advanced-materials milestones"],
                confidence="low",
            ),
            "listener_levers": _prog(
                "The Lever Track Record",
                "The individual actions ('The Lever') the show has recommended, "
                "with honest numbers.",
                ["Which levers listeners actually report acting on",
                 "Cumulative impact framing that stays honest"],
                confidence="high",
            ),
        },
        theme_keywords=[
            "solar", "wind", "battery", "storage", "renewable", "vaccine", "malaria",
            "conservation", "species", "restoration", "breakthrough", "clinical trial",
            "emissions", "recovery", "milestone", "lever", "fusion", "grid",
            "rewilding", "clean energy", "carbon", "biodiversity",
        ],
    ),
    # Aug 2026 expansion (operator-directed): env_intel and omni_view were
    # the two remaining news-driven shows without narrative memory — and
    # both are longitudinal by nature. EI's compliance beats ARE multi-year
    # regulatory arcs (a consultation today is a gazetted rule next year);
    # OV's world-news stories run for months and its Steel Man format
    # benefits most from knowing where each arc stood last time. Seeded
    # conservatively: arc descriptions + open questions, no speculative
    # status claims — statuses accrue from coverage via
    # auto_update_narrative_from_digest.
    "env_intel": MemoryConfig(
        slug="env_intel",
        label="ENVIRONMENTAL INTELLIGENCE",
        file_prefix="env_intel",
        default_programs={
            "federal_assessment_reform": _prog(
                "Federal Impact Assessment & Permitting",
                "The IAA-era assessment and permitting regime for major "
                "projects — timelines, jurisdictional friction, and how "
                "approvals actually move.",
                ["How assessment timelines change for major projects",
                 "Where federal-provincial jurisdiction friction lands"],
            ),
            "pfas_contaminants": _prog(
                "PFAS & Emerging Contaminants",
                "The regulatory arc for PFAS and other emerging "
                "contaminants under CEPA — reporting, listing, and "
                "remediation practice.",
                ["Scope and timing of class-based PFAS requirements",
                 "What reporting obligations reach practitioners first"],
            ),
            "carbon_pricing": _prog(
                "Carbon Pricing & Industrial Emissions",
                "Federal and provincial carbon-pricing systems and "
                "industrial emissions rules as they bind operators.",
                ["How output-based systems evolve per province",
                 "Which compliance deadlines bind operators next"],
            ),
            "species_habitat": _prog(
                "Species at Risk & Habitat Protection",
                "SARA listings, habitat orders, and the project-level "
                "practice they drive.",
                ["Which listings change project screening practice",
                 "How habitat protection orders are enforced"],
            ),
            "water_effluent": _prog(
                "Water & Effluent Regulation",
                "Effluent regulations, groundwater permitting, and "
                "monitoring practice across provinces.",
                ["Where effluent limits tighten next",
                 "How monitoring expectations shift for practitioners"],
            ),
        },
        theme_keywords=[
            "cepa", "pfas", "carbon", "emission", "assessment", "permit",
            "effluent", "groundwater", "remediation", "contamin", "habitat",
            "species", "consultation", "gazette", "compliance",
        ],
    ),
    "omni_view": MemoryConfig(
        slug="omni_view",
        label="OMNI VIEW",
        file_prefix="omni_view",
        default_programs={
            "us_china": _prog(
                "US-China Relations",
                "The trade, technology, and security relationship between "
                "the US and China — the axis many other stories bend "
                "around.",
                ["Where trade and export-control policy moves next",
                 "How the technology decoupling actually plays out"],
            ),
            "russia_ukraine": _prog(
                "Russia-Ukraine War",
                "The war and the diplomacy around it — battlefield, "
                "sanctions, and negotiation tracks.",
                ["What shifts the battlefield or negotiation calculus",
                 "How sanctions regimes evolve and leak"],
            ),
            "middle_east": _prog(
                "Middle East Realignment",
                "Regional conflicts and diplomatic realignment across the "
                "Middle East.",
                ["Which ceasefire and normalization tracks hold",
                 "How regional powers reposition"],
            ),
            "global_trade": _prog(
                "Global Trade & Tariffs",
                "Tariff regimes, supply-chain shifts, and the trade "
                "architecture underneath them.",
                ["Where tariff escalation lands next",
                 "Which supply chains actually move"],
            ),
            "ai_governance": _prog(
                "AI Governance",
                "How governments regulate, adopt, and compete over AI.",
                ["Which jurisdictions' rules bind first",
                 "How compute and model access get governed"],
            ),
        },
        theme_keywords=[
            "china", "russia", "ukraine", "tariff", "sanction", "election",
            "ceasefire", "diplomac", "trade", "nato", "regulation",
            "parliament", "treaty", "summit",
        ],
    ),
    # Age of AI does NOT run through run_show (Nerra Voices pipeline), so the
    # digest-driven hooks never fire — its memory feeds the interview
    # pipeline instead (pipelines/voices/common.py:episode_memory_block reads
    # the committed summaries file for guest/topic continuity). The registry
    # entry gives it the narrative page, the Story Tracker button, and
    # nightly OP3 performance signals once downloads accrue.
    "age_of_ai": MemoryConfig(
        slug="age_of_ai",
        label="THE AGE OF AI",
        file_prefix="age_of_ai",
        default_programs={
            "interview_chronicle": _prog(
                "Interview Chronicle",
                "The growing record of real practitioners interviewed about "
                "living and working through the AI age (Ep1: Patrick Novak, "
                "2026-07-20).",
                ["Which vantage points are still missing from the chronicle",
                 "Recurring tensions guests independently raise"],
                confidence="high",
            ),
            "ai_hosted_format": _prog(
                "AI-Hosted Format",
                "Mira's AI-documentarian format — disclosed AI host, verbatim "
                "guest words, two human gates before publish.",
                ["Guest comfort and booking rate over time",
                 "Which narration beats listeners respond to"],
            ),
        },
        theme_keywords=[
            "interview", "guest", "career", "workflow", "automation", "adoption",
            "displacement", "augment", "creativity", "trust", "disclosure",
        ],
    ),
    # Nerra Voices (Sept 2026): Age of AI's sister interview show — same
    # Mira pipeline (pipelines/voices/, keyed on the `show` column), same
    # memory surface (episode_memory_block(show="nerra_voices") reads its
    # own summaries file). Registered the same data-only way: the
    # narrative page / OP3 trackers no-op until a tracker is committed
    # under digests/nerra_voices/.
    "nerra_voices": MemoryConfig(
        slug="nerra_voices",
        label="NERRA VOICES",
        file_prefix="nerra_voices",
        default_programs={
            "voices_chronicle": _prog(
                "Voices Chronicle",
                "The growing record of real people interviewed live about "
                "the work they've chosen — founders, clinicians, "
                "tradespeople, teachers, artists, organizers.",
                ["Which crafts, missions and communities are still missing",
                 "Recurring lessons guests independently say they learned "
                 "the hard way"],
                confidence="medium",
            ),
            "ai_hosted_format": _prog(
                "AI-Hosted Format",
                "Mira's disclosed-AI documentarian format applied to a "
                "no-AI-angle show — verbatim guest words, two human gates "
                "before publish.",
                ["Whether guests engage differently when AI is not the topic",
                 "Booking rate from the Producer inbox vs the apply form"],
            ),
        },
        theme_keywords=[
            "interview", "guest", "craft", "career", "founder", "community",
            "mission", "apprentice", "teacher", "clinic", "trade", "lesson",
        ],
    ),
    # Aug 2026 field review: the show's spine IS a two-year longitudinal
    # story (the first Canadian campaign to finish the Vendée Globe,
    # 12 Nov 2028) — the exact shape this engine chronicles. Seeded from
    # web-verified facts only (routedurhum.com / imoca.org /
    # vendeeglobe.org, Aug 2026); statuses dated so plan-decay is visible.
    "offshore_north": MemoryConfig(
        slug="offshore_north",
        label="OFFSHORE NORTH",
        file_prefix="offshore_north",
        default_programs={
            "road_to_rhum": _prog(
                "EMIRA IV — Road to the Route du Rhum",
                "Departed Collingwood 8-9 Aug 2026 (earlier than the "
                "published mid-August plan); transatlantic delivery to "
                "France, then Route du Rhum prep. Race starts 1 Nov 2026, "
                "Saint-Malo — Shawyer's first solo transatlantic on a "
                "foiling IMOCA.",
                ["Where the boat is right now (position decays weekly)",
                 "Refit scope and shore base in France"],
                confidence="high",
            ),
            "vg2028_qualification": _prog(
                "Vendée Globe 2028 Qualification",
                "Published outline (imoca.org / vendeeglobe.org): one "
                "Grade 2 solo race finished on the race boat within 2x the "
                "winner's time, top-37 Globe Series cut, 40-boat cap; "
                "registration opened 16 Feb 2026.",
                ["What the campaign has banked vs what remains",
                 "Which designated races Shawyer will enter"],
                confidence="high",
            ),
            "fleet_2028_cycle": _prog(
                "The 2028 Fleet Arms Race",
                "New-generation builds entering the water through 2026-27 "
                "(Simon's Groupe Dubreuil II launched Aug 2026); the cycle "
                "races in the shadow of Charlie Dalin's death (11 Jun 2026).",
                ["Which campaigns build new vs optimise proven hulls",
                 "Who emerges as the cycle's favourite"],
            ),
            "canadian_lineage": _prog(
                "The Canadian Lineage",
                "Birch (won the first Route du Rhum, 1978, by 98 seconds) — "
                "Roufs (lost in the 1996-97 Vendée) — Hatfield — Shawyer. "
                "No Canadian has completed the Vendée Globe.",
                ["Canadian media and public attention as the campaign grows",
                 "Youth Pathway Programme progress"],
                confidence="high",
            ),
        },
        theme_keywords=[
            "imoca", "vendée", "vendee", "route du rhum", "foil", "shawyer",
            "emira", "qualification", "globe series", "transat", "solo",
            "saint-malo", "refit", "collingwood", "atlantic", "southern ocean",
            "class40", "ultim", "défi azimut", "defi azimut",
        ],
    ),
    # ---- Sep 2026 new shows (docs/new_shows_plan_2026_09_22.md §4) ----
    # Seeded with status only — no forecasts. Injection is gated on
    # memory_enabled in each show YAML; A/B-listen per landmine #17.
    "ai_chips": MemoryConfig(
        slug="ai_chips",
        label="AI CHIPS & DATA CENTRES",
        file_prefix="ai_chips",
        default_programs={
            "nvidia_roadmap": _prog(
                "NVIDIA Roadmap",
                "NVIDIA's accelerator generations, systems and annual cadence.",
                ["Next-generation ship dates vs announced", "System-level (rack) vs chip-level launches"],
            ),
            "tsmc_nodes_packaging": _prog(
                "TSMC Nodes & Packaging",
                "Leading-edge process nodes and advanced packaging capacity (CoWoS and successors).",
                ["Packaging capacity vs accelerator demand", "Overseas fab ramp timing"],
            ),
            "hbm_supply": _prog(
                "HBM Supply",
                "High-bandwidth memory supply from SK hynix, Samsung and Micron.",
                ["Generation transitions", "Allocation and pricing"],
            ),
            "hyperscaler_capex": _prog(
                "Hyperscaler Capex",
                "Data-centre capital spending disclosed by the largest cloud and AI operators.",
                ["Guidance revisions", "Capex vs depreciation"],
            ),
            "gigawatt_sites": _prog(
                "Gigawatt-Scale Sites",
                "The largest AI campuses (e.g. Stargate, Colossus) — announced, under construction, energized.",
                ["Energization dates vs announcements", "Site cancellations or delays"],
                confidence="low-medium",
            ),
            "grid_and_power": _prog(
                "Grid & Power",
                "Interconnection queues, on-site generation and power purchase deals for data centres.",
                ["Interconnection wait times", "Gas, nuclear and renewable supply deals"],
            ),
            "export_controls": _prog(
                "Export Controls",
                "US and allied export rules on AI chips and chipmaking equipment.",
                ["Rule changes and effective dates", "Licensing outcomes"],
            ),
            "custom_silicon": _prog(
                "Custom Silicon",
                "Hyperscaler in-house accelerators (TPU, Trainium, MTIA, Maia) and merchant alternatives.",
                ["Custom share of deployed compute", "New generations"],
                confidence="low-medium",
            ),
        },
        theme_keywords=[
            "nvidia", "amd", "intel", "tsmc", "samsung", "sk hynix", "micron", "broadcom",
            "hbm", "cowos", "packaging", "gpu", "accelerator", "tpu", "trainium",
            "data center", "data centre", "gigawatt", "megawatt", "cooling", "grid",
            "interconnect", "export control", "fab", "wafer", "capex", "stargate", "colossus",
        ],
    ),
    "mag7": MemoryConfig(
        slug="mag7",
        label="MAG 7",
        file_prefix="mag7",
        default_programs={
            "ai_capex": _prog(
                "AI Capex Race",
                "Capital spending on AI infrastructure across Alphabet, Amazon, Meta and Microsoft, and NVIDIA's revenue from it.",
                ["Guidance changes at earnings", "Return on AI spend"],
            ),
            "antitrust": _prog(
                "Antitrust & Regulation",
                "US and EU antitrust cases and digital-markets rules touching the seven companies.",
                ["Court rulings and remedies", "EU DMA enforcement"],
            ),
            "earnings_cycle": _prog(
                "Earnings Cycle",
                "Quarterly results and guidance for the seven companies.",
                ["Next reporting dates", "Guidance vs consensus as reported"],
            ),
            "cloud_share": _prog(
                "Cloud Platforms",
                "AWS, Azure and Google Cloud growth and AI workloads.",
                ["Cloud growth rates as reported", "AI share of cloud revenue"],
                confidence="low-medium",
            ),
            "devices": _prog(
                "Devices & Platforms",
                "Apple hardware, Android, Meta devices and platform changes.",
                ["Launch cycles", "App-store and platform rules"],
            ),
        },
        theme_keywords=[
            "alphabet", "google", "amazon", "aws", "apple", "iphone", "meta", "microsoft",
            "azure", "nvidia", "tesla", "earnings", "guidance", "capex", "antitrust",
            "doj", "ftc", "european commission", "cloud", "ai", "buyback", "dividend",
        ],
    ),
    "longevity": MemoryConfig(
        slug="longevity",
        label="LONGEVITY WEEKLY",
        file_prefix="longevity",
        default_programs={
            "tame_metformin": _prog(
                "TAME / Metformin",
                "The Targeting Aging with Metformin trial and the case for aging as an indication.",
                ["Funding and enrolment status", "Regulatory framing"],
                confidence="low",
            ),
            "rapamycin_trials": _prog(
                "Rapamycin & mTOR",
                "Human trials of rapamycin and mTOR inhibitors for aging-related outcomes.",
                ["Published human results", "Dosing-safety findings"],
            ),
            "partial_reprogramming": _prog(
                "Partial Reprogramming",
                "Cellular reprogramming approaches to rejuvenation and the companies pursuing them.",
                ["First human trials", "Safety evidence"],
                confidence="low",
            ),
            "senolytics": _prog(
                "Senolytics",
                "Drugs that clear senescent cells and their clinical results.",
                ["Trial readouts", "Which indications show effect"],
            ),
            "glp1_and_aging": _prog(
                "GLP-1s & Aging",
                "Evidence on GLP-1 drugs beyond weight loss: cardiovascular, kidney, brain outcomes.",
                ["Outcome-trial readouts", "Mechanism vs weight-loss effect"],
            ),
            "epigenetic_clocks": _prog(
                "Aging Clocks",
                "Epigenetic and other biomarkers of biological age and their validation.",
                ["Validation against outcomes", "Regulatory acceptance"],
                confidence="low-medium",
            ),
        },
        theme_keywords=[
            "aging", "ageing", "longevity", "senescen", "rapamycin", "mtor", "metformin",
            "nad", "reprogramming", "epigenetic", "clock", "healthspan", "lifespan",
            "glp-1", "semaglutide", "trial", "biomarker", "autophagy", "mitochond",
        ],
    ),
    "peptides": MemoryConfig(
        slug="peptides",
        label="PEPTIDES WEEKLY",
        file_prefix="peptides",
        default_programs={
            "glp1_class": _prog(
                "GLP-1 Class",
                "GLP-1 and multi-agonist peptide drugs: approvals, trials, supply and pricing.",
                ["New approvals and indications", "Supply and compounding status"],
            ),
            "regulatory_actions": _prog(
                "Regulatory Actions",
                "FDA, Health Canada and other regulators' actions on peptide drugs and compounding.",
                ["Compounding rules", "Warning letters and enforcement"],
            ),
            "peptide_manufacturing": _prog(
                "Peptide Manufacturing",
                "How therapeutic peptides are made and the capacity to make them.",
                ["Capacity expansions", "Oral and long-acting formulations"],
                confidence="low-medium",
            ),
            "grey_market": _prog(
                "Grey Market",
                "Unapproved 'research use only' peptides sold to consumers, and enforcement against them.",
                ["Enforcement actions", "Documented harms"],
                confidence="low",
            ),
        },
        theme_keywords=[
            "peptide", "glp-1", "semaglutide", "tirzepatide", "retatrutide", "insulin",
            "fda", "health canada", "compounding", "trial", "approval", "oral", "injection",
            "bpc-157", "research use", "amino acid",
        ],
    ),
    # Phase 2 (Mira's local shows). Seeded with standing local arcs only —
    # institutions and projects, no dates or outcomes; the tracker advances
    # each program from the digests (auto_update_narrative_from_digest).
    "vancouver": MemoryConfig(
        slug="vancouver",
        label="VANCOUVER",
        file_prefix="vancouver",
        default_programs={
            "city_council": _prog(
                "Vancouver City Council",
                "Council votes and debates on budget, zoning, policing and city services.",
                ["Budget and tax decisions", "Zoning and housing approvals"],
            ),
            "bc_government": _prog(
                "BC Government",
                "Provincial decisions that land in Metro Vancouver: housing, health, transit and budgets.",
                ["Legislation and announcements", "Campaign promises versus policy"],
            ),
            "housing": _prog(
                "Housing & Rent",
                "Housing supply, approvals, rents and affordability measures across Metro Vancouver.",
                ["Approvals and starts", "Rent and vacancy figures"],
            ),
            "transit": _prog(
                "Transit & Roads",
                "TransLink service, SkyTrain and bus projects, bridges and highways.",
                ["Project timelines", "Fares and service changes"],
            ),
            "public_safety": _prog(
                "Public Safety",
                "Policing, emergency response and public-safety decisions in the region.",
                ["Police and fire announcements", "Court outcomes"],
                confidence="low-medium",
            ),
            "local_sport": _prog(
                "Local Sport",
                "The Canucks, Whitecaps, BC Lions and other local teams.",
                ["Results and standings", "Roster and venue news"],
            ),
        },
        theme_keywords=[
            "council", "housing", "rent", "translink", "skytrain", "transit", "bridge",
            "police", "election", "budget", "school", "hospital", "canucks", "whitecaps",
            "lions", "port", "yvr", "downtown eastside",
        ],
    ),
    # Prediction Markets Daily (Phase 2b, plan §4.11): regulatory and court
    # arcs run for months (a filing today, a ruling next quarter), so the
    # tracker names the institutions and fights, never outcomes.
    "prediction_markets": MemoryConfig(
        slug="prediction_markets",
        label="PREDICTION MARKETS",
        file_prefix="prediction_markets",
        default_programs={
            "us_federal": _prog(
                "US Federal Regulation",
                "The CFTC's rules, advisories and approvals for event contracts, and federal legislation.",
                ["Rules and advisories", "Contract approvals and reviews"],
            ),
            "state_fights": _prog(
                "States and the Courts",
                "State gaming regulators and attorneys general against the exchanges, and the rulings.",
                ["Filings and injunctions", "Appeals and rulings"],
            ),
            "canada_intl": _prog(
                "Canada and International",
                "Canadian securities and gaming regulators and other countries' treatment of prediction markets.",
                ["Regulator statements", "Access and enforcement"],
                confidence="low-medium",
            ),
            "venues": _prog(
                "Venues and Products",
                "Kalshi, Polymarket, Manifold and new entrants: products, fees, access and market types.",
                ["Launches and new market types", "Partnerships and funding"],
            ),
            "integrity": _prog(
                "Market Integrity",
                "Manipulation, insider trading and resolution disputes, and what was decided about them.",
                ["Allegations and investigations", "Resolutions and outcomes"],
            ),
            "forecasting_research": _prog(
                "Forecasting and Research",
                "Accuracy studies, forecasting tournaments and research on how these markets work.",
                ["Published studies", "Tournament results"],
            ),
        },
        theme_keywords=[
            "cftc", "kalshi", "polymarket", "manifold", "metaculus", "event contract",
            "sports", "election", "court", "injunction", "state", "manipulation",
            "insider", "resolution", "liquidity", "forecast",
        ],
    ),
    "collingwood": MemoryConfig(
        slug="collingwood",
        label="COLLINGWOOD",
        file_prefix="collingwood",
        default_programs={
            "town_council": _prog(
                "Collingwood Council",
                "Town council votes and debates on budget, development, water and services.",
                ["Budget and tax decisions", "Development approvals"],
            ),
            "county_decisions": _prog(
                "Simcoe & Grey Counties",
                "County decisions that land in the south Georgian Bay towns.",
                ["Roads and services", "Planning decisions"],
            ),
            "development_growth": _prog(
                "Growth & Development",
                "Housing, waterfront and commercial development across the south Georgian Bay.",
                ["Approvals and appeals", "Infrastructure capacity"],
            ),
            "blue_mountain": _prog(
                "Blue Mountain & Tourism",
                "The resort, the seasons and the tourism economy of the bay.",
                ["Season openings and results", "Visitor and traffic effects"],
                confidence="low-medium",
            ),
            "health_and_schools": _prog(
                "Health & Schools",
                "Hospital, clinic and school decisions for the area.",
                ["Hospital redevelopment", "School capacity"],
                confidence="low-medium",
            ),
        },
        theme_keywords=[
            "council", "collingwood", "wasaga", "clearview", "blue mountain", "development",
            "water", "harbour", "hospital", "school", "county", "tourism", "ski", "budget",
        ],
    ),
}


def _register_omni_desk_memory() -> None:
    """The Omni View regional desks (Sep 2026, Phase 3): three or four
    seeded regional arcs each, named as institutions and conflicts — never
    outcomes (engine.omni_desks.Desk.arcs)."""
    from engine.omni_desks import DESKS
    for d in DESKS:
        SHOW_MEMORY_CONFIGS.setdefault(d.slug, MemoryConfig(
            slug=d.slug,
            label=d.name.upper().replace("&", "AND"),
            file_prefix=d.slug,
            default_programs={
                key: _prog(display, status, list(questions))
                for key, display, status, questions in d.arcs
            },
            theme_keywords=list(d.theme_keywords),
        ))


_register_omni_desk_memory()
