"""Episode cost and usage tracking for the podcast generation pipeline.

Provides:
  - create_tracker(): initialize a per-episode usage tracking dict
  - record_llm_usage(): record LLM token usage for a generation step
  - record_tts_usage(): record TTS character count
  - record_x_post(): increment X API post counter
  - save_usage(): finalize costs and write JSON file
"""

import datetime
import os
import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# TTS pricing per 1000 characters, by provider.
# - ElevenLabs Flash v2.5: $0.15/1K chars  (0.5 credits/char × $0.30/1K credits)
# - Grok TTS (xAI /v1/tts): public list price is $15.00 per 1M chars
#   ($0.015/1K). Re-verified 2026-10-02 against the Voice Pricing table
#   at https://docs.x.ai/docs/models ("Text to Speech — $15.00 / 1M
#   chars"); first set from the same page in July 2026. CLAUDE.md's
#   "$4.20/M" is the April–June 2026 promo-era figure and is STALE —
#   the constant here is the list rate, so Mission Control does not
#   understate TTS spend. Still ~10× cheaper than ElevenLabs Flash
#   ($150/M).
ELEVENLABS_COST_PER_1K_CHARS = 0.15
GROK_TTS_COST_PER_1K_CHARS = 0.015

# Human-readable labels for the recorded LLM steps. The KEYS are frozen
# for back-compat (the dashboard and every historical credit_usage JSON
# use them); only the display label is corrected here.
_STEP_LABELS = {
    "x_thread_generation": "Digest",
    # Output that was generated, billed, and thrown away because it hit
    # max_tokens. A persistently non-zero line here means the show's
    # llm.max_tokens is set below what its prompt actually needs.
    "x_thread_generation_truncated": "Digest (truncated, discarded)",
    "podcast_script_generation_truncated": "Podcast script (truncated, discarded)",
    "x_thread_generation_expansion": "Digest expansion retry",
    # Dec 8 2026: billed calls whose output was thrown away (or kept) that
    # used to be recorded nowhere.
    "x_thread_generation_expansion_discarded": "Digest expansion retry (rejected, discarded)",
    "x_thread_generation_repetition_retry": "Digest repetition retry",
    "x_thread_generation_retry": "Digest retry",
    "x_thread_generation_retry_edu": "Digest retry (edu)",
    "x_thread_generation_retry_fallback_model": "Digest retry (fallback model)",
    "podcast_outline_generation": "Podcast outline",
    "podcast_script_generation": "Podcast script",
    "podcast_script_retry": "Podcast script retry",
    "podcast_script_refusal_retry": "Podcast script refusal retry",
    "podcast_script_refusal_fallback_model": "Podcast script (fallback model)",
    "podcast_script_anti_repetition_retry": "Podcast anti-repetition retry",
    # Dec 30 2026: the lower-temperature redraw of a script that repeats
    # phrases, billed since the start and recorded nowhere until now.
    "podcast_script_repetition_retry": "Podcast script repetition retry",
    "short_title": "Short title",
    "dub_titles": "Dub titles",
    "translation": "Translation",
    # Oct 2 2026 cost-measurement pass: two YouTube-stage LLM calls that
    # ran on every video episode and were recorded nowhere (their
    # ``_call_grok`` meta was discarded), plus the daily-audit reviewer.
    "scene_briefs": "Scene briefs (YouTube imagery)",
    "youtube_titles": "YouTube title bundle",
    "episode_review": "Episode review (daily audit)",
    # Nov 3 2026: the Nerra Voices pipeline's calls (pipelines/voices/costs.py).
    # ``common.llm()`` discarded every usage object before this.
    "voices_llm": "Nerra Voices (LLM)",
    "editorial_passes": "Nerra Voices editorial passes",
    "interview_retro": "Nerra Voices interview retrospective",
    # Dec 26 2026: text models that run inside an interview room, read back
    # from its trace (pipelines/voices/costs.py, room_text_usage).
    "room_line_writer": "Nerra Voices room: Mira's next line",
    "room_producer": "Nerra Voices room: the producer",
    # Three calls that named their step and had no label of their own.
    "claims_to_check": "Nerra Voices claims to check before an edit",
    "listener_title": "Nerra Voices listener title",
}

TTS_PROVIDER_PRICING = {
    "elevenlabs": ELEVENLABS_COST_PER_1K_CHARS,
    "grok": GROK_TTS_COST_PER_1K_CHARS,
}

