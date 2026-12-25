#!/usr/bin/env python3
"""Assemble every Nerra Personal subscriber's daily edition.

The paid-tier batch job (see ``docs/nerra_personal.md`` for the full
architecture + operator setup). Per run:

1. Pull active subscriber specs — from the Worker's admin endpoint
   (``--fetch``, bearer-auth via ``PERSONAL_ADMIN_TOKEN``) or a local
   JSON file (``--specs``). Specs carry token/shows/tier/name/city,
   never an email.
2. Trim each needed show's published episode ONCE into a shared per-day
   cache (the same promo-cut machinery Nerra Daily uses) — per-user cost
   is Mira's links plus a stream-copy concat, not per-user re-trims.
3. Per subscriber: Mira's personal links (grok-4.3, deterministic
   fallback), the local brief on the local tier (Open-Meteo weather +
   one web-search-grounded call, honest SKIP), TTS, splice, chapters.
4. Upload to R2 ``personal/<token>/`` (feed.rss + MP3 + episodes.json),
   prune past the 7-episode feed depth. Serving is Worker-gated by
   token, so a cancelled subscription loses access immediately.

PII rules: this process handles first names and cities. Run it on a
PRIVATE host (VPS cron or a private repo's Actions) — never in the
public repo's workflows — and it logs tokens truncated to 8 chars, never
names, cities, or spec contents.

Usage::

    python scripts/build_personal_feeds.py --fetch            # production
    python scripts/build_personal_feeds.py --specs specs.json --dry-run
    python scripts/build_personal_feeds.py --fetch --only <token> --replace
        # one subscriber, re-making today (the Worker's on-demand build)

On-demand builds (Sep 17 2026): the Worker dispatches this script for a
single subscriber at activation and from the account page's "Build my
edition now". ``--only`` restricts the run to that feed token;
``--replace`` lets it re-make a date that already exists (the row is
replaced, the new MP3 gets a ``_rN`` suffix so apps re-fetch, the old
file is deleted). Without ``--replace`` an existing date is a no-op,
which is what makes the scheduled sweeps safe to run after a dispatch.

Polish (same day): every segment is loudness-checked against the
network's -16 LUFS and statically corrected when a show drifts; a soft
chime precedes each of Mira's hand-offs; the feed carries the
subscriber's own artwork, timestamped episode notes naming the outlets
each brief credits, and JSON + VTT transcripts.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.access import parse_private_ref  # noqa: E402
from engine.daily_edition import (  # noqa: E402
    EDITIONS,
    EDITION_ENCODE_ARGS,
    PIECE_SUFFIX,
    Segment,
    discover_segments,
    find_promo_cut,
    load_transcript,
    mira_piece_cmd,
    parse_links_json,
    realign_handoffs,
    segment_trim_cmd,
)
from engine import personal_stories as pstories  # noqa: E402
from engine.personal_edition import (  # noqa: E402
    EditionContext,
    ensure_trim_mentions,
    MIRA_PERSONAL_DISCLOSURE,
    STOCKS_CHAPTER_TITLE,
    PERSONAL_R2_PREFIX,
    PersonalSpec,
    build_chapters,
    build_local_brief_prompt,
    absent_show_notes,
    cross_show_connections,
    market_notes,
    member_tickers,
    build_personal_feed_xml,
    build_personal_links_prompt,
    build_topics_prompt,
    brief_max_words,
    chapters_filename_for,
    cover_signature,
    ensure_weather_opener,
    episode_notes,
    fallback_personal_links,
    fetch_weather_line,
    measure_lufs,
    named_sources,
    needs_research_call,
    parse_local_brief,
    render_cover,
    segment_gain_cmd,
    segment_gain_db,
    sting_cmd,
    transcript_entries,
    transcript_filenames_for,
    transcript_json,
    transcript_vtt,
    wants_local_brief,
    personal_chapter_pieces,
    personal_episode_title,
    upgrade_nudge_line,
    validate_spec,
    wants_topics_brief,
    local_brief_addons,
)
from engine import personal_layout as playout  # noqa: E402
from engine import personal_travel as ptravel  # noqa: E402
from engine import personal_sports as psports  # noqa: E402
from engine import personal_show as pshow  # noqa: E402
from engine import personal_podcasts as ppods  # noqa: E402
from engine import stock_news as pstocks  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s",
                    stream=sys.stdout)
logger = logging.getLogger("nerra_personal")

API_BASE = os.environ.get("PERSONAL_API_BASE", "https://api.nerranetwork.com")
LINKS_MODEL = os.environ.get("NERRA_DAILY_LINKS_MODEL", "grok-4.3")


# ---------------------------------------------------------------------------
# R2 (private personal bucket — read/write via boto3; never public URLs)
# ---------------------------------------------------------------------------

def _r2_client():
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=os.environ["R2_ENDPOINT_URL"],
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name="auto",
    )


def _bucket() -> str:
    return os.environ.get("PERSONAL_R2_BUCKET", "nerra-personal")


def _r2_get_json(client, key: str) -> Optional[dict]:
    try:
        obj = client.get_object(Bucket=_bucket(), Key=key)
        return json.loads(obj["Body"].read().decode("utf-8"))
    except Exception:  # noqa: BLE001 — absent state = first run for this user
        return None


def _r2_put(client, key: str, body: bytes, content_type: str) -> None:
    client.put_object(Bucket=_bucket(), Key=key, Body=body,
                      ContentType=content_type)


def _r2_delete(client, key: str) -> None:
    try:
        client.delete_object(Bucket=_bucket(), Key=key)
    except Exception:  # noqa: BLE001 — prune is best-effort
        logger.debug("prune failed for %s", key)


# ---------------------------------------------------------------------------
# Specs
# ---------------------------------------------------------------------------

def load_specs(args) -> List[PersonalSpec]:
    if args.specs:
        raw = json.loads(Path(args.specs).read_text(encoding="utf-8"))
    else:
        import requests

        # .strip(): a pasted secret routinely carries a trailing newline,
        # and the Worker compares the bearer byte for byte.
        token = os.environ.get("PERSONAL_ADMIN_TOKEN", "").strip()
        if not token:
            # Raise, don't return []. An empty list flows into main()'s
            # "no active subscribers — nothing to do" and exits 0, so a
            # host that cannot authenticate looks exactly like a healthy
            # idle one — green run, zero output, no subscriber served.
            # The batch repo's first three scheduled runs (2026-08-24 to
            # 08-26) were green that way before the secret was set.
            raise SystemExit(
                "PERSONAL_ADMIN_TOKEN required for --fetch: refusing to "
                "report zero subscribers when the real answer is unknown"
            )
        resp = requests.get(
            f"{API_BASE}/api/admin/personal-specs",
            headers={"Authorization": f"Bearer {token}"}, timeout=60,
        )
        if resp.status_code == 401:
            # Nov 2-6 2026: every run died here on a bare HTTPError after a
            # token rotation updated the Worker but not this host. Say what
            # to do; the daily audit (scripts/check_personal_feeds.py) pages
            # on the stale feeds this leaves behind.
            raise SystemExit(
                "401 from /api/admin/personal-specs: this host's "
                "PERSONAL_ADMIN_TOKEN does not match the gallery Worker's "
                "secret. Set the batch repo's secret to the Worker's value "
                "(or rotate both together); no member gets an edition until "
                "they match."
            )
        resp.raise_for_status()
        raw = resp.json().get("specs", [])
    specs = [s for s in (validate_spec(r) for r in raw) if s is not None]
    logger.info("specs: %d valid of %d", len(specs), len(raw))
    return specs


#: Dec 15 2026 (review proposal B): the free weekly edition. Sunday (the
#: Eastern date the batch builds), about this many minutes, no add-ons.
WEEKLY_FREE_WEEKDAY = 6
WEEKLY_FREE_MINUTES = 20  # the shortest of TARGET_MINUTES


def weekly_free_specs(raw: List[dict]) -> List[PersonalSpec]:
    """The free accounts' weekly specs, validated like a member's and then
    narrowed: the Personal tier's rules, no paid add-on (an empty add-on
    choice), the length budget, and the weekly flag that closes Mira's
    sign-off on the free edition."""
    out: List[PersonalSpec] = []
    for r in raw:
        if not isinstance(r, dict):
            continue
        spec = validate_spec({**r, "tier": "personal", "addons": [],
                              "target_minutes": WEEKLY_FREE_MINUTES})
        if spec is None:
            continue
        spec.weekly_free = True
        spec.topics, spec.tickers, spec.sports = [], [], []
        spec.routes, spec.trips, spec.podcasts = [], [], []
        out.append(spec)
    return out


def fetch_weekly_free_specs() -> List[PersonalSpec]:
    """Free accounts from the Worker's bearer-only /api/admin/weekly-specs.
    A Worker without the route (not yet deployed) is an empty list with a
    log line, never a failed batch: the paid editions are already built."""
    import requests

    # The paid run already required the token (load_specs); a host without
    # it never reaches this point with --fetch.
    token = os.environ.get("PERSONAL_ADMIN_TOKEN", "").strip()
    if not token:
        return []
    try:
        resp = requests.get(f"{API_BASE}/api/admin/weekly-specs",
                            headers={"Authorization": f"Bearer {token}"}, timeout=60)
    except Exception as exc:  # noqa: BLE001 — the free edition never sinks the batch
        logger.warning("weekly free editions skipped: %s", type(exc).__name__)
        return []
    if resp.status_code != 200:
        logger.warning("weekly free editions skipped: HTTP %d from "
                       "/api/admin/weekly-specs", resp.status_code)
        return []
    raw = (resp.json() or {}).get("specs", [])
    specs = weekly_free_specs(raw if isinstance(raw, list) else [])
    logger.info("weekly free specs: %d valid of %d", len(specs), len(raw))
    return specs


# ---------------------------------------------------------------------------
# Shared per-day segment cache
# ---------------------------------------------------------------------------

def build_segment_cache(
    needed: List[str],
    segments_by_slug: Dict[str, Segment],
    cache_dir: Path,
) -> Dict[str, Path]:
    """Download + promo-trim each show once; every subscriber splices the
    same files."""
    from engine.http_download import download_to

    cache_dir.mkdir(parents=True, exist_ok=True)
    out: Dict[str, Path] = {}
    for slug in needed:
        seg = segments_by_slug.get(slug)
        if seg is None:
            continue
        target = cache_dir / f"{slug}{PIECE_SUFFIX}"
        # The promo cut comes from the committed transcript, so it is known
        # without the audio — and it must be on the segment even when the
        # cached file already exists: the edition's transcript stops there
        # (Oct 18 2026 — it was only ever a local here, so the cues of the
        # trimmed promo tail rode into every personal transcript).
        cut = None
        if seg.transcript_path:
            transcript = load_transcript(seg.transcript_path)
            hit = find_promo_cut(transcript) if transcript else None
            if hit:
                cut = hit["raw_seconds"] + seg.music_intro_offset
        seg.cut_final_seconds = cut
        if target.exists():
            out[slug] = target
            continue
        raw = cache_dir / f"{slug}.raw.mp3"
        try:
            private = parse_private_ref(seg.audio_url)
            if private:
                # A members-only episode has no public address: read it
                # from the private bucket with the builder's R2 credentials.
                bucket, key = private
                _r2_client().download_file(bucket, key, str(raw))
            else:
                download_to(seg.audio_url, raw, label=slug)
            _run(segment_trim_cmd(raw, target, cut), f"trim {slug}")
            _level_segment(slug, target)
            out[slug] = target
        except Exception as exc:  # noqa: BLE001 — one show never sinks the batch
            logger.warning("segment cache: %s failed (%s) — subscribers "
                           "lose this segment today", slug, exc)
        finally:
            raw.unlink(missing_ok=True)
    return out


def _level_segment(slug: str, target: Path) -> None:
    """Bring one cached segment to the network's -16 LUFS if its show
    drifted (static gain + true-peak limiter; see SEGMENT_TARGET_LUFS).
    Measured once per show per day, never per subscriber."""
    measured = measure_lufs(target)
    gain = segment_gain_db(measured)
    if not gain:
        logger.info("segment cache: %s at %s LUFS — in spec", slug,
                    "?" if measured is None else f"{measured:.1f}")
        return
    levelled = target.with_name(f"{slug}.level{PIECE_SUFFIX}")
    try:
        _run(segment_gain_cmd(target, levelled, gain), f"level {slug}")
        levelled.replace(target)
        logger.info("segment cache: %s at %.1f LUFS — corrected %+.1f dB",
                    slug, measured, gain)
    except Exception as exc:  # noqa: BLE001 — the unlevelled segment still airs
        logger.warning("segment cache: %s level failed (%s) — as published",
                       slug, exc)
        levelled.unlink(missing_ok=True)


def ensure_sting(cache_dir: Path) -> Optional[Path]:
    """The transition chime, rendered once per run into the shared cache."""
    path = cache_dir / f"sting{PIECE_SUFFIX}"
    if path.exists():
        return path
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        _run(sting_cmd(path), "sting")
        return path
    except Exception as exc:  # noqa: BLE001 — no chime beats no edition
        logger.warning("sting: render failed (%s) — hand-offs without it", exc)
        return None


def _run(cmd: List[str], what: str) -> None:
    import subprocess

    # Oct 30 2026: a trim takes seconds; ten minutes is a hang.
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(f"{what} failed: {proc.stderr[-500:]}")


def _duration(path: Path) -> float:
    from engine.audio import get_audio_duration

    return float(get_audio_duration(path) or 0.0)


# ---------------------------------------------------------------------------
# Mira pieces
# ---------------------------------------------------------------------------

def _tts(text: str, dest: Path) -> None:
    from engine.tts import synthesize

    api_key = os.environ.get("GROK_API_KEY") or os.environ.get("XAI_API_KEY") or ""
    if not api_key:
        raise RuntimeError("GROK_API_KEY required")
    synthesize(text, EDITIONS["en"].voice_id, dest, api_key=api_key,
               provider="grok", language_code="en")


def _mira_piece(text: str, name: str, workdir: Path,
                lead_in: Optional[Path] = None) -> Path:
    from engine.audio import concatenate_audio

    # WAV straight from Grok and lossless pieces: Mira's voice is encoded
    # lossy once, in the finished episode (Oct 29 2026).
    raw = workdir / f"{name}.raw.wav"
    out = workdir / f"{name}{PIECE_SUFFIX}"
    _tts(text, raw)
    _run(mira_piece_cmd(raw, out), f"process {name}")
    raw.unlink(missing_ok=True)
    if lead_in is not None:
        # Chime, breath, then Mira — one file so chapter math is unchanged.
        voiced = workdir / f"{name}.voice{PIECE_SUFFIX}"
        out.replace(voiced)
        concatenate_audio([lead_in, voiced], out)
        voiced.unlink(missing_ok=True)
    return out


def generate_personal_links(
    spec: PersonalSpec, segments: List[Segment], target_date: dt.date,
    context: Optional[EditionContext] = None,
) -> dict:
    try:
        from digests.xai_grok import grok_generate_text

        handoff_count = max(0, len(segments) - 1)
        prompt = build_personal_links_prompt(ROOT, spec, segments, target_date,
                                             context)
        # Dec 2 2026: the show format's rundown, asides, elsewhere line and
        # question ride this same call (engine.personal_show) — more output.
        extra = 1200 if context is not None and context.show_block else 0
        text, _meta = grok_generate_text(
            prompt=prompt, model=LINKS_MODEL, temperature=0.7,
            # Same budget as Nerra Daily's links call: a fixed 2,000 cut a
            # long lineup's reply short and sent it to the fallback.
            max_tokens=max(2500, 900 + 140 * handoff_count) + extra,
            timeout_seconds=600,
        )
        links = parse_links_json(text, handoff_count)
        if links:
            links["_raw"] = text
            # Oct 17 2026: the count check passes a draft that skips one show
            # and pads the end, so every later handoff introduces the show
            # before the one that follows (Nerra Daily Ep049/055/057). The
            # repair Nerra Daily runs gives each segment its own handoff.
            links = realign_handoffs(links, segments)
            if links.get("_handoffs_realigned"):
                logger.warning("%s…: %d handoff(s) realigned to their segment",
                               spec.token[:8], links["_handoffs_realigned"])
            return links
        logger.warning("%s…: links unusable — fallback", spec.token[:8])
    except Exception as exc:  # noqa: BLE001
        logger.warning("%s…: links failed (%s) — fallback",
                       spec.token[:8], exc)
    return fallback_personal_links(spec, segments, target_date, context)


def generate_local_brief(spec: PersonalSpec, target_date: dt.date,
                         city: Optional[str] = None,
                         addons: Optional[List[str]] = None) -> Optional[str]:
    """One city's brief (``city`` defaults to the primary). *addons*
    overrides the member's set (local_brief_addons)."""
    # Gate on the member's add-on toggles (Aug 30 2026): the brief runs
    # only when a location add-on is actually on — and tier is enforced
    # inside effective_addons(), so a base-tier spec can never buy a
    # local brief by writing addons into its record. Depth and city
    # count are tier-enforced the same way (validate_spec, Sep 13 2026).
    addons = spec.effective_addons() if addons is None else addons
    if not wants_local_brief(spec, addons):
        return None
    city = city or spec.city
    try:
        weather = ""
        if "weather" in addons:
            weather = fetch_weather_line(spec, city=city)
        if not needs_research_call(spec, addons):
            # Weather-only: measured data, no research sections — spoken
            # verbatim, no LLM call to pay for or to hallucinate.
            return weather or None
        from digests.xai_grok import grok_generate_text

        prompt = build_local_brief_prompt(ROOT, spec, target_date, weather,
                                          city=city, addons=addons)
        text, _meta = grok_generate_text(
            prompt=prompt, model=LINKS_MODEL, temperature=0.6,
            max_tokens=1200 if spec.depth > 1 else 800,
            timeout_seconds=600, enable_web_search=True,
        )
        brief = parse_local_brief(text, max_words=brief_max_words(spec.depth))
        return ensure_weather_opener(brief, weather)
    except Exception as exc:  # noqa: BLE001 — the brief never sinks the edition
        logger.info("%s…: local brief failed (%s) — skipped",
                    spec.token[:8], exc)
        return None


