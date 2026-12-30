"""Nerra Daily — the network's combined daily edition.

One episode a day that splices the ALREADY-PUBLISHED English episodes into
a single feed, with short new host links spoken by Mira (the Age of AI
host, Grok voice ``ara``) between segments. Nothing here regenerates show
content: the segments are the exact MP3s the standalone feeds shipped,
downloaded back from R2, so the marginal cost of an edition episode is a
few cents of link TTS plus one small Grok call to write the links.

Design rules that bind:

* **The per-show cross-promo outro is CUT from edition segments only.**
  Every English episode's spoken tail is sign-off -> network sibling plug
  (``engine.network_promo``) -> website-surface plug -> AI disclosure, all
  baked into the voice audio. Inside a combined network episode those
  plugs are noise (the sibling show often plays two segments later), so
  each segment is trimmed at the plug using the episode's committed
  Whisper word-timestamp transcript, and Mira speaks ONE network-level AI
  disclosure at the end of the combined episode. The standalone feeds are
  untouched — this module only ever writes under its own edition paths.
* **Detection is transcript-evidence based, never guesswork.** Whisper
  renders the brand many ways ("Nerra network", "Nera network", "Narrow
  Network", "NERANetwork.com" — all observed in committed transcripts),
  so the matchers are fuzzy on the brand token but anchored on the four
  promo frame shapes from ``engine.network_promo``. No match = no trim:
  the segment ships whole (plug included) rather than risk cutting real
  content. A cut is also refused in the first half of an episode.
* **Editions are language-parameterized from day one** (the ru_dub ->
  lang_dub lesson): everything show-specific lives in an
  :class:`EditionSpec`, so a Russian or French edition is a new spec +
  prompt file, not a fork.

The orchestrator that runs this end to end is
``scripts/build_daily_edition.py``; the workflow is
``.github/workflows/nerra-daily.yml``. Docs: ``docs/nerra_daily.md``.
Drift guards: ``tests/test_daily_edition.py``.
"""

from __future__ import annotations

import bisect
import datetime as _dt
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from engine.audio import JOIN_MP3_ENCODE_ARGS

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Mira's sanctioned Grok voice (same preset the Age of AI narration uses).
MIRA_VOICE_ID = "ara"

#: Spoken once by Mira at the very end of the combined episode, replacing
#: the 11-13 per-segment disclosures the trim removes. Keep it one
#: sentence-pair (the May 2026 disclosure-tightening rule) and keep it
#: honest about BOTH layers: her links are AI-voiced AND the segments come
#: from the network's AI-voiced shows.
MIRA_AI_DISCLOSURE = (
    "Nerra Daily is assembled from the Nerra Network's shows, which use AI "
    "voice synthesis, and my own voice is AI generated too — the editorial "
    "selection and analysis across the network are our own."
)

#: Every spliced piece (segments, Mira's links, Personal's stings and
#: trims) is written LOSSLESS at one format, and the join encodes once.
#: Oct 29 2026: the pieces were ``-q:a 2`` MP3 joined by stream copy, so a
#: show reached the listener through three MP3 generations (master, piece,
#: none at the join but every join a frame-level splice with ~39 ms of
#: encoder padding and a hard step: a click per handoff), and Mira through
#: four. FLAC is the piece format; :data:`PIECE_SUFFIX` names its files.
SEGMENT_ENCODE_ARGS = ["-ar", "44100", "-ac", "2", "-c:a", "flac"]
PIECE_SUFFIX = ".flac"

#: The one lossy encode of a finished edition: the shows' own master
#: setting (``engine.audio.JOIN_MP3_ENCODE_ARGS`` owns it), so a segment
#: reaches the listener one generation from its show's published file.
EDITION_ENCODE_ARGS = ["-ar", "44100", "-ac", "2", *JOIN_MP3_ENCODE_ARGS]

PROMO_FADE_SECONDS = 0.5
PROMO_CUT_PAD_SECONDS = 0.15
#: Only the last stretch of a transcript is searched for the plug.
PROMO_SEARCH_WINDOW_SECONDS = 150.0
#: A candidate cut before this fraction of the episode is refused outright.
PROMO_MIN_FRACTION = 0.5
#: "Rather watch than listen" YouTube CTA directly before the plug — when it
#: sits within this many seconds of the plug cut, the cut moves earlier to
#: include it (it reads as part of the outro block, and repeating it 11x in
#: one combined episode is the exact fatigue the trim exists to remove).
YOUTUBE_LEAD_WINDOW_SECONDS = 25.0
#: A WEAK-evidence cut (brand mention / disclosure only — no frame matched)
#: may never remove more than this much tail. The real outro block runs
#: ~17-45 s on every measured episode (median 36.8 s, p90 45.4 s across 207
#: frame-matched cuts, Aug 15 - Sep 3 2026); a bare "nerranetwork.com"
#: further up is BODY content — The DP Pod's Dispatch segment says "hit the
#: dispatch button on the show page at nerranetwork.com" every day, and on
#: 2026-08-30 the fallback cut 69 s: the Dispatch invitation, the hosts'
#: sign-off and "Do something about it" all went with the plug.
WEAK_EVIDENCE_MAX_TAIL_SECONDS = 60.0


# ---------------------------------------------------------------------------
# Edition registry
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class EditionSpec:
    """Everything one combined edition needs to know about itself."""

    edition_id: str
    slug: str
    name: str
    host: str
    language: str
    voice_id: str
    #: Fixed rundown order, operator-set. Current order 2026-10-13 (see the
    #: EDITIONS entry); the first was set 2026-08-21 after hearing Ep1.
    lineup: Tuple[str, ...]
    #: Lineup members that only publish on Mondays. Discovery is purely
    #: date-driven (a late Monday episode found on Tuesday still splices);
    #: this set only shapes the *expected* roster used by the ready gate.
    monday_only: frozenset
    feed_file: str
    guid_prefix: str
    episode_prefix: str
    r2_prefix: str
    digest_dir: str
    show_page: str
    prompt_file: str
    channel_description: str
    channel_category: str = "News"
    channel_subcategory: str = "Daily News"
    channel_keywords: str = ""
    cover_url: str = ""
    #: Mira's field note (Aug 21 2026, operator-directed "share some
    #: interesting daily news to develop her voice"): one short
    #: web-search-grounded item of HER OWN, spoken at the episode's
    #: midpoint under its own chapter. Best-effort — any failure or an
    #: unverifiable day skips the segment entirely, never filler.
    daily_find: bool = True
    find_prompt_file: str = ""
    #: Below this many available segments the build refuses to publish —
    #: a two-show "network edition" misrepresents the product.
    min_segments: int = 4
    #: Lineup members on a single weekday OTHER than Monday (Oct 2 2026,
    #: when every English show joined the lineup): slug -> weekday (0 =
    #: Monday … 6 = Sunday). Like ``monday_only`` this shapes only the
    #: EXPECTED roster; a late episode found on another day still splices.
    weekday_only: Mapping[str, int] = field(default_factory=dict)
    #: Oct 9 2026: the edition posts its title and rundown link to X from
    #: the network account; the secrets are NERRANETWORK_X_* (engine.x_post)
    #: and an unset prefix is a logged skip recorded in the metrics.
    x_env_prefix: str = "NERRANETWORK_X_"


EDITIONS: Dict[str, EditionSpec] = {
    "en": EditionSpec(
        edition_id="en",
        slug="nerra_daily",
        name="Nerra Daily",
        host="Mira",
        language="en",
        voice_id=MIRA_VOICE_ID,
        lineup=(
            # Operator-set rundown (2026-10-13), replacing the Aug 21 lead
            # six and the Oct 2 cohort placement: the flagships, Top World,
            # the markets pair, the local and health shows, Offshore North,
            # AI Chips, the narrative and explainer shows, the weeklies with
            # DP Pod among them, then Omni View and the five regional desks
            # to close. Shows absent on a given day (Monday-only and
            # single-weekday shows, skips) simply drop out of the order.
            # Oct 17 2026 (operator): Vancouver Daily News keeps its local
            # 05:15 Pacific slot (08:15 ET) and is NOT in the 7 AM Eastern
            # edition; members can still choose it in Nerra Personal
            # (engine.personal_edition.PERSONAL_EXTRA_SHOW_SLUGS).
            "spacex",
            "tesla",
            "planetterrian",
            "models_agents",
            "fascinating_frontiers",
            "omni_view_world",
            "mag7",
            "modern_investing",
            "longevity",
            "peptides",
            "offshore_north",
            "ai_chips",
            "first_principles",
            "unintended_consequences",
            "prediction_markets",
            "models_agents_beginners",
            "collingwood",
            "env_intel",
            "dp_pod",
            "omni_view",
            "omni_view_north_america",
            "omni_view_europe",
            "omni_view_asia_pacific",
            "omni_view_africa_mideast",
            "omni_view_latam",
        ),
        monday_only=frozenset({"env_intel", "offshore_north", "dp_pod"}),
        weekday_only={"longevity": 2, "peptides": 3, "collingwood": 4},
        feed_file="nerra_daily_podcast.rss",
        guid_prefix="nerra-daily",
        episode_prefix="Nerra_Daily",
        r2_prefix="nerra_daily",
        digest_dir="digests/nerra_daily",
        show_page="nerra-daily.html",
        prompt_file="shows/prompts/nerra_daily_links.txt",
        channel_description=(
            "The whole Nerra Network in one daily listen. Mira — the AI "
            "documentarian who hosts The Age of AI — anchors every English "
            "show the network published today: Tesla, SpaceX, AI, markets, "
            "world news, science, big ideas and good news. Each "
            "segment is the full episode; Mira adds the through-line."
        ),
        channel_keywords=(
            "daily news, tech news, Tesla, SpaceX, AI, investing, science, "
            "podcast network, daily briefing, Nerra Network"
        ),
        cover_url="https://nerranetwork.com/assets/covers/nerra-daily.jpg",
        find_prompt_file="shows/prompts/nerra_daily_find.txt",
    ),
}


def edition(edition_id: str) -> EditionSpec:
    try:
        return EDITIONS[edition_id]
    except KeyError:
        raise KeyError(
            f"unknown edition '{edition_id}' — known: {', '.join(sorted(EDITIONS))}"
        )


# ---------------------------------------------------------------------------
# Segment discovery
# ---------------------------------------------------------------------------

_OP3_RE = re.compile(r"^https?://op3\.dev/e/", re.IGNORECASE)
_EP_TITLE_RE = re.compile(r"^\s*(?:Ep|Episode|Выпуск)\s*\d+\s*[:—-]\s*", re.IGNORECASE)


def strip_op3(url: str) -> str:
    """Return the bare enclosure URL (OP3 redirector prefix removed)."""
    if not url:
        return url
    stripped = _OP3_RE.sub("", url)
    if stripped != url and not stripped.startswith("http"):
        stripped = "https://" + stripped
    return stripped


def hook_from_title(episode_title: str) -> str:
    """``"Ep 578: <hook>"`` -> ``"<hook>"`` (title unchanged when unlabeled)."""
    return _EP_TITLE_RE.sub("", episode_title or "").strip()


@dataclass
class Segment:
    """One show's already-published episode, as the edition sees it."""

    slug: str
    show_name: str
    episode_num: int
    episode_title: str
    hook: str
    date: str
    audio_url: str
    content: str
    digest_dir: Path
    transcript_path: Optional[Path]
    music_intro_offset: float
    #: Filled in during assembly:
    cut_final_seconds: Optional[float] = None
    cut_kind: str = ""
    #: ``"frame"`` | ``"youtube_lead"`` for a ``promo`` cut (see
    #: :func:`find_promo_cut`) — a rising youtube_lead share means the
    #: frame words are going missing upstream (model or Whisper).
    cut_anchor: str = ""
    duration_seconds: Optional[float] = None


