"""Voice a hand-written narration pickup in Mira's own voice.

Why this is not just text-to-speech (Sept 11 2026): the interview is the
Speech-to-Speech voice agent, and xAI's TTS endpoint is a different engine.
Asking both for the same voice still gives a listener two different people,
which defeats the point of a show hosted by one. So Mira reads her own
introductions and closes, through the same agent that hosts the interview.

    pipelines/voices/narration/<slug>.json
      { "show": "age_of_ai",
        "voice": "ara",                       # optional; lowercase xAI voice id
        "segments": [ {"id": "intro", "text": "..."}, ... ] }

Each segment is split into paragraphs and each paragraph is one Voximplant
session — a session with no call is torn down after 60 seconds, and a
two-minute introduction does not fit inside that. The scenario reports each
recording to the Worker; this stitches the paragraphs back together with a
short breath between them and uploads one MP3 per segment to
<r2_prefix>/narration/<slug>/<id>.mp3.

Set NARRATION_ENGINE=tts to fall back to the text-to-speech path (useful only
when the voice agent is unavailable; it will not match the interview).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import requests  # noqa: E402

from common import logger, r2_upload, sb_insert, sb_select  # noqa: E402
from shows import get_show  # noqa: E402

from engine.audio import JOIN_MP3_ENCODE_ARGS  # noqa: E402
from engine.story_breaks import write_room_tone_pad  # noqa: E402

NARRATION_DIR = Path(__file__).parent / "narration"
TAKE_TIMEOUT_SEC = 180
POLL_SEC = 5
BREATH_SEC = 0.45          # between paragraphs, so it reads as one take
SILENCE_DB = -45           # below this is silence, not speech
KEEP_SILENCE_SEC = 0.35    # a natural pause inside a paragraph
PARAGRAPH_MAX_CHARS = 420  # a paragraph must be SAID inside a 60 s session
SHORT_TAKE_RATIO = 0.6     # a take this far under its script was cut off
RETAKE_RATIO = 0.85        # ... and this far under, record it again first
RETAKES = 2                # how many second chances one paragraph gets
MIN_CHECKABLE_WORDS = 14   # below this, pace varies too much to judge
MIN_TAKE_SEC = 0.4         # ... so all a short line must prove is that it exists
# Dec 18 2026: re-measured. At 2.4 every checkable paragraph of the last
# three episodes' narration (Gary Nov 13, Logan Nov 30, MaryAnn Dec 9) "came
# back at" 71-84% of its script, under RETAKE_RATIO, and was recorded three
# times: complete reads at about 3.1 words a second, judged against a pace
# she no longer speaks at. 3.0 still leaves SHORT_TAKE_RATIO's cut-off check
# its margin: the Sept 11 truncations kept roughly one sentence of a paragraph.
WORDS_PER_SEC = 3.0        # Mira's measured pace, for the truncation check

# Speech tags (Sept 15 2026). xAI documents these for Text-to-Speech only, but
# a test take through the voice agent proved they work there too and are not
# read aloud: the tagged read came back 2.5 seconds longer than the same
# sentences plain, with a breathy low-peak-rate burst where [laugh] was and
# the word "laugh" nowhere in the transcript. Two consequences here. A tag is
# not a word, so it must not count toward the truncation estimate. And a
# wrapping tag must never be split across two takes — half of <soft>...</soft>
# in one session and half in the next is an unclosed instruction and a stray
# closer, and nobody knows what she does with that.
TAG_RE = re.compile(r"\[[a-z-]+\]|</?[a-z-]+>")
WRAP_OPEN_RE = re.compile(r"<([a-z-]+)>")
WRAP_CLOSE_RE = re.compile(r"</([a-z-]+)>")


# Oct 24 2026, Piper Martz. Her company is Aampe, said "amp", and Mira read it
# as "am-pee" in the introduction; the close read the site as "tablista
# kesmedia dot com" because the script had a stray space in it. Piper heard
# both on her review page. The script keeps the real spelling, because the
# transcript of the edit is read from it; what Mira is asked to SAY goes
# through a lexicon first. pipelines/voices/pronunciations.json holds names
# that come up on any show ({"written": "spoken"}); a spec's own
# "pronunciations" holds one guest's (a site, a surname) and wins over it.
PRONUNCIATIONS_PATH = Path(__file__).parent / "pronunciations.json"


def lexicon(spec: dict | None = None) -> Dict[str, str]:
    """``{written: spoken}`` for this spec: the shared file, then its own."""
    out: Dict[str, str] = {}
    path = PRONUNCIATIONS_PATH
    if path.exists():
        try:
            out.update(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            logger.exception("could not read %s", path)
    out.update((spec or {}).get("pronunciations") or {})
    return {str(k): str(v) for k, v in out.items()
            if str(k).strip() and not str(k).startswith("_") and str(v).strip()}


def spoken(text: str, words: Dict[str, str]) -> str:
    """The text as Mira should say it: every written form in ``words``
    replaced by its spoken form, longest first, whole words only (so "Aampe"
    changes in "Aampe's" but never inside another word or a web address)."""
    for written in sorted(words, key=len, reverse=True):
        text = re.sub(rf"(?<![\w.]){re.escape(written)}(?!\w|\.\w)",
                      lambda _m, say=words[written]: say, text)
    return text


def spoken_words(text: str) -> int:
    """Words she will actually say — tags produce sound, not words."""
    return len(TAG_RE.sub(" ", text or "").split())


def _unclosed(text: str) -> bool:
    """True when a wrapping tag opens in this chunk and does not close."""
    return WRAP_OPEN_RE.findall(text) != WRAP_CLOSE_RE.findall(text)


def paragraphs(text: str) -> List[str]:
    """Split on blank lines, then split anything too long on sentences."""
    out: List[str] = []
    for block in [b.strip() for b in (text or "").split("\n\n") if b.strip()]:
        if len(block) <= PARAGRAPH_MAX_CHARS:
            out.append(block)
            continue
        current = ""
        for sentence in block.replace("\n", " ").split(". "):
            piece = sentence if sentence.endswith(".") else sentence + "."
            too_long = current and len(current) + len(piece) + 1 > PARAGRAPH_MAX_CHARS
            if too_long and not _unclosed(current):
                out.append(current.strip())
                current = piece
            else:
                current = f"{current} {piece}".strip()
        if current.strip():
            out.append(current.strip())
    return out


# Sept 14 2026: Mira reads at roughly 5.5 kHz of bandwidth where a guest's
# microphone gives 8 kHz and more, which is most of why she sounds unlike the
# room. xAI's PCM output rate is configurable; NARRATION_AUDIO_RATE lets a run
# ask for one so the difference can be measured rather than assumed.
AUDIO_RATE = int(os.environ.get("NARRATION_AUDIO_RATE", "0") or 0)


def _record_take(slug: str, segment_id: str, seq: int, text: str, voice: str) -> str:
    from voximplant.api_clients.voximplant_client import start_narration_take

    take_id = f"{slug}-{segment_id}-{seq}-{uuid.uuid4().hex[:8]}"
    sb_insert("narration_takes", {"slug": slug, "segment_id": segment_id,
                                  "seq": seq, "take_id": take_id})
    start_narration_take(take_id, text, voice=voice, audio_rate=AUDIO_RATE)
    deadline = time.time() + TAKE_TIMEOUT_SEC
    while time.time() < deadline:
        time.sleep(POLL_SEC)
        rows = sb_select("narration_takes", f"take_id=eq.{take_id}")
        row = rows[0] if rows else {}
        if row.get("status") == "ok" and row.get("record_url"):
            logger.info("take %s/%s#%d recorded", slug, segment_id, seq)
            return row["record_url"]
        if row.get("status") == "failed":
            raise RuntimeError(f"take {take_id} failed: {row.get('detail')}")
    raise RuntimeError(f"take {take_id} never reported within {TAKE_TIMEOUT_SEC}s")


def _trim(part: Path) -> Path:
    """Strip the dead air off a take.

    The scenario records for as long as the paragraph *should* take to say,
    because the agent's ResponseDone fires before it has finished speaking.
    When Mira finishes early the rest of that window is silence, and stitching
    the takes raw left four to ten second holes between paragraphs (Sept 12
    2026). Trim both ends and shorten anything long in the middle, so the
    breath between paragraphs is the one this module adds, not an artefact of
    how long the recorder happened to run.
    """
    out = part.with_name(part.stem + "_trim.wav")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(part), "-af",
         f"silenceremove=start_periods=1:start_threshold={SILENCE_DB}dB:"
         f"start_silence={KEEP_SILENCE_SEC}:detection=rms,"
         f"silenceremove=stop_periods=-1:stop_duration={KEEP_SILENCE_SEC}:"
         f"stop_threshold={SILENCE_DB}dB:detection=rms",
         "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(out)],
        check=True)
    return out


def _duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        return 0.0


def _take_shortfall(part: Path, text: str) -> float:
    """How complete a take is against its script, as a ratio (1.0 = full).

    Returns 1.0 when the script is too short to judge by pace.
    """
    words = spoken_words(text)
    if words < MIN_CHECKABLE_WORDS:
        return 1.0
    return _duration(part) / max(words / WORDS_PER_SEC, 0.001)


def _check_not_truncated(part: Path, text: str) -> None:
    """A take that is far shorter than its script was cut off mid-sentence.

    Sept 11 2026: ResponseDone fires while Mira is still speaking, so every
    take came back after roughly its first sentence and the episode shipped a
    mangled introduction. Shipping a silently truncated read is worse than
    failing, so this fails.
    """
    words = spoken_words(text)
    actual = _duration(part)
    # A short line is said at whatever pace it wants: "That is where we will
    # leave it" is seven words in 1.7 seconds, which tripped this check on its
    # first real outing (Sept 12 2026). Below MIN_CHECKABLE_WORDS the estimate
    # means nothing, so all such a take has to prove is that it is not empty.
    if words < MIN_CHECKABLE_WORDS:
        if actual < MIN_TAKE_SEC:
            raise RuntimeError(
                f"take is empty: {actual:.1f}s of audio for {text[:60]!r}")
        return
    expected = words / WORDS_PER_SEC
    if actual < expected * SHORT_TAKE_RATIO:
        raise RuntimeError(
            f"take was cut off: {actual:.1f}s of audio for {words} words "
            f"(expected about {expected:.0f}s) — {text[:60]!r}")


# Episode narration sits beside a conversation mastered to -16 LUFS. A clip
# the ROOM plays sits beside Mira live, which Viktor Popovic's run measured at
# -22.9; the Nerra Voices consent notice first came out at -16.4, so a guest
# would have heard a loud notice and then Mira nearly 7 dB quieter. A spec
# names its own target with "loudness" when it is not for an episode.
EPISODE_LOUDNESS = -16.0


def _breath(out: Path, source_wav: Path | None) -> Path:
    """The breath between two paragraph takes: :data:`BREATH_SEC` of Mira's
    own floor, the quietest 120 ms at the end of the take before it, looped
    (``engine.story_breaks.write_room_tone_pad``); digital silence when no
    window can be found. Nov 3 2026: it was ``anullsrc``, so her narration
    dropped to exact zero between every pair of paragraphs."""
    how = write_room_tone_pad(out, BREATH_SEC, source_wav, at_end=True)
    if how != "room_tone":
        logger.info("breath %s: digital silence (no room tone found)", out.name)
    return out


def _stitch_cmd(inputs: List[Path], out_mp3: Path, loudness: float) -> List[str]:
    """The one lossy encode of a narration segment: takes and breaths
    joined, mastered, written at the network's master setting
    (``engine.audio.JOIN_MP3_ENCODE_ARGS``, VBR ``-q:a 0``, never a CBR
    cap). Nov 3 2026: this carried ``-b:a 128k``."""
    args: List[str] = []
    filt: List[str] = []
    for i, path in enumerate(inputs):
        args += ["-i", str(path)]
        filt.append(f"[{i}:a]")
    return ["ffmpeg", "-y", "-v", "error", *args, "-filter_complex",
            "".join(filt) + f"concat=n={len(inputs)}:v=0:a=1,"
            f"highpass=f=60,dynaudnorm=f=250:g=15,loudnorm=I={loudness}:TP=-1.5:LRA=11[out]",
            "-map", "[out]", "-ac", "1", "-ar", "48000",
            *JOIN_MP3_ENCODE_ARGS, str(out_mp3)]


def _stitch(parts: List[Path], out_mp3: Path,
            loudness: float = EPISODE_LOUDNESS) -> Path:
    """Concatenate the paragraph takes with a short breath between them."""
    work = out_mp3.parent
    inputs: List[Path] = []
    for i, part in enumerate(parts):
        if i:
            inputs.append(_breath(work / f"breath_{i:03d}.wav", parts[i - 1]))
        inputs.append(part)
    subprocess.run(_stitch_cmd(inputs, out_mp3, loudness), check=True)
    return out_mp3


def _stored_spec(slug: str, column: str):
    """An auto cut's narration and EDL are written to the runner's checkout
    and never committed, so they exist nowhere a later workflow run can see
    them. Sept 15 2026: the chained job stopped after cutting Dan Perra's
    episode and neither pickup workflow could take over, because the files
    it needed had gone with the runner. episode_edits holds the same JSON.
    """
    try:
        rows = sb_select("episode_edits", f"slug=eq.{slug}&select={column}")
    except Exception:  # noqa: BLE001
        logger.exception("could not read episode_edits for %s", slug)
        return None
    spec = rows[0].get(column) if rows else None
    if spec:
        logger.info("%s not on disk — using the stored %s for %s",
                    column, column, slug)
    return spec or None


def narrate(slug: str) -> Dict[str, str]:
    spec_path = NARRATION_DIR / f"{slug}.json"
    spec = (json.loads(spec_path.read_text(encoding="utf-8"))
            if spec_path.exists() else _stored_spec(slug, "narration"))
    if not spec:
        raise SystemExit(
            f"no narration spec at {spec_path} and none stored for {slug!r}")
    show = get_show(spec.get("show"))
    segments = spec.get("segments") or []
    if not segments:
        raise SystemExit("spec has no segments")
    voice = str(spec.get("voice") or os.environ.get("MIRA_VOICE_PRESET")
                or "ara").strip().lower()
    loudness = float(spec.get("loudness") or EPISODE_LOUDNESS)

    if os.environ.get("NARRATION_ENGINE", "agent").lower() == "tts":
        logger.warning("NARRATION_ENGINE=tts — this will NOT match the "
                       "interview voice; use it only if the agent is down")
        words = lexicon(spec)
        spec = {**spec, "segments": [
            {**seg, "text": spoken(seg.get("text") or "", words)}
            for seg in segments]}
        return _narrate_with_tts(spec, show, slug, voice)

    words = lexicon(spec)
    # NARRATION_SEGMENTS=intro,outro re-voices only those segments (Oct 24
    # 2026: one mispronounced name should not mean re-reading the lead too).
    only = {s.strip() for s in os.environ.get("NARRATION_SEGMENTS", "").split(",")
            if s.strip()}
    out: Dict[str, str] = {}
    # Nov 3 2026: every take is a Voice Agent session; its minutes land on the
    # room's credit file (costs.add_narration_usage) when the run is known.
    take_minutes = 0.0
    takes = 0
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for seg in segments:
            seg_id = seg["id"]
            if only and seg_id not in only:
                continue
            text = spoken((seg.get("text") or "").strip(), words)
            if not text:
                logger.warning("segment %s is empty — skipped", seg_id)
                continue
            parts: List[Path] = []
            for seq, para in enumerate(paragraphs(text)):
                # Sept 21 2026, Meridan Zerner. A take came back missing its
                # last sentence — "He is not in this room, and nor is anyone
                # else" — and the episode shipped "Patrick Novak created the
                # Nerra Network and created what he does is listen to every
                # episode". It was 87% of its expected length, so the
                # cut-off check passed it. A dropout is stochastic, so the
                # cheap fix is to say it again: retake anything under
                # RETAKE_RATIO and keep the longest read.
                best: Path | None = None
                best_ratio = 0.0
                for attempt in range(RETAKES + 1):
                    # Sept 23 2026, nerra_voices_system. The first take read
                    # all 34 words cleanly at 0.84 of the expected length, one
                    # hundredth under the retake line; the retake then lost its
                    # socket to xAI (1006) and the exception threw the good
                    # take away with it, failing the run. A retake is a second
                    # chance, not a second requirement: if one fails and there
                    # is already a take in hand, keep it and move on. Only a
                    # paragraph with no usable take at all fails the run.
                    try:
                        url = _record_take(slug, seg_id, seq, para, voice)
                    except RuntimeError as err:
                        if best is None and attempt < RETAKES:
                            logger.warning("take %s/%s#%d failed (%s) — trying "
                                           "again", slug, seg_id, seq, err)
                            continue
                        if best is None:
                            raise
                        logger.warning("retake %s/%s#%d failed (%s) — keeping "
                                       "the take already recorded at %.0f%%",
                                       slug, seg_id, seq, err, best_ratio * 100)
                        break
                    part = work / f"{seg_id}_{seq:03d}_{attempt}.mp3"
                    part.write_bytes(requests.get(url, timeout=180).content)
                    takes += 1
                    take_minutes += _duration(part) / 60.0
                    # Measured AFTER trimming: trailing silence would
                    # otherwise make a cut-off read look like a complete one.
                    trimmed = _trim(part)
                    ratio = _take_shortfall(trimmed, para)
                    if ratio > best_ratio:
                        best, best_ratio = trimmed, ratio
                    if ratio >= RETAKE_RATIO:
                        break
                    logger.warning(
                        "take %s/%s#%d came back at %.0f%% of its script "
                        "(attempt %d of %d) — saying it again: %.60s",
                        slug, seg_id, seq, ratio * 100, attempt + 1,
                        RETAKES + 1, para)
                assert best is not None
                _check_not_truncated(best, para)
                parts.append(best)
            if not parts:
                continue
            mp3 = _stitch(parts, work / f"{seg_id}.mp3", loudness)
            out[seg_id] = r2_upload(mp3, show.r2_key("narration", slug, f"{seg_id}.mp3"))
            logger.info("narration %s -> %s (%d takes)", seg_id, out[seg_id], len(parts))
    record_narration_usage(show, minutes=take_minutes, sessions=takes)
    return out


def record_narration_usage(show, *, minutes: float = 0.0, sessions: int = 0,
                           tts_chars: int = 0) -> None:
    """Nov 3 2026: the narration's spend onto the room's credit file. The
    run is INTERVIEW_RUN_ID (the post-interview workflow sets it on this
    step); without it nothing is recorded, and nothing ever fails here."""
    try:
        import costs
        costs.add_narration_usage(show, os.environ.get("INTERVIEW_RUN_ID", "").strip(),
                                  minutes=minutes, sessions=sessions, tts_chars=tts_chars)
    except Exception:  # noqa: BLE001
        logger.exception("narration usage not recorded (non-fatal)")


def _narrate_with_tts(spec: dict, show, slug: str, voice: str) -> Dict[str, str]:
    from audio.generate_narration import synthesize_segments

    os.environ["MIRA_VOICE_PRESET"] = voice
    out: Dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for seg_id, mp3 in synthesize_segments(spec["segments"], Path(tmp)).items():
            out[seg_id] = r2_upload(mp3, show.r2_key("narration", slug, f"{seg_id}.mp3"))
    # The fallback path is Grok TTS, priced per character.
    record_narration_usage(show, tts_chars=sum(
        len(str(seg.get("text") or "")) for seg in spec["segments"]))
    return out


if __name__ == "__main__":
    slug = os.environ.get("NARRATION_SLUG") or (sys.argv[1] if len(sys.argv) > 1 else "")
    if not slug:
        raise SystemExit("NARRATION_SLUG (or argv[1]) required")
    for seg_id, url in narrate(slug).items():
        print(f"{seg_id}\t{url}")
