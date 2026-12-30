"""Deterministic density audit of a finished podcast script.

Sep 5 2026 network delivery review. Four transcript audits (SpaceX,
Tesla, Models & Agents, and a four-show sample) agreed on the shape of
the "narrative-driven, redundant" complaint, and none of it was visible
to the existing tooling because `review_snapshot`'s repeated-phrase
detector only sees STRINGS that recur across episodes:

* the script stage was writing the digest out almost verbatim — 62-78%
  of a script's 8-grams appeared word for word in the digest on the
  worst days — so every duplicate in the digest became a duplicate in
  the audio;
* the same number was spoken 3-6 times in one episode (Memphis outage
  ×6 in SpaceX Ep090, HARNESSEVO ×4 in M&A Ep163, 1M miles ×3 in Tesla
  Ep594);
* 7-15% of sentences carried no fact at all — "Observers are watching",
  "Builders should", "The move underscores", "No specific figures were
  provided", analogy bridges between unrelated stories.

This module measures those per episode. It is a READ-ONLY instrument:
nothing here edits the script. `run_show` records the numbers as
metrics and prints a `::warning::` above thresholds; `review_snapshot`
tabulates them for the last N committed episodes so the next review
scores the prompt changes against a number instead of an impression.

Loops that operate on text fail loudly; loops that operate on numbers
fail silently — so the thresholds below are documented against the
baseline they were read from, and a review must re-read them, never
trust them.

Sep 6 2026 readout (first day with the prompts + rewrite gate live)
added two measures the whole-script number could not see:

* **Section copy.** The news body was being rewritten while the DEEP
  DIVE was read aloud: SpaceX Ep092's Engineering Deep Dive matched
  10 of 13 digest sentences, Tesla Ep597's First Principles 13/15,
  Planetterrian Ep175's Science Deep Dive 6/6 — and the whole-script
  8-gram share sat at 24 / 59 / 33 %, so a light word-swap paraphrase
  of one long section never tripped the gate. Across the last twelve
  episodes of nine shows the deep-dive section was 78-100 % verbatim
  on most days. `copied_sections` scores each digest header block on
  its own (8-gram share AND sentence-level near-match share).
* **Orphaned hook.** Planetterrian Ep175 opened on "Archaeologists
  uncovered 80,000-year-old projectile points in Uzbekistan" and the
  body never mentioned the story — the cold open sold something the
  episode did not deliver. `hook_coverage` measures the share of the
  opener's salient words that appear in the body (0.09 there; every
  other recent episode 0.33-1.0).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple

from engine.utils import calculate_similarity

# ---------------------------------------------------------------------------
# Sentence handling
# ---------------------------------------------------------------------------

_SPEAKER_PREFIX_RE = re.compile(r"^\s*[A-Z][A-Za-z]{1,20}:\s*", re.MULTILINE)
_SPEECH_TAG_RE = re.compile(r"\[(?:breath|pause|long-pause)\]|</?(?:emphasis|fast|slow|whisper|soft)>")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'“‘(\[])")
_NGRAM = 8


def split_sentences(text: str) -> List[str]:
    """Spoken sentences of a script, speaker labels and speech tags removed."""
    if not text:
        return []
    cleaned = _SPEECH_TAG_RE.sub(" ", _SPEAKER_PREFIX_RE.sub("", text))
    out: List[str] = []
    for para in cleaned.split("\n"):
        para = " ".join(para.split())
        if not para:
            continue
        for sent in _SENTENCE_SPLIT_RE.split(para):
            sent = sent.strip()
            if len(sent.split()) >= 3:
                out.append(sent)
    return out


def _words(text: str) -> List[str]:
    return re.findall(r"[a-z0-9][a-z0-9'’-]*", text.lower())


def _ngrams(words: List[str], n: int = _NGRAM) -> Set[Tuple[str, ...]]:
    return {tuple(words[i:i + n]) for i in range(max(0, len(words) - n + 1))}


# ---------------------------------------------------------------------------
# Repeated facts: numeric phrases (scripts spell numbers as words)
# ---------------------------------------------------------------------------

_NUMBER_WORDS = (
    "zero one two three four five six seven eight nine ten eleven twelve "
    "thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty "
    "thirty forty fifty sixty seventy eighty ninety hundred thousand million "
    "billion trillion half quarter point percent per cent dollars dollar cents "
    "kilometres kilometers miles kilowatt megawatt gigawatt tonnes tons hours "
    "minutes seconds days weeks months years"
).split()
_NUMBER_WORD_RE = re.compile(
    r"(?:\b(?:" + "|".join(_NUMBER_WORDS) + r")\b[\s,-]*){2,}|\b\d[\d,.]*(?:\s*(?:%|percent|million|billion))?",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"^(?:twenty twenty(?: |-)?(?:one|two|three|four|five|six|seven|eight|nine)?|two thousand[a-z ]*|(?:19|20)\d\d)$")


def numeric_phrases(sentence: str) -> List[str]:
    """Normalized numeric phrases ('two point four seconds', '1.48 million')."""
    out = []
    for m in _NUMBER_WORD_RE.finditer(sentence):
        phrase = " ".join(m.group(0).lower().replace("-", " ").replace(",", " ").split())
        # Single generic number words ("one thing", "two of them") are not facts.
        toks = phrase.split()
        if len(toks) < 2 and not re.search(r"\d", phrase):
            continue
        if _YEAR_RE.match(phrase):
            continue
        if all(t in ("one", "two", "three", "point", "half", "per", "cent") for t in toks):
            continue
        out.append(phrase)
    return out


# ---------------------------------------------------------------------------
# Filler shapes — sentences that announce, frame, or apologise for the
# absence of a fact instead of stating one. Shapes, not strings: each
# pattern is a skeleton the audits found under different words.
# ---------------------------------------------------------------------------

FILLER_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("advisory", r"^(?:builders|teams|developers|listeners|investors|readers|owners) (?:should|can|may want to|would do well to|will want to)\b"),
    ("spectator", r"^(?:observers|analysts|builders|teams|developers|researchers|investors|listeners|watchers|markets)\b[^.]{0,40}\b(?:are|will|should|can|continue|need|remain)\b"),
    ("underscores", r"\b(?:underscores|underlines|highlights|illustrates|reflects|demonstrates|signals|marks|reinforces)\s+(?:how|why|that|the|a|an|its|tesla|spacex)\b"),
    ("meaning", r"\bwhat (?:this|that|it) (?:all )?means\b|\bthis matters because\b|\bwhy (?:this|it) matters\b"),
    ("big-picture", r"\bthe bigger picture\b|\bstepping back\b|\btaking a step back\b|\bzoom(?:ing)? out\b"),
    ("takeaway", r"\bthe (?:practical |key |real |big )?takeaway\b|\bthe bottom line\b"),
    ("watch-for", r"\bworth (?:watching|noting|keeping an eye on)\b|\bwatch for\b|\bwhat happens next\b|\bwhat to watch\b|\bkeep an eye on\b"),
    ("nothing-to-say", r"\bno (?:specific|exact|further|additional|detailed|official|precise)\b[^.]{0,60}\b(?:were|was|are|is|has been|have been)\s+(?:provided|released|stated|included|announced|shared|disclosed|given|reported|confirmed)\b|\b(?:details|timelines?|figures?|specifics)\s+(?:were|was|remain|are|have)\s+(?:not|un)(?:released|available|disclosed|announced|confirmed|specified)\b|\bhas not (?:yet )?(?:been )?(?:announced|disclosed|confirmed|released)\b"),
    ("announcing", r"^(?:now|next|meanwhile|turning|shifting|moving|switching)\b[^.]{0,30}\b(?:to|on|over|our attention|gears)\b|\blet'?s (?:turn|shift|move) (?:now )?to\b|\bfrom [^.]{3,60}\bwe (?:turn|move|shift) to\b|\bleads naturally to\b|\bpairs well with\b|\bon a completely different note\b"),
    ("frame", r"\bthe (?:report|piece|post|analysis|article|story|thread) (?:frames|positions|highlights|argues|notes|suggests|points out)\b"),
)
_FILLER_COMPILED = [(name, re.compile(pat, re.IGNORECASE)) for name, pat in FILLER_PATTERNS]

DUPLICATE_SENTENCE_THRESHOLD = 0.8
HOOK_RESTATE_THRESHOLD = 0.7

# Section copy (Sep 6 2026). A digest header block of >= 100 words
# counts as carried over when 80 % of its 8-grams are in the script,
# OR when 70 % of its sentences have a script sentence at >= 0.7
# similarity AND at least a quarter of its 8-grams are verbatim (the
# word-swap paraphrase SpaceX Ep092 shipped: 59 % 8-grams, 10/13
# sentences). Calibrated on the Sep 6 deep dives — SpaceX 77 % / Tesla
# 87 % / PT 100 % of sentences (copied) against Omni View 50 %, M&A
# 50 %, MAB 25 %, FF 0 % (written fresh). The word floor keeps short
# list sections (Things to Try, Quick Hits, On the Horizon) out: their
# one-line items restate similarly however they are written.
SECTION_COPY_MIN_WORDS = 100
SECTION_COPY_NGRAM_SHARE = 0.8
SECTION_COPY_SENTENCE_SHARE = 0.7
SECTION_COPY_SENTENCE_MIN_NGRAM_SHARE = 0.25
SECTION_COPY_SENTENCE_SIMILARITY = 0.7
SECTION_COPY_MIN_SENTENCES = 4

# Orphaned hook (Sep 6 2026): share of the opener's salient words that
# the body speaks. Planetterrian Ep175 scored 0.09; the next-lowest of
# ~100 recent episodes was 0.25 (an EI episode with the same defect)
# and everything healthy sat at 0.33-1.0.
HOOK_ORPHAN_MAX_COVERAGE = 0.3
HOOK_MIN_SALIENT_TOKENS = 4
HOOK_MIN_BODY_WORDS = 200
_IDENTITY_LINE_RE = re.compile(
    r"^(?:this is|you're listening to|you are listening to|welcome to|welcome back to)\b|"
    r"\bepisode (?:number )?(?:one|two|three|four|five|six|seven|eight|nine|ten|\d)",
    re.IGNORECASE,
)
_HOOK_STOPWORDS = frozenset(
    "that this with from have will were been their about which would there after into over "
    "more than also they them very when where these those what your just like some could "
    "should might make made says said onto under while during before against between among "
    "within without through across around because however although whether every each other "
    "both same such only still even does done being today tonight week year years".split()
    + "zero one two three four five six seven eight nine ten eleven twelve twenty thirty forty "
      "fifty sixty seventy eighty ninety hundred thousand million billion trillion percent "
      "half quarter first second third".split()
)

# Warning thresholds: read from the Sep 2026 baseline (flagship scripts
# 21-78% digest overlap, 7-15% filler, 2-11 repeated facts/episode). The
# aim of the prompt pass shipped with this module is to sit well under
# them; a review re-reads the baseline before moving them.
WARN_DIGEST_OVERLAP_PCT = 50.0
WARN_FILLER_PCT = 12.0
WARN_DUPLICATE_SENTENCES = 3
WARN_REPEATED_FACTS = 6
# Sep 9 2026: copied scripts told 77-95 % of the digest's sentences; the
# first rewritten week told 43-65 %. Under half is a thin episode.
WARN_DIGEST_COVERAGE_PCT = 50.0


@dataclass
class ScriptAudit:
    sentences: int
    words: int
    digest_overlap_pct: Optional[float]
    duplicate_sentences: int
    repeated_facts: int
    filler_sentences: int
    filler_pct: float
    hook_restated: int
    filler_by_shape: Dict[str, int]
    repeated_fact_examples: List[str]
    copied_sections: List[str] = field(default_factory=list)
    hook_coverage: Optional[float] = None
    entity_retention: Optional[float] = None
    digest_coverage: Optional[float] = None
    #: Sep 24 2026 — commas per 100 words in the script and the digest. The
    #: launch-cohort review found the grok-4.3 fallback writing 1.3 commas per
    #: 100 words (Vancouver Ep1) against 3-8 across the cohort, and the
    #: transcript proved the voice paused anyway: the number belongs to the
    #: text, so it is read here, beside the other text instruments.
    commas_per_100w: Optional[float] = None
    digest_commas_per_100w: Optional[float] = None
    #: Oct 3 2026 — share of the hook's salient words spoken in the first
    #: ``HOOK_LEAD_SENTENCES`` body sentences (see ``hook_leads_body``).
    hook_leads_body: Optional[float] = None
    #: Nov 3 2026 — see ``attribution_tail_pct`` / ``short_sentence_pct``.
    attribution_tail_pct: Optional[float] = None
    short_sentence_pct: Optional[float] = None
    #: Nov 3 2026 (digest fact floor) — the fact-state instrument: the
    #: digest's and the script's fact-free shares, sentences opening on an
    #: attribution, sentences that only qualify evidence. All read-only;
    #: read by review_snapshot's density table and the
    #: ``digest-fact-floor-2026-11-03`` readout.
    digest_fact_free_pct: Optional[float] = None
    script_fact_free_pct: Optional[float] = None
    attribution_opener_pct: Optional[float] = None
    caveat_sentence_pct: Optional[float] = None

    @property
    def hook_orphaned(self) -> bool:
        return self.hook_coverage is not None and self.hook_coverage < HOOK_ORPHAN_MAX_COVERAGE

    def to_metrics(self) -> Dict[str, object]:
        m: Dict[str, object] = {
            "script_sentences": self.sentences,
            "script_words": self.words,
            "script_duplicate_sentences": self.duplicate_sentences,
            "script_repeated_facts": self.repeated_facts,
            "script_filler_sentences": self.filler_sentences,
            "script_filler_pct": round(self.filler_pct, 1),
            "script_hook_restated": self.hook_restated,
            "script_copied_sections": len(self.copied_sections),
        }
        if self.digest_overlap_pct is not None:
            m["script_digest_overlap_pct"] = round(self.digest_overlap_pct, 1)
        if self.hook_coverage is not None:
            m["script_hook_coverage_pct"] = round(100.0 * self.hook_coverage, 1)
            m["script_hook_orphaned"] = self.hook_orphaned
        if self.hook_leads_body is not None:
            m["script_hook_leads_body_pct"] = round(100.0 * self.hook_leads_body, 1)
        if self.entity_retention is not None:
            m["script_entity_retention_pct"] = round(100.0 * self.entity_retention, 1)
        if self.digest_coverage is not None:
            m["script_digest_coverage_pct"] = round(100.0 * self.digest_coverage, 1)
        if self.commas_per_100w is not None:
            m["script_commas_per_100w"] = round(self.commas_per_100w, 1)
        if self.digest_commas_per_100w is not None:
            m["digest_commas_per_100w"] = round(self.digest_commas_per_100w, 1)
        if self.attribution_tail_pct is not None:
            m["script_attribution_tail_pct"] = round(self.attribution_tail_pct, 1)
        if self.short_sentence_pct is not None:
            m["script_short_sentence_pct"] = round(self.short_sentence_pct, 1)
        if self.digest_fact_free_pct is not None:
            m["digest_fact_free_pct"] = round(self.digest_fact_free_pct, 1)
        if self.script_fact_free_pct is not None:
            m["script_fact_free_pct"] = round(self.script_fact_free_pct, 1)
        if self.attribution_opener_pct is not None:
            m["script_attribution_opener_pct"] = round(self.attribution_opener_pct, 1)
        if self.caveat_sentence_pct is not None:
            m["script_caveat_sentence_pct"] = round(self.caveat_sentence_pct, 1)
        return m

    def warnings(self, *, reads_digest: bool = False) -> List[str]:
        """*reads_digest*: the show's stories are finished before its script,
        and the script reads them (``reading_copy``, Dec 30 2026): the digest's
        sentences in it are the design, not a copy to warn of."""
        out = []
        if self.copied_sections and not reads_digest:
            out.append(
                "digest section(s) read aloud rather than written: "
                + "; ".join(self.copied_sections[:4])
            )
        if self.hook_orphaned:
            out.append(
                f"the cold open promises a story the body never covers "
                f"(only {100 * (self.hook_coverage or 0):.0f}% of its words reappear)"
            )
        if self.digest_coverage is not None and 100.0 * self.digest_coverage < WARN_DIGEST_COVERAGE_PCT:
            out.append(
                f"the script tells only {100 * self.digest_coverage:.0f}% of the digest's sentences "
                f"(warn < {WARN_DIGEST_COVERAGE_PCT:.0f}%) — stories or facts were dropped"
            )
        if (not reads_digest and self.digest_overlap_pct is not None
                and self.digest_overlap_pct >= WARN_DIGEST_OVERLAP_PCT):
            out.append(
                f"script copies the digest: {self.digest_overlap_pct:.0f}% of its "
                f"8-word phrases appear verbatim in the digest (warn >= {WARN_DIGEST_OVERLAP_PCT:.0f}%)"
            )
        if self.filler_pct >= WARN_FILLER_PCT:
            shapes = ", ".join(f"{k} x{v}" for k, v in sorted(self.filler_by_shape.items(), key=lambda kv: -kv[1])[:4])
            out.append(
                f"{self.filler_sentences} of {self.sentences} sentences ({self.filler_pct:.0f}%) "
                f"carry no fact — {shapes} (warn >= {WARN_FILLER_PCT:.0f}%)"
            )
        if self.duplicate_sentences >= WARN_DUPLICATE_SENTENCES:
            out.append(f"{self.duplicate_sentences} near-duplicate sentence pairs (warn >= {WARN_DUPLICATE_SENTENCES})")
        if self.repeated_facts >= WARN_REPEATED_FACTS:
            ex = "; ".join(self.repeated_fact_examples[:3])
            out.append(f"{self.repeated_facts} numeric facts spoken more than once ({ex}) (warn >= {WARN_REPEATED_FACTS})")
        if self.hook_restated:
            out.append(f"the cold-open fact is restated {self.hook_restated}x later in the episode")
        return out

    def as_dict(self) -> Dict[str, object]:
        return asdict(self)


def digest_overlap(script_text: str, digest_text: str) -> Optional[float]:
    """Share (0-100) of the script's 8-grams that appear verbatim in the digest."""
    if not script_text or not digest_text:
        return None
    grams = _ngrams(_words(_SPEAKER_PREFIX_RE.sub("", script_text)))
    if not grams:
        return None
    dgrams = _ngrams(_words(digest_text))
    return 100.0 * len(grams & dgrams) / len(grams)