def _summaries_entries(summaries_path: Path) -> List[dict]:
    if not summaries_path.exists():
        return []
    try:
        data = json.loads(summaries_path.read_text(encoding="utf-8")) or {}
    except (json.JSONDecodeError, OSError):
        logger.warning("unreadable summaries file: %s", summaries_path)
        return []
    if isinstance(data, dict):
        return [e for e in data.get("summaries", []) if isinstance(e, dict)]
    if isinstance(data, list):
        return [e for e in data if isinstance(e, dict)]
    return []


def _transcript_path_for(digest_dir: Path, audio_url: str) -> Optional[Path]:
    """The committed Whisper transcript sits beside the digest, named after
    the MP3: ``<basename>_transcript.json``."""
    basename = strip_op3(audio_url).rsplit("/", 1)[-1]
    if not basename.endswith(".mp3"):
        return None
    candidate = digest_dir / (basename[: -len(".mp3")] + "_transcript.json")
    return candidate if candidate.exists() else None


def skip_marker_path(digest_dir: Path, target_date: _dt.date) -> Path:
    """``digests/<show>/.skip_YYYYMMDD.json`` — the marker ``run_show.py``
    writes on every graceful skip (insufficient articles, thin script,
    empty narrative queue, claims-gate block) and run-show.yml commits
    (its "Commit skip state" step runs on every ``skipped == true``)."""
    return digest_dir / f".skip_{target_date:%Y%m%d}.json"


def read_skip_marker(digest_dir: Path, target_date: _dt.date) -> Optional[dict]:
    """The committed skip marker for *target_date*, or None."""
    path = skip_marker_path(digest_dir, target_date)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8")) or {}
    except (OSError, json.JSONDecodeError):
        return {"reason": "unreadable_marker"}
    return data if isinstance(data, dict) else {"reason": "unreadable_marker"}


@dataclass
class Lineup:
    """One day's discovery result."""

    segments: List[Segment]
    #: Expected today, not published, and NOT known to have skipped — the
    #: ready gate waits for these (until the end of the 06:50 Eastern hold).
    missing: List[str]
    #: Expected today, not published, and carrying a committed skip marker
    #: for the date: ``[{"slug", "reason"}]``. The gate does not wait for
    #: them — a show that told the network it skipped is never going to
    #: publish before the hold ends, and waiting cost every listener four
    #: hours on 2026-08-30 (12:41) and 2026-09-03 (12:09) against ~08:13
    #: on a complete day.
    skipped: List[dict]


def discover_lineup(
    spec: EditionSpec,
    root: Path,
    target_date: _dt.date,
    *,
    config_loader=None,
    include_members: bool = False,
) -> Lineup:
    """Find every lineup show with an episode dated *target_date*.

    *include_members* (Oct 13 2026, ``engine.access``): the Nerra Personal
    builder passes True and a members-only episode (``members/episodes.json``,
    audio in the private bucket) becomes a segment like any other. Nerra
    Daily — a public feed — passes nothing and NEVER splices one; a show
    whose day was members-only is reported under ``skipped`` (reason
    ``members_only``) so the ready gate does not wait for it.

    ``missing`` covers only shows *expected* that day (weekday-aware) — a
    Monday-only show absent on a Wednesday is not missing, but its episode
    IS spliced if one happens to carry today's date (late publish). An
    expected show whose committed ``.skip_<date>.json`` marker exists is
    reported under ``skipped`` instead, so the ready gate stops waiting.
    """
    if config_loader is None:
        from engine.config import load_config as config_loader  # noqa: PLC0415

    date_str = target_date.isoformat()
    expected = set(expected_slugs(spec, target_date))
    segments: List[Segment] = []
    missing: List[str] = []
    skipped: List[dict] = []

    for slug in spec.lineup:
        try:
            cfg = config_loader(str(root / "shows" / f"{slug}.yaml"))
        except Exception as exc:  # noqa: BLE001 — one bad YAML must not sink the edition
            logger.warning("could not load config for %s: %s", slug, exc)
            if slug in expected:
                missing.append(slug)
            continue
        summaries_path = root / cfg.publishing.summaries_json
        entry = next(
            (e for e in _summaries_entries(summaries_path) if e.get("date") == date_str),
            None,
        )
        members_entry = None
        if entry is None or not entry.get("audio_url"):
            from engine import access as _access  # noqa: PLC0415

            members_entry = _access.members_entry_for(summaries_path.parent,
                                                      target_date)
            try:
                gated_today = not _access.is_public_on(cfg, target_date)
            except ValueError:
                gated_today = True  # an unreadable mode is never public
            if include_members and members_entry and members_entry.get("audio_url"):
                entry = members_entry
            elif members_entry or gated_today:
                if slug in expected:
                    skipped.append({"slug": slug, "reason": "members_only"})
                continue
        if entry is None or not entry.get("audio_url"):
            if slug in expected:
                marker = read_skip_marker(summaries_path.parent, target_date)
                if marker is not None:
                    skipped.append({
                        "slug": slug,
                        "reason": str(marker.get("reason") or "unknown"),
                    })
                else:
                    missing.append(slug)
            continue
        digest_dir = summaries_path.parent
        if entry is members_entry:
            from engine.access import members_dir as _members_dir  # noqa: PLC0415

            digest_dir = _members_dir(digest_dir)
        audio_url = strip_op3(str(entry["audio_url"]))
        title = str(entry.get("episode_title") or "")
        segments.append(
            Segment(
                slug=slug,
                show_name=cfg.name or slug,
                episode_num=int(entry.get("episode_num") or 0),
                episode_title=title,
                hook=hook_from_title(title),
                date=date_str,
                audio_url=audio_url,
                content=str(entry.get("content") or ""),
                digest_dir=digest_dir,
                transcript_path=_transcript_path_for(digest_dir, audio_url),
                # Raw-voice-track time -> final-MP3 time. The mixer shifts
                # the voice by ``voice_intro_delay`` ONLY (engine/audio.py's
                # delayed-intro branch; engine/config.py documents it) —
                # ``intro_duration`` is music played UNDER the cold open,
                # not before it, and every show pins delay 0.0. Adding
                # intro_duration here landed every cut 3 s late and leaked
                # the plug's opening words into the edition (caught in the
                # 2026-08-21 review — verified against Ep578: final 563.1 s
                # = raw 533.1 s + 30 s outro + 0 s shift).
                music_intro_offset=float(cfg.audio.voice_intro_delay or 0.0),
            )
        )
    return Lineup(segments=segments, missing=missing, skipped=skipped)


def discover_segments(
    spec: EditionSpec,
    root: Path,
    target_date: _dt.date,
    *,
    config_loader=None,
    include_members: bool = False,
) -> Tuple[List[Segment], List[str]]:
    """``(segments_in_lineup_order, missing_slugs)`` — the original
    two-tuple shape (``build_personal_feeds`` and the tests unpack it).
    ``missing`` excludes shows with a committed skip marker for the date;
    use :func:`discover_lineup` when the skipped list is needed."""
    lineup = discover_lineup(spec, root, target_date, config_loader=config_loader,
                             include_members=include_members)
    return lineup.segments, lineup.missing


def expected_slugs(spec: EditionSpec, target_date: _dt.date) -> List[str]:
    """The roster the ready gate waits for on *target_date* (Monday adds
    the Monday weeklies, the other weeklies land on their own weekday;
    every other lineup show is daily)."""
    weekday = target_date.weekday()
    out: List[str] = []
    for slug in spec.lineup:
        if slug in spec.monday_only and weekday != 0:
            continue
        only = spec.weekday_only.get(slug)
        if only is not None and only != weekday:
            continue
        out.append(slug)
    return out


#: Release clock (Oct 17 2026, operator-directed): the edition is out by
#: 7:00 AM Eastern (4:00 AM Pacific), after every edition show of the morning
#: has finished. Oct 8 2026 had set 8:00 AM Pacific; the schedule now runs on
#: Eastern wall time end to end (the scheduler Worker's SLOT_TZ), with Top
#: World — the edition's last show — starting at 06:10 ET and landing its
#: audio ~15-20 minutes later. The gate opens at ``RELEASE_EASTERN`` because a
#: build takes 6-7 minutes (Oct 2026 runs). It reads Eastern wall time, never
#: a UTC hour, so the release does not move an hour on 1 November and in
#: March: 06:35 is 10:35 UTC under EDT and 11:35 UTC under EST.
#:
#: Before the release the gate always waits, even when the slate is
#: complete — the old rule built the moment the last show landed (09:47 to
#: 13:36 UTC across Sep 23 - Oct 7) and on Oct 7 shipped without Fascinating
#: Frontiers, First Principles and SpaceX, whose pushes were still stuck.
#: At the release it builds once every expected show has published or
#: skipped. A show still missing is waited for until ``HOLD_UNTIL_EASTERN``
#: (a straggler that lands in the hold triggers the build through the
#: workflow_run event), and past that the edition builds with whatever
#: exists: a run that failed outright leaves no marker, so without a limit
#: it would hold the edition for the whole network forever.
EDITION_TZ = "America/New_York"
RELEASE_EASTERN = (6, 35)
HOLD_UNTIL_EASTERN = (6, 50)


def _edition_clock(target_date: _dt.date, hm: Tuple[int, int]) -> _dt.datetime:
    """*hm* on *target_date*, on the edition's (Eastern) wall clock."""
    from zoneinfo import ZoneInfo

    return _dt.datetime.combine(
        target_date, _dt.time(hm[0], hm[1]), tzinfo=ZoneInfo(EDITION_TZ))


def release_window(target_date: _dt.date) -> Tuple[_dt.datetime, _dt.datetime]:
    """(release, hold-until) for *target_date*, as aware UTC datetimes."""
    return (_edition_clock(target_date, RELEASE_EASTERN).astimezone(_dt.timezone.utc),
            _edition_clock(target_date, HOLD_UNTIL_EASTERN).astimezone(_dt.timezone.utc))


#: Oct 23 2026: re-runs wait. The xAI account ran out of credit mid-slate and
#: the failed shows were re-run hours after the hold; the FIRST re-run to land
#: woke the gate, which, past the hold, built with whatever had landed — Ep064
#: shipped with 6 of 15 segments while nine re-runs were still generating. A
#: roster show still missing whose run-show run started AFTER the hold, and
#: has not yet reached its own wake step, is waited for: that step is
#: ``if: always()``, so the run wakes the gate again however it ends. A
#: morning straggler (its run started before the hold) is not, so the
#: 7:00 ET release is unchanged.
RUN_SHOW_JOB_PREFIX = "run ("
WAKE_STEP = "Wake the Nerra Daily gate"
#: A run older than this is not waited for (the show run's hard kill is
#: 80 minutes; a queued-forever run must never hold the edition).
RERUN_MAX_AGE = _dt.timedelta(hours=3)


