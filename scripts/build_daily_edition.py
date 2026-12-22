#!/usr/bin/env python3
"""Assemble and publish one Nerra Daily edition episode.

Splices the day's already-published English episode MP3s (downloaded back
from R2) into a single combined episode with Mira's host links between
them, then publishes it through the network's standard virtual-show
surface (RSS via ``engine.publisher.update_rss_feed``, summaries JSON,
chapters JSON, digest markdown -> blog, ``generate_html`` pages). See
``engine/daily_edition.py`` for the design rules and
``docs/nerra_daily.md`` for the operational contract.

Cost profile per episode: one small Grok call (link writing), a few
thousand characters of Grok TTS for Mira, ffmpeg CPU, one R2 upload.
No show content is regenerated.

Usage (workflow runs the first form):

    python scripts/build_daily_edition.py --edition en --when-ready
    python scripts/build_daily_edition.py --edition en --date 2026-08-21 --force
    python scripts/build_daily_edition.py --edition en --dry-run

Exit codes: 0 = published, already published, or cleanly waiting
(--when-ready); 1 = a real failure.
"""

from __future__ import annotations

import argparse
import re
import datetime as dt
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.daily_edition import (  # noqa: E402
    EditionSpec,
    MIRA_AI_DISCLOSURE,
    Segment,
    aoai_new_episode,
    build_chapters,
    build_digest_md,
    build_edition_metrics,
    build_find_prompt,
    build_links_prompt,
    daily_title,
    edition,
    expected_slugs,
    fallback_links,
    feed_description,
    find_promo_cut,
    load_transcript,
    EDITION_ENCODE_ARGS,
    PIECE_SUFFIX,
    mira_piece_cmd,
    parse_find_text,
    parse_links_json,
    ready_decision,
    release_window,
    rerunning_shows,
    segment_trim_cmd,
)

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s",
                    stream=sys.stdout)
logger = logging.getLogger("nerra_daily")

#: The ready-gate rule lives in engine.daily_edition (``ready_decision``,
#: ``RELEASE_EASTERN`` / ``HOLD_UNTIL_EASTERN``). History: 14:00 -> 12:00
#: UTC (Aug 2026, land by 6am Pacific) -> 13:00 UTC (Oct 2 2026) -> a fixed
#: Pacific release (Oct 8 2026: 07:50 PT, live by ~8:00) -> a fixed EASTERN
#: release (Oct 17 2026, operator-directed): the gate opens at 06:35 Eastern
#: so the edition is live by 7:00 AM New York with every edition show of the
#: morning in it, and holds for a straggler until 06:50. The punctual
#: triggers are workers/scheduler's Eastern-clock dispatches; the GitHub
#: sweeps in nerra-daily.yml are the delayed fallback.

LINKS_MODEL = os.environ.get("NERRA_DAILY_LINKS_MODEL", "grok-4.3")


def _summaries_path(spec: EditionSpec) -> Path:
    return ROOT / spec.digest_dir / f"summaries_{spec.slug}.json"


def _already_published(spec: EditionSpec, target_date: dt.date) -> bool:
    path = _summaries_path(spec)
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8")) or {}
    except (OSError, json.JSONDecodeError):
        return False
    return any(
        e.get("date") == target_date.isoformat()
        for e in data.get("summaries", [])
        if isinstance(e, dict)
    )


def _append_summary(
    spec: EditionSpec,
    target_date: dt.date,
    content: str,
    episode_num: int,
    episode_title: str,
    audio_url: str,
) -> None:
    """Standard wrapped summaries shape (newest first, 30-entry cap), with
    the entry dated to the EDITION date — that date is the build's
    idempotency key, so it must never drift to a rerun's wall clock (which
    is why this does not reuse ``save_summary_to_github_pages``)."""
    path = _summaries_path(spec)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"podcast": spec.name, "summaries": []}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("summaries"), list):
                data = loaded
        except (OSError, json.JSONDecodeError):
            logger.warning("rewriting unreadable summaries file %s", path)
    data["summaries"].insert(0, {
        "date": target_date.isoformat(),
        "datetime": dt.datetime.now(dt.timezone.utc).isoformat(),  # aware, like engine.publisher
        "content": content,
        "episode_num": episode_num,
        "episode_title": episode_title,
        "audio_url": audio_url,
        "rss_url": f"https://nerranetwork.com/{spec.feed_file}",
    })
    data["summaries"] = data["summaries"][:30]
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False),
                    encoding="utf-8")


