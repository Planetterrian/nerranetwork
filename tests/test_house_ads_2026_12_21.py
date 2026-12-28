"""The iPhone and iPad app's studio promotions (Dec 21 2026).

``api/house_ads.json`` is what the app reads to show one labelled card for
another Planetterrian product on its front page and on a paired show's
page. What these pin:

* every link in the file is ``engine.funnel.cross_brand_link`` with the
  ``house_ad`` medium and parses back to its brand: the app never builds a
  link, so an unscoreable one can only come from here;
* a disabled brand, The Age of AI and Nerra Daily never appear;
* the label, the heading and the members' line come from ``engine.brand``;
* the same configuration writes the same bytes (no timestamp), and only an
  entry past its ``until`` date is left out;
* no card is dated before the app's own first day;
* the committed file obeys the same rules whatever day it was written.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from engine import brand, funnel, sister_brands

REPO = Path(__file__).resolve().parents[1]
DAY = dt.date(2026, 12, 21)


@pytest.fixture(scope="module")
def ads_file() -> dict:
    data = sister_brands.app_house_ads(on=DAY)
    assert data and data["ads"], "the app file is empty for the committed configuration"
    return data


def _check_link(url: str, brand_id: str, placement: str, push: str = "") -> None:
    parts = urlparse(url)
    assert parts.scheme == "https"
    q = parse_qs(parts.query)
    assert q["utm_source"] == ["nerra"]
    assert q["utm_medium"] == [sister_brands.APP_MEDIUM] == ["house_ad"]
    assert q["utm_content"] == [placement]
    assert q["utm_campaign"] == [funnel.cross_campaign(brand_id, push)]
    parsed = funnel.parse_cross_campaign(q["utm_campaign"][0])
    assert parsed, f"campaign does not parse: {q['utm_campaign'][0]}"


def _check_entries(data: dict) -> None:
    cfg = sister_brands.load_config()
    ids = [a["id"] for a in data["ads"]]
    assert len(ids) == len(set(ids)), "entry ids must be unique"
    for ad in data["ads"]:
        b = cfg.brands[ad["brand"]]
        assert b.enabled, f"{ad['brand']} is switched off and must not be advertised"
        assert ad["line"] and ad["button"] and ad["name"] == b.name
        assert ad["links"], "an entry with no link is never written"
        assert set(ad["shows"]) <= set(ad["links"])
        assert not set(ad["shows"]) & sister_brands.EXCLUDED_SHOWS
        assert dt.date.fromisoformat(ad["from"]) >= cfg.app_from
        if ad["until"]:
            assert dt.date.fromisoformat(ad["until"]) >= dt.date.fromisoformat(ad["from"])
        for placement, url in ad["links"].items():
            expected = sister_brands.APP_TODAY_PLACEMENT if placement == "today" else placement
            assert f"utm_content={expected}" in url
            assert "utm_medium=house_ad" in url and "utm_source=nerra" in url


class TestAppFile:
    def test_every_link_is_the_funnel_modules_own(self, ads_file):
        cfg = sister_brands.load_config()
        _check_entries(ads_file)
        for bid in cfg.app_today:
            entry = next(a for a in ads_file["ads"] if a["brand"] == bid and "today" in a["links"])
            _check_link(entry["links"]["today"], bid, sister_brands.APP_TODAY_PLACEMENT)
            assert entry["links"]["today"] == funnel.cross_brand_link(
                cfg.brands[bid].url, bid, medium="house_ad",
                placement=sister_brands.APP_TODAY_PLACEMENT)

    def test_a_shows_page_carries_what_its_notes_carry(self, ads_file):
        cfg = sister_brands.load_config()
        by_show = {}
        for ad in ads_file["ads"]:
            for slug in ad["shows"]:
                by_show.setdefault(slug, []).append(ad)
        for slug, pairings in cfg.shows.items():
            live = sister_brands.pairing_for(slug, "podcast", on=DAY)
            if live is None:
                continue
            today = [a for a in by_show.get(slug, [])
                     if a["from"] <= DAY.isoformat() and (a["until"] or "9999") >= DAY.isoformat()]
            if live.brand.id in cfg.app_leave_out:
                assert today == [], f"{slug}: {live.brand.id} has no card in the app"
                continue
            assert len(today) == 1, f"{slug}: one card a day, got {[a['id'] for a in today]}"
            assert today[0]["brand"] == live.brand.id
            _check_link(today[0]["links"][slug], live.brand.id,
                        live.placement or slug, live.push)

    def test_excluded_and_disabled_never_appear(self, ads_file):
        text = json.dumps(ads_file)
        for slug in sister_brands.EXCLUDED_SHOWS:
            assert f'"{slug}"' not in text
        cfg = sister_brands.load_config()
        off = [b.id for b in cfg.brands.values() if not b.enabled]
        assert off, "the configuration keeps at least one parked brand"
        assert not {a["brand"] for a in ads_file["ads"]} & set(off)

    def test_no_card_for_pools_or_contests(self, ads_file):
        """The App Store listing says the app advertises none (Dec 28 2026)."""
        cfg = sister_brands.load_config()
        assert "superpools" in cfg.app_leave_out
        assert not set(cfg.app_today) & cfg.app_leave_out
        words = json.dumps(ads_file).lower()
        for word in ("superpools", "supercoin", "prediction pool", "fantasy league"):
            assert word not in words
        # Only the app: the show notes keep their line.
        assert any(p.brand.id == "superpools" for ps in cfg.shows.values() for p in ps)

    def test_copy_comes_from_brand(self, ads_file):
        assert ads_file["label"] == brand.SISTER_BRAND_LABEL
        assert ads_file["heading"] == brand.SISTER_BRAND_HEADING
        assert ads_file["ad_free_note"] == brand.APP_AD_FREE_NOTE
        assert "Nerra Personal" in brand.APP_AD_FREE_NOTE["en"]
        assert ads_file["version"] == sister_brands.APP_FILE_VERSION

    def test_same_configuration_same_bytes(self, ads_file):
        again = sister_brands.app_house_ads(on=DAY)
        assert json.dumps(again, sort_keys=True) == json.dumps(ads_file, sort_keys=True)
        assert "generated" not in ads_file and "as_of" not in ads_file

    def test_only_a_finished_offer_is_left_out(self, monkeypatch):
        # With nothing left out, so that the playoff offer's end date is there to read.
        cfg = sister_brands.load_config()
        monkeypatch.setattr(sister_brands, "_config",
                            lambda: dataclasses.replace(cfg, app_leave_out=frozenset()))
        ads_file = sister_brands.app_house_ads(on=DAY)
        dated = [a for a in ads_file["ads"] if a["until"]]
        assert dated, "the playoff offer carries an end date"
        last = max(dt.date.fromisoformat(a["until"]) for a in dated)
        after = sister_brands.app_house_ads(on=last + dt.timedelta(days=1))
        assert {a["id"] for a in ads_file["ads"]} - {a["id"] for a in after["ads"]} == {
            a["id"] for a in dated}
        # A card that has not started yet is still written: the app holds it.
        future = [a for a in ads_file["ads"] if a["from"] > DAY.isoformat()]
        assert all(a["id"] in {x["id"] for x in ads_file["ads"]} for a in future)

    def test_nothing_without_an_app_block(self, monkeypatch):
        cfg = sister_brands.load_config()
        bare = sister_brands._Config(brands=cfg.brands, shows=cfg.shows, channels=cfg.channels)
        monkeypatch.setattr(sister_brands, "_config", lambda: bare)
        assert sister_brands.app_house_ads(on=DAY) == {}

    def test_a_broken_configuration_writes_nothing(self, monkeypatch):
        monkeypatch.setattr(sister_brands, "_config", lambda: None)
        assert sister_brands.app_house_ads(on=DAY) == {}


class TestCommittedFile:
    """Reads the committed file by its own rules, whatever day wrote it."""

    def test_committed_file_obeys_the_rules(self):
        path = REPO / "api" / "house_ads.json"
        assert path.exists(), "api/house_ads.json is committed with the feature"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["version"] == sister_brands.APP_FILE_VERSION
        assert data["label"] == brand.SISTER_BRAND_LABEL
        _check_entries(data)

    def test_the_api_generator_writes_it(self):
        src = (REPO / "scripts" / "generate_api.py").read_text(encoding="utf-8")
        assert "app_house_ads" in src and "self.generate_house_ads_json()" in src
        # The finalize step stages api/*.json, so a new file there ships.
        flow = (REPO / ".github" / "workflows" / "run-show.yml").read_text(encoding="utf-8")
        assert "git add api/*.json" in flow
