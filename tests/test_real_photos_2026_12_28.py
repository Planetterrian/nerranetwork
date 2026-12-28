"""Photographs of the real thing, for the stories about it (Dec 28 2026).

docs/reviews/video_pipeline_review_2026_12_28.md, finding 2: an image model
draws a named spacecraft, rocket or world wrongly, and most of them have been
photographed by an agency that gives its photographs away. The library is
``data/real_photos.json`` (made by hand), the rules are the module docstring of
``engine/real_photos.py``, and the register is ``real-photos-2026-12-28``.

The library is read as it stands: a change to it must keep these rules. Every
other fixture is this file's own, and nothing here touches the network.
"""
from __future__ import annotations

import re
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

from engine import dub_shorts, video  # noqa: E402
from engine import hook_motion_share as share  # noqa: E402
from engine import real_photos as rp  # noqa: E402
from engine import short_storyboard as sb  # noqa: E402
from engine.config import YouTubeConfig, load_config  # noqa: E402
from engine.story_body import StoryWindow  # noqa: E402
from engine.titles import PHOTO_LABEL_MAX  # noqa: E402

SHOWS = ("fascinating_frontiers", "planetterrian", "spacex")


def _photo(key: str, *subjects: str, **kw) -> rp.Photo:
    row = dict(id=key, subjects=subjects or ("probe",), shows=f"The {key}",
               credit="NASA", licence="public domain", page=f"https://example.org/{key}",
               url=f"https://example.org/{key}.jpg")
    return rp.Photo(**{**row, **kw})


def _library(*photos: rp.Photo) -> rp.Library:
    subjects = {
        "probe": rp.Subject("probe", "craft", ("Far Probe",)),
        "rocket": rp.Subject("rocket", "craft", ("Tall Rocket", "Flight #"),
                             beside=("Tall Rocket", "launch pad"), unless=("Toy Rocket",)),
        "mars": rp.Subject("mars", "world", ("Mars",)),
        "io": rp.Subject("io", "world", ("Io",)),
        "landing": rp.Subject("landing", "event", ("touches down",)),
        "north": rp.Subject("north", "place", ("North Pad",)),
        "south": rp.Subject("south", "place", ("South Pad",)),
    }
    return rp.Library(subjects, tuple(photos))


@pytest.fixture()
def lib(monkeypatch):
    made = _library(*[_photo(f"probe-{i}") for i in range(4)],
                    *[_photo(f"mars-{i}", "mars") for i in range(3)],
                    _photo("wide-only", "rocket", upright=False),
                    _photo("pad", "rocket", fit=True))
    monkeypatch.setattr(rp, "library", lambda path=None: made)
    return made


@pytest.fixture()
def prepared(monkeypatch, tmp_path):
    """Every photograph is there, as a small picture of its own."""
    def prepare(photo, aspect, folder, **_kw):
        path = Path(folder) / f"real_{photo.id}_{aspect.replace(':', 'x')}.jpg"
        Image.new("RGB", (64, 36) if aspect == "16:9" else (36, 64), (9, 90, 160)).save(path)
        return path

    monkeypatch.setattr(rp, "prepare", prepare)
    return tmp_path


def _config(slug: str = "s", on: bool = True):
    return SimpleNamespace(slug=slug, name="Show", youtube=SimpleNamespace(real_photos=on))


