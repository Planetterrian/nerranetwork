"""Dec 8 2026 code-health pass: four text-utility defects, each reproduced.

1. ``norm_headline_for_similarity`` cut a MID-headline date and everything
   after it, so a follow-up story looked like a duplicate of the first.
2. ``fix_phonetic_garbles`` turned ordinary "mid-journey" into "Midjourney".
3. ``url_path_date`` lost the day when it ended at ``?``, ``#``, ``.`` or
   ``-`` and fell back to the END of the month.
4. ``chunk_text`` treated a period at the window's end as a sentence end
   ("revenue was 3." | "5 billion").
"""
from __future__ import annotations

import datetime as dt

import pytest

from engine.article_dates import url_path_date
from engine.tts import chunk_text
from engine.utils import fix_phonetic_garbles, norm_headline_for_similarity


class TestHeadlineNormalisation:
    def test_a_mid_headline_date_is_kept(self):
        a = norm_headline_for_similarity(
            "Starship Flight 12 set for 15 December 2026 launch from Starbase")
        b = norm_headline_for_similarity(
            "Starship Flight 12 scrubbed on 3 January 2027 after engine fault, FAA opens probe")
        assert a.endswith("launch from starbase")
        assert b.endswith("faa opens probe")

    @pytest.mark.parametrize("raw", [
        "Tesla opens Lyon lounge 06 May 2026, 9:04 AM PDT, Reuters",
        "Tesla opens Lyon lounge 6 May, 2026",
        "Tesla opens Lyon lounge 06/05/2026, Reuters",
    ])
    def test_a_trailing_date_suffix_still_goes(self, raw):
        assert norm_headline_for_similarity(raw) == "tesla opens lyon lounge"


class TestMidJourney:
    def test_ordinary_english_is_untouched(self):
        text = "Voyager is mid-journey to the heliopause; a mid-journey burn followed."
        assert fix_phonetic_garbles(text) == text

    def test_the_product_garble_still_repairs(self):
        assert fix_phonetic_garbles("Mid-journey's new render mode") == "Midjourney's new render mode"
        assert fix_phonetic_garbles("MID-JOURNEY") == "Midjourney"


class TestUrlPathDay:
    @pytest.mark.parametrize("url", [
        "https://example.com/2026/09/02?utm_source=rss",
        "https://example.com/2026/09/02.html",
        "https://example.com/2026/09/02#comments",
        "https://example.com/2026/09/02-starship-slug",
        "https://example.com/2026/09/02/starship-slug",
        "https://example.com/2026/09/02",
    ])
    def test_the_day_is_read(self, url):
        assert url_path_date(url).date() == dt.date(2026, 9, 2)

    def test_month_only_is_still_the_end_of_the_month(self):
        assert url_path_date("https://example.com/2026/09/story").date() == dt.date(2026, 9, 30)


def test_a_period_at_the_window_edge_is_not_a_sentence_end():
    lead = "Word " * 30
    text = lead + "The quarterly revenue was 3.5 billion dollars this year. " + "More text here. " * 40
    cut = len(lead) + len("The quarterly revenue was 3.")
    chunks = chunk_text(text, max_chars=cut)
    assert not any(c.rstrip().endswith("was 3.") for c in chunks), chunks
    assert " ".join(" ".join(chunks).split()) == " ".join(text.split())
