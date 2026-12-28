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

A dub is its script read aloud by a machine, so there the script is the truth:
every short run the two do not share, a figure too, is the script's, as a viewer
reads it and never as the voice sounds it (:func:`_correct_dub`).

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
from engine.spoken_numbers import (
    french_number, french_number_value, is_whole_part, russian_number, russian_number_value)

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
        sign = re.match(r"[\"'”’)»]*([.,;:!?…]?)", script[m.end():m.end() + 6])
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
                  initial: Sequence[bool]) -> bool:
    if not ws or not ss or len(ws) > MAX_RUN or len(ss) > MAX_RUN:
        return False
    if len(_norm("".join(ss))) < 2:
        return False   # one letter is never worth a swap ("-wide" / "Y")
    if (any(re.search(r"\d", t) for t in list(ws) + list(ss))
            and not _same_number_in_a_name(ws, ss)):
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
#: "gp3a", "io2", "B1088": a maker's code is a name with no capital needed.
_CODE = re.compile(r"[^\W\d_]+-?\d[\w.-]*")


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
    code = any(map(_CODE.fullmatch, ss))
    if not code and not any(_is_name(t, f) for t, f in zip(ss, initial)):
        return False
    from engine.captions import join_split_text
    heard = _plain(join_split_text(" ".join(ws)).strip(_TRAIL + _LEAD))
    shown = _plain(" ".join(ss))
    if heard == shown or not (heard[:1].isalnum() and heard[-1:].isalnum()):
        return False
    if _DOTTED.fullmatch(heard) or _DOTTED.fullmatch(shown):
        return False
    if code and shown.islower() and heard[:2].istitle() and heard[1:2].isalpha():
        return False   # "Gemini 4 Pro" reads better than the script's gemini-4-pro
    return (code or heard.lower() != shown.lower() or bool(_INNER_CAPITAL.search(shown))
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


def _sounds_like(ws: Sequence[str], ss: Sequence[str]) -> bool:
    """The script's words, heard as others that sound the same. A figure stays
    Whisper's, and a hyphen is no reason to swap."""
    from engine.captions import join_split_text

    heard, shown = join_split_text(" ".join(ws)).strip(_TRAIL + _LEAD), " ".join(ss)
    if (re.search(r"\d", heard + shown) or _letter_run(ss) or not alike(ws, ss)
            or _DOTTED.fullmatch(heard) or _DOTTED.fullmatch(shown)):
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
#: Letters in front of a number: «точка эль-два», «Ку-четыре», «Бэ-один».
_RU_NUMBERED_LETTERS = {**_RU_LETTER_SOUNDS, "эль": "L", "ку": "Q", "эр": "R", "бэ": "B"}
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
_RU_HOSTS = {"физ": "Phys", "икс": "X", "спейс": "Space", "спэйс": "Space",
             "тесланорт": "TeslaNorth"}
_OWN_HOST = re.compile(r"н[еэ]рр[аэ]н[еэ]тв[оеё]рк", re.IGNORECASE)
#: "Это «Тесла Шортс Тайм», выпуск семьсот восьмой."
_EPISODE_LINE = re.compile(
    r"^((?:Это|Ici|C['’]est) .{3,60}?(?:выпуск|эпизод|épisode)(?: номер| numéro)? )"
    r"([^.,!?\n]+)", re.MULTILINE)
#: "l'E S A", "J W S T": letters set apart for the voice.
_SPACED_LETTERS = re.compile(r"(?<![\w'’-])((?:[cdjlmnst]|qu)['’])?([A-Z](?:(?: [A-Z])+|(?:-[A-Z]){2,}))(?![\w'’-])")


#: «Шэньчжоу-двадцать три», "mi-deux mille vingt-huit": a number on a hyphen.
_HYPHENED = re.compile(r"(?<![\w-])([^\W\d_]+(?:['’-][^\W\d_]+)*)-([^\W\d_]+)(?![\w-])")
_NEXT_WORD = re.compile(r" ([^\W\d_]+(?:-[^\W\d_]+)*)")


def _hyphened_read(script: str) -> str:
    out, at = "", 0
    for m in _HYPHENED.finditer(script):
        name, said, ends = m.group(1), [m.group(2)], [m.end()]
        while len(said) < 8 and (word := _NEXT_WORD.match(script, ends[-1])):
            said.append(word.group(1))
            ends.append(word.end())
        number = russian_number if _CYRILLIC.search(said[0]) else french_number
        figure, taken, ordinal = number(said)
        if m.start() < at or not figure or ordinal or not figure.isdigit() \
                or any(number([part])[0] for part in name.split("-")):
            continue   # «во-первых», "vingt-deux", «эс-четыре-ноль-один»
        letters = letters_from_sounds(name) or _RU_NUMBERED_LETTERS.get(name.lower())
        out += script[at:m.start()] + (f"{letters}{figure}" if letters else f"{name}-{figure}")
        at = ends[taken - 1]
    return out + script[at:]


def _address_read(m: "re.Match") -> str:
    host, tld = m.group(1), m.group(2).lower()
    if _CYRILLIC.search(host):
        host = "nerranetwork" if _OWN_HOST.fullmatch(host) else _RU_HOSTS.get(host.lower())
    elif french_number([host])[0]:
        host = None   # "planet quatre cinq huit neuf point org"
    else:
        host = letters_from_sounds(host) or host
    return f"{host}.{ {'ком': 'com', 'орг': 'org'}.get(tld, tld)}" if host else m.group(0)


def _letters_read(m: "re.Match") -> str:
    letters = re.sub(r"[ -]", "", m.group(2))
    return (m.group(1) or "") + _ACRONYM_CASE.get(letters, letters)


def _episode_read(m: "re.Match") -> str:
    said = m.group(2).split()
    value = french_number_value(said) or russian_number_value(said)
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
    script = _SPACED_LETTERS.sub(_letters_read, script)
    script = _hyphened_read(script)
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


#: A dub's captions and its script part for a few words at a time; a longer run
#: is a passage told differently.
MAX_DUB_RUN = 8
#: Written shorter than it is said, and rightly: "II" for «deux», "Dr." for
#: «docteur», "Б." for «бэ», "A&M" for «A et M».
#: А, В, И, К, О, С, У and Я are words ("С нимки" is «Снимки»), not initials.
_SHORT_FORM = re.compile(r"[IVX]{2,}|[A-ZБГДЕЁЖЗЙЛМНПРТФХЦЧШЩЭЮ]|Dr|Pr|Mme|St|\S*&\S*")
_SHORT_UNIT = re.compile(
    r"млн|млрд|тыс|км|кг|см|мм|[kcm]?m|kg|K|[kMGT]?(?:W|Wh|Hz|eV)|[kM]V")
_ADDRESS = re.compile(r".*\w\.(?:com|org|net|ca|io|ai|ia|fr|ком|орг)", re.IGNORECASE)
_WORD = re.compile(r"[^\W\d_]+(?:[.'’-][^\W\d_]+)*(?:-?\d+)?")   # or «Тяньвэнь-2»


#: Heard as a sign, said as a word.
_SIGNS = {"%": re.compile(r"процент\w*|pour cent"), "°": re.compile(r"degrés?(?: celsius)?|градус\w*"),
          "$": re.compile(r"dollars?|доллар\w*"), "€": re.compile(r"euros?|евро")}


def _is_unit(heard: str, said: str) -> bool:
    """"25 %", "349 $", "124 m" and «70 млн» are shorter than what was *said*,
    and as good. The "$" of "106 $ et 49 $" is not: it was «cents»."""
    sign = _SIGNS.get(heard[:1])
    if sign:
        return bool(sign.match(said))
    return bool(_SHORT_UNIT.fullmatch(heard)) and heard[:1].lower() == said[:1]


def _dub_words(ws: Sequence[str], ss: Sequence[str], shown: Sequence[str], *,
               misheard: bool = False, counted: bool = False) -> Optional[List[str]]:
    """What the slots *ws* show for the words *ss* of a dub's script (*shown*,
    with the signs between them), or None where they stay as heard.

    A dub is its script read aloud by a machine, and Whisper's small model is
    weak in Russian and French: «Уживотных» for «У животных», «они» for «а не»,
    "net charge par ciel" for "nettes charges partielles". Until Dec 28 2026
    only names and words that sound alike took the script's spelling, and in 56
    Russian and 28 French dubs of that month some ten and sixteen words an
    episode were still not what the voice had said. *misheard*: a figure among
    *ws* is no figure; *counted*: one stands in front of them."""
    heard = [w.strip(_TRAIL + _LEAD + "«»–—") for w in ws]
    if len(ws) > MAX_DUB_RUN or len(ss) > MAX_DUB_RUN \
            or any((_SHORT_FORM.fullmatch(w) and not _digits(ss))
                   or (re.search(r"\d", w) and not misheard) for w in heard) \
            or not all(_WORD.fullmatch(t) or (t.isdigit() and len(ss) > 1) for t in ss) \
            or _letter_run(ss) \
            or (any(map(_ADDRESS.fullmatch, heard)) and not any(map(_ADDRESS.fullmatch, ss))):
        return None
    a, b = len(_norm("".join(ws))), len(_norm("".join(ss)))
    if (len(ss) > 2 if not a else a > 3 * b + 1 or b > 3 * a + 3) \
            or (counted and len(ws) == 1 and _is_unit(heard[0], " ".join(ss).lower())):
        return None   # a word beside a sentence, or a unit
    text = _on_screen(ws, ss, shown)
    if text is None or _plain(text) == _plain(" ".join(heard)):
        return None
    said = text.split()
    if _CYRILLIC.search(text) and sum(map(bool, map(_LATIN.search, heard))) \
            > sum(map(bool, map(_LATIN.search, said))):
        return None   # "Universe Today" is never rewritten «Юниверс тудей»
    said[-1] = said[-1].rstrip(".") + ws[-1][len(ws[-1].rstrip(_TRAIL)):]
    return _spread(ws, said)


def _number(tokens: Sequence[str], lang: str) -> Tuple[Optional[str], int, bool]:
    return (french_number if lang == "fr" else russian_number)(tokens)


def _figure(ws: Sequence[str], ss: Sequence[str], shown: Sequence[str], before: str,
            after: Sequence[str], lang: str) -> Optional[Tuple[List[str], int, int]]:
    """``(texts, heard words, script words)`` for the figure *ws* and the number
    *ss* both open on: as heard when it is right, else the script's. None when
    the two cannot be paired. *before* is the script's word in front, *after*
    its words behind this run.

    Dec 8 2026: the French captions had episodes 661-669 as 671-679 and forty
    years ten off; Dec 28: "29 1990" for 29,990 and "169 °C" for 179."""
    ends = next((k + 1 for k, t in enumerate(shown) if t[-1:] in tuple(".!?,;:")), len(ss))
    figure, b, ordinal = _number(ss[:ends], lang)
    if b == len(ss) and _number([*ss, *after], lang)[1] > b:
        return None   # "151 $ et" for «cent cinquante et un»: it goes on
    another = _number(ss[b:], lang)[0] is not None   # 10:44, 70-90 %, NGC 1792
    a = 1
    while a < len(ws) and ws[a][:1].isdigit() and not another:
        a += 1
    if a < len(ws) and ws[a].lower().startswith("тысяч"):   # «700 тысяч»
        cut = next((k for k, t in enumerate(ss[:b]) if t.lower().startswith("тысяч")), 0)
        if cut:
            figure, b, ordinal = _number(ss[:cut], lang)
    heard = " ".join(ws[:a])
    m = re.search(r"\d(?:.*\d)?", heard)
    said, tail = m.group(), heard[m.end():]
    sign = _SIGNS.get(tail.strip()[:1])
    if sign and b < len(ss):
        words = sign.match(" ".join(ss[b:]).lower())   # "36%": the next word is in it
        b += len(words.group().split()) if words else 0
    lettered = b < len(ss) and tail[:1].isalpha() and (
        re.fullmatch(r"[A-ZА-ЯЁ]", ss[b]) or _norm(ss[b]) == _norm(tail))
    if lettered:
        b += 1   # "39A", the planet HD 137010 b
    if re.sub(r"\D", "", said) == re.sub(r"\D", "", figure):
        # "8,847 км" for «восемь тысяч восемьсот сорок семь» reads as eight.
        if not (figure.isdigit() and re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", said)):
            return list(ws[:a]), a, b
    elif another or re.match(re.escape(figure) + r"\s*[.,:/–-]", said) \
            or re.search(r"[^\W\d_]", said):
        return None   # "23,47" is a time and "1h36", "144.76" dollars and cents
    if b < len(ss) and _number([ss[b].split("-")[0]], lang)[0]:
        return None   # «тридцать один-два», the launch group 31-2
    left, end = ws[a:], ws[-1][len(ws[-1].rstrip(_TRAIL)):]
    if b == len(ss) and any(re.search(r"\d", w) for w in left):
        return [heard[:m.start()] + figure + end] + [""] * (len(ws) - 1), len(ws), b   # "5 en 3"
    if any(re.search(r"\d", w) for w in left) or len(left) > len(ss) - b + 3:
        return None
    glued = None if lettered else re.match(r"-?([^\W\d_])", tail)
    if (glued and _LATIN.match(glued.group(1)) and not (ordinal and lang == "fr")) or (
            not left and not glued and len(ss) - b > 1):
        return None   # "36Kr", or more was said than is shown
    if (glued and not ordinal) or (left and b == len(ss)):
        # «50-х» for «пяти десятых», «70-метриллиона»: only words are clear.
        if len(ss) > MAX_DUB_RUN:
            return None
        return _spread(ws, [*shown[:-1], ss[-1] + end]), len(ws), len(ss)
    if lang == "ru" and is_whole_part(before):
        text = " ".join(ss[:b])   # «двух целых» stands before it, in words
        tail = tail.lstrip("%")
    elif figure.isdigit() and int(figure) >= 10000:
        text = f"{int(figure):,}".replace(",", " ")
    else:
        text = figure
    return [heard[:m.start()] + text + tail] + [""] * (a - 1), a, b


def _said_as_number(token: str, lang: str) -> bool:
    """«девять», "deux": a word a viewer may be shown as a figure."""
    return token.lower() not in ("un", "une") and _number([token], lang)[0] is not None


def _dub_name(ws: Sequence[str], ss: Sequence[str], shown: Sequence[str], a: int, b: int,
              lang: str, after: Sequence[str]) -> List[str]:
    """:func:`_dub_run` where the script has a name with its number (TRAPPIST-1,
    «Шэньчжоу-23»): the *a* words up to the first figure heard are the *b* up
    to that name, when it is the same number or the only one."""
    from engine.translate import restore_brand_names

    while a < len(ws) and ws[a][:1].isdigit() and _digits(ws[:a]) != _digits(ss[:b]):
        a += 1   # "la 1 00028" for «la mi-deux mille vingt-huit»
    if a == len(ws):
        b = len(ss)   # "1Б" for «ТРАППИСТ-один б»
    heard, name = list(ws[:a]), ss[:b]
    figures = [t for t in name if re.search(r"\d", t)]
    same = _digits(heard) == _digits(name)
    if a > MAX_RUN or b > MAX_RUN or len(figures) > 1 or not figures[0][:1].isalpha() \
            or not (same or (a == len(ws) and b == len(ss))):
        return list(ws)
    said = "".join(heard)
    if _norm(said) != _norm("".join(name)) or a > b:
        sounded = _CYRILLIC.search(figures[0]) and (
            not _CYRILLIC.search(said)
            or any(part.lower() in _RU_LETTER_SOUNDS for part in figures[0].split("-")))
        if _LATIN.search(said) and sounded:
            if not same:
                return list(ws)
        else:   # "Falcon 9" is never rewritten «Фалкон-9», nor "S2" «эс-2»
            text = restore_brand_names(" ".join([*shown[:b - 1], name[-1]]))
            heard = _spread(heard, (text + said[len(said.rstrip(_TRAIL)):]).split())
    return [*heard, *_dub_run(ws[a:], ss[b:], shown[b:], lang, after=after)]


def _dub_run(ws: Sequence[str], ss: Sequence[str], shown: Sequence[str], lang: str,
             before: str = "", after: Sequence[str] = (), counted: bool = False) -> List[str]:
    """What the slots *ws* show for the run *ss* of a dub's script, a figure
    and the words around it each by their own rule. A slot nothing is known
    better for keeps what was heard."""
    ws = list(ws)
    if not ws or not ss:
        return ws
    end = ws[-1][len(ws[-1].rstrip(_TRAIL)):]
    if max(len(ws), len(ss)) <= MAX_RUN and len(ws) > 1 and not _letter_run(ss) \
            and _norm("".join(ws)) == _norm("".join(ss)):
        return _spread(ws, [*shown[:-1], ss[-1] + end])   # "Chang'e 7" for Chang'e-7
    p = next((k for k, w in enumerate(ws) if re.search(r"\d", w)), None)
    if p is None:
        return _dub_words(ws, ss, shown, counted=counted) or ws
    named = next((k for k, t in enumerate(ss) if re.search(r"\d", t)), None)
    if named is not None:
        return _dub_name(ws, ss, shown, p + 1, named + 1, lang, after)
    q = next((k for k in range(len(ss)) if _number(ss[k:], lang)[0]), None)
    if q is None:
        # French, where a name is written in its own letters: "2D" for Today,
        # but "8K" for «huit-K». «Фалькон найн» is said for Falcon 9.
        misheard = lang == "fr" and not any(_number([x], lang)[0] for t in ss for x in t.split("-"))
        return (_dub_words(ws, ss, shown, misheard=True) if misheard else None) or ws
    # "B-1413" for «B mille quatre-vingt-treize»: the letter is in the figure.
    letters, first = _norm(re.match(r"\D*", ws[p]).group()), q
    if letters and q and len(letters) == 1 and len(ss[q - 1]) <= 3:
        first = q - 1   # and in Russian it is written out: «бэ»
    elif letters:
        while first and len(_norm("".join(ss[first:q]))) < len(letters):
            first -= 1
        if _norm("".join(ss[first:q])) != letters:
            return ws
    if p == 1 and not first and len(_norm(ws[0])) <= 2:
        # "de 2017" for «deux mille vingt-sept»: half of the number, heard twice
        return ["", *_dub_run(ws[1:], ss, shown, lang, before, after)]
    if bool(p) != bool(first):
        return ws
    figure = _figure(ws[p:], ss[q:], shown[q:], ss[q - 1] if q else before, after, lang)
    if figure is None:
        return ws
    texts, a, b = figure
    return (_dub_run(ws[:p], ss[:first], shown[:first], lang) + texts
            + _dub_run(ws[p + a:], ss[q + b:], shown[q + b:], lang, after=after, counted=True))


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


#: The next letter of "H" + ".T" + ".A" + ".F" + ".то", heard for «Эйч-Ти Авто».
_LONE_LETTER, _NEXT_LETTER = re.compile(r"(?:^|\W)[^\W\d_]$"), re.compile(r"\.[^\W\d_]")
#: The last dot of "J.W.S.T.," is the letters', not the sentence's.
_LETTERS_DOT = re.compile(r"(\W*(?:[^\W\d_]\.)+[^\W\d_])\.([,;:!?]?)")


def _whole_words(words: Sequence[str], letters: bool = False) -> Tuple[List[str], List[int]]:
    """*words* with an elision in one piece, and where each piece began.
    Whisper writes "l" + "'épisode" for the one word the script has, and a
    number beside it was then no number run at all. With *letters* (a dub) a
    word it heard letter by letter is one too."""
    from engine.captions import after_elision

    whole: List[str] = []
    first: List[int] = []
    for i, word in enumerate(words):
        if whole and (after_elision(whole[-1].strip(), word.strip()) or (
                letters and _NEXT_LETTER.match(word) and _LONE_LETTER.search(whole[-1]))):
            whole[-1] = whole[-1].rstrip() + word.strip()
        else:
            whole.append(word)
            first.append(i)
    return whole, first


def _folded(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower())
                   if not unicodedata.combining(c))


def _own_accents(heard: str, written: str) -> Optional[str]:
    """*heard* with the accents of the same word as *written*, or None where
    they are the same already."""
    if heard.lower() == written.lower() or _folded(heard) != _folded(written):
        return None
    if heard[:1].isupper():
        return written if written.isupper() else written[:1].upper() + written[1:]
    return written[:1].lower() + written[1:]


def _swapped(out: List[str], words: Sequence[str], at: int, texts: Sequence[str]) -> None:
    """Put *texts* in the slots from *at* on. A slot that reads as it was heard
    keeps its own spacing."""
    for k, text in enumerate(texts, start=at):
        if text != words[k].strip():
            lead = " " if k > at or words[k].startswith(" ") else ""
            out[k] = lead + text if text else ""


#: «две тысячи двадцать шестом году», «двадцать восьмого декабря».
_OF_THE_YEAR = re.compile(
    r"год\w*|(?:январ|феврал|апрел|июн|июл|сентябр|октябр|ноябр|декабр)\w+|мая|марта|августа",
    re.IGNORECASE)
_SCALE = re.compile(r"миллион|миллиард|триллион|million|milliard", re.IGNORECASE)


def _numbers_written(out: List[str], lang: str, swaps: List[Tuple[str, str]]) -> None:
    """A number of two words or more that the script and the machine both write
    out («две целых девяносто три сотых», "cent quarante mille deux cents") is
    the figure a viewer reads at a glance, in place. One that is part of a
    longer number («двух миллионов двухсот тысяч») stays in words with it."""
    slots = [word.split() for word in out]
    at = [(i, n) for i, words in enumerate(slots) for n in range(len(words))]
    said = [slots[i][n] for i, n in at]
    core = [word.strip(_TRAIL + _LEAD + "«»") for word in said]

    def of_a_number(k: int) -> bool:
        return 0 <= k < len(core) and bool(
            re.search(r"\d", core[k]) or _number([core[k]], lang)[0]
            or is_whole_part(core[k]) or _SCALE.match(core[k]))

    k = 0
    while k < len(said):
        ends = next((n for n in range(k, len(said)) if said[n][-1:] in _TRAIL), len(said) - 1)
        figure, n, ordinal = _number(core[k:ends + 1], lang)
        last = k + n - 1
        after = core[last + 1] if last < ends else ""
        joined = k > 1 and core[k - 1] in ("и", "et")   # «один и восемь десятых»
        if (n < 2 or of_a_number(k - 2 if joined else k - 1)
                or re.search(r"\d", after) or _number([after], lang)[0]
                or (ordinal and not (lang == "ru" and _OF_THE_YEAR.fullmatch(after)))):
            k += max(1, n)
            continue
        if figure.isdigit() and int(figure) >= 10000:
            figure = f"{int(figure):,}".replace(",", " ")
        swaps.append((" ".join(said[k:k + n]), figure))
        for i, word in at[k:k + n]:
            slots[i][word] = ""
        i, word = at[k]
        slots[i][word] = figure + said[last][len(said[last].rstrip(_TRAIL)):]
        k += n
    for i, words in enumerate(slots):
        if words != out[i].split():
            text = " ".join(filter(None, words))
            out[i] = out[i][:len(out[i]) - len(out[i].lstrip())] + text if text else ""


def _correct_dub(words: Sequence[str], script: str,
                 lang: str) -> Tuple[List[str], List[Tuple[str, str]]]:
    """:func:`correct_words` for a dub, whose script is what the voice was
    given to read: every short run they do not share is the script's, written
    as a viewer reads it, never as the voice sounds it."""
    from engine.translate import restore_brand_names

    out = list(words)
    swaps: List[Tuple[str, str]] = []
    script = as_read(script).replace("’", "'")   # one kind of apostrophe, Whisper's
    # A stress mark («ио́н») is for the voice.
    script = unicodedata.normalize("NFC", script).replace("\u0301", "")
    stoks = script_tokens(script)
    if not words or not stoks:
        return out, swaps
    opens = _initial_flags(script)
    names = _names_elsewhere(stoks, opens)
    signed, apart = _signs_and_gaps(script)
    own = _own_words(script)
    wn = [_norm(w) for w in words]
    sn = [_norm(s) for s in stoks]
    dropped: List[Tuple[int, str]] = []
    sm = difflib.SequenceMatcher(None, wn, sn, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        ws = [w.strip() for w in words[i1:i2]]
        ss = stoks[j1:j2]
        if op == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2)):
                core = words[i].strip().strip(_TRAIL + _LEAD)
                # The script may spell a word for the voice, so of the same
                # word only its capital and its accents are taken: "у Мышей",
                # "starship"; "à rapporté" for «a rapporté», «все» for «всё».
                own_word = _own_accents(core, stoks[j])
                if (wn[i] in names and _lost_capital(core, stoks[j])
                        or _own_sign(words[i - 1] if i else ".", core, stoks[j], apart[j])):
                    own_word = stoks[j]
                if own_word:
                    out[i] = words[i].replace(core, own_word, 1)
                    swaps.append((core, own_word))
            continue
        if op == "delete":   # "Ces les changements", "и" for a breath
            if i1 and len(ws) == 1 and wn[i1].isalpha() and len(wn[i1]) <= 3:
                out[i1] = ""
                swaps.append((ws[0], ""))
            continue
        shown = signed[j1:j2 - 1] + ss[-1:]
        dotted = _LETTERS_DOT.fullmatch(ws[-1]) if ws else None
        if dotted and (dotted.group(2) or signed[j2 - 1][-1:] != "."):
            ws[-1] = "".join(dotted.groups())
        if op == "insert":   # «пригодится следующему» for «к следующему»
            if 0 < i1 < len(words) and len(ss) <= 2 \
                    and not any(_said_as_number(t, lang) for t in ss):
                text = " ".join(_dub_words(["–"], ss, signed[j1:j2]) or [])
                there = "".join(wn[max(0, i1 - 2):i1 + 3])   # "À LisiO1" is ALISIO-1
                if text and (len(_norm(text)) < 4 or _norm(text) not in there):
                    dropped.append((i1, text))
            continue
        beside = any(re.search(r"\d", words[k]) for k in (i1 - 1, i2) if 0 <= k < len(words))
        if ss[0].isdigit() and _digits(ws[:1]):
            # The episode number, whatever follows it: "700-8.", "200 второй."
            n = 2 if len(ws) > 1 and _said_as_number(ws[1].strip(_TRAIL), lang) else 1
            heard = " ".join(ws[:n])
            _swapped(out, words, i1,
                     [ss[0] + heard[len(heard.rstrip(_TRAIL)):]] + [""] * (n - 1))
            swaps.append((heard, ss[0]))
            i1, j1, ws, ss, shown = i1 + n, j1 + 1, ws[n:], ss[1:], shown[1:]
            if not ws or not ss:
                continue
        texts = None
        if own.issuperset(range(j1, j2)) and len(ws) <= MAX_RUN:
            # The show's own name, whatever was heard.
            shown[-1] = shown[-1].rstrip(".") + ws[-1][len(ws[-1].rstrip(_TRAIL)):]
            texts = _spread(ws, shown)
        elif beside and (_digits(ws) or any(_said_as_number(t, lang) for t in ss)):
            continue   # part of a figure, the rest of which stands beside this run
        if texts is None:
            texts = _dub_run(ws, ss, shown, lang, stoks[j1 - 1] if j1 else "",
                             () if j2 < len(stoks) and opens[j2] else stoks[j2:j2 + 2],
                             counted=bool(i1 and re.search(r"\d", words[i1 - 1])))
        if texts != ws:
            _swapped(out, words, i1, texts)
            swaps.append((" ".join(ws), " ".join(filter(None, texts))))
    for i, text in dropped:
        # A word that ends on a sign belongs to what was said before it.
        if i and (i >= len(out) or text[-1:] in _TRAIL) and out[i - 1]:
            out[i - 1] = out[i - 1].rstrip() + " " + text
        elif i < len(out) and out[i]:
            out[i] = (" " if out[i].startswith(" ") else "") + text + " " + out[i].lstrip()
        else:
            continue
        swaps.append(("", text))
    _letters_joined(out, swaps)
    _numbers_written(out, lang, swaps)
    for i, word in enumerate(out):   # «Спейс-Экс», which the machine writes too
        name = restore_brand_names(word)
        if name != word:
            out[i] = name
            swaps.append((word.strip(), name.strip()))
    return out, swaps


