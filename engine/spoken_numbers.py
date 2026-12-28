"""Russian and French number words read back as figures (Dec 28 2026).

A dub's script writes every number out for the voice, and Whisper writes what
it hears in figures, often the wrong ones: «29 1990 долларов» for «двадцать
девять тысяч девятьсот девяносто» (a Short was titled «…стоит 1990 долларов»),
"2008" for «две тысячи двадцать восьмом», "70 млрд" for «семь десятых
миллиарда». In 56 Russian dubs of December about one figure an episode was
wrong, a third of them the year of the news. Russian declines a number, so
every case it is written in is known here, and the forms of its ordinals, its
decimals and its halves. In 28 French dubs one figure in two episodes was wrong
("169 °C" for «cent soixante-dix-neuf degrés», "B-1413" for «B mille
quatre-vingt-treize»).
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple

_ORDINAL_ENDINGS = "ый ой ого ому ым ом ая ую ое ые ых ыми".split()


def _number_words() -> Dict[str, Tuple[int, bool]]:
    """``{word: (value, is it an ordinal)}``, every word written without ё."""
    words: Dict[str, Tuple[int, bool]] = {}

    def add(n: int, cardinal: str, ordinal: str = "") -> None:
        for end in _ORDINAL_ENDINGS if ordinal else ():
            words[ordinal + end] = (n, True)
        for word in cardinal.split():
            words[word] = (n, False)

    add(0, "ноль нуль ноля нуля нолю нулю нолем нулем ноле нуле", "нулев")
    add(1, "один одна одно одного одной одну одному одним одном", "перв")
    add(2, "два две двух двум двумя", "втор")
    add(3, "три трех трем тремя")
    for word in "третий третьего третьему третьим третьем третья третьей третью третье".split():
        words[word] = (3, True)
    add(4, "четыре четырех четырем четырьмя", "четверт")
    for n, stem, ordinal in (
            (5, "пят", "пят"), (6, "шест", "шест"), (7, "сем", "седьм"), (9, "девят", "девят"),
            (10, "десят", "десят"), (20, "двадцат", "двадцат"), (30, "тридцат", "тридцат")):
        add(n, f"{stem}ь {stem}и {stem}ью", ordinal)
    add(8, "восемь восьми восемью восьмью", "восьм")
    for n, stem in enumerate("один две три четыр пят шест сем восем девят".split(), start=11):
        add(n, " ".join(stem + "надцат" + end for end in ("ь", "и", "ью")), stem + "надцат")
    add(40, "сорок сорока", "сороков")
    add(90, "девяносто девяноста", "девяност")
    add(100, "сто ста", "сот")
    for n, what, of, by in ((5, "пять", "пяти", "пятью"), (6, "шесть", "шести", "шестью"),
                            (7, "семь", "семи", "семью"), (8, "восемь", "восьми", "восемью"),
                            (9, "девять", "девяти", "девятью")):
        if n < 9:
            add(n * 10, f"{what}десят {of}десяти {by}десятью", of + "десят")
        add(n * 100, f"{what}сот {of}сот {of}стам {by}стами {of}стах", of + "сот")
    add(200, "двести двухсот двумстам двумястами двухстах", "двухсот")
    add(300, "триста трехсот тремстам тремястами трехстах", "трехсот")
    add(400, "четыреста четырехсот четыремстам четырьмястами четырехстах", "четырехсот")
    return words


_WORDS = _number_words()
_THOUSAND = re.compile(r"тысяч(?:а|и|у|е|ей|ью|ам|ами|ах)?")
_WHOLE_PART = re.compile(r"цел(?:ых|ые|ая|ую|ой|ыми)")
_PARTS = [(1, re.compile(r"десят(?:ых|ая|ую|ой|ыми)")), (2, re.compile(r"сот(?:ых|ая|ую|ой|ыми)")),
          (3, re.compile(r"тысячн(?:ых|ая|ую|ой|ыми)")),
          (4, re.compile(r"десятитысячн(?:ых|ая|ую|ой|ыми)"))]


def _plain(token: str) -> str:
    return token.lower().replace("ё", "е")


def is_whole_part(token: str) -> bool:
    """«целых»: what follows is the part after the decimal comma."""
    return bool(_WHOLE_PART.fullmatch(_plain(token or "")))


def _part_size(token: str) -> int:
    return next((n for n, word in _PARTS if word.fullmatch(token)), 0)


def _whole(low: Sequence[str]) -> Tuple[int, int, bool]:
    """``(value, words taken, is it an ordinal)`` of the whole number *low*
    opens on. "Ten forty-four" (10:44) is two numbers, never fifty-four."""
    total = group = i = 0
    floor, thousands, ordinal = 1000, False, False
    while i < len(low) and not ordinal:
        if _THOUSAND.fullmatch(low[i]) and not thousands:
            total, group, floor, thousands = (group if i else 1) * 1000, 0, 1000, True
            i += 1
            continue
        n, closes = _WORDS.get(low[i], (None, False))
        if n is None:
            break
        size = 100 if n >= 100 else 10 if n >= 20 else 1
        if size >= floor or (10 <= n < 20 and floor <= 10) or (n == 0 and i):
            break
        group, floor, ordinal = group + n, size, closes
        i += 1
    return total + group, i, ordinal


def russian_number(tokens: Sequence[str]) -> Tuple[Optional[str], int, bool]:
    """``(figure, words taken, is it an ordinal)`` for the number *tokens* open
    on: ``("2028", 4, True)`` for «две тысячи двадцать восьмом году», ``("0,93",
    3, False)`` for «девяноста трёх сотых». ``(None, 0, False)`` without one."""
    low: List[str] = [_plain(t) for t in tokens]
    value, i, ordinal = _whole(low)
    if not i:
        return None, 0, False
    after = low[i] if i < len(low) else ""
    if _WHOLE_PART.fullmatch(after):
        part, n, _closes = _whole(low[i + 1:])
        size = _part_size(low[i + 1 + n]) if n and i + 1 + n < len(low) else 0
        return (f"{value},{part:0{size}d}", i + n + 2, False) if size else (None, 0, False)
    if _part_size(after) and not ordinal:
        return f"0,{value:0{_part_size(after)}d}", i + 1, False
    if low[i:i + 2] == ["с", "половиной"]:
        return f"{value},5", i + 2, False
    return str(value), i, ordinal


def russian_number_value(tokens: Sequence[str]) -> Optional[int]:
    """0..999,999 when *tokens* are one whole number and nothing else."""
    figure, taken, _ordinal = russian_number(tokens)
    return int(figure) if figure and taken == len(tokens) and figure.isdigit() else None


# --------------------------------------------------------------------- French

_FR_WORDS = {word: n for n, word in enumerate(
    "zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze "
    "quinze seize".split())}
_FR_WORDS.update({"zero": 0, "une": 1, "vingt": 20, "vingts": 20, "trente": 30,
                  "quarante": 40, "cinquante": 50, "soixante": 60})
_FR_SCALES = {"mille": 1000, "mil": 1000, "million": 10 ** 6, "millions": 10 ** 6,
              "milliard": 10 ** 9, "milliards": 10 ** 9}
_FR_KNOWN = {**dict.fromkeys(("et", "cent", "cents")), **_FR_WORDS, **_FR_SCALES}
_FR_ORDINALS = {{"cinq": "cinqu", "neuf": "neuv"}.get(word, word.removesuffix("e")) + "ième": word
                for word in [*_FR_WORDS, "cent", "mille"]}
#: Said so far: the finished thousands, the group being said, the last scale.
_State = Tuple[int, Optional[int], int]


def _french_add(state: _State, word: str) -> Optional[_State]:
    """The number with *word* said after it, or None where another begins:
    "dix-sept quatre-vingt-douze", the galaxy NGC 1792, is two."""
    total, group, floor = state
    if word in ("cent", "cents"):
        if group is None:   # "cents" alone are the ones after the dollars
            return (total, 100, floor) if word == "cent" else None
        return (total, group * 100, floor) if 2 <= group <= 9 else None
    if word in _FR_SCALES:
        size = _FR_SCALES[word]
        if size >= floor or (group is None and (total or size > 1000)):
            return None
        return total + (1 if group is None else group) * size, None, size
    n = _FR_WORDS[word]
    if group is None:
        return total, n, floor
    last = group % 100
    if n == 20 and last == 4:
        return total, group + 76, floor   # quatre-vingts
    fits = (0 < n if last == 0 and group else 0 < n < 10 if last in (20, 30, 40, 50)
            else 0 < n < 17 if last in (60, 80) else 6 < n < 10 if last in (10, 70, 90) else False)
    return (total, group + n, floor) if fits else None


def _french_whole(low: Sequence[str]) -> Tuple[int, int, bool]:
    """``(value, words taken, is it an ordinal)``. A million is a word of its
    own ("600 millions") unless the number goes on after it."""
    state: _State = (0, None, 10 ** 12)
    i = 0
    while i < len(low):
        parts = low[i].split("-")
        ordinal = parts[-1] in _FR_ORDINALS
        if ordinal:
            parts[-1] = _FR_ORDINALS[parts[-1]]
        if not all(p in _FR_KNOWN for p in parts):
            break
        if parts == ["et"] and not ((state[1] or 0) % 100 in (20, 30, 40, 50, 60) and re.match(
                r"(?:une?|onze|unième|onzième)$", low[i + 1] if i + 1 < len(low) else "")):
            break
        if (_FR_SCALES.get(parts[0], 0) > 1000 and state[2] > 10 ** 9
                and not _french_whole(low[i + 1:])[1]):
            break
        after: Optional[_State] = state
        for part in parts:
            after = _french_add(after, part) if after and part != "et" else after
        if after is None:
            break
        state, i = after, i + 1
        if ordinal:
            return state[0] + (state[1] or 0), i, True
    return state[0] + (state[1] or 0), i, False


def french_number(tokens: Sequence[str]) -> Tuple[Optional[str], int, bool]:
    """:func:`russian_number` for French: ``("2,93", 3, False)`` for «deux
    virgule quatre-vingt-treize», ``("129", 2, True)`` for «cent
    vingt-neuvième»."""
    low = [t.lower() for t in tokens]
    if low and low[0] in ("premier", "première"):
        return "1", 1, True
    value, i, ordinal = _french_whole(low)
    if not i:
        return None, 0, False
    if not ordinal and low[i:i + 1] == ["virgule"]:
        zeros = i + 1
        while low[zeros:zeros + 1] == ["zéro"]:
            zeros += 1
        part, n, _closes = _french_whole(low[zeros:])
        if n or zeros > i + 1:
            return f"{value},{'0' * (zeros - i - 1)}{part if n else ''}", zeros + n, False
    return str(value), i, ordinal


def french_number_value(tokens: Sequence[str]) -> Optional[int]:
    """*tokens* as one whole number and nothing else, or None."""
    figure, taken, _ordinal = french_number(tokens)
    return int(figure) if figure and taken == len(tokens) and figure.isdigit() else None
