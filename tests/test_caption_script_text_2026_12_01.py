"""Caption text spelled the way the script spells it (Dec 1 2026).

engine/caption_text.py: the long-form caption track (and the Shorts'
burned-in captions) took Whisper's words verbatim, so the network's own name
reached viewers as "Narin" / "Narra" / "Narrow" and Teslarati as "Tesla
Roddy". Names now take the reader script's spelling; timings never move.
"""

import json
from pathlib import Path

import pytest

from engine import caption_text as ct

ROOT = Path(__file__).resolve().parent.parent


def _tx(tmp_path, words):
    segs, t = [], 0.0
    ws = []
    for w in words:
        ws.append({"word": w, "start": t, "end": t + 0.3})
        t += 0.3
    segs.append({"start": 0.0, "end": t, "text": " ".join(words), "words": ws})
    p = tmp_path / "x_transcript.json"
    p.write_text(json.dumps({"language": "en", "segments": segs}))
    return p


class TestNamesTakeTheScriptSpelling:
    def test_network_name_and_outlet(self):
        script = "It's one of the Nerra Network's briefings, Teslarati reports."
        words = ["It's", "one", "of", "the", "Narin", "Network's", "briefings,",
                 "Tesla", "Roddy", "reports."]
        out, swaps = ct.correct_words(words, script)
        assert "Nerra" in out and "Teslarati" in out
        assert len(out) == len(words) and out[8] == ""

    def test_web_address(self):
        script = "All free at nerranetwork.com."
        words = ["All", "free", "at", "NarinNetwork", ".com."]
        out, _ = ct.correct_words(words, script)
        assert out[3] == "nerranetwork.com."

    def test_plain_words_and_numbers_are_whispers(self):
        script = "It rose nine hundred twenty million dollars in the quarter."
        words = ["It", "rose", "$920", "million", "and", "the", "quarter."]
        out, swaps = ct.correct_words(words, script)
        assert out == words and swaps == []

    def test_a_sentence_opening_capital_is_not_a_name(self):
        script = "The rally ended. Do the numbers hold?"
        words = ["The", "rally", "ended.", "due", "the", "numbers", "hold?"]
        out, _ = ct.correct_words(words, script)
        assert out[3] == "due"

    def test_spelled_letters_and_possessives_are_left(self):
        assert ct.correct_words(["TSLA", "rose"], "T S L A rose")[0] == ["TSLA", "rose"]
        assert ct.correct_words(["Tesla's", "fleet"], "Tesla fleet")[0] == ["Tesla's", "fleet"]


