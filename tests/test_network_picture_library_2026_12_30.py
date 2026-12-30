"""The network's own pictures, shared, and shown in the Shorts too
(Dec 30 2026).

Read on the published videos of Dec 29, the first whole day on which six shows
told their long videos with pictures they already had (engine/story_library.py):
MAG 7 told a bill of Congress with one lorry while Omni View had painted the
Capitol the day before, a shared word brought a picture of something else, and
nine shows' Shorts stood on one picture for 35 seconds. So shows on the same
subjects share theirs, a table of meanings says what a word is about
(engine/word_sense.py), and a Short asks the same library
(engine/short_library.py). Nothing is bought.

Every fixture is this file's own and nothing here touches the network.
"""
from __future__ import annotations

import json
import random
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from PIL import Image, ImageDraw, ImageFilter

from engine import dub_long, dub_shorts, word_sense
from engine import short_from_long as sfl
from engine import short_library as lib
from engine import story_library as sl
from engine.config import YouTubeConfig, load_config
from engine.short_storyboard import Beat
from scripts import shown_pictures

ROOT = Path(__file__).resolve().parents[1]
STYLE = "photorealistic editorial news photography"
HOOK = "Harbour pilots in Rotterdam walk out"

SAID = ["Harbour pilots in Rotterdam have walked out this morning.",
        "Container ships wait at anchor, and the cranes on the quay stand still.",
        "Growers say the refrigerated bananas will spoil before Friday.",
        "Rail freight is going to Antwerp on extra trains instead.",
        "The pilots want more hours of sleep between two tides.",
        "Lorry drivers queue for miles at the terminal gate.",
        "Talks with the harbour master go on tonight."]
CRANES = "Container cranes standing idle over ships at a quay"
BANANAS = "Refrigerated bananas stacked in crates in a cargo hold"
TRAINS = "Freight trains loaded with containers leaving a rail yard"
LORRIES = "Lorry drivers queuing at a harbour terminal gate"


def _show(slug: str = "mag7", output_dir="digests/show", **youtube) -> SimpleNamespace:
    yt = YouTubeConfig()
    for key, value in {"shorts_library_pictures": True, "shorts_own_pictures": False,
                       "grok_image_descriptor": STYLE, **youtube}.items():
        setattr(yt, key, value)
    return SimpleNamespace(slug=slug, name="Show", youtube=yt, narrative_mode=False,
                           episode=SimpleNamespace(output_dir=str(output_dir)))


def _row(n: int, scene: str, show: str = "mag7", use: str = "social", **fields) -> dict:
    wide = use == "segment_card"
    return {"image_id": f"id{n}", "show_slug": show, "episode_id": f"ep{n + 1:03d}",
            "episode_date": f"2026-11-{n + 1:02d}", "intended_use": use,
            "original_url": f"https://pictures.example/id{n}.png",
            "width": 2816 if wide else 1584, "height": 1584 if wide else 2816,
            "prompt": f"{scene}, {STYLE}", **fields}


def _gallery(*rows) -> dict:
    return {"images": list(rows)}


def _beats(said=SAID, each: float = 5.0) -> list:
    return [Beat(start=i * each, end=(i + 1) * each, visible_end=(i + 1) * each, text=text)
            for i, text in enumerate(said)]


@pytest.fixture()
def by_words(monkeypatch):
    """The words alone decide: what the table of meanings holds is not the point."""
    monkeypatch.setattr(word_sense, "nearness", lambda one, other: 1.0)


@pytest.fixture()
def stored(tmp_path):
    """A gallery that hands over a small file for every row, and keeps count."""
    def fetch(entry):
        fetch.asked.append(entry["image_id"])
        wide = entry["intended_use"] == "segment_card"
        im = Image.new("RGB", (640, 360) if wide else (360, 640), (40, 50, 70))
        ImageDraw.Draw(im).rectangle((400, 90, 520, 260) if wide else (90, 180, 260, 420),
                                     fill=(240, 220, 60))
        path = tmp_path / f"{entry['image_id']}.png"
        im.save(path)
        return path
    fetch.asked = []
    return fetch


