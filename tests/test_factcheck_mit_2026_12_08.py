"""Modern Investing fact-check, Dec 1-7 2026 — guards.

Findings: the full-history P&L summed raw ``pnl_dollars`` with the two
covered calls (ALB, IBM) at contract size while every other trade is a
$1,000 position, so Ep248 aired -$708.13 for a $1,000-basis +$97.70 (E1);
the IBM covered call was "bought at the Saturday open" (E2); the EQIX
covered call aired as a 5-session, 8%-stop, $1,000 position (E3); and the
digest prompt asked for a dated example, a trade scenario and a
platform/feature/pricing tier whether or not a source carried one
(E5, E14, E16, E17).
"""
from __future__ import annotations

import datetime
from pathlib import Path

import pytest

from shows.hooks import modern_investing as mi

ROOT = Path(__file__).resolve().parents[1]
DIGEST_PROMPT = ROOT / "shows" / "prompts" / "modern_investing_digest.txt"
PODCAST_PROMPT = ROOT / "shows" / "prompts" / "modern_investing_podcast.txt"

# Every closed trade in api/mit_trade_ledger.json (generated 2026-12-07),
# frozen: "<exit_bar_date or -> <pnl_pct> <pnl_dollars> <eq|cc>".
_LEDGER_ROWS = (
    '- -7.49 -74.91 eq | - 4.44 44.4 eq | - -1.44 -14.4 eq | - 7.88 78.76 eq |'
    '- 0.0 0.0 eq | - -4.21 -42.13 eq | - 0.61 6.12 eq | - -3.94 -39.4 eq |'
    '- -2.94 -29.4 eq | - 1.88 18.76 eq | - 0.42 4.16 eq | - -5.87 -58.71 eq |'
    '- -4.38 -43.75 eq | - 1.69 16.88 eq | - 13.36 133.63 eq | - 0.4 4.0 eq |'
    '- 0.45 4.48 eq | - 4.81 48.08 eq | - 5.23 52.27 eq | - -11.35 -113.5 eq |'
    '- -1.81 -18.14 eq | - 4.86 48.55 eq | - 0.14 1.36 eq | - 8.77 87.67 eq |'
    '- 8.66 86.63 eq | - 1.46 14.62 eq | - -1.0 -10.05 eq | - 20.11 201.11 eq |'
    '- 0.93 9.28 eq | - 1.48 14.76 eq | - -3.61 -36.13 eq | - 0.17 1.68 eq |'
    '- -11.8 -117.96 eq | - 0.02 0.2 eq | - -1.58 -15.77 eq | - -2.07 -20.66 eq |'
    '- -0.27 -2.74 eq | - 3.44 34.41 eq | - -0.73 -7.25 eq | - 3.76 37.56 eq |'
    '2026-07-09 -2.35 -23.5 eq | 2026-07-16 -1.41 -14.1 eq | 2026-07-30 -1.45 -14.48 eq | 2026-08-06 -1.54 -15.44 eq |'
    '2026-08-06 0.99 9.87 eq | 2026-08-13 5.12 51.16 eq | 2026-08-13 0.3 3.05 eq | 2026-08-13 2.1 21.03 eq |'
    '2026-08-13 -0.81 -8.09 eq | 2026-08-13 1.94 19.42 eq | 2026-08-21 -3.7 -37.04 eq | 2026-08-24 -7.43 -74.34 eq |'
    '2026-08-19 -1.93 -19.27 eq | 2026-08-26 12.68 126.83 eq | 2026-08-27 -5.77 -57.74 eq | 2026-08-28 6.27 62.75 eq |'
    '2026-08-28 -0.78 -7.78 eq | 2026-08-28 -0.54 -5.38 eq | 2026-08-25 3.41 34.15 eq | 2026-08-26 1.36 13.62 eq |'
    '2026-08-27 -5.59 -55.94 eq | 2026-09-21 0.61 6.15 eq | 2026-09-25 8.09 80.85 eq | 2026-09-25 2.4 23.99 eq |'
    '2026-09-25 -1.92 -19.16 eq | 2026-09-28 -4.17 -41.66 eq | 2026-09-29 2.46 24.64 eq | 2026-10-01 -6.63 -66.27 eq |'
    '2026-10-02 -2.22 -22.25 eq | 2026-10-02 2.17 21.71 eq | 2026-10-05 -1.73 -17.3 eq | 2026-10-07 2.03 20.28 eq |'
    '2026-10-08 -3.6 -36.01 eq | 2026-10-09 0.87 8.71 eq | 2026-10-09 -1.95 -19.52 eq | 2026-10-09 1.01 10.13 eq |'
    '2026-10-12 -27.14 -271.4 eq | 2026-10-13 -4.61 -46.06 eq | 2026-10-14 -6.58 -65.75 eq | 2026-10-19 -3.59 -35.92 eq |'
    '2026-10-19 4.9 48.97 eq | 2026-10-19 2.78 27.81 eq | 2026-10-19 1.21 12.13 eq | 2026-10-20 1.55 15.53 eq |'
    '2026-10-21 -0.47 -4.72 eq | 2026-10-22 1.92 19.22 eq | 2026-10-23 -0.21 -2.08 eq | 2026-10-26 -1.18 -11.78 eq |'
    '2026-10-27 2.28 22.81 eq | 2026-10-28 11.77 117.74 eq | 2026-10-29 -0.06 -0.6 eq | 2026-10-30 -10.1 -100.96 eq |'
    '2026-11-20 -9.6296 -902.0 cc | 2026-10-30 3.97 39.72 eq | 2026-11-02 -6.87 -68.73 eq | 2026-11-03 -1.16 -11.6 eq |'
    '2026-11-05 -7.15 -71.48 eq | 2026-11-06 3.34 33.37 eq | 2026-11-06 4.74 47.39 eq | 2026-11-09 1.55 15.49 eq |'
    '2026-11-10 2.35 23.46 eq | 2026-11-11 1.95 19.47 eq | 2026-11-12 3.62 36.22 eq | 2026-12-04 6.0816 1490.0 cc |'
    '2026-11-13 12.82 128.16 eq | 2026-11-13 1.72 17.17 eq | 2026-11-18 -2.8 -28.04 eq | 2026-11-19 0.49 4.94 eq |'
    '2026-11-20 -8.0 -80.02 eq | 2026-11-20 -0.81 -8.13 eq | 2026-11-20 -1.06 -10.57 eq | 2026-11-24 -0.82 -8.23 eq |'
    '2026-11-27 -0.37 -3.69 eq | 2026-11-30 10.65 106.49 eq | 2026-12-01 5.71 57.13 eq | 2026-12-03 16.69 166.94 eq |'
    '2026-12-04 -0.89 -8.92 eq | 2026-12-04 3.6 35.98 eq |'
)

