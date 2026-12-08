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
  the script's spelled-out number) and the script side is not a spelled
  letter run ("T S L A");
* both runs are at most four words.

Everything else keeps Whisper's words, and the timings are never touched:
a corrected run occupies the first word's slot. A run of plain lowercase
words ("and"/"in") is never swapped, because there the audio itself may
differ from the script. ``youtube.caption_script_text`` switches it off.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from typing import List, Optional, Sequence, Tuple

MAX_RUN = 4
# Letters are any script's letters: an ASCII-only class split "Montréal" into
# "Montr" + "al" and the first caption day (Dec 2 2026) shipped "Montr al",
# "ric Duhaime" and "Jyv skyl" on Top World and Planetterrian.
_TOKEN = re.compile(r"[^\W_][\w'’.\-]*[^\W_]|[^\W_]")
_TRAIL = ".,;:!?\"')”"


def _norm(text: str) -> str:
    """Lowercase letters and digits with accents folded ("Montréal" and
    Whisper's "Montreal" read the same, so neither is swapped)."""
    folded = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in folded if c.isalnum() and not unicodedata.combining(c)
                   and c != "_")


def script_tokens(script: str) -> List[str]:
    return _TOKEN.findall(script or "")


def _initial_flags(script: str) -> List[bool]:
    """For each script token, whether it opens a sentence (its capital then
    says nothing about a name: "Do", "An")."""
    flags: List[bool] = []
    prev_end = 0
    text = script or ""
    for m in _TOKEN.finditer(text):
        before = text[prev_end:m.start()]
        opens = not flags or bool(re.search(r"[.?!:\n]\s*[\"'“(]*\s*$", before)) \
            or (flags and text[max(0, m.start() - 2):m.start()].strip() == "" and
                bool(re.search(r"[.?!]$", text[:m.start()].rstrip())))
        flags.append(bool(opens))
        prev_end = m.end()
    return flags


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


def _takes_script(ws: Sequence[str], ss: Sequence[str],
                  initial: Sequence[bool]) -> bool:
    if not ws or not ss or len(ws) > MAX_RUN or len(ss) > MAX_RUN:
        return False
    if len(_norm("".join(ss))) < 2:
        return False   # one letter is never worth a swap ("-wide" / "Y")
    if any(re.search(r"\d", t) for t in list(ws) + list(ss)):
        return False
    if _letter_run(ss):
        return False
    if not any(_is_name(t, f) for t, f in zip(ss, initial)):
        return False
    a, b = _norm("".join(ws)), _norm("".join(ss))
    if a == b or a == b + "s" or b == a + "s":
        return False   # same word, or only a possessive/plural apart
    return True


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


def _number_fix(ws: Sequence[str], ss: Sequence[str]) -> Optional[str]:
    if not ws or len(ws) > MAX_NUMBER_RUN:
        return None
    joined = " ".join(ws)
    groups = re.findall(r"\d[\d\u202f\u00a0 ]*\d|\d", joined)
    if len(groups) != 1:
        return None
    k = _fr_number_prefix(ss)
    if k == 0 or k > MAX_NUMBER_RUN or len(ss) - k > 1:
        return None
    value = french_number_value(ss[:k])
    if value is None:
        return None
    heard = int(re.sub(r"\D", "", groups[0]))
    if heard == value:
        return None
    return joined.replace(groups[0], str(value), 1)


def correct_words(words: Sequence[str], script: str,
                  lang: Optional[str] = None) -> Tuple[List[str], List[Tuple[str, str]]]:
    """``(words, swaps)``: Whisper's words (each with its own leading space)
    with name runs spelled as the script spells them; a run's later slots
    become ``""``. Same length as *words*, so timings are kept. With
    ``lang="fr"`` a misheard number takes the script's value too."""
    out = list(words)
    swaps: List[Tuple[str, str]] = []
    stoks = script_tokens(script)
    initial = _initial_flags(script)
    if not words or not stoks:
        return out, swaps
    wn = [_norm(w) for w in words]
    sn = [_norm(s) for s in stoks]
    sm = difflib.SequenceMatcher(None, wn, sn, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != "replace":
            continue
        ws = [w.strip() for w in words[i1:i2]]
        ss = stoks[j1:j2]
        if lang == "fr":
            fixed = _number_fix(ws, ss)
            if fixed is not None:
                lead = " " if str(words[i1]).startswith(" ") else ""
                out[i1] = lead + fixed
                for k in range(i1 + 1, i2):
                    out[k] = ""
                swaps.append((" ".join(ws), fixed))
                continue
        if not _takes_script(ws, ss, initial[j1:j2]):
            continue
        last = ws[-1]
        trail = last[len(last.rstrip(_TRAIL)):]
        rep = " ".join(ss).rstrip(".") + trail
        lead = " " if str(words[i1]).startswith(" ") else ""
        out[i1] = lead + rep
        for k in range(i1 + 1, i2):
            out[k] = ""
        swaps.append((" ".join(ws), rep))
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


def captioned_transcript(transcript_path, script: Optional[str], out_dir=None,
                         lang: Optional[str] = None):
    """``(path, swaps)``: a copy of the Whisper transcript JSON whose word
    and segment texts carry the script's spelling of names, for the caption
    builders only. The timings are the transcript's own; a swapped run's
    later words are folded into its first word (that word's end moves to the
    run's end). With no script, no swap, or any failure the original path
    comes back unchanged."""
    import json
    import logging
    from pathlib import Path

    log = logging.getLogger(__name__)
    try:
        if not script or transcript_path is None:
            return transcript_path, 0
        src = Path(transcript_path)
        data = json.loads(src.read_text(encoding="utf-8"))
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
            ws = [w for w in seg["words"] if not isinstance(w, dict) or id(w) in keep]
            seg["words"] = ws
            from engine.captions import join_split_text
            seg["text"] = join_split_text(" ".join(
                str(w.get("word", "")).strip() for w in ws
                if isinstance(w, dict)).strip())
        out = Path(out_dir) if out_dir else src.parent
        out.mkdir(parents=True, exist_ok=True)
        dst = out / f"{src.stem}_captions.json"
        dst.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return dst, len(swaps)
    except Exception as exc:  # noqa: BLE001 — captions fall back to Whisper's words
        log.warning("caption script spelling skipped: %s", exc)
        return transcript_path, 0
