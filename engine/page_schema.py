"""The JSON-LD a page carries when its template declares none of its own.

Dec 8 2026 SEO push. Show pages, episode posts, the homepage, About and FAQ
each write their own structured data; about 130 other indexable pages (the
topic hubs, every show's blog index, the summaries and narrative pages, the
claims pages, the RU/FR hubs and the static pages) carried none at all, so a
search engine had no machine-readable statement of what the page is or where
it sits on the site.

``base.html.j2`` renders :func:`page_schema` in its ``page_schema`` block.
A template that writes its own JSON-LD overrides the block (and may call
:func:`breadcrumb_list` so it still gets a trail). The page's kind and its
trail are derived from the canonical URL, never typed per page, so a new
page of a known shape is covered the day it ships.

What this module never does: invent facts. Every name and description comes
from the page's own ``<title>`` / meta description, or from the show
registry passed in; a list (``ItemList``) is emitted only when the caller
hands over the items the page actually lists.
"""

from __future__ import annotations

import json
import re
from typing import Iterable, Mapping, Optional

SITE = "https://nerranetwork.com"
SITE_NAME = "Nerra Network"

#: A title's network tail, dropped to name the page in a trail.
_TITLE_TAILS = (" | Nerra Network", " — Nerra Network", " · Nerra Network",
                " - Nerra Network", " | Nerra")

#: The trail's last step on a show's sub-pages, where the <title> carries
#: the show name the step before it already says.
_SUBPAGE_NAMES = (("-summaries.html", "Summaries"),
                  ("-narrative.html", "Narrative tracker"))

#: Pages that are lists of other pages. Anything else is a ``WebPage``.
_COLLECTION_RE = re.compile(
    r"^(topics/.+\.html"
    r"|blog/[^/]+/(index|page\d+)\.html"
    r"|blog/index\.html"
    r"|[a-z0-9-]+-(summaries|narrative)\.html"
    r"|ru/[a-z0-9-]+-summaries\.html"
    r"|claims(/[^/]+)?\.html"
    r"|(ru|fr)/index\.html"
    r"|explore\.html|gallery\.html|books\.html|watch\.html|guest-picks\.html"
    r"|data\.html|specials\.html)$"
)

#: Static pages whose schema.org type is more specific than ``WebPage``.
_PAGE_TYPES = {
    "contact.html": "ContactPage",
    "about.html": "AboutPage",
    "faq.html": "FAQPage",
}

_LANG_HOME = {"ru": ("Главная", f"{SITE}/ru/index.html"),
              "fr": ("Accueil", f"{SITE}/fr/index.html")}


def _rel(canonical_url: str) -> str:
    rel = (canonical_url or "").strip()
    if rel.startswith(SITE):
        rel = rel[len(SITE):]
    rel = rel.lstrip("/")
    return rel or "index.html"


def page_name(page_title: str) -> str:
    """The page's own name: its ``<title>`` without the network tail."""
    name = " ".join((page_title or "").split())
    for tail in _TITLE_TAILS:
        if name.endswith(tail) and len(name) > len(tail):
            return name[: -len(tail)].strip()
    return name


def _show_for(rel: str, shows: Mapping[str, Mapping]) -> Optional[Mapping]:
    """The registry entry a show-scoped path belongs to, or None."""
    m = re.match(r"^(?:blog|claims)/([^/.]+)", rel)
    if m and m.group(1) in shows:
        return shows[m.group(1)]
    m = re.match(r"^((?:ru/)?[a-z0-9-]+)-(summaries|narrative)\.html$", rel)
    if m:
        page = f"{m.group(1)}.html"
        for cfg in shows.values():
            if cfg.get("show_page") == page:
                return cfg
    return None


