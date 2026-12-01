"""Audio utility functions for the podcast generation pipeline.

Provides:
  - get_audio_duration(): cached ffprobe duration lookup
  - format_duration(): seconds -> HH:MM:SS or MM:SS string
  - normalize_voice(): ffmpeg highpass/lowpass/loudnorm/compressor chain with fallback
  - concatenate_audio(): sample-exact decoded join with edge fades, one encode
  - generate_transition_sting(): create a short audio sting with ffmpeg
  - concatenate_with_stings(): interleave section audio with sting transitions
  - mix_with_music(): full music mixing pipeline (intro/overlap/fadeout/silence/outro)

Music mixing supports three modes configured via YAML:
  1. Standard: single music file for intro + overlap + fadeout + outro (TST, PT)
  2. Delayed intro: voice_intro_delay > 0 shifts voice start so music plays alone
  3. Dual-music: separate background_music_path for the outro section (FF)
"""

import logging
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)


def _ffmpeg_escape(path: Path) -> str:
    """Escape a path for use inside an ffmpeg concat list file.

    ffmpeg concat list entries use ``file 'path'`` syntax where single quotes
    inside the path must be escaped as ``'\\''``.
    """
    return str(path.absolute()).replace("'", "'\\''")


_audio_duration_cache: Dict[Path, float] = {}

# ---------------------------------------------------------------------------
# Common encoding constants
# ---------------------------------------------------------------------------

_ENCODE_ARGS = ["-ar", "44100", "-c:a", "libmp3lame", "-b:a", "192k", "-preset", "fast"]

#: The encode of the MP3 a run_show episode publishes, and only that one:
#: the music shows' final mix (:func:`_final_mix_cmd`), the voice-only
#: master (:func:`master_voice_track`, also the translated tracks) and the
#: debut-song append. Dec 1 2026 (operator decision after the blind A/B,
#: Actions "Bitrate A/B", Tesla Ep682 and Top World Ep070): 128 kbps CBR
#: instead of ``-q:a 0`` VBR, which shipped at a measured 175-190 kbps on
#: the music shows and 140-150 on the voice-only ones. Each download is
#: about a third smaller (Tesla Ep682 13.4 MB -> 8.9 MB) and CBR gives
#: podcast apps an exact seek map. Intermediate pieces stay at their
#: higher settings so the published file is the only lossy step at 128,
#: and every join of already-published audio (Nerra Daily, Nerra
#: Personal, the back-catalogue re-master) keeps ``JOIN_MP3_ENCODE_ARGS``
#: so a 128 kbps segment is never encoded at 128 a second time.
PUBLISHED_MP3_ENCODE_ARGS = ["-c:a", "libmp3lame", "-b:a", "128k"]


# ---------------------------------------------------------------------------
# Duration helpers
# ---------------------------------------------------------------------------

def get_audio_duration(path: Path) -> float | None:
    """Return duration in seconds for an audio file, or *None* on failure.

    Results are cached to avoid redundant ``ffprobe`` calls within the
    same process.  Returns ``None`` (not ``0.0``) when the file is missing
    or unreadable so callers can distinguish errors from genuine 0-length
    audio.
    """
    if path in _audio_duration_cache:
        return _audio_duration_cache[path]

    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        duration = float(result.stdout.strip())
        _audio_duration_cache[path] = duration
        return duration
    except Exception as exc:
        logger.warning("Unable to determine duration for %s: %s", path, exc)
        return None


def format_duration(seconds: float) -> str:
    """Format duration in seconds to ``HH:MM:SS`` or ``MM:SS``."""
    if not seconds or seconds <= 0:
        return "00:00"

    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)

    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


# ---------------------------------------------------------------------------
# Voice normalization
# ---------------------------------------------------------------------------

def _voice_norm_codec_args(output_path: str) -> list:
    """Return codec arguments based on the output file extension.

    WAV outputs use lossless PCM; MP3 outputs use libmp3lame at 192 kbps.
    Using WAV for intermediates avoids lossy re-encoding when the audio
    will be processed further (e.g. music mixing).
    """
    if output_path.endswith(".wav"):
        return ["-c:a", "pcm_s16le"]
    return ["-c:a", "libmp3lame", "-b:a", "192k", "-preset", "fast"]


#: ``adeclick`` settings by strength. ``standard`` is ffmpeg's default (the
#: July 2026 chain). ``strong`` is the setting the Age of AI chain has used on
#: guest speech since October (``pipelines/voices/assemble_edit.RESTORE``):
#: Mira's Grok voice (``ara``) leaves ~1 transient click a minute through
#: the standard pass (Top World Ep037: 10 in 7.6 min against 1 in 9.8 min of
#: Patrick on SpaceX Ep145); ``strong`` measured 10 -> 3 on that episode.
#: It also touches ~3% of samples of clean speech, so it is chosen per
#: voice, never for the whole network (Oct 29 2026).
DECLICK_FILTERS = {
    "standard": "adeclick",
    "strong": "adeclick=w=75:t=2",
}

#: The voice chain's dynamics stage by name, and the one the network ships
#: (Nov 3 2026). ``legacy`` is the 4:1 compressor the chain has carried
#: since May 2026 — the May 8 retune moved its attack and makeup, never its
#: threshold or ratio. Measured on the six-month review: every show ships a
#: loudness range of 1.6-3.0 LU against 4.9-5.2 on NPR News Now and Up
#: First, and 90-99% of a show's 3-second windows sit within 2 LU of the
#: integrated value against 75% on NPR. This stage is the cause: NPR's own
#: file keeps LRA 4.7 through the final loudnorm alone, 4.8 through the
#: chain with no compressor, 2.8 through ``legacy`` and 4.1 through ``glue``
#: on the same pre-stages. ``glue`` is a 2:1 compressor whose soft knee
#: opens 3 dB under a -12 dB threshold: it catches a shouted sentence and
#: leaves the read alone (a -16 dB threshold is the fallback if a voice's
#: peaks read hot through it). The trial is two shows' YAML
#: (``audio.voice_dynamics: glue``: Tesla, a Patrick music show, and Top
#: World, a Mira show); every surface with no setting of its own — Nerra
#: Daily's Mira pieces, the translated tracks, the specials — reads
#: ``DEFAULT_VOICE_DYNAMICS``, so the network flips here, by one constant,
#: after the operator's A/B listen (landmine #17), and reverts the same way.
#: ``engine.tts_dialogue._match_turn_levels`` is upstream and unaffected;
#: a dialogue show may show more turn-to-turn drift with less compression,
#: so the DP Pod is listened to before any network flip.
VOICE_DYNAMICS = {
    "legacy": "acompressor=threshold=-20dB:ratio=4:attack=10:release=100:makeup=1",
    "glue": "acompressor=threshold=-12dB:ratio=2:attack=15:release=250:knee=6",
}
DEFAULT_VOICE_DYNAMICS = "legacy"


def voice_dynamics_filter(dynamics: Optional[str] = None) -> str:
    """The ``acompressor`` stage for *dynamics* (a :data:`VOICE_DYNAMICS`
    name); ``None`` or ``""`` is :data:`DEFAULT_VOICE_DYNAMICS`. An unknown
    name RAISES — a misspelt trial value must never ship the legacy chain
    under the trial's label (the readout would then measure nothing)."""
    name = dynamics or DEFAULT_VOICE_DYNAMICS
    try:
        return VOICE_DYNAMICS[name]
    except KeyError:
        raise ValueError(
            f"voice dynamics must be one of {sorted(VOICE_DYNAMICS)}, got {dynamics!r}"
        ) from None


