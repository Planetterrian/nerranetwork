"""Dec 27 2026: what Mira says around an interview is checked part by part.

Asked the way the pipeline asks, on ten past rooms, three introductions never
said the show's name or hers, three closes thanked nobody after a second try,
and after an hour about health the close said what a movement does for a body.
The second try wrote the whole plan again, the cut with it. Now a part with
something wrong is asked for again by itself, and what must be heard is put in
(``pipelines/voices/mira_says.py``). The guests and the words here are made up.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
V = ROOT / "pipelines" / "voices"
for _p in (str(ROOT), str(V)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import claims_to_check as ck  # noqa: E402
import closing_words as cw  # noqa: E402
import common  # noqa: E402
import mira_says as ms  # noqa: E402

LEAD = "Rowan Example bakes for whoever is steering."
INTRO = "That's Rowan, who bakes on a ferry. This is Nerra Voices, and I'm Mira, an AI. Rowan has one oven. Let's begin."
OPENING = "Rowan has one oven, and it faces the wrong way."
THANKS = "Thanks to Rowan for the tour of the galley."
CLOSE = {"opening": OPENING, "thanks": THANKS, "find_them": "", "invitation": cw.INVITATION}
HEALS = "The bread clears a cough in a week."
HEALTH = [{"at": "02:14", "kind": "health", "claim": "Seawater cured a cough"}]


def plan(**over):
    return {"start_sec": 30.0, "end_sec": 2400.0, "drop": [], "intro": INTRO, "outro": dict(CLOSE),
            "cold_open": {"from_sec": 60, "to_sec": 72, "quote": "I bake for whoever is steering.", "lead": LEAD}, **over}


@pytest.fixture()
def room(monkeypatch):
    """A room whose second reader names every sentence with "cough" in it."""
    read = []

    def ours(lines, found, _show, _guest):
        read.append(list(lines))
        return [{"claim": line, "kind": ""} for line in lines if "cough" in line] if found else []
    monkeypatch.setattr(ck, "ours", ours)

    def make(show="nerra_voices", unchecked=(), closes=(), talk=None, **app):
        r = ms.Room(show=common.get_show(show), app={"name": "Rowan Example", **app}, cohost="Pat Host", closes=closes,
                    unchecked=list(unchecked), theirs=lambda s: s == "I bake for whoever is steering.", talk=talk)
        return r
    make.read = read
    return make


def writer(*replies):
    told = []

    def write(text):
        told.append(text)
        got = replies[min(len(told), len(replies)) - 1]
        if isinstance(got, BaseException):
            raise got
        return got if isinstance(got, str) else json.dumps(got)
    write.told = told
    return write


class TestEachPartByItself:
    def test_a_plan_with_nothing_wrong_is_asked_for_once(self, room):
        write = writer({})
        got = ms.mended(plan(), room(), write)
        assert write.told == [] and got["outro"] == f"{OPENING} {THANKS} {cw.INVITATION} {cw.SIGN_OFF}"
        assert got["intro"] == INTRO and got["cold_open"]["lead"] == LEAD

    def test_only_what_is_wrong_is_written_again(self, room):
        write = writer({"outro": CLOSE, "intro": "That's a different introduction.", "start_sec": 900})
        got = ms.mended(plan(outro={**CLOSE, "thanks": ""}), room(), write)
        (told,) = write.told
        assert OPENING in told and "it has no thank-you" in told, "what she said, and what is wrong with it"
        assert INTRO not in told and '"intro"' not in told and '"lead"' not in told
        assert THANKS in got["outro"] and got["intro"] == INTRO and got["start_sec"] == 30.0, "the cut is not asked again"

    def test_two_things_wrong_are_one_question(self, room):
        write = writer({"lead": LEAD, "outro": CLOSE})
        bad = plan(outro={**CLOSE, "opening": "They have one oven."})
        bad["cold_open"]["lead"] = "He bakes for whoever is steering."
        got = ms.mended(bad, room(), write)
        assert len(write.told) == 1 and got["cold_open"]["lead"] == LEAD and got["outro"].startswith(OPENING)
        assert "begins without saying whose words" in write.told[0] and "he or she" in write.told[0]

    @pytest.mark.parametrize("second", [
        "no json", "[]", TimeoutError("slow"), {"intro": ""}, {"intro": "That's Rowan. Something else, and no better."}])
    def test_one_that_comes_back_no_better_stays_as_it_was(self, room, second):
        lost = "That's Rowan, who bakes on a ferry. Let's begin."
        got = ms.mended(plan(intro=lost), room(), writer(second))
        assert got["intro"] == lost and got["end_sec"] == 2400.0

    def test_one_that_is_better_and_not_right_is_kept(self, room):
        got = ms.mended(plan(intro="Rowan bakes."), room(), writer({"intro": "That's Rowan. I'm Mira, an AI."}))
        assert got["intro"] == "That's Rowan. I'm Mira, an AI."


class TestWhoIsSpeaking:
    @pytest.mark.parametrize("show, intro, gone", [
        ("nerra_voices", INTRO, 0),
        ("nerra_voices", "That's Rowan. This is Nerra Voices. Let's begin.", 1),
        ("nerra_voices", "That's Rowan. I'm Mira, an artificial intelligence. Let's begin.", 1),
        ("nerra_voices", "That's Rowan. Let's begin.", 2),
        # The other show's own name says AI, and does not say that she is one.
        ("age_of_ai", "That's Rowan. This is The Age of AI, and I'm Mira.", 1),
        ("age_of_ai", "That's Rowan. This is The Age of AI. I'm Mira, the AI who asks.", 0)])
    def test_the_show_and_that_she_is_an_ai_are_said(self, show, intro, gone):
        name = common.get_show(show).name
        assert len(ms.unsaid(intro, name)) == gone
        said = ms.with_the_show(intro, name)
        assert ms.unsaid(said, name) == {} and (said == intro) is (gone == 0)
        assert said.startswith("That's Rowan") and said.endswith(intro.rsplit(". ", 1)[-1])

    def test_it_is_put_in_after_the_guest_is_named(self, room):
        got = ms.finished(plan(intro="That's Dr. Rowan Example, who bakes. Rowan has one oven."), room(), str)
        assert got["intro"] == ("That's Dr. Rowan Example, who bakes. This is Nerra Voices, from the Nerra Network. "
                                "I'm Mira, an AI. Rowan has one oven.")


class TestWhatIsNotHersToSay:
    def test_a_sentence_like_the_ones_nobody_checked_is_written_again(self, room):
        r, write = room(unchecked=HEALTH), writer({"outro": CLOSE})
        got = ms.mended(plan(outro={**CLOSE, "opening": f"{OPENING} {HEALS}"}), r, write)
        assert f"not the show's to say, however it is attributed: {HEALS}" in write.told[0]
        assert HEALS not in got["outro"]

    def test_the_writer_hears_of_every_sentence_that_would_be_taken_out(self, room):
        """A close lost its whole opening to the list of what nobody had checked; the writer was never told."""
        listed = [{"at": "03:40", "kind": "fact", "claim": "Rowan's loaves are sold in forty harbours"}]
        opening, r = "Rowan's loaves are sold in forty harbours now.", room(unchecked=listed)
        write = writer({"outro": CLOSE})
        got = ms.mended(plan(outro={**CLOSE, "opening": opening}), r, write)
        assert opening in write.told[0].split("not the show's to say", 1)[1]
        assert ms.finished(got, r, str)["outro"].startswith(OPENING), "hers again, not a close with its start cut off"

    def test_and_taken_out_when_it_is_still_there(self, room):
        r = room(unchecked=HEALTH)
        got = ms.finished(ms.mended(plan(outro={**CLOSE, "opening": f"{OPENING} {HEALS}"}), r, writer("no")), r, str)
        assert got["outro"] == f"{OPENING} {THANKS} {cw.INVITATION} {cw.SIGN_OFF}"

    def test_whose_voice_it_is_survives_that(self, room):
        first = "That's Rowan, whose bread clears a cough."
        got = ms.finished(plan(intro=f"{first} {INTRO.split('. ', 1)[1]}", cold_open={"lead": HEALS}), room(unchecked=HEALTH), str)
        assert got["intro"].startswith("That's Rowan Example. This is Nerra Voices") and "cough" not in got["intro"]
        assert got["cold_open"]["lead"] == "My guest is Rowan Example."

    def test_no_sentence_is_read_twice(self, room):
        r = room(unchecked=HEALTH)
        ms.finished(ms.mended(plan(outro={**CLOSE, "thanks": ""}), r, writer({"outro": CLOSE})), r, str)
        lines = [line for asked in room.read for line in asked]
        assert len(lines) == len(set(lines)) and THANKS in lines and "" not in lines


class TestWhatWasNotSaid:
    """Two of ten closes told a guest's own story wrong, with every other check in place."""

    YEARS = "Rowan carried the loaves up by hand for years."

    @pytest.fixture()
    def talk(self):
        class Talk:
            def not_said(self, parts):
                return [{"claim": s, "fault": "weeks, not years", "tape": "three weeks"}
                        for text in parts.values() for s in ck.sentences_of(text) if "year" in s.lower()]
        return Talk()

    def test_it_is_written_again_with_the_words_that_show_it(self, room, talk):
        right = {**CLOSE, "opening": self.YEARS.replace("years", "three weeks")}
        write = writer({"outro": right})
        got = ms.mended(plan(outro={**CLOSE, "opening": self.YEARS}), room(talk=talk), write)
        assert f'this is not what was said: "{self.YEARS}" (weeks, not years; the interview has "three weeks")' in write.told[0]
        assert ms.finished(got, room(talk=talk), str)["outro"].startswith(right["opening"])

    def test_the_same_thing_in_other_words_is_asked_for_once_more(self, room, talk):
        """Told that nobody had said a line, the writer changed its verb. Taking it out left "My guest is ..."."""
        worded = "Year after year Rowan carried the loaves up by hand."
        right = {**CLOSE, "opening": self.YEARS.replace("years", "three weeks")}
        write = writer({"outro": {**CLOSE, "opening": worded}}, {"outro": right}, {"outro": CLOSE})
        got = ms.mended(plan(outro={**CLOSE, "opening": self.YEARS}), room(talk=talk), write)
        assert len(write.told) == ms.ASKS == 2, "and no more than that"
        assert worded not in write.told[0] and worded in write.told[1] and self.YEARS in write.told[1]
        assert ms.ANOTHER not in write.told[0] and ms.ANOTHER in write.told[1], "a third wording of it is no better"
        assert got["outro"].startswith(right["opening"])

    def test_what_came_back_better_is_what_is_written_again(self, room, talk):
        half = {**CLOSE, "opening": self.YEARS}
        write = writer({"outro": half}, {"outro": CLOSE})
        got = ms.mended(plan(outro={**half, "thanks": ""}), room(talk=talk), write)
        assert THANKS not in write.told[0] and THANKS in write.told[1], "the one with the thank-you in it"
        assert got["outro"].startswith(OPENING)

    def test_and_left_out_when_it_is_still_there(self, room, talk):
        said = plan(intro=f"{self.YEARS} This is Nerra Voices, and I'm Mira, an AI.", outro={**CLOSE, "opening": self.YEARS},
                    cold_open={"from_sec": 60, "to_sec": 72, "lead": self.YEARS})
        r = room(talk=talk)
        got = ms.finished(ms.mended(said, r, writer("no")), r, str)
        assert got["intro"] == "That's Rowan Example. This is Nerra Voices, and I'm Mira, an AI."
        assert got["outro"] == f"{THANKS} {cw.INVITATION} {cw.SIGN_OFF}"
        assert got["cold_open"]["lead"] == "My guest is Rowan Example."

    def test_a_talk_that_could_not_be_read_changes_nothing(self, room):
        class Talk:
            def not_said(self, _parts):
                return None
        write = writer({})
        got = ms.finished(ms.mended(plan(), room(talk=Talk()), write), room(talk=Talk()), str)
        assert got["intro"] == INTRO and write.told == []


