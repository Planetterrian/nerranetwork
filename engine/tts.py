"""TTS helpers for the podcast generation pipeline.

Supports two providers, selected per-show via ``tts.provider``:

  - **elevenlabs** (default for English shows) — `eleven_flash_v2_5` via the
    streaming endpoint. Stability / similarity_boost / style settings.
  - **grok** (Russian shows since May 2026) — xAI's `/v1/tts` endpoint at
    ~36× lower per-character cost than ElevenLabs Flash. Reuses the
    `GROK_API_KEY` / `XAI_API_KEY` env var already used for LLM calls.

Public API:
  - synthesize(): top-level entry point — text in, audio file out, picks
    the provider on the *provider* kwarg
  - validate_elevenlabs_auth(): fail-fast API key check (ElevenLabs only)
  - chunk_text(): sentence-aware text splitting for the configurable chunk limit
  - speak_chunk(): single-chunk ElevenLabs TTS with retry
  - speak(): full ElevenLabs TTS with automatic chunking + ffmpeg concatenation
  - synthesize_sections(): section-aware synthesis (per-section files)
"""

import logging
import re
import subprocess
from pathlib import Path
from typing import List

import requests
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger(__name__)

ELEVENLABS_API_BASE = "https://api.elevenlabs.io/v1"
GROK_TTS_ENDPOINT = "https://api.x.ai/v1/tts"
# Grok caps per-request text at 15,000 chars; we use 14,000 as the chunk
# ceiling to leave a small headroom for any trailing punctuation we add.
GROK_MAX_CHARS_PER_REQUEST = 14000
# Per-request timeout for Grok TTS (in seconds). Bumped from 120 to 300
# in May 2026 after Tesla Ep459 hit a real Grok-side slow response that
# burned through all 3 tenacity retries at the old 120s wall and killed
# a ~20-minute pipeline run. 300s gives enough headroom for a custom
# voice + ~14k-char chunk under load; normal calls finish in 30-60s and
# don't notice the higher cap.
GROK_TTS_TIMEOUT_SECONDS = 300
# July 2026: Grok occasionally closes the streamed TTS connection mid-
# body (RemoteDisconnected / ConnectionError) after several minutes of
# synthesis. Three quick retries were not enough — FF Ep128 burned ~13
# minutes across 3 attempts and still failed. Five attempts with a longer
# backoff give the endpoint time to recover without blowing the pipeline
# timeout (each successful call is typically 1–4 min).
GROK_TTS_RETRY_ATTEMPTS = 5
GROK_TTS_RETRY_WAIT_MIN = 5
GROK_TTS_RETRY_WAIT_MAX = 90


def _ffmpeg_escape(path: Path) -> str:
    """Escape a path for use inside an ffmpeg concat list file."""
    return str(path.absolute()).replace("'", "'\\''")


def get_cloned_voice_id(env_var: str = "GROK_CLONED_VOICE_ID") -> str:
    """Return the operator's cloned Grok voice ID from the environment.

    Used by the multilingual audio stage (June 2026). The cloned voice ID
    is NEVER hardcoded or committed — it's pasted into ``.env`` and read at
    runtime. The same voice carries across all target languages (Grok keeps
    one voice identity per language), so the host sounds like the operator
    in every language. Raises ``RuntimeError`` if the env var is unset so a
    misconfigured run fails loud instead of silently using the wrong voice.
    """
    import os
    voice = (os.getenv(env_var) or "").strip()
    if not voice:
        raise RuntimeError(
            f"Missing cloned voice ID: set {env_var} in .env "
            "(the multilingual TTS stage will not run without it)."
        )
    return voice


# ---------------------------------------------------------------------------
# Pronunciation map + TTS text preparation
# ---------------------------------------------------------------------------

_PRONUNCIATION_MAP_PATH = Path(__file__).resolve().parent.parent / "shows" / "pronunciation_map.yaml"
_PRONUNCIATION_CACHE: dict = {}


def _load_pronunciation_map() -> dict:
    """Load the pronunciation overrides from shows/pronunciation_map.yaml.

    Cached after first load. Returns an empty dict if the file is missing
    or malformed — an empty map is the expected default.
    """
    if _PRONUNCIATION_CACHE:
        return _PRONUNCIATION_CACHE
    try:
        import yaml
        if _PRONUNCIATION_MAP_PATH.exists():
            data = yaml.safe_load(_PRONUNCIATION_MAP_PATH.read_text(encoding="utf-8")) or {}
            corrections = data.get("corrections") or {}
            if isinstance(corrections, dict):
                _PRONUNCIATION_CACHE.update(corrections)
    except Exception as exc:
        logger.warning("Could not load pronunciation map: %s", exc)
    return _PRONUNCIATION_CACHE


def prepare_text_for_tts(text: str) -> str:
    """Normalize text for optimal TTS pronunciation.

    Applied ONLY to the text sent to the TTS engine — the digest, blog,
    transcript, and social posts continue to use the standard written form.

    Current steps:
      1. Strip any residual production metadata that slipped past the
         generator sanitizer (double safety net with P0-1 in generator.py).
      2. Apply whole-word case-insensitive substitutions from
         shows/pronunciation_map.yaml.  The map is empty by default and
         only populated when a mispronunciation is confirmed on the
         production voice and model.
    """
    if not text:
        return text

    # Safety net: strip any residual production-notes blocks or word-count
    # metadata lines. This mirrors _strip_metadata_from_script in generator.py
    # but operates on the TTS input copy, so even late-stage leaks never
    # reach ElevenLabs.
    text = re.sub(
        r"\[PRODUCTION NOTES[^\]]*\][\s\S]*?\[END PRODUCTION NOTES\]",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"(?im)^\s*\(?\s*(word\s*count|total\s*words|character\s*count)\s*[:：].*$",
        "",
        text,
    )

    text = _speech_safe_urls(text)

    corrections = _load_pronunciation_map()
    for written, spoken in corrections.items():
        if not written or not spoken:
            continue
        pattern = r"\b" + re.escape(str(written)) + r"\b"
        text = re.sub(pattern, str(spoken), text, flags=re.IGNORECASE)

    return text.strip()