# --------------------------------------------------------------- the library --
class TestTheLibrary:
    def test_it_is_read(self):
        lib = rp.library()
        assert len(lib.photos) > 300 and len(lib.subjects) > 50
        assert len({p.id for p in lib.photos}) == len(lib.photos)
        for subject in lib.subjects.values():
            assert subject.kind in rp.KINDS and subject.names
            assert (lib.of(subject.key) or subject.kind == "place"
                    and any(subject.key in p.subjects for p in lib.photos)), subject.key

    def test_every_photograph_may_be_shown_beside_a_sponsor(self):
        for p in rp.library().photos:
            assert p.licence in rp.LICENCES, p.id
            assert not re.search(r"SA|NC|ND", p.licence), p.id
            assert p.credit.strip() and p.page.startswith("https://"), p.id
            assert p.url.startswith("https://"), p.id
            assert set(p.subjects) <= set(rp.library().subjects), p.id

    def test_a_label_is_one_short_line_each_and_safe_to_draw(self):
        for p in rp.library().photos:
            for lang in ("en", "ru", "fr"):
                for line in rp.label(p, lang):
                    assert 0 < len(line) <= PHOTO_LABEL_MAX, (p.id, line)
                    assert not re.search(r"[%\\\n{}]", line), (p.id, line)

    def test_a_caption_says_what_is_there_and_never_sells_it(self):
        for p in rp.library().photos:
            assert not re.search(r"\bartist|\brender|\bconcept|\billustrat", p.shows, re.I), p.id
            assert not p.shows.endswith((".", "…", "...")), p.id
            assert p.wide or p.upright, p.id
            for x, y in (p.focus, p.focus_upright or p.focus):
                assert 0 <= x <= 1 and 0 <= y <= 1, p.id
            assert max(p.trim) < 0.5, p.id

    def test_every_crop_has_its_own_file(self):
        names = [rp.crop_name(p, a) for p in rp.library().photos
                 for a, on in (("16:9", p.wide), ("9:16", p.upright)) if on]
        assert len(set(names)) == len(names)

    def test_a_commons_file_is_asked_for_in_a_size_commons_keeps(self):
        """Commons turns away a tool that fetches originals: 113 photographs of
        the first library could not be read at all (429, Dec 28 2026)."""
        import find_real_photos as finder

        for photo in rp.library().photos:
            if "wikimedia" in photo.url:
                size = re.search(r"/thumb/.+/(\d+)px-[^/]+$", photo.url)
                assert size and int(size.group(1)) in finder.COMMONS_WIDTHS, photo.id
        small = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/It.jpg/500px-It.jpg"
        assert finder.commons_copy(small, 6000) == small.replace("/500px-", "/3840px-")
        assert finder.commons_copy(small + "?utm_source=x", 3840).endswith("/1920px-It.jpg")
        assert finder.commons_copy(small, 700) == ""  # no copy is big enough
        page = {"title": "File:It.jpg", "imageinfo": [{
            "mime": "image/jpeg", "width": 5000, "height": 3000, "thumburl": small,
            "url": small.replace("/thumb", "").replace("/500px-It.jpg", "")}]}
        assert finder.commons_rows({"1": page})[0]["url"].endswith("/3840px-It.jpg")

    def test_the_way_in_is_a_person_looking(self):
        """No code searches for a photograph while an episode is made."""
        source = (ROOT / "engine" / "real_photos.py").read_text(encoding="utf-8")
        assert "images-api" not in source and "w/api.php" not in source

    def test_unreadable_means_no_photographs(self, tmp_path):
        bad = tmp_path / "photos.json"
        bad.write_text("{", encoding="utf-8")
        assert rp.library(bad).photos == ()


# ---------------------------------------------------------------- the choice --
class TestTheNames:
    def test_a_name_is_a_whole_word_as_a_story_writes_it(self, lib):
        assert rp.subjects_in("Io glows", lib) == ["io"]
        assert rp.subjects_in("A radio on the patio, with Iodine", lib) == []
        assert rp.subjects_in("nothing on far probe", lib) == []

    def test_a_number_stands_for_any_number(self, lib):
        assert rp.subjects_in("Flight 16 clears the launch pad", lib) == ["rocket"]
        assert rp.subjects_in("Flight attendants reach the launch pad", lib) == []

    def test_an_everyday_word_needs_its_story(self, lib):
        assert rp.subjects_in("Flight 16 is ready", lib) == []
        assert rp.subjects_in("Flight 16 is ready", lib,
                              around="Tall Rocket stands on its pad") == ["rocket"]
        assert rp.subjects_in("The Toy Rocket beside a Tall Rocket", lib) == []

    def test_the_craft_comes_before_its_planet(self, lib):
        assert rp.subjects_in("Mars, seen from Far Probe", lib) == ["probe", "mars"]


