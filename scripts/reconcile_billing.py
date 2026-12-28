#!/usr/bin/env python3
"""Ask the account Worker to read every membership back from Stripe (Dec 2026).

``POST /api/admin/reconcile-billing`` puts right what a missed event left
wrong, sends the two billing emails that have not gone out (a trial about to
end, a payment that failed) and counts subscriptions Stripe charges that are
nobody's membership here. The daily audit reads the result the next morning
(``scripts/check_personal_feeds.py``), so this only prints it.

Counts only, in the answer and in this public log. Never fails the caller.
"""

from __future__ import annotations

import json
import sys

from sync_email_tags import ask, token_from_env

COUNTS = ("members", "unreadable", "changed", "ended", "trialing", "trialing_no_card",
          "past_due", "emails_sent", "emails_failed", "not_checked", "billed_unmatched")


def main() -> int:
    token = token_from_env("PERSONAL_DEMAND_TOKEN", "PERSONAL_ADMIN_TOKEN")
    if not token:
        print("::warning::memberships not checked against Stripe: no PERSONAL_DEMAND_TOKEN")
        return 0
    body = ask("/api/admin/reconcile-billing", token, "billing check")
    if body is not None:
        print("billing check:", json.dumps({k: body.get(k) for k in COUNTS}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