# xAI server-side search tools are billed per tool CALL ($5 per 1,000
# calls, 2026 Agent Tools pricing) on top of tokens. The original launch
# pricing billed per SOURCE consulted ($25 per 1,000) and the usage object
# reported ``num_sources_used``; that field stopped appearing when xAI
# moved to per-call billing — every credit file since the July 29 pass
# shows ``sources: 0``, so the per-source term multiplied by zero while
# the real per-call fee went untracked (found by the 2026-08-18 LLM usage
# review). Both rates are env-overridable because they are the ones here
# not pinned by a model id; the per-source rate stays so any future
# source-count reporting is priced rather than dropped.
SEARCH_COST_PER_CALL = 0.005
SEARCH_COST_PER_SOURCE = 0.025
# Dec 22 2026: x_search is billed per ITEM FETCHED, not per call
# (docs.x.ai pricing: $5 per 1,000 posts, $10 per 1,000 profiles). One
# request reads many: the Oct 12 probe measured 5 posts for one account and
# 46-85 for one @grok-leads request, each recorded here as a single $0.005
# call. The Responses usage object carries the counts
# (``server_side_tool_usage_details.x_posts_fetched``).
X_SEARCH_COST_PER_POST = 0.005
X_SEARCH_COST_PER_USER = 0.010

# xAI prices each request itself in ``usage.cost_in_usd_ticks``: ten billion
# ticks to the dollar (docs.x.ai API reference, read Dec 22 2026).
USD_TICKS_PER_DOLLAR = 10_000_000_000

# xAI Voice Agent (Mira's live interview rooms, the rehearsal fixture rooms
# and her narration takes) is billed per SESSION MINUTE. Nov 3 2026: this
# rate had lived only in pipelines/voices/rehearsal.py and reached only the
# rehearsal report — 34 rooms (~870 minutes) in two days were in no credit
# file, and the interview shows read $0.00 on Mission Control. The figure is
# an ESTIMATE until the operator reads the xAI invoice (the credit line is
# labelled ``estimated``); XAI_VOICE_COST_PER_MIN overrides it. One owner of
# the rate, like every other price in this module.
# Dec 22 2026: $0.08 is the published grok-voice-3.0 rate (docs.x.ai pricing,
# "Speech to Speech"), the model Mira is pinned to; it was a $0.05 guess.
VOICE_AGENT_COST_PER_MIN = 0.08
VOICE_AGENT_RATE_BASIS = "estimated"


def voice_agent_rate_per_min() -> float:
    """The Voice Agent rate per session minute (env override, else the
    estimate above)."""
    try:
        return float(os.getenv("XAI_VOICE_COST_PER_MIN", "").strip() or VOICE_AGENT_COST_PER_MIN)
    except ValueError:
        return VOICE_AGENT_COST_PER_MIN

# xAI Grok pricing per 1M tokens (input/output/cached_input).
# Only models actually reachable by the current code are listed — historical
# ids (grok-2, grok-3, grok-3-mini, grok-4.20-0309-*) were pruned April 2026
# once the audit confirmed no live call site resolves to them.
# Cached-input rates (July 2026 docs) apply when usage reports
# prompt_tokens_details.cached_tokens — see _estimate_grok_cost.
GROK_PRICING = {
    # Grok 4.3 — current network default (released 2026-04-30). Always-on
    # reasoning, 1M context. Prefer over 4.5 for daily digests (cheaper +
    # larger context); 4.5 is opt-in for hard agentic paths.
    "grok-4.3": {
        "input_per_1m": 1.25,
        "output_per_1m": 2.50,
        "cached_input_per_1m": 0.20,
    },
    # Grok 4.5 (July 16 2026) — frontier coding/agentic. Higher unit cost,
    # 500k context, reasoning_effort low|medium|high (default high).
    # Wired for selective use; do NOT flip network digest default without
    # a measured A/B (landmine #17 for any prompt-quality change).
    "grok-4.5": {
        "input_per_1m": 2.00,
        "output_per_1m": 6.00,
        "cached_input_per_1m": 0.30,
    },
    # Grok 4.6 (August 12 2026) — post-training upgrade over 4.5, not a
    # larger base model: 500k context, an added `xhigh` reasoning level,
    # tuned for long-running agents and coding. Same list price as 4.5.
    # Wired for the modern_investing SCRIPT-stage A/B only. Do NOT promote
    # it to any digest/fetch stage without measuring hallucination rate
    # first: the network's reason for holding digests on 4.3 is that 4.5
    # regressed confident-hallucination 25% -> 54%, and 4.6 is built on
    # 4.5's post-training — there is no evidence either way yet.
    "grok-4.6": {
        "input_per_1m": 2.00,
        "output_per_1m": 6.00,
        "cached_input_per_1m": 0.50,
    },
    # Grok 4.7 (released 2026-09-21). Operator-directed successor to 4.6 at
    # the SAME list price, so a widening is a quality-and-latency decision
    # and never a cost one. Priced here BEFORE any stage uses it, which is
    # playbook rule 4 and the lesson of the retired grok-4-1-fast slug: it
    # was mis-costed 6x for three months because nothing priced it first.
    # Correct these numbers the moment xAI publishes different ones —
    # "same price as 4.6" is what we were told, not what we measured.
    "grok-4.7": {
        "input_per_1m": 2.00,
        "output_per_1m": 6.00,
        "cached_input_per_1m": 0.50,
    },
    # Grok 4 (legacy refusal fallback — retained because older
    # credit_usage JSONs still report it, and _estimate_grok_cost may be
    # re-run against them).
    "grok-4": {"input_per_1m": 3.00, "output_per_1m": 15.00},
    # Grok 4.20 — fully superseded by 4.3 (primary, synth, and tool-use
    # paths all migrated). Pricing entries retained because historical
    # credit_usage JSONs reference these ids; cost re-scoring against
    # those files would silently zero out without these rows.
    # `grok-4.20-reasoning` is also still the configured refusal fallback
    # (genuinely different snapshot from grok-4.3).
    "grok-4.20-non-reasoning": {"input_per_1m": 2.00, "output_per_1m": 6.00},
    "grok-4.20-reasoning": {"input_per_1m": 2.00, "output_per_1m": 6.00},
    "grok-4.20-multi-agent": {"input_per_1m": 2.00, "output_per_1m": 6.00},
    # Dated beta snapshot — still referenced in ~40 historical usage JSONs
    "grok-4.20-beta-0309-non-reasoning": {"input_per_1m": 2.00, "output_per_1m": 6.00},
    # Grok 4.1 Fast — reviewer
    # RETIRED 2026-05-15: xAI redirects these slugs to grok-4.3 (reasoning
    # effort none/low) and bills at grok-4.3 rates. Rows kept ONLY so
    # pre-retirement credit files re-score correctly; no live call site may
    # use them (the episode reviewer moved to an explicit grok-4.3 pin in
    # the 2026-08-18 LLM usage review — usage after 05-15 under these slugs
    # was silently under-costed ~6x).
    "grok-4-1-fast-non-reasoning": {"input_per_1m": 0.20, "output_per_1m": 0.50},
    "grok-4-1-fast-reasoning": {"input_per_1m": 0.20, "output_per_1m": 0.50},
}


