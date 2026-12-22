"""Dec 22 2026: what the Dec 18 index prune left behind (docs/index_policy.md).

* the ``*-summaries.html`` pages are full-text copies of the newest posts, so
  they carry the policy's robots tag and leave sitemap.xml;
* the older posts that stay in search are linked from page 1 of their blog;
* a post's headline is never the digest's own markup.

Every guard builds its own input; none reads a committed page.
"""

from __future__ import annotations

import re

import generate_html as G
from engine import blog as B
from engine import index_policy as ip


class TestSummariesPages:
    def test_the_setting_decides_the_tag(self, monkeypatch):
        assert ip.load_policy()["index_summaries"] is False
        assert ip.summaries_robots_meta() == ip.ROBOTS_TAG
        policy = {**ip.load_policy(), "index_summaries": True}
        monkeypatch.setattr(ip, "load_policy", lambda: policy)
        assert ip.summaries_robots_meta() == ""

    def test_a_rendered_page_carries_the_tag_and_still_links_its_posts(self, tmp_path):
        out = G.generate_summaries_page("tesla", output_dir=tmp_path)
        html = out.read_text(encoding="utf-8")
        assert ip.has_tag(html)
        assert "nofollow" not in html[:4000]
        assert "blog/tesla/" in html
        # A show page is not a copy of anything: it keeps no tag.
        assert "robots_tag" not in (G.ROOT / "templates" / "show_page.html.j2").read_text(
            encoding="utf-8")

    def test_the_sitemap_lists_them_only_when_they_may_be_indexed(self, tmp_path, monkeypatch):
        pages = {cfg["summaries_page"] for cfg in G.NETWORK_SHOWS.values()}

        def listed(name):
            out = tmp_path / name
            G.generate_sitemap(out=out)
            locs = re.findall(r"<loc>https://nerranetwork\.com/(.*?)</loc>",
                              out.read_text(encoding="utf-8"))
            return pages & set(locs), set(locs)

        summaries, locs = listed("off.xml")
        assert summaries == set()
        assert {cfg["show_page"] for cfg in G.NETWORK_SHOWS.values()} <= locs
        policy = {**ip.load_policy(), "index_summaries": True}
        monkeypatch.setattr(ip, "load_policy", lambda: policy)
        assert listed("on.xml")[0] == pages


def _posts(n):
    return [{"episode_num": i, "title": f"Story {i}", "hook": f"Story {i}",
             "date": "October 1, 2026", "date_iso": "2026-10-01",
             "reading_time_min": 5} for i in range(1, n + 1)]


class TestFromTheArchive:
    def test_page_one_links_the_older_earned_posts_only(self, tmp_path):
        earned = ip.earned_posts("tesla")
        # Two pages of newer posts, the earned ones, and one plain old post.
        newer = [p for p in _posts(max(earned) + 48) if p["episode_num"] > max(earned)]
        old = [p for p in _posts(max(earned)) if p["episode_num"] in earned | {1}]
        G.generate_blog_index("tesla", posts=old + newer, output_dir=tmp_path)
        blog = tmp_path / "blog" / "tesla"
        page1 = (blog / "index.html").read_text(encoding="utf-8")
        section = page1.split('class="blog-idx-archive" ', 1)[1].split("</section>", 1)[0]
        assert {int(n) for n in re.findall(r'href="ep(\d+)\.html"', section)} == set(earned)
        page2 = (blog / "page2.html").read_text(encoding="utf-8")
        assert 'class="blog-idx-archive" ' not in page2

    def test_a_post_already_on_page_one_is_not_listed_again(self, tmp_path):
        G.generate_blog_index("spacex", posts=_posts(5), output_dir=tmp_path)
        page1 = (tmp_path / "blog" / "spacex" / "index.html").read_text(encoding="utf-8")
        assert 'class="blog-idx-archive" ' not in page1

    def test_a_show_with_no_earned_list_is_unchanged(self, tmp_path):
        G.generate_blog_index("first_principles", posts=_posts(80), output_dir=tmp_path)
        page1 = (tmp_path / "blog" / "first_principles" / "index.html").read_text(encoding="utf-8")
        assert 'class="blog-idx-archive" ' not in page1

    def test_page_two_has_its_own_description(self, tmp_path):
        G.generate_blog_index("tesla", posts=_posts(80), output_dir=tmp_path)
        blog = tmp_path / "blog" / "tesla"
        desc = [re.search(r'<meta name="description" content="(.*?)"',
                          (blog / n).read_text(encoding="utf-8")).group(1)
                for n in ("index.html", "page2.html")]
        assert desc[0] != desc[1]
        assert desc[1].startswith("Page 2 of ")


def _meta(md, slug, name="X_Ep001_20260801.md"):
    return B.extract_blog_metadata(md, slug, name)


class TestTheHeadline:
    def test_a_quoted_show_name_is_not_the_hook(self):
        m = _meta("> **# Models & Agents**\nA new sandbox measures agents end to end.\n",
                  "models_agents")
        assert m["title"] == m["hook"] == "A new sandbox measures agents end to end."

    def test_a_hook_label_is_dropped(self):
        m = _meta("> **HOOK: Let's explore sunny Russian weather words today!**\n",
                  "privet_russian")
        assert m["title"] == m["hook"] == "Let's explore sunny Russian weather words today!"

    def test_the_russian_headline_label_is_read_in_either_case(self):
        for label in ("ЗАГОЛОВОК", "Заголовок"):
            m = _meta(f"**# Финансы Просто**\n**{label}:** Как открыть TFSA с нуля\n\n"
                      "**Что сегодня важного:**\nСегодня мы поговорим о налогах и счетах.\n",
                      "finansy_prosto")
            assert m["title"] == m["hook"] == "Как открыть TFSA с нуля"

    def test_a_vocabulary_lesson_names_its_words(self):
        rows = [("космос", "space"), ("звезда", "star"), ("ракета", "rocket")]
        plain = "# Привет, Русский! — Episode Plan\n" + "\n".join(
            f"- Russian (Cyrillic): {ru}\n  Transliteration: x\n  English: {en}\n"
            for ru, en in rows)
        m = _meta(plain, "privet_russian")
        assert m["title"] == m["hook"] == "космос (space), звезда (star), ракета (rocket)"
        bold = ("**Привет, Русский! — Episode Plan**  \n**Theme:** Space (Космос)\n\n"
                + "\n".join(f"- **Russian (Cyrillic):** {ru}  \n  **Transliteration:** x  \n"
                            f"  **English:** {en} (noun)  \n" for ru, en in rows))
        m = _meta(bold, "privet_russian")
        assert m["title"] == "Space (Космос) · космос, звезда, ракета"
        assert m["hook"] == "Space (Космос)"

    def test_an_ordinary_post_keeps_its_headline(self):
        m = _meta("# Tesla Shorts Time\n**Date:** August 1, 2026\n"
                  "**HOOK:** Sweden registrations rose 248 percent.\n", "tesla")
        assert m["title"] == m["hook"] == "Sweden registrations rose 248 percent."
        assert B.lesson_words("- Russian (Cyrillic): кот\n  English: cat\n") == ""
