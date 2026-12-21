"""The public story file the app's "follow a story" reads (Dec 21 2026).

``scripts/sync_story_catalog.py --report`` also writes ``api/stories.json``:
each story a listener can follow, with the episodes that told it. Built from
the content lake only, so nothing members-only and nothing about a listener
can be in it.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import sync_story_catalog as ssc  # noqa: E402
from engine import content_lake  # noqa: E402

TODAY = dt.date(2026, 12, 21)

MERGER = """# Show

### Top News

1. **SpaceX and Tesla boards study a merger of the two companies: Reuters**
Both boards formed committees on Tuesday. Source: https://www.reuters.com/a/merger
"""

MERGER_AGAIN = """# Show

### Top News

1. **Tesla and SpaceX director committees study the merger proposal**
The committees met again. Source: https://www.cnbc.com/a/merger

2. **SpaceX and Tesla boards study a merger of the two companies, second item**
A second item on the same story. Source: https://www.cnbc.com/a/merger-two
"""

KENYA = """# Show

### Top News

1. **Kenya confirms a second Ebola case inside quarantine**
Health officials said Tuesday. Source: https://example.org/kenya
"""

ESSAY = """> **Wolves entering 29 Wisconsin counties cut deer-vehicle collisions by about 24 percent.**

## Segment 1 — The Setup

