#!/usr/bin/env python3
"""Bring every committed episode post in line with engine/index_policy.py.

Older posts are never re-rendered (generate_html --blogs --latest 3), so a
news post that passes fresh_days needs its robots tag written into the
committed file. This edits only that one line. Dry run by default.

    python scripts/apply_index_policy.py            # report
    python scripts/apply_index_policy.py --apply    # write
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import index_policy  # noqa: E402


def run(blog_dir: Path, *, apply: bool, today=None) -> dict:
    counts: Counter = Counter()
    for path in sorted(blog_dir.glob("*/ep*.html")):
        ident = index_policy.post_identity(path)
        if ident is None:
            continue
        html = path.read_text(encoding="utf-8")
        if 'http-equiv="refresh"' in html[:1200]:
            counts["redirect_stub"] += 1
            continue
        indexable = index_policy.is_indexable(*ident, today=today)
        counts["indexable" if indexable else "pruned"] += 1
        out = index_policy.apply_to_html(html, indexable)
        if out != html:
            counts["changed"] += 1
            if apply:
                path.write_text(out, encoding="utf-8")
        elif not indexable and not index_policy.has_tag(html):
            counts["no_anchor"] += 1
    return dict(counts)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the files")
    ap.add_argument("--blog-dir", default=str(ROOT / "blog"))
    ap.add_argument("--today", default="", help="YYYY-MM-DD (tests)")
    args = ap.parse_args()
    today = datetime.strptime(args.today, "%Y-%m-%d").date() if args.today else None
    counts = run(Path(args.blog_dir), apply=args.apply, today=today)
    verb = "wrote" if args.apply else "would write"
    print(f"index policy: {counts.get('indexable', 0)} indexable, "
          f"{counts.get('pruned', 0)} pruned, {verb} {counts.get('changed', 0)} file(s), "
          f"{counts.get('redirect_stub', 0)} redirect stub(s) left alone")
    if counts.get("no_anchor"):
        print(f"::warning::{counts['no_anchor']} pruned post(s) have no charset line to anchor the tag")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
