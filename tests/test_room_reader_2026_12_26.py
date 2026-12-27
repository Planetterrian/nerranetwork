"""One reader for every interview, question by question (Dec 26 2026).

A grade is one opinion of a whole hour and its basis had moved twice, so it
could not say whether a change had worked. The reader marks every question
and the numbers are counted in code. These tests hold the counting, the
refusal of a half reading, and that a reading can never cost an episode.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
V = ROOT / "pipelines" / "voices"
sys.path.insert(0, str(V))

import craft  # noqa: E402
import room_reader as rr  # noqa: E402

PROMPT = (V / "prompts" / "room_reader.txt").read_text(encoding="utf-8")


def an_hour(questions: int = 12) -> str:
    """An invented interview: the opening, ``questions`` exchanges, the close."""
    rows = ["[00:00] Mira: Hello Ada, how are you today?", "[00:04] Ada: Very well, thank you."]
    for n in range(questions):
        rows.append(f"[{n + 1:02d}:00] Mira: What happened on day {n} of the build?")
        rows.append(f"[{n + 1:02d}:10] Ada: On day {n} we took the engine out and found the crack behind it, "
                    "and my brother sat down on the floor and would not speak to me for an hour.")
    rows.append(f"[{questions + 2:02d}:00] Mira: Is there a book you'd recommend, and why?")
    rows.append(f"[{questions + 2:02d}:10] Ada: The one my father gave me.")
    return "\n".join(rows)


def reply(count: int, mark=("best", "full", ""), **over) -> str:
    body = {"q": [[n, *mark] for n in range(1, count + 1)], "stayed": [], "missed": [], "best": [1], "off": 0,
            "learned": {"who": 1, "story": 2, "why": 1, "challenge": 0, "use": 1}, "overall": 6,
            "habit": "asks the same thing twice", "keep": "follows the concrete detail"}
    body.update(over)
    return json.dumps(body)


class TestWhatTheReaderIsGiven:
    def test_only_the_conversation_proper_is_numbered(self):
        text, asked = rr.numbered(an_hour(8))
        tags = re.findall(r"^Q(\d+) Mira:", text, re.M)
        assert [int(t) for t in tags] == list(range(1, len(asked) + 1))
        assert not re.search(r"^Q\d+ .*how are you", text, re.M), "the hello is the show's own"
        assert not re.search(r"^Q\d+ .*book you'd recommend", text, re.M), "so is the closing round"

    def test_the_prompt_lists_exactly_the_marks_the_code_reads(self):
        for block, words in (("took:", rr.TOOK), ("got:", rr.GOT), ("fault:", rr.FAULTS)):
            part = PROMPT.split(f"\n{block}", 1)[1].split("\n\n", 1)[0]
            assert tuple(re.findall(r"^([a-z_]+): ", part, re.M)) == tuple(words), block
        for key in rr.LEARNED:
            assert re.search(rf"\b{key}:", PROMPT), key
        assert set(rr.TOOK_WORTH) == set(rr.TOOK) and set(rr.GOT_WORTH) == set(rr.GOT)

    def test_the_prompt_names_no_guest_and_no_show(self):
        assert "Mira" not in PROMPT and "Age of AI" not in PROMPT


class TestAHalfReadingIsNoReading:
    def test_a_reply_that_skips_questions_is_refused(self):
        assert rr.readings(reply(12), 12)
        assert rr.readings(reply(10), 12) is None, "ten of twelve is not the hour"

    @pytest.mark.parametrize("text", ["", "no json here", "{broken", "[1, 2]", '{"q": "none"}', '{"q": [["x"]]}'])
    def test_a_reply_that_is_not_a_reading_is_refused(self, text):
        assert rr.readings(text, 12) is None

    def test_an_unknown_mark_is_not_counted_and_an_unknown_fault_is_none(self):
        body = json.loads(reply(20))
        body["q"][0] = [1, "superb", "full", ""]
        body["q"][1] = [2, "best", "full", "boring"]
        got = rr.readings(json.dumps(body), 20)
        assert "1" not in got["marks"] and got["marks"]["2"] == ["best", "full", ""]

    def test_a_number_past_the_end_is_held_to_the_hour(self):
        got = rr.readings(reply(12, stayed=[[3, 6], [6, 3], [2, 40], "x"], missed=[[4, "a death"], [99, "x"]],
                                best=[2, 77], off=55, overall=40), 12)
        assert got["stayed"] == [[3, 6], [2, 12]], "a stretch past the end stops at the end; a backwards one is dropped"
        assert [m[0] for m in got["missed"]] == [4, 12]
        assert got["best"] == [2, 12] and got["off"] == 12 and got["overall"] == 10


class TestTheNumbersAreCounted:
    def test_an_hour_of_good_questions_scores_a_hundred(self):
        assert rr.numbers(rr.readings(reply(12), 12))["score"] == 100.0

    def test_an_hour_of_poor_ones_scores_near_nothing(self):
        n = rr.numbers(rr.readings(reply(12, ("jump", "lost", "abstract")), 12))
        assert n["score"] == 0.0 and n["fault_abstract"] == 1.0 and n["no_fault"] == 0.0

    def test_a_turn_to_a_new_subject_at_a_good_moment_is_worth_as_much_as_a_follow_up(self):
        assert rr.TOOK_WORTH["turn"] == rr.TOOK_WORTH["best"]

    def test_the_shares_add_up(self):
        body = json.loads(reply(12))
        for i, mark in enumerate((["part", "thin", "sums_up"], ["none", "blank", "small"], ["turn", "full", ""])):
            body["q"][i] = [i + 1, *mark]
        n = rr.numbers(rr.readings(json.dumps(body), 12))
        assert abs(sum(n[f"took_{k}"] for k in rr.TOOK) - 1) < 0.01
        assert abs(sum(n[f"got_{k}"] for k in rr.GOT) - 1) < 0.01
        assert n["learned"] == 5 and n["questions"] == 12

    def test_a_pool_counts_every_question_once(self):
        a, b = rr.readings(reply(12), 12), rr.readings(reply(6, ("none", "thin", "again")), 6)
        both = rr.pooled([a, b])
        assert both["questions"] == 18 and both["overall"] == 6
        assert both["fault_again"] == round(6 / 18, 3)


class TestAReadingNeverCostsAnEpisode:
    def test_a_short_room_is_not_read(self):
        assert rr.read_room(an_hour(3), lambda m: pytest.fail("nothing to read")) is None

    def test_one_bad_reply_is_asked_for_again(self):
        _text, asked = rr.numbered(an_hour(12))
        answers = iter(["not a reading", reply(len(asked))])
        got = rr.read_room(an_hour(12), lambda m: next(answers))
        assert got["version"] == rr.VERSION and got["numbers"]["questions"] == len(asked)

    def test_no_key_no_reading_no_error(self, monkeypatch):
        monkeypatch.delenv("GROK_API_KEY", raising=False)
        monkeypatch.delenv("XAI_API_KEY", raising=False)
        assert rr.read_new_room("i-1", an_hour(12)) is None

    def test_the_numbers_go_beside_the_notes_already_there(self, monkeypatch):
        import common
        saved = {}
        monkeypatch.setattr(common, "sb_select", lambda *a, **k: [{"interview_id": "i-1", "notes": {"speakers": True}}])
        monkeypatch.setattr(common, "sb_update", lambda t, q, row: saved.update({"table": t, "query": q, **row}))
        _text, asked = rr.numbered(an_hour(12))
        reading = rr.read_room(an_hour(12), lambda m: reply(len(asked)))
        assert rr.keep("i-1", reading) is True
        assert saved["table"] == "episode_metrics" and "i-1" in saved["query"]
        assert saved["notes"]["speakers"] is True, "the other notes stay"
        assert saved["notes"]["reader"]["score"] == 100.0 and saved["notes"]["reader"]["version"] == rr.VERSION

    def test_a_room_with_no_measurements_row_is_left_alone(self, monkeypatch):
        import common
        monkeypatch.setattr(common, "sb_select", lambda *a, **k: [])
        monkeypatch.setattr(common, "sb_update", lambda *a, **k: pytest.fail("nothing to write beside"))
        _text, asked = rr.numbered(an_hour(12))
        assert rr.keep("i-1", rr.read_room(an_hour(12), lambda m: reply(len(asked)))) is False


class TestEveryNewInterviewIsRead:
    SRC = (V / "post_interview.py").read_text(encoding="utf-8")

    def test_it_is_read_after_its_measurements_are_saved(self):
        at = self.SRC.index("read_new_room(")
        assert self.SRC.index("save_metrics(") < at, "the reading is kept on the measurements row"

    def test_a_hello_or_a_closing_session_is_never_marked_as_an_interview(self):
        after = self.SRC[self.SRC.index("\n        if not closing_session:\n") + 1:]
        block = after[:after.index("\n\n")]
        assert "read_new_room(" in block and "claims_to_check.keep(" in block

    def test_a_grading_call_that_fails_does_not_cost_the_reading(self):
        assert self.SRC.index('logger.exception("Retrospective failed (non-fatal)")') < self.SRC.index("read_new_room(")

    def test_the_log_carries_numbers_only(self):
        import inspect
        src = inspect.getsource(rr.read_new_room)
        assert 'json.dumps(reading["numbers"])' in src
        assert "missed" not in src and "habit" not in src, "Actions logs are public"


class TestWhereTheEpisodeCouldLoseAMinute:
    """An edit today leaves out false starts and passed questions, and nothing
    for being dull. The reader knows where the hour gave least; what goes is
    still the operator's decision, so the email says where to listen."""

    def reading(self, marks):
        tape = an_hour(10)
        count = len(craft.exchanges(tape))
        got = rr.readings(reply(count), count)
        got["marks"].update(marks)
        return tape, got

    def test_a_blank_a_lost_guest_and_a_thin_answer_to_a_poor_question(self):
        tape, got = self.reading({"2": ["best", "blank", ""], "3": ["part", "thin", "small"], "5": ["best", "thin", ""],
                                  "7": ["jump", "lost", "abstract"]})
        at = [(e["at"], e["until"]) for e in craft.exchanges(tape)]
        assert rr.weak_stretches(tape, got) == [[at[1][0], at[2][1]], [at[6][0], at[6][1]]], (
            "neighbours are one stretch, and a thin answer to a good question is the guest's own")

    def test_an_exchange_ends_where_her_next_question_begins(self):
        rows = craft.exchanges(an_hour(10))
        assert all(a["until"] == b["at"] for a, b in zip(rows, rows[1:]))
        assert rows[-1]["until"] == 12 * 60, "the last one ends where the closing round begins"

    def test_the_email_gives_the_times_of_the_episode_it_links_to(self, monkeypatch):
        import common
        weak = [[120, 180], [300, 330], [600, 640], [700, 730]]
        monkeypatch.setattr(common, "sb_select", lambda *a, **k: [{"notes": {"reader": {"score": 60, "weak": weak}}}])
        #        two minutes of hello gone; 300 to 328 cut already; the rest as it was
        clock = [[110.0, 300.0, 20.0], [328.0, 900.0, 210.0]]
        text = rr.for_email("i-1", clock)
        assert re.findall(r"\d+:\d\d to \d+:\d\d", text) == ["00:30 to 01:30", "08:02 to 08:42", "09:42 to 10:12"]
        assert "about 2 minutes off the episode" in text

    @pytest.mark.parametrize("rows, clock", [([], [[0.0, 900.0, 0.0]]), ([{"notes": None}], [[0.0, 900.0, 0.0]]),
                                             ([{"notes": {"reader": {"weak": [[60, 90]]}}}], [])])
    def test_nothing_to_say_says_nothing(self, rows, clock, monkeypatch):
        import common
        monkeypatch.setattr(common, "sb_select", lambda *a, **k: rows)
        assert rr.for_email("i-1", clock) == "" and rr.for_email("", clock) == ""

    def test_it_is_kept_with_the_reading_and_stands_under_the_claims(self, monkeypatch):
        import common
        saved = {}
        monkeypatch.setattr(common, "sb_select", lambda *a, **k: [{"notes": {"audio": {"x": 1}}}])
        monkeypatch.setattr(common, "sb_update", lambda t, q, row: saved.update(row))
        _tape, got = self.reading({})
        assert rr.keep("i-1", {**got, "version": 1, "model": "m", "numbers": rr.numbers(got), "weak": [[60, 90]]})
        assert saved["notes"]["reader"]["weak"] == [[60, 90]] and saved["notes"]["audio"] == {"x": 1}
        src = (V / "assemble_edit.py").read_text(encoding="utf-8")
        assert src.index("+ _claims_note(interview_id, run)") < src.index("+ _tighter_note(interview_id, run)") < src.index(
            'f"<p>Nothing reaches {guest} until you approve.</p>"')

    def test_a_read_that_fails_never_costs_the_email(self, monkeypatch):
        import assemble_edit as ae
        monkeypatch.setattr(rr, "for_email", lambda *a: 1 / 0)
        assert ae._tighter_note("i-1", {}) == ""


