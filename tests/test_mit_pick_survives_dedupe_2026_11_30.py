"""Modern Investing Ep247 (Nov 30 2026): the pick card was deleted as a duplicate.

The Practice Investment demonstrates the Strategy Spotlight's technique, so
on Ep247 both cited the same Simply Wall St page on Whitecap. The
cross-section dedupe (engine.digest_overlap) read the pick card as a second
telling of the Spotlight and removed it, leaving only the disclaimer; the
hook then extracted no pick and recorded ``no_pick_extracted``. Ep184 has the
same empty section. The pick is a ledger record, never a duplicate story.

The guard renders through the REAL show config (CLAUDE.md: a wiring guard
renders through the real config object).
"""
from __future__ import annotations

from pathlib import Path

from engine.config import load_config
from engine.digest_overlap import dedupe_cross_section_items
from shows.hooks.modern_investing import _extract_trade_from_digest

ROOT = Path(__file__).resolve().parents[1]
URL = ("https://simplywall.st/stocks/ca/energy/tsx-wcp/whitecap-resources/"
       "news/whitecap-growth-multiple")

# Shaped like Ep247: the Spotlight and the pick tell the same company from
# the same page, with a bare Source URL on each.
DIGEST = f"""# Modern Investing Techniques
> **Markets were mixed on Friday as energy names led.**

**Market Pulse:** Markets were mixed on Friday.
---
### Strategy Spotlight
Valuation screening compares earnings growth with the peer multiple. Whitecap Resources trades at 9 times earnings against a Canadian energy peer average of 12 while forecast earnings growth runs 14 percent, which is the gap the screen looks for. Source: {URL}
---
### Practice Investment of the Day
**Disclaimer:** This is a SIMULATED trade for educational purposes only. No real money is involved. This is NOT financial advice.
**Trade Type:** Weekly Hold
**Structure:** Shares
**Today's Pick:** WCP.TO — Whitecap Resources
**Market:** TSX
**Strategy:** Valuation screen: Whitecap earnings growth of 14 percent against a 9 times multiple versus the peer average of 12
**Hold Period:** 5 sessions from entry
**Invalidation:** Whitecap closes below its 50-day average
**Stop-Loss:** 7% below entry
**Why This Teaches:** Whitecap Resources shows the valuation screen at work: forecast earnings growth of 14 percent against a multiple of 9 times earnings versus the Canadian energy peer average of 12. Source: {URL}
---
### Yesterday's Trade Review
No newly closed trade.
"""


def _config():
    return load_config(ROOT / "shows" / "modern_investing.yaml")


def test_the_shape_would_lose_the_pick_without_the_exemption():
    """Documents the mechanism: with no exemption the card is removed."""
    result = dedupe_cross_section_items(DIGEST, show_name="mit")
    assert [d.section for d in result.removed] == ["Practice Investment of the Day"]
    assert _extract_trade_from_digest(result.text, 247) is None


def test_pick_sections_are_exempt_in_the_show_config():
    exempt = {s.lower() for s in _config().digest_overlap_exempt_sections}
    assert "practice investment of the day" in exempt
    assert "yesterday's trade review" in exempt


def test_pick_survives_dedupe_through_the_real_config():
    cfg = _config()
    result = dedupe_cross_section_items(
        DIGEST, show_name=cfg.name,
        exempt_sections=cfg.digest_overlap_exempt_sections,
        claiming_sections=cfg.digest_overlap_claiming_sections,
    )
    assert not result.removed
    trade = _extract_trade_from_digest(result.text, 247)
    assert trade is not None and trade["symbol"] == "WCP.TO"
