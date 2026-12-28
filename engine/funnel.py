"""One module owns every funnel link, campaign id, and capture tag.

Why this exists
---------------
The July 18 2026 network audit found the factory world-class and the
*funnel* the product gap: ~3,900 downloads/30d and 3 newsletter
subscribers, with no way to tell which surface produced either. The
reason was not missing analytics accounts — OP3, YouTube Analytics,
GA4 and Buttondown were all live. The reason was that nothing they
measured shared a key, so the four datasets could never be joined:

* ``engine.video_metadata`` hand-rolled ``utm_campaign=ep45`` — no show
  slug, so every show's episode 45 collided into one GA4 campaign row.
* ``engine.ru_dub`` linked the bare homepage with no UTM at all, so the
  network's highest-reach surface (@NerraRU Shorts) was invisible.
* Buttondown captured one undifferentiated ``gallery-subscriber`` tag,
  so a signup could never be traced back to the video that earned it.

This module is the single source of truth that closes that gap, in the
same spirit as :mod:`engine.titles`: **never build a funnel URL, a
campaign string, or a capture tag anywhere else.** Import from here.

The contract
------------
Two halves that must stay exact inverses of each other:

    build:  campaign_id(...)          -> "nn-spacex-ru-short-ep045"
    parse:  parse_campaign_id(...)    -> Campaign(show="spacex", ...)

``scripts/build_funnel.py`` reads campaign strings back out of GA4 and
attributes them to a show / episode / channel / placement / experiment
variant purely by parsing them. If the two halves drift, the funnel
silently reports zeros for the surfaces that changed — the exact
failure class this module was written to end — so
``tests/test_funnel.py`` round-trips every generated shape.

Format::

    nn-<show>-<channel>-<kind>-ep<NNN>[-<variant>]

``-`` is the separator and can never appear inside a component: show
slugs use underscores, channels are ISO-ish language tokens, kinds come
from a closed set, the episode is numeric, and variants are normalised
to ``[a-z0-9_]``. So ``split("-")`` is unambiguous and needs no
escaping.

Placement (description / comment / end card / show page) rides in
``utm_content`` instead of the campaign, so one campaign aggregates a
video's whole surface area while still breaking down by placement.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, Optional
from urllib.parse import quote, urlencode, urlparse, urlunparse

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Taxonomy — closed vocabularies. Adding a value here is the ONLY way a new
# surface enters the funnel; the parser rejects anything else so a typo shows
# up as an unattributed row in api/funnel.json rather than as silence.
# ---------------------------------------------------------------------------

CAMPAIGN_PREFIX = "nn"

# utm_source — WHERE the click came from. YouTube is channel-qualified
# because @NerraNetwork / @NerraRU / @NerraFR are separate audiences with
# separate economics.
DEFAULT_BASE_URL = "https://nerranetwork.com"
SOURCE_YOUTUBE = "youtube"
SOURCE_YOUTUBE_RU = "youtube_ru"
SOURCE_YOUTUBE_FR = "youtube_fr"
SOURCE_PODCAST = "podcast"
SOURCE_NEWSLETTER = "newsletter"
SOURCE_X = "x"
SOURCE_SITE = "nerranetwork"
# A READER passing one of our pages on. Distinct from the surfaces above,
# which are places the network itself publishes: a share is earned reach,
# and mixing it into ``nerranetwork`` would hide it inside our own traffic.
# ``SOURCE_EMAIL_SHARE`` is a reader forwarding a link; ``SOURCE_NEWSLETTER``
# is an email WE sent.
SOURCE_FACEBOOK = "facebook"
SOURCE_LINKEDIN = "linkedin"
SOURCE_WHATSAPP = "whatsapp"
SOURCE_TELEGRAM = "telegram"
SOURCE_EMAIL_SHARE = "email_share"
# PAID traffic (Nov 3 2026). The site has run Google Ads to
# /personal-interest.html since the Soft Personal page shipped (the privacy
# policy says so; the page carries the Ads conversion tag) and the ads'
# final URLs carried no campaign id. Consent Mode denies ``ad_storage`` by
# default, so an untagged paid click arrived as Direct: 898 of 999 sessions
# in the 28 days to Nov 2 were Direct, 492 of them 0.6-9 s visits to that
# one page. ``utm_*`` is read whatever the consent state, which is the whole
# reason this module owns every campaign id.
SOURCE_GOOGLE_ADS = "google_ads"
# The network's OWN posts on the open social platforms (Dec 15 2026,
# engine/social_pack.py). Medium ``social`` + kind ``post``, so a click is
# credited to the episode the post carried and the platform that showed it.
SOURCE_BLUESKY = "bluesky"
SOURCE_THREADS = "threads"
SOURCE_MASTODON = "mastodon"
SOCIAL_SOURCES = frozenset({SOURCE_BLUESKY, SOURCE_THREADS, SOURCE_MASTODON})

# A sign-up made INSIDE the iPhone and iPad app (Dec 28 2026). Never a
# ``utm_source``, so it stays out of ``SOURCES`` and of the site's map: the
# gallery Worker sets ``src-app`` itself, from the app's request header.
SOURCE_APP = "app"

SHARE_SOURCES = frozenset({
    SOURCE_X, SOURCE_FACEBOOK, SOURCE_LINKEDIN,
    SOURCE_WHATSAPP, SOURCE_TELEGRAM, SOURCE_EMAIL_SHARE,
})

SOURCES = frozenset({
    SOURCE_YOUTUBE, SOURCE_YOUTUBE_RU, SOURCE_YOUTUBE_FR,
    SOURCE_PODCAST, SOURCE_NEWSLETTER, SOURCE_X, SOURCE_SITE,
    SOURCE_GOOGLE_ADS,
}) | SHARE_SOURCES | SOCIAL_SOURCES

# utm_medium — WHAT KIND of thing the click came from.
MEDIUM_SHORT = "short"
MEDIUM_LONG = "long"
MEDIUM_EPISODE = "episode"      # podcast show notes / RSS
MEDIUM_EMAIL = "email"
MEDIUM_SOCIAL = "social"
MEDIUM_WEB = "web"
MEDIUM_BOOK = "book"
# A reader forwarding a page (the blog share row). Kept apart from
# ``social`` (which is the network posting) so earned reach is countable.
MEDIUM_SHARE = "share"
# A paid click (Nov 2026). ``cpc`` is the value GA4's default channel
# grouping reads as Paid Search / Paid Social, so a tagged ad lands in the
# right channel group as well as in its campaign row.
MEDIUM_CPC = "cpc"

MEDIUMS = frozenset({
    MEDIUM_SHORT, MEDIUM_LONG, MEDIUM_EPISODE,
    MEDIUM_EMAIL, MEDIUM_SOCIAL, MEDIUM_WEB, MEDIUM_BOOK,
    MEDIUM_SHARE, MEDIUM_CPC,
})

# utm_content — WHICH PLACEMENT inside that thing.
PLACEMENT_DESCRIPTION = "description"
PLACEMENT_COMMENT = "comment"
PLACEMENT_ENDCARD = "endcard"
PLACEMENT_SHOWNOTES = "shownotes"
PLACEMENT_BODY = "body"
# The QR on the long-form outro card (Aug 2026 site showcase) — its own
# placement, distinct from ``endcard`` (the Shorts end card's tap link),
# so QR scans are separable from taps in GA4.
PLACEMENT_OUTRO = "outro"
# The reply threaded under an episode's teaser post (sibling-show plug or
# website-surface plug). Separate from ``body`` — the teaser itself is the
# body, the reply is a second post with its own click behaviour.
PLACEMENT_REPLY = "reply"

# The Sunday Nerra Daily's week lists and most-played block (Nov 2026), kept
# apart from ``body`` (the day's cards) so a click on last Tuesday's episode
# is distinguishable from a click on today's.
PLACEMENT_WEEK = "week"

# A card's "More in this episode" headlines in the Nerra Daily email (Dec 1
# 2026): they open the episode page at that story, kept apart from ``body``
# (the card's own headline) so the two kinds of click read separately.
PLACEMENT_MORE = "more"

# Dec 8 2026: the link in a YouTube channel's own profile ("Links" in
# Studio), the one tappable link a Shorts viewer has.
PLACEMENT_CHANNEL = "channel"
# Dec 15 2026: the notes of a VIDEO podcast feed (``*.video.rss``, the Apple
# video editions). Kept apart from ``shownotes`` (the audio feed) so a signup
# from the video edition is not read as one from the audio show.
PLACEMENT_VIDEO_NOTES = "videonotes"
PLACEMENTS = frozenset({
    PLACEMENT_DESCRIPTION, PLACEMENT_COMMENT, PLACEMENT_ENDCARD,
    PLACEMENT_SHOWNOTES, PLACEMENT_BODY, PLACEMENT_OUTRO,
    PLACEMENT_REPLY, PLACEMENT_WEEK, PLACEMENT_MORE, PLACEMENT_CHANNEL,
    PLACEMENT_VIDEO_NOTES,
})

# The ``kind`` component of a campaign id — the asset that carried the link.
# ``book`` (Aug 2026): anthology ebook/audiobook back matter. The campaign's
# ``episode`` component carries the VOLUME number, not an episode number —
# a volume is one asset the way an episode is.
# ``ad`` (Nov 3 2026): a paid placement the operator sets up by hand. An ad
# belongs to no show and no episode, and ``campaign_id`` coerces an empty
# show slug to ``unknown`` (loudly), so the campaign shape is FIXED instead:
#
#     nn-<product>-en-ad-ep<NNN>[-<ad_group>]
#
# the show slot carries one of ``AD_PRODUCTS`` (what the ad sells —
# ``personal`` for Nerra Personal, ``network`` for the free network), the
# episode slot carries the Ads account's campaign NUMBER, and the variant
# carries the ad-group slug. ``parse_campaign_id`` is unchanged and stays the
# exact inverse; ``scripts/build_funnel.py`` reads these rows like any other
# and ``by_kind["ad"]`` is where paid sessions show up.
KIND_AD = "ad"
KINDS = frozenset({"short", "long", "episode", "email", "post", "book",
                   KIND_AD})

AD_PRODUCT_PERSONAL = "personal"
AD_PRODUCT_NETWORK = "network"
AD_PRODUCTS = frozenset({AD_PRODUCT_PERSONAL, AD_PRODUCT_NETWORK})

# YouTube channel token -> utm_source. Unknown channels fall back to a
# generic ``youtube_<token>`` so a new dub channel is attributable the day
# it launches, without a code change.
_CHANNEL_SOURCES: Dict[str, str] = {
    "en": SOURCE_YOUTUBE,
    "ru": SOURCE_YOUTUBE_RU,
    "fr": SOURCE_YOUTUBE_FR,
}

_SLUG_RE = re.compile(r"[^a-z0-9_]+")
_CAMPAIGN_RE = re.compile(
    r"^" + CAMPAIGN_PREFIX + r"-"
    r"(?P<show>[a-z0-9_]+)-"
    r"(?P<channel>[a-z0-9_]+)-"
    r"(?P<kind>[a-z0-9_]+)-"
    r"ep(?P<episode>\d+)"
    r"(?:-(?P<variant>[a-z0-9_]+))?$"
)


# ---------------------------------------------------------------------------
# Campaign ids
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Campaign:
    """A parsed campaign id. ``variant`` is ``""`` when the asset was not
    part of an experiment."""

    show: str
    channel: str
    kind: str
    episode: int
    variant: str = ""

    @property
    def source(self) -> str:
        """The ``utm_source`` this campaign's asset would have used."""
        return channel_source(self.channel)

    def as_dict(self) -> Dict[str, object]:
        return {
            "show": self.show,
            "channel": self.channel,
            "kind": self.kind,
            "episode": self.episode,
            "variant": self.variant,
        }


