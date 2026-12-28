"""Let a Nerra Personal trial start without a card (Dec 17 2026).

The two Nerra Personal Payment Links were created through the API, so the
Stripe Dashboard cannot edit them ("you can only edit it using the API"),
and the Workbench shell is read-only in live mode. This is the one place
that sets them, from Actions "Stripe: Personal trial without a card".

What it sets on each link, and nothing else:

* ``payment_method_collection = if_required``: checkout asks for a card
  only when the first charge is due today, so a 7-day trial starts without
  one.
* ``subscription_data.trial_settings.end_behavior.missing_payment_method =
  cancel``: a trial that ends with no card CANCELS. The gallery Worker
  stops serving on ``canceled`` (``DEAD_STATUSES``); ``pause`` or the
  default ``create_invoice`` (``past_due``) would leave the member's feed
  running unpaid.
* ``allow_promotion_codes = true`` (Dec 17): checkout shows the "Add
  promotion code" box. Without it the advent code ADVENTNERRA has nowhere
  to go, so it "fails" at checkout even though the code itself is live.
* ``after_completion`` redirect to ``/account.html?joined=1`` (Dec 28): the
  links returned to the bare account page, which never said the payment
  worked (signed out, it only asked the payer to sign in). The page now
  thanks them and waits for the webhook when it sees ``joined=1``.

It also reads the advent promotion code and its coupon and prints whether
they would apply to these links (active, expiry, restrictions, which
products the coupon covers). That part never writes anything.

Dec 28 2026 (subscriptions review): it also prints, read only, the rest of
the billing setup a membership depends on and that no repo file records:
which events the Worker's webhook endpoint receives (``REQUIRED_EVENTS``;
the operator checklist once listed only two, so a plan switch, a
cancel-at-period-end and the trial reminder could all be going unseen),
what the customer portal lets a member do (add a card, cancel, switch),
where each link sends a payer afterwards, and how many trials are running
with and without a card (counts only, never a customer).

Dry run by default: it reads the links and prints what it would change.
The Stripe account is shared with another business, so links are matched
by their exact public URL and nothing else on the account is touched.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys

import requests

log = logging.getLogger("stripe_personal_trial")

API = "https://api.stripe.com/v1"

# The two public Payment Link URLs the site links to (Nerra Personal and
# Personal News Network). Matched exactly; any other link is left alone.
PERSONAL_LINK_URLS = (
    "https://buy.stripe.com/8x26oI4Ho7Lc6Qa1VB0Ba00",
    "https://buy.stripe.com/dRm6oI7TAfdEgqK9o30Ba01",
)

WANTED = {
    "payment_method_collection": "if_required",
    "subscription_data[trial_settings][end_behavior][missing_payment_method]": "cancel",
    "allow_promotion_codes": "true",
    "after_completion[type]": "redirect",
    "after_completion[redirect][url]": "https://nerranetwork.com/account.html?joined=1",
}

# The Worker endpoint every membership event must reach, and the events it
# acts on (workers/gallery/src/personal.ts handleStripeWebhook).
WEBHOOK_URL = "https://api.nerranetwork.com/api/stripe/webhook"
REQUIRED_EVENTS = (
    "checkout.session.completed",
    "customer.subscription.deleted",
    "customer.subscription.updated",
    "customer.subscription.trial_will_end",
)

# The advent offer's code on this account (Dec 16 door). Read only.
ADVENT_CODE = "ADVENTNERRA"


def _form(value) -> object:
    """The API returns booleans; form posts send "true"/"false"."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return value


def current_state(link: dict) -> dict:
    """The settings this script owns, as the API reports them."""
    trial = ((link.get("subscription_data") or {}).get("trial_settings") or {})
    end = (trial.get("end_behavior") or {}).get("missing_payment_method")
    return {
        "payment_method_collection": link.get("payment_method_collection"),
        "subscription_data[trial_settings][end_behavior][missing_payment_method]": end,
        "allow_promotion_codes": _form(link.get("allow_promotion_codes")),
        "after_completion[type]": (link.get("after_completion") or {}).get("type"),
        "after_completion[redirect][url]": (
            ((link.get("after_completion") or {}).get("redirect") or {}).get("url")),
    }


#: Parameters Stripe only accepts together: a changed redirect URL is refused
#: with "Missing required param: after_completion[type]" unless the type is
#: sent with it (Dec 28 2026, Actions run 52221664510).
SENT_TOGETHER = ("after_completion[",)


def changes_for(link: dict) -> dict:
    """The parameters whose value differs from what is wanted, plus every
    parameter Stripe requires alongside one of them (``SENT_TOGETHER``)."""
    have = current_state(link)
    todo = {k: v for k, v in WANTED.items() if have.get(k) != v}
    for prefix in SENT_TOGETHER:
        if any(k.startswith(prefix) for k in todo):
            todo.update({k: v for k, v in WANTED.items() if k.startswith(prefix)})
    return todo