def _parse_github_time(value) -> Optional[_dt.datetime]:
    try:
        return _dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def rerunning_shows(
    runs: Iterable[Mapping],
    missing: Iterable[str],
    *,
    hold_until: _dt.datetime,
    now_utc: _dt.datetime,
) -> List[str]:
    """Missing roster shows whose run started after *hold_until* and will
    still wake the gate.

    *runs* are run-show workflow runs (GitHub's run objects), each carrying
    its ``jobs`` list. A run whose show job does not exist yet (its gate job
    is still deciding) names no show and is not waited for.
    """
    missing = set(missing)
    found = set()
    for run in runs:
        if run.get("status") == "completed":
            continue
        created = _parse_github_time(run.get("created_at"))
        if created is None or created < hold_until or now_utc - created > RERUN_MAX_AGE:
            continue
        for job in run.get("jobs") or []:
            name = str(job.get("name") or "")
            if not name.startswith(RUN_SHOW_JOB_PREFIX) or job.get("status") == "completed":
                continue
            slug = name[len(RUN_SHOW_JOB_PREFIX):].rstrip(")").strip()
            if slug not in missing:
                continue
            woke = any(s.get("name") == WAKE_STEP and s.get("status") in ("in_progress", "completed")
                       for s in job.get("steps") or [])
            if not woke:
                found.add(slug)
    return sorted(found)


def ready_decision(
    *,
    now_utc: _dt.datetime,
    target_date: _dt.date,
    expected: int,
    landed: int,
    skipped: int,
    min_segments: int,
    rerunning: Sequence[str] = (),
) -> Tuple[str, str]:
    """``("build", why)`` or ``("wait", why)`` for the ``--when-ready`` gate.

    *expected* is the day's roster size, *landed* how many of it have an
    episode, *skipped* how many carry a committed skip marker (they are
    accounted for, not waited on). *rerunning* names the missing roster
    shows with a run started after the hold that has not yet woken the gate
    (``rerunning_shows``); past the hold the gate waits for them, because
    each of those runs wakes it again when it ends. Pure so the rule is
    testable.
    """
    release, hold_until = release_window(target_date)
    accounted = landed + skipped
    tally = f"{accounted}/{expected}"
    rel = "%02d:%02d" % RELEASE_EASTERN
    hold = "%02d:%02d" % HOLD_UNTIL_EASTERN
    if now_utc < release:
        return "wait", f"holding for the {rel} Eastern release ({tally} accounted so far)"
    if expected and accounted >= expected:
        return "build", f"every expected show has published or skipped ({tally})"
    if now_utc >= hold_until:
        if rerunning:
            return "wait", (f"{tally} accounted — {', '.join(sorted(rerunning))} "
                            "re-running after the hold; each run wakes the gate when it ends")
        # build_edition still refuses an edition under spec.min_segments;
        # the gate's job is only to stop waiting.
        return "build", f"hold ended at {hold} Eastern — building with {tally} accounted"
    return "wait", (f"{tally} accounted — holding for the stragglers until "
                    f"{hold} Eastern")


# ---------------------------------------------------------------------------
# Promo-cut detection (transcript word timestamps)
# ---------------------------------------------------------------------------

# Anchored on the four rotating frames in engine.network_promo, with the
# brand token fuzzy (Whisper spellings observed in committed transcripts:
# Nerra / Nera / Narra / Narrow / NERA, and glued to the noun — "narenetwork"
# on DP Pod Ep058, 2026-09-05 — so the brand/network gap is optional). Order does not imply priority —
# the earliest match in the tail window wins.
# Sep 9 2026: Whisper heard "part of A Nerra network" (Unintended
# Consequences Ep110) — the article is fuzzy too, or the frame falls to the
# weak brand-mention fallback that has cut real content before.
# Sep 14 2026: and sometimes no article at all — "this show is part of
# Narrow Network" (Planetterrian Ep183) — so the article is optional.
_PRIMARY_PROMO_PATTERNS = [
    re.compile(r"\b(?:and\s+)?before you go\s+this show is part of (?:(?:the|a|an)\s+)?\w+\s*network\b"),
    # Oct 28 2026: Whisper lost the network's name altogether — "And before
    # you go, this show is part of the | cast on tech, science, and
    # markets" (SpaceX Ep142) — so the frame's own opening clause anchors
    # it. "before you go" keeps it off the body's "before we go" teaser.
    re.compile(r"\b(?:and\s+)?before you go\s+this show is part of\b"),
    re.compile(r"\bthis show is part of (?:(?:the|a|an)\s+)?\w+\s*network\b"),
    # Whisper renders "our sister show SpaceX Daily" as "sister shows spacex"
    # and "sisters show space x" (both observed on DP Pod / First Principles
    # transcripts) — the singular-only form missed the frame entirely and
    # handed the cut to the weak brand-mention fallback. Sep 14 2026:
    # "our sister's show" (Unintended Consequences Ep115) tokenizes to
    # "sister s show" — the possessive is absorbed too.
    re.compile(r"\bone more thing\b(?:\s+\w+){0,14}?\s+sisters?(?:\s+s)?\s+shows?\b"),
    # Oct 6 2026: the model dropped "One more thing" and wrote "if you LIKE
    # today's episode, our sister show…" (Omni View Asia Pacific Ep014), so
    # the frame's own second clause is an anchor too.
    re.compile(r"\bif you (?:liked|like|enjoyed|enjoy) today\s*s? episode\s+our sisters?(?:\s+s)?\s+shows?\b"),
    re.compile(r"\bquick tip from the network\b"),
    # Oct 29 2026: Whisper dropped the article — "This show comes to you
    # from Narin Network" (AI Chips Ep038) — so the article is optional, as
    # in frame 1.
    re.compile(r"\bthis show comes to you from (?:(?:the|a|an)\s+)?\w+\s*network\b"),
]
#: The YouTube CTA that immediately precedes the plug on most shows. It is
#: SCRIPTED text (``engine.intros._maybe_append_youtube_cta`` appends it to
#: the closing, and ``engine.pipeline`` appends the network plug right after
#: it), so it is frame-grade evidence of where the outro block starts, not a
#: brand mention. Sep 17 2026: two transcripts in one week had the CTA but
#: no frame — the model dropped the sibling sentence of frame 2 on Modern
#: Investing Ep171 (only "It's one of the Nerra Network's daily briefings"
#: survived), and Whisper transcribed nothing for the 22 s of DP Pod Ep069
#: that carried "Quick tip from the network" (the audio has it; a local
#: re-run hears it) — and Whisper wrote "rather watch THEN listen" there.
_YOUTUBE_LEAD_PATTERN = re.compile(
    r"\b(?:and\s+)?if you(?:\s+\w+){0,2}\s+rather watch th[ae]n listen\b"
)
#: The platform ask (``engine.intros._PLATFORM_ASKS``, Oct 1 2026) is two
#: scripted sentences spoken on alternate days BEFORE the network frame. Nov
#: 3 2026: the cut anchored on the frame, so 10 of Nerra Daily Ep074's 17
#: seams kept "A rating on Apple Podcasts or Spotify takes ten seconds…" —
#: ten rating asks in one edition. When the ask sits just before the frame
#: cut, the cut moves to the ask (frame-grade: the words are the pipeline's
#: own). Whisper-tolerant on the numbers and the app names. Dec 12 2026:
#: Whisper wrote "Apple podcast" (Planetterrian Ep271), so the plural is
#: optional; the segment had fallen to the disclosure-only trim.
_PLATFORM_ASK_PATTERN = re.compile(
    r"\b(?:if this show earns a place in your day\b"
    r"|follow it in your podcast app so the next episode\b"
    r"|(?:a\s+)?rating on apple podcasts? or spotify takes (?:ten|10) seconds\b)"
)
PLATFORM_ASK_WINDOW_SECONDS = 25.0
#: A cut anchored on the YouTube CTA alone (no frame matched after it) may
#: never remove more than this much tail. The CTA is scripted only inside
#: the closing, but the ceiling keeps a mid-episode "rather watch than
#: listen" (none observed) from ever cutting body content.
YOUTUBE_LEAD_MAX_TAIL_SECONDS = 60.0
#: Dec 2 2026: since the one-ask closing (``engine.closing_tail``, Dec 1)
#: most English episodes carry NO rotating frame — the tail is the sign-off,
#: ONE ask (a platform ask, a sibling plug or a website-surface line) and the
#: disclosure. Unintended Consequences Ep191 (sibling day) fell to the
#: disclosure-only trim, so the plug would have aired inside Nerra Daily.
#: Each ask is the pipeline's own words, so its opening is frame-grade
#: evidence when the disclosure or a brand mention follows it and the cut
#: removes no more than :data:`ONE_ASK_MAX_TAIL_SECONDS`.
ONE_ASK_MAX_TAIL_SECONDS = 45.0


def _one_ask_patterns() -> List[re.Pattern]:
    pats = [
        # Dec 21 2026: Whisper heard a filler word across the comma —
        # "If you want another show, So try First Principles Daily"
        # (Models & Agents Ep264) — and the segment fell to the
        # disclosure-only trim with the plug inside Nerra Daily.
        re.compile(r"\bif you want another show\s+(?:(?:so|then|and|to)\s+)?try\b"),
        _PLATFORM_ASK_PATTERN,
        # SpaceX keeps its Ask A end-sting as its one ask (Dec 1;
        # ``engine.intros.SPACEX_ASK_A_END_STING``). Whisper writes the
        # name "SpaceX" or "Space X".
        re.compile(r"\bif space\s?x daily helps you stay curious\b"),
        # A sister-brand read takes the ask's place on its episode; every one
        # opens on the same label (shows/contracts/sister_brands.yaml).
        re.compile(r"\bfrom the studio behind\s+(?:nerra|nera|narra|narrow|nare|narin)\b"),
        # Dec 6 2026: the surface lines' first four words are spoken
        # pipeline text, but Whisper broke both of that day's asks — "Prefer
        # reading. USING today's full write-up" (Models & Agents Ep256) and
        # "The DUE Positive Pod is the club" (Unintended Consequences Ep195)
        # — so both segments fell to the disclosure-only trim and aired
        # their ask inside Nerra Daily Ep108. The distinctive opening words
        # anchor alone; the disclosure must still follow within the tail.
        re.compile(r"\bprefer reading\b"),
        re.compile(r"\bthe\s+(?:do|due|dew|doo)\s+positive\s+pod\b"),
    ]
    try:
        from engine.network_promo import NETWORK_SURFACES
    except Exception:  # noqa: BLE001 - the matcher never fails on an import
        return pats
    seen = set()
    for surface in NETWORK_SURFACES:
        words = _CASED_TOKEN_RE.sub(" ", str(surface.get("spoken", ""))).split()[:4]
        key = " ".join(w.lower() for w in words)
        if len(words) == 4 and key not in seen:
            seen.add(key)
            pats.append(re.compile(
                r"\b" + r"\s+".join(_spoken_token_pattern(w) for w in words) + r"\b"
            ))
    return pats


#: Dec 29 2026: Whisper heard none of the sibling ask's lead — MAG 7
#: Ep098 aired "I'm Patrick in Vancouver, see you tomorrow. If you want
#: another show, try AI Chips and Data Centres Daily, the daily on
#: accelerators..." and the transcript reads "advice. I'm A.I. chips and
#: data centers daily, the daily on accelerators, ... free at
#: narennetwork.com", so no ask matched and the plug aired inside Nerra
#: Daily. The rest of the ask is pipeline text too: a sibling's tagline
#: (``engine.network_promo.ENGLISH_SHOWS``) followed by "free at" within the
#: tagline's own length. The unheard lead sits before it, so the cut backs
#: up to the last heard sentence end, never further than this.
SIBLING_BODY_MAX_BACKUP_SECONDS = 12.0
#: A sentence-ending word, never an initialism ("A.I.", "U.S.").
_SENTENCE_END_RE = re.compile(r"^[^.]*[A-Za-z0-9]{2,}[.!?][\"')\]]*$")


