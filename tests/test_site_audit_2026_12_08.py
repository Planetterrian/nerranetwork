"""Dec 8 2026 listener-facing site audit: the defects it proved, pinned.

The audit built the site locally (3,764 pages, 114 feeds) and read every
page type on a phone with axe-core. Each class below is one defect it found
in the committed output, traced to the source that wrote it:

* every citation pill on a post shared ONE id (``cite-card``), so a screen
  reader read the first source's URL on every pill (271 posts);
* two headings with the same text gave two elements one id;
* ``generate_html`` renders with ``autoescape=False``, so a quoted word in a
  hook ("Assisted Driving") closed the meta description, og:title and the
  claims' source-title attributes (45 pages);
* ``network.rss`` stopped at the thirteen shows of July, its art was a
  1200x400 SVG no podcast app accepts, and seven items shared an
  ``itunes:episode`` number;
* the 36 language feeds were the only feeds with no ``itunes:type``;
* the player drew a 48-64 px cover from the 1400 px JPEG (330 KB on Tesla);
* the footer headings were turned into role="button" (strips the heading;
  said "collapsed" on desktop where the links always show), and the
  language button's name ("Language") left out the "EN" it shows;
* a brand colour was text on a dark surface in three inline styles.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "templates"


class TestBlogIdsAreUnique:
    def test_each_citation_pill_describes_its_own_card(self):
        from engine.blog import convert_md_to_blog_html

        html, _ = convert_md_to_blog_html(
            "## Story one\nSource: https://a.example/x\n\n"
            "## Story two\nSource: https://b.example/y\nSource: https://a.example/x\n"
        )
        ids = re.findall(r'id="(cite-card[^"]*)"', html)
        refs = re.findall(r'aria-describedby="(cite-card[^"]*)"', html)
        assert len(ids) == 3
        assert len(set(ids)) == 3, "citation popovers share an id"
        assert refs == ids, "a pill points at another pill's popover"

    def test_repeated_heading_text_gets_a_distinct_anchor(self):
        from engine.blog import convert_md_to_blog_html

        html, toc = convert_md_to_blog_html("## Also Today\nOne.\n### Also Today\nTwo.\n")
        ids = re.findall(r'<h\d id="([^"]+)"', html)
        assert ids == ["also-today", "also-today-2"]
        assert [t["id"] for t in toc] == ids


class TestAttributesSurviveQuotes:
    def _render(self, **ctx):
        import generate_html

        env = generate_html._get_jinja_env()
        return env.from_string('{% extends "base.html.j2" %}').render(
            canonical_url="https://nerranetwork.com/x.html", path_prefix="", **ctx
        )

    def test_meta_tags_escape_a_quoted_word(self):
        html = self._render(
            page_title='Tesla says "Assisted Driving" now',
            meta_description='Tesla rebrands FSD to "Assisted Driving" in China',
        )
        for name in ("description", "twitter:title", "twitter:description"):
            m = re.search(rf'<meta name="{name}" content="([^"]*)"', html)
            assert m and "&quot;Assisted Driving&quot;" in m.group(1), name
        for prop in ("og:title", "og:description"):
            m = re.search(rf'<meta property="{prop}" content="([^"]*)"', html)
            assert m and "&quot;Assisted Driving&quot;" in m.group(1), prop

    def test_an_ampersand_is_not_escaped_twice(self):
        html = self._render(page_title="A", meta_description="Q&amp;A")
        assert 'content="Q&amp;A"' in html
        assert "&amp;amp;" not in html

    @pytest.mark.parametrize(
        "template",
        ["blog_post.html.j2", "claims_page.html.j2"],
    )
    def test_source_title_attribute_is_escaped(self, template):
        src = (TEMPLATES / template).read_text(encoding="utf-8")
        assert "title=\"{{ c.source_title }}\"" not in src
        assert "c.source_title | replace('\"', '&quot;')" in src


class TestNetworkFeed:
    def _module(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "generate_network_rss", ROOT / "generate_network_rss.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_every_public_show_feed_is_merged(self):
        mod = self._module()
        listed = set(mod.FEEDS) | set(mod.EXCLUDED_FEEDS)
        missing = []
        for path in sorted((ROOT / "shows").glob("*.yaml")):
            if path.name.startswith("_"):
                continue
            cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            rss = (cfg.get("publishing") or {}).get("rss_file")
            mode = (cfg.get("access") or {}).get("mode", "public")
            if rss and mode != "members_only" and rss not in listed:
                missing.append(rss)
        assert not missing, f"public feeds missing from network.rss: {missing}"

    def test_cover_is_a_square_jpeg_apps_accept(self):
        from PIL import Image

        mod = self._module()
        assert mod.NETWORK_IMAGE.endswith(".jpg")
        local = ROOT / mod.NETWORK_IMAGE.split("nerranetwork.com/", 1)[1]
        w, h = Image.open(local).size
        assert w == h and 1400 <= w <= 3000

    def test_merged_items_carry_no_episode_number(self, tmp_path, monkeypatch):
        mod = self._module()
        feed = """<?xml version='1.0' encoding='utf-8'?>
