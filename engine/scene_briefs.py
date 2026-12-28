"""Story-driven scene briefs for episode imagery (Sep 2026).

WHY: every Grok Imagine prompt used to LEAD with one of the show's static
``image_queries`` ("cybertruck", "tesla supercharger", …) and tack the
day's headline on as an 8-word tail — so a Tesla episode about FSD v14
and Q3 deliveries shipped the same four generic pictures as every other
episode, and the library blend then padded the slideshow with older
copies of the same generic pictures. Viewers said the imagery didn't
match what was being said. They were right.

This module turns the episode's actual stories into concrete,
photographable scene briefs — one per story/chapter — and those briefs
LEAD the prompts. One small Grok text call per episode (the same model
family as the digest; ~$0.005) writes the briefs; a deterministic
fallback (headline → visual subject phrase) keeps the pipeline running
with zero LLM dependency when the call fails, refuses, or is disabled.

Contract:
  - Briefs are VISUAL descriptions of a literal scene, never captions:
    no on-image text, no numbers rendered as text, no logos. The
    subject of each brief is the story it belongs to.
  - No real person is named (``engine.picture_people``): the prompt asks
    for the place, the object or the work, and a name that comes back
    anyway is made unrecognisable here.
  - Output order == input story order, so scene i belongs to story i
    and the chapter scheduler's context map keys on that.
  - Never raises. ``[]`` means "use the legacy image_queries prompts".
"""

from __future__ import annotations

import json
import logging
import re
from typing import List, Optional, Sequence

from engine.picture_people import RULE as _NO_REAL_PEOPLE
from engine.picture_people import anonymise

logger = logging.getLogger(__name__)

# Hard bounds on what a brief may look like — a caption-length line is a
# text-banner risk (July 2026: Grok painted the headline as chyron text).
_MIN_WORDS = 6
_MAX_WORDS = 32
_MAX_BRIEFS = 12

# Words that mean the model is describing a title card, not a scene, or a
# thing that has to be read. The painter's writing is gibberish: a drawing of
# "three labeled garments" came out with "Bagi cery" beside a coat, on a
# Russian lesson (Привет, Русский! Ep084, Dec 28 2026).
_TEXTY = re.compile(
    r"\b(headline|caption|title card|chyron|banner|logo|text overlay|"
    r"typography|infographic|chart with numbers|watermark|lettering|"
    r"hand-?writ(?:ten|ing)|inscri(?:bed|ptions?)|labell?ed|equations?|"
    r"sparklines?|(?:bar|line|pie|stock|price|number|candlestick) (?:chart|graph)s?|"
    r"checklists?|spreadsheets?|receipts?|name ?(?:plate|tag)s?|"
    r"(?:flash|answer|prompt|cue|index|score|quiz|question|report) ?cards?|"
    r"log-?in (?:card|page|screen)s?|code (?:page|sheet)s?|print-?outs?|diagrams?|"
    r"dashboard mock-?ups?|code[\w ]{0,20} terminal|calendar pages?|crossed[- ]out|"
    r"printed (?:pages?|papers?|sheets?|documents?|reports?|text)|sign areas?|signage|"
    r"(?:software|app|web|user) interfaces?)\b", re.I)
_CALLED_POSTER = re.compile(r"^(?:the )?(?:video |opening )?poster(?: shot| picture)?\s*[:,–-]\s*", re.I)
_IN_BRACKETS = re.compile(r"\s*\([^()]*\)")
#: What is not there is painted all the same ("no wires visible"), and a
#: "wheelless" Cybercab, which has no steering wheel, comes out without wheels.
#: Cut where it ends its clause; anywhere else the rest of the scene hangs on it.
_ABSENT = re.compile(
    r"(?:,\s*(?:and |but )?|\s+(?:and |but )?)(?:with(?: no|out)|(?<=, )no|lacking|minus)"
    r"(?:\s+(?!(?:on|in|at|under|along|beside|above|near|through|across|over|against|behind"
    r"|between|from|into|toward|holding|parked|standing)\b)[\w'’-]+){1,6}(?=\s*[,;.]|\s*$)"
    r"|\b(?:steering[- ])?wheel-?less\b\s*(?=[A-Z])", re.I)
_LABELED_THING = re.compile(r"\blabell?ed (?=[a-z])(?!(?:with|as|by|in|for|and)\b)")


