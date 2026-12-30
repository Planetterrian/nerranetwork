"""Post-generation digest validation for the podcast pipeline.

Catches within-episode problems (section overlap, missing sections, forbidden
content, story count shortfalls) before the digest is sent to TTS.

Usage:
    from engine.validation import validate_digest, ValidationConfig, SectionRule

    config = ValidationConfig(
        section_pairs=[("Top 10", "Takeover")],
        sections=[SectionRule("Top 10", min_items=6)],
        forbidden_patterns=[r"\\$\\d+\\.\\d+\\s*[+\\-]"],
    )
    passed, issues, exact_dups = validate_digest(digest_text, config)
"""

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from engine.utils import calculate_similarity


# Common English phrases that naturally repeat in podcast scripts and
# should never be flagged as repetition loops.
_REPETITION_ALLOWLIST = {
    # Articles / prepositions
    "in the", "of the", "and the", "for the", "on the", "at the",
    "to the", "is the", "is a", "this is", "it is", "that is",
    "one of the", "some of the", "a lot of",
    "going to", "want to", "have to", "need to",
    "according to", "out of", "over the", "from the",
    "in this", "with the", "by the", "that the", "as the",
    # Host attribution (Patrick/host script lines)
    "patrick the", "patrick this", "patrick it", "patrick a",
    "patrick so", "patrick now", "patrick and", "patrick but",
    # Podcast-common phrases
    "this week", "last week", "this year", "last year",
    "this morning", "right now", "let's talk",
    # Language-learning pedagogical phrases (Privet Russian, etc.)
    # These SHOULD repeat in educational content — they're teaching tools.
    "repeat after me", "it sounds like", "that means i",
    "sounds like the", "in russian we", "in russian the",
    "the russian word", "say it with", "try saying it",
    "let's practice", "one more time", "memory hook sounds",
    "hook sounds like", "now let's try",
}


def detect_phrase_repetition(
    text: str,
    *,
    min_phrase_words: int = 3,
    max_phrase_words: int = 6,
    max_allowed_repeats: int = 3,
    exempt_terms: tuple = (),
) -> List[Dict[str, Any]]:
    """Detect phrases repeated excessively in generated text.

    Uses a sliding n-gram window (``min_phrase_words``..``max_phrase_words``)
    and flags any n-gram whose occurrence count exceeds ``max_allowed_repeats``.
    Common English phrases from ``_REPETITION_ALLOWLIST`` are filtered out so
    they never trigger.

    Returns a list of ``{phrase, count, severity}`` dicts sorted by count
    descending.  Severity is ``"critical"`` for 6+ occurrences, ``"warning"``
    for 4-5.  Returns an empty list when nothing exceeds the threshold.

    ``exempt_terms`` (Nov 14 2026, a show's ``repetition_exempt_terms``):
    an n-gram that contains one of these whole-word terms is the show's
    beat vocabulary, not a loop. SpaceX's prompt REQUIRES the stage to be
    named on every landing or catch, so "super heavy booster" ran 24 times
    in Ep158 and fired the anti-repetition retry on 3 of 8 episodes — a
    second full script call (~6 minutes on the script model) that cannot
    remove a name the prompt demands. Empty = byte-identical behaviour.
    """
    if not text or not text.strip():
        return []

    # Tokenize: lowercase, strip punctuation, drop empties.
    tokens = [
        re.sub(r"[^\w']+", "", w).lower()
        for w in text.split()
    ]
    tokens = [t for t in tokens if t]
    if len(tokens) < min_phrase_words:
        return []

    # Aggregate n-gram counts across the requested window sizes.
    ngram_counts: Counter = Counter()
    for n in range(min_phrase_words, max_phrase_words + 1):
        if len(tokens) < n:
            break
        for i in range(len(tokens) - n + 1):
            phrase = " ".join(tokens[i : i + n])
            ngram_counts[phrase] += 1

    _exempt = [
        re.compile(r"(?:^| )" + re.escape(" ".join(
            re.sub(r"[^\w']+", "", w).lower() for w in str(term).split()
        ).strip()) + r"(?: |$)")
        for term in (exempt_terms or ()) if str(term).strip()
    ]
    violations: List[Dict[str, Any]] = []
    seen_phrases: set = set()
    for phrase, count in ngram_counts.most_common():
        if count <= max_allowed_repeats:
            break  # ordered descending — nothing more to find
        if phrase in _REPETITION_ALLOWLIST:
            continue
        if _exempt and any(rx.search(phrase) for rx in _exempt):
            continue
        # Skip phrases where all tokens are stopword-length (<=3 chars)
        if all(len(t) <= 3 for t in phrase.split()):
            continue
        # Skip phrases contained within an already-reported longer phrase.
        # This prevents a repeated 6-gram from also surfacing as its shorter
        # substrings (same underlying repetition, reported once).
        if any(phrase in longer for longer in seen_phrases):
            continue
        seen_phrases.add(phrase)
        severity = "critical" if count >= 6 else "warning"
        violations.append({
            "phrase": phrase,
            "count": count,
            "severity": severity,
        })

    violations.sort(key=lambda v: v["count"], reverse=True)
    return violations


_NUMBER_WORDS = frozenset(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million "
    "billion trillion point percent dollars".split())


def beyond_source(reps: List[Dict[str, Any]], text: str, source: str, *, least: int = 6) -> List[Dict[str, Any]]:
    """Those of *reps* (:func:`detect_phrase_repetition` on *text*) that
    *text* says at least *least* times more often than *source*, the finished
    stories it reads aloud (Dec 30 2026, ``reading_copy`` shows).

    Such a script says "according to" as often as its stories do, behind a
    speaker label that made a loop of it ("patrick according to" 7x), and a
    year in words has its digits in the source. Three of the first eight days
    were drawn a second time for nothing. An empty *source* returns *reps*.
    """
    if not source:
        return reps

    def _run(t: str) -> str:
        words = (re.sub(r"[^\w']+", "", w).lower() for w in re.sub(r"(?m)^\s*\w+:\s", "", t).split())
        return f" {' '.join(w for w in words if w)} ".replace(" ", "  ")

    said, read = _run(text), _run(source)

    def _extra(phrase: str) -> int:
        key = f" {phrase} ".replace(" ", "  ")
        return said.count(key) - read.count(key)

    def _a_number(phrase: str) -> bool:
        words = phrase.split()
        return 2 * sum(w in _NUMBER_WORDS for w in words) >= len(words)

    return [r for r in reps if not _a_number(r["phrase"]) and _extra(r["phrase"]) >= least]


