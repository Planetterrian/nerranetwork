"""Guards for scripts/stripe_personal_trial.py (Dec 17 2026)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "stripe_personal_trial", ROOT / "scripts" / "stripe_personal_trial.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

END = "subscription_data[trial_settings][end_behavior][missing_payment_method]"


def test_a_trial_without_a_card_cancels_never_pauses():
    # The Worker stops serving on `canceled`; `paused` and `past_due` are
    # not in its DEAD_STATUSES, so either would keep an unpaid feed live.
    assert mod.WANTED[END] == "cancel"
    worker = (ROOT / "workers/gallery/src/personal.ts").read_text()
    assert '"canceled"' in worker.split("DEAD_STATUSES")[1].split(")")[0]


def test_only_changed_parameters_are_sent():
    link = {"payment_method_collection": "always",
            "allow_promotion_codes": True,
            "subscription_data": {"trial_settings": {
                "end_behavior": {"missing_payment_method": "cancel"}}}}
    assert mod.changes_for(link) == {"payment_method_collection": "if_required"}
    done = {"payment_method_collection": "if_required",
            "allow_promotion_codes": True,
            "subscription_data": {"trial_settings": {
                "end_behavior": {"missing_payment_method": "cancel"}}}}
    assert mod.changes_for(done) == {}


def test_promotion_codes_get_switched_on():
    # Dec 17: ADVENTNERRA had nowhere to go because both links had the
    # promotion code box off. The API returns a bool; the form sends "true".
    live = {"payment_method_collection": "if_required",
            "allow_promotion_codes": False,
            "subscription_data": {"trial_settings": {
                "end_behavior": {"missing_payment_method": "cancel"}}}}
    assert mod.changes_for(live) == {"allow_promotion_codes": "true"}


def test_advent_code_problems_are_named():
    now = 1_800_000_000
    ok_promo = {"active": True, "expires_at": now + 60, "times_redeemed": 0}
    ok_coupon = {"valid": True, "applies_to": {"products": ["prod_a"]}}
    assert mod.coupon_problems(ok_promo, ok_coupon, {"prod_a"}, now) == []
    assert mod.coupon_problems(ok_promo, {"valid": True}, {"prod_a"}, now) == []
    assert "coupon covers none of the links' products" in mod.coupon_problems(
        ok_promo, ok_coupon, {"prod_b"}, now)
    assert "promotion code has expired" in mod.coupon_problems(
        {"active": True, "expires_at": now - 1}, ok_coupon, {"prod_a"}, now)
    assert "promotion code is inactive" in mod.coupon_problems(
        {"active": False}, ok_coupon, {"prod_a"}, now)


def test_the_links_are_the_ones_the_site_sells():
    join = (ROOT / "join.html").read_text(errors="ignore")
    for url in mod.PERSONAL_LINK_URLS:
        assert url in join, url
