#!/usr/bin/env python3
"""Unified entry point for all podcast shows.

Usage:
    python run_show.py <show_name> [options]

    show_name: tesla | omni_view | fascinating_frontiers | planetterrian | env_intel | models_agents | models_agents_beginners

Options:
    --test              Fetch RSS + generate digest only (no TTS, X posting, or RSS update)
    --dry-run           Print what would happen; no API calls at all
    --skip-x            Everything except X posting
    --skip-podcast      Everything except TTS/audio/RSS update
    --skip-newsletter   Everything except newsletter sending
"""

from __future__ import annotations

import argparse
import datetime
import importlib
import importlib.util
import json
import logging
import os
import re
import signal
import sys
import time
from pathlib import Path

from dotenv import load_dotenv


# ---------------------------------------------------------------------------
# Pipeline timeout — guard against hung API calls or infinite loops.
# Default 15 minutes; override with PIPELINE_TIMEOUT_SECONDS env var.
# ---------------------------------------------------------------------------
_PIPELINE_TIMEOUT = int(os.environ.get("PIPELINE_TIMEOUT_SECONDS", 900))
_PIPELINE_STARTED_AT = time.monotonic()

# Headroom reserved at the tail of the pipeline (commit + finalize). Optional
# slow stages (notably Grok Video) are budgeted against the time LEFT minus
# this reserve, so they can never trip the SIGALRM and skip the episode's git
# commit — the partial-publish failure class that decoupled the multilingual
# step (see the comment near the translation stage below).
_PIPELINE_COMMIT_RESERVE_S = int(os.environ.get("PIPELINE_COMMIT_RESERVE_SECONDS", 420))

# Seconds the long-form slideshow render is assumed to need. Below this (after
# the commit reserve) the render is skipped so the episode still publishes and
# commits — see the guard in _publish_youtube. Tesla Ep601 spent 1,620 s in the
# whole YouTube stage (render + a 205 MB video-podcast upload + the YouTube
# upload + 2 Shorts + thumbnails), and Ep602 rendered for 814 s without
# finishing 36 scenes, so 600 s is a floor, not a measurement: every episode
# now records `long_form_render_duration_s` so this can be set from the
# distribution instead of from one bad day.
_LONG_FORM_RENDER_BUDGET_S = int(
    os.environ.get("LONG_FORM_RENDER_BUDGET_SECONDS", 600)
)
# Oct 15 2026: the 600 s above is now only the FLOOR. The render takes about
# twice the audio (engine.video.estimate_long_form_render_seconds holds the
# measurement), so the guard budgets audio x this ratio when that is larger.
_LONG_FORM_RENDER_PER_AUDIO_S = float(
    os.environ.get("LONG_FORM_RENDER_SECONDS_PER_AUDIO_SECOND", 2.1)
)


# The fetch futures run inside a ``with ThreadPoolExecutor`` block, whose exit
# JOINS every worker whatever ``result(timeout=)`` said — so a fetch that
# outlived its first wait was always waited for, then thrown away. Omni View
# Europe Ep1 (2026-09-23): 17 feeds, 425 articles, returned 21 s after the
# 120 s wait expired; the run logged a blank "RSS fetch failed:" (a timeout's
# message is empty) and went on with 8 X posts and zero news articles. A slow
# fetch now gets a grace period before it counts as failed.
FETCH_FIRST_WAIT_SECONDS = 120
FETCH_GRACE_SECONDS = 300


def _await_fetch(future, label: str,
                 first_wait: float = FETCH_FIRST_WAIT_SECONDS,
                 grace: float = FETCH_GRACE_SECONDS):
    """Wait for a fetch future, allowing a slow fetch a grace period."""
    from concurrent.futures import TimeoutError as _FuturesTimeout
    try:
        return future.result(timeout=first_wait)
    except _FuturesTimeout:
        logger.warning("%s still running after %ds — waiting up to %ds more",
                       label, int(first_wait), int(grace))
        return future.result(timeout=grace)


def _timeout_handler(signum, frame):
    raise SystemExit(f"PIPELINE TIMEOUT: exceeded {_PIPELINE_TIMEOUT}s — aborting to prevent hung CI job")


def _pipeline_budget_remaining() -> float:
    """Seconds left before the pipeline SIGALRM fires (>= 0)."""
    return max(0.0, _PIPELINE_TIMEOUT - (time.monotonic() - _PIPELINE_STARTED_AT))


#: Oct 18 2026: Models & Agents Ep207's structural retry ran 1,700 s (three
#: tenacity attempts of up to four rate-limit retries of a 600 s request),
#: ended "Service temporarily unavailable", shipped the original digest
#: anyway — and the run then had 302 s too few for its long-form render. A
#: retry is a polish; it gets what the rest of the episode can spare.
_STRUCTURAL_RETRY_MIN_S = 300
_STRUCTURAL_RETRY_MAX_S = int(os.environ.get("NERRA_STRUCTURAL_RETRY_MAX_S", 900))
#: What the rest of a run needs after the digest: script, TTS, transcript,
#: mix, publish and a long-form render.
_STRUCTURAL_RETRY_RESERVE_S = 2400


def _structural_retry_deadline() -> float:
    """Seconds the structural digest retry may take."""
    spare = _pipeline_budget_remaining() - _STRUCTURAL_RETRY_RESERVE_S
    return float(max(_STRUCTURAL_RETRY_MIN_S, min(_STRUCTURAL_RETRY_MAX_S, spare)))


def _call_with_deadline(fn, seconds: float):
    """Run *fn* and return its result, or raise ``TimeoutError`` after
    *seconds*. The call keeps running on a daemon thread and its result is
    discarded — the caller has already moved on with what it had."""
    import threading

    box: dict = {}

    def _run():
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001 — re-raised below
            box["error"] = exc

    t = threading.Thread(target=_run, name="deadline-call", daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        # Oct 18 2026: the thread keeps running; mark it so a stash write
        # it makes later (engine.claims / engine.generator) is discarded —
        # its ledger belongs to a digest that will never ship.
        from engine.claims import ABANDONED_THREAD_ATTR
        setattr(t, ABANDONED_THREAD_ATTR, True)
        raise TimeoutError(f"{seconds:.0f}s")
    if "error" in box:
        raise box["error"]
    return box["value"]


# The pinned-model retry (engine.generator._call_pinned) retries a dropped
# grok-4.7 call only while this budget leaves room for the retry AND the
# rest of the episode — register it before any LLM call.
try:
    from engine import generator as _generator_budget

    _generator_budget.register_pipeline_budget(_pipeline_budget_remaining)
except Exception:  # noqa: BLE001 — never block the run on a registration
    pass


class _SkipVideo(Exception):
    """Internal sentinel: bail out of the video stage to the image fallback."""


def arm_pipeline_watchdog() -> None:
    """Start the pipeline clock and arm the SIGALRM watchdog.

    Oct 28 2026: this used to run at IMPORT. Every test that imports
    run_show armed a 900 s alarm in its pytest worker, and on a two-core
    runner the suite died fifteen minutes in with "PIPELINE TIMEOUT" inside
    an unrelated test (a show-page render). A run arms it when it starts
    (``__main__``, and ``scripts/rehearse_video.py``, which renders what the
    video job renders); importing the module arms nothing.
    """
    global _PIPELINE_STARTED_AT
    _PIPELINE_STARTED_AT = time.monotonic()
    # Only set alarm on platforms that support it (not Windows)
    if hasattr(signal, "SIGALRM"):
        signal.signal(signal.SIGALRM, _timeout_handler)
        signal.alarm(_PIPELINE_TIMEOUT)


# ---------------------------------------------------------------------------
# AI disclosure — appended to every episode's spoken script and RSS metadata
# ---------------------------------------------------------------------------
# Tightened May 2026 (content audit). Previous disclosure was a 35-second
# Patrick-talking-about-Patrick monologue at the close of every episode,
# diluting each show's distinctive sign-off. New disclosure is one
# sentence — just enough to satisfy the AI-disclosure obligation without
# eating the listener's last memory of the show.
_AI_DISCLOSURE = (
    "This episode used AI voice synthesis of my voice — "
    "editorial selection and analysis are my own."
)

# Two-host dialogue shows (The DP Pod): the single-host line says "my
# voice" but two synthesized voices just spoke — the plural variant keeps
# the disclosure factually accurate. Spoken change → A/B-listen per
# landmine #17 (it replaces one sentence at the very end of the episode).
_AI_DISCLOSURE_DIALOGUE = (
    "This episode used AI voice synthesis of our voices — "
    "the editorial selection and analysis are our own."
)

_AI_DISCLOSURE_RSS = (
    "AI Disclosure: This podcast is curated by Patrick but uses AI-generated "
    "voice synthesis for audio production."
)

# Russian shows (Финансы Просто / Привет, Русский!) used to speak the
# ENGLISH disclosure line at the end of every episode on the Russian
# Olya voice — flagged as a known wart in two network reviews. The
# localized lines below close it (June 10 2026 Russian-shows pass;
# changes shipped audio → A/B-listen per landmine #17).
_RUSSIAN_SHOWS = ("finansy_prosto", "privet_russian")

# The Russian show whose LISTENERS read Russian (Привет, Русский!'s are
# English speakers learning it). Dec 8 2026: its prompt date is Russian.
_RUSSIAN_AUDIENCE_SHOWS = ("finansy_prosto",)


def _russian_date_label(day) -> str:
    """``7 декабря 2026`` (engine.language_front owns the month names)."""
    from engine.language_front import date_label
    return date_label(day, "ru")

_AI_DISCLOSURE_RU = (
    "Этот выпуск озвучен с помощью ИИ-синтеза голоса — "
    "подбор тем и анализ остаются за человеком."
)

_AI_DISCLOSURE_RSS_RU = (
    "Дисклеймер об ИИ: подкаст курирует Патрик, а озвучка создаётся "
    "с помощью ИИ-синтеза голоса."
)

# AI-hosted run_show shows (Mira's news desks, Sep 2026). The human-host
# lines above claim "synthesis of MY voice" and "curated by Patrick" —
# both false for an AI host. These say what the episode actually is and
# deliberately make NO human-review claim: that claim belongs only to the
# two interview shows that bypass run_show (engine.brand
# HUMAN_REVIEW_SHOW_SLUGS; tests/test_age_of_ai_pass_2026_09_21.py).
_AI_DISCLOSURE_AI_HOST = (
    "{host} is an AI host. This episode is AI voice synthesis, and its "
    "stories were chosen and written by software from the named sources."
)

_AI_DISCLOSURE_RSS_AI_HOST = (
    "AI Disclosure: {host}, the host of this podcast, is an AI. Episodes use "
    "AI voice synthesis and are written by software from the cited sources."
)


def _personal_ask_ok(config) -> bool:
    """True when the show notes may offer My Nerra: never on a members-only
    show (its listeners are members already). Never raises."""
    try:
        from engine.access import access_mode
        return access_mode(config) != "members_only"
    except Exception:  # noqa: BLE001 — an unreadable setting asks nothing
        return False


def _nerra_daily_ask_ok(config, show: str) -> bool:
    """True when the show notes ask for the Nerra Daily email: an English
    show whose newsletter is a section of the one network email
    (``newsletter.delivery: nerra_daily``). The Russian shows send their own
    email and keep their own line. Never raises."""
    try:
        if show in _RUSSIAN_SHOWS:
            return False
        delivery = str(getattr(getattr(config, "newsletter", None),
                               "delivery", "") or "").lower()
        return delivery == "nerra_daily"
    except Exception:  # noqa: BLE001 — an unreadable setting asks nothing
        return False


def _env_int_or_zero(name: str) -> int:
    try:
        return max(0, int(os.environ.get(name, "") or 0))
    except ValueError:
        return 0


def _is_ai_host(config) -> bool:
    return str(getattr(config.publishing, "host_kind", "human") or "human").lower() == "ai"


def _spoken_disclosure(config, slug: str) -> str:
    """The one sentence spoken at the end of every episode."""
    if slug in _RUSSIAN_SHOWS:
        return _AI_DISCLOSURE_RU
    if _is_ai_host(config):
        return _AI_DISCLOSURE_AI_HOST.format(host=config.publishing.host_name or "Mira")
    if config.tts.dialogue_mode:
        return _AI_DISCLOSURE_DIALOGUE
    return _AI_DISCLOSURE


AUDIO_FIRST_ENV = "NERRA_AUDIO_FIRST_PUSH"
AUDIO_FIRST_TIMEOUT_S = 300


def _checkpoint_publish(args, metrics) -> bool:
    """Push the audio episode before the video renders (Oct 17 2026).

    Runs ``scripts/checkpoint_publish.sh`` only when the workflow asks for it
    (``NERRA_AUDIO_FIRST_PUSH=1``) and never in ``--test``. The script stages
    exactly what the workflow's final commit stages, commits
    "Auto-generated: <show> <date> (audio)" (the same-day duplicate guard reads
    that prefix) and pushes through ``push_show_artifacts.sh``. Any failure is
    logged and left to the final commit step, which pushes everything.
    """
    if os.environ.get(AUDIO_FIRST_ENV) != "1" or getattr(args, "test", False):
        return False
    import signal
    import subprocess
    script = PROJECT_ROOT / "scripts" / "checkpoint_publish.sh"
    try:
        # Own process group, so a timeout kills git too, not only bash.
        proc = subprocess.Popen(
            ["bash", str(script)], cwd=str(PROJECT_ROOT),
            env={**os.environ, "SHOW": args.show},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            start_new_session=True,
        )
        try:
            out, _ = proc.communicate(timeout=AUDIO_FIRST_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            out, _ = proc.communicate()
            raise subprocess.TimeoutExpired(proc.args, AUDIO_FIRST_TIMEOUT_S, output=out)
        ok = proc.returncode == 0
        tail = (out or "").strip().splitlines()[-6:]
        for line in tail:
            logger.info("audio-first push: %s", line)
    except Exception as exc:  # noqa: BLE001 — the final commit still runs
        ok = False
        logger.warning("audio-first push failed (non-fatal): %s", exc)
    if not ok:
        _restore_after_checkpoint(args.show)
        print("::warning::Audio-first push did not land; the episode goes out "
              "with the run's final commit instead.", flush=True)
    try:
        metrics.record("audio_first_pushed", ok)
    except Exception:  # noqa: BLE001
        pass
    return ok


def _restore_after_checkpoint(show: str) -> None:
    """Leave the tree as the final commit step expects after a failed or
    killed checkpoint: no rebase in progress, no unpushed checkpoint commit,
    everything staged.

    Oct 18 2026: Top World's checkpoint was killed at the 300 s timeout in
    the middle of ``git pull --rebase``. The ``.git/rebase-merge`` it left
    made every later rebase refuse to start, the push script read that as a
    conflict four times, and the recovery branch carried the half-replayed
    tree (a workflow change from main), which GitHub refused, so the episode
    was lost from git.
    """
    import subprocess

    def _git(*argv):
        return subprocess.run(["git", *argv], cwd=str(PROJECT_ROOT),
                              capture_output=True, text=True)
    try:
        git_dir = PROJECT_ROOT / ".git"
        if (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists():
            _git("rebase", "--abort")
            for d in ("rebase-merge", "rebase-apply"):
                if (git_dir / d).exists():
                    import shutil
                    shutil.rmtree(git_dir / d, ignore_errors=True)
            logger.warning("audio-first push: aborted a rebase left in progress")
        head = _git("log", "-1", "--format=%s").stdout.strip()
        unpushed = _git("merge-base", "--is-ancestor", "HEAD", "origin/main").returncode != 0
        if (head.startswith(f"Auto-generated: {show} ") and head.endswith("(audio)")
                and unpushed):
            _git("reset", "-q", "--soft", "HEAD~1")
            logger.warning("audio-first push: un-committed the unpushed checkpoint")
    except Exception as exc:  # noqa: BLE001 — the final commit still runs
        logger.warning("audio-first cleanup failed (non-fatal): %s", exc)


def _rss_disclosure_for(config, slug: str) -> str:
    if slug in _RUSSIAN_SHOWS:
        return _AI_DISCLOSURE_RSS_RU
    if _is_ai_host(config):
        return _AI_DISCLOSURE_RSS_AI_HOST.format(host=config.publishing.host_name or "Mira")
    return _AI_DISCLOSURE_RSS

# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

load_dotenv(PROJECT_ROOT / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("run_show")


def _alert_webhook(text: str) -> None:
    """Best-effort operator alert via NOTIFICATION_WEBHOOK_URL.

    Used for operator-actionable failures that would otherwise only surface
    as a buried log line (e.g. a newsletter send failure). No-op when the
    webhook is unset; never raises.
    """
    webhook = (os.getenv("NOTIFICATION_WEBHOOK_URL") or "").strip()
    if not webhook:
        return
    try:
        import requests
        requests.post(webhook, json={"text": text}, timeout=15)
    except Exception as exc:  # noqa: BLE001 — alerting must never break a run
        logger.warning("Alert webhook failed: %s", exc)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

_NON_SHOW_YAMLS = {"pronunciation_map"}  # kept for backward compat in CLI help text only


def _episode_num_from_metrics_path(path: Path) -> int:
    """Sort key for ``metrics_epNNN.json`` paths, by episode number.

    Filenames are zero-padded to three digits, so lexicographic order
    happens to be correct today — and stops being correct the day a show
    reaches episode 1000. The source-collapse alarm slices the tail of
    this list to build its baselines, so a wrong order silently compares
    the wrong episodes rather than failing.
    """
    match = re.search(r"ep(\d+)", path.stem)
    return int(match.group(1)) if match else -1


def _discover_shows() -> list[str]:
    """Find all show slugs.

    Now delegates to the centralized implementation in engine/config.py
    (part of the ongoing effort to reduce duplication across the codebase
    as identified in the May 2026 review).
    """
    from engine.config import discover_show_slugs
    return discover_show_slugs(PROJECT_ROOT / "shows")


# ---------------------------------------------------------------------------
# The separate video job (Oct 18 2026)
# ---------------------------------------------------------------------------
# Video is two thirds of a flagship run, and inside the run's time limit it
# lost the long-form on 5 of the last 14 episodes of Omni View, Models &
# Agents and Modern Investing. run-show.yml sets NERRA_VIDEO_JOB=1: the audio
# job writes a handoff marker that rides the audio-first commit and stops
# there; .github/workflows/render-video.yml checks out main, fetches the MP3
# back from R2 and runs the same video and X code (run_video_phase) in a job
# with its own time limit. A video that fails is re-run on its own, never by
# re-running the show.
VIDEO_JOB_ENV = "NERRA_VIDEO_JOB"
#: Where a Short's homepage preview loop starts: after the hook overlay
#: (0-3 s, 1.2-4.25 s with a punch frame), so the loop is the scene, not text
#: the reel card already prints.
SHORT_PREVIEW_START_S = 4.5
VIDEO_PENDING_PREFIX = ".video_pending_"
VIDEO_DONE_PREFIX = ".video_done_"
#: Longest ``extra_context`` string the handoff carries. The X teaser reads
#: short scalars (the hook, Tesla's price); prompt-sized blocks stay behind.
VIDEO_HANDOFF_MAX_CHARS = 300


def _video_job_wanted(config, args) -> bool:
    """True when this run hands its video to the separate video job."""
    if os.environ.get(VIDEO_JOB_ENV, "").strip() != "1":
        return False
    for flag in ("test", "dry_run", "rehearse", "skip_youtube", "resume_publish",
                 "resume_youtube", "video_phase"):
        if getattr(args, flag, False):
            return False
    youtube = getattr(config, "youtube", None)
    video_podcast = getattr(config, "video_podcast", None)
    return bool(getattr(youtube, "enabled", False)
                or getattr(video_podcast, "enabled", False))


def _video_marker(digests_dir, prefix: str, day) -> Path:
    return Path(digests_dir) / f"{prefix}{day:%Y%m%d}.json"


def _write_video_handoff(digests_dir, *, show_slug, episode_num, today, final_mp3,
                         r2_audio_url, rss_audio_url, hook, title_hook,
                         audio_duration, digest_md, extra_context) -> Path:
    """Everything the video job needs that is not already committed."""
    carried = {
        k: v for k, v in (extra_context or {}).items()
        if isinstance(k, str) and (
            v is None or isinstance(v, (bool, int, float))
            or (isinstance(v, str) and len(v) <= VIDEO_HANDOFF_MAX_CHARS))
    }
    data = {
        "show": show_slug,
        "episode_num": int(episode_num),
        "date": today.isoformat(),
        "mp3": final_mp3.name if final_mp3 else "",
        "audio_url": r2_audio_url or "",
        "rss_audio_url": rss_audio_url or "",
        "hook": hook or "",
        "title_hook": title_hook or "",
        "audio_duration": round(float(audio_duration or 0.0), 2),
        "digest_md": Path(digest_md).name if digest_md else "",
        "extra_context": carried,
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(
            timespec="seconds"),
    }
    path = _video_marker(digests_dir, VIDEO_PENDING_PREFIX, today)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    logger.info("Video handed to the video job: %s", path.name)
    return path


def _fetch_episode_mp3(url: str, dest: Path, attempts: int = 3) -> None:
    """Download the published MP3 (the raw R2 URL — never the OP3 prefix,
    which would count the video job as a listener)."""
    import requests
    if not url:
        raise SystemExit("Video job: the handoff has no audio URL to fetch the MP3 from")
    last: Exception | None = None
    for attempt in range(1, attempts + 1):
        tmp = dest.with_name(dest.name + ".part")
        try:
            with requests.get(url, stream=True, timeout=120) as resp:
                resp.raise_for_status()
                with open(tmp, "wb") as fh:
                    for chunk in resp.iter_content(1 << 20):
                        fh.write(chunk)
            if tmp.stat().st_size <= 0:
                raise ValueError("empty download")
            tmp.replace(dest)
            logger.info("Video job: fetched %s (%d bytes)", dest.name, dest.stat().st_size)
            return
        except Exception as exc:  # noqa: BLE001 — retried, then fatal
            last = exc
            tmp.unlink(missing_ok=True)
            logger.warning("Video job: MP3 fetch attempt %d failed: %s", attempt, exc)
            time.sleep(5 * attempt)
    raise SystemExit(f"Video job: could not fetch the episode MP3 from {url}: {last}")


def run_video_phase(args: argparse.Namespace) -> None:
    """The separate video job: render, upload and link the episode's video,
    then post the episode to X, from the audio job's handoff marker."""
    from engine.config import load_config
    from engine.metrics import PipelineMetrics
    from engine.tracking import create_tracker, save_usage as _save_usage

    config = load_config(PROJECT_ROOT / "shows" / f"{args.show}.yaml")
    digests_dir = PROJECT_ROOT / config.episode.output_dir
    today = (datetime.date.fromisoformat(args.date) if getattr(args, "date", None)
             else datetime.date.today())
    today_str = today.strftime("%B %d, %Y")
    pending = _video_marker(digests_dir, VIDEO_PENDING_PREFIX, today)
    done = _video_marker(digests_dir, VIDEO_DONE_PREFIX, today)
    logger.info("=== %s — video job for %s ===", config.name, today.isoformat())
    from engine.video_markers import done_covers
    if done_covers(done, pending) and not getattr(args, "force_video", False):
        logger.info("Video job: %s is already done for %s — nothing to do "
                    "(pass --force-video to render again)", config.slug, today)
        return
    if not pending.exists():
        logger.error("::error::Video job: no handoff %s on main — the audio job "
                     "did not hand %s's video over for %s", pending.name,
                     config.slug, today)
        sys.exit(1)
    handoff = json.loads(pending.read_text(encoding="utf-8"))
    episode_num = int(handoff["episode_num"])
    digest_md = digests_dir / handoff["digest_md"]
    x_thread = digest_md.read_text(encoding="utf-8")
    final_mp3 = digests_dir / handoff["mp3"]
    fetched_mp3 = not final_mp3.exists()
    if fetched_mp3:
        _fetch_episode_mp3(handoff.get("audio_url") or "", final_mp3)
    from engine.audio import get_audio_duration
    audio_duration = (float(handoff.get("audio_duration") or 0.0)
                      or float(get_audio_duration(final_mp3) or 0.0))
    hook = handoff.get("hook") or None
    title_hook = handoff.get("title_hook") or hook or ""
    extra_context = dict(handoff.get("extra_context") or {})

    metrics_path = digests_dir / f"metrics_ep{episode_num:03d}.json"
    metrics = (PipelineMetrics.load(metrics_path) if metrics_path.exists()
               else PipelineMetrics(show_slug=config.slug, episode_num=episode_num))
    credit_path = digests_dir / f"credit_usage_{handoff['date']}_ep{episode_num:03d}.json"
    if credit_path.exists():
        tracker = json.loads(credit_path.read_text(encoding="utf-8"))
    else:
        tracker = create_tracker(config.name, episode_num)
        tracker["date"] = handoff["date"]

    rss_path = PROJECT_ROOT / config.publishing.rss_file
    summaries_json = PROJECT_ROOT / config.publishing.summaries_json
    _write_rss_feed = _make_feed_writer(
        args=args, config=config, metrics=metrics, audio_duration=audio_duration,
        digests_dir=digests_dir, episode_num=episode_num, final_mp3=final_mp3,
        rss_audio_url=handoff.get("rss_audio_url") or handoff.get("audio_url") or "",
        rss_path=rss_path, title_hook=title_hook, today=today, today_str=today_str,
        x_thread=x_thread,
    )
    _write_blog_post = _make_blog_writer(
        args=args, config=config, digest_md=digest_md, episode_num=episode_num,
        hook=hook, today=today, x_thread=x_thread,
    )
    _t_job = time.monotonic()
    _run_video_stage(
        args=args, config=config, metrics=metrics, tracker=tracker,
        digests_dir=digests_dir, episode_num=episode_num,
        extra_context=extra_context, final_mp3=final_mp3, hook=hook,
        r2_audio_url=handoff.get("audio_url") or "", summaries_json=summaries_json,
        today=today, today_str=today_str, x_thread=x_thread,
        _write_blog_post=_write_blog_post, _write_rss_feed=_write_rss_feed,
    )
    # Oct 18 2026: the done marker is written the moment the uploads are
    # behind us, BEFORE the X stage. The marker (with the YouTube index the
    # uploads recorded) is what makes a re-run of this job a no-op; written
    # last, an X failure or the watchdog after the uploads left no marker, and
    # the re-run the failure alert invited uploaded a second public copy.
    done.write_text(json.dumps({
        **{k: handoff.get(k) for k in ("show", "episode_num", "date")},
        "finished_at": datetime.datetime.now(datetime.timezone.utc).isoformat(
            timespec="seconds"),
        "long_form_uploaded": bool(metrics.counters.get("youtube_long_form_uploaded")),
        "short_uploaded": bool(metrics.counters.get("youtube_short_uploaded")),
    }, indent=2) + "\n", encoding="utf-8")
    pending.unlink(missing_ok=True)
    try:
        _run_x_stage(
            args=args, config=config, metrics=metrics, tracker=tracker,
            digests_dir=digests_dir, episode_num=episode_num, episode_published=True,
            extra_context=extra_context, final_mp3=final_mp3, hook=hook, today=today,
            today_str=today_str,
        )
    except Exception as exc:  # noqa: BLE001 — the video is published; X is not worth a second upload
        logger.error("::error::X stage failed after the video published: %s", exc)
        metrics.record("x_post_skipped", "video_job_x_error")
    # Not a *_duration_s key: wall_duration_s already counts the video stage's
    # own timers, and this one would count them twice.
    metrics.record("video_job", "rendered")
    metrics.record("video_job_seconds", round(time.monotonic() - _t_job, 1))
    _save_usage(tracker, digests_dir)
    try:
        metrics.save(digests_dir)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Metrics save failed (non-fatal): %s", exc)
    if fetched_mp3:
        final_mp3.unlink(missing_ok=True)
    logger.info("=== %s video job complete ===", config.name)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a podcast show pipeline.")
    available = _discover_shows()
    parser.add_argument(
        "show",
        choices=available,
        help="Show to run (discovered from shows/*.yaml)",
    )
    parser.add_argument("--test", action="store_true",
                        help="Fetch + generate digest only (no TTS/X/RSS)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print plan, make no API calls")
    parser.add_argument("--skip-x", action="store_true",
                        help="Skip X/Twitter posting")
    parser.add_argument("--skip-podcast", action="store_true",
                        help="Skip TTS, audio mixing, and RSS update")
    parser.add_argument("--skip-newsletter", action="store_true",
                        help="Skip newsletter sending")
    parser.add_argument("--skip-youtube", action="store_true",
                        help="Skip YouTube video build + upload")
    parser.add_argument(
        "--rehearse",
        action="store_true",
        help=(
            "Full local rehearsal: fetch + digest + script + TTS + mix, then "
            "STOP before ALL publishing (no content-lake write, no R2/RSS/"
            "blog/X/newsletter). Episode-numbered artifacts are renamed with "
            "a rehearsal_ prefix so episode numbering and dedup are untouched "
            "— listen, iterate, then run for real. Built for The DP Pod "
            "debut; works for any show (landmine #17 A/B renders)."
        ),
    )
    parser.add_argument(
        "--resume-publish",
        action="store_true",
        help="Publish only: MP3 + digest on disk, skip fetch/TTS (for mid-publish retries)",
    )
    parser.add_argument(
        "--resume-youtube",
        action="store_true",
        help="YouTube only: MP3 + digest on disk, rebuild/upload videos (skips TTS/RSS/X)",
    )
    parser.add_argument(
        "--video-phase",
        action="store_true",
        help=("The separate video job (render-video.yml): render, upload and "
              "link the episode's video and post it to X, from the audio "
              "job's handoff marker"),
    )
    parser.add_argument(
        "--date",
        default=None,
        help="--video-phase only: the episode date, YYYY-MM-DD (default today)",
    )
    parser.add_argument(
        "--force-video",
        action="store_true",
        help="--video-phase only: render again even when the video is done",
    )
    parser.add_argument(
        "--deep-dive",
        metavar="TOPIC_ID",
        default=None,
        help=(
            "Force this run to produce a standalone deep-dive episode for the "
            "given topic id from the show's deep_dive.queue_file, bypassing the "
            "news fetch. Without this flag, deep dives still fire automatically "
            "when a queue entry is scheduled for today (date:) or flagged "
            "when: next."
        ),
    )
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Hook loader
# ---------------------------------------------------------------------------

def _load_hook(show_slug: str):
    """Try to import ``shows.hooks.<slug>`` and return the module, or None."""
    hook_path = PROJECT_ROOT / "shows" / "hooks" / f"{show_slug}.py"
    if not hook_path.exists():
        return None
    try:
        spec = importlib.util.spec_from_file_location(
            f"shows.hooks.{show_slug}", hook_path,
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception as exc:
        logger.warning("Failed to load hook for %s: %s", show_slug, exc)
        return None


# ---------------------------------------------------------------------------
# Pronunciation loader
# ---------------------------------------------------------------------------

def _apply_pronunciation(text: str, show_slug: str) -> str:
    """Apply comprehensive pronunciation fixes for TTS readiness.

    Always calls ``prepare_text_for_tts()`` as the baseline — this handles
    URL stripping, emoji removal, number-to-words conversion, acronym
    expansion, and 200+ pronunciation rules.  Per-show hooks can supply
    extra overrides via ``pronunciation_overrides()`` returning a dict with
    optional keys: ``skip_acronyms``, ``extra_acronyms``, ``extra_words``.
    """
    from assets.pronunciation import prepare_text_for_tts

    # Collect per-show overrides from hook (if any)
    skip_acronyms: set = set()
    extra_acronyms: dict = {}
    extra_words: dict = {}

    hook = _load_hook(show_slug)
    if hook and hasattr(hook, "pronunciation_overrides"):
        overrides = hook.pronunciation_overrides()
        skip_acronyms = overrides.get("skip_acronyms", set())
        extra_acronyms = overrides.get("extra_acronyms", {})
        extra_words = overrides.get("extra_words", {})

    text = prepare_text_for_tts(
        text,
        skip_acronyms=skip_acronyms or None,
        extra_acronyms=extra_acronyms or None,
        extra_words=extra_words or None,
    )

    return text


# ---------------------------------------------------------------------------
# Pre-flight validation
# ---------------------------------------------------------------------------

def _preflight_checks(config, *, dry_run: bool = False) -> None:
    """Validate config before any API calls to fail fast on misconfigs.

    In dry-run mode, only checks config structure (not files or env vars).
    """
    if dry_run:
        logger.info("Pre-flight checks skipped (dry-run mode)")
        return

    issues = []

    # Check prompt files exist
    for attr in ("digest_prompt_file", "podcast_prompt_file", "system_prompt_file"):
        path_str = getattr(config.llm, attr, "")
        if path_str and not (PROJECT_ROOT / path_str).exists():
            issues.append(f"Prompt file not found: {path_str}")

    # Check music files exist (skip transition_sting — it's auto-generated at runtime)
    for attr in ("music_file", "background_music_file"):
        path_str = getattr(config.audio, attr, None)
        if path_str and not (PROJECT_ROOT / path_str).exists():
            issues.append(f"Audio file not found: {path_str}")

    # Validate TTS provider name
    if config.tts.provider not in ("elevenlabs", "grok"):
        issues.append(
            f"Unknown TTS provider: {config.tts.provider!r} "
            "(supported: 'elevenlabs', 'grok')"
        )

    # Dialogue mode needs usable per-speaker voices before any credits are
    # spent (a placeholder ID would otherwise only fail at the TTS stage).
    if getattr(config.tts, "dialogue_mode", False):
        if config.tts.provider != "grok":
            issues.append("tts.dialogue_mode requires tts.provider: grok")
        voices = getattr(config.tts, "dialogue_voices", {}) or {}
        if not voices:
            issues.append("tts.dialogue_mode is on but tts.dialogue_voices is empty")
        for label, vid in voices.items():
            if not vid or not str(vid).strip() or "REPLACE" in str(vid).upper():
                issues.append(
                    f"tts.dialogue_voices[{label}] is a placeholder/empty "
                    f"voice ID: {vid!r}"
                )

    # Check critical API key env vars are populated. For TTS, only require
    # the key matching the configured provider — shows on Grok TTS don't
    # need ELEVENLABS_API_KEY and vice versa.
    if config.tts.provider == "elevenlabs" and not os.environ.get("ELEVENLABS_API_KEY"):
        issues.append("ELEVENLABS_API_KEY env var is empty or missing")

    if not (os.environ.get("GROK_API_KEY") or os.environ.get("XAI_API_KEY")):
        issues.append("GROK_API_KEY env var is empty or missing")

    # Validate numeric config bounds
    for attr in ("stability", "similarity_boost", "style"):
        val = getattr(config.tts, attr, None)
        if val is not None and not (0.0 <= val <= 1.0):
            issues.append(f"tts.{attr}={val} is out of range [0.0, 1.0]")
    if config.tts.max_chars is not None and config.tts.max_chars <= 0:
        issues.append(f"tts.max_chars={config.tts.max_chars} must be > 0")
    for attr in ("voice_intro_delay", "intro_duration", "overlap_duration",
                 "fade_duration", "outro_duration", "outro_crossfade",
                 "intro_volume", "overlap_volume", "fade_volume", "outro_volume"):
        val = getattr(config.audio, attr, None)
        if val is not None and val < 0:
            issues.append(f"audio.{attr}={val} must be >= 0")

    # Check R2 storage credentials if R2 is configured
    if getattr(config, "storage", None) and config.storage.provider == "r2":
        for env_attr in ("endpoint_env", "access_key_env", "secret_key_env"):
            env_name = getattr(config.storage, env_attr, "")
            if env_name and not os.environ.get(env_name):
                logger.warning("R2 env var %s (%s) is empty — upload may fail", env_name, env_attr)

    # YouTube preflight — fatal for enabled shows (catch before API spend).
    from engine.youtube_preflight import (
        validate_youtube_show_ready,
        youtube_network_quota_warning,
    )
    issues.extend(validate_youtube_show_ready(config, PROJECT_ROOT))
    yt_cfg = getattr(config, "youtube", None)
    if yt_cfg and getattr(yt_cfg, "enabled", False):
        playlist_id = (
            getattr(yt_cfg, "podcast_playlist_id", "") or ""
        ).strip()
        if not playlist_id:
            logger.warning(
                "YouTube enabled for %s but youtube.podcast_playlist_id "
                "is empty — episodes won't appear in the show's "
                "Podcast playlist on YouTube Music. Set the PL... ID "
                "in shows/%s.yaml after creating the playlist in Studio.",
                config.slug, config.slug,
            )
        quota_warn = youtube_network_quota_warning(PROJECT_ROOT)
        if quota_warn:
            logger.warning(quota_warn)

    # Newsletter preflight — when enabled, validate the status enum
    # before we hit Buttondown with a guaranteed-400 request.
    if config.newsletter.enabled:
        nl_status = (getattr(config.newsletter, "status", "") or "").strip()
        if nl_status and nl_status not in {"about_to_send", "draft", "scheduled"}:
            issues.append(
                f"newsletter.status={nl_status!r} is invalid — "
                "must be about_to_send, draft, or scheduled."
            )

    # Cost circuit breaker (enhanced Item 4, May 2026): USD + TTS chars + Grok images.
    # USD path unchanged (dashboard aggregate). Additional weekly + per-ep guards below.
    max_cost = getattr(config, "max_weekly_cost_usd", 0.0) or 0.0
    if max_cost > 0:
        dashboard_path = PROJECT_ROOT / "api" / "dashboard.json"
        if dashboard_path.exists():
            try:
                import json as _json
                dash = _json.loads(dashboard_path.read_text(encoding="utf-8"))
                cost_rollup = (dash.get("cost_rollup") or {}).get("per_show") or {}
                show_cost = (cost_rollup.get(config.slug) or {}).get("last_7_days") or {}
                # The limits were set on the figures before Dec 22 2026,
                # which missed reasoning and most of X search.
                spent = (float(show_cost.get("total", 0.0))
                         - float(show_cost.get("newly_counted", 0.0) or 0.0))
                if spent >= max_cost:
                    issues.append(
                        f"Cost circuit breaker: {config.slug} spent ${spent:.2f} "
                        f"in the last 7 days (limit ${max_cost:.2f})"
                    )
            except Exception as exc:
                logger.warning("Cost circuit breaker read failed: %s", exc)

    # Item 4: weekly TTS chars / Grok images (best-effort from on-disk metrics)
    # + hard per-episode caps (enforced later before the calls).
    max_w_tts = getattr(config, "max_weekly_tts_chars", 0) or 0
    max_w_img = getattr(config, "max_weekly_grok_images", 0) or 0
    if max_w_tts > 0 or max_w_img > 0:
        try:
            import json as _json
            # metrics live under the show's output dir (digests/<slug>/metrics_ep*.json)
            out_dir = Path(getattr(config, "output_dir", PROJECT_ROOT / "digests" / config.slug))
            metrics_files = sorted(out_dir.glob("metrics_ep*.json"))[-8:]  # last ~week
            w_tts = 0
            w_img = 0
            for mf in metrics_files:
                try:
                    m = _json.loads(mf.read_text(encoding="utf-8"))
                    w_tts += int(m.get("tts_chars", 0) or 0)
                    w_img += int(m.get("grok_images_generated", 0) or 0)
                except Exception:
                    continue
            if max_w_tts > 0 and w_tts >= max_w_tts:
                issues.append(f"TTS circuit breaker: {config.slug} used {w_tts} chars this week (limit {max_w_tts})")
            if max_w_img > 0 and w_img >= max_w_img:
                issues.append(f"Image circuit breaker: {config.slug} generated {w_img} Grok images this week (limit {max_w_img})")
        except Exception as exc:
            logger.warning("Granular cost breaker scan failed: %s", exc)

    if issues:
        for issue in issues:
            logger.error("Pre-flight check FAILED: %s", issue)
        raise SystemExit(f"Pre-flight validation failed with {len(issues)} issue(s)")

    # Pre-flight LLM ping — 10-token completion against the configured model.
    # Catches model-id deprecations (xAI has rotated dated variants before)
    # before the expensive fetch + generation stages run. Failures here are
    # treated as warnings, not fatal — network blips shouldn't kill the run,
    # but a persistent deprecation will be obvious in the logs.
    # Sep 24 2026: the ping sends the show's own reasoning_effort (it used
    # to run a reasoning model at DEFAULT effort against a 30 s timeout —
    # Omni View Europe Ep1's fallback was that ping, not the digest) and a
    # PINNED model gets two attempts before it switches.
    from engine.generator import _call_grok, _is_pinned, _llm_reasoning_effort
    _ping_attempts = 2 if _is_pinned(config) else 1
    _ping_started = time.monotonic()
    _ping_exc = None
    for _ping_try in range(1, _ping_attempts + 1):
        try:
            _call_grok(
                "ping",
                model=config.llm.model,
                temperature=0.0,
                max_tokens=10,
                timeout=30.0,
                reasoning_effort=_llm_reasoning_effort(config),
            )
            logger.info("Pre-flight LLM ping OK (model=%s, %.1fs, attempt %d)",
                        config.llm.model, time.monotonic() - _ping_started, _ping_try)
            _ping_exc = None
            break
        except Exception as exc:  # noqa: BLE001 — classified below
            _ping_exc = exc
            if _ping_try < _ping_attempts:
                logger.warning("Pre-flight LLM ping failed for model=%s (%s) — one more "
                               "attempt in 10 s", config.llm.model, type(exc).__name__)
                time.sleep(10)
    config.llm._preflight_ping_s = round(time.monotonic() - _ping_started, 1)
    if _ping_exc is not None:
        exc = _ping_exc
        # A billing stop is the one ping failure worth aborting on.
        # Continuing past it guarantees paying for the fetch, digest and
        # script stages to arrive at the same 403 at the audio step —
        # which is exactly what happened across the whole matrix on
        # 28 July 2026. Everything else stays a warning, because a
        # network blip must not cancel a day of episodes.
        from engine.provider_quota import is_quota_exhausted, quota_message

        if is_quota_exhausted(exc):
            logger.error("%s", quota_message("xAI", exc))
            raise SystemExit("Pre-flight aborted: provider out of credit")
        logger.warning(
            "Pre-flight LLM ping failed for model=%s: %s (continuing anyway)",
            config.llm.model, exc,
        )
        # A PINNED model that cannot answer a 10-token ping in 30 s cannot
        # write a digest either: switch the run to the network default now,
        # before the fetch and three ~260 s digest stalls (Vancouver and
        # Collingwood Ep1 on grok-4.7, 2026-09-23). The default model's own
        # ping failure stays a warning — a network blip must not cancel a day.
        from engine.generator import switch_to_network_default
        switch_to_network_default(config, f"pre-flight ping failed: {type(exc).__name__}")

    # Validate newsletter API key if newsletter is enabled — gives a clear
    # early warning instead of failing silently at the end of the pipeline.
    # A show folded into the Nerra Daily email (Nov 2026) never calls
    # Buttondown from here, so it pays no validation request either.
    if config.newsletter.enabled and (
        getattr(config.newsletter, "delivery", "own") or "own"
    ).strip() == "own":
        nl_key = os.environ.get(config.newsletter.api_key_env, "").strip()
        if not nl_key:
            logger.warning(
                "Newsletter enabled for '%s' but %s not set — emails will be skipped",
                config.name, config.newsletter.api_key_env,
            )
        else:
            try:
                from engine.newsletter import sending_block_reason, validate_api_key
                # A valid key is not the same as a sendable account. The
                # preflight used to print "validated successfully" and the
                # send then failed at the very end of every pipeline, which
                # is a permanent false-green. If a previous run already
                # learned the account cannot send, say so once, here, and
                # skip the stage cleanly (July 28 2026).
                blocked = sending_block_reason()
                if blocked:
                    logger.warning(
                        "Newsletter skipped for '%s': %s", config.name, blocked
                    )
                elif not validate_api_key(nl_key):
                    logger.error(
                        "Newsletter API key validation FAILED for '%s' — "
                        "emails will not be sent this run",
                        config.name,
                    )
            except Exception as exc:
                logger.warning("Newsletter API key validation error: %s", exc)

    logger.info("Pre-flight checks passed")


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

def run(args: argparse.Namespace) -> None:
    """Main pipeline entry point.

    Item 1 (Code Quality) from the May 2026 review is complete:
    - Clear phase boundaries are now visible in this file.
    - Several phases have been extracted to engine/pipeline.py.
    - The monolith is ready for continued incremental extraction.
    """
    from engine.config import load_config

    # Test/rehearsal runs must never mutate persistent hook state (July
    # 2026 MIT review: a `--test` run appended a REAL trade to the
    # investment tracker because post_generate runs before the test-mode
    # early exit). Hooks that persist state check this env var and skip
    # their writes; production runs are unaffected.
    if args.test or getattr(args, "rehearse", False):
        os.environ["NERRA_HOOKS_READONLY"] = "1"

    # 1. Load config
    config_path = PROJECT_ROOT / "shows" / f"{args.show}.yaml"
    config = load_config(config_path)
    logger.info("=== %s ===", config.name)

    # 1b. Pre-flight validation — catch misconfigs before expensive API calls
    _preflight_checks(config, dry_run=args.dry_run)

    if args.dry_run:
        logger.info("[DRY RUN] Would run full pipeline for '%s'", config.name)
        logger.info("  Sources: %d RSS feeds", len(config.sources))
        logger.info("  LLM: %s (model=%s)", config.llm.provider, config.llm.model)
        logger.info("  TTS: voice=%s, model=%s", config.tts.voice_id, config.tts.model)
        logger.info("  Music: %s", config.audio.music_file or "(none)")
        logger.info("  RSS: %s", config.publishing.rss_file)
        logger.info("  X posting: %s (prefix=%s)",
                     config.publishing.x_enabled, config.publishing.x_env_prefix)
        return

    today = datetime.date.today()
    today_str = today.strftime("%B %d, %Y")
    digests_dir = PROJECT_ROOT / config.episode.output_dir

    def _skip_episode(reason: str, detail: str) -> None:
        """Write a skip marker file and exit with code 2.

        The marker lets the daily review script distinguish intentional skips
        (insufficient articles, duplicate content, etc.) from genuine pipeline
        failures or missed workflow triggers.
        """
        marker_path = digests_dir / f".skip_{today.strftime('%Y%m%d')}.json"
        marker_path.parent.mkdir(parents=True, exist_ok=True)
        marker_data = {
            "date": today.isoformat(),
            "show": config.slug,
            "show_name": config.name,
            "reason": reason,
            "detail": detail,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
        try:
            # skips_today counts the date's retryable skips (engine/skip_retry.py)
            from engine.skip_retry import write_skip_marker
            write_skip_marker(marker_path, marker_data)
            logger.info("Skip marker written: %s (%s)", marker_path.name, reason)
        except OSError as exc:
            logger.warning("Failed to write skip marker: %s", exc)
        sys.exit(2)

    # Initialize pipeline metrics
    from engine.metrics import PipelineMetrics
    metrics = PipelineMetrics(show_slug=config.slug, episode_num=0)  # Updated after ep num known

    # 2. Episode number
    from engine.publisher import get_next_episode_number
    rss_path = PROJECT_ROOT / config.publishing.rss_file
    episode_num = get_next_episode_number(
        rss_path, digests_dir, mp3_glob_pattern=config.episode.mp3_glob,
    )
    # Members-only episodes (engine.access, Oct 13 2026) are not in the
    # public feed, so the members ledger is a second numbering source —
    # a number is never reused, and a public-weekly feed simply has gaps.
    from engine import access as _access
    _members_max = _access.max_members_episode(digests_dir)
    if _members_max >= episode_num:
        logger.info("Episode number: %d -> %d (members ledger reaches Ep%d)",
                    episode_num, _members_max + 1, _members_max)
        episode_num = _members_max + 1
    logger.info("Episode number: %d", episode_num)
    metrics.episode_num = episode_num

    # 2b. Checkpoint: skip only when today's episode fully published.
    # MP3 alone is NOT sufficient — a prior run may have synthesized
    # audio but failed before RSS / R2 / git commit (May 2026 audit).
    expected_mp3 = digests_dir / config.episode.filename_pattern.format(
        prefix=config.episode.prefix, num=episode_num, date=today,
    )
    from engine.publish_marker import (
        is_publish_complete,
        publish_marker_path,
        write_publish_complete_marker,
    )

    publish_marker = publish_marker_path(digests_dir, today)
    resume_youtube_requested = getattr(args, "resume_youtube", False)
    if (
        is_publish_complete(publish_marker)
        and not args.test
        and not resume_youtube_requested
    ):
        logger.info(
            "Checkpoint: publish complete for %s (marker %s). Skipping.",
            today.isoformat(), publish_marker.name,
        )
        return

    from engine.pipeline_resume import (
        apply_resume_args,
        apply_resume_youtube_args,
        load_resume_publish_state,
        should_resume_publish,
        should_resume_youtube,
    )

    digest_md_path = digests_dir / (
        f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}.md"
    )
    resume_youtube = should_resume_youtube(
        expected_mp3,
        digest_md_path,
        test_mode=args.test,
        dry_run=args.dry_run,
        force=resume_youtube_requested,
    )
    if resume_youtube_requested and not resume_youtube:
        logger.error(
            "Resume YouTube requires MP3 and digest on disk (%s, %s).",
            expected_mp3.name,
            digest_md_path.name,
        )
        sys.exit(1)

    resume_publish = should_resume_publish(
        expected_mp3,
        publish_marker,
        test_mode=args.test,
        dry_run=args.dry_run,
        force=getattr(args, "resume_publish", False),
    )
    if resume_youtube:
        args = apply_resume_youtube_args(args)
        resume_publish = True
        logger.info(
            "Resume YouTube: rebuilding/uploading videos for %s (skipping TTS).",
            expected_mp3.name,
        )
    elif resume_publish and not getattr(args, "resume_publish", False):
        logger.warning(
            "MP3 %s exists but publish marker missing — resume publish only "
            "(skipping fetch/TTS; YouTube skipped to avoid duplicate uploads).",
            expected_mp3.name,
        )

    # 2c. Access (Oct 13 2026, Nerra Personal gating — engine/access.py).
    # A members-only day runs only when paying members carry the show; the
    # check comes before any fetch or model spend. Test, rehearsal and
    # resume runs skip the demand read (the operator asked for them).
    access_today = _access.todays_access(config, today)
    metrics.record("access_today", access_today)
    if access_today == _access.MEMBERS:
        logger.info("Access: %s — today's episode is for Nerra Personal "
                    "members only and publishes nowhere public",
                    _access.describe(config))
        if not (args.test or args.dry_run or getattr(args, "rehearse", False)
                or resume_publish):
            _demand = _access.fetch_show_demand()
            _decision = _access.demand_decision(
                config.slug, _demand, _access.min_members(config),
                unknown=_access.unknown_demand(config))
            metrics.record("access_members", _decision.members)
            metrics.record("access_demand", _decision.reason)
            logger.info("Access: demand %s (%s members)", _decision.reason,
                        "unknown" if _decision.members is None else _decision.members)
            if _decision.reason == "demand_unknown":
                logger.warning(
                    "::warning::%s: member demand could not be read — producing "
                    "today's members episode anyway (a paying member may be "
                    "waiting; set PERSONAL_DEMAND_TOKEN to gate on demand)",
                    config.slug)
            if _decision.reason == "demand_unknown_skip":
                # Oct 15 2026: a show set to skip on unknown demand (the
                # Omni View desks) is made only for a member we can count.
                _skip_episode(
                    "member_demand_unknown",
                    f"{config.name} is {_access.describe(config).lower()} and "
                    "is made only when a paying member is known to carry it; "
                    "member demand could not be read (set PERSONAL_DEMAND_TOKEN "
                    "and deploy the gallery Worker).",
                )
            if not _decision.run:
                _skip_episode(
                    "no_member_demand",
                    f"{config.name} is {_access.describe(config).lower()}; "
                    f"{_decision.members} paying member(s) carry it, below "
                    f"access.min_members={_access.min_members(config)}.",
                )

    # 3. Tracker
    from engine.tracking import create_tracker, save_usage as _save_usage_raw
    tracker = create_tracker(config.name, episode_num)

    def save_usage(tracker_arg, output_dir):
        """Fold in xAI search-tool spend, then write the usage file.

        The fetch layer bills server-side search (x_search / web_search)
        per source consulted but has no tracker reference, so it
        accumulates in ``digests.xai_grok`` and is drained here. Wrapping
        save_usage rather than patching its seven call sites means the
        abort paths (refusal, billing stop) report the searches they
        already paid for instead of dropping them.
        """
        try:
            from digests.xai_grok import drain_search_usage, search_billing
            from engine.tracking import record_search_usage

            usage = drain_search_usage()
            if usage.get("calls"):
                record_search_usage(
                    tracker_arg,
                    calls=usage["calls"],
                    sources=usage["sources"],
                    prompt_tokens=usage["input_tokens"],
                    completion_tokens=usage["output_tokens"],
                    # the searches' own model: a show writing on 4.7 still
                    # searches on 4.3
                    model=str(usage.get("model")
                              or getattr(config.llm, "model", "") or ""),
                    **search_billing(usage),
                )
        except Exception as exc:  # never let accounting break a run
            logger.warning("Search cost accounting failed (non-fatal): %s", exc)
        return _save_usage_raw(tracker_arg, output_dir)

    # 3b. Initialize content lake database (idempotent — CREATE IF NOT EXISTS)
    try:
        from engine.content_lake import init_db as _init_lake_db
        _init_lake_db()
    except Exception as exc:
        logger.warning("Content lake init failed (non-fatal): %s", exc)

    final_mp3 = None
    audio_duration = 0.0
    x_thread = ""
    hook = None
    digest_md = None
    extra_context: dict = {}
    articles: list = []

    if resume_publish:
        args = apply_resume_args(args)
        try:
            rs = load_resume_publish_state(
                config,
                digests_dir=digests_dir,
                episode_num=episode_num,
                today=today,
                today_str=today_str,
                expected_mp3=expected_mp3,
                show_slug=args.show,
                extract_hook=_extract_hook,
                load_hook=_load_hook,
            )
        except FileNotFoundError as exc:
            logger.error("Resume publish aborted: %s", exc)
            sys.exit(1)
        x_thread = rs.x_thread
        hook = rs.hook
        final_mp3 = rs.final_mp3
        audio_duration = rs.audio_duration
        digest_md = rs.digest_md
        extra_context = rs.extra_context
        from engine.hook_articles import pop_hook_articles as _pop_ha
        _pop_ha(extra_context, slug=args.show)
    else:
        # 4 & 5. Pre-fetch hook + RSS fetch in parallel (concurrent.futures)
        hook_module = _load_hook(args.show)
        extra_context: dict = {}

        from engine.content_tracker import ContentTracker, SHOW_SECTION_PATTERNS

        # Prefer YAML-provided section patterns; fall back to hardcoded registry
        section_patterns = (
            config.content_tracking.section_patterns
            if config.content_tracking.section_patterns
            else SHOW_SECTION_PATTERNS.get(config.slug, {})
        )
        ct_cfg = config.content_tracking
        # Sep 30 2026: ``content_tracking.max_days`` was declared in
        # _defaults.yaml and never passed — the dataclass default happened
        # to match. It is the URL-dedup window now (a URL aired once is
        # never news again inside it): Tesla re-aired one 2013 Teslarati
        # page on 08-17, 09-08 and 09-23 while the tracker held the exact
        # URL under a date the 7-day URL window no longer reached.
        content_tracker = ContentTracker(
            config.slug,
            digests_dir,
            max_days=int(getattr(ct_cfg, "max_days", 14) or 14),
            quote_author_cooldown_days=getattr(ct_cfg, "quote_author_cooldown_days", 30),
        )
        content_tracker.load()
        # Oct 21 2026: a tracker written before the aired-only change holds
        # whole prompt lists as "covered"; rewrite it once from the digests.
        try:
            if content_tracker.migrate_to_aired(section_patterns):
                content_tracker.save()
        except Exception as _mig_exc:  # noqa: BLE001 — dedup memory, never blocks
            logger.warning("Tracker aired migration failed (non-fatal): %s", _mig_exc)
        if getattr(args, "rehearse", False):
            content_tracker.rehearse()

        feed_dicts = [
            {
                "url": s.url,
                "label": s.label,
                # Per-feed recency override (0 = the ladder's window).
                "window_hours": int(getattr(s, "window_hours", 0) or 0),
                "max_articles": int(getattr(s, "max_articles", 0) or 0),
            }
            for s in config.sources
        ]

        from concurrent.futures import ThreadPoolExecutor

        def _run_hook():
            if hook_module and hasattr(hook_module, "pre_fetch"):
                logger.info("Running pre-fetch hook for %s ...", args.show)
                return hook_module.pre_fetch(
                    config, episode_num=episode_num, today_str=today_str,
                ) or {}
            return {}

        def _run_fetch():
            min_articles = getattr(config, "min_articles", None) or 3
            return _fetch_with_expansion(
                feed_dicts, config.keywords, content_tracker, min_articles,
                config=config,
            )

        def _run_x_fetch():
            # X *sourcing* is decoupled from X *posting* (May 2026 MAB audit).
            # The May 12 2026 change gated X fetch on ``x_enabled`` to stop
            # non-posting shows paying for unused X calls — but that also
            # silently dropped curated X accounts as a CONTENT source for
            # shows like MAB. A show now opts back in with
            # ``x_fetch_enabled: true`` in its YAML; unset still defaults to
            # ``x_enabled`` so every other show is unchanged.
            from engine.fetcher import x_fetch_allowed, fetch_x_posts
            if not x_fetch_allowed(
                config.x_accounts,
                config.publishing.x_enabled,
                getattr(config, "x_fetch_enabled", None),
            ):
                return []
            from engine.fetcher import rotate_x_accounts
            _x_accounts = rotate_x_accounts(
                config.x_accounts,
                int(getattr(config, "x_accounts_per_run", 0) or 0),
                today,
            )
            if len(_x_accounts) < len(config.x_accounts):
                logger.info(
                    "X fetch reads %d of %d accounts today (x_accounts_per_run; "
                    "the rest rotate in on later days): %s",
                    len(_x_accounts), len(config.x_accounts),
                    ", ".join("@" + a.handle.lstrip("@") for a in _x_accounts),
                )
            return fetch_x_posts(
                _x_accounts, keywords=config.keywords,
                lookback_hours=int(getattr(config, "x_lookback_hours", 24) or 24),
            )

        articles = []
        x_posts = []
        rss_fetch_failed = False
        narrative_topic: dict = {}
        _prefetched_research = None
        # Oct 11 2026 — @grok as a research desk (engine.grok_leads).
        _grok_lead_sources: list = []
        deep_dive_leads_block = ""

        # Narrative-mode shows (Unintended Consequences) bypass RSS fetch +
        # slow-news fallback entirely — their input is a curated topic
        # queue, not daily news. Pick the next unproduced topic up-front;
        # if the queue is exhausted, skip the episode rather than producing
        # content with empty inputs.
        if getattr(config, "narrative_mode", False):
            from engine.topic_queue import pick_next_topic
            queue_path = PROJECT_ROOT / config.topic_queue_file
            narrative_topic = pick_next_topic(queue_path) or {}
            if not narrative_topic:
                _skip_episode(
                    "narrative_queue_empty",
                    f"Topic queue {config.topic_queue_file} has no unproduced "
                    f"entries. Append new topics to keep the show running.",
                )
                return  # _skip_episode raises SystemExit, but mypy doesn't know that
            logger.info(
                "Narrative mode: picked topic %r (%s)",
                narrative_topic.get("id"), narrative_topic.get("title"),
            )
            # Oct 11 2026 — the research floor. A narrative topic is written
            # only when its one web search finds at least
            # ``narrative_research_min`` sources; otherwise the topic is
            # recorded as a gate block (two defer it) and the next one is
            # tried. UC Ep139 aired an invented premise from a brief with 0
            # sources. Never more than three searches per run.
            _research_floor = int(getattr(config, "narrative_research_min", 0) or 0)
            _research_cap = int(getattr(config, "narrative_research", 0) or 0)
            if _research_floor > 0 and _research_cap > 0:
                from engine.fetcher import fetch_topic_research_articles
                from engine.hook_articles import normalize_hook_articles
                from engine.topic_queue import record_gate_block
                _tried: set = set()
                _found: list = []
                for _attempt in range(3):
                    with metrics.stage("narrative_research"):
                        _raw = fetch_topic_research_articles(
                            narrative_topic.get("title", ""),
                            narrative_topic.get("brief", ""),
                            max_results=_research_cap,
                            focus=str(getattr(config, "narrative_research_focus", "") or ""),
                        )
                    _found = normalize_hook_articles(_raw, slug=config.slug)
                    if len(_found) >= _research_floor:
                        break
                    logger.warning(
                        "::warning::Narrative research found %d source(s) for %r "
                        "(floor %d) — not writing it from memory; trying the next topic",
                        len(_found), narrative_topic.get("id"), _research_floor)
                    _tried.add(narrative_topic.get("id"))
                    # Annotate only a search that WORKED and came back thin:
                    # an outage also returns [] and must never defer good
                    # topics (two annotations defer one for the operator).
                    if _found:
                        try:
                            record_gate_block(queue_path, narrative_topic.get("id"),
                                              today.isoformat())
                        except Exception as _gb_exc:  # noqa: BLE001
                            logger.warning("record_gate_block failed: %s", _gb_exc)
                    _next = pick_next_topic(queue_path, exclude_ids=_tried) or {}
                    if not _next:
                        break
                    narrative_topic = _next
                    _found = []
                metrics.record("narrative_research_topics_tried", len(_tried) + 1)
                if len(_found) < _research_floor:
                    _skip_episode(
                        "narrative_research_thin",
                        f"No topic among {len(_tried) + 1} tried found "
                        f"{_research_floor}+ research sources; the show does not "
                        f"write a case from memory.",
                    )
                    return
                for _ra in _found:  # the gate must know these are the search model's
                    _ra["source_kind"] = "research"
                _prefetched_research = _found
                logger.info(
                    "Narrative mode: writing topic %r with %d research source(s)",
                    narrative_topic.get("id"), len(_found))
            metrics.record("narrative_mode", True)
            metrics.record("narrative_topic_id", narrative_topic.get("id", ""))
            # Skip the fetch threadpool entirely — articles stays [].

        # Deep-dive override (May 2026). A normally news-driven show can
        # produce an occasional standalone single-subject episode without
        # permanently switching to narrative_mode. Resolve up-front (like
        # narrative_mode) so this run bypasses the news fetch + slow-news +
        # digest-validation path. Fires when a queue entry is scheduled for
        # today / flagged when: next, or forced via --deep-dive <id>.
        deep_dive_topic: dict = {}
        is_deep_dive = False
        deep_dive_research_block = ""
        _dd_cfg = getattr(config, "deep_dive", None)
        _forced_dd = getattr(args, "deep_dive", None)
        if _forced_dd or (_dd_cfg and _dd_cfg.enabled and _dd_cfg.queue_file):
            if not (_dd_cfg and _dd_cfg.queue_file):
                _skip_episode(
                    "deep_dive_unconfigured",
                    f"--deep-dive {_forced_dd!r} given but show has no "
                    f"deep_dive.queue_file configured.",
                )
                return
            from engine.topic_queue import pick_deep_dive_topic
            _dd_queue = PROJECT_ROOT / _dd_cfg.queue_file
            deep_dive_topic = pick_deep_dive_topic(
                _dd_queue, today.isoformat(), force_id=_forced_dd,
            ) or {}
            if _forced_dd and not deep_dive_topic:
                _skip_episode(
                    "deep_dive_not_found",
                    f"--deep-dive {_forced_dd!r} matched no unproduced entry "
                    f"in {_dd_cfg.queue_file}.",
                )
                return
            if deep_dive_topic:
                is_deep_dive = True
                # Swap in the deep-dive prompts for this run only (config is a
                # per-run object, so this doesn't leak to other shows/days).
                if _dd_cfg.digest_prompt_file:
                    config.llm.digest_prompt_file = _dd_cfg.digest_prompt_file
                if _dd_cfg.podcast_prompt_file:
                    config.llm.podcast_prompt_file = _dd_cfg.podcast_prompt_file
                if _dd_cfg.system_prompt_file:
                    config.llm.system_prompt_file = _dd_cfg.system_prompt_file
                # Nov 10 2026: a queue entry may name its own prompt pair (a
                # flight special is not shaped like an earnings special).
                for _pf in ("digest_prompt_file", "podcast_prompt_file"):
                    _entry_pf = str(deep_dive_topic.get(_pf) or "").strip()
                    if _entry_pf:
                        if not (PROJECT_ROOT / _entry_pf).is_file():
                            _skip_episode(
                                "deep_dive_prompt_missing",
                                f"deep-dive entry {deep_dive_topic.get('id')!r} "
                                f"names {_pf} {_entry_pf!r}, which does not exist.",
                            )
                            return
                        setattr(config.llm, _pf, _entry_pf)
                # Deep dives want a fuller episode than the show's daily target.
                if getattr(_dd_cfg, "min_podcast_words", 0):
                    config.llm.min_podcast_words = _dd_cfg.min_podcast_words
                # Specials may run a deeper model than the daily pipeline
                # (same per-run-object swap as the prompt files above).
                if getattr(_dd_cfg, "model", ""):
                    config.llm.model = _dd_cfg.model
                    logger.info("Deep-dive model override: %s", _dd_cfg.model)
                if getattr(_dd_cfg, "max_tokens", 0):
                    config.llm.max_tokens = _dd_cfg.max_tokens
                if getattr(config, "reading_copy", False):
                    # The daily script reads finished stories; a special is
                    # written from its brief, with an outline and the thought
                    # that takes, as before Dec 30 2026.
                    config.reading_copy = False
                    config.llm.podcast_chain = True
                    config.llm.podcast_reasoning_effort = ""
                logger.info(
                    "Deep-dive mode: topic %r (%s)%s",
                    deep_dive_topic.get("id"), deep_dive_topic.get("title"),
                    " [forced]" if _forced_dd else "",
                )
                metrics.record("deep_dive_mode", True)
                metrics.record("deep_dive_topic_id", deep_dive_topic.get("id", ""))
                # Skip the fetch threadpool entirely — articles stays [].

                # Live grounding for a time-sensitive deep dive: if the queue
                # entry lists ``web_search_queries``, pull the current, sourced
                # state of the topic (web + X) so the episode reflects what's
                # being reported today instead of the model's training cutoff.
                # Best-effort — failure leaves the static brief in charge.
                _dd_queries = deep_dive_topic.get("web_search_queries") or []
                if _dd_queries:
                    try:
                        from engine.deep_dive_research import research_current_context
                        logger.info(
                            "Deep-dive: running live web+X research (%d queries) ...",
                            len(_dd_queries),
                        )
                        with metrics.stage("deep_dive_research"):
                            deep_dive_research_block = research_current_context(
                                deep_dive_topic.get("title", ""),
                                _dd_queries,
                                x_handles=deep_dive_topic.get("x_handles") or None,
                                today=today,
                                focus=str(deep_dive_topic.get("research_focus") or ""),
                            )
                        metrics.record(
                            "deep_dive_research_chars", len(deep_dive_research_block),
                        )
                    except Exception as exc:  # noqa: BLE001 — never block the episode
                        logger.warning("Deep-dive research errored: %s", exc)

        # Either alternate-content mode bypasses the news-fetch / slow-news /
        # validation machinery and feeds a single topic straight into the
        # digest+podcast chain.
        _topic_driven = bool(
            getattr(config, "narrative_mode", False) or is_deep_dive
        )
        _active_topic = narrative_topic or deep_dive_topic

        with metrics.stage("fetch_and_dedup"):
            with ThreadPoolExecutor(max_workers=3) as executor:
                hook_future = executor.submit(_run_hook)
                # Topic-driven runs (narrative mode + deep dives) take their
                # input from a curated topic, not the news cycle — skip the RSS
                # and X fetches entirely. (Narrative shows like UC also have no
                # sources, but deep-dive shows like MIT do, so the guard must be
                # explicit, not rely on an empty feed list.)
                fetch_future = None if _topic_driven else executor.submit(_run_fetch)
                x_fetch_future = None if _topic_driven else executor.submit(_run_x_fetch)

                try:
                    extra_context = hook_future.result(timeout=60)
                except Exception as exc:
                    # Nov 24 2026: a timeout's message is empty, so this line
                    # read "failed for spacex:  —" on three SpaceX episodes
                    # that lost their price and closing. Name the exception
                    # and record it, so a lost hook is a number, not a log.
                    logger.warning(
                        "Pre-fetch hook failed for %s: %s: %s — "
                        "continuing without hook data",
                        args.show, type(exc).__name__, exc,
                    )
                    print(f"::warning::{args.show}: pre-fetch hook failed "
                          f"({type(exc).__name__}) — the episode runs without "
                          "its hook data (price, closing, memory)")
                    metrics.record("pre_fetch_hook_failed", type(exc).__name__)
                    extra_context = {}
                # A hook may return ``metrics`` (Sep 23 2026: Top World's
                # desks_live_at_publish, Prediction Markets' week_board_rows)
                # — recorded here, never left inside the prompt context.
                _hook_metrics = extra_context.pop("metrics", None) if isinstance(extra_context, dict) else None
                if isinstance(_hook_metrics, dict):
                    for _hk, _hv in _hook_metrics.items():
                        try:
                            metrics.record(str(_hk), _hv)
                        except Exception:  # noqa: BLE001
                            pass

                if fetch_future is not None:
                    try:
                        articles = _await_fetch(fetch_future, "RSS fetch")
                    except Exception as exc:
                        logger.error("RSS fetch failed: %s: %s", type(exc).__name__, exc)
                        articles = []
                        # Distinguish a structural fetch failure from a genuine
                        # slow-news day. Without this flag, slow_news mode would
                        # happily ship an evergreen-only episode when feeds are
                        # actually broken, masking the outage from operators.
                        rss_fetch_failed = True

                if x_fetch_future is not None:
                    try:
                        x_posts = _await_fetch(x_fetch_future, "X account fetch")
                        if x_posts:
                            tracker["services"]["x_api"]["search_calls"] = len(x_posts)
                    except Exception as exc:
                        logger.warning("X account fetch failed: %s: %s — continuing with RSS only",
                                       type(exc).__name__, exc)
                        x_posts = []

        if rss_fetch_failed and not articles and not x_posts:
            _skip_episode(
                "rss_fetch_failed",
                "RSS fetch raised and no fallback content available. "
                "Refusing to ship evergreen filler on a fetch outage.",
            )

        # Merge X posts into articles, deduplicating against existing RSS articles
        if x_posts:
            # Aug 15 2026: X posts merged here bypassed exclude_title_patterns
            # entirely — the filter runs inside _fetch_with_expansion (RSS)
            # and the web-search route, but this merge happens after both,
            # so 13F/fund-position spam relayed by X accounts sailed into
            # digests (Tesla Ep566 cold-opened on "Deutsche Bank Boosts
            # Tesla Stake by $623M: TSLAming (X)"). Same filter, same
            # patterns, third call site.
            from engine.utils import exclude_title_patterns_for as _patterns_x
            from engine.utils import exclude_sources_for as _x_sources
            _x_excl = _patterns_x(config)
            if _x_excl:
                from engine.utils import drop_excluded_titles as _drop_x
                x_posts, _x_dropped = _drop_x(
                    x_posts, _x_excl, sources=_x_sources(config))
                if _x_dropped:
                    logger.info(
                        "Excluded %d X post(s) via exclude_title_patterns",
                        _x_dropped)
        if x_posts:
            logger.info("Merging %d X posts from %d account(s) into %d RSS articles",
                         len(x_posts), len(config.x_accounts), len(articles))
            from engine.utils import calculate_similarity
            _X_DEDUP_THRESHOLD = 0.65
            filtered_x = []
            for xp in x_posts:
                xp_title = (xp.get("title") or xp.get("summary") or "")[:200]
                if not xp_title:
                    filtered_x.append(xp)
                    continue
                is_dup = False
                for art in articles:
                    art_title = (art.get("title") or art.get("summary") or "")[:200]
                    if art_title and calculate_similarity(xp_title, art_title) >= _X_DEDUP_THRESHOLD:
                        logger.info("X post deduped against RSS article (%.0f%%): '%s'",
                                    calculate_similarity(xp_title, art_title) * 100,
                                    xp_title[:80])
                        is_dup = True
                        break
                if not is_dup:
                    filtered_x.append(xp)
            skipped = len(x_posts) - len(filtered_x)
            if skipped:
                logger.info("Cross-dedup filtered %d X post(s) that overlapped with RSS articles", skipped)
            # Sep 30 2026: X posts (and web-search results below) were the
            # two article paths that never met the content tracker — a
            # story aired last week arrived again through a post and was
            # not even title-deduped. Same filter the RSS ladder runs.
            try:
                _n_before_ct = len(filtered_x)
                filtered_x = content_tracker.filter_recent_articles(filtered_x)
                if len(filtered_x) != _n_before_ct:
                    logger.info(
                        "Content tracker dropped %d X post(s) already covered",
                        _n_before_ct - len(filtered_x))
            except Exception as _ct_exc:  # noqa: BLE001 — never block a run
                logger.warning("tracker filter on X posts failed (non-fatal): %s", _ct_exc)
            articles.extend(filtered_x)
            x_posts = filtered_x  # Update for accurate count below
        # X-source policy (Sep 23 2026): a show says how X posts may serve as
        # sources. linked_only drops a post that links no article (a
        # newsroom's post about its own story was already re-credited to
        # the article in _parse_x_posts); secondary moves posts behind
        # every fetched article so they cannot lead. "any" = legacy.
        _x_policy = str(getattr(config, "x_posts_as_sources", "any") or "any")
        if _x_policy != "any" and articles:
            from engine.fetcher import apply_x_source_policy
            articles, _x_dropped = apply_x_source_policy(articles, _x_policy)
            metrics.record("x_posts_dropped_unlinked", _x_dropped)
            if _x_dropped:
                logger.info("X-source policy %s dropped %d unlinked post(s)", _x_policy, _x_dropped)
        # Hook-supplied articles (Sep 2026, engine/hook_articles.py): a
        # pre_fetch hook may return ``articles`` — PRs, road events, a
        # journal search, a sibling desk's digest. Merged here, after the
        # RSS ladder and the X merge and before every article-driven gate,
        # so they reach the skip thresholds, the stale gate, news_section
        # and the claims gate's local texts exactly like a fetched item.
        from engine.hook_articles import merge_hook_articles, pop_hook_articles
        _hook_articles = pop_hook_articles(extra_context, slug=config.slug)
        if _hook_articles and not _topic_driven:
            articles, _n_hook = merge_hook_articles(articles, _hook_articles)
            metrics.record("articles_from_hook", _n_hook)
            logger.info("Merged %d hook-supplied article(s) (%d offered)",
                        _n_hook, len(_hook_articles))
        # Market move (Nov 24 2026, engine/market_move.py): when the show's
        # own stock closed 4% or more away from its previous close, the hook
        # hands back ``market_move`` and ONE search looks for dated reporting
        # on why. The results are ordinary articles (numbered list, page
        # fetch, claims gate); the block states the move and whether a
        # report was found. Run here, not in the hook: a search inside the
        # hook's 60 s budget is how SpaceX lost its price on three episodes.
        _move = extra_context.pop("market_move", None) if isinstance(extra_context, dict) else None
        if isinstance(extra_context, dict):
            extra_context.setdefault("market_move_section", "")
        if isinstance(_move, dict) and not _topic_driven:
            try:
                from engine import market_move as _mm
                with metrics.stage("market_move_search"):
                    _mv_found = _mm.fetch_move_articles(_move)
                from engine.hook_articles import normalize_hook_articles as _mv_norm
                _mv_found = _mv_norm(_mv_found, slug=config.slug)
                for _mva in _mv_found:  # the search model's, like research
                    _mva["source_kind"] = _mm.SOURCE_KIND_MARKET_MOVE
                articles, _n_mv = merge_hook_articles(articles, _mv_found)
                extra_context["market_move_section"] = _mm.render_block(_move, _mv_found)
                metrics.record("market_move_pct", _move.get("pct"))
                metrics.record("market_move_reports", len(_mv_found))
                metrics.record("market_move_reports_merged", _n_mv)
            except Exception as exc:  # noqa: BLE001 — never blocks the episode
                logger.warning("Market move desk failed (non-fatal): %s", exc)
        # Narrative research (Oct 9 2026): the topic-queue shows wrote from
        # a brief and nothing else — no Source lines, UC 0 verified claims in
        # eight episodes. One web search per topic (any date) supplies the
        # sources; merged as hook articles so they reach fetch_full_text,
        # news_section and the claims gate's local texts like a fetched item.
        # An empty result never skips the episode: the brief still carries it.
        _n_research = 0
        _research_max = int(getattr(config, "narrative_research", 0) or 0)
        if narrative_topic and _research_max > 0:
            from engine.fetcher import fetch_topic_research_articles
            from engine.hook_articles import normalize_hook_articles
            if _prefetched_research is not None:  # the research floor ran it
                _research = list(_prefetched_research)
            else:
                with metrics.stage("narrative_research"):
                    _research_raw = fetch_topic_research_articles(
                        narrative_topic.get("title", ""), narrative_topic.get("brief", ""),
                        max_results=_research_max,
                        focus=str(getattr(config, "narrative_research_focus", "") or ""),
                    )
                _research = normalize_hook_articles(_research_raw, slug=config.slug)
            for _ra in _research:  # the gate must know these are the search model's
                _ra["source_kind"] = "research"
            articles, _n_research = merge_hook_articles(articles, _research)
            metrics.record("narrative_research_articles", _n_research)
            logger.info("Narrative research: %d source(s) for topic %r",
                        _n_research, narrative_topic.get("title", "")[:80])
        # Grok leads (Oct 11 2026): questions people asked @grok on X about
        # the show's beat, each grounded in primary pages fetched for it,
        # rendered as a writer-only angle for the deep dive. Grok's answer
        # is never an article or a source; only the fetched pages reach the
        # claims gate. No leads, or any failure, = the episode as before.
        _gl_cfg = getattr(config, "grok_leads", None)
        if _gl_cfg is not None and getattr(_gl_cfg, "enabled", False) and not narrative_topic:
            try:
                from engine.grok_leads import fetch_grok_leads, ground_leads, render_leads_block
                _gl_stats: dict = {}
                with metrics.stage("grok_leads"):
                    _gl_raw = fetch_grok_leads(
                        _gl_cfg.topics, max_leads=int(_gl_cfg.max_leads or 2),
                        lookback_hours=int(_gl_cfg.lookback_hours or 48),
                        stats=_gl_stats)
                    _gl_kept, _grok_lead_sources = ground_leads(
                        _gl_raw, max_leads=int(_gl_cfg.max_leads or 2),
                        min_sources=int(_gl_cfg.min_sources or 2),
                        research_max=int(_gl_cfg.research_max or 4), slug=config.slug)
                deep_dive_leads_block = render_leads_block(_gl_kept)
                metrics.record("grok_leads_found", len(_gl_raw))
                # Dec 8 2026: 2 = the first request found nothing and the
                # reordered retry ran (engine.grok_leads.fetch_grok_leads).
                metrics.record("grok_leads_requests", int(_gl_stats.get("requests", 0)))
                metrics.record("grok_leads_kept", len(_gl_kept))
                metrics.record("grok_lead_sources", len(_grok_lead_sources))
                logger.info("Grok leads: %d found, %d kept with %d fetched source(s)",
                            len(_gl_raw), len(_gl_kept), len(_grok_lead_sources))
            except Exception as _gl_exc:  # noqa: BLE001 — leads are optional
                logger.warning("Grok leads unavailable: %s", _gl_exc)
                deep_dive_leads_block, _grok_lead_sources = "", []
        logger.info("After fetch + dedup: %d articles (incl. %d X posts)", len(articles), len(x_posts))

        # 5a2. Web search fallback — if articles below quality threshold, try Grok web_search
        web_articles: list = []
        min_quality = getattr(config, "min_articles", 6) or 6
        # Count how many articles are actually ON TOPIC, not just how many
        # arrived. The fetch ladder's last resort drops keyword filtering
        # entirely, so a show starved of relevant material ends the fetch
        # with a LARGE pile of loosely-related ones — and the old
        # ``len(articles) < min_quality`` gate then read that pile as
        # health and skipped web search. Offshore North Ep001 finished with
        # 70 articles against min_articles=4, so its eight configured
        # web_search_queries could never run: 70 < 4 is never true. The
        # digest that resulted was 697 words against a 1300 target.
        # Region allow-list (Sep 23 2026, the local shows): an article must
        # name one of the show's places in its title or opening text or it
        # is dropped here, before any digest sees it — Patch's AI local
        # newsletters put "the wrong Springfield" in front of readers a few
        # times a week, and that is the likeliest Ep1 embarrassment on a
        # local desk. Hook articles (roads, weather) are the show's own and
        # always pass. Metric: articles_dropped_off_region.
        _region_terms = [t for t in (getattr(config, "region_allowlist", []) or []) if t]
        if _region_terms and articles:
            import re as _re
            _region_re = _re.compile(
                r"(?<![A-Za-z])(?:" + "|".join(_re.escape(t) for t in _region_terms) + r")(?![A-Za-z])",
                _re.IGNORECASE)

            def _in_region(art: dict) -> bool:
                if art.get("source_kind") == "hook":
                    return True
                blob = (f"{art.get('title', '')} "
                        f"{str(art.get('content_text') or art.get('description') or '')[:300]}")
                return bool(_region_re.search(blob))
            _before_region = len(articles)
            articles = [a for a in articles if _in_region(a)]
            _off_region = _before_region - len(articles)
            metrics.record("articles_dropped_off_region", _off_region)
            if _off_region:
                logger.info("Region allow-list dropped %d of %d article(s)", _off_region, _before_region)

        _kw_lower = [k.lower() for k in (getattr(config, "keywords", []) or [])]

        def _is_on_topic(art: dict) -> bool:
            if not _kw_lower:
                return True
            blob = f"{art.get('title', '')} {art.get('description', '')}".lower()
            return any(k in blob for k in _kw_lower)

        _relevant = sum(1 for a in articles if _is_on_topic(a))
        if _kw_lower and _relevant < len(articles):
            logger.info(
                "Relevance check: %d of %d articles match this show's keywords",
                _relevant, len(articles),
            )
        # web_search_always (offshore_north, Aug 2026): a healthy on-topic
        # COUNT from aggregators is not the same as usable material. The
        # 2026-08-14 rerun had 16 on-topic articles (mostly Google News
        # Vendée aggregation), the gate stayed shut, and the digest came
        # out at 493 words — the show's only route to imoca.org and
        # theoceanrace.com never ran. Shows that declare web search
        # load-bearing fire it every episode.
        _search_wanted = (
            min(len(articles), _relevant) < min_quality
            or getattr(config, "web_search_always", False)
        )
        if (
            not _topic_driven
            and _search_wanted
            and getattr(config, "web_search_queries", None)
        ):
            logger.info(
                "Web search firing (%d articles, %d on-topic, threshold %d, "
                "always=%s) ...",
                len(articles), _relevant, min_quality,
                getattr(config, "web_search_always", False),
            )
            try:
                from engine.fetcher import fetch_web_search_articles
                # Nov 24 2026: the search asks as far back as the show's
                # own fetch ladder reaches. Offshore North is weekly
                # (fetch_expansion_hours: [168]) and its eight queries were
                # each asked for "the last 24 hours": on Nov 23 all eight
                # answered that nothing was recent and the episode skipped
                # as too thin, as it had on Nov 16. A show with no custom
                # ladder passes 24 and its request is unchanged.
                _search_window = max(
                    [int(h) for h in (getattr(config, "fetch_expansion_hours", None) or [])]
                    or [24])
                web_articles = fetch_web_search_articles(
                    config.web_search_queries,
                    keywords=config.keywords,
                    window_hours=_search_window,
                )
                if web_articles:
                    # July 16 2026: web-search results bypassed the per-show
                    # exclude_title_patterns filter (it only ran on the RSS
                    # path) — PT Ep116's pure-astronomy exoplanet story
                    # arrived via web search despite \bexoplanets?\b being
                    # excluded. Apply the same filter here.
                    from engine.utils import exclude_title_patterns_for as _patterns_web
                    _excl_web = _patterns_web(config)
                    if _excl_web:
                        from engine.utils import drop_excluded_titles
                        from engine.utils import exclude_sources_for
                        web_articles, _n_web_excl = drop_excluded_titles(
                            web_articles, _excl_web,
                            sources=exclude_sources_for(config),
                        )
                        if _n_web_excl:
                            logger.info(
                                "Excluded %d web-search article(s) matching "
                                "exclude_title_patterns", _n_web_excl,
                            )
                if web_articles:
                    from engine.utils import calculate_similarity
                    # Dedup web articles against existing RSS+X articles
                    deduped_web = []
                    for wa in web_articles:
                        wa_title = wa.get("title", "")[:200]
                        is_dup = any(
                            calculate_similarity(wa_title, a.get("title", "")[:200]) >= 0.65
                            for a in articles
                        )
                        if not is_dup:
                            deduped_web.append(wa)
                    logger.info(
                        "Web search: %d articles found, %d after cross-dedup",
                        len(web_articles), len(deduped_web),
                    )
                    # Sep 30 2026: same tracker filter the RSS ladder runs
                    # (see the X merge above) — a web result is not exempt
                    # from "already covered" because it arrived by search.
                    try:
                        _n_before_ct = len(deduped_web)
                        deduped_web = content_tracker.filter_recent_articles(deduped_web)
                        if len(deduped_web) != _n_before_ct:
                            logger.info(
                                "Content tracker dropped %d web-search article(s) already covered",
                                _n_before_ct - len(deduped_web))
                    except Exception as _ct_exc:  # noqa: BLE001
                        logger.warning("tracker filter on web results failed (non-fatal): %s", _ct_exc)
                    articles.extend(deduped_web)
                    web_articles = deduped_web
            except Exception as exc:
                logger.warning("Web search fallback failed (non-fatal): %s", exc)

        logger.info(
            "Content pipeline: %d RSS + %d X + %d web_search = %d total",
            len(articles) - len(x_posts) - len(web_articles),
            len(x_posts), len(web_articles), len(articles),
        )
        metrics.record("article_count", len(articles))

        # Source-collapse alarm (July 24 2026, MIT Ep115): a show that
        # normally fetches 200-350 articles shipped a day on 9 — the
        # digest then sourced every section from the X-post block (6/6
        # x.com citations, duplicate URLs) and ran thin. Above the
        # min_articles_skip floor nothing surfaced. Compare today's count
        # against the show's own recent median and warn loudly (GitHub
        # annotation) so a degraded-fetch day is visible the same morning.
        # Log-only — never blocks the episode.
        try:
            # Two baselines, because one is not enough (August 2026, MIT).
            # The original alarm compared today against the median of the
            # last 10 episodes only. That catches a cliff and is blind to a
            # slide: MIT's fetch fell from a median of 274 articles
            # (ep90-119) to 50-64 (ep120-137) and the alarm went quiet
            # after three firings, because the decayed counts became the
            # baseline the next comparison used. Three of its RSS sources
            # had started returning 403/500 and nothing said so for
            # eighteen episodes. The short window still catches a sudden
            # cliff; a long window that reaches back BEFORE the slide
            # catches the slide itself.
            def _counts_from(paths) -> list[int]:
                out: list[int] = []
                for _mf in paths:
                    try:
                        _mc = json.loads(_mf.read_text(encoding="utf-8")).get(
                            "counters", {}).get("article_count")
                        if isinstance(_mc, (int, float)) and _mc > 0:
                            out.append(int(_mc))
                    except (json.JSONDecodeError, OSError, ValueError):
                        continue
                return out

            _metric_files = sorted(
                Path(config.episode.output_dir).glob("metrics_ep*.json"),
                key=_episode_num_from_metrics_path,
            )
            _recent_counts = _counts_from(_metric_files[-10:])
            _baseline_counts = _counts_from(_metric_files[-60:-10])

            def _median_of(vals: list[int]) -> int | None:
                return sorted(vals)[len(vals) // 2] if vals else None

            _median = _median_of(_recent_counts)
            _baseline = _median_of(_baseline_counts)
            if _median is not None:
                metrics.record("article_count_recent_median", _median)
            if _baseline is not None:
                metrics.record("article_count_baseline_median", _baseline)

            _alarm = None
            if (
                len(_recent_counts) >= 5
                and _median is not None
                and _median >= 40
                and len(articles) < _median * 0.25
            ):
                _alarm = (
                    f"article fetch collapsed — {len(articles)} articles vs "
                    f"recent median {_median}"
                )
            elif (
                len(_baseline_counts) >= 10
                and _baseline is not None
                and _baseline >= 40
                and _median is not None
                and _median < _baseline * 0.5
            ):
                # Slow decay: the last 10 episodes are running at under half
                # the volume of the 50 before them. Fires every episode until
                # the feeds are repaired or the new level becomes the
                # baseline — which is the point, since silence is what let
                # the previous slide run for three weeks.
                _alarm = (
                    f"article fetch has DECAYED — recent median {_median} vs "
                    f"longer-run baseline {_baseline} (sources may be "
                    f"returning errors; probe the feed list)"
                )

            if _alarm:
                metrics.record("article_count_degraded", True)
                print(
                    f"::warning::{config.slug}: {_alarm}. Digest will lean on "
                    f"X/web-search sources; check feed health.",
                    flush=True,
                )
                logger.warning("%s: %s", config.slug, _alarm)
        except (OSError, TypeError, ValueError, AttributeError) as exc:
            # Alarm must never break a run — degrade to a debug line.
            logger.debug("article-collapse check failed: %s", exc)

        if not articles and not _topic_driven:
            logger.warning("No articles found even after expanded search. Skipping episode.")
            _skip_episode("no_articles", "No articles found even after expanded search.")

        # Skip episode if digest would be too thin — or activate slow news mode
        # An explicit 0 means "never skip for thin news" — the old
        # ``or 3`` silently turned it back into 3 (Sep 2026).
        _mas = getattr(config, "min_articles_skip", None)
        skip_threshold = 3 if _mas is None else int(_mas)
        slow_news_mode = False
        selected_segs: list = []

        # Helper: query content lake for recently covered topics (for segment selection)
        def _get_covered_topics() -> set:
            try:
                from engine.content_lake import query_show_range
                from datetime import timedelta
                hist = query_show_range(
                    args.show,
                    (today - timedelta(days=30)).isoformat(),
                    today.isoformat(),
                )
                topics: set = set()
                for ep in hist:
                    topics.update(t.lower() for t in ep.get("topics", []))
                return topics
            except Exception as exc:
                logger.warning("Content lake query failed (dedup disabled): %s", exc)
                return set()

        if (
            len(articles) < skip_threshold
            and not _topic_driven
        ):
            from engine.slow_news import is_slow_news_day, load_segment_library, select_segments

            if is_slow_news_day(len(articles), config):
                logger.info(
                    "Slow news day: %d article(s) below threshold %d — activating evergreen segments",
                    len(articles), skip_threshold,
                )
                library = load_segment_library(config.slow_news.library_file)
                recent_seg_ids = content_tracker.get_recent_segment_ids(
                    days=config.slow_news.cooldown_days,
                )
                selected_segs = select_segments(
                    library,
                    recent_seg_ids,
                    max_segments=config.slow_news.max_segments,
                    mode=config.slow_news.selection_mode,
                    covered_topics=_get_covered_topics(),
                )
                slow_news_mode = True
                metrics.record("slow_news_mode", True)
            else:
                logger.warning(
                    "Only %d article(s) found — below minimum threshold (%d) for a quality episode. Skipping.",
                    len(articles), skip_threshold,
                )
                _skip_episode(
                    "insufficient_articles",
                    f"Only {len(articles)} article(s) found — below minimum threshold ({skip_threshold}).",
                )

        # 5b2. Thin content detection — article count is above skip threshold but
        #      below the quality threshold (min_articles).  Activate slow news mode
        #      to supplement with evergreen segments so the LLM has enough material.
        min_quality = getattr(config, "min_articles", 6) or 6
        if (
            not _topic_driven
            and not slow_news_mode
            and len(articles) < min_quality
            and config.slow_news.enabled
        ):
            from engine.slow_news import load_segment_library, select_segments

            logger.warning(
                "Thin content: %d articles (skip threshold %d met, quality "
                "threshold %d not met) — supplementing with evergreen segments",
                len(articles), skip_threshold, min_quality,
            )
            library = load_segment_library(config.slow_news.library_file)
            recent_seg_ids = content_tracker.get_recent_segment_ids(
                days=config.slow_news.cooldown_days,
            )
            selected_segs = select_segments(
                library,
                recent_seg_ids,
                max_segments=config.slow_news.max_segments,
                mode=config.slow_news.selection_mode,
                covered_topics=_get_covered_topics(),
            )
            slow_news_mode = True
            metrics.record("slow_news_mode", True)
            metrics.record("slow_news_trigger", "thin_content")

        # 5c. Pre-dedup cap: high-volume shows (OV with 28 general-news feeds)
        # can fetch 200-300 raw articles.  Pairwise dedup is O(n²), so 288
        # articles → ~41K comparisons → 80s.  Capping at 150 keeps the dedup
        # stage under 30s while still seeing enough variety for quality selection.
        MAX_RAW_BEFORE_DEDUP = 150
        if len(articles) > MAX_RAW_BEFORE_DEDUP:
            logger.info(
                "Pre-dedup cap: %d → %d articles (keeping most recent / highest relevance)",
                len(articles), MAX_RAW_BEFORE_DEDUP,
            )
            # Hook articles are merged LAST, so a plain slice cut them first:
            # Vancouver Ep1 (2026-09-23) fetched 152, sliced to 150, and lost
            # exactly its two — the DriveBC and Environment Canada articles —
            # so Getting Around shipped with no forecast. Same rule as the
            # 40-article cap below: keep them, trim the feed articles.
            _hook_pre = [a for a in articles if a.get("source_kind") == "hook"]
            _feed_pre = [a for a in articles if a.get("source_kind") != "hook"]
            articles = _feed_pre[:max(MAX_RAW_BEFORE_DEDUP - len(_hook_pre), 0)] + _hook_pre

        # 5d. Sort by relevance_score desc to select the best articles for the
        # cap, then restore chronological order for the LLM prompt.  Prompt order
        # influences the model's output format — reordering articles can cause the
        # LLM to break the structured digest template (headings, numbered items).
        # Launch-cohort follow-up (Sep 23 2026): a show's preferred primary
        # publishers (config.preferred_domains — regulators, courts, journals,
        # the city's own newsroom) get a relevance bonus so they survive the
        # cap below, and their listing carries a tag the digest prompt can
        # lean on for lead claims. Empty list = byte-identical.
        try:
            from engine.preferred_sources import mark_preferred_articles
            _n_pref = mark_preferred_articles(
                articles, getattr(config, "preferred_domains", None) or []
            )
            if _n_pref:
                # Consumer: scripts/review_snapshot.py + the per-show ledger
                # predictions on the x.com source share.
                metrics.record("articles_preferred_in_prompt", _n_pref)
        except Exception as _pref_exc:  # noqa: BLE001 — never block a run
            logger.warning("preferred_domains marking failed (non-fatal): %s", _pref_exc)

        # Dec 4 2026 (flagship review): the cap below was a recency sort —
        # every feed article scores 0.0 — and on Dec 4 it cut every wire
        # report of the day's biggest Tesla story. A story at least three
        # outlets carry keeps its two best articles (engine/story_breadth.py).
        if getattr(config, "story_breadth", True):
            try:
                from engine.story_breadth import boost_broad_stories, is_broad
                _n_broad = boost_broad_stories(articles)
                # Consumer: scripts/review_snapshot.py and the show review
                # (broad stories in the fetch vs. stories the digest told).
                metrics.record("story_breadth_boosted", _n_broad)
                metrics.record("story_breadth_stories", len({
                    a.get("story_breadth_lead") for a in articles if is_broad(a)}))
            except Exception as _sb_exc:  # noqa: BLE001 — never block a run
                logger.warning("Story breadth boost failed (non-fatal): %s", _sb_exc)

        articles.sort(
            key=lambda a: (a.get("relevance_score", 0.0), a.get("published_date", "")),
            reverse=True,
        )

        # 5e. Cap article count to prevent prompt bloat and quality degradation.
        # Bumped 25 → 40 (May 2026 operator feedback): every show's digest
        # asks for a Top 12-15 list, plus the Spotlight / Deep Dive
        # sections. A 25-article cap left the LLM nothing to choose from
        # — when 6 of 25 were Google-News-aggregated duplicates of the
        # same story, the surviving 19 barely cleared "Top 15" and the
        # digest shrank to 6-8 substantive items. 40 articles gives the
        # LLM headroom to drop near-duplicates and still hit the 15-item
        # target with diverse angles. Prompt token usage rises ~30%
        # (~1200 extra tokens) but stays well under the 128k context.
        # Oct 19 2026: 40 → DEFAULT_MAX_PROMPT_ARTICLES (60), per show via
        # ``max_prompt_articles`` — the digest now carries an Also Today run
        # for every remaining qualifying story, so the prompt lists more of
        # what was fetched instead of discarding it before the model sees it.
        from engine.config import DEFAULT_MAX_PROMPT_ARTICLES
        MAX_ARTICLES_FOR_LLM = int(
            getattr(config, "max_prompt_articles", 0) or DEFAULT_MAX_PROMPT_ARTICLES)
        MAX_HOOK_ARTICLES_FOR_LLM = 12
        # Oct 21 2026: every candidate article, before the prompt cap — the
        # story catalog keeps what the run fetched and did not use.
        _catalog_fetched = list(articles)
        if len(articles) > MAX_ARTICLES_FOR_LLM:
            logger.info(
                "Capping articles from %d to %d to prevent prompt bloat",
                len(articles), MAX_ARTICLES_FOR_LLM,
            )
            # Hook-supplied articles (engine.hook_articles) are merged LAST,
            # so a plain slice cut them first — the Peptides dry run
            # (2026-09-22) merged 4 Europe PMC abstracts for the spotlight and
            # then capped 116 -> 40, dropping every one. They are the show's
            # evidence, not overflow: keep them (bounded) and trim the feed
            # articles instead.
            _hook_kept = [a for a in articles if a.get("source_kind") == "hook"][:MAX_HOOK_ARTICLES_FOR_LLM]
            _feed = [a for a in articles if a.get("source_kind") != "hook"]
            articles = _feed[:MAX_ARTICLES_FOR_LLM - len(_hook_kept)] + _hook_kept
        # Consumer: the dashboard's prompt_articles_reported_pct_7d (Oct 19
        # 2026 — items shipped over articles the prompt listed) and the show
        # review. Recorded on every run so the share can never read as a
        # fake zero on a day the cap never fired.
        metrics.record("articles_in_prompt", len(articles))

        # 5f. Restore chronological order for the prompt — LLMs follow the digest
        # format template more reliably when articles appear newest-first by feed,
        # not reordered by an internal score the model doesn't see.
        articles.sort(key=lambda a: a.get("published_date", ""), reverse=True)

        # Dec 28 2026 (flagship depth review, engine/lead_story.py): the
        # story the most outlets carry in this listing, found with a looser,
        # seed-centred match than story_breadth's (Starship's first double
        # catch was 14 outlets here on Dec 23; the tight match split it into
        # six stories, the largest eight outlets, and the item cited three). Its
        # members carry its real outlet count, so the listing label and the
        # running-story note read it; the full-text fetch below reads up to
        # ``lead_story_outlets`` of its outlets; the digest prompt names it
        # in one fact line. Opt-in; 0 is byte-identical.
        _lead_story = None
        _lead_tokens = None
        _lead_n = int(getattr(config, "lead_story_outlets", 0) or 0)
        if _lead_n and articles:
            try:
                from engine.lead_story import (
                    StoryTokens, find_lead_story, mark_lead_story)
                _lead_tokens = StoryTokens([
                    h for ep in (content_tracker.data.get("episodes", []) or [])[-45:]
                    for h in (ep.get("headlines") or [])
                ])
                _lead_story = find_lead_story(articles, _lead_tokens)
                mark_lead_story(articles, _lead_story)
                # Consumer: the register entry flagship-lead-depth-2026-12-28
                # (the lead's size against what the digest's first item cited).
                metrics.record("lead_story_outlets",
                               _lead_story.outlets if _lead_story else 0)
                if _lead_story is not None:
                    logger.info(
                        "Lead story: %d outlets carry %r (%d listed articles)",
                        _lead_story.outlets,
                        (articles[_lead_story.seed].get("title") or "")[:90],
                        len(_lead_story.members))
            except Exception as _ls_exc:  # noqa: BLE001 — never block a run
                logger.warning("Lead-story marking failed (non-fatal): %s", _ls_exc)
                _lead_story = None

        # 6. Build template vars for digest prompt
        # Regex to strip dateline suffixes that RSS sources (e.g. Teslarati)
        # embed in article titles — e.g. "Tesla Model 2 Rises April 12, 2026,
        # 1:54 AM PST".  The published_date field already carries this info.
        _DATELINE_TAIL = re.compile(
            r"\s*(?:January|February|March|April|May|June|July|August|September|"
            r"October|November|December)\s+\d{1,2},?\s+\d{4},?\s+\d{1,2}:\d{2}\s*(?:AM|PM)\s*(?:PST|PDT|EST|EDT|CST|CDT|UTC|GMT)?\s*$",
            re.IGNORECASE,
        )

        from engine.utils import prompt_pub_date

        # Story-recurrence memory (Aug 2026): inline "already covered —
        # update, don't re-tell" notes attached to the exact articles the
        # model is deciding about. Reads the dated headline window the
        # ContentTracker already persists; matching is salient-token
        # overlap with an automatic common-token filter so re-headlined
        # versions of a story are caught (the class the 0.72 title-
        # similarity dedup and the flat DO-NOT-REPEAT list both missed —
        # Fort Bend ran 5 of 10 Tesla episodes). Best-effort: any failure
        # renders the legacy listing.
        _recurrence_notes: dict = {}
        _recurrence_index = None
        # The list as the notes below are written on it (see "the notes
        # follow their articles" under the stale gate).
        _noted_articles = list(articles)
        if getattr(config, "story_recurrence", False):
            try:
                from engine.story_recurrence import (
                    RecurrenceIndex, ToldLookup, annotate_articles, told_share)
                _recurrence_index = RecurrenceIndex(
                    content_tracker.data.get("episodes", []),
                    exclude_date=datetime.date.today().isoformat(),
                )
                # Dec 1 2026: each note carries the sentence the show aired
                # (content lake, one query). Off: story_recurrence_told: false.
                _told = None
                if getattr(config, "story_recurrence_told", True):
                    _today = datetime.date.today()
                    # The whole headline window: the Dec 1 rehearsals cited
                    # days up to 37 back, and a 21-day lookup left those
                    # notes with a headline only.
                    _win_dates = [str(e.get("date", ""))[:10] for e in
                                  content_tracker.data.get("episodes", []) or []
                                  if e.get("date")]
                    _told = ToldLookup.from_lake(
                        config.slug,
                        min(_win_dates) if _win_dates else
                        (_today - datetime.timedelta(days=21)).isoformat(),
                        (_today - datetime.timedelta(days=1)).isoformat())
                    _told.fill_missing_dates(ToldLookup.from_digests(
                            PROJECT_ROOT / config.episode.output_dir,
                            min(_win_dates) if _win_dates else
                            (_today - datetime.timedelta(days=21)).isoformat(),
                            (_today - datetime.timedelta(days=1)).isoformat()))
                _recurrence_notes = annotate_articles(
                    articles, _recurrence_index, told=_told)
                _with_told, _ = told_share(_recurrence_notes)
                metrics.record("story_recurrence_told", _with_told)
                for _ri, _rn in sorted(_recurrence_notes.items())[:12]:
                    logger.info("Recurrence note on %r: %s",
                                (articles[_ri].get("title") or "")[:80],
                                _rn.strip()[30:330])
                if _recurrence_notes:
                    logger.info(
                        "Story recurrence: %d of %d articles matched the "
                        "recent-coverage window and carry update-don't-"
                        "retell notes", len(_recurrence_notes), len(articles))
                metrics.record("story_recurrence_annotated",
                               len(_recurrence_notes))
            except Exception as _rec_exc:  # noqa: BLE001 — never block a run
                logger.warning("Story recurrence annotation failed "
                               "(non-fatal): %s", _rec_exc)
                _recurrence_notes = {}

        # Same-story clustering (Oct 1 2026 readout): eight outlets on one
        # Model 3 refresh became eight digest items and five tellings in
        # the script. Later members of a cluster carry an inline "ONE item,
        # fold this angle in" note; the lead carries nothing. Data-side,
        # nothing dropped. Best-effort: any failure renders the legacy
        # listing.
        _cluster_notes: dict = {}
        _article_clusters: list = []
        if getattr(config, "story_clusters", False):
            try:
                from engine.story_clusters import (
                    annotate_articles as _cluster_annotate,
                    cluster_articles as _cluster_articles)
                _window_heads = [
                    h for ep in (content_tracker.data.get("episodes", []) or [])[-45:]
                    for h in (ep.get("headlines") or [])
                ]
                _article_clusters = _cluster_articles(
                    articles, window_headlines=_window_heads)
                _cluster_notes = _cluster_annotate(
                    articles, window_headlines=_window_heads)
                # Oct 14 2026: a story two outlets carry is the likeliest
                # Lead or Closer Look, so the full-text fetch below reads
                # its members before the newest stray item.
                for _grp in _article_clusters:
                    for _gi in _grp:
                        if 0 <= _gi < len(articles):
                            articles[_gi]["story_cluster_size"] = len(_grp)
                if _article_clusters:
                    logger.info(
                        "Story clusters: %d cluster(s) covering %d of %d articles "
                        "carry one-item notes",
                        len(_article_clusters),
                        sum(len(g) for g in _article_clusters), len(articles))
                metrics.record("story_clusters_found", len(_article_clusters))
                metrics.record("story_clusters_annotated", len(_cluster_notes))
            except Exception as _cl_exc:  # noqa: BLE001 — never block a run
                logger.warning("Story clustering failed (non-fatal): %s", _cl_exc)
                _cluster_notes, _article_clusters = {}, []

        # Full article text (Sep 14 2026 Offshore North review, fix 1):
        # the prompt listed each source's headline and one-line teaser,
        # so the model reported WHEN a channel was updated and never WHAT
        # it said (Ep004 called the boat's position "unconfirmed" while
        # the unopened Sept 2 post said it was heading back to Europe).
        # Opt-in per show via ``fetch_full_text: N``; 0 = byte-identical
        # listing for every other show. Best-effort: never blocks a run.
        # Dec 28 2026: the lead story first, from up to ``lead_story_outlets``
        # of its outlets at the longer clip; a failed or paywalled page is
        # replaced by the next outlet. The general pass below skips what this
        # read (engine.article_text.enrich_lead_story).
        if _lead_story is not None:
            try:
                from engine.article_text import enrich_lead_story
                _n_lead_text = enrich_lead_story(
                    _lead_story.member_articles_by_outlet(),
                    outlets=_lead_n,
                    max_chars=int(getattr(config, "lead_story_chars", 4000) or 4000),
                )
                # Consumer: flagship-lead-depth-2026-12-28 (outlets read for
                # the lead vs. sources its digest item cites).
                metrics.record("lead_story_full_text", _n_lead_text)
            except Exception as _lt_exc:  # noqa: BLE001 — never block a run
                logger.warning("Lead-story full text failed (non-fatal): %s", _lt_exc)

        _full_text_n = int(getattr(config, "fetch_full_text", 0) or 0)
        if _full_text_n and articles:
            try:
                from engine.article_text import enrich_articles_with_full_text
                _prio = [
                    (getattr(src, "label", "") or "")
                    for src in (config.sources or [])
                    if getattr(src, "freshness_report", False)
                ]
                _n_full = enrich_articles_with_full_text(
                    articles,
                    max_articles=_full_text_n,
                    max_chars=int(getattr(config, "fetch_full_text_chars", 2500) or 2500),
                    priority_sources=_prio,
                )
                # Consumer: scripts/review_snapshot.py + the show review
                # (a zero here on a full-text show means the fetch layer
                # went dark, not that the week was quiet).
                metrics.record("articles_full_text", _n_full)
                # Sep 23 2026: a syndicated copy is credited to the wire its
                # dateline names (Omni View Europe Ep1: "The Mighty 790 KFGO").
                try:
                    from engine.fetcher import credit_wire_datelines
                    _n_wire = credit_wire_datelines(articles)
                    if _n_wire:
                        metrics.record("articles_wire_credited", _n_wire)
                except Exception as _wexc:  # noqa: BLE001
                    logger.debug("wire credit skipped: %s", _wexc)
            except Exception as _ft_exc:  # noqa: BLE001 — never block a run
                logger.warning("Full-text enrichment failed (non-fatal): %s", _ft_exc)

        # Nothing older than N days is news (Sep 18 2026, Offshore North
        # round-1 fix 8). The page publish date read during the full-text
        # fetch outranks the feed date, so a story Google News re-surfaced
        # under a fresh index date is caught here (Ep005 reported the
        # 1 Sep race start on 14 Sep). Campaign feeds with their own
        # window_hours are exempt. 0 = off, every other show unchanged.
        # Sep 30 2026 (network review): before the stale gate reads dates,
        # give every article that nothing trustworthy dated a real one.
        # Undated feed entries, Google News items (feed date = INDEX date),
        # web-search results and X-linked articles used to carry the run
        # clock; the sweep of 09-16..30 found a 2013 Teslarati page, a
        # 2021 Mashable story and a January-2025 Starlink deal aired as
        # today's news, every one behind an undated URL whose page carried
        # its real date. Bounded page opens (``date_probe_max``; 0 = off),
        # best-effort, never blocks a run. Metrics name their consumer:
        # scripts/review_snapshot.py + the ledger's freshness predictions.
        _probe_max = int(getattr(config, "date_probe_max", 40) or 0)
        if _probe_max and articles:
            try:
                from engine.article_dates import (
                    count_undated, probe_page_dates, summarize_date_sources)
                _probe = probe_page_dates(articles, max_probes=_probe_max)
                metrics.record("articles_date_probe_candidates", _probe["candidates"])
                metrics.record("articles_date_probed", _probe["probed"])
                metrics.record("articles_date_probe_dated", _probe["dated"])
                metrics.record("articles_undated_in_prompt", count_undated(articles))
                _src_mix = summarize_date_sources(articles)
                metrics.record("articles_date_source_untrusted", sum(
                    n for k, n in _src_mix.items()
                    if k not in ("feed", "url_path", "page")))
                # The prompt lists newest first; an article the probe just
                # dated must take its real place, and an undated one sits
                # last ("" sorts below every ISO string).
                articles.sort(key=lambda a: a.get("published_date", ""), reverse=True)
            except Exception as _dp_exc:  # noqa: BLE001 — never block a run
                logger.warning("Date probe failed (non-fatal): %s", _dp_exc)

        _stale_days = int(getattr(config, "stale_article_days", 0) or 0)
        if _stale_days and articles:
            try:
                from engine.article_text import drop_stale_articles
                _exempt = [
                    (getattr(src, "label", "") or "")
                    for src in (config.sources or [])
                    if int(getattr(src, "window_hours", 0) or 0) > 0
                ]
                articles, _stale = drop_stale_articles(
                    articles, max_age_days=_stale_days, exempt_sources=_exempt,
                )
                if _stale:
                    logger.info(
                        "Stale-article gate: dropped %d article(s) older than "
                        "%d days: %s", len(_stale), _stale_days,
                        "; ".join((a.get("title") or "")[:60] for a in _stale[:6]),
                    )
                # Consumer: the show review (a high count means the wider
                # press is re-surfacing old stories; zero is normal).
                metrics.record("articles_dropped_stale", len(_stale))
            except Exception as _st_exc:  # noqa: BLE001 — never block a run
                logger.warning("Stale-article gate failed (non-fatal): %s", _st_exc)

        # Oct 17 2026: sports betting lines never reach a local-news prompt
        # (Vancouver Ep025 aired a sportsbook's moneyline). Betting-page
        # TITLES are dropped at every fetch site by exclude_title_patterns_for;
        # this strips betting-line SENTENCES from whatever text is left, after
        # full-text enrichment, so every route (RSS, web, X, hook) is covered.
        if getattr(config, "exclude_betting_lines", False) is True and articles:
            try:
                from engine.utils import strip_betting_lines_from_articles
                _n_bet = strip_betting_lines_from_articles(articles)
                # Consumer: the show review (non-zero = a game preview carried
                # odds into the prompt and was cleaned).
                metrics.record("articles_betting_lines_removed", _n_bet)
            except Exception as _bet_exc:  # noqa: BLE001 — never block a run
                logger.warning("Betting-line strip failed (non-fatal): %s", _bet_exc)

        # Dec 28 2026 (flagship depth review): the notes follow their
        # articles. They are keyed by position in the list they were written
        # on, and since then the date probe re-sorted that list (it dated
        # 20-30 of 60 articles on nearly every episode from Nov 28 to Dec 27)
        # and the stale gate dropped articles from it. Read back by position,
        # "already covered, include it only if something is new, not the hook"
        # stood under stories no episode had told, and "same story as article
        # #7" pointed at another story, on every show that writes notes.
        if _recurrence_notes or _article_clusters:
            from engine.story_clusters import follow_clusters, notes_for
            from engine.story_recurrence import follow_notes
            _noted_at = sorted(set(_recurrence_notes) | set(_cluster_notes))
            _moved = [i for i in _noted_at if i >= len(articles)
                      or articles[i] is not _noted_articles[i]]
            _recurrence_notes = follow_notes(
                _recurrence_notes, _noted_articles, articles)
            _article_clusters = follow_clusters(
                _article_clusters, _noted_articles, articles)
            _cluster_notes = notes_for(_article_clusters, articles)
            if _moved:
                logger.info(
                    "Story notes: %d of %d articles carrying a note moved after "
                    "it was written (date probe, stale gate); each note is "
                    "printed under its own article", len(_moved), len(_noted_at))

        from engine.article_text import render_full_text_block
        from engine.article_text import speakable_source_name

        if getattr(config, "story_breadth", True):
            from engine.story_breadth import listing_tag as _breadth_tag
        else:
            def _breadth_tag(_art):
                return ""

        news_lines = []
        for i, art in enumerate(articles, 1):
            title = art.get("title", "Untitled")
            title = _DATELINE_TAIL.sub("", title).rstrip(" :—–-")
            desc = art.get("description", "")
            url = art.get("url", "")
            source = speakable_source_name(art.get("source_name", "Unknown"), url)
            pub = prompt_pub_date(art.get("published_date", ""))
            full_text_block = render_full_text_block(art)
            news_lines.append(
                f"{i}. **{title}** — {source}"
                + (" [preferred primary source]" if art.get("preferred_source") else "")
                + _breadth_tag(art)
                + (f" ({pub})" if pub else "")
                + (f"\n   (X post published {pub}: a day word in it — today,"
                   " tonight, tomorrow — is relative to that date, not to"
                   " this episode's)"
                   if pub and art.get("source_kind") == "x_post" else "")
                + f"\n   {desc}\n   URL: {url}"
                + (("\n" + full_text_block) if full_text_block else "")
                + ("\n" + _recurrence_notes[i - 1]
                   if (i - 1) in _recurrence_notes else "")
                + ("\n" + _cluster_notes[i - 1]
                   if (i - 1) in _cluster_notes else "")
            )
        news_section = "\n\n".join(news_lines)
        # Dec 28 2026: one fact line naming today's most-carried story and
        # where its entries (and their full text) sit in the listing above
        # ({lead_story_section}; "" on every show that does not opt in).
        _lead_block = ""
        if _lead_story is not None:
            try:
                from engine.lead_story import render_lead_story_block
                _lead_block = render_lead_story_block(
                    _lead_story, {id(a): i for i, a in enumerate(articles, 1)})
            except Exception as _lb_exc:  # noqa: BLE001 — never block a run
                logger.warning("Lead-story block failed (non-fatal): %s", _lb_exc)

        # Get content tracker summary for the LLM to avoid cross-episode repetition
        content_tracker_summary = content_tracker.get_summary_for_prompt()
        if content_tracker_summary:
            logger.info("Injecting content tracker summary into LLM prompt (%d chars)", len(content_tracker_summary))

        # Get recent deep dive topics for freshness enforcement
        recent_deep_dives = content_tracker.get_recent_deep_dive_topics(max_items=14)
        if recent_deep_dives:
            deep_dive_topics_text = "\n".join(f"- {t}" for t in recent_deep_dives)
            logger.info("Injecting %d recent deep dive topics into prompt", len(recent_deep_dives))
        else:
            deep_dive_topics_text = "(No previous deep dives — you have full freedom to choose any topic.)"

        # Campaign channel freshness (Aug 2026, offshore_north): newest post
        # per freshness_report-flagged feed, window-independent, so the
        # digest can say "the team's site was last updated on [date]"
        # instead of the banned "no news this week". "" for every show
        # without a flagged source — their prompts don't reference the
        # placeholder and the block never renders.
        _campaign_freshness = ""
        try:
            from engine.fetcher import collect_feed_freshness
            _campaign_freshness = collect_feed_freshness(config.sources)
        except Exception as _fresh_exc:  # noqa: BLE001 — never break a run
            logger.warning("Campaign freshness collection failed: %s", _fresh_exc)
        if _campaign_freshness:
            logger.info("Campaign channel freshness:\n%s", _campaign_freshness)
        else:
            _campaign_freshness = (
                "(no campaign channels are flagged for freshness reporting "
                "on this show)"
            )

        # Dec 8 2026 (translated shows review): Финансы Просто's digest opened
        # «**Дата:** December 07, 2026» — an English date on every Russian
        # blog post, RSS description and email. Its prompts read the date in
        # Russian; every other show's prompt input is unchanged.
        _prompt_date = (
            _russian_date_label(today) if args.show in _RUSSIAN_AUDIENCE_SHOWS
            else today_str)
        template_vars = {
            "today_str": _prompt_date,
            "date_human": _prompt_date,  # alias used by Omni View prompts
            "news_section": news_section,
            "sections_json": news_section,  # alias used by Omni View digest prompt
            "episode_num": episode_num,
            "recent_content_summary": content_tracker_summary,
            "recent_deep_dive_topics": deep_dive_topics_text,
            "campaign_freshness": _campaign_freshness,
            "lead_story_section": _lead_block,
        }
        # Topic-driven runs (narrative-mode shows + deep-dive episodes) feed a
        # single curated topic into the digest prompt instead of news articles.
        # Stage the topic vars here so the downstream digest prompt template can
        # resolve ``{topic_title}``, ``{topic_brief}``, and ``{topic_category}``.
        # (The actual queue pick + skip-when-empty happens further up — see the
        # narrative_mode / deep-dive branch around the fetch stage.)
        if _topic_driven:
            _topic = _active_topic or {}
            template_vars["topic_title"] = _topic.get("title", "")
            template_vars["topic_brief"] = _topic.get("brief", "")
            template_vars["topic_category"] = _topic.get("category", "")
            # Oct 9 2026: the sources the research step retrieved for a
            # narrative topic, in the same numbered shape as news_section
            # (full text included where fetch_full_text fetched it). The
            # fallback line keeps the prompt honest on a day the search
            # returned nothing.
            template_vars["research_sources"] = news_section if (
                narrative_topic and articles
            ) else (
                "(No research sources were retrieved for this topic. Write "
                "from the brief and well-established knowledge; name a source "
                "only where you are certain it exists, and keep the claims "
                "ledger to what you can source.)"
            )
            # Live current-state research for a time-sensitive deep dive (empty
            # for narrative shows or when research was unavailable). The deep-
            # dive brief prompt consumes {current_research}.
            template_vars["current_research"] = deep_dive_research_block or (
                "(No live research was retrieved for this episode. Do NOT invent "
                "current developments — rely on the brief, and explicitly flag any "
                "time-sensitive claim as needing verification.)"
            )
        # Slow news day context injection
        if slow_news_mode and selected_segs:
            from engine.slow_news import build_slow_news_prompt_context

            # Gather previous angle summaries for freshness enforcement
            previous_angles: dict = {}
            for seg in selected_segs:
                history = content_tracker.get_segment_history(seg["id"], limit=3)
                angles = [h["summary"] for h in history if h.get("summary")]
                if angles:
                    previous_angles[seg["id"]] = angles

            template_vars["slow_news_context"] = build_slow_news_prompt_context(
                articles, selected_segs, config, template_vars, previous_angles,
            )
        else:
            template_vars["slow_news_context"] = ""

        # Cross-show topic awareness from content lake (avoid redundancy across shows)
        # Oct 21 2026: the articles in today's list that a sibling show has
        # already told, matched to the lake's aired stories. This block had
        # never fired (the CI-rebuilt lake had no headlines) and asked for
        # "avoid redundancy"; it now asks for this show's angle instead.
        try:
            from engine.cross_show import render_block, sibling_matches
            _sib = sibling_matches(articles, args.show, today)
            template_vars["cross_show_context"] = render_block(_sib)
            metrics.record("cross_show_matches", len(_sib))
            if _sib:
                logger.info("Cross-show context: %d article(s) already told by a sibling show", len(_sib))
        except Exception as exc:  # noqa: BLE001 — context only, never blocks
            logger.warning("Cross-show context unavailable (non-fatal): %s", exc)
            template_vars["cross_show_context"] = (
                "(Cross-network context unavailable today.)"
            )

        # Merge extra context from hooks (e.g. price, change_str, x_posts_section)
        template_vars.update(extra_context)
        # Nov 24 2026: the flagship digest prompts carry
        # {market_move_section}; a failed hook or a resumed run must still
        # render it (as nothing).
        template_vars.setdefault("market_move_section", "")

        # Phase 3 recursive memory: the digest/podcast prompts for memory-enabled
        # shows reference {narrative_memory_section}, supplied by the show's
        # pre_fetch hook. Default it to empty so a hook-load failure (or a show
        # without memory) can never KeyError in prompt substitution.
        template_vars.setdefault("narrative_memory_section", "")
        template_vars.setdefault("deep_dive_leads", deep_dive_leads_block if "deep_dive_leads_block" in locals() else "")
        # Offshore North (Sep 19 2026): the computed CAMPAIGN STATUS block
        # from shows/hooks/offshore_north.py. Same defaulting contract.
        template_vars.setdefault("campaign_status", "")
        # Oct 30 2026: Offshore North's dated list of aired explainers.
        template_vars.setdefault("recent_plain_sailing", "")
        # Nov 8 2026: Offshore North's dated list of past leads.
        template_vars.setdefault("recent_leads", "")
        # Generic per-show hook block (Sep 2026 new shows): sibling-coverage
        # notes, the MAG 7 tape, a curriculum spotlight. Empty when the
        # show's hook does not supply it or fails.
        template_vars.setdefault("hook_context", "")
        # Привет, Русский! vocabulary memory (June 2026): the prompts
        # reference {vocab_review_section}, supplied by the show's hook.
        # Same defaulting contract as above.
        template_vars.setdefault("vocab_review_section", "")
        # SpaceX Daily (June 2026): prompts reference the SPCX market quote
        # block and the Episode-1 IPO debut brief, supplied by the show's
        # hook. Same defaulting contract — a hook failure degrades to an
        # episode without the quote/debut framing, never a KeyError.
        template_vars.setdefault("spcx_market_block", "")
        template_vars.setdefault("ipo_debut_section", "")
        # SpaceX engineering-anchor rotation (Aug 15 2026) — hook-supplied;
        # a hook failure degrades to the historical default phrase, never
        # a KeyError.
        template_vars.setdefault("engineering_anchor",
                                 "from an engineering standpoint")
        # Tone hint (Tesla + SpaceX prompts reference it; supplied by their
        # hooks from the day's stock tape). Neutral default on hook failure.
        template_vars.setdefault("tone_hint", "steady day — natural and conversational")
        # Modern Investing one-off methodology correction (Aug 2026) —
        # hook-supplied and self-retiring. Empty default so a hook failure
        # degrades to an episode without the correction, never a KeyError.
        template_vars.setdefault("methodology_disclosure", "")

        # 7. Generate digest
        #
        # Weekly-summary segment (July 2026). Sunday used to short-circuit into
        # a FULL weekly-recap episode (news fetch + daily digest skipped). That
        # mode is retired: Sunday is now a NORMAL daily episode that simply
        # includes ONE short "week in review" segment. So the daily digest
        # always generates below; the compact segment is synthesised from the
        # content lake and appended to the podcast-only copy of the digest
        # further down (after clean-up), never to the published digest.
        include_weekly_summary = _resolve_weekly_summary(
            getattr(config, "weekly_summary_segment", False),
            today,
            is_deep_dive,
        )
        from engine.generator import generate_digest, LLMRefusalError, _MODEL_UNAVAILABLE_ERRORS

        # Combined generation (Sep 12 2026 simplification): render the
        # podcast prompt NOW, with the digest and hook as PART-1
        # references, so generate_digest can ask for the digest and the
        # script in one response. The podcast template variables are the
        # same ones run_generation_phase builds for the two-pass path
        # (engine.pipeline.build_podcast_template_vars). The Sunday
        # week-in-review segment (landmine #19) is data-side and rides
        # along in the PART-2 digest reference; it is still appended to
        # the podcast-only digest copy below for the fallback path.
        template_vars.pop("_combined_podcast_prompt", None)
        try:
            from engine.generator import (
                COMBINED_DIGEST_PLACEHOLDER, COMBINED_HOOK_PLACEHOLDER,
                combined_generation_enabled, load_prompt as _load_prompt,
            )
            if combined_generation_enabled(config, template_vars) and not is_deep_dive:
                from engine.pipeline import build_podcast_template_vars
                _pv = build_podcast_template_vars(
                    config,
                    episode_num=episode_num,
                    today_str=today_str,
                    effective_hook=COMBINED_HOOK_PLACEHOLDER,
                    extra_context=extra_context,
                    args=args,
                    template_vars=template_vars,
                )
                _pv.pop("_pod_vars", None)
                _pv["hook"] = COMBINED_HOOK_PLACEHOLDER
                _pv_digest = COMBINED_DIGEST_PLACEHOLDER
                if include_weekly_summary:
                    try:
                        from engine.weekly_recap import build_weekly_summary_segment as _bwss
                        _pre_segment = _bwss(config.slug, config.name, today)
                    except Exception as _seg_exc:  # noqa: BLE001
                        logger.warning("Weekly-summary segment build failed (combined "
                                       "prompt ships without it): %s", _seg_exc)
                        _pre_segment = None
                    if _pre_segment:
                        _pv_digest = _pv_digest + "\n\n" + _pre_segment
                _pv["digest"] = _pv_digest
                template_vars["_combined_podcast_prompt"] = _load_prompt(
                    config.llm.podcast_prompt_file, _pv,
                )
                logger.info("Combined generation: podcast prompt rendered for PART 2")
        except Exception as _comb_exc:  # noqa: BLE001 — combined mode must never cost an episode
            logger.warning("Combined-generation prompt build failed (two-pass path "
                           "runs instead): %s", _comb_exc)
            template_vars.pop("_combined_podcast_prompt", None)

        logger.info("Generating digest ...")
        try:
            with metrics.stage("generate_digest"):
                x_thread = generate_digest(template_vars, config, tracker=tracker)
            # Nov 3 2026: the expansion retry's outcome is recorded (it had
            # fired on every flagship episode of the week, logged and costed,
            # with nothing reading whether it fired or what it changed).
            try:
                from engine.generator import last_digest_expansion
                _exp = last_digest_expansion()
                if _exp:
                    metrics.record("digest_expansion_fired", bool(_exp.get("fired")))
                    metrics.record("digest_expansion_attempts", int(_exp.get("attempts") or 0))
                    metrics.record("digest_expansion_words_before", int(_exp.get("words_before") or 0))
                    if _exp.get("words_after") is not None:
                        metrics.record("digest_expansion_words_after", int(_exp["words_after"]))
                    metrics.record("digest_expansion_floor", int(_exp.get("floor") or 0))
                    # Nov 3 2026 (digest fact floor): on a show with
                    # llm.min_digest_facts the retry fires and is judged on
                    # facts; the digest-fact-floor-2026-11-03 readout reads
                    # these beside digest_fact_free_pct from metrics_ep*.json.
                    if _exp.get("floor_facts") is not None:
                        metrics.record("digest_expansion_floor_facts", int(_exp["floor_facts"]))
                        metrics.record("digest_expansion_facts_before", int(_exp.get("facts_before") or 0))
                        if _exp.get("facts_after") is not None:
                            metrics.record("digest_expansion_facts_after", int(_exp["facts_after"]))
            except Exception as _exp_exc:  # noqa: BLE001 — a metric never breaks a run
                logger.debug("digest expansion metric skipped: %s", _exp_exc)
        except LLMRefusalError as e:
            logger.error("PIPELINE ABORTED: %s", e)
            logger.error(
                "The LLM refused to generate content. This typically means the news "
                "sources had insufficient relevant content. Check source feeds and "
                "consider re-running later."
            )
            save_usage(tracker, digests_dir)
            sys.exit(1)
        except _MODEL_UNAVAILABLE_ERRORS as e:
            # Dec 15 2026: Fascinating Frontiers Ep284 died here on xAI's
            # "Service temporarily unavailable" after its retries, as a
            # FAILED run. A failure gets no same-morning retry, so the
            # episode waited six hours for the Daily Audit's recovery
            # dispatch and missed Nerra Daily. An upstream outage is chance,
            # not content: it skips with a retryable reason and
            # engine.skip_retry dispatches one more run at once.
            logger.error("Digest generation failed upstream (%s: %s)",
                         type(e).__name__, e)
            save_usage(tracker, digests_dir)
            _skip_episode(
                "llm_unavailable",
                f"Digest generation failed upstream: {type(e).__name__}: {e}",
            )

        # Story-recurrence outcome metric (Aug 2026): how many of the
        # SHIPPED digest's stories match the recent-coverage window. THE
        # scoreable number for the recurrence lever — computed against
        # the pre-record index (excludes today, so the digest never
        # matches itself; the FF Ep128 lesson). Reviews score this
        # against the Fort Bend baseline (same story 5 of 10 episodes).
        if _recurrence_index is not None:
            try:
                from engine.story_recurrence import recurrence_in_digest
                metrics.record(
                    "story_recurrence_in_digest",
                    recurrence_in_digest(x_thread, _recurrence_index))
            except Exception as _rec_exc:  # noqa: BLE001
                logger.warning("Story recurrence metric failed "
                               "(non-fatal): %s", _rec_exc)
        _retold_clusters: list = []
        if _article_clusters:
            try:
                from engine.story_clusters import retold_clusters as _retold_of
                _retold_clusters = _retold_of(x_thread, articles, _article_clusters)
                _retold = len(_retold_clusters)
                metrics.record("story_clusters_retold_in_digest", _retold)
                if _retold:
                    logger.warning(
                        "Story clusters: %d of %d same-story cluster(s) still "
                        "surfaced as more than one digest item",
                        _retold, len(_article_clusters))
            except Exception as _cl_exc:  # noqa: BLE001
                logger.warning("Story cluster metric failed (non-fatal): %s", _cl_exc)

        # Record the FIRST DRAFT in the cross-episode tracker: its sections
        # (the slow-news bookkeeping below reads today's record) and the
        # articles the prompt listed. What AIRED is recorded once the final
        # digest is on disk (Oct 21 2026 — the draft's stories and the
        # whole prompt list used to be recorded as covered).
        if section_patterns:
            content_tracker.record_episode(
                x_thread, section_patterns,
                record_aired=False,
                source_articles=[a for a in articles if a.get("url")],
            )
            content_tracker.save()

        # Record slow-news segment metadata for cooldown tracking & freshness
        if slow_news_mode and selected_segs:
            import datetime as _dt
            today_iso = _dt.date.today().isoformat()
            for ep in content_tracker.data.get("episodes", []):
                if ep.get("date") == today_iso:
                    ep["slow_news"] = True
                    ep["slow_news_segments"] = [s["id"] for s in selected_segs]
                    ep["slow_news_segment_summaries"] = _extract_segment_summaries(
                        x_thread, selected_segs,
                    )
                    break
            content_tracker.save()
            logger.info(
                "Recorded slow-news segments: %s",
                [s["id"] for s in selected_segs],
            )

        # 7b. Post-generation digest validation — catch structure issues before TTS.
        #      If critical sections are missing, retry digest generation once with an
        #      explicit instruction to include them.
        #
        # Sunday runs are now normal daily digests (the weekly-summary segment
        # is a small podcast-only appendix added later), so the daily-format
        # validator runs on them just like any weekday.
        from engine.validation import validate_digest as _validate_digest, SHOW_VALIDATION_CONFIGS
        _val_factory = SHOW_VALIDATION_CONFIGS.get(config.slug)
        _exact_dups: list = []  # Populated by validate_digest for 100% cross-episode matches
        _empty_section_issues: list = []  # Mandatory sections that came back empty (0 items)
        # Deep-dive digests have a different shape than the show's normal news
        # format, so the daily-format validator (and the structural-integrity
        # gate below) would false-positive on them — skip both for deep dives.
        # 7b. Cross-section duplicate strip (Sep 5 2026 network delivery
        #     review). The prompts' "ZERO STORY OVERLAP" rule does not hold
        #     (Tesla Ep592: all five X Takeover items re-told Top 12 items),
        #     and the script stage writes the digest out nearly verbatim, so
        #     a digest duplicate is an audio duplicate. Data-side, before the
        #     validator sees the text; re-applied after any regeneration.
        if not is_deep_dive:
            x_thread = _dedupe_digest_sections(x_thread, config, metrics)
            x_thread = _promote_hook_item(x_thread, config, metrics)
            _lint_digest_placeholders(x_thread, config, metrics)

        if _val_factory and not is_deep_dive:
            _val_config = _val_factory()
            # CRITICAL: exclude today's record. record_episode runs above, so
            # without this every headline matches itself at 100% and is flagged
            # as a BLOCKING cross-episode repeat (FF Ep128 2026-07-11).
            _recent = content_tracker.get_recent_headlines(days=7, exclude_today=True)
            _val_passed, _val_issues, _exact_dups = _validate_digest(
                x_thread, _val_config,
                section_patterns=section_patterns,
                recent_headlines=_recent,
            )
            # Near-verbatim within-episode duplicates (>= 80%): strip the later
            # occurrence from the digest and continue rather than aborting the
            # entire episode.  A single repeated story is not worth killing an
            # otherwise good episode — especially when X posts added fresh content.
            _critical_dup_issues = []
            for _issue in _val_issues:
                if "Duplicate within" not in _issue:
                    continue
                _m = re.search(r"similarity\s+(\d+)%", _issue)
                if _m and int(_m.group(1)) >= 80:
                    _critical_dup_issues.append(_issue)
            if _critical_dup_issues:
                logger.warning(
                    "Digest has %d near-verbatim (>=80%%) intra-episode duplicate(s) — "
                    "stripping duplicates and continuing: %s",
                    len(_critical_dup_issues), "; ".join(_critical_dup_issues),
                )
                from engine.generator import _strip_duplicate_stories
                x_thread = _strip_duplicate_stories(
                    x_thread, threshold=0.75, show_name=config.name,
                )
            if not _val_passed:
                # Check for critical missing sections (non-optional)
                _missing = [
                    i for i in _val_issues
                    if "missing from digest" in i.lower()
                ]
                if _missing:
                    logger.warning(
                        "Digest missing %d critical section(s): %s — retrying once ...",
                        len(_missing), "; ".join(_missing),
                    )
                    _section_names = [
                        m.split("'")[1] for m in _missing if "'" in m
                    ]
                    _section_list = ", ".join(_section_names)
                    _retry_suffix = (
                        f"\n\nCRITICAL: Your previous attempt was rejected because "
                        f"it was missing these required sections: {_section_list}. "
                        f"You MUST include ALL sections from the formatting template "
                        f"above. If source material is limited, use the available "
                        f"articles to write those sections with extra depth rather "
                        f"than omitting them. Do NOT skip any section."
                    )
                    try:
                        with metrics.stage("generate_digest_retry"):
                            x_thread_retry = generate_digest(
                                template_vars, config, tracker=tracker,
                                prompt_suffix=_retry_suffix,
                            )
                        # Re-validate
                        _val2_passed, _val2_issues, _exact_dups2 = _validate_digest(
                            x_thread_retry, _val_config,
                            section_patterns=section_patterns,
                            recent_headlines=_recent,
                        )
                        _missing2 = [
                            i for i in _val2_issues
                            if "missing from digest" in i.lower()
                        ]
                        # If the original is very short (likely garbage from a
                        # failed refusal recovery), prefer any substantially
                        # longer retry regardless of section comparison.
                        _orig_is_garbage = len(x_thread) < 2000 and len(x_thread_retry) > len(x_thread) * 3
                        if _orig_is_garbage:
                            logger.info(
                                "Original digest looks like garbage (%d chars) — "
                                "preferring much longer retry (%d chars)",
                                len(x_thread), len(x_thread_retry),
                            )
                            x_thread = x_thread_retry
                            _exact_dups = _exact_dups2
                        elif len(_missing2) < len(_missing):
                            logger.info(
                                "Digest retry improved: %d → %d missing sections",
                                len(_missing), len(_missing2),
                            )
                            x_thread = x_thread_retry
                            _exact_dups = _exact_dups2
                        elif len(x_thread_retry) > len(x_thread):
                            # Same missing sections but retry is longer — prefer
                            # the longer output (less likely to be garbage).
                            logger.info(
                                "Digest retry same sections but longer (%d → %d chars) — using retry",
                                len(x_thread), len(x_thread_retry),
                            )
                            x_thread = x_thread_retry
                            _exact_dups = _exact_dups2
                        else:
                            logger.warning("Digest retry did not improve — keeping original")
                    except LLMRefusalError:
                        # LLM refusal is a permanent failure — don't mask it
                        logger.error("Digest retry refused by LLM — aborting episode")
                        raise
                    except Exception as exc:
                        logger.warning("Digest retry failed: %s — keeping original", exc)
                else:
                    # Check for item-count shortfalls (e.g. "Top News has 3 items, minimum is 5").
                    # These can be genuine content gaps OR formatting mismatches (the LLM
                    # wrote the content but didn't use bold markers for items).  If the
                    # digest is long enough to be real content, treat as a warning rather
                    # than killing the episode.
                    _item_count_issues = [
                        i for i in _val_issues
                        if "has only" in i.lower() or "below minimum" in i.lower()
                           or ("item" in i.lower() and "minimum" in i.lower())
                    ]
                    # A mandatory section that came back with ZERO items is a
                    # structural defect (vs. a soft "8 of 10" shortfall): it
                    # guts the downstream podcast even when the digest is long.
                    # Captured here and acted on by the structural-integrity
                    # gate below (7d).
                    _empty_section_issues = _empty_mandatory_section_issues(
                        _item_count_issues
                    )
                    if _item_count_issues:
                        _digest_char_count = len(x_thread.strip())
                        if _digest_char_count < 1500:
                            # Genuinely thin digest — not enough content
                            logger.error(
                                "Digest has %d item-count shortfall(s) and is short "
                                "(%d chars) — episode too thin to publish: %s",
                                len(_item_count_issues), _digest_char_count,
                                "; ".join(_item_count_issues),
                            )
                            _skip_episode(
                                "thin_episode",
                                f"Digest has {len(_item_count_issues)} item-count shortfall(s) "
                                f"and is short ({_digest_char_count} chars).",
                            )
                        else:
                            # Long enough to be real content — likely a formatting
                            # mismatch rather than missing content.
                            logger.warning(
                                "Digest has %d item-count shortfall(s) but is %d chars "
                                "(likely formatting mismatch, not missing content): %s",
                                len(_item_count_issues), _digest_char_count,
                                "; ".join(_item_count_issues),
                            )

                    # Check for excessive cross-episode repeats — a few follow-ups
                    # are normal, but 3+ identical headlines means the LLM ignored
                    # the content tracker.
                    _repeat_issues = [
                        i for i in _val_issues
                        if "cross-episode repeat" in i.lower()
                    ]
                    metrics.record("cross_episode_repeats", len(_repeat_issues))
                    _repeat_threshold = getattr(config.slow_news, "repeat_trigger_threshold", 3) or 3
                    # Spec v2 follow-up after Tesla Ep459: a daily news show
                    # legitimately revisits 3-6 ongoing stories per day
                    # (Tesla earnings cadence, FSD lawsuit, Cybertruck
                    # production updates) without that meaning "the LLM
                    # ignored the content tracker." Today's run had 6
                    # cross-episode repeats out of 22 articles (27%) — far
                    # under "the digest is mostly recycled" — but the
                    # absolute threshold of 3 still triggered slow-news
                    # fallback, burning ~5 minutes regenerating from
                    # evergreen segments instead of just shipping the
                    # surviving 16 fresh stories. Add a ratio gate: only
                    # fall back when repeats are BOTH above the absolute
                    # threshold AND >=40% of the digest. This lets healthy
                    # news cycles ship; protects against actual tracker-
                    # ignoring runs.
                    total_digest_items = max(1, len(articles))
                    repeat_ratio = len(_repeat_issues) / total_digest_items
                    metrics.record("cross_episode_repeat_ratio", round(repeat_ratio, 3))
                    # Ratio gate raised from 0.40 → 0.55 in the May 2026
                    # content audit. TST/FF/PT were tripping slow-news
                    # mode on 60-87% of episodes despite shipping plenty
                    # of unique stories — the previous gate ate cycles
                    # where, say, 10 of 22 articles overlapped with a
                    # week of Tesla-FSD coverage. 0.55 lets healthy news
                    # cycles ship and only falls back when the digest is
                    # genuinely majority-recycled. Per-show override via
                    # ``slow_news.repeat_trigger_ratio`` for shows that
                    # want to keep tighter constraints.
                    _repeat_ratio_threshold = float(
                        getattr(config.slow_news, "repeat_trigger_ratio", 0.55) or 0.55
                    )
                    if (
                        len(_repeat_issues) >= _repeat_threshold
                        and repeat_ratio >= _repeat_ratio_threshold
                    ):
                        # If slow news mode is available, fall back to it instead
                        # of skipping entirely — the repeat articles are stale but
                        # evergreen segments can fill the episode.
                        if not slow_news_mode and config.slow_news.enabled:
                            from engine.slow_news import (
                                load_segment_library, select_segments,
                                build_slow_news_prompt_context,
                            )
                            logger.warning(
                                "Digest has %d cross-episode repeat(s) — falling back "
                                "to slow news mode with evergreen segments",
                                len(_repeat_issues),
                            )
                            library = load_segment_library(config.slow_news.library_file)
                            recent_seg_ids = content_tracker.get_recent_segment_ids(
                                days=config.slow_news.cooldown_days,
                            )
                            selected_segs = select_segments(
                                library,
                                recent_seg_ids,
                                max_segments=config.slow_news.max_segments,
                                mode=config.slow_news.selection_mode,
                            )
                            slow_news_mode = True
                            metrics.record("slow_news_mode", True)
                            metrics.record("slow_news_trigger", "stale_repeats")

                            # Gather previous angle summaries for freshness
                            previous_angles: dict = {}
                            for seg in selected_segs:
                                history = content_tracker.get_segment_history(seg["id"], limit=3)
                                angles = [h["summary"] for h in history if h.get("summary")]
                                if angles:
                                    previous_angles[seg["id"]] = angles

                            template_vars["slow_news_context"] = build_slow_news_prompt_context(
                                articles, selected_segs, config, template_vars, previous_angles,
                            )

                            # Re-generate digest with slow news context
                            logger.info("Re-generating digest with slow news context ...")
                            try:
                                with metrics.stage("generate_digest_slow_news"):
                                    x_thread = generate_digest(
                                        template_vars, config, tracker=tracker,
                                    )
                            except LLMRefusalError as e:
                                logger.error("Slow news fallback digest refused: %s", e)
                                _skip_episode(
                                    "llm_refusal",
                                    f"Slow news fallback digest refused by LLM: {e}",
                                )
                            except Exception as e:
                                logger.error("Slow news fallback digest failed: %s", e)
                                sys.exit(1)

                            # Extract hook from the regenerated digest
                            hook = _extract_hook(x_thread)
                            if not hook:
                                hook = f"Episode {episode_num}"
                            logger.info("Slow news fallback hook: %s", hook)

                            # Re-record episode content
                            if section_patterns:
                                content_tracker.record_episode(
                                    x_thread, section_patterns,
                                    record_aired=False,
                                    source_articles=[a for a in articles if a.get("url")],
                                )
                                content_tracker.save()
                        else:
                            logger.error(
                                "Digest has %d cross-episode repeat(s) — too many recycled "
                                "stories to publish.",
                                len(_repeat_issues),
                            )
                            _skip_episode(
                                "cross_episode_repeats",
                                f"Digest has {len(_repeat_issues)} cross-episode repeat(s) — "
                                "too many recycled stories.",
                            )

                    logger.warning(
                        "Digest validation found %d issue(s) — continuing (non-blocking)",
                        len(_val_issues),
                    )
        else:
            logger.debug("No validation config for show '%s' — skipping digest validation", config.slug)

        # 7c. Minimum digest length gate — catch LLM garbage (e.g. 319-char responses)
        #     before the pipeline spends TTS credits and publishes a bad episode.
        #     A normal digest is 3000-10000+ chars.  Below 800 chars the LLM clearly
        #     failed to produce a usable episode.
        _MIN_DIGEST_CHARS = 800
        _digest_len = len(x_thread.strip())
        if _digest_len < _MIN_DIGEST_CHARS:
            # Try slow news fallback — the LLM may do better with structured
            # evergreen prompts than with the regular digest template.
            if not slow_news_mode and config.slow_news.enabled:
                logger.warning(
                    "Digest is too short (%d chars, minimum %d) — attempting slow "
                    "news fallback with evergreen segments ...",
                    _digest_len, _MIN_DIGEST_CHARS,
                )
                from engine.slow_news import (
                    load_segment_library, select_segments,
                    build_slow_news_prompt_context,
                )
                try:
                    library = load_segment_library(config.slow_news.library_file)
                    recent_seg_ids = content_tracker.get_recent_segment_ids(
                        days=config.slow_news.cooldown_days,
                    )
                    selected_segs = select_segments(
                        library, recent_seg_ids,
                        max_segments=config.slow_news.max_segments,
                        mode=config.slow_news.selection_mode,
                    )
                    previous_angles: dict = {}
                    for seg in selected_segs:
                        previous_angles[seg["id"]] = content_tracker.get_segment_history(
                            seg["id"], limit=3,
                        )
                    slow_ctx = build_slow_news_prompt_context(
                        articles, selected_segs, config, template_vars, previous_angles,
                    )
                    template_vars["slow_news_context"] = slow_ctx
                    slow_news_mode = True

                    with metrics.stage("generate_digest_llm_fallback"):
                        x_thread = generate_digest(template_vars, config, tracker=tracker)

                    _digest_len = len(x_thread.strip())
                    if _digest_len >= _MIN_DIGEST_CHARS:
                        logger.info(
                            "Slow news fallback produced usable digest (%d chars)",
                            _digest_len,
                        )
                    else:
                        logger.error(
                            "Slow news fallback still too short (%d chars) — aborting",
                            _digest_len,
                        )
                        save_usage(tracker, digests_dir)
                        sys.exit(1)
                except Exception as exc:
                    logger.error(
                        "Slow news fallback failed: %s — aborting", exc,
                    )
                    save_usage(tracker, digests_dir)
                    sys.exit(1)
            else:
                logger.error(
                    "Digest is too short (%d chars, minimum %d) — LLM returned "
                    "garbage. Aborting episode.",
                    _digest_len, _MIN_DIGEST_CHARS,
                )
                save_usage(tracker, digests_dir)
                sys.exit(1)

        # 7d. Structural-integrity gate — a digest can clear the char floor
        #     above yet still be broken in ways that gut the downstream
        #     podcast: a missing **HOOK:** line and/or a mandatory section
        #     that came back empty. Tesla Ep493 (2026-05-30) shipped a
        #     12.7k-char digest with no HOOK and an empty "First Principles"
        #     section; the podcast stage then dropped the whole main-news
        #     body and the episode was skipped as too thin. One targeted
        #     regeneration with a corrective suffix here — before we spend
        #     the podcast LLM call — gives the episode a structurally sound
        #     digest to expand. Gated on a daily-format validation config
        #     (narrative shows have their own fixed shape and may legitimately
        #     have no HOOK label). Deep dives are skipped too — their digest
        #     shape isn't the daily news format.
        # Sep 22 2026: a HOOK over the spoken ceiling is a structural
        # defect too (engine.titles.SPOKEN_HOOK_MAX_CHARS — the line is the
        # episode's first spoken sentence). It is a gate, never a clip:
        # the one-shot regeneration is spent and the retry is used only
        # when its hook fits. Runs for every daily show, validation
        # config or not (SpaceX has none).
        from engine.titles import SPOKEN_HOOK_MAX_CHARS as _HOOK_MAX
        _hook_now = _extract_hook(x_thread) or ""
        _hook_too_long = len(_hook_now) > _HOOK_MAX
        if _hook_too_long:
            metrics.record("digest_hook_over_length", len(_hook_now))
            # Dec 28 2026 (flagship depth review, engine/hook_fit.py): sending
            # the whole digest back for this one line cost a SpaceX rehearsal
            # its six-outlet lead. On a lead-story show the line alone is
            # written again first; only when that gives no usable line is
            # the digest sent back, as on every other show.
            if _lead_tokens is not None and not is_deep_dive:
                x_thread, _hook_now = _shorten_hook(
                    x_thread, _hook_now, metrics, tracker=tracker)
                _hook_too_long = len(_hook_now) > _HOOK_MAX
        # Oct 13 2026: the hook led with a story the show had already told
        # on three recent days (Tesla Ep632 — Solar Roof, an August event,
        # hook + essay for a third of the episode) with the ALREADY-COVERED
        # note under the article saying "do not make it the hook again".
        # An instruction the model breaks is enforced in code: a hook that
        # matches the recurrence window on two or more prior days is a
        # structural defect and spends the one-shot regeneration. Replayed
        # on Tesla's last 16 hooks: fires once (10-12); a story covered once
        # before (10-04/05/06) is a legitimate update and passes.
        _hook_recurrence = None
        _hr_hook = ""
        if _recurrence_index is not None and not is_deep_dive:
            try:
                from engine.digest_lint import hook_line as _hook_line_of
                _hr_hook = _hook_line_of(x_thread or "") or ""
                _hr_match = _recurrence_index.hook_match(_hr_hook) if _hr_hook else None
                if _hr_match and int(_hr_match.get("times", 1)) >= HOOK_RECURRENCE_MIN_DAYS:
                    _hook_recurrence = _hr_match
                # Dec 28 2026 (flagship depth review): a story several outlets
                # report TODAY is a development, and the running-story note
                # under its articles already told the model it may lead. The
                # gate sent it back anyway on SpaceX Dec 21-23 — the scrub, the
                # first V3 booster catch, the first double catch — and the
                # episodes led on a Crew Dragon port move. On a show with
                # lead-story marking, a hook whose story LIVE_MIN_OUTLETS
                # outlets carry in today's listing is exempt; a retold story
                # nobody reports today is still sent back.
                if _hook_recurrence and _lead_tokens is not None:
                    from engine.lead_story import hook_outlets_today
                    from engine.story_recurrence import LIVE_MIN_OUTLETS
                    _hr_live = hook_outlets_today(_hr_hook, articles, _lead_tokens)
                    metrics.record("hook_recurrence_live_outlets", _hr_live)
                    if _hr_live >= LIVE_MIN_OUTLETS:
                        logger.info(
                            "Hook recurrence: %d outlets carry the hook's story "
                            "today — a development, not a retelling; the gate "
                            "stands down", _hr_live)
                        _hook_recurrence = None
                metrics.record("hook_recurrence_days",
                               int(_hr_match.get("times", 0)) if _hr_match else 0)
            except Exception as _hr_exc:  # noqa: BLE001 — never block a run
                logger.warning("Hook recurrence check failed (non-fatal): %s", _hr_exc)
        # Dec 28 2026: on such a show the opening line alone moves to another
        # of the day's stories (engine/hook_fit.py, ``other_opening``). Drawing
        # the whole digest again for it was SpaceX's commonest retry (15 of 31
        # days), and what came back was shorter on 8 of the 12 it shipped.
        if _hook_recurrence and _lead_tokens is not None:
            x_thread, _other_hook = _open_on_another_story(
                x_thread, _hr_hook, _hook_recurrence, _recurrence_index, articles,
                _lead_story, _lead_tokens, metrics, show_name=config.name,
                episode_date=today, tracker=tracker)
            if _other_hook:
                _hook_now, _hook_too_long, _hook_recurrence = _other_hook, False, None
        # Digest lints (Sep 23 2026, engine/digest_lint.py): the per-show
        # structural checks the launch-cohort review asked for — WYNTK opens
        # on the hook's story, a lead is never sourced only to X, a desk's
        # Progress Watch is a result or an explicit none, and so on. A
        # finding rides this same one-shot regeneration; metrics record
        # every lint whether or not it fired.
        _lint_findings: list = []
        _lint_names = list(getattr(config, "digest_lints", []) or [])
        _lint_ctx: dict = {"articles": articles}
        # Dec 8 2026 (readout of content-followups-2026-10-17): the lint
        # record of the digest that SHIPS. The post-retry lint used to be the
        # last thing recorded even when the retry was REJECTED, so the
        # per-lint counters and ``digest_lints_fired_after_retry`` described
        # a digest nobody published (MIT Ep217/241/253 read "hook_supported
        # still fired" while the original that shipped passed it).
        _shipped_lints = None  # (lint names, lint metrics) or None
        if _lint_names and not is_deep_dive:
            from engine.digest_lint import run_digest_lints
            _lint_ctx = _digest_lint_context(
                config, articles, locals().get("template_vars") or {}, episode_num)
            x_thread = _restore_item_sources(x_thread, articles, _lint_names, metrics)
            _lint_findings, _lint_metrics = run_digest_lints(
                x_thread, _lint_names, context=_lint_ctx)
            for _lk, _lv in _lint_metrics.items():
                metrics.record(_lk, _lv)
            metrics.record("digest_lints_fired", [f.lint for f in _lint_findings])
            _shipped_lints = ([f.lint for f in _lint_findings], dict(_lint_metrics))
        if _hook_recurrence:
            # Rides the lint findings so the corrective regeneration names it
            # like any other structural defect.
            from engine.digest_lint import LintFinding as _LintFinding
            _lint_findings = list(_lint_findings) + [_LintFinding(
                "hook_recurrence",
                f"the **HOOK:** leads with a story this show already told on "
                f"{_hook_recurrence['times']} recent days (most recently "
                f"{_hook_recurrence['date']}: “{_hook_recurrence['headline'][:60]}”) "
                f"— lead with today's NEW development; that story is at most a "
                f"one-clause update later in the digest",
                {},
            )]
        # Oct 17 2026 (readout of story-clusters-2026-10-01): a same-story
        # cluster the digest still told as several items is a structural
        # defect on the shows that opt in (Tesla retold one on 12 of its
        # first 14 post-merge episodes — the inline annotation is read
        # past). It rides the one-shot regeneration like the hook
        # recurrence; the retry is kept only if it retells no more.
        _cluster_regen = bool(
            _retold_clusters and getattr(config, "story_clusters_regen", False)
            and not is_deep_dive)
        if _cluster_regen:
            from engine.digest_lint import LintFinding as _LintFinding
            from engine.story_clusters import retold_cluster_note
            _lint_findings = list(_lint_findings) + [_LintFinding(
                "story_cluster_retold", retold_cluster_note(_retold_clusters), {})]
        if (_val_factory or _hook_too_long or _lint_findings) and not is_deep_dive:
            _struct_defects: list = []
            _mended = _mended_later(x_thread, config, _lead_story, _lead_tokens)
            for _lf in _lint_findings:
                if _lf.lint not in _mended:
                    _struct_defects.append(_lf.note)
            if not _hook_now:
                _struct_defects.append("the **HOOK:** line is missing")
            elif _hook_too_long:
                _struct_defects.append(
                    f"the **HOOK:** line is {len(_hook_now)} characters, "
                    f"over the {_HOOK_MAX} spoken ceiling"
                )
            if _empty_section_issues:
                _struct_defects.append(
                    "these mandatory sections came back empty: "
                    + "; ".join(_empty_section_issues)
                )
            if _struct_defects:
                logger.warning(
                    "Digest is structurally broken (%s) — regenerating once "
                    "before the podcast stage ...",
                    "; ".join(_struct_defects),
                )
                metrics.record("digest_structural_regen", True)
                # Oct 9 2026: the REASON used to live only in this log line
                # (37% of episodes regenerated, nothing said why). The
                # dashboard and the review snapshot read this list.
                metrics.record("digest_structural_regen_reasons", list(_struct_defects))
                if _lead_story is not None and _lead_tokens is not None:
                    try:
                        from engine.lead_story import measure_lead_item
                        _first_lead = measure_lead_item(x_thread, _lead_story, _lead_tokens)
                        metrics.record("lead_told_at_first_digest",
                                       _first_lead.get("lead_told_at", 0))
                        logger.info(
                            "Lead item (first digest): the most-carried story is "
                            "told at item %s; item 1 cites %d outlet(s) in %d words",
                            _first_lead.get("lead_told_at") or "none",
                            _first_lead.get("lead_item_outlets_cited", 0),
                            _first_lead.get("lead_item_words", 0))
                    except Exception as _fl_exc:  # noqa: BLE001 — log only
                        logger.debug("First-digest lead reading skipped: %s", _fl_exc)
                # The corrective instruction is GENERIC — it used to name
                # Tesla's specific sections ("Top 12 News Items, Tesla X
                # Takeover…"), which were nonsensical for the other 12 shows
                # that hit this gate (Финансы Просто regenerated every episode
                # against Tesla section names). The formatting template above
                # already lists each show's real mandatory sections; point at
                # those instead.
                _struct_suffix = (
                    "\n\nCRITICAL: Your previous attempt was structurally "
                    "invalid: " + "; ".join(_struct_defects) + ". You MUST "
                    "output the one-sentence hook line at the very top "
                    "(immediately after the date/price block, using the exact "
                    "hook label the template above specifies), AND fill EVERY "
                    "mandatory section from the formatting template above with "
                    "real content. Do NOT leave any mandatory section empty "
                    "and do NOT omit the hook. Use the available articles to "
                    "write any thin section with extra depth rather than "
                    "leaving it blank."
                )
                if _hook_too_long:
                    _struct_suffix += (
                        f" The hook line is ONE sentence of at most "
                        f"{_HOOK_MAX} characters; rewrite it shorter, never "
                        "add a second sentence."
                    )
                # Oct 18 2026: the retry's generation replaces the module
                # stashes (claims ledger, combined script) the moment its
                # text comes back — before this block decides whether the
                # retry ships. Snapshot them, and put them back on every
                # path that keeps the original digest, so the ledger the
                # gate verifies is the one belonging to the digest shipping.
                from engine import claims as _stash_claims_mod
                from engine import generator as _stash_gen_mod
                _pre_retry_claims = _stash_claims_mod.peek_stashed_claims()
                _pre_retry_combined = _stash_gen_mod.snapshot_combined_script()
                _retry_accepted = False
                try:
                    with metrics.stage("generate_digest_structural_retry"):
                        # A retry of an existing digest never changes the
                        # model arm: a pinned model that fails here raises
                        # PinnedModelUnavailable and the original is kept.
                        _x_struct = _call_with_deadline(
                            lambda: generate_digest(
                                template_vars, config, tracker=tracker,
                                prompt_suffix=_struct_suffix,
                                allow_model_switch=False,
                            ),
                            _structural_retry_deadline(),
                        )
                    # Only swap in the retry if it restored the HOOK (the most
                    # reliable structural signal) and isn't shorter garbage.
                    # When the defect was an over-long hook, the retry's hook
                    # must fit the ceiling — never truncate, never accept a
                    # second long one.
                    _retry_hook = _extract_hook(_x_struct) or ""
                    if (
                        _retry_hook
                        and len(_x_struct.strip()) >= _MIN_DIGEST_CHARS
                        and (not _hook_too_long or len(_retry_hook) <= _HOOK_MAX)
                    ):
                        _candidate = _dedupe_digest_sections(_x_struct, config, metrics)
                        _candidate = _promote_hook_item(_candidate, config, metrics)
                        _candidate = _restore_item_sources(
                            _candidate, articles, _lint_names, metrics)
                        _new_lints: list = []
                        if _lint_names:
                            from engine.digest_lint import run_digest_lints as _rdl
                            _after, _after_m = _rdl(_candidate, _lint_names,
                                                    context=_lint_ctx)
                            metrics.record("digest_lints_fired_after_retry",
                                           [f.lint for f in _after])
                            for _lk, _lv in _after_m.items():
                                metrics.record(_lk, _lv)
                            # Sep 30 2026 (Tesla Ep617, 09-26): the retry can
                            # introduce a defect the first digest did not have
                            # — the retry model wrote every item as
                            # "**Title** — Outlet" and dropped all 17 Source:
                            # lines; the post-retry lint measured it (17/17)
                            # and nothing read the finding, so a digest with
                            # no sources shipped, the claims gate saw two
                            # items with a source and the blog listed none.
                            # A lint the ORIGINAL passed and the retry fails
                            # is a worse digest, not a repaired one: keep the
                            # original (its structural defect, an empty
                            # section, costs less than an unsourced day).
                            from engine.digest_lint import new_lint_names
                            _new_lints = new_lint_names(_lint_findings, _after)
                        if _cluster_regen and not _new_lints and _cluster_retry_worse(
                                _candidate, articles, _article_clusters, _retold_clusters, metrics,
                                must_improve=_struct_defects == [_lint_findings[-1].note]):
                            _new_lints = ["story_cluster_retold"]
                        # Dec 28 2026 (flagship depth review): the retry is
                        # asked to repair one defect, never to change the
                        # lead, and the first rehearsals showed it doing
                        # both — leading on a five-day-old flight and moving
                        # the six-outlet story of the day to item 5. On a
                        # lead-story show, a retry that moves the most-carried
                        # story off item 1, or leads with a retold story the
                        # original's hook did not, is a worse digest. Only
                        # when the original's hook is usable: a missing or
                        # over-long hook is the retry's to fix.
                        if (not _new_lints and _lead_tokens is not None
                                and _hook_now and not _hook_too_long):
                            _new_lints = _retry_lead_regressions(
                                x_thread, _candidate, _lead_story, _lead_tokens,
                                _recurrence_index if _hook_recurrence is None else None,
                                articles)
                        if _new_lints:
                            logger.warning(
                                "Structural retry introduced lint defect(s) the "
                                "original digest did not have (%s) — keeping the "
                                "original digest", ", ".join(_new_lints),
                            )
                            print(
                                f"::warning::{config.slug}: structural retry rejected — "
                                f"it introduced {', '.join(_new_lints)}; the original "
                                "digest ships with its structural defect instead"
                            )
                            metrics.record("digest_structural_retry_rejected_lints",
                                           _new_lints)
                        else:
                            logger.info(
                                "Structural retry produced a digest with a HOOK "
                                "(%d chars) — using it",
                                len(_x_struct.strip()),
                            )
                            x_thread = _candidate
                            _retry_accepted = True
                            if _lead_tokens is not None and len(_retry_hook) > _HOOK_MAX:
                                x_thread, _ = _shorten_hook(
                                    x_thread, _retry_hook, metrics, tracker=tracker)
                            if _lint_names:
                                _shipped_lints = ([f.lint for f in _after], dict(_after_m))
                    else:
                        logger.warning(
                            "Structural retry did not restore a usable HOOK — "
                            "keeping original (podcast prompt will still be told "
                            "to cover all stories).",
                        )
                except TimeoutError as _deadline_exc:
                    logger.warning(
                        "::warning::%s: structural digest retry passed its "
                        "deadline (%s) — keeping the original digest so the "
                        "rest of the episode keeps its budget",
                        config.slug, _deadline_exc,
                    )
                    metrics.record("digest_structural_retry_timed_out", True)
                except LLMRefusalError:
                    logger.error(
                        "Structural digest retry refused by LLM — keeping original",
                    )
                except Exception as exc:
                    logger.warning(
                        "Structural digest retry failed: %s — keeping original",
                        exc,
                    )
                if not _retry_accepted:
                    # The original digest ships: its ledger and its combined
                    # script go back into the stashes the gate and the script
                    # stage drain. (A retry that never returned — timeout,
                    # refusal, error — may or may not have written them;
                    # restoring is correct either way.)
                    _stash_claims_mod.restore_stashed_claims(_pre_retry_claims)
                    _stash_gen_mod.restore_combined_script(_pre_retry_combined)
                    metrics.record("digest_structural_retry_stash_restored", True)

        if _shipped_lints is not None:
            # Re-record the shipped digest's counters last so a rejected
            # retry's values never stand in for the published digest's.
            for _lk, _lv in _shipped_lints[1].items():
                metrics.record(_lk, _lv)
            metrics.record("digest_lints_shipped", list(_shipped_lints[0]))

        # Blocking lints (Sep 24 2026): a finding that survives the one-shot
        # structural regeneration above skips the episode — never a strip
        # (a half-sentence about dosing is worse than none) and never a
        # warning (Peptides Ep2 shipped "Doses of 7 mg and 14 mg" past two
        # dose_terms findings). Opt-in per show via digest_lints_blocking.
        _blocking = [
            n for n in (getattr(config, "digest_lints_blocking", []) or [])
            if n in _lint_names
        ]
        if _blocking and not is_deep_dive:
            from engine.digest_lint import run_digest_lints as _run_blocking
            _still, _ = _run_blocking(x_thread, _blocking,
                                      context=_lint_ctx)
            if _still:
                _names = ", ".join(f.lint for f in _still)
                metrics.record("digest_lints_blocked", [f.lint for f in _still])
                logger.error(
                    "Blocking digest lint(s) still fire after the structural "
                    "retry: %s — skipping the episode", _names,
                )
                print(f"::error::{config.slug}: blocking digest lint(s) {_names} "
                      f"still fire after regeneration — episode skipped")
                _skip_episode(
                    "digest_lint_blocking",
                    f"{_names} still fired after the one-shot regeneration",
                )

        _judged = x_thread
        # Dec 8 2026: the deep dive keeps the story it re-tells; the body item
        # and its earlier telling in the script go (engine/deep_dive_claim.py,
        # opt-in ``deep_dive_claims_item``). The regeneration cleared the
        # re-telling on 1 of 9 Tesla firings.
        if getattr(config, "deep_dive_claims_item", False) and not is_deep_dive:
            x_thread = _claim_deep_dive_item(x_thread, config, metrics)

        # Dec 28 2026 (flagship depth review): the stories of the day this
        # digest left out (engine/missed_stories.py, opt-in ``missed_stories``).
        # Before the steps below, so that the item writer tells them whole.
        if getattr(config, "missed_stories", 0) and not is_deep_dive:
            x_thread = _add_missed_stories(
                x_thread, config, metrics, articles=articles, tokens=_lead_tokens,
                content_tracker=content_tracker, episode_date=today, tracker=tracker)
        # Then item 1 once more, from every article on its story
        # (engine/lead_writer.py, opt-in ``lead_writer``). Here because the
        # digest is final and the script is not written yet: whatever
        # regenerates or reorders the digest has already run.
        if getattr(config, "lead_writer", False) and not is_deep_dive:
            x_thread = _write_lead_item(
                x_thread, config, metrics, articles=articles, story=_lead_story,
                tokens=_lead_tokens, notes=_recurrence_notes, episode_date=today,
                tracker=tracker)
        # Then the items the digest told in a sentence or two, each from its
        # own article (engine/item_writer.py, opt-in ``item_writer``).
        if getattr(config, "item_writer", 0) and not is_deep_dive:
            x_thread = _write_short_items(
                x_thread, config, metrics, articles=articles, story=_lead_story,
                tokens=_lead_tokens, notes=_recurrence_notes, episode_date=today,
                tracker=tracker)
        # Last the closing analysis, from pages that explain its subject
        # (engine/essay_writer.py, opt-in ``essay_writer``): now it is known
        # what the episode has told. The claims gate below reads its pages from
        # the run's own copy, like those of the grounded deep-dive leads.
        _essay_pages: list = []
        if getattr(config, "essay_writer", False) and not is_deep_dive:
            x_thread, _essay_pages = _write_essay(
                x_thread, config, metrics, articles=articles, tokens=_lead_tokens,
                content_tracker=content_tracker, episode_date=today, tracker=tracker)
            _grok_lead_sources = _grok_lead_sources + _essay_pages
        # What none of those steps wrote is read beside its own page, and what
        # the page contradicts is put right or left out
        # (engine/second_reading.py, opt-in ``second_reading``).
        _essay_after = bool(getattr(config, "essay_writer", False) and not is_deep_dive
                            and getattr(config, "essay_writer_when_retold", False) and not _essay_pages)
        if getattr(config, "second_reading", False) and not is_deep_dive:
            x_thread = _read_again(
                x_thread, config, metrics, articles=list(articles) + list(_grok_lead_sources),
                episode_date=today, tracker=tracker)
        # An essay the second reading took most of is written now (Jan 2 2027,
        # ``essay_writer_when_retold``): the host would have had one line of it.
        if _essay_after:
            x_thread, _essay_pages = _write_essay(
                x_thread, config, metrics, articles=articles, tokens=_lead_tokens,
                content_tracker=content_tracker, episode_date=today, tracker=tracker)
            _grok_lead_sources = _grok_lead_sources + _essay_pages
        # And the opening line, beside its story as that story now stands
        # (engine/hook_fit.py, ``true_opening``).
        if getattr(config, "lead_writer", False) and not is_deep_dive:
            x_thread = _true_opening(
                x_thread, metrics, show_name=config.name, episode_date=today, tracker=tracker)
        # The lints judged the digest before those steps; their record is of
        # the one that ships.
        if _shipped_lints is not None and x_thread != _judged:
            from engine.digest_lint import run_digest_lints as _lint_again
            _now_f, _now_m = _lint_again(x_thread, _lint_names, context=_lint_ctx)
            for _lk, _lv in _now_m.items():
                metrics.record(_lk, _lv)
            metrics.record("digest_lints_shipped", [f.lint for f in _now_f])

        # Words the model garbles, before the hook is read: it also titles the
        # video, the post and the feed item.
        from engine.utils import fix_phonetic_garbles
        x_thread = fix_phonetic_garbles(x_thread)

        # Extract the daily hook (headline) from the digest
        hook = _extract_hook(x_thread)
        if hook:
            logger.info("Hook: %s", hook)
        else:
            logger.warning("No HOOK found in digest — using generic episode title")

        # Optional short display title (**TITLE:** digest line — offshore_north
        # v2 prompt). Used for the episode's display-title surfaces (RSS item
        # title, chapters, summaries); the hook remains the spoken cold open
        # and the blog/description material. Absent line = hook, unchanged.
        title_hook = _extract_short_title(x_thread)
        if not title_hook and hook:
            # Nov 25 2026: a show whose prompt asks for the TITLE line and
            # whose digest left it out gets ONE small call for it. Any
            # failure keeps the hook, exactly as before. Display surfaces
            # only: the spoken hook and the script are untouched.
            try:
                from engine.app_title import followup_app_title, hook_needs_title
                if hook_needs_title(config, hook, episode_num):
                    title_hook = followup_app_title(
                        config, x_thread, hook, tracker=tracker,
                        budget_left_s=_pipeline_budget_remaining(),
                    )
                    # Read by the register entry picks-2026-11-25: the share
                    # of episodes whose title is still the hook.
                    metrics.record("app_title_source",
                                   "followup" if title_hook else "hook")
            except Exception as _at_exc:  # noqa: BLE001
                logger.warning("App title follow-up errored (non-fatal): %s", _at_exc)
                title_hook = None
        elif title_hook:
            metrics.record("app_title_source", "digest")
        title_hook = title_hook or hook
        if title_hook != hook:
            logger.info("Short title: %s", title_hook)
        # Dec 22 2026: the lead chapter's name when the hook is too long to
        # be it (engine.app_title.lead_chapter_needs_title). Chapters only;
        # the feed title stays the hook when the hook fits the feed.
        lead_chapter_title = title_hook if title_hook != hook else ""
        if not lead_chapter_title and hook:
            try:
                from engine.app_title import followup_app_title, lead_chapter_needs_title
                if lead_chapter_needs_title(config, hook, x_thread):
                    lead_chapter_title = followup_app_title(
                        config, x_thread, hook, tracker=tracker,
                        budget_left_s=_pipeline_budget_remaining(),
                    ) or ""
            except Exception as _lc_exc:  # noqa: BLE001
                logger.warning("Lead chapter title errored (non-fatal): %s", _lc_exc)
                lead_chapter_title = ""

        # Log slow news mode but do NOT tag the episode title — slow news
        # episodes should be indistinguishable from regular episodes.
        if slow_news_mode:
            logger.info("Slow news mode active (not tagged in title)")

        # Defense-in-depth: final refusal scan before saving digest
        from engine.generator import _REFUSAL_PATTERNS as _FINAL_REFUSAL_PATTERNS
        for _rpat in _FINAL_REFUSAL_PATTERNS:
            if re.search(_rpat, x_thread):
                logger.error("BLOCKED: Digest contains LLM refusal text (matched: %s)", _rpat[:60])
                raise SystemExit(1)

        # Scrub LLM scaffold + run body transforms ONCE on the canonical
        # digest text. Spec v2 follow-up: previously these passes only ran
        # inside `send_show_newsletter`, so the email subscriber saw the
        # cleaned version but the blog reader, RSS show-notes reader, and
        # GitHub Pages summary saw the raw LLM output (with **HOOK:**,
        # **Date:**, box-drawing rules, **TOPIC SELECTION:**, raw Google
        # News URLs, etc.). Scrubbing here makes the canonical .md the
        # single source of truth for every downstream surface. The
        # newsletter pipeline still re-scrubs as defense-in-depth — both
        # passes are idempotent.
        from engine.newsletter_body import transform_daily_body
        from engine.newsletter_sanitizer import scrub_scaffold
        x_thread = scrub_scaffold(x_thread)
        x_thread = transform_daily_body(x_thread, slug=getattr(config, "slug", ""))
        # Oct 14 2026: the narrative shows' research pages reach the reader.
        # They were the episode's only sources and no surface listed them
        # (UC Ep141 / FPD Ep129 published with an empty Sources card). A
        # trailing "### Sources" section is what the blog card and the show
        # notes already read; the podcast copy strips it, so none is spoken.
        if _n_research:
            try:
                from engine.research_sources import append_research_sources
                _before_rs = x_thread
                x_thread = append_research_sources(x_thread, locals().get("articles") or [])
                metrics.record("research_sources_listed",
                               x_thread.count("\n- [") - _before_rs.count("\n- [")
                               if x_thread != _before_rs else 0)
            except Exception as _rs_exc:  # noqa: BLE001 — the digest ships without the list
                logger.warning("Research sources block failed (non-fatal): %s", _rs_exc)

        # Name the outlet that actually reported each aggregated story.
        # The digest cites them as "[Google News](news.google.com/...)",
        # which tells the reader nothing and makes the blog's Sources
        # card render Google's favicon as though Google were the
        # publisher. The real outlet is already on the article record
        # (fetcher._publisher_from_entry reads the feed's <source>
        # element) — this is the wire that carries it into the digest.
        # Deterministic and keyed on the exact URL: no prompt change, so
        # no generated prose moves, and no network call (July 28 2026).
        try:
            from engine.url_utils import (
                relabel_aggregator_links,
                repair_aggregator_urls,
            )
            # The fetcher resolves aggregated items to publisher URLs
            # before they reach the prompt, but the model writes its own
            # Sources section and RETYPES long URLs into it — Offshore
            # North Ep001 shipped two 468-char Google News ids that each
            # differed from the real link by one character, so both were
            # dead. Map any stray back to the resolved publisher URL.
            x_thread, _repaired = repair_aggregator_urls(
                x_thread, locals().get("articles") or []
            )
            if _repaired:
                logger.info(
                    "Repaired %d aggregator URL(s) to their publisher form",
                    _repaired,
                )
                metrics.record("sources_url_repaired", _repaired)
            x_thread, _relabelled = relabel_aggregator_links(
                x_thread, locals().get("articles") or []
            )
            if _relabelled:
                logger.info(
                    "Named the real publisher on %d aggregated source link(s)",
                    _relabelled,
                )
                metrics.record("sources_relabelled", _relabelled)
        except Exception as exc:  # never block a digest on link cosmetics
            logger.warning("Source relabelling failed (non-fatal): %s", exc)

        if args.show == "tesla":
            from shows.hooks.tesla import scrub_unavailable_tsla_from_digest
            x_thread = scrub_unavailable_tsla_from_digest(x_thread)

        # Listener noise (Oct 10 2026, operator listen): engagement counts
        # ("…with 47 views"), the minute a post went up, and sentences that
        # say only that a post was made on X. Not information, and a number
        # the model can only copy from search metadata. Network-wide, before
        # the source-integrity gate so the ledger checks the shipped text.
        try:
            from engine.listener_noise import strip_engagement_noise
            x_thread, _noise_n = strip_engagement_noise(x_thread)
            if _noise_n:
                logger.info("Removed %d engagement-count / post-metadata "
                            "sentence(s) from the digest", _noise_n)
            metrics.record("digest_listener_noise_removed", _noise_n)
        except Exception as _noise_exc:  # noqa: BLE001
            logger.warning("Listener-noise filter failed (non-fatal): %s", _noise_exc)

        # Absence sentences ("No energization date was stated.") — the
        # four Sep 2026 new shows' Ep1 digests carried them despite an
        # explicit prompt ban. Removed BEFORE the source-integrity gate so
        # the ledger is checked against the text that ships. Opt-in.
        if getattr(config, "absence_sentence_filter", False):
            try:
                from engine.absence_sentences import (
                    drop_empty_items, strip_absence_sentences)
                x_thread, _absent_n = strip_absence_sentences(x_thread)
                if _absent_n:
                    logger.info("Removed %d absence sentence(s) from the digest",
                                _absent_n)
                metrics.record("digest_absence_sentences_removed", _absent_n)
                x_thread, _empty_n = drop_empty_items(x_thread)
                if _empty_n:
                    logger.warning("Removed %d empty digest item heading(s)", _empty_n)
                metrics.record("digest_empty_items_removed", _empty_n)
                # Oct 1 2026: the lint above measured the digest BEFORE this
                # filter; Top World Ep009's metric read 0 items without a
                # Source while the shipped file had 8. Re-read the shipped
                # text so the metric can never disagree with the file again.
                try:
                    from engine.digest_lint import items_without_source as _iws
                    _tot, _miss = _iws(x_thread)
                    metrics.record("items_without_source_shipped", _miss)
                    if _tot and _miss and _miss != int(
                            (locals().get("_lint_metrics") or {}).get("items_without_source", _miss)):
                        logger.warning(
                            "Post-filter digest carries %d/%d items without a Source "
                            "(lint had read %s) — a filter removed citations",
                            _miss, _tot,
                            (locals().get("_lint_metrics") or {}).get("items_without_source"))
                except Exception:  # noqa: BLE001 — metrics only
                    pass
            except Exception as _abs_exc:  # noqa: BLE001 — never block a run
                logger.warning("Absence-sentence filter failed (non-fatal): %s",
                               _abs_exc)

        # Host-experience lines (Oct 30 2026, Offshore North): the brief's
        # "Dan's lens" and any sentence drawn from the host's own flying,
        # foiling or sailing. Opt-in, before the source-integrity gate.
        # Nov 3 2026: ``host_experience_mode: experience`` (Env Intel) removes
        # first-person professional-experience claims instead.
        if getattr(config, "host_experience_filter", False):
            try:
                from engine.host_experience import strip_host_experience
                x_thread, _host_n = strip_host_experience(
                    x_thread, mode=getattr(config, "host_experience_mode", "frames"))
                if _host_n:
                    logger.info("Removed %d host-experience sentence(s) from the digest",
                                _host_n)
                metrics.record("digest_host_experience_removed", _host_n)
            except Exception as _host_exc:  # noqa: BLE001 — never block a run
                logger.warning("Host-experience filter failed (non-fatal): %s", _host_exc)

        # Oct 19 2026: how much of the sourced list the digest reports (the
        # operator's ask), and how much of that is the Also Today run.
        # Consumers: the dashboard's prompt_articles_reported_pct_7d /
        # also_today_items_7d. Oct 21 2026: recorded on EVERY show — it had
        # sat inside the opt-in absence filter above, so the readout covered
        # the launch cohort only and never saw a flagship.
        try:
            from engine.digest_lint import also_today_items as _ati
            from engine.digest_lint import story_item_count as _sic
            _in_prompt = int(metrics.counters.get("articles_in_prompt", 0) or 0)
            _shipped = _sic(x_thread)
            metrics.record("items_shipped", _shipped)
            metrics.record("digest_also_today_items", _ati(x_thread))
            if _in_prompt:
                metrics.record("prompt_articles_reported_pct",
                               round(100.0 * _shipped / _in_prompt, 1))
        except Exception as _ati_exc:  # noqa: BLE001 — metrics only
            logger.debug("Also Today metrics skipped: %s", _ati_exc)

        # Dec 28 2026: how the digest told the day's most-carried story —
        # whether it is item 1, how many outlets item 1 cites, how long it
        # runs. Consumer: the register entry flagship-lead-depth-2026-12-28.
        if _lead_story is not None and _lead_tokens is not None:
            try:
                from engine.lead_story import measure_lead_item
                _lead_m = measure_lead_item(x_thread, _lead_story, _lead_tokens)
                for _lk, _lv in _lead_m.items():
                    metrics.record(_lk, _lv)
                # A rehearsal saves no metrics file, so the reading is
                # also logged: it is how a rehearsal shows the lead's depth.
                if _lead_m:
                    logger.info(
                        "Lead item: the most-carried story is told at item %s; "
                        "item 1 cites %d outlet(s) in %d words",
                        _lead_m.get("lead_told_at") or "none",
                        _lead_m.get("lead_item_outlets_cited", 0),
                        _lead_m.get("lead_item_words", 0))
            except Exception as _lm_exc:  # noqa: BLE001 — metrics only
                logger.debug("Lead-item metrics skipped: %s", _lm_exc)

        # --- Source-integrity gate (Aug 2026, engine/claims.py) ---
        # The generation stage emitted a claim ledger alongside the prose
        # (extracted+stashed inside generate_digest). Verify it against the
        # FINAL digest text here — before the digest is saved and before a
        # narrative show's topic-queue slot is marked produced, so a blocked
        # episode costs a rerun, never a burned slot. enforce=false runs the
        # same checks in shadow: loud warnings + metrics, episode ships.
        _si_cfg = getattr(config, "source_integrity", None)
        _si_gate = None
        _si_mod = None
        # Sentences strip mode removed from the digest (Sep 12 2026); the
        # script is stripped in step after generation.
        _si_stripped_sentences: list = []
        _si_on_failure = str(getattr(_si_cfg, "on_failure", "block") or "block").lower()
        if _si_cfg and getattr(_si_cfg, "enabled", False):
            _si_enforce = bool(getattr(_si_cfg, "enforce", False))
            _si_verify = bool(getattr(_si_cfg, "verify_sources", True))
            try:
                from engine import claims as _si_mod
                _si_claims = _si_mod.drain_stashed_claims()

                # One fetch per URL for the whole gate stage (first pass,
                # repair, strip-mode re-gate) — a source that answered 2xx
                # once is not re-fetched, so a flaky second answer can
                # never fail a verified claim.
                _si_fetch_cache: dict = {}

                def _si_fetch(url: str):
                    if url not in _si_fetch_cache:
                        _si_fetch_cache[url] = _si_mod.default_fetch(url)
                    return _si_fetch_cache[url]

                # The fetched copy of every source this run already holds
                # (feed bodies, teasers, X post text) verifies a claim
                # before any HTTP: a publisher that 403s the runner or an
                # x.com link cannot fail a claim whose evidence the fetch
                # stage supplied (Sep 17 2026 — Planetterrian lost 1-3
                # true sentences a day to exactly that).
                try:
                    _si_local_texts = _si_mod.build_local_texts(
                        (articles if 'articles' in locals() else [])
                        + list(_grok_lead_sources if '_grok_lead_sources' in locals() else []))
                except Exception as _lt_exc:  # noqa: BLE001
                    logger.warning("fetched-copy corpus unavailable: %s", _lt_exc)
                    _si_local_texts = {}

                with metrics.stage("source_integrity_gate"):
                    _si_gate = _si_mod.run_source_integrity_gate(
                        x_thread, _si_claims,
                        fetch=_si_fetch,
                        verify_sources=_si_verify,
                        local_texts=_si_local_texts,
                    )
                metrics.record("source_integrity_claims", _si_gate.claims_total)
                metrics.record("source_integrity_verified", _si_gate.claims_verified)
                # The gate as first run, before repair and the coverage
                # floor; the two keys above are re-recorded with the ledger
                # that actually ships once those passes are done.
                metrics.record("source_integrity_claims_pre_floor",
                               _si_gate.claims_total)
                metrics.record("source_integrity_verified_pre_floor",
                               _si_gate.claims_verified)
                metrics.record("source_integrity_verified_from_fetched",
                               _si_gate.verified_from_fetched)
                metrics.record(
                    "source_integrity_failed_verifications",
                    len(_si_gate.failed_verifications))
                metrics.record(
                    "source_integrity_uncovered_shapes",
                    len(_si_gate.uncovered_shapes))
                metrics.record("source_integrity_passed", _si_gate.passed)
                metrics.record("source_integrity_enforced", _si_enforce)
                metrics.record("source_integrity_on_failure", _si_on_failure)

                def _repair_llm(prompt: str) -> str:
                    from digests.xai_grok import grok_generate_text
                    from engine.tracking import record_llm_usage
                    text, _meta = grok_generate_text(
                        prompt=prompt,
                        model=getattr(config.llm, "model", "grok-4.3"),
                        temperature=0.2, max_tokens=2000,
                        timeout_seconds=300,
                    )
                    _usage = (_meta or {}).get("usage")
                    record_llm_usage(
                        tracker, "claim_repair",
                        int(getattr(_usage, "prompt_tokens", 0) or 0),
                        int(getattr(_usage, "completion_tokens", 0) or 0),
                        model=str((_meta or {}).get("model")
                                  or getattr(config.llm, "model", "")),
                        billed=_usage,
                    )
                    return text

                # One bounded repair pass before an enforce-mode block
                # (Aug 25 2026: UC lost two days because its topic's
                # authoritative sources 403 GitHub runners — the gate read
                # "cannot fetch" as "fabricated"). The model gets ONE
                # chance to re-source the failed claims with fetchable
                # alternatives; the repaired ledger then re-runs the FULL
                # mechanical gate. Still failing => block, exactly as
                # before — the enforce contract is untouched.
                if (not _si_gate.passed and _si_enforce
                        and (_si_gate.failed_verifications
                             or _si_gate.uncovered_shapes)):
                    metrics.record("source_integrity_repair_attempted", True)
                    logger.warning(
                        "Source-integrity gate failing (%s) — attempting a "
                        "one-shot claim repair before blocking",
                        _si_gate.summary())


                    _si_gate, _si_claims = _si_mod.attempt_claim_repair(
                        x_thread, _si_gate, _si_claims or [], _repair_llm,
                        fetch=_si_fetch, local_texts=_si_local_texts)
                    metrics.record(
                        "source_integrity_repair_succeeded", _si_gate.passed)
                    # Sep 18 2026: how many failed claims the repair
                    # brought back (a verbatim re-quote from the SAME
                    # resolved source counts). Read beside
                    # source_integrity_stripped_sentences: a strip on a
                    # day this is 0 means the passage did not support
                    # the claim, or the model would not quote it.
                    metrics.record(
                        "source_integrity_repair_recovered",
                        int(getattr(_si_gate, "repair_recovered", 0) or 0))
                    if _si_gate.passed:
                        logger.info(
                            "Claim repair recovered the episode: %s",
                            _si_gate.summary())

                # Item coverage floor (Sep 23 2026): on a passing gate,
                # measure how many sourced digest items a VERIFIED entry
                # covers; under half spends one repair pass on the
                # uncovered items' first sentences. It can only ADD verified
                # entries (a repaired ledger the full gate rejects is
                # discarded) — the grok-4.3 arm had been shipping
                # "claims=0, passed" on every new show.
                # Oct 5 2026: it also runs on a FAILING gate in flag mode,
                # which publishes either way — the floor never touches the
                # failing entries and keeps its result only when the gate
                # verifies more and gets no worse. Gated on passing alone,
                # it skipped every flagship episode with one flagged claim.
                if _si_gate.passed or (_si_enforce and _si_on_failure == "flag"):
                    try:
                        _si_gate, _si_claims, _cov = _si_mod.attempt_item_coverage_repair(
                            x_thread, _si_gate, _si_claims or [], _repair_llm,
                            fetch=_si_fetch, local_texts=_si_local_texts)
                        for _ck, _cv in _cov.items():
                            metrics.record(f"source_integrity_{_ck}", _cv)
                    except Exception as _cov_exc:  # noqa: BLE001
                        logger.warning("item coverage floor skipped: %s", _cov_exc)

                # Strip mode (Sep 12 2026, network-wide enforcement): what
                # the repair could not source leaves the digest — the
                # sentence, not the episode. The mechanical gate re-runs on
                # the stripped text and has the final word below; the
                # script is stripped in step after generation.
                if (not _si_gate.passed and _si_enforce
                        and _si_on_failure == "strip"):
                    with metrics.stage("source_integrity_strip"):
                        _strip = _si_mod.strip_unverified(
                            x_thread, _si_gate, _si_claims or [],
                            fetch=_si_fetch, verify_sources=_si_verify,
                            local_texts=_si_local_texts,
                        )
                    metrics.record("source_integrity_stripped_sentences",
                                   len(_strip.removed_sentences))
                    metrics.record("source_integrity_stripped_notes",
                                   len(_strip.removed_notes))
                    metrics.record("source_integrity_stripped_items",
                                   _strip.removed_items)
                    metrics.record("source_integrity_covered_by_item_source",
                                   _strip.covered_by_item_source)
                    for _s in _strip.removed_sentences:
                        logger.warning("  stripped unverified sentence: %s", _s)
                    for _s in _strip.removed_notes:
                        logger.warning("  stripped reviewer note: %s", _s)
                    if _strip.removed_sentences or _strip.removed_notes:
                        print(
                            "::warning::Source-integrity strip for "
                            f"{config.name}: {len(_strip.removed_sentences)} "
                            f"sentence(s) and {len(_strip.removed_notes)} "
                            "reviewer note(s) removed from the digest "
                            f"({_strip.removed_items} whole item(s)); gate now "
                            f"{'PASSED' if _strip.gate.passed else 'still failing'}"
                        )
                    x_thread = _strip.text
                    _si_claims = _strip.claims
                    _si_gate = _strip.gate
                    _si_stripped_sentences = list(_strip.removed_sentences)
                    metrics.record("source_integrity_passed_after_strip",
                                   _si_gate.passed)

                # Oct 6 2026: record what SHIPS. These keys were written
                # once, before repair and the coverage floor, so Tesla
                # Ep626 read "2 verified" beside a committed ledger of 7
                # (the floor's five) — every floor gain was invisible to
                # the dashboard and the register.
                metrics.record("source_integrity_claims", _si_gate.claims_total)
                metrics.record("source_integrity_verified", _si_gate.claims_verified)
                metrics.record("source_integrity_verified_from_fetched",
                               _si_gate.verified_from_fetched)

                # Flag mode (Oct 1 2026, operator-directed; the network
                # default): PUBLISH with the status visible, verify again
                # afterwards. Nothing leaves the digest or the script —
                # every ledger entry gets a status, the unverified
                # sentences are listed for the surfaces, and
                # scripts/reverify_claims.py re-checks them nightly for a
                # week. Strip removed TRUE sentences (SpaceX Ep104, MIT
                # Ep187, Prediction Markets 10-01) and block cost UC 11 of
                # 28 days: the model's training data lags the 24-hour
                # cycle, so "cannot verify" never drops a timely story.
                # Reviewer notes are the one thing still removed. Runs on
                # a PASSING gate too, so every flag-mode sidecar carries
                # the per-claim status.
                _si_flagged = _si_enforce and _si_on_failure == "flag"
                if _si_flagged:
                    with metrics.stage("source_integrity_flag"):
                        _flag = _si_mod.flag_unverified(
                            x_thread, _si_gate, _si_claims or [],
                            fetch=_si_fetch, verify_sources=_si_verify,
                        )
                    metrics.record("source_integrity_flagged_sentences",
                                   len(_flag.flagged_sentences))
                    metrics.record("source_integrity_flagged_claims",
                                   _flag.gate.flagged_count)
                    metrics.record("source_integrity_stripped_notes",
                                   len(_flag.removed_notes))
                    metrics.record("source_integrity_covered_by_item_source",
                                   _flag.covered_by_item_source)
                    for _s in _flag.flagged_sentences:
                        logger.warning("  flagged unverified sentence: %s", _s)
                    for _s in _flag.removed_notes:
                        logger.warning("  stripped reviewer note: %s", _s)
                    if _flag.flagged_sentences or _flag.removed_notes:
                        print(
                            "::warning::Source-integrity flag for "
                            f"{config.name}: {_flag.gate.flagged_count} "
                            "unverified claim(s) published with status "
                            f"({len(_flag.flagged_sentences)} sentence(s) "
                            f"flagged, {len(_flag.removed_notes)} reviewer "
                            "note(s) removed); re-verified nightly"
                        )
                    x_thread = _flag.text
                    _si_claims = _flag.claims
                    _si_gate = _flag.gate

                if not _si_gate.passed and not _si_flagged:
                    logger.error(
                        "Source-integrity gate FAILED: %s", _si_gate.summary())
                    for _v in _si_gate.failed_verifications:
                        logger.error(
                            "  claim %s: %s (%s)",
                            _v.get("id"), _v.get("reason"), _v.get("url"))
                    for _u in _si_gate.uncovered_shapes:
                        logger.error(
                            "  uncovered citation shape %r in: %s",
                            _u.get("match"), _u.get("sentence"))
                    for _e in _si_gate.shape_errors:
                        logger.error("  malformed ledger entry: %s", _e)
                    for _n in _si_gate.reviewer_notes:
                        logger.error(
                            "  reviewer note in prose (%s): %s",
                            _n.get("reason"), _n.get("match"))
                    if _si_enforce:
                        # Loop-breaker state: annotate the topic-queue
                        # entry so tomorrow's picker can defer a topic the
                        # gate keeps blocking (the skip preserves the
                        # queue slot BY DESIGN, which made one 403-heavy
                        # topic an indefinite outage — UC 2026-08-24/25).
                        # run-show.yml commits the annotation on skip.
                        if narrative_topic.get("id"):
                            try:
                                from engine.topic_queue import (
                                    record_gate_block,
                                )
                                record_gate_block(
                                    queue_path,
                                    narrative_topic["id"],
                                    today.isoformat(),
                                )
                            except Exception as _rb_exc:  # noqa: BLE001
                                logger.warning(
                                    "could not record gate block on topic "
                                    "%r: %s",
                                    narrative_topic.get("id"), _rb_exc)
                        save_usage(tracker, digests_dir)
                        _skip_episode(
                            "source_integrity_failed",
                            "Claim-ledger verification failed: "
                            + _si_gate.summary()
                            + " — a citation-shaped assertion could not be "
                            "traced to a real source. Fix the prompt/topic "
                            "or rerun; nothing was published.",
                        )
                    print(
                        "::warning::Source-integrity gate failed in shadow "
                        f"mode for {config.name}: {_si_gate.summary()}"
                    )
            except SystemExit:
                raise
            except Exception as _si_exc:  # noqa: BLE001
                # Fail CLOSED under enforcement: an unverifiable episode is
                # exactly what the gate exists to stop. Shadow mode stays
                # non-fatal.
                if _si_enforce:
                    logger.error("Source-integrity gate crashed: %s", _si_exc)
                    save_usage(tracker, digests_dir)
                    _skip_episode(
                        "source_integrity_error",
                        f"Gate crashed under enforcement: {_si_exc}",
                    )
                logger.warning(
                    "Source-integrity gate errored (shadow, non-fatal): %s",
                    _si_exc,
                )
                _si_gate = None

        # Nov 10 2026: a special's Sources come from the run's own research
        # record when the digest cites none (engine.deep_dive_research).
        if is_deep_dive and deep_dive_research_block:
            try:
                from engine.deep_dive_research import append_research_sources
                x_thread, _dd_src_n = append_research_sources(
                    x_thread, deep_dive_research_block)
                if _dd_src_n:
                    logger.info(
                        "Deep-dive: added %d Source link(s) from the run's "
                        "research briefing", _dd_src_n)
                    metrics.record("deep_dive_research_sources_added", _dd_src_n)
            except Exception as _dd_src_exc:  # noqa: BLE001
                logger.warning("Deep-dive Sources append failed: %s", _dd_src_exc)

        # Save digest to file. Strip lone UTF-16 surrogates (the LLM
        # occasionally emits one); ``write_text`` would otherwise abort the
        # whole pipeline on ``UnicodeEncodeError``. See engine.utils.
        from engine.utils import strip_lone_surrogates as _scrub
        try:
            from engine.absence_sentences import drop_empty_sections as _drop_empty
            x_thread, _empty_n = _drop_empty(x_thread)
            if _empty_n:
                logger.info("Dropped %d empty section heading(s) from the digest", _empty_n)
                metrics.record("digest_empty_sections_dropped", _empty_n)
        except Exception as _empty_exc:  # noqa: BLE001 — cosmetic, never blocks
            logger.warning("Empty-section drop failed (non-fatal): %s", _empty_exc)
        digest_md = digests_dir / f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}.md"
        digest_md.write_text(_scrub(x_thread), encoding="utf-8")
        logger.info("Digest saved: %s", digest_md)

        # Oct 21 2026: the tracker records what AIRED — the final digest's
        # stories, never the draft's and never the prompt's whole list.
        if section_patterns:
            try:
                content_tracker.record_episode(
                    x_thread, section_patterns,
                    record_aired=True,
                    source_articles=[a for a in (locals().get("articles") or []) if a.get("url")],
                )
                content_tracker.save()
                from engine.aired_items import extract_aired_items as _aired
                metrics.record("tracker_aired_items", len(_aired(x_thread)))
            except Exception as _tr_exc:  # noqa: BLE001 — dedup memory, never blocks
                logger.warning("Tracker aired record failed (non-fatal): %s", _tr_exc)

        # Persist the verified claim ledger next to the digest (committed by
        # the same `git add -A digests/` as the episode output). Written even
        # when empty — an empty ledger documents that the gate ran and the
        # episode asserts nothing needing external provenance. Show notes and
        # the book compiler render real citations from this sidecar.
        if _si_gate is not None and _si_mod is not None:
            try:
                # The sidecar says which policy handled this episode
                # (block / strip / flag, or shadow when not enforced) —
                # the dashboard's claims card and the web ledger read it.
                if not getattr(_si_gate, "mode", ""):
                    _si_gate.mode = (_si_on_failure
                                     if bool(getattr(_si_cfg, "enforce", False))
                                     else "shadow")
                metrics.record("source_integrity_mode", _si_gate.mode)
                _ledger_path = _si_mod.save_ledger(digest_md, _si_gate)
                logger.info("Claim ledger saved: %s", _ledger_path)
            except Exception as _ledger_exc:  # noqa: BLE001
                logger.warning(
                    "Failed to save claim ledger (non-fatal): %s", _ledger_exc)

        # Tesla Shorts Time: update narrative, performance, and theme memory
        # (the core of TST's recursive improvement system). Non-fatal.
        if args.show == "tesla":
            try:
                from engine import tesla_memory
                output_dir = Path(config.episode.output_dir)
                tesla_memory.update_theme_history_from_digest(output_dir, x_thread, episode_num)
                # Auto-advance per-program last-mention freshness (June
                # 2026): keeps the narrative block's continuity anchors
                # current without touching the operator-curated status
                # text (which stays on scripts/update_tesla_narrative.py).
                tesla_memory.auto_update_narrative_from_digest(
                    output_dir, x_thread, episode_num, today.isoformat(),
                )
                # Nov 13 2026: statuses from this episode's verified claims.
                from engine import show_memory as _sm
                _claims = _sm.verified_ledger_claims(
                    _sm.find_episode_ledger(output_dir, episode_num))
                if _claims:
                    _tracker = tesla_memory.load_narrative_tracker(output_dir)
                    if _sm.apply_ledger_statuses(_tracker, _claims, episode_num,
                                                 today.isoformat()):
                        tesla_memory.save_narrative_tracker(_tracker, output_dir)
            except Exception as exc:
                logger.warning("Tesla memory update failed (non-fatal): %s", exc)

        # Narrative-mode shows: mark the topic as produced in the queue so
        # the next run picks the next entry. Done after the digest is on
        # disk so a mid-pipeline failure doesn't burn a queue slot.
        if (
            getattr(config, "narrative_mode", False)
            and locals().get("narrative_topic")
        ):
            try:
                from engine.topic_queue import mark_topic_produced
                queue_path = PROJECT_ROOT / config.topic_queue_file
                mark_topic_produced(
                    queue_path,
                    topic_id=narrative_topic.get("id", ""),
                    episode_num=episode_num,
                    produced_date=today.isoformat(),
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Failed to mark topic as produced (non-fatal): %s", exc,
                )

        # Deep-dive topics are marked produced LATER — only after the
        # podcast script clears the thin-script gate (see step 8b) — so a
        # skipped deep dive (e.g. the script came out too thin) does NOT burn
        # the queue slot. Marking here, before generation, would consume the
        # topic even on a skip.

        # Post-generation hook (e.g. extract trade picks for Modern Investing
        # tracker). Skipped on deep dives — a standalone deep dive has no daily
        # trade pick / portfolio segment for the hook to parse.
        if hook_module and hasattr(hook_module, "post_generate") and not is_deep_dive:
            try:
                hook_module.post_generate(config, digest_text=x_thread, episode_num=episode_num)
            except Exception as exc:
                logger.warning("Post-generate hook failed for %s: %s", args.show, exc)

        # Write episode to Content Lake (non-fatal — must never block pipeline)
        _lake_record = None
        try:
            from engine.content_lake import store_episode, EpisodeRecord, extract_entities_and_topics

            _et = extract_entities_and_topics(x_thread, args.show)
            _lang = "ru" if args.show in ("finansy_prosto", "privet_russian") else "en"
            # Oct 21 2026: the lake records what aired (the prompt's list
            # had been written here, and the CI rebuild wrote nothing).
            from engine.aired_items import aired_titles, aired_urls
            _headlines = aired_titles(x_thread)
            _source_urls = aired_urls(x_thread)
            _lake_record = EpisodeRecord(
                show_slug=args.show,
                episode_num=episode_num,
                date=today.isoformat(),
                title=hook or f"Episode {episode_num}",
                hook=hook or "",
                digest_md=x_thread,
                podcast_script="",  # Updated after script generation
                summary=x_thread[:500] if x_thread else "",
                headlines=_headlines,
                source_urls=_source_urls,
                entities=_et["entities"],
                topics=_et["topics"],
                word_count=len(x_thread.split()) if x_thread else 0,
                show_name=config.name,
                language=_lang,
            )
            if getattr(args, "rehearse", False):
                # Rehearsals never touch the lake: a same-day real run would
                # otherwise see the rehearsal's own stories as "recently
                # covered" and avoid them. _lake_record stays None so the
                # later script-update writes are skipped too.
                logger.info("Rehearsal: skipping content-lake write.")
                _lake_record = None
            else:
                store_episode(_lake_record)
                # Oct 21 2026: today's items join the stories the lake knows.
                from engine.content_lake import rebuild_story_ids
                rebuild_story_ids(since=today.isoformat())
        except Exception as exc:
            logger.warning("Content lake write failed (non-fatal): %s", exc)

        if args.test:
            logger.info("[TEST MODE] Digest generated successfully. Stopping here.")
            print("\n" + "=" * 60)
            if hook:
                print(f"HOOK: {hook}")
                print("-" * 60)
            print(x_thread[:2000])
            if len(x_thread) > 2000:
                print(f"\n... ({len(x_thread)} chars total, truncated)")
            print("=" * 60)
            save_usage(tracker, digests_dir)
            return

        # 8. Generate podcast script (if not skipped)
        final_mp3 = None
        audio_duration = 0.0

        if not args.skip_podcast:

            # WIRED 2026-07-31 (operator-requested, after two days inert).
            #
            # `clean_digest` is computed and refined below (podcast-only
            # cleaning, the Sunday weekly-summary segment, duplicate-headline
            # stripping) and passed into run_generation_phase as
            # ``podcast_digest``, which supplies the podcast prompt's
            # {digest}. History: its only consumer was the dead pod_vars
            # dict deleted on 2026-07-30, so none of those three layers had
            # EVER reached a podcast script; the 07-30 refactor left it
            # computed-but-unread with an explicit do-not-silently-wire
            # note, and the operator approved wiring it on 07-31 (weekly
            # review follow-up). Audio-affecting on every show and
            # substantially on Sundays — first episodes after this merge
            # are the A/B-listen set (landmine #17).
            #
            # Strip URLs, emojis, unicode decorations, and other metadata from
            # the digest before feeding it to the podcast script prompt.  The LLM
            # sometimes echoes these through to the script, and TTS reads them
            # aloud.  This is defense-in-depth alongside the prompt instructions.
            clean_digest = (
                _finished_stories(x_thread, metrics, gate=_si_gate, articles=articles, episode_date=today,
                                  aired=_exact_dups, **_reading_copy_options(config))
                if getattr(config, "reading_copy", False)
                else _clean_digest_for_podcast(x_thread))

            # Weekly-summary segment (July 2026): on Sunday, for shows that opt
            # in via ``weekly_summary_segment: true``, append a compact
            # "week in review" instruction block synthesised from the content
            # lake. It is appended to the PODCAST-ONLY digest copy here (after
            # cleanup), so the host weaves a brief weekly recap into the episode
            # without any instruction text reaching the published digest / blog
            # / RSS. A None return (thin content lake) is a clean no-op — the
            # episode ships as a plain daily with no segment.
            if include_weekly_summary:
                try:
                    from engine.weekly_recap import build_weekly_summary_segment
                    _summary_segment = build_weekly_summary_segment(
                        config.slug, config.name, today,
                    )
                except Exception as _seg_exc:  # noqa: BLE001
                    logger.warning(
                        "Weekly-summary segment build failed (episode ships "
                        "without it): %s", _seg_exc,
                    )
                    _summary_segment = None
                if _summary_segment:
                    clean_digest = clean_digest.rstrip() + "\n\n" + _summary_segment
                    metrics.record("weekly_summary_segment", True)
                    logger.info(
                        "Weekly-summary segment appended to podcast digest for %s.",
                        config.slug,
                    )
                else:
                    metrics.record("weekly_summary_segment", False)

            # Strip exact cross-episode duplicates from the digest so they don't
            # make it into the podcast script.  _exact_dups is populated by
            # validate_digest when a headline matches a recent episode at 100%.
            if _val_factory and _exact_dups:
                for dup_headline in _exact_dups:
                    if dup_headline in clean_digest:
                        # Remove the paragraph containing the duplicate headline
                        import re as _re
                        # Try to remove the full bold-headline block
                        _dup_escaped = _re.escape(dup_headline)
                        _pattern = _re.compile(
                            r'\n[^\n]*\*\*' + _dup_escaped + r'\*\*[^\n]*(?:\n(?![#\n━*])[^\n]*)*',
                            _re.IGNORECASE,
                        )
                        clean_digest_new = _pattern.sub('', clean_digest)
                        if clean_digest_new != clean_digest:
                            logger.info(
                                "Stripped 100%% duplicate headline from podcast digest: '%s'",
                                dup_headline[:60],
                            )
                            clean_digest = clean_digest_new

            # NOTE: the value computed here is SUPERSEDED — run_generation_phase
            # derives its own effective_hook and returns it below, overwriting
            # this one. What survives is the operator warning in the
            # topic-driven branch, which is why the block is kept. Do not add
            # consumers of this local; read the returned value instead.
            if hook:
                effective_hook = hook
            elif _topic_driven:
                # Topic-driven runs (narrative mode + deep dives) shouldn't fall
                # back to a news framing. The hook is the topic title (or show
                # name) so the LLM has something concrete to anchor the opening
                # to. Logged as a warning so the operator can investigate why
                # digest hook extraction returned empty for a topic-driven run.
                _topic = _active_topic or {}
                effective_hook = (_topic.get("title") if isinstance(_topic, dict)
                                  else "") or config.name
                logger.warning(
                    "Topic-driven run for %s has no extractable hook — using "
                    "topic title (%r) as the {hook} fallback. Investigate the "
                    "digest output if this happens repeatedly.",
                    config.slug, effective_hook,
                )
            else:
                effective_hook = (
                    f"Here's what's making news in the {config.name} world today."
                )

            # The show's host name. Used downstream to strip stray
            # "Patrick:" speaker prefixes from the generated script — the
            # one thing the removed block below produced that anything
            # actually read.
            from engine.intros import get_show_host

            host = (getattr(config.publishing, "host_name", None)
                    or get_show_host(args.show))

            # NOTE: this is where a second, DEAD copy of the podcast
            # template variables used to be built (removed 2026-07-30).
            # It computed intro lines, closing blocks, the cold-open and
            # delivery specs into a `pod_vars` dict that was never passed
            # to run_generation_phase — the live path rebuilds its own in
            # engine/pipeline.py. Two production bugs shipped from wiring
            # a value into the discarded copy: the DP Pod Ep001 truncated
            # closing, and `KeyError: 'cold_open_spec'` taking down every
            # show on 2026-07-30. Podcast prompt variables belong in
            # engine/pipeline.py:run_generation_phase. Anything a show
            # needs to inject reaches it via `extra_context`.

            # === Generation Phase ===
            from engine.pipeline import run_generation_phase
            x_thread, podcast_script, episode_chapters, effective_hook = run_generation_phase(
                config,
                episode_num=episode_num,
                today_str=today_str,
                hook=hook,
                x_thread=x_thread,
                extra_context=extra_context,
                template_vars=template_vars,   # pass the rich dict built earlier (news, tracker summaries, hook data, etc.)
                args=args,
                tracker=tracker if 'tracker' in locals() else None,
                # The podcast-only digest copy (cleanup + Sunday weekly-
                # summary segment + duplicate-headline strip). Wired
                # 2026-07-31 at operator request — previously computed
                # above and read by nothing (see the block's history
                # comment). Audio-affecting: changes the digest every
                # podcast prompt receives (landmine #17 — A/B-listen).
                podcast_digest=(clean_digest
                                if 'clean_digest' in locals() else ""),
            )
            # Which path wrote the script: "combined" (one call with the
            # digest), "two_pass" (the script call), "combined_stale" (a
            # combined script was written but the digest was regenerated
            # afterwards, so the script call ran). Read this beside the
            # script density audit on the first slates after Sep 12 2026.
            # A pinned model that fell back (engine.generator.
            # switch_to_network_default) is recorded, so a model experiment
            # that never ran cannot be read as one that did.
            _pinned = getattr(config.llm, "_pinned_model", "")
            if _pinned:
                metrics.record("llm_model_pinned", _pinned)
                metrics.record("llm_model_fallback",
                               getattr(config.llm, "_model_fallback_reason", "") or "fallback")
            # Pinned-model resilience (Sep 24 2026): same-model retries and
            # how many recovered; the streamed digest's time to first token;
            # the pre-flight ping's wall time. Consumers: the dashboard's
            # llm_pinned_fallback_share_7d / llm_pinned_recovered_7d and the
            # model-trial report.
            for _rk, _mk in (("_pinned_retries", "llm_pinned_retries"),
                             ("_pinned_recovered", "llm_pinned_recovered"),
                             ("_last_digest_ttft_s", "llm_digest_ttft_s"),
                             ("_preflight_ping_s", "llm_preflight_ping_s")):
                _rv = getattr(config.llm, _rk, None)
                if _rv is not None:
                    metrics.record(_mk, _rv)
            # Slow-call alarm (Nov 25 2026): the slowest completed LLM call of
            # the run so far and how many passed the absolute alarm. Consumers:
            # scripts/model_trial_report.py and the run log's annotation.
            try:
                from engine.generator import slow_call_stats as _slow_call_stats
                _scs = _slow_call_stats()
                if _scs.get("slowest_s") is not None:
                    metrics.record("llm_slowest_call_s", _scs["slowest_s"])
                    metrics.record("llm_slow_call_alarms", _scs.get("alarms", 0))
            except Exception:  # noqa: BLE001 - a metric never costs an episode
                pass
            metrics.record(
                "combined_generation",
                (template_vars or {}).pop("_generation_path", None)
                or ("requested" if (template_vars or {}).get("_combined_podcast_prompt") else "off"),
            )
            template_vars.pop("_combined_podcast_prompt", None)
            _script_stage_s = (template_vars or {}).pop("_script_stage_s", None)
            if _script_stage_s is not None:
                metrics.record_stage("generate_podcast_script", _script_stage_s)

            if getattr(config, "reading_copy", False) and podcast_script:
                from engine.reading_copy import years_as_said
                podcast_script = years_as_said(podcast_script, clean_digest)

            # Strip mode, script side: every script sentence that tells a
            # digest sentence the gate removed goes too (the digest and the
            # script are written from the same facts, so the script carries
            # the unverified sentence in its own words).
            if _si_stripped_sentences and podcast_script and _si_mod is not None:
                try:
                    podcast_script, _n_script_stripped = _si_mod.strip_script_sentences(
                        podcast_script, _si_stripped_sentences,
                    )
                    metrics.record("source_integrity_script_stripped_sentences",
                                   _n_script_stripped)
                    if _n_script_stripped:
                        logger.warning(
                            "Stripped %d script sentence(s) telling digest "
                            "sentences the source-integrity gate removed",
                            _n_script_stripped,
                        )
                except Exception as _ss_exc:  # noqa: BLE001
                    logger.warning("Script-side strip failed (non-fatal): %s", _ss_exc)

            # 8b. Podcast script length check — two-tier gate.
            #     Hard floor (true garbage): abort only when clearly broken.
            #     Soft floor (below target): warn but continue — a shorter fresh
            #     episode is better than no episode.
            _TARGET_WORDS = getattr(config.llm, "min_podcast_words", 1000) or 1000
            # Hard floor is the larger of (a) the per-show absolute
            # floor and (b) 40% of the target word count. Per-show
            # absolute floor defaults to 600 (the network-wide tuning
            # for the news-show shape). Specialist shows with a
            # thinner content surface (env_intel) override it lower
            # so a narrow-news-day episode at ~500 words ships
            # instead of being treated as broken output.
            _FLOOR_FIELD = getattr(config.llm, "min_podcast_word_floor", 600) or 600
            _HARD_FLOOR = max(_FLOOR_FIELD, int(_TARGET_WORDS * 0.4))
            # Below this we skip rather than publish a clearly thin episode.
            # engine.generator.publication_floor owns the rule (60 % of the
            # target unless the show sets llm.min_podcast_publish_words),
            # so this gate and the generator's retry bands cannot drift.
            from engine.generator import publication_floor as _publication_floor
            _SOFT_FLOOR = max(
                _HARD_FLOOR,
                _publication_floor(
                    _TARGET_WORDS,
                    int(getattr(config.llm, "min_podcast_publish_words", 0) or 0),
                ),
            )
            _script_word_count = len(podcast_script.split())
            if _script_word_count < _HARD_FLOOR:
                logger.warning(
                    "Podcast script too thin after dedup + retries (%d words, hard floor %d) — "
                    "skipping episode for today (fresh material was insufficient for a full show).",
                    _script_word_count, _HARD_FLOOR,
                )
                # Write skip marker so daily review treats this as intentional thin-day skip
                # rather than a crash (consistent with min_articles_skip and other content gates).
                try:
                    marker_path = digests_dir / f".skip_{today.strftime('%Y%m%d')}.json"
                    marker_path.parent.mkdir(parents=True, exist_ok=True)
                    marker_data = {
                        "date": today.isoformat(),
                        "show": config.slug,
                        "show_name": config.name,
                        "reason": "podcast_script_too_thin",
                        "detail": (
                            f"Script only {_script_word_count} words after all dedup, "
                            f"validation, and length retries (hard floor {_HARD_FLOOR}). "
                            f"Insufficient fresh synthesizable material on this cycle."
                        ),
                        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        "word_count": _script_word_count,
                        "hard_floor": _HARD_FLOOR,
                    }
                    from engine.skip_retry import write_skip_marker
                    write_skip_marker(marker_path, marker_data)
                    logger.info("Skip marker written for thin podcast script: %s", marker_path.name)
                except Exception as exc:
                    logger.warning("Failed to write thin-script skip marker: %s", exc)
                save_usage(tracker, digests_dir)
                sys.exit(2)  # Graceful skip (like insufficient articles) so matrix job stays green for other shows.
            elif _script_word_count < _SOFT_FLOOR:
                logger.warning(
                    "Podcast script too thin for publication (%d words, soft floor %d) — "
                    "skipping episode (better to have a documented skip than a rushed, low-value episode).",
                    _script_word_count, _SOFT_FLOOR,
                )
                try:
                    marker_path = digests_dir / f".skip_{today.strftime('%Y%m%d')}.json"
                    marker_path.parent.mkdir(parents=True, exist_ok=True)
                    marker_data = {
                        "date": today.isoformat(),
                        "show": config.slug,
                        "show_name": config.name,
                        "reason": "podcast_script_too_thin",
                        "detail": (
                            f"Script only {_script_word_count} words (publication floor {_SOFT_FLOOR}). "
                            f"Episode would have been too thin/rushed to publish."
                        ),
                        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        "word_count": _script_word_count,
                        "soft_floor": _SOFT_FLOOR,
                    }
                    from engine.skip_retry import write_skip_marker
                    write_skip_marker(marker_path, marker_data)
                    logger.info("Skip marker written for thin podcast script: %s", marker_path.name)
                except Exception as exc:
                    logger.warning("Failed to write thin-script skip marker: %s", exc)
                save_usage(tracker, digests_dir)
                sys.exit(2)
            elif _script_word_count < _TARGET_WORDS:
                logger.warning(
                    "Podcast script below target (%d words, target %d) — "
                    "continuing with shorter episode (fresh > long).",
                    _script_word_count, _TARGET_WORDS,
                )
                metrics.record("script_below_target", True)
            # Always log the raw word count + target so post-hoc audits can
            # validate calibration without grepping workflow logs. The May
            # 2026 Phase-3 recalibration was hard to validate post-merge
            # because only the boolean was preserved; the raw counts now
            # let us compute the actual/target ratio over time.
            metrics.record("podcast_script_word_count", _script_word_count)
            metrics.record("podcast_script_target_words", _TARGET_WORDS)
            # Nov 14 2026: the stated ceiling (llm.max_podcast_words) is
            # recorded, never enforced here — no trim, no retry.
            _CEILING_WORDS = int(getattr(config.llm, "max_podcast_words", 0) or 0)
            if _CEILING_WORDS:
                metrics.record("podcast_script_ceiling_words", _CEILING_WORDS)
                metrics.record("script_over_ceiling", _script_word_count > _CEILING_WORDS)
                if _script_word_count > _CEILING_WORDS:
                    logger.warning(
                        "Podcast script above its ceiling (%d words, ceiling %d)",
                        _script_word_count, _CEILING_WORDS,
                    )
            # Model-era stamps (2026-08-19): the RENDER_LOOK_VERSION pattern
            # applied to LLMs — per-episode model ids so analytics can
            # segment length/LV/retention/cost by model era instead of
            # arguing from memory (the grok-4.6 staged trial made episodes
            # split-model, which the credit file's single label can't show).
            metrics.record("llm_digest_model", config.llm.model)
            # The model that SERVED the script call, not the configured one
            # (Oct 5 2026): a script-stage override that falls back records
            # the fallback here, so an A/B arm that never ran cannot read as
            # one that did. Combined generation makes no script call — the
            # configured model wrote it in the digest call.
            metrics.record(
                "llm_script_model",
                getattr(config.llm, "_script_model_served", "")
                or getattr(config.llm, "podcast_model", "") or config.llm.model,
            )
            _script_fb = getattr(config.llm, "_script_model_fallback", "")
            if _script_fb:
                metrics.record("llm_script_model_fallback", _script_fb)

            # 8c. Pre-TTS duration estimate — skip obviously doomed episodes before
            #     burning TTS credits.  ~150 words/minute for podcast speech.
            #     Use a 70% margin to avoid false positives (the audio gate at
            #     step 10 remains the final authority).
            _min_audio = config.min_audio_duration
            if _min_audio:
                _estimated_duration = _script_word_count / 150.0 * 60.0
                if _estimated_duration < _min_audio * 0.7:
                    logger.error(
                        "Script too short for minimum duration: ~%.0fs estimated "
                        "vs %ds minimum (%d words at ~150 wpm). Aborting before TTS.",
                        _estimated_duration, _min_audio, _script_word_count,
                    )
                    save_usage(tracker, digests_dir)
                    sys.exit(1)

            # Deep-dive episodes: NOW that the script has cleared the thin-script
            # gate (8b) and the pre-TTS duration gate (8c), mark the topic
            # produced in the deep-dive queue. Done here (not before generation)
            # so a skipped deep dive never burns its queue slot — a ``when: next``
            # entry that skipped on a thin script will correctly fire again.
            if is_deep_dive and deep_dive_topic:
                try:
                    from engine.topic_queue import mark_topic_produced
                    _dd_queue = PROJECT_ROOT / config.deep_dive.queue_file
                    mark_topic_produced(
                        _dd_queue,
                        topic_id=deep_dive_topic.get("id", ""),
                        episode_num=episode_num,
                        produced_date=today.isoformat(),
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Failed to mark deep-dive topic as produced (non-fatal): %s",
                        exc,
                    )

            # Update Content Lake with podcast script (non-fatal)
            if _lake_record is not None:
                try:
                    from engine.content_lake import store_episode as _store_ep
                    _lake_record.podcast_script = podcast_script
                    _store_ep(_lake_record)
                    # Oct 23 2026: an item the re-store changed has no story
                    # id until it is assigned again.
                    from engine.content_lake import rebuild_story_ids as _rebuild_ids
                    _rebuild_ids(since=today.isoformat())
                except Exception as exc:
                    logger.warning("Content lake script update failed (non-fatal): %s", exc)

            # Clean podcast script: strip speaker prefixes and stage directions
            # (dialogue-mode shows keep their real DAN:/PATRICK: turn labels)
            podcast_script = _clean_podcast_script(
                podcast_script, host_name=host,
                dialogue_mode=config.tts.dialogue_mode,
            )

            # TST-specific branding normalization for the opening welcome.
            # The model occasionally still mangles the exact required phrasing
            # ("Tesla Shorts Time Daily", canonical "Tesla never sleeps..." line)
            # even with strong prompt rules. This post-processing makes it
            # bulletproof for the spoken intro.
            if args.show == "tesla":
                podcast_script = _normalize_tst_opening(podcast_script)

            # Defensive scrub: drop raw "Source:" / "Источник:" scaffold
            # lines BEFORE pronunciation — FP Ep059 voiced "Сорс MoneySense…"
            # because a digest "Source:" line reached TTS.
            podcast_script = _strip_source_scaffold_lines(podcast_script)

            # Dec 8 2026: a Russian script names an outlet by its NAME, never
            # its web address (Olya read "kalkine.ca" as "колкаин.c" on
            # Finansy Prosto Ep095; engine/spoken_outlets.py).
            try:
                from engine.spoken_outlets import applies_to, speak_outlet_names
                if applies_to(getattr(config.tts, "language_code", "")):
                    podcast_script, _outlets_n = speak_outlet_names(podcast_script)
                    metrics.record("spoken_outlet_domains_named", _outlets_n)
            except Exception as _out_exc:  # noqa: BLE001 — never block a run
                logger.warning("spoken outlet naming failed (non-fatal): %s", _out_exc)

            # Listener noise (Oct 10 2026): engagement counts and post
            # metadata, plus a closing-price TAPE read aloud — two or more
            # consecutive closes for different companies (MAG 7 read all
            # seven on 3 of 18 episodes despite "never read The Tape"). One
            # price inside a story is untouched. Network-wide.
            try:
                from engine.listener_noise import (
                    strip_engagement_noise, strip_price_tape)
                podcast_script, _noise_s = strip_engagement_noise(podcast_script)
                podcast_script, _tape_s = strip_price_tape(podcast_script)
                if _noise_s or _tape_s:
                    logger.info("Removed %d engagement/post-metadata and %d "
                                "price-tape sentence(s) from the script",
                                _noise_s, _tape_s)
                metrics.record("script_listener_noise_removed", _noise_s)
                metrics.record("script_price_tape_removed", _tape_s)
            except Exception as _noise_exc:  # noqa: BLE001
                logger.warning("Script listener-noise filter failed "
                               "(non-fatal): %s", _noise_exc)

            # Nov 10 2026: "<Outlet> is the source for …" is cut on every
            # show, not only the absence-filter shows (network review
            # 2026-11-05, P0 #1). Attribution on a fact stays.
            try:
                from engine.absence_sentences import strip_sourcing_clauses
                podcast_script, _src_cut = strip_sourcing_clauses(podcast_script)
                if _src_cut:
                    logger.info("Cut %d sourcing clause(s) from the script", _src_cut)
                metrics.record("script_sourcing_clauses_cut", _src_cut)
            except Exception as _src_exc:  # noqa: BLE001
                logger.warning("Script sourcing-clause cut failed (non-fatal): %s",
                               _src_exc)

            # Dec 17 2026: a narrative show's script read its research list's
            # bookkeeping aloud ("Source 5 records ...", a paragraph on why no
            # ratio could be computed) on 26 of 60 FPD/UC episodes. Removed
            # or renamed in code (engine/narrative_meta.py).
            if getattr(config, "narrative_mode", False):
                try:
                    from engine.narrative_meta import strip_source_bookkeeping
                    podcast_script, _book_n = strip_source_bookkeeping(podcast_script)
                    if _book_n:
                        logger.info("Removed or renamed %d source-bookkeeping "
                                    "sentence(s) in the script", _book_n)
                    metrics.record("script_source_bookkeeping_removed", _book_n)
                except Exception as _book_exc:  # noqa: BLE001
                    logger.warning("Source-bookkeeping strip failed (non-fatal): %s",
                                   _book_exc)

            # Same absence-sentence filter as the digest (opt-in): the
            # script stage writes its own ("Current reporting supplies no
            # release date for the redesign." — MAG 7 Ep1).
            if getattr(config, "absence_sentence_filter", False):
                try:
                    from engine.absence_sentences import strip_absence_sentences
                    podcast_script, _absent_s = strip_absence_sentences(podcast_script)
                    if _absent_s:
                        logger.info("Removed %d absence sentence(s) from the script",
                                    _absent_s)
                    metrics.record("script_absence_sentences_removed", _absent_s)
                except Exception as _abs_exc:  # noqa: BLE001
                    logger.warning("Script absence-sentence filter failed "
                                   "(non-fatal): %s", _abs_exc)

            if getattr(config, "host_experience_filter", False):
                try:
                    from engine.host_experience import strip_host_experience
                    podcast_script, _host_s = strip_host_experience(
                        podcast_script,
                        mode=getattr(config, "host_experience_mode", "frames"))
                    if _host_s:
                        logger.info("Removed %d host-experience sentence(s) from the script",
                                    _host_s)
                    metrics.record("script_host_experience_removed", _host_s)
                except Exception as _host_exc:  # noqa: BLE001
                    logger.warning("Script host-experience filter failed "
                                   "(non-fatal): %s", _host_exc)

            # Final near-duplicate strip (July 16 2026): SpaceX Ep034 spoke
            # its entire ~8-sentence Engineering Deep Dive TWICE verbatim —
            # once inside the lead story and again at the deep-dive slot.
            # The July-2 dedup only covered expansion-RETRY output; digest-
            # level story-vs-deep-dive duplication reached TTS untouched.
            # Same conservative strip (>=8-word sentences, 0.85 similarity,
            # first occurrence kept) on the FINAL script. Correctness strip:
            # removes only near-verbatim repetition that shipped as audio.
            from engine.generator import _dedup_expansion_sentences
            podcast_script, _final_dups = _dedup_expansion_sentences(
                podcast_script, min_words=8,
            )
            if _final_dups:
                logger.warning(
                    "Final-script dedup removed %d near-duplicate "
                    "sentence(s) before TTS (SpaceX Ep034 class — "
                    "story vs deep-dive digest duplication)", _final_dups,
                )
                metrics.record("final_script_dup_sentences_removed",
                               _final_dups)

            # Weekly-summary effectiveness check (July 16 2026): on both
            # July Sundays every opted-in show recorded
            # ``weekly_summary_segment: True`` yet ZERO week-in-review
            # language aired — the LLM ignored the appended instruction
            # block while telemetry claimed success. Detect whether the
            # generated script actually contains recap language and record
            # the honest metric (warning only — enforcing the beat via
            # regen is a prompt-level change behind the A/B gate).
            if include_weekly_summary and _summary_segment:
                _week_lang_re = re.compile(
                    r"\b(?:this (?:past )?week|week in review|"
                    r"(?:over )?the (?:past|last) (?:seven days|week)|"
                    r"spent the week|across the week|"
                    r"earlier this week|looking back at the week|"
                    r"what you (?:may have|might have|might've) missed)\b",
                    re.IGNORECASE,
                )
                _segment_aired = bool(_week_lang_re.search(podcast_script))
                metrics.record("weekly_summary_segment_effective",
                               _segment_aired)
                if not _segment_aired:
                    logger.warning(
                        "Weekly-summary segment was appended to the digest "
                        "but NO week-in-review language appears in the "
                        "generated script — the LLM ignored the instruction "
                        "block (silent no-op class, Jul 5/12 Sundays)."
                    )

            # Snapshot the READER transcript BEFORE pronunciation transforms
            # (number→words, acronym letter-spelling, etc.). Blog/RSS must
            # publish canonical spelling — pronunciation maps are for TTS only
            # (June 2026 M&A "koo-dah" leak class). Written below alongside
            # *_tts.txt after the final clean passes.
            from engine.utils import strip_speech_tags as _strip_tags_for_reader
            reader_script = _strip_tags_for_reader(podcast_script)

            # Source-integrity lint on the SPOKEN script (Aug 2026). The
            # digest gate above vetted the canonical text, but the script
            # stage can invent citation-shaped provenance of its own. A
            # shape here is covered if a verified ledger claim covers it OR
            # the same construction already appears in the gated digest
            # (paraphrase of vetted material). Runs on the reader snapshot
            # (canonical spelling — pronunciation transforms would break
            # matching), before any TTS spend.
            if _si_gate is not None and _si_mod is not None:
                try:
                    _script_shapes = _si_mod.lint_uncovered_shapes(
                        reader_script, _si_gate.verified_claims,
                    )
                    _digest_shapes = {
                        f["match"].lower()
                        for f in _si_mod.find_citation_shapes(x_thread)
                    }
                    _script_uncovered = [
                        f for f in _script_shapes
                        if f["match"].lower() not in _digest_shapes
                    ]
                    metrics.record(
                        "source_integrity_script_uncovered",
                        len(_script_uncovered))
                    if _script_uncovered:
                        for _u in _script_uncovered:
                            logger.error(
                                "Script invented citation shape %r in: %s",
                                _u.get("match"), _u.get("sentence"))
                        if getattr(_si_cfg, "enforce", False) and _si_on_failure == "strip":
                            # Strip mode: the invented sentence leaves the
                            # script; the episode ships without it.
                            _before_n = len(_script_uncovered)
                            podcast_script, _n_lint_stripped = _si_mod.remove_sentences(
                                podcast_script,
                                [u.get("sentence", "") for u in _script_uncovered],
                                protect_headers=False,
                            )
                            metrics.record(
                                "source_integrity_script_uncovered_stripped",
                                len(_n_lint_stripped))
                            if len(_n_lint_stripped) < _before_n:
                                logger.error(
                                    "Source-integrity script lint FAILED — %d "
                                    "invented citation shape(s) could not be "
                                    "stripped from the script. Aborting before "
                                    "TTS.", _before_n - len(_n_lint_stripped),
                                )
                                save_usage(tracker, digests_dir)
                                sys.exit(1)
                            print(
                                "::warning::Script-stage citation shapes "
                                f"stripped ({len(_n_lint_stripped)}) for "
                                f"{config.name}"
                            )
                        elif (getattr(_si_cfg, "enforce", False)
                              and _si_on_failure != "flag"):
                            logger.error(
                                "Source-integrity script lint FAILED — %d "
                                "citation-shaped assertion(s) appear in the "
                                "script with no verified claim and no "
                                "counterpart in the gated digest. Aborting "
                                "before TTS.", len(_script_uncovered),
                            )
                            save_usage(tracker, digests_dir)
                            sys.exit(1)
                        elif getattr(_si_cfg, "enforce", False):
                            # Flag mode (Oct 1 2026): the episode publishes;
                            # the invented shape is on the record, never a
                            # lost day.
                            print(
                                "::warning::Script-stage citation shapes "
                                f"uncovered ({len(_script_uncovered)}) for "
                                f"{config.name} — flag mode, published "
                                "with the count on the record"
                            )
                        print(
                            "::warning::Script-stage citation shapes "
                            f"uncovered ({len(_script_uncovered)}) for "
                            f"{config.name} — shadow mode, shipping anyway"
                        )
                except SystemExit:
                    raise
                except Exception as _sl_exc:  # noqa: BLE001
                    logger.warning(
                        "Script-stage source lint errored (non-fatal): %s",
                        _sl_exc,
                    )

            # Apply pronunciation fixes
            podcast_script = _apply_pronunciation(podcast_script, args.show)

            # Lightweight Listener Value Score (automated pre-TTS quality gate)
            # Scores the final script on dimensions that correlate with listener retention:
            # memory/narrative continuity, concrete value, and overall engagement potential.
            try:
                from engine import listener_value_scorer
                score_result = listener_value_scorer.score_script(
                    podcast_script,
                    show_slug=args.show,
                    memory_blocks=template_vars,  # passes the injected memory context
                    target_words=getattr(config.llm, "min_podcast_words", 0) or 0,
                )
                logger.info(
                    "Listener Value Score for %s Ep%d: %.1f/10 (narrative: %.1f, value: %.1f, engagement: %.1f)",
                    args.show, episode_num,
                    score_result.get("overall", 0),
                    score_result.get("narrative_continuity", 0),
                    score_result.get("listener_value", 0),
                    score_result.get("engagement_potential", 0)
                )
                if score_result.get("overall", 10) < \
                        listener_value_scorer.REVIEW_THRESHOLD:
                    logger.warning(
                        "Listener Value Score below threshold (%.1f). Consider review before publishing. "
                        "Suggestions: %s",
                        score_result.get("overall", 0),
                        score_result.get("suggestions", "See full score output")
                    )
                # Record for later analysis
                metrics.record("listener_value_overall", round(score_result.get("overall", 0), 1))
            except Exception as exc:
                logger.debug("Listener value scoring skipped (non-fatal): %s", exc)

            # Item 4: hard per-episode TTS char cap (checked after final script clean,
            # before any synthesis work). 0 = disabled (current default for all shows).
            max_per_tts = getattr(config, "max_tts_chars_per_episode", 0) or 0
            if max_per_tts > 0 and len(podcast_script or "") > max_per_tts:
                logger.error(
                    "Per-episode TTS cap exceeded for %s Ep%d: %d chars > limit %d — aborting before synthesis",
                    config.slug, episode_num, len(podcast_script or ""), max_per_tts
                )
                raise SystemExit("TTS per-episode cap exceeded")

            # Post-pronunciation cleanup: strip metadata that survived in word form
            # (e.g. "(Word count: two thousand four hundred seventy-eight)" after
            # number-to-words conversion made it invisible to earlier regex passes)
            podcast_script = _strip_post_pronunciation_artifacts(podcast_script)

            # Repair known phonetic garbles the LLM occasionally writes
            # despite the prompt ban ("nassa" shipped in FF Ep096's blog
            # transcript) — runs before TTS/blog/RSS see the script.
            from engine.utils import fix_phonetic_garbles
            podcast_script = fix_phonetic_garbles(podcast_script)

            # Density audit (Sep 5 2026): digest-verbatim share, repeated
            # numeric facts, filler-shape sentences, hook restatement —
            # recorded as metrics and annotated, never blocking. This is
            # the number the next review scores the prompt pass against.
            _audit_podcast_script(podcast_script, x_thread, hook, config, metrics)

            # Russian-show date Russification — operator caught (Финансы
            # Просто Ep32, May 6 2026) the LLM emitting English-form dates
            # like "May sixth, twenty twenty-six" inside otherwise-Russian
            # sentences. Grok TTS reads the English literally with the
            # Russian voice, which sounds awful. Helper is idempotent and
            # narrowly targeted so it's safe to run on every Russian script.
            if args.show in ("finansy_prosto", "privet_russian"):
                from engine.russian_text import russify_english_dates
                podcast_script = russify_english_dates(podcast_script)

            # Sponsor read (Dec 8 2026, engine.sponsors): a booked sponsor's
            # verbatim read in its own slot, after the closing and before the
            # AI disclosure, never inside a story. "" unless a booking lists
            # the ``spoken`` surface, which waits for a listen (landmine #17).
            try:
                from engine.sponsors import spoken_read as _sponsor_read
                _sp_read = _sponsor_read(
                    config.slug, episode_num, on=today,
                    language=str(getattr(config.tts, "language_code", "") or "en"))
            except Exception as _sp_exc:  # noqa: BLE001 — a read never breaks a run
                logger.warning("Sponsor read failed (non-fatal): %s", _sp_exc)
                _sp_read = ""
            if _sp_read and _sp_read not in podcast_script:
                if config.tts.dialogue_mode:
                    _sp_read = (
                        f"{(config.publishing.host_name or 'PATRICK').upper()}: "
                        f"{_sp_read}"
                    )
                podcast_script = podcast_script.rstrip() + "\n\n" + _sp_read
                logger.info("Sponsor read placed (%d chars)", len(_sp_read))

            # Append AI disclosure at the end of the episode (localized for
            # the Russian shows — an English sentence on the Russian voice
            # was the worst audio moment of every FP/PR episode).
            _disclosure = _spoken_disclosure(config, args.show)
            if config.tts.dialogue_mode:
                # Two voices spoke, so the disclosure is plural ("our
                # voices"), and unlabeled text inherits the previous
                # speaker's voice — make it explicitly the host's line.
                _disclosure = (
                    f"{(config.publishing.host_name or 'PATRICK').upper()}: "
                    f"{_disclosure}"
                )
            podcast_script = podcast_script.rstrip() + "\n\n" + _disclosure
            # MIT Ep159 (2026-09-03) spoke the gallery plug twice — once
            # inside the closing and again after the disclosure. Whatever
            # path duplicates a tail line, the audio must not.
            podcast_script = _collapse_duplicate_tail_lines(podcast_script)

            # Parse chapter markers from the cleaned script (before TTS).
            # Pass the digest's clean per-story headlines so the
            # auto-segment fallback titles chapters with real headlines
            # instead of mid-sentence spoken fragments.
            from engine.chapters import parse_chapters
            try:
                from engine.grok_imagine import extract_story_headlines as _ch_heads
                _chapter_headlines = _ch_heads(x_thread or "", max_count=12)
            except Exception:
                _chapter_headlines = []
            episode_chapters = parse_chapters(
                podcast_script,
                config.chapters.section_markers,
                show_name=config.name,
                story_headlines=_chapter_headlines,
                digest_text=x_thread or "",
                known_sections_only=getattr(
                    config.chapters, "known_sections_only", False),
                lead_title=lead_chapter_title,
            ) if config.chapters.enabled and config.chapters.section_markers else []

            # Oct 16 2026 publish-time guards (claims audit). Same-day
            # correction: a guard stops a run only HERE, before anything is
            # synthesised or published, and only as a clean skip. A news
            # episode with no Sources at all is skipped; a chapter problem
            # is recorded and warned — chapters are metadata and never cost
            # an episode (Oct 8 2026). The first version also exited at the
            # blog step, after the R2 upload, the feed and YouTube, which
            # leaves a published episode that nothing commits.
            from engine.publish_guards import check_publish_guards
            _hook_for_guard = ""
            try:
                from engine.blog import extract_blog_metadata as _ebm
                _hook_for_guard = (_ebm(x_thread or "", config.slug, "") or {}).get("hook") or ""
            except Exception:
                _hook_for_guard = ""
            # Previous episode digest (for counterpoint-reuse guard). Best-effort.
            _prev_digest_md = ""
            try:
                _prev_eps = sorted(
                    digests_dir.glob("*_Ep*_*.md"),
                    key=lambda p: p.name,
                )
                _prev_eps = [p for p in _prev_eps if "_claims" not in p.name]
                for _pp in reversed(_prev_eps):
                    _pm = re.search(r"_Ep(\d{1,4})_", _pp.name)
                    if _pm and int(_pm.group(1)) < int(episode_num):
                        _prev_digest_md = _pp.read_text(encoding="utf-8")
                        break
            except Exception:
                _prev_digest_md = ""
            _guard_fails = check_publish_guards(
                config=config,
                digest_md=x_thread or "",
                chapters=episode_chapters,
                hook=_hook_for_guard,
                previous_digest_md=_prev_digest_md,
            )
            _src_guard = [f for f in _guard_fails if "no Sources" in f]
            _chapter_guard = [f for f in _guard_fails if "no Sources" not in f]
            if _chapter_guard:
                for _gf in _chapter_guard:
                    logger.warning("::warning::Publish guard (chapters): %s", _gf)
                metrics.record("publish_guard_chapter_warnings", _chapter_guard)
            if _src_guard:
                for _gf in _src_guard:
                    logger.error("Publish guard: %s", _gf)
                metrics.record("publish_guard_blocked_no_sources", 1)
                save_usage(tracker, digests_dir)
                _skip_episode("publish_guard_no_sources", _src_guard[0])

            # Final defense-in-depth: strip any speaker prefixes that survived
            # all prior cleaning passes.  This catches edge cases where the LLM
            # output format, retry expansion, or paragraph breaking unexpectedly
            # places a prefix at a line/sentence start.
            # Dialogue-mode shows skip this entirely — their DAN:/PATRICK:
            # labels ARE the synthesis routing and must reach engine.tts_dialogue.
            import re as _re
            if not config.tts.dialogue_mode:
                for _pfx in ("Host:", f"{host}:", "Patrick:", "Ведущая:", "Ведущий:", "Narrator:", "Speaker:"):
                    _esc = _re.escape(_pfx)
                    podcast_script = _re.sub(r"^" + _esc + r"\s*", "", podcast_script, flags=_re.MULTILINE)
                    podcast_script = _re.sub(r"(?<=[.!?])\s+" + _esc + r"\s*", " ", podcast_script)
            podcast_script = _re.sub(r"\n{3,}", "\n\n", podcast_script).strip()

            # Spoken-URL tripwire (MAB Ep081 read a Reddit permalink on air):
            # warn loudly + record a metric when the final script contains a
            # spoken-form URL ("reddit dot com/r/…"). Detection only — the
            # content is NOT rewritten (that's an A/B-gated editorial change).
            _spoken_url_count = _count_spoken_urls(podcast_script)
            if _spoken_url_count:
                logger.warning(
                    "Final script contains %d spoken URL pattern(s) "
                    "('X dot com…') — the prompt's spoken-URL ban failed; "
                    "content left unchanged (rewrite is A/B-gated)",
                    _spoken_url_count,
                )
            try:
                metrics.record("spoken_url_count", _spoken_url_count)
            except Exception:  # noqa: BLE001 — tripwire must never break a run
                pass

            # Strip [VERIFY: ...] editorial flags before ANY public surface.
            # The prompts promise flags are "stripped before production";
            # nothing did — and the first flag offshore_north ever produced
            # (correctly marking a stale acquisition date, 2026-08-17) was
            # spoken on air. The digest .md keeps its flags as the editorial
            # record; the spoken script, tts.txt, and reader must not.
            from engine.utils import strip_verify_flags as _strip_verify
            podcast_script, _verify_flags = _strip_verify(podcast_script)
            for _vf in _verify_flags:
                logger.warning(
                    "::warning::Editorial flag stripped from spoken script "
                    "(review the digest/logs): %s", _vf,
                )
            try:
                metrics.record("verify_flags_stripped", len(_verify_flags))
            except Exception:  # noqa: BLE001 — tripwire must never break a run
                pass

            # Nov 25 2026 (engine/single_call_fit.py, operator pick 4a): a
            # script too long for one voice call loses the delivery wrap
            # (landmine #17). Opt-in per show: whole items come off the END
            # of the spoken Also Today run until the text fits; a script
            # that cannot be brought under the limit is left as it was.
            if (getattr(config.tts, "fit_single_call", False)
                    and not config.tts.dialogue_mode
                    and (config.tts.speech_wrap_open or config.tts.speech_wrap_close)):
                try:
                    from engine.single_call_fit import fit_single_call as _fit_call
                    from engine.tts import GROK_MAX_CHARS_PER_REQUEST as _GROK_MAX
                    from engine.tts import prepare_text_for_tts as _prep_tts
                    _fit_limit = min(
                        int(config.tts.max_chars or _GROK_MAX), _GROK_MAX,
                    ) - len(config.tts.speech_wrap_open or "") - len(config.tts.speech_wrap_close or "")
                    _fit = _fit_call(
                        podcast_script, x_thread or "", _fit_limit,
                        measure=lambda _t: len(_prep_tts(_t)),
                    )
                    podcast_script = _fit.script
                    metrics.record("single_call_fit", _fit.outcome)
                    metrics.record("single_call_fit_removed", _fit.removed)
                    metrics.record("single_call_fit_chars_before", _fit.chars_before)
                    metrics.record("single_call_fit_chars_after", _fit.chars_after)
                    if _fit.outcome == "trimmed":
                        logger.info(
                            "Single-call fit: %d of %d Also Today sentences removed "
                            "(%d -> %d chars, limit %d)", _fit.removed, _fit.run_items,
                            _fit.chars_before, _fit.chars_after, _fit_limit)
                    elif _fit.outcome != "fits":
                        logger.warning(
                            "::warning::Single-call fit: %s (%d chars, limit %d); "
                            "the script is unchanged and the delivery wrap will drop",
                            _fit.outcome, _fit.chars_before, _fit_limit)
                except Exception as exc:  # noqa: BLE001 — never costs an episode
                    logger.warning("Single-call fit skipped (non-fatal): %s", exc)

            # Oct 20 2026 (engine/story_tags.py): speech tags where a new
            # story starts — a breath opening its first line and, when the
            # probe has named one, a landing tag around the previous
            # story's last sentence — so the VOICE marks the change the way
            # a newsreader does. Same boundaries as the audio beat (9a);
            # the music cue under the beat is retired. Inserted here so the
            # committed *_tts.txt is exactly what was spoken.
            if (getattr(config.tts, "story_tags", False)
                    and not config.tts.dialogue_mode
                    and float(getattr(config.audio, "story_break_seconds", 0.0) or 0.0) > 0):
                try:
                    from engine.story_tags import tag_story_boundaries as _tag_stories
                    _tagged = _tag_stories(
                        podcast_script, x_thread or "",
                        open_tag=getattr(config.tts, "story_tag_open", "[breath]"),
                        close_tag=getattr(config.tts, "story_tag_close", ""),
                    )
                    podcast_script = _tagged.script
                    metrics.record("story_tags_boundaries", _tagged.boundaries)
                    metrics.record("story_tags_inserted", _tagged.opened)
                    metrics.record("story_tags_closed", _tagged.closed)
                    logger.info("Story tags: %d story starts, %d opened, %d closing sentences wrapped",
                                _tagged.boundaries, _tagged.opened, _tagged.closed)
                except Exception as exc:  # noqa: BLE001 — never costs an episode
                    logger.warning("Story tags skipped (non-fatal): %s", exc)

            # Oct 20 2026 (operator listen, the first slate with story
            # tags): a [breath] on this voice is far too prominent. No
            # breath-family tag reaches synthesis, whoever wrote it — the
            # model's own or any code path above.
            from engine.utils import strip_breath_tags as _strip_breaths
            podcast_script = _strip_breaths(podcast_script)

            # Save TTS-ready script for debugging pronunciation/intro issues
            from engine.utils import strip_lone_surrogates as _scrub
            tts_script_path = digests_dir / f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}_tts.txt"
            tts_script_path.write_text(_scrub(podcast_script), encoding="utf-8")
            logger.info("TTS script saved: %s", tts_script_path)

            # Reader/blog transcript — pre-pronunciation canonical text
            # (July 2026 improvements pack). Keeps blog/SEO free of TTS
            # respellings while *_tts.txt remains the synthesis source.
            try:
                # Replay the post-snapshot passes that are NOT pronunciation
                # transforms. The snapshot is taken before
                # ``_apply_pronunciation`` on purpose (that is the whole
                # point — no "koo-dah" on the blog), but everything after it
                # in the spoken path is either a correctness repair or a
                # formatting strip that the reader needs just as much:
                #
                #  * fix_phonetic_garbles repairs garbles the LLM WROTE
                #    ("An-thropic", "Tesla-rah-tee", "nassa") — those are in
                #    the pre-pronunciation text too, and shipping them to the
                #    blog is the exact leak that created the repair layer.
                #  * russify_english_dates fixes LLM-emitted English dates in
                #    otherwise-Russian scripts (FP/PR).
                #  * the speaker-prefix strip removes "Host:"/"Patrick:"
                #    labels that survived earlier cleaning.
                from engine.utils import fix_phonetic_garbles as _reader_garbles
                _reader_body = _reader_garbles(reader_script)
                if args.show in ("finansy_prosto", "privet_russian"):
                    from engine.russian_text import russify_english_dates as _ru_dates
                    _reader_body = _ru_dates(_reader_body)
                if not config.tts.dialogue_mode:
                    for _pfx in ("Host:", f"{host}:", "Patrick:", "Ведущая:",
                                 "Ведущий:", "Narrator:", "Speaker:"):
                        _esc = _re.escape(_pfx)
                        _reader_body = _re.sub(
                            r"^" + _esc + r"\s*", "", _reader_body,
                            flags=_re.MULTILINE)
                        _reader_body = _re.sub(
                            r"(?<=[.!?])\s+" + _esc + r"\s*", " ", _reader_body)
                _reader_body = _re.sub(r"\n{3,}", "\n\n", _reader_body).strip()
                # The reader snapshot predates the spoken-path VERIFY strip,
                # and the blog is public — same rule as the audio.
                _reader_body, _ = _strip_verify(_reader_body)

                # Append the same AI disclosure the spoken script carries,
                # stripped of speech tags, so the on-page transcript matches
                # the episode ending listeners hear.
                _reader_body = _reader_body.rstrip()
                # The sponsor read the audio carries, in the same place.
                try:
                    from engine.sponsors import spoken_read as _sponsor_read_r
                    _reader_sp = _sponsor_read_r(
                        config.slug, episode_num, on=today,
                        language=str(getattr(config.tts, "language_code", "") or "en"))
                except Exception:  # noqa: BLE001
                    _reader_sp = ""
                if _reader_sp and _reader_sp not in _reader_body:
                    _reader_body = _reader_body + "\n\n" + _reader_sp
                _reader_disclosure = _strip_tags_for_reader(
                    _spoken_disclosure(config, args.show)
                )
                if _reader_disclosure and _reader_disclosure not in _reader_body:
                    _reader_body = _reader_body + "\n\n" + _reader_disclosure
                reader_script_path = digests_dir / (
                    f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}_reader.txt"
                )
                reader_script_path.write_text(_scrub(_reader_body), encoding="utf-8")
                logger.info("Reader transcript saved: %s", reader_script_path)
            except Exception as _reader_exc:  # noqa: BLE001 — never block publish
                logger.warning("Reader transcript save failed (non-fatal): %s", _reader_exc)

            # 9. TTS — provider-aware (ElevenLabs default; Grok for Russian shows)
            tts_provider = (config.tts.provider or "elevenlabs").lower()
            tts_ready = False
            if tts_provider == "grok":
                api_key = (
                    os.getenv("GROK_API_KEY") or os.getenv("XAI_API_KEY") or ""
                ).strip()
                if not api_key:
                    logger.error("GROK_API_KEY (or XAI_API_KEY) not set. Skipping TTS.")
                else:
                    from engine.tts import synthesize  # noqa: F401 (import below)
                    # No fail-fast auth ping for Grok TTS — the same key drives
                    # the LLM stage which has already validated upstream. A bad
                    # key would have failed the digest run before we reached TTS.
                    tts_ready = True
            else:
                api_key = (os.getenv("ELEVENLABS_API_KEY") or "").strip()
                if not api_key:
                    logger.error("ELEVENLABS_API_KEY not set. Skipping TTS.")
                else:
                    from engine.tts import synthesize, validate_elevenlabs_auth
                    validate_elevenlabs_auth(api_key)
                    tts_ready = True

            if tts_ready:
                raw_mp3 = digests_dir / f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}_raw.mp3"
                logger.info("Synthesizing audio ...")
                t0 = time.monotonic()

                def _synthesize_raw_mp3() -> None:
                    """Synthesize ``podcast_script`` into ``raw_mp3`` — dialogue,
                    section or single-call, whichever the config selects.

                    A closure so the spoken-text gate (9a-gate below) can
                    re-run the EXACT same synthesis once when Whisper shows
                    the audio is not the script (Tesla Ep605, Sep 14 2026:
                    Grok's server-side normalizer spoke its own reasoning
                    for 45 s). The body is unchanged from the pre-closure
                    code; only the indentation moved."""
                    # Section-aware TTS: split at chapter boundaries and
                    # concatenate with transition stings between sections.
                    sting_path = None
                    if config.audio.transition_sting:
                        sting_path = PROJECT_ROOT / config.audio.transition_sting

                    # ``config.tts.use_section_tts`` is the network-wide opt-in.
                    # As of May 13 2026 the default is False — episodes are
                    # synthesised as a single Grok TTS call so the network-wide
                    # ``<fast>...</fast>`` wrap from ``_defaults.yaml`` is
                    # applied exactly once per episode (no chunk/section
                    # boundaries that could leak the tag aloud). See landmine
                    # #17 + the TTSConfig docstring.
                    use_section_tts = (
                        getattr(config.tts, "use_section_tts", True)
                        and not config.tts.dialogue_mode
                        and episode_chapters
                        and len(episode_chapters) >= 2
                        and sting_path
                    )

                    # Two-host dialogue synthesis (The DP Pod): route each
                    # speaker's turns to that speaker's Grok voice. Supersedes
                    # section-TTS (turn-level synthesis and per-section stings
                    # are incompatible) and never applies the speech wrap
                    # (per-turn wraps are the landmine-#17 leak shape).
                    use_dialogue_tts = (
                        config.tts.dialogue_mode and tts_provider == "grok"
                    )
                    if use_dialogue_tts:
                        from engine.tts_dialogue import (
                            dialogue_stats,
                            parse_dialogue_turns,
                            synthesize_dialogue,
                        )
                        _dlg_voices = config.tts.dialogue_voices or {}
                        _dlg_stats = dialogue_stats(podcast_script, _dlg_voices)
                        for _k, _v in _dlg_stats.items():
                            metrics.record(_k, _v)
                        if parse_dialogue_turns(podcast_script, _dlg_voices):
                            metrics.record("dialogue_fallback_single_voice", False)
                            synthesize_dialogue(
                                podcast_script, _dlg_voices, raw_mp3,
                                api_key=api_key,
                                max_chars=config.tts.max_chars,
                                language_code=config.tts.language_code,
                                pause_ms=config.tts.dialogue_pause_ms,
                                speed=getattr(config.tts, "speed", 1.0) or 1.0,
                            )
                        else:
                            logger.warning(
                                "Dialogue TTS: no %s speaker labels found in the "
                                "script — falling back to single-voice synthesis "
                                "with tts.voice_id so the episode still ships. "
                                "Check the podcast prompt's label rules.",
                                sorted(_dlg_voices),
                            )
                            metrics.record("dialogue_fallback_single_voice", True)
                            synthesize(
                                podcast_script, config.tts.voice_id, raw_mp3,
                                api_key=api_key, provider=tts_provider,
                                max_chars=config.tts.max_chars,
                                model_id=config.tts.model, stability=config.tts.stability,
                                similarity_boost=config.tts.similarity_boost,
                                style=config.tts.style,
                                language_code=config.tts.language_code,
                                speed=config.tts.speed,
                                apply_text_normalization=config.tts.apply_text_normalization,
                                speech_wrap_open=config.tts.speech_wrap_open,
                                speech_wrap_close=config.tts.speech_wrap_close,
                            )
                    elif use_section_tts:
                        from engine.chapters import split_script_at_chapters
                        from engine.audio import generate_transition_sting, concatenate_with_stings

                        sections = split_script_at_chapters(podcast_script, episode_chapters)
                        sections = [s for s in sections if s.strip()]

                        # Safety: if sections capture < 80% of the script, something
                        # went wrong with splitting — fall back to single synthesis.
                        sections_total = sum(len(s) for s in sections)
                        if sections_total < len(podcast_script) * 0.8:
                            logger.warning(
                                "Section TTS: sections only contain %d/%d chars (%.0f%%) — "
                                "falling back to single synthesis to avoid truncation",
                                sections_total, len(podcast_script),
                                100 * sections_total / len(podcast_script) if podcast_script else 0,
                            )
                            metrics.record("section_tts_fallback", True)
                            metrics.record("section_tts_coverage_pct", round(
                                100 * sections_total / len(podcast_script), 1,
                            ) if podcast_script else 0)
                            sections = []  # Force fallback to single synthesis below

                        if len(sections) >= 2:
                            logger.info("Section TTS: synthesizing %d sections separately", len(sections))
                            metrics.record("section_tts_fallback", False)
                            metrics.record("section_tts_section_count", len(sections))
                            section_tmp_dir = digests_dir / f"_sections_ep{episode_num:03d}"

                            from engine.tts import synthesize_sections
                            section_files = synthesize_sections(
                                sections,
                                config.tts.voice_id,
                                section_tmp_dir,
                                api_key=api_key,
                                provider=tts_provider,
                                section_prefix=f"sec_ep{episode_num:03d}",
                                max_chars=config.tts.max_chars,
                                model_id=config.tts.model,
                                stability=config.tts.stability,
                                similarity_boost=config.tts.similarity_boost,
                                style=config.tts.style,
                                language_code=config.tts.language_code,
                                speed=config.tts.speed,
                                apply_text_normalization=config.tts.apply_text_normalization,
                                speech_wrap_open=config.tts.speech_wrap_open,
                                speech_wrap_close=config.tts.speech_wrap_close,
                            )

                            generate_transition_sting(sting_path)
                            concatenate_with_stings(
                                section_files, raw_mp3, sting_path=sting_path,
                            )

                            for sf in section_files:
                                try:
                                    sf.unlink()
                                except Exception as exc:
                                    logger.debug("Failed to clean up temp file %s: %s", sf, exc)
                            try:
                                section_tmp_dir.rmdir()
                            except Exception as exc:
                                logger.debug("Failed to remove temp dir %s: %s", section_tmp_dir, exc)
                        else:
                            # Not enough sections — fall back to single synthesis
                            synthesize(
                                podcast_script, config.tts.voice_id, raw_mp3,
                                api_key=api_key, provider=tts_provider,
                                max_chars=config.tts.max_chars,
                                model_id=config.tts.model, stability=config.tts.stability,
                                similarity_boost=config.tts.similarity_boost,
                                style=config.tts.style,
                                language_code=config.tts.language_code,
                                speed=config.tts.speed,
                                apply_text_normalization=config.tts.apply_text_normalization,
                                speech_wrap_open=config.tts.speech_wrap_open,
                                speech_wrap_close=config.tts.speech_wrap_close,
                            )
                    else:
                        synthesize(
                            podcast_script, config.tts.voice_id, raw_mp3,
                            api_key=api_key, provider=tts_provider,
                            max_chars=config.tts.max_chars,
                            model_id=config.tts.model, stability=config.tts.stability,
                            similarity_boost=config.tts.similarity_boost,
                            style=config.tts.style,
                            language_code=config.tts.language_code,
                            speed=config.tts.speed,
                            apply_text_normalization=config.tts.apply_text_normalization,
                            speech_wrap_open=config.tts.speech_wrap_open,
                            speech_wrap_close=config.tts.speech_wrap_close,
                        )

                _synthesize_raw_mp3()

                # === TTS + Audio Phase ===
                _tts_duration = time.monotonic() - t0
                logger.info("TTS synthesis took %.1fs", _tts_duration)
                metrics.record("tts_duration_s", round(_tts_duration, 2))

                # Did the chunk-boundary guard drop the <fast> energy wrap
                # on this episode? It fires whenever the script overflows
                # the single-call budget, which is 5.1% of episodes
                # network-wide but 16% on Modern Investing and 11% on
                # Tesla — so the same show ships two different vocal
                # energies depending on script length, and until now that
                # was only a log line. Recorded so the dashboard can show
                # the rate and the operator can decide whether the
                # inconsistency or the lift matters more.
                from engine.tts import drain_wrap_drop
                _wrap_drop = drain_wrap_drop()
                metrics.record("tts_speech_wrap_dropped", bool(_wrap_drop))
                if _wrap_drop:
                    metrics.record("tts_chunks", int(_wrap_drop.get("chunks", 0)))
                    logger.warning(
                        "::warning::%s Ep%s shipped WITHOUT the <fast> energy "
                        "wrap (script %s chars -> %s chunks). Vocal energy "
                        "differs from this show's other episodes.",
                        config.slug, episode_num,
                        _wrap_drop.get("chars"), _wrap_drop.get("chunks"),
                    )

                from engine.tracking import record_tts_usage
                record_tts_usage(tracker, len(podcast_script), provider=config.tts.provider)

                # 9a. Generate transcript from raw TTS audio (non-fatal).
                # Runs FIRST so the Whisper output can also feed the
                # post-TTS validation step below without a second
                # transcribe pass. Before May 12 2026 these two stages
                # each loaded Whisper independently and re-transcribed
                # the same audio — operator-caught during the pipeline
                # audit.
                _lang = "ru" if args.show in ("finansy_prosto", "privet_russian") else "en"
                _ep_prefix = f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}"

                def _transcribe_raw():
                    """Whisper transcript of ``raw_mp3`` (non-fatal; None on
                    failure). A closure so the spoken-text gate can re-run
                    it after a re-synthesis."""
                    try:
                        from engine.transcripts import generate_transcript
                        return generate_transcript(
                            raw_mp3, digests_dir, _ep_prefix,
                            model_size=config.tts.whisper_model, language=_lang,
                            # Show proper nouns bias the decoder away from the
                            # brand garbles that shipped in 790 transcripts
                            # before July 28 2026 (see engine/transcripts.py).
                            vocabulary=[config.name, *config.keywords],
                        )
                    except Exception as exc:
                        logger.warning("Transcript generation failed (non-fatal): %s", exc)
                        return None

                _transcript_result = _transcribe_raw()

                # 9a-gate. Spoken-text gate (Sep 14 2026, Tesla Ep605): what
                # Grok SPOKE must be the script we SENT. Grok's server-side
                # text normalizer read its own reasoning aloud for the first
                # 45 s of Ep605 ("One thing, the input has line breaks,
                # preserve them ... Rules. Do not convert at sign in code")
                # in place of the hook and the identity line. The saved
                # _tts.txt was clean, tag_leaks read 0, the opt-in whole-
                # episode validator would have scored ~0.9, and the episode
                # shipped to RSS, both Shorts, the Apple video feed and
                # Nerra Daily. This is a deterministic transcript-vs-script
                # check (engine/spoken_text_gate.py): a failure re-runs the
                # identical synthesis once (the defect is injected server-
                # side and does not repeat), a second failure SKIPS the
                # episode in enforce mode. It never blocks on a missing
                # transcript, and non-English transcripts run in shadow
                # (resolve_gate_mode) because Whisper is not trustworthy
                # on them yet.
                from engine.spoken_text_gate import (
                    check_transcript_files,
                    resolve_gate_mode,
                )
                _gate_mode = resolve_gate_mode(
                    getattr(config.tts, "spoken_text_gate", "enforce"), _lang,
                )
                metrics.record("spoken_text_gate_mode", _gate_mode)
                _gate_outcome = "off"
                if _gate_mode != "off":
                    _gate_retries = max(
                        0, int(getattr(config.tts, "spoken_text_gate_retries", 1) or 0),
                    )
                    _gate_attempts = 0
                    _gate_retry_seconds = 0.0
                    _gate_report = None
                    _gate_first = None
                    while True:
                        _gate_attempts += 1
                        if _transcript_result is None:
                            _gate_outcome = "no_transcript"
                            logger.warning(
                                "::warning::%s Ep%s: spoken-text gate could not "
                                "run — no Whisper transcript. The audio is "
                                "UNVERIFIED against the script.",
                                config.slug, episode_num,
                            )
                            break
                        _gate_report = check_transcript_files(
                            podcast_script,
                            _transcript_result.json_path,
                            _transcript_result.txt_path,
                            min_opening_match=float(getattr(
                                config.tts, "spoken_text_gate_min_opening_match", 0.5,
                            )),
                            max_unmatched_run=int(getattr(
                                config.tts, "spoken_text_gate_max_unmatched_run", 40,
                            )),
                            min_script_coverage=float(getattr(
                                config.tts, "spoken_text_gate_min_script_coverage", 0.65,
                            )),
                        )
                        if _gate_first is None:
                            _gate_first = _gate_report
                        if _gate_report.passed:
                            _gate_outcome = "pass" if _gate_attempts == 1 else "retry_pass"
                            logger.info("Spoken-text gate: %s", _gate_report.summary())
                            break
                        logger.warning(
                            "::warning::%s Ep%s attempt %d: %s",
                            config.slug, episode_num, _gate_attempts,
                            _gate_report.summary(),
                        )
                        if _gate_attempts > _gate_retries:
                            _gate_outcome = (
                                "blocked" if _gate_mode == "enforce" else "fail_shadow"
                            )
                            break
                        logger.warning(
                            "Spoken-text gate: the audio is not the script — "
                            "re-synthesising %s Ep%s (retry %d of %d) ...",
                            config.slug, episode_num, _gate_attempts, _gate_retries,
                        )
                        _t_retry = time.monotonic()
                        _synthesize_raw_mp3()
                        record_tts_usage(
                            tracker, len(podcast_script), provider=config.tts.provider,
                        )
                        _transcript_result = _transcribe_raw()
                        _gate_retry_seconds += time.monotonic() - _t_retry

                    metrics.record("spoken_text_gate_attempts", _gate_attempts)
                    if _gate_retry_seconds:
                        metrics.record(
                            "spoken_text_gate_retry_duration_s",
                            round(_gate_retry_seconds, 2),
                        )
                    if _gate_report is not None:
                        metrics.record("spoken_text_opening_match", _gate_report.opening_match)
                        metrics.record("spoken_text_unmatched_run", _gate_report.longest_unmatched_run)
                        metrics.record("spoken_text_script_coverage", _gate_report.script_coverage)
                        metrics.record("spoken_text_gate_reasons", list(_gate_report.reasons))
                        metrics.record("spoken_text_whisper_segments_dropped", _gate_report.segments_dropped)
                        metrics.record("spoken_text_whisper_loops_collapsed", _gate_report.loops_collapsed)
                    if _gate_first is not None and _gate_first is not _gate_report:
                        metrics.record("spoken_text_gate_first_attempt", {
                            "opening_match": _gate_first.opening_match,
                            "longest_unmatched_run": _gate_first.longest_unmatched_run,
                            "reasons": list(_gate_first.reasons),
                            "snippet": _gate_first.unmatched_snippet,
                        })
                    if _gate_outcome == "blocked":
                        logger.error(
                            "::error::%s Ep%s BLOCKED by the spoken-text gate after %d "
                            "attempt(s): %s — the audio is not the script and will not "
                            "be published.",
                            config.slug, episode_num, _gate_attempts,
                            _gate_report.summary() if _gate_report else "",
                        )
                    elif _gate_outcome == "fail_shadow":
                        logger.warning(
                            "::warning::%s Ep%s: spoken-text gate FAILED in shadow mode "
                            "(%s) — shipping unverified audio; listen before trusting it.",
                            config.slug, episode_num,
                            _gate_report.summary() if _gate_report else "",
                        )
                metrics.record("spoken_text_gate", _gate_outcome)
                if _gate_outcome == "blocked":
                    _skip_episode(
                        "spoken_text_gate",
                        "Spoken audio does not match the script after "
                        f"{_gate_attempts} synthesis attempt(s): "
                        + (_gate_report.summary() if _gate_report else ""),
                    )

                # 9a-breaks. A beat between stories (Oct 13 2026,
                # engine/story_breaks.py). Every sentence of a script left
                # the same ~0.55 s gap, story change or not, so stories ran
                # straight into each other. Story starts come from the
                # digest; each cut sits in the voice track's own silence;
                # the spliced voice is lossless WAV for the mix, and the
                # committed transcript moves with it so captions, Shorts
                # and the Nerra Daily cut stay aligned. Any failure ships
                # the voice exactly as synthesized.
                voice_for_mix = raw_mp3
                story_cue_starts: list = []
                _break_s = float(getattr(config.audio, "story_break_seconds", 0.0) or 0.0)
                if _break_s > 0 and not config.tts.dialogue_mode and raw_mp3.exists():
                    try:
                        import subprocess as _sp
                        from engine import story_breaks as _sb

                        _tx_path = digests_dir / f"{_ep_prefix}_transcript.json"
                        # Boundaries and Whisper anchors read the script
                        # WITHOUT its speech tags: a [breath] opening a line
                        # (engine/story_tags.py) is not in the audio.
                        from engine.utils import strip_speech_tags as _sb_strip
                        _spoken_script = _sb_strip(podcast_script)
                        _lines = _sb.story_boundary_lines(_spoken_script, x_thread or "")
                        _breaks: list = []
                        _unmatched = _unplaced = 0
                        if _lines and _tx_path.exists():
                            _anchors, _unmatched = _sb.boundary_anchors(
                                _spoken_script, _lines, json.loads(_tx_path.read_text(encoding="utf-8")))
                            _breaks, _unplaced = _sb.plan_breaks(
                                _anchors, _sb.detect_silences(raw_mp3), gap_seconds=_break_s)
                        _cuts = [b.cut for b in _breaks if b.insert > 0]
                        _lens = [b.insert for b in _breaks if b.insert > 0]
                        if _cuts:
                            _breaks_wav = raw_mp3.with_name(raw_mp3.stem + "_breaks.wav")
                            # Each pause is filled with the voice's own room
                            # tone, never digital zero (Oct 29 2026).
                            _tones = _sb.room_tone_spans(raw_mp3, _breaks)
                            _sp.run(_sb.insert_silences_cmd(raw_mp3, _breaks_wav, _cuts, _lens,
                                                            room_tone=_tones),
                                    check=True, timeout=900)
                            metrics.record("story_break_room_tone",
                                           sum(1 for t in _tones if t is not None))
                            _sb.rewrite_transcript_files(digests_dir, _ep_prefix, _cuts, _lens)
                            voice_for_mix = _breaks_wav
                        if _breaks and getattr(config.audio, "story_break_cue", False):
                            story_cue_starts = _sb.breather_starts(_breaks)
                        metrics.record("story_breaks_found", len(_lines))
                        metrics.record("story_breaks_inserted", len(_breaks))
                        metrics.record("story_breaks_unplaced", _unmatched + _unplaced)
                        metrics.record("story_break_seconds", _break_s)
                        metrics.record("story_break_spliced_s", round(sum(_lens), 2))
                        logger.info("Story breaks: %d story starts, %d beats to %.1fs total pause "
                                    "(%.1fs spliced, %d not located)", len(_lines), len(_breaks),
                                    _break_s, sum(_lens), _unmatched + _unplaced)
                    except Exception as exc:
                        logger.warning("Story breaks skipped (non-fatal): %s", exc)
                        voice_for_mix = raw_mp3
                        story_cue_starts = []

                # 9b. Post-TTS transcription validation (opt-in). Reuses the
                # transcript text from 9a when available so Whisper only
                # runs once per episode. Falls back to its own transcribe
                # call if the transcript step couldn't produce text (e.g.
                # faster-whisper missing on the runner).
                if config.tts.validate_transcription:
                    import json as _json
                    from engine.tts_validation import validate_tts_transcription
                    from engine.utils import strip_speech_tags
                    logger.info("Running post-TTS transcription validation...")
                    # Whisper transcribes audio (no tag literals come back), so
                    # we compare against the tag-stripped script — otherwise the
                    # match score is artificially lowered by every [breath] /
                    # <emphasis>...</emphasis> in the reference text.
                    tts_val = validate_tts_transcription(
                        raw_mp3, strip_speech_tags(podcast_script),
                        model_size=config.tts.whisper_model,
                        threshold=config.tts.whisper_threshold,
                        transcription=(
                            _transcript_result.text if _transcript_result else None
                        ),
                    )
                    if tts_val["passed"]:
                        logger.info("TTS validation PASSED (%.1f%% match)", tts_val["match_score"] * 100)
                    else:
                        logger.warning(
                            "TTS validation WARNING: %.1f%% match (threshold %.0f%%)",
                            tts_val["match_score"] * 100,
                            config.tts.whisper_threshold * 100,
                        )
                        for w in tts_val["mismatched_words"][:10]:
                            logger.warning("  Mismatch: expected '%s' → heard '%s'", w["expected"], w["heard"])
                    val_path = digests_dir / f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}_tts_validation.json"
                    val_path.write_text(_json.dumps(tts_val, indent=2))
                    logger.info("TTS validation report saved: %s", val_path.name)

                # 9c. Tag-leak regression detector — scan the Whisper
                # transcript for tag-as-text bleeds (the May 2026
                # ``<build-intensity>`` regression cost a full network
                # day before being caught by ear). Best-effort: log
                # warning + record metric; never blocks the pipeline.
                # Will flip to hard-block once false-positive rate is
                # calibrated (see audit plan Phase 1.6).
                try:
                    from engine.tag_leak_detector import (
                        scan_transcript, summarize_leaks,
                    )
                    _ep_prefix_t = (
                        f"{config.episode.prefix}_Ep{episode_num:03d}_"
                        f"{today:%Y%m%d}"
                    )
                    _transcript_txt = digests_dir / f"{_ep_prefix_t}_transcript.txt"
                    _leaks = scan_transcript(_transcript_txt)
                    metrics.record("tag_leaks", len(_leaks))
                    if _leaks:
                        logger.warning(
                            "Tag-leak detector flagged %d suspect line(s) in "
                            "%s — %s",
                            len(_leaks),
                            _transcript_txt.name,
                            summarize_leaks(_leaks),
                        )
                        # Record per-pattern counts so the dashboard can
                        # show which leak families are still recurring.
                        _by_pattern: dict = {}
                        for _leak in _leaks:
                            _by_pattern[_leak.pattern_name] = (
                                _by_pattern.get(_leak.pattern_name, 0) + 1
                            )
                        metrics.record("tag_leaks_by_pattern", _by_pattern)
                    else:
                        logger.info("Tag-leak detector: clean transcript.")

                    # Quick-win hard block (May 2026 review): if the show has opted in
                    # via tts.tag_leak_hard_block (default False in _defaults), any
                    # detected spoken tag aborts the episode here (before expensive
                    # audio mix + publish). This is the calibrated "flip to hard"
                    # path the original detector comment anticipated.
                    if getattr(config.tts, "tag_leak_hard_block", False) and _leaks:
                        logger.error(
                            "Tag-leak hard block enabled for %s and %d leak(s) found — "
                            "aborting episode to protect listener experience.",
                            config.name, len(_leaks)
                        )
                        sys.exit(1)
                except Exception as exc:
                    logger.debug("Tag-leak detector failed (non-fatal): %s", exc)

                # 10. Audio mixing
                from engine.audio import (
                    get_audio_duration, master_voice_track, measure_loudness, mix_with_music,
                )

                final_mp3 = digests_dir / f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}.mp3"

                t0 = time.monotonic()
                if config.audio.music_file:
                    music_path = PROJECT_ROOT / config.audio.music_file
                    if music_path.exists():
                        logger.info("Mixing with music: %s", music_path.name)

                        # Resolve optional background/outro music file
                        bg_music_path = None
                        if config.audio.background_music_file:
                            bg_music_path = PROJECT_ROOT / config.audio.background_music_file

                        mix_with_music(
                            voice_for_mix, music_path, final_mp3,
                            intro_duration=int(config.audio.intro_duration),
                            overlap_duration=int(config.audio.overlap_duration),
                            fade_duration=int(config.audio.fade_duration),
                            outro_duration=int(config.audio.outro_duration),
                            intro_volume=config.audio.intro_volume,
                            overlap_volume=config.audio.overlap_volume,
                            fade_volume=config.audio.fade_volume,
                            outro_volume=config.audio.outro_volume,
                            voice_intro_delay=config.audio.voice_intro_delay,
                            background_music_path=bg_music_path,
                            outro_crossfade=config.audio.outro_crossfade,
                            outro_fade_out_duration=getattr(
                                config.audio, "outro_fade_out_duration", 6.0,
                            ),
                            denoise=config.audio.voice_denoise,
                            declick=config.audio.voice_declick,
                            dynamics=config.audio.voice_dynamics or None,
                            breathers=story_cue_starts or None,
                        )
                        metrics.record("story_break_cues", len(story_cue_starts))
                    else:
                        logger.warning("Music file not found: %s — using voice only", music_path)
                        master_voice_track(Path(voice_for_mix), final_mp3,
                                           denoise=config.audio.voice_denoise,
                                           declick=config.audio.voice_declick,
                                           dynamics=config.audio.voice_dynamics or None)
                else:
                    # Nov 3 2026: the voice-only path masters to the published
                    # -16 LUFS like every music show (it shipped at -25 on
                    # UC, Vancouver and Collingwood for 208 episodes).
                    master_voice_track(Path(voice_for_mix), final_mp3,
                                       denoise=config.audio.voice_denoise,
                                       declick=config.audio.voice_declick,
                                       dynamics=config.audio.voice_dynamics or None)
                if voice_for_mix != raw_mp3:
                    Path(voice_for_mix).unlink(missing_ok=True)

                _mix_duration = time.monotonic() - t0
                logger.info("Audio mixing took %.1fs", _mix_duration)
                metrics.record("audio_mix_duration_s", round(_mix_duration, 2))
                audio_duration = get_audio_duration(final_mp3) or 0.0
                logger.info("Final audio: %s (%.0fs)", final_mp3.name, audio_duration)

                # 10-gate. Skip episode if audio is too short to be a quality episode.
                _min_audio = config.min_audio_duration
                if _min_audio and audio_duration < _min_audio:
                    logger.error(
                        "Audio too short (%.0fs < %ds minimum) — skipping episode.",
                        audio_duration, _min_audio,
                    )
                    final_mp3.unlink(missing_ok=True)
                    _skip_episode(
                        "audio_too_short",
                        f"Audio too short ({audio_duration:.0f}s < {_min_audio}s minimum).",
                    )

                # 10a. Generate chapter data (timestamps + JSON)
                if episode_chapters and audio_duration > 0:
                    from engine.chapters import calculate_timestamps, write_chapters_json

                    # Music intro offset = time before voice starts. Oct 18
                    # 2026: the voice sits voice_intro_delay into the mix
                    # (the standard mix applies no delay unless it is > 0 —
                    # engine.audio); intro_duration is how long the theme
                    # plays UNDER the voice, not before it. Adding it put
                    # every unaligned chapter on a music show 3 s late, in a
                    # different frame from the transcript-aligned ones.
                    music_intro_offset = float(config.audio.voice_intro_delay or 0.0)
                    calculate_timestamps(
                        episode_chapters,
                        audio_duration,
                        music_intro_offset=music_intro_offset,
                    )
                    # Oct 17 2026: each start moves to the time its line is
                    # spoken in the committed (story-break-shifted) Whisper
                    # transcript; the word-count estimate ran a median 8 s
                    # and up to 30 s late. The voice sits voice_intro_delay
                    # into the mix. No transcript = the estimate ships.
                    try:
                        _tx_ch = digests_dir / (
                            f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}"
                            "_transcript.json")
                        if _tx_ch.exists():
                            from engine.chapters import align_timestamps_to_transcript
                            from engine.utils import strip_speech_tags as _ch_strip
                            align_timestamps_to_transcript(
                                episode_chapters, _ch_strip(podcast_script),
                                json.loads(_tx_ch.read_text(encoding="utf-8")),
                                music_intro_offset=float(config.audio.voice_intro_delay or 0.0),
                                total_duration=audio_duration,
                            )
                    except Exception as _align_exc:  # noqa: BLE001 — metadata only
                        logger.warning("Chapter alignment skipped: %s", _align_exc)

                    ep_title = f"Ep {episode_num}: {title_hook}" if title_hook else f"{config.name} - Episode {episode_num}"
                    chapters_json_path = digests_dir / f"chapters_ep{episode_num:03d}.json"
                    write_chapters_json(
                        episode_chapters,
                        chapters_json_path,
                        episode_title=ep_title,
                    )

                # 10a-bis. Debut full-song outro (The DP Pod Ep1): append the
                # full theme song once, AFTER chapter timestamps are computed
                # from the spoken mix (the song would otherwise stretch the
                # proportional chapter math across four extra minutes). The
                # closing introduces the song on air. Config-gated no-op for
                # every other show/episode; failure never blocks publish.
                _debut_song = getattr(config.audio, "debut_song_file", None)
                _debut_ep = getattr(config.audio, "debut_song_episode", 0) or 0
                if _debut_song and episode_num == _debut_ep:
                    _song_path = PROJECT_ROOT / _debut_song
                    if _song_path.exists():
                        try:
                            from engine.audio import append_full_song
                            append_full_song(final_mp3, _song_path)
                            audio_duration = get_audio_duration(final_mp3) or audio_duration
                            metrics.record("debut_song_appended", True)
                            logger.info(
                                "Debut outro: appended full song %s (final %.0fs)",
                                _song_path.name, audio_duration,
                            )
                        except Exception as exc:
                            metrics.record("debut_song_appended", False)
                            logger.warning("Debut song append failed (non-fatal): %s", exc)
                    else:
                        logger.warning("Debut song file not found: %s", _song_path)

                # 10a-ter. The published loudness is a number the pipeline
                # reads (Nov 3 2026). Three shows shipped 208 episodes at -25
                # LUFS against the published -16 and nothing measured the file
                # that went out: audio_duration_s was the only thing recorded
                # about the audio. ONE ebur128 decode of the finished MP3
                # (after every edit that changes it — the debut song above)
                # records integrated loudness, loudness range and true peak.
                # An unmeasured file records NOTHING (never a zero); the
                # dashboard reads audio_loudness_in_spec_share_7d and
                # audio_loudness_range_median_7d from these.
                _loudness = measure_loudness(final_mp3)
                if _loudness:
                    if _loudness.get("I") is not None:
                        metrics.record("audio_integrated_lufs", _loudness["I"])
                    if _loudness.get("LRA") is not None:
                        metrics.record("audio_loudness_range_lu", _loudness["LRA"])
                    if _loudness.get("TP") is not None:
                        metrics.record("audio_true_peak_dbtp", _loudness["TP"])
                    logger.info(
                        "Final audio loudness: %s LUFS integrated, LRA %s LU, "
                        "true peak %s dBTP",
                        _loudness.get("I"), _loudness.get("LRA"), _loudness.get("TP"),
                    )
                else:
                    logger.warning("Final audio loudness: unmeasured (nothing recorded)")

                # 10a-quater. Chapters INSIDE the MP3 (Nov 11 2026,
                # engine.audio_chapters). Apple Podcasts and Overcast read
                # chapters only from the file's ID3 tag, never the
                # <podcast:chapters> JSON, so no episode of any show had
                # chapters there. A stream copy: the audio is bit-identical.
                # Last edit to the file, before the upload and the feed read
                # its size; a failure leaves the file as it was.
                _ch_json = digests_dir / f"chapters_ep{episode_num:03d}.json"
                if _ch_json.exists():
                    from engine.audio_chapters import embed_chapters_in_mp3
                    _n_embedded = embed_chapters_in_mp3(
                        final_mp3, _ch_json, duration_s=audio_duration)
                    metrics.record("mp3_chapters_embedded", _n_embedded)

                # NOTE: raw MP3 cleanup is deferred until after post-validation
                # passes, so we have recovery if the mix is corrupt (see #20).

    # === Rehearsal stop (--rehearse) ===
    # Everything above ran for real (fetch, digest, script, TTS, mix,
    # chapters); everything below publishes. Rename this run's episode-
    # numbered artifacts with a rehearsal_ prefix so the next real run's
    # episode numbering (mp3 glob), blog collection (digest .md glob), and
    # Lever board never see them — then stop.
    if getattr(args, "rehearse", False):
        renamed = []
        _patterns = [
            f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}*",
            f"chapters_ep{episode_num:03d}.json",
            f"metrics_ep{episode_num:03d}.json",
        ]
        for _pat in _patterns:
            for _f in sorted(digests_dir.glob(_pat)):
                if _f.name.startswith("rehearsal_"):
                    continue
                _dest = _f.with_name(f"rehearsal_{_f.name}")
                try:
                    _f.replace(_dest)
                    renamed.append(_dest.name)
                except OSError as exc:
                    logger.warning("Rehearsal rename failed for %s: %s", _f.name, exc)
        logger.info("=" * 60)
        logger.info("REHEARSAL COMPLETE — nothing was published.")
        for name in renamed:
            logger.info("  %s", digests_dir / name)
        logger.info(
            "Listen to the rehearsal_*.mp3, tune prompts/config, re-run "
            "with --rehearse, and drop the flag when it's the one."
        )
        logger.info("=" * 60)
        return

    # === Members stop (engine.access, Oct 13 2026) ===
    # A members-only day publishes to nobody: the audio goes to the private
    # Nerra Personal bucket, the episode's text artifacts move into
    # members/ (every public surface reads the show directory's top level
    # only), the ledger records it for the Personal builder, and the run
    # ends here — before the RSS, summaries, blog, YouTube, X, newsletter
    # and directory pings below.
    if access_today == _access.MEMBERS:
        if args.test or args.dry_run:
            logger.info("Members episode (test/dry run) — nothing uploaded, "
                        "nothing published.")
            return
        if not (final_mp3 and final_mp3.exists()):
            logger.error("::error::%s: members episode has no final MP3 — it "
                         "reached nobody", config.slug)
            sys.exit(1)
        _private_ref = _access.upload_private_audio(final_mp3, config)
        if not _private_ref:
            logger.error("::error::%s: members episode audio did not reach the "
                         "private bucket — it reached nobody", config.slug)
            sys.exit(1)
        _mp3_bytes = final_mp3.stat().st_size
        _moved = _access.move_episode_artifacts(
            digests_dir, config.episode.prefix, episode_num, today)
        from engine import titles as _titles
        _ledger = _access.record_members_episode(digests_dir, {
            "episode_num": episode_num,
            "date": today.isoformat(),
            "episode_title": _titles.episode_title(
                title_hook, episode_num,
                fallback=f"{config.name} - Episode {episode_num} - {today_str}"),
            "audio_url": _private_ref,
            "filename": final_mp3.name,
            "duration_seconds": round(float(audio_duration or 0.0), 1),
            "bytes": _mp3_bytes,
            "content": x_thread or "",
        })
        save_usage(tracker, digests_dir)
        try:
            metrics.record("access_published", "members")
            metrics.record("audio_duration_s", audio_duration)
            metrics.save(digests_dir)
        except Exception as exc:
            logger.warning("Metrics save failed (non-fatal): %s", exc)
        write_publish_complete_marker(
            publish_marker, show_slug=config.slug, episode_num=episode_num,
            date_iso=today.isoformat(),
        )
        _raw_mp3 = _access.members_dir(digests_dir) / (
            f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}_raw.mp3")
        _raw_mp3.unlink(missing_ok=True)
        logger.info("=" * 60)
        logger.info("MEMBERS EPISODE PUBLISHED — Ep%d is in the private bucket "
                    "(%s) and the ledger (%s); %d artifact(s) in members/. "
                    "Nothing was published publicly.",
                    episode_num, _private_ref, _ledger.name, len(_moved))
        logger.info("=" * 60)
        return

    # === Publish & Distribution Phase ===
    # 10b–10d. Publishing & distribution phase (R2, OP3, YouTube).
    # Extracted to engine/pipeline.py as part of the ongoing
    # run_show.py monolith refactoring (item 1 of the review plan).
    from engine.pipeline import run_publish_phase

    publish_outcomes = run_publish_phase(
        config,
        episode_num=episode_num,
        today=today,
        today_str=today_str,
        hook=hook or "",
        digest_text=x_thread,
        final_mp3=final_mp3,
        digests_dir=digests_dir,
        metrics=metrics,
        args=args,
    )

    if publish_outcomes.get("r2_upload_failed"):
        # Dec 8 2026: never publish an episode whose audio is not hosted.
        # The feed and the summaries fell back to
        # ``{base_url}/{audio_subdir}/<mp3>`` — a GitHub Pages path that is
        # gitignored, so every app cached a dead enclosure under a GUID
        # that can never be re-sent. Fail the run before any feed write;
        # the rerun uploads and publishes normally.
        try:
            metrics.record("r2_upload_failed", 1)
            metrics.save(digests_dir)
        except Exception:  # noqa: BLE001 - the abort below is what matters
            pass
        raise RuntimeError(
            f"R2 upload of {final_mp3.name if final_mp3 else 'the episode'} failed "
            "after its retries; refusing to write a feed item whose enclosure "
            "would 404. Re-run the show once R2 answers.")

    r2_audio_url = publish_outcomes.get("r2_audio_url")
    rss_audio_url = publish_outcomes.get("rss_audio_url") or r2_audio_url

    # 11. Update RSS feed. A function since Oct 17 2026: it runs once before
    # the video (audio first) and again after it when YouTube produced a
    # watch link, on the same GUID so no app downloads the episode twice.
    _write_rss_feed = _make_feed_writer(
        args=args, config=config, metrics=metrics, audio_duration=audio_duration,
        digests_dir=digests_dir, episode_num=episode_num, final_mp3=final_mp3,
        rss_audio_url=rss_audio_url, rss_path=rss_path, title_hook=title_hook,
        today=today, today_str=today_str, x_thread=x_thread,
    )

    _write_rss_feed()

    # 12. Save GitHub Pages summary
    from engine.publisher import save_summary_to_github_pages

    summaries_json = PROJECT_ROOT / config.publishing.summaries_json
    audio_url = r2_audio_url  # Prefer R2 URL
    if not audio_url and final_mp3 and final_mp3.exists():
        audio_url = (
            f"{config.publishing.base_url}/{config.publishing.audio_subdir}/{final_mp3.name}"
        )

    from engine import titles as _titles
    save_summary_to_github_pages(
        summary_text=x_thread,
        summaries_json_path=summaries_json,
        podcast_name=config.publishing.summaries_podcast_name or config.slug,
        episode_num=episode_num,
        episode_title=_titles.episode_title(
            title_hook, episode_num,
            fallback=f"{config.name} - Episode {episode_num} - {today_str}"),
        audio_url=audio_url,
        rss_url=f"{config.publishing.base_url}/{config.publishing.rss_file}",
    )

    # 11c. Multilingual audio (FR/RU/ES/ZH) is generated OUT OF BAND by a
    # separate workflow (.github/workflows/multilingual.yml) running the
    # idempotent driver scripts/generate_translations.py. It used to run
    # inline here, but four sequential TTS renders (~16 min) pushed
    # video-heavy shows (e.g. Tesla) past the 2400s pipeline timeout — the
    # SIGALRM fired mid-render, run_show exited non-zero, and the episode's
    # git commit step was skipped, leaving a partial publish (R2 + YouTube
    # done, nothing committed). Decoupling keeps the episode pipeline fast +
    # durable; translations land shortly after via the dedicated workflow.

    # 12a. Generate blog post. Like the feed, written before the video and
    # rewritten after it when YouTube links exist (Oct 17 2026).
    _write_blog_post = _make_blog_writer(
        args=args, config=config, digest_md=digest_md, episode_num=episode_num,
        hook=hook, today=today, x_thread=x_thread,
    )

    # 12a-share. The episode's link preview (Oct 18 2026, engine/share_cards.py):
    # hook, show and date on the show's art, uploaded to R2 before the post is
    # written so the first share of the post already carries it. The video
    # stage replaces it with one drawn on the episode's own scene.
    if not args.test:
        try:
            from engine.share_cards import episode_card_for as _episode_card_for
            _episode_card_for(config, episode_num=episode_num, hook=hook or "",
                              date_str=today.isoformat())
        except Exception:  # noqa: BLE001
            logger.warning("Episode share card failed (non-fatal)", exc_info=True)

    _write_blog_post()

    # 12a-pre. Post-run validation (before newsletter/X so bad episodes
    # don't email subscribers or tweet without audio).
    from engine.post_run_validation import run_post_validation
    validation_passed = run_post_validation(
        mp3_path=final_mp3,
        rss_path=rss_path,
        digest_text=x_thread,
        show_name=config.name,
        episode_num=episode_num,
    )
    if not validation_passed:
        logger.error("Post-run validation FAILED — exiting with error code")
        save_usage(tracker, digests_dir)
        sys.exit(1)

    # 12c-video. The separate video job (Oct 18 2026). Under the workflow
    # (NERRA_VIDEO_JOB=1) the video half no longer shares this job's time
    # limit: the handoff marker written here rides the audio-first commit, and
    # render-video.yml renders, uploads, links and posts to X from it
    # (run_video_phase). Off — a local run, a test, a show with no video — the
    # same functions run inline, exactly as before.
    _video_deferred = _video_job_wanted(config, args)
    if _video_deferred:
        _write_video_handoff(
            digests_dir, show_slug=config.slug, episode_num=episode_num,
            today=today, final_mp3=final_mp3, r2_audio_url=r2_audio_url or "",
            rss_audio_url=rss_audio_url or "", hook=hook, title_hook=title_hook,
            audio_duration=audio_duration, digest_md=digest_md,
            extra_context=extra_context,
        )
        metrics.record("video_job", "deferred")

    # 12c. Audio first (Oct 17 2026). The episode is complete without its
    # video: audio on R2, feed, summaries, blog post, transcript. Push it now
    # so Nerra Daily and listeners have it ~15 minutes into the run instead
    # of ~35; the video renders and uploads after, and the workflow's commit
    # step pushes what it adds. Best-effort: a failed push leaves everything
    # for that final commit, exactly as before.
    _checkpoint_publish(args, metrics)

    # Oct 21 2026: the story catalog (engine/catalog.py) — this episode's
    # aired items and stories, and every article the run fetched. Written
    # after the audio is out, so a catalog problem can never cost the episode;
    # the nightly sync heals a write that fails here.
    if not getattr(args, "rehearse", False) and not args.test:
        try:
            from engine import catalog as _catalog
            if _catalog.configured():
                _cat = _catalog.record_run(
                    show_slug=args.show, episode_num=episode_num, date=today.isoformat(),
                    fetched=locals().get("_catalog_fetched") or locals().get("articles") or [],
                    listed=locals().get("articles") or [],
                    page_url=f"{config.publishing.base_url}/blog/{config.slug}/ep{episode_num:03d}.html",
                    audio_url=r2_audio_url or "",
                )
                metrics.record("story_catalog", _cat.get("status", ""))
                metrics.record("story_catalog_articles", int(_cat.get("articles", 0) or 0))
                metrics.record("story_catalog_articles_aired", int(_cat.get("articles_aired", 0) or 0))
            else:
                metrics.record("story_catalog", "unconfigured")
        except Exception as _cat_exc:  # noqa: BLE001 — never blocks a run
            logger.warning("Story catalog write failed (non-fatal): %s", _cat_exc)
            metrics.record("story_catalog", "failed")

    if not _video_deferred:
        _run_video_stage(
            args=args, config=config, metrics=metrics, tracker=tracker,
            digests_dir=digests_dir, episode_num=episode_num,
            extra_context=extra_context, final_mp3=final_mp3, hook=hook,
            r2_audio_url=r2_audio_url, summaries_json=summaries_json, today=today,
            today_str=today_str, x_thread=x_thread,
            _write_blog_post=_write_blog_post, _write_rss_feed=_write_rss_feed,
        )

    episode_published = bool(final_mp3 and final_mp3.exists())

    # 12b. Send newsletter
    # Nov 1 2026: an English show is a section of the one network email,
    # Nerra Daily (engine/nerra_daily_email.py), sent after the edition
    # publishes; only a show with ``newsletter.delivery: own`` (the Russian
    # shows) still sends its own daily email from here.
    _nl_delivery = (getattr(config.newsletter, "delivery", "own") or "own").strip()
    if episode_published and config.newsletter.enabled and _nl_delivery != "own":
        metrics.record("newsletter_delivery", _nl_delivery)
        logger.info("Newsletter: this episode goes out in the Nerra Daily email "
                    "(newsletter.delivery=%s); no per-show send.", _nl_delivery)
    if (
        episode_published
        and config.newsletter.enabled
        and _nl_delivery == "own"
        and not args.skip_newsletter
    ):
        from engine.newsletter import send_show_newsletter

        try:
            email_id = send_show_newsletter(
                x_thread, config, episode_num, today_str, hook=hook,
            )
        except Exception as exc:  # pragma: no cover — defensive
            email_id = None
            logger.exception("Newsletter send raised: %s", exc)

        # Record the send outcome in metrics.json so the operator can
        # spot a pipeline-wide silent-failure (e.g. May 2026 audit
        # caught all three of OV / Modern Investing / Privet Russian
        # being scaffold-blocked for weeks without a metric to flag
        # it). ``newsletter_email_id`` is None on every blocked path;
        # the bool counter is the easier-to-grep daily signal.
        metrics.record("newsletter_sent", bool(email_id))
        if email_id:
            metrics.record("newsletter_email_id", email_id)

        if email_id:
            logger.info("Newsletter sent: %s", email_id)
        else:
            # send_show_newsletter returns None for several distinct
            # reasons (api key missing, contrast hard-block, scaffold
            # leak, same-day double-send guard, Buttondown rejection,
            # tag filter matched zero subscribers). engine.newsletter
            # logs the SPECIFIC reason at ERROR/WARNING level just
            # above — pointing the operator there is more accurate
            # than guessing here. Operator caught (TST Ep465, May 6
            # 2026) the prior speculative ``tag filter matched zero
            # subscribers OR Buttondown rejected the send`` warning
            # being printed when the actual block was a contrast
            # hard-block, which is plainly logged on the preceding
            # line.
            api_key_env = getattr(
                config.newsletter, "api_key_env", "BUTTONDOWN_API_KEY",
            )
            if not os.getenv(api_key_env, "").strip():
                logger.warning(
                    "Newsletter not sent: %s env var is empty. "
                    "Add the secret in GitHub Actions to enable "
                    "newsletters.", api_key_env,
                )
            else:
                logger.warning(
                    "Newsletter not sent — see the preceding "
                    "engine.newsletter log line for the specific "
                    "reason (contrast block, scaffold leak, send "
                    "guardrail, or Buttondown response).",
                )
                # Loud alert: a configured-and-enabled newsletter that fails
                # to send is an operator-actionable problem, not routine. The
                # Buttondown account-disabled outage (June 19-28 2026) ran 9
                # days unnoticed because this only logged a WARNING. Fire the
                # notification webhook so a real send failure pages the
                # operator immediately. Best-effort, never blocks the run.
                _alert_webhook(
                    f"⚠️ Newsletter NOT sent for {config.name} "
                    f"ep{episode_num}. The Buttondown send failed (see the "
                    f"run log for the API response — e.g. account disabled, "
                    f"tag/recipient, or contrast/scaffold block). Newsletters "
                    f"stay down until resolved."
                )

    # 13. Post to X — in the video job when the video is deferred, since the
    # post carries the episode's Short and the full episode replies under it.
    if not _video_deferred:
        _run_x_stage(
            args=args, config=config, metrics=metrics, tracker=tracker,
            digests_dir=digests_dir, episode_num=episode_num,
            episode_published=episode_published, extra_context=extra_context,
            final_mp3=final_mp3, hook=hook, today=today, today_str=today_str,
        )

    # 14b. Cleanup raw audio now that validation has passed
    if not args.skip_podcast and final_mp3 and final_mp3.exists():
        raw_mp3_cleanup = digests_dir / f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}_raw.mp3"
        if raw_mp3_cleanup.exists() and raw_mp3_cleanup != final_mp3:
            raw_mp3_cleanup.unlink(missing_ok=True)
            logger.info("Cleaned up raw audio: %s", raw_mp3_cleanup.name)

    # 15. Save tracking & metrics
    save_usage(tracker, digests_dir)
    try:
        metrics.record("digest_chars", len(x_thread) if x_thread else 0)
        metrics.record("audio_duration_s", audio_duration)
        metrics.save(digests_dir)
        logger.info("Pipeline summary: %s", metrics.summary())
    except Exception as exc:
        logger.warning("Metrics save failed (non-fatal): %s", exc)

    _digest_marker_md = digests_dir / (
        f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}.md"
    )
    if episode_published or _digest_marker_md.exists():
        write_publish_complete_marker(
            publish_marker,
            show_slug=config.slug,
            episode_num=episode_num,
            date_iso=today.isoformat(),
        )

    logger.info("=== %s complete ===", config.name)


# ---------------------------------------------------------------------------
# The episode's video half (Oct 18 2026, the separate video job)
# ---------------------------------------------------------------------------
# These four were inline in run() — two closures and the code after the
# audio-first checkpoint. They are module-level so the separate video job
# (run_video_phase, .github/workflows/render-video.yml) runs exactly the code
# an inline run runs: the bodies are moved verbatim and every variable they
# read from run() is now a keyword argument.

def _make_feed_writer(
    *, args, config, metrics, audio_duration, digests_dir, episode_num, final_mp3,
    rss_audio_url, rss_path, title_hook, today, today_str, x_thread,
) -> "callable":
    """The episode's feed writer: once before the video (audio first), again
    with the YouTube link after it, on the same GUID."""
    def _write_rss_feed(youtube_long_url: str = "", *, refresh: bool = False,
                        youtube_public_at: str = "") -> None:
        _t_rss = time.monotonic()
        if not (final_mp3 and final_mp3.exists()):
            return
        from engine.publisher import update_rss_feed
        from engine.audio import format_duration

        # Russian shows get a Russian episode-number prefix — the
        # listing is read by Russian speakers ("Episode 49" looked
        # foreign in an otherwise-Russian feed).
        _ep_prefix = "Выпуск" if args.show in _RUSSIAN_SHOWS else "Ep"
        _ep_word = "Выпуск" if args.show in _RUSSIAN_SHOWS else "Episode"
        # Capped at 100 chars via engine.titles. YouTube ingests this feed
        # directly and silently rewrites anything longer, cutting mid-word
        # ("...how coral reef fis...") and emailing afterwards to say no
        # action is required. 75% of items were over the cap before this.
        from engine.titles import episode_title as _build_episode_title
        episode_title = _build_episode_title(
            title_hook,
            episode_num,
            prefix=_ep_prefix,
            fallback=f"{config.name} - {_ep_word} {episode_num} - {today_str}",
        )
        # Use a short summary for the RSS description (first ~500 chars at sentence boundary)
        # to avoid overwhelming podcast app UIs with the full digest.
        _desc_limit = 500
        if len(x_thread) > _desc_limit:
            _cut = x_thread[:_desc_limit].rfind(". ")
            episode_desc = x_thread[:_cut + 1] + " ..." if _cut > 100 else x_thread[:_desc_limit] + "..."
        else:
            episode_desc = x_thread
        # The email ask (Dec 1 2026): directly under the summary, where a
        # listener in a podcast app reads, instead of at the foot of the
        # notes under the sources, every chapter and the disclosure (it is
        # dropped from the footer below). English shows on the one network
        # email only; never blocks the publish.
        _email_ask_here = _nerra_daily_ask_ok(config, args.show)
        if _email_ask_here:
            try:
                from engine.publisher import nerra_daily_signup_markdown
                _email_md = nerra_daily_signup_markdown(
                    config.publishing.base_url, config.slug, episode_num)
            except Exception as _email_exc:  # noqa: BLE001
                logger.warning("Email line for show notes failed (non-fatal): %s", _email_exc)
                _email_md = ""
            if _email_md:
                episode_desc = episode_desc.rstrip() + "\n\n" + _email_md
            else:
                _email_ask_here = False
        # Sources line (Sep 24 2026, engine.show_notes): the feed copy had
        # every Source: line scrubbed, so a listener in Apple or Spotify saw
        # no source at all while the blog post listed them. Publisher
        # domains, each linked, publishers before social posts, at most
        # eight. Read from the digest; never blocks the publish.
        try:
            from engine.show_notes import sources_footer as _sources_footer
            _src_line = _sources_footer(
                x_thread or "",
                language=str(getattr(config.publishing, "rss_language", "en") or "en"),
            )
        except Exception as _src_exc:  # noqa: BLE001 — the notes ship without it
            logger.warning("Sources line for show notes failed (non-fatal): %s", _src_exc)
            _src_line = ""
        if _src_line:
            episode_desc = episode_desc.rstrip() + "\n\n" + _src_line
            metrics.record("show_notes_sources", len(_src_line.split(" · ")))
        # Chapter timestamps (Nov 11 2026, engine.audio_chapters): Spotify
        # builds chapters only from "0:00 Title" lines in the description,
        # and most apps linkify them. YouTube's list, 30 s apart for Spotify.
        try:
            from engine.audio_chapters import chapter_timestamp_block
            _ch_block = chapter_timestamp_block(
                digests_dir / f"chapters_ep{episode_num:03d}.json",
                language=str(getattr(config.publishing, "rss_language", "en") or "en"),
            )
        except Exception as _ch_exc:  # noqa: BLE001 — the notes ship without it
            logger.warning("Chapter timestamps for show notes failed (non-fatal): %s", _ch_exc)
            _ch_block = ""
        if _ch_block:
            episode_desc = episode_desc.rstrip() + "\n\n" + _ch_block
        # Corrections (Oct 1 2026, engine/corrections.py): the corrected
        # episode's own note, and the "Correction to episode N" line the
        # policy page promises on the NEXT episode. "" on an ordinary day.
        try:
            from engine.show_notes import append_show_notes_extras as _notes_extras
            episode_desc = _notes_extras(
                episode_desc, digests_dir, episode_num,
                language=str(getattr(config.publishing, "rss_language", "en") or "en"),
                episode_date=today.strftime("%Y-%m-%d"))
        except Exception as _corr_exc:  # noqa: BLE001 — never block publish
            logger.warning("Show-notes corrections failed (non-fatal): %s", _corr_exc)
        _rss_disclosure = _rss_disclosure_for(config, args.show)
        episode_desc = episode_desc.rstrip() + "\n\n" + _rss_disclosure
        # If the episode landed on YouTube, surface the watch link in
        # the RSS description so listeners on every podcast app can
        # click through to the video version.
        if youtube_long_url:
            # A long-form scheduled for later in the day (engine/release_
            # schedule.py, Oct 17 2026) says when it goes public, so the link
            # never reads as broken in the hours before.
            _when = f" (public from {youtube_public_at})" if youtube_public_at else ""
            episode_desc += f"\n\n🎬 Watch on YouTube{_when}: {youtube_long_url}"

        # Drive listeners from the podcast apps back to the website: link the
        # network home page plus this episode's blog page (full show notes,
        # transcript, and sources). The blog page only exists for shows in
        # NETWORK_SHOWS, so gate the per-episode link on membership and fall
        # back to the network home page otherwise. The footer is markdown;
        # publisher._markdown_to_rss_html renders it to real <a> anchors.
        try:
            from generate_html import NETWORK_SHOWS as _NETWORK_SHOWS_RSS
            _has_blog = config.slug in _NETWORK_SHOWS_RSS
        except Exception:  # noqa: BLE001 — never let show-notes linking break RSS
            _has_blog = False
        from engine.publisher import build_show_notes_footer
        _notes_footer = build_show_notes_footer(
            config.publishing.base_url,
            config.slug,
            episode_num,
            has_blog=_has_blog,
            channel="ru" if args.show in _RUSSIAN_SHOWS else "en",
            personal_ask=_personal_ask_ok(config),
            personal_trial_days=_env_int_or_zero("STRIPE_TRIAL_DAYS"),
            email_line=not _email_ask_here,
        )
        if _notes_footer:
            episode_desc += "\n\n" + _notes_footer
        # Sponsor (Dec 8 2026, engine.sponsors): a booked sponsor's labelled
        # line, after the network's own links and before the sister brand.
        # "" when nothing is booked, which is every show until one is.
        try:
            from engine.sponsors import description_line as _sponsor_line
            _sponsor_md = _sponsor_line(
                config.slug, episode_num, surface="podcast", on=today,
                language=str(getattr(config.publishing, "rss_language", "en") or "en"),
                markdown=True,
            )
        except Exception as _sponsor_exc:  # noqa: BLE001 — never block publish
            logger.warning("Sponsor line failed (non-fatal): %s", _sponsor_exc)
            _sponsor_md = ""
        if _sponsor_md:
            episode_desc += "\n\n" + _sponsor_md
        # Sister brand (Dec 1 2026, engine.sister_brands): one labelled line
        # for the studio product paired with this show, LAST, after the
        # network's own links and signup ask. "" for an unpaired show.
        try:
            from engine.sister_brands import description_line as _brand_line
            _brand_md = _brand_line(
                config.slug, episode_num, surface="podcast", on=today,
                language=str(getattr(config.publishing, "rss_language", "en") or "en"),
                markdown=True,
            )
        except Exception as _brand_exc:  # noqa: BLE001 — never block publish
            logger.warning("Sister-brand line failed (non-fatal): %s", _brand_exc)
            _brand_md = ""
        if _brand_md:
            episode_desc += "\n\n" + _brand_md

        # If no R2 URL but analytics is enabled, build URL and prefix it
        feed_audio_url = rss_audio_url
        if not feed_audio_url and config.analytics.enabled:
            from engine.publisher import apply_op3_prefix
            raw_url = f"{config.publishing.base_url}/{config.publishing.audio_subdir}/{final_mp3.name}"
            feed_audio_url = apply_op3_prefix(raw_url, config.analytics.prefix_url)
            logger.info("OP3 prefixed URL: %s", feed_audio_url)

        # Build chapters URL for RSS if chapter JSON was written
        chapters_url = None
        chapters_json_ep = digests_dir / f"chapters_ep{episode_num:03d}.json"
        if chapters_json_ep.exists():
            chapters_url = (
                f"{config.publishing.base_url}/{config.publishing.audio_subdir}"
                f"/chapters_ep{episode_num:03d}.json"
            )

        # Build transcript URL for RSS if transcript JSON was written
        transcript_url = None
        _ep_prefix = f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}"
        transcript_json = digests_dir / f"{_ep_prefix}_transcript.json"
        if transcript_json.exists():
            transcript_url = (
                f"{config.publishing.base_url}/{config.publishing.audio_subdir}"
                f"/{_ep_prefix}_transcript.json"
            )
        # Oct 1 2026: the WebVTT beside it is the transcript Apple Podcasts
        # and the Podcasting 2.0 apps actually read (the JSON is a raw
        # Whisper dump); same timebase, same directory, served by Pages.
        transcript_vtt_url = None
        transcript_vtt = digests_dir / f"{_ep_prefix}_transcript.vtt"
        if transcript_vtt.exists():
            # Dec 28 2026: in the script's words where they sound the same, as
            # the captions are. An app showed "Keeve" for Kyiv, and a Russian
            # lesson's English in Russian letters.
            _reader_txt = digests_dir / f"{_ep_prefix}_reader.txt"
            if _reader_txt.exists():
                from engine.caption_text import vtt_as_written
                logger.info("Published transcript: %d run(s) in the script's words", vtt_as_written(
                    transcript_vtt, transcript_json, _reader_txt.read_text(encoding="utf-8")))
            transcript_vtt_url = (
                f"{config.publishing.base_url}/{config.publishing.audio_subdir}"
                f"/{_ep_prefix}_transcript.vtt"
            )

        # Channel description shape (May 2026 audit): Apple Podcasts /
        # Spotify list pages truncate around 150 characters, so the
        # FIRST sentence has to sell the show. Putting the AI disclosure
        # ahead of (or inline with) the show pitch ate the entire
        # truncation window. Now: show pitch first, AI disclosure
        # appended in parentheses at the end. Apple's full-detail page
        # still shows everything; the listing-card preview shows the
        # punchy line.
        channel_desc_with_disclosure = (
            config.publishing.rss_description.rstrip()
            + "\n\n"
            + _rss_disclosure_for(config, args.show)
        )

        logger.info("Updating RSS feed: %s", config.publishing.rss_file)
        update_rss_feed(
            rss_path=rss_path,
            episode_num=episode_num,
            episode_title=episode_title,
            episode_description=episode_desc,
            episode_date=today,
            mp3_filename=final_mp3.name,
            mp3_duration=audio_duration,
            mp3_path=final_mp3,
            base_url=config.publishing.base_url,
            audio_subdir=config.publishing.audio_subdir,
            channel_title=config.publishing.rss_title,
            channel_link=config.publishing.rss_link,
            channel_description=channel_desc_with_disclosure,
            channel_language=config.publishing.rss_language,
            channel_author=config.publishing.rss_author,
            channel_email=config.publishing.rss_email,
            channel_image=config.publishing.rss_image,
            channel_category=config.publishing.rss_category,
            channel_subcategory=getattr(config.publishing, "rss_subcategory", ""),
            channel_category2=getattr(config.publishing, "rss_category2", ""),
            channel_subcategory2=getattr(config.publishing, "rss_subcategory2", ""),
            channel_keywords=getattr(config.publishing, "rss_keywords", ""),
            guid_prefix=config.publishing.guid_prefix,
            format_duration_func=format_duration,
            audio_url=feed_audio_url,  # Use R2/OP3-prefixed URL if available
            chapters_url=chapters_url,
            transcript_url=transcript_url,
            transcript_vtt_url=transcript_vtt_url,
            # Podcasting 2.0 channel tags. Aug 2026: funding now points at
            # the support/donations page (the highest-intent surface a
            # podcast app offers — Apple renders it as a "Support" button);
            # the page itself cross-sells the free account + membership,
            # so the old "subscribe" ask is still one tap away.
            funding_url=f"{config.publishing.base_url}/support.html",
            funding_label="Support the Nerra Network",
            person_name=config.publishing.host_name or "Patrick",
            # An AI host's person tag points at her own page, never at
            # Patrick's About page (Sep 2026 §2b).
            person_url=(
                f"{config.publishing.base_url}/mira.html" if _is_ai_host(config)
                else f"{config.publishing.base_url}/about.html"
            ),
            # Item <link> = the episode's blog post (player + notes +
            # transcript), the page podcast apps open as "episode website".
            # Was the MP3 (Sep 4 2026 flagship pass).
            episode_page_url=(
                f"{config.publishing.base_url}/blog/{config.slug}/ep{episode_num:03d}.html"
            ),
            keep_existing_guid=refresh,
        )
        # Alias feeds (Tesla tesla_podcast.rss → podcast.rss): byte copy,
        # self-link stays on the canonical file so directories do not split.
        from engine.publisher import write_rss_aliases
        write_rss_aliases(
            rss_path,
            getattr(config.publishing, "rss_aliases", None) or [],
        )

        if refresh:
            return
        metrics.record("rss_update_duration_s", round(time.monotonic() - _t_rss, 2))

        # 11b. Notify podcast directories (best-effort, non-blocking).
        # CI no longer duplicates this ping after commit (May 2026 audit).
        from engine.publisher import notify_directories
        rss_url = f"{config.publishing.base_url}/{config.publishing.rss_file}"
        notify_directories(rss_url, show_name=config.publishing.rss_title)

    return _write_rss_feed


def _make_blog_writer(
    *, args, config, digest_md, episode_num, hook, today, x_thread,
) -> "callable":
    """The episode's blog-post writer: before the video and again with its links."""
    def _write_blog_post(youtube_long_url: str = "", youtube_short_url: str = "",
                         *, refresh: bool = False, long_release: str = "",
                         short_release: str = "") -> None:
        try:
            from engine.blog import extract_blog_metadata, generate_blog_post_html
            from generate_html import generate_blog_index, _get_jinja_env, NETWORK_SHOWS as _NS
            from engine.publish_guards import check_publish_guards

            # News shows: the no-Sources check ran before synthesis (where a
            # stop costs nothing published). By here the audio and the feed
            # are out, so a page that lost its Sources is warned, never
            # a failed run that leaves the episode uncommitted.
            _src_fails = [] if refresh else [
                f for f in check_publish_guards(
                    config=config, digest_md=x_thread or "", chapters=None,
                )
                if "no Sources" in f
            ]
            for _sf in _src_fails:
                logger.warning("::warning::Publish guard (after publish): %s", _sf)

            if config.slug in _NS:
                _blog_env = _get_jinja_env()
                _blog_meta = extract_blog_metadata(x_thread, config.slug, digest_md.name if digest_md else "", file_path=digest_md)
                _blog_meta["episode_num"] = episode_num
                # Oct 18 2026: generate_html sets _md_path; without it the
                # post rendered here (and pushed by the audio-first
                # checkpoint, live for the whole video half) had no claims
                # panel, chapters, corrections box or episode share card.
                if digest_md:
                    _blog_meta["_md_path"] = Path(digest_md)
                # Merge any just-generated translation tracks so the switcher +
                # badges render on today's post (the .md/x_thread carry neither).
                try:
                    from generate_html import _attach_translations
                    _attach_translations(config.slug, _NS[config.slug], [_blog_meta])
                except Exception:  # noqa: BLE001 — non-fatal SEO/UX enhancement
                    pass
                _blog_html = generate_blog_post_html(
                    x_thread, _blog_meta, _NS[config.slug], _blog_env,
                    youtube_url=youtube_long_url,
                    youtube_short_url=youtube_short_url,
                    youtube_release=long_release,
                    youtube_short_release=short_release,
                )
                _blog_dir = PROJECT_ROOT / "blog" / config.slug
                _blog_dir.mkdir(parents=True, exist_ok=True)
                _blog_path = _blog_dir / f"ep{episode_num:03d}.html"
                from engine.utils import strip_lone_surrogates as _scrub
                _blog_path.write_text(_scrub(_blog_html), encoding="utf-8")
                logger.info("Blog post written: %s", _blog_path)

                # Regenerate blog index (per-show + network)
                generate_blog_index(config.slug)
                logger.info("Blog index regenerated for %s", config.slug)

                from generate_html import generate_network_blog_index as _gen_net_blog
                _gen_net_blog()
                logger.info("Network blog index regenerated")

                from engine.blog import regenerate_blog_rss_for_show_slug
                _rss_blog = regenerate_blog_rss_for_show_slug(config.slug, PROJECT_ROOT)
                if _rss_blog:
                    logger.info("Blog RSS regenerated: %s", _rss_blog.name)
            else:
                logger.debug("Show %s not in NETWORK_SHOWS, skipping blog generation", config.slug)
        except Exception as exc:
            logger.warning("Blog post generation failed (non-fatal): %s", exc)

    return _write_blog_post


def _run_video_stage(
    *, args, config, metrics, tracker, digests_dir, episode_num, extra_context,
    final_mp3, hook, r2_audio_url, summaries_json, today, today_str, x_thread,
    _write_blog_post, _write_rss_feed,
) -> None:
    """Render and upload the episode's video, then put its links in the feed
    item and the blog post and attach the video-podcast edition."""
    # YouTube results are still produced by the existing _publish_youtube
    # for this iteration. Full move coming in follow-up PRs.
    _t_yt = time.monotonic()
    chapters_path_for_yt = digests_dir / f"chapters_ep{episode_num:03d}.json"
    youtube_urls = _publish_youtube(
        config,
        episode_num=episode_num,
        today=today,
        today_str=today_str,
        hook=hook or "",
        digest_text=x_thread,
        final_mp3=final_mp3,
        audio_url=r2_audio_url or "",
        chapters_path=chapters_path_for_yt,
        digests_dir=digests_dir,
        args=args,
        tracker=tracker,
    )
    # Feed image spend back into the credit tracker. grok_imagine.py has
    # always computed this cost and logged it, but nothing carried it
    # into the episode summary — so the reported per-episode total left
    # out the images entirely (July 28 2026).
    try:
        from engine.grok_imagine import picture_model
        from engine.tracking import record_image_usage
        _img_cost = float(youtube_urls.get("grok_image_cost_usd", 0.0) or 0.0)
        _img_count = int(youtube_urls.get("grok_images_generated", 0) or 0)
        if _img_cost or _img_count:
            record_image_usage(
                tracker, _img_count, _img_cost,
                model=picture_model(config, episode_num),
            )
        # Hook-Short motion clip spend (Oct 2 2026). pipeline.record_youtube_
        # outcomes has recorded this as a METRIC since Sep 22; a metric is
        # not a cost line, and no credit file carried it. A billed request
        # that landed no clip (variant != motion_open) still cost money.
        from engine.tracking import record_motion_clip_usage
        _motion_cost = float(youtube_urls.get("hook_short_motion_cost_usd", 0.0) or 0.0)
        if _motion_cost:
            record_motion_clip_usage(
                tracker,
                int(youtube_urls.get("hook_short_motion_clips")
                    or (youtube_urls.get("hook_short_motion") == "motion_open")),
                _motion_cost,
                model=str(youtube_urls.get("hook_short_motion_model") or ""),
            )
        # Dec 28 2026: the long-form's opening clip (engine/long_form_motion.py)
        # was priced and logged since Dec 1 and stood in no cost file.
        _open_cost = float(youtube_urls.get("long_form_motion_cost_usd", 0.0) or 0.0)
        if _open_cost:
            record_motion_clip_usage(
                tracker, int(youtube_urls.get("long_form_motion") == "long_motion_open"),
                _open_cost, model=str(youtube_urls.get("long_form_motion_model") or ""))
        # The July 28 cost pass shipped record_render_seconds with no
        # caller, so `render.video_seconds` was always 0.0 and the "video
        # render: N min" line could never print. The video stage is the
        # episode's largest wall-clock item (~20 min on Tesla) — the one
        # number that says whether the single-pass render is worth having.
        from engine.tracking import record_render_seconds
        record_render_seconds(tracker, time.monotonic() - _t_yt)
    except Exception as exc:  # never let accounting break a publish
        logger.warning("Image cost accounting failed (non-fatal): %s", exc)

    youtube_long_url = youtube_urls.get("long_url", "")
    youtube_short_url = youtube_urls.get("short_url", "")
    # Oct 18 2026: a scheduled long-form (since Oct 25, the Short's slot) is private until
    # then. The X teaser and the blog's "Watch on YouTube" button linked it
    # straight away ("Video unavailable" for 5-12 hours); the feed already
    # says when it goes public. Neither links it while it is scheduled.
    from engine.release_schedule import is_still_scheduled as _still_scheduled
    youtube_long_scheduled = _still_scheduled(youtube_urls.get("long_publish_at") or "")
    if youtube_long_url and not youtube_long_scheduled:
        extra_context["youtube_url"] = youtube_long_url
    if youtube_short_url:
        extra_context["youtube_short_url"] = youtube_short_url
    if youtube_urls.get("x_clip_path"):
        extra_context["x_clip_path"] = youtube_urls["x_clip_path"]
    for _k in ("x_long_url", "x_long_subtitles_url"):
        if youtube_urls.get(_k):
            extra_context[_k] = youtube_urls[_k]
    # Record YouTube publishing outcomes (extracted to engine/pipeline.py
    # as the first step of the larger run_show.py phase extraction effort
    # identified in the May 2026 review).
    from engine.pipeline import record_youtube_outcomes

    try:
        record_youtube_outcomes(
            metrics,
            youtube_urls,
            time.monotonic() - _t_yt,
            config=config,
        )
    except Exception:
        # Never let metrics recording break a successful publish
        logger.warning("post-publish metrics recording failed (non-fatal)", exc_info=True)

    # Medium item: Record actual quota units consumed this episode for
    # better live visibility (still here for now; will move in a follow-up).
    try:
        from engine.youtube_quota import estimate_episode_units

        q = estimate_episode_units(
            publish_long_form=bool(youtube_long_url),
            publish_shorts=bool(youtube_short_url),
            with_thumbnail=True,
            with_playlist=True,
            with_caption_track=bool(youtube_long_url),
        )
        metrics.record("youtube_quota_units_this_episode", q.units)
        metrics.record("youtube_uploads_this_episode", q.uploads)
    except Exception as exc:
        logger.debug("Could not record YouTube quota metrics: %s", exc)

    # NOTE (Aug 2026): everything below used to live INSIDE the except
    # handler above, so it only ran when estimate_episode_units raised —
    # i.e. never. The keys engine/pipeline.record_youtube_outcomes also
    # records (smart-Shorts offsets/counters, gallery_skipped_reason)
    # were deleted from here as duplicates; shorts_ab and the Grok
    # degradation surface below are recorded NOWHERE else, and the
    # Shorts A/B spend report has been reading an absent counter since
    # the block broke.
    try:
        # Shorts motion A/B (July 2026). Recorded on every episode of an
        # enrolled show, including all-stills days, so the report can tell
        # "control only today" apart from "the experiment stopped running"
        # — and so its real spend is read from metrics rather than assumed
        # from the config's ceiling.
        if youtube_urls.get("shorts_ab"):
            metrics.record("shorts_ab", youtube_urls["shorts_ab"])
        # Surface the first 5 Grok Imagine failure messages when the
        # provider is grok / hybrid AND the run produced 0 images. Tells
        # the operator WHY the slideshow fell back to the cover (bad
        # API key, model identifier, request format, rate limit, etc.)
        # instead of having to dig through GitHub Actions logs.
        if youtube_urls.get("grok_image_failures"):
            metrics.record(
                "grok_image_failures",
                youtube_urls["grok_image_failures"],
            )
        # Loud, actionable signal when a Grok-enabled show ships a DEGRADED
        # slideshow — i.e. Grok Imagine produced fewer than 2 usable images so
        # the video fell back to the static cover. With six shows now on Grok,
        # a silent outage (bad key / model id / rate limit) would quietly
        # degrade many uploads; this surfaces it as a GitHub annotation +
        # metric instead of hiding in the per-episode JSON. Only fires for
        # grok/hybrid shows that actually published video.
        _img_provider = str(youtube_urls.get("image_provider") or "")
        if _img_provider in ("grok", "hybrid"):
            _imgs = int(youtube_urls.get("grok_images_generated", 0) or 0)
            metrics.record("grok_slideshow_degraded", _imgs < 2)
            if _imgs < 2:
                _why = "; ".join(youtube_urls.get("grok_image_failures") or []) \
                    or "no failure detail captured"
                # Which degraded path actually shipped (June 2026): the
                # gallery-library fallback rescues most degraded days now;
                # the static cover is the last resort.
                _fb = (
                    "the show's gallery-library scenes"
                    if youtube_urls.get("visual_fallback") == "library"
                    else "the static cover"
                )
                print(
                    f"::warning::Grok Imagine produced only {_imgs} image(s) "
                    f"for {args.show} — the video shipped with {_fb} "
                    f"as a fallback. Cause: {_why}",
                    flush=True,
                )
                logger.warning(
                    "Grok slideshow degraded for %s: %d images (fell back to "
                    "%s). Cause: %s", args.show, _imgs, _fb, _why,
                )
    except Exception:
        logger.warning("post-publish step failed (non-fatal)", exc_info=True)

    # 12d. The YouTube links reach the feed item and the blog post. The
    # episode is already out: a failure here costs a link, never the
    # newsletter or the X post that follow.
    if youtube_long_url:
        try:
            from engine.release_schedule import describe_public_at as _describe_public_at
            _write_rss_feed(youtube_long_url, refresh=True,
                            youtube_public_at=_describe_public_at(
                                youtube_urls.get("long_publish_at") or ""))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Feed refresh with the YouTube link failed (non-fatal): %s", exc)
    if youtube_long_url or youtube_short_url:
        # Oct 28 2026: the post links the hook Short only once it is public
        # too (the template falls back to it when the long-form is absent).
        # Oct 31 2026: a scheduled video's button goes in hidden with its
        # release instant and the site script shows it then — nothing
        # rebuilt the post at release, so most posts never linked theirs.
        _short_scheduled = _still_scheduled(youtube_urls.get("short_publish_at") or "")
        _write_blog_post(
            youtube_long_url, youtube_short_url, refresh=True,
            long_release=(youtube_urls.get("long_publish_at") or "") if youtube_long_scheduled else "",
            short_release=(youtube_urls.get("short_publish_at") or "") if _short_scheduled else "")

    # 12b. Video podcast (July 2026 pilot). The episode's long-form MP4 was
    # uploaded to R2 during the YouTube stage; attach it to the summaries
    # record and rebuild the separate <show>_podcast.video.rss. Apple wants
    # the video edition as its own show, so the audio feed is untouched.
    # Entirely best-effort: a video failure never affects the audio publish.
    if config.video_podcast.enabled:
        try:
            _video_track = (youtube_urls or {}).get("video_podcast")
            if _video_track:
                from engine.summaries_io import upsert_video
                upsert_video(summaries_json, episode_num, _video_track)
                # Also record it in the durable per-show index. summaries is
                # truncated to 30 records, so without this the episode leaves
                # the feed a month from now and Apple de-lists it — and the
                # MP4 stays in R2 forever with nothing pointing at it.
                from engine.video_index import record_from_track
                record_from_track(
                    config, episode_num, _video_track,
                    date=f"{today:%Y-%m-%d}",
                    title=(f"Ep {episode_num}: {hook}" if hook
                           else f"Episode {episode_num}"),
                )
            from engine.video_feed import build_video_feed_for_show
            _vf = build_video_feed_for_show(config, PROJECT_ROOT)
            if _vf:
                logger.info("Video podcast feed: %s (%d episodes)",
                            _vf[0].name, _vf[1])
        except Exception as exc:  # noqa: BLE001 — never block the publish
            logger.warning("Video podcast step failed (non-fatal): %s", exc)


def _render_x_clean_clip(audio, cover_path, work_dir, base_name, short_kwargs,
                         background=None):
    """The hook Short re-rendered for X with no YouTube asks (Nov 8 2026).

    Same audio window, scenes, captions, hook and fact cards as the YouTube
    Short; no subscribe pill and no end card, so the clip ends on the
    episode and asks for nothing X cannot do. *background* (Dec 28 2026) is
    the picture track the Short was composed over: the X copy is composed
    over the same file instead of rendering it a second time. Returns the MP4
    path, or ``None`` on any failure (the caller posts the YouTube copy as
    before).
    """
    try:
        from engine.video import build_short_video

        out = Path(work_dir) / f"{base_name}_x_clip.mp4"
        kwargs = dict(short_kwargs)
        kwargs.update(subscribe_pill=None, end_card=False, end_card_image_path=None,
                      background_path=background)
        build_short_video(audio, cover_path, out, **kwargs)
        return out if out.exists() and out.stat().st_size > 0 else None
    except Exception as exc:  # noqa: BLE001 — X falls back to the YouTube copy
        logger.warning("X clip without YouTube asks failed (%s): posting the "
                       "YouTube copy", exc)
        return None


def _long_form_overlays(config, *, transcript_path, episode_s, result) -> "dict | None":
    """The long-form's rundown card and subscribe pill (Nov 8 2026).

    ``None`` when both switches are off or nothing could be built, so the
    render is byte-identical. Records ``long_form_rundown_items`` (0 when
    the card was left out, with the cause in ``long_form_rundown_absent``)
    and ``long_form_subscribe_pills``.
    """
    yt = getattr(config, "youtube", None)
    want_card = bool(getattr(yt, "long_form_rundown_card", False))
    want_pill = bool(getattr(yt, "long_form_subscribe_pill", False))
    if not (want_card or want_pill):
        return None
    overlays: dict = {}
    try:
        from engine import long_form_cards as lfc

        offset = float(getattr(config.audio, "voice_intro_delay", 0.0) or 0.0)
        card = None
        if want_card and transcript_path:
            card = lfc.rundown_card_for_episode(transcript_path, audio_offset=offset)
            result["long_form_rundown_items"] = len(card.items) if card else 0
            if card:
                overlays["rundown"] = card.as_tuple()
            else:
                # The map-cut arm removes the map from the video on purpose.
                result["long_form_rundown_absent"] = (
                    "map_cut" if result.get("long_form_map_cut_s") is not None
                    else lfc.rundown_absent_reason(transcript_path))
        if want_pill:
            total = float(episode_s or 0.0)
            from engine.cadence import episodes_phrase
            windows = lfc.subscribe_windows(
                total, avoid=[(card.start, card.end)] if card else [])
            if windows:
                overlays["subscribe_text"] = (
                    "Subscribe \u00b7 " + episodes_phrase(getattr(config, "slug", "")))
                overlays["subscribe_windows"] = windows
            result["long_form_subscribe_pills"] = len(windows)
    except Exception as exc:  # noqa: BLE001 — never block a render
        logger.warning("Long-form overlays skipped: %s", exc)
        return None
    return overlays or None


def _run_x_stage(
    *, args, config, metrics, tracker, digests_dir, episode_num, episode_published,
    extra_context, final_mp3, hook, today, today_str,
) -> None:
    """Post the episode to X (the clip, or the linked teaser)."""
    # 13. Post to X
    _t_x = time.monotonic()
    # Oct 9 2026: the OUTCOME is recorded, not only the duration. Seven
    # shows posted and nothing said whether a post succeeded, so a silent
    # credential failure on every one of them would have shown nothing.
    # x_posted: True = the teaser posted; False = enabled and did not.
    _x_posted = False
    _x_skip_reason = ""
    # Oct 11 2026: publishing.x_start_date holds a show's first X post (the
    # second wave of shows starts Oct 24 without another deploy).
    _x_live = _x_on(config, today)
    if episode_published and _x_live and not args.skip_x:
        from engine.publisher import post_to_x
        from engine.tracking import record_x_post

        prefix = config.publishing.x_env_prefix
        consumer_key = os.getenv(f"{prefix}CONSUMER_KEY", "")
        consumer_secret = os.getenv(f"{prefix}CONSUMER_SECRET", "")
        access_token = os.getenv(f"{prefix}ACCESS_TOKEN", "")
        access_token_secret = os.getenv(f"{prefix}ACCESS_TOKEN_SECRET", "")

        _x_clip_mode = getattr(config.publishing, "x_post_format", "link") == "clip"
        if _x_clip_mode and all([consumer_key, consumer_secret, access_token,
                                 access_token_secret]):
            # Oct 10 2026 (@nerranetwork): the episode's Short as native
            # video with the hook and no link; the cover if there is no
            # Short; text alone if neither uploads. A linked post costs
            # $0.20 on X's API, this about $0.03. No cross-promo reply: its
            # link would cost another $0.20.
            from engine import x_queue
            from engine.x_post import (
                clip_post_text, has_follow_ask, long_form_reply_text, post_closers,
                post_media)
            if "hook" not in extra_context and locals().get("hook"):
                extra_context["hook"] = hook
            _clip = str(extra_context.get("x_clip_path") or "")
            if not (_clip and Path(_clip).is_file()) and final_mp3 and final_mp3.exists():
                # Oct 11 2026: no Short today (the YouTube policy skipped it,
                # or the show is not on YouTube). X still gets a clip.
                try:
                    from engine.captions import find_transcript_for_episode
                    _tx = find_transcript_for_episode(
                        digests_dir, config.episode.prefix, episode_num,
                        f"{today:%Y%m%d}")
                except Exception:  # noqa: BLE001 — captions are a bonus
                    _tx = None
                _cover = _show_cover_path(config)
                if _cover:
                    _clip = _render_x_only_clip(
                        config, final_mp3=final_mp3, cover_path=_cover,
                        work_dir=digests_dir / "x_tmp", base_name=final_mp3.stem,
                        hook=extra_context.get("hook") or "", transcript_path=_tx)
                    if _clip:
                        metrics.record("x_clip_rendered_for_x", True)
            # Oct 15 2026: the closer rotates, and about one post in four
            # asks for a follow (engine.x_post.post_closers). The ask never
            # costs the hook a word: it is used only when the hook fits whole.
            _x_text = clip_post_text(label=_x_label(config),
                                     hook=extra_context.get("hook") or "",
                                     episode_num=episode_num,
                                     closers=post_closers(config.slug, today))
            metrics.record("x_post_follow_ask", has_follow_ask(_x_text))
            _media_for_x = _clip if (_clip and Path(_clip).is_file()) else _show_cover_path(config)
            _kind = "clip" if _media_for_x and _media_for_x == _clip else (
                "image" if _media_for_x else "none")
            # Oct 11 2026: daytime posting. The post waits for a half-hour
            # slot between 6:30 AM and 7 PM Pacific (engine/x_queue.py);
            # an unconfigured or unreachable queue posts now, as before.
            _queued, _due = x_queue.enqueue(
                show_slug=config.slug, episode_num=episode_num, env_prefix=prefix,
                text=_x_text, media_path=_media_for_x, media_kind=_kind)
            # Oct 17 2026: the full episode, as a reply under this post.
            _long_url = extra_context.get("x_long_url") or ""
            _long_subs = extra_context.get("x_long_subtitles_url") or ""
            if _long_url and _queued:
                _lq, _lwhy = x_queue.enqueue_reply(
                    show_slug=config.slug, episode_num=episode_num, env_prefix=prefix,
                    text=long_form_reply_text(_x_label(config), episode_num),
                    media_url=_long_url, subtitles_url=_long_subs)
                metrics.record("x_long_form_reply", "queued" if _lq else _lwhy)
            elif _long_url:
                # No queue, no parent row to reply under: drop the hosted copy.
                for _u in (_long_url, _long_subs):
                    if _u:
                        x_queue.forget_media(_u)
                metrics.record("x_long_form_reply", "no_parent_queue")
            if _queued:
                # Oct 17 2026: a queued post is handed off, not posted — the
                # x-queue workflow posts it later and its run is the record of
                # delivery. ``x_post_queued`` keeps the dashboard from reading
                # a hand-off as a confirmed post.
                _x_posted = True
                record_x_post(tracker)
                metrics.record("x_post_queued", True)
                metrics.record("x_post_queued_for", _due)
                metrics.record("x_post_media", _kind)
            else:
                _ok, _why, tweet_url, _media = post_media(
                    env_prefix=prefix, text=_x_text,
                    media_paths=[p for p in (_clip, _show_cover_path(config)) if p],
                    label=f"{config.name} ep{episode_num}",
                )
                if _ok:
                    _x_posted = True
                    record_x_post(tracker)
                    metrics.record("x_post_media",
                                   "clip" if _media and _media == _clip
                                   else ("image" if _media else "none"))
            if _clip:
                try:
                    Path(_clip).unlink(missing_ok=True)
                except OSError:
                    pass
        elif all([consumer_key, consumer_secret, access_token, access_token_secret]):
            # Surface the episode hook to the teaser builder (June 2026):
            # the hardcoded teasers carried no episode-specific content,
            # so every day's post read identically except the date.
            if "hook" not in extra_context and locals().get("hook"):
                extra_context["hook"] = hook
            teaser = _build_teaser(config, episode_num, today_str, extra_context)
            tweet_url = post_to_x(
                teaser,
                consumer_key=consumer_key,
                consumer_secret=consumer_secret,
                access_token=access_token,
                access_token_secret=access_token_secret,
            )
            if tweet_url:
                _x_posted = True
                record_x_post(tracker)
                logger.info("Posted to X: %s", tweet_url)

                # Cross-promo follow-up reply (June 2026 growth pass):
                # "Follow @handle" + one sibling-show plug, threaded under
                # the teaser so the teaser itself stays clean. Flag-gated
                # (publishing.x_cross_promo); failure never blocks.
                if getattr(config.publishing, "x_cross_promo", False):
                    try:
                        reply_text = _build_cross_promo_reply(
                            config, today, episode_num
                        )
                        if reply_text:
                            reply_url = post_to_x(
                                reply_text,
                                consumer_key=consumer_key,
                                consumer_secret=consumer_secret,
                                access_token=access_token,
                                access_token_secret=access_token_secret,
                                in_reply_to_tweet_id=tweet_url.rsplit("/", 1)[-1],
                            )
                            if reply_url:
                                record_x_post(tracker)
                                logger.info("Posted cross-promo reply: %s", reply_url)
                    except Exception as exc:
                        logger.warning("Cross-promo reply failed (non-fatal): %s", exc)
        else:
            _x_skip_reason = "no_credentials"
            logger.warning("X credentials missing (prefix=%s). Skipping X post.", prefix)
    elif _x_live and args.skip_x:
        _x_skip_reason = "skip_x"
    elif _x_live:
        _x_skip_reason = "not_published"

    if _x_live:
        metrics.record("x_post_duration_s", round(time.monotonic() - _t_x, 2))
        metrics.record("x_posted", _x_posted)
        if not _x_posted:
            metrics.record("x_post_skipped", _x_skip_reason or "post_failed")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fetch_with_expansion(
    feed_dicts: list[dict],
    keywords: list[str] | None,
    content_tracker,
    min_articles: int = 3,
    config=None,
) -> list[dict]:
    """Fetch articles with progressive search expansion on slow news days.

    Tries increasingly wider search windows (24h → 48h → 72h) and relaxed
    dedup thresholds until at least *min_articles* survive, or all expansion
    stages are exhausted.  This prevents shows like Env Intel from producing
    empty episodes on days when RSS feeds are sparse.

    Even when the article count technically meets *min_articles*, if fewer
    than 30% of configured feeds produced any articles we treat it as a
    content-thin day and continue expanding to gather more material for the
    LLM to work with.
    """
    from engine.fetcher import fetch_rss_articles
    from engine.utils import deduplicate_by_entity

    total_feeds = len(feed_dicts)
    # Minimum fraction of feeds that should contribute content.  If fewer
    # feeds produce articles, we keep expanding even if count >= min_articles.
    _MIN_FEED_HIT_RATIO = 0.30

    expansion_stages = [
        # (cutoff_hours, similarity_threshold, keyword_filter)
        (24, 0.65, True),    # Normal: last 24h, strict dedup, keywords on
        (48, 0.65, True),    # Expand window to 48h
        (72, 0.55, True),    # Expand to 72h, relax dedup
        (72, 0.55, False),   # Drop keyword filter entirely (broader catch)
    ]

    # Per-show override for shows whose cadence is wider than the daily
    # ladder above. The final stage always repeats the widest window with
    # keyword filtering off, mirroring the default shape — dropping
    # keywords is the last resort, never an earlier one, because
    # off-topic volume produces a longer article list and a WORSE digest
    # (Offshore North, 2026-08-04: 46 off-topic articles -> 596 words).
    # Empty list = the default ladder, byte-for-byte.
    _custom_hours = list(getattr(config, "fetch_expansion_hours", []) or [])
    if _custom_hours:
        _custom_hours = sorted({int(h) for h in _custom_hours if int(h) > 0})
        expansion_stages = [
            (h, 0.65 if idx < 2 else 0.55, True)
            for idx, h in enumerate(_custom_hours)
        ]
        expansion_stages.append((_custom_hours[-1], 0.55, False))
        logger.info(
            "Fetch ladder overridden for %s: %s (widest %dh)",
            getattr(config, "slug", "?"),
            " -> ".join(f"{h}h" for h in _custom_hours),
            _custom_hours[-1],
        )

    best_articles: list[dict] = []

    for stage_idx, (cutoff_hours, sim_threshold, use_keywords) in enumerate(expansion_stages):
        kw = keywords if use_keywords else None
        articles = fetch_rss_articles(
            feed_dicts, cutoff_hours=cutoff_hours, keywords=kw,
        )
        logger.info(
            "Fetch (cutoff=%dh, keywords=%s): %d articles",
            cutoff_hours, "on" if use_keywords else "off", len(articles),
        )

        # Drop recurring almanac/evergreen titles (moon calendars, planet-
        # visibility roundups, "this day in history") that feeds republish
        # across episodes. Per-show ``exclude_title_patterns``; no-op when
        # unset, so every other show is unchanged.
        # Oct 14 2026: plus the network list (market-research press
        # releases) — see ``engine.utils.NETWORK_EXCLUDE_TITLE_PATTERNS``.
        from engine.utils import exclude_title_patterns_for
        _excl = exclude_title_patterns_for(config)
        if _excl:
            from engine.utils import drop_excluded_titles
            from engine.utils import exclude_sources_for
            articles, _n_excluded = drop_excluded_titles(
                articles, _excl, sources=exclude_sources_for(config))
            if _n_excluded:
                logger.info(
                    "Excluded %d article(s) matching exclude_title_patterns",
                    _n_excluded,
                )

        # Dec 4 2026 (flagship review): count how many outlets carry each
        # story BEFORE the entity dedup hides it (engine/story_breadth.py).
        # Writes two keys on the article; drops and reorders nothing.
        if config is not None and getattr(config, "story_breadth", True):
            try:
                from engine.story_breadth import mark_story_breadth
                mark_story_breadth(articles, window_headlines=[
                    h for ep in (content_tracker.data.get("episodes", []) or [])[-45:]
                    for h in (ep.get("headlines") or [])
                ])
            except Exception as _sb_exc:  # noqa: BLE001 — never block a run
                logger.warning("Story breadth marking failed (non-fatal): %s", _sb_exc)

        articles = deduplicate_by_entity(
            articles, max_per_entity=2,
            ignore=list(getattr(config, "entity_dedup_ignore", []) or []) if config else None,
        )
        # Reduce dedup lookback for young shows (< 10 episodes) to avoid
        # over-filtering when the content tracker has very few episodes.
        ep_count = len(content_tracker.data.get("episodes", []))
        _cf = getattr(config, "content_freshness", None)
        lookback_days = (_cf and _cf.lookback_days) or (1 if ep_count < 10 else 3)
        _cf_sim = (_cf and _cf.similarity_threshold) or sim_threshold
        articles = content_tracker.filter_recent_articles(
            articles, similarity_threshold=_cf_sim, days=lookback_days,
        )
        logger.info(
            "After dedup (sim=%.2f): %d articles remain",
            sim_threshold, len(articles),
        )

        # Keep the best result seen so far (most articles)
        if len(articles) > len(best_articles):
            best_articles = articles

        if len(articles) >= min_articles:
            # Check feed diversity — if most feeds returned nothing,
            # we likely have thin content even if count looks okay.
            if total_feeds >= 5 and stage_idx < len(expansion_stages) - 1:
                contributing_feeds = len({
                    a.get("source_name", a.get("feed_url", ""))
                    for a in articles
                })
                feed_hit_ratio = contributing_feeds / total_feeds
                if feed_hit_ratio < _MIN_FEED_HIT_RATIO:
                    logger.warning(
                        "Content-thin day: %d articles from only %d/%d feeds "
                        "(%.0f%% < %.0f%% threshold) — expanding search for "
                        "more material ...",
                        len(articles), contributing_feeds, total_feeds,
                        feed_hit_ratio * 100, _MIN_FEED_HIT_RATIO * 100,
                    )
                    continue
            return articles

        logger.info(
            "Only %d articles (need %d) — expanding search...",
            len(articles), min_articles,
        )

    # Return the best result we found across all stages
    return best_articles


def _extract_segment_summaries(
    digest_text: str, segments: list,
) -> dict:
    """Extract 1-2 sentence angle summaries for each evergreen segment.

    Searches the digest for each segment's title heading and captures the
    first couple of sentences as an angle summary.  This is stored in the
    content tracker so future slow-news prompts can enforce freshness.
    """
    import re

    summaries: dict = {}
    for seg in segments:
        title = seg.get("title", "")
        if not title:
            continue
        # Look for the segment title (possibly surrounded by markdown)
        pattern = re.escape(title)
        match = re.search(
            rf"(?:^|\n)(?:\*{{0,2}}|#+\s*).*{pattern}.*(?:\n|$)(.*?)(?:\n\n|\n#|\n\*\*|\Z)",
            digest_text,
            re.IGNORECASE | re.DOTALL,
        )
        if match:
            text = match.group(1).strip()
            # Take first 1-2 sentences (up to ~200 chars)
            sentences = re.split(r"(?<=[.!?])\s+", text)
            summary = " ".join(sentences[:2])[:200]
            if summary:
                summaries[seg["id"]] = summary
    return summaries


def _empty_mandatory_section_issues(item_count_issues: list) -> list:
    """From a digest validator's item-count issues, return only those that
    report a mandatory section with ZERO items (e.g.
    ``Section 'First Principles': 0 items (minimum 1)``).

    A 0-item section is a structural defect: it guts the downstream podcast
    even when the digest clears the character floor (Tesla Ep493 shipped a
    12.7k-char digest with an empty First Principles section, and the
    podcast then dropped the whole main-news body). A soft shortfall like
    ``has only 8 items (minimum 10)`` is usually a formatting mismatch on a
    long digest and is deliberately NOT treated as structural.

    ``0 chars`` covers prose sections validated by length rather than item
    count (e.g. MAB's "The Big Story"), so a genuinely empty prose section
    still triggers a regenerate while a full one does not.

    **2026-09-21 — a section that is ABSENT is structural too.** The
    validator has always emitted ``Section 'X' is missing from digest`` for
    a mandatory section it cannot find, and this function did not match it,
    so an EMPTY section spent the corrective regeneration while a MISSING
    one sailed through. DP Pod shipped four episodes with no Lever segment
    at all — the heart of the show, named in its own spine — and the run
    logged a formatting mismatch and published. A section that is not there
    guts the podcast at least as thoroughly as one that is there and empty.
    """
    return [
        i for i in item_count_issues
        if re.search(r":\s*0\s+(?:items|chars)", i)
        or re.search(r"\bis missing from digest\b", i)
    ]


def _resolve_weekly_summary(
    weekly_summary_segment: bool,
    today: "datetime.date",
    is_deep_dive: bool,
) -> bool:
    """Whether this Sunday episode should include a weekly-summary segment.

    True when the show opts in (``weekly_summary_segment: true``) and today is
    Sunday — UNLESS a deep dive has already claimed this run. A deep dive is an
    explicit operator action (scheduled / ``when: next`` / ``--deep-dive``) with
    its own fixed shape, so it airs unchanged rather than picking up a weekly
    recap beat. The monthly MIT episode is a separate entry point
    (scripts/run_monthly_mit_episode.py) and does not interact here.
    """
    return (
        bool(weekly_summary_segment)
        and today.weekday() == 6  # Monday=0 … Sunday=6
        and not is_deep_dive
    )


def _extract_hook(digest: str) -> str | None:
    """Extract the **HOOK:** line from a generated digest.

    The digest prompts instruct the LLM to include a line like:
        **HOOK:** Scientists just discovered a new way to...

    The Russian shows (Финансы Просто / Привет, Русский!) label the same
    line ``**ЗАГОЛОВОК:**``; both are recognized so the structural-integrity
    gate doesn't fire a wasted regeneration on every Russian episode (and
    the episode title doesn't fall back to a generic "Выпуск N — date").

    Falls back to the first top-of-digest blockquote (``> **<text>**``)
    that appears before any ``###`` section heading. Narrative shows
    (Unintended Consequences) occasionally drop the ``**HOOK:**`` label
    and emit the hook as a leading blockquote instead; without this
    fallback every UC episode after Ep 4 shipped with a generic
    "Episode N — Month DD, YYYY" title in podcast apps.

    Returns the hook text (without the prefix) or *None* if not found.
    """
    import re

    for line in digest.splitlines():
        m = re.match(r"^\s*\*{0,2}(?:HOOK|ЗАГОЛОВОК):?\*{0,2}\s*(.+)", line, re.IGNORECASE)
        if m:
            hook = m.group(1).strip()
            # Strip leftover markdown/brackets the LLM sometimes wraps
            hook = re.sub(r"^\[|\]$", "", hook).strip()
            if hook:
                return hook

    # Fallback: leading blockquote before the first ### heading.
    # Matches `> **<text>**` on its own line. Only the first one wins;
    # blockquotes that appear AFTER a section heading are scene-setting
    # narration, not the title.
    #
    # An unlabelled hook written as a bare first line (SpaceX Ep125/127) is
    # read by Fallback 2 below, which carries a five-word floor. Promoting
    # that line to a blockquote here first (as an earlier Oct 11 fix did)
    # let a two-word show-name line through this fallback as the "hook".
    for line in digest.splitlines():
        if line.lstrip().startswith("###"):
            break
        m = re.match(r"^\s*>\s*\*{1,3}([^*]{10,300})\*{1,3}\s*$", line)
        if m:
            hook = m.group(1).strip()
            if hook:
                return hook

    # Fallback 2 (Oct 11 2026, SpaceX Ep125 and Ep127): the hook written as
    # the first plain line, with neither the label nor the blockquote. That
    # is the line engine.newsletter_body.promote_hook_to_blockquote turns
    # into ``> **hook**`` a few steps later, so the blog and the newsletter
    # showed the hook while the podcast title and the X post went generic
    # ("SpaceX Daily - Episode 127 - October 11, 2026"). Same skips as that
    # promotion (title heading, bold-label metadata, decorative subtitles),
    # but it never looks past the first ### heading, where a first line is
    # narration rather than a hook. It is the ONLY reader of a bare first
    # line: two Oct 11 changes each removed one of the two readers relying
    # on the other, and for a while neither existed. Keep this one.
    for line in digest.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("###"):
            break
        if stripped.startswith("#") or re.match(r"^\*\*[^*]+:\*\*", stripped):
            continue
        fully_bold = re.fullmatch(r"\*\*([^*]+)\*\*", stripped)
        if re.search(r"\*\*[^*]+\*\*", stripped) and not fully_bold:
            continue  # decorative subtitle ("🌍 **Planetterrian Daily** - ...")
        if stripped.startswith((">", "|", "<", "```", "---")) or re.match(r"^(?:[-*]|\d+\.)\s", stripped):
            return None
        text = (fully_bold.group(1) if fully_bold else stripped).strip()
        if len(text.split()) >= 5 and 20 <= len(text) <= 300:
            return text
        return None
    return None


def _extract_short_title(digest: str) -> str | None:
    """Extract the optional ``**TITLE:**`` line from a generated digest.

    Opt-in per show: only a digest prompt that asks for a TITLE line emits
    one (offshore_north's August 2026 v2 prompt — a <=60-char headline for
    podcast apps, distinct from the spoken HOOK, which is a full consequence
    sentence the apps would truncate). Shows without the line return None
    and fall back to the hook everywhere, byte-identical to before.

    The 60-char figure is a WRITING guideline enforced by the prompt, not a
    truncation surface: the hard cap on the RSS item title stays in
    engine.titles (PODCAST_EPISODE_TITLE_MAX) exactly as for every show.
    The sanitizer strips the line from the canonical digest, so it never
    reaches the blog / RSS notes / newsletter (same contract as **HOOK:**).
    """
    import re

    for line in digest.splitlines():
        m = re.match(r"^\s*\*{0,2}TITLE:?\*{0,2}\s*(.+)", line, re.IGNORECASE)
        if m:
            title = m.group(1).strip()
            title = re.sub(r"^\[|\]$", "", title).strip()
            if title:
                return title
    return None


def _without_short_title(digest: str) -> str:
    """*digest* without its ``**TITLE:**`` line, for the title to be asked for
    again (engine/app_title.py). It was written with an opening line that has
    been replaced since, and tells the same story in the same way: SpaceX
    Ep177's was "Orbital Compute Cleared", for what Elon Musk had claimed."""
    lines = digest.splitlines(keepends=True)
    at = next((n for n, line in enumerate(lines) if _extract_short_title(line)), None)
    return digest if at is None else "".join(lines[:at] + lines[at + 1:])


def _clean_digest_for_podcast(digest: str) -> str:
    """Strip metadata from a digest before it is fed to the podcast script prompt.

    Removes URLs, emoji, unicode box-drawing characters, ``Source:`` lines,
    markdown formatting, and raw timestamps so the LLM is less likely to echo
    them into the spoken script.  The *content* (titles, summaries, quotes)
    is preserved.
    """
    import re

    # Oct 10 2026: reader-only sections ("### The Tape" — seven closing
    # prices) never reach the script stage. The prompt said never read it;
    # MAG 7 Ep015 read all seven.
    from engine.listener_noise import strip_reader_only_sections
    digest = strip_reader_only_sections(digest)

    lines: list[str] = []
    for line in digest.splitlines():
        # Drop lines that are just separators (━━━, ----, ====, etc.)
        if re.match(r"^[\s━─═\-=]{4,}$", line):
            continue
        # Drop standalone source attribution lines
        if re.match(r"^\s*(Source|Post|Read more)\s*:", line, re.IGNORECASE):
            continue
        # Drop the HOOK line (already extracted; don't echo into podcast script)
        if re.match(r"^\s*\*{0,2}HOOK:?\*{0,2}\s+", line, re.IGNORECASE):
            continue
        # Strip inline URLs  (keeps surrounding text)
        line = re.sub(r"https?://\S+", "", line)
        # Strip markdown link syntax  [text](url) -> text
        line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)
        # Strip markdown bold/italic markers
        line = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", line)
        # Strip markdown header markers
        line = re.sub(r"^#{1,6}\s+", "", line)
        # Strip emoji and common unicode symbols (broad range)
        line = re.sub(
            r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B50\u2B55"
            r"\u25B2\u25BC\u2580-\u259F\u2500-\u257F"
            r"\U0001F900-\U0001F9FF]+",
            "",
            line,
        )
        # Collapse leftover whitespace
        line = re.sub(r"  +", " ", line).strip()
        lines.append(line)

    cleaned = "\n".join(lines)

    # Collapse repetitive source citation footers that the LLM sometimes echoes
    # multiple times (e.g. "**— phys.org**", "**— r/science**" appearing 4x).
    # This reduces the "suspicious repetition" warnings and gives the podcast
    # stage cleaner material on thin news days.
    cleaned = re.sub(
        r'(\*\*?[-–—]\s*(phys\.org|Science Daily|bioRxiv|r/science|Nature|MIT Technology Review|Fierce Biotech|STAT News|Ars Technica|Harvard|Google News|Quanta|Science News|Lifespan\.io)\*\*?\s*){2,}',
        r'\1',
        cleaned,
        flags=re.IGNORECASE,
    )

    return cleaned


def _reading_copy_options(config) -> dict:
    """What a show leaves to the page (``reading_copy_*`` in its YAML)."""
    return {"essay_once": bool(getattr(config, "reading_copy_essay_once", False)),
            "codes_max": int(getattr(config, "reading_copy_codes_max", 0) or 0)}


def _finished_stories(digest, metrics, *, gate, articles, episode_date, aired=(), essay_once=False,
                      codes_max=0) -> str:
    """The digest as the host reads it on a show that finishes its stories
    before its script (engine/reading_copy.py); the cleaned digest every other
    show gets when that does not work out. Never raises."""
    try:
        from engine import reading_copy as rc
        from engine.fetcher import credit_wire_datelines

        credit_wire_datelines(articles)  # the writers have read more pages since
        copy = rc.build(
            digest, ledger=(getattr(gate, "ledger", None) or getattr(gate, "verified_claims", None) or []),
            articles=articles, date=episode_date, aired=aired, essay_once=essay_once, codes_max=codes_max)
    except Exception as exc:  # noqa: BLE001 — the cleaned digest still makes an episode
        logger.warning("Reading copy failed (non-fatal): %s", exc)
        metrics.record("reading_copy_stories", 0)
        return _clean_digest_for_podcast(digest)
    # Consumer: the register entry finished-stories-read-2026-12-30.
    metrics.record("reading_copy_stories", copy.stories)
    metrics.record("reading_copy_credits", copy.credits)
    logger.info("Reading copy: %d stories, %d credited in their text, %d words",
                copy.stories, copy.credits, len(copy.text.split()))
    for line in copy.dropped:
        logger.info("  not in it: %s", line[:200])
    # A copy that holds under half of the digest's numbered stories has not
    # read the digest (Fascinating Frontiers' rehearsal of Jan 1 2027: three
    # of ten, and an episode too thin to publish): the script gets the digest.
    listed = len(re.findall(r"(?m)^\s*\d+[.)]\s+\*\*", digest or ""))
    if copy.stories * 2 < listed:
        logger.warning("Reading copy holds %d stories of a digest that numbers %d — the script "
                       "is given the digest instead", copy.stories, listed)
        metrics.record("reading_copy_stories", 0)
        return _clean_digest_for_podcast(digest)
    return copy.text if copy.stories else _clean_digest_for_podcast(digest)


def _strip_trailing_sources_block(script: str) -> str:
    """Drop a sources / show-notes list the LLM appended after the script.

    Offshore North Ep001 shipped with the host reading "Sources, show
    notes, not spoken. Canada Ocean Racing..." on air: the prompt asked
    for a SOURCES block after the closing and labelled it not-spoken, but
    nothing downstream removed it, so TTS voiced the label and the list.
    The published show notes are built from the digest, never from the
    script, so anything shaped like a source list at the tail of a script
    is a leak with no legitimate reader.

    Conservative by construction: the cut point must be a short standalone
    heading line (no sentence-ending punctuation) in the last third of the
    script, AND the tail it removes must be under a third of the script —
    so a false positive can never take the closing block with it. A script
    with no such heading is returned unchanged.
    """
    import re

    lines = script.splitlines()
    if len(lines) < 6:
        return script

    max_removed = len(script) // 3

    heading = re.compile(
        r"(?i)^[#*\s>-]*"
        r"(sources?|show\s*notes?|episode\s*notes?|links?|references?|credits?)"
        r"\b[^.!?]{0,60}$"
    )
    start = max(1, (len(lines) * 2) // 3)
    for idx in range(len(lines) - 1, start - 1, -1):
        line = lines[idx].strip()
        if not line or len(line) > 80:
            continue
        if heading.match(line):
            kept = "\n".join(lines[:idx]).rstrip()
            if len(script) - len(kept) <= max_removed:
                return kept
            # Too much would go: this is prose that happens to open with
            # one of those words, not an appended list. Leave it alone.
            return script
    return script


def _clean_podcast_script(
    script: str, host_name: str = "Patrick", dialogue_mode: bool = False,
) -> str:
    """Strip speaker prefixes (Host:, <host_name>:) and stage directions from podcast script.

    This produces clean text suitable for TTS synthesis.

    ``dialogue_mode=True`` (two-host shows, e.g. The DP Pod) keeps the real
    speaker labels (``PATRICK:`` / ``DAN:``) that ``engine.tts_dialogue``
    routes to per-speaker voices — only generic scaffolding prefixes
    (``Host:``, ``Narrator:``, …) are stripped in that mode. All other
    cleaning (metadata lines, stage directions, leaked targets) still runs.
    """
    import re

    script = _strip_trailing_sources_block(script)

    host_prefix = f"{host_name}:"
    # Common speaker/stage-direction prefixes that LLMs generate.
    # These must be stripped so TTS doesn't try to voice them.
    # In dialogue mode the host's own name is a REAL turn label, not
    # scaffolding — leave it (and every other configured speaker) intact.
    # Case variants of the host label too (Sep 2026): the Age of AI
    # personality labels Mira's turns "MIRA:" while host_name is "Mira", and
    # a case-sensitive match would voice the label on a Mira run_show show.
    _host_variants = list(dict.fromkeys([
        host_prefix, host_prefix.upper(), f"{host_name.title()}:",
    ]))
    _SPEAKER_PREFIXES = [
        "Host:",
    ] + ([] if dialogue_mode else _host_variants) + [
        # Russian (Финансы Просто)
        "Ведущая:",
        "Ведущий:",
        # Latin transliterations of Cyrillic host names
        "Olya:",
        "Olga:",
        # Generic
        "Narrator:",
        "Speaker:",
    ]
    parts: list[str] = []
    for line in script.splitlines():
        line = line.strip()
        # Skip stage directions, blank lines, and bracketed notes
        if not line:
            continue
        if line.startswith("["):
            # Nov 13 2026: a segment label echoed from the podcast prompt's
            # "[Both Sides] ..." / "[The Closer Look] ..." instructions at the
            # START of a prose paragraph took the whole paragraph with it.
            # Vancouver Ep051 lost its Both Sides segment (379 words, which
            # the map had promised) and North America Ep045 its Closer Look
            # (416 words), silently. The label goes; the prose after it is
            # spoken. A line that is only a bracketed note ("[Intro music]",
            # "[Pause]") is still dropped whole.
            _label_end = line.find("]")
            _rest = line[_label_end + 1:].strip() if 0 < _label_end <= 60 else ""
            if len(_rest.split()) < 4:
                continue
            line = _rest
        # Skip footer/debug metadata Grok sometimes appends (numeric or word form)
        if re.match(r"(?i)^\(?\s*(word\s*count|total\s*words|character\s*count)\b", line):
            continue
        if re.match(r"(?i)^\(?\s*(approximately\s+)?\d[\d,]*\s+words?\s*\)?$", line):
            continue
        # Skip leaked timing/length targets that the LLM echoes from prompt
        # e.g. "This is a twelve minute podcast", "Target: ninety seconds of audio",
        # "two thousand eight hundred words", "sixty to ninety seconds"
        if re.search(
            r"(?i)\b(word count|script length|target[:\s]+\d|"
            r"\d+\s*[-–]\s*\d+\s*(minute|second|word)|"
            r"producing a \d+|"
            r"at least \d[\d,]*\s*words|"
            r"(thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand)\s+"
            r"(words?|sentences?)\b)",
            line,
        ):
            continue
        if re.match(r"(?i)^content\s*:\s*$", line):
            break
        # Skip title/episode header lines the LLM occasionally generates
        # before the actual script (e.g. "Tesla Shorts Time Daily – Episode 412 – March 19, 2026"
        # or with word-form numbers after pronunciation: "Episode four hundred twelve")
        if re.match(
            r"(?i)^.{3,50}\s*[-–—,]\s*episode\s+.{1,40}\s*[-–—,]\s*"
            r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\b",
            line,
        ):
            continue
        # Also catch simpler variants: "Show Name, Episode N" at end of line
        # (with optional trailing metadata like "Script (Expanded – X words)")
        #
        # ...but NEVER the spoken identity line. The July 30 2026 cold-open
        # pass made build_intro_line emit "Patrick: This is <Show>,
        # episode N." — which this header-stripper matched EXACTLY, so
        # every post-merge episode network-wide shipped without its host
        # ever saying the show's name (verified: SpaceX Ep050/051, MIT
        # Ep123 — MIT never says "Patrick" at all; Introduction chapters
        # lost with it). Title headers are metadata shapes ("Show –
        # Episode 412 – March 19"); a sentence built around "this is" /
        # "вы слушаете" / "and this is" is speech, not a header.
        if not re.search(
            r"(?i)\b(this is|вы слушаете|and this is)\b", line
        ) and re.match(
            r"(?i)^.{3,50},?\s+episode\s+[\w\s]+[,.]?\s*"
            r"(?:script\b.*)?$",
            line,
        ):
            continue
        # Catch title lines with "(Expanded – X words)" or similar metadata suffix
        if re.search(r"(?i)\b(expanded|rewritten|revised)\s*[-–—]\s*.*\bwords?\b", line):
            continue
        # Drop markdown artifacts
        if line in {"**", "*", "__", "—", "–"}:
            continue
        # Drop leaked prompt instruction lines the LLM may echo
        if re.match(r"(?i)^(RULES|NEVER INCLUDE|CONTENT FOCUS|TONE|SCRIPT STRUCTURE|HOST:)\b", line):
            continue
        if re.match(r"(?i)^(Use this exact|Deliver this hook|Narrate EVERY|Here is today)", line):
            continue
        # Drop LLM preambles from retry/expansion responses
        if re.match(r"(?i)^(here(?:\s*'?s?|\s+is)\s+(your|the|my)\s+(expanded|rewritten|revised|updated)|I'?ve\s+(expanded|rewritten))", line):
            continue
        # Drop source attribution lines that survived earlier cleaning
        if re.match(r"(?i)^\s*source\s*:", line):
            continue
        # Strip speaker prefixes (plain and bold markdown variants)
        text = line
        for prefix in _SPEAKER_PREFIXES:
            if line.startswith(prefix):
                text = line[len(prefix):].strip()
                break
            # Also catch **Host:** bold markdown variants
            bold = f"**{prefix[:-1]}:**"  # e.g. "Host:" → "**Host:**"
            if line.startswith(bold):
                text = line[len(bold):].strip()
                break
        if text:
            parts.append(text)

    joined = "\n\n".join(parts).strip()

    # Defense-in-depth: break wall-of-text paragraphs at sentence boundaries.
    # Grok-4 intermittently produces single mega-paragraphs (500+ chars) per
    # topic instead of natural 1-2 sentence paragraphs.  TTS reads these
    # without pauses, which sounds unnatural.  Split long paragraphs into
    # ~2 sentence chunks so TTS inserts natural breathing pauses.
    joined = _break_long_paragraphs(joined)

    # Second pass: strip any speaker prefixes — both at line/paragraph starts
    # (exposed by _break_long_paragraphs) and mid-sentence (when the LLM puts
    # multiple Host: segments on a single line).
    for prefix in _SPEAKER_PREFIXES:
        escaped = re.escape(prefix)
        # At line/paragraph starts
        joined = re.sub(r"^" + escaped + r"\s*", "", joined, flags=re.MULTILINE)
        # Mid-sentence: "sentence. Host: Next" → "sentence. Next"
        joined = re.sub(r"(?<=[.!?])\s+" + escaped + r"\s*", " ", joined)
    # Collapse blank lines that prefix removal may have created
    joined = re.sub(r"\n{3,}", "\n\n", joined).strip()

    return joined


def _normalize_tst_opening(script: str) -> str:
    """Force the exact required TST branding in the opening welcome lines.

    The prompt contains very strict rules, but the model still occasionally
    produces variants like "Tesla Short's Time", "Tesla Shorts Time. Daily",
    or drops the canonical framing line. This post-processing normalizer
    makes the spoken intro bulletproof.

    July 2026 (network editorial pass): the target brand is "Tesla Shorts
    Time" — WITHOUT "Daily". This normalizer was the missed second half of
    the June-10 brand decision: the June-20 generator fix
    (``_correct_common_llm_text_mistakes``) drops the LLM-appended "Daily",
    but this runner-side normalizer ran AFTER it and rewrote the intro back
    TOWARD "Tesla Shorts Time Daily" — so "Daily" still shipped spoken in
    14/14 post-fix episodes. The optional ``Daily`` (with any separating
    punctuation) is consumed by the match so no ", episode"-style artifacts
    are left behind.
    """
    import re

    lines = script.splitlines(keepends=True)
    if not lines:
        return script

    # Fix common show name variants in the first ~4 lines (the welcome block)
    for i in range(min(4, len(lines))):
        original = lines[i]
        # Normalize all common manglings of the show name; consume a stray
        # trailing "Daily" (and the punctuation gluing it on) so the spoken
        # brand matches the listing brand "Tesla Shorts Time".
        fixed = re.sub(
            r"(?i)\bTesla\s+Short'?s?\s+Time(?:[.,;\s]*Daily)?\b",
            "Tesla Shorts Time",
            original,
        )
        lines[i] = fixed

    return "".join(lines)


# "Source:" / "Sources:" / "Источник(и):" scaffold labels at line start
# (with optional markdown bullet / bold prefixes). A line BEGINNING with a
# source label inside a spoken script is always digest scaffold, never
# prose — FP Ep059 voiced "Сорс MoneySense…" because a raw "Source:
# MoneySense" line from the digest reached TTS on the Olya voice.
_SOURCE_SCAFFOLD_RE = re.compile(
    r"^\s*(?:[-*•>]\s*)*(?:\*\*|__)?\s*(?:sources?|источники?)\s*:",
    re.IGNORECASE,
)

# Oct 13 2026: a hook that matches the story-recurrence window on this
# many prior days is a structural defect (Tesla Ep632 led with Solar Roof,
# told on three recent days). One prior day is an update and passes.
HOOK_RECURRENCE_MIN_DAYS = 2


def _digest_lint_context(config, articles, template_vars, episode_num) -> dict:
    """What the context lints read besides the digest (Nov 8 2026, the
    Offshore North Ep012 review): the run's articles, the show's past hooks
    (``hook_repeats_past_lead``), its own subject words, and the briefing
    the model was given — the digest prompt with its includes resolved plus
    the computed status blocks — so ``item_figures_sourced`` never fires on
    a figure the standing facts supplied. Never raises."""
    ctx: dict = {"articles": articles}
    try:
        from engine.digest_lint import past_hooks

        out_dir = getattr(getattr(config, "episode", None), "output_dir", "") or ""
        if out_dir:
            ctx["past_hooks"] = past_hooks(Path(out_dir), before_episode=episode_num)
            # Nov 13 2026: the explainers already aired (``explainer_distinct``).
            from engine.digest_lint import past_explainer_openings

            ctx["past_explainers"] = past_explainer_openings(Path(out_dir), before_episode=episode_num)
        kw = str(getattr(getattr(config, "publishing", None), "rss_keywords", "") or "")
        ctx["beat_terms"] = [t.strip() for t in kw.split(",") if t.strip()]
        ref = []
        prompt_file = getattr(getattr(config, "llm", None), "digest_prompt_file", "") or ""
        if prompt_file:
            from engine.generator import load_prompt

            ref.append(load_prompt(prompt_file, None))
        for key in ("campaign_status", "campaign_freshness", "hook_context"):
            ref.append(str((template_vars or {}).get(key) or ""))
        ctx["reference_text"] = "\n".join(ref)
        # Nov 29 2026: the fresh quotes ``hook_price_move`` checks a stated
        # one-day move against (engine/price_moves.py).
        from engine.price_moves import committed_quotes

        ctx["quotes"] = committed_quotes(Path(__file__).resolve().parent)
        # Nov 29 2026: the hooks the other shows on this YouTube channel led
        # with in the last two days (``hook_led_sibling``).
        if "hook_led_sibling" in (getattr(config, "digest_lints", None) or []):
            from engine.digest_lint import sibling_hooks

            _yt = getattr(config, "youtube", None)
            ctx["sibling_hooks"] = sibling_hooks(
                Path(__file__).resolve().parent, getattr(config, "slug", "") or "",
                str(getattr(_yt, "channel", "en") or "en"), datetime.date.today())
    except Exception as exc:  # noqa: BLE001 — a lint input never costs a run
        logger.warning("Digest lint context partial (non-fatal): %s", exc)
    return ctx


def _told_before(recurrence_index, articles, lead_tokens):
    """The test of an opening line: whether it tells a story the show told on
    HOOK_RECURRENCE_MIN_DAYS or more recent days that fewer than
    LIVE_MIN_OUTLETS outlets carry today."""
    from engine.lead_story import hook_outlets_today
    from engine.story_recurrence import LIVE_MIN_OUTLETS

    def _told(line):
        match = recurrence_index.hook_match(line) if line else None
        return bool(match and int(match.get("times", 1)) >= HOOK_RECURRENCE_MIN_DAYS
                    and hook_outlets_today(line, articles, lead_tokens) < LIVE_MIN_OUTLETS)
    return _told


#: Share of the first draft's stories a structural retry must still tell.
RETRY_STORIES_KEPT = 0.75


def _retry_lead_regressions(original, candidate, lead_story, lead_tokens,
                            recurrence_index, articles) -> list:
    """What a structural retry did to the day's stories that the original did
    not (Dec 28 2026, flagship depth review). Empty when the retry kept them.

    ``lead_story_moved``: the original told the day's most-carried story at
    item 1 and the retry does not (``engine.lead_story.lead_kept``).
    ``stories_lost``: the retry tells fewer than RETRY_STORIES_KEPT of the
    original's stories. A retold story folded into one passes.
    ``hook_recurrence``: the retry's hook leads with a story the show told
    before (:func:`_told_before`), the gate the original's hook passed, which
    nothing re-ran on the retry. Pass ``recurrence_index=None`` when the
    original's hook failed that gate (the retry is then no worse).
    Never raises: a check that fails keeps the retry, as before."""
    from engine.digest_lint import hook_line, story_item_count
    from engine.lead_story import lead_kept

    def _hook_retold():
        return (recurrence_index is not None and lead_tokens is not None
                and _told_before(recurrence_index, articles, lead_tokens)(hook_line(candidate or "") or ""))

    found: list = []
    for name, broken in (
            ("lead_story_moved", lambda: not lead_kept(original, candidate, lead_story, lead_tokens)),
            ("stories_lost", lambda: (story_item_count(candidate)
                                      < RETRY_STORIES_KEPT * story_item_count(original))),
            ("hook_recurrence", _hook_retold)):
        try:
            if broken():
                found.append(name)
        except Exception as exc:  # noqa: BLE001 — never costs a run
            logger.debug("Retry check %s skipped: %s", name, exc)
    return found


def _cluster_retry_worse(candidate, articles, clusters, retold_before, metrics,
                         *, must_improve: bool = False) -> bool:
    """True when a structural retry spent on retold story clusters tells
    MORE clusters as several items than the original did (Oct 17 2026,
    story-clusters-2026-10-01 readout); records the retry's count.

    ``must_improve`` (Oct 24 2026): when the retold cluster was the ONLY
    reason for the retry, a retry that retells as many clusters is not a
    repair and the original ships. Tesla Ep644's retry kept the same
    "retold" cluster and came back 381 prose words shorter (1,591 -> 1,210);
    it was kept because it was no worse."""
    from engine.story_clusters import dropped_clusters, retold_clusters

    after = len(retold_clusters(candidate, articles, clusters))
    metrics.record("story_clusters_retold_after_retry", after)
    # Oct 21 2026: a retry that folds a retold story into NOTHING is worse
    # than the duplicate it was asked to fix (Tesla Ep641 lost the
    # Tesla-SpaceX merger committees this way).
    dropped = dropped_clusters(candidate, retold_before)
    metrics.record("story_clusters_dropped_by_retry", len(dropped))
    if must_improve and after >= len(retold_before):
        return True
    return after > len(retold_before) or bool(dropped)

# Mid-line / sentence-final attribution: "… within a human lifetime.
# Source goodnewsnetwork.org." (colon-less) and "… measured. Source:
# phys.org." — the dp_pod dialogue path speaks these inside a host's
# turn, so the line-start regex above never sees them (aired in DP Pod
# Ep007/Ep012, July 2026). Only fires when the label is IMMEDIATELY
# followed by a bare domain, so prose about "the source" is untouched.
_SOURCE_INLINE_RE = re.compile(
    r"\s*(?:\*\*|__)?(?:Sources?|Источники?)(?:\*\*|__)?\s*:?\s+"
    r"[\w][\w.-]*\.(?:com|org|net|io|ai|ca|gov|edu|co)\b\.?",
)

# Third + fourth shapes (July 31 2026 network review):
#
# "Source: Google News." — the label followed by an OUTLET NAME rather
# than a domain, which the domain-shaped regex above cannot see. DP Pod
# Ep022 spoke "Source: Google News." aloud twice. Capital-S label with a
# colon + <=4 TitleCase words + a terminal period is always scaffold;
# prose about "the source" is lowercase and colon-less, and a sentence
# like "Source: NASA confirmed the launch." doesn't terminate after the
# capitalized run, so neither matches.
_SOURCE_INLINE_OUTLET_RE = re.compile(
    r"\s*(?:\*\*|__)?Sources?(?:\*\*|__)?\s*:\s+"
    r"[A-Z][\w&'’.-]*(?:\s+[A-Z][\w&'’.-]*){0,3}\s*\.(?=\s|$)"
)
# «Источник информации — bnnbloomberg.ca» — the Russian label variant
# with an em-dash instead of a colon; aired 13x across 6 of FP's last 10
# episodes on the Olya voice.
_SOURCE_INLINE_RU_DASH_RE = re.compile(
    r"\s*(?:\*\*|__)?Источники?(?:\s+информации)?(?:\*\*|__)?\s*[—–-]\s+"
    r"[\w][\w.-]*\.(?:com|org|net|io|ai|ca|gov|edu|co|ru)\b\.?"
)

# Fifth shape (Oct 12 2026, FP Ep087): the label followed by a markdown
# BRACKET — "Source: [kalkine.ca]" or "Source: [Outlet](url)" — aired on
# the Olya voice. None of the shapes above starts on "[". A source label
# immediately followed by a bracket is link scaffold, never prose.
_SOURCE_INLINE_BRACKET_RE = re.compile(
    r"\s*(?:\*\*|__)?(?:Sources?|Источники?)(?:\*\*|__)?\s*:?\s*"
    r"\[[^\]\n]{1,80}\](?:\([^)\s]*\))?\.?"
)


def _restore_item_sources(x_thread, articles, lint_names, metrics):
    """Give an item back the link the writer dropped, where its heading is one
    fetched article's title (Dec 25 2026, ``engine.item_sources``). Runs before
    the lints, so a day it settles does not spend the regeneration."""
    if "items_without_source" not in (lint_names or []):
        return x_thread
    try:
        from engine.item_sources import restore_item_sources
        restored, count = restore_item_sources(x_thread, articles)
    except Exception as exc:  # noqa: BLE001 — never cost the episode
        logger.warning("Item source repair failed (non-fatal): %s", exc)
        return x_thread
    if count:
        logger.info("Restored the Source line on %d digest item(s)", count)
    metrics.record("item_sources_restored", count)
    return restored


def _promote_hook_item(x_thread, config, metrics):
    """Move the numbered item the hook was written from to the top of its
    section (Oct 14 2026, engine.hook_item; opt-in ``hook_item_first``).
    Records ``hook_item_promoted_from`` (the item's old position, 0 when
    nothing moved). Never raises."""
    if not x_thread or not getattr(config, "hook_item_first", False):
        return x_thread
    try:
        from engine.hook_item import promote_hook_item
        out, moved_from = promote_hook_item(x_thread)
    except Exception as exc:  # noqa: BLE001 — a reorder must never break a run
        logger.warning("Hook item promotion failed (non-fatal): %s", exc)
        return x_thread
    metrics.record("hook_item_promoted_from", moved_from)
    if moved_from:
        logger.info("Hook item: moved item %d to the top of its section", moved_from)
    return out


def _claim_deep_dive_item(x_thread, config, metrics):
    """Remove the body item the deep dive re-tells, and its telling in the
    combined script (engine.deep_dive_claim). Records
    ``deep_dive_claimed_item`` (the containment, 0 when nothing moved),
    ``deep_dive_claim_reason`` and ``deep_dive_claim_script_lines_removed``.
    Never raises; any failure ships the digest and script as they were."""
    if not x_thread:
        return x_thread
    try:
        from engine.deep_dive_claim import claim_deep_dive_item
        from engine.generator import amend_combined_script, peek_combined_script
        script = peek_combined_script()
        result = claim_deep_dive_item(x_thread, script)
    except Exception as exc:  # noqa: BLE001 — a claim must never break a run
        logger.warning("Deep-dive claim failed (non-fatal): %s", exc)
        return x_thread
    metrics.record("deep_dive_claim_reason", result.reason or "claimed")
    metrics.record("deep_dive_claimed_item", 0 if result.reason else result.share)
    metrics.record("deep_dive_claim_script_lines_removed", result.script_lines_removed)
    if result.reason:
        return x_thread
    if script and result.script and result.script != script:
        if not amend_combined_script(result.script):
            logger.warning("Deep-dive claim: no stashed script to amend; "
                           "keeping the digest as it was")
            return x_thread
    logger.info(
        "Deep dive keeps its story: removed body item %r (%.0f%% of its "
        "vocabulary in the essay) and %d script line(s)",
        result.item_title[:80], 100 * result.share, result.script_lines_removed)
    for line in result.removed_lines:
        logger.info("  removed script line: %s", line[:200])
    return result.text


def _shorten_hook(x_thread, hook, metrics, *, tracker=None):
    """``(digest, hook)`` with an over-long hook said again in fewer words
    (engine/hook_fit.py), or both as they were when no shorter line is usable
    or the script already opens on the old one. Never raises."""
    line = new = None
    try:
        from engine import hook_fit
        from engine.generator import peek_combined_script

        if peek_combined_script() is None:
            line = _call_with_deadline(lambda: hook_fit.shorter_hook(
                x_thread, hook, tracker=tracker,
                budget_left_s=_pipeline_budget_remaining()), 120)
            new = hook_fit.with_hook(x_thread, hook, line) if line else None
    except Exception as exc:  # noqa: BLE001 — the digest is sent back, as before
        logger.warning("Shorter hook failed (non-fatal): %s", exc)
    done = bool(new) and _extract_hook(new) == line
    # Consumer: the register entry lead-writer-2026-12-28.
    metrics.record("digest_hook_shortened", int(done))
    logger.info("Hook of %d characters %s (%s)", len(hook),
                f"said again in {len(line)}: {line}" if done else "has no shorter line", hook)
    return (new, line) if done else (x_thread, hook)


def _open_on_another_story(x_thread, hook, match, recurrence_index, articles, lead_story,
                           lead_tokens, metrics, *, show_name, episode_date, tracker=None):
    """``(digest, line)`` with the episode opening on another of its stories
    (engine/hook_fit.py, ``other_opening``) when *hook* tells one the show has
    told before (*match*), or ``(x_thread, "")`` when no usable line comes or
    the script already opens on the old one. Never raises."""
    line = ""
    try:
        from functools import partial

        from engine import hook_fit
        from engine.generator import peek_combined_script
        from engine.lead_story import measure_lead_item

        if peek_combined_script() is None:
            lead = measure_lead_item(x_thread, lead_story, lead_tokens).get("lead_told_at", 0)
            done = _call_with_deadline(lambda: hook_fit.other_opening(
                x_thread, hook, told=_told_before(recurrence_index, articles, lead_tokens),
                times=int(match["times"]), lead=lead, show_name=show_name, tracker=tracker,
                judge=partial(hook_fit.untrue, show_name=show_name, episode_date=episode_date,
                              check=_story_askers(metrics, tracker, 100, "hook")["check"]),
                budget_left_s=_pipeline_budget_remaining()), 120)
            if done and _extract_hook(done[0]) == done[1]:
                x_thread, line = _without_short_title(done[0]), done[1]
    except Exception as exc:  # noqa: BLE001 — the digest is sent back, as before
        logger.warning("Other opening failed (non-fatal): %s", exc)
    # Consumer: the register entry opening-line-alone-2026-12-28.
    metrics.record("digest_hook_moved", int(bool(line)))
    logger.info("Hook on a story told on %s recent days %s (%s)", match["times"],
                f"moves to another: {line}" if line else "has no other line", hook)
    return x_thread, line


#: The checker's reading of the opening line, a new line and its reading.
_TRUE_OPENING_DEADLINE_S = 120


def _true_opening(x_thread, metrics, *, show_name, episode_date, tracker=None):
    """The digest with an opening line its own story bears out: the lead's
    checker reads the two side by side, and a line that says something else is
    written again (engine/hook_fit.py, ``true_opening``). It stays as it was
    when no usable line comes. Never raises."""
    try:
        from functools import partial

        from engine import hook_fit

        hook = _extract_hook(x_thread)
        no = _why_not_rewritten(_TRUE_OPENING_DEADLINE_S)
        if no or not hook:
            logger.info("Opening line is not read beside its story (%s)", no or "no hook")
            return x_thread
        wrong, line = _call_with_deadline(lambda: hook_fit.true_opening(
            x_thread, hook, show_name=show_name, tracker=tracker, budget_left_s=_pipeline_budget_remaining(),
            judge=partial(hook_fit.untrue, show_name=show_name, episode_date=episode_date,
                          check=_story_askers(metrics, tracker, 100, "hook")["check"])),
            _TRUE_OPENING_DEADLINE_S)
        new = hook_fit.with_hook(x_thread, hook, line) if line else None
        done = bool(new) and _extract_hook(new) == line
        # Consumer: the register entry opening-line-alone-2026-12-28.
        metrics.record("digest_hook_untrue", int(bool(wrong)))
        metrics.record("digest_hook_corrected", int(done))
        if wrong:
            logger.info("Opening line says more than its story (%s) and %s (%s)", wrong,
                        f"is written again: {line}" if done else "has no truer version", hook)
        return _without_short_title(new) if done else x_thread
    except Exception as exc:  # noqa: BLE001 — the line stays, as before
        logger.warning("Opening line not read beside its story (non-fatal): %s", exc)
        return x_thread


def _story_askers(metrics, tracker, seconds, step):
    """The researcher's, the writer's and the checker's calls of one step
    (engine/lead_writer.py), by the names ``rewrite_item`` takes them. Together
    they end within *seconds*, and each is on the episode's bill as
    ``<step>_research`` / ``_writer`` / ``_check``. Several items may ask at
    once."""
    import threading

    from engine import lead_writer as lw
    from engine.tracking import record_llm_usage_from_meta

    deadline = time.monotonic() + seconds
    one_at_a_time = threading.Lock()

    def _asker(ask, stage):
        def _call(prompt):
            text, meta = _call_with_deadline(
                lambda: ask(prompt), max(1.0, deadline - time.monotonic()))
            with one_at_a_time:
                record_llm_usage_from_meta(tracker, stage, meta)
                metrics.record(f"{stage}_model", str((meta or {}).get("model") or ""))
            return text
        return _call

    return {"research": _asker(lw.ask_researcher, f"{step}_research"),
            "write": _asker(lw.ask_writer, f"{step}_writer"),
            "check": _asker(lw.ask_checker, f"{step}_check")}


def _why_not_rewritten(seconds):
    """Why no item of the digest may be written again now, or ""."""
    from engine.generator import peek_combined_script
    if peek_combined_script() is not None:
        return "the script came with the digest"
    if _pipeline_budget_remaining() < _STRUCTURAL_RETRY_RESERVE_S + seconds:
        return "no time left"
    return ""


def _mended_later(x_thread, config, lead_story, lead_tokens) -> tuple:
    """The digest lints the second reader mends below (engine/missed_stories.py),
    for which the whole digest is not drawn again. None on a day whose
    most-carried story is the one missing: that is the lead, not an addition."""
    if not getattr(config, "missed_stories", 0) or lead_tokens is None:
        return ()
    from engine.lead_story import measure_lead_item
    from engine.missed_stories import MENDS, MISSED_DEADLINE_S
    if not measure_lead_item(x_thread, lead_story, lead_tokens).get("lead_told_at", 1):
        return ()
    return () if _why_not_rewritten(MISSED_DEADLINE_S) else MENDS


def _add_missed_stories(x_thread, config, metrics, *, articles, tokens, content_tracker,
                        episode_date, tracker=None):
    """The stories of the day the digest left out, up to ``missed_stories`` of
    them, each an item of its own or a sentence in Also Today
    (engine/missed_stories.py). Never raises."""
    if not x_thread or tokens is None:
        return x_thread
    try:
        from functools import partial

        from engine import lead_writer as lw
        from engine import missed_stories as ms

        no = _why_not_rewritten(ms.MISSED_DEADLINE_S)
        if no:
            logger.warning("Missed stories: nothing is added (%s)", no)
            return x_thread
        done = ms.complete(
            x_thread, show_name=config.name, beat=config.description, episode_date=episode_date,
            articles=articles, tokens=tokens, most=config.missed_stories,
            recent=content_tracker.get_recent_headlines(days=7, exclude_today=True),
            ask=_story_askers(metrics, tracker, ms.MISSED_DEADLINE_S, "missed")["research"],
            fetch_more=partial(lw.read_more, pages=ms.PAGES))
    except Exception as exc:  # noqa: BLE001 — the digest ships with the stories it has
        logger.warning("Missed stories failed (non-fatal): %s", exc)
        return x_thread
    # Consumer: the register entry missed-stories-2026-12-28.
    for key, value in done.metrics.items():
        metrics.record(key, value)
    for line in ms.report_lines(done) or ["none named"]:
        logger.info("Missed stories: %s", line)
    return done.digest


def _write_lead_item(x_thread, config, metrics, *, articles, story, tokens, notes,
                     episode_date, tracker=None):
    """Item 1 written once more from every article on its story
    (engine/lead_writer.py). The digest comes back unchanged when its script
    is already written, when the run is short of time, or when the new item
    is not a better one. Never raises."""
    if not x_thread:
        return x_thread
    try:
        from engine import claims as claims_mod
        from engine import lead_writer as lw

        no = _why_not_rewritten(lw.LEAD_DEADLINE_S)
        if no:
            logger.warning("Lead writer: item 1 stays (%s)", no)
            metrics.record("lead_writer_reason", no)
            return x_thread
        result = lw.rewrite_lead(
            x_thread, show_name=config.name, episode_date=episode_date,
            articles=articles, story=_if_item_one_tells(story, x_thread, tokens),
            tokens=tokens, fetch_more=lw.read_more, notes=_notes_by_article(articles, notes),
            **_story_askers(metrics, tracker, lw.LEAD_DEADLINE_S, "lead"))
    except Exception as exc:  # noqa: BLE001 — the item the digest wrote still ships
        logger.warning("Lead writer failed (non-fatal): %s", exc)
        metrics.record("lead_writer_reason", f"error: {type(exc).__name__}")
        return x_thread
    # Consumer: the register entry lead-writer-2026-12-28.
    for key, value in result.metrics.items():
        metrics.record(key, value)
    metrics.record("lead_writer_rewritten", int(result.rewritten))
    metrics.record("lead_writer_reason", result.reason or "rewritten")
    m = result.metrics
    logger.info(
        "Lead writer: %s; %d sources, facts %d -> %d, words %d -> %d, %d outlet(s), "
        "told %d of %d facts found, %d sentence(s) removed",
        "item 1 rewritten" if result.rewritten else f"item 1 stays ({result.reason})",
        m.get("lead_writer_sources", 0), m.get("lead_writer_facts_before", 0),
        m.get("lead_writer_facts_after", 0), m.get("lead_writer_words_before", 0),
        m.get("lead_writer_words_after", 0), m.get("lead_writer_outlets", 0),
        m.get("lead_writer_facts_told", 0), m.get("lead_writer_facts_found", 0),
        m.get("lead_writer_dropped", 0))
    _log_rewrite(result)
    if not result.rewritten:
        return x_thread
    claims_mod.restore_stashed_claims(lw.merge_ledger(
        claims_mod.peek_stashed_claims(), result.old_text, result.new_text, result.entries))
    # The lead now tells what a later item may have told in part.
    return _dedupe_digest_sections(
        result.digest, config, metrics, also_exempt=lw.sections_of_one(result.digest))


def _write_short_items(x_thread, config, metrics, *, articles, story, tokens, notes,
                       episode_date, tracker=None):
    """The items told in a sentence or two, each written once more from its
    own article (engine/item_writer.py), up to ``item_writer`` of them. Every
    item for which that does not work out stays. Never raises."""
    if not x_thread or tokens is None:
        return x_thread
    try:
        from functools import partial

        from engine import claims as claims_mod
        from engine import item_writer as iw
        from engine import lead_writer as lw

        no = _why_not_rewritten(iw.ITEMS_DEADLINE_S)
        if no:
            logger.warning("Item writer: the items stay (%s)", no)
            return x_thread
        result = iw.write_items(
            x_thread, articles=articles, tokens=tokens, most=config.item_writer,
            told_words=int(getattr(config, "item_writer_told_words", 0) or 0),
            plain=bool(getattr(config, "item_writer_plain_words", False)),
            papers=bool(getattr(config, "item_writer_papers", False)),
            codes_max=int(getattr(config, "reading_copy_codes_max", 0) or 0),
            story=_if_item_one_tells(story, x_thread, tokens),
            show_name=config.name, episode_date=episode_date,
            fetch_more=partial(lw.read_more, pages=iw.ITEM.pages),
            notes=_notes_by_article(articles, notes),
            **_story_askers(metrics, tracker, iw.ITEMS_DEADLINE_S, "item"))
    except Exception as exc:  # noqa: BLE001 — the items the digest wrote still ship
        logger.warning("Item writer failed (non-fatal): %s", exc)
        return x_thread
    # Consumer: the register entry item-writer-2026-12-28.
    for key, value in result.metrics.items():
        metrics.record(key, value)
    logger.info("Item writer: %d of %d short items written again",
                len(result.rewritten), len(result.results))
    for item, res in zip(result.items, result.results):
        logger.info("Item writer: %s", iw.report_line(item, res))
        _log_rewrite(res)
    if not result.rewritten:
        return x_thread
    claims = claims_mod.peek_stashed_claims()
    for res in result.rewritten:
        claims = lw.merge_ledger(claims, res.old_text, res.new_text, res.entries)
    claims_mod.restore_stashed_claims(claims)
    return _dedupe_digest_sections(
        result.digest, config, metrics, also_exempt=lw.sections_of_one(result.digest))


def _write_essay(x_thread, config, metrics, *, articles, tokens, content_tracker, episode_date,
                 tracker=None):
    """``(digest, pages)``: the closing analysis written once more from pages
    that explain its subject (engine/essay_writer.py), and the pages the run
    read for it. The essay the digest wrote stays when that does not work out.
    Never raises."""
    if not x_thread or tokens is None:
        return x_thread, []
    try:
        from engine import claims as claims_mod
        from engine import essay_writer as ew
        from engine import lead_writer as lw
        from engine.utils import (
            drop_excluded_titles, exclude_sources_for, exclude_title_patterns_for)

        section = str(getattr(config, "essay_writer_section", "") or "")
        if getattr(config, "essay_writer_when_retold", False):
            from engine.reading_copy import essay_to_write
            why = essay_to_write(x_thread, section)
            if not why:
                logger.info("Essay writer: the digest's essay stands (a story of its own)")
                metrics.record("essay_writer_reason", "the digest's essay stands")
                return x_thread, []
            logger.info("Essay writer: the digest's essay is written again (%s)", why)
        no = _why_not_rewritten(ew.ESSAY_DEADLINE_S)
        if no:
            logger.warning("Essay writer: the essay stays (%s)", no)
            metrics.record("essay_writer_reason", no)
            return x_thread, []

        def _search(question, words):
            found = _call_with_deadline(lambda: ew.search_pages(question, words), ew.SEARCH_DEADLINE_S)
            kept, _n = drop_excluded_titles(
                found, exclude_title_patterns_for(config), sources=exclude_sources_for(config))
            return kept

        result = ew.rewrite_essay(
            x_thread, show_name=config.name, episode_date=episode_date, articles=articles,
            tokens=tokens, recent=content_tracker.get_recent_deep_dive_topics(
                max_items=ew.RECENT, before=episode_date.isoformat()),
            search=_search, section=section,
            read=ew.read_pages, **_story_askers(metrics, tracker, ew.ESSAY_DEADLINE_S, "essay"))
    except Exception as exc:  # noqa: BLE001 — the essay the digest wrote still ships
        logger.warning("Essay writer failed (non-fatal): %s", exc)
        metrics.record("essay_writer_reason", f"error: {type(exc).__name__}")
        return x_thread, []
    # Consumer: the register entry essay-writer-2026-12-28.
    for key, value in result.metrics.items():
        metrics.record(key, value)
    metrics.record("essay_writer_rewritten", int(result.rewritten))
    metrics.record("essay_writer_reason", result.reason or "rewritten")
    m = result.metrics
    logger.info(
        "Essay writer: %s; %s %d sources, words %d -> %d, facts %d -> %d",
        "written again" if result.rewritten else f"the essay stays ({result.reason})",
        result.question or "no question", m.get("essay_writer_sources", 0),
        m.get("essay_writer_words_before", 0), m.get("essay_writer_words_after", 0),
        m.get("essay_writer_facts_before", 0), m.get("essay_writer_facts_after", 0))
    for question, why in result.tried:
        logger.info("  not answered (%s): %s", why, question)
    for source in result.sources:
        logger.info("  read: %s | %s | %s", source.outlet, source.published or "no date", source.url)
    _log_rewrite(result)
    if not result.rewritten:
        return x_thread, []
    claims_mod.restore_stashed_claims(lw.merge_ledger(
        claims_mod.peek_stashed_claims(), result.old_text, result.new_text, result.entries))
    return result.digest, result.pages


def _read_again(x_thread, config, metrics, *, articles, episode_date, tracker=None):
    """The digest with every line its own page contradicts put right or left
    out: the lines the writers above did not write (engine/second_reading.py).
    It stays as it was when the step fails. Never raises."""
    if not x_thread:
        return x_thread
    try:
        from functools import partial

        from engine import claims as claims_mod
        from engine import lead_writer as lw
        from engine import second_reading as sr

        no = _why_not_rewritten(sr.READING_DEADLINE_S)
        if no:
            logger.warning("Second reading: nothing is read (%s)", no)
            return x_thread
        ask = _story_askers(metrics, tracker, sr.READING_DEADLINE_S, "reread")
        done = sr.read_again(
            x_thread, claims=claims_mod.peek_stashed_claims(), articles=articles, show_name=config.name,
            episode_date=episode_date, check=ask["check"], write=ask["write"],
            fetch_more=partial(lw.read_more, pages=1))
    except Exception as exc:  # noqa: BLE001 — the digest ships as the writers left it
        logger.warning("Second reading failed (non-fatal): %s", exc)
        return x_thread
    # Consumer: the register entry second-reading-2026-12-30.
    for key, value in done.metrics.items():
        metrics.record(key, value)
    for line in sr.report_lines(done):
        logger.info("Second reading: %s", line)
    claims_mod.restore_stashed_claims(done.claims)
    return done.digest


def _if_item_one_tells(story, x_thread, tokens):
    """The day's most-carried story when item 1 of the digest tells it, else None."""
    from engine.lead_story import measure_lead_item
    if story is None or tokens is None:
        return None
    return story if measure_lead_item(x_thread, story, tokens).get("lead_item_is_lead") else None


def _notes_by_article(articles, notes):
    return {id(articles[i]): note for i, note in (notes or {}).items()
            if 0 <= i < len(articles)}


def _log_rewrite(result):
    """What the counts do not say: the two texts, and what was left out."""
    for s in result.aside:
        logger.info("  set aside, another story: %s | %s", s.outlet, s.title[:120])
    for text, why in result.misread:
        logger.info("  the checker refused (%s): %s", why, text[:240])
    for text, why in (result.draft.dropped if result.draft else []):
        if not why.startswith("misread"):
            logger.info("  removed (%s): %s", why, text[:240])
    if result.new_text:
        logger.info("  the item it %s", f"replaced: {result.old_text}" if result.rewritten
                    else f"wrote: {result.new_text}")


def _dedupe_digest_sections(x_thread, config, metrics, *, also_exempt=()):
    """Drop later digest items that repeat an earlier item (URL / headline /
    body vocabulary); record the count and annotate. ``also_exempt`` names
    more sections to leave alone. Never raises."""
    if not x_thread:
        return x_thread
    try:
        from engine.digest_overlap import dedupe_cross_section_items
        result = dedupe_cross_section_items(
            x_thread, show_name=config.name,
            exempt_sections=getattr(config, "digest_overlap_exempt_sections", []) + [*also_exempt],
            claiming_sections=getattr(config, "digest_overlap_claiming_sections", []) or [],
        )
    except Exception as exc:  # noqa: BLE001 — a guard must never break a run
        logger.warning("Digest cross-section dedupe failed (non-fatal): %s", exc)
        return x_thread
    prior = 0
    try:
        prior = int(metrics.to_dict().get("digest_cross_section_dupes_removed", 0) or 0)
    except Exception:  # noqa: BLE001
        prior = 0
    metrics.record("digest_cross_section_dupes_removed", prior + result.count)
    # Dec 1 2026: features kept beside the lead because they say something
    # different (engine.digest_overlap.restated_share).
    try:
        _angles = int(metrics.to_dict().get("digest_feature_angles_kept", 0) or 0)
    except Exception:  # noqa: BLE001
        _angles = 0
    metrics.record("digest_feature_angles_kept",
                   _angles + len(getattr(result, "kept_angles", []) or []))
    if result.count:
        # Sep 30 2026: combined generation wrote the script from the
        # UN-deduped digest, so the story the digest just lost its second
        # copy of is still told twice in the script (SpaceX: dupes removed
        # a median 3/day, script_repeated_facts 7-12 on Ep112-116). Keep
        # the first telling, drop the later ones. Best-effort.
        try:
            from engine.digest_overlap import strip_second_tellings
            from engine.generator import amend_combined_script, peek_combined_script
            _stash_script = peek_combined_script()
            if _stash_script:
                _stripped_script, _n_told = strip_second_tellings(
                    _stash_script, [d.body for d in result.removed if d.body])
                if _n_told:
                    amend_combined_script(_stripped_script)
                    logger.info(
                        "Combined script: removed %d sentence(s) that re-told "
                        "a dropped duplicate digest item", _n_told)
                metrics.record("combined_script_second_tellings_removed", _n_told)
        except Exception as _tell_exc:  # noqa: BLE001 — never block a run
            logger.warning("second-telling strip failed (non-fatal): %s", _tell_exc)
        detail = "; ".join(
            f"{d.section or '?'} repeated {d.kept_section or '?'} ({d.reason}): "
            f"{d.title[:60]}" for d in result.removed
        )
        print(
            f"::warning::{config.slug}: dropped {result.count} duplicate digest "
            f"item(s) that re-told an earlier section — {detail}"
        )
    return result.text


# Sep 9 2026: M&A Ep167's digest carried "2x t/s decode and 2xxt/s
# prefill" — the model's placeholder for a number it did not have — and
# the script turned it into "half those rates", an invented figure that
# aired. A digit glued to a run of x's is never a real value.
_DIGEST_PLACEHOLDER_RE = re.compile(r"\b\d*x{2,}\d*(?:[a-z/]*)\b|\bXX+\b|\[(?:number|figure|value|tbd)\]", re.IGNORECASE)


def _lint_digest_placeholders(x_thread, config, metrics):
    """Count placeholder-shaped tokens in the digest; warn, never block."""
    if not x_thread:
        return
    try:
        hits = [m.group(0) for m in _DIGEST_PLACEHOLDER_RE.finditer(x_thread)]
        metrics.record("digest_placeholder_tokens", len(hits))
        if hits:
            print(
                f"::warning::{config.slug}: digest carries {len(hits)} placeholder-shaped "
                f"number(s) the script may turn into an invented figure — {', '.join(hits[:5])}"
            )
    except Exception as exc:  # noqa: BLE001 — read-only instrument
        logger.warning("Digest placeholder lint failed (non-fatal): %s", exc)


def _audit_podcast_script(podcast_script, x_thread, hook, config, metrics):
    """Record the script density audit as metrics + a GitHub annotation."""
    try:
        from engine.script_audit import audit_script
        audit = audit_script(
            podcast_script or "", digest_text=x_thread or "", hook=hook or "",
        )
    except Exception as exc:  # noqa: BLE001 — read-only instrument
        logger.warning("Script density audit failed (non-fatal): %s", exc)
        return
    for key, value in audit.to_metrics().items():
        metrics.record(key, value)
    logger.info(
        "Script density audit: %d sentences, digest-verbatim %s%%, "
        "repeated facts %d, filler %.0f%%, hook restated %dx",
        audit.sentences,
        "n/a" if audit.digest_overlap_pct is None else f"{audit.digest_overlap_pct:.0f}",
        audit.repeated_facts, audit.filler_pct, audit.hook_restated,
    )
    for warning in audit.warnings(reads_digest=getattr(config, "reading_copy", False)):
        print(f"::warning::{config.slug}: {warning}")


def _collapse_duplicate_tail_lines(script: str, window: int = 8) -> str:
    """Remove a repeated non-empty line within the closing *window* lines."""
    if not script:
        return script
    lines = script.split("\n")
    start = max(0, len(lines) - window)
    seen: set = set()
    out = lines[:start]
    for line in lines[start:]:
        key = " ".join(line.split()).lower()
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        out.append(line)
    return "\n".join(out)


def _strip_source_scaffold_lines(text: str) -> str:
    """Drop raw 'Source:'-label scaffold from the spoken script.

    Defensive scrub in the script-save path (July 2026 network editorial
    pass) — runs BEFORE pronunciation so the label never reaches TTS,
    the transcript, or the blog. Two deterministic shapes:

      1. Whole lines starting with the label + colon (FP Ep059 class).
      2. Sentence-final "Source <domain>" attributions inside a line
         (DP Pod Ep007/Ep012 class — dialogue turns carry the label
         mid-line, with or without the colon). Requires a bare domain
         right after the label, so prose merely containing the word
         "source" is never touched.
    """
    lines = text.split("\n")
    kept = [ln for ln in lines if not _SOURCE_SCAFFOLD_RE.match(ln)]
    dropped = len(lines) - len(kept)

    inline_hits = 0
    cleaned = []
    for ln in kept:
        new_ln, n = _SOURCE_INLINE_RE.subn("", ln)
        for extra_re in (_SOURCE_INLINE_OUTLET_RE, _SOURCE_INLINE_RU_DASH_RE,
                         _SOURCE_INLINE_BRACKET_RE):
            new_ln, n2 = extra_re.subn("", new_ln)
            n += n2
        inline_hits += n
        cleaned.append(new_ln if n else ln)

    if dropped or inline_hits:
        logger.warning(
            "Stripped %d 'Source:' scaffold line(s) + %d inline source "
            "attribution(s) from the spoken script (digest scaffold leaked "
            "into the podcast — FP Ep059 / DP Ep012 class)",
            dropped, inline_hits,
        )
        return re.sub(r"\n{3,}", "\n\n", "\n".join(cleaned))
    return text


# Spoken-URL tripwire (July 2026): MAB Ep081 read a full Reddit permalink
# letter-by-letter on air. The prompts ban spoken URLs but the ban fails
# silently; this detector makes failures visible (warning + metric only —
# rewriting spoken content is an A/B-gated editorial change, NOT done here).
_SPOKEN_URL_RE = re.compile(
    r"\b[\w-]+\s+dot\s+(?:com|net|org|io|ai|ca|de)\b(?:\s*(?:/|slash\s+)\S+)*",
    re.IGNORECASE,
)


def _count_spoken_urls(text: str) -> int:
    """Count spoken-form URL patterns ("reddit dot com/r/…") in a script.

    Matches near the network's own CTA domain ("nerra network dot com" /
    "nerranetwork dot com" — injected deliberately by intros/promo and
    converted to spoken form by the pronunciation layer) are excluded so
    the tripwire only fires on LLM-written URLs.
    """
    count = 0
    for m in _SPOKEN_URL_RE.finditer(text):
        context = text[max(0, m.start() - 24):m.end()].lower()
        if "nerra" in context:
            continue
        count += 1
    return count


def _strip_post_pronunciation_artifacts(text: str) -> str:
    """Strip metadata lines that survived pronunciation conversion.

    After ``_apply_pronunciation`` converts numbers to words, lines like
    ``(Word count: 2,478)`` become ``(Word count: two thousand four hundred
    seventy-eight)`` which earlier regex passes couldn't match.  This final
    pass catches them in word form.
    """
    import re
    lines = text.split("\n")
    cleaned = []
    for line in lines:
        stripped = line.strip()
        # Word count in any form (numeric or word)
        if re.match(r"(?i)^\(?\s*(word\s*count|total\s*words|character\s*count)\b", stripped):
            continue
        # "Target: X words" metadata (may have mangled numbers after pronunciation)
        if re.search(r"(?i)\btarget\s*:\s*.*\bwords?\b", stripped):
            continue
        # "approximately X min spoken" metadata
        if re.search(r"(?i)\bapproximately\s+.*\bmin(utes?)?\s+(spoken|audio|reading)\b", stripped):
            continue
        cleaned.append(line)
    return "\n".join(cleaned)


# Sentence-end pattern: period/!/?  followed by two+ spaces or a space before
# a capital letter (catches "sentence. Next sentence" even with single space).
_SENTENCE_SPLIT_RE = None


def _break_long_paragraphs(text: str, max_chars: int = 400) -> str:
    """Split paragraphs longer than *max_chars* at sentence boundaries.

    Keeps paragraphs at roughly 1-3 sentences so TTS produces natural pauses.
    """
    import re

    global _SENTENCE_SPLIT_RE
    if _SENTENCE_SPLIT_RE is None:
        # Split after sentence-ending punctuation followed by a space and
        # uppercase letter (the start of the next sentence).
        _SENTENCE_SPLIT_RE = re.compile(
            r'(?<=[.!?])\s+(?=[A-Z\u0400-\u04FF])'
        )

    out_paragraphs: list[str] = []
    for para in text.split("\n\n"):
        if len(para) <= max_chars:
            out_paragraphs.append(para)
            continue
        # Split into individual sentences
        sentences = _SENTENCE_SPLIT_RE.split(para)
        chunk: list[str] = []
        chunk_len = 0
        for sent in sentences:
            if chunk and chunk_len + len(sent) > max_chars:
                out_paragraphs.append(" ".join(chunk))
                chunk = []
                chunk_len = 0
            chunk.append(sent)
            chunk_len += len(sent) + 1  # +1 for joining space
        if chunk:
            out_paragraphs.append(" ".join(chunk))

    return "\n\n".join(out_paragraphs)


def _short_source(yt, short_idx, fill_mode, final_mp3, transcript_path,
                  transcript_words, work_dir, caption_offset, result,
                  episode_source=None, slug="", episode_num=None):
    """``(audio, transcript, words)`` a Short is cut from (Oct 30 2026).

    The hook Short (Short #1, ``hook_open``) renders from a copy of the mix
    and transcript with the episode's map sentence spliced out
    (``engine.short_furniture``), so it goes from the hook and the show's
    name straight into the hook's story; every other Short, and any
    failure, renders from the episode itself.
    """
    source = (final_mp3, transcript_path, transcript_words)
    # Dec 1 2026: the identity line goes with the map, from the EPISODE's own
    # mix and transcript (the long-form's cut copy no longer has the map to
    # find), in the hook Short only (engine.short_furniture.identity_cut).
    if short_idx == 0 and fill_mode == "hook_open":
        from engine.short_furniture import ARM_IDENTITY_CUT, shorts_identity_arm
        _id_arm = shorts_identity_arm(getattr(yt, "shorts_skip_identity", "off"),
                                      slug, episode_num)
        if _id_arm:
            result["shorts_identity_arm"] = _id_arm
        _ep_mp3, _ep_tx = episode_source or (final_mp3, transcript_path)
        if _id_arm == ARM_IDENTITY_CUT and _ep_tx is not None:
            from engine.short_furniture import spliced_short_source
            spliced = spliced_short_source(Path(_ep_mp3), Path(_ep_tx), work_dir,
                                           audio_offset=caption_offset,
                                           suffix="_short_identity", identity=True)
            if spliced is not None:
                audio, tx, cut_s = spliced
                result["shorts_identity_cut_s"] = cut_s
                logger.info("Hook Short: the identity line and map (%.1f s) are cut", cut_s)
                words: list = []
                if transcript_words:
                    try:
                        from engine.visual_reuse import load_transcript_words
                        words = load_transcript_words(tx)
                    except Exception:  # noqa: BLE001 — cuts fall back to the grid
                        words = []
                return audio, tx, words
            # No identity cut possible: the arm is recorded as kept.
            result["shorts_identity_arm"] = "identity_kept"
    # Nov 24 2026: in the long-form's cut arm the whole stage already reads
    # a source without the map, so the hook Short is cut from it as it is.
    if (short_idx == 0 and fill_mode == "hook_open"
            and result.get("long_form_map_cut_s")):
        result["shorts_map_cut_s"] = result["long_form_map_cut_s"]
        return source
    if not (short_idx == 0 and fill_mode == "hook_open"
            and transcript_path is not None
            and bool(getattr(yt, "shorts_skip_map", False))):
        return source
    from engine.short_furniture import spliced_short_source
    spliced = spliced_short_source(final_mp3, Path(transcript_path), work_dir,
                                   audio_offset=caption_offset)
    if spliced is None:
        return source
    audio, tx, cut_s = spliced
    result["shorts_map_cut_s"] = cut_s
    logger.info("Hook Short: the map (%.1f s) is cut from the clip", cut_s)
    words: list = []
    if transcript_words:
        try:
            from engine.visual_reuse import load_transcript_words
            words = load_transcript_words(tx)
        except Exception:  # noqa: BLE001 — cuts fall back to the grid
            words = []
    return audio, tx, words


def _plan_hook_board(config, *, early_plan, hook, digest_text, headlines,
                     source, transcript_path, caption_tx, tracker):
    """``(storyboard, source)`` of the hook Short (Dec 28 2026).

    *source* is ``_short_source`` for Short #1, taking the episode's words
    and the voice's offset in the mix; what it returns is kept for the Shorts
    loop, so the clip is cut once. ``(None, None)`` when the show has the
    storyboard off or Short #1 is not the episode's opening; ``(None,
    source)`` when the scenes could not be written. A show whose Short buys no
    pictures (``engine.short_from_long``) gets its beats alone: nothing is
    written and nothing is asked of xAI.
    """
    from engine import short_from_long
    from engine import short_storyboard as boards

    yt = config.youtube
    opens_on_hook = (
        early_plan[0][2] == "hook_open" if early_plan
        else bool(getattr(yt, "shorts_first_is_hook", True))
        and getattr(yt, "shorts_start_offset", None) is None)
    if not (boards.enabled(config) and opens_on_hook):
        return None, None
    from engine.scene_briefs import house_style
    from engine.shorts_selector import end_on_sentence
    from engine.visual_reuse import load_transcript_words

    offset = float(getattr(config.audio, "voice_intro_delay", 0.0) or 0.0)
    src = source(load_transcript_words(transcript_path), offset)
    start = float(early_plan[0][0]) if early_plan else offset
    duration = end_on_sentence(
        src[2], start, float(yt.short_duration_seconds or 35.0),
        audio_offset_s=offset)
    # Names as the script spells them: the scenes are written from these.
    words = load_transcript_words(caption_tx(src[1])) or src[2]
    if short_from_long.enabled(config):
        beats = boards.plan_beats(words, start - offset, duration, boards.HOOK_PICTURES,
                                  end_card_s=boards.end_card_seconds(config))
        return (boards.Storyboard(beats=beats) if len(beats) >= 2 else None), src
    board = boards.make_board(
        words, start - offset, duration, boards.HOOK_PICTURES,
        end_card_s=boards.end_card_seconds(config),
        digest_text=digest_text, hook=hook, headlines=headlines,
        show_name=config.name,
        show_descriptor=house_style(yt, ""),
        language=("Russian" if getattr(yt, "channel", "en") == "ru" else "English"),
        tracker=tracker)
    return board, src


def _long_form_source(config, episode_num, final_mp3, transcript_path,
                      chapters_path, work_dir, result):
    """``(audio, transcript, chapters)`` the YouTube stage reads (Nov 24 2026).

    In the cut arm of ``youtube.long_form_skip_map`` these are copies with
    the map sentence spliced out (``engine.short_furniture``); in the keep
    arm, off, or on any failure they are the episode's own. Records
    ``long_form_map_arm`` only for an episode that HAS a map, so both arms
    of the readout hold mapped episodes, and ``long_form_map_cut_s``.
    """
    source = (final_mp3, transcript_path, chapters_path)
    try:
        from engine import short_furniture as sf

        arm = sf.long_form_map_arm(
            getattr(config.youtube, "long_form_skip_map", "off"), episode_num)
        if not arm or transcript_path is None:
            return source
        if sf.episode_map_cut(Path(transcript_path)) is None:
            return source
        if arm == sf.ARM_MAP_KEPT:
            result["long_form_map_arm"] = arm
            return source
        offset = float(getattr(config.audio, "voice_intro_delay", 0.0) or 0.0)
        spliced = sf.spliced_long_source(
            final_mp3, Path(transcript_path),
            chapters_path if chapters_path and Path(chapters_path).exists() else None,
            work_dir, audio_offset=offset)
        if spliced is None:
            return source
        audio, tx, chapters, cut_s = spliced
        result["long_form_map_arm"] = arm
        result["long_form_map_cut_s"] = cut_s
        logger.info("Long-form: the map (%.1f s) is cut from the YouTube render", cut_s)
        return audio, tx, (chapters or chapters_path)
    except Exception as exc:  # noqa: BLE001 — never block a render
        logger.warning("Long-form map splice skipped: %s", exc)
        return source


def _publish_youtube(
    config,
    *,
    episode_num: int,
    today: "datetime.date",
    today_str: str,
    hook: str,
    digest_text: str,
    final_mp3: "Path",
    audio_url: str,
    chapters_path: "Path",
    digests_dir: "Path",
    args,
    is_weekly_recap: bool = False,
    tracker: "dict | None" = None,
) -> dict:
    """Render long-form + Shorts video assets and upload them to YouTube.

    *tracker* (Oct 2 2026): the episode's credit tracker, threaded to the
    two LLM calls this stage makes (scene briefs, YouTube title bundle) so
    their spend reaches the credit file. ``None`` = unrecorded, as before.

    Returns a ``{"long_url": ..., "short_url": ...}`` dict with whichever
    URLs succeeded; missing keys mean that variant was disabled or
    failed (failures are logged, not raised — this stage must never
    crash a run).
    """
    result: dict = {}

    if getattr(args, "skip_youtube", False):
        logger.info("YouTube publishing skipped (--skip-youtube).")
        return result
    if not getattr(config, "youtube", None) or not config.youtube.enabled:
        logger.info("YouTube publishing disabled in config.")
        return result
    if not final_mp3 or not final_mp3.exists():
        logger.info("YouTube publishing skipped — no final mp3.")
        return result

    # Oct 9 2026: bound before the policy try so the imagery stage can
    # read plan["shorts_probe"] even when the policy load failed.
    _yt_plan: dict = {}
    # ---- Adaptive publishing policy (July 2026) ----
    # api/youtube_policy.json (rebuilt nightly by
    # scripts/update_youtube_policy.py from real per-video velocity, per
    # channel) can gate long-form off / set the Shorts count for this show.
    # Best-effort by contract: any failure here — missing file, absent slug,
    # opt-out via youtube.adaptive_publishing: false — resolves to the exact
    # legacy YAML behavior. YAML files are never modified at runtime.
    _policy_publish_long = bool(config.youtube.publish_long_form)
    _policy_shorts_count = max(
        1, int(getattr(config.youtube, "shorts_per_episode", 1) or 1)
    )
    try:
        from engine.youtube_policy import load_policy, resolve_publish_plan
        _yt_plan = resolve_publish_plan(
            load_policy(PROJECT_ROOT / "api" / "youtube_policy.json"),
            slug=config.slug,
            channel=(getattr(config.youtube, "channel", "en") or "en"),
            yaml_publish_long=_policy_publish_long,
            yaml_shorts=_policy_shorts_count,
            smart_mode=(
                getattr(config.youtube, "shorts_start_mode", "voice") == "smart"
            ),
            adaptive_enabled=bool(
                getattr(config.youtube, "adaptive_publishing", True)
            ),
        )
        # Sep 22 2026: the Shorts count comes from the plan on EVERY path,
        # applied or not — resolve_publish_plan clamps the YAML value to
        # the per-channel ceiling (EN: 1), and taking it only when a
        # policy entry applied let a missing policy file or
        # `adaptive_publishing: false` ship tesla.yaml's 2.
        _policy_shorts_count = int(_yt_plan["shorts"])
        if _yt_plan.get("applied"):
            _policy_long_skipped = (
                _policy_publish_long and not _yt_plan["publish_long"]
            )
            _policy_publish_long = bool(_yt_plan["publish_long"])
            result["yt_policy_tier"] = str(_yt_plan.get("tier") or "")
            result["yt_policy_long_skipped"] = _policy_long_skipped
            result["yt_policy_shorts"] = _policy_shorts_count
            if _policy_long_skipped:
                logger.warning(
                    "yt policy: %s tier %s — long-form skipped "
                    "(Shorts still publish). %s",
                    config.slug, _yt_plan.get("tier"),
                    _yt_plan.get("reason") or "",
                )
            else:
                logger.info(
                    "yt policy: %s tier %s — long_form=%s shorts=%d",
                    config.slug, _yt_plan.get("tier"),
                    _policy_publish_long, _policy_shorts_count,
                )
    except Exception as exc:  # noqa: BLE001 — policy must never block publish
        logger.warning("yt policy resolution failed (%s) — YAML behavior", exc)

    # Dec 15 2026: an operator test hold on this show's YouTube long-form
    # (youtube.long_form_hold_until). It is applied AFTER the policy so the
    # weekly probe cannot publish through it, and it ends by date.
    try:
        from engine.youtube_policy import long_form_hold_active
        if _policy_publish_long and long_form_hold_active(
                getattr(config.youtube, "long_form_hold_until", "")):
            _policy_publish_long = False
            result["yt_long_form_hold"] = True
            logger.warning(
                "yt: %s long-form held until %s (operator test); Shorts still publish.",
                config.slug, config.youtube.long_form_hold_until,
            )
    except Exception as exc:  # noqa: BLE001 — a hold must never block publish
        logger.warning("yt long-form hold check failed (%s); no hold", exc)

    # Resolve cover image. Prefer the slug-derived name; then fall back to the
    # basename the show references in its RSS <itunes:image> (some shows name
    # the file after the title, e.g. first-principles-daily.jpg) so a YouTube-
    # enabled show with a title-named cover still gets its art instead of
    # silently skipping the upload.
    cover_path = None
    cover_candidates = [
        PROJECT_ROOT / "assets" / "covers" / f"{config.slug.replace('_', '-')}.jpg",
        PROJECT_ROOT / "assets" / "covers" / f"{config.slug}.jpg",
    ]
    _rss_image = getattr(config.publishing, "rss_image", "") or ""
    _rss_basename = _rss_image.rstrip("/").rsplit("/", 1)[-1]
    if _rss_basename:
        cover_candidates.append(PROJECT_ROOT / "assets" / "covers" / _rss_basename)
    for candidate in cover_candidates:
        if candidate.exists():
            cover_path = candidate
            break
    if cover_path is None:
        logger.warning(
            "YouTube: no cover art under assets/covers/ for slug=%s — skipping.",
            config.slug,
        )
        return result

    from engine.captions import (
        find_transcript_for_episode,
        transcript_to_ass_full,
        transcript_to_ass_window,
        transcript_to_srt,
        transcript_to_srt_window,
    )
    from engine.publisher import (
        generate_episode_thumbnail,
        generate_shorts_end_card,
        generate_shorts_thumbnail,
    )
    from engine.video import build_long_form_video, build_short_video
    from engine.youtube_shorts import (
        resolve_shorts_start_offset,
        should_upload_shorts_today,
    )
    from engine.video_metadata import (
        build_long_form_metadata,
        build_short_metadata,
    )
    from engine.visual_assets import fetch_scene_images
    from engine.youtube import (
        add_video_to_playlist,
        get_channel_credentials_from_env,
        upload_video,
    )

    credentials = get_channel_credentials_from_env(config.youtube.channel)
    if credentials is None:
        logger.warning(
            "YouTube credentials missing for channel=%s — skipping upload.",
            config.youtube.channel,
        )
        return result

    # ---- East-coast release schedule (Oct 17 2026, operator-directed) ----
    # The long-form and the hook Short upload now, private with publishAt
    # at the show's slot in engine/release_schedule.py (hook Short 7:00 ET
    # + 15 min x rank among this channel's YouTube shows; long-form in the
    # same slot since Oct 25 2026). Only a PUBLIC show is scheduled (publishAt would make
    # an unlisted/private upload public). Best-effort by contract: any
    # failure here, a passed slot, or YouTube refusing the publishAt means
    # the video publishes now, exactly as before.
    _release_on = bool(
        getattr(config.youtube, "release_schedule_enabled", False)
    ) and str(getattr(config.youtube, "privacy_status", "public")
              or "public").lower() == "public"
    # Dec 1 2026 (docs/reviews/video_misses_2026_12_01.md): the release
    # A/B. The "upload" arm publishes on upload, as before Oct 17. Recorded
    # only while the A/B (or "upload") is set, so today's rows keep their shape.
    _release_arm = ""
    try:
        from engine.release_schedule import (
            RELEASE_SLOT as _RELEASE_SLOT,
            youtube_release_for as _youtube_release_for,
        )
        _release_mode = str(getattr(config.youtube, "youtube_release_mode",
                                    "slot") or "slot").strip().lower()
        if _release_on and _release_mode != _RELEASE_SLOT:
            _release_arm = _youtube_release_for(config, episode_num)
            _release_on = _release_arm == _RELEASE_SLOT
            result["youtube_release_arm"] = _release_arm
    except Exception as _ra_exc:  # noqa: BLE001 — the slot, as today
        logger.warning("release arm unavailable (%s) — using the slot", _ra_exc)
        _release_arm = ""
    _release_peers: "list[str] | None" = None
    _long_publish_at = None   # set when the long-form is scheduled
    _short1_at = None         # set when the hook Short is scheduled
    if _release_on:
        try:
            import yaml as _rs_yaml
            _rs_channel = (getattr(config.youtube, "channel", "en")
                           or "en").lower()
            _release_peers = []
            for _rs_path in sorted((PROJECT_ROOT / "shows").glob("*.yaml")):
                if _rs_path.name.startswith("_"):
                    continue
                try:
                    _rs_doc = _rs_yaml.safe_load(
                        _rs_path.read_text(encoding="utf-8")) or {}
                except Exception:  # noqa: BLE001 — one bad file ranks nothing
                    continue
                if not isinstance(_rs_doc, dict):
                    continue
                _rs_yt = _rs_doc.get("youtube") or {}
                if not isinstance(_rs_yt, dict) or not _rs_yt.get("enabled"):
                    continue
                if str(_rs_yt.get("channel") or "en").lower() != _rs_channel:
                    continue
                _release_peers.append(str(_rs_doc.get("slug") or _rs_path.stem))
            if config.slug not in _release_peers:
                _release_peers.append(config.slug)
        except Exception as _rs_exc:  # noqa: BLE001 — rank against the tuple
            logger.warning("release schedule: peer list unavailable (%s) — "
                           "ranking against the full release order", _rs_exc)
            _release_peers = None

    def _long_hidden_from(t) -> bool:
        """True when a video going public at *t* (``None`` = now) would
        link a long-form that is still private (scheduled later)."""
        if _long_publish_at is None or not long_url:
            return False
        return t is None or t < _long_publish_at

    def _schedule_refused(exc: BaseException) -> bool:
        """YouTube turned the publishAt down (HTTP 400 at insert naming the
        scheduled publishing time): the upload is retried once, published
        now. Oct 18 2026: a bare 400 is NOT a publishAt refusal — a 400 for
        a bad title or description would re-send 100-300 MB to fail the
        same way — so the error text must name the schedule."""
        _txt = str(exc).lower()
        return any(k in _txt for k in (
            "publishat", "publish_at", "publishing time", "scheduled publishing"))

    # LLM-optimized YouTube title (click-tuned, separate from the spoken
    # hook). Used by the LONG-FORM upload only (Shorts titles come from
    # build_short_metadata's per-window headline); the extra candidates are
    # stashed for the operator's "Test & Compare" A/B. Pure metadata (no
    # audio impact); best-effort — falls back to the hook-based title in
    # build_long_form_metadata when empty. Opt-out via
    # youtube.optimized_titles. Runs AFTER the credentials early-return so a
    # cred-less environment never pays the Grok call for titles it can't use.
    yt_title = ""
    yt_title_variants: list = []
    yt_punch_text = ""
    yt_subject_text = ""
    yt_short_titles: list = []
    _early_shorts_plan: "list[tuple[float, str, str]]" = []

    # July 18 2026: the transcript find + multi-Shorts window selection are
    # hoisted ABOVE the title call so ONE Grok "title bundle" call can also
    # produce a thumbnail punch text and a per-window Short title. The
    # selected plan is reused by the Shorts section below (single source of
    # truth — no double-selection drift). find_transcript_for_episode is
    # side-effect-free.
    transcript_path = find_transcript_for_episode(
        digests_dir, config.episode.prefix, episode_num, f"{today:%Y%m%d}",
    )
    # Nov 24 2026: the long-form opens on the story. In the cut arm the whole
    # YouTube stage reads ONE spliced timeline (mix, transcript, chapters)
    # with the map sentence removed; the episode's own files are untouched.
    _episode_stem = final_mp3.stem
    _episode_source = (final_mp3, transcript_path)
    final_mp3, transcript_path, chapters_path = _long_form_source(
        config, episode_num, final_mp3, transcript_path, chapters_path,
        digests_dir / "youtube_tmp", result)
    # Dec 1 2026: the caption track spells names as the script does
    # (engine/caption_text.py; youtube.caption_script_text). Whisper wrote the
    # network's own name "Narin" and Teslarati "Tesla Roddy" on the track.
    _caption_script = None
    if bool(getattr(config.youtube, "caption_script_text", True)):
        try:
            _reader_txt = digests_dir / (
                f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}_reader.txt")
            if _reader_txt.exists():
                _caption_script = _reader_txt.read_text(encoding="utf-8")
        except OSError:
            _caption_script = None

    def _caption_tx(path):
        if not _caption_script or path is None:
            return path
        from engine.caption_text import captioned_transcript
        out, n = captioned_transcript(path, _caption_script,
                                      digests_dir / "youtube_tmp")
        if n:
            result["caption_names_respelled"] = max(
                int(result.get("caption_names_respelled", 0) or 0), int(n))
        return out
    if (_policy_shorts_count > 1
            and (getattr(config.youtube, "shorts_start_mode", None) or "voice") == "smart"
            and getattr(config.youtube, "shorts_start_offset", None) is None
            and transcript_path is not None):
        try:
            from engine.shorts_selector import pick_top_n_engaging_windows
            from engine.audio import get_audio_duration as _early_dur
            _voice_off = float(
                getattr(config.audio, "voice_intro_delay", 0.0) or 0.0)
            _early_ep_dur = _early_dur(str(final_mp3)) or 0.0
            _early_windows = pick_top_n_engaging_windows(
                transcript_path,
                n=_policy_shorts_count,
                audio_offset=_voice_off,
                audio_duration=_early_ep_dur,
                window_duration=float(
                    config.youtube.short_duration_seconds or 35.0),
                min_start_final=_voice_off,
                min_score_threshold=float(getattr(
                    config.youtube, "shorts_min_score_threshold", 5.0) or 5.0),
                fill_to_n=bool(getattr(
                    config.youtube, "shorts_fill_to_requested", True)),
            )
            # Hook-first (July 31 2026 operator directive): Short #1 is
            # the episode's opening hook sequence on every channel; the
            # smart windows fill the remaining slots (overlaps dropped).
            # window="hook" flows into metrics + the video index so the
            # analytics loop can score the change against smart windows.
            if (bool(getattr(config.youtube, "shorts_first_is_hook", True))
                    and getattr(config.youtube, "shorts_start_offset",
                                None) is None):
                from engine.shorts_selector import hook_first_windows
                _early_windows = hook_first_windows(
                    _early_windows,
                    n=_policy_shorts_count,
                    hook_start=_voice_off,
                    window_duration=float(
                        config.youtube.short_duration_seconds or 35.0),
                    hook_text=hook or "",
                )
            _early_shorts_plan = [
                (
                    w.start_seconds,
                    (w.opening_text or hook).strip() or hook,
                    ("hook_open" if w.score == float("inf")
                     else "qualified" if getattr(w, "qualified", True)
                     else "filled"),
                )
                for w in _early_windows
            ]
        except Exception as exc:  # noqa: BLE001 — best-effort
            logger.warning("Early Shorts window selection failed (%s)", exc)
            _early_shorts_plan = []

    # One Grok call → long-form title candidates + thumbnail punch text +
    # per-window Short titles. Runs whenever Shorts OR long-form publish
    # (Shorts are the growth format, and the shared thumbnail ships even on
    # shorts-only tiers). Best-effort: empty fields fall back to the legacy
    # hook-based title / hook thumbnail / opening-text Short headlines.
    if getattr(config.youtube, "optimized_titles", True):
        try:
            from engine.youtube_titles import generate_title_bundle

            _window_texts = ([t for _, t, _ in _early_shorts_plan]
                             or [hook or ""])
            _bundle = generate_title_bundle(
                hook=hook or "",
                digest_text=digest_text or "",
                show_name=config.name,
                episode_num=episode_num,
                keywords=list(getattr(config, "keywords", []) or []),
                n=3,
                perf_dir=digests_dir,
                short_window_texts=_window_texts,
                channel=getattr(config.youtube, "channel", "en") or "en",
                tracker=tracker,
            )
            yt_title_variants = list(_bundle.get("titles") or [])
            # Nov 29 2026: a title stating a one-day share move its quote
            # contradicts is dropped (engine/price_moves.py; MIT Ep243).
            try:
                from engine.price_moves import committed_quotes, drop_mismatched_titles

                _kept_titles = drop_mismatched_titles(
                    yt_title_variants, committed_quotes(Path(__file__).resolve().parent))
                if len(_kept_titles) < len(yt_title_variants):
                    result["youtube_title_price_move_dropped"] = (
                        len(yt_title_variants) - len(_kept_titles))
                    yt_title_variants = _kept_titles
            except Exception as _pm_exc:  # noqa: BLE001 — never block a publish
                logger.warning("Title price-move check skipped: %s", _pm_exc)
            # Dec 11 2026: a follow-up day ships the candidate that leads
            # with what changed, never a restatement of a recent title
            # (engine.youtube_titles.prefer_fresh_title; Tesla Dec 10/11).
            try:
                from engine.youtube_titles import prefer_fresh_title, recent_long_titles

                _recent = recent_long_titles(digests_dir, today=f"{today:%Y-%m-%d}")
                _fresh = prefer_fresh_title(yt_title_variants, _recent,
                                            show_name=config.name)
                if _fresh and yt_title_variants and _fresh[0] != yt_title_variants[0]:
                    result["youtube_title_repeat_demoted"] = 1
                    logger.info("YouTube title %r restates a recent title; shipping %r",
                                yt_title_variants[0], _fresh[0])
                yt_title_variants = _fresh
            except Exception as _fr_exc:  # noqa: BLE001 — never block a publish
                logger.warning("Title freshness check skipped: %s", _fr_exc)
            yt_punch_text = (
                str(_bundle.get("punch_text") or "")
                if getattr(config.youtube, "thumbnail_punch_text", True)
                else ""
            )
            yt_short_titles = list(_bundle.get("short_titles") or [])
            yt_subject_text = str(_bundle.get("subject_text") or "")
            if yt_title_variants:
                yt_title = yt_title_variants[0]
                result["youtube_title"] = yt_title
                result["youtube_title_variants"] = yt_title_variants
            if yt_punch_text:
                result["thumbnail_punch_text"] = yt_punch_text
            logger.info(
                "YouTube title bundle: title=%r punch=%r short_titles=%d",
                yt_title or "(fallback)", yt_punch_text or "(none)",
                len([t for t in yt_short_titles if t]),
            )
        except Exception as exc:  # noqa: BLE001 — never block a publish
            logger.warning("Title bundle generation skipped: %s", exc)

    work_dir = digests_dir / "youtube_tmp"
    work_dir.mkdir(parents=True, exist_ok=True)
    base_name = _episode_stem  # e.g. Tesla_Shorts_Time_Pod_Ep042_20260425
    long_video_path = work_dir / f"{base_name}.mp4"
    thumbnail_path = work_dir / f"{base_name}_thumb.jpg"
    short_thumbnail_path = work_dir / f"{base_name}_short_thumb.jpg"
    show_label = config.publishing.rss_title or config.name

    try:
        _thumb_path, _thumb_hook_font = generate_episode_thumbnail(
            cover_path,
            episode_num=episode_num,
            date_str=today_str,
            output_path=thumbnail_path,
            hook=hook,
            show_name=show_label,
            punch_text=yt_punch_text,
        )
        if _thumb_hook_font is not None:
            result["thumbnail_autofit_font_size"] = int(_thumb_hook_font)
    except Exception as exc:  # pragma: no cover - thumbnail rendering best-effort
        logger.warning("Long-form thumbnail generation failed: %s", exc)
        thumbnail_path = None  # type: ignore[assignment]

    # ---- Build captions SRT (optional — falls back to no captions) ----
    # (transcript_path was found above the title-bundle call.)
    srt_path = None
    long_ass_path = None
    if transcript_path is not None:
        try:
            srt_candidate = work_dir / f"{base_name}.srt"
            # Whisper transcribes the voice-only raw MP3 (music
            # confuses the segment timestamps), but the long-form
            # video uses the final MP3 that prepends
            # ``voice_intro_delay`` seconds of music. Offset the SRT
            # by exactly that delay so the burned-in captions land
            # on the speech instead of the music intro. See the
            # captions.transcript_to_srt docstring for context.
            _caption_offset = float(
                getattr(config.audio, "voice_intro_delay", 0.0) or 0.0
            )
            transcript_to_srt(
                _caption_tx(transcript_path),
                srt_candidate,
                audio_offset_seconds=_caption_offset,
            )
            srt_path = srt_candidate
        except Exception as exc:  # pragma: no cover — best-effort
            logger.warning("Caption generation failed: %s", exc)
        # Long-form burn-in prefers per-word ASS (July 31 2026 — B1),
        # mirroring the Shorts ASS-first/SRT-fallback pattern. Only
        # built when the burn-in flag is on (the default long-form
        # caption layer is the uploaded track, which stays SRT — the
        # YouTube captions API doesn't take ASS).
        if getattr(config.youtube, "long_form_burn_in_captions", False):
            try:
                _lf_offset = float(
                    getattr(config.audio, "voice_intro_delay", 0.0) or 0.0
                )
                ass_candidate = work_dir / f"{base_name}.ass"
                transcript_to_ass_full(
                    _caption_tx(transcript_path),
                    ass_candidate,
                    audio_offset_seconds=_lf_offset,
                )
                if (ass_candidate.exists()
                        and ass_candidate.stat().st_size > 0
                        and "Dialogue:" in ass_candidate.read_text(
                            encoding="utf-8", errors="replace")):
                    long_ass_path = ass_candidate
                    result["long_form_captions_path"] = "ass"
                    logger.info("Long-form captions: per-word ASS path")
                else:
                    result["long_form_captions_path"] = "srt_fallback"
                    logger.info(
                        "Long-form captions: SRT fallback (no word-level "
                        "cues in transcript)",
                    )
            except Exception as exc:  # pragma: no cover — best-effort
                result["long_form_captions_path"] = "srt_fallback"
                logger.warning("Long-form ASS caption generation failed: "
                               "%s — SRT fallback", exc)

    # ---- Video generation (June 2026 Grok Video experiment) ----
    # When ``video_provider`` is set to "grok", generate full videos from the
    # podcast script instead of still-image slideshows. This is a distinct
    # path from the image provider logic (the two don't mix). Cost: ~$0.07/sec
    # for 720p, so a 12-min episode costs ~$50.40. Early test for Tesla to
    # measure engagement delta vs. image-based approach.
    yt = config.youtube
    video_provider = (getattr(yt, "video_provider", None) or "").lower()
    grok_video_cost = 0.0
    grok_video_failures: list = []
    grok_video_result = None

    if video_provider == "grok" and getattr(yt, "enabled", False):
        try:
            from engine.grok_video import generate_grok_videos

            resolution = getattr(yt, "video_resolution", "720p")
            aspect_ratio = getattr(yt, "video_aspect_ratio", "16:9")

            # Budget the (slow, optional) video step against the time LEFT in
            # the pipeline, holding back the commit/finalize reserve. If too
            # little is left, skip video entirely and fall back to the image
            # slideshow rather than risk the SIGALRM skipping the git commit.
            _video_budget = _pipeline_budget_remaining() - _PIPELINE_COMMIT_RESERVE_S
            if _video_budget < 60:
                logger.warning(
                    "Skipping Grok Video — only %.0fs left after the commit "
                    "reserve; falling back to image slideshow",
                    _video_budget,
                )
                video_provider = None  # Fall through to image provider logic
                raise _SkipVideo()

            logger.info(
                "Generating Grok Video for episode %d (%s @ %s, budget %.0fs)",
                episode_num, resolution, aspect_ratio, _video_budget,
            )

            # Read the podcast script to use as video generation input
            # The script is what was synthesized and saved to _tts.txt
            script_path = digests_dir / f"{config.episode.prefix}_Ep{episode_num:03d}_{today:%Y%m%d}_tts.txt"
            podcast_script = ""
            if script_path.exists():
                podcast_script = script_path.read_text(encoding="utf-8")

            if not podcast_script:
                logger.warning("Podcast script not found for video generation")

            grok_video_result = generate_grok_videos(
                work_dir=digests_dir,
                episode_num=episode_num,
                podcast_script=podcast_script,
                hook=hook,
                episode_title=f"{config.name} Ep{episode_num}",
                resolution=resolution,
                aspect_ratio=aspect_ratio,
                generate_short=True,
                short_duration_seconds=getattr(yt, "short_duration_seconds", 40),
                final_mp3_path=final_mp3,  # Pre-mixed audio with intro/outro/EQ
                show_config=config,  # For show-specific video prompts
                max_total_seconds=_video_budget,
            )

            if grok_video_result.full_video_path and grok_video_result.full_video_path.exists():
                # Use the generated video as the long-form upload
                long_video_path = grok_video_result.full_video_path
                logger.info(
                    "Grok Video generated: full=%s, short=%s",
                    long_video_path,
                    grok_video_result.short_video_path,
                )
                grok_video_cost = grok_video_result.total_cost_usd
                grok_video_failures.extend(grok_video_result.failures)
            else:
                logger.warning(
                    "Grok Video failed or produced no output; falling back to image slideshow"
                )
                video_provider = None  # Fall through to image provider logic
        except _SkipVideo:
            pass  # Budget guard already logged + set video_provider=None
        except Exception as exc:
            logger.warning(
                "Grok Video generation failed: %s; falling back to image slideshow",
                exc,
            )
            video_provider = None  # Fall through to image provider logic

    # ---- Resolve scene slideshow ----
    # ``image_provider`` selects between three paths (May 2026 rollout):
    #   pexels  — free Pexels search; same set used for long-form + Shorts
    #   grok    — Grok Imagine generates two distinct sets per episode
    #             (long-form 16:9 + Shorts 9:16) prompted from the hook
    #   hybrid  — Pexels for long-form, Grok for Shorts only
    #
    # This is skipped if ``video_provider`` is enabled (videos replace slides).
    image_provider = (getattr(yt, "image_provider", "pexels") or "pexels").lower()

    long_scene_paths = [cover_path]
    short_scene_paths = [cover_path]
    pexels_attribution: list = []
    pexels_filtered = 0
    grok_image_cost = 0.0
    grok_images_generated = 0
    grok_image_widths: list = []   # delivered px widths (Sep 3 2026)
    grok_image_lights: list = []   # how light each picture is (Dec 28 2026)
    grok_image_failures: list = []
    # Gallery upload counters (Phase 1 → diagnostics added May 2026).
    # Surfaced in per-episode metrics so we can tell from the dashboard
    # whether the gallery R2 bucket is actually receiving uploads or
    # silently no-op'ing on a misconfigured environment.
    gallery_uploaded = 0
    gallery_attempted = 0
    gallery_skipped_reason = ""
    # Path → Grok Imagine prompt for THIS episode's fresh scenes, so the
    # chapter-aware scene scheduler can score fresh images against chapter
    # titles the same way library images are scored via the manifest.
    # Populated by _run_grok_path (filenames are grok_<NN>.<ext> where NN is
    # the prompt index — same pairing the gallery uploader relies on).
    fresh_scene_prompts: dict = {}

    def _run_pexels_path(into_long: bool, into_short: bool):
        nonlocal pexels_attribution, pexels_filtered
        try:
            scene_set = fetch_scene_images(
                work_dir=work_dir,
                episode_num=episode_num,
                keywords=list(getattr(config, "keywords", []) or []),
                fallback_cover=cover_path,
                image_queries=list(getattr(yt, "image_queries", []) or []),
                image_query_prefix=getattr(yt, "image_query_prefix", "") or "",
                safe_skip_terms=list(getattr(yt, "image_safe_skip_terms", []) or []),
            )
            if not scene_set.is_fallback and len(scene_set) >= 2:
                if into_long:
                    nonlocal_paths = scene_set.paths()
                    long_scene_paths[:] = nonlocal_paths
                if into_short:
                    short_scene_paths[:] = scene_set.paths()
                pexels_attribution = scene_set.attribution_lines()
            pexels_filtered = int(getattr(scene_set, "photos_filtered", 0) or 0)
        except Exception as exc:  # pragma: no cover — best-effort
            logger.warning("Pexels scene fetch failed: %s", exc)

    # Pull per-story headlines from the digest once, then reuse for both
    # 16:9 and 9:16 prompt builds. Operator caught (Tesla long-form +
    # Shorts, May 7 2026) every Grok slide rendering the same headline
    # because every prompt previously embedded the lone episode hook.
    # Per-scene headlines = visually diverse slideshow.
    try:
        from engine.grok_imagine import extract_story_headlines as _extract_headlines
        _scene_contexts = _extract_headlines(digest_text or "", max_count=12)
        # Oct 11 2026: essay sections (deep dives, AI & Compute) are
        # stories too; without them a two-item day padded its image set
        # with the show's static keywords. engine.scene_briefs.
        if len(_scene_contexts) < 6:
            from engine.scene_briefs import essay_section_leads
            for _lead in essay_section_leads(digest_text or "", max_n=4):
                if _lead not in _scene_contexts:
                    _scene_contexts.append(_lead)
    except Exception:  # pragma: no cover — best-effort
        _scene_contexts = []

    # Story-driven scene briefs (Sep 2026, engine.scene_briefs): one
    # concrete visual scene per story, written once and shared by the
    # 16:9 and 9:16 sets so the pictures follow the narration instead
    # of the show's static keyword list.
    _scene_briefs: list = []
    # Dec 1 2026: the story each brief was written for, index for index
    # (the hook leads and a repeated brief drops, so brief i is not
    # _scene_contexts[i]).
    _brief_stories: list = []
    try:
        if str(getattr(yt, "image_provider", "pexels")) in ("grok", "hybrid"):
            from engine.scene_briefs import generate_scene_briefs, house_style
            # Sep 22 2026: the retention flywheel's per-kind read (what
            # has held THIS show's long-form viewers) reaches the
            # picture editor as one sentence; None = prompt unchanged.
            _style_feedback = None
            try:
                from engine.gallery_library import style_feedback_for
                _style_feedback = style_feedback_for(config.slug, kind="long")
            except Exception as exc:  # noqa: BLE001 — a nudge, never a gate
                logger.debug("style feedback skipped: %s", exc)
            _scene_briefs = generate_scene_briefs(
                _scene_contexts,
                stories_out=_brief_stories,
                hook=hook or "",
                show_name=config.name,
                show_descriptor=house_style(yt),
                max_n=int(getattr(yt, "scenes_per_episode", 8) or 8),
                enabled=bool(getattr(yt, "scene_briefs_enabled", True)),
                style_feedback=_style_feedback,
                tracker=tracker,
            )
            if _style_feedback:
                result["scene_brief_style_feedback"] = True
    except Exception as exc:  # pragma: no cover — best-effort
        logger.warning("scene briefs failed (%s) — legacy prompts", exc)
        _scene_briefs = []

    # Bias Grok Imagine visuals toward the show's currently-tracked narrative
    # programs so the imagery reinforces the ongoing story, not only the day's
    # hook. Tesla uses its bespoke memory module; the Phase-3 memory shows
    # (SpaceX, Fascinating Frontiers, Models & Agents, Planetterrian) use the
    # generalized engine. Best-effort — on any failure (or a show with no
    # memory config) we fall back to hook-only prompts. Even with no live
    # tracker the loader returns the seeded default programs, so the keywords
    # are still meaningful on a brand-new show.
    narrative_keywords = None
    try:
        # Dec 1 2026: the memory tracker has its own name. It was bound to
        # ``tracker`` and so replaced the run's COST tracker for the rest of
        # the video stage on every memory show (Tesla, SpaceX, FF, M&A,
        # Planetterrian): the story-shot briefs and the fact-card labels
        # then logged "LLM usage accounting failed ... 'services'" and their
        # model calls were billed and recorded nowhere.
        if args.show == "tesla":
            from engine import tesla_memory
            _memory = tesla_memory.load_narrative_tracker(Path(config.episode.output_dir))
            programs = _memory.get("programs", {})
        else:
            from engine import show_memory
            mcfg = show_memory.get_config(args.show)
            programs = {}
            if mcfg is not None:
                _memory = show_memory.load_narrative_tracker(
                    Path(config.episode.output_dir), mcfg
                )
                programs = _memory.get("programs", {})
        narrative_keywords = [
            (p.get("display_name") or k).lower()
            for k, p in programs.items()
        ][:6] or None
    except Exception:  # pragma: no cover — best-effort
        narrative_keywords = None

    def _run_grok_path(
        *, aspect: str, label_suffix: str, count: int = 4,
        briefs_override: "list | None" = None,
        contexts_override: "list | None" = None,
        max_workers: int = 1,
    ) -> "list[Path]":
        from engine.grok_imagine import (
            build_image_prompts,
            fetch_scene_images_grok,
            picture_model,
        )
        nonlocal grok_image_cost, grok_images_generated, grok_image_failures
        nonlocal grok_image_widths
        try:
            prompts = build_image_prompts(
                hook=hook or "",
                image_queries=list(getattr(yt, "image_queries", []) or []),
                aspect=aspect,
                # 4 prompts per aspect × 2 aspects (16:9 + 9:16) = 8
                # distinct images per episode. Down from 8 per aspect
                # (16 total) — May 12 2026 retune. Each scene now
                # holds ~2 minutes on long-form (vs ~75 s previously),
                # which is fine for podcast-style YouTube where the
                # imagery is decorative B-roll under voice. Halves
                # the Grok Imagine spend on YouTube-enabled shows
                # (Tesla + MAB). Compliance is unaffected — the
                # ``containsSyntheticMedia`` flag is binary.
                #
                # The 16:9 count drops to 1 on days no long-form video is
                # produced — see ``_fresh_long_scene_count`` below.
                count=count,
                show_descriptor=getattr(
                    yt, "grok_image_descriptor", "photorealistic news photo",
                ),
                per_scene_contexts=_scene_contexts,
                narrative_keywords=narrative_keywords if 'narrative_keywords' in locals() else None,
                scene_briefs=(briefs_override if briefs_override is not None
                              else (_scene_briefs or None)),
            )
            result = fetch_scene_images_grok(
                work_dir=work_dir,
                episode_num=episode_num,
                prompts=prompts,
                fallback_cover=cover_path,
                aspect=aspect,
                label_suffix=label_suffix,
                model=picture_model(config, episode_num),
                max_workers=max_workers,
            )
            grok_image_cost += result.cost_usd
            grok_images_generated += result.images_generated
            grok_image_failures.extend(result.failures)
            grok_image_widths.extend(getattr(result, "widths", []) or [])
            if aspect == "16:9":  # the long-form's, the ones that were dark
                grok_image_lights.extend(getattr(result, "lights", []) or [])
            # Dec 28 2026: min(2, count), because a Shorts-only day draws ONE
            # wide picture on purpose. It was dropped here, and an episode that
            # buys no upright ones would have no picture on the site at all.
            if not result.scene_set.is_fallback and len(result.scene_set) >= min(2, count):
                # Grok-generated images are royalty-free under xAI's
                # terms; we still credit the model in the description
                # so listeners know it's AI-generated imagery.
                pexels_attribution.append(
                    "Imagery generated by Grok Imagine (xAI)."
                )
                _upload_scenes_to_gallery(
                    scene_paths=result.scene_set.paths(),
                    prompts=prompts,
                    aspect=aspect,
                )
                # Pair each scene back with its prompt (grok_NN filename ↔
                # prompt index) for the chapter-aware scene scheduler.
                import re as _re_ctx
                for _sp in result.scene_set.paths():
                    _m = _re_ctx.match(r"grok_(\d+)\.", Path(_sp).name)
                    if _m and 0 <= int(_m.group(1)) < len(prompts):
                        _idx = int(_m.group(1))
                        # Scene i was generated FOR story i: key its
                        # scheduler context on the story headline + brief
                        # so the chapter picker lands the right picture
                        # on the right chapter (chapter titles derive from
                        # the same headlines).
                        _ctx = prompts[_idx]
                        if contexts_override is not None:
                            # Story body (Dec 1 2026): the shot belongs to
                            # one chapter; its context is that title + brief.
                            if _idx < len(contexts_override):
                                _ctx = f"{contexts_override[_idx]} {_ctx}"
                        elif _scene_briefs and _idx < len(_scene_briefs):
                            _story = (_brief_stories[_idx]
                                      if _idx < len(_brief_stories) else "")
                            _ctx = f"{_story} {_scene_briefs[_idx]} {_ctx}"
                        fresh_scene_prompts[Path(_sp)] = _ctx
                return result.scene_set.paths()
        except Exception as exc:  # pragma: no cover — best-effort
            logger.warning("Grok Imagine scene fetch failed: %s", exc)
        return [cover_path]

    def _upload_scenes_to_gallery(
        *, scene_paths: "list[Path]", prompts: "list[str]", aspect: str,
    ) -> None:
        """Post-step: register each generated scene in the gallery R2 bucket.

        Strictly additive — failure here is logged and swallowed so the
        YouTube publish path is never blocked. Skipped silently when
        gallery R2 env vars (``R2_GALLERY_BUCKET`` etc.) are unset.
        Scene filenames follow ``grok_NN.jpeg`` from
        ``fetch_scene_images_grok``; the ``NN`` is the prompt index, so
        we can pair each image back with its source prompt without
        plumbing extra state.

        Always emits a single summary log line (even on 0 uploads) and
        bumps ``gallery_uploaded`` / ``gallery_attempted`` /
        ``gallery_skipped_reason`` so the per-episode metrics file
        shows the gallery outcome at a glance.
        """
        nonlocal gallery_uploaded, gallery_attempted, gallery_skipped_reason
        try:
            from engine.gallery_uploader import (
                ImageMetadata,
                gallery_config_from_env,
                upload_image,
            )
        except Exception as exc:  # pragma: no cover — import-time soft-fail
            gallery_skipped_reason = f"import_error:{type(exc).__name__}"
            logger.warning("Gallery uploader import failed: %s", exc)
            return

        gconfig = gallery_config_from_env()
        if not gconfig.is_configured:
            gallery_skipped_reason = "unconfigured"
            logger.info(
                "Gallery: skipping upload for ep%s (aspect=%s) — "
                "R2 env vars unset (bucket=%r endpoint=%r access=%s secret=%s)",
                episode_num, aspect,
                gconfig.bucket, gconfig.endpoint_url,
                bool(gconfig.access_key), bool(gconfig.secret_key),
            )
            return

        import re as _re
        intended_use = (
            "social" if (aspect.startswith("9:") or aspect == "vertical") else "segment_card"
        )
        episode_id = f"ep{episode_num:03d}"
        episode_date = today.strftime("%Y-%m-%d")
        episode_title = (
            f"Ep {episode_num}: {hook}".strip(": ") if hook else f"Ep {episode_num}"
        )
        from engine.grok_imagine import picture_model
        model_id = picture_model(config, episode_num)

        attempted = 0
        uploaded = 0
        first_failure = ""
        for scene_path in scene_paths:
            attempted += 1
            try:
                image_bytes = Path(scene_path).read_bytes()
            except Exception as exc:  # pragma: no cover — best-effort
                if not first_failure:
                    first_failure = f"read:{type(exc).__name__}:{exc}"
                logger.warning(
                    "Gallery: failed to read %s: %s", scene_path, exc,
                )
                continue

            match = _re.match(r"grok_(\d+)\.", Path(scene_path).name)
            prompt_text = ""
            if match:
                idx = int(match.group(1))
                if 0 <= idx < len(prompts):
                    prompt_text = prompts[idx]

            metadata = ImageMetadata(
                image_id="",  # filled in by upload_image (content hash)
                show_slug=config.slug,
                show_name=config.name,
                episode_id=episode_id,
                episode_title=episode_title,
                episode_date=episode_date,
                prompt=prompt_text,
                model=model_id,
                intended_use=intended_use,
                tags=[config.slug, intended_use, "grok-imagine"],
            )
            result_upload = upload_image(
                image_bytes, metadata, gallery_config=gconfig,
            )
            if result_upload is not None:
                uploaded += 1
            elif not first_failure:
                # upload_image() returns None on any soft failure
                # (R2 error, thumbnail error, missing creds). The
                # specific cause was logged inside the helper; we
                # capture the fact here so the per-episode metrics
                # show a non-empty skipped_reason when uploads silently
                # 0-out (the most operationally hostile failure mode).
                first_failure = "upload_returned_none"

        gallery_attempted += attempted
        gallery_uploaded += uploaded
        if uploaded == 0 and attempted > 0 and not gallery_skipped_reason:
            gallery_skipped_reason = first_failure or "unknown_failure"

        logger.info(
            "Gallery: ep%s aspect=%s attempted=%d uploaded=%d bucket=%s "
            "first_failure=%r",
            episode_num, aspect, attempted, uploaded, gconfig.bucket,
            first_failure or None,
        )

    # ---- Sunday recap: reuse the week's gallery scenes (June 2026) ----
    # A weekly recap re-tells this week's stories, whose imagery already
    # exists in the gallery R2 bucket — regenerating with Grok Imagine
    # would pay twice for pictures of the same stories. When BOTH aspects
    # have ≥2 pooled scenes, skip scene generation entirely; below that,
    # generate as on any other day. Best-effort + gated on
    # youtube.recap_reuse_scenes (visual_reuse returns empty pools when
    # disabled or on any failure).
    recap_pool_used = False
    if is_weekly_recap and video_provider != "grok":
        try:
            from engine.visual_reuse import recap_scene_pool
            _recap_pool = recap_scene_pool(
                config,
                show_slug=config.slug,
                episode_id=f"ep{episode_num:03d}",
                end_date=f"{today:%Y-%m-%d}",
            )
            if (len(_recap_pool.get("long") or []) >= 2
                    and len(_recap_pool.get("short") or []) >= 2):
                long_scene_paths = list(_recap_pool["long"])
                short_scene_paths = list(_recap_pool["short"])
                recap_pool_used = True
                pexels_attribution.append(
                    "Imagery generated by Grok Imagine (xAI)."
                )
                logger.info(
                    "Recap scene reuse: %d long / %d short gallery scenes — "
                    "skipping scene generation.",
                    len(long_scene_paths), len(short_scene_paths),
                )
        except Exception as exc:  # pragma: no cover — best-effort
            logger.warning("Recap scene reuse failed: %s — generating "
                           "scenes as usual", exc)

    # Skip image provider logic if video_provider is enabled (videos replace
    # slides) or the recap pool already supplied both scene sets.
    # How many FRESH 16:9 scenes this episode actually needs. The 9:16 set
    # always gets the full four — those are the Shorts, which every tier
    # publishes. But 16:9 scenes feed exactly three consumers: the
    # long-form slideshow, the long-form thumbnail (+ its Studio variants),
    # and the gallery library. On a shorts-only policy day for a show with
    # no video-podcast feed, the slideshow is never rendered and the
    # thumbnail is only a fallback — so three of the four images are
    # generated, paid for, and never seen. Keep one (thumbnail base +
    # gallery contribution); drop the rest. Shorts thumbnails are
    # unaffected: they come from ``short_scene_paths`` (9:16).
    from engine.video_feed import renders_alone
    _long_form_produced = bool(_policy_publish_long or renders_alone(config))
    # Sep 2026: one fresh 16:9 scene per STORY (scene briefs), capped by
    # youtube.scenes_per_episode — was a fixed 4 generic images.
    _scene_cap = int(getattr(yt, "scenes_per_episode", 8) or 8)
    _fresh_long_scene_count = (
        max(4, min(_scene_cap, len(_scene_briefs) or _scene_cap))
        if _long_form_produced else 1
    )
    # ---- Real photographs (Dec 28 2026, engine/real_photos.py) ----
    # A story that names something a camera has seen shows that photograph
    # between its drawn pictures. Chosen first, so that nothing is drawn for a
    # cut a photograph takes; put into the schedule once there is one.
    _photo_windows: list = []
    _photo_own: dict = {}
    _long_photos = None
    # ---- Story body (Dec 1 2026, engine/story_body.py) ----
    # In the story arm the 16:9 set is a picture per ~15 s of each
    # story's airtime, each written from the words it is shown over, and the
    # long-form shows each story only its own. Off / control / any
    # shortfall keeps everything above exactly as it was.
    _story_body = None
    _sb_chapters = None
    _sb_words: "list[dict] | None" = None       # the narration, on the video's clock
    if (_long_form_produced and _policy_publish_long
            and image_provider == "grok" and video_provider != "grok"
            and not recap_pool_used):
        try:
            from engine import story_body as _sb
            from engine.audio import get_audio_duration as _sb_dur
            if chapters_path is not None and Path(chapters_path).exists():
                _sb_chapters = json.loads(
                    Path(chapters_path).read_text(encoding="utf-8"))
            _sb_story = dict(audio_duration_s=float(_sb_dur(str(final_mp3)) or 0.0),
                             headlines=list(_scene_contexts or []),
                             digest_text=digest_text or "")
            if bool(getattr(yt, "real_photos", False)) and _sb_chapters:
                from engine.real_photos import for_windows
                _photo_windows = _sb.story_windows(_sb_chapters, **_sb_story)
                _photo_own, _long_photos = for_windows(
                    config, _photo_windows, episode_num=episode_num, folder=work_dir)
            if transcript_path is not None and getattr(yt, "long_form_sentence_cuts", True):
                from engine.visual_reuse import _shift_words, load_transcript_words
                _sb_words = _shift_words(
                    load_transcript_words(_caption_tx(transcript_path)),
                    float(getattr(config.audio, "voice_intro_delay", 0.0) or 0.0))
            if _sb.mode(config) != "off":
                _story_body = _sb.plan(
                    config, episode_num=episode_num, chapters=_sb_chapters,
                    hook=hook or "", words=_sb_words, tracker=tracker, **_sb_story,
                    photographed={i: len(p) for i, p in _photo_own.items()})
                result.update(_story_body.as_metric())
                if _story_body.active:
                    _fresh_long_scene_count = len(_story_body.briefs)
        except Exception as exc:  # noqa: BLE001 — never block a publish
            logger.warning("Story body skipped: %s", exc)
            _story_body = None
    # Oct 2 2026: the 9:16 set follows its consumers — this channel's
    # Shorts (the plan's count, 0 on a dead-Shorts probe day), a dub
    # channel's Shorts, or the multi-platform cuts. None of them = 0
    # scenes, not a fixed five that nothing renders.
    from engine.youtube_policy import portrait_scene_count
    _fresh_short_scene_count = portrait_scene_count(
        yt, shorts_planned=_policy_shorts_count,
        shorts_probe=bool(_yt_plan.get("shorts_probe")))
    if _yt_plan.get("shorts_probe") and _fresh_short_scene_count:
        result["short_scenes_probe_capped"] = _fresh_short_scene_count
    _portrait_consumers = _fresh_short_scene_count > 0
    if not _portrait_consumers:
        result["short_scenes_skipped_no_consumer"] = True
        logger.info(
            "%s: no Short planned today and no dub channel — skipping the "
            "fresh 9:16 scene set.", config.slug,
        )
    # Dec 28 2026 (Patrick, on the xAI bill): a Short that few people watch
    # buys no pictures of its own. It is shown in upright windows of the long
    # video's picture of the same story, cut below once that one exists.
    from engine import short_from_long as _sfl
    _shorts_from_long = (_portrait_consumers and _sfl.enabled(config)
                         and image_provider == "grok" and video_provider != "grok"
                         and not recap_pool_used)
    _short_windows: list = []
    if _shorts_from_long:
        _fresh_short_scene_count = 0
        result.pop("short_scenes_probe_capped", None)      # none was asked for

    # ---- The hook Short's storyboard (Dec 28 2026, engine/short_storyboard) ----
    # Its pictures are written from its own narration, one per beat, instead
    # of one per story of the day (a spacewalk Short cut to Mars and Webb).
    # Planned here because the pictures are made next; the Shorts loop below
    # reads the same source, so the cuts land on the same words. No Short of
    # this channel today still plans it: the dub hook Shorts reuse the set.
    _hook_board = None
    _hook_source: "tuple | None" = None
    _hook_source_notes: dict = {
        k: result[k] for k in ("long_form_map_cut_s",) if k in result}
    if (_portrait_consumers and image_provider in ("grok", "hybrid")
            and video_provider != "grok" and not recap_pool_used
            and transcript_path is not None):
        try:
            _hook_board, _hook_source = _plan_hook_board(
                config, early_plan=_early_shorts_plan, hook=hook or "",
                digest_text=digest_text or "", headlines=_scene_contexts,
                source=lambda words, offset: _short_source(
                    yt, 0, "hook_open", final_mp3, transcript_path, words,
                    work_dir, offset, _hook_source_notes,
                    episode_source=_episode_source, slug=config.slug,
                    episode_num=episode_num),
                transcript_path=transcript_path, caption_tx=_caption_tx,
                tracker=tracker)
        except Exception as exc:  # noqa: BLE001 — the Short keeps the old set
            logger.warning("Hook Short storyboard skipped: %s", exc)
            _hook_board = None
        if _hook_board is not None:
            _fresh_short_scene_count = len(_hook_board.scenes)
            result["shorts_storyboard_beats"] = len(_hook_board.beats)
            result.pop("short_scenes_probe_capped", None)  # not capped today
    _short_brief_kwargs = (
        dict(briefs_override=_hook_board.briefs(),
             contexts_override=_hook_board.contexts, max_workers=4)
        if _hook_board is not None and _hook_board.scenes else {})

    if video_provider != "grok" and not recap_pool_used:
        if image_provider == "grok":
            if not _long_form_produced:
                logger.info(
                    "%s: no long-form video today (policy tier skip, no video "
                    "podcast) — generating %d fresh 16:9 scene(s) instead of 4.",
                    config.slug, _fresh_long_scene_count,
                )
            if _story_body is not None and _story_body.active:
                long_scene_paths = _run_grok_path(
                    aspect="16:9", label_suffix="",
                    count=_fresh_long_scene_count,
                    briefs_override=list(_story_body.briefs),
                    contexts_override=list(_story_body.contexts),
                    max_workers=4,
                )
            else:
                long_scene_paths = _run_grok_path(
                    aspect="16:9", label_suffix="",
                    count=_fresh_long_scene_count,
                )
            if _shorts_from_long:
                _short_windows = _sfl.cut_windows(_sfl.own_story(
                    [p for p in long_scene_paths if Path(p) != Path(cover_path)],
                    # What was said over each picture, or the story it was
                    # drawn for: the hook's is the first either way.
                    (_story_body.spoken if _story_body is not None and _story_body.active
                     else _brief_stories),
                    " ".join(_hook_board.contexts) if _hook_board is not None else "",
                    whole_episode=bool(getattr(config, "narrative_mode", False)),
                ), work_dir / "short_windows")
                if _short_windows:
                    short_scene_paths = [w.path for w in _short_windows]
                    for _win in _short_windows:
                        fresh_scene_prompts[_win.path] = fresh_scene_prompts.get(
                            _win.source, "")
                    result["shorts_long_pictures"] = len(
                        {w.source for w in _short_windows})
            elif _portrait_consumers:
                short_scene_paths = _run_grok_path(
                    aspect="9:16", label_suffix="_short",
                    count=_fresh_short_scene_count, **_short_brief_kwargs)
        elif image_provider == "hybrid":
            _run_pexels_path(into_long=True, into_short=False)
            if _portrait_consumers:
                short_scene_paths = _run_grok_path(
                    aspect="9:16", label_suffix="_short",
                    count=_fresh_short_scene_count, **_short_brief_kwargs)
        else:  # pexels (default)
            _run_pexels_path(into_long=True, into_short=True)

    # ---- Fresh-scene bookkeeping + degraded gallery fallback (June 2026) ----
    # "Fresh" = generated for THIS episode (recap-pool scenes are recycled,
    # so they don't count). When generation degraded (<2 usable scenes —
    # previously a straight fall-back to the static cover), pull the show's
    # historical gallery scenes first and only degrade to the cover when
    # the gallery is also empty (e.g. Pexels-only shows have no gallery).
    if recap_pool_used:
        fresh_long_scenes: "list[Path]" = []
        fresh_short_scenes: "list[Path]" = []
    else:
        # Oct 31 2026: a Shorts-only day pays for ONE 16:9 scene on purpose
        # (thumbnail base + gallery); it used to be thrown away for being
        # fewer than two.
        fresh_long_scenes = (
            [Path(p) for p in long_scene_paths if Path(p) != Path(cover_path)]
            if len(long_scene_paths) >= (2 if _long_form_produced else 1) else []
        )
        fresh_short_scenes = (
            [Path(p) for p in short_scene_paths if Path(p) != Path(cover_path)]
            if len(short_scene_paths) >= 2 else []
        )
    visual_fallback = ""
    scene_library_count = 0
    if not recap_pool_used and video_provider != "grok":
        try:
            from engine.visual_reuse import fallback_scene_pool
            # A deliberately single 16:9 scene (no long-form today) is not a
            # degraded set either (Oct 31 2026: FPD and Planetterrian logged
            # "degraded" on every Shorts-only day).
            if len(long_scene_paths) < (2 if _long_form_produced else 1):
                _fb_long = fallback_scene_pool(
                    config, show_slug=config.slug,
                    episode_id=f"ep{episode_num:03d}",
                    aspect="16:9", context_text=hook or "",
                )
                if len(_fb_long) >= 2:
                    long_scene_paths = list(_fb_long)
                    scene_library_count += len(_fb_long)
                    visual_fallback = "library"
                elif image_provider in ("grok", "hybrid"):
                    visual_fallback = "cover"
            # A deliberately empty 9:16 set is not a degraded one.
            if len(short_scene_paths) < 2 and _portrait_consumers:
                _fb_short = fallback_scene_pool(
                    config, show_slug=config.slug,
                    episode_id=f"ep{episode_num:03d}",
                    aspect="9:16", context_text=hook or "",
                )
                if len(_fb_short) >= 2:
                    short_scene_paths = list(_fb_short)
                    scene_library_count += len(_fb_short)
                    visual_fallback = visual_fallback or "library"
                elif image_provider in ("grok", "hybrid"):
                    visual_fallback = visual_fallback or "cover"
        except Exception as exc:  # pragma: no cover — best-effort
            logger.warning("Gallery fallback pool failed: %s", exc)
        if visual_fallback:
            result["visual_fallback"] = visual_fallback
            logger.warning(
                "Scene generation degraded for %s ep%s — fell back to the "
                "%s.", config.slug, episode_num,
                "gallery library" if visual_fallback == "library"
                else "static cover",
            )

    # ---- Episode share card from its own scene (Oct 18 2026) ----
    # The link preview a blog post carries (engine/share_cards.py). The audio
    # half already recorded a card drawn on the show's art; a scene card goes
    # to a NEW key and replaces the record, and the blog rewrite below (or the
    # finalize regen) points the post at it. Best-effort: never blocks video.
    if not recap_pool_used and not getattr(args, "test", False):
        _share_scene = next((Path(p) for p in long_scene_paths
                             if Path(p) != Path(cover_path) and Path(p).is_file()), None)
        if _share_scene is not None:
            try:
                from engine.share_cards import episode_card_for as _episode_card_for
                if _episode_card_for(config, episode_num=episode_num, hook=hook,
                                     date_str=today.isoformat(), scene_path=_share_scene,
                                     out_dir=work_dir):
                    result["share_card"] = "scene"
            except Exception:  # noqa: BLE001
                logger.warning("Episode share card (scene) failed (non-fatal)", exc_info=True)

    # ---- Long-form thumbnail from a fresh scene + A/B variants ----
    # The static cover made every episode's thumbnail identical; a fresh
    # 16:9 scene gives each upload a distinct, episode-specific preview.
    # The cover-based render above stays as the fallback when this fails.
    result["thumbnail_base"] = "cover"
    if getattr(yt, "long_form_thumbnail_from_scene", True) and fresh_long_scenes:
        try:
            _scene_thumb_out = work_dir / f"{base_name}_thumb.jpg"
            _t_path, _t_font = generate_episode_thumbnail(
                fresh_long_scenes[0],
                episode_num=episode_num,
                date_str=today_str,
                output_path=_scene_thumb_out,
                hook=hook,
                show_name=show_label,
                punch_text=yt_punch_text,
            )
            thumbnail_path = _scene_thumb_out
            result["thumbnail_base"] = "scene"
            if _t_font is not None:
                result["thumbnail_autofit_font_size"] = int(_t_font)
        except Exception as exc:  # pragma: no cover — best-effort
            logger.warning(
                "Scene-based thumbnail failed: %s — keeping the cover-based "
                "thumbnail.", exc,
            )
    # ---- Thumbnail v2 A/B (Nov 29 2026, engine/thumbnail_v2.py) ----
    # Half the episodes (a hash of show and episode) get the redesigned
    # thumbnail over a picture drawn for the headline; the rest keep the
    # render above. Any failure keeps it and records v1.
    result["thumbnail_design"] = "v1"
    try:
        from engine import thumbnail_v2 as _thumb_v2
        if (not getattr(args, "test", False)
                and _thumb_v2.design_for(config, episode_num) == "v2"):
            _v2_base, _v2_side = None, None
            _v2_img, _v2_cost = _thumb_v2.generate_headline_image(
                work_dir, episode_num,
                title=(yt_title or hook or ""), hook=hook or "",
                descriptor=str(getattr(
                    yt, "grok_image_descriptor", "") or ""),
            )
            if _v2_cost:
                # Rolled into the episode's image spend at the end of the
                # stage (result["grok_image_cost_usd"]).
                grok_image_cost += _v2_cost
                grok_images_generated += 1
            if _v2_img is not None:
                _v2_base, _v2_side = _v2_img, "left"
                result["thumbnail_base"] = "headline"
            elif fresh_long_scenes:
                _v2_base = Path(fresh_long_scenes[0])
            else:
                _v2_base = Path(cover_path)
            _v2_subject, _v2_payoff = _thumb_v2.thumbnail_lines(
                yt_subject_text, yt_punch_text or "")
            if not (_v2_subject or _v2_payoff):
                raise ValueError("no subject or punch text to draw")
            _v2_out = _thumb_v2.render(
                _v2_base, work_dir / f"{base_name}_thumb_v2.jpg",
                subject=_v2_subject, payoff=_v2_payoff,
                show_name=config.name,
                color=_thumb_v2.show_color(config.slug),
                side=_v2_side,
            )
            thumbnail_path = _v2_out
            result["thumbnail_design"] = "v2"
            if _v2_subject:
                result["thumbnail_subject_text"] = _v2_subject
    except Exception as exc:  # noqa: BLE001 — today's thumbnail ships
        logger.warning("Thumbnail v2 failed (%s) — shipping v1", exc)
        result["thumbnail_design"] = "v1"
    # Extra thumbnail composites from OTHER scenes (same hook/autofit) for
    # the operator's Studio "Test & Compare" A/B. Uploaded to the gallery
    # R2 bucket (tiny files; clean no-op when unconfigured) so their URLs
    # survive past the ephemeral work dir.
    _n_thumb_variants = int(getattr(yt, "thumbnail_variants", 2) or 0)
    if (result["thumbnail_base"] == "scene" and _n_thumb_variants > 0
            and result.get("thumbnail_design") != "v2"
            and len(fresh_long_scenes) > 1):
        try:
            from engine.publisher import generate_thumbnail_variants
            _variant_paths = generate_thumbnail_variants(
                fresh_long_scenes[1:],
                episode_num=episode_num,
                date_str=today_str,
                output_dir=work_dir,
                base_name=base_name,
                hook=hook,
                show_name=show_label,
                count=_n_thumb_variants,
                punch_text=yt_punch_text,
            )
            _variant_urls: "list[str]" = []
            if _variant_paths:
                from engine.gallery_uploader import (
                    ImageMetadata as _VariantMeta,
                    gallery_config_from_env as _variant_gconfig,
                    upload_image as _variant_upload,
                )
                _vg = _variant_gconfig()
                if _vg.is_configured:
                    for _vp in _variant_paths:
                        _vres = _variant_upload(
                            Path(_vp).read_bytes(),
                            _VariantMeta(
                                image_id="",
                                show_slug=config.slug,
                                show_name=config.name,
                                episode_id=f"ep{episode_num:03d}",
                                episode_title=(
                                    f"Ep {episode_num}: {hook}".strip(": ")
                                    if hook else f"Ep {episode_num}"
                                ),
                                episode_date=today.strftime("%Y-%m-%d"),
                                intended_use="thumbnail_variant",
                                tags=[config.slug, "thumbnail_variant"],
                            ),
                            gallery_config=_vg,
                        )
                        if _vres is not None:
                            _variant_urls.append(_vres.original_url)
            if _variant_urls:
                result["thumbnail_variant_urls"] = _variant_urls
        except Exception as exc:  # pragma: no cover — best-effort
            logger.warning("Thumbnail variants skipped: %s", exc)

    # Shorts thumbnail: vertical crop from cover or first vertical scene.
    shorts_thumb_base = cover_path
    if getattr(yt, "shorts_thumbnail_from_scene", True) and len(short_scene_paths) >= 1:
        shorts_thumb_base = short_scene_paths[0]
    try:
        generate_shorts_thumbnail(
            shorts_thumb_base,
            episode_num=episode_num,
            date_str=today_str,
            output_path=short_thumbnail_path,
            hook=hook,
            show_name=show_label,
            punch_text=yt_punch_text,
        )
    except Exception as exc:  # pragma: no cover
        logger.warning("Shorts thumbnail generation failed: %s", exc)
        short_thumbnail_path = thumbnail_path  # fallback to long-form thumb

    from engine.audio import get_audio_duration as _audio_dur
    try:
        _ep_duration = _audio_dur(str(final_mp3)) or 0.0
    except Exception:
        _ep_duration = 0.0

    # ---- Long-form visual plan (June 2026 — engine/visual_reuse) ----
    # Chapter-aligned scene schedule + gallery blending + evergreen b-roll.
    # Best-effort: the planner never raises, and a legacy-shaped plan
    # (scene_schedule=None) keeps build_long_form_video byte-for-byte on
    # today's uniform path. Skipped entirely under the Grok Video path
    # (videos replace slides).
    _visual_plan: dict = {
        "scene_schedule": None, "broll_clips": None, "scene_paths": None,
        "fresh_count": len(fresh_long_scenes), "library_count": 0,
        "mode": "uniform" if len(long_scene_paths) >= 2 else "cover",
    }
    if _policy_publish_long and video_provider != "grok":
        try:
            from engine.visual_reuse import long_form_visual_plan
            # Sep 22 2026: the long-form scene cuts snap to sentence ends
            # like the Shorts cuts do. The Whisper words sit on the
            # voice-only timeline; the planner shifts them by the music
            # intro delay. [] (no word data / any failure) = equal split.
            _long_words: "list[dict]" = []
            if transcript_path is not None and getattr(
                config.youtube, "long_form_sentence_cuts", True
            ):
                try:
                    from engine.visual_reuse import load_transcript_words
                    _long_words = load_transcript_words(transcript_path)
                except Exception as exc:  # pragma: no cover — best-effort
                    logger.debug("Long-form transcript word load skipped: %s", exc)
            _visual_plan = long_form_visual_plan(
                config,
                show_slug=config.slug,
                episode_id=f"ep{episode_num:03d}",
                hook=hook or "",
                # On recap days the pooled week scenes take the fresh slot
                # (they ARE the episode's imagery) and re-blending is off —
                # the pool already came from the library.
                fresh_scenes=(
                    long_scene_paths if recap_pool_used else fresh_long_scenes
                ),
                chapters_path=chapters_path if chapters_path.exists() else None,
                audio_duration_s=_ep_duration,
                digests_dir=digests_dir,
                fresh_scene_context=fresh_scene_prompts,
                blend_library=False if recap_pool_used else None,
                transcript_words=_long_words or None,
                transcript_offset_s=float(
                    getattr(config.audio, "voice_intro_delay", 0.0) or 0.0
                ),
            )
            scene_library_count += int(_visual_plan.get("library_count") or 0)
        except Exception as exc:  # pragma: no cover — never block a publish
            logger.warning("Long-form visual plan failed: %s — legacy "
                           "visuals", exc)

    # ---- Story body schedule (Dec 1 2026, engine/story_body.py) ----
    # Each story shows only its own shots; the plan replaces the chapter
    # planner's only when enough stories got pictures: two, or the one story
    # of a narrative show. Anything less ships the chapter plan and records
    # the fallback.
    _story_labels = None
    if _story_body is not None and _story_body.active:
        try:
            from engine import story_body as _sb
            _sb_shots = _sb.shot_owner_map(fresh_long_scenes, _story_body.owners)
            _sb_fresh = {Path(p) for p in fresh_long_scenes}
            _sb_filler = [Path(p) for p in (_visual_plan.get("scene_paths") or [])
                          if Path(p) not in _sb_fresh]
            _sb_sched = (_sb.plan_story_schedule(
                _story_body.windows, _sb_shots, _sb_filler, _ep_duration,
                transcript_words=_sb_words, closer=_sb.close_up)
                if len(_sb_shots) >= _sb.least_stories(config) else [])
            if len(_sb_sched) >= 2:
                _visual_plan["scene_schedule"] = _sb_sched
                _visual_plan["mode"] = "story_schedule"
                _story_labels = _sb.story_labels(_story_body.windows) or None
                result["long_form_story_slots"] = len(_sb_sched)
                result["long_form_story_labels"] = len(_story_labels or [])
            else:
                result["long_form_story_body"] = _sb.VARIANT_FALLBACK
                result["long_form_story_body_reason"] = (
                    f"{len(_sb_shots)} stories got pictures")
        except Exception as exc:  # noqa: BLE001 — never block a publish
            logger.warning("Story body schedule skipped: %s", exc)
            result["long_form_story_body"] = "story_body_fallback"
            result["long_form_story_body_reason"] = f"schedule raised: {exc}"

    # ---- The pictures the show already has (Dec 29 2026, engine/story_library) ----
    # A day that draws four pictures (the story body is off, or it is one of its
    # test's other days): every cut shows one of them, or an older one whose
    # words are said over it. Nothing is bought, and anything missing leaves the
    # chapter plan above.
    from engine import story_library
    if (_policy_publish_long and image_provider == "grok" and video_provider != "grok"
            and not recap_pool_used and story_library.enabled(config, _story_body)):
        _library_body = story_library.plan(
            config, episode_num=episode_num, chapters=_sb_chapters,
            audio_duration_s=_ep_duration, headlines=_scene_contexts,
            digest_text=digest_text or "", words=_sb_words, folder=work_dir,
            own=story_library.own_pictures(
                fresh_long_scenes, _brief_stories, _scene_briefs))
        result.update(_library_body.as_metric(result.get("long_form_story_body", "")))
        if _library_body:
            scene_library_count += (len(_library_body.older)
                                    - int(_visual_plan.get("library_count") or 0))
            _visual_plan.update(scene_schedule=_library_body.schedule,
                                mode="story_library")
            _story_labels = _library_body.labels or None

    # ---- The real photographs chosen above, on the schedule's own cuts ----
    # Labelled while they are on screen. The video's first picture is never one.
    if _long_photos is not None:
        try:
            from engine.real_photos import weave
            if _visual_plan.get("scene_schedule"):
                _visual_plan["scene_schedule"] = weave(
                    _visual_plan["scene_schedule"], _photo_windows, _photo_own)
            _long_photos = _long_photos.only(
                p for p, _s in _visual_plan.get("scene_schedule") or [])
            result["real_photos_long"] = _long_photos.ids()
        except Exception as exc:  # noqa: BLE001 — the drawn pictures stay
            logger.warning("Real photographs skipped: %s", exc)
            _long_photos = None

    # The share of the long-form's cuts that show a frame it has already shown,
    # about 0.65 until Dec 28 2026 (register picture-for-every-cut-2026-12-28).
    _cut_pictures = [str(p) for p, _s in (_visual_plan or {}).get("scene_schedule") or []]
    if len(_cut_pictures) >= 2:
        result["long_form_repeat_share"] = round(
            1 - len(set(_cut_pictures)) / len(_cut_pictures), 3)

    # The dubs' long videos show the same pictures at the same moments.
    if not getattr(args, "test", False):
        from engine import dub_long
        dub_long.record(config, episode_num,
                        (_visual_plan or {}).get("scene_schedule"),
                        photos=_long_photos, date=today.isoformat())

    # ---- Long-form motion opening (Dec 1 2026, engine/long_form_motion.py) ----
    # Proposal 6 of the Nov 29 video review: the first seconds of the EN
    # long-form animate its own first scene. Off unless
    # youtube.long_form_motion_open is "ab" or "on"; any shortfall ships the
    # still and records the arm that actually shipped.
    _long_motion = None
    # Dec 22 2026: only for a long-form YouTube will show. A held show
    # (youtube.long_form_hold_until) still renders for its video podcast, and
    # a clip there is paid for and read by neither arm.
    if _policy_publish_long:
        try:
            from engine import long_form_motion as _lfm
            if _lfm.mode(config) != "off" and not getattr(args, "test", False):
                _lfm_src = _lfm.first_scene(_visual_plan, fresh_long_scenes)
                _lfm_brief = (str(fresh_scene_prompts.get(Path(_lfm_src), "")
                                  or "") if _lfm_src is not None else "")
                _long_motion = _lfm.plan(
                    config, work_dir=work_dir, episode_num=episode_num,
                    source_image=_lfm_src, scene_brief=_lfm_brief,
                    hook=hook or "",
                    pipeline_budget_left_s=_pipeline_budget_remaining(),
                )
                result.update(_long_motion.as_metric())
        except Exception as exc:  # noqa: BLE001 — never block a publish
            logger.warning("Long-form motion opening skipped: %s", exc)
            _long_motion = None

    # ---- Hybrid short video clips (Phase 4) — motion to complement stills ----
    # Best-effort, gated on youtube.video_clips_enabled (pilot: Tesla + SpaceX).
    # Falls back silently to the all-stills slideshow. Touches only visuals.
    long_clip_paths: list = []
    if _policy_publish_long and getattr(
        config.youtube, "video_clips_enabled", False
    ):
        try:
            from engine.grok_video_clips import generate_short_clips

            clip_set = generate_short_clips(
                work_dir=work_dir,
                episode_num=episode_num,
                contexts=_scene_contexts if "_scene_contexts" in locals() else [],
                hook=hook or "",
                show_config=config,
                count=int(getattr(config.youtube, "video_clips_count", 3) or 3),
                seconds=int(getattr(config.youtube, "video_clip_seconds", 5) or 5),
                resolution=getattr(config.youtube, "video_clips_resolution", "720p"),
                aspect="16:9",
            )
            long_clip_paths = list(clip_set.paths)
            result["video_clips_generated"] = len(long_clip_paths)
            result["video_clips_cost_usd"] = clip_set.total_cost_usd
            if clip_set.failures:
                result["video_clips_failures"] = clip_set.failures
        except Exception as exc:  # noqa: BLE001 — never block a publish
            logger.warning("Hybrid video-clip generation skipped: %s", exc)

    # ---- Long-form ----
    # NOTE: the long-form thumbnail above is still generated when the policy
    # skips long-form — the Shorts end-card and per-Short thumbnail fallback
    # reuse it (the Short itself is built independently from the audio +
    # 9:16 scenes, so nothing else from this branch is needed).
    long_url = ""
    # The video-podcast episode is a by-product of the long-form render.
    # That render used to be gated on the adaptive YouTube policy alone, so
    # a shorts-only tier meant no video episode — the feed quietly stopped
    # growing while the audio feed kept publishing daily, which is the state
    # Apple de-ranks. Render whenever EITHER product wants the MP4; upload
    # to YouTube only when the policy says so. A policy-skipped day now
    # costs render time and no API spend (the visual plan is already built).
    _render_long = _policy_publish_long or renders_alone(config)
    if _render_long and not _policy_publish_long:
        logger.info(
            "%s: YouTube policy skipped long-form today; rendering anyway "
            "for the video podcast feed (no YouTube upload).", config.slug)
        result["video_podcast_render_only"] = True
    # Budget the long-form render against the time LEFT, holding back the
    # commit/finalize reserve — the same guard the Grok Video clips path has
    # carried since June 2026, and for the same reason: a SIGALRM inside the
    # render skips the episode's git commit, because the workflow's commit
    # step requires `steps.pipeline.outcome == 'success'`. That guard was
    # watching the wrong door. The clips path is disabled network-wide
    # (`video_clips_enabled: false` everywhere), while THIS render is the
    # 27-minute stage on every episode — Tesla Ep602 (2026-09-11) reached it
    # 2,186 s into a 3,000 s budget after a 17-minute script stage, rendered
    # for 13 minutes, died on the alarm, and was orphaned: the MP3 was
    # already on R2 and in no feed, with nothing committed to git.
    # Skipping the long-form costs the video episode and the YouTube long
    # (Shorts still publish — they render from the audio independently); the
    # alternative costs the whole day. Tune with the env var, never by
    # raising PIPELINE_TIMEOUT_SECONDS past the job's timeout-minutes
    # (tests/test_pipeline_safety.py::TestTimeoutEnvelope pins that order).
    if _render_long:
        _long_render_budget = (
            _pipeline_budget_remaining() - _PIPELINE_COMMIT_RESERVE_S
        )
        from engine.video import estimate_long_form_render_seconds
        _long_render_need = estimate_long_form_render_seconds(
            _ep_duration,
            floor_seconds=_LONG_FORM_RENDER_BUDGET_S,
            seconds_per_audio_second=_LONG_FORM_RENDER_PER_AUDIO_S,
        )
        result["long_form_render_need_s"] = round(_long_render_need, 1)
        if _long_render_budget < _long_render_need:
            logger.warning(
                "::warning::%s: skipping the long-form render — %.0fs left "
                "after the %ds commit reserve, under the %.0fs a render of "
                "%.0fs of audio needs. Shorts and the audio episode still "
                "publish.",
                config.slug, _long_render_budget, _PIPELINE_COMMIT_RESERVE_S,
                _long_render_need, _ep_duration,
            )
            _render_long = False
            _policy_publish_long = False
            result["long_form_skipped_budget"] = True
            result["long_form_render_budget_s"] = round(_long_render_budget, 1)
    if _render_long:
        # ---- Site-showcase outro card (Aug 2026, operator-directed) ----
        # Composited from committed nerranetwork.com screenshots; the QR
        # link is funnel-tagged (PLACEMENT_OUTRO) so scans are separable
        # in GA4. Best-effort: None ships the legacy ending.
        _outro_card_path = None
        if bool(getattr(config.youtube, "outro_card_enabled", True)):
            try:
                from engine import funnel as _funnel
                from engine.promo_card import generate_outro_card

                _outro_dest = _funnel.destination_for(config, channel="en")
                _outro_link = (
                    _funnel.episode_link(
                        _outro_dest, config.slug, episode_num,
                        channel="en", kind="long",
                        placement=_funnel.PLACEMENT_OUTRO,
                    ) if _outro_dest else ""
                )
                _outro_card_path = generate_outro_card(
                    work_dir / f"{base_name}_outro_card.png",
                    show_slug=config.slug,
                    show_name=config.name,
                    channel="en",
                    link_url=_outro_link,
                )
            except Exception as exc:  # noqa: BLE001 — never block a render
                logger.warning("Outro card generation failed: %s", exc)
                _outro_card_path = None
        result["outro_card"] = bool(_outro_card_path)
        # ---- Fact cards (Sep 9 2026, engine/fact_cards.py) ----
        # Spoken figures as timed on-screen cards from the Whisper word
        # transcript. Render-only, best-effort: None ships the legacy
        # render. Experiment long-form-fact-cards (per-show YAML flag).
        _fact_cards = None
        if bool(getattr(config.youtube, "fact_cards_enabled", False)):
            try:
                from engine.fact_cards import fact_cards_for_episode
                # A card's label is caption text: "quarterly SNEC filings"
                # stood on a Tesla card whose caption said SEC.
                _cards_tx = _caption_tx(transcript_path)
                _fact_cards = fact_cards_for_episode(
                    _cards_tx,
                    chapters_path if chapters_path.exists() else None,
                )
                from engine import fact_labels
                if _fact_cards and fact_labels.mode(config) == "model":
                    from engine.visual_reuse import load_transcript_words
                    _fact_cards, _fl_stats = fact_labels.label_cards(
                        _fact_cards, load_transcript_words(_cards_tx),
                        show_name=config.name, tracker=tracker)
                    result["fact_card_labels_model"] = _fl_stats["model_labels"]
                    result["fact_card_labels_dropped"] = _fl_stats["dropped"]
            except Exception as exc:  # noqa: BLE001 — never block a render
                logger.warning("Fact cards skipped: %s", exc)
                _fact_cards = None
            result["fact_cards_rendered"] = len(_fact_cards or [])
        # ---- "Coming up" card + subscribe pill (Nov 8 2026) ----
        # engine/long_form_cards.py: the spoken map's stories on screen
        # while the map is spoken, and the subscribe ask at 45 s and the
        # midpoint. Render-only, best-effort; off (or any failure) ships the
        # render as before. Experiment long-form-rundown-subscribe-2026-11-08.
        _lf_overlays = _long_form_overlays(
            config, transcript_path=transcript_path,
            episode_s=_ep_duration,
            result=result)
        if _story_labels:
            _lf_overlays = dict(_lf_overlays or {})
            _lf_overlays["story_labels"] = list(_story_labels)
        try:
            _long_render_started = time.monotonic()
            build_long_form_video(
                final_mp3, cover_path, long_video_path,
                outro_card_path=_outro_card_path,
                outro_card_duration=float(getattr(
                    config.youtube, "outro_card_duration_seconds", 6.0
                ) or 6.0),
                scene_paths=(
                    _visual_plan.get("scene_paths")
                    or (long_scene_paths if len(long_scene_paths) >= 2 else None)
                ),
                clip_paths=long_clip_paths or None,
                # Long-form captions come from the REAL caption track
                # uploaded after the upload below, not from burned-in
                # pixels. Doing both put two sets of captions on screen the
                # moment a viewer pressed CC — the pipeline has always
                # uploaded a track AND baked one in. The track is strictly
                # better on this surface: it toggles, it auto-translates,
                # the player positions it, YouTube indexes it for search,
                # and it does not permanently cover the Grok scene imagery
                # the episode paid for. Apple's video podcast player also
                # expects sidecar captions rather than baked ones.
                #
                # Shorts KEEP their burn-in — watched muted, in-feed, with
                # no caption UI to fall back on.
                #
                # Per-show escape hatch for a surface that will not render
                # a track: youtube.long_form_burn_in_captions: true.
                # When burn-in is on, the per-word ASS (B1) wins over the
                # segment-level SRT — same preference order as Shorts.
                subtitles_path=(
                    (long_ass_path or srt_path)
                    if getattr(config.youtube, "long_form_burn_in_captions", False)
                    else None
                ),
                # Opening hook title (B4): the video's first ~4 s show
                # the hook the cold-open audio speaks.
                hook=hook or None,
                show_name=config.name,
                scene_schedule=_visual_plan.get("scene_schedule"),
                broll_clips=_visual_plan.get("broll_clips"),
                # Writes a chapter track into the MP4 container. The
                # same chapters already reach the YouTube description
                # and both RSS feeds; the container is what Apple's
                # video player and any offline copy can use.
                chapters_path=(chapters_path if chapters_path
                               and chapters_path.exists() else None),
                fact_cards=_fact_cards,
                overlays=_lf_overlays,
                picture_labels=_long_photos.labels() if _long_photos else None,
                opening_clip=(_long_motion.clip_path
                              if _long_motion is not None else None),
                opening_clip_seconds=(_long_motion.seconds
                                      if _long_motion is not None else 0.0),
            )
            # What the render actually cost. The budget guard above defaults
            # to a floor rather than a measurement because this number has
            # never been recorded — only the whole YouTube stage was.
            result["long_form_render_duration_s"] = round(
                time.monotonic() - _long_render_started, 1
            )
            logger.info(
                "Long-form render took %.0fs (%.0fs of pipeline budget left)",
                result["long_form_render_duration_s"],
                _pipeline_budget_remaining(),
            )
            # ---- Full episode on X (Oct 17 2026) ----
            # Host the long-form MP4 (and its SRT) now, before the cleanup
            # below deletes it; the X step queues it as a reply under the
            # show's post. X takes up to 20 minutes on a default account.
            if (getattr(config.publishing, "x_long_form", False)
                    and getattr(config.publishing, "x_post_format", "") == "clip"):
                from engine import x_queue as _xq
                if 0 < _ep_duration <= _xq.LONG_FORM_MAX_SECONDS:
                    _x_long_url = _xq.host_file(long_video_path, config.slug)
                    if _x_long_url:
                        result["x_long_url"] = _x_long_url
                        if srt_path and srt_path.exists():
                            result["x_long_subtitles_url"] = _xq.host_file(srt_path, config.slug)
                else:
                    result["x_long_skipped"] = "too_long"
            # ---- Video podcast (July 2026 pilot) ----
            # Host the rendered MP4 on R2 so it can also ship as an Apple
            # video-podcast episode. Done here, immediately after the
            # render, so a YouTube upload failure below doesn't cost the
            # video episode — they are independent products built from the
            # same asset. Soft-fail by contract (see upload_episode_video).
            if config.video_podcast.enabled:
                from engine.video_feed import upload_episode_video
                _video_track = upload_episode_video(long_video_path, config)
                if _video_track:
                    _video_track["duration_sec"] = _ep_duration
                    # Nov 24 2026: a video rendered without the map is
                    # shorter than the audio episode, so the video feed must
                    # not point it at the audio's chapters and transcript.
                    if result.get("long_form_map_cut_s"):
                        _video_track["map_cut_s"] = float(
                            result["long_form_map_cut_s"])
                    # Square artwork for the feed's item-level
                    # <itunes:image>. Without it every episode in Apple's
                    # list renders the identical channel cover. Prefers
                    # the same fresh scene the YouTube thumbnail is built
                    # from, so the two previews agree; falls back through
                    # the rendered thumbnail to the show cover. Returns
                    # "" on any failure, which reproduces today's
                    # behaviour exactly.
                    try:
                        from engine.episode_art import publish_square_art

                        _art_url = publish_square_art(
                            [
                                fresh_long_scenes[0] if fresh_long_scenes else None,
                                thumbnail_path,
                                cover_path,
                            ],
                            config=config,
                            work_dir=work_dir,
                            base_name=base_name,
                        )
                        if _art_url:
                            _video_track["image_url"] = _art_url
                    except Exception as exc:  # noqa: BLE001 — cosmetic
                        logger.warning("Episode artwork step failed "
                                       "(non-fatal): %s", exc)
                    result["video_podcast"] = _video_track
                    result["video_podcast_url"] = _video_track["url"]
            elif bool(getattr(config.youtube, "app_long_copy", False)):
                # Dec 20 2026: a show with no video podcast feed can still
                # keep the long-form it rendered anyway, for the Nerra app
                # (engine/short_copy.py). Off by default: storage grows
                # with every episode. "" on any failure.
                try:
                    from engine.short_copy import upload_long_copy
                    _long_copy_url = upload_long_copy(long_video_path, config.slug)
                    if _long_copy_url:
                        result["long_copy_url"] = _long_copy_url
                except Exception as _lc_exc:  # noqa: BLE001 — a bonus
                    logger.debug("Long copy skipped: %s", _lc_exc)

            # Everything below is YouTube-only. On a policy-skipped day we
            # still rendered (for the video feed) but must not upload,
            # touch the video index, the playlist, comments or captions.
            if _policy_publish_long:
                # Footage credits for any b-roll the render used. CC BY
                # sources (SpaceX YouTube back-catalog) require the
                # credit; empty list for unattributed pools = today's
                # description byte-for-byte.
                try:
                    from engine.gallery_library import broll_attributions_for
                    _broll_credits = broll_attributions_for(
                        _visual_plan.get("broll_clips"),
                        digests_dir=digests_dir,
                    )
                except Exception:  # noqa: BLE001 — never block an upload
                    _broll_credits = []
                meta = build_long_form_metadata(
                    config,
                    episode_num=episode_num,
                    today_str=today_str,
                    hook=hook,
                    digest_text=digest_text,
                    audio_url=audio_url,
                    chapters_path=chapters_path if chapters_path.exists() else None,
                    photo_attribution=pexels_attribution,
                    footage_attribution=_broll_credits,
                    real_photos=(_long_photos.description()
                                 if _long_photos else ""),
                    optimized_title=yt_title,
                )
                if _release_on:
                    try:
                        from engine.release_schedule import youtube_long_time
                        _long_publish_at = youtube_long_time(
                            config.slug,
                            datetime.datetime.now(datetime.timezone.utc),
                            peers=_release_peers,
                        )
                    except Exception as _rs_exc:  # noqa: BLE001
                        logger.warning("release schedule (long-form) failed "
                                       "— publishing now: %s", _rs_exc)
                        _long_publish_at = None
                _long_kw = dict(
                    credentials=credentials,
                    title=meta["title"],
                    description=meta["description"],
                    tags=meta["tags"],
                    category_id=meta["category_id"],
                    default_language=meta["default_language"],
                    privacy_status=config.youtube.privacy_status,
                    thumbnail_path=thumbnail_path,
                )
                try:
                    upload = upload_video(long_video_path,
                                          publish_at=_long_publish_at,
                                          **_long_kw)
                except Exception as _sched_exc:
                    if _long_publish_at is None or not _schedule_refused(_sched_exc):
                        raise
                    logger.warning(
                        "::warning::YouTube refused the long-form publishAt "
                        "%s (%s) — uploading it public now",
                        _long_publish_at, _sched_exc)
                    _long_publish_at = None
                    upload = upload_video(long_video_path, **_long_kw)
                long_url = upload.watch_url
                result["long_url"] = long_url
                if _long_publish_at is not None:
                    result["long_publish_at"] = _long_publish_at.strftime(
                        "%Y-%m-%dT%H:%M:%SZ")
                    logger.info("Long-form scheduled: public at %s",
                                result["long_publish_at"])
                # Record in the network video→episode index so the YouTube
                # analytics-feedback loop can attribute retention/CTR back to
                # this show + episode (best-effort; never blocks publish).
                try:
                    from engine.youtube_index import record_video as _yt_record
                    _yt_record(
                        video_id=upload.video_id,
                        show_slug=getattr(config, "slug", ""),
                        episode=episode_num,
                        kind="long",
                        title=meta.get("title", ""),
                        hook=hook,
                        # A scheduled long-form's clock starts when it goes
                        # PUBLIC (the Shorts-stagger rule).
                        published=(f"{_long_publish_at:%Y-%m-%d}"
                                   if _long_publish_at else f"{today:%Y-%m-%d}"),
                        publish_at=(f"{_long_publish_at:%Y-%m-%dT%H:%M:%SZ}"
                                    if _long_publish_at else ""),
                        watch_url=long_url,
                        channel=(getattr(config.youtube, "channel", "en") or "en"),
                        # Nov 24 2026: the map A/B arm ("map_cut" |
                        # "map_kept"), absent on an episode with no map.
                        variant=str(result.get("long_form_map_arm") or ""),
                        map_cut_s=result.get("long_form_map_cut_s"),
                        thumbnail=str(result.get("thumbnail_design") or ""),
                        motion=str(result.get("long_form_motion") or ""),
                        story_body=str(result.get("long_form_story_body") or ""),
                        photos=len(result.get("real_photos_long") or []),
                        release=_release_arm,
                        # Dec 20 2026: the network's own file for this
                        # long-form, when it keeps one (the video podcast
                        # MP4, or the app's copy), for the Nerra app.
                        video_url=str(result.get("video_podcast_url")
                                      or result.get("long_copy_url") or ""),
                        index_path=digests_dir / "youtube_videos.json",
                    )
                except Exception as _exc:
                    logger.debug("video index (long) skipped: %s", _exc)
                playlist_id = (
                    getattr(config.youtube, "podcast_playlist_id", None) or ""
                ).strip()
                if not playlist_id:
                    logger.info(
                        "Podcast playlist ID empty — skipping playlist add."
                    )
                else:
                    add_video_to_playlist(
                        credentials=credentials,
                        video_id=upload.video_id,
                        playlist_id=playlist_id,
                    )
                # July 18 2026 (operator-approved): post the pinned-comment
                # template as a REAL channel comment (it was previously only a
                # copy-paste block in the description). The API can't pin it —
                # the operator pins manually — but the channel's own comment
                # surfaces near the top. Best-effort; 403 = graceful no-op.
                if bool(getattr(config.youtube, "auto_comment", True)):
                    try:
                        from engine.video_metadata import build_pinned_comment_text
                        from engine.youtube import post_video_comment
                        _pin_text = build_pinned_comment_text(
                            config, hook=hook, episode_num=episode_num,
                            today_str=today_str,
                            rss_link=config.publishing.rss_link or "",
                            audio_url=audio_url or "",
                        )
                        if _pin_text and _long_publish_at is not None:
                            # A private (scheduled) video takes no comment:
                            # queue it; the half-hourly x-queue sweep posts
                            # it once the long-form is public.
                            from engine.shorts_stagger import queue_comment
                            if queue_comment(
                                    digests_dir,
                                    video_id=upload.video_id,
                                    channel=(getattr(config.youtube, "channel",
                                                     "en") or "en"),
                                    text=_pin_text,
                                    publish_at=_long_publish_at):
                                result["yt_comments_queued"] = (
                                    int(result.get("yt_comments_queued", 0)) + 1)
                        elif _pin_text and post_video_comment(
                                credentials=credentials,
                                video_id=upload.video_id,
                                text=_pin_text):
                            result["yt_comments_posted"] = (
                                int(result.get("yt_comments_posted", 0)) + 1)
                    except Exception as _exc:  # noqa: BLE001
                        logger.debug("long-form auto-comment skipped: %s", _exc)
                # Upload the SRT as a real caption track. Since July 30
                # 2026 this is the ONLY caption layer on long-form (the
                # burn-in is off by default — see build_long_form_video
                # above), so a failure here means the video ships with no
                # captions at all rather than merely losing the CC button.
                # Still best-effort by contract: logged, run continues, and
                # the metric below records it.
                if srt_path and srt_path.exists():
                    from engine.youtube import upload_caption_track_detailed
                    lang_code = (config.youtube.default_language or "en").lower()
                    track_name = "English" if lang_code == "en" else (
                        "Русский" if lang_code == "ru" else lang_code.upper()
                    )
                    try:
                        # The detailed variant returns (ok, reason) and
                        # never raises; a transient 403/429/5xx is retried
                        # once inside it (Sep 18 2026 — Omni View Ep179
                        # shipped captionless on a one-off 403 that the
                        # old message blamed on a missing OAuth scope
                        # while six sibling uploads used the same token).
                        # ``caption_track_uploaded`` / ``caption_track_error``
                        # are on the metrics allowlist in
                        # engine.pipeline.record_youtube_outcomes; before
                        # that they were set here and recorded nowhere.
                        _cap_ok, _cap_reason = upload_caption_track_detailed(
                            credentials=credentials,
                            video_id=upload.video_id,
                            srt_path=srt_path,
                            language=lang_code,
                            name=track_name,
                        )
                        result["caption_track_uploaded"] = bool(_cap_ok)
                        if not _cap_ok:
                            result["caption_track_error"] = _cap_reason
                            _cap_hint = (
                                "the API says the OAuth token lacks the "
                                "youtube.force-ssl scope — re-run the "
                                "channel auth flow"
                                if _cap_reason == "http_403_insufficient_scope"
                                else "refused after the retry; the sibling "
                                "uploads' outcome says whether the token "
                                "is at fault")
                            logger.warning(
                                "::warning::%s long-form shipped with NO "
                                "captions — caption-track upload failed "
                                "(%s: %s). Burn-in is off by default, so "
                                "the track is the only layer.",
                                config.slug, _cap_reason, _cap_hint,
                            )
                    except Exception as _cap_exc:  # noqa: BLE001
                        # Its own try/except: a caption failure must not
                        # abort the surrounding publish block, and now that
                        # this is the only caption layer on long-form it
                        # needs a signal louder than a swallowed log line.
                        result["caption_track_uploaded"] = False
                        result["caption_track_error"] = str(_cap_exc)[:300]
                        logger.warning(
                            "::warning::%s long-form shipped with NO captions "
                            "— caption-track upload failed (%s). Burn-in is "
                            "off by default, so the track is the only layer.",
                            config.slug, _cap_exc,
                        )
        except Exception as exc:
            logger.exception("YouTube long-form publish failed: %s", exc)
            # Surface the failure reason in the result dict so the
            # outer pipeline can record it in metrics.json. Without
            # this the only signal was ``youtube_long_form_uploaded:
            # false`` and the operator had to dig through GitHub
            # Action logs to find out why. ``HttpError`` from the
            # google API client carries a structured ``status`` /
            # ``reason`` (quotaExceeded / authError / etc.) — capture
            # both that and the generic str fallback.
            err_type = type(exc).__name__
            # 1000 chars (was 300) — YouTube's invalidDescription
            # carries a ``locationType`` and the offending location at
            # the END of the message; the prior cap was truncating
            # exactly that detail when post-mortem debugging.
            err_msg = str(exc)[:1000]
            err_status = getattr(exc, "status_code", None) or getattr(
                getattr(exc, "resp", None), "status", None
            )
            result["long_error"] = {
                "type": err_type,
                "status": err_status,
                "message": err_msg,
            }

    # ---- Shorts ----
    if _policy_shorts_count <= 0:
        # Dead-Shorts weekly-probe tier (Sep 22 2026): the policy says this
        # show's hook Short is dead and today is not its probe day. The
        # skip is recorded so the metrics file can tell "no Short by
        # policy" from "Short failed".
        logger.info("%s: YouTube policy: dead-Shorts tier, no Short today "
                    "(%s)", config.slug, _yt_plan.get("reason", ""))
        result["yt_policy_shorts_skipped"] = True
    elif config.youtube.publish_shorts and should_upload_shorts_today(
        config, episode_num=episode_num,
    ):
        try:
            duration = float(config.youtube.short_duration_seconds or 35.0)

            # Resolve the "shorts plan" — a list of (start_offset, hook)
            # pairs to publish, one per Short. Legacy single-Short
            # behaviour is the len==1 case of this loop; multiple
            # Shorts requires ``shorts_per_episode > 1`` AND
            # ``shorts_start_mode: smart`` so the top-N selector has
            # something to rank.
            # Effective count = the adaptive-policy plan resolved above
            # (identical to the YAML value when no policy applies). The
            # smart-mode requirement for >1 was already enforced there.
            shorts_count_yaml = _policy_shorts_count
            mode_resolved = (
                "explicit" if getattr(
                    config.youtube, "shorts_start_offset", None,
                ) is not None
                else (
                    getattr(config.youtube, "shorts_start_mode", None)
                    or "voice"
                )
            )
            # July 18 2026: the multi-Shorts windows were selected ONCE,
            # above the title-bundle call (so Short titles could be
            # generated from the window texts). Reuse that plan here —
            # single source of truth, no double-selection drift. The
            # fill-to-requested behavior (ship the best sub-threshold
            # windows rather than fewer Shorts) lives in the selector.
            shorts_plan: "list[tuple[float, str, str]]" = list(
                _early_shorts_plan)

            if not shorts_plan:
                if (bool(getattr(config.youtube, "shorts_first_is_hook",
                                 True))
                        and getattr(config.youtube, "shorts_start_offset",
                                    None) is None):
                    # Hook-first single Short (July 31 2026): the episode
                    # opens on its hook since the cold-open pass, so the
                    # opening IS the strongest window — no selector or
                    # chapter resolution needed.
                    _hook_off = float(getattr(
                        config.audio, "voice_intro_delay", 0.0) or 0.0)
                    shorts_plan = [(_hook_off, hook, "hook_open")]
                else:
                    # Single-Short fallback: legacy resolved offset + the
                    # episode-level hook. Same code path as before
                    # ``shorts_per_episode`` existed.
                    fallback_offset = resolve_shorts_start_offset(
                        config,
                        chapters_path if chapters_path.exists() else None,
                        audio_duration=_ep_duration,
                        transcript_path=transcript_path,
                    )
                    shorts_plan = [(fallback_offset, hook, "legacy_fallback")]

            # Surface the resolved plan on the result dict. Single-
            # Short fields stay for backwards compatibility with the
            # dashboard / metrics consumers; the list-shaped fields
            # are new and only useful when len(plan) > 1.
            result["shorts_start_offset"] = round(shorts_plan[0][0], 2)
            result["shorts_start_offsets"] = [round(o, 2) for o, _, _ in shorts_plan]
            result["shorts_start_mode_resolved"] = mode_resolved
            result["shorts_count_requested"] = shorts_count_yaml
            result["shorts_fill_modes"] = [m for _, _, m in shorts_plan]

            # ---- Shorts motion A/B (July 2026) ----
            # Which arm each Short INTENDS to ship. All-stills (today's
            # behaviour, byte for byte) unless the show opts in and has
            # >= 2 Shorts, so index 0 is always the control.
            from engine import shorts_ab as _shorts_ab
            from engine import hook_short_motion as _hook_motion_mod

            # Window-parity de-confound (July 31 2026 learning-loop
            # review): treatment is pinned to Short INDEX 1, which was
            # always the SECOND-best smart window — so the experiment
            # measured motion + weaker-window combined. For enrolled
            # shows, alternate the top-two window assignment by episode
            # parity: over N episodes each arm sees ~equal window
            # quality, deterministically (re-render identical). Caught
            # with only 2 treatment Shorts published, so the confounded
            # rows are noise once 14/arm accrue.
            if (_shorts_ab.is_enabled(config) and len(shorts_plan) >= 2
                    and episode_num % 2 == 1):
                shorts_plan[0], shorts_plan[1] = (
                    shorts_plan[1], shorts_plan[0])
                # The per-window Short TITLES were generated from the
                # plan BEFORE this swap (the title bundle runs upstream)
                # — swap them in lockstep or the two Shorts ship with
                # each other's titles. Shipped live on spacex Ep053
                # (2026-08-01): both Shorts published title-crossed.
                if (isinstance(yt_short_titles, list)
                        and len(yt_short_titles) >= 2):
                    yt_short_titles[0], yt_short_titles[1] = (
                        yt_short_titles[1], yt_short_titles[0])
                result["shorts_ab_windows_swapped"] = True
                result["shorts_start_offset"] = round(shorts_plan[0][0], 2)
                result["shorts_start_offsets"] = [
                    round(o, 2) for o, _, _ in shorts_plan]
                result["shorts_fill_modes"] = [
                    m for _, _, m in shorts_plan]

            _short_variant_plan = _shorts_ab.plan_variants(
                config, len(shorts_plan),
            )
            _short_variant_results: "list" = []
            _short_variants = list(_short_variant_plan)
            _ab_spent_usd = 0.0
            # Record an experiment arm ONLY for shows actually running the
            # experiment. plan_variants returns "stills" for every show (it
            # doubles as the render plan), and passing that through to
            # metadata/index/analytics stamped variant="stills" on EVERY
            # network Short from 2026-07-30 on — filling the A/B control
            # arm with cross-show Shorts whose baselines differ ~10x from
            # the spacex treatment arm. Non-participants record no arm.
            _ab_on = _shorts_ab.is_enabled(config)
            _yt_channel = (
                getattr(config.youtube, "channel", "en") or "en"
            ).lower()

            # ---- Pre-loop assets shared across every Short ----
            _yt = config.youtube
            _end_card_enabled = bool(
                getattr(_yt, "shorts_end_card_enabled", True)
            )
            _end_card_main = str(
                getattr(_yt, "shorts_end_card_main_text", "SUBSCRIBE")
            )
            _end_card_sub = str(
                getattr(_yt, "shorts_end_card_sub_text", "Never miss an episode ↓")
            )
            _end_card_dur = float(
                getattr(_yt, "shorts_end_card_duration_seconds", 3.0) or 3.0
            )
            _end_card_image_path = None
            if _end_card_enabled:
                try:
                    # Site strip (Aug 2026 site showcase): the network's
                    # other shows, under the subscribe button.
                    _site_panel = None
                    if bool(getattr(
                        config.youtube, "shorts_end_card_site_panel", True
                    )):
                        try:
                            from engine.promo_card import short_site_panel
                            _site_panel = short_site_panel(config.slug, "en")
                        except Exception:  # noqa: BLE001 — best-effort
                            _site_panel = None
                    _end_card_image_candidate = (
                        work_dir / f"{base_name}_end_card.png"
                    )
                    generate_shorts_end_card(
                        cover_path,
                        _end_card_image_candidate,
                        show_name=config.name,
                        main_text=_end_card_main,
                        sub_text=_end_card_sub,
                        site_image_path=_site_panel,
                    )
                    if _end_card_image_candidate.exists():
                        _end_card_image_path = _end_card_image_candidate
                except Exception as exc:  # pragma: no cover — best-effort
                    logger.warning(
                        "Shorts end-card PNG render failed: %s — "
                        "falling back to drawtext-only end card", exc,
                    )
            # engine/pipeline.record_youtube_outcomes reads this key; it
            # was never written, so the PNG-vs-drawtext end-card rate was
            # invisible in metrics.
            if _end_card_enabled:
                result["shorts_end_card_generated"] = bool(_end_card_image_path)

            _caption_offset = float(
                getattr(config.audio, "voice_intro_delay", 0.0) or 0.0
            )

            # Whisper word-level timings for sentence-snapped scene cuts
            # (June 2026 — engine/visual_reuse). Loaded once per episode;
            # [] (older transcripts without word data, or any failure)
            # keeps the legacy flat 7 s scene grid.
            _transcript_words: "list[dict]" = []
            if transcript_path is not None and getattr(
                _yt, "shorts_sentence_cuts", True
            ):
                try:
                    from engine.visual_reuse import load_transcript_words
                    _transcript_words = load_transcript_words(transcript_path)
                except Exception as exc:  # pragma: no cover — best-effort
                    logger.debug("Transcript word load skipped: %s", exc)

            # ---- Staggered Shorts publishing (Aug 2026) ----
            # Short #1 goes public with the episode; later Shorts upload
            # private with status.publishAt at the channel's next optimal
            # slots so they spread through the day (manual runs included).
            # Any failure here degrades to the legacy publish-all-now.
            # Oct 17 2026: the hook Short (Short #1) takes the show's
            # release slot; later Shorts are staggered from IT, so they
            # always follow it.
            _short1_at = None
            if _release_on and shorts_plan and _long_publish_at is not None:
                # Oct 24 2026: the long-form was scheduled into this show's
                # slot already; the hook Short takes the SAME instant, never a
                # second reading of the clock, so the long is public when the
                # Short is and the Short links it.
                _short1_at = _long_publish_at
            elif _release_on and shorts_plan:
                try:
                    from engine.release_schedule import youtube_short_time
                    _short1_at = youtube_short_time(
                        config.slug,
                        datetime.datetime.now(datetime.timezone.utc),
                        peers=_release_peers,
                    )
                except Exception as _rs_exc:  # noqa: BLE001
                    logger.warning("release schedule (hook Short) failed — "
                                   "publishing now: %s", _rs_exc)
                    _short1_at = None
            if _short1_at is not None:
                result["short_publish_at"] = _short1_at.strftime(
                    "%Y-%m-%dT%H:%M:%SZ")
                logger.info("Hook Short scheduled: public at %s",
                            result["short_publish_at"])
            _stagger_times: "list" = []
            if len(shorts_plan) > 1 and bool(
                getattr(config.youtube, "shorts_stagger_enabled", False)
            ):
                try:
                    from engine.shorts_stagger import (
                        resolve_slot_hours,
                        stagger_publish_times,
                    )
                    _stagger_times = stagger_publish_times(
                        max(datetime.datetime.now(datetime.timezone.utc),
                            _short1_at or datetime.datetime.now(
                                datetime.timezone.utc)),
                        len(shorts_plan) - 1,
                        slot_hours=resolve_slot_hours(
                            config.youtube, _yt_channel),
                    )
                    result["shorts_scheduled_times"] = [
                        t.strftime("%Y-%m-%dT%H:%M:%SZ")
                        for t in _stagger_times
                    ]
                    logger.info(
                        "Shorts stagger: #1 publishes %s; %d later Short(s) "
                        "scheduled at %s",
                        (result.get("short_publish_at") or "now"),
                        len(_stagger_times),
                        ", ".join(result["shorts_scheduled_times"]),
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Shorts stagger scheduling failed — all Shorts "
                        "publish immediately: %s", exc)
                    _stagger_times = []

            # ---- Per-Short loop ----
            short_urls_out: "list[str]" = []
            short_video_ids_out: "list[str]" = []
            short_errors_out: "list[dict]" = []
            multi = len(shorts_plan) > 1
            _base_short_duration = duration
            result["short_durations"] = []
            for short_idx, (this_offset, this_hook, _fill_mode) in enumerate(shorts_plan):
                # Oct 30 2026: the hook Short skips the episode's map (engine/
                # short_furniture.py); every other Short reads the episode.
                if (_hook_source is not None and short_idx == 0
                        and _fill_mode == "hook_open"):
                    # Cut once already, for the storyboard.
                    _src_audio, _src_tx, _src_words = _hook_source
                    result.update(_hook_source_notes)
                else:
                    _src_audio, _src_tx, _src_words = _short_source(
                        _yt, short_idx, _fill_mode, final_mp3, transcript_path,
                        _transcript_words, work_dir, _caption_offset, result,
                        episode_source=_episode_source,
                        slug=getattr(config, "slug", ""), episode_num=episode_num)
                # Oct 18 2026: each Short ends on its last full sentence
                # inside the final few seconds (it used to stop mid-word at
                # 35 s on four Shorts in five).
                from engine.shorts_selector import end_on_sentence
                duration = end_on_sentence(
                    _src_words, this_offset, _base_short_duration,
                    audio_offset_s=_caption_offset,
                )
                result["short_durations"].append(duration)
                # Filename suffix is empty for the single-Short case so
                # the legacy ``{base}_short.mp4`` path stays exactly the
                # same when ``shorts_per_episode == 1``.
                suffix = f"_{short_idx + 1}" if multi else ""
                this_short_video_path = work_dir / f"{base_name}_short{suffix}.mp4"
                this_short_thumb_path = (
                    work_dir / f"{base_name}_short{suffix}_thumb.jpg"
                    if multi else short_thumbnail_path
                )
                try:
                    # Per-Short thumbnail: cycle through the available
                    # scene images so each Short has a visually
                    # distinct preview in YouTube's grid. Falls back
                    # to the long-form cover for any iteration where
                    # the scene path doesn't exist on disk.
                    if multi or getattr(_yt, "shorts_thumbnail_from_scene", True):
                        _thumb_base = cover_path
                        if short_scene_paths:
                            _thumb_base = short_scene_paths[
                                short_idx % len(short_scene_paths)
                            ]
                        try:
                            # Oct 28 2026: the hook Short tells the episode's
                            # hook story, so it carries the title bundle's
                            # punch text (big, mid-frame) — this call used to
                            # print the full hook sentence in the bottom
                            # fifth, under YouTube's Shorts-shelf overlay. A
                            # window Short tells another story: no punch.
                            generate_shorts_thumbnail(
                                _thumb_base,
                                episode_num=episode_num,
                                date_str=today_str,
                                output_path=this_short_thumb_path,
                                hook=this_hook,
                                show_name=show_label,
                                punch_text=(yt_punch_text
                                            if _fill_mode == "hook_open" else ""),
                            )
                        except Exception as exc:  # pragma: no cover
                            logger.warning(
                                "Shorts thumbnail #%d failed: %s — "
                                "falling back to long-form thumbnail",
                                short_idx + 1, exc,
                            )
                            this_short_thumb_path = thumbnail_path

                    # Per-Short caption (ASS first, SRT fallback) —
                    # same selection logic as the single-Short path.
                    this_srt_path = None
                    if _src_tx is not None:
                        try:
                            ass_candidate = (
                                work_dir / f"{base_name}_short{suffix}.ass"
                            )
                            transcript_to_ass_window(
                                _caption_tx(_src_tx),
                                ass_candidate,
                                window_start_seconds=this_offset,
                                window_duration_seconds=duration,
                                audio_offset_seconds=_caption_offset,
                            )
                            has_word_cues = (
                                ass_candidate.exists()
                                and ass_candidate.stat().st_size > 0
                                and "Dialogue:" in ass_candidate.read_text(
                                    encoding="utf-8", errors="replace",
                                )
                            )
                            if has_word_cues:
                                this_srt_path = ass_candidate
                                # Key must match what engine/pipeline.py
                                # records (shorts_caption_mode) — the old
                                # shorts_captions_path key was read by
                                # nothing, so the ASS-vs-SRT-fallback rate
                                # was never in metrics.
                                result["shorts_caption_mode"] = "ass"
                                logger.info(
                                    "Shorts captions: per-word ASS path",
                                )
                            else:
                                result["shorts_caption_mode"] = "srt_fallback"
                                logger.info(
                                    "Shorts captions: SRT fallback (no "
                                    "word-level cues in transcript)",
                                )
                                srt_candidate = (
                                    work_dir / f"{base_name}_short{suffix}.srt"
                                )
                                transcript_to_srt_window(
                                    _caption_tx(_src_tx),
                                    srt_candidate,
                                    window_start_seconds=this_offset,
                                    window_duration_seconds=duration,
                                    audio_offset_seconds=_caption_offset,
                                )
                                if srt_candidate.exists() and srt_candidate.stat().st_size > 0:
                                    this_srt_path = srt_candidate
                        except Exception as exc:  # pragma: no cover
                            logger.warning(
                                "Shorts caption #%d generation failed: %s",
                                short_idx + 1, exc,
                            )

                    # Per-Short visual extras (June 2026): 9:16 gallery
                    # blending + sentence-snapped scene cuts. The legacy
                    # scene list / flat grid takes over whenever the
                    # extras come back empty (disabled flags, no library,
                    # no word data, or any internal failure).
                    _short_visuals: dict = {
                        "scene_paths": None, "scene_change_times": None,
                    }
                    # Dec 28 2026: the hook Short's pictures are its own
                    # story's, in story order (engine/short_storyboard.py).
                    # Nothing is blended in and nothing is reordered.
                    _board_on = (_hook_board is not None and short_idx == 0
                                 and _fill_mode == "hook_open"
                                 and len(fresh_short_scenes) >= 2)
                    try:
                        from engine.visual_reuse import short_visual_extras
                        if _board_on:
                            _short_visuals = {
                                "scene_paths": list(fresh_short_scenes),
                                "scene_change_times": [
                                    b.end for b in _hook_board.beats[:-1]],
                            }
                        else:
                            _short_visuals = short_visual_extras(
                                config,
                                show_slug=config.slug,
                                episode_id=f"ep{episode_num:03d}",
                                fresh_short_scenes=(
                                    short_scene_paths if recap_pool_used
                                    else fresh_short_scenes
                                ),
                                transcript_words=_src_words,
                                # Words live on the voice-only Whisper
                                # timeline; the final mix prepends the music
                                # intro — same offset the captions apply.
                                window_start_s=this_offset - _caption_offset,
                                clip_duration_s=duration,
                                context_text=(this_hook or hook or ""),
                                # The Short's window text picks which fresh
                                # story scene leads (Sep 2026).
                                fresh_scene_context=fresh_scene_prompts,
                                blend_library=(
                                    False if recap_pool_used else None
                                ),
                            )
                        if short_idx == 0:
                            scene_library_count += int(
                                _short_visuals.get("library_count") or 0
                            )
                    except Exception as exc:  # pragma: no cover
                        logger.warning(
                            "Shorts visual extras #%d failed: %s — legacy "
                            "visuals", short_idx + 1, exc,
                        )

                    # ---- Shorts motion A/B: build this arm's assets ----
                    # Best-effort by contract: a shortfall returns the
                    # stills arm with a reason, and the render below is
                    # then byte-identical to a control Short.
                    _variant = _shorts_ab.build_variant(
                        config,
                        index=short_idx,
                        intended=(
                            _short_variant_plan[short_idx]
                            if short_idx < len(_short_variant_plan)
                            else _shorts_ab.VARIANT_STILLS
                        ),
                        work_dir=work_dir,
                        episode_num=episode_num,
                        hook=(this_hook or hook or ""),
                        scene_prompts=(
                            _scene_contexts
                            if "_scene_contexts" in locals() else []
                        ),
                        spent_usd=_ab_spent_usd,
                    )
                    _ab_spent_usd += _variant.cost_usd
                    _short_variant_results.append(_variant)
                    if short_idx < len(_short_variants):
                        _short_variants[short_idx] = _variant.variant

                    # ---- Real-footage Shorts (Aug 2026) ----
                    # The evergreen b-roll pool fed only the long-form
                    # render; every Short still shipped stills even
                    # after the operator published real launch footage.
                    # Reuse the motion-A/B's proven hybrid path: when no
                    # experiment is enrolled, fill clip_paths from the
                    # pool. Per-short seed (episode*4 + index — the
                    # multiplier exceeds MAX_SHORTS so slices stay
                    # disjoint across Shorts AND stride across episodes).
                    # Clean no-op without a pool. While an A/B is
                    # enrolled BOTH arms keep their designed visuals —
                    # pool clips in the control arm would upgrade it
                    # mid-experiment.
                    # ---- Hook-Short motion retry (Sep 22 2026) ----
                    # ONE ~4 s Grok clip opens the hook Short on the shows
                    # that opt in (engine/hook_short_motion.py). Outside
                    # the A/B, EN hook window only; every shortfall ships
                    # stills and records the arm it actually shipped.
                    _hook_motion = None
                    _hook_motion_clip = None
                    if (short_idx == 0
                            and not _ab_on
                            and _yt_channel == "en"
                            and _fill_mode == "hook_open"
                            and _hook_motion_mod.is_enabled(config)):
                        try:
                            _motion_brief = ""
                            for _mp in (_short_visuals.get("scene_paths") or []):
                                _motion_brief = fresh_scene_prompts.get(Path(_mp), "") or ""
                                if _motion_brief:
                                    break
                            # Nov 29 2026: an image-to-video model animates
                            # the Short's own first scene.
                            _motion_src = next(
                                (Path(_mp) for _mp in
                                 (_short_visuals.get("scene_paths") or [])
                                 if Path(_mp).exists()), None)
                            if _board_on:
                                from engine.short_storyboard import scene_of
                                _motion_brief = (scene_of(_hook_board, _motion_src)
                                                 or _motion_brief)
                            _hook_motion = _hook_motion_mod.plan_hook_motion(
                                config,
                                work_dir=work_dir,
                                episode_num=episode_num,
                                scene_brief=_motion_brief,
                                hook=(this_hook or hook or ""),
                                pipeline_budget_left_s=_pipeline_budget_remaining(),
                                episode_date=today,
                                source_image=_motion_src,
                            )
                        except Exception as exc:  # noqa: BLE001
                            logger.warning("Hook Short motion plan failed: %s", exc)
                            _hook_motion = None
                        if _hook_motion is not None:
                            _hook_motion_clip = _hook_motion.clip_path
                            result.update(_hook_motion.as_metric())

                    # ---- The storyboard's shots (Dec 28 2026) ----
                    # Every picture in two framings, cut to the words; the
                    # opening clip plays over its own beat, and on half the
                    # flagships' episodes the next three beats move as well
                    # (engine.hook_short_motion.plan_story_motion).
                    _short_shots: list = []
                    _short_clips: dict = {}
                    _short_photos = None
                    if _board_on:
                        _board_pics = list(_short_visuals["scene_paths"])
                        if _hook_motion_clip is not None:
                            _short_clips[0] = (_hook_motion_clip,
                                               float(_hook_motion.seconds or 4))
                            if _hook_motion_mod.full_motion(config, episode_num):
                                from engine.short_storyboard import scene_of
                                _story_motion = _hook_motion_mod.plan_story_motion(
                                    config, work_dir=work_dir,
                                    episode_num=episode_num,
                                    pictures=dict(enumerate(_board_pics)),
                                    scenes={_i: scene_of(_hook_board, _p)
                                            for _i, _p in enumerate(_board_pics)},
                                    hook=(this_hook or hook or ""),
                                    pipeline_budget_left_s=_pipeline_budget_remaining(),
                                )
                                _hook_motion.cost_usd += _story_motion.cost_usd
                                if _story_motion.clips:
                                    _short_clips.update(_story_motion.clips)
                                    _hook_motion.variant = (
                                        _hook_motion_mod.VARIANT_FULL_MOTION)
                                    _hook_motion.clips = len(_short_clips)
                                else:
                                    _hook_motion.fallback_reason = (
                                        f"full motion: {_story_motion.reason}")
                                result.update(_hook_motion.as_metric())
                        from engine import short_library
                        from engine.short_storyboard import shots_for, story_text
                        _short_about = dict(
                            headline=this_hook or hook or "",
                            story=story_text(digest_text or "", this_hook or hook or "",
                                             " ".join(_hook_board.contexts)))
                        if getattr(config.youtube, "real_photos", False):
                            from engine.real_photos import ShortPhotos
                            _short_photos = ShortPhotos(
                                config, episode_num=episode_num, folder=work_dir,
                                taken=_short_clips, **_short_about)
                        _shot_plan = dict(
                            end_card_s=_end_card_dur if _end_card_enabled else 0.0,
                            clips=_short_clips, photos=_short_photos)
                        if _short_windows:
                            # Dec 30 2026: older pictures of the network whose
                            # words are being said, between its own looks; the
                            # record is what the dubs of this Short read.
                            _short_older = short_library.for_episode(
                                config, episode_num,
                                folder=work_dir / "short_library", **_short_about)
                            _short_shots = _sfl.shots_for(
                                _short_windows, _src_words,
                                this_offset - _caption_offset, duration,
                                older=_short_older, **_shot_plan)
                            if _short_older is not None:
                                _short_older.record(date=today.isoformat())
                                result["shorts_library_pictures"] = len(_short_older.on)
                        else:
                            _short_shots = shots_for(
                                _board_pics, _src_words,
                                this_offset - _caption_offset, duration,
                                beats=_hook_board.beats, **_shot_plan)
                            result["shorts_storyboard_pictures"] = len(_board_pics)
                        result["shorts_storyboard_shots"] = len(_short_shots)
                        if _short_photos is not None:
                            result["real_photos_short"] = _short_photos.shown.ids()

                    _short_broll: list = []
                    if (not _ab_on
                            and not _board_on
                            and not _variant.clip_paths
                            and _hook_motion_clip is None
                            and getattr(config.youtube,
                                        "shorts_broll", True)):
                        try:
                            from engine.gallery_library import (
                                select_broll_clips,
                            )
                            _short_broll = select_broll_clips(
                                args.show,
                                digests_dir=digests_dir,
                                limit=2,
                                episode_seed=(
                                    f"{args.show}-short:"
                                    f"e{episode_num * 4 + short_idx:05d}"
                                ),
                            )
                        except Exception as exc:  # noqa: BLE001
                            logger.warning(
                                "Shorts b-roll selection failed: %s — "
                                "stills only", exc)
                            _short_broll = []
                    result.setdefault("shorts_broll_counts", []).append(
                        len(_short_broll))

                    # ---- Shorts fact cards + punch frame (Sep 22 2026) ----
                    # EN path only (the RU/FR dubs render their own Shorts
                    # and stay the control arm). Both best-effort: None
                    # keeps the render byte-identical.
                    _short_fact_cards = None
                    if (_yt_channel == "en"
                            and bool(getattr(config.youtube,
                                             "shorts_fact_cards", False))):
                        try:
                            from engine import fact_labels
                            from engine.fact_cards import (
                                fact_cards_for_window, window_words)
                            # Dec 30 2026: none repeats a figure the Short
                            # opened on, and each is named like the long
                            # video's (one small text call, only with a card).
                            _short_fact_cards = fact_cards_for_window(
                                _caption_tx(_src_tx),
                                this_offset - _caption_offset, duration,
                                shown=(this_hook or "", yt_punch_text or ""))
                            if (_short_fact_cards
                                    and fact_labels.mode(config) == "model"):
                                _short_fact_cards, _ = fact_labels.label_cards(
                                    _short_fact_cards,
                                    window_words(_caption_tx(_src_tx),
                                                 this_offset - _caption_offset, duration),
                                    show_name=config.name, tracker=tracker)
                        except Exception as exc:  # noqa: BLE001
                            logger.warning("Shorts fact cards skipped: %s", exc)
                            _short_fact_cards = None
                        result["shorts_fact_cards_rendered"] = (
                            int(result.get("shorts_fact_cards_rendered") or 0)
                            + len(_short_fact_cards or [])
                        )
                    _short_punch = None
                    if (short_idx == 0
                            and _fill_mode == "hook_open"
                            and _yt_channel == "en"
                            and bool(getattr(config.youtube,
                                             "shorts_punch_frame", False))):
                        _short_punch = (yt_punch_text or "").strip() or None
                        result["shorts_punch_frame_rendered"] = bool(_short_punch)

                    # ---- Persistent subscribe pill (Oct 25 2026) ----
                    # Every EN Short asks for the subscribe from ~3 s, in
                    # the cadence the show keeps; half of a Short's viewers
                    # leave before the end card. Dubs stay the control.
                    _short_pill = None
                    # Dec 1 2026: as an A/B, half the episodes (a hash
                    # arm, engine.long_form_cards.shorts_pill_arm) ship
                    # without it; the arm rides the Short's index row.
                    _pill_arm = ""
                    if (_yt_channel == "en"
                            and bool(getattr(config.youtube,
                                             "shorts_subscribe_pill", False))
                            and bool(getattr(config.youtube,
                                             "shorts_subscribe_pill_ab", False))):
                        try:
                            from engine.long_form_cards import shorts_pill_arm
                            _pill_arm = shorts_pill_arm(
                                getattr(config, "slug", ""), episode_num)
                        except Exception as exc:  # noqa: BLE001
                            logger.warning("Shorts pill arm skipped: %s", exc)
                            _pill_arm = ""
                        result["shorts_subscribe_pill_arm"] = _pill_arm or None
                    if (_yt_channel == "en"
                            and _pill_arm != "no_pill"
                            and bool(getattr(config.youtube,
                                             "shorts_subscribe_pill", False))):
                        try:
                            from engine.cadence import episodes_phrase as _pill_cad
                            _short_pill = (
                                "Subscribe \u00b7 "
                                + _pill_cad(getattr(config, "slug", ""))
                            )
                        except Exception as exc:  # noqa: BLE001
                            logger.warning("Shorts subscribe pill skipped: %s", exc)
                            _short_pill = None
                        result["shorts_subscribe_pill_rendered"] = bool(_short_pill)

                    if _hook_motion is not None and _hook_motion_clip is None:
                        # The retry did not land a clip: say which arm the
                        # Short actually opens on (SpaceX's b-roll pool
                        # already opens its hook Short on real footage).
                        if _hook_motion.control:
                            _hook_motion.variant = (
                                _hook_motion_mod.VARIANT_CONTROL_BROLL
                                if _short_broll
                                else _hook_motion_mod.VARIANT_CONTROL_STILLS
                            )
                        else:
                            _hook_motion.variant = (
                                _hook_motion_mod.VARIANT_BROLL_OPEN if _short_broll
                                else _hook_motion_mod.VARIANT_HOOK_STILLS
                            )
                        result.update(_hook_motion.as_metric())

                    if _hook_motion is not None:
                        # Nov 29 2026: the dub hook Shorts of this episode
                        # open on the same clip (engine/hook_motion_share.py)
                        # and read the same arm. Never blocks the render.
                        try:
                            from engine import hook_motion_share as _hm_share
                            _hm_share.publish(
                                config, episode_num,
                                variant=_hook_motion.variant,
                                clip=_hook_motion_clip,
                                seconds=float(_hook_motion.seconds or 4),
                                more_clips={_b: _c for _b, _c
                                            in _short_clips.items() if _b > 0},
                                pictures=(len(_short_visuals["scene_paths"])
                                          if _board_on and not _short_windows else 0),
                                photos=(_short_photos.record()
                                        if _short_photos is not None else None),
                                model=_hook_motion.model,
                                date=today.isoformat(),
                                upload=not (getattr(args, "test", False)
                                            or getattr(args, "rehearse", False)),
                            )
                        except Exception as exc:  # noqa: BLE001
                            logger.warning("Hook motion share failed: %s", exc)

                    _short_scene_list = (
                        _short_visuals.get("scene_paths")
                        or (short_scene_paths
                            if len(short_scene_paths) >= 2 else None)
                    )
                    if (_hook_motion_clip is not None
                            and getattr(_hook_motion, "source_image", None)
                            and _short_scene_list
                            and len(_short_scene_list) >= 2
                            and Path(_short_scene_list[0])
                            == Path(_hook_motion.source_image)):
                        # The clip IS the first scene, animated: the still
                        # it came from closes the stills instead of
                        # repeating the picture the moment the clip ends.
                        _short_scene_list = (list(_short_scene_list[1:])
                                             + [_short_scene_list[0]])

                    _short_render_kwargs = dict(
                        fact_cards=_short_fact_cards,
                        punch_text=_short_punch,
                        subscribe_pill=_short_pill,
                        clip_paths=(_variant.clip_paths
                                    or ([_hook_motion_clip] if _hook_motion_clip else None)
                                    or _short_broll or None),
                        clip_seconds=(
                            float(_hook_motion.seconds or 4)
                            if _hook_motion_clip else
                            float(getattr(
                                config.youtube, "shorts_ab_clip_seconds", 5) or 5)
                        ),
                        min_clips=1 if _hook_motion_clip else 2,
                        still_max_hold_s=(
                            _hook_motion_mod.STILL_MAX_HOLD_S
                            if _hook_motion_clip else None
                        ),
                        # A1 guard: a show running the Shorts motion A/B
                        # keeps the LEGACY Ken Burns on both arms so the
                        # control arm isn't upgraded mid-experiment.
                        kb_extended=not _ab_on,
                        start_offset=this_offset,
                        duration=duration,
                        hook=this_hook or None,
                        scene_paths=_short_scene_list,
                        scene_change_times=_short_visuals.get(
                            "scene_change_times"
                        ),
                        shots=_short_shots or None,
                        show_name=config.name,
                        subtitles_path=this_srt_path,
                        end_card=_end_card_enabled,
                        end_card_main_text=_end_card_main,
                        end_card_sub_text=_end_card_sub,
                        end_card_duration=_end_card_dur,
                        end_card_image_path=_end_card_image_path,
                        progress_bar=bool(getattr(
                            config.youtube, "shorts_progress_bar", True)),
                    )
                    build_short_video(
                        _src_audio, cover_path, this_short_video_path,
                        **_short_render_kwargs,
                    )
                    # July 18 2026: per-window optimized Short title from
                    # the title bundle ("" -> legacy opening-text headline).
                    _opt_short_title = (
                        yt_short_titles[short_idx]
                        if short_idx < len(yt_short_titles) else ""
                    ) or None
                    # Aug 2026: when the bundle has no title for a
                    # non-hook window, the legacy fallback shipped the
                    # window's mid-sentence 80-char excerpt as the
                    # headline ("…they said the pad would be…"). Both
                    # dub channels already repair this via
                    # headline_from_excerpt; the EN channel — highest
                    # volume — never did. Best-effort; "" keeps legacy.
                    if (not _opt_short_title
                            and _fill_mode not in ("hook_open", "")
                            and this_hook):
                        try:
                            from engine.translate import headline_from_excerpt
                            _opt_short_title = headline_from_excerpt(
                                this_hook, "en", max_chars=70) or None
                        except Exception:  # noqa: BLE001
                            _opt_short_title = None
                        from engine.tracking import record_translation_usage
                        record_translation_usage(tracker, "short_title")
                    # Oct 11 2026: with no hook and no bundle title, the
                    # Short shipped "Ep 127 highlight #Shorts" while the
                    # long-form title ("Falcon 9 Targets Tuesday for
                    # Dragon CRS-35 to ISS") existed. Use it first.
                    if not _opt_short_title and not (this_hook or "").strip():
                        _opt_short_title = (yt_title or "").strip() or None
                    # Staggered publishing: Short #1 carries the release
                    # slot (Oct 17 2026); later Shorts carry publishAt
                    # (upload_video flips them to private + scheduled).
                    _publish_at = (
                        _stagger_times[short_idx - 1]
                        if short_idx >= 1 and (short_idx - 1) < len(_stagger_times)
                        else (_short1_at if short_idx == 0 else None)
                    )
                    if (short_idx == 0 and _publish_at is not None
                            and _publish_at <= datetime.datetime.now(
                                datetime.timezone.utc)
                            + datetime.timedelta(minutes=5)):
                        _publish_at = None  # the slot ran out during the render
                        result.pop("short_publish_at", None)
                    meta = build_short_metadata(
                        config,
                        episode_num=episode_num,
                        today_str=today_str,
                        hook=this_hook,
                        # A long-form still private when this Short goes
                        # public would be a "Video unavailable" link: send
                        # viewers to the episode page instead (the comment
                        # below waits for the long-form).
                        long_form_url=("" if _long_hidden_from(_publish_at)
                                       else long_url),
                        optimized_title=_opt_short_title,
                        channel=_yt_channel,
                        variant=(_variant.variant if _ab_on else ""),
                        # Hashtags/entity tags come from the EPISODE hook —
                        # a window excerpt often has no proper nouns and
                        # collapsed the clickable tag row to #Shorts.
                        topic_hook=hook,
                        real_photos=(_short_photos.shown.description()
                                     if _short_photos is not None else ""),
                    )
                    upload_thumb = (
                        this_short_thumb_path
                        if this_short_thumb_path and Path(this_short_thumb_path).exists()
                        else thumbnail_path
                    )
                    _short_kw = dict(
                        credentials=credentials,
                        title=meta["title"],
                        description=meta["description"],
                        tags=meta["tags"],
                        category_id=meta["category_id"],
                        default_language=meta["default_language"],
                        privacy_status=config.youtube.privacy_status,
                        thumbnail_path=upload_thumb,
                    )
                    try:
                        this_upload = upload_video(
                            this_short_video_path,
                            publish_at=_publish_at,
                            **_short_kw,
                        )
                    except Exception as _sched_exc:
                        if _publish_at is None or not _schedule_refused(_sched_exc):
                            raise
                        logger.warning(
                            "::warning::YouTube refused Short #%d's publishAt "
                            "%s (%s) — uploading it public now",
                            short_idx + 1, _publish_at, _sched_exc)
                        _publish_at = None
                        if short_idx == 0:
                            result.pop("short_publish_at", None)
                        this_upload = upload_video(this_short_video_path,
                                                   **_short_kw)
                    short_urls_out.append(this_upload.watch_url)
                    short_video_ids_out.append(this_upload.video_id)
                    # Oct 18 2026: the homepage's Shorts reel plays a muted
                    # ~6 s loop of the Short in view. Cut after the hook
                    # overlay, uploaded beside the audio; "" on any failure.
                    _preview_url = ""
                    if (getattr(config.youtube, "channel", "en") or "en") == "en":
                        try:
                            from engine.short_preview import (
                                make_short_preview, upload_short_preview)
                            _pv = this_short_video_path.with_name(
                                this_short_video_path.stem + "_preview.mp4")
                            if make_short_preview(this_short_video_path, _pv,
                                                  start_s=SHORT_PREVIEW_START_S):
                                _preview_url = upload_short_preview(
                                    _pv, config.slug, episode_num, short_idx + 1)
                            _pv.unlink(missing_ok=True)
                        except Exception as _pv_exc:  # noqa: BLE001 — a bonus
                            logger.debug("Short preview skipped: %s", _pv_exc)
                    if _preview_url:
                        result.setdefault("short_preview_urls", []).append(_preview_url)
                    # Dec 20 2026: the network's own copy of the Short, which
                    # the Nerra app plays (engine/short_copy.py). "" on any
                    # failure; the Short is on YouTube either way.
                    _short_copy_url = ""
                    if bool(getattr(config.youtube, "app_short_copy", False)):
                        try:
                            from engine.short_copy import upload_short_copy
                            _short_copy_url = upload_short_copy(
                                this_short_video_path, config.slug,
                                episode_num, short_idx + 1)
                        except Exception as _sc_exc:  # noqa: BLE001 — a bonus
                            logger.debug("Short copy skipped: %s", _sc_exc)
                    if _short_copy_url:
                        result.setdefault("short_copy_urls", []).append(_short_copy_url)
                    try:
                        from engine.youtube_index import record_video as _yt_record
                        _yt_record(
                            video_id=this_upload.video_id,
                            show_slug=getattr(config, "slug", ""),
                            episode=episode_num,
                            kind="short",
                            title=meta.get("title", ""),
                            hook=(this_hook or hook),
                            # A scheduled Short's velocity clock starts when
                            # it goes PUBLIC, not when it uploads — record
                            # the publishAt date so policy vpd math is honest.
                            published=(f"{_publish_at:%Y-%m-%d}"
                                       if _publish_at else f"{today:%Y-%m-%d}"),
                            publish_at=(f"{_publish_at:%Y-%m-%dT%H:%M:%SZ}"
                                        if _publish_at else ""),
                            watch_url=this_upload.watch_url,
                            channel=(getattr(config.youtube, "channel", "en") or "en"),
                            # The arm this Short ACTUALLY shipped —
                            # analytics reads the experiment from here.
                            # Empty for non-participating shows so the
                            # control arm stays same-show, same-channel.
                            variant=(
                                _variant.variant if _ab_on
                                else (_hook_motion.variant
                                      if _hook_motion is not None else "")
                            ),
                            # Which window this Short came from (hook-
                            # first directive) — hook_open | qualified |
                            # filled | legacy_fallback.
                            window=_fill_mode,
                            preview_url=_preview_url,
                            video_url=_short_copy_url,
                            release=_release_arm,
                            pill=_pill_arm,
                            identity=((result.get("shorts_identity_arm") or "")
                                      if short_idx == 0 else ""),
                            pictures=("" if not _short_shots
                                      else "long" if _short_windows else "story"),
                            photos=(len(_short_photos.on)
                                    if _short_photos is not None else 0),
                            index_path=digests_dir / "youtube_videos.json",
                        )
                    except Exception as _exc:
                        logger.debug("video index (short) skipped: %s", _exc)
                    # Shorts never join the PODCAST playlist (YouTube
                    # Music ingests it as the show's podcast — a 35 s
                    # vertical clip in there is a broken "episode").
                    # They join the dedicated Shorts playlist when the
                    # show has one, otherwise no playlist at all.
                    playlist_id = (
                        getattr(config.youtube, "shorts_playlist_id", None) or ""
                    ).strip()
                    if playlist_id:
                        try:
                            add_video_to_playlist(
                                credentials=credentials,
                                video_id=this_upload.video_id,
                                playlist_id=playlist_id,
                            )
                        except Exception as exc:  # pragma: no cover
                            logger.warning(
                                "Playlist add failed for short #%d: %s",
                                short_idx + 1, exc,
                            )
                    # July 18 2026 (operator-approved): channel comment
                    # with the full-episode link - the strongest Shorts->
                    # long funnel placement after the description. Cannot
                    # be pinned via API (operator pins manually); 403 is a
                    # graceful no-op inside post_video_comment.
                    if bool(getattr(config.youtube, "auto_comment", True)):
                        try:
                            from engine.youtube import post_video_comment
                            from engine import funnel as _funnel
                            # A Short's comment is the single strongest
                            # funnel placement after the description, so
                            # it carries its own utm_content \u2014 the long
                            # form URL is a YouTube watch link and stays
                            # untagged (YouTube strips query params from
                            # its own links).
                            _cmt_target = long_url or _funnel.episode_link(
                                _funnel.destination_for(
                                    config, channel=_yt_channel),
                                getattr(config, "slug", ""), episode_num,
                                channel=_yt_channel, kind="short",
                                variant=(_variant.variant if _ab_on else ""),
                                placement=_funnel.PLACEMENT_COMMENT,
                            ) or (config.publishing.rss_link or "")
                            from engine.cadence import episodes_phrase as _cad
                            _cmt = ("\u25b6 Full episode: " + _cmt_target
                                    + "\n\U0001f514 Subscribe for "
                                    + _cad(getattr(config, "slug", ""))
                                    ) if _cmt_target else ""
                            # Oct 17 2026: a Short that goes public before
                            # the long-form waits for it too, so the link in
                            # the comment always works.
                            _cmt_at = max(
                                [t for t in (
                                    _publish_at,
                                    _long_publish_at
                                    if _long_hidden_from(_publish_at) else None,
                                ) if t is not None],
                                default=None)
                            if _cmt and _cmt_at is not None:
                                # Comments can't be posted on a private
                                # (scheduled) video \u2014 queue it; the sweep
                                # (scripts/post_scheduled_short_comments.py)
                                # posts it once the Short is public.
                                from engine.shorts_stagger import queue_comment
                                if queue_comment(
                                        digests_dir,
                                        video_id=this_upload.video_id,
                                        channel=_yt_channel,
                                        text=_cmt,
                                        publish_at=_cmt_at):
                                    result["yt_comments_queued"] = (
                                        int(result.get(
                                            "yt_comments_queued", 0)) + 1)
                            elif _cmt and post_video_comment(
                                    credentials=credentials,
                                    video_id=this_upload.video_id,
                                    text=_cmt):
                                result["yt_comments_posted"] = (
                                    int(result.get("yt_comments_posted", 0))
                                    + 1)
                        except Exception as _exc:  # noqa: BLE001
                            logger.debug("short auto-comment skipped: %s", _exc)
                    # Multi-platform distribution (Instagram Reels / TikTok).
                    # No-op unless config.youtube.multi_platform_enabled; renders
                    # a safe-zone variant + social.json sidecar, optionally hosts
                    # on R2, and posts where credentialed. Best-effort.
                    try:
                        from engine.social_distribution import distribute_short
                        dist = distribute_short(
                            config,
                            audio_path=_src_audio, cover_path=cover_path,
                            work_dir=work_dir, base_name=base_name, short_suffix=suffix,
                            start_offset=this_offset, duration=duration,
                            hook=this_hook or "", show_name=config.name,
                            show_url="https://nerranetwork.com",
                            scene_paths=(
                                short_scene_paths if len(short_scene_paths) >= 2 else None
                            ),
                            subtitles_path=this_srt_path,
                            long_form_url=long_url,
                            short_youtube_url=this_upload.watch_url,
                            show_keywords=getattr(config, "keywords", None),
                            is_ru=(config.slug in ("finansy_prosto", "privet_russian")),
                        )
                        if dist.get("posted"):
                            result.setdefault("social_posted", []).append(dist["posted"])
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "Social distribution #%d failed (non-fatal): %s",
                            short_idx + 1, exc,
                        )

                    # Best-effort cleanup of this Short's MP4 now
                    # that YouTube has the canonical copy. Oct 10 2026: the
                    # first Short is also the show's X post when
                    # publishing.x_post_format is "clip", so it is kept for
                    # step 13, which deletes it once posted.
                    _keep_for_x = (
                        short_idx == 0
                        and _x_on(config, today)
                        and getattr(config.publishing, "x_post_format", "link") == "clip"
                    )
                    # Nov 8 2026: the X copy carries no YouTube furniture.
                    # The Short's red "Subscribe" pill and its SUBSCRIBE end
                    # card point at YouTube's button, which X does not have
                    # (open since the Oct 24 review). It re-renders the same
                    # clip without them; any failure posts the YouTube copy
                    # as before. youtube.x_clip_without_youtube_asks.
                    _x_clean = None
                    if (_keep_for_x and this_short_video_path.exists()
                            and bool(getattr(config.youtube,
                                             "x_clip_without_youtube_asks", False))
                            and (_short_render_kwargs.get("end_card")
                                 or _short_render_kwargs.get("subscribe_pill"))):
                        from engine.video import short_background
                        _x_clean = _render_x_clean_clip(
                            _src_audio, cover_path, work_dir, base_name,
                            _short_render_kwargs,
                            background=short_background(this_short_video_path))
                        result["x_clip_variant"] = (
                            "no_youtube_asks" if _x_clean else "youtube_copy")
                    try:
                        if _keep_for_x and _x_clean:
                            result["x_clip_path"] = str(_x_clean)
                            this_short_video_path.unlink(missing_ok=True)
                        elif _keep_for_x and this_short_video_path.exists():
                            _x_clip = work_dir / f"{base_name}_x_clip.mp4"
                            this_short_video_path.replace(_x_clip)
                            result["x_clip_path"] = str(_x_clip)
                        elif this_short_video_path.exists():
                            this_short_video_path.unlink()
                    except OSError:
                        pass
                except Exception as exc:
                    logger.exception(
                        "YouTube Shorts #%d publish failed: %s",
                        short_idx + 1, exc,
                    )
                    err_type = type(exc).__name__
                    err_msg = str(exc)[:1000]
                    err_status = getattr(exc, "status_code", None) or getattr(
                        getattr(exc, "resp", None), "status", None
                    )
                    short_errors_out.append({
                        "idx": short_idx + 1,
                        "type": err_type,
                        "status": err_status,
                        "message": err_msg,
                    })

            # ---- Aggregate results onto ``result`` ----
            if short_urls_out:
                # Backwards-compat fields (legacy consumers expect a
                # single ``short_url`` / ``short_error``). Plural
                # variants are new and present when len > 1.
                result["short_url"] = short_urls_out[0]
                if multi:
                    result["short_urls"] = short_urls_out
                    result["short_video_ids"] = short_video_ids_out
            result["shorts_count_uploaded"] = len(short_urls_out)
            if _short_variant_results:
                # Recorded on every episode of an enrolled show, including
                # the all-stills days, so the report can tell "control
                # only" apart from "the A/B stopped running".
                result["shorts_ab"] = _shorts_ab.summarize(
                    _short_variant_results
                )
                result["shorts_ab_variants"] = list(_short_variants)
            if short_errors_out:
                result["short_error"] = short_errors_out[0]
                if multi:
                    result["short_errors"] = short_errors_out
        except Exception as exc:
            # Outer try / except that catches setup-stage errors
            # (resolve_shorts_start_offset, plan construction) — the
            # per-Short upload loop already catches and aggregates
            # its own errors, so this rarely fires.
            logger.exception("YouTube Shorts publish failed: %s", exc)
            err_type = type(exc).__name__
            err_msg = str(exc)[:1000]
            err_status = getattr(exc, "status_code", None) or getattr(
                getattr(exc, "resp", None), "status", None
            )
            result["short_error"] = {
                "type": err_type,
                "status": err_status,
                "message": err_msg,
            }

    # Best-effort cleanup of the long-form MP4 (large file; YouTube
    # has the canonical copy now). Per-Short MP4s are cleaned up
    # inside the loop above. Thumbnails are kept on disk for
    # debugging.
    try:
        if long_video_path.exists():
            long_video_path.unlink()
    except OSError:
        pass

    # Visual reuse observability (June 2026). visual_mode is the single
    # dashboard signal for how the episode's imagery was assembled:
    # recap_pool (Sunday reuse) > library_fallback (degraded generation
    # rescued by the gallery) > chapter_schedule / uniform / cover from
    # the long-form plan.
    if recap_pool_used:
        result["visual_mode"] = "recap_pool"
    elif visual_fallback == "library":
        result["visual_mode"] = "library_fallback"
    else:
        result["visual_mode"] = str(_visual_plan.get("mode") or "cover")
    # Visual-era counter (July 31 2026): lets analytics segment
    # retention by render look. Bumped in engine.video whenever the
    # shipped look changes materially.
    from engine.video import RENDER_LOOK_VERSION as _render_look_version
    result["render_look_version"] = int(_render_look_version)
    result["scene_fresh_count"] = len(fresh_long_scenes) + (
        0 if _short_windows else len(fresh_short_scenes))
    # Measure the shorts-only scene saving rather than assuming it: this is
    # 3 fewer paid Grok Imagine images on every such episode.
    result["scene_long_form_produced"] = _long_form_produced
    result["scene_fresh_long_requested"] = _fresh_long_scene_count
    result["scene_library_count"] = (
        scene_library_count + (len(long_scene_paths) + len(short_scene_paths)
                               if recap_pool_used else 0)
    )
    result["broll_clips_used"] = len(_visual_plan.get("broll_clips") or [])
    # Surface the Pexels safety-filter count so the caller can record
    # it as a metric. A spike here is the operator's signal that the
    # show's image_queries / safe_skip_terms need tightening.
    result["pexels_photos_filtered"] = pexels_filtered
    # Grok Imagine cost-tracking. Recorded as a metric so the
    # management dashboard can surface monthly spend on per-episode
    # image generation. Zero when image_provider != grok / hybrid.
    result["grok_image_cost_usd"] = round(grok_image_cost, 4)
    result["grok_images_generated"] = grok_images_generated
    # Delivered source resolution (max / min width across the episode's
    # fresh images). A requested size is not a delivered size — every
    # image before 2026-09-03 arrived at 1280 px wide whatever was asked.
    if grok_image_widths:
        result["grok_image_px_max"] = max(grok_image_widths)
        result["grok_image_px_min"] = min(grok_image_widths)
    if grok_image_lights:
        # The middle picture's mean brightness, 0-255 (youtube.picture_direction).
        result["grok_image_light"] = sorted(grok_image_lights)[len(grok_image_lights) // 2]
    if grok_image_failures:
        result["grok_image_failures"] = grok_image_failures[:5]
    result["image_provider"] = image_provider
    # Grok Video cost tracking (June 2026 experiment). Zero when
    # video_provider != grok.
    result["grok_video_cost_usd"] = round(grok_video_cost, 4)
    if grok_video_failures:
        result["grok_video_failures"] = grok_video_failures[:5]
    result["video_provider"] = video_provider if video_provider == "grok" else ""
    # Gallery (Phase 1) upload outcome. Always surfaced so the
    # dashboard can plot "uploaded N / attempted M (reason=…)" per
    # episode and spot a misconfigured bucket immediately.
    result["gallery_attempted"] = gallery_attempted
    result["gallery_uploaded"] = gallery_uploaded
    if gallery_skipped_reason:
        result["gallery_skipped_reason"] = gallery_skipped_reason
    return result


def _append_youtube_line(teaser: str, extra_context: dict) -> str:
    """Append a "Watch on YouTube" line to the teaser when a URL is available.

    Idempotent — never duplicates the line if the teaser already
    references the URL (e.g. when a YAML ``x_teaser_template`` already
    embedded ``{youtube_url}``).
    """
    yt_url = (extra_context.get("youtube_url") or "").strip()
    if not yt_url:
        return teaser
    if yt_url in teaser:
        return teaser
    return f"{teaser}\n🎬 Watch on YouTube: {yt_url}"


#: The first line of a show's X post on @nerranetwork (Oct 10 2026), so a
#: follower can tell the shows apart in one feed. Shows not listed get the
#: microphone and their name.
_X_LABELS = {
    "omni_view": "📰⚖️ Omni View",
    "fascinating_frontiers": "🚀🌌 Fascinating Frontiers",
    "planetterrian": "🌍🧬 Planetterrian Daily",
    "modern_investing": "📈💰 Modern Investing Techniques",
    "spacex": "🚀 SpaceX Daily",
    "models_agents": "🤖 Models & Agents",
    "unintended_consequences": "🔀 Unintended Consequences",
}


def _x_on(config, today) -> bool:
    """Whether the show posts to X today: ``publishing.x_enabled`` and, when
    set, on or after ``publishing.x_start_date`` (ISO date)."""
    pub = config.publishing
    if not getattr(pub, "x_enabled", False):
        return False
    start = str(getattr(pub, "x_start_date", "") or "").strip()
    return not start or today.isoformat() >= start


def _x_label(config) -> str:
    return _X_LABELS.get(config.slug) or f"🎙️ {config.name}"


def _render_x_only_clip(config, *, final_mp3, cover_path, work_dir, base_name,
                        hook: str = "", transcript_path=None) -> str:
    """Render the episode's opening as a vertical clip for X alone.

    Used when the YouTube policy gives a show no Short today. Same opening
    the hook-first Short uses (the episode opens on its hook at
    ``voice_intro_delay``), the show cover as the background, burned-in
    captions when the transcript has them (X autoplays muted), and no
    "SUBSCRIBE" end card, which is a YouTube call to action. Returns the
    path, or "" when anything fails.
    """
    try:
        from engine.video import build_short_video
        start = float(getattr(config.audio, "voice_intro_delay", 0.0) or 0.0)
        duration = float(getattr(config.youtube, "short_duration_seconds", 0) or 35.0)
        work_dir = Path(work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)
        captions = None
        if transcript_path is not None:
            try:
                from engine.captions import transcript_to_ass_window
                ass = work_dir / f"{base_name}_x_clip.ass"
                transcript_to_ass_window(
                    transcript_path, ass,
                    window_start_seconds=start,
                    window_duration_seconds=duration,
                    audio_offset_seconds=start,
                )
                if ass.exists() and "Dialogue:" in ass.read_text(
                        encoding="utf-8", errors="replace"):
                    captions = ass
            except Exception as exc:  # noqa: BLE001 — captions are a bonus
                logger.info("X clip captions skipped: %s", exc)
        out = work_dir / f"{base_name}_x_clip.mp4"
        build_short_video(
            Path(final_mp3), Path(cover_path), out,
            start_offset=start, duration=duration, hook=hook or None,
            show_name=config.name, subtitles_path=captions, end_card=False,
        )
        if out.exists() and out.stat().st_size > 0:
            logger.info("Rendered an X-only clip (%.0fs): %s", duration, out.name)
            return str(out)
    except Exception as exc:  # noqa: BLE001 — X falls back to the cover
        logger.warning("X-only clip render failed (cover goes instead): %s", exc)
    return ""


def _show_cover_path(config) -> str:
    """The show's cover under assets/covers/, the same lookup the YouTube
    stage uses, or "" when there is none."""
    candidates = [
        PROJECT_ROOT / "assets" / "covers" / f"{config.slug.replace('_', '-')}.jpg",
        PROJECT_ROOT / "assets" / "covers" / f"{config.slug}.jpg",
    ]
    rss_image = getattr(config.publishing, "rss_image", "") or ""
    basename = rss_image.rstrip("/").rsplit("/", 1)[-1]
    if basename:
        candidates.append(PROJECT_ROOT / "assets" / "covers" / basename)
    return next((str(c) for c in candidates if c.exists()), "")


def _x_episode_link(slug: str, episode_num: int) -> str:
    """The episode's blog page, funnel-tagged for the X teaser body.

    Oct 24 2026: every teaser branch below hand-built
    ``https://nerranetwork.com/blog/<slug>/epNNN.html`` with no tag — the
    rule at the top of CLAUDE.md, broken on the one surface @teslashortstime
    posts from — so Oct 10-24's 102 queued posts and the Tesla account's
    daily link produced 1 GA4 session from t.co and no campaign at all.
    ``kind="post"`` is the asset (one X post of one episode);
    ``placement=body`` is the teaser itself, as the cross-promo reply is
    ``reply``.
    """
    from engine import funnel as _funnel
    return _funnel.episode_link(
        f"{_funnel.NETWORK_BASE_URL}/blog/{slug}/ep{int(episode_num):03d}.html",
        slug, int(episode_num),
        channel="en", kind="post",
        source=_funnel.SOURCE_X, medium=_funnel.MEDIUM_SOCIAL,
        placement=_funnel.PLACEMENT_BODY,
    )


def _x_network_link(path: str, slug: str, episode_num: int) -> str:
    """A network page linked from the X teaser body (MIT's performance page)."""
    from engine import funnel as _funnel
    return _funnel.network_link(
        path, slug, int(episode_num), surface="",
        source=_funnel.SOURCE_X, medium=_funnel.MEDIUM_SOCIAL,
        placement=_funnel.PLACEMENT_BODY,
    )


def _build_teaser(config, episode_num: int, today_str: str, extra_context: dict) -> str:
    """Build a short X teaser post for the episode.

    If the YAML config has ``x_teaser_template``, it's used as a format string
    with ``{episode_num}``, ``{today_str}``, and any extra_context keys.  Otherwise,
    falls back to the per-show hardcoded templates below.

    A "🎬 Watch on YouTube: <url>" line is appended when
    ``extra_context["youtube_url"]`` is set (set by the pipeline after
    a successful long-form upload).
    """
    from engine.titles import X_TEASER_TEXT_MAX, X_TEASER_TWO_LINK_TEXT_MAX, clip_words

    # Use YAML template if configured
    template = getattr(config.publishing, "x_teaser_template", "")
    if template:
        fmt_vars = {"episode_num": episode_num, "today_str": today_str, "show_name": config.name}
        fmt_vars.update(extra_context)
        try:
            return _append_youtube_line(template.format(**fmt_vars),
                                        extra_context)
        except (KeyError, IndexError):
            logger.warning("x_teaser_template format failed, falling back to hardcoded")

    slug = config.slug
    if slug == "tesla":
        price_str = ""
        if "price" in extra_context:
            price_str = f" | TSLA ${extra_context['price']}"
        # June 2026: lead with the episode hook (the daily teasers were
        # identical except the date — zero scroll-stopping content) and
        # link straight to the episode's blog post (inline player +
        # show notes) instead of the generic summaries page.
        hook_text = (extra_context.get("hook") or "").strip()
        hook_text = clip_words(hook_text, X_TEASER_TEXT_MAX)
        hook_line = f"{hook_text}\n\n" if hook_text else ""
        teaser = (
            f"🚀⚡ Tesla Shorts Time Ep {episode_num}{price_str}\n\n"
            f"{hook_line}"
            f"🎧 Listen + show notes: "
            f"{_x_episode_link(slug, episode_num)}"
        )
    elif slug in ("omni_view", "fascinating_frontiers", "planetterrian"):
        # June 2026 network pass: these teasers were identical every day
        # except the date ("Episode N: Balanced news perspectives.") and
        # linked the generic summaries page. Lead with the episode hook
        # and link the episode's blog post, keeping each show's emoji
        # identity.
        _branding = {
            "omni_view": "📰⚖️ Omni View",
            "fascinating_frontiers": "🚀🌌 Fascinating Frontiers",
            "planetterrian": "🌍🧬 Planetterrian Daily",
        }
        hook_text = (extra_context.get("hook") or "").strip()
        hook_text = clip_words(hook_text, X_TEASER_TEXT_MAX)
        hook_line = f"{hook_text}\n\n" if hook_text else ""
        teaser = (
            f"{_branding[slug]} Ep {episode_num}\n\n"
            f"{hook_line}"
            f"🎧 Listen + notes: "
            f"{_x_episode_link(slug, episode_num)}"
        )
    elif slug == "modern_investing":
        # June 2026 quality pass: MIT previously fell to the generic
        # fallback — every daily post read identically except the
        # episode number. Lead with the hook, link the episode blog
        # post, and plug the live performance page (the show's most
        # differentiating asset, previously invisible on X).
        hook_text = (extra_context.get("hook") or "").strip()
        hook_text = clip_words(hook_text, X_TEASER_TWO_LINK_TEXT_MAX)
        hook_line = f"{hook_text}\n\n" if hook_text else ""
        teaser = (
            f"📈💰 Modern Investing Techniques Ep {episode_num}\n\n"
            f"{hook_line}"
            f"🎧 Listen + notes: "
            f"{_x_episode_link(slug, episode_num)}\n"
            f"📊 Live portfolio vs NASDAQ: "
            f"{_x_network_link('modern-investing-performance.html', slug, episode_num)}"
        )
    else:
        # Generic fallback (June 2026 network pass): lead with the
        # episode hook + link the episode blog post when available,
        # instead of the date-only post that read identically every day.
        hook_text = (extra_context.get("hook") or "").strip()
        hook_text = clip_words(hook_text, X_TEASER_TEXT_MAX)
        blog_url = ""
        try:
            from generate_html import NETWORK_SHOWS
            if slug in NETWORK_SHOWS:
                blog_url = _x_episode_link(slug, episode_num)
        except Exception:
            blog_url = ""
        if hook_text or blog_url:
            parts = [f"🎙️ {config.name} Ep {episode_num}"]
            if hook_text:
                parts.append(hook_text)
            if blog_url:
                parts.append(f"🎧 Listen + notes: {blog_url}")
            teaser = "\n\n".join(parts)
        else:
            teaser = f"{config.name} Episode {episode_num} — {today_str}"
    return _append_youtube_line(teaser, extra_context)


def _build_cross_promo_reply(config, today, episode_num=None) -> str:
    """Build the cross-promo reply posted under the daily teaser tweet.

    Shape: optional "Follow @handle" line (omitted when the show's YAML
    doesn't set ``publishing.x_handle``) + either a sibling-show plug
    (even days) or a network-discovery surface plug (odd days: gallery,
    blogs, story trackers, data hub, Start Here, Age of AI apply, DP
    club) — both from :mod:`engine.network_promo` — + a UTM-tagged URL.

    Alternating keeps the 280-char budget honest while expanding
    discovery beyond sibling shows. Returns "" when there's nothing
    worth posting. X counts any URL as 23 chars.
    """
    from engine.network_promo import (
        ENGLISH_SHOWS,
        build_surface_x_reply,
        pick_featured_show,
    )

    handle = (getattr(config.publishing, "x_handle", "") or "").strip()
    from engine.cadence import episodes_phrase as _cadence_phrase
    follow_line = (f"Follow {handle} for {_cadence_phrase(config.slug)}."
                   if handle else "")

    # Odd days → website surface (gallery / blogs / trackers / …).
    # Even days → sibling show (legacy behaviour).
    use_surface = (today.toordinal() % 2) == 1
    if use_surface:
        surface_text = build_surface_x_reply(config.slug, today, episode_num)
        if surface_text:
            parts = [p for p in (follow_line, surface_text) if p]
            return "\n\n".join(parts) if follow_line else surface_text

    promo_line = ""
    url = ""
    featured = pick_featured_show(config.slug, today)
    if featured:
        try:
            from generate_html import NETWORK_SHOWS
            show_page = (NETWORK_SHOWS.get(featured) or {}).get("show_page", "")
        except Exception:
            show_page = ""
        name = ENGLISH_SHOWS[featured]["spoken_name"]
        tagline = ENGLISH_SHOWS[featured]["tagline"]
        if show_page:
            # engine.funnel owns every campaign id (CLAUDE.md). The old
            # hand-rolled ``utm_campaign=cross_promo`` did not parse, so
            # every sibling-plug click landed in the funnel report's
            # unattributed bucket. Without an episode number the link ships
            # untagged rather than unparseably tagged.
            if episode_num:
                from engine.funnel import network_link
                url = network_link(
                    show_page, config.slug, int(episode_num),
                    surface=f"sibling_{featured}",
                )
            else:
                url = f"https://nerranetwork.com/{show_page}"
        # Budget: 280 minus follow line, minus the t.co URL (23) + spacing.
        X_URL_LEN = 23
        fixed = len(follow_line) + (2 if follow_line else 0)  # + blank line
        fixed += len(f"More from the Nerra Network: {name} — ")
        fixed += (1 + X_URL_LEN) if url else 0  # newline + t.co URL
        room = 280 - fixed
        if len(tagline) > room:
            tagline = tagline[: max(room - 1, 0)].rstrip() + "…" if room > 10 else ""
        promo_line = f"More from the Nerra Network: {name}"
        if tagline:
            promo_line += f" — {tagline}"

    if not follow_line and not promo_line:
        return ""

    parts = [p for p in (follow_line, promo_line) if p]
    text = "\n\n".join(parts)
    if url:
        text += f"\n{url}"
    return text



# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    arm_pipeline_watchdog()
    args = parse_args()
    try:
        if args.video_phase:
            run_video_phase(args)
        else:
            run(args)
    except KeyboardInterrupt:
        logger.info("Interrupted.")
        sys.exit(1)
    except Exception:
        logger.exception("Pipeline failed")
        sys.exit(1)
