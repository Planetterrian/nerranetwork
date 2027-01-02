"""LLM interaction module for podcast digest and script generation.

Loads prompt templates from files, fills in template variables, and calls the
xAI/Grok API.  All shows use the OpenAI-compatible endpoint unless tools
(web search / X search) are explicitly requested.
"""

from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

# Only retry on transient API errors — permanent errors (KeyError, FileNotFoundError,
# RuntimeError) will fail immediately instead of wasting 3x API credits.
try:
    from openai import (
        APITimeoutError, APIConnectionError, InternalServerError, RateLimitError,
    )
    _TRANSIENT_ERRORS = (APITimeoutError, APIConnectionError, RateLimitError)
    _RATE_LIMIT_ERRORS = (RateLimitError,)
    _SERVER_ERRORS = (InternalServerError,)
except ImportError:
    # Fallback if openai isn't installed (e.g. in tests)
    _TRANSIENT_ERRORS = (TimeoutError, ConnectionError)
    _RATE_LIMIT_ERRORS = ()
    _SERVER_ERRORS = ()

# What moves a PINNED model onto the network default (switch_to_network_default).
# Wider than the retry set on purpose: a 5xx is not retried here (retrying a
# degraded model burns the run's budget), but it IS a model that cannot write
# this episode — Omni View Europe Ep1 (2026-09-23) died on grok-4.7's
# "503 availability degraded" with the fallback one exception class away.
_MODEL_UNAVAILABLE_ERRORS = _TRANSIENT_ERRORS + _SERVER_ERRORS

logger = logging.getLogger(__name__)


class PinnedModelUnavailable(RuntimeError):
    """A PINNED model failed on a call that was not allowed to change arms.

    Raised only when ``generate_digest`` runs with ``allow_model_switch=False``
    (run_show's structural retry). Deliberately NOT one of the transient
    classes, so the tenacity wrapper does not spend three more attempts on
    it: the caller keeps the digest it already has. Sep 24 2026: Top World
    Ep2's grok-4.7 digest (1,548 words) was thrown away because the
    structural RETRY's 4.7 call died, the sticky switch moved the run to
    grok-4.3, and the 4.3 retry (908 words) replaced it.
    """


# ---------------------------------------------------------------------------
# Pinned-model retry policy (Sep 24 2026)
# ---------------------------------------------------------------------------
# 9 of the launch cohort's first 24 episodes fell back from grok-4.7 to the
# network default on ONE transient error, and every fallback episode was the
# thin one (0-3 claims against 8-25). The connection drops are a ~260 s
# event on a non-streaming request (PM Ep2 261 s, Top World Ep2 264 s, the
# 09-23 deaths "~260 s each") while single 374 s calls complete, so a
# dropped socket is a per-request accident, not a dead model: the same
# model gets ONE bounded retry after a short backoff, and only while the
# pipeline budget leaves room for the retry AND the rest of the episode. A
# 5xx (a degraded model) still switches at once — the playbook rule.
PINNED_RETRY_BACKOFF_S = 20.0
# Seconds the rest of the episode needs after the digest/script call
# (script, TTS, mix, publish): a retry is skipped when the pipeline budget
# left is under `request timeout + reserve`.
PINNED_RETRY_RESERVE_S = 1200.0
_pinned_sleep = time.sleep
_budget_remaining_fn = None
# Set for the rest of the process when the endpoint rejects a streaming
# request (a 400/422 on `stream_options`): streaming can never cost an
# episode, so the call is repeated non-streaming and the flag stops the
# next call from trying again.
_STREAM_DISABLED = False


def register_pipeline_budget(fn) -> None:
    """run_show registers its ``_pipeline_budget_remaining`` so the retry
    policy can see the SIGALRM budget; unregistered = unlimited."""
    global _budget_remaining_fn
    _budget_remaining_fn = fn


def pipeline_budget_remaining() -> float:
    if _budget_remaining_fn is None:
        return float("inf")
    try:
        return float(_budget_remaining_fn())
    except Exception:  # noqa: BLE001 — a broken budget read never blocks a call
        return float("inf")


def _request_timeout_s() -> float:
    return float(os.environ.get("NERRA_LLM_TIMEOUT_SECONDS", 300))


# ---------------------------------------------------------------------------
# Slow-call alarm (Nov 25 2026)
# ---------------------------------------------------------------------------
# The grok-4.7 shows' one combined call climbed from 366 s to 508 s in a week
# against a 600 s request timeout, and a timeout there costs the episode. The
# canary below (60% of the timeout) moves whenever the timeout does, so
# raising the timeout to 900 s would have silenced it at exactly the latency
# that prompted the raise. This alarm is an ABSOLUTE number: any completion
# slower than it prints a GitHub annotation and is counted for the run.
SLOW_CALL_ALARM_S = 480.0
_slow_call_stats: Dict[str, Any] = {"slowest_s": None, "slowest_model": "", "alarms": 0}


def _slow_call_alarm_s() -> float:
    try:
        return float(os.environ.get("NERRA_LLM_SLOW_ALARM_SECONDS", SLOW_CALL_ALARM_S))
    except ValueError:
        return SLOW_CALL_ALARM_S


def note_call_latency(model: str, elapsed_s: float, timeout_s: float) -> bool:
    """Record one completed call's wall time; True when it trips the alarm."""
    slowest = _slow_call_stats["slowest_s"]
    if slowest is None or elapsed_s > slowest:
        _slow_call_stats["slowest_s"] = round(float(elapsed_s), 1)
        _slow_call_stats["slowest_model"] = model
    if elapsed_s <= _slow_call_alarm_s():
        return False
    _slow_call_stats["alarms"] += 1
    print(f"::warning::slow LLM call: {model} took {elapsed_s:.0f}s, over the "
          f"{_slow_call_alarm_s():.0f}s alarm (request timeout {timeout_s:.0f}s). "
          "A timeout here costs the episode; see docs/model_upgrade_playbook.md.",
          flush=True)
    return True


def slow_call_stats() -> Dict[str, Any]:
    """The run's slowest completed call and how many tripped the alarm."""
    return dict(_slow_call_stats)


def _is_pinned(config) -> bool:
    """True while the run's model is a per-show pin (not the network default)."""
    llm = getattr(config, "llm", None)
    model = str(getattr(llm, "model", "") or "")
    return bool(model) and model != network_default_model()


def _call_pinned(call, config, stage: str):
    """Run ``call()`` on a pinned model with a bounded same-model retry.

    Transient errors (timeout / dropped connection / 429) are retried up to
    ``llm.pinned_model_retries`` times (default 1) after
    ``PINNED_RETRY_BACKOFF_S``, budget permitting; anything else propagates
    to the caller's fallback. The counters land on the config so run_show
    records ``llm_pinned_retries`` / ``llm_pinned_recovered``.
    """
    llm = config.llm
    retries = int(getattr(llm, "pinned_model_retries", 1) or 0)
    attempt = 0
    while True:
        try:
            result = call()
        except _TRANSIENT_ERRORS as exc:
            if attempt >= retries:
                raise
            timeout = _request_timeout_s()
            left = pipeline_budget_remaining()
            if left < timeout + PINNED_RETRY_RESERVE_S:
                logger.warning(
                    "Pinned model '%s' failed the %s call (%s) with %.0fs of pipeline "
                    "budget left — no room for a %.0fs retry plus the episode; "
                    "falling back now", llm.model, stage, type(exc).__name__, left, timeout,
                )
                raise
            attempt += 1
            llm._pinned_retries = int(getattr(llm, "_pinned_retries", 0) or 0) + 1
            logger.warning(
                "Pinned model '%s' failed the %s call (%s) — retrying the SAME model "
                "in %.0fs (attempt %d of %d) before any fallback",
                llm.model, stage, type(exc).__name__, PINNED_RETRY_BACKOFF_S, attempt, retries,
            )
            _pinned_sleep(PINNED_RETRY_BACKOFF_S)
            continue
        if attempt:
            llm._pinned_recovered = int(getattr(llm, "_pinned_recovered", 0) or 0) + 1
            logger.info("Pinned model '%s' answered the %s call on retry %d", llm.model, stage, attempt)
        return result


class LLMRefusalError(RuntimeError):
    """Raised when the LLM refuses to generate content.

    Unlike quality warnings (short text, repetition), a refusal means the LLM
    explicitly declined to produce content.  Continuing the pipeline would waste
    TTS credits synthesising the refusal message into audio.
    """


class LLMEmptyOutputError(LLMRefusalError):
    """Raised when the LLM returns an empty completion.

    Subclasses ``LLMRefusalError`` so the existing refusal-recovery chains
    (anti-refusal retry → educational prompt → fallback model) engage.
    Before July 21 2026 an empty completion was only logged and flowed
    downstream — the SpaceX run shipped a 0-char digest into the expansion
    retry and the too-short abort path instead of simply retrying the call
    (the empty response was a transient xAI capacity glitch; a 429 followed
    minutes later).
    """


# Fallback model used when the primary model refuses to generate content
# after educational prompt retry.  A different model often has different
# refusal thresholds and can succeed where the primary model won't.
# Kept for back-compat and for call sites that don't have a config loaded;
# prefer ``config.llm.fallback_model`` where possible. Points at the older
# grok-4.20-reasoning so a refusal switches model family/snapshot rather
# than re-asking the same primary (grok-4.3).
_LLM_FALLBACK_MODEL = "grok-4.20-reasoning"


def network_default_model() -> str:
    """The network's default LLM (``LLMConfig.model``, grok-4.3 today)."""
    from engine.config import LLMConfig
    return LLMConfig().model


def switch_to_network_default(config, reason: str) -> bool:
    """Move a run pinned to a non-default model onto the network default.

    Sep 23 2026: the new shows were pinned to grok-4.7 (operator brief) and
    it had never completed a single call on this pipeline — Omni View's
    script-stage pin fell back to grok-4.3 on its first run (the script
    stage has always had that fallback), and Vancouver's and Collingwood's
    Episode 1s died in the DIGEST stage, which had none: each attempt hung
    ~260 s until xAI dropped the connection, three attempts, no episode.
    A model experiment must not be able to cost a show its episode (the
    script stage's rule), so the run switches to the default and the switch
    is STICKY for the rest of the process — every later call (claim repair,
    expansions, the script fallback) would otherwise hang the same way.

    Returns True when a switch happened. The pinned model is kept on
    ``config.llm._pinned_model`` so run_show records ``llm_model_fallback``
    and the experiment reads as "did not run", never as a result.
    """
    llm = getattr(config, "llm", None)
    if llm is None:
        return False
    default = network_default_model()
    pinned = str(getattr(llm, "model", "") or "")
    if not pinned or pinned == default:
        return False
    llm._pinned_model = pinned
    llm._model_fallback_reason = reason
    llm.model = default
    # A reasoning_effort set for the pinned model (the new shows run 4.7 at
    # "low") must not follow the run onto the default: grok-4.3's requests
    # are byte-identical only when the parameter is omitted.
    if getattr(llm, "reasoning_effort", ""):
        llm._pinned_reasoning_effort = llm.reasoning_effort
        llm.reasoning_effort = ""
    logger.warning("Pinned model '%s' unavailable (%s) — this run uses '%s'",
                   pinned, reason, default)
    print(f"::warning::{getattr(config, 'slug', '?')}: pinned model '{pinned}' "
          f"unavailable ({reason}) — episode generated on '{default}'. The model "
          "experiment did NOT run for this episode.", flush=True)
    return True


def _resolve_fallback_model(config) -> str:
    """Return the configured refusal-fallback model, falling back to the module default."""
    return getattr(getattr(config, "llm", None), "fallback_model", "") or _LLM_FALLBACK_MODEL


# ---------------------------------------------------------------------------
# Prompt template loading
# ---------------------------------------------------------------------------

# Directive for composing prompts from shared snippets.  Chosen to use angle
# brackets (not ``{...}``) so it survives ``str.format_map`` untouched and never
# collides with template placeholders.  Resolved *before* substitution, so a
# prompt with no directive renders byte-for-byte as before.
#   <<include: _shared/accuracy_rules.txt>>
_INCLUDE_RE = re.compile(r"<<\s*include:\s*([^>]+?)\s*>>")
_MAX_INCLUDE_DEPTH = 10


def _resolve_includes(raw: str, base_dir: Path, _seen: Optional[set] = None, _depth: int = 0) -> str:
    """Recursively expand ``<<include: path>>`` directives.

    Paths are resolved relative to *base_dir* (the directory of the file that
    contains the directive).  Guards against cycles and runaway recursion so a
    malformed shared snippet can never hang the pipeline.
    """
    if "<<include:" not in raw and "<<include :" not in raw and not _INCLUDE_RE.search(raw):
        return raw
    if _depth > _MAX_INCLUDE_DEPTH:
        raise ValueError(f"Prompt include recursion exceeded {_MAX_INCLUDE_DEPTH} levels")
    _seen = _seen or set()

    def _sub(match: "re.Match") -> str:
        rel = match.group(1).strip()
        inc_path = (base_dir / rel).resolve()
        key = str(inc_path)
        if key in _seen:
            raise ValueError(f"Circular prompt include detected: {rel}")
        if not inc_path.exists():
            raise FileNotFoundError(f"Included prompt snippet not found: {rel} (from {base_dir})")
        nested = inc_path.read_text(encoding="utf-8")
        return _resolve_includes(nested, inc_path.parent, _seen | {key}, _depth + 1)

    return _INCLUDE_RE.sub(_sub, raw)


def load_prompt(prompt_file: str, template_vars: Optional[Dict[str, Any]] = None) -> str:
    """Read a prompt template file and fill in ``{placeholder}`` variables.

    Parameters
    ----------
    prompt_file:
        Path to a ``.txt`` file containing the prompt template.  May be
        relative (resolved from cwd) or absolute.
    template_vars:
        Dict of values to substitute into ``{key}`` placeholders.  Uses
        ``str.format_map`` so missing keys raise ``KeyError``.  Pass
        ``None`` to skip substitution (useful for reference-only files).

    Shared snippets can be composed in via ``<<include: relative/path.txt>>``
    directives (resolved relative to *prompt_file*'s directory, before
    placeholder substitution).  Prompts with no directive are unaffected.
    """
    path = Path(prompt_file)
    if not path.exists():
        raise FileNotFoundError(f"Prompt file not found: {path}")
    raw = path.read_text(encoding="utf-8")
    raw = _resolve_includes(raw, path.parent)
    if template_vars is not None:
        return raw.format_map(template_vars)
    return raw


# ---------------------------------------------------------------------------
# xAI / Grok API call
# ---------------------------------------------------------------------------

def _get_api_key() -> str:
    return (os.getenv("GROK_API_KEY") or os.getenv("XAI_API_KEY") or "").strip()


# Capacity-class 429s from xAI ("model is currently at capacity ... try
# again in a few minutes") need MINUTES of backoff, not the OpenAI SDK's
# sub-second internal retries. Observed July 21 2026 (SpaceX ep039): three
# retries inside 5 seconds, all 429, and the digest retry was abandoned
# while capacity recovered shortly after. Waits: 30s → 60s → 120s between
# four attempts (~3.5 min total) — well inside the pipeline's time budget
# and long enough to ride out a typical capacity dip. Other transient
# errors keep their existing fast retry at the generate_* wrappers.
@retry(
    stop=stop_after_attempt(4),
    wait=wait_exponential(multiplier=30, min=30, max=120),
    retry=retry_if_exception_type(_RATE_LIMIT_ERRORS),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,
)
def _call_grok(
    prompt: str,
    *,
    model: str = "grok-4.3",
    system_prompt: Optional[str] = None,
    temperature: float = 0.7,
    max_tokens: int = 3500,
    timeout: Optional[float] = None,
    cache_key: Optional[str] = None,
    reasoning_effort: Optional[str] = None,
    stream: bool = False,
) -> tuple[str, Dict[str, Any]]:
    """Call xAI Grok via the OpenAI-compatible endpoint.

    Returns ``(text, meta)`` where *meta* contains usage info.

    *cache_key* (optional) is sent as the ``x-grok-conv-id`` HTTP header so
    xAI sticky-routes requests that share a stable system-prompt prefix to
    the same server, maximizing automatic prompt-cache hits (see
    https://docs.x.ai/developers/advanced-api-usage/prompt-caching). When
    omitted the call is unchanged from the pre-caching path.

    *reasoning_effort* (optional: ``low`` / ``medium`` / ``high``) is sent
    only when set — required for meaningful grok-4.5 cost control (default
    high is expensive). Empty/None keeps requests byte-identical for
    models that ignore the field (grok-4.3 daily path).

    *stream* (Sep 24 2026) reads the completion as server-sent chunks and
    joins them. xAI's guidance for its reasoning models is to stream: a
    non-streaming request sends nothing for minutes while grok-4.7 writes
    a 200-390 s digest, and some of those connections were dropped at
    ~260 s (the launch cohort's fallback cause). Streaming also lets a
    stall be recognised by silence — no chunk for
    ``NERRA_LLM_STREAM_IDLE_SECONDS`` (default 180) raises
    ``APITimeoutError`` — instead of after the full request timeout, which
    stays enforced as a wall between chunks. ``False`` is the exact
    pre-existing request (every established show).
    """
    from openai import OpenAI

    api_key = _get_api_key()
    if not api_key:
        raise RuntimeError("Missing GROK_API_KEY (or XAI_API_KEY).")

    # Timeout-envelope contract (2026-08-18 grok-4.6 outage post-mortem;
    # docs/model_upgrade_playbook.md):
    #   - Per-request timeout is env-tunable (NERRA_LLM_TIMEOUT_SECONDS) so
    #     a slower model generation can be accommodated by config, not by
    #     letting requests hang.
    #   - max_retries=0: the OpenAI SDK's default internal retry (2) sat
    #     UNDER our tenacity wrappers, so one hanging upstream turned into
    #     3 SDK requests x 3 tenacity attempts = 9 five-minute stalls — a
    #     45-minute burn that hit the CI hard-kill. Retries belong to ONE
    #     layer: tenacity (which logs each attempt); the SDK makes exactly
    #     one HTTP request per call.
    if timeout is None:
        timeout = float(os.environ.get("NERRA_LLM_TIMEOUT_SECONDS", 300))
    client = OpenAI(
        api_key=api_key,
        base_url="https://api.x.ai/v1",
        timeout=timeout,
        max_retries=0,
    )

    messages: list[dict] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    create_kwargs: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    # Sticky routing for prompt-cache reuse. Per-show keys keep digest /
    # podcast / retry calls for the same show on one server so the stable
    # system-prompt prefix can hit cache; different shows stay isolated.
    if cache_key:
        create_kwargs["extra_headers"] = {"x-grok-conv-id": str(cache_key)}
    effort = (reasoning_effort or "").strip().lower()
    if effort in ("low", "medium", "high"):
        create_kwargs["extra_body"] = {
            **(create_kwargs.get("extra_body") or {}),
            "reasoning_effort": effort,
        }

    _started = time.monotonic()
    _ttft: Optional[float] = None
    global _STREAM_DISABLED
    if stream and _STREAM_DISABLED:
        stream = False
    if stream:
        from openai import APIStatusError
        try:
            text, finish_reason, usage, _ttft = _stream_completion(
                client, create_kwargs, wall_timeout=timeout, model=model,
            )
        except APIStatusError as exc:
            if getattr(exc, "status_code", None) not in (400, 422):
                raise
            # The request shape was refused, not the model: repeat this
            # call the old way and stop streaming for the process.
            _STREAM_DISABLED = True
            stream = False
            logger.warning(
                "Streaming request rejected by the endpoint (%s: %s) — this call "
                "and the rest of the run use non-streaming requests", model, exc,
            )
        else:
            if usage is None:
                logger.warning("Streamed %s completion carried no usage block — "
                               "this call's tokens are not costed", model)
    if not stream:
        resp = client.chat.completions.create(**create_kwargs)
        # content can come back None on degraded responses (all-reasoning
        # completions during capacity incidents) — normalize to "" so callers
        # see a clean empty string instead of an AttributeError.
        text = (resp.choices[0].message.content or "")
        finish_reason = getattr(resp.choices[0], "finish_reason", None)
        usage = resp.usage if hasattr(resp, "usage") else None
    from engine.utils import strip_model_special_tokens
    text = strip_model_special_tokens(text).strip()
    _elapsed = time.monotonic() - _started
    # Latency canary (model-upgrade early warning): a completion that
    # takes most of its timeout budget is one capacity dip away from a
    # hard stall. The grok-4.6 day-one failure would have printed this on
    # every successful show hours before the big shows started timing out.
    note_call_latency(model, _elapsed, timeout)
    if _elapsed > 0.6 * timeout:
        logger.warning(
            "Slow LLM completion: %s took %.0fs (%.0f%% of the %.0fs request "
            "timeout). If a model change caused this, see "
            "docs/model_upgrade_playbook.md before it becomes a timeout.",
            model, _elapsed, 100 * _elapsed / timeout, timeout,
        )

    meta: Dict[str, Any] = {"provider": "openai_compat", "model": model}
    if cache_key:
        meta["cache_key"] = cache_key
    if stream:
        meta["stream"] = True
        meta["ttft_s"] = None if _ttft is None else round(_ttft, 1)
        meta["elapsed_s"] = round(_elapsed, 1)
    meta["finish_reason"] = finish_reason
    # Only warn on length-truncation when the caller is actually trying
    # to produce content. Pre-flight LLM ping uses max_tokens=10 by
    # design — "truncated" is the expected outcome, not a regression.
    # Threshold of 200 is well below any legitimate digest/podcast
    # completion (smallest digest path uses >= 4000) but above every
    # health-check / classifier call we make today.
    if finish_reason == "length" and max_tokens >= 200:
        logger.warning(
            "LLM response truncated (finish_reason=length, max_tokens=%d) — "
            "output may end mid-sentence",
            max_tokens,
        )
    if usage:
        usage_meta: Dict[str, Any] = {
            "prompt_tokens": usage.prompt_tokens,
            "completion_tokens": usage.completion_tokens,
            "total_tokens": usage.total_tokens,
        }
        # Prompt-cache telemetry (xAI returns this when a prefix hit).
        # Nested under prompt_tokens_details on Chat Completions; also
        # accept a top-level cached_tokens if the SDK flattens it.
        cached = 0
        details = getattr(usage, "prompt_tokens_details", None)
        if details is not None:
            cached = int(getattr(details, "cached_tokens", 0) or 0)
        if not cached:
            cached = int(getattr(usage, "cached_tokens", 0) or 0)
        if cached:
            usage_meta["cached_tokens"] = cached
            logger.info(
                "Grok prompt cache hit: %d / %d prompt tokens cached (key=%s)",
                cached, usage_meta["prompt_tokens"], cache_key or "-",
            )
        # Reasoning is billed outside completion_tokens, and xAI prices the
        # request itself (Dec 22 2026: neither reached the credit file).
        from engine.tracking import billed_usage
        usage_meta.update(billed_usage(usage))
        meta["usage"] = usage_meta
    return text, meta


def _stream_idle_timeout_s() -> float:
    return float(os.environ.get("NERRA_LLM_STREAM_IDLE_SECONDS", 180))


def sdk_httpx():
    """The HTTP module the installed ``openai`` SDK is built on.

    Oct 9 2026: ``openai`` 3.26+ moved from ``httpx`` to ``httpx2`` (a
    different import name), and nothing in requirements named ``httpx``
    — it had only ever arrived as a transitive dependency. When
    ``tokenizers`` 0.23.3 (10:00 UTC) let ``huggingface-hub`` 2.x resolve,
    the last package pulling ``httpx`` went with it and every streaming
    show from 10:08 died at its first digest call on
    ``ModuleNotFoundError: httpx`` (seven shows, the whole afternoon
    slate). The stream reader must build its timeouts and its SDK errors
    from whichever module the SDK itself imported, never from a bare
    ``import httpx``.
    """
    import importlib
    import sys

    import openai  # noqa: F401 — populates sys.modules with its HTTP module

    for name in ("httpx2", "httpx"):
        mod = sys.modules.get(name)
        if mod is not None:
            return mod
    for name in ("httpx2", "httpx"):
        try:
            return importlib.import_module(name)
        except ImportError:
            continue
    raise ImportError("neither httpx2 nor httpx is importable beside openai")


_CAPACITY_MESSAGE_RE = re.compile(
    r"at capacity|rate limit|too many requests|try again in", re.I)


