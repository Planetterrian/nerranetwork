"""No generated picture shows a real person (engine.picture_people)."""

import re

import pytest

from engine.picture_people import ONE, RULE, SEVERAL, anonymise, names_a_person

# Briefs the picture editor really wrote between September and December 2026.
PEOPLE = [
    ("Elon Musk seated at a wooden desk signing papers in a high-rise office",
     "A person seen from behind seated at a wooden desk signing papers in a high-rise office"),
    ("Wide shot of Vice President Vance addressing executives around a polished table",
     "Wide shot of a person seen from behind addressing executives around a polished table"),
    ("Ukrainian President Zelenskyy seated beside a Starlink terminal",
     "A person seen from behind seated beside a Starlink terminal"),
    ("Tesla CEO Elon Musk sits at a table with a microphone in a studio",
     "A person seen from behind sits at a table with a microphone in a studio"),
    ("NASA astronaut Victor Glover seated at a desk signing documents",
     "NASA astronaut seen from behind seated at a desk signing documents"),
    ("Simon Willison at a wooden desk typing on a laptop",
     "A person seen from behind at a wooden desk typing on a laptop"),
    ("Dan Ives and Jensen Huang reviewing papers across a desk",
     "People seen from behind reviewing papers across a desk"),
    ("Putin seated at a long desk facing rows of journalists",
     "A person seen from behind seated at a long desk facing rows of journalists"),
    # A headline used as a prompt when the editor's call failed.
    ("Trump says he will sign the chip-export bill",
     "A person seen from behind says he will sign the chip-export bill"),
    ("Elon Musk's hands signing a contract", "Hands signing a contract"),
    ("Trump, Putin and Xi Jinping shaking hands", "People seen from behind shaking hands"),
]

THINGS = [
    "Falcon Heavy standing at a launch pad under floodlights",
    "Rocket booster on the Kennedy Space Center launch pad at dawn",
    "A prototype Ford electric pickup truck on a highway",
    "Jupiter and Mars close together in the constellation Leo",
    "A wide aerial view of Lake Powell's shrunken waterline",
    "Trump Tower lit at night",
    "King Charles III Sea Ice Trail under grey cloud",
    "General Motors assembly line with workers at a table",
    "Hands signing papers on a boardroom table",
    "Boston Dynamics engineers at a desk",
    "President's Day sale signs in a shop window",
    "Delegates seated in a wide assembly hall",
]


@pytest.mark.parametrize("brief,expected", PEOPLE)
def test_a_named_person_becomes_nobody_in_particular(brief, expected):
    assert anonymise(brief) == expected
    assert names_a_person(brief)
    assert not names_a_person(expected), "running twice changes nothing more"


@pytest.mark.parametrize("brief", THINGS)
def test_a_thing_or_a_place_is_left_alone(brief):
    assert anonymise(brief) == brief
    assert not names_a_person(brief)


def test_empty_text_is_fine():
    assert anonymise("") == ""
    assert anonymise(None) == ""


def test_every_picture_prompt_goes_through_it():
    from engine import hook_short_motion, long_form_motion, thumbnail_v2
    from engine.grok_imagine import build_image_prompts

    name = "Elon Musk seated at a desk signing papers"
    prompts = build_image_prompts(hook="Musk signs the papers", image_queries=["rocket factory floor"],
                                  scene_briefs=[name], count=4)
    prompts += build_image_prompts(hook="Musk signs the papers", image_queries=["rocket factory floor"],
                                   count=2)
    prompts += [
        thumbnail_v2.headline_image_prompt("Musk signs the papers"),
        hook_short_motion.motion_prompt(name, ""),
        hook_short_motion.animate_prompt("", "Musk signs the papers"),
        long_form_motion.animate_prompt(name, ""),
    ]
    assert len(prompts) >= 7
    for p in prompts:
        assert "Musk" not in p, p


def test_the_editor_is_told_and_its_answer_is_checked(monkeypatch):
    import json

    from engine import generator, scene_briefs, story_body

    asked = []
    answer = ["Elon Musk seated at a wooden desk signing papers in a tall office",
              "Two rocket stages standing on recovery pads beside the ocean at dusk"]

    def fake(prompt, **_kw):
        asked.append(prompt)
        nested = "arrays of strings" in prompt
        return json.dumps([answer] if nested else answer), {}

    monkeypatch.setattr(generator, "_call_grok", fake)
    briefs = scene_briefs.generate_scene_briefs(
        ["Musk signs the financing papers in New York", "Both Starship stages are recovered"])
    shots, written = story_body.generate_shot_briefs([("Musk signs the financing papers", 2)])
    assert len(asked) == 2 and written
    for prompt in asked:
        assert RULE in prompt
        assert "unless the story is about" not in prompt
    for text in [*briefs, *shots[0]]:
        assert "Musk" not in text
    assert briefs[0].lower().startswith(ONE)


def test_an_old_picture_of_a_real_person_is_never_used_again():
    from engine.gallery_library import _candidate_entries

    row = {"show_slug": "spacex", "intended_use": "segment_card", "original_url": "https://x/y.png",
           "episode_id": "ep1", "episode_date": "2026-12-01"}
    manifest = {"images": [
        {**row, "image_id": "a", "prompt": "Elon Musk seated at a desk, cinematic"},
        {**row, "image_id": "b", "prompt": "Falcon 9 lifting off at twilight, cinematic"},
    ]}
    kept = _candidate_entries(manifest, "spacex", intended_use="segment_card",
                              exclude_episode_id=None, min_episode_date=None, max_episode_date=None)
    assert [e["image_id"] for e in kept] == ["b"]


def test_the_rule_quotes_no_scene_and_no_name():
    """A described shape: a quotable line would come back in the briefs."""
    assert not re.search(r"[A-Z]", RULE)
    assert SEVERAL and ONE
