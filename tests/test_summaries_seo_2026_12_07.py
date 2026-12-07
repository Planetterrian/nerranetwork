"""Dec 7 2026 (weekly SEO run): a summaries page never repeats its show page's
search snippet.

Every English ``<show>-summaries.html`` inherited the show page's approved
meta description (docs/seo-titles-final.md, pinned onto the registry by
``_apply_seo_meta_overrides``) and was titled "<Show> | Summaries". Both
pages are in sitemap.xml, so 29 shows offered Google two indexed pages with
one identical description. The guard renders the CURRENT template into
``tmp_path``; it never reads a committed page.
"""
from __future__ import annotations

import html as _html
import re

import pytest

import generate_html as g
from engine import show_lang
from engine.titles import WEB_TITLE_SEPARATOR

ENGLISH = [s for s in g.NETWORK_SHOWS if show_lang.page_lang(s) == "en"]


def _meta(html: str, attr: str, name: str) -> str:
    m = re.search(rf'<meta {attr}="{re.escape(name)}" content="([^"]*)"', html)
    assert m, f"no {name} meta"
    return m.group(1)


@pytest.mark.parametrize("slug", ENGLISH)
def test_summaries_page_has_its_own_title_and_description(slug, tmp_path):
    path = g.generate_summaries_page(slug, output_dir=tmp_path)
    html = path.read_text(encoding="utf-8")
    title, meta = g.summaries_page_seo(slug)
    show_meta = g.NETWORK_SHOWS[slug].get("meta_description", "")

    shown = re.search(r"<title>(.*?)</title>", html, re.S).group(1)
    assert _html.unescape(shown) == title
    assert WEB_TITLE_SEPARATOR in title and "| Summaries" not in title
    desc = _meta(html, "name", "description")
    assert _html.unescape(desc) == meta
    assert meta != show_meta
    assert _meta(html, "property", "og:description") == desc
    assert len(meta) <= 160


def test_non_english_pages_keep_their_own_language_copy():
    for slug in g.NETWORK_SHOWS:
        if show_lang.page_lang(slug) == "en":
            continue
        title, meta = g.summaries_page_seo(slug)
        assert meta == g.NETWORK_SHOWS[slug].get("meta_description", "")
