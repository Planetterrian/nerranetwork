"""Dec 27 2026: why half the long videos had no "Coming up" list.

Of the 523 English long renders from Nov 9 to Dec 26, 256 had no card: 78 were
shows with no spoken map, 65 the map-cut test arm (the map is out of the video
on purpose), 27 maps later work already finds, and 86 real misses. The misses
were one item over a single row dropping the whole card, and maps the shared
detector refuses (no sequencing word, or a "says" / "reported" in them).

Every map below is one an episode spoke.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import long_form_cards as lfc  # noqa: E402
from engine import short_furniture as sf  # noqa: E402
from engine import video as v  # noqa: E402

HOOK = "Something large happened in the news this morning and it matters."
STORY = "The agency published the figures on Tuesday morning. They cover the last four quarters."


def _script(*opening, show="Omni View", episode="264", later=()):
    return "\n\n".join([HOOK, f"This is {show}, episode {episode}.", *opening, STORY,
                        *later, "That is the last story told."])


def _transcript(script):
    """Whisper-shaped words, 0.4 s each with a pause between lines."""
    t, segments = 0.0, []
    for line in script.split("\n\n"):
        words = []
        for w in line.split():
            words.append({"word": " " + w, "start": round(t, 2), "end": round(t + 0.35, 2)})
            t += 0.4
        segments.append({"start": words[0]["start"], "end": words[-1]["end"],
                         "text": line, "words": words})
        t += 0.6
    return {"segments": segments}


def _card(*opening, later=()):
    script = _script(*opening, later=later)
    card = lfc.rundown_card(script, script, _transcript(script))
    return [t for _, t in card.items] if card else None


def _items(text):
    got = lfc.rundown_items(text)
    return [t for t, _ in got] if got else None


LONG_ITEM = "Falcon radar missions from Florida and Super Heavy Booster 24 headed for Kennedy"


class TestALongItemTakesTwoRows:
    def test_one_long_item_no_longer_drops_the_card(self):
        assert _card(LONG_ITEM + " come next, then the Counterpoint, the AI front, and an "
                     "engineering deep dive.") == [
            LONG_ITEM, "The Counterpoint", "The AI front", "An engineering deep dive"]
        assert _items("After that, Saskatchewan farm soil that produced a new tuberculosis "
                      "compound, gut signals Stanford linked to aging brains, and birds that "
                      "treat their feathers with ants, plus Spotlight.")[0] == \
            "Saskatchewan farm soil that produced a new tuberculosis compound"

    def test_the_rows_keep_every_word_and_both_fit(self):
        from engine.titles import RUNDOWN_ITEM_MAX, rundown_rows
        rows = rundown_rows(LONG_ITEM)
        assert len(rows) == 2 and " ".join(rows) == LONG_ITEM
        assert all(len(r) <= RUNDOWN_ITEM_MAX for r in rows)
        assert rundown_rows("A phone cut in Taiz") == ["A phone cut in Taiz"]
        assert rundown_rows("") == []

    def test_the_second_row_is_drawn_under_the_first_with_it(self):
        chain, _ = v._long_form_overlays_stage("[0:v]", {
            "rundown": (8.0, 18.0, "COMING UP", [(8.0, LONG_ITEM), (12.0, "The Counterpoint")])})
        assert "Falcon radar missions from Florida and'" in chain
        assert "Super Heavy Booster 24 headed for Kennedy'" in chain
        assert chain.count("enable='between(t,8.00,18.05)'") == 3  # label and both rows
        assert f"x={v._RUNDOWN_X + v._RUNDOWN_WRAP_INDENT}:" in chain

    def test_a_card_of_one_row_items_is_drawn_as_before(self):
        chain, _ = v._long_form_overlays_stage("[0:v]", {
            "rundown": (8.0, 18.0, "COMING UP", [(8.0, "One story"), (12.0, "Another story")])})
        top = int((1080 - (60 + 2 * v._RUNDOWN_LINE_H)) / 2)
        assert f"x={v._RUNDOWN_X}:y={top + 60}:" in chain
        assert f"x={v._RUNDOWN_X}:y={top + 60 + v._RUNDOWN_LINE_H}:" in chain
        assert chain.count("drawtext=") == 3

    def test_seven_stories_fit_and_nine_do_not(self):
        assert len(_items(
            "After that vote, a holiday truce that still lacks shared dates, a factory blast "
            "outside Belgrade, and a phone cut in Taiz, then a payment-firm breach, a sea "
            "return to Myanmar, a Beirut standoff, and a plain look at where card data "
            "actually sits.")) == 7
        assert _items(", ".join(f"story number {n}" for n in range(9)) + ".") is None


class TestWordsThatAreNotStories:
    @pytest.mark.parametrize("text,first", [
        ("After Phoenix, Nvidia's missed filing, Beijing's export warning, and two new site "
         "filings.", "Nvidia's missed filing"),
        ("Still ahead: a Kenyan court and a US health pact, a one-vote miss in eastern "
         "Germany, and an arrest in Sydney.", "A Kenyan court and a US health pact"),
        ("On the way: the Deep Dive on how a chat changes its answer, a to-do app that talks "
         "to ChatGPT and Claude, and Quick Bits.",
         "The Deep Dive on how a chat changes its answer"),
        # It named a story after pointing back; that story was left off.
        ("After that comes a halt to flights across the United States, a funding emergency in "
         "Sudan, and pension anger on Europe's streets.",
         "A halt to flights across the United States"),
    ])
    def test_a_lead_in_is_not_an_item(self, text, first):
        assert _items(text)[0] == first

    def test_a_trailing_verb_is_not_part_of_the_item(self):
        assert _items("An entropy rule for black hole mergers, a Cosmic Deep Dive, and possible "
                      "twin black holes in a distant galaxy sit just ahead.")[-1] == \
            "Possible twin black holes in a distant galaxy"

    def test_this_weeks_launches_is_a_story(self):
        assert "This week's launches" in _items(
            "A satellite authorization, the lockup release, and this week's launches follow, "
            "with an engineering deep dive.")

    def test_later_inside_a_clause_is_not_a_break(self):
        assert "Crop fires caught later in the afternoon" in _items(
            "Candidate moons in Orion, Europe's vote on flying its own crews, and crop fires "
            "caught later in the afternoon.")

    def test_half_a_clause_is_never_an_item(self):
        assert _items("A US blacklist, Australia's plan to sue, then how Google, Amazon and "
                      "Microsoft are trying to put agents into daily operations.") is None


#: Maps with no sequencing word, or with a "reported" in them, and the lines
#: that told two of their stories later in the same episode.
UNCUED = [
    ("Vandenberg flies a classified payload, a Starlink satellite is falling, and the "
     "engineering angle on Falcon 9 recovery versus Super Heavy catch.",
     ("A Falcon 9 lifted a classified payload from Vandenberg before dawn.",
      "The Starlink satellite is falling out of orbit on its own.")),
    ("China's coming flight slate, Europe's crew vehicle, and an air-breathing thruster sit next.",
     ()),
    ("After the rack, an open coding model, a reported federal stake, and a factory plan, then "
     "the case against orbit, a deskside cluster built around a Meta model, and the calendar.",
     ()),
    ("Both Starship stages are in the refurb bays, Falcon 9 returns at Vandenberg, and Starlink "
     "Mobile reaches Seychelles, then Counterpoint.",
     ()),
    ("Hubble is tracing hydrogen flowing from a planet toward its star, the Artemis III stack is "
     "rolling toward the pad, and rings around other worlds can outshine their planets.",
     ("Hubble watched hydrogen flow from the planet to its star for eleven hours.",
      "The Artemis III stack left the assembly building on Friday.",
      "Rings can outshine the planets they circle.")),
]
#: First story lines with commas in them, from openings with no map.
NOT_MAPS = [
    "In two thousand nine, ADM Elektrik began mounting special life platforms on distribution "
    "poles in Söke, Aydın, to give white storks safe nesting sites away from live conductors.",
    "CityNews has a Canada Pulse Insights poll, done only for that station and OMNI, with the "
    "civic vote just over a week off.",
    "New York is now the first American city to regulate last-mile delivery. Its council passed "
    "the act on Thursday, and the Financial Times says the measure, backed by the mayor, will "
    "require delivery operators to hold a license.",
    "El Gordo, as the cluster is nicknamed, contains two colliding regions that are still merging.",
    # Three whole items and an "and", and nothing in the episode tells them
    # again: Beginners Ep195, Vancouver Ep024.
    "GPT 4 is a chat program from the company OpenAI that writes, answers questions, and helps "
    "with schoolwork.",
    "David Eby spent Thursday in Surrey, his fifth stop there this campaign, and Global News "
    "carried the transit pledge.",
]


class TestMapsTheSharedDetectorMisses:
    @pytest.mark.parametrize("line,later", UNCUED)
    def test_the_card_and_the_hook_short_both_find_it(self, line, later):
        """Until Dec 28 2026 the card alone did, and the Short read the day's
        other stories before its own (Fascinating Frontiers Ep297, a tenth of
        December's news episodes)."""
        assert len(_card(line, later=later) or ()) >= 3
        assert sf.map_line_range(_script(line, later=later)) == (2, 3)

    @pytest.mark.parametrize("line", NOT_MAPS)
    def test_a_story_is_not_a_map(self, line):
        assert _card(line) is None
        assert sf.map_line_range(_script(line)) is None

    def test_a_list_nobody_tells_again_is_not_a_map(self):
        line, later = UNCUED[-1]
        assert sf.map_line_range(_script(line)) is None
        assert sf.map_line_range(_script(line, later=later[:1])) is None

    def test_the_leads_own_list_is_not_a_map(self):
        """The line shares more with the hook than the line after it does, so
        it is the lead story, told in a sentence with commas."""
        lead = ("Voters in Tamil Nadu chose five new members, West Bengal chose one more, and "
                "Assam chose its seat in the Lok Sabha.")
        later = ("In Tamil Nadu five new members won.", "West Bengal chose one from the Congress.")
        hook = "Voters in Tamil Nadu, West Bengal and Assam chose new members on Friday."
        script = _script(lead, later=later)
        assert sf.map_line_range(script) == (2, 3)
        assert sf.map_line_range(script.replace(HOOK, hook)) is None

    def test_the_map_is_one_line_and_the_story_after_it_stays(self):
        """Of 868 maps since Oct 20 the search ran on into the next line five
        times; four of those were the lead's own first lines (Planetterrian
        Ep281, Beginners Ep271)."""
        line = ("MIT particles in dystrophic muscle, cardiovascular risk after breast cancer, and "
                "LDL lowering in young adults, with Spotlight and a Science Deep Dive.")
        story = ("Researchers, in Nature Aging, constructed three weighted scores from samples "
                 "taken in midlife and late life, then checked those scores in a held-out group.")
        assert sf.map_line_range(_script(line, story)) == (2, 3)
        assert _card(line, story) == [
            "MIT particles in dystrophic muscle", "Cardiovascular risk after breast cancer",
            "LDL lowering in young adults", "Spotlight and a Science Deep Dive"]
        # A short "Then ..." line still finishes the map.
        assert sf.map_line_range(_script(line, "Then the deep dive.")) == (2, 4)


class TestAMissingCardSaysWhy:
    def _files(self, tmp_path, script, transcript=None, reader=True):
        stem = tmp_path / "Show_Ep001_20261227"
        Path(f"{stem}_tts.txt").write_text(script, encoding="utf-8")
        if reader:
            Path(f"{stem}_reader.txt").write_text(script, encoding="utf-8")
        tx = Path(f"{stem}_transcript.json")
        tx.write_text(json.dumps(transcript or _transcript(script)), encoding="utf-8")
        return tx

    def test_each_cause_has_its_own_word(self, tmp_path):
        why = lfc.rundown_absent_reason
        assert why(self._files(tmp_path, _script())) == "no_map"
        assert why(self._files(tmp_path, _script(
            "We'll run the upgrade filter, a simulated hold, and the supply calendar, then "
            "Portfolio Performance."))) == "map_not_listable"
        assert why(self._files(tmp_path, _script(UNCUED[1][0]),
                               _transcript("Nothing here matches."))) == "map_not_timed"
        assert why(tmp_path / "gone_transcript.json") == "no_script"
        assert why(None) == "no_script"

    def _run(self, tx, result):
        import run_show
        config = SimpleNamespace(
            slug="spacex", audio=SimpleNamespace(voice_intro_delay=0.0),
            youtube=SimpleNamespace(long_form_rundown_card=True, long_form_subscribe_pill=False))
        run_show._long_form_overlays(config, transcript_path=tx, episode_s=600, result=result)
        return result

    def test_the_render_records_it(self, tmp_path):
        got = self._run(self._files(tmp_path, _script()), {})
        assert got == {"long_form_rundown_items": 0, "long_form_rundown_absent": "no_map"}
        got = self._run(self._files(tmp_path, _script(UNCUED[1][0])), {})
        assert got == {"long_form_rundown_items": 3}
        # The map-cut arm took the map out of the video on purpose.
        got = self._run(self._files(tmp_path, _script()), {"long_form_map_cut_s": 8.2})
        assert got["long_form_rundown_absent"] == "map_cut"

    def test_the_metric_is_on_the_allowlist(self):
        src = (ROOT / "engine" / "pipeline.py").read_text(encoding="utf-8")
        assert 'metrics.record("long_form_rundown_absent"' in src