def generate_local_briefs(spec: PersonalSpec, target_date: dt.date,
                          commute_ran: bool = False) -> List[Tuple[str, str]]:
    """(city, text) for every city that produced a brief, in the
    member's order. One Grok call per city. A day the member's own routes
    got a commute segment, the city briefs leave traffic out."""
    out: List[Tuple[str, str]] = []
    addons = local_brief_addons(spec, commute_ran)
    for city in spec.cities:
        text = generate_local_brief(spec, target_date, city=city, addons=addons)
        if text:
            out.append((city, text))
    return out


def generate_topics_brief(spec: PersonalSpec,
                          target_date: dt.date) -> Optional[str]:
    """Mira's round-up on the member's own topics (PNN only — topics are
    empty on Personal by validation). One grounded Grok call."""
    if not wants_topics_brief(spec):
        return None
    try:
        from digests.xai_grok import grok_generate_text

        prompt = build_topics_prompt(ROOT, spec, target_date)
        text, _meta = grok_generate_text(
            prompt=prompt, model=LINKS_MODEL, temperature=0.6,
            max_tokens=1200, timeout_seconds=600, enable_web_search=True,
        )
        return parse_local_brief(text, max_words=90 * len(spec.topics) + 60)
    except Exception as exc:  # noqa: BLE001
        logger.info("%s…: topics brief failed (%s) — skipped",
                    spec.token[:8], exc)
        return None


def _sports_fetch(prompt: str) -> str:
    """One grounded research call for one followed name (shared by every
    member who follows it; engine.personal_sports)."""
    from digests.xai_grok import grok_generate_text

    try:
        text, _meta = grok_generate_text(
            prompt=prompt, model=LINKS_MODEL, temperature=0.3,
            max_tokens=500, timeout_seconds=300, enable_web_search=True,
        )
    except Exception as exc:  # noqa: BLE001 — the desk skips that one name
        logger.info("sports: research call failed (%s)", exc)
        return "SKIP"
    return text