def copied_sentences(script_text: str, digest_text: str, *, limit: int = 12) -> List[str]:
    """Script sentences that carry an 8-word run found verbatim in the digest.

    Feeds the rewrite gate's corrective instruction: naming the copied
    sentences is what turns "write it yourself" from a mood into a task.
    Closing plugs and the disclosure are excluded like everywhere else.
    """
    if not script_text or not digest_text:
        return []
    dgrams = _ngrams(_words(digest_text))
    if not dgrams:
        return []
    out: List[str] = []
    for sent in _closing_cut(split_sentences(script_text)):
        words = _words(sent)
        if len(words) < _NGRAM:
            continue
        if any(tuple(words[i:i + _NGRAM]) in dgrams for i in range(len(words) - _NGRAM + 1)):
            out.append(sent)
            if len(out) >= limit:
                break
    return out


def _closing_cut(sentences: List[str]) -> List[str]:
    """Drop the disclosure/CTA tail so 'nerranetwork.com' plugs never count."""
    keep = []
    for s in sentences:
        low = s.lower()
        if "ai voice synthesis" in low or "nerranetwork.com" in low:
            continue
        keep.append(s)
    return keep


# ---------------------------------------------------------------------------
# Section copy + orphaned hook (Sep 6 2026)
# ---------------------------------------------------------------------------

