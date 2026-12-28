"""What the iPhone and iPad app reads from this repository (Dec 28 2026).

The app (private repo ``Planetterrian/nerra-app``) has no server of its own:
its front page, shows, episodes, chapters, transcripts, sources, Shorts and
launches are the files this repository commits. It reads them loosely, so a
renamed or dropped field empties a part of the app without an error anywhere,
and a phone keeps the app it has for weeks. The tables below are the app's
side of that contract, taken from its Swift readers. **Change the app first,
then this file.** ``docs/ios_app.md`` has the same list in words.

The first half tests code with made-up input. ``TestCommittedFiles`` reads
what the pipeline committed, so it is listed in ``tests/live_data_tests.txt``
and runs in Data checks, never in the merge gate.
"""
from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT / "scripts"), str(ROOT)) if p not in sys.path]

import generate_api as api  # noqa: E402
from engine import landing_test as lt  # noqa: E402
from engine.brand import CLAIMS_VERIFIED_STATUSES  # noqa: E402

#: ``shows.<slug>`` in api/personal_front.json (CatalogClient.parseShows).
SHOW_FIELDS = {"name": str, "cover_url": str, "tagline": str, "schedule": str, "brand_color": str,
               "show_page": str, "members_only": bool, "stories": list}
#: ``shows.<slug>.stories[]`` in the same file.
STORY_FIELDS = {"hook": str, "episode_num": int, "date": str, "date_raw": str, "image_url": str,
                "image_orientation": str, "audio_url": str, "post_url": str, "hub_heading": str,
                "guest": str, "lang": str, "headlines": list, "deck": str, "stamp": dict}
#: ``developing[].latest`` and ``earlier[]`` (FrontExtras.swift).
TELLING_FIELDS = {"headline": str, "url": str, "show_name": str, "day": str}
#: ``episodes[]`` in api/episodes.json (CatalogClient.parseLatest, the widgets).
EPISODE_FIELDS = {"show_id": str, "show_name": str, "title": str, "date": str, "audio_url": str,
                  "duration": str, "summary": str, "summary_text": str, "blog_url": str}
#: ``shows[]`` in api/shows.json (CatalogClient.parseOthers: the shows personal_front leaves out).
OTHER_SHOW_FIELDS = {"id": str, "name": str, "tagline": str, "schedule": str, "brand_color": str,
                     "cover_url": str, "page_url": str}
#: ``stories[]`` and ``tellings[]`` in api/stories.json. The app decodes this one strictly: one row
#: without a field loses the whole file.
THREAD_FIELDS = {"id": str, "title": str, "first": str, "last": str, "tellings": list}
THREAD_TELLING_FIELDS = {"show": str, "episode": int, "date": str}
#: ``ads[]`` in api/house_ads.json (HouseAds.swift).
AD_FIELDS = {"id": str, "name": str, "language": str, "blurb": str, "button": str, "from": str, "links": dict}
#: ``next``, ``upcoming[]`` and ``recent[]`` in api/spacex_launches.json (ExploreData.swift, WidgetData.swift).
LAUNCH_FIELDS = {"id": str, "name": str, "mission": str, "net": str, "status_name": str, "rocket": str,
                 "pad": str, "location": str}
#: ``episodes[]`` in site/data/search-index.json (Archive.swift).
ARCHIVE_FIELDS = {"show_slug": str, "show_name": str, "episode_num": int, "date": str, "title": str,
                  "summary": str, "entities": list}
#: site/data/popular_episodes.json (FrontExtras.swift).
POPULAR_FIELDS = {"title": str, "show_slug": str, "show_name": str, "blog_url": str, "rank": int}
#: ``videos[]`` in digests/<dir>/youtube_videos.json (Shorts.swift). An optional field is absent or a string.
VIDEO_FIELDS = {"video_id": str, "show_slug": str, "episode": int, "kind": str}
#: ``claims[]`` in <Stem>_claims.json (Claims.swift): the app matches ``episode_span`` to the transcript.
CLAIM_FIELDS = {"episode_span": str}
#: The statuses the app shows as checked (Claims.swift). Every other one reads "Not confirmed".
APP_VERIFIED_STATUSES = {"verified", "verified_from_fetched", "verified_later"}
#: The hosts of the network's own video files (ReaderRules.isNetwork).
NETWORK_HOST_RE = re.compile(r"(^|\.)nerranetwork\.com$")


def faults(row: dict, fields: dict, where: str) -> list[str]:
    """What *row* lacks of *fields*, one line each."""
    out = []
    for name, kind in fields.items():
        value = row.get(name)
        if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
            out.append(f"{where}: {name} is {type(value).__name__}, the app reads {kind.__name__}")
    return out


# ---------------------------------------------------------------------------
# Code
# ---------------------------------------------------------------------------


