"""Dec 27 2026: the line under an interview's title is what the guest said.

On all 25 published interviews it was the plan written before the room opened:
the page's headline, the front page's, the email's, and what the YouTube title
was written from. The four writers of an episode's copy were also handed the
plan as "the thesis", and one set of notes stated a piece of it nobody had
said. The guests here are made up.
"""

from __future__ import annotations

import datetime as dt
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

import publish_episode as pe  # noqa: E402

PLAN = "How a bakery on a ferry outlasts the harbour it was built to serve."
HOOK = "Rowan Example fed sixty loaves a night to the gulls before anybody asked why."
NOTES = ("Dr. Rowan Example sold the first loaf from a lifeboat in the U.S. Navy yard. The oven came later.\n\n"
         "- A second thing.\n- A third.")


class TestWhereItComesFrom:
    def test_the_one_written_from_the_talk(self):
        copy = {"hook": f"  {HOOK} ", "twitter": "x"}
        assert pe.episode_hook({"social_copy": copy, "episode_notes": NOTES}, PLAN, ["A title from the talk itself"]) == HOOK
        assert pe.episode_hook({"social_copy": json.dumps(copy)}, PLAN) == HOOK

    def test_an_older_episode_has_the_first_sentence_of_its_notes(self):
        first = "Dr. Rowan Example sold the first loaf from a lifeboat in the U.S. Navy yard."
        for copy in (None, "not json", {"twitter": "x"}, {"hook": ""}, {"hook": "Too short."}, {"hook": "long " * 60}):
            assert pe.episode_hook({"social_copy": copy, "episode_notes": "## Summary\n\n" + NOTES}, PLAN) == first

    @pytest.mark.parametrize("first", [
        "Rowan Example left Harbour Bread Inc. with one oven and a lifeboat to put it in.",
        "Rowan Example weighed No. 4 flour against sea water and kept the sea water.",
        "Rowan Example asked J. T. Baker for a bigger oven.",
        "Rowan Example paid $1.5 million for a ferry that would not start!",
    ])
    def test_an_abbreviation_does_not_end_it(self, first):
        assert pe.episode_hook({"episode_notes": first + " The oven came later."}, PLAN) == first

    @pytest.mark.parametrize("about_the_episode", [
        "The most surprising thing Rowan Example said is that the gulls slept through it all.",
        "Rowan Example surprised listeners by saying that bread is mostly a way to stay awake.",
        "In this episode Rowan Example explains how a bakery on a ferry keeps its yeast alive.",
    ])
    def test_a_sentence_about_the_episode_is_not_one_from_it(self, about_the_episode):
        pkg = {"episode_notes": about_the_episode + " More."}
        assert pe.episode_hook(pkg, PLAN, ["What does a ferry do with sixty loaves?"]) == "What does a ferry do with sixty loaves?"
        assert pe.episode_hook(pkg, PLAN) == PLAN, "the plan is what is left"

    def test_nothing_at_all_is_an_empty_line(self):
        assert pe.episode_hook({}) == "" and pe.episode_hook(None) == ""


class TestWhereItGoes:
    def _page(self, hook, notes=NOTES):
        from shows import get_show
        path = pe.write_episode_digest(get_show("nerra_voices"), 99, dt.date(2026, 12, 27), "Ep99", {"episode_thesis": PLAN},
                                       {"name": "Rowan Example"}, {"episode_notes": notes}, "https://audio/x.mp3", hook=hook)
        try:
            return path.read_text(encoding="utf-8")
        finally:
            path.unlink()

    def test_the_page_prints_it_and_not_the_plan(self):
        page = self._page(HOOK)
        assert f"> **{HOOK}**" in page and PLAN not in page
        assert "**What You Need to Know:** Dr. Rowan Example sold" in page

    def test_and_never_the_same_sentence_twice(self):
        first = pe.episode_hook({"episode_notes": NOTES})
        page = self._page(first)
        assert page.count(first) == 1 and "**What You Need to Know:** The oven came later." in page
        assert "What You Need to Know" not in self._page(first, notes=first + "\n\n- A second thing.")

    def test_every_surface_is_given_the_same_line(self):
        src = (V / "publish_episode.py").read_text(encoding="utf-8")
        publish = src.split("def publish_one", 1)[1].split("\ndef ", 1)[0]
        assert "episode_thesis" not in publish and "plan = plan_of(run, interview)" in publish
        for used in ('"hook": hook,', "audio_url, hook=hook)", "today, hook, digest_path)", "thesis=hook, "):
            assert used in publish, used

    def test_a_page_written_again_keeps_the_line_it_was_published_with(self):
        src = (V / "publish_episode.py").read_text(encoding="utf-8")
        assert 'hook=entry.get("hook") or "")' in src.split("def refresh_post", 1)[1].split("\ndef ", 1)[0]


