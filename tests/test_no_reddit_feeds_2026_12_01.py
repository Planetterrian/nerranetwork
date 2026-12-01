"""Dec 1 2026: the Reddit feeds are out of every show (Patrick's decision 8a).

Reddit refused the cloud runners (429) on every Nov audit, so the 18 subreddit
feeds on seven shows delivered nothing but wasted fetch time; Env Intel and
Omni View had already dropped theirs. A subreddit is not a source a show may
cite either (FF's ``exclude_domains``). This guard keeps them from coming back
through a YAML edit.
"""
from pathlib import Path

import yaml

SHOWS = Path(__file__).resolve().parent.parent / "shows"


def _feed_urls(raw):
    for key in ("sources", "rss_feeds", "feeds"):
        for entry in raw.get(key) or []:
            if isinstance(entry, dict) and entry.get("url"):
                yield entry["url"]


def test_no_show_fetches_a_subreddit():
    offenders = []
    for path in sorted(SHOWS.glob("*.yaml")):
        raw = yaml.safe_load(path.read_text()) or {}
        if not isinstance(raw, dict):
            continue
        offenders += [f"{path.name}: {u}" for u in _feed_urls(raw) if "reddit.com/" in u]
    assert not offenders, offenders


def test_the_guard_reads_real_feed_lists():
    raw = yaml.safe_load((SHOWS / "tesla.yaml").read_text())
    assert len(list(_feed_urls(raw))) >= 10
