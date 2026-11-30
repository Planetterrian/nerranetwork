#!/usr/bin/env python3
"""Every xAI model id the network pins, checked against what xAI serves (Nov 30 2026).

Why: on Nov 2 2026 xAI retired ``grok-imagine-image-quality`` and routed it,
silently, to ``grok-imagine-image-2.0-low``. ``engine/thumbnail_v2.py`` pins
that id for every headline thumbnail and the book series pins it for cover
art, and nothing in the repo noticed: a retired id keeps answering, it just
answers with something else. The release notes are the only announcement.

This reads the pinned ids from the code and the show YAML (string literals
and YAML values shaped ``grok-*``; comments are never read), asks xAI which
models it serves, and writes ``api/model_currency.json``:

* ``unserved``: a pinned id xAI does not list (retired, renamed, or routed
  to another model). A ``::warning::`` per id; never a failed nightly.
* ``new_models``: models xAI serves that no earlier record had seen. The
  model-upgrade playbook (docs/model_upgrade_playbook.md) decides what to do
  with one; this only makes sure someone reads the news.

A failed request writes ``served: null`` (unread), never an empty list.
``engine/tracking.py`` is a PRICE table and lists old ids on purpose, so it
is reported as ``price_table_only`` and never warned about.
"""

from __future__ import annotations

import argparse
import ast
import json
import logging
import os
import re
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("check_model_ids")

ID_RE = re.compile(r"^grok-[a-z0-9][a-z0-9.\-]*$")
QUOTED_RE = re.compile(r"[\"'`](grok-[a-z0-9][a-z0-9.\-]*)[\"'`]")
PRICE_TABLE = "engine/tracking.py"
# Floating aliases are served by design; they are reported, not checked.
ALIASES_OK = {"grok-latest", "grok-voice-latest"}
API = "https://api.x.ai/v1"
LIST_ENDPOINTS = ("models", "language-models", "image-generation-models")


def _py_files() -> list[Path]:
    files = [ROOT / "run_show.py", ROOT / "generate_html.py"]
    for pattern in ("engine/**/*.py", "pipelines/**/*.py", "scripts/*.py",
                    "voximplant/**/*.py", "shows/hooks/*.py"):
        files.extend(ROOT.glob(pattern))
    return [f for f in files if f.is_file() and "__pycache__" not in f.parts]


def pinned_ids(root: Path = ROOT) -> dict[str, list[str]]:
    """{model id: [repo-relative files]} for every literal grok-* id."""
    found: dict[str, set[str]] = {}

    def add(mid: str, path: Path) -> None:
        found.setdefault(mid, set()).add(path.relative_to(root).as_posix())

    for path in _py_files():
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                    and ID_RE.match(node.value):
                add(node.value, path)

    def walk(obj, path):
        if isinstance(obj, dict):
            for v in obj.values():
                walk(v, path)
        elif isinstance(obj, list):
            for v in obj:
                walk(v, path)
        elif isinstance(obj, str) and ID_RE.match(obj):
            add(obj, path)

    for path in list(root.glob("shows/**/*.yaml")) + list(root.glob("books/**/*.yaml")):
        try:
            walk(yaml.safe_load(path.read_text(encoding="utf-8")), path)
        except (yaml.YAMLError, UnicodeDecodeError):
            continue

    for pattern in ("workers/*/src/**/*.ts", "voximplant/**/*.js"):
        for path in root.glob(pattern):
            if "node_modules" in path.parts:
                continue
            for mid in QUOTED_RE.findall(path.read_text(encoding="utf-8")):
                add(mid, path)
    return {k: sorted(v) for k, v in sorted(found.items())}


def served_ids(api_key: str, session=requests) -> set[str] | None:
    """Ids and aliases xAI lists, or None when nothing could be read."""
    served: set[str] = set()
    read_any = False
    for endpoint in LIST_ENDPOINTS:
        try:
            resp = session.get(f"{API}/{endpoint}", timeout=30,
                               headers={"Authorization": f"Bearer {api_key}"})
        except requests.RequestException as exc:
            log.warning("%s: %s", endpoint, exc)
            continue
        if resp.status_code != 200:
            log.warning("%s: HTTP %s", endpoint, resp.status_code)
            continue
        read_any = True
        body = resp.json()
        for entry in body.get("data") or body.get("models") or []:
            if entry.get("id"):
                served.add(entry["id"])
            served.update(a for a in entry.get("aliases") or [] if a)
    return served if read_any else None


def build_record(pinned: dict[str, list[str]], served: set[str] | None,
                 previous: dict | None) -> dict:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    record: dict = {"generated": now, "pinned": pinned,
                    "served": sorted(served) if served is not None else None}
    if served is None:
        record.update(unserved=None, price_table_only=None, new_models=None)
        return record
    unserved, price_only = [], []
    for mid, files in pinned.items():
        if mid in served or mid in ALIASES_OK:
            continue
        (price_only if files == [PRICE_TABLE] else unserved).append(mid)
    seen_before = set((previous or {}).get("served") or [])
    record["unserved"] = unserved
    record["price_table_only"] = price_only
    # The first record has no baseline: everything would be "new".
    record["new_models"] = sorted(served - seen_before) if seen_before else []
    return record


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s",
                        stream=sys.stdout)
    ap = argparse.ArgumentParser(description="Check pinned xAI model ids")
    ap.add_argument("--out", type=Path, default=ROOT / "api" / "model_currency.json")
    args = ap.parse_args(argv)

    previous = None
    if args.out.exists():
        try:
            previous = json.loads(args.out.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            previous = None
    key = os.environ.get("GROK_API_KEY") or os.environ.get("XAI_API_KEY") or ""
    served = served_ids(key) if key else None
    if served is None and previous and previous.get("served"):
        # Unread tonight: keep last night's reading rather than erase it.
        log.warning("xAI model list unread; keeping the previous record")
        return 0
    record = build_record(pinned_ids(), served, previous)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    for mid in record.get("unserved") or []:
        where = ", ".join(record["pinned"][mid][:3])
        print(f"::warning::xAI does not list pinned model '{mid}' ({where}): "
              f"retired or routed elsewhere; see docs/model_upgrade_playbook.md")
    for mid in record.get("new_models") or []:
        print(f"::notice::xAI now serves '{mid}' (new since the last record)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
