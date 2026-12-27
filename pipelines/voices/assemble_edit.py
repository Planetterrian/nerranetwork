"""Assemble a finished episode from an edit decision list, and put it up for review.

Why this exists (Sept 12 2026): the Matt Davis and Hogan Shrum episodes both
needed a real edit — a reconnect to bridge, an opening performed to an empty
chair to remove, a host talking over the guest's closing answer to replace
with the guest's own isolated track. Those edits were made by hand outside
the pipeline, which means they could not be reproduced, reviewed, or undone.

An EDL puts the edit in the repo as data:

    pipelines/voices/edl/<slug>.json
      {
        "show": "age_of_ai",
        "interview_id": "...",
        "run_id": "...",
        "narration": "matt_davis_2026_09_10",
        "cuts": [
          {"from": "narration:intro"},
          {"gap": 0.6},
          {"from": "run:guest",  "channel": "mono", "start": 109.7, "end": 1558},
          {"from": "run:mix",    "start": 196,      "end": 1271.6},
          {"gap": 0.6},
          {"from": "narration:outro"}
        ]
      }

``from`` is ``narration:<segment>`` (an R2 narration take), ``run:<name>``
(guest | host | mira | mix | extra_guest:N | extra_host:N, resolved from the
run row), ``track:<role>`` (one speaker's processed, room-aligned track),
``mix:clean`` (every speaker's processed track, levelled one at a time and
folded — see :func:`_piece_clean`) or a literal URL. ``channel`` picks left,
right or a mono fold of a stereo source — the Voximplant per-person recordings
are L = that person's microphone, R = what they heard.

``mix:clean`` is what a conversation should normally be cut from. ``run:guest``
folds the guest's own microphone together with what the guest heard, and a
guest without headphones has Mira coming back out of their speakers into that
microphone: she then appears twice, a few hundred milliseconds apart, which is
the slapback audible on the Sameer Ranjan and Meridan Zerner tapes. The
processed tracks have already had that taken out of them.

The result is uploaded to R2 and pointed at by the review pages, so gate 1
and gate 2 play the EDITED episode rather than the raw mix.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import requests  # noqa: E402

from edit_transcript import (  # noqa: E402
    apply_windows, normalise_windows, transcript_of_the_edit, windows_hash,
    windows_marked_on_the_edit, windows_to_room_clock,
)
from common import (  # noqa: E402
    OPERATOR_EMAIL, logger, package_review_token, r2_upload, sb_select,
    sb_update, send_email,
)
from shows import get_show  # noqa: E402
import audio_metrics  # noqa: E402

from engine.audio import JOIN_MP3_ENCODE_ARGS  # noqa: E402
from engine.story_breaks import write_room_tone_pad  # noqa: E402

EDL_DIR = Path(__file__).parent / "edl"
# Sept 25 2026. Every sentence faded out. Patrick heard it on Dr. Michael
# Brandt and Chad Law, on the guest and on Mira alike: the last words of
# every question and every answer sank away as though someone were pulling a
# fader down. It was ours. Each speaker was levelled with dynaudnorm over a
# 1.8-second window, and with a silence threshold on it (t=0.01, added so the
# pauses were not lifted) every quiet frame after a sentence was held at
# unity gain while the speech before it was lifted by up to 21 dB, and the
# smoothing between the two is a ramp across the last half second of every
# phrase. Measured on the same eight minutes of Chad's microphone: the tail of
# a phrase sat 0.8 dB under its body going in and 5.6 dB under coming out;
# Mira went from 5.7 to 11.1. A fade on every sentence, and on the first
# syllable of every sentence a fade-in nobody noticed.
#
# Levelling a voice does not need a gain that moves with every breath. Each
# speaker is now measured once over the cut (the median of their speech, not
# of their silence), brought to one level with a fixed gain, and a gentle
# compressor handles the rest. A phrase ends at the level it was spoken at.
SPEECH_TARGET_DB = -20.0
SPEECH_GAIN_LIMITS = (-12.0, 24.0)
LEVEL = ("volume={gain:.1f}dB,"
         "acompressor=threshold=-26dB:ratio=2.5:attack=15:release=200")
GENTLE = "highpass=f=60," + LEVEL
LOUDNESS = "loudnorm=I=-16:TP=-1.5:LRA=11"
# Dec 26 2026: a guest's own noise suppression can leave nothing at all between
# their words. That edit had 439 s of exact zeros in 37 minutes, where every
# edit before it had 14 to 78 s, and a voice that switches off to nothing
# between words is what a listener hears as a bad line. ``"room_bed_db": -64``
# in a cut list lays a faint, even room under the finished episode, at about
# the floor the approved edits have. Asked for by name; nothing sets it.
ROOM_BED = ("anoisesrc=color=pink:amplitude=1:sample_rate=48000:seed=7,"
            "highpass=f=70,lowpass=f=3500,volume={gain:.1f}dB")
#: What that noise measures at ``volume=0dB`` (RMS), and the range allowed.
ROOM_BED_RAW_DB = -18.0
ROOM_BED_LIMITS = (-75.0, -58.0)
# Narration does not get dynaudnorm. Mira's takes already arrive at one
# level, and Sept 13 2026 measured what levelling them costs: her intro came
# out of the assembler with a noise floor of -51.8 dB against -62.3 in the
# approved edit, and her outro -48.2 against -74.1, while the conversation
# either side of them matched to a tenth of a decibel. Nothing had been added
# to the narration — dynaudnorm had simply lifted its quiet frames, hiss
# included, by up to 15 dB. Speech level is unaffected: the master loudnorm
# sets that, and both builds put her at -12.9 dB.
# Sept 14 2026. Mira does not sound like she is in the room, and it is not
# the room's fault: measured against John Capobianco's microphone on the same
# tape she is 6.4 dB down at 1-2 kHz and 5.3 dB down at 2-3 kHz — the presence
# band, where a voice gets its "in front of you" quality — while carrying a
# 14 dB excess at 4-5 kHz, which is the thin, edgy part. Asking xAI for a
# higher PCM output rate changed nothing (5310 Hz to 5480 Hz), so the band
# limit is the synthesis and cannot be bought back. What CAN be fixed is the
# tilt below it. This lifts the two presence bands and takes the edge off,
# which closes the 1-2 kHz gap from 6.4 dB to 0.3. Above 5.5 kHz she is still
# quieter than a real microphone; nothing here pretends otherwise.
VOICE_MATCH = ("equalizer=f=1800:t=q:w=1.1:g=4,"
               "equalizer=f=2600:t=q:w=1.2:g=3,"
               "equalizer=f=4500:t=q:w=1.4:g=-3")

NARRATION_GENTLE = ("highpass=f=60,"
                    "acompressor=threshold=-21dB:ratio=2:attack=20:release=250")
# Trimming dead air off a narration take belongs in narrate.py, but an EDL
# resolves takes that may have been recorded before that existed (Matt Davis:
# the assembled episode came back 106 seconds longer than the approved edit,
# all of it silence between Mira's paragraphs). Trimming a tight file is a
# no-op, so the assembler does it too rather than trusting its sources.
TRIM = ("silenceremove=start_periods=1:start_threshold=-45dB:"
        "start_silence=0.35:detection=rms,"
        "silenceremove=stop_periods=-1:stop_duration=0.35:"
        "stop_threshold=-45dB:detection=rms")
# Silence off the two ends of a clip and nowhere else (Sept 27 2026, Roddy de
# la Garza: his cold-open clip ran nine seconds past his last word, into the
# stretch where Mira was asking her next question on a track that does not
# carry her, and the episode sat in silence before her introduction). TRIM
# below would also close up his pauses mid-sentence; this leaves them alone.
# Dec 27 2026: with a short fade at both ends, which changes nothing in a
# pause. A sentence can run straight into the next one, and then the start of
# a word that is not in the clip was the last thing heard of it.
EDGE_TRIM = ("silenceremove=start_periods=1:start_threshold=-45dB:"
             "start_silence=0.1:detection=rms,areverse,"
             "silenceremove=start_periods=1:start_threshold=-45dB:"
             "start_silence=0.25:detection=rms,afade=t=in:d=0.2,areverse,"
             "afade=t=in:d=0.03")
CHANNEL_FILTERS = {
    "left": "pan=mono|c0=c0",
    "right": "pan=mono|c0=c1",
    "mono": "pan=mono|c0=0.5*c0+0.5*c1",
}

# Restoration (Sept 13 2026). Two faults, measured rather than assumed:
#
#  * Ticks. Mira's Speech-to-Speech audio reaches the recorder over a
#    websocket, and her narration carried roughly 40 click-like events a
#    minute against 18 in the conversation. adeclick removes about 90% of
#    them and leaves band energy from 100 Hz to 16 kHz unchanged to a tenth
#    of a decibel, so nothing is dulled.
#  * Hiss. It lives in the conference mixer's output, not in anyone's
#    microphone: in a real pause a guest's own leg recording is digital
#    silence while the room mix has real energy above 8 kHz. anlmdn takes
#    another 6 dB off the floor.
RESTORE = "adeclick=w=75:t=2,anlmdn=s=0.0005:p=0.002"

# Narration gets one filter the conversation does not. Her takes come out of
# the websocket with a floor around -66 dB, and everything downstream — the
# compressor, then the master loudnorm — adds roughly 13 dB of gain, which
# puts that floor at -53 in the finished episode where it is audible under a
# voice with no room tone behind it. afftdn takes it to -63 with the noise
# estimate parked at the measured floor (nf=-45); at nf=-50 it sits below the
# noise and does almost nothing. Band energy from 100 Hz to 8 kHz moves by at
# most 0.2 dB, so she is not dulled. A conversation has its own room tone and
# does not need or want this.
NARRATION_RESTORE = "adeclick=w=75:t=2,afftdn=nf=-45:nr=12,anlmdn=s=0.0005:p=0.002"

# A stereo per-person recording is L = their microphone, R = everyone they
# heard, and those two sides arrive at different levels — on the Hogan Shrum
# tape the guest sat 6 dB over the host and Mira. Levelling each SIDE before
# folding fixes that; levelling after the fold cannot, because by then it is
# one signal. "balance" on a cut turns this on.
SIDE_CHAIN = "highpass=f=70,{restore}," + LEVEL
# The same chain for a single speaker's own track, with one addition. On the
# stereo path each side always has somebody on it, so levelling every frame is
# harmless. A per-speaker track is silence for most of the episode — the
# co-host who says nothing for ten minutes, the guest through every question —
# and dynaudnorm will happily bring that silence UP: measured on a track with
# room tone at -58 dBFS, the chain above delivers it at -37.2, and three
# tracks folded together means three lifted noise floors summed under the
# conversation. The threshold leaves any frame peaking under -40 dBFS at the
# level it arrived: the same tone comes out at -58.9, and speech pays 1.4 dB,
# which the master loudnorm takes back.
# (Sept 25 2026: the fixed gain below replaced the per-frame levelling this
# paragraph describes; a fixed gain lifts silence and speech alike, so the
# room tone keeps its natural distance under the voice.)
CLEAN_SIDE = SIDE_CHAIN
# Oct 7 2026 (Scott Pulcini). The chain above was tuned on call audio: the
# compressed WebRTC leg Voximplant records, where denoising and firm
# compression earn their keep. A guest's own browser recording is a
# different animal, 192 kbps straight off the microphone, and the same chain
# made it worse. Measured on 30 s of Scott's take with a reference-free
# speech-quality model (torchaudio SQUIM): untouched it scores PESQ 2.00 and
# SI-SDR 14.0 dB; through the call-audio chain, 1.37 and 5.5, because two
# stacked 2.5:1 compressors lift the room between his words; through this
# lighter chain, 1.73 and 11.8. On the call audio the softer glue changes
# nothing (1.51 and 4.9 either way), so it is the glue for everyone.
#
# Oct 7 2026 (Vincent Rylan). A browser take is also a raw one: no noise
# suppression, so a laptop fan or a quiet microphone turned up 24 dB sits
# right under the voice. The speech denoiser the produce path already ships
# (assets/audio/rnnoise_sh.rnnn), blended 70/30 with the original so it
# cannot go watery, measured on 45 s windows through this whole chain:
# Vincent PESQ 1.79 -> 2.44, 1.90 -> 2.70, 2.07 -> 2.77 (SI-SDR +5 to +8 dB);
# Scott 1.13 -> 1.31, 1.14 -> 1.20, 1.18 -> 1.26 (SI-SDR +3 to +5 dB);
# Viktor, whose room is quiet, 2.98 -> 3.13 and 2.93 -> 3.10. Fully wet it
# cost Vincent intelligibility (STOI 0.92 -> 0.90), which is why it is blended.
_RNNOISE_MODEL = Path(__file__).resolve().parents[2] / "assets" / "audio" / "rnnoise_sh.rnnn"
LOCAL_DENOISE = (f"arnndn=m={_RNNOISE_MODEL}:mix=0.7," if _RNNOISE_MODEL.exists() else "")
LOCAL_SIDE = (LOCAL_DENOISE + "highpass=f=70,adeclick=w=75:t=2,volume={gain:.1f}dB,"
              "acompressor=threshold=-18dB:ratio=1.6:attack=20:release=300:knee=6")
BALANCE_GLUE = "acompressor=threshold=-16dB:ratio=1.8:attack=20:release=250:knee=4"

# Sept 15 2026. Mira takes a beat before she answers — the model has to
# think, and in the room that is fine. In a finished episode it is dead air,
# and John Capobianco's cut had ninety-three silences over eight tenths of a
# second, two and a quarter minutes of nothing in a thirty-three minute
# programme, the longest of them five and a half seconds. This caps a silence
# at about a second: the worst holes close, the natural beats survive (gaps
# still range up to 1.6s afterwards rather than all snapping to one length),
# and speech level does not move. MUST run after the two sides are folded
# together — trimming each side separately would slide them apart.
GAP_TRIM = ("silenceremove=stop_periods=-1:stop_duration=1.0:"
            "stop_threshold=-40dB:detection=rms")
# Oct 24 2026, Jason Shumard and Stuart Berkowitz. Patrick heard Mira's
# questions cut off and the guests' answers missing their first words.
# GAP_TRIM above is ffmpeg's silenceremove, and it starts copying again only
# once the level is back over -40 dB, so the soft start of a word after a
# long pause (the "h" of "How", the breath into "What") went out with the
# silence. Measured on a rising onset after a two-second pause, it dropped a
# tenth of a second of the word. Mira thinks for more than a second before
# most questions, so most of her questions started clipped. close_gaps does
# the same job without touching either edge of a pause: a silence over
# MAX_GAP_SEC keeps GAP_LEAD_SEC after the last word and GAP_TAIL_SEC before
# the next one, and only its middle comes out, with a short crossfade. It
# still runs on the folded output, never on one side alone. GAP_TRIM is kept
# for reference and is no longer applied.
GAP_THRESHOLD_DB = -40.0
MAX_GAP_SEC = 1.0
GAP_LEAD_SEC = 0.55
GAP_TAIL_SEC = 0.40
GAP_WINDOW_SEC = 0.02
GAP_FADE_SEC = 0.01


def close_gaps(wav: Path, max_gap: float | None = None) -> dict:
    """Shorten every silence longer than MAX_GAP_SEC in a mono 16-bit WAV, in
    place, keeping both edges of it. Returns {"closed": n, "removed_sec": s,
    "removed": [[from, to], ...]}: the stretches taken out, in seconds from the
    start of the file as it was (Oct 27 2026: the edit clock is built from
    these, so chapters and the transcript land where the words are).

    Nov 27 2026, Gary Amaral asked on air for "the pauses" to come out. A cut
    may carry ``"max_gap": s`` (a hand EDL only): a silence over ``s`` keeps
    the same two edges scaled by ``s / MAX_GAP_SEC``. Unset, nothing changes."""
    limit = MAX_GAP_SEC if max_gap is None else max(0.3, float(max_gap))
    scale = limit / MAX_GAP_SEC
    lead, tail = GAP_LEAD_SEC * scale, GAP_TAIL_SEC * scale
    import wave
    import numpy as np
    with wave.open(str(wav), "rb") as w:
        params = w.getparams()
        raw = w.readframes(w.getnframes())
    if params.sampwidth != 2 or params.nchannels != 1:
        logger.warning("close_gaps: %s is not mono 16-bit; left alone", wav.name)
        return {"closed": 0, "removed_sec": 0.0}
    x = np.frombuffer(raw, dtype=np.int16)
    sr = params.framerate
    hop = max(1, int(GAP_WINDOW_SEC * sr))
    frames = len(x) // hop
    if frames < 2:
        return {"closed": 0, "removed_sec": 0.0}
    rms = np.sqrt(np.mean(x[:frames * hop].astype(np.float64).reshape(frames, hop) ** 2, axis=1))
    quiet = 20.0 * np.log10(np.maximum(rms, 1e-9) / 32768.0) < GAP_THRESHOLD_DB
    keep_from, cuts, i = 0, [], 0
    while i < frames:
        if not quiet[i]:
            i += 1
            continue
        j = i
        while j < frames and quiet[j]:
            j += 1
        s, e = i * hop, (j * hop if j < frames else len(x))
        if (e - s) / sr > limit:
            a, b = s + int(lead * sr), e - int(tail * sr)
            if b > a:
                cuts.append((a, b))
        i = j
    if not cuts:
        return {"closed": 0, "removed_sec": 0.0, "removed": []}
    fade = max(1, int(GAP_FADE_SEC * sr))
    taken: list = []
    out, keep_from = [], 0
    y = x.astype(np.float32)
    for a, b in cuts:
        head = y[keep_from:a].copy()
        tail_len = min(fade, len(head), len(x) - b)
        if tail_len > 0:
            ramp = np.linspace(1.0, 0.0, tail_len, dtype=np.float32)
            head[-tail_len:] = head[-tail_len:] * ramp + y[b:b + tail_len] * (1.0 - ramp)
            keep_from = b + tail_len
        else:
            keep_from = b
        # From a to where copying resumes: the output is shorter by exactly this.
        taken.append([round(a / sr, 3), round(keep_from / sr, 3)])
        out.append(head)
    out.append(y[keep_from:])
    z = np.clip(np.concatenate(out), -32768, 32767).astype(np.int16)
    with wave.open(str(wav), "wb") as w:
        w.setparams(params._replace(nframes=len(z)))
        w.writeframes(z.tobytes())
    removed = (len(x) - len(z)) / sr
    return {"closed": len(cuts), "removed_sec": round(removed, 2), "removed": taken}


def _run_sources(run: dict, show) -> Dict[str, str]:
    log = run.get("grok_session_log") or {}
    out = {
        "guest": run.get("recording_guest_url") or log.get("voximplant_record_url"),
        "host": run.get("recording_host_url"),
        "mira": run.get("recording_mira_url"),
        "mix": log.get("voximplant_mix_record_url"),
    }
    for i, url in enumerate(log.get("extra_guest_record_urls") or []):
        out[f"extra_guest:{i}"] = url
    for i, url in enumerate(log.get("extra_host_record_urls") or []):
        out[f"extra_host:{i}"] = url
    # One person's voice alone, already placed on the room's clock. When two
    # people talk over each other there is no time-slice that keeps one and
    # drops the other, and sometimes that is exactly what an edit needs:
    # Mira read her closing over the last ninety seconds of Dr. Wolfberg's
    # final answer, and "track:guest" is how he gets to finish it.
    for role, url in ((log.get("tracks") or {}).get("processed") or {}).items():
        out[f"track:{role}"] = url
    return {k: v for k, v in out.items() if v}


def _resolve(ref: str, run: dict, show, narration_slug: str) -> str:
    if ref.startswith("narration:"):
        if not narration_slug:
            raise SystemExit(f"{ref} needs a top-level \"narration\" slug")
        seg = ref.split(":", 1)[1]
        base = (os.environ.get("R2_PUBLIC_BASE_URL", "")
                or "https://audio.nerranetwork.com").rstrip("/")
        return f"{base}/{show.r2_key('narration', narration_slug, seg + '.mp3')}"
    if ref.startswith("run:"):
        name = ref.split(":", 1)[1]
        sources = _run_sources(run, show)
        if name not in sources:
            raise SystemExit(f"{ref} not on the run row (have: {sorted(sources)})")
        return sources[name]
    # "track:<role>" — one speaker's processed, room-aligned track. Named
    # without the "run:" prefix because an EDL reads better that way, which
    # meant it resolved to nothing at all until this branch existed (Sept 17
    # 2026: the Wolfberg assemble died on "unrecognised source
    # 'track:guest'" after twelve minutes of fetching).
    if ref.startswith("track:"):
        sources = _run_sources(run, show)
        if ref not in sources:
            raise SystemExit(
                f"{ref} not on the run row — post_interview records the "
                f"per-speaker tracks (have: {sorted(sources)})")
        return sources[ref]
    if ref.startswith(("http://", "https://")):
        return ref
    raise SystemExit(f"unrecognised source {ref!r}")


# The order speakers are folded in. Guest first because the guest is the
# reason the episode exists; Mira last because hers is the track that gets the
# presence EQ.
CLEAN_ROLES = ("guest", "host", "mira")


# A processed track that is really one side of a stereo recording (Sept 27
# 2026, Roddy de la Garza: his browser's own recording was a steady hiss 3 dB
# under his voice, and the room's recording of his leg was clean, but its
# right side is everything he HEARD, Mira included). tracks.processed_channels
# on the run row names the side to take; the fold, the level measurement and
# the end probe all read that one side.
_TRACK_PAN: Dict[str, str] = {}
# Where each processed track came from ("local" = the speaker's own browser
# recording, "voximplant" = the call), so a clean recording gets the light
# chain. Keyed like _TRACK_PAN, by the fetched file's path.
_TRACK_SOURCE: Dict[str, str] = {}


def _pan_of(path) -> str:
    return _TRACK_PAN.get(str(path), "")


def _clean_sources(run: dict, show) -> List[tuple]:
    """``[(role, url)]`` for the processed, bleed-stripped speaker tracks."""
    sources = _run_sources(run, show)
    return [(role, sources[f"track:{role}"]) for role in CLEAN_ROLES
            if sources.get(f"track:{role}")]


def _fetch(url: str, dest: Path, cache: Dict[str, Path]) -> Path:
    if url in cache:
        return cache[url]
    logger.info("fetching %s", url.split("?")[0])
    resp = requests.get(url, timeout=600)
    resp.raise_for_status()
    dest.write_bytes(resp.content)
    cache[url] = dest
    return dest


def _speech_level_db(src: Path, start=None, end=None, pan: str = "") -> float | None:
    """Median level of the speech in ``src`` between ``start`` and ``end``,
    in dBFS over 20 ms frames. Speech is whatever sits within 25 dB of the
    loud end of the recording; the silence between phrases is not counted,
    so a guest who listens for most of the hour is measured on what they
    said rather than on the quiet."""
    cmd = ["ffmpeg", "-v", "error"]
    if start is not None:
        cmd += ["-ss", str(start)]
    if end is not None:
        cmd += ["-to", str(end)]
    cmd += ["-i", str(src)]
    if pan:
        cmd += ["-af", pan]
    cmd += ["-ac", "1", "-ar", "16000", "-f", "f32le", "-"]
    try:
        raw = subprocess.run(cmd, capture_output=True, timeout=600).stdout
    except Exception:  # noqa: BLE001 — unity gain is a safe answer
        logger.exception("speech level probe failed (non-fatal)")
        return None
    import numpy as np
    x = np.frombuffer(raw, dtype=np.float32)
    hop = 320
    frames = len(x) // hop
    if frames < 50:
        return None
    rms = np.sqrt(np.mean(x[:frames * hop].reshape(frames, hop) ** 2, axis=1))
    db = 20.0 * np.log10(np.maximum(rms, 1e-7))
    loud = np.percentile(db, 95)
    speech = db[db > loud - 25.0]
    if len(speech) < 50 or loud < -70:
        return None
    return float(np.median(speech))


_GAIN_CACHE: Dict[tuple, float] = {}


def _speech_gain(src: Path, start=None, end=None, pan: str = "") -> float:
    """Fixed gain that brings this voice's speech to SPEECH_TARGET_DB.

    Measured over the WHOLE source, not the cut: an episode is several cuts
    from the same tracks, and a five-second cut measured on its own would
    come out at a different gain from the forty-minute one beside it, which
    is a level jump at every seam. ``start``/``end`` are accepted so callers
    need not care, and ignored."""
    key = (str(src), pan)
    if key in _GAIN_CACHE:
        return _GAIN_CACHE[key]
    level = _speech_level_db(src, None, None, pan)
    if level is None:
        return 0.0
    lo, hi = SPEECH_GAIN_LIMITS
    gain = max(lo, min(hi, SPEECH_TARGET_DB - level))
    _GAIN_CACHE[key] = gain
    logger.info("level: %s%s speaks at %.1f dBFS -> %+.1f dB",
                Path(str(src)).name, f" ({pan})" if pan else "", level, gain)
    return gain


def _piece(cut: dict, src: Path, out: Path) -> Path:
    restore = RESTORE if cut.get("restore", True) else None
    cmd = ["ffmpeg", "-y", "-v", "error"]
    if cut.get("start") is not None:
        cmd += ["-ss", str(cut["start"])]
    if cut.get("end") is not None:
        cmd += ["-to", str(cut["end"])]
    cmd += ["-i", str(src)]

    if cut.get("balance"):
        # Level the two sides of a stereo per-person recording separately,
        # then fold. Anything else here would be levelling a mixture.
        gl = _speech_gain(src, cut.get("start"), cut.get("end"), "pan=mono|c0=c0")
        gr = _speech_gain(src, cut.get("start"), cut.get("end"), "pan=mono|c0=c1")
        # "voice_match": "right" treats the side the guest HEARD — Mira and
        # the co-host — rather than the guest's own microphone.
        want = str(cut.get("voice_match") or "")
        left_extra = ("," + VOICE_MATCH) if want in ("left", "both") else ""
        right_extra = ("," + VOICE_MATCH) if want in ("right", "both") else ""
        # Oct 7 2026, Vincent Rylan. His episode was cut from his leg's stereo
        # recording because the per-speaker tracks of that run are not on the
        # room's clock. The rebuild keeps that recording's right side (the
        # room as he heard it) and puts his own browser take, placed and
        # gated, on the left; "left_source": "local" gives that side the
        # light chain a clean microphone was measured to want.
        left_chain = (LOCAL_SIDE.format(gain=gl)
                      if cut.get("left_source") == "local"
                      else SIDE_CHAIN.format(restore=restore or 'anull', gain=gl))
        cmd += ["-filter_complex",
                f"[0:a]channelsplit=channel_layout=stereo[l][r];"
                f"[l]{left_chain}"
                f"{left_extra}[lg];"
                f"[r]{SIDE_CHAIN.format(restore=restore or 'anull', gain=gr)}"
                f"{right_extra}[rg];"
                f"[lg][rg]amix=inputs=2:normalize=0,{BALANCE_GLUE}[o]",
                "-map", "[o]"]
        close = bool(cut.get("gaps", True))
    else:
        chain = []
        channel = cut.get("channel")
        if channel:
            if channel not in CHANNEL_FILTERS:
                raise SystemExit(f"channel must be one of {sorted(CHANNEL_FILTERS)}")
            chain.append(CHANNEL_FILTERS[channel])
        # Narration is trimmed by default; a conversation never is, because
        # the pauses in it are the conversation.
        trim = cut.get("trim")
        if trim is None:
            trim = str(cut.get("from", "")).startswith("narration:")
        if trim:
            chain.append(TRIM)
        elif cut.get("trim_edges"):
            chain.append(EDGE_TRIM)
        narration = str(cut.get("from", "")).startswith("narration:")
        if restore:
            chain.append(NARRATION_RESTORE if narration else restore)
        # Narration is Mira alone, so the voice match is unambiguous there.
        # On a conversation cut it has to be asked for, because the channel
        # also carries whoever else was in the room.
        if narration or cut.get("voice_match"):
            chain.append(VOICE_MATCH)
        if narration:
            chain.append(NARRATION_GENTLE)
        else:
            chain.append(GENTLE.format(gain=_speech_gain(
                src, cut.get("start"), cut.get("end"),
                CHANNEL_FILTERS.get(str(channel or ""), ""))))
        # Narration is already trimmed above; a conversation needs the dead
        # air taken out of it and its real pauses left alone.
        close = bool(not narration and cut.get("gaps", True))
        cmd += ["-af", ",".join(chain)]

    cmd += ["-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(out)]
    subprocess.run(cmd, check=True)
    if close:
        logger.info("gaps closed in %s: %s", out.name, close_gaps(out))
    return out


def _mutes(cut: dict, role: str) -> str:
    """Silence one speaker for stretches of a cut, leaving everyone else.

    Sept 25 2026, Chad Law. Mira said "That's the moment the jersey stopped
    feeling like enough" over the middle of his answer, and "Go on" over
    another. With everyone on one track there is no removing that without
    removing him too; with one voice per track it is a matter of turning hers
    off for two seconds while his carries on underneath. ``"mute":
    [{"role": "mira", "from": 189.3, "to": 192.0}]`` on a mix:clean cut,
    times on the same clock as the cut's start and end. Pad a mute into the
    silence either side of what it removes: the switch is instant."""
    base = float(cut.get("start") or 0.0)
    parts = []
    for m in cut.get("mute") or []:
        if str(m.get("role")) != role:
            continue
        a = max(0.0, float(m["from"]) - base)
        b = max(a, float(m["to"]) - base)
        parts.append(f"volume=0:enable='between(t,{a:.3f},{b:.3f})'")
    return ("," + ",".join(parts)) if parts else ""


def _piece_clean(cut: dict, srcs: List[tuple], out: Path) -> Path:
    """One conversation cut, folded from the processed per-speaker tracks.

    Sept 22 2026. This is the ``balance`` path done properly. ``balance``
    levels the two SIDES of a stereo per-person recording separately and folds
    them, which was the right answer while the only thing we had was that
    recording. But the left side is the guest's microphone with everything it
    overheard still in it, so the published episode carried Mira twice on any
    tape where the guest had no headphones on.

    The processed tracks are one voice each, on the room's clock, with the
    others already gated out. So: level every speaker on their own — the same
    per-side chain, for the same reason, a guest who sat six decibels over
    everyone is still a guest who sat six decibels over everyone — give Mira
    her presence EQ and nobody else, and fold. Every mixing decision is made on
    one person's voice rather than on a mixture.
    """
    restore = RESTORE if cut.get("restore", True) else None
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for _role, src in srcs:
        if cut.get("start") is not None:
            cmd += ["-ss", str(cut["start"])]
        if cut.get("end") is not None:
            cmd += ["-to", str(cut["end"])]
        cmd += ["-i", str(src)]
    chains, labels = [], []
    for i, (role, _src) in enumerate(srcs):
        # VOICE_MATCH is Mira's presence correction, measured against a real
        # microphone on the same tape. On the stereo path it landed on the
        # channel that carries her AND the co-host, so it was quietly
        # equalising a human being too. Here it lands on her alone.
        extra = ("," + VOICE_MATCH) if role == "mira" else ""
        extra += _mutes(cut, role)
        gain = _speech_gain(_src, cut.get("start"), cut.get("end"), _pan_of(_src))
        side = (LOCAL_SIDE.format(gain=gain)
                if _TRACK_SOURCE.get(str(_src)) == "local" and not _pan_of(_src)
                else CLEAN_SIDE.format(restore=restore or "anull", gain=gain))
        pick = _pan_of(_src) or "aformat=channel_layouts=mono"
        chains.append(f"[{i}:a]{pick},{side}{extra}[c{i}]")
        labels.append(f"[c{i}]")
    fold = ("".join(labels) + f"amix=inputs={len(srcs)}:duration=longest:"
            f"normalize=0,{BALANCE_GLUE}[o]")
    cmd += ["-filter_complex", ";".join(chains) + ";" + fold, "-map", "[o]",
            "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(out)]
    subprocess.run(cmd, check=True)
    if cut.get("gaps", True):
        closed = close_gaps(out, cut.get("max_gap"))
        # Kept on this run's copy of the cut (never the file) for edit_clock:
        # where each stretch of the room lands in the episode.
        cut["_gaps_removed"] = closed.get("removed") or []
        logger.info("gaps closed in %s: %d, %.1fs", out.name,
                    closed.get("closed", 0), closed.get("removed_sec", 0.0))
    return out


def _silence(seconds: float, out: Path) -> Path:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-t", str(seconds), "-i", "anullsrc=r=48000:cl=mono",
                    "-c:a", "pcm_s16le", str(out)], check=True)
    return out


def _room_tone(seconds: float, out: Path, source_wav: Path | None = None, *,
               at_end: bool = True) -> Path:
    """A pad of *seconds* carrying the room of the piece beside it.

    Nov 3 2026. Every ``gap`` in an EDL was ``_silence``: exact zeros. The
    published edits carried 50.6 s of them — the floor of a real room (the
    guest's, which is what makes the file sound real) switched to nothing
    and back at every seam between an answer and Mira's next question, and
    the only file on the network with digital zero in it was the flagship
    interview. The pad is now the quietest 120 ms of the adjacent GUEST
    piece's facing edge, looped (``engine.story_breaks.write_room_tone_pad``,
    the story-pause machinery), after that piece's own restore chain has
    run, so the tone is the cleaned tone. With no *source_wav*, or when no
    window with any energy can be found (a gated track's zeros are not a
    room), the pad is the silence it was. The attempt never raises.
    """
    how = write_room_tone_pad(out, float(seconds), source_wav, at_end=at_end)
    if how != "room_tone":
        logger.info("pad %s (%.2fs): digital silence — %s", out.name, seconds,
                    "no adjacent piece" if source_wav is None else "no room tone found")
    return out


def _tone_source(cuts: List[dict], pieces: List[Path | None], i: int):
    """``(piece, at_end)`` of the rendered piece whose room a gap at *i*
    should carry: the conversation beside it first (the piece before it,
    then the one after), then any neighbour that is not itself a gap, else
    ``(None, True)`` for silence."""
    neighbours = ((i - 1, True), (i + 1, False))
    for wanted in (("room", "guest"), None):
        for j, at_end in neighbours:
            if not 0 <= j < len(cuts) or pieces[j] is None:
                continue
            kind = piece_kind(cuts[j])
            if kind == "gap":
                continue
            if wanted is None or kind in wanted:
                return pieces[j], at_end
    return None, True


def _master_cmd(pieces: List[Path], episode: Path,
                room_bed_db: float | None = None) -> List[str]:
    """The one lossy encode of the edit: every piece (PCM WAV) joined,
    mastered to the published loudness and written at the network's own
    master setting (``engine.audio.JOIN_MP3_ENCODE_ARGS`` — VBR ``-q:a 0``,
    never a CBR cap). Nov 3 2026: this carried ``-b:a 128k``, the only
    published file on the network that did."""
    inputs: List[str] = []
    labels: List[str] = []
    for i, piece in enumerate(pieces):
        inputs += ["-i", str(piece)]
        labels.append(f"[{i}:a]")
    graph = "".join(labels) + f"concat=n={len(pieces)}:v=0:a=1,{LOUDNESS}[out]"
    if room_bed_db is not None:
        lo, hi = ROOM_BED_LIMITS
        level = min(hi, max(lo, float(room_bed_db)))
        # After the loudness pass, so nothing downstream lifts it.
        graph = (graph[:-len("[out]")] + ",aresample=48000[voices];"
                 + ROOM_BED.format(gain=level - ROOM_BED_RAW_DB) + "[bed];"
                 + "[voices][bed]amix=inputs=2:duration=first:normalize=0[out]")
    return ["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", graph,
            "-map", "[out]", "-ar", "48000", "-ac", "1",
            *JOIN_MP3_ENCODE_ARGS, str(episode)]


def _duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        return 0.0


# How far back to look for the real end of the conversation, and how much of
# the silence after the last word to keep.
END_SEARCH_SEC = 6.0
END_KEEP_SEC = 0.5


def _loud_frames(src, lo: float, hi: float, cut: dict | None = None):
    """10 ms frames of the fold from ``lo`` to ``hi``, True where anyone is
    talking (as the fold will be HEARD: each voice at its playing level,
    muted speakers muted). None when the probe fails or reads nothing."""
    srcs = [src] if isinstance(src, (str, Path)) else list(src)
    # (role, path) pairs: listen to the fold as it will be HEARD, with any
    # muted speaker already muted. Sept 26 2026, Dr. Brandt: the probe heard
    # Mira's muted "I'm glad you could join us" over his goodbye, found no
    # pause after it, settled on the pause before it, and cut "My pleasure,
    # thank you so much for having me" off the end of the episode.
    roles = [s[0] if isinstance(s, tuple) else "" for s in srcs]
    srcs = [s[1] if isinstance(s, tuple) else s for s in srcs]

    cmd = ["ffmpeg", "-v", "error"]
    for one in srcs:
        cmd += ["-ss", str(lo), "-to", str(hi), "-i", str(one)]
    if len(srcs) > 1:
        probe_cut = {**(cut or {}), "start": lo}
        # At the level each voice will be played at (a quiet guest's raw
        # track dips under the silence line between syllables), with anyone
        # muted already muted.
        chains = "".join(
            f"[{i}:a]{_pan_of(srcs[i]) or 'anull'},"
            f"volume={_speech_gain(srcs[i], pan=_pan_of(srcs[i])):.1f}dB"
            f"{_mutes(probe_cut, roles[i])}[p{i}];"
            for i in range(len(srcs)))
        labels = "".join(f"[p{i}]" for i in range(len(srcs)))
        cmd += ["-filter_complex", chains + f"{labels}amix=inputs={len(srcs)}:"
                "duration=longest:normalize=0[o]", "-map", "[o]"]
    cmd += ["-ac", "1", "-ar", "8000", "-f", "f32le", "-"]
    try:
        raw = subprocess.run(cmd, capture_output=True, timeout=180).stdout
    except Exception:  # noqa: BLE001 — the nominal end is a fine fallback
        logger.exception("silence probe failed (non-fatal)")
        return None
    import numpy as np
    x = np.frombuffer(raw, dtype=np.float32)
    hop = 80                                   # 10 ms
    n = len(x) // hop
    if n == 0:
        return None
    db = 20 * np.log10(np.sqrt(np.mean(x[:n * hop].reshape(n, hop) ** 2, axis=1)) + 1e-9)
    return db > -45.0


def _last_silence_before(src, end: float, cut: dict | None = None) -> float | None:
    """Where everyone stopped talking, just before ``end``.

    Sept 22 2026. An EDL's end comes from transcript timestamps, and those are
    approximate at both edges: Meridan Zerner's closing line was stamped nine
    seconds long and ran fourteen, so the cut took "It is complex." off the
    end; correcting it to the next speaker's stamp then included the first
    three quarters of a second of Mira's live "Thank you, Meridan", because
    that stamp was itself nearly a second late. Two failures from the same
    cause, in opposite directions, on the same episode.

    The audio does not need to be guessed at. Look at the last few seconds
    before the nominal end and find where speech actually stops — the fold is
    silent only when NOBODY is talking, which is exactly the seam an editor
    would choose.

    ``src`` is one file or several. Several are folded first, because with the
    speakers on separate tracks no single one of them can answer "has everyone
    stopped": the guest's track is silent through every question Mira asks.
    """
    srcs = [src] if isinstance(src, (str, Path)) else list(src)
    # (role, path) pairs: listen to the fold as it will be HEARD, with any
    # muted speaker already muted. Sept 26 2026, Dr. Brandt: the probe heard
    # Mira's muted "I'm glad you could join us" over his goodbye, found no
    # pause after it, settled on the pause before it, and cut "My pleasure,
    # thank you so much for having me" off the end of the episode.
    roles = [s[0] if isinstance(s, tuple) else "" for s in srcs]
    srcs = [s[1] if isinstance(s, tuple) else s for s in srcs]
    lo = max(0.0, end - END_SEARCH_SEC)

    cmd = ["ffmpeg", "-v", "error"]
    for one in srcs:
        cmd += ["-ss", str(lo), "-to", str(end + 0.5), "-i", str(one)]
    if len(srcs) > 1:
        probe_cut = {**(cut or {}), "start": lo}
        # At the level each voice will be played at (a quiet guest's raw
        # track dips under the silence line between syllables), with anyone
        # muted already muted.
        chains = "".join(
            f"[{i}:a]{_pan_of(srcs[i]) or 'anull'},"
            f"volume={_speech_gain(srcs[i], pan=_pan_of(srcs[i])):.1f}dB"
            f"{_mutes(probe_cut, roles[i])}[p{i}];"
            for i in range(len(srcs)))
        labels = "".join(f"[p{i}]" for i in range(len(srcs)))
        cmd += ["-filter_complex", chains + f"{labels}amix=inputs={len(srcs)}:"
                "duration=longest:normalize=0[o]", "-map", "[o]"]
    cmd += ["-ac", "1", "-ar", "8000", "-f", "f32le", "-"]
    try:
        raw = subprocess.run(cmd, capture_output=True, timeout=180).stdout
    except Exception:  # noqa: BLE001 — the nominal end is a fine fallback
        logger.exception("silence probe failed (non-fatal)")
        return None
    import numpy as np
    x = np.frombuffer(raw, dtype=np.float32)
    hop = 80                                   # 10 ms
    n = len(x) // hop
    if n == 0:
        return None
    db = 20 * np.log10(np.sqrt(np.mean(x[:n * hop].reshape(n, hop) ** 2, axis=1)) + 1e-9)
    loud = db > -45.0
    at_end = int(round((end - lo) / 0.01))
    before = np.where(loud[:at_end])[0]
    if not len(before):
        return None
    last = lo + (before[-1] + 1) * 0.01
    # Already quiet at the nominal end: the last word stopped at ``last``,
    # however soon the next speaker comes in afterwards.
    if end - last >= 0.08:
        return min(last + END_KEEP_SEC, end)
    # Still talking at the nominal end: go back to the last real pause
    # (a third of a second or more) and end there.
    quiet = ~loud[:at_end]
    run, found = 0, None
    for i in range(len(quiet)):
        run = run + 1 if quiet[i] else 0
        if run == 35:
            found = i - 34
    if found is None:
        return None
    at = lo + found * 0.01
    if not (lo < at < end):
        return None
    return at + END_KEEP_SEC


# The shortest pause that separates an acknowledgment from the question after
# it, and how far past the word-count estimate it may sit.
ACK_PAUSE_MIN_SEC = 0.15
ACK_SEARCH_AFTER_SEC = 1.5


def ack_pause(loud, lo: float, until: float) -> float | None:
    """The room second to start on, just after the pause that ends an
    acknowledgment, from 10 ms ``loud`` frames starting at ``lo``. The pause
    must follow speech (the acknowledgment) and be followed by speech (the
    next question), begin after a third of the estimate has been spoken, and
    sit no further than ``ACK_SEARCH_AFTER_SEC`` past the estimate; the one
    nearest the estimate wins. None when there is no such pause."""
    need = int(round(ACK_PAUSE_MIN_SEC / 0.01))
    earliest = lo + (until - lo) / 3.0
    latest = until + ACK_SEARCH_AFTER_SEC
    runs, i, n = [], 0, len(loud)
    while i < n:
        if loud[i]:
            i += 1
            continue
        j = i
        while j < n and not loud[j]:
            j += 1
        a, b = lo + i * 0.01, lo + j * 0.01
        if (j - i >= need and earliest <= a <= latest and any(loud[:i])
                and j < n and any(loud[j:])):
            runs.append((abs(a - until), a, b))
        i = j
    if not runs:
        return None
    _d, _a, b = min(runs)
    return round(max(lo, b - 0.08), 2)


# How far around a line's whole-second stamp its first word can begin, and the
# sliver kept in front of it.
FIRST_WORD_BEFORE_SEC = 0.3
FIRST_WORD_AFTER_SEC = 1.0
FIRST_WORD_KEEP_SEC = 0.08


def first_word(loud, lo: float, line: float) -> float | None:
    """The second a line's first word begins, from 10 ms ``loud`` frames that
    start at ``lo``. ``line`` is the line's stamp, a second cut down, so the
    word begins at the stamp or within the second after it: the first speech
    from there on that follows a pause. A word already being said at the stamp
    is that word when it began just before (a stamp can be late by a hair);
    speech that began earlier belongs to whoever spoke before. None when
    neither is found."""
    need = int(round(ACK_PAUSE_MIN_SEC / 0.01))
    starts, quiet = [], need          # the frames before ``lo`` are not known
    for i, on in enumerate(loud):
        if on and quiet >= need and i:
            starts.append(lo + i * 0.01)
        quiet = 0 if on else quiet + 1
    after = [t for t in starts if line - 0.005 <= t <= line + FIRST_WORD_AFTER_SEC]
    if after:
        return round(after[0], 2)
    before = [t for t in starts if line - FIRST_WORD_BEFORE_SEC <= t < line]
    return round(before[-1], 2) if before else None


def _open_on_the_first_word(cut: dict, src) -> None:
    """Start the conversation just before the first word of the line it opens
    on. Dec 26 2026: the cutter opens 0.6 s after the line's stamp, to keep
    the talk before it out, and that landed inside her first word on three of
    the ten episodes checked ("Hello, Luke" aired as "-lo, Luke"). Only ever
    earlier than the cutter's own start, which stands when the audio shows no
    word; a piece the cutter did not mark is left alone."""
    try:
        line, start = float(cut["opens_on"]), float(cut["start"])
    except (KeyError, TypeError, ValueError):
        return
    lo = max(0.0, line - FIRST_WORD_BEFORE_SEC - ACK_PAUSE_MIN_SEC - 0.05)
    loud = _loud_frames(src, lo, line + FIRST_WORD_AFTER_SEC + 0.1, cut)
    at = first_word(loud, lo, line) if loud is not None else None
    if at is None or at - FIRST_WORD_KEEP_SEC >= start:
        return
    logger.info("the conversation opens on its first word: %.2fs -> %.2fs",
                start, at - FIRST_WORD_KEEP_SEC)
    cut["start"] = round(max(0.0, at - FIRST_WORD_KEEP_SEC), 2)


def _start_after_the_ack(cut: dict, src) -> None:
    """Take Mira's acknowledgment of a pass off the front of the piece after
    it, when it shares its transcript line with her next question ("Of
    course, a different one. You refuse MQL targets..."). Nov 27 2026. The
    piece starts on the line as the fallback, so a probe that finds no
    pause keeps the acknowledgment rather than guessing a cut through a
    word; that is logged so it shows at gate 1."""
    ack = cut.get("skip_ack") or {}
    try:
        lo, until = float(ack["line_at"]), float(ack["until_sec"])
    except (KeyError, TypeError, ValueError):
        return
    loud = _loud_frames(src, lo, until + ACK_SEARCH_AFTER_SEC + 1.0, cut)
    at = ack_pause(loud, lo, until) if loud is not None else None
    if at is None:
        logger.warning("no pause after Mira's %d words at %.1fs — they stay in",
                       len(str(ack.get("ack") or "").split()), lo)
        return
    # Counts only: the job's log is public and the episode may not be.
    logger.info("Mira's first %d words taken off the front, %.1fs -> %.1fs",
                len(str(ack.get("ack") or "").split()),
                float(cut.get("start") or lo), at)
    cut["start"] = at
    cut["_ack_skipped"] = True


def _end_on_the_last_word(cut: dict, src) -> None:
    """Move a conversation cut's end onto the silence after the last word."""
    end = cut.get("end")
    if end is None:
        return
    # A hand edit that placed its end on the exact pause, word-timed, says so
    # and is not second-guessed.
    if cut.get("exact_end"):
        return
    found = _last_silence_before(src, float(end), cut)
    if found is None or abs(found - float(end)) < 0.05:
        return
    logger.info("end of the conversation: %.1fs -> %.1fs (the last word ends "
                "%.1fs before the timestamp said)", float(end), found,
                float(end) - found)
    cut["end"] = round(found, 2)

def piece_kind(cut: dict) -> str:
    """What a cut plays: ``narration`` (Mira's scripted lines), ``mira`` /
    ``guest`` (one speaker's own track; a co-host's counts as ``guest``, Mira
    is not heard in it), ``room`` (the conversation) or ``gap``."""
    if cut.get("gap") is not None:
        return "gap"
    ref = str(cut.get("from", ""))
    if ref.startswith("narration:"):
        return "narration"
    if ref == "track:mira":
        return "mira"
    if ref.startswith("track:"):
        return "guest"
    return "room"


def pieces_of(cuts: List[dict], durations: List[float]) -> List[dict]:
    """``[{"from", "to", "kind"}]`` on the edit's clock, one per cut."""
    out, at = [], 0.0
    for cut, dur in zip(cuts, durations):
        out.append({"from": round(at, 2), "to": round(at + float(dur), 2),
                    "kind": piece_kind(cut)})
        at += float(dur)
    return out


def assemble(slug: str) -> dict:
    spec_path = EDL_DIR / f"{slug}.json"
    # See narrate._stored_spec: an auto cut's EDL lives on the runner that
    # made it and in episode_edits, never in the repo.
    from narrate import _stored_spec
    spec = (json.loads(spec_path.read_text(encoding="utf-8"))
            if spec_path.exists() else _stored_spec(slug, "edl"))
    if not spec:
        raise SystemExit(f"no EDL at {spec_path} and none stored for {slug!r}")
    show = get_show(spec.get("show"))  # ""/None → DEFAULT_SHOW
    run_id = spec["run_id"]
    runs = sb_select("interview_runs", f"id=eq.{run_id}")
    if not runs:
        raise SystemExit(f"no interview_runs row {run_id}")
    run = runs[0]
    cuts = spec.get("cuts") or []
    if not cuts:
        raise SystemExit("EDL has no cuts")
    # Oct 21 2026: the guest's own cut windows (marked on the review page, on
    # the room clock) come out of the file THIS step builds, which is the one
    # that publishes. produce_episode applied them to a file nobody shipped.
    package = _live_package(run_id, _interview_id(spec, run))
    _windows_onto_the_room(package, run)
    windows = normalise_windows((package or {}).get("guest_redaction_windows"))
    room_offset = float(spec.get("room_offset_sec") or 0.0)
    cuts, applied = apply_windows(cuts, windows, room_offset)
    if windows:
        logger.info("%d passage(s) the guest marked are cut from the edit", applied)

    cache: Dict[str, Path] = {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        pieces: List[Path] = []
        conversation = ("run:", "track:", "mix:")

        # A balanced cut is a conversation whatever its source is called: Oct
        # 7 2026, Vincent Rylan's rebuilt leg is a URL, and without this the
        # last cut of his episode would end on the transcript's timestamp
        # instead of the silence after his last word.
        def _is_conversation(c: dict) -> bool:
            return (str(c.get("from", "")).startswith(conversation)
                    or bool(c.get("balance")))
        other_runs: Dict[str, dict] = {}
        last_conversation = max(
            (i for i, c in enumerate(cuts)
             if _is_conversation(c)
             and c.get("end") is not None),
            default=-1)
        # A gap is rendered after its neighbours, from the room of the piece
        # beside it (_room_tone); until then its slot holds its place.
        gaps: List[tuple] = []
        for i, cut in enumerate(cuts):
            out = work / f"{i:03d}.wav"
            if cut.get("gap") is not None:
                pieces.append(None)  # type: ignore[arg-type]
                gaps.append((i, float(cut["gap"]), out))
                continue
            ref = str(cut["from"])
            # Oct 5 2026: a piece can come from another recording of the same
            # conversation (a closing session spliced onto the first one).
            src_run = run
            if cut.get("run_id") and str(cut["run_id"]) != str(run.get("id")):
                key = f"run:{cut['run_id']}"
                if key not in other_runs:
                    rows = sb_select("interview_runs", f"id=eq.{cut['run_id']}")
                    if not rows:
                        raise SystemExit(f"no interview_runs row {cut['run_id']}")
                    other_runs[key] = rows[0]
                src_run = other_runs[key]
            # The last stretch of conversation decides where the episode ends,
            # so its end is measured from the audio rather than trusted from
            # the transcript. Earlier cuts are seams in the middle, where a
            # tenth of a second either way is nobody's business.
            if ref == "mix:clean":
                tracks = _clean_sources(src_run, show)
                if not tracks:
                    raise SystemExit(
                        "mix:clean needs the processed per-speaker tracks and "
                        "the run row has none — post_interview records them "
                        "under grok_session_log.tracks.processed")
                srcs = [(role, _fetch(url, work / f"src_{abs(hash(url))}.bin",
                                      cache))
                        for role, url in tracks]
                sides = ((src_run.get("grok_session_log") or {}).get("tracks")
                         or {}).get("processed_channels") or {}
                origin = ((src_run.get("grok_session_log") or {}).get("tracks")
                          or {}).get("sources") or {}
                for role, path in srcs:
                    side = str(sides.get(role) or "")
                    if side in CHANNEL_FILTERS:
                        _TRACK_PAN[str(path)] = CHANNEL_FILTERS[side]
                    _TRACK_SOURCE[str(path)] = str(origin.get(role) or "")
                _open_on_the_first_word(cut, srcs)
                if cut.get("skip_ack"):
                    _start_after_the_ack(cut, srcs)
                if i == last_conversation:
                    _end_on_the_last_word(cut, srcs)
                pieces.append(_piece_clean(cut, srcs, out))
                logger.info("cut %d: %s (%s) -> %.1fs", i, ref,
                            ", ".join(r for r, _ in srcs), _duration(out))
                continue
            url = _resolve(ref, src_run, show, spec.get("narration", ""))
            if ref.startswith("track:") and not cut.get("channel"):
                side = str((((src_run.get("grok_session_log") or {}).get("tracks")
                             or {}).get("processed_channels") or {})
                           .get(ref.split(":", 1)[1]) or "")
                if side in CHANNEL_FILTERS:
                    cut = {**cut, "channel": side}
            src = _fetch(url, work / f"src_{abs(hash(url))}.bin", cache)
            _open_on_the_first_word(cut, src)
            if cut.get("skip_ack") and _is_conversation(cut):
                _start_after_the_ack(cut, src)
            if i == last_conversation and _is_conversation(cut):
                _end_on_the_last_word(cut, src)
            pieces.append(_piece(cut, src, out))
            logger.info("cut %d: %s -> %.1fs", i, ref, _duration(out))

        for i, seconds, out in gaps:
            src, at_end = _tone_source(cuts, pieces, i)
            pieces[i] = _room_tone(seconds, out, src, at_end=at_end)
        assert all(p is not None for p in pieces)

        piece_durations = [_duration(piece) for piece in pieces]
        # Oct 27 2026: the room-to-episode clock, so the chapters (written on
        # the room's clock) are published where the episode actually is.
        from edit_transcript import edit_clock
        clock = edit_clock(cuts, piece_durations, room_offset)
        # Oct 28 2026: what each stretch of the edit is, so the video knows
        # where Mira is heard alone (her narration) and where she cannot be
        # (a cut of the guest's own track).
        edit_pieces = pieces_of(cuts, piece_durations)
        episode = work / "episode.mp3"
        subprocess.run(_master_cmd(pieces, episode, spec.get("room_bed_db")), check=True)
        seconds = _duration(episode)
        # Nov 3 2026: what the SHIPPED file is — its bitrate and how much of
        # it is exact zeros — read from the file itself (never raises; an
        # unreadable file records None, never 0).
        shipped = audio_metrics.shipped_file_metrics(episode)
        logger.info("shipped file: %s kbps, %s s of digital zero",
                    shipped.get("encode_kbps"), shipped.get("digital_zero_sec"))
        # Sept 18 2026: the same key every time meant the CDN kept serving
        # the FIRST assembly to anyone who had already played it. Patrick
        # listened to Sheldon's corrected ending three times and heard the
        # old cut three times. Every assembly gets its own file.
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M%S")
        url = r2_upload(episode, show.r2_key("raw", f"{run_id}_edit_{stamp}.mp3"))

    # A transcript beside the EDL is the transcript OF THE EDIT: same cuts,
    # same running order, everyone on one clock. The pipeline's own transcript
    # describes the unedited room, which is not what a guest is asked to
    # approve, so this replaces it on the editorial package when present.
    # The transcript of the edit, re-stamped on the published file's clock
    # from the measured pieces, is what the guest is asked to approve (Oct 21
    # 2026): the room's transcript carried lines the edit removed.
    edit_text = ""
    try:
        narration_texts = _narration_texts(spec.get("narration", ""))
        edit_text = transcript_of_the_edit(
            (package or {}).get("transcript_raw") or "", cuts, piece_durations,
            room_offset, narration_texts)
        if package and edit_text:
            sb_update("editorial_packages", f"id=eq.{package['id']}",
                      {"edit_transcript": edit_text})
            logger.info("transcript of the edit (%d lines) written to package %s",
                        edit_text.count("\n"), package["id"])
    except Exception:  # noqa: BLE001 — the episode is the point
        logger.exception("transcript of the edit not written (non-fatal)")

    transcript_path = EDL_DIR / f"{slug}.transcript.txt"
    if transcript_path.exists():
        text = transcript_path.read_text(encoding="utf-8")
        # Sept 26 2026, Viktor Popovic: an interview can carry more than one
        # package (a killed first cut beside the live one), and the edited
        # transcript went to the killed one, so his review page kept showing
        # the sections his team had asked us to remove. The live package for
        # THIS run wins; a killed one is never written to.
        pkgs = (sb_select("editorial_packages",
                          f"interview_run_id=eq.{run_id}&status=neq.killed"
                          f"&select=id&order=created_at.desc")
                or sb_select("editorial_packages",
                             f"interview_id=eq.{_interview_id(spec, run)}"
                             f"&status=neq.killed&select=id&order=created_at.desc"))
        if pkgs:
            sb_update("editorial_packages", f"id=eq.{pkgs[0]['id']}",
                      {"transcript_cleaned": text})
            logger.info("transcript of the edit written to package %s (%d chars)",
                        pkgs[0]["id"], len(text))
        else:
            logger.warning("no editorial package for %s — transcript not written",
                           _interview_id(spec, run))

    # Both review pages prefer this over the raw mix, so Patrick and the guest
    # hear the edit rather than the unedited room.
    log = dict(run.get("grok_session_log") or {})
    tracks = dict(log.get("tracks") or {})
    tracks["preview"] = url
    tracks["edit"] = {"slug": slug, "url": url, "duration_sec": round(seconds, 1),
                      "clock": clock,
                      "pieces": edit_pieces,
                      # Oct 28 2026: the clock's room times carry this; the
                      # video renderer takes it off to reach the guest leg.
                      "room_offset_sec": room_offset,
                      # publish_episode refuses to ship this file if the guest
                      # has marked a window since it was built.
                      "windows_applied": applied,
                      "windows_hash": windows_hash(windows),
                      # Nov 3 2026: encode_kbps / digital_zero_sec of the file
                      # at `url`, measured from it (audio_metrics).
                      "shipped": shipped,
                      "built_at": dt.datetime.now(dt.timezone.utc).isoformat()}
    log["tracks"] = tracks
    sb_update("interview_runs", f"id=eq.{run_id}", {"grok_session_log": log})
    run = {**run, "grok_session_log": log}      # the email gives the times of this edit
    logger.info("episode %s (%.0f min) -> %s", slug, seconds / 60, url)
    try:
        from learning import record_shipped_metrics
        record_shipped_metrics(_interview_id(spec, run), shipped)
    except Exception:  # noqa: BLE001 — metrics never block an episode
        logger.exception("shipped-file metrics not recorded (non-fatal)")
    # Oct 5 2026: what the edit took out of Mira's own voice is the plainest
    # verdict on it, and the grading pass runs before anyone edits. Tell the
    # learning loop. transcript_raw, not cleaned: it is never replaced by the
    # transcript of an edit, so it stays on the room clock the EDL uses.
    try:
        from learning import record_editor_cuts
        iid = _interview_id(spec, run)
        raws = sb_select("editorial_packages",
                         f"interview_id=eq.{iid}&status=neq.killed"
                         "&select=transcript_raw&order=created_at.desc&limit=1")
        cut = record_editor_cuts(show.slug, iid, spec,
                                 (raws[0].get("transcript_raw") if raws else "") or "")
        logger.info("the edit cut %d new line(s) of Mira's; the loop has them", cut)
    except Exception:  # noqa: BLE001 — the episode is the point
        logger.exception("could not report the edit's cuts (non-fatal)")

    try:
        _tell_patrick(spec, show, slug, url, seconds, run)
    except Exception:  # noqa: BLE001
        # The episode exists either way; losing the email must not lose it.
        logger.exception("could not announce the episode — it is at %s", url)
    return {"url": url, "duration_sec": seconds}


def _windows_onto_the_room(package: dict | None, run: dict) -> None:
    """Move windows the guest marked on the edit's transcript onto the room's
    clock, in place and on the package, before anything is cut (Nov 6 2026).

    The stored edit clock is the one of the edit the guest reviewed, and this
    build replaces it, so the result is written back at once: the next build
    must never convert the same windows with a different clock. Refuses when
    there is no clock, because cutting edit times as room times removes
    words the guest never marked."""
    raw = (package or {}).get("guest_redaction_windows") or []
    if not windows_marked_on_the_edit(raw):
        return
    clock = (((run.get("grok_session_log") or {}).get("tracks") or {})
             .get("edit") or {}).get("clock")
    if not clock:
        raise SystemExit("the guest marked lines on the edit's transcript and no "
                         "edit clock is stored to place them on the room's clock")
    moved = windows_to_room_clock(raw, clock)
    sb_update("editorial_packages", f"id=eq.{package['id']}",
              {"guest_redaction_windows": moved})
    package["guest_redaction_windows"] = moved
    for w in moved:
        if w.get("edit_start_sec") is not None:
            logger.info("guest window %.1f-%.1fs of the edit is %.1f-%.1fs of the room",
                        w["edit_start_sec"], w["edit_end_sec"], w["start_sec"], w["end_sec"])


def _live_package(run_id: str, interview_id: str) -> dict | None:
    """The newest package that is still alive for this run (or interview)."""
    try:
        pkgs = (sb_select("editorial_packages",
                          f"interview_run_id=eq.{run_id}&status=neq.killed"
                          "&select=id,transcript_raw,guest_redaction_windows"
                          "&order=created_at.desc")
                or (sb_select("editorial_packages",
                              f"interview_id=eq.{interview_id}&status=neq.killed"
                              "&select=id,transcript_raw,guest_redaction_windows"
                              "&order=created_at.desc") if interview_id else []))
    except Exception:  # noqa: BLE001
        logger.exception("could not read the editorial package (non-fatal)")
        return None
    return pkgs[0] if pkgs else None


def _narration_texts(narration_slug: str) -> Dict[str, str]:
    """``{segment id: text}`` of the narration this edit reads from."""
    if not narration_slug:
        return {}
    try:
        from narrate import _stored_spec
        path = Path(__file__).parent / "narration" / f"{narration_slug}.json"
        spec = (json.loads(path.read_text(encoding="utf-8")) if path.exists()
                else _stored_spec(narration_slug, "narration")) or {}
        return {str(seg.get("id")): str(seg.get("text") or "")
                for seg in (spec.get("segments") or []) if seg.get("id")}
    except Exception:  # noqa: BLE001
        return {}


def _improvements(show_slug: str, interview_id: str) -> str:
    """What she will try next time, in the same email as the episode."""
    if not interview_id:
        return ""
    try:
        from learning import improvement_summary
        return improvement_summary(show_slug, interview_id)
    except Exception:  # noqa: BLE001 — the episode is the point
        logger.exception("improvement summary failed (non-fatal)")
        return ""


def _clock_of(run: dict | None) -> list:
    """The room-to-episode clock of the edit the email is about."""
    tracks = ((run or {}).get("grok_session_log") or {}).get("tracks") or {}
    return (tracks.get("edit") or {}).get("clock") or []


def _claims_note(interview_id: str, run: dict | None = None) -> str:
    """What was said on the tape that somebody should check first (Dec 26 2026)."""
    try:
        import claims_to_check
        return claims_to_check.for_email(interview_id, _clock_of(run))
    except Exception:  # noqa: BLE001 — the episode is the point
        logger.exception("claims note failed (non-fatal)")
        return ""


def _tighter_note(interview_id: str, run: dict | None = None) -> str:
    """Where the episode could lose a minute (Dec 26 2026, room_reader.py)."""
    try:
        import room_reader
        return room_reader.for_email(interview_id, _clock_of(run))
    except Exception:  # noqa: BLE001 — the episode is the point
        logger.exception("tighter-edit note failed (non-fatal)")
        return ""


def _interview_id(spec: dict, run: dict | None) -> str:
    """The interview this edit belongs to.

    Sept 15 2026: an EDL without an "interview_id" key took the whole
    assemble job down with a KeyError — AFTER the episode was built and
    uploaded, so the work was done and nobody was told. The run row knows
    its own interview; the EDL saying so is a convenience, not a
    requirement.
    """
    if spec.get("interview_id"):
        return str(spec["interview_id"])
    if run and run.get("interview_id"):
        return str(run["interview_id"])
    rows = sb_select("interview_runs",
                     f"id=eq.{spec.get('run_id')}&select=interview_id")
    return str(rows[0]["interview_id"]) if rows else ""


def _sync_warning(run: dict | None) -> str:
    """A loud line when a track could not be placed on the room's clock.

    Sept 15 2026: the Adrian Wolfberg episode went out for review with the
    co-host's leg sitting at zero because it never correlated. The pipeline
    knew — it flagged the package "unaligned:host" — and then emailed the
    episode as though nothing were wrong. A warning nobody is shown is not
    a warning.
    """
    tracks = ((run or {}).get("grok_session_log") or {}).get("tracks") or {}
    bad = [str(r) for r in (tracks.get("unaligned") or [])]
    if not bad:
        return ""
    who = " and ".join(bad)
    return ("<p style='background:#FEF3C7;border-left:4px solid #D97706;"
            "padding:.8em 1em;margin:0 0 1em'><strong>Listen for sync before "
            f"anything else.</strong> The {who} track could not be lined up "
            "with the room, so that voice may sit in a different time frame "
            "from the others. If it does, do not approve this — tell me and "
            "I will re-place it.</p>")


def _placement_notes(run: dict | None) -> str:
    """What the pipeline did to the tapes that Patrick would otherwise
    only hear as "something is different": a leg placed in pieces because
    its recorder lost time, a microphone relieved of the others' bleed."""
    tracks = ((run or {}).get("grok_session_log") or {}).get("tracks") or {}
    # Oct 22 2026: said as what to listen for, not as what the pipeline did
    # ("placed in 3 pieces… 9 dB under its own" told Patrick nothing he could
    # act on). Dec 26 2026: times are the episode's own. They were the room's,
    # which the review page stopped showing on Oct 21.
    from edit_transcript import room_to_edit
    clock = _clock_of(run)
    lines = []
    for role, pieces in (tracks.get("pieces") or {}).items():
        spots = [room_to_edit(clock, float(p["from"])) if clock else float(p["from"])
                 for p in (pieces or [])[1:]]
        at = " and ".join(f"{int(t // 60)}:{int(t % 60):02d}" for t in spots if t is not None)
        if at:
            who = "Mira's" if role == "mira" else f"The {role}'s"
            lines.append(f"Listen around {at}: {who} recording skipped there and "
                         f"was patched back in place.")
    for role, stat in (tracks.get("bleed") or {}).items():
        if stat and stat.get("bleed"):
            mins = round(float(stat.get("muted_sec") or 0) / 60)
            lines.append(f"The {role} used speakers rather than headphones, so Mira's "
                         f"voice was filtered out of their microphone"
                         + (f" (about {mins} minutes of it)" if mins else "")
                         + "; if a short answer of theirs sounds clipped, that is why.")
    if not lines:
        return ""
    return "<p style='color:#555'>" + " ".join(lines) + "</p>"


def _tell_patrick(spec: dict, show, slug: str, url: str, seconds: float,
                  run: dict | None = None) -> None:
    """Email the finished episode to the operator for gate 1.

    Sept 13 2026: a finished episode used to sit in R2 until someone thought
    to look. The point of assembling it is that a person hears it and says
    yes, so the assembler hands it to them.
    """
    interview_id = _interview_id(spec, run)
    # The newest package that is still alive. An interview can have several
    # — a re-run of the post-interview job makes a new one — and this used
    # to take whichever row came back first, which on Sept 15 2026 was Dan
    # Perra's oldest, killed package: the gate-1 button in the email would
    # have approved a transcript nobody wanted, for an episode nobody had
    # assembled from it.
    pkgs = sb_select(
        "editorial_packages",
        f"interview_id=eq.{interview_id}&status=neq.killed"
        "&select=id,status,created_at&order=created_at.desc")
    if not pkgs:
        pkgs = sb_select(
            "editorial_packages",
            f"interview_id=eq.{interview_id}"
            "&select=id,status,created_at&order=created_at.desc")
    pkg = pkgs[0] if pkgs else None
    apps = []
    ivs = sb_select("interviews", f"id=eq.{interview_id}&select=application_id")
    if ivs and ivs[0].get("application_id"):
        apps = sb_select("guest_applications", f"id=eq.{ivs[0]['application_id']}")
    guest = (apps[0].get("name") if apps else None) or "the guest"
    about = ""
    try:
        import html as _h
        from common import interview_subject
        iv_full = sb_select("interviews", f"id=eq.{interview_id}") if interview_id else []
        text = interview_subject(iv_full[0] if iv_full else None,
                                 apps[0] if apps else None, for_guest=False)
        about = f"<p><em>About:</em> {_h.escape(text)}</p>" if text else ""
    except Exception:  # noqa: BLE001 — the subject line is a courtesy
        logger.exception("subject line unavailable (non-fatal)")
    review = ""
    if pkg:
        try:
            review = (f"https://api.nerranetwork.com/voices/admin/review/{pkg['id']}"
                      f"/{package_review_token(pkg['id'])}")
        except Exception:  # noqa: BLE001
            logger.exception("review token unavailable")
    try:
        # Oct 22 2026: the one email per episode (post_interview no longer
        # sends its own "ready for your review" first). What it is, the two
        # links, anything to listen for, then the grade.
        send_email(
            OPERATOR_EMAIL,
            f"{show.short_label}: {guest} is ready for your review",
            "<p>Hi Patrick,</p>"
            + _sync_warning(run)
            + f"<p>{guest}'s episode is cut: {int(seconds // 60)} minutes "
            f"{int(seconds % 60):02d}, with the introduction and close.</p>"
            + about
            + f'<p><a href="{url}">Listen to the episode</a>'
            + (f' &middot; <a href="{review}">Review and approve</a>' if review else "")
            + "</p>"
            + _placement_notes(run)
            + _claims_note(interview_id, run)
            + _tighter_note(interview_id, run)
            + f"<p>Nothing reaches {guest} until you approve.</p>"
            + _improvements(show.slug, interview_id)
            + f"<p style='color:#888;font-size:85%'>To change a cut, edit "
              f"pipelines/voices/edl/{slug}.json and re-run the assemble workflow.</p>"
              f"<p>Mira</p>")
        if pkg:
            sb_update("editorial_packages", f"id=eq.{pkg['id']}",
                      {"operator_preview_sent_at": __import__("datetime")
                       .datetime.now(__import__("datetime").timezone.utc).isoformat()})
        logger.info("episode emailed to %s", OPERATOR_EMAIL)
    except Exception:  # noqa: BLE001 — the episode exists either way
        logger.exception("operator preview email failed (non-fatal)")


if __name__ == "__main__":
    slug = os.environ.get("EDL_SLUG") or (sys.argv[1] if len(sys.argv) > 1 else "")
    if not slug:
        raise SystemExit("EDL_SLUG (or argv[1]) required")
    result = assemble(slug)
    print(f"{result['duration_sec']:.0f}s\t{result['url']}")
