"""A long video told with the pictures its show already has
(Dec 29 2026, engine/story_library.py).

The six shows that stopped drawing a picture for every cut went back to seven
pictures a video, each up to thirteen times and three of them on a story they
had nothing to do with. Every fixture is this file's own and nothing here
touches the network.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from engine import dub_long, story_body
from engine import story_library as sl
from engine.config import YouTubeConfig, load_config

ROOT = Path(__file__).resolve().parents[1]
STYLE = "photorealistic editorial news photography"
EPISODE = 40
LENGTH = 240.0

HEADLINES = ["Voters in Portugal choose a president",
             "Tokyo factory turns to perovskite solar panels",
             "Harbour pilots in Rotterdam walk out"]
CHAPTERS = {"chapters": [
    {"startTime": 0.0, "title": HEADLINES[0]},
    {"startTime": 80.0, "title": HEADLINES[1]},
    {"startTime": 160.0, "title": HEADLINES[2]},
    {"startTime": 220.0, "title": "Closing"},
]}
DIGEST = "\n\n".join(f"**{h}**\nMore about it." for h in HEADLINES)
SAID = [
    (0, 25, "Voters in Portugal choose a president today. Then a solar factory and a harbour "
            "where pilots walked out."),
    (25, 80, "Polling stations opened early and the queues were long. The count begins at eight "
             "and the winner needs half of the votes."),
    (80, 160, "The company makes perovskite cells on glass. Its solar panels go on the roof of the "
              "plant in Tokyo, and engineers test every panel in the sun."),
    (160, 220, "Container ships wait outside the port of Rotterdam. The pilots who steer them in "
               "want longer rest, and the harbour master is talking to them."),
    (220, 240, "That is the show for today. See you tomorrow."),
]
OWN = [f"{HEADLINES[0]} People queue at a polling station",
       f"{HEADLINES[1]} A worker lifts a perovskite solar panel",
       f"{HEADLINES[2]} Pilot boats tied up in a harbour"]

PANELS = "Perovskite solar panels on a factory roof in Tokyo"
SHIPS = "Container ships at anchor outside the port of Rotterdam"


def _words():
    out = []
    for start, end, text in SAID:
        tokens = text.split() * (1 + int((end - start) * 2.2 / len(text.split())))
        tokens = tokens[:int((end - start) * 2.2)]
        step = (end - start) / len(tokens)
        out += [{"word": w, "start": start + i * step, "end": start + (i + 0.9) * step}
                for i, w in enumerate(tokens)]
    return out


def _show(**youtube) -> SimpleNamespace:
    yt = YouTubeConfig()
    for key, value in {"long_form_library_body": True, "long_form_story_body": "off",
                       "grok_image_descriptor": STYLE, **youtube}.items():
        setattr(yt, key, value)
    return SimpleNamespace(slug="show", name="Show", youtube=yt, chapters=None,
                           narrative_mode=False, episode=SimpleNamespace(output_dir="digests/show"))


def _manifest(*scenes, **fields) -> dict:
    """A gallery with one wide full-size picture of an earlier day a scene."""
    return {"images": [
        {"image_id": f"id{n}", "show_slug": "show", "episode_id": f"ep{n + 1:03d}",
         "episode_date": f"2026-11-{n + 1:02d}", "intended_use": "segment_card",
         "original_url": f"https://pictures.example/id{n}.png", "width": 2816, "height": 1584,
         "prompt": f"{scene}, {STYLE}", **fields}
        for n, scene in enumerate(scenes)]}


@pytest.fixture()
def today(tmp_path) -> list:
    """The day's own pictures, on disk as the video job has them."""
    out = []
    for n, text in enumerate(OWN):
        path = tmp_path / f"grok_{n:02d}.jpeg"
        im = Image.new("RGB", (640, 360), (30 + 40 * n, 60, 90))
        im.paste((250, 240, 40), (80 + 90 * n, 120, 170 + 90 * n, 240))
        im.save(path)
        out.append((path, text))
    return out


