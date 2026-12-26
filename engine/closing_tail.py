"""One ask after the last story (Dec 1 2026, Patrick's pick 10a).

Every English show spent 50 to 64 seconds after its last story on asks: the
show's own closing (a rating or review ask, "share it", "subscribe", "find us
on X"), the every-other-day platform ask, the YouTube call-out, a sibling-show
plug, a website-surface plug and the AI disclosure. A listener who has heard
the stories has no reason to stay for a minute of that, and the long-form
video loses its viewers there too.

The closing is now the show's own sign-off with every ask sentence removed,
plus ONE ask that rotates by date across three kinds (follow or rate the
show, a sibling show, a network surface such as the Nerra Daily email),
then the disclosure the runner appends. About twenty seconds in all.

Owner rules:

* The rotation is date-deterministic and offset per show, so two shows on
  the same day usually ask for different things.
* A sentence that carries a figure (Tesla's closing price line) is never an
  ask and is never removed.
* SpaceX's CMO-approved Ask A end sting is that show's one ask, unless
  Patrick switches on a sister-brand read for it.
* Russian closings, a dialogue closing and any show outside the English
  promo roster keep the old tail: :func:`one_ask_closing` returns ``None``.
* A sister-brand read (``engine.sister_brands.spoken_read``, off unless a
  pairing sets ``spoken_every``) takes the ask's place on its episode, never
  a second ask beside it.
* ``CLOSING_ONE_ASK = False`` restores the old tail everywhere.

Changes shipped audio on every English show (landmine #17).
"""

from __future__ import annotations

import datetime as _dt
import re
from typing import Optional

CLOSING_ONE_ASK = True

#: A sentence of a closing that asks the listener to do something or that
#: only exists to support such an ask. Matched per sentence.
ASK_SENTENCE_RE = re.compile(
    r"\b(?:rating|review|subscribe|follow (?:it|us|the show|this show)|"
    r"share (?:it|this)|send (?:it|this)|pass (?:it|them) on|find us on|on X at|"
    r"youtube|resources page|nerranetwork|nerra network|sister show|"
    r"no pressure|show notes|newsletter|email)\b",
    re.IGNORECASE,
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(])")
_HOST_PREFIX_RE = re.compile(r"^\s*([A-Za-z][A-Za-z ]{0,20}):\s+")
_FIGURE_RE = re.compile(r"\d|\b(?:dollars?|percent|cents)\b", re.IGNORECASE)

ASK_KINDS = ("platform", "sibling", "surface")


def strip_asks(closing: str) -> str:
    """The closing without its ask sentences; the host prefix is kept."""
    text = (closing or "").strip()
    m = _HOST_PREFIX_RE.match(text)
    prefix = m.group(0) if m else ""
    body = text[len(prefix):]
    kept = [
        s for s in _SENTENCE_SPLIT_RE.split(body)
        if s.strip() and (_FIGURE_RE.search(s) or not ASK_SENTENCE_RE.search(s))
    ]
    return (prefix + " ".join(kept)).strip()


def ask_kind_for(show_slug: str, date: _dt.date) -> str:
    from engine.network_promo import ENGLISH_ORDER

    offset = ENGLISH_ORDER.index(show_slug) if show_slug in ENGLISH_ORDER else 0
    return ASK_KINDS[(date.toordinal() + offset) % len(ASK_KINDS)]


def the_ask(show_slug: str, date: _dt.date) -> str:
    """The one ask sentence for this show on this date ("" when none fits)."""
    from engine.intros import _PLATFORM_ASKS, platform_ask_for
    from engine.network_promo import (
        ENGLISH_SHOWS, pick_featured_show, pick_featured_surface,
    )

    def platform() -> str:
        ask = platform_ask_for(show_slug, date)
        if ask:
            return ask
        try:  # an off day for the every-other-day ask: same pool, still one
            from engine.access import mode_for_slug
            if mode_for_slug(show_slug) == "members_only":
                return ""
        except Exception:  # noqa: BLE001
            pass
        return _PLATFORM_ASKS[(date.toordinal() // 2) % len(_PLATFORM_ASKS)]

    def sibling() -> str:
        featured = pick_featured_show(show_slug, date)
        if not featured:
            return ""
        meta = ENGLISH_SHOWS[featured]
        return (f"If you want another show, try {meta['spoken_name']} — "
                f"{meta['tagline']}, free at nerranetwork.com.")

    def surface() -> str:
        s = pick_featured_surface(show_slug, date)
        return (s or {}).get("spoken", "") or ""

    order = {"platform": (platform, sibling, surface),
             "sibling": (sibling, surface, platform),
             "surface": (surface, platform, sibling)}[ask_kind_for(show_slug, date)]
    for pick in order:
        ask = pick()
        if ask:
            return ask
    return ""


def one_ask_closing(closing: str, show_slug: str, date: _dt.date,
                    read: str = "") -> Optional[str]:
    """The compact closing, or ``None`` when this show keeps the old tail.

    *read* is a sister-brand read due on this episode: it is the one ask.
    """
    if not CLOSING_ONE_ASK:
        return None
    from engine.intros import _RUSSIAN_CLOSING_SHOWS
    from engine.network_promo import ENGLISH_SHOWS

    text = (closing or "").strip()
    if (not text or show_slug not in ENGLISH_SHOWS
            or show_slug in _RUSSIAN_CLOSING_SHOWS or "\n" in text):
        return None
    base = strip_asks(text)
    if (read or "").strip():
        ask = read.strip()
    elif show_slug == "spacex":
        from engine.intros import SPACEX_ASK_A_END_STING
        ask = SPACEX_ASK_A_END_STING
    else:
        ask = the_ask(show_slug, date)
    return f"{base} {ask}".strip() if ask else base