# A domain-like token followed by a path: "nerranetwork.com/start-here",
# "example.org/a/b". Captures the host and the path separately so only the
# PATH is rewritten.
# A dot inside the path must be followed by more path characters, so a
# SENTENCE-ending period is never swallowed — the voice needs that period
# to close the sentence, and an earlier version of this pattern ate it.
_URL_IN_SPEECH = re.compile(
    r"\b((?:[a-z0-9-]+\.)+(?:com|org|net|io|ai|co|dev|gov|edu))"
    r"/([A-Za-z0-9\-_/]+(?:\.[A-Za-z0-9\-_/]+)*)",
    re.IGNORECASE,
)


# Set by ``_speak_with_grok`` when the chunk-boundary guard drops the
# speech wrap, drained once per episode by run_show. Module-level for the
# same reason ``digests.xai_grok`` accumulates search usage this way: the
# synthesis layer has no tracker reference to write through.
_WRAP_DROPPED: dict = {}


def drain_wrap_drop() -> dict:
    """Return and clear the speech-wrap drop record for this process."""
    global _WRAP_DROPPED
    out, _WRAP_DROPPED = _WRAP_DROPPED, {}
    return out


def _speech_safe_urls(text: str) -> str:
    """Make URL paths readable aloud without touching ordinary prose.

    Grok TTS speaks the hyphen in a URL path as the WORD "hyphen": the
    network cross-promo's "nerranetwork.com/start-here" shipped as
    "slash start hyphen here", and "/age-of-ai-apply" as "of hyphen AI
    apply". Measured across 1,191 episodes that had both a TTS input and
    a Whisper transcript of the audio that shipped: 95 spoken "hyphen"s
    across 67 episodes, 36 of them from these promo URLs.

    The scope is deliberately narrow. Those same 1,191 episodes fed the
    voice 28,955 hyphenated compounds and only 0.33% leaked, so hyphens
    are overwhelmingly handled correctly and a blanket strip would
    rewrite ~29,000 tokens to fix ~95. Only the PATH of a domain-like
    token is touched: hyphens and slashes become spaces, and the file
    extension is dropped. The host keeps its dots, so "nerranetwork.com"
    still reads as the brand.

    Prose is untouched because a bare hyphenated word has no preceding
    domain to match, and a hyphenated word inside a sentence that merely
    follows a URL is outside the matched span.
    """
    if not text or "/" not in text:
        return text

    def _spoken(match: re.Match) -> str:
        host, path = match.group(1), match.group(2)
        path = re.sub(r"\.(?:html?|php|aspx?)$", "", path, flags=re.IGNORECASE)
        # Slashes and hyphens both become pauses in speech, not words.
        path = re.sub(r"[/\-_.]+", " ", path).strip()
        return f"{host} {path}".rstrip()

    return _URL_IN_SPEECH.sub(_spoken, text)


def validate_elevenlabs_auth(api_key: str) -> None:
    """Fail fast with a clear message when the ElevenLabs key is rejected."""
    resp = requests.get(
        f"{ELEVENLABS_API_BASE}/user",
        headers={"xi-api-key": api_key},
        timeout=10,
    )
    if resp.status_code == 401:
        raise RuntimeError(
            "ElevenLabs rejected the API key (401). "
            "Update ELEVENLABS_API_KEY in .env/GitHub secrets."
        )
    resp.raise_for_status()


def chunk_text(text: str, max_chars: int = 5000) -> List[str]:
    """Split text into chunks for ElevenLabs API.

    Split priority (best → worst for natural audio):
      0. Paragraph boundaries (\\n\\n) — least audible prosody reset
      1. Sentence boundaries (., !, ?) — cleanest within-paragraph break
      2. Clause boundaries (semicolons, colons, em dashes) — natural pause
      3. Conjunctions after commas (", and", ", but", ", so") — clause-level
      4. Any comma — last resort within-sentence split
      5. Last space in the trailing 30% of the chunk
    """
    if len(text) <= max_chars:
        return [text]

    chunks: List[str] = []
    remaining = text.strip()

    while len(remaining) > max_chars:
        chunk_candidate = remaining[:max_chars]

        best_split = -1

        # 0. Prefer the rightmost paragraph boundary (double newline).
        #    Paragraph breaks are natural pause points where a prosody
        #    reset between TTS chunks is least audible.  Only use if the
        #    split point is in the back 40% of the chunk to avoid very
        #    uneven chunks.
        min_para_pos = int(max_chars * 0.6)
        para_idx = chunk_candidate.rfind("\n\n", min_para_pos)
        if para_idx != -1:
            best_split = para_idx + 2  # include the double newline in chunk 1

        # 1. Fallback: rightmost sentence ending
        if best_split == -1:
            sentence_endings: List[int] = []
            for i, char in enumerate(chunk_candidate):
                if char in ".!?":
                    # Avoid splitting on abbreviations (e.g., "U.S.") or decimals
                    # by requiring whitespace or end-of-text after the punctuation
                    # Dec 8 2026: judged on the REAL next character. The
                    # window's end is not the text's end ("revenue was 3."
                    # | "5 billion" split a number when the cut fell there).
                    nxt = remaining[i + 1] if i + 1 < len(remaining) else ""
                    if nxt == "" or nxt in " \n\t":
                        sentence_endings.append(i + 1)

            if sentence_endings:
                best_split = sentence_endings[-1]

        # 2. Fallback: clause boundaries (semicolons, colons, em dashes)
        if best_split == -1:
            clause_splits: List[int] = []
            for i, char in enumerate(chunk_candidate):
                if char in ";:" or (char == '—'):
                    clause_splits.append(i + 1)
            if clause_splits:
                best_split = clause_splits[-1]

        # 3. Fallback: conjunction after comma (", and", ", but", ", so", ", or")
        if best_split == -1:
            import re
            conj_pattern = re.compile(r",\s+(?:and|but|so|or|yet|because|while|although)\s", re.IGNORECASE)
            conj_matches = list(conj_pattern.finditer(chunk_candidate))
            if conj_matches:
                # Split after the comma, before the conjunction
                best_split = conj_matches[-1].start() + 1

        # 4. Fallback: any comma (keep last one found)
        if best_split == -1:
            for i, char in enumerate(chunk_candidate):
                if char == ",":
                    best_split = i + 1

        # 5. Fallback: last space in the trailing 30%
        if best_split == -1:
            search_start = int(max_chars * 0.7)
            for i in range(len(chunk_candidate) - 1, search_start - 1, -1):
                if chunk_candidate[i] == " ":
                    best_split = i + 1
                    break

        # Absolute last resort
        if best_split == -1:
            for i in range(max_chars - 1, max(max_chars - 50, 0), -1):
                if i < len(chunk_candidate) and chunk_candidate[i] == " ":
                    best_split = i + 1
                    break

        if best_split == -1 or best_split == 0:
            best_split = max_chars

        chunk_text_str = remaining[:best_split].strip()
        if chunk_text_str:
            chunks.append(chunk_text_str)
        remaining = remaining[best_split:].strip()

    if remaining:
        chunks.append(remaining)

    if len(chunks) > 1:
        logger.info(
            "Split text into %d chunks: %s characters",
            len(chunks),
            [len(c) for c in chunks],
        )

    return chunks


