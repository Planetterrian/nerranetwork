"""Dec 27 2026: a post-interview prompt is tried on past rooms before it meets
the next guest (``pipelines/voices/pass_bench.py``). It writes to no episode,
emails nobody, and its log, which is public, carries counts only.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT), str(ROOT / "pipelines" / "voices")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import claims_to_check  # noqa: E402
import closing_words  # noqa: E402
import common  # noqa: E402
import pass_bench  # noqa: E402

TALK = "\n".join([
    "[00:10] Mira: What did you do with the bread nobody bought?",
    "[00:35] Rowan Example: We fed the loaves to the gulls for a month and nobody slept.",
    "[01:05] Mira: And the oven?",
    "[01:10] Rowan Example: It never came back from the harbour.",
    *(f"[{m:02d}:00] Rowan Example: And then the {n} ferry came in, and we baked for that one too, all night long."
      for m, n in enumerate(("second", "third", "fourth", "fifth", "sixth", "seventh") * 4, 2)),
])
SAID = {"start": "00:35", "end": "01:05", "quote": "We fed the loaves to the gulls for a month", "title": "Gulls", "why": "w"}
ELSEWHERE = {**SAID, "start": "01:10", "end": "02:00", "title": "Harbour"}
CLOSE = {"opening": "Rowan fed the gulls for a month.", "thanks": "Thanks to Rowan for the gulls.", "find_them": "",
         "invitation": closing_words.INVITATION}
PLAN = {"intro": "Rowan Example bakes on a ferry. This is Nerra Voices, and I'm Mira, an AI.", "outro": CLOSE, "summary": "Bread.",
        "cold_open": {"from_sec": 35, "to_sec": 60, "quote": SAID["quote"], "lead": "Rowan baked for gulls."}}
HOOK = "Rowan Example fed the bread nobody bought to the gulls, and nobody slept for a month."
COPY = {"Write the episode notes": "Rowan Example baked on a ferry for thirty nights. " + "The gulls ate well that month. " * 20,
        "Write launch social copy": json.dumps({"twitter": "a {episode_url}", "linkedin": "b {episode_url}", "instagram": "c",
                                                "titles": ["What do gulls do with sixty loaves?"], "hook": HOOK,
                                                "hook_quote": "We fed the loaves to the gulls for a month and nobody slept."}),
        "Write cross-show callouts": "{}",
        "Draft the": "The gulls slept badly.\n\n" + "And then the ferry came in again. " * 40}


@pytest.fixture()
def record(monkeypatch):
    """Three rooms, one packaged twice, one ended early; every write is seen."""
    writes, asked = [], []

    def select(table, query):
        if table == "editorial_packages" and "transcript_cleaned=not.is.null" in query:
            return [{"interview_run_id": r} for r in ("r1", "r1", "r2", "r3")]
        one = query.split("=eq.")[1].split("&")[0]
        return {"interview_runs": [{"id": one, "interview_id": "i-" + one, "duration_sec": 300 if one == "r2" else 2700}],
                "interviews": [{"id": one, "application_id": "a", "show": "nerra_voices", "duration_min": 45,
                                "episode_thesis": "Lighthouses"}],
                "guest_applications": [{"id": "a", "name": "Rowan Example"}],
                "editorial_packages": [{"transcript_raw": TALK, "transcript_cleaned": TALK}]}.get(table, [])

    def llm(prompt, **_kw):
        if prompt.startswith("You compare what"):       # the second reader (true_to_the_talk.py)
            return '{"wrong": []}'
        asked.append(prompt)
        for head, text in COPY.items():
            if prompt.startswith(head):
                return text
        return json.dumps(PLAN if '"cold_open"' in prompt else [ELSEWHERE, SAID])

    def update(table, query, patch):
        if (table, query) != ("producer_runs", "id=eq.w1"):
            pytest.fail("the bench changed an episode")
        writes[:] = [(table, {**writes[-1][1], **patch})]       # its own row, a room longer
        return [patch]
    import auto_edit
    import post_interview
    for module in (common, auto_edit, claims_to_check, post_interview):
        for name, stand_in in (("sb_select", select), ("llm", llm),
                               ("sb_insert", lambda table, row: writes.append((table, row)) or {**row, "id": "w1"}),
                               ("sb_update", update),
                               ("send_email", lambda *_a, **_k: pytest.fail("the bench wrote to somebody"))):
            if hasattr(module, name):
                monkeypatch.setattr(module, name, stand_in)
    monkeypatch.setattr(claims_to_check, "find", lambda *_a: [{"claim": "seawater cured a cough", "at": "01:10", "kind": ""}])
    monkeypatch.setattr(pass_bench.logging, "disable", lambda *_a: None)
    return writes, asked


def _kept(writes):
    ((table, row),) = writes
    assert table == "producer_runs" and row["job"] == pass_bench.JOB
    return json.loads(row["notes"])


def test_the_clips_are_asked_again_the_way_the_pipeline_asks(record, capsys):
    writes, asked = record
    assert pass_bench.main(["clips", "--rooms", "2", "--label", "c1"]) == 0
    out, kept = capsys.readouterr().out, _kept(writes)
    assert out.count("suggested 2, faults at first 1, times asked 2, kept 1, seconds 30") == 2
    assert "gulls" not in out.lower() and "rowan" not in out.lower() and "r1" not in out, "the job log is public"
    assert [r["run"] for r in kept["rooms"]] == ["r1", "r2"] and kept["label"] == "c1"
    clip = kept["rooms"][0]["wrote"][0]
    assert clip["title"] == "Gulls" and clip["said"].startswith("We fed the loaves")
    assert len(asked) == 4 and "{{" not in asked[0] and "seawater cured a cough" in asked[0]


def test_what_is_written_about_the_episode(record, capsys):
    writes, asked = record
    assert pass_bench.main(["copy", "--runs", "r2, r3", "--label", "w1"]) == 0
    out, kept = capsys.readouterr().out, _kept(writes)
    assert (f"room 1, 5 min: plan given no, times asked 4, characters in the first line {len(HOOK)}, written for it yes, "
            "times the posts were asked 1, named as not what was said 0, titles that can be used 1") in out and "room 2, 45 min: plan given yes" in out
    assert "gulls" not in out.lower() and "rowan" not in out.lower()
    assert kept["rooms"][0]["wrote"]["first line"] == HOOK and "newsletter_draft" in kept["rooms"][0]["wrote"]
    assert kept["rooms"][0]["first"][0]["hook_quote"].startswith("We fed the loaves"), "the words it was written from, to read it by"
    assert kept["rooms"][0]["unchecked"][0]["claim"] == "seawater cured a cough"
    assert not any("Lighthouses" in p for p in asked[:4]) and all("Lighthouses" in p for p in asked[4:])


def test_the_introduction_of_a_named_room(record, capsys):
    writes, asked = record
    assert pass_bench.main(["intro", "--runs", "r2, r3"]) == 0
    out, kept = capsys.readouterr().out, _kept(writes)
    assert "room 1, 5 min: left early yes" in out and "room 2, 45 min: left early no" in out and "ferry" not in out
    assert "Lighthouses" not in asked[0] and "Lighthouses" in asked[1]
    assert kept["rooms"][0]["wrote"]["intro"] == PLAN["intro"] and kept["rooms"][0]["wrote"]["lead"] == "Rowan baked for gulls."
    # Nothing a bench writes is kept as an episode, so it takes the ways into the close in turn itself.
    assert [r["wrote"]["way_in"] for r in kept["rooms"]] == list(closing_words.WAYS_IN)[:2]
    assert out.count("times asked 1") == 2 and out.count("left out at first 0, left out in the end 0") == 2
    assert kept["rooms"][0]["wrote"]["outro"] == closing_words.whole(CLOSE), "as she reads it out"


def test_what_was_left_out_is_counted_and_the_first_answer_kept(record, capsys, monkeypatch):
    writes, _asked = record
    monkeypatch.setitem(PLAN, "outro", {"opening": "They fed the gulls."})
    monkeypatch.setattr(claims_to_check, "find", lambda *_a: [{"claim": "seawater cured a cough", "at": "01:10", "kind": "health"}])
    monkeypatch.setattr(claims_to_check, "ours", lambda *_a: [])
    assert pass_bench.main(["intro", "--rooms", "3"]) == 0
    out, kept = capsys.readouterr().out, _kept(writes)
    # No name, no thank-you, no invitation, asked for twice more; the last two are put in.
    assert out.count("times asked 3") == 3 and out.count("left out at first 3, left out in the end 1") == 3
    first, last = kept["rooms"][0]["first"][0]["outro"], kept["rooms"][0]["wrote"]["outro"]
    assert first == f"They fed the gulls. {closing_words.SIGN_OFF}" and closing_words.INVITATION in last
    assert "the listener" not in [r["wrote"]["way_in"] for r in kept["rooms"]], "an hour with a health claim gives no tip"


def test_what_an_earlier_bench_wrote_is_read_against_the_talk(record, capsys, monkeypatch):
    from true_to_the_talk import Talk
    writes, _asked = record
    assert pass_bench.main(["intro", "--runs", "r2, r3", "--label", "c 1"]) == 0
    ((_table, row),) = writes
    writes.clear()
    looked, rooms = [], common.sb_select

    def select(table, query):
        if table != "producer_runs":
            return rooms(table, query)
        looked.append(query)
        return [row] if "%22label%22%3A%20%22c%201%22" in query else []
    monkeypatch.setattr(common, "sb_select", select)
    read = []
    monkeypatch.setattr(Talk, "not_said", lambda self, ours: read.append((ours, self.transcript)) or (
        [{"claim": "x"}] if len(read) == 1 else None))
    capsys.readouterr()
    assert pass_bench.main(["facts", "--of", "c 1", "--label", "f1"]) == 0
    out, kept = capsys.readouterr().out, _kept(writes)
    assert [r["run"] for r in kept["rooms"]] == ["r2", "r3"]
    assert "not what was said 1" in out and "not what was said not read" in out, "a room that was not read has not passed"
    assert set(read[0][0]) == {"lead", "intro", "outro"} and read[0][1] == TALK, "what she says, not the plan's own notes"
    assert pass_bench.main(["facts", "--of", "c2"]) == 1 and len(looked) == 2
    writes.clear()
    assert pass_bench.main(["facts", "--of", "c 1", "--runs", "r3"]) == 0
    assert [r["run"] for r in _kept(writes)["rooms"]] == ["r3"], "one room of it can be read again"


def test_what_the_second_reader_names_is_kept_to_be_read(record, capsys, monkeypatch):
    from true_to_the_talk import Talk
    writes, asked = record
    real = Talk._ask
    monkeypatch.setattr(Talk, "_ask", lambda self, lines: {s: {"claim": s, "fault": "a month", "tape": ""}
                                                           for s in lines if s == "Rowan baked for gulls."})
    named = Talk._ask
    assert pass_bench.main(["intro", "--runs", "r3"]) == 0
    out, kept = capsys.readouterr().out, _kept(writes)
    assert "named as not what was said 1" in out and "gulls" not in out
    assert kept["rooms"][0]["named"][0]["claim"] == "Rowan baked for gulls." and "a month" in asked[1]
    assert Talk._ask is named and named is not real, "the pipeline's own reader is back"


def test_a_bench_that_runs_long_keeps_what_it_has(record, capsys, monkeypatch):
    writes, _asked = record
    clock = iter((0, 1, pass_bench.ENOUGH_SEC + 1))
    monkeypatch.setattr(pass_bench.time, "monotonic", lambda: next(clock))
    assert pass_bench.main(["intro", "--rooms", "3"]) == 0
    assert "room 2 and after: not asked" in capsys.readouterr().out
    assert [r["run"] for r in _kept(writes)["rooms"]] == ["r1"]


def test_another_writer_can_be_tried(record, monkeypatch):
    import auto_edit
    asked = []
    real = auto_edit.llm
    monkeypatch.setattr(auto_edit, "llm", lambda prompt, **kw: asked.append(kw) or real(prompt, **kw))
    assert pass_bench.main(["intro", "--rooms", "1", "--model", "grok-4.7"]) == 0
    assert pass_bench.main(["intro", "--rooms", "1"]) == 0
    assert asked[0]["model"] == "grok-4.7" and asked[0]["max_tokens"] == 2 * asked[1]["max_tokens"], "it thinks on the same budget"
    assert "model" not in asked[1], "the next run has the pass as it is"


def test_a_room_that_fails_says_so_and_costs_nobody_the_rest(record, capsys, monkeypatch):
    import auto_edit
    real = auto_edit.plan
    monkeypatch.setattr(auto_edit, "plan", lambda ctx, **_kw: real(ctx) if ctx["run"]["id"] == "r1" else (_ for _ in ()).throw(
        ValueError("Rowan said something")))
    assert pass_bench.main(["intro", "--rooms", "2"]) == 0
    out = capsys.readouterr().out
    assert "room 2, 5 min: not asked (ValueError)" in out and "Rowan" not in out
    monkeypatch.setattr(auto_edit, "plan", lambda _ctx, **_kw: (_ for _ in ()).throw(SystemExit("no")))
    assert pass_bench.main(["intro", "--rooms", "2"]) == 1


def test_the_workflow_runs_it_beside_the_other_benches():
    text = (ROOT / ".github" / "workflows" / "nerra_voices_rehearsal.yml").read_text(encoding="utf-8")
    doc = yaml.safe_load(text)
    on = doc.get(True) or doc["on"]
    assert "pass_bench" in on["workflow_dispatch"]["inputs"]["tier"]["options"]
    job = doc["jobs"]["line_bench"]
    assert "inputs.tier == 'pass_bench'" in job["if"] and "inputs.tier != 'pass_bench'" in doc["jobs"]["rehearse"]["if"]
    assert "inputs.tier == 'pass_bench'" in doc["concurrency"]["group"]
    (step,) = [s for s in job["steps"] if "pass_bench.py" in str(s.get("run"))]
    assert "pipefail" in step["run"] and "upload" not in json.dumps(job)


def test_a_bench_that_is_stopped_has_kept_the_rooms_it_read(record, monkeypatch):
    """Two rooms' worth of writing and reading were lost when a job reached its
    limit with everything still in memory."""
    writes, _asked = record
    clips = pass_bench.PASSES["clips"]

    def stopped(ctx, n):
        if n == 3:
            raise KeyboardInterrupt
        return clips(ctx, n)
    monkeypatch.setitem(pass_bench.PASSES, "clips", stopped)
    with pytest.raises(KeyboardInterrupt):
        pass_bench.main(["clips", "--rooms", "3", "--label", "c9"])
    assert [r["run"] for r in _kept(writes)["rooms"]] == ["r1", "r2"]


def test_the_job_outlives_the_last_room_it_may_start():
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "nerra_voices_rehearsal.yml").read_text(encoding="utf-8"))["jobs"]
    assert jobs["line_bench"]["timeout-minutes"] * 60 - pass_bench.ENOUGH_SEC >= 40 * 60, "a room of copy takes half an hour"
