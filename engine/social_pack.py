"""The day's social posts, drafted from what the shows already published (Dec 15 2026).

Nerra's reach is podcast apps (~16,000 downloads a month) and YouTube (~86,000
views, two thirds of them @NerraRU Shorts); its web traffic is a few engaged
sessions a week and its email list single digits. The network posts on X and
nowhere else. Bluesky, Threads, Mastodon and LinkedIn are free, open to links,
and read by exactly the people the shows are for (space, AI, markets, science),
and nothing was drafted for them.

This module turns ``api/personal_front.json`` (written with every homepage
build: each show's newest stories with hook, deck, headlines, sources, picture
and page) into one post per platform for a handful of stories a day. It makes
no model call and writes nothing a show has not already published: every word
is the episode's own hook, deck, headlines and source outlets, clipped through
``engine.titles``.

Rules that bind:

* Every link is built by ``engine.funnel``: the episode page with
  ``kind="post"``, ``utm_medium=social`` and the platform as ``utm_source``;
  the email ask with ``nerra_daily_signup_link``; a sister brand through
  ``engine.sister_brands`` (surface ``social``, convention v1).
* One ask per post at most, chosen by the episode number, so a feed does not
  read as a billboard: the Nerra Daily email, a sister brand (only where the
  show's pairing lists ``social``), or none. The Nerra Daily post always asks
  for the email: it IS the email's front page.
* Members-only shows, non-English shows and the interview shows (a guest's
  hour carries no promotion, and "voiced with AI" is not true of a guest)
  are never drafted.
* Posting is a separate step (``scripts/post_bluesky.py``) and ships OFF.

Pure: no I/O except :func:`load_inputs`; every builder returns ``""`` / ``{}``
rather than raise.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
EASTERN = ZoneInfo("America/New_York")
NETWORK_BASE_URL = "https://nerranetwork.com"

#: Platform -> (character budget, how a URL counts, utm_source).
#: Bluesky counts graphemes and carries the link in a card, not the text;
#: Mastodon counts any URL as 23; Threads and LinkedIn count it in full.
BLUESKY = "bluesky"
THREADS = "threads"
MASTODON = "mastodon"
LINKEDIN = "linkedin"
PLATFORMS = (BLUESKY, THREADS, MASTODON, LINKEDIN)
LIMITS = {BLUESKY: 300, THREADS: 500, MASTODON: 500, LINKEDIN: 1300}
MASTODON_URL_WEIGHT = 23

#: Hashtags per platform. Bluesky and Threads read few; Mastodon's search
#: runs on them; LinkedIn's feed tolerates three.
HASHTAGS = {BLUESKY: 2, THREADS: 1, MASTODON: 3, LINKEDIN: 3}

#: The day's posting grid, Eastern wall time: after the morning slate is out
#: (Nerra Daily is public at 7:00) and spread so no two land together.
SLOTS_ET = ("07:30", "09:00", "10:30", "12:00", "13:30", "15:00", "16:30", "18:00")

#: Shows never drafted. Interview shows: a guest's hour (no promotion rides
#: on it, as with sponsors) and "voiced with AI" would not be true.
EXCLUDED_SHOWS = frozenset({"age_of_ai", "nerra_voices"})

#: Always on the slate when they published today, in this order, before the
#: audience ranking: the email's own front page, then the flagships.
LEADS = ("nerra_daily", "spacex", "tesla")

#: A post keeps at least this much of its hook (or all of a shorter one);
#: an ask or hashtags that would cut it shorter are dropped first.
MIN_HOOK_CHARS = 110

ASK_EMAIL = "email"
ASK_SISTER = "sister"
ASK_NONE = ""

_WS = re.compile(r"\s+")


@dataclass
class Post:
    """One drafted post for one platform."""

    platform: str
    text: str
    link: str = ""
    link_title: str = ""
    link_description: str = ""
    image_url: str = ""
    image_alt: str = ""
    hashtags: List[str] = field(default_factory=list)
    #: Bluesky only: ``[{"text": shown, "uri": tagged}]``, a short address in
    #: the text that links to the full tagged URL (a link facet).
    facet_links: List[Dict[str, str]] = field(default_factory=list)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "platform": self.platform,
            "text": self.text,
            "chars": weighted_length(self.text, self.platform),
            "link": self.link,
            "link_title": self.link_title,
            "link_description": self.link_description,
            "image_url": self.image_url,
            "image_alt": self.image_alt,
            "hashtags": list(self.hashtags),
            "facet_links": [dict(x) for x in self.facet_links],
        }


# ---------------------------------------------------------------------------
# Lengths
# ---------------------------------------------------------------------------

def graphemes(text: str) -> int:
    """Approximate grapheme count (Bluesky's limit): combining marks and
    zero-width joiners ride on the character before them."""
    n = 0
    prev_zwj = False
    for ch in text or "":
        if ch == "‍":
            prev_zwj = True
            continue
        if prev_zwj or unicodedata.combining(ch) or 0xFE00 <= ord(ch) <= 0xFE0F:
            prev_zwj = False
            continue
        n += 1
    return n


_URL_RE = re.compile(r"https?://\S+")


def weighted_length(text: str, platform: str) -> int:
    """The length the platform's own counter shows."""
    if platform == BLUESKY:
        return graphemes(text)
    if platform == MASTODON:
        stripped = _URL_RE.sub("", text or "")
        return len(stripped) + MASTODON_URL_WEIGHT * len(_URL_RE.findall(text or ""))
    return len(text or "")


def fits(text: str, platform: str) -> bool:
    return weighted_length(text, platform) <= LIMITS[platform]


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------

def load_inputs(root: Path = ROOT) -> Dict[str, Any]:
    """``{"front": personal_front.json, "reach": {slug: score}}``. Missing
    files read as empty: a pack with no input is an empty pack, never a crash."""
    front: Dict[str, Any] = {}
    reach: Dict[str, float] = {}
    try:
        front = json.loads((root / "api" / "personal_front.json").read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("social_pack: personal_front.json unreadable: %s", exc)
    try:
        funnel = json.loads((root / "api" / "funnel.json").read_text(encoding="utf-8"))
        for slug, row in ((funnel.get("stages") or {}).get("reach") or {}).get("by_show", {}).items():
            dl = row.get("podcast_downloads_30d") or 0
            yt = (row.get("by_channel") or {}).get("en", {}).get("views") or 0
            # A download is a listener; an EN view is a glance. Ten to one.
            reach[slug] = float(dl) + float(yt) / 10.0
    except Exception as exc:  # noqa: BLE001
        logger.warning("social_pack: funnel.json unreadable, slate unranked: %s", exc)
    return {"front": front, "reach": reach}


def _is_cyrillic(text: str) -> bool:
    letters = [c for c in text or "" if c.isalpha()]
    if not letters:
        return False
    cyr = sum(1 for c in letters if "Ѐ" <= c <= "ӿ")
    return cyr / len(letters) > 0.3


def eligible(slug: str, show: Dict[str, Any], story: Dict[str, Any]) -> bool:
    if slug in EXCLUDED_SHOWS or show.get("members_only"):
        return False
    if (story.get("lang") or "en")[:2] not in ("", "en"):
        return False
    if story.get("guest"):
        return False
    hook = _clean(story.get("hook"))
    if not hook or _is_cyrillic(hook):
        return False
    if not story.get("post_url") or not story.get("episode_num"):
        return False
    return True


def todays_story(show: Dict[str, Any], day: dt.date) -> Optional[Dict[str, Any]]:
    for story in show.get("stories") or ():
        if str(story.get("date_raw") or "")[:10] == day.isoformat():
            return story
    return None


def slate(front: Dict[str, Any], reach: Dict[str, float], day: dt.date,
          *, size: int = len(SLOTS_ET)) -> List[Dict[str, Any]]:
    """``[{"show", "story", "slot_et", "ask"}, ...]`` for *day*: the leads
    that published, then the rest by audience, one story per show, with at
    most one forced sister-brand turn (see below)."""
    shows = front.get("shows") or {}
    picks: List[tuple] = []
    for slug, show in shows.items():
        story = todays_story(show or {}, day)
        if story is None or not eligible(slug, show or {}, story):
            continue
        lead_rank = LEADS.index(slug) if slug in LEADS else len(LEADS)
        picks.append((lead_rank, -reach.get(slug, 0.0), slug, story))
    picks.sort(key=lambda t: (t[0], t[1], t[2]))
    chosen = picks[:size]
    asks = {slug: resolved_ask(slug, story, day) for _, _, slug, story in chosen}
    forced = ""
    if chosen and ASK_SISTER not in asks.values():
        # One house ad a day: when no story on the slate falls on a
        # sister-brand turn, the last place goes to the biggest show that has
        # a live ``social`` pairing today, and its post carries the ad.
        for cand in picks[size:] + chosen[::-1]:
            if cand[2] in LEADS or not sister_ask(cand[2], cand[3], day):
                continue
            if cand in chosen:
                chosen.remove(cand)
            elif len(chosen) >= size:
                chosen.pop()
            chosen.append(cand)
            forced = cand[2]
            break
    out = []
    for (_, _, slug, story), slot in zip(chosen, SLOTS_ET):
        ask = ASK_SISTER if slug == forced else resolved_ask(slug, story, day)
        out.append({"show": slug, "story": story, "slot_et": slot, "ask": ask})
    return out


def slot_utc(day: dt.date, slot_et: str) -> dt.datetime:
    hh, mm = (int(x) for x in slot_et.split(":"))
    local = dt.datetime.combine(day, dt.time(hh, mm), tzinfo=EASTERN)
    return local.astimezone(dt.timezone.utc)


# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------

def _clean(text: Any) -> str:
    text = re.sub(r"<[^>]+>", "", str(text or ""))
    return _WS.sub(" ", text).strip()


def _absolute(url: str) -> str:
    url = (url or "").strip()
    if not url or url.startswith(("http://", "https://")):
        return url
    return f"{NETWORK_BASE_URL}/{url.lstrip('/')}"


def ask_for(slug: str, episode: int) -> str:
    """Which ask this post carries. Nerra Daily always asks for the email."""
    if slug == "nerra_daily":
        return ASK_EMAIL
    r = int(episode) % 3
    if r == 0:
        return ASK_EMAIL
    if r == 1:
        return ASK_SISTER
    return ASK_NONE


#: The curated show topics (``picker_tags.topics``) as hashtags. Only topics
#: a reader would search under; the rest ("balanced", "narrative") are none.
TOPIC_TAGS = {
    "ai": "AI", "ai infrastructure": "AIInfrastructure", "astronomy": "Astronomy",
    "biotech": "Biotech", "canada": "Canada", "climate": "Climate",
    "economics": "Economics", "energy": "Energy", "engineering": "Engineering",
    "environment": "Environment", "ev": "EV", "health": "Health",
    "history": "History", "investing": "Investing", "longevity": "Longevity",
    "markets": "Markets", "personal finance": "PersonalFinance",
    "politics": "Politics", "prediction markets": "PredictionMarkets",
    "research": "Research", "sailing": "Sailing", "science": "Science",
    "space": "Space", "spacex": "SpaceX", "starlink": "Starlink",
    "starship": "Starship", "stocks": "Stocks", "tesla": "Tesla",
    "world news": "WorldNews", "innovation": "Innovation",
}

#: Entity words the extractor finds that no one searches for.
_WEAK_TAGS = frozenset({
    "news", "tech", "power", "today", "week", "daily", "new", "first", "monday",
    "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "edition", "episode", "update", "report", "imagine", "picture",
})


def _hashtags(story: Dict[str, Any], show: Dict[str, Any], n: int) -> List[str]:
    """Up to *n* hashtags: the hook's named entities that are not its first
    word and not generic, then the show's curated topics. ``[]`` on failure."""
    if n <= 0:
        return []
    hook = re.sub(r"['’]s\b", "", _clean(story.get("hook")))
    first = (re.findall(r"[A-Za-z0-9]+", hook) or [""])[0].lower()
    candidates: List[str] = []
    try:
        from engine.shorts_hashtags import extract_hashtags

        for t in extract_hashtags(hook, max_hashtags=6):
            t = re.sub(r"[^0-9A-Za-z_]", "", str(t))
            if (len(t) >= 3 and not t.isdigit() and t.lower() != first
                    and t.lower() not in _WEAK_TAGS):
                candidates.append(t)
    except Exception as exc:  # noqa: BLE001
        logger.warning("social_pack: hashtags failed (non-fatal): %s", exc)
    topics = [TOPIC_TAGS[t] for t in (show.get("topics") or ()) if t in TOPIC_TAGS]
    # A topic the hook names goes first among the topics.
    topics.sort(key=lambda t: 0 if t.lower() in hook.lower() else 1)
    out: List[str] = []
    for t in candidates[:1] + topics + candidates[1:]:
        if t.lower() not in {x.lower() for x in out}:
            out.append(t)
    return out[:n]


def resolved_ask(slug: str, story: Dict[str, Any], day: dt.date) -> str:
    """:func:`ask_for`, with a sister-brand turn falling to no ask when the
    show has no live ``social`` pairing that day."""
    ask = ask_for(slug, int(story.get("episode_num") or 0))
    if ask == ASK_SISTER and not sister_ask(slug, story, day):
        return ASK_NONE
    return ask


def episode_url(slug: str, story: Dict[str, Any], platform: str) -> str:
    from engine.funnel import PLACEMENT_BODY, episode_link

    return episode_link(_absolute(story.get("post_url")), slug,
                        int(story.get("episode_num") or 0), kind="post",
                        placement=PLACEMENT_BODY, source=platform,
                        medium="social")


def email_ask(slug: str, story: Dict[str, Any], platform: str) -> str:
    """The email ask. Bluesky gets the typed address (its link lives in the
    card, and the typed address is counted as its own landing); the others
    get the tagged signup link."""
    from engine.brand import NERRA_DAILY_SIGNUP_LINE
    from engine.funnel import (PLACEMENT_BODY,
                               nerra_daily_signup_link)

    url = nerra_daily_signup_link(slug, int(story.get("episode_num") or 0),
                                  kind="post", source=platform, medium="social",
                                  placement=PLACEMENT_BODY)
    return f"{NERRA_DAILY_SIGNUP_LINE}: {url}"


def short_address(url: str) -> str:
    """``https://www.superpoolsai.com/nfl-playoff-pools.html?utm…`` ->
    ``superpoolsai.com/nfl-playoff-pools``: what a Bluesky post shows while
    its link facet carries the tagged URL."""
    from urllib.parse import urlparse

    from engine.funnel import (NERRA_DAILY_SIGNUP_PATH, NERRA_DAILY_TYPED_ADDRESS)

    u = urlparse(url)
    host = (u.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = (u.path or "").rstrip("/")
    if host == "nerranetwork.com" and path == "/" + NERRA_DAILY_SIGNUP_PATH:
        return NERRA_DAILY_TYPED_ADDRESS
    if path.endswith(".html"):
        path = path[:-5]
    if path.endswith("/index"):
        path = path[:-6]
    return host + path


def shorten_links(text: str) -> tuple:
    """``(text with each URL shown short, [{"text", "uri"}])`` for Bluesky."""
    links: List[Dict[str, str]] = []

    def _swap(m):
        uri = m.group(0).rstrip(".,;)")
        tail = m.group(0)[len(uri):]
        shown = short_address(uri)
        links.append({"text": shown, "uri": uri})
        return shown + tail

    return _URL_RE.sub(_swap, text or ""), links


def sister_ask(slug: str, story: Dict[str, Any], day: dt.date) -> str:
    from engine.sister_brands import description_line

    return description_line(slug, int(story.get("episode_num") or 0),
                            surface="social", on=day)


def _fit(head: str, tail_parts: Sequence[str], platform: str) -> str:
    """``head`` clipped by whole words so ``head + tail`` fits the platform."""
    from engine.titles import clip_words

    tail = "".join(tail_parts)
    budget = LIMITS[platform] - weighted_length(tail, platform)
    if budget < 40:
        return ""
    if weighted_length(head, platform) <= budget:
        return head + tail
    clipped = clip_words(head, budget)
    while clipped and weighted_length(clipped, platform) > budget:
        clipped = clip_words(clipped, len(clipped) - 1)
    return (clipped + tail) if clipped else ""


def _linkedin(name, ep, hook, deck, more, outlets, link, ask_line, note, tag_line) -> str:
    parts = [f"{name}, episode {ep}", "", hook]
    if deck and deck not in hook:
        parts += ["", deck]
    if more:
        parts += ["", "Also in this episode:"] + [f"• {h}" for h in more]
    if outlets:
        parts += ["", "Sources include " + ", ".join(outlets[:4]) + "."]
    parts += ["", f"Listen or read: {link}"]
    if ask_line:
        parts += ["", ask_line]
    parts += ["", note]
    if tag_line:
        parts += ["", tag_line]
    return "\n".join(parts)


def build_posts(slug: str, show: Dict[str, Any], story: Dict[str, Any], *,
                day: dt.date, ask: Optional[str] = None) -> Dict[str, Post]:
    """One :class:`Post` per platform for one story; ``{}`` on failure.
    The ask the posts carry is :func:`resolved_ask`."""
    try:
        name = _clean(show.get("name") or story.get("show_name") or slug)
        hook = _clean(story.get("hook"))
        deck = _clean(story.get("deck"))
        if "*" in deck or re.match(r"^[A-Z][a-z]+ \d{1,2}, \d{4}", deck):
            deck = ""  # an episode header, not a sentence of the story
        heads = [_clean(h) for h in (story.get("headlines") or ()) if _clean(h)]
        outlets = []
        for s in story.get("sources") or ():
            o = _clean((s or {}).get("outlet"))
            if o and o not in ("x.com", "twitter.com") and o not in outlets:
                outlets.append(o)
        ep = int(story.get("episode_num") or 0)
        image = _clean(story.get("image_url"))
        alt = f"{name}, episode {ep}"

        ask = resolved_ask(slug, story, day) if ask is None else ask
        sister = sister_ask(slug, story, day) if ask == ASK_SISTER else ""

        from engine.brand import SOCIAL_AI_NOTE, SOCIAL_AI_NOTE_NO_SOURCES

        posts: Dict[str, Post] = {}
        for platform in PLATFORMS:
            link = episode_url(slug, story, platform)
            tags = _hashtags(story, show, HASHTAGS[platform])
            tag_line = " ".join(f"#{t}" for t in tags)
            ask_line = ""
            if ask == ASK_EMAIL:
                ask_line = email_ask(slug, story, platform)
            elif ask == ASK_SISTER:
                ask_line = sister
            facet_links: List[Dict[str, str]] = []
            if platform == BLUESKY and ask_line:
                ask_line, facet_links = shorten_links(ask_line)

            if platform == LINKEDIN:
                more = [h for h in heads if h not in hook][:3]
                note = SOCIAL_AI_NOTE if outlets else SOCIAL_AI_NOTE_NO_SOURCES
                text = _linkedin(name, ep, hook, deck, more, outlets, link,
                                 ask_line, note, tag_line)
                while not fits(text, platform) and more:
                    more = more[:-1]
                    text = _linkedin(name, ep, hook, deck, more, outlets, link,
                                     ask_line, note, tag_line)
                if not fits(text, platform):
                    text = ""
            else:
                link_part = [] if platform == BLUESKY else [f"\n\n{link}"]
                ask_part = [f"\n\n{ask_line}"] if ask_line else []
                tag_part = [f"\n\n{tag_line}"] if tag_line else []
                head = f"{name}: {hook}"
                floor = len(name) + 2 + min(len(hook), MIN_HOOK_CHARS)
                text = ""
                # Most to least: everything; no hashtags; no ask. A hook cut
                # below MIN_HOOK_CHARS is not a post, so the extras go first.
                # The ask's tagged URL is long; where only the short address
                # fits, the post shows it bare (it still lands, untagged).
                short_ask = ([f"\n\n{shorten_links(ask_line)[0]}"]
                             if ask_line and platform != BLUESKY else [])
                for tail in (link_part + ask_part + tag_part,
                             link_part + ask_part,
                             link_part + short_ask + tag_part,
                             link_part + short_ask,
                             link_part + tag_part,
                             link_part):
                    if not tail and platform != BLUESKY:
                        continue
                    cand = _fit(head, tail, platform)
                    body = cand[:len(cand) - len("".join(tail))] if cand else ""
                    if cand and len(body.rstrip("…")) >= floor - 1:
                        text = cand
                        break
            if not text:
                continue
            posts[platform] = Post(
                platform=platform, text=text, link=link,
                link_title=f"{name} · Ep {ep}: {hook}"[:300],
                link_description=(deck or hook)[:300],
                image_url=image, image_alt=alt,
                hashtags=[t for t in tags if f"#{t}" in text],
                facet_links=[x for x in facet_links if x["text"] in text],
            )
        return posts
    except Exception as exc:  # noqa: BLE001 — a draft never fails a run
        logger.warning("social_pack: posts for %s failed (non-fatal): %s", slug, exc)
        return {}


# ---------------------------------------------------------------------------
# The pack
# ---------------------------------------------------------------------------

def post_id(day: dt.date, slug: str, episode: int) -> str:
    return f"{day.isoformat()}-{slug}-ep{int(episode):03d}"


def build_pack(day: dt.date, *, root: Path = ROOT,
               inputs: Optional[Dict[str, Any]] = None,
               now: Optional[dt.datetime] = None) -> Dict[str, Any]:
    """The day's pack: ``{"day", "generated_at", "items": [...]}``."""
    inputs = inputs if inputs is not None else load_inputs(root)
    front = inputs.get("front") or {}
    reach = inputs.get("reach") or {}
    now = now or dt.datetime.now(dt.timezone.utc)
    items = []
    for entry in slate(front, reach, day):
        slug, story = entry["show"], entry["story"]
        show = (front.get("shows") or {}).get(slug) or {}
        posts = build_posts(slug, show, story, day=day, ask=entry["ask"])
        if not posts:
            continue
        ep = int(story.get("episode_num") or 0)
        items.append({
            "id": post_id(day, slug, ep),
            "show": slug,
            "show_name": _clean(show.get("name") or slug),
            "episode": ep,
            "slot_et": entry["slot_et"],
            "slot_utc": slot_utc(day, entry["slot_et"]).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "ask": entry["ask"],
            "posts": {p: posts[p].as_dict() for p in PLATFORMS if p in posts},
        })
    return {
        "schema_version": 1,
        "day": day.isoformat(),
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "timezone": "America/New_York",
        "source": "api/personal_front.json",
        "items": items,
    }


CSV_COLUMNS = ("date", "time_et", "platform", "show", "episode", "text", "link", "image_url")


def pack_rows(pack: Dict[str, Any]) -> List[Dict[str, str]]:
    """Flat rows for a scheduler's bulk upload (one per post)."""
    rows = []
    for item in pack.get("items") or ():
        for platform, post in (item.get("posts") or {}).items():
            rows.append({
                "date": pack.get("day", ""),
                "time_et": item.get("slot_et", ""),
                "platform": platform,
                "show": item.get("show", ""),
                "episode": str(item.get("episode", "")),
                "text": post.get("text", ""),
                "link": post.get("link", ""),
                "image_url": post.get("image_url", ""),
            })
    return rows


# ---------------------------------------------------------------------------
# Feeds: one RSS file per platform, for a scheduler that posts from a feed
# ---------------------------------------------------------------------------

#: How many posts a platform's feed keeps (about three days of slates), so a
#: scheduler that polls once a day still sees every item once.
FEED_MAX_ITEMS = 24


def feed_entries(pack: Dict[str, Any], platform: str) -> List[Dict[str, str]]:
    """One feed entry per drafted post of ``platform`` in ``pack``.

    ``title`` is the post's first paragraph (the show and the hook): the
    schedulers that post from a feed publish "title, then link", so the title
    must read whole on its own and never carry a URL. ``text`` is the full
    drafted post for a tool that publishes the description instead.
    """
    out = []
    for item in pack.get("items") or ():
        post = (item.get("posts") or {}).get(platform)
        if not post or not post.get("link"):
            continue
        text = post.get("text", "")
        paragraphs = [x for x in text.split("\n\n") if x.strip()]
        title = _clean(paragraphs[0]) if paragraphs else ""
        if platform == LINKEDIN and len(paragraphs) > 1:
            # LinkedIn's draft opens on a "Show, episode N" heading; a feed
            # title has to carry the hook.
            title = f"{_clean(item.get('show_name') or '')}: {_clean(paragraphs[1])}"
        out.append({
            "guid": f"{item.get('id', '')}-{platform}",
            "title": title,
            "text": text,
            "link": post["link"],
            "published": item.get("slot_utc", ""),
            "image_url": post.get("image_url", ""),
        })
    return out


def merge_feed_entries(new: Sequence[Dict[str, str]],
                       old: Sequence[Dict[str, str]],
                       limit: int = FEED_MAX_ITEMS) -> List[Dict[str, str]]:
    """``new`` over ``old`` by guid, newest first, at most ``limit``.

    A day drafted twice replaces its own entries (same guid) rather than
    listing them twice, and a scheduler never sees a guid change its link.
    """
    by_guid: Dict[str, Dict[str, str]] = {}
    for entry in list(old) + list(new):
        if entry.get("guid"):
            by_guid[entry["guid"]] = dict(entry)
    ordered = sorted(by_guid.values(),
                     key=lambda e: (e.get("published", ""), e.get("guid", "")),
                     reverse=True)
    return ordered[:max(0, int(limit))]


def _rfc822(stamp: str) -> str:
    from email.utils import format_datetime

    try:
        when = dt.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return ""
    return format_datetime(when, usegmt=True)


def feed_xml(platform: str, entries: Sequence[Dict[str, str]]) -> str:
    """RSS 2.0 for one platform's drafted posts (newest first)."""
    from xml.sax.saxutils import escape, quoteattr

    self_url = f"{NETWORK_BASE_URL}/api/social/{platform}.xml"
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
        "<channel>",
        f"<title>Nerra Network: drafted {escape(platform)} posts</title>",
        f"<link>{NETWORK_BASE_URL}/</link>",
        "<description>The day's drafted posts, one per show, for a scheduler "
        "that posts from a feed. Each item's link is tagged for this platform."
        "</description>",
        "<language>en</language>",
        f"<atom:link href={quoteattr(self_url)} rel=\"self\" type=\"application/rss+xml\"/>",
    ]
    for entry in entries:
        lines.append("<item>")
        lines.append(f"<title>{escape(entry.get('title', ''))}</title>")
        lines.append(f"<link>{escape(entry.get('link', ''))}</link>")
        lines.append(f"<guid isPermaLink=\"false\">{escape(entry.get('guid', ''))}</guid>")
        pub = _rfc822(entry.get("published", ""))
        if pub:
            lines.append(f"<pubDate>{pub}</pubDate>")
        lines.append(f"<description>{escape(entry.get('text', ''))}</description>")
        image = entry.get("image_url", "")
        if image:
            kind = "image/webp" if image.endswith(".webp") else (
                "image/png" if image.endswith(".png") else "image/jpeg")
            lines.append(f"<enclosure url={quoteattr(image)} length=\"0\" type=\"{kind}\"/>")
        lines.append("</item>")
    lines += ["</channel>", "</rss>", ""]
    return "\n".join(lines)


def parse_feed(xml_text: str) -> List[Dict[str, str]]:
    """The entries of a feed ``feed_xml`` wrote (empty on anything else)."""
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    out = []
    for node in root.iter("item"):
        def _t(tag: str) -> str:
            el = node.find(tag)
            return (el.text or "") if el is not None else ""
        published = ""
        try:
            published = parsedate_to_datetime(_t("pubDate")).astimezone(
                dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except (TypeError, ValueError):
            pass
        enc = node.find("enclosure")
        out.append({
            "guid": _t("guid"), "title": _t("title"), "text": _t("description"),
            "link": _t("link"), "published": published,
            "image_url": enc.get("url", "") if enc is not None else "",
        })
    return out


def eastern_today(now: Optional[dt.datetime] = None) -> dt.date:
    now = now or dt.datetime.now(dt.timezone.utc)
    return now.astimezone(EASTERN).date()
