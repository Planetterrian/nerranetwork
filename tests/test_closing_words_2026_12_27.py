"""Dec 27 2026: Mira's closing words begin another way each time.

All 36 closes written so far began on what had stayed with her and 33 went on
to the tension left open. The code now picks the way in, the one the show has
used least recently, and asks once more when a sentence still opens the way
three of the last six closes did (``pipelines/voices/closing_words.py``).

Trying it on past rooms showed that the filter for invented web addresses had
been deleting the invitation to be a guest wherever our own address was written
the way it is said, from Oct 27 on: in 5 of 13 interviews. The guests and the
closes here are made up.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
V = ROOT / "pipelines" / "voices"
for _p in (str(ROOT), str(V)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import auto_edit  # noqa: E402
import closing_words as cw  # noqa: E402
import common  # noqa: E402

SIGN_OFF = "I'm Mira. Until next time — the next voice could be yours."
INVITED = ("The Nerra Network is at nerranetwork dot com, where this show lives, and anyone with a story can apply to "
           "be a guest. ")
END = "Thanks to Rowan for the tour of the galley. " + INVITED + SIGN_OFF
OLD = ["The thing I keep is the oven on the ferry. The question left hanging is who eats the bread. " + END,
       "The thing I keep is a baker asleep at noon. The question left hanging is what a harbour is for. " + END,
       "The thing I keep is flour in the engine room. The question left hanging is who pays the pilot. " + END]
TAPE = "\n".join(f"[{m:02d}:00] Rowan Example: I bake on a ferry, and the {n} loaf goes to whoever is steering that night."
                 for m, n in enumerate(("first", "second", "third", "fourth", "fifth", "sixth") * 5))


def rows(*closes, show="nerra_voices"):
    return [{"interview_id": f"i-{n}", "narration": {"show": show, "way_in": way, "segments": [
        {"id": "intro", "text": "That's Rowan."}, {"id": "outro", "text": text}]}}
        for n, (way, text) in enumerate(closes)]


class TestTheTurn:
    def test_each_way_in_is_used_before_one_comes_back(self, monkeypatch):
        table, seen = [], []
        monkeypatch.setattr(common, "sb_select", lambda _t, _q: list(reversed(table)))
        for n in range(len(cw.WAYS_IN) + 2):
            seen.append(cw.next_way(cw.before("nerra_voices", "new")))
            table += [{**rows((seen[-1], "A close. " + END))[0], "interview_id": f"i-{n}"}]
        ways = list(cw.WAYS_IN)
        assert seen == ways + ways[:2]

    def test_only_this_shows_other_interviews_count_once_each(self, monkeypatch):
        table = rows(("a scene", "One."), ("their line", "Two."), ("the listener", "Three."))
        table[1]["interview_id"] = "i-0"                              # cut again: not another episode
        table += rows(("what comes next", "Four."), show="age_of_ai")
        monkeypatch.setattr(common, "sb_select", lambda _t, _q: table)
        assert [c["text"] for c in cw.before("nerra_voices", "i-2")] == ["One."]

    def test_an_episode_is_never_lost_to_it(self, monkeypatch):
        monkeypatch.setattr(common, "sb_select", lambda *_a: (_ for _ in ()).throw(RuntimeError("down")))
        assert cw.before("nerra_voices") == [] and cw.next_way([]) in cw.WAYS_IN and cw.worn(OLD[0], []) == []


    @pytest.mark.parametrize("kind", ["health", "money", "law"])
    def test_an_hour_about_a_body_or_a_purse_gives_no_tip(self, kind):
        ways = cw.ways_for([{"kind": "fact"}, {"kind": kind}])
        assert "the listener" not in ways and len(ways) == len(cw.WAYS_IN) - 1
        closes = [{"way": w, "text": ""} for w in cw.WAYS_IN if w != "the listener"]
        assert cw.next_way(closes, [{"kind": kind}]) == closes[-1]["way"]
        assert cw.next_way(closes, [{"kind": "fact"}]) == cw.next_way(closes) == "the listener"


class TestAWornOpening:
    CLOSES = [{"way": "", "text": t} for t in OLD]

    def test_what_three_of_them_had_is_named(self):
        new = "The thing I keep is a loaf on a ledge. Rowan bakes for nobody in particular. " + END
        assert cw.worn(new, self.CLOSES) == ["the thing i keep"]
        assert cw.worn(new, self.CLOSES[:2]) == [], "twice is not a habit"

    def test_the_sign_off_is_meant_to_be_the_same(self):
        assert cw.worn("On the ferry there is one oven and it faces the wrong way. " + END, self.CLOSES) == []


class TestTheEdit:
    def _plan(self, monkeypatch, replies, table=(), **kw):
        sent = []

        def llm(prompt, **_kw):
            sent.append(prompt)
            return json.dumps({"intro": "That's Rowan, who bakes on a ferry.", "outro": replies[min(len(sent), len(replies)) - 1]})
        monkeypatch.setattr(auto_edit, "llm", llm)
        monkeypatch.setattr(auto_edit.claims_to_check, "kept", lambda _id: [])
        monkeypatch.setattr(common, "sb_select", lambda t, _q: list(table) if t == "episode_edits" else [])
        ctx = {"run": {}, "interview": {"id": "new", "show": "nerra_voices"}, "app": {"name": "Rowan Example"},
               "package": {"transcript_raw": TAPE}}
        return auto_edit.plan(ctx, **kw), sent

    def test_the_writer_is_given_one_way_in(self, monkeypatch):
        got, sent = self._plan(monkeypatch, ["On the ferry there is one oven. " + END], rows(("a scene", OLD[0])))
        assert got["way_in"] == "their line" and cw.brief("their line") in sent[0] and "{{" not in sent[0]
        assert not any(cw.WAYS_IN[w] in sent[0] for w in cw.WAYS_IN if w != "their line") and len(sent) == 1

    def test_a_worn_opening_is_asked_for_again_once(self, monkeypatch):
        table = rows(*(("", t) for t in OLD))
        got, sent = self._plan(monkeypatch, [OLD[0], "On the ferry there is one oven. " + END], table)
        assert len(sent) == 2 and got["outro"].startswith("On the ferry")
        assert "the thing i keep; the question left hanging" in sent[1]
        got, sent = self._plan(monkeypatch, [OLD[0]], table)
        assert len(sent) == 2 and got["outro"] == OLD[0], "an edit with a worn close is still an edit"

    def test_a_close_without_its_thanks_is_asked_for_again(self, monkeypatch):
        bare = "On the ferry there is one oven. " + SIGN_OFF
        got, sent = self._plan(monkeypatch, [bare, "On the ferry there is one oven. " + END])
        assert len(sent) == 2 and "the close has no thank-you" in sent[1] and "and no invitation" in sent[1]
        assert got["outro"].endswith(END)

    def test_and_the_invitation_is_put_in_when_it_still_is_not_there(self, monkeypatch):
        got, sent = self._plan(monkeypatch, ["On the ferry there is one oven. " + SIGN_OFF])
        assert len(sent) == 2 and got["outro"] == f"On the ferry there is one oven. {cw.INVITATION} {SIGN_OFF}"

    def test_what_nobody_has_checked_decides_the_way_in(self, monkeypatch):
        table = rows(*((w, "On the ferry there is one oven. " + END) for w in cw.WAYS_IN if w != "the listener"))
        got, _sent = self._plan(monkeypatch, ["A close. " + END], table)
        assert got["way_in"] == "the listener"
        got, _sent = self._plan(monkeypatch, ["A close. " + END], table, unchecked=[{"kind": "health", "claim": "x"}])
        assert got["way_in"] != "the listener"

    def test_a_bench_can_name_the_way_in(self, monkeypatch):
        got, sent = self._plan(monkeypatch, ["A close. " + END], way_in="the listener")
        assert got["way_in"] == "the listener" and cw.WAYS_IN["the listener"] in sent[0]

    def test_it_is_kept_with_the_narration(self):
        built = (V / "auto_edit.py").read_text(encoding="utf-8").split("    narration = {\n", 1)[1].split("\n    }\n", 1)[0]
        assert '"way_in": decided.get("way_in")' in built


class TestTheInvitation:
    def test_it_goes_in_before_the_sign_off_and_only_once(self):
        got = cw.with_invitation("One oven. Thanks to Rowan. " + SIGN_OFF)
        assert got == f"One oven. Thanks to Rowan. {cw.INVITATION} {SIGN_OFF}"
        assert cw.with_invitation(got) == got and cw.missing(got) == []

    def test_one_that_forgot_the_address_is_given_that_alone(self):
        got = cw.with_invitation("One oven. Anyone with a story can apply to be a guest. " + SIGN_OFF)
        assert got.count("guest") == 1 and got.endswith(f"{cw.ADDRESS} {SIGN_OFF}")

    @pytest.mark.parametrize("said", [
        "The Nerra Network is at nerranetwork.com, where anyone with a story can apply.",
        "This is the Nerra Network, at nerranetwork dot com, and the application is open.",
        "If you have a story, come and be our guest: nerranetwork.com has the form.",
    ])
    def test_it_can_be_said_another_way(self, said):
        text = f"One oven. Thanks to Rowan. {said} {SIGN_OFF}"
        assert cw.with_invitation(text) == text and cw.missing(text) == []

    def test_the_word_apply_alone_is_not_one(self):
        assert len(cw.missing("The same lessons now apply to an entire ferry. " + SIGN_OFF)) == 2


class TestAnAddressSaidAloud:
    """``auto_edit.only_their_domains``: up to four words stand before "dot"."""
    APP = {"name": "Rowan Example", "links": {"raw": "https://www.harbour-bread.co\nhttps://x.com/rowanbakes"}}

    @pytest.mark.parametrize("sentence", [
        INVITED.strip(),
        "This show is part of the Nerra Network at nerranetwork dot com.",
        "Head over to Nerra Network dot com and read the form.",
        "You can find the bakery at harbour dash bread dot co.",
        "You can find the bakery at harbour-bread.co.",
    ])
    def test_ours_and_theirs_stay(self, sentence):
        assert auto_edit.only_their_domains(sentence + " " + SIGN_OFF, self.APP) == sentence + " " + SIGN_OFF

    @pytest.mark.parametrize("sentence", [
        "You can find the bakery at harbour bread dot com.",
        "You can find Rowan at bread by x dot com.",          # their profile on X is not that site
        "You can find the bakery at rowanbakes.com.",
    ])
    def test_a_strangers_goes(self, sentence):
        got = auto_edit.only_their_domains(f"One oven. {sentence} {SIGN_OFF}", self.APP)
        assert got == f"One oven. You can find Rowan on X; the link is in the episode notes. {SIGN_OFF}"

    def test_where_to_find_them_is_said_once(self):
        """One published close says the same line twice, the second time in the invitation's place."""
        said = "You can find Rowan on X; the link is in the episode notes."
        got = auto_edit.only_their_domains(f"One oven. {said} The bakery is at rowanbakes.com. {SIGN_OFF}", self.APP)
        assert got == f"One oven. {said} {SIGN_OFF}"