def test_the_measures_come_from_the_module_the_bench_uses():
    assert rr.craft is craft


class TestAVoiceRehearsalIsReadLikeAnyRoom:
    """Dec 27 2026: her voice changed the lines it was handed, and nothing had
    kept what she said instead."""

    def test_its_words_are_kept_privately(self, monkeypatch):
        import common
        import rehearsal
        rows = []
        monkeypatch.setattr(common, "sb_insert", lambda table, row: rows.append((table, row)))
        monkeypatch.setenv("GITHUB_RUN_ID", "777")
        # The room's own settings are a bare `true` once it has ended.
        run = {"id": "r-1", "planned_minutes": 15,
               "grok_session_log": {"rehearsal": True, "line_writer": {"on": True, "deliver": "say"}}}
        record = rehearsal.result_record(arm="proposed", fixture={"id": "roddy"}, run=run,
                                         metrics={"overlap_events": 0}, transcript="[00:01] Mira: Hello.")
        rehearsal.keep_room(run, record)
        table, row = rows[0]
        note = json.loads(row["notes"])
        assert (table, row["job"]) == ("producer_runs", rehearsal.ROOM_JOB)
        assert (note["label"], note["line_writer"], note["transcript"]) == ("777", "say", "[00:01] Mira: Hello.")

    def test_a_database_that_is_down_costs_nothing(self, monkeypatch):
        import common
        import rehearsal
        monkeypatch.setattr(common, "sb_insert", lambda *a: 1 / 0)
        rehearsal.keep_room({}, {"arm": "proposed"})

    def test_the_reader_finds_both_kinds_by_label(self, monkeypatch, capsys):
        import argparse
        import common
        import rehearsal
        asked = []
        note = {"label": "777", "arm": "proposed", "fixture": "roddy", "room": 1, "line_writer": "say", "transcript": an_hour()}
        monkeypatch.setattr(common, "sb_select", lambda t, q: asked.append(q) or [{"notes": json.dumps(note)}])
        monkeypatch.setattr(rr, "_read_all", lambda rooms, parallel, meter: [])
        rr._cmd_table(argparse.Namespace(label="777", parallel=1, save=False))
        assert "table_read" in asked[0] and rehearsal.ROOM_JOB in asked[0]
        assert "0 of 1 rooms" in capsys.readouterr().out


