"""Dec 28 2026: a caption takes the script's words where they sound the same.

"cord or" was shown while the voice said corridor, "Keeve" for Kyiv beside a
number, and the English half of a Russian lesson came out in Russian letters
(«Репит авторми» for "Repeat after me").
"""

import json
from pathlib import Path

import pytest

from engine import caption_text as ct
from engine.captions import join_split_text, merge_split_words, transcript_to_srt
from engine.same_sounds import alike, is_lesson, lay_over, sounds


def shown(heard, script, lang=None):
    out, _ = ct.correct_words(heard, script, lang)
    assert len(out) == len(heard)
    return join_split_text(" ".join(w.strip() for w in out if w.strip()))


class TestSounds:
    @pytest.mark.parametrize("heard, written", [
        ("cord or", "corridor"), ("weight", "wait"), ("wrote", "rode"),
        ("Falox era", "Phylloxera"), ("Репит авторми", "Repeat after me"),
        ("Шта, нен, ай", "shtah-NIH"), ("stop", "stopped"),
        ("and", "in"), ("In", "an"),
    ])
    def test_the_same_to_the_ear(self, heard, written):
        assert alike(heard.split(), written.split())

    @pytest.mark.parametrize("heard, written", [
        ("and", "the"), ("truth", "truce"), ("a", "the"), ("he said", "she knew"),
    ])
    def test_not_the_same(self, heard, written):
        assert not alike(heard.split(), written.split())

    def test_vowels_and_breaks_do_not_count(self):
        assert sounds("cord or") == sounds("Corridor") == sounds("кордор")


class TestOrdinaryWords:
    def test_a_word_heard_as_others(self):
        assert shown(["down", " the", " cord", " or,", " past"],
                     "down the corridor past") == "down the corridor, past"

    def test_a_word_that_sounds_otherwise_stays_as_heard(self):
        heard = ["by", " a", " harbour"]
        assert ct.correct_words(heard, "by the harbour")[0] == heard

    def test_the_little_word_the_machine_cannot_tell_apart(self):
        """In every sign-off: "I'm Patrick and Vancouver"."""
        assert shown(["I'm", " Patrick", " and", " Vancouver."],
                     "I'm Patrick in Vancouver.") == "I'm Patrick in Vancouver."

    def test_a_figure_stays_a_figure(self):
        heard = ["about", " 8", ",300", " stations"]
        assert ct.correct_words(heard, "about eighty-three hundred stations")[0] == heard

    def test_a_possessive_is_no_reason(self):
        heard = ["the", " Teslas", " here"]
        assert ct.correct_words(heard, "the Tesla here")[0] == heard

    def test_every_word_keeps_its_own_time(self):
        out, swaps = ct.correct_words(
            ["in", " Molotok", " Machka", " again"], "in Mala Tokmachka again")
        assert out == ["in", " Mala", " Tokmachka", " again"]
        assert swaps == [("Molotok Machka", "Mala Tokmachka")]

    def test_the_scripts_comma_inside_a_run_and_whispers_at_its_end(self):
        assert shown(["in", " Venetia,", " Zapparizia,", " and"],
                     "in Vinnytsia, Zaporizhzhia and") == "in Vinnytsia, Zaporizhzhia, and"

    def test_a_dub_reads_as_its_script_is_written(self):
        assert shown(["les", " pores", " du", " fer"], "les barres du fer", "fr") == \
            "les barres du fer"
        # A ticker, its letters set apart for the voice.
        assert shown(["la", " tesse", " elle", " monte"], "la T S L monte", "fr") == "la TSL monte"


class TestNumbersBesideNames:
    @pytest.mark.parametrize("heard, script, want", [
        (["on", " the", " 28.", " Veer's", " saw"], "on the twenty-eighth VIIRS saw",
         "on the 28. VIIRS saw"),
        (["by", " John", " Assoff", " 8", ".8%", " ahead"],
         "by Jon Ossoff eight point eight percent ahead", "by Jon Ossoff 8.8% ahead"),
    ])
    def test_the_name_is_corrected_and_the_number_kept(self, heard, script, want):
        assert shown(heard, script) == want

    @pytest.mark.parametrize("heard, script", [
        (["since", " mid", " -2002", " or"], "since mid-two thousand two or"),
        (["OpenAI's", " GPT", " 6", ".3", " Astra"], "OpenAI's GPT-six point three Astra"),
    ])
    def test_a_number_inside_a_name_is_left_whole(self, heard, script):
        assert ct.correct_words(heard, script)[0] == heard


class TestWhispersOwnSigns:
    def test_a_capital_the_script_does_not_have(self):
        assert shown(["while", " Crude", " Oil", " rose."],
                     "while crude oil rose") == "while crude oil rose."

    def test_a_capital_that_opens_a_sentence_stays(self):
        heard = ["It", " rose.", " Crude", " fell."]
        assert ct.correct_words(heard, "It rose, crude fell.")[0] == heard

    def test_a_hyphen_the_script_does_not_have(self):
        assert shown(["This", " is", " top", "-world", " news"],
                     "This is Top World News") == "This is Top World News"


