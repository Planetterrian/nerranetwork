"""
Shared pronunciation module for all podcasts.

Provides comprehensive text-to-speech preparation including:
  - Text cleanup (emojis, markdown, URLs, unicode decorations)
  - Number/currency/date/time expansion to spoken words
  - Acronym and abbreviation handling
  - Unit abbreviation expansion
  - Proper name pronunciation guides
  - Roman numeral conversion

Usage:
    from assets.pronunciation import prepare_text_for_tts

    # Simple usage (applies all fixes):
    tts_ready = prepare_text_for_tts(text)

    # Per-show overrides:
    tts_ready = prepare_text_for_tts(text, extra_acronyms={"DLT": "D L T"})
"""

import re
from typing import Dict, Optional

# Import shared number_to_words from engine
from engine.utils import number_to_words


# ========================== TEXT CLEANUP ==========================

def strip_emojis(text: str) -> str:
    """Remove emoji characters that TTS engines may try to describe or garble."""
    # Unicode emoji ranges (comprehensive)
    emoji_pattern = re.compile(
        "["
        "\U0001F600-\U0001F64F"  # emoticons
        "\U0001F300-\U0001F5FF"  # symbols & pictographs
        "\U0001F680-\U0001F6FF"  # transport & map
        "\U0001F1E0-\U0001F1FF"  # flags
        "\U00002702-\U000027B0"  # dingbats
        # Enclosed characters. Until Oct 1 2026 this one range read
        # U+24C2..U+1F251 — which spans Hangul, every CJK block, kana and
        # Yi — so any non-Latin publisher name was silently deleted from
        # the spoken text: Tesla Ep622 aired "  reported the patent suit
        # exposure…" for 디지털투데이. The four real enclosed blocks only:
        "\U00002460-\U000024FF"  # enclosed alphanumerics
        "\U00003200-\U000032FF"  # enclosed CJK letters and months
        "\U0001F100-\U0001F1FF"  # enclosed alphanumeric supplement
        "\U0001F200-\U0001F251"  # enclosed ideographic supplement
        "\U000025A0-\U000025FF"  # geometric shapes (▲ ▼ ■ — the old range covered them)
        "\U00002B00-\U00002BFF"  # misc symbols and arrows (⬆ ⭐)
        "\U00002190-\U000021FF"  # arrows (→ ↑)
        "\U0001F900-\U0001F9FF"  # supplemental symbols
        "\U0001FA00-\U0001FA6F"  # chess symbols
        "\U0001FA70-\U0001FAFF"  # symbols extended-A
        "\U00002600-\U000026FF"  # misc symbols
        "\U0000FE00-\U0000FE0F"  # variation selectors
        "\U0000200D"             # zero width joiner
        "\U000020E3"             # combining enclosing keycap
        "\U0000FE0F"             # variation selector-16
        "\U000E0020-\U000E007F"  # tags
        "]+",
        flags=re.UNICODE,
    )
    text = emoji_pattern.sub("", text)
    # Clean up keycap sequences like 1️⃣ (digit + VS16 + combining keycap)
    text = re.sub(r"(\d)\uFE0F?\u20E3", r"\1", text)
    return text


def strip_markdown(text: str) -> str:
    """Remove markdown formatting that TTS would read literally."""
    # Remove bold markers: **text** -> text
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    # Remove italic markers: *text* -> text (but not bullet points)
    text = re.sub(r"(?<!\n)\*(?!\s)(.+?)(?<!\s)\*", r"\1", text)
    # Remove heading markers: ### Heading -> Heading
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    # Remove horizontal rules (unicode box-drawing and dashes)
    text = re.sub(r"[━─]{3,}", "", text)
    text = re.sub(r"^-{3,}$", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\*{3,}$", "", text, flags=re.MULTILINE)
    return text


def strip_urls(text: str) -> str:
    """Remove or replace URLs that TTS would spell out character-by-character."""
    # Remove "Source: URL" lines entirely
    text = re.sub(r"(?i)source/?(?:post)?:\s*https?://\S+", "", text)
    # Remove standalone URLs on their own line
    text = re.sub(r"^\s*https?://\S+\s*$", "", text, flags=re.MULTILINE)
    # Replace inline URLs with empty string (the surrounding context should suffice)
    text = re.sub(r"https?://\S+", "", text)
    # Replace bare domain names (no protocol) with spoken form so TTS
    # doesn't mangle them via acronym expansion (e.g. "chat.openai.com"
    # would otherwise become "chat.Open A I.com").
    #
    # The PATH is handled here too, in the same pass. It has to be: this
    # rewrite turns ".com" into " dot com", and any later attempt to
    # recognise the URL then fails to match, because the thing it is
    # looking for no longer looks like a domain. That is exactly how the
    # first version of this fix (engine.tts._speech_safe_urls, PR #913)
    # ended up dead in production — it passed its unit tests on a raw URL
    # and never fired on the real pipeline, where this function runs
    # first. Verified against live Grok TTS on 2026-07-30.
    #
    # Grok TTS speaks a hyphen in a path as the WORD "hyphen":
    # "nerranetwork.com/start-here" aired as "slash start hyphen here".
    # Hyphens, slashes and underscores are pauses in speech, not words.
    def _spoken_domain(m: re.Match) -> str:
        host = m.group("host").replace(".", " dot ")
        path = m.group("path") or ""
        if not path:
            return host
        path = re.sub(r"\.(?:html?|php|aspx?)$", "", path.lstrip("/"),
                      flags=re.IGNORECASE)
        return f"{host} {re.sub(r'[/_.-]+', ' ', path)}".rstrip()

    # The trailing \b after the TLD is load-bearing: without it ".net"
    # matches as a prefix inside ".netlify.app" (MAB ships those demo
    # links regularly — 10 committed occurrences) and the URL is
    # half-converted ("snake-awakening dot netlify.app"). \b still sits
    # before both a path "/" and a sentence-final "." (non-word chars),
    # so the promo-URL path handling is unaffected; it only blocks
    # letter-continuation. Dropped by the 2026-07-30 rewrite, restored.
    text = re.sub(
        r"\b(?P<host>\w+(?:\.\w+)*\.(?:com|org|net|io|ai|co|dev))\b"
        r"(?P<path>/[A-Za-z0-9\-_/]+(?:\.[A-Za-z0-9\-_/]+)*)?",
        _spoken_domain,
        text,
    )
    return text


def strip_unicode_decorations(text: str) -> str:
    """Remove decorative unicode characters that confuse TTS."""
    # Zero-width characters
    text = re.sub(r"[\u200B-\u200F\u2028-\u202F\u2060\uFEFF]", "", text)
    # Box-drawing characters
    text = re.sub(r"[\u2500-\u257F]+", "", text)
    return text


def clean_social_handles(text: str) -> str:
    """Convert @handles to spoken form."""
    # "@teslashortstime" -> "at tesla shorts time"
    def _expand_handle(m: re.Match) -> str:
        handle = m.group(1)
        # Insert spaces before uppercase letters in camelCase handles
        spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", handle)
        # Split known compound words
        for compound, expanded in _HANDLE_EXPANSIONS.items():
            spaced = re.sub(re.escape(compound), expanded, spaced, flags=re.IGNORECASE)
        return f"at {spaced}"

    text = re.sub(r"@(\w+)", _expand_handle, text)
    return text

_HANDLE_EXPANSIONS: Dict[str, str] = {
    "teslashortstime": "tesla shorts time",
    "omniviewnews": "omni view news",
    # @planetterrian X handle — same pronunciation as the show name
    # (see WORD_PRONUNCIATIONS below). Tail is "uhn" not "un" because
    # "UN" is in COMMON_ACRONYMS and gets re-substituted to "U N" by
    # the case-insensitive acronym pass that runs after handle
    # expansion — "uhn" reads identically as the schwa /ən/ but
    # doesn't trigger the acronym match.
    "planetterrian": "plan it tair ee uhn",
}


def clean_text_for_tts(text: str) -> str:
    """Apply all text cleanup steps in the correct order."""
    text = strip_emojis(text)
    text = strip_markdown(text)
    text = strip_urls(text)
    text = strip_unicode_decorations(text)
    text = clean_social_handles(text)
    # Collapse multiple blank lines / excessive whitespace
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"  +", " ", text)
    return text.strip()


# ========================== SHARED PRONUNCIATION DICTIONARIES ==========================

