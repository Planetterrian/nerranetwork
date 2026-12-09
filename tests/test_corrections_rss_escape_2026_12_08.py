"""Dec 8 2026: a correction keeps the feed valid XML and reaches its hook.

``engine.corrections.amend_rss_feed`` wrote the corrected headline into
``<title>`` raw, so a headline with "&" or "<" left the whole feed
unparseable, and it looked for ``<b>`` in a description the publisher
writes as escaped HTML (``&lt;b&gt;``), so the description kept the
wrong hook. Find/replace pairs never matched text holding "&" either.
"""
import xml.etree.ElementTree as ET

from engine.corrections import amend_rss_feed

FEED = (
    '<?xml version="1.0"?><rss xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">'
    "<channel><title>S</title>"
    "<item><title>Ep 5: Old hook about the launch that was wrong</title>"
    "<itunes:episode>5</itunes:episode>"
    "<description>&lt;b&gt;Old hook about the launch that was wrong, and long&lt;/b&gt;"
    " Zara and H&amp;M said so.</description></item>"
    "<item><title>Ep 6: Another</title><itunes:episode>6</itunes:episode>"
    "<description>&lt;b&gt;Episode six hook, which no correction touches at all&lt;/b&gt;</description></item>"
    "</channel></rss>"
)


def _item(path, n):
    root = ET.parse(path).getroot()
    ns = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
    return next(i for i in root.iter("item") if i.findtext(f"{ns}episode") == str(n))


def test_a_headline_with_markup_characters_keeps_the_feed_valid(tmp_path):
    p = tmp_path / "f.rss"
    p.write_text(FEED, encoding="utf-8")
    n = amend_rss_feed(p, 5, {"headline": "R&D spend <rose> 5%", "replacements": []})
    assert n >= 2
    item = _item(p, 5)  # parses
    assert item.findtext("title") == "Ep 5: R&D spend <rose> 5%"
    assert item.findtext("description").startswith("<b>R&D spend <rose> 5%</b>")


def test_a_replacement_with_an_ampersand_matches_and_stays_escaped(tmp_path):
    p = tmp_path / "f.rss"
    p.write_text(FEED, encoding="utf-8")
    n = amend_rss_feed(p, 5, {"headline": "", "replacements": [
        {"find": "H&M", "replace": "Uniqlo & Gap"}]})
    assert n == 1
    assert "Zara and Uniqlo & Gap said so." in _item(p, 5).findtext("description")


def test_other_episodes_are_untouched(tmp_path):
    p = tmp_path / "f.rss"
    p.write_text(FEED, encoding="utf-8")
    amend_rss_feed(p, 5, {"headline": "New & better", "replacements": []})
    six = _item(p, 6)
    assert six.findtext("title") == "Ep 6: Another"
    assert "Episode six hook" in six.findtext("description")
