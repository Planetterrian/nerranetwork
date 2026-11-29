"""Spoken-delivery translation stage for the multilingual audio pipeline.

Takes a finalized English episode script (and its title/description) and
produces natural, for-the-ear translations via Grok, one call per language.
The English script stays the canonical master; these are derived artifacts
that feed the per-language TTS render.

Design notes
------------
- Model id is PINNED (``_TRANSLATION_MODEL``, env override
  ``NERRA_TRANSLATION_MODEL``). This stage ran on the floating
  ``grok-latest`` alias until 2026-08-18, which meant every xAI flagship
  release silently changed the translations behind every shipped dub track
  (4.5 on 2026-07-08, 4.6 on 2026-08-12) with no experiment entry and no
  A/B — and the cost estimate priced it at grok-4.3 rates regardless. The
  pin freezes today's behavior (grok-4.6, what the alias resolves to now);
  moving it is a deliberate edit + listen-check, not a vendor release.
  Scoped to the translation calls only — the English generation pipeline
  has its own pins (grok-4.3; the 2026-08-18 network-wide 4.6 upgrade was
  reverted the same day for latency, but THIS pin deliberately stays on
  4.6: it froze what ``grok-latest`` was already serving, translation
  moving it would change shipped dub audio — a listen-check edit). The
  call carries its own timeout (``NERRA_TRANSLATION_TIMEOUT_SECONDS``,
  default 600) with the SDK's retries off: on 2026-10-12 a 10k-char
  SpaceX script translation went silent, the client's 3600 s default and
  two SDK retries outlived the multilingual job's 120-minute limit, and
  the show lost its FR and RU tracks for the day. The tenacity loop below
  is the only retry.
- Proper nouns / tickers are preserved; a per-language phonetic overrides
  map (``shows/translation_overrides.yaml``) is injected into the prompt as
  guidance AND applied as a post-process safety net (mirrors
  ``engine.utils.fix_phonetic_garbles`` but language-scoped — it never
  touches the English path).
- Prompt placeholders are substituted via ``str.replace`` (not
  ``str.format``) so script content containing literal ``{`` / ``}`` can't
  break substitution.
"""

from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

import yaml
from tenacity import retry, stop_after_attempt, wait_exponential

logger = logging.getLogger(__name__)

# Supported languages: BCP-47 code -> human-readable name for the prompt.
LANGUAGE_NAMES: Dict[str, str] = {
    "fr": "French",
    "ru": "Russian",
    "es": "Spanish",
    "zh": "Simplified Chinese",
}

_TRANSLATION_MODEL = (
    os.getenv("NERRA_TRANSLATION_MODEL", "").strip() or "grok-4.6"
)

# Per-language guidance injected into the translation prompt. Pointed, native-
# broadcaster notes — the Chinese block is the most detailed because that's
# where English was bleeding into shipped tracks (June 2026).
_LANGUAGE_GUIDANCE: Dict[str, str] = {
    "zh": (
        "SIMPLIFIED CHINESE GUIDANCE (read carefully — this is where quality "
        "slips):\n"
        "- The output must be natural Mandarin. Do NOT leave English sentences, "
        "clauses, or phrases in the text, and never mix English and Chinese "
        "inside one sentence. If you are tempted to keep an English phrase, "
        "translate it into Mandarin. Only the specific proper nouns/tickers "
        "listed above may remain in Latin letters.\n"
        "- Use full-width Chinese punctuation （，。！？、；：“”）, never English "
        "punctuation between Chinese clauses.\n"
        "- Write every number, year, price, and percentage in Chinese spoken "
        "form (e.g. 第513集、百分之五、二十亿美元、二〇二六年).\n"
        "- When a Latin brand name sits in a Chinese sentence, set it off "
        "naturally with surrounding Chinese (e.g. 特斯拉的 FSD 系统).\n"
        "- Translate the WHOLE script — Chinese is compact, but every English "
        "sentence must have a Mandarin counterpart. Do not condense or drop "
        "segments to make it shorter."
    ),
    "ru": (
        "RUSSIAN GUIDANCE:\n"
        "- Decline names and nouns naturally; keep idiomatic broadcast Russian.\n"
        "- Use Russian quotation marks «…» and spell numbers, prices, and "
        "percentages the natural spoken Russian way.\n"
        "- Do not leave English clauses in the text — only the allowed proper "
        "nouns/tickers stay in Latin."
    ),
    "fr": (
        "FRENCH GUIDANCE:\n"
        "- Natural broadcast French (radio register); use « » quotation marks "
        "and spell numbers, prices, and percentages the spoken French way.\n"
        "- Do not leave English clauses in the text — only the allowed proper "
        "nouns/tickers stay as-is."
    ),
    "es": (
        "SPANISH GUIDANCE:\n"
        "- Neutral, international broadcast Spanish; spell numbers, prices, and "
        "percentages the spoken Spanish way.\n"
        "- Do not leave English clauses in the text — only the allowed proper "
        "nouns/tickers stay as-is."
    ),
}


