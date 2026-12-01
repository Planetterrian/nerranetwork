"""Cross-section duplicate removal for generated digests.

Every daily digest prompt carries an "ABSOLUTE RULE — ZERO STORY OVERLAP"
paragraph, and it does not hold: Tesla Ep592 (2026-09-02) shipped five
X Takeover items whose Source URLs were the same five as Top 12 items
4, 3, 6, 11 and 7; Ep594's Short Spot re-used story 11's URL. Because the
podcast stage writes the digest out almost sentence for sentence
(`engine.script_audit` measures 60-78% verbatim 8-gram overlap on the
flagships), every duplicate in the digest is a duplicate in the audio — a
story told twice ten minutes apart, which is the redundancy listeners
notice first.

This module is the data-side enforcement: parse the digest into item
blocks, and when a later block repeats an earlier one — same Source URL,
or a headline that is the same story in different words — drop the later
block and renumber. The earlier occurrence wins because the digest orders
sections by importance (Top News first). Essay sections with no URL or
bold headline (First Principles, Engineering Deep Dive) are never touched
here; that is the prompt's job, and `script_audit` measures the result.

Deterministic, no LLM call, safe on any text: a digest with no items
returns unchanged.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

from engine.utils import calculate_similarity

logger = logging.getLogger(__name__)

_HEADER_RE = re.compile(r"^\s*#{1,6}\s+(.+?)\s*$")
_URL_RE = re.compile(
    r"(?im)\bSource(?:/Post)?\s*:\s*\[?\s*(https?://[^\s\]\)]+)"
)
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_NUMBERED_RE = re.compile(r"^(\s*)(\d+)\.(\s)")
_LABEL_PREFIXES = (
    "hook", "date", "real-time", "what you need to know", "title",
    "story title", "catchy title",
)
_STOPWORDS = frozenset(
    "the a an and or of to in on for with from by at as is are was were be "
    "been its it this that these those into over after before about than "
    "new says said will has have had not but amid via per".split()
)

# A later item is the same story as an earlier one when its headline shares
# this much of its salient vocabulary, or when the two headlines read as
# near-identical sentences. Both thresholds were set against the committed
# Tesla Ep592 digest (five true duplicates re-headlined for the X Takeover
# section) and the surrounding week (no false positives).
TITLE_JACCARD_THRESHOLD = 0.5
TITLE_SIMILARITY_THRESHOLD = 0.72
# Re-headlined duplicates (Ep592's five X Takeover items carried no Source
# line and fresh headlines) share the BODY's salient vocabulary instead:
# overlap coefficient 0.51-0.72 on the true duplicates against a long tail
# at <=0.3 for unrelated items (160-digest sweep, Aug-Sep 2026).
BODY_OVERLAP_THRESHOLD = 0.5
BODY_MIN_SHARED_TOKENS = 8
# Oct 12 2026: a shared Source URL is a duplicate only when the two items
# also share some of the story. Africa & Middle East Ep020 cited one
# multi-story podcast page (The National) for three different stories —
# a Riyadh airport strike, 139 migrants dead off Djibouti, an Australian
# leaving Iraq — and the URL rule dropped two of them from the digest
# while the combined script had already told them, so they aired with no
# ledger entry. Re-tellings of one story share far more than this.
URL_MATCH_MIN_OVERLAP = 0.2
URL_MATCH_MIN_TOKENS = 6
MIN_ITEM_CHARS = 40
# Dec 1 2026 (content lake + memory review): a section that holds ONE item
# of two or more sentences is a FEATURE — the item is the section (a
# Spotlight, a Deep Dive, The Closer Look, Under the Hood, The Lever, Plain
# Sailing, Tools & Techniques). The URL rule used to remove the feature when
# it cited a page an earlier list item also cited, which left the header
# over nothing, or over the essay's first paragraph alone: Fascinating
# Frontiers Ep270 (Dec 1) shipped "A fresh set of measurements and lab
# results arrived today…" as its whole Deep Dive. Three shows had been
# patched one at a time (Tesla's Short Spot, FF and Planetterrian's Spotlight
# and Deep Dive, MIT's pick); the run annotations for Nov 17-Dec 1 show the
# same removal on M&A, DP Pod, Offshore North, OV North America and MIT's
# Tools & Techniques. A feature now claims its story by default.
FEATURE_MIN_SENTENCES = 2
_BRIEF_SECTION_RE = re.compile(
    r"\b(also|quick hits?|in brief|briefly|brief|headlines?|round-?up|"
    r"by the numbers|calendar|week ahead|sources?|tape)\b", re.IGNORECASE)
# What was SAID decides whether a feature beside the lead (or beside another
# feature) is a second telling: the share of the feature's sentences that
# restate a sentence of the earlier item. Under this share the feature is a
# different angle on the story — a mechanism, a consequence, a how-to — and
# both stay. Retellings restate most of what they say (the Nov 24 Short Spot
# and FF Spotlight cases restate 0.67-1.0 of their sentences).
CLAIM_RESTATED_SHARE = 0.5
_CLAIM_SENT_RE = re.compile(r"(?<=[.!?])\s+")
_CLAIM_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


@dataclass
class DuplicateItem:
    section: str
    title: str
    kept_section: str
    reason: str
    # Sep 30 2026: the removed block's text, so a script written from the
    # UN-deduped digest (combined generation writes PART 2 in the same
    # call) can have its second telling of the story stripped too.
    body: str = ""


@dataclass
class DedupeResult:
    text: str
    removed: List[DuplicateItem] = field(default_factory=list)
    # Dec 1 2026: features kept beside the lead/another feature because they
    # say something different (claim-level check). For logs and a metric.
    kept_angles: List[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.removed)


def _canonical_url(url: str) -> str:
    try:
        parts = urlsplit(url.strip().rstrip(".,);"))
    except ValueError:
        return url.strip().lower()
    query = "&".join(
        kv for kv in parts.query.split("&")
        if kv and not kv.lower().startswith(("utm_", "ref=", "src="))
    )
    path = parts.path.rstrip("/")
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return urlunsplit((parts.scheme.lower(), host, path, query, ""))


def _salient_tokens(title: str) -> frozenset:
    words = re.findall(r"[a-z0-9][a-z0-9'’-]*", title.lower())
    return frozenset(w for w in words if len(w) >= 3 and w not in _STOPWORDS)


def _item_title(block: str) -> Optional[str]:
    """The bold headline of an item block, or None when the block is not an item."""
    for m in _BOLD_RE.finditer(block):
        raw = m.group(1).strip()
        low = raw.lower().rstrip(":").strip()
        if any(low.startswith(p) for p in _LABEL_PREFIXES):
            continue
        # A bold label that ends the bold span with a colon and carries no
        # headline ("**Current status:**") is not an item title.
        if raw.endswith(":") and len(raw.split()) <= 4:
            continue
        # Drop a trailing ": Source Name" / " - Source" attribution tail
        # so "Title: Teslarati" and "Title" compare equal.
        head = re.split(r"\s*[:\-—]\s*(?=[A-Z@][\w .@'-]{1,40}$)", raw, maxsplit=1)[0]
        return head.strip() or raw
    return None


def _body_tokens(block: str) -> frozenset:
    body = "\n".join(
        line for line in block.split("\n")
        if not re.match(r"\s*Source(?:/Post)?\s*:", line, re.IGNORECASE)
    )
    return _salient_tokens(_BOLD_RE.sub(" ", body))


_INLINE_SOURCE_RE = re.compile(r"\bSources?(?:/Post)?\s*:\s*", re.IGNORECASE)
_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)|<?https?://\S+>?")


def _story_tokens(block: str) -> frozenset:
    """The item's own words with its links removed — for the shared-URL
    test only. Oct 21 2026: a Source written at the end of a sentence ("…
    leave Meta. Source: https://…") is not a line of its own, so the URL's
    words (https, www, com, the host, the path) counted as story words and
    two items citing one page always read as one story. MAG 7 Ep029 lost
    its Joel Kaplan item that way, and the combined script still told it."""
    body = "\n".join(
        line for line in block.split("\n")
        if not re.match(r"\s*Source(?:/Post)?\s*:", line, re.IGNORECASE)
    )
    body = _LINK_RE.sub(lambda m: m.group(1) or " ", body)
    body = _INLINE_SOURCE_RE.sub(" ", body)
    return _salient_tokens(_BOLD_RE.sub(" ", body))


def _same_story(title_a: str, title_b: str) -> Optional[str]:
    ta, tb = _salient_tokens(title_a), _salient_tokens(title_b)
    if ta and tb and len(ta & tb) >= 3:
        jaccard = len(ta & tb) / len(ta | tb)
        if jaccard >= TITLE_JACCARD_THRESHOLD:
            return f"headline shares {jaccard:.0%} of its salient words"
    sim = calculate_similarity(title_a, title_b)
    if sim >= TITLE_SIMILARITY_THRESHOLD:
        return f"headline {sim:.0%} similar"
    return None


def _url_match_is_same_story(prior: tuple, title: Optional[str],
                             tokens: frozenset) -> bool:
    """A shared URL counts only when the items also share the story."""
    _section, prior_title, prior_tokens = prior[:3]
    short = min(len(prior_tokens), len(tokens)) < URL_MATCH_MIN_TOKENS
    if title and prior_title:
        if (_same_story(prior_title, title)
                or len(_salient_tokens(prior_title) & _salient_tokens(title)) >= 2):
            return True  # a new angle on the same story still names its subject
        if short:
            # Oct 21 2026: two titled items whose headlines share no subject
            # are two stories, however short one of them is. A one-sentence
            # Also Today item is always "too little text", so the legacy rule
            # below dropped MAG 7 Ep029's Joel Kaplan item for sharing a
            # source page with the Tesla-SpaceX merger item — and the
            # combined script still told it, with no Source behind it.
            return False
    if short:
        return True  # too little text to tell stories apart — legacy rule
    shared = len(prior_tokens & tokens)
    return shared / min(len(prior_tokens), len(tokens)) >= URL_MATCH_MIN_OVERLAP


def _same_body(tokens_a: frozenset, tokens_b: frozenset) -> Optional[str]:
    shared = len(tokens_a & tokens_b)
    if shared < BODY_MIN_SHARED_TOKENS or not tokens_a or not tokens_b:
        return None
    overlap = shared / min(len(tokens_a), len(tokens_b))
    if overlap >= BODY_OVERLAP_THRESHOLD:
        return f"body shares {overlap:.0%} of its salient words"
    return None


def _claim_sentences(block: str) -> List[Tuple[frozenset, frozenset]]:
    """(salient tokens, numbers) for each claim-bearing sentence of a block.

    Links, Source tails and the bold headline are removed first; a sentence
    under five salient words is furniture ("What would reveal its
    history?") and is not a claim."""
    text = "\n".join(
        line for line in block.split("\n")
        if not re.match(r"\s*(?:#{1,6}\s|Source(?:/Post)?\s*:)", line, re.IGNORECASE)
    )
    text = _LINK_RE.sub(lambda m: m.group(1) or " ", text)
    text = _INLINE_SOURCE_RE.sub(" ", _BOLD_RE.sub(" ", text))
    out = []
    for sent in _CLAIM_SENT_RE.split(" ".join(text.split())):
        toks = _salient_tokens(sent)
        if len(toks) >= 5:
            nums = frozenset(n.replace(",", "") for n in _CLAIM_NUM_RE.findall(sent))
            out.append((toks, nums))
    return out


def restated_share(later: str, earlier: str) -> float:
    """Share of *later*'s claim sentences that restate a sentence of *earlier*.

    A sentence restates another when half its salient words are in it, or
    when the two carry the same figure and three salient words. Sentence
    level on purpose: two items citing one page can say different things,
    and a dedupe that compares URLs (or whole-item bags of words) cannot
    tell a second telling from a second angle."""
    mine = _claim_sentences(later)
    if not mine:
        return 0.0
    theirs = _claim_sentences(earlier)
    if not theirs:
        return 0.0
    hits = 0
    for toks, nums in mine:
        for t2, n2 in theirs:
            shared = len(toks & t2)
            if shared / len(toks) >= 0.5 or (nums & n2 and shared >= 3):
                hits += 1
                break
    return hits / len(mine)


def _feature_sections(blocks: List[str]) -> Tuple[dict, set]:
    """(block idx -> section id, feature section ids).

    A section id is the index of its header block. A feature is a section
    with exactly one item block (a bold headline or a Source URL) and at
    least ``FEATURE_MIN_SENTENCES`` sentences across all its blocks, whose
    name is not a brief/list section (Also Today, Quick Hits…)."""
    sec_of: dict = {}
    names: dict = {}
    items: dict = {}
    sents: dict = {}
    numbered: set = set()
    current: Optional[int] = None
    for idx, block in enumerate(blocks):
        stripped = block.strip()
        if not stripped:
            continue
        first, body = _lead_line(stripped)
        hm = _HEADER_RE.match(first)
        if hm and first.lstrip().startswith("##"):
            current = idx
            names[idx] = hm.group(1).strip()
            items[idx] = 0
            sents[idx] = 0
            if not body.strip():
                continue
        if current is None:
            continue
        sec_of[idx] = current
        if len(stripped) >= MIN_ITEM_CHARS and (
                _item_title(stripped) is not None or _URL_RE.search(stripped)):
            items[current] += 1
            if any(_NUMBERED_RE.match(line) for line in stripped.split("\n")):
                numbered.add(current)  # a numbered list is never a feature
        sents[current] += len(_claim_sentences(stripped))
    features = {
        sid for sid in names
        if items.get(sid) == 1 and sents.get(sid, 0) >= FEATURE_MIN_SENTENCES
        and sid not in numbered
        and not _BRIEF_SECTION_RE.search(_section_key(names[sid]))
    }
    return sec_of, features


def _section_text(blocks: List[str], sec_of: dict, sid: Optional[int]) -> str:
    return "\n\n".join(blocks[i] for i, s in sec_of.items() if s == sid)


def _split_blocks(text: str) -> List[str]:
    """Paragraph blocks, additionally split at every numbered-item start.

    Tesla's X Takeover items (and any section the model writes without
    blank lines between items) arrive as ONE paragraph of five ``1. **…**``
    lines; splitting only on blank lines would compare one headline and
    miss the other four.
    """
    out: List[str] = []
    for para in re.split(r"\n[ \t]*\n", text):
        lines = para.split("\n")
        current: List[str] = []
        for line in lines:
            starts_item = _NUMBERED_RE.match(line) and _BOLD_RE.search(line)
            # Section headers also start a block: the templates put the
            # "### Top News" line directly under the hook with no blank
            # line, so it would otherwise hide inside the preamble block.
            if current and (starts_item or _HEADER_RE.match(line)):
                out.append("\n".join(current))
                current = []
            current.append(line)
        if current:
            out.append("\n".join(current))
    return out


_SEPARATOR_RE = re.compile(r"^\s*(?:━+|-{3,}|\*{3,}|_{3,})\s*$")


def _lead_line(block: str) -> Tuple[str, str]:
    """(first meaningful line, the rest) — skipping the ━━━ separator rows
    the digest templates put directly above each section header."""
    lines = block.strip().split("\n")
    while lines and _SEPARATOR_RE.match(lines[0]):
        lines.pop(0)
    if not lines:
        return "", ""
    return lines[0], "\n".join(lines[1:])


def _renumber(blocks: List[str]) -> List[str]:
    """Re-sequence '1. ' item numbers within each header-delimited section."""
    out: List[str] = []
    counter = 0
    for block in blocks:
        first, _ = _lead_line(block)
        if _HEADER_RE.match(first) or _SEPARATOR_RE.match(first or "━"):
            counter = 0
            out.append(block)
            continue
        m = _NUMBERED_RE.match(block)
        if m:
            counter += 1
            block = _NUMBERED_RE.sub(
                lambda mm: f"{mm.group(1)}{counter}.{mm.group(3)}", block, count=1
            )
        out.append(block)
    return out


def _section_key(name: str) -> str:
    """``"The Counterpoint: why it matters"`` -> ``"the counterpoint"`` — the
    header's label before any colon tail, case-folded, for exemption lookups."""
    return re.split(r"\s*[:—-]\s", (name or "").strip(), maxsplit=1)[0].strip().lower()


def _header_only(block: str) -> str:
    """The block's separator + header lines with its item body removed.

    A ``### Header`` followed directly by its one item is ONE block in
    :func:`_split_blocks`; dropping that block used to delete the header
    with the item (MAG 7 Ep2, 2026-09-24: The Counterpoint and On the
    Calendar vanished from the digest, headers included, so no validator
    could see a section was missing). The header stays; the item goes.
    """
    lines = block.split("\n")
    for i, line in enumerate(lines):
        if _HEADER_RE.match(line):
            return "\n".join(lines[: i + 1])
    return block


def dedupe_cross_section_items(
    digest_text: str, *, show_name: str = "digest",
    exempt_sections: Iterable[str] = (),
    claiming_sections: Iterable[str] = (),
) -> DedupeResult:
    """Drop later items that repeat an earlier item's URL or headline.

    Returns the cleaned text plus a record of what was removed (the caller
    logs it and records the count as a metric). Item numbering is
    re-sequenced within each section after removal.

    ``exempt_sections`` names sections whose contract is to cite an earlier
    story — a Counterpoint that rebuts the lead, a calendar that dates a
    covered story's next step. Items under those headers are neither
    compared nor recorded (a later section repeating THEM is still judged
    against the sections before). A section header is never removed: when
    a header's own first item is the duplicate, the header line stays.

    ``claiming_sections`` (Nov 24 2026) names sections whose item is the
    section: Tesla's Short Spot is one item, and when it re-used a Top 12
    story the rule above removed it and the Counterpoint segment shipped
    empty (19 of the 30 digests Ep646-675). There the LATER telling wins and
    the earlier item is removed, so the story is still told once, in the
    segment built for it. The digest's lead item is never given up: a claim
    on the lead is dropped as before.
    """
    if not digest_text or "\n" not in digest_text:
        return DedupeResult(digest_text or "")

    exempt = {_section_key(n) for n in (exempt_sections or []) if n}
    claiming = {_section_key(n) for n in (claiming_sections or []) if n}
    lead_idx: Optional[int] = None
    header_blocks: set = set()
    block_meta: dict = {}     # idx -> (section, title)
    blocks = _split_blocks(digest_text)
    sec_of, features = _feature_sections(blocks)
    kept_angles: List[str] = []
    section = ""
    in_sections = False  # items live under a ##/### header, never in the preamble
    seen_urls: dict = {}      # canonical url -> (section, title)
    seen_titles: list = []    # (section, title)
    seen_bodies: list = []    # (section, title, body tokens)
    drop: set = set()
    keep_header: dict = {}    # idx -> header-only replacement text
    removed: List[DuplicateItem] = []

    for idx, block in enumerate(blocks):
        stripped = block.strip()
        if not stripped:
            continue
        first_line, body = _lead_line(stripped)
        hm = _HEADER_RE.match(first_line)
        if hm:
            section = hm.group(1).strip()
            in_sections = in_sections or first_line.lstrip().startswith("##")
            # A header block can also carry the section's first item.
            if not body.strip():
                continue
        if not in_sections or len(stripped) < MIN_ITEM_CHARS:
            # The preamble (title, date, price, the bold HOOK sentence) is
            # not an item — the hook is SUPPOSED to be the lead story.
            continue
        if exempt and _section_key(section) in exempt:
            continue
        title = _item_title(stripped)
        urls = [_canonical_url(u) for u in _URL_RE.findall(stripped)]
        if title is None and not urls:
            continue  # prose paragraph (essay section) — never touched here

        reason = None
        kept_section = ""
        prior_idx: Optional[int] = None
        body_tokens = _body_tokens(stripped)
        story_tokens = _story_tokens(stripped)
        for url in urls:
            if url in seen_urls and _url_match_is_same_story(
                    seen_urls[url], title, story_tokens):
                kept_section = seen_urls[url][0]
                prior_idx = seen_urls[url][3]
                reason = "same source URL"
                break
        if reason is None and title:
            for prior_section, prior_title, p_idx in seen_titles:
                why = _same_story(prior_title, title)
                if why:
                    kept_section, reason, prior_idx = prior_section, why, p_idx
                    break
        if reason is None:
            for prior_section, prior_title, prior_tokens, p_idx in seen_bodies:
                why = _same_body(prior_tokens, body_tokens)
                if why:
                    kept_section, reason, prior_idx = prior_section, why, p_idx
                    break

        is_feature = sec_of.get(idx) in features
        claims_here = is_feature or (claiming and _section_key(section) in claiming)

        def _claims(p_idx: int) -> bool:
            return (sec_of.get(p_idx) in features
                    or _section_key(block_meta[p_idx][0]) in claiming)

        if (reason and claims_here and prior_idx is not None
                and (prior_idx == lead_idx or _claims(prior_idx))):
            # Dec 1 2026: a feature beside the lead, or beside another
            # feature, is judged on what it SAYS. A different angle (the
            # mechanism behind the lead, a how-to on the screener the
            # Spotlight used) stays; a second telling goes, as before.
            share = restated_share(
                _section_text(blocks, sec_of, sec_of.get(idx)) or stripped,
                blocks[prior_idx])
            if share < CLAIM_RESTATED_SHARE:
                kept_angles.append(
                    f"{section} beside {block_meta[prior_idx][0]} "
                    f"({share:.0%} restated)")
                reason = None

        if (reason and claims_here
                and prior_idx is not None and prior_idx != lead_idx
                and prior_idx not in drop and prior_idx not in keep_header
                and not _claims(prior_idx)):
            # The claiming section keeps its item; the earlier telling goes.
            if prior_idx in header_blocks:
                keep_header[prior_idx] = _header_only(blocks[prior_idx])
            else:
                drop.add(prior_idx)
            p_section, p_title = block_meta[prior_idx]
            removed.append(DuplicateItem(
                section=p_section, title=(p_title or title or "")[:120],
                kept_section=section, reason=reason + " (claimed)",
                body=blocks[prior_idx].strip(),
            ))
            reason = None

        if reason:
            if hm:
                keep_header[idx] = _header_only(block)
            else:
                drop.add(idx)
            removed.append(DuplicateItem(
                section=section, title=(title or urls[0])[:120],
                kept_section=kept_section, reason=reason, body=stripped,
            ))
            continue

        if lead_idx is None:
            lead_idx = idx
        if hm:
            header_blocks.add(idx)
        block_meta[idx] = (section, title or "")
        for url in urls:
            seen_urls.setdefault(url, (section, title or "", story_tokens, idx))
        if title:
            seen_titles.append((section, title, idx))
        seen_bodies.append((section, title or "", body_tokens, idx))

    for note in kept_angles:
        logger.info("[%s] kept a feature that tells a different angle: %s",
                    show_name, note)
    if not drop and not keep_header:
        return DedupeResult(digest_text, kept_angles=kept_angles)

    kept = [keep_header.get(i, b) for i, b in enumerate(blocks) if i not in drop]
    for item in removed:
        logger.warning(
            "[%s] dropped duplicate digest item from '%s' (%s; first told in "
            "'%s'): %r", show_name, item.section, item.reason,
            item.kept_section, item.title[:80],
        )
    return DedupeResult("\n\n".join(_renumber(kept)), removed,
                        kept_angles=kept_angles)


def digest_overlap_summary(result: DedupeResult) -> Tuple[int, str]:
    """(count, one-line summary) for logs and GitHub annotations."""
    if not result.removed:
        return 0, ""
    parts = [f"{d.section or '?'} ← {d.kept_section or '?'}: {d.title[:50]}"
             for d in result.removed]
    return len(result.removed), "; ".join(parts)


# ---------------------------------------------------------------------------
# The script side of a dropped duplicate (Sep 30 2026, network review)
# ---------------------------------------------------------------------------

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_WORD_RE = re.compile(r"[A-Za-zА-Яа-я0-9][A-Za-zА-Яа-я0-9'-]+")
_TELLING_STOP = frozenset("""
the a an and or of to in on for with at by from as is are was were be been
this that these those it its into over under about after before than then
their there they them we our you your he she his her has have had not no
but so if while when where which who what how why also more most very
""".split())


def _telling_tokens(text: str) -> frozenset:
    return frozenset(
        w.lower() for w in _WORD_RE.findall(text or "")
        if len(w) > 2 and w.lower() not in _TELLING_STOP
    )


def strip_second_tellings(
    script: str, removed_bodies: Iterable[str], *, min_share: float = 0.5,
) -> Tuple[str, int]:
    """Remove the SECOND telling of a dropped duplicate item from a script.

    Combined generation writes the script in the same call as the digest,
    so when ``dedupe_cross_section_items`` drops a later item that
    re-tells an earlier one, the script has already told the story
    twice (SpaceX Ep112, 09-26: three waves of GB300 GPUs at L33, L67 and
    L87; ``script_repeated_facts`` 7-12 on Ep112-116 against 1-5 before,
    with ``digest_cross_section_dupes_removed`` a median 3 a day on the
    show). A blind strip of the removed item's sentences would also take
    the FIRST telling — the Sep 18 review deferred it for exactly that —
    so this keeps the earliest script sentence that carries each removed
    sentence and removes only the later ones. Sentences under eight words
    are never judged (a short sentence shares words with everything).

    Returns ``(script, removed_count)``; ``(script, 0)`` when nothing
    matched or there is nothing to match against.
    """
    targets = []
    for body in removed_bodies or []:
        for sent in _SENT_SPLIT_RE.split(" ".join((body or "").split())):
            toks = _telling_tokens(sent)
            if len(toks) >= 4:
                targets.append(toks)
    if not targets or not script:
        return script, 0
    told = [False] * len(targets)
    out_lines: List[str] = []
    removed = 0
    for line in script.splitlines():
        if not line.strip():
            out_lines.append(line)
            continue
        m = re.match(r"^(\s*[A-ZА-Я][A-Za-zА-Яа-я .'-]{0,30}:\s*)", line)
        prefix = m.group(1) if m else ""
        body = line[len(prefix):]
        kept = []
        for sent in _SENT_SPLIT_RE.split(body):
            toks = _telling_tokens(sent)
            if len(sent.split()) < 8 or not toks:
                kept.append(sent)
                continue
            hits = [i for i, t in enumerate(targets)
                    if len(toks & t) >= max(3, int(min_share * len(t)))]
            if hits and all(told[i] for i in hits):
                removed += 1
                continue
            for i in hits:
                told[i] = True
            kept.append(sent)
        new_body = " ".join(k for k in kept if k.strip()).strip()
        if new_body:
            out_lines.append(prefix + new_body)
        elif not prefix:
            out_lines.append("")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines)), removed
