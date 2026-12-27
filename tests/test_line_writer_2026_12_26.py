"""Mira's question writer, the room's memory and the line bench (Dec 26 2026).

Patrick, Dec 26: her interviews still have problems; build on what works and
improve everything that scored badly. Forty rooms read one after another
share one shape: a finished sentence about what the guest just said, then a
question one step more abstract than the answer. A text model now writes her
next line while the guest is finishing, the room checks it in code and hands
it to her, and every version is scored on real moments of past interviews
before a guest hears it. OFF for guests until a rehearsed room passes.

The rooms here run the interview scenario itself in node
(tests/fixtures/room_sim.js) with a stand-in model on the simulated clock.
"""
from __future__ import annotations

import functools
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
V = ROOT / "pipelines" / "voices"
sys.path.insert(0, str(V))
SCENARIO = ROOT / "voximplant" / "scenarios" / "age_of_ai_interview.js"
SRC = SCENARIO.read_text(encoding="utf-8")
SIM = ROOT / "tests" / "fixtures" / "room_sim.js"

import craft  # noqa: E402
import fire_interviews as fi  # noqa: E402
import line_bench as lb  # noqa: E402

WRITTEN = "What did your father say when the hull came back in pieces?"


@functools.lru_cache(maxsize=None)
def sim(name: str) -> dict:
    r = subprocess.run(["node", str(SIM), str(SCENARIO), name], capture_output=True, text=True,
                       timeout=60, cwd=ROOT)
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout)


def said(handed: dict) -> str:
    """The words the platform spoke for her, or "" when the turn was her own."""
    return handed["words"]


def traced(room: dict, kind: str) -> list:
    return [t["d"] for t in room["trace"] if t["e"] == kind]


def message(state=None, conversation=("Mira: How did it start?", "Guest: In a shed, with my father.")) -> str:
    return lb.node([{"op": "messages", "brief": "BRIEF", "said": list(conversation), "state": state or {}}])[0][1]["content"]


def line(ask, before="", move="moment", detail="", answer="We rebuilt the hull in my father's shed.",
         asked=(), state=None, front="") -> dict:
    reply = json.dumps({"detail": detail, "move": move, "front": front, "before": before, "ask": ask})
    return lb.node([{"op": "line", "text": reply, "answer": answer, "asked": list(asked), "state": state or {}}])[0]


class TestItIsOffForGuests:
    BRIEF = {"bio_research": "They build boats.", "likely_questions": [
        {"question": "How did the first one come together?", "section": "opening"},
        {"question": "Who insures it?", "section": "core"}]}
    APP = {"name": "Ada Example", "title": "Founder", "organization": "Example Boats"}

    def test_the_run_row_carries_no_writer_until_someone_says_so(self, monkeypatch):
        monkeypatch.delenv("VOICES_LINE_WRITER", raising=False)
        monkeypatch.setattr(fi, "LINE_WRITER_LIVE", False)
        show = type("S", (), {"slug": "nerra_voices"})
        assert "line_writer" not in fi.room_log_seed(show, self.APP, self.BRIEF, {"id": "i1"})

    def test_a_repository_variable_turns_it_on_and_off_without_a_commit(self, monkeypatch):
        monkeypatch.setattr(fi, "LINE_WRITER_LIVE", False)
        monkeypatch.setenv("VOICES_LINE_WRITER", "1")
        assert fi.line_writer_live()
        monkeypatch.setattr(fi, "LINE_WRITER_LIVE", True)
        monkeypatch.setenv("VOICES_LINE_WRITER", "0")
        assert not fi.line_writer_live()
        monkeypatch.setenv("VOICES_LINE_WRITER", "")
        assert fi.line_writer_live()
        assert "VOICES_LINE_WRITER: ${{ vars.VOICES_LINE_WRITER }}" in (
            ROOT / ".github" / "workflows" / "nerra_voices_fire_interview.yml").read_text(encoding="utf-8")

    def test_the_switch_waits_for_a_room_that_has_the_writer(self, monkeypatch):
        """The shorter brief on a scenario without the writer would be worse
        than today's room, so merge, deploy and switch in any order."""
        from voximplant.api_clients import voximplant_client as vc
        monkeypatch.setenv("VOICES_LINE_WRITER", "1")
        show = type("S", (), {"slug": "nerra_voices"})
        interview = {"id": "i1", "show": "nerra_voices"}
        calls = []

        def account(script):
            def call(method, **kw):
                calls.append(kw)
                return {"result": [{"scenario_name": "age_of_ai_interview", "scenario_id": 7,
                                    **({"scenario_script": script} if kw.get("with_script") else {})}]}
            return call

        def broken(method, **kw):
            raise vc.VoximplantError("down")

        for call, on in ((account("function oldRoom() {}"), False), (broken, False),
                         (account(vc.without_comment_lines(SRC)), True)):
            fi.scenario_has_writer.cache_clear()
            monkeypatch.setattr(vc, "_call", call)
            assert fi.writer_in_room() is on
            assert ("line_writer" in fi.room_log_seed(show, self.APP, self.BRIEF, interview)) is on
            prompt = fi.compile_mira_prompt(interview, self.APP, self.BRIEF)
            assert (prompt == fi.compile_mira_prompt(interview, self.APP, self.BRIEF, writer=on)), on
            assert prompt != fi.compile_mira_prompt(interview, self.APP, self.BRIEF, writer=not on)
        assert len(calls) == 4                       # once a process, by name and then by id
        monkeypatch.setenv("VOICES_LINE_WRITER", "0")
        assert not fi.writer_in_room() and len(calls) == 4
        fi.scenario_has_writer.cache_clear()

    def test_the_shorter_brief_never_goes_out_without_the_writer(self, monkeypatch):
        """A run whose writer could not be put together gets the whole brief."""
        monkeypatch.setenv("VOICES_LINE_WRITER", "1")
        monkeypatch.setattr(fi, "scenario_has_writer", lambda: True)
        staged = {"id": "r1", "status": "staged", "turn_detection": fi.turn_detection()}
        interview = {"id": "i1", "application_id": "a1", "show": "nerra_voices"}
        monkeypatch.setattr(fi, "sb_select", lambda table, q: [
            dict(self.APP, id="a1") if table == "guest_applications" else self.BRIEF])
        patches = []
        monkeypatch.setattr(fi, "sb_update", lambda table, q, patch: patches.append(patch))
        assert fi.refresh_staged_prompt(staged, interview)
        monkeypatch.setattr(fi, "line_writer_seed", lambda *a, **k: 1 / 0)
        assert fi.refresh_staged_prompt(staged, interview)
        with_it, without = (p["mira_system_prompt"] for p in patches)
        assert "line_writer" in patches[0]["grok_session_log"] and "line_writer" not in patches[1]["grok_session_log"]
        app = dict(self.APP, id="a1")
        assert with_it == fi.compile_mira_prompt(interview, app, self.BRIEF, writer=True)
        assert without == fi.compile_mira_prompt(interview, app, self.BRIEF, writer=False) != with_it
        # the fire step builds them in the same order
        fire = (ROOT / "pipelines" / "voices" / "fire_interviews.py").read_text(encoding="utf-8")
        assert fire.count('compile_prompt_for(interview, app, brief, writer="line_writer" in ') == 2

    def test_the_seed_is_what_the_room_reads(self, monkeypatch):
        monkeypatch.setenv("VOICES_LINE_WRITER", "1")
        monkeypatch.setattr(fi, "scenario_has_writer", lambda: True)
        show = type("S", (), {"slug": "nerra_voices"})
        seed = fi.room_log_seed(show, self.APP, self.BRIEF, {"id": "i1", "show": "nerra_voices"})["line_writer"]
        assert seed["on"] is True and seed["model"] == "grok-4.3" and seed["effort"] == "none"
        assert seed["deliver"] == "say"          # as written; her own voice said 6 of 30 (rehearsed Dec 27)
        assert len(seed["brief"]) > 400 and "Ada Example" in seed["brief"] and "Who insures it?" in seed["producer"]["brief"]
        assert '"answered"' in seed["round_brief"] and "{{" not in seed["brief"] + seed["round_brief"]
        assert "line_writer" in fi.ROOM_LOG_SEED_KEYS   # a staged run's refresh brings it up to date

    def test_a_room_without_it_is_the_room_as_it_was(self):
        room = sim("writer_off")
        assert room["first"]["calls"] == 0 and room["summary"] is None
        assert said(room["first"]) == "" and "[ROOM, the shape of this one turn" in room["first"]["instructions"]

    def test_the_live_words_are_asked_for_only_with_the_writer(self):
        # the one place the session asks for them, inside the writer's own switch
        assert re.search(r"if \(writerCfg\(\)\.on\) \{\n[^}]*\{ transcription: \{\} \};\n"
                         r"\s+audio\.input\.transcription\.model = LIVE_WORDS_MODEL;\n\s+\}", SRC)
        assert SRC.count("= LIVE_WORDS_MODEL") == 1