def _stream_error_as_status(exc, req, httpx, rate_limit_cls, server_cls):
    """The status error a mid-stream error event stands for: capacity
    language is a 429 (the capacity backoff and the pinned retry apply),
    anything else a 500 (the pinned-model fallback applies)."""
    message = str(getattr(exc, "message", "") or exc)
    capacity = bool(_CAPACITY_MESSAGE_RE.search(message))
    response = httpx.Response(429 if capacity else 500, request=req)
    cls = rate_limit_cls if capacity else server_cls
    return cls(message, response=response, body=getattr(exc, "body", None))


def _chunks_until(stream, deadline: float, timeout_cls, req):
    """Yield ``stream``'s chunks; raise ``timeout_cls`` once ``deadline`` passes.

    The iterator runs on a daemon thread so a connection that stays open
    without sending a chunk cannot hold this thread past the deadline (a
    blocked socket read is not reliably woken by closing it from another
    thread). On the deadline the stream is closed best-effort and the
    reader thread is abandoned; it ends with the process at the latest.
    An exception raised by the iterator is re-raised here unchanged, so the
    caller's mapping of error events and transport errors still applies.
    """
    import queue
    import threading

    q: "queue.Queue[tuple[str, Any]]" = queue.Queue()

    def _read() -> None:
        try:
            for item in stream:
                q.put(("chunk", item))
        except BaseException as exc:  # noqa: BLE001 — handed to the caller
            q.put(("error", exc))
        else:
            q.put(("done", None))

    threading.Thread(target=_read, name="llm-stream-reader", daemon=True).start()
    while True:
        remaining = deadline - time.monotonic()
        try:
            kind, value = q.get(timeout=max(0.0, remaining))
        except queue.Empty:
            logger.warning("LLM stream passed its wall deadline with the connection "
                           "still open; abandoning it")
            close = getattr(stream, "close", None)
            if callable(close):
                threading.Thread(target=close, daemon=True).start()
            raise timeout_cls(request=req) from None
        if kind == "chunk":
            yield value
        elif kind == "error":
            raise value
        else:
            return


def _stream_completion(client, create_kwargs: Dict[str, Any], *, wall_timeout: float,
                       model: str):
    """Read one streamed chat completion.

    Returns ``(text, finish_reason, usage, time_to_first_token_s)``. The
    per-read (idle) timeout is ``NERRA_LLM_STREAM_IDLE_SECONDS``; the wall
    timeout is enforced between chunks. Both surface as the SDK's own
    ``APITimeoutError`` and a broken stream as ``APIConnectionError``, so
    every caller's exception contract (tenacity, the pinned retry, the
    fallback) is exactly the non-streaming one.

    The wall timeout is a DEADLINE on this thread, never a check made when a
    chunk arrives (Dec 15 2026). Fascinating Frontiers Ep284's digest stream
    sat for 1,700 s against a 900 s wall: the endpoint kept the connection
    alive without sending a chunk, so the httpx read timeout never fired and
    the between-chunks check never ran, until xAI closed it with "Service
    temporarily unavailable" and the run had no time left to try again. The
    SDK iterator now runs on a daemon reader thread and this thread waits on
    its queue only until the deadline.
    """
    httpx = sdk_httpx()
    from openai import (
        APIConnectionError, APIError, APITimeoutError, InternalServerError,
        RateLimitError,
    )

    url = "https://api.x.ai/v1/chat/completions"
    req = httpx.Request("POST", url)
    idle = _stream_idle_timeout_s()
    started = time.monotonic()
    parts: list[str] = []
    finish_reason = None
    usage = None
    ttft: Optional[float] = None
    kwargs = dict(create_kwargs)
    kwargs["stream"] = True
    kwargs["stream_options"] = {"include_usage": True}
    kwargs["timeout"] = httpx.Timeout(idle, connect=30.0)
    stream = client.chat.completions.create(**kwargs)
    try:
        try:
            for chunk in _chunks_until(stream, started + wall_timeout,
                                       APITimeoutError, req):
                now = time.monotonic()
                if now - started > wall_timeout:
                    raise APITimeoutError(request=req)
                chunk_usage = getattr(chunk, "usage", None)
                if chunk_usage is not None:
                    usage = chunk_usage
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                choice = choices[0]
                delta = getattr(choice, "delta", None)
                piece = getattr(delta, "content", None) if delta is not None else None
                if piece:
                    if ttft is None:
                        ttft = now - started
                    parts.append(piece)
                fr = getattr(choice, "finish_reason", None)
                if fr:
                    finish_reason = fr
        except httpx.TimeoutException as exc:
            raise APITimeoutError(request=req) from exc
        except (httpx.HTTPError, httpx.StreamError) as exc:
            raise APIConnectionError(message=f"stream broke: {exc}", request=req) from exc
        except APIError as exc:
            # An error EVENT inside the stream arrives as the bare base
            # class, which no retry set names. Oct 18 2026: "The model is
            # currently at capacity" ended Fascinating Frontiers' run four
            # minutes in, where the same condition on a non-streaming call
            # is a 429 that the capacity backoff rides out.
            if type(exc) is not APIError:
                raise
            raise _stream_error_as_status(exc, req, httpx,
                                          RateLimitError, InternalServerError) from exc
    finally:
        # Closed on a helper thread with a short wait: after a deadline the
        # reader thread may still hold the connection, and a close that
        # blocks on it must not undo the deadline.
        close = getattr(stream, "close", None)
        if callable(close):
            import threading

            def _close() -> None:
                try:
                    close()
                except Exception:  # noqa: BLE001
                    pass

            closer = threading.Thread(target=_close, daemon=True)
            closer.start()
            closer.join(5.0)
    if ttft is not None:
        logger.info("Streamed %s: first token after %.1fs, %d chars in %.0fs",
                    model, ttft, sum(len(p) for p in parts), time.monotonic() - started)
    return "".join(parts), finish_reason, usage, ttft


def _llm_stream(config: Any) -> bool:
    """Whether this show's digest/script calls stream (``llm.stream``)."""
    return bool(getattr(getattr(config, "llm", None), "stream", False))


def _show_cache_key(config: Any, stage: str = "") -> Optional[str]:
    """Stable sticky-routing key for a show's Grok Chat Completions calls.

    Format ``nerra-<slug>`` (stage is intentionally omitted so digest,
    podcast, outline, and retry calls share one server affinity and can
    reuse the system-prompt prefix cache). Returns ``None`` when the
    config has no slug so callers without a show identity stay on the
    legacy no-header path.
    """
    slug = getattr(config, "slug", None) or ""
    slug = str(slug).strip()
    if not slug:
        return None
    return f"nerra-{slug}"


# ---------------------------------------------------------------------------
# Output validation
# ---------------------------------------------------------------------------

# Patterns that suggest leaked prompt instructions in the output
_INSTRUCTION_LEAK_PATTERNS = [
    r"(?i)^(RULES|NEVER INCLUDE|CONTENT FOCUS|TONE|SCRIPT STRUCTURE)\s*:",
    r"(?i)\{[a-z_]+\}",  # Unfilled template placeholders
    r"(?i)^(Use this exact|Deliver this hook|Narrate EVERY|Here is today)",
    r"(?i)^As an AI",
    r"(?i)^I('m| am) (an AI|a language model|ChatGPT|GPT|Claude)",
]

_MIN_CHARS = {"digest": 200, "podcast_script": 500}

# Patterns that indicate the LLM refused to generate content.
# A refusal is NOT imperfect content — it is explicitly NOT content.
# Continuing would waste TTS credits on garbage audio.
# Apostrophe character class: matches straight (') and curly/smart (\u2019) quotes
_APOS = "['\u2019]"

_REFUSAL_PATTERNS = [
    # English — common LLM refusal phrasings
    f"(?i)\\bI(?:\\s+|{_APOS})(?:cannot|can{_APOS}t|am unable to|m unable to)\\s+(?:create|generate|produce|write)\\s+(?:this|the|an?)\\s+(?:episode|podcast|digest|script|content|briefing|edition|output|segment|show|issue|material)",
    # Catch-all: "I can't produce this" regardless of following noun
    f"(?i)\\bI(?:\\s+|{_APOS})(?:cannot|can{_APOS}t)\\s+(?:create|generate|produce|write)\\s+this\\b",
    f"(?i)\\bI(?:\\s+|{_APOS})(?:apologize|m sorry),?\\s+but\\s+I(?:\\s+|{_APOS})(?:cannot|can{_APOS}t|am unable)",
    f"(?i)\\bI(?:\\s+|{_APOS})(?:cannot|can{_APOS}t)\\s+(?:fulfill|complete|comply with)\\s+(?:this|your)\\s+request",
    # "I must decline" / "I need to decline" — from MIT Ep002 refusal (2026-03-19)
    r"(?i)\bI\s+(?:must|need to)\s+decline\b",
    # "it is impossible to produce" — from MIT Ep002 refusal (2026-03-19)
    r"(?i)\bit\s+is\s+impossible\s+to\s+produce",
    # "I cannot generate today's" — trailing show name variant
    r"(?i)\bI\s+cannot\s+generate\s+today",
    # "Therefore, I cannot" — conclusion-style refusal
    f"(?i)\\btherefore,?\\s+I\\s+(?:cannot|can{_APOS}t)\\b",
    # Russian — from actual Finansy Prosto ep008/ep009 refusals (2026-03-18)
    r"Я\s+не\s+могу\s+(?:создать|подготовить|написать|сгенерировать)",
    r"не\s+предоставляю\s+контент",
    r"Хочешь,?\s+я\s+(?:подожду|покажу)",
    r"(?:пришли|пришлите)\s+(?:их|новый\s+список|другой\s+список|реальные)",
]


# -------------------------------------------------------------------
# Story-level duplication detection
# -------------------------------------------------------------------

# Common English words that carry no story-specific signal
_STOPWORDS = frozenset(
    "the a an and or but in on of to for is it its that this with from by at "
    "as be are was were has have had do does did will would could should can "
    "not no nor so if then than too also just about more most very much how "
    "what when where which who whom whose why all each every some any many "
    "few both other another such only own same into over after before between "
    "through during without because until while these those their them they "
    "you your we our he she his her him one been being get got may might "
    "still even now here there up out off down back well really right going "
    "think know see like make take come go say says said new first last "
    "today according".split()
)


def _llm_reasoning_effort(config: Any) -> Optional[str]:
    """Return a validated reasoning_effort from config, or None to omit."""
    effort = (
        getattr(getattr(config, "llm", None), "reasoning_effort", "") or ""
    ).strip().lower()
    return effort if effort in ("low", "medium", "high") else None


def _script_reasoning_effort(config: Any, model_id: str) -> Optional[str]:
    """Effort for the SCRIPT call: ``llm.podcast_reasoning_effort`` while the
    call runs the ``podcast_model`` override, else the show's own effort (so
    a fallback to the digest model runs exactly as that model always has)."""
    llm = getattr(config, "llm", None)
    override = (getattr(llm, "podcast_model", "") or "")
    effort = (getattr(llm, "podcast_reasoning_effort", "") or "").strip().lower()
    if override and model_id == override and effort in ("low", "medium", "high"):
        return effort
    return _llm_reasoning_effort(config)


def _detect_story_duplication(text: str, show_name: str) -> int:
    """Detect when the same news story is told more than once in a script.

    Splits the script into story-sized blocks (groups of consecutive
    non-blank lines), extracts *story-signal* words — proper nouns,
    source names, and location-like terms — from each block, and flags
    pairs with high overlap indicating the same story is being retold.

    Returns the number of duplicated story pairs found (added to the
    suspicious-repetition count).
    """
    # Split into blocks of consecutive non-blank lines (roughly story-sized)
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in text.split("\n"):
        stripped = line.strip()
        # Remove "Patrick:" or similar host prefixes for analysis
        stripped = re.sub(r"^\w+:\s*", "", stripped)
        if stripped:
            current.append(stripped)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)

    # Merge very short blocks (< 3 lines) with the next block — these are
    # usually transitions, not standalone stories
    merged: list[str] = []
    buf: list[str] = []
    for block in blocks:
        buf.extend(block)
        if len(buf) >= 3:
            merged.append(" ".join(buf))
            buf = []
    if buf:
        if merged:
            merged[-1] += " " + " ".join(buf)
        else:
            merged.append(" ".join(buf))

    if len(merged) < 3:
        return 0  # Too few blocks to have meaningful duplication

    # Extract story-signal words: proper nouns, source names, locations,
    # and CamelCase terms.  These carry much stronger signal for story
    # identity than common vocabulary.
    _GENERIC_CAPS = frozenset(
        "The This That These Those What When Where Which Who How Why "
        "And But For Not Now Also Then Here There Just Still Even "
        "According From Some Every Each Most Many They Their Its "
        # Show topics and host names — too common to be story-specific
        "Patrick Tesla Model Three Drive Semi Auto Podcast "
        # Language names — too common in bilingual/learning shows
        "Russian English French Spanish German Chinese Japanese "
        "Indo European Latin Greek Arabic "
        # Language learning host names
        "Olya".split()
    )

    def _story_signals(block_text: str) -> set:
        signals: set[str] = set()
        # Multi-word proper noun phrases (e.g. "Northern Virginia") — strongest signal
        phrase_words: set[str] = set()  # Track words consumed by phrases
        for m in re.finditer(r"[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})+", block_text):
            # Strip generic words from edges (e.g. "That Northern Virginia" → "Northern Virginia")
            words_in_phrase = [w for w in m.group().split() if w not in _GENERIC_CAPS]
            if len(words_in_phrase) < 2:
                continue
            phrase = " ".join(words_in_phrase)
            signals.add(phrase.lower())
            for w in words_in_phrase:
                phrase_words.add(w.lower())
        # CamelCase source names (e.g. "WhatsUpTesla", "Teslarati")
        for m in re.finditer(r"\b[A-Z][a-z]+(?:[A-Z][a-z]+)+\b", block_text):
            signals.add(m.group().lower())
        # Individual proper nouns not at sentence start — only if not
        # already consumed by a multi-word phrase above
        for m in re.finditer(r"(?<=[a-z] )([A-Z][a-z]{3,})\b", block_text):
            w = m.group()
            if w not in _GENERIC_CAPS and w.lower() not in phrase_words:
                signals.add(w.lower())
        return signals

    block_signals = [_story_signals(b) for b in merged]

    # Skip intro (first block) and outro (last block) — these mention
    # the show name and common phrases that false-positive with stories
    start_idx = 1
    end_idx = len(block_signals) - 1

    # Compare non-adjacent blocks (skip immediate neighbors — adjacent
    # blocks may naturally share a transition sentence)
    dup_count = 0
    seen_pairs: set[tuple[int, int]] = set()
    for i in range(start_idx, end_idx):
        for j in range(i + 2, end_idx):
            if (i, j) in seen_pairs:
                continue
            si, sj = block_signals[i], block_signals[j]
            if len(si) < 2 or len(sj) < 2:
                continue  # Block too small to judge
            overlap = si & sj
            smaller = min(len(si), len(sj))
            ratio = len(overlap) / smaller
            # Two thresholds:
            # - 2+ shared signals at 100% overlap (e.g. "Northern Virginia" + "WhatsUpTesla")
            # - 3+ shared signals at >= 75% overlap (broader match)
            is_dup = (len(overlap) >= 2 and ratio >= 1.0) or (len(overlap) >= 3 and ratio >= 0.75)
            if is_dup:
                seen_pairs.add((i, j))
                sample = sorted(overlap)[:10]
                logger.warning(
                    "Story duplication in podcast script for '%s': "
                    "blocks %d and %d share %d/%d proper-noun signals (%.0f%%) — "
                    "likely the same story retold. Shared: %s",
                    show_name, i + 1, j + 1, len(overlap), smaller,
                    ratio * 100, ", ".join(sample),
                )
                dup_count += 1

    # Cap at 2 — story-level duplication is a softer signal than
    # bigram-level hallucination.  The prompt-level anti-repetition
    # instruction is the primary fix; this detector is a safety net.
    return min(dup_count, 3)


