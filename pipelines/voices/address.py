"""How a guest is addressed on air.

Sept 15 2026. Mira called Dr. Adrian Wolfberg "Adrian" for an hour. A
first name is right for most guests and wrong for a scholar being
interviewed about their field: the courtesy costs nothing and its absence
is the first thing that listener notices. So an earned doctorate or
professorship is honoured unless the guest tells us otherwise.

Where the honorific comes from, in order:
1. ``guest_applications.honorific`` — set by hand, and the last word. The
   empty string is a decision too: it means "use my first name", which is
   how a guest who says "please just call me Adrian" is recorded.
2. The letters after their name or in their title — PhD, Ph.D., DPhil,
   Sc.D., Ed.D., MD, DVM, or a leading Dr./Doctor/Professor/Prof.

``spoken`` is what Mira says out loud ("Doctor Wolfberg"), ``written`` is
what a transcript label or an email uses ("Dr. Wolfberg"). A guest with no
honorific keeps their first name in both, which is what every episode so
far has done.

And how a guest is spoken OF (Dec 27 2026). Nothing told the writers which
pronoun a guest uses, so they took one from the first name: one guest's notes,
newsletter and the post drafted for the guest's own profile all had it wrong.
``pronouns`` reads it from the application or says that nobody told us, and
``pronoun_rule`` is the line every prompt that writes about a guest carries.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterator

# Written form -> spoken form. Mira reads "Dr." correctly most of the time
# and "Doctor" every time, and the narration prompts are read aloud.
_SPOKEN = {"Dr.": "Doctor", "Prof.": "Professor"}

_DOCTORATES = re.compile(
    r"(?:^|[\s,(])(?:ph\.?\s?d|d\.?phil|sc\.?d|ed\.?d|dr\.?p\.?h|"
    r"m\.?d|d\.?v\.?m|d\.?d\.?s|psy\.?d|j\.?s\.?d)\b",
    re.IGNORECASE)
_PROFESSOR = re.compile(r"\b(?:professor|prof\.)\b", re.IGNORECASE)
_DOCTOR_PREFIX = re.compile(r"^\s*(?:dr\.?|doctor)\s+", re.IGNORECASE)


def honorific(app: Dict[str, Any]) -> str:
    """"Dr.", "Prof." or "" — the written honorific for this guest."""
    if app is None:
        return ""
    if "honorific" in app and app.get("honorific") is not None:
        return str(app.get("honorific") or "").strip()
    haystack = " ".join(str(app.get(k) or "") for k in ("name", "title", "bio"))
    if _PROFESSOR.search(haystack):
        return "Prof."
    if _DOCTOR_PREFIX.search(str(app.get("name") or "")) or _DOCTORATES.search(haystack):
        return "Dr."
    return ""


def surname(app: Dict[str, Any]) -> str:
    name = _DOCTOR_PREFIX.sub("", str((app or {}).get("name") or "").strip())
    # Drop trailing credentials so "Adrian Wolfberg, PhD" does not become
    # "Doctor PhD".
    name = re.split(r"\s*,\s*", name)[0].strip()
    parts = [p for p in name.split() if p]
    return parts[-1] if len(parts) > 1 else (parts[0] if parts else "")


def first_name(app: Dict[str, Any]) -> str:
    name = _DOCTOR_PREFIX.sub("", str((app or {}).get("name") or "").strip())
    parts = [p for p in re.split(r"\s*,\s*", name)[0].split() if p]
    return parts[0] if parts else "Guest"


def written(app: Dict[str, Any]) -> str:
    """"Dr. Wolfberg", or the first name when there is no honorific."""
    h = honorific(app)
    last = surname(app)
    return f"{h} {last}" if h and last else first_name(app)


def spoken(app: Dict[str, Any]) -> str:
    """"Doctor Wolfberg" — the form Mira says out loud."""
    h = honorific(app)
    last = surname(app)
    if not h or not last:
        return first_name(app)
    return f"{_SPOKEN.get(h, h)} {last}"


def address_rule(app: Dict[str, Any]) -> str:
    """One line of instruction for a prompt that will be read aloud."""
    if not honorific(app):
        return (f"Address the guest as {first_name(app)} — their first name, "
                "warmly and naturally.")
    return (f"Address the guest as {spoken(app)}. They hold a doctorate, so "
            f"use it: {spoken(app)} on first address and whenever you name "
            "them, and their first name ONLY if they invite you to. If they "
            "say to call them by their first name, do it from that moment on "
            "and do not make a thing of it.")


# "she/her", wherever the guest or whoever edits the application put it.
_STATED = re.compile(r"\b(she|he|they)\s*/\s*(?:hers?|him|his|them|theirs?)\b", re.IGNORECASE)
# The private note on an application, which nobody but us reads. It can carry
# somebody else's signature, so there it has to say what it is.
_NOTED = re.compile(r"\bpronouns?\s*[:=]\s*(she|he|they)\b", re.IGNORECASE)
_FIRST_PERSON = re.compile(r"\b(?:I|[Mm]y)\b")
# A bio written about the guest: "She leads...", "Her company...". A his or a
# her further into a sentence is as often somebody else's.
_OF_THEM = re.compile(r"\b(he|she)\b|(?:^|[.!?]\s+)(his|her)\b", re.IGNORECASE)
_HE_OR_SHE = re.compile(r"he|she|him|his|hers?|himself|herself", re.IGNORECASE)
_QUOTED = re.compile(r"\"[^\"]*\"|\u201c[^\u201d]*\u201d")

#: What a writer is told when it did it anyway.
GUESSED = ("it says he or she of a guest who has not told us which; use their name or they "
           "(somebody else in the story keeps theirs)")


def pronouns(app: Dict[str, Any]) -> str:
    """"she", "he" or "they" when the guest's application says so, else ""."""
    app = app or {}
    stated = (_NOTED.search(str(app.get("notes") or ""))
              or _STATED.search(" ".join(str(app.get(k) or "") for k in ("name", "title", "bio"))))
    if stated:
        return stated.group(1).lower()
    about = " ".join(str(app.get(k) or "").strip() for k in ("bio", "pitch_summary"))
    if _FIRST_PERSON.search(about):
        return ""           # in their own voice, any he or she is somebody else
    said = {"she" if (a or b).lower() in ("she", "her") else "he" for a, b in _OF_THEM.findall(about)}
    return said.pop() if len(said) == 1 else ""


