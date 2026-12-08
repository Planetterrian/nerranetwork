"""Release timing for an East-coast morning (Oct 17 2026, operator-directed).

The shows now finish between about 4:00 and 6:10 AM New York time (Vancouver
at 8:15 ET, 5:15 Pacific), and Nerra Daily goes out at 7:00 AM ET. What a
show RELEASES after its audio — the YouTube hook Short, the long-form, the X
post and the newsletter — is timed here, in one place, so the network's day
reads as a schedule instead of a burst at 5 AM:

- **YouTube hook Short** at 7:00 ET + 15 min x the show's rank among the
  YouTube-enabled shows on its channel (7:00, 7:15, 7:30 ...). Vancouver is a
  local show and gets its own local morning instead: 7:00 Pacific.
- **YouTube long-form** in the hook Short's slot (Oct 24 2026, operator-
  directed; this replaced the Oct 17 noon / 18:00 ET waves). 97% of a
  Short's views arrive by day 3, most in its first hours, and the waves kept
  the long private through that whole window, so the Short could point only
  at the website. In the same slot the Short links the live long-form and
  its "Full episode" comment posts with it.
- **X**: Nerra Daily holds 7:00 ET; the shows prefer 7:30 ET onward, every
  30 min in rank order, inside the 7:00 AM - 10:00 PM ET posting window
  (engine/x_queue.py owns the grid and the "slot taken" fallback).
- **Newsletter**: a show's episode newsletter is scheduled for 7:00 ET when
  the run finishes before then on the same ET date; Vancouver's for 6:00
  Pacific. Otherwise it sends now. Weekly newsletters are not timed here.

Contract: every function is pure (no I/O, no clock — the caller passes
*now*), works in the ET (or Pacific) WALL CLOCK through ``zoneinfo`` so the
times hold across a daylight-saving change, and returns an aware UTC
datetime, or ``None`` when the slot has already passed for that day (or is
closer than the surface's minimum lead). ``None`` means "publish now" —
every caller treats any failure the same way, so a scheduling problem can
never cost an upload or a send.

What each surface is for (Nov 3 2026, written once so no review re-aims the
Short). **EN**: the hook Short is the trailer for a subscriber-fed long-form
channel; it is scored on ``short_subs_per_1k_views_14d_en`` and
``long_d3_median_en_7d`` (the long-form's views at a fixed age), never on
site sessions — the site is not a funnel stage for video. **RU / FR**: the
Shorts feed is the product; each channel is scored on
``short_reach_d3_median_<ch>_7d`` (``short_reach_d3_median_ru_7d``,
``short_reach_d3_median_fr_7d``) and the only ask is the YouTube subscribe.
The same paragraph is in ``docs/youtube_feedback_loop.md`` and
``docs/funnel.md``; a Short experiment carries its channel's job metric or it
is not an experiment.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from typing import Iterable, List, Optional
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
# Dec 8 2026: Vancouver's own clock, never California's. B.C. stays on
# UTC-7 all year from Nov 1 2026, so in winter America/Los_Angeles is an
# hour behind Vancouver: the "7:00 Pacific" Short went public at 8:00 and the
# "6:00 Pacific" newsletter at 7:00 Vancouver time.
PACIFIC = ZoneInfo("America/Vancouver")
UTC = dt.timezone.utc

# News and markets first: the listener deciding what to hear at 7 AM wants
# the day's world picture and the market-moving shows before the evergreen
# ones. The weeklies follow the dailies (they run one weekday each, so their
# slots are usually empty), Привет, Русский! is a lesson show, and Vancouver
# is last because it runs last (8:15 ET) and is timed to its own local
# morning anyway. A show missing from the tuple goes last.
RELEASE_ORDER = (
    "omni_view_world", "spacex", "tesla", "mag7", "modern_investing",
    "omni_view", "prediction_markets", "models_agents", "ai_chips",
    "fascinating_frontiers", "planetterrian", "models_agents_beginners",
    "unintended_consequences", "first_principles",
    "env_intel", "finansy_prosto", "dp_pod", "offshore_north", "longevity",
    "peptides", "collingwood",
    "privet_russian", "vancouver",
)

NERRA_DAILY_SLUG = "nerra_daily"

# Local shows released on their own city's morning, not New York's.
LOCAL_SHORT_SLOTS = {"vancouver": (PACIFIC, dt.time(7, 0))}
LOCAL_NEWSLETTER_SLOTS = {"vancouver": (PACIFIC, dt.time(6, 0))}

SHORT_FIRST = dt.time(7, 0)
SHORT_SPACING = dt.timedelta(minutes=15)
# The long-form goes public this long after the hook Short. Zero on purpose:
# a long-form scheduled even a minute later is still private when the Short
# goes public, and the Short then links the website instead of the episode
# (run_show ``_long_hidden_from``).
LONG_AFTER_SHORT = dt.timedelta(0)
X_EDITION_SLOT = dt.time(7, 0)
X_FIRST_SHOW = dt.time(7, 30)
X_SPACING = dt.timedelta(minutes=30)
X_WINDOW_START = dt.time(7, 0)
X_WINDOW_END = dt.time(22, 0)
NEWSLETTER_SLOT = dt.time(7, 0)

# A slot closer than this is treated as passed. YouTube validates
# ``publishAt`` when the insert starts and a long-form upload takes
# minutes, so a slot two minutes out would be in the past by the time the
# video exists; Buttondown only needs a future ``publish_date``.
YOUTUBE_MIN_LEAD = dt.timedelta(minutes=15)
X_MIN_LEAD = dt.timedelta(minutes=5)
NEWSLETTER_MIN_LEAD = dt.timedelta(minutes=2)


# ------------------------------------------------------------------ helpers --
def _aware(now: dt.datetime) -> dt.datetime:
    return now if now.tzinfo is not None else now.replace(tzinfo=UTC)


def _at(day: dt.date, wall: dt.time, tz: ZoneInfo, plus: dt.timedelta = dt.timedelta()) -> dt.datetime:
    """*wall* on *day* in *tz*, plus an offset counted on the wall clock."""
    naive = dt.datetime.combine(day, wall) + plus
    return naive.replace(tzinfo=tz)


def _future(slot: dt.datetime, now: dt.datetime, lead: dt.timedelta) -> Optional[dt.datetime]:
    return slot.astimezone(UTC) if slot >= _aware(now) + lead else None


def ranked(peers: Optional[Iterable[str]] = None, *, include: str = "") -> List[str]:
    """The release order restricted to *peers* (plus *include*).

    ``None`` ranks against the whole :data:`RELEASE_ORDER`. Shows missing from
    the tuple follow it, alphabetically, so two of them never share a rank.
    """
    pool = set(RELEASE_ORDER if peers is None else peers)
    if include:
        pool.add(include)
    known = [s for s in RELEASE_ORDER if s in pool]
    return known + sorted(pool - set(RELEASE_ORDER))


def release_rank(slug: str, peers: Optional[Iterable[str]] = None) -> int:
    """0-based place of *slug* in the release order among *peers*."""
    return ranked(peers, include=slug).index(slug)


# ------------------------------------------------------------------ YouTube --
#: Dec 1 2026 (docs/reviews/video_misses_2026_12_01.md): whether a show's EN
#: videos wait for the slot below or go public on upload, as before Oct 17.
#: ``slot`` is today; ``ab`` splits episodes by a hash of show and episode.
#: The hook Short's day-3 median halved the week the slot began on EN only
#: (RU and FR, which publish on upload, held or rose); eleven EN Shorts that
#: went public on upload since then read a median 1.5x their show's.
YOUTUBE_RELEASE_MODES = ("slot", "upload", "ab")
RELEASE_SLOT = "slot"
RELEASE_UPLOAD = "upload"


def youtube_release_arm(slug: str, episode: int) -> str:
    """``slot`` or ``upload`` for this episode: a stable hash, half and half.

    Its own salt, so it never lines up with the thumbnail, the long-form
    motion or the map arms.
    """
    digest = hashlib.sha256(f"youtube-release:{slug}:{int(episode)}".encode()).digest()
    return RELEASE_SLOT if digest[-1] % 2 == 0 else RELEASE_UPLOAD


def youtube_release_for(config, episode: int) -> str:
    """The arm this episode's YouTube videos take (``slot`` | ``upload``).

    An unknown mode reads as ``slot``, today's behaviour.
    """
    yt = getattr(config, "youtube", None)
    mode = str(getattr(yt, "youtube_release_mode", RELEASE_SLOT) or RELEASE_SLOT).strip().lower()
    if mode == "ab":
        return youtube_release_arm(str(getattr(config, "slug", "") or ""), episode)
    return mode if mode in (RELEASE_SLOT, RELEASE_UPLOAD) else RELEASE_SLOT


def youtube_short_time(slug: str, now: dt.datetime, *,
                       peers: Optional[Iterable[str]] = None) -> Optional[dt.datetime]:
    """When the hook Short (Short #1) goes public, or ``None`` = now.

    *peers* are the YouTube-enabled shows on the same channel; the slot is
    7:00 ET + 15 min x rank among them, on the ET date of *now*.
    """
    now = _aware(now)
    if slug in LOCAL_SHORT_SLOTS:
        tz, wall = LOCAL_SHORT_SLOTS[slug]
        return _future(_at(now.astimezone(tz).date(), wall, tz), now, YOUTUBE_MIN_LEAD)
    day = now.astimezone(EASTERN).date()
    rank = release_rank(slug, peers)
    return _future(_at(day, SHORT_FIRST, EASTERN, SHORT_SPACING * rank), now, YOUTUBE_MIN_LEAD)


def youtube_long_time(slug: str, now: dt.datetime, *,
                      peers: Optional[Iterable[str]] = None) -> Optional[dt.datetime]:
    """When the long-form goes public, or ``None`` = now.

    The hook Short's slot plus :data:`LONG_AFTER_SHORT` (zero), so the two go
    public together and the Short can link the episode from its first view.
    A passed slot means now, like every other surface.
    """
    short = youtube_short_time(slug, now, peers=peers)
    if short is None:
        return None
    return _future(short + LONG_AFTER_SHORT, now, YOUTUBE_MIN_LEAD)


# ------------------------------------------------------------------------ X --
def x_slot(slug: str, now: dt.datetime, *,
           peers: Optional[Iterable[str]] = None) -> Optional[dt.datetime]:
    """The show's preferred X slot, or ``None`` when it has passed (or falls
    outside the posting window); the queue then takes the next free slot.

    Nerra Daily holds 7:00 ET; a show's is 7:30 ET + 30 min x its rank.
    """
    now = _aware(now)
    day = now.astimezone(EASTERN).date()
    if slug == NERRA_DAILY_SLUG:
        slot = _at(day, X_EDITION_SLOT, EASTERN)
    else:
        slot = _at(day, X_FIRST_SHOW, EASTERN, X_SPACING * release_rank(slug, peers))
    if slot > _at(day, X_WINDOW_END, EASTERN):
        return None
    return _future(slot, now, X_MIN_LEAD)


def x_posting_order(slugs: Iterable[str]) -> List[str]:
    """*slugs* in the order their X posts go out: Nerra Daily (7:00 ET) first,
    then each show by its :func:`x_slot` rank (the release order).

    The rank is taken against the whole :data:`RELEASE_ORDER`, exactly as
    ``engine.x_queue.choose_slot`` asks for the slot, so this is the order of
    the preferred slots. engine.x_post phases the follow ask on it.
    """
    pool = list(dict.fromkeys(slugs))
    head = [NERRA_DAILY_SLUG] if NERRA_DAILY_SLUG in pool else []
    rest = [s for s in pool if s != NERRA_DAILY_SLUG]
    return head + sorted(rest, key=lambda s: (release_rank(s), s))


def x_reserved_slots(day: dt.date) -> List[dt.datetime]:
    """Slots no show may take on *day* (ET): Nerra Daily's 7:00."""
    return [_at(day, X_EDITION_SLOT, EASTERN).astimezone(UTC)]


