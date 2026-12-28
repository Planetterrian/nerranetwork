"""The four video builds from the Nov 29 2026 review.

docs/reviews/video_review_2026_11_29.md §8, proposals 1-4:

1. The dub hook Shorts open on the EN hook Short's clip (no model cost) and
   record the same arm (engine/hook_motion_share.py).
2. The long-form thumbnail redesign ships as a CTR A/B whose arm is a hash
   of show and episode (engine/thumbnail_v2.py).
3. The v2 thumbnail's picture is drawn for the headline.
4. The motion clip can run on grok-imagine-video-1.5 image to video,
   animating the Short's own first scene; one day in five is the holdout.
"""
from __future__ import annotations

import base64
import datetime as dt
import io
import json
import sys
from pathlib import Path

import pytest
import yaml
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from engine import grok_video  # noqa: E402
from engine import hook_motion_share as share  # noqa: E402
from engine import hook_short_motion as hm  # noqa: E402
from engine import thumbnail_v2 as t2  # noqa: E402
from engine.config import load_config  # noqa: E402


def _img(path: Path, size=(1600, 900), color=(40, 90, 160)) -> Path:
    Image.new("RGB", size, color).save(path, "JPEG")
    return path


@pytest.fixture()
def tesla():
    return load_config(ROOT / "shows" / "tesla.yaml")


# ---------------------------------------------------------------------------
# 4. The clip model
# ---------------------------------------------------------------------------

class TestVideoRequest:
    def _capture(self, monkeypatch):
        seen = {}

        class _Resp:
            status_code = 200

            def json(self):
                return {"request_id": "r1"}

        def _post(payload, api_key, timeout_s):
            seen.update(payload)
            return _Resp()
        monkeypatch.setattr(grok_video, "_post_video_request", _post)
        return seen

    def test_the_default_request_is_the_one_every_earlier_call_sent(self, monkeypatch):
        seen = self._capture(monkeypatch)
        grok_video._request_one_video("p", duration_s=4, api_key="k",
                                      aspect_ratio="9:16")
        assert seen == {"model": "grok-imagine-video", "prompt": "p",
                        "duration": 4, "aspect_ratio": "9:16",
                        "resolution": "720p"}

    def test_image_to_video_sends_the_image_object(self, monkeypatch):
        seen = self._capture(monkeypatch)
        grok_video._request_one_video(
            "p", duration_s=4, api_key="k", aspect_ratio="9:16",
            model="grok-imagine-video-1.5", image_url="data:image/jpeg;base64,AA")
        assert seen["model"] == "grok-imagine-video-1.5"
        assert seen["image"] == {"url": "data:image/jpeg;base64,AA"}

    def test_prices_by_model(self):
        assert grok_video.video_cost_per_second() == pytest.approx(0.07)
        assert grok_video.video_cost_per_second(
            "grok-imagine-video-1.5") == pytest.approx(0.14)
        assert grok_video.video_cost_per_second(
            "grok-imagine-video-1.5-lite") == pytest.approx(0.03)
        # An unknown model is priced as the dearest known, never as free.
        assert grok_video.video_cost_per_second("grok-imagine-video-9") \
            == pytest.approx(0.14)

    def test_models_are_pinned_ids(self):
        for model in grok_video.VIDEO_MODEL_COST_USD:
            assert "latest" not in model and not model.endswith("-preview")

    def test_the_input_image_is_cropped_to_the_clip_aspect(self, tmp_path):
        uri = grok_video.image_data_uri(_img(tmp_path / "s.jpg"), aspect="9:16")
        assert uri.startswith("data:image/jpeg;base64,")
        raw = base64.b64decode(uri.split(",", 1)[1])
        w, h = Image.open(io.BytesIO(raw)).size
        assert abs(w / h - 9 / 16) < 0.01 and max(w, h) <= 1280