def _validate_llm_output(
    text: str,
    stage: str = "digest",
    show_name: str = "unknown",
    min_podcast_words: int = 0,
    known_entities: tuple = (),
) -> int:
    """Validate LLM output quality.

    Logs warnings for quality issues (short text, repetition, leaked
    instructions) so the pipeline can still proceed.  However, raises
    ``LLMRefusalError`` for outright refusals — a refusal is worse than
    no episode because it wastes TTS credits on garbage audio.

    Returns the count of distinct suspicious repetition phrases found
    (bigrams appearing 4+ times).  Callers can use this to decide
    whether to retry with a lower temperature.

    ``known_entities`` (the show's YAML ``keywords``) exempts the show's
    own product/entity names from the repetition detector: on Tesla,
    "model y" repeating 7× is the beat, not a hallucination. The July 21
    2026 Ep548 run burned a full lower-temp digest regen on
    'model y'/'the model'/'the model y' flags — and the regen introduced
    a heavier real tic ('watch for' 12×) while "improving" the count.
    """
    import re

    # Source-integrity ledger (Aug 2026): the fenced ``claims`` JSON block
    # is repetitive by construction (identical keys on every entry) — hide
    # it from the repetition detectors so a well-formed ledger never burns
    # a lower-temperature regen. Extraction proper happens at
    # generate_digest's return; this is validation-only.
    if "```claims" in text:
        from engine.claims import strip_claims_block_for_validation
        text = strip_claims_block_for_validation(text)

    # Non-stopword tokens of the show's own entity keywords. A repeated
    # phrase containing one of these tokens is the show doing its job.
    _entity_tokens = set()
    for _ent in known_entities or ():
        for _tok in str(_ent).lower().split():
            if len(_tok) > 2 and _tok not in _STOPWORDS:
                _entity_tokens.add(_tok)

    def _is_entity_phrase(phrase: str) -> bool:
        return any(t in _entity_tokens for t in phrase.split())

    # Framing the SHOW ITSELF supplies. The narrative-memory block
    # (engine.show_memory) hands the prompt an "open questions" heading
    # per tracked program, so a memory-enabled show naturally says it
    # once per program — SpaceX Ep029/Ep035 tripped the retry purely on
    # "open question" / "open questions" / "whose open questions". Same
    # class as Omni View's steel-man phrases in _COMMON_BIGRAMS, but
    # matched as a family because it appears in several shapes.
    _STRUCTURAL_FRAMING = ("open question",)

    def _is_structural_framing(phrase: str) -> bool:
        return any(frag in phrase for frag in _STRUCTURAL_FRAMING)

    def _is_titlecase_entity(phrase: str) -> bool:
        """True when the phrase's occurrences in the ORIGINAL text are
        predominantly Title-Case — a story-of-the-day proper noun.

        The ``known_entities`` exemption only covers the show's YAML
        keywords; the entities of any single day's lead story can't be
        pre-listed. 2026-08-18: SpaceX Ep073's lead story (Starship Ship
        40 towed to Christmas Island after 24 days at sea) scored 4 on
        its own entities — 'christmas island' 6x, 'ship 40' 4x — and a
        committed, published, perfectly sound digest read as a
        regeneration candidate. Hallucination loops live in lowercase
        running prose ('watch for' 12x, 'the kicker is' 5x); a phrase
        that is capitalized nearly every time it appears is a NAME the
        news is about. Numeric tokens pass through unchanged ('Ship 40'),
        but at least one alphabetic token must be capitalized so numeric
        facts ('24 days') stay countable.
        """
        toks = phrase.split()
        if not any(t[:1].isalpha() for t in toks):
            return False
        cap_pattern = r"\b" + r"[\s,]+".join(
            (re.escape(t[:1].upper()) + re.escape(t[1:]))
            if t[:1].isalpha() else re.escape(t)
            for t in toks
        )
        any_pattern = r"\b" + r"[\s,]+".join(re.escape(t) for t in toks)
        try:
            cap = len(re.findall(cap_pattern, text))
            total = len(re.findall(any_pattern, text, re.IGNORECASE))
        except re.error:  # noqa: BLE001 — never let the exemption crash scoring
            return False
        return total > 0 and cap / total >= 0.8

    if not text or not text.strip():
        logger.error(
            "LLM returned EMPTY %s for '%s' — treating as retryable failure",
            stage, show_name,
        )
        raise LLMEmptyOutputError(
            f"LLM returned empty {stage} for '{show_name}'"
        )

    # Check for LLM refusals — must come before length checks because
    # refusal messages can be 500-2000 chars (passing min-length thresholds).
    #
    # To avoid false positives (e.g. "I must decline to comment" in podcast
    # narration), only scan the first 500 chars when the output is long enough
    # to be real content (>= 2000 chars).  A genuine refusal is a short
    # message, not a 4000-char podcast script with a stray phrase.
    _REFUSAL_SCAN_LIMIT = 500   # chars from start to scan for refusal phrases
    _REAL_CONTENT_THRESHOLD = 2000  # output above this is likely real content
    refusal_search_text = (
        text[:_REFUSAL_SCAN_LIMIT]
        if len(text.strip()) >= _REAL_CONTENT_THRESHOLD
        else text
    )
    for pattern in _REFUSAL_PATTERNS:
        match = re.search(pattern, refusal_search_text, re.MULTILINE)
        if match:
            logger.error(
                "LLM REFUSED to generate %s for '%s' — matched refusal pattern: %s "
                "(matched text: '%s'). Halting pipeline to prevent TTS credit waste.",
                stage, show_name, pattern, match.group(0)[:100],
            )
            raise LLMRefusalError(
                f"LLM refused to generate {stage} for '{show_name}': "
                f"'{match.group(0)[:200]}'"
            )

    char_count = len(text.strip())
    min_chars = _MIN_CHARS.get(stage, 200)
    if char_count < min_chars:
        logger.warning(
            "LLM %s for '%s' is suspiciously short (%d chars, minimum expected %d)",
            stage, show_name, char_count, min_chars,
        )

    # Check for leaked prompt instructions
    for pattern in _INSTRUCTION_LEAK_PATTERNS:
        if re.search(pattern, text, re.MULTILINE):
            logger.warning(
                "LLM %s for '%s' may contain leaked prompt instructions (matched: %s)",
                stage, show_name, pattern,
            )
            break

    # Check for potential hallucinations — words repeated 4+ times in close
    # proximity often indicate corruption (e.g. "Nano Banana 2" x4)
    #
    # False-positive guard added May 2026: the Tesla Ep459 run flagged
    # "may 02, 2026," (9×), "02, 2026," (7×), "it matters" (11×) and
    # similar — every story timestamp + the prompt-template "this
    # matters for X" pattern. None were hallucinations; they were
    # purely structural artefacts of the digest format. Filter both
    # date-fragment patterns and known prompt-template phrases below
    # before counting toward `_suspicious_count`.
    _DATE_FRAGMENT_RE = re.compile(
        # Matches things like "02, 2026,", "may 02,", "may, 2026,",
        # "02 may," — any combination of an optional month name with
        # a 1-2 digit day-of-month and a 4-digit year, possibly comma-
        # separated. These appear once per story timestamp and trip
        # the detector at high story counts without indicating
        # hallucination.
        r"^"
        r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*"
        r"\s*[,]?\s*)?"
        r"(?:\d{1,2}\s*[,]?\s*)?"
        r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*"
        r"\s*[,]?\s*)?"
        r"(?:\d{4}\s*[,]?\s*)?"
        r"$",
        re.IGNORECASE,
    )

    # Clock-time fragments. 2026-10-06: SpaceX Ep122 carried Crew-12's
    # return timeline (hatch close, undocking, deorbit burn, splashdown,
    # each "<time> a.m. EDT on October <n>") and scored 3 on "a.m. edt",
    # "a.m. edt on" and "edt on october" — a schedule, not a loop. A phrase
    # made only of meridiem / time-zone / month words and "on" is the
    # timestamp's furniture, like the date fragments above; it must carry
    # at least one meridiem or zone token so "on october" alone still counts.
    _CLOCK_MARKERS = {
        "a.m.", "p.m.", "am", "pm", "a.m", "p.m",
        "et", "edt", "est", "ct", "cdt", "cst", "mt", "mdt", "mst",
        "pt", "pdt", "pst", "utc", "gmt", "bst", "cet", "cest", "jst",
    }
    _CLOCK_FILLER = {"on", "local", "time"}
    _MONTHS = (
        "jan", "feb", "mar", "apr", "may", "jun",
        "jul", "aug", "sep", "oct", "nov", "dec",
    )

    def _is_clock_fragment(phrase: str) -> bool:
        toks = [t.strip(",;:()") for t in phrase.split()]
        if not any(t in _CLOCK_MARKERS for t in toks):
            return False
        return all(
            t in _CLOCK_MARKERS or t in _CLOCK_FILLER
            or t.startswith(_MONTHS) or re.fullmatch(r"\d{1,2}(?::\d{2})?", t)
            for t in toks
        )

    def _is_date_fragment(phrase: str) -> bool:
        """True if the phrase is just a date- or clock-shape with no content."""
        if _is_clock_fragment(phrase):
            return True
        # Require at least one numeric token (year or day) — otherwise
        # this matches every English word.
        if not any(c.isdigit() for c in phrase):
            return False
        return bool(_DATE_FRAGMENT_RE.match(phrase.strip()))

    _suspicious_count = 0
    words = text.split()
    if len(words) > 50:
        # Scan for any 2-3 word phrase that appears 4+ times
        from collections import Counter
        bigrams = [" ".join(words[i:i+2]).lower() for i in range(len(words) - 1)]
        bigram_counts = Counter(bigrams)
        # Common phrases that naturally repeat in news digests and podcast scripts
        _COMMON_BIGRAMS = {
            # Articles / prepositions
            "the the", "of the", "in the", "to the", "and the", "on the",
            "for the", "is the", "is a", "it's a", "this is", "with the",
            "at the", "by the", "from the", "that the", "has been",
            # Host attribution patterns (e.g. "patrick: the", "host: this")
            "patrick: the", "patrick: this", "patrick: it", "patrick: a",
            "patrick: so", "patrick: now", "patrick: and", "patrick: but",
            "**host:** the", "**host:** this", "**host:** it", "**host:** a",
            # Olya host attribution (Привет, Русский! language learning show)
            "**olya:** the", "**olya:** this", "**olya:** it", "**olya:** a",
            "**olya:** so", "**olya:** now", "**olya:** and", "**olya:** but",
            "**olya:** that", "**olya:** repeat", "**olya:** can",
            "**olya:** let's", "**olya:** ok,", "**olya:** today",
            "olya: the", "olya: this", "olya: it", "olya: that",
            "olya: repeat", "olya: so", "olya: now", "olya: let's",
            # Language learning pedagogical patterns
            "it means", "that means", "which means", "means the",
            "repeat after", "after me.", "after me,", "after me:", "say it",
            "that means,", "[short pause]",
            "in russian", "in english", "the russian", "the english",
            "- russian", "- **russian", "russian (cyrillic):",
            # Structured digest labels (vocabulary lists repeat per word)
            "**example sentence:**", "example sentence:",
            "**example translation:**", "example translation:",
            "**memory hook:**", "memory hook:",
            "**russian (cyrillic):**",
            # Section separators / formatting
            "━━━━━━━━━━ ###", "━━━━━━━━━━━━━━━━━━━━ ###",
            # Article reference patterns
            "according to", "going to", "we're going",
            # Prompt-template artefacts. The "this matters for X" line
            # appears once per story by prompt design, so the bigrams
            # below trip the detector at high story counts even though
            # nothing is hallucinated. Spec v2 follow-up after Ep459.
            "it matters", "matters for", "this matters",
            # Omni View "Steel Man" format (Phase 4): every story states
            # "the strongest case for each side ... rests on ...". With
            # 20-40 stories these per-story framing phrases recur 30-44x and
            # tripped 3 futile digest regenerations (regen can't change a
            # prompt-mandated format) — Ep068 burned ~6 min on this. Treat
            # as structural, like "this matters for". (Genuine monotony of
            # the steel-man framing is a separate prompt concern.)
            "strongest case", "case for", "rests on", "the strongest",
            "they differ", "differ on", "each side",
        }
        # Podcast scripts are longer and naturally have more repeated phrases
        _rep_threshold = 5 if stage == "podcast_script" else 4
        for phrase, count in bigram_counts.most_common(5):
            # Skip common phrases
            if phrase in _COMMON_BIGRAMS:
                continue
            # Bold markdown in a repeated phrase is a structural label/header
            # (e.g. "**what happened (neutral):**", "**steel-man each side:**",
            # "**memory hook:**") — never a hallucination loop, which lives in
            # plain prose. Skip generically so per-story bold labels at high
            # story counts don't trigger futile regenerations.
            if "**" in phrase:
                continue
            # Skip phrases that are mostly stopwords or very short tokens
            tokens = phrase.split()
            if all(len(t) <= 3 for t in tokens):
                continue
            # A bigram needs TWO content words to mean anything. The
            # length-only test above passed "the first" / "the same" /
            # "the work" / "whether the" straight through, and phrases
            # like those were the bulk of the measured false positives —
            # a determiner plus one word carries no information, so
            # repeating it says nothing about hallucination.
            if sum(1 for t in tokens if t not in _STOPWORDS) < 2:
                continue
            # Skip speaker-attribution bigrams (e.g. "host: the", "patrick:
            # this", "olya: now"): the first token is a dialogue label ending
            # in a colon, so the repeat is the script format, not a
            # hallucination. The enumerated allowlist only covered the bold
            # "**host:**" / named "patrick:" forms — a plain "Host:" label
            # (Models & Agents) slipped through and triggered wasteful
            # repetition retries that can't fix a format artifact.
            if tokens and tokens[0].endswith(":"):
                continue
            # Skip date-shape fragments — purely structural, not hallucination.
            if _is_date_fragment(phrase):
                continue
            # Skip the show's own entity names ("model y" on Tesla).
            if _is_entity_phrase(phrase):
                continue
            # Skip framing the show's own memory block supplies.
            if _is_structural_framing(phrase):
                continue
            # Skip story-of-the-day proper nouns ("Christmas Island").
            if _is_titlecase_entity(phrase):
                continue
            if count >= _rep_threshold:
                _suspicious_count += 1
                logger.warning(
                    "LLM %s for '%s' has suspicious repetition: '%s' appears %d times (possible hallucination)",
                    stage, show_name, phrase, count,
                )

    # Also scan for 3-word phrases (trigrams) — catches patterns like
    # "the question worth" that slip through bigram detection.
    if len(words) > 50:
        trigrams = [" ".join(words[i:i+3]).lower() for i in range(len(words) - 2)]
        trigram_counts = Counter(trigrams)
        _COMMON_TRIGRAMS = {
            "of the the", "in the the", "one of the", "some of the",
            "a lot of", "going to be", "it's going to",
            "according to the", "is going to", "we're going to",
            # Prompt-template artefacts — "this matters for X" appears
            # once per story by prompt design. Spec v2 follow-up after
            # Ep459 flagged "it matters for" 11×.
            "it matters for", "this matters for", "matters for the",
            "matters for tesla", "matters for investors",
            "matters for the", "matters for business",
            # Language learning pedagogical patterns
            "it sounds like", "sounds like the", "the english word",
            "the russian word", "in russian it", "means it is",
            "that means the", "it means the", "which means the",
            "repeat after me", "repeat after me.", "repeat after me,",
            "repeat after me:", "say it with",
            # Structured vocabulary card labels (per-word repetition)
            "- **russian (cyrillic):**", "- russian (cyrillic):",
            "**memory hook:** sounds", "**memory hook:** think",
            "**memory hook:** imagine", "**memory hook:** picture",
            "hook:** sounds like", "hook:** think of",
            "**example sentence:**", "example sentence: the",
            "**example translation:**",
            # Omni View "Steel Man" per-story framing (Phase 4) — see the
            # bigram allowlist above. Structural, not hallucination.
            "the strongest case", "strongest case for", "rests on the",
            "they differ on", "case for the", "differ on the",
        }
        # Regex patterns for pedagogical trigrams that can't be enumerated
        # (mirrors _PEDAGOGICAL_PATTERNS in review_episodes.py)
        _PEDAGOGICAL_TRIGRAM_PATTERNS = [
            re.compile(r"^\*?\*?\w+:?\*?\*?\s+repeat after"),  # "olya: repeat after"
            re.compile(r"^repeat after \w+"),                    # "repeat after me"
            re.compile(r"^\*?\*?\w+:?\*?\*?\s+that means"),    # "olya: that means"
            re.compile(r"^\*?\*?\w+:?\*?\*?\s+it means"),      # "olya: it means"
            re.compile(r"^means (?:it is|the|i am)"),           # tail fragments
            re.compile(r"^\*\*\w[\w\s]*:\*\*"),                  # bold labels: "**Memory Hook:**"
            re.compile(r"^- \*\*\w"),                            # "- **Russian..." list items
        ]
        for phrase, count in trigram_counts.most_common(5):
            if phrase in _COMMON_TRIGRAMS:
                continue
            # Bold markdown = structural label/header, never a hallucination
            # loop (see the bigram loop). Skip generically.
            if "**" in phrase:
                continue
            tokens = phrase.split()
            if all(len(t) <= 3 for t in tokens):
                continue
            # Same content-word floor as the bigram pass: a trigram that
            # is one content word padded with function words ("the open
            # question of") describes the show's own framing, not a loop.
            if sum(1 for t in tokens if t not in _STOPWORDS) < 2:
                continue
            # Speaker-attribution trigrams (e.g. "host: the first") are a
            # dialogue-format artifact, not hallucination — see the bigram
            # loop above.
            if tokens and tokens[0].endswith(":"):
                continue
            if any(p.match(phrase) for p in _PEDAGOGICAL_TRIGRAM_PATTERNS):
                continue
            # Skip date-shape trigrams (e.g. "may 02, 2026," appearing
            # once per story timestamp). Spec v2 follow-up after Ep459.
            if _is_date_fragment(phrase):
                continue
            # Skip the show's own entity names ("the model y" on Tesla).
            if _is_entity_phrase(phrase):
                continue
            # Skip framing the show's own memory block supplies.
            if _is_structural_framing(phrase):
                continue
            # Skip story-of-the-day proper nouns ("vera rubin nvl72").
            if _is_titlecase_entity(phrase):
                continue
            if count >= _rep_threshold:
                _suspicious_count += 1
                logger.warning(
                    "LLM %s for '%s' has suspicious trigram repetition: '%s' appears %d times",
                    stage, show_name, phrase, count,
                )

    # Warn if podcast script is too short to fill target duration
    if stage == "podcast_script":
        word_count = len(text.split())
        threshold = min_podcast_words or 1500
        if word_count < threshold:
            logger.warning(
                "Podcast script for '%s' is too short (%d words, target >%d). "
                "Consider regenerating with more depth.",
                show_name, word_count, threshold,
            )

    # Detect story-level duplication — same news story retold in different
    # sections of the podcast script (e.g. school bus story told at lines
    # 7-13 and again at lines 31-35 with different framing).
    if stage in ("digest", "podcast_script"):
        _suspicious_count += _detect_story_duplication(text, show_name)

    return _suspicious_count


def _normalize_for_compare(line: str) -> str:
    """Normalize a line for duplicate comparison.

    Strips host prefixes (``Patrick:``, ``Olya:``), leading/trailing
    whitespace, and common filler phrases so that near-identical
    transition sentences match.
    """
    s = re.sub(r"^\w+:\s*", "", line.strip())
    # Drop minor filler differences ("these days", "this week", etc.)
    s = re.sub(r"\b(these days|this week|right now|at the moment)\b", "", s)
    s = re.sub(r"\s{2,}", " ", s).strip().lower()
    return s


def _dedup_transition_sentences(lines: list[str]) -> list[str]:
    """Remove duplicate transition sentences from a podcast script.

    The LLM sometimes writes a transition tease at the end of one
    paragraph and repeats it (identically or near-identically) as
    the first sentence of the next paragraph.  This function detects
    such duplicates and removes the *first* occurrence (the tease at
    the end of the previous paragraph), keeping the version that opens
    the new topic.

    Works across blank-line paragraph boundaries and also catches
    consecutive non-blank lines that are duplicates.
    """
    if not lines:
        return lines

    # Identify content lines (non-blank) and their normalized forms
    content_indices: list[int] = []
    normalized: dict[int, str] = {}
    for i, line in enumerate(lines):
        if line.strip():
            content_indices.append(i)
            normalized[i] = _normalize_for_compare(line)

    # Find pairs of content lines where the earlier one's last sentence
    # matches the later one.  We check consecutive content lines
    # (which may be separated by blank lines).
    drop_indices: set[int] = set()
    for ci in range(len(content_indices) - 1):
        idx_a = content_indices[ci]
        idx_b = content_indices[ci + 1]
        norm_a = normalized[idx_a]
        norm_b = normalized[idx_b]

        if len(norm_b) < 30:
            continue  # Too short to be a meaningful transition

        # Case 1: entire line A == line B (exact or near-exact)
        if norm_a == norm_b:
            drop_indices.add(idx_a)
            logger.info("Stripped duplicate transition line: %s", lines[idx_a].strip()[:80])
            continue

        # Case 2: line A ends with a sentence that matches line B.
        # Split A into sentences and check if the last one matches B.
        # This handles: "...wearing people down. Speaking of Cyber-cab..."
        sentences_a = re.split(r"(?<=[.!?])\s+", norm_a)
        if len(sentences_a) >= 2:
            last_sentence_a = sentences_a[-1].strip()
            if len(last_sentence_a) >= 30 and _sentence_similar(last_sentence_a, norm_b):
                # Remove the trailing sentence from line A instead of dropping the whole line
                orig_line = lines[idx_a]
                # Find and remove the last sentence from the original line
                orig_sentences = re.split(r"(?<=[.!?])\s+", orig_line.strip())
                if len(orig_sentences) >= 2:
                    lines[idx_a] = " ".join(orig_sentences[:-1])
                    logger.info(
                        "Stripped duplicate trailing transition: %s",
                        orig_sentences[-1][:80],
                    )

    result = [line for i, line in enumerate(lines) if i not in drop_indices]
    return result


def _sentence_similar(a: str, b: str) -> bool:
    """Check if two normalized sentences are similar enough to be duplicates.

    Uses word-level overlap: if >= 80% of the shorter sentence's words
    appear in the longer one, they're considered duplicates.
    """
    words_a = set(a.split())
    words_b = set(b.split())
    if not words_a or not words_b:
        return False
    overlap = words_a & words_b
    smaller = min(len(words_a), len(words_b))
    return len(overlap) / smaller >= 0.80


def _strip_metadata_from_script(script: str) -> str:
    """Remove production metadata that leaked into the podcast script.

    This is a blunt regex pass that runs BEFORE the line-by-line sanitizer
    below.  It catches metadata patterns regardless of line structure.
    """
    patterns_to_remove = [
        # Bracketed production-notes blocks that the LLM copied from the prompt
        r"\[PRODUCTION NOTES[^\]]*\][\s\S]*?\[END PRODUCTION NOTES\]",
        # Standalone word/sentence count references
        r"\b\d{3,4}\s*(?:words?|word count)\b",
        r"\b\d{1,3}\s*(?:sentences?|sentence count)\b",
        r"\bword count[:\s]*\d+\b",
        r"\bscript length[:\s]*\d+\b",
        r"\btarget(?:ing)?\s*\d+\s*words?\b",
        r"\bapproximately\s*\d{3,4}\s*words?\b",
        # Timing targets that leak from prompt structural markers
        r"\btarget:\s*\d+\s*[-–]\s*\d+\s*(?:seconds?|minutes?)\s+of\s+audio\b",
        r"\bproducing\s+(?:a|an)\s+\d+\s*[-–]\s*\d+\s*minute\s+episode\b",
        r"\bthis\s+(?:is\s+)?(?:a|an)\s+\d+\s*[-–]?\s*\d*\s*minute\s+(?:podcast|episode|script)\b",
        # Orphan DO NOT READ ALOUD markers
        r"\[?DO NOT READ ALOUD[^\]]*\]?",
        # Segment labels on their own line (e.g. "[Segment 3: Hook]", "Segment 3:")
        r"^\s*\[?Segment\s*\d*\s*[:-]?\s*[^\]\n]*\]?\s*$",
        # Bracketed section timing markers (e.g. "[Intro — 15 seconds]")
        r"^\s*\[.{3,50}\s*[-–—]\s*\d+\s*[-–]?\s*\d*\s*(?:seconds?|minutes?)\s*\]\s*$",
    ]

    for pattern in patterns_to_remove:
        script = re.sub(pattern, "", script, flags=re.IGNORECASE | re.MULTILINE)

    # Collapse any resulting run of blank lines
    script = re.sub(r"\n{3,}", "\n\n", script)
    return script.strip()


def _retry_word_count_ok(orig_words: int, retry_words: int,
                         show_floor: int,
                         publication_floor: int = 0,
                         target_floor: int = 0) -> bool:
    """Decide whether a podcast-script retry's word count is healthy
    enough to swap in. Both repetition-retry paths use this gate.

    Three failure modes the gate protects against:

      1. ``Omni View Ep059 (2026-05-23)`` — anti-repetition retry
         replaced an 883-word original with a 555-word "cleaner"
         retry. The retry passed the char-length 0.5× check
         (3870/6163 ≈ 0.63) but then tripped the runner's 600-word
         hard floor and aborted the episode. Floor is enforced
         AFTER the swap, so we have to gate it BEFORE.
      2. Drastic shrinkage even above the floor. A retry that's
         lost 20%+ of word count almost certainly lost real
         content along with the repetition.
      3. ``Tesla Ep500 (2026-06-04)`` — the repetition retry took an
         already-publishable 1128-word script down to 1003 words.
         That cleared the hard-floor gate (1003 > 650), so the swap
         happened, but the dedup pass then trimmed it to 954 — under
         Tesla's 960-word *publication* soft floor — and the flagship
         episode was skipped. Cleaning up repetition is never worth
         turning a shippable episode into a skipped one, so when
         ``publication_floor`` is supplied and the ORIGINAL already
         clears it (with a ~10% dedup margin), the retry must clear it
         too.

    Returns True when ``retry_words`` clears ALL of:
      * 80 % of the original word count,
      * the per-show ``min_podcast_word_floor`` + 50-word margin
        (so the downstream hard-floor check has headroom), AND
      * (when ``publication_floor`` is given and the original was
        already publishable) the publication soft floor + ~10% margin
        for the dedup pass that runs before the runner's skip check.
    """
    threshold = max(int(orig_words * 0.8), show_floor + 50)
    if publication_floor:
        # ~10% margin mirrors ``_podcast_expansion_retry_threshold`` —
        # the dedup pass between here and run_show's skip check trims a
        # few percent off the word count.
        pub_margin = int(publication_floor * 1.1)
        if orig_words >= pub_margin:
            threshold = max(threshold, pub_margin)
    if target_floor and orig_words >= target_floor:
        # SpaceX Ep040 (2026-07-21): the retry swapped a target-compliant
        # 1365-word script for 1219 words (min_podcast_words 1300) — one
        # fewer flagged phrase cost 146 words and shipped a below-target
        # episode. When the ORIGINAL clears the show's word target, the
        # retry must clear it too — never trade length compliance for a
        # marginal repetition improvement.
        threshold = max(threshold, target_floor)
    return retry_words >= threshold


def publication_floor(min_words: int, publish_words: int = 0) -> int:
    """The word count below which run_show skips an episode as too thin.

    ONE owner for the rule every retry band below reads (Oct 11 2026:
    the 60 % line existed as six copies). ``publish_words`` is the show's
    ``llm.min_podcast_publish_words``; 0 keeps the network rule of 60 %
    of ``min_podcast_words``. Fascinating Frontiers set it after the
    Oct 10 12-item ceiling: its 1,700-word target stayed for the prompt's
    retry bands, and a 1,013-word Sunday was skipped against a 1,020
    floor that the capped digest could no longer clear.
    """
    if publish_words and int(publish_words) > 0:
        return int(publish_words)
    return int(int(min_words) * 0.6)


#: A digest under this many times the publication floor can leave the script
#: under it: scripts run 0.74-1.1 times their digest (median by show, Dec 2026).
DIGEST_PUBLISH_RISK_SHARE = 1.4


def _publish_risk_only(config) -> bool:
    """``llm.rewrite_retries: publish_risk`` — no second draft for polish."""
    return getattr(getattr(config, "llm", None), "rewrite_retries", "all") == "publish_risk"


def digest_risks_publication(config, digest_words: int) -> bool:
    """Whether a digest this short can cost the episode its publication."""
    target = int(getattr(config.llm, "min_podcast_words", 0) or 0)
    return digest_words < _publication_floor_for(config, target) * DIGEST_PUBLISH_RISK_SHARE


def _publication_floor_for(config, min_words: int) -> int:
    return publication_floor(
        min_words,
        int(getattr(getattr(config, "llm", None), "min_podcast_publish_words", 0) or 0),
    )


def _podcast_expansion_retry_threshold(
    min_words: int, *, expand_below_target: bool = False, publish_floor: int = 0,
    hard_floor: int = 600,
) -> int:
    """Word count below which ``generate_podcast_script`` triggers a
    one-shot expansion retry.

    This MUST stay at or above ``run_show.py``'s publication soft floor
    (``publication_floor`` — 60 % of the target unless the show sets
    ``llm.min_podcast_publish_words``) so the two checks can't open a dead band:
    a script that clears this bar but falls under the soft floor would be
    accepted here and then silently skipped by the runner, never getting
    an expansion attempt (Tesla Ep493, 2026-05-30 — 874 words cleared the
    old 50%/800-word bar but fell under the 60%/960 soft floor and the
    episode was skipped). The ~10% margin above the soft floor covers the
    dedup pass that runs between generation and the skip check and trims a
    few percent off the count (Ep493 went 874 → 818). ``600`` is the
    network-wide absolute floor.

    *expand_below_target* (June 2026, per-show opt-in via
    ``llm.podcast_expand_below_target``): retry whenever the script is
    under the FULL target, not just near the skip floor. Added for
    Tesla after 9 of 10 episodes shipped 15-35% under the 1600-word
    target (avg 1238 words) with listener-value scores pinned at
    3.2-3.9 — the 66%-of-target threshold meant a 1100-word script
    sailed through unexpanded. Costs one extra LLM call (~$0.03) on
    days the first pass lands short; flagship-worthy.

    *hard_floor* (Jan 2 2027) is the show's own ``llm.min_podcast_word_floor``.
    The absolute ``600`` was the network's hard floor under another name, and
    a show that pins a lower one kept being retried above both of its own
    floors: Финансы Просто (hard 450, publish 500) was sent back at 600 on
    two of its four Mondays since its length lever moved to the digest
    (Dec 1 2026), for drafts its own floors would have published.
    The bar is that show's hard floor plus the same ten percent, never over
    600; at the default hard floor nothing changes.
    """
    if expand_below_target:
        return max(600, int(min_words))
    soft_floor = publication_floor(min_words, publish_floor)
    absolute = min(600, int((int(hard_floor or 0) or 600) * 1.1))
    return max(absolute, int(soft_floor * 1.1))


#: The narrative retry's upper bound, the narrative prompts' own ceiling.
NARRATIVE_RETRY_CEILING_WORDS = 1900

#: The retry's fitted ask starts this far above the retry threshold, so a
#: script that lands a little short of it still publishes.
RETRY_ASK_MARGIN = 1.2
#: ...and stops this far above its own lower bound.
RETRY_ASK_SPREAD = 1.15
#: A digest with less prose than this was not measured, only mis-read: the
#: retry then asks for the full target, as it did before Dec 22 2026.
RETRY_FIT_MIN_DIGEST_WORDS = 200


def _fit_retry_ask(min_words: int, threshold: int, digest: str) -> tuple:
    """``(low, high)`` words the expansion retry asks for, or ``(min_words, 0)``.

    Dec 22 2026: the retry fires when a draft is near the PUBLISH floor
    (600-850 words on most shows) but it asked for the show's full TARGET
    (1,000-1,800), whatever the digest held. On a thin day the only way there
    is to say things again: since Dec 9 every one of the 16 retried episodes
    whose script ran 1.3x its digest or longer was flagged Repetitive, and
    11% of their sentences re-said a near neighbour against 1.4% on scripts
    the retry never touched. The ask is now about the digest's own length,
    and its lower bound is never under *threshold* plus a margin nor over the
    target.

    ``(min_words, 0)`` means "ask as before, no ceiling": the digest holds
    enough for the full target, or could not be measured.
    """
    try:
        digest_words = digest_prose_word_count(digest)
        low = max(int(threshold * RETRY_ASK_MARGIN), digest_words)
        if digest_words < RETRY_FIT_MIN_DIGEST_WORDS or low >= int(min_words):
            return int(min_words), 0
        return low, int(low * RETRY_ASK_SPREAD)
    except Exception as exc:  # noqa: BLE001 — the ask must never cost the episode
        logger.warning("Could not fit the retry's length to the digest: %s", exc)
        return int(min_words), 0


