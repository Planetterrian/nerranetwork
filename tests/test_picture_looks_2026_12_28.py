"""Dec 28 2026: the machines the image model has never seen are described to it.

One Tesla Short held a grey, a black and a gold four-door saloon, all of them
"Cybercab"; a Powerwall was a black television and a Starlink terminal a
billboard on two posts (``engine/picture_looks.py``). What it knows by another
name is called by that one.
"""
from __future__ import annotations

import base64
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import grok_imagine, scene_briefs  # noqa: E402
from engine.config import load_config  # noqa: E402
from engine.picture_looks import (  # noqa: E402
    _INSIDE_A_CYBERCAB,
    LOOKS,
    drawn_as_it_looks,
    with_looks,
)

STYLE = ", press photograph, natural light"


def _said(scene: str) -> str:
    """What is said after the scene."""
    out = with_looks(scene + STYLE)
    return out[len(scene + STYLE):] if out.startswith(scene + STYLE) else out


@pytest.mark.parametrize("scene, looks", [
    ("Cybercabs lined up at a service center in morning light", "two-seat coupe in glossy gold"),
    ("Close view of the empty Cybercab's front seats", "The cabin of a Cybercab"),
    ("A robot wiping the seats inside a parked Cybercab", "The cabin of a Cybercab"),
    ("Buyers look over the interior of a parked Cybercab", "The cabin of a Cybercab"),
    ("Two Powerwall units on a snowy house", "slim, plain white cabinet"),
    ("Rows of Megapacks beside a harbor", "white steel cabinet"),
    ("Several Optimus humanoid robots folding shirts", "plain glossy black face"),
    ("Starlink user terminals near a wetland", "flat white rectangle"),
])
def test_a_machine_it_has_never_seen(scene, looks):
    said = _said(scene)
    assert said.startswith(". ") and looks in said and said.count(". ") == 1


def test_the_factory_is_not_the_cabin():
    scene = "Interior of the Texas plant at midday with open floor for the Cybercab"
    assert "two-seat coupe" in _said(scene) and _INSIDE_A_CYBERCAB not in _said(scene)


def test_two_machines_in_one_picture():
    said = _said("An Optimus robot walking past a Cybercab")
    assert "two-seat coupe" in said and "glossy black face" in said


@pytest.mark.parametrize("scene", [
    "A Model Y robotaxi on an Austin street", "A machine cutting small metal Optimus gears",
    "Two Starlink satellites passing over the Pacific", "Raptor engines on a test stand", "",
])
def test_everything_else_is_sent_as_it_is(scene):
    assert with_looks(scene) == scene


def test_no_shows_own_subjects_are_touched_unless_they_name_one():
    named = re.compile("cybercab|powerwall|megapack|optimus|starlink", re.I)
    for path in sorted((ROOT / "shows").glob("*.yaml")):
        if path.name.startswith("_") or path.name == "network_meta.yaml":
            continue
        for query in load_config(path).youtube.image_queries or []:
            assert named.search(query) or with_looks(query) == query, (path.name, query)


def test_a_dish_is_drawn_round_so_it_is_called_a_terminal():
    sent = with_looks("Starlink satellite dishes on a school roof, a Starlink dish on a truck")
    assert sent.startswith("Starlink terminals on a school roof, a Starlink terminal on a truck. ")


@pytest.mark.parametrize("scene, sent", [
    ("Heat shield tiles on the Ship upper stage at dusk", "tiles on the Starship upper stage at dusk"),
    ("Tower arms gripping descending Ship 42 at dusk", "descending Starship upper stage at dusk"),
    ("Starship Ship 43 on a ground-test stand", "Starship upper stage on a ground-test stand"),
    ("Booster 24 rolling along a road at dusk", "Super Heavy booster rolling along a road"),
    ("Super Heavy Booster 24 on Pad 39A", "Super Heavy booster on Pad 39A"),
])
def test_a_rocket_stage_is_called_what_the_image_model_knows(scene, sent):
    """The Dec 28 SpaceX video showed a space shuttle over "the Ship"."""
    assert sent in with_looks(scene) and "Starship Starship" not in with_looks(scene)
    assert "Super Heavy Super" not in with_looks(scene)


@pytest.mark.parametrize("scene", [
    "A cargo ship leaving port", "Tankers in the Ship Channel at Houston", "Starship on the pad",
    "A nurse preparing a booster dose", "Falcon 9 Booster 1081 landing at sea",
])
def test_other_ships_and_boosters_keep_their_names(scene):
    assert with_looks(scene) == scene