logger = logging.getLogger(__name__)


@dataclass
class SectionRule:
    """Validation rule for a named section."""
    name: str
    # Regex to locate the section in the digest
    pattern: str = ""
    min_items: int = 0
    max_items: int = 0  # 0 = no max
    # Minimum prose length (chars) for PROSE sections that have no list
    # items (e.g. MAB's "The Big Story" is 8-12 sentences, not bullets).
    # Counting ``**bold**`` items there always returns 0 and falsely trips
    # the structural-retry. 0 = disabled (item-count validation only).
    min_chars: int = 0
    # If True, section is optional (don't flag if missing)
    optional: bool = False


@dataclass
class ValidationConfig:
    """Per-show validation configuration."""
    # Pairs of section names that must not overlap
    section_pairs: List[Tuple[str, str]] = field(default_factory=list)
    # Section rules (count validation)
    sections: List[SectionRule] = field(default_factory=list)
    # Regex patterns that must NOT appear in the podcast script
    forbidden_patterns: List[str] = field(default_factory=list)
    # Overlap similarity threshold for section pairs
    overlap_threshold: float = 0.50
    # Cross-episode similarity threshold
    cross_episode_threshold: float = 0.65


def _extract_items_from_section(text: str, pattern: str) -> List[str]:
    """Extract numbered or bold items from a section matching the pattern."""
    m = re.search(pattern, text, re.DOTALL | re.IGNORECASE)
    if not m:
        return []
    section_text = m.group(1) if m.lastindex else m.group(0)
    # Extract bold headlines as items
    items = []
    for item_match in re.finditer(r"\*{2}([^*]{10,})\*{2}", section_text):
        items.append(item_match.group(1).strip())
    return items


def _is_label_span(item: str) -> bool:
    """True for a bold span that is a field LABEL, not a story headline.

    Omni View writes every story as ``**What happened (neutral):** ...`` /
    ``**Context & perspectives:** ...`` / ``**Read more (sources):**``. The
    bold-span extractor read each label as a headline, so every episode
    logged ~60 "Duplicate within 'headlines'" and ~20 "BLOCKING
    cross-episode repeat" findings (Nov 22-24 2026: 268 of 268 duplicate
    findings network-wide were these four labels), ran the duplicate-story
    stripper for nothing, and handed the labels to run_show's exact-repeat
    stripper. A bold span that ends on a colon labels the text after it.
    """
    return item.rstrip().endswith((":", "\uff1a"))


def _extract_headline_items(text: str, pattern: str) -> List[str]:
    """Bold items of a section that can be compared as STORIES.

    Only the duplicate checks use this. ``check_item_counts`` (and the
    generator's item counter) keep ``_extract_items_from_section`` whole on
    purpose: Omni View's ``min_items`` is met by those bold spans, and
    dropping them there would force a digest regeneration every episode.
    """
    return [
        item for item in _extract_items_from_section(text, pattern)
        if not _is_label_span(item)
    ]


def _extract_section_text(text: str, pattern: str) -> str:
    """Extract raw text of a section."""
    m = re.search(pattern, text, re.DOTALL | re.IGNORECASE)
    if not m:
        return ""
    return (m.group(1) if m.lastindex else m.group(0)).strip()


def check_section_overlap(
    digest_text: str,
    section_pairs: List[Tuple[str, str]],
    section_patterns: Dict[str, str],
    threshold: float = 0.50,
) -> List[str]:
    """Check if any section pair has overlapping stories.

    Returns list of overlap descriptions (empty = no overlaps).
    """
    overlaps = []
    for sec_a_name, sec_b_name in section_pairs:
        pat_a = section_patterns.get(sec_a_name, "")
        pat_b = section_patterns.get(sec_b_name, "")
        if not pat_a or not pat_b:
            continue

        items_a = _extract_items_from_section(digest_text, pat_a)
        items_b = _extract_items_from_section(digest_text, pat_b)

        for a_item in items_a:
            for b_item in items_b:
                sim = calculate_similarity(a_item, b_item)
                if sim >= threshold:
                    overlaps.append(
                        f"'{sec_a_name}' and '{sec_b_name}' share similar story "
                        f"(similarity {sim:.0%}): '{a_item[:60]}...' vs '{b_item[:60]}...'"
                    )
    return overlaps


# A section with this many characters of prose is "not empty" even if it
# contains zero ``**bold**`` list items. Many shows lead with a PROSE feature
# (FF "Cosmic Spotlight", PT "Planetterrian Spotlight", EI "Lead Story", MI
# "Strategy Spotlight", FP/PR leads, MAB "The Big Story", M&A "Top Story").
# Those have no bold items, so the item-counter returns 0 and — when the
# section is mandatory (min_items>=1) — run_show treats "0 items" as a
# structural defect and forces a wasteful digest regenerate (often degrading
# quality). Below this floor the section is genuinely empty and still flags.
_PROSE_CONTENT_FLOOR = 200