# ------------------------------------------------------------ whose pictures --
class TestWhoShares:
    def _found(self, show, *rows) -> dict:
        return {p.id: p for p in sl.older_pictures(show, 40, _gallery(*rows))}

    def test_a_show_on_the_same_subjects_lends_and_another_does_not(self):
        found = self._found(
            _show("mag7"), _row(1, CRANES, "mag7", "segment_card"),
            _row(2, TRAINS, "omni_view", "segment_card"),
            _row(3, BANANAS, "fascinating_frontiers", "segment_card"))
        assert list(found) == ["id1", "id2"]
        # Its own first: a lent one is worth less, and has to be nearer.
        assert found["id1"].worth == 1.0 and found["id2"].worth == sl.KIN_WORTH < 1.0
        assert found["id1"].least < found["id2"].least

    def test_one_scene_is_one_picture_whoever_drew_it(self):
        scene = f"{CRANES} in bright morning light"
        assert list(self._found(
            _show("mag7"), _row(1, scene, "omni_view", "segment_card"),
            _row(2, scene, "mag7", "segment_card"), _row(3, scene, "mag7", "segment_card"))) == ["id2"]

    def test_today_s_own_are_no_older_ones_and_a_lender_s_of_that_number_are(self):
        assert list(self._found(
            _show("mag7"), _row(1, CRANES, "mag7", "segment_card", episode_id="ep040"),
            _row(2, TRAINS, "omni_view", "segment_card", episode_id="ep040"))) == ["id2"]

    def test_an_iphone_is_a_name_though_it_begins_small(self):
        """A picture of one stood in a story on SK Hynix: both were in Korea."""
        found = self._found(
            _show("mag7"), _row(1, "Close view of an iPhone in a Korean office", use="segment_card"),
            _row(2, "iPhones packed in a Korean harbour", use="segment_card"),
            _row(3, "Phones packed in a Korean harbour", use="segment_card"))
        assert [found[i].names for i in ("id1", "id2", "id3")] == [
            {sl._root("iPhone"), "korean"}, {sl._root("iPhones"), "korean"}, {"korean"}]

    def test_a_dark_picture_gives_way_to_one_in_daylight(self):
        found = self._found(_show("mag7"), _row(1, f"{CRANES} at midnight", use="segment_card"),
                            _row(2, TRAINS, use="segment_card"))
        assert found["id1"].worth == sl.DARK_WORTH < found["id2"].worth

    def test_the_table_names_shows_there_are_and_a_period_piece_stays_among_its_own(self):
        narrative = {"first_principles", "unintended_consequences"}
        for show, lenders in sl.KIN.items():
            assert (ROOT / "shows" / f"{show}.yaml").exists(), show
            assert show not in lenders and len(set(lenders)) == len(lenders), show
            for lender in lenders:
                assert (ROOT / "shows" / f"{lender}.yaml").exists(), (show, lender)
                assert (show in narrative) == (lender in narrative), (show, lender)