class TestShowList:
    def test_the_schedule_and_length_are_the_registrys_own(self):
        """They were typed in the generator, and the app said "Even days" for two Monday shows."""
        for show in api.SHOWS:
            cfg = api.NETWORK_SHOWS[show["id"]]
            assert show["schedule"] == cfg["schedule"], show["id"]
            assert show["duration"] == cfg["episode_length"], show["id"]

    def test_every_show_has_the_fields_the_app_reads(self, tmp_path):
        gen = api.APIGenerator(tmp_path)
        assert gen.generate_shows_json()
        rows = json.loads((tmp_path / "api" / "shows.json").read_text(encoding="utf-8"))["shows"]
        assert {r["id"] for r in rows} == set(api.NETWORK_SHOWS)
        assert [f for r in rows for f in faults(r, OTHER_SHOW_FIELDS, r["id"])] == []


class TestEpisodeSummary:
    def test_an_ask_and_the_credits_never_run_into_the_news(self):
        notes = (
            "🚀 Orbit Daily - Space News\n<b>A repair crew fixed the station's cooling system today.</b>\n\n"
            "Top News\n\n<b>Crew fixes the cooling system</b>\n The spare pump started on the first try. ...\n\n"
            '📬 Get the free Nerra Daily email, every morning at 7 AM Eastern: <a href="https://x.example/a">sign up free</a>\n\n'
            'Sources: <a href="https://a.example/1">a.example</a> · <a href="https://b.example/2">b.example</a>\n\n'
            "AI Disclosure: This podcast uses AI-generated voice synthesis for audio production.\n\n"
            "🎬 Watch on YouTube: https://www.youtube.com/watch?v=abc\n\n"
            "Enjoyed this episode? A rating or short review on Apple Podcasts or Spotify helps the show."
        )
        out = api.plain_summary(notes, show_name="Orbit Daily")
        assert out == ("A repair crew fixed the station's cooling system today. "
                       "The spare pump started on the first try.")

    def test_a_lead_that_repeats_the_hook_is_printed_once(self):
        notes = ("<b>The agency allowed six drugs to be sold for a year.</b>\n\n"
                 "What You Need to Know: The agency allowed six drugs to be sold for a year. "
                 "It has not reviewed whether they work.")
        assert api.plain_summary(notes, show_name="X") == (
            "The agency allowed six drugs to be sold for a year. It has not reviewed whether they work.")

    def test_a_cut_excerpts_dots_are_not_a_sentence(self):
        assert api.plain_summary("<b>The rover drove forty metres on Monday morning.</b>\n...", show_name="X") == (
            "The rover drove forty metres on Monday morning.")


class TestStoryRows:
    STORY = {"slug": "spacex", "show_name": "SpaceX Daily", "show_page": "spacex.html", "brand_color": "#1A5CFF",
             "hook": "SpaceX caught both stages of a Starship.", "episode_num": 205, "date_raw": "2026-12-27",
             "date": "December 27, 2026", "post_url": "blog/spacex/ep205.html",
             "audio_url": "https://audio.nerranetwork.com/spacex/a.mp3", "image_url": "https://gallery.nerranetwork.com/a.webp",
             "image_orientation": "landscape", "cover_url": "assets/covers/spacex.jpg", "hub_heading": "Space",
             "guest": "", "lang": "", "stamp": {"iso": "2026-12-27T11:00:00Z", "day": "2026-12-27", "has_time": True}}
    RECORD = {"episode_num": 205, "content": (
        "> **SpaceX caught both stages of a Starship.**\n\n### Top News\n\n"
        "1. **SpaceX catches both stages of a Starship** — SpaceNews\n"
        "   The booster and the ship were both caught by the tower on Monday. Source: [x](https://spacenews.com/a)\n")}

    def test_a_story_carries_every_field_the_app_reads(self):
        row = lt.story_json(dict(self.STORY), record=self.RECORD)
        assert faults(row, STORY_FIELDS, "story") == []
        assert row["deck"] == "The booster and the ship were both caught by the tower on Monday."
        assert {"iso", "has_time"} <= set(row["stamp"])

    def test_the_daily_edition_has_no_deck(self):
        """Its record opens on Mira's greeting; the app printed the byline and the date as the story."""
        record = {"episode_num": 129, "content": (
            "# Nerra Daily — Sunday, December 27, 2026\n\n**Date:** December 27, 2026\n\n"
            "> **Sunday edition — Starship recovery and Serbia's vote**\n\n"
            "*Hosted by Mira · Episode 129 · every English show, in one listen.*\n\n"
            "Sunday, December 27, 2026. This is Mira. The lineup today centers on a rocket that came home whole.\n")}
        story = dict(self.STORY, slug=lt.EDITION_SLUG, hook="Sunday edition — Starship recovery and Serbia's vote")
        assert lt.story_json(story, record=record)["deck"] == ""

    @pytest.mark.parametrize("line", ["**Date:** December 27, 2026", "**Week ending:** December 07, 2026"])
    def test_a_dateline_is_never_the_story(self, line):
        content = (f"# Offshore North\n{line}\n> **Charal stays in the class for four more years.**\n\n"
                   "### The Fleet\nCharal confirmed a four-year extension of its project through 2030.\n")
        assert lt.story_deck(content, "Charal stays in the class for four more years.") == (
            "Charal confirmed a four-year extension of its project through 2030.")


