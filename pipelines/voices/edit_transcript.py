"""The transcript of the EDIT, and the guest's cuts applied to it (Oct 21 2026).

Two promises the show makes to a guest were kept by hand until now:

* "You approve what publishes." The review page showed the ROOM's transcript
  while the published audio was the edit of it, so the text a guest signed
  off carried lines the edit had removed, and timestamps that pointed at a
  recording nobody would hear. ``transcript_of_the_edit`` walks the EDL in
  running order with the real duration of every piece and re-stamps each
  surviving line on the edit's own clock; narration reads as
  ``Mira (narration)``.
* "Cut anything from it." The guest's cut requests were free text on the
  package and ``produce_episode`` applied them to a file ``publish_episode``
  never ships. ``apply_windows`` splits the conversation cuts of an EDL around
  every window the guest marked, on the clock the EDL addresses, so the file
  the assembler builds — the one that publishes — carries none of it.

Both are pure functions of the EDL so they can be tested without audio.
The clocks:

* ``room`` — the transcript's clock (``[mm:ss]`` from the room opening).
* ``leg`` — the clock the EDL's conversation cuts address: the room clock
  minus ``room_offset_sec`` (auto_edit's ``_leg_offset``; 0 once every track
  is placed on the room's clock, which is the usual case since Sept 2026).
* ``edit`` — the published file's clock, which only the assembler knows,
  because narration lengths are measured after they are synthesised.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

_LINE = re.compile(r"^\[(\d{1,2}):(\d{2})(?::(\d{2}))?\]\s*([^:]+):\s*(.*)$")
_CONVERSATION = ("run:", "track:", "mix:")

# A window the guest marks is widened by this much either side so the edge of
# a word never survives (the same pad the cutter leaves around a seam).
WINDOW_PAD_SEC = 0.35


def _is_conversation(cut: dict) -> bool:
    return (str(cut.get("from", "")).startswith(_CONVERSATION)
            or bool(cut.get("balance")))


def parse_lines(transcript: str) -> List[Tuple[float, str, str]]:
    """``[(room_sec, who, text)]`` for every stamped line."""
    out = []
    for raw in (transcript or "").splitlines():
        m = _LINE.match(raw.strip())
        if not m:
            continue
        h, mm, ss, who, text = m.groups()
        at = (int(h) * 3600 + int(mm) * 60 + int(ss)) if ss else (int(h) * 60 + int(mm))
        out.append((float(at), who.strip(), text.strip()))
    return out


def stamp(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    if s >= 3600:
        return f"[{s // 3600}:{(s % 3600) // 60:02d}:{s % 60:02d}]"
    return f"[{s // 60:02d}:{s % 60:02d}]"


# ---------------------------------------------------------------------------
# The guest's windows
# ---------------------------------------------------------------------------

def normalise_windows(windows: Any) -> List[Dict[str, Any]]:
    """The guest's cut windows as ``[{start_sec, end_sec, line}]`` on the room
    clock, sorted, merged where they touch, anything unusable dropped.

    The Worker stores what the guest clicked; a window with no numbers (a
    free-text note) is not a window and stays Patrick's to resolve, as the
    produce path has always said."""
    rows = []
    for w in windows or []:
        if not isinstance(w, dict):
            continue
        try:
            a = float(w.get("start_sec", w.get("start")))
            b = float(w.get("end_sec", w.get("end")))
        except (TypeError, ValueError):
            continue
        if not (b > a >= 0):
            continue
        rows.append({"start_sec": a, "end_sec": b, "line": str(w.get("line") or "")})
    rows.sort(key=lambda w: w["start_sec"])
    merged: List[Dict[str, Any]] = []
    for w in rows:
        if merged and w["start_sec"] <= merged[-1]["end_sec"] + WINDOW_PAD_SEC:
            merged[-1]["end_sec"] = max(merged[-1]["end_sec"], w["end_sec"])
            if w["line"] and w["line"] not in merged[-1]["line"]:
                merged[-1]["line"] = (merged[-1]["line"] + " / " + w["line"]).strip(" /")
        else:
            merged.append(dict(w))
    return merged


def windows_hash(windows: Any) -> str:
    """A stable fingerprint of the windows an edit was built against.

    ``publish_episode`` compares the package's current windows with the one
    the assembler recorded on the shipped file: a guest who marks a cut after
    the edit was built must never have the older file publish. Empty windows
    hash to ``""`` so an edit built before any were marked reads as "none".
    """
    rows = normalise_windows(windows)
    if not rows:
        return ""
    body = json.dumps([[round(w["start_sec"], 2), round(w["end_sec"], 2)] for w in rows])
    return hashlib.sha1(body.encode("utf-8")).hexdigest()[:16]


def apply_windows(cuts: List[dict], windows: Any,
                  room_offset_sec: float = 0.0) -> Tuple[List[dict], int]:
    """Split every conversation cut around the guest's windows.

    Returns ``(cuts, applied)`` where *applied* counts the windows that
    touched audio the edit was going to keep. A window inside a stretch the
    edit had already dropped costs nothing and is still "applied": the
    published file carries none of it either way. A ``gap`` is placed where a
    window splits a cut so the seam breathes like the cutter's own.
    """
    rows = normalise_windows(windows)
    if not rows or not cuts:
        return list(cuts), 0
    leg_windows = [(max(0.0, w["start_sec"] - room_offset_sec - WINDOW_PAD_SEC),
                    max(0.0, w["end_sec"] - room_offset_sec + WINDOW_PAD_SEC), w)
                   for w in rows]
    out: List[dict] = []
    touched = set()
    for cut in cuts:
        if not _is_conversation(cut) or cut.get("start") is None or cut.get("end") is None:
            out.append(cut)
            continue
        pieces = [(float(cut["start"]), float(cut["end"]))]
        for a, b, w in leg_windows:
            nxt = []
            for s, e in pieces:
                if b <= s or a >= e:
                    nxt.append((s, e))
                    continue
                touched.add(id(w))
                if a > s:
                    nxt.append((s, a))
                if b < e:
                    nxt.append((b, e))
            pieces = nxt
        if not pieces:
            # The whole cut was inside a window: it goes, and so does the gap
            # the cutter put after it (the next entry), if any.
            continue
        for i, (s, e) in enumerate(pieces):
            if i:
                out.append({"gap": 0.4})
            piece = {**cut, "start": round(s, 2), "end": round(e, 2)}
            if i:
                piece["note"] = "after a passage the guest asked to have out"
            if s != float(cut["start"]):
                # It opens where the passage ended, never back on the line.
                piece.pop("opens_on", None)
            # A mute inside the removed span no longer has anything to mute.
            if piece.get("mute"):
                piece["mute"] = [m for m in piece["mute"]
                                 if s <= float(m["from"]) and float(m["to"]) <= e]
                if not piece["mute"]:
                    piece.pop("mute")
            out.append(piece)
    # Two gaps in a row (a cut removed entirely) collapse to one.
    cleaned: List[dict] = []
    for c in out:
        if c.get("gap") is not None and cleaned and cleaned[-1].get("gap") is not None:
            cleaned[-1] = {"gap": max(float(cleaned[-1]["gap"]), float(c["gap"]))}
            continue
        cleaned.append(c)
    # Every window either touched kept audio or fell inside a drop; both mean
    # the published file carries none of it.
    return cleaned, len(rows)


def windows_marked_on_the_edit(windows: Any) -> bool:
    """True when any window still carries the edit's clock (``clock: "edit"``)."""
    return any(isinstance(w, dict) and w.get("clock") == "edit" for w in windows or [])