# ------------------------------------------------------------ what stays out --
class TestWhatADirectionLeavesOut:
    """83% of the older pictures that MAG 7 got back were desks, monitors,
    papers and dark servers, which its direction rules out."""

    DIRECTION = ("Show the place itself, by day, with its people. "
                 "Never a screen, a desk, paperwork or people in suits.")

    @pytest.mark.parametrize("scene, out", [
        ("Monitors glowing in an empty trading room", True),
        ("Lines of code on a wall", True),
        ("Stack of folders beside a window in morning light", True),
        ("A clerk at a wooden desk", True),
        ("Officials in dark suits on the steps of a bank", True),
        ("Container cranes standing over ships at a quay", False),
        ("A steel lever lit by a desk lamp", False),
        ("Engineers around a quantum computer in a gold frame", False),
        ("Rows of desks in an empty Senate hearing room", False),
        ("Panels meeting at a joint in a plywood floor", False),
    ])
    def test_it_is_read_from_the_show_s_own_words(self, scene, out):
        assert sl._never(self.DIRECTION)(scene) is out
        # A show that says nothing about its pictures is refused none.
        assert sl._never("")(scene) is False

    def test_what_a_show_asks_for_is_not_what_it_rules_out(self):
        left_out = sl._never("Show a phone in a hand under an open sky. Never a chart; no paper.")
        assert not left_out("A phone in a hand on a mountain")
        assert left_out("A chart on a wall") and left_out("Papers in the wind")

    def test_servers_and_data_centres(self):
        hall, bright = "Server racks in a dark aisle", "Server racks in a sunlit hall"
        inside, outside = "Vast data center at work", "Data center building beside a river"
        never, no_row, only_dark = (sl._never(d) for d in (
            "Never a server or a cable.", "Never a dark room or a row of servers.",
            "Never a dark aisle of servers."))
        assert [never(t) for t in (hall, bright, inside, outside)] == [True, True, True, False]
        assert [no_row(t) for t in (hall, bright, inside, outside)] == [True, True, True, False]
        assert [only_dark(t) for t in (hall, bright, inside, outside)] == [True, False, False, False]
        # A dark room is one with anything in it (Models & Agents' own words).
        boards, robots = "Circuit boards under dim blue light", "Robots unloading fish at noon"
        assert no_row(boards) and not no_row(robots) and not never(boards)

    def test_the_library_does_not_offer_it(self):
        rows = _gallery(_row(1, "A clerk sorting stamps at a wooden desk", use="segment_card"),
                        _row(2, CRANES, use="segment_card"),
                        _row(3, "Papers on a desk", "omni_view", "segment_card"))
        for direction, found in ((self.DIRECTION, ["id2"]), ("", ["id1", "id2", "id3"])):
            assert [p.id for p in sl.older_pictures(
                _show(picture_direction=direction), 40, rows)] == found

    def test_every_kind_is_one_that_some_show_rules_out(self):
        """A row that no direction names would never do anything."""
        named = [" ".join(sl._NEVER.findall(yaml.safe_load(path.read_text(encoding="utf-8"))
                                            .get("youtube", {}).get("picture_direction") or ""))
                 for path in (ROOT / "shows").glob("*.yaml") if not path.name.startswith("_")]
        for said, _shown in sl._LEFT_OUT:
            assert any(said.search(text) for text in named), said.pattern


class TestAPlaceByItsNameAlone:
    """A story on chips for China was told with a Turkish prison door, cars in
    a Korean port and crates of food being inspected."""

    SAID = "Korea will test the new export rule for memory chips in January"

    def _fits(self, scene: str, kin: bool) -> bool:
        said = sl._also(sl._content(sl._plain(self.SAID)))
        cut = sl.Cut(0, 40.0, 5.0, said, said)
        picture = sl._picture(scene, {"korean"}, {"image_id": "x"}, kin)
        return sl._fits(picture, cut, cut, sl.Story(said, said, said, said)) > 0

    @pytest.mark.parametrize("scene, lent", [
        ("Shipping containers stacked at a Korean port in dawn light", True),
        ("Government building in a Korean city with crowds in the square", True),
        ("Saloon cars and motorcycles queuing for a Korean ferry", False),
        ("Crates of cabbages under inspection in a Korean kitchen", False),
    ])
    def test_another_show_s_picture_has_to_be_of_the_place(self, scene, lent, by_words):
        assert self._fits(scene, kin=True) is lent
        assert self._fits(scene, kin=False)

    def test_with_a_second_word_of_the_story_it_may_show_anything(self, by_words):
        assert self._fits("Memory chips and motorcycles on a Korean ferry", kin=True)

    def test_a_vote_in_congress_opens_no_prison(self):
        """Courts and the Congress were in one row with jails."""
        prison = sl._picture("Door of a Turkish prison", {"turkish"}, {"image_id": "x"})
        for said, fits in (("Congress and a Turkish judge", False), ("A Turkish jail", True)):
            assert sl._may_stand(prison, sl._also(sl._roots(sl._plain(said)))) is fits


