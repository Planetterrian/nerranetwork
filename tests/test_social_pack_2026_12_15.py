"""The day's social drafts and the Bluesky poster (Dec 15 2026).

engine/social_pack.py drafts one post per platform (Bluesky, Threads,
Mastodon, LinkedIn) for up to eight of the day's stories from
api/personal_front.json; scripts/post_bluesky.py posts the due Bluesky draft
and ships off. These guards run on a synthetic front page, never on the
committed one (a guard that reads today's data must tolerate today).
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import yaml

from engine import funnel, social_pack as sp

ROOT = Path(__file__).resolve().parents[1]
DAY = dt.date(2026, 12, 14)


def _story(slug, ep, hook, **kw):
    base = {
        "slug": slug, "show_name": slug.title(), "hook": hook, "episode_num": ep,
        "date_raw": DAY.isoformat(), "post_url": f"blog/{slug}/ep{ep:03d}.html",
        "image_url": f"https://gallery.nerranetwork.com/{slug}/x.webp",
        "guest": "", "lang": "",
        "headlines": ["Second story of the day", "Third story of the day"],
        "deck": "A sentence from the story with one more fact in it.",
        "sources": [{"outlet": "example.com", "url": "https://example.com/a"},
                    {"outlet": "x.com", "url": "https://x.com/a/status/1"}],
    }
    base.update(kw)
    return base


def _front(**extra_shows):
    shows = {
        "nerra_daily": {"name": "Nerra Daily", "topics": ["daily briefing", "science"],
                        "stories": [_story("nerra_daily", 116, "Monday edition — a launch, a shutdown and a lab result", sources=[],
                                           deck="December 14, 2026 *Hosted by Mira · Episode 116*")]},
        "spacex": {"name": "SpaceX Daily", "topics": ["spacex", "space"],
                   "stories": [_story("spacex", 192, "SpaceX launched the classified USSF-321 mission for the Space Force today and landed the Falcon 9 booster on the droneship.")]},
        "tesla": {"name": "Tesla Shorts Time", "topics": ["tesla", "ev"],
                  "stories": [_story("tesla", 695, "Cybertruck owners gave their trucks the top JD Power score among full-size pickups at 89 out of 100.")]},
        "first_principles": {"name": "First Principles Daily", "topics": ["engineering"],
                             "stories": [_story("first_principles", 191, "Carbon fibre costs twenty dollars a kilogram while its main precursor sits near two dollars.")]},
        "age_of_ai": {"name": "The Age of AI", "stories": [_story("age_of_ai", 9, "A guest on the record about building with AI for a decade.")]},
        "omni_view_europe": {"name": "Omni View Europe", "members_only": True,
                             "stories": [_story("omni_view_europe", 40, "A members-only desk story about the European economy this week.")]},
        "privet_russian": {"name": "Привет, Русский!",
                           "stories": [_story("privet_russian", 60, "Сегодня мы учим слова о погоде и о зиме в большом городе.")]},
        "stale": {"name": "Stale Show", "stories": [_story("stale", 3, "An old story from yesterday that should not be on today's slate.", date_raw="2026-12-13")]},
    }
    shows.update(extra_shows)
    return {"shows": shows}


def _pack(front=None, reach=None):
    return sp.build_pack(DAY, inputs={"front": front or _front(), "reach": reach or {}},
                         now=dt.datetime(2026, 12, 14, 12, tzinfo=dt.timezone.utc))


class TestSlate:
    def test_only_eligible_stories_of_the_day(self):
        shows = [i["show"] for i in _pack()["items"]]
        assert shows[:3] == ["nerra_daily", "spacex", "tesla"]
        for never in ("age_of_ai", "omni_view_europe", "privet_russian", "stale"):
            assert never not in shows

    def test_slots_are_eastern_and_increasing(self):
        items = _pack()["items"]
        assert [i["slot_et"] for i in items] == list(sp.SLOTS_ET[:len(items)])
        assert items[0]["slot_utc"] == "2026-12-14T12:30:00Z"  # 7:30 EST

    def test_no_more_than_the_grid(self):
        extra = {f"show{i}": {"name": f"Show {i}", "stories": [_story(f"show{i}", 3 * i + 2, f"Story number {i} is a sentence long enough to be a hook for a post.")]}
                 for i in range(20)}
        assert len(_pack(_front(**extra))["items"]) == len(sp.SLOTS_ET)

    def test_audience_ranks_after_the_leads(self):
        extra = {"small": {"name": "Small", "stories": [_story("small", 5, "A small show's story that is long enough to be a hook here.")]},
                 "big": {"name": "Big", "stories": [_story("big", 5, "A big show's story that is long enough to be a hook here too.")]}}
        shows = [i["show"] for i in _pack(_front(**extra), {"big": 900, "small": 10})["items"]]
        assert shows.index("big") < shows.index("small")


class TestAsks:
    def test_nerra_daily_always_asks_for_the_email(self):
        for ep in range(1, 7):
            assert sp.ask_for("nerra_daily", ep) == sp.ASK_EMAIL

    def test_rotation(self):
        assert [sp.ask_for("spacex", n) for n in (3, 4, 5)] == [sp.ASK_EMAIL, sp.ASK_SISTER, sp.ASK_NONE]

    def test_one_house_ad_a_day_when_a_paired_show_published(self):
        items = _pack()["items"]
        sister = [i for i in items if i["ask"] == sp.ASK_SISTER]
        assert len(sister) == 1 and sister[0]["show"] == "first_principles"
        bsky = sister[0]["posts"]["bluesky"]["text"]
        from engine.brand import sister_brand_label
        assert sister_brand_label("en") in bsky

    def test_a_house_ad_link_is_convention_v1(self):
        item = next(i for i in _pack()["items"] if i["ask"] == sp.ASK_SISTER)
        uri = item["posts"]["bluesky"]["facet_links"][0]["uri"]
        q = parse_qs(urlparse(uri).query)
        assert q["utm_source"] == ["nerra"] and q["utm_medium"] == ["social"]
        assert funnel.parse_cross_campaign(q["utm_campaign"][0])["sender"] == "nerra"

    def test_email_ask_link_is_tagged_to_the_episode(self):
        item = next(i for i in _pack()["items"] if i["show"] == "spacex")
        assert item["ask"] == sp.ASK_EMAIL  # 192 % 3 == 0
        threads = item["posts"]["threads"]["text"]
        assert ("nerra-daily.html" in threads
                or funnel.NERRA_DAILY_TYPED_ADDRESS in threads)  # short form when the URL won't fit
        for platform in ("mastodon", "linkedin"):
            text = item["posts"][platform]["text"]
            url = next(w for w in text.split() if "nerra-daily.html" in w)
            q = parse_qs(urlparse(url).query)
            assert q["utm_source"] == [platform] and q["utm_medium"] == ["social"]
            assert funnel.parse_campaign_id(q["utm_campaign"][0]).variant == "email"
        facet = item["posts"]["bluesky"]["facet_links"][0]
        assert facet["text"] == funnel.NERRA_DAILY_TYPED_ADDRESS
        assert "utm_source=bluesky" in facet["uri"]


class TestPosts:
    @pytest.fixture()
    def items(self):
        return _pack()["items"]

    def test_every_post_fits_its_platform(self, items):
        for item in items:
            assert set(item["posts"]) == set(sp.PLATFORMS), item["show"]
            for platform, post in item["posts"].items():
                assert sp.weighted_length(post["text"], platform) <= sp.LIMITS[platform]

    def test_episode_links_parse_as_posts_from_the_platform(self, items):
        for item in items:
            for platform, post in item["posts"].items():
                q = parse_qs(urlparse(post["link"]).query)
                camp = funnel.parse_campaign_id(q["utm_campaign"][0])
                assert camp.kind == "post" and camp.show == item["show"]
                assert camp.episode == item["episode"]
                assert q["utm_source"] == [platform]
                assert platform in funnel.SOURCES

    def test_bluesky_text_carries_no_raw_url(self, items):
        for item in items:
            assert "http" not in item["posts"]["bluesky"]["text"]

    def test_a_hook_is_never_cut_below_the_floor(self, items):
        for item in items:
            for platform in ("bluesky", "threads", "mastodon"):
                head = item["posts"][platform]["text"].split("\n\n")[0]
                assert len(head.rstrip("…")) >= min(len(head), len(item["show_name"]) + sp.MIN_HOOK_CHARS) - 1

    def test_linkedin_says_how_it_was_made(self, items):
        from engine.brand import SOCIAL_AI_NOTE, SOCIAL_AI_NOTE_NO_SOURCES
        for item in items:
            text = item["posts"]["linkedin"]["text"]
            assert SOCIAL_AI_NOTE_NO_SOURCES in text
        nd = next(i for i in items if i["show"] == "nerra_daily")["posts"]["linkedin"]["text"]
        assert SOCIAL_AI_NOTE not in nd  # no sources listed, so no sources promised
        assert "Hosted by Mira" not in nd  # an episode header is not a deck

    def test_x_is_never_named_as_a_source(self, items):
        sx = next(i for i in items if i["show"] == "spacex")["posts"]["linkedin"]["text"]
        assert "Sources include example.com." in sx

    def test_hashtags_skip_the_first_word_and_generic_words(self):
        tags = sp._hashtags({"hook": "Imagine telling an AI to fix the safety rules for News Power today"},
                            {"topics": ["ai", "narrative"]}, 3)
        assert "Imagine" not in tags and "News" not in tags and "Power" not in tags
        assert "AI" in tags

    def test_possessives_do_not_make_tags(self):
        tags = sp._hashtags({"hook": "NASA's Odyssey spacecraft shut down after 25 years at Mars."}, {}, 3)
        assert not any(t.endswith("sOdyssey") for t in tags)


class TestLengths:
    def test_mastodon_counts_a_url_as_23(self):
        text = "x " + "https://example.com/" + "a" * 200
        assert sp.weighted_length(text, sp.MASTODON) == 2 + 23

    def test_bluesky_counts_graphemes(self):
        assert sp.graphemes("é") == 1

    def test_short_address(self):
        assert sp.short_address("https://www.superpoolsai.com/nfl-playoff-pools.html?utm_source=nerra") == "superpoolsai.com/nfl-playoff-pools"
        assert sp.short_address(funnel.nerra_daily_signup_link("spacex", 1)) == funnel.NERRA_DAILY_TYPED_ADDRESS


class TestCsv:
    def test_rows_match_posts(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("bsp", ROOT / "scripts" / "build_social_pack.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        pack = _pack()
        import csv
        import io
        rows = list(csv.DictReader(io.StringIO(mod.to_csv(pack))))
        assert len(rows) == sum(len(i["posts"]) for i in pack["items"])
        assert set(rows[0]) == set(sp.CSV_COLUMNS)


def _poster():
    import importlib.util
    spec = importlib.util.spec_from_file_location("post_bluesky", ROOT / "scripts" / "post_bluesky.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestPoster:
    def test_posting_ships_off(self):
        cfg = yaml.safe_load((ROOT / "shows" / "contracts" / "social.yaml").read_text())
        assert cfg["bluesky"]["post"] is False

    def test_due_rails(self):
        pb = _poster()
        pack = _pack()
        first = pack["items"][0]
        at = dt.datetime(2026, 12, 14, 12, 40, tzinfo=dt.timezone.utc)  # 7:40 ET
        due = pb.due_items(pack, at, ledger={}, max_late_hours=3)
        assert [i["id"] for i in due] == [first["id"]]
        # Posted already: refused.
        assert pb.due_items(pack, at, ledger={pb.ledger_key(first["id"]): {}}, max_late_hours=3) == []
        # Too early.
        early = dt.datetime(2026, 12, 14, 12, 0, tzinfo=dt.timezone.utc)
        assert pb.due_items(pack, early, ledger={}, max_late_hours=3) == []
        # Too late for the first slot, but later slots are due, newest first.
        late = dt.datetime(2026, 12, 14, 17, 10, tzinfo=dt.timezone.utc)  # 12:10 ET
        due = pb.due_items(pack, late, ledger={}, max_late_hours=3)
        assert due and first["id"] not in [i["id"] for i in due]
        slots = [i["slot_utc"] for i in due]
        assert slots == sorted(slots, reverse=True) and slots[0] <= "2026-12-14T17:10:00Z"
        # A pack for another day posts nothing.
        nextday = dt.datetime(2026, 12, 15, 13, 0, tzinfo=dt.timezone.utc)
        assert pb.due_items(pack, nextday, ledger={}, max_late_hours=3) == []

    def test_facets_use_utf8_byte_offsets(self):
        pb = _poster()
        text = "Привет — café: nerranetwork.com/nerra-daily\n\n#SpaceX #AI"
        post = {"facet_links": [{"text": "nerranetwork.com/nerra-daily", "uri": "https://nerranetwork.com/x"}]}
        fs = pb.facets(text, post)
        raw = text.encode("utf-8")
        got = {raw[f["index"]["byteStart"]:f["index"]["byteEnd"]].decode() for f in fs}
        assert got == {"nerranetwork.com/nerra-daily", "#SpaceX", "#AI"}

    def test_dry_run_without_the_switch_posts_nothing(self, tmp_path, monkeypatch, capsys):
        pb = _poster()
        pack = _pack()
        pack["day"] = sp.eastern_today().isoformat()
        now = dt.datetime.now(dt.timezone.utc)
        pack["items"][0]["slot_utc"] = (now - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        pj = tmp_path / "pack.json"
        pj.write_text(json.dumps(pack))
        monkeypatch.setattr(pb, "PACK_JSON", pj)
        monkeypatch.setattr(pb, "LEDGER", tmp_path / "ledger.json")
        monkeypatch.setenv("BLUESKY_HANDLE", "h")
        monkeypatch.setenv("BLUESKY_APP_PASSWORD", "p")
        monkeypatch.setattr(pb, "Client", lambda *a: (_ for _ in ()).throw(AssertionError("no sign-in while off")))
        assert pb.main(["--post"]) == 0
        assert "[dry run]" in capsys.readouterr().out
        assert not (tmp_path / "ledger.json").exists()

    def test_record_shape(self):
        pb = _poster()
        post = _pack()["items"][1]["posts"]["bluesky"]
        rec = pb.record(post, dt.datetime(2026, 12, 14, 14, tzinfo=dt.timezone.utc))
        assert rec["$type"] == "app.bsky.feed.post"
        assert rec["embed"]["external"]["uri"] == post["link"]
        assert sp.graphemes(rec["text"]) <= 300


class TestWiring:
    def test_post_job_is_skipped_until_the_variable_is_on(self):
        wf = yaml.safe_load((ROOT / ".github" / "workflows" / "social-pack.yml").read_text())
        assert "vars.SOCIAL_BLUESKY == 'on'" in wf["jobs"]["post"]["if"]
        assert wf["jobs"]["draft"]["runs-on"] == "ubuntu-26.04"

    def test_sister_brand_social_surface_exists(self):
        from engine import sister_brands
        assert "social" in sister_brands.SURFACES
        assert sister_brands.SURFACE_MEDIUM["social"] in funnel.CROSS_MEDIA

    def test_worker_keeps_the_new_source_tags(self):
        handlers = (ROOT / "workers" / "gallery" / "src" / "handlers.ts").read_text()
        for src in funnel.SOCIAL_SOURCES:
            assert f'"{funnel.source_tag(src)}"' in handlers


class TestFeeds:
    """One RSS feed per platform, for a scheduler that posts from a feed."""

    def _pack(self):
        import datetime as dt
        return sp.build_pack(dt.date(2026, 12, 14))

    def test_every_platform_has_entries_with_tagged_links(self):
        pack = self._pack()
        if not pack["items"]:
            pytest.skip("no stories for the fixture day in api/personal_front.json")
        for platform in sp.PLATFORMS:
            entries = sp.feed_entries(pack, platform)
            assert entries
            for e in entries:
                assert f"utm_source={platform}" in e["link"]
                assert "utm_medium=social" in e["link"]
                assert "http" not in e["title"], "a feed title never carries a URL"
                assert e["guid"].endswith(f"-{platform}")

    def test_linkedin_title_carries_the_hook_not_the_heading(self):
        pack = self._pack()
        if not pack["items"]:
            pytest.skip("no stories for the fixture day")
        for e in sp.feed_entries(pack, sp.LINKEDIN):
            assert ", episode " not in e["title"].split(":")[0]
            assert ": " in e["title"]

    def test_xml_round_trips_and_escapes(self):
        entries = [{
            "guid": "2026-12-14-x-ep001-threads", "title": "A & B <c>",
            "text": "A & B <c>\n\nhttps://nerranetwork.com/?a=1&b=2",
            "link": "https://nerranetwork.com/?a=1&b=2",
            "published": "2026-12-14T14:00:00Z",
            "image_url": "https://gallery.nerranetwork.com/x.thumb.webp",
        }]
        xml = sp.feed_xml("threads", entries)
        assert sp.parse_feed(xml) == entries

    def test_merge_replaces_by_guid_and_caps(self):
        old = [{"guid": f"g{i}", "published": f"2026-12-{i:02d}T12:00:00Z", "link": "old"}
               for i in range(1, 31)]
        new = [{"guid": "g30", "published": "2026-12-30T12:00:00Z", "link": "new"}]
        merged = sp.merge_feed_entries(new, old)
        assert len(merged) == sp.FEED_MAX_ITEMS
        assert merged[0] == new[0]
        assert [e["guid"] for e in merged].count("g30") == 1

    def test_parse_feed_tolerates_garbage(self):
        assert sp.parse_feed("not xml") == []

    def test_workflow_commits_the_feeds(self):
        text = (ROOT / ".github" / "workflows" / "social-pack.yml").read_text()
        assert text.count("api/social/*.xml") == 2
