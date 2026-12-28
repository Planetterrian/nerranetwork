"""The weekly exam (Dec 26 2026, operator-directed): a change to how Mira's
next question is written is tried on past interviews before a guest hears it.

About a hundred lessons went through her prompt in three months and nothing
measured moved, because no lesson was ever tested. pipelines/voices/writer_exam.py.
"""

import json
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
V = ROOT / "pipelines" / "voices"
sys.path.insert(0, str(V))

import line_bench as bench  # noqa: E402
import writer_exam as ex  # noqa: E402

BRIEF = (V / "prompts" / "line_writer.txt").read_text(encoding="utf-8")
OLD = "Common words, under twenty-five of them, one idea, nothing folded inside."
NEW = "Short common words, one idea, nothing folded inside."


def edit(old=OLD, new=NEW):
    return [{"old": old, "new": new}]


class TestTheBriefItLooksAfter:
    def test_it_stands_inside_its_own_rules(self):
        assert len(BRIEF.split()) <= ex.MAX_WORDS
        assert ex.faults_in_edit(BRIEF, edit(), {}) == []

    def test_the_names_the_code_reads_are_the_ones_the_exam_protects(self):
        const = bench.node([{"op": "const"}])[0]
        assert list(ex.MOVES) == const["moves"]
        assert set(ex.FRONTS) == set(const["fronts"]) - {"answer"}


class TestWhatAChangeMayNotDo:
    @pytest.mark.parametrize("edits,fault", [
        ([], "there is no change"),
        ([{"old": "words that are not in it", "new": "x"}], "does not stand in the instructions exactly once"),
        ([{"old": "the", "new": "a"}], "does not stand in the instructions exactly once"),
        ([{"old": OLD, "new": NEW}] * 4, "more than three passages"),
        (edit(new=OLD), "nothing changes"),
        (edit(new=OLD + " and more" * 90), "1500 is the most"),
        ([{"old": "{{guest_line}}", "new": "The guest."}], "double braces"),
        ([{"old": '"ask": "the question"}', "new": '"question": "the question"}'}], "the reply format changed"),
        ([{"old": "gap: two things", "new": "tension: two things"}], "these names are gone: gap"),
        (edit(new='Ask it the way a friend would: "what happened then?"'), "it quotes a line"),
    ])
    def test_the_rules(self, edits, fault):
        assert any(fault in f for f in ex.faults_in_edit(BRIEF, edits, {}))

    def test_nothing_one_guest_said_reaches_a_pull_request(self):
        rooms = [{"transcript": "Guest: my sister ran the bakery and the oven failed", "interview": {}}]
        rooms += [{"transcript": "Guest: the failure taught us patience", "interview": {}} for _ in range(6)]
        rooms[1]["interview"] = {"guest_applications": {"name": "Ada Quill", "organization": "Quill Patience"}}
        spoken = ex.spoken_in(rooms)
        fault = ex.faults_in_edit(BRIEF, edit(new="Ask about the bakery, or a failure, as Quill would."), spoken)
        assert any("bakery" in f and "quill" in f for f in fault) and not any("failure" in f for f in fault)
        # a word nobody said is not anybody's, and a firm's name stays private however common the word
        assert ex.faults_in_edit(BRIEF, edit(new="Short plain syllables, one idea."), spoken) == []
        assert spoken["patience"] <= ex.PRIVATE_ROOMS_MAX


