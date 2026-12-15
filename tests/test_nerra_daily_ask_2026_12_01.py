"""Every surface asks for the Nerra Daily email (Dec 1 2026).

~16,400 downloads and ~89,000 YouTube views a month against 5 email
subscribers: no YouTube surface asked, the podcast notes asked at the very
bottom, and no signup could be traced to the show or episode that earned it.
These guards pin the one link owner, the English-only scope, the placement in
the podcast notes, and the first-touch shape (Planetterrian attribution
convention v1).
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from engine import funnel as F
from engine.brand import NERRA_DAILY_SIGNUP_LINE

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _cfg(delivery: str = "nerra_daily", slug: str = "tesla"):
    return SimpleNamespace(slug=slug, newsletter=SimpleNamespace(delivery=delivery))


class TestTheLink:
    def test_lands_on_the_signup_form_and_parses_back(self):
        url = F.nerra_daily_signup_link("tesla", 700, kind="short",
                                         source="youtube", medium="video")
        assert url.split("?")[0] == f"{F.NETWORK_BASE_URL}/{F.NERRA_DAILY_SIGNUP_PATH}"
        assert url.endswith("#" + F.NERRA_DAILY_SIGNUP_ANCHOR)
        camp = url.split("utm_campaign=")[1].split("&")[0].split("#")[0]
        parsed = F.parse_campaign_id(camp)
        assert parsed is not None
        assert (parsed.show, parsed.kind, parsed.episode) == ("tesla", "short", 700)
        assert parsed.variant == F.SIGNUP_VARIANT

    def test_the_words_have_one_owner(self):
        assert "Nerra Daily" in NERRA_DAILY_SIGNUP_LINE
        for rel in ("engine/video_metadata.py", "engine/publisher.py",
                    "engine/daily_edition.py"):
            assert "Get the free Nerra Daily email" not in _read(rel), rel


class TestYouTube:
    def test_english_nerra_daily_shows_only(self):
        from engine.video_metadata import email_signup_line
        line = email_signup_line(_cfg(), 700, kind="long")
        assert line.startswith("📬 " + NERRA_DAILY_SIGNUP_LINE)
        assert F.NERRA_DAILY_SIGNUP_PATH in line
        assert email_signup_line(_cfg(), 700, channel="ru") == ""
        assert email_signup_line(_cfg(delivery="own"), 700) == ""
        assert email_signup_line(None, 700) == ""

    def test_every_video_surface_uses_it(self):
        src = _read("engine/video_metadata.py")
        assert 'email_signup_line(config, episode_num, channel=' in src or \
            "email_signup_line(" in src
        assert src.count("email_signup_line(") >= 4  # def + long + short + comment


class TestPodcastNotes:
    def test_markdown_is_english_only(self):
        from engine.publisher import nerra_daily_signup_markdown
        md = nerra_daily_signup_markdown(F.NETWORK_BASE_URL, "tesla", 700)
        assert NERRA_DAILY_SIGNUP_LINE in md and "utm_campaign=nn-tesla-" in md
        assert nerra_daily_signup_markdown(F.NETWORK_BASE_URL, "tesla", 700,
                                           channel="ru") == ""

    def test_run_show_puts_it_under_the_summary_not_twice(self):
        src = _read("run_show.py")
        assert "def _nerra_daily_ask_ok(" in src
        assert "email_line=not _email_ask_here" in src

    def test_nerra_daily_feed_asks_too(self):
        assert "episode_num=episode_num" in _read("scripts/build_daily_edition.py")
        assert "nerra_daily_signup_link" in _read("engine/daily_edition.py")


class TestOnSite:
    def test_blog_post_has_a_signup_at_the_top(self):
        tpl = _read("templates/blog_post.html.j2")
        assert 'id="post-top-signup"' in tpl
        assert tpl.index('id="post-top-signup"') < tpl.index('<article class="blog-article">') + 1500

    def test_first_touch_follows_the_convention(self):
        js = _read("assets/js/footer-subscribe.js")
        assert "'pv_first_touch'" in js or '"pv_first_touch"' in js
        assert "first_touch" in js
        ts = _read("workers/gallery/src/handlers.ts")
        for field in ("first_touch_source", "first_touch_medium",
                      "first_touch_campaign", "first_touch_content",
                      "first_touch_referrer", "first_touch_landing",
                      "first_touch_at"):
            assert field in ts, field

    def test_privacy_policy_says_so(self):
        for rel in ("templates/privacy_policy.html.j2", "privacy-policy.html"):
            assert "pv_first_touch" in _read(rel), rel


class TestFunnelReport:
    def test_first_touch_breakdown(self):
        from scripts.build_funnel import _first_touch_breakdown
        assert _first_touch_breakdown(None)["first_touch_by_show"] is None
        camp = F.campaign_id("tesla", 700, channel="en", kind="short",
                             variant=F.SIGNUP_VARIANT)
        out = _first_touch_breakdown({"source": {"youtube": 2, "(none)": 5},
                                      "campaign": {camp: 2, "(none)": 5}})
        assert out["first_touch_by_show"] == {"(none)": 5, "tesla": 2}
        assert out["first_touch_by_kind"]["short"] == 2
        assert out["first_touch_signup_links"] == 2


class TestVideoPodcastFeeds:
    """Dec 15 2026: the five English video editions (``*.video.rss``) were the
    feeds that still asked for nothing. Same line, its own placement."""

    def test_placement_is_in_the_vocabulary(self):
        assert F.PLACEMENT_VIDEO_NOTES in F.PLACEMENTS
        assert F.PLACEMENT_VIDEO_NOTES != F.PLACEMENT_SHOWNOTES

    def test_line_goes_under_the_summary_once(self):
        from engine.publisher import nerra_daily_signup_markdown
        from engine.video_feed import _with_email_ask
        ask = nerra_daily_signup_markdown(
            F.NETWORK_BASE_URL, "spacex", 192,
            placement=F.PLACEMENT_VIDEO_NOTES)
        assert "utm_content=videonotes" in ask
        assert "utm_campaign=nn-spacex-en-episode-ep192-email" in ask
        out = _with_email_ask("Summary line.\n\nTop News\n\nStory.", ask)
        assert out.split("\n\n")[1] == ask
        assert _with_email_ask(out, ask) == out
        assert _with_email_ask("Only a title", ask) == f"Only a title\n\n{ask}"
        assert _with_email_ask("Summary.\n\nRest.", "") == "Summary.\n\nRest."

    def test_english_nerra_daily_shows_only(self):
        from engine.video_feed import _email_ask_ok
        assert _email_ask_ok(_cfg()) is True
        assert _email_ask_ok(_cfg(delivery="own")) is False
        assert _email_ask_ok(_cfg(slug="finansy_prosto")) is False

    def test_built_feed_carries_it_and_keeps_its_guids(self, tmp_path):
        import json
        import re

        import pytest
        pytest.importorskip("feedgen")
        from engine.video_feed import build_video_feed
        summaries = tmp_path / "summaries_spacex.json"
        summaries.write_text(json.dumps({"summaries": [{
            "episode_num": 192, "date": "2026-12-14",
            "episode_title": "Ep 192: A launch",
            "content": "A launch happened.\n\nTop News\n\nDetails.",
            "video": {"url": "https://audio.nerranetwork.com/video/spacex/SpaceX_Ep192_20261214.mp4",
                      "bytes": 1000, "duration_sec": 600.0,
                      "filename": "SpaceX_Ep192_20261214.mp4"},
        }]}), encoding="utf-8")
        kw = dict(slug="spacex", summaries_path=summaries, guid_prefix="spacex",
                  channel_title="SpaceX Daily (Video)", channel_description="d",
                  channel_link="https://nerranetwork.com/spacex.html",
                  channel_author="Nerra Network", channel_email="a@example.com")
        plain = build_video_feed(out_path=tmp_path / "plain.rss", **kw)
        asked = build_video_feed(out_path=tmp_path / "asked.rss", email_ask=True, **kw)
        assert plain is not None and asked is not None
        a = (tmp_path / "plain.rss").read_text(encoding="utf-8")
        b = (tmp_path / "asked.rss").read_text(encoding="utf-8")
        assert "nerra-daily.html" not in a
        assert "utm_content=videonotes" in b and "Nerra Daily" in b
        for pattern in (r"<guid[^>]*>([^<]+)", r"<enclosure[^>]+>"):
            assert re.findall(pattern, a) == re.findall(pattern, b)
