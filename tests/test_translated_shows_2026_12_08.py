"""Translated shows review (Dec 8 2026).

Review: ``docs/reviews/translated_shows_review_2026_12_08.md``. Two weeks of
Russian and French dubs (Nov 24 - Dec 7) and the two native Russian shows,
read as a native speaker would. The guards below pin the fixes; none of them
calls a model or the network.
"""

from __future__ import annotations

import datetime as dt
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from engine import translate

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Overrides never rewrite a word inside a longer Latin name
# ---------------------------------------------------------------------------

class TestOverridesKeepLatinNames:
    @pytest.mark.parametrize("name", [
        "Drive Tesla Canada", "Not A Tesla App", "Tesla Machining Technologies",
    ])
    def test_a_name_with_the_brand_inside_stays_whole(self, name):
        assert translate.apply_overrides(f"по данным {name}", "ru") == f"по данным {name}"

    def test_the_brand_alone_is_still_spelled(self):
        assert translate.apply_overrides("Tesla запустит", "ru") == "Тесла запустит"

    def test_the_show_name_has_its_own_spelling(self):
        assert (translate.apply_overrides("Это Tesla Shorts Time.", "ru")
                == "Это «Тесла Шортс Тайм».")

    def test_the_spaced_forms_the_english_script_writes_are_keys(self):
        # The TTS script writes "Space X", "T S L A", "Ess Pee See Ex";
        # the unspaced keys never matched it.
        out = translate.apply_overrides("Space X и T S L A, Ess Pee See Ex", "ru")
        assert out == "Спейс-Экс и Ти-Эс-Эл-Эй, Эс-Пи-Си-Экс"
        assert translate.apply_overrides("Ess Pee See Ex a clôturé", "fr") == "S-P-C-X a clôturé"

    def test_the_host_is_cyrillic_in_russian(self):
        assert translate.apply_overrides("Я Patrick, я в Ванкувере.", "ru") == "Я Патрик, я в Ванкувере."


# ---------------------------------------------------------------------------
# The identity line and the disclosure are written, not re-translated
# ---------------------------------------------------------------------------

EN = (
    "Shanghai built its five millionth Tesla.\n\n"
    "This is Tesla Shorts Time, episode six hundred eighty-eight.\n\n"
    "The first story.\n\n"
    "This episode used AI voice synthesis of my voice — editorial selection "
    "and analysis are my own.\n"
)
RU = (
    "Шанхай выпустил пятимиллионную Теслу.\n\n"
    "Это «Тесла Шортс Тайм», эпизод шестьсот восемьдесят восемь.\n\n"
    "Первая история.\n\n"
    "В этом выпуске использован синтез моего голоса искусственным интеллектом — "
    "отбор и анализ мои.\n"
)
FR = (
    "Shanghai a assemblé sa cinq millionième Tesla.\n\n"
    "C'est Tesla Shorts Time, épisode six cent quatre-vingt-huit.\n\n"
    "La première histoire.\n\n"
    "Cet épisode a utilisé une synthèse vocale par I A de ma voix — la "
    "sélection éditoriale et l'analyse sont les miennes.\n"
)


