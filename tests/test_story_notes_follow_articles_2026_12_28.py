"""Dec 28 2026: a story note is printed under the article it was written for.

run_show writes the "already covered" and "same story as article #N" notes on
the fetched list, then the date probe re-sorts that list and the stale gate
drops articles from it, and the prompt listing read the notes back by
position. The probe dated 20-30 of the 60 listed articles on nearly every
episode from Nov 28 to Dec 27, on eighteen shows, so notes stood under other
stories: "include it only if something is new, do not make it the hook" under
a story no episode had told, and "same story as article #7" under and pointing
at stories that had nothing to do with each other.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.story_clusters import (  # noqa: E402
    annotate_articles, cluster_articles, follow_clusters, notes_for, retold_clusters)
from engine.story_recurrence import RecurrenceIndex, follow_notes  # noqa: E402
from engine.story_recurrence import annotate_articles as recurrence_notes  # noqa: E402


def _art(title, date, desc=""):
    return {"title": title, "published_date": date, "description": desc,
            "url": "https://example.com/" + re.sub(r"\W+", "-", title.lower())}


def _pool():
    """Newest first by feed date, as the notes see it. Google News dates its
    items by when it indexed them, so the old stories sit on top."""
    return [
        _art("Starlink wins FCC waiver for direct to cell in rural Alaska", "2026-12-24T09:00"),
        _art("Boca Chica park swap approved by Texas commission after lawsuit", "2026-12-24T08:00"),
        _art("SpaceX limits Starlink speeds in Ukraine over drone warfare use", "2026-12-24T07:00"),
        _art("Rocket Lab delays Neutron debut to spring after tank test", "2026-12-24T06:00"),
        _art("Starlink speeds in Ukraine limited by SpaceX over drone warfare, letter says",
             "2026-12-24T05:00"),
        _art("Crew-13 docks at the station with four astronauts aboard", "2026-12-24T04:00"),
    ]


WINDOW = [{"date": "2026-12-22",
           "headlines": ["Boca Chica park swap approved by Texas commission after lawsuit"]}]


def _redate(arts):
    """The date probe: pages give the first two their real, older dates."""
    arts[0]["published_date"] = "2026-12-23T01:00"
    arts[1]["published_date"] = "2026-12-22T01:00"
    arts.sort(key=lambda a: a["published_date"], reverse=True)


class TestNotesFollow:
    def test_an_already_covered_note_stays_with_its_article(self):
        arts = _pool()
        noted = list(arts)
        notes = recurrence_notes(arts, RecurrenceIndex(WINDOW, exclude_date="2026-12-24"))
        assert [noted[i]["title"][:10] for i in notes] == ["Boca Chica"]
        _redate(arts)
        # What the listing did: position 1 is now another story.
        assert not arts[next(iter(notes))]["title"].startswith("Boca Chica")
        moved = follow_notes(notes, noted, arts)
        assert [arts[i]["title"][:10] for i in moved] == ["Boca Chica"]
        assert list(moved.values()) == list(notes.values())

    def test_a_dropped_article_takes_its_note_with_it(self):
        arts = _pool()
        noted = list(arts)
        kept = [a for a in arts if not a["title"].startswith("Boca Chica")]
        assert follow_notes({1: "note", 5: "crew"}, noted, kept) == {4: "crew"}

    def test_an_unmoved_list_is_unchanged(self):
        arts = _pool()
        notes = {0: "a", 3: "b"}
        assert follow_notes(notes, list(arts), arts) == notes
        assert follow_notes({}, arts, arts) == {}


class TestClustersFollow:
    def test_the_note_names_the_lead_by_its_printed_number(self):
        arts = _pool()
        noted = list(arts)
        clusters = cluster_articles(arts)
        assert clusters == [[2, 4]]
        _redate(arts)
        moved = follow_clusters(clusters, noted, arts)
        assert [[arts[i]["title"][:20] for i in g] for g in moved] == [
            ["SpaceX limits Starli", "Starlink speeds in U"]]
        (idx, note), = notes_for(moved, arts).items()
        number = int(re.search(r"article #(\d+)", note).group(1))
        assert arts[number - 1]["title"].startswith("SpaceX limits Starlink")
        assert arts[idx]["title"].startswith("Starlink speeds in Ukraine")

    def test_a_dropped_lead_hands_the_group_on_and_one_member_is_no_group(self):
        arts = _pool()
        noted = list(arts)
        kept = [a for a in arts if a is not noted[2]]
        assert follow_clusters([[2, 4, 5]], noted, kept) == [[3, 4]]
        assert follow_clusters([[2, 4]], noted, kept) == []

    def test_the_retold_check_reads_the_right_headlines(self):
        arts = _pool()
        noted = list(arts)
        clusters = cluster_articles(arts)
        _redate(arts)
        digest = (
            "### Top News\n\n1. **SpaceX limits Starlink speeds in Ukraine over drone warfare**\n"
            "Body. Source: https://a\n\n2. **Starlink speeds in Ukraine limited over drone "
            "warfare, letter says**\nBody. Source: https://b\n\n3. **Crew-13 docks at the station "
            "with four astronauts**\nBody. Source: https://c\n")
        assert retold_clusters(digest, arts, follow_clusters(clusters, noted, arts))

    def test_annotate_is_the_same_two_steps(self):
        arts = _pool()
        assert annotate_articles(arts) == notes_for(cluster_articles(arts), arts)


class TestWiring:
    SRC = (ROOT / "run_show.py").read_text(encoding="utf-8")

    def test_the_notes_are_re_keyed_after_the_last_change_to_the_list(self):
        snapshot = self.SRC.index("_noted_articles = list(articles)")
        probe = self.SRC.index("probe_page_dates(articles")
        stale = self.SRC.index("articles, _stale = drop_stale_articles(")
        follow = self.SRC.index("_recurrence_notes = follow_notes(")
        listing = self.SRC.index("_recurrence_notes[i - 1]")
        assert snapshot < probe < stale < follow < listing
        assert follow < self.SRC.index("_cluster_notes = notes_for(_article_clusters, articles)") < listing

    def test_nothing_reorders_the_list_between_the_notes_and_the_prompt(self):
        body = self.SRC[self.SRC.index("_recurrence_notes = follow_notes("):
                        self.SRC.index('news_section = "\\n\\n".join(news_lines)')]
        assert not re.search(r"(?m)^\s*articles(?:, \w+)? = |articles\.sort\(", body)
