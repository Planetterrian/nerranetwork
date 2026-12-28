"""Caption text spelled the way the script spells it (Dec 1 2026).

The long-form caption track is Whisper's transcript of the episode audio,
word for word. The audio is the script read aloud, so where Whisper
mishears a name the caption shows the mishearing while the script that was
read had it right. Across the last 317 English episodes the captions wrote
the network's own name as "Narin", "Narra" or "Narrow" more than 300 times,
"nerranetwork.com" as "NarinNetwork .com", Teslarati as "Tesla Roddy",
Cybertruck as "cyber truck", Optimus as "optimist" and David Eby as
"E .B.".

Here the Whisper words are aligned with the reader script
(``*_reader.txt``, the script as written, before any pronunciation
respelling) and a short run of Whisper words takes the script's spelling
when, and only when, it is clearly a name:

* the script side carries a capital letter (a proper noun, a brand, a
  product) and the two sides do not already read the same once case,
  spaces and punctuation are ignored;
* neither side carries a digit (Whisper's "$920 million" reads better than
  the script's spelled-out number), unless the script writes the same digits
  inside a name ("Quen 3" is Qwen3, "high 4.1" is Hy4.1);
* the script side is not a spelled letter run ("T S L A");
* both runs are at most four words.

A name that was heard right but written in another shape takes the script's
too: "chat GPT" is ChatGPT, "OmniView" is Omni View, "starlink" is Starlink.

Any other run takes the script's words when it sounds like them
(``engine.same_sounds``): "cord or" is corridor, "wrote" is rode, and the
English half of a Russian lesson is not written in Russian letters.

Everything else keeps Whisper's words, and the timings are never touched: a
corrected name occupies the first word's slot, a corrected run is laid over the
slots it was heard in. A run that sounds otherwise ("the"/"a") is never
swapped, because there the audio itself may differ from the script.
``youtube.caption_script_text`` switches it all off.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from typing import List, Optional, Sequence, Tuple

from engine.same_sounds import alike, is_lesson, lay_over

MAX_RUN = 4
# Letters are any script's letters: an ASCII-only class split "Montréal" into
# "Montr" + "al" and the first caption day (Dec 2 2026) shipped "Montr al",
# "ric Duhaime" and "Jyv skyl" on Top World and Planetterrian.
_TOKEN = re.compile(r"[^\W_][\w'’.\-]*[^\W_]|[^\W_]")
_TRAIL = ".,;:!?\"')”"
_LEAD = "\"'(“‘"


def _norm(text: str) -> str:
    """Lowercase letters and digits with accents folded ("Montréal" and
    Whisper's "Montreal" read the same, so neither is swapped)."""
    folded = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in folded if c.isalnum() and not unicodedata.combining(c)
                   and c != "_")


#: What the English letters are called when a script spells a ticker for the
#: voice (``shows/pronunciation_map.yaml``: SPCX is read "Ess Pee See Ex").
_LETTER_NAMES = {
    "Ay": "A", "Bee": "B", "Cee": "C", "See": "C", "Dee": "D", "Ee": "E",
    "Eff": "F", "Gee": "G", "Aitch": "H", "Eye": "I", "Jay": "J", "Kay": "K",
    "El": "L", "Ell": "L", "Em": "M", "En": "N", "Oh": "O", "Pee": "P",
    "Cue": "Q", "Queue": "Q", "Ar": "R", "Arr": "R", "Ess": "S", "Tee": "T",
    "You": "U", "Vee": "V", "Ex": "X", "Wye": "Y", "Why": "Y", "Zee": "Z",
    "Zed": "Z",
}
_NAMED_LETTERS = re.compile(
    r"\b(?:%s)(?: (?:%s)){2,}\b" % (("|".join(sorted(_LETTER_NAMES, key=len, reverse=True)),) * 2))


def letters_written(script: str) -> str:
    """*script* with a ticker spelled for the voice put back as it is written:
    a viewer reads SPCX, never "Ess Pee See Ex"."""
    return _NAMED_LETTERS.sub(
        lambda m: "".join(_LETTER_NAMES[w] for w in m.group(0).split()), script or "")


def script_tokens(script: str) -> List[str]:
    return _TOKEN.findall(script or "")


def _signs_and_gaps(script: str) -> Tuple[List[str], List[bool]]:
    """For each script token: the token with the sign after it ("sensor,"),
    and whether nothing but a space parts it from the one before."""
    signed, apart, end = [], [], 0
    for m in _TOKEN.finditer(script or ""):
        sign = re.match(r"[\"'”’)]*([.,;:!?…]?)", script[m.end():m.end() + 6])
        signed.append(m.group() + sign.group(1))
        apart.append(script[end:m.start()].isspace())
        end = m.end()
    return signed, apart


def _initial_flags(script: str) -> List[bool]:
    """For each script token, whether it opens a sentence (its capital then
    says nothing about a name: "Do", "An")."""
    flags: List[bool] = []
    prev_end = 0
    text = script or ""
    for m in _TOKEN.finditer(text):
        before = text[prev_end:m.start()]
        opens = not flags or bool(re.search(r"[.?!:\n]\s*[-–—]?\s*[\"'“«„(]*\s*$", before)) \
            or (flags and text[max(0, m.start() - 2):m.start()].strip() == "" and
                bool(re.search(r"[.?!]$", text[:m.start()].rstrip())))
        flags.append(bool(opens))
        prev_end = m.end()
    return flags


def _names_elsewhere(tokens: Sequence[str], initial: Sequence[bool]) -> frozenset:
    """Words of the script that carry a capital in the middle of a sentence
    and are never written without one: names, wherever they stand.

    A name opening a sentence was never respelled, because its capital could
    be the sentence's own: "Kutryk has now logged ..." was captioned
    "Kutrick" three lines after "Joshua Kutryk" had been put right."""
    capital, small = set(), set()
    for token, opens in zip(tokens, initial):
        if token[:1].islower():
            small.add(_norm(token))
        elif not opens and token[:1].isupper():
            capital.add(_norm(token))
    return frozenset(capital - small)