class TestCaptionCopy:
    def test_timings_kept_and_run_folded(self, tmp_path):
        p = _tx(tmp_path, ["per", "Tesla", "Roddy", "today."])
        out, n = ct.captioned_transcript(p, "per Teslarati today.", tmp_path / "o")
        assert n == 1 and out != p
        seg = json.loads(Path(out).read_text())["segments"][0]
        assert [w["word"] for w in seg["words"]] == ["per", "Teslarati", "today."]
        assert seg["words"][1]["start"] == 0.3 and abs(seg["words"][1]["end"] - 0.9) < 1e-9
        assert seg["text"] == "per Teslarati today."

    def test_no_script_or_no_swap_returns_the_original(self, tmp_path):
        p = _tx(tmp_path, ["per", "Teslarati"])
        assert ct.captioned_transcript(p, None)[0] == p
        assert ct.captioned_transcript(p, "per Teslarati")[0] == p

    def test_a_broken_file_never_raises(self, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("{not json")
        assert ct.captioned_transcript(bad, "Nerra")[0] == bad


class TestWiring:
    def test_every_caption_builder_reads_the_caption_copy(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert "_caption_tx(transcript_path)," in src
        # The Short's two caption styles, its number cards since Dec 28, and the
        # words those are named from since Dec 30.
        assert src.count("_caption_tx(_src_tx),") == 4
        assert 'getattr(config.youtube, "caption_script_text", True)' in src

    def test_switch_and_metric(self):
        from engine.config import YouTubeConfig
        assert YouTubeConfig().caption_script_text is True
        pipe = (ROOT / "engine" / "pipeline.py").read_text(encoding="utf-8")
        assert '"caption_names_respelled"' in pipe


class TestAccentedNames:
    """Dec 2 2026: the first caption day shipped "Montr al", "ric Duhaime"
    and "Jyv skyl" (an ASCII-only token split every accented word)."""

    def test_an_accent_never_splits_a_word(self):
        from engine.caption_text import correct_words
        script = "Montréal and Éric Duhaime met in Jyväskylä."
        words = [" Montreal", " and", " Eric", " Duhame", " met", " in", " Javascula."]
        out, swaps = correct_words(words, script)
        assert swaps == [("Duhame", "Duhaime"), ("Javascula.", "Jyväskylä.")]
        # Whisper's unaccented spelling reads the same: left as it is.
        assert out[0] == " Montreal" and out[2] == " Eric"
        assert not any("Montr al" in w or w.strip() == "ric" for w in out)


class TestNamesWithANumberOrAShapeOfTheirOwn:
    """Dec 28 2026: "Tencent's high 4.1 flash" was Tencent's Hy4.1 Flash, and
    the network's own Omni View was captioned "OmniView" 40 times in two weeks."""

    @pytest.mark.parametrize("heard, script, want", [
        (["Tencent's", " high", " 4", ".1", " flash"], "Tencent's Hy4.1 Flash",
         "Tencent's Hy4.1 Flash"),
        (["the", " Quen", " 3", " team"], "the Qwen3 team", "the Qwen3 team"),
        (["the", " Climethal", " 111", " trial"], "the CLIMB THAL-111 trial",
         "the CLIMB THAL-111 trial"),
        (["and", " Changya", " 7,", " due"], "and Chang'e-7, due", "and Chang'e-7, due"),
        # A maker's code needs no capital, but keeps the ones a listener wrote.
        (["and", " I.O.2,", " which"], "and io2, which", "and io2, which"),
        (["the", " Gemini", " 4", " Pro", " tier"], "the gemini-4-pro tier", "the Gemini 4 Pro tier"),
    ])
    def test_a_name_that_carries_a_number(self, heard, script, want):
        out, _ = ct.correct_words(heard, script)
        assert len(out) == len(heard) and "".join(out) == want

    def test_a_number_is_whispers_and_never_changed_by_a_name(self):
        for heard, script in ((["paid", " $920", " million"], "paid nine hundred twenty million"),
                              (["the", " Quen", " 2", " team"], "the Qwen3 team"),
                              (["in", " 5", " billion"], "in 5B")):
            assert ct.correct_words(heard, script)[0] == heard

    @pytest.mark.parametrize("heard, script, want", [
        (["With", " chat", " GPT,", " you"], "With ChatGPT, you", "With ChatGPT, you"),
        (["on", " OmniView."], "on Omni View.", "on Omni View."),
        (["a", " glp", " -1", " drug"], "a GLP-1 drug", "a GLP-1 drug"),
        (["a", " GLP1", " drug"], "a GLP-1 drug", "a GLP-1 drug"),
        (["ask", " chatgpt's", " team"], "ask ChatGPT's team", "ask ChatGPT's team"),
        (["at", " T", " -S", " -L", " -A,", " up"], "at TSLA, up", "at TSLA, up"),
        (["25", " satellites", " for", " starlink", " group", " 313."],
         "25 satellites for Starlink Group 3-13.", "25 satellites for Starlink Group 313."),
        (["a", " super", " heavy", " booster,", " heavy", " lift"],
         "a Super Heavy booster, heavy lift", "a Super Heavy booster, heavy lift"),
    ])
    def test_a_name_keeps_its_own_shape(self, heard, script, want):
        out, _ = ct.correct_words(heard, script)
        assert len(out) == len(heard) and "".join(out) == want

    @pytest.mark.parametrize("heard, script", [
        (["the", " U", " .S.", " fleet"], "the US fleet"),
        (["the", " US", " fleet"], "the U.S. fleet"),
        (["the", " S", " &P", " 500"], "the S&P 500"),
        (["the", " S", " &P", " -TSX", " index"], "the S&P/TSX index"),
        (["in", " C++", " code"], "in C++ code"),
        (["says", " Antonio", " Guterres"], "says António Guterres"),
        (["what", " the", " commission", " said"], "what The commission said"),
        (["NASA's", " rover"], "NASA’s rover"),
    ])
    def test_what_only_looks_different_stays(self, heard, script):
        assert ct.correct_words(heard, script)[0] == heard

    def test_a_name_with_its_number_in_a_dub(self):
        heard = ["avec", " chat", " GPT", " et", " Quen", " 3"]
        assert ct.correct_words(heard, "avec ChatGPT et Qwen3", "fr")[0] == [
            "avec", " ChatGPT", "", " et", " Qwen3", ""]

    def test_a_dub_gets_its_capitals_back_on_names_alone(self):
        """A word the script writes both ways keeps the way it was heard, and
        a quotation's first word is no name."""
        heard = ["спутники", " старлинк", " и", " луна,", " а", " луна", " «да»"]
        script = "спутники Старлинк и Луна, а луна. «Да», и ещё"
        assert "".join(ct.correct_words(heard, script, "ru")[0]) == (
            "спутники Старлинк и луна, а луна «да»")
