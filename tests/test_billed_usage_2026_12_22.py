"""Dec 22 2026: the credit files recorded about $12 a day while the xAI
account was charged about twice that. Three parts of a bill were missing:
reasoning tokens (reported outside the completion count), X search (billed
per post fetched, recorded as one call) and xAI's own price for a request.
"""

from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from engine.tracking import (
    USD_TICKS_PER_DOLLAR, billed_usage, create_tracker, record_llm_usage,
    record_llm_usage_from_meta, record_search_usage,
)


def _chat(prompt=32, completion=9, reasoning=94, ticks=None):
    """The usage object in xAI's API reference: 32 + 9 + 94 = 135."""
    return NS(prompt_tokens=prompt, completion_tokens=completion,
              total_tokens=prompt + completion + reasoning,
              completion_tokens_details=NS(reasoning_tokens=reasoning),
              prompt_tokens_details=NS(cached_tokens=0),
              cost_in_usd_ticks=ticks)


class TestBilledUsage:
    def test_reads_reasoning_and_the_price(self):
        got = billed_usage(_chat(ticks=USD_TICKS_PER_DOLLAR // 4))
        assert got == {"reasoning_tokens": 94, "cost_usd": 0.25}

    def test_responses_shape_and_dicts(self):
        assert billed_usage({"output_tokens_details": {"reasoning_tokens": 110}}) == {
            "reasoning_tokens": 110}

    def test_reads_back_its_own_output(self):
        first = billed_usage(_chat(ticks=5))
        assert billed_usage(first) == first

    @pytest.mark.parametrize("usage", [None, {}, NS(), {"cost_in_usd_ticks": None}])
    def test_absent_stays_absent(self, usage):
        """Not reported is not zero."""
        assert billed_usage(usage) == {}


class TestLlmCost:
    def test_xais_price_wins(self):
        t = create_tracker("T", 1)
        record_llm_usage(t, "s", 1000, 100, model="grok-4.3",
                         billed=_chat(ticks=USD_TICKS_PER_DOLLAR))
        step = t["services"]["grok_api"]["s"]
        assert step["estimated_cost_usd"] == pytest.approx(1.0)
        assert step["billed_calls"] == 1

    def test_reasoning_is_priced_as_output_without_a_price(self):
        t = create_tracker("T", 1)
        record_llm_usage(t, "s", 0, 100, model="grok-4.3",
                         billed={"reasoning_tokens": 300})
        step = t["services"]["grok_api"]["s"]
        assert step["estimated_cost_usd"] == pytest.approx(400 * 2.5 / 1e6)
        assert step["completion_tokens"] == 100, "the visible count keeps its meaning"
        assert step["reasoning_tokens"] == 300 and step["total_tokens"] == 400

    def test_a_reply_without_the_new_fields_costs_what_it_did(self):
        a, b = create_tracker("T", 1), create_tracker("T", 1)
        record_llm_usage(a, "s", 1000, 100, model="grok-4.3")
        record_llm_usage(b, "s", 1000, 100, model="grok-4.3", billed={"prompt_tokens": 1000})
        assert a["services"]["grok_api"]["s"] == b["services"]["grok_api"]["s"]

    def test_meta_path_carries_it(self):
        t = create_tracker("T", 1)
        assert record_llm_usage_from_meta(t, "s", {"model": "grok-4.3", "usage": {
            "prompt_tokens": 1, "completion_tokens": 1, "cost_usd": 0.5}})
        assert t["services"]["grok_api"]["s"]["estimated_cost_usd"] == pytest.approx(0.5)


class TestSearchCost:
    def test_posts_are_billed_not_calls(self):
        """The Oct 12 probe: one SpaceX leads request read 85 posts."""
        t = create_tracker("T", 1)
        record_search_usage(t, calls=1, sources=0, posts_fetched=85)
        s = t["services"]["search_api"]
        assert s["estimated_cost_usd"] == pytest.approx(0.425)
        assert s["posts_fetched"] == 85

    def test_a_price_below_our_sum_does_not_lower_it(self):
        """The docs do not say whether the price includes tool fees."""
        t = create_tracker("T", 1)
        record_search_usage(t, calls=1, sources=0, posts_fetched=10, billed_usd=0.01)
        s = t["services"]["search_api"]
        assert s["estimated_cost_usd"] == pytest.approx(0.05)
        assert s["billed_usd"] == pytest.approx(0.01)
        assert s["computed_usd"] == pytest.approx(0.05)

    def test_a_higher_price_wins(self):
        t = create_tracker("T", 1)
        record_search_usage(t, calls=1, sources=0, posts_fetched=10, billed_usd=0.08)
        assert t["services"]["search_api"]["estimated_cost_usd"] == pytest.approx(0.08)

    def test_a_response_reaches_the_tracker(self):
        from digests.xai_grok import _record_search_usage, drain_search_usage, search_billing
        drain_search_usage()
        for _ in range(2):
            _record_search_usage(NS(usage=NS(
                input_tokens=100, output_tokens=10,
                output_tokens_details=NS(reasoning_tokens=40),
                cost_in_usd_ticks=USD_TICKS_PER_DOLLAR // 100,
                server_side_tool_usage_details={
                    "x_search_calls": 1, "x_posts_fetched": 5, "x_users_fetched": 1,
                    "web_search_calls": 2},
            )), 1, "grok-4.3")
        got = drain_search_usage()
        assert got["model"] == "grok-4.3"
        assert search_billing(got) == {
            "reasoning_tokens": 80, "posts_fetched": 10, "users_fetched": 2,
            "web_calls": 4, "billed_usd": pytest.approx(0.02)}
        assert not any(drain_search_usage().values()), "drained once"


def test_every_generator_call_site_passes_the_billing():
    """A site that omits it records a cost without its reasoning."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for name in ("engine/generator.py", "scripts/build_daily_edition.py", "run_show.py"):
        src = (root / name).read_text(encoding="utf-8")
        for m in re.finditer(r"record_llm_usage\(\n", src):
            depth, i = 1, m.end()
            while depth:
                depth += {"(": 1, ")": -1}.get(src[i], 0)
                i += 1
            assert "billed=" in src[m.end():i], f"{name}: {src[m.end():i][:120]}"


def test_a_run_total_for_jobs_without_a_credit_file(monkeypatch):
    import digests.xai_grok as xg
    monkeypatch.setattr(xg, "_RUN_BILLING", {"calls": 0, "usd": 0.0, "unpriced": 0})
    xg._note_run_billing(NS(usage=_chat(ticks=USD_TICKS_PER_DOLLAR // 2)))
    xg._note_run_billing(NS(usage=None))
    assert xg.run_billing() == {"calls": 2, "usd": pytest.approx(0.5), "unpriced": 1}


class TestWeeklyLimitKeepsItsBasis:
    """A show past ``max_weekly_cost_usd`` skips its episode. Counting the
    whole bill must not push a show over a limit set on the smaller figure."""

    def test_tracker_keeps_the_difference(self):
        t = create_tracker("T", 1)
        record_llm_usage(t, "s", 0, 1000, model="grok-4.3", billed={"reasoning_tokens": 3000})
        record_search_usage(t, calls=1, sources=0, posts_fetched=60)
        total = (t["services"]["grok_api"]["s"]["estimated_cost_usd"]
                 + t["services"]["search_api"]["estimated_cost_usd"])
        assert total - t["newly_counted_usd"] == pytest.approx(1000 * 2.5 / 1e6 + 0.005)

    def test_old_replies_add_no_field(self):
        t = create_tracker("T", 1)
        record_llm_usage(t, "s", 10, 10, model="grok-4.3")
        record_search_usage(t, calls=1, sources=0)
        assert "newly_counted_usd" not in t

    def test_the_rollup_carries_it_and_the_breaker_subtracts_it(self, tmp_path):
        import datetime as dt
        import importlib.util
        import json
        import sys
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location("gd", root / "scripts/generate_dashboard.py")
        gd = importlib.util.module_from_spec(spec)
        sys.modules["gd"] = gd  # its dataclasses look themselves up
        try:
            spec.loader.exec_module(gd)
        finally:
            sys.modules.pop("gd", None)
        today = dt.date.today().isoformat()
        ddir = tmp_path / "digests" / "ai_chips"
        ddir.mkdir(parents=True)
        (ddir / f"credit_usage_{today}_ep001.json").write_text(json.dumps({
            "date": today, "services": {}, "total_estimated_cost_usd": 3.0,
            "newly_counted_usd": 1.25}))
        week = gd.aggregate_costs(tmp_path, [{"slug": "ai_chips"}])["per_show"]["ai_chips"]["last_7_days"]
        assert (week["total"], week["newly_counted"]) == (3.0, 1.25)
        src = (root / "run_show.py").read_text(encoding="utf-8")
        breaker = src[src.index("Cost circuit breaker (enhanced"):src.index("Cost circuit breaker: {config.slug}")]
        assert 'show_cost.get("newly_counted"' in breaker