class TestClipsPassTheModel:
    def test_model_and_image_reach_the_request(self, tmp_path, monkeypatch):
        seen = {}

        def _req(prompt, **kw):
            seen.update(kw)
            seen["prompt"] = prompt
            raise RuntimeError("stop after submit")
        monkeypatch.setattr(grok_video, "_request_one_video", _req)
        monkeypatch.setenv("GROK_API_KEY", "k")
        from engine.grok_video_clips import generate_short_clips
        res = generate_short_clips(
            work_dir=tmp_path, episode_num=1, contexts=["x"], count=1,
            seconds=4, aspect="9:16", budget_s=1, prompt_override="move",
            model="grok-imagine-video-1.5", image_path=_img(tmp_path / "s.jpg"))
        assert seen["model"] == "grok-imagine-video-1.5"
        assert seen["image_url"].startswith("data:image/jpeg;base64,")
        assert res.paths == []

    def test_the_default_sends_no_model_or_image_kwargs(self, tmp_path, monkeypatch):
        seen = {}

        def _req(prompt, **kw):
            seen.update(kw)
            raise RuntimeError("stop")
        monkeypatch.setattr(grok_video, "_request_one_video", _req)
        monkeypatch.setenv("GROK_API_KEY", "k")
        from engine.grok_video_clips import generate_short_clips
        generate_short_clips(work_dir=tmp_path, episode_num=1, contexts=["x"],
                             count=1, seconds=4, budget_s=1,
                             image_path=_img(tmp_path / "s.jpg"))
        assert "model" not in seen and "image_url" not in seen


class _ClipSet:
    def __init__(self, paths=(), cost=0.0):
        self.paths = list(paths)
        self.total_cost_usd = cost
        self.failures = []


class TestHoldoutAndImageToVideo:
    def test_one_day_in_five_is_the_control(self, tesla):
        tesla.youtube.hook_short_motion_holdout_every = 5
        tesla.youtube.hook_short_motion_alternate = True
        d0 = dt.date(2026, 12, 1)
        days = [d0 + dt.timedelta(days=i) for i in range(20)]
        controls = [d for d in days if hm.is_control_day(tesla, d)]
        assert len(controls) == 4
        assert all(d.toordinal() % 5 == 0 for d in controls)

    def test_without_a_holdout_the_alternate_day_rule_stands(self, tesla):
        tesla.youtube.hook_short_motion_holdout_every = 0
        tesla.youtube.hook_short_motion_alternate = True
        d = dt.date(2026, 12, 2)
        assert hm.is_control_day(tesla, d) == (d.toordinal() % 2 == 1)

    def test_the_defaults_run_the_holdout(self):
        yt = yaml.safe_load((ROOT / "shows" / "_defaults.yaml").read_text())["youtube"]
        assert yt["hook_short_motion_holdout_every"] == 5
        assert yt["hook_short_motion_dubs"] is True

    def test_1_5_is_priced_before_any_request(self, tesla, tmp_path, monkeypatch):
        tesla.youtube.hook_short_motion_model = "grok-imagine-video-1.5"
        tesla.youtube.hook_short_motion_max_cost_usd = 0.30
        tesla.youtube.hook_short_motion_holdout_every = 0
        tesla.youtube.hook_short_motion_alternate = False

        def _boom(**_k):
            raise AssertionError("over the ceiling: no request")
        monkeypatch.setattr("engine.grok_video_clips.generate_short_clips", _boom)
        r = hm.plan_hook_motion(tesla, work_dir=tmp_path, episode_num=1,
                                scene_brief="a robot", hook="h",
                                source_image=_img(tmp_path / "s.jpg"))
        assert r.variant == hm.VARIANT_HOOK_STILLS
        assert "cost ceiling" in r.fallback_reason
        assert "$0.57" in r.fallback_reason  # 4 s x $0.14 + one input image

    def test_1_5_animates_the_first_scene(self, tesla, tmp_path, monkeypatch):
        tesla.youtube.hook_short_motion_model = "grok-imagine-video-1.5"
        tesla.youtube.hook_short_motion_max_cost_usd = 0.60
        tesla.youtube.hook_short_motion_holdout_every = 0
        tesla.youtube.hook_short_motion_alternate = False
        scene = _img(tmp_path / "s.jpg")
        clip = tmp_path / "clip.mp4"
        clip.write_bytes(b"x" * 10)
        seen = {}

        def _gen(**kw):
            seen.update(kw)
            return _ClipSet([clip], cost=0.57)
        monkeypatch.setattr("engine.grok_video_clips.generate_short_clips", _gen)
        r = hm.plan_hook_motion(tesla, work_dir=tmp_path, episode_num=1,
                                scene_brief="a humanoid robot on a line",
                                hook="h", source_image=scene)
        assert r.variant == hm.VARIANT_MOTION_OPEN
        assert seen["model"] == "grok-imagine-video-1.5"
        assert seen["image_path"] == scene
        assert seen["prompt_override"].startswith("Bring this picture to life")
        assert r.source_image == scene
        assert r.as_metric()["hook_short_motion_model"] == "grok-imagine-video-1.5"

    def test_the_text_model_never_sends_the_scene(self, tesla, tmp_path, monkeypatch):
        tesla.youtube.hook_short_motion_holdout_every = 0
        tesla.youtube.hook_short_motion_alternate = False
        tesla.youtube.hook_short_motion_model = "grok-imagine-video"
        seen = {}

        def _gen(**kw):
            seen.update(kw)
            return _ClipSet([])
        monkeypatch.setattr("engine.grok_video_clips.generate_short_clips", _gen)
        hm.plan_hook_motion(tesla, work_dir=tmp_path, episode_num=1,
                            scene_brief="a car", hook="h",
                            source_image=_img(tmp_path / "s.jpg"))
        assert seen["image_path"] is None


