"""Dub Shorts read the written script's names and numbers (Dec 26 2026).

@NerraRU draws about half the network's YouTube views, nearly all from
Shorts, and its window Shorts were titled from Whisper's hearing of the dub:
«…стоит 1990 долларов» for a $29,990 car, «Президент Косымжом Артакайев».
"""
from pathlib import Path

import pytest

from engine import ru_dub
from engine import translate as tr
from engine.caption_text import (
    as_read, correct_words, letters_from_sounds, russian_number_value, unknown_names,
    written_passage)

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = (
    "Президент Касым-Жомарт Токаев в тот же день встретился с Джаредом Айзекманом. "
    "Речь шла о совместных запусках с космодрома в две тысячи двадцать седьмом году.\n"
    "Первые покупатели Киберкаба уже выходят вперёд за двадцать девять тысяч "
    "девятьсот девяносто долларов за двухместную машину без руля и педалей."
)
HEARD = ("Президент Косымжом Артакайев в тот же день встретился с Джаредом "
         "Айзикманом. Речь шла о совместных запусках с космодрома в 2027 году.")


def _fix(heard: str, script: str, lang: str) -> str:
    words = [(" " if i else "") + w for i, w in enumerate(heard.split())]
    return " ".join("".join(correct_words(words, script, lang)[0]).split())


class TestWhatAViewerReads:
    @pytest.mark.parametrize("heard,script,lang,want", [
        # Whisper had the brand right; the script only sounds it out.
        ("компания SpaceX готовит пуск", "компания Спейс-Экс готовит пуск", "ru", "компания SpaceX готовит пуск"),
        ("данные NASA говорят", "данные НАСА говорят", "ru", "данные NASA говорят"),
        ("версия FSD вышла", "версия Эф-Эс-Ди вышла", "ru", "версия FSD вышла"),
        # Whisper misheard it: the acronym, not its sounds.
        ("версия ФСД, вышла", "версия Эф-Эс-Ди вышла", "ru", "версия FSD, вышла"),
        ("снимок GWST показал", "снимок Джей-Дабл-Ю-Эс-Ти показал", "ru", "снимок JWST показал"),
        ("le GPL, a dit", "le J-P-L a dit", "fr", "le JPL, a dit"),
        ("selon FIS.org, le", "selon Phys point org le", "fr", "selon Phys.org, le"),
        # A name only the script has right.
        ("в районе моями, где", "в районе Майами где", "ru", "в районе Майами, где"),
    ])
    def test_dub_spelling(self, heard, script, lang, want):
        assert _fix(heard, script, lang) == want

    def test_english_is_unchanged(self):
        assert correct_words(["per", "Tesla", "Roddy"], "per Teslarati")[0] == ["per", "Teslarati", ""]

    def test_letter_names(self):
        assert letters_from_sounds("Эс-Пи-Си-Экс") == "SPCX"
        assert letters_from_sounds("Дабл-Ю") is None or letters_from_sounds("Дабл-Ю") == "W"
        assert letters_from_sounds("X-A-I") == "xAI"
        for word in ("Спейс-Экс", "Марс-один", "Касым-Жомарт", "Falcon-9", "Тесла"):
            assert letters_from_sounds(word) is None


class TestTheShowsOwnLine:
    """Dec 28 2026: "Это Тесла Short-Stime, выпуск 700-8" stood under the first
    seconds of the Russian Tesla Shorts. In December's 203 dub tracks that say
    it, the line with the show's name and the number was wrong in 87."""

    @pytest.mark.parametrize("heard,script,lang,want", [
        ("Это Тесла Short-Stime, выпуск 700-8. Европа меняет",
         "Это «Тесла Шортс Тайм», выпуск семьсот восьмой.\n\nЕвропа меняет", "ru",
         "Это Tesla Shorts Time, выпуск 708. Европа меняет"),
        ("Эта Тесла short-stime выпуска 704. Продажи",
         "Это «Тесла Шортс Тайм», выпуск семьсот четвёртый.\n\nПродажи", "ru",
         "Это Tesla Shorts Time, выпуск 704. Продажи"),
        ("Это SpaceX Daily, выпуск 200 второй. Старт",
         "Это «Спейс-Экс Дейли», выпуск двести второй.\n\nСтарт", "ru",
         "Это SpaceX Daily, выпуск 202. Старт"),
        ("Это Планеттерриан дейли, выпуск 280-7. Новый",
         "Это «Планеттерриан Дейли», выпуск двести восемьдесят седьмой.\n\nНовый", "ru",
         "Это Planetterrian Daily, выпуск 287. Новый"),
        ("Ici Space XDaily, épisode 188. Une fusée",
         "Ici Space X Daily, épisode cent quatre-vingt-dix-huit.\n\nDes fusées", "fr",
         "Ici SpaceX Daily, épisode 198. Des fusées"),
        ("Ici Tesla Shortstime, épisode 684. Des",
         "Ici Tesla Shorts Time, épisode six cent quatre-vingt-quatre.\n\nDes", "fr",
         "Ici Tesla Shorts Time, épisode 684. Des"),
    ])
    def test_it_reads_as_it_is_written(self, heard, script, lang, want):
        assert _fix(heard, script, lang) == want

    def test_a_translated_name_stays_translated(self):
        line = "Это «Захватывающие рубежи», выпуск двести девяносто седьмой."
        assert as_read(line) == "Это «Захватывающие рубежи», выпуск 297."

    def test_every_sounded_name_is_one_the_dub_is_given(self):
        given = {n.strip("«»") for names in tr.DUB_SHOW_NAMES.values() for n in names.values()}
        assert set(tr.DUB_SHOW_NAMES_ON_SCREEN) - given == {"Планеттерриан Дейли"}
        assert {n for n in given if n.startswith(("Тесла", "Спейс", "Space X"))} \
            <= set(tr.DUB_SHOW_NAMES_ON_SCREEN)