def _sanitize_for_elevenlabs(text: str) -> str:
    """Last-resort sanitization before sending text to ElevenLabs.

    Removes characters and patterns known to cause 400 errors:
    - URLs (shouldn't be here after pronunciation processing, but defense-in-depth)
    - Control characters (except newlines)
    - Zero-width unicode characters
    - Excessive whitespace
    """
    # Decode HTML entities (e.g. &amp; → &, &nbsp; → space)
    import html as _html
    text = _html.unescape(text)
    # Strip any surviving URLs
    text = re.sub(r"https?://\S+", "", text)
    # Strip residual markdown formatting characters
    text = re.sub(r"[*_~`#]+", "", text)
    # Truncate extremely long unbroken tokens (100+ chars) that can confuse TTS
    text = re.sub(r"\S{100,}", lambda m: m.group(0)[:80], text)
    # Strip zero-width characters (joiners, non-joiners, BOM, etc.)
    text = re.sub(r"[\u200b-\u200f\u2028-\u202f\ufeff\u00ad]+", "", text)
    # Strip control characters except newline and tab
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    # Collapse excessive whitespace
    text = re.sub(r"[ \t]{3,}", "  ", text)
    text = re.sub(r"\n{4,}", "\n\n\n", text)
    return text.strip()


class ElevenLabsClientError(Exception):
    """Non-retryable ElevenLabs API error (4xx).

    Raised for client errors (400, 403, 422 etc.) that will not resolve on
    retry.  Carries the status code and response body for diagnostics.
    """

    def __init__(self, message: str, status_code: int, body: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class _ElevenLabsServerError(requests.HTTPError):
    """Retryable ElevenLabs server error (5xx / 429).

    Wraps HTTPError so the retry decorator can distinguish server errors
    (which should be retried) from client errors (which should not).
    """


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=retry_if_exception_type((requests.ConnectionError, requests.Timeout, _ElevenLabsServerError)),
)
def speak_chunk(
    text: str,
    voice_id: str,
    out_path: Path,
    *,
    api_key: str,
    model_id: str = "eleven_flash_v2_5",
    stability: float = 0.5,
    similarity_boost: float = 0.75,
    style: float = 0.0,
    use_speaker_boost: bool = True,
    language_code: str = "",
    speed: float = 1.0,
    apply_text_normalization: str = "on",
    timeout: int = 120,
    previous_text: str = "",
    next_text: str = "",
) -> None:
    """Generate audio for a single text chunk via the ElevenLabs streaming API.

    Always uses the ``/stream`` endpoint so audio is written to disk in
    chunks rather than buffered entirely in memory.

    Parameters *previous_text* and *next_text* provide surrounding context
    so ElevenLabs can maintain natural prosody across chunk boundaries
    (the text is not spoken, only used for conditioning).

    Only retries on transient errors (connection failures, timeouts).
    Client errors (4xx) fail immediately with diagnostic info.
    """
    # Defense-in-depth: sanitize text before sending to ElevenLabs
    text = _sanitize_for_elevenlabs(text)
    if not text:
        raise ValueError(
            "speak_chunk: text is empty after sanitization — refusing to "
            "produce a silent chunk that would degrade audio quality"
        )

    url = "/".join([ELEVENLABS_API_BASE, "text-to-speech", voice_id, "stream"])

    headers = {
        "xi-api-key": api_key,
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
    }
    payload = {
        "text": text,
        "model_id": model_id,
        "voice_settings": {
            "stability": stability,
            "similarity_boost": similarity_boost,
            "style": style,
            "use_speaker_boost": use_speaker_boost,
            "speed": speed,
        },
        "apply_text_normalization": apply_text_normalization,
    }
    # ElevenLabs uses language_code for optimal pronunciation in
    # non-English content (ISO 639-1, e.g. "ru", "es").
    if language_code:
        payload["language_code"] = language_code
    # ElevenLabs uses previous/next_text to condition prosody at chunk
    # boundaries, reducing audible transitions between chunks.
    if previous_text:
        payload["previous_text"] = _sanitize_for_elevenlabs(previous_text)
    if next_text:
        payload["next_text"] = _sanitize_for_elevenlabs(next_text)

    with requests.post(url, json=payload, headers=headers, stream=True, timeout=timeout) as r:
        if r.status_code == 401:
            raise ElevenLabsClientError(
                "ElevenLabs returned 401 Unauthorized. "
                "Verify ELEVENLABS_API_KEY and that the voice ID is accessible.",
                status_code=401,
            )
        if 400 <= r.status_code < 500 and r.status_code != 429:
            body = r.text[:500]
            logger.error(
                "ElevenLabs returned %d for chunk (%d chars): %s",
                r.status_code, len(text), body,
            )
            raise ElevenLabsClientError(
                f"ElevenLabs returned {r.status_code}: {body}",
                status_code=r.status_code,
                body=body,
            )
        if r.status_code == 429 or r.status_code >= 500:
            body = r.text[:500]
            logger.warning(
                "ElevenLabs returned %d (retryable) for chunk (%d chars): %s",
                r.status_code, len(text), body,
            )
            raise _ElevenLabsServerError(
                f"ElevenLabs returned {r.status_code}: {body}",
                response=r,
            )
        r.raise_for_status()
        with open(out_path, "wb") as f:
            for data in r.iter_content(chunk_size=8192):
                f.write(data)