# Привет, Русский! Ep084, 85-94 s, as Whisper wrote it.
HEARD = ("У меня есть красные носки. А и вред сокс. Мэм орехук. Носки. Кисфою нос. "
         "Носокс фою тос. Репит авторми. Наски. Нэкст из шапка.").split()
LESSON = """У меня есть красные носки.

I have red socks.

Memory hook: “Nose-key” — keys for your nose? No, socks for your toes!

Repeat after me: nas-KEE.

Next is шапка."""


class TestALessonInTwoLanguages:
    def test_each_word_stands_where_it_was_heard(self):
        laid = lay_over(HEARD, LESSON)
        assert len(laid) == len(HEARD)
        text = " ".join(filter(None, laid))
        assert text == " ".join(LESSON.split())
        at = {word: i for i, word in enumerate(HEARD)}
        assert laid[at["Мэм"]].startswith("Memory")
        assert laid[at["Носки."]].startswith("“Nose-key”")
        assert laid[at["Репит"]].startswith("Repeat")
        assert laid[at["Наски."]] == "nas-KEE."

    def test_the_captions_use_it(self):
        assert is_lesson(LESSON)
        assert shown(HEARD, LESSON) == " ".join(LESSON.split())

    def test_a_line_added_to_the_audio_stays_as_heard(self):
        added = "Дорогие друзья, приходите завтра слушать новый выпуск.".split()
        assert lay_over(HEARD + added, LESSON)[-len(added):] == added

    def test_another_text_is_refused(self):
        other = "Погода сегодня хорошая, и мы гуляем в парке до самого вечера.".split()
        assert lay_over(other, LESSON) is None

    def test_a_russian_show_with_english_names_is_no_lesson(self):
        assert not is_lesson("Сегодня мы говорим о том, как открыть счёт TFSA в Канаде, "
                             "и почему банк RBC берёт комиссию за перевод.")
        assert not is_lesson("Repeat after me: do you remember what it means?")


class TestFrenchCaptions:
    def test_the_word_after_an_elision(self):
        assert join_split_text("de l 'objet, qu 'il s 'est") == "de l'objet, qu'il s'est"
        assert join_split_text("he said 'yes' to it") == "he said 'yes' to it"
        words = [{"word": " d", "start": 1.0, "end": 1.1},
                 {"word": " 'astrophysique", "start": 1.1, "end": 2.0}]
        assert merge_split_words(words) == [
            {"word": "d'astrophysique", "start": 1.0, "end": 2.0}]

    def test_a_number_ends_where_its_sentence_does(self):
        """Fascinating Frontiers Ep295's French Short said "épisode 215"."""
        heard = ["Voici", " l", "'épisode", " 215.", " Une", " équipe"]
        script = "Voici l'épisode deux cent quatre-vingt-quinze. Une équipe"
        assert "295." in shown(heard, script, "fr")


class TestADubAtAGlance:
    """What the machine and its script both write out for the voice."""

    @pytest.mark.parametrize("lang, said, want", [
        ("ru", "при двух целых девяноста трёх сотых кельвина", "при 2,93 кельвина"),
        ("ru", "После трёх с половиной лет задержек.", "После 3,5 лет задержек."),
        ("ru", "свыше трёхсот тысяч юаней", "свыше 300 000 юаней"),
        ("ru", "свели к девятистам семидесяти девяти, а затем", "свели к 979, а затем"),
        ("ru", "на конец две тысячи тридцать первого года", "на конец 2031 года"),
        ("fr", "de cent quarante mille deux cent cinquante-neuf femmes", "de 140 259 femmes"),
    ])
    def test_a_long_number_is_a_figure(self, lang, said, want):
        assert shown([" " + w for w in said.split()], said, lang) == want

    @pytest.mark.parametrize("lang, said", [
        ("ru", "отзыва двух миллионов, двухсот тысяч автомобилей"),
        ("ru", "более одной тысячи 500 точек"),
        ("ru", "в один и восемь десятых миллиарда миль"),
        ("ru", "двадцать первый век"),
        ("ru", "две машины и три ракеты"),
        ("fr", "2 millions trois cent mille voitures"),
    ])
    def test_a_piece_of_a_number_is_left_alone(self, lang, said):
        assert shown([" " + w for w in said.split()], said, lang) == said

    def test_a_figure_stands_where_its_number_begins(self):
        heard = [" около", " десяти", " целых", " четырех", " десятых", " миллиарда"]
        out, swaps = ct.correct_words(
            heard, "около десяти целых четырёх десятых миллиарда", "ru")
        assert out == [" около", " 10,4", "", "", "", " миллиарда"]
        assert ("десяти целых четырёх десятых", "10,4") in swaps

    def test_a_brand_is_written_as_itself(self):
        said = "Спейс-Экс вывела группу Старлинг, а БИД ждёт."
        assert shown([" " + w for w in said.split()], said, "ru") == \
            "SpaceX вывела группу Starlink, а BYD ждёт."

    def test_letters_heard_one_by_one_are_one_word(self):
        """«Эйч-Ти Авто» came back as "H" + ".T" + ".A" + ".F" + ".то,"."""
        heard = [" сообщает", " H", ".T", ".A", ".F", ".то,", " цена", " выросла"]
        assert shown(heard, "сообщает Эйч-Ти Авто, цена выросла", "ru") == \
            "сообщает HT Авто, цена выросла"
        heard = [" selon", " la", " S", ".E.,", " puis"]
        assert shown(heard, "selon l'A-S-E, puis", "fr") == "selon l'ASE, puis"