def create_tracker(show_name: str, episode_num: int) -> dict:
    """Create a fresh per-episode usage tracker."""
    return {
        "date": datetime.date.today().isoformat(),
        "show": show_name,
        "episode_number": episode_num,
        "services": {
            "grok_api": {
                "model": "",
                "x_thread_generation": {
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "estimated_cost_usd": 0.0,
                },
                "podcast_script_generation": {
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "estimated_cost_usd": 0.0,
                },
                "total_tokens": 0,
                "total_cost_usd": 0.0,
            },
            "tts_api": {
                "provider": "elevenlabs",
                "characters": 0,
                "estimated_cost_usd": 0.0,
            },
            "x_api": {
                "search_calls": 0,
                "post_calls": 0,
                "total_calls": 0,
            },
            # Grok Imagine scene generation. Added July 28 2026 — image
            # spend was the single largest hole in the per-episode
            # figure: grok_imagine.py logged its own cost but nothing
            # ever fed it back to the tracker, so a run that spent
            # ~$0.16 on images reported $0.00 for them.
            "image_api": {
                "provider": "grok-imagine",
                "model": "",
                "images_generated": 0,
                "estimated_cost_usd": 0.0,
            },
            # xAI server-side search tools (x_search / web_search via the
            # Responses API). Billed PER SOURCE consulted on top of
            # tokens. Added July 29 2026 — flagged as uncounted by the
            # July 24 pass and still missing after the July 28 cost fix,
            # so every search-fetching show under-reported its spend.
            "search_api": {
                "provider": "xai",
                "calls": 0,
                "sources": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "estimated_cost_usd": 0.0,
            },
        },
        # Informational only — render minutes are compute, not a billed
        # API line, but they are the other half of "what did this
        # episode cost" and were invisible before.
        "render": {
            "video_seconds": 0.0,
        },
        "refusal_fallbacks": {
            "count": 0,
            "events": [],  # list of {"stage": ..., "model": ...}
        },
        "total_estimated_cost_usd": 0.0,
    }


def record_refusal_fallback(tracker: dict, stage: str, model: str) -> None:
    """Record that the refusal-fallback model fired for a given stage.

    Spikes in this counter are a cost signal (fallback model may be priced
    differently) and a prompt-regression signal (primary is refusing more
    often). Keeping a structured event log is cheaper than parsing tracker
    step names after the fact.
    """
    rf = tracker.setdefault(
        "refusal_fallbacks", {"count": 0, "events": []}
    )
    rf["count"] = int(rf.get("count", 0)) + 1
    rf.setdefault("events", []).append({"stage": stage, "model": model})


def _usage_number(obj: object, *names: str) -> float:
    """First numeric attribute or key among *names*, else 0."""
    for name in names:
        value = obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return 0.0


