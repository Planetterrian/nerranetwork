"""Reusable per-episode multilingual audio generation.

Shared core used by BOTH the manual driver (``scripts/generate_translations.py``)
and the daily pipeline's auto step (``run_show.py``). Given a finalized English
episode, it translates the script + metadata, renders each language to MP3 with
the cloned Grok voice, uploads to R2 alongside the English file, and records the
track on the episode (concurrency-safe upsert).

English stays the canonical master; translations are derived artifacts surfaced
on the website. See ``docs/multilingual.md``.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlparse

from engine import translate, tts
from engine.storage import upload_to_r2
from engine.summaries_io import load_summaries, upsert_translation

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# A language whose translation keeps failing validation is retried at most
# this many times TOTAL (across sweeps — the attempt count is persisted on the
# track record). Without the cap, every idempotent sweep re-paid the full
# translation LLM call for a permanently-failing (episode, language) pair.
_MAX_TRANSLATION_ATTEMPTS = 2


def grok_api_key() -> str:
    key = (os.getenv("GROK_API_KEY") or os.getenv("XAI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("Missing GROK_API_KEY (or XAI_API_KEY)")
    return key


def resolve_multilingual_voice(config) -> str:
    """Voice ID for the translated tracks.

    Grok carries a single voice identity across languages, so by default the
    multilingual tracks reuse the show's EXISTING Grok voice (``tts.voice_id``,
    e.g. the operator's custom ``kdif6sqjcyiq``) — the host sounds like the
    operator in every language with no extra setup. The ``cloned_voice_env``
    env var (default ``GROK_CLONED_VOICE_ID``) is an optional override for
    pointing the translations at a different cloned voice; when it's unset the
    existing show voice is used. Returns "" only if neither is configured.
    """
    ml = getattr(config, "multilingual", None)
    env_name = (ml and ml.cloned_voice_env) or "GROK_CLONED_VOICE_ID"
    override = (os.getenv(env_name) or "").strip()
    return override or (getattr(config.tts, "voice_id", "") or "").strip()


def ffprobe_duration(target: str) -> Optional[float]:
    """Media duration in seconds (works on a local path OR a URL); None on error."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", target],
            capture_output=True, text=True, timeout=120,
        )
        val = out.stdout.strip()
        return float(val) if val else None
    except Exception:  # noqa: BLE001 — best-effort, reporting only
        return None


def find_tts_file(output_dir: Path, episode_num: int) -> Optional[Path]:
    matches = sorted(output_dir.glob(f"*_Ep{episode_num:03d}_*_tts.txt"))
    return matches[-1] if matches else None


def english_hook(output_dir: Path, episode_num: int) -> str:
    """Best-effort episode hook from the digest .md (for track descriptions)."""
    md = None
    for p in sorted(output_dir.glob(f"*_Ep{episode_num:03d}_*.md")):
        if not p.name.endswith("_tts.txt"):
            md = p
    if not md:
        return ""
    try:
        from engine.blog import extract_blog_metadata
        meta = extract_blog_metadata(md.read_text(encoding="utf-8"), "", md.name, md)
        return meta.get("hook", "") or ""
    except Exception:  # noqa: BLE001
        return ""


def derive_track_key_url(english_audio_url: str, lang: str, public_base_url: str):
    """``(remote_key, public_url)`` for the *lang* track, derived from the
    English track's own URL so it lands in the same R2 prefix."""
    base = (public_base_url or "").rstrip("/")
    if base and english_audio_url.startswith(base + "/"):
        key = english_audio_url[len(base) + 1:]
    else:
        key = urlparse(english_audio_url).path.lstrip("/")
    if key.lower().endswith(".mp3"):
        key = key[:-4]
    remote_key = f"{key}.{lang}.mp3"
    public_url = f"{base}/{remote_key}" if base else remote_key
    return remote_key, public_url


