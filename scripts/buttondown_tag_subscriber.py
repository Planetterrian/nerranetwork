#!/usr/bin/env python3
"""Tag (or untag) a Buttondown subscriber across all Nerra Network show tags.

Used to:

  - Bootstrap Patrick's own subscription so newsletters reach his inbox
    even though the website signup form didn't tag him.
  - Add an existing subscriber to a new show's mailing list without
    asking them to re-subscribe.
  - Audit which shows a subscriber is on, by passing ``--list``.
  - Audit the full subscriber roster across the network with
    ``--list-all`` (optionally filtered to one show with ``--show``).
  - Prove that looking somebody up by address finds that person
    (``--check``: counts only, safe in a public log).

Reads ``BUTTONDOWN_API_KEY`` from the environment. Tag values come from
each show's ``newsletter.tag`` in ``shows/<slug>.yaml``.

Usage::

    # Tag the user across all 13 shows
    python scripts/buttondown_tag_subscriber.py user@example.com --all

    # Tag for specific shows
    python scripts/buttondown_tag_subscriber.py user@example.com \\
        --show tesla --show fascinating_frontiers

    # Print what tags one user has today
    python scripts/buttondown_tag_subscriber.py user@example.com --list

    # Remove the user from a show's mailing list
    python scripts/buttondown_tag_subscriber.py user@example.com \\
        --show tesla --remove

    # Print the full roster: every subscriber + their tags
    python scripts/buttondown_tag_subscriber.py --list-all

    # Print only subscribers on a specific show's tag
    python scripts/buttondown_tag_subscriber.py --list-all --show tesla

    # CSV output (for spreadsheet import)
    python scripts/buttondown_tag_subscriber.py --list-all --csv > roster.csv

The Buttondown API key needs ``subscribers:read`` and
``subscribers:write`` permissions (the default API key has both).
"""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Set
from urllib.parse import quote

import requests
import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SHOWS_DIR = PROJECT_ROOT / "shows"
# api.buttondown.com is the host the repo's other two Python clients
# use (engine/newsletter.py, scripts/fetch_buttondown_stats.py) and the
# one whose reads are demonstrably working. The Cloudflare Worker still
# posts to api.buttondown.email (workers/gallery/src/buttondown.ts) —
# both hosts are live, and that write path is deliberately left alone
# rather than flipped without a key to verify against.
BUTTONDOWN_API_BASE = "https://api.buttondown.com/v1"
WORKER_API_BASE = "https://api.buttondown.email/v1"
CHECK_SAMPLE = 25


def _load_show_tags() -> Dict[str, str]:
    """Return ``{slug: tag}`` for every show that has a newsletter tag."""
    tags: Dict[str, str] = {}
    for yaml_path in sorted(SHOWS_DIR.glob("*.yaml")):
        if yaml_path.stem.startswith("_") or yaml_path.stem in ("pronunciation_map", "translation_overrides"):
            continue
        try:
            data = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            continue
        nl = data.get("newsletter") or {}
        tag = (nl.get("tag") or "").strip()
        if tag:
            tags[yaml_path.stem] = tag
    return tags


def _is_valid_buttondown_tag(tag: str) -> bool:
    """Buttondown rejects tags that contain no ASCII letter or digit
    (HTTP 400 ``tag_invalid``). Mirror that rule client-side so we
    can drop stale invalid tags from a subscriber's record without
    triggering the same error in our PATCH payload."""
    if not tag:
        return False
    return any(c.isascii() and c.isalnum() for c in tag)


def _get_subscriber(
    email: str, api_key: str, base: str = BUTTONDOWN_API_BASE,
) -> Optional[dict]:
    """The one subscriber with exactly this address, or None.

    ``email_address`` is Buttondown's filter, and it matches PART of an
    address. Until Dec 28 2026 this asked for ``email``, which Buttondown
    ignores: it listed everybody, and the first row was somebody else.
    """
    resp = requests.get(
        f"{base}/subscribers",
        headers={"Authorization": f"Token {api_key}"},
        params={"email_address": email},
        timeout=15,
    )
    if resp.status_code != 200:
        # Not raise_for_status(): its message carries the address into the log.
        raise RuntimeError(f"Buttondown answered HTTP {resp.status_code}")
    want = email.strip().lower()
    for row in (resp.json() or {}).get("results") or []:
        if str(row.get("email_address") or "").lower() == want:
            return row
    return None