class TestThePlanIsOnlyThePlan:
    PASSES = V / "prompts" / "editorial_passes"

    def test_no_writer_is_told_it_is_what_the_episode_was_about(self):
        told = [p for p in self.PASSES.glob("*.txt") if "{{episode_thesis}}" in p.read_text(encoding="utf-8")]
        assert len(told) == 4
        for path in told:
            text = path.read_text(encoding="utf-8")
            assert re.search(r"planned to be about, written before the room opened \(blank when the guest left early\): \{\{episode_thesis\}\}\n"
                             r"Write about what was said\. A subject that was planned and is not in the transcript stays out\.", text), path.name
            assert "hesis +" not in text and "Episode thesis" not in text

    def test_the_writers_of_a_room_cut_short_are_not_given_it(self):
        from guest_thanks import plan_of
        interview = {"duration_min": 60, "episode_thesis": PLAN}
        assert plan_of({"duration_sec": 3300}, interview) == PLAN and plan_of({"duration_sec": 380}, interview) == ""
        assert plan_of({"duration_sec": 380}, {}) == ""
        src = " ".join((V / "post_interview.py").read_text(encoding="utf-8").split())
        assert ('measured = {**run, "duration_sec": int(duration), "grok_session_log": session_log} package = run_editorial_passes( '
                'transcript, {**interview, "episode_thesis": plan_of(measured, interview)}, app)') in src, "the room just measured"

    def test_the_posts_pass_writes_the_line(self):
        from validators.schema_validators import validate_pass_output
        prompt = (self.PASSES / "06_social_copy.txt").read_text(encoding="utf-8")
        assert '"hook_quote": "...", "hook": "..."}' in prompt and "- hook: the one sentence printed under the title" in prompt
        assert "how many are the guest's, never Mira's" in prompt and "never what something did for a body" in prompt
        good = {"twitter": "a {episode_url}", "linkedin": "b {episode_url}", "instagram": "c"}
        validate_pass_output("social_copy", {**good, "hook": HOOK})
        validate_pass_output("social_copy", good)
        with pytest.raises(ValueError):
            validate_pass_output("social_copy", {**good, "hook": ["x"]})


class TestTheLineIsTheGuestsOwn:
    """Of the first ten written, one had somebody waking at six who had been up
    until six, and one gave a number only Mira had said."""
    TAPE = ("[00:10] Mira: You have baked on that ferry for thirty years. What did the first night look like?\n"
            "[00:20] Rowan: I was up until six, because the gulls had eaten the first sixty loaves on the deck.\n"
            "[00:40] Rowan: So I baked them again, and nobody asked me why.")
    QUOTE = "I was up until six, because the gulls had eaten the first sixty loaves on the deck."

    def _fault(self, line, quote=QUOTE):
        from edit_transcript import line_fault
        return line_fault(line, quote, self.TAPE)

    def test_from_their_words_and_with_their_numbers(self):
        assert self._fault("Rowan Example was up until 6 baking the 60 loaves the gulls had eaten.") == ""
        assert self._fault("Rowan Example baked every loaf twice on the first night.") == ""
        assert self._fault("Rowan Example baked them again.", "so I baked them again and nobody asked me why") == ""

    @pytest.mark.parametrize("quote", ["", "I was up until", "What did the first night look like?",
                                       "The gulls taught me more about bread than any harbour did."])
    def test_words_the_guest_did_not_say_are_no_ground_for_it(self, quote):
        assert "quote" in self._fault("Rowan Example was up until six.", quote)

    def test_nor_is_a_number_of_miras(self):
        assert "number" in self._fault("Rowan Example has baked on a ferry for thirty years.")

    def _pass(self, monkeypatch, *replies):
        import post_interview
        sent = []

        def llm(prompt, **_kw):
            sent.append(prompt)
            return json.dumps({"twitter": "a {episode_url}", "linkedin": "b {episode_url}", "instagram": "c",
                               **replies[min(len(sent), len(replies)) - 1]})
        monkeypatch.setattr(post_interview, "llm", llm)
        got = post_interview.run_editorial_passes(self.TAPE, {"id": "i", "show": "nerra_voices"}, {"name": "Rowan Example"},
                                                  only=("social_copy",), unchecked=[])
        return got["social_copy"], sent

    def test_the_pass_is_asked_again_and_the_quote_is_kept_nowhere(self, monkeypatch):
        good = {"hook": "Rowan Example was up until six baking the first sixty loaves again.", "hook_quote": self.QUOTE}
        copy, sent = self._pass(monkeypatch, good)
        assert len(sent) == 1 and copy["hook"] == good["hook"] and "hook_quote" not in copy
        copy, sent = self._pass(monkeypatch, {**good, "hook": "Rowan Example has baked for thirty years."}, good)
        assert len(sent) == 2 and "a number in it that the guest never says" in sent[1] and copy["hook"] == good["hook"]

    def test_one_that_stays_wrong_is_not_printed(self, monkeypatch):
        copy, sent = self._pass(monkeypatch, {"hook": "Rowan Example has baked for thirty years.", "hook_quote": self.QUOTE})
        assert len(sent) == 2 and copy["hook"] == "" and copy["linkedin"] == "b {episode_url}"
        assert pe.episode_hook({"social_copy": copy, "episode_notes": NOTES}, PLAN).startswith("Dr. Rowan Example sold")