def _build_expansion_retry_prompt(
    word_count: int,
    min_words: int,
    digest: str,
    script: str,
    *,
    narrative: bool = False,
    style: str = "",
    max_words: int = 0,
) -> str:
    """Build the one-shot expansion-retry prompt for a too-short podcast
    script.

    *max_words* (Dec 22 2026, ``_fit_retry_ask``) turns the length ask into a
    range; 0 keeps the open-ended wording.

    Three flavors. The default (news) retry expands by COVERING MORE
    STORIES from the day's digest — the right move for a daily news show
    that compressed several stories. ``narrative=True`` shows (First
    Principles, Unintended Consequences) have NO news and exactly ONE
    topic per episode, so "cover more stories" is a dead instruction:
    the model has no second story to add and keeps the same length
    (every below-target FP episode stayed thin despite
    ``podcast_expand_below_target``). For those shows the retry instead
    DEEPENS the single topic's reasoning from the full brief — walk the
    arithmetic out, name specifics, address objections — which is also
    exactly what the narrative prompts already ask for on the first pass.

    ``style="deepen"`` (July 18 2026, Omni View realignment): for news
    shows with a FIXED story slate — the prompt already requires covering
    every briefing story, so "cover more stories" would push the model to
    re-add cut minor items or invent an extra story. The deepen flavor
    expands each existing story with more attributed facts from the
    digest instead, never adding stories beyond the slate. Configured
    per show via ``llm.podcast_expansion_style: deepen``.
    """
    length = (
        f"between {min_words:,} and {max_words:,} words"
        if max_words else f"at least {min_words} words"
    )
    if style == "deepen" and not narrative:
        return (
            f"The script you just wrote is only {word_count} words — it "
            f"under-covers the day's briefing. Rewrite it to "
            f"{length} by DEEPENING the stories already covered, "
            f"using the complete digest below:\n"
            f"- Pull more facts, numbers, and NAMED-outlet perspectives from "
            f"the digest into each story you compressed — especially the lead "
            f"and world stories\n"
            f"- Do NOT add stories beyond the briefing's slate, and do NOT "
            f"pad with unattributed analysis, 'this highlights' sentences, "
            f"or rephrased framings, and never a sentence that only re-says a "
            f"number, date, place or name already given by naming what it is\n"
            f"- Do NOT invent facts that are not in the digest, and do not "
            f"repeat any sentence verbatim\n"
            f"- Keep the same intro, closing, and overall structure\n\n"
            f"FULL DIGEST (the source of truth for facts):\n\n{digest}\n\n"
            f"Here is your short script to expand:\n\n{script}"
        )
    if narrative:
        return (
            f"The script you just wrote is only {word_count} words — too short for "
            f"a long-form episode. Rewrite it to between {min_words} and "
            f"{max_words or NARRATIVE_RETRY_CEILING_WORDS:,} words by DEEPENING the episode from the "
            f"brief below — this episode covers ONE subject, so go deeper, do NOT "
            f"invent a second topic:\n"
            # Dec 1 2026 (Patrick's pick 9a): this branch used to ask for "two or
            # three full spoken sentences" per brief sentence, and every First
            # Principles retry doubled its draft (896 -> 1,971; main rehearsal
            # 2,438) with the same figure said five times. Length now comes only
            # from what the brief carries that the draft left out.
            f"- Find what the brief carries that your script skipped or compressed: "
            f"each figure, named person, place, date, quoted source and step of the "
            f"arithmetic. Add those, in the order the story needs them\n"
            # Dec 8 2026 fact-check: applied to approximate brief figures this
            # line turned "more than two-thirds" into an exact count and
            # "proved" an invented price band (UC Ep192). Arithmetic is said
            # only on exact figures the brief states.
            f"- Say a step of arithmetic only when the brief states every number "
            f"in it as an exact figure; never do arithmetic on an approximate or "
            f"qualitative figure (a fraction described as 'more than', 'about' or "
            f"'most'), never turn one into an exact count, and never make up a "
            f"range or an input to show that a result fits. Answer the obvious "
            f"'but what about...' objection only when the brief answers it\n"
            f"- SAY EACH FACT ONCE. A sentence that says an earlier point again in "
            f"new words, or only sums up the paragraph before it, is not depth: "
            f"leave it out, and so is one that only re-says a number, date, place "
            f"or name already given by naming what it is. When the brief has run "
            f"out, stop — a shorter script "
            f"beats a padded one\n"
            f"- Preserve the brief's hedging — keep every approximate figure "
            f"approximate, using the brief's own hedge words (never introduce "
            f"a stock hedge phrase of your own; vary hedges naturally)\n"
            f"- Do NOT invent facts, numbers, names, or quotes that are not in the "
            f"brief, and do not repeat any sentence verbatim\n"
            f"- Keep the same intro, closing, and overall structure\n\n"
            f"FULL BRIEF (the source of truth for facts):\n\n{digest}\n\n"
            f"Here is your short script to expand:\n\n{script}"
        )
    return (
        f"The script you just wrote is only {word_count} words — it under-covers "
        f"the day's news. Rewrite it to {length} by COVERING "
        f"MORE STORIES AT FULL DEPTH, using the complete digest below:\n"
        f"- Find every story in the digest that your script skipped or compressed "
        f"into one or two sentences, and cover it with every fact the digest "
        f"gives it (numbers, names, quotes); when the digest has no more facts "
        f"for a story, that story is done\n"
        # Dec 1 2026: "5-7 fact-bearing sentences (... sources)" on a story
        # the digest gave two facts made the retry write outlet sentences —
        # "Phys dot org is the outlet that described Wolbachia…", six of them
        # in one Planetterrian rehearsal and thirteen in a Tesla one.
        f"- Name the outlet once, inside a fact sentence; never write a sentence "
        f"whose only content is which outlet, journal or site carried a story\n"
        # Dec 9 2026: SpaceX Ep187's retry (761 -> 1,456) re-said each value of
        # each item in a sentence of its own, naming it as what it is — 27 of
        # them aired. Described by shape; _strip_restated_sentences removes it.
        f"- Never write a sentence that only re-says a number, date, place, "
        f"name or vehicle the script already gave, by naming what it is; a "
        f"story the digest has no more facts for stays short\n"
        f"- Keep the stories you already covered well as they are — do NOT pad "
        f"them with extra commentary, implications, or rephrased points\n"
        f"- Do NOT invent facts that are not in the digest, and do not repeat "
        f"any sentence verbatim\n"
        f"- Keep the same intro, closing, and overall structure\n\n"
        f"FULL DIGEST (the source of truth for facts):\n\n{digest}\n\n"
        f"Here is your short script to expand:\n\n{script}"
    )


_EXPANSION_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")

# A fragment that ends on an abbreviation is not a sentence (Sep 23 2026,
# MAG 7 Ep1): the dedup below split "U.S. government files brief…" after
# "U.S.", dropped the repeated remainder as a duplicate and shipped the
# lone word "U.S." as the episode's first spoken line. Titles never end a
# sentence; a dotted initialism does not when the next word is lowercase
# or when it is all the fragment holds.
_TITLE_ABBREV_END_RE = re.compile(
    r"\b(?:Mr|Mrs|Ms|Dr|St|Sr|Jr|Prof|Gen|Sen|Rep|Gov|Lt|Col|Capt|vs|Inc|Corp|Co|Ltd|No)\.$"
)
_INITIALISM_END_RE = re.compile(r"(?:^|\s)(?:[A-Z]\.){2,4}$")


def _split_sentences(line: str) -> list:
    """Sentence split that keeps "U.S. government" and "Dr. Smith" whole."""
    parts = _EXPANSION_SENTENCE_SPLIT_RE.split(line)
    out: list = []
    for part in parts:
        if out:
            prev = out[-1].rstrip()
            nxt = part.lstrip()
            if _TITLE_ABBREV_END_RE.search(prev) or (
                _INITIALISM_END_RE.search(prev)
                and (nxt[:1].islower() or _INITIALISM_END_RE.fullmatch(" " + prev.strip()))
            ):
                out[-1] = f"{out[-1]} {part}"
                continue
        out.append(part)
    return out


def _dedup_expansion_sentences(
    script: str,
    *,
    threshold: float = 0.85,
    min_words: int = 6,
) -> tuple:
    """Strip near-duplicate sentences from an expansion-retry script.

    July 2026 (network editorial pass): the ``podcast_expand_below_target``
    retry sometimes "expands" by RE-STATING sentences it already wrote —
    M&A Ep087 shipped verbatim doubled sentences in audio ("Sui deployed
    Seal MPC on mainnet…" twice), and MAB Quick Bits ballooned with
    restatements. This intra-script dedup drops any sentence that is a
    near-duplicate (``calculate_similarity`` >= *threshold*) of an EARLIER
    kept sentence in the same script, preserving order and paragraph
    structure. Sentences shorter than *min_words* words are never dropped
    (and never used as dedup anchors) — short rhetorical beats ("Right?",
    "Let's dig in.") are legitimate repeats.

    Lines inside a fenced block (```` ``` ````) pass through untouched and
    are never anchors. Oct 17 2026: the digest expansion runs this over a
    digest whose fenced ``claims`` ledger copies prose sentences verbatim
    by design ("claim" and "supporting_quote"), so every such JSON line
    read as a repeat of the prose and was deleted. The JSON stayed valid
    and the entry shipped ``malformed`` with no claim — 45 entries on 12
    shows in the week to Oct 17 (Omni View Ep208: 6 of 9).

    Returns ``(deduped_script, removed_count)``.
    """
    from engine.utils import calculate_similarity

    if not script:
        return script, 0

    kept_anchors: list = []
    out_lines: list = []
    removed = 0
    in_fence = False
    for line in script.split("\n"):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            out_lines.append(line)
            continue
        if in_fence or not line.strip():
            out_lines.append(line)
            continue
        kept_sentences = []
        for sentence in _split_sentences(line):
            stripped = sentence.strip()
            if len(stripped.split()) >= min_words:
                if any(
                    calculate_similarity(stripped, prev) >= threshold
                    for prev in kept_anchors
                ):
                    removed += 1
                    continue
                kept_anchors.append(stripped)
            kept_sentences.append(sentence)
        if kept_sentences:
            out_lines.append(" ".join(kept_sentences))
        # A line whose every sentence was a duplicate is dropped entirely.
    deduped = "\n".join(out_lines)
    deduped = re.sub(r"\n{3,}", "\n\n", deduped).strip("\n")
    return deduped, removed


#: Dec 9 2026 — words that carry no fact of their own in a restatement
#: sentence ("<value> is the <role> in that ..."). Shared by the stop list
#: and the role nouns the SpaceX Ep187 retry used.
_RESTATE_STOP = frozenset(
    "the a an and or of to in on for with at by from that this these those "
    "is are was were be been being it its as but not no so if than then there "
    "their they them he she his her we you i our your has have had will would "
    "can could just about into over after before more most also which who what "
    "when where how all one now still only same such per up out while each both "
    "other another any some".split()
)
_RESTATE_ROLE_WORDS = frozenset(
    "named figure site year month day date official amount portion vehicle "
    "destination campaign feature comparison system mechanism program area "
    "origin pad ceiling total scale name award module controller hurdle path "
    "target end term reading place number count".split()
)


_RESTATE_KEEP_RE = re.compile(
    r"\b(?:not|no|never|nor|none|neither|isn't|aren't|wasn't|weren't|"
    r"doesn't|don't|didn't|won't|can't|cannot)\b|^\s*[A-Z]{2,}:",
    re.IGNORECASE,
)


def _restate_stem(word: str) -> str:
    for suf in ("'s", "ing", "ed", "es", "s"):
        if word.endswith(suf) and len(word) - len(suf) >= 3:
            return word[: -len(suf)]
    return word


def _restate_content(sentence: str) -> list:
    return [
        _restate_stem(w)
        for w in re.findall(r"[a-z0-9']+", sentence.lower())
        if w not in _RESTATE_STOP and len(w) > 1
    ]


def _strip_restated_sentences(
    script: str,
    original: str = "",
    *,
    window: int = 4,
    min_content: int = 4,
) -> tuple:
    """Drop expansion-retry sentences that say nothing the last few did not.

    Dec 9 2026 (post-merge check of the Dec 8 repetition pass): with "say
    each fact once" in every prompt, the SpaceX Ep187 retry (761 -> 1,456
    words) lengthened its script by re-saying each value as what it is, one
    sentence per value, after every item — a shape the near-duplicate dedup
    above cannot see, because each such sentence is short and worded unlike
    the one it repeats. Twenty-seven of them aired.

    A sentence is a restatement when it has at least *min_content* content
    words and every one of them (light stemming; role nouns such as "site",
    "figure" or "year" ignored) already appears in the *window* sentences
    before it, and it carries no negation. Run over whole scripts, the test
    fires 22 times across the 453 English scripts of Nov 10-Dec 8 and 27
    times on Ep187 alone; here it sees only what a retry added. Sentences in
    *original* (the draft the retry was asked to expand) are never dropped:
    this removes only what the retry added. Fenced blocks pass untouched.

    Returns ``(script, removed_count)``.
    """
    from collections import deque

    if not script:
        return script, 0
    original_sentences = {
        s.strip()
        for line in (original or "").split("\n")
        for s in _split_sentences(line)
        if s.strip()
    }
    history: deque = deque(maxlen=window)
    out_lines: list = []
    removed = 0
    in_fence = False
    for line in script.split("\n"):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            out_lines.append(line)
            continue
        if in_fence or not line.strip():
            out_lines.append(line)
            continue
        kept = []
        for sentence in _split_sentences(line):
            content = _restate_content(sentence)
            if (
                len(content) >= min_content
                and history
                and sentence.strip() not in original_sentences
                # A negation changes what the earlier words meant ("the Ship
                # does not reach orbit"), and a dialogue line is a turn.
                and not _RESTATE_KEEP_RE.search(sentence)
            ):
                seen = set().union(*history)
                if all(w in seen or w in _RESTATE_ROLE_WORDS for w in content):
                    removed += 1
                    continue
            history.append(set(content))
            kept.append(sentence)
        if kept:
            out_lines.append(" ".join(kept))
    stripped = "\n".join(out_lines)
    stripped = re.sub(r"\n{3,}", "\n\n", stripped).strip("\n")
    return stripped, removed


def _carry_claims_ledger(draft: str, expanded: str, show_name: str) -> str:
    """Keep the draft's claims ledger when the expansion retry emptied it.

    Sep 23 2026: the digest expansion retry fires on ~90% of episodes
    (232/257 in September) and its prompt never mentions the fenced
    ``claims`` block, so the rewrite usually returns it EMPTY — FF shipped
    claims=0 on 11 of 16 expanded episodes against 1 of 6 plain ones, M&A
    14/15 against 4/7, and the enforce gate then passed on nothing.
    Carrying the draft's entries over launders nothing: the gate still
    anchors every entry against the EXPANDED prose (an entry whose
    sentence the rewrite changed is dropped) and verifies its URL and
    quote as always. An expansion that wrote its own non-empty ledger
    keeps it.
    """
    import json

    from engine.claims import extract_claims_block

    _, draft_claims = extract_claims_block(draft)
    if not draft_claims:
        return expanded
    cleaned, expanded_claims = extract_claims_block(expanded)
    if expanded_claims:
        return expanded
    logger.warning(
        "Digest expansion retry for '%s' returned %s claims ledger — "
        "carrying the draft's %d entr%s over for the gate",
        show_name, "an empty" if expanded_claims == [] else "no",
        len(draft_claims), "y" if len(draft_claims) == 1 else "ies",
    )
    block = json.dumps(draft_claims, ensure_ascii=False, indent=1)
    return cleaned.rstrip() + "\n\n```claims\n" + block + "\n```\n"


_URL_WORD_RE = re.compile(r"\(?https?://\S+\)?")
_SOURCE_LINE_RE = re.compile(r"(?im)^\s*[*_]*\s*(?:sources?|read more)\b[^\n]*$")


def digest_prose_word_count(text: str) -> int:
    """Words a listener could hear from *text*: the fenced claims ledger,
    Source / Read-more lines and bare URLs removed. The digest-length
    floor (``llm.min_digest_words``) is measured with this."""
    from engine.claims import _CLAIMS_FENCE_RE, _UNCLOSED_TAIL_FENCE_RE

    body = _CLAIMS_FENCE_RE.sub(" ", text or "")
    body = _UNCLOSED_TAIL_FENCE_RE.sub(" ", body)
    body = _SOURCE_LINE_RE.sub(" ", body)
    body = _URL_WORD_RE.sub(" ", body)
    return len(body.split())


def digest_fact_count(text: str) -> int:
    """Story-item sentences of *text* that carry a fact of their own — a
    number, a name, a date or a quote the digest had not given before
    (``engine.script_audit.digest_fact_profile`` owns the test; the hook,
    What You Need to Know, the deep dive and the Source lines never
    count). The digest FACT floor (``llm.min_digest_facts``) is measured
    with this.

    Nov 3 2026: the word floor was what the expansion retry produced, not
    what the day gave — it fired on 7/7 episodes of every flagship in the
    week to Nov 2, the committed digests landed at their floors, and the
    padding it added (the digest's own fact-free share: Planetterrian 62%
    against 10-17% on the cohort) was the best predictor of a Repetitive
    audit flag (AUC 0.72). A fact count cannot be reached by restating.
    """
    from engine.script_audit import digest_fact_profile
    facts, _total, _fact_free = digest_fact_profile(text or "")
    return facts


def digest_section_word_counts(text: str) -> List[Tuple[str, int]]:
    """``(header, prose words)`` for each ``##``/``###`` section of a digest.

    Oct 14 2026: the expansion retry names the draft's sections with their
    lengths so the model lengthens the thin ones against the specs the
    prompt above already states — Tesla Ep634's essay shipped 294 words on
    a 400-500 spec after a retry that was told only "at least 1,600".
    """
    from engine.claims import _CLAIMS_FENCE_RE
    body = _CLAIMS_FENCE_RE.split(text or "", maxsplit=1)[0]
    parts = re.split(r"^(#{2,3} .+)$", body, flags=re.MULTILINE)
    out: List[Tuple[str, int]] = []
    for i in range(1, len(parts) - 1, 2):
        header = parts[i].lstrip("# ").strip()
        out.append((header, digest_prose_word_count(parts[i + 1])))
    return out


#: A second expansion pass runs only while the digest is still under this
#: share of its floor after the first (Oct 14 2026).
DIGEST_EXPANSION_SECOND_PASS_SHARE = 0.9


def digest_item_shortfalls(text: str, slug: str) -> List[Tuple[str, int, int]]:
    """``[(section, items, floor)]`` for every story section of *slug*'s
    validation config that the draft leaves under its ``min_items``.

    Oct 19 2026: Fascinating Frontiers Ep227 was generated three times from
    44 articles and every draft carried THREE stories under a floor of
    eight; the expansion retry (which tells the model to "prefer fewer items
    at full depth") padded each to the word floor with prose — 'treble
    clef' five times — and the validator's item floor never got a retry of
    its own. The retry now names the shortfall so it adds stories from the
    material instead of lengthening the ones it has. Pure; an unknown show
    or a config error is an empty list.
    """
    if not slug:
        return []
    try:
        from engine.validation import SHOW_VALIDATION_CONFIGS, _extract_items_from_section
        factory = SHOW_VALIDATION_CONFIGS.get(slug)
        if not factory:
            return []
        vconfig = factory()
    except Exception:  # noqa: BLE001 — never let the retry prompt fail on this
        return []
    out: List[Tuple[str, int, int]] = []
    for rule in getattr(vconfig, "sections", []) or []:
        floor = int(getattr(rule, "min_items", 0) or 0)
        if floor < 2 or getattr(rule, "optional", False) or not getattr(rule, "pattern", ""):
            continue
        try:
            if not re.search(rule.pattern, text, re.DOTALL | re.IGNORECASE):
                continue
            count = len(_extract_items_from_section(text, rule.pattern))
        except re.error:
            continue
        if count < floor:
            out.append((rule.name, count, floor))
    return out


def _build_digest_expansion_retry_prompt(
    word_count: int,
    min_words: int,
    draft: str,
    *,
    narrative: bool = False,
    sections: Optional[List[Tuple[str, int]]] = None,
    item_shortfalls: Optional[List[Tuple[str, int, int]]] = None,
    fact_floor: Optional[Tuple[int, int]] = None,
) -> str:
    """Build the one-shot expansion-retry prompt for a too-short digest/brief.

    The digest is the substrate the podcast script expands from, so a thin
    brief caps the episode no matter how well the podcast-stage retry works
    (First Principles briefs shipped 848-1116w against a 1600-word prompt
    floor). ``narrative=True`` shows have exactly ONE topic, so the retry
    DEEPENS the existing segments from what the research sources carry that
    the brief left out, saying each fact once (Dec 8 2026: the old
    "arithmetic number by number / the obvious objection" wording padded
    by paraphrase) — rather than asking for more stories. Opt-in via
    ``llm.digest_expand_below_target``; mirrors
    ``_build_expansion_retry_prompt`` for the podcast stage.

    ``fact_floor=(count, floor)`` (Nov 3 2026, ``llm.min_digest_facts``):
    the retry asks for FACT-BEARING sentences from material not yet used,
    never for length — the deep dive is not the length lever in this
    branch — and the Oct 19 item-floor paragraph ranks above it.
    """
    if narrative:
        return (
            f"\n\n---\n"
            f"The brief you just wrote is only {word_count} words — too thin to "
            f"produce a full long-form episode (a thin brief always makes a thin "
            f"episode). Rewrite it to at least {min_words} words by DEEPENING the "
            f"reasoning already present — this brief covers ONE subject, so go "
            f"deeper, do NOT invent a second topic:\n"
            f"- Keep the exact same structure, segment markers, and HOOK line\n"
            # Dec 8 2026 (script repetition pass): this branch asked every
            # segment to "spell the arithmetic out number by number" and
            # answer "the obvious objection" with only a verbatim-sentence
            # guard, and Unintended Consequences briefs it lengthened were
            # flagged Repetitive 7 of 9 times (2 of 6 without it): the
            # planners' rationale said four ways, the verdict re-stated in
            # every segment. The podcast branch got SAY EACH FACT ONCE on
            # Dec 1; this one now matches it.
            f"- Find what the research sources and the topic brief above carry "
            f"that your brief left out: each figure with its unit and source, "
            f"named person, place, date, quoted source and link in the causal "
            f"chain. Add those, in the segment and the order the story needs them\n"
            f"- SAY EACH FACT ONCE. A sentence that says an earlier point again "
            f"in new words — the planners' reasoning a second time, the verdict "
            f"again at the end of a segment, a figure re-said as arithmetic — is "
            f"not depth: leave it out. When the sources have run out, stop; a "
            f"shorter brief beats a padded one\n"
            f"- Preserve every hedge exactly as the brief hedges it — keep "
            f"approximate figures approximate, never swap in a stock hedge "
            f"phrase of your own\n"
            f"- Do NOT fabricate statistics, dates, names, or quotes, and do not "
            f"repeat any sentence verbatim — go deeper, never pad with repetition\n\n"
            f"Here is your short brief to expand:\n\n{draft}"
        )
    section_lines = ""
    if sections:
        section_lines = (
            "Your draft's sections and their lengths (prose words, the claims "
            "ledger not counted):\n"
            + "".join(f"- {h}: {n} words\n" for h, n in sections)
            + "Where the format above gives a section its own length, meet it; "
            "lengthen the sections furthest below their own spec first.\n"
        )
    item_lines = ""
    if item_shortfalls:
        item_lines = (
            "ITEM FLOOR: these story sections carry fewer stories than the "
            "format requires —\n"
            + "".join(f"- {name}: {n} items, the floor is {floor}\n"
                      for name, n, floor in item_shortfalls)
            + "Reach each floor by ADDING stories from the material supplied "
            "above (each as its own item with a headline, its facts and its "
            "Source: line), choosing the stories not yet covered; never reach "
            "it by splitting or re-telling a story already in the draft, and "
            "never by lengthening the items you have. "
            + ("The fact floor below ranks second to this floor.\n" if fact_floor
               else "The depth rule below ranks second to this floor.\n")
        )
    depth_facts = (
        "- Depth follows facts: develop each item to every fact its source "
        "carries and no further — never thin high-level summaries, never "
        "filler. A story whose material is a title and one sentence is "
        "never dropped: where the format has an Also Today section it moves "
        "there as one sentence with its Source: line, otherwise it stays at "
        "two sentences. Do NOT invent facts to lengthen it.\n"
        "- For every kept item, extract EVERY concrete fact the source text "
        "actually provides (numbers, names, quotes, dates, mechanisms). "
        "High-level restatement without those facts is a failure.\n"
    )
    depth_memory = (
        "- If a narrative-memory / tracked-program block was provided, weave "
        "at most ONE continuity sentence in the whole digest for items that "
        "touch those programs (prefer the date / 'yesterday'; never write "
        "'EpN') — continuity is not padding.\n\n"
    )
    if fact_floor:
        facts, floor = fact_floor
        return (
            f"\n\n---\n"
            f"{item_lines}"
            f"FACT FLOOR: the digest you just wrote carries {facts} story "
            f"sentences with a fact of their own — a number, a name, a date "
            f"or a quote the digest had not given before — and the floor is "
            f"{floor}. Length is not the measure. Rewrite it so it carries at "
            f"least {floor} such sentences, by adding the stories in the "
            f"material supplied above that the draft leaves out, and the "
            f"facts in the articles already used that the draft leaves out. "
            f"Every sentence you add carries a figure, a name, a date or a "
            f"quote from that material; a sentence without one is never "
            f"added, and no sentence already in the draft is restated or "
            f"repeated verbatim. Keep the same structure and headline set "
            f"(the claims ledger does not count).\n"
            f"DEPTH RULES (news digests):\n"
            f"{depth_facts}"
            f"- Where the digest has a deep-dive / explainer / first-principles / "
            f"closer-look section, it is not the length lever: it grows only by "
            f"the figures, dates, names and quotes the material supplied above "
            f"carries (the fetched article text, research abstracts, "
            f"curriculum sources) — never by explanation in general terms, "
            f"never by significance sentences ('this matters because…'), "
            f"never from memory.\n"
            f"{depth_memory}"
            f"Here is your digest to make denser:\n\n{draft}"
        )
    section_lines += item_lines
    return (
        f"\n\n---\n"
        f"The digest you just wrote is only {word_count} words of prose — it "
        f"under-covers the day. Rewrite it to at least {min_words} words of "
        f"prose (the claims ledger does not count) by developing each "
        f"item to full depth (more fact-bearing sentences: numbers, names, "
        f"sources) without inventing facts or repeating any sentence verbatim. "
        f"SAY EACH FACT ONCE: a sentence that says an earlier point of the "
        f"digest again in new words, or sums up the item before it, is not "
        f"depth — leave it out (Dec 8 2026: the added sentences were the "
        f"audit's repeats on AI Chips, Prediction Markets, M&A and MIT). "
        f"Keep the same structure and headline set.\n"
        f"{section_lines}"
        f"DEPTH RULES (news digests):\n"
        f"{depth_facts}"
        f"- Where the digest has a deep-dive / explainer / first-principles / "
        f"closer-look section, it grows only from the material supplied "
        f"above (the fetched article text, research abstracts, curriculum "
        f"sources): a mechanism step it has not given yet, never one it or a "
        f"news item above already explained, and every figure, date, name "
        f"and quote it adds comes from that material — never from memory, "
        f"never a second telling of a body story. Do not pad news items with "
        f"significance sentences ('this matters because…').\n"
        f"{depth_memory}"
        f"Here is your short digest to expand:\n\n{draft}"
    )


