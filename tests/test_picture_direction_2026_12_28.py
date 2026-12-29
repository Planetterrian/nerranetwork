"""Dec 28 2026: each show's own way of taking a picture, and a trial of the
newer picture model.

A month of long-forms was dark (Models & Agents: two pictures in three under a
brightness of 60 out of 255), full of screens and server rooms, and on Omni
View full of the same suited people, because the shows' style lines asked for
that. ``youtube.picture_direction`` says what belongs in a show's pictures. It
is read by the text model that writes the scenes and never by the model that
draws them, which draws what it is told to leave out.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import grok_imagine, scene_briefs  # noqa: E402
from engine.config import load_config  # noqa: E402

DIRECTED = ("ai_chips", "fascinating_frontiers", "first_principles", "mag7",
            "models_agents", "modern_investing", "omni_view", "planetterrian", "spacex",
            "tesla", "unintended_consequences")


def _yt(**over):
    base = dict(grok_image_descriptor="news photo, natural light", picture_direction="",
                grok_image_model="grok-imagine-image", grok_image_model_trial="")
    return SimpleNamespace(**{**base, **over})


class TestTheDirection:
    def test_no_direction_is_the_style_line_alone(self):
        assert scene_briefs.house_style(_yt()) == "news photo, natural light"
        assert scene_briefs.house_style(SimpleNamespace()) == "photorealistic news photo"
        assert scene_briefs.house_style(SimpleNamespace(), "") == ""

    def test_the_direction_follows_the_style_line(self):
        got = scene_briefs.house_style(_yt(
            grok_image_descriptor="news photo.", picture_direction="Show the place,\n  by day."))
        assert got == "news photo. Show the place, by day"

    @pytest.mark.parametrize("slug", DIRECTED)
    def test_the_shows_that_have_one(self, slug):
        yt = load_config(ROOT / "shows" / f"{slug}.yaml").youtube
        assert len(yt.picture_direction.split()) >= 20
        assert yt.picture_direction.split()[0] in scene_briefs.house_style(yt)
        # What the drawing model reads carries no list of things to leave out,
        # and asks for none of what the month's pictures had too much of.
        style = yt.grok_image_descriptor.lower()
        for word in ("no ", "never", "without", "screen", "server", "dark", "dramatic", "software"):
            assert word not in style, (slug, word)
        # It is a look, never a list of things: Tesla's named "factories, roads
        # and charging", and every picture of Dec 28, a family's street and a
        # mountain road included, had a smoking plant and a row of chargers
        # behind its car.
        for thing in ("vehicle", "factor", "road", "charg", "building", "people", "rocket"):
            assert thing not in style, (slug, thing)

    def test_only_the_writers_of_scenes_read_it(self):
        """The drawing prompt takes the plain style line, at every call."""
        for name in ("run_show.py", "engine/short_storyboard.py"):
            source = (ROOT / name).read_text(encoding="utf-8")
            for call in source.split("build_image_prompts(")[1:]:
                assert "house_style" not in call.split("fetch_scene_images_grok(")[0], name
        drawing = (ROOT / "engine" / "grok_imagine.py").read_text(encoding="utf-8")
        assert "picture_direction" not in drawing and "house_style" not in drawing

    def test_every_writer_of_scenes_reads_it(self):
        run_show = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert run_show.count("show_descriptor=house_style(") == 2  # the episode, the hook Short
        story = (ROOT / "engine" / "story_body.py").read_text(encoding="utf-8")
        assert "show_descriptor=house_style(yt)" in story
        dubs = (ROOT / "engine" / "short_storyboard.py").read_text(encoding="utf-8")
        assert 'show_descriptor=house_style(yt, "")' in dubs


class TestTheTrial:
    CONFIG = SimpleNamespace(slug="fascinating_frontiers", youtube=_yt(
        grok_image_model_trial="grok-imagine-image-2.0"))

    def test_no_trial_is_the_shows_own_model(self):
        config = SimpleNamespace(slug="tesla", youtube=_yt())
        assert {grok_imagine.picture_model(config, n) for n in range(60)} == {"grok-imagine-image"}
        assert grok_imagine.picture_model(
            SimpleNamespace(slug="x", youtube=SimpleNamespace()), 3) == grok_imagine.DEFAULT_MODEL

    def test_about_half_the_episodes_and_always_the_same_ones(self):
        arms = [grok_imagine.picture_model(self.CONFIG, n) for n in range(400)]
        assert 0.4 < arms.count("grok-imagine-image-2.0") / 400 < 0.6
        assert arms == [grok_imagine.picture_model(self.CONFIG, n) for n in range(400)]

    def test_it_is_not_the_other_tests_split(self):
        """An episode's arm here says nothing about its arm in the running
        story-body and full-motion tests."""
        from engine import hook_short_motion, story_body

        episodes = range(294, 694)
        mine = [grok_imagine.picture_model(self.CONFIG, n).endswith("2.0") for n in episodes]
        motion = SimpleNamespace(slug="fascinating_frontiers",
                                 youtube=SimpleNamespace(hook_short_full_motion="ab"))
        for other in (lambda n: story_body.arm_for("fascinating_frontiers", n),
                      lambda n: hook_short_motion.full_motion(motion, n)):
            same = sum(a == other(n) for a, n in zip(mine, episodes)) / len(mine)
            assert 0.4 < same < 0.6

    def test_the_price_is_known_and_the_id_is_pinned(self):
        yt = load_config(ROOT / "shows" / "fascinating_frontiers.yaml").youtube
        assert yt.grok_image_model_trial == "grok-imagine-image-2.0"
        assert grok_imagine.MODEL_COST_USD[yt.grok_image_model_trial] == 0.04

    def test_every_drawing_and_every_record_asks_the_same_function(self):
        source = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert source.count("model=picture_model(config, episode_num)") == 2  # drawn, paid
        assert "model_id = picture_model(config, episode_num)" in source  # the gallery's record
        assert '"grok_image_model"' not in source
        dubs = (ROOT / "engine" / "short_storyboard.py").read_text(encoding="utf-8")
        assert "model=picture_model(config, int(episode_num))" in dubs


class TestHowLightAPictureIs:
    @staticmethod
    def _jpeg(shade):
        from PIL import Image

        out = io.BytesIO()
        Image.new("RGB", (640, 360), (shade, shade, shade)).save(out, "JPEG")
        return out.getvalue()

    def test_it_reads_the_mean(self):
        assert grok_imagine.picture_light(self._jpeg(40)) == pytest.approx(40, abs=2)
        assert grok_imagine.picture_light(self._jpeg(200)) == pytest.approx(200, abs=2)
        assert grok_imagine.picture_light(b"not a picture") is None

    def test_the_middle_picture_reaches_the_episodes_record(self):
        source = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert 'result["grok_image_light"]' in source
        assert '"grok_image_light"' in (ROOT / "engine" / "pipeline.py").read_text(encoding="utf-8")

    def test_the_fetch_measures_each_one(self, tmp_path, monkeypatch):
        shades = iter((40, 120, 200))
        monkeypatch.setenv("GROK_API_KEY", "k")
        monkeypatch.setenv("NERRA_IMAGE_CONCURRENCY", "1")
        monkeypatch.setattr(grok_imagine, "_request_one_image",
                            lambda *a, **k: self._jpeg(next(shades)))
        cover = tmp_path / "cover.jpg"
        cover.write_bytes(self._jpeg(10))
        got = grok_imagine.fetch_scene_images_grok(
            work_dir=tmp_path, episode_num=1, prompts=["a", "b", "c"],
            fallback_cover=cover, max_workers=1)
        assert [round(v, -1) for v in got.lights] == [40, 120, 200]


class TestWhatTheDashboardReads:
    """Three numbers in docs/experiments.yaml, from each episode's counters."""

    TODAY = dt.date(2027, 1, 12)

    def _episodes(self, root, slug, counters, *, days_ago=1):
        """One episode of *slug* for each of *counters*."""
        show = root / "digests" / slug
        show.mkdir(parents=True, exist_ok=True)
        first = len(list(show.glob("metrics_ep*.json"))) + 1
        day = self.TODAY - dt.timedelta(days=days_ago)
        for n, found in enumerate(counters, start=first):
            (show / f"{slug}_Ep{n:03d}_{day:%Y%m%d}.md").write_text("# x\n", encoding="utf-8")
            (show / f"metrics_ep{n:03d}.json").write_text(
                json.dumps({"counters": found}), encoding="utf-8")

    def _read(self, root):
        import scripts.generate_dashboard as gd

        return gd._long_form_picture_metrics(root, self.TODAY)

    def test_the_three_of_them(self, tmp_path):
        self._episodes(tmp_path, "mag7", [{"grok_image_light": v} for v in (60, 95, 100)])
        self._episodes(tmp_path, "ai_chips", [{"grok_image_light": v} for v in (92, 130)])
        # A show that was never dark says nothing about whether the dark ones are lighter.
        self._episodes(tmp_path, "tesla", [{"grok_image_light": 200}] * 9)
        self._episodes(tmp_path, "spacex", [
            {"real_photos_long": ["a"], "long_form_story_body": "story_body",
             "long_form_repeat_share": share} for share in (0.1, 0.0, 0.3)])
        self._episodes(tmp_path, "fascinating_frontiers", [
            # Looked, and no story named anything in the library.
            {"real_photos_long": [], "long_form_story_body": "story_body_on",
             "long_form_repeat_share": 0.05},
            {"real_photos_long": ["b"], "long_form_story_body": "story_body",
             "long_form_repeat_share": 0.2},
            # The old way, which is not what is being judged.
            {"real_photos_long": ["b"], "long_form_story_body": "story_body_control",
             "long_form_repeat_share": 0.7}])
        assert self._read(tmp_path) == {"picture_light_median_14d": 95,
                                        "real_photo_long_share_14d": 0.83,
                                        "long_form_repeat_share_14d": 0.1,
                                        "long_form_library_repeat_share_14d": None}

    def test_too_few_or_too_old_is_no_number(self, tmp_path):
        self._episodes(tmp_path, "mag7", [{"grok_image_light": 95}] * 4)
        self._episodes(tmp_path, "mag7", [{"grok_image_light": 95}] * 5, days_ago=20)
        self._episodes(tmp_path, "spacex", [{}] * 6)  # nothing measured is not a zero
        assert set(self._read(tmp_path).values()) == {None}
        assert set(self._read(tmp_path / "nothing").values()) == {None}

    def test_each_is_recorded_and_published(self):
        run_show = (ROOT / "run_show.py").read_text(encoding="utf-8")
        recorded = (ROOT / "engine" / "pipeline.py").read_text(encoding="utf-8")
        for key in ("long_form_repeat_share", "real_photos_long", "grok_image_light"):
            assert f'result["{key}"]' in run_show and f'"{key}"' in recorded
        # Before anything can move on the schedule: a clip in place of the first
        # picture is not a repeat, and a photograph is not one either.
        share = run_show.index('result["long_form_repeat_share"]')
        assert run_show.index("import weave") < share < run_show.index(
            "from engine import long_form_motion as _lfm")