_HEADER_RE = re.compile(r"^\s{0,3}#{1,6}\s*(.+?)\s*#*\s*$")
_MD_DECOR_RE = re.compile(r"[*_`>\[\]]|\(https?://\S+\)")


def _digest_sections(digest_text: str) -> List[Tuple[str, str]]:
    """(title, body) per markdown header block; the preamble is skipped."""
    out: List[Tuple[str, str]] = []
    title: Optional[str] = None
    buf: List[str] = []
    for line in (digest_text or "").splitlines():
        m = _HEADER_RE.match(line)
        if m:
            if title is not None and buf:
                out.append((title, "\n".join(buf)))
            title = " ".join(_MD_DECOR_RE.sub("", m.group(1)).split())
            buf = []
        elif title is not None:
            buf.append(line)
    if title is not None and buf:
        out.append((title, "\n".join(buf)))
    return out


def _digest_sentences(body: str) -> List[str]:
    plain = _MD_DECOR_RE.sub("", body)
    plain = re.sub(r"^\s*(?:\d+[.)]|[-•])\s*", "", plain, flags=re.MULTILINE)
    plain = re.sub(r"\bSource:?\s*\S+", "", plain)
    return [s for s in split_sentences(plain) if len(s.split()) >= 6]


def copied_sections(
    script_text: str,
    digest_text: str,
    *,
    min_words: int = SECTION_COPY_MIN_WORDS,
) -> List[Dict[str, object]]:
    """Digest header blocks the script carried over almost sentence for
    sentence. Each hit: ``{"title", "words", "ngram_pct", "sentence_pct"}``.

    Two tests, either one is enough: the block's 8-gram share in the
    script (verbatim lift), or the share of its sentences that have a
    script sentence at >= 0.7 similarity (the word-swap paraphrase that
    keeps the digest's sentence structure and reads exactly like it).
    """
    if not script_text or not digest_text:
        return []
    script_sents = [s.lower() for s in _closing_cut(split_sentences(script_text))]
    sgrams = _ngrams(_words(_SPEAKER_PREFIX_RE.sub("", script_text)))
    hits: List[Dict[str, object]] = []
    for title, body in _digest_sections(digest_text):
        words = _words(body)
        if len(words) < min_words:
            continue
        grams = _ngrams(words)
        ngram_pct = 100.0 * len(grams & sgrams) / len(grams) if grams else 0.0
        dsents = _digest_sentences(body)
        matched = 0
        for ds in dsents:
            low = ds.lower()
            n = len(low)
            for ss in script_sents:
                if abs(len(ss) - n) > max(len(ss), n) * 0.5:
                    continue
                if calculate_similarity(low, ss) >= SECTION_COPY_SENTENCE_SIMILARITY:
                    matched += 1
                    break
        sentence_pct = 100.0 * matched / len(dsents) if dsents else 0.0
        copied = ngram_pct >= 100.0 * SECTION_COPY_NGRAM_SHARE or (
            len(dsents) >= SECTION_COPY_MIN_SENTENCES
            and sentence_pct >= 100.0 * SECTION_COPY_SENTENCE_SHARE
            and ngram_pct >= 100.0 * SECTION_COPY_SENTENCE_MIN_NGRAM_SHARE
        )
        if copied:
            hits.append({
                "title": title, "words": len(words),
                "ngram_pct": round(ngram_pct, 1), "sentence_pct": round(sentence_pct, 1),
            })
    return hits