def _norm(token: str) -> str:
    """Lowercase a token and squash everything the separator would eat.

    Hyphens become underscores (not dropped) so ``models-agents`` and
    ``modelsagents`` can never collide into one campaign row.
    """
    token = (token or "").strip().lower().replace("-", "_")
    token = _SLUG_RE.sub("_", token)
    return token.strip("_")


def channel_source(channel: str) -> str:
    """``"ru"`` -> ``"youtube_ru"``. Unknown tokens stay attributable."""
    token = _norm(channel) or "en"
    known = _CHANNEL_SOURCES.get(token)
    if known:
        return known
    return f"{SOURCE_YOUTUBE}_{token}"


def campaign_id(
    show_slug: str,
    episode: int,
    *,
    channel: str = "en",
    kind: str = "short",
    variant: str = "",
) -> str:
    """Build the canonical campaign id for one published asset.

    >>> campaign_id("spacex", 45, channel="ru", kind="short")
    'nn-spacex-ru-short-ep045'
    >>> campaign_id("spacex", 45, variant="grok_video")
    'nn-spacex-en-short-ep045-grok_video'
    """
    show = _norm(show_slug)
    if not show:
        # Still parseable, so the row is not lost — but loud, because
        # every campaign from this caller will pile into one
        # "nn-unknown-…" bucket and be attributable to no show at all.
        logger.warning(
            "funnel: campaign built with no show slug — attribution for "
            "this asset will land under 'unknown' (episode %s, channel %s)",
            episode, channel,
        )
        show = "unknown"
    chan = _norm(channel) or "en"
    knd = _norm(kind) or "short"
    if knd not in KINDS:
        # Build/parse must stay exact inverses: parse_campaign_id rejects
        # kinds outside the closed vocabulary, so an out-of-vocabulary
        # kind here would build a campaign that ships fine and then lands
        # every session it earns in `unattributed` — silently. Same
        # pattern as the empty-slug guard above: loud, then coerce.
        logger.warning(
            "funnel: kind %r is not in the closed vocabulary %s — "
            "coercing to 'short' so the campaign stays parseable "
            "(show %s, episode %s). Placements belong in the placement/"
            "content field, not in kind.",
            kind, sorted(KINDS), show, episode,
        )
        knd = "short"
    try:
        ep = max(0, int(episode))
    except (TypeError, ValueError):
        ep = 0
    parts = [CAMPAIGN_PREFIX, show, chan, knd, f"ep{ep:03d}"]
    var = _norm(variant)
    if var:
        parts.append(var)
    return "-".join(parts)