class TestTheRoomAroundTheWriter:
    def test_the_line_is_ready_when_the_turn_is_hers(self):
        room = sim("writer_writes_the_turn")
        assert said(room["first"]) == WRITTEN
        assert room["first"]["calls"] == 1          # one call, started while they were falling silent
        assert room["sent"]["model"] == "grok-4.3" and room["sent"]["reasoning_effort"] == "none"
        assert "we lost a month rebuilding it in my father's shed." in room["sent"]["messages"][1]["content"]

    def test_a_room_that_waits_less_starts_writing_sooner(self):
        # 0.7 s into the pause with today's 1.8 s window, and the same share of a shorter one
        room = sim("writer_starts_with_the_window")
        assert room["quiet"] == [700, 700, 467, 389, 300]
        assert room["startedAfter"] == 467

    def test_a_pause_in_their_words_starts_the_writing_when_the_microphone_stays_open(self):
        """Twice as long as usually lies between two copies of their words in
        this room, between 0.6 and 1.4 s, and never between two copies."""
        got = sim("writer_starts_with_the_window")["pause"]
        assert [g["usual"] for g in got] == [200, 300, 500, 1000]
        assert [g["after"] for g in got] == [600, 600, 1000, 1400]
        assert [g["during"] for g in got] == [0, 0, 0, 0]

    def test_a_finished_sentence_starts_the_writing_at_once(self):
        """A copy of their words comes about every second, so a pause in them is
        only certain when the VAD's own is nearly up. If they go on, the line is
        written again on what they add."""
        got = sim("writer_starts_with_the_window")["sentence"]
        assert got["grows"] == {"during": 2, "last": 0, "asked": 2, "sentences": 2, "early": 0}
        assert got["again"]["asked"] == 1
        assert got["short"]["asked"] == 0
        assert got["spent"]["during"] == 0 and got["spent"]["early"] == 1

    def test_the_providers_cache_is_kept_warm(self):
        assert any(h.startswith("x-grok-conv-id: ") for h in sim("writer_writes_the_turn")["headers"])

    def test_a_late_line_never_holds_her_up(self):
        room = sim("writer_late")
        assert said(room["first"]) == "" and room["summary"]["late"] == 1 and room["summary"]["said"] == 0

    def test_a_line_on_its_way_is_waited_for_briefly(self):
        room = sim("writer_waits_for_a_line")
        assert said(room["first"]) == WRITTEN
        assert 0 < room["summary"]["waited_ms_median"] <= 1500
        assert "in my father's shed." in room["calls"][-1]          # written on everything they said

    def test_a_line_the_code_refuses_is_asked_for_once_more_with_the_reason(self):
        room = sim("writer_refused")
        assert said(room["first"]) == WRITTEN and room["summary"]["refused"] == 0
        assert room["summary"]["again"] == 1 and room["summary"]["faults"] == {"asked_before": 1}
        assert "turned down" not in room["calls"][0]
        assert "turned down: you have asked them that already. Write a different one." in room["calls"][1]

    def test_with_nothing_new_to_ask_the_next_prepared_question_goes(self):
        room = sim("writer_refused_twice")
        assert said(room["early"]) == "" and "you prepared is due" not in room["early"]["instructions"]
        assert said(room["spent"]) == "Who decides that a small autonomous boat is safe enough to insure?"
        assert room["plan"]["planIndex"] == 1 and room["summary"]["asked"] == 4      # never a third try

    def test_a_prepared_question_that_stands_in_brings_no_summary_with_it(self):
        # All five turns in her own words of one practice hour were the prepared question
        # with its two sentences in front, and each told the guest what they had meant.
        room, question = sim("writer_prepared_alone"), "Who decides that a small autonomous boat is safe enough to insure?"
        assert room["short"]["words"] == question and room["short"]["instructions"].endswith("in its place.\n" + question)
        # her voice is never trusted with the bare words: the platform says them, or she has the longer directions
        assert room["hand"]["words"] == "" and "the new subject is the whole of this turn" in room["hand"]["instructions"]
        for case in ("asked", "long"):       # they asked her something, or it is too long to be heard once
            text = room[case]["instructions"]
            assert room[case]["words"] == "" and "the new subject is the whole of this turn" in text
            assert "one sentence that carries something it gave you" not in text
        assert question in room["asked"]["instructions"] and "Ask this question for the ear." in room["long"]["instructions"]
        # a room without the writer is the room as it was
        assert "one sentence that carries something it gave you" in room["off"]["instructions"] and room["off"]["words"] == ""

    def test_when_the_line_is_late_an_earlier_one_for_the_same_answer_stands_in(self):
        room = sim("writer_stands_in")
        assert said(room["first"]) == WRITTEN and room["summary"]["stood_in"] == 1 and room["summary"]["late"] == 1
        # unless they have answered it since, or ended on a question to her
        for name in ("writer_stands_in_answered", "writer_stands_in_asked"):
            other = sim(name)
            assert said(other["first"]) == "" and other["summary"]["stood_in"] == 0, name

    def test_a_provider_that_is_down_costs_three_calls_and_no_question(self):
        room = sim("writer_fails")
        assert room["off"] and room["before"] == 3 and room["after"] == 3
        assert room["last"]["events"][-1] == "create"               # she still speaks

    def test_a_planned_subject_it_turns_to_counts_as_reached(self):
        room = sim("writer_next")
        assert "Who decides that a small autonomous boat is safe enough to insure?" in said(room["first"])
        assert room["plan"]["planIndex"] == 1 and any("handed 2/3" in d for d in traced(room, "plan"))
        assert "The next subject: " in room["sent"] and "safe enough to insure" in room["sent"]

    def test_whatever_outranks_a_question_of_hers_outranks_this(self):
        room = sim("writer_yields")
        assert "asked to hear your last question again" in room["repeat"]["instructions"]
        assert "GUEST NOTE" in room["steer"]["instructions"]
        assert room["held"]["state"]["holdMode"] is True and room["held"]["calls"] == room["steer"]["calls"]
        assert room["fromLine"]["mode"] == ""                       # the first line back after a hold is hers

    def test_a_question_they_talked_over_may_be_asked_again(self):
        room = sim("writer_cut")
        assert "[they talked over this and may not have heard it]" in room["sent"]
        assert said(room["second"]) == WRITTEN

    def test_the_platform_can_say_it_and_her_voice_takes_over_if_it_does_not(self):
        room = sim("writer_say")
        assert room["forced"][0]["type"] == "force_message"
        assert room["forced"][0]["content"][0]["text"] == WRITTEN
        assert room["said"] == "Mira: " + WRITTEN                   # her line is remembered without a transcript

    def test_where_the_platform_cannot_speak_nothing_depends_on_her_repeating_words(self):
        """Dec 27 2026, the first rehearsal with real voices: told that her
        whole turn was the words, and given nothing else, she said 6 of 30 and
        asked not one closing question."""
        room = sim("writer_say")
        told = room["fallback"]["instructions"]
        assert said(room["fallback"]) == "" and told.endswith("in its place.\nWhy did he stay with it all winter?")
        assert told.startswith("BRIEF: the guest builds boats.")          # her brief stays in front of it
        assert room["closing"]["instructions"].startswith("BRIEF: ") and "[ROUND 1 of 8" in room["closing"]["instructions"]
        assert "react to it first in one short" in room["closing"]["instructions"] and room["mode"] == ""

    def test_the_trace_never_carries_a_word_of_anybodys(self):
        for name in ("writer_writes_the_turn", "writer_next", "writer_round", "writer_cut"):
            for d in traced(sim(name), "writer"):
                assert "father" not in d and "hull" not in d and "boat" not in d


class TestHowTheyKnow:
    """The most serious fault of the Dec 26 room: seven things a listener could
    act on, and nobody asked how the guest knew. The room counts the questions
    since she last asked it and the writer looks for the claim."""
    DUE = "you have not asked how they know something"
    PLAIN = ["What did year two look like?", "Why the harbour?", "Who built the first hull?", "How did he take it?",
             "What changed after that?", "Why did you stay?", "What does a bad day look like?", "Who pays for it?"]

    def told(self, asks, answer="It steers itself safely through any harbour, that is just a fact.") -> str:
        said = [x for q in asks for x in ("Mira: " + q, "Guest: " + answer)]
        return lb.node([{"op": "messages", "brief": "B", "said": said, "state": {"minute": 18, "planned_min": 45}}])[0][1]["content"]

    def test_it_is_due_after_eight_questions_without_one(self):
        text = self.told(self.PLAIN)
        assert self.DUE in text and "never as if it were settled" in text and "forget this" in text
        assert self.DUE not in self.told(self.PLAIN[:7])                          # not at the start of an hour

    def test_asking_it_in_any_words_starts_the_count_again(self):
        for asked in ("How do you know it was the boat and not the weather?", "Who else has tested it?",
                      "What would change your mind about that?", "What do you say to the harbour where it didn't work?"):
            assert self.DUE not in self.told(self.PLAIN[:4] + [asked] + self.PLAIN[4:7]), asked
            assert self.DUE in self.told([asked] + self.PLAIN), asked

    def test_it_waits_for_somebody_who_is_hurt_or_has_nothing_to_say(self):
        for answer in ("My son died that winter and I stopped going down to the water.", "I don't know.", "You already asked me that."):
            assert self.DUE not in self.told(self.PLAIN, answer), answer


