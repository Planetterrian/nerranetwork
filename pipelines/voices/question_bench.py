"""The question bench: two ways of preparing an hour, on past guests (Dec 26 2026).

The prepared questions are the running order of an interview, and a rehearsal
cannot test how they are written: it plays a stored brief. So this writes the
set twice for guests who have already been on, from the research their brief
was really made from, once with each version of the prompt, and has the two
read side by side, blind, by a producer who knows what we know and by a
listener who knows only who the guest is.

    v2  prompts/question_generation.txt with question_balance.txt (live)
    v3  prompts/question_set.txt (QUESTION_SET_V3_LIVE, off until it wins here)

What it counts in code: words, questions a yes or a number would finish,
superlatives, why, how do you know, and where in the hour the first thing on
the guest's own list is reached. What it cannot see: how the hour runs.

Privacy: the log carries numbers only. The sets and the readers' reasons are
kept in the Voices database (``producer_runs``, job ``question_bench``).

Usage (Actions "Nerra Voices — rehearsal", tier question_bench)::

    python pipelines/voices/question_bench.py run --guests 30 --label a1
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
from line_bench import JUDGE_MODEL, Meter, chat, half_and_half, load_rooms, wilson  # noqa: E402

logger = logging.getLogger("question_bench")

JOB = "question_bench"
ASPECTS = ("opens", "clear", "known", "tests", "covers", "better")
COUNTS = ("invented", "generic", "unclear", "weak")
RESEARCH_MAX = 6000

PRODUCER = """You have produced interview podcasts for thirty years. You are given what is known about a guest and two plans for the same conversation, X and Y: the questions in the order they would be asked. Each question opens a part of the hour, and the host follows it up for several minutes before going on to the next.

The audience is one curious adult, out walking, who has never heard of this guest, knows none of the jargon, hears every line once and can switch off at any second.

Say which plan does better at each of these, X, Y or same.
opens: the first two minutes. The guest can answer the first question easily and with something that happened, and a stranger can follow.
clear: a stranger hearing each question once knows what is being asked.
known: the answers will be true, specific and the guest's own, not general opinion.
tests: the listener finds out how far to believe the claim that matters most.
covers: what the guest asked to talk about is reached, and early enough.
better: the plan that makes the better hour for that listener.

Then count, for each plan, the questions that are
invented: built on something that is not in the notes;
generic: could be put to another guest on another show;
unclear: a stranger could not follow, because of a name, a term or a tangle;
weak: finished by a yes, a number or a name, asking for the most or the best of something, or flattering.

Reply with one JSON object and nothing else:
{"opens": "X", "clear": "X", "known": "X", "tests": "X", "covers": "X", "better": "X", "x": {"invented": 0, "generic": 0, "unclear": 0, "weak": 0}, "y": {"invented": 0, "generic": 0, "unclear": 0, "weak": 0}, "why": "under thirty words"}"""

LISTENER = """You are out walking and about to choose a podcast interview with someone you have never heard of. You are told who they are in one line, and given the questions of two versions of the same interview, X and Y, in the order they are asked. Which version would you rather hear, and which would you still be listening to at the end?