def _is_name(token: str, initial: bool) -> bool:
    if re.search(r"[a-z]\.(com|org|net|ca|io|ai)$", token.lower()):
        return True   # a web address ("nerranetwork.com")
    if not any(c.isupper() for c in token):
        return False
    if initial and token[:1].isupper() and token[1:] == token[1:].lower():
        return False   # an ordinary word opening a sentence
    return True


def _letter_run(tokens: Sequence[str]) -> bool:
    return sum(1 for t in tokens if len(t) == 1 and t.isalpha()) >= 2


def _digits(tokens: Sequence[str]) -> str:
    return re.sub(r"\D", "", "".join(tokens))


def _same_number_in_a_name(ws: Sequence[str], ss: Sequence[str]) -> bool:
    """The script writes the digits Whisper heard inside a name: "Quen 3" /
    "Qwen3", "Climethal 111" / "CLIMB THAL-111". The number itself is never
    what a swap changes, and a plain number is not a name."""
    return _digits(ws) == _digits(ss) and any(
        t[:1].isalpha() and re.search(r"\d", t) and any(c.isupper() for c in t)
        for t in ss)


def _takes_script(ws: Sequence[str], ss: Sequence[str],
                  initial: Sequence[bool], dub: bool = False) -> bool:
    if not ws or not ss or len(ws) > MAX_RUN or len(ss) > MAX_RUN:
        return False
    if len(_norm("".join(ss))) < 2:
        return False   # one letter is never worth a swap ("-wide" / "Y")
    if (any(re.search(r"\d", t) for t in list(ws) + list(ss))
            and (dub or not _same_number_in_a_name(ws, ss))):
        return False
    if _letter_run(ss):
        return False
    if not any(_is_name(t, f) for t, f in zip(ss, initial)):
        return False
    a, b = _norm("".join(ws)), _norm("".join(ss))
    if a == b or a == b + "s" or b == a + "s":
        return False   # same word, or only a possessive/plural apart
    return True


#: Capitals a name keeps wherever it stands: "ChatGPT", "xAI", "GLP-1".
_INNER_CAPITAL = re.compile(r"[^\W\d_A-Z][A-Z]|[A-Z]{2}")
#: A capital on one of these is a title's or a quotation's, never a name's.
_SMALL_WORDS = frozenset(
    "a an and are as at be but by can did do does for from had has have he her "
    "his how if in into is it its my no nor not now of off on or our out over "
    "she so than that the their them then there these they this to up was we "
    "were what when where which who why will with yes you your".split())
#: "U.S.", "J.D.", "U.S.-led": Whisper and the scripts write these both ways.
_DOTTED = re.compile(r"(?:[^\W\d_]\.)+[^\W\d_]?(?:[-'][\w'-]+)?")


def _plain(text: str) -> str:
    """Accents folded and one kind of apostrophe: neither is worth a swap."""
    folded = unicodedata.normalize("NFKD", text.replace("’", "'"))
    return "".join(c for c in folded if not unicodedata.combining(c))


def _lost_shape(ws: Sequence[str], ss: Sequence[str],
                initial: Sequence[bool]) -> bool:
    """The same letters, but the name is not written as the script writes it.

    In the last 209 English episodes of December 2026 the captions had
    ChatGPT as "chat GPT" 50 times, the network's own Omni View as "OmniView"
    40 times and GLP-1 as "GLP1" or "glp-1" 60 times, and some twenty names an
    episode without their capital: "starlink", "super heavy", "vancouver". A
    dotted initialism ("US" for the script's "U.S.") and an accent are
    Whisper's to write, and so is a token that begins or ends on a sign ("S" +
    "&P", "Al" + "-Jazeera", "C++"), which the script's token leaves out."""
    if not ws or not ss or len(ws) > MAX_RUN or len(ss) > MAX_RUN:
        return False
    if _norm("".join(ws)) != _norm("".join(ss)) or _letter_run(ss):
        return False
    if not any(_is_name(t, f) for t, f in zip(ss, initial)):
        return False
    from engine.captions import join_split_text
    heard = _plain(join_split_text(" ".join(ws)).strip(_TRAIL + _LEAD))
    shown = _plain(" ".join(ss))
    if heard == shown or not (heard[:1].isalnum() and heard[-1:].isalnum()):
        return False
    if _DOTTED.fullmatch(heard) or _DOTTED.fullmatch(shown):
        return False
    return (heard.lower() != shown.lower() or bool(_INNER_CAPITAL.search(shown))
            or _lost_capital(heard, shown))


def _lost_capital(heard: str, shown: str) -> bool:
    return (heard[:1].islower() and shown[:1].isupper()
            and heard.lower() == shown.lower() and heard not in _SMALL_WORDS)


def _own_sign(before: str, heard: str, written: str, apart: bool) -> bool:
    """A capital or a hyphen that is Whisper's alone, on a word the script
    writes plainly: "while Crude Oil rose", "top" + "-world". A capital after
    the end of a sentence belongs to the sentence."""
    if heard[:1] == "-":
        return apart and heard[1:].lower() == written.lower()
    return (heard[:1].isupper() and written[:1].islower()
            and heard.lower() == written.lower()
            and not re.search(r"[.!?:…]\W*$", before))