# --------------------------------------------------------------- newsletter --
def newsletter_send_time(slug: str, now: dt.datetime) -> Optional[dt.datetime]:
    """When a show's episode newsletter goes out, or ``None`` = send now.

    7:00 ET when *now* is before it on the same ET date; Vancouver's is
    6:00 Pacific on its own date.
    """
    now = _aware(now)
    tz, wall = LOCAL_NEWSLETTER_SLOTS.get(slug, (EASTERN, NEWSLETTER_SLOT))
    return _future(_at(now.astimezone(tz).date(), wall, tz), now, NEWSLETTER_MIN_LEAD)


def iso_utc(t: Optional[dt.datetime]) -> str:
    """RFC 3339 / ISO 8601 UTC with a ``Z`` (``""`` for ``None``)."""
    if t is None:
        return ""
    return _aware(t).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def describe_public_at(stamp: str, *, now: Optional[dt.datetime] = None) -> str:
    """'12:30 PM ET' for a publishAt still ahead, '' for one past or unreadable.

    Read by run_show's feed rewrite: a long-form scheduled for the afternoon is
    linked from the morning's feed item with the time it goes public.
    """
    if not stamp:
        return ""
    try:
        t = dt.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return ""
    if t <= _aware(now or dt.datetime.now(dt.timezone.utc)):
        return ""
    local = t.astimezone(EASTERN)
    return local.strftime("%I:%M %p ET").lstrip("0")


def is_still_scheduled(publish_at: str, now: Optional[dt.datetime] = None) -> bool:
    """True while an ISO-8601 UTC ``publish_at`` (``2026-10-18T16:30:00Z``)
    is still ahead: the video is private and nothing should link it yet.
    An empty or unparseable value is "public" (the legacy behaviour)."""
    if not publish_at:
        return False
    try:
        when = dt.datetime.fromisoformat(str(publish_at).replace("Z", "+00:00"))
    except ValueError:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    now = now or dt.datetime.now(dt.timezone.utc)
    return when > now
