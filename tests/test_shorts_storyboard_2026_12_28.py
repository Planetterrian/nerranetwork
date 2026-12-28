"""A Short is told in pictures of its own story (Dec 28 2026).

docs/reviews/video_pipeline_review_2026_12_28.md, findings 3 and 5: a hook
Short is 35 seconds about one story and was shown with the day's other
stories; every Russian and French Short opened on the LAST story's picture,
and their second and third Shorts showed the hook's; captions lost names the
script spells right; the end card covered the captions; the X copy rendered
the same pictures twice. Registers ``shorts-storyboard-2026-12-28`` and
``hook-short-full-motion-2026-12-28``.

Every fixture here is this file's own: no episode, no show's current state.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from engine import dub_shorts, video  # noqa: E402
from engine import hook_motion_share as share  # noqa: E402
from engine import hook_short_motion as hm  # noqa: E402
from engine import short_storyboard as sb  # noqa: E402
from engine.config import load_config  # noqa: E402

NARRATION = (
    "Engineers at the launch site rolled the booster to the pad before dawn today. "
    "The U.S. Space Force cleared Falcon 9 for a night flight over the Atlantic Ocean. "
    "Crews fixed a valve that had held the rocket back for nine long days, "
    "and the tanks were filled again in the dark while the wind dropped. "
    "The first stage came home to a ship 600 kilometres out at sea after sunrise. "
    "Its next cargo is a weather satellite that will watch the northern storms. "
    "Forecasters have waited three years for the instrument it carries up there."
)


def _words(text: str = NARRATION, *, start: float = 0.0, per_word: float = 0.38,
           pause: float = 0.3) -> list:
    """Whisper-shaped words: a steady reader with a breath at full stops."""
    out, t = [], start
    for token in text.split():
        out.append({"word": f" {token}", "start": round(t, 3), "end": round(t + per_word, 3)})
        t += per_word + (pause if token.endswith((".", "!", "?")) else 0.0)
    return out


def _picture(path: Path, shade: int = 40, size=(396, 704), spot=(0.3, 0.3)) -> Path:
    im = Image.new("RGB", size, (shade, shade, shade))
    x, y = int(size[0] * spot[0]), int(size[1] * spot[1])
    ImageDraw.Draw(im).ellipse([x - 40, y - 40, x + 40, y + 40], fill=(250, 240, 200))
    im.save(path, "JPEG")
    return path


@pytest.fixture()
def show():
    cfg = load_config(ROOT / "shows" / "tesla.yaml")
    cfg.youtube.shorts_storyboard = True
    cfg.youtube.shorts_storyboard_dubs = True
    return cfg


# ------------------------------------------------------------------ beats --
class TestBeats:
    def test_they_cover_the_short_and_none_is_a_flash(self):
        beats = sb.plan_beats(_words(), 0.0, 32.0, 5, end_card_s=3.0)
        assert len(beats) == 5
        assert beats[0].start == 0.0 and beats[-1].end == 32.0
        assert all(a.end == b.start for a, b in zip(beats, beats[1:]))
        assert all(b.visible_end - b.start >= sb.MIN_BEAT_S - 0.01 for b in beats)
        # The last picture runs on under the end card.
        assert beats[-1].visible_end == 29.0
        # The first cut comes early, while the opening clip still fills it.
        assert beats[0].seconds <= sb.OPENING_BEAT_S * sb.MAX_STRETCH + 0.01

    def test_a_cut_never_lands_inside_a_name_or_a_number(self):
        assert sb._boundary_cost("Falcon", "9") > sb._boundary_cost("flight", "over")
        assert sb._boundary_cost("600", "kilometres") > sb._boundary_cost("sea", "after")
        assert sb._boundary_cost("Space", "Force") > sb._boundary_cost("dark", "while")
        assert sb._boundary_cost("today.", "The") == 0.0
        # "U.S." ends in a full stop and ends no sentence.
        assert not sb._is_sentence_end("U.S.", "Space")
        for beat in sb.plan_beats(_words(), 0.0, 32.0, 5, end_card_s=3.0)[:-1]:
            assert not beat.text.endswith(("Falcon", "Space", "600", "U.S."))

    def test_each_beat_carries_the_words_spoken_over_it(self):
        beats = sb.plan_beats(_words(), 0.0, 32.0, 5, end_card_s=3.0)
        said = " ".join(b.text for b in beats)
        assert NARRATION.startswith(said)
        assert beats[0].text.startswith("Engineers at the launch site")

    def test_the_picture_changes_where_the_voice_goes_on_to_the_next_story(self):
        """Planetterrian Ep287's Short told of an ultrasound study over the
        mice of the story before."""
        first = "One two three four five six seven eight. " * 9
        words = _words(first, per_word=0.3, pause=0.25)
        even = [b.start for b in sb.plan_beats(words, 0.0, 28.0, 3)]
        for i, w in enumerate(words):               # a full second before word 56
            if i >= 56:
                w["start"], w["end"] = w["start"] + 0.75, w["end"] + 0.75
        beats = sb.plan_beats(words, 0.0, 28.0, 3)
        assert words[56]["start"] - words[55]["end"] == pytest.approx(1.0)
        assert min(abs(b.start - words[56]["start"]) for b in beats) < 0.2
        assert min(abs(t - words[56]["start"] + 0.75) for t in even) > 1.0
        # A breath in the middle of a sentence is no change of story.
        assert sb._boundaries([("nine", 0.0, 0.4), ("lives", 2.0, 2.4)])[0].cost > 0

    def test_a_number_is_read_in_one_piece(self):
        # Whisper hands "25,846" over as "25" and ",846".
        words = _words("The count of ships reached 25 ,846 by noon. " * 6)
        said = " ".join(b.text for b in sb.plan_beats(words, 0.0, 32.0, 3))
        assert "25,846" in said and " ," not in said

    def test_a_short_that_starts_later_reads_its_own_words(self):
        # A window Short starts mid-episode, on the episode's clock.
        beats = sb.plan_beats(_words(start=100.0), 100.0, 32.0, 4, end_card_s=3.0)
        assert beats[0].text.startswith("Engineers") and beats[-1].end == 32.0

    def test_too_little_speech_gives_nothing(self):
        assert sb.plan_beats(_words("Only five words are here."), 0.0, 32.0, 5) == []
        assert sb.plan_beats([], 0.0, 32.0, 5) == []
        assert sb.plan_beats(_words(), 0.0, 3.0, 5) == []
        assert sb.plan_beats([{"word": None}], 0.0, 32.0, 5) == []

    def test_a_brief_short_gets_fewer_beats(self):
        assert 1 < len(sb.plan_beats(_words(), 0.0, 11.0, 5, end_card_s=0.0)) < 5


# ------------------------------------------------------------------ shots --
class TestShots:
    @pytest.fixture()
    def board(self, tmp_path):
        beats = sb.plan_beats(_words(), 0.0, 32.0, 5, end_card_s=3.0)
        return beats, [_picture(tmp_path / f"grok_{i:02d}.jpeg", 30 + 10 * i) for i in range(5)]

    def test_they_add_up_to_the_short(self, board):
        beats, pics = board
        shots = sb.shot_list(beats, pics)
        assert sum(s.seconds for s in shots) == pytest.approx(32.0, abs=0.01)
        assert len(shots) > len(beats)
        assert all(s.seconds >= sb.MIN_SHOT_S - 0.01 for s in shots)

    def test_no_framing_is_shown_twice(self, board):
        beats, pics = board
        shots = sb.shot_list(beats, pics)
        assert len({(s.path, s.zoom) for s in shots}) == len(shots)
        # Whole then close, close then whole: never the same move twice.
        assert [s.zoom > 1 for s in shots[:4]] == [False, True, True, False]

    def test_the_pictures_keep_the_story_order(self, board):
        beats, pics = board
        assert list(dict.fromkeys(s.path for s in sb.shot_list(beats, pics))) == pics

    def test_a_returning_picture_starts_on_the_other_framing(self, board):
        beats, pics = board
        shots = sb.shot_list(beats, pics[:2])
        opens = {}
        for beat in beats:
            t = 0.0
            for s in shots:
                if abs(t - beat.start) < 0.01:
                    opens.setdefault(s.path, []).append(s.zoom > 1)
                t += s.seconds
        assert all(a != b for turns in opens.values() for a, b in zip(turns, turns[1:]))

    def test_nothing_jumps_back_after_a_clip(self, board, tmp_path):
        beats, pics = board
        clip = tmp_path / "clip.mp4"
        clip.write_bytes(b"x")
        shots = sb.shot_list(beats, pics, clips={0: (clip, 4.0)})
        assert shots[0].video and shots[0].path == clip
        # The clip starts from picture 0, so picture 0 is not shown again.
        assert pics[0] not in [s.path for s in shots]
        assert sum(s.seconds for s in shots) == pytest.approx(32.0, abs=0.01)

    def test_a_clip_is_slowed_a_little_and_never_a_lot(self, board, tmp_path):
        clip = tmp_path / "clip.mp4"
        clip.write_bytes(b"x")
        focus = (0.5, 0.5)
        near = sb._clip_shots(None, clip, 5.0, sb.Beat(0, 5.5, 5.5), focus, lead_in=True)
        assert near[0].stretch == pytest.approx(1.1)
        still = _picture(tmp_path / "still.jpeg")
        far = sb._clip_shots(still, clip, 5.0, sb.Beat(0, 8.0, 8.0), focus, lead_in=True)
        # The still leads INTO the clip that was made from it.
        assert [s.video for s in far] == [False, True] and far[1].stretch == 1.0
        assert sum(s.seconds for s in far) == pytest.approx(8.0)

    def test_the_closer_framing_finds_the_subject(self, tmp_path):
        left = sb.subject_point(_picture(tmp_path / "l.jpeg", spot=(0.25, 0.35)))
        right = sb.subject_point(_picture(tmp_path / "r.jpeg", spot=(0.75, 0.35)))
        assert left[0] < 0.5 < right[0]
        # And never asks for pixels outside the picture.
        half = 0.5 / sb.CLOSE_ZOOM
        for x, y in (left, right):
            assert half - 0.001 <= x <= 1 - half + 0.001
            assert half - 0.001 <= y <= 1 - half + 0.001
        assert sb.subject_point(tmp_path / "missing.jpeg") == sb._CENTRE

    def test_a_picture_that_never_arrived_means_one_beat_fewer(self, board):
        beats, pics = board
        shots = sb.shots_for(pics[:4], _words(), 0.0, 32.0, end_card_s=3.0, beats=beats)
        assert list(dict.fromkeys(s.path for s in shots)) == pics[:4]
        assert sum(s.seconds for s in shots) == pytest.approx(32.0, abs=0.01)
        assert sb.shots_for(pics[:1], _words(), 0.0, 32.0, beats=beats) == []


# ----------------------------------------------------------------- scenes --
SCENES = [
    "a white booster rolling on its transporter toward a floodlit launch pad, low angle at blue hour",
    "a tall rocket standing on the pad under a clear night sky, wide shot across dark water",
    "gloved hands turning a steel valve on a frosted pipe, close view under work lights",
    "an empty landing ship on a calm ocean seen from high above in early morning light",
    "a boxy weather satellite with gold foil in a bright clean room, medium shot",
]


class TestScenes:
    @pytest.fixture()
    def beats(self):
        return sb.plan_beats(_words(), 0.0, 32.0, 5, end_card_s=3.0)

    def _answer(self, monkeypatch, scenes):
        seen = {}

        def _call(prompt, **kw):
            seen["prompt"] = prompt
            return json.dumps(scenes), {}
        monkeypatch.setattr("engine.generator._call_grok", _call)
        return seen

    def test_one_call_reads_every_passage_in_order(self, beats, monkeypatch):
        from engine.picture_people import RULE
        seen = self._answer(monkeypatch, SCENES)
        got = sb.write_scenes(beats, hook="Falcon 9 flies again", story="The valve was fixed.")
        assert got == SCENES
        prompt = seen["prompt"]
        spots = [prompt.index(b.text) for b in beats]
        assert spots == sorted(spots)
        assert RULE in prompt and "Falcon 9 flies again" in prompt
        assert "The valve was fixed." in prompt
        assert "gone on to the day's next story" in prompt

    def test_every_scene_stands_by_itself(self, beats, monkeypatch):
        """Tesla Ep709 (Dec 28 2026 rehearsal): the third picture was asked for
        "the car" and got a gold saloon of no make. Said last, it is heeded."""
        from engine.scene_briefs import EACH_ALONE
        seen = self._answer(monkeypatch, SCENES)
        sb.write_scenes(beats, hook="h")
        assert seen["prompt"].endswith(EACH_ALONE)

    def test_the_prompt_shows_no_specimen_scene(self, beats, monkeypatch):
        seen = self._answer(monkeypatch, SCENES)
        sb.write_scenes(beats, hook="h")
        # De-seed by shape: nothing in quotation marks but the show's name.
        assert re.findall(r'"([^"]+)"', seen["prompt"]) == ["a daily news podcast"]

    def test_too_few_usable_scenes_keep_the_old_pictures(self, beats, monkeypatch):
        self._answer(monkeypatch, SCENES[:2])
        assert sb.write_scenes(beats, hook="h") == []
        assert sb.make_board(_words(), 0.0, 32.0, 5, end_card_s=3.0) is None

    def test_an_answer_with_things_to_read_is_asked_for_once_more(self, beats, monkeypatch):
        """One scene may be missing; two sheets of code in one answer are not
        a reason to show the day's other stories."""
        from engine.scene_briefs import NOTHING_TO_READ
        page = "a printed code page pinned to a cork board beside a window, close view"
        answers = [SCENES[:3] + [page, page.replace("cork", "white")], SCENES]
        asked = []

        def _call(prompt, **_kw):
            asked.append(prompt)
            return json.dumps(answers[len(asked) - 1]), {}
        monkeypatch.setattr("engine.generator._call_grok", _call)
        assert sb.write_scenes(beats, hook="h") == SCENES
        assert len(asked) == 2 and NOTHING_TO_READ in asked[0]
        assert asked[1].startswith(asked[0]) and "turned down" in asked[1]

    def test_a_failed_call_keeps_the_old_pictures(self, beats, monkeypatch):
        def _boom(*_a, **_k):
            raise RuntimeError("model down")
        monkeypatch.setattr("engine.generator._call_grok", _boom)
        assert sb.write_scenes(beats, hook="h") == []

    def test_one_scene_short_is_cut_again_for_four(self, monkeypatch):
        self._answer(monkeypatch, SCENES[:4])
        board = sb.make_board(_words(), 0.0, 32.0, 5, end_card_s=3.0)
        assert len(board.beats) == len(board.scenes) == 4

    def test_every_brief_keeps_the_subject_off_the_captions(self):
        board = sb.Storyboard(beats=[], scenes=["a rocket at dawn."])
        assert board.briefs() == [
            f"a rocket at dawn, one single scene filling the frame, {sb.COMPOSITION_HINT}"]

    def test_a_picture_knows_its_scene(self):
        board = sb.Storyboard(beats=[], scenes=SCENES)
        assert sb.scene_of(board, "/x/grok_02.jpeg") == SCENES[2]
        assert sb.scene_of(board, "/x/cover.png") == "" == sb.scene_of(None, "grok_00.jpeg")