def _plan(show, today, tmp_path, manifest, fetch=None, **kw):
    def stored(entry):
        path = tmp_path / f"{entry['image_id']}.png"
        Image.new("RGB", (640, 360), (200, 80, 60)).save(path)
        return path

    return sl.plan(show, **{**dict(
        episode_num=EPISODE, chapters=CHAPTERS, audio_duration_s=LENGTH, headlines=HEADLINES,
        digest_text=DIGEST, words=_words(), own=today, folder=tmp_path, manifest=manifest,
        fetch=fetch or stored), **kw})


def _shown(body) -> list:
    """``(start, picture's name, framing)`` of every cut."""
    out, at = [], 0.0
    for view, seconds in body.schedule:
        out.append((at, story_body.whole_picture(view).stem, story_body.framing_of(view)))
        at += seconds
    return out


def _when(body, name) -> list:
    return [at for at, picture, _how in _shown(body) if picture == name]


class TestWhichVideos:
    def test_every_show_has_it_on(self):
        """The six whose story body Patrick turned off (his pick B of Dec 28) on
        every episode, the others on the days that draw nothing for their cuts."""
        for path in (ROOT / "shows").glob("*.yaml"):
            if not path.stem.startswith("_") and load_config(path).youtube.enabled:
                assert sl.enabled(load_config(path)), path.stem

    @pytest.mark.parametrize("variant, briefs, owned", [
        (story_body.VARIANT_CONTROL, [], True),       # the test's other days
        (story_body.VARIANT_FALLBACK, [], True),      # it broke before it drew
        (story_body.VARIANT_STORY, ["a", "b"], False),
        (story_body.VARIANT_ON, ["a", "b"], False),
    ])
    def test_not_one_with_a_new_picture_for_every_cut(self, variant, briefs, owned):
        today = story_body.StoryBody(variant=variant, briefs=briefs)
        assert sl.enabled(_show(), today) is owned
        assert sl.enabled(_show())
        assert not sl.enabled(_show(long_form_library_body=False), today)

    def test_a_control_day_told_this_way_is_not_the_first_test_s_control(self, today, tmp_path):
        """That test's control is the plan with seven pictures. Its videos since
        Dec 30 are read against the new pictures on their own."""
        from scripts.build_youtube_growth import NEW_OR_OWNED_ARMS, STORY_ARMS

        body = _plan(_show(), today, tmp_path, _manifest(PANELS, SHIPS))
        label = body.as_metric(story_body.VARIANT_CONTROL)["long_form_story_body"]
        assert label in NEW_OR_OWNED_ARMS and label not in STORY_ARMS
        assert label in story_body.VARIANTS and label not in story_body.STORY_LED
        # A plan that fell short ships the control's, and the six are in no test.
        assert "long_form_story_body" not in sl.LibraryBody(reason="x").as_metric(
            story_body.VARIANT_CONTROL)
        assert "long_form_story_body" not in body.as_metric("")
        assert "long_form_story_body" not in body.as_metric(story_body.VARIANT_FALLBACK)