ALB_OPTION = {"structure": "covered_call", "expiry": "2026-11-20", "strike": 97.0,
              "premium": 4.95, "contracts": 1, "underlying_entry": 93.67,
              "capital_usd": 9367.0, "premium_received_usd": 495.0,
              "quoted_at": "2026-10-25T10:07:14+00:00"}
IBM_OPTION = {"structure": "covered_call", "expiry": "2026-12-04", "strike": 255.0,
              "premium": 4.9, "contracts": 1, "underlying_entry": 245.0,
              "capital_usd": 24500.0, "premium_received_usd": 490.0,
              "quoted_at": "2026-11-07T11:05:53+00:00"}


def _ledger_trades(cutoff: str) -> list[dict]:
    trades = []
    for row in "".join(_LEDGER_ROWS).split("|"):
        row = row.strip()
        if not row:
            continue
        exit_d, pct, dollars, kind = row.split()
        if exit_d != "-" and exit_d > cutoff:
            continue
        t = {"status": "closed", "pnl_pct": float(pct),
             "pnl_dollars": float(dollars), "structure": "long_equity"}
        if exit_d != "-":
            t["exit_bar_date"] = exit_d
        if kind == "cc":
            t["structure"] = "covered_call"
            t["option"] = IBM_OPTION if float(dollars) > 0 else ALB_OPTION
        trades.append(t)
    return trades


