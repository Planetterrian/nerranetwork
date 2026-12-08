"""Sponsor and affiliate messages: the slot a booked sponsor fills.

The sponsorship kit (``sponsor.html``, ``engine.brand.SPONSOR_PACKAGES``)
sells placements, and ``engine.brand.SPONSOR_POLICY_RULES`` promises how a
sponsored message behaves. Until this module the pipeline had nowhere to put
one. It is the sister of ``engine.sister_brands`` (the studio's own
promotions) and runs ALONGSIDE it, never instead of it: an episode can carry
one sponsor line and one sister-brand line, each labelled as what it is.

* Bookings are configuration, ``shows/contracts/sponsors.yaml``: a sponsor
  (name, kind, landing URL, copy) and dated bookings that name the shows and
  surfaces it appears on. The file ships with no sponsor: nothing changes
  until one is booked.
* The label is never the booking's: every line, panel and read opens with
  ``engine.brand.sponsor_label`` for its kind (``sponsor``, or ``affiliate``,
  which also says Nerra earns a commission).
* Every link is ``engine.funnel.sponsor_link``: attribution convention v1
  with the sponsor's id in the destination slot (``<id>_x_nerra``), medium
  by surface, the show slug as ``utm_content``.

Surfaces: ``podcast`` (RSS show notes), ``youtube`` (English long-form
description), ``blog`` (the episode page) and ``spoken`` (a verbatim read
placed after the episode's closing and before the AI disclosure: its own
slot, never inside a story). A spoken read changes the audio, so a booking
turns it on only after a rehearsal listen (landmine #17).

Policy the loader enforces (SPONSOR_POLICY_RULES and the kit's terms):

* never on The Age of AI or Nerra Daily (an interview is never sold; the
  edition is built from other shows), never on a members-only show (only
  free shows are for sale);
* at most one sponsor per surface per episode (the first live booking in
  file order wins);
* a booking needs a ``from`` date; nothing dated before it changes, and the
  blog panel is keyed by the EPISODE's date, so the nightly rebuild leaves
  older pages byte-identical.

Every public function returns ``""`` / ``{}`` rather than raise: a sponsor
line must never cost an episode.
"""

from __future__ import annotations

import datetime as _dt
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "shows" / "contracts" / "sponsors.yaml"

#: Never carry a sponsor (SPONSOR_POLICY_RULES "Never on an interview").
EXCLUDED_SHOWS = frozenset({"age_of_ai", "nerra_daily"})

SURFACES = frozenset({"podcast", "youtube", "blog", "spoken"})

#: Each text surface's ``utm_medium`` under convention v1. The spoken read
#: points listeners at the show notes, so it has no link of its own.
SURFACE_MEDIUM = {
    "podcast": "show_notes",
    "youtube": "video",
    "blog": "referral",
}

DateLike = Union[_dt.date, str, None]


