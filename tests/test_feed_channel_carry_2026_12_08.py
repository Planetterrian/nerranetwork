"""Dec 8 2026 code-health pass: partial writers of a show feed.

``update_rss_feed`` rebuilds the whole <channel> from its arguments, and only
run_show passes all of them. resynthesize_episode, the monthly MIT episode
and publish_recovered_episode left out the AI disclosure, funding, host and
keywords, so the feed lost them until the show's next run. And a refresh on
the same GUID dropped the item's chapters/transcripts unless the caller
passed the URLs again.
"""
from __future__ import annotations

import datetime as dt

import pytest

pytest.importorskip("feedgen")

from engine.publisher import update_rss_feed  # noqa: E402

DESC = "A daily show about rockets."
DISCLOSURE = ("AI Disclosure: This podcast is curated by Patrick but uses AI-generated "
              "voice synthesis for audio production.")


def _write(rss, mp3, num, desc=None, **kw):
    base = dict(base_url="https://n.com", guid_prefix="show", channel_title="S",
                channel_description=DESC)
    base.update(kw)
    update_rss_feed(rss, num, f"Ep {num}", desc or f"d{num}", dt.date(2026, 12, num), mp3.name,
                    60, mp3, **base)
    return rss.read_text(encoding="utf-8")


@pytest.fixture
def feed(tmp_path):
    rss, mp3 = tmp_path / "x.rss", tmp_path / "a.mp3"
    mp3.write_bytes(b"x" * 1000)
    _write(rss, mp3, 1, channel_description=f"{DESC}\n\n{DISCLOSURE}",
           funding_url="https://n.com/support.html", funding_label="Support",
           person_name="Patrick", person_url="https://n.com/about.html",
           channel_keywords="rockets,space",
           chapters_url="https://n.com/c1.json", transcript_url="https://n.com/t1.json",
           transcript_vtt_url="https://n.com/t1.vtt")
    return rss, mp3


def test_a_partial_writer_keeps_the_channel(feed):
    rss, mp3 = feed
    text = _write(rss, mp3, 2)  # the resynthesize-shaped call
    assert DISCLOSURE in text
    assert "https://n.com/support.html" in text and ">Patrick</podcast:person>" in text
    assert "rockets, space" in text


def test_a_changed_disclosure_or_description_wins(feed):
    rss, mp3 = feed
    text = _write(rss, mp3, 2, channel_description=f"{DESC}\n\nAI Disclosure: new wording.")
    assert "new wording" in text and "curated by Patrick" not in text
    text = _write(rss, mp3, 3, channel_description="A daily show.")
    assert "about rockets" not in text  # a shortened description is never resurrected


def test_a_refresh_keeps_the_items_chapters_and_transcripts(feed):
    rss, mp3 = feed
    before = rss.read_text(encoding="utf-8")
    assert before.count("podcast:transcript") == 2 and before.count("podcast:chapters") == 1
    text = _write(rss, mp3, 1, keep_existing_guid=True, desc="d1 + video")
    assert text.count("podcast:transcript") == 2 and text.count("podcast:chapters") == 1
    assert "https://n.com/t1.vtt" in text and "https://n.com/c1.json" in text
