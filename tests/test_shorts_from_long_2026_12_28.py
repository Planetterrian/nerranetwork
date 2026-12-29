"""A Short that few people watch buys no pictures of its own (Dec 28 2026).

Patrick, on the xAI bill: "we should really get this under control", then
"Let's do B, C, D and I" from the list of savings. D: the hook Short of ten
shows, watched by one to six people, stops buying five upright pictures a day
(about $25 a month) and is shown in upright windows of the long video's
picture of the same story (``engine/short_from_long.py``). Register
``shorts-from-long-pictures-2026-12-28``.

Every fixture here is this file's own: no episode, no show's current state.
"""
from __future__ import annotations

import datetime as dt
import inspect
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from engine import dub_shorts, video  # noqa: E402
from engine import hook_motion_share as share  # noqa: E402
from engine import short_from_long as sfl  # noqa: E402
from engine import short_storyboard as sb  # noqa: E402
from engine.config import YouTubeConfig, load_config  # noqa: E402

SAID = (
    "A chip plant in the desert will run its first wafers before the spring. "
    "The builder says two thousand people work on the site every day now, "
    "and the water it needs comes back through a plant of its own next door. "
    "The first customers have paid for three years of what it makes. "
    "A second hall is going up beside it while the first one is tested. "
    "The state paid for the road, the power line and the training school. "
    "Nobody has said yet what a finished wafer from this hall will cost."
)
#: Two pictures' own words: the first said in the Short, the second not.
TOLD = "The state paid for the road, the power line and the training school"
ELSEWHERE = "Regulators in Brussels opened an inquiry into cloud contracts on Monday"


def _words(text: str = SAID, *, start: float = 0.0, per_word: float = 0.33,
           pause: float = 0.3) -> list:
    out, t = [], start
    for token in text.split():
        out.append({"word": f" {token}", "start": round(t, 3), "end": round(t + per_word, 3)})
        t += per_word + (pause if token.endswith((".", "!", "?")) else 0.0)
    return out


def _wide(path: Path, spots=(0.18, 0.5, 0.84), size=(1408, 792), shade=36) -> Path:
    """A wide picture with something to see at each of *spots*, the first the
    brightest."""
    im = Image.new("RGB", size, (shade, shade, shade + 6))
    draw = ImageDraw.Draw(im)
    for i, spot in enumerate(spots):
        x, y, r = int(size[0] * spot), int(size[1] * 0.42), 80
        tone = 250 - 45 * i
        draw.ellipse([x - r, y - r, x + r, y + r], fill=(tone, tone - 10, tone - 30))
    im.save(path, "JPEG", quality=92)
    return path


def _look(shot) -> tuple:
    return (str(shot.path), round(shot.zoom, 2), shot.focus if shot.zoom > 1 else None, shot.pan)


@pytest.fixture()
def show():
    """A show that buys none, whatever the shows' files say today."""
    cfg = load_config(ROOT / "shows" / "tesla.yaml")
    cfg.youtube.shorts_storyboard = True
    cfg.youtube.shorts_storyboard_dubs = True
    cfg.youtube.shorts_own_pictures = False
    return cfg


# ----------------------------------------------------------- whose picture --
class TestWhosePicture:
    @pytest.fixture()
    def pics(self, tmp_path):
        return [_wide(tmp_path / f"grok_{i:02d}.jpeg") for i in range(8)]

    def test_never_a_picture_of_another_story(self, pics):
        contexts = ["the hook", TOLD, ELSEWHERE, ELSEWHERE]
        assert sfl.own_story(pics[:4], contexts, SAID) == pics[:2]
        # Nothing known about the others: the hook's own picture alone.
        assert sfl.own_story(pics[:4], [], SAID) == pics[:1]
        assert sfl.own_story(pics[:4], contexts, "") == pics[:1]

    def test_the_number_in_its_name_says_which_story_a_picture_is(self, pics):
        """A picture that failed leaves a hole: the fourth file is not the
        fourth story."""
        contexts = ["the hook", ELSEWHERE, ELSEWHERE, TOLD]
        assert sfl.own_story([pics[0], pics[3]], contexts, SAID) == [pics[0], pics[3]]
        assert sfl.own_story([pics[0], pics[2]], contexts, SAID) == [pics[0]]

    def test_one_story_all_episode_long_shows_all_of_it(self, pics):
        assert sfl.own_story(pics, whole_episode=True) == pics[:sfl.MAX_PICTURES]

    def test_no_picture_no_short_from_it(self, tmp_path):
        assert sfl.own_story([]) == [] and sfl.own_story([tmp_path / "gone.jpeg"]) == []


