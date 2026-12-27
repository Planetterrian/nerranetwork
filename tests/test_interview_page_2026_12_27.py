"""The page of an interview, read top to bottom (Dec 27 2026).

A private publish of the waiting interviews showed two faults no test had
seen, because every section was right on its own:

* the notes of one episode end on a caution ("nothing here is medical
  advice"). The podcast apps printed it and the episode's own page did not:
  the page took the bullets and dropped every paragraph after them;
* the chapters and the transcript sat to the right of everything above them,
  because an empty contents rail held its place.
"""

import datetime as dt
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipelines" / "voices"))
sys.path.insert(0, str(ROOT))

import generate_html as G  # noqa: E402
import publish_episode as pe  # noqa: E402
from engine.blog import extract_blog_metadata, generate_blog_post_html  # noqa: E402
from engine.interviews import parse_interview_digest  # noqa: E402
from shows import get_show  # noqa: E402

ADA = {"name": "Ada Example", "email": "g@x.y", "title": "Founder",
       "organization": "Northwind", "links": {"website": "https://northwind.example"}}
WHO = "Ada Example is the founder of Northwind."
CAUTION = ("Ada tells this as something that happened to her. Nobody here has tested it, "
           "and *nothing here is medical advice*.")
NOTES = f"""Ada Example gave up coffee for a year and counted the days.

- What she counted, and why she stopped at the end of a week.
- The day a doctor asked to see the list.

{CAUTION}

{WHO}

Find Ada Example:
- northwind.example: https://northwind.example"""


def _render(slug, md, name):
    meta = extract_blog_metadata(md, slug, name)
    return generate_blog_post_html(md, meta, G.NETWORK_SHOWS[slug], G._get_jinja_env(),
                                   related_posts=[])


@pytest.fixture(scope="module")
def digest(tmp_path_factory):
    """What the publisher writes for a guest whose notes end on a caution."""
    patch = pytest.MonkeyPatch()
    patch.setattr(pe, "ROOT", tmp_path_factory.mktemp("digest"))
    try:
        path = pe.write_episode_digest(
            get_show("nerra_voices"), 999, dt.date(2027, 1, 4), "Ep999", {}, ADA,
            {"episode_notes": NOTES,
             "edit_transcript": "[00:00] Mira: How many days?\n[00:04] Ada: I stopped at seven."},
            "https://audio.nerranetwork.com/nerra_voices/x.mp3", hook="Ada Example counted seven days.")
        return path.name, path.read_text(encoding="utf-8")
    finally:
        patch.undo()


@pytest.fixture(scope="module")
def page(digest):
    return _render("nerra_voices", digest[1], digest[0])


@pytest.fixture(scope="module")
def news_page():
    md = ("# Tesla Shorts Time\n\n**Date:** January 04, 2027\n\n**HOOK:** A truck drove itself.\n\n"
          "### Top 2 News Items\n\n1. **A truck drove itself:** It went to the depot and back.\n\n"
          "### Short Spot\n\nOne analyst disagrees.\n")
    return _render("tesla", md, "Tesla_Shorts_Time_Pod_Ep999_20270104.md")


class TestWhatTheNotesSayAfterTheBullets:
    def test_a_caution_is_on_the_page_under_the_points(self, page):
        card = re.search(r'<section class="nn-iv-card" aria-label="What we talked about">.*?</section>',
                         page, re.S).group(0)
        note = card.index("Nobody here has tested it")
        assert card.index("The day a doctor asked") < note
        assert "<em>nothing here is medical advice</em>" in card
        assert page.count("Nobody here has tested it") == 1

    def test_a_line_the_top_of_the_page_has_said_is_not_said_again(self, page):
        assert WHO not in page

    def test_a_line_that_says_what_the_company_does_is_kept(self):
        who = "Ada Example is the founder of Northwind, which delivers parcels by bicycle in winter."
        md = f"### About Ada Example\n\n**Founder, Northwind**\n\n### What we talked about\n\n- Snow.\n\n{who}\n"
        assert parse_interview_digest(md)["closing_notes"] == [who]
        # The guest's own words above the fold already say it.
        md = md.replace("**Founder, Northwind**\n", "**Founder, Northwind**\n\nI founded Northwind, and we "
                        "deliver every parcel by bicycle, winter or summer.\n")
        assert parse_interview_digest(md)["closing_notes"] == []

    def test_what_stands_before_the_bullets_and_a_bare_label_are_not_closing_notes(self):
        md = ("### What we talked about\n\nA paragraph that opens the notes and goes on for a while.\n\n"
              "**Key Takeaways**\n- One.\n- Two.\n\n**More about the guest**\n\n---\n")
        assert parse_interview_digest(md)["closing_notes"] == []

    def test_a_caution_with_no_bullets_at_all_still_shows(self):
        md = f"### What we talked about\n\n{CAUTION}\n"
        assert parse_interview_digest(md)["closing_notes"] == [CAUTION]


class TestOneColumn:
    def test_the_body_of_an_interview_has_no_rail_beside_it(self, page):
        assert '<div class="blog-article-wrap" data-one-column>' in page
        assert "blog-toc-title\">" not in page
        body = page[page.index("data-one-column"):]
        assert re.match(r"data-one-column>\s*(<!--.*?-->\s*)*<article", body, re.S), body[:200]

    def test_the_stylesheet_gives_it_one(self):
        css = (ROOT / "styles" / "blog.css").read_text(encoding="utf-8")
        rule = re.search(r"\.blog-article-wrap\[data-one-column\] \{([^}]*)\}", css).group(1)
        hero = re.search(r"\.nn-iv-hero \{([^}]*)\}", css).group(1)
        width = re.search(r"max-width: (\d+px)", hero).group(1)
        assert f"max-width: {width}" in rule
        assert "grid-template-columns: minmax(0, 1fr)" in rule

    def test_a_news_post_keeps_its_contents(self, news_page):
        assert '<div class="blog-article-wrap">' in news_page
        assert '<aside class="blog-toc">' in news_page
        assert "nn-iv-note" not in news_page
