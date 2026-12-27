"""How an hour is prepared (Dec 26 2026): the question set and its bench.

In the last interview the first subject on the guest's own list had none of
the seven prepared questions, nothing asked how they knew what they said, and
what the second reader wanted asked first was never seen by the writer of the
set. Version three is written for one adult who has never heard of the guest.
It went on when the bench (22 past guests, two readers who do not know which
set is which) had it ahead with both.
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

import generate_briefs as gb  # noqa: E402
import question_bench as qb  # noqa: E402

TEXT = (V / "prompts" / "question_set.txt").read_text(encoding="utf-8")
SET = [{"question": q, "why": "w", "curious": "c", "section": s} for q, s in (
    ("What happened the first night the pumps ran on their own?", "opening"),
    ("How does a farmer find out that a valve has stuck?", "core"),
    ("Why did you sell the sensors at cost?", "core"),
    ("How do you know the water saved is not just a wet year?", "tension"))]


class TestThePrompt:
    def test_it_quotes_no_question(self):
        body = TEXT.split("Reply with a JSON array")[0]
        assert not re.search(r"[\u201c\"][A-Z][^\u201d\"]{12,}\?[\u201d\"]", body)
        assert "?" not in body

    def test_what_the_code_refuses_is_asked_for_in_the_same_words(self):
        for key in ("{{question_count}}", "{{spoken_question_words}}", "{{spoken_setup_words}}", "{{second_reader}}", "{{topics}}"):
            assert key in TEXT

    def test_no_earlier_guest_is_quoted_at_this_one(self):
        """Offered to a guest, an earlier guest's line misfired half the time."""
        assert "carry_the_show" not in TEXT

    def test_the_words_of_planning_a_show_stay_out_of_the_questions(self):
        assert "Never says listener" in TEXT


class TestWhoWritesIt:
    APP = {"name": "Ada Example", "topics": ["Water", "Farms"], "screen": {"specifics": ["Runs 40 pumps"], "ask_first": "the night they failed"}}

    @pytest.fixture(autouse=True)
    def quiet(self, monkeypatch):
        monkeypatch.setattr(gb, "episode_memory_block", lambda show=None: "")
        monkeypatch.setattr(gb, "prior_record", lambda app: "")
        monkeypatch.setattr(gb, "carry_the_show_block", lambda *a, **k: "")

    def test_the_next_guest_gets_it_and_one_line_goes_back(self, monkeypatch):
        assert gb.question_set_version({"scheduled_at": "2027-02-18T17:15:00Z"}) == 3
        used = {}
        monkeypatch.setattr(gb, "llm", lambda prompt, model="", **k: used.update(model=model) or json.dumps(SET))
        gb.write_questions({"show": "nerra_voices", "scheduled_at": "2027-02-18T17:15:00Z"}, self.APP, "They build pumps.")
        assert used["model"] == gb.QUESTION_SET_V3_MODEL != ""
        monkeypatch.setattr(gb, "QUESTION_SET_V3_LIVE", False)
        assert gb.question_set_version({"scheduled_at": "2027-02-18T17:15:00Z"}) == 2

    def test_what_the_second_reader_found_reaches_the_set(self, monkeypatch):
        seen = {}
        monkeypatch.setattr(gb, "llm", lambda prompt, **k: seen.update(prompt=prompt, **k) or json.dumps(SET))
        gb.write_questions({"show": "nerra_voices"}, self.APP, "They build pumps.", version=3, model="")
        assert "Runs 40 pumps" in seen["prompt"] and "the night they failed" in seen["prompt"]
        assert "1. Water\n2. Farms" in seen["prompt"] and "{{" not in seen["prompt"]

    def test_a_better_model_that_fails_costs_nobody_their_questions(self, monkeypatch):
        used = []

        def answer(prompt, model="", **k):
            used.append(model)
            if model:
                raise TimeoutError
            return json.dumps(SET)
        monkeypatch.setattr(gb, "llm", answer)
        got = gb.write_questions({"show": "nerra_voices"}, self.APP, "They build pumps.", version=3, model="some-model")
        assert used[:2] == ["some-model", ""] and [q["question"] for q in got] == [q["question"] for q in SET]


class TestTheBench:
    def test_an_arm_is_a_version_and_who_writes_it(self):
        assert qb.arm("2") == (2, "") and qb.arm("3@grok-4.7") == (3, "grok-4.7")

    def test_a_set_is_counted_in_code(self):
        p = qb.profile(SET, ["Pumps", "Farms and water"])
        assert p["questions"] == 4 and p["closed"] == 0 and p["most"] == 0
        assert p["why"] == 0.25 and p["how_known"] == 0.25
        assert p["first_topic_at"] == 1 and p["topics_reached"] == 1

    def test_neither_reader_is_told_which_set_is_which(self):
        src = (V / "question_bench.py").read_text(encoding="utf-8")
        body = src.split("def read_sets", 1)[1].split("\ndef ", 1)[0]
        assert "PLAN X" in body and "half_and_half" in body
        assert "version" not in qb.PRODUCER + qb.LISTENER.replace("two versions", "").replace("Which version", "")

    def test_the_report_counts_wins_for_the_newer_one(self):
        room = {"interview": {"guest_applications": {"topics": ["Pumps"]}}}
        zero = {c: 0 for c in qb.COUNTS}
        guests = [{"room": room, "sets": {"2": SET, "3": SET},
                   "producer": {**{k: "b" for k in qb.ASPECTS}, "counts_a": zero, "counts_b": zero},
                   "listener": {"better": w}} for w in ("b", "b", "a")]
        rep = qb.report(guests, "2", "3", {"guests": 3, "a": "2", "b": "3", "judge_model": "m", "judge_effort": "low", "cost_usd": 0})
        assert rep["won"]["listener_better"]["b"] == 2 and rep["won"]["producer_better"]["b"] == 3
        text = qb.markdown(rep)
        assert "version 3 against version 2" in text and "Pumps" not in text, "the log is public"