def render_track(script_text: str, lang: str, voice_id: str, api_key: str,
                 out_path: Path, max_chars: int) -> None:
    tts.synthesize(
        script_text, voice_id, out_path,
        api_key=api_key, provider="grok",
        max_chars=max_chars, language_code=lang,
    )


def render_mastered_track(script_text: str, lang: str, voice_id: str, api_key: str,
                          out_path: Path, max_chars: int) -> None:
    """Synthesize the track as WAV, then finish it like an English episode
    (``engine.audio.master_voice_track``: the voice chain, -16 LUFS) and
    encode it once into *out_path*.

    Oct 29 2026: the tracks shipped Grok's raw output at -26 LUFS, 10 dB
    under the English episodes, with no declick or denoise; the
    per-language feeds and the @NerraRU / @NerraFR dubs all read them. If
    the mastering step fails the raw synthesis ships, as it did before."""
    from engine.audio import master_voice_track

    raw = out_path.with_name(out_path.stem + ".raw.wav")
    render_track(script_text, lang, voice_id, api_key, raw, max_chars)
    try:
        master_voice_track(raw, out_path)
    except Exception as exc:  # noqa: BLE001 — an unmastered track beats none
        logger.warning("%s: mastering failed (%s); shipping the raw synthesis",
                       out_path.name, exc)
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                        "-i", str(raw), "-c:a", "libmp3lame", "-q:a", "0", str(out_path)],
                       check=True, capture_output=True)
    finally:
        raw.unlink(missing_ok=True)


def track_transcript_path(output_dir: Path, episode_num: int, lang: str) -> Optional[Path]:
    """The committed-or-local Whisper JSON for a language track, if the
    multilingual sweep wrote one (``<stem>.<lang>_transcript.json`` beside
    ``<stem>.<lang>.mp3``). The dub engines reuse it instead of running
    Whisper a second time on the same bytes."""
    matches = sorted(Path(output_dir).glob(f"*_Ep{episode_num:03d}_*.{lang}_transcript.json"))
    return matches[-1] if matches else None


def track_script_text(output_dir: Path, episode_num: int, lang: str) -> Optional[str]:
    """The translated script a language track was voiced from
    (``<stem>.<lang>.txt``), or None. Dec 8 2026: the dub caption tracks
    take its spelling of names and (French) its numbers."""
    matches = sorted(Path(output_dir).glob(f"*_Ep{episode_num:03d}_*.{lang}.txt"))
    if not matches:
        return None
    try:
        return matches[-1].read_text(encoding="utf-8")
    except OSError:
        return None


def dub_caption_transcript(config, tr_json: Path, episode_num: int, lang: str,
                           tmp: Path) -> Path:
    """The Whisper JSON a dub's caption track is built from, respelled from
    the translated script (``engine.caption_text``). Any failure, or
    ``youtube.caption_script_text: false``, returns *tr_json* unchanged."""
    try:
        if not bool(getattr(config.youtube, "caption_script_text", True)):
            return tr_json
        script = track_script_text(PROJECT_ROOT / config.episode.output_dir,
                                   episode_num, lang)
        if not script:
            return tr_json
        from engine.caption_text import captioned_transcript
        out, n = captioned_transcript(tr_json, script, tmp, lang=lang)
        if n:
            logger.info("dub captions [%s] Ep%s: %d run(s) respelled from the script",
                        lang, episode_num, n)
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("dub captions [%s]: script respelling skipped (%s)", lang, exc)
        return tr_json


def _record_dub_gate(output_dir: Path, lang: str, episode_num: int, payload: dict) -> Path:
    """Read-modify-write ``digests/<slug>/spoken_text_gate.<lang>.json``,
    keyed by episode so a re-run overwrites its own row."""
    path = Path(output_dir) / f"spoken_text_gate.{lang}.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict) or not isinstance(doc.get("episodes"), dict):
            doc = {}
    except (OSError, ValueError):
        doc = {}
    doc.setdefault("schema_version", 1)
    doc["lang"] = lang
    doc.setdefault("episodes", {})[str(episode_num)] = payload
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False, sort_keys=True) + "\n",
                    encoding="utf-8")
    return path