def _annotate(kind: str, message: str) -> None:
    """GitHub Actions annotation. Workflow commands must START the line,
    so this bypasses the logger (whose format prefixes the level name and
    would make GitHub ignore the command) — the backfill_content_lake
    convention."""
    print(f"::{kind}::{message}", flush=True)
    (logger.error if kind == "error" else logger.warning)(message)


#: An ffmpeg trim or join of a segment takes seconds; ten minutes is a hang.
SUBPROCESS_TIMEOUT_S = 600


def _run(cmd: List[str], what: str) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          timeout=SUBPROCESS_TIMEOUT_S)
    if proc.returncode != 0:
        raise RuntimeError(f"{what} failed: {proc.stderr[-800:]}")


def _rerunning_after_hold(missing: List[str], target_date: dt.date,
                          now_utc: dt.datetime) -> List[str]:
    """Missing roster shows with a run-show run started after the hold that
    has not yet woken the gate (``engine.daily_edition.rerunning_shows``).

    Reads the GitHub Actions API with the workflow token. Any failure reads
    as "none" and the gate behaves as it did before Oct 23 2026, so the
    7:00 ET release never waits on an unreachable API.
    """
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not (missing and token and repo):
        return []
    import requests

    _release, hold_until = release_window(target_date)
    headers = {"Authorization": f"Bearer {token}",
               "Accept": "application/vnd.github+json"}
    base = f"https://api.github.com/repos/{repo}/actions"
    try:
        # Every status: a run held by the per-show lock reads pending or
        # waiting, not queued. rerunning_shows drops the completed ones.
        resp = requests.get(
            f"{base}/workflows/run-show.yml/runs", headers=headers, timeout=20,
            params={"per_page": 100,
                    "created": f">={hold_until.strftime('%Y-%m-%dT%H:%M:%SZ')}"})
        resp.raise_for_status()
        runs = [r for r in resp.json().get("workflow_runs") or []
                if r.get("status") != "completed"]
        for run in runs:
            resp = requests.get(f"{base}/runs/{run['id']}/jobs", headers=headers,
                                timeout=20, params={"per_page": 50})
            resp.raise_for_status()
            run["jobs"] = resp.json().get("jobs") or []
    except Exception as exc:  # noqa: BLE001 — fail open to the old rule
        _annotate("warning", f"could not read re-running shows ({exc}); "
                             "the gate decides without them")
        return []
    return rerunning_shows(runs, missing, hold_until=hold_until, now_utc=now_utc)


#: Oct 30 2026: once the segment loop has spent this long, each remaining
#: download gets one attempt — a slow CDN morning costs minutes, never the
#: hours Ep069 lost (81 silent minutes, published 12:17 UTC).
SEGMENT_LOOP_BUDGET_S = 20 * 60


def _download(url: str, dest: Path, label: str = "", *, attempts: int = 3) -> None:
    # Oct 30 2026: bounded and logged (engine.http_download) — Ep069 sat 81
    # silent minutes in this loop behind a read-timeout-only download.
    from engine.http_download import download_to

    download_to(url, dest, label=label, attempts=attempts)


