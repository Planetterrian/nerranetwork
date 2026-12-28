"""The weekly exam: how Mira's next question keeps getting better (Dec 26 2026).

Operator-directed (Patrick, Dec 26): learn from past interviews, their comments
and what works elsewhere, and keep improving over time.

The lessons loop (``learning.py``) asks a model what went wrong and puts its
advice in her prompt. About a hundred lessons went through that prompt in three
months and no measurement moved, because nothing tested a lesson before a guest
heard it. This loop turns the order round. Once a week, when there has been a
new interview:

1. STUDY. The brief as it stands (``prompts/line_writer.txt``) writes the next
   line at moments of the newest interviews. A producer and a listener say,
   blind, whether it beats the line that aired, and why.
2. PROPOSE. A stronger model reads the brief, the lines that lost, the reasons,
   what the question-by-question reader marked down in those rooms, what guests
   wrote afterwards and every change already tried. It proposes ONE idea: one to
   three passages replaced, never added (``faults_in_edit`` holds the rules).
3. SIT THE EXAM. The changed brief and the brief as it stands write lines at the
   same moments of OTHER interviews, which the proposal never saw. The same two
   readers compare them, blind. ``decide`` says what a win is; a change that is
   not winning stops early and costs little.
4. Only a win goes further: the workflow runs whole practice hours on it and
   opens a draft pull request with the numbers. A person merges it.

Every exam is kept (``producer_runs``, job ``writer_exam``), won or lost, so the
same idea is never tried twice.

Privacy: most of these interviews are not published and this log is public. It
prints numbers and the change itself. A change that uses a word found in only a
few interviews is refused, so nothing a guest said reaches a pull request.

Usage (Actions "Nerra Voices — weekly exam"; needs a Grok key)::

    python pipelines/voices/writer_exam.py run --apply --out exam.json
    python pipelines/voices/writer_exam.py pr-body exam.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
for _p in (str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import craft  # noqa: E402
import line_bench as bench  # noqa: E402
from craft import brief_id  # noqa: E402

logger = logging.getLogger("writer_exam")

BRIEF = "line_writer.txt"
BRIEF_PATH = HERE / "prompts" / BRIEF
JOB = "writer_exam"
#: Longer than this and the brief stops being read; every change replaces.
MAX_WORDS = 1500
#: The proposal learns from these; the exam is sat on all the others.
STUDY_ROOMS = 6
STUDY_MOMENTS = 36
#: The exam is marked after each of these many moments, and stops as soon as
#: the answer is known.
LOOKS = (40, 80, 120)
STOP_UNDER = (0.50, 0.53)       # share of comparisons won, after the first and second look
READERS = ("judge", "listener")
#: More than this share of the calls without an answer and the exam is not
#: finished: nothing is kept, and the next run sits it again. A healthy exam
#: misses about three in a hundred. Dec 28 2026: the account refused every call
#: for a day, and an exam caught halfway would have been written down as an idea
#: that "did not win (0 of 0 comparisons)" and never tried again.
UNANSWERED_MAX = 0.2
EXAMINER_MODEL = "grok-4.7"
EXAMINER_EFFORT = "high"
EXAMINER_SEC = 900
#: A word found in this many interviews or fewer (and not in the brief) may be
#: something one guest said. Five of about forty rooms is ordinary speech.
PRIVATE_ROOMS_MAX = 4
CANDIDATE = "writer@candidate"
#: What the code and the reply format depend on: the names the writer replies with.
MOVES = ("answer", "moment", "why", "how", "case", "stakes", "gap", "evidence", "meaning", "explain", "instance", "next")
FRONTS = ("link", "fact", "own", "meet", "case")
REPLY_FORMAT = "Reply with one JSON object"


# ---------------------------------------------------------------------------
# The change
# ---------------------------------------------------------------------------

def apply_edits(brief: str, edits: Sequence[Dict[str, str]]) -> Optional[str]:
    """The brief with every passage replaced; ``None`` when one is not there
    exactly once."""
    for e in edits:
        old, new = str(e.get("old") or ""), str(e.get("new") or "")
        if not old.strip() or brief.count(old) != 1:
            return None
        brief = brief.replace(old, new)
    return brief


def _words(text: str) -> List[str]:
    return re.findall(r"[a-z][a-z'’]+", text.lower())


def spoken_in(rooms: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    """word -> how many interviews it was said in, guests' names and firms
    counted as said in one."""
    count: Dict[str, int] = {}
    for room in rooms:
        for w in set(_words(room.get("transcript") or "")):
            count[w] = count.get(w, 0) + 1
    for room in rooms:
        app = (room.get("interview") or {}).get("guest_applications") or {}
        for key in ("name", "organization"):
            for w in _words(str(app.get(key) or "")):
                count[w] = min(count.get(w, 1), PRIVATE_ROOMS_MAX)
    return count


def faults_in_edit(brief: str, edits: Sequence[Dict[str, str]], spoken: Dict[str, int]) -> List[str]:
    """What is wrong with a proposed change, in words the proposer can act on."""
    if not edits:
        return ["there is no change"]
    if len(edits) > 3:
        return ["more than three passages"]
    after = apply_edits(brief, edits)
    if after is None:
        return ["a passage under old does not stand in the instructions exactly once"]
    faults = []
    if after.strip() == brief.strip():
        faults.append("nothing changes")
    if len(after.split()) > MAX_WORDS:
        faults.append(f"the instructions would have {len(after.split())} words; {MAX_WORDS} is the most")
    if re.findall(r"\{\{\w+\}\}", after) != re.findall(r"\{\{\w+\}\}", brief):
        faults.append("something in double braces changed")
    if after[after.find(REPLY_FORMAT):] != brief[brief.find(REPLY_FORMAT):] or REPLY_FORMAT not in after:
        faults.append("the reply format changed")
    gone = [m for m in MOVES if not re.search(rf"^{m}: ", after, re.M)]
    gone += [f for f in FRONTS if f != "case" and not re.search(rf"^{f}: ", after, re.M)]
    if gone:
        faults.append("these names are gone: " + ", ".join(sorted(set(gone))))
    new = " ".join(str(e.get("new") or "") for e in edits)
    old = " ".join(str(e.get("old") or "") for e in edits)
    if len(re.findall(r"[\"“”]", new)) > len(re.findall(r"[\"“”]", old)):
        faults.append("it quotes a line; describe the shape instead")
    known = set(_words(brief))
    private = sorted({w for w in _words(new) if len(w) > 3 and w not in known
                      and 1 <= spoken.get(w, 0) <= PRIVATE_ROOMS_MAX})
    if private:
        faults.append("these words come from one or a few interviews; say it without them: " + ", ".join(private[:12]))
    return faults


# ---------------------------------------------------------------------------
# What the proposal is made from
# ---------------------------------------------------------------------------

def _end(text: str, words: int) -> str:
    ws = text.split()
    return ("... " if len(ws) > words else "") + " ".join(ws[-words:])


def study_packet(moments: Sequence[Dict[str, Any]], arm: str = "writer", lost_max: int = 26, won_max: int = 6) -> str:
    """The lines that lost and a few that won, as the proposer reads them."""
    lost, won = [], []
    for m in moments:
        got = m["arms"].get(arm) or {}
        if not got.get("line"):
            continue
        verdicts = {who: (got.get(who) or {}) for who in READERS}
        losses = [w for w in READERS if verdicts[w].get("verdict") == "aired"]
        faults = verdicts["judge"].get("faults") or []
        row = [f"They had just said: {_end(m['answer'], 70)}",
               f"Written (way in: {got.get('move') or '?'}; in front: {got.get('front') or 'nothing'}): {got['line']}",
               f"Really spoken: {m['aired']}"]
        for who, name in (("judge", "Producer"), ("listener", "Listener")):
            v = verdicts[who]
            if v:
                said = {"line": "written is better", "aired": "really spoken is better", "same": "no difference"}[v["verdict"]]
                row.append(f"{name}: {said}. {v.get('why') or ''}".strip())
        if faults:
            row.append("Faults in what was written: " + ", ".join(faults))
        (lost if losses else won).append((len(losses), "\n".join(row)))
    lost.sort(key=lambda x: -x[0])
    out = [f"LINES THAT LOST ({len(lost)} of {len(lost) + len(won)}; {min(len(lost), lost_max)} shown)"]
    out += [f"\n{n}.\n{text}" for n, (_k, text) in enumerate(lost[:lost_max], 1)]
    out += [f"\nLINES THAT WON WITH BOTH ({len(won)}; {min(len(won), won_max)} shown)"]
    out += [f"\n{n}.\n{text}" for n, (_k, text) in enumerate(won[:won_max], 1)]
    return "\n".join(out)


def readings_note(rooms: Sequence[Dict[str, Any]]) -> str:
    """What the question-by-question reader said about these interviews."""
    from common import sb_select
    ids = [str(r["run"].get("interview_id") or "") for r in rooms if r["run"].get("interview_id")]
    if not ids:
        return ""
    lines = []
    for row in sb_select("episode_metrics", f"interview_id=in.({','.join(ids)})&select=interview_id,notes") or []:
        r = (row.get("notes") or {}).get("reader") or {}
        if r:
            lines.append(f"- {'written by brief ' + r['brief'] if r.get('brief') else 'her own lines'}: "
                         f"score {r.get('score')} of 100, {r.get('questions')} questions; answers in full {r.get('got_full')}, "
                         f"guest lost {r.get('got_lost')}, stayed too long {r.get('stayed_too_long')}, "
                         f"told them back what they said {r.get('fault_sums_up')}. Costs most: {r.get('habit')}. Keep: {r.get('keep')}")
    return "\n".join(lines)


def tried(limit: int = 14) -> List[Dict[str, Any]]:
    """Every change that sat the exam, newest first."""
    from common import sb_select
    rows = sb_select("producer_runs", f"job=eq.{JOB}&select=notes&order=started_at.desc&limit={int(limit)}") or []
    return [json.loads(r["notes"]) for r in rows if r.get("notes")]


def tried_note(rows: Sequence[Dict[str, Any]]) -> str:
    lines = []
    for n in rows:
        if not n.get("edits"):
            continue
        st = n.get("standing") or {}
        lines.append(f"- {'WON' if n.get('passed') else 'did not win'} ({st.get('won')} of {st.get('decided')} comparisons): {n.get('idea')}\n"
                     + "\n".join(f"  new words: {e.get('new')}" for e in n["edits"]))
    return "\n".join(lines) or "Nothing yet."


def propose(brief: str, packet: str, readings: str, guests: str, history: str, spoken: Dict[str, int],
            ask) -> Dict[str, Any]:
    """One idea, checked. ``ask(messages) -> text``. A change that breaks a rule
    goes back once with what was wrong; after that there is no change."""
    from common import load_prompt
    system = load_prompt("writer_exam.txt", host_name=bench.HOST, words=len(brief.split()), max_words=MAX_WORDS)
    user = (f"THE INSTRUCTIONS\n<<<\n{brief}\n>>>\n\n{packet}\n\nWHAT THE READING OF THOSE INTERVIEWS SAID\n{readings or 'Nothing.'}"
            f"\n\nWHAT GUESTS WROTE AFTERWARDS\n{guests or 'Nothing.'}\n\nALREADY TRIED\n{history}")
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    faults: List[str] = []
    for _attempt in range(2):
        text = ask(messages)
        hit = re.search(r"\{[\s\S]*\}", text or "")
        try:
            got = json.loads(hit.group(0)) if hit else {}
        except json.JSONDecodeError:
            got = {}
        edits = [e for e in (got.get("edits") or []) if isinstance(e, dict)] if isinstance(got, dict) else []
        faults = faults_in_edit(brief, edits, spoken)
        idea = " ".join(str(got.get("idea") or "").split())[:160] if isinstance(got, dict) else ""
        if not faults:
            if faults_in_edit(brief, [{"old": edits[0]["old"], "new": edits[0]["old"] + " " + idea}], spoken):
                idea = "a change to " + str(len(edits)) + " passage(s)"      # the title may hold nothing private either
            return {"edits": edits, "idea": idea, "cause": str(got.get("cause") or "")[:600],
                    "explains": got.get("explains"), "faults": []}
        if not edits:
            break
        messages += [{"role": "assistant", "content": text},
                     {"role": "user", "content": "That change cannot be used: " + "; ".join(faults) + ". Reply again in the same format."}]
    return {"edits": [], "idea": "", "cause": "", "faults": faults}


# ---------------------------------------------------------------------------
# The exam
# ---------------------------------------------------------------------------

class Unanswered(RuntimeError):
    """Too few answers came back to decide anything on."""


def check_answered(moments: Sequence[Dict[str, Any]], arm: str = "writer", against: str = "") -> None:
    """Raises :class:`Unanswered` when the lines asked for, or the readers'
    verdicts on the lines that came, mostly did not come back. A line the
    room's own checks refused is an answer."""
    lines = [m["arms"][a] for m in moments for a in (arm, against) if a]
    shown = [m["arms"][arm] for m in moments
             if m["arms"][arm].get("line") and (not against or m["arms"][against].get("line"))]
    verdicts = [got.get(f"{who}@{against}" if against else who) for got in shown for who in READERS]
    for name, lost, asked in (("lines", sum(1 for x in lines if x.get("failed")), len(lines)),
                              ("verdicts", sum(1 for v in verdicts if not v), len(verdicts))):
        if asked and lost / asked > UNANSWERED_MAX:
            raise Unanswered(f"{lost} of {asked} {name} did not come back")


