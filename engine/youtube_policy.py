"""Adaptive YouTube publishing policy — runtime resolution (July 2026).

The nightly ``scripts/update_youtube_policy.py`` turns ``api/youtube_stats.json``
(views-per-day velocity, per show x channel x kind) into per-channel publish
tiers in ``api/youtube_policy.json``. This module is the thin, pure runtime
side: consumers (``run_show._publish_youtube`` for EN + native-RU shows,
``engine.ru_dub`` for @NerraRU dubs) load the committed policy file and ask
"what should THIS show publish today?".

Design contract:
  - Pure + best-effort: no file is ever written here, nothing raises. A
    missing/unreadable policy file, an absent slug, or an opted-out show
    (``youtube.adaptive_publishing: false``) resolves to EXACT legacy YAML
    behavior (``applied: False``).
  - The policy only steers the publish VOLUME/FORMAT (long-form on/off,
    Shorts count). It never edits YAML and never touches audio — visual/
    metadata only, so it sits outside the landmine #17 A/B-listen gate.
  - Shorts never drop to 0: they are the cheapest probe and the only
    recovery signal for a show whose long-form is gated off.

Policy entry keys the runtime reads: ``publish_long_form``,
``shorts_per_episode``, ``shorts_probe_weekly``, ``tier``, ``reason``.

Keys the nightly writes for a READER (Nov 3 2026, informational on every
entry of every channel; the runtime never reads them) — the long-form
instrument, from ``api/youtube_early_reach.json`` at a fixed age:
  - ``long_d3_median_21d`` / ``long_n_21d``: median day-3 views of the
    show's long-forms published in the last 21 days, and how many.
  - ``long_vs_hook_ratio_21d``: that median over the show's hook-Short
    day-3 median (``hook_short_d3_median_21d``, which RU/FR entries carry
    too since this date; the dead-Shorts tier itself stays EN-only).
  - ``long_subs_per_1k_age7_pooled_21d``: subscribers per 1,000 views at
    age 7, POOLED over the show's longs (a per-show median reads 0 because
    most longs convert nobody); None under 30 pooled views.
  - ``long_channel_d3_median_21d``: the channel's pooled long median.
  - ``dub_long_gated``: whether the dub long overlay
    (``update_youtube_policy.DUB_LONG_RELATIVE``) forced the long off —
    always False while ``DUB_LONG_RELATIVE_ENABLED`` is False, the shipped
    state; the switch is the operator's.
A dub channel's long-form velocity is read only from its seventh day
(``update_youtube_policy.LONG_MIN_AGE_DAYS``), and the dub index rows
(``youtube_videos.<lang>.json``) record ``long_form_render_duration_s``.
"""

from __future__ import annotations

import datetime
import json
import hashlib
import logging
from pathlib import Path
from typing import Dict, Optional, Tuple

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_POLICY_PATH = PROJECT_ROOT / "api" / "youtube_policy.json"

# Absolute ceiling on Shorts per episode, wherever the count comes from
# (policy band, YAML, or a caller's own arithmetic). It lives here because
# the plan contract lives here: run_show, engine.ru_dub and engine.lang_dub
# all consume the same plan and must agree on the bound.
#
# Before July 30 2026 each dub module carried its own ``min(2, ...)``
# literal. When the nightly policy gained a 3-Short band for the shows
# whose demand is an order of magnitude past the 2-Short bar, those
# literals would have discarded it silently — and the band's members are
# RU dubs, so the change would have been a total no-op on exactly the
# channel it was written for. One named constant instead.
#
# The bound is a guard against a runaway count (a mis-generated policy
# file, a YAML typo), not a target. What a show actually publishes is the
# policy's business; this only says no configuration may exceed it.
MAX_SHORTS_PER_EPISODE = 4  # Sep 2026: 4-Short band at 60 vpd (see update_youtube_policy)


# Oct 9 2026: fresh 9:16 scenes on a dead-Shorts probe-tier show. A hook
# Short runs 35 s and cuts on sentence ends, so two scenes carry it; the
# five the YAML asks for were drawn for a surface earning under 10 views
# at age 3 (modern_investing 3, planetterrian 4, omni_view / MAB / UC /
# DP Pod 6–7 over the 21 days to Oct 9).
PROBE_PORTRAIT_SCENES = 2