def _generate_links(
    spec: EditionSpec,
    segments: List[Segment],
    target_date: dt.date,
    aoai_today: Optional[dict],
    tracker: Optional[dict],
    *,
    skip_llm: bool,
) -> tuple:
    """Returns ``(links, source)`` where source is ``"llm"`` or
    ``"fallback"`` — recorded in the edition metrics so a quietly failing
    LLM (every day on announcer lines) is visible, not just logged."""
    handoff_count = max(0, len(segments) - 1)
    # Oct 11 2026: two attempts. Ep051 lost every handoff to one unusable
    # reply; the fallback reads the shows' titles back, which is a much
    # weaker edition than a second call costs (~$0.01).
    for attempt in (1, 2):
        if skip_llm:
            break
        try:
            from digests.xai_grok import grok_generate_text

            prompt = build_links_prompt(spec, ROOT, segments, target_date, aoai_today)
            # Budget follows the rundown: ~75 words a handoff plus the
            # intro, title and sign-off. A fixed 2,500 was fine for nine
            # segments and would truncate the JSON at twenty-five.
            text, meta = grok_generate_text(
                prompt=prompt, model=LINKS_MODEL, temperature=0.7,
                max_tokens=max(2500, 900 + 140 * handoff_count),
                timeout_seconds=600,
            )
            if tracker is not None:
                usage = (meta or {}).get("usage")
                from engine.tracking import record_llm_usage
                record_llm_usage(
                    tracker, "edition_links_generation",
                    int(getattr(usage, "prompt_tokens", 0) or 0),
                    int(getattr(usage, "completion_tokens", 0) or 0),
                    model=str((meta or {}).get("model") or LINKS_MODEL),
                    billed=usage,
                )
            links = parse_links_json(text, handoff_count)
            if links:
                # Oct 16 2026: a handoff must introduce the segment that
                # follows it (Ep049/055/057 shifted by one from mid-edition).
                # Nov 3 2026: realign BEFORE the variety revision — the
                # revision used to judge (and rewrite) the shifted draft
                # against the wrong segments, and the realigned text then
                # shipped unrevised.
                from engine.daily_edition import realign_handoffs
                links = realign_handoffs(links, segments)
                links = _enforce_handoff_variety(
                    links, prompt, segments, handoff_count, tracker)
                return links, "llm"
            from engine.daily_edition import links_reply_problem
            _annotate("warning", f"Nerra Daily link generation attempt {attempt} "
                                 f"returned an unusable reply: "
                                 f"{links_reply_problem(text, handoff_count) or 'unknown'}")
        except Exception as exc:  # noqa: BLE001 — links must never sink the edition
            _annotate("warning", f"Nerra Daily link generation attempt {attempt} "
                                 f"failed ({exc})")
            if "timeout" in type(exc).__name__.lower() or "timed out" in str(exc).lower():
                break  # a second 600 s wait would push the 8am release
    if not skip_llm:
        _annotate("warning", "Nerra Daily links — using the deterministic fallback")
    return fallback_links(spec, segments, target_date), "fallback"


def _enforce_handoff_variety(links: dict, prompt: str, segments: List[Segment],
                             handoff_count: int, tracker: Optional[dict]) -> dict:
    """One corrective call when the draft opens too many handoffs with the
    show name (``engine.daily_edition.handoff_revision_prompt``). Best-effort:
    any failure keeps the first draft, whose count is still recorded."""
    from engine.daily_edition import adopt_revised_handoffs, handoff_revision_prompt

    revision = handoff_revision_prompt(prompt, links, segments)
    if revision is None:
        return adopt_revised_handoffs(links, None, segments)
    revised = None
    try:
        from digests.xai_grok import grok_generate_text

        text, meta = grok_generate_text(
            prompt=revision, model=LINKS_MODEL, temperature=0.7,
            max_tokens=max(2500, 900 + 140 * handoff_count),
            timeout_seconds=600,
        )
        if tracker is not None:
            usage = (meta or {}).get("usage")
            from engine.tracking import record_llm_usage
            record_llm_usage(
                tracker, "edition_links_revision",
                int(getattr(usage, "prompt_tokens", 0) or 0),
                int(getattr(usage, "completion_tokens", 0) or 0),
                model=str((meta or {}).get("model") or LINKS_MODEL),
                billed=usage,
            )
        revised = parse_links_json(text, handoff_count)
        if revised:
            # The revision is judged on the segments it introduces, like
            # the draft it replaces (Nov 3 2026).
            from engine.daily_edition import realign_handoffs
            revised = realign_handoffs(revised, segments)
    except Exception as exc:  # noqa: BLE001 — the first draft still ships
        _annotate("warning", f"Nerra Daily handoff revision failed ({exc}) "
                             "— keeping the first draft")
    return adopt_revised_handoffs(links, revised, segments)


