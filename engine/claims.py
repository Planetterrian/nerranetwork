"""Source-integrity claim ledger (Aug 2026).

The pipeline used to treat provenance as formatting debris: the model was
handed real source material, wrote citation-shaped prose ("a 1962 paper in
*Nature* warned…"), and three downstream strippers removed every attribution
before publish — while nothing anywhere verified that an asserted fact traced
to anything. The result was true facts wearing false provenance (three
unrelated chapters in two published book volumes each citing "a 1962 paper in
*Nature*" for findings published elsewhere, or nowhere).

This module makes a claim's provenance DATA, not formatting:

* Generation emits two artifacts — the clean prose the pipeline already
  expects, plus a fenced ``claims`` JSON block (the ledger) that is extracted
  here and never reaches TTS / blog / RSS.
* :func:`run_source_integrity_gate` composes the checks that make fabrication
  fail loudly instead of shipping:

  1. every ledger entry's ``episode_span`` must appear in the final digest
     (entries describing text that was edited away are dropped, loudly);
  2. every ``source_url`` must resolve (HTTP 200, non-empty body);
  3. every ``supporting_quote`` must actually appear in the fetched source
     (normalised whitespace, fuzzy match >= 0.9) — the load-bearing check;
  4. every citation-shaped construction in the prose must be covered by a
     ledger entry (the lint — a citation shape with no ledger entry is
     exactly the fabrication signature).

* The ledger is saved as a sidecar next to the digest
  (``<digest_stem>_claims.json``) so show notes and the book compiler can
  render real citations from it.

Rollout: ``source_integrity.enabled`` turns the ledger + shadow telemetry on
(``_defaults.yaml`` network-wide); ``source_integrity.enforce`` makes the
gate BLOCKING (the narrative shows first — they are where fabrication was
demonstrated, and a blocked narrative episode costs a rerun, not a news day).
Per the model-upgrade playbook, enforcement widens per show, never in a
network-wide day-one flip.

The three script strippers in run_show stay: they now remove only genuine
leakage — the ledger carries provenance where nothing needs to strip it.
"""

from __future__ import annotations

import html as _html
import json
import logging
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Citation-shaped constructions (the lint vocabulary)
# ---------------------------------------------------------------------------
# Every pattern below appears in the fabricated citations found in the
# published books. This set is deliberately NARROW: a match means "this
# sentence asserts checkable provenance", and in enforce mode an uncovered
# match blocks the episode — false positives here cost real episodes, so
# widen the vocabulary only with corpus evidence (measure first with
# scripts/measure_citation_exposure.py).

CITATION_SHAPE_PATTERNS: List[str] = [
    # ---- Original template set (Aug 22) — the dated-artifact shape.
    # These carry no capitalization anchors, so they compile
    # case-insensitively via the (?i) prefix. ----
    r"(?i)\ba \d{4} (?:study|paper|report|memo|survey|analysis|bulletin|note)\b",
    r"(?i)\b(?:researchers|scientists|analysts|officials) "
    r"(?:found|noted|estimated|documented)\b",
    r"(?i)\binternal (?:documents|memos|reports)\b",
    r"(?i)\baccording to (?:a|an|the) [a-z]",
    r"(?i)\bestimates (?:from|compiled by)\b",
    r"(?i)\bstudies (?:later )?(?:showed|estimated|found)\b",
    r"(?i)\btrade data show\b",
    r"(?i)\bmost accounts\b",
    # ---- WO-1 widening (Aug 23) — the original set caught 4 of 14
    # hand-verified fabrications. Each pattern below maps to a verified
    # miss category; the fixture in tests/test_citation_shapes.py pins
    # all 14 catches and the general-form guards. The distinction that
    # binds: unnamed PEOPLE ("contemporary observers warned") are the
    # sanctioned general form; non-existent DOCUMENTS, records,
    # institutions and datasets are the fabrication signature.
    #
    # The [A-Z] classes below are LOAD-BEARING named-entity anchors and
    # must stay case-sensitive — the first measurement pass compiled
    # everything IGNORECASE and precision collapsed ("data collected by
    # the rover's instruments", "the record cadence established in
    # 2025" both flagged). Sentence-initial words use [Xx] classes;
    # keyword alternations use scoped (?i:...) groups instead. ----
    # dated institutional action: "In 1962 the WHO issued guidance"
    r"\b(?:[Ii]n|[Bb]y)\s+\d{4},?\s+the\s+[A-Z][\w'&.\- ]{3,50}?\s+"
    r"(?i:issued|published|released|adopted|recommended|established|"
    r"introduced|required|banned|mandated|approved|suspended)\b",
    # invented regulatory history: "The FTC briefly required X in 1957"
    r"\b[Tt]he\s+[A-Z][\w'&.\- ]{3,50}?\s+(?i:briefly\s+|formally\s+|"
    r"first\s+|quietly\s+)?(?i:issued|published|adopted|recommended|"
    r"established|introduced|required|banned|mandated|approved|"
    r"suspended|authorized)\b[^.]{0,60}?\bin\s+\d{4}\b",
    # archival / data custody: "records are preserved by the X Museum"
    r"\b(?i:records|documents|archives|papers|files|data|figures|"
    r"statistics)\s+(?i:(?:are|were|is|now)\s+)?(?i:preserved|held|"
    r"housed|maintained|tracked|compiled|collected|published)\s+"
    r"(?i:by|at|in)\s+(?:the\s+)?[A-Z]",
    # institutional data custody: "waste now tracked by the Ellen
    # MacArthur Foundation" — the custodied noun varies too much to
    # enumerate, so anchor on the custody verb + named institution.
    r"\b(?i:tracked|compiled|catalogued|documented|"
    r"maintained|preserved)\s+by\s+the\s+[A-Z]",
    # named-expert attribution: "pharmacologist Sir Robert Robinson had
    # noted" — a titled, named person lending authority to a claim.
    r"\b(?i:physician|pharmacologist|chemist|biologist|economist|"
    r"engineer|scientist|professor|researcher|historian|epidemiologist|"
    r"statistician)\s+(?:Sir\s+|Dr\.?\s+)?[A-Z][a-z]+\s+[A-Z][a-z]+"
    r"\b[^.]{0,80}?\b(?i:noted|found|warned|observed|argued|reported|"
    r"showed|concluded|estimated)\b",
    # quoted document: "a 1974 internal memo ... observed that '..."
    r"(?i)\b(?:memo|memorandum|report|study|letter|document|paper|bulletin)"
    r"\b[^.]{0,90}?\b(?:observed|noted|stated|concluded|said|wrote|"
    r"argued)\s+that\s+[\"'‘“]",
    # attributed survey / data: "according to surveys by X"
    r"(?i)\baccording to\s+(?:surveys?|data|figures|records|analyses?|"
    r"estimates?|reports?|research)\s+(?:by|from|conducted by)\b",
    # invented empirical finding: "sampling in several cities detected"
    r"(?i)\b(?:sampling|testing|monitoring|surveys?|measurements?|audits?)"
    r"\s+(?:in|across|of|at)\s+[^.]{0,70}?\b(?:detected|found|showed|"
    r"revealed|recorded|documented)\b",
    # dated periodical: "a 1954 British textile journal noted"
    r"(?i)\ba\s+\d{4}\s+[\w\- ]{0,35}?(?:journal|magazine|newspaper|"
    r"publication|periodical|trade press|newsletter)\b",
    # invented archival record: "accounts from the period describe".
    # Deliberately excludes bare "contemporary observers warned" —
    # unnamed people are the sanctioned general form; non-existent
    # documents are not.
    r"(?i)\b(?:accounts?|records?|reports?|sources?)\s+from\s+the\s+"
    r"(?:period|time|era|day)\b",
    r"(?i)\bcontemporary\s+(?:accounts?|records?|reports?|sources?|"
    r"documentation)\s+(?:describe|record|show|indicate|note|suggest|"
    r"confirm)\b",
    # ---- Oct 17 2026: the unsourced back-test. Modern Investing Ep203
    # aired "Historical back-tests on TSX energy names from 2022 to 2025
    # show that this two-step filter produced positive alpha in 58% of
    # cases" inside an item sourced only to a PPI news page; its system
    # prompt already forbids historical outperformance without the
    # backtest's source. Calibrated on all 2,470 committed digests: four
    # matches, every one an unsourced Modern Investing statistic. ----
    r"(?i)\bback-?tests?\b[^.]{0,120}?\b(?:show|shows|showed|found|find|"
    r"produced|produce|returned|delivered|suggest|suggested)\b",
    r"(?i)\bhistorical(?:ly)?\b[^.]{0,80}?\b\d{1,3}(?:\.\d+)?\s*(?:%|percent)"
    r"\s+of\s+(?:cases|the time|trades|instances|occasions|sessions|years)\b",
]

# Case handling lives INSIDE each pattern ((?i) prefix or scoped (?i:...)
# groups) — a global IGNORECASE here would nullify the [A-Z] named-entity
# anchors that keep the widened set precise.
_CITATION_SHAPE_RES = [re.compile(p) for p in CITATION_SHAPE_PATTERNS]

# Fenced ledger block the generation stage appends after the prose.
_CLAIMS_FENCE_RE = re.compile(
    r"```claims[ \t]*\n(?P<body>.*?)\n?```[ \t]*",
    re.DOTALL,
)
# Opening fence with no closing fence, running to the end of the text.
_UNCLOSED_TAIL_FENCE_RE = re.compile(
    r"```claims[ \t]*\n(?P<body>(?:(?!```).)*?)\s*\Z",
    re.DOTALL,
)

REQUIRED_CLAIM_KEYS = ("claim", "source_url", "supporting_quote")

# Fuzzy threshold for "the quote actually appears in the source" (§2.2 of
# the design doc). Normalised-whitespace match, not byte equality.
QUOTE_MATCH_THRESHOLD = 0.9

# Hard cap — a ledger is a list of checkable specifics, not a transcript.
MAX_CLAIMS_PER_EPISODE = 40

# ---------------------------------------------------------------------------
# Claim status vocabulary (Oct 1 2026, flag mode)
# ---------------------------------------------------------------------------
# Operator direction 2026-10-01: strip mode removed TRUE sentences (SpaceX
# Ep104's five, MIT Ep187's NASDAQ close, Prediction Markets' hurricane
# contract) and UC skipped 11 of its last 28 days on its own gate — and
# the model's training data lags the 24-hour news cycle, so "cannot verify"
# must never be a reason to drop a sourced, timely story. ``on_failure:
# flag`` publishes with the status VISIBLE on every ledger entry and the
# nightly re-verification (scripts/reverify_claims.py) checks again later.
# A status is DATA on the entry; the vocabulary is closed so every surface
# (sidecar, dashboard, web ledger) reads one set of words.
CLAIM_STATUS_VERIFIED = "verified"
CLAIM_STATUS_VERIFIED_FROM_FETCHED = "verified_from_fetched"
#: Set by the nightly re-verification when a claim that failed at publish
#: time verifies later (the original failure is kept in ``first_status``).
CLAIM_STATUS_VERIFIED_LATER = "verified_later"
#: 403 / 429 / 5xx / transport — the source could not be fetched.
CLAIM_STATUS_UNREACHABLE = "unverified_unreachable"
#: 404 (or another non-2xx / empty body that is not an unreachable code).
CLAIM_STATUS_NOT_FOUND = "unverified_not_found"
#: The page resolved; the supporting quote was not found at the 0.9 check.
CLAIM_STATUS_QUOTE_MISMATCH = "unverified_quote_mismatch"
#: A citation-shaped sentence no verified entry covers (the lint).
CLAIM_STATUS_UNCOVERED = "unverified_uncovered"
#: A ledger entry missing a required key (claim / source_url / quote).
CLAIM_STATUS_MALFORMED = "malformed"

VERIFIED_STATUSES = frozenset({
    CLAIM_STATUS_VERIFIED, CLAIM_STATUS_VERIFIED_FROM_FETCHED,
    CLAIM_STATUS_VERIFIED_LATER,
})
UNVERIFIED_STATUSES = frozenset({
    CLAIM_STATUS_UNREACHABLE, CLAIM_STATUS_NOT_FOUND,
    CLAIM_STATUS_QUOTE_MISMATCH, CLAIM_STATUS_UNCOVERED,
    CLAIM_STATUS_MALFORMED,
})
#: Statuses the nightly re-verification may flip to ``verified_later`` —
#: an uncovered sentence has no url and a malformed entry no quote, so
#: neither can be re-checked mechanically.
REVERIFIABLE_STATUSES = frozenset({
    CLAIM_STATUS_UNREACHABLE, CLAIM_STATUS_NOT_FOUND,
    CLAIM_STATUS_QUOTE_MISMATCH,
})
#: Sidecar ``gate.policy_version``: 2 = the flag-mode schema (every entry
#: carries ``status``; ``flagged_sentences`` / ``flagged_count`` /
#: ``verified_count`` / ``mode`` on the gate). Additive over version 1.
SIDECAR_POLICY_VERSION = 2


def is_verified_status(status: Optional[str]) -> bool:
    """A missing status is a legacy (pre-Oct 2026) entry — those sidecars
    committed only verified claims, so absence means verified."""
    return not status or str(status) in VERIFIED_STATUSES