def portrait_scene_count(yt_config, *, shorts_planned: int, default: int = 5,
                         shorts_probe: bool = False) -> int:
    """How many fresh 9:16 Grok Imagine scenes an episode should generate.

    Oct 2 2026 (cost pass): the count was a fixed ``short_scenes_per_episode``
    (5) on every YouTube-enabled run, including the dead-Shorts probe-tier
    days on which the policy ships ZERO Shorts — six shows were paying for
    five portrait images a day that nothing rendered. A 9:16 scene has
    exactly three consumers: this channel's Shorts, a dub channel's Shorts
    (``ru_dub_enabled`` / ``dub_languages`` reuse the episode's gallery
    scenes, so a dubbed show keeps generating them even on an EN probe day)
    and the multi-platform cuts. With none of them in play the answer is 0.
    The YAML value is never raised here. ``shorts_probe`` (the plan's
    ``shorts_probe`` flag — the show is on the dead-Shorts weekly-probe
    tier) caps it at ``PROBE_PORTRAIT_SCENES``.
    """
    yaml_count = int(getattr(yt_config, "short_scenes_per_episode", default) or default)
    other_consumers = (bool(getattr(yt_config, "ru_dub_enabled", False))
                       or bool(list(getattr(yt_config, "dub_languages", None) or []))
                       or bool(getattr(yt_config, "multi_platform_enabled", False)))
    # Oct 31 2026: the probe cap is for THIS channel's one weekly Short. A
    # dubbed show's RU/FR Shorts (FF-RU ships three a day, the network's
    # best Shorts surface) share the same pool, so they keep the full set.
    if shorts_probe and not other_consumers:
        yaml_count = min(yaml_count, PROBE_PORTRAIT_SCENES)
    if int(shorts_planned or 0) > 0 or other_consumers:
        return yaml_count
    return 0

# Sep 22 2026 (operator-directed): the EN channel ships ONE Short per
# episode — the hook Short. The second EN Short (the `qualified` window)
# earned a median 6 views and 0 subscribers across 59 uploads in 28 days
# against 22 views and 30 subscribers for the hook Short, on a channel
# running ~24 uploads/day against the 30/day cadence ceiling. RU/FR keep
# the ladder: their filled Shorts earn 100-225 views. Enforced HERE, in
# the runtime resolver, so a stale policy file or a show YAML
# ``shorts_per_episode: 2`` cannot reintroduce it; the nightly writer
# reads the same constant. Revert = delete the entry. Register:
# ``en-one-short-2026-09-22``.
MAX_SHORTS_PER_CHANNEL: Dict[str, int] = {"en": 1}

# Sep 22 2026: channels where a show whose hook Short is dead (age-3
# median under DEAD_SHORTS_FLOOR for 21 days — see update_youtube_policy)
# drops to ONE Short per week on its sharded probe day. "Shorts never 0"
# becomes "never 0 for more than 7 days": the probe is the recovery
# signal. RU/FR never enter.
SHORTS_PROBE_CHANNELS: Tuple[str, ...] = ("en",)


def shorts_ceiling(channel: str) -> int:
    """Most Shorts per episode any configuration may ship on *channel*."""
    return min(MAX_SHORTS_PER_EPISODE,
               MAX_SHORTS_PER_CHANNEL.get((channel or "en").lower(),
                                          MAX_SHORTS_PER_EPISODE))


