"""Other podcasts in Nerra Personal (Dec 15 2026, engine/personal_podcasts.py).

A member follows podcasts from outside the network; each new episode joins
their private feed before or after Mira's edition, in their order, as the
PUBLISHER's own audio (never copied). Guards: the validation both sides
share, what counts as new, the place in the feed, the shared read, and the
links prompt staying byte-identical for a member who follows none.
"""

from __future__ import annotations

import datetime as dt
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from engine import personal_podcasts as pp

ROOT = Path(__file__).resolve().parent.parent
WORKER = (ROOT / "workers" / "gallery" / "src" / "podcasts.ts").read_text(encoding="utf-8")
NOW = dt.datetime(2026, 12, 15, 11, 0, tzinfo=dt.timezone.utc)
TODAY = dt.date(2026, 12, 15)


def _feed(*eps: tuple) -> bytes:
    items = "".join(
        f"<item><title>{t}</title><guid>{g}</guid><pubDate>{d}</pubDate>"
        f"<itunes:duration>{dur}</itunes:duration>"
        f'<enclosure url="https://cdn.example.com/{g}.mp3" length="1234" type="audio/mpeg"/></item>'
        for t, g, d, dur in eps)
    return (f'<?xml version="1.0"?><rss version="2.0" '
            f'xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel>'
            f'<title>Outside Show</title><itunes:author>Studio</itunes:author>'
            f'<itunes:image href="https://cdn.example.com/art.jpg"/>{items}'
            f'</channel></rss>').encode()


FEED = _feed(("Ep 3", "g3", "Mon, 14 Dec 2026 10:00:00 +0000", "1:02:03"),
             ("Ep 2", "g2", "Mon, 07 Dec 2026 10:00:00 +0000", "3600"),
             ("Ep 1", "g1", "Mon, 30 Nov 2026 10:00:00 +0000", "60"))
URL = "https://feeds.example.com/show.xml"


class TestValidation:
    def test_clean_podcasts_dedupes_caps_and_defaults(self):
        raw = [{"url": URL, "title": "<b>Show</b>", "position": "before"},
               {"url": URL.upper().replace("HTTPS", "https"), "title": "dupe"},
               {"url": "http://b.example.com/f", "position": "middle"},
               {"url": "https://localhost/f"}, "junk"]
        raw += [{"url": f"https://c{i}.example.com/f"} for i in range(30)]
        out = pp.clean_podcasts(raw)
        assert len(out) == pp.PODCASTS_MAX
        assert (out[0].url, out[0].title, out[0].position) == (URL, "Show", "before")
        assert out[1].url == "https://b.example.com/f" and out[1].position == "after"

    @pytest.mark.parametrize("bad", [
        "https://127.0.0.1/x", "https://a.local/x", "https://u:p@example.com/x",
        "https://example.com:8443/x", "javascript:alert(1)", "ftp://example.com/x", ""])
    def test_bad_urls_refused(self, bad):
        assert pp.clean_feed_url(bad) == ""

    def test_validate_spec_carries_podcasts(self):
        from engine.personal_edition import validate_spec

        spec = validate_spec({"token": "a" * 32, "shows": ["spacex", "tesla"],
                              "podcasts": [{"url": URL, "title": "T", "position": "before"}]})
        assert [p.url for p in spec.podcasts] == [URL]
        bare = validate_spec({"token": "a" * 32, "shows": ["spacex", "tesla"]})
        assert bare.podcasts == []


class TestWorkerMirrors:
    def test_cap_and_positions_match(self):
        assert re.search(rf"PODCASTS_MAX = {pp.PODCASTS_MAX};", WORKER)
        m = re.search(r"PODCAST_POSITIONS = \[([^\]]+)\]", WORKER)
        assert tuple(x.strip().strip('"') for x in m.group(1).split(",")) == pp.POSITIONS
        assert f'DEFAULT_POSITION = "{pp.DEFAULT_POSITION}"' in WORKER

    def test_member_record_and_specs_carry_podcasts(self):
        src = (ROOT / "workers" / "gallery" / "src" / "personal.ts").read_text(encoding="utf-8")
        assert "podcasts?: MemberPodcast[]" in src
        assert "podcasts: cleanPodcasts(rec.podcasts)" in src  # admin specs
        assert "cleanPodcasts(body.podcasts)" in src           # preferences

    def test_routes_are_wired(self):
        src = (ROOT / "workers" / "gallery" / "src" / "index.ts").read_text(encoding="utf-8")
        for route in ("GET /api/podcasts/search", "GET /api/podcasts/top",
                      "POST /api/podcasts/resolve"):
            assert route in src