class _GateDone(Exception):
    """Internal: leave the gate body early but still record the sidecar."""


def _gate_dub_track(config, lang: str, local_mp3: Path, script_text: str,
                    output_dir: Path, stem: str, episode_num: int) -> dict:
    """Spoken-text gate (landmine #25) on one translated track — SHADOW.

    Whisper the rendered MP3 (the same call the dub engines make later,
    whose JSON they now reuse) and compare it with the translated script
    through ``engine.spoken_text_gate``. Records the verdict in the
    per-language sidecar and warns on a failure; never raises and never
    changes what ships. ``resolve_gate_mode`` downgrades ``enforce`` to
    shadow for any non-English transcript, so blocking here is
    structurally impossible until the mode resolver is recalibrated for
    the language — which is what the shadow data is for.
    """
    from datetime import datetime as _dt_cls, timezone as _tz
    payload: dict = {
        "gate": "off", "mode": "off", "lang": lang, "passed": None,
        "script_file": f"{stem}.{lang}.txt", "transcript_file": "",
        "generated_at": _dt_cls.now(_tz.utc).isoformat(),
    }
    from engine.spoken_text_gate import check_transcript_files, resolve_gate_mode
    configured = str(getattr(getattr(config, "multilingual", None),
                             "spoken_text_gate", "shadow") or "shadow")
    mode = resolve_gate_mode(configured, lang) if configured.strip().lower() != "off" else "off"
    payload["mode"] = mode
    if mode == "off":
        return payload
    try:
        from engine import transcripts as _transcripts
        tr = _transcripts.generate_transcript(
            Path(local_mp3), Path(output_dir), f"{stem}.{lang}", language=lang)
        if tr is None or not Path(tr.json_path).exists():
            payload["gate"] = "no_transcript"
            logger.warning(
                "::warning::%s Ep%s [%s]: spoken-text gate could not run — no "
                "Whisper transcript. The track is UNVERIFIED against its script.",
                getattr(config, "slug", "?"), episode_num, lang)
            raise _GateDone()
        payload["transcript_file"] = Path(tr.json_path).name
        tts_cfg = getattr(config, "tts", None)
        report = check_transcript_files(
            script_text, Path(tr.json_path), Path(tr.txt_path),
            min_opening_match=float(getattr(tts_cfg, "spoken_text_gate_min_opening_match", 0.5) or 0.5),
            max_unmatched_run=int(getattr(tts_cfg, "spoken_text_gate_max_unmatched_run", 40) or 40),
        )
        payload.update({
            "passed": bool(report.passed),
            "gate": "pass" if report.passed else (
                "fail_enforce" if mode == "enforce" else "fail_shadow"),
            "reasons": list(report.reasons),
            "opening_match": round(float(report.opening_match), 4),
            "longest_unmatched_run": int(report.longest_unmatched_run),
            "unmatched_snippet": report.unmatched_snippet,
            "unmatched_position": round(float(report.unmatched_position), 4),
            "script_words": int(report.script_words),
            "spoken_words": int(report.spoken_words),
            "segments_dropped": int(report.segments_dropped),
            "loops_collapsed": int(report.loops_collapsed),
            "thresholds": dict(report.thresholds),
            "whisper_language": getattr(tr, "language", None),
            "whisper_language_probability": getattr(tr, "language_probability", None),
        })
        if not report.passed and mode == "enforce":
            logger.error(
                "::error::%s Ep%s [%s]: spoken-text gate FAILED (%s) — the track "
                "is NOT uploaded; the next sweep re-synthesizes it.",
                getattr(config, "slug", "?"), episode_num, lang, report.summary())
        elif not report.passed:
            logger.warning(
                "::warning::%s Ep%s [%s]: spoken-text gate FAILED in shadow mode "
                "(%s) — the track ships; listen before trusting it.",
                getattr(config, "slug", "?"), episode_num, lang, report.summary())
    except _GateDone:
        pass
    except Exception as exc:  # noqa: BLE001 — the gate is best-effort in shadow
        payload["gate"] = "error"
        payload["error"] = str(exc)[:300]
        logger.warning("Ep%s [%s]: spoken-text gate errored (%s) — track unverified",
                       episode_num, lang, exc)
    try:
        _record_dub_gate(Path(output_dir), lang, episode_num, payload)
    except OSError as exc:
        logger.warning("Ep%s [%s]: could not write the gate sidecar: %s", episode_num, lang, exc)
    return payload


