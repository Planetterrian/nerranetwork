"""The email's "More in this episode" headlines open our episode page (Dec 1 2026).

Each headline used to link the publisher, so a click left the network and
GA4 never saw it. It now links the episode's own page, funnel-tagged
``utm_content=more``, with a text fragment that scrolls to and highlights
the headline. The outlet is still named beside it, and the episode page
names the same article under the story.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import engine.nerra_daily_email as E  # noqa: E402
from engine import funnel as F  # noqa: E402

_STORY = {
    "post_url": "blog/spacex/ep179.html",
    "reads": [
        {"title": "SpaceX teams with Bloom Energy on fuel cells for the $24 billion Starbase AI campus",
         "url": "https://www.newsbytesapp.com/a?utm_source=rss", "outlet": "newsbytesapp.com"},
        {"title": "Short one-off", "url": "https://example.com/b", "outlet": "example.com"},
    ],
}


def test_more_is_a_known_placement():
    assert F.PLACEMENT_MORE == "more"
    assert F.PLACEMENT_MORE in F.PLACEMENTS


def test_headlines_link_the_episode_page_tagged_and_fragmented():
    html = E._reads_html(_STORY, 2, show_slug="spacex", episode=179)
    assert "newsbytesapp.com/a" not in html
    assert html.count("https://nerranetwork.com/blog/spacex/ep179.html?") == 2
    assert html.count("utm_content=more") == 2
    assert "nn-spacex-en-email-ep179" in html
    assert "#:~:text=SpaceX%20teams%20with,Starbase%20AI%20campus" in html
    assert "#:~:text=Short%20one%2Doff" in html
    # The outlet is still named beside the headline.
    assert "<i class=\"text-muted\" style=\"color:#64748b\">newsbytesapp.com</i>" in html


def test_without_an_episode_page_the_article_is_linked():
    story = dict(_STORY, post_url="")
    html = E._reads_html(story, 1, show_slug="spacex", episode=179)
    assert 'href="https://www.newsbytesapp.com/a"' in html
    assert "utm_content=more" not in html


def test_fragment_terms_escape_the_reserved_characters():
    frag = E.story_fragment("A-B, C & D")
    assert frag == "#:~:text=A%2DB%2C%20C%20%26%20D"
    assert E.story_fragment("") == ""
    long = E.story_fragment("one two three four five six seven")
    assert long == "#:~:text=one%20two%20three,five%20six%20seven"


def test_the_card_and_the_lead_pass_the_show():
    src = (ROOT / "engine" / "nerra_daily_email.py").read_text(encoding="utf-8")
    assert src.count("show_slug=show.slug, episode=ep)") == 2
