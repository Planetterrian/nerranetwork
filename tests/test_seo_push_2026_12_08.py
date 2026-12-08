"""Dec 8 2026 SEO push: structured data on every page, descriptions that fit.

Guards:

* ``engine.titles.fit_description`` keeps whole sentences inside
  ``META_DESCRIPTION_MAX`` and never cuts a word.
* ``engine.page_schema`` derives a page's kind and breadcrumb trail from its
  canonical URL, and lists only the items the caller hands over.
* ``base.html.j2`` renders that schema on a page whose template writes none,
  and the templates that write their own keep exactly one main entity.
* Every show's blog index, every topic hub, every claims page and the RU/FR
  hubs carry a description of at most 160 characters.
"""

from __future__ import annotations

import json
import re

import pytest

import generate_html as G
from engine import page_schema as PS
from engine import titles as T

SITE = "https://nerranetwork.com"


def _ld_blocks(html: str) -> list:
    return [json.loads(b) for b in re.findall(
        r'<script type="application/ld\+json">\s*(.*?)\s*</script>', html, re.S)]


def _types(blocks) -> list:
    out = []
    for b in blocks:
        nodes = b.get("@graph", [b]) if isinstance(b, dict) else b
        for n in nodes if isinstance(nodes, list) else [nodes]:
            if isinstance(n, dict):
                out.append(n.get("@type"))
    return out


# --- fit_description ---------------------------------------------------

class TestFitDescription:
    def test_short_text_is_unchanged(self):
        assert T.fit_description("Short and whole.") == "Short and whole."

    def test_keeps_whole_sentences(self):
        text = ("Read all Omni View episodes as blog posts. The day's stories, "
                "calm and balanced. " + "A third sentence that is far too long "
                "to fit inside the budget at all, really, " * 3 + "the end.")
        out = T.fit_description(text)
        assert len(out) <= T.META_DESCRIPTION_MAX
        assert out == ("Read all Omni View episodes as blog posts. "
                       "The day's stories, calm and balanced.")

    @pytest.mark.parametrize("text", [
        "word " * 80,
        "Все важные сюжеты Tesla за 10–12 минут в день: FSD и автономность, "
        "Optimus, Cybercab, энергетика и 4680, курс TSLA и один честный "
        "контраргумент в каждом выпуске. Источники названы.",
    ])
    def test_never_over_budget_never_cuts_a_word(self, text):
        out = T.fit_description(text)
        assert 0 < len(out) <= T.META_DESCRIPTION_MAX
        words = set(text.replace("…", " ").split())
        for w in out.rstrip(".…").split():
            assert w.strip(".,:;") in {x.strip(".,:;") for x in words}


# --- page_schema -------------------------------------------------------

class TestPageSchema:
    def test_kinds(self):
        assert PS.page_kind(f"{SITE}/topics/ai.html") == "CollectionPage"
        assert PS.page_kind(f"{SITE}/blog/tesla/index.html") == "CollectionPage"
        assert PS.page_kind(f"{SITE}/blog/tesla/page2.html") == "CollectionPage"
        assert PS.page_kind(f"{SITE}/tesla-summaries.html") == "CollectionPage"
        assert PS.page_kind(f"{SITE}/claims/tesla.html") == "CollectionPage"
        assert PS.page_kind(f"{SITE}/contact.html") == "ContactPage"
        assert PS.page_kind(f"{SITE}/press.html") == "WebPage"

    def test_show_trails_sit_under_the_show_page(self):
        crumbs = PS.trail(f"{SITE}/blog/tesla/page2.html", "x", G.NETWORK_SHOWS)
        assert [u for _n, u in crumbs] == [
            f"{SITE}/", f"{SITE}/tesla.html",
            f"{SITE}/blog/tesla/index.html", f"{SITE}/blog/tesla/page2.html"]
        crumbs = PS.trail(f"{SITE}/spacex-summaries.html", "Latest · SpaceX Daily",
                          G.NETWORK_SHOWS)
        assert crumbs[-2] == ("SpaceX Daily", f"{SITE}/spacex.html")
        assert crumbs[-1][0] == "Summaries"

    def test_hub_and_claims_trails(self):
        assert PS.trail(f"{SITE}/topics/ai.html", "AI | Nerra Network")[1] == (
            "Topics", f"{SITE}/topics/index.html")
        assert PS.trail(f"{SITE}/claims/tesla.html", "T")[1] == (
            "Claims", f"{SITE}/claims.html")
        ru = PS.trail(f"{SITE}/ru/tesla.html", "Tesla по-русски | Nerra Network")
        assert ru[0][1] == f"{SITE}/ru/index.html"

    def test_items_only_from_the_caller(self):
        bare = PS.page_schema(f"{SITE}/topics/ai.html", "AI | Nerra Network", "d")
        assert "mainEntity" not in bare["@graph"][0]
        listed = PS.page_schema(
            f"{SITE}/topics/ai.html", "AI | Nerra Network", "d",
            items=[{"name": "Ep 1", "url": "blog/tesla/ep001.html"}, ("", "x")])
        main = listed["@graph"][0]["mainEntity"]
        assert main["numberOfItems"] == 1
        assert main["itemListElement"][0]["url"] == f"{SITE}/blog/tesla/ep001.html"

    def test_script_json_cannot_close_the_tag(self):
        out = PS.to_script_json({"name": "</script><b>"})
        assert "</script>" not in out
        assert json.loads(out)["name"] == "</script><b>"

    def test_trail_only_mode(self):
        out = PS.page_schema(f"{SITE}/tesla.html", "Tesla", main=False,
                             shows=G.NETWORK_SHOWS, name="Tesla Shorts Time")
        assert _types([out]) == ["BreadcrumbList"]