def generate_for_episode(
    config,
    episode_num: int,
    languages: List[str],
    *,
    voice_id: str,
    api_key: str,
    force: bool = False,
    dry_run: bool = False,
) -> Dict[str, str]:
    """Generate the requested language tracks for one episode.

    Re-reads the summaries record fresh, finds the finalized ``_tts.txt``, and
    for each language translates → validates → TTS → uploads → upserts the
    track. Returns a ``{lang: status}`` map where status is one of
    ``done`` / ``skip`` / ``rejected`` / ``rejected_skip`` / ``dryrun`` /
    ``no_audio_url``. A per-language failure never aborts the others.

    A validation-rejected language persists a ``{"status": "rejected",
    "attempts": N}`` marker on the track record (no ``audio_url``, so feeds /
    blog switchers ignore it) and is retried on later sweeps only until
    ``_MAX_TRANSLATION_ATTEMPTS`` — otherwise every sweep re-spends the
    translation LLM call forever.
    """
    output_dir = PROJECT_ROOT / config.episode.output_dir
    summaries_path = PROJECT_ROOT / config.publishing.summaries_json
    max_chars = config.tts.max_chars or tts.GROK_MAX_CHARS_PER_REQUEST

    _wrapper, records = load_summaries(summaries_path)
    rec = next((r for r in records if r.get("episode_num") == episode_num), None)
    if rec is None:
        logger.warning("multilingual: no summaries record for Ep%s", episode_num)
        return {}
    english_url = rec.get("audio_url", "")
    tts_file = find_tts_file(output_dir, episode_num)
    if not tts_file:
        logger.warning("multilingual: no _tts.txt for Ep%s in %s", episode_num, output_dir)
        return {}

    # Oct 20 2026: no breath-family tag reaches a dub's synthesis either —
    # the translation would carry it into the FR/RU track.
    from engine.utils import strip_breath_tags
    english_script = strip_breath_tags(tts_file.read_text(encoding="utf-8")).strip()
    en_title = rec.get("episode_title", "") or ""
    en_desc = english_hook(output_dir, episode_num) or en_title
    existing = rec.get("translations", {}) or {}

    results: Dict[str, str] = {}
    # Cost accounting — written to a per-episode multilingual credit_usage file
    # so the dashboard's multilingual spend stops reading $0 (the untracked
    # blind spot; June 2026). Charged: Grok TTS chars + the translation LLM.
    ml_cost = 0.0
    ml_chars = 0
    ml_langs_done: list[str] = []
    # Dec 30 2026: the translation calls are recorded at what xAI billed
    # (reasoning included), a rejected attempt too; the formula below prices
    # a track's text only when the replies carried no usage.
    ml_llm: dict = {"services": {"grok_api": {}}}
    ml_new = 0.0  # what the formula would have missed (weekly limits skip it)
    for lang in languages:
        prior = existing.get(lang) if isinstance(existing.get(lang), dict) else {}
        if lang in existing and not force:
            if prior.get("status") != "rejected":
                results[lang] = "skip"
                continue
            if int(prior.get("attempts") or 0) >= _MAX_TRANSLATION_ATTEMPTS:
                logger.info("Ep%s [%s]: rejected %s time(s) — not retrying "
                            "(use --force to override)", episode_num, lang,
                            prior.get("attempts"))
                results[lang] = "rejected_skip"
                continue
        # Check placement BEFORE the translation LLM call: an episode with no
        # English audio_url can never place a track, so translating it first
        # burned 1-2 full-script LLM calls per sweep for nothing.
        if not english_url:
            logger.warning("Ep%s [%s]: no English audio_url — cannot place track", episode_num, lang)
            results[lang] = "no_audio_url"
            continue
        try:
            translated = translate.translate_script(english_script, lang)
            t_title, t_desc = translate.translate_metadata(en_title, en_desc, lang)
        except translate.TranslationError as exc:
            logger.error("Ep%s [%s]: translation rejected — %s", episode_num, lang, exc)
            results[lang] = "rejected"
            rejected_cost = _take_translation_usage(ml_llm) or 0.0
            ml_cost += rejected_cost
            ml_new += rejected_cost
            if not dry_run:
                upsert_translation(summaries_path, episode_num, lang, {
                    "status": "rejected",
                    "attempts": int(prior.get("attempts") or 0) + 1,
                    "error": str(exc)[:300],
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                })
            continue

        if dry_run:
            results[lang] = "dryrun"
            continue

        local_mp3 = output_dir / f"{tts_file.stem.replace('_tts', '')}.{lang}.mp3"
        render_mastered_track(translated, lang, voice_id, api_key, local_mp3, max_chars)
        dur = ffprobe_duration(str(local_mp3))
        try:
            size_bytes = local_mp3.stat().st_size
        except OSError:
            size_bytes = 0

        # Persist the translated SCRIPT text (speech tags stripped) next to the
        # audio so the blog + summaries can offer the episode as READABLE text
        # in this language — reusing the translation already produced for TTS,
        # at no extra LLM cost. (Was previously discarded after synthesis.)
        from engine.utils import strip_speech_tags
        script_name = f"{tts_file.stem.replace('_tts', '')}.{lang}.txt"
        try:
            (output_dir / script_name).write_text(
                strip_speech_tags(translated).strip() + "\n", encoding="utf-8")
        except OSError as exc:
            logger.warning("Ep%s [%s]: could not save translated script: %s", episode_num, lang, exc)
            script_name = ""

        # Spoken-text gate (Sep 22 2026, shadow): BEFORE the R2 upload, so
        # the verdict exists for every track the feeds and the dubs ship.
        gate = _gate_dub_track(config, lang, local_mp3, translated, output_dir,
                               tts_file.stem.replace('_tts', ''), episode_num)
        if gate.get("gate") == "fail_enforce":
            # Oct 11 2026 (French): a track the gate refuses never reaches R2
            # or the feed. Recorded as a rejection so the existing retry cap
            # (_MAX_TRANSLATION_ATTEMPTS) re-synthesizes it once on the next
            # sweep and then stops — the defect class does not repeat.
            results[lang] = "gate_rejected"
            if not dry_run:
                upsert_translation(summaries_path, episode_num, lang, {
                    "status": "rejected",
                    "attempts": int(prior.get("attempts") or 0) + 1,
                    "error": "spoken_text_gate: " + "; ".join(gate.get("reasons") or [])[:280],
                    "spoken_text_gate": "fail_enforce",
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                })
            continue

        en_dur = ffprobe_duration(english_url)
        if en_dur and dur:
            logger.info("Ep%s LENGTH [%s]: %.0fs vs EN %.0fs (%+.0f%%)",
                        episode_num, lang, dur, en_dur, (dur - en_dur) / en_dur * 100.0)

        remote_key, public_url = derive_track_key_url(
            english_url, lang, config.storage.public_base_url)
        endpoint = os.getenv(config.storage.endpoint_env, "").strip()
        access_key = os.getenv(config.storage.access_key_env, "").strip()
        secret_key = os.getenv(config.storage.secret_key_env, "").strip()
        if all([endpoint, access_key, secret_key]):
            upload_to_r2(
                local_mp3, remote_key,
                bucket=config.storage.bucket,
                endpoint_url=endpoint, access_key=access_key, secret_key=secret_key,
                public_base_url=config.storage.public_base_url,
            )
        else:
            logger.warning("Ep%s [%s]: R2 creds unset — track left local at %s",
                           episode_num, lang, local_mp3)

        upsert_translation(summaries_path, episode_num, lang, {
            "audio_url": public_url,
            "title": t_title,
            "description": t_desc,
            "duration_sec": round(dur, 1) if dur else 0,
            # Exact enclosure byte length for the per-language podcast feed
            # (engine.language_feeds). Falls back to a duration estimate for
            # records that predate this field.
            "bytes": size_bytes,
            # Filename of the persisted translated script (read by the blog
            # generator to render the body in this language). Empty if the
            # write failed.
            "script_file": script_name,
            # Whisper JSON of this track (reused by the RU/FR dub engines)
            # and the shadow gate's verdict; the full report is in
            # digests/<slug>/spoken_text_gate.<lang>.json.
            "transcript_file": gate.get("transcript_file", ""),
            "spoken_text_gate": gate.get("gate", "off"),
            "generated_at": datetime.now(timezone.utc).isoformat(),
        })
        results[lang] = "done"
        billed = _take_translation_usage(ml_llm)
        formula = _estimate_track_cost(len(english_script), len(translated))
        if billed is None:
            ml_cost += formula
        else:
            ml_cost += _tts_cost(len(translated)) + billed
            ml_new += max(0.0, _tts_cost(len(translated)) + billed - formula)
        ml_chars += len(translated)
        ml_langs_done.append(lang)
        logger.info("Ep%s [%s]: done → %s", episode_num, lang, public_url)

    if (ml_langs_done or ml_cost > 0) and not dry_run:
        _write_ml_usage(output_dir, config, episode_num, rec.get("date", ""),
                        ml_cost, ml_chars, ml_langs_done,
                        llm=ml_llm["services"]["grok_api"].get("translation"),
                        newly_counted=ml_new)
    return results