class TestFixedLines:
    def test_russian_identity_and_disclosure(self):
        from engine.brand import DUB_DISCLOSURE
        out = translate.localize_fixed_lines(RU, "ru", EN)
        assert "Это «Тесла Шортс Тайм», выпуск шестьсот восемьдесят восьмой." in out
        assert DUB_DISCLOSURE["ru"]["spoken"] in out
        assert out.count("\n") == RU.count("\n")
        assert "Первая история." in out

    def test_french_identity_and_disclosure(self):
        from engine.brand import DUB_DISCLOSURE
        out = translate.localize_fixed_lines(FR, "fr", EN)
        assert "Ici Tesla Shorts Time, épisode six cent quatre-vingt-huit." in out
        assert DUB_DISCLOSURE["fr"]["spoken"] in out

    def test_the_disclosure_says_it_is_a_translation(self):
        from engine.brand import DUB_DISCLOSURE
        assert "переведён" in DUB_DISCLOSURE["ru"]["spoken"]
        assert "traduit" in DUB_DISCLOSURE["fr"]["spoken"]
        assert "переведён" in DUB_DISCLOSURE["ru"]["feed"]
        assert "traduit" in DUB_DISCLOSURE["fr"]["feed"]

    def test_a_drifted_line_count_still_finds_the_lines(self):
        drifted = RU.replace("Первая история.", "Первая.\n\nИстория.")
        out = translate.localize_fixed_lines(drifted, "ru", EN)
        assert "выпуск шестьсот восемьдесят восьмой" in out
        assert "Первая.\n\nИстория." in out

    def test_a_joined_line_is_never_rewritten(self):
        joined = RU.replace(
            "\n\nВ этом выпуске",
            " Спасибо, что слушали, до завтра, и не забудьте поставить оценку "
            "в приложении, это очень помогает шоу расти. В этом выпуске")
        out = translate.localize_fixed_lines(joined, "ru", EN)
        assert "Спасибо, что слушали" in out

    def test_an_unknown_show_keeps_the_model_line(self):
        en = EN.replace("Tesla Shorts Time", "Some Other Show")
        out = translate.localize_fixed_lines(RU, "ru", en)
        assert "эпизод шестьсот восемьдесят восемь" in out

    def test_other_languages_untouched(self):
        assert translate.localize_fixed_lines("任何", "zh", EN) == "任何"


class TestNumberWords:
    @pytest.mark.parametrize("words,n", [
        ("six hundred eighty-eight", 688), ("eighty", 80),
        ("one hundred eighty-five", 185), ("two hundred seventy-six", 276),
        ("one thousand two hundred", 1200),
    ])
    def test_english(self, words, n):
        assert translate.english_words_to_int(words) == n

    def test_english_rejects_what_it_cannot_read(self):
        assert translate.english_words_to_int("six-eight-eight dot") is None

    @pytest.mark.parametrize("n,word", [
        (1, "первый"), (21, "двадцать первый"), (40, "сороковой"),
        (80, "восьмидесятый"), (100, "сотый"), (185, "сто восемьдесят пятый"),
        (200, "двухсотый"), (688, "шестьсот восемьдесят восьмой"),
        (1000, "тысячный"), (1200, "тысяча двухсотый"),
    ])
    def test_russian_ordinal(self, n, word):
        assert translate.russian_ordinal(n) == word

    @pytest.mark.parametrize("n,word", [
        (21, "vingt et un"), (71, "soixante et onze"), (80, "quatre-vingts"),
        (81, "quatre-vingt-un"), (91, "quatre-vingt-onze"),
        (180, "cent quatre-vingts"), (200, "deux cents"),
        (276, "deux cent soixante-seize"), (688, "six cent quatre-vingt-huit"),
        (1200, "mille deux cents"),
    ])
    def test_french_cardinal(self, n, word):
        assert translate.french_cardinal(n) == word


# ---------------------------------------------------------------------------
# A line-count drift earns one more attempt; it never costs the track
# ---------------------------------------------------------------------------

class TestLineCountRetry:
    def _script(self):
        return "Line one.\nLine two.\nLine three.\n"

    def test_drift_then_aligned_keeps_the_aligned(self, monkeypatch):
        calls = []
        outs = ["Ligne un.\nLigne\ndeux.\nLigne trois.", "Ligne un.\nLigne deux.\nLigne trois."]

        def fake(prompt, model, max_tokens):
            calls.append(prompt)
            return outs[len(calls) - 1]

        monkeypatch.setattr(translate, "_generate", fake)
        out = translate.translate_script(self._script(), "fr")
        assert out == "Ligne un.\nLigne deux.\nLigne trois."
        assert len(calls) == 2 and "EXACTLY one translated line" in calls[1]

    def test_drift_twice_keeps_the_closer(self, monkeypatch):
        outs = ["Ligne\nun.\nLigne\ndeux.\nLigne trois.", "Ligne un.\nLigne deux trois."]
        monkeypatch.setattr(translate, "_generate",
                            lambda p, m, t: outs.pop(0))
        out = translate.translate_script(self._script(), "fr")
        assert out == "Ligne un.\nLigne deux trois."

    def test_aligned_first_time_is_one_call(self, monkeypatch):
        calls = []
        monkeypatch.setattr(translate, "_generate",
                            lambda p, m, t: calls.append(p) or "Ligne un.\nLigne deux.\nLigne trois.")
        translate.translate_script(self._script(), "fr")
        assert len(calls) == 1