# Fallback model chain: if the primary model returns a 4xx, try these
# alternatives in order.  Only triggered on ElevenLabsClientError (not on
# server errors, which are retried in-place by speak_chunk).
_MODEL_FALLBACKS = {
    "eleven_flash_v2_5": "eleven_multilingual_v2",
    "eleven_v3": "eleven_flash_v2_5",
    "eleven_turbo_v2_5": "eleven_multilingual_v2",
}


def speak(
    text: str,
    voice_id: str,
    filename: str,
    *,
    api_key: str,
    max_chars: int = 10000,
    model_id: str = "eleven_flash_v2_5",
    stability: float = 0.5,
    similarity_boost: float = 0.75,
    style: float = 0.0,
    use_speaker_boost: bool = True,
    language_code: str = "",
    speed: float = 1.0,
    apply_text_normalization: str = "on",
    timeout: int = GROK_TTS_TIMEOUT_SECONDS,
    append_exclamation: bool = False,
) -> None:
    """Generate audio with automatic chunking and ffmpeg concatenation.

    For texts within *max_chars*, a single API call is made.  Longer texts
    are split at sentence boundaries, synthesised as separate chunks, and
    concatenated with ``ffmpeg -f concat``.  Always uses the ElevenLabs
    streaming endpoint.

    If the primary model returns a 4xx error, automatically falls back to
    an older model (see ``_MODEL_FALLBACKS``).
    """
    tts_kwargs = dict(
        api_key=api_key,
        model_id=model_id,
        stability=stability,
        similarity_boost=similarity_boost,
        style=style,
        use_speaker_boost=use_speaker_boost,
        language_code=language_code,
        speed=speed,
        apply_text_normalization=apply_text_normalization,
        timeout=timeout,
    )

    text = prepare_text_for_tts(text)
    chunks = chunk_text(text, max_chars=max_chars)

    try:
        _speak_with_model(chunks, voice_id, filename, tts_kwargs, append_exclamation)
        return
    except ElevenLabsClientError as exc:
        fallback = _MODEL_FALLBACKS.get(model_id)
        if not fallback:
            raise
        logger.warning(
            "ElevenLabs %s returned %d — falling back to %s",
            model_id, exc.status_code, fallback,
        )
        tts_kwargs["model_id"] = fallback
        _speak_with_model(chunks, voice_id, filename, tts_kwargs, append_exclamation)


def _speak_with_model(
    chunks: List[str],
    voice_id: str,
    filename: str,
    tts_kwargs: dict,
    append_exclamation: bool,
) -> None:
    """Internal: synthesize chunks with the model specified in tts_kwargs."""
    if len(chunks) == 1:
        text = chunks[0]
        out_text = text + "!" if append_exclamation else text
        speak_chunk(out_text, voice_id, Path(filename), **tts_kwargs)
        logger.info("ElevenLabs TTS: Generated single chunk (%d chars)", len(text))
        return

    logger.info(
        "ElevenLabs TTS: Splitting into %d chunks for seamless generation",
        len(chunks),
    )
    chunk_files: List[Path] = []
    # Use a unique temp directory per synthesis run to avoid chunk filename
    # collisions when multiple shows run in parallel on the same machine.
    import tempfile as _tmpmod
    tmp_dir = Path(_tmpmod.mkdtemp(prefix="tts_", dir=str(Path(filename).parent)))

    # Context window for previous_text / next_text conditioning.
    # ElevenLabs recommends ~1000 chars of context for prosody continuity.
    _CONTEXT_CHARS = 1000

    wav_files: List[Path] = []
    try:
        for i, chunk_text_str in enumerate(chunks):
            chunk_file = tmp_dir / f"tts_chunk_{i:03d}.mp3"
            if append_exclamation:
                if i < len(chunks) - 1:
                    chunk_text_str = chunk_text_str.rstrip(".!?") + "."
                else:
                    chunk_text_str = chunk_text_str + "!"

            # Provide surrounding text so ElevenLabs maintains prosody
            prev_ctx = chunks[i - 1][-_CONTEXT_CHARS:] if i > 0 else ""
            next_ctx = chunks[i + 1][:_CONTEXT_CHARS] if i < len(chunks) - 1 else ""

            speak_chunk(
                chunk_text_str, voice_id, chunk_file,
                **tts_kwargs,
                previous_text=prev_ctx,
                next_text=next_ctx,
            )
            chunk_files.append(chunk_file)
            logger.info(
                "Generated chunk %d/%d (%d chars)",
                i + 1, len(chunks), len(chunk_text_str),
            )

        # Decode each MP3 chunk to WAV for lossless concatenation.
        # This avoids quality loss from re-encoding MP3→MP3 at boundaries.
        for cf in chunk_files:
            wav_file = cf.with_suffix(".wav")
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(cf), "-ar", "44100", "-ac", "1", str(wav_file)],
                check=True, capture_output=True, timeout=120,
            )
            wav_files.append(wav_file)

        # Concatenate WAV files with a very short crossfade to eliminate
        # boundary artifacts without overlapping speech.  0.05s (50ms) is
        # enough to avoid pops/clicks at chunk joins while staying well
        # within the natural silence between sentences.
        _XFADE_SECS = "0.05"
        if len(wav_files) == 2:
            merged_wav = tmp_dir / "tts_merged.wav"
            subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-i", str(wav_files[0]), "-i", str(wav_files[1]),
                    "-filter_complex", f"acrossfade=d={_XFADE_SECS}:c1=tri:c2=tri",
                    str(merged_wav),
                ],
                check=True, capture_output=True, timeout=300,
            )
        else:
            # Chain crossfades for 3+ chunks
            merged_wav = wav_files[0]
            for idx in range(1, len(wav_files)):
                step_out = tmp_dir / f"tts_xfade_{idx:03d}.wav"
                subprocess.run(
                    [
                        "ffmpeg", "-y",
                        "-i", str(merged_wav), "-i", str(wav_files[idx]),
                        "-filter_complex", f"acrossfade=d={_XFADE_SECS}:c1=tri:c2=tri",
                        str(step_out),
                    ],
                    check=True, capture_output=True, timeout=300,
                )
                merged_wav = step_out

        # Single final MP3 encode from lossless WAV
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-i", str(merged_wav),
                "-c:a", "libmp3lame", "-q:a", "2",
                str(filename),
            ],
            check=True, capture_output=True, timeout=300,
        )
        logger.info("ElevenLabs TTS: Concatenated %d chunks via WAV intermediates (single MP3 encode)", len(chunks))

    finally:
        for cf in chunk_files + wav_files:
            try:
                if cf.exists():
                    cf.unlink()
            except Exception:
                pass
        # Clean up any intermediate crossfade/merged files
        for tmp_file in tmp_dir.glob("tts_xfade_*.wav"):
            try:
                tmp_file.unlink()
            except Exception:
                pass
        for tmp_file in tmp_dir.glob("tts_merged.wav"):
            try:
                tmp_file.unlink()
            except Exception:
                pass
        # Remove the per-run temp directory (created above to isolate
        # parallel synthesis runs from each other).
        try:
            if tmp_dir.exists() and tmp_dir != Path(filename).parent:
                tmp_dir.rmdir()  # only removes if empty
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Grok TTS (xAI /v1/tts)
# ---------------------------------------------------------------------------

