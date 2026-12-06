"""Weekly review of Nov 29 - Dec 6 2026: the defects fixed with the report.

Review: docs/reviews/weekly_review_2026_12_06.md. The Nerra Daily trim,
the France 24 garble, the YouTube growth views and the book seam guard have
their tests beside the code they changed (test_daily_edition,
test_youtube_growth_2026_11_24, test_book_release_pass); this file holds the
two that had no natural home.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestCommitMessagesCarryTheirDate:
    """Since the Dec 1 security hardening, safe-commit-push hands the
    message to git through the environment, so a ``$(date ...)`` in a
    caller's ``commit-message`` was committed literally ("Feed audit report
    $(date +%Y-%m-%d)", Dec 6). Callers write ``{date}``, ``{month}`` or
    ``{stamp}`` and the action fills them in."""

    def test_no_workflow_puts_a_shell_command_in_a_commit_message(self):
        bad = []
        for wf in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
            for n, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), 1):
                if "commit-message:" in line and "$(" in line:
                    bad.append(f"{wf.name}:{n}")
        assert not bad, bad

    def test_the_action_fills_the_placeholders(self):
        action = (ROOT / ".github" / "actions" / "safe-commit-push" / "action.yml").read_text(
            encoding="utf-8")
        for key in ("date", "month", "stamp"):
            assert re.search(r"\{" + key + r"\\?\}", action.replace("\\{", "{")), key
        # Still never interpolated into the script.
        assert "COMMIT_MESSAGE: ${{ inputs.commit-message }}" in action
        assert '"$COMMIT_MESSAGE"' in action


class TestOptionTradeReview:
    """Ep252 (Dec 5): the IBM covered call was reviewed as a "Saturday open"
    share trade with "$+1490.00 on $1,000 position" and a 20-session hold
    beside a 5-session rule; the episode said "the Saturday open"."""

    @staticmethod
    def _tracker():
        return {"summary": {}, "trades": [{
            "symbol": "IBM", "strategy": "Catalyst-driven covered call",
            "trade_type": "weekly", "status": "closed", "structure": "covered_call",
            "entry_price": 245.0, "exit_price": 270.61, "pnl_pct": 6.0816,
            "pnl_dollars": 1490.0, "horizon_sessions": 5,
            "entry_bar_date": "2026-11-07", "exit_bar_date": "2026-12-04",
            "date": "2026-11-07",
            "option": {"structure": "covered_call", "expiry": "2026-12-04",
                       "strike": 255.0, "premium": 4.9, "contracts": 1,
                       "underlying_entry": 245.0, "capital_usd": 24500.0,
                       "quoted_at": "2026-11-07T11:05:53+00:00"},
            "nasdaq_return_pct": -2.38, "alpha_pct": 8.47,
        }]}

    def test_an_option_is_never_described_as_a_session_open_or_a_1000_position(self):
        from shows.hooks import modern_investing as mi
        block = mi._build_trade_review(self._tracker(), episode_num=None)
        assert "Saturday open" not in block
        assert "on $1,000 position" not in block
        assert "$24,500 of capital committed" in block
        assert "expiry" in block and "the rule is 5" not in block

    def test_a_share_trade_keeps_its_labels(self):
        from shows.hooks import modern_investing as mi
        tr = self._tracker()
        t = tr["trades"][0]
        for k in ("option", "structure"):
            t.pop(k)
        t.update({"entry_bar_date": "2026-11-09", "exit_bar_date": "2026-11-13",
                  "pnl_dollars": 60.8})
        block = mi._build_trade_review(tr, episode_num=None)
        assert "Monday open" in block and "on $1,000 position" in block