def _clean_brief(raw: str) -> str:
    t = re.sub(r"\s+", " ", str(raw or "")).strip().strip('"“”').strip()
    t = _CALLED_POSTER.sub("", t.rstrip(".;,"))
    t = _IN_BRACKETS.sub("", t)        # "three tokens (yes, no, score)": the tokens
    t = _ABSENT.sub("", t).strip(" ,")
    return _LABELED_THING.sub("", t)   # "three labeled garments": the garments


def _brief_ok(t: str) -> bool:
    n = len(t.split())
    return _MIN_WORDS <= n <= _MAX_WORDS and not _TEXTY.search(t)


def _brief_tokens(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2}


def dedupe_briefs(briefs: Sequence[str], *, threshold: float = 0.8) -> List[str]:
    """Drop a brief that repeats an earlier one (exact, or >= *threshold*
    token overlap of the shorter brief).

    Oct 11 2026: Omni View Ep202 rendered "Collapsed concrete apartment
    blocks…" twice per aspect and Tesla Ep631 three near-identical rows of
    humanoid robots — two stories about one event become two copies of one
    picture. Order is kept; the first telling wins.
    """
    seq = list(briefs or [])
    return [seq[i].strip() for i in dedupe_brief_indices(seq, threshold=threshold)]


def dedupe_brief_indices(briefs: Sequence[str], *,
                         threshold: float = 0.8) -> List[int]:
    """The indices :func:`dedupe_briefs` keeps, in order (Dec 1 2026), so a
    caller can keep each kept brief paired with the story it was written for."""
    out: List[int] = []
    kept: List[set] = []
    for i, raw in enumerate(briefs or []):
        t = (raw or "").strip()
        if not t:
            continue
        toks = _brief_tokens(t)
        dup = False
        for k in kept:
            small = min(len(toks), len(k)) or 1
            if toks == k or len(toks & k) / small >= threshold:
                dup = True
                break
        if not dup:
            out.append(i)
            kept.append(toks)
    return out


_SECTION_RE = re.compile(r"^#{2,3}\s+(.+?)\s*$")
_SKIP_SECTIONS = re.compile(
    r"\b(closing|teaser|sources?|what you need to know|wyntk|before we go|"
    r"quick hits|also today|on the (horizon|calendar)|the tape|market watch|"
    r"portfolio|week in review|listener)\b", re.I)


def essay_section_leads(digest_text: str, *, max_n: int = 4) -> List[str]:
    """First prose sentence of each essay-shaped digest section.

    Story headlines come only from numbered items, so a digest carrying two
    items and three essays (SpaceX Ep127: Engineering Deep Dive, AI &
    Compute, Community Buzz) produced two briefs and the image set was
    padded with static keywords. A section whose body opens on prose — not
    a numbered or bulleted list — contributes its first sentence.
    """
    leads: List[str] = []
    lines = (digest_text or "").splitlines()
    i = 0
    while i < len(lines) and len(leads) < max_n:
        m = _SECTION_RE.match(lines[i].strip())
        i += 1
        if not m or _SKIP_SECTIONS.search(m.group(1)):
            continue
        while i < len(lines) and not lines[i].strip():
            i += 1
        if i >= len(lines):
            break
        body = lines[i].strip()
        if (not body or body.startswith(("#", "-", "*", ">", "|"))
                or re.match(r"^\d+[.)]\s", body)):
            continue
        body = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", body)
        body = re.sub(r"[*_`]", "", body)
        first = re.split(r"(?<=[.!?])\s", body, maxsplit=1)[0].strip()
        if 6 <= len(first.split()) <= 40:
            leads.append(first)
    return leads


def deterministic_briefs(
    headlines: Sequence[str], *, hook: str = "", max_n: int = _MAX_BRIEFS,
) -> List[str]:
    """LLM-free briefs: the visual-subject phrase of each headline.

    Weaker than the model-written briefs (a headline names an event,
    not a picture) but strictly better than a static keyword, and it is
    what ships whenever the model path is off or fails.
    """
    from engine.grok_imagine import _visual_subject_phrase

    out: List[str] = []
    seen: set = set()
    for h in list(headlines or []) + ([hook] if hook else []):
        s = anonymise(_visual_subject_phrase(h, max_words=10))
        key = s.lower()
        if len(s.split()) >= 3 and key not in seen:
            seen.add(key)
            out.append(s)
        if len(out) >= max_n:
            break
    return out