def parse_campaign_id(campaign: str) -> Optional[Campaign]:
    """Inverse of :func:`campaign_id`. ``None`` when the string is not ours.

    Returning ``None`` (rather than guessing) is deliberate: GA4 campaign
    rows include organic and third-party values, and the funnel builder
    buckets everything unparseable under ``other`` instead of inventing
    an attribution.
    """
    m = _CAMPAIGN_RE.match((campaign or "").strip().lower())
    if not m:
        return None
    kind = m.group("kind")
    if kind not in KINDS:
        return None
    return Campaign(
        show=m.group("show"),
        channel=m.group("channel"),
        kind=kind,
        episode=int(m.group("episode")),
        variant=m.group("variant") or "",
    )


# ---------------------------------------------------------------------------
# URLs
# ---------------------------------------------------------------------------

def funnel_link(
    destination: str,
    *,
    source: str,
    medium: str,
    campaign: str = "",
    placement: str = "",
) -> str:
    """Tag *destination* with the funnel's UTM parameters.

    Idempotent by contract: a URL that already carries ``utm_source`` is
    returned untouched, so a link that passes through two surfaces keeps
    the attribution of the first one rather than acquiring a second,
    conflicting set (the ``_with_utm`` filter in ``generate_html.py``
    established this rule for the website; the funnel uses the same one).

    An empty *destination* returns ``""`` — callers append the result to
    a description only when truthy, so a show with no destination
    configured simply ships one fewer line rather than a bare "?utm_…".
    """
    dest = (destination or "").strip()
    if not dest:
        return ""
    if "utm_source=" in dest:
        return dest

    parts = [
        f"utm_source={quote(source or SOURCE_SITE, safe='')}",
        f"utm_medium={quote(medium or MEDIUM_WEB, safe='')}",
    ]
    if campaign:
        parts.append(f"utm_campaign={quote(campaign, safe='')}")
    if placement:
        parts.append(f"utm_content={quote(placement, safe='')}")

    scheme, netloc, path, params, query, fragment = urlparse(dest)
    query = "&".join([q for q in (query, "&".join(parts)) if q])
    return urlunparse((scheme, netloc, path, params, query, fragment))