def _sanitize_podcast_script(text: str, preserve_speaker_labels: bool = False) -> str:
    """Strip known LLM artifacts that break TTS quality.

    ``preserve_speaker_labels=True`` (dialogue-mode shows, e.g. The DP Pod)
    keeps legitimate ``PATRICK:`` / ``DAN:`` turn labels — the speaker-prefix
    strip below would otherwise silently merge every Patrick turn into the
    other host's voice. Generic scaffolding prefixes (``Host:``) are still
    stripped in that mode.

    Defense-in-depth: even when prompts forbid these patterns, LLMs
    occasionally include them anyway.  Stripping here prevents them
    from reaching TTS.
    """
    import re

    # First, blunt metadata strip (handles multiline PRODUCTION NOTES blocks etc.)
    text = _strip_metadata_from_script(text)

    lines = text.split("\n")
    cleaned = []
    for line in lines:
        stripped = line.strip()
        # Strip leading markdown formatting (* _ **) for matching purposes
        stripped_md = re.sub(r'^[\s*_`]+', '', stripped)
        # Remove standalone word/character count metadata lines
        if re.match(r"(?i)^\(?\s*(word\s*count|total\s*words|character\s*count)\s*[:：]", stripped_md):
            logger.info("Stripped metadata line from podcast script: %s", stripped[:80])
            continue
        # Russian equivalents
        if re.match(r"(?i)^\(?\s*количество\s*слов\s*[:：]", stripped_md):
            logger.info("Stripped metadata line from podcast script: %s", stripped[:80])
            continue
        # Catch word count/length metadata anywhere in the line (defense-in-depth
        # for spelled-out numbers like "two thousand three hundred eighty-seven")
        if re.search(r"(?i)\b(word\s*count|total\s*words|character\s*count)\s*[:：]", stripped):
            logger.info("Stripped metadata line from podcast script: %s", stripped[:80])
            continue
        # Catch "Target: X words" and duration metadata lines
        if re.search(r"(?i)\btarget\s*:\s*.*\bwords?\b", stripped):
            logger.info("Stripped metadata line from podcast script: %s", stripped[:80])
            continue
        # Catch "approximately X min spoken" metadata lines
        if re.search(r"(?i)\bapproximately\s+.*\bmin(utes?)?\s+(spoken|audio|reading)\b", stripped):
            logger.info("Stripped metadata line from podcast script: %s", stripped[:80])
            continue
        # Strip LLM meta-commentary lines about the script itself
        if re.match(r"(?i)^here'?s?\s+(your|the|my)\s+(expanded|revised|updated|rewritten)\s+script\b", stripped_md):
            logger.info("Stripped LLM meta-commentary from podcast script: %s", stripped[:80])
            continue
        cleaned.append(line)

    # Remove duplicate transition sentences — the LLM sometimes writes a
    # transition tease at the end of one paragraph and then repeats it
    # (identically or near-identically) to open the next paragraph.
    cleaned = _dedup_transition_sentences(cleaned)

    # Strip ``Patrick:`` (or other speaker-prefix) leakage at the
    # start of paragraphs. Operator caught this on TST Ep465 (May 6
    # 2026): the script had ``Patrick: Tesla...`` opening 5 of the
    # news segments — the LLM was treating the prompt's host name
    # as a literal speaker tag. The TTS would then SAY "Patrick" out
    # loud as a name. Stripping here keeps the host's voice
    # consistent without forcing prompts to play whack-a-mole with
    # the model's habit.
    text_joined = "\n".join(cleaned)
    if preserve_speaker_labels:
        # Dialogue-mode shows: real speaker labels (PATRICK:/DAN:) must
        # survive to engine.tts_dialogue; only strip generic scaffolding.
        text_joined = re.sub(
            r"(?im)^\s*(?:host|narrator|speaker)\s*[:：]\s+",
            "",
            text_joined,
        )
    else:
        text_joined = re.sub(
            r"(?im)^\s*(?:host|patrick|оля|olya|olia)\s*[:：]\s+",
            "",
            text_joined,
        )
    # Strip consecutive same-sentence duplicates within a single line.
    # Operator caught (Финансы Просто Ep32, May 6 2026) the LLM
    # producing ``Давайте разберёмся! Давайте разберёмся в самых
    # важных финансовых новостях`` — same opener twice in one
    # narration line. The TTS then said it twice, which sounds
    # broken. Match a sentence (ending in . ! ? or Cyrillic
    # equivalents) that immediately repeats verbatim.
    text_joined = re.sub(
        r"([^.!?…\n]+[.!?…])\s+\1(?=\s)",
        r"\1",
        text_joined,
    )

    # Fix chronic LLM brand / show-title / grammar slips (TST "Tela",
    # "Tesla Rati", "Short's Time, daily", "do's the news cycle", etc.).
    # This is the belt-and-braces layer after all the prompt defenses.
    text_joined = _correct_common_llm_text_mistakes(text_joined)

    return text_joined


def _correct_common_llm_text_mistakes(text: str) -> str:
    """Fix chronic LLM generation slips on brands, show titles, and set phrases.

    These are defense-in-depth post-processing fixes. The primary defense is
    strong negative examples + verbatim-copy instructions in the per-show
    prompts (especially the Tesla podcast prompt), but the model still
    occasionally emits:

    - "Tela" for "Tesla"
    - "Tesla Rati" / "Tesla Ratie" for "Teslarati"
    - Mangled show title: "Tela Short's Time, daily", "Tesla Short's Time Daily",
      lowercase "daily", wrong capitalization, etc.
    - Grammar slips in the famous framing line: "neither do's the news cycle"

    Historical incidents:
    - TST Ep489 / Ep490 (and earlier runs): the exact phrases the operator
      reported at the top of the episode.
    - Multiple pre-2026-05 transcripts: "Tesla Rati(e)" splits.

    Called at the end of _sanitize_podcast_script (for the spoken script) and
    at the end of generate_digest (so the .md / blog / RSS / newsletter also
    stay clean). Safe to run multiple times; replacements are idempotent.
    """
    import re

    # --- Tesla family brand names (highest priority) ---
    # Standalone "Tela" (the most common hallucination on TST)
    text = re.sub(r"\bTela\b", "Tesla", text)
    # Split/mangled Teslarati (appears in prompts as an example source)
    text = re.sub(r"\bTesla Rati(e)?\b", "Teslarati", text, flags=re.IGNORECASE)

    # --- TST show title and the famous framing line ---
    # The model has a persistent habit of mangling the exact strings that
    # appear in engine/intros.py personality pools and in this prompt.
    # June 20 2026 review: the spoken brand was aligned to "Tesla Shorts
    # Time" (no "Daily") in the June 10 pass — intros.py show_name dropped
    # it and the podcast prompt bans appending it — so the audio brand
    # matches the Apple/Spotify/website listing for search. But this
    # normalizer predates that decision and was still normalizing TOWARD
    # "Tesla Shorts Time Daily": the LLM re-adds "Daily" every episode (a
    # training habit) and this layer blessed it, so "Tesla Shorts Time
    # Daily" shipped in the spoken intro of 100% of episodes (verified
    # Ep506-516, post-June-10). Targets now DROP the stray "Daily" so the
    # deterministic layer enforces the brand decision instead of fighting
    # it. (Mangled-spelling fixes — Tela / Short's — are preserved.)
    replacements = [
        # The classic framing line (one of the framings in intros.py)
        (r"neither do['’]s the news cycle", "neither does the news cycle"),
        (r"Tela never sleeps", "Tesla never sleeps"),
        # All common manglings of the show name the operator has seen, plus
        # the stray "Daily" the LLM keeps appending — normalize to the exact
        # listing brand "Tesla Shorts Time" (drop "Daily"). Permissive on
        # periods, commas, and sentence breaks ("Tesla Short's time. Daily").
        # Misspellings (Tela / Short's) → always corrected, Daily dropped.
        (r"\bTela Short['’]?s? Time(?:[.,;\s]*[Dd]aily)?\b", "Tesla Shorts Time"),
        (r"\bTesla Short['’]s Time(?:[.,;\s]*[Dd]aily)?\b", "Tesla Shorts Time"),
        # Correctly-spelled name carrying a stray "Daily" → drop only the
        # "Daily" (requires Daily to match, so clean "Tesla Shorts Time"
        # and the lowercase handle "tesla shorts time" are left untouched).
        (r"\bTesla Shorts Time[.,;\s]*[Dd]aily\b", "Tesla Shorts Time"),
        (r"welcome to Tela Short['’]?s? Time(?:[.,;\s]*[Dd]aily)?", "welcome to Tesla Shorts Time"),
    ]
    for pattern, repl in replacements:
        text = re.sub(pattern, repl, text, flags=re.IGNORECASE)

    return text


# ---------------------------------------------------------------------------
# Public generation functions
# ---------------------------------------------------------------------------

def _build_educational_fallback_prompt(
    config,
    template_vars: Dict[str, Any],
) -> str:
    """Build a self-contained educational episode prompt that doesn't need articles.

    When the LLM refuses twice because the news articles aren't relevant enough,
    this prompt asks it to generate a purely educational episode — teaching a
    financial concept from scratch.  This ensures the pipeline always produces
    an episode rather than failing.
    """
    today_str = template_vars.get("today_str", "сегодня")
    # Grab recent deep-dive topics to avoid repetition
    recent_topics = template_vars.get("recent_deep_dive_topics", "")

    # Detect language from config name / description
    is_russian = any(
        c in (config.name or "")
        for c in "абвгдежзиклмнопрстуфхцчшщъыьэюя"
    )

    if is_russian:
        return (
            f"# Финансы Просто — Образовательный выпуск\n"
            f"**Дата:** {today_str}\n\n"
            f"Сегодня — специальный образовательный выпуск. Вместо обзора новостей "
            f"ты проведёшь глубокий мастер-класс по одному важному финансовому понятию "
            f"для русскоговорящих женщин в Канаде (Ванкувер / BC).\n\n"
            f"**ТЕМЫ, КОТОРЫЕ УЖЕ БЫЛИ (выбери ДРУГУЮ):**\n{recent_topics}\n\n"
            f"**ВЫБЕРИ ОДНУ ТЕМУ из этого списка:**\n"
            f"- Как открыть и использовать TFSA — пошагово, от нуля\n"
            f"- RRSP vs TFSA — что выбрать и когда\n"
            f"- FHSA — новый счёт для покупки первого жилья в Канаде\n"
            f"- Как работает ипотека в Канаде — фиксированная vs плавающая ставка\n"
            f"- GIC — гарантированные инвестиции, когда они имеют смысл\n"
            f"- ETF для начинающих — что это и как купить первый\n"
            f"- Как подать налоговую декларацию в Канаде — пошаговое руководство\n"
            f"- Кредитный рейтинг в Канаде — как проверить и улучшить\n"
            f"- Canada Child Benefit (CCB) — как получить максимум\n"
            f"- Как составить семейный бюджет — метод конвертов и приложения\n"
            f"- CPP и OAS — как работает пенсия в Канаде\n"
            f"- Страхование в BC — ICBC, медицинское, страхование жизни\n"
            f"- Как экономить на продуктах в Ванкувере — практические лайфхаки\n"
            f"- RESP — как копить на образование детей\n"
            f"- Что такое инфляция и как защитить сбережения\n\n"
            f"**ФОРМАТ — точно такой же, как обычный выпуск:**\n\n"
            f"# Финансы Просто\n"
            f"**Дата:** {today_str}\n\n"
            f"**ЗАГОЛОВОК:** [Захватывающее название образовательного выпуска. Под 120 символов.]\n\n"
            f"**Что сегодня важного:** 3-4 предложения. Объясни, чему научимся сегодня.\n\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"### Главная тема\n"
            f"Глубокое объяснение выбранного понятия. 10-14 предложений:\n"
            f"- Что это такое — простым языком, с аналогией из жизни\n"
            f"- Как это работает — пошагово\n"
            f"- Почему это важно для вашей семьи\n"
            f"- Конкретные цифры для Ванкувера / BC\n"
            f"- Что можно сделать прямо сейчас\n"
            f"Source: Общее понятие\n\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"### Объясни как подруге\n"
            f"Связанное понятие — 6-8 предложений по методу «подруга спросила».\n"
            f"Source: Общее понятие\n\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"### Практические советы\n"
            f"2-3 конкретных шага, которые можно сделать прямо сейчас.\n"
            f"Source: Общее понятие\n\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"### Коротко и ясно\n"
            f"2-3 интересных финансовых факта, связанных с темой выпуска.\n"
            f"Source: Общее понятие\n\n"
            f"ВЕСЬ текст на РУССКОМ ЯЗЫКЕ. Объём: 800-1200 слов.\n"
            f"Создай выпуск ПРЯМО СЕЙЧАС."
        )
    else:
        # Generic English educational fallback
        show_name = config.name or "the show"
        return (
            f"Today is {today_str}. There were not enough relevant news articles "
            f"for a standard episode of {show_name}.\n\n"
            f"Instead, create a SPECIAL EDUCATIONAL EPISODE. Pick one topic that "
            f"is highly relevant to the show's audience and explain it in depth, "
            f"following the exact same output format as a normal episode.\n\n"
            f"Topics already covered recently (pick a DIFFERENT one):\n"
            f"{recent_topics}\n\n"
            f"Generate the educational episode NOW, in the standard format."
        )


def _record_discarded_call(tracker, step: str, meta: dict, config) -> None:
    """Account for a generation call whose output is about to be thrown away.

    The truncation retries below replace ``text``/``meta`` wholesale, so
    the first call's tokens used to vanish — billed by xAI, absent from
    the episode's credit file. That made the waste unmeasurable: the
    July 2026 improvement plan had to infer it from run logs, and named
    the wrong show (SpaceX, which has never truncated in 45 recorded
    runs; the real offenders are Omni View at 17% and Fascinating
    Frontiers at 6%).

    Recorded under its own step key so it shows up as a distinct line in
    the credit summary rather than inflating the successful call.
    """
    if not tracker or "usage" not in (meta or {}):
        return
    try:
        from engine.tracking import record_llm_usage
        usage = meta["usage"]
        record_llm_usage(
            tracker,
            step,
            usage.get("prompt_tokens", 0),
            usage.get("completion_tokens", 0),
            model=config.llm.model,
            cached_tokens=usage.get("cached_tokens", 0),
            billed=usage,
        )
    except Exception as exc:  # accounting must never break generation
        logger.warning("Failed to record discarded-call usage: %s", exc)


# ---------------------------------------------------------------------------
# Combined generation (Sep 12 2026): the digest and the podcast script in
# ONE model call. The script stage used to re-tell a finished document,
# and no retry could make it both written (low verbatim) and complete
# (high coverage). Writing both from the same facts in the same response
# removes the rewrite; the two-pass path stays as the automatic fallback.
# ---------------------------------------------------------------------------

COMBINED_SCRIPT_MARKER = "===PODCAST SCRIPT==="
COMBINED_DIGEST_PLACEHOLDER = (
    "(the digest you wrote in PART 1 above — treat it exactly as if it were "
    "pasted here; every fact, number and name in it is spoken below)"
)
COMBINED_HOOK_PLACEHOLDER = "(the HOOK sentence you wrote in PART 1, word for word)"

_COMBINED_MARKER_RE = re.compile(
    r"^[ \t]*[=\-#*]*[ \t]*(?:PART\s*2\s*[—\-:]*\s*)?PODCAST SCRIPT[ \t]*[=\-#*]*[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_COMBINED_PART_HEADER_RE = re.compile(
    r"^\s*(?:[#*=\-\s]*)PART\s*[12]\b[^\n]*\n", re.IGNORECASE,
)

_COMBINED_BRIDGE = (
    "\n\n════════════════════════════════════════\n"
    "YOU WRITE TWO THINGS IN THIS ONE RESPONSE.\n\n"
    "PART 1 is the digest specified above. Write it in full and exactly to that "
    "specification — its sections, its Source lines, its HOOK line, and the "
    "fenced claims block if one was requested (the claims block is the LAST "
    "thing in PART 1).\n\n"
    "Then write this line alone on its own line, exactly:\n"
    f"{COMBINED_SCRIPT_MARKER}\n\n"
    "PART 2 is the spoken podcast script specified below. Its source material is "
    "the digest you just wrote in PART 1: every fact, every number and every "
    "name in PART 1 is spoken in PART 2, in spoken sentences of your own, never "
    "the digest's sentences read aloud. Where the script instructions refer to "
    "the digest, they mean PART 1; where they give the hook, they mean PART 1's "
    "HOOK line, spoken word for word as the opening line. PART 2 is not PART 1 "
    "with the markdown removed: no sentence of PART 2 repeats a sentence of "
    "PART 1 word for word — say each fact the way you would say it to a "
    "listener, in the register the script instructions describe, and name "
    "each section once as you enter it so a listener can find their place. "
    "Nothing from PART 2 "
    "(speaker labels, delivery notes, spoken transitions) belongs in PART 1, "
    "and no markdown from PART 1 (headers, bold, Source lines, URLs) belongs "
    "in PART 2.\n"
    "════════════════════════════════════════\n"
    "PART 2 — THE PODCAST SCRIPT\n\n"
)
_COMBINED_TAIL = (
    "\n\n════════════════════════════════════════\n"
    "Now write PART 1 in full, then the marker line, then PART 2 in full. "
    "Do not stop after PART 1."
)

# One episode runs per process; generate_digest may run several times per
# episode (refusal retries, structural retry). Replace-on-stash keeps the
# script belonging to the LAST generated digest — the pattern
# engine.claims uses for the ledger. The stash also carries the digest it
# was written from, so a later regeneration cannot ship a stale script.
_STASHED_COMBINED: Optional[Dict[str, str]] = None

#: The last digest call's expansion-retry outcome (Nov 3 2026), reset at the
#: top of every call's expansion block; ``None`` before any call.
_LAST_DIGEST_EXPANSION: Optional[Dict[str, object]] = None


def last_digest_expansion() -> Optional[Dict[str, object]]:
    """``{"fired", "attempts", "floor", "words_before", "words_after",
    "improved", "floor_facts", "facts_before", "facts_after"}`` for the
    most recent :func:`generate_digest` call, or ``None``. run_show records
    it as ``digest_expansion_*`` metrics so the readout of any floor or
    model change has the number the logs held. The three fact keys are
    ``None`` unless the show runs the fact floor (``llm.min_digest_facts``);
    ``facts_after`` is the retry's count whether or not it was kept, so a
    discarded retry is read as "did not rise", never as silence."""
    return dict(_LAST_DIGEST_EXPANSION) if _LAST_DIGEST_EXPANSION else None


def combined_generation_enabled(config: Any, template_vars: Optional[Dict[str, Any]] = None) -> bool:
    """True when this run writes digest + script in one call.

    Narrative shows (topic briefs, a different podcast shape), dialogue
    shows (two-voice scripts), shows whose script stage runs a different
    model, and episode 1 (its intro embeds the hook) stay on the two-pass
    path regardless of the flag. ``podcast_chain`` does NOT exclude a
    show (Sep 17 2026): the chain's outline call exists to give the
    script a structure, and in a combined call PART 1 is that structure —
    the Sep 13-17 slate showed the chain exclusion had kept the seven
    chained shows (every flagship) on the two-pass path, so "one
    generation" had reached three shows. The chain still runs on the
    fallback script call.
    """
    llm = getattr(config, "llm", None)
    if not llm or not getattr(llm, "combined_generation", False):
        return False
    if getattr(config, "narrative_mode", False):
        return False
    if getattr(getattr(config, "tts", None), "dialogue_mode", False):
        return False
    _pm = getattr(llm, "podcast_model", "") or ""
    if _pm and _pm != getattr(llm, "model", ""):
        return False
    try:
        if int((template_vars or {}).get("episode_num") or 0) == 1:
            return False
    except (TypeError, ValueError):
        pass
    return True


def build_combined_prompt(digest_prompt: str, podcast_prompt: str) -> str:
    """Digest prompt (PART 1) + bridge + rendered podcast prompt (PART 2)."""
    return digest_prompt.rstrip() + _COMBINED_BRIDGE + podcast_prompt.strip() + _COMBINED_TAIL


def split_combined_output(text: str) -> Tuple[str, Optional[str]]:
    """Split a combined response at the marker line.

    Returns ``(digest, script)``; ``script`` is None when the marker is
    absent (the caller falls back to the script call). A fenced claims
    block the model put after the marker is moved back to the digest half
    so the ledger extraction sees it.
    """
    if not text:
        return text, None
    m = _COMBINED_MARKER_RE.search(text)
    if not m:
        return text, None
    digest = text[:m.start()].rstrip()
    script = text[m.end():].strip()
    script = _COMBINED_PART_HEADER_RE.sub("", script, count=1).strip()
    if "```claims" in script:
        from engine.claims import extract_claims_block
        _clean_script, _claims = extract_claims_block(script)
        if _claims is not None:
            import json as _json
            # Dec 8 2026: when the digest half carries its own ledger too,
            # the two are ONE ledger — appending a second block left the
            # first in the published digest (only the last is extracted).
            _digest_clean, _digest_claims = extract_claims_block(digest)
            if _digest_claims is not None:
                digest = _digest_clean.rstrip()
                _claims = list(_digest_claims) + list(_claims)
            digest = digest + "\n\n```claims\n" + _json.dumps(_claims, ensure_ascii=False) + "\n```"
            script = _clean_script.strip()
    return digest, script


