"""Drift guards for the multilingual audio pipeline (June 2026).

Covers the additive, non-breaking pieces so a regression is caught without
spending Grok credits or hitting the network:
  * MultilingualConfig round-trips through load_config (no silent key drop).
  * Per-language phonetic overrides load + apply (word-boundary).
  * R2 key derivation suffixes the language correctly.
  * summaries_io round-trips both shapes and persists edits.
  * The blog post renders the switcher only when translations exist — and
    never for an English-only episode.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TESLA_DIGESTS = PROJECT_ROOT / "digests" / "tesla_shorts_time"


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

class TestMultilingualConfig:
    def test_per_show_languages(self, tmp_path):
        # June 2026 per-show language sets (Spanish dropped network-wide):
        # flagships get fr/ru, lighter shows fr-only, the rest English-only.
        # Oct 9 2026: zh dropped from the three flagships (operator-directed;
        # eleven weeks of measured: false on every ZH feed at ~$2.70/week).
        from engine.config import load_config
        expected = {
            "tesla": ["fr", "ru"],
            "spacex": ["fr", "ru"],
            "fascinating_frontiers": ["fr", "ru"],
            # Dec 11 2026: RU/FR dub Shorts (operator-directed).
            "planetterrian": ["fr", "ru"],
        }
        for slug, langs in expected.items():
            cfg = load_config(f"shows/{slug}.yaml")
            assert cfg.multilingual.enabled is True, slug
            assert cfg.multilingual.languages == langs, slug
            assert "es" not in cfg.multilingual.languages, slug
        assert load_config("shows/tesla.yaml").multilingual.cloned_voice_env == "GROK_CLONED_VOICE_ID"

        # July 2026: a scaffolded/unknown show (no multilingual block of its
        # own) must inherit DISABLED from _defaults.yaml — the old inherited-on
        # default silently gave new shows auto-on all-4-languages.
        import shutil
        shows = tmp_path / "shows"
        shows.mkdir()
        shutil.copy(PROJECT_ROOT / "shows" / "_defaults.yaml", shows / "_defaults.yaml")
        (shows / "newshow.yaml").write_text("name: New Show\nslug: newshow\n",
                                            encoding="utf-8")
        cfg = load_config(shows / "newshow.yaml")
        assert cfg.multilingual.enabled is False

    def test_zh_approved_pinned_per_show(self):
        # The workflow reads multilingual.zh_approved per show (the blanket
        # --zh-approved flag defeated the listen-first ZH gate). Only a show
        # that ships zh tracks may carry the approval — and since Oct 9 2026
        # no show does: a zh track needs BOTH the language and the approval.
        from engine.config import load_config
        for slug in ("tesla", "spacex", "fascinating_frontiers",
                     "first_principles", "models_agents", "env_intel",
                     "modern_investing"):
            cfg = load_config(f"shows/{slug}.yaml").multilingual
            assert cfg.zh_approved is False, slug
            assert "zh" not in cfg.languages, slug

    def test_english_only_shows_disabled(self):
        # modern_investing was enabled June 2026 (ru-only) for the @NerraRU
        # YouTube dub — it's the one ru_dub show that needs a Russian track.
        from engine.config import load_config
        # Dec 1 2026 (operator-directed cost pass): the FR tracks on M&A,
        # FPD and Env Intel and MIT's RU/FR tracks are off; their feeds are
        # frozen (tests/test_cost_pass_2026_12_01.py).
        # Dec 11 2026: planetterrian moved to the dub shows (RU/FR Shorts).
        for slug in ("omni_view",
                     "models_agents_beginners", "unintended_consequences",
                     "first_principles", "models_agents", "env_intel",
                     "modern_investing"):
            assert load_config(f"shows/{slug}.yaml").multilingual.enabled is False, slug

    def test_modern_investing_languages(self):
        from engine.config import load_config
        ml = load_config("shows/modern_investing.yaml").multilingual
        # Dec 1 2026: off (the dubs these fed were culled Sep 2); the list
        # stays so turning it back on is one line.
        assert ml.enabled is False
        # July 18 2026: fr added as the @NerraFR dub's input track
        # (engine.lang_dub). Still no zh (never carried it).
        assert ml.languages == ["ru", "fr"]

    def test_russian_shows_opt_out(self):
        from engine.config import load_config
        for slug in ("finansy_prosto", "privet_russian"):
            cfg = load_config(f"shows/{slug}.yaml")
            assert cfg.multilingual.enabled is False, slug


class TestMultilingualCostTracking:
    """Translation spend is recorded so the dashboard stops reading $0."""

    def test_track_cost_is_positive_and_tts_dominant(self):
        from engine.multilingual import _estimate_track_cost
        c = _estimate_track_cost(6500, 7000)
        assert c > 0
        # A full track is mostly TTS; sanity-bound it well under a dollar.
        assert 0.005 < c < 0.5

    def test_writes_multilingual_usage_file(self, tmp_path):
        import json
        import types
        from engine.multilingual import _write_ml_usage
        cfg = types.SimpleNamespace(name="Demo", slug="demo")
        _write_ml_usage(tmp_path, cfg, 7, "2026-06-18", 0.12, 21000, ["fr", "ru", "zh"])
        f = tmp_path / "credit_usage_2026-06-18_ep007_multilingual.json"
        assert f.exists()
        d = json.loads(f.read_text())
        ml = d["services"]["multilingual"]
        assert ml["estimated_cost_usd"] == 0.12 and ml["tracks"] == 3

    def test_auto_enabled_for_english_shows(self):
        from engine.config import load_config
        assert load_config("shows/tesla.yaml").multilingual.auto is True

    def test_russian_shows_have_auto_off_via_disabled(self):
        # Russian shows opt out of multilingual entirely, so auto never runs.
        from engine.config import load_config
        cfg = load_config("shows/finansy_prosto.yaml")
        assert cfg.multilingual.enabled is False

    def test_no_silent_key_drop(self):
        # Every field set in YAML must be DECLARED on the dataclass
        # (landmine #20) — loading without a warning-only fallback means
        # the round-trip is faithful.
        from engine.config import MultilingualConfig
        fields = set(MultilingualConfig.__dataclass_fields__)
        assert {"enabled", "languages", "cloned_voice_env", "zh_approved"} <= fields


# ---------------------------------------------------------------------------
# Phonetic overrides
# ---------------------------------------------------------------------------

class TestOverrides:
    def test_overrides_yaml_loads(self):
        from engine.translate import overrides_for_language
        ru = overrides_for_language("ru")
        assert "TSLA" in ru and ru["TSLA"]

    def test_language_scoping(self):
        from engine.translate import overrides_for_language
        # A term present only for some languages must not leak to others.
        ru = overrides_for_language("ru")
        es = overrides_for_language("es")
        assert ru.get("Tesla")  # has a Cyrillic spelling
        assert "Tesla" not in es  # no es override for the plain brand name

    def test_apply_overrides_word_boundary(self):
        from engine.translate import apply_overrides
        out = apply_overrides("Acheter des actions TSLA aujourd'hui.", "fr")
        assert "T-S-L-A" in out
        # Must not rewrite a substring inside another token.
        assert apply_overrides("TSLAX fund", "fr") == "TSLAX fund"

    def test_unsupported_language_rejected(self):
        from engine.translate import translate_script
        with pytest.raises(ValueError):
            translate_script("hello", "de")


class TestTranslationValidation:
    def test_empty_rejected(self):
        from engine.translate import TranslationError, validate_translation
        with pytest.raises(TranslationError):
            validate_translation("   ", "fr", "Some English source text.")

    def test_refusal_rejected(self):
        from engine.translate import TranslationRefusalError, validate_translation
        with pytest.raises(TranslationRefusalError):
            validate_translation(
                "I'm sorry, but I cannot generate this podcast episode.", "fr", "x" * 200
            )

    def test_untranslated_echo_rejected(self):
        from engine.translate import TranslationError, validate_translation
        src = "Tesla expanded its robotaxi program across Texas today."
        with pytest.raises(TranslationError):
            validate_translation(src, "fr", src)

    def test_too_short_rejected(self):
        from engine.translate import TranslationError, validate_translation
        with pytest.raises(TranslationError):
            validate_translation("Bonjour.", "fr", "x" * 500)

    def test_wrong_script_rejected_for_ru(self):
        from engine.translate import TranslationError, validate_translation
        # Latin text claiming to be Russian → wrong script.
        latin = "This is clearly English text, not Russian at all, repeated. " * 5
        with pytest.raises(TranslationError):
            validate_translation(latin, "ru", latin.replace("Russian", "x"))

    def test_wrong_script_rejected_for_zh(self):
        from engine.translate import TranslationError, validate_translation
        latin = "This is English not Chinese characters here. " * 5
        with pytest.raises(TranslationError):
            validate_translation(latin, "zh", "y" * 400)

    def test_valid_russian_passes(self):
        from engine.translate import validate_translation
        ru = ("Сегодня Тесла расширила программу роботакси по всему Техасу, "
              "и это важная новость для инвесторов и водителей.")
        assert validate_translation(ru, "ru", "x" * 80) == ru

    def test_valid_chinese_passes(self):
        from engine.translate import validate_translation
        zh = "今天特斯拉在德克萨斯州扩展了它的无人驾驶出租车项目，这对投资者来说是重要消息。"
        assert validate_translation(zh, "zh", "x" * 40) == zh

    def test_valid_french_passes(self):
        from engine.translate import validate_translation
        fr = ("Aujourd'hui, Tesla a étendu son programme de robotaxi à travers "
              "le Texas, une nouvelle importante pour les investisseurs.")
        en = "Today Tesla expanded its robotaxi program across Texas."
        assert validate_translation(fr, "fr", en) == fr

    def test_chinese_with_heavy_english_bleed_rejected(self):
        # The shipped-TST failure mode (June 2026): a "Chinese" track that is
        # really half English clauses. The tightened zh ratio floor (0.6) must
        # reject it so the retry fires instead of voicing English.
        from engine.translate import TranslationError, validate_translation
        bleed = ("今天的新闻 Tesla is urging owners to oppose the New Jersey bill "
                 "before it advances 这很重要 and here is why it matters to drivers")
        with pytest.raises(TranslationError):
            validate_translation(bleed, "zh", "x" * 200)


# ---------------------------------------------------------------------------
# Translation prompt guidance (June 2026 quality pass)
# ---------------------------------------------------------------------------

class TestTranslationGuidance:
    def test_every_supported_language_has_guidance(self):
        from engine.translate import language_guidance, supported_languages
        for lang in supported_languages():
            assert language_guidance(lang).strip(), lang

    def test_zh_guidance_bans_english_and_is_injected(self):
        from engine.translate import _build_script_prompt, language_guidance
        g = language_guidance("zh")
        assert "Mandarin" in g and "English" in g
        prompt = _build_script_prompt("Elon Musk likes Tesla.", "zh")
        assert g.split("\n", 1)[0] in prompt  # guidance is actually injected
        assert "{language_specific_guidance}" not in prompt  # placeholder filled

    def test_people_overrides_localize_musk(self):
        from engine.translate import apply_overrides
        assert apply_overrides("Elon Musk", "zh") == "埃隆·马斯克"
        assert apply_overrides("Musk", "ru") == "Маск"


# ---------------------------------------------------------------------------
# R2 key / URL derivation
# ---------------------------------------------------------------------------

class TestTrackKeyDerivation:
    def _fn(self):
        from engine.multilingual import derive_track_key_url
        return derive_track_key_url

    def test_suffix_before_extension(self):
        fn = self._fn()
        base = "https://audio.nerranetwork.com"
        url = f"{base}/tesla_shorts_time/Tesla_Shorts_Time_Pod_Ep511_20260615.mp3"
        key, public = fn(url, "fr", base)
        assert key == "tesla_shorts_time/Tesla_Shorts_Time_Pod_Ep511_20260615.fr.mp3"
        assert public == f"{base}/{key}"

    def test_falls_back_to_path_when_base_mismatch(self):
        fn = self._fn()
        url = "https://cdn.example.com/x/Ep1_2026.mp3"
        key, public = fn(url, "zh", "https://audio.nerranetwork.com")
        assert key == "x/Ep1_2026.zh.mp3"


# ---------------------------------------------------------------------------
# summaries_io
# ---------------------------------------------------------------------------

class TestSummariesIO:
    def test_wrapped_roundtrip_persists_edit(self, tmp_path: Path):
        from engine.summaries_io import load_summaries, save_summaries
        p = tmp_path / "s.json"
        p.write_text(json.dumps({
            "podcast": "tesla",
            "summaries": [{"episode_num": 1, "audio_url": "u"}],
        }), encoding="utf-8")
        wrapper, records = load_summaries(p)
        records[0].setdefault("translations", {})["fr"] = {"audio_url": "u.fr.mp3"}
        save_summaries(p, wrapper, records)
        again = json.loads(p.read_text(encoding="utf-8"))
        assert again["podcast"] == "tesla"  # sibling key preserved
        assert again["summaries"][0]["translations"]["fr"]["audio_url"] == "u.fr.mp3"

    def test_upsert_translation_targets_one_record(self, tmp_path: Path):
        from engine.summaries_io import upsert_translation
        p = tmp_path / "s.json"
        p.write_text(json.dumps({
            "podcast": "tesla",
            "summaries": [
                {"episode_num": 10, "audio_url": "a"},
                {"episode_num": 11, "audio_url": "b"},
            ],
        }), encoding="utf-8")
        ok = upsert_translation(p, 11, "fr", {"audio_url": "b.fr.mp3"})
        assert ok is True
        data = json.loads(p.read_text(encoding="utf-8"))
        assert data["summaries"][1]["translations"]["fr"]["audio_url"] == "b.fr.mp3"
        assert "translations" not in data["summaries"][0]  # only ep11 touched

    def test_upsert_translation_missing_episode_returns_false(self, tmp_path: Path):
        from engine.summaries_io import upsert_translation
        p = tmp_path / "s.json"
        p.write_text(json.dumps({"podcast": "t", "summaries": [{"episode_num": 1}]}),
                     encoding="utf-8")
        assert upsert_translation(p, 999, "fr", {"audio_url": "x"}) is False

    def test_upsert_preserves_concurrently_added_record(self, tmp_path: Path):
        # Simulates the live English cron appending a NEW episode between a
        # translation run's initial load and its per-track write. Because
        # upsert re-reads fresh, the new record must survive.
        from engine.summaries_io import load_summaries, upsert_translation
        p = tmp_path / "s.json"
        p.write_text(json.dumps({"podcast": "t", "summaries": [{"episode_num": 5}]}),
                     encoding="utf-8")
        _wrapper, _stale = load_summaries(p)  # translation run's initial snapshot
        # Concurrent writer appends episode 6.
        cur = json.loads(p.read_text(encoding="utf-8"))
        cur["summaries"].append({"episode_num": 6, "audio_url": "new"})
        p.write_text(json.dumps(cur), encoding="utf-8")
        # Translation run now writes its track for episode 5.
        assert upsert_translation(p, 5, "ru", {"audio_url": "5.ru.mp3"}) is True
        data = json.loads(p.read_text(encoding="utf-8"))
        nums = {r["episode_num"] for r in data["summaries"]}
        assert nums == {5, 6}  # episode 6 NOT clobbered
        ep5 = next(r for r in data["summaries"] if r["episode_num"] == 5)
        assert ep5["translations"]["ru"]["audio_url"] == "5.ru.mp3"

    def test_bare_list_roundtrip(self, tmp_path: Path):
        from engine.summaries_io import load_summaries, save_summaries
        p = tmp_path / "s.json"
        p.write_text(json.dumps([{"episode_num": 2}]), encoding="utf-8")
        wrapper, records = load_summaries(p)
        assert wrapper is None
        save_summaries(p, wrapper, records)
        assert json.loads(p.read_text(encoding="utf-8")) == [{"episode_num": 2}]


# ---------------------------------------------------------------------------
# Cloned voice env helper
# ---------------------------------------------------------------------------

class TestClonedVoice:
    def test_missing_env_fails_loud(self, monkeypatch):
        from engine.tts import get_cloned_voice_id
        monkeypatch.delenv("GROK_CLONED_VOICE_ID", raising=False)
        with pytest.raises(RuntimeError):
            get_cloned_voice_id("GROK_CLONED_VOICE_ID")

    def test_reads_env(self, monkeypatch):
        from engine.tts import get_cloned_voice_id
        monkeypatch.setenv("GROK_CLONED_VOICE_ID", "abc123")
        assert get_cloned_voice_id("GROK_CLONED_VOICE_ID") == "abc123"


# ---------------------------------------------------------------------------
# Blog template — switcher gating
# ---------------------------------------------------------------------------

_MD = "## Top Story\n\nTesla expanded its robotaxi program today. " * 5


def _ep_with_tts():
    for tts in sorted(TESLA_DIGESTS.glob("*_tts.txt")):
        m = re.search(r"_Ep(\d+)_", tts.stem)
        if m:
            return int(m.group(1))
    return None


def _metadata(ep_num, translations=None):
    meta = {
        "episode_num": ep_num,
        "date": "2026-06-15",
        "date_iso": "2026-06-15",
        "hook": "A uniquely worded hook about Tesla robotaxis.",
        "source_urls": [],
        "word_count": 500,
        "reading_time_min": 3,
        "audio_url": "https://audio.nerranetwork.com/tesla_shorts_time/Ep_x.mp3",
        "_md_path": str(TESLA_DIGESTS / "probe.md"),
    }
    if translations is not None:
        meta["translations"] = translations
    return meta


def _render(translations):
    from engine.blog import generate_blog_post_html
    from generate_html import NETWORK_SHOWS, _get_jinja_env
    ep = _ep_with_tts()
    assert ep is not None, "expected at least one Tesla _tts.txt"
    return generate_blog_post_html(
        _MD, _metadata(ep, translations), NETWORK_SHOWS["tesla"], _get_jinja_env()
    )


class TestSwitcherGating:
    def test_no_switcher_for_english_only(self):
        html = _render(None)
        # The switcher SECTION + JSON island must not render. (The swap JS
        # lives in the scripts block unconditionally and early-returns when
        # the island is absent — so we check the rendered markup, not the
        # JS source which always mentions the element id.)
        assert 'class="nn-i18n"' not in html
        assert 'id="nn-i18n-tracks"' not in html

    def test_switcher_present_with_translations(self):
        tr = {
            "fr": {"audio_url": "https://audio.nerranetwork.com/tesla_shorts_time/Ep_x.fr.mp3",
                   "title": "Titre FR", "description": "Desc FR"},
        }
        html = _render(tr)
        assert "nn-i18n-tracks" in html
        assert 'data-lang="fr"' in html
        # The JSON island must be valid JSON with both languages.
        m = re.search(r'<script type="application/json" id="nn-i18n-tracks">\s*(\{.*?\})\s*</script>',
                      html, re.DOTALL)
        assert m, "tracks JSON island not found"
        data = json.loads(m.group(1))
        assert set(data.keys()) == {"en", "fr"}
        assert data["fr"]["url"].endswith(".fr.mp3")


class TestJsonLdMultilingual:
    def _podcast_episode(self, html):
        for raw in re.findall(
            r'<script type="application/ld\+json">\s*(.*?)\s*</script>', html, re.DOTALL
        ):
            try:
                data = json.loads(raw)
            except Exception:
                continue
            for item in (data if isinstance(data, list) else [data]):
                if item.get("@type") == "PodcastEpisode":
                    return item
        return None

    def test_english_only_has_single_media_no_availablelanguage(self):
        ep = self._podcast_episode(_render(None))
        assert ep is not None
        assert "availableLanguage" not in ep
        # Single track stays a lone object, not a list (back-compat).
        assert isinstance(ep.get("associatedMedia"), dict)

    def test_translations_listed_in_jsonld(self):
        tr = {
            "fr": {"audio_url": "https://audio.nerranetwork.com/x/Ep.fr.mp3"},
            "ru": {"audio_url": "https://audio.nerranetwork.com/x/Ep.ru.mp3"},
        }
        ep = self._podcast_episode(_render(tr))
        assert set(ep["availableLanguage"]) == {"en", "fr", "ru"}
        urls = {m["contentUrl"] for m in ep["associatedMedia"]}
        assert any(u.endswith(".fr.mp3") for u in urls)
        assert any(u.endswith(".ru.mp3") for u in urls)
        langs = {m["inLanguage"] for m in ep["associatedMedia"]}
        assert langs == {"en", "fr", "ru"}


class TestAutoGeneration:
    def _fake_config(self, tmp_path, *, enabled=True, auto=True, voice_id="kdif6sqjcyiq"):
        from types import SimpleNamespace
        return SimpleNamespace(
            slug="tshow",
            episode=SimpleNamespace(output_dir=str(tmp_path)),
            publishing=SimpleNamespace(summaries_json=str(tmp_path / "s.json")),
            tts=SimpleNamespace(max_chars=10000, voice_id=voice_id),
            storage=SimpleNamespace(
                public_base_url="https://audio.nerranetwork.com",
                endpoint_env="R2_ENDPOINT_URL", access_key_env="R2_ACCESS_KEY_ID",
                secret_key_env="R2_SECRET_ACCESS_KEY", bucket="b"),
            multilingual=SimpleNamespace(
                enabled=enabled, auto=auto, languages=["fr", "ru"],
                cloned_voice_env="GROK_CLONED_VOICE_ID"),
        )

    def _lay_episode(self, tmp_path):
        (tmp_path / "X_Ep005_20260101_tts.txt").write_text("English script.", encoding="utf-8")
        (tmp_path / "s.json").write_text(json.dumps({"podcast": "t", "summaries": [
            {"episode_num": 5,
             "audio_url": "https://audio.nerranetwork.com/tshow/X_Ep005_20260101.mp3",
             "episode_title": "Title"}]}), encoding="utf-8")

    def test_generate_for_episode_records_tracks(self, tmp_path, monkeypatch):
        from engine import multilingual, translate
        self._lay_episode(tmp_path)
        cfg = self._fake_config(tmp_path)
        # Mock out the network/heavy calls.
        monkeypatch.setattr(translate, "translate_script", lambda s, lang, **k: f"[{lang}]script")
        monkeypatch.setattr(translate, "translate_metadata", lambda t, d, lang, **k: (f"T{lang}", f"D{lang}"))
        monkeypatch.setattr(multilingual, "render_mastered_track",
                            lambda *a, **k: Path(a[4]).write_bytes(b"x"))
        monkeypatch.setattr(multilingual, "ffprobe_duration", lambda *a, **k: 120.0)
        # Sep 22 2026: the shadow spoken-text gate Whispers every track —
        # stubbed here or CI would try to load a Whisper model.
        from engine import transcripts
        monkeypatch.setattr(transcripts, "generate_transcript", lambda *a, **k: None)
        # No R2 creds → upload skipped, but record still written with derived URL.
        monkeypatch.setattr(multilingual, "PROJECT_ROOT", Path("/"))
        for v in ("R2_ENDPOINT_URL", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
            monkeypatch.delenv(v, raising=False)

        res = multilingual.generate_for_episode(
            cfg, 5, ["fr", "ru"], voice_id="vid", api_key="k")
        assert res == {"fr": "done", "ru": "done"}
        data = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))
        tr = data["summaries"][0]["translations"]
        assert tr["fr"]["audio_url"].endswith("X_Ep005_20260101.fr.mp3")
        assert tr["ru"]["title"] == "Tru"

    def test_no_audio_url_short_circuits_before_translation_llm(self, tmp_path, monkeypatch):
        # The english_url check must run BEFORE the translation call —
        # episodes with no audio_url used to pay 1-2 full-script LLM calls
        # per sweep forever, then be discarded as unplaceable.
        from engine import multilingual, translate
        (tmp_path / "X_Ep005_20260101_tts.txt").write_text("English script.", encoding="utf-8")
        (tmp_path / "s.json").write_text(json.dumps({"podcast": "t", "summaries": [
            {"episode_num": 5, "episode_title": "Title"}]}), encoding="utf-8")  # no audio_url
        cfg = self._fake_config(tmp_path)
        monkeypatch.setattr(multilingual, "PROJECT_ROOT", Path("/"))

        def _boom(*a, **k):
            raise AssertionError("translate_script called despite missing audio_url")

        monkeypatch.setattr(translate, "translate_script", _boom)
        res = multilingual.generate_for_episode(
            cfg, 5, ["fr"], voice_id="vid", api_key="k")
        assert res == {"fr": "no_audio_url"}

    def test_rejected_translation_persists_marker_and_caps_retries(self, tmp_path, monkeypatch):
        # A validation-rejected language writes a status/attempts marker on
        # the track record and stops retrying after 2 total attempts —
        # previously every idempotent sweep re-spent the LLM call forever.
        from engine import multilingual, translate
        self._lay_episode(tmp_path)
        cfg = self._fake_config(tmp_path)
        monkeypatch.setattr(multilingual, "PROJECT_ROOT", Path("/"))
        calls = []

        def _reject(*a, **k):
            calls.append(1)
            raise translate.TranslationError("zh: wrong script")

        monkeypatch.setattr(translate, "translate_script", _reject)

        def run():
            return multilingual.generate_for_episode(
                cfg, 5, ["zh"], voice_id="vid", api_key="k")

        assert run() == {"zh": "rejected"}
        rec = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))["summaries"][0]
        marker = rec["translations"]["zh"]
        assert marker["status"] == "rejected"
        assert marker["attempts"] == 1
        assert "audio_url" not in marker  # never surfaces in feeds/switchers

        assert run() == {"zh": "rejected"}  # second (final) attempt
        rec = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))["summaries"][0]
        assert rec["translations"]["zh"]["attempts"] == 2

        assert run() == {"zh": "rejected_skip"}  # capped — no LLM spend
        assert len(calls) == 2

        # --force overrides the cap (operator retry after a prompt fix).
        res = multilingual.generate_for_episode(
            cfg, 5, ["zh"], voice_id="vid", api_key="k", force=True)
        assert res == {"zh": "rejected"}
        assert len(calls) == 3

    def test_auto_skips_when_disabled(self, tmp_path):
        from engine import multilingual
        cfg = self._fake_config(tmp_path, enabled=False)
        assert multilingual.auto_generate_after_publish(cfg, 5) == {}

    def test_resolve_voice_defaults_to_show_voice(self, tmp_path, monkeypatch):
        from engine import multilingual
        monkeypatch.delenv("GROK_CLONED_VOICE_ID", raising=False)
        cfg = self._fake_config(tmp_path, voice_id="kdif6sqjcyiq")
        # No env override → reuse the show's existing Grok voice.
        assert multilingual.resolve_multilingual_voice(cfg) == "kdif6sqjcyiq"

    def test_resolve_voice_env_override_wins(self, tmp_path, monkeypatch):
        from engine import multilingual
        monkeypatch.setenv("GROK_CLONED_VOICE_ID", "other-voice")
        cfg = self._fake_config(tmp_path, voice_id="kdif6sqjcyiq")
        assert multilingual.resolve_multilingual_voice(cfg) == "other-voice"

    def test_auto_skips_when_no_voice_anywhere(self, tmp_path, monkeypatch):
        from engine import multilingual
        monkeypatch.delenv("GROK_CLONED_VOICE_ID", raising=False)
        cfg = self._fake_config(tmp_path, enabled=True, auto=True, voice_id="")
        # Neither a show voice nor an override → non-blocking skip.
        assert multilingual.auto_generate_after_publish(cfg, 5) == {}


class TestBlogIndexBadges:
    def _render_index(self, posts):
        from engine.blog import generate_blog_index_html
        from generate_html import NETWORK_SHOWS, _get_jinja_env
        return generate_blog_index_html(posts, NETWORK_SHOWS["tesla"], _get_jinja_env())

    def _post(self, ep, translations=None):
        p = {"episode_num": ep, "date": "2026-06-15", "title": "A title",
             "hook": "A hook.", "reading_time_min": 3, "filename": f"ep{ep}.md"}
        if translations:
            p["translations"] = translations
        return p

    def test_badges_shown_when_translations(self):
        html = self._render_index([self._post(5, {"fr": {"audio_url": "a.fr.mp3"},
                                                   "zh": {"audio_url": "a.zh.mp3"}})])
        # The rendered badge ROW (not just the CSS rule) must be present.
        assert '<span class="blog-idx-langs"' in html
        assert ">FR<" in html and "中文" in html

    def test_no_badges_for_english_only(self):
        # CSS defining `.blog-idx-langs`/`.lang-badge` always ships; assert the
        # rendered badge markup is absent for an English-only post.
        html = self._render_index([self._post(6)])
        assert '<span class="blog-idx-langs"' not in html


# ---------------------------------------------------------------------------
# Website language-switching UX (June 2026)
# ---------------------------------------------------------------------------

class TestLanguageSwitcherUX:
    def test_blog_switcher_uses_global_persistent_pref(self):
        # The choice must persist site-wide (localStorage) across episodes, not
        # reset per page (the old sessionStorage-by-pathname behaviour).
        html = (PROJECT_ROOT / "templates" / "blog_post.html.j2").read_text(encoding="utf-8")
        assert "nn-pref-lang" in html
        assert "localStorage" in html
        assert "sessionStorage" not in html  # regressed back to per-page if present

    def test_show_page_latest_player_has_switcher(self):
        html = (PROJECT_ROOT / "templates" / "show_page.html.j2").read_text(encoding="utf-8")
        assert 'id="latest-langs"' in html
        assert "renderLatestLangs" in html
        # Shares the same site-wide preference key as the blog switcher.
        assert "nn-pref-lang" in html


class TestGlobalLanguageControl:
    def test_nav_control_in_base_and_script_loaded(self):
        base = (PROJECT_ROOT / "templates" / "base.html.j2").read_text(encoding="utf-8")
        assert 'id="nn-lang-toggle"' in base
        assert 'id="nn-lang-menu"' in base
        assert "assets/js/language-control.js" in base
        # Oct 18 2026: one globe, two sections — the SITE language links
        # (one per language hub) and the episode AUDIO preference, both from
        # the derived site_languages vocabulary (no typed 中文 radio).
        assert "t.lang_site" in base and "t.lang_audio" in base
        assert 'class="nn-lang-site"' in base
        assert 'data-lang="zh"' not in base

    def test_language_control_js_contract(self):
        js = (PROJECT_ROOT / "assets" / "js" / "language-control.js").read_text(encoding="utf-8")
        assert "nn-pref-lang" in js
        assert "localStorage" in js
        assert "nn-langchange" in js  # dispatches the live-switch event

    def test_players_listen_for_langchange(self):
        for tpl in ("blog_post.html.j2", "show_page.html.j2"):
            html = (PROJECT_ROOT / "templates" / tpl).read_text(encoding="utf-8")
            assert "nn-langchange" in html, tpl

    def test_homepage_card_lists_languages(self, tmp_path):
        # Oct 18 2026: the homepage (now the news front page) names the audio
        # languages from the language registry instead of a typed list. The
        # typed list said 中文 for weeks after the ZH track was switched off
        # (Oct 9), so the guard checks the rendered page against what the
        # network still PRODUCES, both ways.
        import generate_html as G
        from engine.language_feeds import LANGUAGE_META

        html = G.generate_network_page(output_dir=tmp_path).read_text(encoding="utf-8")
        about = html.split('id="about"', 1)[1].split("</section>", 1)[0]
        producing = set(G._listening_languages())
        for lang, (autonym, _locale) in LANGUAGE_META.items():
            if lang in producing:
                assert autonym in about, lang
            else:
                assert autonym not in about, lang


class TestMultilingualDecoupled:
    """June 2026: multilingual generation was moved OUT of the inline episode
    pipeline (it busted the 2400s timeout on video-heavy shows, leaving partial
    publishes) into a dedicated workflow. Guard against regressing to inline."""

    def test_run_show_does_not_call_auto_inline(self):
        src = (PROJECT_ROOT / "run_show.py").read_text(encoding="utf-8")
        assert "auto_generate_after_publish(" not in src, (
            "multilingual must NOT run inline in run_show.py — it caused "
            "pipeline-timeout partial publishes; use the multilingual.yml workflow"
        )

    def test_decoupled_workflow_exists_and_runs_driver(self):
        wf = PROJECT_ROOT / ".github" / "workflows" / "multilingual.yml"
        assert wf.exists(), "decoupled multilingual workflow missing"
        text = wf.read_text(encoding="utf-8")
        assert "scripts/generate_translations.py" in text
        # ZH approval is per-show (multilingual.zh_approved), never a blanket
        # flag on the driver invocation (that defeated the listen-first gate).
        assert "zh_approved" in text
        assert "--latest \"$LATEST\" --zh-approved" not in text

    def test_the_sweep_is_dispatched_by_the_show_run_not_by_workflow_run(self):
        # Oct 9 2026: the workflow_run resolve job read the triggering run's
        # jobs to narrow the matrix to the show that published. Oct 19 2026:
        # the trigger is gone — it woke the sweep ~46 times a day to decide
        # "nothing to translate" on a runner. The show run and the video job
        # dispatch the sweep for ONE show through scripts/followup_dispatch.py,
        # and a single-show dispatch answers without a checkout.
        text = (PROJECT_ROOT / ".github" / "workflows" / "multilingual.yml").read_text(
            encoding="utf-8")
        assert "workflow_run:" not in text
        assert "TRIGGER_RUN_ID" not in text and "HEAD_COMMIT_MESSAGE" not in text
        assert "id: single" in text
        assert "steps.single.outputs.shows || steps.resolve.outputs.shows" in text
        assert text.count("if: steps.single.outcome == 'skipped'") == 3
        # The cron passes stay as the catch-all.
        assert "- cron: '7 14 * * *'" in text and "- cron: '7 18 * * *'" in text
        run_show = (PROJECT_ROOT / ".github" / "workflows" / "run-show.yml").read_text(
            encoding="utf-8")
        assert 'followup_dispatch.py multilingual --show "${{ matrix.show }}"' in run_show
        video = (PROJECT_ROOT / ".github" / "workflows" / "render-video.yml").read_text(
            encoding="utf-8")
        assert 'followup_dispatch.py multilingual --show "${IN_SHOW}" --after-video' in video

    def test_push_exhaustion_preserves_commit_via_recovery_pr(self):
        # RU-dub uploads' only dedupe record (youtube_videos.ru.json) lives in
        # the commit — dropping it on push failure caused duplicate public
        # uploads on the next sweep. The workflow must escalate to the
        # recovery-PR script instead (and hold the PR-creation permission).
        text = (PROJECT_ROOT / ".github" / "workflows" / "multilingual.yml").read_text(
            encoding="utf-8")
        assert "scripts/create_recovery_pr.sh" in text
        assert "pull-requests: write" in text
        assert "next sweep will retry (idempotent)" not in text  # the old lie


class TestDubSpokenTextGate:
    """Sep 22 2026: landmine #25 on the translated tracks, shadow mode.

    The RU/FR tracks were synthesised through the same request as the
    English audio (server-side text normalisation included) and never
    compared with their script. The gate now runs before the R2 upload,
    records its verdict in digests/<slug>/spoken_text_gate.<lang>.json and
    warns on a failure — it can never change what ships until the mode
    resolver is calibrated for the language.
    """

    def _arm(self, tmp_path, monkeypatch, *, transcript_text, calls=None):
        from types import SimpleNamespace
        from engine import multilingual, translate, transcripts
        TestAutoGeneration()._lay_episode(tmp_path)
        cfg = TestAutoGeneration()._fake_config(tmp_path)
        cfg.multilingual.spoken_text_gate = "shadow"
        monkeypatch.setattr(translate, "translate_script",
                            lambda s, lang, **k: "Bonjour et bienvenue sur le podcast. " * 12)
        monkeypatch.setattr(translate, "translate_metadata", lambda t, d, lang, **k: ("T", "D"))
        monkeypatch.setattr(multilingual, "render_mastered_track",
                            lambda *a, **k: Path(a[4]).write_bytes(b"x"))
        monkeypatch.setattr(multilingual, "ffprobe_duration", lambda *a, **k: 120.0)
        monkeypatch.setattr(multilingual, "PROJECT_ROOT", Path("/"))
        for v in ("R2_ENDPOINT_URL", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
            monkeypatch.delenv(v, raising=False)

        def fake_whisper(audio_path, output_dir, prefix, **k):
            if calls is not None:
                calls.append(("whisper", prefix, k.get("language")))
            if transcript_text is None:
                return None
            jp = Path(output_dir) / f"{prefix}_transcript.json"
            tp = Path(output_dir) / f"{prefix}_transcript.txt"
            words = transcript_text.split()
            segs = [{"start": i * 2.0, "end": i * 2.0 + 1.5, "text": " ".join(words[i * 6:(i + 1) * 6])}
                    for i in range((len(words) + 5) // 6)]
            jp.write_text(json.dumps({"segments": segs}), encoding="utf-8")
            tp.write_text(transcript_text, encoding="utf-8")
            return SimpleNamespace(json_path=jp, txt_path=tp, text=transcript_text, language=k.get("language"))
        monkeypatch.setattr(transcripts, "generate_transcript", fake_whisper)
        if calls is not None:
            real_upload = multilingual.upload_to_r2
            monkeypatch.setattr(multilingual, "upload_to_r2",
                                lambda *a, **k: calls.append(("upload",)) or real_upload(*a, **k))
        return cfg

    def test_shadow_gate_records_sidecar_and_never_changes_results(self, tmp_path, monkeypatch):
        from engine import multilingual
        cfg = self._arm(tmp_path, monkeypatch,
                        transcript_text="Une chaîne de pensée du normaliseur lue à haute voix. " * 12)
        res = multilingual.generate_for_episode(cfg, 5, ["fr"], voice_id="vid", api_key="k")
        assert res == {"fr": "done"}                     # shadow never blocks
        side = json.loads((tmp_path / "spoken_text_gate.fr.json").read_text(encoding="utf-8"))
        row = side["episodes"]["5"]
        assert row["gate"] == "fail_shadow" and row["passed"] is False and row["mode"] == "shadow"
        assert "opening_mismatch" in row["reasons"]
        assert row["transcript_file"] == "X_Ep005_20260101.fr_transcript.json"
        rec = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))["summaries"][0]
        assert rec["translations"]["fr"]["spoken_text_gate"] == "fail_shadow"
        assert rec["translations"]["fr"]["transcript_file"] == "X_Ep005_20260101.fr_transcript.json"

    def test_matching_track_passes(self, tmp_path, monkeypatch):
        from engine import multilingual
        cfg = self._arm(tmp_path, monkeypatch,
                        transcript_text="Bonjour et bienvenue sur le podcast. " * 12)
        assert multilingual.generate_for_episode(cfg, 5, ["fr"], voice_id="vid", api_key="k") == {"fr": "done"}
        side = json.loads((tmp_path / "spoken_text_gate.fr.json").read_text(encoding="utf-8"))
        assert side["episodes"]["5"]["gate"] == "pass"

    def test_whisper_failure_records_no_transcript_and_track_ships(self, tmp_path, monkeypatch):
        from engine import multilingual
        cfg = self._arm(tmp_path, monkeypatch, transcript_text=None)
        assert multilingual.generate_for_episode(cfg, 5, ["fr"], voice_id="vid", api_key="k") == {"fr": "done"}
        side = json.loads((tmp_path / "spoken_text_gate.fr.json").read_text(encoding="utf-8"))
        assert side["episodes"]["5"]["gate"] == "no_transcript"

    def test_gate_runs_before_the_upload_and_off_skips_whisper(self, tmp_path, monkeypatch):
        from engine import multilingual
        calls = []
        cfg = self._arm(tmp_path, monkeypatch, transcript_text="Bonjour et bienvenue sur le podcast. " * 12, calls=calls)
        monkeypatch.setenv("R2_ENDPOINT_URL", "https://x")
        monkeypatch.setenv("R2_ACCESS_KEY_ID", "a")
        monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "s")
        monkeypatch.setattr(multilingual, "upload_to_r2", lambda *a, **k: calls.append(("upload",)))
        multilingual.generate_for_episode(cfg, 5, ["fr"], voice_id="vid", api_key="k")
        kinds = [c[0] for c in calls]
        assert kinds.index("whisper") < kinds.index("upload")
        assert calls[0][2] == "fr"                      # Whisper is told the language
        calls.clear()
        cfg.multilingual.spoken_text_gate = "off"
        multilingual.generate_for_episode(cfg, 5, ["fr"], voice_id="vid", api_key="k", force=True)
        assert "whisper" not in [c[0] for c in calls]

    def test_dub_gate_enforces_only_where_calibrated(self, tmp_path, monkeypatch):
        """Oct 11 2026 readout: French is calibrated (1 failure in 101) and
        a failing French track is refused; Russian, Spanish and Chinese stay
        in shadow until their thresholds are."""
        from engine import multilingual
        from engine.spoken_text_gate import resolve_gate_mode
        assert resolve_gate_mode("enforce", "ru") == "shadow"
        assert resolve_gate_mode("enforce", "zh") == "shadow"
        assert resolve_gate_mode("enforce", "es") == "shadow"
        assert resolve_gate_mode("enforce", "fr") == "enforce"
        cfg = self._arm(tmp_path, monkeypatch, transcript_text="Autre chose entièrement. " * 20)
        cfg.multilingual.spoken_text_gate = "enforce"
        assert multilingual.generate_for_episode(cfg, 5, ["fr"], voice_id="vid", api_key="k") == {"fr": "gate_rejected"}
        side = json.loads((tmp_path / "spoken_text_gate.fr.json").read_text(encoding="utf-8"))
        assert side["episodes"]["5"]["mode"] == "enforce"
        assert side["episodes"]["5"]["gate"] == "fail_enforce"

    def test_track_transcript_path_is_reused_by_the_dub_engines(self, tmp_path):
        from engine import multilingual
        assert multilingual.track_transcript_path(tmp_path, 5, "ru") is None
        (tmp_path / "X_Ep005_20260101.ru_transcript.json").write_text("{}", encoding="utf-8")
        assert multilingual.track_transcript_path(tmp_path, 5, "ru").name == "X_Ep005_20260101.ru_transcript.json"
        assert multilingual.track_transcript_path(tmp_path, 5, "fr") is None
        for rel in ("engine/ru_dub.py", "engine/lang_dub.py"):
            src = (PROJECT_ROOT / rel).read_text(encoding="utf-8")
            assert src.index("track_transcript_path(") < src.index("tr = generate_transcript("), rel

    def test_sidecar_and_plain_transcript_are_committed_but_the_json_is_not(self):
        gi = "\n".join(ln for ln in (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
                       if not ln.lstrip().startswith("#"))   # rules only, never the comments
        assert "digests/**/*.??_transcript.json" in gi
        assert "spoken_text_gate" not in gi and "_transcript.txt" not in gi
        wf = (PROJECT_ROOT / ".github" / "workflows" / "multilingual.yml").read_text(encoding="utf-8")
        assert "git add -A" in wf

    def test_audit_script_has_a_dubs_mode(self):
        src = (PROJECT_ROOT / "scripts" / "audit_spoken_text.py").read_text(encoding="utf-8")
        assert '"--dubs"' in src and "def _dub_pairs" in src

    def test_config_field_and_default(self):
        from engine.config import MultilingualConfig
        import yaml as _yaml
        assert MultilingualConfig().spoken_text_gate == "shadow"
        d = _yaml.safe_load((PROJECT_ROOT / "shows" / "_defaults.yaml").read_text(encoding="utf-8"))
        assert d["multilingual"]["spoken_text_gate"] == "enforce"  # Oct 11 2026 readout