def _generate_daily_find(
    spec: EditionSpec,
    segments: List[Segment],
    target_date: dt.date,
    tracker: Optional[dict],
) -> Optional[str]:
    """Mira's field note: one web-search-grounded item of her own for the
    episode midpoint. Best-effort — None (skip the segment) on any
    failure or an honest SKIP from the model; never fabricated filler."""
    if not spec.daily_find or not spec.find_prompt_file:
        return None
    try:
        from digests.xai_grok import (
            drain_search_usage, grok_generate_text, search_billing,
        )

        prompt = build_find_prompt(spec, ROOT, segments, target_date)
        text, meta = grok_generate_text(
            prompt=prompt, model=LINKS_MODEL, temperature=0.7,
            max_tokens=900, timeout_seconds=600, enable_web_search=True,
        )
        if tracker is not None:
            from engine.tracking import record_llm_usage, record_search_usage

            usage = (meta or {}).get("usage")
            record_llm_usage(
                tracker, "edition_find_generation",
                int(getattr(usage, "prompt_tokens", 0) or 0),
                int(getattr(usage, "completion_tokens", 0) or 0),
                model=str((meta or {}).get("model") or LINKS_MODEL),
                billed=usage,
            )
            search = drain_search_usage()
            if search.get("calls"):
                record_search_usage(
                    tracker,
                    calls=search.get("calls", 0),
                    sources=search.get("sources", 0),
                    prompt_tokens=search.get("input_tokens", 0),
                    completion_tokens=search.get("output_tokens", 0),
                    model=LINKS_MODEL,
                    **search_billing(search),
                )
        find_text = parse_find_text(text)
        if find_text is None:
            logger.info("field note skipped today (model returned SKIP or "
                        "an unusable shape)")
        return find_text
    except Exception as exc:  # noqa: BLE001 — the field note never sinks the edition
        logger.warning("field-note generation failed (%s) — segment skipped", exc)
        return None


def _tts_mira(spec: EditionSpec, text: str, dest: Path, tracker: Optional[dict]) -> Path:
    from engine.tts import synthesize

    api_key = os.environ.get("GROK_API_KEY") or os.environ.get("XAI_API_KEY") or ""
    if not api_key:
        raise RuntimeError("GROK_API_KEY / XAI_API_KEY required for Mira TTS")
    # Positional (text, voice_id, output_path) — voice_id as kwarg TypeErrors.
    synthesize(text, spec.voice_id, dest, api_key=api_key,
               provider="grok", language_code=spec.language)
    if tracker is not None:
        from engine.tracking import record_tts_usage
        record_tts_usage(tracker, len(text), provider="grok")
    return dest