class TestOneHallAStory:
    """Five empty chambers stood in a row in one Short: they all look alike."""

    HALLS = ("Empty Senate hearing room with rows of wooden seats",
             "Senate hearing room before a vote, benches in afternoon sun")

    def test_a_story_shows_one(self, by_words, stored):
        looks = lib.ShortLooks(
            _show(), episode_num=40, folder=Path("/nowhere"),
            headline="Senate votes on the harbour bill", story="", fetch=stored,
            manifest=_gallery(*(_row(n, h) for n, h in enumerate(self.HALLS, 1)), _row(3, CRANES)))
        looks(_beats(["The Senate votes tonight.", "A Senate hearing on the vote was full.",
                      "The Senate hearing went on for hours before the vote.", SAID[1], SAID[6]]))
        assert len(looks.on) == 2 and "id3" in looks.on.values()


# ------------------------------------------------------------------ meanings --
class TestWhatAWordIsAbout:
    def _near(self, picture: str, said: str) -> float:
        def sense(text):
            return word_sense.sense({w: sl.particular(w) for w in sl._content(sl._plain(text))})
        return word_sense.nearness(sense(picture), sense(said))

    @pytest.mark.parametrize("said, right, wrong", [
        ("TSMC will make the chips in Arizona, and the wafers are cut there",
         "Silicon wafers in a chip factory clean room", "Chef adding chips to a plate of fish"),
        ("In mouse experiments the compound slowed the tumour",
         "Laboratory mice in a research cage", "Computer mouse and keyboard on an office desk"),
        ("The central bank held its interest rate and said inflation is falling",
         "Traders watching interest rates at a bank", "Bank of a river with reeds and herons"),
    ])
    def test_the_same_word_twice(self, said, right, wrong):
        assert self._near(right, said) > self._near(wrong, said) + 0.15
        assert self._near(right, said) >= sl.KIN_NEAR_LEAST
        assert self._near(wrong, said) < sl.KIN_NEAR_LEAST

    @pytest.mark.parametrize("near, own, lent", [(0.6, True, True), (0.5, True, False),
                                                 (0.4, False, False), (None, True, True)])
    def test_a_shared_word_is_not_enough(self, near, own, lent, monkeypatch):
        monkeypatch.setattr(word_sense, "nearness", lambda one, other: near)
        said = frozenset(sl._content(sl._plain(SAID[1])))
        cut = sl.Cut(0, 40.0, 5.0, said, said)
        story = sl.Story(said, said, said, said)
        for kin, fits in ((False, own), (True, lent)):
            picture = sl._picture(CRANES, entry={"image_id": "x"}, kin=kin)
            assert (sl._fits(picture, cut, cut, story) > 0) is fits

    def test_without_the_table_the_words_decide_alone(self, monkeypatch, tmp_path):
        monkeypatch.setattr(word_sense, "TABLE", tmp_path / "gone.npz")
        word_sense._table.cache_clear()
        try:
            assert word_sense.sense({"harbour": 2.0}) is None
            assert word_sense.nearness(None, None) is None
        finally:
            word_sense._table.cache_clear()

    def test_a_text_of_words_nobody_knows_has_no_meaning(self):
        assert word_sense.sense({"qwertzuiop": 3.0}) is None and word_sense.sense({}) is None

    def test_the_table_is_small_and_plain(self):
        """It is in git, and read in every video job."""
        import numpy as np

        assert word_sense.TABLE.stat().st_size < 1_000_000
        with np.load(word_sense.TABLE, allow_pickle=False) as data:
            words = str(data["words"]).split("\n")
            assert data["rows"].shape == (len(words), 48) and data["rows"].dtype == np.int8
        assert len(words) > 5000 and not any(" " in w for w in words)