def _salient(text: str) -> Set[str]:
    return {
        w for w in re.findall(r"[a-z][a-z'’-]+", (text or "").lower())
        if len(w) >= 4 and w not in _HOOK_STOPWORDS
    }


def _is_identity_line(sentence: str) -> bool:
    return bool(_IDENTITY_LINE_RE.search(sentence))


def hook_coverage(script_text: str, hook: str = "") -> Optional[float]:
    """Share (0-1) of the cold open's salient words that the body speaks.

    ``None`` when there is nothing to judge (no opener, a short script, a
    hook with fewer than four salient words). The opener is the supplied
    hook, else the first non-identity sentence of the script; the body
    is every other sentence except the opener's own restatements.

    Sep 7 2026 note: a paraphrased body that swaps the opener's names for
    descriptions ("Megapack" -> "the large battery packs", Tesla Ep598,
    0.17) scores like an orphan. That is the entity-retention defect,
    not a measurement error — widening the vocabulary to the hook's
    digest paragraph was tried and lifted PT Ep175's genuine orphan to
    0.31 on generic science words, so the measure stays hook-only and
    the rewrite gate keeps the names instead.
    """
    sentences = _closing_cut(split_sentences(script_text))
    if not sentences:
        return None
    opener = " ".join((hook or "").split())
    if not opener:
        for s in sentences:
            if not _is_identity_line(s):
                opener = s
                break
    if not opener:
        return None
    hs = _salient(opener)
    if len(hs) < HOOK_MIN_SALIENT_TOKENS:
        return None
    opener_low = opener.lower()
    body: List[str] = []
    for s in sentences:
        if _is_identity_line(s):
            continue
        if calculate_similarity(opener_low, s.lower()) >= HOOK_RESTATE_THRESHOLD:
            continue
        body.append(s)
    body_text = " ".join(body)
    if len(body_text.split()) < HOOK_MIN_BODY_WORDS:
        return None
    return len(hs & _salient(body_text)) / len(hs)


#: How many body sentences after the identity line count as "the start".
HOOK_LEAD_SENTENCES = 3


