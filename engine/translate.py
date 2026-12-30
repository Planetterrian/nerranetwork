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

import contextlib
import contextvars
import json
import logging
import os
import re
import unicodedata
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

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
    # Dec 8 2026 (translated shows review, docs/reviews/translated_shows_review_2026_12_08.md):
    # the lines after the first three in the ru and fr blocks each answer a
    # defect counted in two weeks of shipped dubs. They describe a SHAPE and
    # name the English idiom to avoid; none gives a sentence to copy.
    "ru": (
        "RUSSIAN GUIDANCE:\n"
        "- Decline names and nouns naturally; keep idiomatic broadcast Russian.\n"
        "- Use Russian quotation marks «…» and spell numbers, prices, and "
        "percentages the natural spoken Russian way.\n"
        "- Do not leave English clauses in the text — only the allowed proper "
        "nouns/tickers stay in Latin.\n"
        "- Decimals: always the «N целых M десятых/сотых» form with agreement "
        "(«одна целая две десятых процента»), never «один и две десятых».\n"
        "- People's names go in Cyrillic, as Russian news media write them, and "
        "decline. The host is Патрик. Company and product brands follow the "
        "overrides above; one spelling per name for the whole script.\n"
        "- Designators with numbers are read as words in Russian: a ship, "
        "booster, flight or chip number becomes «корабль сорок три», «ускоритель "
        "двадцать четыре», never an English label left in Latin.\n"
        "- Never calque an English idiom; say what it means. Known traps: "
        "'has you covered', 'earns a spot in your feed', 'no pressure', "
        "'a sharp briefing', 'names' meaning stocks (акции), a price 'floor' "
        "(нижняя граница), 'against the grain', 'the tape', 'frunk' (передний "
        "багажник), 'stacking' a rocket (установка корабля на ускоритель, never "
        "«стыковка», which means docking), 'fleet' of cars (автопарк), 'EV' "
        "(электромобиль), 'the AI selloff' (распродажа акций ИИ-компаний).\n"
        "- A website is said once, the same way every time: нерранетворк точка ком.\n"
        # Nov 10-23 read + the Dec 8 Tesla Ep688 rehearsal.
        "- Units: convert every imperial unit to metric and round naturally "
        "(мили в километры, квадратные мили в квадратные километры, фунты в "
        "килограммы, футы и дюймы в метры или сантиметры, °F в °C); say "
        "«около» when you round. Never leave мили, фунты, футы or дюймы as a unit.\n"
        "- Software and firmware versions are read part by part with «точка» "
        "between the numbers; they are never a decimal fraction.\n"
        "- Address the listener as «вы» throughout, never «ты».\n"
        "- A closing stock price is «закрылась на отметке N» or «закрылась по "
        "цене N»; a bare «закрылась на N» reads as the size of the move.\n"
        "- Do not glue a spoken number into a compound adjective; turn it into a "
        "phrase («интервью длиной в N минут»).\n"
        "- More calque traps: 'sits at' a level (составляет, находится на уровне, "
        "never «сидит»), 'coverage' of a story (материалы, освещение, never "
        "«покрытие»), 'long arcs' (долгие сюжеты), 'grounding' a fleet (запрет "
        "полётов)."
    ),
    "fr": (
        "FRENCH GUIDANCE:\n"
        "- Natural broadcast French (radio register); use « » quotation marks "
        "and spell numbers, prices, and percentages the spoken French way.\n"
        "- Do not leave English clauses in the text — only the allowed proper "
        "nouns/tickers stay as-is.\n"
        "- Units: convert every imperial unit to metric and round naturally "
        "(miles to kilomètres, square miles to kilomètres carrés, pounds to "
        "kilogrammes, feet and inches to mètres or centimètres, square feet to "
        "mètres carrés, °F to °C, mph to km/h); say « environ » when you round. "
        "Never leave « milles », « miles », « livres », « pieds » or « pouces » "
        "as a unit. Gold stays in onces.\n"
        "- Canadian and financial terms in French, without the English acronym "
        "after them: TFSA is le CELI, RRSP le REER, ETF un FNB, CPI l'IPC, CEO "
        "le PDG, AUM les actifs sous gestion.\n"
        "- An acronym the English script spells letter by letter stays spelled "
        "in FRENCH order: 'A I' is « I A ». Elide before a vowel: « d'un », "
        "« l'I A », never « de un » or « le A I ».\n"
        "- Car models are feminine (« la Model Y », « la Tesla »); say « la NASA » "
        "and never expand it into its English long name.\n"
        "- Never calque an English idiom; say what it means. Known traps: "
        "Black Friday stays « le Black Friday » (« vendredi noir » means a "
        "crash day in French); a factory bay is a « poste » or « atelier », "
        "never « baie »; legacy is « ancien »; a stress test is a « test de "
        "résistance »; 'put money to work' is « investir »; 'I'm Patrick' is "
        "« Ici Patrick »; an agent 'harness' is an « environnement ».\n"
        # Nov 10-23 read + the Dec 8 Tesla Ep688 rehearsal.
        "- Software and firmware versions are read part by part with « point » "
        "between the numbers, never « virgule ».\n"
        "- A decimal is a number after « virgule », never digit by digit: "
        "8,68 is « huit virgule soixante-huit ».\n"
        "- A trillion is « mille milliards »; 0 to 60 mph is « de 0 à 100 km/h ».\n"
        "- Faux amis: commodities are « matières premières » (never "
        "« commodités »); eventually is « finalement » or « à terme » (never "
        "« éventuellement »); stocks are « actions » or « titres », never "
        "« noms »; tax-loss harvesting is « vendre à perte pour réduire "
        "l'impôt »; a free tier is « l'offre gratuite ».\n"
        "- Starship's upper stage is « le vaisseau » and its first stage « le "
        "propulseur », every time; never « le Ship » as a noun.\n"
        "- The same idiom traps as Russian: 'has you covered', 'earns a spot "
        "in your feed', 'is here for you' become what they mean, never a "
        "word-for-word rendering.\n"
        "- A brand that contains 'A I' keeps its own spelling (OpenAI, xAI, "
        "The Age of AI); only the common noun becomes « I A »."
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
    # Whole multi-word names first, so "Tesla Model Y" becomes Tesla +
    # «Модель Игрек» before the single word "Tesla" looks at its neighbour.
    ordered = sorted(items.items(), key=lambda kv: " " not in kv[0])
    for term, spelling in ordered:
        # Dec 8 2026: never inside a longer Latin name. The bare ``\bTesla\b``
        # rewrote outlet and product names the model had rightly kept whole —
        # «Drive Тесла Canada» (10 RU dubs), «Not A Тесла App» (7), and the
        # identity line «Это Тесла Shorts Time» — half-Cyrillic names the
        # voice reads half in each language. A Latin word right before or a
        # capitalised Latin word right after means the term is part of a
        # name; a longer key (e.g. the show name) is listed first in the
        # YAML when that name has its own spelling.
        pattern = re.compile(r"\b" + re.escape(term) + r"\b")
        if " " in term:
            # A multi-word key is a whole name already ("Space X",
            # "Ess Pee See Ex", "Tesla Shorts Time").
            text = pattern.sub(spelling, text)
            continue
        text = pattern.sub(
            lambda m, sp=spelling: m.group(0) if _inside_latin_name(m) else sp,
            text)
    return text


_PREV_LATIN_CAP_RE = re.compile(r"\b[A-Z][A-Za-z]*[ \-]$")
_NEXT_LATIN_CAP_RE = re.compile(r"^[ \-][A-Z][A-Za-z]")


def _inside_latin_name(m: "re.Match") -> bool:
    """True when the match sits inside a longer Latin proper name: a
    capitalised Latin word right before it or right after it («Drive Tesla
    Canada», «Not A Tesla App», «Tesla Shorts Time»). A lowercase French
    word before a ticker («actions TSLA») is not a name."""
    before = m.string[max(0, m.start() - 40):m.start()]
    after = m.string[m.end():m.end() + 3]
    return bool(_PREV_LATIN_CAP_RE.search(before) or _NEXT_LATIN_CAP_RE.match(after))


# ---------------------------------------------------------------------------
# Fixed lines — said the same way every day (Dec 8 2026)
# ---------------------------------------------------------------------------
# The identity line and the AI disclosure are the same English sentence in
# every episode, but the model re-translated them freely each day: across
# Nov 24 - Dec 7 the Russian dubs named Fascinating Frontiers two ways,
# Modern Investing Techniques three, the episode number as an ordinal, a
# cardinal or an «эпизод», and the disclosure nine ways (French: ten). A
# show's name and its disclosure are brand copy, so they are written here.

_EN_IDENTITY_RE = re.compile(
    r"^This is (?P<show>.+?), episode (?P<num>[a-z][a-z \-]*)\.$")

#: The show names a dub says. RU keeps the spelling the dubs already used
#: most (and the language feed titles now use); FR keeps the English brand,
#: as 12 of 14 French FF dubs and every TST/SpaceX dub already did.
DUB_SHOW_NAMES: Dict[str, Dict[str, str]] = {
    "ru": {
        "Tesla Shorts Time": "«Тесла Шортс Тайм»",
        "Space X Daily": "«Спейс-Экс Дейли»",
        "SpaceX Daily": "«Спейс-Экс Дейли»",
        "Fascinating Frontiers": "«Захватывающие рубежи»",
        "Modern Investing Techniques": "«Современные инвестиционные техники»",
        "First Principles Daily": "«Первые принципы»",
        "Models and Agents": "«Модели и агенты»",
        "Environmental Intelligence": "«Экологическая разведка»",
    },
    "fr": {
        "Tesla Shorts Time": "Tesla Shorts Time",
        "Space X Daily": "Space X Daily",
        "SpaceX Daily": "Space X Daily",
        "Fascinating Frontiers": "Fascinating Frontiers",
        "Modern Investing Techniques": "Modern Investing Techniques",
        "First Principles Daily": "First Principles Daily",
        "Models and Agents": "Models and Agents",
        "Environmental Intelligence": "Environmental Intelligence",
    },
}

#: The show names a dub's voice is given sounded out, as a caption writes them
#: (``engine.caption_text.as_read``).
DUB_SHOW_NAMES_ON_SCREEN: Dict[str, str] = {
    "Тесла Шортс Тайм": "Tesla Shorts Time",
    "Спейс-Экс Дейли": "SpaceX Daily",
    "Планеттерриан Дейли": "Planetterrian Daily",
    "Space X Daily": "SpaceX Daily",
}

_EN_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}