def _check(api_key: str) -> int:
    """Look real people up by address and count the right answers.

    Counts only, never an address: this repo's run logs are public.
    """
    people = [p for p in _list_all_subscribers(api_key) if p.get("email_address")]
    kinds = Counter(str(p.get("type") or "unknown") for p in people)
    print(f"{len(people)} on file: "
          + ", ".join(f"{kind} {n}" for kind, n in sorted(kinds.items())))
    # The last ones listed: an unfiltered answer never starts with them.
    sample = people[-CHECK_SAMPLE:]
    for base in (BUTTONDOWN_API_BASE, WORKER_API_BASE):
        for label, shape in (("as stored", str), ("upper case", str.upper)):
            right = 0
            codes = Counter()
            for person in sample:
                try:
                    found = _get_subscriber(shape(person["email_address"]), api_key, base)
                    right += (found or {}).get("id") == person.get("id")
                except (RuntimeError, requests.RequestException) as e:
                    codes[str(e) if isinstance(e, RuntimeError) else type(e).__name__] += 1
            print(f"{base} filter, {label}: {right} of {len(sample)} right {dict(codes)}")
        right = 0
        codes = Counter()
        for person in sample:
            resp = requests.get(
                f"{base}/subscribers/{quote(person['email_address'], safe='')}",
                headers={"Authorization": f"Token {api_key}"}, timeout=15)
            codes[resp.status_code] += 1
            right += resp.status_code == 200 and resp.json().get("id") == person.get("id")
        print(f"{base} by path: {right} of {len(sample)} right {dict(codes)}")
        nobody = _get_subscriber("nobody-here@example.com", api_key, base)
        resp = requests.get(f"{base}/subscribers/nobody-here%40example.com",
                            headers={"Authorization": f"Token {api_key}"}, timeout=15)
        print(f"{base} an address nobody has: filter "
              f"{'finds nobody' if nobody is None else 'WRONG'}, path HTTP {resp.status_code}")
        resp = requests.get(f"{base}/subscribers", params={"email_address": "nobody-here@example.com"},
                            headers={"Authorization": f"Token {api_key}"}, timeout=15)
        print(f"{base} rows sent back for it: {len(resp.json().get('results') or [])}")
        resp = requests.get(f"{base}/subscribers",
                            headers={"Authorization": f"Token {api_key}"}, timeout=15)
        body = resp.json()
        print(f"{base} one plain page holds {len(body.get('results') or [])} of {body.get('count')}")
    return 0


def _create_subscriber(email: str, tags: List[str], api_key: str) -> dict:
    """Create a new subscriber with the given tags."""
    resp = requests.post(
        f"{BUTTONDOWN_API_BASE}/subscribers",
        headers={
            "Authorization": f"Token {api_key}",
            "Content-Type": "application/json",
        },
        json={"email": email, "tags": tags, "type": "regular"},
        timeout=15,
    )
    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"Failed to create subscriber {email}: HTTP {resp.status_code} {resp.text[:300]}"
        )
    return resp.json() or {}


def _list_all_subscribers(api_key: str) -> List[dict]:
    """Return every subscriber Buttondown has on file (paginated).

    Buttondown caps page size at 100. We follow the cursor-style
    ``next`` URL the API returns until exhausted. Network is on the
    order of a few hundred subscribers per show today; even if that
    grows 100x this is still cheap (a handful of HTTP GETs cached
    in-memory).
    """
    subs: List[dict] = []
    url: Optional[str] = f"{BUTTONDOWN_API_BASE}/subscribers"
    params: Optional[Dict[str, str]] = {"page_size": "100"}
    while url:
        resp = requests.get(
            url,
            headers={"Authorization": f"Token {api_key}"},
            params=params,
            timeout=30,
        )
        resp.raise_for_status()
        payload = resp.json() or {}
        subs.extend(payload.get("results") or [])
        url = payload.get("next") or None
        # The ``next`` URL is fully qualified — the server already
        # encoded the cursor as a query arg. Drop our local params
        # so we don't accidentally override page_size on subsequent
        # requests.
        params = None
    return subs


