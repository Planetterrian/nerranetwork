#!/usr/bin/env python3
"""Give the account Worker the keys it lacks (Dec 28 2026).

``nerra-gallery-api`` (api.nerranetwork.com) ran from Sep 13 to Dec 28 without
``STRIPE_SECRET_KEY``. "Manage plan & billing" never showed on My Nerra, a
cancelled or failed payment was known only from its event, and deleting a
paying account was refused. The operator list said the key was set; it was
set as this REPOSITORY's secret, and the Worker keeps its own. It also lacked
``GITHUB_DISPATCH_TOKEN``, so no new member got the first edition in minutes
that the welcome page describes. Both were waiting for somebody to paste a
value this repository already holds.

"Deploy Workers" runs this after each deploy of the gallery Worker:

1. Any setting in ``COPIES`` the Worker does not have is copied from the
   repository secret named there. One it has is left alone, so a narrower key
   put on the Worker by hand stays. After changing a repository secret, run
   "Deploy Workers" with "refresh_keys" on (``--refresh``): it hands them over
   again.
2. Nerra's own billing page is kept in Stripe (``portal_form``) and its id is
   given to the Worker. The account's default page is shared with another
   business: it offers that business's plans too, and it ends a free trial
   the moment a member switches plans.
3. With ``PERSONAL_DEMAND_TOKEN`` it asks the live Worker what it is set up
   for, so the log ends in evidence and not in "sent".

The log of this repository is public. It names only settings this file knows:
never a value, and never any other name the Worker holds, because a value can
be saved as a name by mistake.

Exit 1 when Cloudflare refuses, or when the Worker still has no billing page.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

WORKER = "nerra-gallery-api"
CLOUDFLARE = "https://api.cloudflare.com/client/v4"
STRIPE = "https://api.stripe.com/v1"
SITE = "https://nerranetwork.com"
LIVE = "https://api.nerranetwork.com"

#: Worker setting -> the environment variable that carries its value here.
COPIES = {
    # Restricted; checked first with `stripe_key_problem`.
    "STRIPE_SECRET_KEY": "STRIPE_SECRET_KEY",
    # Fine-grained: Actions read and write on the private batch repo only,
    # which is exactly what the Worker's on-demand builds need.
    "GITHUB_DISPATCH_TOKEN": "PERSONAL_BATCH_DISPATCH_TOKEN",
}
PORTAL_SETTING = "STRIPE_PORTAL_CONFIG"

#: The two membership links; the products behind them are what a member may
#: switch between (scripts/stripe_personal_trial.py owns the links).
PERSONAL_LINK_URLS = (
    "https://buy.stripe.com/8x26oI4Ho7Lc6Qa1VB0Ba00",
    "https://buy.stripe.com/dRm6oI7TAfdEgqK9o30Ba01",
)


def call(method: str, url: str, token: str, *, form: dict | None = None,
         body: dict | None = None, basic: bool = False) -> tuple[int, dict]:
    """One request -> (status, JSON). Status 0 when nothing answered."""
    auth = ("Basic " + base64.b64encode(f"{token}:".encode()).decode()
            if basic else f"Bearer {token}")
    headers = {"Authorization": auth, "User-Agent": "nerra-deploy"}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            status, raw = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    except (urllib.error.URLError, TimeoutError) as exc:
        print(f"  no answer from {urllib.parse.urlsplit(url).netloc}: "
              f"{type(exc).__name__}")
        return 0, {}
    try:
        parsed = json.loads(raw or b"{}")
    except ValueError:
        parsed = {}
    return status, parsed if isinstance(parsed, dict) else {}


def stripe(method: str, path: str, key: str, form: dict | None = None) -> tuple[int, dict]:
    return call(method, f"{STRIPE}{path}", key, form=form, basic=True)


# ---------------------------------------------------------------------------
# The Worker's settings
# ---------------------------------------------------------------------------

def worker_url(account: str) -> str:
    return f"{CLOUDFLARE}/accounts/{account}/workers/scripts/{WORKER}/secrets"


def settings_present(account: str, token: str) -> set[str] | None:
    """The Worker's secret names, or None when they could not be read. The
    caller must never print one it does not know (see the module docstring)."""
    status, body = call("GET", worker_url(account), token)
    if status != 200 or not body.get("success", True):
        print(f"::error::Cloudflare would not list {WORKER}'s settings (HTTP {status})")
        return None
    return {str(s.get("name")) for s in body.get("result") or [] if isinstance(s, dict)}


def put_setting(account: str, token: str, name: str, value: str) -> bool:
    status, body = call("PUT", worker_url(account), token,
                        body={"name": name, "text": value, "type": "secret_text"})
    ok = status in (200, 201) and bool(body.get("success", True))
    print(f"  {name}: given to the Worker" if ok
          else f"::error::Cloudflare refused {name} (HTTP {status})")
    return ok


def stripe_key_problem(key: str) -> str:
    """Why this key cannot serve members, or "" when it can. Each probe names
    an object that cannot exist: Stripe checks permission first, so 403 is
    "may not" and "no such customer" is "may". Nothing is made."""
    probes = (("open the billing page", "POST", "/billing_portal/sessions",
               {"customer": "cus_nerra_permission_probe"}),
              ("read a membership", "GET", "/subscriptions/sub_nerra_permission_probe", None),
              # Deleting an account cancels its plan (workers/gallery/src/app.ts).
              ("cancel a membership", "POST", "/subscriptions/sub_nerra_permission_probe",
               {"metadata[probe]": "1"}))
    for what, method, path, form in probes:
        status, _ = stripe(method, path, key, form)
        if status in (401, 403):
            return f"Stripe says it may not {what} (HTTP {status})"
        if status not in (400, 404):
            return f"Stripe did not say whether it may {what} (HTTP {status})"
    return ""


# ---------------------------------------------------------------------------
# Nerra's own billing page
# ---------------------------------------------------------------------------

def membership_plans(key: str) -> list[tuple[str, str]]:
    """(product, price) behind each membership link, or [] when unreadable."""
    links: dict[str, str] = {}
    after = ""
    while True:
        status, page = stripe("GET", "/payment_links?limit=100" + after, key)
        rows = page.get("data") or []
        if status != 200:
            return []
        links.update({str(pl.get("url")): str(pl.get("id")) for pl in rows})
        if not page.get("has_more") or not rows:
            break
        after = f"&starting_after={rows[-1]['id']}"
    plans: list[tuple[str, str]] = []
    for url in PERSONAL_LINK_URLS:
        status, items = stripe("GET", f"/payment_links/{links.get(url)}/line_items", key)
        prices = [i.get("price") or {} for i in items.get("data") or []]
        if status != 200 or len(prices) != 1:
            return []
        product = prices[0].get("product")
        plans.append((product if isinstance(product, str) else str((product or {}).get("id")),
                      str(prices[0].get("id"))))
    return plans


def portal_form(plans: list[tuple[str, str]]) -> dict[str, str]:
    """What a member may do on Nerra's billing page."""
    form = {
        "business_profile[headline]": "Nerra Personal: your plan, card and invoices",
        "business_profile[privacy_policy_url]": f"{SITE}/privacy-policy.html",
        "business_profile[terms_of_service_url]": f"{SITE}/terms-of-service.html",
        "default_return_url": f"{SITE}/account.html?billing=1",
        "features[invoice_history][enabled]": "true",
        "features[payment_method_update][enabled]": "true",
        # The address the membership is known by stays the one they sign in
        # with, so an email change is not offered here.
        "features[customer_update][enabled]": "true",
        "features[customer_update][allowed_updates][0]": "name",
        "features[customer_update][allowed_updates][1]": "address",
        "features[subscription_cancel][enabled]": "true",
        "features[subscription_cancel][mode]": "at_period_end",
        "features[subscription_cancel][cancellation_reason][enabled]": "true",
        "features[subscription_update][enabled]": "true",
        "features[subscription_update][default_allowed_updates][0]": "price",
        # As the shared page does it: the difference is settled at once.
        "features[subscription_update][proration_behavior]": "always_invoice",
        # Unlike the shared page: a switch does not end the free trial.
        "features[subscription_update][trial_update_behavior]": "continue_trial",
    }
    reasons = ("too_expensive", "unused", "missing_features", "low_quality",
               "too_complex", "switched_service", "customer_service", "other")
    for i, reason in enumerate(reasons):
        form[f"features[subscription_cancel][cancellation_reason][options][{i}]"] = reason
    for i, (product, price) in enumerate(plans):
        form[f"features[subscription_update][products][{i}][product]"] = product
        form[f"features[subscription_update][products][{i}][prices][0]"] = price
    return form