class TestTheySpokeToHer:
    """A guest whose whole answer is a question gets an answer, a new subject
    is said and never announced, and "I would have expected" is one opening."""

    def told(self, answer, asks=("Why the harbour?",)) -> str:
        said = [x for q in asks for x in ("Mira: " + q, "Guest: " + answer)]
        return lb.node([{"op": "messages", "brief": "B", "said": said, "state": {"minute": 18, "planned_min": 45}}])[0][1]["content"]

    def test_a_question_for_an_answer_is_answered(self):
        for answer in ("Who's Adam?", "What moment?", "From whose perspective?", "Do you want me to show my screen or talk you through it?"):
            assert "They have answered you with a question" in self.told(answer), answer
            got = line("Who is Adam in the book?", answer=answer, state={"asks_her": True})
            assert got["line"] == "" and got["faults"] == ["does_not_answer"], answer
        got = line("What does he want?", answer="Who's Adam?", move="answer", front="answer", before="Adam is the machine in your third chapter.",
                   state={"asks_her": True})
        assert got["line"] == "Adam is the machine in your third chapter. What does he want?"
        again = {"asked": ["Why did the crew stay?", "Which part of the harbour changed first?"], "state": {"asks_her": True}, "move": "answer", "front": "answer"}
        assert line("Which part of the harbour changed first?", before="I meant the old stone quay.", **again)["line"].startswith("I meant the old")
        assert line("Why did the crew stay?", before="I meant the old stone quay.", **again)["faults"] == ["asked_before"]

    def test_a_tag_a_repeat_and_a_long_answer_are_not_questions_to_her(self):
        for answer in ("They just needed to make sure it worked, right?", "It could be anything, isn't it?", "Can you repeat the question, please?",
                       "I went down there twice a week for a year, and every time I asked him the same thing: who is going to pay for all this?"):
            assert "They have answered you with a question" not in self.told(answer), answer
        for ask in ("What do people ask you first?", "What did the owner say to you?"):
            assert "They have answered you with a question" not in self.told("Who is going to pay for this?", asks=(ask,)), ask

    def test_a_new_subject_is_said_and_never_announced(self):
        for before in ("The next subject is the winter you closed the yard.", "Now the next thing you do is count the hulls.",
                       "The next thing in the log that came from your years at the harbour office.", "Let's change the subject to money."):
            got = line("What did it cost?", move="next", before=before)
            assert got["line"] == "What did it cost?" and got["faults"] == ["before_announces"], before
        for before in ("The yard closed for one winter in the third year.", "The next morning the ice was in.", "Your last boat went to a family in Hull."):
            assert line("What did it cost?", move="next", before=before)["line"].startswith(before), before

    def test_what_she_had_expected_is_one_opening(self):
        used = ["I would have expected the crew to object."]
        for before in ("I would have thought the owner paid.", "I expected the owner to pay.", "I keep thinking the owner should pay.", "I had assumed the owner paid."):
            got = line("Who paid for it?", front="own", before=before, state={"befores": used})
            assert got["line"] == "Who paid for it?" and got["faults"] == ["before_same_opening"], before
        got = line("Who paid for it?", front="own", before="I was ready to send the bill to the harbour.", state={"befores": used})
        assert got["line"].startswith("I was ready to send the bill")
        said = ["Mira: Why the harbour?", "Guest: It was free.", "Mira: " + used[0] + " Who paid?", "Guest: The owner did, in the end."]
        text = lb.node([{"op": "messages", "brief": "B", "said": said, "state": {"minute": 18, "planned_min": 45}}])[0][1]["content"]
        assert "does not say what you had expected" in text


class TestTheProducerInHerEar:
    """Good lines one at a time went round in a circle over an hour: the same
    question five ways after it had been answered. A slower model reads the
    hour while the guest talks and leaves the writer a note."""

    NOTE = {"finished": ["who pays for the visit"], "covered": [2, 9, 2], "open": ["the night the power went out"],
            "lacks": "story", "point": "", "go": 3, "door": "the partner who left", "aim": "what it cost to go on alone",
            "careful": "a claim about sleep nobody has asked them to back up"}
    STATE = {"minute": 18, "planned_min": 45, "closing_at": 38, "planned": ["How it began", "Who insures it?", "What did year two cost?"],
             "reached": [0], "next_planned": "Who insures it?", "next_index": 1, "next_due": 0, "thread_turns": 3}

    def note(self, **over):
        return lb.node([{"op": "note", "text": json.dumps({**self.NOTE, **over}), "planned": 3}])[0]

    def sent(self, note, **state) -> str:
        return lb.node([{"op": "messages", "brief": "B", "said": ["Mira: How did it start?", "Guest: In a shed."],
                         "state": {**self.STATE, **state}, "note": note}])[0][1]["content"]

    def test_it_reads_the_hour_up_to_her_last_question(self):
        said_so_far = ["Mira: How did it start?", "Guest: In a shed.", "Mira: Whose shed?", "Guest: My father's, he"]
        text = lb.node([{"op": "producer", "brief": "B", "said": said_so_far, "state": self.STATE}])[0][1]["content"]
        assert "Mira: Whose shed?" in text and "My father's" not in text      # it never waits for the answer
        assert "closing questions begin at about minute 38" in text
        assert "she has reached: 1. Still to come: 2, 3." in text

    def test_the_writer_is_told_what_is_used_up_and_the_clock_carries_the_rest(self):
        """Bench g1: shown the producer's whole view of the hour, the writer
        left the last answer for it, and lost ten moments in sixty."""
        note = self.note(careful="they asked us to keep the name of the boat out")
        assert note["covered"] == [2]                       # only subjects there are, each once
        text = self.sent(note)
        assert "Finished, not to be asked again in any words: who pays for the visit." in text
        assert "Careful: they asked us to keep the name of the boat out." in text
        told = text.split("YOUR PRODUCER'S NOTE")[1].split("WHERE THE HOUR STANDS")[0]
        assert "the night the power went out" not in told and "one thing that happened" not in told
        # where to go: the subject the producer chose, by its door, and leaving is allowed though the clock says stay
        assert "The next subject: What did year two cost?; a way in: the partner who left" in text
        assert "leave only if it holds none" in text

    def test_something_they_said_may_come_before_anything_prepared(self):
        alive = self.note(go=0, point="the price of the first boat")
        assert "nobody followed up, the night the power went out" in self.sent(alive, next_due=1)
        # while the subject is alive and there is time, the writer is not told where it could go instead
        assert "There is time to stay on this subject." in self.sent(alive) and "The next subject" not in self.sent(alive)
        # but an hour that is running behind goes to a prepared subject
        assert "Who insures it?" in self.sent(self.note(go=0), next_due=2)

    def test_what_drew_nothing_is_not_something_nobody_followed(self):
        note = self.note(go=0, open=["what the inspector told them that night", "the storm off the point"], point="")
        state = {**self.STATE, "next_due": 1, "emptied": ["What did the inspector tell you that night?"]}
        text = lb.node([{"op": "messages", "brief": "B", "said": ["Mira: How did it start?", "Guest: In a shed."],
                         "state": state, "note": note}])[0][1]["content"]
        assert "nobody followed up, the storm off the point" in text

    def test_what_nobody_followed_comes_out_when_the_last_answers_gave_nothing(self):
        note = self.note(point="the price of the first boat")
        empty = ["Mira: How did it start?", "Guest: In a shed.", "Mira: What was it like?", "Guest: I don't remember.",
                 "Mira: Who was there?", "Guest: I don't know."]
        text = lb.node([{"op": "messages", "brief": "B", "said": empty, "state": self.STATE, "note": note}])[0][1]["content"]
        assert "They said this earlier and nobody asked about it: the night the power went out" in text

    def test_a_reply_with_nothing_in_it_is_no_note(self):
        for text in ("", "no idea", "{}", '{"finished": [], "point": ""}'):
            assert lb.node([{"op": "note", "text": text, "planned": 3}])[0] is None

    def test_the_room_asks_while_they_talk_and_the_next_line_has_it(self):
        room = sim("writer_producer")
        asked = room["asked"][0]
        assert asked["body"]["model"] == "grok-4.6" and asked["body"]["reasoning_effort"] == "low"
        assert "lake" not in asked["body"]["messages"][1]["content"]              # asked before the answer was in
        assert any(h == "x-grok-conv-id: " + h.split(": ")[1] and h.endswith("-producer") for h in asked["headers"])
        assert "Finished, not to be asked again in any words: how the first boat came together." in room["sent"]
        assert "the harbour he grew up beside" in room["sent"] and "the storm off the point" not in room["sent"]
        assert said(room["first"]).startswith("There are harbours that still say no")
        assert room["plan"]["planIndex"] == 2                                     # the subject it chose, not the next in line

    def test_a_subject_is_talked_through_only_when_two_notes_running_say_so(self):
        room = sim("writer_producer")
        assert "1" not in room["plan"]["done"] and "1" in room["second"]["done"]
        assert any("without being asked" in d for d in traced(room, "plan"))
        assert room["summary"]["producer"]["used"] == 2

    def test_nothing_waits_for_it_and_its_failure_costs_nothing(self):
        room = sim("writer_producer_slow")
        assert said(room["first"]) == WRITTEN and "PRODUCER" not in room["firstSent"]
        assert "PRODUCER" in room["secondSent"]                                   # late for one line, in time for the next
        assert room["summary"]["producer"]["failed"] == 1 and room["summary"]["failed"] == 0

    def test_what_it_calls_lacking_is_what_the_code_can_say(self):
        text = (V / "prompts" / "producer_note.txt").read_text(encoding="utf-8")
        named = re.findall(r"(?m)^([a-z]+): ", text.split("YOUR NOTE")[0])
        assert named == lb.node([{"op": "const"}])[0]["lacks"]

    def test_the_run_row_carries_it_and_a_rehearsal_can_leave_it_out(self, monkeypatch):
        app = {**TestItIsOffForGuests.APP, "topics": ["Small boats", "Harbours"]}
        seed = fi.line_writer_seed({"id": "i1", "show": "nerra_voices"}, app, TestItIsOffForGuests.BRIEF)
        assert seed["producer"]["model"] == "grok-4.6" and "{{" not in seed["producer"]["brief"]
        assert "The guest asked to talk about: Small boats; Harbours." in seed["producer"]["brief"]
        assert "2. Who insures it?" in seed["producer"]["brief"]
        assert "producer" not in fi.line_writer_seed({"id": "i1", "show": "nerra_voices"}, app, TestItIsOffForGuests.BRIEF, producer=False)
        assert "producer" in (sim("writer_producer")["summary"] or {})
        assert sim("writer_writes_the_turn")["summary"]["producer"] is None


