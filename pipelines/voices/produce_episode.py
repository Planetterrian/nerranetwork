#!/usr/bin/env python3
"""Final episode production (nerra_voices_produce_episode.yml).

Triggered by ``repository_dispatch: interview-approved-by-guest`` (gate 2
cleared — guest approved or the 7-day auto-approve fired).

THE EPISODE THE GUEST APPROVED IS THE EPISODE (Dec 27 2026). Since September
``assemble_edit`` builds it before anybody reviews it, and that file is what
``publish_episode`` ships. For those interviews nothing is left to build here:
the job marks both rows approved and queues the cross-show callouts.

Only an interview with no assembled edit still takes the July path: narration
LLM pass (Mira's cold open, act intros, sign-off — written against the
APPROVED transcript with redactions already reflected) → Grok TTS narration →
ffmpeg assembly (redaction cuts + music bed + -16 LUFS) → waveform video →
upload episode + video to R2 → mark interview ``approved`` + ready for the
publish workflow → queue cross-show callouts.
"""

from __future__ import annotations

import datetime as dt
import os
import sys
import tempfile
from pathlib import Path

import requests

from address import pronoun_rule, spoken as spoken_address  # noqa: E402
from common import (  # noqa: E402
    episode_memory_block, llm, load_prompt, logger, notify_operator,
    parse_json_lenient, r2_upload, sb_insert, sb_select, sb_update, show_for,
    guest_links_markdown,
)

sys.path.insert(0, str(Path(__file__).parent))
from audio.assemble_episode import assemble  # noqa: E402
from audio.generate_narration import synthesize_segments  # noqa: E402
from audio.waveform_video import render as render_waveform  # noqa: E402
from audio.polish import build_word_cuts, polish_audio  # noqa: E402

# Music bed + cover are per show: VoiceShow.music_bed_path (optional; the
# assembly is a no-op without it) and VoiceShow.cover_path.
NARRATION_SEGMENT_IDS = ["cold_open", "act_one", "act_two", "act_three", "sign_off"]
CALLOUT_TTL_DAYS = 14


def _load_context() -> tuple[dict, dict, dict, dict]:
    interview_id = os.environ.get("INTERVIEW_ID", "").strip()
    if not interview_id:
        raise RuntimeError("INTERVIEW_ID env var is required")
    interview = sb_select("interviews", f"id=eq.{interview_id}")[0]
    app = sb_select("guest_applications",
                    f"id=eq.{interview['application_id']}")[0]
    pkgs = sb_select(
        "editorial_packages",
        f"interview_id=eq.{interview_id}&status=eq.approved_by_guest",
    )
    if not pkgs:
        raise RuntimeError(
            f"no guest-approved editorial package for interview {interview_id}"
        )
    pkg = pkgs[0]
    run = sb_select("interview_runs", f"id=eq.{pkg['interview_run_id']}")[0]
    return interview, app, pkg, run


def write_narration(interview: dict, app: dict, pkg: dict) -> list[dict]:
    show = show_for(interview, app)
    raw = llm(
        load_prompt(
            "mira_narration.txt",
            show=show,
            guest_name=app["name"],
            guest_address=spoken_address(app),
            guest_pronouns=pronoun_rule(app),
            guest_title=app.get("title", ""),
            guest_organization=app.get("organization", ""),
            guest_links=guest_links_markdown(app, "Their links") or "(none given)",
            episode_thesis=interview.get("episode_thesis", ""),
            episode_notes=pkg.get("episode_notes", ""),
            transcript=pkg.get("transcript_cleaned", ""),
            show_memory=episode_memory_block(show=show),
        ),
        temperature=0.6, max_tokens=4000,
    )
    segments = parse_json_lenient(raw)
    if not isinstance(segments, list):
        raise RuntimeError("narration pass did not return a JSON array")
    ids = {s.get("id") for s in segments}
    missing = [i for i in ("cold_open", "sign_off") if i not in ids]
    if missing:
        raise RuntimeError(f"narration pass missing required segments: {missing}")
    return [s for s in segments if s.get("id") in NARRATION_SEGMENT_IDS]


def has_episode(run: dict) -> bool:
    """Whether the edit the guest heard and approved is already built.

    From September to December 2026 this job built a second episode for every
    approval all the same: half an hour of recording, cutting and rendering
    from the whole talk, with other narration and automatic cuts, that nobody
    ever published. It also wrote that file over the run's mixed recording.
    """
    tracks = (run.get("grok_session_log") or {}).get("tracks") or {}
    return bool(str((tracks.get("edit") or {}).get("url") or "").strip())


def record_approval(interview: dict, pkg: dict) -> None:
    """Both rows say approved, and neither ever moves backwards.

    Oct 8 2026, Viktor Popovic: this job starts when the guest approves and
    ran for a quarter of an hour, and Patrick published Ep1 in the
    meantime. Writing "approved" back over "published" put the episode in
    the publish queue again with its number already used, which is exactly
    how Ep2 was once published twice.
    """
    sb_update("interviews", f"id=eq.{interview['id']}&status=neq.published",
              {"status": "approved"})
    sb_update("editorial_packages", f"id=eq.{pkg['id']}&status=neq.published",
              {"status": "approved_by_guest"})


