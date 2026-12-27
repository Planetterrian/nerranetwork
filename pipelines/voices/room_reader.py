"""One reader for every interview, question by question (Dec 26 2026).

The grade written after an interview is one opinion of a whole hour, and its
basis moved twice: three rooms scored 7 in September with the same habits a
December room scored 4 for. So a grade could not say whether a change had
worked. This reader marks EVERY question the same way (what it took up, what
came back, the worst thing wrong with it; prompts/room_reader.txt), and the
numbers are counted in code from those marks. It reads three things with one
set of eyes:

* every past interview, so the rooms line up on one scale beside the change
  that was live (``past``);
* every new interview, from the post-production pass (``read_new_room``);
* the rooms of a table read (``table``), because a line can win on its own
  and still make a bad hour. Dec 26: the fourth question writer's lines beat
  what aired in 50 of 60 single moments, and in a whole practice hour it asked
  one guest forty questions about details nobody could remember.

What the reader said about a real interview is kept in
``episode_metrics.notes.reader`` and, whole, in ``producer_runs`` (job
``room_reader``). The log carries numbers only.

Usage (Actions "Nerra Voices — rehearsal", tier room_reader; needs a Grok key):
    python pipelines/voices/room_reader.py past --save
    python pipelines/voices/room_reader.py table --label <table read run id>
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import re
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
for _p in (str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import craft  # noqa: E402

logger = logging.getLogger("room_reader")

#: A change to the prompt, the marks or the score is a new version: two rooms
#: compare only when the same version read them.
VERSION = 1
MODEL = "grok-4.7"
EFFORT = "low"
JOB = "room_reader"
HOST = "Mira"
TOOK = ("best", "part", "none", "turn", "jump")
GOT = ("full", "thin", "blank", "lost")
FAULTS = ("sums_up", "praises", "abstract", "small", "closed", "stacked", "again", "wrong", "claim", "cold", "long")
LEARNED = ("who", "story", "why", "challenge", "use")
#: What each mark is worth. The score is their mean over the hour, out of 100.
TOOK_WORTH = {"best": 1.0, "turn": 1.0, "part": 0.5, "none": 0.2, "jump": 0.0}
GOT_WORTH = {"full": 1.0, "thin": 0.4, "blank": 0.0, "lost": 0.0}
MIN_MARKED = 0.9            # a reply that skipped more than a tenth is no reading
WEAK_MIN_SEC = 5            # a stretch the edit has already closed to less than this is not offered


def numbered(transcript: str, host: str = HOST) -> Tuple[str, List[Dict[str, Any]]]:
    """The interview as the reader gets it, and her numbered question turns."""
    ts = craft.turns(transcript)
    asked = {e["i"]: e for e in craft.exchanges(transcript, host)}
    order = {i: n for n, i in enumerate(sorted(asked), 1)}
    lines = []
    for i, t in enumerate(ts):
        who = host if craft.is_host(t, host) else t["who"]
        tag = f"Q{order[i]} " if i in order else ""
        lines.append(f"{tag}{who}: {t['text']}")
    return "\n".join(lines), [asked[i] for i in sorted(asked)]


def readings(text: str, count: int) -> Optional[Dict[str, Any]]:
    """The reader's reply, checked: ``None`` when it is not a reading."""
    hit = re.search(r"\{[\s\S]*\}", text or "")
    if not hit or not count:
        return None
    try:
        raw = json.loads(hit.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(raw, dict):
        return None
    marks: Dict[int, Tuple[str, str, str]] = {}
    for row in raw.get("q") or []:
        if not isinstance(row, list) or len(row) < 3 or not str(row[0]).strip("Qq ").isdigit():
            continue
        n = int(str(row[0]).strip("Qq "))
        took, got = str(row[1]).strip().lower(), str(row[2]).strip().lower()
        fault = str(row[3] if len(row) > 3 else "").strip().lower()
        if 1 <= n <= count and took in TOOK and got in GOT:
            marks[n] = (took, got, fault if fault in FAULTS else "")
    if len(marks) < MIN_MARKED * count:
        return None

    def number(value: Any, lo: float, hi: float) -> Optional[float]:
        try:
            return min(hi, max(lo, float(value)))
        except (TypeError, ValueError):
            return None

    def inside(value: Any) -> Optional[int]:
        v = number(str(value).strip("Qq "), 0, count)
        return int(v) if v else None

    stretches = []
    for row in raw.get("stayed") or []:
        if isinstance(row, list) and len(row) == 2 and inside(row[0]) and inside(row[1]) and inside(row[1]) > inside(row[0]):
            stretches.append([inside(row[0]), inside(row[1])])
    missed = [[inside(m[0]), " ".join(str(m[1]).split())[:90]] for m in raw.get("missed") or []
              if isinstance(m, list) and len(m) == 2 and inside(m[0])]
    learned = raw.get("learned") if isinstance(raw.get("learned"), dict) else {}
    return {
        "marks": {str(n): list(marks[n]) for n in sorted(marks)}, "stayed": stretches, "missed": missed[:5],
        "best": [inside(b) for b in raw.get("best") or [] if inside(b)][:3], "off": inside(raw.get("off")) or 0,
        "learned": {k: int(number(learned.get(k), 0, 2) or 0) for k in LEARNED},
        "overall": number(raw.get("overall"), 1, 10),
        "habit": " ".join(str(raw.get("habit") or "").split())[:160],
        "keep": " ".join(str(raw.get("keep") or "").split())[:160],
    }


def numbers(reading: Dict[str, Any]) -> Dict[str, Any]:
    """The marks, counted. Shares of her questions, so any two hours compare."""
    marks = list(reading["marks"].values())
    n = len(marks)
    if not n:
        return {}

    def share(test) -> float:
        return round(sum(1 for m in marks if test(m)) / n, 3)

    worth = [0.4 * TOOK_WORTH[t] + 0.4 * GOT_WORTH[g] + 0.2 * (not f) for t, g, f in marks]
    out: Dict[str, Any] = {
        "questions": n, "score": round(100 * statistics.mean(worth), 1), "overall": reading.get("overall"),
        "learned": sum(reading["learned"].values()),
        "off_at": round(reading["off"] / n, 2) if reading["off"] else None,
        "stayed_too_long": round(sum(b - a + 1 for a, b in reading["stayed"]) / n, 3),
        "missed": len(reading["missed"]), "no_fault": share(lambda m: not m[2]),
    }
    out.update({f"took_{k}": share(lambda m, k=k: m[0] == k) for k in TOOK})
    out.update({f"got_{k}": share(lambda m, k=k: m[1] == k) for k in GOT})
    out.update({f"fault_{k}": share(lambda m, k=k: m[2] == k) for k in FAULTS})
    return out


def weak_stretches(transcript: str, reading: Dict[str, Any]) -> List[List[int]]:
    """Where the hour gave a listener least, as ``[from, to]`` in the room's
    seconds: they were lost, had nothing to say, or gave a thin answer to a
    question that was at fault. Neighbours are one stretch. In the rooms since
    Oct 21 that is about seven exchanges an hour, and every one was published."""
    out: List[List[int]] = []
    for n, e in enumerate(craft.exchanges(transcript, HOST), 1):
        _took, got, fault = reading["marks"].get(str(n)) or ("", "full", "")
        if got not in ("blank", "lost") and not (got == "thin" and fault):
            continue
        if out and out[-1][1] == e["at"]:
            out[-1][1] = e["until"]
        elif e["until"] > e["at"]:
            out.append([e["at"], e["until"]])
    return out


def for_email(interview_id: str, clock: Any = None) -> str:
    """Those stretches in the review email, on the clock of the episode it links
    to. What is left out of an episode is the operator's decision, so this only
    says where to listen. "" when there is nothing, or no edit to time it on."""
    from common import sb_select
    from edit_transcript import room_to_edit, stamp
    rows = sb_select("episode_metrics", f"interview_id=eq.{interview_id}&select=notes") if interview_id and clock else []
    weak = (((rows[0].get("notes") or {}) if rows else {}).get("reader") or {}).get("weak") or []
    spots = [(room_to_edit(clock, float(a)), room_to_edit(clock, float(b))) for a, b in weak]
    spots = [(a, b) for a, b in spots if a is not None and b is not None and b - a >= WEAK_MIN_SEC]
    if not spots:
        return ""
    whole = sum(b - a for a, b in spots)
    listed = ", ".join(f"{stamp(a).strip('[]')} to {stamp(b).strip('[]')}" for a, b in spots)
    about = "under a minute" if whole < 60 else ("about a minute" if whole < 90 else f"about {round(whole / 60)} minutes")
    return ("<p><b>If you want it tighter.</b> In these places the guest had nothing to say, misunderstood or corrected the "
            f"question, or gave a thin answer to a poor one: {listed}. Leaving out all of it takes {about} off the episode.</p>")


def read_room(transcript: str, ask, show=None) -> Optional[Dict[str, Any]]:
    """One room read. ``ask(messages) -> text``; ``None`` when it could not be."""
    from common import load_prompt
    text, asked = numbered(transcript)
    if len(asked) < 5:
        return None
    system = load_prompt("room_reader.txt", show=show, host_name=HOST)
    for _attempt in range(2):
        reading = readings(ask([{"role": "system", "content": system},
                                {"role": "user", "content": f"The interview has {len(asked)} numbered questions.\n\n{text}"}]),
                           len(asked))
        if reading:
            return {"version": VERSION, "model": MODEL, **reading, "numbers": numbers(reading)}
    return None


def asker(meter, effort: str = EFFORT):
    """The model call, on the key in the environment."""
    from line_bench import chat
    key = os.environ.get("GROK_API_KEY") or os.environ.get("XAI_API_KEY") or ""
    if not key:
        raise RuntimeError("GROK_API_KEY is not set")

    def ask(messages: List[dict]) -> str:
        return chat(key, MODEL, messages, meter=meter, temperature=0.0, effort=effort, max_tokens=9000, timeout=280)[0]
    return ask


def keep(interview_id: str, reading: Dict[str, Any], brief: str = "") -> bool:
    """The numbers beside the interview's other measurements, every other note
    left as it is. ``brief``: which version of the writer's brief the room ran
    on (``craft.brief_id``; empty when she wrote her own lines). Never raises."""
    from common import sb_select, sb_update
    try:
        rows = sb_select("episode_metrics", f"interview_id=eq.{interview_id}&select=interview_id,notes")
        if not rows:
            return False
        notes = dict(rows[0].get("notes") or {})
        notes["reader"] = {"version": reading["version"], "model": reading["model"], **reading["numbers"],
                           "habit": reading["habit"], "keep": reading["keep"], **({"brief": brief} if brief else {}),
                           **({"weak": reading["weak"]} if reading.get("weak") else {})}
        sb_update("episode_metrics", f"interview_id=eq.{interview_id}", {"notes": notes})
        return True
    except Exception:  # noqa: BLE001 — a reading never blocks an episode
        logger.exception("the reading of %s was not kept (non-fatal)", interview_id)
        return False


def read_new_room(interview_id: str, transcript: str, show=None, brief: str = "") -> Optional[Dict[str, Any]]:
    """After an interview (post_interview.py). Never raises."""
    try:
        from line_bench import Meter
        meter = Meter()
        reading = read_room(transcript, asker(meter), show)
        if reading:
            reading["weak"] = weak_stretches(transcript, reading)
            keep(interview_id, reading, brief)
            logger.info("read question by question: %s", json.dumps(reading["numbers"]))
            _save([{"name": "new", "interview": interview_id, "brief": brief, "reading": reading}], "new", meter.cost())
        return reading
    except Exception:  # noqa: BLE001
        logger.exception("the room was not read question by question (non-fatal)")
        return None


# ---------------------------------------------------------------------------
# Many rooms at once
# ---------------------------------------------------------------------------

SHOWN = ("score", "overall", "learned", "took_best", "took_none", "took_jump", "got_full", "got_blank", "got_lost",
         "fault_sums_up", "fault_abstract", "fault_small", "fault_claim", "fault_cold", "stayed_too_long", "no_fault")


def table(rows: Sequence[Tuple[str, Dict[str, Any]]]) -> str:
    lines = ["| room | q | " + " | ".join(SHOWN) + " |", "|---|---|" + "---|" * len(SHOWN)]
    for name, n in rows:
        lines.append(f"| {name} | {n.get('questions')} | " + " | ".join(str(n.get(k)) for k in SHOWN) + " |")
    return "\n".join(lines)


def pooled(readings_: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Every question of several rooms counted together, as one arm."""
    marks: Dict[str, Any] = {}
    stayed: List[List[int]] = []
    for r in readings_:
        base = len(marks)
        for k, m in enumerate(r["marks"].values(), 1):
            marks[str(base + k)] = m
        stayed += [[base + a, base + b] for a, b in r["stayed"]]
    out = numbers({"marks": marks, "stayed": stayed, "missed": [m for r in readings_ for m in r["missed"]], "off": 0,
                   "learned": {k: 0 for k in LEARNED}, "overall": None})
    overall = [r["overall"] for r in readings_ if r.get("overall")]
    out["overall"] = round(statistics.mean(overall), 2) if overall else None
    out["learned"] = round(statistics.mean(sum(r["learned"].values()) for r in readings_), 2)
    return out


def _save(rows: List[Dict[str, Any]], label: str, cost: float) -> None:
    from common import sb_insert
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    size = 20
    for start in range(0, max(1, len(rows)), size):
        sb_insert("producer_runs", {"job": JOB, "finished_at": now, "cost_usd": cost if start == 0 else 0,
                                    "notes": json.dumps({"label": label, "part": start // size, "version": VERSION,
                                                         "rooms": rows[start:start + size]}, ensure_ascii=False)})


def _read_all(rooms: List[Dict[str, Any]], parallel: int, meter) -> List[Dict[str, Any]]:
    ask = asker(meter)

    def one(room: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        try:
            return read_room(room["transcript"], ask)
        except Exception as exc:  # noqa: BLE001 — one room never stops the rest
            logger.warning("%s was not read: %s", room["name"], type(exc).__name__)
            return None

    with ThreadPoolExecutor(max_workers=parallel) as pool:
        got = list(pool.map(one, rooms))
    return [{**room, "reading": r} for room, r in zip(rooms, got) if r]


def _cmd_past(args: argparse.Namespace) -> int:
    from line_bench import Meter, load_rooms
    meter = Meter()
    rooms = [{"name": f"{str(r['run'].get('created_at'))[:10]} {str(r['run']['id'])[:8]}", "run": str(r["run"]["id"]),
              "interview": str(r["run"].get("interview_id") or ""), "transcript": r["transcript"]}
             for r in load_rooms() if str(r["run"].get("created_at") or "") >= args.since]
    done = _read_all(rooms * args.repeat, args.parallel, meter)
    print(f"# Rooms read question by question (version {VERSION})\n\n{len(done)} readings of {len(rooms)} rooms, ${meter.cost()}\n")
    print(table([(d["name"], d["reading"]["numbers"]) for d in done]))
    if args.save:
        kept = sum(keep(d["interview"], d["reading"]) for d in done if d["interview"])
        _save([{k: d[k] for k in ("name", "run", "interview", "reading")} for d in done], args.label or "past", meter.cost())
        print(f"\nkept beside {kept} interviews")
    return 0


def _cmd_table(args: argparse.Namespace) -> int:
    from common import sb_select
    from line_bench import Meter
    meter = Meter()
    rooms = []
    for label in args.label.split(","):
        rows = sb_select("producer_runs", f"job=in.(table_read,rehearsal_room)&notes=like.*{label.strip()}*&select=notes&order=started_at.asc&limit=60")
        for r in rows or []:
            n = json.loads(r["notes"])
            if str(n.get("label")) == label.strip() and n.get("transcript"):
                arm = f"{n.get('arm')}{'+' + n['line_writer'] if n.get('line_writer') not in (None, '', 'off') else ''}@{label.strip()}"
                rooms.append({"name": f"{arm} {n.get('fixture')} #{n.get('room')}", "arm": arm,
                              "brief": n.get("brief") or "", "transcript": n["transcript"]})
    done = _read_all(rooms, args.parallel, meter)
    print(f"# Table read rooms, question by question (version {VERSION})\n\n{len(done)} of {len(rooms)} rooms, ${meter.cost()}\n")
    print(table([(d["name"], d["reading"]["numbers"]) for d in done]))
    arms = sorted({d["arm"] for d in done})
    print("\n" + table([(f"ALL {a}", pooled([d["reading"] for d in done if d["arm"] == a])) for a in arms]))
    for d in done:
        print(f"\n{d['name']}: costs most: {d['reading']['habit']}; keep: {d['reading']['keep']}")
    if args.save:
        _save([{k: d[k] for k in ("name", "arm", "brief", "reading")} for d in done], f"table:{args.label}", meter.cost())
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("past", help="read every past interview")
    a.add_argument("--since", default="")
    a.add_argument("--repeat", type=int, default=1, help="readings per room (2 shows how steady the reader is)")
    a.set_defaults(func=_cmd_past)
    t = sub.add_parser("table", help="read the rooms of finished table reads and voice rehearsals")
    t.set_defaults(func=_cmd_table)
    for s in (a, t):
        s.add_argument("--label", default="", help="table: the table read's run id, comma-separated for several")
        s.add_argument("--parallel", type=int, default=8)
        s.add_argument("--save", action="store_true")
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