def hook_leads_body(script_text: str, hook: str = "") -> Optional[float]:
    """Share (0-1) of the cold open's salient words spoken in the first
    ``HOOK_LEAD_SENTENCES`` body sentences — does the body start on the
    story the open sold?

    Oct 3 2026: Tesla Ep623's open was Q3 deliveries and its body opened on
    Spain, India and an analyst, reaching deliveries ~90 s in; MAB Ep185
    opened on Google's orbital prototype and then read Apple's disk-access
    change. ``hook_coverage`` cannot see this — the story IS told, just not
    first — and the first minute is where the EN long-form audience leaves
    (average view duration 50-100 s). Read-only instrument, like the rest
    of this module. ``None`` when there is nothing to judge.
    """
    sentences = _closing_cut(split_sentences(script_text))
    if not sentences:
        return None
    opener = " ".join((hook or "").split())
    idx = 0
    if not opener:
        for i, s in enumerate(sentences):
            if not _is_identity_line(s):
                opener, idx = s, i + 1
                break
    if not opener:
        return None
    hs = _salient(opener)
    if len(hs) < HOOK_MIN_SALIENT_TOKENS:
        return None
    opener_low = opener.lower()
    lead: List[str] = []
    for s in sentences[idx:]:
        if _is_identity_line(s):
            continue
        if calculate_similarity(opener_low, s.lower()) >= HOOK_RESTATE_THRESHOLD:
            continue
        lead.append(s)
        if len(lead) >= HOOK_LEAD_SENTENCES:
            break
    if not lead:
        return None
    return len(hs & _salient(" ".join(lead))) / len(hs)


# ---------------------------------------------------------------------------
# Digest coverage (Sep 9 2026)
# ---------------------------------------------------------------------------

# Share of a digest sentence's salient words a script sentence must carry
# to count as having told it. Paraphrase-tolerant on purpose: this is the
# inverse of `copied_sections` — content carried over regardless of
# wording. Calibrated Sep 9: a copied script scores ~85-95 %, a rewritten
# one that kept its stories ~65-80 %, and Tesla Ep599 (915 words on a
# 1,400 target, seventeen stories at two sentences each) ~45 %.
COVERAGE_SENTENCE_SHARE = 0.4
COVERAGE_MIN_SALIENT = 4
# Below this many scorable digest sentences one miss swings the share by
# 10+ points, so the measure returns None (real digests carry 60-150).
COVERAGE_MIN_SENTENCES = 10


def digest_coverage(script_text: str, digest_text: str) -> Optional[float]:
    """Share (0-1) of the digest's body sentences the script tells, in any
    wording.

    Sep 9 2026: once the rewrite gate stopped the copying, scripts shrank
    — Tesla 1,607 -> 985 -> 915 words in three days on the same digest
    size — because "sentences follow facts, two to six" read as a cap.
    `digest_overlap` cannot see that (a short script copies little); this
    can. Headers, source lines and the hook block are skipped.
    """
    if not script_text or not digest_text:
        return None
    script_sents = [_salient(s) for s in _closing_cut(split_sentences(script_text))]
    script_sents = [s for s in script_sents if s]
    if not script_sents:
        return None
    total = covered = 0
    for title, body in _digest_sections(digest_text):
        for ds in _digest_sentences(body):
            toks = _salient(ds)
            if len(toks) < COVERAGE_MIN_SALIENT:
                continue
            total += 1
            need = COVERAGE_SENTENCE_SHARE * len(toks)
            if any(len(toks & ss) >= need for ss in script_sents):
                covered += 1
    if total < COVERAGE_MIN_SENTENCES:
        return None
    return covered / total


# ---------------------------------------------------------------------------
# Entity retention (Sep 7 2026)
# ---------------------------------------------------------------------------

_ENTITY_STOP = frozenset(
    "the this that these those there then when while after before source sources read more top "
    "news items takeover hot right now digest daily episode host patrick vancouver monday tuesday "
    "wednesday thursday friday saturday sunday january february march april may june july august "
    "september october november december for and but with from into over about what how why who "
    "which where its not new key also here today weekly brief story stories section update updates "
    "watch note quick hits things try week horizon summary spotlight deep dive counterpoint closing "
    "hook title headline".split()
)
_SPACED_ACRONYM_RE = re.compile(r"\b([A-Z]) (?=[A-Z]\b)")


def digest_entities(digest_text: str) -> Set[str]:
    """Capitalised tokens of the digest — names, products, places, tickers.

    Lower-cased, three letters or more, header/markdown/URL noise removed,
    a small stop list of digest furniture words. This is the vocabulary a
    paraphrase must NOT paraphrase.
    """
    mid: Set[str] = set()
    initial: Set[str] = set()
    for line in (digest_text or "").splitlines():
        if _HEADER_RE.match(line):
            continue
        line = re.sub(r"\(https?://\S+\)|https?://\S+", "", line)
        line = re.sub(r"\bSource:?\s*\S+", "", line)
        line = _MD_DECOR_RE.sub("", line)
        line = re.sub(r"^\s*(?:\d+[.)]|[-•])\s*", "", line)
        for sent in _SENTENCE_SPLIT_RE.split(line):
            toks = re.findall(r"\b[A-Z][A-Za-z0-9\-'’]{2,}\b", sent)
            for i, tok in enumerate(toks):
                low = re.sub(r"['’]s$", "", tok.lower())
                if low in _ENTITY_STOP:
                    continue
                # A sentence-initial capital is ordinary English ("Volume
                # production is…"); it counts only if it also appears
                # capitalised mid-sentence somewhere in the digest.
                if i == 0 and sent.lstrip().startswith(tok):
                    initial.add(low)
                else:
                    mid.add(low)
    return mid


def entity_retention(script_text: str, digest_text: str) -> Optional[float]:
    """Share (0-1) of the digest's named entities the script speaks.

    Sep 7 2026: the first day of accepted rewrites kept 53-66% of the
    digest's names on Tesla / M&A / Omni View against 77-84% the day
    before — the model paraphrased proper nouns along with the prose.
    Scripts spell acronyms letter by letter ("T S X"), so those are
    re-joined before matching.
    """
    ents = digest_entities(digest_text)
    if not ents or not script_text:
        return None
    joined = _SPACED_ACRONYM_RE.sub(r"\1", script_text)
    have = {
        re.sub(r"['’]s$", "", w.lower())
        for w in re.findall(r"[A-Za-z][A-Za-z0-9\-'’]+", script_text + " " + joined)
    }
    return len(ents & have) / len(ents)


# Nov 3 2026 — the attribution tail. The grok-4.6 script arms obey
# content_discipline.txt's "named once per story" literally and put the
# outlet at the END of a sentence, story after story: Tesla went 0% -> 10%
# of body sentences between Oct 1-10 and Oct 27-Nov 2 (SpaceX 0.6 -> 5.2,
# FF 0 -> 6.2) while the grok-4.7 cohort stayed under 3%. The prompt rule
# existed and nothing measured it — the fourth prompt-only rule in six
# months. Read-only: the number is the baseline any prompt change is
# scored against; a rule that changes the script belongs in the prompt.
_ATTRIBUTION_VERBS = (
    "reported|reports|said|says|noted|notes|wrote|writes|added|confirmed|"
    "announced|showed|found|told|explained|stated|revealed|warned"
)
ATTRIBUTION_TAIL_RE = re.compile(
    r",\s+(?:according to\s+[A-Z][^,;]{0,45}|(?:the\s+)?[A-Z][^,;]{0,45}\s(?:"
    + _ATTRIBUTION_VERBS
    + r"))[.!?]?$"
)
#: A sentence of this many words or fewer is "short" for ``short_sentence_pct``.
#: The owner's Nov 2 note read Tesla Ep653 (28% of sentences under ten words)
#: as a ticker; measured over the windows the share FELL (Tesla 33% -> 18%),
#: so the number is recorded, never warned on, until a review reads it.
SHORT_SENTENCE_MAX_WORDS = 9