def billed_usage(usage: object) -> dict:
    """What xAI billed beyond the prompt and the visible answer.

    Dec 22 2026: xAI reports reasoning OUTSIDE the completion count (its own
    example is 32 prompt + 9 completion + 94 reasoning = 135 total) and bills
    it, so a cost built from ``completion_tokens`` misses it entirely.
    Returns ``reasoning_tokens`` and, when xAI priced the request itself,
    ``cost_usd``; a key is absent when the reply did not report it. Accepts
    the SDK object, a plain dict, and a dict this function already filled.
    """
    out: dict = {}
    if usage is None:
        return out
    reasoning = _usage_number(usage, "reasoning_tokens")
    if not reasoning:
        for name in ("completion_tokens_details", "output_tokens_details"):
            details = usage.get(name) if isinstance(usage, dict) else getattr(usage, name, None)
            if details is not None:
                reasoning = _usage_number(details, "reasoning_tokens")
            if reasoning:
                break
    if reasoning > 0:
        out["reasoning_tokens"] = int(reasoning)
    ticks = _usage_number(usage, "cost_in_usd_ticks")
    cost = ticks / USD_TICKS_PER_DOLLAR if ticks > 0 else _usage_number(usage, "cost_usd")
    if cost > 0:
        out["cost_usd"] = cost
    return out


def _note_newly_counted(tracker: dict, recorded: float, before: float) -> None:
    """Keep how much of a cost line the pre-Dec-22 formula would have missed.

    The weekly spending limits (``max_weekly_cost_usd``) were chosen against
    those lower figures, and a show over its limit skips its episode. The
    breaker subtracts this, so counting the whole bill never silences a show.
    """
    tracker["newly_counted_usd"] = round(
        float(tracker.get("newly_counted_usd", 0.0) or 0.0) + recorded - before, 6)


def _estimate_grok_cost(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    cached_tokens: int = 0,
) -> float:
    """Estimate cost for a Grok API call based on model pricing.

    When *cached_tokens* > 0 and the model row has ``cached_input_per_1m``,
    those tokens are billed at the cached rate and the remainder of
    *prompt_tokens* at the full input rate (xAI prompt-cache accounting).
    """
    pricing = GROK_PRICING.get(model)
    if not pricing:
        return 0.0
    cached = max(0, min(int(cached_tokens or 0), int(prompt_tokens or 0)))
    uncached = max(0, int(prompt_tokens or 0) - cached)
    cached_rate = pricing.get("cached_input_per_1m")
    if cached and cached_rate is not None:
        input_cost = (uncached / 1_000_000) * pricing["input_per_1m"]
        input_cost += (cached / 1_000_000) * float(cached_rate)
    else:
        input_cost = (prompt_tokens / 1_000_000) * pricing["input_per_1m"]
    output_cost = (completion_tokens / 1_000_000) * pricing["output_per_1m"]
    return input_cost + output_cost


def record_llm_usage(
    tracker: dict,
    step: str,
    prompt_tokens: int,
    completion_tokens: int,
    estimated_cost_usd: float = 0.0,
    model: str = "",
    cached_tokens: int = 0,
    billed: object = None,
) -> None:
    """Record LLM token usage for a generation step.

    *billed* is the reply's usage (SDK object or dict). xAI's own price for
    the request wins when the reply carries one; otherwise its reasoning
    tokens are priced as output (see :func:`billed_usage`).

    *step* should be ``"x_thread_generation"`` or
    ``"podcast_script_generation"``.

    If *estimated_cost_usd* is 0 and *model* is provided, cost is
    estimated from the Grok pricing table (including cached-input rates
    when *cached_tokens* is reported).
    """
    grok = tracker["services"]["grok_api"]
    if model:
        # File-level "model" is last-write-wins and CANNOT represent a
        # split-model episode (2026-08-19: dp_pod's 4.3 digest tokens were
        # labeled grok-4.6 because the 4.6 script recorded last). Keep the
        # field for back-compat, but "models" carries every model that
        # billed this episode, and each stage entry records its own below —
        # that per-stage id is what lets analytics segment quality/cost by
        # model era (the RENDER_LOOK_VERSION pattern applied to LLMs).
        grok["model"] = model
        models = grok.setdefault("models", [])
        if model not in models:
            models.append(model)
    if step not in grok:
        grok[step] = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "cached_tokens": 0,
            "estimated_cost_usd": 0.0,
        }
    if model:
        grok[step]["model"] = model
    grok[step]["prompt_tokens"] += prompt_tokens
    grok[step]["completion_tokens"] += completion_tokens
    grok[step]["total_tokens"] += prompt_tokens + completion_tokens
    if cached_tokens:
        grok[step]["cached_tokens"] = (
            int(grok[step].get("cached_tokens", 0) or 0) + int(cached_tokens)
        )
        grok["cached_tokens"] = (
            int(grok.get("cached_tokens", 0) or 0) + int(cached_tokens)
        )

    extra = billed_usage(billed)
    reasoning = int(extra.get("reasoning_tokens", 0))
    if reasoning:
        grok[step]["reasoning_tokens"] = (
            int(grok[step].get("reasoning_tokens", 0) or 0) + reasoning
        )
        grok[step]["total_tokens"] += reasoning

    cost_before = float(grok[step]["estimated_cost_usd"])
    if estimated_cost_usd > 0:
        grok[step]["estimated_cost_usd"] += estimated_cost_usd
    elif extra.get("cost_usd"):
        grok[step]["estimated_cost_usd"] += extra["cost_usd"]
        grok[step]["billed_calls"] = int(grok[step].get("billed_calls", 0) or 0) + 1
    elif model:
        grok[step]["estimated_cost_usd"] += _estimate_grok_cost(
            model, prompt_tokens, completion_tokens + reasoning,
            cached_tokens=cached_tokens,
        )
    if extra and not estimated_cost_usd:
        _note_newly_counted(
            tracker, float(grok[step]["estimated_cost_usd"]) - cost_before,
            _estimate_grok_cost(model, prompt_tokens, completion_tokens,
                                cached_tokens=cached_tokens))