def test_a_look_says_what_is_there():
    """What is said to be missing is painted, and it is one more sentence, not
    a second scene."""
    for look in [text for _, text in LOOKS] + [_INSIDE_A_CYBERCAB]:
        assert not re.search(r"\b(?:no|not|never|without|lacks?|minus)\b|less\b", look), look
        assert len(look.split()) <= 45 and not look.endswith("."), look
        assert not scene_briefs._TEXTY.search(look), look


@pytest.mark.parametrize("scene, day, shown", [
    ("A Cybercab on a wet street in Austin", "2026-12-28", False),      # a saloon
    ("A Cybercab on a wet street in Austin", "2026-12-29", True),
    ("Booster 24 rolling along a road at dusk", "2026-12-11", False),   # it had wings
    ("The SLS core stage and boosters on their pad", "2026-12-29", False),    # a Shuttle
    ("The SLS core stage and boosters on their pad", "2026-12-30", True),
    ("A Model Y on a mountain road", "2026-09-07", True),
    ("A Cybercab on a wet street in Austin", "", False),
])
def test_a_machine_drawn_before_that_is_not_shown_again(scene, day, shown):
    """One in six of Tesla's older pictures (``engine/story_library.py``)."""
    from engine import story_library

    assert drawn_as_it_looks(scene, day) is shown
    manifest = {"images": [{
        "image_id": "one", "show_slug": "tesla", "episode_id": "ep700", "episode_date": day,
        "intended_use": "segment_card", "original_url": "https://pictures.example/one.png",
        "width": 2816, "height": 1584, "prompt": scene + STYLE}]}
    config = SimpleNamespace(slug="tesla", youtube=SimpleNamespace(
        grok_image_descriptor=STYLE.strip(", "), picture_direction=""))
    assert bool(story_library.older_pictures(config, 711, manifest)) is shown


def test_the_image_model_is_told_and_the_record_is_not(tmp_path, monkeypatch):
    """The chapter matcher, the gallery and the retention report read the
    stored prompt as words about the story."""
    sent = []

    def post(payload, *_):
        sent.append(payload["prompt"])
        return SimpleNamespace(status_code=200, text="", raise_for_status=lambda: None,
                               json=lambda: {"data": [{"b64_json": base64.b64encode(b"x").decode()}]})

    monkeypatch.setenv("GROK_API_KEY", "k")
    monkeypatch.setattr(grok_imagine, "_post_image_request", post)
    prompts = grok_imagine.build_image_prompts(
        hook="h", image_queries=[], count=2, show_descriptor="press photograph",
        scene_briefs=["A Cybercab on a wet street in Austin", "A Model Y on a mountain road"])
    assert not any("two-seat coupe" in p for p in prompts)
    cover = tmp_path / "cover.jpg"
    cover.write_bytes(b"c")
    grok_imagine.fetch_scene_images_grok(
        work_dir=tmp_path, episode_num=1, prompts=prompts, fallback_cover=cover)
    assert sent[0].startswith(prompts[0]) and "two-seat coupe" in sent[0]
    assert sent[1] == prompts[1]


def test_every_picture_the_network_draws_goes_through_it():
    """One request function, which the thumbnail and the book art use too."""
    source = (ROOT / "engine" / "grok_imagine.py").read_text(encoding="utf-8")
    assert '"prompt": with_looks(prompt)' in source and source.count('"prompt": ') == 1
    for name in ("thumbnail_v2.py", "book_art.py"):
        assert "_request_one_image(" in (ROOT / "engine" / name).read_text(encoding="utf-8")


@pytest.mark.parametrize("scene, sent_as, looks", [
    ("The SLS rocket on its crawler at dawn", "The SLS rocket on its crawler", "a slimmer white booster"),
    ("NASA's Moon rocket leaving the hangar", "SLS rocket leaving the hangar", "a slimmer white booster"),
    ("Engineers beside the short stack in a tall hall", "beside the SLS short stack", "a flat top"),
    ("A core stage lifted off a barge", "A SLS core stage lifted", "four engine bells at its foot"),
])
def test_nasa_s_moon_rocket_is_orange(scene, sent_as, looks):
    """Dec 29 2026: one Short drew it as two Space Shuttles and an Ariane.
    NASA's own page says what it looks like."""
    sent = with_looks(scene + STYLE)
    assert sent_as in sent and looks in sent and "orange" in sent
    # One of the three descriptions, and never a second.
    assert sent.count("orange") == 1


@pytest.mark.parametrize("scene", ["Ariane 6 core stage on a quay in Kourou",
                                   "A Falcon Heavy core stage beside its two boosters"])
def test_another_rocket_s_stage_is_its_own(scene):
    assert with_looks(scene) == scene