# ---------------------------------------------------------------------------
# Titles
# ---------------------------------------------------------------------------

class TestTranslatedTitles:
    def test_the_episode_prefix_is_written_not_translated(self, monkeypatch):
        seen = {}

        def fake(prompt, model, max_tokens):
            seen["prompt"] = prompt
            return json.dumps({"title": "Шанхай выпустил пятимиллионную Теслу",
                               "description": "Описание."}, ensure_ascii=False)

        monkeypatch.setattr(translate, "_generate", fake)
        t, _d = translate.translate_metadata(
            "Ep 688: Shanghai built its five millionth Tesla", "Desc.", "ru")
        assert t == "Эп. 688: Шанхай выпустил пятимиллионную Теслу"
        assert "Ep 688" not in seen["prompt"]
        assert "under 85 characters" in seen["prompt"]

    def test_french_prefix(self, monkeypatch):
        monkeypatch.setattr(translate, "_generate", lambda p, m, t: json.dumps(
            {"title": "Titre", "description": "D."}))
        t, _ = translate.translate_metadata("Ep 12: Title", "Desc.", "fr")
        assert t == "Ép. 12 : Titre"

    def test_short_headline_restores_brands_and_refuses_mixed_alphabets(self, monkeypatch):
        monkeypatch.setattr(translate, "_generate",
                            lambda p, m, t: "Coda теперь выходит как Грог Билд")
        assert translate.headline_from_excerpt(
            "и теперь Coda выходит как Грог Билд для всех", "ru").startswith(
            "Coda теперь выходит как Grok")
        monkeypatch.setattr(translate, "_generate",
                            lambda p, m, t: "Норthrop Grumman запускает Сигнус")
        assert translate.headline_from_excerpt(
            "Норthrop Grumman запускает Сигнус к станции сегодня", "ru") == ""

    def test_a_clipped_long_title_never_leaves_a_dangling_word(self):
        from engine.lang_dub import DUB_LANGUAGES, _short_title
        out = _short_title("Ép. 681 : Tesla finance 3 400 milliards entièrement en…",
                           DUB_LANGUAGES["fr"])
        assert not out.replace(" #Shorts", "").endswith(" en")
        from engine.ru_dub import _ru_short_title
        out = _ru_short_title("Эп. 5: Шотвелл отделяет Starlink от военного использования в…")
        assert not out.replace(" #Shorts", "").endswith(" в")

    def test_a_whole_title_still_ships_whole(self):
        from engine.lang_dub import DUB_LANGUAGES, _short_title
        assert _short_title("Ép. 681 : Tesla finance tout en", DUB_LANGUAGES["fr"]) == \
            "Tesla finance tout en #Shorts"


# ---------------------------------------------------------------------------
# Language feeds
# ---------------------------------------------------------------------------