def test_no_address_but_the_guests_own_is_read_out(room):
    got = ms.finished(plan(), room(), lambda text: text.replace("oven", "stove"))
    assert "stove" in got["intro"] and "stove" in got["outro"] and "oven" not in got["intro"] + got["outro"]


def test_a_plan_without_a_clip_is_one(room):
    for clip in (None, {}, {"from_sec": 1, "to_sec": 9}):
        got = ms.finished(ms.mended(plan(cold_open=clip), room(unchecked=HEALTH), writer({})), room(), str)
        assert not (got["cold_open"] or {}).get("lead") and got["intro"] == INTRO


def test_the_public_log_has_no_words_in_it(room, caplog):
    caplog.set_level(logging.DEBUG)
    r = room(unchecked=HEALTH)
    ms.finished(ms.mended(plan(outro={**CLOSE, "opening": HEALS, "thanks": ""}), r, writer({"outro": CLOSE})), r, str)
    assert "asked again for 1 of the 3 things Mira says; 1 came back better" in caplog.text
    assert "cough" not in caplog.text and "Rowan" not in caplog.text and "oven" not in caplog.text


def test_the_writer_is_told_that_her_question_is_not_their_view():
    """A premise of hers was written up as the guest's position, where the guest had put it right."""
    both = " ".join((V / "prompts" / "auto_edit.txt").read_text(encoding="utf-8").split("RULES FOR BOTH.", 1)[1].split())
    assert "What you put to them in a question, or said back to them, or thanked them for in the room is yours" in both
    assert "weeks stay weeks" in both, "several weeks of a guest's work were years in one of ten closes"
    for name in ("03_episode_notes", "06_social_copy", "07_generate_callouts", "08_newsletter_draft"):
        told = (V / "prompts" / "editorial_passes" / f"{name}.txt").read_text(encoding="utf-8")
        assert "What Mira puts in a question is hers: the guest's view is the answer" in told, name
        assert "A story they had from somebody else is told as one" in told, name
    for name in ("03_episode_notes", "06_social_copy", "08_newsletter_draft"):
        assert "slip of grammar" in (V / "prompts" / "editorial_passes" / f"{name}.txt").read_text(encoding="utf-8"), name