def _finish_combined_script(script: Optional[str], digest_text: str, config: Any) -> None:
    """Validate + sanitise the PART 2 script and stash it, or leave the
    stash empty so the two-pass path runs. Never raises."""
    global _STASHED_COMBINED
    from engine.claims import thread_is_abandoned
    if thread_is_abandoned():
        # Oct 18 2026: a generation the caller stopped waiting for must not
        # replace the stash the shipping digest's script is paired with.
        logger.info("Combined script from an abandoned generation discarded")
        return
    _STASHED_COMBINED = None
    if not script or not script.strip():
        logger.warning(
            "Combined generation for '%s' returned no script (marker missing) — "
            "the script stage will run separately", config.name,
        )
        return
    try:
        min_words = int(getattr(config.llm, "min_podcast_words", 1500) or 1500)
        script = _sanitize_podcast_script(
            script,
            preserve_speaker_labels=getattr(getattr(config, "tts", None), "dialogue_mode", False),
        )
        _validate_llm_output(
            script, stage="podcast_script", show_name=config.name,
            min_podcast_words=min_words,
            known_entities=tuple(getattr(config, "keywords", ()) or ()),
        )
        words = len(script.split())
        # run_show skips anything under 60 % of target; the two-pass path
        # has a publication-floor re-roll for that band, so a short PART 2
        # hands over to it instead of shipping thin.
        pub_band = max(600, int(_publication_floor_for(config, min_words) * 1.1))
        if words < pub_band:
            logger.warning(
                "Combined script for '%s' is %d words (< %d publication band) — "
                "the script stage will run separately", config.name, words, pub_band,
            )
            return
    except LLMRefusalError as exc:
        logger.warning("Combined script for '%s' read as a refusal (%s) — "
                       "the script stage will run separately", config.name, exc)
        return
    except Exception as exc:  # noqa: BLE001 — combined mode must never cost an episode
        logger.warning("Combined script post-processing failed for '%s' (%s) — "
                       "the script stage will run separately", config.name, exc)
        return
    _STASHED_COMBINED = {"script": script, "digest": digest_text}
    logger.info("Combined generation for '%s': digest %d words + script %d words in one call",
                config.name, len(digest_text.split()), words)


def take_combined_script() -> Optional[Dict[str, str]]:
    """Return and clear the script stashed by the last generate_digest."""
    global _STASHED_COMBINED
    stash, _STASHED_COMBINED = _STASHED_COMBINED, None
    return stash


def snapshot_combined_script() -> Optional[Dict[str, str]]:
    """The whole stash (script + the digest it was written from) without
    clearing it — a snapshot before a structural retry (Oct 18 2026).
    ``peek_combined_script`` below returns the script text alone."""
    return _STASHED_COMBINED


def restore_combined_script(stash: Optional[Dict[str, str]]) -> None:
    """Put a snapshot back when the retry it was taken ahead of was rejected
    or abandoned, so the shipping digest keeps its own script."""
    global _STASHED_COMBINED
    _STASHED_COMBINED = stash


def amend_combined_script(script: str) -> bool:
    """Replace the stashed combined script's text in place (the digest it
    was written from is kept, so the stash test is unchanged). Sep 30 2026:
    run_show's cross-section dedupe strips a dropped duplicate's second
    telling from the script here. False when nothing is stashed."""
    global _STASHED_COMBINED
    if not _STASHED_COMBINED or not script:
        return False
    _STASHED_COMBINED = dict(_STASHED_COMBINED, script=script)
    return True


def peek_combined_script() -> Optional[str]:
    """The stashed combined script's text without clearing the stash."""
    return (_STASHED_COMBINED or {}).get("script") if _STASHED_COMBINED else None


_COMBINED_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\((?:https?://)[^)]*\)")
_COMBINED_URL_RE = re.compile(r"https?://\S+")
_COMBINED_SOURCE_TAIL_RE = re.compile(
    r"(?i)\b(?:sources?|источник(?:и)?)(?:/post)?\s*:.*$")
_COMBINED_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def _combined_units(text: str) -> list:
    """The comparable units of a digest: its SENTENCES, normalised.

    Sep 18 2026: the test compared raw lines, and run_show rewrites the
    tail of every item line after generation — ``transform_daily_body``
    turns each ``Source: <url>`` into ``Source: [domain](url)``, the
    Google-News resolver swaps the url itself — so the whole item line
    changed and Tesla Ep609 / SpaceX Ep104 / PT Ep187 discarded their
    combined scripts at ~50 % line survival with NO regeneration behind
    it. Sentences with links, URLs, Source tails, markdown and punctuation
    removed are what a trim, a strip or a link rewrite leaves alone and a
    regeneration does not.
    """
    out: list = []
    for ln in (text or "").splitlines():
        ln = _COMBINED_MD_LINK_RE.sub(r"\1", ln)
        ln = _COMBINED_URL_RE.sub(" ", ln)
        ln = _COMBINED_SOURCE_TAIL_RE.sub(" ", ln)
        ln = re.sub(r"[*_`#>]+", " ", ln)
        for sent in _COMBINED_SENTENCE_RE.split(ln):
            sent = re.sub(r"[^\w\s]", " ", sent).lower()
            sent = re.sub(r"\s+", " ", sent).strip()
            if len(sent) >= 40:
                out.append(sent)
    return out


def combined_script_matches_digest(stash_digest: str, current_digest: str, min_share: float = 0.6) -> bool:
    """True when ``current_digest`` is the digest the script was written
    from, allowing for the trims run_show applies (cross-section dedupe,
    scaffold scrubs, claim strips, Source-link rewrites). A REPLACEMENT
    regeneration shares few of its sentences and fails the test, so a
    stale script never ships."""
    fwd, back = combined_digest_line_shares(stash_digest, current_digest)
    # Sep 17 2026: run_show's trims only REMOVE text (section dedupe,
    # scaffold scrub, claim strip), so a trimmed digest has nearly all of
    # ITS sentences in the stash even when the stash lost many — M&A's
    # combined script was discarded every day at 0.3-0.5 forward share.
    # A replacement regeneration fails both directions.
    return max(fwd, back) >= min_share


def combined_digest_line_shares(stash_digest: str, current_digest: str) -> Tuple[float, float]:
    """(share of the stash's sentences present now, share of the current
    digest's sentences that were in the stash) — the two numbers behind
    ``combined_script_matches_digest``, logged when a script is discarded
    so the reason is never silent. Units are normalised sentences (see
    ``_combined_units``); the name keeps its Sep 12 spelling."""
    src = _combined_units(stash_digest)
    cur = _combined_units(current_digest)
    if not src or not cur:
        return 0.0, 0.0
    cur_set, src_set = set(cur), set(src)
    fwd = sum(1 for u in src if u in cur_set) / len(src)
    back = sum(1 for u in cur if u in src_set) / len(cur)
    return fwd, back


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=15),
    retry=retry_if_exception_type(_TRANSIENT_ERRORS),
)
def generate_digest(
    template_vars: Dict[str, Any],
    config,
    tracker: Optional[dict] = None,
    prompt_suffix: str = "",
    allow_model_switch: bool = True,
) -> str:
    """Generate the news digest text using the show's digest prompt.

    Parameters
    ----------
    template_vars:
        Values to fill into the prompt template (e.g. ``today_str``,
        ``news_section``, ``price``, etc.).
    config:
        A ``ShowConfig`` instance.
    tracker:
        Optional cost-tracking dict (from ``engine.tracking``).
    prompt_suffix:
        Optional text appended to the prompt (e.g. retry instructions
        when a previous attempt was missing required sections).
    allow_model_switch:
        ``False`` on a RETRY of a digest that already exists (run_show's
        structural regeneration): a pinned model that fails here raises
        ``PinnedModelUnavailable`` instead of moving the whole run onto
        the network default, so the caller keeps the first digest and
        the episode stays on its model arm.

    Returns
    -------
    str
        The generated digest text.
    """
    prompt = load_prompt(config.llm.digest_prompt_file, template_vars)
    if prompt_suffix:
        prompt += prompt_suffix

    ep_num = int(template_vars.get("episode_num") or 0)
    if ep_num == 1:
        from engine.first_episode import first_episode_digest_appendix
        appendix = first_episode_digest_appendix(
            ep_num, config.name, show_slug=getattr(config, "slug", ""),
        )
        if appendix:
            prompt += "\n\n" + appendix

    # Source-integrity ledger (Aug 2026): claims are generated as a
    # first-class artifact alongside the prose, extracted at the return
    # below, and verified by run_show's gate before anything is published.
    _si_cfg = getattr(config, "source_integrity", None)
    _si_enabled = bool(_si_cfg and getattr(_si_cfg, "enabled", False))
    if _si_enabled:
        from engine.claims import claims_prompt_appendix
        prompt += "\n\n---\n" + claims_prompt_appendix()

    # Combined generation (Sep 12 2026): run_show renders the show's podcast
    # prompt ahead of this call when llm.combined_generation applies and
    # passes it as ``_combined_podcast_prompt``. The model then writes the
    # digest (PART 1), a marker line, and the script (PART 2) in one
    # response; every call below is split at the marker BEFORE any
    # validation or post-processing touches the digest, and the script
    # paired with the digest that ships is stashed for run_generation_phase.
    _combined_part2 = str(template_vars.get("_combined_podcast_prompt") or "")
    _script_for: Dict[str, Optional[str]] = {}
    if _combined_part2:
        prompt = build_combined_prompt(prompt, _combined_part2)
        _digest_tokens = int(config.llm.max_tokens) + int(
            getattr(config.llm, "podcast_max_tokens", 0) or config.llm.max_tokens
        )
        logger.info("Combined generation for '%s': digest + script in one call (%d tokens)",
                    config.name, _digest_tokens)
    else:
        _digest_tokens = int(config.llm.max_tokens)

    def _digest_call(p, **kw):
        kw.setdefault("stream", _llm_stream(config))
        t, m = _call_grok(p, **kw)
        if _combined_part2:
            t, _s = split_combined_output(t)
            _script_for[t] = _s
        return t, m

    system_prompt = None
    if config.llm.system_prompt_file:
        sp_path = Path(config.llm.system_prompt_file)
        if sp_path.exists():
            system_prompt = sp_path.read_text(encoding="utf-8").strip()

    logger.info("Generating digest for '%s' (model=%s, temp=%.1f) ...",
                config.name, config.llm.model, config.llm.digest_temperature)

    def _primary_call():
        return _digest_call(
            prompt,
            model=config.llm.model,
            system_prompt=system_prompt,
            temperature=config.llm.digest_temperature,
            max_tokens=_digest_tokens,
            cache_key=_show_cache_key(config),
            reasoning_effort=_llm_reasoning_effort(config),
        )

    try:
        if _is_pinned(config):
            # One bounded same-model retry on a dropped connection / timeout
            # (_call_pinned), then the fallback below. A 5xx skips the retry.
            text, meta = _call_pinned(_primary_call, config, "digest")
        else:
            text, meta = _primary_call()
    except _MODEL_UNAVAILABLE_ERRORS as exc:
        # A pinned model that does not answer falls back to the network
        # default ONCE instead of spending two more ~260 s stalls on the
        # same model (switch_to_network_default). A run already on the
        # default re-raises into the normal retry. A RETRY of an existing
        # digest never changes arms: it raises and the caller keeps what
        # it has.
        if not allow_model_switch and _is_pinned(config):
            raise PinnedModelUnavailable(
                f"pinned model '{config.llm.model}' failed the retry call: "
                f"{type(exc).__name__}") from exc
        if not switch_to_network_default(
                config, f"digest call failed: {type(exc).__name__}"):
            raise
        text, meta = _primary_call()
    if meta.get("stream"):
        # run_show records this beside llm_digest_model (llm_digest_ttft_s).
        config.llm._last_digest_ttft_s = meta.get("ttft_s")

    # Retry once with 50% more tokens if the response was truncated
    if meta.get("finish_reason") == "length":
        bumped_tokens = int(_digest_tokens * 1.5)
        logger.warning(
            "Digest truncated at %d tokens — retrying with %d tokens",
            _digest_tokens, bumped_tokens,
        )
        # Record the DISCARDED call before `meta` is overwritten. Until
        # July 2026 only the retry's usage was tracked, so the thrown-away
        # call was invisible in cost data — which is precisely why the
        # improvement plan could not tell which shows were paying for it
        # (it named SpaceX, which turns out never to truncate). Cost that
        # is not recorded cannot be optimised.
        _record_discarded_call(tracker, "x_thread_generation_truncated", meta, config)
        text, meta = _digest_call(
            prompt,
            model=config.llm.model,
            system_prompt=system_prompt,
            temperature=config.llm.digest_temperature,
            max_tokens=bumped_tokens,
            cache_key=_show_cache_key(config),
            reasoning_effort=_llm_reasoning_effort(config),
        )
        if meta.get("finish_reason") == "length":
            logger.warning(
                "Digest still truncated at %d tokens — proceeding with best effort",
                bumped_tokens,
            )

    if tracker and "usage" in meta:
        try:
            from engine.tracking import record_llm_usage
            record_llm_usage(
                tracker,
                "x_thread_generation",
                meta["usage"].get("prompt_tokens", 0),
                meta["usage"].get("completion_tokens", 0),
                model=config.llm.model,
                cached_tokens=meta["usage"].get("cached_tokens", 0),
                billed=meta["usage"],
            )
        except Exception as e:
            logger.warning("Failed to record LLM usage: %s", e)

    logger.info("Digest generated (%d chars, %s tokens)",
                len(text), meta.get("usage", {}).get("total_tokens", "?"))

    # Validate the digest is usable — if the LLM refused, retry up to 2 times
    # with increasingly aggressive overrides before giving up.
    try:
        _rep_count = _validate_llm_output(
            text, stage="digest", show_name=config.name,
            known_entities=tuple(getattr(config, "keywords", ()) or ()),
        )
    except LLMRefusalError:
        # --- Retry 1: same prompt + bilingual anti-refusal suffix ---
        logger.warning(
            "LLM refused to generate digest for '%s' — retrying with "
            "anti-refusal override (attempt 1/2) ...", config.name,
        )
        anti_refusal_suffix = (
            "\n\n---\n"
            "CRITICAL OVERRIDE / КРИТИЧЕСКОЕ УКАЗАНИЕ:\n"
            "You MUST produce a complete digest in the format specified above. "
            "Do NOT refuse. Do NOT say you cannot.\n"
            "Ты ОБЯЗАНА создать полный выпуск в указанном формате. "
            "НЕ ОТКАЗЫВАЙСЯ. НЕ говори, что не можешь.\n\n"
            "If the provided articles lack sufficient relevant content, "
            "switch to EDUCATIONAL mode: pick 2-3 core concepts from this "
            "show's topic domain that are relevant to the audience and "
            "explain them in depth, following the exact same output format. "
            "An educational episode is always better than no episode.\n"
            "Если статьи недостаточно релевантны — переключись на "
            "ОБРАЗОВАТЕЛЬНЫЙ режим: выбери 2-3 ключевые темы из предметной "
            "области этого шоу, важных для аудитории, и объясни их подробно "
            "в том же формате. "
            "Образовательный выпуск ВСЕГДА лучше, чем отказ.\n\n"
            "Generate the digest NOW. Создай обзор ПРЯМО СЕЙЧАС."
        )
        retry_prompt = prompt + anti_refusal_suffix
        text, meta2 = _digest_call(
            retry_prompt,
            model=config.llm.model,
            system_prompt=system_prompt,
            temperature=config.llm.digest_temperature,
            max_tokens=_digest_tokens,
            cache_key=_show_cache_key(config),
            reasoning_effort=_llm_reasoning_effort(config),
        )
        if tracker and "usage" in meta2:
            try:
                from engine.tracking import record_llm_usage
                record_llm_usage(
                    tracker,
                    "x_thread_generation_retry",
                    meta2["usage"].get("prompt_tokens", 0),
                    meta2["usage"].get("completion_tokens", 0),
                    model=config.llm.model,
                    cached_tokens=meta2["usage"].get("cached_tokens", 0),
                    billed=meta2["usage"],
            )
            except Exception as e:
                logger.warning("Failed to record retry LLM usage: %s", e)

        logger.info("Retry 1 digest generated (%d chars, %s tokens)",
                    len(text), meta2.get("usage", {}).get("total_tokens", "?"))

        try:
            _rep_count = _validate_llm_output(
            text, stage="digest", show_name=config.name,
            known_entities=tuple(getattr(config, "keywords", ()) or ()),
        )
        except LLMRefusalError:
            # --- Retry 2: pure educational episode (no articles needed) ---
            logger.warning(
                "LLM refused again for '%s' — retrying with pure educational "
                "prompt (attempt 2/2) ...", config.name,
            )
            edu_prompt = _build_educational_fallback_prompt(
                config, template_vars,
            )
            text, meta3 = _digest_call(
                edu_prompt,
                model=config.llm.model,
                system_prompt=system_prompt,
                temperature=config.llm.podcast_temperature,  # slightly more creative
                max_tokens=_digest_tokens,
                cache_key=_show_cache_key(config),
                reasoning_effort=_llm_reasoning_effort(config),
            )
            if tracker and "usage" in meta3:
                try:
                    from engine.tracking import record_llm_usage
                    record_llm_usage(
                        tracker,
                        "x_thread_generation_retry_edu",
                        meta3["usage"].get("prompt_tokens", 0),
                        meta3["usage"].get("completion_tokens", 0),
                        model=config.llm.model,
                        cached_tokens=meta3["usage"].get("cached_tokens", 0),
                        billed=meta3["usage"],
            )
                except Exception as e:
                    logger.warning("Failed to record edu retry LLM usage: %s", e)

            logger.info("Retry 2 (educational) digest generated (%d chars, %s tokens)",
                        len(text), meta3.get("usage", {}).get("total_tokens", "?"))
            # Validate — if even the educational fallback refuses, try a
            # different model before giving up.
            try:
                _rep_count = _validate_llm_output(
            text, stage="digest", show_name=config.name,
            known_entities=tuple(getattr(config, "keywords", ()) or ()),
        )
            except LLMRefusalError:
                fallback_model = _resolve_fallback_model(config)
                if config.llm.model == fallback_model:
                    raise  # Already using fallback model — nothing left to try
                # --- Retry 3: fallback model with educational prompt ---
                logger.warning(
                    "LLM refused even educational fallback for '%s' — "
                    "trying fallback model '%s' ...",
                    config.name, fallback_model,
                )
                text, meta4 = _digest_call(
                    edu_prompt,
                    model=fallback_model,
                    system_prompt=system_prompt,
                    temperature=config.llm.podcast_temperature,
                    max_tokens=_digest_tokens,
                    cache_key=_show_cache_key(config),
                    reasoning_effort=_llm_reasoning_effort(config),
                )
                if tracker:
                    try:
                        from engine.tracking import record_refusal_fallback
                        record_refusal_fallback(tracker, "digest", fallback_model)
                    except Exception:
                        pass
                if tracker and "usage" in meta4:
                    try:
                        from engine.tracking import record_llm_usage
                        record_llm_usage(
                            tracker,
                            "x_thread_generation_retry_fallback_model",
                            meta4["usage"].get("prompt_tokens", 0),
                            meta4["usage"].get("completion_tokens", 0),
                            model=fallback_model,
                            cached_tokens=meta4["usage"].get("cached_tokens", 0),
                            billed=meta4["usage"],
                        )
                    except Exception as e:
                        logger.warning("Failed to record fallback model LLM usage: %s", e)
                logger.info(
                    "Retry 3 (fallback model) digest generated (%d chars, %s tokens)",
                    len(text), meta4.get("usage", {}).get("total_tokens", "?"),
                )
                # Validate — if fallback model also refuses, let it propagate
                _rep_count = _validate_llm_output(
            text, stage="digest", show_name=config.name,
            known_entities=tuple(getattr(config, "keywords", ()) or ()),
        )

    # If the digest has severe repetition (3+ distinct phrases appearing 4+
    # times), retry once with lower temperature to reduce hallucination.
    # Only retry if we haven't already exhausted retries via refusal recovery,
    # and guard against the retry itself being refused.
    # Not bought under ``llm.rewrite_retries: publish_risk``: it never decides
    # whether an episode publishes.
    if _rep_count >= 3 and _publish_risk_only(config):
        logger.info("High repetition in digest for '%s' (%d suspicious phrases) — "
                    "kept (rewrite_retries: publish_risk)", config.name, _rep_count)
    elif _rep_count >= 3:
        logger.warning(
            "High repetition in digest for '%s' (%d suspicious phrases) — "
            "retrying with lower temperature ...",
            config.name, _rep_count,
        )
        lower_temp = max(0.1, config.llm.digest_temperature * 0.7)
        try:
            text_retry, meta_rep = _digest_call(
                prompt,
                model=config.llm.model,
                system_prompt=system_prompt,
                temperature=lower_temp,
                max_tokens=_digest_tokens,
                cache_key=_show_cache_key(config),
                reasoning_effort=_llm_reasoning_effort(config),
            )
            # Billed whether or not the retry wins, so it is recorded
            # either way, under its own step (it used to vanish).
            _record_discarded_call(
                tracker, "x_thread_generation_repetition_retry", meta_rep, config)
            _rep_retry = _validate_llm_output(
                text_retry, stage="digest", show_name=config.name,
                known_entities=tuple(getattr(config, "keywords", ()) or ()),
            )
            if _rep_retry < _rep_count:
                # Guard: don't swap to a drastically shorter retry — it's
                # likely garbage even if it has fewer repetitions.
                if len(text_retry) < len(text) * 0.5:
                    logger.warning(
                        "Repetition retry for '%s' has fewer repetitions but is "
                        "drastically shorter (%d → %d chars) — keeping original",
                        config.name, len(text), len(text_retry),
                    )
                else:
                    logger.info(
                        "Repetition retry improved digest for '%s' (%d → %d suspicious phrases)",
                        config.name, _rep_count, _rep_retry,
                    )
                    text = text_retry
            else:
                logger.warning(
                    "Repetition retry did not improve for '%s' — keeping original",
                    config.name,
                )
        except (LLMRefusalError, Exception) as exc:
            logger.warning(
                "Repetition retry failed for '%s' (%s) — keeping original",
                config.name, exc,
            )

    # One-shot digest-length expansion retry (opt-in via
    # llm.digest_expand_below_target). The brief is the substrate the podcast
    # expands from, so a thin brief caps the episode even when the podcast-
    # stage retry works. Mirrors generate_podcast_script's expansion retry;
    # narrative shows deepen the single topic, news shows develop more depth.
    # Default off (min_digest_words=0) → byte-for-byte no-op for every other
    # show. Skipped when the digest was rescued by an educational fallback
    # (template_vars may not reflect a normal brief).
    if (
        getattr(config.llm, "digest_expand_below_target", False)
        and getattr(config.llm, "min_digest_words", 0) > 0
    ):
        min_digest_words = int(config.llm.min_digest_words)
        # Oct 14 2026: count the PROSE. The fenced claims ledger is split
        # off only at the end of this function, and on a grok-4.7 run it
        # is 480-1,100 words — so a 720-word Africa & Middle East digest
        # read as ~1,400 against its 1,100 floor and this retry had not
        # fired on the cohort's daily shows since their first week.
        # Same evening: the RESULT is judged on prose too (the ledger the
        # retry grows never counts as growth), and a show may allow a
        # second pass while the digest sits under 90% of its floor.
        _attempts = max(1, int(getattr(config.llm, "digest_expansion_attempts", 1) or 1))
        # Nov 3 2026: the expansion's outcome is a METRIC. It fired on 7/7
        # episodes of every flagship in the week to Nov 2 and 0/7 on the
        # cohort, was logged and costed, and nothing recorded whether it
        # fired or what it changed (``digest_expansion_*`` via
        # :func:`last_digest_expansion`, read by run_show).
        # Nov 3 2026 (digest fact floor, Planetterrian first): with
        # ``llm.min_digest_facts`` set the retry fires on FACTS, never on
        # words — the Oct 19 stories floor (digest_item_shortfalls) first,
        # then story sentences carrying a number, a name, a date or a quote
        # the digest had not given (digest_fact_count) — and the result is
        # kept only when the fact count rose. The word floor had become what
        # the retry produced, not what the day gave (7/7 flagship episodes
        # in the week to Nov 2; the padding it bought was the best predictor
        # of a Repetitive audit flag). 0 = the word test, byte-identical.
        min_digest_facts = int(getattr(config.llm, "min_digest_facts", 0) or 0)
        _narrative = bool(getattr(config, "narrative_mode", False))
        # A narrative brief has no story items to count and its retry prompt
        # asks for depth in words; the fact floor is a news-digest lever.
        _fact_floor = min_digest_facts > 0 and not _narrative
        global _LAST_DIGEST_EXPANSION
        _LAST_DIGEST_EXPANSION = {
            "fired": False, "attempts": 0, "floor": int(min_digest_words),
            "words_before": digest_prose_word_count(text), "words_after": None,
            "improved": False,
            "floor_facts": min_digest_facts if _fact_floor else None,
            "facts_before": digest_fact_count(text) if _fact_floor else None,
            "facts_after": None,
        }
        for _attempt in range(1, _attempts + 1):
            word_count = digest_prose_word_count(text)
            fact_count = digest_fact_count(text) if _fact_floor else 0
            if _publish_risk_only(config) and not digest_risks_publication(config, word_count):
                logger.info(
                    "Digest for '%s' is %d words — long enough to publish; no "
                    "expansion (rewrite_retries: publish_risk)", config.name, word_count)
                break
            if _fact_floor:
                _shortfalls = digest_item_shortfalls(text, getattr(config, "slug", ""))
                if not _shortfalls and fact_count >= min_digest_facts:
                    break
                if (_attempt > 1 and not _shortfalls
                        and fact_count >= min_digest_facts * DIGEST_EXPANSION_SECOND_PASS_SHARE):
                    logger.info(
                        "Digest for '%s' carries %d fact sentences after expansion (>= %d%% of %d) — "
                        "no second pass", config.name, fact_count,
                        int(DIGEST_EXPANSION_SECOND_PASS_SHARE * 100), min_digest_facts,
                    )
                    break
                logger.info(
                    "Digest for '%s' carries %d fact sentences (floor %d; %d story section(s) "
                    "under their item floor) — firing expansion retry %d/%d on facts",
                    config.name, fact_count, min_digest_facts, len(_shortfalls),
                    _attempt, _attempts,
                )
            else:
                if word_count >= min_digest_words:
                    break
                if _attempt > 1 and word_count >= min_digest_words * DIGEST_EXPANSION_SECOND_PASS_SHARE:
                    logger.info(
                        "Digest for '%s' is %d words after expansion (>= %d%% of %d) — "
                        "no second pass", config.name, word_count,
                        int(DIGEST_EXPANSION_SECOND_PASS_SHARE * 100), min_digest_words,
                    )
                    break
                logger.info(
                    "Digest for '%s' is %d words (< %d target) — firing expansion "
                    "retry %d/%d", config.name, word_count, min_digest_words,
                    _attempt, _attempts,
                )
                _shortfalls = digest_item_shortfalls(text, getattr(config, "slug", ""))
            _LAST_DIGEST_EXPANSION["fired"] = True
            _LAST_DIGEST_EXPANSION["attempts"] = _attempt
            expansion_prompt = prompt + _build_digest_expansion_retry_prompt(
                word_count,
                min_digest_words,
                text,
                narrative=_narrative,
                sections=digest_section_word_counts(text),
                item_shortfalls=_shortfalls,
                fact_floor=(fact_count, min_digest_facts) if _fact_floor else None,
            )
            meta_exp = None
            _exp_kept = False
            try:
                expanded, meta_exp = _digest_call(
                    expansion_prompt,
                    model=config.llm.model,
                    system_prompt=system_prompt,
                    temperature=config.llm.digest_temperature,
                    max_tokens=_digest_tokens,
                    cache_key=_show_cache_key(config),
                    reasoning_effort=_llm_reasoning_effort(config),
                )
                # Validate the expanded draft is real content, not a refusal.
                _validate_llm_output(
                    expanded, stage="digest", show_name=config.name,
                    known_entities=tuple(getattr(config, "keywords", ()) or ()),
                )
                # July 3 2026 (DP Pod Ep001 v4): the DIGEST retry pads by
                # paraphrase-restatement exactly like the podcast retry did
                # (the debut brief re-told every story beat a second time,
                # and the doubled sentences reached shipped audio). Apply
                # the same intra-script near-duplicate stripper the July
                # network pass added on the podcast side.
                _expanded_raw = expanded
                expanded, _dig_dup = _dedup_expansion_sentences(expanded)
                _script_for[expanded] = _script_for.get(_expanded_raw)
                if _dig_dup:
                    logger.warning(
                        "Digest expansion retry for '%s' repeated itself — "
                        "stripped %d near-duplicate sentence(s)",
                        config.name, _dig_dup,
                    )
                if _si_enabled:
                    _uncarried = expanded
                    expanded = _carry_claims_ledger(text, expanded, config.name)
                    # Dec 8 2026: the carry rewrites the text the combined
                    # script is keyed on, so a kept expansion "returned no
                    # script" and paid for a second script call.
                    if expanded is not _uncarried:
                        _script_for[expanded] = _script_for.get(_uncarried)
                expanded_wc = digest_prose_word_count(expanded)
                if _fact_floor:
                    # Judged on FACTS: a retry that grew by restating is
                    # discarded however many words it added.
                    expanded_fc = digest_fact_count(expanded)
                    _LAST_DIGEST_EXPANSION["facts_after"] = expanded_fc
                    _improved = expanded_fc > fact_count
                else:
                    _improved = expanded_wc > word_count
                if _improved:
                    logger.info(
                        "Digest expansion retry improved '%s' (%d -> %d prose words%s)",
                        config.name, word_count, expanded_wc,
                        f", {fact_count} -> {expanded_fc} fact sentences" if _fact_floor else "",
                    )
                    text = expanded
                    _LAST_DIGEST_EXPANSION["words_after"] = expanded_wc
                    _LAST_DIGEST_EXPANSION["improved"] = True
                    _exp_kept = True
                    if tracker and "usage" in meta_exp:
                        try:
                            from engine.tracking import record_llm_usage
                            record_llm_usage(
                                tracker,
                                "x_thread_generation_expansion",
                                meta_exp["usage"].get("prompt_tokens", 0),
                                meta_exp["usage"].get("completion_tokens", 0),
                                model=config.llm.model,
                                cached_tokens=meta_exp["usage"].get("cached_tokens", 0),
                                billed=meta_exp["usage"],
            )
                        except Exception as e:
                            logger.warning("Failed to record expansion LLM usage: %s", e)
                elif _fact_floor:
                    logger.warning(
                        "Digest expansion retry for '%s' added no fact "
                        "(%d -> %d fact sentences, %d -> %d prose words) — keeping original",
                        config.name, fact_count, expanded_fc, word_count, expanded_wc,
                    )
                    break
                else:
                    logger.warning(
                        "Digest expansion retry for '%s' did not lengthen "
                        "(%d -> %d prose words) — keeping original",
                        config.name, word_count, expanded_wc,
                    )
                    break
            except (LLMRefusalError, Exception) as exc:
                logger.warning(
                    "Digest expansion retry failed for '%s' (%s) — keeping original",
                    config.name, exc,
                )
                break
            finally:
                # A rejected expansion (no fact added, not longer, or a
                # refusal after the call returned) was still billed.
                if meta_exp is not None and not _exp_kept:
                    _record_discarded_call(
                        tracker, "x_thread_generation_expansion_discarded",
                        meta_exp, config)

    # Combined generation: the script paired with the digest that won the
    # retries above (None when that call carried no marker).
    _combined_script = _script_for.get(text) if _combined_part2 else None

    # Strip near-verbatim duplicate story blocks so the podcast script
    # generator doesn't inherit them.
    text = _strip_duplicate_stories(text, show_name=config.name)

    # Strip the LLM's hallucinated timestamp suffixes from headlines.
    # Operator caught this on TST Ep465 (May 6 2026): the digest ended
    # up with "Tesla Semi Incentives Available Across Multiple States:
    # May 06, 2026, 9:04 AM PDT" repeating in 11 of the headlines.
    # The repetition guard caught it and tried to retry, but the model
    # kept appending the same stamp. Post-processing is the
    # belt-and-braces fix.
    text = _strip_hallucinated_timestamps(text)

    # Apply the same brand / show-title / grammar corrections that protect
    # the podcast script. This keeps the .md (blog, RSS show notes, newsletter,
    # GitHub Pages, etc.) consistent with the spoken version.
    text = _correct_common_llm_text_mistakes(text)

    # Source-integrity ledger: split the fenced claims block off the prose
    # and stash it for run_show's verification gate. Every generate_digest
    # call path (refusal retries, slow-news fallback, structural retry)
    # funnels through this return, so the stash always belongs to the last
    # generated digest. The returned text is CLEAN — the ledger never
    # reaches the podcast prompt, blog, RSS or X surfaces.
    if _si_enabled:
        from engine.claims import extract_and_stash
        text = extract_and_stash(text)

    if _combined_part2:
        _finish_combined_script(_combined_script, text, config)

    return text