def status_for_verification(verification: dict) -> str:
    """Map one :func:`verify_claim_sources` result to a closed status."""
    if verification.get("passed"):
        return (CLAIM_STATUS_VERIFIED_FROM_FETCHED
                if verification.get("via") == "fetched_copy"
                else CLAIM_STATUS_VERIFIED)
    if verification.get("unreachable"):
        return CLAIM_STATUS_UNREACHABLE
    if not verification.get("resolved"):
        return CLAIM_STATUS_NOT_FOUND
    return CLAIM_STATUS_QUOTE_MISMATCH


# ---------------------------------------------------------------------------
# Prompt constraint (injected by engine.generator when enabled)
# ---------------------------------------------------------------------------

def claims_prompt_appendix() -> str:
    """The generation-side constraint + ledger output spec.

    De-seeded by shape (network rule): no example sentence, no placeholder
    that reads as plausible content — every seeded template tic in this
    network's history came from a prompt supplying the literal text it
    wanted reproduced.
    """
    return (
        "SOURCE-INTEGRITY LEDGER (required):\n"
        "You may only assert a specific, externally checkable fact — a named "
        "or dated study, paper, report, memo or survey; a named person's or "
        "institution's statement; a precise statistic or measurement — if you "
        "can point to a real, reachable source for it: one of the source "
        "articles supplied above, or a stable public URL you are certain "
        "exists and actually supports the fact. Never invent a source, a "
        "venue, a year, or a document. If you cannot point to a real source "
        "for a specific claim, do not state the specific claim: state it in "
        "a general, unattributed form in your own words (no named venue, no "
        "year, no named study), or leave it out.\n"
        "\n"
        "After the complete episode body, append exactly one fenced code "
        "block whose opening fence reads ```claims and whose content is a "
        "JSON array. Add one array element for EACH externally checkable "
        "specific you asserted, as an object with exactly these keys:\n"
        '  "id": a short sequential identifier string\n'
        '  "claim": <the asserted fact, stated plainly in one sentence>\n'
        '  "episode_span": <a short verbatim excerpt of YOUR OWN episode '
        "text where the fact is asserted>\n"
        '  "source_url": <the full URL of the real source>\n'
        '  "source_title": <the title of that source>\n'
        '  "supporting_quote": <a verbatim sentence copied from that source '
        "that supports the claim>\n"
        '  "confidence": <one of high, medium, low>\n'
        "\n"
        "An empty array is correct ONLY for an episode that asserts no "
        "externally checkable specific at all; a news item that carries a "
        "Source line asserts at least one, and that fact is an entry. The "
        "fenced block is "
        "machine-read and removed before publication — it is never spoken "
        "and never shown to readers, so do not mention it in the episode "
        "body, and do not place any prose after it."
    )


# ---------------------------------------------------------------------------
# Extraction + process-level stash
# ---------------------------------------------------------------------------

def extract_claims_block(text: str) -> Tuple[str, Optional[List[dict]]]:
    """Split generated output into (clean_text, claims).

    Returns ``(text, None)`` when no fenced ``claims`` block is present, and
    ``(clean_text, [])`` for a present-but-empty ledger. A block that fails
    to parse as a JSON array is treated as absent (logged) — malformed
    scaffolding must never reach a published surface, so the block is still
    stripped.
    """
    match = None
    for match in _CLAIMS_FENCE_RE.finditer(text):
        pass  # keep the LAST block — the ledger is defined to be at the tail
    if match is None:
        # An UNCLOSED trailing fence (Tesla Ep585, 2026-08-27: the digest
        # ended "```claims\n[]" with no closing fence) is still the
        # ledger — it reached summaries_tesla.json and rendered on the
        # blog as a <pre>[]</pre> block. Accept it when nothing but
        # whitespace follows the body (Sep 4 2026 flagship pass).
        match = _UNCLOSED_TAIL_FENCE_RE.search(text)
    if match is None:
        return text, None

    cleaned = (text[: match.start()] + text[match.end():]).rstrip() + "\n"
    # Dec 8 2026: an EARLIER closed block (a combined generation that wrote
    # a ledger after both halves) stayed in the "clean" text and shipped
    # its raw JSON to the blog and the feed. The ledger is still the last
    # block; every other one is scaffolding and is removed too.
    cleaned = _CLAIMS_FENCE_RE.sub("", cleaned).rstrip() + "\n"
    body = match.group("body").strip()
    if not body:
        return cleaned, []
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError as exc:
        logger.warning(
            "Claims block present but not valid JSON (%s) — stripping it "
            "and treating the ledger as missing", exc,
        )
        return cleaned, None
    if not isinstance(parsed, list):
        logger.warning(
            "Claims block parsed to %s, expected a JSON array — treating "
            "the ledger as missing", type(parsed).__name__,
        )
        return cleaned, None
    claims = [c for c in parsed if isinstance(c, dict)]
    if len(claims) > MAX_CLAIMS_PER_EPISODE:
        logger.warning(
            "Claims ledger has %d entries — keeping the first %d",
            len(claims), MAX_CLAIMS_PER_EPISODE,
        )
        claims = claims[:MAX_CLAIMS_PER_EPISODE]
    return cleaned, claims


def strip_claims_block_for_validation(text: str) -> str:
    """Remove the fenced ledger before repetition/refusal validation.

    The ledger is repetitive by construction (the same JSON keys on every
    entry); letting the digest validators see it would trip the
    repeated-phrase guards and burn retry spend on well-formed output.
    """
    cleaned, _ = extract_claims_block(text)
    return cleaned


# One episode runs per process (run_show is invoked per show per day), and
# generate_digest may be called several times per episode (refusal retries,
# slow-news fallback, structural retry). Replace-on-stash keeps the ledger
# belonging to the LAST generated digest — the same accumulate-then-drain
# pattern digests/xai_grok.py uses for search-tool usage.
_STASHED_CLAIMS: Optional[List[dict]] = None

#: Oct 18 2026: run_show's structural digest retry runs under a deadline on a
#: worker thread that keeps running after the deadline fires. A generation the
#: caller has already abandoned must never write the stash — its ledger would
#: pair with a digest that never shipped. The caller marks the thread with
#: this attribute; the stash writers check it.
ABANDONED_THREAD_ATTR = "nerra_abandoned"


def thread_is_abandoned() -> bool:
    """True inside a generation the caller gave up waiting for."""
    import threading

    return bool(getattr(threading.current_thread(), ABANDONED_THREAD_ATTR, False))


def extract_and_stash(text: str) -> str:
    """Extract the ledger from generated text, stash it, return clean text."""
    global _STASHED_CLAIMS
    cleaned, claims = extract_claims_block(text)
    if thread_is_abandoned():
        logger.info("Source-integrity ledger from an abandoned generation "
                    "discarded (%s claim(s))", len(claims or []))
        return cleaned
    _STASHED_CLAIMS = claims
    if claims is not None:
        logger.info("Source-integrity ledger extracted: %d claim(s)", len(claims))
    return cleaned


def drain_stashed_claims() -> Optional[List[dict]]:
    """Return and clear the ledger stashed by the last generation call."""
    global _STASHED_CLAIMS
    claims, _STASHED_CLAIMS = _STASHED_CLAIMS, None
    return claims


def peek_stashed_claims() -> Optional[List[dict]]:
    """The stashed ledger without clearing it (a snapshot before a retry)."""
    return _STASHED_CLAIMS


def restore_stashed_claims(claims: Optional[List[dict]]) -> None:
    """Put a snapshot back: the digest it belongs to is the one shipping."""
    global _STASHED_CLAIMS
    _STASHED_CLAIMS = claims


# ---------------------------------------------------------------------------
# Fuzzy text matching
# ---------------------------------------------------------------------------

def _normalize(text: str) -> str:
    """Lowercase + collapse all whitespace + strip markdown emphasis/quotes."""
    text = re.sub(r"[*_`]+", "", text)
    text = text.replace("’", "'").replace("‘", "'")
    text = text.replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text).strip().lower()


