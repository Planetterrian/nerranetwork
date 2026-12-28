"""Sister-brand cross-promotion: which show carries which studio product.

Nerra has the studio's reach (16,000+ downloads and ~89,000 YouTube views a
month in Nov 2026); the studio's other products had almost none. This module
is the shared layer that lets a show's audience find the ONE sister product
that fits it, while every product keeps its own marketing channels:

* the pairing and the copy are configuration, ``shows/contracts/sister_brands.yaml``;
* the label that opens every line is ``engine.brand.sister_brand_label``
  (a promotion by the studio, never a sponsor's);
* every link is built by ``engine.funnel.cross_brand_link`` to the studio's
  attribution convention v1 (``<dest>_x_nerra``, medium by surface, the show
  slug as ``utm_content``), so the brand's own analytics and Portfolio
  Mission Control score it under the brand and say which show sent it.

Surfaces: the RSS show notes (``podcast``), the English YouTube long-form
description (``youtube``), the Russian dub's description (``youtube_ru``,
a CHANNEL pairing that covers every dubbed show) and the episode's blog page
(``blog``), and the drafted social posts (``social``, engine/social_pack.py,
Dec 15 2026). A spoken read exists but ships off (``spoken_every: 0``): it
changes the audio, so it waits for a listen (landmine #17).

The iPhone and iPad app (Dec 21 2026) is a sixth surface with its own
shape: it shows one labelled card on its front page and one on a paired
show's page, read from a published file, ``api/house_ads.json``
(:func:`app_house_ads`, written by ``scripts/generate_api.py``). The app
never builds a link: every link in the file is ``cross_brand_link`` with the
convention's ``house_ad`` medium. Members and anyone who bought the app's
remove-promotions option see none (the app decides; the file is public and
names no one).

Nothing here can change an episode already published: notes and video
descriptions are written once at publish, and the blog panel renders only
for episodes dated on or after the pairing's ``from`` date, so the nightly
full blog rebuild leaves older pages byte-identical.

Every public function returns ``""`` / ``{}`` rather than raise: a promotion
must never cost an episode.
"""

from __future__ import annotations

import datetime as _dt
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

logger = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).resolve().parents[1] / "shows" / "contracts" / "sister_brands.yaml"

#: Shows that never carry a sister-brand line. The Age of AI is a guest's
#: hour (no promotion of any kind rides on it, like sponsors); Nerra Daily is
#: assembled from the other shows and inherits nothing from run_show.
EXCLUDED_SHOWS = frozenset({"age_of_ai", "nerra_daily"})

SURFACES = frozenset({"podcast", "youtube", "youtube_ru", "blog", "social"})

#: Each surface's ``utm_medium`` under convention v1.
SURFACE_MEDIUM = {
    "podcast": "show_notes",
    "youtube": "video",
    "youtube_ru": "video",
    "blog": "referral",
    "social": "social",
}

#: The app's ``utm_medium`` (convention v1 lists it; Nerra first uses it here).
APP_MEDIUM = "house_ad"
#: ``utm_content`` for the card on the app's front page.
APP_TODAY_PLACEMENT = "app_today"
APP_FILE_VERSION = 1

DateLike = Union[_dt.date, str, None]


@dataclass(frozen=True)
class Brand:
    id: str
    name: str
    enabled: bool
    url: str
    copy: Dict[str, Dict[str, str]] = field(default_factory=dict)

    @property
    def campaign(self) -> str:
        from engine.funnel import cross_campaign

        return cross_campaign(self.id)


@dataclass(frozen=True)
class Pairing:
    brand: Brand
    from_date: Optional[_dt.date]
    surfaces: frozenset
    until_date: Optional[_dt.date] = None
    url: str = ""
    language: str = ""
    push: str = ""
    placement: str = ""
    copy: Dict[str, Dict[str, str]] = field(default_factory=dict)
    spoken_every: int = 0
    show: str = ""
    channel: str = ""

    @property
    def landing(self) -> str:
        return self.url or self.brand.url

    def copy_for(self, fallback_language: str = "en") -> Tuple[str, Dict[str, str]]:
        """``(language, copy)`` for this pairing: its own language, else the
        show's, else English. ``{}`` when the brand has no copy at all."""
        for lang in (self.language, fallback_language, "en"):
            lang = (lang or "").lower()[:2]
            if not lang:
                continue
            base = self.brand.copy.get(lang) or {}
            own = self.copy.get(lang) or {}
            if base or own:
                return lang, {**base, **own}
        return "en", {}