def _sibling_body_patterns() -> List[re.Pattern]:
    try:
        from engine.network_promo import ENGLISH_SHOWS
    except Exception:  # noqa: BLE001 - the matcher never fails on an import
        return []
    pats = []
    seen = set()
    for meta in ENGLISH_SHOWS.values():
        words = _CASED_TOKEN_RE.sub(" ", str(meta.get("tagline", ""))).split()
        if len(words) < 4:
            continue
        key = " ".join(w.lower() for w in words[:4])
        if key in seen:
            continue
        seen.add(key)
        pats.append(re.compile(
            r"\b" + r"\s+".join(_spoken_token_pattern(w) for w in words[:4])
            + r"(?:\s+\w+){0,%d}?\s+free\s+at\b" % (len(words) + 4)
        ))
    return pats


def _sibling_body_cut(
    transcript: dict, stream: List[Tuple[str, float, float]], window_start: float
) -> Optional[float]:
    """The cut for a sibling ask whose lead Whisper did not hear: just after
    the last sentence-ending word before the tagline, or None."""
    hits = [
        i for i in (_search_stream(stream, pat) for pat in _sibling_body_patterns())
        if i is not None and _outro_follows(stream, i)
    ]
    if not hits:
        return None
    anchor_start = stream[min(hits)][1]
    last_end: Optional[float] = None
    for seg in transcript.get("segments", []):
        for w in seg.get("words") or []:
            start = float(w.get("start", 0.0) or 0.0)
            end = float(w.get("end", 0.0) or 0.0)
            if start < window_start or start >= anchor_start:
                continue
            if _SENTENCE_END_RE.search(str(w.get("word", "")).strip()):
                last_end = end
    if last_end is None or anchor_start - last_end > SIBLING_BODY_MAX_BACKUP_SECONDS:
        return None
    return max(0.0, last_end + 0.03)


_CASED_TOKEN_RE = re.compile(r"[^A-Za-z0-9]+")


def _spoken_token_pattern(word: str) -> str:
    """Regex for one surface-line word as Whisper writes it back.

    Dec 8 2026: the data-hub line opens "Live dashboards — TSLA, SpaceX";
    the TTS script spells the ticker "T S L A" and Whisper wrote "T-S-L-A"
    (Omni View Ep259), so a literal ``tsla`` token never matched and the
    segment fell to the disclosure-only trim with the plug left inside
    Nerra Daily. An all-caps acronym matches spelled or glued, and a
    CamelCase brand ("SpaceX") matches with or without the space."""
    low = word.lower()
    if len(word) >= 2 and word.isalpha() and word.isupper():
        return r"\s*".join(map(re.escape, low))
    parts = re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", word)
    if len(parts) > 1 and "".join(parts).lower() == low:
        return r"\s?".join(re.escape(p.lower()) for p in parts)
    return re.escape(low)


#: Weaker evidence, used only when no frame matched.
_NETWORK_MENTION_PATTERN = re.compile(r"\b(?:nerra|nera|narra|narrow|nare|narin)\s*network\b")
#: Patrick's line ("used AI voice synthesis of my voice") and Mira's
#: (``run_show`` "{host} is an AI host. This episode is AI voice synthesis").
#: Dec 29 2026: Whisper wrote "A.I." (MAG 7 Ep098), which the word stream
#: reads as "a i", so the letters may stand apart.
_DISCLOSURE_PATTERN = re.compile(r"\bthis episode (?:used|is) a\s?i voice synthesis\b")

_TOKEN_CLEAN_RE = re.compile(r"[^a-z0-9]+")


def _word_stream(transcript: dict, min_start: float) -> List[Tuple[str, float, float]]:
    """Flatten transcript words at/after *min_start* into normalized
    ``(token, start, end)`` triples. A word like ``"NERANetwork.com"``
    expands to multiple tokens sharing one timing. Segments without word
    data fall back to segment-granularity timing."""
    stream: List[Tuple[str, float, float]] = []
    for seg in transcript.get("segments", []):
        seg_start = float(seg.get("start", 0.0) or 0.0)
        seg_end = float(seg.get("end", 0.0) or 0.0)
        if seg_end < min_start:
            continue
        words = seg.get("words") or []
        if words:
            source = [
                (
                    str(w.get("word", "")),
                    float(w.get("start", seg_start) or 0.0),
                    float(w.get("end", seg_end) or 0.0),
                )
                for w in words
            ]
        else:
            source = [(t, seg_start, seg_end) for t in str(seg.get("text", "")).split()]
        for raw, start, end in source:
            if start < min_start:
                continue
            for token in _TOKEN_CLEAN_RE.sub(" ", raw.lower()).split():
                stream.append((token, start, end))
    return stream


def _search_stream(
    stream: List[Tuple[str, float, float]], pattern: re.Pattern
) -> Optional[int]:
    """Index into *stream* of the earliest *pattern* match, or None."""
    if not stream:
        return None
    joined_parts: List[str] = []
    offsets: List[int] = []
    pos = 0
    for token, _start, _end in stream:
        offsets.append(pos)
        joined_parts.append(token)
        pos += len(token) + 1
    joined = " ".join(joined_parts)
    m = pattern.search(joined)
    if not m:
        return None
    return max(bisect.bisect_right(offsets, m.start()) - 1, 0)


def _cut_before(stream: List[Tuple[str, float, float]], idx: int) -> float:
    """The cut point just before token *idx*: padded back from the match
    but never into the previous word — a sign-off's final syllable must
    survive the trim intact."""
    start = stream[idx][1]
    cut = start - PROMO_CUT_PAD_SECONDS
    if idx > 0:
        prev_end = stream[idx - 1][2]
        cut = max(cut, min(prev_end + 0.03, start - 0.02))
    return max(0.0, cut)


def find_promo_cut(transcript: dict) -> Optional[dict]:
    """Locate where the appended network-outro block begins on the RAW
    voice track. Returns ``{"raw_seconds", "kind"}`` or ``None``.

    ``kind`` is ``"promo"`` (a frame matched — plug + surface plug + AI
    disclosure all fall after the cut), ``"network_mention"`` (fuzzy brand
    mention only — cut at the containing sentence's segment start), or
    ``"disclosure"`` (only the AI-disclosure line found — the mildest trim).
    ``anchor`` names what a ``"promo"`` cut landed on: ``"frame"`` (one of
    the rotating plug frames) or ``"youtube_lead"`` (the scripted "rather
    watch than listen" call-out, with the disclosure or a brand mention
    behind it — the frame words were dropped by the model or by Whisper)
    or ``"one_ask"`` (the Dec 1 one-ask closing: a platform, sibling or
    surface ask with the disclosure or a brand mention behind it).
    """
    duration = float(transcript.get("duration") or 0.0)
    if duration <= 0:
        return None
    window_start = max(0.0, duration - PROMO_SEARCH_WINDOW_SECONDS)
    stream = _word_stream(transcript, window_start)
    if not stream:
        return None

    cut: Optional[float] = None
    kind = ""
    anchor = ""
    primary_hits = [
        i for i in (
            _search_stream(stream, pat) for pat in _PRIMARY_PROMO_PATTERNS
        ) if i is not None
    ]
    lead_idx = _search_stream(stream, _YOUTUBE_LEAD_PATTERN)
    ask_idx = _search_stream(stream, _PLATFORM_ASK_PATTERN)
    includes_ask = False
    if primary_hits:
        idx = min(primary_hits)
        kind, anchor = "promo", "frame"
        if (
            lead_idx is not None
            and 0 < stream[idx][1] - stream[lead_idx][1] <= YOUTUBE_LEAD_WINDOW_SECONDS
        ):
            idx = lead_idx
        if (
            ask_idx is not None
            and 0 < stream[idx][1] - stream[ask_idx][1] <= PLATFORM_ASK_WINDOW_SECONDS
        ):
            idx = ask_idx
            includes_ask = True
        cut = _cut_before(stream, idx)
    elif lead_idx is not None and _outro_follows(stream, lead_idx):
        # No frame words, but the scripted YouTube call-out is there with
        # the outro's remaining evidence behind it: the block starts on
        # the call-out. Frame-grade — the words are the pipeline's own.
        candidate = _cut_before(stream, lead_idx)
        if duration - candidate <= YOUTUBE_LEAD_MAX_TAIL_SECONDS:
            cut, kind, anchor = candidate, "promo", "youtube_lead"
        else:
            logger.warning(
                "youtube-lead cut at %.1fs of %.1fs would remove %.0fs "
                "(> %.0fs ceiling) — treating the call-out as body content",
                candidate, duration, duration - candidate,
                YOUTUBE_LEAD_MAX_TAIL_SECONDS,
            )
    if cut is None:
        ask_hits = [
            i for i in (_search_stream(stream, pat) for pat in _one_ask_patterns())
            if i is not None
            and duration - _cut_before(stream, i) <= ONE_ASK_MAX_TAIL_SECONDS
            and _outro_follows(stream, i)
        ]
        if ask_hits:
            cut, kind, anchor = _cut_before(stream, min(ask_hits)), "promo", "one_ask"
    if cut is None:
        candidate = _sibling_body_cut(transcript, stream, window_start)
        if candidate is not None and duration - candidate <= ONE_ASK_MAX_TAIL_SECONDS:
            cut, kind, anchor = candidate, "promo", "one_ask"
    if cut is None:
        mention_idx = _search_stream(stream, _NETWORK_MENTION_PATTERN)
        if mention_idx is not None:
            # Back up to the start of the transcript segment containing the
            # mention so the cut lands on a sentence boundary, not mid-plug.
            mention = stream[mention_idx][1]
            seg_start = mention
            for seg in transcript.get("segments", []):
                s = float(seg.get("start", 0.0) or 0.0)
                e = float(seg.get("end", 0.0) or 0.0)
                if s <= mention <= e:
                    seg_start = s
                    break
            cut, kind = max(0.0, seg_start - PROMO_CUT_PAD_SECONDS), "network_mention"
            if duration - cut > WEAK_EVIDENCE_MAX_TAIL_SECONDS:
                # A brand mention this far from the end is body content
                # (an in-episode "at nerranetwork.com" call to action),
                # not the outro block. Drop to the mildest trim instead of
                # cutting real content on weak evidence.
                logger.warning(
                    "weak-evidence cut at %.1fs of %.1fs would remove %.0fs "
                    "(> %.0fs ceiling) — treating the mention as body content",
                    cut, duration, duration - cut, WEAK_EVIDENCE_MAX_TAIL_SECONDS,
                )
                cut, kind = None, ""
        if cut is None:
            disclosure_idx = _search_stream(stream, _DISCLOSURE_PATTERN)
            if disclosure_idx is not None:
                cut, kind = _cut_before(stream, disclosure_idx), "disclosure"

    if cut is None:
        return None
    if cut < duration * PROMO_MIN_FRACTION:
        logger.warning(
            "refusing promo cut at %.1fs of %.1fs (before the %d%% floor)",
            cut, duration, int(PROMO_MIN_FRACTION * 100),
        )
        return None
    hit = {"raw_seconds": round(cut, 2), "kind": kind}
    if anchor:
        hit["anchor"] = anchor
    if includes_ask:
        hit["includes_platform_ask"] = True
    return hit


def _outro_follows(stream: List[Tuple[str, float, float]], idx: int) -> bool:
    """True when the AI disclosure or a brand mention appears AFTER token
    *idx* — the evidence that what starts at *idx* is the outro block."""
    rest = stream[idx + 1:]
    return (
        _search_stream(rest, _DISCLOSURE_PATTERN) is not None
        or _search_stream(rest, _NETWORK_MENTION_PATTERN) is not None
    )


