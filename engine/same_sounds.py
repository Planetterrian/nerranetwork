"""Words that sound the same (Dec 28 2026).

Captions are Whisper's transcript, and until today a name was the only thing
they took from the script (``engine/caption_text.py``). In 216 English episodes
of December the voice also read "corridor", "wait", "rode" and "Phylloxera"
while the captions showed "cord or", "weight", "wrote" and "Falox era", about 20
times an episode. Привет, Русский! speaks two languages and Whisper listens in
one: the English half of a lesson was captioned in Russian letters, «Репит
авторми» for "Repeat after me".

The script is what was read. So where heard words sound like the script's in
the same place, the viewer gets the script's. Both are reduced to their
consonants, in one alphabet and voiced and voiceless alike ("corridor" and "cord
or" are both ``krtr``): vowels, "h" and word breaks are what a listening machine
and a script disagree on. A single consonant decides nothing, so "a" for "the"
stays as heard: there the voice itself may differ. "And", "in" and "an" are the
exception: said without stress they are one sound, and all 45 looked at were the
machine's ("I'm Patrick and Vancouver").
"""

from __future__ import annotations

import difflib
import re
from collections import Counter
from typing import List, Optional, Sequence

#: A longer run is a passage told differently, not a word heard as another.
MAX_WORDS = 6
#: How alike two runs must sound. A lost ending ("stop" / "stopped") is .86.
ALIKE = 0.8
_ONE_SOUND = frozenset(("and", "in", "an"))
#: A lesson is the script read aloud, or it is left as it was heard.
LESSON_ALIKE = 0.6
#: Heard words in a row the script has nothing for: something was added to it.
ADDED_WORDS = 5

# "S" is sh/zh and "C" is ch/j; every other sound is its voiceless letter.
_SPELLINGS = [(re.compile(p), s) for p, s in (
    (r"\bkn", "n"), (r"\bwr", "r"), (r"(?<=[aeiou])w", ""),
    (r"tion|sion", "Sn"), (r"tch|ch|dge|дж", "C"), (r"sh", "S"), (r"ph", "f"),
    (r"th", "t"), (r"gh", ""), (r"ck", "k"), (r"qu", "kf"), (r"x", "ks"),
    (r"c(?=[eiy])|ç", "s"), (r"c", "k"),
)]
_LETTERS = {
    **dict(zip("bdfgjklmnpqrstvwz", "ptfkCklmnpkrstffs")),
    **dict(zip("бвгджзклмнпрстфчшщ", "pfktSsklmnprstfCSS")),
    "ц": "ts", "S": "S", "C": "C",
}


def sounds(text: str) -> str:
    """The consonants of *text* in one alphabet, no two alike in a row."""
    out = (text or "").lower()
    for spelling, sound in _SPELLINGS:
        out = spelling.sub(sound, out)
    return re.sub(r"(.)\1+", r"\1", "".join(_LETTERS.get(c, "") for c in out))


def alike(heard: Sequence[str], written: Sequence[str]) -> bool:
    """Whether the words *heard* are the *written* ones, by their sound."""
    if max(len(heard), len(written)) > MAX_WORDS:
        return False
    if len(heard) == len(written) == 1 and {
            re.sub(r"\W", "", w.lower()) for w in (*heard, *written)} <= _ONE_SOUND:
        return True
    a, b = sounds(" ".join(heard)), sounds(" ".join(written))
    if min(len(a), len(b)) < 2:
        return False
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= ALIKE


def is_lesson(script: str) -> bool:
    """A script in both alphabets, as Привет, Русский! writes one. A Russian
    show with a few English names in it is not a lesson."""
    latin = len(re.findall(r"[a-z]", script or "", re.IGNORECASE))
    cyrillic = len(re.findall(r"[а-яё]", script or "", re.IGNORECASE))
    return 0.25 <= latin / max(1, latin + cyrillic) <= 0.95


def lay_over(heard: Sequence[str], script: str) -> Optional[List[str]]:
    """The *script*'s own words in the slots they were *heard* in, found by
    their sound, or None when this script is not what was read.

    One string per heard word, some of them empty and some of several words. A
    passage the script does not have (a closing line added later) stays as heard.
    """
    words: List[str] = []
    for token in script.split():
        if words and not re.search(r"\w", token):
            words[-1] += " " + token   # a dash closes the words before it
        else:
            words.append(token)
    a, slot_of = "", []
    for i, word in enumerate(heard):
        s = sounds(word)
        a, slot_of = a + s, slot_of + [i] * len(s)
    b, word_of = "", []
    for j, word in enumerate(words):
        s = sounds(word)
        b, word_of = b + s, word_of + [j] * len(s)
    if not a or not b:
        return None
    found = [Counter() for _ in words]
    hits = Counter()
    matched = 0
    for i, j, n in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        matched += n
        for k in range(n):
            found[word_of[j + k]][slot_of[i + k]] += 1
            hits[slot_of[i + k]] += 1
    if 2.0 * matched / (len(a) + len(b)) < LESSON_ALIKE:
        return None
    slots = [min(c, key=lambda s: (-c[s], s)) if c else None for c in found]
    earlier, before = [], -1
    for slot in slots:
        earlier.append(before)
        before = slot if slot is not None else before
    following = len(heard)
    for j in range(len(words) - 1, -1, -1):   # "I", "a", "you": no sound to find
        if slots[j] is None:
            if following - 1 > earlier[j] and not sounds(heard[following - 1]):
                slots[j] = following - 1
            elif following < len(heard) and not re.search(r"[.!?…]\W*$", words[j]):
                slots[j] = following
        following = slots[j] if slots[j] is not None else following
    before = 0
    for j, slot in enumerate(slots):
        slots[j] = before = max(before, slot if slot is not None else before)
    out: List[List[str]] = [[] for _ in heard]
    for word, slot in zip(words, slots):
        out[slot].append(word)
    texts = [" ".join(run) for run in out]
    start = 0
    for i in range(len(heard) + 1):
        if i < len(heard) and not texts[i]:
            continue
        run = range(start, i)
        said = sum(len(sounds(heard[k])) for k in run)
        if len(run) >= ADDED_WORDS and sum(hits[k] for k in run) < said / 2:
            for k in run:
                texts[k] = heard[k].strip()
        start = i + 1
    return texts