class TestAddressesAndLetters:
    @pytest.mark.parametrize("heard,script,lang,want", [
        ("сообщает ФИС.org, что", "сообщает физ точка орг, что", "ru", "сообщает Phys.org, что"),
        ("на нерранетворк точка ком. Пока", "на нерранетворк точка ком.\nПока", "ru",
         "на nerranetwork.com. Пока"),
        # Whisper's own form of an address is the right one.
        ("сообщает на X.com, что", "сообщает на икс точка ком, что", "ru", "сообщает на X.com, что"),
        ("selon MLQ point IA, le", "selon M-L-Q point AI, le", "fr", "selon MLQ.ai, le"),
        # The sign between two words of one run stays.
        ("selon FIS.org. C'est qu'à étudiés", "selon Phys point org. Ces cas étudiés", "fr",
         "selon Phys.org. Ces cas étudiés"),
        ("les règles de l'UNU pour", "les règles de l'O-N-U pour", "fr", "les règles de l'ONU pour"),
        ("les règles de l'O-N-U pour", "les règles de l'O-N-U pour", "fr", "les règles de l'ONU pour"),
        ("версия эф-эс-ди вышла", "версия Эф-Эс-Ди вышла", "ru", "версия FSD вышла"),
    ])
    def test_on_screen(self, heard, script, lang, want):
        assert _fix(heard, script, lang) == want

    def test_letters_in_four_slots_become_one_word(self):
        words = [" le", " T", "-S", "-L", "-A,", " monte"]
        out, _ = correct_words(words, "le T-S-L-A, monte", "fr")
        assert out == [" le", " TSLA,", "", "", "", " monte"]

    def test_a_number_before_the_ending_is_no_host(self):
        said = "selon planet quatre cinq huit neuf point org, comme"
        assert as_read(said) == said

    def test_two_letters_and_other_words_are_left(self):
        for text in ("la lune I-O brille", "ай-ай, больно", "le week-end de l'Agri-Tesla"):
            assert _fix(text, text, "fr") == text


