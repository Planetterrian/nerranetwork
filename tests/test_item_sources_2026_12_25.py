"""A dropped Source line comes back when the heading is one article's title."""

import pytest

from engine.chapters import _title_candidates
from engine.digest_lint import items_without_source, run_digest_lints
from engine.item_sources import restore_item_sources

DIGEST = """# Show
> **Hook.**

### Model Updates
**Cache Repair for Long Context Editing: arXiv NLP**
It repairs the cache. The gain was 12 percent.

**Can a System Match Frontier Scores at a Small Fraction of the Cost?: arXiv NLP**
It scored 90 percent.

**Reports show how one lab works: NPR**
The lab published reports.
Source: https://www.npr.org/a

### Also Today
1. **A numbered story about chips**
   One sentence here.
"""
CACHE = {"title": "Cache Repair for Long-Context Editing", "url": "https://arxiv.org/abs/1"}
COST = {"title": "Can a System Match Frontier Scores at a Small Fraction of the Cost? "
                 "A Benchmark on Contracts", "url": "https://arxiv.org/abs/2"}
CHIPS = {"title": "A numbered story about chips - The Outlet", "url": "https://outlet.com/3"}


def test_the_links_land_on_their_own_items():
    text, count = restore_item_sources(DIGEST, [COST, CHIPS, CACHE])
    assert count == 3
    assert "The gain was 12 percent.\nSource: https://arxiv.org/abs/1\n" in text
    assert "It scored 90 percent.\nSource: https://arxiv.org/abs/2\n" in text
    assert "One sentence here.\nSource: https://outlet.com/3\n" in text
    assert text.count("https://www.npr.org/a") == 1
    assert items_without_source(text) == (4, 0)
    assert not run_digest_lints(text, ["items_without_source"])[0]


def test_nothing_else_changes_and_a_second_pass_adds_nothing():
    text, _ = restore_item_sources(DIGEST, [CACHE])
    assert text.replace("\nSource: https://arxiv.org/abs/1", "", 1) == DIGEST
    assert restore_item_sources(text, [CACHE]) == (text, 0)


@pytest.mark.parametrize("articles", [
    [], None,
    [{"title": "Cache Repair for Editing", "url": "https://a.com/1"}],       # not the same words
    [CACHE, {**CACHE, "url": "https://b.com/other"}],                        # two articles fit
    [{"title": "Reports show how one lab works", "url": "https://c.com/9"}],  # already sourced
    [{**CACHE, "url": "https://news.google.com/rss/articles/CBMi123"}],      # not the publisher
    [{**CACHE, "url": ""}],
])
def test_no_link_is_ever_guessed(articles):
    assert restore_item_sources(DIGEST, articles) == (DIGEST, 0)


def test_a_short_opening_is_not_enough():
    digest = "### Top\n**New model released today: Lab**\nIt is out.\n"
    longer = {"title": "New model released today by another company", "url": "https://d.com/1"}
    assert restore_item_sources(digest, [longer]) == (digest, 0)


def test_the_run_repairs_before_it_lints_and_again_on_the_retry():
    import inspect
    import run_show
    src = inspect.getsource(run_show)
    first = src.index("x_thread = _restore_item_sources(")
    assert first < src.index("_lint_findings, _lint_metrics = run_digest_lints(")
    retry = src.index("_candidate = _restore_item_sources(")
    assert retry < src.index("_after, _after_m = _rdl(_candidate")


class TestClockTimeTitles:
    def test_a_clock_time_is_not_an_outlet(self):
        digest = ("### Top News\n1. **Next Falcon 9 mission now targets December 26 at 19:18 UTC**\n"
                  "   It flies from Vandenberg.\n")
        assert _title_candidates([], digest)[0].endswith("at 19:18 UTC")

    def test_an_outlet_after_a_clock_time_still_goes(self):
        from engine.grok_imagine import _strip_bold_line_source_tail as strip
        assert strip("Launch now set for 19:18 UTC on Friday: Space News") == \
            "Launch now set for 19:18 UTC on Friday"