def check_item_counts(
    digest_text: str,
    sections: List[SectionRule],
) -> List[str]:
    """Verify each section has the expected number of items."""
    issues = []
    for section in sections:
        if not section.pattern:
            continue

        items = _extract_items_from_section(digest_text, section.pattern)

        # Check if section exists at all
        m = re.search(section.pattern, digest_text, re.DOTALL | re.IGNORECASE)
        if not m:
            if not section.optional:
                issues.append(f"Section '{section.name}' is missing from digest")
            continue

        count = len(items)
        prose_chars = len(_extract_section_text(digest_text, section.pattern))
        if section.optional and count == 0:
            # Oct 9 2026: an OPTIONAL section that is present but empty is
            # the same case as an absent one — the show may run without it.
            # Before this, ``optional`` was honoured only when the header
            # was missing: Modern Investing's one-sentence Listener
            # Challenge (no bold item, under the prose floor) read as
            # "0 items (minimum 1)", the structural gate called it
            # mandatory, and the digest was regenerated on a correct
            # section (Ep189). ``max_items`` still applies below.
            continue
        if section.min_items and count < section.min_items:
            # Prose-aware structural guard (network-wide): a mandatory section
            # with 0 bold items but real prose content is a prose lead, NOT a
            # structural defect. Suppress the "0 items" signal that would
            # otherwise trigger a regenerate; a genuinely empty section
            # (< floor) still flags and regenerates.
            if not (count == 0 and prose_chars >= _PROSE_CONTENT_FLOOR):
                issues.append(
                    f"Section '{section.name}': {count} items (minimum {section.min_items})"
                )
        if section.max_items and count > section.max_items:
            issues.append(
                f"Section '{section.name}': {count} items (maximum {section.max_items})"
            )
        # Optional explicit prose-length floor (stricter than the structural
        # guard above). ``0 chars`` reads as structural and regenerates.
        if section.min_chars and prose_chars < section.min_chars:
            issues.append(
                f"Section '{section.name}': {prose_chars} chars (minimum {section.min_chars})"
            )
    return issues


def check_forbidden_content(
    digest_text: str,
    forbidden_patterns: List[str],
) -> List[str]:
    """Check for content that should not appear in the digest."""
    issues = []
    for pattern in forbidden_patterns:
        matches = re.findall(pattern, digest_text, re.IGNORECASE)
        if matches:
            sample = matches[0] if isinstance(matches[0], str) else str(matches[0])
            issues.append(
                f"Forbidden content found ({pattern[:40]}): '{sample[:60]}'"
            )
    return issues


def check_within_episode_duplicates(
    digest_text: str,
    section_patterns: Dict[str, str],
    threshold: float = 0.60,
) -> List[str]:
    """Check for duplicate stories within the same episode across all sections."""
    issues = []
    all_items_by_section: Dict[str, List[str]] = {}

    for sec_name, pattern in section_patterns.items():
        if sec_name in ("headlines", "takeover_headlines"):
            items = _extract_headline_items(digest_text, pattern)
            all_items_by_section[sec_name] = items

    # Check within each section
    for sec_name, items in all_items_by_section.items():
        for i, item_a in enumerate(items):
            for j, item_b in enumerate(items):
                if j <= i:
                    continue
                sim = calculate_similarity(item_a, item_b)
                if sim >= threshold:
                    issues.append(
                        f"Duplicate within '{sec_name}': "
                        f"'{item_a[:50]}...' and '{item_b[:50]}...' "
                        f"(similarity {sim:.0%})"
                    )
    return issues


def check_cross_episode_repeats(
    digest_text: str,
    recent_headlines: List[str],
    section_patterns: Dict[str, str],
    threshold: float = 0.65,
) -> Tuple[List[str], List[str]]:
    """Check for stories that repeat from recent episodes.

    Returns
    -------
    Tuple of (warning_issues, exact_duplicate_headlines).
    - warning_issues: list of warning strings for near-duplicates (>= threshold)
    - exact_duplicate_headlines: list of headline texts that matched at 100%
      similarity (should be stripped from digest before podcast generation)
    """
    if not recent_headlines:
        return [], []

    issues = []
    exact_duplicates: List[str] = []
    # Extract today's headlines
    headlines_pattern = section_patterns.get("headlines", "")
    if not headlines_pattern:
        return [], []

    today_items = _extract_headline_items(digest_text, headlines_pattern)

    from engine.utils import norm_headline_for_similarity
    # The tracker's own extractor stored the same labels as "headlines";
    # a label on the recent side is no story either.
    recent_norm = [
        norm_headline_for_similarity(h) for h in recent_headlines
        if h and not _is_label_span(h)
    ]

    for item in today_items:
        norm_item = norm_headline_for_similarity(item)
        for r in recent_norm:
            if not r:
                continue
            sim = calculate_similarity(norm_item, r)
            if sim >= 1.0:
                exact_duplicates.append(item)
                issues.append(
                    f"BLOCKING cross-episode repeat: '{item[:60]}...' is identical "
                    f"to recent story (similarity 100%)"
                )
                break
            elif sim >= threshold:
                issues.append(
                    f"Cross-episode repeat: '{item[:60]}...' similar to recent story "
                    f"(similarity {sim:.0%})"
                )
                break

    return issues, exact_duplicates


def validate_digest(
    digest_text: str,
    config: ValidationConfig,
    section_patterns: Optional[Dict[str, str]] = None,
    recent_headlines: Optional[List[str]] = None,
) -> Tuple[bool, List[str], List[str]]:
    """Master validation function. Returns (passed, issues, exact_duplicates).

    Args:
        digest_text: The generated digest text to validate.
        config: Validation configuration for this show.
        section_patterns: Regex patterns for extracting sections.
        recent_headlines: Headlines from recent episodes for cross-day check.

    Returns:
        Tuple of (passed: bool, issues: list[str], exact_duplicates: list[str]).
        passed is True if no issues were found.
        exact_duplicates contains headlines that matched at 100% similarity
        to recent episodes — callers should strip these before podcast generation.
    """
    if not digest_text:
        return False, ["Empty digest text"], []

    issues: List[str] = []
    exact_duplicates: List[str] = []
    patterns = section_patterns or {}

    # 1. Section overlap check
    if config.section_pairs and patterns:
        overlap_issues = check_section_overlap(
            digest_text, config.section_pairs, patterns, config.overlap_threshold
        )
        issues.extend(overlap_issues)

    # 2. Item count validation
    if config.sections:
        count_issues = check_item_counts(digest_text, config.sections)
        issues.extend(count_issues)

    # 3. Forbidden content
    if config.forbidden_patterns:
        forbidden_issues = check_forbidden_content(digest_text, config.forbidden_patterns)
        issues.extend(forbidden_issues)

    # 4. Within-episode duplicates
    if patterns:
        dup_issues = check_within_episode_duplicates(digest_text, patterns)
        issues.extend(dup_issues)

    # 5. Cross-episode repeats
    if recent_headlines and patterns:
        repeat_issues, exact_duplicates = check_cross_episode_repeats(
            digest_text, recent_headlines, patterns, config.cross_episode_threshold
        )
        issues.extend(repeat_issues)

    if issues:
        logger.warning("Digest validation found %d issue(s):", len(issues))
        for issue in issues:
            logger.warning("  - %s", issue)
    else:
        logger.info("Digest validation passed — no issues found")

    return (len(issues) == 0, issues, exact_duplicates)