def episode_link(
    destination: str,
    show_slug: str,
    episode: int,
    *,
    channel: str = "en",
    kind: str = "short",
    placement: str = PLACEMENT_DESCRIPTION,
    variant: str = "",
    source: str = "",
    medium: str = "",
) -> str:
    """The common case: tag *destination* for one episode's asset.

    Derives ``utm_source`` from the channel and ``utm_medium`` from the
    asset kind, so a caller only has to know what it just published.
    """
    kind_norm = _norm(kind) or "short"
    resolved_medium = medium or {
        "short": MEDIUM_SHORT,
        "long": MEDIUM_LONG,
        "episode": MEDIUM_EPISODE,
        "email": MEDIUM_EMAIL,
        "post": MEDIUM_SOCIAL,
        "book": MEDIUM_BOOK,
        KIND_AD: MEDIUM_CPC,
    }.get(kind_norm, MEDIUM_WEB)
    return funnel_link(
        destination,
        source=source or channel_source(channel),
        medium=resolved_medium,
        campaign=campaign_id(
            show_slug, episode, channel=channel, kind=kind_norm,
            variant=variant,
        ),
        placement=placement,
    )


NETWORK_BASE_URL = "https://nerranetwork.com"

#: The campaign variant every Nerra Daily email link carries unless it names
#: a network surface of its own (``personal``, ``choose``, ``manage``).
NEWSLETTER_VARIANT = "nerra_daily"


def newsletter_link(
    destination: str,
    show_slug: str,
    episode: int,
    *,
    variant: str = NEWSLETTER_VARIANT,
    placement: str = PLACEMENT_BODY,
) -> str:
    """A link inside the Nerra Daily email (Nov 2026).

    ``utm_source=newsletter`` / ``utm_medium=email`` and the LINKED
    episode's campaign with ``kind="email"``, so a click on Tesla's card in
    the network email is credited to Tesla's episode, and the variant says
    it came from Nerra Daily. A network page (join, My Nerra) is linked with
    ``show_slug="nerra_daily"``, the edition's number, and the surface as
    the variant. Before this every email link was untagged and a click from
    Gmail read as Direct traffic: email showed 3 sessions in 28 days.
    """
    return funnel_link(
        destination,
        source=SOURCE_NEWSLETTER,
        medium=MEDIUM_EMAIL,
        campaign=campaign_id(show_slug, episode, channel="en", kind="email",
                             variant=variant),
        placement=placement,
    )


#: The Nerra Daily signup: the page every "get the email" line points at,
#: opened on its hero form (the id ``templates/_macros.html.j2``'s
#: ``hero_email_signup`` renders). One path for every surface, so a renamed
#: page or anchor is a one-line change here.
NERRA_DAILY_SIGNUP_PATH = "nerra-daily.html"
NERRA_DAILY_SIGNUP_ANCHOR = "show-nerra_daily-hero-newsletter"
#: The campaign variant of every signup link. The RSS notes have used
#: ``email`` since Nov 10 2026, so the GA4 rows already collected keep
#: their meaning.
SIGNUP_VARIANT = "email"


def nerra_daily_signup_link(
    show_slug: str,
    episode: int,
    *,
    channel: str = "en",
    kind: str = "episode",
    source: str = "",
    medium: str = "",
    placement: str = PLACEMENT_DESCRIPTION,
    base_url: str = NETWORK_BASE_URL,
) -> str:
    """The tagged link to the Nerra Daily signup for one episode's asset
    (Dec 1 2026).

    The network had ~16,400 downloads and ~89,000 YouTube views a month and
    five email subscribers. The RSS notes asked for the email at the very
    bottom; no YouTube description, Short or pinned comment asked at all.
    Every surface that asks now builds its link here, credited to the
    episode that carried it (``variant="email"``), so a signup can be traced
    back to the show, the episode and the surface.

    >>> nerra_daily_signup_link("tesla", 700, kind="long", placement="description")
    'https://nerranetwork.com/nerra-daily.html?utm_source=youtube&utm_medium=long&utm_campaign=nn-tesla-en-long-ep700-email&utm_content=description#show-nerra_daily-hero-newsletter'
    """
    dest = (f"{(base_url or NETWORK_BASE_URL).rstrip('/')}/"
            f"{NERRA_DAILY_SIGNUP_PATH}#{NERRA_DAILY_SIGNUP_ANCHOR}")
    return episode_link(
        dest, show_slug or "network", episode, channel=channel, kind=kind,
        placement=placement, variant=SIGNUP_VARIANT, source=source,
        medium=medium,
    )


