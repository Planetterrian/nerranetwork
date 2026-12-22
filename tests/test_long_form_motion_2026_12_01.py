"""Guards for the long-form motion opening (Dec 1 2026, engine/long_form_motion.py).

Proposal 6 of docs/reviews/video_review_2026_11_29.md, held for the map-cut
readout: the EN long-form's first seconds animate its own first scene.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from engine import long_form_motion as lfm
from engine import video


def _cfg(mode="ab", slug="spacex", **yt):
    base = dict(long_form_motion_open=mode, long_form_motion_seconds=6,
                long_form_motion_model="grok-imagine-video-1.5-lite",
                long_form_motion_resolution="720p",
                long_form_motion_max_cost_usd=0.30,
                long_form_motion_budget_seconds=180.0)
    base.update(yt)
    return SimpleNamespace(slug=slug, youtube=SimpleNamespace(**base))


class TestShippedOff:
    def test_dataclass_default_is_off(self):
        from engine.config import YouTubeConfig

        assert YouTubeConfig().long_form_motion_open == "off"
        assert lfm.mode(SimpleNamespace(youtube=YouTubeConfig())) == "off"

    def test_only_the_defaults_turn_it_on(self):
        # Dec 22 2026: the network runs the A/B from shows/_defaults.yaml
        # (docs/reviews/video_check_2026_12_22.md); no show overrides it, so
        # both arms stay network-wide.
        root = Path(__file__).resolve().parent.parent
        for y in (root / "shows").glob("*.yaml"):
            if y.name == "_defaults.yaml":
                continue
            assert "long_form_motion_open" not in y.read_text(encoding="utf-8"), y.name

    def test_off_plans_nothing(self, tmp_path):
        got = lfm.plan(_cfg("off"), work_dir=tmp_path, episode_num=179,
                       source_image=None)
        assert got.variant == "" and got.as_metric() == {}

    def test_unknown_mode_reads_off(self):
        assert lfm.mode(_cfg("sometimes")) == "off"


class TestArm:
    def test_arm_is_stable_and_not_parity(self):
        arms = [lfm.arm_for("spacex", e) for e in range(100, 300)]
        assert arms == [lfm.arm_for("spacex", e) for e in range(100, 300)]
        odd = [a for e, a in zip(range(100, 300), arms) if e % 2]
        even = [a for e, a in zip(range(100, 300), arms) if not e % 2]
        # Both map arms get both motion arms.
        assert 0.3 < sum(odd) / len(odd) < 0.7
        assert 0.3 < sum(even) / len(even) < 0.7

    def test_not_the_thumbnail_hash(self):
        from engine.thumbnail_v2 import arm_for as thumb

        same = sum((thumb("spacex", e) == "v2") == lfm.arm_for("spacex", e)
                   for e in range(100, 300))
        assert 60 < same < 140

    def test_control_arm_requests_nothing(self, tmp_path, monkeypatch):
        ep = next(e for e in range(1, 50) if not lfm.arm_for("spacex", e))
        called = []
        monkeypatch.setattr("engine.grok_video_clips.generate_short_clips",
                            lambda **k: called.append(k))
        got = lfm.plan(_cfg(), work_dir=tmp_path, episode_num=ep,
                       source_image=tmp_path / "x.jpg")
        assert got.variant == lfm.VARIANT_CONTROL and not called


class TestShortfallIsNeverTheControl:
    def _ep(self):
        return next(e for e in range(1, 50) if lfm.arm_for("spacex", e))

    def test_missing_scene(self, tmp_path):
        got = lfm.plan(_cfg(), work_dir=tmp_path, episode_num=self._ep(),
                       source_image=tmp_path / "none.jpg")
        assert got.variant == lfm.VARIANT_STILLS

    def test_cost_ceiling_before_any_request(self, tmp_path, monkeypatch):
        img = tmp_path / "s.jpg"
        img.write_bytes(b"x")
        monkeypatch.setattr("engine.grok_video_clips.generate_short_clips",
                            lambda **k: (_ for _ in ()).throw(AssertionError))
        got = lfm.plan(_cfg(long_form_motion_model="grok-imagine-video-1.5",
                            long_form_motion_resolution="1080p"),
                       work_dir=tmp_path, episode_num=self._ep(), source_image=img)
        assert got.variant == lfm.VARIANT_STILLS and "cost ceiling" in got.reason

    def test_text_to_video_model_is_refused(self, tmp_path):
        img = tmp_path / "s.jpg"
        img.write_bytes(b"x")
        got = lfm.plan(_cfg(long_form_motion_model="grok-imagine-video"),
                       work_dir=tmp_path, episode_num=self._ep(), source_image=img)
        assert got.variant == lfm.VARIANT_STILLS

    def test_pipeline_floor(self, tmp_path):
        img = tmp_path / "s.jpg"
        img.write_bytes(b"x")
        got = lfm.plan(_cfg(), work_dir=tmp_path, episode_num=self._ep(),
                       source_image=img, pipeline_budget_left_s=120)
        assert got.variant == lfm.VARIANT_STILLS


class TestRenderGraph:
    def test_no_clip_is_byte_identical(self):
        a = video._single_pass_long_form_filter_graph(3, scene_durations=[5, 5, 5],
                                                      with_url_pill=True, hook="Hi")
        b = video._single_pass_long_form_filter_graph(3, scene_durations=[5, 5, 5],
                                                      with_url_pill=True, hook="Hi",
                                                      opening_clip=None)
        assert a == b and "[oclip]" not in a
        c = video._long_form_filter_graph(bg_is_video=True, hook="Hi")
        assert c == video._long_form_filter_graph(bg_is_video=True, hook="Hi",
                                                  opening_clip=None)

    def test_clip_sits_on_the_background_under_everything_else(self):
        g = video._single_pass_long_form_filter_graph(3, scene_durations=[5, 5, 5],
                                                      with_url_pill=True, hook="Hi",
                                                      opening_clip=(7, 6.0))
        assert "[7:v]" in g and "[bg0][oclip]overlay" in g
        assert g.index("[oclip]") < g.index("[brand]")
        assert "eof_action=pass" in g and "fade=t=out:st=5.40" in g

    def test_commands_add_one_unlooped_input(self, tmp_path):
        clip = str(tmp_path / "c.mp4")
        cmd = video._single_pass_long_form_cmd(
            [tmp_path / "a.png", tmp_path / "b.png"], "a.mp3", "brand.png", "o.mp4",
            scene_durations=[5, 5], url_pill_in="u.png",
            opening_clip_in=clip, opening_clip_seconds=6.0)
        i = cmd.index(clip)
        assert cmd[i - 1] == "-i" and cmd[i - 2] != "1"
        inputs = [k for k, x in enumerate(cmd) if x == "-i"]
        assert inputs.index(i - 1) == 5  # a, b, audio, brand, pill, clip
        graph = cmd[cmd.index("-filter_complex") + 1]
        assert "[5:v]scale" in graph
        cmd2 = video._long_form_cmd("a.mp3", "bg.mp4", "brand.png", "o.mp4",
                                    bg_is_video=True, url_pill_in="u.png",
                                    opening_clip_in=clip, opening_clip_seconds=6.0)
        assert "[4:v]scale" in cmd2[cmd2.index("-filter_complex") + 1]


class TestRecorded:
    def test_index_row_carries_the_arm(self, tmp_path):
        from engine.youtube_index import record_video

        path = tmp_path / "youtube_videos.json"
        record_video(video_id="abc", show_slug="spacex", episode=1, kind="long",
                     motion="long_motion_open", index_path=path)
        record_video(video_id="def", show_slug="spacex", episode=2, kind="long",
                     index_path=path)
        rows = {r["video_id"]: r for r in json.loads(path.read_text())["videos"]}
        assert rows["abc"]["motion"] == "long_motion_open"
        assert "motion" not in rows["def"]

    def test_growth_readout_reads_the_arms_and_never_the_stills(self):
        import importlib.util

        root = Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location(
            "byg", root / "scripts" / "build_youtube_growth.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        reach = {"videos": {}}
        stats = {"shows": {"s": {"videos": []}}}
        for i in range(50):
            arm = ("long_motion_open", "long_motion_control", "long_motion_stills")[i % 3]
            vid = f"v{i}"
            reach["videos"][vid] = {"kind": "long", "channel": "en", "motion": arm,
                                    "variant": "map_cut" if i % 2 else "map_kept",
                                    "views_by_age": {"7": 100}}
            stats["shows"]["s"]["videos"].append({
                "video_id": vid, "average_view_duration_s": 60,
                "average_view_percentage": 10,
                "retention_curve": [{"t": 10 / 600, "ratio": 0.9 if i % 3 == 0 else 0.8},
                                    {"t": 30 / 600, "ratio": 0.5}]})
        out = m.motion_ab(reach, stats)
        assert out["arms"]["long_motion_open"]["n"] == 17
        assert out["arms"]["long_motion_control"]["n"] == 17
        assert out["verdict"] is None  # under 20 curves an arm
        assert set(out["by_map_arm"]) == {"map_cut", "map_kept"}


class TestNoDoubleExposure:
    """Rehearsal Dec 1: the clip faded over its own source still (ghosting)."""

    def test_first_scene_ends_under_the_clip(self):
        sched = [(Path("a"), 12.0), (Path("b"), 10.0), (Path("c"), 8.0)]
        got = video._schedule_under_opening_clip(sched, 6.0)
        assert abs(got[0][1] - 4.8) < 1e-9
        assert got[1][0] == Path("b") and abs(got[1][1] - 17.2) < 1e-9
        assert abs(sum(d for _, d in got) - sum(d for _, d in sched)) < 1e-9
        assert got[2] == sched[2]

    def test_short_first_scene_is_left_alone(self):
        sched = [(Path("a"), 4.0), (Path("b"), 10.0)]
        assert video._schedule_under_opening_clip(sched, 6.0) == sched