def load_transcript(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("unreadable transcript %s: %s", path, exc)
        return None


# ---------------------------------------------------------------------------
# ffmpeg command builders (pure — executed by the orchestrator)
# ---------------------------------------------------------------------------

def segment_trim_cmd(
    in_path: Path, out_path: Path, cut_final_seconds: Optional[float]
) -> List[str]:
    """Re-encode one published episode into a splice-ready segment,
    optionally trimmed at *cut_final_seconds* (final-MP3 timeline) with a
    short fade so the ducked music bed never hard-cuts."""
    from engine.audio import PUBLISHED_LOUDNESS

    # Nov 3 2026: every segment is levelled to the published -16 LUFS. A
    # segment that already sits there is unchanged in gain; a show that
    # shipped quiet (Unintended Consequences at -25 inside Ep074, a 9.7 LU
    # step into the next chapter) no longer makes the edition uneven.
    filters = [PUBLISHED_LOUDNESS]
    # Nov 11 2026: the episode's own ID3 chapters never ride into a segment
    # (the edition writes its own list; engine.audio_chapters).
    cmd = ["ffmpeg", "-y", "-i", str(in_path), "-map_chapters", "-1"]
    if cut_final_seconds is not None:
        fade_start = max(0.0, cut_final_seconds - PROMO_FADE_SECONDS)
        cmd += ["-t", f"{cut_final_seconds:.2f}"]
        filters.insert(0, f"afade=t=out:st={fade_start:.2f}:d={PROMO_FADE_SECONDS}")
    cmd += ["-af", ",".join(filters)]
    return cmd + SEGMENT_ENCODE_ARGS + [str(out_path)]


def mira_piece_cmd(in_path: Path, out_path: Path) -> List[str]:
    """Process one raw Mira TTS piece to match the segments: the network's
    voice cleanup chain (the shows' own, ``engine.audio.voice_chain_filters``
    — declick at the strong setting her voice needs, denoise, compression,
    limiter), loudness to the -16 LUFS spec, breathing room either side,
    44.1 kHz stereo lossless.

    Oct 29 2026: her pieces had loudness only, and her raw Grok audio
    carried onset clicks and a hissier pause floor than any show's."""
    from engine.audio import voice_chain_filters

    filters = (
        voice_chain_filters(declick="strong")
        + ",loudnorm=I=-16:TP=-1.5:LRA=11,"
        "adelay=350:all=1,apad=pad_dur=0.45"
    )
    return (
        ["ffmpeg", "-y", "-i", str(in_path), "-af", filters]
        + SEGMENT_ENCODE_ARGS
        + [str(out_path)]
    )


# ---------------------------------------------------------------------------
# Chapters
# ---------------------------------------------------------------------------

def build_chapters(
    pieces: List[Tuple[str, float]], episode_title: str
) -> dict:
    """Podcasting 2.0 JSON Chapters from ``(title, duration_seconds)``
    pieces in splice order. Boundaries are exact (we performed the splice),
    unlike the per-show proportional estimates."""
    chapters = []
    cursor = 0.0
    for title, dur in pieces:
        start = round(cursor, 1)
        cursor += max(0.0, float(dur))
        chapters.append(
            {"startTime": start, "title": title, "endTime": round(cursor, 1)}
        )
    return {"version": "1.2.0", "chapters": chapters, "title": episode_title}


# ---------------------------------------------------------------------------
# Mira's links — prompt build, response parse, deterministic fallback
# ---------------------------------------------------------------------------

_MD_NOISE_RE = re.compile(r"[#*_`>\[\]]|\(https?://[^)]*\)")
_WS_RE = re.compile(r"\s+")

#: How many committed rundowns feed the do-not-repeat memory blocks below.
RECENT_MEMORY_EPISODES = 10


def _recent_rundowns(spec: EditionSpec, root: Path,
                     limit: int = RECENT_MEMORY_EPISODES) -> List[str]:
    """The last *limit* committed rundown .md files, oldest first."""
    digest_dir = root / spec.digest_dir
    if not digest_dir.exists():
        return []
    texts: List[str] = []
    for path in sorted(digest_dir.glob(f"{spec.episode_prefix}_Ep*_*.md"))[-limit:]:
        try:
            texts.append(path.read_text(encoding="utf-8"))
        except OSError:
            continue
    return texts


_DATE_TOKEN_RE = re.compile(
    r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|"
    r"January|February|March|April|May|June|July|August|September|October|"
    r"November|December|\d{1,2}(?:st|nd|rd|th)?|\d{4})\b,?"
)


_MONTHS = ("January|February|March|April|May|June|July|August|September|"
           "October|November|December")
_ORDINAL_WORD = (r"(?:(?:twenty|thirty)[- ])?(?:first|second|third|fourth|fifth|"
                 r"sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|thirteenth|"
                 r"fourteenth|fifteenth|sixteenth|seventeenth|eighteenth|"
                 r"nineteenth|twentieth|thirtieth)")
#: Oct 30 2026: Mira SPEAKS the date, and the rundown carries her words —
#: "October thirtieth, twenty twenty-six finds Nerra Daily…". The token
#: regex above saw only digits, so all ten of Ep062-071 opened on the same
#: spelled-date skeleton while the memory showed ten different strings.
#: A spelled ordinal counts only right after a month ("the first segment"
#: is not a date); a spelled year counts anywhere.
_SPELLED_DATE_RE = re.compile(
    rf"\b(?:{_MONTHS})\s+(?:the\s+)?{_ORDINAL_WORD}\b,?", re.IGNORECASE)
_SPELLED_YEAR_RE = re.compile(
    r"\b(?:twenty[- ]twenty|two thousand(?: and)?)(?:[- ](?:one|two|three|four|"
    r"five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
    r"sixteen|seventeen|eighteen|nineteen|twenty|thirty)(?:[- ](?:one|two|"
    r"three|four|five|six|seven|eight|nine))?)?\b,?", re.IGNORECASE)


def normalize_date_tokens(text: str) -> str:
    """Collapse weekday / month / day / year tokens to ``[date]`` so the
    sentence SKELETON is what the memory block shows. The first memory
    pass compared raw opening words, and the date is the first thing
    Mira says — so "Friday, August 28, 2026, opens Nerra Daily…" and
    "Saturday, August 29, 2026 opens Nerra Daily…" read as different
    lines to the model while being the same sentence (5 of the 9 post-fix
    editions converged on "<date> opens Nerra Daily")."""
    out = _SPELLED_DATE_RE.sub("[date]", text or "")
    out = _SPELLED_YEAR_RE.sub("[date]", out)
    out = _DATE_TOKEN_RE.sub("[date]", out)
    out = re.sub(r"(?:\[date\]\s*)+", "[date] ", out)
    out = re.sub(r"\[date\]\s+([.,;:])", r"[date]\1", out)
    return _WS_RE.sub(" ", out).strip()


def _first_prose_line(text: str) -> str:
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(("#", ">", "*", "|", "-", "[")):
            continue
        return s
    return ""


def recent_intro_openers(spec: EditionSpec, root: Path,
                         limit: int = RECENT_MEMORY_EPISODES,
                         words: int = 10) -> List[str]:
    """Opening words of recent editions' intros, date-normalized — data-side
    rotation memory (the DP Pod lever-memory pattern). All four launch
    editions opened "Good morning." because the model had no view of
    yesterday's opening; an instruction alone cannot fix what the model
    cannot see. Dates are collapsed to ``[date]`` so the successor tic
    ("<date> opens Nerra Daily") is visible as ONE repeated shape."""
    openers: List[str] = []
    for text in _recent_rundowns(spec, root, limit):
        first = _first_prose_line(text)
        if first:
            openers.append(normalize_date_tokens(" ".join(first.split()[:words])))
    return openers


def recent_signoff_openers(spec: EditionSpec, root: Path,
                           limit: int = RECENT_MEMORY_EPISODES,
                           words: int = 9) -> List[str]:
    """Opening words of recent sign-offs. The first memory pass covered
    only the intro; the sign-off converged instead — 7 of the 9 editions
    after it opened "Across these segments…" / "Across the reports…", and
    "thread" carried 7 of 14 closings (the successor tic the 2026-08-25
    ledger predicted)."""
    openers: List[str] = []
    for text in _recent_rundowns(spec, root, limit):
        m = re.search(r"^## Sign-off\s*\n+(.+)$", text, re.MULTILINE)
        if m:
            openers.append(" ".join(m.group(1).strip().split()[:words]))
    return openers


def recent_field_note_closers(spec: EditionSpec, root: Path,
                              limit: int = RECENT_MEMORY_EPISODES) -> List[str]:
    """The closing sentence of each recent field note. 10 of the 13 notes
    shipped ended on the same reflective skeleton — "It is the kind / sort
    of X that quietly Y" — because the prompt itself seeded "quietly"
    twice; the closer is where the model performs the register, so it is
    the sentence to show back."""
    closers: List[str] = []
    for text in _recent_rundowns(spec, root, limit):
        m = re.search(r"^## Mira's field note\s*\n+(.+)$", text, re.MULTILINE)
        if not m:
            continue
        sentences = re.split(r"(?<=[.!?])\s+", m.group(1).strip())
        if sentences and sentences[-1].strip():
            closers.append(sentences[-1].strip())
    return closers


def recent_field_note_topics(spec: EditionSpec, root: Path,
                             limit: int = RECENT_MEMORY_EPISODES,
                             words: int = 28) -> List[str]:
    """Compact topics of recent field notes, so Mira never re-discovers the
    same item two days running (the find prompt only excludes the DAY'S
    lineup — without this, nothing excludes her own recent notes)."""
    topics: List[str] = []
    for text in _recent_rundowns(spec, root, limit):
        m = re.search(r"^## Mira's field note\s*\n+(.+)$", text, re.MULTILINE)
        if m:
            topics.append(" ".join(m.group(1).strip().split()[:words]))
    return topics


#: Recent editions whose lineup headlines the field note must also avoid.
RECENT_LINEUP_EDITIONS = 3


def recent_lineup_hooks(spec: EditionSpec, root: Path,
                        limit: int = RECENT_LINEUP_EDITIONS) -> List[str]:
    """The segment headlines of the last few editions.

    Oct 16 2026: Ep057's field note was the Perseverance distance record —
    Fascinating Frontiers' hook the day before, and Ep056's own sign-off.
    The find prompt excluded only TODAY's lineup and Mira's own past notes,
    so yesterday's lead was still a "find"."""
    hooks: List[str] = []
    for text in _recent_rundowns(spec, root, limit):
        for m in re.finditer(r"^### [^\n—]+—\s*(.+)$", text, re.MULTILINE):
            hook = m.group(1).strip().rstrip("…").strip()
            if hook and hook not in hooks:
                hooks.append(hook)
    return hooks


def sanitize_spoken(text: str) -> str:
    """Make LLM output safe to hand to TTS: strip markdown residue, URLs
    (the spoken form 'nerranetwork.com' survives; bracketed link syntax
    does not) and collapse whitespace."""
    from engine.utils import strip_speech_tags  # noqa: PLC0415

    text = strip_speech_tags(text or "")
    text = _MD_NOISE_RE.sub("", text)
    return _WS_RE.sub(" ", text).strip()


def digest_excerpt(content_md: str, limit: int = 550) -> str:
    """A compact plain-text taste of a show's digest for the link prompt —
    headers/formatting stripped, first substantive prose kept."""
    lines = []
    for raw in (content_md or "").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "|", "---", "![", "**REAL-TIME")):
            continue
        line = _MD_NOISE_RE.sub("", line)
        lines.append(line)
        if sum(len(x) for x in lines) > limit:
            break
    text = _WS_RE.sub(" ", " ".join(lines)).strip()
    return text[:limit].rsplit(" ", 1)[0] if len(text) > limit else text