def windows_to_room_clock(windows: Any, clock: List[List[float]]) -> List[Dict[str, Any]]:
    """The guest's windows, every one on the room's clock (Nov 6 2026).

    The review page shows the transcript of the EDIT, so a line the guest
    clicks carries the edit's time; ``apply_windows`` cuts on the room's.
    Blaine Mathieu marked two lines at 26:59 and 27:06 of his episode, which
    sit at 29:18 of the room, and the windows as stored would have cut a
    different passage of his. *clock* is the stored ``edit_clock`` of the
    edit the guest reviewed. A window that spans a seam becomes one window
    per stretch of the room it covers; the part that falls on narration or a
    gap has no room time and nothing to cut. A window already on the room's
    clock passes through unchanged."""
    out: List[Dict[str, Any]] = []
    for w in windows or []:
        if not isinstance(w, dict):
            continue
        if w.get("clock") != "edit":
            out.append(w)
            continue
        try:
            ws = float(w.get("start_sec", w.get("start")))
            we = float(w.get("end_sec", w.get("end")))
        except (TypeError, ValueError):
            continue
        for seg in clock or []:
            a, b, ea = float(seg[0]), float(seg[1]), float(seg[2])
            sc = float(seg[3]) if len(seg) > 3 else 1.0
            if sc <= 0:
                continue
            eb = ea + (b - a) * sc
            lo, hi = max(ws, ea), min(we, eb)
            if hi <= lo:
                continue
            out.append({"start_sec": round(a + (lo - ea) / sc, 2),
                        "end_sec": round(a + (hi - ea) / sc, 2),
                        "line": str(w.get("line") or ""),
                        "clock": "room",
                        "edit_start_sec": ws, "edit_end_sec": we})
    return out


