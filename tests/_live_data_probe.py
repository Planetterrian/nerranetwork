"""Find the tests that read the network's LIVE output (Nov 30 2026).

Load it with ``-p tests._live_data_probe --live-data-report=PATH``. Every
file a test opens is recorded through ``sys.addaudithook``; a test (or a
module's collection) that opens anything under a generated path -- what the
pipeline commits ~100 times a day: digests, blog, api, site/data, the feeds,
the root pages -- is written to PATH as JSON ``{nodeid: [paths...]}``.

Why it exists: in November 2026 main's Run Tests was red for ~280 hours, and
nearly every spell was a test asserting something about TODAY's episode,
dub, chapter file or analytics snapshot. Those tests run on data that changes
under them, so they go red on a new episode, never on the pull request that
happens to merge next. They now carry the ``live_data`` marker (from
``tests/live_data_tests.txt``), run in the non-blocking Data checks
workflow, and stay out of the merge gate. This probe is how that list stays
true: ``scripts/live_data_tests.py --check`` compares a probe report with the
committed list and names any test that reads live output without the marker.

The probe cannot see a file a SUBPROCESS opens (node, ffmpeg). It is a floor,
not a proof.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The paths test.yml's push filter already calls "generated output", plus the
# content lake. Keep the two in step: a path the pipeline writes daily is
# live data whether or not a test means to read it.
GENERATED_PREFIXES = (
    "digests/",
    "blog/",
    "claims/",
    "topics/",
    "ru/",
    "fr/",
    "api/",
    "site/data/",
    "assets/share/",
    "specials/",
    "books/catalog.json",
    "data/content_lake",
    "data/feed_audit_",
    "data/archives/",
)
GENERATED_ROOT_SUFFIXES = (".rss", ".html", ".xml")
# Root pages written by hand (or rendered only when their template changes in
# a pull request): no pipeline commit touched them in November 2026. A test
# that reads one is a code test. Add a page here only on that evidence.
HAND_WRITTEN_ROOT_PAGES = frozenset({
    "advertise.html",
    "age-of-ai-apply.html",
    "age-of-ai-studio.html",
    "landing-test.html",
    "management.html",
    "media-kit.html",
    "modern-investing-resources.html",
    "nerra-voices-apply.html",
    "sponsorship-kit.html",
})

_state: dict = {"id": None, "hits": {}}


def is_generated(rel: str) -> bool:
    """True when a repo-relative path is pipeline output."""
    if rel.startswith(GENERATED_PREFIXES):
        return True
    return ("/" not in rel and rel.endswith(GENERATED_ROOT_SUFFIXES)
            and rel not in HAND_WRITTEN_ROOT_PAGES)


def _hook(event, args):
    if event != "open" or _state["id"] is None:
        return
    path = args[0] if args else None
    if not isinstance(path, (str, bytes, os.PathLike)):
        return
    try:
        path = os.fsdecode(path)
    except Exception:
        return
    if not os.path.isabs(path):
        path = os.path.join(os.getcwd(), path)
    root = str(ROOT) + os.sep
    if not path.startswith(root):
        return
    rel = path[len(root):].replace(os.sep, "/")
    if is_generated(rel):
        _state["hits"].setdefault(_state["id"], set()).add(rel)


def pytest_addoption(parser):
    parser.addoption("--live-data-report", default=None,
                     help="write the tests that read generated output to this JSON file")


def pytest_configure(config):
    if config.getoption("--live-data-report"):
        sys.addaudithook(_hook)


def pytest_collectstart(collector):
    if collector.nodeid.endswith(".py"):
        _state["id"] = "COLLECT::" + collector.nodeid


def pytest_collectreport(report):
    _state["id"] = None


def pytest_runtest_setup(item):
    _state["id"] = item.nodeid


def pytest_runtest_teardown(item):
    _state["id"] = None


def pytest_sessionfinish(session):
    out = session.config.getoption("--live-data-report")
    if not out:
        return
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    path = Path(out)
    if worker:
        path = path.with_name(f"{path.stem}.{worker}{path.suffix}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({k: sorted(v) for k, v in sorted(_state["hits"].items())},
                               indent=1), encoding="utf-8")