def refresh_stock_news(symbols: List[str], target_date: dt.date, client) -> Dict[str, dict]:
    """Each followed company's record, or {} when the pass failed: the
    editions then ship without the segment."""
    if not symbols:
        return {}
    import requests

    def save(key: str, record: dict) -> None:
        if client is not None:
            _r2_put(client, key, json.dumps(record, ensure_ascii=False).encode("utf-8"),
                    "application/json")

    try:
        return pstocks.refresh(
            symbols, root=ROOT, today=target_date, http=requests.Session(),
            load=lambda key: _r2_get_json(client, key) if client else None, save=save)
    except Exception as exc:  # noqa: BLE001 — stock news never sinks an edition
        logger.error("stock news failed: %s", exc)
        return {}


def make_sports_desk(target_date: dt.date, client,
                     specs: Optional[List[PersonalSpec]] = None) -> "psports.SportsDesk":
    """The run's shared sports research. With an R2 client the day's
    reports and the off-season back-off persist under
    ``<personal prefix>/_sports/`` (no member data in either file)."""
    load = save = None
    if client is not None:
        def load(key: str) -> Optional[dict]:
            return _r2_get_json(client, f"{PERSONAL_R2_PREFIX}/{key}")

        def save(key: str, data: dict) -> None:
            _r2_put(client, f"{PERSONAL_R2_PREFIX}/{key}",
                    json.dumps(data, indent=1).encode("utf-8"), "application/json")
    desk = psports.SportsDesk(ROOT, target_date, _sports_fetch, load=load, save=save)
    if specs:
        desk.plan([s.sports for s in specs
                   if psports.wants_sports(s.effective_addons(), s.sports)])
    return desk


def generate_sports(spec: PersonalSpec, desk: Optional["psports.SportsDesk"]) -> Optional[str]:
    """Dec 15 2026: "Your sports" — composed from the day's shared
    research in the member's order, no model call of its own."""
    if desk is None or not psports.wants_sports(spec.effective_addons(), spec.sports):
        return None
    try:
        return psports.segment_for(desk, spec.sports, spec.sports_detail)
    except Exception as exc:  # noqa: BLE001 — never sinks the edition
        logger.info("%s…: sports failed (%s) — skipped", spec.token[:8], exc)
        return None


def generate_commute(spec: PersonalSpec, target_date: dt.date) -> Optional[str]:
    """Nov 13 2026: "Your commute" — the traffic add-on on the member's
    own routes. One grounded Grok call; SKIP or a failure = no segment
    (and the city brief keeps its traffic item). The routes go to the
    model, never to a log."""
    if not ptravel.wants_commute(spec.effective_addons(), spec.routes, target_date):
        return None
    try:
        from digests.xai_grok import grok_generate_text

        prompt = ptravel.build_commute_prompt(
            ROOT, spec.routes, target_date, spec.first_name, spec.city)
        text, _meta = grok_generate_text(
            prompt=prompt, model=LINKS_MODEL, temperature=0.4,
            max_tokens=900, timeout_seconds=600, enable_web_search=True,
        )
        return parse_local_brief(
            text, max_words=ptravel.commute_max_words(spec.routes, target_date),
            min_words=ptravel.COMMUTE_MIN_WORDS)
    except Exception as exc:  # noqa: BLE001 — never sinks the edition
        logger.info("%s…: commute failed (%s) — skipped", spec.token[:8], exc)
        return None


def generate_trip(spec: PersonalSpec, target_date: dt.date,
                  heard: Dict[str, List[dict]]):
    """Nov 13 2026: "Your trip to <place>" — at most one a day
    (engine.personal_travel.plan_trip). Returns (trip, mode, text) or
    None. *heard* is the trip history before today."""
    plan = ptravel.plan_trip(spec.trips, target_date, heard)
    if not plan:
        return None
    trip, mode = plan
    try:
        weather = ""
        if mode == "during":
            weather = fetch_weather_line(spec, city=trip.place)
        from digests.xai_grok import grok_generate_text

        prompt = ptravel.build_trip_prompt(ROOT, trip, mode, target_date,
                                           spec.first_name, weather)
        text, _meta = grok_generate_text(
            prompt=prompt, model=LINKS_MODEL, temperature=0.6,
            max_tokens=1000, timeout_seconds=600, enable_web_search=True,
        )
        body = parse_local_brief(text, max_words=ptravel.TRIP_MAX_WORDS)
        if body and weather:
            body = ensure_weather_opener(body, weather)
        return (trip, mode, body) if body else None
    except Exception as exc:  # noqa: BLE001
        logger.info("%s…: trip segment failed (%s) — skipped", spec.token[:8], exc)
        return None


def _transcript_pieces(spec, segments, durations, links, local_texts,
                       topics_text, markets_text, signoff_text, spans=None,
                       commute_text=None, trip_text=None, show=None,
                       sports_text=None, layout=None):
    """Splice order → (speaker, duration, text | None, transcript | None,
    cut) for transcript_entries. Mirrors the splice in build_for_spec.
    *spans* — per slug, the stretches trimmed out of that segment: its
    transcript and its promo-cut point move onto the trimmed timeline."""
    spans = spans or {}
    show = show or {}
    inserts = show.get("inserts") or {}
    pieces = [("Mira", durations.get("intro", 0.0), links["intro"], None, None)]
    if show.get("rundown") and durations.get("rundown"):
        pieces.append(("Mira", durations["rundown"], show["rundown"], None, None))
    for city, text in local_texts:
        i = _city_index(spec, city)
        pieces.append(("Mira", durations.get(f"local_{i}", 0.0), text, None, None))
    if commute_text:
        pieces.append(("Mira", durations.get("commute", 0.0), commute_text, None, None))
    if topics_text:
        pieces.append(("Mira", durations.get("topics", 0.0), topics_text, None, None))
    if sports_text:
        pieces.append(("Mira", durations.get("sports", 0.0), sports_text, None, None))
    if markets_text:
        pieces.append(("Mira", durations.get("markets", 0.0), markets_text, None, None))
    if layout is not None and layout.morning and durations.get("morning"):
        pieces.append(("Mira", durations["morning"], layout.morning, None, None))
    for i, seg in enumerate(segments):
        for d in (layout.at_gap(i) if layout is not None else []):
            pieces.append(("Mira", durations.get(f"detail_{d.key}", 0.0),
                           d.text, None, None))
        if i > 0:
            pieces.append(("Mira", durations.get(f"handoff_{i}", 0.0),
                           links["handoffs"][i - 1], None, None))
        transcript = load_transcript(seg.transcript_path) if seg.transcript_path else None
        removed = spans.get(seg.slug) or []
        mine = inserts.get(seg.slug) or []
        cut = pstories.remap_cut_point(seg.cut_final_seconds, removed)
        if mine and cut is not None:
            cut = pshow.shift_time(cut, [(p, d) for p, d, _t in mine], own_tolerance=0.0)
        pieces.append((seg.show_name, durations.get(f"seg_{seg.slug}", 0.0),
                       None, pshow.shift_transcript(
                           pstories.remap_transcript(transcript, removed), mine),
                       cut))
    if show.get("elsewhere") and durations.get("elsewhere"):
        text, clip, show_name = show["elsewhere"]
        pieces.append(("Mira", durations.get("elsewhere_intro", 0.0), text, None, None))
        pieces.append((show_name, durations.get("elsewhere_clip", 0.0), None, clip, None))
    if trip_text:
        pieces.append(("Mira", durations.get("trip", 0.0), trip_text, None, None))
    pieces.append(("Mira", durations.get("signoff", 0.0), signoff_text, None, None))
    return pieces


def _plan_layout(spec: PersonalSpec, segments, local_texts, commute_text,
                 topics_text, sports_text, markets_text):
    """Dec 16 2026 — the show format's layout of the researched pieces:
    Your morning (each setting's key item) and the rest between the shows
    (engine.personal_layout). None when there is nothing personal."""
    items = [playout.Item(f"local_{_city_index(spec, city)}", "local",
                          f"Your {city} brief", text, city)
             for city, text in local_texts]
    if commute_text:
        items.append(playout.Item("commute", "commute",
                                  ptravel.COMMUTE_CHAPTER_TITLE, commute_text))
    if topics_text:
        items.append(playout.Item("topics", "topics", "Your topics", topics_text))
    if sports_text:
        items.append(playout.Item("sports", "sports", psports.CHAPTER_TITLE,
                                  sports_text))
    if markets_text:
        items.append(playout.Item("markets", "markets", STOCKS_CHAPTER_TITLE,
                                  markets_text))
    if not items:
        return None
    layout = playout.plan_layout(items, len(segments))
    logger.info("%s…: layout — morning covers %d of %d, %d detail(s) between shows",
                spec.token[:8], len(layout.covered), len(items),
                sum(1 for d in layout.details if d.gap))
    return layout


def _layout_chapters(layout, durations: Dict[str, float]
                     ) -> Dict[int, List[Tuple[str, float]]]:
    """Chapter rows for the layout's pieces, keyed as personal_chapter_pieces'
    *between*: Your morning and the commute before the first show, each
    detail before the hand-off it precedes."""
    out: Dict[int, List[Tuple[str, float]]] = {}
    if layout is None:
        return out
    if durations.get("morning"):
        out.setdefault(0, []).append((playout.MORNING_CHAPTER_TITLE,
                                      durations["morning"]))
    for d in layout.details:
        dur = durations.get(f"detail_{d.key}", 0.0)
        if dur:
            out.setdefault(d.gap, []).append((d.title, dur))
    return out


def _layout_sources(layout, researched: dict) -> Dict[str, List[str]]:
    """Outlets each researched piece credits, under the chapter that
    carries the piece's detail — or Your morning when it played whole
    there."""
    if layout is None:
        return {}
    raw: Dict[str, str] = {}
    for city, text in researched["local"]:
        raw[f"Your {city} brief"] = text
    if researched["commute"]:
        raw[ptravel.COMMUTE_CHAPTER_TITLE] = researched["commute"]
    if researched["topics"]:
        raw["Your topics"] = researched["topics"]
    if researched["sports"]:
        raw[psports.CHAPTER_TITLE] = researched["sports"]
    shown = {d.title for d in layout.details}
    out: Dict[str, List[str]] = {}
    for title, text in raw.items():
        where = title if title in shown else playout.MORNING_CHAPTER_TITLE
        names = named_sources(text)
        merged = out.setdefault(where, [])
        merged.extend(n for n in names if n not in merged)
    return out