class TestCaptionTiming:
    def test_a_long_segments_cues_follow_their_words(self, tmp_path):
        """Two cues shared a segment's time evenly, wherever the pause was."""
        first = [f"alpha{n:02d}" for n in range(21)]    # 21 words fill one box
        second = [f"gamma{n:02d}" for n in range(6)]
        words, at = [], 0.0
        for n, word in enumerate(first + second):
            at += 6.0 if n == len(first) else 0.4
            words.append({"word": " " + word, "start": at, "end": at + 0.3})
        src = tmp_path / "t.json"
        src.write_text(json.dumps({"segments": [{
            "start": words[0]["start"], "end": words[-1]["end"],
            "text": " ".join(first + second), "words": words}]}))
        srt = transcript_to_srt(src, tmp_path / "t.srt").read_text()
        cues = [c.split("\n") for c in srt.strip().split("\n\n")]
        assert len(cues) == 2
        opens = cues[1][2].split()[0]
        start = next(w["start"] for w in words if w["word"].strip() == opens)
        shown_at = cues[1][1].split(" --> ")[0].replace(",", ".").split(":")
        assert float(shown_at[2]) == pytest.approx(start, abs=0.002)

    def test_words_that_share_a_slot_light_up_in_turn(self, tmp_path):
        src = tmp_path / "ep_transcript.json"
        words = [{"word": " " + w if n else w, "start": float(n), "end": n + 1.0}
                 for n, w in enumerate(HEARD)]
        src.write_text(json.dumps({"segments": [
            {"start": 0.0, "end": float(len(HEARD)), "text": " ".join(HEARD),
             "words": words}]}))
        out, count = ct.captioned_transcript(src, LESSON)
        seg = json.loads(out.read_text())["segments"][0]
        assert count and seg["text"] == " ".join(LESSON.split())
        assert all(" " not in w["word"].strip() for w in seg["words"])
        starts = [w["start"] for w in seg["words"]]
        assert starts == sorted(starts)
        assert json.loads(src.read_text())["segments"][0]["text"] == " ".join(HEARD)


class TestThePublishedTranscript:
    """The file podcast apps show beside the audio reads as the captions do."""

    def _files(self, tmp_path):
        words = [{"word": " " + w, "start": n / 2, "end": n / 2 + 0.4}
                 for n, w in enumerate(["missiles", "hit", "Keeve.", "Crews", "worked."])]
        tx = tmp_path / "ep_transcript.json"
        tx.write_text(json.dumps({"segments": [
            {"start": 0.0, "end": 1.4, "text": "missiles hit Keeve.", "words": words[:3]},
            {"start": 1.5, "end": 2.4, "text": "Crews worked.", "words": words[3:]}]}))
        vtt = tmp_path / "ep_transcript.vtt"
        vtt.write_text("WEBVTT\n\nas heard\n")
        return vtt, tx

    def test_it_takes_the_scripts_words_and_keeps_the_times(self, tmp_path):
        vtt, tx = self._files(tmp_path)
        before = tx.read_text()
        assert ct.vtt_as_written(vtt, tx, "missiles hit Kyiv. Crews worked.") == 1
        text = vtt.read_text()
        assert "missiles hit Kyiv." in text and "Crews worked." in text
        assert "00:00:01.500 --> 00:00:02.400" in text
        assert tx.read_text() == before

    def test_any_doubt_leaves_the_file_alone(self, tmp_path):
        vtt, tx = self._files(tmp_path)
        assert ct.vtt_as_written(vtt, tx, "missiles hit Keeve. Crews worked.") == 0
        assert ct.vtt_as_written(vtt, tmp_path / "missing.json", "hit Kyiv") == 0
        assert vtt.read_text() == "WEBVTT\n\nas heard\n"

    def test_the_runner_writes_it_before_the_feed_links_it(self):
        src = (Path(__file__).resolve().parents[1] / "run_show.py").read_text(encoding="utf-8")
        assert 0 < src.index("vtt_as_written(") < src.index("transcript_vtt_url=transcript_vtt_url")