def _parse_json_array(text: str) -> Optional[list]:
    """Tolerant JSON-array extraction (models wrap arrays in prose/fences)."""
    if not text:
        return None
    m = re.search(r"\[[\s\S]*\]", text)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, list) else None


def _style_feedback_line(feedback: Optional[dict]) -> str:
    """One sentence, or "" — what has held this show's viewers.

    Shape only: the phrases are the report's own mined style tags, so
    the line carries no quotable specimen scene.
    """
    if not isinstance(feedback, dict):
        return ""
    fav = [str(t).strip() for t in (feedback.get("favoured") or []) if str(t).strip()][:2]
    avo = [str(t).strip() for t in (feedback.get("avoided") or []) if str(t).strip()][:2]
    if not fav and not avo:
        return ""
    parts = []
    if fav:
        parts.append(f"scenes with {' and '.join(fav)} have held this show's viewers")
    if avo:
        parts.append(f"scenes with {' and '.join(avo)} have not")
    return " Audience note: " + "; ".join(parts) + "."


_STORY_STOP = frozenset(
    "the a an and or of to in on for with from by at as is are was were be "
    "its it this that than more over after into about new says said".split())


def _story_tokens(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower().replace("’", "'"))
            if len(w) > 2 and w not in _STORY_STOP}


def _distinct_stories(stories: Sequence[str], *, threshold: float = 0.6) -> List[str]:
    """Drop a story line that retells an earlier one (>= *threshold* of the
    shorter line's content words shared); order kept, the first wins."""
    out: List[str] = []
    kept: List[set] = []
    for st in stories:
        toks = _story_tokens(st)
        if toks and any(len(toks & k) / (min(len(toks), len(k)) or 1) >= threshold
                        for k in kept):
            continue
        out.append(st)
        kept.append(toks)
    return out


#: The drawing model knows Falcon 9 by name and not Mars Odyssey: told only
#: "the orbiter", it drew a Space Shuttle over Mars (Dec 28 2026 rehearsal).
#: And six satellites stood on the outside of the rocket that carried them.
BY_ITS_LOOKS = (
    "a vehicle, a machine, a spacecraft or a device carries its maker, its name "
    "and its looks (shape, colour, size, main parts) in every scene it is in, "
    "because the artist may not know the name; a scene holds only what a camera "
    "standing there would see: what is shut inside a thing is not seen from "
    "outside, and what is absent is never mentioned, only what is there instead"
)
#: Said last, where it is heeded: from its second picture on a Tesla Short
#: spoke of "the car", and got a gold saloon of no make (Dec 28 2026).
EACH_ALONE = (
    "Every string is painted by an artist who is given that string alone, "
    "neither the story nor the others: it stands by itself and names what it "
    "shows in full, also when an earlier one has shown it."
)
#: And it cannot write: whatever has a word on it comes out as gibberish.
NOTHING_TO_READ = (
    "nothing that would have to be read in any scene (no text, numbers, labels, "
    "logos, charts, captions, written or printed pages, screens with writing or "
    "signage)"
)


def house_style(youtube, default: str = "photorealistic news photo") -> str:
    """What every picture editor is told about a show's pictures: its style
    line, then what they show and never show (``youtube.picture_direction``).

    The image model is given the style line alone: name a thing it must leave
    out, and it draws one.
    """
    style = str(getattr(youtube, "grok_image_descriptor", default) or "").strip()
    direction = " ".join(str(getattr(youtube, "picture_direction", "") or "").split())
    return f"{style.rstrip('.')}. {direction.rstrip('.')}" if direction else style