class GrokTTSClientError(Exception):
    """Non-retryable Grok TTS API error (4xx)."""

    def __init__(self, message: str, status_code: int, body: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class _GrokTTSServerError(requests.HTTPError):
    """Retryable Grok TTS server error (5xx / 429)."""


def _unlink_partial_tts_output(out_path: Path) -> None:
    """Remove a partial TTS file left by a failed streamed write.

    ``grok_speak_chunk`` streams bytes into *out_path*; a mid-body
    ``ConnectionError`` leaves a truncated WAV that must not be reused
    on the next attempt.
    """
    try:
        if out_path.exists():
            out_path.unlink()
            logger.info("Removed partial TTS output before retry: %s", out_path.name)
    except OSError as exc:
        logger.warning("Could not remove partial TTS output %s: %s", out_path, exc)


def _before_sleep_grok_tts(retry_state) -> None:
    """Log the retry and scrub any partial output file from the failed call."""
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    sleep_for = (
        retry_state.next_action.sleep if retry_state.next_action else 0.0
    )
    logger.warning(
        "Grok TTS attempt %s/%s failed (%s: %s) — retrying in %.1fs ...",
        retry_state.attempt_number,
        GROK_TTS_RETRY_ATTEMPTS,
        type(exc).__name__ if exc else "?",
        exc,
        sleep_for,
    )
    out = None
    if retry_state.kwargs:
        out = retry_state.kwargs.get("out_path")
    if out is None and retry_state.args and len(retry_state.args) >= 3:
        out = retry_state.args[2]
    if out is not None:
        _unlink_partial_tts_output(Path(out))


@retry(
    stop=stop_after_attempt(GROK_TTS_RETRY_ATTEMPTS),
    wait=wait_exponential(
        multiplier=2, min=GROK_TTS_RETRY_WAIT_MIN, max=GROK_TTS_RETRY_WAIT_MAX,
    ),
    retry=retry_if_exception_type(
        (
            requests.ConnectionError,
            requests.Timeout,
            requests.exceptions.ChunkedEncodingError,
            _GrokTTSServerError,
        ),
    ),
    before_sleep=_before_sleep_grok_tts,
    reraise=True,
)
def grok_speak_chunk(
    text: str,
    voice_id: str,
    out_path: Path,
    *,
    api_key: str,
    language_code: str = "auto",
    timeout: int = GROK_TTS_TIMEOUT_SECONDS,
    output_codec: str = "wav",
    output_sample_rate: int = 48000,
    text_normalization: bool = True,
    speed: float = 1.0,
) -> None:
    """Generate audio for a single text chunk via the Grok ``/v1/tts`` endpoint.

    Defaults to **WAV at 48 kHz** so the chunk-concat pipeline can crossfade
    in lossless PCM and only encode to MP3 once at the very end. The previous
    default (MP3 24 kHz / 128 kbps) forced a decode + upsample on every
    chunk, throwing away high-frequency detail and stacking lossy passes.

    Also defaults ``text_normalization=True`` so Grok handles numbers, dates,
    currency, and abbreviations server-side ("$381.63" → "three hundred
    eighty-one dollars and sixty-three cents", "2026-05-02" → "May second,
    twenty twenty-six"). Combined with ``shows/pronunciation_map.yaml`` the
    pipeline now has two layers of pronunciation correction.

    Speech tags supported in *text*: inline ``[breath]``, ``[pause]``,
    ``[long-pause]``, ``[sigh]``, ``[laugh]``; wrapping ``<emphasis>...</emphasis>``,
    ``<whisper>...</whisper>``, ``<soft>...</soft>``, ``<loud>...</loud>``,
    ``<slow>...</slow>``, ``<fast>...</fast>``. The Grok backend consumes
    them — they don't appear in the audio as literal words. Use
    ``engine.text_utils.strip_speech_tags()`` before any non-TTS consumer
    (blog text, RSS show notes, X teaser).

    Retries only on transient errors (timeouts, connection failures, 429/5xx).
    The API key reuses ``GROK_API_KEY`` / ``XAI_API_KEY`` — same one used for
    LLM calls — so no new env var is needed.
    """
    if not text or not text.strip():
        raise ValueError(
            "grok_speak_chunk: text is empty — refusing to produce a silent chunk",
        )
    if len(text) > GROK_MAX_CHARS_PER_REQUEST + 1000:
        # The API caps at 15k; we pre-chunk under that. If a caller bypassed
        # chunking, fail loudly rather than truncating silently.
        raise ValueError(
            f"grok_speak_chunk: text length {len(text)} exceeds Grok's "
            f"15,000-char per-request cap. Caller must chunk first.",
        )

    payload = {
        "text": text,
        "voice_id": voice_id,
        "language": language_code or "auto",
        "output_format": {
            "codec": output_codec,
            "sample_rate": output_sample_rate,
        },
        "text_normalization": text_normalization,
    }
    # Documented Grok TTS speed multiplier (0.7–1.5, default 1.0). Only sent
    # when a show opts in with a non-default value — the payload stays
    # byte-identical for every existing show at the 1.0 default.
    if speed and abs(speed - 1.0) > 1e-6:
        payload["speed"] = max(0.7, min(1.5, float(speed)))
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    with requests.post(
        GROK_TTS_ENDPOINT, json=payload, headers=headers,
        stream=True, timeout=timeout,
    ) as r:
        if r.status_code == 401:
            raise GrokTTSClientError(
                "Grok TTS returned 401 Unauthorized. Verify GROK_API_KEY / "
                "XAI_API_KEY and that the voice_id is accessible.",
                status_code=401,
            )
        if 400 <= r.status_code < 500 and r.status_code != 429:
            body = r.text[:500]
            logger.error(
                "Grok TTS returned %d for chunk (%d chars): %s",
                r.status_code, len(text), body,
            )
            raise GrokTTSClientError(
                f"Grok TTS returned {r.status_code}: {body}",
                status_code=r.status_code,
                body=body,
            )
        if r.status_code == 429 or r.status_code >= 500:
            body = r.text[:500]
            logger.warning(
                "Grok TTS returned %d (retryable) for chunk (%d chars): %s",
                r.status_code, len(text), body,
            )
            raise _GrokTTSServerError(
                f"Grok TTS returned {r.status_code}: {body}",
                response=r,
            )
        r.raise_for_status()
        with open(out_path, "wb") as f:
            for data in r.iter_content(chunk_size=8192):
                f.write(data)


def _tts_output_codec_args(filename) -> List[str]:
    """The encode of a finished Grok synthesis: lossless PCM when the caller
    asks for a ``.wav`` (Mira's edition links, which are processed and
    encoded once more), else MP3 at ``-q:a 0``."""
    if str(filename).lower().endswith(".wav"):
        return ["-c:a", "pcm_s16le"]
    return ["-c:a", "libmp3lame", "-q:a", "0"]


def _crossfade_wavs_to_mp3(
    wav_files: List[Path],
    filename: str | Path,
    tmp_dir: Path,
    *,
    xfade_secs: str = "0.05",
) -> None:
    """Crossfade *wav_files* in order and encode to MP3 once at the end.

    Shared tail of the Grok WAV pipeline: lossless PCM crossfades between
    consecutive chunks, then a single ``libmp3lame -q:a 0`` encode pass.
    Used by ``_speak_with_grok`` (single-voice chunk concat) and
    ``engine.tts_dialogue.synthesize_dialogue`` (per-speaker turn concat).
    Intermediate ``tts_xfade_*.wav`` / ``tts_merged.wav`` files are written
    to *tmp_dir*; callers own their cleanup (both callers already glob
    those names in their ``finally`` blocks).
    """
    if len(wav_files) == 1:
        merged_wav = wav_files[0]
    elif len(wav_files) == 2:
        merged_wav = tmp_dir / "tts_merged.wav"
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-i", str(wav_files[0]), "-i", str(wav_files[1]),
                "-filter_complex", f"acrossfade=d={xfade_secs}:c1=tri:c2=tri",
                str(merged_wav),
            ],
            check=True, capture_output=True, timeout=300,
        )
    else:
        merged_wav = wav_files[0]
        for idx in range(1, len(wav_files)):
            step_out = tmp_dir / f"tts_xfade_{idx:03d}.wav"
            subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-i", str(merged_wav), "-i", str(wav_files[idx]),
                    "-filter_complex", f"acrossfade=d={xfade_secs}:c1=tri:c2=tri",
                    str(step_out),
                ],
                check=True, capture_output=True, timeout=300,
            )
            merged_wav = step_out

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(merged_wav),
            *_tts_output_codec_args(filename),
            str(filename),
        ],
        check=True, capture_output=True, timeout=300,
    )


