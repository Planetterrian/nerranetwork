#!/usr/bin/env python3
"""Post-interview processing (nerra_voices_post_interview.yml).

Triggered by ``repository_dispatch: interview-complete`` — the Worker
receives the Voximplant hangup webhook, stores the raw payload on the run
row, and dispatches this workflow with the run id.

Steps: pull the recording → durable copies in R2 (/raw/) → leveled mix →
per-channel STT (stereo channels ARE the diarization) → 8 LLM editorial
passes (schema-validated, one retry each) → ``editorial_packages`` row →
Slack ping to Patrick with the review link (gate 1).

Phase 2 co-host (Sept 2026): when Patrick sat in as co-host the run also
carries ``recording_host_url`` / ``recording_mira_url`` (Voximplant
per-leg recordings) and ``local_guest_url`` / ``local_host_url`` (R2
manifest keys of the in-browser recordings). :func:`build_tracks` picks
one clean mono track per speaker — local when its upload is complete,
Voximplant leg otherwise — Whisper runs per track, the transcript is
labelled ``Mira:`` / ``Patrick:`` / ``<Guest>:`` and the mix is
``mix_three``. No host track at all → the original two-track path,
unchanged.

A ``failed`` run (guest never answered) short-circuits: interview marked
missed, reschedule email sent, no-show count incremented (spec §7/§11.7).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import requests

from common import (  # noqa: E402
    OPERATOR_EMAIL, cohost_label, cohost_name, llm, load_prompt, logger,
    new_review_token, notify_operator, package_review_token,
    parse_json_lenient, r2_upload, sb_insert, sb_select,
    sb_update, send_email, show_for,
    guest_links_markdown,
)

sys.path.insert(0, str(Path(__file__).parent))
from address import GUESSED, first_name, guessed, pronoun_rule, written as written_address  # noqa: E402
from audio.local_tracks import (  # noqa: E402
    ROOM_MIN_WINDOWS, ROOM_RESIDUAL_SEC, align_by_sessions, align_to_reference, align_to_room,
    clock_residuals,
    fetch_local_track, gate_to_reference, place_phrases,
    place_at, room_pieces, whole_file_delay,
)
from audio.bleed import strip_bleed  # noqa: E402
from audio.room_tone import fill_gate_holes  # noqa: E402
from audio.mix_tracks import (  # noqa: E402
    duration_seconds, mix_interview, mix_same_clock, mix_three, mix_two,
    split_channels, split_left,
)
from learning import (  # noqa: E402
    guest_feedback, host_formulas, lessons_for_prompt, measure,
    measure_silence,
    parse_transcript, recent_editor_cuts, recent_guest_experience,
    record_relapses, save_grade, save_host_phrases,
    save_metrics, save_proposed_lessons, session_events_summary,
)
import audio_metrics  # noqa: E402
import claims_to_check  # noqa: E402
import room_reader  # noqa: E402
import true_to_the_talk  # noqa: E402
from fire_interviews import is_closing_session  # noqa: E402
from guest_thanks import plan_of  # noqa: E402
from validators.schema_validators import validate_pass_output  # noqa: E402

SHORT_CALL_THRESHOLD_SEC = 10 * 60
LOW_STT_CONFIDENCE = 0.55
REVIEW_BASE = "https://api.nerranetwork.com/voices/admin/review"

EDITORIAL_PASSES = [
    ("01_clean_transcript.txt", "transcript_cleaned"),
    ("02_chapter_markers.txt", "chapter_markers"),
    ("03_episode_notes.txt", "episode_notes"),
    ("04_classify_show_fits.txt", "topical_show_fits"),
    ("05_suggest_clips.txt", "clip_suggestions"),
    ("06_social_copy.txt", "social_copy"),
    ("07_generate_callouts.txt", "cross_show_callouts"),
    ("08_newsletter_draft.txt", "newsletter_draft"),
]
JSON_PASSES = {"chapter_markers", "topical_show_fits", "clip_suggestions",
               "social_copy", "cross_show_callouts"}
#: What strangers read, hear or are shown in the show's own voice. Dec 26 2026:
#: none of it says what nobody has checked (claims_to_check.for_copy).
COPY_PASSES = {"episode_notes", "clip_suggestions", "social_copy",
               "cross_show_callouts", "newsletter_draft"}
#: And what calls the guest he, she or they (address.pronoun_rule, Dec 27 2026).
ABOUT_THE_GUEST = COPY_PASSES | {"chapter_markers"}


def guest_rating_columns(run_id: str) -> dict:
    """The 1-5 the guest gave in the studio as the room ended (Dec 18 2026),
    as the package's survey columns; ``{}`` when they gave none. Read again
    here, not from the run row loaded at the start: the guest answers while
    this job is already running. Never raises."""
    try:
        rows = sb_select("interview_runs", f"id=eq.{run_id}&select=grok_session_log") or []
        given = ((rows[0].get("grok_session_log") or {}) if rows else {}).get("guest_rating") or {}
        rating = int(given.get("rating"))
    except Exception:  # noqa: BLE001  (no rating, or an unreadable one)
        return {}
    if not 1 <= rating <= 5:
        return {}
    out = {"survey_rating": rating,
           "survey_answered_at": given.get("at") or dt.datetime.now(dt.timezone.utc).isoformat()}
    note = str(given.get("note") or "").strip()[:2000]
    if note:
        out["survey_change"] = note
    return out


def _run_row() -> dict:
    run_id = os.environ.get("INTERVIEW_RUN_ID", "").strip()
    if not run_id:
        raise RuntimeError("INTERVIEW_RUN_ID env var is required")
    rows = sb_select("interview_runs", f"id=eq.{run_id}")
    if not rows:
        raise RuntimeError(f"interview_runs row {run_id} not found")
    return rows[0]


def _interview_and_app(run: dict) -> tuple[dict, dict]:
    interview = sb_select("interviews", f"id=eq.{run['interview_id']}")[0]
    app = sb_select("guest_applications",
                    f"id=eq.{interview['application_id']}")[0]
    return interview, app


def _anyone_joined(run: dict) -> bool:
    """Did a guest ever connect? The run row and the room's trace are the record.

    A room with no guest leg produced no recording, so everything downstream
    is meaningless. Absent or unreadable trace counts as "yes" — an empty
    trace is not proof of an empty room, and it is better to try to process a
    real interview and fail loudly than to file one as a no-show.

    Oct 20 2026, Jason Shumard: the room keeps only the last 120 trace lines,
    his 36 minutes with three reconnects wrote more, and the line that said
    he had joined was gone. This read "no guest", filed a real interview as
    a no-show, and emailed him "we didn't manage to connect". The Worker
    stamps ``guest_joined_at`` on the run the moment a guest joins, and that
    column is the first thing asked now; a trace that no longer starts at the
    room opening has been trimmed and is not evidence of an empty room.
    """
    if run.get("guest_joined_at"):
        return True
    trace = run.get("scenario_trace")
    if not isinstance(trace, list) or not trace:
        return True
    first = trace[0] if isinstance(trace[0], dict) else {}
    if not str(first.get("d", "")).startswith("opened"):
        return True
    for event in trace:
        detail = ""
        if isinstance(event, dict):
            detail = str(event.get("d", ""))
        elif isinstance(event, str):
            detail = event
        if "guest" in detail and "joined" in detail:
            return True
    return False


def _subject_line(interview: dict, app: dict) -> str:
    """Oct 8 2026: what the interview was about, in Patrick's gate-1 mail."""
    import html as _h
    from common import interview_subject
    text = interview_subject(interview, app, for_guest=False)
    return f" <em>About:</em> {_h.escape(text)}" if text else ""


def handle_missed(run: dict, interview: dict, app: dict) -> int:
    """Guest didn't answer (spec §7 row 1 + §11.7 no-show policy)."""
    show = show_for(interview, app)
    no_shows = int(interview.get("no_show_count") or 0) + 1
    status = "missed" if no_shows < 2 else "cancelled"
    sb_update("interviews", f"id=eq.{interview['id']}",
              {"status": status, "no_show_count": no_shows})
    if no_shows < 2:
        # Sept 28 2026: the show's own booking page (Nerra Voices guests were
        # sent the Age of AI one), and Mira's own words.
        # Oct 9 2026: common.missed_email picks the page (closing sessions
        # have their own) and never sends an empty link.
        from common import missed_email
        subject, html = missed_email(interview, app, show, first_name(app))
        send_email(app["email"], subject, html, cc_operator=True,
                   cc=[str(app.get("publicist_email") or "")])
        notify_operator(show.slack(
            f"{app['name']} no-show #{no_shows} — reschedule email sent"))
    else:
        sb_update("guest_applications", f"id=eq.{app['id']}", {"status": "lapsed"})
        notify_operator(show.slack(
            f"{app['name']} second no-show — application lapsed"))
    return 0


#: Oct 27 2026 (Elliot Justin): a 73-second session went through the whole
#: pipeline and became an empty editorial package waiting for Patrick's
#: review. An interview session shorter than this is not an interview. (The
#: Worker already reopens the studio for one; this is the second guard, for a
#: run that reaches post-production anyway.) Hellos and closing sessions are
#: short by design and are not held to it.
MIN_INTERVIEW_SEC = 300


def too_short(run: dict, interview: dict) -> bool:
    if (interview.get("session_kind") or "interview") != "interview":
        return False
    if (run.get("session_kind") or "interview") != "interview":
        return False
    try:
        seconds = int(float(run.get("duration_sec")))
    except (TypeError, ValueError):
        return False                 # unknown length: process it and see
    return 0 < seconds < MIN_INTERVIEW_SEC


def write_room_credit(run: dict, interview: dict, show) -> None:
    """Nov 3 2026: the room's credit file (``pipelines/voices/costs.py``) —
    the editorial passes this process ran, the room's Voice Agent minutes,
    its research lookups. ``published`` is false here; the nightly metrics
    builder sets it from ``interviews.status``. Never fails the episode."""
    try:
        import costs
        costs.write_room_credit_file(show, run, interview=interview, published=False)
    except Exception:  # noqa: BLE001
        logger.exception("room credit file failed (non-fatal)")


def handle_too_short(run: dict, interview: dict, app: dict) -> int:
    """No package, no email to the guest: the interview is marked missed and
    Patrick is told, so he can reschedule it himself."""
    show = show_for(interview, app)
    sb_update("interviews", f"id=eq.{interview['id']}", {"status": "missed"})
    # The room ran, so its minutes were spent (Nov 3 2026).
    write_room_credit(run, interview, show)
    notify_operator(show.slack(
        f"{app.get('name') or 'the guest'}'s session lasted {run.get('duration_sec')} seconds, "
        "which is not an interview, so no episode was made and nothing was sent to them. "
        "The interview is marked missed; reschedule it if you'd like."), critical=True)
    logger.info("run %s lasted %ss — too short for an interview, no package",
                run["id"], run.get("duration_sec"))
    return 0


def _ext_of(url: str, default: str = "mp3") -> str:
    # Keep the source container extension: WebRTC recordings are MP4
    # (video + stereo audio), PSTN are MP3. ffmpeg sniffs by content, but
    # a truthful extension keeps R2 keys and tooling honest.
    ext = Path(url.split("?", 1)[0]).suffix.lstrip(".").lower() or default
    return ext if ext in ("mp3", "mp4", "webm", "wav", "m4a") else default


def _download(url: str, dest: Path, timeout: int = 600) -> Path:
    with requests.get(url, stream=True, timeout=timeout) as resp:
        resp.raise_for_status()
        with dest.open("wb") as fh:
            for chunk in resp.iter_content(1 << 16):
                fh.write(chunk)
    return dest