Reply with one JSON object and nothing else:
{"better": "X", "why": "under twenty words"}
better is X, Y or same."""

_CLOSED_RE = re.compile(r"^(?:and |so |but )?(?:do|does|did|is|are|was|were|have|has|had|can|could|will|would|should)\b", re.I)
_MOST_RE = re.compile(r"\b(?:the (?:\w+ )?(?:most|best|biggest|hardest|worst|greatest|toughest|single|one thing)|surprised you most)\b", re.I)
_WHY_RE = re.compile(r"\bwhy\b|\bwhat made you\b", re.I)
_KNOW_RE = re.compile(r"\bhow (?:do|did|would|can) (?:you|anyone|someone) (?:know|tell)\b|\bwhat (?:did you see|convinced|would change your mind|evidence|proof)\b"
                      r"|\bwho (?:has )?(?:checked|tested|disagrees)\b|\bskeptic|\bsceptic|\bdoubt", re.I)


def profile(questions: Sequence[dict], topics: Sequence[str]) -> Dict[str, Any]:
    """One set, counted in code."""
    asks = []
    for q in questions:
        text = " ".join(str(q.get("question") or "").split())
        parts = [p for p in re.split(r"(?<=[.!?])\s+", text) if p.endswith("?")]
        asks.append(parts[-1] if parts else text)
    n = len(asks) or 1
    out = {
        "questions": len(asks),
        "words_median": statistics.median(len(a.split()) for a in asks) if asks else None,
        "closed": round(sum(1 for a in asks if _CLOSED_RE.search(a)) / n, 3),
        "most": round(sum(1 for a in asks if _MOST_RE.search(a)) / n, 3),
        "why": round(sum(1 for a in asks if _WHY_RE.search(a)) / n, 3),
        "how_known": round(sum(1 for a in asks if _KNOW_RE.search(a)) / n, 3),
    }
    want = craft.stems(topics[0]) if topics else set()
    out["first_topic_at"] = next((i for i, q in enumerate(questions, 1)
                                  if want and want & craft.stems(str(q.get("question") or ""))), None)
    reached = [t for t in topics if craft.stems(t) and any(craft.stems(t) & craft.stems(str(q.get("question") or "")) for q in questions)]
    out["topics_reached"] = round(len(reached) / len(topics), 3) if topics else None
    return out


def arm(name: str) -> Tuple[int, str]:
    """``3`` or ``3@grok-4.7``: a version of the set, and the model that writes it."""
    version, _, model = str(name).partition("@")
    return int(version), model.strip()


def write_sets(rooms: Sequence[Dict[str, Any]], versions: Sequence[str], workers: int) -> List[Dict[str, Any]]:
    """Each guest's set, once per version, from the research of their brief."""
    import generate_briefs as gb
    # They have been on since: their own episode is no part of preparing it.
    gb.prior_record = lambda app: ""

    def one(job):
        room, version = job
        interview = dict(room["interview"])
        app = dict(interview.get("guest_applications") or {})
        number, model = arm(version)
        try:
            return gb.write_questions(interview, app, room["brief"]["bio_research"], version=number, model=model)
        except Exception as exc:  # noqa: BLE001 — one failed set drops one guest
            logger.warning("version %s failed: %s", version, type(exc).__name__)
            return []

    jobs = [(room, v) for room in rooms for v in versions]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        got = list(pool.map(one, jobs))
    guests = []
    for i, room in enumerate(rooms):
        sets = {v: got[i * len(versions) + k] for k, v in enumerate(versions)}
        if all(sets.values()):
            guests.append({"room": room, "sets": sets})
    return guests


def _listed(questions: Sequence[dict]) -> str:
    return "\n".join(f"{n}. {q.get('question')}" for n, q in enumerate(questions, 1))


def read_sets(guests: List[Dict[str, Any]], a: str, b: str, key: str, meter: Meter, model: str,
              effort: str, seed: int, workers: int) -> None:
    """Both readers, each blind to which version is which."""
    from fire_interviews import plain_brief

    def one(job):
        g, who, flip = job
        app = g["room"]["interview"].get("guest_applications") or {}
        x, y = (g["sets"][b], g["sets"][a]) if flip else (g["sets"][a], g["sets"][b])
        line = ", ".join(str(app.get(k) or "").strip() for k in ("name", "title", "organization") if app.get(k))
        if who == "producer":
            known = ("THE GUEST\n" + line + "\nThey asked to talk about: " + "; ".join(app.get("topics") or []) +
                     "\n\nWHAT IS KNOWN\n" + plain_brief(g["room"]["brief"]["bio_research"], RESEARCH_MAX))
        else:
            known = "THE GUEST\n" + line
        body = f"{known}\n\nPLAN X\n{_listed(x)}\n\nPLAN Y\n{_listed(y)}"
        try:
            text, _ = chat(key, model, [{"role": "system", "content": PRODUCER if who == "producer" else LISTENER},
                                        {"role": "user", "content": body}],
                           meter=meter, temperature=0.0, effort=effort, max_tokens=4000, conv=f"question-{who}",
                           timeout=280)      # 90 s lost 15 of the first 22 readings of whole sets
            hit = re.search(r"\{[\s\S]*\}", text)
            v = json.loads(hit.group(0)) if hit else None
        except Exception as exc:  # noqa: BLE001
            logger.warning("reader call failed: %s", type(exc).__name__)
            return None
        if not isinstance(v, dict):
            return None
        is_b = {"X": flip, "Y": not flip}

        def won(value: Any) -> str:
            side = str(value or "").strip().upper()
            return "same" if side not in is_b else ("b" if is_b[side] else "a")
        out: Dict[str, Any] = {k: won(v.get(k)) for k in (ASPECTS if who == "producer" else ("better",))}
        if who == "producer":
            for side, name in (("x", "b" if flip else "a"), ("y", "a" if flip else "b")):
                got = v.get(side) if isinstance(v.get(side), dict) else {}
                out[f"counts_{name}"] = {c: int(got.get(c) or 0) for c in COUNTS}
        out["why"] = str(v.get("why") or "")[:300]
        return out

    for who in ("producer", "listener"):
        flips = half_and_half(len(guests), f"{seed}-{who}")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for g, v in zip(guests, pool.map(one, [(g, who, f) for g, f in zip(guests, flips)])):
                g[who] = v