def record_llm_usage_from_meta(tracker: dict | None, step: str, meta: dict | None) -> bool:
    """Record one ``engine.generator._call_grok`` call from its ``meta``.

    Oct 2 2026: the scene-brief and YouTube-title calls received
    ``(text, meta)`` and discarded ``meta`` — one LLM call each per video
    episode, billed and recorded nowhere. This is the one place that
    turns a ``_call_grok`` meta (``model`` + ``usage``) into a tracker
    line, so a new best-effort call site needs one line, not a copy of
    the usage-key dance. A ``None`` tracker or a meta without usage is a
    no-op (returns False) — the call sites stay byte-identical when no
    tracker is passed.
    """
    if tracker is None or not isinstance(meta, dict):
        return False
    usage = meta.get("usage") or {}
    if not isinstance(usage, dict) or not usage:
        return False
    try:
        record_llm_usage(
            tracker,
            step,
            int(usage.get("prompt_tokens", 0) or 0),
            int(usage.get("completion_tokens", 0) or 0),
            model=str(meta.get("model") or ""),
            cached_tokens=int(usage.get("cached_tokens", 0) or 0),
            billed=usage,
        )
    except Exception as exc:  # noqa: BLE001 — accounting never breaks a call
        logger.warning("LLM usage accounting failed for %s (non-fatal): %s", step, exc)
        return False
    return True


def record_translation_usage(tracker: dict | None, step: str) -> int:
    """Record every ``engine.translate`` call since the last take as *step*
    and return how many were recorded.

    Dec 30 2026: the translation helper (full tracks, translated titles, a
    Short's headline) threw its usage away; xAI's own books showed it at
    about $2 a day. A ``None`` tracker leaves the calls for the next caller
    that has a credit file. Never raises.
    """
    if tracker is None:
        return 0
    try:
        from engine import translate

        grok = tracker["services"]["grok_api"]
        cost_before = float((grok.get(step) or {}).get("estimated_cost_usd") or 0.0)
        new_before = float(tracker.get("newly_counted_usd", 0.0) or 0.0)
        count = sum(1 for meta in translate.drain_usage()
                    if record_llm_usage_from_meta(tracker, step, meta))
        if count:
            # None of it was counted before, so none of it may trip a weekly
            # spending limit chosen against the old figures.
            added = float(grok[step].get("estimated_cost_usd") or 0.0) - cost_before
            tracker["newly_counted_usd"] = round(new_before + added, 6)
        return count
    except Exception as exc:  # noqa: BLE001 — accounting never breaks a call
        logger.warning("translation usage accounting failed for %s (non-fatal): %s", step, exc)
        return 0


def record_tts_usage(
    tracker: dict, characters: int, provider: str = "elevenlabs"
) -> None:
    """Record TTS character usage."""
    tts = tracker["services"]["tts_api"]
    tts["provider"] = provider
    tts["characters"] += characters


def record_x_post(tracker: dict) -> None:
    """Increment the X API post counter."""
    tracker["services"]["x_api"]["post_calls"] += 1


def record_image_usage(
    tracker: dict,
    images_generated: int,
    cost_usd: float,
    model: str = "",
    provider: str = "grok-imagine",
) -> None:
    """Record Grok Imagine scene generation.

    ``engine/grok_imagine.py`` already computes the per-batch cost from
    ``MODEL_COST_USD``; this is the missing wire that carries it into
    the episode's credit summary. Callers are additive — a show that
    generates images in several passes (16:9 then 9:16) calls this once
    per pass.
    """
    images = tracker["services"].setdefault(
        "image_api",
        {
            "provider": provider,
            "model": "",
            "images_generated": 0,
            "estimated_cost_usd": 0.0,
        },
    )
    if model:
        images["model"] = model
    images["provider"] = provider
    images["images_generated"] += int(images_generated or 0)
    images["estimated_cost_usd"] += float(cost_usd or 0.0)