def fuzzy_contains(needle: str, haystack: str,
                   threshold: float = QUOTE_MATCH_THRESHOLD) -> bool:
    """True when *needle* appears in *haystack* at >= *threshold* similarity.

    Normalised whitespace on both sides; exact substring short-circuits.
    Otherwise a sliding word-window of the needle's length is compared with
    :class:`difflib.SequenceMatcher` — cheap string matching, no model calls.
    """
    needle_n = _normalize(needle)
    haystack_n = _normalize(haystack)
    if not needle_n or not haystack_n:
        return False
    if needle_n in haystack_n:
        return True

    needle_words = needle_n.split()
    hay_words = haystack_n.split()
    win = len(needle_words)
    if win == 0 or len(hay_words) < max(3, int(win * threshold)):
        return False
    step = max(1, win // 2)
    for start in range(0, max(1, len(hay_words) - win + step), step):
        window = " ".join(hay_words[start:start + win + 3])
        # Score = how much of the NEEDLE aligns (in order) inside the
        # window; extra window context is free, so a quote survives the
        # source inserting a word. Matching blocks are ordered, so
        # reshuffled words score poorly.
        sm = SequenceMatcher(None, needle_n, window)
        matched = sum(b.size for b in sm.get_matching_blocks())
        if matched / len(needle_n) >= threshold:
            return True
    return False


_SALIENT_TOKEN_RE = re.compile(r"\b[A-Z][A-Za-z]{4,}\b|\b\d{4}\b")


def _salient_tokens(text: str) -> set:
    """Capitalised words (>=5 chars) + 4-digit years — the checkable anchors."""
    return {t.lower() for t in _SALIENT_TOKEN_RE.findall(text or "")}


# ---------------------------------------------------------------------------
# Ledger shape + anchoring
# ---------------------------------------------------------------------------

def claim_ids(claims: List[dict]) -> List[str]:
    """One UNIQUE id per ledger entry, by position.

    Dec 8 2026: the model writes the ids itself, and two entries sharing
    one (``c1`` twice) shared one verdict — every map keyed on the id kept
    the last entry's, so a claim whose source 404'd could be published as
    ``verified`` beside the one that did verify (and cover citation
    shapes it never earned). The first entry keeps its id; a later
    duplicate becomes ``<id>~<n>`` (n = its 1-based position). An entry
    with no id is ``c<n>`` as before. Every reader that maps a verdict back
    to an entry (the gate, :func:`strip_unverified`,
    :func:`flag_unverified`) derives ids here, from the same raw list.
    """
    out: List[str] = []
    seen: set = set()
    for i, claim in enumerate(claims):
        cid = str((claim.get("id") if isinstance(claim, dict) else "") or f"c{i + 1}")
        if cid in seen:
            cid = f"{cid}~{i + 1}"
        seen.add(cid)
        out.append(cid)
    return out


def validate_ledger_shape(claims: List[dict]) -> Tuple[List[dict], List[str]]:
    """Keep well-formed entries; report what was dropped and why."""
    valid: List[dict] = []
    errors: List[str] = []
    ids = claim_ids(claims)
    for i, claim in enumerate(claims):
        cid = ids[i]
        missing = [k for k in REQUIRED_CLAIM_KEYS
                   if not str(claim.get(k) or "").strip()]
        if missing:
            errors.append(f"{cid}: missing {', '.join(missing)}")
            continue
        url = str(claim["source_url"]).strip()
        if not re.match(r"^https?://", url):
            errors.append(f"{cid}: source_url is not an http(s) URL: {url!r}")
            continue
        entry = dict(claim)
        entry["id"] = cid
        # The design doc calls the anchor ``script_span``; the pipeline
        # anchors ledgers to the digest (the canonical artifact books,
        # blog and RSS derive from), so ``episode_span`` is canonical and
        # the doc's name is accepted as an alias.
        if not str(entry.get("episode_span") or "").strip():
            entry["episode_span"] = str(entry.get("script_span") or "").strip()
        valid.append(entry)
    return valid, errors


def anchor_claims(claims: List[dict],
                  episode_text: str) -> Tuple[List[dict], List[dict]]:
    """Split claims into (anchored, dropped) by span presence in the text.

    A claim whose ``episode_span`` no longer appears in the final text
    describes prose that was edited away (dedup passes, retry selection) —
    it must not be published as a citation for text that doesn't exist. An
    entry with no span at all anchors on salient-token overlap between the
    claim text and the episode.
    """
    anchored: List[dict] = []
    dropped: List[dict] = []
    for claim in claims:
        span = str(claim.get("episode_span") or "").strip()
        if span and fuzzy_contains(span, episode_text, threshold=0.8):
            anchored.append(claim)
            continue
        if not span:
            overlap = _salient_tokens(claim.get("claim", "")) & \
                _salient_tokens(episode_text)
            if len(overlap) >= 2:
                anchored.append(claim)
                continue
        dropped.append(claim)
    return anchored, dropped


# ---------------------------------------------------------------------------
# Source verification (URL resolves; quote appears in the source)
# ---------------------------------------------------------------------------

_TAG_RE = re.compile(r"<script\b.*?</script>|<style\b.*?</style>|<[^>]+>",
                     re.DOTALL | re.IGNORECASE)


def _html_to_text(body: str) -> str:
    return _html.unescape(_TAG_RE.sub(" ", body))


def default_fetch(url: str) -> Tuple[int, str]:
    """Fetch *url*, returning ``(status_code, text_body)``.

    Non-text content types return an empty body (a quote cannot be matched
    against bytes, and per the failure policy an unmatchable quote fails).
    Raises on transport errors — callers decide how a dead source counts.
    """
    import requests

    resp = requests.get(
        url,
        timeout=20,
        headers={"User-Agent": "Mozilla/5.0 (compatible; NerraSourceCheck/1.0)"},
        allow_redirects=True,
    )
    ctype = (resp.headers.get("content-type") or "").lower()
    if "html" in ctype or ctype.startswith("text/") or "xml" in ctype:
        return resp.status_code, resp.text
    return resp.status_code, ""


#: HTTP statuses that mean "this source could not be READ from our
#: infrastructure", not "this source does not support the claim". A 403
#: from a bot-blocking government site (officialgazette.gov.ph 403'd six
#: of eight claims on UC Ep99, 2026-08-24, and took the show down for two
#: days) says nothing about the citation's truth — unlike a 404 (the
#: source does not exist: the fabrication signature) or a 200 whose body
#: lacks the quote. Unreachable claims still FAIL the gate — the contract
#: stays "nothing unverified ships" — but they are labelled so the repair
#: pass can ask for a *fetchable* alternative source instead of treating
#: the model as a fabricator.
# Dec 8 2026: 402 (a paywall: USA Today, Detroit News) is unreachable too;
# it had been published as "not found", the fabrication label.
_UNREACHABLE_STATUSES = frozenset({401, 402, 403, 407, 408, 425, 429,
                                   500, 502, 503, 504, 522, 524})


def _is_unreachable(status: Optional[int]) -> bool:
    return status is None or status in _UNREACHABLE_STATUSES


_TRACKING_PARAMS = ("utm_", "ref", "ref_src", "s", "t", "fbclid", "gclid", "igshid", "mc_cid", "mc_eid")


_ARCHIVE_URL_RE = re.compile(
    r"^https?://web\.archive\.org/web/\d{4,14}[a-z_]*/(?P<orig>https?://.+)$", re.I)


def unwrap_archive_url(url: str) -> str:
    """The original page behind a Wayback Machine snapshot URL, else *url*."""
    m = _ARCHIVE_URL_RE.match(str(url or "").strip())
    return m.group("orig") if m else str(url or "")


def normalize_source_url(url: str) -> str:
    """One key per source: scheme, ``www.``, tracking params, trailing
    slash and the twitter/x split all dropped, host lower-cased."""
    from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
    u = str(url or "").strip()
    if not u:
        return ""
    try:
        parts = urlsplit(u)
    except ValueError:
        return u.lower()
    host = (parts.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host in ("twitter.com", "mobile.twitter.com", "mobile.x.com"):
        host = "x.com"
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not (k.lower().startswith("utm_") or k.lower() in _TRACKING_PARAMS)]
    path = (parts.path or "/").rstrip("/") or "/"
    return urlunsplit(("", host, path, urlencode(query), "")).lstrip("/")


def build_local_texts(articles: List[dict]) -> Dict[str, str]:
    """The text the pipeline ALREADY holds for each fetched source —
    an article's feed body or teaser, an X post's text — keyed by
    normalized URL. A claim whose source URL is one of these is
    verified against this copy first, so a publisher that 403s the
    runner or an x.com link (never fetchable by requests) cannot fail
    a claim the fetch stage itself supplied the evidence for."""
    out: Dict[str, str] = {}
    for art in articles or []:
        url = normalize_source_url(art.get("url") or "")
        if not url:
            continue
        if art.get("source_kind") == "research":
            # Oct 9 2026: a narrative research article's ``description`` is
            # the SEARCH MODEL's summary of the page, not the page. A quote
            # copied from it would verify as "fetched copy" while tracing to
            # nothing the publisher wrote. Only the fetched page text
            # (fetch_full_text) vouches; otherwise the claim goes to HTTP.
            keys = (("title", "full_text") if art.get("full_text_source") == "page"
                    else ("title",))
        else:
            keys = ("title", "content_text", "description", "summary")
            # Oct 17 2026: the PAGE this run fetched for the prompt
            # (engine.article_text, its own request headers) is the
            # publisher's own text too. The gate's HTTP check is a second,
            # differently-headed request: France24 refused it on 12 claims
            # in the week to Oct 17, and when the run's fetch had read the
            # page, that copy now vouches before any second request.
            # ``lead_text`` is the longer copy of a lead story's page.
            if art.get("full_text_source") == "page":
                keys = keys + ("lead_text" if art.get("lead_text") else "full_text",)
        text = " ".join(
            str(art.get(k) or "").strip() for k in keys if art.get(k)
        ).strip()
        if len(text) < 20:
            continue
        if url in out and len(out[url]) >= len(text):
            continue
        out[url] = text
    return out


def verify_claim_sources(
    claims: List[dict],
    fetch: Optional[Callable[[str], Tuple[int, str]]] = None,
    local_texts: Optional[Dict[str, str]] = None,
) -> List[dict]:
    """Run the §2.2 source checks; return one result dict per claim.

    Each result: ``{"id", "url", "resolved", "quote_found", "passed",
    "unreachable", "reason", "via"}``. URLs are fetched once each (deduped)
    with one retry on transport error. No model calls — HTTP + string
    matching only. ``unreachable`` marks fetch-blocked sources (403/429/
    5xx/transport) — still a failure, but distinct from the fabrication
    signature, and repairable with an alternative source.

    ``local_texts`` (Sep 17 2026) is the fetched copy the pipeline already
    holds for each source (:func:`build_local_texts`). A quote found in
    that copy passes WITHOUT an HTTP fetch (``via="fetched_copy"``): the
    evidence was supplied by the fetch stage, and Planetterrian was losing
    its X-sourced and paywalled-journal findings daily to 403s and x.com.
    A quote absent from the copy still goes to HTTP, and fails as before.
    """
    if fetch is None:
        fetch = default_fetch
    local = local_texts or {}

    cache: Dict[str, Tuple[Optional[int], str, str]] = {}

    def _fetch_cached(url: str) -> Tuple[Optional[int], str, str]:
        if url not in cache:
            last_exc = ""
            for _attempt in range(2):
                try:
                    status, body = fetch(url)
                    cache[url] = (status, body, "")
                    break
                except Exception as exc:  # noqa: BLE001 — transport failure
                    last_exc = str(exc)
            else:
                cache[url] = (None, "", last_exc)
        return cache[url]

    results: List[dict] = []
    for claim in claims:
        url = str(claim.get("source_url") or "").strip()
        _orig = unwrap_archive_url(url)
        if _orig != url:
            # Oct 18 2026: UC Ep146 cited invented Wayback snapshot URLs for
            # two true claims whose real PNAS pages its own Sources list
            # carried; the snapshots 404'd and the public record read
            # "not found". The archived page IS the original page.
            claim["source_url"] = url = _orig
        quote = str(claim.get("supporting_quote") or "").strip()
        local_text = local.get(normalize_source_url(url)) if local else None
        if local_text and quote and fuzzy_contains(quote, local_text):
            results.append({
                "id": claim.get("id", ""),
                "url": url,
                "resolved": True,
                "quote_found": True,
                "passed": True,
                "unreachable": False,
                "reason": "",
                "via": "fetched_copy",
            })
            continue
        status, body, err = _fetch_cached(url)
        resolved = status is not None and 200 <= status < 300 and bool(body.strip())
        quote_found = False
        if resolved and quote:
            source_text = _html_to_text(body)
            quote_found = fuzzy_contains(quote, source_text)
        if status is None:
            reason = f"fetch failed: {err}"
        elif not resolved:
            reason = (f"HTTP {status}" if status and not (200 <= status < 300)
                      else "empty or non-text body")
        elif not quote:
            reason = "no supporting_quote"
        elif not quote_found:
            reason = "supporting_quote not found in source"
        else:
            reason = ""
        # Oct 30 2026: a 2xx whose body we could not read (a PDF, an image,
        # an empty reply) says nothing about the claim. It was published as
        # "not found" — the fabrication class — for two true UC claims whose
        # sources are PDFs (the RSPCA review, the EIA report). It is
        # unreachable: still a gate failure, labelled for what it is.
        unread = (status is not None and 200 <= status < 300
                  and not bool(body.strip()))
        results.append({
            "id": claim.get("id", ""),
            "url": url,
            "resolved": resolved,
            "quote_found": quote_found,
            "passed": resolved and quote_found,
            "unreachable": not resolved and (_is_unreachable(status) or unread),
            "reason": reason,
            "via": "http",
        })
    return results


# ---------------------------------------------------------------------------
# Lint: citation-shaped prose must be covered by the ledger
# ---------------------------------------------------------------------------

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def find_citation_shapes(text: str) -> List[dict]:
    """All citation-shaped constructions in *text*, with their sentences."""
    findings: List[dict] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        for sentence in _SENTENCE_SPLIT_RE.split(line):
            for pat in _CITATION_SHAPE_RES:
                m = pat.search(sentence)
                if m:
                    findings.append({
                        "pattern": pat.pattern,
                        "match": m.group(0),
                        "sentence": sentence.strip(),
                    })
    return findings


def _sentence_covered(sentence: str, claim: dict) -> bool:
    span = str(claim.get("episode_span") or "").strip()
    if span and (fuzzy_contains(span, sentence, threshold=0.8)
                 or fuzzy_contains(sentence, span, threshold=0.8)):
        return True
    claim_text = " ".join(
        str(claim.get(k) or "") for k in ("claim", "episode_span")
    )
    overlap = _salient_tokens(sentence) & _salient_tokens(claim_text)
    return len(overlap) >= 2


def lint_uncovered_shapes(text: str, claims: List[dict]) -> List[dict]:
    """Citation-shaped sentences with no covering ledger entry."""
    uncovered: List[dict] = []
    for finding in find_citation_shapes(text):
        if not any(_sentence_covered(finding["sentence"], c) for c in claims):
            uncovered.append(finding)
    return uncovered


# ---------------------------------------------------------------------------
# The gate
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Reviewer-note leakage (WO-13, Sept 2026)
# ---------------------------------------------------------------------------

#: Fact-checker meta-commentary that must never survive into published
#: prose. Five parentheticals of this shape shipped inside chapter
#: bodies of the Volume 1 builds (2026-09-07) — "(No public source found
#: tying this specific manifold redesign to the reusability program;
#: keep the engineering point …)" — the verification workflow talking to
#: itself. They came from research-fleet rewrites applied to digests,
#: not from the pipeline's claim repair (which only ever writes ledger
#: entries), but the gate covers both: any parenthetical carrying these
#: phrases fails the episode and the book build.
REVIEWER_NOTE_PHRASE_RE = re.compile(
    r"\((?:[^()]{0,200})"
    r"(no public source|no published .{0,40}source|could not be traced|"
    r"cannot be traced|not supported by the sources|keep it general|"
    r"keep the engineering point|keep it framed|could not verify|"
    r"cannot verify|unverified|citation needed|source needed)"
    r"(?:[^()]{0,200})\)",
    re.IGNORECASE | re.DOTALL,
)
_PAREN_RE = re.compile(r"\(([^()]{40,})\)", re.DOTALL)
_NOTE_SOURCE_RE = re.compile(r"\bsource\b", re.IGNORECASE)
_NOTE_VERB_RE = re.compile(r"\b(found|traced|supported)\b", re.IGNORECASE)


def find_reviewer_notes(text: str) -> List[dict]:
    """Parentheticals that read as fact-checker notes rather than prose.

    Two shapes: (1) a parenthetical carrying one of the note phrases in
    ``REVIEWER_NOTE_PHRASE_RE``; (2) any parenthetical longer than 40
    characters that mentions "source" together with "found", "traced" or
    "supported". Returns ``[{"match": <parenthetical>, "reason": …}]``.
    """
    hits: List[dict] = []
    seen: set = set()

    def _is_link_target(span: str) -> bool:
        # A markdown link's parenthesised URL is not prose (Omni View
        # Ep014 linked a Fox News URL containing "unverified").
        return span[1:].lstrip().lower().startswith(("http://", "https://"))

    for m in REVIEWER_NOTE_PHRASE_RE.finditer(text or ""):
        span = m.group(0)
        if _is_link_target(span):
            continue
        if span not in seen:
            seen.add(span)
            hits.append({"match": span, "reason": f"note phrase {m.group(1)!r}"})
    for m in _PAREN_RE.finditer(text or ""):
        span = m.group(0)
        inner = m.group(1)
        if span in seen or _is_link_target(span):
            continue
        if _NOTE_SOURCE_RE.search(inner) and _NOTE_VERB_RE.search(inner):
            seen.add(span)
            hits.append({"match": span,
                         "reason": "parenthetical mentions a source being "
                                   "found/traced/supported"})
    return hits


@dataclass
class GateResult:
    passed: bool = True
    ledger_present: bool = False
    claims_total: int = 0
    claims_anchored: int = 0
    claims_verified: int = 0
    shape_errors: List[str] = field(default_factory=list)
    dropped_claims: List[dict] = field(default_factory=list)
    failed_verifications: List[dict] = field(default_factory=list)
    uncovered_shapes: List[dict] = field(default_factory=list)
    verified_claims: List[dict] = field(default_factory=list)
    #: Reviewer-note parentheticals found in the prose (WO-13) — a
    #: non-empty list fails the gate like an uncovered citation shape.
    reviewer_notes: List[dict] = field(default_factory=list)
    #: Sep 17 2026: claims verified against the fetched copy the
    #: pipeline already held (no HTTP) — see ``build_local_texts``.
    verified_from_fetched: int = 0
    #: Strip-mode record (Sep 17 2026): what left the digest, so the
    #: committed sidecar says what the gate removed — until now the
    #: sidecar showed the post-strip ledger and read "claims=0, passed".
    stripped_sentences: List[str] = field(default_factory=list)
    stripped_notes: List[str] = field(default_factory=list)
    removed_items: int = 0
    covered_by_item_source: int = 0
    #: Sep 18 2026: claims the repair pass brought from failed to
    #: verified (a grounded re-quote from the SAME source counts).
    repair_recovered: int = 0
    #: Sep 18 2026: what the gate saw BEFORE strip mode edited the digest
    #: — the failed verifications with their reasons, the failed entries
    #: with the quotes the model wrote, the uncovered sentences. The
    #: post-strip sidecar had read "claims=0, passed" on SpaceX Ep104 for
    #: five true sentences whose quotes were paraphrases.
    pre_strip: Optional[dict] = None
    #: Oct 1 2026 (flag mode): every verification result, verified ones
    #: included — the per-claim ``status`` is derived from these.
    verifications: List[dict] = field(default_factory=list)
    #: The failure policy that handled this result ("block" | "strip" |
    #: "flag" | "shadow"); set by the caller, "" when unknown.
    mode: str = ""
    #: Flag mode: the FULL ledger (verified AND unverified entries, each
    #: with ``status``) that the sidecar commits in place of
    #: ``verified_claims``. ``None`` outside flag mode.
    ledger: Optional[List[dict]] = None
    #: Flag mode: the sentences whose claims are unverified, for the
    #: surfaces that mark them; the counts the dashboard reads.
    flagged_sentences: List[str] = field(default_factory=list)
    flagged_count: int = 0
    verified_count: int = 0

    def summary(self) -> str:
        unreachable = sum(
            1 for v in self.failed_verifications if v.get("unreachable"))
        return (
            f"ledger={'yes' if self.ledger_present else 'MISSING'} "
            f"claims={self.claims_total} anchored={self.claims_anchored} "
            f"verified={self.claims_verified} "
            f"failed_verifications={len(self.failed_verifications)} "
            f"(unreachable_sources={unreachable}) "
            f"uncovered_citation_shapes={len(self.uncovered_shapes)} "
            f"reviewer_notes={len(self.reviewer_notes)}"
        )

    def to_report(self) -> dict:
        return {
            "passed": self.passed,
            "ledger_present": self.ledger_present,
            "claims_total": self.claims_total,
            "claims_anchored": self.claims_anchored,
            "claims_verified": self.claims_verified,
            "shape_errors": self.shape_errors,
            "dropped_claims": self.dropped_claims,
            "failed_verifications": self.failed_verifications,
            "uncovered_shapes": self.uncovered_shapes,
            "reviewer_notes": self.reviewer_notes,
            "verified_from_fetched": self.verified_from_fetched,
            "stripped_sentences": self.stripped_sentences,
            "stripped_notes": self.stripped_notes,
            "removed_items": self.removed_items,
            "covered_by_item_source": self.covered_by_item_source,
            "repair_recovered": self.repair_recovered,
            "pre_strip": self.pre_strip,
            # Oct 1 2026 (flag mode) — additive over the version-1 keys.
            "policy_version": SIDECAR_POLICY_VERSION,
            "mode": self.mode,
            "flagged_sentences": list(self.flagged_sentences),
            "flagged_count": self.flagged_count,
            "verified_count": (self.verified_count
                               if self.ledger is not None
                               else self.claims_verified),
        }


def run_source_integrity_gate(
    episode_text: str,
    claims: Optional[List[dict]],
    fetch: Optional[Callable[[str], Tuple[int, str]]] = None,
    verify_sources: bool = True,
    local_texts: Optional[Dict[str, str]] = None,
) -> GateResult:
    """Compose every check. ``passed`` is the blocking verdict.

    Failure policy (design doc §2.2): a claim that fails verification, or a
    citation-shaped construction with no covering verified claim, FAILS the
    gate. A soft failure here would reproduce exactly the
    silent-degradation class that produced fabricated provenance, so the
    caller in enforce mode must change what ships, never warn: BLOCK the
    episode (``on_failure: block``) or STRIP the failing sentences and
    re-run this gate on what is left (``on_failure: strip``,
    :func:`strip_unverified`) — the stripped text must pass this same
    function before it is published.

    A missing ledger is not by itself a failure: prose written entirely in
    the general form needs no ledger, and the lint decides — any
    citation-shaped sentence in ledgerless prose is uncovered by
    definition and fails.
    """
    result = GateResult()
    result.ledger_present = claims is not None
    raw_claims = claims or []
    result.claims_total = len(raw_claims)

    valid, shape_errors = validate_ledger_shape(raw_claims)
    result.shape_errors = shape_errors

    anchored, dropped = anchor_claims(valid, episode_text)
    result.claims_anchored = len(anchored)
    result.dropped_claims = [
        {"id": c.get("id", ""), "claim": c.get("claim", ""),
         "reason": "episode_span not found in final episode text"}
        for c in dropped
    ]

    if verify_sources and anchored:
        verifications = verify_claim_sources(anchored, fetch=fetch, local_texts=local_texts)
        by_id = {v["id"]: v for v in verifications}
        result.verifications = list(verifications)
        result.verified_claims = [
            c for c in anchored if by_id.get(c.get("id", ""), {}).get("passed")
        ]
        result.failed_verifications = [v for v in verifications if not v["passed"]]
        result.verified_from_fetched = sum(
            1 for v in verifications if v.get("passed") and v.get("via") == "fetched_copy")
    else:
        result.verified_claims = list(anchored) if not verify_sources else []
        result.failed_verifications = []
    result.claims_verified = len(result.verified_claims)

    # The lint covers shapes with VERIFIED claims only — an entry that
    # failed verification is precisely the fabrication signature and must
    # not launder the sentence it decorates.
    result.uncovered_shapes = lint_uncovered_shapes(
        episode_text, result.verified_claims,
    )

    # Reviewer notes in the prose (WO-13): fact-checker commentary is
    # never publishable, whatever the ledger says.
    result.reviewer_notes = find_reviewer_notes(episode_text)

    # Malformed entries also fail: the model asserted it had a source but
    # could not name one — that is a claim, not a formatting problem.
    result.passed = not (
        result.failed_verifications
        or result.uncovered_shapes
        or result.shape_errors
        or result.reviewer_notes
    )
    return result


# ---------------------------------------------------------------------------
# Claim repair — one bounded chance to re-source failed claims
# ---------------------------------------------------------------------------
# Discovered 2026-08-25 (UC Ep99, two lost days): the gate blocked because
# the topic's authoritative sources 403 GitHub's runner IPs and long
# statute pages defeat the fuzzy quote match — the FACTS were never
# disproven, the citations could not be READ. Repair asks the model, once,
# to re-source ONLY the failed claims (same claim text, a different
# fetchable source + verbatim quote), then re-verifies MECHANICALLY. The
# gate's contract is untouched: nothing ships unless every claim traces to
# a fetched, quote-matched source — repair just stops a bot-blocked
# government site from reading as fabrication.
#
# Sep 5 2026: the dominant enforce-mode block was never a failed
# verification. Every UC/FPD ledger since the counters exist was EMPTY
# (the appendix calls an empty array normal), so the gate's real trigger
# on the narrative shows was the citation-shape lint alone — and repair
# keyed on failed_verifications, so it never fired for it (UC 2026-09-05:
# claims=0, two uncovered shapes, blocked twice on one topic). Repair now
# also asks for a source for each UNCOVERED sentence, with the anchor
# pinned to the sentence itself; the full mechanical gate re-runs, so an
# unsourced sentence still blocks exactly as before.

REPAIR_MAX_CLAIMS = 10


def _uncovered_repair_items(uncovered: List[dict]) -> List[dict]:
    """Synthetic repair targets for citation-shaped sentences no VERIFIED
    ledger entry covers (Sep 5 2026). The sentence IS the anchor — the
    model may only supply the sourcing for it, never rewrite it."""
    items: List[dict] = []
    seen: set = set()
    for finding in uncovered:
        sentence = str(finding.get("sentence") or "").strip()
        if not sentence or sentence in seen:
            continue
        seen.add(sentence)
        items.append({
            "id": f"u{len(items) + 1}",
            "sentence": sentence,
            "match": str(finding.get("match") or ""),
        })
        if len(items) >= REPAIR_MAX_CLAIMS:
            break
    return items


#: Sep 18 2026: the fetched page's most relevant passage, handed to the
#: repair call so a paraphrased quote can be re-quoted VERBATIM from the
#: source the model already named. Bounded so ten claims stay well under
#: the call's context.
REPAIR_EXCERPT_MAX_CHARS = 1500


def source_excerpt_for_claim(claim_text: str, source_text: str,
                             max_chars: int = REPAIR_EXCERPT_MAX_CHARS) -> str:
    """The sentences of a fetched source that share the most content
    words with *claim_text*, returned in page order and capped at
    *max_chars*. Empty when no sentence shares two content words — the
    page does not discuss the claim, and the repair must find another
    source or drop it."""
    toks = _content_tokens(claim_text)
    if not toks or not source_text:
        return ""
    flat = re.sub(r"\s+", " ", source_text).strip()
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(flat)
                 if len(s.strip()) >= 20]
    scored = []
    for i, s in enumerate(sentences):
        overlap = len(toks & _content_tokens(s))
        if overlap >= 2:
            scored.append((overlap, -i, s))
    if not scored:
        return ""
    scored.sort(reverse=True)
    picked: List[Tuple[int, str]] = []
    used = 0
    for overlap, neg_i, s in scored:
        if used + len(s) + 1 > max_chars:
            continue
        picked.append((-neg_i, s))
        used += len(s) + 1
    picked.sort()
    return " ".join(s for _, s in picked)