def standing(moments: Sequence[Dict[str, Any]], arm: str = CANDIDATE, against: str = "writer") -> Dict[str, Any]:
    """How the changed brief stands against the brief as it is, both readers."""
    out: Dict[str, Any] = {"moments": len(moments)}
    won = decided = 0
    for who in READERS:
        got = [((m["arms"].get(arm) or {}).get(f"{who}@{against}") or {}).get("verdict") for m in moments]
        w, lost = got.count("line"), got.count("aired")
        out[who] = [w, w + lost]
        won, decided = won + w, decided + w + lost
    out.update(won=won, decided=decided, share=round(won / decided, 3) if decided else None,
               low=bench.wilson(won, decided)[0] if decided else 0.0)
    return out


def decide(st: Dict[str, Any], look: int) -> str:
    """``pass``, ``stop`` or ``go on`` after look number ``look`` (from 0).

    A win: the readers together prefer the change often enough that chance is
    an unlikely reason (the low end of the 90% interval is over a half), and
    neither reader alone is against it. One look is never enough for a win."""
    if not st["decided"]:
        return "stop"
    against = [w for w in READERS if st[w][1] and st[w][0] / st[w][1] < 0.5]
    if look >= 1 and st["low"] > 0.5 and not against:
        return "pass"
    if look >= len(LOOKS) - 1:
        return "stop"
    return "stop" if st["share"] < STOP_UNDER[min(look, len(STOP_UNDER) - 1)] else "go on"