def record_motion_clip_usage(
    tracker: dict,
    clips: int,
    cost_usd: float,
    provider: str = "grok-imagine-video",
    model: str = "",
) -> None:
    """Record Grok Imagine VIDEO clip generation (the hook-Short motion open).

    Oct 2 2026: ``engine/hook_short_motion.py`` priced every clip and
    ``engine/pipeline.record_youtube_outcomes`` wrote the figure as a
    per-episode METRIC — but a metric is not a cost line. Nothing carried
    it into the credit tracker, so ~$0.28/episode on the three opted-in
    shows (~$25/mo at full rate) was absent from every credit file and
    from the dashboard rollup. Same shape as :func:`record_image_usage`;
    additive, so a retry that spends twice records both attempts. A
    request that billed but landed no clip still counts (clips=0,
    cost>0) — the spend is real even when the Short opened on stills.
    """
    motion = tracker["services"].setdefault(
        "motion_api",
        {
            "provider": provider,
            "model": "",
            "clips_generated": 0,
            "estimated_cost_usd": 0.0,
        },
    )
    if model:
        motion["model"] = model
    motion["provider"] = provider
    motion["clips_generated"] += int(clips or 0)
    motion["estimated_cost_usd"] = round(
        float(motion.get("estimated_cost_usd", 0.0) or 0.0) + float(cost_usd or 0.0), 6
    )


def record_search_usage(
    tracker: dict,
    calls: int,
    sources: int,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    model: str = "",
    reasoning_tokens: int = 0,
    posts_fetched: int = 0,
    users_fetched: int = 0,
    web_calls: int = 0,
    billed_usd: float = 0.0,
) -> None:
    """Record xAI server-side search-tool usage (x_search / web_search).

    Dec 22 2026: *posts_fetched* / *users_fetched* / *web_calls* are what
    xAI bills the tools on, and *billed_usd* is its own price for the
    requests. Its documentation does not say whether that price includes the
    tool fees, so the larger of it and our own sum is recorded and both are
    kept in the file. A reply with none of these counts is priced per call,
    as before.

    ``digests/xai_grok.py`` accumulates this per process because the
    fetch layer has no tracker reference; run_show drains it once per
    episode. Additive — a show that fetches several X accounts drains one
    combined total.

    Token cost is priced through the normal Grok table when *model* is
    known; the per-call fee (and the per-source fee, when xAI reports a
    source count) is the part that was invisible.
    """
    search = tracker["services"].setdefault(
        "search_api",
        {
            "provider": "xai", "calls": 0, "sources": 0,
            "prompt_tokens": 0, "completion_tokens": 0,
            "estimated_cost_usd": 0.0,
        },
    )
    search["calls"] += int(calls or 0)
    search["sources"] += int(sources or 0)
    search["prompt_tokens"] += int(prompt_tokens or 0)
    search["completion_tokens"] += int(completion_tokens or 0)

    def _env_rate(env_name: str, default: float) -> float:
        try:
            return float(os.getenv(env_name, "").strip() or default)
        except ValueError:
            return default

    per_call = _env_rate("XAI_SEARCH_COST_PER_CALL", SEARCH_COST_PER_CALL)
    per_source = _env_rate("XAI_SEARCH_COST_PER_SOURCE", SEARCH_COST_PER_SOURCE)
    # Per-call is the live 2026 billing model; per-source only contributes
    # if xAI ever reports source counts again (currently always 0).
    items = int(posts_fetched or 0) + int(users_fetched or 0) + int(web_calls or 0)
    if items:
        cost = (
            int(posts_fetched or 0) * X_SEARCH_COST_PER_POST
            + int(users_fetched or 0) * X_SEARCH_COST_PER_USER
            + int(web_calls or 0) * per_call
        )
    else:
        cost = int(calls or 0) * per_call
    cost += int(sources or 0) * per_source
    if model and (prompt_tokens or completion_tokens or reasoning_tokens):
        cost += _estimate_grok_cost(
            model, prompt_tokens, int(completion_tokens or 0) + int(reasoning_tokens or 0))
    for key, value in (("reasoning_tokens", reasoning_tokens),
                       ("posts_fetched", posts_fetched),
                       ("users_fetched", users_fetched),
                       ("web_calls", web_calls)):
        if value:
            search[key] = int(search.get(key, 0) or 0) + int(value)
    if billed_usd:
        search["billed_usd"] = round(
            float(search.get("billed_usd", 0.0) or 0.0) + float(billed_usd), 6)
        search["computed_usd"] = round(
            float(search.get("computed_usd", 0.0) or 0.0) + cost, 6)
        cost = max(cost, float(billed_usd))
    if items or reasoning_tokens or billed_usd:
        _note_newly_counted(
            tracker, cost,
            int(calls or 0) * per_call + int(sources or 0) * per_source
            + _estimate_grok_cost(model, prompt_tokens, completion_tokens))
    search["estimated_cost_usd"] = round(
        float(search.get("estimated_cost_usd", 0.0) or 0.0) + cost, 6
    )


