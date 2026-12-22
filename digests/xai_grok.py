"""
xAI Grok helper for this repo.

Uses the Responses API (``/v1/responses``) for search tool calls
(x_search, web_search) and the Chat Completions API for plain
generation. The deprecated gRPC SearchParameters path has been removed.
"""

from __future__ import annotations

import os
import re
import logging
from typing import Any, Dict, List, Optional, Tuple

from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger(__name__)


class SearchUnavailable(RuntimeError):
    """A search-backed request could not be served by a search.

    Raised instead of falling back to tool-less generation (Sep 30 2026):
    callers that asked for ``web_search`` / ``x_search`` parse the answer
    as fetched results, so an answer from the model's memory would enter
    the pipeline as today's news. Callers treat it like any other fetch
    failure — log, and continue with what they have.
    """

# Capacity-class failures from xAI (429 "model at capacity", 503 during
# incidents) recover on the minutes scale — the OpenAI SDK's built-in
# sub-second retries alone are not enough (July 21 2026: the Tesla X-post
# fetch drew back-to-back 503s on /responses during the same incident
# that empty-digested SpaceX). Mirror engine.generator._call_grok's long
# backoff: 30s -> 60s -> 120s across four attempts.
try:
    from openai import RateLimitError, InternalServerError
    _CAPACITY_ERRORS: tuple = (RateLimitError, InternalServerError)
except ImportError:  # pragma: no cover — openai always present in prod
    _CAPACITY_ERRORS = ()

_capacity_retry = retry(
    stop=stop_after_attempt(4),
    wait=wait_exponential(multiplier=30, min=30, max=120),
    retry=retry_if_exception_type(_CAPACITY_ERRORS),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,
)


@_capacity_retry
def _responses_create(client, **create_kwargs):
    return client.responses.create(**create_kwargs)


@_capacity_retry
def _chat_create(client, **create_kwargs):
    return client.chat.completions.create(**create_kwargs)


def _strip_special_tokens(text: str) -> str:
    # Same rule as engine.utils.strip_model_special_tokens; inlined so this
    # module keeps no import on the engine package (Oct 12 2026: "<|eos|>"
    # reached five translated tracks).
    return re.sub(r"<\|[A-Za-z_][A-Za-z0-9_]{0,30}\|>", "", text or "")


def _client_retry_kwargs(max_retries: Optional[int]) -> Dict[str, Any]:
    return {} if max_retries is None else {"max_retries": int(max_retries)}


def _get_xai_api_key() -> str:
    return (os.getenv("GROK_API_KEY") or os.getenv("XAI_API_KEY") or "").strip()


# ---------------------------------------------------------------------------
# Search-tool usage accounting
# ---------------------------------------------------------------------------
# xAI bills server-side search tools per SOURCE consulted, on top of the
# usual token cost. Several shows run these every day (the per-account X
# fetch alone is one call per configured handle), and none of it reached
# the episode's credit summary — the Responses path returned only the
# text, so ``credit_usage_*.json`` undercounted every search-fetching show.
#
# The fetch layer has no tracker reference (``engine/fetcher`` is called
# long before the episode tracker is threaded through), so usage lands in
# a process-wide accumulator that run_show drains once per episode — the
# same shape ``engine/grok_imagine`` uses for image spend.
_SEARCH_USAGE: Dict[str, Any] = {
    "calls": 0, "sources": 0, "input_tokens": 0, "output_tokens": 0,
    # Dec 22 2026: what the searches are actually billed on. X search is
    # charged per post fetched, reasoning is outside output_tokens, and xAI
    # returns its own price for the request.
    "reasoning_tokens": 0, "posts_fetched": 0, "users_fetched": 0,
    "web_calls": 0, "billed_usd": 0.0,
}
#: The model the undrained searches ran on ("" when none, or when they differ).
_SEARCH_MODELS: set = set()


def _int_attr(obj: Any, *names: str) -> int:
    """First present int-ish attribute/key among *names*, else 0.

    xAI's Responses usage object is not pinned by a public schema and has
    carried both ``num_sources_used`` and ``sources_used`` in the wild, so
    read defensively rather than guessing one name.
    """
    for name in names:
        value = None
        if isinstance(obj, dict):
            value = obj.get(name)
        else:
            value = getattr(obj, name, None)
        if isinstance(value, (int, float)):
            return int(value)
    return 0