def sit(moments: List[Dict[str, Any]], brief: str, changed: str, key: str, meter, seed: int,
        parallel: int) -> Tuple[Dict[str, Any], str, List[Dict[str, Any]]]:
    """The exam, look by look. (standing, verdict, the moments used)."""
    used: List[Dict[str, Any]] = []
    st: Dict[str, Any] = {"decided": 0}
    verdict = "stop"
    for look, upto in enumerate(LOOKS):
        part = moments[len(used):upto]
        if not part:
            verdict = "stop"
            break
        for m in part:
            m["arms"] = {}
        for arm, template in (("writer", brief), (CANDIDATE, changed)):
            bench.write_lines(part, arm, key, meter, bench.WRITER_MODEL, "none", template, 0.6, parallel)
        for who in READERS:
            bench.judge_pairs(part, CANDIDATE, key, meter, bench.JUDGE_MODEL, "low", seed + look, parallel,
                              who=who, against="writer")
        check_answered(part, CANDIDATE, "writer")
        used += part
        st = standing(used)
        verdict = decide(st, look)
        print(f"look {look + 1}: {st['moments']} moments, the change preferred in {st['won']} of {st['decided']}"
              f" (producer {st['judge'][0]} of {st['judge'][1]}, listener {st['listener'][0]} of {st['listener'][1]}): {verdict}")
        if verdict != "go on":
            break
    return st, verdict, used


