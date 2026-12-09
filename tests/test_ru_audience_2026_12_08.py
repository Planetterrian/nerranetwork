"""@NerraRU's asks (Dec 8 2026, engine.ru_audience).

Pins: the Short comment is byte-identical while the Telegram switch is off;
the switch adds one line and one lander button and nothing else; every new
Russian string is on the native-read list; Fascinating Frontiers' RU Shorts
link its own Russian page; the Telegram post never links English audio and
is never empty; nothing here asks for an email.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from engine import ru_audience as A

ROOT = Path(__file__).resolve().parents[1]
CYR = re.compile(r"[А-Яа-яЁё]")


@pytest.fixture
def telegram_on(monkeypatch):
    monkeypatch.setattr(A, "TELEGRAM_RU_CHANNEL", "https://t.me/nerra_ru_test")
    monkeypatch.setattr(A, "TELEGRAM_RU_INVITES",
                        {"comment": "https://t.me/+cmt", "lander": "", "profile": ""})


class TestOffIsTheOldComment:
    def test_switch_ships_off(self):
        assert A.TELEGRAM_RU_CHANNEL == ""
        assert not A.telegram_on()
        assert all(v == "" for v in A.TELEGRAM_RU_INVITES.values())

    def test_long_form_branch_is_byte_identical(self):
        url = "https://www.youtube.com/watch?v=x"
        assert A.short_comment(long_url=url) == (
            "▶ Полный выпуск: " + url + "\n🔔 Подпишитесь — новые выпуски каждый день")

    def test_lander_branch_is_byte_identical(self):
        dest = "https://nerranetwork.com/ru/spacex.html?utm_campaign=x"
        assert A.short_comment(lander_link=dest) == (
            "▶ Полный выпуск и все эпизоды по-русски: " + dest
            + "\n🔔 Подпишитесь — новые выпуски каждый день")

    def test_nothing_to_link_posts_nothing(self):
        assert A.short_comment() == ""

    def test_no_lander_button_and_no_profile_link(self):
        assert A.lander_ask_link() is None
        assert A.telegram_link("comment") == ""
        prof = A.channel_profile("https://nerranetwork.com/ru/index.html")
        assert [link["url"] for link in prof["links"]] == ["https://nerranetwork.com/ru/index.html"]

    def test_ru_dub_uses_the_module(self):
        src = (ROOT / "engine" / "ru_dub.py").read_text(encoding="utf-8")
        assert "from engine.ru_audience import short_comment" in src
        assert "▶ Полный выпуск" not in src  # one owner of the text


class TestOn:
    def test_comment_gains_one_line_with_the_comment_invite(self, telegram_on):
        out = A.short_comment(lander_link="https://n/ru/x.html").split("\n")
        assert len(out) == 3
        assert out[1] == A.TELEGRAM_COMMENT_LINE + "https://t.me/+cmt"
        assert out[2].startswith("🔔")

    def test_empty_invite_falls_back_to_the_channel(self, telegram_on):
        assert A.lander_ask_link()["url"] == "https://t.me/nerra_ru_test"
        assert A.telegram_link("profile") == "https://t.me/nerra_ru_test"

    def test_unknown_placement_raises(self, telegram_on):
        with pytest.raises(ValueError):
            A.telegram_link("description")

    def test_lander_button_follows_the_subscribe(self, telegram_on):
        link = A.lander_ask_link()
        assert link["kind"] == "telegram" and link["external"]


class TestNativeRead:
    def test_every_new_russian_string_is_listed(self):
        listed = set(A.NATIVE_READ)
        for name, value in vars(A).items():
            if name.startswith("_COMMENT_"):
                continue  # live since July 2026, kept verbatim
            values = (value.values() if isinstance(value, dict)
                      else [value] if isinstance(value, str) else [])
            for v in values:
                if isinstance(v, str) and CYR.search(v):
                    assert v in listed, f"{name}: add it to NATIVE_READ"

    def test_no_string_asks_for_an_email(self):
        text = " ".join(A.NATIVE_READ).lower()
        for word in ("email", "e-mail", "письм", "рассылк", "подпишитесь на почт"):
            assert word not in text


class TestFascinatingFrontiersLander:
    def test_ru_destination_is_its_own_page_and_english_is_unchanged(self):
        from engine.config import load_config
        from engine import funnel

        cfg = load_config(str(ROOT / "shows" / "fascinating_frontiers.yaml"))
        assert funnel.destination_for(cfg, channel="ru") == \
            "https://nerranetwork.com/ru/fascinating-frontiers.html"
        assert funnel.destination_for(cfg, channel="en") == \
            "https://nerranetwork.com/fascinating-frontiers.html"

    def test_the_page_is_built_where_the_links_point(self):
        import generate_html

        assert generate_html._ru_landing_target("fascinating_frontiers") == \
            "ru/fascinating-frontiers.html"
        assert "fascinating_frontiers" in generate_html._RU_LANDING_COPY
        page = ROOT / "ru" / "fascinating-frontiers.html"
        assert page.exists()
        html = page.read_text(encoding="utf-8")
        assert '<html lang="ru"' in html
        assert 'data-nn-subscribe="footer"' not in html
        assert "@NerraRU?sub_confirmation=1" in html
        assert 'data-ask="telegram"' not in html  # switch off


class TestTelegramPost:
    def test_drops_items_without_russian_audio_and_is_never_empty(self):
        assert A.compose_daily_post([]) == ""
        assert A.compose_daily_post([{"slug": "spacex", "description": "x",
                                      "audio_url": ""}]) == ""
        post = A.compose_daily_post([
            {"slug": "spacex", "description": "Описание", "audio_url": "https://a/1.ru.mp3",
             "watch_url": "https://youtu.be/1"},
            {"slug": "tesla", "description": "", "audio_url": "https://a/2.ru.mp3"},
        ])
        assert "https://a/1.ru.mp3" in post and "https://a/2.ru.mp3" not in post
        assert post.startswith(A.POST_HEADER) and post.endswith(A.POST_FOOTER)

    def test_script_is_a_dry_run_by_default(self, monkeypatch, capsys):
        import scripts.post_ru_telegram as s

        called = []
        monkeypatch.setattr(s, "_send", lambda *a: called.append(a))
        monkeypatch.setattr(s, "items_for", lambda d: [
            {"slug": "spacex", "description": "Описание", "audio_url": "https://a/1.ru.mp3"}])
        assert s.main(["--date", "2026-12-07"]) == 0
        assert not called
        # --send with the switch off sends nothing either.
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
        monkeypatch.setenv("TELEGRAM_RU_CHAT", "@c")
        assert s.main(["--date", "2026-12-07", "--send"]) == 0
        assert not called

    def test_reads_only_russian_tracks(self, tmp_path):
        import scripts.post_ru_telegram as s

        summ = tmp_path / "digests" / "spacex"
        summ.mkdir(parents=True)
        (summ / "summaries_spacex.json").write_text(json.dumps({"summaries": [
            {"date": "2026-12-07", "episode_num": 5, "audio_url": "https://a/en.mp3",
             "translations": {}}]}), encoding="utf-8")
        items = s.items_for("2026-12-07", root=tmp_path)
        assert A.compose_daily_post(items) == ""