# ---------------------------------------------------------------------------
# 1. The dub hook Shorts
# ---------------------------------------------------------------------------

class TestShareWithTheDubs:
    def _cfg(self, tesla, tmp_path):
        tesla.episode.output_dir = "digests/x"
        return tesla

    def test_a_clip_is_recorded_and_fetched(self, tesla, tmp_path, monkeypatch):
        cfg = self._cfg(tesla, tmp_path)
        clip = tmp_path / "c.mp4"
        clip.write_bytes(b"v" * 100)
        monkeypatch.setattr(share, "_upload",
                            lambda c, config, ep: "https://audio.example/video/tesla/hook_motion/ep007.mp4")
        row = share.publish(cfg, 7, variant="motion_open", clip=clip, seconds=4,
                            model="grok-imagine-video-1.5", date="2026-12-01",
                            project_root=tmp_path)
        assert row["url"].endswith("ep007.mp4") and row["bytes"] == 100

        def _dl(url, dest, label=""):
            Path(dest).write_bytes(b"v" * 100)
            return 100
        monkeypatch.setattr("engine.http_download.download_to", _dl)
        kwargs, variant = share.dub_short_kwargs(
            cfg, 7, 0, "hook_open", tmp_path / "w", project_root=tmp_path)
        assert variant == "motion_open"
        assert kwargs["min_clips"] == 1 and kwargs["clip_seconds"] == 4.0
        assert kwargs["still_max_hold_s"] == hm.STILL_MAX_HOLD_S
        assert Path(kwargs["clip_paths"][0]).exists()

    def test_only_the_hook_short_takes_it(self, tesla, tmp_path):
        cfg = self._cfg(tesla, tmp_path)
        share.publish(cfg, 7, variant="motion_open", project_root=tmp_path)
        assert share.dub_short_kwargs(cfg, 7, 1, "qualified", tmp_path,
                                      project_root=tmp_path) == ({}, "")
        assert share.dub_short_kwargs(cfg, 7, 0, "legacy_fallback", tmp_path,
                                      project_root=tmp_path) == ({}, "")

    def test_a_control_day_is_a_control_on_the_dub_too(self, tesla, tmp_path):
        cfg = self._cfg(tesla, tmp_path)
        share.publish(cfg, 8, variant="control_broll", project_root=tmp_path)
        assert share.dub_short_kwargs(cfg, 8, 0, "hook_open", tmp_path,
                                      project_root=tmp_path) == ({}, "control_stills")

    def test_a_clip_the_dub_cannot_fetch_ships_stills(self, tesla, tmp_path, monkeypatch):
        cfg = self._cfg(tesla, tmp_path)
        clip = tmp_path / "c.mp4"
        clip.write_bytes(b"v")
        monkeypatch.setattr(share, "_upload", lambda *a: "https://x/video/tesla/hook_motion/ep009.mp4")
        share.publish(cfg, 9, variant="motion_open", clip=clip, project_root=tmp_path)

        def _dl(*a, **k):
            raise OSError("404")
        monkeypatch.setattr("engine.http_download.download_to", _dl)
        assert share.dub_short_kwargs(cfg, 9, 0, "hook_open", tmp_path / "w",
                                      project_root=tmp_path) == ({}, "hook_stills")

    def test_no_record_changes_nothing(self, tesla, tmp_path):
        cfg = self._cfg(tesla, tmp_path)
        assert share.dub_short_kwargs(cfg, 10, 0, "hook_open", tmp_path,
                                      project_root=tmp_path) == ({}, "")

    def test_a_show_without_the_clip_never_reads_the_record(self, tmp_path):
        cfg = load_config(ROOT / "shows" / "omni_view.yaml")
        assert share.dub_short_kwargs(cfg, 1, 0, "hook_open", tmp_path) == ({}, "")

    def test_the_prune_keeps_a_recorded_clip(self, tmp_path, monkeypatch):
        import prune_video_r2 as prune
        d = tmp_path / "digests" / "tesla_shorts_time"
        d.mkdir(parents=True)
        (d / "hook_motion.json").write_text(json.dumps({"episodes": [
            {"episode": 7, "url": "https://audio.example/video/tesla/hook_motion/ep007.mp4"}]}))
        monkeypatch.setattr(prune, "ROOT", tmp_path)
        assert "video/tesla/hook_motion/ep007.mp4" in prune._referenced_keys()

    def test_both_dub_paths_ask_for_it_and_record_the_arm(self):
        for path in ("engine/ru_dub.py", "engine/lang_dub.py"):
            src = (ROOT / path).read_text()
            # Dec 28 2026: through engine.dub_shorts, one owner of what a dub
            # Short is shown with (the share's kwargs are part of it).
            assert "short_visuals(" in src and "**_visuals.render" in src
            assert "_motion_variant = _visuals.variant" in src
            assert "variant=_motion_variant" in src
        assert "dub_short_kwargs(" in (ROOT / "engine/dub_shorts.py").read_text()

    def test_run_show_publishes_it_and_animates_the_first_scene(self):
        src = (ROOT / "run_show.py").read_text()
        assert "_hm_share.publish(" in src
        assert "source_image=_motion_src" in src
        assert "scene_paths=_short_scene_list" in src