class TranslationError(RuntimeError):
    """A translation came back unusable (empty, too short, or untranslated)."""


class TranslationRefusalError(TranslationError):
    """The model refused to translate — must NOT be rendered to audio."""

_REPO_ROOT = Path(__file__).resolve().parent.parent
_OVERRIDES_PATH = _REPO_ROOT / "shows" / "translation_overrides.yaml"
_PROMPT_PATH = _REPO_ROOT / "shows" / "prompts" / "_shared" / "translation.txt"

_OVERRIDES_CACHE: Optional[Dict[str, Dict[str, str]]] = None


def supported_languages() -> Tuple[str, ...]:
    """Return the BCP-47 codes this stage knows how to localize."""
    return tuple(LANGUAGE_NAMES.keys())


def language_name(lang: str) -> str:
    """Human-readable name for a BCP-47 code (falls back to the code)."""
    return LANGUAGE_NAMES.get(lang, lang)


def _load_overrides() -> Dict[str, Dict[str, str]]:
    """Load the term -> {lang: spelling} overrides map (cached)."""
    global _OVERRIDES_CACHE
    if _OVERRIDES_CACHE is not None:
        return _OVERRIDES_CACHE
    data: Dict[str, Dict[str, str]] = {}
    try:
        raw = yaml.safe_load(_OVERRIDES_PATH.read_text(encoding="utf-8")) or {}
        data = raw.get("overrides", {}) or {}
    except FileNotFoundError:
        logger.info("No translation_overrides.yaml — proceeding with no overrides")
    except Exception as exc:  # noqa: BLE001 — bad YAML shouldn't crash a run
        logger.warning("Failed to load translation overrides: %s", exc)
    _OVERRIDES_CACHE = data
    return data


def overrides_for_language(lang: str) -> Dict[str, str]:
    """Return ``{term: spelling}`` for *lang* (terms with an entry only)."""
    out: Dict[str, str] = {}
    for term, per_lang in _load_overrides().items():
        if isinstance(per_lang, dict) and per_lang.get(lang):
            out[str(term)] = str(per_lang[lang])
    return out


def _format_overrides_block(lang: str) -> str:
    items = overrides_for_language(lang)
    if not items:
        return "(none)"
    return "\n".join(f"- {term} => {spelling}" for term, spelling in items.items())


def language_guidance(lang: str) -> str:
    """Per-language broadcaster guidance injected into the prompt (or '')."""
    return _LANGUAGE_GUIDANCE.get(lang, "")


def apply_overrides(text: str, lang: str) -> str:
    """Post-process: enforce per-language phonetic spellings in *text*.

    Belt-and-suspenders over the prompt instruction. Word-boundary,
    CASE-SENSITIVE — only rewrites whole-word matches of the English term
    exactly as cased in translation_overrides.yaml. Deliberate: the override
    keys are proper nouns / cased acronyms (Tesla, Musk, TSLA, xAI), and
    insensitive matching would rewrite unrelated lowercase words (e.g. the
    noun "musk").
    """
    if not text:
        return text
    items = overrides_for_language(lang)
    for term, spelling in items.items():
        pattern = r"\b" + re.escape(term) + r"\b"
        text = re.sub(pattern, spelling, text)
    return text


# ---------------------------------------------------------------------------
# Output validation — never let a refusal / wrong-script / echo reach TTS
# ---------------------------------------------------------------------------

def _collapse_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _script_ratio(text: str, predicate: Callable[[str], bool]) -> float:
    """Fraction of alphabetic chars in *text* satisfying *predicate* (0 if none)."""
    alpha = [c for c in text if c.isalpha()]
    if not alpha:
        return 0.0
    return sum(1 for c in alpha if predicate(c)) / len(alpha)