def english_words_to_int(words: str) -> Optional[int]:
    """``"six hundred eighty-eight"`` -> 688 (0..9999); None when unsure."""
    tokens = [t for t in re.split(r"[\s\-]+", (words or "").lower().strip())
              if t and t != "and"]
    if not tokens:
        return None
    total, current = 0, 0
    for tok in tokens:
        if tok in _EN_UNITS:
            current += _EN_UNITS[tok]
        elif tok == "hundred" and current:
            current *= 100
        elif tok == "thousand":
            total += (current or 1) * 1000
            current = 0
        else:
            return None
    n = total + current
    return n if 0 <= n <= 9999 else None


_RU_UNITS = ["", "один", "два", "три", "четыре", "пять", "шесть", "семь",
             "восемь", "девять", "десять", "одиннадцать", "двенадцать",
             "тринадцать", "четырнадцать", "пятнадцать", "шестнадцать",
             "семнадцать", "восемнадцать", "девятнадцать"]
_RU_TENS = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят",
            "семьдесят", "восемьдесят", "девяносто"]
_RU_HUNDREDS = ["", "сто", "двести", "триста", "четыреста", "пятьсот",
                "шестьсот", "семьсот", "восемьсот", "девятьсот"]
_RU_ORD_UNITS = ["", "первый", "второй", "третий", "четвёртый", "пятый",
                 "шестой", "седьмой", "восьмой", "девятый", "десятый",
                 "одиннадцатый", "двенадцатый", "тринадцатый", "четырнадцатый",
                 "пятнадцатый", "шестнадцатый", "семнадцатый", "восемнадцатый",
                 "девятнадцатый"]