def generate_scene_briefs(
    headlines: Sequence[str],
    *,
    hook: str = "",
    show_name: str = "",
    show_descriptor: str = "",
    max_n: int = 8,
    model: str = "grok-4.3",
    enabled: bool = True,
    style_feedback: Optional[dict] = None,
    tracker: Optional[dict] = None,
    stories_out: Optional[List[str]] = None,
) -> List[str]:
    """One concrete visual scene brief per story, in story order.

    *stories_out* (Dec 1 2026): when given, it is filled with the story
    line each returned brief was written FOR, index for index. The hook
    leads the story list and a repeated brief is dropped, so brief ``i`` is
    not ``headlines[i]``; pairing them put each picture's chapter context
    one story late.

    *tracker* (Oct 2 2026): the episode's credit tracker; when given, the
    one Grok call is recorded as the ``scene_briefs`` step. ``None`` is
    byte-identical to the pre-pass behaviour (the call ran unrecorded).

    Falls back to :func:`deterministic_briefs` on any failure, refusal,
    malformed output, or when *enabled* is False. Returns at most
    *max_n* briefs; ``[]`` only when there are no usable headlines at
    all (caller then keeps the legacy image_queries prompts).

    ``style_feedback`` (Sep 22 2026 — ``engine.gallery_library.
    style_feedback_for``): ``{"favoured": [...], "avoided": [...]}``
    renders ONE audience-note sentence into the prompt; ``None`` (the
    default, and any empty feedback) leaves the prompt byte-identical.
    """
    stories = [str(h).strip() for h in (headlines or []) if str(h).strip()]
    if hook and hook.strip() and hook.strip() not in stories:
        stories = [hook.strip()] + stories
    # Dec 1 2026: one story, one brief. The hook, the digest's hook line and
    # the lead item's own headline are often the same story in three
    # wordings (Tesla Ep679: three of eight pictures were one boardroom).
    stories = _distinct_stories(stories)
    stories = stories[:max(1, min(int(max_n), _MAX_BRIEFS))]
    if not stories:
        return []
    # One fallback per story, aligned by index ("" where the headline has
    # no usable subject), so a fallback brief keeps its own story.
    fallback = [(deterministic_briefs([st], max_n=1) or [""])[0] for st in stories]

    def _kept(seq: List[str]) -> List[str]:
        idx = dedupe_brief_indices(seq)
        if stories_out is not None:
            stories_out[:] = [stories[i] if i < len(stories) else "" for i in idx]
        return [seq[i].strip() for i in idx]

    if not enabled:
        return _kept(fallback)

    numbered = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(stories))
    prompt = (
        f"You are the picture editor for \"{show_name or 'a daily news podcast'}\". "
        f"House visual style: {show_descriptor or 'photorealistic editorial photography'}.\n\n"
        f"For EACH story below, write ONE concrete, literal, photographable "
        f"scene that a viewer would immediately recognise as being about "
        f"that story — the specific object, place, machine, person-at-work, "
        f"or moment the story is about, with a setting, a time of day or "
        f"lighting, and a camera angle. {_MIN_WORDS}-{_MAX_WORDS} words each. "
        f"Rules: describe only things that can be photographed; {NOTHING_TO_READ}; "
        f"{_NO_REAL_PEOPLE}; {BY_ITS_LOOKS}; never invent facts beyond the story line; keep "
        f"the subject matter faithful to the story's actual topic."
        f"{_style_feedback_line(style_feedback)}\n\n"
        f"Stories:\n{numbered}\n\n"
        f"Return ONLY a JSON array of {len(stories)} strings, in the same "
        f"order, nothing else."
    )
    try:
        from engine.generator import _call_grok

        text, _meta = _call_grok(
            prompt, model=model, temperature=0.6,
            max_tokens=120 * len(stories) + 200,
        )
        # Record BEFORE parsing: a response the parser rejects was billed.
        from engine.tracking import record_llm_usage_from_meta
        record_llm_usage_from_meta(tracker, "scene_briefs", _meta)
        data = _parse_json_array(text)
        if not data:
            raise ValueError("no JSON array in scene-brief response")
        briefs: List[str] = []
        for i, item in enumerate(data[:len(stories)]):
            t = _clean_brief(item if isinstance(item, str) else "")
            if _brief_ok(t):
                briefs.append(anonymise(t))
            else:
                briefs.append(fallback[i])   # per-slot fallback keeps order
        # Pad with deterministic briefs if the model returned fewer.
        while len(briefs) < len(stories):
            briefs.append(fallback[len(briefs)])
        if sum(1 for b in briefs if b) < max(2, len(stories) // 2):
            raise ValueError("too few usable briefs")
        briefs = _kept(briefs)
        logger.info("scene briefs: %d model-written for %s", len(briefs),
                    show_name or "show")
        return briefs
    except Exception as exc:  # noqa: BLE001 — briefs are best-effort
        logger.warning("scene briefs: model path failed (%s) — "
                       "deterministic fallback (%d)", exc,
                       sum(1 for b in fallback if b))
        return _kept(fallback)