def fetch_recording(run: dict, workdir: Path) -> Path:
    """The guest's Voximplant recording — the one that has the interview on it.

    Sept 14 2026 (John Capobianco). He joined, dropped 50 seconds later, and
    rejoined six minutes after that; the interview then ran for forty minutes.
    Voximplant records each leg separately, so the FIRST leg — the 65-second
    false start — is ``voximplant_record_url`` and the forty minutes are in
    ``extra_guest_record_urls``. This function took the first one, and the
    episode came back with a transcript containing almost none of his answers.
    The first leg is not "the recording"; the longest one is.
    """
    log = run.get("grok_session_log") or {}
    candidates = [run.get("recording_guest_url") or "",   # already in R2 (re-run)
                  log.get("voximplant_record_url") or ""]
    candidates += [u for u in (log.get("extra_guest_record_urls") or []) if u]
    candidates = [u for u in candidates if u]
    if not candidates:
        raise RuntimeError("run has no recording URL — scenario upload failed?")

    best: Path | None = None
    best_seconds = 0.0
    for i, url in enumerate(candidates):
        try:
            leg = _download(url, workdir / f"raw_leg_{i}.{_ext_of(url)}")
        except Exception as err:            # a dead leg URL is not fatal
            logger.warning("guest leg %d did not download: %s", i, err)
            continue
        seconds = duration_seconds(leg)
        logger.info("guest leg %d: %.1fs (%d bytes)", i, seconds, leg.stat().st_size)
        if seconds > best_seconds:
            best, best_seconds = leg, seconds
    if best is None:
        raise RuntimeError("no guest leg recording could be downloaded")
    if len(candidates) > 1:
        logger.info("guest recording: using the longest of %d legs (%.1fs)",
                    len(candidates), best_seconds)
    if best.stat().st_size < 50_000:
        raise RuntimeError(f"recording suspiciously small ({best.stat().st_size} bytes)")
    return best


def fetch_leg_recording(url: str, workdir: Path, name: str) -> Path | None:
    """Best-effort download of a Phase 2 per-leg Voximplant recording
    (host leg / Mira recorder). ``None`` when absent, unreachable or too
    small to be a real track (a host who never joined leaves a stub)."""
    url = (url or "").strip()
    if not url:
        return None
    try:
        path = _download(url, workdir / f"raw_{name}.{_ext_of(url)}")
    except Exception as exc:  # noqa: BLE001 — per-leg tracks are optional
        logger.warning("%s leg recording fetch failed (%s) — fallback", name, exc)
        return None
    if path.stat().st_size < 50_000:
        logger.warning("%s leg recording too small (%d bytes) — ignored",
                       name, path.stat().st_size)
        return None
    return path


def leg_recordings(run: dict, role: str, workdir: Path) -> list[Path]:
    """Every recording of this person's legs, in the order they happened.

    Sept 15 2026 (Adrian Wolfberg). Patrick's connection dropped and came
    back four times in one interview: legs of forty minutes, two minutes,
    six minutes and thirty seconds. Taking the longest keeps him in the
    room for the first forty and deletes him from the rest of his own
    interview. Every leg is real audio of a person talking; they belong in
    the episode, each at the point in the room where it happened.
    """
    log = run.get("grok_session_log") or {}
    urls = [run.get(f"recording_{role}_url") or ""]
    urls += [u for u in (log.get(f"extra_{role}_record_urls") or []) if u]
    out = []
    for i, url in enumerate(u for u in urls if u):
        leg = fetch_leg_recording(url, workdir, f"{role}{i or ''}")
        if leg is None:
            continue
        logger.info("%s leg %d: %.1fs", role, i, duration_seconds(leg))
        out.append(leg)
    return out


def longest_leg_recording(run: dict, role: str, workdir: Path) -> Path | None:
    """The co-host's recording, when he joined more than once.

    Sept 14 2026 (Vincent Rylan). Patrick's connection dropped at 22:12:27
    and came back nine seconds later, which is two legs: thirteen minutes and
    thirty. The run row names the first one, so the co-host would have gone
    missing from the last thirty minutes of his own interview. Same rule as
    the guest's: the longest leg is the recording.
    """
    log = run.get("grok_session_log") or {}
    urls = [run.get(f"recording_{role}_url") or ""]
    urls += [u for u in (log.get(f"extra_{role}_record_urls") or []) if u]
    urls = [u for u in urls if u]
    best, best_seconds = None, 0.0
    for i, url in enumerate(urls):
        leg = fetch_leg_recording(url, workdir, f"{role}{i or ''}")
        if leg is None:
            continue
        seconds = duration_seconds(leg)
        logger.info("%s leg %d: %.1fs", role, i, seconds)
        if seconds > best_seconds:
            best, best_seconds = leg, seconds
    if best is not None and len(urls) > 1:
        logger.info("%s recording: using the longest of %d legs (%.1fs)",
                    role, len(urls), best_seconds)
    return best


# A browser recording is better than a conference leg — 192 kbps against a
# codec, and it is the voice as the microphone heard it. But only if it is
# actually there. John Capobianco's browser uploaded 65 seconds of a
# forty-minute interview (he dropped and rejoined, and the second join
# recorded nothing), and the pipeline still preferred it, which is how an
# episode came back with a transcript missing almost every answer.
COVERAGE_MIN = 0.80


# ...and only if it actually carries a voice rather than a hiss. Sept 27 2026,
# Roddy de la Garza: his browser's recording was a steady noise floor at
# -39 dBFS with his voice three decibels above it, while the room's recording
# of the same leg had a silent floor and his voice 25 dB above it. The
# pipeline preferred the browser take, the levelling lifted the hiss with the
# voice, and Patrick heard distortion under every line of the episode,
# Mira's questions included. The spread between a recording's quiet frames
# and its loud ones is what a usable voice track has and a hiss does not.
MIN_SPREAD_DB = 15.0


def _spread_db(path: Path) -> float | None:
    """Loud-minus-quiet spread of a recording (95th minus 10th percentile of
    its 20 ms levels, first channel), or None if it cannot be read."""
    try:
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(path), "-af", "pan=mono|c0=c0",
             "-ar", "8000", "-f", "f32le", "-"],
            capture_output=True, timeout=900).stdout
    except Exception:  # noqa: BLE001
        return None
    import numpy as np
    x = np.frombuffer(raw, dtype=np.float32)
    n = len(x) // 160
    if n < 500:
        return None
    db = 20 * np.log10(np.sqrt(np.mean(x[:n * 160].reshape(n, 160) ** 2, axis=1)) + 1e-9)
    return float(np.percentile(db, 95) - np.percentile(db, 10))


def _clean_enough(local: Path, reference: Path | None, who: str) -> bool:
    """False when the local take is mostly noise and the room's leg is not."""
    if reference is None:
        return True
    local_spread, ref_spread = _spread_db(local), _spread_db(reference)
    if local_spread is None or ref_spread is None:
        return True
    if local_spread < MIN_SPREAD_DB and ref_spread >= local_spread + 10.0:
        logger.warning("%s: local take spans only %.0f dB between quiet and "
                       "loud (the room's leg spans %.0f) — it is mostly noise; "
                       "using the room's recording", who, local_spread, ref_spread)
        return False
    return True


def _covers(local: Path, reference: Path | None, who: str) -> bool:
    if reference is None:
        return True
    try:
        local_sec, ref_sec = duration_seconds(local), duration_seconds(reference)
    except Exception as err:
        # Unreadable duration is not evidence against the local take; this
        # check exists to catch a short upload, not to gate on ffprobe.
        logger.warning("%s: could not measure coverage (%s) — keeping the "
                       "local take", who, err)
        return True
    if ref_sec <= 0:
        return True
    ratio = local_sec / ref_sec
    if ratio >= COVERAGE_MIN:
        return True
    logger.warning("%s: local take covers only %.0f%% of the leg (%.0fs of "
                   "%.0fs) — using the Voximplant leg instead",
                   who, ratio * 100, local_sec, ref_sec)
    return False


def adopt_orphan_take(run: dict, show, role: str) -> str:
    """Give the pipeline a browser take whose page never sent upload-done.
    Writes the manifest to R2 and onto the run row; returns its key, or ""."""
    if run.get(f"local_{role}_url"):
        return ""
    try:
        from audio.local_tracks import orphan_manifest
        from common import r2_list, r2_put_json
        prefix = show.r2_key("local", run["id"], role) + "/"
        manifest = orphan_manifest(r2_list(prefix), run["id"], role, show.slug)
        if not manifest:
            return ""
        key = prefix + (f"{manifest['sid']}/" if manifest.get("sid") else "") + "manifest.json"
        r2_put_json(key, manifest)
        sb_update("interview_runs", f"id=eq.{run['id']}", {f"local_{role}_url": key})
        run[f"local_{role}_url"] = key
        logger.info("%s: adopted a browser take nobody finalized (%d chunks, %d missing): %s",
                    role, len(manifest["chunks"]), len(manifest["missing"]), key)
        return key
    except Exception:  # noqa: BLE001 — the call audio is still there
        logger.exception("could not adopt an orphan %s take (non-fatal)", role)
        return ""


def join_offsets(run: dict) -> dict:
    """Seconds from the room opening to each leg connecting, in order.

    ``{"guest": [sec, ...], "host": [sec, ...]}``. Mira's agent is created
    with the room, so her offset is 0. These are not when a recorder
    started — Voximplant begins recording a leg seconds after it connects —
    but they say which part of the search space to believe when a leg is
    being placed on the room's clock.
    """
    import datetime as _dt

    def when(stamp):
        try:
            return _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        except Exception:  # noqa: BLE001
            return None

    opened, out = None, {"guest": [], "host": []}
    for event in run.get("scenario_trace") or []:
        if not isinstance(event, dict):
            continue
        at, kind, what = when(event.get("t")), event.get("e"), str(event.get("d", ""))
        if at is None:
            continue
        if opened is None and kind == "room" and what.startswith("opened"):
            opened = at
            continue
        if opened is None or kind != "leg" or " joined" not in what:
            continue
        role = what.split()[0]
        if role in out:
            out[role].append(max(0.0, (at - opened).total_seconds()))
    return out


def mira_session_changes(run: dict) -> list:
    """Seconds from the room opening to every moment one of Mira's Voice
    Agent sessions stopped feeding her recorder: a hand-over at the
    30-minute cap, or a dropped socket before a rescue. Her recorder loses
    room time right after each of these and nowhere else (Nov 4 2026,
    Blaine Mathieu: 20 s at the hand-over, 22 s at the rescue)."""
    import datetime as _dt
    import re as _re

    def when(stamp):
        text = _re.sub(r"\.(\d{1,6})\d*", lambda m: "." + m.group(1).ljust(6, "0"),
                       str(stamp).replace("Z", "+00:00"), count=1)
        try:
            return _dt.datetime.fromisoformat(text)
        except Exception:  # noqa: BLE001
            return None

    opened, out, bridged = None, [], []
    for event in run.get("scenario_trace") or []:
        if not isinstance(event, dict):
            continue
        at, kind, what = when(event.get("t")), event.get("e"), str(event.get("d", ""))
        if at is None:
            continue
        if opened is None and kind == "room" and what.startswith("opened"):
            opened = at
            continue
        if opened is None or kind != "grok":
            continue
        at_sec = round(max(0.0, (at - opened).total_seconds()), 2)
        if what.startswith("connection dropped") or what.startswith("handing over to a fresh session"):
            out.append(at_sec)
        elif _re.match(r"session \d+ bridged", what):
            bridged.append(at_sec)
    # The room keeps a bounded trace and drops its older lines; a change whose
    # own line went is still known by the new session bridging.
    for at_sec in bridged:
        if not any(0.0 <= at_sec - c <= 15.0 for c in out):
            out.append(round(max(0.0, at_sec - 1.5), 2))
    return sorted(out)