_RU_ORD_TENS = ["", "", "двадцатый", "тридцатый", "сороковой", "пятидесятый",
                "шестидесятый", "семидесятый", "восьмидесятый", "девяностый"]
_RU_ORD_HUNDREDS = ["", "сотый", "двухсотый", "трёхсотый", "четырёхсотый",
                    "пятисотый", "шестисотый", "семисотый", "восьмисотый",
                    "девятисотый"]
_RU_THOUSANDS = ["", "тысяча", "две тысячи", "три тысячи", "четыре тысячи",
                 "пять тысяч", "шесть тысяч", "семь тысяч", "восемь тысяч",
                 "девять тысяч"]
_RU_ORD_THOUSANDS = ["", "тысячный", "двухтысячный", "трёхтысячный",
                     "четырёхтысячный", "пятитысячный", "шеститысячный",
                     "семитысячный", "восьмитысячный", "девятитысячный"]


def russian_ordinal(n: int) -> str:
    """Masculine nominative ordinal, 1..9999: 688 -> «шестьсот восемьдесят восьмой»."""
    if not 1 <= n <= 9999:
        raise ValueError(n)
    th, rest = divmod(n, 1000)
    h, rest2 = divmod(rest, 100)
    parts = [(th, "th"), (h, "h"), (rest2, "r")]
    words: list = []
    # Every part before the last non-zero one is a cardinal word.
    last = max(i for i, (v, _) in enumerate(parts) if v)
    for i, (v, kind) in enumerate(parts):
        if not v:
            continue
        final = i == last
        if kind == "th":
            words.append(_RU_ORD_THOUSANDS[v] if final else _RU_THOUSANDS[v])
        elif kind == "h":
            words.append(_RU_ORD_HUNDREDS[v] if final else _RU_HUNDREDS[v])
        else:
            if v < 20:
                words.append(_RU_ORD_UNITS[v] if final else _RU_UNITS[v])
            else:
                t, u = divmod(v, 10)
                if u:
                    words.extend([_RU_TENS[t], _RU_ORD_UNITS[u]])
                else:
                    words.append(_RU_ORD_TENS[t])
    return " ".join(words)