def correct_words(words: Sequence[str], script: str,
                  lang: Optional[str] = None) -> Tuple[List[str], List[Tuple[str, str]]]:
    """``(words, swaps)``: Whisper's words (each with its own leading space),
    with the script's wherever the module's rules take them. Same length as
    *words*, so timings are kept: a run's words stand in the slots it was heard
    in and a slot it does not need becomes ``""``. *lang* is a dub's language
    (:func:`_correct_dub`)."""
    whole, first = _whole_words(words, letters=bool(lang))
    if len(whole) < len(words):
        fixed, swaps = correct_words(whole, script, lang)
        out = [""] * len(words)
        for i, text in zip(first, fixed):
            out[i] = text
        return out, swaps
    if lang:
        return _correct_dub(words, script, lang)
    out = list(words)
    swaps: List[Tuple[str, str]] = []
    script = letters_written(script)
    if not words or not script_tokens(script):
        return out, swaps
    if is_lesson(script):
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
    wn = [_norm(w) for w in words]
    sn = [_norm(s) for s in stoks]
    sm = difflib.SequenceMatcher(None, wn, sn, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2)):
                heard = words[i].strip()
                core = heard.strip(_TRAIL + _LEAD)
                if (_lost_shape([heard], [stoks[j]], [initial[j]])
                        or _own_sign(words[i - 1] if i else ".", core, stoks[j], apart[j])):
                    out[i] = words[i].replace(core, stoks[j], 1)
                    swaps.append((core, stoks[j]))
            continue
        if op != "replace":
            continue
        ws = [w.strip() for w in words[i1:i2]]
        ss = stoks[j1:j2]
        a, b = _same_number(ws, ss)
        c, d = _same_number(ws[a:][::-1], ss[b:][::-1])
        i1, i2, j1, j2 = i1 + a, i2 - c, j1 + b, j2 - d
        ws, ss = ws[a:len(ws) - c], ss[b:len(ss) - d]
        if not ws or not ss:
            continue
        if not (_takes_script(ws, ss, initial[j1:j2])
                or _lost_shape(ws, ss, initial[j1:j2]) or _sounds_like(ws, ss)):
            continue
        shown = signed[j1:j2 - 1] + ss[-1:]
        shown[-1] = shown[-1].rstrip(".") + ws[-1][len(ws[-1].rstrip(_TRAIL)):]
        _swapped(out, words, i1, _spread(ws, shown))
        swaps.append((" ".join(ws), " ".join(shown)))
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
