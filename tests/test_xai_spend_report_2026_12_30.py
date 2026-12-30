"""Guards for the Dec 30 2026 follow-up to the xAI spending pass.

The first run of the nightly report with real keys printed, in a public
Actions log, the name and a fragment of every API key on the account. The
account also pays for work that is not this repository's. Only the keys named
as this repository's are printed by name now; the rest are one unnamed line.
The report also says which key bought which line item, and a second script
call that was billed and never recorded now records itself.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import xai_spend_report as report  # noqa: E402

OWN = "podcasts (xai-...8x8d)"
OTHER_A = "Side Project (xai-...ZZ99)"
OTHER_B = "another one (xai-...qq11)"


def _fake_req(method, path, key, body=None):
    if path.endswith("/prepaid/balance"):
        return {"total": {"val": "-50000"}, "changes": []}
    groups = body["analyticsRequest"]["groupBy"]
    if groups == ["api_key_id"]:
        series = [([OWN], [10, 20]), ([OTHER_A], [5, 5]), ([OTHER_B], [1, 0])]
    elif groups == ["description"]:
        series = [(["API grok-4.3"], [12, 20]), (["API video"], [4, 5])]
    else:
        series = [([OWN, "API grok-4.3"], [10, 20]),
                  ([OTHER_A, "API video"], [4, 5]),
                  ([OTHER_A, "API grok-4.3"], [1, 0]),
                  ([OTHER_B, "API grok-4.3"], [1, 0])]
    return {"timeSeries": [
        {"groupLabels": labels, "dataPoints": [{"values": [v]} for v in days]}
        for labels, days in series]}


def _run(monkeypatch, capsys, req=_fake_req, own=None):
    monkeypatch.setenv("XAI_MANAGEMENT_KEY", "k")
    monkeypatch.setenv("XAI_TEAM_ID", "t")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("NOTIFICATION_WEBHOOK_URL", raising=False)
    if own is None:
        monkeypatch.delenv("XAI_SPEND_OWN_KEYS", raising=False)
    else:
        monkeypatch.setenv("XAI_SPEND_OWN_KEYS", own)
    monkeypatch.setattr(report, "_req", req)
    assert report.main() == 0
    return capsys.readouterr().out


class TestThePublicLogNamesOnlyThisRepositorysKeys:
    def test_another_projects_key_is_never_named(self, monkeypatch, capsys):
        out = _run(monkeypatch, capsys)
        assert "Side Project" not in out and "another one" not in out
        assert "other keys on the account (2): $11.00" in out

    def test_no_key_fragment_is_printed(self, monkeypatch, capsys):
        out = _run(monkeypatch, capsys)
        assert "xai-" not in out
        assert "- podcasts: $30.00" in out

    def test_the_own_keys_come_from_the_variable(self, monkeypatch, capsys):
        out = _run(monkeypatch, capsys, own="Side Project")
        assert "- side project: $10.00" in out
        assert "podcasts" not in out
        assert report.own_key_names("") == ["podcasts"]
        assert report.own_key_names(" Podcasts , testing ") == ["podcasts", "testing"]

    def test_a_name_must_match_whole(self):
        assert report.own_key("podcasts (xai-...8x8d)", ["podcasts"]) == "podcasts"
        assert report.own_key("podcasts two (xai-...8x8d)", ["podcasts"]) is None


class TestWhichKeyBoughtWhat:
    def test_line_items_are_split_by_owner(self, monkeypatch, capsys):
        out = _run(monkeypatch, capsys)
        mine = out.split("### This repository's keys, by line item")[1].split("###")[0]
        others = out.split("### Other keys, by line item")[1]
        assert "API grok-4.3: $30.00" in mine and "video" not in mine
        assert "API video: $9.00" in others and "API grok-4.3: $2.00" in others

    def test_a_refused_two_way_read_keeps_the_report(self, monkeypatch, capsys):
        def req(method, path, key, body=None):
            if body and len(body["analyticsRequest"]["groupBy"]) > 1:
                raise ValueError("two groups refused")
            return _fake_req(method, path, key, body)

        out = _run(monkeypatch, capsys, req=req)
        assert "### Largest line items, every key" in out
        assert "- podcasts: $30.00" in out and "Side Project" not in out

    def test_the_day_by_day_line_is_this_repositorys(self, monkeypatch, capsys):
        out = _run(monkeypatch, capsys)
        assert "- $10  $20" in out

    def test_the_average_counts_every_key_and_says_this_repositorys(self, monkeypatch, capsys):
        out = _run(monkeypatch, capsys)
        assert "Average day, last 7, every key: $20.50 (this repository's keys: $15.00)" in out


class TestTheRepetitionRedrawOfAScriptIsRecorded:
    def test_the_call_records_itself_under_its_own_step(self):
        src = (ROOT / "engine" / "generator.py").read_text(encoding="utf-8")
        block = src.split("High repetition in podcast script")[1].split("_rep_retry = _validate_llm_output")[0]
        assert "text_retry, meta_rep = _call_grok(" in block
        assert 'record_llm_usage_from_meta(\n                tracker, "podcast_script_repetition_retry", meta_rep)' in block

    def test_the_step_has_a_label(self):
        from engine.tracking import _STEP_LABELS
        assert "podcast_script_repetition_retry" in _STEP_LABELS

    def test_the_tracker_line_carries_the_script_model(self):
        from engine.tracking import record_llm_usage_from_meta
        tracker = {"services": {"grok_api": {}}}
        meta = {"model": "grok-4.6",
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500, "cached_tokens": 0}}
        assert record_llm_usage_from_meta(tracker, "podcast_script_repetition_retry", meta)
        line = tracker["services"]["grok_api"]["podcast_script_repetition_retry"]
        assert line["model"] == "grok-4.6" and line["estimated_cost_usd"] > 0