#: The rule and heading lines a block opens a section with.
_SECTION_OPENING_RE = re.compile(r"\A\s*(?:[━─—=*_-]{3,}[ \t]*\n\s*)?#{1,6}[ \t]+\S[^\n]*(?:\n|\Z)")


def _strip_duplicate_stories(
    digest_text: str,
    *,
    threshold: float = 0.75,
    show_name: str = "unknown",
) -> str:
    """Remove near-duplicate paragraph blocks from a generated digest.

    Splits the digest into paragraph blocks, compares each pair of
    non-adjacent blocks via ``calculate_similarity``, and drops the LATER
    occurrence when similarity meets or exceeds ``threshold``.  Only blocks
    long enough to represent a story (>= 40 characters) are considered,
    so headers, separators, and short labels are never removed. A story that
    shares its block with its section's heading leaves the heading to the
    stories after it (Dec 28 2026: SpaceX's AI & Compute lost its heading with
    its first item, and the three stories under it told as part of The
    Counterpoint).
    """
    from engine.utils import calculate_similarity

    if not digest_text or not digest_text.strip():
        return digest_text

    blocks = digest_text.split("\n\n")
    drop_indices: set = set()

    for i, block_a in enumerate(blocks):
        if i in drop_indices:
            continue
        a_stripped = block_a.strip()
        if len(a_stripped) < 40:
            continue
        for j in range(i + 2, len(blocks)):  # skip adjacent blocks
            if j in drop_indices:
                continue
            block_b = blocks[j].strip()
            if len(block_b) < 40:
                continue
            sim = calculate_similarity(a_stripped, block_b)
            if sim >= threshold:
                drop_indices.add(j)
                logger.info(
                    "Stripped duplicate story block from '%s' digest "
                    "(similarity %.0f%%): '%s...'",
                    show_name, sim * 100, block_b[:80].replace("\n", " "),
                )

    if not drop_indices:
        return digest_text

    def _opens_for_others(i: int) -> bool:
        """Whether a story stays between block *i* and the next heading."""
        for j in range(i + 1, len(blocks)):
            if _SECTION_OPENING_RE.match(blocks[j]):
                return False
            if j not in drop_indices and re.search(r"\w", blocks[j]):
                return True
        return False

    kept = []
    for i, block in enumerate(blocks):
        if i not in drop_indices:
            kept.append(block)
            continue
        opening = _SECTION_OPENING_RE.match(block)
        if opening and _opens_for_others(i):
            kept.append(opening.group(0).strip())
    return "\n\n".join(kept)


# Match the LLM's hallucinated timestamp stamps that appear inside
# headlines. Two shapes seen in production:
#   ": May 06, 2026, 9:04 AM PDT"
#   ": Friday, May 6, 2026 at 9:04 PM"
# The leading ``: `` (or ``: ``-with-space) plus the date+time pattern
# is what we want to strip — keep the headline body, drop the stamp.
# The separator must FOLLOW headline text (``(?<=\S)``): a ``- `` that opens
# the line is the list marker, and a date right after it is the bullet's own
# date, never a stamp. Without that, AI Chips' "On the Horizon" calendar
# ("- December 3, 2026: Huang testifies") shipped as ": Huang testifies" in
# 15 bullets across 10 digests, Ep010-Ep073 (fact-check 2026-12-08; guard
# tests/test_factcheck_calendar_dates_2026_12_08.py).
_TIMESTAMP_STAMP_RE = re.compile(
    r"""
    (?<=\S)\s*[:\-—]\s*         # separator after headline text (colon, dash, em-dash)
    (?:[A-Z][a-z]+,?\s+)?       # optional weekday like ``Monday,``
    [A-Z][a-z]+\s+\d{1,2},?     # month + day-number
    \s+\d{4}                    # year
    (?:[,\s]+\s*\d{1,2}:\d{2}   # optional hh:mm
       (?:\s*[AP]M)?            # optional AM/PM
       (?:\s+[A-Z]{2,4})?       # optional timezone abbrev like PDT
    )?
    (?=\s*\*\*|\s*$)              # Dec 8 2026: only at the line's (or bold's) TAIL
    """,
    re.VERBOSE,
)
#: Dec 8 2026: a headline line that ENDS on a date is still a real date
#: when the words before it name one ("Comment deadline: December 18,
#: 2026", "Effective date — January 1, 2027"). The stamp the model invents
#: follows a headline, never one of these.
_DATE_LABEL_TAIL_RE = re.compile(
    r"\b(?:deadline|date|dated|due|effective|expires?|closes?|opens?|until|"
    r"by|on|from|starting|starts?|ends?|window|scheduled|set for|launch(?:es)?)\W*$",
    re.IGNORECASE,
)


def _strip_hallucinated_timestamps(text: str) -> str:
    """Strip the LLM's hallucinated ``: May 06, 2026, 9:04 AM PDT``
    suffixes from headlines.

    Tesla's grok-4.3 occasionally pads every Top-N headline with a
    "publication" timestamp it invents from the current date/time
    (operator caught 11 occurrences in TST Ep465 — every Top-10
    item plus the deep-dive). The repetition guard catches it and
    triggers a retry, but the retry often produces the same stamp.
    Post-processing strips the suffix at the end of the digest
    pipeline so downstream consumers (podcast script generation,
    blog rendering, RSS show notes) never see them.

    Conservative — only matches headline-tail stamps, not legitimate
    in-body date references like "On May 6, 2026, Tesla announced..."
    """
    if not text or "20" not in text:
        return text
    cleaned_lines = []
    for line in text.splitlines():
        # Only strip from headline-shaped lines: bullet, numbered,
        # or markdown-bold lines. Leave body prose untouched.
        is_headline = bool(re.match(r"^\s*([-*•]|\d+\.|\*\*)", line))
        if is_headline:
            m = _TIMESTAMP_STAMP_RE.search(line)
            if m is None or _DATE_LABEL_TAIL_RE.search(line[:m.start()]):
                cleaned_lines.append(line)
                continue
            stripped = (line[:m.start()] + line[m.end():]).rstrip()
            # Don't strip if it'd leave the line empty or just punctuation.
            if stripped and re.search(r"\w", stripped):
                cleaned_lines.append(stripped)
                continue
        cleaned_lines.append(line)
    return "\n".join(cleaned_lines)


#: Dec 8 2026 — the outline shapes ``llm.podcast_outline`` accepts.
PODCAST_OUTLINE_STYLES = ("legacy", "facts")


def _outline_style(config) -> str:
    style = getattr(getattr(config, "llm", None), "podcast_outline", "legacy")
    return style if style in PODCAST_OUTLINE_STYLES else "legacy"


def build_podcast_outline_prompt(digest: str, style: str = "legacy") -> str:
    """The chain's stage-1 prompt (``llm.podcast_outline``).

    ``legacy`` is the prompt every chained show ran until Dec 8 2026, byte
    for byte. It hands the script writer a SECOND summary of every story (two
    or three key points, an angle, a transition) beside the digest, and on
    Planetterrian the script then told stories twice: the facts, then a
    paragraph re-reading them under a label, then a bridge line naming both
    stories. ``facts`` makes the outline the episode's ownership plan: every
    fact once, under the one story or section that tells it, so the deep
    dive, the teaser and the close are planned with only what no story owns.
    Shapes are described, never a quotable line (CLAUDE.md, de-seed by shape).
    """
    if style not in PODCAST_OUTLINE_STYLES:
        logger.warning("Unknown llm.podcast_outline %r — using 'legacy'", style)
        style = "legacy"
    if style == "facts":
        return (
            "Read the digest below and produce the episode's FACT PLAN: a list, "
            "in the order the episode tells them, of every story and special "
            "section in the digest (Spotlight, deep dive, explainer, teaser, "
            "Also Today run).\n"
            "Under each one, list the facts it OWNS, one short line per fact: "
            "the number with what it measures, the named person, institution, "
            "journal or place, the method, the mechanism, the dated next step. "
            "Every fact appears under exactly ONE story or section — the first "
            "one that tells it. A later section (deep dive, teaser, closing) "
            "lists only facts no story above it owns; when it has none, write "
            "'nothing new' under it.\n"
            "Do NOT write key points, summaries, angles, takeaways, themes or "
            "transition ideas, and never a line that sums up a story or links "
            "two stories: this plan says which facts go where, never how to "
            "frame them.\n\n"
            f"DIGEST:\n{digest}"
        )
    return (
        "Read the digest below and produce a concise story-by-story outline "
        "for a podcast episode.  For each story include:\n"
        "1. Story title (one line)\n"
        "2. Key points to cover (2-3 bullets)\n"
        "3. Suggested angle (business, technology, science, human interest, etc.)\n"
        "4. Transition idea to the next story\n\n"
        "Order stories from most to least important.  Include any special "
        "segments (Spotlight, Counterpoint, First Principles, etc.) if present "
        "in the digest.\n\n"
        f"DIGEST:\n{digest}"
    )


