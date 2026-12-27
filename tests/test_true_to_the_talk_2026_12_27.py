"""Dec 27 2026: what the show writes about a guest is read against the talk.

On ten past interviews, with every check of that morning in place, two closes
still told a guest's own story wrong: several weeks of work had become years,
and a view only Mira had put in a question was theirs. A second model reads
each sentence against the transcript and copies the words that show the fault
(``pipelines/voices/true_to_the_talk.py``). Asked twice about the same six
packages it named 22 sentences and then 20, and 17 of them were the same, so
two readers are asked at once. The guests here are made up.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT), str(ROOT / "pipelines" / "voices")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import common  # noqa: E402
import true_to_the_talk as tt  # noqa: E402

SHOW = common.get_show("nerra_voices")
APP = {"name": "Rowan Example", "title": "Baker", "organization": "Harbour Bread", "bio": "Bakes on a ferry.",
       "links": {"website": "https://rowanbakes.com"}}
TALK = ("[00:10] Mira: So the ferry taught you that ovens are a mistake?\n"
        "[00:20] Rowan: No, I would not say that. We spent three weeks carrying the loaves up by hand.\n"
        "[00:40] Rowan: A friend of mine swears the gulls can count.")
WROTE = {"notes": "Rowan spent years carrying loaves by hand. Rowan thinks ovens are a mistake.",
         "posts": {"twitter": "Rowan spent years carrying loaves by hand. {episode_url}", "titles": ["The gulls can count"]}}


@pytest.fixture()
def reader(monkeypatch):
    asked, answer = [], {"text": '{"wrong": []}'}

    def llm(prompt, **kw):
        asked.append((prompt, kw))
        said = answer["text"]
        if isinstance(said, list):          # one for each reader
            said = said.pop()
        if isinstance(said, Exception):
            raise said
        return said
    monkeypatch.setattr(common, "llm", llm)
    return asked, answer


def _read(answer, *rows, value=WROTE, transcript=TALK):
    answer["text"] = json.dumps({"wrong": list(rows)})
    return tt.Talk(transcript, SHOW, APP).not_said(value)


def test_a_sentence_comes_back_with_the_words_that_show_it(reader):
    asked, answer = reader
    found = _read(answer, {"line": 1, "tape": "We spent three weeks carrying the loaves up by hand", "fault": "weeks, not years"},
                  {"line": "4", "tape": "A friend of mine swears the gulls can count.", "fault": "a friend's story, told as known"})
    assert found == [
        {"claim": "Rowan spent years carrying loaves by hand.", "fault": "weeks, not years",
         "tape": "We spent three weeks carrying the loaves up by hand"},
        {"claim": "The gulls can count", "fault": "a friend's story, told as known",
         "tape": "A friend of mine swears the gulls can count."}]
    (prompt, kw), other = asked
    assert other == (prompt, kw), "neither reader is told what the other found"
    assert "{{" not in prompt and TALK in prompt and "Bakes on a ferry." in prompt and "https://rowanbakes.com" in prompt
    assert "[1] Rowan spent years carrying loaves by hand.\n[2] Rowan thinks ovens are a mistake.\n[3] {episode_url}" in prompt, (
        "every sentence once, and the one the posts share is not asked about twice")
    assert "nobody has told us which Rowan uses" in prompt, "what it says is wrong goes back to the writer"
    assert kw["model"] == tt.MODEL == "grok-4.7", "a pinned model, never a floating alias"


@pytest.mark.parametrize("row", [
    {"line": 1, "tape": "it took us two full decades to carry them all", "fault": "decades"},     # not on the tape
    {"line": 9, "tape": "", "fault": "no such line"},
    {"line": 0, "tape": "", "fault": "no such line"},
    {"line": "one", "tape": "", "fault": "not a number"},
    {"line": 2, "tape": "", "fault": ""},                                                          # nothing is said to be wrong
])
def test_what_shows_nothing_is_not_evidence(reader, row):
    assert _read(reader[1], row) == []


def test_there_is_nothing_to_copy_when_nobody_said_it(reader):
    (found,) = _read(reader[1], {"line": 2, "tape": "", "fault": "only Mira said it"})
    assert found["claim"] == "Rowan thinks ovens are a mistake." and found["tape"] == ""


def test_a_reader_that_fails_is_not_a_reader_that_found_nothing(reader):
    asked, answer = reader
    talk = tt.Talk(TALK, SHOW, APP)
    for broken in (RuntimeError("xAI said no"), "not json", '["a list"]', '{"wrong": [3]}', '{"faults": []}'):
        answer["text"] = broken
        assert talk.not_said(WROTE) is None
    answer["text"] = '{"wrong": []}'
    assert talk.not_said(WROTE) == [], "and it is asked again when there is another try"
    asked.clear()
    assert talk.not_said({}) == [] and not asked


def test_what_either_of_the_two_names_is_wrong(reader):
    asked, answer = reader
    weeks = {"line": 1, "tape": "We spent three weeks carrying the loaves up by hand", "fault": "weeks, not years"}
    only_mira, gulls = {"line": 2, "tape": "", "fault": "only Mira said it"}, {"line": 4, "tape": "", "fault": "a friend's story"}
    for one, other in (([weeks, gulls], [{**weeks, "tape": ""}, only_mira]), ([{**weeks, "tape": ""}, only_mira], [weeks, gulls])):
        answer["text"] = [json.dumps({"wrong": rows}) for rows in (one, other)]
        found = tt.Talk(TALK, SHOW, APP).not_said(WROTE)
        assert [row["claim"] for row in found] == [
            "Rowan spent years carrying loaves by hand.", "Rowan thinks ovens are a mistake.", "The gulls can count"]
        assert found[0]["tape"] == weeks["tape"], "the one that can show it is the one the writer is told"


def test_one_reader_that_fails_leaves_the_other(reader):
    asked, answer = reader
    for broken in (RuntimeError("xAI said no"), "not json"):
        answer["text"] = [broken, '{"wrong": [{"line": 2, "tape": "", "fault": "only Mira said it"}]}']
        (found,) = tt.Talk(TALK, SHOW, APP).not_said(WROTE)
        assert found["claim"] == "Rowan thinks ovens are a mistake."


def test_no_sentence_is_read_twice(reader):
    asked, answer = reader
    talk, wrong = tt.Talk(TALK, SHOW, APP), {"line": 1, "tape": "", "fault": "weeks, not years"}
    answer["text"] = json.dumps({"wrong": [wrong]})
    first = talk.not_said(WROTE)
    again = {**WROTE, "notes": "Rowan spent three weeks carrying loaves by hand. Rowan thinks ovens are a mistake."}
    answer["text"] = '{"wrong": []}'
    assert talk.not_said(again) == first, "the post still says it, and it is still wrong"
    assert "\n[1] Rowan spent three weeks carrying loaves by hand.\n\n" in asked[-1][0], "only what is new is asked about"
    assert len(asked) == 2 * tt.READERS


def test_the_writer_is_told_what_the_interview_has():
    row = {"claim": "Rowan spent years carrying loaves.", "fault": "Weeks, not years.", "tape": "three weeks"}
    assert tt.told(row) == ('this is not what was said: "Rowan spent years carrying loaves." (Weeks, not years; '
                            'the interview has "three weeks")')
    assert tt.told({**row, "tape": ""}).endswith("(Weeks, not years)")


def test_the_public_log_has_a_count_and_no_words(reader, caplog):
    with caplog.at_level(logging.INFO):
        _read(reader[1], {"line": 1, "tape": "three weeks", "fault": "weeks, not years"})
    assert "1 of 4 sentence(s)" in caplog.text
    assert "Rowan" not in caplog.text and "weeks" not in caplog.text
