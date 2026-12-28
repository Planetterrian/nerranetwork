#!/usr/bin/env python3
"""Ask the account Worker to reconcile the Nerra Daily email's tags (Nov 2026).

``POST /api/admin/sync-email-tags`` sets ``personal-paid`` on every active
Nerra Personal member's Buttondown record and clears it from everyone else,
so the email's Personal pitch is never shown to someone already paying.
``--lineups`` (once, after the first deploy) also adds each member's lineup
shows to their email, and needs ``PERSONAL_ADMIN_TOKEN``. The Worker answers
with counts only.

The nightly run uses ``PERSONAL_DEMAND_TOKEN``, the counts-only token. It
asked for the admin token, which this public repository has never held, so it
skipped itself every night from Nov 1 to Dec 28 2026.

Never fails the caller: a Worker that predates the endpoint answers 404,
which is reported. ``scripts/reconcile_billing.py`` asks through ``ask`` too.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import requests

DEFAULT_BASE = os.environ.get("PERSONAL_API_BASE", "https://api.nerranetwork.com")


def token_from_env(*names: str) -> str:
    """The first of these that is set."""
    values = ((os.environ.get(n) or "").strip() for n in names)
    return next((v for v in values if v), "")


def ask(path: str, token: str, what: str, base: str = DEFAULT_BASE) -> dict | None:
    """POST to the account Worker -> its counts, or None after a warning."""
    try:
        resp = requests.post(f"{base.rstrip('/')}{path}",
                             headers={"Authorization": f"Bearer {token}"}, timeout=120)
    except requests.RequestException as exc:
        print(f"::warning::{what} could not reach the Worker: {type(exc).__name__}")
        return None
    if resp.status_code != 200:
        print(f"::warning::{what} answered HTTP {resp.status_code}"
              + (" (is workers/gallery deployed?)" if resp.status_code == 404 else ""))
        return None
    try:
        body = resp.json()
    except ValueError:
        body = None
    return body if isinstance(body, dict) else {}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--lineups", action="store_true",
                    help="also add each member's lineup shows to their email (one-time backfill)")
    ap.add_argument("--base", default=DEFAULT_BASE)
    args = ap.parse_args(argv)
    names = ("PERSONAL_ADMIN_TOKEN",) if args.lineups else (
        "PERSONAL_DEMAND_TOKEN", "PERSONAL_ADMIN_TOKEN")
    token = token_from_env(*names)
    if not token:
        print(f"::warning::email tags not reconciled: no {names[0]}")
        return 0
    body = ask("/api/admin/sync-email-tags" + ("?lineups=1" if args.lineups else ""),
               token, "email tag sync", args.base)
    if body is not None:
        print("email tag sync:", json.dumps({k: body.get(k) for k in
                                              ("members", "paid", "updated", "not_on_list")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
