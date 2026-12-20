"""Paths into the Nerra app (Dec 20 2026): one switch, one link builder.

Every App Store link goes through ``engine.funnel.app_store_link`` so App
Analytics campaigns parse back with ``parse_campaign_id``; nothing renders
while ``engine.brand.NERRA_APP_LIVE`` is off (the app is not public yet).
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs, urlparse

from engine import brand, funnel, publisher

ROOT = Path(__file__).resolve().parents[1]


def test_app_link_campaign_round_trips():
    url = funnel.app_store_link("spacex", 45)
    assert url.startswith(f"https://apps.apple.com/app/id{funnel.APP_STORE_ID}")
    ct = parse_qs(urlparse(url).query)["ct"][0]
    assert len(ct) <= funnel.APP_STORE_CT_MAX
    parsed = funnel.parse_campaign_id(ct)
    assert parsed is not None and parsed.show == "spacex" and parsed.episode == 45


def test_every_ct_fits_or_is_dropped():
    for slug in ("models_agents_beginners", "omni_view_africa_mideast", "tesla"):
        q = parse_qs(urlparse(funnel.app_store_link(slug, 1234)).query)
        for ct in q.get("ct", []):
            assert len(ct) <= funnel.APP_STORE_CT_MAX
            assert funnel.parse_campaign_id(ct) is not None


def test_show_notes_carry_no_app_line_while_off(monkeypatch):
    monkeypatch.setattr(brand, "NERRA_APP_LIVE", False)
    assert publisher.nerra_app_markdown("spacex", 45) == ""


def test_show_notes_line_when_live(monkeypatch):
    monkeypatch.setattr(brand, "NERRA_APP_LIVE", True)
    line = publisher.nerra_app_markdown("spacex", 45)
    assert "apps.apple.com" in line and "ct=" in line


def test_banner_is_gated_on_the_switch():
    src = (ROOT / "templates" / "base.html.j2").read_text()
    assert 'name="apple-itunes-app"' in src
    assert "nerra_app.live" in src
    assert brand.NERRA_APP_LIVE is False, "flip only once the App Store page is public"