def record_voice_agent_usage(
    tracker: dict,
    minutes: float,
    sessions: int = 1,
    rate_per_min: float | None = None,
    provider: str = "xai-voice-agent",
) -> None:
    """Record xAI Voice Agent session minutes (Mira's rooms).

    Nov 3 2026: a live room is ONE session (Mira; the guest is a browser),
    a rehearsal room is TWO (Mira and the fixture guest), a narration take
    is one short session each. Additive, so a room file can take the
    narration minutes after the room's own. The cost is ``minutes × rate``
    at :func:`voice_agent_rate_per_min`, and the line carries ``basis:
    estimated`` until the invoice is read — a reader must never take it for
    a measured figure.
    """
    rate = float(rate_per_min) if rate_per_min is not None else voice_agent_rate_per_min()
    agent = tracker["services"].setdefault(
        "voice_agent",
        {
            "provider": provider,
            "minutes": 0.0,
            "sessions": 0,
            "rate_per_min": rate,
            "basis": VOICE_AGENT_RATE_BASIS,
            "estimated_cost_usd": 0.0,
        },
    )
    agent["provider"] = provider
    agent["rate_per_min"] = rate
    agent["basis"] = VOICE_AGENT_RATE_BASIS
    agent["minutes"] = round(float(agent.get("minutes", 0.0) or 0.0) + float(minutes or 0.0), 2)
    agent["sessions"] = int(agent.get("sessions", 0) or 0) + int(sessions or 0)
    agent["estimated_cost_usd"] = round(
        float(agent.get("estimated_cost_usd", 0.0) or 0.0) + float(minutes or 0.0) * rate, 6
    )


def record_render_seconds(tracker: dict, seconds: float) -> None:
    """Record video render wall-clock. Informational — never priced."""
    render = tracker.setdefault("render", {"video_seconds": 0.0})
    render["video_seconds"] = round(
        float(render.get("video_seconds", 0.0) or 0.0) + float(seconds or 0.0), 1
    )