def _parse_date(value) -> Optional[_dt.date]:
    if value in (None, ""):
        return None
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    try:
        return _dt.date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        logger.warning("sister_brands: unreadable date %r — pairing held off", value)
        return _dt.date.max


def _as_date(value: DateLike) -> Optional[_dt.date]:
    if value in (None, ""):
        return None
    parsed = _parse_date(value)
    return None if parsed == _dt.date.max else parsed


def _surfaces(raw) -> frozenset:
    out = set()
    for s in raw or ():
        s = str(s).strip().lower()
        if s in SURFACES:
            out.add(s)
        else:
            logger.warning("sister_brands: unknown surface %r ignored", s)
    return frozenset(out)


@dataclass(frozen=True)
class _Config:
    brands: Dict[str, Brand]
    shows: Dict[str, Tuple[Pairing, ...]]
    channels: Dict[str, Tuple[Pairing, ...]]
    #: The ``app:`` block: brand ids for the front-page card, the first day
    #: the app shows any card, and whether a show's page carries its pairing.
    app_today: Tuple[str, ...] = ()
    app_from: Optional[_dt.date] = None
    app_show_pages: bool = False
    #: Brands with no card anywhere in the app, whatever their pairings say.
    app_leave_out: frozenset = frozenset()


def load_config(path: Optional[Path] = None) -> _Config:
    """Parse the YAML. Raises on a malformed file (tests call this); the
    public helpers go through :func:`_config`, which never raises."""
    import yaml

    data = yaml.safe_load(Path(path or CONFIG_PATH).read_text(encoding="utf-8")) or {}
    brands: Dict[str, Brand] = {}
    for bid, raw in (data.get("brands") or {}).items():
        raw = raw or {}
        copy = {
            str(lang).lower(): {k: " ".join(str(v).split()) for k, v in (c or {}).items()}
            for lang, c in (raw.get("copy") or {}).items()
        }
        brands[str(bid)] = Brand(
            id=str(bid),
            name=str(raw.get("name") or bid),
            enabled=bool(raw.get("enabled", False)),
            url=str(raw.get("url") or ""),
            copy=copy,
        )

    def _pairing(raw: dict, *, show: str = "", channel: str = "") -> Optional[Pairing]:
        brand = brands.get(str(raw.get("brand") or ""))
        if brand is None:
            logger.warning("sister_brands: pairing names unknown brand %r", raw.get("brand"))
            return None
        try:
            spoken = max(0, int(raw.get("spoken_every") or 0))
        except (TypeError, ValueError):
            spoken = 0
        copy = {
            str(lang).lower(): {k: " ".join(str(v).split()) for k, v in (c or {}).items()}
            for lang, c in (raw.get("copy") or {}).items()
        }
        return Pairing(
            brand=brand,
            from_date=_parse_date(raw.get("from")),
            until_date=_parse_date(raw.get("until")),
            placement=str(raw.get("placement") or ""),
            copy=copy,
            surfaces=_surfaces(raw.get("surfaces")),
            url=str(raw.get("url") or ""),
            language=str(raw.get("language") or ""),
            push=str(raw.get("push") or ""),
            spoken_every=spoken,
            show=show,
            channel=channel,
        )

    shows: Dict[str, List[Pairing]] = {}
    for raw in data.get("pairings") or ():
        slug = str((raw or {}).get("show") or "")
        p = _pairing(raw or {}, show=slug)
        if slug and p:
            shows.setdefault(slug, []).append(p)
    channels: Dict[str, List[Pairing]] = {}
    for raw in data.get("channel_pairings") or ():
        chan = str((raw or {}).get("channel") or "").lower()
        p = _pairing(raw or {}, channel=chan)
        if chan and p:
            channels.setdefault(chan, []).append(p)
    app = data.get("app") or {}
    return _Config(
        brands=brands,
        shows={k: tuple(v) for k, v in shows.items()},
        channels={k: tuple(v) for k, v in channels.items()},
        app_today=tuple(str(b) for b in (app.get("today") or ()) if str(b) in brands),
        app_from=_parse_date(app.get("from")),
        app_show_pages=bool(app.get("show_pages", False)),
        app_leave_out=frozenset(str(b) for b in (app.get("leave_out") or ())),
    )


@lru_cache(maxsize=1)
def _config() -> Optional[_Config]:
    try:
        return load_config()
    except Exception as exc:  # noqa: BLE001 — a promotion never fails a run
        logger.warning("sister_brands: config unreadable, no lines today: %s", exc)
        return None


