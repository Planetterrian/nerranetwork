"""Which episode posts search engines may index (Dec 18 2026).

One module owns the decision. On Oct 30 2026 Google stopped showing almost
the whole site overnight (about 450 impressions a day to about 20) with no
manual action, the index count steady and nothing wrong with crawling: the
signature of a site-level judgement on mass-produced pages. 3,538 of the
sitemap's 3,760 URLs were episode posts, most of them daily news digests
nobody searches for a month later. docs/index_policy.md has the record.

The rule (settings in shows/contracts/index_policy.yaml):

- a show listed under ``always_index`` keeps every post indexable;
- any other show is a news show: a post is indexable for ``fresh_days``
  after its date, and after that only when it is listed under ``earned``;
- a post with no readable date stays indexable (never a guessed cut).

A post that is not indexable carries ``ROBOTS_TAG`` and stays out of
sitemap.xml. It is still published, linked and followed.

Dec 22 2026: the ``*-summaries.html`` pages follow ``index_summaries`` (false).
Each one prints the full text of a show's newest posts again, so 31 pages
repeated posts that are, or were just, indexed at their own address.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Optional

import yaml

ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = ROOT / "shows" / "contracts" / "index_policy.yaml"

# Not the redirect stubs' ``content="noindex, follow"`` spelling, so a pruned
# post is never mistaken for a stub (generate_html._REDIRECT_STUB_MARK).
ROBOTS_CONTENT = "noindex,follow"
ROBOTS_TAG = f'<meta name="robots" content="{ROBOTS_CONTENT}" data-nn-index-policy="archive">'

_CHARSET = '<meta charset="UTF-8">'
_TAG_RE = re.compile(r'[ \t]*<meta name="robots"[^>]*data-nn-index-policy="archive"[^>]*>\n?')
_DATE_RE = re.compile(r'"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})')
_EP_RE = re.compile(r"^ep(\d+)\.html$", re.I)


@lru_cache(maxsize=1)
def load_policy() -> dict:
    data = yaml.safe_load(POLICY_PATH.read_text(encoding="utf-8")) or {}
    fresh = int(data["fresh_days"])
    if fresh < 1:
        raise ValueError("index_policy.yaml: fresh_days must be at least 1")
    return {
        "fresh_days": fresh,
        "always_index": frozenset(data.get("always_index") or []),
        "index_summaries": bool(data.get("index_summaries", True)),
        "earned": {slug: frozenset(int(n) for n in (nums or []))
                   for slug, nums in (data.get("earned") or {}).items()},
    }


def _as_date(value) -> Optional[date]:
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def is_indexable(slug: str, episode_num: int, published, today: Optional[date] = None) -> bool:
    """True when the post at blog/<slug>/ep<episode_num> may be indexed."""
    policy = load_policy()
    if slug in policy["always_index"]:
        return True
    if int(episode_num) in policy["earned"].get(slug, ()):
        return True
    day = _as_date(published)
    if day is None:
        return True
    today = today or datetime.now(timezone.utc).date()
    return (today - day).days <= policy["fresh_days"]


def robots_meta(slug: str, episode_num: int, published, today: Optional[date] = None) -> str:
    """The post's robots tag, or "" when it is indexable."""
    return "" if is_indexable(slug, episode_num, published, today) else ROBOTS_TAG


def earned_posts(slug: str) -> frozenset:
    """Episode numbers of *slug* that stay indexed past ``fresh_days``."""
    return load_policy()["earned"].get(slug, frozenset())


def summaries_robots_meta() -> str:
    """A summaries page's robots tag, or "" when they may be indexed."""
    return "" if load_policy()["index_summaries"] else ROBOTS_TAG


def has_tag(html: str) -> bool:
    return bool(_TAG_RE.search(html[:4000]))


def apply_to_html(html: str, indexable: bool) -> str:
    """Return *html* with the tag present exactly when the post is pruned.

    Idempotent. A page with no charset line to anchor on is returned as is.
    """
    head, rest = html[:4000], html[4000:]
    head = _TAG_RE.sub("", head)
    if not indexable:
        at = head.find(_CHARSET)
        if at == -1:
            return html
        at += len(_CHARSET)
        head = head[:at] + "\n    " + ROBOTS_TAG + head[at:]
    return head + rest


def post_identity(path: Path):
    """(slug, episode number, datePublished or "") for an episode post file."""
    m = _EP_RE.match(path.name)
    if not m:
        return None
    try:
        head = path.read_text(encoding="utf-8", errors="ignore")[:20000]
    except OSError:
        return None
    d = _DATE_RE.search(head)
    return path.parent.name, int(m.group(1)), (d.group(1) if d else "")


def file_is_indexable(path: Path, today: Optional[date] = None) -> bool:
    """The sitemap's question: policy says yes AND the page carries no tag."""
    ident = post_identity(path)
    if ident is None:
        return True
    try:
        if has_tag(path.read_text(encoding="utf-8", errors="ignore")[:4000]):
            return False
    except OSError:
        return True
    return is_indexable(*ident, today=today)