def build_tracks(run: dict, raw: Path, workdir: Path,
                 host_raw: Path | None = None,
                 mira_raw: Path | None = None,
                 host_legs: list | None = None) -> dict:
    """One clean 48 kHz mono WAV per speaker (Phase 2 co-host).

    Precedence per speaker:

    * guest — local browser recording (``local_guest_url`` manifest,
      complete) aligned to the Voximplant guest L channel; else that
      channel.
    * host  — local (``local_host_url``) aligned to the Voximplant host
      leg's L channel (or, when the host leg never recorded, to the
      guest's R channel, which carries the host's voice); else the host
      leg L channel; else ``None`` (→ two-track path).
    * mira  — the Voximplant Mira-only recorder (mono, or L of a stereo
      file); else the R channel of the guest recording (Mira + host mix
      in Phase 2, Mira alone before it).

    Returns ``{"guest": Path, "host": Path|None, "mira": Path,
    "sources": {speaker: "local"|"voximplant"|"guest_r"}}``.
    """
    chan_dir = workdir / "channels"
    guest_vox, guest_r = split_channels(raw, chan_dir)
    sources: dict = {}

    # The guest's leg is the clock. Everything else is expected to sit at
    # its own join time minus the guest's — Mira's agent starts with the
    # room, so when a guest joins four minutes late her leg begins four
    # minutes before the reference and has to be trimmed by that much.
    joins = join_offsets(run)
    guest_join = (joins["guest"] or [0.0])[0]

    def expected_delay(role: str, index: int = 0) -> float | None:
        if role == "mira":
            return -guest_join
        legs_at = joins.get(role) or []
        if index >= len(legs_at):
            return None
        return legs_at[index] - guest_join

    guest = None
    local_guest = fetch_local_track(run.get("local_guest_url") or "",
                                    workdir / "local_guest")
    if (local_guest is not None and _covers(local_guest, guest_vox, "guest")
            and _clean_enough(local_guest, guest_vox, "guest")):
        guest = place_local_take(local_guest, guest_vox, guest_r, workdir / "aligned")
        if guest is not None:
            sources["guest"] = "local"
    if guest is None:
        guest, sources["guest"] = guest_vox, "voximplant"

    # A co-host who drops and rejoins has one recording per leg. Each is
    # real audio of a person talking and each belongs at the point in the
    # room where it happened, so they are placed on the room's clock by
    # measurement and laid over one another. Taking the longest (which is
    # what this did until Sept 15 2026) silently deleted Patrick from the
    # last seven minutes of the Wolfberg interview.
    legs = [leg for leg in (host_legs or ([host_raw] if host_raw else [])) if leg]
    host_vox, host_delay, host_windows = None, 0.0, 0
    # A leg whose recorder lost time part-way through is placed in pieces;
    # the pieces are recorded so the review can see it happened.
    pieces: dict = {}
    if legs:
        placed, recorder_lag, unmeasured = [], None, []
        for i, leg in enumerate(legs):
            mono = split_left(leg, chan_dir / f"host_leg{i}.wav")
            expect = expected_delay("host", i)
            leg_pieces: list = []
            shifted, delay, windows = align_to_room(
                mono, guest_r, workdir / "room", expected=expect,
                pieces_out=leg_pieces)
            if len(leg_pieces) > 1:
                pieces.setdefault("host", []).extend(leg_pieces)
            if i == 0:
                host_delay, host_windows = delay, windows
            if windows and expect is not None and recorder_lag is None:
                # How long after this leg connected its recorder started.
                # The same machinery records every leg, so this holds for
                # the ones too short to measure for themselves.
                recorder_lag = delay - expect
                logger.info("host recorder lag measured at %+.2fs", recorder_lag)
            if not windows:
                logger.warning("host leg %d did not correlate with the room",
                               i)
                unmeasured.append((i, mono, expect))
                continue
            logger.info("host leg %d placed at %+.2fs", i, delay)
            placed.append(shifted)
        for i, mono, expect in unmeasured:
            if recorder_lag is None or expect is None:
                logger.warning("host leg %d left out — nothing to place it by", i)
                continue
            at = expect + recorder_lag
            logger.info("host leg %d placed at %+.2fs from the measured "
                        "recorder lag", i, at)
            placed.append(place_at(mono, at, workdir / "room"))
        host_vox = (mix_same_clock(placed, chan_dir / "host.wav")
                    if len(placed) > 1 else (placed[0] if placed else None))
        if host_vox is not None and len(legs) > 1:
            logger.info("host: stitched %d legs of %d", len(placed), len(legs))
    host = None
    local_host = fetch_local_track(run.get("local_host_url") or "",
                                   workdir / "local_host")
    if local_host is not None and _covers(local_host, host_vox or guest_r, "host"):
        host = align_to_reference(local_host, host_vox or guest_r,
                                  workdir / "aligned")
        sources["host"] = "local"
    if host is None and host_vox is not None:
        host, sources["host"] = host_vox, "voximplant"

    if mira_raw is not None:
        mira, sources["mira"] = split_left(mira_raw, chan_dir / "mira_leg.wav"), "voximplant"
    else:
        mira, sources["mira"] = guest_r, "guest_r"

    # Put everyone on one clock before anything is mixed or transcribed.
    # Each leg's recorder starts when Voximplant starts recording it, which
    # is neither the room opening nor the person's join: in the Dan Perra
    # interview the co-host's recording began at 17.2 s and Mira's at 16.4 s,
    # and both were laid into the mix from zero. The guest's right channel
    # is the room as the guest heard it, so it is the clock everything else
    # is measured against. The guest's own track is already on it.
    alignment: dict = {"guest": 0.0}
    unaligned: list = []
    # The host's legs were placed in the room above, so the track that came
    # out of that is already on the clock. Measuring it a second time
    # against an expectation it has already been moved by finds nothing and
    # reports a placed track as unplaced, which is exactly what the Wolfberg
    # re-run did (Sept 16 2026): Mira landed at -233.69s and the co-host,
    # correctly stitched, came back flagged. A local browser take is a
    # different file and does still need placing.
    if host is not None and sources.get("host") == "voximplant":
        alignment["host"] = round(host_delay, 2)
        if host_windows < ROOM_MIN_WINDOWS:
            unaligned.append("host")
        roles = ("mira",)
    else:
        roles = ("host", "mira")
    for role in roles:
        track = host if role == "host" else mira
        if track is None or track == guest_r:
            alignment[role] = 0.0
            continue
        expect = host_delay if role == "host" and host_windows else expected_delay(role)
        role_pieces: list = []
        placed = None
        # Nov 4 2026 (Blaine Mathieu): her recorder loses time at every
        # session change, so it is placed in the pieces the room's trace says
        # it was made in, and checked in short windows. The blind search is
        # what is left when that cannot be done.
        changes = ([c - guest_join for c in mira_session_changes(run)]
                   if role == "mira" and sources.get("mira") == "voximplant" else [])
        if changes:
            placed = align_by_sessions(track, guest_r, workdir / "room", changes,
                                       expected=expect,
                                       # The guest's right channel is Mira alone
                                       # only when nobody else was in the room.
                                       fill_gaps=host is None,
                                       pieces_out=role_pieces)
        if placed is not None:
            shifted, delay, windows = placed
        else:
            role_pieces = []
            shifted, delay, windows = align_to_room(track, guest_r, workdir / "room",
                                                    expected=expect,
                                                    pieces_out=role_pieces)
            # The blind search's own check is as coarse as its search; a
            # track it passed must also hold in short windows.
            if role == "mira" and windows >= ROOM_MIN_WINDOWS and changes:
                off = clock_residuals(shifted, guest_r, workdir / "room")
                if off:
                    logger.warning("mira: off the clock in short windows after the "
                                   "blind search: %s", off[:6])
                    windows = 0
        if len(role_pieces) > 1:
            pieces[role] = role_pieces
        alignment[role] = delay
        if windows < ROOM_MIN_WINDOWS:
            unaligned.append(role)
        if role == "host":
            host = shifted
        else:
            mira = shifted

    logger.info("tracks: %s; room alignment: %s", sources,
                {k: round(v, 2) for k, v in alignment.items()})

    # Everyone is on one clock now, so each person's own microphone can be
    # relieved of what it picked up of the others. Sheldon Poon's laptop
    # heard Mira through his speakers (Sept 17 2026); left in, that is her
    # question twice in the mix and her lines in his transcript. The
    # guest's R channel carries everything the guest heard, which makes it
    # the reference for the guest's mic; the co-host's own voice is in that
    # channel too, so his mic is measured against Mira and the guest only.
    bleed: dict = {}
    if "guest" not in unaligned:
        guest, bleed["guest"] = strip_bleed(
            guest, [mira, host, guest_r],
            workdir / "bleed", "guest")
    if host is not None and "host" not in unaligned:
        host, bleed["host"] = strip_bleed(host, [mira, guest], workdir / "bleed",
                                          "host")
    return {"guest": guest, "host": host, "mira": mira, "sources": sources,
            "alignment": alignment, "unaligned": unaligned, "pieces": pieces,
            "bleed": bleed}


def place_local_take(local: Path, reference: Path, heard: Path | None,
                     workdir: Path) -> Path | None:
    """The guest's browser take on their call leg's clock, or None when it
    cannot be put there and checked.

    Oct 19 2026, Jon Cheney. The take was placed by ``align_to_reference``,
    one sixty-second window at the head of the leg, where he had said
    almost nothing. It took a 0.2 correlation at +21.9 s and trimmed that
    off a take that had been on the leg's clock to a tenth of a second.
    Every answer then sat twenty-two seconds before its question: in the
    mix the guest reviews, in the transcript, and in the grade, which read
    the result as nineteen interruptions and fourteen repeated questions
    and marked three standing rules broken. Thor Hesselberg's and Cory
    O'Daniel's tapes show the same shape.

    So the take is measured across the whole leg (``whole_file_delay``),
    refined and verified window by window (``align_to_room``), placed
    phrase by phrase, and then checked once more where it will be used. A
    take that fails any of that is not used: the leg's own audio is thinner,
    but it is in the right place, and a wrong place is the worst thing a
    recording can be.
    """
    expected, strength = whole_file_delay(local, reference, workdir)
    logger.info("guest take: whole-file delay %+.2fs (corr %.2f)", expected, strength)
    placed, delay, windows = align_to_room(local, reference, workdir, expected=expected)
    if windows < 1:
        logger.warning("guest take: could not be placed on the leg's clock "
                       "(estimate %+.2fs) — using the call leg instead", expected)
        return None
    logger.info("guest take: on the leg's clock at %+.2fs (%d windows)", delay, windows)
    guest = placed
    # Oct 7 2026: one offset leaves phrases up to half a second off the
    # room, and a take without echo cancellation carries the room; see
    # local_tracks.place_phrases / gate_to_reference.
    try:
        guest, phrases = place_phrases(guest, reference, workdir / "guest_placed.wav")
        guest, kept = gate_to_reference(guest, reference, workdir / "guest_gated.wav",
                                        heard_wav=heard)
        logger.info("guest take placed %s and gated %s", phrases, kept)
    except Exception:  # noqa: BLE001 — the single-offset take still stands
        logger.exception("phrase placement failed; keeping the single-offset take")
    if not take_on_clock(guest, reference, workdir):
        logger.warning("guest take: off the leg's clock after placement — "
                       "using the call leg instead")
        return None
    return guest