def _list_links(session: requests.Session) -> list[dict]:
    links: list[dict] = []
    params: dict = {"limit": 100}
    while True:
        r = session.get(f"{API}/payment_links", params=params, timeout=30)
        r.raise_for_status()
        body = r.json()
        links.extend(body.get("data") or [])
        if not body.get("has_more") or not body.get("data"):
            return links
        params["starting_after"] = body["data"][-1]["id"]


def _get(session: requests.Session, path: str, params=None) -> dict | None:
    """GET that logs and returns None on a refusal (the key may be scoped)."""
    r = session.get(f"{API}{path}", params=params, timeout=30)
    if r.status_code >= 400:
        err = (r.json().get("error") or {}) if r.content else {}
        log.warning("  could not read %s (%s): %s", path, r.status_code,
                    err.get("message") or r.text[:200])
        return None
    return r.json()


def coupon_problems(promo: dict, coupon: dict, link_products: set[str],
                    now: int) -> list[str]:
    """Reasons the advent code would still be refused on these links."""
    problems = []
    if not promo.get("active"):
        problems.append("promotion code is inactive")
    exp = promo.get("expires_at")
    if exp and exp <= now:
        problems.append("promotion code has expired")
    if not coupon.get("valid", True):
        problems.append("coupon is no longer valid")
    redeem_by = coupon.get("redeem_by")
    if redeem_by and redeem_by <= now:
        problems.append("coupon redeem-by date has passed")
    max_r = promo.get("max_redemptions")
    if max_r and promo.get("times_redeemed", 0) >= max_r:
        problems.append("promotion code is used up")
    covered = set(((coupon.get("applies_to") or {}).get("products")) or [])
    if covered and link_products and not (covered & link_products):
        problems.append("coupon covers none of the links' products")
    return problems


def report_advent_code(session: requests.Session, links: list[dict]) -> None:
    """Print what Stripe would do with the advent code on these links."""
    import time
    found = _get(session, "/promotion_codes",
                 {"code": ADVENT_CODE, "limit": 10})
    if found is None:
        return
    promos = found.get("data") or []
    if not promos:
        log.warning("%s: no promotion code with that name on this account",
                    ADVENT_CODE)
        return
    products: set[str] = set()
    for link in links:
        items = _get(session, f"/payment_links/{link['id']}/line_items",
                     {"limit": 20}) or {}
        for li in items.get("data") or []:
            prod = (li.get("price") or {}).get("product")
            if prod:
                products.add(prod if isinstance(prod, str) else prod.get("id"))
    for promo in promos:
        ref = (promo.get("promotion") or {}).get("coupon") or promo.get("coupon")
        coupon_id = ref if isinstance(ref, str) else (ref or {}).get("id")
        coupon = _get(session, f"/coupons/{coupon_id}",
                      {"expand[]": "applies_to"}) if coupon_id else None
        coupon = coupon or {}
        log.info("%s (%s): active=%s expires_at=%s restrictions=%s",
                 ADVENT_CODE, promo.get("id"), promo.get("active"),
                 promo.get("expires_at"), promo.get("restrictions"))
        log.info("  coupon %s: percent_off=%s amount_off=%s %s duration=%s "
                 "valid=%s applies_to=%s", coupon_id, coupon.get("percent_off"),
                 coupon.get("amount_off"), coupon.get("currency"),
                 coupon.get("duration"), coupon.get("valid"),
                 (coupon.get("applies_to") or {}).get("products"))
        problems = coupon_problems(promo, coupon, products, int(time.time()))
        log.info("  links' products: %s", sorted(products))
        log.info("  %s", "; ".join(problems) if problems
                 else "code itself looks usable on these links")


def missing_events(endpoint: dict) -> list[str]:
    """The required events this endpoint does not receive ("*" is all)."""
    enabled = set(endpoint.get("enabled_events") or [])
    if "*" in enabled:
        return []
    return [e for e in REQUIRED_EVENTS if e not in enabled]


def portal_gaps(config: dict) -> list[str]:
    """What a member could not do in the default customer portal."""
    feats = config.get("features") or {}
    gaps = []
    if not (feats.get("payment_method_update") or {}).get("enabled"):
        gaps.append("cannot add or change a card (a no-card trial then "
                    "cannot convert)")
    if not (feats.get("subscription_cancel") or {}).get("enabled"):
        gaps.append("cannot cancel")
    if not (feats.get("subscription_update") or {}).get("enabled"):
        gaps.append("cannot switch Personal <-> Personal News Network")
    return gaps


