"""Guards for the story list at the top of an episode post (Dec 1 2026).

A phone reader landed on the hook, the player and then the whole digest:
Top World's ten stories ran twelve screens and the only list of them sat
under the sources and the claims panel. ``engine.blog.story_index`` reads
the digest's own bold headlines from the rendered body, gives each an
anchor and the template lists them under the player. No model, no data
beyond what the post already prints.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _li(title: str, body: str, url: str = "https://example.com/a") -> str:
    return (f'<li><strong>{title}</strong>\n<p class="blog-list-cont">{body} '
            f'Source: <a href="{url}">x</a></p>\n</li>')


class TestStoryIndex:
    def test_each_bold_headline_is_a_story_with_an_anchor(self):
        from engine.blog import story_index
        body = ("<h2 id=\"top-news\">Top News</h2>\n<ol>\n"
                + _li("SpaceX schedules NROL-132 mission", "The launch carries a payload.")
                + _li("Louisiana requests more on the spaceport permit", "Regulators asked.")
                + _li("Starlink connects schools in Honduras", "Schools went online.")
                + "</ol>")
        out, stories = story_index(body)
        assert [s["title"] for s in stories] == [
            "SpaceX schedules NROL-132 mission",
            "Louisiana requests more on the spaceport permit",
            "Starlink connects schools in Honduras",
        ]
        for s in stories:
            assert s["id"].startswith("story-")
            assert f'<li id="{s["id"]}"><strong>' in out
        assert len({s["id"] for s in stories}) == 3

    def test_a_whole_paragraph_headline_is_a_story_a_label_is_not(self):
        from engine.blog import story_index
        body = "".join(
            f"<p><strong>Headline number {n} about the world</strong></p>\n<p>Text.</p>\n"
            for n in range(3))
        body += "<p><strong>What You Need to Know:</strong> Three things.</p>\n"
        body += "<p><strong>Bold lead-in</strong> then the sentence goes on.</p>\n"
        out, stories = story_index(body)
        assert len(stories) == 3
        assert all("Need to Know" not in s["title"] for s in stories)
        assert '<p id="story-headline-number-0-about-the-world">' in out

    def test_a_tools_section_is_not_a_story(self):
        from engine.blog import story_index
        body = ("<h2>Tools &amp; Techniques</h2>\n<ol>"
                + _li("Options Flow Dashboard", "A tool.")
                + _li("Wealthsimple TFSA Account", "An account.")
                + "</ol>\n<h2>Quick Hits</h2>\n<ol>"
                + _li("Falco Resources extends senior debt maturity", "Debt.")
                + _li("Highlander Silver reports high-grade intercepts", "Drill.")
                + _li("Cannara Biotech posts record results", "Results.")
                + "</ol>")
        _, stories = story_index(body)
        assert [s["title"][:5] for s in stories] == ["Falco", "Highl", "Canna"]

    def test_fewer_than_three_stories_changes_nothing(self):
        from engine.blog import story_index
        body = "<ol>" + _li("One headline that is long enough", "Text.") + "</ol>"
        assert story_index(body) == (body, [])
        assert story_index("") == ("", [])

    def test_the_outlet_tail_goes_a_subtitle_stays(self):
        from engine.blog import story_index
        body = "".join([
            # Named in the story's own text.
            "<p><strong>Spain's election results reflect a shift: PBS</strong></p>\n"
            "<p>PBS reported the result.</p>\n",
            # Named by the host of the story's link.
            "<p><strong>Province names a panel to review its books: Global BC</strong></p>\n"
            '<p>The panel reports in spring. Source: <a href="https://globalnews.ca/x">g</a></p>\n',
            # A subtitle: neither in the text nor a host.
            "<p><strong>Starship Block 3: A New Era</strong></p>\n"
            '<p>The vehicle flew. Source: <a href="https://spacex.com/x">s</a></p>\n',
            # The dash shape the digests already credit.
            "<p><strong>Columbia chip tracks cancer spread — ScienceDaily</strong></p>\n<p>Text.</p>\n",
        ])
        _, stories = story_index(body)
        assert [s["title"] for s in stories] == [
            "Spain's election results reflect a shift",
            "Province names a panel to review its books",
            "Starship Block 3: A New Era",
            "Columbia chip tracks cancer spread",
        ]

    def test_the_next_storys_link_never_names_this_ones_outlet(self):
        from engine.blog import story_index
        body = ("<p><strong>First story headline here: Rocket Lab</strong></p>\n<p>Text.</p>\n"
                '<p><strong>Second story headline is here</strong></p>\n'
                '<p>Text. Source: <a href="https://rocketlab.com/b">e</a></p>\n'
                "<p><strong>Third story headline is here</strong></p>\n<p>Text.</p>\n")
        _, stories = story_index(body)
        assert stories[0]["title"] == "First story headline here: Rocket Lab"

    def test_ids_stay_unique_for_a_repeated_headline(self):
        from engine.blog import story_index
        body = "<ol>" + _li("Same headline told twice today", "a") * 3 + "</ol>"
        out, stories = story_index(body)
        ids = [s["id"] for s in stories]
        assert len(set(ids)) == 3
        assert all(out.count(f'id="{i}"') == 1 for i in ids)


_MD = """# Tesla Shorts Time

## Top News

1. **Tesla opens the Mississauga Supercharger after three years**
   The site has 24 stalls. Source: https://electrek.co/a

2. **Tesla registrations in France jump in November**
   Registrations rose. Source: https://example.com/b

3. **Tesla Semi charging receipt shows the energy cost edge**
   A receipt was posted. Source: https://example.com/c

4. **Tesla Update keeps climate on for passengers**
   The update shipped. Source: https://example.com/d
"""


def _render() -> str:
    from engine.blog import generate_blog_post_html
    from generate_html import NETWORK_SHOWS, _get_jinja_env
    meta = {"episode_num": 9001, "date": "2026-12-01", "date_iso": "2026-12-01",
            "hook": "A hook that names nothing else on the page at all.",
            "source_urls": [], "word_count": 120, "reading_time_min": 1}
    return generate_blog_post_html(_MD, meta, NETWORK_SHOWS["tesla"], _get_jinja_env())


class TestThePostRendersTheList:
    def test_the_list_sits_in_the_english_body_and_links_each_story(self):
        html = _render()
        nav = re.search(r'<nav class="blog-stories".*?</nav>', html, re.S)
        assert nav, "no story list on the post"
        en = html.index('<div class="blog-body-lang" data-lang="en">')
        assert en < nav.start(), "the list must hide with the English body"
        assert "4 stories in this episode" in nav.group(0)
        for target in re.findall(r'href="#(story-[^"]+)"', nav.group(0)):
            assert html.count(f'id="{target}"') == 1
        # Four stories fit without the "All N" fold.
        assert "blog-stories-more" not in nav.group(0)

    def test_the_list_comes_after_the_email_ask_and_key_facts(self):
        tpl = (ROOT / "templates" / "blog_post.html.j2").read_text()
        assert (tpl.index('class="nn-post-top-signup"')
                < tpl.index('class="blog-key-facts"')
                < tpl.index('class="blog-stories"'))

    def test_a_jump_lands_below_the_sticky_nav(self):
        css = (ROOT / "styles" / "blog.css").read_text()
        assert re.search(r'\[id\^="story-"\]\s*\{[^}]*scroll-margin-top', css)
