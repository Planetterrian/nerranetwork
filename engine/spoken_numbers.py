"""Russian number words read back as figures (Dec 28 2026).

A dub's script writes every number out for the voice, and Whisper writes what
it hears in figures, often the wrong ones: «29 1990 долларов» for «двадцать
девять тысяч девятьсот девяносто» (a Short was titled «…стоит 1990 долларов»),
"2008" for «две тысячи двадцать восьмом», "70 млрд" for «семь десятых
миллиарда». In 56 Russian dubs of December about one figure an episode was
wrong, a third of them the year of the news. Russian declines a number, so
every case it is written in is known here, and the forms of its ordinals, its
decimals and its halves.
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
_WHOLE_PART = re.compile(r"цел(?:ых|ая|ую|ой|ыми)")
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
