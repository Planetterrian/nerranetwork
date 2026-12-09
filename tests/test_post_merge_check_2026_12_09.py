"""Dec 9 2026: the first slate on the Dec 8 repetition and fact-check passes.

SpaceX Daily Ep187 drafted 761 words, under its retry line, and the
short-script retry took it to 1,456 by re-saying each value of each item in
a sentence of its own, naming it as what it is. With "say each fact once" in
every prompt, the near-duplicate dedup could not see these: each one is short
and worded unlike the sentence it repeats. Twenty-seven of them aired.

Two layers, same rule: the retry prompts describe the shape (never a quotable
line, CLAUDE.md de-seed by shape) and ``_strip_restated_sentences`` removes
what the retry added that carries no word the last few sentences did not.
"""

from __future__ import annotations

import inspect

from engine import generator
from engine.generator import (
    _build_expansion_retry_prompt,
    _strip_restated_sentences,
)

# Shaped on what Ep187 aired: an item, then its values said again.
_DRAFT = (
    "Six orbital launches are scheduled worldwide for the week of December "
    "seventh, NASASpaceflight reports. Three Falcon 9 missions from Vandenberg "
    "headlined the manifest alongside two Chang Zheng 4B flights."
)
_RETRY = (
    _DRAFT
    + " Vandenberg is the site for those three Falcon 9 missions.\n\n"
    "NASA awarded Aitech a fifteen point four million dollar contract to build "
    "the Reactor Control Box for the SR-1 Freedom nuclear power module. "
    "The Reactor Control Box is the controller for that module. "
    "Fifteen point four million dollars is the award to Aitech.\n\n"
    "Starship Flight 16 Booster 23 rolled to Pad 2 for its static-fire test. "
    "Booster 23 is the vehicle that rolled. "
    "Pad 2 is the destination for that static-fire test."
)


class TestRestatementStrip:
    def test_strips_values_re_said_as_what_they_are(self):
        out, removed = _strip_restated_sentences(_RETRY, _DRAFT)
        assert removed == 5
        for gone in (
            "Vandenberg is the site",
            "is the controller for that module",
            "is the award to Aitech",
            "is the vehicle that rolled",
            "is the destination",
        ):
            assert gone not in out
        assert "NASA awarded Aitech" in out
        assert "rolled to Pad 2" in out

    def test_never_removes_a_sentence_the_draft_already_had(self):
        draft = "Pad 2 hosted the test. Pad 2 is the destination for that test."
        out, removed = _strip_restated_sentences(draft, draft)
        assert removed == 0 and out == draft

    def test_a_negation_is_never_a_restatement(self):
        text = (
            "The Ship reached orbit on the flight and the booster was caught. "
            "The Ship does not reach orbit on the flight."
        )
        out, removed = _strip_restated_sentences(text, "")
        assert removed == 0

    def test_a_new_word_keeps_the_sentence(self):
        text = (
            "Pad 2 hosted the static-fire test. "
            "Pad 2 hosted the static-fire test after a scrub on Tuesday."
        )
        _, removed = _strip_restated_sentences(text, "")
        assert removed == 0

    def test_fenced_blocks_pass_untouched(self):
        text = "Pad 2 hosted the test.\n```claims\nPad 2 hosted the test.\n```"
        out, removed = _strip_restated_sentences(text, "")
        assert removed == 0 and out == text

    def test_the_podcast_retry_runs_it(self):
        src = inspect.getsource(generator.generate_podcast_script)
        assert "_strip_restated_sentences(text2, text)" in src


class TestRetryPromptsNameTheShape:
    def test_every_retry_branch_bans_the_shape(self):
        for kwargs in ({}, {"narrative": True}, {"style": "deepen"}):
            prompt = _build_expansion_retry_prompt(700, 900, "D", "S", **kwargs)
            assert "re-says a number, date, place" in prompt, kwargs

    def test_no_branch_quotes_a_specimen(self):
        for kwargs in ({}, {"narrative": True}, {"style": "deepen"}):
            prompt = _build_expansion_retry_prompt(700, 900, "D", "S", **kwargs)
            for specimen in ("is the site for", "is the vehicle that",
                             "is the destination for", "is the year"):
                assert specimen not in prompt


class TestThinDaysPublishShorter:
    """The three shows the Dec 9 slate lost publish a clean short episode."""

    def test_skip_floors(self):
        from pathlib import Path

        from engine.config import load_config

        root = Path(__file__).resolve().parent.parent
        floors = {"unintended_consequences": 650, "first_principles": 720,
                  "planetterrian": 750}
        for slug, floor in floors.items():
            cfg = load_config(root / "shows" / f"{slug}.yaml")
            assert cfg.llm.min_podcast_publish_words == floor, slug