# Common acronyms that should be spelled letter-by-letter.
# Order matters: longer/more specific entries must come first to prevent
# partial matches (e.g. "EVs" before "EV").
COMMON_ACRONYMS: Dict[str, str] = {
    # --- AI and ML ---
    "OpenAI's": "Open A I's",
    "OpenAI": "Open A I",
    "GenAI": "Gen A I",
    "xAI's": "ex A I's",
    "xAI": "ex A I",
    # Nov 3 2026: the marine transponder (Offshore North Ep010 aired "A I's").
    "AIS": "A I S",
    "AIs": "A I's",
    "AI's": "A I's",
    "AI": "A I",
    "ML": "M L",
    "LLM": "L L M",
    "LLMs": "L L M's",
    "GPT": "G P T",
    "AGI": "A G I",
    "NLP": "N L P",
    "RAG": "rag",
    "LoRA": "Laura",
    "RLHF": "R L H F",
    # ``CUDA`` ("koo-dah") removed 2026-06-25: engine.utils.fix_phonetic_garbles
    # reverts "koo-dah" → "CUDA" right after this layer runs (run_show.py:2284),
    # so Grok already received the canonical "CUDA" — a dead round-trip. The
    # garble map still catches an LLM that writes "koo-dah" itself.
    "TPU": "T P U",
    "MCP": "M C P",
    "VLMs": "V L M's",
    "VLM": "V L M",
    "GPQA": "G P Q A",
    "MMLU": "M M L U",
    "NDCG": "N D C G",
    "MRR": "M R R",
    "TF-IDF": "T F I D F",

    # --- Space agencies and missions ---
    # ``NASA`` ("nassa") removed 2026-06-25: the garble layer reverts
    # "nassa" → "NASA" right after this map (dead round-trip — Grok already got
    # the canonical "NASA"). The garble map still catches an LLM-written "nassa".
    "SpaceX": "Space X",
    "ESA": "E S A",
    "ISS": "I S S",
    "JWST": "J W S T",
    "HST": "H S T",
    "SLS": "S L S",
    "ULA": "U L A",
    "LRO": "L R O",
    "LEO": "L E O",
    "GEO": "G E O",
    # Word-acronym guides JAXA/OSIRIS-REx/LOFAR/ESCAPADE moved 2026-06-25 to
    # shows/pronunciation_map.yaml (audio-only) so "jacksa"/"escape-ade" stop
    # leaking into the transcript. DART + PSYCHE stay here: they're in
    # _CASE_SENSITIVE_ACRONYMS (the lowercase words "dart"/"psyche" must not be
    # respelled), which the case-insensitive YAML layer can't express.
    "DART": "dart",  # phonetic guide — word-acronym (case-sensitive)
    "PSYCHE": "Sy-key",  # case-sensitive
    "ALMA": "alma",

    # --- Biology and health ---
    "DNA": "D N A",
    "RNA": "R N A",
    "RNAi": "R N A i",
    # CRISPR / CRISPR-Cas9 ("crisper") moved 2026-06-25 to
    # shows/pronunciation_map.yaml (audio-only) — "crisper" was leaking.
    "mRNA": "messenger R N A",
    "FDA": "F D A",
    "NIH": "N I H",
    "WHO": "W H O",
    "CDC": "C D C",
    "EMA": "E M A",

    # --- Tesla and EVs ---
    "TSLA": "T S L A",
    "FSD": "F S D",
    "HW3": "H W three",
    "HW4": "H W four",
    "AI5": "A I five",
    "AI6": "A I six",
    "4680": "forty-six eighty",
    "EVs": "E Vs",
    "EV": "E V",
    "BEVs": "B E Vs",
    "BEV": "B E V",
    "PHEVs": "P H E Vs",
    "PHEV": "P H E V",
    "ICE": "I C E",
    "NHTSA": "N H T S A",
    "OTA": "O T A",
    "LFP": "L F P",
    "V2G": "V two G",
    "V2H": "V two H",
    "V2L": "V two L",
    "EPA": "E P A",
    "WLTP": "W L T P",
    "NEDC": "N E D C",
    "MPGe": "M P G e",
    "S3XY": "S three X Y",

    # --- Tech / Business ---
    "CEO": "C E O",
    "CFO": "C F O",
    "CTO": "C T O",
    "COO": "C O O",
    "IPO": "I P O",
    "API": "A P I",
    "APIs": "A P I's",
    "SDK": "S D K",
    "SDKs": "S D K's",
    "IoT": "I o T",
    "LED": "L E D",
    "LEDs": "L E D's",
    "DLT": "D L T",
    "DM": "D M",
    "PR": "P R",
    "R&D": "R and D",
    "Q&A": "Q and A",
    "SEC": "S E C",
    "NYSE": "N Y S E",
    "ETF": "E T F",
    "ETFs": "E T F's",
    "ESG": "E S G",
    "GDP": "G D P",
    "CPI": "C P I",

    # --- Financial / Markets ---
    "P/E": "P to E",
    "EPS": "E P S",
    # EBITDA ("ee-bit-dah") moved 2026-06-25 to shows/pronunciation_map.yaml.
    "ROI": "R O I",
    "ROE": "R O E",
    "YoY": "year over year",
    "MoM": "month over month",
    "QoQ": "quarter over quarter",
    "ATH": "all-time high",
    "FOMO": "fear of missing out",
    "DCA": "D C A",
    "AUM": "A U M",
    "M&A": "M and A",
    # SPACs/SPAC ("spacks"/"spack") and GAAP ("gaap") moved 2026-06-25 to
    # shows/pronunciation_map.yaml (audio-only) — the lowercase forms leaked.
    "TTM": "T T M",
    "DCF": "D C F",

    # --- Scientific / Environmental ---
    "USSF": "U S S F",
    # PROTAC ("pro-tack"), ARPA-H ("arpa H") and CEPA ("see-pa") moved
    # 2026-06-25 to shows/pronunciation_map.yaml (audio-only).
    "CAGR": "C A G R",
    "CCME": "C C M E",
    "SVE": "S V E",
    "PFAS": "P fas",
    "CSR": "C S R",
    "PD-1": "P D one",
    "PD-L1": "P D L one",

    # --- Government / Regulatory ---
    "FAA": "F A A",
    "FCC": "F C C",
    "DOE": "D O E",
    "DOJ": "D O J",
    "DOT": "D O T",
    "EU": "E U",
    "UK": "U K",
    "US": "U S",
    "USA": "U S A",
    "UN": "U N",
    # ``NATO`` ("nay-toe") removed 2026-06-25: the garble layer reverts
    # "nay-toe" → "NATO" right after this map (dead round-trip). Garble map
    # still catches an LLM-written "nay-toe".
    # ``OPEC`` ("oh-peck") moved 2026-06-25 to shows/pronunciation_map.yaml.

    # --- Vehicle / Manufacturing ---
    "VIN": "V I N",
    "QHD": "Q H D",

    # --- Misc tech ---
    "GPU": "G P U",
    "GPUs": "G P U's",
    "USB": "U S B",
    "HDMI": "H D M I",
    "WiFi": "Wi-Fi",
    "GPS": "G P S",
    "VPN": "V P N",
    "AR": "A R",
    "VR": "V R",
    "XR": "X R",
    "5G": "five G",
    "6G": "six G",
    "4G": "four G",
    "LTE": "L T E",
    "SaaS": "sass",  # lowercase word-form — code must not letter-split
    "PaaS": "pass",  # lowercase word-form
    "IaaS": "eye-as",  # has hyphen — handled correctly
}


# Proper names and terms that TTS commonly mispronounces
WORD_PRONUNCIATIONS: Dict[str, str] = {
    # --- Network / brand names ---
    # "Nerra" / "Nerra Network" respellings moved to
    # shows/pronunciation_map.yaml (audio-only) on 2026-06-24. This layer leaks
    # into the saved _tts.txt → blog/RSS transcript, so the respelling was
    # showing up as written text; the YAML map applies at synthesis time only,
    # keeping the transcript on the clean brand while normalizing every spoken
    # form ("Nerra Network", the "nerranetwork" URL compound, the YouTube
    # handle) to one pronunciation. See that file for the entries.

    # --- Show names ---
    # ``Planetterrian`` respelling removed (May 11 2026). Two prior
    # attempts both failed in production audio:
    #
    #   * ``Planet-terry-an`` (legacy) — hyphens parsed as word breaks;
    #     Grok inserted "Terry" the personal name in the middle.
    #   * ``plan it TAIR ee uhn`` (PR #355) — Grok read the 5 tokens
    #     as 5 separate stressed words. Whisper transcribed the audio
    #     as "Planet Terra EE and" / "Planet Tier TIA or EUN" —
    #     inconsistent across one episode and clearly not a smooth
    #     5-syllable word.
    #
    # Without a listen-tested working respelling, the safer state is
    # no override here. Grok handles the raw "Planetterrian" however
    # it does, but the saved transcript / blog text show the canonical
    # spelling instead of garbled respellings. Next attempt should be
    # made via ``shows/pronunciation_map.yaml`` (TTS-call time) not
    # this dict (script-save time), so a wrong respelling doesn't leak
    # into reader-facing text.

    # --- Tesla product names ---
    # Hyphenated respellings (Cybertruck → "Cyber-truck", Robotaxi →
    # "Robo-taxi", Gigafactory → "Giga-factory", Supercharger, Autopilot,
    # Megapack, Powerwall, gigacasting, …) removed 2026-06-25. They are common
    # English compounds the Grok custom voice says natively, and because this
    # layer leaks into the saved _tts.txt → blog/RSS, the hyphenated forms were
    # shipping verbatim in published transcripts ("Cyber-truck", "Robo-taxi").
    # Per landmine #17 this changes shipped audio → A/B-listened before merge.
    # If a specific compound ever regresses on the voice, re-add it to
    # shows/pronunciation_map.yaml (audio-only) — NOT here — so the respelling
    # never re-enters the transcript.

    # --- Tesla model names ---
    # ``Model 3`` / ``Model Y`` respellings MOVED to
    # shows/pronunciation_map.yaml on 2026-07-01 (audio-only). Running here at
    # script-save time leaked "Model Three" / "Model Why" into the saved
    # _tts.txt -> blog/RSS transcript (blog/tesla/ep528.html shipped
    # "Model Why" x9 — the same leak class as "Mee-stral" / "I G Metall").
    # The audio is byte-for-byte unchanged: Grok still receives the respelling
    # at synthesis time; only the published text now reads the real product
    # names.

    # --- Organizations / unions ---
    # ``IG Metall`` / ``IF Metall`` letter-prefix respellings MOVED to
    # shows/pronunciation_map.yaml on 2026-06-25 (audio-only) so "I G Metall"
    # stops leaking into the saved transcript; the audio is unchanged.

    # --- Company / brand names ---
    # Foreign / hard-to-say brand, mission and person names that used to live
    # here were MOVED to shows/pronunciation_map.yaml on 2026-06-25. That layer
    # is applied at synthesis time only, so the audio is byte-for-byte identical
    # (Grok still receives the respelling) while the saved _tts.txt / blog / RSS
    # now read the canonical spelling instead of "Mee-stral" / "Kah-see-nee" /
    # "Mee-lay" etc. Moved: Mistral, AstraZeneca, Alnylam, Roscosmos, Hachette,
    # SoFi, NOIRLab, Afeela, DSPy, HarmfulQA, TheoremQA, VideoQA, MedQuAD,
    # Cassini, Oberth, Karpathy, Milei, Zelensky(+yy/yj), Altman, Amodei.
    #
    # ``NVIDIA`` -> "En-vidia" REMOVED 2026-08-27: it was a dead round-trip
    # after all — engine.utils.fix_phonetic_garbles reverts "en-vidia" ->
    # "Nvidia" (case-insensitively) before the script is saved, so TTS never
    # received the guide and the voice shipped "navidia" / "in video" on air
    # (MIT Ep083/110/132, M&A Ep091, OV Ep117 Whisper transcripts). The guide
    # now lives in shows/pronunciation_map.yaml (audio-only, applied at
    # synthesis AFTER the garble repair, case-insensitive so it covers
    # NVIDIA / Nvidia / nvidia). ``Lifespan.io`` stays (strip_urls
    # rewrites the .io domain before this map runs, so it needs the script-save
    # layer).
    #
    # English-compound brand names (CleanTechnica, BrewDog, LangChain, PyTorch,
    # DeepSeek, MiniMax, TradingView, JailbreakBench, GeoChallenge) had their
    # space-insertion respellings removed 2026-06-25: the Grok custom voice
    # reads the camelCase compounds natively, and the split forms ("Deep Seek",
    # "Lang Chain") were leaking into the transcript. Per landmine #17 this
    # changes shipped audio → A/B-listened. If one regresses, re-add it to
    # shows/pronunciation_map.yaml (audio-only), not here.
    "Lifespan.io": "Life-span dot i o",

    # --- Scientific names ---
    # ``Cassini`` / ``Oberth`` MOVED to shows/pronunciation_map.yaml on
    # 2026-06-25 (audio-only). The plain-English science words that used to be
    # here (xenotransplantation, inflammaging, epigenetic[s]) had their hyphen
    # respellings removed 2026-06-25 — the Grok voice says them natively and the
    # respellings ("epi-genetic", "zeno-transplantation") were leaking into the
    # transcript. A/B-listened (landmine #17).

    # ``tissue`` / ``neurodegenerative`` and related respellings used to
    # live here (PR #355). Operator caught (May 11 2026 daily review)
    # that ``assets.pronunciation.prepare_text_for_tts`` runs at the
    # script-save boundary, so the respellings were leaking into the
    # saved ``_tts.txt`` — readers (and the daily review AI) saw
    # "newro-de-JEN-er-uh-tiv" instead of "neurodegenerative". Moved
    # to ``shows/pronunciation_map.yaml`` which is applied at TTS-call
    # time inside ``engine.tts.prepare_text_for_tts`` — saved text is
    # untouched, only the audio reflects the override.

    # --- AI model names ---
    # ``Qwen`` ("Chwen") and ``Llama`` ("Lah-mah") respellings removed
    # 2026-06-25 — both are reverted by the garble-repair layer immediately
    # after this map runs (dead round-trips).

    # --- People ---
    # All person-name respellings (Karpathy, Milei, Zelensky(+yy/yj), Altman,
    # Amodei) MOVED to shows/pronunciation_map.yaml on 2026-06-25 (audio-only)
    # — same audio, clean transcript.

    # Note: Common words like "who", "ice", "us", "led", "dot" are now
    # protected by case-sensitive acronym matching (_CASE_SENSITIVE_ACRONYMS)
    # rather than identity entries here.
}