class TestTheProposal:
    def reply(self, **over):
        return json.dumps({"cause": "a private story", "explains": 9, "idea": "shorter words", "edits": edit(), **over})

    def test_a_change_that_breaks_a_rule_goes_back_once_with_the_reason(self):
        sent = []
        replies = [self.reply(edits=edit(new='Say "tell me more" instead.')), self.reply()]
        got = ex.propose(BRIEF, "packet", "", "", "Nothing yet.", {}, lambda m: sent.append(m) or replies[len(sent) - 1])
        assert got["edits"] == edit() and got["idea"] == "shorter words"
        assert "it quotes a line" in sent[1][-1]["content"]

    def test_a_second_bad_change_is_no_change(self):
        got = ex.propose(BRIEF, "p", "", "", "", {}, lambda m: self.reply(edits=edit(new='"No"')))
        assert got["edits"] == [] and got["faults"]

    def test_nothing_in_common_is_an_answer(self):
        calls = []
        got = ex.propose(BRIEF, "p", "", "", "", {}, lambda m: calls.append(1) or '{"edits": []}')
        assert got["edits"] == [] and len(calls) == 1
        assert ex.propose(BRIEF, "p", "", "", "", {}, lambda m: "not json")["edits"] == []

    def test_a_title_with_something_private_in_it_is_replaced(self):
        got = ex.propose(BRIEF, "p", "", "", "", {"bakery": 1}, lambda m: self.reply(idea="ask about the bakery"))
        assert got["edits"] and "bakery" not in got["idea"]

    def test_it_is_told_what_was_tried(self):
        note = ex.tried_note([{"edits": edit(), "idea": "shorter", "passed": False, "standing": {"won": 30, "decided": 70}},
                              {"edits": [], "idea": ""}])
        assert "did not win (30 of 70 comparisons): shorter" in note and NEW in note
        text = (V / "prompts" / "writer_exam.txt").read_text(encoding="utf-8")
        assert set(re.findall(r"\{\{(\w+)\}\}", text)) == {"host_name", "words", "max_words"}

    def test_the_packet_leads_with_what_both_readers_marked_down(self):
        def moment(j, listener, words):
            return {"answer": "We froze all winter.", "aired": "Who paid?", "arms": {"writer": {
                "line": words, "move": "how", "judge": {"verdict": j, "why": "w", "faults": ["too_small"]},
                "listener": {"verdict": listener, "why": "w"}}}}
        text = ex.study_packet([moment("line", "line", "won it"), moment("aired", "line", "lost one"), moment("aired", "aired", "lost both")])
        assert text.index("lost both") < text.index("lost one") < text.index("won it")
        assert "LINES THAT LOST (2 of 3" in text and "too_small" in text


def moments_with(judge, listener):
    """Moments whose verdicts are these: 'line' is the change, 'aired' the brief as it is."""
    return [{"arms": {ex.CANDIDATE: {"judge@writer": {"verdict": a}, "listener@writer": {"verdict": b}}}}
            for a, b in zip(judge, listener)]


class TestWhatAWinIs:
    def st(self, won, lost, lwon=None, llost=None):
        lwon, llost = won if lwon is None else lwon, lost if llost is None else llost
        n = max(won + lost, lwon + llost)
        j = ["line"] * won + ["aired"] * lost
        k = ["line"] * lwon + ["aired"] * llost
        return ex.standing(moments_with(j + ["same"] * (n - len(j)), k + ["same"] * (n - len(k))))

    def test_both_readers_are_counted_and_ties_left_out(self):
        st = ex.standing(moments_with(["line", "same", "aired"], ["line", "line", "aired"]))
        assert (st["won"], st["decided"], st["judge"], st["listener"]) == (3, 5, [1, 2], [2, 3])

    def test_a_clear_preference_passes_but_never_on_one_look(self):
        st = self.st(52, 28)
        assert ex.decide(st, 0) == "go on" and ex.decide(st, 1) == "pass"

    def test_one_reader_against_it_is_not_a_win(self):
        assert ex.decide(self.st(70, 10, 38, 42), 1) != "pass"
        assert ex.decide(self.st(100, 20, 58, 62), 2) == "stop"

    def test_a_losing_change_stops_early(self):
        assert ex.decide(self.st(18, 22), 0) == "stop"
        assert ex.decide(self.st(41, 39), 1) == "stop"
        assert ex.decide(self.st(62, 58), 2) == "stop"

    def test_the_exam_stops_looking_when_it_knows(self, monkeypatch, capsys):
        monkeypatch.setattr(bench, "write_lines", lambda ms, arm, *a, **k: [m["arms"].__setitem__(arm, {"line": "q?"}) for m in ms])
        winner = {"v": "aired"}
        monkeypatch.setattr(bench, "judge_pairs", lambda ms, arm, *a, who="", against="", **k: [
            m["arms"][arm].__setitem__(f"{who}@{against}", {"verdict": winner["v"]}) for m in ms])
        ms = [{"answer": "a"} for _ in range(120)]
        st, verdict, used = ex.sit([dict(m) for m in ms], "a", "b", "k", None, 1, 2)
        assert verdict == "stop" and len(used) == ex.LOOKS[0]
        winner["v"] = "line"
        st, verdict, used = ex.sit([dict(m) for m in ms], "a", "b", "k", None, 1, 2)
        assert verdict == "pass" and len(used) == ex.LOOKS[1] and st["share"] == 1.0