class TestAnOlderPicture:
    def test_stands_where_its_words_are_said(self, today, tmp_path):
        body = _plan(_show(), today, tmp_path, _manifest(PANELS, SHIPS))
        assert sorted(body.older) == ["id0", "id1"]
        assert _when(body, "id0") and all(80 <= at < 160 for at in _when(body, "id0"))
        assert _when(body, "id1") and all(160 <= at < 220 for at in _when(body, "id1"))

    @pytest.mark.parametrize("scene", [
        # It names a place that the story does not.
        "Perovskite solar panels on a factory roof in Berlin",
        # Something happens in it that does not happen in the story.
        "Burning solar panels on a factory roof after an explosion",
        # It shows something else.
        "A surgeon washing hands at a steel sink",
        # Only the light, the lens and the furniture are the same.
        "Wide shot of an empty table by a window in warm morning light",
    ])
    def test_that_shows_something_else_is_not_used(self, scene, today, tmp_path):
        assert _plan(_show(), today, tmp_path, _manifest(scene)).older == []

    def test_is_not_chosen_by_the_map_of_the_day(self, today, tmp_path):
        """The first seconds name every story to come; they are not told there."""
        body = _plan(_show(), today, tmp_path, _manifest(PANELS, SHIPS))
        assert {name for at, name, _how in _shown(body) if at < 25} <= {
            "grok_00", "grok_01", "grok_02"}

    def test_rests_for_the_next_three_episodes(self, today, tmp_path):
        """The first Omni View plan showed one bank's hall four days running."""
        record = dub_long.record_path(_show(), tmp_path)
        record.parent.mkdir(parents=True)

        def shown_in(episode):
            record.write_text(json.dumps({"schema_version": 1, "episodes": [
                {"episode": episode, "cuts": [[0.0, "id0"], [0.5, "id9", "left"]]}]}))
            return dub_long.shown_before(_show(), EPISODE, sl.REST_EPISODES, tmp_path)

        assert shown_in(EPISODE - 1) == {"id0", "id9"}
        assert shown_in(EPISODE) == set()          # this one, rendered again
        stock = sl.older_pictures(_show(), EPISODE, _manifest(PANELS, SHIPS), resting={"id0"})
        assert [p.id for p in stock] == ["id1"]

    @pytest.mark.parametrize("fields", [
        {"width": 1408}, {"intended_use": "book_chapter"}, {"show_slug": "another"},
        {"episode_id": f"ep{EPISODE:03d}"},
        {"prompt": f"Elon Musk beside perovskite solar panels in Tokyo, {STYLE}"},
    ])
    def test_is_a_full_size_wide_one_of_this_show_and_of_nobody_real(self, fields):
        assert sl.older_pictures(_show(), EPISODE, _manifest(PANELS)) != []
        assert sl.older_pictures(_show(), EPISODE, _manifest(PANELS, **fields)) == []

    def test_with_a_sign_to_read_is_left_out(self):
        """The painter cannot spell: a plant's fence said "WANGER"."""
        stock = sl.older_pictures(_show(), EPISODE, _manifest(
            "Warning signs along the fence of a perovskite plant in Tokyo",
            "Workers holding placards outside a solar panel factory",
            "Solar panels showing signs of wear on a factory roof"))
        assert [p.id for p in stock] == ["id2"]

    def test_on_a_narrative_show_has_to_match_far_better(self, today, tmp_path):
        """Its four pictures are of the one story and tell it."""
        show, loose = _show(), _manifest(
            "Workers carrying a glass panel along a street to a school garden")
        assert _plan(show, today, tmp_path, loose).older == ["id0"]
        show.narrative_mode = True
        assert _plan(show, today, tmp_path, loose).older == []
        assert _plan(show, today, tmp_path, _manifest(PANELS)).older == ["id0"]


class TestTheVideo:
    def test_opens_on_the_day_s_own_and_shows_each_in_its_story(self, today, tmp_path):
        body = _plan(_show(), today, tmp_path, _manifest())
        shown = _shown(body)
        assert shown[0] == (0.0, "grok_00", "")
        whole = {name: at for at, name, how in reversed(shown) if not how}
        assert 80 <= whole["grok_01"] < 160 <= whole["grok_02"] < 220

    def test_is_as_long_as_the_audio(self, today, tmp_path):
        body = _plan(_show(), today, tmp_path, _manifest(PANELS, SHIPS))
        assert sum(s for _p, s in body.schedule) == pytest.approx(LENGTH)
        assert body.labels and all(end <= LENGTH for _start, end, _text in body.labels)

    @pytest.mark.parametrize("older", [(), (PANELS, SHIPS)])
    def test_never_holds_a_frame_and_spreads_the_looks(self, older, today, tmp_path):
        shown = _shown(_plan(_show(), today, tmp_path, _manifest(*older)))
        looks = [(name, how) for _at, name, how in shown]
        assert all(a != b for a, b in zip(looks, looks[1:]))
        pictures = 3 + len(older)
        most = max(Counter(looks).values())
        assert most <= 1 + len(looks) // (pictures * (1 + len(story_body.FRAMINGS)))

    def test_a_long_story_gets_more_than_its_one_match(self, today, tmp_path):
        """AI Chips Ep89: one picture fitted The Teardown, and 200 seconds of it
        showed that one fourteen times."""
        near = ["Engineers around a glass panel in a testing hall",
                "Glass cells on a conveyor in a solar plant",
                "Engineers walking past a company building in the sun"]
        chapters = {"chapters": [CHAPTERS["chapters"][0], CHAPTERS["chapters"][1],
                                 {"startTime": 230.0, "title": "Closing"}]}
        said = [{**w} for w in _words() if w["start"] < 160]
        said += [{**w, "start": w["start"] + 80, "end": w["end"] + 80}
                 for w in said if w["start"] >= 80 and w["start"] < 150]
        body = _plan(_show(), today[:2], tmp_path, _manifest(PANELS, *near),
                     chapters=chapters, words=said)
        cuts = [name for at, name, _how in _shown(body) if 80 <= at < 230]
        assert len(cuts) >= 9 and len(set(cuts)) >= 3
        assert max(Counter(cuts).values()) <= 1 + len(story_body.FRAMINGS)