class TestTheListenerHasOnlyHeardTheConversation:
    """Benches g1 and g2: one line in ten asked about a firm, a product or an
    earlier guest that only the private notes knew, and nearly all of them lost."""
    NOTES = ("Runs NetWright, a tool for network teams. Founder of Bright Washer. Sheldon Vance, a past guest, said the "
             "edge goes to people. The edge that made millions lasted three years. Drives with FSD.")
    SAID = ["Mira: Tell me how it began.", "Guest: We run net right for network teams, down in Texas. Months of work collapse into minutes."]

    def ask(self, ask, before="", move="how", front=""):
        reply = json.dumps({"detail": "", "move": move, "front": front, "before": before, "ask": ask})
        return lb.node([{"op": "line", "text": reply, "answer": self.SAID[-1][7:], "asked": [], "said": self.SAID,
                         "state": {"known": self.NOTES + " " + " ".join(self.SAID)}}])[0]

    @pytest.mark.parametrize("ask", ["Which parts of Bright Washer ran on your memory alone?",
                                     "When you drive with FSD, which box does that sit in?"])
    def test_a_name_only_the_notes_know_is_not_asked_about(self, ask):
        got = self.ask(ask)
        assert got["line"] == "" and got["faults"] == ["not_introduced"]

    def test_a_name_they_said_is_theirs_however_the_transcript_spelled_it(self):
        assert self.ask("How did you decide which jobs to hand to NetWright?")["faults"] == []
        assert self.ask("What happened in Texas?")["faults"] == []

    def test_a_name_everybody_knows_is_allowed(self):
        assert self.ask("What would the FDA say about that?")["faults"] == []

    def test_a_new_subject_may_be_brought_in_with_a_word_on_what_it_is(self):
        got = self.ask("What did Bright Washer teach you?", before="Bright Washer is the car wash you ran before this.", move="next", front="fact")
        assert got["before"] and got["faults"] == []

    def test_a_sentence_leaning_on_an_unknown_person_is_cut_and_the_question_kept(self):
        got = self.ask("What do you tell a founder who disagrees?", before="Sheldon Vance said the edge goes to people.", move="case", front="link")
        assert got["line"] == "What do you tell a founder who disagrees?" and len(got["faults"]) == 1

    def test_nothing_is_put_in_their_mouth(self):
        got = self.ask("What rule came out of it?", before="You said the edge that made millions only lasted three years.", move="meaning", front="link")
        assert got["line"] == "What rule came out of it?" and got["faults"] == ["before_not_said"]
        kept = self.ask("What did the first one do?", before="You said months of work collapse into minutes for network teams, down in Texas.", move="gap", front="link")
        assert kept["before"] and kept["faults"] == []

    def test_the_last_answer_is_never_reported_back(self):
        got = self.ask("Who pays for that?", before="You just said months turn into minutes.", move="stakes", front="link")
        assert got["line"] == "Who pays for that?" and got["faults"] == ["before_sums_up"]

    def test_the_notes_are_private_and_the_brief_says_so(self):
        # Bench h1 (Dec 26 2026): a brief without the plan asked about unheard
        # things more often, so the plan stays and the room is the check.
        text = (V / "prompts" / "line_writer.txt").read_text(encoding="utf-8")
        assert "the listener has seen none of them" in text and "{{plan}}" in text
        app, brief = TestItIsOffForGuests.APP, TestItIsOffForGuests.BRIEF
        for compiled in (fi.compile_line_writer, fi.compile_producer):
            assert "Who insures it?" in compiled({"id": "i1", "show": "nerra_voices"}, app, brief)

    def test_the_brief_offers_only_openings_the_room_knows(self):
        text = (V / "prompts" / "line_writer.txt").read_text(encoding="utf-8")
        offered = re.search(r'"front": "([^"]+)"', text).group(1).replace(" or ", ", ").split(", ")
        known = re.search(r"const WRITER_FRONTS = (\[[^\]]+\])", SRC).group(1)
        assert sorted(offered) == sorted(json.loads(known) + ["none"])

    def test_the_room_hands_the_check_what_was_said_aloud(self):
        assert "const said = writerSaid(), back = writerAnswers(said);" in SRC
        assert "heard: writerHeard(said), befores: writerBefores(said)," in SRC
        assert "recent: back.recent, asked_again: back.asked_again, asks_her: back.asks_her }, d.state));" in SRC


class TestASentenceInFrontIsHers:
    def test_a_life_she_never_had_is_cut(self):
        got = line("What did you do then?", before="I remember my mother doing that.", move="why")
        assert got["line"] == "What did you do then?" and got["faults"] == ["before_claims_a_life"]

    def test_a_figure_from_nowhere_is_cut_and_one_they_gave_is_not(self):
        known = {"known": "They told her 40 percent of new shops close in a year."}
        assert line("Why stay open?", before="About 60 percent of shops close.", move="stakes", state=known)["before"] == ""
        assert line("Why stay open?", before="You told me 40 percent close in a year.", move="stakes", state=known)["before"]
        assert line("Why stay open?", before="One in five never reopens.", move="stakes", state=known)["faults"] == ["before_figure_unsourced"]

    def test_a_feeling_is_met_in_a_few_words_and_a_summary_is_not_a_feeling(self):
        def told(before):
            reply = json.dumps({"move": "gap", "front": "meet", "before": before, "ask": "Who did you ring first?"})
            return lb.node([{"op": "line", "text": reply, "answer": "He died on the Tuesday.", "asked": [], "state": {}}])[0]
        assert told("That's a hard week to carry alone.")["before"]
        assert not told("That's the kind of loss that changes how a person builds a company and what they ask of the people in it.")["before"]


class TestTheClosingRound:
    def test_the_fixed_question_goes_in_its_own_words_after_the_sentence(self):
        room = sim("writer_round")
        assert said(room["first"]).endswith("that you cannot prove yet?")
        assert said(room["second"]) == ("A winter with no boat at all is a long one. "
                                        "What's a book you would recommend, and in a sentence, why?")

    def test_a_question_back_is_answered_and_the_same_question_goes_again(self):
        room = sim("writer_round")
        assert said(room["askedBack"]).endswith("What's a book you would recommend, and in a sentence, why?")
        assert room["state"]["roundIndex"] == 1

    def test_praise_never_reaches_the_guest(self):
        room = sim("writer_round")
        assert said(room["third"]) == "Who's one person you think I should interview next?"
        assert room["lead"]["faults"] == {"before_praises": 1}

    def test_a_new_session_in_the_middle_of_the_close_still_owes_the_next_question(self):
        room = sim("round_handover")
        assert room["rotating"] and room["before"]["roundIndex"] == 0
        assert room["after"]["state"]["roundIndex"] == 1 and room["after"]["events"] == ["create"]
        assert room["after"]["handed"] == "What's a book you would recommend, and in a sentence, why?"
        assert room["forced"]["events"] == ["create"]              # cut off in her own sentence, she finishes it at once

    def test_a_question_talked_over_goes_again_when_they_finish(self):
        room = sim("round_question_talked_over")
        assert room["afterCut"]["handed"] == "What's a book you would recommend, and in a sentence, why?"
        assert room["afterCut"]["rehands"] == "{}"                  # it was never heard, so nothing is spent
        assert room["afterHeard"]["state"]["roundIndex"] == 2
        assert room["afterMany"]["state"]["roundIndex"] == 3        # and it never loops


