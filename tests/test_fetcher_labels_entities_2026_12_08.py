"""Dec 8 2026 code-health pass: two fetcher defects that changed what the
model read.

1. ``_strip_html`` deleted numeric entities and left named ones it did not
   list: a WordPress description "Tesla&#8217;s CEO said &quot;soon&quot;"
   reached the prompt as "Teslas CEO said &quot;soon&quot;".
2. The live X parser kept the YAML handle's case while every label map is
   keyed lowercase, so a capitalised handle lost its curated label.
"""
from __future__ import annotations

from engine.fetcher import _parse_x_posts_multi, _strip_html


class TestStripHtmlDecodesEntities:
    def test_numeric_and_named_entities_are_decoded(self):
        raw = "<p>Tesla&#8217;s CEO said &quot;soon&quot; &#8212; deliveries &lt;500k&#x27;</p>"
        assert _strip_html(raw) == "Tesla’s CEO said \"soon\" — deliveries <500k'"

    def test_nbsp_is_a_space_and_tags_are_gone(self):
        assert _strip_html("<b>a</b>&nbsp;b&amp;c") == "a b&c"


def test_capitalised_handle_keeps_its_label():
    raw = ("POST_TITLE: A bare post\nPOST_TEXT: No link here.\n"
           "POST_URL: https://x.com/Teslarati/status/2\nPOST_LINK: none\n")
    posts = _parse_x_posts_multi(raw, ["Teslarati"], {"teslarati": "Teslarati News"}, "now")
    assert posts and posts[0]["source_name"] == "Teslarati News (X)"