def queue_callouts(interview: dict, pkg: dict, show) -> None:
    callouts = pkg.get("cross_show_callouts") or {}
    expires = (dt.datetime.now(dt.timezone.utc)
               + dt.timedelta(days=CALLOUT_TTL_DAYS)).isoformat()
    for target_show, text in callouts.items():
        sb_insert("cross_show_callouts", {
            "source_episode_id": interview["id"],
            "source_show": show.slug,
            "target_show": target_show,
            "callout_text": text,
            "callout_url": show.page_url,
            "expires_at": expires,
        })


def main() -> int:
    interview, app, pkg, run = _load_context()
    show = show_for(interview, app)
    if has_episode(run):
        # The Worker has mailed Patrick by now, on a click and on a week that
        # passed alike (workers/voices, tellPatrickReady).
        record_approval(interview, pkg)
        queue_callouts(interview, pkg, show)
        notify_operator(show.slack(
            f"{app['name']}: the approved edit is the episode. Publishing is "
            "yours."))
        logger.info("Interview %s: the approved edit is the episode; nothing "
                    "else is built", interview["id"])
        return 0

    music_bed = show.music_bed_path
    cover = show.cover_path

    with tempfile.TemporaryDirectory(prefix=f"{show.slug}_produce_") as tmp:
        workdir = Path(tmp)

        # 1. Interview audio (mixed track from post-processing).
        mixed_url = run.get("recording_mixed_url") or run.get("recording_guest_url")
        if not mixed_url:
            raise RuntimeError("run has no mixed recording URL")
        interview_wav = workdir / "interview.wav"
        with requests.get(mixed_url, stream=True, timeout=900) as resp:
            resp.raise_for_status()
            with interview_wav.open("wb") as fh:
                for chunk in resp.iter_content(1 << 16):
                    fh.write(chunk)

        # 2. Mira narration (LLM → Grok TTS).
        segments = write_narration(interview, app, pkg)
        narration = synthesize_segments(segments, workdir / "narration")

        # 3. Polish (July 2026, first-episode operator notes): EQ/de-bass +
        #    noise gate + speaker level matching, then a Whisper word-pass
        #    that cuts filler words, collapses long silences, and removes
        #    any spoken time-check phrases. Best-effort: a polish failure
        #    ships the unpolished (but assembled) episode rather than none.
        polished = interview_wav
        auto_cuts: list = []
        try:
            polished = polish_audio(interview_wav,
                                    workdir / "interview_polished.wav")
            auto_cuts = build_word_cuts(polished, workdir)
        except Exception:  # noqa: BLE001
            logger.exception("Polish stage failed (non-fatal) — using "
                             "unpolished interview audio")
            polished = interview_wav
            auto_cuts = []

        # 4. Assembly (guest redactions + polish cuts, then bed + loudnorm).
        stamp = dt.datetime.now(dt.timezone.utc)
        final_name = (f"{show.episode_prefix}_{app['name'].replace(' ', '_')}"
                      f"_{stamp:%Y%m%d}")
        episode_mp3 = assemble(
            narration, polished, workdir / f"{final_name}.mp3",
            music_bed=music_bed if music_bed.exists() else None,
            redactions=(pkg.get("guest_redactions") or []) + auto_cuts,
        )

        # 4. Waveform video for YouTube — BEST-EFFORT: the audio episode
        #    is the product; video polish must never block publishing
        #    (first production run died here on a CI ffmpeg quirk while a
        #    finished episode MP3 sat next to it, July 20 2026).
        video = None
        try:
            video = render_waveform(
                episode_mp3, workdir / f"{final_name}.mp4",
                cover_image=cover if cover.exists() else None,
                title=f"{app['name']} — {show.name}",
            )
        except Exception:  # noqa: BLE001
            logger.exception("Waveform video failed (non-fatal) — "
                             "publishing audio-only")

        # 5. Durable copies.
        episode_url = r2_upload(episode_mp3, show.r2_key(episode_mp3.name))
        video_url = (r2_upload(video, show.r2_key("video", video.name))
                     if video else None)

    # 6. State + callout queue.
    record_approval(interview, pkg)
    sb_update("interview_runs", f"id=eq.{run['id']}",
              {"recording_mixed_url": episode_url})

    # 6b. Final-listen gate (July 2026 process): the operator hears the
    #     produced episode BEFORE it goes live — publish is a deliberate
    #     dispatch, never automatic. Mira sends the review email.
    try:
        from common import OPERATOR_EMAIL, send_email
        send_email(
            OPERATOR_EMAIL,
            f"{show.short_label} episode ready for your final listen: {app['name']}",
            f"<p>Hi Patrick,</p>"
            f"<p>The produced episode with <strong>{app['name']}</strong> is "
            f"ready: <a href=\"{episode_url}\">listen here</a>"
            + (f" (<a href=\"{video_url}\">video</a>)" if video_url else "")
            + ".</p><p>Nothing publishes until you say so. When it passes "
            f"your ear, dispatch the {show.name} publish workflow from the "
            f"Actions tab with interview id <code>{interview['id']}</code> — "
            "or tell Claude to publish it.</p><p>— Mira</p>")
    except Exception:  # noqa: BLE001 — the gate email is best-effort
        logger.exception("Final-listen email failed (non-fatal)")

    queue_callouts(interview, pkg, show)
    # No address in this line: with no Slack webhook set, notify_operator
    # prints it to a public log. The email above carries the link.
    notify_operator(show.slack(
        f"{app['name']} episode PRODUCED. Dispatch the publish workflow after "
        "the final listen."
    ))
    logger.info("Production complete for interview %s", interview["id"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