class TestTheRoomRemembersWholeAnswers:
    """The room kept 400 characters of an answer. In eight rooms 89% of the
    "you have not finished" waits fell on answers it had cut itself, 28% of
    long answers were met with a second and a half of needless silence, and a
    new session was told less than half of what the guest had said."""

    def test_long_answers_are_whole_and_nobody_waits_for_them(self):
        room = sim("long_answer_remembered")
        assert room["kept"] == 16 and room["waits"] == 0
        assert room["handover"].count("and that night the lake froze.") >= 10


class TestWhatTheWriterIsTold:
    def test_the_clock_is_an_order_only_when_the_hour_is_behind(self):
        # Told "due: turn to it now", the first version left a live answer 17 times in 24.
        planned = {"next_planned": "Who insures it?", "planned_min": 45, "minute": 20, "thread_turns": 3}
        assert "There is time to stay on this subject." in message({**planned, "next_due": 0})
        may = message({**planned, "next_due": 1})
        assert "leave only if it holds none" in may and "Who insures it?" in may
        assert "The hour is behind" in message({**planned, "next_due": 2})

    def test_a_sentence_in_front_is_neither_every_time_nor_never(self):
        # Invited to bring one, the writer did on seven lines in a hundred; the room now says which lines have one.
        due = "This line has a sentence in front of its question"
        assert "This one is the question alone" in message({"lead_run": 2})
        assert "This one is the question alone" not in message({"lead_run": 1})
        assert due in message({"bare_run": 2}) and due not in message({"bare_run": 1})
        assert due in message({"bare_run": 1, "answer_words": 90})      # they talked for a while: more than a bare question
        assert "but not a fact, which you used last" in message({"bare_run": 2, "last_fronts": ["own", "fact"]})
        # A sentence that points back at what they said is no longer one of the kinds on offer.
        assert "used last" not in message({"bare_run": 2, "last_fronts": ["own", "link"]})
        assert "What they said or did, in their words or yours, is not one" in message({"bare_run": 2})

    def test_a_change_of_subject_says_first_what_the_new_one_is(self):
        # Told "the question alone" she crossed over with nothing in front, and a listener
        # could follow 35 in 100 of those lines, against 61 of the ones that said it first.
        crossing = "it has one sentence in front whatever this note says above: what the new subject is"
        assert crossing in message({"next_planned": "Who insures it?", "next_due": 1, "lead_run": 2})
        assert crossing in message({"next_planned": "Who insures it?", "next_due": 0}, ["Mira: How did it start?", "Guest: You asked that one already."])
        assert crossing not in message({"next_planned": "Who insures it?", "next_due": 0})
        assert crossing not in message({"next_due": 2})

    def test_the_habits_no_brief_can_see(self):
        talk = ["Mira: What does a good day look like?", "Guest: Quiet.", "Mira: What broke first?", "Guest: The keel.",
                "Mira: What did it cost you?", "Guest: A winter and most of what my father had put away."]
        text = message({"last_moves": ["why", "why"]}, talk)
        assert "Begin this one another way" in text and "Do not ask that now" in text
        assert "The last three all began with \u201cwhat\u201d" in text
        assert "made the same move (why)" in text
        assert "same move" not in message({"last_moves": ["", ""]})

    def test_after_two_questions_in_close_she_steps_back(self):
        # The first whole rehearsal hour on the writer: 16 of one room's 36 questions stayed inside one scene.
        assert "Step back with this one" in message({"last_moves": ["moment", "instance"]})
        assert "Step back" not in message({"last_moves": ["moment", "why"]})

    def test_an_answer_with_nothing_in_it_ends_that_detail_and_two_end_the_subject(self):
        empty = ["Mira: What was on the bench?", "Guest: No idea."]
        once = message({}, empty)
        assert "Leave that detail for good" in once and "the last thing they told you that had some life in it" in once
        twice = empty + ["Mira: Who left it there?", "Guest: I don't remember, honestly."]
        text = message({"next_planned": "Who insures it?", "next_due": 0}, twice)
        assert "used up" in text and "Who insures it?" in text and "There is time to stay" not in text
        assert "has not come up at all" in message({}, twice)      # no planned subject left to go to
        full = "Guest: I don't know that anybody planned it. " + "We hauled it out and started again. " * 6
        assert "used up" not in message({}, empty + ["Mira: How did it start?", full])

    def test_what_drew_nothing_stays_in_front_of_the_writer_and_the_producer(self):
        # Two practice hours: 38 of the 54 questions near one that had drawn nothing drew nothing again.
        talk = ["Mira: He rang you. What did your father say on the phone that night?", "Guest: I don't remember the details.",
                "Mira: Which harbour was first?", "Guest: Bergen, in the spring, and they were glad of us.",
                "Mira: Can the crew sleep?", "Guest: Not sure what you mean."]
        text = message({}, talk)
        assert "they had nothing to say to them: \u201cWhat did your father say on the phone that night?\u201d Nothing near" in text
        asked = lb.node([{"op": "producer", "brief": "B", "said": talk, "state": {}}])[0][1]["content"]
        assert "finished and never open: \u201cWhat did your father say on the phone that night?\u201d" in asked
        assert "nothing to say to them" not in message({}, talk[2:4])

    @pytest.mark.parametrize("words", ["I don't have a name for anyone like that.", "I do not have a specific person in mind for that.",
                                       "I didn't track an exact number that week.", "I haven't seen one that did."])
    def test_the_ways_of_having_nothing_to_say(self, words):
        assert "nothing to say to them" in message({}, ["Mira: Who was the first to refuse?", "Guest: " + words])

    def test_a_guest_with_no_single_example_is_not_asked_for_one_for_ever(self):
        # Two practice hours: no one time, person or case came to mind, the answers went on
        # for a paragraph all the same, and she asked for one on every other turn.
        none = ["Mira: Who was the first to refuse?", "Guest: I don't remember one exact person, honestly. " + "People came and went that year. " * 6,
                "Mira: Which morning did it change?", "Guest: No, I can't think of one particular morning. " + "It came on slowly over the winter. " * 6]
        told = "Do not ask for another. Ask how it usually goes"
        assert told in message({}, none) and told not in message({}, none[:2])
        assert "used up" not in message({}, none)                  # they talk: the subject is alive
        since = [x for i in range(5) for x in (f"Mira: How does part {i} work?", "Guest: We lay it down and walk away for a day.")]
        assert told not in message({}, none + since)                # five full answers later she may ask again

    @pytest.mark.parametrize("words", ["I don't have any investors, and I like it that way.", "I don't know anybody who does it better than she did.",
                                       "One time we lost the whole keel.", "I remember one exact morning in March."])
    def test_talking_about_what_they_lack_is_not_that(self, words):
        assert "no one time, person or example" not in message({}, ["Mira: Who paid?", "Guest: " + words] * 3)

    def test_shrinking_answers_ask_for_a_bigger_question(self):
        talk = ["Mira: Who built it?", "Guest: Him.", "Mira: Which wood?", "Guest: Larch, mostly."]
        assert "Their last 2 answers were a few words each" in message({}, talk)

    def test_a_subject_with_no_plan_behind_it_still_ends(self):
        assert "had its share" in message({"thread_turns": 6})
        assert "had its share" not in message({"thread_turns": 6, "next_planned": "Who insures it?"})

    def test_the_conversation_comes_before_anything_that_changes(self):
        # so the provider can reuse what it has already read
        text = message({"minute": 9, "planned_min": 45})
        assert text.index("THE CONVERSATION SO FAR") == 0
        assert text.index("Minute 9") > text.index("In a shed")


