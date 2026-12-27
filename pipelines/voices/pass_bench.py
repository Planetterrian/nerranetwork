"""A written pass, tried on interviews that have already run (Dec 27 2026).

What the show says and writes about a guest after the room closes comes from
eight short prompts and the edit's. A new line in one of them met the model for
the first time on the next guest's episode. This asks the pass again, the way
the pipeline asks it, on past rooms. It changes no episode and emails nobody.

    clips   the suggested short clips (editorial_passes/05_suggest_clips.txt)
    copy    what is written about the episode: notes, posts, titles, the first
            line, the plugs, the newsletter (03, 06, 07 and 08 beside it)
    intro   the edit plan: what Mira says before and after (auto_edit.txt),
            each room with the next way into the close (closing_words.py)
    facts   what an earlier bench wrote (--of its label), each sentence read
            against the talk (true_to_the_talk.py)

Usage (Actions "Nerra Voices — rehearsal", tier pass_bench)::

    python pipelines/voices/pass_bench.py clips --rooms 6 --label c1
    python pipelines/voices/pass_bench.py intro --runs <run id>,<run id>
    python pipelines/voices/pass_bench.py copy --rooms 10 --model grok-4.7 --label w2
    python pipelines/voices/pass_bench.py facts --of w2 --label f1

Privacy: most of these rooms are not published and the job log is public. It
prints counts. What was written is kept in the Voices database
(``producer_runs``, job ``pass_bench``), to be read there against the room.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
for _p in (str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

JOB = "pass_bench"
#: No new room after this: the job is stopped at an hour and a half, and the copy
#: of one room, each sentence of it read against the talk, takes about half an
#: hour. Rooms can be shared out over several runs with ``--runs``.
ENOUGH_SEC = 45 * 60
#: Another model for the pass itself (``--model``); "" is the one it has.
WRITER = ""


def rooms(runs: str = "", count: int = 6) -> List[Dict[str, Any]]:
    """The named runs, else the newest *count* whose package is finished."""
    from auto_edit import _context
    from common import sb_select
    ids = [r for r in runs.replace(" ", "").split(",") if r]
    if not ids:
        rows = sb_select("editorial_packages", "transcript_cleaned=not.is.null&select=interview_run_id"
                         f"&order=created_at.desc&limit={3 * count}")
        ids = list(dict.fromkeys(r["interview_run_id"] for r in rows if r.get("interview_run_id")))[:count]
    return [_context(run_id) for run_id in ids]


def _listening(module: Any, answers: List[str], ask: Callable[[], Any], named: List[Dict[str, str]]) -> Any:
    """*ask* with every answer the model gives *module* kept, and every sentence
    named as not what was said (``true_to_the_talk``), and nobody told."""
    from true_to_the_talk import Talk
    real, tell, read = module.llm, getattr(module, "notify_operator", None), Talk._ask

    def llm(*args: Any, **kw: Any) -> str:
        if WRITER:                          # it thinks before it writes, on the same budget
            kw = {**kw, "model": WRITER, "max_tokens": 2 * int(kw.get("max_tokens") or 6000)}
        answers.append(real(*args, **kw))
        return answers[-1]

    def _ask(self: Any, lines: List[str]) -> Any:
        found = read(self, lines)
        named.extend([{"claim": "(not read)"}] if found is None else found.values())
        return found
    module.llm, Talk._ask = llm, _ask
    if tell:
        module.notify_operator = lambda *_a, **_k: None
    try:
        return ask()
    finally:
        module.llm, Talk._ask = real, read
        if tell:
            module.notify_operator = tell


def _json(answer: str) -> Any:
    from common import parse_json_lenient
    try:
        return parse_json_lenient(answer)
    except ValueError:
        return None


def _unchecked(ctx: Dict[str, Any]) -> List[Dict[str, str]]:
    """The claims nobody has checked. A room from before that list existed gets
    one, as a new room would."""
    from claims_to_check import find, kept
    from common import show_for
    package, app, interview = ctx["package"], ctx["app"], ctx["interview"]
    return kept(str(interview.get("id") or "")) or find(
        package.get("transcript_cleaned") or package.get("transcript_raw") or "", show_for(interview, app),
        app["name"], app.get("off_limits") or "") or []


def _written(ctx: Dict[str, Any], only: Sequence[str]) -> Tuple[Dict[str, Any], str, List[str], List[Dict[str, str]]]:
    """``(package, transcript, answers, sentences named as not what was said)``:
    those passes, asked as the pipeline asks them."""
    import post_interview
    from guest_thanks import plan_of
    package, app = ctx["package"], ctx["app"]
    answers: List[str] = []
    named: List[Dict[str, str]] = []
    interview = {**ctx["interview"], "episode_thesis": plan_of(ctx["run"], ctx["interview"])}
    transcript = package.get("transcript_cleaned") or package.get("transcript_raw") or ""
    unchecked = _unchecked(ctx)
    got = _listening(post_interview, answers, lambda: post_interview.run_editorial_passes(
        transcript, interview, app, only=tuple(only), unchecked=unchecked), named)
    return got, transcript, answers, named


def clips(ctx: Dict[str, Any], _n: int = 1) -> Dict[str, Any]:
    from edit_transcript import normalise_clips, parse_lines
    package, transcript, answers, named = _written(ctx, ["clip_suggestions"])
    got = package["clip_suggestions"]
    first = _json(answers[0]) or []
    lines = parse_lines(transcript)
    said = [" ".join(text for at, _who, text in lines if c["start"] <= at < c["end"]) for c in got]
    return {"numbers": {"suggested": len(first), "faults at first": len(normalise_clips(first, transcript)[1]),
                        "times asked": len(answers), "kept": len(got),
                        "seconds": "/".join(str(c["end"] - c["start"]) for c in got)},
            "wrote": [{**c, "said": text} for c, text in zip(got, said)], "first": first, "named": named}


def copy(ctx: Dict[str, Any], _n: int = 1) -> Dict[str, Any]:
    from guest_thanks import plan_of
    from publish_episode import episode_hook, listener_titles
    passes = ["episode_notes", "social_copy", "cross_show_callouts", "newsletter_draft"]
    package, _transcript, answers, named = _written(ctx, passes)
    posts = package["social_copy"] if isinstance(package["social_copy"], dict) else {}
    line = episode_hook(package)
    asked = [a for a in map(_json, answers) if isinstance(a, dict) and "hook" in a]
    return {"numbers": {"plan given": "yes" if plan_of(ctx["run"], ctx["interview"]) else "no",
                        "times asked": len(answers), "characters in the first line": len(line),
                        "written for it": "yes" if line and line == " ".join(str(posts.get("hook") or "").split()) else "no",
                        "times the posts were asked": len(asked), "named as not what was said": len(named),
                        "titles that can be used": len(listener_titles(package, ctx["app"]["name"]))},
            "wrote": {"first line": line, **{k: package[k] for k in passes}},
            "first": [{k: a.get(k) for k in ("hook_quote", "hook")} for a in asked],
            "unchecked": package["claims_to_check"], "named": named}


def intro(ctx: Dict[str, Any], n: int = 1) -> Dict[str, Any]:
    import auto_edit
    import closing_words
    import mira_says
    from address import first_name, surname
    from common import show_for
    from guest_thanks import cut_short
    answers: List[str] = []
    named: List[Dict[str, str]] = []
    unchecked, app, show = _unchecked(ctx), ctx["app"], show_for(ctx["interview"], ctx["app"])
    # A bench keeps nothing, so every room would draw the same way in.
    ways = closing_words.ways_for(unchecked)
    out = _listening(auto_edit, answers, lambda: auto_edit.plan(
        ctx, way_in=ways[(n - 1) % len(ways)], unchecked=unchecked), named)
    closes = closing_words.before(show.slug, str(ctx["interview"].get("id") or ""))
    first, last = mira_says.parts_of(_json(answers[0]) or {}), mira_says.parts_of(out)

    def lacks(parts: Dict[str, str]) -> int:
        return (len(mira_says.unsaid(parts["intro"], show.name)) + len(closing_words.missing(parts["outro"]))
                + closing_words.nameless(parts["outro"], [first_name(app), surname(app)]))
    return {"numbers": {"left early": "yes" if cut_short(ctx["run"], ctx["interview"]) else "no",
                        "times asked": len(answers), **{f"{part} words": len(last[part].split()) for part in last},
                        "left out at first": lacks(first), "left out in the end": lacks(last),
                        "named as not what was said": len(named),
                        "worn openings left in the close": len(closing_words.worn(last["outro"], closes))},
            "wrote": {**last, **{k: out.get(k) for k in ("way_in", "summary", "rationale")}},
            "first": [first, *map(_json, answers[1:])], "unchecked": unchecked, "named": named}


def earlier(label: str) -> Dict[str, Any]:
    """``{run: what was written}`` of the last bench kept under *label*."""
    from common import sb_select
    begins = quote(json.dumps({"label": label})[:-1], safe="")
    rows = sb_select("producer_runs", f"job=eq.{JOB}&notes=like.{begins}*&select=notes&order=finished_at.desc&limit=1")
    return {r["run"]: r["wrote"] for r in json.loads(rows[0]["notes"])["rooms"]} if rows else {}


def facts(ctx: Dict[str, Any], _n: int = 1, wrote: Any = None) -> Dict[str, Any]:
    from claims_to_check import lines_of
    from common import show_for
    from true_to_the_talk import Talk
    package, app = ctx["package"], ctx["app"]
    ours = {k: v for k, v in (wrote or {}).items() if k not in ("way_in", "summary", "rationale")}
    found = Talk(package.get("transcript_cleaned") or package.get("transcript_raw") or "",
                 show_for(ctx["interview"], app), app).not_said(ours)
    return {"numbers": {"sentences": len(set(lines_of(ours))),
                        "not what was said": "not read" if found is None else len(found)}, "wrote": found}


PASSES = {"clips": clips, "copy": copy, "intro": intro, "facts": facts}


def spent() -> float:
    import costs
    steps = costs.tracker()["services"]["grok_api"].values()
    return round(sum(s.get("estimated_cost_usd") or 0 for s in steps if isinstance(s, dict)), 4)


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    p.add_argument("which", choices=sorted(PASSES))
    p.add_argument("--runs", default="", help="interview run ids, comma-separated; blank = the newest")
    p.add_argument("--rooms", type=int, default=6)
    p.add_argument("--label", default="")
    p.add_argument("--model", default="", help="who writes it; blank = who writes it today")
    p.add_argument("--of", default="", help="facts only: the label of the bench whose words are read")
    args = p.parse_args(argv)
    global WRITER
    WRITER = args.model
    # The passes name lines and sentences when they refuse one; this log is public.
    logging.disable(logging.CRITICAL)
    label = args.label or os.environ.get("GITHUB_RUN_ID") or dt.date.today().isoformat()
    done: List[Dict[str, Any]] = []
    before = earlier(args.of) if args.which == "facts" else {}
    if args.which == "facts" and not before:
        print("nothing is kept under that label")
        return 1
    from common import sb_insert, sb_update
    kept: Dict[str, Any] = {}

    def keep() -> float:
        """Room by room, so a job that is stopped loses only the room it was on."""
        cost = spent()
        row = {"job": JOB, "finished_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "cost_usd": cost,
               "notes": json.dumps({"label": label, "pass": args.which, "rooms": done}, ensure_ascii=False)}
        if kept:
            sb_update("producer_runs", f"id=eq.{kept['id']}", row)
        else:
            kept.update(sb_insert("producer_runs", row))
        return cost

    began, cost = time.monotonic(), 0.0
    for n, ctx in enumerate(rooms(",".join(before) or args.runs, args.rooms), 1):
        if time.monotonic() - began > ENOUGH_SEC:
            print(f"room {n} and after: not asked, the time is nearly up")
            break
        minutes = round((ctx["run"].get("duration_sec") or 0) / 60)
        try:
            got = PASSES[args.which](ctx, n, *([before[ctx["run"]["id"]]] if before else []))
        except (Exception, SystemExit) as exc:  # noqa: BLE001 — one room is not the bench
            print(f"room {n}, {minutes} min: not asked ({type(exc).__name__})")
            continue
        done.append({"run": ctx["run"]["id"], **got})
        cost = keep()
        print(f"room {n}, {minutes} min: " + ", ".join(f"{k} {v}" for k, v in got["numbers"].items()), flush=True)
    if not done:
        return 1
    print(f"{len(done)} rooms, ${cost:.2f}. What was written is kept privately: {JOB} {label}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
