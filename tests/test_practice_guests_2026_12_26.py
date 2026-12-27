"""Practice guests who remember, stay and talk at their real length, and the
brief that goes with the line writer (Dec 26 2026).

The first whole practice hours judged Mira on guests nobody would meet: they
knew forty lines of their own life, answered in thirty words where the same
people had answered in 36 to 189, and hung up at 31 minutes of a 45-minute
hour. A text guest now remembers their published interview, talks as long as
they really did and stays past the plan. The voice fixture is unchanged,
because a voice model on a long prompt is a different guest.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
V = ROOT / "pipelines" / "voices"
sys.path.insert(0, str(V))

import fire_interviews as fi  # noqa: E402
import rehearsal  # noqa: E402
import table_read  # noqa: E402

DIGEST = """# Ep 1

### About Ada Example
Builds boats.

### What we talked about
- Boats

[00:01] Mira: Where did it start?
[00:09] Ada Example: It started in a shed behind my father's house in the winter.
[00:20] Ada Example: He said nobody would ever buy one of these from us.
[00:31] Mira: And then?
[00:33] Ada Example: Yes.
[00:35] Mira: Who bought the first one?
[00:39] Ada Example: A ferry captain from the next town over, who paid us in cash.
"""


@pytest.fixture()
def ada(tmp_path):
    (tmp_path / "ep.md").write_text(DIGEST, encoding="utf-8")
    return {"id": "ada", "name": "Ada Example", "digest": "ep.md"}


class TestAPracticeGuestRemembers:
    def test_lines_between_two_questions_are_one_answer(self, ada, tmp_path):
        got = rehearsal.guest_answers(tmp_path / "ep.md")
        assert len(got) == 2                     # "Yes." is not an answer to learn a length from
        assert got[0].startswith("It started in a shed") and got[0].endswith("from us.")
        assert rehearsal.answer_lengths(ada, root=tmp_path) == [len(a.split()) for a in got]

    def test_the_memory_holds_their_answers_and_no_word_of_hers(self, ada, tmp_path):
        text = rehearsal.fixture_memory(ada, root=tmp_path)
        assert "ferry captain" in text and "father's house" in text
        assert "Where did it start?" not in text and "Who bought the first one?" not in text
        assert not re.search(r"\{(answers|usual|long)\}", text)

    def test_a_long_interview_is_cut_between_answers(self, ada, tmp_path, monkeypatch):
        monkeypatch.setattr(rehearsal, "MEMORY_MAX_CHARS", 130)
        text = rehearsal.fixture_memory(ada, root=tmp_path)
        assert "from us." in text and "ferry captain" not in text

    def test_a_digest_with_no_answers_gives_no_memory(self, tmp_path):
        (tmp_path / "ep.md").write_text("### About Ada Example\nBuilds boats.\n", encoding="utf-8")
        assert rehearsal.fixture_memory({"digest": "ep.md"}, root=tmp_path) == ""

    def test_the_voice_fixture_is_never_given_it(self):
        # a voice model on a long prompt is another guest, and those rooms judge timing
        src = (V / "rehearsal.py").read_text(encoding="utf-8")
        assert src.count("fixture_memory(") == 1 and "fixture_memory(fixture)" in (
            V / "table_read.py").read_text(encoding="utf-8")


class TestWhoCanSitDown:
    def test_text_guests_widen_the_panel_and_never_the_voice_one(self):
        voice, everybody = rehearsal.load_fixtures(), rehearsal.table_read_fixtures()
        text_only = set(everybody) - set(voice)
        assert set(voice) == {"roddy", "vincent", "adrian"} and len(text_only) >= 4
        for name in text_only:
            guest = everybody[name]
            assert (ROOT / guest["digest"]).exists() and guest["register"], name

    def test_the_workflow_names_them_all(self):
        wf = (ROOT / ".github" / "workflows" / "nerra_voices_rehearsal.yml").read_text(encoding="utf-8")
        said = re.search(r"practice guests, comma-separated \(([^)]*)\)", wf).group(1)
        assert all(name in said for name in rehearsal.table_read_fixtures())


class TestTheyMeetAMiraWhoPrepared:
    """Two practice guests applied twice, and only the second application was
    booked. The first was taken: they met a Mira with no questions, no research
    and no plan, in every rehearsal they were in."""
    GUEST = {"id": "ada", "name": "Ada Example"}
    TABLES = {
        "guest_applications": [{"id": "a1", "name": "Ada Example"}, {"id": "a2", "name": "Ada Example"},
                               {"id": "r", "name": "Ada Example", "email": "x@" + rehearsal.REHEARSAL_EMAIL_DOMAIN}],
        "interviews": [{"id": "i2", "application_id": "a2"}],
        "interview_briefs": [{"interview_id": "i2", "bio_research": "They build boats.",
                              "likely_questions": [{"question": "Who bought it?"}, {"question": "Why boats?"}]}],
    }

    @pytest.fixture()
    def record(self, monkeypatch):
        import common
        tables = json.loads(json.dumps(self.TABLES))

        def select(table, query):
            wanted = dict(p.split("=eq.") for p in query.split("&") if "=eq." in p)
            return [r for r in tables[table] if all(k not in r or str(r[k]) == v for k, v in wanted.items())]
        monkeypatch.setattr(common, "sb_select", select)
        monkeypatch.setattr(rehearsal, "_TODAYS_QUESTIONS", {})
        return tables

    def test_the_application_that_was_prepared_for_is_the_one(self, record):
        got = rehearsal._original_guest(self.GUEST)
        assert got["app"]["id"] == "a2" and len(got["brief"]["likely_questions"]) == 2
        assert len(rehearsal.proposed_plan(self.GUEST)) == 2

    def test_a_guest_never_booked_still_has_a_room(self, record):
        record["interviews"].clear()
        got = rehearsal._original_guest(self.GUEST)
        assert got["app"]["id"] == "a1" and got["brief"] == {} and got["interview"]["duration_min"] == 45

    def test_nobody_is_introduced_who_is_not_in_the_room(self, record):
        # Dec 27 2026: Patrick had sat in on the real interviews of the practice
        # guests, so the brief told her that he was there, and she asked an
        # empty chair to say hello.
        import fire_interviews
        record["interviews"][0]["host_mode"] = True
        got = rehearsal._original_guest(self.GUEST)["interview"]
        assert got["id"] == "i2" and fire_interviews.host_mode_enabled(got) is False
        assert fire_interviews.host_mode_enabled(record["interviews"][0]) is True      # the real row keeps it

    def test_the_hour_can_be_prepared_as_this_checkout_would(self, record, monkeypatch):
        import generate_briefs as gb
        calls = []

        def write(interview, app, research, **_kw):
            calls.append((interview["id"], research, gb.prior_record(app)))
            return [{"question": "What did it cost?"}, {"question": "Who said no?"}, {"question": "What next?"}]
        monkeypatch.setattr(gb, "write_questions", write)
        monkeypatch.setattr(gb, "prior_record", lambda app: "their own episode")
        today = dict(self.GUEST, questions="today")
        assert len(rehearsal.proposed_plan(today)) == 3 and len(rehearsal._original_guest(today)["brief"]["likely_questions"]) == 3
        assert calls == [("i2", "They build boats.", "")]          # once, and without what came of the interview
        assert gb.prior_record({}) == "their own episode"
        assert len(rehearsal.proposed_plan(self.GUEST)) == 2       # the other arm keeps the set they had

    def test_the_workflow_offers_it_to_both_rehearsals(self):
        wf = (ROOT / ".github" / "workflows" / "nerra_voices_rehearsal.yml").read_text(encoding="utf-8")
        assert wf.count('--questions "${QUESTIONS:-stored}"') == 2 and wf.count("QUESTIONS: ${{ inputs.questions") == 2


class TestAPracticeHourIsAnHour:
    @pytest.fixture()
    def payloads(self, monkeypatch, tmp_path):
        """What the driver is handed; no room runs."""
        seen = []

        def stop(cmd, **_kw):
            seen.append(json.loads(Path(cmd[2]).read_text(encoding="utf-8")))
            return subprocess.CompletedProcess(cmd, 1, "", "stopped here")
        monkeypatch.setattr(table_read.subprocess, "run", stop)
        import fire_interviews
        monkeypatch.setattr(fire_interviews, "_clip_is_there", lambda url: True)     # no network in a test
        fixture = dict(rehearsal.load_fixtures()["roddy"], id="roddy")

        def read(**kw):
            with pytest.raises(RuntimeError):
                table_read.run_room(arm="proposed", fixture=fixture, prompt="p", minutes=45, plan=[],
                                    fake=True, out_dir=tmp_path, **kw)
            return seen[-1]["fixture"]
        return read

    def test_the_guest_stays_past_the_plan_and_talks_at_their_own_length(self, payloads):
        guest = payloads()
        assert guest["stays_min"] == 45 + table_read.STAYS_PAST_PLAN_MIN
        assert len(guest["lengths"]) > 5 and "WHAT YOU REMEMBER" in guest["memory"]

    def test_a_guest_who_is_meant_to_leave_early_still_does(self, payloads):
        assert payloads(case="leaves_early")["stays_min"] == 0

    def test_the_old_guest_can_still_be_asked_for(self, payloads):
        guest = payloads(memory=False)
        assert guest["memory"] == "" and guest["lengths"] == [] and guest["stays_min"] == 0

    def test_asked_for_one_time_they_have_one(self):
        # Told they do not remember what nobody would, practice guests had "no one
        # particular" anything in 139 of 489 answers. Guests in 48 real interviews
        # said it four times in about 1,700, so a room was judged on a fault of theirs.
        text = (V / "prompts" / "fixture_memory.txt").read_text(encoding="utf-8")
        room = (V / "table_read_room.js").read_text(encoding="utf-8")
        assert "one case, you have one" in text and "Hardly ever say that you do not remember" in text
        assert "If it asks for one time, one person or one case, give one." in room
        assert "go on to what you do remember of that time" in text

    def test_what_they_fill_in_is_small_and_names_nobody(self):
        text = (V / "prompts" / "fixture_memory.txt").read_text(encoding="utf-8")
        assert "never by a full name" in text and "Never add a new employer, product, award, price or result" in text

    def test_the_length_is_drawn_from_the_rooms_own_seed(self):
        # two arms with one seed meet the same guest
        src = (V / "table_read_room.js").read_text(encoding="utf-8")
        note = src[src.index("function lengthNote()"):]
        assert "rand()" in note[:400] and "Math.random" not in src


class TestTheBriefGoesWithTheWriter:
    APP = {"name": "Ada Example"}
    INTERVIEW = {"id": "i", "duration_min": 45, "show": "nerra_voices"}

    @pytest.fixture()
    def compiled(self, monkeypatch):
        for block in ("lessons_block", "variety_block", "carry_the_show_block"):
            monkeypatch.setattr(fi, block, lambda *a, **k: "")
        return lambda **kw: fi.compile_mira_prompt(self.INTERVIEW, self.APP, {"bio_research": "Boats."}, **kw)

    def test_one_switch_turns_both_on(self, compiled, monkeypatch):
        monkeypatch.setattr(fi, "scenario_has_writer", lambda: True)
        monkeypatch.setenv("VOICES_LINE_WRITER", "0")
        off = compiled()
        monkeypatch.setenv("VOICES_LINE_WRITER", "1")
        on = compiled()
        assert off != on
        assert compiled(writer=False) == off and compiled(writer=True) == on

    def test_the_brief_that_goes_with_it_leaves_no_blank_unfilled(self, compiled):
        for writer in (False, True):
            assert not re.search(r"\{\{\w+\}\}", compiled(writer=writer))

    @pytest.mark.parametrize("name", [fi.BRIEF_FILE, fi.BRIEF_FILE_WITH_WRITER])
    def test_either_brief_fits_the_word_budget(self, name):
        # mira_system_prompt.txt has been held to 1,600 words since Oct 21 2026
        assert len((V / "prompts" / name).read_text(encoding="utf-8").split()) <= 1600


class TestTheWorkflow:
    WF = (ROOT / ".github" / "workflows" / "nerra_voices_rehearsal.yml").read_text(encoding="utf-8")

    def test_every_tier_runs_somewhere_and_only_there(self):
        wf = yaml.safe_load(self.WF)
        inputs = (wf.get("on") or wf.get(True))["workflow_dispatch"]["inputs"]
        jobs = "\n".join(str(job.get("if")) for job in wf["jobs"].values())
        for tier in inputs["tier"]["options"]:
            assert tier == "voice" or f"inputs.tier == '{tier}'" in jobs, tier
        voice = str(wf["jobs"]["rehearse"]["if"])      # the job that spends Voice Agent minutes
        assert all(f"!= '{tier}'" in voice for tier in inputs["tier"]["options"] if tier != "voice")

    def test_what_is_typed_into_the_form_never_reaches_a_shell_line(self):
        for job in yaml.safe_load(self.WF)["jobs"].values():
            for step in job["steps"]:
                assert "inputs." not in str(step.get("run") or ""), step.get("name")


class TestItsLinesAreCutLikeARealInterviews:
    """Whisper hears each speaker's track alone, so one of its segments can run
    from the end of one question, across the guest's answer, to the start of
    the next. The reader marked 6 of 13 questions of a practice room as two at
    once, and none of them was (Dec 27 2026)."""

    @staticmethod
    def words(*said):
        return [{"start": at, "end": at + 0.3, "word": w} for at, w in said]

    def test_two_questions_are_two_lines(self, monkeypatch, tmp_path):
        import engine.transcripts as transcripts
        import post_interview as pi
        from audio import mix_tracks
        mira = {"start": 1.0, "text": "What did it cost? Who paid?", "words": self.words(
            (1.0, "What"), (1.4, "did"), (1.8, "it"), (2.2, "cost?"), (20.0, "Who"), (20.4, "paid?"))}
        guest = {"start": 5.0, "text": "A house.", "words": self.words((5.0, "A"), (5.4, "house."))}
        heard = {"mira_track": [mira], "guest_track": [guest]}

        def whisper(src, out, name, **_kw):
            path = tmp_path / f"{name}.json"
            path.write_text(json.dumps({"segments": heard[name]}))
            return type("R", (), {"json_path": path})()
        monkeypatch.setattr(transcripts, "generate_transcript", whisper)
        monkeypatch.setattr(pi, "fetch_recording", lambda run, d: tmp_path / "raw.mp3")
        monkeypatch.setattr(pi, "fetch_leg_recording", lambda url, d, name: None)
        monkeypatch.setattr(pi, "_track_durations", lambda tracks: {})
        monkeypatch.setattr(pi, "room_offsets", lambda run, durations: {})
        monkeypatch.setattr(mix_tracks, "split_channels", lambda raw, d: (tmp_path / "l.wav", tmp_path / "r.wav"))
        monkeypatch.setattr(mix_tracks, "duration_seconds", lambda p: 30.0)
        got = rehearsal.transcribe_run({}, tmp_path)
        assert got["transcript"].splitlines() == ["[00:01] Mira: What did it cost?", "[00:05] Guest: A house.",
                                                  "[00:20] Mira: Who paid?"]
        assert len(got["words_by_role"]["mira"]) == 6          # the measures read every word, as before