def _city_index(spec: PersonalSpec, city: str) -> int:
    """A brief's piece key is its city's place in the member's list, so
    the chapter titled for a city is that city's brief even when an
    earlier city produced none (Nov 13 2026)."""
    try:
        return spec.cities.index(city) + 1
    except ValueError:
        return 0


def _ensure_cover(client, spec: PersonalSpec, state: dict, prefix: str) -> bool:
    """Upload the subscriber's artwork when it is missing or their name /
    city changed. Returns whether a cover exists for the feed to point at.
    Mutates state["cover_signature"] so the caller persists it."""
    sig = cover_signature(spec)
    if state.get("cover_signature") == sig:
        return True
    out = Path(tempfile.mkdtemp(prefix="np_cover_")) / "cover.jpg"
    try:
        if not render_cover(spec, ROOT / "assets" / "covers" / "nerra-daily.jpg", out):
            return bool(state.get("cover_signature"))
        _r2_put(client, f"{prefix}/cover.jpg", out.read_bytes(), "image/jpeg")
        state["cover_signature"] = sig
        logger.info("%s…: cover rendered", spec.token[:8])
        return True
    except Exception as exc:  # noqa: BLE001
        logger.info("%s…: cover skipped (%s)", spec.token[:8], exc)
        return bool(state.get("cover_signature"))
    finally:
        shutil.rmtree(out.parent, ignore_errors=True)


# ---------------------------------------------------------------------------
# Personalization (Oct 18 2026) — deterministic, no model or search call
# ---------------------------------------------------------------------------

#: Per run, per show: the segment's stories (chapters, headlines, digest
#: units, transcript) and its pauses. Computed once and shared by every
#: member, like the segment cache itself.
_STORIES: Dict[str, "pstories.SegmentStories"] = {}
_SILENCES: Dict[str, List[Tuple[float, float]]] = {}

#: Mira's pieces as the links prompt sizes them (words): intro, each
#: handoff, sign-off + disclosure — the length estimate before TTS.
_MIRA_WORDS = {"intro": 110, "handoff": 45, "signoff": 95}


def _stories_for(seg: Segment, path: Path) -> "pstories.SegmentStories":
    key = f"{seg.slug}:{seg.episode_num}:{path}"
    if key not in _STORIES:
        transcript = load_transcript(seg.transcript_path) if seg.transcript_path else None
        _STORIES[key] = pstories.segment_stories(
            seg, ROOT, cut_seconds=seg.cut_final_seconds,
            duration=_duration(path), transcript=transcript,
            private=bool(parse_private_ref(seg.audio_url)))
    return _STORIES[key]


def _silences_for(slug: str, path: Path) -> List[Tuple[float, float]]:
    key = f"{slug}:{path}"
    if key not in _SILENCES:
        _SILENCES[key] = pstories.detect_cut_silences(path)
    return _SILENCES[key]


def plan_personalization(
    spec: PersonalSpec,
    segments: List[Segment],
    cache: Dict[str, Path],
    past_rows: List[dict],
    target_date: dt.date,
    episode_num: int,
    extra_mira_words: int = 0,
) -> Tuple[EditionContext, List["pstories.Cut"], List["pstories.SegmentStories"]]:
    """Everything personal about today's edition, before any audio is made:
    what this listener already heard, which stories two of their shows both
    tell, what their settings trim, where their own subjects are, and the
    length estimate. Logs counts only — never the profile, a name or a city."""
    stories = [_stories_for(seg, cache[seg.slug]) for seg in segments]
    memory = (pstories.memory_notes(stories, past_rows, target_date)
              if episode_num > 1 else [])
    threads = pstories.week_threads(stories, past_rows, target_date)
    repeats = pstories.cross_repeats(stories)

    cuts: List[pstories.Cut] = []
    refused: Dict[str, int] = {}
    if spec.skip_repeats and repeats:
        silences = {s.slug: _silences_for(s.slug, cache[s.slug]) for s in stories
                    if any(r.later == s.slug for r in repeats)}
        cuts, why = pstories.plan_repeat_cuts(stories, repeats, silences)
        for _r, reason in why:
            refused[reason] = refused.get(reason, 0) + 1
    n = len(segments)
    words = (_MIRA_WORDS["intro"] + _MIRA_WORDS["handoff"] * max(0, n - 1)
             + _MIRA_WORDS["signoff"] + extra_mira_words)
    overhead = pstories.estimate_mira_seconds(words, n + 1)
    content = sum(s.duration for s in stories)
    if spec.target_minutes:
        target = spec.target_minutes * 60.0
        if overhead + content - sum(c.seconds for c in cuts) > target:
            silences = {s.slug: _silences_for(s.slug, cache[s.slug]) for s in stories}
            # Dec 15 2026 (proposal F): trims go least-theirs first — the
            # rundown's weights, "less like this" lowest — never the end
            # of whichever show is longest.
            scores = pshow.story_scores(stories, spec,
                                        past_rows=past_rows, target_date=target_date,
                                        repeats=repeats)
            cuts += pstories.plan_length_cuts(stories, target, overhead, silences,
                                              already=cuts,
                                              protect=topic_chapters(stories, spec),
                                              scores=scores)
    context = EditionContext(
        edition_number=episode_num, memory=memory, week_threads=threads,
        target_minutes=spec.target_minutes,
        weekday=target_date.weekday(), overhead_seconds=overhead,
        repeat_objects=repeats)
    logger.info(
        "%s…: personal — memory %d, threads %d, repeats %d, planned trims %d%s",
        spec.token[:8], len(memory), len(threads), len(repeats), len(cuts),
        (" refused " + ", ".join(f"{k}: {v}" for k, v in sorted(refused.items())))
        if refused else "")
    return context, cuts, stories


def topic_chapters(stories: List["pstories.SegmentStories"],
                   spec: PersonalSpec) -> List[Tuple[str, str]]:
    """Dec 15 2026: the story chapters on the member's own topics, which a
    length budget never trims (``plan_length_cuts(protect=)``). The match is
    the rundown's topic rule (``engine.personal_show.topic_matches``); no
    topics, nothing protected."""
    if not spec.topics:
        return []
    return [(s.slug, c.title) for s in stories for c in s.body_chapters()
            if pshow.topic_matches(pshow._story_title(s, c), spec.topics)]


def finish_context(context: EditionContext, stories: List["pstories.SegmentStories"],
                   kept: List["pstories.Cut"], spec: Optional[PersonalSpec] = None,
                   spans: Optional[Dict[str, List[Tuple[float, float]]]] = None,
                   ) -> EditionContext:
    """Fill in what depends on the cuts that actually rendered: the trims
    Mira must name, the repeat notes for every retelling still in the
    audio, the interest pointers (never to a trimmed story) and the length
    estimate."""
    by_slug = {s.slug: s for s in stories}
    if spec is not None:
        context.highlights = pstories.interest_highlights(
            stories, spec.topics, spec.profile, spans or {})
        logger.info("%s…: personal — %d trim(s) rendered, %d highlight(s)",
                    spec.token[:8], len(kept), len(context.highlights))
    context.trims = [
        {"slug": c.slug, "show": by_slug[c.slug].show_name, "title": c.title,
         "reason": c.reason, "earlier_show": c.earlier_show,
         "url": by_slug[c.slug].full_episode_url, "seconds": round(c.seconds, 1)}
        for c in kept]
    trimmed = {(c.slug, c.title) for c in kept}
    context.repeats = [
        f'{r.later_show} comes back to "{r.later_text}" — {r.earlier_show} '
        f'told it earlier today ("{r.earlier_text}").'
        for r in context.repeat_objects
        if not (r.chapter is not None and (r.later, r.chapter.title) in trimmed)
    ][:pstories.MAX_REPEAT_NOTES]
    content = sum(s.duration for s in stories) - sum(c.seconds for c in kept)
    context.estimated_minutes = round((context.overhead_seconds + content) / 60.0, 1)
    return context


def apply_cuts(cuts: List["pstories.Cut"], cache: Dict[str, Path],
               stories: List["pstories.SegmentStories"], workdir: Path,
               ) -> Tuple[Dict[str, Path], Dict[str, List[Tuple[float, float]]], List["pstories.Cut"]]:
    """Render each trimmed segment for this member (the shared cached file
    is never touched). A failed render drops that segment's cuts — the
    whole episode airs and nothing claims a trim that did not happen."""
    paths = {slug: p for slug, p in cache.items()}
    spans: Dict[str, List[Tuple[float, float]]] = {}
    kept: List[pstories.Cut] = []
    by_slug = {s.slug: s for s in stories}
    for slug in sorted({c.slug for c in cuts}):
        removed = pstories.removed_spans(cuts, slug)
        out = workdir / f"{slug}.trimmed{PIECE_SUFFIX}"
        dur = by_slug[slug].duration
        try:
            _run(pstories.cut_segment_cmd(cache[slug], out,
                                          pstories.keep_ranges(dur, removed), dur),
                 f"trim repeats {slug}")
        except Exception as exc:  # noqa: BLE001 — the whole episode still airs
            logger.warning("trim render failed for %s (%s) — segment airs whole", slug, exc)
            continue
        paths[slug] = out
        spans[slug] = removed
        kept.extend(c for c in cuts if c.slug == slug)
    return paths, spans, kept


# ---------------------------------------------------------------------------
# The show format (Dec 2 2026, engine.personal_show)
# ---------------------------------------------------------------------------

_OTHER_STORIES: Dict[str, "pstories.SegmentStories"] = {}


def _promo_cut(seg: Segment) -> Optional[float]:
    """The promo-cut point from the committed transcript (no audio
    needed) — what build_segment_cache sets on a cached segment."""
    if seg.cut_final_seconds is not None or not seg.transcript_path:
        return seg.cut_final_seconds
    transcript = load_transcript(seg.transcript_path)
    hit = find_promo_cut(transcript) if transcript else None
    return (hit["raw_seconds"] + seg.music_intro_offset) if hit else None