def voice_chain_filters(*, denoise: bool = True, declick: str = "standard",
                        dynamics: Optional[str] = None) -> str:
    """The network's voice cleanup chain as one ffmpeg ``-af`` string.

    One owner for every voice the network publishes: the show voices go
    through it in :func:`normalize_voice` (see :func:`_voice_norm_full_cmd`
    for the history of each stage) and, since Oct 29 2026, Nerra Daily's
    and Nerra Personal's Mira links do too. Before that her pieces were
    loudness-normalized only, and her raw Grok audio carried 11 clicks in
    a 35-second intro and a pause floor ~3 dB hissier than a show's; the
    chain measured 11 -> 1 clicks and -67.3 -> -71.5 dB of pause hiss on
    the same intro.

    *dynamics* names the compressor stage (:data:`VOICE_DYNAMICS`); ``None``
    is the network's :data:`DEFAULT_VOICE_DYNAMICS`, so a caller that passes
    nothing follows the network value.
    """
    return (
        # ``afade=t=in:st=0:d=0.05`` (May 22 2026) ramps the very
        # first 50 ms of voice from silence to full level so the
        # WAV stream-copy concat with the prepended ``voice_silence``
        # block transitions smoothly. Without it, the first
        # non-zero sample of TTS audio jumped from absolute zero
        # to whatever the encoder produced — audible as a click /
        # tic right at the moment voice enters the mix. The afade
        # also covers any matching click at the apad-added trailing
        # silence boundary at the very end of the voice file.
        "afade=t=in:st=0:d=0.05:curve=tri,"
        "highpass=f=80,lowpass=f=15000,"
        + (f"{DECLICK_FILTERS.get(declick, 'adeclick')},afftdn=nr=9:nf=-42:tn=1,"
           if denoise else "")
        + "loudnorm=I=-18:TP=-1.5:LRA=11:linear=true,"
        + voice_dynamics_filter(dynamics) + ","
        "alimiter=level_in=1:level_out=0.95:limit=0.95"
    )


def _voice_norm_full_cmd(voice_in: str, voice_out: str,
                         *, denoise: bool = True, declick: str = "standard",
                         dynamics: Optional[str] = None) -> list:
    """Build the voice normalization ffmpeg command.

    Order matters — each stage operates on the output of the previous:

      1. highpass=80 Hz       — strip sub-bass rumble / TTS artifacts
      2. lowpass=15 kHz       — strip ultrasonic hiss above intelligibility
      2b. adeclick + afftdn   — impulsive-click repair + gentle broadband
                                denoise (July 16 2026, see below; skipped
                                when ``denoise`` is False)
      3. loudnorm I=-18      — voice-only LUFS target (mix gets re-norm'd to -16)
      4. acompressor         — the dynamics stage, by name (``VOICE_DYNAMICS``:
                                ``legacy`` 4:1, or ``glue`` 2:1 soft-knee; Nov 3
                                2026 — the 4:1 measured as the cause of every
                                show's 1.6-3.0 LU loudness range against NPR's 5)
      5. alimiter level_out=0.95 — peak protection, prevents clipping into mix

    July 16 2026 — hiss + tick cleanup (operator report: "audible hisses
    and ticks in recent podcast episodes"). Measured, not theory-driven:
    high-frequency energy DURING SPEECH rose ~2-3 dB between the Jul 1-2
    and Jul 16 episodes on two independent shows (Tesla 6-10 kHz -47.1 →
    -44.4 dBFS; FF -46.1 → -44.2) with the 1-4 kHz voice core flat — the
    repo's own chain was unchanged in that window, so the drift is
    upstream (Grok TTS output). ``adeclick`` (default params) repairs
    impulsive clicks (2 hard clicks measured in DP Pod Ep012; dialogue
    turns flow through this same chain), and ``afftdn=nr=9:nf=-42:tn=1``
    (noise-tracking FFT denoise, gentle 9 dB reduction) removes the
    broadband hiss. Efficacy verified on Tesla Ep543 before shipping:
    1-4 kHz untouched (-28.9 → -28.9), 6-10 kHz restored to the Jul-1
    reference (-44.4 → -46.8 vs ref -47.1), 10-14 kHz -56.4 → -61.0.
    Placed BEFORE loudnorm/compressor so makeup gain cannot re-amplify
    the noise the denoiser measures. Disable per show via
    ``audio.voice_denoise: false`` (landmine #17: A/B-listen the first
    episode after any change here).

    History: the chain briefly carried a 6.5 kHz -3 dB dip in May 2026
    to de-ess the original ``b4cusb2omvkz`` clone, which had a noisy
    high end. The replacement custom voice ``kdif6sqjcyiq`` (recorded
    on a better microphone) doesn't need it — Patrick's A/B against
    Tesla Ep457 / Ep459 showed the dip making the new voice feel
    duller without removing audible sibilance, so the dip was retired.
    Re-add it if a future voice clone reintroduces "s" / "sh" hiss.
    See landmine #17.

    May 8 2026 retune: operator caught ("bad audio artifacts that
    make it sound terrible in parts") the chain crushing voice
    dynamics. Two changes:

    - ``attack=1`` → ``attack=10`` (ms). The 1 ms attack was clamping
      down on every plosive / consonant transient before the ear
      could register them, leaving a lifeless "compressed-to-mush"
      delivery. 10 ms lets transients pass and only catches sustained
      energy — standard voice-compressor practice (NPR / podcast
      mastering chains land between 5–15 ms).
    - ``makeup=2`` → ``makeup=1`` (dB). The +2 dB makeup combined
      with the 4:1 compressor was lifting voice peaks above the
      ``alimiter`` ceiling (0.95), causing a hard limiter knee that
      sounded like clipping on enthusiastic delivery. +1 dB keeps
      perceived loudness without slamming the limiter.
    """
    filters = voice_chain_filters(denoise=denoise, declick=declick, dynamics=dynamics)
    return [
        "ffmpeg", "-y", "-threads", "0", "-i", voice_in,
        "-af", filters,
        "-ar", "44100", "-ac", "1",
    ] + _voice_norm_codec_args(voice_out) + [voice_out]


def _voice_norm_fallback_cmd(voice_in: str, voice_out: str) -> list:
    """Build the simplified fallback voice normalization command."""
    return [
        "ffmpeg", "-y", "-threads", "0", "-i", voice_in,
        # Same May 22 2026 silence-to-voice click fix as the full
        # chain — see the comment in _voice_norm_full_cmd.
        "-af",
        "afade=t=in:st=0:d=0.05:curve=tri,"
        "loudnorm=I=-18:TP=-1.5:LRA=11:linear=true",
        "-ar", "44100", "-ac", "1",
    ] + _voice_norm_codec_args(voice_out) + [voice_out]


def normalize_voice(input_path: Path, output_path: Path,
                    *, denoise: bool = True, declick: str = "standard",
                    dynamics: Optional[str] = None) -> Path:
    """Normalize voice audio with a multi-stage filter chain.

    Tries the full chain (highpass -> lowpass -> declick/denoise ->
    loudnorm -> compressor -> limiter).  If it fails (e.g. ffmpeg version
    mismatch), falls back to loudnorm only.

    ``denoise=False`` skips the July 2026 adeclick + afftdn stage
    (per-show opt-out via ``audio.voice_denoise: false``). ``dynamics``
    names the compressor stage (``VOICE_DYNAMICS``; per-show via
    ``audio.voice_dynamics``; ``None`` follows the network default).

    When *output_path* ends in ``.wav``, output is lossless PCM to avoid
    an unnecessary lossy encoding pass (useful when the result will be
    mixed with music and encoded to MP3 later).

    Returns *output_path* on success.
    """
    file_duration = get_audio_duration(input_path) or 0.0
    timeout_seconds = max(int(file_duration * 3) + 120, 600)

    try:
        logger.info("Attempting voice normalization with full filter chain...")
        cmd = _voice_norm_full_cmd(str(input_path), str(output_path),
                                   denoise=denoise, declick=declick, dynamics=dynamics)
        subprocess.run(cmd, check=True, capture_output=True, timeout=timeout_seconds)
        logger.info("Voice normalization (full chain) succeeded.")
    except subprocess.CalledProcessError:
        logger.warning("Full filter chain failed, falling back to loudnorm only...")
        cmd = _voice_norm_fallback_cmd(str(input_path), str(output_path))
        subprocess.run(cmd, check=True, capture_output=True, timeout=timeout_seconds)
        logger.info("Voice normalization (fallback) succeeded.")

    return output_path


#: The network's published loudness (Apple Podcasts / Spotify spec), the
#: same target ``_final_mix_cmd`` masters every show to.
PUBLISHED_LOUDNESS = "loudnorm=I=-16:TP=-1.5:LRA=11"

#: The same target as a number, and the band a shipped file may sit in
#: before a run says so (Nov 3 2026). 1.5 LU is the Personal builder's
#: correction threshold (``engine.personal_edition.SEGMENT_LOUDNESS_TOLERANCE_LU``,
#: pinned equal by tests/test_audio_loudness_metric_2026_11_03.py).
PUBLISHED_LOUDNESS_LUFS = -16.0
LOUDNESS_TOLERANCE_LU = 1.5