def build_links_prompt(
    spec: EditionSpec,
    root: Path,
    segments: List[Segment],
    target_date: _dt.date,
    aoai_today: Optional[dict],
) -> str:
    template = (root / spec.prompt_file).read_text(encoding="utf-8")
    lineup_lines = []
    for i, seg in enumerate(segments, 1):
        lineup_lines.append(
            f"{i}. {seg.show_name} — \"{seg.hook or seg.episode_title}\"\n"
            f"   Today's episode covers: {digest_excerpt(seg.content)}"
        )
    # Rotate how much of herself Mira brings, deterministically by date, so
    # a daily listener does not hear the identical self-framing every day.
    reflection = (
        "In the OPENING, briefly mention that you also host The Age of AI — "
        "the network's interview show where you, an AI, interview real people live — "
        "and one specific thing you hope that show achieves.",
        "In the SIGN-OFF, one short reflective line connecting something "
        "from today's episodes to your work hosting The Age of AI.",
        "Do not talk about The Age of AI today unless it published a new "
        "episode; just anchor the day.",
    )[target_date.toordinal() % 3]
    if aoai_today:
        aoai_block = (
            "A NEW episode of your own show, The Age of AI, published today: "
            f"\"{aoai_today.get('title', '')}\" with guest "
            f"{aoai_today.get('guest', '')}. Plug it warmly in the opening — "
            "it is your own interview, so genuine enthusiasm is honest — and "
            "tell listeners to find The Age of AI in their podcast app or at "
            "nerranetwork.com. Do not splice or summarize the interview."
        )
    else:
        aoai_block = "No new Age of AI episode today. " + reflection
    openers = recent_intro_openers(spec, root)
    recent_openers = ""
    if openers:
        recent_openers = (
            "Recent editions opened with these lines ([date] stands for "
            "whatever date was spoken — the date changes daily, the sentence "
            "shape must too). Today's intro must not reuse their opening "
            "words or repeat any of these sentence skeletons — vary the "
            "greeting itself, not just what follows it:\n"
            + "\n".join(f"- {o}" for o in openers)
        )
    signoffs = recent_signoff_openers(spec, root)
    recent_signoffs = ""
    if signoffs:
        recent_signoffs = (
            "Recent sign-offs opened with these lines. Today's sign-off must "
            "not reuse their opening words or their sentence shape:\n"
            + "\n".join(f"- {o}" for o in signoffs)
        )
    return template.format(
        date_spoken=target_date.strftime("%A, %B %-d, %Y"),
        weekday=target_date.strftime("%A"),
        segment_count=len(segments),
        handoff_count=max(0, len(segments) - 1),
        lineup_block="\n".join(lineup_lines),
        aoai_block=aoai_block,
        recent_openers=recent_openers,
        recent_signoffs=recent_signoffs,
        personal_ask=personal_ask_line(target_date),
    )


def personal_ask_line(target_date: _dt.date) -> str:
    """Dec 15 2026 (Nerra Personal review, proposal D): the weekly My Nerra
    ask in the sign-off, as a prompt line on one weekday and empty (the
    prompt byte-identical) on the other six. ⚠️ AUDIO, Saturdays."""
    from engine.brand import NERRA_DAILY_PERSONAL_ASK, NERRA_DAILY_PERSONAL_ASK_WEEKDAY

    if target_date.weekday() != NERRA_DAILY_PERSONAL_ASK_WEEKDAY:
        return ""
    return f"- {NERRA_DAILY_PERSONAL_ASK}\n"


def links_reply_problem(text: str, handoff_count: int) -> str:
    """Why :func:`parse_links_json` refused a reply, in a few words.

    Ep051 (2026-10-11) shipped the fallback and the log said only "unusable
    shape"; a truncated reply, a missing field and a short handoff list
    each need a different fix, so the warning names which one it was.
    """
    if not (text or "").strip():
        return "empty reply"
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return "no JSON object in the reply (truncated?)"
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as exc:
        return f"invalid JSON ({exc.msg} at char {exc.pos})"
    if not isinstance(data, dict):
        return "JSON is not an object"
    missing = [k for k in ("intro", "signoff") if not str(data.get(k, "")).strip()]
    if missing:
        return "missing " + " and ".join(missing)
    got = len([h for h in data.get("handoffs", []) or [] if str(h).strip()])
    if got < handoff_count:
        return f"{got} handoffs for {handoff_count} segments"
    return ""


def parse_links_json(text: str, handoff_count: int) -> Optional[dict]:
    """Extract ``{"intro", "handoffs", "signoff"}`` from an LLM reply.
    Returns None on any shape problem (caller falls back)."""
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    intro = sanitize_spoken(str(data.get("intro", "")))
    signoff = sanitize_spoken(str(data.get("signoff", "")))
    handoffs = [sanitize_spoken(str(h)) for h in data.get("handoffs", []) if str(h).strip()]
    if not intro or not signoff or len(handoffs) < handoff_count:
        return None
    raw_title = str(data.get("title", "") or "")
    title = validate_edition_title(raw_title)
    if not title:
        # Oct 5 2026: Ep046 shipped the lead show's clipped hook as its
        # title and nothing said why. Name what was refused (or that the
        # model sent none) so the next fallback can be diagnosed.
        logger.warning("Edition title %s — falling back to the lead hook",
                       f"rejected: {raw_title[:160]!r}" if raw_title.strip()
                       else "missing from the links reply")
    return {
        "intro": intro,
        "handoffs": handoffs[:handoff_count],
        "signoff": signoff,
        "title": title,
    }


#: Bounds for the LLM-written edition title (written metadata, never
#: spoken). "Ep NN: <Weekday> edition — " uses ~27 of the 100-char podcast
#: limit, so the day's headline gets ~70; below 20 chars it is a fragment.
EDITION_TITLE_MIN_CHARS = 20
EDITION_TITLE_MAX_CHARS = 72


def validate_edition_title(text: str) -> str:
    """Accept the model's one-line edition headline or return "" (the
    caller then falls back to the lead show's hook). Rejected: fragments,
    over-length lines, anything that names the edition or the weekday
    (the title template already carries both), markdown residue."""
    title = _WS_RE.sub(" ", _MD_NOISE_RE.sub("", text or "")).strip().strip("\"'")
    title = title.rstrip(" .")
    if not EDITION_TITLE_MIN_CHARS <= len(title) <= EDITION_TITLE_MAX_CHARS:
        return ""
    low = title.lower()
    if "nerra daily" in low or low.startswith("ep ") or "edition" in low:
        return ""
    if _DATE_TOKEN_RE.search(title) and re.search(
        r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b", title
    ):
        return ""
    return title


def spoken_hook(seg: "Segment") -> str:
    """The segment's hook as a complete sentence, for the spoken fallback.

    ``seg.hook`` comes from the feed title, which ``engine.titles`` clips
    to 100 characters with an ellipsis; Ep051 read eleven of them aloud
    ending mid-phrase. The full hook is the digest's opening blockquote,
    carried in the summaries ``content``. When it cannot be found the
    clipped tail is dropped at the last clause boundary instead.
    """
    hook = (seg.hook or seg.episode_title or "").strip()
    if not hook.endswith("…"):
        return hook
    stem = hook[:-1].rstrip()
    probe = re.sub(r"\W+", " ", stem).strip().lower()
    for line in (seg.content or "").splitlines():
        plain = _WS_RE.sub(" ", _MD_NOISE_RE.sub("", line.lstrip("> "))).strip()
        if plain and re.sub(r"\W+", " ", plain).strip().lower().startswith(probe):
            return plain
    for sep in (", ", "; ", " — ", " – ", ": "):
        if sep in stem:
            return stem.rsplit(sep, 1)[0].rstrip(" ,;:—–") + "."
    return stem.rstrip(" ,;:—–") + "."


def fallback_links(
    spec: EditionSpec, segments: List[Segment], target_date: _dt.date
) -> dict:
    """Deterministic minimal-announcer links used ONLY when the LLM call
    fails — every line still carries that day's real titles, so even the
    fallback is never two days identical."""
    date_spoken = target_date.strftime("%A, %B %-d")
    names = ", ".join(s.show_name for s in segments[:-1])
    intro = (
        f"This is {spec.name} for {date_spoken}. I'm {spec.host}, and this "
        f"is every English show the Nerra Network published today, in one "
        f"listen: {names}, and {segments[-1].show_name}. First up, "
        f"{segments[0].show_name}: {spoken_hook(segments[0])}"
    )
    handoffs = [
        f"Next on {spec.name}: {seg.show_name}. Today — "
        f"{spoken_hook(seg)}"
        for seg in segments[1:]
    ]
    signoff = (
        f"And that was the network's day. Every one of these shows has its "
        f"own feed, notes and archive at nerranetwork.com. I'm {spec.host} — "
        f"back tomorrow."
    )
    return {"intro": intro, "handoffs": handoffs, "signoff": signoff}


def build_find_prompt(
    spec: EditionSpec, root: Path, segments: List[Segment], target_date: _dt.date
) -> str:
    template = (root / spec.find_prompt_file).read_text(encoding="utf-8")
    titles = "\n".join(
        f"- {seg.show_name}: {seg.hook or seg.episode_title}" for seg in segments
    )
    topics = recent_field_note_topics(spec, root)
    recent_notes = ""
    if topics:
        recent_notes = (
            "Your recent field notes covered these items — today's find must "
            "overlap with none of them (a different subject, not the same "
            "story re-angled):\n" + "\n".join(f"- {t}" for t in topics)
        )
    lineup = recent_lineup_hooks(spec, root)
    if lineup:
        recent_notes += (
            ("\n\n" if recent_notes else "")
            + "The network ran these stories in its last few editions — today's "
            "find must not be any of them, re-angled or not:\n"
            + "\n".join(f"- {h}" for h in lineup)
        )
    closers = recent_field_note_closers(spec, root)
    if closers:
        recent_notes += (
            "\n\nYour recent field notes ENDED on these sentences. Today's "
            "closing sentence must share neither their shape nor their "
            "vocabulary:\n" + "\n".join(f"- {c}" for c in closers)
        )
    return template.format(
        date_spoken=target_date.strftime("%A, %B %-d, %Y"),
        lineup_titles=titles,
        recent_field_notes=recent_notes,
    )


def parse_find_text(text: str) -> Optional[str]:
    """Validate Mira's field-note output. None = skip the segment (the
    prompt's SKIP escape, an empty reply, or an implausible length —
    never publish filler)."""
    cleaned = sanitize_spoken(text or "")
    if not cleaned or "SKIP" in cleaned[:20].upper():
        return None
    words = len(cleaned.split())
    if not 30 <= words <= 140:
        logger.warning("field note rejected at %d words", words)
        return None
    return cleaned


def aoai_new_episode(root: Path, target_date: _dt.date) -> Optional[dict]:
    """A new Age of AI interview published on *target_date*, if any."""
    path = root / "digests" / "age_of_ai" / "summaries_age_of_ai.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8")) or {}
    except (OSError, json.JSONDecodeError):
        return None
    for ep in data.get("episodes", []):
        if isinstance(ep, dict) and ep.get("date") == target_date.isoformat():
            return ep
    return None