_FR_UNITS = ["zéro", "un", "deux", "trois", "quatre", "cinq", "six", "sept",
             "huit", "neuf", "dix", "onze", "douze", "treize", "quatorze",
             "quinze", "seize", "dix-sept", "dix-huit", "dix-neuf"]
_FR_TENS = ["", "", "vingt", "trente", "quarante", "cinquante", "soixante"]


def _fr_below_100(n: int) -> str:
    if n < 20:
        return _FR_UNITS[n]
    t, u = divmod(n, 10)
    if t in (7, 9):  # soixante-dix…, quatre-vingt-dix…
        base = "soixante" if t == 7 else "quatre-vingt"
        if t == 7 and u == 1:
            return "soixante et onze"
        return f"{base}-{_FR_UNITS[10 + u]}"
    if t == 8:
        return "quatre-vingts" if u == 0 else f"quatre-vingt-{_FR_UNITS[u]}"
    if u == 0:
        return _FR_TENS[t]
    if u == 1:
        return f"{_FR_TENS[t]} et un"
    return f"{_FR_TENS[t]}-{_FR_UNITS[u]}"


def french_cardinal(n: int) -> str:
    """Traditional spelling, 0..9999: 688 -> « six cent quatre-vingt-huit »."""
    if not 0 <= n <= 9999:
        raise ValueError(n)
    if n < 100:
        return _fr_below_100(n)
    th, rest = divmod(n, 1000)
    h, r = divmod(rest, 100)
    words: list = []
    if th:
        words.append("mille" if th == 1 else f"{_FR_UNITS[th]} mille")
    if h:
        if h == 1:
            words.append("cent")
        else:
            words.append(f"{_FR_UNITS[h]} cent" + ("s" if r == 0 else ""))
    if r:
        words.append(_fr_below_100(r))
    return " ".join(words)


def _identity_line(lang: str, show_en: str, num: int) -> Optional[str]:
    show = DUB_SHOW_NAMES.get(lang, {}).get(show_en)
    if not show:
        return None
    if lang == "ru":
        return f"Это {show}, выпуск {russian_ordinal(num)}."
    if lang == "fr":
        return f"Ici {show}, épisode {french_cardinal(num)}."
    return None


_DUB_IDENTITY_LINE_RE = {
    "ru": re.compile(r"^\s*(Это|Вы слушаете)\b.*\b(выпуск|эпизод)\b", re.IGNORECASE),
    "fr": re.compile(r"^\s*(Ici|C'est|C’est|Voici|Vous écoutez)\b.*\bépisode\b",
                     re.IGNORECASE),
}

_DUB_DISCLOSURE_LINE_RE = {
    "ru": re.compile(r"(синтез|озвуч|нейросет)", re.IGNORECASE),
    "fr": re.compile(r"synth[eè]se vocale|synthèse de ma voix|voix de synthèse",
                     re.IGNORECASE),
}