def _sounds_like(ws: Sequence[str], ss: Sequence[str], dub: bool = False) -> bool:
    """The script's words, heard as others that sound the same. A figure stays
    Whisper's, a hyphen is no reason to swap, and a dub's script is trusted for
    plain words only: it writes a name or a number for the voice."""
    from engine.captions import join_split_text

    heard, shown = join_split_text(" ".join(ws)).strip(_TRAIL + _LEAD), " ".join(ss)
    if (re.search(r"\d", heard + shown) or _letter_run(ss) or not alike(ws, ss)
            or _DOTTED.fullmatch(heard) or _DOTTED.fullmatch(shown)):
        return False
    if dub and not all(re.fullmatch(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", t)
                       and t == t.lower() for t in ss):
        return False
    a, b = _norm(heard), _norm(shown)
    if a == b:
        return False   # "Tesla's" for Tesla: either may be what was said
    return not ((a == b + "s" or b == a + "s") and any(t[:1].isupper() for t in ss))


_EN_NUMBERS = frozenset(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty "
    "sixty seventy eighty ninety hundred thousand million billion trillion first "
    "second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth "
    "thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth "
    "twentieth thirtieth twenties thirties forties fifties sixties seventies eighties "
    "nineties and oh point per cent percent dollars dollar cents".split())
_HEARD_NUMBER = re.compile(r"\W*\d[\d.,:]*(?:%|st|nd|rd|th|s|am|pm)?\W*", re.I)


def _same_number(ws: Sequence[str], ss: Sequence[str]) -> Tuple[int, int]:
    """How many words of each side are the number both runs open on: "28.
    Veer's" for "twenty-eighth VIIRS" is a number and then a name, and the
    number alone kept the name as it was heard. A script's "GPT-six point
    three" cannot be parted from its name."""
    def of_number(token):
        return [p in _EN_NUMBERS for p in token.lower().split("-")]

    a = b = 0
    while a < len(ws) and _HEARD_NUMBER.fullmatch(ws[a]):
        a += 1
    while b < len(ss) and all(of_number(ss[b])):
        b += 1
    parted = a and b and not (b < len(ss) and any(of_number(ss[b])))
    return (a, b) if parted else (0, 0)


def _spread(ws: Sequence[str], shown: Sequence[str]) -> List[str]:
    """The words *shown* laid over the slots of *ws*, each in the slot its
    middle falls in when both are read letter by letter. The first slot always
    has a word, so the run starts when it is heard."""
    slots = [max(1, len(_norm(w))) for w in ws]
    sizes = [max(1, len(_norm(w))) for w in shown]
    scale = sum(slots) / sum(sizes)
    out: List[List[str]] = [[] for _ in ws]
    done, slot, edge = 0, 0, slots[0]
    for word, size in zip(shown, sizes):
        while (done + size / 2) * scale > edge and slot < len(slots) - 1 and out[0]:
            slot += 1
            edge += slots[slot]
        out[slot].append(word)
        done += size
    return [" ".join(words) for words in out]


def _runs_apart(before: Sequence[str], after: Sequence[str]) -> List[Tuple[str, str]]:
    """The runs of words that read otherwise after a correction."""
    runs: List[Tuple[List[str], List[str]]] = []
    apart = False
    for a, b in zip(before, after):
        if _norm(a) == _norm(b):
            apart = False
            continue
        if not apart:
            runs.append(([], []))
        apart = True
        runs[-1][0].append(a.strip())
        runs[-1][1].append(b.strip())
    return [(" ".join(a), " ".join(filter(None, b))) for a, b in runs]


# Dec 8 2026 (translated shows review): the French dub's caption track is
# Whisper's transcript, and Whisper "base" heard French numbers ten off: 18
# of 84 episode numbers (TST 661-669 captioned 671-679), about 40 of ~200
# years (2027 -> 2017), one closing price (393 for 383). The dub script spells
# every number out, so a single digit group Whisper wrote against a run of
# French number words in the script takes the script's VALUE (still digits).
# A run the parser cannot read, or two digit groups (a decimal), is left
# alone. French only: the Russian script declines its numbers.
_FR_NUMBER_WORDS = {
    "zéro", "zero", "un", "une", "deux", "trois", "quatre", "cinq", "six", "sept",
    "huit", "neuf", "dix", "onze", "douze", "treize", "quatorze", "quinze",
    "seize", "vingt", "trente", "quarante", "cinquante", "soixante", "cent",
    "mille", "et",
}
_FR_VALUES: Optional[dict] = None
MAX_NUMBER_RUN = 7


def _fr_number_key(text: str) -> str:
    parts = re.split(r"[\s\-]+", (text or "").lower().strip())
    norm = [p[:-1] if p in ("vingts", "cents", "milles") else p for p in parts if p]
    return " ".join(norm)


def french_number_value(tokens: Sequence[str]) -> Optional[int]:
    """0..9999 from French number words, or None."""
    global _FR_VALUES
    if _FR_VALUES is None:
        from engine.translate import french_cardinal
        _FR_VALUES = {_fr_number_key(french_cardinal(n)): n for n in range(10000)}
    return _FR_VALUES.get(_fr_number_key(" ".join(tokens)))


def _fr_number_prefix(ss: Sequence[str]) -> int:
    k = 0
    for t in ss:
        if all(p in _FR_NUMBER_WORDS or p in ("vingts", "cents")
               for p in re.split(r"[\-]+", t.lower()) if p):
            k += 1
        else:
            break
    return k


def _number_fix(ws: Sequence[str], ss: Sequence[str],
                after: Sequence[str] = ()) -> Optional[str]:
    if not ws or len(ws) > MAX_NUMBER_RUN:
        return None
    joined = " ".join(ws)
    groups = re.findall(r"\d[\d\u202f\u00a0 ]*\d|\d", joined)
    if len(groups) != 1:
        return None
    k = _fr_number_prefix(ss)
    if k == 0 or k > MAX_NUMBER_RUN or len(ss) - k > 1:
        return None
    # Dec 26 2026: the number may go on past the words read here. "Le 143e
    # lancement" («cent quarante-troisième») was captioned "100e", and
    # "151 $ et" («cent cinquante et un», its "et" matched elsewhere) "150 $".
    rest = [t.lower() for t in list(ss[k:]) + list(after)][:2]
    if rest and (rest[0].endswith("ième") or rest[0] in _FR_NUMBER_WORDS - {"et"}
                 or (rest[0] == "et" and rest[1:2] in (["un"], ["une"], ["onze"]))):
        return None
    value = french_number_value(ss[:k])
    if value is None:
        return None
    heard = int(re.sub(r"\D", "", groups[0]))
    if heard == value:
        return None
    return joined.replace(groups[0], str(value), 1)


# Dec 26 2026: what a dub script writes FOR THE VOICE is not what a viewer
# should read. The Russian script spells acronyms by sound («Эф-Эс-Ди»,
# «Джей-Дабл-Ю-Эс-Ти») and transliterates brands («Спейс-Экс»), and the
# French one letter by letter ("J-P-L", "Phys point org"). Measured on 64
# episodes per language (Dec 10-25), 926 of 1,905 Russian swaps replaced a
# name Whisper had written correctly in Latin letters with its sounded form.
_RU_LETTER_SOUNDS = {
    "эй": "A", "би": "B", "си": "C", "ди": "D", "и": "E", "эф": "F", "джи": "G",
    "эйч": "H", "ай": "I", "джей": "J", "кей": "K", "эл": "L", "эм": "M",
    "эн": "N", "о": "O", "пи": "P", "кью": "Q", "ар": "R", "эс": "S", "ти": "T",
    "ю": "U", "ви": "V", "дабл": "W", "экс": "X", "икс": "X", "уай": "Y",
    "зет": "Z", "зи": "Z",
}
_RU_LONE_LETTERS = {"игрек": "Y", "икс": "X"}
_ACRONYM_CASE = {"XAI": "xAI"}
_LATIN = re.compile(r"[A-Za-z]")
_CYRILLIC = re.compile(r"[А-Яа-яЁё]")


def letters_from_sounds(token: str) -> Optional[str]:
    """«Эф-Эс-Ди», "F-S-D" or "l'O-N-U" as the acronym it spells ("FSD",
    "l'ONU"), else None."""
    elided = re.match(r"(?:[cdjlmnst]|qu)['’](?=[A-Z]-)", token or "", re.IGNORECASE)
    article = elided.group() if elided else ""
    parts = [p for p in re.split(r"-", (token or "")[len(article):].strip(_TRAIL)) if p]
    if len(parts) < 2:
        return None
    if all(re.fullmatch(r"[A-Z]", p) for p in parts):
        word = "".join(parts)
        return article + _ACRONYM_CASE.get(word, word)
    out: List[str] = []
    k = 0
    while k < len(parts):
        low = parts[k].lower()
        letter = _RU_LETTER_SOUNDS.get(low)
        if letter is None:
            return None
        if low == "дабл":   # «Дабл-Ю» is one letter
            if k + 1 >= len(parts) or parts[k + 1].lower() != "ю":
                return None
            k += 1
        out.append(letter)
        k += 1
    word = "".join(out)
    return _ACRONYM_CASE.get(word, word)


def _letters_joined(words: List[str], swaps: List[Tuple[str, str]]) -> None:
    """Three letters or more still written one by one ("T-S-L-A", in one slot
    or in four; «эф-эс-ди») become the word a viewer knows, in place."""
    i = 0
    while i < len(words):
        k = i + 1
        while k < len(words) and not words[k].startswith(" "):
            k += 1
        text = "".join(words[i:k])
        core = text.strip().strip(_TRAIL + _LEAD + "«»")
        word = letters_from_sounds(core) if core.count("-") >= 2 else None
        if word:
            words[i:k] = [text.replace(core, word, 1)] + [""] * (k - i - 1)
            swaps.append((core, word))
        i = k


#: A web address said word by word, in the hosts the dubs name most.
_SPOKEN_ADDRESS = re.compile(
    r"(?<![\w-])([\w-]+) (?:точка|point) (ком|орг|com|org|net|ca|io|ai|fr)(?![\w-])",
    re.IGNORECASE)
_RU_HOSTS = {"физ": "Phys", "икс": "x", "спейс": "Space", "спэйс": "Space",
             "тесланорт": "TeslaNorth"}
_OWN_HOST = re.compile(r"н[еэ]рр[аэ]н[еэ]тв[оеё]рк", re.IGNORECASE)
#: "Это «Тесла Шортс Тайм», выпуск семьсот восьмой."
_EPISODE_LINE = re.compile(
    r"^((?:Это|Ici|C['’]est) .{3,60}?(?:выпуск|эпизод|épisode)(?: номер| numéro)? )"
    r"([^.,!?\n]+)", re.MULTILINE)
_RU_ORDINALS: Optional[dict] = None


def _address_read(m: "re.Match") -> str:
    host, tld = m.group(1), m.group(2).lower()
    if _CYRILLIC.search(host):
        host = "nerranetwork" if _OWN_HOST.fullmatch(host) else _RU_HOSTS.get(host.lower())
    elif host.lower() in _FR_NUMBER_WORDS:
        host = None   # "planet quatre cinq huit neuf point org"
    else:
        host = letters_from_sounds(host) or host
    return f"{host}.{ {'ком': 'com', 'орг': 'org'}.get(tld, tld)}" if host else m.group(0)


def _episode_read(m: "re.Match") -> str:
    global _RU_ORDINALS
    said = m.group(2).strip()
    value = french_number_value(said.split()) or russian_number_value(said.split())
    if value is None:
        if _RU_ORDINALS is None:
            from engine.translate import russian_ordinal
            _RU_ORDINALS = {russian_ordinal(n): n for n in range(1, 3000)}
        value = _RU_ORDINALS.get(said.lower())
    return m.group(1) + str(value) if value else m.group(0)


def as_read(script: str) -> str:
    """A dub's script with the show's name, the episode number and the web
    addresses as a viewer reads them.

    Dec 28 2026: the voice is given «Это «Тесла Шортс Тайм», выпуск семьсот
    восьмой», and the first line of every Russian Tesla Short was captioned
    "Это Тесла Short-Stime, выпуск 700-8". In December's 204 dub tracks the
    show's own name was wrong in 62."""
    from engine.translate import DUB_SHOW_NAMES_ON_SCREEN

    for sounded, name in DUB_SHOW_NAMES_ON_SCREEN.items():
        script = re.sub(re.escape(sounded), name, script, flags=re.IGNORECASE)
    script = _EPISODE_LINE.sub(_episode_read, script)
    script = _SPOKEN_ADDRESS.sub(_address_read, script)
    return re.sub(r"(?<=Phys\.org )сп[еэ]йс\b", "Space", script, flags=re.IGNORECASE)


def _own_words(script: str) -> frozenset:
    """Which tokens of a dub's script (:func:`as_read`) are the show's own name
    or the line with it and the episode number. The voice reads them out every
    day, so what was heard there instead is a mishearing."""
    from engine.translate import DUB_SHOW_NAMES_ON_SCREEN

    names = "|".join(map(re.escape, set(DUB_SHOW_NAMES_ON_SCREEN.values())))
    spans = [m.span() for m in re.finditer(names, script)]
    spans += [m.span() for m in _EPISODE_LINE.finditer(script) if m.group(2).isdigit()]
    return frozenset(i for i, m in enumerate(_TOKEN.finditer(script))
                     if any(a <= m.start() < b for a, b in spans))


def _on_screen(ws: Sequence[str], ss: Sequence[str],
               signed: Optional[Sequence[str]] = None) -> Optional[str]:
    """The dub script's run *ss* (*signed*, with the signs between its words)
    as a viewer should read it, or ``None`` when Whisper's own words *ws* are
    the better spelling."""
    if any(re.fullmatch(r"[A-Za-z]['’][A-Z]", t) for t in ss):
        return None   # "l'E" is a cut-off letter run, not a name
    toks = [letters_from_sounds(t) or t for t in ss]
    if len(toks) == 1:
        toks = [_RU_LONE_LETTERS.get(toks[0].lower(), toks[0])]
    from engine.translate import restore_brand_names
    rep = restore_brand_names(" ".join(
        shown + sign[len(t):] for shown, t, sign in zip(toks, ss, signed or ss)))
    if re.search(r"\bточка\b", rep, re.IGNORECASE):
        return None
    heard = " ".join(ws)
    if _LATIN.search(heard) and not _CYRILLIC.search(heard) and _CYRILLIC.search(rep) \
            and "nerranetwork.com" not in rep:
        return None   # "SpaceX Daily" is never rewritten «Спейс-Экс Дейли»
    return rep


# Russian numbers. Whisper writes «29 1990 долларов» for «двадцать девять
# тысяч девятьсот девяносто», and a Short was titled «…стоит 1990 долларов»
# (Tesla, Dec 19 2026). The script's words are read back as digits. A year
# («две тысячи тридцать шестой») ends in an ordinal, which is not read.
_RU_UNITS = {
    1: "один одна одно одного одной одну одному одним", 2: "два две двух двум двумя",
    3: "три трёх трех трём трем", 4: "четыре четырёх четырех четырём четырем",
    5: "пять пяти", 6: "шесть шести", 7: "семь семи", 8: "восемь восьми",
    9: "девять девяти", 10: "десять десяти", 11: "одиннадцать одиннадцати",
    12: "двенадцать двенадцати", 13: "тринадцать тринадцати",
    14: "четырнадцать четырнадцати", 15: "пятнадцать пятнадцати",
    16: "шестнадцать шестнадцати", 17: "семнадцать семнадцати",
    18: "восемнадцать восемнадцати", 19: "девятнадцать девятнадцати",
    20: "двадцать двадцати", 30: "тридцать тридцати", 40: "сорок сорока",
    50: "пятьдесят пятидесяти", 60: "шестьдесят шестидесяти",
    70: "семьдесят семидесяти", 80: "восемьдесят восьмидесяти",
    90: "девяносто девяноста", 100: "сто ста", 200: "двести двухсот",
    300: "триста трёхсот трехсот", 400: "четыреста четырёхсот четырехсот",
    500: "пятьсот пятисот", 600: "шестьсот шестисот", 700: "семьсот семисот",
    800: "восемьсот восьмисот", 900: "девятьсот девятисот",
}
_RU_NUMBER = {w: n for n, ws in _RU_UNITS.items() for w in ws.split()}
_RU_THOUSAND = {"тысяча", "тысячи", "тысяч", "тысячу"}
#: A script word that means the number goes on in a form not read here: an
#: ordinal, a fraction, a half.
_RU_NUMBERISH = re.compile(
    r"^(?:перв|втор|трет|четв[её]рт|пят|шест|седьм|восьм|девят|десят|сот|тысяч|"
    r"одинн|двен|трин|четырн|семн|семид|двадц|тридц|сорок|девян|цел|с половиной|"
    r"и$|на$)", re.IGNORECASE)
_RU_SPLIT_TENS = re.compile(r"(?<![\d-])([2-9])0-([1-9])(?![\d-])")


def russian_number_value(tokens: Sequence[str]) -> Optional[int]:
    """0..999,999 from Russian number words (nominative or genitive)."""
    def _group(ts: Sequence[str]) -> Optional[int]:
        total, floor = 0, 1000
        for t in ts:
            n = _RU_NUMBER.get(t)
            if n is None:
                return None
            size = 100 if n >= 100 else 10 if n >= 20 else 1
            if size >= floor or (n in range(10, 20) and floor <= 10):
                return None
            total, floor = total + n, size
        return total
    low = [t.lower() for t in tokens]
    if not low:
        return None
    cuts = [i for i, t in enumerate(low) if t in _RU_THOUSAND]
    if len(cuts) > 1:
        return None
    if not cuts:
        return _group(low)
    head, tail = low[:cuts[0]], low[cuts[0] + 1:]
    thousands = _group(head) if head else 1
    rest = _group(tail) if tail else 0
    return None if thousands is None or rest is None else thousands * 1000 + rest


def _ru_number_fix(ws: Sequence[str], ss: Sequence[str],
                   after: str = "") -> Optional[str]:
    """*ws* with its one figure set to the value the script spells, or None."""
    joined = " ".join(ws)
    groups = re.findall(r"\d[\d\u202f\u00a0 ]*\d|\d", joined)
    if len(groups) != 1 or re.search(r"\d[.,:%-]\d|\d-[а-яё]|тысяч", joined):
        return None
    k = 0
    while k < len(ss) and (ss[k].lower() in _RU_NUMBER or ss[k].lower() in _RU_THOUSAND):
        k += 1
    if k == 0 or len(ss) - k > 1:
        return None
    following = ss[k] if k < len(ss) else after
    if following and _RU_NUMBERISH.search(following):
        return None
    value = russian_number_value(ss[:k])
    heard = int(re.sub(r"\D", "", groups[0]))
    if value is None or value == heard:
        return None
    text = f"{value:,}".replace(",", " ") if value >= 10000 else str(value)
    return joined.replace(groups[0], text, 1)


#: Signs of measure are nobody's name; the script writes them out for the voice.
_RU_MEASURES = frozenset("МВт ГВт ТВт МДж ГДж МГц ГГц ТГц МПа ГПа МБ ГБ ТБ ПБ".split())


def _short_for(letters: str, passage: str) -> bool:
    """Whether *letters* (МКС, США) stand for words of *passage*: the script
    writes them out for the voice, the headline is asked for the usual letters."""
    words = re.findall(r"[а-яё]+", passage.lower())
    if letters.lower() in "".join(w[0] for w in words):
        return True
    return letters == "США" and any(
        a.startswith("соедин") and b.startswith("штат") for a, b in zip(words, words[1:]))


def unknown_names(headline: str, script: Optional[str], passage: str = "", *,
                  by_sound: bool = False) -> List[str]:
    """Capitalised Cyrillic words of *headline* (past its first word) whose
    stem the written script never uses: names only the machine heard.
    Russian declines names, so four letters are compared, and three of a short
    one («на Луне» beside «лунный грунт»). *passage* is the part of the script
    the headline is about: letters that stand for its words are no stranger.
    With *by_sound* neither is a name the script has in Latin letters
    («Хаббл» for Hubble).

    Dec 28 2026: on its first day this refused «на Луне» and «в США», and two
    of three Russian Shorts went out under another story's title.
    """
    if not script:
        return []
    known = script.lower().replace("ё", "е")
    latin = [t for t in script_tokens(script) if _LATIN.search(t)] if by_sound else []
    out = []
    for t in script_tokens(headline)[1:]:
        for part in t.split("-"):
            if len(part) < 3 or not part[0].isupper() or not _CYRILLIC.search(part) \
                    or part in _RU_MEASURES:
                continue
            low = part.lower().replace("ё", "е")
            stem = low if part.isupper() else low[:max(3, min(4, len(low) - 1))]
            if stem in known or (part.isupper() and _short_for(part, passage or "")):
                continue
            if any(alike([part], [name]) for name in latin):
                continue
            out.append(t)
            break
    return out


def written_passage(spoken: str, script: Optional[str], *,
                    min_share: float = 0.5, max_chars: int = 700) -> str:
    """The sentences of *script* that *spoken* (a machine transcript of part
    of it) was read from, or ``""`` when no passage clearly matches."""
    heard = [w for w in (_norm(t) for t in script_tokens(spoken)) if len(w) > 2]
    if not script or len(heard) < 4:
        return ""
    sents = [s.strip() for s in re.split(r"(?<=[.!?…])\s+|\n+", script) if s.strip()]
    bags = [[w for w in (_norm(t) for t in script_tokens(s)) if len(w) > 2] for s in sents]
    from collections import Counter
    want = Counter(heard)
    best, best_score = (0, 0), 0.0
    for i in range(len(sents)):
        got: Counter = Counter()
        size = 0
        for j in range(i, min(len(sents), i + 14)):
            got.update(bags[j])
            size += len(bags[j])
            hit = sum((got & want).values())
            score = 2 * hit / (size + len(heard))
            if score > best_score:
                best, best_score = (i, j + 1), score
    i, j = best
    hit = sum((Counter(w for b in bags[i:j] for w in b) & want).values())
    if hit < min_share * len(heard):
        return ""
    return " ".join(sents[i:j])[:max_chars]


def _whole_words(words: Sequence[str]) -> Tuple[List[str], List[int]]:
    """*words* with an elision in one piece, and where each piece began.
    Whisper writes "l" + "'épisode" for the one word the script has, and a
    number beside it was then no number run at all."""
    from engine.captions import after_elision

    whole: List[str] = []
    first: List[int] = []
    for i, word in enumerate(words):
        if whole and after_elision(whole[-1].strip(), word.strip()):
            whole[-1] = whole[-1].rstrip() + word.strip()
        else:
            whole.append(word)
            first.append(i)
    return whole, first


def correct_words(words: Sequence[str], script: str,
                  lang: Optional[str] = None) -> Tuple[List[str], List[Tuple[str, str]]]:
    """``(words, swaps)``: Whisper's words (each with its own leading space),
    with the script's wherever the module's rules take them. Same length as
    *words*, so timings are kept: a run's words stand in the slots it was heard
    in and a slot it does not need becomes ``""``. With ``lang`` (a dub) a
    misheard number takes the script's value too, and a name is written as a
    viewer reads it, never as the voice sounds it."""
    whole, first = _whole_words(words)
    if len(whole) < len(words):
        fixed, swaps = correct_words(whole, script, lang)
        out = [""] * len(words)
        for i, text in zip(first, fixed):
            out[i] = text
        return out, swaps
    out = list(words)
    if lang == "ru":   # «40-9 лет»: Whisper's split of «сорок девять»
        out = [_RU_SPLIT_TENS.sub(r"\1\2", w) for w in out]
    swaps: List[Tuple[str, str]] = []
    script = letters_written(as_read(script) if lang else script)
    if not words or not script_tokens(script):
        return out, swaps
    if not lang and is_lesson(script):
        laid = lay_over(words, script)
        if laid is not None:
            for i, text in enumerate(laid):
                out[i] = " " + text if text and str(words[i]).startswith(" ") else text
            return out, _runs_apart(words, out)
    script = script.replace("’", "'")   # one kind of apostrophe, Whisper's
    stoks = script_tokens(script)
    opens = _initial_flags(script)
    names = _names_elsewhere(stoks, opens)
    initial = [f and _norm(t) not in names for t, f in zip(stoks, opens)]
    signed, apart = _signs_and_gaps(script)
    own = _own_words(script) if lang else frozenset()
    wn = [_norm(w) for w in words]
    sn = [_norm(s) for s in stoks]
    sm = difflib.SequenceMatcher(None, wn, sn, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2)):
                heard = words[i].strip()
                core = heard.strip(_TRAIL + _LEAD)
                # A dub's script may spell a word for the voice, so there only
                # a capital comes back, and only on a word always written so.
                if (wn[i] in names and _lost_capital(core, stoks[j]) if lang
                        else _lost_shape([heard], [stoks[j]], [initial[j]])
                        or _own_sign(words[i - 1] if i else ".", core, stoks[j], apart[j])):
                    out[i] = words[i].replace(core, stoks[j], 1)
                    swaps.append((core, stoks[j]))
            continue
        if op != "replace":
            continue
        ws = [w.strip() for w in words[i1:i2]]
        ss = stoks[j1:j2]
        if lang and ss[0].isdigit() and _digits(ws[:1]):
            # The episode number, whatever follows it: "700-8.", "200 второй."
            n = 2 if len(ws) > 1 and _RU_NUMBERISH.search(ws[1]) else 1
            heard = " ".join(ws[:n])
            out[i1] = (words[i1][:len(words[i1]) - len(words[i1].lstrip())] + ss[0]
                       + heard[len(heard.rstrip(_TRAIL)):])
            out[i1 + 1:i1 + n] = [""] * (n - 1)
            swaps.append((heard, ss[0]))
            i1, j1, ws, ss = i1 + n, j1 + 1, ws[n:], ss[1:]
            if not ws or not ss:
                continue
        if lang == "fr":
            # A sentence after the number is no part of it: "épisode deux cent
            # quatre-vingt-quinze. Une équipe" stayed "215" (Dec 28 2026).
            ends = j2 < len(stoks) and opens[j2]
            fixed = _number_fix(ws, ss, () if ends else stoks[j2:j2 + 2])
            if fixed is not None:
                lead = " " if str(words[i1]).startswith(" ") else ""
                out[i1] = lead + fixed
                for k in range(i1 + 1, i2):
                    out[k] = ""
                swaps.append((" ".join(ws), fixed))
                continue
        if lang == "ru":
            near = [words[k] for k in (i1 - 1, i2) if 0 <= k < len(words)]
            fixed = None if any(re.search(r"\d", w) for w in near) else _ru_number_fix(
                ws, ss, stoks[j2] if j2 < len(stoks) else "")
            if fixed is not None:
                lead = " " if str(words[i1]).startswith(" ") else ""
                out[i1] = lead + fixed
                for k in range(i1 + 1, i2):
                    out[k] = ""
                swaps.append((" ".join(ws), fixed))
                continue
        if not lang:
            a, b = _same_number(ws, ss)
            c, d = _same_number(ws[a:][::-1], ss[b:][::-1])
            i1, i2, j1, j2 = i1 + a, i2 - c, j1 + b, j2 - d
            ws, ss = ws[a:len(ws) - c], ss[b:len(ss) - d]
            if not ws or not ss:
                continue
        shown = signed[j1:j2 - 1] + ss[-1:]
        if own.issuperset(range(j1, j2)) and len(ws) <= MAX_RUN:
            pass   # the show's own name, whatever was heard
        elif (_takes_script(ws, ss, initial[j1:j2], dub=bool(lang))
                or (not lang and _lost_shape(ws, ss, initial[j1:j2]))):
            if lang:
                text = _on_screen(ws, ss, shown)
                if text is None or _norm(text) == _norm("".join(ws)):
                    continue
                shown = text.split()
        elif not _sounds_like(ws, ss, dub=bool(lang)):
            continue
        shown[-1] = shown[-1].rstrip(".") + ws[-1][len(ws[-1].rstrip(_TRAIL)):]
        lead = " " if str(words[i1]).startswith(" ") else ""
        out[i1:i2] = [(" " if n else lead) + text if text else ""
                      for n, text in enumerate(_spread(ws, shown))]
        swaps.append((" ".join(ws), " ".join(shown)))
    if lang:
        _letters_joined(out, swaps)
    return out, swaps


