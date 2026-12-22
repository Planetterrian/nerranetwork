"""A date without a year is read around its source's date (Dec 22 2026).

``preview_told_as_result`` (Offshore North) took a year-less date in the
source's own year. In the first weeks of January that puts last month's
finish eleven months in the future: a true result was flagged as a preview
and the digest retry was told to write it as a plan. In late December the
same reading hid a real preview of a January event.
"""

import pytest

from engine import digest_lint as dl

URL = "https://example.org/a"


def _flagged(sentence, published):
    digest = f"### News\n**Skipper news: Sailing News**\n{sentence} Source: [x]({URL})\n"
    articles = [{"url": URL, "title": "Skipper news", "published_date": published}]
    return dl.preview_result_items(digest, articles)


@pytest.mark.parametrize("sentence, published", [
    ("The skipper crossed the finish line on December 30 after 48 days.", "2027-01-02"),
    ("The skipper crossed the finish line on 28 December after 48 days.", "2027-01-04"),
    ("The skipper retired on November 20 with rudder damage.", "2027-01-04"),
])
def test_last_months_result_is_not_a_preview(sentence, published):
    assert _flagged(sentence, published) == []


def test_a_january_event_in_a_december_source_is_still_a_preview():
    found = _flagged("The fleet started on January 3 from Lorient.", "2026-12-28")
    assert [d for _s, d in found] == ["3 January 2027"]


def test_ordinary_dates_read_as_before():
    assert _flagged("The race started on November 1.", "2026-10-28")
    assert not _flagged("The race started on November 1.", "2026-11-03")
    assert not _flagged("The boat launched on February 1.", "2026-09-01")
    assert _flagged("The boat raced on December 30 2027.", "2027-01-02"), "a stated year wins"