def _speak_with_grok(
    text: str,
    voice_id: str,
    filename: str,
    *,
    api_key: str,
    max_chars: int = GROK_MAX_CHARS_PER_REQUEST,
    language_code: str = "auto",
    timeout: int = GROK_TTS_TIMEOUT_SECONDS,
    append_exclamation: bool = False,
    speech_wrap_open: str = "",
    speech_wrap_close: str = "",
    speed: float = 1.0,
    text_normalization: bool = True,
) -> None:
    """Grok-TTS counterpart of ``speak()``.

    ``text_normalization`` is forwarded to every ``grok_speak_chunk``
    request (Sep 14 2026: it was hard-wired ``True`` here; the config's
    ``apply_text_normalization`` only ever reached the ElevenLabs path,
    so a show could not switch the server-side normalizer off after it
    read its own reasoning aloud on Tesla Ep605).

    Pipeline: per-chunk Grok TTS → WAV 48 kHz → crossfade in WAV →
    encode once to MP3 at the very end (single lossy pass). Skips the
    MP3-decode step the older path used because Grok now returns WAV
    directly. Single chunks short-circuit to one ffmpeg encode (no
    crossfade needed).
    """
    text = prepare_text_for_tts(text)
    # Cap at Grok's 15k-char request limit even when caller passes a
    # higher max_chars (e.g. shows that inherited the ElevenLabs default).
    # Reserve space for the speech-tag wrap so ``open + chunk + close``
    # still fits under Grok's per-request cap.
    wrap_overhead = len(speech_wrap_open) + len(speech_wrap_close)
    effective_max = min(max_chars, GROK_MAX_CHARS_PER_REQUEST - wrap_overhead)
    chunks = chunk_text(text, max_chars=effective_max)

    # Multi-chunk + speech wrap = the chunk-boundary leak that M&A
    # Ep045 caught (May 11 2026: Grok voiced "Fast." aloud at each
    # boundary because every chunk got its own ``<fast>...</fast>``
    # wrap as an independent API call).  May 13 2026 safety: if a
    # script overflows ``max_chars`` and gets split, DROP the wrap
    # rather than re-introduce the boundary leak.  The episode loses
    # the energy lift but ships clean audio.  Operator sees a loud
    # warning so they can decide whether to shorten the script or
    # accept the trade-off.
    if len(chunks) > 1 and (speech_wrap_open or speech_wrap_close):
        logger.warning(
            "Grok TTS: script split into %d chunks (%d chars total > "
            "%d effective_max) — DROPPING speech wrap to avoid the "
            "chunk-boundary leak (Grok voicing the opening tag aloud "
            "at section boundaries — landmine #17). Audio will be "
            "raw without the ``%s%s`` wrap.  Shorten the script or "
            "bump tts.max_chars (current cap is Grok's 15000) to "
            "keep wrap active.",
            len(chunks), len(text), effective_max,
            speech_wrap_open, speech_wrap_close,
        )
        speech_wrap_open = ""
        speech_wrap_close = ""
        # Record it as well as logging it. The warning above has fired on
        # 5.1% of the 1,270 committed episodes — 16% on Modern Investing
        # and 11% on Tesla — so roughly one Tesla episode in nine ships
        # with different vocal energy from the other eight, and nothing
        # surfaced that. A log line in a CI job is not a signal anyone
        # sees; run_show drains this into the episode metrics.
        global _WRAP_DROPPED
        _WRAP_DROPPED = {"dropped": True, "chunks": len(chunks),
                         "chars": len(text)}

    def _wrap(s: str) -> str:
        if not (speech_wrap_open or speech_wrap_close):
            return s
        return f"{speech_wrap_open}{s}{speech_wrap_close}"

    import tempfile as _tmpmod
    tmp_dir = Path(_tmpmod.mkdtemp(prefix="tts_grok_", dir=str(Path(filename).parent)))

    if len(chunks) == 1:
        out_text = chunks[0]
        if append_exclamation:
            out_text = out_text + "!"
        out_text = _wrap(out_text)
        # Single chunk: WAV from Grok → final MP3 in one encode pass.
        wav_chunk = tmp_dir / "tts_chunk.wav"
        try:
            grok_speak_chunk(
                out_text, voice_id, wav_chunk,
                api_key=api_key, language_code=language_code, timeout=timeout,
                speed=speed, text_normalization=text_normalization,
            )
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(wav_chunk),
                    *_tts_output_codec_args(filename),
                    str(filename),
                ],
                check=True, capture_output=True, timeout=300,
            )
            logger.info(
                "Grok TTS: Generated single chunk (%d chars) → MP3 (one encode)",
                len(out_text),
            )
        finally:
            if wav_chunk.exists():
                try:
                    wav_chunk.unlink()
                except OSError:
                    pass
            try:
                if tmp_dir.exists() and tmp_dir != Path(filename).parent:
                    tmp_dir.rmdir()
            except OSError:
                pass
        return

    logger.info(
        "Grok TTS: Splitting into %d chunks for seamless generation",
        len(chunks),
    )
    chunk_files: List[Path] = []
    wav_files: List[Path] = []
    try:
        for i, chunk_text_str in enumerate(chunks):
            # Grok now returns WAV 48 kHz directly — no MP3 decode step.
            chunk_file = tmp_dir / f"tts_chunk_{i:03d}.wav"
            if append_exclamation:
                if i < len(chunks) - 1:
                    chunk_text_str = chunk_text_str.rstrip(".!?") + "."
                else:
                    chunk_text_str = chunk_text_str + "!"
            chunk_text_str = _wrap(chunk_text_str)
            grok_speak_chunk(
                chunk_text_str, voice_id, chunk_file,
                api_key=api_key, language_code=language_code, timeout=timeout,
                speed=speed, text_normalization=text_normalization,
            )
            chunk_files.append(chunk_file)
            wav_files.append(chunk_file)
            logger.info(
                "Grok TTS: Generated chunk %d/%d (%d chars)",
                i + 1, len(chunks), len(chunk_text_str),
            )

        _crossfade_wavs_to_mp3(wav_files, filename, tmp_dir)
        logger.info(
            "Grok TTS: Concatenated %d chunks via WAV intermediates "
            "(single MP3 encode)", len(chunks),
        )
    finally:
        # chunk_files and wav_files reference the same on-disk files now;
        # use a set to avoid double-unlink errors.
        for cf in set(chunk_files) | set(wav_files):
            try:
                if cf.exists():
                    cf.unlink()
            except Exception:
                pass
        for tmp_file in tmp_dir.glob("tts_xfade_*.wav"):
            try:
                tmp_file.unlink()
            except Exception:
                pass
        for tmp_file in tmp_dir.glob("tts_merged.wav"):
            try:
                tmp_file.unlink()
            except Exception:
                pass
        try:
            if tmp_dir.exists() and tmp_dir != Path(filename).parent:
                tmp_dir.rmdir()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Public entry points (provider-aware)