@pytest.fixture
def week(monkeypatch, tmp_path):
    """A week with a new interview, every model and database call faked."""
    brief = tmp_path / "line_writer.txt"
    brief.write_text(BRIEF, encoding="utf-8")
    kept, calls = [], []
    rooms = [{"run": {"id": f"r{n:02d}", "interview_id": f"i{n}", "created_at": f"2026-12-{n:02d}T00:00:00Z"},
              "transcript": "Guest: hello there", "interview": {}, "brief": {}} for n in range(1, 21)]
    monkeypatch.setattr(ex, "BRIEF_PATH", brief)
    monkeypatch.setattr(ex, "_keep", lambda note, cost: kept.append(note))
    monkeypatch.setattr(ex, "tried", lambda: list(kept))
    monkeypatch.setattr(ex, "readings_note", lambda rooms: "")
    monkeypatch.setattr("learning.recent_guest_experience", lambda n=5: "")
    monkeypatch.setattr(bench, "load_rooms", lambda: rooms)
    seen = {}

    def pick(rs, total, seed):
        seen.setdefault("picks", []).append([r["run"]["id"] for r in rs])
        return [{"answer": "a b c", "aired": "Who?", "room": rs[0], "run": rs[0]["run"]["id"]} for _ in range(total)]
    monkeypatch.setattr(bench, "pick_moments", pick)
    monkeypatch.setattr(bench, "write_lines", lambda ms, arm, *a, **k: [m["arms"].__setitem__(arm, {"line": "What then?"}) for m in ms])
    verdict = {"v": "line"}
    monkeypatch.setattr(bench, "judge_pairs", lambda ms, arm, *a, who="", against="", **k: [
        m["arms"][arm].__setitem__(f"{who}@{against}" if against else who, {"verdict": verdict["v"], "why": "", "faults": []}) for m in ms])
    monkeypatch.setattr(bench, "chat", lambda *a, **k: calls.append(1) or (json.dumps(
        {"idea": "shorter words", "cause": "their private story", "edits": edit()}), 1.0))
    monkeypatch.setenv("GROK_API_KEY", "k")
    out = tmp_path / "gh.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    return {"brief": brief, "kept": kept, "calls": calls, "seen": seen, "verdict": verdict, "out": out, "tmp": tmp_path}


class TestAWeek:
    def test_a_win_is_written_kept_and_handed_on(self, week, capsys):
        out = week["tmp"] / "exam.json"
        assert ex.main(["run", "--apply", "--out", str(out)]) == 0
        assert NEW in week["brief"].read_text(encoding="utf-8")
        note = week["kept"][0]
        assert note["passed"] and note["through"].startswith("2026-12-20") and note["candidate"] != note["brief"]
        assert week["out"].read_text().strip().endswith("candidate=" + note["candidate"]) and "passed=true" in week["out"].read_text()
        public = json.loads(out.read_text())
        assert "cause" not in public and "private" not in json.dumps(public)
        assert "private" not in capsys.readouterr().out

    def test_the_exam_is_sat_on_interviews_the_proposal_never_saw(self, week):
        ex.main(["run"])
        study, exam = week["seen"]["picks"]
        assert len(study) == ex.STUDY_ROOMS and not set(study) & set(exam) and "r20" in study

    def test_a_loss_changes_nothing_and_is_remembered(self, week):
        week["verdict"]["v"] = "aired"
        ex.main(["run", "--apply"])
        assert week["brief"].read_text(encoding="utf-8") == BRIEF
        assert week["kept"][0]["passed"] is False and "passed=true" not in week["out"].read_text()

    def test_no_new_interview_costs_nothing(self, week, capsys):
        ex.main(["run"])
        before = len(week["calls"])
        ex.main(["run"])
        assert len(week["calls"]) == before and "No interview since the last exam" in capsys.readouterr().out
        ex.main(["run", "--force"])
        assert len(week["calls"]) > before


