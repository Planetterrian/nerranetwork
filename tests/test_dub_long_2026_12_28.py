"""A dub's long video shows the English one's pictures at their moments
(Dec 28 2026, engine/dub_long.py).

Until then the Russian and French long videos ran the episode's pictures on a
timer, from the first again when they ran out: finding 3 of docs/reviews/
video_pipeline_review_2026_12_28.md, on the long videos. Every fixture is this
file's own and nothing here touches the network.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from engine import dub_long, gallery_library  # noqa: E402
from engine import real_photos as rp  # noqa: E402
from engine.config import YouTubeConfig  # noqa: E402
from engine.gallery_uploader import compute_image_id  # noqa: E402
from engine.story_body import close_up, whole_picture  # noqa: E402

EPISODE = 7


def _show(**youtube) -> SimpleNamespace:
    yt = YouTubeConfig()
    for key, value in {"ru_dub_enabled": True, "real_photos": True, **youtube}.items():
        setattr(yt, key, value)
    return SimpleNamespace(slug="show", name="Show", youtube=yt,
                           episode=SimpleNamespace(output_dir="digests/show"))


def _picture(folder: Path, n: int) -> Path:
    path = folder / f"grok_{n:02d}.png"
    im = Image.new("RGB", (320, 180), (20 * n, 40, 90))
    im.paste((250, 240, 20 * n), (40 + 10 * n, 60, 90 + 10 * n, 120))
    im.save(path)
    return path


@pytest.fixture()
def english(tmp_path) -> list:
    """Four pictures as the English job has them."""
    folder = tmp_path / "english"
    folder.mkdir()
    return [_picture(folder, n) for n in range(4)]


@pytest.fixture()
def gallery(monkeypatch, tmp_path, english):
    """The gallery those pictures went up to. ``.lose(n)`` loses one."""
    by_url = {f"https://pictures.example/{compute_image_id(p.read_bytes())}.png": p
              for p in english}
    rows = [{"image_id": Path(url).stem, "original_url": url, "show_slug": "show",
             "episode_id": "ep007" if n else "ep003"}
            for n, url in enumerate(by_url)]

    def download(entry, folder, failures=None):
        source = by_url.get(entry["original_url"])
        if source is None:
            return None
        return Path(shutil.copy(source, Path(folder) / Path(entry["original_url"]).name))

    def lose(n):
        by_url.pop(rows[n]["original_url"])

    monkeypatch.setattr(gallery_library, "_download_entry", download)
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"images": rows[::-1] + [
        {"image_id": "another", "original_url": "https://pictures.example/another.png"}]}))
    return SimpleNamespace(manifest=path, lose=lose)


@pytest.fixture()
def track(monkeypatch):
    """A dub's finished track of 120 s, against an English video of 100 s."""
    import engine.audio as audio

    monkeypatch.setattr(audio, "get_audio_duration", lambda path: 120.0)
    return Path("dub.mp3")


def _plan(show, gallery, track, tmp_path, **kw):
    folder = tmp_path / "dub"
    folder.mkdir(exist_ok=True)
    rows = dub_long.gallery_rows(show, EPISODE, gallery.manifest, project_root=tmp_path)
    return dub_long.plan(show, EPISODE, audio=track, rows=rows, folder=folder,
                         project_root=tmp_path, **kw)


def _seen(made) -> list:
    """``(picture's id, closer, start)`` of every cut, to a tenth of a second."""
    out, at = [], 0.0
    for view, seconds in made.schedule:
        whole = whole_picture(view)
        out.append((whole.stem, whole != view, round(at, 1)))
        at += seconds
    return out