# ---------------------------------------------------------------------------
# The transcript of the edit
# ---------------------------------------------------------------------------

def transcript_of_the_edit(transcript: str, cuts: List[dict],
                           durations: Iterable[float],
                           room_offset_sec: float = 0.0,
                           narration: Optional[Dict[str, str]] = None,
                           header: str = "") -> str:
    """Re-stamp the room's transcript on the edit's clock.

    ``durations`` is the measured length of each entry of ``cuts`` in order
    (a gap's is its own value; a narration piece's is what the synthesis
    produced). A room line survives when its stamp falls inside a kept
    conversation span, or when the span opens on it (``_opens_on``); it is
    re-stamped at ``edit_clock + (room - span start)``. Narration entries
    render as ``Mira (narration):`` with the segment's text when ``narration``
    carries it (``{"intro": text, ...}``).
    """
    lines = parse_lines(transcript)
    durs = [float(d) for d in durations]
    if len(durs) != len(cuts):
        raise ValueError(f"{len(cuts)} cuts but {len(durs)} durations")
    out: List[str] = []
    if header:
        out.append(header.rstrip())
    clock = 0.0
    told: Set[int] = set()     # the lines an earlier piece of conversation carried
    for cut, dur in zip(cuts, durs):
        if cut.get("gap") is not None:
            clock += dur
            continue
        ref = str(cut.get("from", ""))
        if ref.startswith("narration:"):
            seg = ref.split(":", 1)[1]
            text = (narration or {}).get(seg, "")
            if text:
                out.append(f"{stamp(clock)} Mira (narration): {text}")
            clock += dur
            continue
        if _is_conversation(cut) and cut.get("start") is not None and cut.get("end") is not None:
            s = float(cut["start"]) + room_offset_sec
            e = float(cut["end"]) + room_offset_sec
            # Oct 28 2026, Glenn Broder: a cold-open clip starts inside a
            # transcript line, so its first sentence fell outside the span and
            # his review page showed the clip from "that that is their
            # responsibility". A clip that carries its own words shows them.
            if cut.get("text"):
                who = next((w for at, w, _t in reversed(lines)
                            if at <= e and not w.lower().startswith("mira")), "Guest")
                out.append(f"{stamp(clock)} {who}: {str(cut['text']).strip()}")
                clock += dur
                continue
            # Oct 23 2026, Stan Lewis. The assembler closes every pause over
            # a second (GAP_TRIM), so a 30-minute span can come out at 24.
            # Stamped at "room minus span start", his last line before the
            # cut read 30:37 and the first line after it 24:52: the
            # transcript he was asked to approve ran backwards. Spread the
            # span over the time it actually takes in the edit.
            scale = min(1.0, dur / (e - s)) if e > s else 1.0
            removed = cut.get("_gaps_removed")
            # Nov 27 2026: the assembler took Mira's acknowledgment of a pass
            # off the front of this piece, from inside a line that goes on to
            # her next question. The rest of that line is heard first.
            ack = cut.get("skip_ack") or {}
            if cut.get("_ack_skipped") and ack.get("line_at") is not None:
                line_at = float(ack["line_at"]) + room_offset_sec
                for at, who, text in lines:
                    if abs(at - line_at) < 0.5 and who.lower().startswith("mira"):
                        rest = text.strip()
                        if rest.startswith(str(ack.get("ack") or "")):
                            rest = rest[len(str(ack.get("ack") or "")):].strip()
                        if rest:
                            out.append(f"{stamp(clock)} {who}: {rest}")
                        break
            named = (float(cut["opens_on"]) + room_offset_sec
                     if cut.get("opens_on") is not None else None)
            for i, line in enumerate(lines):
                at, who, text = line
                heard = s <= at < e or (i not in told and _opens_on(lines, i, s, named))
                if heard and not _muted(cut, at - room_offset_sec, who):
                    # Oct 27 2026: when the assembler says which silences it
                    # took out, place each line exactly; otherwise spread.
                    into = max(0.0, at - s)
                    rel = (_map_rel(into, removed) if removed is not None
                           else into * scale)
                    out.append(f"{stamp(clock + rel)} {who}: {text}")
                    told.add(i)
            clock += dur
            continue
        clock += dur
    return "\n".join(out).strip() + ("\n" if out else "")