# ---------------------------------------------------------------------------
# Pre-built validation configs per show
# ---------------------------------------------------------------------------

def tst_validation_config() -> ValidationConfig:
    """Validation config for Tesla Shorts Time."""
    return ValidationConfig(
        section_pairs=[("headlines", "takeover_headlines")],
        sections=[
            SectionRule(
                name="Top News",
                pattern=(
                    r"(?:📰 \*\*Top (?:10|12) News Items\*\*|### Top (?:10|12) News Items|### Top (?:10|12) News|### Top News)"
                    r"(.*?)"
                    r"(?=━━|### Also Today|## Also Today|## Short Spot|📉|### Tesla First Principles|## Tesla X Takeover|🎙️)"
                ),
                min_items=5,
            ),
            SectionRule(
                name="Short Spot",
                pattern=(
                    r"(?:## Short Spot|📉 \*\*Short Spot\*\*)"
                    r"(.*?)"
                    r"(?=━━|### Tesla First Principles|🧠|### Daily Challenge|💪|$)"
                ),
                min_items=1,
                # Oct 9 2026: optional, because the pipeline itself empties
                # it. The prompt tells the model a Short Spot that re-uses a
                # Top-12 / X Takeover story "is dropped by the pipeline and
                # the section ships empty" — the cross-section dedupe runs
                # BEFORE the validator, so a re-used Short Spot read as
                # "0 items", fired the structural regeneration on 8 of 13
                # episodes (Sep 25 – Oct 8), and the retry's Short Spot was
                # deduped again: 6 of the 8 shipped empty anyway. A rule the
                # regeneration cannot repair is not a structural defect.
                optional=True,
            ),
            SectionRule(
                name="First Principles",
                pattern=(
                    r"(?:###\s*Tesla First Principles|🧠\s*Tesla First Principles|###\s*First Principles)"
                    r"(.*?)"
                    r"(?=━━|### Daily Challenge|💪|$)"
                ),
                min_items=1,
            ),
        ],
        forbidden_patterns=[
            # Stock price in podcast script (not digest — only for POD_PROMPT output)
            # Disabled here since it applies to podcast script, not X thread
        ],
    )


def ff_validation_config() -> ValidationConfig:
    """Validation config for Fascinating Frontiers."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            SectionRule(
                name="Space Stories",
                # Oct 9 2026: the model writes the numbered list straight
                # under the hook blockquote without the ``### Top N Space``
                # header on roughly a quarter of its days (3 of 13 final
                # digests Sep 25 – Oct 8; 7 of 13 spent the missing-section
                # retry on it). The list IS the section; the header is
                # furniture no surface renders. The second alternative
                # starts the section at a numbered bold item that directly
                # follows the hook's ``---`` rule. Oct 14 2026: or at a
                # bold item with no number — Ep222 wrote ``**Title** —
                # Outlet`` items under the hook on both generations, the
                # rule matched neither, and the day's one structural retry
                # was spent on a header no surface renders.
                pattern=(
                    r"(?:### Top 15 Space|### Top \d+ Space|(?<=\n---\n)(?=(?:1[.)] )?\*\*))"
                    r"(.*?)"
                    r"(?=━━|### Also Today|## Also Today|### Cosmic Spotlight|$)"
                ),
                min_items=8,
            ),
            SectionRule(
                name="Cosmic Spotlight",
                pattern=r"(?:### Cosmic Spotlight)(.*?)(?=━━|### Daily Inspiration|$)",
                min_items=1,
            ),
        ],
    )


def pt_validation_config() -> ValidationConfig:
    """Validation config for Planetterrian Daily."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            SectionRule(
                name="Science Stories",
                pattern=(
                    r"(?:### Top 15 Science|### Top \d+ Science)"
                    r"(.*?)"
                    r"(?=━━|### Also Today|## Also Today|### Planetterrian Spotlight|$)"
                ),
                min_items=8,
            ),
            SectionRule(
                name="Planetterrian Spotlight",
                pattern=r"(?:### Planetterrian Spotlight)(.*?)(?=━━|### Daily Inspiration|$)",
                min_items=1,
            ),
        ],
    )


def ov_validation_config() -> ValidationConfig:
    """Validation config for Omni View.

    July 18 2026 editorial realignment: the digest moved from the 12-slot
    "Top stories (5) / world / business / tech / popular media / gossip"
    taxonomy to a 7-slot slate ("Today's lead story (1)" + "Major world
    stories (3)" + "Economy, science & technology (2)" + "Progress watch
    (1)"). The rule now spans the lead + world sections and requires 4
    story items. Getting this wrong fires a full digest regenerate on
    every episode (the Ep068 class — the old `### Top \\d+` pattern once
    burned ~232s/episode that way), so the legacy headers stay as
    fallback alternates for old-format digests.
    """
    return ValidationConfig(
        section_pairs=[],
        sections=[
            SectionRule(
                name="Lead + world stories",
                pattern=(
                    r"(?:#{2,3}\s*Today's lead story|#{2,3}\s*Top stories|"
                    r"#{2,3}\s*Today's Top|### Top \d+)"
                    r"(.*?)"
                    r"(?=━━|#{2,3}\s*Economy|#{2,3}\s*Progress watch|"
                    r"#{2,3}\s*Understanding the Issue|#{2,3}\s*Top business|"
                    r"### (?:Deep Dive|Closing)|$)"
                ),
                # Lead (1) + world (3) on the new format; the intervening
                # "## Major world stories (3)" header sits inside the span,
                # so the numbered `### N)` items count across both.
                min_items=4,
            ),
        ],
    )