# ffmpeg's ebur128 summary block, as printed on stderr after the decode:
#
#     Integrated loudness:
#       I:         -16.2 LUFS
#       ...
#     Loudness range:
#       LRA:         6.1 LU
#       ...
#     True peak:
#       Peak:       -1.5 dBFS
#
# (the true-peak unit is printed as dBFS; the figure IS the true peak in
# dBTP when the filter runs with ``peak=true``). A silent file prints
# ``-inf`` for the peak, which no pattern below matches: that key is None.
_EBUR_I_RE = re.compile(r"^\s*I:\s+(-?[\d.]+)\s+LUFS", re.M)
_EBUR_LRA_RE = re.compile(r"^\s*LRA:\s+(-?[\d.]+)\s+LU\b", re.M)
_EBUR_TP_RE = re.compile(r"True peak:\s*\n\s*Peak:\s+(-?[\d.]+)\s+dB", re.M)


def measure_loudness(path: Path, *, timeout: int = 600) -> Optional[Dict[str, Optional[float]]]:
    """Integrated loudness, loudness range and true peak of one audio file,
    from ONE ``ffmpeg -af ebur128=peak=true`` decode (seconds for a
    half-hour episode).

    Returns ``{"I": LUFS, "LRA": LU, "TP": dBTP}`` or ``None`` when ffmpeg
    cannot say (missing binary, unreadable file, timeout, no summary) —
    never a zero, never an exception. ``I`` is always a float when a dict
    comes back; ``LRA`` / ``TP`` may be ``None`` for a figure ffmpeg did
    not print as a number (``-inf`` on silence).

    Nov 3 2026: three shows shipped 208 episodes at -25 LUFS against the
    published -16 and nothing read the number — ``audio_duration_s`` was
    the only thing the pipeline recorded about its audio. This is the one
    reader; ``engine.personal_edition.measure_lufs`` wraps it.
    """
    try:
        proc = subprocess.run(
            ["ffmpeg", "-nostats", "-hide_banner", "-i", str(path),
             "-af", "ebur128=peak=true", "-f", "null", "-"],
            capture_output=True, text=True, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 — a measurement, never a blocker
        logger.warning("Loudness measurement failed for %s: %s", path, exc)
        return None
    stderr = proc.stderr or ""
    idx = stderr.rfind("Summary:")
    if idx < 0:
        logger.warning("Loudness measurement produced no ebur128 summary for %s", path)
        return None
    summary = stderr[idx:]

    def _num(rx):
        m = rx.search(summary)
        if not m:
            return None
        try:
            return float(m.group(1))
        except ValueError:
            return None

    integrated = _num(_EBUR_I_RE)
    if integrated is None:
        logger.warning("Loudness summary carried no integrated figure for %s", path)
        return None
    return {"I": integrated, "LRA": _num(_EBUR_LRA_RE), "TP": _num(_EBUR_TP_RE)}


def master_voice_track(input_path: Path, output_path: Path, *,
                       denoise: bool = True, declick: str = "standard",
                       dynamics: Optional[str] = None) -> Path:
    """A voice-only track finished like a show: the voice chain, then the
    published -16 LUFS. For audio that reaches a listener without going
    through :func:`mix_with_music` (the translated tracks, and since Nov 3
    2026 the shows with no music file).

    Nov 3 2026: Unintended Consequences, Vancouver and Collingwood — the
    three run_show shows with no ``audio.music_file`` — shipped every
    episode at -25 LUFS (161 + 41 + 6 episodes, and their slot in Nerra
    Daily beside neighbours at -16.5): ``normalize_voice`` ends on the
    chain's ``loudnorm=I=-18`` + 4:1 compressor, which lands ~7.6 dB under
    its own target, and only the music mix's final ``loudnorm=I=-16`` ever
    recovered it. The voice-only path calls this instead.

    Oct 29 2026: the FR/RU/ES tracks shipped Grok's raw output, measured at
    -26 LUFS against the English episodes' -16, so every per-language feed
    and every @NerraRU / @NerraFR dub played 10 dB quiet (YouTube turns a
    quiet video down never up), with no declick or denoise. A ``.mp3``
    output is encoded once at ``PUBLISHED_MP3_ENCODE_ARGS``; a ``.wav``
    stays PCM.
    """
    out = str(output_path)
    codec = (["-c:a", "pcm_s16le"] if out.lower().endswith(".wav")
             else list(PUBLISHED_MP3_ENCODE_ARGS))
    duration = get_audio_duration(Path(input_path)) or 0.0
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(input_path),
         "-af", voice_chain_filters(denoise=denoise, declick=declick, dynamics=dynamics)
         + "," + PUBLISHED_LOUDNESS,
         "-ar", "44100", "-ac", "1", *codec, out],
        check=True, capture_output=True, timeout=max(600, int(duration * 3) + 120),
    )
    _audio_duration_cache.pop(Path(output_path), None)
    return Path(output_path)


# ---------------------------------------------------------------------------
# Audio concatenation
# ---------------------------------------------------------------------------

#: Length of the fade applied to both edges of every piece a join splices.
#: A piece that ends mid-waveform next to one that starts at a different
#: sample value is a step, and a step is a click; 6 ms is below anything a
#: listener hears as a fade and long enough to remove the step.
JOIN_EDGE_FADE_SECONDS = 0.006

#: The final encode of a joined MP3 when the caller names none: the shows'
#: own archival master setting, and the ONE owner of the network's master
#: encode. VBR ``-q:a 0``, never a CBR cap: the shows' master, Nerra Daily
#: (``engine.daily_edition.EDITION_ENCODE_ARGS`` ends on it), Nerra
#: Personal and the Nerra Voices edit and narration all import it. Nov 3
#: 2026: The Age of AI was the only published file at ``-b:a 128k`` CBR
#: mono (``pipelines/voices/assemble_edit.py`` and ``narrate.py`` each
#: carried their own copy of the encode). A caller adds its own ``-ar`` /
#: ``-ac`` in front; the bitrate a mono 48 kHz speech file lands at under
#: this setting is the encoder's, not a number anything here promises.
JOIN_MP3_ENCODE_ARGS = ["-c:a", "libmp3lame", "-q:a", "0"]