<rss xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" version="2.0"><channel>
<title>S</title><item><title>Ep 7: x</title><guid>g{n}</guid>
<pubDate>Mon, 07 Dec 2026 13:00:00 +0000</pubDate><itunes:episode>7</itunes:episode>
</item></channel></rss>"""
        for i, name in enumerate(mod.FEEDS[:2]):
            (tmp_path / name).write_text(feed.replace("{n}", str(i)), encoding="utf-8")
        monkeypatch.setattr(mod, "__file__", str(tmp_path / "generate_network_rss.py"))
        mod.main()
        root = ET.parse(tmp_path / "network.rss").getroot()
        it = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
        assert root.findall(f".//item/{it}episode") == []
        ch = root.find("channel")
        for tag in ("author", "explicit", "category", "type", "image"):
            assert ch.find(it + tag) is not None, tag
        self_link = ch.find("{http://www.w3.org/2005/Atom}link")
        assert self_link is not None and self_link.get("href").endswith("/network.rss")


class TestLanguageFeedsStateTheirType:
    def test_itunes_type_episodic(self, tmp_path):
        pytest.importorskip("feedgen")
        from tests.test_language_feeds import _build

        out, result = _build(tmp_path)
        assert result
        root = ET.parse(out).getroot()
        assert root.findtext(
            "channel/{http://www.itunes.com/dtds/podcast-1.0.dtd}type"
        ) == "episodic"


class TestPlayerCoverIsAThumbnail:
    def test_every_show_cover_ships_a_400_webp(self):
        missing = [
            p.name for p in (ROOT / "assets" / "covers").glob("*.jpg")
            if not p.with_name(p.stem + "-400.webp").exists()
        ]
        assert not missing, missing

    def test_player_draws_the_thumbnail_with_a_fallback(self):
        js = (ROOT / "assets" / "js" / "nn-player.js").read_text(encoding="utf-8")
        assert "'-400.webp'" in js
        assert "function setCover" in js
        # Both cover slots (the global bar and the inline card) use it.
        assert js.count("setCover(") >= 3


class TestChromeAccessibility:
    def test_footer_heading_is_not_a_button(self):
        base = (TEMPLATES / "base.html.j2").read_text(encoding="utf-8")
        assert "h4.setAttribute('role', 'button')" not in base
        assert "nn-footer-toggle" in base

    def test_language_button_name_contains_its_visible_code(self):
        base = (TEMPLATES / "base.html.j2").read_text(encoding="utf-8")
        start = base.index('id="nn-lang-toggle"')
        button = base[start:base.index("</button>", start)]
        assert "aria-label=" not in button
        assert 'class="sr-only"' in button

    def test_share_on_x_link_names_what_it_shows(self):
        post = (TEMPLATES / "blog_post.html.j2").read_text(encoding="utf-8")
        assert 'aria-label="Share on X">&#120143; Post' not in post

    def test_no_brand_colour_is_text_in_an_inline_style(self):
        offenders = []
        for p in TEMPLATES.glob("*.j2"):
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r'(^|[^-])color:\s*var\(--show-color\s*[,)]', line):
                    offenders.append(f"{p.name}:{n}")
        assert not offenders, offenders


class TestNoSurfaceDescribesTheRetiredStripPolicy:
    """The topic hubs and /llms.txt still said an unconfirmed claim "is
    removed before publication" two months after the Oct 1 publish-and-mark
    policy (CLAUDE.md: no page describes a stronger policy than the one run).
    """

    def test_sources(self):
        for path in (ROOT / "engine" / "topic_hubs.py", ROOT / "generate_html.py"):
            text = re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))
            text = text.replace('" "', "")
            assert "cannot be checked is removed before publication" not in text, path.name