class TestAWeekWithoutAnswers:
    """Dec 28 2026: the account refused every call for a day. An exam caught
    halfway would have been kept as an idea that "did not win (0 of 0
    comparisons)", and an idea on record is never tried again."""

    def nothing_kept(self, week, capsys, args=("run", "--apply")):
        assert ex.main(list(args)) == 1
        assert week["kept"] == [] and week["brief"].read_text(encoding="utf-8") == BRIEF
        assert "passed=true" not in week["out"].read_text()
        assert "Nothing is kept" in capsys.readouterr().out

    def test_a_study_nobody_answered_is_not_a_study(self, week, monkeypatch, capsys):
        monkeypatch.setattr(bench, "write_lines", lambda ms, arm, *a, **k: [
            m["arms"].__setitem__(arm, {"line": "", "failed": True}) for m in ms])
        self.nothing_kept(week, capsys)
        assert week["calls"] == []            # and the examiner is not asked about it

    def test_readers_who_stop_answering_during_the_exam_end_it(self, week, monkeypatch, capsys):
        read = bench.judge_pairs
        monkeypatch.setattr(bench, "judge_pairs", lambda ms, arm, *a, who="", against="", **k: (
            [m["arms"][arm].__setitem__(f"{who}@{against}", None) for m in ms] if against and who == "listener"
            else read(ms, arm, *a, who=who, against=against, **k)))
        self.nothing_kept(week, capsys)

    def test_an_examiner_who_says_nothing_is_not_a_week_without_ideas(self, week, monkeypatch, capsys):
        monkeypatch.setattr(bench, "chat", lambda *a, **k: ("", 1.0))
        self.nothing_kept(week, capsys)

    def test_a_few_lost_calls_and_every_refused_line_are_an_exam(self):
        def moment(n):
            writer = {"line": "", "failed": True} if n < 4 else {"line": ""} if n < 30 else {"line": "What then?"}
            got = {"line": "Who paid?", "judge@writer": {"verdict": "line"}, "listener@writer": {"verdict": "same"}}
            return {"arms": {"writer": writer, ex.CANDIDATE: got}}
        ms = [moment(n) for n in range(40)]
        ex.check_answered(ms, ex.CANDIDATE, "writer")
        for m in ms[30:33]:
            m["arms"][ex.CANDIDATE]["judge@writer"] = m["arms"][ex.CANDIDATE]["listener@writer"] = None
        with pytest.raises(ex.Unanswered, match="6 of 20 verdicts"):
            ex.check_answered(ms, ex.CANDIDATE, "writer")

    def test_the_bench_says_which_lines_were_never_answered(self, monkeypatch):
        monkeypatch.setattr(bench, "writer_brief", lambda room, template="": "brief")
        monkeypatch.setattr(bench, "node", lambda jobs: [{"line": j["text"]} if j["op"] == "line" else [] for j in jobs])
        said = iter(["What then?", "", None])

        def chat(*a, **k):
            text = next(said)
            if text is None:
                raise RuntimeError("HTTP 403")
            return text, 1.0
        monkeypatch.setattr(bench, "chat", chat)
        ms = [{"run": "r", "room": {}, "said": [], "asked": [], "answer": "a", "state": {}, "arms": {}} for _ in range(3)]
        bench.write_lines(ms, "writer", "k", bench.Meter(), "m", "none", "", 0.6, 1)
        assert [m["arms"]["writer"]["line"] for m in ms] == ["What then?", "", ""]
        assert [m["arms"]["writer"].get("failed", False) for m in ms] == [False, False, True]