def take_on_clock(track: Path, reference: Path, workdir: Path) -> bool:
    """Does ``track`` sit on ``reference``'s clock, everywhere it can be
    measured? The last check before a browser take replaces the call leg."""
    try:
        check = room_pieces(track, reference, workdir / "check", expected=0.0, span=30.0)
    except Exception:  # noqa: BLE001 — an unmeasurable take is not a placed take
        logger.exception("guest take: final clock check failed")
        return False
    if not check:
        return False
    off = [p for p in check if abs(float(p.get("delay") or 0.0)) > ROOM_RESIDUAL_SEC]
    if off:
        logger.warning("guest take: %s", ", ".join(
            f"{p['from']:.0f}-{p['to']:.0f}s at {p['delay']:+.2f}s" for p in off))
        return False
    return True


def build_leg_local(guest: Path, raw: Path, out: Path) -> Path:
    """The guest's leg as a stereo file with their own take on the left.

    Oct 7 2026, Scott Pulcini. When Mira's track cannot be placed on the
    room's clock, the edit is cut from the guest's leg recording (left: their
    microphone through the call, right: the room as they heard it), and that
    path never looked at the guest's own browser take: his episode was
    assembled twice from the call audio while a cleaner recording of him sat
    on the run row. The take is placed and gated on the guest leg's clock, so
    it can stand in for the left side as it is. The right side is decoded
    straight from the leg recording to 24-bit, because the declicker crawls
    on audio that has been rounded to 16 bits (150 s per 10 s of Vincent
    Rylan's, against 4 s from the same audio unrounded).

    Oct 22 2026, Stan Lewis: the take's gated stretches are digital
    silence, and on a noisy microphone the background then switches on and
    off under every phrase. The edit bed gets the speaker's own room tone
    in those holes (``audio.room_tone``); the processed tracks keep theirs.
    """
    try:
        guest, toned = fill_gate_holes(guest, out.with_name(out.stem + "_toned.wav"))
        logger.info("leg file: room tone in the gate's holes %s", toned)
    except Exception:  # noqa: BLE001 — holes are better than no leg file
        logger.exception("room tone fill failed (non-fatal); using the gated take")
    subprocess.run(
        ["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(guest), "-i", str(raw),
         "-filter_complex",
         "[0:a]aformat=sample_fmts=s32:sample_rates=48000:channel_layouts=mono[l];"
         "[1:a]pan=mono|c0=c1,aresample=48000,aformat=sample_fmts=s32[r];"
         "[l][r]join=inputs=2:channel_layout=stereo[a]",
         "-map", "[a]", "-c:a", "flac", "-sample_fmt", "s32", str(out)],
        check=True, capture_output=True, timeout=1800)
    return out