def _quote_consistent_with_claim(quote: str, claim_text: str) -> bool:
    """A repair quote must be ABOUT the claim it is offered for: two
    shared content words, or a shared number. Without this a re-quote
    from a fetched page could be any sentence on it — verbatim, so the
    mechanical check passes, and unrelated, so it launders the claim."""
    q = _content_tokens(quote)
    c = _content_tokens(claim_text)
    if len(q & c) >= 2:
        return True
    nq = set(re.findall(r"\d[\d,.]*\d|\d", quote or ""))
    nc = set(re.findall(r"\d[\d,.]*\d|\d", claim_text or ""))
    return bool(nq & nc)


def build_repair_prompt(episode_text: str, failed: List[dict],
                        claims: List[dict],
                        uncovered_items: Optional[List[dict]] = None,
                        excerpts: Optional[Dict[str, str]] = None) -> str:
    """Prompt for the one-shot repair call. *failed* are verification
    results; *claims* the original ledger entries (for claim text);
    *uncovered_items* (from ``_uncovered_repair_items``) are
    citation-shaped sentences with no covering verified entry;
    *excerpts* (Sep 18 2026) maps a failed claim's id to the passage of
    its FETCHED source that discusses the claim, for claims whose source
    resolved but whose quote was not verbatim."""
    by_id = {str(c.get("id", "")): c for c in claims}
    excerpts = excerpts or {}
    lines = []
    any_excerpt = False
    for v in failed[:REPAIR_MAX_CLAIMS]:
        cid = str(v.get("id", ""))
        claim = by_id.get(cid, {})
        excerpt = excerpts.get(cid, "")
        if v.get("unreachable"):
            why = ("the source could not be fetched from our verification "
                   "infrastructure (it may block automated readers)")
        elif excerpt:
            any_excerpt = True
            why = ("the source WAS fetched and read, but the supporting_quote "
                   "is not in it verbatim (it was paraphrased). The page's "
                   "most relevant passage follows as fetched_passage: if it "
                   "supports the claim, KEEP this source_url and copy the "
                   "supporting_quote VERBATIM from that passage")
        else:
            why = f"verification failed: {v.get('reason', 'unknown')}"
        lines.append(
            f"- id: {cid}\n"
            f"  claim: {claim.get('claim', '')}\n"
            f"  episode_span: {claim.get('episode_span', '')}\n"
            f"  original_source: {v.get('url', '')}\n"
            f"  problem: {why}"
            + (f"\n  fetched_passage: {excerpt}" if excerpt else "")
        )
    sections = []
    if lines:
        same_source_rule = (
            " The same source_url is allowed ONLY where a fetched_passage is "
            "shown and supports the claim — then the supporting_quote must be "
            "copied VERBATIM from that passage (exact characters, 5-25 words); "
            "everywhere else the source_url must be DIFFERENT."
            if any_excerpt else ""
        )
        sections.append(
            "Some claims in an episode's source ledger failed automated "
            "verification. For EACH claim below, provide a replacement ledger "
            "entry with a DIFFERENT source_url that (a) directly supports the "
            "claim, (b) is publicly fetchable without login or bot-blocking "
            "(prefer major encyclopedias, news organizations, .edu pages, "
            "archived copies), and (c) a supporting_quote of 5-25 words copied "
            "VERBATIM from that source's text." + same_source_rule + " Keep "
            "the claim and episode_span "
            "EXACTLY as given — only the sourcing changes. If you cannot find "
            "a genuine source for a claim, omit it (an omitted claim blocks "
            "publication — never invent a source).\n\n"
            "Failed claims:\n" + "\n".join(lines)
        )
    unc_lines = []
    for item in uncovered_items or []:
        unc_lines.append(
            f"- id: {item['id']}\n"
            f"  sentence: {item['sentence']}"
        )
    if unc_lines:
        sections.append(
            "The following sentences in the episode assert checkable "
            "provenance (a study, a dated institutional action, a statistic, "
            "an attributed finding) but NO ledger entry covers them. For EACH "
            "sentence, provide a ledger entry: episode_span EXACTLY the "
            "sentence as given, claim = the specific fact it asserts in one "
            "plain sentence, source_url = a real, publicly fetchable page "
            "that directly supports that fact (prefer major encyclopedias, "
            "news organizations, .edu or .gov pages, archived copies), and a "
            "supporting_quote of 5-25 words copied VERBATIM from that page. "
            "If you cannot find a genuine source for a sentence, omit it (an "
            "omitted sentence blocks publication — never invent a source).\n\n"
            "Unsourced sentences:\n" + "\n".join(unc_lines)
        )
    return (
        "\n\n".join(sections) + "\n\n"
        "Episode text (for context):\n---\n" + episode_text[:6000] + "\n---\n\n"
        "Reply with ONLY a JSON array of objects with keys: id, claim, "
        "episode_span, source_url, supporting_quote."
    )