class TestLanguageFeeds:
    def _build(self, tmp_path, lang="ru"):
        pytest.importorskip("feedgen")
        from engine import language_feeds
        summaries = tmp_path / "summaries_demo.json"
        summaries.write_text(json.dumps({"summaries": [{
            "date": "2026-12-07", "episode_num": 5, "episode_title": "Ep 5: T",
            "audio_url": "https://audio.nerranetwork.com/demo/Ep005.mp3",
            "translations": {lang: {
                "audio_url": f"https://audio.nerranetwork.com/demo/Ep005.{lang}.mp3",
                "title": "Эп. 5: Заголовок", "description": "Описание.",
                "duration_sec": 300, "bytes": 1000}},
        }]}, ensure_ascii=False), encoding="utf-8")
        out = tmp_path / f"demo_podcast.{lang}.rss"
        language_feeds.build_language_feed(
            slug="demo", lang=lang, summaries_path=summaries, out_path=out,
            guid_prefix="demo", channel_title="Demo", channel_description="Канал.",
            channel_link="https://nerranetwork.com/ru/demo.html",
            channel_author="Patrick", channel_email="patrick@planetterrian.com")
        return ET.parse(out).getroot().find("channel")

    def test_every_item_and_the_channel_carry_the_disclosure(self, tmp_path):
        from engine.brand import DUB_DISCLOSURE
        ch = self._build(tmp_path)
        assert DUB_DISCLOSURE["ru"]["feed"] in ch.findtext("description")
        assert DUB_DISCLOSURE["ru"]["feed"] in ch.find("item").findtext("description")

    def test_the_channel_link_is_the_language_destination(self):
        src = (ROOT / "scripts" / "build_language_feeds.py").read_text(encoding="utf-8")
        assert "channel_link=funnel.destination_for(config, channel=lang)" in src
        assert "channel_link=config.publishing.rss_link" not in src

    def test_a_cache_from_other_english_is_replaced(self, tmp_path):
        from engine import language_feeds
        summaries = tmp_path / "summaries_demo.json"
        summaries.write_text("{}", encoding="utf-8")
        (tmp_path / "channel_i18n.json").write_text(json.dumps(
            {"ru": {"title": "Старое", "description": "Старое."}}), encoding="utf-8")
        calls = []

        def fake(t, d, lang):
            calls.append(lang)
            return "Новое", "Новое описание."

        title, _ = language_feeds.resolve_channel_i18n(
            summaries, "ru", "Demo", "Demo show.", translate_fn=fake)
        assert title == "Новое" and calls == ["ru"]
        # Now current: no second call.
        title, _ = language_feeds.resolve_channel_i18n(
            summaries, "ru", "Demo", "Demo show.", translate_fn=fake)
        assert title == "Новое" and calls == ["ru"]
        # No way to translate: the old entry still ships.
        title, _ = language_feeds.resolve_channel_i18n(
            summaries, "ru", "Demo", "Changed English.", translate_fn=None)
        assert title == "Новое"

    @pytest.mark.parametrize("slug,show", [
        ("tesla", "tesla_shorts_time"), ("spacex", "spacex"),
        ("fascinating_frontiers", "fascinating_frontiers"),
    ])
    def test_the_live_shows_channel_copy_is_current(self, slug, show):
        from engine.config import load_config
        from engine.language_feeds import channel_source_sha
        cfg = load_config(ROOT / "shows" / f"{slug}.yaml")
        sha = channel_source_sha(cfg.publishing.rss_title,
                                 cfg.publishing.rss_description.strip())
        data = json.loads((ROOT / "digests" / show / "channel_i18n.json").read_text(encoding="utf-8"))
        for lang in ("ru", "fr"):
            assert data[lang]["source_sha"] == sha, (
                f"{show} {lang}: the English channel copy changed; the next "
                "build re-translates it (check the result reads natively)")
            assert "Frontiers»" not in data[lang]["title"]


# ---------------------------------------------------------------------------
# Финансы Просто speaks to its listeners in Russian
# ---------------------------------------------------------------------------

class TestFinansyProsto:
    def test_show_notes_footer_is_russian(self):
        from engine.publisher import build_show_notes_footer
        out = build_show_notes_footer("https://nerranetwork.com", "finansy_prosto", 96,
                                      has_blog=True, channel="ru")
        for english in ("Full show notes", "join the newsletter", "Part of the Nerra Network"):
            assert english not in out
        assert "/ru/finansy-prosto.html" in out and "#newsletter-signup" in out

    def test_privet_keeps_english_footer(self):
        from engine.publisher import build_show_notes_footer
        out = build_show_notes_footer("https://nerranetwork.com", "privet_russian", 82,
                                      has_blog=True, channel="ru")
        assert "Full show notes" in out

    def test_signup_anchor_exists(self):
        page = (ROOT / "ru" / "finansy-prosto.html").read_text(encoding="utf-8")
        assert 'id="newsletter-signup"' in page

    def test_prompt_date_is_russian(self):
        import run_show
        assert run_show._russian_date_label(dt.date(2026, 12, 7)) == "7 декабря 2026"
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert '"today_str": _prompt_date' in src

    def test_registered_account_rules_are_in_the_system_prompt(self):
        txt = (ROOT / "shows" / "prompts" / "fp_system.txt").read_text(encoding="utf-8")
        assert "переносится на следующие годы" in txt
        assert "семьдесят один" in txt

    def test_brief_news_names_its_subject(self):
        txt = (ROOT / "shows" / "prompts" / "fp_digest.txt").read_text(encoding="utf-8")
        assert "Первое предложение само называет" in txt

    def test_corrections_filed(self):
        from engine.corrections import load_corrections
        fp = load_corrections(ROOT / "digests" / "finansy_prosto")
        assert any(c["episode"] == 95 for c in fp)
        pr = load_corrections(ROOT / "digests" / "privet_russian")
        assert any(c["episode"] == 79 for c in pr)


