"""Dec 16 2026 — Nerra Personal leads with what is theirs, then spreads it.

Patrick's brief: the edition opens on the key item of every personal
setting, then brings the rest back between the shows. ``engine.personal_layout``
plans it from the pieces' own sentences (no model call); the show format's
builder splices "Your morning" after the greeting and each detail before
the hand-off of a later show. The classic format is unchanged.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from engine import personal_layout as pl
from engine.daily_edition import Segment
from engine.personal_edition import personal_chapter_pieces, validate_spec

ROOT = Path(__file__).resolve().parent.parent
HAS_FFMPEG = shutil.which("ffmpeg") is not None
TOKEN = "ef" * 16

LOCAL = ("Expect rain through the afternoon, with a high of nine and winds up to "
         "forty kilometres an hour by evening. CBC News reports the Granville Bridge "
         "closes overnight for paving work starting Thursday. The Vancouver Sun says "
         "city council votes today on the new housing plan for the Broadway corridor.")
TOPICS = ("Reuters reports that the European Union finalized its AI Act guidance on "
          "general purpose models this week. The Verge says Apple is testing a new "
          "Siri built on a large language model, with a launch expected in the spring. "
          "And NASA confirmed the Artemis three crew will train in Houston through March.")
SPORTS = ("Now, the sports you follow. The Canucks beat the Oilers four to two last "
          "night, with Pettersson scoring twice. They host Calgary on Thursday at seven.")
MARKETS = ("Your stocks. On Tesla, from MAG 7 Daily: Tesla opens a battery plant in Nevada. "
           "Nvidia filed its quarterly report with the SEC on December 14. "
           "Nothing new that we found on Apple this week.")
COMMUTE = ("On the Lions Gate route, the bridge is running normally this morning with "
           "no lane closures listed by the province. TransLink says the 250 bus is on a "
           "detour around Park Royal until noon because of utility work on Marine Drive.")


def _items():
    return [
        pl.Item("markets", "markets", "Your stocks", MARKETS),
        pl.Item("sports", "sports", "Your sports", SPORTS),
        pl.Item("topics", "topics", "Your topics", TOPICS),
        pl.Item("commute", "commute", "Your commute", COMMUTE),
        pl.Item("local_1", "local", "Your Vancouver brief", LOCAL, "Vancouver"),
    ]


def _words(text):
    return [w.strip(".,;:").lower() for w in text.split()]


class TestSentences:
    def test_abbreviations_and_initials_are_not_boundaries(self):
        text = ("Dr. Ng says the U.S. Senate votes at 3 p.m. today. "
                "St. Louis won. The end.")
        assert pl.split_sentences(text) == [
            "Dr. Ng says the U.S. Senate votes at 3 p.m. today.",
            "St. Louis won.", "The end."]

    def test_short_piece_is_a_headline_whole(self):
        assert pl.split_lead("The Canucks won four to two.") == (
            "The Canucks won four to two.", "")

    def test_long_first_sentence_is_no_headline(self):
        long = " ".join(["word"] * 50) + ". " + " ".join(["more"] * 20) + "."
        assert pl.split_lead(long) == ("", long)

    def test_a_short_rest_stays_with_the_headline(self):
        text = ("The council approved the Broadway housing plan last night after a "
                "four hour debate that ran past midnight. Construction starts in May.")
        assert pl.split_lead(text) == (text, "")


class TestPlan:
    def test_morning_leads_with_every_setting_in_a_fixed_order(self):
        lay = pl.plan_layout(_items(), 4)
        m = lay.morning
        assert m.startswith(pl.MORNING_OPENER)
        order = [m.index("Expect rain"), m.index("Lions Gate"), m.index("Reuters"),
                 m.index("Canucks"), m.index("On Tesla")]
        assert order == sorted(order)
        assert lay.covered == ["local_1", "commute", "topics", "sports", "markets"]
        assert m.endswith(pl.MORNING_CLOSER)

    def test_nothing_is_said_twice_and_nothing_is_lost(self):
        lay = pl.plan_layout(_items(), 4)
        spoken = " ".join([lay.morning] + [d.text for d in lay.details])
        for text in (LOCAL, TOPICS, COMMUTE):
            for sentence in pl.split_sentences(text):
                assert spoken.count(sentence) == 1, sentence
        assert "Nothing new that we found on Apple this week." in spoken
        assert spoken.count("Tesla opens a battery plant") == 1
        # Their own labels are not said again under Mira's turn.
        assert "Now, the sports you follow" not in lay.morning
        assert spoken.count("Your stocks.") == 1

    def test_commute_follows_at_once_and_the_rest_spreads_between_shows(self):
        lay = pl.plan_layout(_items(), 4)
        gaps = {d.key: d.gap for d in lay.details}
        assert gaps["commute"] == 0
        assert sorted(g for k, g in gaps.items() if k != "commute") == [1, 2, 3]
        assert "sports" not in gaps        # short enough to be said whole

    def test_more_rests_than_gaps_round_robin(self):
        lay = pl.plan_layout(_items(), 2)
        assert {d.gap for d in lay.details if d.key != "commute"} == {1}

    def test_every_detail_names_its_setting(self):
        for d in pl.plan_layout(_items(), 4).details:
            assert d.text.split(".")[0].lower().startswith(("back to", "more"))

    def test_a_piece_with_no_headline_plays_whole_later_with_its_turn(self):
        long_first = ("The Vancouver Sun reports that council, after a debate that ran "
                      "for more than six hours and drew over two hundred speakers from "
                      "across the city and the region, including residents, business owners, "
                      "planners and two former mayors who spoke against it, voted "
                      "narrowly to approve the plan. "
                      "Construction is expected to begin in the spring and finish in 2029.")
        lay = pl.plan_layout([pl.Item("local_1", "local", "Your Vancouver brief",
                                      long_first, "Vancouver")], 3)
        assert lay.morning == ""
        (d,) = lay.details
        assert d.gap == 1 and d.text == f"In Vancouver. {long_first}"

    def test_stocks_headline_is_the_first_story(self):
        lay = pl.plan_layout([pl.Item("markets", "markets", "m", MARKETS)], 3)
        assert "Your stocks. On Tesla, from MAG 7 Daily: Tesla opens a battery plant in Nevada." in lay.morning
        (d,) = lay.details
        assert d.text.startswith("Back to your stocks. Nvidia filed its quarterly report")

    def test_no_model_words(self):
        """Every word spoken is the pieces' own or the module's fixed turns."""
        lay = pl.plan_layout(_items(), 4)
        allowed = set(_words(" ".join([LOCAL, TOPICS, SPORTS, MARKETS, COMMUTE])))
        allowed |= set(_words(" ".join([
            pl.MORNING_OPENER, pl.MORNING_CLOSER, "In Vancouver. On your commute. "
            "On your topics. Your sports. Your stocks. Back to Vancouver for a moment. "
            "More on your commute. Back to your topics. More from the sports you follow. "
            "Back to your stocks."])))
        spoken = " ".join([lay.morning] + [d.text for d in lay.details])
        assert set(_words(spoken)) <= allowed


class TestChapters:
    def test_between_rows_sit_before_their_handoff_and_subchapters_survive(self):
        spec = validate_spec({"token": TOKEN, "shows": ["tesla", "spacex", "mag7"]})
        segs = [Segment(slug=s, show_name=s.upper(), episode_num=1, episode_title="t",
                        hook=f"{s} hook", date="2026-12-16", audio_url="",
                        content="", digest_dir=ROOT, transcript_path=None,
                        music_intro_offset=0.0) for s in ("a", "b", "c")]
        d = {"intro": 5, "seg_a": 100, "seg_b": 100, "seg_c": 100,
             "handoff_1": 4, "handoff_2": 4, "signoff": 6}
        between = {0: [("Your morning", 20), ("Your commute", 8)],
                   1: [("Your topics", 15)], 2: [("Your Vancouver brief", 12)]}
        subs = {"b": [("B story two", 50.0)]}
        rows = personal_chapter_pieces(spec, segs, d, subs, between=between)
        titles = [t for t, _ in rows]
        assert titles == ["Good morning from Mira", "Your morning", "Your commute",
                          "A — a hook", "Your topics", "B — b hook", "B story two",
                          "Your Vancouver brief", "C — c hook", "Sign-off"]
        assert sum(x for _, x in rows) == pytest.approx(sum(d.values()) + 55)
        assert dict(rows)["B — b hook"] == pytest.approx(4 + 50)

    def test_no_between_is_byte_identical(self):
        spec = validate_spec({"token": TOKEN, "shows": ["tesla", "spacex"]})
        segs = [Segment(slug=s, show_name=s, episode_num=1, episode_title="t", hook="h",
                        date="2026-12-16", audio_url="", content="", digest_dir=ROOT,
                        transcript_path=None, music_intro_offset=0.0) for s in "ab"]
        d = {"intro": 5, "topics": 9, "seg_a": 50, "seg_b": 50, "handoff_1": 3,
             "signoff": 4}
        assert personal_chapter_pieces(spec, segs, d, {}) == personal_chapter_pieces(
            spec, segs, d, {}, between={})


def _audio(path, secs):
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i",
                    f"sine=frequency=300:duration={secs}", "-ar", "44100", "-ac", "2",
                    "-c:a", "libmp3lame", "-q:a", "2", str(path)],
                   check=True, capture_output=True)


def _builder():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "build_personal_feeds_layout", ROOT / "scripts" / "build_personal_feeds.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Client:
    def __init__(self):
        self.objects = {}

    def get_object(self, Bucket, Key):
        if Key in self.objects:
            return {"Body": io.BytesIO(self.objects[Key])}
        raise KeyError(Key)

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[Key] = Body

    def delete_object(self, Bucket, Key):
        self.objects.pop(Key, None)


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
@pytest.mark.parametrize("fmt", ["show", "classic"])
def test_end_to_end_edition(tmp_path, monkeypatch, fmt):
    mod = _builder()
    monkeypatch.delenv("GROK_API_KEY", raising=False)
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    mod._STORIES.clear()
    mod._SILENCES.clear()
    monkeypatch.setattr(mod, "_tts", lambda text, dest: _audio(dest, 2))
    monkeypatch.setattr(mod, "generate_commute", lambda spec, d: COMMUTE)
    monkeypatch.setattr(mod, "generate_local_briefs",
                        lambda spec, d, commute_ran=False: [("Vancouver", LOCAL)])
    monkeypatch.setattr(mod, "generate_topics_brief", lambda spec, d: TOPICS)
    monkeypatch.setattr(mod, "generate_sports", lambda spec, desk: SPORTS)
    monkeypatch.setattr(mod.pstocks, "spoken_segment", lambda *a, **k: (MARKETS, [
        {"title": "Tesla opens a battery plant", "source": "Reuters", "date": "2026-12-16",
         "url": "https://example.com/plant", "kind": "news"}]))

    segs, cache = {}, {}
    for i, slug in enumerate(("tesla", "spacex", "mag7")):
        cache[slug] = tmp_path / f"{slug}.mp3"
        _audio(cache[slug], 20)
        segs[slug] = Segment(
            slug=slug, show_name=f"Show {i}", episode_num=1,
            episode_title=f"Ep 1: Story number {i} lands today",
            hook=f"Story number {i} lands today", date="2026-12-16",
            audio_url=f"https://audio.example/{slug}.mp3",
            content=f"> **Story number {i} lands today**\n", digest_dir=tmp_path,
            transcript_path=None, music_intro_offset=0.0)
    client = _Client()
    spec = validate_spec({"token": TOKEN, "shows": ["tesla", "spacex", "mag7"],
                          "tier": "personal_local", "cities": ["Vancouver"],
                          "topics": ["AI policy"], "sports": ["Vancouver Canucks"],
                          "addons": ["markets", "sports", "traffic"]})
    ok = mod.build_for_spec(spec, dt.date(2026, 12, 16), segs, cache, client,
                            dry_run=False, sting=None, fmt=fmt)
    assert ok
    chapters = json.loads(client.objects[f"personal/{TOKEN}/chapters_20261216.json"])
    titles = [c["title"] for c in chapters["chapters"]]
    cues = json.loads(client.objects[f"personal/{TOKEN}/transcript_20261216.json"])
    bodies = [c["body"] for c in cues["segments"] if c["speaker"] == "Mira"]
    spoken = " ".join(bodies)
    state = json.loads(client.objects[f"personal/{TOKEN}/episodes.json"])
    row = state["episodes"][-1]
    assert chapters["chapters"][-1]["endTime"] == pytest.approx(
        row["duration_seconds"], abs=0.5)
    if fmt == "classic":
        assert "Your morning" not in titles
        assert titles.index("Your Vancouver brief") < titles.index("Your topics") \
            < titles.index("Show 0 — Story number 0 lands today")
        assert spoken.count("CBC News reports") == 1
        return
    first_show = titles.index("Show 0 — Story number 0 lands today")
    assert titles.index("Your morning") < first_show
    assert titles.index("Your commute") < first_show
    # The rest of the brief, topics and markets come back between shows.
    for title in ("Your Vancouver brief", "Your topics", "Your stocks"):
        assert titles.index(title) > first_show, title
    # Every sentence is heard exactly once.
    for text in (LOCAL, TOPICS, COMMUTE):
        for sentence in pl.split_sentences(text):
            assert spoken.count(sentence) == 1, sentence
    # Transcript order matches the chapters: the morning cue precedes a show.
    first_body = next(b for b in bodies if b.startswith(pl.MORNING_OPENER))
    assert "Expect rain" in first_body
    # The links behind the stock news, with GDELT's citation, and the date a
    # weekly or monthly member last heard it.
    assert "https://example.com/plant" in row["notes_html"]
    assert "gdeltproject.org" in row["notes_html"] and "gdeltproject.org" in row["description"]
    assert state["stocks_heard"] == "2026-12-16"
    # The notes still credit the outlets the researched pieces named.
    assert "CBC News" in row["notes_html"] and "Reuters" in row["notes_html"]