@pytest.mark.parametrize("way", cw.WAYS_IN)
def test_a_way_in_is_described_and_never_quoted(way):
    assert not re.search(r"[\"“”]|\be\.g\.|for example|such as", cw.brief(way)) and "in the transcript" in cw.brief(way)


def test_nothing_cut_from_the_episode_is_mentioned():
    """A question the guest had passed on, which the edit takes out, came back in a close as "left open"."""
    both = (V / "prompts" / "auto_edit.txt").read_text(encoding="utf-8").split("RULES FOR BOTH.", 1)[1]
    assert "a question the guest passed on" in both and "what most people do or think" in " ".join(both.split())
    assert all("passed on" in cw.brief(way) and "most people" not in cw.brief(way) for way in cw.WAYS_IN)


def test_the_prompt_no_longer_hands_out_the_two_headings():
    prompt = (V / "prompts" / "auto_edit.txt").read_text(encoding="utf-8")
    close = prompt.split("THE CLOSE (", 1)[1].split("YOU CAN SHAPE HOW A LINE LANDS", 1)[0]
    assert "- {{way_in}}\n" in close
    assert "stayed with you" not in close and "tension" not in close and "My thanks to" not in close
    assert 'End with EXACTLY: "I\'m Mira. Until next time — the next voice could be yours."' in close