Wolves came back. See https://pnas.org/wolves
"""


def _day(n: int) -> str:
    return (TODAY - dt.timedelta(days=n)).isoformat()


def _record(slug, ep, date, digest, language="en"):
    return content_lake.EpisodeRecord(
        show_slug=slug, episode_num=ep, date=date, title="t", hook="h", digest_md=digest,
        podcast_script="", summary="", headlines=[], source_urls=[], entities=[], topics=[],
        word_count=1, show_name=slug.title(), language=language)


def _lake(tmp_path, records):
    db = tmp_path / "lake.db"
    for r in records:
        content_lake.store_episode(r, db_path=db)
    content_lake.rebuild_story_ids(db_path=db)
    return db


class TestBuildStories:
    def test_one_story_told_by_two_shows_lists_both_episodes_oldest_first(self, tmp_path):
        db = _lake(tmp_path, [_record("spacex", 1, _day(9), MERGER),
                              _record("tesla", 9, _day(8), MERGER_AGAIN)])
        doc = ssc.build_stories(TODAY, db_path=db)
        assert doc["version"] == ssc.STORIES_VERSION and doc["asof"] == TODAY.isoformat()
        story = next(s for s in doc["stories"] if "merger" in s["title"])
        assert [(t["show"], t["episode"]) for t in story["tellings"]] == [("spacex", 1), ("tesla", 9)]
        assert story["first"] == _day(9) and story["last"] == _day(8)
        # The first telling carries the story's own title, so it is not repeated.
        assert "title" not in story["tellings"][0]
        assert story["tellings"][1]["title"].startswith("Tesla and SpaceX")

    def test_two_items_of_one_story_in_one_episode_are_one_telling(self, tmp_path):
        db = _lake(tmp_path, [_record("spacex", 1, _day(2), MERGER),
                              _record("tesla", 9, _day(1), MERGER_AGAIN)])
        doc = ssc.build_stories(TODAY, db_path=db)
        for s in doc["stories"]:
            keys = [(t["show"], t["episode"]) for t in s["tellings"]]
            assert len(keys) == len(set(keys))

    def test_a_story_told_once_is_listed_only_while_recent(self, tmp_path):
        db = _lake(tmp_path, [_record("omni_view", 5, _day(ssc.STORIES_SINGLE_DAYS), KENYA)])
        assert ssc.build_stories(TODAY, db_path=db)["stories"] == []
        db2 = _lake(tmp_path / "b", [_record("omni_view", 6, _day(ssc.STORIES_SINGLE_DAYS - 1), KENYA)])
        assert len(ssc.build_stories(TODAY, db_path=db2)["stories"]) == 1

    def test_nothing_older_than_the_window(self, tmp_path):
        db = _lake(tmp_path, [_record("spacex", 1, _day(ssc.STORIES_WINDOW_DAYS + 3), MERGER),
                              _record("tesla", 9, _day(ssc.STORIES_WINDOW_DAYS + 2), MERGER_AGAIN)])
        assert ssc.build_stories(TODAY, db_path=db)["stories"] == []

    def test_an_essay_and_the_combined_edition_are_never_stories_to_follow(self, tmp_path):
        db = _lake(tmp_path, [_record("unintended_consequences", 3, _day(0), ESSAY),
                              _record("nerra_daily", 80, _day(0), KENYA)])
        assert ssc.build_stories(TODAY, db_path=db)["stories"] == []

    def test_a_telling_in_another_language_says_so(self, tmp_path):
        db = _lake(tmp_path, [_record("finansy_prosto", 4, _day(0), KENYA, language="ru")])
        (story,) = ssc.build_stories(TODAY, db_path=db)["stories"]
        assert story["tellings"][0]["language"] == "ru"

    def test_newest_story_first_and_the_same_lake_gives_the_same_file(self, tmp_path):
        db = _lake(tmp_path, [_record("spacex", 1, _day(2), MERGER),
                              _record("omni_view", 6, _day(0), KENYA)])
        a, b = ssc.build_stories(TODAY, db_path=db), ssc.build_stories(TODAY, db_path=db)
        assert a == b
        assert [s["last"] for s in a["stories"]] == sorted((s["last"] for s in a["stories"]), reverse=True)


class TestWriteStories:
    def test_the_file_is_valid_json_one_story_a_line(self, tmp_path):
        db = _lake(tmp_path, [_record("spacex", 1, _day(2), MERGER),
                              _record("omni_view", 6, _day(0), KENYA)])
        doc = ssc.build_stories(TODAY, db_path=db)
        out = tmp_path / "stories.json"
        ssc.write_stories(doc, out)
        text = out.read_text(encoding="utf-8")
        assert json.loads(text) == doc
        assert len(text.splitlines()) == len(doc["stories"]) + 2

    def test_an_empty_list_still_writes_valid_json(self, tmp_path):
        out = tmp_path / "stories.json"
        ssc.write_stories({"version": 1, "asof": "2026-12-21", "stories": []}, out)
        assert json.loads(out.read_text(encoding="utf-8"))["stories"] == []


class TestWiring:
    def test_the_workflow_commits_the_file_it_writes(self):
        wf = (ROOT / ".github/workflows/story-catalog.yml").read_text(encoding="utf-8")
        assert "api/stories.json" in wf

    def test_an_empty_lake_never_overwrites_the_committed_file(self):
        src = (ROOT / "scripts/sync_story_catalog.py").read_text(encoding="utf-8")
        assert 'if stories["stories"]:' in src and "kept as committed" in src


class TestAnEpisodePageOpensAtAStory:
    """A shared clip is a link to the episode page with ``#t=<seconds>``;
    the site's player starts there on the first press of Play."""

    SRC = (ROOT / "assets/js/nn-player.js").read_text(encoding="utf-8")

    def test_the_player_reads_the_start_from_the_address(self):
        assert "function hashStart()" in self.SRC
        assert "window.addEventListener('hashchange', applyHashStart)" in self.SRC

    def test_it_applies_to_the_pages_one_episode_card_only(self):
        body = self.SRC[self.SRC.index("function applyHashStart()"):self.SRC.index("function recue()")]
        assert "p.card" in body and "cards.length !== 1" in body

    def test_a_saved_place_is_not_overwritten_before_play(self):
        body = self.SRC[self.SRC.index("function applyHashStart()"):self.SRC.index("function recue()")]
        assert "positions[" not in body and "save(" not in body

    def test_the_card_says_where_it_starts(self):
        assert "'Starts at ' + clock(startAt)" in self.SRC
        assert "'Play from ' + clock(startAt)" in self.SRC


@pytest.mark.live_data
class TestCommittedFile:
    def test_committed_file_obeys_the_rules(self):
        """Reads what the nightly job committed (listed in
        tests/live_data_tests.txt): shape only, so it tolerates any day."""
        import yaml

        doc = json.loads((ROOT / "api/stories.json").read_text(encoding="utf-8"))
        assert doc["version"] == ssc.STORIES_VERSION
        gated = set()
        for path in (ROOT / "shows").glob("*.yaml"):
            if path.name.startswith("_") or path.name == "network_meta.yaml":
                continue
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            mode = ((raw.get("access") or {}).get("mode")) or "public"
            if mode == "members_only":
                gated.add(path.stem)
        for s in doc["stories"]:
            assert s["id"].startswith("st_") and s["title"].strip()
            assert s["tellings"], s["id"]
            assert s["first"] <= s["last"]
            for t in s["tellings"]:
                assert t["show"] not in gated, f"members-only show in the public story file: {t['show']}"
                assert t["show"] not in ssc.STORIES_SKIP_SHOWS
                assert isinstance(t["episode"], int)
