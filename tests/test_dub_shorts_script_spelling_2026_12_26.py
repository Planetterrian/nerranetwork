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
    as_read, correct_words, letters_from_sounds, unknown_names, written_passage)
from engine.spoken_numbers import french_number, french_number_value, russian_number_value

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
        ("Первая ступень Б-1995 выполнила", "Первая ступень Бэ тысяча девяносто пять выполнила",
         "Первая ступень Б-1095 выполнила"),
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


class TestFrenchFigures:
    @pytest.mark.parametrize("heard,script,want", [
        ("à 169°C, elle", "à cent soixante-dix-neuf degrés Celsius, elle", "à 179°C, elle"),
        ("prévue en de 2017, pour", "prévue en deux mille vingt-sept, pour", "prévue en 2027, pour"),
        ("le B-1413 est", "le B mille quatre-vingt-treize est", "le B-1093 est"),
        ("vol USSF-484, 14, est", "vol USSF quatre cent quatre-vingt-quatorze, est", "vol USSF-494, est"),
        ("rayon de 142,69 unités", "rayon de cent quarante-deux virgule soixante-dix-neuf unités",
         "rayon de 142,79 unités"),
        ("il y a 5 en 3 lancements", "il y a cinquante-trois lancements", "il y a 53 lancements"),
        ("sa 19e mission", "sa cent vingt-neuvième mission", "sa 129e mission"),
        ("le propulsor 24, prêt", "le propulseur vingt-quatre, prêt", "le propulseur 24, prêt"),
        ("la mission NRWL 53, hier", "la mission NROL-53, hier", "la mission NROL-53, hier"),
        ("autour de trappist 1 et", "autour de TRAPPIST-1 et", "autour de TRAPPIST-1 et"),
        ("action SPC X monte", "action S-P-C-X monte", "action SPCX monte"),
        # Right as it was heard, a time, or two numbers side by side.
        ("le 143e lancement", "le cent quarante-troisième lancement", "le 143e lancement"),
        ("à 151 $ et 77 cents", "à cent cinquante et un dollars et soixante-dix-sept cents",
         "à 151 $ et 77 cents"),
        ("les 21 et 22 décembre", "les vingt et un et vingt-deux décembre", "les 21 et 22 décembre"),
        ("à 1h36, elle", "à une heure trente-six, elle", "à 1h36, elle"),
        ("la galaxie NGC1792 forme", "la galaxie NGC dix-sept quatre-vingt-douze forme",
         "la galaxie NGC1792 forme"),
    ])
    def test_what_is_shown(self, heard, script, want):
        assert _fix(heard, script, "fr") == want


class TestANameWithItsNumber:
    """«Шэнджоу 23» was corrected to «Шэньчжоу-двадцать 3»: the script writes a
    name's number out on a hyphen, and only half of it was read as a number."""

    @pytest.mark.parametrize("heard,script,lang,want", [
        ("на корабле Шэнджоу 23 в", "на корабле Шэньчжоу-двадцать три в", "ru", "на корабле Шэньчжоу-23 в"),
        ("проб тянь Вень два у", "проб Тяньвэнь-два у", "ru", "проб Тяньвэнь-2 у"),
        ("миссия Чан Е7 и", "миссия Чанъэ-семь и", "ru", "миссия Чанъэ-7 и"),
        ("в океане. АТС-1001. По", "в океане. АТСН-сто один. По", "ru", "в океане. АТСН-101. По"),
        ("захоронены плутонни 244, Еот 129, Гавни 182 и Кюри 247. Проект",
         "захоронены плутоний-двести сорок четыре, йод-сто двадцать девять, гафний-сто "
         "восемьдесят два и кюрий-двести сорок семь. Проект", "ru",
         "захоронены плутоний-244, йод-129, гафний-182 и кюрий-247. Проект"),
        ("что куча 4 и трон уйдёт", "что «Ку-четыре и-трон» уйдёт", "ru", "что Q4 и-трон уйдёт"),
        ("vers la 1 00028 et", "vers la mi-deux mille vingt-huit et", "fr", "vers la mi-2028 et"),
        ("selon le Crew 13, qui", "selon le Crew-treize, qui", "fr", "selon le Crew-13, qui"),
        # Whisper heard no number at all, or broke the name in another place.
        ("la modèle fruit à plus", "la Model 3 à plus", "fr", "la Model 3 à plus"),
        ("de Chen Zouvain III lundi", "de Shenzhou-23 lundi", "fr", "de Shenzhou-23 lundi"),
        ("selon Kim Balmusk, sur", "selon Kimbal Musk, sur", "fr", "selon Kimbal Musk, sur"),
        # A word beside a figure is a word: the first one of every episode.
        ("épisode 297. Hobo suit de", "épisode 297. Hubble suit de", "fr", "épisode 297. Hubble suit de"),
        ("Умеркурия 2 новых", "У Меркурия два новых", "ru", "У Меркурия 2 новых"),
        # Already right, and in the letters a viewer knows.
        ("ракета Falcon 9 смыса Канаверал", "ракета Фалкон-девять с мыса Канаверал", "ru",
         "ракета Falcon 9 с мыса Канаверал"),
        ("на AI-4, как", "на Эй-Ай-четыре, как", "ru", "на AI-4, как"),
        ("точке L2. Спящие", "точке эль-два. Спящие", "ru", "точке L2. Спящие"),
        ("спутник S-4-0-1-3-3 и", "спутник эс-четыре-ноль-один-три-три и", "ru", "спутник S-4-0-1-3-3 и"),
    ])
    def test_what_is_shown(self, heard, script, lang, want):
        assert _fix(heard, script, lang) == want

    @pytest.mark.parametrize("text", [
        "во-первых, один-два пуска", "кто-то один из-за двух", "quatre-vingt-dix-sept et vingt et un",
        "le vice-Premier ministre en avant-première", "a-t-il cent dollars",
    ])
    def test_a_hyphen_is_not_always_a_name(self, text):
        assert as_read(text) == text