def test_the_app_knows_every_status_that_counts_as_checked():
    """The app's own list. A status added here first would read "Not confirmed" on every phone."""
    assert set(CLAIMS_VERIFIED_STATUSES) == APP_VERIFIED_STATUSES


def test_a_missing_or_renamed_field_is_named():
    assert faults({"a": "x", "b": True}, {"a": str, "b": int, "c": list}, "row") == [
        "row: b is bool, the app reads int", "row: c is NoneType, the app reads list"]


# ---------------------------------------------------------------------------
# What the pipeline committed (tests/live_data_tests.txt)
# ---------------------------------------------------------------------------


def _read(path: str):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def _instant(text: str) -> datetime:
    """An ISO 8601 time with its zone, the only kind the app reads."""
    when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    assert when.tzinfo is not None, f"{text} has no zone"
    return when.astimezone(timezone.utc)


def _local(address: str) -> Path:
    """The committed file behind one of the site's own addresses."""
    parts = urlparse(address)
    assert parts.netloc in ("", "nerranetwork.com"), address
    return ROOT / parts.path.lstrip("/")


NS = {"itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd", "podcast": "https://podcastindex.org/namespace/1.0"}
#: The app looks for a show's feed under this name and no other (Show.feedURL).
FEEDS = {slug: ("podcast.rss" if slug == "tesla" else f"{slug}_podcast.rss") for slug in api.NETWORK_SHOWS}