# -------------------------------------------------------------------- shorts --
class TestAShortWithOlderPictures:
    def _looks(self, manifest, stored, show=None, **kw) -> lib.ShortLooks:
        return lib.ShortLooks(show or _show(), episode_num=40, folder=Path("/nowhere"),
                              headline=HOOK, story=" ".join(SAID), manifest=manifest,
                              fetch=stored, **kw)

    def test_each_stands_where_its_words_are_said(self, by_words, stored):
        looks = self._looks(_gallery(_row(1, BANANAS), _row(2, TRAINS), _row(3, CRANES),
                                     _row(4, "Surgeons at work in an operating theatre")), stored)
        shots = looks(_beats())
        assert looks.on == {1: "id3", 2: "id1", 3: "id2"} and list(shots) == [1, 2, 3]
        assert "id4" not in stored.asked

    def test_the_day_s_own_picture_opens_it_and_closes_it(self, by_words, stored):
        """The end card stands on the last beat, and the first is the poster."""
        looks = self._looks(_gallery(_row(1, "Harbour pilots boarding a ship off Rotterdam"),
                                     _row(2, "Harbour master in talks on a quay")), stored)
        looks(_beats([SAID[0], "Nobody knows how long.", SAID[6]]))
        assert not {0, 2} & set(looks.on)

    def test_a_clip_or_a_photograph_keeps_its_place(self, by_words, stored):
        manifest = _gallery(_row(1, BANANAS), _row(2, TRAINS))
        assert set(self._looks(manifest, stored)(_beats(), {0, 2})) == {3}

    def test_an_upright_one_is_whole_and_a_wide_one_travels_to_its_subject(self, by_words, stored):
        looks = self._looks(_gallery(_row(1, BANANAS), _row(2, TRAINS, use="segment_card")), stored)
        shots = looks(_beats())
        assert shots[2].pan is None and shots[2].zoom == 1.0
        start, end = shots[3].pan
        assert end == sfl.windows(shots[3].path, 2)[0] != start

    def test_a_scene_drawn_upright_and_wide_is_shown_once(self, by_words, stored):
        looks = self._looks(_gallery(_row(1, CRANES), _row(2, CRANES, use="segment_card")), stored)
        looks(_beats([SAID[0], SAID[1], SAID[1], SAID[6]]))
        assert list(looks.on.values()) == ["id1"]

    def test_the_shots_add_up_with_them_between_the_day_s_looks(self, by_words, stored, tmp_path):
        wide = tmp_path / "grok_00.jpeg"
        im = Image.new("RGB", (1408, 792), (36, 36, 42))
        for x in (250, 700, 1180):
            ImageDraw.Draw(im).ellipse((x - 80, 250, x + 80, 410), fill=(230, 220, 200))
        im.save(wide, quality=92)
        words, t = [], 0.0
        for text in SAID:
            for token in text.split():
                words.append({"word": f" {token}", "start": round(t, 3), "end": round(t + 0.4, 3)})
                t += 0.4
            t += 0.3
        looks = self._looks(_gallery(_row(1, BANANAS), _row(2, TRAINS), _row(3, CRANES),
                                     _row(4, LORRIES)), stored)
        shots = sfl.shots_for(sfl.cut_windows([wide], tmp_path / "cut"), words, 0.0, 35.0,
                              end_card_s=3.0, older=looks)
        assert sum(s.seconds for s in shots) == pytest.approx(35.0, abs=0.01)
        older = [i for i, s in enumerate(shots) if s.path.stem.startswith("id")]
        assert len(older) == len(looks.on) >= 3 and 0 not in older and len(shots) - 1 not in older

    def test_trouble_leaves_the_day_s_own(self, by_words):
        def broken(_entry):
            raise OSError("the store is away")
        looks = self._looks(_gallery(_row(1, BANANAS)), broken)
        assert looks(_beats()) == {} and looks.on == {}
        away = self._looks(_gallery(_row(1, BANANAS)), lambda _entry: None)
        assert away(_beats()) == {} and away.on == {}