class TestTheMarksReachTheCommittedFile:
    """Dec 27 2026: a register entry may only plan its readout from a file in
    the repository, and the nightly file held neither the reader's marks nor
    the longest silence. It also read three rates one level too high, so they
    had been null since Dec 8 whatever the rooms recorded."""

    @staticmethod
    def _builder():
        import importlib.util
        spec = importlib.util.spec_from_file_location("bvm_dec27", ROOT / "scripts" / "build_voices_metrics.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    @staticmethod
    def _said(text: str, start: float) -> list:
        return [{"word": w, "start": start + n * 0.4, "end": start + n * 0.4 + 0.3} for n, w in enumerate(text.split())]

    def _measured(self) -> dict:
        """A short tape through the function post-production calls, so the
        shape of the notes is its shape and never this test's idea of it."""
        import audio_metrics
        mira, guest = [], []
        for n in range(3):
            asked = self._said("And that was hard. What did you do on the first morning?", 60.0 * n)
            mira += asked
            guest += self._said("We took the engine out and found the crack behind it all.", asked[-1]["end"] + 1.0)
        return audio_metrics.measure_audio({"mira": mira, "guest": guest}, trace=None)

    def _block(self, monkeypatch, **reader):
        monkeypatch.syspath_prepend(str(V))
        import audio_metrics
        measured = self._measured()
        row = {"interview_id": "new", **audio_metrics.columns(measured),
               "notes": {"audio": audio_metrics.notes(measured), "talk_share_basis": "words", **reader}}
        bm = self._builder()
        graded = [{"interview_id": "new", "date": "2027-01-04"}, {"interview_id": "unmeasured", "date": "2027-01-02"}]
        return bm.audio_block(bm.Reader(lambda table, query: [row]), graded), measured

    def test_the_rates_are_read_where_post_production_writes_them(self, monkeypatch):
        block, measured = self._block(monkeypatch)
        for key in ("label_open_rate", "bare_question_rate", "one_liner_rate"):
            if measured[key] is not None:
                assert block["medians"][key] == round(measured[key], 2), key
        assert block["medians"]["bare_question_rate"] is not None, "the tape must exercise at least this one"

    def test_a_room_is_one_line_with_its_marks_and_its_longest_silence(self, monkeypatch):
        numbers = rr.numbers(rr.readings(reply(12), 12))
        block, _ = self._block(monkeypatch, silences=[[1.3, 26.6], [242.0, 4.1], [1531.5, 20.5]],
                               reader={"version": 1, "model": "m", **numbers, "brief": "abc123",
                                       "habit": "words of hers", "weak": [[60, 90]]})
        [room] = block["by_room"]
        assert room["score"] == 100 and room["fault_sums_up"] == 0 and room["writer_brief"] == "abc123"
        assert room["longest_silence_sec"] == 20.5, "the join's own silence is not the room's"
        assert room["date"] == "2027-01-04"
        assert "words of hers" not in json.dumps(block), "the repository is public: numbers only"

    def test_what_nobody_measured_is_null_and_never_nought(self, monkeypatch):
        block, _ = self._block(monkeypatch)
        [room] = block["by_room"]
        assert room["score"] is None and room["writer_brief"] is None and room["fault_sums_up"] is None
        assert room["longest_silence_sec"] is None
        assert self._block(monkeypatch, silences=[])[0]["by_room"][0]["longest_silence_sec"] == 0

    def test_the_review_agent_is_shown_them(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("snap_dec27", ROOT / "scripts" / "review_snapshot.py")
        snap = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(snap)
        room = {"date": "2027-01-04", "score": 71.4, "fault_sums_up": 0.1, "longest_silence_sec": 5.3, "writer_brief": "abc"}
        text = "\n".join(snap._craft_lines_from_file({"grades": [], "audio": {"by_room": [room, {"score": None}]}}))
        assert "2027-01-04 room reader 71 of 100 · 10% of questions sum the guest up first" in text
        assert "longest silence 5 s · with the line writer" in text
