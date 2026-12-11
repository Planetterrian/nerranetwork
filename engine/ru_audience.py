"""@NerraRU's audience: the one owner of what the Russian channel asks for.

Dec 8 2026. Measured on ``api/youtube_stats.json`` (28 days to Dec 4):
@NerraRU drew 63,662 of the network's 99,026 YouTube views (64%), 53,287 of
them (84%) from the Shorts feed, and gained 60 subscribers (0.94 per 1,000
views, against 2.0 on the English channel). Two thirds of those views come
from outside Russia (Ukraine, Kazakhstan, Uzbekistan, Belarus, Kyrgyzstan,
Germany...), 89% of the audience is male and 36.5% is 55 or older. What they
watch is space: Fascinating Frontiers Shorts carry 65% of the channel's
per-video views, SpaceX 20%, Tesla 11%; the two native Russian shows almost
none.

What has already been tried: a Russian email list. The RU SpaceX pilot
(register ``ru-spacex-pilot-2026-07-30``, MISS) offered a Sunday letter for
three months and captured nobody, so since Nov 3 2026 the landers ask for
the YouTube subscribe and the Russian RSS and **never an email**
(``tests/test_site_languages_2026_10_18.py``). This module does not reopen
that.

What it adds is the ask that audience can act on outside YouTube: a
Telegram channel, the messenger most of it already reads. It is OFF until
the operator creates the channel and fills :data:`TELEGRAM_RU_CHANNEL`;
off, every surface it touches is byte-identical to before (guarded by
``tests/test_ru_audience_2026_12_08.py``).

Every Russian string this module adds is listed in :data:`NATIVE_READ` and
must be read by a native speaker before the switch goes on. The comment
lines that were already live before Dec 8 are kept verbatim.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional

# ---------------------------------------------------------------------------
# The switch
# ---------------------------------------------------------------------------

#: The public channel link, ``https://t.me/<name>``. Empty = off everywhere.
TELEGRAM_RU_CHANNEL = ""

#: One Telegram invite link per placement (``https://t.me/+...``). Telegram
#: counts joins per invite link in the channel's own admin panel, which is
#: the only attribution a t.me link can carry (it drops ``utm_*``). An empty
#: entry falls back to :data:`TELEGRAM_RU_CHANNEL`, so the switch works with
#: the public link alone and the counts come when the links are made.
TELEGRAM_RU_INVITES: Dict[str, str] = {
    "comment": "",   # the channel's comment under every RU Short
    "lander": "",    # the Russian show landers, ru/<show>.html
    "profile": "",   # the @NerraRU channel profile (a Studio paste)
}

PLACEMENTS = tuple(TELEGRAM_RU_INVITES)


def telegram_on() -> bool:
    return bool(TELEGRAM_RU_CHANNEL.strip())


def telegram_link(placement: str) -> str:
    """The link a *placement* should carry, or ``""`` while the switch is off."""
    if not telegram_on():
        return ""
    if placement not in TELEGRAM_RU_INVITES:
        raise ValueError(f"unknown Telegram placement {placement!r}")
    return (TELEGRAM_RU_INVITES.get(placement) or "").strip() or TELEGRAM_RU_CHANNEL.strip()


# ---------------------------------------------------------------------------
# Copy. NATIVE READ PENDING on every new string (Patrick's rule for Russian
# copy: a native speaker reads it before it goes public).
# ---------------------------------------------------------------------------

# Live since July 18 2026 — kept verbatim, not part of the native read.
_COMMENT_LONG = "▶ Полный выпуск: "
_COMMENT_LANDER = "▶ Полный выпуск и все эпизоды по-русски: "
_COMMENT_SUBSCRIBE = "🔔 Подпишитесь — новые выпуски каждый день"

# NATIVE READ PENDING (new Dec 8 2026).
TELEGRAM_COMMENT_LINE = "✈️ Космос, SpaceX и Tesla коротко — в нашем Telegram: "
TELEGRAM_LANDER_LABEL = "Читать в Telegram"
TELEGRAM_LANDER_NOTE = (
    "В Telegram — каждый день короткий пост с главным из выпусков "
    "и ссылками на видео и аудио."
)
PROFILE_DESCRIPTION = (
    "Nerra по-русски: новости космоса, SpaceX и Tesla каждый день. "
    "Короткие ролики о том, что нового нашли телескопы, что запустили "
    "и что построили, с названными источниками. Озвучка создаётся "
    "ИИ-синтезом голоса, тексты готовит Патрик."
)
PROFILE_LINK_TITLES = {
    "telegram": "Telegram: короткие новости каждый день",
    "site": "Все подкасты по-русски",
}
POST_HEADER = "Сегодня на Nerra по-русски"
POST_LISTEN = "Слушать"
POST_WATCH = "Смотреть"
POST_FOOTER = "Озвучка создаётся ИИ-синтезом голоса. Источники — в каждом выпуске."

#: Show names as the Telegram post prints them. NATIVE READ PENDING.
SHOW_NAMES_RU = {
    "fascinating_frontiers": "Космос: Fascinating Frontiers",
    "planetterrian": "Наука о здоровье: Planetterrian",
    "spacex": "SpaceX по-русски",
    "tesla": "Tesla по-русски",
}

#: Every string above that a native speaker must read before the switch is
#: turned on. ``tests/test_ru_audience_2026_12_08.py`` keeps this list whole.
NATIVE_READ: List[str] = [
    TELEGRAM_COMMENT_LINE,
    TELEGRAM_LANDER_LABEL,
    TELEGRAM_LANDER_NOTE,
    PROFILE_DESCRIPTION,
    *PROFILE_LINK_TITLES.values(),
    POST_HEADER,
    POST_LISTEN,
    POST_WATCH,
    POST_FOOTER,
    *SHOW_NAMES_RU.values(),
]


# ---------------------------------------------------------------------------
# Surfaces
# ---------------------------------------------------------------------------

def short_comment(*, long_url: str = "", lander_link: str = "") -> str:
    """The channel's comment under a RU Short (``engine.ru_dub``).

    The full RU episode when one shipped this run, else the show's Russian
    page; then the Telegram line (only while the switch is on); then the
    subscribe line. ``""`` when there is nothing to link. Comment links are
    tappable on a Short, its description's are not, so this is where an
    off-YouTube ask can work at all.
    """
    if long_url:
        lines = [_COMMENT_LONG + long_url]
    elif lander_link:
        lines = [_COMMENT_LANDER + lander_link]
    else:
        return ""
    tg = telegram_link("comment")
    if tg:
        lines.append(TELEGRAM_COMMENT_LINE + tg)
    lines.append(_COMMENT_SUBSCRIBE)
    return "\n".join(lines)


def lander_ask_link() -> Optional[dict]:
    """The Telegram button for a Russian lander's ask row, or ``None``."""
    url = telegram_link("lander")
    if not url:
        return None
    return {"kind": "telegram", "label": TELEGRAM_LANDER_LABEL,
            "url": url, "external": True}