def _opens_on(lines: List[Tuple[float, str, str]], i: int, start: float,
              named: Optional[float] = None) -> bool:
    """Whether line ``i`` is still being said when a piece opens at ``start``.
    ``named`` is the stamp of the line the cutter says the piece opens on.

    Dec 26 2026: the room's stamps are whole seconds, cut down, and the cutter
    opens a piece at the line's stamp and 0.6 s. So the line a piece opens on
    was always stamped just before it, and the first thing said in the
    conversation, nearly always Mira's first question, was missing from the
    transcript a guest approves and the post prints, in fifteen of the
    sixteen episodes that had one. A word or two that ended inside that same
    second is another matter: a hand cut that opens after "Oh, okay." left it
    out on purpose."""
    at, _who, text = lines[i]
    if not at < start < at + 1.0:
        return False
    if named is not None and abs(at - named) < 0.5:
        return True
    after = next((t for t, _w, _x in lines[i + 1:] if t > at), None)
    return len(text.split()) >= 4 or after is None or after - at >= 2.0


def _muted(cut: dict, at: float, who: str) -> bool:
    """Whether the line ``who`` starts at ``at`` (the cut's clock) is under one
    of the cut's mutes: a speaker silenced for a stretch is not heard, so the
    transcript of the edit does not carry them either (Oct 29 2026, Michael
    Kamins: his "You cut out for a second" was muted under her question and
    still printed)."""
    mira = who.lower().startswith("mira")
    for m in cut.get("mute") or []:
        role = str(m.get("role") or "")
        if (role == "mira") != mira:
            continue
        try:
            a, b = float(m["from"]), float(m["to"])
        except (KeyError, TypeError, ValueError):
            continue
        # Whole-second stamps: a line that starts in the second the mute
        # opens is under it.
        if a - 1.0 < at < b:
            return True
    return False


# ---------------------------------------------------------------------------
# The edit's clock (Oct 27 2026)
# ---------------------------------------------------------------------------
#
# Glenn Broder's chapters were written on the room's clock and would have been
# published as they were: his episode opens with fifty seconds of cold open and
# introduction in place of the room's first forty-five, and the assembler takes
# the long silences out of the conversation, so by the end every chapter mark
# pointed nearly three minutes late. The assembler now records which silences
# it removed from each piece (close_gaps), and the clock below maps any moment
# of the room to the moment of the published file that carries it.

def _map_rel(rel: float, removed) -> float:
    """Seconds into a piece's source -> seconds into the piece as built, given
    the ``[[from, to], ...]`` stretches the assembler took out of it."""
    shift = 0.0
    for a, b in sorted(removed or []):
        if rel < a:
            break
        if rel < b:              # inside a removed silence: where it was closed
            return a - shift
        shift += b - a
    return rel - shift


def edit_clock(cuts: List[dict], durations: Iterable[float],
               room_offset_sec: float = 0.0) -> List[List[float]]:
    """``[[room_from, room_to, edit_from], ...]`` (a fourth number is a scale
    when the piece's silences were closed without a record of where): every
    stretch of the room that is in the edit, and where it starts in the edit."""
    durs = [float(d) for d in durations]
    out: List[List[float]] = []
    clock = 0.0
    for cut, dur in zip(cuts, durs):
        if (cut.get("gap") is None and _is_conversation(cut)
                and cut.get("start") is not None and cut.get("end") is not None):
            s = float(cut["start"]) + room_offset_sec
            e = float(cut["end"]) + room_offset_sec
            removed = cut.get("_gaps_removed")
            if removed is not None:
                u, shift = 0.0, 0.0
                for a, b in sorted(removed):
                    if a > u:
                        out.append([round(s + u, 2), round(s + a, 2), round(clock + u - shift, 2)])
                    shift += b - a
                    u = b
                if e - s > u:
                    out.append([round(s + u, 2), round(e, 2), round(clock + u - shift, 2)])
            elif e > s:
                scale = min(1.0, dur / (e - s))
                seg = [round(s, 2), round(e, 2), round(clock, 2)]
                if scale < 0.999:
                    seg.append(round(scale, 4))
                out.append(seg)
        clock += dur
    return out