def trail(canonical_url: str, page_title: str,
          shows: Optional[Mapping[str, Mapping]] = None,
          *, name: str = "") -> list[tuple[str, str]]:
    """``[(name, url), ...]`` from the site home to this page.

    Derived from the canonical path: a show's blog, summaries, narrative and
    claims pages sit under the show page; topic hubs under the topics index;
    claims pages under ``claims.html``; RU/FR pages under their language hub.
    """
    shows = shows or {}
    rel = _rel(canonical_url)
    url = f"{SITE}/{rel}" if rel != "index.html" else f"{SITE}/"
    here = name or page_name(page_title) or SITE_NAME
    if not name:
        for suffix, label in _SUBPAGE_NAMES:
            if rel.endswith(suffix) and _show_for(rel, shows or {}):
                here = label
    lang = rel.split("/", 1)[0] if "/" in rel else ""
    if lang in _LANG_HOME:
        home = _LANG_HOME[lang]
        if rel == f"{lang}/index.html":
            return [home]
        items = [home]
    elif rel == "index.html":
        return [(SITE_NAME, f"{SITE}/")]
    else:
        items = [(SITE_NAME, f"{SITE}/")]

    show = _show_for(rel, shows)
    if rel.startswith("topics/") and rel != "topics/index.html":
        items.append(("Topics", f"{SITE}/topics/index.html"))
    elif rel.startswith("claims/"):
        items.append(("Claims", f"{SITE}/claims.html"))
    elif rel.startswith("blog/") and not show and rel != "blog/index.html":
        items.append(("Blog", f"{SITE}/blog/index.html"))
    if show and show.get("show_page") and not rel.startswith("claims/"):
        items.append((show.get("name", ""), f"{SITE}/{show['show_page']}"))
        m = re.match(r"^blog/([^/]+)/page\d+\.html$", rel)
        if m:
            items.append((f"{show.get('name', '')} Blog",
                          f"{SITE}/blog/{m.group(1)}/index.html"))
    if items[-1][1] != url:
        items.append((here, url))
    return items


def breadcrumb_list(items: Iterable[tuple[str, str]]) -> dict:
    return {
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i, "name": n, "item": u}
            for i, (n, u) in enumerate(items, start=1) if n
        ],
    }


def page_kind(canonical_url: str) -> str:
    rel = _rel(canonical_url)
    if rel in _PAGE_TYPES:
        return _PAGE_TYPES[rel]
    return "CollectionPage" if _COLLECTION_RE.match(rel) else "WebPage"


def page_schema(canonical_url: str, page_title: str = "", description: str = "",
                *, lang: str = "en", shows: Optional[Mapping[str, Mapping]] = None,
                items: Optional[Iterable] = None, name: str = "",
                main: bool = True) -> dict:
    """A ``@graph`` of the page (``WebPage``/``CollectionPage``…) and its trail.

    *items* is the list the page shows, as ``(name, url)`` pairs or dicts with
    ``name``/``url``; given, the page carries it as an ``ItemList``
    ``mainEntity``. *main* False emits the trail alone (for a template whose
    own JSON-LD already says what the page is).
    """
    if not canonical_url:
        return {}
    rel = _rel(canonical_url)
    url = f"{SITE}/{rel}" if rel != "index.html" else f"{SITE}/"
    crumbs = trail(canonical_url, page_title, shows, name=name)
    graph: list[dict] = []
    if main:
        node = {
            "@type": page_kind(canonical_url),
            "@id": f"{url}#webpage",
            "url": url,
            "name": name or page_name(page_title) or SITE_NAME,
            "inLanguage": lang or "en",
            "isPartOf": {"@type": "WebSite", "name": SITE_NAME, "url": f"{SITE}/"},
            "publisher": {"@type": "Organization", "name": SITE_NAME,
                          "url": f"{SITE}/"},
        }
        if description:
            node["description"] = " ".join(description.split())
        listed = []
        for it in items or []:
            if isinstance(it, Mapping):
                n, u = it.get("name") or it.get("title"), it.get("url")
            else:
                n, u = it
            if not (n and u):
                continue
            if not str(u).startswith("http"):
                u = f"{SITE}/{str(u).lstrip('./')}"
            listed.append({"@type": "ListItem", "position": len(listed) + 1,
                           "name": " ".join(str(n).split()), "url": u})
        if listed:
            node["mainEntity"] = {"@type": "ItemList",
                                  "numberOfItems": len(listed),
                                  "itemListElement": listed}
        node["breadcrumb"] = {"@id": f"{url}#breadcrumb"}
        graph.append(node)
    if len(crumbs) > 1:
        bc = breadcrumb_list(crumbs)
        bc["@id"] = f"{url}#breadcrumb"
        graph.append(bc)
    elif main:
        graph[0].pop("breadcrumb", None)
    if not graph:
        return {}
    return {"@context": "https://schema.org", "@graph": graph}


def to_script_json(data: Mapping) -> str:
    """JSON for inside ``<script type="application/ld+json">``: ``</`` escaped."""
    if not data:
        return ""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