# ---------------------------------------------------------------- windows --
class TestWindows:
    def test_the_first_holds_the_subject_and_none_repeats_another(self, tmp_path):
        pic = _wide(tmp_path / "w.jpeg", spots=(0.5, 0.18, 0.84))
        centres = sfl.windows(pic)
        assert len(centres) == 3
        assert abs(centres[0] - sb.subject_point(pic, zoom=3.16)[0]) < 0.05
        assert all(abs(a - b) >= sfl.MIN_APART - 0.02
                   for i, a in enumerate(centres) for b in centres[i + 1:])
        # Together they show the three things there are to see.
        half = 0.158
        assert all(any(abs(spot - c) < half for c in centres) for spot in (0.18, 0.5, 0.84))

    def test_a_picture_that_is_not_wide_has_none(self, tmp_path):
        upright = tmp_path / "u.jpeg"
        Image.new("RGB", (396, 704), (90, 90, 90)).save(upright)
        square = tmp_path / "s.jpeg"
        Image.new("RGB", (700, 700), (90, 90, 90)).save(square)
        broken = tmp_path / "b.jpeg"
        broken.write_bytes(b"not a picture")
        for pic in (upright, broken, tmp_path / "gone.jpeg"):
            assert sfl.windows(pic) == []
        assert len(sfl.windows(square)) <= 3

    def test_they_are_cut_upright_from_the_full_height(self, tmp_path):
        a, b = _wide(tmp_path / "grok_00.jpeg"), _wide(tmp_path / "grok_01.jpeg", shade=70)
        one = sfl.cut_windows([a], tmp_path / "one")
        two = sfl.cut_windows([a, b], tmp_path / "two")
        assert [w.source for w in one] == [a] * 3
        assert [w.source for w in two] == [a, a, b, b]
        for w in one + two:
            with Image.open(w.path) as im:
                assert im.height == 792 and im.width / im.height == pytest.approx(9 / 16, abs=0.002)
        # Many pictures: one window each, the best.
        many = [_wide(tmp_path / f"grok_{i:02d}.jpeg") for i in range(2, 7)]
        assert [w.source for w in sfl.cut_windows(many, tmp_path / "many")] == many

    def test_one_still_is_not_a_short(self, tmp_path):
        upright = tmp_path / "u.jpeg"
        Image.new("RGB", (396, 704), (90, 90, 90)).save(upright)
        assert sfl.cut_windows([upright], tmp_path / "x") == []
        assert sfl.cut_windows([], tmp_path / "y") == []