class TestWhatTheCodeLetsThrough:
    def test_a_plain_question_passes_untouched(self):
        assert line(WRITTEN)["line"] == WRITTEN

    @pytest.mark.parametrize("before,fault", [
        ("That's a powerful image.", "before_praises"),
        ("So the shed was the real workshop.", "before_sums_up"),
        ("What a winter, wasn't it?", "before_is_a_question"),
        ("We're all done here, so one more.", "before_closes"),
    ])
    def test_a_sentence_that_grades_sums_up_or_closes_is_cut(self, before, fault):
        got = line("Who paid for the second hull?", before=before, move="why")
        assert got["faults"] == [fault] and got["line"] == "Who paid for the second hull?"

    def test_their_own_words_said_back_are_cut(self):
        answer = "We froze in the shed all winter and my father would not light the stove."
        got = line("Who paid for the second hull?", before="Freezing in the shed all winter.", move="why", answer=answer)
        assert got["faults"][0] == "before_echoes" and got["line"] == "Who paid for the second hull?"
        kept = line("Who paid for the second hull?", before="You said earlier that nobody would lend you a euro.", move="why", answer=answer)
        assert kept["before"].startswith("You said earlier")

    def test_a_sentence_tucked_in_with_the_question_is_held_to_the_same_rules(self):
        answer = "Leaders could start to use it to see who is struggling."
        got = line("Leaders could start to use it to see that. What would they see first?", move="why", answer=answer)
        assert got["line"] == "What would they see first?" and got["faults"] == ["before_echoes"]
        got = line("My cousin ran a shop like that. What would she have done?", move="case")
        assert got["before"] == "My cousin ran a shop like that." and got["line"].endswith("What would she have done?")
        whole = "How did Dr. Osei and the A.I. team settle on 3.5 cents?"
        assert line(whole, move="why")["line"] == whole
        assert "(?<" not in SRC, "no lookbehind: nobody has tried one in the room's engine"

    def test_an_invitation_with_a_question_behind_it_is_two(self):
        got = line("Tell me about one boat that came back. What did the owner say?", move="instance")
        assert got["line"] == "Tell me about one boat that came back." and got["faults"] == ["two_questions"]

    def test_a_question_of_theirs_is_answered_or_left_to_her(self):
        assert line("Where were we?", move="answer", answer="Mira, are you there?")["faults"] == ["does_not_answer"]
        got = line("What did the first winter cost?", before="I'm here, and I heard all of that.", move="answer", answer="Mira, are you there?")
        assert got["line"].startswith("I'm here")

    def test_a_third_sentence_in_a_row_is_cut(self):
        got = line("Who paid for the second hull?", before="Lakes freeze early up there.", move="why", state={"lead_run": 2})
        assert got["line"] == "Who paid for the second hull?" and got["faults"] == ["before_too_often"]

    def test_one_question_only(self):
        got = line("Who paid for the hull? And who built it?")
        assert got["line"] == "Who paid for the hull?" and "two_questions" in got["faults"]

    def test_a_question_already_asked_is_refused(self):
        got = line("Who paid for the second hull?", asked=["And who paid for the second hull?"])
        assert got["line"] == "" and got["faults"] == ["asked_before"]

    def test_the_same_question_with_another_ending_is_refused(self):
        asked = ["What have you watched happen to a night crossing that would make you send the skipper home?"]
        got = line("What have you watched happen to a night crossing that would change your mind about that?", asked=asked)
        assert got["line"] == "" and got["faults"] == ["asked_before"]
        # one beginning, two questions
        asked = ["What did the first year of the company teach you about hiring?"]
        assert line("What did the first year of the company cost your family?", asked=asked)["line"]

    def test_what_drew_nothing_is_not_asked_again_in_other_words(self):
        empty = {"emptied": ["What did your father say on the phone that night?"]}
        got = line("What were your father's first words that night?", state=empty)
        assert got["line"] == "" and got["faults"] == ["asked_and_empty"]
        assert line("What did your father build next?", state=empty)["faults"] == []
        # their own question is answered, whatever it is near
        assert line("What did the phone call that night change?", before="Your father rang, you told me.", move="answer", state=empty)["line"]

    def test_a_guest_who_has_no_single_example_is_asked_something_else(self):
        none = {"no_one": 2}
        for ask in ("Which client was the first to walk away?", "Tell me about one time it went wrong.", "What did they say that morning?"):
            assert line(ask, state=none)["faults"] == ["asks_for_one"], ask
            assert line(ask, state={"no_one": 1})["line"], ask
        for ask in ("How does a refusal usually go?", "Why do they leave?", "What would you change about it?"):
            assert line(ask, state=none)["line"], ask
        assert line("Which one did you mean?", before="The second hull, the one you sold.", move="answer", state=none)["line"]

    def test_a_short_question_is_not_asked_twice_word_for_word(self):
        # too few words to weigh by share, and it was asked three times in one practice hour
        asked = ["What kept you in it anyway?"]
        assert line("And what kept you in it, anyway?", asked=asked)["faults"] == ["asked_before"]
        assert line("What kept them in it?", asked=asked)["line"] == "What kept them in it?"

    def test_a_sentence_in_front_is_used_once(self):
        # the same sentence of a guest's was quoted back to them four times in an hour
        front = "You said earlier that nobody would lend you a euro."
        got = line("Who paid for the second hull?", before=front, move="why", state={"befores": [front]})
        assert got["line"] == "Who paid for the second hull?" and got["faults"] == ["before_used"]
        other = line("Who paid for the second hull?", before="Lakes freeze early up there.", move="why", state={"befores": [front]})
        assert other["before"].startswith("Lakes")
        # an answer to them is given however often they ask
        assert line("Shall we go on?", before="I'm here.", move="answer", state={"befores": ["I'm here."]})["before"] == "I'm here."

    def test_the_room_remembers_what_she_has_put_in_front(self):
        got = lb.node([{"op": "line", "text": json.dumps({"ask": "Who paid?", "before": "Your father sold the car.", "move": "why"}), "answer": "Yes.",
                        "asked": [], "said": ["Mira: Your father sold the car. What did he get for it?", "Guest: Almost nothing."], "state": {}}])[0]
        assert got["line"] == "Who paid?" and got["faults"] == ["before_used"]

    def test_the_words_that_carry_nothing_are_the_measures_own(self):
        named = re.search(r"const WRITER_NEAR_STOP = \{\};\n\((.*?)\)\.split", SRC, re.S).group(1)
        assert set(" ".join(re.findall(r'"([^"]*)"', named)).split()) == set(craft.STOP)

    def test_nothing_unreadable_or_endless_is_said(self):
        assert line("Boats and hulls.")["faults"] == ["no_question"]
        assert line("What " + "very " * 40 + "long question is this?")["faults"] == ["too_long"]
        got = lb.node([{"op": "line", "text": "I would ask about the shed.", "answer": "", "asked": [], "state": {}}])[0]
        assert got["line"] == "" and got["faults"] == ["no_reply"]


class TestTheSentenceInFrontIsNotTheirStory:
    """Dec 27 2026: 400 of the new room's questions, marked one by one. Asked
    alone, none told the guest what they had meant; with a sentence in front 38
    in 100 did. The sentences were quotes and restatements of the last answer."""

    TALK = ["Mira: What did the harbour board want?", "Guest: They wanted a skipper aboard on every crossing, whatever the boat could do.",
            "Mira: Who told you that?", "Guest: The harbour master did, on the phone, the week before we launched the second boat.",
            "Mira: What did you do?", "Guest: We hired one. He sat in the cabin and read the paper for two months."]

    def front(self, before, move="why", front="fact", talk=None, ask="Who paid his wages?"):
        said = self.TALK if talk is None else talk
        reply = json.dumps({"move": move, "front": front, "before": before, "ask": ask})
        return lb.node([{"op": "line", "text": reply, "answer": said[-1][len("Guest: "):], "asked": [], "said": said, "state": {}}])[0]

    def test_what_they_have_just_said_is_not_said_back_to_them(self):
        for before in ("You said he read the paper in the cabin for two months.", "The skipper sat in the cabin on every crossing.",
                       "You said the harbour master rang the week before the launch."):
            assert self.front(before)["faults"] in (["before_tells_them"], ["before_echoes"]), before
            assert self.front(before)["line"] == "Who paid his wages?", before

    def test_a_link_keeps_its_place_where_a_link_is_the_point(self):
        first = "You said the board wanted a skipper aboard whatever the boat could do."
        assert self.front(first, move="gap", front="link", ask="What was the paper for?")["before"] == first
        assert self.front(first, move="next", front="link", ask="What does a crossing cost now?")["before"] == first
        # and on any move when it is from longer ago than the last two answers
        assert self.front(first, front="link")["before"] == first

    def test_what_she_brings_to_it_is_kept(self):
        for before, kind in (("I would have sent him home after a week.", "own"), ("Imagine a crossing in fog with nobody in that cabin.", "case"),
                             ("Most ferries that size still carry three people.", "fact")):
            got = self.front(before, front=kind)
            assert got["before"] == before and got["faults"] == [], before

    def test_her_view_loses_the_clause_that_turns_it_back_into_theirs(self):
        got = self.front("I had expected the board to give way, but it sounds like the paper won.", front="own")
        assert got["before"] == "I had expected the board to give way." and got["line"].endswith("give way. Who paid his wages?")

    def test_how_it_must_have_felt_is_a_guess_about_them(self):
        for before in ("That first crossing must have felt long.", "You just showed what a rule can cost.", "I hear how much that winter took out of you."):
            assert self.front(before)["faults"] == ["before_sums_up"], before


class TestTheSameQuestionInOtherWords:
    def test_five_shared_words_are_the_same_question(self):
        # asked twice running in a practice hour, and the guest said so
        asked = ["Why give the owner the finished survey instead of keeping it inside your own yard?"]
        for ask in ("What made you decide the owner should hold the finished survey instead of keeping it inside your yard?",
                    "Why put the finished survey in the owner's hands when your own yard could have kept it?"):
            assert line(ask, asked=asked)["faults"] == ["asked_before"], ask
        assert line("What does an owner do with a survey nobody else will read?", asked=asked)["line"]

    def test_one_word_has_one_stem(self):
        got = lb.node([{"op": "line", "text": json.dumps({"move": "why", "ask": ask}), "answer": "", "asked": [], "state": {"emptied": [was]}}
                       for ask, was in (("Which companies hired them back?", "Did the company hire anybody?"),
                                        ("What flagged the price?", "Who looks at flags on prices?"))])
        assert [g["faults"] for g in got] == [["asked_and_empty"], ["asked_and_empty"]]

    def test_told_you_asked_that_nothing_near_the_last_few_goes(self):
        asked = ["What keeps an owner coming back to a yard where the checks are lighter?", "What keeps someone coming back after a hull has failed?"]
        ask = "What still draws owners to the yards where nothing gets checked?"
        assert line(ask, asked=asked)["line"] == ask
        assert line(ask, asked=asked, state={"asked_again": True})["faults"] == ["asked_before"]
        talk = ["Mira: " + asked[0], "Guest: The price, mostly, and nobody writes anything down.", "Mira: " + asked[1], "Guest: You asked that one already."]
        reply = json.dumps({"move": "why", "before": "", "ask": ask})
        got = lb.node([{"op": "line", "text": reply, "answer": "You asked that one already.", "asked": asked, "said": talk, "state": {}}])[0]
        assert got["line"] == "" and got["faults"] == ["asked_before"]