class TestParse:
    def test_reads_episodes_newest_first(self):
        info = pp.parse_feed(URL, FEED)
        assert info.title == "Outside Show" and info.image == "https://cdn.example.com/art.jpg"
        assert [e.guid for e in info.episodes] == ["g3", "g2", "g1"]
        assert info.episodes[0].duration_seconds == 3723
        assert info.episodes[0].audio_url == "https://cdn.example.com/g3.mp3"

    def test_not_a_feed(self):
        assert pp.parse_feed(URL, b"<html><body>hello</body></html>") is None


class TestDeliver:
    def _feeds(self, body=FEED):
        return {URL: pp.parse_feed(URL, body)}

    def test_first_add_delivers_the_newest_recent_episode_only(self):
        pods = [pp.OutsidePodcast(URL, "Outside Show")]
        state, added = pp.deliver(pods, self._feeds(), None, TODAY, now=NOW)
        assert [r["guid"] for r in added] == ["g3"]
        assert added[0]["audio_url"] == "https://cdn.example.com/g3.mp3"
        # A re-run the same day adds nothing.
        state2, again = pp.deliver(pods, self._feeds(), state, TODAY, now=NOW)
        assert again == [] and state2 == state

    def test_first_add_of_a_stale_show_waits_for_a_new_episode(self):
        stale = _feed(("Old", "o1", "Mon, 02 Nov 2026 10:00:00 +0000", "60"))
        pods = [pp.OutsidePodcast(URL)]
        state, added = pp.deliver(pods, self._feeds(stale), None, TODAY, now=NOW)
        assert added == [] and state["seen"]
        newer = _feed(("New", "n1", "Mon, 14 Dec 2026 12:00:00 +0000", "60"),
                      ("Old", "o1", "Mon, 02 Nov 2026 10:00:00 +0000", "60"))
        _s, added = pp.deliver(pods, self._feeds(newer), state, TODAY,
                               now=NOW + dt.timedelta(hours=2))
        assert [r["guid"] for r in added] == ["n1"]

    def test_one_a_show_a_day(self):
        pods = [pp.OutsidePodcast(URL)]
        state, _ = pp.deliver(pods, self._feeds(), None, TODAY, now=NOW)
        burst = _feed(*[(f"H{i}", f"h{i}", f"Tue, 15 Dec 2026 {i:02d}:30:00 +0000", "60")
                        for i in range(1, 6)])
        _s, added = pp.deliver(pods, self._feeds(burst), state, TODAY + dt.timedelta(days=1),
                               now=NOW + dt.timedelta(days=1))
        assert [r["guid"] for r in added] == ["h5"]

    def test_removed_podcast_and_old_rows_leave(self):
        pods = [pp.OutsidePodcast(URL)]
        state, _ = pp.deliver(pods, self._feeds(), None, TODAY, now=NOW)
        later, _ = pp.deliver(pods, self._feeds(), state, TODAY + dt.timedelta(days=pp.KEEP_DAYS),
                              now=NOW + dt.timedelta(days=pp.KEEP_DAYS))
        assert later["rows"] == []
        gone, _ = pp.deliver([], self._feeds(), state, TODAY, now=NOW)
        assert gone["rows"] == [] and gone["seen"] == {}

    def test_an_unread_feed_keeps_what_was_delivered(self):
        pods = [pp.OutsidePodcast(URL)]
        state, _ = pp.deliver(pods, self._feeds(), None, TODAY, now=NOW)
        same, added = pp.deliver(pods, {}, state, TODAY, now=NOW)
        assert added == [] and same["rows"] == state["rows"]


class TestFeedPlacement:
    def _xml(self, positions):
        from engine.personal_edition import PersonalSpec, build_personal_feed_xml

        pods = [pp.OutsidePodcast(f"https://p{i}.example.com/f", f"P{i}", pos)
                for i, pos in enumerate(positions)]
        spec = PersonalSpec(token="b" * 32, shows=["spacex", "tesla"], podcasts=pods)
        rows = [{"feed": pp.feed_key(p.url), "date": TODAY.isoformat(), "show": p.title,
                 "guid": f"g{i}", "title": f"Episode {i}",
                 "audio_url": f"https://cdn.example.com/{i}.mp3", "audio_bytes": 5,
                 "audio_type": "audio/mpeg", "published": NOW.isoformat(),
                 "duration_seconds": 600, "image": "https://cdn.example.com/a.jpg"}
                for i, p in enumerate(pods)]
        # A podcast no longer followed is never rendered.
        rows.append(dict(rows[0], feed="gone", guid="zz"))
        edition = [{"episode_num": 4, "date": TODAY.isoformat(), "title": "Your edition",
                    "filename": "e.mp3", "duration_seconds": 900, "bytes": 10}]
        return ET.fromstring(build_personal_feed_xml(spec, edition, outside=rows).encode())

    def test_before_above_after_below_in_member_order(self):
        from email.utils import parsedate_to_datetime

        root = self._xml(["after", "before", "before", "after"])
        items = root.find("channel").findall("item")
        dated = sorted(((parsedate_to_datetime(i.findtext("pubDate")), i.findtext("title"))
                        for i in items), reverse=True)
        assert [t for _d, t in dated] == [
            "P1: Episode 1", "P2: Episode 2", "Your edition", "P0: Episode 0", "P3: Episode 3"]

    def test_outside_items_use_the_publishers_audio(self):
        root = self._xml(["after"])
        items = [i for i in root.find("channel").findall("item")
                 if i.findtext("title").startswith("P0")]
        assert len(items) == 1
        assert items[0].find("enclosure").get("url") == "https://cdn.example.com/0.mp3"
        assert items[0].findtext("guid").startswith("personal-bbbbbbbb-pod-")