#: The address a person can type (and the shows say on air). GitHub Pages
#: serves it without a redirect, so the landing path stays extensionless and
#: the site counts it as ``spoken:/nerra-daily`` (landings.ts).
NERRA_DAILY_TYPED_ADDRESS = "nerranetwork.com/nerra-daily"


def channel_profile_signup_link(channel: str = "en") -> str:
    """The tagged signup link for a YouTube channel's own profile (Dec 8 2026).

    Pasted by hand in YouTube Studio > Customization > Links (and the
    banner), so it names no show and no episode: ``nn-network-<ch>-long-
    ep000-email``, ``utm_content=channel``. Links in a Short are not
    tappable; the channel's profile link is, and Shorts viewers land on it.

    >>> channel_profile_signup_link()
    'https://nerranetwork.com/nerra-daily.html?utm_source=youtube&utm_medium=long&utm_campaign=nn-network-en-long-ep000-email&utm_content=channel#show-nerra_daily-hero-newsletter'
    """
    return nerra_daily_signup_link("network", 0, channel=channel, kind="long",
                                   placement=PLACEMENT_CHANNEL)


def network_link(
    path: str,
    show_slug: str,
    episode: int,
    *,
    surface: str = "",
    source: str = SOURCE_X,
    medium: str = MEDIUM_SOCIAL,
    placement: str = PLACEMENT_REPLY,
    base_url: str = NETWORK_BASE_URL,
) -> str:
    """A funnel-tagged link to a NETWORK page (not an episode's own page).

    The cross-promo and discovery replies posted under each episode's
    teaser used to hand-roll ``utm_campaign=network_discovery`` /
    ``cross_promo``. Neither parses, so every click they earned landed in
    ``api/funnel.json``'s ``unattributed`` bucket and the report could not
    say whether plugging the gallery or a sibling show did anything. The
    post still belongs to ONE episode of ONE show, so it gets that
    episode's campaign with ``kind="post"``; *surface* rides in the
    campaign's variant slot, which is what makes "which plug earns clicks"
    answerable at all.

    *path* is relative to the site root, with or without a leading slash.
    """
    path = (path or "").strip().lstrip("/")
    if not path:
        return ""
    return funnel_link(
        f"{base_url.rstrip('/')}/{path}",
        source=source,
        medium=medium,
        campaign=campaign_id(
            show_slug, episode, channel="en", kind="post", variant=surface,
        ),
        placement=placement,
    )


def ad_link(
    destination: str,
    campaign_no: int,
    variant: str = "",
    *,
    product: str = AD_PRODUCT_PERSONAL,
    source: str = SOURCE_GOOGLE_ADS,
    placement: str = PLACEMENT_BODY,
    base_url: str = NETWORK_BASE_URL,
) -> str:
    """The final URL for a PAID placement the operator sets up by hand.

    *destination* is a site path (``personal-interest.html``) or a full
    URL; *campaign_no* is the Ads account's campaign number (the episode
    slot — see ``KIND_AD``); *variant* is the ad-group slug (normalised to
    ``[a-z0-9_]`` like every variant, so ``personal-tips`` round-trips as
    ``personal_tips``); *product* names what the ad sells and must be one
    of ``AD_PRODUCTS`` — an unknown product is coerced to ``network`` with
    a warning, the module's loud-then-coerce rule, because a URL that
    fails to parse would land every paid session in ``unattributed`` and
    the report would say the campaign earned nothing.

    Before Nov 3 2026 the Google Ads final URLs carried no campaign id and
    every paid click read as Direct; under denied ``ad_storage`` the UTM
    parameters are the only attribution that survives.

    >>> ad_link("personal-interest.html", 1, "personal-tips")
    'https://nerranetwork.com/personal-interest.html?utm_source=google_ads&utm_medium=cpc&utm_campaign=nn-personal-en-ad-ep001-personal_tips&utm_content=body'
    """
    dest = (destination or "").strip()
    if not dest:
        return ""
    if "://" not in dest:
        dest = f"{base_url.rstrip('/')}/{dest.lstrip('/')}"
    prod = _norm(product)
    if prod not in AD_PRODUCTS:
        logger.warning(
            "funnel: ad product %r is not one of %s — coercing to %r so the "
            "campaign stays parseable (campaign %s)",
            product, sorted(AD_PRODUCTS), AD_PRODUCT_NETWORK, campaign_no,
        )
        prod = AD_PRODUCT_NETWORK
    return funnel_link(
        dest,
        source=source or SOURCE_GOOGLE_ADS,
        medium=MEDIUM_CPC,
        campaign=campaign_id(prod, campaign_no, channel="en", kind=KIND_AD,
                             variant=variant),
        placement=placement,
    )