def lander_ask_note(base_note: str) -> str:
    """The lander's note under the ask row, with the Telegram sentence only
    while the switch is on."""
    return f"{base_note} {TELEGRAM_LANDER_NOTE}" if telegram_on() else base_note


def channel_profile(site_url: str) -> dict:
    """What to paste into @NerraRU's profile in YouTube Studio (operator)."""
    links = []
    tg = telegram_link("profile")
    if tg:
        links.append({"title": PROFILE_LINK_TITLES["telegram"], "url": tg})
    if site_url:
        links.append({"title": PROFILE_LINK_TITLES["site"], "url": site_url})
    return {"description": PROFILE_DESCRIPTION, "links": links}


def compose_daily_post(items: Iterable[dict]) -> str:
    """One Telegram post for a day's Russian episodes.

    Each item: ``{"slug", "description", "audio_url", "watch_url"}``. An
    item with no Russian description or no Russian audio is dropped (the
    post never links English audio); no items -> ``""`` (an empty post is
    never sent). Plain text: Telegram renders the links itself.
    """
    blocks = []
    for it in items:
        desc = (it.get("description") or "").strip()
        audio = (it.get("audio_url") or "").strip()
        if not desc or not audio:
            continue
        name = SHOW_NAMES_RU.get(it.get("slug", ""), "")
        lines = [f"• {name}" if name else "•", desc, f"{POST_LISTEN}: {audio}"]
        watch = (it.get("watch_url") or "").strip()
        if watch:
            lines.append(f"{POST_WATCH}: {watch}")
        blocks.append("\n".join(lines))
    if not blocks:
        return ""
    return "\n\n".join([POST_HEADER, *blocks, POST_FOOTER])