def parse_repair_response(text: str) -> List[dict]:
    """Extract the repair call's JSON array; [] on any shape problem."""
    if not text:
        return []
    m = re.search(r"\[.*\]", text, re.DOTALL)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    return [e for e in data if isinstance(e, dict)]


def attempt_claim_repair(
    episode_text: str,
    gate: GateResult,
    claims: List[dict],
    generate: Callable[[str], str],
    fetch: Optional[Callable[[str], Tuple[int, str]]] = None,
    local_texts: Optional[Dict[str, str]] = None,
) -> Tuple[GateResult, List[dict]]:
    """One bounded repair pass. Returns ``(new_gate_result, new_claims)``.

    *generate* is the injected LLM call (prompt -> text). The repaired
    ledger replaces failed entries with the model's re-sourced versions
    (id-matched; a claim the model omitted stays failed), then the FULL
    gate re-runs — anchoring, mechanical verification, and the lint all
    apply to the repaired ledger exactly as to the original. Any error
    returns the original result unchanged (repair can only help, never
    mask)."""
    # A sentence whose ledger entry FAILED verification is already a repair
    # target through that entry (the lint lists it as uncovered because
    # only verified entries cover) — don't ask for it twice under a
    # synthetic id, or the two answers race for one anchor.
    failed_ids = {str(v.get("id", "")) for v in gate.failed_verifications}
    failed_claims = [c for c in claims if str(c.get("id", "")) in failed_ids]
    uncovered_items = _uncovered_repair_items([
        u for u in gate.uncovered_shapes
        if not any(_sentence_covered(str(u.get("sentence") or ""), c)
                   for c in failed_claims)
    ])
    if gate.passed or not (gate.failed_verifications or uncovered_items):
        return gate, claims

    # Sep 18 2026 (SpaceX Ep104): five claims failed with their sources
    # RESOLVED — the facts were on the pages (WESH's own headline was the
    # Shotwell claim), the model's quotes were paraphrases, and the repair
    # asked for a DIFFERENT url, so a truthful model omitted every one
    # and five true sentences were stripped. For a resolved source the
    # repair now carries the page's relevant passage and lets the model
    # re-quote verbatim from the SAME source; the 0.9 quote check below
    # is unchanged, and an unrelated verbatim sentence is rejected by
    # ``_quote_consistent_with_claim``.
    by_cid = {str(c.get("id", "")): c for c in claims}
    _fetch_fn = fetch or default_fetch
    _local = local_texts or {}
    excerpts: Dict[str, str] = {}
    for v in gate.failed_verifications:
        if not v.get("resolved") or v.get("unreachable"):
            continue
        cid = str(v.get("id", ""))
        claim = by_cid.get(cid) or {}
        url = str(v.get("url") or claim.get("source_url") or "").strip()
        if not url:
            continue
        page = ""
        try:
            status, body = _fetch_fn(url)
            if status is not None and 200 <= status < 300:
                page = _html_to_text(body or "")
        except Exception:  # noqa: BLE001 — the local copy is the fallback
            page = ""
        if not page.strip():
            page = _local.get(normalize_source_url(url)) or ""
        excerpt = source_excerpt_for_claim(
            f"{claim.get('claim', '')} {claim.get('episode_span', '')}", page)
        if excerpt:
            excerpts[cid] = excerpt

    try:
        prompt = build_repair_prompt(
            episode_text, gate.failed_verifications, claims, uncovered_items,
            excerpts=excerpts)
        raw = generate(prompt)
        replacements = parse_repair_response(raw)
    except Exception as exc:  # noqa: BLE001 — repair is best-effort
        logger.warning("claim repair call failed: %s", exc)
        return gate, claims
    if not replacements:
        logger.warning(
            "claim repair produced no usable replacements (response head: %r)",
            (raw or "")[:200])
        return gate, claims

    def _claim_text(cid: str) -> str:
        c = by_cid.get(cid) or {}
        return f"{c.get('claim', '')} {c.get('episode_span', '')}"

    inconsistent = 0
    by_id = {}
    for r in replacements:
        rid = str(r.get("id", ""))
        if rid not in failed_ids:
            continue
        if not _quote_consistent_with_claim(
                str(r.get("supporting_quote") or ""), _claim_text(rid)):
            inconsistent += 1
            continue
        by_id[rid] = r
    # Entries the model supplied for uncovered sentences (Sep 5 2026):
    # the anchor is PINNED to the exact sentence the lint flagged, so the
    # only thing the model contributed is the sourcing — which the full
    # gate below verifies mechanically before the sentence counts as
    # covered. Ids are synthetic (u1..uN) and never shadow a real entry.
    existing_ids = {str(c.get("id", "")) for c in claims}
    uncovered_by_id = {it["id"]: it for it in uncovered_items
                       if it["id"] not in existing_ids}
    new_entries: List[dict] = []
    for r in replacements:
        rid = str(r.get("id", ""))
        item = uncovered_by_id.get(rid)
        if item is None:
            continue
        if not _quote_consistent_with_claim(
                str(r.get("supporting_quote") or ""), item["sentence"]):
            inconsistent += 1
            continue
        uncovered_by_id.pop(rid)
        entry = dict(r)
        entry["id"] = rid
        entry["episode_span"] = item["sentence"]
        if not str(entry.get("claim") or "").strip():
            entry["claim"] = item["sentence"]
        entry.setdefault("confidence", "medium")
        new_entries.append(entry)
    if not by_id and not new_entries:
        return gate, claims
    repaired: List[dict] = []
    for claim in claims:
        cid = str(claim.get("id", ""))
        if cid in by_id:
            replacement = dict(by_id[cid])
            # The claim text and anchor are NOT the model's to rewrite in
            # a repair — only the sourcing. Keep the originals.
            replacement["claim"] = claim.get("claim", "")
            replacement["episode_span"] = claim.get("episode_span", "")
            replacement["id"] = cid
            repaired.append(replacement)
        else:
            repaired.append(claim)
    repaired.extend(new_entries)
    if inconsistent:
        logger.warning(
            "claim repair: %d replacement quote(s) rejected as unrelated to "
            "the claim they were offered for", inconsistent)
    new_gate = run_source_integrity_gate(episode_text, repaired, fetch=fetch, local_texts=local_texts)
    target_ids = failed_ids | {it["id"] for it in uncovered_items}
    new_gate.repair_recovered = sum(
        1 for c in new_gate.verified_claims
        if str(c.get("id", "")) in target_ids)
    logger.info(
        "claim repair: %d replacement(s) tried (%d with a fetched passage) — "
        "gate now %s, %d claim(s) recovered (%s)",
        len(by_id) + len(new_entries), len(excerpts),
        "PASSED" if new_gate.passed else "still failing",
        new_gate.repair_recovered, new_gate.summary(),
    )
    return new_gate, repaired


# ---------------------------------------------------------------------------
# Strip mode (Sep 12 2026) — enforcement on every show without losing days
# ---------------------------------------------------------------------------
#
# Shadow-mode data on the news shows (last seven episodes each): enforcing
# the block policy as-is would have skipped SpaceX 2/7, Tesla 2/7, FF 4/7,
# PT 4/7, MIT 1/7 — for malformed ledger entries (the model omitted the
# quote), one citation-shaped sentence on an empty-ledger episode, or a
# 403 from the publisher. None was a proven fabrication, and a skipped
# daily news episode is a lost day. Strip mode keeps the contract that
# nothing unverified is published — it removes the sentence instead of
# the episode — and hands the mechanical gate the final word.

_CONTENT_STOP = frozenset("""
about above after again against almost along already also although among
around because been before being below between both could does doing
during each either every from further having here into more most much
must never nothing often only other over same should since some still such
than that their them then there these they this those through under until
very were what when where which while whose will with within without would
your said says will week today yesterday tomorrow percent according
""".split())
_CONTENT_TOKEN_RE = re.compile(r"[A-Za-zÀ-ÿА-Яа-я0-9][A-Za-zÀ-ÿА-Яа-я0-9'\-]{3,}")


def _content_tokens(text: str) -> set:
    """Lower-cased content words (4+ chars, stop-words removed) — the
    vocabulary two sentences share when they tell the same fact."""
    return {t.lower() for t in _CONTENT_TOKEN_RE.findall(text or "")
            if t.lower() not in _CONTENT_STOP}


_ITEM_START_RE = re.compile(r"^\s*(?:\d+[.)]\s+|[-*•]\s+)")
_HEADER_RE = re.compile(r"^\s*(#{1,6}\s|\*\*(?:HOOK|ЗАГОЛОВОК|TITLE)\b|>\s*\*\*)", re.IGNORECASE)
_SOURCE_LINE_RE = re.compile(r"^\s*\**\s*(?:Source|Sources|Источник)\b", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s)\]>\"']+")


@dataclass
class StripResult:
    text: str
    claims: List[dict]
    removed_sentences: List[str] = field(default_factory=list)
    removed_notes: List[str] = field(default_factory=list)
    removed_items: int = 0
    covered_by_item_source: int = 0
    gate: Optional[GateResult] = None


def _blocks(lines: List[str]) -> List[Tuple[int, int]]:
    """(start, end) line ranges of the digest's items/paragraphs: a block
    starts at a numbered/bulleted item or a header and runs to the next."""
    starts = [i for i, ln in enumerate(lines)
              if _ITEM_START_RE.match(ln) or _HEADER_RE.match(ln)]
    if not starts or starts[0] != 0:
        starts.insert(0, 0)
    out = []
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else len(lines)
        out.append((s, e))
    return out


def _block_source_url(lines: List[str], start: int, end: int) -> str:
    """The item's own Source URL (a ``Source:`` line or the block's last
    markdown link), or ''."""
    src = ""
    for ln in lines[start:end]:
        if _SOURCE_LINE_RE.match(ln):
            m = _URL_RE.search(ln)
            if m:
                return m.group(0).rstrip(".,;")
        m = _URL_RE.search(ln)
        if m:
            src = m.group(0).rstrip(".,;")
    return src


def _remove_sentence_from_line(line: str, sentence: str) -> Tuple[str, bool]:
    """Drop one sentence from a line (exact, then fuzzy); returns
    ``(new_line, removed)``. The line's markdown prefix is kept."""
    sentence = (sentence or "").strip()
    if not sentence:
        return line, False
    if sentence in line:
        new = line.replace(sentence, "", 1)
        return re.sub(r"[ \t]{2,}", " ", new).rstrip(), True
    parts = _SENTENCE_SPLIT_RE.split(line)
    kept = []
    removed = False
    for p in parts:
        if not removed and fuzzy_contains(p, sentence, threshold=0.85) \
                and fuzzy_contains(sentence, p, threshold=0.85):
            removed = True
            continue
        kept.append(p)
    if not removed:
        return line, False
    return " ".join(kept).rstrip(), True