def craft_of(moments: Sequence[Dict[str, Any]], arm: str) -> Dict[str, Any]:
    lines = [(m["arms"][arm]["line"], m["answer"]) for m in moments if (m["arms"].get(arm) or {}).get("line")]
    return dict(craft.summarise([craft.profile(line, answer) for line, answer in lines]),
                refused=sum(1 for m in moments if not (m["arms"].get(arm) or {}).get("line")))


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def _keep(note: Dict[str, Any], cost: float) -> None:
    from common import sb_insert
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sb_insert("producer_runs", {"job": JOB, "finished_at": now, "cost_usd": cost,
                                "notes": json.dumps(note, ensure_ascii=False)})


def ask_examiner(key: str, messages: List[dict], meter: Any) -> str:
    """One long think over everything the interviews showed. Streamed, and
    asked again once: a week's exam is not lost to one dropped connection, and
    an empty answer is not "no change to propose"."""
    for attempt in range(2):
        try:
            text = bench.chat(key, EXAMINER_MODEL, messages, meter=meter, temperature=0.3, effort=EXAMINER_EFFORT,
                              max_tokens=30000, timeout=EXAMINER_SEC, stream=True)[0]
            if text.strip():
                return text
            logger.warning("the examiner answered nothing")
        except requests.exceptions.RequestException as exc:
            logger.warning("the examiner's call failed: %s", type(exc).__name__)
            if attempt:
                raise
    raise Unanswered("the examiner answered nothing, twice")