class TestWhatTheCorrectedHoursShowed:
    """Read line by line after the practice guests were put right (Dec 26 2026):
    the marks were up with every guest, and four habits were left."""

    def test_told_it_was_asked_already_she_owns_it_and_leaves(self):
        for reply in ("You already asked that.", "I already answered that one.", "We just covered that.", "You\u2019ve asked me that already."):
            told = message({"next_planned": "who insures the boats"}, ("Mira: Who paid for the hull?", "Guest: My father.",
                                                                      "Mira: Who ended up paying for the hull?", "Guest: " + reply))
            assert "Own it in a few plain words" in told and "Cross over to the next subject: who insures the boats" in told, reply
            assert "they do not know or remember" not in told
            assert "Nothing near them again" in told and "Who ended up paying for the hull?" in told
        long = "You asked about the hull. " + "It took us two winters and every weekend my father had. " * 4
        assert "Own it" not in message({}, ("Mira: Who built it?", "Guest: " + long))

    def test_the_same_question_is_caught_whichever_way_round_it_is_longer(self):
        asked = ["What would a buyer need to show for you to stop checking the hull at the yard?"]
        got = line("What would you need to see in a real buyer before you would stop checking the hull at the yard?", asked=asked)
        assert got["line"] == "" and got["faults"] == ["asked_before"]
        assert line("What does the yard tell a buyer who cannot wait for the check?", asked=asked)["line"]

    def test_a_sentence_in_front_does_not_begin_like_her_last_ones(self):
        used = ["I would have expected the bank to say no.", "Lakes freeze early up there.", "You told me he never wrote it down."]
        got = line("What did you do that winter?", before="I would have sold the land.", move="why", state={"befores": used})
        assert got["line"] == "What did you do that winter?" and got["faults"] == ["before_same_opening"]
        older = used[:1] + ["Lakes freeze early.", "Boats are sold in spring.", "He kept no books at all.", "Nobody lends in winter."]
        assert line("What did you do that winter?", before="I would have sold the land.", move="why", state={"befores": older})["before"]
        assert line("Shall we go on?", before="I would have asked that too.", move="answer", state={"befores": used})["before"]
        assert line("What did the winters cost you?", before="I would have sold the land.", move="next", state={"befores": used})["before"]
        told = message({}, ("Mira: I would have expected the bank to say no. Who lent it?", "Guest: My uncle did, in cash."))
        assert "\u201ci would have\u201d" in told and "begins with none of those" in told

    def test_something_that_hurt_is_met_whatever_the_count_says(self):
        talk = ("Mira: What happened to the yard?", "Guest: My father died that spring and I lost the house a month later.")
        told = message({"lead_run": 2}, talk)
        assert "may have hurt them" in told and "This one is the question alone" not in told
        for passing in ("I studied it for a year, and the literature is thin.", "They laid off half the yard and hired them back.",
                        "We take the cancer out and close the skin over it."):
            assert "may have hurt them" not in message({}, ("Mira: How did it go?", "Guest: " + passing)), passing
        def meets(before, answer):
            reply = json.dumps({"move": "moment", "front": "meet", "before": before, "ask": "Who was with you that spring?"})
            return lb.node([{"op": "line", "text": reply, "answer": answer, "asked": [], "state": {"lead_run": 2}}])[0]
        assert meets("I'm sorry. That is a lot for one spring.", talk[1])["faults"] == []
        assert meets("That quiet yard sounds heavy.", "We had no orders that week.")["faults"] == ["before_sums_up"]

    def test_who_does_not_open_every_third_question(self):
        talk = ("Mira: Who pays for the hull?", "Guest: The buyer does, in three parts over a year.",
                "Mira: How long does it take?", "Guest: Two winters, if the oak is dry when it comes.",
                "Mira: Who gains when it is late?", "Guest: Nobody, really, though the yard keeps the deposit.")
        assert "two or more of your last ten questions with \u201cwho\u201d" in message({}, talk)
        assert "last ten questions with" not in message({}, talk[:4])


class TestTheBriefs:
    TEXT = (V / "prompts" / "line_writer.txt").read_text(encoding="utf-8")
    ROUND = (V / "prompts" / "round_writer.txt").read_text(encoding="utf-8")

    def test_they_describe_shapes_and_quote_no_line(self):
        for text in (self.TEXT, self.ROUND):
            body = text.split("Reply with one JSON object")[0]
            assert not re.search(r"[\u201c\"][A-Z][^\u201d\"]{12,}[?.][\u201d\"]", body)
            assert "?" not in body.replace("1. DID THEY ANSWER?", "")

    def test_she_never_claims_a_life_she_does_not_have(self):
        for text in (self.TEXT, self.ROUND):
            assert re.search(r"no childhood, body, family or yesterday", text)

    def test_the_moves_in_the_brief_are_the_moves_the_code_knows(self):
        moves = lb.node([{"op": "const"}])[0]["moves"]
        named = re.findall(r"(?m)^([a-z]+): ", self.TEXT.split("3. THE SENTENCE IN FRONT")[0])
        assert named == moves
        fronts = re.findall(r"(?m)^([a-z]+): ", self.TEXT.split("3. THE SENTENCE IN FRONT")[1])
        assert set(fronts) | {"answer"} == set(lb.node([{"op": "const"}])[0]["fronts"])

    def test_a_note_reaches_her_without_links_or_markdown(self):
        got = fi.plain_brief("## Work\nThey run [Example Boats](https://x.com/a) **now** [[1]](https://x.com/b).")
        assert got == "Work\nThey run Example Boats now."
        assert fi.plain_brief("One. Two two two. Three three", 20) == "One. Two two two."


class TestTheBench:
    def test_an_arm_names_its_brief_and_its_model(self):
        assert lb.writer_arm("writer", "m", "e") == ("", "m", "e")
        assert lb.writer_arm("writer@prompts/a.txt+grok-4.6:low", "m", "e") == ("prompts/a.txt", "grok-4.6", "low")

    def test_half_the_pairs_are_shown_each_way_round(self):
        flips = lb.half_and_half(60, "s")
        assert sum(flips) == 30 and flips == lb.half_and_half(60, "s") and flips != lb.half_and_half(60, "t")

    def test_a_fix_can_be_tried_only_where_the_fault_was(self, monkeypatch):
        every = [{"run": "r1", "at": 60}, {"run": "r1", "at": 120}, {"run": "r2", "at": 60}]
        monkeypatch.setattr(lb, "pick_moments", lambda rooms, total, seed: every)
        kept = [{"run": "r1", "at": 60.0, "arms": {"noted": {"line": "It was cold in there. Who held the lamp?"}}},
                {"run": "r1", "at": 120, "arms": {"brief": {"line": "Who held it?"}, "noted": {"line": "What did they say, and who heard?"}}},
                {"run": "r2", "at": 60, "arms": {"writer@prompts/a.txt": {"line": "So who pays?"}}}]
        where = r"^((so|and|but|then),?\s)?who\b"
        assert lb.moments_where([], kept, where, 60, 1) == [every[0], every[2]]
        assert lb.moments_where([], kept, where, 1, 1) == [every[0]]

    def test_nothing_of_a_conversation_is_printed(self):
        src = (V / "line_bench.py").read_text(encoding="utf-8")
        report = src[src.index("def markdown("):src.index("def save_private(")]
        for word in ("aired\"]", "answer", "[\"line\"]", "why"):
            assert word not in report.replace("| Arm | A producer prefers it to what aired", ""), word

    def test_her_questions_are_measured_the_way_a_room_is(self):
        p = craft.profile("The shed was cold. Who held the lamp?", "My father held the lamp in the shed.")
        assert p["has_lead"] and p["picks_up"] and not p["closed"] and p["ask_words"] == 4
        assert craft.profile("Tell me about the night of the launch.")["story"]
        assert craft.profile("Did it float?")["closed"]
        assert craft.profile("Thank you.") is None