def remove_sentences(text: str, sentences: List[str],
                     protect_headers: bool = True) -> Tuple[str, List[str]]:
    """Remove each of ``sentences`` from ``text`` (one occurrence each).
    Header / HOOK lines are never edited when ``protect_headers``. Returns
    ``(new_text, actually_removed)``."""
    lines = text.splitlines()
    removed: List[str] = []
    for sentence in sentences:
        for i, ln in enumerate(lines):
            if protect_headers and _HEADER_RE.match(ln):
                continue
            new, ok = _remove_sentence_from_line(ln, sentence)
            if ok:
                lines[i] = new
                removed.append(sentence)
                break
    return "\n".join(lines), removed


def _drop_empty_items(text: str) -> Tuple[str, int]:
    """An item whose body lost every prose line goes entirely (a headline
    with only a Source line under it asserts nothing)."""
    lines = text.splitlines()
    keep = [True] * len(lines)
    dropped = 0
    for s, e in _blocks(lines):
        if not _ITEM_START_RE.match(lines[s]):
            continue
        body = lines[s + 1:e]
        prose = [ln for ln in body
                 if ln.strip() and not _SOURCE_LINE_RE.match(ln)
                 and not _URL_RE.fullmatch(ln.strip())]
        first = _ITEM_START_RE.sub("", lines[s]).strip()
        # A one-line item carries its body on the headline line.
        first_prose = re.sub(r"\*\*[^*]+\*\*", "", first).strip(" :—-")
        if not prose and len(first_prose) < 20:
            for i in range(s, e):
                keep[i] = False
            dropped += 1
    if not dropped:
        return text, 0
    out = [ln for ln, k in zip(lines, keep) if k]
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(out))
    return cleaned, dropped


def strip_unverified(
    episode_text: str,
    gate: GateResult,
    claims: List[dict],
    fetch: Optional[Callable[[str], Tuple[int, str]]] = None,
    verify_sources: bool = True,
    local_texts: Optional[Dict[str, str]] = None,
) -> StripResult:
    """Strip-mode enforcement: remove what the gate could not vouch for,
    then re-run the FULL mechanical gate on the stripped text + ledger.

    Removed: the anchored sentence of every claim whose source failed or
    was unreachable; the sentence of every malformed ledger entry (the
    entry itself leaves the ledger); every uncovered citation-shaped
    sentence whose enclosing item has no Source URL that resolves (an
    item-level source that answers 2xx counts as sourcing the item's
    sentences — counted in ``covered_by_item_source``); every reviewer-
    note parenthetical (the note only, the sentence stays). An item that
    loses its whole body is removed. HOOK / header lines are never edited:
    a failure there still blocks.
    """
    if gate.passed:
        return StripResult(text=episode_text, claims=list(claims), gate=gate)
    if fetch is None:
        fetch = default_fetch
    _cache: Dict[str, Tuple[Optional[int], str]] = {}

    def _resolves(url: str) -> bool:
        if not url:
            return False
        if url not in _cache:
            try:
                _cache[url] = fetch(url)
            except Exception:  # noqa: BLE001 — transport failure
                _cache[url] = (None, "")
        status, body = _cache[url]
        return status is not None and 200 <= status < 300 and bool((body or "").strip())

    # Ids as validate_ledger_shape derives them — an entry the model left
    # without an id is reported as ``c<n>`` and must still be found here.
    _ids = claim_ids(claims)
    _cid = lambda i, c: _ids[i]  # noqa: E731
    by_id = {_cid(i, c): c for i, c in enumerate(claims)}
    to_remove: List[str] = []
    bad_ids: set = set()

    for v in gate.failed_verifications:
        cid = str(v.get("id", ""))
        bad_ids.add(cid)
        span = str((by_id.get(cid) or {}).get("episode_span") or "").strip()
        if span:
            to_remove.append(span)

    for err in gate.shape_errors:
        cid = str(err).split(":", 1)[0].strip()
        bad_ids.add(cid)
        entry = by_id.get(cid) or {}
        span = str(entry.get("episode_span") or entry.get("script_span") or "").strip()
        if span:
            to_remove.append(span)
        else:
            # No anchor: find the sentence the claim text describes.
            toks = _content_tokens(str(entry.get("claim") or ""))
            if len(toks) >= 3:
                for ln in episode_text.splitlines():
                    if _HEADER_RE.match(ln):
                        continue
                    for sent in _SENTENCE_SPLIT_RE.split(ln):
                        if len(toks & _content_tokens(sent)) >= max(3, int(0.6 * len(toks))):
                            to_remove.append(sent.strip())
                            break
                    else:
                        continue
                    break

    covered_by_item = 0
    lines = episode_text.splitlines()
    blocks = _blocks(lines)
    for u in gate.uncovered_shapes:
        sentence = str(u.get("sentence") or "").strip()
        if not sentence:
            continue
        item_url = ""
        for s, e in blocks:
            if any(sentence in ln or fuzzy_contains(sentence, ln, threshold=0.85)
                   for ln in lines[s:e]):
                item_url = _block_source_url(lines, s, e)
                break
        if item_url and (not verify_sources or _resolves(item_url)):
            covered_by_item += 1
            continue
        to_remove.append(sentence)

    # De-duplicate while keeping order.
    seen: set = set()
    ordered = [s for s in to_remove if not (s in seen or seen.add(s))]
    text, removed = remove_sentences(episode_text, ordered)

    removed_notes: List[str] = []
    for n in gate.reviewer_notes:
        match = str(n.get("match") or "")
        if match and match in text:
            text = text.replace(match, "", 1)
            removed_notes.append(match)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r" +([.,;:])", r"\1", text)
    text, dropped = _drop_empty_items(text)

    stripped_claims = [c for i, c in enumerate(claims) if _cid(i, c) not in bad_ids]
    new_gate = run_source_integrity_gate(
        text, stripped_claims, fetch=fetch, verify_sources=verify_sources,
        local_texts=local_texts,
    )
    # The re-gate does not know about item-level sourcing; a shape whose
    # item carries a resolving Source URL was kept on purpose above and
    # counts as covered here too (same URL cache, no second fetch).
    if new_gate.uncovered_shapes:
        still: List[dict] = []
        new_lines = text.splitlines()
        new_blocks = _blocks(new_lines)
        for u in new_gate.uncovered_shapes:
            sentence = str(u.get("sentence") or "").strip()
            item_url = ""
            for s, e in new_blocks:
                if any(sentence in ln or fuzzy_contains(sentence, ln, threshold=0.85)
                       for ln in new_lines[s:e]):
                    item_url = _block_source_url(new_lines, s, e)
                    break
            if item_url and (not verify_sources or _resolves(item_url)):
                continue
            still.append(u)
        new_gate.uncovered_shapes = still
        new_gate.passed = not (
            new_gate.failed_verifications or new_gate.uncovered_shapes
            or new_gate.shape_errors or new_gate.reviewer_notes
        )
    # The committed sidecar records what left the digest (Sep 17 2026)
    # and WHY (Sep 18 2026): the verdicts and the model's own quotes as
    # the gate saw them before the strip, so a review can tell a
    # paraphrased quote from a fabricated source without the run log.
    new_gate.stripped_sentences = list(removed)
    new_gate.stripped_notes = list(removed_notes)
    new_gate.removed_items = dropped
    new_gate.covered_by_item_source = covered_by_item
    new_gate.repair_recovered = int(getattr(gate, "repair_recovered", 0) or 0)
    new_gate.pre_strip = {
        "failed_verifications": [dict(v) for v in gate.failed_verifications],
        "failed_claims": [
            {k: str((by_id.get(str(v.get("id", ""))) or {}).get(k) or "")
             for k in ("id", "claim", "episode_span", "source_url",
                       "supporting_quote")}
            for v in gate.failed_verifications
            if str(v.get("id", "")) in by_id
        ],
        "uncovered_shapes": [str(u.get("sentence") or "")
                             for u in gate.uncovered_shapes],
        "shape_errors": list(gate.shape_errors),
    }
    logger.warning(
        "source-integrity strip: removed %d sentence(s), %d reviewer note(s), "
        "%d whole item(s); %d uncovered shape(s) covered by their item's "
        "Source URL — gate now %s (%s)",
        len(removed), len(removed_notes), dropped, covered_by_item,
        "PASSED" if new_gate.passed else "still failing", new_gate.summary(),
    )
    return StripResult(
        text=text, claims=stripped_claims, removed_sentences=removed,
        removed_notes=removed_notes, removed_items=dropped,
        covered_by_item_source=covered_by_item, gate=new_gate,
    )


def strip_script_sentences(script: str, removed_sentences: List[str],
                           min_share: float = 0.5) -> Tuple[str, int]:
    """Remove every script sentence that tells a removed digest sentence:
    a script sentence goes when it carries at least ``min_share`` of a
    removed sentence's content words (and at least three of them)."""
    targets = [(_content_tokens(s), s) for s in removed_sentences]
    targets = [(t, s) for t, s in targets if len(t) >= 3]
    if not targets or not script:
        return script, 0
    out_lines: List[str] = []
    n = 0
    for line in script.splitlines():
        if not line.strip():
            out_lines.append(line)
            continue
        m = re.match(r"^(\s*[A-ZА-Я][A-Za-zА-Яа-я .'-]{0,30}:\s*)", line)
        prefix = m.group(1) if m else ""
        body = line[len(prefix):]
        kept = []
        for sent in _SENTENCE_SPLIT_RE.split(body):
            toks = _content_tokens(sent)
            hit = any(len(toks & t) >= max(3, int(min_share * len(t))) for t, _ in targets)
            if hit:
                n += 1
                continue
            kept.append(sent)
        new_body = " ".join(k for k in kept if k.strip()).strip()
        if new_body:
            out_lines.append(prefix + new_body)
        elif not prefix:
            out_lines.append("")
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines))
    return text, n


# ---------------------------------------------------------------------------
# Flag mode (Oct 1 2026) — publish with the status visible, verify again later
# ---------------------------------------------------------------------------
#
# Strip mode kept the contract "nothing unverified ships" and paid for it in
# TRUE sentences: SpaceX Ep104 lost five (every source resolved; the quotes
# were paraphrases), MIT Ep187 lost the NASDAQ close, Prediction Markets
# lost the hurricane contract on 10-01, and UC — on block — skipped 11 of
# its last 28 days. The model's training data lags the 24-hour cycle, so a
# sourced, timely story is exactly what the gate cannot vouch for on the
# day. Flag mode removes NOTHING from the digest or the script: every ledger
# entry carries a ``status``, the unverified sentences are listed for the
# surfaces, the episode publishes, and ``scripts/reverify_claims.py``
# re-runs the mechanical check nightly for a week (``verified_later``).
# The one thing still REMOVED is a reviewer-note parenthetical: it is the
# model's note to itself, never news.


@dataclass
class FlagResult:
    text: str
    #: The full ledger — every entry with ``status`` (verified and not).
    claims: List[dict]
    flagged_sentences: List[str] = field(default_factory=list)
    removed_notes: List[str] = field(default_factory=list)
    covered_by_item_source: int = 0
    gate: Optional[GateResult] = None


def _sentence_for_entry(entry: dict, episode_text: str) -> str:
    """The digest sentence an entry describes: its anchor when it has one,
    else the sentence sharing most of the claim's content words (the
    strip-mode lookup for a malformed, anchorless entry)."""
    span = str(entry.get("episode_span") or entry.get("script_span") or "").strip()
    if span:
        return span
    toks = _content_tokens(str(entry.get("claim") or ""))
    if len(toks) < 3:
        return ""
    for ln in episode_text.splitlines():
        if _HEADER_RE.match(ln):
            continue
        for sent in _SENTENCE_SPLIT_RE.split(ln):
            if len(toks & _content_tokens(sent)) >= max(3, int(0.6 * len(toks))):
                return sent.strip()
    return ""


def _item_source_url_for_sentence(sentence: str, lines: List[str],
                                  blocks: List[Tuple[int, int]]) -> str:
    for s, e in blocks:
        if any(sentence in ln or fuzzy_contains(sentence, ln, threshold=0.85)
               for ln in lines[s:e]):
            return _block_source_url(lines, s, e)
    return ""