@dataclass(frozen=True)
class Sponsor:
    id: str
    name: str
    kind: str
    enabled: bool
    url: str
    copy: Dict[str, Dict[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class Booking:
    sponsor: Sponsor
    show: str
    from_date: _dt.date
    surfaces: frozenset
    until_date: Optional[_dt.date] = None
    url: str = ""
    push: str = ""
    placement: str = ""
    copy: Dict[str, Dict[str, str]] = field(default_factory=dict)

    @property
    def landing(self) -> str:
        return self.url or self.sponsor.url

    def copy_for(self, language: str = "en") -> Tuple[str, Dict[str, str]]:
        """``(language, copy)``: the show's language, else English. A sponsor
        writes its own copy, so there is no translation fallback beyond that."""
        for lang in ((language or "").lower()[:2], "en"):
            if not lang:
                continue
            base = self.sponsor.copy.get(lang) or {}
            own = self.copy.get(lang) or {}
            if base or own:
                return lang, {**base, **own}
        return "en", {}


class SponsorConfigError(ValueError):
    """A booking the policy refuses. Raised by :func:`load_config` (tests
    and the validator); the run path logs it and places nothing."""


def _date(value, what: str) -> Optional[_dt.date]:
    if value in (None, ""):
        return None
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    try:
        return _dt.date.fromisoformat(str(value).strip()[:10])
    except ValueError as exc:
        raise SponsorConfigError(f"{what}: unreadable date {value!r}") from exc


def _clean_copy(raw) -> Dict[str, Dict[str, str]]:
    return {
        str(lang).lower(): {str(k): " ".join(str(v).split()) for k, v in (c or {}).items()}
        for lang, c in (raw or {}).items()
    }


@lru_cache(maxsize=64)
def _members_only(show: str) -> bool:
    """True unless ``shows/<show>.yaml`` is ``access.mode: public`` (a
    ``public_weekly`` show is members-first, so it is not for sale). An unreadable file counts as members-only: we never guess a show is
    for sale."""
    try:
        import yaml

        data = yaml.safe_load((ROOT / "shows" / f"{show}.yaml").read_text(encoding="utf-8")) or {}
        mode = str(((data.get("access") or {}).get("mode")) or "public").strip()
        return mode != "public"
    except Exception:  # noqa: BLE001
        return True


def show_exists(show: str) -> bool:
    return (ROOT / "shows" / f"{show}.yaml").is_file()


@dataclass(frozen=True)
class _Config:
    sponsors: Dict[str, Sponsor]
    bookings: Dict[str, Tuple[Booking, ...]]


def load_config(path: Optional[Path] = None) -> _Config:
    """Parse and validate the YAML. Raises :class:`SponsorConfigError` on
    any booking the policy refuses, so a bad booking fails CI rather than
    shipping a half-labelled line."""
    import yaml

    from engine.brand import SPONSOR_KINDS
    from engine.funnel import sponsor_id_ok

    data = yaml.safe_load(Path(path or CONFIG_PATH).read_text(encoding="utf-8")) or {}
    sponsors: Dict[str, Sponsor] = {}
    for sid, raw in (data.get("sponsors") or {}).items():
        sid = str(sid)
        raw = raw or {}
        if not sponsor_id_ok(sid):
            raise SponsorConfigError(
                f"sponsor id {sid!r}: use [a-z0-9] only, and never a studio brand prefix")
        kind = str(raw.get("kind") or "").strip().lower()
        if kind not in SPONSOR_KINDS:
            raise SponsorConfigError(f"sponsor {sid}: kind must be one of {SPONSOR_KINDS}")
        url = str(raw.get("url") or "").strip()
        if not url.startswith("https://"):
            raise SponsorConfigError(f"sponsor {sid}: url must be an https:// address")
        sponsors[sid] = Sponsor(
            id=sid,
            name=" ".join(str(raw.get("name") or "").split()),
            kind=kind,
            enabled=bool(raw.get("enabled", False)),
            url=url,
            copy=_clean_copy(raw.get("copy")),
        )
        if not sponsors[sid].name:
            raise SponsorConfigError(f"sponsor {sid}: name is required")

    bookings: Dict[str, List[Booking]] = {}
    for i, raw in enumerate(data.get("bookings") or ()):
        raw = raw or {}
        what = f"booking #{i + 1}"
        sponsor = sponsors.get(str(raw.get("sponsor") or ""))
        if sponsor is None:
            raise SponsorConfigError(f"{what}: unknown sponsor {raw.get('sponsor')!r}")
        start = _date(raw.get("from"), what)
        if start is None:
            raise SponsorConfigError(f"{what}: a booking needs a 'from' date")
        end = _date(raw.get("until"), what)
        if end is not None and end < start:
            raise SponsorConfigError(f"{what}: 'until' is before 'from'")
        surfaces = set()
        for s in raw.get("surfaces") or ():
            s = str(s).strip().lower()
            if s not in SURFACES:
                raise SponsorConfigError(f"{what}: unknown surface {s!r}")
            surfaces.add(s)
        if not surfaces:
            raise SponsorConfigError(f"{what}: list at least one surface")
        shows = raw.get("shows") or ([raw["show"]] if raw.get("show") else [])
        if not shows:
            raise SponsorConfigError(f"{what}: name the show(s)")
        for show in shows:
            show = str(show)
            if show in EXCLUDED_SHOWS:
                raise SponsorConfigError(f"{what}: {show} never carries a sponsor")
            if not show_exists(show):
                raise SponsorConfigError(f"{what}: no show {show!r}")
            if _members_only(show):
                raise SponsorConfigError(
                    f"{what}: {show} is members-only; only free shows are for sale")
            bookings.setdefault(show, []).append(Booking(
                sponsor=sponsor,
                show=show,
                from_date=start,
                until_date=end,
                surfaces=frozenset(surfaces),
                url=str(raw.get("url") or "").strip(),
                push=str(raw.get("push") or ""),
                placement=str(raw.get("placement") or ""),
                copy=_clean_copy(raw.get("copy")),
            ))
    return _Config(sponsors=sponsors,
                   bookings={k: tuple(v) for k, v in bookings.items()})


@lru_cache(maxsize=1)
def _config() -> Optional[_Config]:
    try:
        return load_config()
    except Exception as exc:  # noqa: BLE001 — a sponsor never fails a run
        logger.warning("sponsors: config refused, no sponsor lines today: %s", exc)
        return None


def _as_date(value: DateLike) -> Optional[_dt.date]:
    try:
        return _date(value, "on")
    except SponsorConfigError:
        return None


def booking_for(show_slug: str, surface: str, *, on: DateLike = None) -> Optional[Booking]:
    """The live booking for one show on one surface, or ``None``.

    *on* is the episode's date ("today" for a publish path). At most one
    sponsor per surface per episode: the first live booking in file order.
    """
    if show_slug in EXCLUDED_SHOWS or surface not in SURFACES:
        return None
    cfg = _config()
    if cfg is None:
        return None
    day = _as_date(on) or _dt.date.today()
    for b in cfg.bookings.get(show_slug, ()):
        if not b.sponsor.enabled or surface not in b.surfaces or not b.landing:
            continue
        if day < b.from_date:
            continue
        if b.until_date is not None and day > b.until_date:
            continue
        return b
    return None


def _link(b: Booking, show_slug: str, surface: str) -> str:
    from engine.funnel import sponsor_link

    return sponsor_link(b.landing, b.sponsor.id, medium=SURFACE_MEDIUM[surface],
                        placement=b.placement or show_slug, push=b.push)


def description_line(show_slug: str, episode: int, *, surface: str,
                     on: DateLike = None, language: str = "en",
                     markdown: bool = False) -> str:
    """One labelled line for the show notes (``podcast``, markdown) or the
    YouTube description (``youtube``, plain text ending on the URL), or ``""``."""
    try:
        if surface not in ("podcast", "youtube"):
            return ""
        b = booking_for(show_slug, surface, on=on)
        if b is None:
            return ""
        lang, copy = b.copy_for(language)
        line = (copy.get("line") or "").strip()
        url = _link(b, show_slug, surface)
        if not line or not url:
            return ""
        from engine.brand import sponsor_label

        label = sponsor_label(b.sponsor.kind, lang)
        if markdown:
            name = b.sponsor.name
            if line.startswith(name):
                body = f"[{name}]({url}){line[len(name):]}"
            else:
                body = f"{line} [{name}]({url})"
            return f"📣 {label}: {body}"
        return f"📣 {label}: {line} {url}"
    except Exception as exc:  # noqa: BLE001
        logger.warning("sponsors: description line failed (non-fatal): %s", exc)
        return ""


def blog_panel(show_slug: str, episode: int, *, on: DateLike,
               language: str = "en") -> dict:
    """The blog post's sponsor panel, or ``{}``. *on* is the EPISODE's date,
    never the build date."""
    try:
        if _as_date(on) is None:
            return {}
        b = booking_for(show_slug, "blog", on=on)
        if b is None:
            return {}
        lang, copy = b.copy_for(language)
        blurb = (copy.get("blurb") or copy.get("line") or "").strip()
        url = _link(b, show_slug, "blog")
        if not blurb or not url:
            return {}
        from engine.brand import sponsor_label

        return {
            "heading": sponsor_label(b.sponsor.kind, lang, table="heading"),
            "note": sponsor_label(b.sponsor.kind, lang, table="note"),
            "name": b.sponsor.name,
            "blurb": blurb,
            "button": (copy.get("button") or b.sponsor.name).strip(),
            "href": url,
            "sponsor": b.sponsor.id,
            "kind": b.sponsor.kind,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("sponsors: blog panel failed (non-fatal): %s", exc)
        return {}


def spoken_read(show_slug: str, episode: int, *, on: DateLike = None,
                language: str = "en") -> str:
    """The verbatim spoken read, label first, or ``""``.

    Placed by run_show after the closing and before the AI disclosure. It
    is written for the ear in the booking (``copy.<lang>.spoken``: "dot
    com", not ".com") and is not passed through the model, so a sponsor's
    claims are never rewritten into the show's voice.
    """
    try:
        b = booking_for(show_slug, "spoken", on=on)
        if b is None:
            return ""
        lang, copy = b.copy_for(language)
        text = (copy.get("spoken") or "").strip()
        if not text:
            return ""
        from engine.brand import sponsor_label

        label = sponsor_label(b.sponsor.kind, lang, table="spoken").format(name=b.sponsor.name)
        return f"{label} {text}"
    except Exception as exc:  # noqa: BLE001
        logger.warning("sponsors: spoken read failed (non-fatal): %s", exc)
        return ""