def has_video_stream(path: Path) -> bool:
    """True when the recording contains a video stream (WebRTC guest camera)."""
    try:
        import subprocess
        out = subprocess.run(
            ["ffprobe", "-v", "quiet", "-select_streams", "v",
             "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)],
            check=True, capture_output=True, text=True, timeout=120,
        )
        return "video" in out.stdout
    except Exception:  # noqa: BLE001 — video detection is best-effort
        return False


def room_offsets(run: dict, durations: dict | None = None) -> dict:
    """Seconds between the room opening and each track's recording starting.

    Every per-speaker recording starts when that person's leg connects, not
    when the room opened. Merging them on their own clocks puts a guest who
    joined five minutes late five minutes early in the transcript — which is
    exactly what happened to the Hogan Shrum episode (Sept 12 2026): Mira
    appeared to ask her opening question minutes after he had answered it.

    A speaker can join more than once, and then the FIRST join is the wrong
    answer. John Capobianco (Sept 14 2026) joined, dropped, and rejoined
    seven minutes later; the recording we use is the second leg, so anchoring
    it to his first join put every answer seven minutes ahead of its
    question. Pass ``durations`` — ``{"guest": seconds, ...}`` for the tracks
    actually being merged — and each role is anchored to the join whose
    time in the room best matches the recording in hand.

    Returns {"guest": sec, "host": sec, "mira": sec}; missing roles are 0.
    """
    import datetime as _dt

    import re as _re

    def when(stamp):
        # Nov 4 2026: the room writes one-digit fractions ("00:26:57.7Z"),
        # which fromisoformat accepts only from Python 3.11; on an older
        # interpreter every offset silently became 0.0. Pad the fraction.
        text = _re.sub(r"\.(\d{1,6})\d*", lambda m: "." + m.group(1).ljust(6, "0"),
                       str(stamp).replace("Z", "+00:00"), count=1)
        try:
            return _dt.datetime.fromisoformat(text)
        except Exception:  # noqa: BLE001
            return None

    trace = run.get("scenario_trace") or []
    opened = None
    out = {"guest": 0.0, "host": 0.0, "mira": 0.0}
    # Every (role, join_offset, leave_offset) the room saw, in order.
    spans: dict[str, list[list]] = {"guest": [], "host": []}
    for event in trace:
        if not isinstance(event, dict):
            continue
        at, kind, what = when(event.get("t")), event.get("e"), str(event.get("d", ""))
        if at is None:
            continue
        if opened is None and kind == "room" and what.startswith("opened"):
            opened = at
            continue
        if opened is None:
            continue
        delta = max(0.0, (at - opened).total_seconds())
        if kind == "leg" and " joined" in what:
            role = what.split()[0]
            if role in spans:
                spans[role].append([delta, None])
        elif kind == "leg" and " left" in what:
            role = what.split()[0]
            for span in reversed(spans.get(role, [])):
                if span[1] is None:
                    span[1] = delta
                    break
        elif kind == "grok" and "bridged" in what and out["mira"] == 0.0:
            out["mira"] = delta

    room_end = max([s[1] for r in spans.values() for s in r if s[1] is not None] or [0.0])
    for role, joins in spans.items():
        if not joins:
            continue
        want = (durations or {}).get(role)
        if want:
            # The join whose time in the room looks like the file we hold.
            def _fit(span):
                left = span[1] if span[1] is not None else room_end
                return abs((left - span[0]) - want)
            best = min(joins, key=_fit)
        else:
            best = joins[0]
        out[role] = best[0]
    return out


# Whisper invents speech in silence. Each speaker's track is mostly silence —
# it is one microphone in a three-way conversation — and the model fills those
# stretches with its most common short utterances. John Capobianco's episode
# transcript carries 47 lines reading only "You" and Vincent Rylan's has "You"
# and "Thank you" every thirty seconds through passages where that person said
# nothing at all. It is cosmetic in the audio and not cosmetic at all in the
# transcript a guest is asked to approve at gate 2.
_GHOSTS = {
    "you", "thank you", "thank you.", "thanks", "bye", "bye.", "okay", "ok",
    "yeah", "mm", "mhm", "hmm", "uh", "um", "so", ".", "...", "，", "。",
    "thank you for watching", "thanks for watching", "you.", "the",
}
# A real short word is spoken; a hallucinated one is inferred from silence, and
# the model is much less sure of it. Below this the segment has to earn its
# place by being longer than a reflex.
_GHOST_LOGPROB = -0.55
_GHOST_MAX_WORDS = 3


def _is_hallucination(seg: dict, text: str) -> bool:
    words = text.split()
    if len(words) > _GHOST_MAX_WORDS:
        return False
    stripped = text.strip().strip(".,!?").lower()
    if stripped not in _GHOSTS:
        return False
    # Whisper's own uncertainty is the tell. A guest really saying "thank you"
    # scores well; the same words conjured out of room tone do not.
    logprob = seg.get("avg_logprob")
    if logprob is not None and float(logprob) > _GHOST_LOGPROB:
        return False
    no_speech = seg.get("no_speech_prob")
    if no_speech is not None and float(no_speech) > 0.5:
        return True
    return logprob is None or float(logprob) <= _GHOST_LOGPROB


# Whisper on a track that is mostly silence does not only invent "you" and
# "thank you" — it also repeats the last real thing that speaker said, at a
# steady cadence, for as long as the silence lasts. Dan Perra's transcript
# (Sept 15 2026) had Patrick saying "Hey, Dan." at 01:20, 01:50 and 02:20
# while he sat quietly listening. A phrase this short, repeated by the same
# speaker with nothing else from them in between, is the echo of the first
# one, not a person saying it again.
_ECHO_MAX_WORDS = 6
_ECHO_MIN_REPEATS = 2


def _drop_echoes(segments: list[tuple[float, str, str]],
                 ) -> list[tuple[float, str, str]]:
    """Remove a short line a speaker appears to repeat into their own
    silence. The first occurrence always survives."""
    counts: dict[tuple[str, str], int] = {}
    last_said: dict[str, str] = {}
    repeated: set[tuple[str, str]] = set()
    for _start, label, text in segments:
        key = (label, text.strip().lower())
        if len(text.split()) > _ECHO_MAX_WORDS:
            last_said[label] = key[1]
            continue
        if last_said.get(label) == key[1]:
            counts[key] = counts.get(key, 0) + 1
            if counts[key] >= _ECHO_MIN_REPEATS:
                repeated.add(key)
        else:
            counts[key] = 0
        last_said[label] = key[1]
    if not repeated:
        return segments
    kept: list[tuple[float, str, str]] = []
    seen: set[tuple[str, str]] = set()
    for start, label, text in segments:
        key = (label, text.strip().lower())
        if key in repeated:
            if key in seen:
                continue
            seen.add(key)
        kept.append((start, label, text))
    logger.info("dropped repeated ghost line(s): %s",
                sorted({t for _l, t in repeated}))
    return kept


def diarized_tracks(tracks: list[tuple[str, Path]], workdir: Path,
                    header: str = "", offsets: dict | None = None,
                    words_out: dict | None = None) -> tuple[str, float]:
    """Whisper each (label, mono wav) track and merge the segments by
    start time into ``[MM:SS] <label>: text`` lines. The tracks ARE the
    diarization. ``offsets`` maps a label to the seconds between the room
    opening and that track's recording starting, so everyone lands on one
    clock. Returns (transcript, mean segment confidence 0..1).

    Oct 21 2026: ``words_out`` (label -> Whisper word dicts on the room
    clock) collects the per-word timestamps the same pass already produces,
    so the audio metrics (``audio_metrics.measure_audio``) read the tape
    rather than estimating from the transcript's line starts."""
    from engine.transcripts import generate_transcript, load_whisper_audio
    import heard_words
    merged: list[tuple[float, str, str]] = []
    confidences: list[float] = []
    offsets = offsets or {}
    for label, wav in tracks:
        shift = float(offsets.get(label, 0.0))
        slug = "".join(c if c.isalnum() else "_" for c in label.lower())
        result = generate_transcript(
            wav, workdir / "transcripts", f"{slug}_track",
            model_size="small", language="en",
        )
        if result is None:
            raise RuntimeError(
                f"transcription failed for the {label} track "
                "(faster-whisper unavailable or audio unreadable)"
            )
        data = json.loads(result.json_path.read_text(encoding="utf-8"))
        segments = [seg for seg in data.get("segments", [])
                    if (seg.get("text") or "").strip()
                    and not _is_hallucination(seg, seg["text"].strip())]
        # Dec 27 2026: a sentence said after a long silence can come back
        # stamped before it; the track says where it was said.
        moved = heard_words.place(segments, load_whisper_audio(wav))
        if moved:
            logger.info("%d passage(s) of one track put back where they were said", moved)
        for seg in segments:
            for at, part in split_on_pauses(seg):
                merged.append((at + shift, label, part))
            if words_out is not None:
                bucket = words_out.setdefault(label, [])
                for w in seg.get("words") or []:
                    try:
                        bucket.append({"start": float(w.get("start")) + shift,
                                       "end": float(w.get("end")) + shift,
                                       "word": str(w.get("word") or "").strip()})
                    except (TypeError, ValueError, AttributeError):
                        continue
            # faster-whisper avg_logprob ≈ log-confidence; map to 0..1-ish.
            if "avg_logprob" in seg:
                confidences.append(
                    max(0.0, min(1.0, 1.0 + float(seg["avg_logprob"]))))
    merged.sort(key=lambda s: s[0])
    merged = _drop_echoes(merged)
    merged = tidy_lines(merged)
    lines = [f"[{int(s // 60):02d}:{int(s % 60):02d}] {label}: {text}"
             for s, label, text in merged]
    if header:
        lines.insert(0, header)
    mean_conf = sum(confidences) / len(confidences) if confidences else 1.0
    return "\n".join(lines), mean_conf


# Oct 27 2026, Glenn Broder. Whisper is run on each speaker's track alone, and
# on the guest's track the stretch where Mira was talking is silence, so one
# Whisper segment often runs straight across her turn: "...from that point on I
# was hooked. The amount of money that the" (before her question) and
# "governments were actually going to invest" (after it) came back as one
# line stamped before she spoke. Merged by segment start, the transcript had
# her cutting him off mid-sentence in 21 of her 37 turns, when the call
# recording shows she waited about four seconds every time. A segment is
# split wherever the speaker stops for longer than this, using the word
# timings the same pass already produces, before the speakers are merged.
SPLIT_PAUSE_SEC = 1.5


def split_on_pauses(seg: dict, pause: float = SPLIT_PAUSE_SEC) -> list[tuple[float, str]]:
    """``[(start, text)]`` for one Whisper segment, split at every silence
    between two words longer than ``pause``. A segment without word timings
    comes back whole."""
    text = (seg.get("text") or "").strip()
    words = [w for w in (seg.get("words") or [])
             if isinstance(w, dict) and w.get("start") is not None and w.get("end") is not None
             and str(w.get("word") or "").strip()]
    if len(words) < 2:
        return [(float(seg.get("start", 0.0)), text)]
    parts: list[tuple[float, str]] = []
    cur = [words[0]]
    for prev, w in zip(words, words[1:]):
        try:
            gap = float(w["start"]) - float(prev["end"])
        except (TypeError, ValueError):
            gap = 0.0
        if gap > pause:
            parts.append(cur)
            cur = [w]
        else:
            cur.append(w)
    parts.append(cur)
    if len(parts) == 1:
        return [(float(seg.get("start", 0.0)), text)]
    # Oct 29 2026, Michael Kamins: the transcript JSON stores every word
    # stripped ("Great.", "I'm"), and joining them with nothing between gave
    # his transcript "That'sareallysolidquestion.Ithinkovermycareer" on
    # every line that was split here: 47 of them, in the transcript he is
    # asked to approve. Each part is cut out of the segment's own text, which
    # has Whisper's spacing ("self-rated", "P&L", "0.3%"); only if a word
    # cannot be found there are the words joined with spaces.
    spans = _word_spans(text, [str(w.get("word") or "").strip() for w in words])
    out = []
    at = 0
    for chunk in parts:
        n = len(chunk)
        if spans is not None:
            said = text[spans[at][0]:spans[at + n - 1][1]]
        else:
            said = " ".join(str(w.get("word") or "").strip() for w in chunk)
        at += n
        said = " ".join(said.split())
        if said:
            out.append((float(chunk[0]["start"]), said))
    return out or [(float(seg.get("start", 0.0)), text)]


def _word_spans(text: str, words: list[str]) -> list[tuple[int, int]] | None:
    """Where each word sits in ``text``, in order, or None when one is not
    found (the word list and the text disagree)."""
    spans, pos = [], 0
    for w in words:
        i = text.find(w, pos)
        if i < 0:
            return None
        spans.append((i, i + len(w)))
        pos = i + len(w)
    return spans


# Splitting at pauses leaves the odd stub: Whisper's segment boundaries fall
# mid-sentence ("Well, I" / "actually started to get very involved"), and a
# word or two can land on the wrong side of the other speaker's turn ("If" /
# her question / "I could interview anybody"). These rejoin them, and keep a
# line short enough that the review page can still cut inside an answer.
TIDY_JOIN_SEC = 3.0
TIDY_STUB_WORDS = 3
TIDY_REACH_SEC = 20.0
TIDY_MAX_CHARS = 280
_ENDS_SENTENCE = re.compile(r"[.?!\u2026]['\"\u201d)]*$")


def tidy_lines(lines: list[tuple[float, str, str]]) -> list[tuple[float, str, str]]:
    """Rejoin a speaker's line to their next one when it was cut mid-sentence:
    the next line follows within ``TIDY_JOIN_SEC`` with nobody between and
    either starts in lower case or this line is a stub of a few words; and a
    stub of ``TIDY_STUB_WORDS`` or fewer with someone else's line after it
    moves to the start of the same speaker's next line, if that comes within
    ``TIDY_REACH_SEC``. Lines never grow past ``TIDY_MAX_CHARS``."""
    out = [list(x) for x in lines]
    i = 0
    while i < len(out) - 1:
        at, who, text = out[i]
        words = text.split()
        unfinished = not _ENDS_SENTENCE.search(text.strip())
        nxt = out[i + 1]
        if (nxt[1] == who and unfinished and nxt[0] - at <= TIDY_JOIN_SEC + len(words) * 0.6
                and (nxt[2][:1].islower() or len(words) <= TIDY_STUB_WORDS)
                and len(text) + len(nxt[2]) < TIDY_MAX_CHARS):
            out[i][2] = (text + " " + nxt[2]).strip()
            del out[i + 1]
            continue
        if nxt[1] != who and unfinished and 0 < len(words) <= TIDY_STUB_WORDS:
            # Oct 28 2026, Michael Kamins: this loop used ``for ... else`` and
            # a stub whose speaker did not come back within the reach left the
            # loop by ``break``, which skipped the ``else`` that moves on, so
            # the same line was looked at forever. Post-production hung right
            # after the transcripts twice, until GitHub stopped it at two
            # hours. Every pass now either removes a line or moves on.
            moved = False
            for j in range(i + 1, len(out)):
                if out[j][0] - at > TIDY_REACH_SEC:
                    break
                if out[j][1] == who:
                    out[j][2] = (text + " " + out[j][2]).strip()
                    del out[i]
                    moved = True
                    break
            if not moved:
                i += 1
            continue
        i += 1
    return [tuple(x) for x in out]


def diarized_transcript(raw: Path, workdir: Path) -> tuple[str, float]:
    """Per-channel Whisper transcription; the stereo channels ARE the
    diarization (guest left, Mira right — VoxEngine recorder convention).
    Returns (labeled merged transcript, mean segment confidence 0..1).
    The pre-Phase-2 two-track path — labels stay ``GUEST`` / ``MIRA``."""
    guest_wav, mira_wav = split_channels(raw, workdir / "channels")
    return diarized_tracks([("GUEST", guest_wav), ("MIRA", mira_wav)], workdir)


def _guest_label(app: dict) -> str:
    """What the transcript calls the guest: "Dr. Wolfberg" when they hold a
    doctorate, their first name otherwise (pipelines/voices/address.py)."""
    return written_address(app) or "Guest"


def speakers_header(app: dict) -> str:
    return (f"Speakers: Mira (AI host), {cohost_label()} (co-host), "
            f"{_guest_label(app)} (guest)")


def _track_durations(tracks: dict) -> dict:
    """How long each speaker's file is — the evidence room_offsets uses to
    tell which of that person's joins the file came from."""
    out = {}
    for role in ("guest", "host", "mira"):
        path = tracks.get(role)
        if not path:
            continue
        try:
            out[role] = duration_seconds(path)
        except Exception:  # noqa: BLE001
            pass
    return out


def diarized_transcript_three(tracks: dict, app: dict, workdir: Path,
                              run: dict | None = None,
                              words_out: dict | None = None) -> tuple[str, float]:
    """Phase 2: per-speaker tracks → ``Mira:`` / ``Patrick:`` / ``<Guest>:``
    labelled transcript with the speakers header line on top."""
    labelled = [("Mira", tracks["mira"]), (cohost_label(), tracks["host"]),
                (_guest_label(app), tracks["guest"])]
    # build_tracks has already shifted every track onto the guest leg's
    # clock by measurement, so there is nothing left to offset. Before that
    # (Sept 15 2026) this used join timestamps, which are not when a
    # recorder starts: Dan Perra's transcript had Mira reacting to things
    # he had not said yet.
    if tracks.get("alignment") is None:
        by_role = room_offsets(run or {}, _track_durations(tracks))
        offsets = {"Mira": by_role["mira"], cohost_label(): by_role["host"],
                   _guest_label(app): by_role["guest"]}
    else:
        offsets = {"Mira": 0.0, cohost_label(): 0.0, _guest_label(app): 0.0}
    return diarized_tracks(labelled, workdir, header=speakers_header(app),
                           offsets=offsets, words_out=words_out)


_ECHO_SAME_RATIO = 0.75      # how alike two lines must be to be one line twice
_ECHO_WINDOW_SEC = 8.0       # how far apart the echo can land from the original


def _words_in_order(candidate: str, said: str) -> float:
    """The share of ``candidate``'s words that ``said`` has in the same order
    (longest common subsequence of words over the candidate's length)."""
    a, b = candidate.split(), said.split()
    if not a:
        return 0.0
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b):
            cur.append(prev[j] + 1 if x == y else max(prev[j + 1], cur[j]))
        prev = cur
    return prev[-1] / len(a)


def strip_echo_lines(transcript: str, host_label: str = "Mira") -> tuple[str, int]:
    """Take the host's own words out of everyone else's lines.

    Sept 21 2026, Sameer Ranjan. The studio records the guest's microphone
    with echo cancellation deliberately OFF, because the point of that track
    is fidelity — so a guest without headphones records Mira coming back out
    of their own speakers. The bleed gate mutes most of it, but whatever
    survives is transcribed and attributed to the guest, and his transcript
    opened with him saying "I'm the AI age of 8", "Nothing goes live" and
    "Where are you calling from?" — all of them hers.

    That is not a cosmetic problem. It is the transcript the guest reads and
    approves, the transcript published on the episode page, and the
    transcript the producer's pass reads when deciding what Mira did wrong:
    one of the lessons adopted on Sept 21 cited her own echo as evidence that
    she repeats herself.

    So any non-host line that says what the host says within a few seconds of
    her saying it is dropped as echo. Text is a far better discriminator than
    level here: two people do not independently utter the same sentence
    seconds apart, and a guest agreeing "yes" or "right" is too short to
    match. Returns the cleaned transcript and how many lines went.
    """
    import difflib

    def norm(text: str) -> str:
        return re.sub(r"[^a-z0-9 ]", "", text.lower()).strip()

    rows: list[tuple[str, str, float, str]] = []   # (raw line, speaker, sec, text)
    for line in (transcript or "").splitlines():
        m = re.match(r"^\[(\d{1,2}):(\d{2})\]\s*([^:]+):\s*(.*)$", line.strip())
        if m:
            rows.append((line, m.group(3).strip(),
                         int(m.group(1)) * 60 + int(m.group(2)), m.group(4).strip()))
        else:
            rows.append((line, "", -1.0, ""))

    host_said = [(sec, norm(text)) for _, spk, sec, text in rows
                 if spk.lower() == host_label.lower() and sec >= 0 and len(text.split()) >= 3]
    kept: list[str] = []
    dropped = 0
    for line, spk, sec, text in rows:
        if not spk or spk.lower() == host_label.lower() or sec < 0:
            kept.append(line)
            continue
        candidate = norm(text)
        # Three words is the floor: "yes", "right", "exactly" are the guest
        # agreeing, and they belong to him however often she says them too.
        if len(candidate.split()) < 3:
            kept.append(line)
            continue
        echo = False
        for when, said in host_said:
            if abs(when - sec) > _ECHO_WINDOW_SEC:
                continue
            # A whole-string ratio is the wrong measure here. The echo that
            # survives is a GARBLED FRAGMENT of a longer line of hers — "I'm
            # the AI age of 8" out of "I'm the AI who hosts The Age of AI,
            # the first podcast..." — so the question is how much of the
            # guest's line is accounted for by hers, not how alike the two
            # strings are end to end. Sum the matching blocks and divide by
            # the guest's own length.
            matcher = difflib.SequenceMatcher(None, candidate, said)
            covered = sum(b.size for b in matcher.get_matching_blocks())
            # Oct 29 2026, Michael Kamins: summed character blocks alone
            # found his "Does that make sense?" inside her "Does early work
            # done under that old resume system count..." (every letter of
            # it is in there somewhere) and dropped his question from the
            # transcript. An echo is her WORDS, in her order: most of his
            # words must be hers, in sequence, as well.
            if (covered / max(len(candidate), 1) >= _ECHO_SAME_RATIO
                    and _words_in_order(candidate, said) >= _ECHO_SAME_RATIO):
                echo = True
                break
        if echo:
            dropped += 1
        else:
            kept.append(line)
    if dropped:
        logger.warning("transcript: dropped %d line(s) attributed to a guest that "
                       "were %s's own voice coming back through their microphone",
                       dropped, host_label)
    return "\n".join(kept), dropped