def flag_unverified(
    episode_text: str,
    gate: GateResult,
    claims: List[dict],
    fetch: Optional[Callable[[str], Tuple[int, str]]] = None,
    verify_sources: bool = True,
) -> FlagResult:
    """Flag-mode enforcement: label every ledger entry, remove nothing.

    Every entry in *claims* gets a ``status`` from the gate's verdicts
    (``verified`` / ``verified_from_fetched`` / ``unverified_unreachable``
    / ``unverified_not_found`` / ``unverified_quote_mismatch`` /
    ``malformed``); each uncovered citation shape becomes an entry with
    ``status: unverified_uncovered`` carrying the sentence as ``claim``
    and no url — unless its item carries a resolving ``Source:`` URL,
    which counts as sourcing the item (the strip-mode rule, counted in
    ``covered_by_item_source``). Reviewer-note parentheticals are the one
    thing removed from the text. The returned gate carries ``mode="flag"``,
    the full ``ledger``, ``flagged_sentences`` and the two counts; its
    mechanical ``passed`` verdict is left as the gate found it — the
    sidecar must say the episode shipped with unverified claims, not that
    they passed.
    """
    if fetch is None:
        fetch = default_fetch
    _cache: Dict[str, Tuple[Optional[int], str]] = {}

    def _resolves(url: str) -> bool:
        if not url:
            return False
        if url not in _cache:
            try:
                _cache[url] = fetch(url)
            except Exception:  # noqa: BLE001 — transport failure
                _cache[url] = (None, "")
        status, body = _cache[url]
        return status is not None and 200 <= status < 300 and bool((body or "").strip())

    _ids = claim_ids(claims)
    _cid = lambda i, c: _ids[i]  # noqa: E731
    verdict_by_id = {str(v.get("id", "")): v for v in gate.verifications}
    failed_ids = {str(v.get("id", "")) for v in gate.failed_verifications}
    verified_ids = {str(c.get("id", "")) for c in gate.verified_claims}
    malformed_ids = {str(e).split(":", 1)[0].strip() for e in gate.shape_errors}
    dropped_ids = {str(d.get("id", "")) for d in gate.dropped_claims}

    ledger: List[dict] = []
    flagged: List[str] = []
    for i, claim in enumerate(claims):
        cid = _cid(i, claim)
        if cid in dropped_ids:
            # Describes text that was edited away — recorded under
            # ``gate.dropped_claims``, never a citation for absent prose.
            continue
        entry = dict(claim)
        entry["id"] = cid
        if cid in malformed_ids:
            status = CLAIM_STATUS_MALFORMED
        elif cid in verified_ids:
            v = verdict_by_id.get(cid) or {}
            status = (CLAIM_STATUS_VERIFIED_FROM_FETCHED
                      if v.get("via") == "fetched_copy" else CLAIM_STATUS_VERIFIED)
        elif cid in failed_ids:
            status = status_for_verification(verdict_by_id.get(cid) or {})
        elif cid in verdict_by_id:
            status = status_for_verification(verdict_by_id[cid])
        else:
            # No verdict (verify_sources off): anchored but unchecked —
            # the gate counts it verified in that configuration.
            status = CLAIM_STATUS_VERIFIED
        entry["status"] = status
        if status in UNVERIFIED_STATUSES:
            v = verdict_by_id.get(cid) or {}
            if v.get("reason"):
                entry["status_reason"] = str(v["reason"])
            sentence = _sentence_for_entry(entry, episode_text)
            if sentence:
                flagged.append(sentence)
        ledger.append(entry)

    covered_by_item = 0
    lines = episode_text.splitlines()
    blocks = _blocks(lines)
    n_uncovered = 0
    for u in gate.uncovered_shapes:
        sentence = str(u.get("sentence") or "").strip()
        if not sentence:
            continue
        item_url = _item_source_url_for_sentence(sentence, lines, blocks)
        if item_url and (not verify_sources or _resolves(item_url)):
            covered_by_item += 1
            continue
        n_uncovered += 1
        ledger.append({
            "id": f"u{n_uncovered}",
            "claim": sentence,
            "episode_span": sentence,
            "source_url": "",
            "supporting_quote": "",
            "status": CLAIM_STATUS_UNCOVERED,
            "status_reason": f"citation shape {str(u.get('match') or '')!r} "
                             "with no covering verified claim",
        })
        flagged.append(sentence)

    text = episode_text
    removed_notes: List[str] = []
    for n in gate.reviewer_notes:
        match = str(n.get("match") or "")
        if match and match in text:
            text = text.replace(match, "", 1)
            removed_notes.append(match)
    if removed_notes:
        text = re.sub(r"[ \t]{2,}", " ", text)
        text = re.sub(r" +([.,;:])", r"\1", text)

    # Oct 30 2026: the same claim twice — once verified from the fetched copy,
    # once unreachable through a second source (Tesla Ep650's V2L fault: the
    # article verified, a reddit 403 did not). The claim is verified; the
    # duplicate entry is dropped so the post carries no false "unverified"
    # badge on a sentence that checked out.
    def _claim_key(e: dict) -> str:
        return " ".join(str(e.get("claim") or "").lower().split())
    verified_keys = {_claim_key(e) for e in ledger
                     if is_verified_status(e.get("status")) and _claim_key(e)}
    dropped = [e for e in ledger if e.get("status") in UNVERIFIED_STATUSES
               and _claim_key(e) in verified_keys]
    if dropped:
        ledger = [e for e in ledger if not any(e is d for d in dropped)]
        gone = {_sentence_for_entry(e, episode_text) for e in dropped}
        still = {_sentence_for_entry(e, episode_text) for e in ledger
                 if e.get("status") in UNVERIFIED_STATUSES}
        flagged = [s for s in flagged if s not in gone or s in still]

    seen: set = set()
    flagged = [s for s in flagged if not (s in seen or seen.add(s))]

    new_gate = GateResult(**{k: v for k, v in gate.__dict__.items()})
    new_gate.mode = "flag"
    new_gate.ledger = ledger
    new_gate.flagged_sentences = flagged
    new_gate.flagged_count = sum(
        1 for e in ledger if e.get("status") in UNVERIFIED_STATUSES)
    new_gate.verified_count = sum(
        1 for e in ledger if is_verified_status(e.get("status")))
    if dropped:
        dropped_ids = {str(e.get("id") or "") for e in dropped}
        new_gate.failed_verifications = [
            v for v in (new_gate.failed_verifications or [])
            if not (isinstance(v, dict) and str(v.get("id") or "") in dropped_ids)]
    new_gate.covered_by_item_source = covered_by_item
    new_gate.stripped_notes = list(removed_notes)
    # Reviewer notes are gone from the text; the mechanical verdict on
    # what remains no longer counts them.
    new_gate.reviewer_notes = [
        n for n in gate.reviewer_notes
        if str(n.get("match") or "") not in removed_notes]
    new_gate.passed = not (
        new_gate.failed_verifications or new_gate.uncovered_shapes
        or new_gate.shape_errors or new_gate.reviewer_notes
    )
    logger.warning(
        "source-integrity flag: %d unverified claim(s) PUBLISHED with status "
        "(%d sentence(s) flagged), %d verified, %d reviewer note(s) removed, "
        "%d uncovered shape(s) covered by their item's Source URL",
        new_gate.flagged_count, len(flagged), new_gate.verified_count,
        len(removed_notes), covered_by_item,
    )
    return FlagResult(
        text=text, claims=ledger, flagged_sentences=flagged,
        removed_notes=removed_notes, covered_by_item_source=covered_by_item,
        gate=new_gate,
    )


def _recount_ledger(payload: dict) -> None:
    """Recompute ``gate.verified_count`` / ``flagged_count`` /
    ``flagged_sentences`` from the entries' statuses (flag-mode sidecars)."""
    gate = payload.setdefault("gate", {})
    entries = [e for e in (payload.get("claims") or []) if isinstance(e, dict)]
    gate["verified_count"] = sum(
        1 for e in entries if is_verified_status(e.get("status")))
    gate["flagged_count"] = sum(
        1 for e in entries if e.get("status") in UNVERIFIED_STATUSES)
    seen: set = set()
    flagged: List[str] = []
    for e in entries:
        if e.get("status") not in UNVERIFIED_STATUSES:
            continue
        s = str(e.get("episode_span") or e.get("claim") or "").strip()
        if s and s not in seen:
            seen.add(s)
            flagged.append(s)
    gate["flagged_sentences"] = flagged
    gate["verified_later_count"] = sum(
        1 for e in entries if e.get("status") == CLAIM_STATUS_VERIFIED_LATER)


def reverify_ledger_payload(
    payload: dict,
    fetch: Optional[Callable[[str], Tuple[int, str]]] = None,
    today: Optional[str] = None,
) -> Tuple[dict, dict]:
    """Re-run the mechanical check on a committed sidecar's unverified
    entries. Returns ``(new_payload, stats)``; *payload* is not mutated.

    Only entries whose status is in :data:`REVERIFIABLE_STATUSES` are
    re-checked (an uncovered sentence has no url, a malformed entry no
    quote). An entry that now verifies becomes ``verified_later`` with
    ``verified_at`` and keeps its original failure in ``first_status``
    (set once — a second pass never overwrites it). A verified entry is
    NEVER downgraded: a source that rots after it verified is a different
    question, answered by ``scripts/verify_claims.py``. Idempotent.
    """
    import copy as _copy
    new = _copy.deepcopy(payload)
    entries = [e for e in (new.get("claims") or []) if isinstance(e, dict)]
    candidates = [e for e in entries
                  if str(e.get("status") or "") in REVERIFIABLE_STATUSES
                  and str(e.get("source_url") or "").startswith(("http://", "https://"))]
    stats = {"candidates": len(candidates), "verified_later": 0,
             "still_unverified": 0, "changed": False}
    if not candidates:
        return new, stats
    stamp = today or _dt_today()
    results = verify_claim_sources(candidates, fetch=fetch)
    by_id = {str(r.get("id", "")): r for r in results}
    for e in candidates:
        r = by_id.get(str(e.get("id", "")))
        if r and r.get("passed"):
            e.setdefault("first_status", e.get("status"))
            e["status"] = CLAIM_STATUS_VERIFIED_LATER
            e["verified_at"] = stamp
            e.pop("status_reason", None)
            stats["verified_later"] += 1
            stats["changed"] = True
        else:
            stats["still_unverified"] += 1
            if r and r.get("reason"):
                # Keep the newest failure reason, never the status: an
                # unreachable claim that now 404s is still unverified,
                # and the first verdict is what the pass is scored on.
                e["last_reverify_reason"] = str(r["reason"])
                e["last_reverified_at"] = stamp
                stats["changed"] = True
    if stats["changed"]:
        _recount_ledger(new)
        new.setdefault("gate", {})["reverified_at"] = stamp
    return new, stats


def _dt_today() -> str:
    import datetime as _dt
    return _dt.date.today().isoformat()


# ---------------------------------------------------------------------------
# Sidecar persistence (the committed, public half of the ledger)
# ---------------------------------------------------------------------------

def claims_sidecar_path(digest_md_path: Path) -> Path:
    """``Show_Ep123_20260822.md`` → ``Show_Ep123_20260822_claims.json``."""
    return digest_md_path.with_name(digest_md_path.stem + "_claims.json")


def save_ledger(digest_md_path: Path, gate: GateResult) -> Path:
    """Persist the verified ledger + gate outcome next to the digest.

    Committed by the same ``git add -A digests/`` the episode output rides,
    so show notes and the book compiler can render real citations from it.
    """
    path = claims_sidecar_path(Path(digest_md_path))
    # Flag mode (Oct 1 2026) commits the FULL ledger — verified and
    # unverified entries, each with ``status`` — so the web ledger can
    # render the status per claim. Every other mode commits only the
    # verified entries, exactly as before; ``gate.policy_version`` says
    # which schema a reader is looking at, and ``status`` is additive.
    payload = {
        "version": 1,
        "gate": gate.to_report(),
        "claims": (gate.ledger if gate.ledger is not None
                   else gate.verified_claims),
    }
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return path


def load_ledger(digest_md_path: Path, verified_only: bool = True) -> List[dict]:
    """Claims for a digest, or ``[]`` when no sidecar exists.

    ``verified_only`` (the default) drops entries whose ``status`` is
    unverified — a flag-mode sidecar carries them so the web ledger can
    show the status, but a book endnote or a citation renderer must never
    print an unverified claim as a source. A legacy entry with no status
    is verified (those sidecars committed verified entries only).
    """
    path = claims_sidecar_path(Path(digest_md_path))
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Unreadable claims sidecar %s: %s", path, exc)
        return []
    claims = payload.get("claims")
    if not isinstance(claims, list):
        return []
    if not verified_only:
        return claims
    return [c for c in claims
            if not isinstance(c, dict) or is_verified_status(c.get("status"))]


# ---------------------------------------------------------------------------
# Item coverage floor (Sep 23 2026, the launch-cohort review)
# ---------------------------------------------------------------------------
# Across the 14 new-show Episode 1s every run written on grok-4.3 recorded
# 0-1 claims and every grok-4.7 run 8-13: the appendix's "an empty array is
# valid and normal" was the opening 4.3 took every time, so on a fallback
# episode the enforce gate had nothing to check and "claims=0, passed" was
# the record. The floor below is data-side: it measures how many digest
# items that carry a ``Source:`` line have at least one VERIFIED ledger
# entry anchored in them, and when fewer than half do it spends the one
# existing repair pass on the uncovered items' first sentences. It can only
# ADD verified entries — a repaired ledger that fails the full gate is
# discarded and the original result stands — so nothing here can block or
# strip an episode.

ITEM_COVERAGE_MIN_PCT = 50.0


_COVERAGE_ITEM_START_RE = re.compile(r"^\s*(?:\d+[.)]\s+|\*\*)")
_COVERAGE_ITEM_TITLE_RE = re.compile(
    r"^\s*(?:\d+[.)]\s*)?\*\*(?P<title>.+?)\*\*\s*(?:[—–:-]\s*)?")