def save_usage(
    tracker: dict, output_dir: Path, filename: str | None = None
) -> Path | None:
    """Finalize cost calculations and write the tracker to a JSON file.

    *filename* overrides the per-episode ``credit_usage_<date>_epNNN.json``
    convention for trackers that are not episodes (the daily-audit
    reviewer writes one dated ``credit_usage_<date>_review.json`` per run
    day). The default is byte-identical to the legacy behaviour.

    Returns the path to the saved file, or ``None`` on error.
    """
    try:
        grok = tracker["services"]["grok_api"]
        # Sum EVERY recorded step, not just the two original ones.
        #
        # Until July 28 2026 this summed only ``x_thread_generation`` and
        # ``podcast_script_generation`` — so the outline call, every
        # truncation/expansion retry, the anti-repetition retry and the
        # refusal-fallback call were all recorded in the file and then
        # silently dropped from the total. On SpaceX Ep047 that hid 47%
        # of the episode's LLM spend ($0.0269 reported vs $0.0503
        # actually recorded). Retries are exactly the spend an operator
        # needs to see, because they are the part that is fixable.
        steps = [
            (name, value) for name, value in grok.items()
            if isinstance(value, dict) and "estimated_cost_usd" in value
        ]
        grok["total_tokens"] = sum(v.get("total_tokens", 0) or 0 for _, v in steps)
        grok["total_cost_usd"] = sum(
            v.get("estimated_cost_usd", 0.0) or 0.0 for _, v in steps
        )

        x_api = tracker["services"]["x_api"]
        x_api["total_calls"] = x_api["search_calls"] + x_api["post_calls"]

        # TTS cost — rate depends on provider (ElevenLabs vs Grok TTS;
        # Grok is ~36× cheaper per character so the provider switch matters
        # for accurate per-episode cost reporting).
        tts = tracker["services"]["tts_api"]
        # A run that never reached TTS has no recorded provider — label it
        # "none" instead of the legacy "elevenlabs" default, which read as
        # a provider regression on Grok-TTS shows (SpaceX July 21 2026
        # abort log: "TTS (elevenlabs): 0 chars").
        provider = tts.get("provider") or (
            "none" if not tts.get("characters") else "elevenlabs"
        )
        rate_per_1k = TTS_PROVIDER_PRICING.get(provider, ELEVENLABS_COST_PER_1K_CHARS)
        tts["estimated_cost_usd"] = (tts["characters"] / 1000) * rate_per_1k

        # Also keep legacy key for backward compatibility (the dashboard
        # historically read `services.elevenlabs_api`; we mirror the tts
        # block under that key regardless of provider so that path keeps
        # working).
        if "elevenlabs_api" not in tracker["services"]:
            tracker["services"]["elevenlabs_api"] = tts

        images = tracker["services"].get("image_api") or {}
        image_cost = float(images.get("estimated_cost_usd", 0.0) or 0.0)
        search = tracker["services"].get("search_api") or {}
        search_cost = float(search.get("estimated_cost_usd", 0.0) or 0.0)
        # Hook-Short motion clips (Oct 2 2026) — see record_motion_clip_usage.
        motion = tracker["services"].get("motion_api") or {}
        motion_cost = float(motion.get("estimated_cost_usd", 0.0) or 0.0)
        # Voice Agent minutes (Nov 3 2026) — see record_voice_agent_usage.
        agent = tracker["services"].get("voice_agent") or {}
        agent_cost = float(agent.get("estimated_cost_usd", 0.0) or 0.0)

        tracker["total_estimated_cost_usd"] = (
            grok["total_cost_usd"] + tts["estimated_cost_usd"]
            + image_cost + search_cost + motion_cost + agent_cost
        )

        # Write file
        if not filename:
            filename = f"credit_usage_{tracker['date']}_ep{tracker['episode_number']:03d}.json"
        filepath = output_dir / filename
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(tracker, f, indent=2)

        # Log summary
        logger.info("=" * 60)
        logger.info("CREDIT USAGE SUMMARY")
        logger.info("=" * 60)
        # One line per step. The ``x_thread_generation`` KEY is retained
        # for dashboard/back-compat, but it has always held the DIGEST
        # call — it is written on every run, including the majority of
        # shows that post nothing to X — so the label said "X Thread"
        # on runs with zero X calls. Label from the work, not the key.
        for name, value in sorted(steps, key=lambda kv: -kv[1].get("estimated_cost_usd", 0.0)):
            logger.info(
                "Grok API [%s] (%s): %d tokens ($%.4f)",
                grok.get("model", "unknown"),
                _STEP_LABELS.get(name, name.replace("_", " ")),
                value.get("total_tokens", 0) or 0,
                value.get("estimated_cost_usd", 0.0) or 0.0,
            )
        logger.info(
            "TTS (%s): %d chars ($%.4f)",
            provider,
            tts["characters"],
            tts["estimated_cost_usd"],
        )
        if images.get("images_generated") or image_cost:
            logger.info(
                "Images (%s): %d images ($%.4f)",
                images.get("model") or images.get("provider", "grok-imagine"),
                images.get("images_generated", 0) or 0,
                image_cost,
            )
        if motion.get("clips_generated") or motion_cost:
            logger.info(
                "Motion clips (%s): %d clip(s) ($%.4f)",
                motion.get("model") or motion.get("provider", "grok-imagine-video"),
                motion.get("clips_generated", 0) or 0,
                motion_cost,
            )
        if agent.get("minutes") or agent_cost:
            logger.info(
                "Voice Agent (%s): %.1f min over %d session(s) ($%.4f, %s at $%.3f/min)",
                agent.get("provider", "xai-voice-agent"),
                float(agent.get("minutes", 0.0) or 0.0),
                int(agent.get("sessions", 0) or 0),
                agent_cost,
                agent.get("basis", VOICE_AGENT_RATE_BASIS),
                float(agent.get("rate_per_min", 0.0) or 0.0),
            )
        if search.get("calls") or search_cost:
            logger.info(
                "Search tools (xAI): %d call(s), %d source(s) ($%.4f)",
                search.get("calls", 0) or 0,
                search.get("sources", 0) or 0,
                search_cost,
            )
        render_seconds = float(
            (tracker.get("render") or {}).get("video_seconds", 0.0) or 0.0
        )
        if render_seconds:
            logger.info(
                "Video render: %.1f min (compute, not billed)", render_seconds / 60
            )
        logger.info(
            "X API: %d calls (search: %d, post: %d)",
            x_api["total_calls"],
            x_api["search_calls"],
            x_api["post_calls"],
        )
        rf = tracker.get("refusal_fallbacks") or {}
        if rf.get("count"):
            logger.warning(
                "Refusal fallback fired %d time(s): %s",
                rf["count"],
                ", ".join(f"{e['stage']}->{e['model']}" for e in rf.get("events", [])),
            )
        logger.info("TOTAL ESTIMATED COST: $%.4f", tracker["total_estimated_cost_usd"])
        logger.info("=" * 60)
        logger.info("Credit usage saved to %s", filepath)

        return filepath

    except Exception as exc:
        logger.error("Failed to save credit usage: %s", exc, exc_info=True)
        return None