def ei_validation_config() -> ValidationConfig:
    """Validation config for Environmental Intelligence."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            SectionRule(
                name="Lead Story",
                # Oct 5 2026: the prompt's LOW-CONTENT DAY format leads with
                # "### Deep Dive: <topic>" and has no Lead Story heading, so
                # every thin day (Ep070, Ep071) failed this rule and spent
                # the one-shot structural regeneration on a digest that was
                # the format the prompt asked for. The Deep Dive is the lead.
                pattern=(
                    r"(?:### Lead Story|## Lead Story|### Deep Dive:[^\n]*)"
                    r"(.*?)"
                    r"(?=━━|### Regulatory|## Regulatory|$)"
                ),
                min_items=1,
            ),
            SectionRule(
                name="Regulatory & Policy Watch",
                pattern=(
                    r"(?:### Regulatory & Policy Watch|## Regulatory & Policy Watch)"
                    r"(.*?)"
                    r"(?=━━|### Science|## Science|$)"
                ),
                min_items=1,
                optional=True,
            ),
        ],
        forbidden_patterns=[
            r"https?://\S+",  # URLs should not leak into podcast script
        ],
    )


def ma_validation_config() -> ValidationConfig:
    """Validation config for Models & Agents."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            SectionRule(
                name="Top Story",
                pattern=(
                    r"(?:### Top Story|## Top Story)"
                    r"(.*?)"
                    r"(?=━━|### Model Updates|## Model Updates|$)"
                ),
                # Prose lead story (4-6 sentences), NOT a bullet list. The old
                # min_items=1 counted 0 ``**bold**`` items on a perfectly good
                # prose section and forced a regenerate that shrank the digest
                # (Ep066: 12.9k → 9.0k chars). Validate by length instead.
                min_items=0,
                min_chars=250,
            ),
            SectionRule(
                name="Model Updates",
                pattern=(
                    r"(?:### Model Updates|## Model Updates)"
                    r"(.*?)"
                    r"(?=━━|### Agent|## Agent|$)"
                ),
                min_items=1,
                optional=True,
            ),
            # Nov 24 2026 (Nov 14 review): Under the Hood is the show's
            # required daily teardown, and the digest dropped it on 16 of
            # the 18 episodes Ep226-243 (from the Nov 4 prompt rewrite on;
            # 0 misses in Ep200-225). The prompt already has a fallback for
            # a day with no fetched page (the host's own explanation), so
            # an absent section is a structural defect, same as an empty
            # one: it spends the one-shot missing-section regeneration.
            SectionRule(
                name="Under the Hood",
                pattern=(
                    r"(?:### Under the Hood|## Under the Hood)"
                    r"(.*?)"
                    r"(?=━━|\n### |\n## |$)"
                ),
                min_items=0,
            ),
        ],
        forbidden_patterns=[
            r"https?://\S+",
        ],
    )


def mab_validation_config() -> ValidationConfig:
    """Validation config for Models & Agents for Beginners."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            SectionRule(
                name="The Big Story",
                pattern=(
                    r"(?:### The Big Story|## The Big Story)"
                    r"(.*?)"
                    r"(?=━━|### Cool Stuff|## Cool Stuff|### Cool Tools|## Cool Tools|$)"
                ),
                # Prose section (8-12 sentences), NOT a bullet list — validate
                # by length, not ``**bold**`` item count. The old min_items=1
                # always saw 0 items and regenerated the digest on essentially
                # every episode (wasteful + the retry introduced repetition).
                min_items=0,
                min_chars=250,
            ),
        ],
        forbidden_patterns=[
            r"https?://\S+",
        ],
    )


def mi_validation_config() -> ValidationConfig:
    """Validation config for Modern Investing Techniques."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            SectionRule(
                name="Strategy Spotlight",
                pattern=(
                    r"(?:### Strategy Spotlight|## Strategy Spotlight)"
                    r"(.*?)"
                    r"(?=━━|### Practice Investment|## Practice Investment|$)"
                ),
                min_items=1,
            ),
            # Oct 24 2026 (MIT review): Investor Education, the Trade Review
            # and Portfolio Performance were never validated — Ep208 shipped
            # with no Investor Education at all ("---\n---") and the script
            # improvised a lesson from the Listener Challenge.
            SectionRule(
                name="Investor Education",
                pattern=(
                    r"(?:### Investor Education|## Investor Education)"
                    r"(.*?)"
                    r"(?=━━|### Practice Investment|## Practice Investment|$)"
                ),
                min_items=1,
            ),
            SectionRule(
                name="Practice Investment",
                pattern=(
                    r"(?:### Practice Investment|## Practice Investment)"
                    r"(.*?)"
                    r"(?=━━|### Yesterday|## Yesterday|### Tools|$)"
                ),
                min_items=1,
            ),
            SectionRule(
                name="Portfolio Performance",
                pattern=(
                    r"(?:### Portfolio Performance|## Portfolio Performance)"
                    r"(.*?)"
                    r"(?=━━|### Tools|## Tools|### Quick Hits|## Quick Hits|$)"
                ),
                min_items=1,
            ),
            SectionRule(
                name="Tools & Techniques",
                pattern=(
                    r"(?:### Tools & Techniques|## Tools & Techniques)"
                    r"(.*?)"
                    r"(?=━━|### Quick Hits|## Quick Hits|$)"
                ),
                min_items=1,
                optional=True,
            ),
            SectionRule(
                name="Quick Hits",
                pattern=(
                    r"(?:### Quick Hits|## Quick Hits)"
                    r"(.*?)"
                    r"(?=━━|### Portfolio|## Portfolio|### Listener|## Listener|$)"
                ),
                min_items=2,
                optional=True,
            ),
            SectionRule(
                name="Listener Challenge",
                pattern=(
                    r"(?:### Listener Challenge|## Listener Challenge)"
                    r"(.*?)"
                    r"(?=━━|### TONE|## TONE|$)"
                ),
                min_items=1,
                optional=True,
            ),
        ],
        forbidden_patterns=[],
    )