def load_policy(path: Optional[Path] = None) -> Optional[dict]:
    """Read + minimally validate the committed policy file.

    Returns ``None`` on any problem (missing file, bad JSON, wrong shape) —
    the caller falls through to legacy YAML behavior. Never raises: the
    policy layer must not be able to break a publish.
    """
    policy_path = Path(path) if path is not None else DEFAULT_POLICY_PATH
    try:
        data = json.loads(policy_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        logger.info("yt policy: %s not found — legacy YAML behavior",
                    policy_path)
        return None
    except Exception as exc:  # noqa: BLE001 — best-effort by contract
        logger.warning("yt policy: %s unreadable (%s) — legacy YAML behavior",
                       policy_path, exc)
        return None
    if not isinstance(data, dict) or not isinstance(data.get("channels"), dict):
        logger.warning("yt policy: %s has no channels map — legacy YAML "
                       "behavior", policy_path)
        return None
    return data


def resolve_publish_plan(
    policy: Optional[dict],
    *,
    slug: str,
    channel: str,
    yaml_publish_long: bool,
    yaml_shorts: int,
    smart_mode: bool,
    adaptive_enabled: bool,
    probe_today: Optional["datetime.date"] = None,
    force_long: bool = False,
) -> Dict[str, object]:
    """Resolve the effective publish plan for one show on one channel.

    Returns ``{"publish_long": bool, "shorts": int, "tier": str,
    "applied": bool, "reason": str}``. ``applied`` is False whenever the
    plan is a straight echo of the YAML inputs (no policy file, slug not
    in the policy, or the show opted out via
    ``youtube.adaptive_publishing: false``) — that case is byte-for-byte
    legacy behavior by contract.

    Rules when the policy applies:
      - ``publish_long`` comes from the policy tier (both directions —
        a tier promotion can turn long-form back on for a YAML
        shorts-only show; the opt-out flag exists to pin YAML behavior).
      - ``force_long`` (Aug 2026, operator-directed dub long-form
        probe) pins ``publish_long`` True AFTER policy resolution while
        leaving the Shorts count/supply ladder untouched — the existing
        shorts system keeps running exactly as the policy decides. Wired
        from ``youtube.dub_force_long_channels`` in the show YAML.
      - ``shorts`` is the policy value with a hard probe floor of 1
        (Shorts are the recovery signal — never 0 for more than 7 days:
        an entry flagged ``shorts_probe_weekly`` on a SHORTS_PROBE_CHANNELS
        channel ships its one Short on the sharded probe day and 0 on the
        other six), capped by ``shorts_ceiling(channel)`` (EN: 1 since
        Sep 22 2026), and RAISING above the YAML count requires
        ``shorts_start_mode: smart`` (the multi-Short path needs the top-N
        window selector). Lowering is always allowed.
    """
    # Clamp the YAML value too: the no-policy / adaptive-off paths return
    # this verbatim and run_show has no bound of its own, so a YAML
    # `shorts_per_episode: 10` would previously ship 10 Shorts whenever
    # the policy file was missing or the show opted out of adaptation.
    ceiling = shorts_ceiling(channel)
    yaml_shorts_floor = min(ceiling, max(1, int(yaml_shorts or 1)))
    plan: Dict[str, object] = {
        "publish_long": bool(yaml_publish_long),
        "shorts": yaml_shorts_floor,
        "tier": "",
        "applied": False,
        "reason": "",
        # Oct 9 2026: True when the entry sits on the dead-Shorts
        # weekly-probe tier (every day of the week, not only the probe
        # day) — the imagery stage reads it to draw fewer portrait scenes.
        "shorts_probe": False,
    }
    if not adaptive_enabled or not isinstance(policy, dict):
        return plan
    entry = (
        (policy.get("channels") or {})
        .get((channel or "en").lower(), {})
        .get(slug)
    )
    if not isinstance(entry, dict):
        return plan

    try:
        shorts = max(1, int(entry.get("shorts_per_episode", yaml_shorts_floor) or 1))
    except (TypeError, ValueError):
        shorts = yaml_shorts_floor
    if shorts > yaml_shorts_floor and not smart_mode:
        # Multi-Shorts requires the smart selector (run_show falls back to
        # a single Short without it anyway) — don't raise past the YAML.
        shorts = yaml_shorts_floor
    reason = str(entry.get("reason") or "")
    if shorts > ceiling:
        # Enforced here rather than per-consumer: run_show takes
        # plan["shorts"] verbatim and had no bound of its own, so a
        # mis-generated policy file could have asked it for any number.
        logger.warning(
            "yt policy: %s/%s asked for %d Shorts — clamping to %d",
            channel, slug, shorts, ceiling,
        )
        shorts = ceiling
        if ceiling < MAX_SHORTS_PER_EPISODE:
            reason = (reason + " | " if reason else "") + \
                f"{(channel or 'en').lower()} channel cap {ceiling}"

    shorts_probe = False
    if (entry.get("shorts_probe_weekly") is True
            and (channel or "en").lower() in SHORTS_PROBE_CHANNELS):
        # Dead-Shorts tier (Sep 22 2026): one Short a week, on the same
        # sharded weekday as the long-form probe, so the show keeps
        # generating the reach data it needs to climb back out.
        shorts_probe = True
        if _is_probe_day(probe_today, slug=slug, channel=channel):
            shorts = 1
            reason = (reason + " | " if reason else "") + "weekly Short probe"
        else:
            shorts = 0
            reason = (reason + " | " if reason else "") + \
                "dead-Shorts tier: no Short today"

    publish_long = bool(entry.get("publish_long_form", yaml_publish_long))
    if (not publish_long and yaml_publish_long
            and _is_probe_day(probe_today, slug=slug, channel=channel)):
        # Weekly long-form probe: a Shorts-only show produces no long-form
        # analytics, so without this it could never re-earn its long-form
        # (a one-way door). One probe long per week generates the data the
        # nightly tier computation needs to promote it back. Sharded per
        # show so the probes don't all land on the same UTC Monday.
        publish_long = True
        reason = (reason + " | " if reason else "") + "weekly long-form probe"

    if force_long and not publish_long:
        publish_long = True
        reason = (reason + " | " if reason else "") + \
            "operator long-form override (dub_force_long_channels)"

    plan.update(
        publish_long=publish_long,
        shorts=shorts,
        tier=str(entry.get("tier") or ""),
        applied=True,
        reason=reason,
        shorts_probe=shorts_probe,
    )
    return plan


def _is_weekly_show(slug: str) -> bool:
    """True when the registry schedule says the show runs once a week.
    Unknown or unreadable schedules are not weekly (the hashed day)."""
    try:
        from engine.cadence import cadence_adjective, schedule_for_slug
        return cadence_adjective(schedule_for_slug(slug)) == "weekly"
    except Exception:  # noqa: BLE001 — a lookup never decides a publish
        return False


def long_form_hold_active(hold_until: str,
                          today: Optional["datetime.date"] = None) -> bool:
    """True while an operator long-form hold is running (Dec 15 2026).

    ``youtube.long_form_hold_until`` is an ISO date; the hold covers every
    run dated BEFORE it and ends by itself, so a test can never outlive its
    readout by being forgotten. An empty or unreadable value is no hold: a
    typo must never take a show's long-form away.
    """
    import datetime as _dt

    text = str(hold_until or "").strip()
    if not text:
        return False
    try:
        until = _dt.date.fromisoformat(text[:10])
    except ValueError:
        logger.warning("yt policy: long_form_hold_until %r is not a date; no hold", text)
        return False
    today = today or _dt.datetime.now(_dt.timezone.utc).date()
    return today < until


def _is_probe_day(today: Optional["datetime.date"],
                  slug: str = "", channel: str = "en") -> bool:
    """True on this show's weekly long-form probe day.

    Sharded deterministically by (channel, slug) so every gated show
    doesn't probe on the same UTC Monday — the synchronized probe was a
    weekly render/Grok/upload spike on one day, and every probe competed
    with every other probe for the same day's browse surface. A show
    without a slug keeps the legacy Monday.
    """

    day = today or datetime.datetime.now(datetime.timezone.utc).date()
    if not slug:
        return day.weekday() == 0
    if _is_weekly_show(slug):
        # Dec 8 2026: a weekly show runs once a week, so every run IS its
        # weekly probe. The hashed weekday ignored the cadence: DP Pod
        # (Mondays) hashed to Tuesday and shipped no Short and no long for
        # ten weeks on the dead-Shorts tier, a one-way door the tier exists
        # to prevent (Env Intel, Offshore North and Peptides miss too).
        return True
    digest = hashlib.sha1(f"{channel}/{slug}".encode("utf-8")).hexdigest()
    return day.weekday() == int(digest, 16) % 7