class WriteAgain(ValueError):
    """Copy that could be used, with something in it that is wrong. What is
    wrong quotes the copy, so the log, which is public, does not print it."""


_NOT_THE_FORMAT = ("\n\nSTRICT RETRY: your previous output failed validation ({error}). Output ONLY the requested "
                   "format, nothing else.")
#: Asked without its own first try in front of it, a pass wrote everything
#: afresh, and what had been right came back wrong (Dec 27 2026).
_WHAT_IS_WRONG = ("\n\nSTRICT RETRY. This is what you wrote:\n{text}\n\nWhat is wrong with it: {error}.\nWrite it again by "
                  "the rules above. Change what is wrong, keep what is not, and add nothing the transcript does not say. "
                  "Output ONLY the requested format, nothing else.")


def run_editorial_passes(transcript: str, interview: dict, app: dict,
                         only: tuple = (), unchecked: "list | None" = None) -> dict:
    """The eight passes. ``only`` some of them, with the claims list as it was
    kept, is for trying a prompt on a past room (``pass_bench.py``)."""
    show = show_for(interview, app)
    package: dict = {}
    # unchecked: claims_to_check.find; None until, or unless, it is made.
    for prompt_file, field in EDITORIAL_PASSES:
        if only and field not in only:
            continue
        base_prompt = load_prompt(
            f"editorial_passes/{prompt_file}",
            show=show,
            guest_name=app["name"],
            guest_title=app.get("title", ""),
            guest_organization=app.get("organization", ""),
            guest_links=guest_links_markdown(app, "Their links") or "(none given)",
            episode_thesis=interview.get("episode_thesis", ""),
            transcript=transcript,
            cleaned_transcript=package.get("transcript_cleaned", transcript),
            cohost_name=cohost_name(),
            unchecked=claims_to_check.for_copy(unchecked, app.get("off_limits")),
            guest_pronouns=pronoun_rule(app),
        )
        output, error, spare, again = None, None, None, ""
        talk = true_to_the_talk.Talk(package.get("transcript_cleaned") or transcript, show, app)
        for attempt in range(2):
            # The cleaned transcript is as long as the transcript. 6,000
            # tokens is twenty-five minutes of conversation, and every
            # episode longer than that came back cut off at the cap with
            # nobody noticing (Sept 17 2026). Budget on the input.
            budget = 6000
            if field == "transcript_cleaned":
                budget = max(6000, min(32000, len(transcript) // 2))
            text = llm(base_prompt + again, temperature=0.3, max_tokens=budget, step="editorial_passes")
            wrong: list = []
            try:
                candidate = parse_json_lenient(text) if field in JSON_PASSES else text
                if field == "chapter_markers":
                    from edit_transcript import normalise_chapters
                    candidate = normalise_chapters(candidate, transcript)
                if field == "clip_suggestions":
                    from edit_transcript import normalise_clips
                    candidate, wrong = normalise_clips(candidate, package.get("transcript_cleaned") or transcript)
                if field == "social_copy" and isinstance(candidate, dict):
                    from edit_transcript import line_fault
                    fault = line_fault(str(candidate.get("hook") or ""), str(candidate.pop("hook_quote", None) or ""),
                                       package.get("transcript_cleaned") or transcript)
                    if fault:               # without one the page opens on the first sentence of the notes
                        candidate["hook"] = ""
                        wrong.append(f"the hook: {fault}")
                validate_pass_output(field, candidate,
                                     raw=transcript if field == "transcript_cleaned" else None)
                if field in COPY_PASSES:
                    # Written again without it; what still says it is cut.
                    ours = claims_to_check.ours(candidate, unchecked, show, app["name"])
                    kept = claims_to_check.out_of_copy(candidate, [*(unchecked or []), *ours])
                    if kept != candidate:
                        wrong.append("it says something listed under WHAT NOBODY HAS CHECKED"
                                     + "".join(f", or like it: \"{c['claim']}\"" for c in ours[:4]))
                    untrue = talk.not_said(kept) or []
                    wrong += [true_to_the_talk.told(row) for row in untrue]
                    candidate = _still_valid(field, claims_to_check.out_of_copy(kept, untrue), candidate)
                if field in ABOUT_THE_GUEST and guessed(candidate, app, cohost_name()):
                    wrong.append(GUESSED)
                if wrong:
                    spare = candidate
                    if attempt == 0:
                        raise WriteAgain("; and ".join(wrong))
                output = candidate
                break
            except Exception as exc:  # noqa: BLE001
                error = str(exc)
                again = (_WHAT_IS_WRONG if isinstance(exc, WriteAgain) else _NOT_THE_FORMAT).format(error=error, text=text)
                logger.warning("Pass %s attempt %d invalid: %s", field, attempt + 1,
                               "something it says is wrong" if isinstance(exc, WriteAgain) else exc)
        output = spare if output is None else output
        if output is None:
            # Spec §7: surface to Patrick for a manual editorial draft.
            notify_operator(show.slack(
                f"editorial pass {field!r} failed validation twice "
                f"— manual draft needed. Last error: {error}"), critical=True)
            output = [] if field in JSON_PASSES else ""
        package[field] = output
        logger.info("Editorial pass complete: %s", field)
        if field == "transcript_cleaned" and not is_closing_session(interview):
            # Dec 26 2026: before anything is written in the show's own voice.
            # The list also stands at the top of the review email. Never raises.
            unchecked = claims_to_check.find(output or transcript, show, app["name"], app.get("off_limits") or "")
    package["claims_to_check"] = unchecked
    return package


def _still_valid(field: str, kept, candidate):
    """*kept*, copy with sentences taken out of it. A plug, or the guest's own
    draft post, with nothing left but its link is left out, and never put back:
    one such plug used to bring back every sentence that had been taken out.
    Notes or a newsletter that were mostly that stay as they were, for the
    person who reads the list beside them."""
    if isinstance(kept, dict):
        emptied = {k for k, v in kept.items() if v != candidate.get(k) and v in ("", "{episode_url}")}
        return {k: v for k, v in kept.items() if k not in emptied - {"twitter", "linkedin", "instagram"}}
    try:
        validate_pass_output(field, kept)
        return kept
    except Exception:  # noqa: BLE001
        logger.warning("%s is mostly what should not be said; left as it is for the review", field)
        return candidate


class _NotAnInterview(Exception):
    """A closing session: measured and kept, never graded (Oct 21 2026)."""


def words_by_role(words_by_label: dict, app: dict) -> dict:
    """``{"mira": [...], "host": [...], "guest": [...]}`` from the transcript
    labels: Mira is Mira, the co-host's label is the host, anyone else is
    the guest."""
    out: dict = {}
    for label, words in (words_by_label or {}).items():
        key = (label or "").strip().lower()
        if key == "mira":
            role = "mira"
        elif key in (cohost_label().lower(), "patrick", "host"):
            role = "host"
        else:
            role = "guest"
        out.setdefault(role, []).extend(words or [])
    for words in out.values():
        words.sort(key=lambda w: (w.get("start", 0.0), w.get("end", 0.0)))
    return out


def room_opened_at(run: dict) -> "dt.datetime | None":
    """When the room clock started, for lining the trace up with the words:
    the first trace line (``room: opened``), else nothing."""
    for event in run.get("scenario_trace") or []:
        if not isinstance(event, dict) or not event.get("t"):
            continue
        try:
            return dt.datetime.fromisoformat(str(event["t"]).replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def audio_metrics_basis_text(metrics: dict) -> str:
    """One paragraph telling the grader which numbers came from the tape."""
    if metrics.get("metrics_basis") == "audio":
        return ("AUDIO. overlap_sec, overlap_events, turn_gap_ms_*, "
                "mira_turn_sec_*, guest_words_per_answer_median, guest_words_trend, "
                "self_answered_turns, echo_open_rate, label_open_rate and bare_question_rate "
                "(with one_liner_rate and guest_repeat_requests beside them) "
                "were measured from each "
                "speaker's own recording with word timestamps. Believe them over "
                "your reading of the transcript. interruptions, repeated_questions "
                "and mira_mean_turn_sec are the older transcript estimates kept "
                "for comparison; where they disagree with the audio numbers, the "
                "audio numbers are right.")
    return ("TRANSCRIPT ONLY. No per-speaker audio was measured for this room, "
            "so overlap, turn gaps, turn lengths, self-answered turns and the "
            "echo rate are unknown. Do not grade turn_taking or pacing from the "
            "transcript: leave both at the mid-point and say why in grade_why.")


def main() -> int:
    run = _run_row()
    interview, app = _interview_and_app(run)
    show = show_for(interview, app)

    if run.get("status") == "failed" or run.get("disconnect_reason", "").startswith("call_failed"):
        return handle_missed(run, interview, app)

    # Nobody came. Sept 15 2026: Erica Sell did not join, the room opened to
    # an empty chair, and this job ran anyway and died on "run has no
    # recording URL" — a red cross on the workflow list and a stack trace for
    # something that is not a fault. A no-show is a normal outcome of running
    # a show and should read like one, or a red cross stops meaning anything.
    if not _anyone_joined(run):
        logger.info("no guest ever joined run %s — recording this as a no-show",
                    run["id"])
        return handle_missed(run, interview, app)

    if too_short(run, interview):
        return handle_too_short(run, interview, app)

    with tempfile.TemporaryDirectory(prefix=f"{show.slug}_post_") as tmp:
        workdir = Path(tmp)
        raw = fetch_recording(run, workdir)
        duration = duration_seconds(raw)

        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d")
        # WebRTC-mode recordings arrive as MP4 (guest camera video + the
        # stereo audio tracks); PSTN recordings stay MP3. Preserve the real
        # container extension and, when a video stream is present, store
        # the same artifact as recording_video_url (raw material for the
        # future YouTube version).
        ext = raw.suffix.lstrip(".") or "mp3"
        raw_url = r2_upload(raw, show.r2_key("raw", f"{run['id']}_{stamp}.{ext}"))
        # Video (WebRTC mode) is a SEPARATE recording since dry-run 2
        # showed call.record({video:true}) collapses audio to a mono mix.
        # The scenario ships its URL in the webhook; fall back to probing
        # the raw file for legacy single-recording runs.
        video_url = None
        vox_video = (run.get("grok_session_log") or {}).get("voximplant_video_url")
        if vox_video:
            try:
                vext = Path(vox_video.split("?", 1)[0]).suffix.lstrip(".").lower() or "webm"
                vfile = workdir / f"raw_video.{vext}"
                with requests.get(vox_video, stream=True, timeout=900) as vresp:
                    vresp.raise_for_status()
                    with vfile.open("wb") as fh:
                        for chunk in vresp.iter_content(1 << 16):
                            fh.write(chunk)
                video_url = r2_upload(
                    vfile, show.r2_key("raw", f"{run['id']}_{stamp}_video.{vext}"))
            except Exception:  # noqa: BLE001 — video is best-effort
                logger.exception("Video download/upload failed (non-fatal)")
        if video_url is None and has_video_stream(raw):
            video_url = raw_url

        # Phase 2 co-host: per-leg Voximplant recordings (host, Mira) +
        # local browser recordings → one clean track per speaker.
        host_legs = leg_recordings(run, "host", workdir)
        host_raw = host_legs[0] if host_legs else None
        mira_raw = fetch_leg_recording(run.get("recording_mira_url") or "",
                                       workdir, "mira")
        # Durable R2 copies of the per-leg source files (Voximplant URLs
        # expire); the run row keeps the Voximplant URLs the Worker wrote
        # (recording_host_url / recording_mira_url) — the copies and the
        # processed per-speaker WAVs are recorded in grok_session_log.tracks.
        durable: dict = {}
        for name, src in (("host", host_raw), ("mira", mira_raw)):
            if src is not None:
                durable[name] = r2_upload(src, show.r2_key(
                    "raw", f"{run['id']}_{stamp}_{name}.{src.suffix.lstrip('.')}"))

        for role in ("guest", "host"):
            adopt_orphan_take(run, show, role)
        tracks = build_tracks(run, raw, workdir, host_raw=host_raw,
                              mira_raw=mira_raw, host_legs=host_legs)
        processed: dict = {}
        # Per-speaker Whisper words on the room clock, label -> words; the
        # audio metrics read these (Oct 21 2026). Empty on the raw-stereo
        # path, where nothing can say who was speaking when.
        words_by_label: dict = {}
        if tracks["host"] is not None:
            for speaker in ("guest", "host", "mira"):
                processed[speaker] = r2_upload(
                    tracks[speaker], show.r2_key("raw", f"{run['id']}_{speaker}.wav"))
            mixed = mix_three(tracks["guest"], tracks["host"], tracks["mira"],
                              workdir / "mixed.wav")
            transcript, confidence = diarized_transcript_three(
                tracks, app, workdir, run, words_out=words_by_label)
        elif tracks["sources"].get("mira") != "guest_r":
            # No co-host, but Mira has a recording of her own — either her
            # Voximplant leg or nothing at all, and here it is her leg. That
            # plus the guest's own channel IS two per-speaker tracks, whether
            # or not the guest's browser recording arrived.
            #
            # Sept 22 2026, Viktor Popovic. This branch used to ask whether
            # the GUEST track was the local browser recording. His never
            # uploaded, so a run holding a clean guest channel and a real
            # Mira-only leg fell through to transcribing the raw stereo, whose
            # right channel is the room as the guest heard it. Two good tracks
            # were on disk the whole time, and neither the clean bed nor a
            # transcript anyone could trust about who said what was produced.
            # What decides this path is whether Mira has her own audio, not
            # where the guest's came from.
            #
            # A correction worth keeping next to it. Her turns in that first
            # transcript kept opening with the guest's last few words, and the
            # fix above was first justified as his voice leaking into her
            # channel. Re-transcribed from the clean tracks on Sept 23, every
            # one of those lines was still on HER recording: she was echoing
            # him, and resuming sentences she had been interrupted in. The
            # fix is right; that explanation for it was not. A transcript from
            # this path is worth having precisely because it settles questions
            # like that one instead of inviting a guess.
            for speaker in ("guest", "mira"):
                processed[speaker] = r2_upload(
                    tracks[speaker], show.r2_key("raw", f"{run['id']}_{speaker}.wav"))
            mixed = mix_two(tracks["guest"], tracks["mira"], workdir / "mixed.wav")
            if tracks.get("alignment") is None:
                by_role = room_offsets(run, _track_durations(tracks))
                offsets = {_guest_label(app): by_role["guest"], "Mira": by_role["mira"]}
            else:
                # build_tracks already placed both on the guest leg's clock.
                offsets = {_guest_label(app): 0.0, "Mira": 0.0}
            transcript, confidence = diarized_tracks(
                [(_guest_label(app), tracks["guest"]), ("Mira", tracks["mira"])],
                workdir, offsets=offsets, words_out=words_by_label)
        else:
            # Mira was never recorded separately, so the only thing that
            # carries her is the guest's right channel — which carries the
            # guest too. The original two-track path off the raw stereo, and
            # the reason a transcript from it cannot be trusted about who
            # said what.
            logger.warning("no separate Mira recording on run %s — transcribing "
                           "the raw stereo, so speaker attribution is unreliable",
                           run["id"])
            mixed = mix_interview(raw, workdir / "mixed.wav")
            transcript, confidence = diarized_transcript(raw, workdir)
        # Whatever the bleed gate left of Mira in someone else's microphone
        # stops here, before anyone reads it as something the guest said.
        transcript, echoed_lines = strip_echo_lines(transcript, "Mira")
        # Oct 27 2026 (Glenn Broder): names and terms the recogniser misheard
        # are put right here, as checked one-for-one replacements, so the
        # transcript the guest approves, the edit transcript, the notes and
        # the thank-you quotes all start from the corrected words.
        from terms import correct_transcript
        transcript, _term_changes = correct_transcript(transcript, app, show)
        mixed_url = r2_upload(mixed, show.r2_key("raw", f"{run['id']}_{stamp}_mixed.wav"))
        # A review copy both humans can actually stream. The mixed WAV is
        # ~250 MB for a 45-minute call, which is a cruel thing to put in
        # front of a guest on a phone (Sept 10 2026).
        preview_url = None
        try:
            preview = workdir / "preview.mp3"
            subprocess.run(["ffmpeg", "-y", "-i", str(mixed), "-c:a", "libmp3lame",
                            "-b:a", "96k", "-ac", "1", str(preview)],
                           check=True, capture_output=True)
            preview_url = r2_upload(preview, show.r2_key(
                "raw", f"{run['id']}_{stamp}_preview.mp3"))
        except Exception:  # noqa: BLE001 — the review pages fall back to the WAV
            logger.exception("Review preview MP3 failed (non-fatal)")
        logger.info("track sources: %s; processed: %s; durable legs: %s",
                    tracks["sources"], processed, durable)

        leg_local = None
        if tracks["sources"].get("guest") == "local":
            try:
                leg_local = {"url": r2_upload(
                    build_leg_local(tracks["guest"], raw, workdir / "leg_local.flac"),
                    show.r2_key("raw", f"{run['id']}_leg_local.flac"))}
            except Exception:  # noqa: BLE001 — the processed tracks still stand
                logger.exception("leg file with the guest's own take not built (non-fatal)")

        # Oct 28 2026: the guest's camera, recorded in their browser, placed
        # on the guest leg's clock for the video version (video_take.py).
        video_track = None
        try:
            from video_take import build_video_track
            from video_take import discover_takes
            from common import r2_list, r2_put_json, r2_read_json
            video_track = build_video_track(
                run, tracks["guest"], workdir / "video",
                upload=r2_upload,
                key_for=lambda name: show.r2_key("raw", f"{run['id']}_{stamp}_{name}"),
                discover=lambda: discover_takes(
                    r2_list(show.r2_key("local", run["id"], "guest-video") + "/"),
                    r2_read_json, put_json=r2_put_json))
        except Exception:  # noqa: BLE001 — the audio episode is the product
            logger.exception("guest video take not built (non-fatal)")
        if video_track:
            video_url = video_track["takes"][0]["url"]

        session_log = dict(run.get("grok_session_log") or {})
        session_log["tracks"] = {"sources": tracks["sources"],
                                 "processed": processed, "durable": durable,
                                 "preview": preview_url,
                                 "alignment": tracks.get("alignment") or {},
                                 "unaligned": tracks.get("unaligned") or [],
                                 "pieces": tracks.get("pieces") or {},
                                 "bleed": tracks.get("bleed") or {}}
        if leg_local:
            session_log["tracks"]["leg_local"] = leg_local
        if video_track:
            session_log["tracks"]["video"] = video_track
        sb_update("interview_runs", f"id=eq.{run['id']}", {
            "status": "completed",
            "recording_guest_url": raw_url,
            "recording_mixed_url": mixed_url,
            "recording_video_url": video_url,
            "duration_sec": int(duration),
            "grok_session_log": session_log,
        })
        sb_update("interviews", f"id=eq.{interview['id']}",
                  {"status": "editorial_review"})

        measured = {**run, "duration_sec": int(duration), "grok_session_log": session_log}
        package = run_editorial_passes(
            transcript, {**interview, "episode_thesis": plan_of(measured, interview)}, app)

        flags = []
        if duration < SHORT_CALL_THRESHOLD_SEC:
            flags.append("short_call")
        if confidence < LOW_STT_CONFIDENCE:
            flags.append("low_stt_confidence")
        # A track we could not place on the room's clock means the mix may
        # have people talking over each other in the wrong order. Patrick
        # should be told that before he spends an hour listening, not after.
        if tracks.get("unaligned"):
            flags.append("unaligned:" + "+".join(tracks["unaligned"]))
            notify_operator(show.slack(
                "could not line up " + ", ".join(tracks["unaligned"])
                + f" with the room for {app['name']} — the mix may be out of "
                  "sync and needs an ear before it goes to the guest"),
                critical=True)

        pkg = sb_insert("editorial_packages", {
            "interview_id": interview["id"],
            "interview_run_id": run["id"],
            **guest_rating_columns(run["id"]),
            "transcript_raw": transcript,
            "transcript_cleaned": package["transcript_cleaned"],
            "chapter_markers": package["chapter_markers"],
            "episode_notes": package["episode_notes"],
            "social_copy": package["social_copy"],
            "clip_suggestions": package["clip_suggestions"],
            "cross_show_callouts": package["cross_show_callouts"],
            "newsletter_draft": package["newsletter_draft"],
            "status": "in_review",
            "guest_review_token": new_review_token(),
            "audio_quality_flag": ",".join(flags) or None,
        })

        # Learning loop (Oct 21 2026 review, §7.4). The craft is MEASURED
        # from the per-speaker audio where the tape allows it, the hour is
        # graded with that basis stated, and the grader PROPOSES lessons.
        # Nothing is adopted here: adoption happens once a week over all the
        # week's rooms with the audio numbers in front of it
        # (adopt_lessons_weekly.py). Sept 21 had made this pass adopt on its
        # own, and thirteen scorecards later the grades had not moved while
        # about a hundred lessons were merged, dropped or retired — a loop
        # that churns is not a loop that closes. A closing session is kept
        # on the record (transcript, metrics) and never graded: a ten-minute
        # lightning round is not an interview.
        closing_session = is_closing_session(interview)
        try:
            metrics = measure(run, package.get("transcript_cleaned") or transcript,
                              host_label="Mira", guest_label=_guest_label(app))
            # Silence is measured from the audio whenever there is audio to
            # measure it from. Sept 23 2026: the transcript credited Viktor
            # Popovic's interview with 983 seconds of dead air, both grading
            # passes marked her pacing down for it, and it was 57 — 26 of them
            # Mira holding still while he found the best story he told. The
            # per-speaker tracks, unlevelled, are what can say when nobody was
            # talking; the raw stereo can too, less exactly, when there is
            # nothing better.
            heard = measure_silence(
                [tracks.get(r) for r in ("guest", "host", "mira")] if processed
                else [raw])
            if heard is not None:
                # dead_air_sec is a column; the detail rides in notes, because
                # episode_metrics has no column for it and an unknown key
                # fails the whole write.
                metrics["dead_air_sec"] = heard["dead_air_sec"]
                notes = metrics.setdefault("notes", {})
                notes["dead_air_basis"] = (
                    "audio: per-speaker tracks, silent only when everyone was"
                    if processed else "audio: the guest's stereo recording")
                notes["longest_silence_sec"] = heard["longest_silence_sec"]
                notes["silences"] = heard["silences"]
            audio = audio_metrics.measure_audio(
                words_by_role(words_by_label, app), trace=run.get("scenario_trace"),
                round_questions=None, transcript=transcript,
                room_start=room_opened_at(run))
            metrics.update(audio_metrics.columns(audio))
            metrics.setdefault("notes", {})["audio"] = audio_metrics.notes(audio)
            if audio.get("metrics_basis") != "audio":
                metrics["metrics_basis"] = "transcript"
            save_metrics(interview["id"], metrics)
            logger.info("episode metrics: %s", {k: v for k, v in metrics.items() if k != "notes"})
            if closing_session:
                logger.info("closing session: measured, not graded")
                raise _NotAnInterview()
            cleaned = package.get("transcript_cleaned") or transcript
            # Whether who-said-what in this transcript can be trusted is a
            # fact about how it was recorded, so it is TOLD to the grader
            # rather than left for it to infer from the text. Sept 23 2026:
            # inferring it is exactly the mistake made on Viktor Popovic's
            # tape — a pattern read as bleed turned out, on his clean tracks,
            # to be Mira's own habit.
            channels = (
                "SEPARATED. Each speaker was recorded on a track of their own, "
                "so who said what in this transcript is reliable. A line "
                "labelled Mira was said by Mira."
                if processed else
                "NOT SEPARATED. Mira had no recording of her own, so her lines "
                "were transcribed from the room as the guest heard it, and that "
                "carries the guest's voice too. Who said what is unreliable.")
            graded = parse_json_lenient(llm(load_prompt(
                "editorial_passes/09_interview_retro.txt",
                show=show, show_name=show.name,
                guest_name=app["name"],
                channels=channels,
                session_events=session_events_summary(run),
                active_lessons=lessons_for_prompt(show.slug),
                editor_cuts=recent_editor_cuts()
                or "(nothing cut by hand yet)",
                guest_experience=recent_guest_experience()
                or "(no guest has written about it yet)",
                guest_feedback=guest_feedback(cleaned, _guest_label(app))
                or "(she was not asked, or the answer is not in the tape)",
                metrics=json.dumps(
                    {**{k: v for k, v in metrics.items() if k != "notes"},
                     # How dead air was measured, and where each silence was,
                     # so the grader can look at what was said just before it.
                     **{k: (metrics.get("notes") or {}).get(k)
                        for k in ("dead_air_basis", "longest_silence_sec",
                                  "silences")
                        if (metrics.get("notes") or {}).get(k) is not None},
                     # Oct 27 2026: measured, not a column. Nov 3 2026: the
                     # bare question beside it; label, bare and reaction add
                     # to one, so the grader reads the pair.
                     "label_open_rate": ((metrics.get("notes") or {}).get("audio") or {}).get("label_open_rate"),
                     "bare_question_rate": ((metrics.get("notes") or {}).get("audio") or {}).get("bare_question_rate"),
                     # Nov 4 2026: the same short line before every question.
                     "one_liner_rate": ((metrics.get("notes") or {}).get("audio") or {}).get("one_liner_rate"),
                     # Nov 12 2026: how often the guest asked to hear the
                     # question again (her questions were too long to hear once).
                     "guest_repeat_requests": ((metrics.get("notes") or {}).get("audio") or {}).get("guest_repeat_requests")},
                    ensure_ascii=False),
                audio_basis=audio_metrics_basis_text(metrics),
                cleaned_transcript=cleaned,
            ), temperature=0.3, max_tokens=2500, step="interview_retro")) or {}
            if not isinstance(graded, dict):
                graded = {}
            proposed = save_proposed_lessons(
                show.slug, interview["id"], graded.get("lessons") or [])
            relapsed = record_relapses(show.slug, graded.get("relapsed") or [])
            if relapsed:
                logger.info("%d standing instruction(s) broken again", relapsed)
            save_grade(show.slug, interview["id"], graded, [], 0)
            logger.info("graded %s: overall %s — %d lesson(s) proposed for the weekly pass",
                        app["name"], (graded.get("grades") or {}).get("overall"),
                        proposed)
            # Retire the acknowledgment reflexes she leaned on this time.
            tics = host_formulas(
                parse_transcript(package.get("transcript_cleaned") or transcript),
                "Mira")
            logger.info("retiring %d host phrase(s): %s",
                        save_host_phrases(show.slug, interview["id"], tics), tics)
        except _NotAnInterview:
            pass
        except Exception:  # noqa: BLE001 — an episode never waits on this
            logger.exception("Retrospective failed (non-fatal)")

        if not closing_session:
            # Dec 26 2026, outside the grade's own try: a grading call that
            # fails costs the grade, never these two. Neither raises.
            # What a person should look at before strangers hear it, for the
            # top of the review email and the narration (claims_to_check.py).
            claims_to_check.keep(interview["id"], package.get("claims_to_check"))
            # The same hour marked question by question by one reader on one
            # rubric (room_reader.py), beside the grade and never shown to the
            # grader: the grade's basis has moved twice, and this is the
            # number two rooms can be compared on.
            room_reader.read_new_room(
                interview["id"], transcript, show,
                brief=((run.get("grok_session_log") or {}).get("line_writer") or {}).get("brief_id") or "")

        if package.get("topical_show_fits"):
            sb_update("interviews", f"id=eq.{interview['id']}",
                      {"topical_show_fits": package["topical_show_fits"]})
        __import__("guest_thanks").after_room(run, interview, app, package.get("transcript_cleaned") or transcript, pkg)  # Oct 21 2026: the thank-you within the hour (or a hello's agenda); never raises
        # Nov 3 2026: what this room cost, written where the spend happened.
        write_room_credit(run, interview, show)

    # Oct 5 2026 (Piper Martz): a closing session is not an episode of its
    # own. The cut step splices it onto the edit of the interview it finishes
    # and that episode goes to Patrick; this package is never reviewed or
    # published by itself, so nobody is asked to approve a ten-minute piece.
    if (interview.get("session_kind") or "interview") == "closing":
        sb_update("editorial_packages", f"id=eq.{pkg['id']}", {
            "status": "archived",
            "patrick_notes": "Closing session: spliced onto the end of the episode it "
                             "finishes. Never published on its own."})
        sb_update("interviews", f"id=eq.{interview['id']}", {"status": "archived"})
        logger.info("closing session processed; the cut step splices it into %s",
                    interview.get("continues_interview_id"))
        return 0

    flag_note = f" ⚠️ {', '.join(flags)}" if flags else ""
    # Sept 10 2026: this link used to go out without a token, so it 401'd
    # until Patrick pasted the admin token by hand — and it went to Slack
    # only, so a quiet Slack meant no signal at all that a package was
    # waiting. Now it is a real link, by email as well as Slack.
    try:
        review_url = f"{REVIEW_BASE}/{pkg['id']}/{package_review_token(pkg['id'])}"
    except Exception:  # noqa: BLE001 — never lose the notification over this
        logger.exception("Review token unavailable; sending the bare link")
        review_url = f"{REVIEW_BASE}/{pkg['id']}"
    notify_operator(show.slack(
        f"{app['name']} interview processed "
        f"({int(duration // 60)} min).{flag_note} "
        f"Review (gate 1): {review_url}"
    ))
    # Oct 22 2026 (Patrick: "emails that don't make sense"): every episode
    # sent two emails fifteen minutes apart, this one and the assembler's
    # "cut and ready for your ear", which carries everything this one does
    # plus the episode itself. When the workflow goes on to cut and assemble
    # (GATE1_AFTER_ASSEMBLY=1), the assembler's email is the only one; this
    # one is sent by the workflow's last step only if the cut never arrived.
    if os.environ.get("GATE1_AFTER_ASSEMBLY", "").strip() == "1":
        logger.info("gate-1 email left to the assembler (package %s)", pkg["id"])
    else:
        send_gate1_email(pkg, interview, app, show, duration, flags)
    logger.info("Editorial package %s ready for Patrick", pkg["id"])
    return 0


def send_gate1_email(pkg: dict, interview: dict, app: dict, show, duration: float,
                     flags: list | None = None, cut_failed: bool = False) -> bool:
    """The gate-1 email from the transcript page alone: sent when there is no
    assembled episode to send instead. Never raises; True when it went."""
    try:
        review_url = f"{REVIEW_BASE}/{pkg['id']}/{package_review_token(pkg['id'])}"
    except Exception:  # noqa: BLE001
        logger.exception("Review token unavailable; sending the bare link")
        review_url = f"{REVIEW_BASE}/{pkg['id']}"
    flags = flags or []
    try:
        send_email(
            OPERATOR_EMAIL,
            f"{show.short_label}: {app['name']} is ready for your review",
            f"<p>Hi Patrick,</p>"
            f"<p>The interview with <strong>{app['name']}</strong>"
            + (f" ({int(duration // 60)} minutes)" if duration else "")
            + " is ready for you."
            f"{' <strong>Flagged: ' + ', '.join(flags) + '.</strong>' if flags else ''}"
            f"{_subject_line(interview, app)}</p>"
            + ("<p><strong>The automatic cut did not finish</strong>, so there is no "
               "assembled episode yet; the review page has the room recording and the "
               "transcript. Re-run the cut from GitHub when you want the episode.</p>"
               if cut_failed else "")
            + f'<p><a href="{review_url}">Review and approve</a></p>'
            f"<p>Nothing reaches the guest until you approve.</p>"
            f"<p>Mira</p>")
        return True
    except Exception:  # noqa: BLE001 — Slack already carries the link
        logger.exception("Gate 1 email failed (non-fatal)")
        return False


def gate1_fallback() -> int:
    """The workflow's last step: if the assembler's gate-1 email is not
    stamped on the package (the cut failed, or its email did not go), send
    this one instead, once."""
    run = _run_row()
    interview, app = _interview_and_app(run)
    if (interview.get("session_kind") or "interview") != "interview":
        return 0
    pkgs = sb_select("editorial_packages",
                     f"interview_run_id=eq.{run['id']}&status=eq.in_review"
                     "&order=created_at.desc&limit=1") or []
    if not pkgs or pkgs[0].get("operator_preview_sent_at"):
        return 0
    cut_failed = os.environ.get("CUT_FAILED", "true").strip().lower() != "false"
    if send_gate1_email(pkgs[0], interview, app, show_for(interview, app),
                        float(run.get("duration_sec") or 0), cut_failed=cut_failed):
        sb_update("editorial_packages", f"id=eq.{pkgs[0]['id']}",
                  {"operator_preview_sent_at": dt.datetime.now(dt.timezone.utc).isoformat()})
    return 0


if __name__ == "__main__":
    if "--gate1-fallback" in sys.argv:
        raise SystemExit(gate1_fallback())
    raise SystemExit(main())