def _print_roster(
    subs: List[dict],
    *,
    filter_tag: Optional[str] = None,
    csv: bool = False,
) -> None:
    """Pretty-print all subscribers with their Buttondown tags.

    *filter_tag*: when set, only subscribers whose ``tags`` array
    contains this exact string are shown. Useful for "who's on Tesla
    Shorts Time" queries.

    *csv*: emit machine-readable comma-separated rows (email, type,
    tag1;tag2;…) for spreadsheet import.
    """
    rows: List[tuple[str, str, List[str]]] = []
    for s in subs:
        email = (s.get("email_address") or s.get("email") or "").strip()
        if not email:
            continue
        sub_type = (s.get("type") or "regular").strip()
        tags = sorted(s.get("tags") or [])
        if filter_tag and filter_tag not in tags:
            continue
        rows.append((email, sub_type, tags))

    rows.sort(key=lambda r: r[0].lower())

    if csv:
        # Emit a header row so the file is self-describing on import.
        print("email,type,tags")
        for email, sub_type, tags in rows:
            # Use ``;`` between tags so the row stays one column.
            print(f"{email},{sub_type},{';'.join(tags)}")
        return

    if not rows:
        if filter_tag:
            print(f"No subscribers tagged {filter_tag!r}.")
        else:
            print("No subscribers on file.")
        return

    # Table output. Column widths from the data so the email column
    # doesn't truncate; tags wrap visually but stay on one line.
    email_w = max(len("EMAIL"), max(len(r[0]) for r in rows))
    type_w = max(len("TYPE"), max(len(r[1]) for r in rows))
    print(f"{'EMAIL':<{email_w}}  {'TYPE':<{type_w}}  TAGS")
    print(f"{'-' * email_w}  {'-' * type_w}  {'-' * 4}")
    for email, sub_type, tags in rows:
        tag_str = ", ".join(tags) if tags else "(none)"
        print(f"{email:<{email_w}}  {sub_type:<{type_w}}  {tag_str}")
    print()
    if filter_tag:
        print(f"Total: {len(rows)} subscriber(s) tagged {filter_tag!r}.")
    else:
        print(f"Total: {len(rows)} subscriber(s).")