# Unit abbreviations to expand for natural speech
UNIT_ABBREVIATIONS: Dict[str, str] = {
    "km": "kilometers",
    "mi": "miles",
    "kg": "kilograms",
    "lb": "pounds",
    "lbs": "pounds",
    "ft": "feet",
    "m": "meters",
    "cm": "centimeters",
    "mm": "millimeters",
    "nm": "nanometers",
    "kW": "kilowatts",
    "kWh": "kilowatt hours",
    "MW": "megawatts",
    "MWh": "megawatt hours",
    "GW": "gigawatts",
    "GWh": "gigawatt hours",
    "GHz": "gigahertz",
    "MHz": "megahertz",
    "Hz": "hertz",
    "mph": "miles per hour",
    "kph": "kilometers per hour",
    "mpg": "miles per gallon",
    "psi": "P S I",
    "dB": "decibels",
}

# Timezone abbreviations to expand
TIMEZONE_EXPANSIONS: Dict[str, str] = {
    "PST": "Pacific Standard Time",
    "PDT": "Pacific Daylight Time",
    "EST": "Eastern Standard Time",
    "EDT": "Eastern Daylight Time",
    "CST": "Central Standard Time",
    "CDT": "Central Daylight Time",
    "MST": "Mountain Standard Time",
    "MDT": "Mountain Daylight Time",
    "UTC": "U T C",
    "GMT": "Greenwich Mean Time",
    "BST": "British Summer Time",
    "CET": "Central European Time",
    "CEST": "Central European Summer Time",
    "JST": "Japan Standard Time",
    "AEST": "Australian Eastern Standard Time",
    "IST": "Indian Standard Time",
}

# Month abbreviations for date matching
MONTH_ABBREVIATIONS: Dict[str, str] = {
    "Jan": "January",
    "Feb": "February",
    "Mar": "March",
    "Apr": "April",
    "Jun": "June",
    "Jul": "July",
    "Aug": "August",
    "Sep": "September",
    "Sept": "September",
    "Oct": "October",
    "Nov": "November",
    "Dec": "December",
}

# Roman numerals mapping
ROMAN_NUMERALS: Dict[str, int] = {
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5,
    "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10,
    "XI": 11, "XII": 12, "XIII": 13, "XIV": 14, "XV": 15,
    "XVI": 16, "XVII": 17, "XVIII": 18, "XIX": 19, "XX": 20,
}


# ========================== FINANCIAL / STRUCTURAL CLEANUPS ==========================

def strip_financial_parentheses(text: str) -> str:
    """Remove parentheses around financial values and market status indicators.

    Prevents TTS from reading parentheses literally or inserting awkward pauses.
    Must run early, before value converters, so the inner content can be
    processed by downstream handlers.

    Examples:
        '(+0.27%)'      → '+0.27%'
        '(-$1.11)'      → '-$1.11'
        '(After-hours)'  → 'after hours'
        '(Pre-market)'   → 'pre-market'
        '(unchanged)'    → 'unchanged'
    """
    # Market status indicators in parens
    text = re.sub(r"\(After[- ]?hours?\)", "after hours", text, flags=re.IGNORECASE)
    text = re.sub(r"\(Pre[- ]?market\)", "pre-market", text, flags=re.IGNORECASE)
    text = re.sub(r"\(unchanged\)", "unchanged", text, flags=re.IGNORECASE)

    # Signed values in parens: (+0.27%), (-$1.11), (+$0.50), etc.
    text = re.sub(r"\(([+\-][$€£]?\d+\.?\d*%?)\)", r"\1", text)

    # Bare percentage in parens: (0.27%)
    text = re.sub(r"\((\d+\.?\d*%)\)", r"\1", text)

    return text


def replace_canadian_currency(text: str) -> str:
    """Convert ``C$X,XXX`` Canadian-dollar amounts to spoken form.

    Grok TTS's text_normalization treats ``$X,XXX`` as a USD amount
    and emits "X dollars XXX" — the comma is read as a separator
    instead of a thousands marker. With a leading "C", the "C" is
    left stranded as a one-letter syllable, producing the audible
    bug operator caught on TST Ep471 (May 13 2026):

        Markdown:  ``C$39,490``
        Audio:     "C thirty-nine dollars four hundred ninety"

    This transform pre-rewrites ``C$N,NNN`` and ``C$N,NNN.NN`` to
    ``N,NNN Canadian dollars`` (with the comma intact) so the
    downstream :func:`replace_currency` converter handles the
    whole thing as a normal currency amount.

    Must run BEFORE :func:`replace_currency` so the "C" prefix is
    consumed before standard ``$`` handling.

    Examples:
        'C$39,490'    → '39,490 Canadian dollars'
        'C$1,250.50'  → '1,250.50 Canadian dollars'
        'C$15'        → '15 Canadian dollars'
        'CAD$100'     → '100 Canadian dollars'
    """
    def _canadian(m: re.Match) -> str:
        amount = m.group(1)
        return f"{amount} Canadian dollars"

    # CAD$ / Cad$ / C$ — case-insensitive on the prefix. The trailing
    # amount captures integers, comma-thousands, and optional decimal.
    text = re.sub(
        r"\b(?:CAD\$|C\$)(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)",
        _canadian,
        text,
        flags=re.IGNORECASE,
    )

    # US$ / USD$ — the same stranded-prefix bug on the other currency
    # Modern Investing quotes daily. Sep 6 2026, MIT Ep162's HOOK aired
    # "oil slips below USninety-five dollars": the "$95" was converted
    # and the "US" glued onto the number word. Large-unit amounts
    # ("US$3 billion") keep the unit next to the number so the
    # downstream large-currency handler still sees "3 billion".
    def _us(m: re.Match) -> str:
        amount, unit = m.group(1), m.group(2) or ""
        if "." in amount and not unit:
            whole, _, frac = amount.replace(",", "").partition(".")
            try:
                spoken = f"{number_to_words(int(whole))} U S dollars"
                if int(frac[:2].ljust(2, "0")):
                    spoken += f" and {number_to_words(int(frac[:2].ljust(2, '0')))} cents"
                return spoken
            except ValueError:
                return m.group(0)
        return f"{amount}{unit} U S dollars"

    text = re.sub(
        r"\b(?:USD\$|US\$)(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)"
        r"(\s*(?:trillion|billion|million|thousand))?",
        _us,
        text,
        flags=re.IGNORECASE,
    )

    # Oct 3 2026: the other "<code>$" dollars had the same stranded prefix —
    # AI Chips Ep009 aired "NTsix hundred million dollars" for NT$600
    # million, and S$ / HK$ reproduce it. Same shape as the US$ handler: the
    # amount stays digits (the downstream number handlers speak it) and the
    # currency is named after it. Runs after US$, and the lookbehind keeps
    # the "S$" of an unconverted "US$" from matching.
    def _named(name: str):
        def _sub(m: re.Match) -> str:
            return f"{m.group(1)}{m.group(2) or ''} {name}"
        return _sub

    for prefix, name in _OTHER_DOLLARS:
        text = re.sub(
            rf"(?<![A-Za-z]){prefix}\$(\d{{1,3}}(?:,\d{{3}})*(?:\.\d+)?|\d+(?:\.\d+)?)"
            r"(\s*(?:trillion|billion|million|thousand))?",
            _named(name),
            text,
        )
    return text


#: "<code>$" prefixes spoken as a named currency (case-sensitive codes).
_OTHER_DOLLARS = (
    ("NT", "New Taiwan dollars"),
    ("HK", "Hong Kong dollars"),
    ("SG", "Singapore dollars"),
    ("S", "Singapore dollars"),
    ("NZ", "New Zealand dollars"),
    ("AU", "Australian dollars"),
    ("A", "Australian dollars"),
)


def replace_signed_currency(text: str) -> str:
    """Convert signed currency amounts to natural spoken form.

    Must run BEFORE replace_currency() so the sign word is placed first,
    then the bare $-amount is handled by the standard currency converter.

    Examples:
        '+$1.11'      → 'up one dollar and eleven cents'   (after replace_currency)
        '-$2.50'      → 'down two dollars and fifty cents'
        '+$3 billion' → 'up three billion dollars'
    """
    def _signed(m: re.Match) -> str:
        sign = m.group(1)
        rest = m.group(2)
        direction = "up" if sign == "+" else "down"
        return f"{direction} {rest}"

    # Negative lookbehind (?<!\d) prevents matching range separators:
    # "$350-$400" should NOT convert the "-$400" part.
    text = re.sub(
        r"(?<!\d)([+\-])([$€£]\d+\.?\d*(?:\s*(?:trillion|billion|million|thousand))?)",
        _signed,
        text,
        flags=re.IGNORECASE,
    )
    return text


