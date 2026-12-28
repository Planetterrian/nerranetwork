"""The line bench: real moments from past interviews, replayed (Dec 26 2026).

Operator-directed (Patrick, Dec 26): build on what works, learn from past
interviews, keep improving. A rehearsal room tests the whole hour and one
room is too noisy to tell two briefs apart; a grade arrives after a guest has
already heard the line. The bench asks the smallest question there is, many
times: at this exact moment of a real interview, after this answer, was the
line Mira said better or worse than the one this change would have her say?

A moment is one of her question turns in the conversation proper: the hour so
far, the answer just given, and what she said next (``craft.exchanges``).
Arms, each writing its own next line for the same moments:

``writer``   the line writer (prompts/line_writer.txt) through the room's own
             functions (``line_writer_cli.js``): what the room would send,
             accept and say, its refusals counted as refusals.
``writer@prompts/x.txt``  the same with another brief, for comparing two.
``noted``    the line writer with the producer's note in hand (Dec 26,
             prompts/producer_note.txt): a slower model that read the hour up
             to her last question, as it does in the room while they answer.
             Takes the same ``@brief`` and ``+model`` as ``writer``.
``brief``    a text stand-in for her voice model on the brief this checkout
             compiles, so a change to the brief is scored the same way.
``brief_was`` the same stand-in on the brief that room really ran on: the
             control that separates "a text model wrote it" from the change.

Three readers (``READERS``) see each line beside the one that aired, blind,
half the pairs one way round and half the other: a radio producer who has the
host's notes and a list of what makes a line good or bad, a listener and the
guest, who are told nothing about craft. The producer alone is not enough: a
brief written from the producer's list will please the producer. The same code
that measures a real room measures every line (``craft.profile``). Every new
interview adds moments, so the bench is a standing exam that gets harder to
pass by accident. ``--against`` compares two arms with each other instead.

What it cannot see: how a line sounds, its timing, and what the guest would
have said next. A change that wins here still goes through a voice rehearsal
before a booked guest (docs/age_of_ai_rehearsal.md).

Privacy: most of these rooms are not published. The log carries numbers only,
never a word of a transcript; the lines and the judge's reasons are kept in
the Voices database (``producer_runs``, job ``line_bench``), which is private.

Usage::

    python pipelines/voices/line_bench.py run --arms writer --moments 60
    python pipelines/voices/line_bench.py run --arms writer,brief,brief_was --moments 150
    python pipelines/voices/line_bench.py run --arms writer,writer@prompts/other.txt \\
        --against writer@prompts/other.txt
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import random
import re
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
for _p in (str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import craft  # noqa: E402
from voximplant.api_clients.voximplant_client import _SCENARIO_PATH as SCENARIO  # noqa: E402  the deployed path, one owner

logger = logging.getLogger("line_bench")

CLI = HERE / "line_writer_cli.js"
API = "https://api.x.ai/v1/chat/completions"
STREAM_IDLE_SEC = 150        # no byte at all for this long, on a call that is streamed
WRITER_MODEL = "grok-4.3"
#: The judge reasons a little and is not the model that wrote the lines.
JUDGE_MODEL = "grok-4.7"
JOB = "line_bench"
AT_SLACK_SEC = 20          # --at: how far from the time given her line may begin
PRODUCER_MODEL = "grok-4.6"
ARMS = ("writer", "noted", "brief", "brief_was")
HOST = "Mira"
FAULTS = ("sums_up", "praises", "abstract", "two_questions", "already_told", "wrong_premise",
          "not_introduced", "takes_claim_as_fact", "misses_the_moment", "leaves_too_soon",
          "stays_too_long", "closed", "hard_to_follow", "too_small")


# ---------------------------------------------------------------------------
# Rooms and moments
# ---------------------------------------------------------------------------

def load_rooms(limit: int = 200) -> List[Dict[str, Any]]:
    """Every interview with a transcript, newest first: the run row, the
    guest, the brief and the transcript the edit was made from."""
    from common import sb_select
    packages = sb_select("editorial_packages",
                         "transcript_raw=not.is.null&select=interview_run_id,interview_id,transcript_raw,created_at"
                         f"&order=created_at.desc&limit={int(limit)}")
    latest: Dict[str, dict] = {}
    for p in packages:
        if p.get("interview_run_id") and len(p.get("transcript_raw") or "") > 3000:
            latest.setdefault(p["interview_run_id"], p)
    rooms: List[Dict[str, Any]] = []
    ids = list(latest)
    for start in range(0, len(ids), 40):
        part = ",".join(ids[start:start + 40])
        rows = sb_select("interview_runs",
                         f"id=in.({part})&select=id,interview_id,created_at,session_kind,planned_minutes,"
                         "grok_session_log,mira_system_prompt")
        for r in rows:
            if (r.get("session_kind") or "interview") != "interview":
                continue
            rooms.append({"run": r, "transcript": latest[r["id"]]["transcript_raw"]})
    interviews = {}
    briefs: Dict[str, dict] = {}
    iv_ids = sorted({str(x["run"]["interview_id"]) for x in rooms if x["run"].get("interview_id")})
    for start in range(0, len(iv_ids), 40):
        part = ",".join(iv_ids[start:start + 40])
        for iv in sb_select("interviews", f"id=in.({part})&select=id,show,episode_thesis,duration_min,"
                                          "guest_applications(name,title,organization,topics,off_limits)"):
            interviews[iv["id"]] = iv
        for b in sb_select("interview_briefs", f"interview_id=in.({part})&order=generated_at.asc"):
            briefs[b["interview_id"]] = b
    for x in rooms:
        x["interview"] = interviews.get(x["run"].get("interview_id")) or {}
        x["brief"] = briefs.get(x["run"].get("interview_id")) or {}
    rooms.sort(key=lambda x: str(x["run"].get("created_at") or ""))
    return rooms


def _plan_items(room: Dict[str, Any]) -> List[Tuple[str, str]]:
    plan = ((room["run"].get("grok_session_log") or {}).get("interview_plan")) or []
    if not plan:
        plan = room["brief"].get("likely_questions") or []
    out = []
    for q in plan:
        text = q.get("question") if isinstance(q, dict) else q
        if text and str(text).strip():
            curious = (q.get("curious") or "") if isinstance(q, dict) else ""
            out.append((" ".join(str(text).split()), " ".join(str(curious).split())))
    return out


def room_plan(room: Dict[str, Any]) -> List[str]:
    """The prepared questions this room ran on, in order."""
    return [q for q, _curious in _plan_items(room)]


def planned_note(question: str, curious: str) -> str:
    """The next planned question as the room hands it to the writer
    (``writerPlanned`` in the scenario): what it wants to find out first."""
    return f"find out {curious} (prepared as: {question})" if curious else question


def _covered(question: str, said: Sequence[str]) -> bool:
    want = craft.stems(question)
    if len(want) < 3:
        return False
    return any(len(want & craft.stems(s)) / len(want) >= 0.55 for s in said)


def _subject(ts: Sequence[Dict[str, Any]], i: int, plan: Sequence[str]) -> Tuple[int, float]:
    """(questions, minutes) spent on the subject in play just before turn
    ``i``: her last questions, counted back while each one shares words with
    the answer or the question before it and none opens a planned subject."""
    count, started = 0, ts[i]["at"]
    later: set = set()
    for j in range(i - 1, -1, -1):
        if not craft.is_host(ts[j]) or craft.profile(ts[j]["text"]) is None:
            continue
        ask = craft.stems(craft.split_turn(ts[j]["text"])[1] or ts[j]["text"])
        between = set()
        for t in ts[j + 1:i]:
            if craft.is_host(t):
                break
            between |= craft.stems(t["text"])
        if count and not later & (ask | between):
            break
        count, started, later = count + 1, ts[j]["at"], ask
        if any(_covered(q, [ts[j]["text"]]) for q in plan):
            break
    return count, (ts[i]["at"] - started) / 60.0


def room_moments(room: Dict[str, Any], least: int = craft.MIN_ANSWER_WORDS) -> List[Dict[str, Any]]:
    """Every moment of one room the bench may ask about, with the hour as the
    room would describe it to the writer. *least*: words in the answer."""
    transcript = room["transcript"]
    ts = craft.turns(transcript)
    items = _plan_items(room)
    plan = [q for q, _curious in items]
    ran_plan = bool((room["run"].get("grok_session_log") or {}).get("interview_plan"))
    planned_min = int(room["run"].get("planned_minutes") or room["interview"].get("duration_min") or 45)
    closing_at = max(1, planned_min - max(4, min(15, round(planned_min / 3))))
    slot = max(1.0, (closing_at - 2) / max(1, len(plan))) if plan else 0.0
    out = []
    for e in craft.exchanges(transcript):
        if len(e["answer"].split()) < least:
            continue
        before = ts[:e["i"]]
        hers = [t["text"] for t in before if craft.is_host(t)]
        asked = [q for q in (craft.split_turn(h)[1] for h in hers) if q]
        done = [k for k, q in enumerate(plan) if k == 0 or _covered(q, hers)]
        nxt = next((k for k in range(len(plan)) if k not in done), None)
        minute = e["at"] / 60.0
        thread, thread_min = _subject(ts, e["i"], plan)
        # The clock's three positions, as the room keeps them: stay, may go, go.
        late = minute >= 2 + len(done) * slot if ran_plan else thread >= 4
        very_late = minute >= 2 + (len(done) + 1) * slot if ran_plan else thread >= 7
        due = 0
        if nxt is not None and thread >= 2 and thread_min >= 3 and late:
            due = 2 if (thread >= 5 and very_late) else 1
        out.append({
            "run": str(room["run"]["id"])[:8], "at": e["at"], "aired": e["line"], "answer": e["answer"],
            "said": [f"{'Mira' if craft.is_host(t) else 'Guest'}: {t['text']}" for t in before],
            "asked": asked,
            "state": {
                "minute": round(minute), "planned_min": planned_min, "closing_at": closing_at,
                "planned": [planned_note(*it) for it in items], "reached": done,
                "answer_words": len(e["answer"].split()),
                "next_planned": planned_note(*items[nxt]) if nxt is not None else "",
                "next_due": due, "thread_turns": thread, "thread_min": round(thread_min, 1),
            },
        })
    return out


def pick_moments(rooms: Sequence[Dict[str, Any]], total: int, seed: int,
                 least: int = craft.MIN_ANSWER_WORDS) -> List[Dict[str, Any]]:
    """The same moments for the same seed: spread over the rooms and, inside a
    room, over its hour, so one long interview never fills the exam."""
    rng = random.Random(seed)
    per_room = []
    for room in rooms:
        ms = room_moments(room, least)
        if ms:
            per_room.append((room, ms))
    if not per_room:
        return []
    each = max(1, -(-total // len(per_room)))
    chosen: List[Dict[str, Any]] = []
    for room, ms in per_room:
        n = min(each, len(ms))
        for k in range(n):
            part = ms[(k * len(ms)) // n:((k + 1) * len(ms)) // n]
            m = dict(rng.choice(part))
            m["room"] = room
            # How many lines running had a sentence in front of the question,
            # or none, is drawn as a room the writer runs would have it, not
            # read from the lines that aired (nearly every one has it).
            lead, bare = rng.choice(((0, 2), (1, 0), (2, 0)))
            m["state"] = dict(m["state"], lead_run=lead, bare_run=bare)
            chosen.append(m)
    rng.shuffle(chosen)
    return chosen[:total]


def moments_where(rooms: Sequence[Dict[str, Any]], kept: Sequence[Dict[str, Any]], pattern: str,
                  total: int, seed: int) -> List[Dict[str, Any]]:
    """Only the moments where a line written on an earlier bench matched
    *pattern*. A fault that is in one line of ten disappears in sixty moments
    drawn at random; here the fix is tried where the fault was."""
    found = set()
    for m in kept:
        for arm, got in (m.get("arms") or {}).items():
            if arm.startswith(("writer", "noted")) and re.search(pattern, _asked_alone(got.get("line") or ""), re.I):
                found.add((str(m.get("run")), int(float(m.get("at") or 0))))
    every = pick_moments(rooms, 10 ** 6, seed)
    return [m for m in every if (m["run"], int(m["at"])) in found][:total]


def moments_that_hurt(rooms: Sequence[Dict[str, Any]], total: int, seed: int) -> List[Dict[str, Any]]:
    """Only the moments where the answer holds something that hurt somebody, by
    the room's own words for it. Sixty moments drawn at random hold one or two,
    and what she says next is what a guest and a listener remember."""
    every = pick_moments(rooms, 10 ** 6, seed)
    hurt = node([{"op": "hurt", "text": m["answer"]} for m in every])
    return [m for m, yes in zip(every, hurt) if yes][:total]


def moments_at(rooms: Sequence[Dict[str, Any]], where: str, seed: int) -> List[Dict[str, Any]]:
    """The moments somebody pointed at: ``<run id>@<mm:ss>,<mm:ss>``, on the
    room's own clock, each the nearest of her lines, and ``+`` before another
    room. A line somebody disliked is asked for again, of whatever writes her
    lines now, however short the answer before it was."""
    every = pick_moments(rooms, 10 ** 6, seed, least=1)
    out: List[Dict[str, Any]] = []
    for room in where.split("+"):
        run, _, times = room.strip().partition("@")
        hers = [m for m in every if run and m["run"].startswith(run[:8])]
        for t in filter(None, (x.strip() for x in times.split(","))):
            minutes, _, seconds = t.partition(":")
            want = int(minutes) * 60 + int(seconds or 0)
            near = min(hers, key=lambda m: abs(m["at"] - want), default=None)
            if near is not None and abs(near["at"] - want) <= AT_SLACK_SEC and near not in out:
                out.append(near)
    return out


def _asked_alone(line: str) -> str:
    """The question of a written line, without the sentence in front of it."""
    return re.split(r"(?<=[.!])\s+", line.strip())[-1]


def kept_moments() -> List[Dict[str, Any]]:
    """Every moment the earlier benches kept in the private database."""
    from common import sb_select
    rows = sb_select("producer_runs", f"job=eq.{JOB}&select=notes&order=finished_at.desc&limit=60") or []
    return [m for r in rows for m in (json.loads(r["notes"]).get("moments") or [])]


# ---------------------------------------------------------------------------
# The model calls
# ---------------------------------------------------------------------------

class Meter:
    def __init__(self) -> None:
        self.by_model: Dict[str, Dict[str, int]] = {}

    def add(self, model: str, usage: Dict[str, Any]) -> None:
        u = self.by_model.setdefault(model, {"calls": 0, "prompt": 0, "cached": 0, "out": 0})
        prompt = int(usage.get("prompt_tokens") or 0)
        u["calls"] += 1
        u["prompt"] += prompt
        u["cached"] += int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        u["out"] += max(int(usage.get("completion_tokens") or 0), int(usage.get("total_tokens") or 0) - prompt)

    def cost(self) -> float:
        from engine.tracking import _estimate_grok_cost
        total = 0.0
        for model, u in self.by_model.items():
            total += _estimate_grok_cost(model, u["prompt"], u["out"], cached_tokens=u["cached"])
        return round(total, 3)


def read_stream(lines: Any, deadline: float) -> Dict[str, Any]:
    """A streamed answer, put back together as an unstreamed one."""
    text, usage = "", {}
    for raw in lines:
        if time.monotonic() > deadline:
            raise requests.exceptions.Timeout("the stream passed its deadline")
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw or "")
        if not line.startswith("data:"):
            continue                          # a blank line, or the server saying it is still there
        data = line[5:].strip()
        if data == "[DONE]":
            break
        chunk = json.loads(data)
        if chunk.get("error"):
            raise requests.exceptions.ConnectionError("the stream ended on an error")
        usage = chunk.get("usage") or usage
        for c in chunk.get("choices") or []:
            text += (c.get("delta") or {}).get("content") or ""
    return {"choices": [{"message": {"content": text}}], "usage": usage}


def chat(key: str, model: str, messages: List[dict], *, meter: Meter, temperature: float = 0.6,
         effort: str = "", max_tokens: int = 500, conv: str = "", timeout: int = 90,
         stream: bool = False) -> Tuple[str, float]:
    """(text, seconds). One retry on a busy answer; an effort the model does
    not know is dropped and the call goes again.

    ``stream`` for a call that thinks for minutes. The network between a runner
    and the API drops a connection that has been silent for about four, and
    the weekly exam's first real run died waiting on one (Dec 26 2026)."""
    body: Dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature,
                            "max_tokens": max_tokens}
    if effort:
        body["reasoning_effort"] = effort
    if stream:
        body.update(stream=True, stream_options={"include_usage": True})
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if conv:
        headers["x-grok-conv-id"] = conv
    for attempt in range(4):
        started = time.monotonic()
        r = requests.post(API, headers=headers, json=body, stream=stream,
                          timeout=(30, STREAM_IDLE_SEC) if stream else timeout)
        took = time.monotonic() - started
        if r.status_code == 400 and "reasoning_effort" in body and "effort" in r.text.lower():
            body.pop("reasoning_effort")
            continue
        if r.status_code in (429, 500, 502, 503, 504) and attempt < 3:
            time.sleep(4 * (attempt + 1))
            continue
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code} from {model}")
        data = read_stream(r.iter_lines(), started + timeout) if stream else r.json()
        took = time.monotonic() - started if stream else took
        meter.add(model, data.get("usage") or {})
        return (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""), took
    raise RuntimeError(f"no answer from {model}")


