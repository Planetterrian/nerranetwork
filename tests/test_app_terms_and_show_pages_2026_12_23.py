"""Every show page the API names exists, and the legal pages say who takes an app payment."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT)]

import generate_api as g  # noqa: E402


@pytest.mark.parametrize("show_id", [s["id"] for s in g.SHOWS])
def test_page_url_is_a_real_page(show_id):
    page = g.show_page_url(show_id).removeprefix(g.BASE_URL + "/")
    assert (ROOT / page).is_file(), f"{show_id}: {page} is not on the site"


def test_legal_pages_cover_app_purchases():
    terms = (ROOT / "templates/terms_of_service.html.j2").read_text(encoding="utf-8")
    privacy = (ROOT / "templates/privacy_policy.html.j2").read_text(encoding="utf-8")
    assert "Where the Nerra app for iPhone and iPad offers Nerra Personal" in terms
    assert "On our website, payments are processed by Stripe" in terms
    assert "</strong> on our website is handled entirely by Stripe" in privacy
    assert "if you buy a plan in the Nerra app, Apple takes the payment" in privacy