# ---------------------------------------------------------------------------
# 2 and 3. The thumbnail
# ---------------------------------------------------------------------------

class TestThumbnailArm:
    def test_the_arm_is_stable_and_about_half(self):
        arms = [t2.arm_for("tesla", n) for n in range(1, 401)]
        assert arms == [t2.arm_for("tesla", n) for n in range(1, 401)]
        share_v2 = arms.count("v2") / len(arms)
        assert 0.4 < share_v2 < 0.6

    def test_the_arm_is_not_episode_parity(self):
        # The map-cut A/B splits on odd episodes; the thumbnail arm must not
        # line up with it.
        odd_v2 = sum(t2.arm_for("spacex", n) == "v2" for n in range(1, 400, 2))
        even_v2 = sum(t2.arm_for("spacex", n) == "v2" for n in range(2, 401, 2))
        assert 60 < odd_v2 < 140 and 60 < even_v2 < 140

    def test_modes(self, tesla):
        tesla.youtube.thumbnail_design = "v1"
        assert t2.design_for(tesla, 5) == "v1"
        tesla.youtube.thumbnail_design = "v2"
        assert t2.design_for(tesla, 5) == "v2"
        tesla.youtube.thumbnail_design = "ab"
        assert t2.design_for(tesla, 5) == t2.arm_for("tesla", 5)
        tesla.youtube.thumbnail_design = "nonsense"
        assert t2.design_for(tesla, 5) == "v1"

    def test_the_network_runs_the_ab(self):
        yt = yaml.safe_load((ROOT / "shows" / "_defaults.yaml").read_text())["youtube"]
        assert yt["thumbnail_design"] == "ab"