def _patch_subscriber_tags(sub_id: str, tags: List[str], api_key: str) -> dict:
    """Replace a subscriber's tag list."""
    resp = requests.patch(
        f"{BUTTONDOWN_API_BASE}/subscribers/{sub_id}",
        headers={
            "Authorization": f"Token {api_key}",
            "Content-Type": "application/json",
        },
        json={"tags": tags},
        timeout=15,
    )
    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"Failed to update subscriber {sub_id}: HTTP {resp.status_code} {resp.text[:300]}"
        )
    return resp.json() or {}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "email",
        nargs="?",
        default=None,
        help="Subscriber email address (omit when using --list-all).",
    )
    parser.add_argument(
        "--show",
        action="append",
        default=[],
        help=(
            "Show slug to tag (can pass multiple). With --list-all, "
            "filters the roster to subscribers tagged for that show."
        ),
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Tag the subscriber for every Nerra Network show.",
    )
    parser.add_argument(
        "--remove",
        action="store_true",
        help="Remove the listed shows' tags instead of adding them.",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="Print the subscriber's current tags and exit.",
    )
    parser.add_argument(
        "--list-all",
        action="store_true",
        help=(
            "Print every Buttondown subscriber and the tags they have. "
            "With --show, filters to one show's tag. With --csv, emits "
            "comma-separated rows for spreadsheet import."
        ),
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Look real subscribers up by address and count the right answers.",
    )
    parser.add_argument(
        "--csv",
        action="store_true",
        help="Use CSV output for --list-all (defaults to a pretty table).",
    )
    parser.add_argument(
        "--api-key",
        default=os.getenv("BUTTONDOWN_API_KEY", "").strip(),
        help="Buttondown API key (defaults to BUTTONDOWN_API_KEY env var).",
    )
    args = parser.parse_args(argv)

    if not args.api_key:
        print("Error: BUTTONDOWN_API_KEY is not set.", file=sys.stderr)
        return 2

    if args.check:
        return _check(args.api_key)

    show_tags = _load_show_tags()

    # Bulk roster path — short-circuits the per-email flow.
    if args.list_all:
        if args.email:
            print("Error: --list-all takes no email argument.", file=sys.stderr)
            return 2
        filter_tag: Optional[str] = None
        if args.show:
            if len(args.show) != 1:
                print(
                    "Error: --list-all --show takes exactly one show slug.",
                    file=sys.stderr,
                )
                return 2
            slug = args.show[0]
            if slug not in show_tags:
                print(f"Unknown show slug: {slug!r}", file=sys.stderr)
                print(f"Known: {sorted(show_tags)}", file=sys.stderr)
                return 2
            filter_tag = show_tags[slug]
        subs = _list_all_subscribers(args.api_key)
        _print_roster(subs, filter_tag=filter_tag, csv=args.csv)
        return 0

    if not args.email:
        print(
            "Error: subscriber email is required (or pass --list-all).",
            file=sys.stderr,
        )
        return 2

    # Resolve which tags the operator wants to mutate.
    if args.list:
        target_tags: Set[str] = set()
    elif args.all:
        target_tags = set(show_tags.values())
    elif args.show:
        unknown = [s for s in args.show if s not in show_tags]
        if unknown:
            print(f"Unknown show slug(s): {unknown}", file=sys.stderr)
            print(f"Known: {sorted(show_tags)}", file=sys.stderr)
            return 2
        target_tags = {show_tags[s] for s in args.show}
    else:
        print("Error: pass --all, --show <slug> (one or more), or --list.",
              file=sys.stderr)
        return 2

    sub = _get_subscriber(args.email, args.api_key)
    if args.list:
        if sub is None:
            print(f"{args.email} is not a subscriber.")
        else:
            existing = sub.get("tags") or []
            print(f"{args.email} (id={sub.get('id')}, type={sub.get('type')})")
            print(f"  tags: {sorted(existing) if existing else '(none)'}")
        return 0

    if sub is None:
        if args.remove:
            print(f"{args.email} is not a subscriber — nothing to remove.")
            return 0
        # Create with the requested tags.
        new_tags = sorted(target_tags)
        created = _create_subscriber(args.email, new_tags, args.api_key)
        print(f"Created subscriber {args.email} (id={created.get('id')}) "
              f"with tags: {new_tags}")
        return 0

    raw_existing = set(sub.get("tags") or [])
    # Filter out tags Buttondown would reject in a PATCH body — these
    # are stale entries from before the YAML migration to ASCII tags
    # (e.g. "Привет, Русский!" / "Финансы Просто"). Including them in
    # the PATCH request triggers HTTP 400 tag_invalid and aborts the
    # whole update, even when the new tag is valid. Logging the
    # dropped names so the operator sees what got cleaned up.
    existing = {t for t in raw_existing if _is_valid_buttondown_tag(t)}
    dropped = raw_existing - existing
    if dropped:
        print(f"Dropping {len(dropped)} stale invalid tag(s) from "
              f"{args.email} that Buttondown would now reject: "
              f"{sorted(dropped)}")
    if args.remove:
        new = existing - target_tags
        action = "Removed"
    else:
        new = existing | target_tags
        action = "Added"
    if new == existing and not dropped:
        print(f"No-op: {args.email} already has the requested tags "
              f"({sorted(existing)}).")
        return 0

    _patch_subscriber_tags(sub.get("id"), sorted(new), args.api_key)
    delta = sorted(target_tags & (new - existing) if action == "Added"
                   else target_tags & (existing - new))
    print(f"{action} tag(s) {delta} on {args.email}. "
          f"Now tagged for {len(new)} show(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