class TestRussianNumbers:
    @pytest.mark.parametrize("words,value", [
        ("двадцать девять тысяч девятьсот девяносто", 29990),
        ("восьми тысяч восьмисот сорока семи", 8847),
        ("сто девять тысяч девятьсот девяносто", 109990),
        ("тысяча", 1000), ("семнадцать", 17), ("сорока девяти", 49),
        ("пять двадцать", None), ("тысяча тысяча", None), ("девятнадцать два", None),
        ("две тысячи двадцать восьмом", 2028), ("четырьмястами", 400), ("пять десятых", None),
    ])
    def test_value(self, words, value):
        assert russian_number_value(words.split()) == value

    @pytest.mark.parametrize("heard,script,want", [
        ("уже за 29 1990 долларов", "уже за двадцать девять тысяч девятьсот девяносто долларов",
         "уже за 29 990 долларов"),
        ("всего 18 миллионов лет", "всего семнадцать миллионов лет", "всего 17 миллионов лет"),
        ("на протяжении 40-9 лет", "на протяжении сорока девяти лет", "на протяжении 49 лет"),
        ("более 700 тысячамен уже", "более семисот тысяч имён уже", "более 700 тысяч имён уже"),
        # Dec 28 2026: one Russian episode in three gave a year of the news wrong.
        ("запуск в 2008 году", "запуск в две тысячи двадцать восьмом году", "запуск в 2028 году"),
        ("с 2007-го строят", "с две тысячи двадцать седьмого строят", "с 2027-го строят"),
        ("всего 60-50 тонн", "всего шестистах пятидесяти тонн", "всего 650 тонн"),
        ("ещё 24-1272 звёздам", "ещё двадцати четырём тысячам двумстам семидесяти двум звёздам",
         "ещё 24 272 звёздам"),
        ("около 70 млрд долларов", "около семь десятых миллиарда долларов", "около 0,7 млрд долларов"),
        ("в двух целых 50-х процента", "в двух целых пяти десятых процента",
         "в двух целых пяти десятых процента"),
        ("скорость 8,847 км", "скорость восемь тысяч восемьсот сорок семь км", "скорость 8847 км"),
        ("выросла на 49%, до", "выросла на ноль целых сорок девять сотых процента, до",
         "выросла на 0,49%, до"),
        ("на площадке 39A. Апирации с", "на площадке тридцать девять А. Операции с",
         "на площадке 39A. Операции с"),
        # Right as it was heard, or two numbers side by side.
        ("группа 31-2 летит", "группа тридцать один-два летит", "группа 31-2 летит"),
        ("версия 2.26.42.3 и новее", "версия две тысячи двадцать шесть точка сорок два точка три и новее",
         "версия 2.26.42.3 и новее"),
        ("в 23,47 по", "в двадцать три часа сорок семь по", "в 23,47 по"),
        ("в 10-44 утра", "в десять сорок четыре утра", "в 10-44 утра"),
        ("на 70-90% выше", "на семьдесят девяносто процентов выше", "на 70-90% выше"),
        ("по 144.76, выше", "по сто сорок четыре доллара семьдесят шесть центов, выше", "по 144.76, выше"),
        ("декабря 1970 года", "декабря тысяча девятьсот семидесятого года", "декабря 1970 года"),
        ("в 2036 году", "в две тысячи тридцать шестом году", "в 2036 году"),
        ("смещение 3,74 внутри", "смещение три целых семьдесят четыре сотых внутри", "смещение 3,74 внутри"),
    ])
    def test_on_screen(self, heard, script, want):
        assert _fix(heard, script, "ru") == want


class TestADubIsItsScriptReadAloud:
    """Dec 28 2026: in 200 dubs of December some ten Russian and sixteen French
    words an episode were still not the ones the voice had read."""

    @pytest.mark.parametrize("heard,script,lang,want", [
        ("нейроны. Уживотных получивших", "нейроны. У животных, получивших", "ru",
         "нейроны. У животных получивших"),
        ("измерения. Острономы нашли", "измерения. Астрономы нашли", "ru", "измерения. Астрономы нашли"),
        ("это люди, они машины решают", "это люди, а не машины, решают", "ru",
         "это люди, а не машины решают"),
        ("после инсульта у Мышей лучше", "после инсульта у мышей лучше", "ru",
         "после инсульта у мышей лучше"),
        ("расширить доступ Киберкабу и", "расширить доступ к Киберкабу и", "ru",
         "расширить доступ к Киберкабу и"),
        ("les net charge par ciel ici", "les nettes charges partielles ici", "fr",
         "les nettes charges partielles ici"),
        ("dans la vie de la vie. Ensuite", "dans des tunnels de lave vides. Ensuite", "fr",
         "dans des tunnels de lave vides. Ensuite"),
        ("Ces les changements restent", "Ces changements restent", "fr", "Ces changements restent"),
        ("les protéines en des nucléoles", "les protéines en forme. Des nucléoles", "fr",
         "les protéines en forme des nucléoles"),
        # What is written shorter than it is said, or in Latin letters, stays.
        ("le Dr. Martin et", "le docteur Martin et", "fr", "le Dr. Martin et"),
        ("Iris II, la", "Iris deux, la", "fr", "Iris II, la"),
        ("сообщил Universe Today вчера", "сообщил Юниверс тудей вчера", "ru",
         "сообщил Universe Today вчера"),
        ("на 5 км выше", "на пять километров выше", "ru", "на 5 км выше"),
    ])
    def test_what_is_shown(self, heard, script, lang, want):
        assert _fix(heard, script, lang) == want

    def test_a_passage_the_script_does_not_have_stays(self):
        heard = "и последнее слово этот голос создан искусственным интеллектом для вас сегодня же и всё"
        assert _fix(heard, "и последнее слово и всё", "ru") == heard


class TestFrenchNumbersThatGoOn:
    @pytest.mark.parametrize("heard,script", [
        ("le 143e lancement", "le cent quarante-troisième lancement"),
        ("à 151 $ et 77 cents", "à cent cinquante et un dollars et soixante-dix-sept cents"),
        ("les 21 et 22 décembre", "les vingt et un et vingt-deux décembre"),
    ])
    def test_left_alone(self, heard, script):
        assert _fix(heard, script, "fr") == heard