def room_to_edit(clock: List[List[float]], t: float) -> Optional[float]:
    """Where moment ``t`` of the room is in the edit. A moment the edit
    dropped (a closed silence, a cut) maps to whatever comes next; a moment
    the edit holds twice (a cold-open clip that is also in the conversation)
    maps to the longer stretch, the conversation."""
    best = None
    for seg in clock or []:
        a, b, ea = float(seg[0]), float(seg[1]), float(seg[2])
        sc = float(seg[3]) if len(seg) > 3 else 1.0
        if a <= t < b and (best is None or b - a > best[0]):
            best = (b - a, ea + (t - a) * sc)
    if best is not None:
        return best[1]
    after = [seg for seg in clock or [] if float(seg[0]) >= t]
    if not after:
        return None
    nxt = min(after, key=lambda seg: (float(seg[0]), -(float(seg[1]) - float(seg[0]))))
    return float(nxt[2])


def chapters_on_edit_clock(chapters, clock: List[List[float]]) -> list:
    """Chapter marks written on the room's clock, moved to the edit's. The
    first chapter starts the episode (it carries the cold open and the
    introduction); a chapter whose start the edit dropped moves to what
    follows; a chapter that would not start after the one before goes."""
    if not isinstance(chapters, list) or not chapters or not clock:
        return chapters if isinstance(chapters, list) else []
    end = max(float(seg[2]) + (float(seg[1]) - float(seg[0])) * (float(seg[3]) if len(seg) > 3 else 1.0)
              for seg in clock)
    out: List[dict] = []
    for i, ch in enumerate(chapters):
        if not isinstance(ch, dict):
            continue
        try:
            t = float(ch.get("start", 0))
        except (TypeError, ValueError):
            continue
        at = 0.0 if not out else room_to_edit(clock, t)
        if at is None or (out and at <= out[-1]["start"] + 5):
            continue
        out.append({**ch, "start": round(at)})
    for a, b in zip(out, out[1:]):
        a["end"] = b["start"]
    if out:
        out[-1]["end"] = round(end)
    return out



_STAMP = re.compile(r"^\[?\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?:\.\d+)?\s*\]?$")


def stamp_seconds(value) -> Optional[float]:
    """Seconds from "16:04", "[16:04]", "1:02:33" or a number; None if neither."""
    if isinstance(value, (int, float)):
        return float(value)
    m = _STAMP.match(str(value or "").strip())
    if not m:
        try:
            return float(str(value).strip())
        except (TypeError, ValueError):
            return None
    h, mm, ss = m.groups()
    return float(int(h or 0) * 3600 + int(mm) * 60 + int(ss))


CLIP_QUOTE_SHARE = 0.8          # the pass tidies a word or two of what it copies
CLIP_SECONDS = (20, 90)         # what the pass is asked for, and the longest a Short is cut to (render_video)


