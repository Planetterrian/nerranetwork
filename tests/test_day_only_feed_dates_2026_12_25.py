"""A feed stamp with a day and no time is that day's END, not its midnight.

Dec 25 2026: Planetterrian's four Nature feeds stamp ``<dc:date>2026-12-16``.
Read as midnight, a paper out on Wednesday afternoon was "34 hours old" at
Thursday's 10:02 UTC run and not yet published at Wednesday's, so a daily show
could never see it. On Dec 16 Nature published 57 items; the next morning's
run fetched one.
"""
from __future__ import annotations

import datetime as dt
from threading import Lock
from types import SimpleNamespace

import pytest

import engine.fetcher as fetcher
from engine.config import SourceConfig, load_config

UTC = dt.timezone.utc
THURSDAY_RUN = dt.datetime(2026, 12, 17, 10, 2, tzinfo=UTC)


def _rdf(*items) -> bytes:
    """An RSS 1.0 feed, the shape nature.com and bioRxiv serve."""
    body = "".join(
        f'<item rdf:about="https://www.nature.com/articles/{i}"><title>{t}</title>'
        f"<link>https://www.nature.com/articles/{i}</link>"
        f"<description>A study of the ageing brain.</description><dc:date>{d}</dc:date></item>"
        for i, (t, d) in enumerate(items)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?><rdf:RDF '
        'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns="http://purl.org/rss/1.0/">'
        f"<channel><title>Nature</title></channel>{body}</rdf:RDF>"
    ).encode()


def _fetch(monkeypatch, payload: bytes, hours: int = 24, cap: int = 0) -> list:
    monkeypatch.setattr(
        fetcher, "_fetch_feed_url", lambda url: SimpleNamespace(content=payload))
    result = fetcher._fetch_single_feed(
        "https://www.nature.com/nature.rss", THURSDAY_RUN - dt.timedelta(hours=hours),
        None, set(), Lock(), cap, label="Nature")
    return result[1]


def test_wednesdays_paper_reaches_thursdays_run(monkeypatch):
    got = _fetch(monkeypatch, _rdf(("Wednesday paper", "2026-12-16"),
                                   ("Tuesday paper", "2026-12-15")))
    assert [a["title"] for a in got] == ["Wednesday paper"]


def test_the_article_keeps_the_feeds_own_date(monkeypatch):
    got = _fetch(monkeypatch, _rdf(("Wednesday paper", "2026-12-16")))
    assert got[0]["published_date"].startswith("2026-12-16T00:00")


@pytest.mark.parametrize("stamp", ["2026-12-16T00:00:00Z", "2026-12-16T09:30:00Z"])
def test_a_stamp_with_a_time_is_taken_at_its_word(monkeypatch, stamp):
    assert _fetch(monkeypatch, _rdf(("Timed", stamp))) == []


def test_a_feed_can_carry_its_own_cap(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        fetcher, "_fetch_single_feed",
        lambda url, cutoff, kw, bad, lock, cap, **k: seen.update({url: cap}))
    fetcher.fetch_rss_articles([{"url": "https://a.example/rss", "max_articles": 10},
                                {"url": "https://b.example/rss", "max_articles": 0},
                                {"url": "https://c.example/rss"}])
    assert seen == {"https://a.example/rss": 10, "https://b.example/rss": 50,
                    "https://c.example/rss": 50}


def test_nature_cannot_take_the_prompt():
    """Preferred publishers are all kept, so the Wednesday batch needs a cap."""
    assert SourceConfig(url="https://x").max_articles == 0
    nature = [s for s in load_config("shows/planetterrian.yaml").sources
              if s.url.endswith("/nature.rss")]
    assert [s.max_articles for s in nature] == [10]


def test_run_show_passes_the_cap():
    from pathlib import Path

    root = Path(fetcher.__file__).resolve().parents[1]
    assert '"max_articles": int(getattr(s, "max_articles", 0) or 0)' in (
        root / "run_show.py").read_text(encoding="utf-8")