@pytest.fixture(scope="module")
def read(tmp_path_factory):
    """One whole text rehearsal with stand-in voices and the writer on."""
    import table_read
    from rehearsal import load_fixtures
    fixture = dict(load_fixtures()["roddy"], id="roddy")
    prompt, plan, writer = table_read._prompts(fixture, True, None, "say")["proposed"]
    return table_read.run_room(arm="proposed", fixture=fixture, prompt=prompt, minutes=15, plan=plan,
                               writer=writer, fake=True, out_dir=tmp_path_factory.mktemp("writer_read"), seed=5)

    def test_it_can_be_run_on_the_moments_that_hurt(self, monkeypatch):
        answers = ["We sold twelve boats that year.", "He died on the Tuesday, and I rang nobody.", "The oak was dry by May."]
        monkeypatch.setattr(lb, "pick_moments", lambda rooms, total, seed: [{"answer": a} for a in answers])
        assert [m["answer"] for m in lb.moments_that_hurt([], 24, 11)] == answers[1:2]

    def test_it_can_be_run_on_the_moments_somebody_pointed_at(self, monkeypatch):
        every = [{"run": run, "at": at} for run, at in (("aaaa1111", 65), ("aaaa1111", 240), ("aaaa1111", 610), ("bbbb2222", 241))]
        words = []
        monkeypatch.setattr(lb, "pick_moments", lambda rooms, total, seed, least: words.append(least) or every)
        assert lb.moments_at([], "aaaa1111-0000@4:02,1:00, 4:05,30:00", 11) == [every[1], every[0]]
        assert lb.moments_at([], "bbbb2222@4:02", 11) == [every[3]] and lb.moments_at([], "@4:02", 11) == []
        assert lb.moments_at([], "aaaa1111@10:10+bbbb2222@4:02", 11) == [every[2], every[3]]
        assert set(words) == {1}                       # a line after "What moment?" can be pointed at too


class TestBothRehearsalsCanRunIt:
    def test_a_text_rehearsal_says_the_written_lines(self, read):
        import table_read
        assert read["ok"], read.get("error")
        assert read["line_writer"] == "say" and read["metrics"]["written_share"] > 0.5
        summary = [d for d in table_read.writer_lines(read) if d.startswith("asked ")][0]
        assert re.search(r"; said (\d+), late 0,", summary)
        assert read["metrics"]["craft_question_turns"] > 10

    def test_the_arm_that_stands_for_today_has_no_writer(self):
        import table_read
        arms = table_read._prompts({"id": "roddy", "name": "R"}, True, None, "say_alone")
        assert arms["proposed"][2]["deliver"] == "say" and arms["current"][2] is None
        assert "producer" not in arms["proposed"][2]
        assert table_read._prompts({"id": "roddy", "name": "R"}, True, None)["proposed"][2] is None

    def test_a_rehearsal_row_carries_it_and_says_so(self):
        import rehearsal
        row = rehearsal.build_run_row(interview={"id": "i"}, arm="proposed", fixture={"id": "f", "name": "F G"},
                                      prompt="p", minutes=15, turn_silence_ms=None, reasoning_effort="", tools=[],
                                      writer={"on": True, "deliver": "say"})
        log = row["grok_session_log"]
        assert log["line_writer"]["deliver"] == "say" and log["rehearsal"]["line_writer"] == "say"

    def test_both_arms_are_prepared_for_the_same_guest(self, monkeypatch):
        # the current arm carried the last real guest's whole prompt with the name swapped
        import rehearsal
        monkeypatch.setattr(rehearsal, "_file_at", lambda ref, path: "MAIN BRIEF for {{guest_name}}. {{guest_brief}}")
        monkeypatch.setattr(rehearsal, "_original_guest", lambda f: {
            "app": {"name": "Ada Example"}, "interview": {"id": "i", "duration_min": 45},
            "brief": {"bio_research": "They build boats."}})
        monkeypatch.setattr(fi, "lessons_block", lambda *a, **k: "")
        monkeypatch.setattr(fi, "variety_block", lambda *a, **k: "")
        monkeypatch.setattr(fi, "carry_the_show_block", lambda *a, **k: "")
        assert rehearsal.current_prompt({"id": "f", "name": "Ada Example"}) == "MAIN BRIEF for Ada Example. They build boats."

    @pytest.mark.parametrize("main_on", [False, True])
    def test_the_arm_that_stands_for_today_follows_mains_switch(self, monkeypatch, main_on):
        """Not the branch's: a branch that turns the writer on would have
        measured itself against a room with the shorter brief and no writer."""
        import rehearsal
        monkeypatch.delenv("VOICES_LINE_WRITER", raising=False)
        monkeypatch.setattr(fi, "LINE_WRITER_LIVE", not main_on)
        files = {"fire_interviews.py": f"LINE_WRITER_LIVE = {main_on}\n", "mira_system_prompt.txt": "WHOLE",
                 "mira_system_prompt_next.txt": "SHORT", "line_writer.txt": "MAIN'S WRITER",
                 "producer_note.txt": "MAIN'S PRODUCER", "round_writer.txt": "MAIN'S ROUND"}
        monkeypatch.setattr(rehearsal, "_file_at", lambda ref, path: files[path.rsplit("/", 1)[1]])
        monkeypatch.setattr(rehearsal, "_original_guest", lambda f: {
            "app": {"name": "Ada Example"}, "interview": {"id": "i", "show": "nerra_voices"}, "brief": {}})
        fixture = {"id": "f", "name": "Ada Example"}
        assert rehearsal.current_prompt(fixture) == ("SHORT" if main_on else "WHOLE")
        writer = rehearsal.baseline_line_writer(fixture)
        assert (writer is not None) is main_on
        if writer:
            assert (writer["brief"], writer["producer"]["brief"], writer["round_brief"]) == (
                "MAIN'S WRITER", "MAIN'S PRODUCER", "MAIN'S ROUND")
        assert (rehearsal.proposed_line_writer(fixture) is not None) is not main_on
        # on the deployed scenario a guest has it only once that one does
        monkeypatch.setattr(fi, "scenario_has_writer", lambda: False)
        assert rehearsal.current_prompt(fixture, "deployed") == "WHOLE"
        assert rehearsal.baseline_line_writer(fixture, scenario="deployed") is None

    def test_no_voice_room_is_spent_on_a_scenario_without_it(self, monkeypatch, capsys):
        import rehearsal
        monkeypatch.setattr(rehearsal, "proposed_prompt", lambda *a: "P")
        monkeypatch.setattr(rehearsal, "proposed_plan", lambda *a: [])
        monkeypatch.setattr(rehearsal, "proposed_line_writer", lambda *a: {"deliver": "say", "model": "m"})
        monkeypatch.setattr(rehearsal, "run_one", lambda **kw: rooms.append(kw["scenario"]))
        monkeypatch.setattr(fi, "scenario_has_writer", lambda: False)
        rooms = []
        args = ["run", "--arm", "proposed", "--fixture", sorted(rehearsal.load_fixtures())[0], "--line-writer", "say"]
        assert rehearsal.main(args + ["--scenario", "deployed"]) == 2 and not rooms
        assert "deploy it first" in capsys.readouterr().out
        assert rehearsal.main(args + ["--scenario", "candidate"]) == 0 and rooms == ["candidate"]

    def test_the_workflow_offers_the_choice_to_both(self):
        wf = (ROOT / ".github" / "workflows" / "nerra_voices_rehearsal.yml").read_text(encoding="utf-8")
        assert wf.count('--line-writer "${LINE_WRITER:-default}"') == 3
        assert "options: [default, 'off', say, say_alone, hand]" in wf


class TestTheUploadedCopy:
    """The account's documented limit is 128 KB a scenario. It has taken
    275,455 bytes, so the uploaded copy stays under what is known to work."""

    @staticmethod
    def _copy(path) -> str:
        from voximplant.api_clients.voximplant_client import without_comment_lines
        return without_comment_lines(path.read_text(encoding="utf-8"))

    def test_only_comments_are_left_out(self):
        for path in (SCENARIO, SCENARIO.with_name("age_of_ai_fixture_guest.js")):
            source, copy = path.read_text(encoding="utf-8"), self._copy(path)
            bare = re.sub(r"(?ms)^[ \t]*/\*(?:(?!\*/).)*\*/[ \t]*\n", "", source)
            kept = [ln for ln in bare.split("\n") if not ln.lstrip().startswith("//")]
            assert copy.split("\n") == kept
            assert not [t for t in re.findall(r"`[^`]*`", copy) if "\n" in t], "no text runs over several lines"
            assert not [ln for ln in kept if ln.endswith("\\")]
        assert len(self._copy(SCENARIO).encode("utf-8")) < 275_455

    def test_a_block_comment_with_code_on_its_line_stays_whole(self):
        from voximplant.api_clients.voximplant_client import without_comment_lines
        text = "/** one\n * two */\n  // three\n/* four */\n/* five\n six */ const A = \"https://x\"; // seven\nconst B = 1; /* eight */"
        assert without_comment_lines(text) == "/* five\n six */ const A = \"https://x\"; // seven\nconst B = 1; /* eight */"

    def test_the_room_runs_the_same_on_it(self, tmp_path):
        copy = tmp_path / "room.js"
        copy.write_text(self._copy(SCENARIO), encoding="utf-8")
        r = subprocess.run(["node", str(SIM), str(copy), "writer_writes_the_turn"], capture_output=True, text=True,
                           timeout=60, cwd=ROOT)
        assert r.returncode == 0, r.stderr[-800:]
        assert json.loads(r.stdout) == sim("writer_writes_the_turn")
