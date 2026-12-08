#!/usr/bin/env python3
"""Re-render every show's older blog posts on the current template.

Run by ``.github/workflows/refresh-blog-archive.yml`` once a week (Dec 8
2026). The show runs render only their newest posts (``--latest 3``), so
without this a template fix never reaches the archive.

For each show it runs ``generate_html.py --show <slug> --blogs``, then puts
back, exactly as committed, everything this job does not own:

* the newest ``RECENT_POSTS_KEEP`` episode posts per show (the show runs
  rewrite those daily; touching them here would race a publish);
* every non-post file the regen also writes (show page, summaries,
  narrative and claims pages, blog index pages, feeds);
* any file under blog/ the regen created that git does not track.

What is left in the working tree is older ``blog/<show>/epNNN.html`` posts
only, which the workflow's one pathspec stages.

Environment: ``SHOWS`` (space-separated slugs; blank = every directory
under ``blog/``), ``RECENT_POSTS_KEEP`` (default 5).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_POST_RE = re.compile(r"^blog/([^/]+)/ep(\d+)\.html$")


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True,
                          capture_output=True, text=True).stdout


def owned_paths(changed: list[str], keep_recent: int) -> set[str]:
    """The changed paths this job commits: episode posts older than the
    newest *keep_recent* of their show (newest by episode number, among
    every post the show has, changed or not)."""
    newest: dict[str, set[int]] = {}
    for show_dir in (ROOT / "blog").iterdir() if (ROOT / "blog").is_dir() else []:
        if not show_dir.is_dir():
            continue
        nums = sorted(
            (int(m.group(1)) for m in
             (re.match(r"^ep(\d+)\.html$", p.name) for p in show_dir.iterdir())
             if m),
            reverse=True)
        newest[show_dir.name] = set(nums[:keep_recent])
    out = set()
    for path in changed:
        m = _POST_RE.match(path)
        if m and int(m.group(2)) not in newest.get(m.group(1), set()):
            out.add(path)
    return out


def main() -> int:
    keep = int(os.environ.get("RECENT_POSTS_KEEP") or 5)
    shows = (os.environ.get("SHOWS") or "").split()
    if not shows:
        shows = sorted(p.name for p in (ROOT / "blog").iterdir() if p.is_dir())
    failed = []
    for slug in shows:
        print(f"Re-rendering {slug} …", flush=True)
        r = subprocess.run([sys.executable, "generate_html.py", "--show", slug,
                            "--blogs"], cwd=ROOT)
        if r.returncode != 0:
            print(f"::warning::Could not re-render {slug} (non-fatal)")
            failed.append(slug)

    changed = [p for p in _git("diff", "--name-only").splitlines() if p]
    owned = owned_paths(changed, keep)
    restore = [p for p in changed if p not in owned]
    for i in range(0, len(restore), 200):
        _git("checkout", "HEAD", "--", *restore[i:i + 200])
    for path in _git("ls-files", "--others", "--exclude-standard", "--", "blog").splitlines():
        if path:
            (ROOT / path).unlink(missing_ok=True)
    print(f"{len(owned)} older posts changed; {len(restore)} other files "
          f"put back as committed; {len(failed)} shows failed {failed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