# ------------------------------------------------------------------ shots --
class TestShots:
    @pytest.fixture(params=[1, 2, 3, 5])
    def row(self, request, tmp_path):
        pics = [_wide(tmp_path / f"grok_{i:02d}.jpeg", shade=36 + 12 * i)
                for i in range(request.param)]
        return sfl.cut_windows(pics, tmp_path / "cut")

    def _shots(self, row, **kw):
        return sfl.shots_for(row, _words(), 0.0, 35.0, end_card_s=3.0, **kw)

    def test_they_add_up_and_none_is_shown_twice(self, row):
        shots = self._shots(row)
        assert 7 <= len(shots) <= 10
        assert sum(s.seconds for s in shots) == pytest.approx(35.0, abs=0.01)
        assert len({_look(s) for s in shots}) == len(shots)
        # The last one runs on under the end card.
        assert all(1.8 <= s.seconds <= 6.0 for s in shots[:-1]), [s.seconds for s in shots]

    def test_every_change_falls_where_the_voice_draws_breath(self, row):
        words, at = _words(), 0.0
        ends = [w["end"] for w in words]
        for shot in self._shots(row)[:-1]:
            at += shot.seconds
            # Never in the middle of a word.
            assert not any(w["start"] + 0.1 < at < w["end"] - 0.02 for w in words), at
            assert min(abs(at - e) for e in ends) < 0.45

    def test_a_travel_arrives_where_the_next_look_is(self, row):
        shots = self._shots(row)
        cut = {w.path: w for w in row}
        travels = [i for i, s in enumerate(shots) if s.pan]
        assert travels or len({w.source for w in row}) > 3
        for i in travels:
            a, b = shots[i].pan
            assert 0.0 < abs(b - a) <= sfl.PAN_MAX + 1e-6
            assert abs(b - a) <= sfl.PAN_PER_SECOND * shots[i].seconds + 1e-3
            assert any(w.centre == b for w in row if w.source == shots[i].path)
            after = cut.get(shots[i + 1].path) if i + 1 < len(shots) else None
            if after and after.source == shots[i].path:
                assert after.centre == b

    def test_nothing_jumps_back_after_the_opening_clip(self, row, tmp_path):
        clip = tmp_path / "clip.mp4"
        clip.write_bytes(b"x")
        shots = self._shots(row, clips={0: (clip, 4.0)})
        assert shots[0].video and shots[0].path == clip
        assert sum(s.seconds for s in shots) == pytest.approx(35.0, abs=0.01)
        # The clip was made from the first window: no still of it comes next.
        assert shots[1].path != row[0].path
        assert len({_look(s) for s in shots}) == len(shots)
        # A clip that never arrived is no clip.
        gone = self._shots(row, clips={0: (tmp_path / "gone.mp4", 4.0)})
        assert not any(s.video for s in gone)

    def test_a_photograph_stands_in_for_a_look(self, row, tmp_path):
        photo = _wide(tmp_path / "photo.jpeg")
        asked = []

        def _photos(beats):
            asked.append(len(beats))
            return {2: (photo, ("Ceres", "NASA"))}
        shots = self._shots(row, photos=_photos)
        assert asked and [s.label for s in shots if s.path == photo] == [("Ceres", "NASA")]
        assert sum(s.seconds for s in shots) == pytest.approx(35.0, abs=0.01)

    def test_nothing_to_go_on_gives_nothing(self, row):
        assert sfl.shots_for(row, [], 0.0, 35.0) == []
        assert sfl.shots_for(row[:1], _words(), 0.0, 35.0) == []
        assert sfl.shots_for([], _words(), 0.0, 35.0) == []


# ----------------------------------------------------------------- render --
class TestTheTravel:
    def test_its_chain_scales_once_and_moves_the_window(self, tmp_path):
        pic = _wide(tmp_path / "w.jpeg")
        graph = video._storyboard_filter_graph([sb.Shot(pic, 3.0, pan=(0.3, 0.45))])
        assert graph.count("scale=") == 1 and "zoompan" not in graph
        # Full colour until the crop, or the window could only step by two.
        assert graph.index("yuv444p") < graph.index("crop=") < graph.index("yuv420p")
        assert "trim=end_frame=90" in graph

    @pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
    def test_a_real_one_moves_evenly_and_lands(self, tmp_path):
        """The picture is a ramp, dark on the left: a frame's brightness says
        where the window stands."""
        ramp = Image.new("L", (1024, 576))
        ramp.putdata([int(255 * x / 1023) for _y in range(576) for x in range(1024)])
        pic = tmp_path / "ramp.png"
        ramp.convert("RGB").save(pic)
        shots = [sb.Shot(pic, 1.0, pan=(0.3, 0.7)), sb.Shot(pic, 0.5, pan=(0.6, 0.4))]
        out = tmp_path / "board.mp4"
        subprocess.run(video._storyboard_cmd(shots, out, width=108, height=192),
                       check=True, capture_output=True, timeout=120)
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(out), "-vf", "scale=1:1:flags=area,format=gray",
             "-f", "rawvideo", "-"], check=True, capture_output=True, timeout=60).stdout
        assert len(raw) == 45
        first, second = list(raw[:30]), list(raw[30:])
        assert all(b >= a for a, b in zip(first, first[1:]))
        assert all(b <= a for a, b in zip(second, second[1:]))
        assert max(b - a for a, b in zip(first, first[1:])) <= 6
        # A share of 0.4 of the ramp, within what the encoder rounds.
        assert first[-1] - first[0] == pytest.approx(0.4 * 219, abs=14)