def _is_cyrillic(c: str) -> bool:
    return "CYRILLIC" in unicodedata.name(c, "")


def _is_cjk(c: str) -> bool:
    o = ord(c)
    return 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0xF900 <= o <= 0xFAFF


# Minimum target-script ratio for languages whose script differs from English.
# Latin-script targets (fr/es) can't be distinguished from an English echo by
# script alone, so they rely on the echo + length-floor checks instead.
# Raised June 2026 after TST Chinese tracks shipped with English clauses
# bleeding in (the 0.3 floor let a half-English "translation" pass). A clean
# zh/ru prose track is ~95%+ target-script even with a handful of Latin brand
# tokens, so 0.6/0.55 rejects real code-switching without false positives.
_MIN_SCRIPT_RATIO = {"ru": 0.55, "zh": 0.6}
# A translation shorter than this fraction of the source is almost certainly
# truncated or a stub, not a faithful for-the-ear localization.
_MIN_LENGTH_FRACTION = 0.25


def validate_translation(text: str, lang: str, english_script: str = "") -> str:
    """Return *text* if it's a usable translation, else raise.

    Catches the four real failure modes seen with one-shot LLM translation:
    an empty/blank result, a model refusal (which must never be voiced), an
    untranslated English echo, and a wrong-script result (e.g. ZH that came
    back in Latin letters). Cheap, deterministic, no network.
    """
    t = (text or "").strip()
    if not t:
        raise TranslationError(f"{lang}: empty translation")

    head = t[:500]
    from engine.generator import _REFUSAL_PATTERNS
    for pat in _REFUSAL_PATTERNS:
        m = re.search(pat, head, re.MULTILINE)
        if m:
            raise TranslationRefusalError(f"{lang}: model refused — {m.group(0)[:120]!r}")

    en = (english_script or "").strip()
    if en and len(t) < _MIN_LENGTH_FRACTION * len(en):
        raise TranslationError(
            f"{lang}: translation suspiciously short ({len(t)} vs English {len(en)} chars)"
        )
    if en and _collapse_ws(t) == _collapse_ws(en):
        raise TranslationError(f"{lang}: output identical to English (untranslated echo)")

    floor = _MIN_SCRIPT_RATIO.get(lang)
    if floor is not None:
        predicate = _is_cyrillic if lang == "ru" else _is_cjk
        ratio = _script_ratio(t, predicate)
        if ratio < floor:
            raise TranslationError(
                f"{lang}: expected target-script ratio >= {floor}, got {ratio:.2f} "
                "(translation likely came back in the wrong script)"
            )
    return t


def _translation_timeout_seconds() -> float:
    try:
        return float(os.getenv("NERRA_TRANSLATION_TIMEOUT_SECONDS") or 600)
    except ValueError:
        return 600.0


@retry(stop=stop_after_attempt(3),
       wait=wait_exponential(multiplier=2, min=4, max=30),
       reraise=True)
def _generate(prompt: str, model: str, max_tokens: int) -> str:
    """Grok text call with transient-error retry (mirrors the rest of the repo).

    Retries only the API call; output validation happens by the caller, so a
    deterministic refusal isn't retried 3× (it returns text, not an exception).

    The call STREAMS (Oct 12 2026, playbook rule 7): the SpaceX re-run's
    10,000-character FR translation on grok-4.6 had its non-streaming
    connection reset by the server on every attempt (13 min, no track) —
    the drop the launch cohort hit in September. Streaming keeps bytes on
    the wire, a stall is caught by silence, and the request timeout stays
    a wall between chunks. ``_call_grok`` makes exactly one HTTP request
    (SDK retries off), so this tenacity loop is the only retry.
    """
    from engine.generator import _call_grok
    text, _meta = _call_grok(
        prompt, model=model, temperature=0.4, max_tokens=max_tokens,
        timeout=_translation_timeout_seconds(), stream=True,
    )
    return (text or "").strip()


def _build_script_prompt(english_script: str, lang: str) -> str:
    template = _PROMPT_PATH.read_text(encoding="utf-8")
    return (
        template
        # Substitute the script LAST so script content containing literal
        # ``{...}`` (or another placeholder's name) can't corrupt the prompt.
        .replace("{language_name}", language_name(lang))
        .replace("{bcp47}", lang)
        .replace("{phonetic_overrides}", _format_overrides_block(lang))
        .replace("{language_specific_guidance}", language_guidance(lang))
        .replace("{english_script}", english_script)
    )