#: Everything this process was billed through ``grok_generate_text``. For a
#: job with no credit file of its own (Nerra Personal), so its spend is at
#: least printed. ``unpriced`` counts replies that carried no price.
_RUN_BILLING: Dict[str, Any] = {"calls": 0, "usd": 0.0, "unpriced": 0}


def _note_run_billing(resp: Any) -> None:
    try:
        from engine.tracking import billed_usage
        cost = billed_usage(getattr(resp, "usage", None)).get("cost_usd", 0.0)
    except Exception:  # accounting is never fatal
        cost = 0.0
    _RUN_BILLING["calls"] += 1
    _RUN_BILLING["usd"] += cost
    _RUN_BILLING["unpriced"] += 0 if cost else 1


def run_billing() -> Dict[str, Any]:
    """Calls made, dollars xAI reported for them, and calls it did not price."""
    return dict(_RUN_BILLING)


def _record_search_usage(resp: Any, tool_count: int, model: str = "") -> None:
    """Accumulate one Responses-API call's billable usage."""
    usage = getattr(resp, "usage", None)
    _SEARCH_USAGE["calls"] += 1
    _SEARCH_USAGE["input_tokens"] += _int_attr(
        usage, "input_tokens", "prompt_tokens")
    _SEARCH_USAGE["output_tokens"] += _int_attr(
        usage, "output_tokens", "completion_tokens")
    if model:
        _SEARCH_MODELS.add(model)
    from engine.tracking import billed_usage
    billed = billed_usage(usage)
    _SEARCH_USAGE["reasoning_tokens"] += billed.get("reasoning_tokens", 0)
    _SEARCH_USAGE["billed_usd"] += billed.get("cost_usd", 0.0)
    tools = (usage.get("server_side_tool_usage_details") if isinstance(usage, dict)
             else getattr(usage, "server_side_tool_usage_details", None))
    if tools is not None:
        _SEARCH_USAGE["posts_fetched"] += _int_attr(tools, "x_posts_fetched")
        _SEARCH_USAGE["users_fetched"] += _int_attr(tools, "x_users_fetched")
        _SEARCH_USAGE["web_calls"] += _int_attr(tools, "web_search_calls")
    sources = _int_attr(usage, "num_sources_used", "sources_used")
    if not sources:
        # Some responses report the count under server_side_tool_use
        # instead of at the usage root.
        nested = getattr(usage, "server_side_tool_use", None)
        sources = _int_attr(nested, "num_sources_used", "sources_used")
    _SEARCH_USAGE["sources"] += sources
    if sources:
        logger.info("Responses API: %d source(s) billed across %d tool(s)",
                    sources, tool_count)


def drain_search_usage() -> Dict[str, Any]:
    """Return the accumulated search usage and reset the accumulator.

    Draining (rather than peeking) keeps a long-lived process — the daily
    audit retry path runs several shows back to back — from charging one
    show for another's searches.
    """
    snapshot: Dict[str, Any] = dict(_SEARCH_USAGE)
    snapshot["model"] = next(iter(_SEARCH_MODELS)) if len(_SEARCH_MODELS) == 1 else ""
    for key, value in _SEARCH_USAGE.items():
        _SEARCH_USAGE[key] = type(value)(0)
    _SEARCH_MODELS.clear()
    return snapshot


def search_billing(usage: Dict[str, Any]) -> Dict[str, Any]:
    """The billed-on fields of a drained snapshot, as
    ``engine.tracking.record_search_usage`` keyword arguments."""
    return {k: usage.get(k, 0) for k in (
        "reasoning_tokens", "posts_fetched", "users_fetched", "web_calls", "billed_usd")}


