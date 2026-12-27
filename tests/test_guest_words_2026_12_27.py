"""What a guest's words mean to the room (Dec 27 2026).

A practice hour ended with no closing round: the guest's story finished on
"it looked like they were done", the room read "we're done", and from then on
it handed her no prepared question and no time note. The deployed room has the
same rule. Read again beside forty real rooms, the hold rule had the same
weakness: every guest who had said "hang on a sec" or "give me a minute" was
telling a story or finding an example, and a hold there is minutes of silence
after an answer.

So both rules now ask where the words stand: said to her in a few words, or
inside a story. The guards drive the real scenario in a node vm.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_PATH = ROOT / "voximplant" / "scenarios" / "age_of_ai_interview.js"
SCENARIO = SCENARIO_PATH.read_text(encoding="utf-8")
SIM = ROOT / "tests" / "fixtures" / "room_sim.js"


def sim(which: str, phrases=None) -> dict:
    env = dict(os.environ)
    if phrases is not None:
        env["ROOM_SIM_PHRASES"] = json.dumps(phrases)
    res = subprocess.run(["node", str(SIM), str(SCENARIO_PATH), which],
                         capture_output=True, text=True, check=True, env=env)
    return json.loads(res.stdout)


def read(phrases: list[str]) -> list[dict]:
    return sim("phrases", phrases)["phrases"]


STOPS = [
    "We're done here.",
    "Okay, I think we are done.",
    "I have to go.",
    "Hey, Mira, let's wrap it up.",
    "Hey Mira, we ended it.",
    "Can we stop?",
    "Could we stop here, please?",
    "Shall we wrap things up?",
    # A long answer, and then a sentence to her.
    "So the second year was mostly about finding people who would stay, and "
    "paying them properly, and that is still the whole job for me today. "
    "Anyway, I think we've covered enough, and I'd like to wrap up now.",
    "It took three winters, two engineers and a loan from my brother before the "
    "thing would run through a night without somebody standing next to it. "
    "I'm sorry, I have to go.",
    # Said to her by name in one long breath, as the transcript wrote it.
    "hey Mira I think we've I think we probably got it got enough here my last "
    "comment is that it's all on the website the briefing too I believe that "
    "would be a good way to end if you want to do a final ending comment you can "
    "make it now and I'll say thank you so go ahead",
    "This feels like a good place to stop.",
    "When you're ready, let's wrap it up.",
    "Sorry, they just called me, I have to go.",
    "I'm afraid we need to stop.",
]
NOT_STOPS = [
    "One morning the crews had gone home, and it looked like they were done.",
    "They told us the machines were done.",
    "How can we stop that?",
    "So the question is how should we end it for the people who stay.",
    "It was not working for either of us, so we ended it.",
    "We walked through every page with the client, and once we're done, the "
    "client signs, and then the file goes to the city, and that is the first "
    "moment anybody outside the office has seen a single line of the plan.",
    "The foreman had this habit of standing at the gate at the end of the day, "
    "and he would look at the lot of us and say, we're done.",
    "If you want people to trust you, you say your last word in the meeting, not after it.",
    "You press the button, the agent files the form, and we're done.",
    "And then he looks at me and says, okay, we're done.",
    "At some point we have to stop, take a breath, and ask who this is for.",
    "Every spring we ask ourselves if we've got enough, and we never have.",
    "That was a good time to stop.",
    "So I told my partner, let's stop.",
]
AWAY = [
    ("Sorry, I have to take this call.", "reason"),
    ("Hang on a second, my phone's ringing.", "reason"),
    ("Hang on one second, there's somebody at the door.", "reason"),
    ("I'll be right back.", "reason"),
    ("Sorry, there's another call coming in.", "reason"),
    ("That was the year we nearly closed. Sorry, give me one second.", "no reason"),
    ("Bear with me.", "no reason"),
    ("Excuse me for one second.", "no reason"),
    # The one real guest who left: "hold on" by itself, then why.
    ("I'm sorry. Hold on. I'm just going to talk to them, somebody called me.", "reason"),
    ("Sorry, I have to take this.", "reason"),
    ("Sorry. Hang on.", "no reason"),
    ("And I'm like, hang on a second. Sorry, I have to take this call.", "reason"),
    ("Hang on a second, let me get the door.", "reason"),
]
NOT_AWAY = [
    # Told, inside a story.
    "The customer says it is broken and I go, great, and I said hang on a second, let me look.",
    "And I'm like, hang on a second, who checked these numbers?",
    "When a call is coming in the agent picks it up and books the visit.",
    # In front of a thought.
    "Give me a minute, I can think of something.",
    "If you just give me a second, I'll give you a better example.",
    "Give me a second to think about that.",
    # In front of the rest of the answer.
    "But hang on a second, that is not what the contract said at all.",
    "Bear with me, this one goes back to my first year in the mill.",
    "Hold on. That is not what the contract said at all.",
    "You have to hold on to the people who tell you no.",
    "I knew I have to take this seriously from the first week.",
    "Hang on a second, I'd call that a mistake on both sides.",
    "But hold on a second, somebody still has to check these numbers.",
    "Hang on a second, the bottom line there is that nobody paid.",
]
THINKING = [
    "Oh gosh, that's a tough one.",
    "That's a really good question.",
    "Hmm. That is a hard question, Mira.",
    "Let me think.",
    "Let me think about that for a second.",
    "Give me a second to think about that.",
    "I'd have to think about that.",
    "The first two years were mostly about paying the rent and keeping the lights "
    "on, so I never wrote any of it down. Give me a minute. I can think of something.",
]
NOT_THINKING = [
    "I have to think about cost every single day.",
    "I'd say the second launch was the hard one.",
    "That's a good question, and the honest answer is that nobody asked them.",
    "It was a good one.",
    "Let me think about the river as a customer: it never complains, it just moves, "
    "and that is how we ended up drawing the plan for the second bank.",
    "My brother did.",
]


class TestAStop:
    @pytest.mark.parametrize("line,row", list(zip(STOPS, read(STOPS))))
    def test_said_to_her_is_heard(self, line, row):
        assert row["stop"], line

    @pytest.mark.parametrize("line,row", list(zip(NOT_STOPS, read(NOT_STOPS))))
    def test_inside_a_story_is_not(self, line, row):
        assert not row["stop"], line

    def test_the_room_keeps_its_close_after_the_story(self):
        out = sim("a_story_is_not_a_stop")
        assert out["asked"] is False
        assert out["then"] is True


class TestSteppingAway:
    @pytest.mark.parametrize("case,row", list(zip(AWAY, read([a for a, _ in AWAY]))))
    def test_said_to_her_is_heard(self, case, row):
        assert row["why"] == case[1], case[0]

    @pytest.mark.parametrize("line,row", list(zip(NOT_AWAY, read(NOT_AWAY))))
    def test_a_story_or_a_thought_is_not_a_hold(self, line, row):
        assert not row["enter"], line

    def test_her_telling_them_to_take_the_call_is_a_hold(self):
        """The room could not read the guest's words then; hers were enough."""
        waits = ["Take it, Sam.", "Go ahead and take the call.", "Of course, take that call."]
        carries_on = ["Take it one step further for me.", "Take that first winter: what broke?",
                      "Would you take the call again?", "Who does take the call at two in the morning?"]
        rows = read(waits + carries_on)
        assert [r["mira_wait"] for r in rows] == [True] * len(waits) + [False] * len(carries_on)

    def test_with_no_reason_given_she_checks_in_soon(self):
        """They may only be thinking: half a minute, not three."""
        out = sim("a_hold_with_no_reason")
        assert out["entered"] is True
        assert out["checkIn"] == ["create"]
        assert out["nextIsLater"] == []
        assert out["left"] is False