def _coverage_items(body: str) -> List[str]:
    """Item blocks of one section, for the coverage floor.

    Oct 18 2026: ``digest_lint.items`` splits on blank lines only and wants a
    bold head, so a run of numbered one-line items with no blank lines
    between them (SpaceX Ep134's Top News) was one block or none, and the
    floor counted 0 sourced items against 13 Source lines. A numbered or
    bold line opens an item here; anything else continues the one before.
    """
    out: List[str] = []
    for line in (body or "").splitlines():
        if not line.strip():
            continue
        if _COVERAGE_ITEM_START_RE.match(line) or not out:
            out.append(line.strip())
        else:
            out[-1] = out[-1] + "\n" + line.strip()
    return out


def _coverage_item_prose(block: str) -> str:
    """The item's prose without its number, bold title, URLs or Source tail.
    A one-line item (``1. **Title** — body. Source: …``, Tesla Ep638) keeps
    the text after its title; the old reader took lines[1:] only and saw
    nothing."""
    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
    if not lines:
        return ""
    head = lines[0]
    m = _COVERAGE_ITEM_TITLE_RE.match(head)
    if m:
        head = head[m.end():]
    else:
        head = re.sub(r"^\s*\d+[.)]\s*", "", head)
    if m and len(lines) > 1 and len(head.strip()) < 60:
        # ``**Title:** Outlet`` then the body on the next line (Longevity,
        # the desks): the head's remainder is the outlet name, not prose.
        head = ""
    parts = [head] + lines[1:]
    prose = " ".join(p for p in parts if not p.startswith("Source:"))
    prose = re.sub(r"\s*Source(?:/Post)?\s*:.*$", "", prose)
    prose = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", prose)
    prose = re.sub(r"https?://\S+", " ", prose)
    return " ".join(prose.replace("**", "").split())


# Dec 8 2026: a ``### N) Title`` heading IS the story (Omni View). Its body
# is several bold-labelled paragraphs (What happened / Context / CONTESTED)
# with the source only in a closing "Read more (sources)" link list, so the
# per-paragraph split found no Source in the prose blocks and skipped the
# link list as "not a story": the main stories of every Omni View episode
# were invisible to the coverage counter AND to the floor, and the metric
# measured the Also Today run alone (Ep252-259: 5-6 items, 100%).
_HEADING_ITEM_RE = re.compile(r"^\d+[.)]\s+\S")


def _digest_items_with_titles(text: str) -> List[Tuple[str, str, str]]:
    """``(first_sentence, block, heading_title)`` for every digest item
    carrying a Source, in document order. ``heading_title`` is the story
    title of a ``### N) Title`` section (the whole section is one item) and
    '' for an item that carries its own title line."""
    from engine.digest_lint import sections as _sections
    out: List[Tuple[str, str, str]] = []
    for full_title, body in _sections(text, full_titles=True):
        if _HEADING_ITEM_RE.match(full_title or ""):
            if "Source:" not in body and "http" not in body:
                continue
            blocks = [body]
            heading = re.sub(r"^\d+[.)]\s*", "", full_title).strip()
        else:
            if full_title.split(":")[0].strip() in (
                    "What This Show Covers", "Evidence Ledger", "The Tape"):
                continue
            blocks = _coverage_items(body)
            heading = ""
        for block in blocks:
            if "Source:" not in block and "http" not in block:
                continue
            head = block.lstrip().split("\n", 1)[0].lower()
            if head.startswith(("- ", "* ")) or "read more" in head:
                continue  # a "Read more" link list, not a story
            prose = _coverage_item_prose(block)
            first = re.split(r"(?<=[.!?])\s+", prose, maxsplit=1)[0].strip() if prose else ""
            if len(first) >= 40:
                out.append((first, block, heading))
    return out


def _digest_items_with_source(text: str) -> List[Tuple[str, str]]:
    """``(first_sentence, block)`` for every digest item carrying a Source."""
    return [(first, block) for first, block, _h in _digest_items_with_titles(text)]


def item_source_coverage(text: str, verified_claims: List[dict]) -> Tuple[int, int, List[str]]:
    """``(items_with_source, items_covered, uncovered_first_sentences)``."""
    pairs = _digest_items_with_source(text)
    uncovered: List[str] = []
    covered = 0
    for first, block in pairs:
        if any(_sentence_covered(block, c) for c in verified_claims):
            covered += 1
        else:
            uncovered.append(first)
    return len(pairs), covered, uncovered


def _uncovered_items_with_source(
        text: str, verified_claims: List[dict]) -> List[Tuple[str, str, str]]:
    """``(first_sentence, item_title, item_source_url)`` for every sourced
    item no verified entry covers — the item's OWN Source URL, never a
    page the model would have to recall."""
    out: List[Tuple[str, str, str]] = []
    for first, block, heading in _digest_items_with_titles(text):
        if any(_sentence_covered(block, c) for c in verified_claims):
            continue
        lines = block.splitlines()
        m = _COVERAGE_ITEM_TITLE_RE.match(lines[0]) if lines else None
        title = heading or (m.group("title") if m else
                 re.sub(r"^\s*\d+[.)]\s*|[*#]+", "", lines[0]).strip() if lines else "")
        out.append((first, title.strip(), _block_source_url(lines, 0, len(lines))))
    return out


def _source_passage(url: str, claim_text: str,
                    fetch: Callable[[str], Tuple[int, str]],
                    local_texts: Dict[str, str]) -> str:
    """The passage of *url* that discusses *claim_text*: the copy the run
    already fetched first (no HTTP), then the page itself. '' when
    neither discusses it — the model is then never asked about it."""
    if not url:
        return ""
    excerpt = source_excerpt_for_claim(
        claim_text, local_texts.get(normalize_source_url(url)) or "")
    if excerpt:
        return excerpt
    try:
        status, body = fetch(url)
    except Exception:  # noqa: BLE001 — an unreadable page is no passage
        return ""
    if status is None or not 200 <= status < 300:
        return ""
    return source_excerpt_for_claim(claim_text, _html_to_text(body or ""))


def build_item_coverage_prompt(episode_text: str, grounded: List[dict],
                               ungrounded: List[dict]) -> str:
    """Prompt for the coverage floor (Oct 5 2026). *grounded* items carry
    the item's own Source URL and the passage of it the run fetched; the
    model only judges support and copies the quote. *ungrounded* items
    (no readable passage) keep the earlier find-a-page request."""
    sections = []
    if grounded:
        lines = [
            f"- id: {g['id']}\n  sentence: {g['sentence']}\n"
            f"  source_url: {g['url']}\n  fetched_passage: {g['passage']}"
            for g in grounded
        ]
        sections.append(
            "Each sentence below comes from a news item in an episode, and "
            "source_url is the source that item already cites. "
            "fetched_passage is text we fetched from that source. For EACH "
            "sentence: if the passage states the specific fact the sentence "
            "asserts, return an entry with claim = that fact in one plain "
            "sentence and supporting_quote = 5-25 words copied VERBATIM "
            "(exact characters) from fetched_passage that state it. The "
            "source_url is fixed; do not change it. If the passage does not "
            "state the fact, omit the sentence: it is published as before, "
            "and a quote that says something different is worse than none."
            "\n\nSentences with their sources:\n" + "\n".join(lines))
    if ungrounded:
        lines = [f"- id: {u['id']}\n  sentence: {u['sentence']}"
                 for u in ungrounded]
        sections.append(
            "These sentences have no readable source passage. For EACH, only "
            "if you know a real, publicly fetchable page that directly "
            "supports the fact, give source_url and a supporting_quote of "
            "5-25 words copied VERBATIM from it; otherwise omit it. Never "
            "invent a source.\n\nSentences:\n" + "\n".join(lines))
    return (
        "\n\n".join(sections) + "\n\n"
        "Episode text (for context):\n---\n" + episode_text[:6000] + "\n---\n\n"
        "Reply with ONLY a JSON array of objects with keys: id, claim, "
        "source_url, supporting_quote. An empty array is a valid answer."
    )


def attempt_item_coverage_repair(
    episode_text: str,
    gate: GateResult,
    claims: List[dict],
    generate: Callable[[str], str],
    fetch: Optional[Callable[[str], Tuple[int, str]]] = None,
    local_texts: Optional[Dict[str, str]] = None,
) -> Tuple[GateResult, List[dict], dict]:
    """Spend one repair pass on sourced items no verified entry covers.

    Returns ``(gate, claims, info)``; ``info`` carries the coverage numbers
    for the metrics.

    Oct 5 2026: the pass had added one claim across 24 flagship episodes.
    It asked the model to name "a real, publicly fetchable page" for each
    item from memory, and a truthful model answered ``[]`` (Tesla Ep624,
    SpaceX Ep120) — while every one of those items already cited its own
    Source, and the run already held the fetched copy of most of them.
    Now each item is GROUNDED: its own Source URL is pinned and the
    passage of that source discussing the sentence is handed over, so the
    model only judges support and copies a verbatim quote. The mechanical
    check is unchanged (anchoring, the 0.9 quote match against the same
    copy the gate reads, ``_quote_consistent_with_claim``).

    Only entries that verify on their own are added — one bad answer no
    longer discards the others — and the result is kept only when the
    gate verifies MORE claims and gets no worse (a passing gate still
    passes; no new failed verification). That rule also lets the floor
    run on a gate that is failing for an unrelated claim (flag mode
    publishes either way): it never touches the failing entries."""
    fetch = fetch or default_fetch
    local_texts = local_texts or {}
    total, covered, _ = item_source_coverage(episode_text, gate.verified_claims)
    pct = round(100.0 * covered / total, 1) if total else None
    info = {"items_with_source": total, "items_covered": covered,
            "item_coverage_pct": pct, "coverage_repair_attempted": False}
    if not total or pct is None or pct >= ITEM_COVERAGE_MIN_PCT:
        return gate, claims, info
    targets = _uncovered_items_with_source(episode_text, gate.verified_claims)
    if not targets:
        return gate, claims, info
    existing_ids = {str(c.get("id", "")) for c in claims}
    grounded: List[dict] = []
    ungrounded: List[dict] = []
    n = 0
    for sentence, title, url in targets:
        if len(grounded) + len(ungrounded) >= REPAIR_MAX_CLAIMS:
            break
        n += 1
        cid = f"cov{n}"
        while cid in existing_ids:
            n += 1
            cid = f"cov{n}"
        passage = _source_passage(url, f"{title} {sentence}", fetch, local_texts)
        item = {"id": cid, "sentence": sentence, "url": url, "passage": passage}
        (grounded if passage else ungrounded).append(item)
    info.update({"coverage_repair_attempted": True,
                 "coverage_repair_targets": len(grounded) + len(ungrounded),
                 "coverage_repair_grounded": len(grounded),
                 "coverage_repair_added": 0})
    try:
        raw = generate(build_item_coverage_prompt(episode_text, grounded, ungrounded))
        replies = parse_repair_response(raw)
    except Exception as exc:  # noqa: BLE001 — the floor can only help
        logger.warning("item coverage floor: repair call failed: %s", exc)
        return gate, claims, info
    by_id = {it["id"]: it for it in grounded + ungrounded}
    candidates: List[dict] = []
    inconsistent = 0
    for r in replies:
        item = by_id.pop(str(r.get("id", "")), None)
        if item is None:
            continue
        quote = str(r.get("supporting_quote") or "").strip()
        url = item["url"] if item["passage"] else str(r.get("source_url") or "").strip()
        if not quote or not url:
            continue
        if not _quote_consistent_with_claim(quote, item["sentence"]):
            inconsistent += 1
            continue
        candidates.append({
            "id": item["id"],
            "claim": str(r.get("claim") or "").strip() or item["sentence"],
            "episode_span": item["sentence"],
            "source_url": url,
            "supporting_quote": quote,
            "confidence": "medium",
        })
    info["coverage_repair_offered"] = len(candidates)
    kept: List[dict] = []
    if candidates:
        valid, _errs = validate_ledger_shape(candidates)
        anchored, _dropped = anchor_claims(valid, episode_text)
        if anchored:
            results = verify_claim_sources(anchored, fetch=fetch,
                                           local_texts=local_texts)
            ok = {v["id"] for v in results if v.get("passed")}
            kept = [c for c in anchored if c.get("id") in ok]
    logger.info(
        "item coverage floor: %d/%d sourced item(s) covered; asked about %d "
        "(%d with the item's own fetched passage), %d entr(ies) offered, "
        "%d rejected as unrelated, %d verified",
        covered, total, info["coverage_repair_targets"], len(grounded),
        len(candidates), inconsistent, len(kept))
    if not kept:
        return gate, claims, info
    new_claims = list(claims) + kept
    new_gate = run_source_integrity_gate(episode_text, new_claims, fetch=fetch,
                                         local_texts=local_texts)
    if (new_gate.claims_verified <= gate.claims_verified
            or (gate.passed and not new_gate.passed)
            or len(new_gate.failed_verifications) > len(gate.failed_verifications)):
        return gate, claims, info
    t2, c2, _ = item_source_coverage(episode_text, new_gate.verified_claims)
    info.update({"items_covered": c2,
                 "item_coverage_pct": round(100.0 * c2 / t2, 1) if t2 else None,
                 "coverage_repair_added": new_gate.claims_verified - gate.claims_verified})
    return new_gate, new_claims, info