def _body_sentences(script_text: str) -> List[str]:
    return [
        s for s in _closing_cut(split_sentences(script_text))
        if not _is_identity_line(s)
    ]


def attribution_tail_pct(script_text: str) -> Optional[float]:
    """Share of body sentences that END on an attribution (", X reported." /
    ", according to X."). None when the script has no body sentences."""
    sentences = _body_sentences(script_text)
    if not sentences:
        return None
    hits = sum(1 for s in sentences if ATTRIBUTION_TAIL_RE.search(s.strip()))
    return 100.0 * hits / len(sentences)


def short_sentence_pct(script_text: str) -> Optional[float]:
    """Share of body sentences of ``SHORT_SENTENCE_MAX_WORDS`` words or fewer."""
    sentences = _body_sentences(script_text)
    if not sentences:
        return None
    hits = sum(1 for s in sentences if len(s.split()) <= SHORT_SENTENCE_MAX_WORDS)
    return 100.0 * hits / len(sentences)


# ---------------------------------------------------------------------------
# Fact state (Nov 3 2026) — the one test behind the digest fact floor and
# the fact-free shares
# ---------------------------------------------------------------------------
# Lifted from the six-month review's repetition guard (v4), calibrated on
# 113 + 206 committed episodes: the DIGEST's own fact-free share was the best
# predictor of the daily audit's "Repetitive" critical (AUC 0.72), and the
# script inherits it (r 0.69) whether or not it copies the digest's words.
# A sentence CARRIES A FACT when it holds a numeric phrase not given earlier
# in the text, a quotation mark, or a capitalised mid-sentence token (a
# name) not given earlier. Everything else is a second telling of what came
# before, or a sentence with nothing in it. The walk is ordered — "earlier"
# means the sentences before it in the same text — so the second telling of
# a number counts for nothing, which is what makes the count a floor the
# expansion retry cannot reach by padding (engine.generator.digest_fact_count).

_FACT_STOP = frozenset("""
a an the and or but so if then than that this these those there here it its it's they them their
he she his her we our you your i me my is are was were be been being am do does did done has have
had having will would shall should can could may might must of in on at to for from by with about
into over under after before between among through during without within across around against
up down out off again further once as not no nor only own same too very just also still yet even
more most less least much many few some any all each every both either neither other another such
what which who whom whose when where why how because while whether although though since until
now today tonight week year years day days said says say reported reports noted notes according
per cent percent point zero one two three four five six seven eight nine ten eleven twelve thirteen
fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty
ninety hundred thousand million billion trillion half quarter dollars dollar cents first second third
new like get got make made take took come came go went see saw way thing things time times
company companies already still rather than
""".split())
_FACT_NUM_WORD_RE = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|"
    r"ninety|hundred|thousand|million|billion|trillion|half|quarter|percent|dollars?|cents?)\b|\d",
    re.IGNORECASE)
_FACT_NUMERIC_PHRASE_RE = re.compile(
    r"((?:\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|"
    r"fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|"
    r"eighty|ninety|hundred|thousand|million|billion|trillion|point|half|quarter)\b[\s,-]*){1,}|\d[\d,.]*)",
    re.IGNORECASE)
_FACT_QUOTE_RE = re.compile(r"[\"“”]")
# A capitalised token that is not the first word of its sentence and does
# not follow a sentence end inside the string (an abbreviation's dot).
_FACT_CAP_MID_RE = re.compile(r"(?<!^)(?<![.!?]\s)\b([A-ZА-ЯЁ][\w'’-]{2,})\b")
# Never split after a capital initial's dot ("B.C.", "U.S.", "C.C. Wei").
_FACT_SENT_SPLIT_RE = re.compile(r"(?<![A-Z]\.)(?<![A-Z]\.[A-Z])(?<=[.!?…])\s+(?=[A-ZА-ЯЁ\"'“‘(\[])")
_FACT_WORD_RE = re.compile(r"[^\W_][\w'’-]*", re.UNICODE)
_FACT_MD_DECOR_RE = re.compile(r"[*_`>\[\]]|\(https?://\S+\)|https?://\S+|Source:\s*\S+")
_FACT_LINK_BULLET_RE = re.compile(r"^\s*[-•]\s*\[.*$", re.MULTILINE)
#: Sentences a news script spends on the identity line and the map before
#: its first story (the review's body start); the fact walk still reads
#: them so a name the map gives is not "new" when the story gives it again.
SCRIPT_FACT_BODY_START = 3


def _fact_stem(w: str) -> str:
    w = re.sub(r"['’]s$", "", w)
    for suf in ("ations", "ation", "ments", "ment", "ings", "ing", "edly", "ies", "ied", "ed", "es", "s", "ly"):
        if len(w) - len(suf) >= 4 and w.endswith(suf):
            w = w[: -len(suf)]
            break
    return w


def _fact_salient(sentence: str) -> Set[str]:
    return {
        _fact_stem(w) for w in (t.lower() for t in _FACT_WORD_RE.findall(sentence))
        if w not in _FACT_STOP and len(w) >= 3 and not w.isdigit() and not _FACT_NUM_WORD_RE.fullmatch(w)
    }


def fact_numeric_phrases(sentence: str) -> Set[str]:
    """Normalised numeric phrases of *sentence* ("2.1-fold" -> "2.1 fold"
    is not one; "2.1" is; "ten percent" is). A lone one/two/three/half/
    point/quarter is a word, not a figure."""
    out: Set[str] = set()
    for m in _FACT_NUMERIC_PHRASE_RE.finditer(sentence):
        p = " ".join(m.group(0).lower().replace("-", " ").replace(",", " ").split())
        toks = p.split()
        if not toks:
            continue
        if len(toks) == 1 and toks[0] in ("one", "two", "three", "half", "point", "quarter"):
            continue
        out.add(p)
    return out


