"""No generated picture shows a real person.

Dec 28 2026. SpaceX Ep205's video held a lifelike Elon Musk "seated at a
wooden desk signing papers", a scene nobody photographed. The picture
editor's rule allowed a face "when the story is about a person", and about
one brief in four hundred since September named somebody: Musk, Bezos,
Altman, Huang, Putin, Vance, Trump, Zelenskyy, a blogger, an analyst.
YouTube prints its own "altered or synthetic" label over ours; a picture on
the front page, in the gallery, on a share card or in the app has none.

The picture editor's prompt now asks for the place, the object or the work.
This module is the part that does not depend on the model listening: a name
that is still there becomes somebody nobody can recognise, before the text
reaches the image model.

Detection is by SHAPE plus a closed list, and errs towards leaving a brief
alone, because a wrong match costs the story its picture ("Falcon Heavy
standing on the pad" is not a person):

- a full name in front of something only a person does ("seated at",
  "signing", "speaking");
- an office and a name ("President ...", "CEO ...");
- the surnames in ``_SURNAMES``, wherever they stand. Never add one that is
  also a company, a place or a constellation (Ford, Kennedy, Powell, Leo).

Pure text, no model call, never raises. Re-run the sweep in
``tests/test_picture_people_2026_12_28.py`` before widening a pattern.
"""

from __future__ import annotations

import re

ONE = "a person seen from behind"
SEVERAL = "people seen from behind"

# What the picture editor is told. A shape, never a quotable scene.
RULE = (
    "never name a real person or show one recognisably, even when the story "
    "is about that person: show the place, the object or the work instead, "
    "and nobody in the scene can be identified"
)

_SURNAMES = (
    "Musk|Trump|Vance|Biden|Rubio|Hegseth|Lutnick|Bessent|Newsom|Mamdani|"
    "Putin|Zelensky|Zelenskyy|Netanyahu|Khamenei|Erdogan|Macron|Starmer|"
    "Merz|Meloni|Modi|Milei|Maduro|Sheinbaum|Takaichi|Carney|Poilievre|"
    "Trudeau|Lagarde|Macklem|Buffett|Bezos|Zuckerberg|Altman|Amodei|"
    "Hassabis|Nadella|Pichai|Huang|Shotwell|Isaacman"
)
_WHOLE = r"Xi Jinping|Tim Cook|Kim Jong[ -][Uu]n|Jerome Powell|Pope Leo|King Charles"

_CAP = r"[A-Z][a-zà-ÿ]+(?:[-'’][A-Z][a-zà-ÿ]+|[A-Z][a-zà-ÿ]+)?"
_OFFICE = (
    r"(?:(?:U\.S\.|US|Former|former|Deputy|deputy|Acting|acting|" + _CAP + r")\s+)?"
    r"(?:Vice President|President|Prime Minister|Chancellor|Senator|"
    r"Congressman|Congresswoman|Governor|Mayor|CEO|Chairman|Chairwoman|"
    r"Secretary|Minister|Chief Justice)"
)
# An office in front of these is a building, a day or a department.
_NOT_A_NAME = (
    r"(?!(?:Day|Office|Building|House|Hall|Plaza|Street|Avenue|Park|Airport|"
    r"Department|Ministry|Council|Center|Centre|State|General|Of|And)\b)"
)
# Only a person does these. "standing", "arriving" and "facing" are left out:
# rockets and trucks do them too.
_HUMAN = (
    r"(?:seated|sitting|sits|speaking|speaks|signing|signs|addressing|"
    r"addresses|reviewing|examining|gesturing|smiling|testifying|testifies|"
    r"typing|laughing|talking|answering questions|shaking hands|"
    r"walking (?:toward|towards|along|through|across|into|out)|"
    r"(?:standing|stands) (?:on a stage|at an? |before an? audience|behind an? )|"
    r"at an? (?:\w+ ){0,2}(?:desk|podium|lectern|microphone|table))"
)
# Never the first word of a person's name in this network's stories.
_THINGS = (
    r"(?!(?:Tesla|Falcon|Super|Starship|Starlink|Dragon|Model|New|Lake|North|"
    r"South|East|West|San|Los|Las|Mount|Fort|Port|Hong|Wall|White|Supreme|"
    r"Federal|European|American|Canadian|British|Chinese|Russian|Ukrainian|"
    r"Indian|Japanese|Korean|German|French|Two|Three|Four|Several|Young|Senior|"
    r"Medium|Wide|Close|Low|High|Side|Rear|Front|Aerial|The|An?|Hands?|Team|"
    r"Group|Bank|City|Space|Mission|Launch|Flight|Boston|Neural|Open|Google|"
    r"Apple|Amazon|Nvidia|Microsoft|Meta|Union|United|World|State|National)\b)"
)