def _other_stories(seg: Segment) -> "pstories.SegmentStories":
    """A show outside the member's lineup, read from its committed text,
    chapters and transcript only — its audio is fetched only if picked."""
    key = f"{seg.slug}:{seg.episode_num}"
    if key not in _OTHER_STORIES:
        transcript = load_transcript(seg.transcript_path) if seg.transcript_path else None
        _OTHER_STORIES[key] = pstories.segment_stories(
            seg, ROOT, cut_seconds=_promo_cut(seg), duration=0.0,
            transcript=transcript, private=bool(parse_private_ref(seg.audio_url)))
    return _OTHER_STORIES[key]


class ShowPlan:
    """What the show format plans for one member before the links call."""

    def __init__(self):
        self.rundown: List[pshow.RundownItem] = []
        self.asides: List[pshow.AsideSlot] = []
        self.elsewhere: Optional[pshow.ElsewherePick] = None
        self.block = ""


def plan_show(spec: PersonalSpec, segments: List[Segment],
              stories: List["pstories.SegmentStories"], context: EditionContext,
              past_rows: List[dict], target_date: dt.date,
              segments_by_slug: Dict[str, Segment], cache: Dict[str, Path],
              spans: Dict[str, List[Tuple[float, float]]]) -> ShowPlan:
    """Rundown, asides, the elsewhere pick and the prompt block — no model
    call, logs counts only."""
    plan = ShowPlan()
    contents = {seg.slug: seg.content or "" for seg in segments_by_slug.values()}
    silences = {st.slug: _silences_for(st.slug, cache[st.slug]) for st in stories}
    hits = pshow.listener_hits(
        stories, spec, past_rows=past_rows,
        target_date=target_date, repeats=context.repeat_objects,
        contents=contents, spans=spans)
    plan.rundown = pshow.plan_rundown(hits, [s.slug for s in segments])
    plan.asides = pshow.plan_asides(hits, stories, silences, spans)
    others = [_other_stories(seg) for slug, seg in segments_by_slug.items()
              if slug not in spec.shows and not parse_private_ref(seg.audio_url)]
    try:
        salt = int(spec.token[:6], 16)
    except ValueError:
        salt = 0
    plan.elsewhere = pshow.pick_elsewhere(
        others, stories, spec,
        day_ordinal=target_date.toordinal() + salt, contents=contents)
    plan.block = pshow.show_prompt_block(plan.rundown, plan.asides,
                                         plan.elsewhere, len(segments))
    logger.info("%s…: show — %d hit(s), rundown %d, asides %d, elsewhere %s",
                spec.token[:8], len(hits), len(plan.rundown), len(plan.asides),
                ("match" if plan.elsewhere.matched else "rotation")
                if plan.elsewhere else "none")
    return plan


def _rundown_for(plan: ShowPlan, extras: dict, segments: List[Segment],
                 spans: Dict[str, List[Tuple[float, float]]],
                 inserts: Dict[str, List[Tuple[float, float, str]]],
                 durations: Dict[str, float], local_pieces: List[Path],
                 commute_piece, topics_piece, markets_piece,
                 sports_piece=None, layout=None) -> str:
    """The rundown's spoken text with each story's real place in THIS
    splice (intro, rundown, briefs, then the segments with their hand-offs
    and asides). The rundown's own length is estimated from its words —
    a few seconds either way, and the times are spoken in minutes."""
    head = durations.get("intro", 0.0)
    head += sum(_duration(p) for p in local_pieces)
    head += sum(_duration(p) for p in (commute_piece, topics_piece, sports_piece,
                                       markets_piece) if p)
    gaps = playout.gap_seconds(layout, durations) if layout is not None else {}
    head += durations.get("morning", 0.0) + gaps.get(0, 0.0)
    starts: Dict[str, float] = {}
    cursor = 0.0
    for i, seg in enumerate(segments):
        if i > 0:
            cursor += gaps.get(i, 0.0) + durations.get(f"handoff_{i}", 0.0)
        starts[seg.slug] = cursor
        cursor += durations.get(f"seg_{seg.slug}", 0.0)

    def place(it: pshow.RundownItem) -> Optional[float]:
        h = it.hit
        if h.slug not in starts:
            return None
        at = 0.0
        if h.chapter is not None and not h.lead:
            mapped = pstories.remap_time(h.chapter.start, spans.get(h.slug) or [])
            if mapped is None:
                return None
            at = pshow.shift_time(mapped, [(p, d) for p, d, _t in inserts.get(h.slug, [])])
        return starts[h.slug] + at

    first = segments[0].slug if segments else ""
    text = ""
    est = 0.0
    for _ in range(2):   # the rundown's length moves every time after it
        times = {}
        for it in plan.rundown:
            t = place(it)
            if t is not None:
                times[it.id] = head + est + t
        text = pshow.rundown_text(plan.rundown, extras["rundown"], times, first,
                                  extras["question"])
        est = pstories.estimate_mira_seconds(len(text.split()), 1)
    return text


def render_asides(plan: ShowPlan, extras: dict, seg_paths: Dict[str, Path],
                  workdir: Path, sting: Optional[Path]
                  ) -> Dict[str, List[Tuple[float, float, str]]]:
    """Splice Mira's asides into each segment at their planned pauses.
    A failed render leaves that segment whole (and its aside unsaid)."""
    from engine.audio import concatenate_audio

    inserts: Dict[str, List[Tuple[float, float, str]]] = {}
    for slot in plan.asides:
        text = extras["asides"].get(slot.id)
        if not text:
            continue
        slug = slot.hit.slug
        try:
            piece = _mira_piece(text, f"aside_{slot.id}", workdir, lead_in=sting)
            src = seg_paths[slug]
            parts = []
            for cmd, dest in pshow.split_points_cmds(src, workdir, [slot.at],
                                                     _duration(src), f"{slug}.{slot.id}"):
                _run(cmd, f"split {slug}")
                parts.append(dest)
            out = workdir / f"{slug}.{slot.id}.show{PIECE_SUFFIX}"
            concatenate_audio([parts[0], piece, parts[1]], out)
            seg_paths[slug] = out
            inserts.setdefault(slug, []).append((slot.at, _duration(piece), text))
        except Exception as exc:  # noqa: BLE001 — the show still airs whole
            logger.warning("aside %s in %s failed (%s) — segment airs without it",
                           slot.id, slug, exc)
    return inserts


def render_elsewhere(plan: ShowPlan, text: str, segments_by_slug: Dict[str, Segment],
                     cache: Dict[str, Path], cache_dir: Optional[Path],
                     workdir: Path, sting: Optional[Path]):
    """(piece, intro seconds, clip seconds, transcript) or None: Mira's
    lead-in plus the one story, fetched once per show per day."""
    from engine.audio import concatenate_audio

    pick = plan.elsewhere
    if pick is None or not text:
        return None
    slug = pick.hit.slug
    try:
        if slug not in cache and cache_dir is not None:
            cache.update(build_segment_cache([slug], segments_by_slug, cache_dir))
        if slug not in cache:
            return None
        clip = workdir / f"elsewhere_clip{PIECE_SUFFIX}"
        _run(pshow.elsewhere_clip_cmd(cache[slug], clip, pick.span), f"clip {slug}")
        lead = _mira_piece(text, "elsewhere_intro", workdir, lead_in=sting)
        out = workdir / f"elsewhere{PIECE_SUFFIX}"
        concatenate_audio([lead, clip], out)
        seg = segments_by_slug[slug]
        transcript = load_transcript(seg.transcript_path) if seg.transcript_path else None
        return (out, _duration(lead), _duration(clip),
                pshow.clip_transcript(transcript, pick.span))
    except Exception as exc:  # noqa: BLE001 — the edition ships without it
        logger.warning("elsewhere clip failed (%s) — left out", exc)
        return None


# ---------------------------------------------------------------------------
# Per-subscriber build
# ---------------------------------------------------------------------------