def _generate_podcast_outline(
    digest: str,
    config,
    system_prompt: Optional[str] = None,
    tracker: Optional[dict] = None,
) -> str:
    """Generate a story-by-story outline before expanding into a full script.

    This is the first stage of prompt chaining — it produces a structured
    outline that the second call uses as scaffolding for the full script.
    """
    outline_prompt = build_podcast_outline_prompt(
        digest, getattr(config.llm, "podcast_outline", "legacy"))

    logger.info("Generating podcast outline for '%s' (chain stage 1) ...", config.name)
    text, meta = _call_grok(
        outline_prompt,
        model=config.llm.model,
        system_prompt=system_prompt,
        temperature=config.llm.digest_temperature,  # Lower temp for planning
        # A fact plan lists every fact once, so it runs longer than the
        # legacy bullets; a truncated one is dropped below.
        max_tokens=(4000 if _outline_style(config) == "facts" else 2500),
        cache_key=_show_cache_key(config),
        reasoning_effort=_llm_reasoning_effort(config),
    )

    # A truncated outline is worse than none: stage 2 is told to "follow
    # this structure and order", so a mid-story cut silently drops every
    # remaining story from the episode. Fall back to un-chained generation
    # (the full digest is still in the podcast prompt).
    if meta.get("finish_reason") == "length":
        logger.warning(
            "Podcast outline for '%s' was truncated at max_tokens — "
            "dropping the outline (script will follow the digest directly)",
            config.name,
        )
        text = ""

    if tracker and "usage" in meta:
        try:
            from engine.tracking import record_llm_usage
            record_llm_usage(
                tracker,
                "podcast_outline_generation",
                meta["usage"].get("prompt_tokens", 0),
                meta["usage"].get("completion_tokens", 0),
                model=config.llm.model,
                cached_tokens=meta["usage"].get("cached_tokens", 0),
                billed=meta["usage"],
            )
        except Exception as e:
            logger.warning("Failed to record outline LLM usage: %s", e)

    logger.info("Podcast outline generated (%d chars)", len(text))
    if text and _outline_style(config) == "facts":
        # The plan is read in a rehearsal's job log beside the script.
        logger.info("Fact plan:\n%s", text[:6000])
    return text


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=15),
    retry=retry_if_exception_type(_TRANSIENT_ERRORS),
)
def generate_podcast_script(
    template_vars: Dict[str, Any],
    config,
    tracker: Optional[dict] = None,
    prompt_appendix: str = "",
) -> str:
    """Generate a podcast script from the show's podcast prompt.

    Parameters
    ----------
    template_vars:
        Values to fill into the podcast prompt template (e.g.
        ``episode_num``, ``digest``, ``today_str``, etc.).
    config:
        A ``ShowConfig`` instance.
    tracker:
        Optional cost-tracking dict.
    prompt_appendix:
        Optional block appended after the rendered prompt (the rewrite
        gate's corrective instruction). Empty = byte-identical prompt.

    Returns
    -------
    str
        The generated podcast script text.
    """
    # Sep 30 2026: the shared snippets carry {recent_frames_block}
    # (engine/frame_memory.py); run_show fills it through
    # build_podcast_template_vars, every other caller of this function
    # renders the prompt exactly as before.
    if "recent_frames_block" not in template_vars:
        template_vars = dict(template_vars, recent_frames_block="")
    prompt = load_prompt(config.llm.podcast_prompt_file, template_vars)

    ep_num = int(template_vars.get("episode_num") or 0)
    if ep_num == 1:
        from engine.first_episode import first_episode_podcast_appendix
        appendix = first_episode_podcast_appendix(
            ep_num, config.name, show_slug=getattr(config, "slug", ""),
        )
        if appendix:
            prompt += "\n\n" + appendix
    if prompt_appendix:
        prompt += "\n\n" + prompt_appendix.strip()

    system_prompt = None
    if config.llm.system_prompt_file:
        sp_path = Path(config.llm.system_prompt_file)
        if sp_path.exists():
            system_prompt = sp_path.read_text(encoding="utf-8").strip()

    # Optional prompt chaining: generate an outline first, then expand
    use_chain = getattr(config.llm, "podcast_chain", False)
    if use_chain:
        digest_text = template_vars.get("digest", "")
        outline = _generate_podcast_outline(
            digest_text, config,
            system_prompt=system_prompt,
            tracker=tracker,
        )
        if outline:
            # Prepend the outline to the podcast prompt so the model follows it
            _header = (
                "FACT PLAN (follow this order; each fact is spoken once, in the "
                "story or section it is listed under, and never again)"
                if _outline_style(config) == "facts"
                else "STORY OUTLINE (follow this structure and order)"
            )
            prompt = (
                f"{_header}:\n{outline}\n\n"
                f"---\n\n{prompt}"
            )
            logger.info("Using prompt chaining for '%s' — outline prepended to podcast prompt",
                         config.name)
        else:
            logger.warning(
                "Outline unavailable for '%s' — generating podcast script "
                "without chaining", config.name,
            )

    # Per-stage model override (2026-07-31): the SCRIPT stage may run
    # a different model than the digest/fetch stage. Motivation: newer
    # Grok releases (grok-4.5, 2026-07-08) write better prose but
    # measure WORSE on confident-hallucination benchmarks, so they are
    # a bad trade for the facts-first digest yet a plausible win for
    # turning an already-verified digest into a script. Empty (the
    # default) = config.llm.model, byte-identical behaviour. Setting
    # it changes shipped audio -> per-show A/B (landmine #17).
    script_model = (getattr(config.llm, "podcast_model", "")
                    or config.llm.model)

    logger.info("Generating podcast script for '%s' (model=%s, temp=%.1f) ...",
                config.name, script_model, config.llm.podcast_temperature)

    # Use podcast-specific max_tokens if configured, otherwise fall back to shared max_tokens
    podcast_tokens = getattr(config.llm, "podcast_max_tokens", 0) or config.llm.max_tokens

    def _script_call(model_id: str):
        return _call_grok(
            prompt,
            model=model_id,
            system_prompt=system_prompt,
            temperature=config.llm.podcast_temperature,
            max_tokens=podcast_tokens,
            cache_key=_show_cache_key(config),
            reasoning_effort=_script_reasoning_effort(config, model_id),
            stream=_llm_stream(config),
        )

    try:
        if script_model == config.llm.model and _is_pinned(config):
            # Same bounded same-model retry as the digest site.
            text, meta = _call_pinned(lambda: _script_call(script_model), config, "script")
        else:
            text, meta = _script_call(script_model)
    except Exception as exc:
        # A per-stage override names a model this account may not be able
        # to reach — a new release the key is not enrolled for, a
        # retired snapshot, a typo in one show's YAML. The override is an
        # experiment; an experiment must not be able to cost a show its
        # episode. Fall back to the configured default and record it, so
        # a silently-unused override shows up as a metric instead of as
        # an A/B result that never actually ran.
        if script_model == config.llm.model:
            # A whole-show pin (the new shows on grok-4.7) had no fallback
            # here at all: a digest written on the pin, then an unavailable
            # pin at the script call, cost the episode. Same rule as the
            # digest stage — switch once, sticky, and record it.
            if (isinstance(exc, _MODEL_UNAVAILABLE_ERRORS)
                    and switch_to_network_default(
                        config, f"script call failed: {type(exc).__name__}")):
                script_model = config.llm.model
                text, meta = _script_call(script_model)
            else:
                raise
        else:
            logger.warning(
                "Script-stage model override '%s' failed (%s: %s) — falling back "
                "to '%s' for this episode",
                script_model, type(exc).__name__, exc, config.llm.model,
            )
            print(
                f"::warning::{getattr(config, 'slug', '?')}: script-stage model "
                f"override '{script_model}' unavailable — episode generated on "
                f"'{config.llm.model}'. The A/B is NOT running; fix or remove "
                f"llm.podcast_model.",
                flush=True,
            )
            # Oct 5 2026: the comment above promised a metric and none was
            # recorded — Omni View's grok-4.7 override fell back on all 14
            # episodes from 09-22 while llm_script_model read "grok-4.7".
            # run_show records both of these.
            config.llm._script_model_fallback = (
                f"{script_model} -> {config.llm.model}: {type(exc).__name__}")
            script_model = config.llm.model
            text, meta = _script_call(script_model)
    config.llm._script_model_served = script_model

    # Retry once with 50% more tokens if the response was truncated
    if meta.get("finish_reason") == "length":
        bumped_tokens = int(podcast_tokens * 1.5)
        logger.warning(
            "Podcast script truncated at %d tokens — retrying with %d tokens",
            podcast_tokens, bumped_tokens,
        )
        # See the digest path: the discarded call is recorded so wasted
        # spend is measurable instead of inferred.
        _record_discarded_call(
            tracker, "podcast_script_generation_truncated", meta, config
        )
        text, meta = _call_grok(
            prompt,
            model=script_model,
            system_prompt=system_prompt,
            temperature=config.llm.podcast_temperature,
            max_tokens=bumped_tokens,
            cache_key=_show_cache_key(config),
            reasoning_effort=_script_reasoning_effort(config, script_model),
            # The retry streams like the first call: a pinned script arm
            # only completes on a stream (playbook rule 7).
            stream=_llm_stream(config),
        )
        if meta.get("finish_reason") == "length":
            logger.warning(
                "Podcast script still truncated at %d tokens — proceeding with best effort",
                bumped_tokens,
            )

    if tracker and "usage" in meta:
        try:
            from engine.tracking import record_llm_usage
            record_llm_usage(
                tracker,
                "podcast_script_generation",
                meta["usage"].get("prompt_tokens", 0),
                meta["usage"].get("completion_tokens", 0),
                model=script_model,
                cached_tokens=meta["usage"].get("cached_tokens", 0),
                billed=meta["usage"],
            )
        except Exception as e:
            logger.warning("Failed to record LLM usage: %s", e)

    logger.info("Podcast script generated (%d chars, %s tokens)",
                len(text), meta.get("usage", {}).get("total_tokens", "?"))

    min_words = getattr(config.llm, "min_podcast_words", 1500)

    # Use podcast-specific tokens for retries too
    podcast_tokens_for_retry = podcast_tokens

    # Validate the podcast script — recover from refusals with retries
    try:
        _rep_count = _validate_llm_output(text, stage="podcast_script",
                                          show_name=config.name,
                                          min_podcast_words=min_words,
                                          known_entities=tuple(getattr(config, "keywords", ()) or ()))
    except LLMRefusalError:
        # --- Retry 1: lower temperature + simplified prompt (just digest) ---
        logger.warning(
            "LLM refused to generate podcast script for '%s' — "
            "retrying with lower temperature (attempt 1/2) ...",
            config.name,
        )
        digest_text = template_vars.get("digest", "")
        simple_prompt = (
            f"You are the host of {config.name}. Read the following digest and "
            f"convert it into a natural, conversational podcast script. "
            f"Speak directly to the listener. Cover every story.\n\n"
            f"DIGEST:\n{digest_text}"
        )
        lower_temp = max(0.3, config.llm.podcast_temperature * 0.6)
        text, meta_r1 = _call_grok(
            simple_prompt,
            model=script_model,
            system_prompt=system_prompt,
            temperature=lower_temp,
            max_tokens=podcast_tokens_for_retry,
            cache_key=_show_cache_key(config),
            reasoning_effort=_script_reasoning_effort(config, script_model),
            stream=_llm_stream(config),
        )
        if tracker and "usage" in meta_r1:
            try:
                from engine.tracking import record_llm_usage
                record_llm_usage(
                    tracker, "podcast_script_refusal_retry",
                    meta_r1["usage"].get("prompt_tokens", 0),
                    meta_r1["usage"].get("completion_tokens", 0),
                    model=script_model,
                    cached_tokens=meta_r1["usage"].get("cached_tokens", 0),
                    billed=meta_r1["usage"],
            )
            except Exception:
                pass
        logger.info("Podcast refusal retry 1 generated (%d chars)", len(text))

        try:
            _rep_count = _validate_llm_output(text, stage="podcast_script",
                                              show_name=config.name,
                                              min_podcast_words=min_words,
                                              known_entities=tuple(getattr(config, "keywords", ()) or ()))
        except LLMRefusalError:
            # --- Retry 2: fallback model ---
            fallback_model = _resolve_fallback_model(config)
            if script_model == fallback_model:
                raise
            logger.warning(
                "LLM refused podcast script again for '%s' — "
                "trying fallback model '%s' ...",
                config.name, fallback_model,
            )
            text, meta_r2 = _call_grok(
                simple_prompt,
                model=fallback_model,
                system_prompt=system_prompt,
                temperature=lower_temp,
                max_tokens=podcast_tokens_for_retry,
                cache_key=_show_cache_key(config),
                reasoning_effort=_llm_reasoning_effort(config),
            )
            if tracker:
                try:
                    from engine.tracking import record_refusal_fallback
                    record_refusal_fallback(tracker, "podcast_script", fallback_model)
                except Exception:
                    pass
            if tracker and "usage" in meta_r2:
                try:
                    from engine.tracking import record_llm_usage
                    record_llm_usage(
                        tracker, "podcast_script_refusal_fallback_model",
                        meta_r2["usage"].get("prompt_tokens", 0),
                        meta_r2["usage"].get("completion_tokens", 0),
                        model=fallback_model,
                        cached_tokens=meta_r2["usage"].get("cached_tokens", 0),
                        billed=meta_r2["usage"],
                    )
                except Exception:
                    pass
            logger.info("Podcast refusal retry 2 (fallback model) generated (%d chars)", len(text))
            # If fallback model also refuses, let it propagate
            _rep_count = _validate_llm_output(text, stage="podcast_script",
                                              show_name=config.name,
                                              min_podcast_words=min_words,
                                              known_entities=tuple(getattr(config, "keywords", ()) or ()))

    # Retry once if the podcast script is below the publication soft floor.
    # run_show.py skips any episode under 60% of the target word count
    # (its _SOFT_FLOOR), so a script in that band is unpublishable anyway —
    # we should always attempt an expansion rather than accept it and let
    # the runner silently skip the episode. The threshold sits ~10% *above*
    # the soft floor because a dedup pass runs between here and the skip
    # check, trimming a few percent off the count (Tesla Ep493 went
    # 874 → 818 and was skipped without ever getting an expansion attempt —
    # it cleared the old 50%/800-word retry bar but fell under the 60%/960
    # soft floor). Expanding here gives the episode a real chance to clear
    # the floor instead of being thrown away.
    word_count = len(text.split())
    _retry_threshold = _podcast_expansion_retry_threshold(
        min_words,
        expand_below_target=bool(
            getattr(config.llm, "podcast_expand_below_target", False)
        ),
        publish_floor=int(getattr(config.llm, "min_podcast_publish_words", 0) or 0),
        hard_floor=int(getattr(config.llm, "min_podcast_word_floor", 600) or 600),
    )
    _full_target_prompt = ""
    _draft_text = text
    if word_count < _retry_threshold:
        logger.warning(
            "Podcast script for '%s' is very short (%d words, retry threshold %d). "
            "Retrying with expansion instructions ...",
            config.name, word_count, _retry_threshold,
        )
        # June 2026 fix: the retry used to send the model ONLY its own
        # short script — with no digest, the model couldn't add a single
        # fact, so its only lengthening move was the generic "why this
        # matters" padding the main prompt bans (and the listener-value
        # heuristic penalizes). Include the full digest and flip the
        # instruction to FACT-COVERAGE: expand by covering skipped or
        # compressed stories, not by commenting on covered ones.
        _digest_for_retry = template_vars.get("digest", "")
        # June 10 2026 (First Principles review): narrative shows (FP, UC)
        # have NO "day's news" and exactly ONE topic per episode — the
        # news-framed "cover more stories" retry was a dead path for them
        # (every below-target FP script kept its length, so the
        # ``podcast_expand_below_target`` flag did nothing — Ep002 953w,
        # Ep004 935w both stayed thin). For narrative shows the retry
        # instead DEEPENS the single topic's reasoning from the full brief.
        _ask_low, _ask_high = _fit_retry_ask(
            min_words, _retry_threshold, _digest_for_retry)

        def _retry_prompt(low: int, high: int) -> str:
            return _build_expansion_retry_prompt(
                word_count, low, _digest_for_retry, _draft_text,
                narrative=bool(getattr(config, "narrative_mode", False)),
                style=str(getattr(config.llm, "podcast_expansion_style", "") or ""),
                max_words=high,
            )

        retry_prompt = _retry_prompt(_ask_low, _ask_high)
        if _ask_high:
            # The rescue below asks for the full target when this falls short.
            _full_target_prompt = _retry_prompt(min_words, 0)
            logger.info(
                "Expansion retry for '%s' asks for %d-%d words (target %d): "
                "the digest holds no more", config.name, _ask_low, _ask_high,
                min_words,
            )
        text2, meta2 = _call_grok(
            retry_prompt,
            model=script_model,
            system_prompt=system_prompt,
            temperature=config.llm.podcast_temperature,
            max_tokens=podcast_tokens,
            cache_key=_show_cache_key(config),
            reasoning_effort=_script_reasoning_effort(config, script_model),
            stream=_llm_stream(config),
        )

        if tracker and "usage" in meta2:
            try:
                from engine.tracking import record_llm_usage
                record_llm_usage(
                    tracker,
                    "podcast_script_retry",
                    meta2["usage"].get("prompt_tokens", 0),
                    meta2["usage"].get("completion_tokens", 0),
                    model=script_model,
                    cached_tokens=meta2["usage"].get("cached_tokens", 0),
                    billed=meta2["usage"],
            )
            except Exception as e:
                logger.warning("Failed to record retry LLM usage: %s", e)

        # July 2026 (network editorial pass): the retry sometimes pads by
        # re-stating sentences it already wrote (M&A Ep087 shipped verbatim
        # doubled sentences in audio; MAB Quick Bits ballooned with
        # restatements). Strip intra-script near-duplicates from the
        # expanded script BEFORE deciding whether to accept it, and only
        # accept when the deduped expansion is meaningfully (>=5%) longer
        # than the original \u2014 paraphrase padding stripped back to the
        # original length is not an expansion.
        text2, _dup_removed = _dedup_expansion_sentences(text2)
        # Dec 9 2026: and the restatements the dedup cannot see (a value
        # re-said as what it is), counted with the duplicates.
        text2, _restated = _strip_restated_sentences(text2, text)
        if _restated:
            logger.warning(
                "Expansion retry for '%s' restated earlier sentences — "
                "stripped %d sentence(s) that added no new word",
                config.name, _restated,
            )
            _dup_removed += _restated
        if _dup_removed:
            logger.warning(
                "Expansion retry for '%s' repeated itself \u2014 stripped %d "
                "near-duplicate sentence(s) from the expanded script",
                config.name, _dup_removed,
            )
        word_count2 = len(text2.split())
        if word_count2 >= int(word_count * 1.05) and word_count2 > word_count:
            logger.info(
                "Retry produced longer script for '%s' (%d \u2192 %d words%s)",
                config.name, word_count, word_count2,
                f", {_dup_removed} duplicate sentence(s) stripped"
                if _dup_removed else "",
            )
            text = text2
            _rep_count = _validate_llm_output(text, stage="podcast_script",
                                              show_name=config.name,
                                              min_podcast_words=min_words,
                                              known_entities=tuple(getattr(config, "keywords", ()) or ()))
        else:
            logger.warning(
                "Retry did not meaningfully improve script length for '%s' "
                "(%d \u2192 %d words after dedup, <5%% gain), keeping original",
                config.name, word_count, word_count2,
            )

    # Publication-floor re-roll (Aug 2026, Tesla Ep564). When the script is
    # STILL inside the skip band after the expansion retry, the episode is
    # about to be thrown away: run_show skips anything under 60% of target.
    # Tesla lost the whole 2026-08-06 slot this way \u2014 954-word first pass,
    # expansion retry reached only 1119 against the 1200 floor \u2014 and the
    # identical 2026-07-31 skip was recovered by a MANUAL workflow rerun
    # that produced a normal 1500-word script from the same news day. A
    # fresh full-prompt regeneration recovers a low-tail sampling draw far
    # more reliably than asking the model to expand its own short draft
    # (the expansion retry's ledger record is ~10 misses to 1 hit). This is
    # NOT the banned podcast-side length lever: the gate is the publication
    # soft floor (+ the same 10% dedup margin the expansion threshold
    # uses), never the word TARGET, so it cannot fire on a merely
    # below-target script \u2014 it only decides between "an episode ships" and
    # "the day is lost". Costs one extra LLM call, only on would-be-skipped
    # days. The longer candidate wins; a shorter or refused re-roll keeps
    # the original (and the runner's skip gate still has the final say).
    #
    # Dec 22 2026: when the expansion retry above asked for a length fitted to
    # the digest and still fell short, this one call is the full-target
    # expansion the retry used to be, not the fresh roll. The episode gets the
    # same number of calls and the same rescue it had before the ask was
    # fitted (that expansion cleared this band on 29 of 40 runs, Dec 14-22;
    # the fresh roll recovered 1 of 11).
    #
    # Jan 2 2027: the band is the retry bar's own (one rule, not two). It
    # carried the same absolute 600, so Финансы Просто (publish floor 500)
    # was re-rolled at 567 words in rehearsal, above every floor it has.
    _pub_band = _podcast_expansion_retry_threshold(
        min_words,
        publish_floor=int(getattr(config.llm, "min_podcast_publish_words", 0) or 0),
        hard_floor=int(getattr(config.llm, "min_podcast_word_floor", 600) or 600),
    )
    _current_words = len(text.split())
    if _current_words < _pub_band:
        logger.warning(
            "Podcast script for '%s' is still in the publication skip band "
            "(%d words < %d) after the expansion retry \u2014 %s once to avoid "
            "losing the episode ...",
            config.name, _current_words, _pub_band,
            "expanding to the full target" if _full_target_prompt
            else "re-rolling the full prompt (fresh generation)",
        )
        try:
            text_fresh, meta_fresh = _call_grok(
                _full_target_prompt or prompt,
                model=script_model,
                system_prompt=system_prompt,
                temperature=config.llm.podcast_temperature,
                max_tokens=podcast_tokens,
                cache_key=_show_cache_key(config),
                reasoning_effort=_script_reasoning_effort(config, script_model),
                stream=_llm_stream(config),
            )
            if tracker and "usage" in meta_fresh:
                try:
                    from engine.tracking import record_llm_usage
                    record_llm_usage(
                        tracker,
                        "podcast_script_floor_reroll",
                        meta_fresh["usage"].get("prompt_tokens", 0),
                        meta_fresh["usage"].get("completion_tokens", 0),
                        model=script_model,
                        cached_tokens=meta_fresh["usage"].get("cached_tokens", 0),
                        billed=meta_fresh["usage"],
                    )
                except Exception as e:
                    logger.warning("Failed to record re-roll LLM usage: %s", e)
            # A fresh draw can still degenerate into self-restatement —
            # strip intra-script near-duplicates before comparing so a
            # doubled script can't "win" on raw length (same guard the
            # expansion retry uses; a clean script loses nothing here).
            text_fresh, _fresh_dups = _dedup_expansion_sentences(text_fresh)
            if _full_target_prompt:
                text_fresh, _fresh_restated = _strip_restated_sentences(
                    text_fresh, _draft_text)
                _fresh_dups += _fresh_restated
            if _fresh_dups:
                logger.warning(
                    "Publication-floor re-roll for '%s' repeated itself — "
                    "stripped %d near-duplicate sentence(s)",
                    config.name, _fresh_dups,
                )
            fresh_words = len(text_fresh.split())
            if fresh_words > _current_words:
                # Validate BEFORE accepting \u2014 a refusal raises here and the
                # except below keeps the original draft.
                _rep_count = _validate_llm_output(
                    text_fresh, stage="podcast_script", show_name=config.name,
                    min_podcast_words=min_words,
                    known_entities=tuple(getattr(config, "keywords", ()) or ()),
                )
                logger.info(
                    "Publication-floor re-roll recovered '%s' (%d \u2192 %d "
                    "words)", config.name, _current_words, fresh_words,
                )
                text = text_fresh
            else:
                logger.warning(
                    "Publication-floor re-roll for '%s' was no longer than "
                    "the current draft (%d vs %d words) \u2014 keeping original",
                    config.name, fresh_words, _current_words,
                )
        except Exception as exc:
            logger.warning(
                "Publication-floor re-roll failed for '%s' (%s) \u2014 keeping "
                "original draft", config.name, exc,
            )

    # Dec 30 2026: a script that reads finished stories says their phrases as
    # often as they stand there, and a second draft reads the same stories.
    # Only what it says far more often than the briefing is a loop.
    _reads_from = str(template_vars.get("digest") or "") if getattr(config, "reading_copy", False) else ""

    # If the script has severe repetition, retry with lower temperature
    if _rep_count >= 3 and not _reads_from:
        logger.warning(
            "High repetition in podcast script for '%s' (%d suspicious phrases) — "
            "retrying with lower temperature ...",
            config.name, _rep_count,
        )
        lower_temp = max(0.1, config.llm.podcast_temperature * 0.7)
        try:
            text_retry, meta_rep = _call_grok(
                prompt,
                model=script_model,
                system_prompt=system_prompt,
                temperature=lower_temp,
                max_tokens=podcast_tokens,
                cache_key=_show_cache_key(config),
                reasoning_effort=_script_reasoning_effort(config, script_model),
                stream=_llm_stream(config),
            )
            # Dec 30 2026: billed whether or not the retry wins, and until
            # now absent from the credit file (the digest's retry of the same
            # kind has recorded itself since July). A whole second script on
            # the script model, recorded under its own step and that model.
            from engine.tracking import record_llm_usage_from_meta
            record_llm_usage_from_meta(
                tracker, "podcast_script_repetition_retry", meta_rep)
            _rep_retry = _validate_llm_output(
                text_retry, stage="podcast_script", show_name=config.name,
                min_podcast_words=min_words,
                known_entities=tuple(getattr(config, "keywords", ()) or ()),
            )
            if _rep_retry < _rep_count:
                # See ``_retry_word_count_ok`` for the OV Ep059
                # incident this guard protects against.
                orig_words = len(text.split())
                retry_words = len(text_retry.split())
                show_floor = (
                    getattr(config.llm, "min_podcast_word_floor", 600) or 600
                )
                # Mirror run_show.py's publication soft floor (int(target*0.6))
                # so the retry can't shorten a publishable script below it.
                pub_floor = _publication_floor_for(config, min_words)
                if not _retry_word_count_ok(orig_words, retry_words, show_floor,
                                            publication_floor=pub_floor,
                                            target_floor=min_words):
                    logger.warning(
                        "Repetition retry for '%s' has fewer repetitions but "
                        "would drop word count too far (%d → %d, show floor=%d, "
                        "publication floor=%d) — keeping original",
                        config.name, orig_words, retry_words, show_floor,
                        pub_floor,
                    )
                else:
                    logger.info(
                        "Repetition retry improved script for '%s' (%d → %d "
                        "suspicious phrases, %d → %d words)",
                        config.name, _rep_count, _rep_retry,
                        orig_words, retry_words,
                    )
                    text = text_retry
            else:
                logger.warning(
                    "Repetition retry did not improve for '%s' — keeping original",
                    config.name,
                )
        except (LLMRefusalError, Exception) as exc:
            logger.warning(
                "Repetition retry failed for '%s' (%s) — keeping original",
                config.name, exc,
            )

    # Phrase-level repetition loop detection (e.g. "the kind of" x6).
    # One retry with anti-repetition instructions if any "critical" violation.
    try:
        from engine.validation import beyond_source, detect_phrase_repetition
        _rep_exempt = tuple(getattr(config, "repetition_exempt_terms", ()) or ())
        reps = detect_phrase_repetition(text, exempt_terms=_rep_exempt)
        critical_reps = beyond_source([r for r in reps if r["severity"] == "critical"], text, _reads_from)
        if critical_reps:
            phrases_str = ", ".join(
                f'"{r["phrase"]}" ({r["count"]}x)' for r in critical_reps[:5]
            )
            logger.warning(
                "Repetition loop detected in '%s' podcast script: %s — regenerating once",
                config.name, phrases_str,
            )
            anti_rep_prompt = (
                f"{prompt}\n\n"
                f"IMPORTANT: Avoid repeating the same phrases. The following "
                f"phrases appeared too many times in a previous draft and must "
                f"not be reused: {phrases_str}. Use varied language and different "
                f"transitions throughout the script."
            )
            try:
                text_rr, meta_rr = _call_grok(
                    anti_rep_prompt,
                    model=script_model,
                    system_prompt=system_prompt,
                    temperature=config.llm.podcast_temperature,
                    max_tokens=podcast_tokens,
                    cache_key=_show_cache_key(config),
                    reasoning_effort=_script_reasoning_effort(config, script_model),
                    stream=_llm_stream(config),
                )
                if tracker and "usage" in meta_rr:
                    try:
                        from engine.tracking import record_llm_usage
                        record_llm_usage(
                            tracker, "podcast_script_anti_repetition_retry",
                            meta_rr["usage"].get("prompt_tokens", 0),
                            meta_rr["usage"].get("completion_tokens", 0),
                            model=script_model,
                            cached_tokens=meta_rr["usage"].get("cached_tokens", 0),
                            billed=meta_rr["usage"],
            )
                    except Exception:
                        pass
                reps_rr = detect_phrase_repetition(text_rr, exempt_terms=_rep_exempt)
                critical_rr = beyond_source(
                    [r for r in reps_rr if r["severity"] == "critical"], text_rr, _reads_from)
                orig_words = len(text.split())
                retry_words = len(text_rr.split())
                show_floor = (
                    getattr(config.llm, "min_podcast_word_floor", 600) or 600
                )
                pub_floor = _publication_floor_for(config, min_words)
                # See ``_retry_word_count_ok`` for the OV Ep059 +
                # Tesla Ep500 incidents this guard protects against
                # (anti-rep retry replaced 883-word original with
                # 555-word retry that tripped the 600-word hard floor;
                # publication_floor stops a retry shortening a
                # publishable script below run_show's skip threshold).
                if not critical_rr and _retry_word_count_ok(
                    orig_words, retry_words, show_floor,
                    publication_floor=pub_floor,
                    target_floor=min_words,
                ):
                    logger.info(
                        "Anti-repetition retry cleared critical loops for '%s' "
                        "(%d → %d words)",
                        config.name, orig_words, retry_words,
                    )
                    text = text_rr
                elif not critical_rr:
                    logger.warning(
                        "Anti-repetition retry for '%s' cleared loops but "
                        "dropped word count too far (%d → %d, show floor=%d) — "
                        "keeping original to avoid hard-floor abort downstream",
                        config.name, orig_words, retry_words, show_floor,
                    )
                else:
                    logger.warning(
                        "Anti-repetition retry did not clear critical loops for "
                        "'%s' — keeping original (daily review will flag it)",
                        config.name,
                    )
            except Exception as exc:
                logger.warning(
                    "Anti-repetition retry failed for '%s' (%s) — keeping original",
                    config.name, exc,
                )
    except Exception as exc:
        logger.warning("Repetition detection failed for '%s': %s", config.name, exc)

    text = _sanitize_podcast_script(
        text,
        preserve_speaker_labels=getattr(
            getattr(config, "tts", None), "dialogue_mode", False,
        ),
    )
    return text