class TestTheEnglishVideoWritesItDown:
    def test_every_cut_with_its_picture_and_its_share(self, tmp_path, english):
        a, b, *_ = english
        row = dub_long.record(_show(), EPISODE,
                              [(a, 10.0), (b, 15.0), (close_up(a), 15.0), (b, 60.0)],
                              date="2026-12-28", project_root=tmp_path)
        ids = [compute_image_id(p.read_bytes()) for p in (a, b)]
        assert row["cuts"] == [[0.0, ids[0]], [0.1, ids[1]], [0.25, ids[0], "closer"],
                               [0.4, ids[1]]]
        assert (row["episode"], row["date"], row["seconds"]) == (EPISODE, "2026-12-28", 100.0)

    def test_a_photograph_is_named_by_its_own_id(self, tmp_path, english):
        photo = rp.library().photos[0]
        shown = rp.Shown({english[1]: photo})
        row = dub_long.record(_show(), EPISODE, [(english[0], 5.0), (english[1], 5.0)],
                              photos=shown, project_root=tmp_path)
        assert row["cuts"][1][1] == f"photo:{photo.id}"

    def test_one_file_a_show_with_a_line_an_episode(self, tmp_path, english):
        show = _show()
        slots = [(p, 5.0) for p in english]
        for n in range(1, dub_long.MAX_ROWS + 4):
            dub_long.record(show, n, slots, project_root=tmp_path)
        dub_long.record(show, 9, slots[:2], project_root=tmp_path)
        path = dub_long.record_path(show, tmp_path)
        rows = json.loads(path.read_text())["episodes"]
        assert [r["episode"] for r in rows] == list(range(17, 3, -1))
        assert len(next(r for r in rows if r["episode"] == 9)["cuts"]) == 2
        assert len(path.read_text().splitlines()) == len(rows) + 2

    def test_nothing_for_a_show_without_dubs_or_with_the_switch_off(self, tmp_path, english):
        slots = [(p, 5.0) for p in english]
        for show in (_show(ru_dub_enabled=False), _show(long_form_pictures_dubs=False)):
            assert dub_long.record(show, EPISODE, slots, project_root=tmp_path) is None
        assert not dub_long.record_path(_show(), tmp_path).exists()
        assert dub_long.wanted(_show(ru_dub_enabled=False, dub_languages=["fr"]))

    def test_it_never_stops_a_publish(self, tmp_path, english):
        show = _show()
        for schedule in (None, [], [(english[0], 5.0)],
                         [(tmp_path / "gone.png", 5.0), (english[0], 5.0)]):
            assert dub_long.record(show, EPISODE, schedule, project_root=tmp_path) is None

    def test_a_closer_framing_leads_back_to_its_picture(self, english):
        assert whole_picture(close_up(english[2])) == english[2]
        assert whole_picture(english[2]) == english[2]
        orphan = english[0].with_name("lost_close.jpg")
        assert whole_picture(orphan) == orphan


class TestTheDubShowsTheSame:
    @pytest.fixture()
    def written(self, tmp_path, english):
        a, b, c, d = english
        dub_long.record(_show(), EPISODE,
                        [(a, 10.0), (b, 15.0), (close_up(a), 15.0), (c, 15.0),
                         (close_up(b), 15.0), (d, 15.0), (close_up(c), 15.0)],
                        project_root=tmp_path)
        return [compute_image_id(p.read_bytes()) for p in english]

    def test_each_picture_at_the_same_share_of_a_longer_track(
            self, tmp_path, gallery, track, written):
        a, b, c, d = written
        made = _plan(_show(), gallery, track, tmp_path)
        assert _seen(made) == [(a, False, 0.0), (b, False, 12.0), (a, True, 30.0),
                               (c, False, 48.0), (b, True, 66.0), (d, False, 84.0),
                               (c, True, 102.0)]
        assert sum(s for _p, s in made.schedule) == pytest.approx(120.0)
        assert made and made.render("ru") == {"scene_schedule": made.schedule}
        assert made.photo_credits("ru") == ""

    def test_a_picture_from_an_earlier_episode_is_fetched_too(
            self, tmp_path, gallery, track, written):
        rows = dub_long.gallery_rows(_show(), EPISODE, gallery.manifest, project_root=tmp_path)
        assert {r["image_id"] for r in rows} == set(written)
        assert {r["episode_id"] for r in rows} == {"ep003", "ep007"}

    def test_a_lost_picture_leaves_the_one_before_it_up(
            self, tmp_path, gallery, track, written):
        a, b, _c, d = written
        gallery.lose(2)
        made = _plan(_show(), gallery, track, tmp_path)
        # Its 18 s go to the picture before it, whose other framing takes half.
        assert _seen(made) == [(a, False, 0.0), (b, False, 12.0), (a, True, 30.0),
                               (a, False, 48.0), (b, True, 66.0), (d, False, 84.0),
                               (d, True, 102.0)]
        assert sum(s for _p, s in made.schedule) == pytest.approx(120.0)

    def test_the_first_picture_that_arrived_opens_the_video(
            self, tmp_path, gallery, track, written):
        gallery.lose(0)
        made = _plan(_show(), gallery, track, tmp_path)
        assert _seen(made)[0][0] == written[1] and _seen(made)[0][2] == 0.0
        assert sum(s for _p, s in made.schedule) == pytest.approx(120.0)

    @pytest.mark.parametrize("why", ["no row", "switch off", "pictures lost", "no length"])
    def test_otherwise_it_renders_as_before(self, why, tmp_path, gallery, track, written,
                                            monkeypatch):
        import engine.audio as audio

        show = _show(long_form_pictures_dubs=why != "switch off")
        if why == "no row":
            dub_long.record_path(show, tmp_path).unlink()
        if why == "pictures lost":
            for n in range(3):
                gallery.lose(n)
        if why == "no length":
            monkeypatch.setattr(audio, "get_audio_duration", lambda path: None)
        made = _plan(show, gallery, track, tmp_path)
        assert not made and made.render("ru") == {} and made.photo_credits("ru") == ""

    def test_a_broken_record_is_not_a_failure(self, tmp_path, gallery, track, written):
        path = dub_long.record_path(_show(), tmp_path)
        path.write_text('{"episodes": [{"episode": 7, "cuts": [["x"]]}]}')
        assert not _plan(_show(), gallery, track, tmp_path)
        path.write_text("not json")
        assert not _plan(_show(), gallery, track, tmp_path)