def grok_generate_text(
    *,
    prompt: str,
    model: str = "grok-4.3",
    temperature: float = 0.7,
    max_tokens: int = 3500,
    timeout_seconds: float = 3600.0,
    enable_web_search: bool = False,
    enable_x_search: bool = False,
    x_handles: Optional[List[str]] = None,
    max_turns: Optional[int] = None,
    cache_key: Optional[str] = None,
    max_retries: Optional[int] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Generate text from Grok.

    When search tools are requested, uses the Responses API
    (``client.responses.create``) with ``x_search`` / ``web_search``
    built-in tools.  Otherwise uses Chat Completions.

    *cache_key* (optional) sticky-routes for prompt-cache reuse: Chat
    Completions via ``x-grok-conv-id``, Responses via ``prompt_cache_key``.

    *max_retries* (optional) sets the SDK's own retry count; ``None`` keeps
    the SDK default (2). A caller with its own retry loop passes ``0`` —
    otherwise one silent connection costs ``timeout_seconds`` three times
    over before the caller's loop even sees it (Oct 12 2026: a SpaceX
    translation hung 60 min, the SDK retried, and the multilingual job hit
    its 120-minute limit).

    Returns ``(text, meta)``.
    """
    api_key = _get_xai_api_key()
    if not api_key:
        raise RuntimeError("Missing GROK_API_KEY (or XAI_API_KEY).")

    want_search = bool(enable_web_search or enable_x_search)

    if want_search:
        from openai import OpenAI
        client = OpenAI(
            api_key=api_key,
            base_url="https://api.x.ai/v1",
            timeout=timeout_seconds,
            **_client_retry_kwargs(max_retries),
        )

        tools: List[Dict[str, Any]] = []
        if enable_x_search:
            x_tool: Dict[str, Any] = {"type": "x_search"}
            if x_handles:
                x_tool["filters"] = {
                    "allowed_x_handles": [h.lstrip("@") for h in x_handles],
                }
            tools.append(x_tool)
        if enable_web_search:
            tools.append({"type": "web_search"})

        logging.info(
            "Responses API: calling %s with %d tools, x_handles=%s",
            model, len(tools), x_handles or "all",
        )

        try:
            create_kwargs: Dict[str, Any] = {
                "model": model,
                "input": [{"role": "user", "content": prompt}],
                "tools": tools,
            }
            if cache_key:
                # Responses API sticky routing (same role as x-grok-conv-id).
                create_kwargs["extra_body"] = {
                    "prompt_cache_key": str(cache_key),
                }
            resp = _responses_create(client, **create_kwargs)
            _note_run_billing(resp)
            try:
                _record_search_usage(resp, len(tools), model)
            except Exception:  # pragma: no cover — accounting is never fatal
                logger.debug("search usage accounting failed", exc_info=True)
            text = getattr(resp, "output_text", "") or ""
            text = _strip_special_tokens(text).strip()
            logging.info(
                "Responses API: got %d chars from %s (first 300: %s)",
                len(text), model, text[:300].replace("\n", " "),
            )
            return text, {"provider": "openai_responses", "model": model}

        except Exception as exc:
            # Sep 30 2026 (network review): a search request that fails
            # used to fall through to Chat Completions with NO tools — the
            # same "search the web for the last 24 hours" prompt answered
            # from training data. Every caller parses that answer as if
            # it were search results: months-old stories with plausible
            # URLs, stamped with today's date by the fetcher and sorted to
            # the top of the digest prompt. A thin day is recoverable; a
            # fabricated one is not. Every search caller already catches
            # this exception and continues with what it has.
            logging.error(
                "Responses API failed: %s — %s. Search requests never fall "
                "back to plain generation (an answer from memory is not a "
                "search result).",
                type(exc).__name__, str(exc)[:300],
            )
            raise SearchUnavailable(
                f"{type(exc).__name__}: {str(exc)[:200]}"
            ) from exc

    # Plain generation: Chat Completions (no search tools).
    from openai import OpenAI
    client = OpenAI(
        api_key=api_key,
        base_url="https://api.x.ai/v1",
        timeout=timeout_seconds,
        **_client_retry_kwargs(max_retries),
    )
    create_kwargs = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if cache_key:
        create_kwargs["extra_headers"] = {"x-grok-conv-id": str(cache_key)}
    resp = _chat_create(client, **create_kwargs)
    _note_run_billing(resp)
    text = _strip_special_tokens(resp.choices[0].message.content or "").strip()
    return text, {"provider": "openai_compat", "model": model, "usage": getattr(resp, "usage", None)}