class TestSharedRead:
    def test_one_read_per_feed_and_the_cache_is_used(self):
        calls, store = [], {}

        def fetch(url, etag="", last_modified=""):
            calls.append((url, etag))
            return FEED, {"ETag": '"v1"'}

        pp.read_feeds([URL, URL], now=NOW, cache_get=store.get,
                      cache_put=store.__setitem__, fetch=fetch)
        assert len(calls) == 1
        pp.read_feeds([URL], now=NOW + dt.timedelta(hours=1), cache_get=store.get,
                      cache_put=store.__setitem__, fetch=fetch)
        assert len(calls) == 1                         # inside the refresh window
        out = pp.read_feeds([URL], now=NOW + dt.timedelta(hours=pp.FEED_REFRESH_HOURS + 1),
                            cache_get=store.get, cache_put=store.__setitem__,
                            fetch=lambda u, etag="", last_modified="": (None, {}))
        assert out[URL].episodes[0].guid == "g3"       # a 304 reuses the cache

    def test_a_failing_feed_is_left_out(self):
        def boom(url, etag="", last_modified=""):
            raise OSError("down")

        assert pp.read_feeds([URL], now=NOW, fetch=boom) == {}

    def test_a_parse_failure_is_left_out(self, monkeypatch):
        # Dec 21 2026: a missing feedparser raised here and the whole
        # batch built no editions.
        def broken(url, body):
            raise ModuleNotFoundError("No module named 'feedparser'")

        monkeypatch.setattr(pp, "parse_feed", broken)
        ok = lambda u, etag="", last_modified="": (FEED, {})  # noqa: E731
        assert pp.read_feeds([URL], now=NOW, fetch=ok) == {}


class TestMira:
    def test_prompt_is_byte_identical_without_outside(self):
        from engine.personal_edition import EditionContext, PersonalSpec, personal_context_blocks

        spec = PersonalSpec(token="c" * 32, shows=["spacex", "tesla"])
        plain = personal_context_blocks(spec, EditionContext(edition_number=5))
        assert "OTHER PODCASTS" not in plain["edition_block"]
        ctx = EditionContext(edition_number=5, outside=pp.mira_lines(
            [pp.OutsidePodcast(URL, "Outside Show", "before")],
            [{"feed": pp.feed_key(URL), "show": "Outside Show", "title": "Ep 3"}]))
        block = personal_context_blocks(spec, ctx)["edition_block"]
        assert "OTHER PODCASTS" in block and "just above this edition" in block
        assert block.startswith(plain["edition_block"].split("\n")[0])


class TestBuilder:
    def test_dry_run_sync_returns_todays_rows(self, monkeypatch):
        import importlib.util

        spec_path = ROOT / "scripts" / "build_personal_feeds.py"
        mod_spec = importlib.util.spec_from_file_location("bpf_pods", spec_path)
        bpf = importlib.util.module_from_spec(mod_spec)
        mod_spec.loader.exec_module(bpf)
        from engine.personal_edition import PersonalSpec

        spec = PersonalSpec(token="d" * 32, shows=["spacex", "tesla"],
                            podcasts=[pp.OutsidePodcast(URL, "Outside Show")])
        monkeypatch.setattr(pp, "deliver", lambda *a, **k: (
            {"rows": [{"feed": "x", "date": TODAY.isoformat()}], "seen": {}},
            [{"feed": "x", "date": TODAY.isoformat()}]))
        assert bpf.sync_outside(spec, TODAY, {}, None) == [
            {"feed": "x", "date": TODAY.isoformat()}]
        assert bpf.read_outside_feeds([PersonalSpec(token="e" * 32, shows=["a", "b"])],
                                      None) == {}