def _live(p: Pairing, on: Optional[_dt.date], surface: str) -> bool:
    if not p.brand.enabled or not p.brand.campaign or not p.landing:
        return False
    if surface not in p.surfaces:
        return False
    if p.from_date is None or p.from_date == _dt.date.max:
        return False
    # No date means "now" for a publish path; a blog render always has one.
    day = on or _dt.date.today()
    if p.until_date is not None and day > p.until_date:
        return False
    return day >= p.from_date


def pairing_for(show_slug: str, surface: str, *, on: DateLike = None,
                channel: str = "") -> Optional[Pairing]:
    """The live pairing for one show (or one channel) on one surface.

    At most ONE brand per surface per episode: a description is not a
    billboard, and the first live pairing in file order wins.
    """
    if show_slug in EXCLUDED_SHOWS:
        return None
    cfg = _config()
    if cfg is None:
        return None
    day = _as_date(on)
    pool = cfg.channels.get(channel.lower(), ()) if channel else cfg.shows.get(show_slug, ())
    for p in pool:
        if _live(p, day, surface):
            return p
    return None


def _link(p: Pairing, show_slug: str, episode: int, surface: str) -> str:
    """Convention v1 link. *episode* is not tagged: the convention carries
    no per-episode field, and the brand's report reads show and surface."""
    from engine.funnel import cross_brand_link

    return cross_brand_link(p.landing, p.brand.id,
                            medium=SURFACE_MEDIUM[surface],
                            placement=p.placement or show_slug, push=p.push)


def description_line(
    show_slug: str,
    episode: int,
    *,
    surface: str,
    on: DateLike = None,
    language: str = "en",
    markdown: bool = False,
    channel: str = "",
) -> str:
    """One labelled line for a description, or ``""``.

    ``markdown=True`` (the RSS notes, rendered to anchors by the publisher)
    links the brand's name; plain text (YouTube) ends on the bare URL.
    """
    try:
        p = pairing_for(show_slug, surface, on=on, channel=channel)
        if p is None:
            return ""
        lang, copy = p.copy_for(language)
        line = (copy.get("line") or "").strip()
        url = _link(p, show_slug, episode, surface)
        if not line or not url:
            return ""
        from engine.brand import sister_brand_label

        label = sister_brand_label(lang)
        if markdown:
            name = p.brand.name
            if line.startswith(name):
                body = f"[{name}]({url}){line[len(name):]}"
            else:
                body = f"{line} [{name}]({url})"
            return f"🧩 {label}: {body}"
        return f"🧩 {label}: {line} {url}"
    except Exception as exc:  # noqa: BLE001
        logger.warning("sister_brands: description line failed (non-fatal): %s", exc)
        return ""


