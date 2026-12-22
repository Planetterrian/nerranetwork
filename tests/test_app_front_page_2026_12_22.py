"""The app reads the front page's own Developing stories (Dec 22 2026).

The iOS app lays out Today from the site's published files. Developing
stories had no file: the threads exist only in the rendered page. The
homepage build now hands the SAME list to ``write_personal_front``, which
writes it as ``developing`` in ``api/personal_front.json`` (a file every
homepage-committing workflow already stages), so the app never runs a
second matcher beside ``engine.newsroom.developing_stories``.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import generate_html as gh

ROOT = Path(__file__).resolve().parent.parent

THREADS = [{
    "days": 3,
    "shows": [{"name": "SpaceX Daily", "show_page": "spacex.html", "brand_color": "#1A5CFF"},
              {"name": "Fascinating Frontiers", "show_page": "fascinating-frontiers.html",
               "brand_color": "#000"}],
    "latest": {"headline": "Super Heavy completes its first Florida propellant load",
               "url": "blog/spacex/ep199.html", "show_name": "SpaceX Daily",
               "stamp": {"iso": "2026-12-21T11:04:00Z", "label": "Dec 21, 6:04 AM ET",
                         "day": "2026-12-21", "is_today": True}},
    "earlier": [{"headline": "Booster arrives at Pad 39A", "url": "",
                 "show_name": "Fascinating Frontiers",
                 "stamp": {"iso": "2026-12-19", "day": "2026-12-19", "is_today": False}}],
}]


class TestDevelopingJson:
    def test_rows_carry_the_page_threads_and_nothing_time_of_day_dependent(self):
        rows = gh.developing_json(THREADS)
        assert rows == [{
            "days": 3,
            "shows": ["SpaceX Daily", "Fascinating Frontiers"],
            "latest": {"headline": "Super Heavy completes its first Florida propellant load",
                       "url": "blog/spacex/ep199.html", "show_name": "SpaceX Daily",
                       "day": "2026-12-21", "iso": "2026-12-21T11:04:00Z"},
            "earlier": [{"headline": "Booster arrives at Pad 39A", "url": "",
                         "show_name": "Fascinating Frontiers",
                         "day": "2026-12-19", "iso": "2026-12-19"}],
        }]
        # "is_today" and the rendered label change with the clock; a row that
        # carried them would rewrite the file on every build.
        assert "is_today" not in json.dumps(rows) and "label" not in json.dumps(rows)

    def test_a_headline_is_never_clipped(self):
        long = "A " + "very " * 60 + "long headline"
        rows = gh.developing_json([{"days": 2, "shows": [], "latest": {"headline": long}}])
        assert rows[0]["latest"]["headline"] == long

    def test_a_thread_with_no_latest_headline_is_left_out(self):
        assert gh.developing_json([{"days": 2, "latest": {}}, {"days": 2}]) == []

    def test_nothing_in_gives_an_empty_list(self):
        assert gh.developing_json(None) == [] and gh.developing_json([]) == []


class TestWrittenWithTheFrontPage:
    def _write(self, tmp_path, **kwargs):
        out = gh.write_personal_front([], gallery_root=tmp_path,
                                      now=datetime(2026, 12, 22, 12, tzinfo=timezone.utc),
                                      output_dir=tmp_path, **kwargs)
        return json.loads(Path(out).read_text(encoding="utf-8"))

    def test_the_homepage_list_is_written(self, tmp_path):
        doc = self._write(tmp_path, developing=THREADS)
        assert doc["developing"][0]["latest"]["url"] == "blog/spacex/ep199.html"
        assert set(doc) == {"generated_at", "per_show", "shows", "developing"}

    def test_an_empty_list_is_written_as_empty_not_left_out(self, tmp_path):
        # "the page has no developing story today" is a fact the app shows as
        # no section; it must not read as "an old file with no such key".
        assert self._write(tmp_path, developing=[])["developing"] == []

    def test_a_caller_that_passes_nothing_writes_no_key(self, tmp_path):
        assert "developing" not in self._write(tmp_path)

    def test_the_homepage_build_passes_its_own_list(self):
        src = (ROOT / "generate_html.py").read_text(encoding="utf-8")
        call = re.search(r"write_personal_front\(shows, gallery_root=gallery_root, now=now,\s*"
                         r"output_dir=output_dir, developing=developing\)", src)
        assert call, "the homepage build must hand its Developing list to the file"
        # One matcher: the list handed over is the one the template renders.
        assert src.count("_nr.developing_stories(") == 1


class TestDocs:
    def test_the_app_doc_names_the_field_and_the_popular_file(self):
        doc = (ROOT / "docs" / "ios_app.md").read_text(encoding="utf-8")
        assert "`developing`" in doc and "site/data/popular_episodes.json" in doc