def fp_validation_config() -> ValidationConfig:
    """Validation config for Финансы Просто."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            SectionRule(
                name="Главная тема",
                pattern=(
                    r"(?:### Главная тема|## Главная тема|главная новость)"
                    r"(.*?)"
                    r"(?=━━|### Объясни как подруге|## Объясни как подруге|### Как это работает|## Как это работает|$)"
                ),
                min_items=1,
            ),
            SectionRule(
                name="Объясни как подруге",
                pattern=(
                    r"(?:### Объясни как подруге|## Объясни как подруге)"
                    r"(.*?)"
                    r"(?=━━|### Практические советы|## Практические советы|### Коротко|## Коротко|$)"
                ),
                min_items=1,
            ),
            SectionRule(
                name="Практические советы",
                pattern=(
                    r"(?:### Практические советы|## Практические советы|попробуйте сами)"
                    r"(.*?)"
                    r"(?=━━|### Коротко|## Коротко|### Задание|## Задание|$)"
                ),
                min_items=1,
                optional=True,
            ),
            SectionRule(
                name="Коротко и ясно",
                pattern=(
                    r"(?:### Коротко и ясно|## Коротко и ясно|быстрые новости)"
                    r"(.*?)"
                    r"(?=━━|### Задание|## Задание|на сегодня всё|$)"
                ),
                min_items=1,
                optional=True,
            ),
        ],
        forbidden_patterns=[
        ],
    )


def pr_validation_config() -> ValidationConfig:
    """Validation config for Привет, Русский! (Privet Russian)."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            SectionRule(
                name="Word of the Day",
                pattern=(
                    r"(?:### Word of the Day|## Word of the Day|word of the day|first word"
                    r"|\*\*Vocabulary List|### Vocabulary|## Vocabulary)"
                    r"(.*?)"
                    r"(?=━━|### Grammar|## Grammar|\*\*Grammar|### Culture|## Culture|$)"
                ),
                min_items=1,
            ),
            SectionRule(
                name="Culture Corner",
                pattern=(
                    r"(?:### Culture Corner|## Culture Corner|culture corner|fun fact)"
                    r"(.*?)"
                    r"(?=━━|### Practice|## Practice|### Quiz|$)"
                ),
                min_items=1,
                optional=True,
            ),
        ],
        forbidden_patterns=[
            r"https?://\S+",
        ],
    )


# Registry mapping show slugs to their validation config factory.
def dp_pod_validation_config() -> ValidationConfig:
    """Validation config for The DP Pod.

    Added 2026-09-21. The show had NO entry here, so nothing checked that
    its briefing carried the segments the show is made of — and it stopped
    carrying one. The Lever is absent from Ep066, Ep068, Ep072 and Ep073,
    and present in all 37 digests before the 2026-09-04 lever pass; Ep068
    dropped Think Positive too. The digest prompt has said "REQUIRED
    SECTIONS, in this order (never omit any)" the whole time, which is the
    point: this show's own history (the Network-pick rotation, the lever
    rotation memory) says an instruction the model breaks is fixed
    data-side, not by rewording the instruction.

    The likely cause is constraint load — banned opening verbs, a
    real-world action due, and fuzzy-distinctness from the last six levers
    is a brief the model cannot always satisfy, and omitting the segment
    satisfies it vacuously. So the enforcement goes here rather than in the
    prompt: a missing Lever is now a structural defect that spends the
    one-shot corrective regeneration, and the rotation constraints degrade
    instead of the segment.

    ``min_items=0`` throughout: these segments are PROSE, not bullet lists,
    so the only thing worth asserting is that the heading exists at all.
    ``check_item_counts`` emits "Section 'X' is missing from digest" for a
    mandatory section it cannot find, which is what the gate now acts on.
    """
    def _section(name: str, heading: str) -> SectionRule:
        return SectionRule(
            name=name,
            # Tolerant of the ### / bold / emoji variants the digests have
            # used, and bounded by the next segment heading or a box rule.
            pattern=(
                rf"(?:###\s*{heading}|\*\*{heading}\*\*)"
                r"(.*?)"
                r"(?=━━|###\s|\Z)"
            ),
            min_items=0,
        )

    return ValidationConfig(
        sections=[
            _section("The Positive Papers", "The Positive Papers"),
            _section("Think Positive", "Think Positive"),
            _section("The Lever", "The Lever"),
            _section("Do Positive Dispatch", "Do Positive Dispatch"),
        ],
    )


def _items_rule(name: str, header: str, next_headers: str, min_items: int,
                optional: bool = False) -> SectionRule:
    return SectionRule(
        name=name,
        pattern=rf"(?:### {header}|## {header})(.*?)(?={next_headers}|$)",
        min_items=min_items,
        optional=optional,
    )