def corrected_segment_texts(segments: Sequence[dict], script: Optional[str]
                            ) -> Tuple[Optional[List[Optional[str]]], List[Tuple[str, str]]]:
    """One text per segment (``None`` keeps the segment's own text), or
    ``(None, [])`` when there is no script or no word timings to align."""
    if not script or not segments:
        return None, []
    flat: List[str] = []
    owner: List[int] = []
    for si, seg in enumerate(segments):
        if not isinstance(seg, dict):
            continue
        for w in seg.get("words") or []:
            if isinstance(w, dict) and w.get("word") is not None:
                flat.append(str(w["word"]))
                owner.append(si)
    if not flat:
        return None, []
    fixed, swaps = correct_words(flat, script)
    if not swaps:
        return [None] * len(segments), []
    from engine.captions import join_split_text
    texts: List[Optional[str]] = [None] * len(segments)
    touched = {owner[i] for i, (a, b) in enumerate(zip(flat, fixed)) if a != b}
    for si in touched:
        texts[si] = join_split_text(" ".join(
            fixed[i].strip() for i in range(len(fixed))
            if owner[i] == si and fixed[i].strip()))
    return texts, swaps


def vtt_as_written(vtt_path, json_path, script: Optional[str]) -> int:
    """Give the published transcript, the file podcast apps show beside the
    audio, the captions' words. Returns how many runs changed; the Whisper
    JSON, which the chapters and the gates read, is never touched."""
    import json
    import logging
    from pathlib import Path

    from engine.transcripts import segments_to_vtt
    try:
        segments = json.loads(Path(json_path).read_text(encoding="utf-8")).get("segments") or []
        texts, swaps = corrected_segment_texts(segments, script)
        if swaps:
            Path(vtt_path).write_text(segments_to_vtt([
                seg if text is None else {**seg, "text": text}
                for seg, text in zip(segments, texts)]), encoding="utf-8")
        return len(swaps)
    except Exception as exc:  # noqa: BLE001 — the transcript stays as it was heard
        logging.getLogger(__name__).warning("published transcript left as heard: %s", exc)
        return 0