class TestPrivetRusskiy:
    def test_no_episode_plan_heading_to_copy(self):
        txt = (ROOT / "shows" / "prompts" / "privet_russian_digest.txt").read_text(encoding="utf-8")
        assert "Episode Plan\n" not in txt
        assert "**Theme:**" in txt

    def test_false_friend_is_optional_and_defined(self):
        txt = (ROOT / "shows" / "prompts" / "privet_russian_digest.txt").read_text(encoding="utf-8")
        assert "Include at least one false friend" not in txt
        assert "ONLY when a real one exists" in txt


class TestDubRehearsal:
    """A dub rehearsal translates and voices one episode and publishes nothing."""

    def _doc(self):
        import yaml
        root = Path(__file__).resolve().parent.parent
        return yaml.safe_load((root / ".github/workflows/multilingual.yml").read_text(encoding="utf-8"))

    def test_rehearsal_skips_the_publishing_jobs(self):
        jobs = self._doc()["jobs"]
        assert "rehearse_episode != ''" in jobs["rehearse"]["if"]
        assert "rehearse_episode == ''" in jobs["resolve"]["if"]
        assert jobs["translate"]["needs"] == "resolve"

    def test_rehearsal_job_cannot_write_or_publish(self):
        job = self._doc()["jobs"]["rehearse"]
        # Dec 30 2026: it also reads the day's runs (the xAI testing budget).
        assert job["permissions"] == {"contents": "read", "actions": "read"}
        text = str(job)
        for secret in ("R2_", "YOUTUBE_", "BUTTONDOWN", "X_"):
            assert secret not in text
        assert "rehearse_translation.py" in text

    def test_rehearsal_output_stays_outside_digests(self, tmp_path):
        import subprocess
        import sys
        root = Path(__file__).resolve().parent.parent
        r = subprocess.run([sys.executable, "scripts/rehearse_translation.py", "tesla",
                            "--episode", "688", "--text-only", "--out", "digests/x"],
                           cwd=root, capture_output=True, text=True)
        assert r.returncode == 1
        assert "outside digests" in r.stdout


class TestNovemberReadFixes:
    """Fixes from the Nov 2-23 read and the Dec 8 rehearsals."""

    def test_product_names_have_one_russian_form(self):
        from engine.translate import apply_overrides
        out = apply_overrides("Tesla Model Y, Falcon 9, Starlink, F S D, Super Heavy", "ru")
        assert out == "Тесла Модель Игрек, Фалкон девять, Старлинк, Эф-Эс-Ди, Супер Хэви"

    def test_multi_word_names_win_before_single_words(self):
        from engine.translate import apply_overrides
        assert apply_overrides("Tesla Model Y", "ru") == "Тесла Модель Игрек"
        assert apply_overrides("Drive Tesla Canada", "ru") == "Drive Tesla Canada"

    def test_brands_with_a_i_keep_their_spelling_in_french(self):
        from engine.translate import apply_overrides
        assert apply_overrides("Open A I et Space X", "fr") == "OpenAI et SpaceX"

    @pytest.mark.parametrize("lang,promo,keep", [
        ("ru", "Если хотите ещё одно шоу, попробуйте «Ванкувер Дейли Ньюс» — что изменилось, бесплатно на нерранетворк точка ком.",
         "Я Патрик в Ванкувере."),
        ("fr", "Si vous voulez une autre émission, essayez Vancouver Daily News, gratuit sur nerranetwork point com.",
         "Ici Patrick, à Vancouver."),
    ])
    def test_a_dub_closes_on_its_own_follow_ask(self, lang, promo, keep):
        from engine.translate import DUB_FOLLOW_ASK, localize_fixed_lines
        en = ("Hook.\n\nThat's it. I'm Patrick in Vancouver. If you want another show, try "
              "Vancouver Daily News — what changed today, free at nerranetwork dot com.\n\n"
              "This episode used AI voice synthesis of my voice.")
        dub = f"Крюк.\n\n{keep} {promo}\n\nDisclosure."
        out = localize_fixed_lines(dub, lang, en).split("\n")
        assert out[2] == f"{keep} {DUB_FOLLOW_ASK[lang]}"

    def test_a_rating_ask_is_left_as_translated(self):
        from engine.translate import localize_fixed_lines
        en = "Hook.\n\nThat's it. A rating on Apple Podcasts takes ten seconds."
        dub = "Крюк.\n\nВсё. Оценка в Apple Podcasts занимает десять секунд."
        assert localize_fixed_lines(dub, "ru", en) == dub

    def test_guidance_covers_units_versions_and_faux_amis(self):
        from engine.translate import _LANGUAGE_GUIDANCE
        ru, fr = _LANGUAGE_GUIDANCE["ru"], _LANGUAGE_GUIDANCE["fr"]
        assert "imperial unit to metric" in ru and "«точка»" in ru and "«вы»" in ru
        assert "« point »" in fr and "matières premières" in fr and "mille milliards" in fr