# -------------------------------------------------------------- the runner --
class TestTheRunner:
    def _source(self):
        import run_show
        return inspect.getsource(run_show._publish_youtube)

    def test_the_beats_are_planned_and_xai_is_asked_nothing(self, show, monkeypatch, tmp_path):
        import run_show
        monkeypatch.setattr(sb, "make_board",
                            lambda *a, **k: pytest.fail("a scene was asked for"))
        monkeypatch.setattr("engine.visual_reuse.load_transcript_words", lambda _p: _words())
        source = (tmp_path / "a.mp3", tmp_path / "t.json", _words())
        board, src = run_show._plan_hook_board(
            show, early_plan=[(0.0, 35.0, "hook_open")], hook="h", digest_text="d",
            headlines=[], source=lambda words, offset: source,
            transcript_path=tmp_path / "t.json", caption_tx=lambda p: p, tracker=None)
        assert src is source and len(board.beats) >= 2 and not board.scenes
        # What is said in the Short, to know which pictures are its own.
        assert "training school" in " ".join(board.contexts)

    def test_no_upright_picture_is_asked_for(self):
        src = self._source()
        ours, theirs = src.index("if _shorts_from_long:\n                _short_windows"), \
            src.index("elif _portrait_consumers:")
        assert ours < theirs < src.index('aspect="9:16", label_suffix="_short"')
        assert "_fresh_short_scene_count = 0" in src[src.index("_shorts_from_long = "):ours]

    def test_a_day_without_a_long_video_keeps_its_one_picture(self):
        """It was drawn, paid for and dropped: the gallery wanted two. An
        episode that buys no upright ones would have had none on the site."""
        src = self._source()
        assert "len(result.scene_set) >= min(2, count)" in src
        assert "len(result.scene_set) >= 2:" not in src

    def test_what_was_shown_is_on_the_record(self, show, tmp_path):
        from engine.metrics import PipelineMetrics
        from engine.pipeline import record_youtube_outcomes
        m = PipelineMetrics(show_slug="s", episode_num=1)
        record_youtube_outcomes(m, {"shorts_long_pictures": 2, "shorts_storyboard_shots": 8,
                                    "shorts_storyboard_beats": 5}, 1.0, config=show)
        assert m.counters["shorts_long_pictures"] == 2
        assert "shorts_storyboard_pictures" not in m.counters
        src = self._source()
        assert 'else "long" if _short_windows else "story"' in src
        # The free test video says it too.
        report = (ROOT / "scripts" / "rehearse_video.py").read_text(encoding="utf-8")
        assert '"shorts_long_pictures",' in report.split("REPORT_KEYS = (")[1].split(")")[0]

    def test_the_words_over_each_picture_are_kept(self):
        """``own_story`` reads them: a picture of the body belongs to the Short
        when the Short speaks its words."""
        from engine.story_body import StoryBody
        assert StoryBody().spoken == []
        src = inspect.getsource(sys.modules[StoryBody.__module__].plan)
        assert "out.spoken.append(w.passages[k] if k < len(w.passages) else \"\")" in src


# ------------------------------------------------------------------- dubs --
class TestTheDubs:
    @pytest.fixture(autouse=True)
    def _no_clip(self, show, tmp_path, monkeypatch):
        show.episode.output_dir = str(tmp_path / "digests")
        monkeypatch.setattr(share, "dub_short_kwargs", lambda *a, **k: ({}, "hook_stills"))
        monkeypatch.setattr(share, "later_clips",
                            lambda *a, **k: pytest.fail("a clip of a picture it does not have"))

    def _ask(self, cfg, tmp_path, **kw):
        args = dict(short_idx=0, window_label="hook_open", lang="ru", words=_words(),
                    start_s=0.0, duration_s=35.0, scenes=[], entries=[], work_dir=tmp_path,
                    cover=tmp_path / "cover.jpg", headline="Заголовок",
                    wide=[_wide(tmp_path / "long_0.jpg")])
        args.update(kw)
        return dub_shorts.short_visuals(cfg, 7, **args)

    def test_the_hook_short_is_told_in_the_long_videos_picture(self, show, tmp_path):
        v = self._ask(show, tmp_path)
        assert v.pictures == "long" and v.thumbnail.name == "window_00_0.jpeg"
        assert sum(s.seconds for s in v.render["shots"]) == pytest.approx(35.0, abs=0.01)
        assert len(v.render["shots"]) >= 7

    def test_the_english_opening_clip_opens_it(self, show, tmp_path, monkeypatch):
        clip = tmp_path / "c0.mp4"
        clip.write_bytes(b"x")
        monkeypatch.setattr(share, "dub_short_kwargs", lambda *a, **k: (
            {"clip_paths": [clip], "clip_seconds": 4.0, "min_clips": 1}, "motion_open"))
        v = self._ask(show, tmp_path)
        assert v.variant == "motion_open" and v.pictures == "long"
        assert v.render["shots"][0].path == clip

    def test_a_short_of_another_story_still_gets_its_own(self, show, tmp_path, monkeypatch):
        own = [_wide(tmp_path / f"own{i}.jpg") for i in range(4)]

        def _window(config, **kw):
            board = sb.Storyboard(beats=sb.plan_beats(_words(), 0.0, 35.0, 4, end_card_s=3.0),
                                  scenes=["a", "b", "c", "d"])
            return sb.BoardPictures(board=board, pictures=own, cost_usd=0.08)
        monkeypatch.setattr(sb, "picture_window", _window)
        v = self._ask(show, tmp_path, short_idx=1, window_label="qualified")
        assert v.pictures == "story" and v.thumbnail == own[0]

    def test_a_show_that_buys_its_pictures_is_left_as_it_was(self, show, tmp_path):
        show.youtube.shorts_own_pictures = True
        v = self._ask(show, tmp_path)
        assert v.render == {"scene_paths": None} and v.pictures == "" and v.thumbnail is None

    def test_both_publishers_hand_over_the_first_wide_picture(self):
        for name in ("ru_dub", "lang_dub"):
            src = (ROOT / "engine" / f"{name}.py").read_text(encoding="utf-8")
            assert src.count("wide=_thumb_scenes[:1]") == 1, name