# ---------------------------------------------------------------------------
# Destinations — where a surface's viewers are actually sent
# ---------------------------------------------------------------------------

def destination_for(config, *, channel: str = "en") -> str:
    """Resolve one show's funnel destination for a publishing *channel*.

    Priority for the English channel: ``funnel.destinations["en"]`` ->
    ``funnel.destinations["default"]`` -> the show page
    (``publishing.rss_link``) -> ``publishing.base_url``.

    Priority for a dub channel (Nov 3 2026): ``funnel.destinations[<lang>]``
    -> the language's own front page (``ru/index.html``, ``fr/index.html``;
    ``engine.show_lang.language_hub_path``) when the site publishes in that
    language -> ``destinations["default"]`` -> the show page. Before this,
    a dub channel with no destination of its own fell through to the ENGLISH
    show page: every @NerraRU and @NerraFR Short of Fascinating Frontiers
    and Modern Investing, and every French Tesla and SpaceX Short, sent a
    viewer to a page they could not read. ``default`` is the English default.

    The per-channel override is the whole point of the RU SpaceX pilot:
    @NerraRU Shorts get a Russian landing page with one call to action,
    while @NerraNetwork keeps sending viewers to the English show page.
    """
    token = _norm(channel) or "en"
    dests: dict = {}
    funnel_cfg = getattr(config, "funnel", None)
    if funnel_cfg is not None and getattr(funnel_cfg, "enabled", True):
        raw = getattr(funnel_cfg, "destinations", None) or {}
        if isinstance(raw, dict):
            dests = raw
    publishing = getattr(config, "publishing", None)

    def _dest(key: str) -> str:
        return (dests.get(key) or "").strip() if dests else ""

    if _dest(token):
        return _dest(token)
    if token != "en" and token in _hub_languages():
        from engine.show_lang import language_hub_path
        hub = language_hub_path(token)
        if hub:
            base = (getattr(publishing, "base_url", "") or "").strip() or DEFAULT_BASE_URL
            return f"{base.rstrip('/')}/{hub}"
    if _dest("default"):
        return _dest("default")
    for attr in ("rss_link", "base_url"):
        value = (getattr(publishing, attr, "") or "").strip()
        if value:
            return value
    return ""


_HUB_LANGUAGES: Optional[frozenset] = None


def _hub_languages() -> frozenset:
    """The non-English languages with a front page of their own, derived from
    the show YAMLs exactly as the site generator derives them
    (``engine.show_lang.site_languages``). Cached per process."""
    global _HUB_LANGUAGES
    if _HUB_LANGUAGES is None:
        try:
            from engine.show_lang import site_languages
            shows_dir = Path(__file__).resolve().parents[1] / "shows"
            slugs = sorted(p.stem for p in shows_dir.glob("*.yaml")
                           if not p.stem.startswith("_"))
            _HUB_LANGUAGES = frozenset(c for c in site_languages(slugs) if c != "en")
        except Exception:  # noqa: BLE001 — never let a link builder raise
            _HUB_LANGUAGES = frozenset()
    return _HUB_LANGUAGES


def capture_tags(
    config,
    *,
    channel: str = "en",
    extra: Optional[Iterable[str]] = None,
) -> list:
    """Buttondown tags a capture from this surface should carry.

    Always includes the show's newsletter tag (so the subscriber gets the
    show they asked for) plus a ``src-<source>`` tag (so
    ``scripts/build_funnel.py`` can count captures per surface), plus any
    pilot tag configured under ``funnel.capture_tag``.
    """
    tags: list = []

    def _add(tag: str) -> None:
        tag = (tag or "").strip()
        if tag and tag not in tags:
            tags.append(tag)

    _add(getattr(getattr(config, "newsletter", None), "tag", ""))
    funnel_cfg = getattr(config, "funnel", None)
    if funnel_cfg is not None:
        _add(getattr(funnel_cfg, "capture_tag", ""))
    _add(source_tag(channel_source(channel)))
    for tag in extra or ():
        _add(tag)
    return tags


SOURCE_TAG_PREFIX = "src-"


def source_tag(source: str) -> str:
    """``"youtube_ru"`` -> ``"src-youtube-ru"`` (Buttondown-safe)."""
    token = _norm(source).replace("_", "-")
    return f"{SOURCE_TAG_PREFIX}{token}" if token else ""


def source_from_tag(tag: str) -> str:
    """Inverse of :func:`source_tag`; ``""`` for a non-source tag."""
    tag = (tag or "").strip().lower()
    if not tag.startswith(SOURCE_TAG_PREFIX):
        return ""
    return tag[len(SOURCE_TAG_PREFIX):].replace("-", "_")


