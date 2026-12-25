"""Put back a story item's missing ``Source:`` line (Dec 25 2026).

The digest writer drops Source lines on some days, and the one corrective
regeneration does not always bring them back: Models & Agents Ep274 shipped 10
of 12 items with no link, after a retry asked for exactly that, and the claims
gate then had nothing to check those items against. The item headings are the
articles' own headlines, so the link is already known.

A wrong link is worse than none, so an item is only given a link when its
heading IS one fetched article's title:

* the same words in the same order, ignoring case and punctuation, or
* the whole opening of a longer title, at least ``PREFIX_MIN_WORDS`` words
  (the writer dropped a subtitle);

and exactly one article fits. Everything else is left for the
``items_without_source`` lint. Deterministic, no network and no model call.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Set, Tuple

from engine.digest_lint import story_items, urls_in
from engine.url_utils import is_google_news_url

PREFIX_MIN_WORDS = 8

_SOURCE_SUFFIX_RE = re.compile(r"\s+[-—|]\s+[^-—|]{2,35}$")


def _norm(text: str) -> str:
    return " ".join(re.findall(r"\w+", (text or "").lower()))


def _article_titles(articles: Iterable[Dict[str, Any]]) -> List[Tuple[str, str]]:
    """``(normalised title, url)`` for every article with a usable link."""
    out: List[Tuple[str, str]] = []
    for art in articles or []:
        url = (art.get("url") or "").strip()
        title = (art.get("title") or "").strip()
        if not title or not url.startswith(("http://", "https://")) or is_google_news_url(url):
            continue
        for form in {title, _SOURCE_SUFFIX_RE.sub("", title)}:
            if _norm(form):
                out.append((_norm(form), url))
    return out


def _headings(first_line: str) -> List[str]:
    """The heading as written, and without its ``: Outlet`` tail."""
    bold = re.match(r"^\s*(?:\d+\.\s*)?\*\*(.+?)\*\*", first_line)
    if not bold:
        return []
    head = bold.group(1).strip().rstrip(":")
    return [h for h in dict.fromkeys(
        (_norm(head), _norm(head.rpartition(":")[0]))) if h]


def _link_for(first_line: str, titles: List[Tuple[str, str]]) -> str:
    heads = _headings(first_line)
    for head in heads:
        urls: Set[str] = {u for t, u in titles if t == head}
        if urls:
            return urls.pop() if len(urls) == 1 else ""
    for head in heads:
        if len(head.split()) < PREFIX_MIN_WORDS:
            continue
        urls = {u for t, u in titles if t.startswith(head + " ")}
        if urls:
            return urls.pop() if len(urls) == 1 else ""
    return ""


def restore_item_sources(digest: str, articles) -> Tuple[str, int]:
    """``(digest, items given a Source line)``. The rest is unchanged."""
    titles = _article_titles(articles)
    if not digest or not titles:
        return digest, 0
    lines = digest.split("\n")
    stripped = [ln.strip() for ln in lines]
    inserts: Dict[int, str] = {}
    start = 0
    for block in story_items(digest):
        body = [ln.strip() for ln in block.split("\n") if ln.strip()]
        try:
            at = stripped.index(body[0], start)
            for ln in body[1:]:
                at = stripped.index(ln, at + 1)
        except ValueError:  # the block cannot be placed: leave it alone
            continue
        start = at + 1
        if len(body) < 2 or urls_in(block):
            continue
        url = _link_for(body[0], titles)
        if url:
            inserts[at] = f"Source: {url}"
    for at in sorted(inserts, reverse=True):
        lines.insert(at + 1, inserts[at])
    return "\n".join(lines), len(inserts)