def replace_signed_numbers(text: str) -> str:
    """Convert bare signed decimal numbers to spoken form.

    Catches +/- numbers that were NOT already handled by currency or
    percentage converters.  Runs AFTER both of those.

    Examples:
        '+1.11'  → 'up one point one one'
        '-2.50'  → 'down two point five'
        '+0.5'   → 'up zero point five'
    """
    def _signed_num(m: re.Match) -> str:
        sign = m.group(1)
        num_str = m.group(2)
        direction = "up" if sign == "+" else "down"
        try:
            words = number_to_words(float(num_str))
            return f"{direction} {words}"
        except ValueError:
            return m.group(0)

    # Match +/- followed by a decimal number, not followed by % and not
    # part of a longer word.  The \d in the negative lookahead prevents
    # backtracking from consuming only part of the number (e.g. matching
    # "+0.2" instead of "+0.27" in "+0.27%").
    # (?<!\d) prevents matching the hyphen in ranges like "10-20" or "0.1-0.5".
    text = re.sub(r"(?<![a-zA-Z\d])([+\-])(\d+\.\d+)(?!\d|\s*%|[a-zA-Z])", _signed_num, text)
    # Also handle whole signed numbers like "+3" or "-5" when standalone
    text = re.sub(r"(?<![a-zA-Z$€£\d])([+\-])(\d+)(?!\d|\.\d|\s*%|[a-zA-Z])", _signed_num, text)
    return text


def replace_multiplier_notation(text: str) -> str:
    """Convert multiplier 'x' notation to spoken form.

    Examples:
        '2x growth'     → 'two times growth'
        '10x improvement' → 'ten times improvement'
        '100x'          → 'one hundred times'
    """
    def _mult(m: re.Match) -> str:
        num_str = m.group(1)
        try:
            return f"{number_to_words(int(num_str))} times"
        except ValueError:
            return m.group(0)

    text = re.sub(r"\b(\d+)x\b", _mult, text)
    return text


def replace_versus(text: str) -> str:
    """Convert 'vs.' and 'vs' abbreviation to 'versus'.

    "VS Code" / "VSCode" (the editor) is spelled out letter by letter
    instead — the case-insensitive ``\bvs\b`` used to turn "Cursor vs. VS
    Code" into "Cursor versus versus Code" (SpaceX Ep090, 2026-09-04).
    """
    text = re.sub(r"\bVS ?Code\b", "V S Code", text)
    text = re.sub(r"\bvs\.(?:\s)", lambda m: "versus " , text, flags=re.IGNORECASE)
    text = re.sub(r"\bvs\.\b", "versus", text, flags=re.IGNORECASE)
    text = re.sub(r"\bvs\b", "versus", text, flags=re.IGNORECASE)
    return text


_SUBREDDIT_RE = re.compile(r"(?<![\w/])r/([A-Za-z0-9_]{2,40})\b")
_SUBREDDIT_DETERMINERS = ("the", "a", "an", "another", "one", "this", "that", "every",
                          "each", "some", "any", "its", "his", "her", "their", "our", "my")


def replace_subreddit_paths(text: str) -> str:
    """Speak ``r/teslamotors`` as "the teslamotors subreddit".

    A Reddit path is a URL fragment, not a name: Tesla Ep590 (2026-08-31)
    read "according to our slash Tesla motors" three times because the
    digest's source tail was ``r/teslamotors`` and the generic slash
    handling voiced the letter. Runs before ``replace_slashes``.
    """
    def _sub(m: re.Match) -> str:
        # "the r/SpaceXLounge area" must not become "the the SpaceXLounge
        # subreddit area" (SpaceX Ep093, 2026-09-07).
        # …and "Another r/teslamotors thread" must not become "Another the
        # teslamotors subreddit thread" (Tesla Ep622, 2026-10-01): any
        # determiner already in place means no article is added.
        before = text[max(0, m.start() - 12):m.start()].lower().rstrip()
        preceded = before.endswith(_SUBREDDIT_DETERMINERS)
        # …and "the r/longevity subreddit" must not become "the longevity
        # subreddit subreddit" (Planetterrian Ep202, 2026-10-03).
        followed = text[m.end():m.end() + 12].lower().lstrip().startswith("subreddit")
        return (f"{'' if preceded else 'the '}{m.group(1)}"
                f"{'' if followed else ' subreddit'}")

    return _SUBREDDIT_RE.sub(_sub, text)


def replace_approximate(text: str) -> str:
    """Convert '~' (tilde) prefix to 'approximately' for natural speech.

    Example: '~500 km' → 'approximately 500 km'
    """
    text = re.sub(r"~(\d)", r"approximately \1", text)
    return text


def replace_common_abbreviations(text: str) -> str:
    """Expand common abbreviations that TTS would read literally or mangle.

    Examples:
        'e.g.' → 'for example'
        'i.e.' → 'that is'
        'etc.' → 'et cetera'
        'w/'   → 'with'
        'Inc.' → 'Incorporated'
    """
    # Order matters: longer patterns first to avoid partial matches
    abbrevs = [
        (r"\be\.g\.", "for example"),
        (r"\bi\.e\.", "that is"),
        (r"\betc\.", "et cetera"),
        (r"\bw/(?!\w)", "with"),
        (r"\bb/w\b", "between"),
        (r"\bInc\.", "Incorporated"),
        (r"\bCorp\.", "Corporation"),
        (r"\bLtd\.", "Limited"),
    ]
    for pattern, expansion in abbrevs:
        text = re.sub(pattern, expansion, text, flags=re.IGNORECASE)
    return text


def replace_price_ranges(text: str) -> str:
    """Convert price ranges to natural spoken form.

    Examples:
        '$350-$400'       → 'three hundred fifty to four hundred dollars'
        '$25–$30'         → 'twenty-five to thirty dollars'
        '$8,000–$15,000'  → 'eight thousand to fifteen thousand dollars'

    July 16 2026: comma-grouped amounts accepted. The DP Pod Ep004 Lever
    spoke "$8,000–$15,000" as "eight dollars,zero to fifteen,000" (Whisper:
    "the $8 centrel year to 15,000 range") because these patterns matched
    only bare digits — the July-2 comma fix covered single currency
    amounts but not the range form, so replace_currency consumed "$8" and
    stranded ",000".
    """
    _num = r"\d{1,3}(?:,\d{3})+|\d+"

    # Decimal ranges: $350.50-$400.75
    def _range_decimal(m: re.Match) -> str:
        symbol = m.group(1)
        low_w, low_d = m.group(2).replace(",", ""), m.group(3)
        high_w, high_d = m.group(4).replace(",", ""), m.group(5)
        currency = {"$": "dollars", "€": "euros", "£": "pounds"}.get(symbol, "dollars")
        try:
            low_words = number_to_words(int(low_w))
            high_words = number_to_words(int(high_w))
            low_cents = number_to_words(int(low_d))
            high_cents = number_to_words(int(high_d))
            sub = {"$": "cents", "€": "cents", "£": "pence"}.get(symbol, "cents")
            return (f"{low_words} {currency} and {low_cents} {sub} "
                    f"to {high_words} {currency} and {high_cents} {sub}")
        except ValueError:
            return m.group(0)

    text = re.sub(
        rf"([$€£])({_num})\.(\d{{1,2}})\s*[-–—]\s*\1({_num})\.(\d{{1,2}})",
        _range_decimal,
        text,
    )

    # Whole-number ranges: $350-$400 / $8,000–$15,000
    def _range_whole(m: re.Match) -> str:
        symbol = m.group(1)
        low = m.group(2).replace(",", "")
        high = m.group(3).replace(",", "")
        currency = {"$": "dollars", "€": "euros", "£": "pounds"}.get(symbol, "dollars")
        try:
            return f"{number_to_words(int(low))} to {number_to_words(int(high))} {currency}"
        except ValueError:
            return m.group(0)

    text = re.sub(rf"([$€£])({_num})\s*[-–—]\s*\1({_num})", _range_whole, text)
    return text


def replace_slashes(text: str) -> str:
    """Convert slashes between words to spaces for natural speech.

    Handles single-letter pairs (A/B → A B), uppercase trading pairs
    (XRP/USD → XRP USD), and regulation numbers (153/04 → 153 oh-four).
    Skips URLs (already stripped), w/ (handled elsewhere), and entries
    already in the acronym dictionary (P/E).

    Examples:
        'A/B testing' → 'A B testing'
        'XRP/USD'     → 'XRP USD'
    """
    # Single-letter pairs: A/B → A B
    text = re.sub(r"\b([A-Za-z])/([A-Za-z])\b", r"\1 \2", text)
    # Uppercase word pairs (trading pairs, comparisons): XRP/USD → XRP USD
    text = re.sub(r"\b([A-Z]{2,})/([A-Z]{2,})\b", r"\1 \2", text)
    return text


def replace_hashtag_numbers(text: str) -> str:
    """Convert '#1', '#2' etc. to 'number one', 'number two'.

    Only converts when # is followed by a small number (rankings).
    """
    def _hash(m: re.Match) -> str:
        num = m.group(1)
        try:
            return f"number {number_to_words(int(num))}"
        except ValueError:
            return m.group(0)

    text = re.sub(r"#(\d{1,3})\b", _hash, text)
    return text


def replace_standalone_ampersand(text: str) -> str:
    """Convert standalone '&' to 'and' for natural speech.

    Skips compound forms like 'R&D' or 'Q&A' (no spaces around &)
    which are handled by the acronym dictionary.
    """
    text = re.sub(r" & ", " and ", text)
    return text


# ========================== NUMBER / VALUE CONVERTERS ==========================