def pronoun_rule(app: Dict[str, Any]) -> str:
    """One line for a prompt that writes about the guest."""
    known = pronouns(app)
    if known:
        return f"Pronouns: {written(app)}'s own application says \"{known}\". Use no other for them."
    return (f"Pronouns: nobody has told us which {written(app)} uses, and a name does not settle it. Write "
            f"\"{written(app)}\" or \"they\", never \"he\" or \"she\". Anybody else in the story keeps theirs.")


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple, dict)):
        for v in (value.values() if isinstance(value, dict) else value):
            yield from _strings(v)


def guessed(value: Any, app: Dict[str, Any], cohost: str = "") -> bool:
    """Does something written in the show's voice call the guest he or she when
    nobody told us which? A quotation is the guest's own, and after Mira's or
    the co-host's name a he or a she is theirs. It cannot tell the guest from
    somebody they talk about, so it earns a second try and never a refusal."""
    if pronouns(app):
        return False
    guest = {first_name(app).lower(), surname(app).lower()}
    ours = {w.lower() for w in ["Mira", *(cohost or "").split()]} - guest
    for text in _strings(value):
        theirs = True
        for word in re.findall(r"[^\W\d_]+", _QUOTED.sub(" ", text)):
            if word.lower() in guest:
                theirs = True
            elif word.lower() in ours:
                theirs = False
            elif theirs and _HE_OR_SHE.fullmatch(word):
                return True
    return False