class TestNoFigureWasSaid:
    """A French script writes a name in its own letters, so a figure heard
    where it has no number is a word misheard."""

    @pytest.mark.parametrize("heard,script,want", [
        ("selon Universe 2D. Le", "selon Universe Today. Le", "selon Universe Today. Le"),
        ("utilisée à 20 d'un berg pour", "utilisée à Vandenberg pour", "utilisée à Vandenberg pour"),
        ("candidat planète 9 au", "candidat planète naine au", "candidat planète naine au"),
        ("en phase 1-2 ont", "en phase un-deux ont", "en phase 1-2 ont"),
        ("le formulaire 8K de", "le formulaire huit-K de", "le formulaire 8K de"),
    ])
    def test_what_is_shown(self, heard, script, want):
        assert _fix(heard, script, "fr") == want


class TestSignsAndAccents:
    @pytest.mark.parametrize("heard,script,want", [
        # A sign after its figure is shorter than the word and as good.
        ("de 25 % des", "de vingt-cinq pour cent des", "de 25 % des"),
        ("à 3675 $ et", "à trois mille six cent soixante-cinq dollars et", "à 3665 $ et"),
        ("à 124 m de", "à cent vingt-quatre mètres de", "à 124 m de"),
        # But it was another word, or no figure stands before it.
        ("dollars et 49 $ sur", "dollars et quarante-neuf cents sur", "dollars et 49 cents sur"),
        ("de chaque $ de", "de chaque dollar de", "de chaque dollar de"),
        # The same word but for its accents.
        ("comme l'à rapporté Reuters où CNN", "comme l'a rapporté Reuters ou CNN",
         "comme l'a rapporté Reuters ou CNN"),
        ("aux Etats-Unis, a Paris", "aux États-Unis, à Paris", "aux États-Unis, à Paris"),
    ])
    def test_french(self, heard, script, want):
        assert _fix(heard, script, "fr") == want

    def test_russian(self):
        """«все» and «всё» are two words, «миссии» and «миссий» two cases; a
        stress mark is for the voice."""
        assert _fix("Все еще ждет миссии и ион", "Всё ещё ждёт миссий и ио\u0301н", "ru") == (
            "Всё ещё ждёт миссий и ион")


class TestFrenchNumberWords:
    def test_every_number_a_script_writes_is_read_back(self):
        from engine.translate import french_cardinal
        assert [n for n in range(10000)
                if french_number_value(french_cardinal(n).split()) != n] == []

    @pytest.mark.parametrize("words,want", [
        ("deux virgule quatre-vingt-treize kelvins", ("2,93", 3, False)),
        ("zéro virgule zéro cinq", ("0,05", 4, False)),
        ("vingt et unième vol", ("21", 3, True)),
        ("quatre millions quatorze mille observées", ("4014000", 4, False)),
        ("six cents millions de", ("600", 2, False)),   # Whisper writes the word
        ("dix-huit zéro huit", ("18", 1, False)),       # 1808, said in halves
        ("quinze cents", ("15", 1, False)),             # after the dollars
        ("Starship vole", (None, 0, False)),
    ])
    def test_where_a_number_ends(self, words, want):
        assert french_number(words.split()) == want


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