def _output(**values: Any) -> None:
    """For the workflow's next steps."""
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            for k, v in values.items():
                fh.write(f"{k}={v}\n")


def _cmd_run(args: argparse.Namespace) -> int:
    from learning import recent_guest_experience
    key = os.environ.get("GROK_API_KEY") or os.environ.get("XAI_API_KEY") or ""
    if not key:
        raise SystemExit("GROK_API_KEY is not set")
    _output(passed="false")
    rooms = bench.load_rooms()
    history = tried()
    through = max((str(n.get("through") or "") for n in history), default="")
    new = [r for r in rooms if str(r["run"].get("created_at") or "") > through]
    if not new and not args.force:
        print("No interview since the last exam: nothing new to learn from.")
        return 0
    if len(rooms) < STUDY_ROOMS * 2:
        print("Too few interviews for an exam.")
        return 0
    brief = BRIEF_PATH.read_text(encoding="utf-8")
    seed = args.seed or int(dt.datetime.now(dt.timezone.utc).strftime("%Y%j"))
    study_rooms, exam_rooms = rooms[-STUDY_ROOMS:], rooms[:-STUDY_ROOMS]
    meter = bench.Meter()

    moments = bench.pick_moments(study_rooms, STUDY_MOMENTS, seed)
    for m in moments:
        m["arms"] = {}
    bench.write_lines(moments, "writer", key, meter, bench.WRITER_MODEL, "none", brief, 0.6, args.parallel)
    for who in READERS:
        bench.judge_pairs(moments, "writer", key, meter, bench.JUDGE_MODEL, "low", seed, args.parallel, who=who)
    check_answered(moments)
    studied = {who: [sum(1 for m in moments if ((m["arms"]["writer"].get(who) or {}).get("verdict") == v))
                     for v in ("line", "aired")] for who in READERS}
    print(f"# Weekly exam\n\nBrief {brief_id(brief)}, {len(brief.split())} words. {len(new)} new interview(s);"
          f" {len(moments)} moments of the newest {len(study_rooms)} studied: the line written now beat the one that aired in"
          f" {studied['judge'][0]} of {sum(studied['judge'])} for the producer, {studied['listener'][0]} of"
          f" {sum(studied['listener'])} for the listener.")

    def ask(messages: List[dict]) -> str:
        return ask_examiner(key, messages, meter)

    got = propose(brief, study_packet(moments), readings_note(study_rooms), recent_guest_experience(8),
                  tried_note(history), spoken_in(rooms), ask)
    note: Dict[str, Any] = {
        "brief": brief_id(brief), "through": str(rooms[-1]["run"].get("created_at") or ""), "seed": seed,
        "studied": studied, "edits": got["edits"], "idea": got["idea"], "cause": got["cause"], "passed": False}
    if not got["edits"]:
        print("No change proposed" + (": " + "; ".join(f.split(":")[0] for f in got["faults"]) if got["faults"] else "") + ".")
        if not args.dry_run:
            _keep(note, meter.cost())
        return 0
    changed = apply_edits(brief, got["edits"]) or brief
    print(f"\nProposed: {got['idea']}")
    for e in got["edits"]:
        print(f"\n- {e['old']}\n+ {e['new']}")
    print()
    exam = bench.pick_moments(exam_rooms, LOOKS[-1], seed + 1)
    st, verdict, used = sit(exam, brief, changed, key, meter, seed + 1, args.parallel)
    passed = verdict == "pass"
    note.update(standing=st, passed=passed, candidate=brief_id(changed), words=len(changed.split()),
                craft={"now": craft_of(used, "writer"), "changed": craft_of(used, CANDIDATE)}, cost_usd=meter.cost())
    if not args.dry_run:
        _keep(note, meter.cost())
    print(f"\n{'PASSED' if passed else 'Did not pass'}. Cost ${meter.cost()}.")
    if args.out:
        public = {k: note.get(k) for k in ("brief", "candidate", "words", "studied", "standing", "edits", "idea", "craft", "cost_usd")}
        Path(args.out).write_text(json.dumps(public, indent=1, ensure_ascii=False), encoding="utf-8")
    if passed and args.apply:
        BRIEF_PATH.write_text(changed, encoding="utf-8")
    _output(passed="true" if passed else "false", candidate=brief_id(changed))
    return 0