def _take_translation_usage(mini: dict) -> Optional[float]:
    """Move what the translation calls since the last take were billed into
    *mini* (a tracker's ``services.grok_api``, step ``translation``) and
    return the dollars added; None when no reply carried usage, so the
    caller falls back to the formula. Never raises."""
    try:
        from engine.tracking import record_llm_usage_from_meta
        metas = translate.drain_usage()
        if not metas:
            return None
        step = mini["services"]["grok_api"].get("translation") or {}
        before = float(step.get("estimated_cost_usd") or 0.0)
        took = False
        for meta in metas:
            took = record_llm_usage_from_meta(mini, "translation", meta) or took
        if not took:
            return None
        step = mini["services"]["grok_api"]["translation"]
        step["calls"] = int(step.get("calls") or 0) + len(metas)
        return float(step.get("estimated_cost_usd") or 0.0) - before
    except Exception as exc:  # noqa: BLE001 - accounting never breaks a track
        logger.warning("multilingual: translation usage not recorded: %s", exc)
        return None


def _tts_cost(translated_chars: int) -> float:
    from engine.tracking import GROK_TTS_COST_PER_1K_CHARS
    return (translated_chars / 1000.0) * GROK_TTS_COST_PER_1K_CHARS


def _estimate_track_cost(english_chars: int, translated_chars: int) -> float:
    """Per-track translation cost: Grok TTS on the translated script + the
    translation LLM call, priced at the ACTUAL pinned translation model's
    rates (tokens ≈ chars/4). Until 2026-08-18 this hardcoded grok-4.3
    rates while the stage rode the floating grok-latest alias — a silent
    ~2.4x under-estimate once the alias resolved to 4.5/4.6."""
    from engine.tracking import GROK_PRICING, GROK_TTS_COST_PER_1K_CHARS
    from engine.translate import _TRANSLATION_MODEL
    tts_cost = (translated_chars / 1000.0) * GROK_TTS_COST_PER_1K_CHARS
    pr = GROK_PRICING.get(_TRANSLATION_MODEL) or GROK_PRICING.get(
        "grok-4.3", {"input_per_1m": 1.25, "output_per_1m": 2.50})
    llm_cost = ((english_chars / 4.0) / 1e6) * pr["input_per_1m"] \
        + ((translated_chars / 4.0) / 1e6) * pr["output_per_1m"]
    return tts_cost + llm_cost