# ----------------------------------------------------------------- render --
class TestTheRender:
    def test_ten_shots_end_on_the_shorts_last_frame(self):
        shots = [sb.Shot(Path("a"), s) for s in (3.21, 1.87, 4.44, 2.05, 6.013, 3.337, 2.2)]
        frames = video._shot_frames(shots, 30)
        assert sum(frames) == round(sum(s.seconds for s in shots) * 30)

    def test_each_kind_of_shot(self):
        graph = video._storyboard_filter_graph([
            sb.Shot(Path("clip.mp4"), 4.4, video=True, stretch=1.1),
            sb.Shot(Path("a.jpeg"), 3.0),
            sb.Shot(Path("a.jpeg"), 3.0, zoom=1.35, focus=(0.4, 0.45))])
        clip, whole, close, joined = graph.split(";")
        assert "setpts=1.1000*(PTS-STARTPTS)" in clip and "trim=end_frame=132" in clip
        assert "crop=w=iw/1.3500" not in whole and "zoompan" in whole
        assert close.startswith("[2:v]crop=w=iw/1.3500:h=ih/1.3500:x=iw*0.4000-ow/2")
        assert "trim=end_frame=90" in whole and "trim=end_frame=90" in close
        # Hard cuts on the words: no crossfade smears the join.
        assert "xfade" not in graph and joined.endswith("concat=n=3:v=1:a=0[v]")

    def _build(self, monkeypatch, tmp_path, **kw):
        calls = []

        def _run(cmd, **k):
            calls.append((k.get("label", ""), [str(c) for c in cmd]))
            Path(cmd[-1]).write_bytes(b"mp4")
        monkeypatch.setattr(video, "_run_ffmpeg", _run)
        cover = tmp_path / "cover.jpg"
        Image.new("RGB", (600, 600), (20, 30, 60)).save(cover)
        audio = tmp_path / "a.mp3"
        audio.write_bytes(b"x")
        out = tmp_path / kw.pop("name", "short.mp4")
        video.build_short_video(audio, cover, out, duration=32.0, **kw)
        return out, calls

    def test_the_x_copy_is_composed_over_the_same_pictures(self, monkeypatch, tmp_path):
        pics = [_picture(tmp_path / f"grok_{i:02d}.jpeg") for i in range(2)]
        shots = [sb.Shot(pics[0], 16.0), sb.Shot(pics[1], 16.0)]
        out, calls = self._build(monkeypatch, tmp_path, shots=shots, scene_paths=pics)
        assert [label for label, _ in calls].count("storyboard render") == 1
        ground = video.short_background(out)
        assert ground is not None and ground.name == "short_storyboard.mp4"
        _x, again = self._build(monkeypatch, tmp_path, shots=shots, scene_paths=pics,
                                background_path=ground, name="x.mp4")
        assert len(again) == 1 and str(ground) in again[0][1]

    def test_a_failed_storyboard_still_ships_the_short(self, monkeypatch, tmp_path):
        pics = [_picture(tmp_path / f"grok_{i:02d}.jpeg") for i in range(3)]

        def _boom(*_a, **_k):
            raise RuntimeError("ffmpeg died")
        monkeypatch.setattr(video, "_render_storyboard", _boom)
        out, calls = self._build(monkeypatch, tmp_path, scene_paths=pics,
                                 shots=[sb.Shot(pics[0], 32.0)])
        assert out.exists() and len(calls) >= 2

    def test_only_a_background_as_long_as_the_short_is_offered(self, tmp_path):
        out = tmp_path / "s.mp4"
        (tmp_path / "s_short_slides.mp4").write_bytes(b"x")   # the looped slideshow
        assert video.short_background(out) is None
        (tmp_path / "s_short_hybrid.mp4").write_bytes(b"x")
        assert video.short_background(out).name == "s_short_hybrid.mp4"

    @pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
    def test_a_real_render_is_as_long_as_its_words(self, tmp_path):
        pics = [_picture(tmp_path / f"grok_{i:02d}.jpeg", 30 + 60 * i) for i in range(2)]
        shots = [sb.Shot(pics[0], 0.71), sb.Shot(pics[1], 0.53, zoom=1.35, focus=(0.4, 0.4)),
                 sb.Shot(pics[0], 0.77)]
        out = tmp_path / "board.mp4"
        subprocess.run(video._storyboard_cmd(shots, out, width=108, height=192),
                       check=True, capture_output=True, timeout=120)
        n = subprocess.run(
            ["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
             "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(out)],
            capture_output=True, text=True, timeout=60).stdout.strip().rstrip(",")
        assert int(n) == round(2.01 * 30)


# -------------------------------------------------------------- end card --
class TestEndCard:
    def test_the_captions_stand_clear_of_it(self, tmp_path):
        from engine import publisher
        cover = tmp_path / "cover.jpg"
        Image.new("RGB", (800, 800), (200, 40, 40)).save(cover)
        strip = tmp_path / "strip.png"
        Image.new("RGB", (832, 260), (40, 200, 40)).save(strip)
        out = tmp_path / "card.png"
        publisher.generate_shorts_end_card(cover, out, show_name="A Show With A Name",
                                           site_image_path=strip)
        card = Image.open(out)
        assert card.mode == "RGBA" and card.size == (1080, 1920)
        alpha = card.getchannel("A")
        # The panel is solid; the story's last picture moves on around it.
        x0, y0, x1, y1 = publisher._END_PANEL
        assert alpha.getpixel(((x0 + x1) // 2, y1 - 20)) >= 200
        assert alpha.getpixel((540, 20)) < 60
        # Captions are drawn from y 1455 down.
        assert y1 + 44 < 1455
        assert max(alpha.getpixel((x, 1460)) for x in range(0, 1080, 40)) < 230

    def test_it_renders_without_cover_or_strip(self, tmp_path):
        from engine.publisher import generate_shorts_end_card
        out = tmp_path / "card.png"
        generate_shorts_end_card(tmp_path / "none.jpg", out, show_name="Шоу",
                                 main_text="ПОДПИСАТЬСЯ", sub_text="Каждый день")
        assert Image.open(out).size == (1080, 1920)


# ------------------------------------------------------------ dub Shorts --
def _row(n, when, use="social", prompt="p", slug="s", ep="ep007"):
    return {"show_slug": slug, "episode_id": ep, "intended_use": use,
            "original_url": f"https://g/{n}.jpg", "generated_at": when, "prompt": prompt}


class TestDubGallery:
    def _manifest(self, tmp_path, rows):
        p = tmp_path / "m.json"
        p.write_text(json.dumps({"images": rows}))
        return p

    def test_the_first_story_comes_first(self, tmp_path):
        # The manifest lists the newest first.
        from engine.ru_dub import gallery_images_for_episode
        m = self._manifest(tmp_path, [_row(i, f"2026-12-27T10:00:{i:02d}Z") for i in (3, 2, 1, 0)])
        assert gallery_images_for_episode("s", 7, intended_use="social", manifest_path=m) == [
            f"https://g/{i}.jpg" for i in range(4)]

    def test_a_second_render_replaces_the_first(self, tmp_path):
        from engine.ru_dub import gallery_entries_for_episode
        m = self._manifest(tmp_path, [
            _row("new1", "2026-12-27T14:00:09+00:00"), _row("new0", "2026-12-27T14:00:01+00:00"),
            _row("old1", "2026-12-27T10:00:09+00:00"), _row("old0", "2026-12-27T10:00:01+00:00")])
        assert [r["original_url"] for r in gallery_entries_for_episode(
            "s", 7, intended_use="social", manifest_path=m)] == [
                "https://g/new0.jpg", "https://g/new1.jpg"]


class TestDubVisuals:
    def _ask(self, cfg, tmp_path, pics, entries, **kw):
        args = dict(short_idx=0, window_label="hook_open", lang="ru", words=_words(),
                    start_s=0.0, duration_s=32.0, scenes=pics, entries=entries,
                    work_dir=tmp_path, cover=tmp_path / "cover.jpg", headline="Заголовок")
        args.update(kw)
        return dub_shorts.short_visuals(cfg, 7, **args)

    @pytest.fixture()
    def pics(self, tmp_path):
        return [_picture(tmp_path / f"s{i}.jpg", 30 + i) for i in range(5)]

    @pytest.fixture()
    def story(self):
        return [_row(i, "2026-12-27T10:00:00Z", prompt=f"scene, {sb.COMPOSITION_HINT}, x")
                for i in range(5)]

    @pytest.fixture(autouse=True)
    def _no_clip(self, show, tmp_path, monkeypatch):
        # An empty show folder: the real one has a clip record of its own.
        show.episode.output_dir = str(tmp_path / "digests")
        monkeypatch.setattr(share, "dub_short_kwargs", lambda *a, **k: ({}, "hook_stills"))
        monkeypatch.setattr(share, "later_clips", lambda *a, **k: {})

    def test_the_hook_short_reuses_the_english_storyboard(self, show, tmp_path, pics, story):
        v = self._ask(show, tmp_path, pics, story)
        assert v.pictures == "story" and v.thumbnail == pics[0]
        assert list(dict.fromkeys(s.path for s in v.render["shots"])) == pics
        assert sum(s.seconds for s in v.render["shots"]) == pytest.approx(32.0, abs=0.01)

    def test_the_clips_come_with_their_pictures(self, show, tmp_path, pics, story, monkeypatch):
        clip, later = tmp_path / "c0.mp4", tmp_path / "c2.mp4"
        clip.write_bytes(b"x"), later.write_bytes(b"x")
        monkeypatch.setattr(share, "dub_short_kwargs", lambda *a, **k: (
            {"clip_paths": [clip], "clip_seconds": 4.0, "min_clips": 1}, "motion_open"))
        v = self._ask(show, tmp_path, pics, story)
        assert v.variant == "motion_open" and v.render["shots"][0].path == clip
        monkeypatch.setattr(share, "later_clips",
                            lambda *a, **k: {2: (later, 5.0)} if k.get("pictures") == 5 else {})
        v = self._ask(show, tmp_path, pics, story)
        assert v.variant == "full_motion"
        assert [s.path for s in v.render["shots"] if s.video] == [clip, later]
        # A picture that did not download: no clip is laid over another beat.
        v = self._ask(show, tmp_path, pics[:4], story)
        assert "shots" not in v.render and v.pictures == ""
        assert v.render["clip_paths"] == [clip]

    def test_an_older_episode_keeps_its_pictures(self, show, tmp_path, pics):
        old = [_row(i, "2026-12-20T10:00:00Z") for i in range(5)]
        assert not dub_shorts.is_story_set(old) and not dub_shorts.is_story_set([])
        v = self._ask(show, tmp_path, pics, old)
        assert v.render == {"scene_paths": pics} and v.pictures == ""

    def test_another_story_gets_its_own_pictures(self, show, tmp_path, pics, story, monkeypatch):
        own = [_picture(tmp_path / f"own{i}.jpg", 90 + i) for i in range(4)]
        asked = {}

        def _window(config, **kw):
            asked.update(kw)
            board = sb.Storyboard(beats=sb.plan_beats(_words(), 0.0, 32.0, 4, end_card_s=3.0),
                                  scenes=SCENES[:4])
            return sb.BoardPictures(board=board, pictures=own, cost_usd=0.08)
        monkeypatch.setattr(sb, "picture_window", _window)
        spend = dub_shorts.DubSpend.start(show, 7)
        v = self._ask(show, tmp_path, pics, story, short_idx=1, window_label="qualified",
                      spend=spend)
        assert v.pictures == "story" and v.thumbnail == own[0]
        assert not set(s.path for s in v.render["shots"]) & set(pics)
        assert asked["language"] == "Russian" and asked["hook"] == "Заголовок"
        assert (spend.images, spend.cost_usd) == (4, 0.08)

    def test_no_pictures_of_its_own_keeps_the_episodes(self, show, tmp_path, pics, story,
                                                       monkeypatch):
        monkeypatch.setattr(sb, "picture_window", lambda *a, **k: None)
        v = self._ask(show, tmp_path, pics, story, short_idx=1, window_label="qualified")
        assert v.render == {"scene_paths": pics} and v.pictures == ""

        def _boom(*_a, **_k):
            raise RuntimeError("image API down")
        monkeypatch.setattr(sb, "picture_window", _boom)
        v = self._ask(show, tmp_path, pics, story, short_idx=1, window_label="qualified")
        assert v.render == {"scene_paths": pics}

    @pytest.mark.parametrize("switch", ["shorts_storyboard", "shorts_storyboard_dubs"])
    def test_off_is_the_old_short(self, show, tmp_path, pics, story, switch):
        setattr(show.youtube, switch, False)
        for idx, label in ((0, "hook_open"), (1, "qualified")):
            v = self._ask(show, tmp_path, pics, story, short_idx=idx, window_label=label)
            assert v.render == {"scene_paths": pics} and v.pictures == ""
            assert v.thumbnail == pics[idx]

    def test_both_publishers_ask_the_same_module(self):
        for name in ("ru_dub", "lang_dub"):
            src = (ROOT / "engine" / f"{name}.py").read_text(encoding="utf-8")
            assert src.count("short_visuals(") == 1, name
            assert "**_visuals.render)" in src and "pictures=_visuals.pictures" in src
            assert "_spend.save(" in src


class TestDubSpend:
    def test_pictures_and_tracks_share_one_file(self, show, tmp_path):
        from engine.multilingual import _write_ml_usage
        spend = dub_shorts.DubSpend.start(show, 7)
        assert spend.save(tmp_path, "2026-12-29", 7) is None and not list(tmp_path.iterdir())
        spend.images, spend.cost_usd = 4, 0.08
        path = spend.save(tmp_path, "2026-12-29", 7)
        # A second channel adds to it; the audio tracks written after keep it.
        spend.save(tmp_path, "2026-12-29", 7)
        _write_ml_usage(tmp_path, show, 7, "2026-12-29", 0.2, 10, ["ru"])
        services = json.loads(path.read_text(encoding="utf-8"))["services"]
        assert services["image_api"]["images_generated"] == 8
        assert services["image_api"]["estimated_cost_usd"] == pytest.approx(0.16)
        assert "multilingual" in services


# --------------------------------------------------- clips after the first --
class TestFullMotion:
    def test_the_arm_is_a_hash_and_about_half(self, show):
        show.youtube.hook_short_full_motion = "ab"
        arms = [hm.full_motion(show, n) for n in range(1, 401)]
        assert arms == [hm.full_motion(show, n) for n in range(1, 401)]
        assert 160 <= sum(arms) <= 240
        show.youtube.hook_short_full_motion = "off"
        assert not any(hm.full_motion(show, n) for n in range(1, 50))
        show.youtube.hook_short_full_motion = "on"
        assert all(hm.full_motion(show, n) for n in range(1, 50))

    def _plan(self, cfg, tmp_path, monkeypatch, land=lambda beat: True, **kw):
        asked = []

        def _clips(**k):
            beat = int(re.search(r"_b(\d+)$", str(k["work_dir"]))[1])
            asked.append((beat, k))
            if not land(beat):
                return SimpleNamespace(paths=[], total_cost_usd=0.0)
            Path(k["work_dir"]).mkdir(parents=True, exist_ok=True)
            out = Path(k["work_dir"]) / "clip.mp4"
            out.write_bytes(b"x")
            return SimpleNamespace(paths=[out], total_cost_usd=0.16)
        monkeypatch.setattr("engine.grok_video_clips.generate_short_clips", _clips)
        pics = {i: _picture(tmp_path / f"grok_{i:02d}.jpeg") for i in range(5)}
        return asked, hm.plan_story_motion(
            cfg, work_dir=tmp_path, episode_num=7, pictures=pics,
            scenes=dict(enumerate(SCENES)), hook="h", **kw)

    def test_three_more_beats_move_each_its_own_way(self, show, tmp_path, monkeypatch):
        asked, got = self._plan(show, tmp_path, monkeypatch)
        assert sorted(b for b, _ in asked) == [1, 2, 3] == sorted(got.clips)
        assert got.cost_usd == pytest.approx(0.48)
        prompts = [k["prompt_override"] for _, k in asked]
        assert len({p.split(SCENES[b])[-1] for (b, _), p in zip(asked, prompts)}) == 3
        assert all(Path(k["image_path"]).name == f"grok_{b:02d}.jpeg" for b, k in asked)

    def test_one_clip_alone_is_not_a_story_in_clips(self, show, tmp_path, monkeypatch):
        _asked, got = self._plan(show, tmp_path, monkeypatch, land=lambda beat: beat == 1)
        # It is not shipped as the arm, and what it cost is still counted.
        assert got.clips == {} and "1 of 3 clips" in got.reason
        assert got.cost_usd == pytest.approx(0.16)

    def test_the_price_is_checked_before_any_request(self, show, tmp_path, monkeypatch):
        show.youtube.hook_short_full_motion_max_cost_usd = 0.30
        asked, got = self._plan(show, tmp_path, monkeypatch)
        assert asked == [] and got.clips == {} and "cost ceiling" in got.reason
        show.youtube.hook_short_full_motion_max_cost_usd = 0.60
        asked, got = self._plan(show, tmp_path, monkeypatch, pipeline_budget_left_s=10.0)
        assert asked == [] and "budget" in got.reason

    def test_a_dub_gets_all_of_them_or_none(self, show, tmp_path, monkeypatch):
        shelf = {}
        monkeypatch.setattr(share, "_upload", lambda clip, cfg, ep, beat=0: shelf.setdefault(
            f"https://a/{share.r2_key(cfg, ep, beat)}", Path(clip).read_bytes()) and
            f"https://a/{share.r2_key(cfg, ep, beat)}")

        def _fetch(url, dest, **_k):
            Path(dest).write_bytes(shelf[url])
        monkeypatch.setattr("engine.http_download.download_to", _fetch)
        clips = {b: tmp_path / f"b{b}.mp4" for b in (0, 1, 2)}
        for b, p in clips.items():
            p.write_bytes(f"clip {b}".encode())
        (tmp_path / show.episode.output_dir).mkdir(parents=True)
        row = share.publish(show, 7, variant="full_motion", clip=clips[0], seconds=4,
                            more_clips={1: (clips[1], 5.0), 2: (clips[2], 5.0)}, pictures=5,
                            project_root=tmp_path)
        assert [c["beat"] for c in row["clips"]] == [1, 2] and row["pictures"] == 5
        assert row["url"].endswith("ep007.mp4") and row["clips"][0]["url"].endswith("ep007_b1.mp4")
        work = tmp_path / "work"
        got = share.later_clips(show, 7, work, pictures=5, project_root=tmp_path)
        assert {b: p.read_bytes() for b, (p, _s) in got.items()} == {1: b"clip 1", 2: b"clip 2"}
        # Cut from another number of pictures: a clip would cover the wrong beat.
        assert share.later_clips(show, 7, work, pictures=4, project_root=tmp_path) == {}
        # One that will not download: the opening clip alone.
        shelf.pop(row["clips"][1]["url"])
        assert share.later_clips(show, 7, tmp_path / "w2", pictures=5,
                                 project_root=tmp_path) == {}

    def test_a_recorded_clip_is_never_pruned(self, tmp_path, monkeypatch):
        import prune_video_r2 as prune
        base = "https://audio.example/video/s/hook_motion/ep007"
        (tmp_path / "digests" / "s").mkdir(parents=True)
        (tmp_path / "digests" / "s" / "hook_motion.json").write_text(json.dumps({"episodes": [
            {"episode": 7, "url": f"{base}.mp4", "clips": [{"beat": 1, "url": f"{base}_b1.mp4"}]}]}))
        monkeypatch.setattr(prune, "ROOT", tmp_path)
        assert {k.rsplit("/", 1)[-1] for k in prune._referenced_keys()} == {
            "ep007.mp4", "ep007_b1.mp4"}


# ----------------------------------------------------------- caption names --
def _transcript(words):
    return {"segments": [{"start": words[0]["start"], "end": words[-1]["end"],
                          "text": " ".join(w["word"].strip() for w in words), "words": words}]}


class TestCaptionNames:
    SCRIPT = ("Joshua Kutryk leaves the airlock today for a repair. "
              "Kutryk has now logged three walks outside. "
              "The station needs the pump before spring.")

    def test_a_name_that_opens_a_sentence_is_a_name(self):
        from engine.caption_text import _initial_flags, _names_elsewhere, correct_words
        tokens = self.SCRIPT.split()
        assert "kutryk" in _names_elsewhere(tokens, _initial_flags(self.SCRIPT))
        heard = self.SCRIPT.replace("Kutryk", "Kutrick").split()
        fixed, _swaps = correct_words(heard, self.SCRIPT)
        assert " ".join(fixed) == self.SCRIPT

    def test_a_word_also_written_small_is_not_a_name(self):
        from engine.caption_text import _initial_flags, _names_elsewhere
        script = "A Pump failed. The crew has a spare pump. It works."
        assert "pump" not in _names_elsewhere(script.split(), _initial_flags(script))

    def test_a_ticker_spelled_for_the_voice_is_written_as_letters(self):
        """The script says "Ess Pee See Ex" for the voice. A name opening a
        sentence is respelled now, and that one would have gone on screen."""
        from engine.caption_text import correct_words, letters_written
        script = "That is the news for today. Ess Pee See Ex closed at one hundred fifty dollars."
        for heard in ("SPX", "SPCX"):
            words = f"That is the news for today. {heard} closed at $150.".split()
            fixed, _swaps = correct_words(words, script)
            assert " ".join(fixed) == "That is the news for today. SPCX closed at $150."
        plain = "See Ex Machina tonight. You See the Bee."
        assert letters_written(plain) == plain

    def test_a_card_is_spelled_as_its_caption_is(self, tmp_path):
        """"quarterly SNEC filings worth" stood on a Tesla card (Ep707) while
        the caption under it said SEC."""
        from engine.caption_text import captioned_transcript
        from engine.fact_cards import fact_cards_for_episode, fact_cards_for_window
        script = ("Here is the story of the day, told in full for you now. "
                  "The company sold 330,000 homes in Kyiv last year. " + NARRATION)
        heard = tmp_path / "ep.json"
        heard.write_text(json.dumps(_transcript(_words(script.replace("Kyiv", "Kiev")))))
        fixed, n = captioned_transcript(heard, script, tmp_path)
        assert n
        for path, there in ((heard, False), (fixed, True)):
            cards = fact_cards_for_episode(path) + fact_cards_for_window(path, 0.0, 35.0)
            assert cards and any("Kyiv" in label for _s, _f, label in cards) is there

    def test_both_card_builders_read_the_respelled_transcript(self):
        source = (ROOT / "run_show.py").read_text(encoding="utf-8")
        for call in ("fact_cards_for_episode(", "fact_cards_for_window("):
            first = [source[m.end():].split(",")[0].strip()
                     for m in re.finditer(re.escape(call), source)]
            assert first and all(arg in ("_cards_tx", "_caption_tx(_src_tx)") for arg in first)
        assert "_cards_tx = _caption_tx(transcript_path)" in source

    def test_the_whole_transcript_is_respelled_before_the_cut(self, tmp_path):
        """Against the script, a transcript with the map cut out lost step at
        the join, and the story's first names stayed as Whisper heard them."""
        from engine.caption_text import captioned_transcript
        from engine.short_furniture import splice_transcript
        lead = "Joshua Kutryk leaves the airlock today for a repair."
        ident = "This is the show, episode seven. After that, a comet, a moon and a launch."
        body = "Kutryk and Anil Menon will replace the cooling pump outside."
        script = f"{lead}\n\n{ident}\n\n{body}"
        heard = _words(f"{lead} {ident} {body}".replace("Kutryk", "Kutrick")
                       .replace("and Anil Menon", "and a Neil Menon"))
        whole = tmp_path / "ep.json"
        whole.write_text(json.dumps(_transcript(heard)))
        at = [w["word"].strip() for w in heard]
        a = heard[at.index("This")]["start"] - 0.1
        b = heard[at.index("launch.") + 1]["start"] - 0.1
        cut = splice_transcript(json.loads(whole.read_text()), a, b)
        cut["spliced"] = {"source": str(whole), "cut": [a, b]}
        short = tmp_path / "short.json"
        short.write_text(json.dumps(cut))
        out, n = captioned_transcript(short, script, tmp_path)
        said = " ".join(w["word"].strip() for s in json.loads(Path(out).read_text())["segments"]
                        for w in s["words"])
        assert n and "a Neil" not in said and "Kutrick" not in said
        assert said.startswith("Joshua Kutryk") and "Kutryk and Anil" in said
        assert "comet" not in said


class TestMapEdges:
    def test_an_edge_stays_beside_its_word_over_a_hole(self):
        from engine.short_furniture import _EDGE_MAX_S, _edges_in_the_pauses
        # A pause: the middle of it, as before.
        assert _edges_in_the_pauses((10.0, 10.6), (20.0, 20.4)) == (10.3, 20.2)
        # Seven seconds Whisper wrote no words over are speech, not a pause.
        a, b = _edges_in_the_pauses((10.0, 10.6), (20.0, 27.0))
        assert b == 20.0 + _EDGE_MAX_S

    def test_a_story_that_opens_on_a_number_keeps_the_maps_last_word_out(self):
        from engine.short_furniture import _at_a_sentence
        words = _words("and then a deep dive. The 17th story ship rolled out")
        dive = next(i for i, w in enumerate(words) if w["word"].strip() == "dive.")
        anchor = (words[dive - 1]["end"], words[dive]["start"])
        moved = _at_a_sentence(words, anchor, "The seventeen-story Ship rolled out")
        assert moved == (words[dive]["end"], words[dive + 1]["start"])

    def test_a_right_edge_is_left_alone(self):
        from engine.short_furniture import _at_a_sentence
        words = _words("then the week, Plus spotlight on a gene. Next a trial")
        plus = next(i for i, w in enumerate(words) if w["word"].strip() == "Plus")
        anchor = (words[plus - 1]["end"], words[plus]["start"])
        assert _at_a_sentence(words, anchor, "Plus: spotlight on a gene") == anchor


# ---------------------------------------------------------------- readouts --
def _short(day, show="s", views=100, avp=60.0, **kw):
    row = {"kind": "short", "show": show, "channel": "en", "window": "hook_open",
           "published": day, "views_by_age": {"3": views, "7": views},
           "avp_by_age": {"3": avp, "7": avp}, "avd_by_age": {"7": 20}}
    row.update(kw)
    return row


class TestReadouts:
    def _reach(self, rows):
        return {"videos": {str(i): r for i, r in enumerate(rows)}}

    def test_the_change_is_read_show_against_itself(self):
        from build_youtube_growth import STORYBOARD_START, storyboard_shift
        start = dt.date.fromisoformat(STORYBOARD_START)
        before = [_short(str(start - dt.timedelta(days=1 + i % 20)), avp=50) for i in range(22)]
        after = [_short(str(start + dt.timedelta(days=i % 20)), avp=57, pictures="story")
                 for i in range(22)]
        cell = storyboard_shift(self._reach(before + after))["cells"]["en_hook"]
        assert cell["held_points_by_show"] == 7.0 and cell["verdict"] == "holds_longer"
        # It went live in the middle of Dec 28's slate: that day's new Shorts
        # are on neither side.
        same_day = [_short(str(start - dt.timedelta(days=1)), avp=99, pictures="story")] * 5
        mixed = storyboard_shift(self._reach(before + after + same_day))["cells"]["en_hook"]
        assert mixed["shows"]["s"]["before"]["n"] == 22
        assert mixed["held_points_by_show"] == 7.0
        # Not called on a handful, and the clips arm is another question.
        few = storyboard_shift(self._reach(before + after[:12]))["cells"]["en_hook"]
        assert few["verdict"] is None
        full = [dict(r, variant="full_motion") for r in after]
        clips = storyboard_shift(self._reach(before + full))["cells"]["en_hook"]
        assert clips["shows"]["s"]["after"]["n"] == 0 and clips["verdict"] is None

    def test_views_weigh_the_share_held(self):
        from build_youtube_growth import MIN_N, _held_pct
        rows = ([_short("2026-12-30", views=1, avp=10) for _ in range(MIN_N)]
                + [_short("2026-12-30", views=1000 - MIN_N, avp=60)])
        assert _held_pct(rows, 3) > 59
        assert _held_pct(rows[-1:], 3) is None

    def test_the_clips_ab_reads_only_shows_with_both_arms(self):
        from build_youtube_growth import full_motion_ab
        rows = ([_short("2026-12-30", avp=70, variant="full_motion") for _ in range(21)]
                + [_short("2026-12-30", avp=60, variant="motion_open") for _ in range(21)]
                + [_short("2026-12-30", show="other", avp=5, variant="motion_open")
                   for _ in range(40)])
        got = full_motion_ab(self._reach(rows))["channels"]["en"]
        assert got["verdict"] == "full_ahead" and got["arms"]["motion_open"]["shorts"] == 21
        assert full_motion_ab(self._reach(rows[:30]))["channels"]["en"]["verdict"] is None

    def test_an_uncalled_readout_is_null_never_zero(self):
        from generate_dashboard import _called_points
        cells = {"a": {"verdict": None, "p": 9}, "b": {"verdict": "x", "p": 2},
                 "c": {"verdict": "x", "p": 6}}
        assert _called_points(cells, lambda c: c["p"]) == 4.0
        assert _called_points({"a": {"verdict": None, "p": 9}}, lambda c: c["p"]) is None
        assert _called_points(None, lambda c: c["p"]) is None

    def test_the_counts_reach_the_metrics_file(self, show):
        from engine.metrics import PipelineMetrics
        from engine.pipeline import record_youtube_outcomes
        m = PipelineMetrics(show_slug="s", episode_num=1)
        record_youtube_outcomes(m, {
            "shorts_storyboard_beats": 5, "shorts_storyboard_pictures": 5,
            "shorts_storyboard_shots": 9, "hook_short_motion": "full_motion",
            "hook_short_motion_clips": 4}, 1.0, config=show)
        assert m.counters["shorts_storyboard_shots"] == 9
        assert m.counters["shorts_storyboard_beats"] == 5
        assert m.counters["hook_short_motion_clips"] == 4

    def test_the_index_row_says_whose_story(self, tmp_path):
        from engine.youtube_index import record_video
        index = tmp_path / "youtube_videos.json"
        common = dict(show_slug="s", episode=7, kind="short", title="t", hook="h",
                      published="2026-12-29", watch_url="u", index_path=index)
        record_video(video_id="a", pictures="story", **common)
        record_video(video_id="b", **common)
        rows = {r["video_id"]: r for r in json.loads(index.read_text())["videos"]}
        assert rows["a"]["pictures"] == "story" and "pictures" not in rows["b"]


# ---------------------------------------------------------------- switches --
class TestSwitches:
    def test_off_in_code_and_on_in_the_defaults(self):
        from engine.config import YouTubeConfig
        assert YouTubeConfig().shorts_storyboard is False
        assert YouTubeConfig().hook_short_full_motion == hm.FULL_OFF
        defaults = yaml.safe_load((ROOT / "shows" / "_defaults.yaml").read_text(encoding="utf-8"))
        assert defaults["youtube"]["shorts_storyboard"] is True

    def test_clips_throughout_need_the_opening_clip(self):
        for path in sorted((ROOT / "shows").glob("*.yaml")):
            if path.name.startswith("_") or path.name == "network_meta.yaml":
                continue
            yt = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("youtube") or {}
            if str(yt.get("hook_short_full_motion", "off")) in ("ab", "on"):
                assert yt.get("hook_short_motion") is True, path.name
                assert "1.5" in str(yt.get("hook_short_motion_model")), path.name


# --------------------------------------------------------------- rehearsal --
class TestTheRehearsal:
    def test_a_contact_sheet_survives_the_log(self, tmp_path):
        import rehearse_video as rv
        pic = _picture(tmp_path / "01_short_sheet.jpg", size=(900, 700))
        buf = io.StringIO()
        rv.print_sheet(pic, buf)
        log = "\n".join(f"2026-12-28T06:40:01.1234567Z {line}"
                        for line in ["before", *buf.getvalue().splitlines(), "after"])
        assert rv.read_sheets(log) == {"01_short_sheet.jpg": pic.read_bytes()}
        # A log that masked or lost a line gives no picture, not a wrong one.
        lines = log.splitlines()
        assert rv.read_sheets("\n".join(lines[:3] + lines[4:])) == {}
        out = tmp_path / "out"
        saved = tmp_path / "job.log"
        saved.write_text(log, encoding="utf-8")
        assert rv.main(["--sheets-from", str(saved), "--out", str(out)]) == 0
        assert (out / "01_short_sheet.jpg").read_bytes() == pic.read_bytes()

    def test_a_dub_is_cut_from_what_the_rehearsal_made(self, tmp_path, monkeypatch, show):
        import rehearse_video as rv
        from engine import (gallery_library, gallery_uploader, hook_motion_share, http_download,
                            lang_dub, ru_dub)
        for mod, name in ((gallery_uploader, "upload_image"), (gallery_library, "_download_entry"),
                          (hook_motion_share, "_upload"), (http_download, "download_to"),
                          (ru_dub, "_fresh_manifest_path"), (lang_dub, "_fresh_manifest_path")):
            monkeypatch.setattr(mod, name, getattr(mod, name))
        monkeypatch.setattr(gallery_library, "DEFAULT_MANIFEST", tmp_path / "none.json")
        shelf = rv.LocalShelf(tmp_path / "shelf")
        shelf.install()
        for i in range(3):
            meta = gallery_uploader.ImageMetadata(
                image_id="", show_slug="s", show_name="S", episode_id="ep007",
                episode_title="t", episode_date="2026-12-27", prompt=f"p{i}",
                intended_use="social")
            assert gallery_uploader.upload_image(f"picture {i}".encode(), meta) is not None
        for mod in (ru_dub, lang_dub):
            rows = mod.gallery_entries_for_episode(
                "s", 7, intended_use="social", manifest_path=mod._fresh_manifest_path(tmp_path))
            assert [r["prompt"] for r in rows] == ["p0", "p1", "p2"]
            got = mod._download_images([r["original_url"] for r in rows], tmp_path)
            assert [p.read_bytes() for p in got] == [b"picture 0", b"picture 1", b"picture 2"]
        clip = tmp_path / "c.mp4"
        clip.write_bytes(b"clip")
        url = hook_motion_share._upload(clip, show, 7, 2)
        http_download.download_to(url, tmp_path / "back.mp4", label="x")
        assert (tmp_path / "back.mp4").read_bytes() == b"clip"

    def test_the_workflow_hands_the_channels_over_through_the_environment(self):
        text = (ROOT / ".github" / "workflows" / "render-video.yml").read_text(encoding="utf-8")
        assert "IN_DUBS: ${{ inputs.dubs }}" in text
        assert '--dubs "${IN_DUBS}"' in text
        assert text.count("inputs.dubs") == 1