# ---------------------------------------------------------------------------

def grok_text_normalization_flag(apply_text_normalization: str) -> bool:
    """Map the config's ElevenLabs-style ``apply_text_normalization``
    ("auto" / "on" / "off") onto Grok's boolean request field. Only an
    explicit ``"off"`` disables the server-side normalizer; every other
    value keeps the historical ``True`` so existing shows are
    byte-identical."""
    return (apply_text_normalization or "on").strip().lower() != "off"


def synthesize(
    text: str,
    voice_id: str,
    output_path: str | Path,
    *,
    api_key: str,
    provider: str = "elevenlabs",
    max_chars: int = 10000,
    model_id: str = "eleven_flash_v2_5",
    stability: float = 0.5,
    similarity_boost: float = 0.75,
    style: float = 0.0,
    language_code: str = "",
    speed: float = 1.0,
    apply_text_normalization: str = "on",
    timeout: int = GROK_TTS_TIMEOUT_SECONDS,
    append_exclamation: bool = False,
    speech_wrap_open: str = "",
    speech_wrap_close: str = "",
) -> Path:
    """Top-level entry point: text in, audio file path out.

    *provider* picks the backend:

      - ``"elevenlabs"`` (default) — uses the ElevenLabs streaming endpoint
        with the full ElevenLabs voice-settings palette (stability /
        similarity_boost / style / speed / model_id).
      - ``"grok"`` — uses xAI's ``/v1/tts`` endpoint. Voice settings other
        than ``language_code`` are ignored (Grok doesn't expose them).

    Handles chunking and concatenation internally so callers just pass
    text and get back a path.
    """
    output_path = Path(output_path)
    if provider == "grok":
        # Grok's "auto" detects language; explicit codes (e.g. "ru") are
        # the safer choice for non-English shows. ``speed`` is a documented
        # Grok TTS multiplier (0.7–1.5); default 1.0 keeps the payload
        # byte-identical for every show that does not opt in.
        _speak_with_grok(
            text, voice_id, str(output_path),
            api_key=api_key,
            max_chars=max_chars,
            language_code=language_code or "auto",
            timeout=timeout,
            append_exclamation=append_exclamation,
            speech_wrap_open=speech_wrap_open,
            speech_wrap_close=speech_wrap_close,
            speed=speed,
            text_normalization=grok_text_normalization_flag(apply_text_normalization),
        )
        return output_path
    # Default: ElevenLabs
    speak(
        text,
        voice_id,
        str(output_path),
        api_key=api_key,
        max_chars=max_chars,
        model_id=model_id,
        stability=stability,
        similarity_boost=similarity_boost,
        style=style,
        language_code=language_code,
        speed=speed,
        apply_text_normalization=apply_text_normalization,
        timeout=timeout,
        append_exclamation=append_exclamation,
    )
    return output_path