def _summary(cutoff: str) -> dict:
    tracker = {"metadata": {"position_size": 1000}, "summary": {},
               "trades": _ledger_trades(cutoff)}
    mi._recompute_summary(tracker)
    return tracker["summary"]


class TestHistoryOnTheThousandDollarBasis:
    # (cutoff, aired contract-size total, fact-check sum(pnl_pct) x 10,
    #  the tracker's figure: share trades' own dollars + options at pct x 10)
    @pytest.mark.parametrize("cutoff,aired,checked,basis", [
        ("2026-11-30", -708.13, 97.70, 97.57),     # Ep248, Dec 1: the sign flipped
        ("2026-12-01", -651.00, 154.83, 154.70),   # Ep249/250
        ("2026-12-03", -484.06, 321.77, 321.64),   # Ep251
        ("2026-12-04", 1033.00, 409.62, 409.52),   # Ep252-254
    ])
    def test_the_history_figure_reproduces_the_fact_check(self, cutoff, aired, checked, basis):
        s = _summary(cutoff)
        assert s["cumulative_pnl"] == pytest.approx(basis, abs=0.01)
        # Within the ledger's two-decimal rounding of pnl_pct of the
        # fact-checker's own recomputation.
        assert s["cumulative_pnl"] == pytest.approx(checked, abs=0.2)
        # The raw contract-size sum stays available, under its own name.
        assert s["cumulative_pnl_contract_usd"] == pytest.approx(aired, abs=0.01)
        assert s["cumulative_pnl_basis_usd"] == 1000

    def test_the_history_is_the_sum_of_pnl_pct_times_ten(self):
        trades = _ledger_trades("2026-12-04")
        s = _summary("2026-12-04")
        assert s["cumulative_pnl"] == pytest.approx(
            round(sum(t["pnl_pct"] for t in trades) * 10, 2), abs=0.2)

    def test_history_and_era_use_one_unit(self):
        # Both dollar lines in the segment are pnl_pct x position/100.
        assert mi._position_pnl_usd({"pnl_pct": 6.0816, "pnl_dollars": 1490.0,
                                     "option": IBM_OPTION}) == pytest.approx(60.816)
        # A share trade's recorded dollars are already on the basis.
        assert mi._position_pnl_usd({"pnl_pct": 5.71, "pnl_dollars": 57.13}) == pytest.approx(57.13)

    def test_the_spoken_history_line_carries_the_basis_figure(self):
        tracker = {"metadata": {"position_size": 1000}, "summary": {},
                   "trades": _ledger_trades("2026-11-30")}
        mi._recompute_summary(tracker)
        block = mi._build_portfolio_summary(tracker)
        assert "+97.57" in block
        assert "-708.13" not in block

    def test_sector_and_return_use_the_basis(self):
        tracker = {"metadata": {"position_size": 1000}, "summary": {},
                   "trades": [{"status": "closed", "sector": "tech", "pnl_pct": 6.0816,
                               "pnl_dollars": 1490.0, "option": IBM_OPTION,
                               "structure": "covered_call", "symbol": "IBM"}]}
        assert mi._compute_sector_exposure(tracker)["tech"]["cumulative_pnl"] == pytest.approx(60.82)
        assert mi._portfolio_return_pct(tracker) == pytest.approx(6.08)


class TestOptionTradeReview:
    def _tracker(self):
        return {"metadata": {"position_size": 1000}, "summary": {}, "trades": [{
            "symbol": "IBM", "status": "closed", "trade_type": "weekly",
            "structure": "covered_call", "option": IBM_OPTION,
            "strategy": "Catalyst-driven covered call", "entry_price": 245.0,
            "exit_price": 270.61, "pnl_pct": 6.0816, "pnl_dollars": 1490.0,
            "date": "2026-11-07", "entry_bar_date": "2026-11-07",
            "exit_bar_date": "2026-12-04", "sessions_held": 19,
            "nasdaq_return_pct": -2.38, "alpha_pct": 8.47}]}

    def test_a_weekend_quote_is_never_a_weekend_open(self):
        block = mi._build_trade_review(self._tracker(), episode_num=252)
        assert "Saturday open" not in block
        assert "Saturday quote" not in block
        assert "Friday close, the last price before the contract was opened on Saturday" in block
        assert "**Hold:** 19 sessions (Friday close quote → Friday close)" in block

    def test_contract_dollars_are_not_the_record_basis(self):
        block = mi._build_trade_review(self._tracker(), episode_num=252)
        assert "on $1,000 position" not in block
        assert "$+1490.00 on $24,500 of capital committed to the contract" in block
        assert "$+60.82 on the record's $1,000-per-trade basis" in block