def _number_to_ordinal(n: int) -> str:
    """Convert integer to ordinal word form (1 -> 'first', 22 -> 'twenty-second')."""
    special = {
        1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth",
        6: "sixth", 7: "seventh", 8: "eighth", 9: "ninth", 10: "tenth",
        11: "eleventh", 12: "twelfth", 13: "thirteenth", 14: "fourteenth",
        15: "fifteenth", 16: "sixteenth", 17: "seventeenth", 18: "eighteenth",
        19: "nineteenth", 20: "twentieth", 30: "thirtieth",
    }
    if n in special:
        return special[n]
    if n < 100:
        tens_digit = (n // 10) * 10
        ones_digit = n % 10
        if ones_digit == 0:
            return number_to_words(n) + "th"
        tens_word = number_to_words(tens_digit)
        ones_ordinal = special.get(ones_digit, number_to_words(ones_digit) + "th")
        return f"{tens_word}-{ones_ordinal}"
    # For larger numbers, just append "th" to the cardinal
    words = number_to_words(n)
    if words.endswith("y"):
        return words[:-1] + "ieth"
    return words + "th"


def _year_to_words(year: int) -> str:
    """Convert a year number to natural spoken form.

    2026 -> 'twenty twenty-six'
    2000 -> 'two thousand'
    2001 -> 'two thousand one'
    1999 -> 'nineteen ninety-nine'
    1564 -> 'fifteen sixty-four'
    """
    if year == 2000:
        return "two thousand"
    if 2001 <= year <= 2009:
        return "two thousand " + number_to_words(year - 2000)
    if 2010 <= year <= 2099:
        first = year // 100  # 20
        last = year % 100     # 26
        return f"{number_to_words(first)} {number_to_words(last)}"
    if 1000 <= year <= 1999:
        first = year // 100
        last = year % 100
        if last == 0:
            return f"{number_to_words(first)} hundred"
        return f"{number_to_words(first)} {number_to_words(last)}"
    return number_to_words(year)


def replace_currency(text: str) -> str:
    """Convert currency values to spoken form."""
    # Large currency first: "$3 Trillion", "$2.5 Billion", etc.
    # Comma-grouped amounts ("$1,200 million") are accepted \u2014 commas are
    # stripped before conversion. See the July 2026 comma-blindness fix on
    # _currency_whole below for the shipped-audio bugs this class caused.
    def _large_currency(m: re.Match) -> str:
        symbol = m.group(1)
        num_str = m.group(2).replace(",", "")
        unit = m.group(3).lower()
        currency = {"$": "dollars", "\u20ac": "euros", "\u00a3": "pounds"}.get(symbol, "dollars")
        try:
            words = number_to_words(float(num_str))
            return f"{words} {unit} {currency}"
        except ValueError:
            return m.group(0)

    text = re.sub(
        r"([$\u20ac\u00a3])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.?\d*)\s*(trillion|billion|million)\b",
        _large_currency,
        text,
        flags=re.IGNORECASE,
    )

    # Regular currency with cents: "$417.44" -> "four hundred seventeen dollars and forty-four cents"
    def _currency_with_cents(m: re.Match) -> str:
        symbol = m.group(1)
        whole = m.group(2).replace(",", "")
        frac = m.group(3)
        currency = {"$": "dollars", "\u20ac": "euros", "\u00a3": "pounds"}.get(symbol, "dollars")
        sub_unit = {"$": "cents", "\u20ac": "cents", "\u00a3": "pence"}.get(symbol, "cents")
        try:
            whole_n = int(whole)
            frac_n = int(frac)
            if whole_n == 0:
                return f"{number_to_words(frac_n)} {sub_unit}"
            if frac_n == 0:
                return f"{number_to_words(whole_n)} {currency}"
            return f"{number_to_words(whole_n)} {currency} and {number_to_words(frac_n)} {sub_unit}"
        except ValueError:
            return m.group(0)

    text = re.sub(
        r"([$\u20ac\u00a3])(\d{1,3}(?:,\d{3})+|\d+)\.(\d{1,2})\b",
        _currency_with_cents,
        text,
    )

    # Whole currency: "$500" -> "five hundred dollars"
    # Comma-grouped amounts are accepted (July 2026): the old ``(\d+)\b``
    # matched only the digits before the comma, so "$59,990" shipped as
    # "fifty-nine dollars,990" (Tesla Ep515 hook), "$20,000" as
    # "twenty dollars,000" (Ep523 \u2014 Whisper: "under $20 in $1000"), and
    # "$80,000" the same way (Ep521). Same comma tolerance the Canadian-
    # dollar path (replace_canadian_currency) has carried since May 2026.
    def _currency_whole(m: re.Match) -> str:
        symbol = m.group(1)
        num_str = m.group(2).replace(",", "")
        currency = {"$": "dollars", "\u20ac": "euros", "\u00a3": "pounds"}.get(symbol, "dollars")
        try:
            return f"{number_to_words(int(num_str))} {currency}"
        except ValueError:
            return m.group(0)

    text = re.sub(r"([$\u20ac\u00a3])(\d{1,3}(?:,\d{3})+|\d+)\b", _currency_whole, text)
    return text


def replace_percentages(text: str) -> str:
    """Convert percentages to spoken form: '+3.59%' -> 'plus three point five nine percent'.

    A digit lookbehind prevents misinterpreting the hyphen in ranges like
    ``0.1-0.5%`` as a negative sign.
    """
    # First, handle percentage ranges: "0.1-0.5%" → "zero point one to zero point five percent"
    def _pct_range(m: re.Match) -> str:
        low_str, high_str = m.group(1), m.group(2)
        try:
            low = number_to_words(float(low_str))
            high = number_to_words(float(high_str))
            return f"{low} to {high} percent"
        except ValueError:
            return m.group(0)

    text = re.sub(r"(\d+\.?\d*)\s*[-–—]\s*(\d+\.?\d*)\s*%", _pct_range, text)

    # Then handle single percentages (with optional sign)
    def _pct(m: re.Match) -> str:
        sign = m.group(1) or ""
        num_str = m.group(2)
        try:
            words = number_to_words(abs(float(num_str)))
            prefix = {"+" : "plus ", "-": "minus "}.get(sign, "")
            return f"{prefix}{words} percent"
        except ValueError:
            return m.group(0)

    # Negative lookbehind (?<!\d) prevents matching the hyphen in
    # number ranges like "0.1-0.5%" (already handled above).
    text = re.sub(r"(?<!\d)([+\-]?)(\d+\.?\d*)\s*%", _pct, text)
    return text


def replace_dates(text: str) -> str:
    """Convert dates to natural spoken form.

    Handles: 'February 15, 2026', '15 February, 2026', 'Feb 15, 2026'
    """
    # Expand abbreviated months first — only where a DATE follows ("Mar 3",
    # "Jan. 5, 2026", "Dec 2025"). Nov 3 2026: the bare \b{abbr}\b form had
    # read "Mar-a-Lago" as "March-a-Lago" and "Jan Ferrigan" as "January
    # Ferrigan" on air (a hyphen and a space are both word boundaries); a
    # month abbreviation is a month only when a day or a year follows it.
    for abbr, full in MONTH_ABBREVIATIONS.items():
        text = re.sub(
            rf"(?<![\w-]){abbr}\.?(?=,?\s+\d{{1,4}}\b)(?!-)",
            full,
            text,
        )

    def _date(m: re.Match) -> str:
        month = m.group(1)
        day = m.group(2)
        year = m.group(3)
        try:
            day_n = int(day)
            year_n = int(year)
            return f"{month} {_number_to_ordinal(day_n)}, {_year_to_words(year_n)}"
        except ValueError:
            return m.group(0)

    # "Month DD, YYYY"
    text = re.sub(
        r"(\b(?:January|February|March|April|May|June|July|August|"
        r"September|October|November|December)\b)\s+(\d{1,2}),\s*(\d{4})",
        _date,
        text,
        flags=re.IGNORECASE,
    )

    # "DD Month, YYYY" -> rearrange to "Month DDth, YYYY"
    def _date_swapped(m: re.Match) -> str:
        day = m.group(1)
        month = m.group(2)
        year = m.group(3)
        try:
            day_n = int(day)
            year_n = int(year)
            return f"{month} {_number_to_ordinal(day_n)}, {_year_to_words(year_n)}"
        except ValueError:
            return m.group(0)

    text = re.sub(
        r"(\d{1,2})\s+(\b(?:January|February|March|April|May|June|July|August|"
        r"September|October|November|December)\b),?\s*(\d{4})",
        _date_swapped,
        text,
        flags=re.IGNORECASE,
    )

    return text


# A phrase right after a bare clock time that already names the half of
# the day ("4:53 in the afternoon", "11:15 tonight", "7:05 local time").
_DAY_PART_AFTER_RE = re.compile(
    r"\s*(?:(?i:in the (?:morning|afternoon|evening)|at night|tonight|"
    r"this (?:morning|afternoon|evening)|overnight|local time|"
    r"(?:eastern|pacific|central|mountain)\b)|(?:[A-Z]{1,4}T|UTC|GMT)\b)",
)


def replace_times(text: str) -> str:
    """Convert clock times to spoken form: '03:08 AM' -> 'three oh eight A M'.

    Handles HH:MM and HH:MM:SS (seconds are dropped — no podcast host reads
    them aloud), plus compact 24-hour "military"/UTC times like
    ``0850:45 UTC`` (SpaceX launch reporting). Without the seconds-tolerant
    pattern, ``1:50:45 a.m.`` matched only ``1:50`` and shipped the garble
    "one fifty A M:45 a.m." (SpaceX Ep8, 2026-06-19).
    """

    def _mil_time(m: re.Match) -> str:
        """Compact 24-hour UTC/GMT times: '0850:45 UTC' -> 'oh eight fifty UTC'.

        Runs BEFORE the HH:MM matcher (which would otherwise match the
        trailing '50:45' inside '0850:45' and bail out as hour>12). The
        timezone token is left literal for replace_timezones() to expand.
        Seconds are dropped; 24-hour spoken form is correct for UTC (no AM/PM).
        """
        hh, mm = m.group(1), m.group(2)
        zone = m.group(3)
        try:
            hour, minute = int(hh), int(mm)
        except ValueError:
            return m.group(0)
        if not (1 <= hour <= 23) or minute > 59:
            # 00xx (midnight UTC) is rare in launch reporting and reads
            # awkwardly in 24-hour spoken form — leave it untouched.
            return m.group(0)
        hour_word = (
            "oh " + number_to_words(hour) if hour <= 9 else number_to_words(hour)
        )
        if minute == 0:
            min_word = "hundred"
        elif minute <= 9:
            min_word = "oh " + number_to_words(minute)
        else:
            min_word = number_to_words(minute)
        return f"{hour_word} {min_word} {zone}"

    text = re.sub(
        r"\b(\d{2})(\d{2})(?::\d{2})?\s+(UTC|GMT)\b",
        _mil_time,
        text,
    )

    def _time(m: re.Match) -> str:
        hour_str = m.group(1)
        minute_str = m.group(2)
        am_pm_raw = (m.group(3) or "").strip()
        try:
            hour = int(hour_str)
            minute = int(minute_str)
            # Normalize am/pm
            am_pm = am_pm_raw.upper().replace(".", "").strip()
            if am_pm not in ("AM", "PM"):
                # Oct 21 2026: a bare time never gains a half of the day the
                # text did not give. AI Chips Ep030 aired "four fifty-three
                # A M in the afternoon" for "4:53 in the afternoon" — every
                # bare H:MM before noon had been read as morning. A
                # day-part phrase after the time says it already; a
                # single-digit hour with nothing after it is said plainly.
                after = m.string[m.end():m.end() + 24]
                if hour >= 13:
                    # 24-hour format
                    hour -= 12
                    am_pm = "P M"
                elif hour == 12:
                    am_pm = "P M"
                elif hour == 0:
                    hour = 12
                    am_pm = "A M"
                elif _DAY_PART_AFTER_RE.match(after):
                    am_pm = ""
                elif hour_str.startswith("0"):
                    # Zero-padded 24-hour form ("09:30") is a morning time.
                    am_pm = "A M"
                else:
                    am_pm = ""
            else:
                am_pm = am_pm[0] + " " + am_pm[1]  # "AM" -> "A M"

            if hour < 1 or hour > 12:
                return m.group(0)

            hour_word = number_to_words(hour)
            tail = f" {am_pm}" if am_pm else ""
            if minute == 0:
                return f"{hour_word}{tail}" if am_pm else f"{hour_word} o'clock"
            elif 1 <= minute <= 9:
                return f"{hour_word} oh {number_to_words(minute)}{tail}"
            else:
                return f"{hour_word} {number_to_words(minute)}{tail}"
        except (ValueError, AttributeError):
            return m.group(0)

    # Oct 28 2026: a time never starts glued to a letter or a digit, or to a
    # "*" that is glued to one (an allele, "DRB1*01:03"; bold markdown
    # "**7:30**" is still a time).
    # Planetterrian Ep226 aired the HLA allele "HLA-DRB1*01:03" as "one oh
    # three A M" — an allele, a version or a ratio inside a token is no clock.
    text = re.sub(
        r"(?<!\w)(?<!\w\*)(\d{1,2}):(\d{2})(?::\d{2})?(?:\s*(AM|PM|am|pm|A\.M\.|P\.M\.|a\.m\.|p\.m\.))?",
        _time,
        text,
    )
    return text


# A timezone abbreviation is only a timezone when it FOLLOWS a time. Every
# legitimate use in the network's 1,270 committed TTS scripts does: "eight
# thirty-four a.m. Pacific Daylight Time", "1 P.M. Eastern Daylight Time".
# Times are already spelled out by the time this runs, but the a.m./p.m.
# marker survives, so it is the reliable anchor.
#
# The anchor has to cover 24-hour times too. Those carry no a.m./p.m.
# marker, and by this point the digits are already words: "Liftoff occurred
# at 0850 UTC" reaches here as "at oh eight fifty UTC". SpaceX Daily uses
# exactly that shape, so a marker-only anchor would have stopped expanding
# UTC on the show that uses it most.
_NUM_WORD = (r"oh|zero|one|two|three|four|five|six|seven|eight|nine|ten|"
             r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
             r"eighteen|nineteen|twenty|thirty|forty|fifty|hundred")
_TIME_BEFORE_TZ = re.compile(
    r"(?:\d|noon|midnight|o'clock|[ap]\.?\s?m\.?|\b(?:" + _NUM_WORD + r"))"
    r"[\s,-]*$", re.IGNORECASE)

# Product designations that COLLIDE with a timezone abbreviation, expanded
# letter-wise before the timezone pass can touch them. Boeing's CST-100
# Starliner is Crew Space Transportation, and SpaceX Daily Ep049 aired
# "Boeing's central standard time 100 Starliner" twice (operator-caught,
# 2026-07-30). Spoken as letters, which is how the vehicle is said aloud.
_TZ_COLLIDING_PRODUCTS: Dict[str, str] = {
    r"\bCST-?\s?100\b": "C S T one hundred",
}


def replace_timezones(text: str) -> str:
    """Expand timezone abbreviations to full names — when they ARE timezones.

    This used to expand every whole-word match unconditionally, which is
    correct for "5 p.m. CST" and wrong for anything that merely shares the
    letters. Boeing's CST-100 Starliner shipped as "central standard
    time-100 Starliner" on SpaceX Daily Ep049.

    Measured against every committed TTS script: 33 legitimate expansions
    all follow a time expression and are preserved by the guard, and the
    only two it blocks are the Ep049 CST-100 pair. The guard also covers
    collisions that have not happened yet — "BST" is a binary search tree
    in an AI-news episode, "IST" and "MST" have their own product uses.
    """
    for pattern, spoken in _TZ_COLLIDING_PRODUCTS.items():
        text = re.sub(pattern, spoken, text, flags=re.IGNORECASE)

    for tz, expansion in TIMEZONE_EXPANSIONS.items():
        # Bind the string this pass scans, so the lookbehind never reads a
        # later iteration's rewritten text through the closure.
        source = text

        def _maybe(match: re.Match, _exp: str = expansion, _src: str = source) -> str:
            before = _src[max(0, match.start() - 40):match.start()]
            if _TIME_BEFORE_TZ.search(before):
                return _exp
            return match.group(0)   # not a timezone here — leave it alone

        text = re.sub(rf"\b{re.escape(tz)}\b", _maybe, source)
    return text


def replace_episode_numbers(text: str) -> str:
    """Convert episode references to spoken words.

    Handles both ``episode 39`` and the abbreviated forms the narrative-
    memory block used to seed (``Ep141``, ``Ep 141``, ``EP141``) — those
    abbreviations were voiced letter-by-letter as "E P one forty-one"
    (Fascinating Frontiers Ep142, SpaceX Ep44, July 2026). Abbreviations
    expand to the full word ``episode`` first so TTS never sees bare
    ``EpN``.
    """
    def _ep_abbrev(m: re.Match) -> str:
        try:
            return f"episode {number_to_words(int(m.group(1)))}"
        except ValueError:
            return m.group(0)

    # Ep141 / Ep 141 / ep.141 — before the bare "episode N" pass.
    text = re.sub(r"\b[Ee]p\.?\s*(\d+)\b", _ep_abbrev, text)

    def _ep(m: re.Match) -> str:
        prefix = m.group(1)
        num = m.group(2)
        try:
            return f"{prefix}{number_to_words(int(num))}"
        except ValueError:
            return m.group(0)

    text = re.sub(r"(episode\s+)(\d+)", _ep, text, flags=re.IGNORECASE)
    return text


def replace_ordinal_numbers(text: str) -> str:
    """Convert '7th' to 'seventh', '10th' to 'tenth', etc.

    Comma-grouped ordinals are handled first (July 2026): the plain
    ``\\b(\\d+)…`` pattern used to match only the digits after the comma,
    so "1,000th" shipped as "1,zeroth" (Tesla Ep518/524) and "1,500th" as
    "1,five hundredth" (SpaceX Ep10). The grouped handler strips commas
    before conversion so "1,000th" → "one thousandth".
    """
    def _ordinal_grouped(m: re.Match) -> str:
        num_str = m.group(1).replace(",", "")
        try:
            return _number_to_ordinal(int(num_str))
        except ValueError:
            return m.group(0)

    text = re.sub(
        r"\b(\d{1,3}(?:,\d{3})+)(?:st|nd|rd|th)\b", _ordinal_grouped, text
    )

    def _ordinal(m: re.Match) -> str:
        num_str = m.group(1)
        try:
            return _number_to_ordinal(int(num_str))
        except ValueError:
            return m.group(0)

    text = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", _ordinal, text)
    return text


def replace_roman_numerals(text: str) -> str:
    """Convert Roman numerals in context: 'Phase III' -> 'Phase three'.

    The bare numeral "I" collides with the pronoun after context words —
    "the part I want to dig into" and "that part I'll give you" shipped as
    "part one want" / "part one'll" in DP Pod Ep001 (July 2026), a spoken
    garble the two-host dialogue format makes common. Bare "I" therefore
    only converts in title-like position — followed by punctuation, "of",
    or end of line — and never before an apostrophe (I'll, I've, I'm) or
    another running word. Multi-character numerals (II, IV, X, ...) have
    no pronoun collision and keep the original behaviour.
    """
    # Only convert when preceded by a context word to avoid false positives
    context_words = r"(?:Phase|Part|Chapter|Section|Act|Type|Class|Mark|Version|Vol|Volume|Title|Book|Level|Stage|Grade|Tier|Step|Round|Series|Season|Episode|Generation|Gen)"

    def _roman(m: re.Match) -> str:
        prefix = m.group(1)
        numeral = m.group(2).upper()
        val = ROMAN_NUMERALS.get(numeral)
        if val is not None:
            return f"{prefix}{number_to_words(val)}"
        return m.group(0)

    # Multi-character numerals + bare V/X: no pronoun ambiguity.
    text = re.sub(
        rf"({context_words}\s+)(I{{2,4}}V?|IV|VI{{0,4}}|IX|X{{1,3}}I{{0,4}}V?|V)\b",
        _roman,
        text,
        flags=re.IGNORECASE,
    )
    # Bare "I": title-like position only.
    text = re.sub(
        rf"({context_words}\s+)(I)(?!['’])(?=\s*(?:$|[,.:;!?)\]]|of\b))",
        _roman,
        text,
        flags=re.IGNORECASE,
    )
    return text


def replace_quarter_notation(text: str) -> str:
    """Convert 'Q2 2026' to 'Q two twenty twenty-six'."""
    def _quarter(m: re.Match) -> str:
        q_num = m.group(1)
        year = m.group(2)
        try:
            q_word = number_to_words(int(q_num))
            y_word = _year_to_words(int(year))
            return f"Q {q_word} {y_word}"
        except ValueError:
            return m.group(0)

    text = re.sub(r"\bQ([1-4])\s+(\d{4})\b", _quarter, text)
    # Standalone Q-notation without year
    text = re.sub(r"\bQ([1-4])\b", lambda m: f"Q {number_to_words(int(m.group(1)))}", text)
    return text


#: The words a spelled-out quantity ends on. A one-letter unit after
#: anything else is a letter, not a unit (Oct 31 2026: M&A Ep220 aired "h n t p plus equals
#: h meters t p" for "hntp+=hmtp"; "two a meters", "eleven forty seven p
#: meters" and "l meters underscore" before it).
_UNIT_NUMBER_WORDS = (
    "zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    "thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|"
    "thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|"
    "million|billion|trillion|hundreds|thousands|millions|billions|dozen|"
    "dozens|few|several|half|quarter")
_UNIT_AFTER_WORD_RE = rf"\b(?i:{_UNIT_NUMBER_WORDS})"


def replace_units(text: str) -> str:
    """Expand unit abbreviations: '500 km' -> '500 kilometers'.

    Also handles cases where numbers have already been converted to words,
    e.g. 'five hundred thousand km' -> 'five hundred thousand kilometers'.
    """
    for abbr, expansion in UNIT_ABBREVIATIONS.items():
        # Match unit after a digit-form number (with optional comma separators)
        text = re.sub(
            rf"(\d[\d,]*\.?\d*)\s*(?<!\w){re.escape(abbr)}(?!\w)",
            rf"\1 {expansion}",
            text,
        )
        # Also match unit after a word-form number (e.g. "five hundred thousand km")
        # A one-letter unit ("m") only after a spoken quantity, never after a
        # lone letter ("h m t p", "p m"). Dec 8 2026 (fact-check, Vancouver
        # Ep063): a longer unit after ANY word aired the Tsetsaut Skii km Lax
        # Ha Nation as "Skii kilometers" — now every unit needs a spoken
        # quantity too ("70-plus GWh", "83 sq mi", "tens of km/s"); "per",
        # "every", "each" and "in" ("per kWh", "in MW") are the only other
        # words a unit follows. The committed-corpus sweep that set this is
        # in tests/test_factcheck_code_2026_12_08.py (GW Orionis, a GW
        # seminar and the nation's name were the false expansions).
        before = (_UNIT_AFTER_WORD_RE if len(abbr) == 1
                  else rf"(?:{_UNIT_AFTER_WORD_RE}|\b(?i:per|every|each|in|sq)"
                       rf"|\d-plus|\b(?i:tens|dozens|hundreds|thousands|millions|few)\s+of|\d)")
        text = re.sub(
            rf"({before})\s+{re.escape(abbr)}(?!\w)",
            rf"\1 {expansion}",
            text,
        )
    return text


def replace_large_numbers_with_k(text: str) -> str:
    """Convert '2.5k' to '2,500' or words, and 'k km' style issues."""
    def _k_number(m: re.Match) -> str:
        num_str = m.group(1)
        try:
            val = float(num_str) * 1000
            if val == int(val):
                return number_to_words(int(val))
            return number_to_words(val)
        except ValueError:
            return m.group(0)

    # A dataset / product name with a glued "Nk" tail is a NAME, not a
    # quantity: M&A Ep166 (2026-09-07) aired "Nutritionfive thousand
    # meals" for Nutrition5k. Split it into "Nutrition 5 K" so the
    # server-side normaliser speaks the digits and the letter.
    text = re.sub(r"(?<=[A-Za-z])(\d+)k\b", r" \1 K", text)
    # Oct 28 2026: a display resolution is a NAME too. MAG 7 Ep035 aired
    # "four thousand video at up to sixty frames a second" for 4K video, and
    # "Apple TV 4K" read as "Apple TV four thousand". Only a capital K on one
    # digit, next to a screen or video word (or after "TV"), so "$4K bonus"
    # and "4K subscribers" stay quantities.
    text = re.sub(
        r"\b([2-8])K\b(?=\s+(?:video|videos|display|displays|TV|TVs|monitor|monitors|"
        r"screen|screens|resolution|HDR|OLED|camera|cameras|recording|footage|"
        r"streaming|content|Blu-ray|UHD|at\s+(?:up\s+to\s+)?\d))",
        r"\1 K", text)
    text = re.sub(r"(?<=\bTV )([2-8])K\b", r"\1 K", text)
    # "2.5k" -> "two thousand five hundred"
    text = re.sub(r"(?<![A-Za-z])(\d+\.?\d*)k\b", _k_number, text, flags=re.IGNORECASE)
    return text


_GPU_MODEL_RE = re.compile(r"\b(RTX|GTX|RX)\s?(\d)(\d)(\d{2})\b(\s+(?:Ti|Super|XT|XTX))?")


def replace_gpu_model_numbers(text: str) -> str:
    """Speak GPU model numbers the way people say them: RTX 5090 -> "RTX
    fifty ninety", RTX 4070 Super -> "RTX forty seventy Super".

    M&A Ep166 (2026-09-07) aired "a five thousand ninety machine" and
    "RTX four thousand seventy Super" — the script stage spelled the
    model number out as a quantity. This handler covers the digit form
    on every surface; the M&A prompt names the spoken shape for the
    script.
    """
    def _gpu(m: re.Match) -> str:
        try:
            head = number_to_words(int(m.group(2) + m.group(3)))
            tail = number_to_words(int(m.group(4)))
        except ValueError:
            return m.group(0)
        return f"{m.group(1)} {head} {tail}{m.group(5) or ''}"

    return _GPU_MODEL_RE.sub(_gpu, text)


def replace_scientific_designations(text: str) -> str:
    """Handle scientific object designations like 'C/2024 E1', '3I/ATLAS', 'HR 8799'."""
    # Comet designations: "C/2024 E1" -> "C slash twenty twenty-four E one"
    def _comet(m: re.Match) -> str:
        prefix = m.group(1)
        year = m.group(2)
        suffix = m.group(3)
        try:
            year_words = _year_to_words(int(year))
            # Spell out the suffix letter-by-letter then number
            letter = suffix[0]
            num = suffix[1:].strip() if len(suffix) > 1 else ""
            num_word = number_to_words(int(num)) if num else ""
            return f"{prefix} slash {year_words} {letter} {num_word}".strip()
        except ValueError:
            return m.group(0)

    text = re.sub(r"\b(\d*[A-Z])/(\d{4})\s+([A-Z]\d*)\b", _comet, text)

    # Interstellar objects: "3I/ATLAS" -> "three I ATLAS"
    def _interstellar(m: re.Match) -> str:
        num = m.group(1)
        designation = m.group(2)
        name = m.group(3)
        try:
            return f"{number_to_words(int(num))} {designation} {name}"
        except ValueError:
            return m.group(0)

    text = re.sub(r"\b(\d+)(I)/([A-Z]+)\b", _interstellar, text)

    # Star catalog numbers: "HR 8799" -> "H R eighty-seven ninety-nine"
    text = re.sub(r"\bHR\s+(\d+)\b", lambda m: f"H R {number_to_words(int(m.group(1)))}", text)

    return text


_MISSION_DESIGNATOR_RE = re.compile(
    r"\b(Starlink|Group|Transporter|Bandwagon|Crew|CRS|Cargo Dragon|Falcon)"
    r"\s+(\d{1,3})\s*[-–]\s*(\d{1,3})\b(?!\s*%)")
_EXCHANGE_TICKER_RE = re.compile(r"\b([A-Z]{1,5})\.(?:TO|V|CN|NE)\b")


def replace_mission_designators(text: str) -> str:
    """``Starlink 6-87`` -> ``Starlink six eighty-seven``; never a range."""
    def _desig(m: re.Match) -> str:
        return (f"{m.group(1)} {number_to_words(int(m.group(2)))} "
                f"{number_to_words(int(m.group(3)))}")
    return _MISSION_DESIGNATOR_RE.sub(_desig, text)


def spell_exchange_suffix_tickers(text: str) -> str:
    """``ZLAT.TO`` -> ``Z L A T``. The suffix is a data-vendor convention
    the digest keeps; the listener hears the letters."""
    return _EXCHANGE_TICKER_RE.sub(lambda m: " ".join(m.group(1)), text)


def replace_number_ranges(text: str) -> str:
    """Convert plain number ranges to spoken form.

    Examples:
        '10-20 dollars'  → 'ten to twenty dollars'
        '250–300'        → 'two hundred fifty to three hundred'
        '50-100'         → 'fifty to one hundred'

    Only matches when both sides are plain numbers (no currency symbol,
    which is handled by ``replace_price_ranges``).
    """
    def _num_range(m: re.Match) -> str:
        low_str, high_str = m.group(1), m.group(2)
        try:
            # A zero-padded right side is a part or catalogue code, never a
            # range: AI Chips Ep012 aired "one hundred to six hundred
            # fifty-two" for 100-000000652 (Oct 3 2026).
            if len(high_str) > 1 and high_str.startswith("0") and "." not in high_str:
                return m.group(0)
            low_val = float(low_str) if "." in low_str else int(low_str)
            high_val = float(high_str) if "." in high_str else int(high_str)
            # Only convert ranges where high > low (not subtraction)
            if high_val > low_val:
                return f"{number_to_words(low_val)} to {number_to_words(high_val)}"
        except ValueError:
            pass
        return m.group(0)

    # A launch designator is never a range: SpaceX Ep129 (2026-10-13)
    # aired "Starlink fifteen to twenty-five mission" for Starlink 15-25,
    # and "Group 6-87" had been "six to eighty-seven" on 38 committed
    # scripts. The group and the flight are spoken as two numbers.
    text = replace_mission_designators(text)
    # A Toronto-listed ticker ("ZLAT.TO", "IAG.TO") is spelled letter by
    # letter and loses its exchange suffix: Modern Investing Ep199 opened
    # on "ZLAT.TO" read as one word (90 committed scripts carry the form).
    text = spell_exchange_suffix_tickers(text)

    # Match digit-hyphen-digit ranges that aren't preceded by a currency
    # symbol (those are handled by replace_price_ranges). A digit glued
    # to a LETTER is a model number, not a range — M&A Ep167 (2026-09-08)
    # aired "Xeon Efive to two thousand six hundred ninety-six" for
    # E5-2696 and "DDRfour to two thousand one hundred thirty-three" for
    # DDR4-2133; those keep their hyphen for the server-side normaliser.
    # Oct 22 2026: a model NAME is not a range either. M&A Ep211 aired "On
    # Llama-three point one to eightB" for Llama-3.1-8B: the guard above
    # looked only at the character before the first number, which was a
    # hyphen. A number glued to a letter-and-hyphen or a dot on its left
    # (``Llama-3.1``, ``Qwen2.5``), or to a letter on its right (``8B``,
    # ``70B``), belongs to a name, and keeps its hyphen.
    text = re.sub(
        # The number is ``\d+(?:\.\d+)?``: ``\d+\.?\d*`` took a sentence's
        # full stop ("pages 10-20." lost its period, running two sentences
        # together) and backtracked into "two point five to three5%" for
        # 2.5-3.5%.
        r"(?<![$€£A-Za-z.\d])(?<![A-Za-z]-)(\d+(?:\.\d+)?)\s*[-–—]\s*(\d+(?:\.\d+)?)"
        r"(?!\d|\.\d)(?![A-Za-z])(?!\s*%)",
        _num_range,
        text,
    )
    return text


def replace_standalone_large_numbers(text: str) -> str:
    """Convert large standalone numbers to words for natural speech.

    Handles comma-separated numbers: '500,000' -> 'five hundred thousand'
    Only converts numbers that aren't part of other patterns (dates, prices, etc.).
    """
    def _large_num(m: re.Match) -> str:
        num_str = m.group(0).replace(",", "")
        try:
            val = int(num_str)
            if val > 999999:
                # Very large numbers: use millions/billions
                if val >= 1_000_000_000:
                    billions = val / 1_000_000_000
                    if billions == int(billions):
                        return f"{number_to_words(int(billions))} billion"
                    return f"{number_to_words(round(billions, 1))} billion"
                if val >= 1_000_000:
                    millions = val / 1_000_000
                    if millions == int(millions):
                        return f"{number_to_words(int(millions))} million"
                    return f"{number_to_words(round(millions, 1))} million"
            return number_to_words(val)
        except ValueError:
            return m.group(0)

    # Match numbers with commas (like 500,000) or large plain numbers
    text = re.sub(r"\b\d{1,3}(?:,\d{3})+\b", _large_num, text)
    return text


# ========================== MAIN PRONUNCIATION FIX FUNCTIONS ==========================

def apply_pronunciation_fixes(
    text: str,
    acronyms: Optional[Dict[str, str]] = None,
    hockey_terms: Optional[Dict[str, str]] = None,
    player_names: Optional[Dict[str, str]] = None,
    oilers_player_names: Optional[Dict[str, str]] = None,
    word_pronunciations: Optional[Dict[str, str]] = None,
    use_zwj: bool = False,
) -> str:
    """
    Apply dictionary-based pronunciation fixes to text.

    This is the original function preserved for backward compatibility.
    New code should prefer ``prepare_text_for_tts()`` which calls this
    internally along with all the other cleanup/expansion steps.
    """
    if acronyms is None:
        acronyms = COMMON_ACRONYMS
    if hockey_terms is None:
        hockey_terms = {}
    if player_names is None:
        player_names = {}
    if oilers_player_names is None:
        oilers_player_names = {}
    if word_pronunciations is None:
        word_pronunciations = WORD_PRONUNCIATIONS

    all_player_names = {**player_names, **oilers_player_names}
    ZWJ = "\u2060" if use_zwj else " "

    # Fix acronyms (whole words only)
    # Acronyms whose uppercase form collides with a common lowercase English
    # word must be matched case-sensitively so "us", "led", "dot", "ice",
    # "who", "dart", "psyche", etc. are not mangled.
    _CASE_SENSITIVE_ACRONYMS = {
        "WHO", "US", "LED", "DOT", "DOE", "COO", "SEC",
        "ICE", "DART", "PSYCHE",
        # Oct 3 2026: "Kim Jong-Un" aired as "Kim Jong-U N" on the Asia
        # Pacific, Europe and Top World desks, and "un-American" read
        # "U N American" — the United Nations is always written "UN".
        "UN",
        # Oct 10 2026: "Pope Leo XIV" aired as "Pope Elio XIV" on the North
        # America desk — "Leo" matched the LEO (low Earth orbit) acronym.
        "LEO", "GEO",
        # Oct 16 2026: "MoM" matched "Mom" — Vancouver Ep024 aired "a month
        # over month-and-pop buyer", and Привет, Русский! taught "моя мама"
        # as "my month over month" (Ep054, 057, 064, 066). The ratio
        # shorthands only ever mean themselves in their own case; "ROE"
        # is also "Roe v. Wade" and salmon roe, "AR" sits inside "Sa'ar",
        # "ML" is a millilitre.
        "MoM", "YoY", "QoQ", "ROE", "ATH", "AR", "ML",
    }
    for acronym, spelled in acronyms.items():
        if acronym in _CASE_SENSITIVE_ACRONYMS:
            pattern = rf"(?<!\w){re.escape(acronym)}(?!\w)"
            flags = 0
        else:
            pattern = rf"(?<!\w){re.escape(acronym)}(?!\w)"
            flags = re.IGNORECASE

        if " " in spelled or "-" in spelled or "." in spelled:
            # Already formatted with separators — use verbatim
            replacement = spelled
        elif spelled == acronym:
            # Identity mapping — TTS handles this word naturally, skip
            continue
        elif not spelled.isupper():
            # Mixed/lowercase = word pronunciation (e.g., "nassa", "sass") — use verbatim
            replacement = spelled
        elif use_zwj:
            replacement = ZWJ.join(list(spelled))
        else:
            replacement = " ".join(list(spelled))
        text = re.sub(pattern, replacement, text, flags=flags)

    # Fix hockey terms (phrases)
    for term, phrase in hockey_terms.items():
        pattern = rf"(?<!\w){re.escape(term)}(?!\w)"
        text = re.sub(pattern, phrase, text, flags=re.IGNORECASE)

    # Fix player names
    for name, pronunciation in all_player_names.items():
        pattern = rf"(?<!\w){re.escape(name)}(?!\w)"
        text = re.sub(pattern, pronunciation, text, flags=re.IGNORECASE)

    # Fix word pronunciations
    for word, pronunciation in word_pronunciations.items():
        pattern = rf"(?<!\w){re.escape(word)}(?!\w)"
        text = re.sub(pattern, pronunciation, text, flags=re.IGNORECASE)

    return text


def prepare_text_for_tts(
    text: str,
    *,
    # Dictionary overrides
    extra_acronyms: Optional[Dict[str, str]] = None,
    skip_acronyms: Optional[set] = None,
    extra_words: Optional[Dict[str, str]] = None,
    # Feature toggles
    do_clean: bool = True,
    do_currency: bool = True,
    do_percentages: bool = True,
    do_dates: bool = True,
    do_times: bool = True,
    do_timezones: bool = True,
    do_episodes: bool = True,
    do_ordinals: bool = True,
    do_roman: bool = True,
    do_quarters: bool = True,
    do_units: bool = True,
    do_large_numbers: bool = True,
    do_k_numbers: bool = True,
    do_scientific: bool = True,
    do_acronyms: bool = True,
) -> str:
    """Prepare raw script text for TTS synthesis.

    This is the recommended single entry point. It applies all cleanup
    and pronunciation fixes in the correct order so that each show script
    only needs one call.

    Processing order:
      1. Text cleanup (emojis, markdown, URLs, unicode, handles)
      2. Structural fixes (parens, abbreviations, ampersands, versus, approx)
      3. Financial notation (signed currency, price ranges, hashtags)
      4. Number/value expansion (k-numbers, currency, percentages, dates, ...)
      5. Leftover signed numbers (bare +/- that survived earlier passes)
      6. Multiplier notation (2x, 10x)
      7. Dictionary-based pronunciation fixes (acronyms, proper names)
      8. Final whitespace cleanup

    Args:
        text: Raw episode script text (may contain markdown, emojis, URLs).
        extra_acronyms: Additional acronyms to add to the defaults.
        skip_acronyms: Acronym keys to remove from the defaults (e.g. {"ICE"}).
        extra_words: Additional word pronunciations to add to the defaults.
        do_*: Toggle individual processing steps on/off.

    Returns:
        Text ready to send to ElevenLabs TTS.
    """
    if not text:
        return text

    # ── 1. Text cleanup (remove artifacts TTS shouldn't see) ──
    if do_clean:
        text = clean_text_for_tts(text)

    # ── 2. Structural fixes (before value conversion) ──
    # Strip parentheses around financial values so handlers can process them
    text = strip_financial_parentheses(text)
    # Expand common abbreviations (e.g., i.e., etc., Inc., w/)
    text = replace_common_abbreviations(text)
    # Standalone & → "and" (compound forms like R&D handled by acronym dict)
    text = replace_standalone_ampersand(text)
    # r/subreddit → "the <name> subreddit" (before any slash handling)
    text = replace_subreddit_paths(text)
    # vs. / vs → "versus"
    text = replace_versus(text)
    # ~ prefix → "approximately"
    text = replace_approximate(text)
    # #1, #2 → "number one", "number two"
    text = replace_hashtag_numbers(text)

    # ── 3. Financial notation (before standard currency handler) ──
    # Canadian dollar prefix FIRST — converts "C$39,490" to
    # "39,490 Canadian dollars" so the downstream USD handler
    # doesn't mis-parse it and strand the "C" syllable.
    # See replace_canadian_currency() docstring for the operator-
    # caught bug this prevents (TST Ep471, May 13 2026).
    if do_currency:
        text = replace_canadian_currency(text)
    # Signed currency next: +$1.11 → "up $1.11", -$5.75 → "down $5.75"
    # Must run BEFORE price ranges so "-$5.75" isn't misread as a range endpoint.
    if do_currency:
        text = replace_signed_currency(text)
    # Price ranges: $350-$400 → "three fifty to four hundred dollars"
    if do_currency:
        text = replace_price_ranges(text)
    # Plain number ranges: 10-20 → "ten to twenty" (after price ranges,
    # before signed numbers so hyphens aren't misread as negatives)
    text = replace_number_ranges(text)

    # ── 4. Number/value expansions ──
    # Order matters: currency before percentages, large numbers before units.
    if do_k_numbers:
        text = replace_large_numbers_with_k(text)
    # GPU model numbers before the generic number expansion ("RTX 5090"
    # is "fifty ninety", not "five thousand ninety" — M&A Ep166).
    text = replace_gpu_model_numbers(text)

    if do_currency:
        text = replace_currency(text)

    if do_percentages:
        text = replace_percentages(text)

    # ── 5. Leftover signed numbers (bare +1.11 / -2.50 not caught above) ──
    text = replace_signed_numbers(text)

    if do_dates:
        text = replace_dates(text)

    if do_times:
        text = replace_times(text)

    if do_timezones:
        text = replace_timezones(text)

    if do_episodes:
        text = replace_episode_numbers(text)

    if do_quarters:
        text = replace_quarter_notation(text)

    if do_roman:
        text = replace_roman_numerals(text)

    if do_ordinals:
        text = replace_ordinal_numbers(text)

    if do_scientific:
        text = replace_scientific_designations(text)

    if do_large_numbers:
        text = replace_standalone_large_numbers(text)

    if do_units:
        text = replace_units(text)

    # ── 6. Multiplier notation (after numbers are expanded) ──
    text = replace_multiplier_notation(text)

    # ── 7. Dictionary-based pronunciation fixes ──
    if do_acronyms:
        acronyms = dict(COMMON_ACRONYMS)
        if extra_acronyms:
            acronyms.update(extra_acronyms)
        if skip_acronyms:
            for key in skip_acronyms:
                acronyms.pop(key, None)

        words = dict(WORD_PRONUNCIATIONS)
        if extra_words:
            words.update(extra_words)

        text = apply_pronunciation_fixes(
            text,
            acronyms=acronyms,
            word_pronunciations=words,
        )

    # ── 8. Post-acronym cleanup ──
    # Slashes to spaces (after acronyms so P/E → "P to E" is preserved)
    text = replace_slashes(text)
    # Expanded acronyms followed by hyphens: "A I-powered" → "A I powered"
    # Matches spaced-letter expansions (A I, E V, M L, etc.) before a hyphen.
    text = re.sub(r"([A-Z](?: [A-Z])+)-(\w)", r"\1 \2", text)

    # ── 8b. A number spelled out at the start of a sentence keeps the
    # sentence's capital (AI Chips Ep2: "...Scalable Unit. one thousand one
    # hundred fifty-two NVIDIA chips..." — the digit expansion is lower-case
    # and nothing upstream re-capitalised it).
    text = re.sub(
        r"(^|[.!?]\s+|\n\s*)(one|two|three|four|five|six|seven|eight|nine|ten|"
        r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|"
        r"nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
        r"hundred|thousand|million|billion|trillion|zero|half|a quarter)\b",
        lambda m: m.group(1) + m.group(2)[0].upper() + m.group(2)[1:],
        text,
    )

    # ── 9. Final whitespace cleanup ──
    text = re.sub(r"  +", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