def add_missing_events(session: requests.Session, endpoint: dict) -> bool:
    """With --apply: subscribe the Worker's endpoint to the events it acts
    on. Stripe replaces the whole list, so every event it has is resent."""
    miss = missing_events(endpoint)
    if not miss:
        return True
    events = sorted(set(endpoint.get("enabled_events") or []) | set(miss))
    r = session.post(f"{API}/webhook_endpoints/{endpoint['id']}",
                     data=[("enabled_events[]", e) for e in events], timeout=30)
    if r.status_code >= 400:
        err = (r.json().get("error") or {}) if r.content else {}
        log.error("  webhook update refused (%s): %s", r.status_code,
                  err.get("message") or r.text[:300])
        return False
    log.info("  webhook now receives %s", sorted(r.json().get("enabled_events") or []))
    return True


def report_billing_setup(session: requests.Session, links: list[dict],
                         apply: bool = False) -> bool:
    """Read-only unless ``apply``: webhook events, portal features, link
    redirects, trials. With ``apply`` it also adds missing webhook events.
    Returns False when an update was refused."""
    ok = True
    eps = _get(session, "/webhook_endpoints", {"limit": 100})
    if eps is not None:
        ours = [e for e in eps.get("data") or [] if e.get("url") == WEBHOOK_URL]
        if not ours:
            log.warning("webhook: no endpoint for %s on this account", WEBHOOK_URL)
        for ep in ours:
            miss = missing_events(ep)
            log.info("webhook %s: status=%s api_version=%s events=%s",
                     ep.get("id"), ep.get("status"), ep.get("api_version"),
                     sorted(ep.get("enabled_events") or []))
            log.info("  %s", "MISSING " + ", ".join(miss) if miss
                     else "receives every event the Worker acts on")
            if miss and apply:
                ok = add_missing_events(session, ep) and ok
            elif miss:
                log.info("  DRY RUN, would add %s", ", ".join(miss))
    confs = _get(session, "/billing_portal/configurations",
                 {"is_default": "true", "limit": 3})
    for conf in (confs or {}).get("data") or []:
        feats = conf.get("features") or {}
        log.info("portal %s: payment_method_update=%s cancel=%s (mode %s) "
                 "update=%s", conf.get("id"),
                 (feats.get("payment_method_update") or {}).get("enabled"),
                 (feats.get("subscription_cancel") or {}).get("enabled"),
                 (feats.get("subscription_cancel") or {}).get("mode"),
                 (feats.get("subscription_update") or {}).get("enabled"))
        gaps = portal_gaps(conf)
        log.info("  %s", "a member " + "; ".join(gaps) if gaps
                 else "a member can add a card, cancel and switch plans")
    for link in links:
        after = link.get("after_completion") or {}
        trial = (link.get("subscription_data") or {}).get("trial_period_days")
        dest = ((after.get("redirect") or {}).get("url")
                or after.get("type"))
        log.info("link %s: trial_period_days=%s after_completion=%s",
                 link.get("id"), trial, dest)
    trials = _get(session, "/subscriptions",
                  {"status": "trialing", "limit": 100})
    if trials is not None:
        rows = trials.get("data") or []
        with_card = sum(1 for s in rows if s.get("default_payment_method"))
        log.info("trials running: %d (%d with a card, %d without)",
                 len(rows), with_card, len(rows) - with_card)
    return ok


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true",
                    help="update the links (default: dry run)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="%(message)s")

    key = os.environ.get("STRIPE_SECRET_KEY", "").strip()
    if not key:
        log.error("STRIPE_SECRET_KEY is not set")
        return 2
    session = requests.Session()
    session.auth = (key, "")

    by_url = {pl.get("url"): pl for pl in _list_links(session)}
    missing = [u for u in PERSONAL_LINK_URLS if u not in by_url]
    if missing:
        log.error("payment links not found on this account: %s", missing)
        return 1

    failed = 0
    for url in PERSONAL_LINK_URLS:
        link = by_url[url]
        name = (link.get("metadata") or {}).get("product") or link["id"]
        todo = changes_for(link)
        log.info("%s (%s, active=%s): now %s", name, link["id"],
                 link.get("active"), current_state(link))
        if not todo:
            log.info("  already set; nothing to do")
            continue
        if not args.apply:
            log.info("  DRY RUN, would set %s", todo)
            continue
        r = session.post(f"{API}/payment_links/{link['id']}", data=todo,
                         timeout=30)
        if r.status_code >= 400:
            failed += 1
            err = (r.json().get("error") or {}) if r.content else {}
            log.error("  update refused (%s): %s", r.status_code,
                      err.get("message") or r.text[:300])
            continue
        log.info("  updated: now %s", current_state(r.json()))
    report_advent_code(session, [by_url[u] for u in PERSONAL_LINK_URLS])
    if not report_billing_setup(session, [by_url[u] for u in PERSONAL_LINK_URLS],
                                apply=args.apply):
        failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