# ---------------------------------------------------------------------------
# Titles, descriptions, digest markdown
# ---------------------------------------------------------------------------

def edition_hook(target_date: _dt.date, segments: List[Segment],
                 edition_title: str = "") -> str:
    """``"<Weekday> edition — <headline>"`` — the edition's per-day hook,
    shared by the episode title, the chapters title and the digest's
    blockquote hook line.

    *edition_title* is the model's one-line headline for the WHOLE day
    (validated by :func:`validate_edition_title`). Without it the headline
    is the lead show's hook — and because the lead is always SpaceX Daily,
    every one of the first 14 editions was titled with a SpaceX headline
    in every directory listing ("Thursday edition — FAA clearance for a
    wider Starship flight corridor…"), so the network's all-shows product
    read as a SpaceX show to anyone browsing.
    """
    lead = edition_title.strip() if edition_title else ""
    if not lead and segments:
        lead = segments[0].hook or segments[0].episode_title
    return f"{target_date.strftime('%A')} edition — {lead}".rstrip(" —")


def daily_title(episode_num: int, target_date: _dt.date, segments: List[Segment],
                edition_title: str = "") -> str:
    """``"Ep N: <Weekday> edition — <headline>"``, clipped by the one
    module that owns title limits (engine.titles)."""
    from engine.titles import episode_title  # noqa: PLC0415

    hook = edition_hook(target_date, segments, edition_title)
    return episode_title(hook, episode_num, fallback=f"Nerra Daily — {target_date.isoformat()}")