class TestTheCallersPlanStays:
    """Nothing here may cost a video."""

    @pytest.mark.parametrize("missing, why", [
        ({"own": []}, "no picture of its own today"),
        ({"chapters": None}, "stories have a chapter"),
        ({"chapters": {"chapters": CHAPTERS["chapters"][:1]}}, "stories have a chapter"),
    ])
    def test_without_what_it_needs(self, missing, why, today, tmp_path):
        body = _plan(_show(), today, tmp_path, _manifest(PANELS), **missing)
        assert not body and why in body.reason
        assert body.as_metric()["long_form_library_body"] == "fallback"

    def test_when_something_breaks(self, today, tmp_path):
        def broken(entry):
            raise RuntimeError("the bucket is away")

        body = _plan(_show(), today, tmp_path, _manifest(PANELS), fetch=broken)
        assert not body and "the bucket is away" in body.reason

    def test_a_picture_that_does_not_arrive_leaves_the_day_s_own(self, today, tmp_path):
        asked = []
        body = _plan(_show(), today, tmp_path, _manifest(*[f"{PANELS} {n}" for n in "abcdefgh"]),
                     fetch=lambda entry: asked.append(entry))
        assert body and body.older == []
        assert {name for _at, name, _how in _shown(body)} == {"grok_00", "grok_01", "grok_02"}
        assert len(asked) <= 5                      # a dead bucket is not asked all day

    def test_without_the_word_table_it_shows_its_own(self, today, tmp_path, monkeypatch):
        monkeypatch.setattr(sl, "_spoken", lambda: (0, {}))
        body = _plan(_show(), today, tmp_path, _manifest(PANELS, SHIPS))
        assert body and body.older == []


class TestTheWords:
    def test_an_ordinary_word_says_nothing_about_a_picture(self):
        assert sl.particular(sl._root("company")) < 0.7
        for word in ("perovskite", "harbour", "podium"):
            assert sl.particular(sl._root(word)) >= sl.PARTICULAR

    def test_how_it_was_taken_is_not_what_it_shows(self):
        assert sl._content("Wide shot of shadowed chips under dramatic lights") == ["chip"]

    def test_an_outlet_is_not_a_place(self):
        assert "york" not in sl._content(sl._plain("The New York Times reported a merger"))
        assert "york" in sl._content(sl._plain("A bridge in New York"))

    def test_the_table_counts_shows_not_mentions(self, tmp_path):
        import scripts.build_spoken_words as builder

        for show, text in (("one", "The harbour opened. The panel broke."),
                           ("two", "The harbour closed."), ("three", "The harbour froze.")):
            folder = tmp_path / "digests" / show
            folder.mkdir(parents=True)
            for n in range(8):
                (folder / f"Show_Ep{n:03d}_202612{n + 1:02d}.md").write_text(text)
        table = builder.count(tmp_path)
        assert table["shows"] == 3 and table["words"]["harbour"] == 3
        assert "panel" not in table["words"]        # one show's own subject