def _write_ml_usage(output_dir, config, episode_num: int, date_str: str,
                    cost: float, chars: int, langs: list,
                    llm: Optional[dict] = None, newly_counted: float = 0.0) -> None:
    """Write a per-episode multilingual credit_usage file. The dashboard's
    aggregate_multilingual reads services.multilingual.estimated_cost_usd; the
    network episode-cost aggregator reads only grok_api/tts_api, so this file
    (multilingual-only) never double-counts."""
    import json
    ds = (date_str or datetime.now(timezone.utc).strftime("%Y-%m-%d"))[:10]
    path = output_dir / f"credit_usage_{ds}_ep{episode_num:03d}_multilingual.json"
    services: dict = {"multilingual": {
        "estimated_cost_usd": round(cost, 6),
        "languages": langs,
        "tracks": len(langs),
        "tts_chars": chars,
    }}
    if llm:
        # What the translation calls were billed (already inside the total
        # above): model, calls and tokens by kind, reasoning included.
        services["multilingual"]["llm"] = {
            k: (round(v, 6) if isinstance(v, float) else v) for k, v in llm.items()}
    try:
        # The dub Shorts' pictures share this file (engine/dub_shorts.py).
        images = json.loads(path.read_text(encoding="utf-8"))["services"]["image_api"]
        services["image_api"] = images
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        record = {
            "date": ds,
            "show": getattr(config, "name", None) or getattr(config, "slug", ""),
            "episode_number": episode_num,
            "services": services,
        }
        if newly_counted > 0:
            # The weekly spending limits were chosen against the formula's
            # figures; the breaker subtracts this (engine.tracking).
            record["newly_counted_usd"] = round(newly_counted, 6)
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:  # noqa: BLE001 — cost record must never block a run
        logger.warning("Ep%s: could not write multilingual usage: %s", episode_num, exc)