def fact_state(sentence: str, seen_caps: Set[str], seen_nums: Set[str]) -> Tuple[bool, Set[str], Set[str]]:
    """``(carries a NEW fact, caps, nums)`` for one sentence read after the
    sentences whose names and figures are in *seen_caps* / *seen_nums*. A
    new fact is a numeric phrase not given before, a quotation mark, or a
    capitalised mid-sentence token not given before."""
    caps = {c.lower() for c in _FACT_CAP_MID_RE.findall(sentence)} - _FACT_STOP
    nums = fact_numeric_phrases(sentence)
    new = bool(nums - seen_nums) or bool(_FACT_QUOTE_RE.search(sentence)) or bool(caps - seen_caps)
    return new, caps, nums


def fact_states(sentences: List[str]) -> List[bool]:
    """The ordered fact walk: one bool per sentence, True where it carries
    a fact the sentences before it did not."""
    seen_caps: Set[str] = set()
    seen_nums: Set[str] = set()
    out: List[bool] = []
    for s in sentences:
        new, caps, nums = fact_state(s, seen_caps, seen_nums)
        seen_caps |= caps
        seen_nums |= nums
        out.append(new)
    return out


def fact_sentences(text: str) -> List[str]:
    """Sentences of *text* for the fact walk: speaker labels and speech
    tags removed, never split on an abbreviation's dot."""
    cleaned = _SPEECH_TAG_RE.sub(" ", _SPEAKER_PREFIX_RE.sub("", text or ""))
    out: List[str] = []
    for para in cleaned.split("\n"):
        para = " ".join(para.split())
        if not para:
            continue
        out.extend(s.strip() for s in _FACT_SENT_SPLIT_RE.split(para) if s.strip())
    return out


def digest_story_sentences(digest_text: str) -> List[str]:
    """The sentences of a digest's STORY ITEMS, in order: every block
    ``engine.digest_lint.story_items`` returns (a numbered item or a
    bold-headline item, in any section), the Also Today run's one-liners
    read as ``digest_lint.also_today_items`` reads them (any bold head,
    inline or alone — a thin story moved there earns its sentence), and
    Omni View's ``### N) Title`` story headings. The hook, What You Need
    to Know, the deep dive and the other prose sections never count. The
    head line, the Source tails, the link bullets, the URLs and the
    markdown decor are removed."""
    from engine.digest_lint import (
        ALSO_TODAY_SECTION, _BOLD_HEAD_RE, _HEADING_ITEM_RE, _HEADLINE_ITEM_RE,
        _NUMBERED_ITEM_RE, items, sections,
    )

    blocks: List[str] = []
    for title, body in sections(digest_text):
        if _HEADING_ITEM_RE.match(title or ""):
            if body.strip():
                blocks.append("**" + title.strip() + "**\n" + body)
            continue
        also_today = (title or "").strip().lower() == ALSO_TODAY_SECTION.lower()
        for block in items(body):
            head = block.splitlines()[0]
            if (_NUMBERED_ITEM_RE.match(head) or _HEADLINE_ITEM_RE.match(head)
                    or (also_today and _BOLD_HEAD_RE.match(head))):
                blocks.append(block)
    out: List[str] = []
    for block in blocks:
        lines = block.splitlines()
        prose = "\n".join(lines[1:]) if len(lines) > 1 else re.sub(r"^\s*(?:\d+\.\s*)?\*\*[^*]*\*\*\s*", "", lines[0])
        prose = _FACT_LINK_BULLET_RE.sub(" ", prose)
        prose = _FACT_MD_DECOR_RE.sub(" ", prose)
        prose = re.sub(r"^\s*(?:\d+[.)]|[-•])\s*", "", prose, flags=re.MULTILINE)
        out.extend(fact_sentences(prose))
    return out


def digest_fact_profile(digest_text: str) -> Tuple[int, int, int]:
    """``(fact-bearing sentences, story sentences, fact-free sentences)``
    of a digest's story items. Fact-free is the review's rule: no new fact
    AND at least three salient words — a four-word sentence with nothing
    in it is noise, not a restatement."""
    sentences = digest_story_sentences(digest_text)
    states = fact_states(sentences)
    facts = sum(1 for s in states if s)
    fact_free = sum(1 for s, st in zip(sentences, states) if not st and len(_fact_salient(s)) >= 3)
    return facts, len(sentences), fact_free


def digest_fact_free_pct(digest_text: str) -> Optional[float]:
    """Share of the digest's story-item sentences that carry no new fact
    (the review's best predictor of a Repetitive flag; flagships 44-62%,
    the cohort 10-22% in the week to Nov 2). None without story sentences."""
    _facts, total, fact_free = digest_fact_profile(digest_text)
    if not total:
        return None
    return 100.0 * fact_free / total


def _fact_body_sentences(script_text: str) -> List[str]:
    """The script's sentences for the fact walk, the disclosure / plug tail
    cut as the review cut it."""
    keep = []
    for s in _closing_cut(fact_sentences(script_text)):
        low = s.lower()
        if "nerra network" in low or low.startswith("quick tip from the network") or low.startswith("before you go, this show"):
            continue
        keep.append(s)
    return keep


def script_fact_free_pct(script_text: str) -> Optional[float]:
    """Share of body sentences (after the identity line and the map) that
    carry no new fact. None when the script has no body."""
    sentences = _fact_body_sentences(script_text)
    if len(sentences) <= SCRIPT_FACT_BODY_START:
        return None
    states = fact_states(sentences)
    body = states[SCRIPT_FACT_BODY_START:]
    return 100.0 * sum(1 for st in body if not st) / len(body)


# A sentence that OPENS on who reported it — the swap an attribution-tail
# rule invites ("X reports that …" where ", X reported." was). Publisher
# verbs only: a company or a person saying a thing ("Tesla said it will …")
# is the story, not its attribution. Read-only, no threshold — a baseline
# week first, beside ``attribution_tail_pct``.
ATTRIBUTION_OPENER_RE = re.compile(
    r"^(?:[Aa]ccording to\s+(?:the\s+)?[A-Z]|(?:[Tt]he\s+)?[A-Z][\w'’.&-]*(?:\s+(?:[A-Z][\w'’.&-]*|of|and|the|&)){0,4}"
    r"\s+(?:reports?|reported|reporting|writes|wrote|notes|noted)\b)"
)


def attribution_opener_pct(script_text: str) -> Optional[float]:
    """Share of body sentences that open on an attribution ("According to
    X, …" / "X reports that …"). None without body sentences."""
    sentences = _body_sentences(script_text)
    if not sentences:
        return None
    hits = sum(1 for s in sentences if ATTRIBUTION_OPENER_RE.match(s.strip()))
    return 100.0 * hits / len(sentences)