# A tower, a river or a stadium named after somebody is not that person.
_NOT_A_PLACE = (
    r"(?!\s+(?:Tower|River|Stadium|Plaza|Street|Avenue|Road|Drive|Highway|"
    r"Bridge|Trail|Park|Airport|Center|Centre|Library|University|Institute|"
    r"Foundation|Organization|Media|Hotel|Prize|II|III|IV)\b)"
)

_NAMED = (
    rf"(?:(?:(?:Mr|Mrs|Ms|Dr)\.\s+)?(?:{_OFFICE}\s+)?"
    rf"(?:(?:{_WHOLE})|(?:{_THINGS}{_CAP}\s+){{0,2}}(?:{_SURNAMES}))\b{_NOT_A_PLACE}"
    rf"|{_OFFICE}\s+{_NOT_A_NAME}{_CAP}(?:\s+{_NOT_A_NAME}{_CAP})?)"
)
_FULL_NAME = rf"{_THINGS}{_CAP}\s+(?:{_CAP}\s+)?{_CAP}"

_POSSESSIVE_RE = re.compile(rf"\b{_NAMED}['’]s\s+")
_NAMED_LIST_RE = re.compile(
    rf"\b(?:{_NAMED}|{_FULL_NAME})(?:,\s+(?:{_NAMED}|{_FULL_NAME}))*,?\s+and\s+"
    rf"(?:{_NAMED}|{_FULL_NAME})(?=\s+{_HUMAN})")
_NAMED_RE = re.compile(rf"\b{_NAMED}\b")
_DOING_RE = re.compile(rf"\b{_FULL_NAME}(?=\s+{_HUMAN})")
# "NASA astronaut <name>": the job says enough, and reads better alone.
_ROLE_RE = re.compile(
    rf"\b(astronaut|cosmonaut|founder|co-founder|executive|analyst|investor|"
    rf"scientist|researcher|engineer|professor|author|writer|blogger|"
    rf"developer|economist|actor|singer|coach|skipper|sailor|driver|lawyer|"
    rf"judge|doctor)\s+{ONE}")


def anonymise(text: str) -> str:
    """*text* with every real person in it made unrecognisable."""
    raw = str(text or "")
    out = _POSSESSIVE_RE.sub("", raw)
    out = _NAMED_LIST_RE.sub(SEVERAL, out)
    # Before _DOING_RE, which would leave "Ukrainian" in front of a president.
    out = _NAMED_RE.sub(ONE, out)
    out = _DOING_RE.sub(ONE, out)
    if out == raw:
        return raw
    out = _ROLE_RE.sub(r"\1 seen from behind", out)
    out = re.sub(rf"\b(?:[Tt]he|[Aa]n?)\s+(?={ONE}|{SEVERAL})", "", out)
    out = re.sub(rf"{ONE}(?:,?\s+and\s+{ONE})+", SEVERAL, out)
    return out[:1].upper() + out[1:] if raw[:1].isupper() else out


def names_a_person(text: str) -> bool:
    """True when *text* (a picture's prompt) names a real person."""
    return anonymise(text) != str(text or "")