def build_for_spec(
    spec: PersonalSpec,
    target_date: dt.date,
    segments_by_slug: Dict[str, Segment],
    cache: Dict[str, Path],
    client,
    *,
    dry_run: bool,
    replace: bool = False,
    sting: Optional[Path] = None,
    stocks: Optional[Dict[str, dict]] = None,
    fmt: str = pshow.CLASSIC,
    cache_dir: Optional[Path] = None,
    outside_new: Optional[List[dict]] = None,
    sports_desk: Optional["psports.SportsDesk"] = None,
) -> bool:
    from engine.audio import concatenate_audio

    state_key = f"{PERSONAL_R2_PREFIX}/{spec.token}/episodes.json"
    state = (_r2_get_json(client, state_key) or {}) if client else {}
    episodes: List[dict] = state.get("episodes", [])
    date_iso = target_date.isoformat()
    previous = [e for e in episodes if e.get("date") == date_iso]
    late_fills = 0
    if previous and not replace:
        # Nov 8 2026: a show in the lineup that published after this
        # edition was built (Vancouver Daily News, 08:15 ET, after the
        # 7:00 ET wake) re-makes the day once, on the same GUID.
        from engine.personal_edition import late_shows

        late = late_shows(previous[0], spec.shows,
                          [s for s in segments_by_slug if s in cache])
        if not late:
            logger.info("%s…: already built today", spec.token[:8])
            return True
        late_fills = 1 + int(previous[0].get("late_fills", 0) or 0)
        logger.info("%s…: %d lineup show(s) published since today's "
                    "edition (%s) — re-making it", spec.token[:8],
                    len(late), ", ".join(late))
    elif previous:
        late_fills = int(previous[0].get("late_fills", 0) or 0)
    # A replaced day keeps its episode number and GUID (no duplicate in
    # the app) but gets a fresh filename so cached audio is re-fetched.
    revision = 1 + max((int(e.get("revision", 0)) for e in previous), default=0)
    if previous:
        episodes = [e for e in episodes if e.get("date") != date_iso]
        logger.info("%s…: replacing today's edition (revision %d)",
                    spec.token[:8], revision)

    segments = [segments_by_slug[s] for s in spec.shows
                if s in segments_by_slug and s in cache]
    if len(segments) < 2:
        logger.warning("%s…: only %d segment(s) available — skipped today",
                       spec.token[:8], len(segments))
        return False

    episode_num = (int(previous[0].get("episode_num", 0)) if previous
                   else 1 + max((int(e.get("episode_num", 0))
                                 for e in episodes), default=0))
    workdir = Path(tempfile.mkdtemp(prefix=f"np_{spec.token[:8]}_"))
    try:
        # The researched pieces come first now (Oct 18 2026): their length
        # feeds the edition's length estimate, and nothing in the links
        # call depends on them.
        commute_text = generate_commute(spec, target_date)
        local_texts = generate_local_briefs(spec, target_date,
                                            commute_ran=bool(commute_text))
        topics_text = generate_topics_brief(spec, target_date)
        sports_text = generate_sports(spec, sports_desk)
        # Dec 25 2026: news about their stocks, as often as they asked. A
        # rebuild of the day it was heard says it again.
        markets_text, stock_items = "", []
        stocks_heard = str(state.get("stocks_heard") or "")
        if "markets" in spec.effective_addons() and pstocks.is_due(
                spec.stock_news, target_date,
                "" if stocks_heard == date_iso else stocks_heard):
            markets_text, stock_items = pstocks.spoken_segment(
                member_tickers(spec), stocks or {}, spec.stock_news, target_date,
                shows_today=[(s.slug, s.show_name, s.content or "") for s in segments])
            if markets_text:
                stocks_heard = date_iso
        # Trips: the history before today, so a rebuild of the day hears
        # the same segment again rather than skipping it.
        heard_before = {k: [h for h in v if h.get("date") != date_iso]
                        for k, v in (state.get("trips_heard") or {}).items()}
        trip_out = generate_trip(spec, target_date, heard_before)
        trip_text = trip_out[2] if trip_out else None
        trip_title = ptravel.trip_chapter_title(trip_out[0]) if trip_out else ""
        trips_heard = (ptravel.record_trip_heard(heard_before, trip_out[0], trip_out[1],
                                                 target_date, spec.trips)
                       if trip_out else ptravel.prune_trip_heard(heard_before, spec.trips))
        extra_words = sum(len(t.split()) for _c, t in local_texts) + len(
            (topics_text or "").split()) + len((sports_text or "").split()) + len(
            markets_text.split()) + len(
            (commute_text or "").split()) + len((trip_text or "").split())

        # Personalization — deterministic, no model call: memory, repeats,
        # trims, interests. The audio trims render before the links so a
        # failed render never leaves Mira naming a trim that did not happen.
        context, planned, stories = plan_personalization(
            spec, segments, cache, episodes, target_date, episode_num, extra_words)
        seg_paths, spans, kept = apply_cuts(planned, cache, stories, workdir)
        context = finish_context(context, stories, kept, spec, spans)
        # Oct 29 2026 — more of the edition is theirs, still no new model
        # call: their stocks and where today's episodes name them, names that
        # link two of their shows, and the shows absent today.
        if spec.tickers or "markets" in spec.effective_addons():
            context.markets = market_notes(member_tickers(spec), segments)
        context.connections = cross_show_connections(segments, context.repeats)
        context.absent = absent_show_notes(spec, segments, target_date)
        context.outside = ppods.mira_lines(spec.podcasts, outside_new or [])
        logger.info("%s…: personal — %d stock note(s), %d connection(s), %d absent",
                    spec.token[:8], len(context.markets), len(context.connections),
                    len(context.absent))

        show_plan: Optional[ShowPlan] = None
        if fmt == pshow.SHOW:
            show_plan = plan_show(spec, segments, stories, context, episodes,
                                  target_date, segments_by_slug, cache, spans)
            context.show_block = show_plan.block

        links = generate_personal_links(spec, segments, target_date, context)
        links = ensure_trim_mentions(links, segments, context.trims,
                                     spec.target_minutes)

        durations: Dict[str, float] = {}
        extras = {"rundown": {}, "asides": {}, "elsewhere": "", "question": None}
        inserts: Dict[str, List[Tuple[float, float, str]]] = {}
        elsewhere_out = None
        if show_plan is not None:
            extras = pshow.parse_show_reply(
                links.get("_raw", ""), show_plan.rundown, show_plan.asides,
                show_plan.elsewhere, segments)
            question = extras["question"]
            if question:
                # The answer opens the piece right after its show.
                n = question["show"]
                ans = pshow.answer_sentence(question)
                if n < len(segments):
                    links["handoffs"][n - 1] = f"{ans} {links['handoffs'][n - 1]}"
                elif not (show_plan.elsewhere and extras["elsewhere"]):
                    links["signoff"] = f"{ans} {links['signoff']}"
                else:
                    extras["elsewhere"] = f"{ans} {extras['elsewhere']}"
                if not extras["rundown"]:
                    links["intro"] = (f"{links['intro']} And today's question: "
                                      f"{question['ask']} Listen for it.")
            inserts = render_asides(show_plan, extras, seg_paths, workdir, sting)
            elsewhere_out = render_elsewhere(show_plan, extras["elsewhere"],
                                             segments_by_slug, cache, cache_dir,
                                             workdir, sting)
            logger.info("%s…: show — rundown %d/%d, asides %d/%d, elsewhere %s, "
                        "question %s", spec.token[:8], len(extras["rundown"]),
                        len(show_plan.rundown), sum(len(v) for v in inserts.values()),
                        len(show_plan.asides), "yes" if elsewhere_out else "no",
                        "yes" if question else "no")

        intro = _mira_piece(links["intro"], "intro", workdir)
        durations["intro"] = _duration(intro)
        # Dec 16 2026: in the show format the edition leads with the key
        # item of every setting ("Your morning") and brings the rest back
        # between the shows (engine.personal_layout). Classic is unchanged.
        researched = {"local": list(local_texts), "commute": commute_text,
                      "topics": topics_text, "sports": sports_text}
        layout = None
        if show_plan is not None:
            layout = _plan_layout(spec, segments, local_texts, commute_text,
                                  topics_text, sports_text, markets_text)
        morning_piece = None
        detail_pieces: Dict[str, Path] = {}
        if layout is not None:
            if layout.morning:
                morning_piece = _mira_piece(layout.morning, "morning", workdir)
                durations["morning"] = _duration(morning_piece)
            for d in layout.details:
                piece = _mira_piece(d.text, f"detail_{d.key}", workdir,
                                    lead_in=sting if d.gap else None)
                durations[f"detail_{d.key}"] = _duration(piece)
                detail_pieces[d.key] = piece
            # Nothing below speaks a piece whole a second time.
            local_texts, commute_text, topics_text = [], None, None
            sports_text, markets_text = None, ""
        local_pieces: List[Path] = []
        for city, text in local_texts:
            i = _city_index(spec, city)
            piece = _mira_piece(text, f"local_{i}", workdir)
            durations[f"local_{i}"] = _duration(piece)
            local_pieces.append(piece)
        commute_piece = None
        if commute_text:
            commute_piece = _mira_piece(commute_text, "commute", workdir)
            durations["commute"] = _duration(commute_piece)
        topics_piece = None
        if topics_text:
            topics_piece = _mira_piece(topics_text, "topics", workdir)
            durations["topics"] = _duration(topics_piece)
        sports_piece = None
        if sports_text:
            sports_piece = _mira_piece(sports_text, "sports", workdir)
            durations["sports"] = _duration(sports_piece)
        markets_piece = None
        if markets_text:
            markets_piece = _mira_piece(markets_text, "markets", workdir)
            durations["markets"] = _duration(markets_piece)
        handoffs = []
        for i, text in enumerate(links["handoffs"], 1):
            # A detail just before the hand-off already carries the sting.
            mark = None if layout is not None and layout.at_gap(i) else sting
            piece = _mira_piece(text, f"handoff_{i}", workdir, lead_in=mark)
            durations[f"handoff_{i}"] = _duration(piece)
            handoffs.append(piece)
        trip_piece = None
        if trip_text:
            trip_piece = _mira_piece(trip_text, "trip", workdir, lead_in=sting)
            durations["trip"] = _duration(trip_piece)
        nudge = upgrade_nudge_line(spec, target_date, bool(researched["local"]))
        signoff_text = " ".join(x for x in (links["signoff"], nudge,
                                            MIRA_PERSONAL_DISCLOSURE) if x)
        signoff = _mira_piece(signoff_text, "signoff", workdir, lead_in=sting)
        durations["signoff"] = _duration(signoff)
        for seg in segments:
            durations[f"seg_{seg.slug}"] = _duration(seg_paths[seg.slug])
        elsewhere_piece = None
        elsewhere_title = ""
        if elsewhere_out is not None:
            elsewhere_piece = elsewhere_out[0]
            durations["elsewhere_intro"] = elsewhere_out[1]
            durations["elsewhere_clip"] = elsewhere_out[2]
            durations["elsewhere"] = _duration(elsewhere_piece)
            elsewhere_title = pshow.elsewhere_chapter_title(show_plan.elsewhere)
        rundown_piece = None
        rundown_said = ""
        if show_plan is not None and extras["rundown"]:
            rundown_said = _rundown_for(show_plan, extras, segments, spans,
                                        inserts, durations, local_pieces,
                                        commute_piece, topics_piece, markets_piece,
                                        sports_piece, layout=layout)
            if rundown_said:
                rundown_piece = _mira_piece(rundown_said, "rundown", workdir)
                durations["rundown"] = _duration(rundown_piece)

        splice: List[Path] = [intro]
        if rundown_piece:
            splice.append(rundown_piece)
        splice.extend(local_pieces)
        if commute_piece:
            splice.append(commute_piece)
        if topics_piece:
            splice.append(topics_piece)
        if sports_piece:
            splice.append(sports_piece)
        if markets_piece:
            splice.append(markets_piece)
        if morning_piece:
            splice.append(morning_piece)
        for i, seg in enumerate(segments):
            if layout is not None:
                splice.extend(detail_pieces[d.key] for d in layout.at_gap(i))
            if i > 0:
                splice.append(handoffs[i - 1])
            splice.append(seg_paths[seg.slug])
        if elsewhere_piece:
            splice.append(elsewhere_piece)
        if trip_piece:
            splice.append(trip_piece)
        splice.append(signoff)

        # Chapter math mirrors the splice: handoff i leads segment i; each
        # segment's own chapters after its lead become navigable chapters,
        # on the trimmed timeline.
        durations_for_chapters = dict(durations)
        for i in range(1, len(segments)):
            durations_for_chapters[f"handoff_{i}"] = durations.get(
                f"handoff_{i}", 0.0)
        subchapters = {st.slug: pstories.segment_subchapters(st, spans.get(st.slug, []))
                       for st in stories}
        for slug, rows in inserts.items():
            pts = [(p, d) for p, d, _t in rows]
            subchapters[slug] = [(t, pshow.shift_time(at, pts))
                                 for t, at in subchapters.get(slug, [])]

        between = _layout_chapters(layout, durations)

        filename = (f"Nerra_Personal_{target_date:%Y%m%d}"
                    + (f"_r{revision}" if previous else "") + ".mp3")
        final = workdir / filename
        concatenate_audio(splice, final, encode_args=EDITION_ENCODE_ARGS)
        total = _duration(final)
        title = personal_episode_title(target_date, segments, links.get("title") or "")
        logger.info("%s…: %0.1f min%s, %d segments%s%s%s", spec.token[:8],
                    total / 60,
                    f" (asked for {spec.target_minutes})" if spec.target_minutes else "",
                    len(segments),
                    f" + {len(local_pieces)} local brief(s)" if local_pieces else "",
                    (" + topics" if topics_piece else "")
                    + (" + sports" if sports_piece else "")
                    + (" + commute" if commute_piece else "")
                    + (" + trip" if trip_piece else ""),
                    f", {len(kept)} trim(s) {sum(c.seconds for c in kept):.0f}s" if kept else "")
        if dry_run or client is None:
            keep = os.environ.get("NP_KEEP_DIR")
            if keep:
                # Operator inspection of a dry run: the edition, its
                # chapters and transcripts, nothing uploaded.
                dest = Path(keep) / spec.token[:8]
                dest.mkdir(parents=True, exist_ok=True)
                shutil.copy2(final, dest / filename)
                pieces = personal_chapter_pieces(spec, segments, durations_for_chapters,
                                                 subchapters, trip_title,
                                                 elsewhere_title, between)
                (dest / "chapters.json").write_text(
                    json.dumps(build_chapters(pieces, title), indent=1))
                cues = transcript_entries(_transcript_pieces(
                    spec, segments, durations, links, local_texts, topics_text,
                    markets_text, signoff_text, spans, commute_text, trip_text,
                    show={"rundown": rundown_said, "inserts": inserts,
                          "elsewhere": (extras["elsewhere"], elsewhere_out[3],
                                        show_plan.elsewhere.hit.show)
                          if elsewhere_out else None},
                    sports_text=sports_text, layout=layout))
                (dest / "transcript.vtt").write_text(transcript_vtt(cues))
                logger.info("%s…: dry-run artifacts kept in %s", spec.token[:8], dest)
            return True

        chapter_pieces = personal_chapter_pieces(spec, segments,
                                                 durations_for_chapters, subchapters,
                                                 trip_title, elsewhere_title, between)
        chapters = build_chapters(chapter_pieces, title)
        # Nov 11 2026: the chapters inside the MP3 too (Apple Podcasts and
        # Overcast read only those; engine.audio_chapters). Before the size
        # is recorded and the upload reads the bytes.
        from engine.audio_chapters import embed_chapters_in_mp3
        embed_chapters_in_mp3(final, chapters, duration_s=total)
        # Outlets each brief credits by name → the episode notes.
        sources: Dict[str, List[str]] = _layout_sources(layout, researched)
        for (city, text) in local_texts:
            sources[f"Your {city} brief"] = named_sources(text)
        if commute_text:
            sources[ptravel.COMMUTE_CHAPTER_TITLE] = named_sources(commute_text)
        if topics_text:
            sources["Your topics"] = named_sources(topics_text)
        if sports_text:
            sources[psports.CHAPTER_TITLE] = named_sources(sports_text)
        if trip_text:
            sources[trip_title] = named_sources(trip_text)
        description, notes_html = episode_notes(
            spec, chapters["chapters"], sources_by_chapter=sources,
            segments=segments, trims=context.trims, absent=context.absent,
            stock_items=stock_items)
        cues = transcript_entries(_transcript_pieces(
            spec, segments, durations, links, local_texts, topics_text,
            markets_text, signoff_text, spans, commute_text, trip_text,
            show={"rundown": rundown_said, "inserts": inserts,
                  "elsewhere": (extras["elsewhere"], elsewhere_out[3],
                                show_plan.elsewhere.hit.show)
                  if elsewhere_out else None},
            sports_text=sports_text, layout=layout))
        tr_json_name, tr_vtt_name = transcript_filenames_for(date_iso)
        row = {
            "episode_num": episode_num,
            "date": date_iso,
            "title": title,
            "description": description,
            "notes_html": notes_html,
            "filename": filename,
            "duration_seconds": round(total, 1),
            "bytes": final.stat().st_size,
            "built_at": dt.datetime.now(dt.timezone.utc).isoformat(
                timespec="seconds").replace("+00:00", "Z"),
            "revision": revision if previous else 0,
            # Nov 8 2026: the shows this edition carried, so a later sweep
            # can tell a show that published afterwards (late_shows).
            "shows": [seg.slug for seg in segments],
            "late_fills": late_fills,
            "transcripts": [tr_json_name, tr_vtt_name],
            # Edition memory (Oct 18 2026): what this edition carried, so
            # tomorrow's Mira knows what the listener already heard. Public
            # episode text only; capped by engine.personal_stories.
            "contents": pstories.edition_contents(stories),
            "trimmed": [{"slug": t["slug"], "title": t["title"],
                         "reason": t["reason"]} for t in context.trims],
        }
        if show_plan is not None:
            # Dec 2 2026: counts only — what the show format delivered.
            row["format"] = pshow.SHOW
            row["show_parts"] = {
                "rundown": len(extras["rundown"]),
                "asides": sum(len(v) for v in inserts.values()),
                "elsewhere": show_plan.elsewhere.hit.slug if elsewhere_out else "",
                "question": bool(extras["question"]),
            }
        episodes.append(row)
        from engine.personal_edition import prune_episode_state

        episodes, dropped = prune_episode_state(episodes)
        dropped.extend(str(e.get("filename")) for e in previous
                       if e.get("filename") and e.get("filename") != filename)
        prefix = f"{PERSONAL_R2_PREFIX}/{spec.token}"
        has_cover = _ensure_cover(client, spec, state, prefix)
        _r2_put(client, f"{prefix}/{filename}", final.read_bytes(),
                "audio/mpeg")
        _r2_put(client, f"{prefix}/{chapters_filename_for(date_iso)}",
                json.dumps(chapters).encode("utf-8"), "application/json")
        _r2_put(client, f"{prefix}/{tr_json_name}",
                json.dumps(transcript_json(cues)).encode("utf-8"),
                "application/json")
        _r2_put(client, f"{prefix}/{tr_vtt_name}",
                transcript_vtt(cues).encode("utf-8"), "text/vtt")
        special_rows = _sync_special_audio(client, spec, state)
        _r2_put(client, state_key,
                json.dumps({"episodes": episodes,
                            "cover_signature": state.get("cover_signature", ""),
                            "special_files": state.get("special_files", []),
                            # Nov 13 2026: which trip angles this member
                            # has heard (engine.personal_travel) — only
                            # their current trips, so a removed trip
                            # leaves no trace.
                            "trips_heard": trips_heard,
                            # Dec 25 2026: the edition that last carried
                            # their stock news (weekly and monthly).
                            "stocks_heard": stocks_heard,
                            # Dec 15 2026: other podcasts' rows and what
                            # was delivered (engine.personal_podcasts).
                            "outside": state.get("outside") or {}}
                           ).encode("utf-8"),
                "application/json")
        _r2_put(client, f"{prefix}/feed.rss",
                build_personal_feed_xml(spec, episodes, cover=has_cover,
                                        specials=special_rows,
                                        outside=_outside_rows(state))
                .encode("utf-8"),
                "application/rss+xml")
        for old in dropped:
            _r2_delete(client, f"{prefix}/{old}")
        return True
    except Exception as exc:  # noqa: BLE001 — one subscriber never sinks the batch
        logger.error("%s…: build failed: %s", spec.token[:8], exc)
        return False
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _sync_special_audio(client, spec: PersonalSpec, state: dict) -> List[dict]:
    """Copy every released members-only series episode into this member's
    keyspace (server-side, once) and return the feed rows for them
    (Oct 18 2026, engine.specials). The Worker serves only
    ``personal/<token>/<file>``, so the copy is what lets a member's app
    fetch it with no Worker change. Mutates ``state["special_files"]``."""
    from engine.specials import member_feed_rows, private_key_from_ref

    have = set(state.get("special_files") or [])
    rows = []
    for row in member_feed_rows():
        name = row["filename"]
        if name not in have:
            try:
                src_bucket, src_key = private_key_from_ref(row["audio_ref"])
                client.copy_object(
                    Bucket=_bucket(), Key=f"{PERSONAL_R2_PREFIX}/{spec.token}/{name}",
                    CopySource={"Bucket": src_bucket, "Key": src_key},
                    ContentType="audio/mpeg", MetadataDirective="REPLACE")
            except Exception as exc:  # noqa: BLE001 — a missing special never sinks a feed
                logger.warning("%s…: special %s not copied: %s", spec.token[:8], name, exc)
                continue
            have.add(name)
        rows.append(row)
    state["special_files"] = sorted(have)
    return rows