def ai_chips_validation_config() -> ValidationConfig:
    """AI Chips & Data Centres Daily (Sep 2026)."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            SectionRule(
                name="Top Story",
                pattern=r"(?:### Top Story|## Top Story)(.*?)(?=### Silicon|## Silicon|$)",
                min_items=0,
                min_chars=250,
            ),
            _items_rule("Silicon", "Silicon", r"### Data Cent|## Data Cent", 2),
            _items_rule("Data Centres & Power", "Data Centres & Power",
                        r"### Supply Chain|## Supply Chain", 2),
            _items_rule("Supply Chain & Policy", "Supply Chain & Policy",
                        r"### Also Today|## Also Today|### The Teardown|## The Teardown", 1, optional=True),
            # Oct 14 2026: the Teardown is the show's deep dive (450-600
            # words, built from one fetched article). A missing one is a
            # structural defect; a thin one is logged.
            SectionRule(
                name="The Teardown",
                pattern=r"(?:### The Teardown|## The Teardown)(.*?)(?=### On the Horizon|## On the Horizon|$)",
                min_items=0,
                min_chars=2200,
            ),
        ],
        forbidden_patterns=[r"https?://\S+"],
    )


def mag7_validation_config() -> ValidationConfig:
    """MAG 7 Daily (Sep 2026). The Tape is a reader-only line at the foot of
    the digest since 2026-09-23 and is omitted when there are no prices, so
    it is not a required section."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            _items_rule("Top News", "Top News", r"### Company Desk|## Company Desk", 2),
            # Oct 13 2026: the prompt says a company with no genuine news is
            # omitted and never padded, and the committed Company Desk ran
            # one item on 4 of the last 10 days — a floor of two contradicts
            # the prompt (an under-floor section is logged, never regenerated,
            # so it only ever read as a daily validation failure). One is
            # the floor; zero is the structural defect.
            _items_rule("Company Desk", "Company Desk",
                        r"### Also Today|## Also Today|### The Counterpoint|## The Counterpoint", 1),
            # Sep 24 2026: Ep2 shipped with no Counterpoint at all (the
            # overlap dedup had removed it, header included) and nothing
            # regenerated — a missing section is a structural defect, same
            # as an empty one. On the Calendar stays optional: the prompt
            # says omit it when the articles date nothing.
            SectionRule(
                name="The Counterpoint",
                pattern=(r"(?:### The Counterpoint|## The Counterpoint)(.*?)"
                         r"(?=### The Thread|## The Thread|### On the Calendar|"
                         r"## On the Calendar|### The Tape|## The Tape|$)"),
                min_items=0,
                min_chars=200,
            ),
            # Oct 14 2026: The Thread is the deep dive (400-550 words).
            SectionRule(
                name="The Thread",
                pattern=(r"(?:### The Thread|## The Thread)(.*?)"
                         r"(?=### On the Calendar|## On the Calendar|### The Tape|## The Tape|$)"),
                min_items=0,
                min_chars=2000,
            ),
        ],
        forbidden_patterns=[r"https?://\S+"],
    )


def peptides_validation_config() -> ValidationConfig:
    """Peptides Weekly (Sep 2026)."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            _items_rule("The Week in Peptides", "The Week in Peptides",
                        r"### Also Today|## Also Today|### Peptide Spotlight|## Peptide Spotlight", 3),
            SectionRule(
                name="Peptide Spotlight",
                pattern=(r"(?:### Peptide Spotlight|## Peptide Spotlight)(.*?)"
                         r"(?=### Worth Knowing|## Worth Knowing|### Evidence Ledger|## Evidence Ledger|$)"),
                min_items=0,
                min_chars=600,
            ),
        ],
        forbidden_patterns=[r"https?://\S+"],
    )


def longevity_validation_config() -> ValidationConfig:
    """Longevity Weekly (Sep 2026)."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            _items_rule("The Week in Longevity", "The Week in Longevity",
                        r"### Also Today|## Also Today|### Mechanism of the Week|## Mechanism of the Week", 3),
            SectionRule(
                name="Mechanism of the Week",
                pattern=(r"(?:### Mechanism of the Week|## Mechanism of the Week)(.*?)"
                         r"(?=### Worth Knowing|## Worth Knowing|### Evidence Ledger|## Evidence Ledger|$)"),
                min_items=0,
                min_chars=600,
            ),
        ],
        forbidden_patterns=[r"https?://\S+"],
    )


def prediction_markets_validation_config() -> ValidationConfig:
    """Prediction Markets Daily (Sep 2026, Phase 2b). The Board may be one
    sentence on a day no venue answered, and New and Notable may be one
    sentence saying nothing qualifies — both are present, never long."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            SectionRule(
                name="Top Story",
                pattern=r"(?:### Top Story|## Top Story)(.*?)(?=### The Ecosystem|## The Ecosystem|$)",
                min_items=0,
                min_chars=250,
            ),
            _items_rule("The Ecosystem", "The Ecosystem", r"### Also Today|## Also Today|### The Board|## The Board", 2),
            SectionRule(
                name="The Board",
                pattern=(r"(?:### The Board|## The Board)(.*?)"
                         r"(?=### The Week's Board|## The Week's Board|### New and Notable|## New and Notable|### How It Works|## How It Works|$)"),
                min_items=0,
                min_chars=60,
            ),
            SectionRule(
                name="How It Works",
                pattern=r"(?:### How It Works|## How It Works)(.*?)$",
                min_items=0,
                # Oct 14 2026: 450-600 words (was 220-320, floor 800).
                min_chars=2400,
            ),
        ],
        forbidden_patterns=[r"https?://\S+"],
    )


def vancouver_validation_config() -> ValidationConfig:
    """Vancouver Daily News (Sep 2026, Phase 2)."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            _items_rule("Top Stories", "Top Stories", r"### City & Province|## City & Province", 2),
            _items_rule("City & Province", "City & Province",
                        r"### The Closer Look|## The Closer Look|### Getting Around|## Getting Around", 1),
            # Oct 14 2026: one local story told at length when the day has
            # the material (omitted otherwise).
            SectionRule(
                name="The Closer Look",
                pattern=r"(?:### The Closer Look|## The Closer Look)(.*?)(?=### Also Today|## Also Today|### Getting Around|## Getting Around|$)",
                min_items=0,
                min_chars=1500,
                optional=True,
            ),
            SectionRule(
                name="Getting Around",
                pattern=(r"(?:### Getting Around|## Getting Around)(.*?)"
                         r"(?=### Sports|## Sports|### What's On|## What's On|### Both Sides|## Both Sides|$)"),
                min_items=0,
                min_chars=60,
            ),
            SectionRule(
                name="Both Sides",
                pattern=r"(?:### Both Sides|## Both Sides)(.*?)$",
                min_items=0,
                min_chars=400,
                # Oct 12 2026: the desks' Oct 11 rule, ported. Vancouver
                # Ep020 ran Both Sides on a newspaper assessment with no
                # second side because the section was required.
                optional=True,
            ),
        ],
        forbidden_patterns=[r"https?://\S+"],
    )