class TestCommittedFiles:
    def test_the_front_page_file(self):
        root = _read("api/personal_front.json")
        assert "developing" in root, "the homepage build stopped writing the developing stories"
        bad = []
        for slug, show in root["shows"].items():
            bad += faults(show, SHOW_FIELDS, slug)
            assert _local(show["cover_url"]).is_file() and _local(show["show_page"]).is_file(), slug
            assert show["members_only"] or show["stories"], f"{slug} has no story to show"
            for story in show["stories"]:
                bad += faults(story, STORY_FIELDS, f"{slug} ep{story.get('episode_num')}")
                if story["stamp"].get("has_time"):
                    _instant(story["stamp"]["iso"])
        for thread in root["developing"]:
            for telling in [thread["latest"], *thread["earlier"]]:
                bad += faults(telling, TELLING_FIELDS, "developing")
        assert bad == []

    def test_every_show_is_in_one_of_the_two_lists(self):
        front = set(_read("api/personal_front.json")["shows"])
        others = _read("api/shows.json")["shows"]
        assert [f for r in others for f in faults(r, OTHER_SHOW_FIELDS, r["id"])] == []
        assert front | {r["id"] for r in others} == set(api.NETWORK_SHOWS)

    def test_the_newest_episodes(self):
        rows = _read("api/episodes.json")["episodes"]
        assert rows and any(r["show_id"] == "nerra_daily" for r in rows), "the widget shows Nerra Daily"
        assert [f for r in rows for f in faults(r, EPISODE_FIELDS, f"{r['show_id']} {r['episode_number']}")] == []

    def test_the_stories_to_follow(self):
        root = _read("api/stories.json")
        assert root["version"] == 1 and isinstance(root["asof"], str)
        bad = []
        for row in root["stories"]:
            bad += faults(row, THREAD_FIELDS, row.get("id", "?"))
            for telling in row["tellings"]:
                bad += faults(telling, THREAD_TELLING_FIELDS, row["id"])
                bad += [f"{row['id']}: {k} is not text" for k in ("title", "language")
                        if telling.get(k) is not None and not isinstance(telling[k], str)]
        assert bad == []

    def test_the_studios_promotions(self):
        root = _read("api/house_ads.json")
        assert root["version"] == 1 and {"en", "ru"} <= set(root["label"])
        assert [f for ad in root["ads"] for f in faults(ad, AD_FIELDS, ad["id"])] == []
        assert all(link.startswith("https://") for ad in root["ads"] for link in ad["links"].values())

    def test_the_launches(self):
        root = _read("api/spacex_launches.json")
        rows = [root["next"], *root["upcoming"], *root["recent"]]
        assert [f for r in rows for f in faults(r, LAUNCH_FIELDS, str(r.get("name")))] == []
        for row in rows:
            _instant(row["net"])
        assert {"launches_ytd", "launches_last_30d", "avg_days_between_last_365d"} <= set(root["stats"])
        assert "starlink_active" in root["fleet"]
        assert all(isinstance(f["flight"], str) for f in root["starship"]["flights"])
        assert all({"month", "count"} <= set(m) for m in root["cadence_monthly"])

    def test_the_archive(self):
        rows = _read("site/data/search-index.json")["episodes"]
        assert len(rows) > 3000
        assert [f for r in rows for f in faults(r, ARCHIVE_FIELDS, f"{r.get('show_slug')} {r.get('episode_num')}")][:20] == []

    def test_the_most_played(self):
        rows = _read("site/data/popular_episodes.json")
        assert [f for r in rows for f in faults(r, POPULAR_FIELDS, str(r.get("title")))] == []
        assert all(r["blog_url"].startswith("blog/") for r in rows)
        _instant(_read("api/op3_stats.json")["fetched_at"])

    def test_the_shows_are_ranked(self):
        shows = _read("api/audience_headline.json")["shows"]
        assert any(isinstance(s.get("downloads_30d"), (int, float)) for s in shows.values())

    @pytest.mark.parametrize("slug", sorted(FEEDS))
    def test_a_shows_feed_and_the_files_beside_its_newest_episodes(self, slug):
        path = ROOT / FEEDS[slug]
        assert path.is_file(), f"the app asks for {FEEDS[slug]}"
        items = ET.parse(path).getroot().findall(".//item")
        assert items, f"{slug} has no episode"
        for item in items[:5]:
            name = item.findtext("title")
            sound = item.find("enclosure")
            assert sound is not None and sound.get("url", "").startswith("https://"), name
            assert item.findtext("link", "").startswith("https://nerranetwork.com/"), name
            datetime.strptime(item.findtext("pubDate"), "%a, %d %b %Y %H:%M:%S %z")
            assert item.findtext("itunes:duration", "", NS), name
            assert item.findtext("itunes:episode", "", NS).isdigit(), name
            for chapters in item.findall("podcast:chapters", NS):
                rows = json.loads(_local(chapters.get("url")).read_text(encoding="utf-8"))["chapters"]
                assert rows and all(isinstance(r["startTime"], (int, float)) and r["title"] for r in rows), name
            for words in item.findall("podcast:transcript", NS):
                if words.get("type") != "text/vtt":
                    continue
                file = _local(words.get("url"))
                assert "-->" in file.read_text(encoding="utf-8"), name
                # An interview's transcript has another name: the guest's words carry no claims file.
                beside = file.with_name(file.name.replace("_transcript.vtt", "_claims.json"))
                if beside != file and beside.is_file():
                    claims = json.loads(beside.read_text(encoding="utf-8"))["claims"]
                    assert [f for c in claims for f in faults(c, CLAIM_FIELDS, f"{name} {c.get('id')}")] == []

    def test_the_lists_of_videos(self):
        bad, own = [], 0
        for path in sorted(ROOT.glob("digests/*/youtube_videos.json")):
            for row in json.loads(path.read_text(encoding="utf-8"))["videos"]:
                bad += faults(row, VIDEO_FIELDS, f"{path.parent.name} {row.get('video_id')}")
                if row.get("publish_at"):
                    _instant(row["publish_at"])
                for field, folder in (("video_url", "/video/"), ("preview_url", "/previews/")):
                    if not row.get(field):
                        continue
                    parts = urlparse(row[field])
                    own += field == "video_url"
                    if not (NETWORK_HOST_RE.search(parts.netloc) and parts.path.startswith(folder) and parts.path.endswith(".mp4")):
                        bad.append(f"{path.parent.name} {row['video_id']}: the app won't play {row[field]}")
        assert bad == []
        assert own, "no Short or episode has a file of its own"

    def test_the_topic_pages(self):
        """Topics have no data file: the app reads the cards and each topic's shows from the pages."""
        html = (ROOT / "topics" / "index.html").read_text(encoding="utf-8")
        card = re.compile(r'<article class="topic-card">\s*<span class="meta">(.*?)</span>\s*'
                          r'<h2><a href="\.\./(topics/[a-z0-9-]+\.html)">(.*?)</a></h2>\s*<p>(.*?)</p>', re.S)
        topics = card.findall(html)
        assert len(topics) >= 5 and len(topics) == html.count('class="topic-card"')
        pages = {_local(s["show_page"]).name for s in _read("api/personal_front.json")["shows"].values()}
        pages |= {Path(urlparse(s["page_url"]).path).name for s in _read("api/shows.json")["shows"]}
        for _count, path, title, _about in topics:
            shows = re.findall(r'class="hub-show-name"><a href="(?:\.\./)+(?:[a-z]+/)?([a-z0-9-]+\.html)"',
                               (ROOT / path).read_text(encoding="utf-8"))
            assert shows and set(shows) <= pages, title
