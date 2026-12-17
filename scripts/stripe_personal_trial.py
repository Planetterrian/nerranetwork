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

It also reads the advent promotion code and its coupon and prints whether
they would apply to these links (active, expiry, restrictions, which
products the coupon covers). That part never writes anything.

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
}

# The advent offer's code on this account (Dec 16 door). Read only.
ADVENT_CODE = "ADVENTNERRA"


def _form(value) -> object:
    """The API returns booleans; form posts send "true"/"false"."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return value


def current_state(link: dict) -> dict:
    """The two settings this script owns, as the API reports them."""
    trial = ((link.get("subscription_data") or {}).get("trial_settings") or {})
    end = (trial.get("end_behavior") or {}).get("missing_payment_method")
    return {
        "payment_method_collection": link.get("payment_method_collection"),
        "subscription_data[trial_settings][end_behavior][missing_payment_method]": end,
        "allow_promotion_codes": _form(link.get("allow_promotion_codes")),
    }


def changes_for(link: dict) -> dict:
    """Only the parameters whose value differs from what is wanted."""
    have = current_state(link)
    return {k: v for k, v in WANTED.items() if have.get(k) != v}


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
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