def _retry_correction(lang: str) -> str:
    """Corrective suffix appended on a second attempt after a failed validation
    (wrong script / English echo / suspiciously short = code-switching or a
    condensed/partial translation)."""
    name = language_name(lang)
    return (
        f"\n\nCORRECTION — your previous attempt was REJECTED because it was "
        f"not entirely in {name} (it left English in the text and/or dropped "
        f"content). Re-translate the ENTIRE script above into {name} ONLY: "
        f"every sentence rendered in {name}, no English words or phrases "
        f"remaining anywhere, nothing summarized or omitted. Output only the "
        f"translated script."
    )


def _warn_on_line_count_drift(text: str, lang: str, english_script: str) -> None:
    """Log when the translation does not keep the English lines one for one.

    The dub hook Short finds the map by line POSITION
    (``engine.short_furniture.dub_map_line_range``); a split or joined line
    makes it refuse, and that Short ships with the map (Tesla Ep679 RU,
    Nov 28 2026). Never a failure: the track itself is still good.
    """
    def count(s: str) -> int:
        return sum(1 for ln in (s or "").split("\n") if ln.strip())

    en, dub = count(english_script), count(text)
    if en and dub != en:
        logger.warning(
            "Translation %s changed the line count (%d English, %d translated); "
            "the dub hook Short will keep its map", lang, en, dub)


def translate_script(
    english_script: str,
    lang: str,
    *,
    model: str = _TRANSLATION_MODEL,
    max_tokens: int = 16000,
) -> str:
    """Localize a full English episode script into *lang* for spoken delivery.

    Returns the translated script (overrides enforced). Raises if *lang* is
    unsupported or the script is empty.
    """
    if lang not in LANGUAGE_NAMES:
        raise ValueError(f"Unsupported language {lang!r}; supported: {supported_languages()}")
    if not (english_script or "").strip():
        raise ValueError("translate_script: empty english_script")

    prompt = _build_script_prompt(english_script, lang)
    logger.info("Translating script -> %s (%d chars in)", lang, len(english_script))

    # Validation-driven retry: a wrong-script / English-echo / too-short result
    # (i.e. code-switching or a condensed/partial translation — the ZH failure
    # mode) gets ONE more attempt with a strong corrective before we give up,
    # instead of silently dropping the language for the episode.
    last_err: Optional[Exception] = None
    for attempt in range(2):
        p = prompt if attempt == 0 else prompt + _retry_correction(lang)
        text = _generate(p, model, max_tokens)
        try:
            text = validate_translation(text, lang, english_script)
            _warn_on_line_count_drift(text, lang, english_script)
            return apply_overrides(text, lang)
        except TranslationError as exc:
            last_err = exc
            logger.warning("Translation validation failed for %s (attempt %d/2): %s",
                           lang, attempt + 1, exc)
    assert last_err is not None
    raise last_err