class TestAMomentToThink:
    @pytest.mark.parametrize("line,row", list(zip(THINKING, read(THINKING))))
    def test_it_is_heard(self, line, row):
        assert row["thinking"], line

    @pytest.mark.parametrize("line,row", list(zip(NOT_THINKING, read(NOT_THINKING))))
    def test_an_answer_is_an_answer(self, line, row):
        assert not row["thinking"], line

    def test_she_waits_once_and_the_answer_gets_her_turn(self):
        out = sim("a_moment_to_think")
        assert "create" not in out["stillWaiting"]
        assert out["afterAnswer"].count("create") == 1
        assert out["afterTheWait"].count("create") == 1

    def test_no_words_of_theirs_reach_the_trace(self):
        for which in ("a_moment_to_think", "a_hold_with_no_reason", "a_story_is_not_a_stop"):
            told = " ".join(f"{x['e']}: {x['d']}" for x in sim(which)["trace"]).lower()
            for word in ("gosh", "argue", "river", "crews", "one second"):
                assert word not in told, (which, word)


def test_the_silence_timer_itself_is_untouched():
    """The wait is for a guest who asked for one; nobody else waits longer."""
    assert "const TURN_ASKED_TIME_MS = 5000;" in SCENARIO
    assert "const TURN_THINK_EXTRA_MS = 1500;" in SCENARIO