# --- rendered pages ----------------------------------------------------

def test_topic_hub_pages_carry_a_collection_with_their_episodes(tmp_path):
    written = G.generate_topic_hub_pages(output_dir=tmp_path)
    if not written:
        pytest.skip("no search index in this checkout")
    hub = next(p for p in written if p != "topics/index.html")
    blocks = _ld_blocks((tmp_path / hub).read_text(encoding="utf-8"))
    assert _types(blocks) == ["CollectionPage", "BreadcrumbList"]
    page = blocks[0]["@graph"][0]
    assert page["mainEntity"]["numberOfItems"] >= 1
    assert len(page["description"]) <= T.META_DESCRIPTION_MAX


def test_blog_index_description_fits_and_lists_its_posts(tmp_path):
    from engine.blog import _blog_index_description
    for slug, cfg in G.NETWORK_SHOWS.items():
        desc = _blog_index_description(cfg)
        assert len(desc) <= T.META_DESCRIPTION_MAX, slug
        assert desc.startswith(f"Read all {cfg['name']} episodes")
    G.generate_blog_index("tesla", output_dir=tmp_path)
    html = (tmp_path / "blog" / "tesla" / "index.html").read_text(encoding="utf-8")
    blocks = _ld_blocks(html)
    assert _types(blocks) == ["CollectionPage", "BreadcrumbList"]
    items = blocks[0]["@graph"][0]["mainEntity"]["itemListElement"]
    assert items and all(re.search(r"/blog/tesla/ep\d{3,}\.html$", i["url"])
                         for i in items)


def test_language_hub_and_claims_descriptions_fit():
    for lang, copy in G._LANGUAGE_HUB_COPY.items():
        assert len(copy["meta_description"]) <= T.META_DESCRIPTION_MAX, lang
    src = open(G.__file__, encoding="utf-8").read()
    assert "verified against its source, published and \"\n" not in src


@pytest.mark.parametrize("template, own", [
    ("show_page.html.j2", "PodcastSeries"),
    ("show_page_dp_pod.html.j2", "PodcastSeries"),
    ("about.html.j2", None),
    ("faq.html.j2", None),
])
def test_templates_with_their_own_schema_add_only_the_trail(template, own):
    src = (G.ROOT / "templates" / template).read_text(encoding="utf-8")
    assert "{% block page_schema %}" in src
    assert "main=false" in src
    if own:
        assert f'"@type": "{own}"' in src


@pytest.mark.parametrize("template", [
    "blog_post.html.j2", "network_page.html.j2", "player_page.html.j2"])
def test_templates_with_full_schema_switch_the_fallback_off(template):
    src = (G.ROOT / "templates" / template).read_text(encoding="utf-8")
    assert "{% block page_schema %}{% endblock %}" in src


def test_static_page_renders_one_webpage_and_its_trail(tmp_path):
    env = G._get_jinja_env()
    html = env.get_template("contact.html.j2").render(
        path_prefix="", page_title="Contact | Nerra Network",
        meta_description="How to reach us.",
        canonical_url=f"{SITE}/contact.html", all_shows=[])
    blocks = _ld_blocks(html)
    assert _types(blocks) == ["ContactPage", "BreadcrumbList"]
    assert blocks[0]["@graph"][0]["name"] == "Contact"