def collingwood_validation_config() -> ValidationConfig:
    """Collingwood Weekly (Sep 2026, Phase 2). Council & County, Sport, The
    Weekend and Both Sides are omitted in a quiet week by design."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            _items_rule("The Week's Stories", "The Week's Stories",
                        r"### Council|## Council|### The Closer Look|## The Closer Look|### Roads|## Roads", 2),
            SectionRule(
                name="The Closer Look",
                pattern=r"(?:### The Closer Look|## The Closer Look)(.*?)(?=### Also Today|## Also Today|### Roads|## Roads|$)",
                min_items=0,
                min_chars=1500,
                optional=True,
            ),
            SectionRule(
                name="Roads & Weather Ahead",
                pattern=(r"(?:### Roads & Weather Ahead|## Roads & Weather Ahead)(.*?)"
                         r"(?=### Sport|## Sport|### The Weekend|## The Weekend|### Both Sides|## Both Sides|$)"),
                min_items=0,
                min_chars=60,
            ),
        ],
        forbidden_patterns=[r"https?://\S+"],
    )



def omni_desk_validation_config() -> ValidationConfig:
    """The Omni View regional desks (Sep 2026, Phase 3; format v2 Sep 23;
    v3 Oct 14): Lead is one item, Across the Region two or three developed
    items, The Closer Look one long sourced story (optional — omitted on a
    day without the material), Also Today the rest as one-liners (optional
    — story count follows supply), The Region and the World optional, Both
    Sides optional (Oct 11 2026). Progress Watch's floor is the
    ``progress_watch_thin`` digest lint.

    Oct 14 2026: the Lead floor rose from 250 to 600 characters — LatAm
    Ep019 shipped a 57-word Lead that passed it."""
    return ValidationConfig(
        section_pairs=[],
        sections=[
            SectionRule(
                name="Lead",
                pattern=r"(?:### Lead|## Lead)(.*?)(?=### Across the Region|## Across the Region|$)",
                min_items=0,
                min_chars=600,
            ),
            _items_rule("Across the Region", "Across the Region",
                        r"### The Closer Look|## The Closer Look|### Also Today|## Also Today|### The Region and the World|## The Region and the World|### Both Sides|## Both Sides|### Progress Watch|## Progress Watch", 2),
            SectionRule(
                name="The Closer Look",
                pattern=r"(?:### The Closer Look|## The Closer Look)(.*?)(?=### Also Today|## Also Today|### The Region and the World|## The Region and the World|### Both Sides|## Both Sides|### Progress Watch|## Progress Watch|$)",
                min_items=0,
                min_chars=1500,
                # Present only when the day has the material (prompt). A
                # present section still needs its body (~250 words).
                optional=True,
            ),
            SectionRule(
                name="Both Sides",
                pattern=r"(?:### Both Sides|## Both Sides)(.*?)(?=### Progress Watch|## Progress Watch|$)",
                min_items=0,
                min_chars=400,
                # Oct 11 2026: run only on a named disagreement (prompt).
                # Absent is fine; a present section still needs its body.
                optional=True,
            ),
        ],
        forbidden_patterns=[r"https?://\S+"],
    )

SHOW_VALIDATION_CONFIGS = {
    "tesla": tst_validation_config,
    "tesla_shorts_time": tst_validation_config,
    "fascinating_frontiers": ff_validation_config,
    "planetterrian": pt_validation_config,
    "omni_view": ov_validation_config,
    "env_intel": ei_validation_config,
    "models_agents": ma_validation_config,
    "models_agents_beginners": mab_validation_config,
    "finansy_prosto": fp_validation_config,
    "modern_investing": mi_validation_config,
    "privet_russian": pr_validation_config,
    "dp_pod": dp_pod_validation_config,
    "ai_chips": ai_chips_validation_config,
    "prediction_markets": prediction_markets_validation_config,
    "mag7": mag7_validation_config,
    "peptides": peptides_validation_config,
    "longevity": longevity_validation_config,
    "vancouver": vancouver_validation_config,
    "collingwood": collingwood_validation_config,
}

# The five Omni View regional desks share one format (engine.omni_desks).
from engine.omni_desks import DESK_SLUGS as _OMNI_DESK_SLUGS  # noqa: E402

for _slug in _OMNI_DESK_SLUGS:
    SHOW_VALIDATION_CONFIGS.setdefault(_slug, omni_desk_validation_config)


def _world_is_saturday() -> bool:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).weekday() == 5


def omni_world_validation_config(saturday: "bool | None" = None) -> ValidationConfig:
    """Omni View Top World News (Sep 2026, Phase 3): The Ten, eight is the
    floor on a thin day; Both Sides. Saturday (Sep 23) is the single-story
    edition: one story of at least 1,800 characters under the same header,
    so the items floor does not apply."""
    if saturday is None:
        saturday = _world_is_saturday()
    if saturday:
        ten_rule = SectionRule(
            name="The Ten",
            pattern=r"(?:### The Ten|## The Ten)(.*?)(?=### Both Sides|## Both Sides|### Progress Watch|## Progress Watch|$)",
            min_items=0,
            # Oct 14 2026: the Saturday story is 900-1,150 words (was 350-500;
            # Saturday Ep018 ran 5.8 minutes of a 10-12 minute show).
            min_chars=4500,
        )
    else:
        ten_rule = _items_rule("The Ten", "The Ten", r"### Both Sides|## Both Sides|### Progress Watch|## Progress Watch", 8)
    return ValidationConfig(
        section_pairs=[],
        sections=[
            ten_rule,
            SectionRule(
                name="Both Sides",
                pattern=r"(?:### Both Sides|## Both Sides)(.*?)(?=### Progress Watch|## Progress Watch|$)",
                min_items=0,
                min_chars=400,
                # Oct 11 2026: run only on a named disagreement (prompt).
                # Absent is fine; a present section still needs its body.
                optional=True,
            ),
        ],
        forbidden_patterns=[r"https?://\S+"],
    )


SHOW_VALIDATION_CONFIGS.setdefault("omni_view_world", omni_world_validation_config)
