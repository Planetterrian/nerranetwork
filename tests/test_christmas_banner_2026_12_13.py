"""Guards for the homepage's Christmas 2026 card (Dec 13 2026, Patrick).

The front page links the studio's gift guide and 12 days of Christmas on
planetterrian.com until the advent offers end (January 6, 2027, Vancouver
time). What these pin: the card renders before the end and not after; both
links are built by engine.funnel under attribution convention v1
(``pv_x_nerra_christmas``, utm_source ``nerra``), the calendar link lands on
``#advent``; the page carries the same end as ``data-until`` so a page built
before it drops the card in the browser. Delete with the card after the date.

Every render goes to ``tmp_path``: never read a committed generated page.
"""

from __future__ import annotations

import datetime as dt
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from html import unescape

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import generate_html as G  # noqa: E402

UTC = dt.timezone.utc


def _render(tmp_path, now):
    return G.generate_network_page(output_dir=tmp_path, now=now).read_text(encoding="utf-8")


def test_card_renders_before_the_offers_end(tmp_path):
    html = _render(tmp_path, dt.datetime(2026, 12, 20, 15, 0, tzinfo=UTC))
    assert 'id="christmas"' in html
    assert 'data-until="2027-01-07T08:00:00Z"' in html
    hrefs = [unescape(h) for h in re.findall(r'href="(https://planetterrian\.com/christmas[^"]*)"', html)]
    assert len(hrefs) == 2
    for href in hrefs:
        q = parse_qs(urlparse(href).query)
        assert q["utm_source"] == ["nerra"]
        assert q["utm_medium"] == ["house_ad"]
        assert q["utm_campaign"] == ["pv_x_nerra_christmas"]
    assert any(urlparse(h).fragment == "advent" for h in hrefs)


def test_card_is_gone_after_january_6(tmp_path):
    html = _render(tmp_path, dt.datetime(2027, 1, 7, 9, 0, tzinfo=UTC))
    assert 'id="christmas"' not in html
    assert "planetterrian.com/christmas" not in html