def report(guests: Sequence[Dict[str, Any]], a: str, b: str, meta: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {"meta": meta, "won": {}, "counts": {}, "code": {}}
    for who, keys in (("producer", ASPECTS), ("listener", ("better",))):
        for k in keys:
            got = [g[who][k] for g in guests if g.get(who)]
            wins, losses = got.count("b"), got.count("a")
            out["won"][f"{who}_{k}"] = {"b": wins, "a": losses, "same": got.count("same"),
                                        "interval": wilson(wins, wins + losses) if wins + losses else None}
    for side in ("a", "b"):
        rows = [g["producer"][f"counts_{side}"] for g in guests if g.get("producer")]
        out["counts"][side] = {c: round(statistics.mean(r[c] for r in rows), 2) if rows else None for c in COUNTS}
        profs = [profile(g["sets"][a if side == "a" else b], (g["room"]["interview"].get("guest_applications") or {}).get("topics") or [])
                 for g in guests]
        keys = ("questions", "words_median", "closed", "most", "why", "how_known", "first_topic_at", "topics_reached")
        out["code"][side] = {}
        for k in keys:
            vals = [p[k] for p in profs if p[k] is not None]
            out["code"][side][k] = round(statistics.mean(vals), 2) if vals else None
    return out


def markdown(rep: Dict[str, Any]) -> str:
    m = rep["meta"]
    lines = [f"# Question bench: {m['guests']} guests, version {m['b']} against version {m['a']}", "",
             f"Readers {m['judge_model']} {m['judge_effort']}; cost ${m['cost_usd']}.", "",
             f"| Read by | version {m['b']} | version {m['a']} | same | 90% |", "|---|---|---|---|---|"]
    for k, v in rep["won"].items():
        lines.append(f"| {k} | {v['b']} | {v['a']} | {v['same']} | {v['interval']} |")
    lines += ["", f"| A set, on average | version {m['b']} | version {m['a']} |", "|---|---|---|"]
    for c in COUNTS:
        lines.append(f"| producer: {c} questions | {rep['counts']['b'][c]} | {rep['counts']['a'][c]} |")
    for k in rep["code"]["b"]:
        lines.append(f"| code: {k} | {rep['code']['b'][k]} | {rep['code']['a'][k]} |")
    return "\n".join(lines) + "\n"


def save_private(guests: Sequence[Dict[str, Any]], rep: Dict[str, Any], label: str) -> None:
    from common import sb_insert
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = [{"interview": g["room"]["interview"].get("id"), "sets": {str(v): q for v, q in g["sets"].items()},
             "producer": g.get("producer"), "listener": g.get("listener")} for g in guests]
    size = 12
    for start in range(0, max(1, len(rows)), size):
        note: Dict[str, Any] = {"label": label, "part": start // size, "guests": rows[start:start + size]}
        if start == 0:
            note["report"] = rep
        sb_insert("producer_runs", {"job": JOB, "finished_at": now,
                                    "cost_usd": rep["meta"]["cost_usd"] if start == 0 else 0,
                                    "notes": json.dumps(note, ensure_ascii=False)})


def _cmd_run(args: argparse.Namespace) -> int:
    key = os.environ.get("GROK_API_KEY") or os.environ.get("XAI_API_KEY") or ""
    if not key:
        raise SystemExit("GROK_API_KEY is not set")
    seen, rooms = set(), []
    for room in reversed(load_rooms()):                 # newest first, each guest once
        app = room["interview"].get("guest_applications") or {}
        if not room["brief"].get("bio_research") or not app.get("topics") or app.get("name") in seen:
            continue
        seen.add(app.get("name"))
        rooms.append(room)
    rooms = rooms[:args.guests]
    a, b = args.was, args.now
    guests = write_sets(rooms, (a, b), args.parallel)
    if not guests:
        raise SystemExit("no sets to read")
    meter = Meter()
    read_sets(guests, a, b, key, meter, args.judge_model, args.judge_effort, args.seed, args.parallel)
    meta = {"guests": len(guests), "a": a, "b": b, "seed": args.seed, "label": args.label,
            "judge_model": args.judge_model, "judge_effort": args.judge_effort, "cost_usd": meter.cost()}
    rep = report(guests, a, b, meta)
    print(markdown(rep))
    if args.save:
        save_private(guests, rep, args.label)
        print(f"saved privately: {JOB} {args.label}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(message)s", stream=sys.stdout)
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="write each guest's set twice and have both read")
    r.add_argument("--guests", type=int, default=30)
    r.add_argument("--was", default="2", help="the version it is compared with; 3@grok-4.7 names its writer")
    r.add_argument("--now", default="3")
    r.add_argument("--seed", type=int, default=5)
    r.add_argument("--judge-model", default=JUDGE_MODEL)
    r.add_argument("--judge-effort", default="low")
    r.add_argument("--parallel", type=int, default=8)
    r.add_argument("--label", default="")
    r.add_argument("--no-save", dest="save", action="store_false")
    r.set_defaults(func=_cmd_run)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
