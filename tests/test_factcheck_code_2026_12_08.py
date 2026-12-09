"""Dec 8 2026 — code fixes from the Nov 24-30 fact-check.

1. Prediction Markets Ep066 (Friday Week's Board): ``engine/board_week.py``
   matched markets across days by a 0.6 word-overlap test, so the
   Democratic and Republican 2028 nominee contracts were one market (Vance's
   Republican price aired as leading the Democratic contract); "P vs NP"
   and "P versus NP" were two (the week's move stopped at Tuesday); nested
   "before 2028" / "before 2029" buckets and "leading outcome" / "through
   November 30" labels read as changes of leader. Markets now match by the
   venue id in the Board's Source links first.
2. Offshore North Ep015: ``engine/yb_tracker.summarise`` called a fix at sea
   140 km off Morocco a berth the boat had "arrived" at.
3. Vancouver Ep063: ``assets.pronunciation.replace_units`` read the Tsetsaut
   Skii km Lax Ha Nation as "Skii kilometers". A unit now needs a spoken
   quantity before it (or per / every / each / in). Sweep of the committed
   digests and reader texts (3,129 unique sentences carrying a unit token):
   14 sentences change — the nation's name (2), "GW Orionis" (4 — a star
   system), a "GW SIG" seminar, "Gives No kW Figure", "at mm wavelengths"
   (2), and four quantity-less noun uses ("hourly kWh", "monthly kWh", "a
   finished MW", "a record GWh") that are now left to the TTS normaliser.
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import board_week as bw  # noqa: E402
from engine import yb_tracker as yb  # noqa: E402

UTC = dt.timezone.utc

# ---------------------------------------------------------------------------
# 1. The Week's Board — the committed Ep060-Ep065 Boards (Nov 21-26 2026),
#    copied verbatim (market lines + Source links) so the guard never reads
#    live data.
# ---------------------------------------------------------------------------

_PM = "https://polymarket.com/event/"
_KS = "https://kalshi.com/markets/"
_CEASE = _PM + "israel-x-iran-ceasefire-continues-throughptptpt-20260716224448963"
_ACCESS = ("Whether these venues are available depends on where the listener lives; "
           "the rules differ and are changing. ")

BOARDS = {
    dt.date(2026, 11, 21): (
        [
            "Whether an Israel-Iran ceasefire continues through November 30: leading outcome "
            "priced at an 84.5 percent implied probability, Polymarket, 24-hour volume $1.5 "
            "million, read 2026-11-21 11:08 UTC.",
            "Democratic presidential nominee 2028: Jon Ossoff leading at a 23.6 percent implied "
            "probability, Polymarket, 24-hour volume $1.1 million, read 2026-11-21 11:08 UTC.",
            "Republican presidential nominee 2028: J.D. Vance leading at a 29.1 percent implied "
            "probability, Polymarket, 24-hour volume $983,000, read 2026-11-21 11:08 UTC.",
            "Next French presidential election: Marine Le Pen leading at a 46.4 percent implied "
            "probability, Polymarket, 24-hour volume $918,000, read 2026-11-21 11:08 UTC.",
            "When the Riemann Hypothesis will be resolved: Before 2028 leading at a 92 percent "
            "implied probability, up 83.0 points from the previous day's price, Kalshi, 24-hour "
            "volume 54,000 contracts, read 2026-11-21 11:08 UTC.",
        ],
        [_CEASE, _PM + "democratic-presidential-nominee-2028",
         _PM + "republican-presidential-nominee-2028", _PM + "next-french-presidential-election",
         _KS + "kxriemannres"],
    ),
    dt.date(2026, 11, 22): (
        [
            "Republican Presidential Nominee 2028: J.D. Vance at a 28.9 percent implied "
            "probability, Polymarket, 24-hour volume $611,000, read 2026-11-22 11:08 UTC.",
            "Israel x Iran ceasefire continues through November 30: priced at an 88.5 percent "
            "implied probability, up 4.0 points in 24 hours, Polymarket, 24-hour volume "
            "$774,000, read 2026-11-22 11:08 UTC.",
            "When will P vs NP be resolved? Before 2029 at a 38 percent implied probability, "
            "down 20.0 points since the previous day's price, Kalshi, 24-hour volume 29,000 "
            "contracts, read 2026-11-22 11:08 UTC.",
        ],
        [_PM + "republican-presidential-nominee-2028", _CEASE, _KS + "kxpnp"],
    ),
    dt.date(2026, 11, 23): (
        [
            "An Israel-Iran ceasefire continuing through November 30: that contract is at a 92.5 "
            "percent implied probability, up 4.0 points in 24 hours, on Polymarket; December 15 "
            "is at 78.5 percent, up 5.0 points; read at 11:08 UTC on November 23, 2026.",
            "When will the Riemann Hypothesis be resolved: before 2029 leads at a 96 percent "
            "implied probability on Kalshi; before 2027 is at 65 percent, down 21.0 points from "
            "the previous day's price, and before 2028 is at 80 percent, down 14.0 points; "
            "24-hour volume 28,000 contracts; read at 11:08 UTC on November 23, 2026.",
            "When will P vs NP be resolved: before 2029 leads at a 19 percent implied "
            "probability, down 19.0 points from the previous day's price, on Kalshi; before "
            "2028 is at 16 percent, down 8.0 points, and before 2027 is at 6 percent; 24-hour "
            "volume 26,000 contracts; read at 11:08 UTC on November 23, 2026.",
        ],
        [_CEASE, _KS + "kxriemannres", _KS + "kxpnp"],
    ),
    dt.date(2026, 11, 24): (
        [
            "When will the Riemann Hypothesis be resolved? — before 2029 at a 96 percent implied "
            "probability, with the before-2027 contract at 83 percent, up 18 points from the "
            "previous day's price; Kalshi; 11,000 contracts in 24 hours; read 11:08 UTC on "
            "November 24, 2026.",
            "When will P vs NP be resolved? — before 2029 at a 52 percent implied probability, "
            "up 33 points, with before 2028 at 47 percent, up 31 points; Kalshi; 53,000 "
            "contracts in 24 hours; read 11:08 UTC on November 24, 2026.",
            "Israel x Iran ceasefire continues through...? — through November 30 at a 92.5 "
            "percent implied probability; Polymarket; $638,000 in 24-hour trading volume; read "
            "11:08 UTC on November 24, 2026.",
        ],
        [_KS + "kxriemannres", _KS + "kxpnp", _CEASE],
    ),
    dt.date(2026, 11, 25): (
        [
            "Israel-Iran ceasefire continues through November 30: priced at an implied 93.5 "
            "percent, Polymarket, 24-hour volume $390,000, read 2026-11-25 11:08 UTC.",
            "When will P versus NP be resolved, before 2028: priced at an implied 51 percent, "
            "up 4.0 points from the previous day’s price, Kalshi, 24-hour volume 51,000 "
            "contracts, read 2026-11-25 11:08 UTC.",
        ],
        [_CEASE, _KS + "kxpnp"],
    ),
    dt.date(2026, 11, 26): (
        [
            "Next French presidential election: Marine Le Pen at a 44.4 percent implied "
            "probability, ahead of David Lisnard at 20.9 percent, on Polymarket, 24-hour volume "
            "$872,000, read 2026-11-26 11:08 UTC.",
            "When P versus NP is resolved: before 2029 at a 75 percent implied probability, up "
            "20.0 points from the previous day’s price, before 2028 at 67 percent, up 16.0 "
            "points, and before 2027 at 27 percent, up 17.0 points, on Kalshi, 24-hour volume "
            "98,000 contracts, read 2026-11-26 11:08 UTC.",
        ],
        [_PM + "next-french-presidential-election", _KS + "kxpnp"],
    ),
}


def _write_week(tmp_path: Path, with_sources: bool = True) -> Path:
    for i, (day, (lines, urls)) in enumerate(sorted(BOARDS.items())):
        sources = " ".join(f"Source: [{u.split('/')[2]}]({u})" for u in urls)
        body = "\n".join(lines) + "\n" + _ACCESS + (sources if with_sources else "")
        (tmp_path / f"Prediction_Markets_Ep{60 + i:03d}_{day:%Y%m%d}.md").write_text(
            "### The Board\n" + body + "\n\n### New and Notable\nx\n", encoding="utf-8")
    return tmp_path


def _rows(block: str) -> list:
    return block.split("Tracked this week:")[1].split("Read once")[0].strip().splitlines()


FRIDAY = dt.date(2026, 11, 27)


class TestWeekBoardMatchesByMarketId:
    def test_the_board_lines_carry_their_venue_id(self, tmp_path):
        _write_week(tmp_path)
        lines = bw.board_lines((tmp_path / "Prediction_Markets_Ep060_20261121.md")
                               .read_text(encoding="utf-8"))
        assert [ln["market_id"] for ln in lines] == [
            "polymarket:israel-x-iran-ceasefire-continues-throughptptpt-20260716224448963",
            "polymarket:democratic-presidential-nominee-2028",
            "polymarket:republican-presidential-nominee-2028",
            "polymarket:next-french-presidential-election",
            "kalshi:kxriemannres",
        ]

    def test_ep066_vance_is_never_the_democratic_leader(self, tmp_path):
        block = bw.week_board_block(_write_week(tmp_path), FRIDAY)
        dem = [r for r in block.splitlines() if "Democratic presidential nominee" in r]
        assert dem and all("Vance" not in r for r in dem)
        assert any(r.startswith("- Republican presidential nominee 2028 — J.D. Vance (Polymarket)"
                                ": 29.1% on Saturday → 28.9% on Sunday") for r in _rows(block))

    def test_ep066_the_ceasefire_never_changes_leader_to_itself(self, tmp_path):
        block = bw.week_board_block(_write_week(tmp_path), FRIDAY)
        cease = [r for r in _rows(block) if "ceasefire" in r]
        assert len(cease) == 1
        # The Wednesday 93.5 reading (worded "priced at an implied") is read.
        assert "84.5% on Saturday → 93.5% on Wednesday (+9 points)" in cease[0]
        assert "different outcome" not in cease[0]

    def test_ep066_nested_buckets_are_never_a_new_leader(self, tmp_path):
        block = bw.week_board_block(_write_week(tmp_path), FRIDAY)
        assert "different outcome" not in block
        riemann = [r for r in _rows(block) if "Riemann" in r]
        assert riemann == ["- When the Riemann Hypothesis will be resolved — Before 2028 "
                           "(Kalshi): 92% on Saturday → 80% on Monday (-12 points)"]

    def test_ep066_p_vs_np_and_p_versus_np_are_one_market(self, tmp_path):
        block = bw.week_board_block(_write_week(tmp_path), FRIDAY)
        pnp = [r for r in _rows(block) if "P vs NP" in r or "P versus NP" in r]
        assert pnp == ["- When will P vs NP be resolved — Before 2029 (Kalshi): 38% on Sunday "
                       "→ 75% on Thursday (+37 points)"]

    def test_todays_venue_article_is_read_by_its_url(self, tmp_path):
        art = {"title": "Kalshi: When will P vs NP be resolved?",
               "url": "https://kalshi.com/markets/kxpnp",
               "content_text": "Kalshi market, read at 11:08 UTC.\nQuestion: When will P vs NP "
                               "be resolved?\n- Before 2027: 17% implied probability\n"
                               "- Before 2028: 69% implied probability\n"
                               "- Before 2029: 77% implied probability\n"}
        block = bw.week_board_block(_write_week(tmp_path), FRIDAY, [art])
        assert "38% on Sunday → 77% on Friday (+39 points)" in block

    def test_without_source_links_the_text_fallback_still_refuses_the_merge(self, tmp_path):
        block = bw.week_board_block(_write_week(tmp_path, with_sources=False), FRIDAY)
        dem = [r for r in block.splitlines() if "Democratic presidential nominee" in r]
        assert dem and all("Vance" not in r for r in dem)


class TestTextFallback:
    def _same(self, a: str, b: str, venue: str = "Polymarket") -> bool:
        return bw._same_market((bw._q_tokens(a), venue), (bw._q_tokens(b), venue))

    def test_a_party_word_splits_two_markets(self):
        assert not self._same("Democratic presidential nominee 2028",
                              "Republican presidential nominee 2028")

    def test_vs_and_versus_are_one_word(self):
        assert self._same("When will P vs NP be resolved", "When P versus NP is resolved",
                          "Kalshi")

    def test_a_date_bound_splits_two_markets(self):
        assert not self._same("US-Iran ceasefire continues through November 30",
                              "US-Iran ceasefire continues through December 15")
        assert not self._same("Will X happen before 2028", "Will X happen before 2029")

    def test_a_rewording_still_matches(self):
        assert self._same("Does the U.S.-Iran ceasefire continue through October 31",
                          "US-Iran ceasefire continues through October 31")

    def test_two_ids_decide_alone(self):
        sig = (bw._q_tokens("Republican presidential nominee 2028"), "Polymarket")
        assert not bw._same_id_or_text("polymarket:a", sig, "polymarket:b", sig)
        assert bw._same_id_or_text("kalshi:kxpnp", (frozenset({"x"}), "Kalshi"),
                                   "kalshi:kxpnp", (frozenset({"y"}), "Kalshi"))

    def test_market_ids(self):
        assert bw.market_id("https://kalshi.com/markets/KXPNP") == "kalshi:kxpnp"
        assert bw.market_id("https://manifold.markets/LarsDoucet/p-np") == "manifold:p-np"
        assert bw.market_id("https://example.com/x") == ""


# ---------------------------------------------------------------------------
# 2. The YB tracker: a fix at sea is never a berth
# ---------------------------------------------------------------------------

GOSPORT = {"name": "Gosport, UK (Portsmouth Harbour)", "lat": 50.796, "lon": -1.116,
           "radius_km": 2}


def _delivery() -> list:
    """Alongside in Gosport for a fortnight, then on passage south: hourly
    fixes ending off Morocco at 30.73°N, 11.33°W (Ep015's newest fix)."""
    start = dt.datetime(2026, 11, 10, 12, tzinfo=UTC)
    fixes = [{"at": start + dt.timedelta(hours=12 * k), "lat": 50.7962, "lon": -1.1160}
             for k in range(28)]
    leave = fixes[-1]["at"]
    steps = 120
    for n in range(1, steps + 1):
        f = n / steps
        fixes.append({"at": leave + dt.timedelta(hours=n),
                      "lat": 50.7962 + (30.73 - 50.7962) * f,
                      "lon": -1.1160 + (-11.33 + 1.1160) * f})
    return fixes


class TestTrackerUnderway:
    def test_a_boat_on_passage_has_no_berth_and_no_arrival(self):
        s = yb.summarise(_delivery(), keyword="emira4", places=[GOSPORT])
        assert s["underway"] is True
        assert s["arrived"] is None and s["outings"] == []
        assert s["latest"]["coords"] == "30.73°N, 11.33°W"

    def test_the_sentence_and_article_say_at_sea(self):
        s = yb.summarise(_delivery(), keyword="emira4", places=[GOSPORT])
        today = dt.date.fromisoformat(s["latest"]["date"])
        sentence = yb.position_sentence(s, today)
        assert "at sea at 30.73°N, 11.33°W" in sentence and "alongside" not in sentence
        art = yb.tracker_article(s, today)
        text = art["content_text"]
        assert "arriving" not in text and "No outing" not in text
        assert "not at a berth" in text and "on passage" in text

    def test_a_berth_is_still_a_berth(self):
        fixes = _delivery()[:28]
        s = yb.summarise(fixes, keyword="emira4", places=[])
        assert s["underway"] is False
        assert "at sea" not in yb.position_sentence(s, dt.date(2026, 11, 24))

    def test_a_named_place_is_a_berth_even_on_one_fix(self):
        one = [{"at": dt.datetime(2026, 11, 1, tzinfo=UTC), "lat": 50.7962, "lon": -1.1160}]
        assert yb.summarise(one, keyword="emira4", places=[GOSPORT])["underway"] is False
        assert yb.summarise(one, keyword="emira4", places=[])["underway"] is True


# ---------------------------------------------------------------------------
# 3. A unit needs a quantity
# ---------------------------------------------------------------------------

class TestUnitsNeedANumber:
    def test_a_name_is_never_a_unit(self):
        from assets.pronunciation import replace_units

        for text in ("to consult the Tsetsaut Skii km Lax Ha Nation.",
                     "into the GW Orionis system", "NASA Plans GW SIG Seminar",
                     "Launch Gives No kW Figure"):
            assert replace_units(text) == text, text

    def test_quantities_still_expand(self):
        from assets.pronunciation import replace_units

        cases = {
            "Three km": "Three kilometers",
            "five hundred thousand km": "five hundred thousand kilometers",
            "a 500 km run": "a 500 kilometers run",
            "per kWh": "per kilowatt hours",
            "in MW": "in megawatts",
            "70-plus GWh of projects": "70-plus gigawatt hours of projects",
            "to 83 sq mi": "to 83 sq miles",
            "a few tens of km/s": "a few tens of kilometers/s",
            "twenty-one km": "twenty-one kilometers",
        }
        for text, want in cases.items():
            assert replace_units(text) == want, text

    def test_the_full_tts_preparation_keeps_the_name(self):
        from assets.pronunciation import prepare_text_for_tts

        out = prepare_text_for_tts("The court told the province to consult the Tsetsaut Skii km Lax Ha Nation.")
        assert "kilometers" not in out


def test_campaign_status_says_on_passage_when_underway():
    """Offshore North Ep015: an under-way boat never gets the berth line."""
    import datetime as _dt
    from engine.offshore_north_status import _tracker_lines

    tracker = {
        "latest": {"date": "2026-11-29", "lat": 30.73, "lon": -11.33},
        "underway": True, "arrived": None, "outings": [],
        "url": "https://example.org/track",
    }
    text = "\n".join(_tracker_lines(tracker, _dt.date(2026, 11, 30)))
    assert "ON PASSAGE" in text
    assert "has not left the berth" not in text