class TestThumbnailRender:
    def test_lines_never_repeat_the_subject(self):
        assert t2.thumbnail_lines("Starship", "starship reuse is the last wall") == (
            "STARSHIP", "REUSE IS THE LAST WALL")
        assert t2.thumbnail_lines("", "GUIDE CUT") == ("GUIDE CUT", "")
        assert t2.thumbnail_lines("TSMC", "TSMC") == ("TSMC", "")

    def test_white_never_sits_on_a_pale_colour(self):
        assert t2.label_text_color((227, 25, 55)) == (255, 255, 255)
        assert t2.label_text_color((245, 158, 11)) != (255, 255, 255)

    def test_a_render_is_1280_by_720(self, tmp_path):
        out = t2.render(_img(tmp_path / "b.jpg", size=(1024, 1024)),
                        tmp_path / "t.jpg", subject="OPTIMUS GEN 3",
                        payoff="PRODUCTION STARTS NOW AT GIGA TEXAS LINE ONE",
                        show_name="Tesla Shorts Time", color="#E31937")
        assert Image.open(out).size == (1280, 720)

    def test_the_fonts_are_committed(self):
        assert t2.FONT_HEADLINE.exists() and t2.FONT_CHIP.exists()
        assert (ROOT / "assets" / "fonts" / "Inter-OFL.txt").exists()

    def test_the_headline_picture_is_pinned_and_text_free(self):
        assert t2.HEADLINE_IMAGE_MODEL == "grok-imagine-image-2.0"
        p = t2.headline_image_prompt("Tesla Starts Optimus Gen 3 Production")
        assert "Optimus Gen 3" in p and "RIGHT third" in p
        assert "ZERO text" in p

    def test_no_key_means_no_picture(self, tmp_path, monkeypatch):
        monkeypatch.delenv("GROK_API_KEY", raising=False)
        monkeypatch.delenv("XAI_API_KEY", raising=False)
        assert t2.generate_headline_image(tmp_path, 1, title="x") == (None, 0.0)


class TestBundleSubject:
    def test_the_bundle_reads_a_subject(self, monkeypatch):
        from engine import youtube_titles as yt
        text = ("TITLE: Tesla Starts Optimus Gen 3 Production\n"
                "SUBJECT: Optimus Gen 3\nPUNCH: PRODUCTION STARTS\n")
        monkeypatch.setattr("engine.generator._call_grok",
                            lambda *a, **k: (text, {}))
        out = yt.generate_title_bundle(hook="h", digest_text="d", show_name="s",
                                       episode_num=1)
        assert out["subject_text"] == "OPTIMUS GEN 3"
        assert out["punch_text"] == "PRODUCTION STARTS"

    def test_a_bare_number_is_never_a_subject(self):
        from engine.youtube_titles import _clean_subject
        assert _clean_subject("89%") == ""
        assert _clean_subject("THE VERY LONG SUBJECT NAME") == ""

    def test_the_prompt_shows_no_quotable_punch(self):
        prompt = (ROOT / "shows" / "prompts" / "_shared"
                  / "youtube_title_bundle.txt").read_text()
        assert "SUBJECT:" in prompt
        assert '"ROBOTAXI FLEET +50%"' not in prompt


class TestThumbnailIsRead:
    def test_the_ctr_split_reads_the_arm(self):
        import fetch_youtube_reach as reach
        stats = {"shows": {"tesla": {"videos": [
            {"video_id": "A", "kind": "long", "channel": "en",
             "published": "2026-12-01", "thumbnail": "v2"},
            {"video_id": "B", "kind": "long", "channel": "en",
             "published": "2026-12-01", "thumbnail": "v1"}]}}}
        days = {(dt.date(2026, 12, 1) + dt.timedelta(days=i)).isoformat(): [100, 2.0]
                for i in range(8)}
        s = reach.summarise({"A": {"channel": "en", "days": dict(days)},
                             "B": {"channel": "en", "days": dict(days)}},
                            stats, dt.date(2026, 12, 12))
        g = s["groups"]["en"]["long"]
        assert g["_thumbnail_v2"]["videos"] == 1 and g["_thumbnail_v1"]["videos"] == 1

    def test_the_index_and_the_stats_carry_it(self):
        assert 'thumbnail=str(result.get("thumbnail_design")' in (
            ROOT / "run_show.py").read_text()
        assert '"thumbnail": (v.get("thumbnail")' in (
            ROOT / "scripts" / "fetch_youtube_analytics.py").read_text()

    def test_the_metric_is_on_the_allowlist(self):
        src = (ROOT / "engine" / "pipeline.py").read_text()
        assert 'metrics.record("thumbnail_design"' in src
        assert 'metrics.record("hook_short_motion_model"' in src