def synthesize_sections(
    sections: List[str],
    voice_id: str,
    output_dir: Path,
    *,
    api_key: str,
    provider: str = "elevenlabs",
    section_prefix: str = "section",
    max_chars: int = 10000,
    model_id: str = "eleven_flash_v2_5",
    stability: float = 0.5,
    similarity_boost: float = 0.75,
    style: float = 0.0,
    language_code: str = "",
    speed: float = 1.0,
    apply_text_normalization: str = "on",
    timeout: int = GROK_TTS_TIMEOUT_SECONDS,
    speech_wrap_open: str = "",
    speech_wrap_close: str = "",
) -> List[Path]:
    """Synthesize multiple script sections into individual audio files.

    Each section is synthesized via the configured *provider* backend
    (``elevenlabs`` or ``grok``), reusing the chunking / concatenation
    pipeline of that provider. Returns an ordered list of MP3 paths —
    one per section.

    Parameters
    ----------
    sections:
        Ordered list of text sections to synthesize.
    voice_id:
        Backend-specific voice ID. ElevenLabs uses 20-char alphanumeric
        IDs; Grok uses the named voices (``eve``, ``ara``, etc.) or
        custom 8-char alphanumeric IDs.
    output_dir:
        Directory for intermediate per-section MP3 files.
    api_key:
        ElevenLabs key for ``provider="elevenlabs"``; xAI / Grok key for
        ``provider="grok"``.
    section_prefix:
        Filename prefix for section files.
    max_chars:
        Maximum characters per TTS API chunk.

    Returns
    -------
    list[Path]
        Ordered list of MP3 file paths, one per section.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    section_files: List[Path] = []
    section_failed = False

    def _synth_one(section_text: str, section_path: Path) -> None:
        if provider == "grok":
            _speak_with_grok(
                section_text,
                voice_id,
                str(section_path),
                api_key=api_key,
                max_chars=max_chars,
                language_code=language_code or "auto",
                timeout=timeout,
                speech_wrap_open=speech_wrap_open,
                speech_wrap_close=speech_wrap_close,
                speed=speed,
                text_normalization=grok_text_normalization_flag(apply_text_normalization),
            )
        else:
            speak(
                section_text,
                voice_id,
                str(section_path),
                api_key=api_key,
                max_chars=max_chars,
                model_id=model_id,
                stability=stability,
                similarity_boost=similarity_boost,
                style=style,
                language_code=language_code,
                speed=speed,
                apply_text_normalization=apply_text_normalization,
                timeout=timeout,
            )

    for i, section_text in enumerate(sections):
        section_text = section_text.strip()
        if not section_text:
            logger.warning("Skipping empty section %d", i)
            continue

        section_path = output_dir / f"{section_prefix}_{i:03d}.mp3"
        try:
            _synth_one(section_text, section_path)
        except Exception as exc:
            # Per-section failure (typically a Grok TTS read timeout
            # after tenacity exhausted its retries). Bail out of
            # section-mode and trigger the single-pass fallback below
            # so the episode still ships, just without the per-chapter
            # transition stings.
            logger.error(
                "Section %d/%d TTS failed (%s: %s) — falling back to "
                "single-pass synthesis to save the episode.",
                i + 1, len(sections), type(exc).__name__, str(exc)[:200],
            )
            section_failed = True
            break

        section_files.append(section_path)
        logger.info(
            "Synthesized section %d/%d (%d chars): %s",
            i + 1, len(sections), len(section_text), section_path.name,
        )

    if section_failed:
        # Clean up any partially-written section files from the failed
        # attempt so they don't get concatenated by mistake.
        for sf in section_files:
            try:
                if sf.exists():
                    sf.unlink()
            except OSError:
                pass
        section_files = []

        # Single-pass fallback: synthesize the joined script as one
        # piece. We lose chapter-marker transitions but ship audio.
        # The caller's `concatenate_with_stings` handles a 1-element
        # list by passing the file through (no stings inserted).
        joined = "\n\n".join(s.strip() for s in sections if s.strip())
        if joined:
            fallback_path = output_dir / f"{section_prefix}_fallback.mp3"
            logger.warning(
                "Section TTS fallback: synthesizing %d chars as one chunk "
                "(no per-chapter stings).",
                len(joined),
            )
            _synth_one(joined, fallback_path)
            section_files.append(fallback_path)
            logger.info(
                "Section TTS fallback succeeded: %s", fallback_path.name,
            )

    return section_files


