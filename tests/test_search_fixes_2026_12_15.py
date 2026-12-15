"""Dec 15 2026: every canonical is absolute, every page description fits.

Guards:

* ``_member_page_context`` never hands a template a relative canonical
  (``/app.html`` shipped ``href="app.html"``, which search engines ignore).
* ``base.html.j2`` fits a page's own meta description through
  ``engine.titles.fit_description`` and leaves ``og:description`` whole.
* No committed root page carries a relative canonical.
"""

from __future__ import annotations

import re
from pathlib import Path

import generate_html as G
from engine import titles as T

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://nerranetwork.com"


def test_member_page_canonical_is_absolute():
    ctx = G._member_page_context("T | Nerra Network", "A description.", "app.html")
    assert ctx["canonical_url"] == f"{SITE}/app.html"
    kept = G._member_page_context("T", "D.", f"{SITE}/join.html")
    assert kept["canonical_url"] == f"{SITE}/join.html"


def test_app_page_renders_an_absolute_canonical(tmp_path):
    out = G.generate_app_page(output_dir=tmp_path)
    html = out.read_text(encoding="utf-8")
    assert f'<link rel="canonical" href="{SITE}/app.html">' in html
    assert f'<meta property="og:url" content="{SITE}/app.html">' in html


def test_base_template_fits_the_meta_description():
    long = ("First sentence that says what the page is about in plain words. "
            "Second sentence that adds a good deal more detail about the page. "
            "Third sentence that pushes the whole description far past the budget.")
    assert len(long) > T.META_DESCRIPTION_MAX
    env = G._get_jinja_env()
    ctx = G._member_page_context("T | Nerra Network", long, "app.html")
    html = env.get_template("app_page.html.j2").render(**ctx)
    desc = re.search(r'<meta name="description" content="([^"]*)"', html).group(1)
    assert desc == T.fit_description(long)
    assert len(desc) <= T.META_DESCRIPTION_MAX and desc.endswith(".")
    og = re.search(r'<meta property="og:description" content="([^"]*)"', html).group(1)
    assert "Third sentence" in og


def test_no_committed_root_page_has_a_relative_canonical():
    bad = []
    for page in sorted(ROOT.glob("*.html")):
        m = re.search(r'<link rel="canonical" href="([^"]*)"',
                      page.read_text(encoding="utf-8", errors="ignore"))
        if m and not m.group(1).startswith("https://"):
            bad.append((page.name, m.group(1)))
    assert not bad, bad