class TestThePhotographs:
    @pytest.fixture()
    def written(self, tmp_path, english, monkeypatch):
        photo = next(p for p in rp.library().photos if p.attribution)

        def prepare(which, aspect, folder, **_kw):
            return Path(shutil.copy(english[3], Path(folder) / "photograph.jpg"))

        monkeypatch.setattr(rp, "prepare", prepare)
        a, b, _c, shot = english
        dub_long.record(_show(), EPISODE, [(a, 25.0), (shot, 25.0), (b, 25.0), (a, 25.0)],
                        photos=rp.Shown({shot: photo}), project_root=tmp_path)
        return photo

    def test_they_come_too_credited_in_the_dubs_language(
            self, tmp_path, gallery, track, written):
        made = _plan(_show(), gallery, track, tmp_path)
        (path, lines), = made.render("ru")["picture_labels"].items()
        assert path.name == "photograph.jpg" and lines == rp.label(written, "ru")
        assert lines[0].startswith("Фото:") and len(lines) == 1
        assert written.page in made.photo_credits("fr")
        assert made.photo_credits("fr").startswith("Photographies")

    def test_a_photograph_is_never_shown_without_its_credit(
            self, tmp_path, gallery, track, written):
        """At 30 s it is up longer than any drawn picture, and it is not seen
        closer: the credit goes with the file on screen."""
        made = _plan(_show(), gallery, track, tmp_path)
        at = [p.name for p, _s in made.schedule].index("photograph.jpg")
        assert made.schedule[at][1] == pytest.approx(30.0)
        assert not any(p.name.startswith("photograph_close") for p, _s in made.schedule)

    def test_with_photographs_off_the_drawn_pictures_carry_on(
            self, tmp_path, gallery, track, written):
        made = _plan(_show(real_photos=False), gallery, track, tmp_path)
        assert made and "picture_labels" not in made.render("ru")
        assert sum(s for _p, s in made.schedule) == pytest.approx(120.0)


class TestWiring:
    def test_the_video_job_writes_what_the_video_is_cut_from(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        at = src.index("dub_long.record(")
        assert src.index('_visual_plan["scene_schedule"] = weave(') < at
        assert at < src.index("build_long_form_video(", at)

    @pytest.mark.parametrize("module, lang", [("ru_dub", '"ru"'), ("lang_dub", "lang.code")])
    def test_both_dub_publishers_follow_it(self, module, lang):
        src = (ROOT / "engine" / f"{module}.py").read_text(encoding="utf-8")
        assert src.count("dub_long.gallery_rows(config, episode_num, manifest_path)") == 1
        call = src[src.index("_long = dub_long.plan("):]
        assert f"**_long.render({lang})" in call[:call.index("show_name=config.name")]
        assert f"real_photos=_long.photo_credits({lang})" in call
        assert 'pictures="story" if _long else ""' in call

    def test_a_rehearsal_finds_its_own_pictures_and_the_borrowed_ones(
            self, tmp_path, monkeypatch, english, gallery, track):
        """The stand-in gallery names a picture as the real one does. Dec 28
        2026: it knew only the pictures of its own run, and a French video held
        one frame for the last fifth, where the English one had borrowed three."""
        import rehearse_video as rv
        from engine import gallery_uploader, hook_motion_share, http_download, lang_dub, ru_dub

        for mod, name in ((gallery_uploader, "upload_image"),
                          (gallery_library, "_download_entry"),
                          (hook_motion_share, "_upload"), (http_download, "download_to"),
                          (ru_dub, "_fresh_manifest_path"), (lang_dub, "_fresh_manifest_path")):
            monkeypatch.setattr(mod, name, getattr(mod, name))
        monkeypatch.setattr(gallery_library, "DEFAULT_MANIFEST", gallery.manifest)
        shelf = rv.LocalShelf(tmp_path / "shelf")
        shelf.install()
        for picture in english[1:]:   # the first belongs to episode 3
            gallery_uploader.upload_image(
                picture.read_bytes(), gallery_uploader.ImageMetadata(
                    image_id="", show_slug="show", show_name="Show", episode_id="ep007",
                    episode_title="t", episode_date="2026-12-28"))
        dub_long.record(_show(), EPISODE, [(p, 25.0) for p in english], project_root=tmp_path)
        folder = tmp_path / "dub"
        folder.mkdir()
        rows = dub_long.gallery_rows(_show(), EPISODE, shelf.manifest(), project_root=tmp_path)
        made = dub_long.plan(_show(), EPISODE, audio=track, rows=rows, folder=folder,
                             project_root=tmp_path)
        shown = list(dict.fromkeys(whole_picture(p).read_bytes() for p, _s in made.schedule))
        assert shown == [p.read_bytes() for p in english]
        # The pictures the episode was published with are not this run's.
        listed = json.loads(shelf.manifest().read_text())["images"]
        own = [r["original_url"] for r in listed if r.get("episode_id") == "ep007"]
        assert len(own) == 3 and all(url.startswith(rv.LOCAL_URL) for url in own)
