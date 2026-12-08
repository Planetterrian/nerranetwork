"""Dec 8 2026 — overdue-readout fixes, letter c.

1. content-followups-2026-10-17 (MIT hook_supported): an account type in
   the hook (TFSA, RRSP …) is the listener's stake the MIT prompt asks for,
   never an unsupported name; and the lint counters a run records describe
   the digest that SHIPS, never a structural retry that was rejected.
2. slate-readout-2026-10-14: the bare "<X> Market to Reach USD N Billion by
   20XX" press-release shape is a network exclusion like its forecast-verb
   sibling; real news with a 2030 target and no market money figure passes.
"""
import re
from pathlib import Path

import pytest

from engine.digest_lint import hook_names, lint_hook_supported
from engine.utils import NETWORK_EXCLUDE_TITLE_PATTERNS, drop_excluded_titles

ROOT = Path(__file__).resolve().parent.parent


def _digest(hook: str, body: str) -> str:
    return f"**HOOK:** {hook}\n\n### Top Stories\n\n{body}\n"


class TestAccountTypeIsFraming:
    @pytest.mark.parametrize("word", ["TFSA", "TFSAs", "RRSP", "RRSPs", "FHSA", "RESP", "RRIF"])
    def test_account_type_is_not_a_hook_name(self, word):
        assert word.rstrip("s") not in hook_names(f"Investors holding a {word} should see this")

    def test_ep208_shape_no_longer_fires(self):
        # MIT Ep208: the figure is in the item; TFSA was the only finding.
        d = _digest(
            "Meta's capex surge to $33.9 billion this quarter signals continued "
            "AI spending for Canadian TFSA investors.",
            "**Meta lifts capex.** Meta said capex reached $33.9 billion this "
            "quarter. Source: [example.com](https://example.com/a)\n\n"
            "### Learn\n\nHold dividend payers inside a TFSA.",
        )
        f = lint_hook_supported(d)
        assert f is not None and f.note == ""

    def test_a_real_missing_name_still_fires(self):
        # MIT Ep247's shipped hook named Tesla, which no item reports.
        d = _digest(
            "US lawmakers struck a deal banning Chinese cars that supports "
            "pricing for Tesla and GM inside a TFSA.",
            "**Car ban deal.** Lawmakers agreed a ban with a sunset clause; GM "
            "welcomed it. Source: [example.com](https://example.com/b)",
        )
        f = lint_hook_supported(d)
        assert f is not None and "Tesla" in f.note and "TFSA" not in f.note


class TestShippedLintRecord:
    """run_show records the lints of the digest that ships, last."""

    src = (ROOT / "run_show.py").read_text(encoding="utf-8")

    def test_shipped_record_is_written_after_the_retry_block(self):
        i_retry = self.src.index('metrics.record("digest_lints_fired_after_retry"')
        i_shipped = self.src.index('metrics.record("digest_lints_shipped"')
        i_blocking = self.src.index("# Blocking lints (Sep 24 2026)")
        assert i_retry < i_shipped < i_blocking

    def test_only_an_accepted_retry_replaces_the_shipped_record(self):
        accept = self.src.index("_retry_accepted = True\n")
        swap = self.src.index("_shipped_lints = ([f.lint for f in _after]")
        rejected = self.src.index('metrics.record("digest_structural_retry_rejected_lints"')
        # The swap sits in the accepted branch: after the flag, after the
        # rejected branch, and never before the original record.
        assert rejected < accept < swap
        original = self.src.index("_shipped_lints = ([f.lint for f in _lint_findings]")
        assert original < swap


class TestMarketReportShape:
    @staticmethod
    def _excluded(title: str) -> bool:
        return any(re.search(p, title, re.IGNORECASE) for p in NETWORK_EXCLUDE_TITLE_PATTERNS)

    @pytest.mark.parametrize("title", [
        "Automotive Semiconductor Market to Reach USD 176.82 Billion by 2035",
        "On-Grid Battery Energy Storage Systems Market to Hit USD 141.37 Billion by 2035",
        "Global Widget Market to Surpass $12.5 billion by 2033",
    ])
    def test_market_report_is_excluded(self, title):
        assert self._excluded(title)

    @pytest.mark.parametrize("title", [
        # Real news from the last 30 days the new pattern must never remove.
        "NVIDIA to Deploy 200,000+ AI GPUs in Israel by 2030",
        "US humanoid robot production could hit 400,000 by 2030 as deployment ramps, J.P. Morgan says",
        "AI lab Anthropic sets stock market record with $81 billion IPO",
        "Intel reclaims overall CPU market share for the first time since 2025",
        "German startup targets 50-ton reusable launcher by 2031",
        "Altimeter sells its chip-equipment stocks and Qualcomm, buys a put on a chip ETF and a Tesla stake, 13F shows",
    ])
    def test_real_news_passes(self, title):
        assert not self._excluded(title)

    def test_fetch_filter_drops_it(self):
        kept, dropped = drop_excluded_titles(
            [{"title": "Automotive Semiconductor Market to Reach USD 176.82 Billion by 2035"},
             {"title": "NVIDIA to Deploy 200,000+ AI GPUs in Israel by 2030"}],
            list(NETWORK_EXCLUDE_TITLE_PATTERNS))
        assert dropped == 1 and kept[0]["title"].startswith("NVIDIA")