def ensure_portal(key: str) -> tuple[str, bool]:
    """(the page's id, whether it was made just now); ("", False) when it
    could not be read or made. The Worker then opens the default page."""
    plans = membership_plans(key)
    if len(plans) != len(PERSONAL_LINK_URLS):
        print("::warning::billing page: could not read the two plans from Stripe; "
              "the account's default page stays in use")
        return "", False
    form = portal_form(plans)
    mark = hashlib.sha256(json.dumps(form, sort_keys=True).encode()).hexdigest()[:16]
    form.update({"metadata[nerra]": "member-portal", "metadata[form]": mark})
    status, page = stripe("GET", "/billing_portal/configurations?active=true&limit=100", key)
    if status != 200:
        print(f"::warning::billing page: Stripe would not list them (HTTP {status})")
        return "", False
    ours = next((c for c in page.get("data") or []
                 if (c.get("metadata") or {}).get("nerra") == "member-portal"), None)
    if ours and (ours.get("metadata") or {}).get("form") == mark:
        print(f"  billing page: {ours['id']} is as it should be")
        return str(ours["id"]), False
    path = "/billing_portal/configurations" + (f"/{ours['id']}" if ours else "")
    status, made = stripe("POST", path, key, form)
    if status != 200 or not made.get("id"):
        err = made.get("error") or {}
        print(f"::warning::billing page: Stripe refused it (HTTP {status}, "
              f"{err.get('param') or err.get('code') or 'no reason given'}); "
              f"{'the last version' if ours else 'the default page'} stays in use")
        return (str(ours["id"]) if ours else ""), False
    print(f"  billing page: {made['id']} {'updated' if ours else 'made'}, "
          f"{len(plans)} plans, a switch keeps the free trial")
    return str(made["id"]), not ours