def _probe_audio_format(path: Path) -> tuple:
    """``(sample_rate, channels)`` of *path*'s first audio stream, or
    ``(None, None)`` when ffprobe cannot read it."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a:0",
             "-show_entries", "stream=sample_rate,channels",
             "-of", "default=noprint_wrappers=1", str(path)],
            capture_output=True, text=True, check=True, timeout=60,
        ).stdout
    except Exception:
        return None, None
    fields = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    try:
        return int(fields.get("sample_rate") or 0) or None, int(fields.get("channels") or 0) or None
    except ValueError:
        return None, None


def _join_encode_args(output_path: Path) -> list:
    suffix = output_path.suffix.lower()
    if suffix == ".wav":
        return ["-c:a", "pcm_s16le"]
    if suffix == ".flac":
        return ["-c:a", "flac"]
    return list(JOIN_MP3_ENCODE_ARGS)


def concatenate_audio(file_list: List[Path], output_path: Path, *,
                      encode_args: Optional[Sequence[str]] = None,
                      edge_fade: float = JOIN_EDGE_FADE_SECONDS) -> Path:
    """Join *file_list* end to end into *output_path*, sample-exact.

    Every input is DECODED, its two edges get a *edge_fade* fade, and the
    result is encoded once (*encode_args*, else by the output's suffix:
    WAV and FLAC lossless, MP3 at the shows' ``-q:a 0``). Returns
    *output_path*.

    Oct 29 2026: this used the concat demuxer with ``-c copy``, which joins
    MP3 files frame by frame and keeps each file's encoder delay, padding
    and info frame. Measured on Nerra Daily Ep070: every join carried
    ~39 ms of digital silence (1,735 samples) and a hard step from the
    last sample of one piece to the first of the next, which a listener
    hears as a click at every handoff. The decoder honours the LAME
    gapless header, so a decoded join adds 0.0 ms.
    """
    if not file_list:
        raise ValueError("concatenate_audio needs at least one input")
    sample_rate, _ = _probe_audio_format(file_list[0])
    sample_rate = sample_rate or 44100
    channels = max((_probe_audio_format(p)[1] or 1) for p in file_list)
    layout = "mono" if channels == 1 else "stereo"

    cmd: List[str] = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for fp in file_list:
        cmd += ["-i", str(fp)]
    parts: List[str] = []
    for i, fp in enumerate(file_list):
        chain = [f"aresample={sample_rate}",
                 f"aformat=sample_fmts=fltp:sample_rates={sample_rate}:channel_layouts={layout}"]
        if edge_fade > 0:
            chain.append(f"afade=t=in:st=0:d={edge_fade:.3f}")
            duration = get_audio_duration(Path(fp))
            if duration and duration > 2 * edge_fade:
                chain.append(f"afade=t=out:st={duration - edge_fade:.3f}:d={edge_fade:.3f}")
        parts.append(f"[{i}:a]" + ",".join(chain) + f"[p{i}]")
    labels = "".join(f"[p{i}]" for i in range(len(file_list)))
    graph = ";".join(parts) + f";{labels}concat=n={len(file_list)}:v=0:a=1[out]"
    # Nov 11 2026: published MP3s carry ID3 chapters now
    # (engine.audio_chapters), and ffmpeg copies chapters from the first
    # input that has any unless told otherwise, so a join of several
    # episodes would ship the first one's chapter list. Never inherit.
    cmd += ["-filter_complex", graph, "-map", "[out]", "-map_chapters", "-1"]
    args = list(encode_args) if encode_args is not None else _join_encode_args(Path(output_path))
    if "-ar" not in args:
        args = ["-ar", str(sample_rate)] + args
    if "-ac" not in args:
        args = ["-ac", str(channels)] + args
    cmd += args + [str(output_path)]
    total = sum((get_audio_duration(Path(p)) or 0.0) for p in file_list)
    subprocess.run(cmd, check=True, capture_output=True,
                   timeout=max(600, int(total) + 300))
    _audio_duration_cache.pop(Path(output_path), None)
    return output_path


# ---------------------------------------------------------------------------
# Transition sting generation
# ---------------------------------------------------------------------------

def _generate_sting_cmd(output_path: str) -> list:
    """Build the ffmpeg command to generate a short transition sting.

    Creates a ~0.15 s two-tone chime (880 Hz + 1320 Hz) with quick
    fade-in/out, suitable as a subtle section break marker.
    """
    return [
        "ffmpeg", "-y", "-threads", "0",
        "-f", "lavfi", "-i", "sine=frequency=880:duration=0.15",
        "-f", "lavfi", "-i", "sine=frequency=1320:duration=0.15",
        "-filter_complex",
        "[0][1]amix=inputs=2,"
        "afade=t=in:d=0.05,"
        "afade=t=out:st=0.1:d=0.05,"
        "adelay=100|100",
        "-ar", "44100", "-ac", "1",
        "-c:a", "libmp3lame", "-b:a", "192k", "-preset", "fast",
        output_path,
    ]


def generate_transition_sting(output_path: Path) -> Path:
    """Generate a short audio transition sting if it doesn't already exist.

    The sting is a subtle two-tone chime (~0.15 s) generated with ffmpeg's
    sine wave synthesiser.  Safe to call multiple times — skips generation
    if the file already exists.

    Returns *output_path* on success.
    """
    if output_path.exists():
        logger.info("Transition sting already exists: %s", output_path)
        return output_path

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = _generate_sting_cmd(str(output_path))
    subprocess.run(cmd, check=True, capture_output=True)
    logger.info("Generated transition sting: %s", output_path)
    return output_path


def _sting_padding_cmd(sting_path: str, padded_out: str,
                       pre_silence: float = 0.4,
                       post_silence: float = 0.4) -> list:
    """Build command to wrap a sting with silence padding.

    Produces: [pre_silence] + [sting] + [post_silence] so transitions
    have a natural breathing room around them.
    """
    return [
        "ffmpeg", "-y", "-threads", "0",
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
        "-t", f"{pre_silence:.2f}",
        "-i", sting_path,
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
        "-t", f"{post_silence:.2f}",
        "-filter_complex",
        "[0][1][2]concat=n=3:v=0:a=1",
        "-ar", "44100", "-ac", "1",
        "-c:a", "libmp3lame", "-b:a", "192k", "-preset", "fast",
        padded_out,
    ]


def concatenate_with_stings(
    section_files: List[Path],
    output_path: Path,
    *,
    sting_path: Optional[Path] = None,
    pre_silence: float = 0.4,
    post_silence: float = 0.4,
) -> Path:
    """Concatenate section audio files with transition stings between them.

    If *sting_path* is ``None`` or doesn't exist, falls back to plain
    concatenation without stings.

    Parameters
    ----------
    section_files:
        Ordered list of per-section MP3 files from TTS.
    output_path:
        Where to write the combined voice track.
    sting_path:
        Path to the transition sting audio file.
    pre_silence:
        Seconds of silence before the sting.
    post_silence:
        Seconds of silence after the sting.

    Returns
    -------
    Path
        The *output_path* that was written.
    """
    if len(section_files) <= 1 or not sting_path or not sting_path.exists():
        # Fall back to plain concatenation
        if len(section_files) == 1:
            # Just copy/re-encode the single file
            import shutil
            shutil.copy2(section_files[0], output_path)
            return output_path
        return concatenate_audio(section_files, output_path)

    with tempfile.TemporaryDirectory(dir=output_path.parent) as tmp_str:
        tmp_dir = Path(tmp_str)

        # Create a padded sting (silence + sting + silence)
        padded_sting = tmp_dir / "padded_sting.mp3"
        cmd = _sting_padding_cmd(
            str(sting_path), str(padded_sting),
            pre_silence=pre_silence, post_silence=post_silence,
        )
        subprocess.run(cmd, check=True, capture_output=True)

        # Build the interleaved file list: section, sting, section, sting, ...
        interleaved: List[Path] = []
        for i, section_file in enumerate(section_files):
            interleaved.append(section_file)
            if i < len(section_files) - 1:
                interleaved.append(padded_sting)

        # Concatenate with chained acrossfades. Operator caught
        # (May 8 2026) audible clicks/ticks at every section boundary
        # — Grok TTS chunks frequently end at non-zero amplitude (no
        # trailing fade-out), and the previous ``-f concat`` demuxer
        # joined them straight into the silent leading edge of
        # ``padded_sting`` with no smoothing. The amplitude
        # discontinuity at each junction was the audible "click".
        # Chained ``acrossfade`` operations crossfade every junction
        # by 30 ms — long enough to mask the discontinuity, short
        # enough to be imperceptible as content overlap.
        #
        # The total output is shorter than the naive sum by
        # (n_inputs - 1) * 0.03 s. For a typical 5-section episode
        # with 4 stings, that's 8 junctions × 30 ms = 240 ms ≈ 0.24 s
        # off a 6-minute mix — well within natural pacing variance.
        n_inputs = len(interleaved)
        if n_inputs >= 2:
            input_args: List[str] = []
            for fp in interleaved:
                input_args.extend(["-i", str(fp)])
            # Build the chained acrossfade filter graph.
            # First pair: [0:a][1:a]acrossfade...[a1]
            # Subsequent: [a{i}][{i+1}:a]acrossfade...[a{i+1}]
            xfade = "acrossfade=d=0.03:c1=tri:c2=tri"
            chain_parts: List[str] = [
                f"[0:a][1:a]{xfade}[a1]"
            ]
            for i in range(2, n_inputs):
                prev = f"[a{i - 1}]"
                this = f"[{i}:a]"
                label = "[out]" if i == n_inputs - 1 else f"[a{i}]"
                chain_parts.append(f"{prev}{this}{xfade}{label}")
            filter_complex = ";".join(chain_parts)
            cmd = [
                "ffmpeg", "-y", "-threads", "0",
                *input_args,
                "-filter_complex", filter_complex,
                "-map", "[out]",
                "-c:a", "libmp3lame", "-q:a", "2",
                str(output_path),
            ]
        else:
            # Single input — just re-encode (preserves prior behaviour
            # for the n=1 corner case the outer guard mostly handles).
            cmd = [
                "ffmpeg", "-y", "-threads", "0",
                "-i", str(interleaved[0]),
                "-c:a", "libmp3lame", "-q:a", "2",
                str(output_path),
            ]
        subprocess.run(cmd, check=True, capture_output=True)

    logger.info(
        "Concatenated %d sections with stings → %s",
        len(section_files), output_path,
    )
    return output_path


# ---------------------------------------------------------------------------
# Music segment command builders (match test_audio_commands.py exactly)
# ---------------------------------------------------------------------------

def _music_intro_cmd(music_in: str, intro_out: str,
                     duration: int = 5, volume: float = 0.6) -> list:
    """Intro segment plays at *volume* throughout; the smooth taper
    into the overlap segment is now handled by ``acrossfade`` at the
    timeline-build stage instead of a 2s tail-fade here. The old
    tail-fade left the music dropping to silence right when voice
    started — operator caught this as ``music cuts off too soon``
    on TST Ep465 (May 6 2026).

    The ``afade=t=in:d=0.05`` at the start (May 22 2026) eliminates
    the audible click that occurred when a music MP3 with a non-zero
    first sample (any DC offset, attack transient, or non-fade
    encoded master) was played at full ``intro_volume`` from sample
    zero. Operator caught "audio tics and hisses at the start of
    music" on the May 22 episodes. A 50 ms linear ramp is short
    enough to be imperceptible as a fade but long enough to remove
    the discontinuity that produces the click. ``curve=tri`` (linear
    triangular) keeps the ramp simple and click-free across every
    music file in the assets/ directory."""
    return [
        "ffmpeg", "-y", "-threads", "0", "-i", music_in, "-t", str(duration),
        "-af",
        f"afade=t=in:st=0:d=0.05:curve=tri,volume={volume}",
        "-ar", "44100", "-ac", "2",
        "-c:a", "libmp3lame", "-b:a", "192k", "-preset", "fast",
        intro_out,
    ]


def _music_overlap_cmd(music_in: str, overlap_out: str,
                       start: int = 5, duration: int = 3,
                       volume: float = 0.5) -> list:
    """Overlap segment plays at *volume* throughout. Boundary fades
    (intro→overlap and overlap→fadeout) are handled by ``acrossfade``
    at the timeline-build stage — see ``_music_acrossfade_cmd``.
    The previous 1s fade-in / 0.5s fade-out at the segment edges
    produced the audible micro-cuts the operator heard."""
    return [
        "ffmpeg", "-y", "-threads", "0", "-i", music_in,
        "-ss", str(start), "-t", str(duration),
        "-af", f"volume={volume}",
        "-ar", "44100", "-ac", "2",
        "-c:a", "libmp3lame", "-b:a", "192k", "-preset", "fast",
        overlap_out,
    ]


#: The fade curve of every music piece that is meant to reach silence.
#: Nov 3 2026: ``log`` holds within 2 dB of unity for ~97% of the fade and
#: plunges in the last 1%, so the YAML's "10 s log fade-out to silence"
#: shipped as a 3 dB dip and a hard cut on every music show since the module
#: was written; ``qsin`` reaches -21 dB over a 10 s fade and -40 in its last
#: second (measured on a sine, ``docs/reviews/network_review_2026_11_03.md``).
FADE_CURVE = "qsin"


def _music_fadeout_cmd(music_in: str, fadeout_out: str,
                       start: int = 8, duration: int = 18,
                       volume: float = 0.4) -> list:
    # ``-ss``/``-t`` are INPUT options here (before ``-i``). Nov 3 2026: as
    # output options the filter graph saw the source from t=0, the fade ran
    # over source 0-30 s and the output window kept source 18-48 s: 12 s of
    # music and 18 s of digital silence under the opening on every music
    # show since Feb 16 2026 — the operator's "music cuts off too soon".
    return [
        "ffmpeg", "-y", "-threads", "0",
        "-ss", str(start), "-t", str(duration), "-i", music_in,
        "-af", f"volume={volume},afade=t=out:curve={FADE_CURVE}:st=0:d={duration}",
        "-ar", "44100", "-ac", "2",
        "-c:a", "libmp3lame", "-b:a", "192k", "-preset", "fast",
        fadeout_out,
    ]


def _music_outro_cmd(music_in: str, outro_out: str,
                     duration: int = 30, volume: float = 0.4,
                     fade_in_duration: int = 2,
                     fade_out_start: int = 27,
                     fade_out_duration: int = 3) -> list:
    # ``afade=d=0`` is undefined behaviour in ffmpeg; skip the fade-in
    # filter entirely when ``fade_in_duration <= 0`` so the outro
    # plays at full ``volume`` from t=0.  Operator preference, May
    # 15 2026 — any fade-in let listeners interpret the post-voice
    # silence as "audio ended" before the music ramped up.
    af_parts = [f"volume={volume}"]
    if fade_in_duration > 0:
        af_parts.append(
            f"afade=t=in:curve=log:st=0:d={fade_in_duration}"
        )
    # The outro's fade-out reaches silence (FADE_CURVE); the fade-in keeps
    # ``log`` on purpose — it rises fast, which is the May 15 preference.
    af_parts.append(
        f"afade=t=out:curve={FADE_CURVE}:st={fade_out_start}:d={fade_out_duration}"
    )
    return [
        "ffmpeg", "-y", "-threads", "0",
        "-stream_loop", "-1", "-i", music_in, "-t", str(duration),
        "-af", ",".join(af_parts),
        "-ar", "44100", "-ac", "2",
        "-c:a", "libmp3lame", "-b:a", "192k", "-preset", "fast",
        outro_out,
    ]


def _silence_cmd(duration_seconds: float, silence_out: str) -> list:
    return [
        "ffmpeg", "-y", "-threads", "0",
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
        "-t", str(duration_seconds),
        "-c:a", "libmp3lame", "-b:a", "192k", "-preset", "fast",
        silence_out,
    ]


def _mono_silence_cmd(duration_seconds: float, silence_out: str) -> list:
    """Generate mono silence matching the normalized voice format.

    Output codec adapts to the file extension: WAV for lossless
    intermediates, MP3 for final output.
    """
    codec = (
        ["-c:a", "pcm_s16le"]
        if silence_out.endswith(".wav")
        else ["-c:a", "libmp3lame", "-b:a", "192k", "-preset", "fast"]
    )
    return [
        "ffmpeg", "-y", "-threads", "0",
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
        "-t", str(duration_seconds),
    ] + codec + [silence_out]


def _music_concat_cmd(concat_list: str, music_full_out: str) -> list:
    # Re-encode MP3 output to eliminate frame boundary artifacts
    # (pops/clicks/overlapping samples) that occur with -c copy.
    # WAV output uses stream copy (no frame boundary issues with PCM).
    if music_full_out.endswith(".wav"):
        codec = ["-c", "copy"]
    else:
        codec = list(_ENCODE_ARGS)
    return [
        "ffmpeg", "-y", "-threads", "0",
        "-f", "concat", "-safe", "0", "-i", concat_list,
    ] + codec + [music_full_out]


def _music_acrossfade_cmd(
    segment_files: List[Path],
    crossfade_seconds: float,
    music_full_out: str,
) -> list:
    """Stitch *segment_files* using ``acrossfade`` so the boundaries
    overlap and crossfade rather than butting against each other.

    The pure ``-f concat`` approach produces audible cuts at every
    segment boundary because each segment ends and the next starts
    *instantly* — even short internal fades inside the segments
    aren't enough to mask the level discontinuity. Operator caught
    this on TST Ep465 (May 6 2026): the intro→overlap and
    overlap→fadeout transitions sounded like the music was being
    chopped. ``acrossfade`` fixes it by playing the tail of segment
    A simultaneously with the head of segment B over a
    ``crossfade_seconds`` window, with equal-power ``qsin`` curves
    on both sides so the perceived loudness stays flat across the
    boundary.

    Note: each segment must be at least ``crossfade_seconds`` long.
    With current defaults (intro=25, overlap=10, fadeout=20, outro=60)
    a 2-second crossfade is comfortably under all of them. Silence
    segments are typically minutes long.
    """
    if not segment_files:
        raise ValueError("Need at least one segment file")
    if len(segment_files) == 1:
        # Single segment — nothing to crossfade. Just transcode.
        return [
            "ffmpeg", "-y", "-threads", "0",
            "-i", str(segment_files[0]),
        ] + list(_ENCODE_ARGS) + [music_full_out]

    cmd = ["ffmpeg", "-y", "-threads", "0"]
    for fp in segment_files:
        cmd.extend(["-i", str(fp)])

    # Build a chained acrossfade filter. Each step crossfades the
    # accumulator with the next input.
    parts = []
    prev_label = "[0:a]"
    for i in range(1, len(segment_files)):
        out_label = "[mix]" if i == len(segment_files) - 1 else f"[a{i}]"
        parts.append(
            f"{prev_label}[{i}:a]"
            f"acrossfade=d={crossfade_seconds}:c1=qsin:c2=qsin"
            f"{out_label}"
        )
        prev_label = out_label
    filter_complex = ";".join(parts)

    cmd.extend([
        "-filter_complex", filter_complex,
        "-map", "[mix]",
    ])
    cmd.extend(list(_ENCODE_ARGS))
    cmd.append(music_full_out)
    return cmd


def _final_mix_cmd(
    voice_in: str, music_in: str, final_out: str,
    *, voice_pad_seconds: float = 30.0,
) -> list:
    """Voice + music final mix with sidechain ducking + EBU R128 loudnorm.

    Filter graph stages:

      1. ``apad`` — pad the voice input with ``voice_pad_seconds`` of
         trailing silence so it remains the same length as music_full.
         Without this pad, ``sidechaincompress`` truncates the output
         when the voice (sidechain trigger) ends, causing the music
         outro to be cut short.  Operator caught this network-wide
         on May 16 2026 (TST Ep474 + every other show that day) —
         every episode had ~10s of post-voice content instead of the
         intended ``outro_duration`` (30s).  The pad should equal the
         configured ``outro_duration`` so the voice "ends" at the
         same timeline position the music outro ends.
      2. ``asplit`` — duplicate the (padded) voice signal so it can
         drive both the sidechain compressor (as the trigger) and
         the final amix (as audio).
      3. ``sidechaincompress`` — when voice is present, music is
         pulled down 8 dB; when voice pauses (or after the pad
         starts), music rises smoothly. ``threshold=-30 dB`` and
         ``ratio=8`` mean even modest voice levels duck the music; the
         ``attack=50 ms`` / ``release=600 ms`` pair gives broadcast
         feel (slow enough not to clamp mid-syllable, long enough to
         hold through natural pauses without "pumping" back in).
         ``level_sc=2`` doubles the trigger sensitivity so quieter
         narration still ducks the bed reliably.

         May 8 2026 retune: was ``attack=20 / release=300``. The 20 ms
         attack ducked music DURING vowel onsets so listeners heard
         music dip right when a word started — the audible "pumping"
         operator complained about. 50 ms attack tracks vowel envelope
         instead of transient. 600 ms release holds ducking through
         pauses between sentences, eliminating the "music comes back
         then dips again" cycle that broke immersion.
      4. ``amix`` — sums (padded) voice + ducked music. Both inputs
         now have the same length, so ``duration=longest`` produces
         the expected full music_full duration.
      5. ``loudnorm I=-16`` — final integrated-loudness target. Apple
         Podcasts and Spotify both auto-normalize listener-side, so
         episodes well under -16 LUFS get attenuated and feel quiet
         next to NPR-mastered shows. ``TP=-1.5`` keeps headroom to
         absorb true-peak intersample peaks without clipping.
         ``LRA=11`` preserves natural dynamics (a denser LRA
         flatlines the audio).

    Final encode is ``PUBLISHED_MP3_ENCODE_ARGS`` (128 kbps CBR since
    Dec 1 2026; ``-q:a 0`` VBR before, which shipped at 175-190 kbps).
    """
    return [
        "ffmpeg", "-y", "-threads", "0",
        "-i", voice_in, "-i", music_in,
        "-filter_complex",
        # Nov 3 2026: the voice branch is made stereo BEFORE amix. With a
        # mono voice and a stereo theme, amix negotiated the mono layout and
        # ``-ac 2`` duplicated it — every shipped file was dual-mono (L-R
        # vs mid -210 dB) although the themes are wide (-3 dB) and the
        # references carry width. A centred voice over a stereo bed is the
        # standard podcast picture; the voice itself is unchanged.
        f"[0:a]apad=pad_dur={voice_pad_seconds},afade=t=in:st=0:d=0.04:curve=tri,asplit=2[voice_mono][voice_sc];"
        "[voice_mono]aformat=channel_layouts=stereo[voice_mix];"
        "[1:a][voice_sc]sidechaincompress="
        "threshold=-30dB:ratio=8:attack=50:release=600:level_sc=2"
        "[music_ducked];"
        "[voice_mix][music_ducked]amix=inputs=2:duration=longest:dropout_transition=2[mixed];"
        "[mixed]loudnorm=I=-16:TP=-1.5:LRA=11[out]",
        "-map", "[out]",
        "-ar", "44100", "-ac", "2",
        *PUBLISHED_MP3_ENCODE_ARGS,
        final_out,
    ]


# ---------------------------------------------------------------------------
# Full music mixing pipeline
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Story-change cues (Oct 14 2026)
# ---------------------------------------------------------------------------
#
# The Oct 13 story break was a fixed 1.2 s of digital silence on top of the
# voice's own ~0.45 s pause. Mid-episode there is no music under the voice
# (the opening bed fades out by ~48 s), so every story change was 1.6-1.7 s
# of dead air against a 0.35 s median sentence gap, and the operator heard
# it as forced. A produced news show marks a story change with a short
# breath of its own music; this is that cue. Each one is a different bar of
# the show's theme (taken from its steady body, not a quiet passage),
# faded in and out so it never starts or stops on a hard edge.

#: Length of one cue, its fades, and how loud it sits (same scale as the
#: ``*_volume`` knobs — the opening bed's tail runs at 0.3).
BREATHER_SECONDS = 2.6
BREATHER_FADE_IN = 0.35
BREATHER_FADE_OUT = 1.7
BREATHER_VOLUME = 0.09  # Oct 14 2026 evening: 0.22 played ~4.7 dB under the voice on the shipped mixes (loudnorm lifts an exposed gap); 0.09 measures ~12 dB under on a real voice through _final_mix_cmd
#: The cue starts this long before the pause so its fade-in is already
#: under way when the last word ends (the sidechain holds it down until
#: then).
BREATHER_LEAD = 0.15


def _theme_loudness(music_path: Path, window: float = 0.5) -> List[float]:
    """Per-window RMS (dBFS) of *music_path*, mono 8 kHz — pure Python, no
    numpy: the music mix must not grow a dependency for a cue."""
    import array
    import math

    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(music_path), "-ac", "1", "-ar", "8000",
         "-f", "s16le", "-"],
        capture_output=True, timeout=120,
    )
    samples = array.array("h")
    samples.frombytes(proc.stdout[: len(proc.stdout) // 2 * 2])
    hop = int(8000 * window)
    out: List[float] = []
    for i in range(0, len(samples) - hop + 1, hop):
        chunk = samples[i:i + hop]
        ms = sum(v * v for v in chunk) / hop
        out.append(20 * math.log10(math.sqrt(ms) / 32768 + 1e-9))
    return out


def breather_offsets(music_path: Path, count: int, *,
                     duration: float = BREATHER_SECONDS,
                     skip_seconds: float = 8.0) -> List[float]:
    """Source offsets (seconds into the theme) for *count* cues.

    Candidate windows are the ones whose loudness stays within 4 dB of the
    theme's median across the whole cue — the body of the track, never its
    build-up, a breakdown or the tail. Cues are spread evenly over those
    candidates so consecutive story changes play different bars;
    deterministic for a given file.
    """
    window = 0.5
    levels = _theme_loudness(music_path, window)
    if not levels or count <= 0:
        return [skip_seconds] * max(count, 0)
    span = max(1, int(round(duration / window)))
    ordered = sorted(levels)
    median = ordered[len(ordered) // 2]
    start_i = int(skip_seconds / window)
    candidates = [
        i * window for i in range(start_i, len(levels) - span - 2)
        if all(abs(levels[j] - median) <= 4.0 for j in range(i, i + span))
    ]
    if not candidates:
        candidates = [skip_seconds]
    if count == 1:
        return [candidates[len(candidates) // 2]]
    step = (len(candidates) - 1) / (count - 1) if len(candidates) > 1 else 0
    return [candidates[int(round(k * step))] for k in range(count)]


def _breather_overlay_cmd(music_full: str, theme: str, out: str,
                          starts: Sequence[float], offsets: Sequence[float], *,
                          volume: float = BREATHER_VOLUME,
                          duration: float = BREATHER_SECONDS) -> list:
    """ffmpeg command laying one faded slice of *theme* into *music_full* at
    each of *starts* (seconds), written lossless for the final mix."""
    n = len(starts)
    fo_start = max(duration - BREATHER_FADE_OUT, 0.0)
    graph = [f"[1:a]asplit={n}" + "".join(f"[t{i}]" for i in range(n)) if n > 1
             else "[1:a]anull[t0]"]
    labels = []
    for i, (at, src) in enumerate(zip(starts, offsets)):
        delay_ms = max(0, int(round((float(at) - BREATHER_LEAD) * 1000)))
        graph.append(
            f"[t{i}]atrim=start={float(src):.3f}:duration={duration:.3f},"
            "asetpts=PTS-STARTPTS,"
            "aformat=sample_rates=44100:channel_layouts=stereo,"
            f"volume={volume:.3f},"
            f"afade=t=in:st=0:d={BREATHER_FADE_IN:.3f}:curve=qsin,"
            f"afade=t=out:st={fo_start:.3f}:d={BREATHER_FADE_OUT:.3f}:curve=qsin,"
            f"adelay=delays={delay_ms}:all=1[b{i}]"
        )
        labels.append(f"[b{i}]")
    graph.append(
        "[0:a]aformat=sample_rates=44100:channel_layouts=stereo[bed];"
        "[bed]" + "".join(labels)
        + f"amix=inputs={n + 1}:duration=first:dropout_transition=0:normalize=0[out]"
    )
    return [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", music_full, "-i", theme,
        "-filter_complex", ";".join(graph),
        "-map", "[out]", "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", out,
    ]


def mix_with_music(
    voice_path: Path,
    music_path: Path,
    output_path: Path,
    *,
    intro_duration: int = 25,
    overlap_duration: int = 10,
    fade_duration: int = 20,
    outro_duration: int = 60,
    intro_volume: float = 0.6,
    overlap_volume: float = 0.5,
    fade_volume: float = 0.4,
    outro_volume: float = 0.4,
    voice_intro_delay: float = 0.0,
    background_music_path: Optional[Path] = None,
    outro_crossfade: float = 0.0,
    outro_fade_out_duration: float = 6.0,
    denoise: bool = True,
    declick: str = "standard",
    dynamics: Optional[str] = None,
    breathers: Optional[Sequence[float]] = None,
    breather_volume: float = BREATHER_VOLUME,
) -> Path:
    """Full music mixing pipeline supporting three modes.

    Defaults bumped (revised May 2026) so the open / close feel like
    a real podcast — operator reported the previous 15s/40s timing
    still cut off too quickly. Total intro music presence =
    intro_duration (alone, before voice) + overlap_duration
    (alongside voice) + fade_duration (gentle under-voice tail) =
    25 + 10 + 20 = 55 seconds. Outro = 60 seconds of music after
    voice ends with a 6-second graceful fade-out close.

    **Standard mode** (voice_intro_delay=0, no background_music_path):
      0–15 s:  music intro alone (intro_volume)
      15–25 s: music overlap while voice starts (overlap_volume)
      25–40 s: music fadeout (fade_volume -> 0, logarithmic)
      40 s–end: silence (no music under voice)
      after voice: 40 s outro with fade-in / fade-out

    **Delayed-intro mode** (voice_intro_delay > 0):
      Voice is shifted right by *voice_intro_delay* seconds so music plays
      alone at the start. Set ``voice_intro_delay >= intro_duration`` so
      the voice doesn't enter while the music intro is still in its
      alone-period — the function logs a warning if this invariant
      breaks. The network baseline pins ``voice_intro_delay = intro_duration
      = 15s`` so voice enters precisely when the music transitions from
      alone to overlap.

    **Dual-music mode** (background_music_path provided):
      Primary *music_path* is used for intro/overlap/fadeout segments.
      *background_music_path* is used for the outro segment, allowing a
      different musical feel for the show's closing.

    **Outro crossfade** (outro_crossfade > 0):
      Outro music begins fading in *outro_crossfade* seconds before the
      voice ends, overlapping the final portion of speech.  The outro then
      continues for *outro_duration* seconds after the voice finishes.

    If *music_path* doesn't exist, normalizes voice only and returns.
    """
    if not music_path.exists():
        logger.warning("Music file %s not found — returning voice-only.", music_path)
        return normalize_voice(voice_path, output_path, denoise=denoise, declick=declick,
                               dynamics=dynamics)

    # Voice file must exist AND be non-empty before we hand it to ffmpeg.
    # A 0-byte / missing voice file produces a cryptic ffmpeg error
    # (``Invalid data found when processing input``) that doesn't tell
    # the operator the upstream TTS step actually failed. Surface a
    # clear message instead.
    if not voice_path.exists() or voice_path.stat().st_size == 0:
        raise FileNotFoundError(
            f"Voice audio missing or empty at {voice_path} — "
            f"upstream TTS step likely failed before reaching mix."
        )

    voice_duration = get_audio_duration(voice_path) or 0.0
    timeout_seconds = max(int(voice_duration * 3) + 120, 600)

    # Resolve the outro music source (primary or background)
    outro_music = music_path
    if background_music_path and background_music_path.exists():
        outro_music = background_music_path
        logger.info("Using background music for outro: %s", outro_music.name)
    elif background_music_path:
        logger.warning(
            "Background music %s not found — using primary music for outro.",
            background_music_path,
        )

    with tempfile.TemporaryDirectory(dir=voice_path.parent) as tmp_str:
        tmp_dir = Path(tmp_str)

        # Normalize voice to lossless WAV — MP3 encoding happens once in final mix
        voice_mix = tmp_dir / "voice_normalized_mix.wav"
        normalize_voice(voice_path, voice_mix, denoise=denoise, declick=declick,
                        dynamics=dynamics)

        # --- Apply voice intro delay if configured ---
        effective_voice_duration = voice_duration
        if voice_intro_delay > 0:
            logger.info(
                "Applying %.1fs voice intro delay (music plays alone first).",
                voice_intro_delay,
            )
            if voice_intro_delay > intro_duration:
                logger.warning(
                    "voice_intro_delay (%.1fs) > intro_duration (%ds) — "
                    "consider increasing intro_duration to match.",
                    voice_intro_delay, intro_duration,
                )

            voice_silence = tmp_dir / "voice_delay_silence.wav"
            subprocess.run(
                _mono_silence_cmd(voice_intro_delay, str(voice_silence)),
                check=True, capture_output=True,
            )

            voice_delayed = tmp_dir / "voice_delayed.wav"
            delay_list = tmp_dir / "delay_concat.txt"
            with open(delay_list, "w") as f:
                f.write(f"file '{voice_silence.absolute()}'\n")
                f.write(f"file '{voice_mix.absolute()}'\n")
            subprocess.run(
                _music_concat_cmd(str(delay_list), str(voice_delayed)),
                check=True, capture_output=True,
            )
            voice_mix = voice_delayed
            effective_voice_duration = voice_duration + voice_intro_delay

        # --- Generate music segments in parallel ---
        music_intro_f = tmp_dir / "music_intro.mp3"
        music_overlap_f = tmp_dir / "music_overlap.mp3"
        music_fadeout_f = tmp_dir / "music_fadeout.mp3"
        music_outro_f = tmp_dir / "music_outro.mp3"
        music_silence_f = tmp_dir / "music_silence.mp3"

        fade_start = intro_duration + overlap_duration

        # Acrossfade window between consecutive music segments. Each
        # segment's source-time slice is shifted back by this amount
        # (and its duration extended by the same) so the crossfade
        # region plays *identical* source content from both segments —
        # just at different volume curves. Before May 12 2026 the
        # overlap segment started at source second ``intro_duration``
        # and the fadeout at ``intro_duration + overlap_duration``,
        # which made the crossfade region sum two TEMPORALLY ADJACENT
        # but DIFFERENT source passages (e.g. seconds 23–25 against
        # seconds 25–27 of the music). The two passages had unrelated
        # drum hits / chord changes, so the crossfade window sounded
        # like two songs playing on top of each other for 2 s —
        # operator caught this as "music gets garbled right before
        # speech starts" on TST Ep470.
        _MUSIC_XFADE_S = 2.0

        def _run_segment(name: str, cmd: list) -> str:
            subprocess.run(cmd, check=True, capture_output=True)
            return name

        # Calculate outro segment parameters with crossfade support.
        # ``outro_fade_out_duration`` is operator-tunable so the close
        # can taper gracefully — the previous hardcoded 3s felt abrupt
        # on long podcast outros (operator reported May 6, 2026).
        outro_fade_out_dur = max(int(outro_fade_out_duration), 1)
        total_outro_duration = int(outro_crossfade + outro_duration)
        if outro_crossfade > 0:
            # Fade-in over the crossfade period, configurable fade-out at end
            outro_fade_in = int(outro_crossfade)
            outro_fade_out_start = max(total_outro_duration - outro_fade_out_dur, 0)
            logger.info(
                "Outro crossfade: music starts %.0fs before voice ends, "
                "%ds total outro (%ds fade-in, %ds tail-out).",
                outro_crossfade, total_outro_duration,
                outro_fade_in, outro_fade_out_dur,
            )
        else:
            # Music starts AFTER voice ends — NO fade-in.  Music plays
            # at full ``outro_volume`` from the instant voice ends so
            # the listener perceives an unambiguous "music outro is
            # here" cue.
            #
            # History:
            #   May 6 2026 — 6 s fade-in (operator wanted "graceful")
            #   May 14 2026 — dropped to 1 s (operator caught Ep472:
            #     post-voice music felt "tentative / ended abruptly")
            #   May 15 2026 — dropped to 0 s (operator caught Ep473:
            #     "no music outro at all").
            #
            # Root cause of the lingering issue: even with a 1 s
            # ``afade curve=log`` ramp, the audio is < 50 % of full
            # volume until t ≈ 0.7 s.  Combined with the sidechain
            # compressor's 600 ms release time after voice goes silent,
            # the listener experienced ~1.5 s of near-silence before
            # the outro became clearly audible.  Many listeners had
            # already concluded "audio ended" by then.  Starting at
            # full volume eliminates the perceptual gap.
            total_outro_duration = outro_duration
            outro_fade_in = 0
            outro_fade_out_start = max(outro_duration - outro_fade_out_dur, 0)

        # Coherent acrossfade: overlap and fadeout source slices are
        # shifted back by ``_MUSIC_XFADE_S`` and extended by the same
        # amount so the crossfade window plays identical source
        # content from both segments. See _MUSIC_XFADE_S docstring above.
        overlap_src_start = max(intro_duration - _MUSIC_XFADE_S, 0)
        overlap_src_duration = overlap_duration + _MUSIC_XFADE_S
        fadeout_src_start = max(fade_start - _MUSIC_XFADE_S, 0)
        fadeout_src_duration = fade_duration + _MUSIC_XFADE_S

        segment_cmds = [
            ("intro", _music_intro_cmd(
                str(music_path), str(music_intro_f),
                duration=intro_duration, volume=intro_volume)),
            ("overlap", _music_overlap_cmd(
                str(music_path), str(music_overlap_f),
                start=overlap_src_start, duration=overlap_src_duration,
                volume=overlap_volume)),
            ("fadeout", _music_fadeout_cmd(
                str(music_path), str(music_fadeout_f),
                start=fadeout_src_start, duration=fadeout_src_duration,
                volume=fade_volume)),
            ("outro", _music_outro_cmd(
                str(outro_music), str(music_outro_f),
                duration=total_outro_duration, volume=outro_volume,
                fade_in_duration=outro_fade_in,
                fade_out_start=outro_fade_out_start,
                fade_out_duration=outro_fade_out_dur)),
        ]

        # Silence between fadeout and outro.
        #
        # The +4 adjustment accounts for the 2 s acrossfade window on
        # EACH side of the silence segment (one between
        # fadeout→silence, one between silence→outro).  Each crossfade
        # absorbs 2 s of the silence segment's output length, so
        # without compensation music_full ends 4 s before
        # ``effective_voice_duration + outro_duration``.  Operator
        # caught this on TST Ep472 (May 14 2026): the outro fade-out
        # got truncated mid-curve, making the file feel like it ended
        # abruptly. The acrossfade overhead matches the May 12 2026
        # ``_MUSIC_XFADE_S`` constant on the music_bed side.
        music_bed_duration = intro_duration + overlap_duration + fade_duration
        _ACROSSFADE_SILENCE_OVERHEAD = 2 * _MUSIC_XFADE_S
        middle_silence_duration = max(
            effective_voice_duration
            - music_bed_duration
            - outro_crossfade
            + _ACROSSFADE_SILENCE_OVERHEAD,
            0.0,
        )

        if middle_silence_duration > 0.1:
            segment_cmds.append(
                ("silence", _silence_cmd(middle_silence_duration, str(music_silence_f)))
            )

        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {
                pool.submit(_run_segment, name, cmd): name
                for name, cmd in segment_cmds
            }
            for future in as_completed(futures):
                name = futures[future]
                future.result()  # propagate any exceptions
                logger.info("Generated music segment: %s", name)

        # --- Stitch music segments with acrossfade ---
        # ``acrossfade`` overlaps the tail of each segment with the
        # head of the next over a 2-second window, with equal-power
        # ``qsin`` curves so the perceived loudness stays flat
        # across the boundary. This replaces the pure ``-f concat``
        # demuxer approach which butted segments end-to-end and
        # produced audible cuts at every transition (operator's
        # complaint May 6 2026 — TST Ep465).
        concat_files = [music_intro_f, music_overlap_f, music_fadeout_f]
        if middle_silence_duration > 0.1:
            concat_files.append(music_silence_f)
        concat_files.append(music_outro_f)

        music_full = tmp_dir / "music_full.mp3"
        cmd = _music_acrossfade_cmd(
            concat_files,
            crossfade_seconds=2.0,
            music_full_out=str(music_full),
        )
        subprocess.run(cmd, check=True, capture_output=True)

        # --- Story-change cues (Oct 14 2026) ---
        # A soft swell of the theme under each pause between stories. It
        # rides the music track, so the sidechain shapes it like the rest
        # of the bed: it blooms as the last word ends and tucks under the
        # first words of the next story. Cues inside the opening bed (the
        # music is already there) are skipped. Any failure keeps the
        # music track exactly as built.
        if breathers:
            music_bed_end = intro_duration + overlap_duration + fade_duration
            _starts = [float(t) + float(voice_intro_delay) for t in breathers]
            _starts = [t for t in _starts
                       if t >= music_bed_end
                       and t + BREATHER_SECONDS < effective_voice_duration]
            if _starts:
                try:
                    _offsets = breather_offsets(music_path, len(_starts))
                    music_cued = tmp_dir / "music_cued.wav"
                    subprocess.run(
                        _breather_overlay_cmd(
                            str(music_full), str(music_path), str(music_cued),
                            _starts, _offsets, volume=breather_volume),
                        check=True, capture_output=True, timeout=timeout_seconds,
                    )
                    music_full = music_cued
                    logger.info("Story-change cues: %d laid under the music track", len(_starts))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Story-change cues skipped (non-fatal): %s", exc)

        # --- Final mix: voice + music ---
        # Pad voice with trailing silence equal to ``outro_duration`` so
        # ``sidechaincompress`` + ``amix duration=longest`` produce the
        # full music_full length (see _final_mix_cmd docstring).
        cmd = _final_mix_cmd(
            str(voice_mix), str(music_full), str(output_path),
            voice_pad_seconds=float(outro_duration),
        )
        subprocess.run(cmd, check=True, capture_output=True, timeout=timeout_seconds)

    logger.info("Final mix complete: %s", output_path)
    return output_path


def _append_song_cmd(
    episode_in: str,
    song_in: str,
    out_path: str,
    *,
    gap_seconds: float = 1.2,
) -> list:
    """ffmpeg command appending *song_in* after *episode_in* with a gap.

    The song branch runs ``loudnorm I=-16`` so the track lands at the same
    integrated loudness the final mix targets (Apple/Spotify spec). The raw
    concat originally shipped the song at its native master level — a level
    JUMP or drop at the handoff, part of the Ep001 v5 "inconsistent sound"
    operator report (July 2026).
    """
    return [
        "ffmpeg", "-y",
        "-i", episode_in,
        "-i", song_in,
        "-filter_complex",
        (
            f"[0:a]apad=pad_dur={gap_seconds:.2f},"
            "aformat=sample_rates=44100:channel_layouts=stereo[ep];"
            "[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,"
            "aformat=sample_rates=44100:channel_layouts=stereo[song];"
            "[ep][song]concat=n=2:v=0:a=1[out]"
        ),
        "-map", "[out]",
        *PUBLISHED_MP3_ENCODE_ARGS,
        out_path,
    ]


def append_full_song(
    episode_mp3: Path,
    song_path: Path,
    *,
    gap_seconds: float = 1.2,
    timeout_seconds: int = 600,
) -> Path:
    """Append a full song after the finished episode mix, in place.

    Debut-episode outro (July 2026, The DP Pod Ep1): the closing introduces
    the show's theme song on air and the full track plays the episode out.
    A short silence gap separates the outro's fade from the song's first
    beat; one re-encode at ``PUBLISHED_MP3_ENCODE_ARGS``, the setting the
    episode itself was published at.
    """
    episode_mp3 = Path(episode_mp3)
    song_path = Path(song_path)
    tmp_out = episode_mp3.with_name(episode_mp3.stem + "_withsong.mp3")
    cmd = _append_song_cmd(
        str(episode_mp3), str(song_path), str(tmp_out),
        gap_seconds=gap_seconds,
    )
    subprocess.run(cmd, check=True, capture_output=True, timeout=timeout_seconds)
    tmp_out.replace(episode_mp3)
    logger.info("Appended full song %s to %s", song_path.name, episode_mp3.name)
    return episode_mp3