class TestOpenOptionTerms:
    EQIX = {"symbol": "EQIX", "status": "open", "structure": "covered_call",
            "option": {"structure": "covered_call", "expiry": "2027-01-15",
                       "strike": 1060.0, "premium": 22.6, "contracts": 1,
                       "underlying_entry": 1014.52, "capital_usd": 101452.0,
                       "premium_received_usd": 2260.0}}

    def test_open_positions_note_states_the_contract(self):
        note = mi._open_positions_note({"trades": [dict(self.EQIX)]})
        assert "EQIX" in note
        for part in ("strike $1,060.00", "expiry 2027-01-15", "premium $22.60 per share",
                     "2.23% of the underlying", "$101,452.00 of capital committed",
                     "held to expiry with no stop"):
            assert part in note, part
        assert "never a session count, a stop or a $1,000 size" in note

    def test_share_positions_are_unchanged(self):
        note = mi._open_positions_note({"trades": [{"symbol": "CM.TO", "status": "open"}]})
        assert note == ("\n\nOPEN POSITIONS (already held — today's Practice Investment "
                        "must be a different symbol): CM.TO")

    def test_a_missing_field_is_left_out_never_estimated(self):
        t = {"symbol": "X", "status": "open",
             "option": {"structure": "cash_secured_put", "expiry": "2027-01-15"}}
        terms = mi._open_option_terms(t)
        assert "strike" not in terms and "premium" not in terms
        assert terms.startswith("cash secured put, expiry 2027-01-15")


class TestSettleRecordsSessionsFromBars:
    def test_thanksgiving_is_not_a_session(self, monkeypatch):
        bars = []
        d = datetime.date(2026, 11, 9)
        while d <= datetime.date(2026, 12, 4):
            if d.weekday() < 5 and d != datetime.date(2026, 11, 26):
                bars.append((d, 250.0, 270.61))
            d += datetime.timedelta(days=1)
        trade = {"symbol": "IBM", "status": "open", "date": "2026-11-07",
                 "entry_bar_date": "2026-11-07", "option": dict(IBM_OPTION)}
        monkeypatch.setattr(mi, "_annotate_trade_with_nasdaq", lambda t: None)  # no network
        assert mi._settle_option_trade(trade, trade["option"], bars, {"trades": []})
        assert trade["sessions_held"] == 19
        assert trade["pnl_dollars"] == pytest.approx(1490.0)


class TestPromptsFillSlotsOnlyFromSources:
    def test_digest_prompt_has_no_unconditional_slots(self):
        text = DIGEST_PROMPT.read_text()
        assert "with a dated example where the articles carry one" not in text
        assert "Open with a specific trade scenario" not in text
        assert "name the platform, the feature, the pricing tier" not in text
        assert "2 cents to 15 cents" not in text
        assert "only when a supplied article states it" in text
        assert "a detail the page does not state is left out" in text
        assert "never told as an outcome" in text

    def test_digest_prompt_states_the_option_rules_for_the_pick(self):
        text = DIGEST_PROMPT.read_text()
        assert "To the contract's expiry (Covered Call or Cash-Secured Put only)" in text
        assert "the record enforces NO stop" in text
        assert "never write a strike, a premium, a delta or a days-to-expiry figure" in text
        assert "restate every trade, options included, on that $1,000 basis" in text
        # The stop-loss guard's pinned prefix is kept.
        assert "**Stop-Loss:** [REQUIRED" in text

    def test_podcast_prompt_states_the_option_exception(self):
        text = PODCAST_PROMPT.read_text()
        assert "no five-session hold, no $1,000 size" in text
        assert "an entry is never placed on a weekend day" in text