def headline_from_excerpt(
    excerpt: str,
    lang: str,
    *,
    max_chars: int = 70,
    model: str = _TRANSLATION_MODEL,
) -> str:
    """Turn a mid-sentence transcript excerpt into a complete headline.

    Aug 2026: a dub channel's 2nd/3rd Shorts are titled from their window's
    opening speech, which is a mid-sentence slice by construction — the
    clause-trim keeps the cut grammatical but the title still *starts*
    mid-thought («атмосферу. Успех станет…», ~2/3 of RU Short titles once
    the 3-Short band shipped). This asks Grok for ONE natural, complete
    headline in the excerpt's own language, grounded strictly in the
    excerpt (the never-invent rule), and validates the result with the
    same refusal/script guards as the other translation surfaces.

    Returns ``""`` on ANY failure or doubt so the caller keeps its legacy
    clause-trim path — a fragment title is bad, an invented or English
    title on a Russian channel is worse. Title-only metadata: no audio is
    touched (outside the landmine-#17 A/B gate, same contract as the
    youtube_titles loop).
    """
    excerpt = _collapse_ws(excerpt or "")
    # "en" is allowed here but deliberately NOT added to LANGUAGE_NAMES:
    # engine/multilingual.py falls back to supported_languages() when a
    # show declares none, and registering English there would spawn an
    # English "translation" track on every such show.
    if len(excerpt) < 15 or (lang != "en" and lang not in LANGUAGE_NAMES):
        return ""
    name = "English" if lang == "en" else language_name(lang)
    prompt = (
        f"This is an excerpt from a {name} podcast transcript; it may begin "
        f"mid-sentence:\n\n\"{excerpt[:400]}\"\n\n"
        f"Write ONE natural, complete {name} headline for a YouTube Short "
        f"made from this exact moment. Requirements: at most {max_chars} "
        "characters; a grammatical, self-contained phrase or sentence that "
        "never starts mid-thought; state the concrete fact or stake from "
        "the excerpt; keep proper nouns, brand names and tickers intact; "
        "no quotation marks, emoji, hashtags, or trailing ellipsis; do NOT "
        "add facts that are not in the excerpt. Return ONLY the headline "
        "text, nothing else."
    )
    try:
        raw = _generate(prompt, model, 200)
        raw = _collapse_ws(raw).strip().strip('"«»“”').strip()
        # Same refusal + target-script guards the script path uses.
        raw = validate_translation(raw, lang)
        if len(raw) < 8:
            return ""
        # A wildly over-budget result means the model ignored the brief —
        # treat as failure rather than hand a paragraph to the trimmer.
        if len(raw) > int(max_chars * 1.6):
            return ""
        return raw
    except Exception as exc:  # noqa: BLE001 — headline is best-effort
        logger.warning("headline_from_excerpt (%s) failed: %s", lang, exc)
        return ""


def translate_metadata(
    title: str,
    description: str,
    lang: str,
    *,
    model: str = _TRANSLATION_MODEL,
) -> Tuple[str, str]:
    """Translate an episode title + description into *lang*.

    Same spoken/natural register as the script, tuned for the site + search
    reach. Returns ``(title, description)``; on any parse failure falls back
    to the English inputs so the caller always gets usable strings.
    """
    if lang not in LANGUAGE_NAMES:
        raise ValueError(f"Unsupported language {lang!r}")
    title = (title or "").strip()
    description = (description or "").strip()
    if not title and not description:
        return title, description

    name = language_name(lang)
    prompt = (
        f"Translate this podcast episode title and description into {name} "
        f"(BCP-47 {lang}). Natural and idiomatic for a listing/search page; "
        "keep proper nouns, brand names and tickers (Tesla, SpaceX, TSLA…) "
        "intact. Return ONLY a JSON object with keys \"title\" and "
        "\"description\", no other text.\n\n"
        f"TITLE: {title}\n"
        f"DESCRIPTION: {description}\n"
    )
    try:
        raw = _generate(prompt, model, 1200)
        # Tolerate a ```json fence around the object.
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        obj = json.loads(m.group(0) if m else raw)
        t = str(obj.get("title") or title).strip()
        d = str(obj.get("description") or description).strip()
        return restore_brand_names(t), restore_brand_names(d)
    except Exception as exc:  # noqa: BLE001 — metadata is best-effort
        logger.warning("Metadata translation (%s) failed, using English: %s", lang, exc)
        return title, description


# Brand names the translation model has garbled in SHIPPED dub titles on
# @NerraRU / @NerraFR — the network's highest-reach surface (RU Shorts,
# ~380 views/video). Aug 15 2026 review, all verified in committed
# youtube_videos.{ru,fr}.json: "Grog 4.6" (Grok), «Спейс-Экс» (SpaceX,
# transliterated), "Cloud Fable 5" (Claude Fable), "Global Star" mission
# names (Globalstar). Deterministic restore of a known finite failure
# set — the same class as fix_phonetic_garbles. The prompt already asks
# for brand names to be kept intact; this is the enforcement layer.
_BRAND_RESTORES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\bGrog\b"), "Grok"),
    (re.compile(r"\bСпейс[\s-]?[Ээ]кс\b"), "SpaceX"),
    (re.compile(r"\bCloud Fable\b"), "Claude Fable"),
    (re.compile(r"\bGlobal ?Star\b"), "Globalstar"),
]


def restore_brand_names(text: str) -> str:
    """Repair known brand-name garbles in translated metadata."""
    if not text:
        return text
    for pat, repl in _BRAND_RESTORES:
        text = pat.sub(repl, text)
    return text