# ---------------------------------------------------------------------------
# Links OUT to the studio's sister brands (Dec 2026)
# ---------------------------------------------------------------------------
#
# Every link above points at nerranetwork.com and is read back by
# ``scripts/build_funnel.py`` through ``parse_campaign_id``. A link to a
# sister brand (Super Pools, Lil Words ...) lands on ANOTHER site and is
# scored by Portfolio Mission Control, so it follows the studio's shared
# attribution convention v1 (planetterrian.com
# ``docs/attribution-convention.md``, machine copy ``api/attribution.json``),
# never the ``nn-`` shape:
#
#     utm_source=nerra
#     utm_medium=show_notes | video | referral   (closed list below)
#     utm_campaign=<dest prefix>_x_nerra[_<push>]   e.g. sp_x_nerra
#     utm_content=<show slug>                       e.g. prediction_markets
#
# Destination prefix first, so Mission Control scores the visit under the
# destination brand with no extra configuration; the show slug in
# ``utm_content`` tells the brand which show sent it. ``parse_cross_campaign``
# is the exact inverse of the campaign; ``tests/test_sister_brands_2026_12_01.py``
# round-trips it. Change the convention there first, then here.

#: Convention v1 brand keys: id -> (campaign prefix, utm_source when it sends).
CROSS_BRANDS: Dict[str, tuple] = {
    "nerra": ("nerra", "nerra"),
    "lil_words": ("lw", "lilwords"),
    "avvizo": ("avz", "avvizo"),
    "bill_saved": ("bs", "billsaved"),
    "relationship_copilot": ("rc", "relcopilot"),
    "superpools": ("sp", "superpools"),
    "novelky": ("nov", "novelky"),
    "vleagues": ("vl", "vleagues"),
    "planetterrian": ("pv", "planetterrian"),
}
CROSS_SENDER = "nerra"

#: Convention v1 media (closed). Nerra uses the first three.
CROSS_MEDIUM_SHOW_NOTES = "show_notes"
CROSS_MEDIUM_VIDEO = "video"
CROSS_MEDIUM_REFERRAL = "referral"
CROSS_MEDIA = frozenset({
    "house_ad", CROSS_MEDIUM_SHOW_NOTES, CROSS_MEDIUM_VIDEO, "newsletter",
    "email", CROSS_MEDIUM_REFERRAL, "social",
})

_CROSS_RE = re.compile(r"^([a-z0-9]+)_x_([a-z0-9]+)(?:_([a-z0-9_]+))?$")


def _cross_slug(token: str) -> str:
    """``[a-z0-9_]`` only: no dash, ever, in a cross-brand value."""
    return _norm(token)


def cross_campaign(dest_brand: str, push: str = "") -> str:
    """``("superpools", "nfl_playoffs")`` -> ``"sp_x_nerra_nfl_playoffs"``.
    ``""`` for a brand outside the convention."""
    entry = CROSS_BRANDS.get(dest_brand)
    if not entry or dest_brand == CROSS_SENDER:
        return ""
    sender = CROSS_BRANDS[CROSS_SENDER][0]
    campaign = f"{entry[0]}_x_{sender}"
    slug = _cross_slug(push)
    return f"{campaign}_{slug}" if slug else campaign


def parse_cross_campaign(campaign: str) -> Optional[Dict[str, str]]:
    """Inverse of :func:`cross_campaign` for any convention v1 campaign:
    ``{"dest": prefix, "sender": prefix, "push": str}``, or ``None``."""
    m = _CROSS_RE.match((campaign or "").strip())
    if not m:
        return None
    return {"dest": m.group(1), "sender": m.group(2), "push": m.group(3) or ""}


def cross_brand_link(
    url: str,
    dest_brand: str,
    *,
    medium: str,
    placement: str,
    push: str = "",
) -> str:
    """The tagged URL for a Nerra link to a sister brand (convention v1).

    *url* is the brand's landing page (an existing query is kept);
    *placement* is where on Nerra the link sat (the show slug). Idempotent
    like :func:`funnel_link`. An unknown brand or medium returns ``""`` so
    the caller ships no line rather than an unscoreable one.
    """
    dest = (url or "").strip()
    campaign = cross_campaign(dest_brand, push)
    med = _cross_slug(medium)
    if not dest or not campaign:
        return ""
    if med not in CROSS_MEDIA:
        logger.warning("funnel: cross-brand medium %r is not one of %s — no link",
                       medium, sorted(CROSS_MEDIA))
        return ""
    if "utm_source=" in dest:
        return dest
    parts = [
        f"utm_source={CROSS_BRANDS[CROSS_SENDER][1]}",
        f"utm_medium={med}",
        f"utm_campaign={campaign}",
    ]
    content = _cross_slug(placement)
    if content:
        parts.append(f"utm_content={content}")
    scheme, netloc, path, params, query, fragment = urlparse(dest)
    query = "&".join([q for q in (query, "&".join(parts)) if q])
    return urlunparse((scheme, netloc, path, params, query, fragment))


# ---------------------------------------------------------------------------
# Sponsor links (Dec 8 2026, ``engine.sponsors``)
# ---------------------------------------------------------------------------
#
# A link to an OUTSIDE sponsor or affiliate partner uses the same convention
# v1 shape as a sister-brand link, with the sponsor's id in the destination
# slot, so the sponsor's own analytics (and ours, if they share it) can say
# which show and surface sent the visit:
#
#     utm_source=nerra
#     utm_medium=show_notes | video | referral
#     utm_campaign=<sponsor id>_x_nerra[_<push>]     e.g. groundnews_x_nerra
#     utm_content=<show slug>
#
# ``parse_cross_campaign`` reads it back. A sponsor id is ``[a-z0-9]`` only
# (no ``_``, so the campaign still splits) and never one of the studio's
# prefixes, so a sponsor visit can never be scored as a sister brand's.
# An affiliate URL keeps its own query (the partner's ref code); a URL that
# already carries ``utm_source`` is the partner's own tracked link and is
# used as given.