HOUR_ROWS = (("score", "Score of 100"), ("overall", "The hour, of 10"), ("learned", "Learned about the guest, of 10"),
             ("got_full", "Questions answered in full"), ("got_blank", "Guest came up blank"),
             ("fault_sums_up", "Told them back what they said"), ("stayed_too_long", "Stayed too long"))


def hours_of(brief: str) -> Dict[str, Any]:
    """The question-by-question reading of every practice hour run on this
    brief, counted together; empty when there is none."""
    from common import sb_select
    from room_reader import JOB as READER, pooled
    found = []
    for row in sb_select("producer_runs", f"job=eq.{READER}&notes=like.*{brief}*&select=notes&order=started_at.desc&limit=20") or []:
        found += [r["reading"] for r in json.loads(row["notes"]).get("rooms") or []
                  if r.get("brief") == brief and r.get("arm")]
    return dict(pooled(found), rooms=len(found)) if found else {}


def hours_table(now: Dict[str, Any], changed: Dict[str, Any]) -> str:
    if not changed:
        return "The practice hours were not read. Run them before merging."
    lines = [f"| | As it stands ({now.get('rooms', 0)} rooms) | Changed ({changed['rooms']} rooms) |", "|---|---|---|"]
    lines += [f"| {name} | {now.get(key, 'not measured')} | {changed.get(key)} |" for key, name in HOUR_ROWS]
    return "\n".join(lines)


def pr_body(exam: Dict[str, Any], hours: str = "") -> str:
    """The pull request's own words: numbers and the change, nothing private."""
    st = exam["standing"]
    lines = [
        "Mira's weekly exam found a change to how her next question is written that did better on past interviews.",
        "", f"**{exam['idea']}**", "",
        "## What was tested", "",
        f"- On {st['moments']} moments from interviews the change was not written from, two readers who did not know which was which"
        f" preferred the changed instructions in {st['won']} of {st['decided']} comparisons"
        f" (a producer {st['judge'][0]} of {st['judge'][1]}, a listener {st['listener'][0]} of {st['listener'][1]}).",
        f"- The instructions stay under their limit: {exam['words']} words of {MAX_WORDS}.",
        f"- Text model cost of the exam: ${exam['cost_usd']}.", "",
    ]
    if hours:
        lines += ["## Whole practice hours on the changed instructions", "", hours.strip(), ""]
    lines += ["## The change", ""]
    for e in exam["edits"]:
        lines += ["Before:", "", "> " + e["old"].replace("\n", "\n> "), "", "After:", "",
                  "> " + e["new"].replace("\n", "\n> "), ""]
    lines += [
        "## Before merging", "",
        "- [ ] One voice rehearsal on this branch passes (Actions, \"Nerra Voices — rehearsal\", tier voice)."
        " Merging makes the change live at the next interview the line writer is on for.", "",
        "Closing this without merging is a decision too: the idea is on record and will not come back.",
    ]
    return "\n".join(lines) + "\n"


def _cmd_pr_body(args: argparse.Namespace) -> int:
    exam = json.loads(Path(args.exam).read_text(encoding="utf-8"))
    print(pr_body(exam, hours_table(hours_of(exam["brief"]), hours_of(exam["candidate"]))))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="study the newest interviews, propose one change, sit the exam")
    r.add_argument("--force", action="store_true", help="also when there is no new interview")
    r.add_argument("--dry-run", action="store_true", help="keep nothing")
    r.add_argument("--apply", action="store_true", help="write a change that passed into the prompt file")
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--parallel", type=int, default=10)
    r.add_argument("--out", default="")
    r.set_defaults(func=_cmd_run)
    b = sub.add_parser("pr-body", help="the draft pull request's text")
    b.add_argument("exam")
    b.set_defaults(func=_cmd_pr_body)
    args = p.parse_args(argv)
    try:
        return args.func(args)
    except Unanswered as exc:
        print(f"Not finished: {exc}. Nothing is kept; the next run sits the exam again.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
