"""Fact-check Nov 24-30 (round 2, Dec 8 2026): Modern Investing Techniques.

- E1-E3: the Market Pulse prompt required a daily central-bank "date and
  what's priced in" line; with no article it aired a BoC cut, a hold and
  easing in a week the Bank had hiked, and a wrong decision date.
- E5: Friday's one-day S&P move aired on Sunday as "for the week".
- E6: Binance Hong Kong stocks offered "inside a TFSA".
- E4: a hedge fund's near-collapse told as CleanSpark's history.
- E10: the 14-day callback drew a lesson from the symbol and return alone,
  contradicting the trade's positive alpha.
"""
from __future__ import annotations

import datetime
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = ROOT / "shows" / "prompts"


def _load_hooks():
    spec = importlib.util.spec_from_file_location(
        "mit_hooks_factcheck_r2", ROOT / "shows" / "hooks" / "modern_investing.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


m = _load_hooks()


def _digest() -> str:
    return (PROMPTS / "modern_investing_digest.txt").read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return " ".join(text.split())


class TestCentralBankLine:
    def test_no_forced_central_bank_slot(self):
        d = _flat(_digest())
        assert "date and what's priced in" not in d
        assert "Then ALWAYS add the macro frame" not in d

    def test_pricing_and_date_only_from_a_source(self):
        d = _flat(_digest())
        assert "written only when a supplied article or the market block states it" in d
        assert "a decision date is written only as an article states it" in d
        assert "the central-bank sentence is left out, never filled" in d

    def test_system_and_script_carry_the_rule(self):
        sys_p = _flat((PROMPTS / "modern_investing_system.txt").read_text(encoding="utf-8"))
        pod = _flat((PROMPTS / "modern_investing_podcast.txt").read_text(encoding="utf-8"))
        assert "date of their next decision, unless a supplied article" in sys_p
        assert "a briefing with none gets no rate-path sentence" in pod


class TestMultiDayMoves:
    def test_one_day_move_never_the_week(self):
        d = _flat(_digest())
        pod = _flat((PROMPTS / "modern_investing_podcast.txt").read_text(encoding="utf-8"))
        sys_p = _flat((PROMPTS / "modern_investing_system.txt").read_text(encoding="utf-8"))
        assert "a one-day move is never called the week's" in d
        assert "a weekly move is spoken only when the briefing gives it" in pod
        assert "never derived from a one-day move" in sys_p


class TestToolsAndAccounts:
    def test_earlier_cited_page_rule_kept(self):
        assert "Every feature, price and availability detail is one the cited page itself describes" in _flat(_digest())

    def test_canadian_availability_only_from_a_source(self):
        d = _flat(_digest())
        assert "can be held in a TFSA, RRSP or FHSA, is written only when a supplied source states it" in d
        sys_p = _flat((PROMPTS / "modern_investing_system.txt").read_text(encoding="utf-8"))
        assert "Whether a platform is available to Canadians" in sys_p

    def test_new_tool_rule_allows_fewer_items(self):
        assert "the section carries fewer items rather than reusing a recent tool" in _flat(_digest())

    def test_pick_facts_belong_to_their_subject(self):
        assert "its history or numbers are never this pick's" in _flat(_digest())


def _tracker_with(trade: dict) -> dict:
    tracker = m._fresh_tracker()
    base = {
        "status": "closed",
        "date": (datetime.date.today() - datetime.timedelta(days=14)).isoformat(),
        "symbol": "ED", "sector": "utilities",
        "strategy": "earnings beat and price-target upgrade",
        "episode_num": 233,
    }
    base.update(trade)
    tracker["trades"].append(base)
    return tracker


class TestCallbackCarriesTheOutcome:
    def test_alpha_and_index_are_supplied(self):
        cb = m._build_narrative_callback(_tracker_with(
            {"pnl_pct": -1.06, "alpha_pct": 7.94, "nasdaq_return_pct": -9.0}))
        assert "-1.06%" in cb
        assert "alpha +7.94" in cb
        assert "BEAT the index" in cb
        assert "NASDAQ -9.00%" in cb
        assert "must agree with them" in cb
        assert "draw a one-sentence lesson" not in cb

    def test_trailing_trade_is_labelled(self):
        cb = m._build_narrative_callback(_tracker_with(
            {"pnl_pct": -2.35, "alpha_pct": -3.46, "nasdaq_return_pct": 1.11}))
        assert "TRAILED the index" in cb

    def test_recorded_lesson_is_passed(self):
        cb = m._build_narrative_callback(_tracker_with(
            {"pnl_pct": 2.0, "alpha_pct": 1.0, "lesson": "Wait for volume confirmation"}))
        assert "Wait for volume confirmation" in cb

    def test_no_recorded_lesson_forbids_borrowing(self):
        cb = m._build_narrative_callback(_tracker_with(
            {"pnl_pct": -0.81, "alpha_pct": 8.19, "lesson": ""}))
        assert "No lesson was recorded" in cb
        assert "never borrow another trade's rule" in cb

    def test_missing_alpha_degrades_cleanly(self):
        cb = m._build_narrative_callback(_tracker_with({"pnl_pct": 4.44}))
        assert "ED" in cb and "+4.44%" in cb
        assert "alpha" in cb  # the agreement instruction still stands
        assert "Recorded outcome" not in cb