class TestWhatAShortShowed:
    @pytest.fixture()
    def show(self, tmp_path):
        return _show(output_dir=tmp_path / "digests" / "show")

    def _record(self, show, episode: int, on: dict) -> None:
        looks = lib.ShortLooks(show, episode_num=episode, folder=Path("/nowhere"))
        looks.on = on
        assert looks.record(date="2026-12-30")["episode"] == episode

    def test_rests_for_the_next_three(self, show):
        for episode in range(36, 40):
            self._record(show, episode, {1: f"id{episode}"})
        assert lib.shown_before(show, 40) == {"id39", "id38", "id37"}
        assert lib.shown_before(show, 38) == {"id37", "id36"}
        # A second run of the same episode replaces the first; one that showed
        # none is one of the three.
        self._record(show, 39, {})
        assert lib.shown_before(show, 40) == {"id38", "id37"}
        rows = json.loads(lib.record_path(show).read_text(encoding="utf-8"))["episodes"]
        assert [r["episode"] for r in rows] == [39, 38, 37, 36]

    def test_with_the_words_said_over_it(self, show, by_words, stored, tmp_path):
        looks = lib.ShortLooks(show, episode_num=40, folder=tmp_path, headline=HOOK,
                               manifest=_gallery(_row(1, BANANAS)), fetch=stored)
        looks(_beats())
        row = looks.record(date="2026-12-30")
        assert row["older"] == {"2": "id1"} and row["said"] == {"2": SAID[2]}
        looks.said = {2: "word " * 99}
        assert len(looks.record()["said"]["2"]) == lib.SAID_MAX

    def test_is_not_shown_again_while_it_rests(self, show, by_words, stored, tmp_path, monkeypatch):
        monkeypatch.setattr("engine.gallery_library.load_manifest",
                            lambda *a, **k: _gallery(_row(1, BANANAS), _row(2, TRAINS)))
        monkeypatch.setattr("engine.gallery_library._download_entry", lambda e, _f: stored(e))
        self._record(show, 39, {2: "id1"})
        looks = lib.for_episode(show, 40, folder=tmp_path / "s", headline=HOOK, story="")
        assert set(looks(_beats())) == {3}

    def test_a_dub_shows_the_same_at_the_same_beats(self, show, stored, tmp_path, monkeypatch):
        monkeypatch.setattr("engine.gallery_library.load_manifest",
                            lambda *a, **k: _gallery(_row(1, BANANAS), _row(2, TRAINS)))
        monkeypatch.setattr("engine.gallery_library._download_entry", lambda e, _f: stored(e))
        self._record(show, 40, {2: "id2", 3: "id1", 9: "id1"})
        looks = lib.for_dub(show, 40, folder=tmp_path / "s")
        shots = looks(_beats(["Слова на другом языке."] * 7), {0})
        assert {i: s.path.stem for i, s in shots.items()} == {2: "id2", 3: "id1"}

    def test_a_dub_of_one_that_showed_none_shows_none(self, show, tmp_path):
        assert lib.for_dub(show, 40, folder=tmp_path) is None       # nothing written down
        self._record(show, 40, {})
        assert lib.for_dub(show, 40, folder=tmp_path) is None
        lib.record_path(show).write_text("not a record", encoding="utf-8")
        assert lib.for_dub(show, 40, folder=tmp_path) is None and lib.shown_before(show, 41) == set()

    def test_the_switch(self, show, tmp_path):
        self._record(show, 40, {2: "id2"})
        assert lib.for_dub(show, 40, folder=tmp_path) is not None
        show.youtube.shorts_library_pictures = False
        assert lib.for_dub(show, 40, folder=tmp_path) is None
        assert lib.for_episode(show, 41, folder=tmp_path) is None