# ---------------------------------------------------------------------------

def live_settings(token: str, tries: int = 6, wait: float = 5.0) -> dict | None:
    """What the live Worker says it is set up for (yes or no for each). A new
    setting takes a few seconds to arrive, so it is asked again while
    anything is still a no."""
    seen = None
    for i in range(tries):
        if i:
            time.sleep(wait)
        status, body = call("GET", f"{LIVE}/api/admin/personal-feed-health", token)
        if status == 200 and isinstance(body.get("settings"), dict):
            seen = {str(k): bool(v) for k, v in body["settings"].items()}
            if all(seen.values()):
                break
    return seen


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--refresh", action="store_true",
                    help="hand the keys over again, also those the Worker already has")
    refresh = ap.parse_args(argv).refresh
    env = {k: os.environ.get(k, "").strip() for k in (
        "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "PERSONAL_DEMAND_TOKEN",
        *COPIES.values())}
    account, token = env["CLOUDFLARE_ACCOUNT_ID"], env["CLOUDFLARE_API_TOKEN"]
    if not account or not token:
        print("No Cloudflare credentials here; nothing checked.")
        return 0
    have = settings_present(account, token)
    if have is None:
        return 1
    failed = False
    for name, source in COPIES.items():
        value = env[source]
        if name in have and not refresh:
            print(f"  {name}: already there")
        elif not value:
            print(f"::warning::{name}: this repository has no {source} to give {WORKER}")
        elif name == "STRIPE_SECRET_KEY" and (problem := stripe_key_problem(value)):
            print(f"::warning::{name} not given to {WORKER}: {problem}")
        elif put_setting(account, token, name, value):
            have.add(name)
        else:
            failed = True
    if env["STRIPE_SECRET_KEY"]:
        page, new = ensure_portal(env["STRIPE_SECRET_KEY"])
        if page and (new or refresh or PORTAL_SETTING not in have):
            failed = not put_setting(account, token, PORTAL_SETTING, page) or failed
    if env["PERSONAL_DEMAND_TOKEN"]:
        live = live_settings(env["PERSONAL_DEMAND_TOKEN"])
        if live is None:
            print("::warning::the live Worker did not say what it is set up for")
        else:
            print("The live Worker says: " + ", ".join(
                f"{k} {'yes' if v else 'NO'}" for k, v in sorted(live.items())))
            failed = failed or not live.get("billing_page")
    if "STRIPE_SECRET_KEY" not in have:
        print(f"::error::{WORKER} has no STRIPE_SECRET_KEY: no member can open the "
              "billing page from My Nerra")
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