def normalise_chapters(chapters, transcript: str = "") -> list:
    """Chapter marks as numbers of seconds on the room's clock, in order, the
    first at 0, each ending where the next starts. The chapter pass is asked
    for the opening line's [MM:SS] stamp as written (Oct 27 2026): asked for
    seconds, the auto edit read Glenn Broder's 16:00.9 as 1600.9 seconds. A
    number past the end of the transcript is read as minutes and seconds."""
    if not isinstance(chapters, list):
        return chapters
    last = max((at for at, _w, _t in parse_lines(transcript)), default=None)
    out = []
    for ch in chapters:
        if not isinstance(ch, dict):
            continue
        at = stamp_seconds(ch.get("start"))
        if at is None:
            continue
        if last is not None and at > last + 60 and at >= 100 and int(at) % 100 < 60:
            at = float(int(at) // 100 * 60 + int(at) % 100) + (at - int(at))
        out.append({**ch, "start": round(at)})
    out.sort(key=lambda c: c["start"])
    dedup = []
    for ch in out:
        if dedup and ch["start"] <= dedup[-1]["start"]:
            continue
        dedup.append(ch)
    if dedup:
        dedup[0]["start"] = 0
    for a, b in zip(dedup, dedup[1:]):
        a["end"] = b["start"]
    if dedup:
        dedup[-1]["end"] = round(last) if last is not None else dedup[-1].get("end", dedup[-1]["start"])
    return dedup


def _figures(text: str) -> Set[str]:
    """The numbers in *text*, "sixty" and "60" alike."""
    from engine.digest_lint import figures_in
    from engine.translate import english_words_to_int
    words = re.findall(r"[a-z]+", text.lower())
    spoken = (english_words_to_int(" ".join(words[i:i + n])) for n in range(1, 5) for i in range(len(words) - n + 1))
    return {*figures_in(text), *(str(x) for x in spoken if x is not None)}


def _fit_clip(quote: str, title: str, lines: List[Tuple[float, str, str]], a: float, b: float) -> Tuple[float, str, bool]:
    """``(end, fault, usable)`` of a clip from *a* to *b*: where it should end,
    what is wrong with it, and whether it can go out all the same."""
    from engine.claims import fuzzy_contains
    from engine.digest_lint import hook_figures
    inside = [line for line in lines if a <= line[0] < b]
    while len(inside) > 1 and inside[-1][1].lower() == "mira":
        b = inside.pop()[0]                 # it ends on the guest, never on her next question

    def guest_says_it(until: float) -> bool:
        said = " ".join(text for at, who, text in inside if at < until and who.lower() != "mira")
        return fuzzy_contains(quote, said, CLIP_QUOTE_SHARE)
    if not guest_says_it(b):
        return b, "the guest does not say its quote between its start and its end", False
    if not set(hook_figures(title)) <= _figures(" ".join(text for _at, _who, text in inside)):
        return b, "its title has a number in it that nobody says between its start and its end", False
    shortest, longest = CLIP_SECONDS
    if b - a > longest:                     # a Short is cut off there, wherever that falls
        b = max((at for (_a, _w, text), (at, _n, _t) in zip(inside, inside[1:])
                 if a + shortest <= at <= a + longest and text.rstrip()[-1:] in ".!?" and guest_says_it(at)), default=b)
    if not shortest <= b - a <= longest:
        return b, f"it runs {b - a:.0f} seconds, and a clip is {shortest} to {longest}", True
    return b, "", True


LINE_QUOTE_WORDS = 5            # fewer than this is in every transcript


def line_fault(line: str, quote: str, transcript: str) -> str:
    """What is wrong with one sentence about the guest, written from their words
    *quote*; "" when nothing is. It stands as a page's headline, and of the first
    ten tried (Dec 27 2026) one had somebody waking at six who had been up until
    six, and one gave a number only Mira had said."""
    from engine.claims import fuzzy_contains
    said = " ".join(text for _at, who, text in parse_lines(transcript) if who.lower() != "mira")
    if len(quote.split()) < LINE_QUOTE_WORDS or not fuzzy_contains(quote, said, CLIP_QUOTE_SHARE):
        return "its quote is not a sentence the guest says in the transcript"
    figures = _figures(line)
    if figures and not figures <= _figures(said):
        return "it has a number in it that the guest never says"
    return ""


def normalise_clips(clips, transcript: str = "") -> Tuple[Any, List[str]]:
    """``(clips, faults)``: suggested clips with their stamps as seconds on the
    room's clock. A clip's title goes out on a Short, a post and the link a guest
    shares, and at least five of the first 186 stood over a passage about
    something else (Dec 27 2026). So a clip goes when its guest does not say the
    ``quote`` in it, or when its title gives a number nobody says there. One that
    quotes nothing is left alone."""
    if not isinstance(clips, list):
        return clips, []
    lines = parse_lines(transcript)
    # No line follows the last one, so a clip that ends on it gives its stamp.
    last, over = (lines[-1][0], lines[-1][0] + 0.4 * len(lines[-1][2].split()) + 1) if lines else (0.0, 0.0)
    kept, faults = [], []
    for clip in clips:
        a, b = (stamp_seconds(clip.get(k)) for k in ("start", "end")) if isinstance(clip, dict) else (None, None)
        if a is None or b is None:
            kept.append(clip)               # the validator's to refuse
            continue
        quote = str(clip.get("quote") or "").strip()
        if quote and lines:
            begins = max((at for at, _who, _text in lines if at <= a + 1), default=a)
            b, fault, usable = _fit_clip(quote, str(clip.get("title") or ""), lines, begins, max(b, over) if b >= last else b)
            if fault:
                faults.append(f"the clip at {stamp(a)}: {fault}")
            if not usable:
                continue
        kept.append({**clip, "start": round(a), "end": round(b)})
    return kept, faults