# ------------------------------------------------------------------- windows --
class TestThePublishedVideoOnOneSheet:
    """scripts/shown_pictures.py: the look by eye that two readouts ask for."""

    @pytest.fixture()
    def published(self, tmp_path):
        config = load_config(ROOT / "shows" / "mag7.yaml")
        folder = tmp_path / config.episode.output_dir
        folder.mkdir(parents=True)
        delay = float(config.audio.voice_intro_delay or 0)
        words = [{"word": word, "start": at - delay, "end": at - delay + 1}
                 for at, word in ((12, "Growers"), (14, "wait"), (22, "Pilots"), (32, "sleep"))]
        (folder / "MAG7_Daily_Ep098_20261229_transcript.json").write_text(
            json.dumps({"segments": [{"words": words}]}), encoding="utf-8")
        dub_long.save_row(folder / dub_long.FILENAME, {
            "episode": 98, "date": "2026-12-29", "seconds": 40.0,
            "cuts": [[0.0, "id1"], [0.25, "id2"], [0.5, "id2", "closer"], [0.75, "id2", "closer"]]})
        dub_long.save_row(folder / lib.FILENAME, {
            "episode": 98, "date": "2026-12-29", "older": {"3": "id3"}, "said": {"3": SAID[3]}})
        rows = [_row(1, CRANES, episode_date="2026-12-29", thumbnail_url="https://p.example/1.webp"),
                _row(2, BANANAS, thumbnail_url="https://p.example/2.webp"),
                _row(3, TRAINS, "omni_view", thumbnail_url="https://p.example/3.webp")]
        return tmp_path, {r["image_id"]: r for r in rows}

    def test_every_older_picture_beside_what_was_said(self, published, tmp_path):
        root, gallery = published
        lines = shown_pictures.look_at("mag7", gallery, None, tmp_path, root)
        assert lines[0] == ("mag7 ep98 2026-12-29, long video: 4 cuts, 2 pictures, "
                            "1 of them older, 1 of the cuts repeat a look")
        assert BANANAS in lines[1] and lines[1].endswith("<-  Growers wait")
        assert "Short: 1 cuts, 1 pictures, 1 of them older" in lines[2]
        assert "omni_view" in lines[3] and TRAINS in lines[3] and SAID[3] in lines[3]
        assert len(lines) == 4

    def test_drawn(self, published, tmp_path, monkeypatch):
        root, gallery = published
        asked = []

        def download(url, path, **_kw):
            asked.append(url)
            if url.endswith("2.webp"):
                raise OSError("gone")
            Image.new("RGB", (640, 360), (200, 30, 30)).save(path)

        monkeypatch.setattr(shown_pictures, "download_to", download)
        lines = shown_pictures.look_at("mag7:98", gallery, tmp_path / "out", tmp_path, root)
        sheets = sorted(p.name for p in (tmp_path / "out").iterdir())
        assert sheets == ["mag7_ep98_long.jpg", "mag7_ep98_short.jpg"]
        assert [n for n in sheets if any(n in line for line in lines)] == sheets
        assert sorted(asked) == [f"https://p.example/{n}.webp" for n in (1, 2, 3)]
        with Image.open(tmp_path / "out" / sheets[0]) as sheet:
            assert sheet.width == 7 * (shown_pictures.WIDTH + 6)
            red, _green, _blue = sheet.convert("RGB").getpixel((100, 80))
        assert red > 150                                        # the first picture is there

    def test_every_show_with_a_record_by_its_slug(self, published, tmp_path):
        root, _gallery_rows = published
        tesla = root / load_config(ROOT / "shows" / "tesla.yaml").episode.output_dir
        dub_long.save_row(tesla / dub_long.FILENAME, {"episode": 1, "cuts": []})
        assert shown_pictures.shows_with_a_record(root) == ["mag7", "tesla"]

    def test_a_show_that_wrote_nothing_down(self, tmp_path):
        assert shown_pictures.look_at("mag7:98", {}, None, tmp_path, tmp_path) == [
            "mag7:98: nothing written down"]