def blog_panel(show_slug: str, episode: int, *, on: DateLike,
               language: str = "en") -> dict:
    """The blog post's panel, or ``{}``. *on* is the EPISODE's date, never
    the build date, so the nightly rebuild leaves older pages unchanged."""
    try:
        if _as_date(on) is None:
            return {}
        p = pairing_for(show_slug, "blog", on=on)
        if p is None:
            return {}
        lang, copy = p.copy_for(language)
        blurb = (copy.get("blurb") or copy.get("line") or "").strip()
        url = _link(p, show_slug, episode, "blog")
        if not blurb or not url:
            return {}
        from engine.brand import sister_brand_label

        return {
            "heading": sister_brand_label(lang, heading=True),
            "name": p.brand.name,
            "blurb": blurb,
            "button": (copy.get("button") or p.brand.name).strip(),
            "href": url,
            "brand": p.brand.id,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("sister_brands: blog panel failed (non-fatal): %s", exc)
        return {}


def spoken_read(show_slug: str, episode: int, *, on: DateLike = None,
                language: str = "en") -> str:
    """The spoken read for this episode's closing, or ``""``.

    Off unless the pairing sets ``spoken_every`` > 0, and then only on every
    Nth episode, so a listener hears it occasionally, never as boilerplate.
    """
    try:
        if show_slug in EXCLUDED_SHOWS:
            return ""
        cfg = _config()
        if cfg is None:
            return ""
        day = _as_date(on) or _dt.date.today()
        for p in cfg.shows.get(show_slug, ()):
            if not p.brand.enabled or p.spoken_every <= 0:
                continue
            if p.from_date is None or p.from_date == _dt.date.max or day < p.from_date:
                continue
            if p.until_date is not None and day > p.until_date:
                continue
            if int(episode) % p.spoken_every != 0:
                continue
            _lang, copy = p.copy_for(language)
            text = (copy.get("spoken") or "").strip()
            if text:
                return text
        return ""
    except Exception as exc:  # noqa: BLE001
        logger.warning("sister_brands: spoken read failed (non-fatal): %s", exc)
        return ""


def app_house_ads(*, on: DateLike = None) -> dict:
    """The app's promotions file (``api/house_ads.json``), or ``{}``.

    One entry per distinct message. An entry with ``links.today`` may be the
    front-page card; an entry lists the shows whose page may carry it in
    ``shows``, each with its own link. The app shows an entry only between
    its ``from`` and ``until`` dates, so the file changes when the
    configuration does, not every day: entries already past ``until`` on
    *on* (default today) are the only ones left out.

    No timestamp on purpose (a guard that reads today's committed data must
    tolerate today): the same configuration writes the same bytes.
    """
    try:
        cfg = _config()
        if cfg is None or cfg.app_from is None or cfg.app_from == _dt.date.max:
            return {}
        from engine.brand import (
            APP_AD_FREE_NOTE,
            SISTER_BRAND_HEADING,
            SISTER_BRAND_LABEL,
        )
        from engine.funnel import cross_brand_link

        day = _as_date(on) or _dt.date.today()
        entries: Dict[tuple, dict] = {}
        order: List[tuple] = []

        def _entry(brand: Brand, landing: str, push: str, lang: str,
                   copy: Dict[str, str], start: Optional[_dt.date],
                   until: Optional[_dt.date]) -> Optional[dict]:
            line = (copy.get("line") or "").strip()
            if not brand.enabled or not brand.campaign or not landing or not line:
                return None
            if brand.id in cfg.app_leave_out:
                return None
            if start is None or start == _dt.date.max:
                return None
            if until is not None and (until == _dt.date.max or day > until):
                return None
            # The app never shows a card before its own first day.
            start = max(start, cfg.app_from)
            key = (brand.id, landing, push, lang, line, start, until)
            if key not in entries:
                entries[key] = {
                    "id": "",
                    "brand": brand.id,
                    "name": brand.name,
                    "language": lang,
                    "line": line,
                    "blurb": (copy.get("blurb") or line).strip(),
                    "button": (copy.get("button") or brand.name).strip(),
                    "from": start.isoformat(),
                    "until": until.isoformat() if until else None,
                    "shows": [],
                    "links": {},
                    "_landing": landing, "_push": push,
                }
                order.append(key)
            return entries[key]

        for bid in cfg.app_today:
            brand = cfg.brands[bid]
            copy = brand.copy.get("en") or {}
            e = _entry(brand, brand.url, "", "en", copy, cfg.app_from, None)
            if e is None:
                continue
            url = cross_brand_link(brand.url, brand.id, medium=APP_MEDIUM,
                                   placement=APP_TODAY_PLACEMENT)
            if url:
                e["links"]["today"] = url

        if cfg.app_show_pages:
            for slug in sorted(cfg.shows):
                if slug in EXCLUDED_SHOWS:
                    continue
                for p in cfg.shows[slug]:
                    # A show's page carries what its notes carry.
                    if "podcast" not in p.surfaces:
                        continue
                    lang, copy = p.copy_for("en")
                    e = _entry(p.brand, p.landing, p.push, lang, copy,
                               p.from_date, p.until_date)
                    if e is None or slug in e["links"]:
                        continue
                    url = cross_brand_link(p.landing, p.brand.id, medium=APP_MEDIUM,
                                           placement=p.placement or slug, push=p.push)
                    if url:
                        e["shows"].append(slug)
                        e["links"][slug] = url

        ads: List[dict] = []
        seen_ids: Dict[str, int] = {}
        for key in order:
            e = entries[key]
            if not e["links"]:
                continue
            base = "-".join(x for x in (e["brand"], e.pop("_push"),
                                        e["language"] if e["language"] != "en" else "") if x)
            e.pop("_landing")
            seen_ids[base] = seen_ids.get(base, 0) + 1
            e["id"] = base if seen_ids[base] == 1 else f"{base}-{seen_ids[base]}"
            ads.append(e)
        return {
            "version": APP_FILE_VERSION,
            "label": dict(SISTER_BRAND_LABEL),
            "heading": dict(SISTER_BRAND_HEADING),
            "ad_free_note": dict(APP_AD_FREE_NOTE),
            "ads": ads,
        }
    except Exception as exc:  # noqa: BLE001 — a promotion never fails a build
        logger.warning("sister_brands: app file failed (non-fatal): %s", exc)
        return {}
