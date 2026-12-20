"""The file that lets a Nerra web link open the iPhone and iPad app.

Apple reads ``/.well-known/apple-app-site-association`` from the site.
GitHub Pages serves a dot folder only while ``.nojekyll`` is at the root.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AASA = ROOT / ".well-known" / "apple-app-site-association"


def test_file_is_json_and_names_the_app():
    data = json.loads(AASA.read_text(encoding="utf-8"))
    details = data["applinks"]["details"]
    assert [d["appIDs"] for d in details] == [["GZ9G6943WH.com.planetterrianventures.nerra"]]


def test_only_episode_posts_open_the_app():
    data = json.loads(AASA.read_text(encoding="utf-8"))
    paths = [c["/"] for d in data["applinks"]["details"] for c in d["components"]]
    assert paths == ["/blog/*/ep*.html"]


def test_pages_serves_the_dot_folder():
    assert (ROOT / ".nojekyll").exists()