def _replace_line(dub_lines: list, en_lines: list, en_index: int,
                  new_line: str, pattern: "re.Pattern", from_end: bool) -> bool:
    """Put *new_line* where the English line *en_index* landed.

    Line-for-line translation keeps the index; when the line count drifted,
    the translated line is found by *pattern* (searching from the end for the
    closing disclosure). Returns False when neither finds it.
    """
    def nonblank(lines):
        return [i for i, ln in enumerate(lines) if ln.strip()]

    # A line much longer than the fixed one also carries other sentences
    # (a joined line); rewriting it would delete them.
    limit = max(int(len(new_line) * 1.6), 120)

    def fits(line: str) -> bool:
        return bool(pattern.search(line)) and len(line.strip()) <= limit

    en_nb, dub_nb = nonblank(en_lines), nonblank(dub_lines)
    if len(en_nb) == len(dub_nb) and en_index in en_nb:
        target = dub_nb[en_nb.index(en_index)]
        if fits(dub_lines[target]):
            dub_lines[target] = new_line
            return True
    order = reversed(dub_nb) if from_end else dub_nb
    for i in order:
        if fits(dub_lines[i]):
            dub_lines[i] = new_line
            return True
    return False


# Dec 8 2026 (Nov 10-23 read: ~30 of 33 RU promo slots): the English
# closing's one ask (engine.closing_tail) points at an English-only sibling
# show or a site page with a spoken English URL path («…точка ком джойн»,
# «эйдж оф эй-ай эплай»). A dub listener cannot use either, so a dub closes
# on the follow ask in its own language instead. Only an ask that names the
# site is replaced; a rating or follow ask is left as translated.
DUB_FOLLOW_ASK: Dict[str, str] = {
    "ru": ("Если выпуск был полезен, подпишитесь в своём подкаст-приложении, "
           "чтобы не пропустить следующий."),
    "fr": ("Si cette émission trouve sa place dans votre journée, abonnez-vous "
           "dans votre application de balados pour ne pas manquer le prochain "
           "épisode."),
}
_SITE_MENTION_RE = re.compile(
    r"nerranetwork|нерранетворк|нерра\s*нетворк", re.IGNORECASE)
_SENTENCE_END_RE = re.compile(r"(?<=[.!?…])\s+|(?<=[.!?…]»)\s+")


def _localize_closing_ask(dub_lines: List[str], en_lines: List[str], lang: str) -> bool:
    if lang not in DUB_FOLLOW_ASK or len(dub_lines) != len(en_lines):
        return False
    start = max(0, len(en_lines) - 6)
    for i in range(len(en_lines) - 1, start - 1, -1):
        en = en_lines[i].strip()
        if en.startswith("This episode used AI voice synthesis"):
            continue
        en_sents = _SENTENCE_END_RE.split(en)
        if not en_sents or not _SITE_MENTION_RE.search(en_sents[-1]):
            continue
        dub_sents = _SENTENCE_END_RE.split(dub_lines[i].strip())
        if not dub_sents or not _SITE_MENTION_RE.search(dub_sents[-1]):
            return False
        dub_sents[-1] = DUB_FOLLOW_ASK[lang]
        dub_lines[i] = " ".join(s for s in dub_sents if s)
        return True
    return False


def localize_fixed_lines(text: str, lang: str, english_script: str) -> str:
    """Write the identity line and the AI disclosure the same way every day.

    Only a line the English script carries is touched, and only when its
    translated counterpart is found; anything unexpected leaves the model's
    line as it was (a dub is never broken to fix its wording).
    """
    if lang not in ("ru", "fr") or not text or not english_script:
        return text
    from engine.brand import DUB_DISCLOSURE

    en_lines = english_script.split("\n")
    dub_lines = text.split("\n")
    changed = False
    for i, ln in enumerate(en_lines[:8]):
        m = _EN_IDENTITY_RE.match(ln.strip())
        if not m:
            continue
        num = english_words_to_int(m.group("num"))
        new = _identity_line(lang, m.group("show").strip(), num) if num else None
        if new and _replace_line(dub_lines, en_lines, i, new,
                                 _DUB_IDENTITY_LINE_RE[lang], from_end=False):
            changed = True
        break
    if _localize_closing_ask(dub_lines, en_lines, lang):
        changed = True
    for i in range(len(en_lines) - 1, -1, -1):
        if en_lines[i].strip().startswith("This episode used AI voice synthesis of my voice"):
            new = DUB_DISCLOSURE[lang]["spoken"]
            if _replace_line(dub_lines, en_lines, i, new,
                             _DUB_DISCLOSURE_LINE_RE[lang], from_end=True):
                changed = True
            break
    return "\n".join(dub_lines) if changed else text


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
        **_effort_kwargs(_CALL_EFFORT.get()),
    )
    _keep_usage(_meta, model)
    return (text or "").strip()