class TestAWindowHoldsItsSubjectWhole:
    @staticmethod
    def _sharp(im, box, seed=1) -> None:
        """Something with fine detail, as a face or a machine in focus has."""
        rng, draw = random.Random(seed), ImageDraw.Draw(im)
        x0, y0, x1, y1 = box
        for _ in range(900):
            x, y, r = rng.randint(x0, x1), rng.randint(y0, y1), rng.randint(2, 7)
            draw.rectangle((x, y, x + r, y + r), fill=tuple(rng.randint(20, 245) for _ in "rgb"))

    def test_a_blurred_room_behind_it_draws_no_window(self, tmp_path):
        """Beginners, Dec 29: a pupil at a desk, and the Short spent eight
        seconds on the blurred class beside him."""
        im = Image.new("RGB", (1408, 792), (120, 110, 100))
        draw = ImageDraw.Draw(im)
        for i in range(9):
            tone = 235 if i % 2 else 25
            draw.rectangle((40 + 80 * i, 200, 110 + 80 * i, 520), fill=(tone, tone, tone))
        im = im.filter(ImageFilter.GaussianBlur(14))
        self._sharp(im, (900, 180, 1180, 560))
        im.save(tmp_path / "pupil.png")
        centres = sfl.windows(tmp_path / "pupil.png")
        subject, half = 1040 / 1408, 792 * 9 / 16 / 1408 / 2
        assert abs(centres[0] - subject) < 0.05
        # Whole in the first, and at least half of it in every other.
        assert all(abs(c - subject) <= half for c in centres), centres

    def test_between_two_things_there_is_nothing_to_see(self, tmp_path):
        """The middle of what stands out can fall between a turbine and the
        next: half of each, and a bare floor."""
        im = Image.new("RGB", (1408, 792), (70, 70, 74))
        self._sharp(im, (250, 200, 470, 520), seed=2)
        self._sharp(im, (940, 200, 1160, 520), seed=3)
        im.save(tmp_path / "two.png")
        centres = sfl.windows(tmp_path / "two.png")
        assert min(abs(centres[0] - x) for x in (360 / 1408, 1050 / 1408)) < 0.05
        assert {0, 1} == {min((0, 1), key=lambda i: abs(c - (360, 1050)[i] / 1408))
                          for c in centres[:2]}


# -------------------------------------------------------------------- wiring --
class TestWiring:
    def test_on_for_the_network_and_only_where_a_short_buys_none(self):
        assert YouTubeConfig().shorts_library_pictures is False
        defaults = yaml.safe_load((ROOT / "shows" / "_defaults.yaml").read_text(encoding="utf-8"))
        assert defaults["youtube"]["shorts_library_pictures"] is True
        assert load_config(ROOT / "shows" / "mag7.yaml").youtube.shorts_library_pictures is True
        source = (ROOT / "run_show.py").read_text(encoding="utf-8")
        asked = source.index("short_library.for_episode(")
        assert source.rindex("if _short_windows:", 0, asked) > source.rindex("\n    def ", 0, asked)
        assert asked < source.index("older=_short_older", asked) < source.index(
            "_short_older.record(date=", asked)

    def test_a_dub_reads_what_the_english_one_wrote(self):
        import inspect

        source = inspect.getsource(dub_shorts.short_visuals)
        assert "short_library.for_dub(config, episode_num" in source and "older=older" in source

    def test_what_it_did_is_a_metric(self):
        from engine.metrics import PipelineMetrics
        from engine.pipeline import record_youtube_outcomes

        m = PipelineMetrics(show_slug="s", episode_num=1)
        record_youtube_outcomes(m, {"shorts_library_pictures": 4}, 1.0, config=_show())
        assert m.counters["shorts_library_pictures"] == 4
        report = (ROOT / "scripts" / "rehearse_video.py").read_text(encoding="utf-8")
        assert '"shorts_library_pictures",' in report.split("REPORT_KEYS = (")[1].split("\n)")[0]