def build_edition(
    spec: EditionSpec,
    target_date: dt.date,
    *,
    skip_llm: bool = False,
    dry_run: bool = False,
) -> int:
    from engine.audio import concatenate_audio, get_audio_duration, measure_loudness
    from engine.daily_edition import discover_lineup
    from engine.publisher import (
        apply_op3_prefix,
        get_next_episode_number,
        update_rss_feed,
    )
    from engine.titles import clip_words
    from engine.tracking import create_tracker, save_usage

    lineup = discover_lineup(spec, ROOT, target_date)
    segments, missing, skipped = lineup.segments, lineup.missing, lineup.skipped
    if skipped:
        logger.info("building without show(s) that skipped today: %s",
                    ", ".join(f"{s['slug']} ({s['reason']})" for s in skipped))
    if missing:
        # Loud: an expected show absent at build time means the published
        # edition is INCOMPLETE for the day even though the build succeeds
        # (Offshore North published 17:04 on 2026-08-24, after the 15:07
        # force-build — the Monday edition shipped without it). The
        # annotation + the metrics record make the miss countable.
        _annotate("warning",
                  f"building the {target_date} edition WITHOUT expected "
                  f"show(s): {', '.join(missing)} — they had not published "
                  "at build time")
    if len(segments) < spec.min_segments:
        _annotate("error",
                  f"only {len(segments)} segment(s) available for "
                  f"{target_date} — refusing to publish below the "
                  f"{spec.min_segments}-segment floor")
        return 1
    logger.info("lineup today (%d segments): %s", len(segments),
                ", ".join(s.slug for s in segments))

    digest_dir = ROOT / spec.digest_dir
    digest_dir.mkdir(parents=True, exist_ok=True)
    feed_path = ROOT / spec.feed_file
    episode_num = get_next_episode_number(feed_path, digest_dir)
    aoai_today = aoai_new_episode(ROOT, target_date)
    tracker = create_tracker(spec.name, episode_num)

    workdir = Path(tempfile.mkdtemp(prefix=f"{spec.slug}_"))
    try:
        # --- Segments FIRST (before any LLM/TTS spend): download, locate
        # the promo cut, trim + re-encode. A failing segment (404 on a
        # fallback audio_url after an R2 upload failure, a transient CDN
        # error) is DROPPED loudly rather than sinking the whole edition —
        # Mira's links are written afterward against the survivors, so the
        # rundown she speaks always matches what actually spliced.
        pieces: List[Path] = []
        chapter_pieces: List[tuple] = []
        survivors: List[Segment] = []
        dropped: List[str] = []
        import time as _time
        loop_started = _time.monotonic()
        for seg in segments:
            raw = workdir / f"raw_{seg.slug}.mp3"
            trimmed = workdir / f"seg_{seg.slug}{PIECE_SUFFIX}"
            try:
                over_budget = _time.monotonic() - loop_started > SEGMENT_LOOP_BUDGET_S
                _download(seg.audio_url, raw, label=f"{seg.slug} Ep{seg.episode_num}",
                          attempts=1 if over_budget else 3)
                cut_final = None
                if seg.transcript_path:
                    transcript = load_transcript(seg.transcript_path)
                    hit = find_promo_cut(transcript) if transcript else None
                    if hit:
                        cut_final = hit["raw_seconds"] + seg.music_intro_offset
                        seg.cut_kind = hit["kind"]
                        seg.cut_anchor = str(hit.get("anchor") or "")
                if cut_final is None:
                    logger.warning("no promo cut found for %s Ep%s — segment "
                                   "ships whole (plug included)",
                                   seg.slug, seg.episode_num)
                _run(segment_trim_cmd(raw, trimmed, cut_final),
                     f"trim/encode {seg.slug}")
            except Exception as exc:  # noqa: BLE001 — one segment never sinks the day
                _annotate("warning",
                          f"segment {seg.slug} Ep{seg.episode_num} dropped "
                          f"from the edition: {exc}")
                dropped.append(seg.slug)
                continue
            finally:
                raw.unlink(missing_ok=True)
            seg.cut_final_seconds = cut_final
            seg.duration_seconds = get_audio_duration(trimmed) or 0.0
            logger.info("segment %s Ep%s: cut %s (%s), %.0f s",
                        seg.slug, seg.episode_num,
                        f"{cut_final:.1f} s" if cut_final is not None else "none",
                        seg.cut_kind or "whole", seg.duration_seconds)
            survivors.append(seg)
            pieces.append(trimmed)

        segments = survivors
        if len(segments) < spec.min_segments:
            _annotate("error",
                      f"only {len(segments)} segment(s) assembled for "
                      f"{target_date} — below the {spec.min_segments}-segment "
                      "floor; not publishing")
            return 1

        links, links_source = _generate_links(spec, segments, target_date,
                                              aoai_today, tracker,
                                              skip_llm=skip_llm)

        # --- Mira's links: TTS + normalize to the segment format.
        def mira(name: str, text: str) -> Path:
            # WAV straight from Grok: her voice is encoded lossy once, in
            # the finished edition.
            raw = workdir / f"mira_{name}_raw.wav"
            out = workdir / f"mira_{name}{PIECE_SUFFIX}"
            try:
                _tts_mira(spec, text, raw, tracker)
            except RuntimeError:
                if not dry_run:
                    raise
                # Dry runs without credentials still validate the full
                # splice: stand in 2 s of near-silence per link (pure
                # digital silence makes loudnorm/lame degenerate).
                _run(["ffmpeg", "-y", "-f", "lavfi",
                      "-i", "anoisesrc=r=44100:c=pink:a=0.005", "-t", "2",
                      "-ac", "2", "-c:a", "pcm_s16le", str(raw)],
                     f"placeholder noise {name}")
            _run(mira_piece_cmd(raw, out), f"process mira {name}")
            raw.unlink(missing_ok=True)
            return out

        intro_piece = mira("intro", links["intro"])
        handoff_pieces = [
            mira(f"handoff_{i}", text)
            for i, text in enumerate(links["handoffs"], 1)
        ]
        signoff_piece = mira(
            "signoff", f"{links['signoff']} {MIRA_AI_DISCLOSURE}")

        # Mira's field note — her own web-grounded discovery, spoken at
        # the episode midpoint under its own chapter (skipped cleanly on
        # any failure).
        find_text = None if skip_llm else _generate_daily_find(
            spec, segments, target_date, tracker)
        find_piece = mira("find", find_text) if find_text else None
        find_before = max(1, len(segments) // 2) if find_piece else None

        # --- Splice order: intro, seg1, handoff1, seg2, ... segN, signoff,
        # with the field note between the two segments at the midpoint.
        # Chapters: each show's chapter opens on the handoff that introduces
        # it, so skipping to a chapter always lands on Mira setting it up.
        splice: List[Path] = [intro_piece]
        chapter_pieces.append((
            f"Welcome from {spec.host}",
            get_audio_duration(intro_piece) or 0.0,
        ))
        for i, seg in enumerate(segments):
            if find_before == i:
                splice.append(find_piece)
                chapter_pieces.append((
                    f"{spec.host}'s field note",
                    get_audio_duration(find_piece) or 0.0,
                ))
            lead = 0.0
            if i > 0:
                handoff = handoff_pieces[i - 1]
                splice.append(handoff)
                lead = get_audio_duration(handoff) or 0.0
            splice.append(pieces[i])
            chapter_pieces.append((
                clip_words(f"{seg.show_name} — {seg.hook or seg.episode_title}", 100),
                lead + (seg.duration_seconds or 0.0),
            ))
        splice.append(signoff_piece)
        chapter_pieces.append(
            ("Sign-off", get_audio_duration(signoff_piece) or 0.0))

        mp3_name = f"{spec.episode_prefix}_Ep{episode_num:03d}_{target_date:%Y%m%d}.mp3"
        final_mp3 = workdir / mp3_name
        concatenate_audio(splice, final_mp3, encode_args=EDITION_ENCODE_ARGS)
        duration = get_audio_duration(final_mp3) or 0.0
        # Nov 3 2026: one ebur128 read of the finished file (integrated
        # loudness, range, true peak) for the metrics record; None when
        # ffmpeg cannot say, never 0.
        loudness = measure_loudness(final_mp3)
        title = daily_title(episode_num, target_date, segments,
                            links.get("title", ""))
        chapters = build_chapters(chapter_pieces, title)
        # Nov 11 2026: the chapters inside the MP3 too (Apple Podcasts and
        # Overcast read only those; engine.audio_chapters). Before the
        # upload and the feed, which read the file's size.
        from engine.audio_chapters import embed_chapters_in_mp3
        if not dry_run:
            embed_chapters_in_mp3(final_mp3, chapters, duration_s=duration)
        logger.info("assembled %s: %.1f min, %d segments, title=%r",
                    mp3_name, duration / 60, len(segments), title)
        if loudness:
            logger.info("edition loudness: %s LUFS integrated, LRA %s LU, true peak %s dBTP",
                        loudness.get("I"), loudness.get("LRA"), loudness.get("TP"))
        else:
            logger.warning("edition loudness: unmeasured")

        if dry_run:
            plan = {
                "episode_num": episode_num,
                "title": title,
                "duration_seconds": round(duration, 1),
                "segments": [
                    {"slug": s.slug, "episode": s.episode_num,
                     "cut_final_seconds": s.cut_final_seconds,
                     "cut_kind": s.cut_kind or "none",
                     "cut_anchor": s.cut_anchor or "none",
                     "duration_seconds": round(s.duration_seconds or 0, 1)}
                    for s in segments
                ],
                "links": links,
                "links_source": links_source,
                "field_note": find_text,
                "show_notes": feed_description(spec, segments, target_date,
                                               chapters, find_text,
                                               episode_num=episode_num),
            }
            print(json.dumps(plan, indent=2, ensure_ascii=False))
            return 0

        # --- Publish: R2 -> feed -> chapters -> summaries -> digest/blog.
        from engine.storage import upload_to_r2

        r2_url = upload_to_r2(
            final_mp3, f"{spec.r2_prefix}/{mp3_name}",
            bucket=os.environ.get("R2_BUCKET", "podcast-audio"),
            endpoint_url=os.environ["R2_ENDPOINT_URL"],
            access_key=os.environ["R2_ACCESS_KEY_ID"],
            secret_key=os.environ["R2_SECRET_ACCESS_KEY"],
            public_base_url=os.environ.get(
                "R2_PUBLIC_BASE_URL", "https://audio.nerranetwork.com"),
            content_type="audio/mpeg",
        )

        chapters_path = digest_dir / f"chapters_ep{episode_num:03d}.json"
        chapters_path.write_text(
            json.dumps(chapters, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8")

        digest_md = build_digest_md(
            spec, ROOT, episode_num, target_date, segments, links, aoai_today,
            find_text=find_text)
        md_path = digest_dir / f"{spec.episode_prefix}_Ep{episode_num:03d}_{target_date:%Y%m%d}.md"
        md_path.write_text(digest_md, encoding="utf-8")

        update_rss_feed(
            feed_path, episode_num, title,
            # Show notes carry every chapter's start time (apps linkify
            # H:MM:SS) and Mira's field note in full — Sep 3 2026 review.
            feed_description(spec, segments, target_date, chapters, find_text,
                             episode_num=episode_num),
            target_date, mp3_name, duration, final_mp3,
            audio_url=apply_op3_prefix(r2_url),
            audio_subdir=spec.digest_dir,
            channel_title=spec.name,
            channel_link=f"https://nerranetwork.com/{spec.show_page}",
            channel_description=spec.channel_description,
            channel_language="en-us" if spec.language == "en" else spec.language,
            channel_author="Nerra Network",
            channel_email="patrick@planetterrian.com",
            channel_image=spec.cover_url,
            channel_category=spec.channel_category,
            channel_subcategory=spec.channel_subcategory,
            channel_keywords=spec.channel_keywords,
            guid_prefix=spec.guid_prefix,
            chapters_url=f"https://nerranetwork.com/{spec.digest_dir}/{chapters_path.name}",
            # Item <link> = the edition's rundown post (run_show has passed
            # the episode page since Sep 4 2026; the edition kept the MP3,
            # and older items had no link — Oct 8 2026 review).
            episode_page_url=(
                f"https://nerranetwork.com/blog/{spec.slug}/ep{episode_num:03d}.html"),
            funding_url="https://nerranetwork.com/support.html",
            funding_label="Support the Nerra Network",
            # Mira is the host in Podcasting 2.0 apps' credits/discovery
            # (podcast:person) — the channel carried funding but no host.
            person_name=spec.host,
            person_url="https://nerranetwork.com/age-of-ai.html",
            person_img=spec.cover_url,
        )

        _append_summary(spec, target_date, digest_md, episode_num, title, r2_url)
        save_usage(tracker, digest_dir)

        # Oct 9 2026: the edition posts to X from the network account. The
        # feed, summaries and digest are already written, so a failed or
        # unconfigured post costs nothing but the post; the outcome is in
        # the metrics either way. Oct 17 2026: it queues into its reserved
        # 7:00 ET slot (x_post_queued), falling back to a direct post.
        x_posted, x_post_skipped, x_post_queued_for = \
            post_edition_to_x(spec, episode_num, title, day=target_date)

        metrics = build_edition_metrics(
            episode_num, target_date, duration, segments,
            links_source=links_source,
            field_note_included=bool(find_text),
            missing_expected=missing,
            dropped=dropped,
            links=links,
            skipped_today=skipped,
            x_posted=x_posted,
            x_post_skipped=x_post_skipped,
            x_post_queued=bool(x_post_queued_for),
            x_post_queued_for=x_post_queued_for,
            loudness=loudness,
        )
        (digest_dir / f"metrics_ep{episode_num:03d}.json").write_text(
            json.dumps(metrics, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8")

        # Show page + summaries page + blog post for the day.
        proc = subprocess.run(
            [sys.executable, "generate_html.py", "--show", spec.slug, "--blogs"],
            cwd=ROOT, capture_output=True, text=True, timeout=900)
        if proc.returncode != 0:
            _annotate("warning", "page regeneration failed (episode is "
                                 "published; nightly will repair): "
                                 + proc.stderr[-500:])

        logger.info("published %s Ep%d (%s) -> %s",
                    spec.name, episode_num, title, r2_url)
        return 0
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def post_edition_to_x(spec: EditionSpec, episode_num: int, title: str,
                      day: "dt.date | None" = None,
                      now: "dt.datetime | None" = None):
    """Post the edition to X: its title and cover art, no link.

    ``(posted, reason, queued_for)``. Oct 10 2026: a post with a link costs
    $0.20 on X's pay-per-use API and this one about $0.03; the @nerranetwork
    profile link carries people to the rundown. Interview episodes keep their
    links.

    Oct 17 2026: the edition QUEUES into its reserved 7:00 ET slot
    (engine.release_schedule.x_slot; engine.x_queue never hands it to a show)
    instead of posting at build time (~6:45 ET), with the cover hosted on R2
    under a per-episode name. ``queued_for`` is the due time (ISO UTC) when it
    queued — the x-queue run then posts it, and the edition NEVER also posts
    directly. An unconfigured queue or a failed enqueue posts now, exactly as
    before, and ``queued_for`` is ``""``.
    """
    from engine import x_queue
    from engine.release_schedule import NERRA_DAILY_SLUG, x_slot
    from engine.x_post import clip_post_text, post_closers, post_media, x_credentials

    cover = ROOT / "assets" / "covers" / f"{spec.slug.replace('_', '-')}.jpg"
    # The title opens "Ep 52: ..." and the label already says "Ep 52"
    # (Oct 11 2026, the first post read "Nerra Daily · Ep 52 / Ep 52: ...").
    hook = re.sub(r"^\s*Ep(?:isode)?\.?\s*\d+\s*[:\-–—]\s*", "", title or "")
    text = clip_post_text(label=f"📻 {spec.name}", hook=hook,
                          episode_num=episode_num,
                          closers=post_closers(
                              spec.slug,
                              day or dt.datetime.now(dt.timezone.utc).date()))
    label = f"{spec.name} Ep{episode_num}"
    if not x_credentials(spec.x_env_prefix):
        # Same skip as a direct post: run_show also checks the keys before
        # it queues, so an account with no credentials never queues a post.
        logger.warning("X post skipped for %s: no %s* credentials in the "
                       "environment", label, spec.x_env_prefix)
        return False, "no_credentials", ""

    now = now or dt.datetime.now(dt.timezone.utc)
    if x_queue.configured():
        media_url = ""
        if cover.is_file():
            # A per-episode name: the hosted copy is deleted once posted, and
            # a fixed name would let a late post delete the next day's cover.
            with tempfile.TemporaryDirectory() as tmp:
                copy = Path(tmp) / f"{cover.stem}-ep{int(episode_num):03d}{cover.suffix}"
                shutil.copyfile(cover, copy)
                media_url = x_queue.host_file(copy, spec.slug)
        reserved = x_slot(NERRA_DAILY_SLUG, now) if spec.slug == NERRA_DAILY_SLUG else None
        queued, due = x_queue.enqueue(
            show_slug=spec.slug, episode_num=episode_num, env_prefix=spec.x_env_prefix,
            text=text, media_url=media_url, media_kind="image" if media_url else "",
            slot=reserved, now=now)
        if queued:
            return True, "", due
        if media_url:
            x_queue.forget_media(media_url)
        logger.warning("%s: X queue refused the edition (%s); posting now", label, due)

    posted, reason, _url, _media = post_media(
        env_prefix=spec.x_env_prefix, text=text,
        media_paths=[str(cover)], label=label)
    return posted, ("" if posted else reason), ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--edition", default="en")
    parser.add_argument("--date", default="",
                        help="Edition date YYYY-MM-DD (default: today UTC)")
    parser.add_argument("--when-ready", action="store_true",
                        help="Gate mode: exit 0 quietly unless every expected "
                             "show has published or skipped by the 06:35 Eastern "
                             "release (or the 06:50 Eastern hold has ended)")
    parser.add_argument("--force", action="store_true",
                        help="Build now with whatever segments exist")
    parser.add_argument("--skip-llm", action="store_true",
                        help="Use the deterministic fallback links (no Grok call)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Assemble locally and print the plan; publish nothing")
    args = parser.parse_args()

    spec = edition(args.edition)
    target_date = (dt.date.fromisoformat(args.date) if args.date
                   else dt.datetime.now(dt.timezone.utc).date())

    if _already_published(spec, target_date) and not args.dry_run:
        logger.info("%s already published for %s — nothing to do",
                    spec.name, target_date)
        return 0

    if args.when_ready and not args.force:
        from engine.daily_edition import discover_lineup

        # A show with a committed .skip_<date>.json is NOT in ``missing``:
        # it has told the network it will not publish, so the gate builds
        # without it instead of holding every listener to the end of the hold
        # (UC's claims-gate block on 2026-09-03 cost the edition four hours).
        lineup = discover_lineup(spec, ROOT, target_date)
        segments, missing = lineup.segments, lineup.missing
        if lineup.skipped:
            logger.info("not waiting for skipped show(s): %s",
                        ", ".join(s["slug"] for s in lineup.skipped))
        now_utc = dt.datetime.now(dt.timezone.utc)
        expected = expected_slugs(spec, target_date)
        landed = sum(1 for s in segments if s.slug in set(expected))
        _release, hold_until = release_window(target_date)
        rerunning = (_rerunning_after_hold(missing, target_date, now_utc)
                     if now_utc >= hold_until else [])
        verdict, why = ready_decision(
            now_utc=now_utc, target_date=target_date,
            expected=len(expected), landed=landed, skipped=len(lineup.skipped),
            min_segments=spec.min_segments, rerunning=rerunning,
        )
        if verdict == "wait":
            logger.info("waiting: %s (missing: %s)", why,
                        ", ".join(missing) or "none")
            return 0
        logger.info("ready: %s", why)

    return build_edition(spec, target_date,
                         skip_llm=args.skip_llm, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