#: Reasoning effort of the TITLE calls (a translated title and description,
#: a Short's headline): ``low`` since the Dec 30 2026 rehearsal. On SpaceX
#: Ep207 and Fascinating Frontiers Ep298 the Russian and French titles read as
#: well as the shipped ones for a fifth of the cost (1 to 2 cents a dub
#: against 7 to 9) in a tenth of the time.
TITLE_EFFORT = "low"

#: Reasoning effort of the SPOKEN track: none is sent, the model's own
#: default. The same rehearsal read ``low`` line by line beside what shipped
#: and found errors a listener hears, most of them in French: a misspelt word,
#: a wrong gender, a word's wrong sense, English institution names left in
#: place, and paragraph breaks lost on three tracks of four (which makes
#: ``_localize_closing_ask`` skip, so the dub recommends an English show).
#: ``medium`` kept the breaks and saved under half. Do not lower this without
#: a rehearsal read by someone who reads the language.
SCRIPT_EFFORT = ""

#: A REHEARSAL sets this to try every translation call at one effort
#: (``low`` / ``medium`` / ``high``) or with none sent (``none``). Unset, each
#: call uses its own setting above.
EFFORT_ENV = "NERRA_TRANSLATION_REASONING_EFFORT"

_EFFORTS = ("low", "medium", "high")

# The setting of the call being made. A context variable and not an argument
# of ``_generate``, whose three-argument shape callers and tests rely on.
_CALL_EFFORT: "contextvars.ContextVar[str]" = contextvars.ContextVar(
    "translation_call_effort", default=SCRIPT_EFFORT)


@contextlib.contextmanager
def _at_effort(effort: str):
    token = _CALL_EFFORT.set(effort)
    try:
        yield
    finally:
        _CALL_EFFORT.reset(token)


def _effort_kwargs(shipped: str = "") -> Dict[str, str]:
    """``reasoning_effort`` for a translation call, or nothing.

    Dec 30 2026: xAI's own books showed translation thinking for about
    300,000 tokens a day to write about 60,000 (four fifths of what these
    calls cost). *shipped* is the call's own setting; a rehearsal
    (``scripts/rehearse_translation.py --efforts``) overrides it for one
    process through ``EFFORT_ENV``.
    """
    asked = (os.getenv(EFFORT_ENV) or "").strip().lower()
    if asked == "none":
        return {}
    effort = asked if asked in _EFFORTS else (shipped or "").strip().lower()
    return {"reasoning_effort": effort} if effort in _EFFORTS else {}


# What this process's translation calls were billed, until the caller that
# owns a credit file takes it. Dec 30 2026: the reply's usage was thrown away
# here and a track's text was recorded by a formula (characters / 4 at list
# price, no reasoning). xAI's own books showed the real figure at about
# fifteen times that, most of it reasoning: about $2 a day recorded nowhere.
_USAGE: List[dict] = []


def _keep_usage(meta: object, model: str) -> None:
    try:
        usage = meta.get("usage") if isinstance(meta, dict) else None
        if isinstance(usage, dict) and usage:
            _USAGE.append({"model": str(meta.get("model") or model), "usage": dict(usage)})
    except Exception:  # noqa: BLE001 - accounting never breaks a translation
        pass


def drain_usage() -> List[dict]:
    """The ``_call_grok`` metas (``model`` + ``usage``) of every translation
    call since the last drain, for ``engine.tracking.record_llm_usage_from_meta``.
    Taking them empties the list, so a call is recorded once."""
    taken = list(_USAGE)
    _USAGE.clear()
    return taken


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


def _line_count_drift(text: str, english_script: str) -> Optional[Tuple[int, int]]:
    """``(english, translated)`` non-blank line counts when they differ."""
    def count(s: str) -> int:
        return sum(1 for ln in (s or "").split("\n") if ln.strip())

    en, dub = count(english_script), count(text)
    return (en, dub) if en and dub != en else None