def _timed_words(w: dict) -> List[dict]:
    """The words of one slot, sharing its time by their length, so each still
    lights up as it is said ("Repeat after" in the slot of «Репит»)."""
    parts = str(w["word"]).split()
    try:
        start, length = float(w["start"]), float(w["end"]) - float(w["start"])
    except (KeyError, TypeError, ValueError):
        return [w]
    if len(parts) < 2 or length <= 0:
        return [w]
    out, done, total = [], 0, sum(len(p) for p in parts)
    for n, part in enumerate(parts):
        at, done = done, done + len(part)
        out.append({**w, "word": part if n == 0 and str(w["word"])[:1] != " " else " " + part,
                    "start": round(start + length * at / total, 3),
                    "end": round(start + length * done / total, 3)})
    return out


def captioned_transcript(transcript_path, script: Optional[str], out_dir=None,
                         lang: Optional[str] = None):
    """``(path, swaps)``: a copy of the Whisper transcript JSON whose word
    and segment texts carry the script's spelling of names, for the caption
    builders only. The timings are the transcript's own; a swapped run's
    later words are folded into its first word (that word's end moves to the
    run's end). With no script, no swap, or any failure the original path
    comes back unchanged.

    A copy with the map cut out (``engine.short_furniture``) says what it was
    cut from. It is respelled whole and cut again: against the script, the
    missing sentences pulled the alignment out of step around the join, and
    the first names of the story ("a Neil Menon" for Anil Menon) stayed as
    Whisper heard them."""
    import json
    import logging
    from pathlib import Path

    log = logging.getLogger(__name__)
    try:
        if not script or transcript_path is None:
            return transcript_path, 0
        src = Path(transcript_path)
        out = Path(out_dir) if out_dir else src.parent
        dst = out / f"{src.stem}_captions.json"
        data = json.loads(src.read_text(encoding="utf-8"))
        cut = data.get("spliced") or {}
        if cut.get("source") and Path(cut["source"]).exists():
            from engine.short_furniture import splice_transcript
            whole, n = captioned_transcript(cut["source"], script, out, lang)
            if not n:
                return transcript_path, 0
            data = splice_transcript(
                json.loads(Path(whole).read_text(encoding="utf-8")), *cut["cut"])
            dst.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            return dst, n
        segments = data.get("segments") or []
        flat = []
        for seg in segments:
            if isinstance(seg, dict):
                for w in seg.get("words") or []:
                    if isinstance(w, dict) and w.get("word") is not None:
                        flat.append(w)
        if not flat:
            return transcript_path, 0
        fixed, swaps = correct_words([str(w["word"]) for w in flat], script, lang)
        if not swaps:
            return transcript_path, 0
        keep = set()
        last_kept = None
        for w, new in zip(flat, fixed):
            if new == "" and last_kept is not None:
                last_kept["end"] = w.get("end", last_kept.get("end"))
                continue
            w["word"] = new
            keep.add(id(w))
            last_kept = w
        for seg in segments:
            if not isinstance(seg, dict) or not seg.get("words"):
                continue
            ws = []
            for w in seg["words"]:
                if not isinstance(w, dict):
                    ws.append(w)
                elif id(w) in keep:
                    ws.extend(_timed_words(w))
            seg["words"] = ws
            from engine.captions import join_split_text
            seg["text"] = join_split_text(" ".join(
                str(w.get("word", "")).strip() for w in ws
                if isinstance(w, dict)).strip())
        out.mkdir(parents=True, exist_ok=True)
        dst.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return dst, len(swaps)
    except Exception as exc:  # noqa: BLE001 — captions fall back to Whisper's words
        log.warning("caption script spelling skipped: %s", exc)
        return transcript_path, 0