def ensure_specials(spec: PersonalSpec, client) -> bool:
    """Rewrite a member's feed when a newly released series has episodes
    their feed does not carry yet — also on a day no edition was built
    (already built, or too few segments). Returns True when it rewrote."""
    from engine.specials import member_feed_rows

    wanted = {r["filename"] for r in member_feed_rows()}
    if not wanted:
        return False
    state_key = f"{PERSONAL_R2_PREFIX}/{spec.token}/episodes.json"
    state = _r2_get_json(client, state_key) or {}
    if wanted <= set(state.get("special_files") or []):
        return False
    rows = _sync_special_audio(client, spec, state)
    prefix = f"{PERSONAL_R2_PREFIX}/{spec.token}"
    _r2_put(client, state_key, json.dumps(state).encode("utf-8"), "application/json")
    _r2_put(client, f"{prefix}/feed.rss",
            build_personal_feed_xml(spec, state.get("episodes", []),
                                    cover=bool(state.get("cover_signature")),
                                    specials=rows,
                                    outside=_outside_rows(state)).encode("utf-8"),
            "application/rss+xml")
    logger.info("%s…: feed now carries %d members-only special episode(s)",
                spec.token[:8], len(rows))
    return True


def _outside_rows(state: dict) -> List[dict]:
    return list((state.get("outside") or {}).get("rows") or [])