_SPONSOR_ID_RE = re.compile(r"^[a-z0-9]+$")


def sponsor_id_ok(sponsor_id: str) -> bool:
    """True for a usable sponsor id: ``[a-z0-9]+`` and not a studio prefix."""
    sid = (sponsor_id or "").strip()
    if not _SPONSOR_ID_RE.match(sid):
        return False
    studio = {p for p, _s in CROSS_BRANDS.values()} | set(CROSS_BRANDS)
    return sid not in studio


def sponsor_campaign(sponsor_id: str, push: str = "") -> str:
    """``("groundnews", "spring")`` -> ``"groundnews_x_nerra_spring"``;
    ``""`` for an id :func:`sponsor_id_ok` refuses."""
    if not sponsor_id_ok(sponsor_id):
        return ""
    campaign = f"{sponsor_id.strip()}_x_{CROSS_BRANDS[CROSS_SENDER][0]}"
    slug = _cross_slug(push)
    return f"{campaign}_{slug}" if slug else campaign


def sponsor_link(
    url: str,
    sponsor_id: str,
    *,
    medium: str,
    placement: str,
    push: str = "",
) -> str:
    """The tagged URL for a sponsor or affiliate link, or ``""`` when the
    id, URL or medium is unusable (the caller then ships no line)."""
    dest = (url or "").strip()
    campaign = sponsor_campaign(sponsor_id, push)
    med = _cross_slug(medium)
    if not dest.startswith("https://") or not campaign:
        return ""
    if med not in CROSS_MEDIA:
        logger.warning("funnel: sponsor medium %r is not one of %s — no link",
                       medium, sorted(CROSS_MEDIA))
        return ""
    if "utm_source=" in dest:
        return dest
    parts = [
        f"utm_source={CROSS_BRANDS[CROSS_SENDER][1]}",
        f"utm_medium={med}",
        f"utm_campaign={campaign}",
    ]
    content = _cross_slug(placement)
    if content:
        parts.append(f"utm_content={content}")
    scheme, netloc, path, params, query, fragment = urlparse(dest)
    query = "&".join([q for q in (query, "&".join(parts)) if q])
    return urlunparse((scheme, netloc, path, params, query, fragment))


# ---------------------------------------------------------------------------
# The Nerra app on the App Store (Dec 20 2026)
# ---------------------------------------------------------------------------

#: App Store Connect app "Nerra" (Apple ID). Public once
#: ``engine.brand.NERRA_APP_LIVE`` is true; before that the page 404s and no
#: surface may link it.
APP_STORE_ID = "6849902718"
#: App Store Connect's provider token (``pt``), shown under App Analytics >
#: Campaigns > Generate a link. Empty until the operator copies it in; the
#: ``ct`` campaign still rides the link and App Analytics reads it once
#: ``pt`` is set.
APP_STORE_PROVIDER_TOKEN = ""
#: Apple's limit on the ``ct`` campaign token.
APP_STORE_CT_MAX = 40
#: Custom product pages (up to 70), one per show: show slug -> the page's
#: ``ppid``, copied from App Store Connect after each page is approved. A
#: show without one links the default page.
APP_STORE_PRODUCT_PAGES: Dict[str, str] = {}
VARIANT_APP = "app"


def app_store_link(show_slug: str, episode: int, *, channel: str = "en",
                   kind: str = "episode") -> str:
    """The App Store link for the Nerra app, from one show's asset.

    App Store pages take no ``utm_*``: App Analytics reads ``pt`` (provider)
    and ``ct`` (campaign, at most 40 characters). ``ct`` is this module's
    ``campaign_id`` with the ``app`` variant, so the same parser attributes
    it; when the id is longer than Apple allows, the variant is dropped
    first and then the campaign is left off rather than cut (a cut id would
    parse as a different campaign). A show with its own product page opens
    on it (``ppid``).

    >>> app_store_link("spacex", 45)
    'https://apps.apple.com/app/id6849902718?ct=nn-spacex-en-episode-ep045-app'
    """
    params = []
    ppid = APP_STORE_PRODUCT_PAGES.get(_norm(show_slug))
    if ppid:
        params.append(("ppid", ppid))
    if APP_STORE_PROVIDER_TOKEN:
        params.append(("pt", APP_STORE_PROVIDER_TOKEN))
    for variant in (VARIANT_APP, ""):
        ct = campaign_id(show_slug, episode, channel=channel, kind=kind,
                         variant=variant)
        if len(ct) <= APP_STORE_CT_MAX:
            params.append(("ct", ct))
            break
    base = f"https://apps.apple.com/app/id{APP_STORE_ID}"
    return base + ("?" + urlencode(params) if params else "")