class TestTheChoice:
    def test_an_episode_always_shows_the_same_ones(self, lib):
        def ids(episode):
            return [p.id for p in rp.Chooser("s", episode, lib).take("Far Probe calls home")]
        assert ids(7) == ids(7) and len(ids(7)) == rp.PER_STORY
        assert len({tuple(ids(n)) for n in range(1, 9)}) > 1

    def test_none_is_shown_twice_and_no_subject_fills_a_video(self, lib):
        """A daily show tells several stories about one rocket."""
        chooser = rp.Chooser("s", 3, lib)
        seen = [p.id for _ in range(4) for p in chooser.take("Far Probe again")]
        assert len(seen) == len(set(seen)) == rp.PER_SUBJECT

    def test_the_next_episode_shows_others(self):
        lib = _library(*[_photo(f"probe-{i}") for i in range(10)])
        shown = [{p.id for p in rp.Chooser("s", n, lib).take("Far Probe", limit=rp.PER_SUBJECT)}
                 for n in range(20)]
        assert all(not a & b for a, b in zip(shown, shown[1:]))
        assert set.union(*shown) == {f"probe-{i}" for i in range(10)}

    def test_two_of_one_story_do_not_look_alike(self):
        lib = _library(*[_photo(f"same-{i}", "rocket", shows="On its pad") for i in range(3)],
                       _photo("other", "rocket", shows="In the air"))
        for n in range(8):
            took = rp.Chooser("s", n, lib).take("Tall Rocket")
            assert {p.shows for p in took} == {"On its pad", "In the air"}

    def test_a_photograph_belongs_to_what_it_is_mainly_of(self):
        """A picture of a galaxy taken by a probe is no picture of the probe."""
        lib = _library(_photo("mars-by-probe", "mars", "probe"),
                       _photo("rocket-lands", "landing", "rocket"),
                       _photo("probe-on-rocket", "probe", "rocket"))
        assert rp.Chooser("s", 1, lib).take("Far Probe phones home")[0].id == "probe-on-rocket"
        assert {p.id for p in lib.of("probe")} == {"probe-on-rocket"}
        assert {p.id for p in lib.of("rocket")} == {"rocket-lands", "probe-on-rocket"}
        assert {p.id for p in lib.of("mars")} == {"mars-by-probe"}

    def test_what_else_it_shows_must_belong_to_the_story(self):
        """Dec 28 2026, a month of episodes replayed: a launch from California
        got the pad in Florida, and a spy satellite got a crewed capsule."""
        lib = _library(_photo("north", "rocket", "north"), _photo("south", "rocket", "south"),
                       _photo("carries-probe", "rocket", "probe"),
                       _photo("mars-from-probe", "mars", "probe"))
        for n in range(6):
            def ids(headline, limit=9, turn=n):
                return {p.id for p in rp.Chooser("s", turn, lib).take(headline, limit=limit)}
            assert ids("Tall Rocket leaves North Pad") == {"north"}
            assert ids("Tall Rocket is ready") == {"north", "south"}
            # The spacecraft beside a world is only where it was taken from.
            assert ids("Rain on Mars") == {"mars-from-probe"}
            # With nothing better there is one, and only one.
            assert ids("Tall Rocket leaves South Pad for North Pad") == {"north", "south"}
        only = _library(_photo("carries-probe", "rocket", "probe"),
                        _photo("carries-probe-too", "rocket", "probe"))
        assert len(rp.Chooser("s", 1, only).take("Tall Rocket is ready", limit=9)) == 1

    def test_a_storys_first_is_from_where_it_happens(self):
        lib = _library(*[_photo(f"rocket-{i}", "rocket") for i in range(8)],
                       _photo("there", "rocket", "north"))
        for n in range(9):
            took = rp.Chooser("s", n, lib).take("Tall Rocket leaves North Pad")
            assert took[0].id == "there" and took[1].id != "there"

    def test_each_thing_named_has_its_turn(self, lib):
        took = rp.Chooser("s", 1, lib).take("Far Probe reaches Mars", limit=4)
        assert [p.subjects[0] for p in took] == ["probe", "mars", "probe", "mars"]

    def test_the_headline_says_whose_story_it_is(self, lib):
        """A second craft further on in the text is somebody else's story; the
        world a named craft stands on is the same one."""
        took = rp.Chooser("s", 1, lib).take(
            "Far Probe wakes up", "It passed Tall Rocket on the launch pad. It orbits Mars.",
            limit=9)
        assert {s for p in took for s in p.subjects} == {"probe", "mars"}

    def test_a_headline_that_names_nothing_leaves_it_to_the_story(self, lib):
        """...to its first sentence, or to what is named twice: a rocket a
        story only compares its own with is not what it is about."""
        def ids(story):
            return {s for p in rp.Chooser("s", 1, lib).take("New rules", story) for s in p.subjects}
        assert ids("They cover Far Probe. More soon.") == {"probe"}
        assert ids("They are strict. Far Probe is exempt.") == set()
        assert ids("They are strict. Far Probe is not like the first Far Probe.") == {"probe"}

    def test_a_story_that_names_nothing_shows_nothing(self, lib):
        assert rp.Chooser("s", 1, lib).take("A new battery", "It charges fast.") == []

    def test_an_upright_video_never_gets_a_wide_only_one(self, lib):
        took = rp.Chooser("s", 1, lib).take("Tall Rocket flies", limit=9, upright=True)
        assert [p.id for p in took] == ["pad"]