def _warn_on_line_count_drift(text: str, lang: str, english_script: str) -> None:
    """Log when the translation does not keep the English lines one for one.

    The dub hook Short finds the map by line POSITION
    (``engine.short_furniture.dub_map_line_range``); a split or joined line
    makes it refuse, and that Short ships with the map (Tesla Ep679 RU,
    Nov 28 2026). Never a failure: the track itself is still good.
    """
    drift = _line_count_drift(text, english_script)
    if drift:
        logger.warning(
            "Translation %s changed the line count (%d English, %d translated); "
            "the dub hook Short will keep its map", lang, drift[0], drift[1])


def _line_count_correction(lang: str, drift: Tuple[int, int]) -> str:
    name = language_name(lang)
    return (
        f"\n\nCORRECTION — your previous attempt had {drift[1]} lines where the "
        f"English script has {drift[0]}. Re-translate the ENTIRE script into "
        f"{name} keeping EXACTLY one translated line for each English line, in "
        f"the same order: never split a line, never join two. Output only the "
        f"translated script."
    )


def _finish_translation(text: str, lang: str, english_script: str) -> str:
    """Overrides, then the fixed identity and disclosure lines."""
    return localize_fixed_lines(apply_overrides(text, lang), lang, english_script)


def translate_script(
    english_script: str,
    lang: str,
    *,
    model: str = _TRANSLATION_MODEL,
    max_tokens: int = 16000,
) -> str:
    """Localize a full English episode script into *lang* for spoken delivery.

    Returns the translated script (overrides enforced, the identity line and
    the AI disclosure written by :func:`localize_fixed_lines`). Raises if
    *lang* is unsupported or the script is empty.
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
    #
    # Dec 8 2026: a line-count drift also earns the second attempt (FPD Ep178
    # FR went 23 -> 45 lines, one sentence per line), but it is never a
    # failure: the first good translation is kept when the retry drifts too
    # or fails validation, as before.
    last_err: Optional[Exception] = None
    drifted: Optional[str] = None
    correction = ""
    for attempt in range(2):
        p = prompt if attempt == 0 else prompt + correction
        with _at_effort(SCRIPT_EFFORT):
            text = _generate(p, model, max_tokens)
        try:
            text = validate_translation(text, lang, english_script)
        except TranslationError as exc:
            last_err = exc
            correction = _retry_correction(lang)
            logger.warning("Translation validation failed for %s (attempt %d/2): %s",
                           lang, attempt + 1, exc)
            continue
        drift = _line_count_drift(text, english_script)
        if drift and attempt == 0:
            _warn_on_line_count_drift(text, lang, english_script)
            drifted = text
            correction = _line_count_correction(lang, drift)
            continue
        _warn_on_line_count_drift(text, lang, english_script)
        if drift and drifted is not None:
            # Both drifted: keep the one closer to the English line count
            # (the first on a tie).
            first = _line_count_drift(drifted, english_script) or (0, 0)
            if abs(first[1] - first[0]) <= abs(drift[1] - drift[0]):
                text = drifted
        return _finish_translation(text, lang, english_script)
    if drifted is not None:
        return _finish_translation(drifted, lang, english_script)
    assert last_err is not None
    raise last_err


def headline_from_excerpt(
    excerpt: str,
    lang: str,
    *,
    max_chars: int = 70,
    model: str = _TRANSLATION_MODEL,
    written: str = "",
    strangers: Sequence[str] = (),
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
    # Dec 26 2026: *written* is the script the moment was read from. The
    # excerpt is a machine's hearing of it, wrong on names and long numbers.
    source_note = (
        f"The same moment in the written {name} script, which is RIGHT "
        "wherever the two differ on a name or a number (it spells numbers "
        "and acronyms out for the voice; write numbers in digits and "
        f"acronyms and brands in their usual letters):\n\n\"{written}\"\n\n"
    ) if written else ""
    if strangers:
        source_note += (
            f"An earlier headline said {', '.join(strangers)}, which the "
            "written script never says: the machine misheard it. Name people, "
            "places and products only as the written script does, or leave "
            "them out.\n\n")
    prompt = (
        f"This is an excerpt from a {name} podcast transcript; it may begin "
        f"mid-sentence:\n\n\"{excerpt[:400]}\"\n\n{source_note}"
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
        with _at_effort(TITLE_EFFORT):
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
        # Dec 8 2026: the excerpt is the dub's own Whisper transcript, so the
        # headline inherits its spellings — «Грог Билд», «Старлинг»,
        # «Норthrop Grumman» shipped on @NerraRU in two weeks. Known garbles
        # are restored; a word written in two alphabets is refused (the
        # caller keeps its clause-trim path).
        raw = restore_brand_names(raw)
        if _MIXED_SCRIPT_WORD_RE.search(raw):
            return ""
        return raw
    except Exception as exc:  # noqa: BLE001 — headline is best-effort
        logger.warning("headline_from_excerpt (%s) failed: %s", lang, exc)
        return ""


_EN_EP_PREFIX_RE = re.compile(r"^\s*Ep(?:isode)?\.?\s*(\d+)\s*[:：.\-—]\s*", re.IGNORECASE)

#: How each language writes an episode number in front of a title. RU and FR
#: are the forms the majority of shipped feed titles already used.
_EP_PREFIX_LOCAL = {"ru": "Эп. {n}: ", "fr": "Ép. {n} : ", "es": "Ep. {n}: ",
                    "zh": "第{n}集：", "en": "Ep {n}: "}

#: The translated title is asked to fit here so the feed's 100-character
#: clip (``engine.titles.PODCAST_EPISODE_TITLE_MAX``) rarely has to cut it:
#: 35% of the window's language-feed titles ended on "…" mid-phrase.
_TRANSLATED_TITLE_BUDGET = 85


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
    # Dec 8 2026: the "Ep N:" prefix is not text to translate. Sent through
    # the model it came back as "Ep" on ~40% of Russian titles and «Эп.» on
    # the rest, in the same feed; it is stripped here and written in the
    # language's own form after the call.
    m_ep = _EN_EP_PREFIX_RE.match(title)
    ep_num = m_ep.group(1) if m_ep else ""
    body = title[m_ep.end():].strip() if m_ep else title
    prompt = (
        f"Translate this podcast episode title and description into {name} "
        f"(BCP-47 {lang}). Natural and idiomatic for a listing/search page; "
        "keep proper nouns, brand names and tickers (Tesla, SpaceX, TSLA…) "
        "intact. The title must stay under "
        f"{_TRANSLATED_TITLE_BUDGET} characters: shorten the wording rather "
        "than cut it off. Return ONLY a JSON object with keys \"title\" and "
        "\"description\", no other text.\n\n"
        f"TITLE: {body}\n"
        f"DESCRIPTION: {description}\n"
    )
    try:
        with _at_effort(TITLE_EFFORT):
            raw = _generate(prompt, model, 1200)
        # Tolerate a ```json fence around the object.
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        obj = json.loads(m.group(0) if m else raw)
        t = str(obj.get("title") or body).strip()
        d = str(obj.get("description") or description).strip()
        if ep_num:
            t = _EP_PREFIX_LOCAL.get(lang, "Ep {n}: ").format(n=ep_num) + t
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
    # Dec 8 2026: Cyrillic garbles from the dub transcripts (window Short
    # titles via headline_from_excerpt), all in shipped @NerraRU titles.
    (re.compile(r"\b[Гг]р[оа]г\b"), "Grok"),
    (re.compile(r"\b[Сс]тарлинг\b"), "Starlink"),
    (re.compile(r"\b[Кк]юрсор\b"), "Cursor"),
    (re.compile(r"\bСпейс[\s-]?[Ээ]кс\b"), "SpaceX"),
    (re.compile(r"\bБИД\b"), "BYD"),   # so sounded for the voice; in a title, Dec 28 2026
    (re.compile(r"\bCloud Fable\b"), "Claude Fable"),
    (re.compile(r"\bGlobal ?Star\b"), "Globalstar"),
]


#: A word with both Latin and Cyrillic letters («Норthrop») — never a real
#: spelling in a title.
_MIXED_SCRIPT_WORD_RE = re.compile(
    r"\b(?=\w*[A-Za-z])(?=\w*[А-Яа-яЁё])\w+\b")


def restore_brand_names(text: str) -> str:
    """Repair known brand-name garbles in translated metadata."""
    if not text:
        return text
    for pat, repl in _BRAND_RESTORES:
        text = pat.sub(repl, text)
    return text