class TestTheFramings:
    @pytest.mark.parametrize("how", story_body.FRAMINGS)
    def test_a_framing_is_a_file_that_leads_back_to_its_picture(self, how, today):
        picture = today[0][0]
        view = story_body.framed(picture, how)
        assert view != picture and view.exists()
        assert story_body.framing_of(view) == how
        assert story_body.whole_picture(view) == picture

    def test_left_and_right_are_its_two_sides(self, tmp_path):
        picture = tmp_path / "grok_00.png"
        im = Image.new("RGB", (1000, 500), (250, 0, 0))
        im.paste((0, 0, 250), (500, 0, 1000, 500))
        im.save(picture)
        sides = {}
        for how in ("left", "right"):
            with Image.open(story_body.framed(picture, how)) as view:
                w, h = view.size
                sides[how] = [view.getpixel((x, h // 2)) for x in (2, w - 3)]
        assert sides["left"][0][0] > 200 and sides["right"][1][2] > 200

    def test_a_dub_replays_the_framing_too(self, today, tmp_path):
        """The Russian and French long videos of Planetterrian follow the record."""
        show = _show(ru_dub_enabled=True, real_photos=False)
        pictures = [path for path, _text in today]
        views = [pictures[0], story_body.framed(pictures[1], "left"),
                 story_body.framed(pictures[2], "right"), story_body.framed(pictures[0], "closer")]
        row = dub_long.record(show, EPISODE, [(v, 15.0) for v in views], project_root=tmp_path)
        ids = {cut[1]: story_body.whole_picture(view) for cut, view in zip(row["cuts"], views)}
        cuts = dub_long._cut(row["cuts"], 66.0, ids, {})
        assert [story_body.framing_of(view) for view, _s in cuts] == ["", "left", "right", "closer"]

    def test_the_record_is_kept_for_a_show_without_dubs(self, today, tmp_path):
        """It is how a picture rests: written on every show that uses this."""
        cuts = [(path, 15.0) for path, _text in today]
        assert dub_long.record(_show(), EPISODE, cuts, project_root=tmp_path)
        assert dub_long.record(_show(long_form_library_body=False), EPISODE, cuts,
                               project_root=tmp_path) is None


class TestWiring:
    def test_the_day_s_own_pictures_come_with_what_they_were_drawn_for(self):
        paths = [Path("a/grok_02.jpeg"), Path("a/grok_00.jpeg"), Path("a/cover.png")]
        assert sl.own_pictures(paths, ["The hook", "Second"], ["one", "two", "three"]) == [
            (paths[1], "The hook one"), (paths[0], " three")]

    def test_the_video_job_asks_before_photographs_and_the_record(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert "story_library.enabled(config, _story_body)" in src
        assert '_library_body.as_metric(result.get("long_form_story_body", ""))' in src
        at = src.index("story_library.plan(")
        assert src.index("_visual_plan = long_form_visual_plan(") < at
        assert at < src.index('_visual_plan["scene_schedule"] = weave(') < src.index("dub_long.record(")

    def test_what_it_did_is_a_metric(self):
        from engine import pipeline

        body = sl.LibraryBody([(Path("a"), 1.0)] * 3, [(0, 1, "x")], ["id0", "id1"])
        found = {}
        pipeline.record_youtube_outcomes(
            SimpleNamespace(record=found.__setitem__), body.as_metric(),
            publish_duration_s=1.0, config=_show())
        assert found["long_form_library_body"] == "on"
        assert found["long_form_library_pictures"] == 2

    def test_the_dashboard_reads_the_repeats_of_these_shows(self, tmp_path):
        import datetime as dt

        import scripts.generate_dashboard as gd

        folder = tmp_path / "digests" / "mag7"
        folder.mkdir(parents=True)
        for n, (arm, share) in enumerate([("on", 0.0), ("on", 0.02), ("on", 0.05), ("on", 0.4),
                                          ("fallback", 0.8), (None, 0.9)], start=1):
            (folder / f"MAG_7_Ep{n:03d}_20261230.md").write_text("# x\n")
            (folder / f"metrics_ep{n:03d}.json").write_text(json.dumps({"counters": {
                "long_form_repeat_share": share,
                **({"long_form_library_body": arm} if arm else {})}}))
        found = gd._long_form_picture_metrics(tmp_path, dt.date(2026, 12, 31))
        assert found["long_form_library_repeat_share_14d"] == 0.05
        assert found["long_form_repeat_share_14d"] is None