def format_timestamp(seconds: float) -> str:
    """``H:MM:SS`` (``M:SS`` under an hour) — the shape podcast apps
    (Apple Podcasts, Overcast, Pocket Casts, Castro) linkify in show notes
    so a tap seeks the player."""
    total = max(0, int(round(float(seconds or 0.0))))
    h, rem = divmod(total, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def feed_description(
    spec: EditionSpec,
    segments: List[Segment],
    target_date: _dt.date,
    chapters: Optional[dict] = None,
    find_text: Optional[str] = None,
    episode_num: int = 0,
) -> str:
    """Show notes for one edition item. With *chapters* (the exact JSON
    chapters we just built) every line carries its start time — a ~2 h
    episode with thirteen segments is navigated from the notes in every
    app, not only the few that render ``podcast:chapters``. A part under
    half a minute has no line of its own (Spotify's rule). Mira's field
    note, the edition's only unique text, is quoted in full: it was
    previously aired and then discarded from every written surface but
    the blog."""
    lines = [
        f"{spec.name} — {target_date.strftime('%A, %B %-d, %Y')}. The whole "
        f"Nerra Network in one listen, anchored by {spec.host}.",
        "",
    ]
    # Dec 1 2026: the edition's own feed never asked for the email that is
    # its written twin. One line under the opening, tagged to this edition
    # (engine.funnel), in the words every other surface uses (engine.brand).
    if spec.language == "en":
        from engine.brand import NERRA_DAILY_SIGNUP_LINE
        from engine.funnel import (
            PLACEMENT_SHOWNOTES, SOURCE_PODCAST, nerra_daily_signup_link,
        )
        _signup = nerra_daily_signup_link(
            "nerra_daily", episode_num, kind="episode", source=SOURCE_PODCAST,
            placement=PLACEMENT_SHOWNOTES)
        lines += [f"📬 {NERRA_DAILY_SIGNUP_LINE}: [sign up free]({_signup})", ""]
    lines += ["In this edition:"]
    chapter_list = (chapters or {}).get("chapters") or []
    if chapter_list:
        # Spotify makes the episode's chapters out of these lines and wants
        # them 30 s apart; Mira's field note is often shorter than that.
        from engine.audio_chapters import notes_lines
        lines += [
            f"{format_timestamp(start)} {title}"
            for start, title in notes_lines([
                (float(ch.get("startTime") or 0.0), ch.get("title", ""))
                for ch in chapter_list if str(ch.get("title", "")).strip()])
        ]
    else:
        lines += [f"• {seg.show_name}: {seg.hook or seg.episode_title}" for seg in segments]
    if find_text:
        lines += ["", f"{spec.host}'s field note: {find_text.strip()}"]
    lines += [
        "",
        "Every show has its own feed and full notes at https://nerranetwork.com",
    ]
    return "\n".join(lines)


def build_digest_md(
    spec: EditionSpec,
    root: Path,
    episode_num: int,
    target_date: _dt.date,
    segments: List[Segment],
    links: dict,
    aoai_today: Optional[dict],
    find_text: Optional[str] = None,
) -> str:
    """The committed daily digest markdown — the blog post's source. It is
    deliberately a RUNDOWN (Mira's words + titles + links into each show's
    own post), never a copy of the shows' digests, so the network's blog
    does not compete with itself for the same text."""
    title = f"{spec.name} — {target_date.strftime('%A, %B %-d, %Y')}"
    parts = [
        f"# {title}",
        "",
        f"**Date:** {target_date.strftime('%B %d, %Y')}",
        "",
        # The blockquote hook is what engine.blog's ``_HOOK_PATTERNS``
        # match (the PR #292 ``> **<hook>**`` shape). Without it the blog's
        # hook fallback grabbed the italic byline below, and — because the
        # H1 starts with the show name — every post's <title>/<h1>/og:title
        # became "Hosted by Mira · Episode N · …" (caught 2026-08-25).
        f"> **{edition_hook(target_date, segments, links.get('title', ''))}**",
        "",
        f"*Hosted by {spec.host} · Episode {episode_num} · every English "
        f"show the Nerra Network published today, in one listen.*",
        "",
        links["intro"],
        "",
    ]
    if find_text:
        parts += ["## Mira's field note", "", find_text, ""]
    parts += ["## Today's rundown", ""]
    try:
        from generate_html import NETWORK_SHOWS as _ns  # noqa: PLC0415 — canonical page names
    except Exception:  # noqa: BLE001 — page links degrade to the slug convention
        _ns = {}
    handoffs = links.get("handoffs") or []
    for i, seg in enumerate(segments):
        blog_link = root / "blog" / seg.slug / f"ep{seg.episode_num:03d}.html"
        link_bits = []
        if blog_link.exists():
            link_bits.append(
                f"[Full episode notes](/blog/{seg.slug}/ep{seg.episode_num:03d}.html)"
            )
        page = _ns.get(seg.slug, {}).get("show_page") or seg.slug.replace("_", "-") + ".html"
        link_bits.append(f"[{seg.show_name}](/{page})")
        parts += [
            f"### {seg.show_name} — {seg.hook or seg.episode_title}",
            "",
        ]
        # Mira's spoken handoff introduces segment i (handoff i-1). It is
        # the edition's only per-section prose — committing it makes the
        # rundown blog more than a link list AND gives future reviews the
        # cross-episode text the tic detector needs (nothing else records
        # what Mira actually says between segments).
        if 0 < i <= len(handoffs) and handoffs[i - 1]:
            parts += [handoffs[i - 1], ""]
        parts += [
            " · ".join(link_bits),
            "",
        ]
    if aoai_today:
        parts += [
            f"### New on The Age of AI — {aoai_today.get('title', '')}",
            "",
            "Mira's own interview show published a new episode today. "
            "[Listen on The Age of AI](/age-of-ai.html)",
            "",
        ]
    parts += ["## Sign-off", "", links["signoff"], ""]
    return "\n".join(parts)


def handoffs_show_name_led(links: dict, segments: List[Segment]) -> int:
    """How many handoffs open with the show name they introduce. The
    links prompt asks for varied construction; across the 83 handoffs of
    editions 6-14 EVERY one opened "<Show name> follows / turns next /
    steps back…" (83/83) — an instruction-only ask, unmeasured. Recorded
    per build so the next review scores the de-seed mechanically."""
    count = 0
    for i, text in enumerate(links.get("handoffs") or []):
        if i + 1 >= len(segments):
            break
        name = (segments[i + 1].show_name or "").strip().lower()
        if name and (text or "").strip().lower().startswith(name):
            count += 1
    return count


_ECHO_STOP = frozenset(
    "that this with from have will their they them were been into than then "
    "also about after over more most when what which while there here these "
    "those just only some such each other first says said would could".split())


def _salient(text: str) -> set:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {w for w in words if len(w) >= 4 and w not in _ECHO_STOP}


#: A handoff restates the next segment's headline when it carries this share
#: of the headline's salient words. Oct 30 2026: the links prompt says a
#: handoff never repeats the headline the episode opens on; Ep069 and Ep071
#: did it on 8 and 7 handoffs ("Letters from two senators set a November 25
#: deadline for Meta…" then MAG 7 opening "Two senators set a November 25th
#: deadline for Meta…"). An instruction the model breaks is enforced in code.
HANDOFF_ECHO_SHARE = 0.6


def handoff_echoes_hook(handoff: str, hook: str) -> bool:
    hook_words = _salient(hook)
    if len(hook_words) < 4:
        return False
    return len(hook_words & _salient(handoff)) / len(hook_words) >= HANDOFF_ECHO_SHARE


def handoffs_echoing_hook(links: dict, segments: List[Segment]) -> List[int]:
    """1-based numbers of the handoffs that restate the next segment's hook."""
    out = []
    for i, text in enumerate(links.get("handoffs") or []):
        if i + 1 >= len(segments):
            break
        if handoff_echoes_hook(text or "", getattr(segments[i + 1], "hook", "") or ""):
            out.append(i + 1)
    return out


#: The links prompt's own rule: at most one handoff in three may open with
#: the show's name (``nerra_daily_links.txt``).
HANDOFF_NAME_LED_SHARE = 1 / 3


def handoff_name_led_cap(handoff_count: int) -> int:
    return max(1, int(handoff_count * HANDOFF_NAME_LED_SHARE))


def handoff_revision_prompt(prompt: str, links: dict,
                            segments: List[Segment]) -> Optional[str]:
    """A one-shot correction when the draft breaks the name-led rule.

    Oct 4 2026: the rule ("at most ONE handoff in three may begin with the
    show's name") has been in the links prompt since the Sep 3 review and
    the model ignored it on every full edition — 18 of 18 handoffs on Oct
    3, 18 of 19 on Oct 4, the "<Show> turns to / follows with …" skeleton
    nineteen times in two hours of audio. An instruction the model breaks
    is enforced in code (the DP Pod Network-pick precedent): the draft is
    sent back once with the count and the rule. ``None`` = the draft
    already complies.
    """
    handoffs = links.get("handoffs") or []
    led = handoffs_show_name_led(links, segments)
    cap = handoff_name_led_cap(len(handoffs))
    echoes = handoffs_echoing_hook(links, segments)
    if not handoffs or (led <= cap and not echoes):
        return None
    import json as _json

    draft = _json.dumps(links, ensure_ascii=False, indent=2)
    problems = []
    if led > cap:
        problems.append(
            f"It opened {led} of {len(handoffs)} handoffs with the name of the "
            f"show it introduces; the rule is at most {cap}.")
    if echoes:
        problems.append(
            "Handoff(s) " + ", ".join(str(n) for n in echoes) + " restate the "
            "headline the next episode opens on, so the listener hears the same "
            "fact twice in a row; set that episode up with a different detail "
            "from its summary — an angle, a stake, a question the headline raises.")
    # Oct 30 2026: "or at the end" produced a new tic — 13 of 13 Ep069
    # handoffs ended "…, <Show> examines/covers/carries".
    return (
        f"{prompt}\n\n"
        "REVISION REQUIRED. Your draft (below) breaks the handoff rules. "
        + " ".join(problems)
        + " Return the same JSON object with intro, title and signoff UNCHANGED "
        f"and the same number of handoffs ({len(handoffs)}), in the same order, "
        f"each introducing the same show. No more than {cap} may begin with a "
        "show name: open on the detail, the stake or the question and let the "
        "show name arrive mid-sentence; never end a handoff on the show name "
        "and a verb (\", <Show> examines\"). No two handoffs may share an "
        "opening phrase or a closing shape.\n\nDRAFT:\n" + draft
    )


def adopt_revised_handoffs(first: dict, revised: Optional[dict],
                           segments: List[Segment]) -> dict:
    """Take the revision's handoffs only when they are the same count and
    lead with FEWER show names; everything else stays the first draft's.
    Records the first draft's count as ``_name_led_first_draft`` (read by
    :func:`build_edition_metrics`, never rendered)."""
    out = dict(first)
    out["_name_led_first_draft"] = handoffs_show_name_led(first, segments)
    out["_handoffs_revised"] = False
    out["_echoes_first_draft"] = len(handoffs_echoing_hook(first, segments))
    if not revised:
        return out
    new = revised.get("handoffs") or []
    if len(new) != len(first.get("handoffs") or []):
        return out
    led_new = handoffs_show_name_led(revised, segments)
    echo_new = len(handoffs_echoing_hook(revised, segments))
    cap = handoff_name_led_cap(len(new))
    led_old = out["_name_led_first_draft"]
    # Better when it breaks fewer rules in total and never goes back over
    # the name cap it was under.
    if (led_new + echo_new < led_old + out["_echoes_first_draft"]
            and (led_new <= cap or led_new < led_old)):
        out["handoffs"] = list(new)
        out["_handoffs_revised"] = True
    return out


#: Words that name no story: a handoff's furniture, not its subject.
_HANDOFF_STOP = frozenset(
    "that this with from have will their they them were been into than then "
    "also about after over more most when what which while there here these "
    "those just only some such each other first next today episode show "
    "daily news report reports said says year years story stories edition "
    "segment listen network nerra".split()
)


def _handoff_tokens(text: str) -> set:
    out = set()
    for w in re.findall(r"[a-z][a-z'\-]{3,}", (text or "").lower()):
        w = w.strip("'-")
        if w.endswith("s") and len(w) > 4:
            w = w[:-1]
        if len(w) >= 4 and w not in _HANDOFF_STOP:
            out.add(w)
    return out


def _segment_tokens(seg: "Segment") -> set:
    return _handoff_tokens(" ".join(
        (seg.show_name or "", seg.hook or "", seg.episode_title or "",
         digest_excerpt(seg.content or ""))))


def _norm_show_text(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", (text or "").lower().replace("&", " and ")) + " "


def _named_segment(handoff: str, segments: List["Segment"]) -> Optional[int]:
    """Index of the segment whose show the handoff names LAST, or None.

    Longer names win over a name they contain ("Omni View Top World News"
    over "Omni View", "Models & Agents for Beginners" over "Models &
    Agents"); a span matched by a longer name is never re-read by a shorter
    one."""
    text = _norm_show_text(handoff)
    names = sorted(((i, _norm_show_text(s.show_name).strip()) for i, s in enumerate(segments)
                    if (s.show_name or "").strip()), key=lambda x: -len(x[1]))
    taken: List[Tuple[int, int]] = []
    best: Optional[Tuple[int, int]] = None
    for idx, name in names:
        if not name:
            continue
        for m in re.finditer(r"(?<= )" + re.escape(name) + r"(?= )", text):
            a, b = m.start(), m.end()
            if any(a < tb and ta < b for ta, tb in taken):
                continue
            taken.append((a, b))
            if best is None or a > best[0]:
                best = (a, idx)
    return best[1] if best else None


def realign_handoffs(links: dict, segments: List["Segment"]) -> dict:
    """Give every segment a handoff about THAT segment.

    ``handoffs[i]`` is spoken before ``segments[i + 1]``. Oct 16 2026: in
    Ep049, Ep055 and Ep057 the model wrote one handoff too few somewhere in
    the middle (Ep057 skipped Models & Agents) and padded the end (an "Age
    of AI did not air" line), so every later handoff introduced the show
    BEFORE the one that followed it — 39 wrong introductions on air in
    three editions, while the count check passed.

    A handoff that shares no subject word with its own segment but at least
    two with another segment's is misplaced. Each segment then takes the
    handoff that matches it best (its own when its own matches at all); a
    segment that no handoff matches gets the deterministic fallback line for
    that one segment, so a bad draft costs one plain handoff, never a wrong
    one. Returns ``links`` with ``_handoffs_realigned`` (the count repaired).
    """
    handoffs = list(links.get("handoffs") or [])
    out = dict(links)
    out["_handoffs_realigned"] = 0
    targets = segments[1:]
    if not handoffs or len(handoffs) < len(targets):
        return out
    seg_toks = [_segment_tokens(s) for s in segments]
    hand_toks = [_handoff_tokens(h) for h in handoffs]

    def score(h: int, k: int) -> int:
        return len(hand_toks[h] & seg_toks[k])

    # Dec 8 2026: a handoff is a bridge, the outgoing story's last line and
    # then the next show, so it shares subject words with the segment it
    # LEAVES as well as the one it introduces. Scored on words alone, Ep093
    # (Nov 21) moved every handoff from MAG 7 on one slot early and aired
    # seven introductions of the wrong show. The show a handoff names is
    # decisive: the last-named show is the one it introduces.
    named = [_named_segment(h, segments) for h in handoffs]

    def fits(h: int, k: int) -> bool:
        return named[h] is None or named[h] == k

    misplaced = 0
    for i in range(len(targets)):
        if named[i] is not None:
            if named[i] != i + 1:
                misplaced += 1
            continue
        own = score(i, i + 1)
        rival = max((score(i, k) for k in range(len(segments)) if k != i + 1), default=0)
        if own == 0 and rival >= 2:
            misplaced += 1
    if not misplaced:
        return out
    used: set = set()
    new: List[str] = []
    repaired = 0
    for i, seg in enumerate(targets):
        k = i + 1
        if i < len(handoffs) and i not in used and (
                named[i] == k or (named[i] is None and score(i, k) > 0)):
            new.append(handoffs[i])
            used.add(i)
            continue
        by_name = [h for h in range(len(handoffs)) if h not in used and named[h] == k]
        if by_name:
            h = min(by_name, key=lambda h: abs(h - i))
            new.append(handoffs[h])
            used.add(h)
            repaired += 1
            continue
        best = max(((score(h, k), -abs(h - i), h) for h in range(len(handoffs))
                    if h not in used and fits(h, k)), default=(0, 0, -1))
        if best[0] >= 2:
            new.append(handoffs[best[2]])
            used.add(best[2])
        else:
            new.append(f"Next: {seg.show_name}. Today — {spoken_hook(seg)}")
        repaired += 1
    out["handoffs"] = new
    out["_handoffs_realigned"] = repaired
    logger.warning("Nerra Daily: %d handoff(s) did not introduce their own segment "
                   "and were realigned", repaired)
    return out


def build_edition_metrics(
    episode_num: int,
    target_date: _dt.date,
    duration_seconds: float,
    segments: List[Segment],
    *,
    links_source: str,
    field_note_included: bool,
    missing_expected: List[str],
    dropped: List[str],
    links: Optional[dict] = None,
    skipped_today: Optional[List[dict]] = None,
    x_posted: Optional[bool] = None,
    x_post_skipped: str = "",
    x_post_queued: Optional[bool] = None,
    x_post_queued_for: str = "",
    loudness: Optional[dict] = None,
) -> dict:
    """The committed ``metrics_ep*.json`` record for one edition build.

    The edition previously committed NO per-build record of what the
    splice actually did — which expected shows were absent, which
    segments shipped whole (plug included), whether the links came from
    the LLM or the fallback. A trim that silently stops matching, or a
    show that keeps missing the build window (Offshore North published
    17:04 on 2026-08-24; the edition force-built 15:07 — the Monday
    edition shipped without a show that DID publish that day), looks
    identical to a healthy day without this file.
    """
    return {
        "date": target_date.isoformat(),
        "episode_num": episode_num,
        "duration_seconds": round(duration_seconds, 1),
        "segment_count": len(segments),
        "segments": [
            {
                "slug": s.slug,
                "episode_num": s.episode_num,
                "cut_kind": s.cut_kind or "none",
                "cut_anchor": s.cut_anchor or "none",
                "cut_final_seconds": s.cut_final_seconds,
                "duration_seconds": round(s.duration_seconds or 0.0, 1),
            }
            for s in segments
        ],
        "segments_shipped_whole": sum(
            1 for s in segments if s.cut_final_seconds is None
        ),
        "missing_expected": list(missing_expected),
        # Expected shows that committed a skip marker for the date — the
        # gate did not wait for them (Sep 3 2026). Distinct from
        # missing_expected so "skipped" and "not yet published" are never
        # one bucket again (the Aug 25 miss classification was by hand).
        "skipped_today": list(skipped_today or []),
        "segments_dropped": list(dropped),
        "links_source": links_source,
        "field_note_included": bool(field_note_included),
        # Link-shape signals (Sep 3 2026 review) — the tics the rotation
        # memory targets, counted at build time so they are scorable.
        "intro_words": len(((links or {}).get("intro") or "").split()),
        "handoffs_show_name_led": handoffs_show_name_led(links or {}, segments),
        # Oct 4 2026: the first draft's count, and whether the one-shot
        # revision replaced the handoffs (adopt_revised_handoffs).
        "handoffs_show_name_led_first_draft": (links or {}).get("_name_led_first_draft"),
        "handoffs_echoing_hook": len(handoffs_echoing_hook(links or {}, segments)),
        "handoffs_echoing_hook_first_draft": (links or {}).get("_echoes_first_draft"),
        "handoffs_revised": bool((links or {}).get("_handoffs_revised")),
        # Oct 16 2026: handoffs moved or replaced because they introduced a
        # different segment than the one they preceded (realign_handoffs).
        "handoffs_realigned": int((links or {}).get("_handoffs_realigned") or 0),
        "handoff_count": len((links or {}).get("handoffs") or []),
        "edition_title_source": "llm" if (links or {}).get("title") else "lead_hook",
        # Oct 9 2026: the X outcome (None = the build did not try, e.g. a
        # dry run); x_post_skipped names why a False happened.
        "x_posted": x_posted,
        "x_post_skipped": x_post_skipped or "",
        # Oct 17 2026: True when the post was HANDED to the X queue for the
        # reserved 7:00 ET slot (x_posted is then True as in run_show: a
        # hand-off, the x-queue run is the delivery record); False when it
        # was not queued (a direct post when the queue is unconfigured or the
        # enqueue failed, or a skip named in x_post_skipped); None = not tried.
        "x_post_queued": x_post_queued,
        "x_post_queued_for": x_post_queued_for or "",
        # Nov 3 2026: the finished edition file's own loudness, read once by
        # engine.audio.measure_loudness after the join (the same three keys
        # run_show records per episode). None = unmeasured, never 0 — the
        # UC chapter sat 9.7 LU under its neighbours inside Ep074 and no
        # number said so.
        "audio_integrated_lufs": (loudness or {}).get("I"),
        "audio_loudness_range_lu": (loudness or {}).get("LRA"),
        "audio_true_peak_dbtp": (loudness or {}).get("TP"),
    }