# An evidence qualifier: the sentence says what the study is NOT, or how
# far the finding reaches, in the shapes the health weeklies use. A
# sentence is a CAVEAT sentence when it has the shape AND carries no new
# fact — it only qualifies. Longevity Ep006 spent a quarter of its
# sentences this way against a prompt that asks for the level once per
# intervention; the number is read, never warned on, until a baseline is in.
CAVEAT_SHAPE_RE = re.compile(
    r"\b(?:observational|correlation(?:al|s)?\b|an? association\b|associational|preprint|"
    r"not (?:yet )?peer[- ]reviewed|(?:in|on) (?:mice|rats|rodents|animals|cells|worms|flies|a dish)\b|"
    r"animal (?:study|studies|data|model|models)|(?:does|did|do) not (?:prove|establish|show|mean|demonstrate|confirm)\b|"
    r"(?:cannot|can't|can not|could not) (?:prove|establish|show|confirm|tell|say)\b|"
    r"not (?:a |an )?(?:randomi[sz]ed|controlled|clinical|treatment|causal|proof|cure)\b|"
    r"no (?:human|clinical|randomi[sz]ed) (?:data|trial|trials|evidence)\b|"
    r"small (?:sample|study|trial|cohort)\b|(?:has|have|was|were) not been (?:tested|shown|proven|replicated|approved)\b|"
    r"not approved\b|is not (?:yet )?(?:proof|evidence|a cure|approved)\b|"
    r"evidence (?:is|remains) (?:thin|limited|preliminary|early|mixed)\b|"
    r"preliminary|anecdotal|hypothesis[- ]generating|should not be read as|not medical advice)",
    re.IGNORECASE,
)


def caveat_sentence_pct(script_text: str) -> Optional[float]:
    """Share of body sentences that only qualify evidence (the caveat shape
    with no new fact of their own). None when the script has no body."""
    sentences = _fact_body_sentences(script_text)
    if len(sentences) <= SCRIPT_FACT_BODY_START:
        return None
    states = fact_states(sentences)
    body = list(zip(sentences, states))[SCRIPT_FACT_BODY_START:]
    hits = sum(1 for s, st in body if not st and CAVEAT_SHAPE_RE.search(s))
    return 100.0 * hits / len(body)


def commas_per_100_words(text: str) -> Optional[float]:
    """Commas per 100 words, or None on an empty text. Read-only: a low
    number on a fallback-model episode is the model's text, never a TTS
    defect (Vancouver Ep1: 1.3 in the digest, 52 commas in the audio)."""
    words = len((text or "").split())
    if not words:
        return None
    return 100.0 * (text or "").count(",") / words


def audit_script(
    script_text: str,
    *,
    digest_text: str = "",
    hook: str = "",
) -> ScriptAudit:
    sentences = _closing_cut(split_sentences(script_text))
    n = len(sentences)
    words = sum(len(s.split()) for s in sentences)

    # Near-duplicate sentence pairs (non-adjacent, so a deliberate
    # two-beat restatement inside one thought is not counted).
    dup_pairs = 0
    lowered = [s.lower() for s in sentences]
    for i in range(n):
        if len(lowered[i].split()) < 6:
            continue
        for j in range(i + 2, n):
            if len(lowered[j].split()) < 6:
                continue
            if abs(len(lowered[i]) - len(lowered[j])) > max(len(lowered[i]), len(lowered[j])) * 0.5:
                continue
            if calculate_similarity(lowered[i], lowered[j]) >= DUPLICATE_SENTENCE_THRESHOLD:
                dup_pairs += 1
                break

    # Numeric facts spoken more than once.
    seen: Dict[str, int] = {}
    for s in sentences:
        for phrase in set(numeric_phrases(s)):
            seen[phrase] = seen.get(phrase, 0) + 1
    repeated = {p: c for p, c in seen.items() if c >= 2}
    examples = [f"{p} x{c}" for p, c in sorted(repeated.items(), key=lambda kv: -kv[1])]

    # Filler shapes.
    by_shape: Dict[str, int] = {}
    filler = 0
    for s in sentences:
        for name, rx in _FILLER_COMPILED:
            if rx.search(s):
                by_shape[name] = by_shape.get(name, 0) + 1
                filler += 1
                break

    # Hook restated later in the body (the cold open itself is sentence 0/1).
    hook_hits = 0
    hook_low = " ".join((hook or "").lower().split())
    if hook_low and len(hook_low.split()) >= 5:
        for s in sentences[3:]:
            if calculate_similarity(hook_low, s.lower()) >= HOOK_RESTATE_THRESHOLD:
                hook_hits += 1

    sections = copied_sections(script_text, digest_text) if digest_text else []
    return ScriptAudit(
        sentences=n,
        words=words,
        digest_overlap_pct=digest_overlap(script_text, digest_text) if digest_text else None,
        duplicate_sentences=dup_pairs,
        repeated_facts=len(repeated),
        filler_sentences=filler,
        filler_pct=(100.0 * filler / n) if n else 0.0,
        hook_restated=hook_hits,
        filler_by_shape=by_shape,
        repeated_fact_examples=examples,
        copied_sections=[
            f"{c['title']} ({c['sentence_pct']:.0f}% of sentences, {c['ngram_pct']:.0f}% verbatim)"
            for c in sections
        ],
        hook_coverage=hook_coverage(script_text, hook),
        hook_leads_body=hook_leads_body(script_text, hook),
        entity_retention=entity_retention(script_text, digest_text) if digest_text else None,
        digest_coverage=digest_coverage(script_text, digest_text) if digest_text else None,
        commas_per_100w=commas_per_100_words(script_text),
        digest_commas_per_100w=commas_per_100_words(digest_text) if digest_text else None,
        attribution_tail_pct=attribution_tail_pct(script_text),
        short_sentence_pct=short_sentence_pct(script_text),
        digest_fact_free_pct=digest_fact_free_pct(digest_text) if digest_text else None,
        script_fact_free_pct=script_fact_free_pct(script_text),
        attribution_opener_pct=attribution_opener_pct(script_text),
        caveat_sentence_pct=caveat_sentence_pct(script_text),
    )


def audit_rows(pairs: Iterable[Tuple[str, str, str, str]]) -> List[Dict[str, object]]:
    """Batch helper for review_snapshot: (label, script, digest, hook) -> rows."""
    rows = []
    for label, script, digest, hook in pairs:
        a = audit_script(script, digest_text=digest, hook=hook)
        row: Dict[str, object] = {"label": label}
        row.update(a.to_metrics())
        rows.append(row)
    return rows