def node(jobs: List[dict], scenario: Path = SCENARIO) -> List[Any]:
    """The room's own functions on these jobs (``line_writer_cli.js``)."""
    r = subprocess.run(["node", str(CLI), str(scenario)], input=json.dumps(jobs), text=True,
                       capture_output=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError("line_writer_cli failed: " + r.stderr[-400:])
    return json.loads(r.stdout)


# ---------------------------------------------------------------------------
# The arms
# ---------------------------------------------------------------------------

def writer_arm(arm: str, model: str, effort: str) -> Tuple[str, str, str]:
    """``writer[@brief file][+model[:effort]]`` (or ``noted...``) as (brief file, model, effort)."""
    rest = re.sub(r"^(writer|noted)", "", arm)
    rest, _, spec = rest.partition("+")
    if spec:
        model, _, effort = spec.partition(":")
    return rest.lstrip("@"), model, effort


def writer_brief(room: Dict[str, Any], template: str = "") -> str:
    """The writer's brief for this guest, as the fire step compiles it."""
    from fire_interviews import compile_line_writer
    interview = dict(room["interview"])
    app = dict(interview.get("guest_applications") or {})
    return compile_line_writer(interview, app, room["brief"], plan=room_plan(room), template=template)


def producer_brief(room: Dict[str, Any]) -> str:
    """The producer's brief for this guest, as the fire step compiles it."""
    from fire_interviews import compile_producer
    interview = dict(room["interview"])
    app = dict(interview.get("guest_applications") or {})
    return compile_producer(interview, app, room["brief"], plan=room_plan(room))


def write_notes(moments: List[Dict[str, Any]], key: str, meter: Meter, model: str, effort: str,
                workers: int) -> None:
    """The producer's note for each moment, written as the room has it
    written: on the hour up to her last question, without the last answer."""
    briefs: Dict[str, str] = {}
    for m in moments:
        if m["run"] not in briefs:
            briefs[m["run"]] = producer_brief(m["room"])
    built = node([{"op": "producer", "brief": briefs[m["run"]], "said": m["said"], "state": m["state"]}
                  for m in moments])

    def one(pair):
        m, messages = pair
        try:
            return chat(key, model, messages, meter=meter, temperature=0.4, effort=effort,
                        max_tokens=1500, conv=f"bench-producer-{m['run']}")
        except Exception as exc:  # noqa: BLE001 — a missing note is a line written without one
            logger.warning("producer call failed: %s", type(exc).__name__)
            return "", 0.0

    with ThreadPoolExecutor(max_workers=workers) as pool:
        replies = list(pool.map(one, zip(moments, built)))
    notes = node([{"op": "note", "text": text, "planned": len(m["state"].get("planned") or [])}
                  for m, (text, _s) in zip(moments, replies)])
    for m, (_text, took), note in zip(moments, replies, notes):
        m["note"] = note
        m["note_seconds"] = round(took, 2)


def write_lines(moments: List[Dict[str, Any]], arm: str, key: str, meter: Meter, model: str, effort: str,
                template: str, temperature: float, workers: int) -> None:
    noted = arm.startswith("noted")
    briefs: Dict[str, str] = {}
    for m in moments:
        if m["run"] not in briefs:
            briefs[m["run"]] = writer_brief(m["room"], template)
    built = node([{"op": "messages", "brief": briefs[m["run"]], "said": m["said"], "state": m["state"],
                   "note": m.get("note") if noted else None} for m in moments])

    def one(pair):
        m, messages = pair
        try:
            text, took = chat(key, model, messages, meter=meter, temperature=temperature, effort=effort,
                              max_tokens=400, conv=f"bench-{arm}-{m['run']}")
            return text, took, False
        except Exception as exc:  # noqa: BLE001 — one failed call is one refusal, not a failed bench
            logger.warning("writer call failed: %s", type(exc).__name__)
            return "", 0.0, True

    with ThreadPoolExecutor(max_workers=workers) as pool:
        replies = list(pool.map(one, zip(moments, built)))
    lines = node([{"op": "line", "text": text, "answer": m["answer"], "asked": m["asked"], "said": m["said"],
                   "state": dict(m["state"], known=briefs[m["run"]] + " " + " ".join(m["said"]))}
                  for m, (text, _s, _f) in zip(moments, replies)])
    for m, (_text, took, failed), got in zip(moments, replies, lines):
        reply = got.get("reply") or {}
        m["arms"][arm] = {"line": got.get("line") or "", "faults_code": got.get("faults") or [],
                          "move": reply.get("move") or "", "detail": reply.get("detail") or "",
                          "front": (reply.get("front") or "") if got.get("before") else "",
                          "dropped_before": reply.get("before") if not got.get("before") else "",
                          "refused_ask": "" if got.get("line") else reply.get("ask") or "",
                          "seconds": round(took, 2)}
        if failed:
            m["arms"][arm]["failed"] = True      # no answer, which a refused line is not


SPEAK = ("\n\nYou are speaking aloud in the interview now. Reply with only the words you say next, as speech:"
         " no labels, no stage directions, no quotation marks around them.")


def brief_lines(moments: List[Dict[str, Any]], arm: str, key: str, meter: Meter, model: str,
                workers: int) -> None:
    """A text stand-in for her voice model on a compiled brief."""
    prompts: Dict[str, str] = {}
    for m in moments:
        if m["run"] in prompts:
            continue
        if arm == "brief_was":
            prompts[m["run"]] = m["room"]["run"].get("mira_system_prompt") or ""
        else:
            from fire_interviews import compile_mira_prompt
            interview = dict(m["room"]["interview"])
            app = dict(interview.get("guest_applications") or {})
            # Her own words, so the whole brief: the shorter one goes with the writer.
            prompts[m["run"]] = compile_mira_prompt(interview, app, m["room"]["brief"], writer=False)

    def one(m):
        messages = [{"role": "system", "content": prompts[m["run"]] + SPEAK}]
        for line in m["said"]:
            who, _, text = line.partition(": ")
            messages.append({"role": "assistant" if who == HOST else "user", "content": text})
        try:
            text, took = chat(key, model, messages, meter=meter, temperature=0.7, max_tokens=300,
                              conv=f"bench-{arm}-{m['run']}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("%s call failed: %s", arm, type(exc).__name__)
            text, took = "", 0.0
        return " ".join(text.replace("\n", " ").split()).strip("\"“” "), took

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for m, (text, took) in zip(moments, pool.map(one, moments)):
            m["arms"][arm] = {"line": text, "seconds": round(took, 2)}


# ---------------------------------------------------------------------------
# The judge
# ---------------------------------------------------------------------------

JUDGE = """You are a veteran radio producer who has edited thousands of interviews. You are given a podcast host's private notes, where the hour stands, the end of a conversation between the host and a guest, and two possible next lines for the host, X and Y. The listener has never heard of this guest and has seen none of the notes.

Judge only which line is better for the interview: the one more likely to get a true, specific, interesting answer from THIS guest next, and the one a listener would rather hear.

Better: it picks up the thing in the last answer a listener most wants more of; it is plain and short enough to take in once by ear; it asks one thing; where the answer was general it asks for something that happened; where the answer claimed something doubtful it asks how they know; where a word meant nothing to a listener it asks what it is; where something painful or surprising was said it stays there. A subject has room for about five questions: staying is right while it is still giving, moving on is right when it has given what it has, and a change of subject is good when the listener is told where they are going. The right size is a question they could talk about for a minute from their own life or work.
Worse: a detail nobody would remember or care about, however neatly it is picked out of the answer (too_small); a sentence that sums up, interprets or praises the answer; abstract wording; two questions in one; asking what they have already told her; building in something that is in neither the conversation nor the notes (wrong_premise); using something only the notes hold without telling the listener what it is (not_introduced); repeating a doubtful claim as if it were true; walking past something painful or surprising; changing the subject in the middle of something good; staying on a subject that has given all it has; a question that yes or no would finish.
Length, polish and cleverness are not merits. A sentence before the question is worth something only when it does a job: it answers them, meets a feeling, gives the listener a fact they need, or puts the other side.

Reply with one JSON object and nothing else:
{"x_faults": [], "y_faults": [], "x_score": 1, "y_score": 1, "better": "X", "why": "under twenty words"}
Scores run from 1 to 10. better is X, Y or same. Faults come only from this list: %s.""" % ", ".join(FAULTS)


#: Two readers told nothing about interview craft: the check that a win is not
#: only the producer's list being read back to the producer (Dec 26 2026: the
#: producer preferred the second brief in 48 of 58 and the listener in 29).
LISTENER = """You are out walking, listening to a podcast interview with someone you had never heard of. You hear every line once and cannot go back. You are given the end of the conversation so far and two possible things the host could say next, X and Y. Which one would you rather hear the host say, and which would make you keep listening for the answer?

Reply with one JSON object and nothing else:
{"x_score": 1, "y_score": 1, "better": "X", "why": "under twenty words"}
Scores run from 1 to 10. better is X, Y or same."""

GUEST = """You are the guest in this podcast interview. You are speaking live with the host, you have just finished the last answer below, and you hear the host's next line once. You are given two possible next lines, X and Y. Which one shows that the host was listening to you, and which would you find it easier to give a true, specific and interesting answer to?

Reply with one JSON object and nothing else:
{"x_score": 1, "y_score": 1, "better": "X", "why": "under twenty words"}
Scores run from 1 to 10. better is X, Y or same."""

READERS = {"judge": JUDGE, "listener": LISTENER, "guest": GUEST}


def judge_notes(m: Dict[str, Any]) -> str:
    """What a producer in the gallery would have in hand."""
    room = m.get("room") or {}
    app = (room.get("interview") or {}).get("guest_applications") or {}
    who = ", ".join(str(app.get(k) or "").strip() for k in ("name", "title", "organization") if app.get(k))
    st = m["state"]
    plan = room_plan(room) if room else []
    return ("THE HOST'S NOTES\nGuest: " + (who or "unknown") + "\nPlanned subjects:\n"
            + "\n".join(f"- {q}" for q in plan) + "\n\nTHE HOUR\n"
            + f"Minute {st['minute']} of about {st['planned_min']}; {st['thread_turns']} question(s) and"
              f" {st.get('thread_min', 0)} minutes on this subject so far.")


def half_and_half(n: int, seed: str) -> List[bool]:
    """Exactly half the pairs shown one way round: the listener picked the
    second line far more often than the first, so chance is not left to it."""
    flips = [k % 2 == 0 for k in range(n)]
    random.Random(seed).shuffle(flips)
    return flips


def judge_pairs(moments: List[Dict[str, Any]], arm: str, key: str, meter: Meter, model: str,
                effort: str, seed: int, workers: int, who: str = "judge", against: str = "") -> None:
    """``who`` is the reader (``READERS``); ``against`` another arm to compare
    with, in place of the line that aired."""
    flips = half_and_half(len(moments), f"{seed}-{arm}-{who}-{against}")

    def other(m):
        return m["arms"][against]["line"] if against else m["aired"]

    def one(pair):
        m, flip = pair
        line = m["arms"][arm]["line"]
        if not line or not other(m):
            return None
        x, y = (line, other(m)) if flip else (other(m), line)
        tail = m["said"][-8:]
        body = ((judge_notes(m) + "\n\n" if who == "judge" else "") + "THE END OF THE CONVERSATION\n"
                + "\n".join(tail) + "\n\nX: " + x + "\n\nY: " + y)
        try:
            text, _ = chat(key, model, [{"role": "system", "content": READERS[who]},
                                        {"role": "user", "content": body}],
                           meter=meter, temperature=0.0, effort=effort, max_tokens=2000, conv=f"bench-{who}")
            hit = re.search(r"\{[\s\S]*\}", text)
            v = json.loads(hit.group(0)) if hit else None
        except Exception as exc:  # noqa: BLE001
            logger.warning("judge call failed: %s", type(exc).__name__)
            return None
        if not isinstance(v, dict):
            return None
        mine, theirs = ("x", "y") if flip else ("y", "x")
        better = str(v.get("better") or "").strip().upper()
        verdict = "same" if better not in ("X", "Y") else ("line" if (better == "X") == flip else "aired")
        return {"verdict": verdict, "score": v.get(f"{mine}_score"), "aired_score": v.get(f"{theirs}_score"),
                "faults": [f for f in (v.get(f"{mine}_faults") or []) if f in FAULTS],
                "aired_faults": [f for f in (v.get(f"{theirs}_faults") or []) if f in FAULTS],
                "why": str(v.get("why") or "")[:240], "shown_first": flip}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for m, v in zip(moments, pool.map(one, zip(moments, flips))):
            m["arms"][arm][f"{who}@{against}" if against else who] = v


# ---------------------------------------------------------------------------
# The report: numbers only
# ---------------------------------------------------------------------------

def _pct(values: Sequence[bool]) -> Optional[float]:
    vals = list(values)
    return round(sum(1 for v in vals if v) / len(vals), 3) if vals else None


def wilson(hits: int, n: int, z: float = 1.645) -> Tuple[float, float]:
    """The 90% interval of a share."""
    if not n:
        return (0.0, 1.0)
    p = hits / n
    d = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / d
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return (round(max(0.0, mid - half), 3), round(min(1.0, mid + half), 3))


def _reader(rows: Sequence[Dict[str, Any]], arm: str, who: str) -> Optional[str]:
    """"41 of 60 (0.683)": one reader's own count, or ``None`` when nobody asked."""
    got = [m["arms"][arm][who]["verdict"] for m in rows if m["arms"][arm].get(who)]
    decided = [v for v in got if v != "same"]
    if not decided:
        return None
    won = sum(1 for v in decided if v == "line")
    return f"{won} of {len(decided)} ({won / len(decided):.3f})"


def arm_summary(moments: Sequence[Dict[str, Any]], arm: str) -> Dict[str, Any]:
    rows = [m for m in moments if arm in m["arms"]]
    judged = [m["arms"][arm]["judge"] for m in rows if m["arms"][arm].get("judge")]
    wins = sum(1 for j in judged if j["verdict"] == "line")
    losses = sum(1 for j in judged if j["verdict"] == "aired")
    decided = wins + losses
    secs = sorted(m["arms"][arm].get("seconds") or 0 for m in rows if m["arms"][arm].get("seconds"))

    def mean(key: str) -> Optional[float]:
        vals = [float(j[key]) for j in judged if isinstance(j.get(key), (int, float))]
        return round(statistics.mean(vals), 2) if vals else None

    def faults(key: str) -> Dict[str, float]:
        return {f: round(sum(1 for j in judged if f in j[key]) / len(judged), 3) for f in FAULTS
                if any(f in j[key] for j in judged)} if judged else {}

    code: Dict[str, int] = {}
    moves: Dict[str, int] = {}
    fronts: Dict[str, int] = {}
    led = {"with": [0, 0], "without": [0, 0]}      # a sentence in front, and without: won, decided
    for m in rows:
        for f in m["arms"][arm].get("faults_code") or []:
            code[f] = code.get(f, 0) + 1
        mv = m["arms"][arm].get("move")
        if mv:
            moves[mv] = moves.get(mv, 0) + 1
        fr = m["arms"][arm].get("front")
        if fr:
            fronts[fr] = fronts.get(fr, 0) + 1
        for who in ("judge", "listener"):
            v = (m["arms"][arm].get(who) or {}).get("verdict")
            if v in ("line", "aired"):
                side = led["with" if fr else "without"]
                side[0] += v == "line"
                side[1] += 1
    clock: Dict[str, str] = {}
    for level, name in ((0, "stay"), (1, "may_go"), (2, "go")):
        part = [m["arms"][arm]["judge"]["verdict"] for m in rows
                if m["arms"][arm].get("judge") and int(m["state"].get("next_due") or 0) == level]
        won = sum(1 for v in part if v == "line")
        if part:
            clock[name] = f"{won} of {sum(1 for v in part if v != 'same')}"
    out = {
        "clock": clock,
        "moments": len(rows), "refused": sum(1 for m in rows if not m["arms"][arm]["line"]),
        "judged": len(judged), "wins": wins, "losses": losses, "same": len(judged) - decided,
        "win_share": round(wins / decided, 3) if decided else None,
        "win_share_90": wilson(wins, decided) if decided else None,
        "score": mean("score"), "aired_score": mean("aired_score"),
        "win_share_shown_first": _pct([j["verdict"] == "line" for j in judged if j["shown_first"] and j["verdict"] != "same"]),
        "win_share_shown_second": _pct([j["verdict"] == "line" for j in judged if not j["shown_first"] and j["verdict"] != "same"]),
        "listener": _reader(rows, arm, "listener"), "guest": _reader(rows, arm, "guest"),
        "against": {k: _reader(rows, arm, k) for k in sorted({k for m in rows for k in m["arms"][arm] if "@" in k})},
        "faults": faults("faults"), "aired_faults": faults("aired_faults"),
        "code_faults": code, "moves": moves, "fronts": fronts,
        "with_a_sentence_first": "{} of {}".format(*led["with"]), "question_alone": "{} of {}".format(*led["without"]),
        "seconds_median": secs[len(secs) // 2] if secs else None,
        "seconds_p90": secs[int(len(secs) * 0.9)] if secs else None,
        "craft": craft.summarise([craft.profile(m["arms"][arm]["line"], m["answer"]) for m in rows
                                  if m["arms"][arm]["line"]]),
    }
    return out


def report(moments: Sequence[Dict[str, Any]], arms: Sequence[str], meta: Dict[str, Any]) -> Dict[str, Any]:
    out = {"meta": meta, "arms": {a: arm_summary(moments, a) for a in arms},
           "aired_craft": craft.summarise([craft.profile(m["aired"], m["answer"]) for m in moments])}
    return out


def markdown(rep: Dict[str, Any]) -> str:
    meta = rep["meta"]
    lines = [f"# Line bench: {meta['moments']} moments from {meta['rooms']} interviews",
             "", f"Seed {meta['seed']}; writer {meta['writer_model']} {meta['writer_effort'] or 'default'};"
             f" judge {meta['judge_model']} {meta['judge_effort']}; cost ${meta['cost_usd']}.", ""]
    lines += ["| Arm | A producer prefers it to what aired | 90% | Same | Score (aired) | A listener | The guest | Refused | Median s | p90 s |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for a, s in rep["arms"].items():
        lines.append(f"| {a} | {s['wins']} of {s['wins'] + s['losses']} ({s['win_share']}) | {s['win_share_90']} | {s['same']} "
                     f"| {s['score']} ({s['aired_score']}) | {s['listener']} | {s['guest']} | {s['refused']} | {s['seconds_median']} | {s['seconds_p90']} |")
    for a, s in rep["arms"].items():
        for name, count in s["against"].items():
            who, _, versus = name.partition("@")
            lines += ["", f"{a} against {versus}, read by the {who}: {count}"]
    lines += ["", "| Craft | aired | " + " | ".join(rep["arms"]) + " |", "|---|---|" + "---|" * len(rep["arms"])]
    keys = [k for k in rep["aired_craft"] if k != "question_turns"]
    for k in keys:
        lines.append(f"| {k} | {rep['aired_craft'].get(k)} | "
                     + " | ".join(str(s["craft"].get(k)) for s in rep["arms"].values()) + " |")
    lines += ["", "| Judge's faults | " + " | ".join(f"{a} (aired)" for a in rep["arms"]) + " |",
              "|---|" + "---|" * len(rep["arms"])]
    for f in FAULTS:
        lines.append(f"| {f} | " + " | ".join(
            f"{s['faults'].get(f, 0)} ({s['aired_faults'].get(f, 0)})" for s in rep["arms"].values()) + " |")
    for a, s in rep["arms"].items():
        lines += ["", f"{a}: by the clock {json.dumps(s['clock'])}; moves {json.dumps(s['moves'])}; in front {json.dumps(s['fronts'])}"
                  f" (producer and listener wins with a sentence first {s['with_a_sentence_first']}, question alone {s['question_alone']});"
                  f" code {json.dumps(s['code_faults'])}; "
                  f"wins shown first {s['win_share_shown_first']}, second {s['win_share_shown_second']}"]
    return "\n".join(lines) + "\n"


def save_private(moments: Sequence[Dict[str, Any]], rep: Dict[str, Any], label: str) -> None:
    """The lines themselves, where only the Voices database's owner reads them."""
    from common import sb_insert
    rows = []
    for m in moments:
        rows.append({"run": m["run"], "at": m["at"], "state": m["state"], "aired": m["aired"], "note": m.get("note"),
                     "answer_end": m["answer"][-900:], "arms": m["arms"]})
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    size = 40
    for start in range(0, max(1, len(rows)), size):
        note = {"label": label, "part": start // size, "moments": rows[start:start + size]}
        if start == 0:
            note["report"] = rep
        sb_insert("producer_runs", {"job": JOB, "finished_at": now,
                                    "cost_usd": rep["meta"]["cost_usd"] if start == 0 else 0,
                                    "notes": json.dumps(note, ensure_ascii=False)})


def _cmd_run(args: argparse.Namespace) -> int:
    key = os.environ.get("GROK_API_KEY") or os.environ.get("XAI_API_KEY") or ""
    if not key:
        raise SystemExit("GROK_API_KEY is not set")
    arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    for a in arms:
        if re.split(r"[@+]", a)[0] not in ARMS or (re.search(r"[@+]", a) and not re.match(r"(writer|noted)[@+]", a)):
            raise SystemExit(f"unknown arm {a}; known: {', '.join(ARMS)}, writer[@brief file][+model[:effort]]")
    if args.against and args.against not in arms:
        raise SystemExit(f"--against {args.against} is not one of the arms")
    for w in args.readers.split(","):
        if w.strip() and w.strip() not in READERS:
            raise SystemExit(f"unknown reader {w}; known: {', '.join(READERS)}")
    rooms = load_rooms()
    if args.since:
        rooms = [r for r in rooms if str(r["run"].get("created_at") or "") >= args.since]
    if args.at:
        moments = moments_at(rooms, args.at, args.seed)
    elif args.hurt:
        moments = moments_that_hurt(rooms, args.moments, args.seed)
    elif args.where:
        moments = moments_where(rooms, kept_moments(), args.where, args.moments, args.seed)
    else:
        moments = pick_moments(rooms, args.moments, args.seed)
    if not moments:
        raise SystemExit("no moments to replay")
    for m in moments:
        m["arms"] = {}
    meter = Meter()
    if any(a.startswith("noted") for a in arms):
        write_notes(moments, key, meter, args.producer_model, args.producer_effort, args.parallel)
    for arm in arms:
        if arm.startswith(("writer", "noted")):
            # writer@prompts/other.txt+grok-4.6:none: the same moments with
            # another brief, another model, or both.
            other, model, effort = writer_arm(arm, args.writer_model, args.writer_effort)
            template = (HERE / other).read_text(encoding="utf-8") if other else ""
            write_lines(moments, arm, key, meter, model, effort, template, args.temperature, args.parallel)
        else:
            brief_lines(moments, arm, key, meter, args.brief_model, args.parallel)
    readers = [w.strip() for w in args.readers.split(",") if w.strip()]
    for who in readers:
        for arm in arms:
            if not args.against:
                judge_pairs(moments, arm, key, meter, args.judge_model, args.judge_effort, args.seed,
                            args.parallel, who=who)
            elif arm != args.against:
                judge_pairs(moments, arm, key, meter, args.judge_model, args.judge_effort, args.seed,
                            args.parallel, who=who, against=args.against)
    meta = {"moments": len(moments), "rooms": len({m["run"] for m in moments}), "seed": args.seed,
            "arms": arms, "writer_model": args.writer_model, "writer_effort": args.writer_effort,
            "producer_model": args.producer_model, "producer_effort": args.producer_effort,
            "notes": sum(1 for m in moments if m.get("note")),
            "note_seconds": sorted(m["note_seconds"] for m in moments if m.get("note_seconds")),
            "judge_model": args.judge_model, "judge_effort": args.judge_effort, "label": args.label,
            "cost_usd": meter.cost(), "usage": meter.by_model}
    rep = report(moments, arms, meta)
    md = markdown(rep)
    print(md)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    if args.save:
        save_private(moments, rep, args.label)
        print(f"saved privately: {JOB} {args.label}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="replay moments and judge the lines")
    r.add_argument("--arms", default="writer")
    r.add_argument("--moments", type=int, default=60)
    r.add_argument("--seed", type=int, default=11)
    r.add_argument("--since", default="", help="rooms from this date on (YYYY-MM-DD)")
    r.add_argument("--where", default="", help="only moments where an earlier bench's written question matched this pattern")
    r.add_argument("--hurt", action="store_true", help="only moments where something in the answer hurt somebody")
    r.add_argument("--at", default="", help="only these moments: <run id>@<mm:ss>,<mm:ss>, when her line began, and + before another room")
    r.add_argument("--writer-model", default=WRITER_MODEL)
    r.add_argument("--writer-effort", default="none")
    r.add_argument("--producer-model", default=PRODUCER_MODEL)
    r.add_argument("--producer-effort", default="low")
    r.add_argument("--temperature", type=float, default=0.6)
    r.add_argument("--brief-model", default=WRITER_MODEL)
    r.add_argument("--judge-model", default=JUDGE_MODEL)
    r.add_argument("--judge-effort", default="low")
    r.add_argument("--readers", default="judge,listener,guest",
                   help="who reads each pair: " + ", ".join(READERS))
    r.add_argument("--against", default="", help="compare the other arms with this arm, not with what aired")
    r.add_argument("--parallel", type=int, default=10)
    r.add_argument("--label", default="")
    r.add_argument("--out", default="")
    r.add_argument("--no-save", dest="save", action="store_false")
    r.set_defaults(func=_cmd_run)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