# --------------------------------------------------------------- the picture --
class TestTheCrop:
    @pytest.mark.parametrize("aspect", sorted(rp.SIZES))
    @pytest.mark.parametrize("size", [(4000, 3000), (3000, 4000), (9000, 2000)])
    def test_it_stays_inside_the_photograph_and_near_its_subject(self, aspect, size):
        for focus in ((0.0, 0.0), (0.5, 0.5), (1.0, 0.9)):
            photo = _photo("a", focus=focus, trim=(0.02, 0.0, 0.0, 0.1))
            left, top, right, bottom = rp.crop_box(size, aspect, photo)
            assert 0.02 * size[0] - 1 <= left < right <= size[0] + 1
            assert 0 <= top < bottom <= 0.9 * size[1] + 1
            want = rp.SIZES[aspect][0] / rp.SIZES[aspect][1]
            assert (right - left) / (bottom - top) == pytest.approx(want, rel=0.01)

    def test_the_upright_crop_may_have_its_own_middle(self):
        photo = _photo("a", focus=(0.1, 0.5), focus_upright=(0.9, 0.5))
        assert rp.crop_box((4000, 2000), "9:16", photo)[2] == 4000

    def test_it_is_never_enlarged(self, tmp_path):
        source = tmp_path / "a.jpg"
        Image.new("RGB", (2000, 1500), (70, 80, 90)).save(source)
        assert rp._cut(source, _photo("a"), "16:9").size == (2000, pytest.approx(1125, abs=1))
        Image.new("RGB", (6000, 4000), (70, 80, 90)).save(source)
        assert rp._cut(source, _photo("a"), "16:9").size == rp.SIZES["16:9"]

    def test_too_little_of_it_is_no_picture(self, tmp_path):
        source = tmp_path / "a.jpg"
        Image.new("RGB", (1000, 700), (70, 80, 90)).save(source)
        with pytest.raises(ValueError, match="across the crop"):
            rp._cut(source, _photo("a"), "16:9")

    def test_an_upright_rocket_is_shown_whole_in_a_wide_frame(self, tmp_path):
        source = tmp_path / "a.jpg"
        im = Image.new("RGB", (1200, 2400), (20, 60, 200))
        im.paste((250, 250, 250), (0, 0, 1200, 60))       # its tip
        im.paste((250, 20, 20), (0, 2340, 1200, 2400))    # and its foot
        im.save(source, quality=95)
        frame = rp._cut(source, _photo("a", fit=True), "16:9")
        assert frame.width / frame.height == pytest.approx(16 / 9, rel=0.01)
        middle = frame.width // 2
        assert min(frame.getpixel((middle, 8))) > 200
        assert frame.getpixel((middle, frame.height - 8))[0] > 200
        assert max(frame.getpixel((20, frame.height // 2))) < 130  # the dark copy

    def test_a_moved_middle_is_another_file(self):
        a, b = _photo("a"), _photo("a", focus=(0.2, 0.5))
        assert rp.crop_name(a, "16:9") != rp.crop_name(b, "16:9")
        assert rp.crop_name(a, "16:9") != rp.crop_name(a, "9:16")
        assert re.fullmatch(r"[A-Za-z0-9.-]+", rp.crop_name(_photo("File:A b (c).jpg"), "9:16"))


class TestTheFile:
    @pytest.fixture()
    def server(self, monkeypatch, tmp_path):
        """What each host answers; the network is never asked."""
        asked, there = [], {}

        def fetch(url, path, _max_bytes):
            asked.append(url)
            if url not in there:
                raise OSError("404")
            there[url].save(path, "JPEG")
            return path

        monkeypatch.setattr(rp, "_fetch", fetch)
        return SimpleNamespace(asked=asked, there=there)

    def test_the_networks_own_crop_is_asked_first(self, server, tmp_path):
        photo = _photo("a")
        ours = f"{rp.STORE}/{rp.crop_name(photo, '16:9')}"
        server.there[ours] = Image.new("RGB", (2816, 1584))
        path = rp.prepare(photo, "16:9", tmp_path)
        assert path is not None and server.asked == [ours]
        assert rp.prepare(photo, "16:9", tmp_path) == path and len(server.asked) == 1

    def test_the_original_is_the_fallback(self, server, tmp_path):
        photo = _photo("a")
        server.there[photo.url] = Image.new("RGB", (4000, 3000))
        path = rp.prepare(photo, "9:16", tmp_path)
        with Image.open(path) as im:
            assert im.width / im.height == pytest.approx(9 / 16, rel=0.01)

    def test_no_photograph_is_not_an_error(self, server, tmp_path):
        assert rp.prepare(_photo("a"), "16:9", tmp_path) is None


# ------------------------------------------------------------ the long video --
def _windows(*spec) -> list:
    out, at = [], 0.0
    for seconds, title, shots in spec:
        out.append(StoryWindow(at, at + seconds, title, shots=shots))
        at += seconds
    return out


def _slots(*spec) -> list:
    return [(Path(name), float(seconds)) for name, seconds in spec]


class TestTheLongVideo:
    WINDOWS = _windows((10, "Introduction", 0), (40, "Far Probe calls home", 2),
                       (10, "A battery", 1), (20, "Mars has weather", 1), (10, "Closing", 0))
    SLOTS = _slots(("open.jpg", 6), ("a.jpg", 4), ("a.jpg", 10), ("b.jpg", 10), ("a.jpg", 10),
                   ("b.jpg", 10), ("c.jpg", 10), ("d.jpg", 20), ("e.jpg", 10))

    def test_a_storys_photographs_take_turns_with_its_pictures(self):
        own = {1: [Path("p1"), Path("p2"), Path("p3")], 3: [Path("m1")]}
        woven = rp.weave(self.SLOTS, self.WINDOWS, own)
        assert [s for _p, s in woven] == [s for _p, s in self.SLOTS]
        names = [p.name for p, _s in woven]
        # The opening speaks the lead's headline and shows its first one.
        assert names[:2] == ["open.jpg", "p1"]
        assert names[2:6] == ["a.jpg", "p2", "b.jpg", "p3"]
        # A story with none keeps its picture; a one-shot story shows the photograph.
        assert names[6:] == ["c.jpg", "m1", "e.jpg"]

    def test_the_first_picture_is_never_a_photograph(self):
        for own in ({0: [Path("p")]}, {1: [Path("p")]}):
            assert rp.weave(self.SLOTS, self.WINDOWS, own)[0][0] == Path("open.jpg")
        alone = rp.weave(_slots(("a.jpg", 30)), _windows((30, "Far Probe", 1)), {0: [Path("p")]})
        assert alone == _slots(("a.jpg", 30))

    def test_one_photograph_stays_in_its_story_and_nothing_follows_itself(self):
        names = [p.name for p, _s in rp.weave(self.SLOTS, self.WINDOWS, {1: [Path("p1")]})]
        assert names[:2] == ["open.jpg", "a.jpg"] and "p1" in names[2:6]
        assert all(a != b for a, b in zip(names, names[1:]))

    def test_nothing_to_show_changes_nothing(self):
        assert rp.weave(self.SLOTS, self.WINDOWS, {}) == self.SLOTS
        assert rp.weave([], self.WINDOWS, {1: [Path("p")]}) == []

    def _video(self, config, folder):
        """As run_show makes it: chosen, drawn around, then put on the cuts."""
        own, shown = rp.for_windows(config, self.WINDOWS, episode_num=5, folder=folder)
        woven = rp.weave(self.SLOTS, self.WINDOWS, own)
        return woven, shown.only(p for p, _s in woven)

    def test_only_what_is_on_screen_is_credited(self, lib, prepared):
        woven, shown = self._video(_config(), prepared)
        on = [p for p, _s in woven if p.name.startswith("real_")]
        assert on and set(shown.by_path) == set(on)
        assert set(shown.labels()) == set(on)
        assert all(shown.description().count(photo.shows) == 1
                   for photo in shown.by_path.values())

    def test_a_failure_is_the_drawn_video(self, lib, prepared, monkeypatch):
        monkeypatch.setattr(rp, "prepare", lambda *a, **k: None)
        woven, shown = self._video(_config(), prepared)
        assert woven == self.SLOTS and not shown and shown.description() == ""

    def test_switched_off_is_the_drawn_video(self, lib, prepared):
        woven, shown = self._video(_config(on=False), prepared)
        assert woven == self.SLOTS and not shown


# ---------------------------------------------------------------- the Short --
def _beats(*texts, cut: bool = True) -> list:
    return [sb.Beat(i * 6.0, i * 6.0 + 6.0, i * 6.0 + 6.0, text, i * 6.0 + 3.0 if cut else None)
            for i, text in enumerate(texts)]


class TestTheShort:
    TEXTS = ("The team waited all night", "then Far Probe called home",
             "and the room cheered", "It flies on to Mars next year")

    def _on(self, prepared, **kw):
        kw.setdefault("headline", "Far Probe calls home")
        kw.setdefault("story", " ".join(self.TEXTS))
        return rp.for_short(_config(), _beats(*self.TEXTS), episode_num=5,
                            folder=prepared, **kw)

    def test_it_stands_where_it_is_named(self, lib, prepared):
        on = self._on(prepared)
        assert len(on) == rp.PER_SHORT and 1 in on
        assert 0 not in on, "the Short opens on its own pictures"

    def test_a_clip_keeps_its_beat(self, lib, prepared):
        assert not {1, 2} & set(self._on(prepared, taken=(1, 2)))
        assert self._on(prepared, taken=range(4)) == {}

    def test_a_beat_in_one_shot_has_no_room_for_one(self, lib, prepared):
        assert rp.for_short(_config(), _beats(*self.TEXTS, cut=False), episode_num=5,
                            folder=prepared, headline="Far Probe calls home") == {}

    def test_a_dub_shows_the_same_ones_on_the_same_beats(self, lib, prepared):
        english = rp.ShortPhotos(_config(), episode_num=5, folder=prepared,
                                 headline="Far Probe calls home", story=" ".join(self.TEXTS))
        assert len(english(_beats(*self.TEXTS))) == rp.PER_SHORT
        french = rp.ShortPhotos(_config(), lang="fr", episode_num=5, folder=prepared,
                                chosen=english.record())
        shots = french(_beats("un", "deux", "trois", "quatre"))
        assert {b: p.id for b, (_f, p) in french.on.items()} == english.record()
        # Its viewers do not read English: the credit alone.
        assert all(len(lines) == 1 and lines[0].startswith("Photo : NASA")
                   for _path, lines in shots.values())

    def test_none_stands_on_the_days_next_story(self, lib, prepared):
        """A night launch of Artemis I was shown over a planet that is losing
        its air: the French Short had gone on to the Artemis III stack."""
        texts = ("The team waited all night", "then Far Probe called home",
                 "A bakery in Lyon sells bread by weight", "and its queue goes round the square")
        assert list(rp.for_short(_config(), _beats(*texts), episode_num=5, folder=prepared,
                                 headline="Far Probe calls home",
                                 story="The team waited all night. Far Probe called home.")) == [1]
        scenes = ("a control room at night", "a dish antenna at dawn",
                  "Far Probe above a red planet", "a baker lifting loaves")
        assert list(rp.for_short(_config(), _beats("un", "deux", "trois", "quatre"), texts=scenes,
                                 episode_num=5, folder=prepared,
                                 headline=" ".join(scenes))) == [2]

    def test_it_is_the_beats_second_framing(self, lib, prepared, tmp_path):
        pictures = []
        for i in range(4):
            pictures.append(tmp_path / f"{i}.jpg")
            Image.new("RGB", (90, 160), (i * 40, 40, 40)).save(pictures[-1])
        photos = rp.ShortPhotos(_config(), episode_num=5, folder=prepared,
                                headline="Far Probe calls home")
        beats = _beats(*self.TEXTS)
        with_photo = sb.shot_list(beats, pictures, photos=photos(beats))
        labelled = [s for s in with_photo if s.label]
        assert len(labelled) == len(photos.on) == len(photos.shown.by_path)
        assert all(s.label[1] == "Photo: NASA" for s in labelled)
        assert sum(s.seconds for s in with_photo) == pytest.approx(24.0)
        assert with_photo[0].path == pictures[0]
        plain = sb.shot_list(beats, pictures)
        assert not any(s.label for s in plain) and plain == sb.shot_list(beats, pictures, photos={})

    def test_the_dub_reads_what_the_english_short_recorded(self, monkeypatch):
        rows = {"3": {"photos": {"1": "probe-2"}}, "4": {"variant": "motion_open"}}
        monkeypatch.setattr(share, "row_for", lambda _c, ep, _r=None: rows.get(str(ep)))
        assert share.photos_for_dub(_config(), 3) == {1: "probe-2"}
        assert share.photos_for_dub(_config(), 4) == {}
        assert share.photos_for_dub(_config(), 5) is None


# --------------------------------------------------------- what the frame says --
class TestTheLabel:
    LINES = ("Far Probe over Mars", "Photo: NASA/JPL-Caltech")

    def test_it_lasts_as_long_as_its_photograph(self):
        windows = video._label_windows([(5, None), (4, self.LINES), (4, self.LINES),
                                        (6, ("Mars", "Photo: ESA")), (3, ())])
        assert windows == [(5.0, 13.0, self.LINES), (13.0, 19.0, ("Mars", "Photo: ESA"))]

    def test_none_stands_on_the_opening_clip(self):
        shown = [(3, None), (4, self.LINES), (5, None)]
        assert video._label_windows(shown, after=5.0) == [(5.0, 7.0, self.LINES)]
        assert video._label_windows(shown, after=8.0) == []

    def test_a_line_of_text_is_a_drawtext_of_its_own(self):
        """A line feed inside one is drawn as an empty box by the runner's
        ffmpeg: the first rehearsal's captions ended "January 2026" and a box."""
        chain, out = video._picture_labels_stage(
            "[v0]", [(2.0, 9.0, self.LINES), (12.0, 12.4, self.LINES)],
            sizes=(28,), max_width=1100, y=128)
        assert chain.count("drawtext=") == 2, "a label too short to read is left out"
        assert "\n" not in chain and r"\n" not in chain
        assert chain.count("between(t,2.00,9.05)") == 2 and out == "[piclab0_1]"
        assert re.findall(r":y=([^:]+):", chain) == ["128", "173"]

    def test_the_long_videos_label_stands_on_the_bottom_edge(self):
        chain, _out = video._picture_labels_stage(
            "[v0]", [(2.0, 9.0, self.LINES)], sizes=(28,), max_width=1100, y=-34)
        assert re.findall(r":y=([^:]+):", chain) == ["h-107", "h-62"]

    def test_a_long_line_is_set_smaller_and_never_cut(self):
        short = video._label_size(("Mars", "Photo: ESA"), (30, 28, 26), 1000)
        long = video._label_size(("W" * PHOTO_LABEL_MAX,), (30, 28, 26), 1000)
        assert (short, long) == (30, 26)

    def test_no_photograph_leaves_both_renders_as_they_were(self):
        assert video._short_form_filter_graph() == video._short_form_filter_graph(
            picture_labels=None) == video._short_form_filter_graph(picture_labels=[])
        assert video._long_form_overlays_stage("[v]", {}) == ("", "[v]")
        assert not video._has_overlays({"picture_labels": []})

    @pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
    def test_ffmpeg_draws_every_line_the_library_has(self, tmp_path):
        """One label from each corner of the library, on one still."""
        import subprocess

        photos = rp.library().photos
        odd = [p for p in photos if re.search(r"[^\w\s,/.\-]", p.shows + p.credit)]
        pick = (odd[:: max(1, len(odd) // 12)] or photos)[:12]
        chain, out = video._picture_labels_stage(
            "[0:v]", [(i, i + 1.0, rp.label(p)) for i, p in enumerate(pick)],
            sizes=(30, 28, 26), max_width=1000, y=128, x=38)
        done = subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=gray:s=1080x320:r=2:d={len(pick)}",
             "-filter_complex", chain.lstrip(";"), "-map", out, "-y", str(tmp_path / "%02d.png")],
            capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stderr
        for i in range(len(pick)):
            with Image.open(tmp_path / f"{2 * i + 2:02d}.png") as frame:
                assert frame.convert("L").getextrema()[1] > 200, pick[i].id


class TestTheClipsBetweenThem:
    """A stock clip used to shrink every hold of the schedule to make room, so
    SpaceX Daily's pictures ran up to seven seconds ahead of their stories."""

    def test_a_clip_takes_its_time_from_one_picture(self):
        slots = _slots(("a", 8), ("b", 14), ("c", 6), ("d", 14), ("e", 12))
        placed = video._interleave_broll_into_schedule(slots, [Path("x"), Path("y")], [7.0, 7.0])
        assert sum(d for _p, _v, d in placed) == pytest.approx(54.0)
        starts, at = {}, 0.0
        for path, is_clip, seconds in placed:
            if not is_clip:
                starts.setdefault(path.name, at)
            at += seconds
        assert starts == {"a": 0.0, "b": 8.0, "c": 22.0, "d": 28.0, "e": 42.0}
        assert not placed[0][1] and all(d >= 4.0 for _p, v, d in placed if not v)

    def test_with_no_long_hold_they_all_give_a_little(self):
        slots = _slots(("a", 8), ("b", 8), ("c", 8))
        placed = video._interleave_broll_into_schedule(slots, [Path("x")], [7.0])
        stills = [d for _p, v, d in placed if not v]
        assert stills == pytest.approx([17 / 3] * 3)


# ------------------------------------------------------- what the page says --
class TestTheCredits:
    @pytest.fixture()
    def shown(self):
        return rp.Shown({Path("a"): _photo("a", shows="Mars from orbit"),
                         Path("b"): _photo("b", shows="The Bubble Nebula", credit="ESA/Hubble",
                                           licence="CC BY 4.0"),
                         Path("c"): _photo("a", shows="Mars from orbit")})

    def test_a_licence_that_asks_for_a_link_gets_one(self, shown):
        text = shown.description()
        assert "Mars from orbit: NASA\n" in text and text.count("Mars from orbit") == 1
        assert ("The Bubble Nebula: ESA/Hubble, CC BY 4.0, cropped, "
                "https://example.org/b") in text
        assert "AI-generated" in text.splitlines()[0]
        assert "ИИ" in shown.description("ru") and "IA" in shown.description("fr")

    def test_every_description_carries_them(self, shown, tmp_path):
        from engine.lang_dub import DUB_LANGUAGES, _long_description
        from engine.ru_dub import _ru_long_description
        from engine.video_metadata import build_short_metadata

        config = load_config(ROOT / "shows" / "fascinating_frontiers.yaml")
        config.episode.output_dir = str(tmp_path)  # no live search terms in the tags
        block = shown.description()
        assert block in _ru_long_description(config, "x", episode_num=3, kind="short",
                                             real_photos=block)
        assert block in _long_description(config, "x", DUB_LANGUAGES["fr"], episode_num=3,
                                          kind="short", real_photos=block)
        assert "hotograph" not in _ru_long_description(config, "x", episode_num=3)
        made = build_short_metadata(config, episode_num=3, hook="Far Probe calls home",
                                    today_str="December 28, 2026", real_photos=block)
        assert block in made["description"]


# -------------------------------------------------------------- the switches --
class TestTheSwitch:
    def test_off_in_code_and_on_where_a_camera_has_been(self):
        assert YouTubeConfig().real_photos is False
        assert rp.enabled(_config()) and not rp.enabled(SimpleNamespace())
        for slug in SHOWS:
            assert rp.enabled(load_config(ROOT / "shows" / f"{slug}.yaml")), slug

    def test_what_was_shown_reaches_the_metrics_and_the_index(self, tmp_path):
        import json

        from engine.pipeline import record_youtube_outcomes
        from engine.youtube_index import record_video

        got = {}
        metrics = SimpleNamespace(record=lambda k, v: got.__setitem__(k, v),
                                  increment=lambda *a, **k: None)
        record_youtube_outcomes(
            metrics, {"real_photos_long": ["a", "b"], "real_photos_short": []}, 1.0,
            config=load_config(ROOT / "shows" / "spacex.yaml"))
        assert got["real_photos_long"] == ["a", "b"] and got["real_photos_short"] == []
        index = tmp_path / "youtube_videos.json"
        for n, (key, photos) in enumerate((("v1", 2), ("v2", 0))):
            assert record_video(video_id=key, show_slug="s", episode=n, kind="short",
                                photos=photos, index_path=index)
        rows = {r["video_id"]: r for r in json.loads(index.read_text())["videos"]}
        assert rows["v1"]["photos"] == 2 and "photos" not in rows["v2"]

    def test_the_dub_publishers_carry_the_credit(self):
        for name in ("ru_dub", "lang_dub"):
            source = (ROOT / "engine" / f"{name}.py").read_text(encoding="utf-8")
            assert "real_photos=_visuals.photo_credits" in source, name
            assert "photos=_visuals.photos" in source, name
        assert dub_shorts.DubVisuals().photo_credits == ""

    def test_no_model_is_ever_shown_one(self):
        """The photographs are counted before the pictures are drawn, and join
        the schedule only when every one of those has been made."""
        source = (ROOT / "run_show.py").read_text(encoding="utf-8")
        chosen, planned, made, woven = (source.index(mark) for mark in (
            "= for_windows(", "_story_body = _sb.plan(",
            "long_scene_paths = _run_grok_path(", '_visual_plan["scene_schedule"] = weave('))
        assert chosen < planned < made < woven
        for module in ("grok_imagine", "grok_video", "gallery_uploader", "gallery_library",
                       "hook_short_motion", "long_form_motion", "thumbnail_v2"):
            path = ROOT / "engine" / f"{module}.py"
            assert path.exists() and "real_photos" not in path.read_text(encoding="utf-8"), module


class TestTheStore:
    def test_only_missing_crops_are_stored_under_their_own_prefix(self):
        import find_real_photos as finder

        source = Path(finder.__file__).read_text(encoding="utf-8")
        assert rp.R2_PREFIX == "photos" and rp.STORE.endswith("/photos")
        assert "crop_name(" in source and "R2_PREFIX" in source

    def test_the_quarters_are_the_whole_library_once(self):
        import find_real_photos as finder

        quarters = [finder._chosen([], f"{n}/4") for n in (1, 2, 3, 4)]
        places = [i for quarter in quarters for i in quarter]
        assert places == list(finder._chosen([])) == list(range(len(rp.library().photos)))
        text = (ROOT / ".github" / "workflows" / "find-real-photos.yml").read_text(encoding="utf-8")
        assert "part: [1, 2, 3, 4]" in text and text.count('--part "${{ matrix.part }}/4"') == 2

    def test_main_stores_and_a_branch_only_looks(self):
        text = (ROOT / ".github" / "workflows" / "find-real-photos.yml").read_text(encoding="utf-8")
        assert "'data/real_photos.json'" in text
        assert "github.ref == 'refs/heads/main' && 'store'" in text
        assert "contents: read" in text and "contents: write" not in text