class TestTitles:
    def test_the_passage_the_moment_was_read_from(self):
        got = written_passage(HEARD, SCRIPT)
        assert got.startswith("Президент Касым-Жомарт Токаев") and "Киберкаба" not in got
        assert written_passage("совсем другой текст про погоду и урожай яблок", SCRIPT) == ""
        assert written_passage(HEARD, "") == ""

    def test_names_only_the_machine_heard(self):
        assert unknown_names("Встреча: Косымжом Артакайев и NASA", SCRIPT) == ["Косымжом", "Артакайев"]
        assert unknown_names("Встреча Касым-Жомарта Токаева с Джаредом Айзекманом", SCRIPT) == []
        assert unknown_names("Встреча Косымжома", "") == []

    @pytest.mark.parametrize("headline, script, want", [
        # Dec 28 2026, its first day: the first two were refused, and two of
        # three Russian Shorts went out under another story's title.
        ("Учёные построили модель звёздной пыли на Луне",
         "Удары метеоритов вмешивают звёздную пыль в лунный грунт.", []),
        ("Заменителями соли пользовались в США лишь 2,5% взрослых",
         "Взрослые в Соединённых Штатах пользовались заменителями соли редко.", []),
        ("Экипаж вернулся с МКС после 200 суток",
         "Экипаж вернулся с Международной космической станции через двести суток.", []),
        ("Завод получит до 10 ГВт к 2028 году",
         "Завод получит до десяти гигаватт к две тысячи двадцать восьмому году.", []),
        ("Учёные сказали ПБС о спутниках",
         "Учёные рассказали телеканалу о полумиллионе спутников.", ["ПБС"]),
        ("Компания купила Кюрсор за 60 млрд", "Компания купила Cursor за шестьдесят миллиардов.",
         ["Кюрсор"]),
    ])
    def test_a_name_in_other_letters_or_another_case_is_no_stranger(self, headline, script, want):
        assert unknown_names(headline, script, script) == want

    def test_by_sound_a_latin_name_is_known(self):
        script = "Телескоп Hubble получил новые спектры."
        assert unknown_names("Телескоп Хаббл получил спектры", script) == ["Хаббл"]
        assert unknown_names("Телескоп Хаббл получил спектры", script, by_sound=True) == []
        assert unknown_names("Телескоп Гершель получил спектры", script, by_sound=True) == ["Гершель"]

    def test_a_refused_title_is_asked_for_once_more(self, monkeypatch):
        prompts = []
        answers = ["Президент Косымжом Артакайев встретился с главой NASA",
                   "Президент Токаев обсудил с Айзекманом совместные запуски"]

        def _gen(prompt, *a):
            prompts.append(prompt)
            return answers[len(prompts) - 1]
        monkeypatch.setattr(tr, "_generate", _gen)
        out = ru_dub._window_short_headline(HEARD, "Президент", "ru", 70, script=SCRIPT)
        assert out == answers[1] and len(prompts) == 2
        assert "Косымжом, Артакайев" in prompts[1] and "Косымжом" not in prompts[0].split("written")[1]

    def test_the_model_is_shown_the_written_sentences(self, monkeypatch):
        seen = {}

        def _gen(prompt, model, max_tokens):
            seen["p"] = prompt
            return "Президент Токаев обсудил с Айзекманом совместные запуски"
        monkeypatch.setattr(tr, "_generate", _gen)
        out = ru_dub._window_short_headline(HEARD, "Президент", "ru", 70, script=SCRIPT)
        assert out == "Президент Токаев обсудил с Айзекманом совместные запуски"
        assert "Касым-Жомарт Токаев" in seen["p"] and "is RIGHT" in seen["p"]

    def test_a_title_naming_nobody_in_the_script_is_refused(self, monkeypatch):
        monkeypatch.setattr(tr, "_generate", lambda *a: "Президент Косымжом Артакайев встретился с главой NASA")
        assert ru_dub._window_short_headline(
            HEARD, "Президент Косымжом Артакайев встретился с Джаредом Айзикманом.",
            "ru", 70, script=SCRIPT) == ""

    def test_without_a_script_the_prompt_is_as_before(self, monkeypatch):
        seen = {}
        monkeypatch.setattr(tr, "_generate", lambda p, *a: seen.setdefault("p", p) and "Готовый заголовок про запуски")
        ru_dub._window_short_headline(HEARD, "Президент", "ru", 70)
        assert "is RIGHT" not in seen["p"]


@pytest.mark.parametrize("name", ["ru_dub.py", "lang_dub.py"])
def test_the_shorts_read_the_respelled_transcript(name):
    """Respelled before the windows are chosen, so titles and burned-in
    captions carry it, and only once."""
    src = (ROOT / "engine" / name).read_text(encoding="utf-8")
    assert src.count("dub_caption_transcript(") == 1
    assert src.index("dub_caption_transcript(") < src.index("windows = pick_top_n_engaging_windows(")
    assert "script=_dub_script" in src