def read_outside_feeds(specs: List[PersonalSpec], client) -> Dict[str, "ppods.FeedInfo"]:
    """Every followed outside podcast's feed, read once for the whole batch
    through the shared R2 cache (none in a dry run)."""
    urls = {p.url for spec in specs for p in spec.podcasts}
    if not urls:
        return {}

    def put(key: str, body: dict) -> None:
        _r2_put(client, key, json.dumps(body).encode("utf-8"), "application/json")

    try:
        return ppods.read_feeds(
            urls,
            cache_get=(lambda key: _r2_get_json(client, key)) if client else None,
            cache_put=put if client else None)
    except Exception as exc:  # noqa: BLE001 — Dec 21 2026: outside podcasts
        # are an add-on; their failure never costs a member the edition.
        logger.warning("outside podcasts: read failed, none today (%s)", exc)
        return {}


def sync_outside(spec: PersonalSpec, target_date: dt.date,
                 feeds: Dict[str, "ppods.FeedInfo"], client) -> List[dict]:
    """Put a member's new outside episodes in their feed (Dec 15 2026,
    engine.personal_podcasts) — also on a day no edition is built. Returns
    the rows dated today (added by this run or an earlier one), for Mira's
    lines in the edition."""
    state_key = f"{PERSONAL_R2_PREFIX}/{spec.token}/episodes.json"
    state = (_r2_get_json(client, state_key) or {}) if client else {}
    before = state.get("outside") or {}
    if not spec.podcasts and not before.get("rows"):
        return []
    after, added = ppods.deliver(spec.podcasts, feeds, before, target_date)
    logger.info("%s…: other podcasts — %d followed, %d new today",
                spec.token[:8], len(spec.podcasts), len(added))
    today = [r for r in after.get("rows", []) if r.get("date") == target_date.isoformat()]
    if client is None or ppods.state_json(after) == ppods.state_json(before):
        return today
    state["outside"] = after
    prefix = f"{PERSONAL_R2_PREFIX}/{spec.token}"
    _r2_put(client, state_key, json.dumps(state).encode("utf-8"), "application/json")
    from engine.specials import member_feed_rows

    have = set(state.get("special_files") or [])
    specials = [r for r in member_feed_rows() if r["filename"] in have]
    _r2_put(client, f"{prefix}/feed.rss",
            build_personal_feed_xml(spec, state.get("episodes", []),
                                    cover=bool(state.get("cover_signature")),
                                    specials=specials,
                                    outside=_outside_rows(state)).encode("utf-8"),
            "application/rss+xml")
    return today


def _eastern_today() -> dt.date:
    """The edition date: EASTERN, like every schedule in the network
    (Oct 28 2026 — the UTC date flips at 8 pm Eastern, onto a day whose
    episodes do not exist until the next morning)."""
    from zoneinfo import ZoneInfo
    return dt.datetime.now(ZoneInfo("America/New_York")).date()


def _available_count(spec, segments_by_slug: Dict[str, "Segment"]) -> int:
    return sum(1 for s in spec.shows if s in segments_by_slug)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--specs", default="",
                        help="Local JSON file of subscriber specs")
    parser.add_argument("--fetch", action="store_true",
                        help="Fetch specs from the Worker admin endpoint")
    parser.add_argument("--date", default="",
                        help="Edition date YYYY-MM-DD (default: today, Eastern)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Assemble but upload nothing")
    parser.add_argument("--only", default="",
                        help="Build one subscriber (feed token) — the "
                             "Worker's on-demand path")
    parser.add_argument("--replace", action="store_true",
                        help="Re-make the date even if it was already built")
    parser.add_argument("--weekly-free", action="store_true",
                        help="Also build the free accounts' weekly edition "
                             "(automatic on Sundays with --fetch)")
    parser.add_argument("--format", default=None, choices=[pshow.CLASSIC, pshow.SHOW],
                        help="Edition format (default: NERRA_PERSONAL_FORMAT, "
                             "else show). 'show' adds the rundown, Mira's "
                             "asides, Elsewhere on Nerra and today's question")
    args = parser.parse_args()
    fmt = pshow.edition_format(args.format)
    logger.info("edition format: %s", fmt)

    if not args.specs and not args.fetch:
        parser.error("one of --specs / --fetch is required")

    target_date = (dt.date.fromisoformat(args.date) if args.date
                   else _eastern_today())
    specs = load_specs(args)
    if args.only:
        specs = [s for s in specs if s.token == args.only.strip().lower()]
        if not specs:
            logger.error("--only: no active subscriber with that token")
            return 1
    # Dec 15 2026 (proposal B): on Sundays the free accounts get a short
    # edition of their own lineup, built after (and never instead of) the
    # members'. Not on an --only rebuild, which is one paying member.
    weekly: List[PersonalSpec] = []
    if not args.only and (args.weekly_free or (
            args.fetch and target_date.weekday() == WEEKLY_FREE_WEEKDAY)):
        weekly = fetch_weekly_free_specs()
        paid = {s.token for s in specs}
        weekly = [w for w in weekly if w.token not in paid]
    n_paid = len(specs)
    specs = specs + weekly
    if not specs:
        logger.info("no active subscribers — nothing to do")
        return 0

    # Sep 24 2026: the member vocabulary is wider than the Nerra Daily
    # lineup (engine.personal_edition.PERSONAL_EXTRA_SHOW_SLUGS), so the
    # discovery runs on the widened spec; the Daily's own spec is unchanged.
    from engine.personal_edition import personal_edition_spec
    # Oct 13 2026: members-only episodes (engine.access) are discovered too
    # — they exist for exactly these editions.
    all_segments, _missing = discover_segments(
        personal_edition_spec(), ROOT, target_date, include_members=True)
    segments_by_slug = {s.slug: s for s in all_segments}
    # Oct 28 2026: an on-demand build (activation, "Build my edition now")
    # asked for a day the morning slate has not published yet — between
    # midnight and ~4 am Eastern — builds nothing and leaves a new member's
    # feed empty. One member, too few segments: build the previous day,
    # which has every show it is going to have.
    if args.only and specs and _available_count(specs[0], segments_by_slug) < 2:
        earlier = target_date - dt.timedelta(days=1)
        prev_segments, _ = discover_segments(
            personal_edition_spec(), ROOT, earlier, include_members=True)
        prev_by_slug = {s.slug: s for s in prev_segments}
        if _available_count(specs[0], prev_by_slug) >= 2:
            logger.info("%s…: %s has %d of the lineup's shows so far — "
                        "building %s instead", specs[0].token[:8], target_date,
                        _available_count(specs[0], segments_by_slug), earlier)
            target_date, segments_by_slug = earlier, prev_by_slug
    needed = sorted({slug for spec in specs for slug in spec.shows})
    cache_root = Path(tempfile.gettempdir()) / f"np_cache_{target_date:%Y%m%d}"
    cache = build_segment_cache(needed, segments_by_slug, cache_root)

    sting = ensure_sting(cache_root)

    client = None if args.dry_run else _r2_client()
    # Dec 25 2026: news about every company a member follows, once per
    # company (engine.stock_news), kept in R2 for My Nerra and the app.
    wanted = list(dict.fromkeys(
        t for spec in specs if "markets" in spec.effective_addons() or spec.tickers
        for t in member_tickers(spec)))
    stocks = refresh_stock_news(wanted, target_date, client)
    # Dec 15 2026: other podcasts members follow — one read per feed.
    outside_feeds = read_outside_feeds(specs, client)
    # Dec 15 2026: one shared research pass per followed team per day.
    sports_desk = make_sports_desk(target_date, client, specs)
    built = 0
    for spec in specs:
        outside_new: List[dict] = []
        try:
            outside_new = sync_outside(spec, target_date, outside_feeds, client)
        except Exception as exc:  # noqa: BLE001 — one subscriber never sinks the batch
            logger.error("%s…: other podcasts sync failed: %s", spec.token[:8], exc)
        if build_for_spec(spec, target_date, segments_by_slug, cache,
                          client, dry_run=args.dry_run,
                          replace=args.replace, sting=sting, stocks=stocks,
                          fmt=fmt, cache_dir=cache_root,
                          outside_new=outside_new,
                          sports_desk=sports_desk):
            built += 1
        if client is not None and not spec.weekly_free:
            try:
                ensure_specials(spec, client)
            except Exception as exc:  # noqa: BLE001 — one subscriber never sinks the batch
                logger.error("%s…: specials sync failed: %s", spec.token[:8], exc)
    logger.info("built %d/%d personal editions for %s (%d paid, %d free weekly)",
                built, len(specs), target_date, n_paid, len(specs) - n_paid)
    if sports_desk.calls:
        logger.info("sports: %d research call(s) for %d followed name(s)",
                    sports_desk.calls, len(sports_desk.reports))
    # Dec 22 2026: these calls reach no credit file (this job commits
    # nothing), so print what xAI charged. No member data in the line.
    from digests.xai_grok import run_billing
    ai = run_billing()
    logger.info("AI text and search: $%.3f over %d call(s), %d of them unpriced; "
                "speech is not in this figure", ai["usd"], ai["calls"], ai["unpriced"])
    return 0 if built or not specs else 1


if __name__ == "__main__":
    raise SystemExit(main())