class TestFinansyAndPrivetNovemberPrompts:
    def _read(self, name):
        root = Path(__file__).resolve().parent.parent
        return (root / "shows" / "prompts" / name).read_text(encoding="utf-8")

    def test_no_dollar_figure_is_seeded_for_a_rate_change(self):
        for name in ("fp_digest.txt", "fp_podcast.txt"):
            text = self._read(name)
            assert "30-50" not in text and "тридцать-пятьдесят" not in text

    def test_system_prompt_says_where_each_figure_lives(self):
        text = self._read("fp_system.txt")
        assert "лимит на первое января" in text
        assert "My Service Canada Account" in text
        assert "Notice of Assessment" in text

    def test_privet_pronunciation_and_gender_rules(self):
        text = self._read("privet_russian_digest.txt")
        assert "WRITE THE SOUND, NOT THE SPELLING" in text
        assert "masculine, feminine and neuter" in text
        assert "intermediate language" in text

    def test_corrections_parse(self):
        from engine.corrections import load_corrections
        root = Path(__file__).resolve().parent.parent
        assert {e["episode"] for e in load_corrections(root / "digests/finansy_prosto")} >= {90, 91, 92, 93, 95}
        assert {e["episode"] for e in load_corrections(root / "digests/privet_russian")} >= {76, 77, 78, 79}


class TestFrenchCaptionNumbers:
    """Whisper heard French numbers ten off; the dub script has the value."""

    @pytest.mark.parametrize("heard,script,want", [
        ([" épisode", " 671."], "épisode six cent soixante et un.", [" épisode", " 661."]),
        ([" en", " 2017,"], "en deux mille vingt-sept,", [" en", " 2027,"]),
        ([" à", " 393$", " en"], "à trois cent quatre-vingt-trois dollars en", [" à", " 383$", " en"]),
        ([" environ", " 147", " emplois"], "environ mille cent quarante-sept emplois",
         [" environ", " 1147", " emplois"]),
    ])
    def test_a_misheard_number_takes_the_script_value(self, heard, script, want):
        from engine.caption_text import correct_words
        assert correct_words(heard, script, "fr")[0] == want

    @pytest.mark.parametrize("heard,script,lang", [
        ([" en", " 2027,"], "en deux mille vingt-sept,", "fr"),       # already right
        ([" de", " 3,3", " pour"], "de trois virgule trois pour", "fr"),  # a decimal
        ([" en", " 2017,"], "en deux mille vingt-sept,", None),     # English path unchanged
    ])
    def test_left_alone(self, heard, script, lang):
        from engine.caption_text import correct_words
        assert correct_words(heard, script, lang)[0] == heard

    def test_value_parser(self):
        from engine.spoken_numbers import french_number_value
        assert french_number_value(["quatre-vingts"]) == 80
        assert french_number_value(["deux-mille-vingt-sept"]) == 2027
        assert french_number_value(["deux", "cents"]) == 200
        assert french_number_value(["virgule"]) is None

    def test_both_dub_engines_respell_their_caption_track(self):
        root = Path(__file__).resolve().parent.parent
        for name in ("ru_dub.py", "lang_dub.py"):
            assert "dub_caption_transcript(" in (root / "engine" / name).read_text(encoding="utf-8")
