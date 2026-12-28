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
# Dec 28 2026: every fixture link already returns to the thank-you page.
JOINED = {"type": "redirect",
          "redirect": {"url": "https://nerranetwork.com/account.html?joined=1"}}


def test_a_trial_without_a_card_cancels_never_pauses():
    # The Worker stops serving on `canceled`; `paused` and `past_due` are
    # not in its DEAD_STATUSES, so either would keep an unpaid feed live.
    assert mod.WANTED[END] == "cancel"
    billing = (ROOT / "workers/gallery/src/billing.ts").read_text()
    assert '"canceled"' in billing.split("DEAD_STATUSES = ")[1].split(")")[0]


def test_only_changed_parameters_are_sent():
    link = {"payment_method_collection": "always",
            "allow_promotion_codes": True,
            "subscription_data": {"trial_settings": {
                "end_behavior": {"missing_payment_method": "cancel"}}},
            "after_completion": JOINED}
    assert mod.changes_for(link) == {"payment_method_collection": "if_required"}
    done = {"payment_method_collection": "if_required",
            "allow_promotion_codes": True,
            "subscription_data": {"trial_settings": {
                "end_behavior": {"missing_payment_method": "cancel"}}},
            "after_completion": JOINED}
    assert mod.changes_for(done) == {}


def test_promotion_codes_get_switched_on():
    # Dec 17: ADVENTNERRA had nowhere to go because both links had the
    # promotion code box off. The API returns a bool; the form sends "true".
    live = {"payment_method_collection": "if_required",
            "allow_promotion_codes": False,
            "subscription_data": {"trial_settings": {
                "end_behavior": {"missing_payment_method": "cancel"}}},
            "after_completion": JOINED}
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


# Dec 28 2026 (subscriptions review): the read-only billing setup report.

def test_the_report_names_every_event_the_worker_acts_on():
    worker = (ROOT / "workers/gallery/src/personal.ts").read_text()
    body = worker.split("export async function handleStripeWebhook")[1]
    for ev in mod.REQUIRED_EVENTS:
        assert f'"{ev}"' in body, ev


def test_missing_events_reads_the_endpoint():
    assert mod.missing_events({"enabled_events": ["*"]}) == []
    have = {"enabled_events": ["checkout.session.completed",
                               "customer.subscription.deleted"]}
    assert mod.missing_events(have) == [
        "customer.subscription.updated",
        "customer.subscription.trial_will_end",
    ]


def test_portal_gaps_name_a_trial_that_cannot_convert():
    full = {"features": {"payment_method_update": {"enabled": True},
                         "subscription_cancel": {"enabled": True},
                         "subscription_update": {"enabled": True}}}
    assert mod.portal_gaps(full) == []
    gaps = mod.portal_gaps({"features": {}})
    assert any("no-card trial" in g for g in gaps)


def test_links_return_payers_to_the_thank_you_page():
    # The links returned to the bare account page, which never said the
    # payment worked; account.html acts on ?joined=1.
    old = {"payment_method_collection": "if_required",
           "allow_promotion_codes": True,
           "subscription_data": {"trial_settings": {
               "end_behavior": {"missing_payment_method": "cancel"}}},
           "after_completion": {"type": "redirect", "redirect": {
               "url": "https://nerranetwork.com/account.html"}}}
    # Stripe refuses a redirect URL sent without its type (run 52221664510:
    # "Missing required param: after_completion[type]"), so both go.
    assert mod.changes_for(old) == {
        "after_completion[type]": "redirect",
        "after_completion[redirect][url]":
            "https://nerranetwork.com/account.html?joined=1"}
    page = (ROOT / "templates/account_page.html.j2").read_text()
    assert "joined=1" in page and "nn-joined-guest" in page
    assert "nn-joined-guest" in (ROOT / "account.html").read_text()


def test_adding_events_resends_the_whole_list():
    sent = {}

    class S:
        def post(self, url, data, timeout):
            sent["url"], sent["data"] = url, data

            class R:
                status_code = 200
                content = b"{}"

                def json(self):
                    return {"enabled_events": [v for _, v in data]}
            return R()

    ep = {"id": "we_1", "enabled_events": ["checkout.session.completed",
                                           "customer.subscription.deleted",
                                           "customer.subscription.updated"]}
    assert mod.add_missing_events(S(), ep)
    assert sent["url"].endswith("/webhook_endpoints/we_1")
    assert sorted(v for _, v in sent["data"]) == sorted(mod.REQUIRED_EVENTS)


# Dec 28 2026, second pass: the memberships by status, and what the key the
# account Worker is given may do. The log of this repository is public.

def test_a_card_on_the_customer_counts_and_unknown_is_not_no():
    assert mod.has_card({"default_payment_method": "pm_1"}) is True
    saved = {"customer": {"invoice_settings": {"default_payment_method": "pm_1"}}}
    assert mod.has_card(saved) is True
    assert mod.has_card({"customer": {"invoice_settings": {}}}) is False
    assert mod.has_card({"customer": "cus_1"}) is None


def test_a_membership_line_says_what_happened_and_never_who():
    line = mod.membership_line({
        "id": "sub_SECRET", "status": "past_due",
        "customer": {"id": "cus_SECRET", "email": "someone@example.com", "name": "Someone",
                     "invoice_settings": {"default_payment_method": "pm_SECRET"}},
        "latest_invoice": {"id": "in_SECRET", "status": "open", "attempt_count": 1,
                           "next_payment_attempt": 1_800_000_000}})
    assert line == ("status=past_due, last invoice open after 1 attempt(s), "
                    "Stripe will try again, card: yes")


def test_the_worker_key_probes_change_nothing_and_quote_nothing(caplog):
    asked = []

    class S:
        def request(self, method, url, data, timeout):
            asked.append((method, url, data or {}))
            denied = "configurations" in url

            class R:
                status_code = 403 if denied else 404
                text = ("The provided key 'rk_live_abc123' needs "
                        "rak_customer_portal_write" if denied else "No such object")
            return R()

    with caplog.at_level("INFO"):
        verdicts = mod.report_worker_key(S())
    assert list(verdicts.values()) == ["yes", "yes", "yes", "yes", "no"]
    assert "rk_live" not in caplog.text
    assert "needs rak_customer_portal_write" in caplog.text
    # Every write names an object that cannot exist, or a value Stripe refuses.
    for method, url, form in asked:
        if method == "POST":
            assert mod.NOBODY in url + "".join(form.values()) or "not-a-boolean" in form.values()
    assert mod.probe_verdict(500) == "not known (HTTP 500)"


def test_the_two_prices_are_the_workers():
    toml = (ROOT / "workers/gallery/wrangler.toml").read_text()
    for price in mod.MEMBER_PRICES:
        assert f'"{price}"' in toml, price