def auto_generate_after_publish(config, episode_num: int) -> Dict[str, str]:
    """Daily-pipeline entry point: generate all configured languages for the
    just-published episode when the show opts into ``multilingual.auto``.

    Fully non-blocking and self-guarding — returns an empty map (never raises)
    when multilingual is disabled, ``auto`` is off, the cloned voice ID isn't
    set, or anything fails. The caller must treat translation as best-effort so
    it can never break the English publish.
    """
    ml = getattr(config, "multilingual", None)
    if not (ml and ml.enabled and getattr(ml, "auto", False)):
        return {}
    languages = list(ml.languages) or list(translate.supported_languages())
    voice_id = resolve_multilingual_voice(config)
    if not voice_id:
        logger.warning("multilingual auto: skipping Ep%s — no voice_id (set the "
                       "show's tts.voice_id or %s)", episode_num, ml.cloned_voice_env)
        return {}
    try:
        api_key = grok_api_key()
    except RuntimeError as exc:
        logger.warning("multilingual auto: skipping Ep%s — %s", episode_num, exc)
        return {}
    try:
        results = generate_for_episode(
            config, episode_num, languages, voice_id=voice_id, api_key=api_key,
        )
        done = sorted(k for k, v in results.items() if v == "done")
        logger.info("multilingual auto: Ep%s generated %s", episode_num, done or "nothing new")
        return results
    except Exception as exc:  # noqa: BLE001 — translation must never block publish
        logger.error("multilingual auto: Ep%s failed (non-fatal) — %s", episode_num, exc)
        return {}