class TestThePullRequest:
    EXAM = {"idea": "shorter words", "edits": edit(), "words": 1400, "cost_usd": 2.5,
            "standing": {"moments": 80, "won": 100, "decided": 160, "judge": [52, 80], "listener": [48, 80]}}

    def test_it_says_what_was_tested_and_what_is_left_to_do(self):
        body = ex.pr_body(self.EXAM, "| room | q |")
        assert "100 of 160 comparisons" in body and "Whole practice hours" in body
        assert OLD in body and NEW in body and "voice rehearsal" in body and "—" not in body.replace("Nerra Voices — rehearsal", "")

    def test_it_can_be_sat_on_a_branch_and_then_only_prints(self):
        # A change to the exam itself is tried before it is merged, and that
        # run cannot write the brief, a branch or a pull request.
        wf = yaml.safe_load((ROOT / ".github" / "workflows" / "nerra_voices_rehearsal.yml").read_text(encoding="utf-8"))
        assert "writer_exam" in wf[True]["workflow_dispatch"]["inputs"]["tier"]["options"]
        job = wf["jobs"]["line_bench"]
        assert "inputs.tier == 'writer_exam'" in job["if"] and job["permissions"] == {"contents": "read"}
        assert "inputs.tier != 'writer_exam'" in wf["jobs"]["rehearse"]["if"]      # never a voice room as well
        step = next(x for x in job["steps"] if "writer_exam.py" in x.get("run", ""))
        assert "--apply" not in step["run"] and "pr-body" not in step["run"]

    def test_the_workflow(self):
        path = ROOT / ".github" / "workflows" / "nerra_voices_weekly_exam.yml"
        wf = yaml.safe_load(path.read_text(encoding="utf-8"))
        text = path.read_text(encoding="utf-8")
        assert wf[True]["schedule"] and "workflow_dispatch" in wf[True]
        assert "writer_exam.py run --apply" in text and "steps.exam.outputs.passed == 'true'" in text
        assert "table_read.py run" in text and "room_reader.py table" in text and "writer_exam.py pr-body" in text
        # a win is on record before the practice hours run, so hours that fail
        # may not cost it its pull request
        step = next(s for s in wf["jobs"]["exam"]["steps"] if "draft pull request" in s.get("name", ""))
        assert "!cancelled()" in step["if"] and "steps.exam.outputs.passed == 'true'" in step["if"]
        assert "not read" in ex.hours_table({}, {})
        # nothing is ever pushed to main or merged by it
        assert "draft=true" in text and "refs/heads/main" not in text and "merge" not in re.sub(r"(?m)^\s*#.*$", "", text).lower()


class TestALongThink:
    """The first real run (Dec 26 2026) waited five minutes on a call that
    sends nothing until it is done, lost it, and its step still went green."""

    CHUNKS = [b": keep-alive", b"", b'data: {"choices":[{"delta":{"content":"{\\"edits\\""}}]}',
              b'data: {"choices":[{"delta":{}}]}', b'data: {"choices":[{"delta":{"content":": []}"}}]}',
              b'data: {"choices":[],"usage":{"prompt_tokens":10,"completion_tokens":4}}', b"data: [DONE]", b"data: never read"]

    def test_a_streamed_answer_is_put_back_together(self):
        got = bench.read_stream(self.CHUNKS, bench.time.monotonic() + 60)
        assert got["choices"][0]["message"]["content"] == '{"edits": []}' and got["usage"]["prompt_tokens"] == 10

    def test_a_stream_that_only_says_it_is_there_still_ends(self):
        with pytest.raises(ex.requests.exceptions.Timeout):
            bench.read_stream([b": keep-alive"] * 3, bench.time.monotonic() - 1)
        with pytest.raises(ex.requests.exceptions.ConnectionError):
            bench.read_stream([b'data: {"error": {"message": "at capacity"}}'], bench.time.monotonic() + 60)

    def test_the_examiner_is_streamed_and_asked_twice(self, monkeypatch):
        calls = []

        def chat(key, model, messages, **kw):
            calls.append(kw)
            if len(calls) == 1:
                raise ex.requests.exceptions.ReadTimeout("gone quiet")
            return "an answer", 1.0
        monkeypatch.setattr(bench, "chat", chat)
        assert ex.ask_examiner("k", [], bench.Meter()) == "an answer"
        assert len(calls) == 2 and all(c["stream"] and c["timeout"] > 600 for c in calls)

    def test_a_connection_lost_twice_is_an_error_and_not_a_quiet_week(self, monkeypatch):
        def chat(*a, **k):
            raise ex.requests.exceptions.ConnectionError("reset")
        monkeypatch.setattr(bench, "chat", chat)
        with pytest.raises(ex.requests.exceptions.ConnectionError):
            ex.ask_examiner("k", [], bench.Meter())

    @pytest.mark.parametrize("name", ["nerra_voices_weekly_exam", "nerra_voices_rehearsal"])
    def test_a_crash_behind_a_pipe_fails_its_step(self, name):
        wf = yaml.safe_load((ROOT / ".github" / "workflows" / f"{name}.yml").read_text(encoding="utf-8"))
        piped = [s["run"] for job in wf["jobs"].values() for s in job["steps"]
                 if re.search(r"pipelines/voices/(?:writer_exam|line_bench|question_bench|room_reader)\.py[^\n]*\|", s.get("run") or "")]
        assert piped and all("pipefail" in run for run in piped)