# --------------------------------------------------------------- switches --
class TestTheSwitch:
    def test_only_the_shows_whose_shorts_are_watched_buy(self):
        assert YouTubeConfig().shorts_own_pictures is True
        buys = set()
        for path in sorted((ROOT / "shows").glob("*.yaml")):
            if path.name.startswith("_") or path.name == "network_meta.yaml":
                continue
            if not sfl.enabled(load_config(path)):
                continue
            raw = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("youtube") or {}
            assert raw.get("shorts_own_pictures") is not True, path.name
            buys.add(path.stem)
        assert not buys & {"tesla", "spacex", "fascinating_frontiers", "privet_russian"}
        assert {"mag7", "ai_chips", "omni_view", "planetterrian", "first_principles",
                "unintended_consequences", "models_agents"} <= buys

    def test_the_scene_bench_writes_nothing_for_them(self, show, tmp_path):
        import scene_bench
        assert "nothing written" in scene_bench.short(show, tmp_path / "t.json", [], "", "")[0]


# --------------------------------------------------------------- readouts --
class TestTheReadout:
    def _row(self, day, views, **kw):
        return {"kind": "short", "show": kw.pop("show", "s"), "channel": "en",
                "window": "hook_open", "published": day,
                "views_by_age": {"3": views, "7": views},
                "avp_by_age": {"3": 60.0, "7": 60.0}, "avd_by_age": {"7": 20}, **kw}

    def test_each_show_is_read_against_itself(self):
        from build_youtube_growth import STORYBOARD_START, storyboard_shift
        from generate_dashboard import _called_points
        start = dt.date.fromisoformat(STORYBOARD_START)
        rows = [self._row(str(start - dt.timedelta(days=1 + i % 20)), 4) for i in range(22)]
        rows += [self._row(str(start + dt.timedelta(days=i % 20)), 3, pictures="long")
                 for i in range(22)]
        reach = {"videos": {str(i): r for i, r in enumerate(rows)}}
        cell = storyboard_shift(reach, pictures="long")["cells"]["en_hook"]
        assert cell["views_ratio_by_show"] == 0.75 and cell["verdict"] is not None
        assert _called_points({"en_hook": cell}, lambda c: c["views_ratio_by_show"],
                              digits=2) == 0.75
        # They are not Shorts told in pictures of their own.
        own = storyboard_shift(reach)["cells"].get("en_hook")
        assert own is None or own["verdict"] is None

    def test_its_register_entry_can_be_read(self):
        entries = yaml.safe_load((ROOT / "docs" / "experiments.yaml").read_text(encoding="utf-8"))
        entry = next(e for e in entries["experiments"]
                     if e["id"] == "shorts-from-long-pictures-2026-12-28")
        assert entry["metric"] == "shorts_from_long_views_ratio"
        assert re.fullmatch(r">= 0\.7", entry["target_rule"])
        source = (ROOT / "scripts" / "generate_dashboard.py").read_text(encoding="utf-8")
        assert 'out["shorts_from_long_views_ratio"]' in source
