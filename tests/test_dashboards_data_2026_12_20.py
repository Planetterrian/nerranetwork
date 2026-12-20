"""Dec 20 2026 dashboards data pass: the numbers the public dashboards print.

Checked against public records on Dec 20 2026 (launch counts matched;
these did not):

- the Starship tracker carried Flight 15 as the launch record's generic
  sentence and missed the first catch of a Starship upper stage, so the
  catch tile read 3 instead of 4;
- the yearly launch series counted 2023's two suborbital Starship tests
  (98) while every other year and the code's own rule count orbital
  launches only (2023: 96 Falcon launches);
- every Starlink launch counted a flat 23 satellites (Falcon batches carry
  27-29; a Starship flight counted 23 whatever it deployed);
- the Tesla page read the previous close from yfinance's fast_info
  (+5.24%) while the real move was +4.6%, and its lifetime-deliveries
  highlight read 10.6M+ for a record that sums to 10.2M;
- Mission Control failed "Repo & R2 size" on the 16 music beds.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _fetcher():
    spec = importlib.util.spec_from_file_location(
        "fetch_spacex_launches_1220", ROOT / "scripts" / "fetch_spacex_launches.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _metrics():
    return json.loads((ROOT / "site/data/spacex_metrics.json").read_text(encoding="utf-8"))


class TestSatelliteEstimate:
    def test_falcon_batch_size_is_read_from_the_record(self):
        m = _fetcher()
        launch = {"rocket": "Falcon 9", "name": "Falcon 9 Block 5 | Starlink Group 15-18",
                  "mission_description": "A batch of 27 satellites for the Starlink mega-constellation."}
        assert m._satellites_deployed(launch) == 27

    def test_falcon_without_a_stated_batch_uses_the_average(self):
        m = _fetcher()
        launch = {"rocket": "Falcon 9", "name": "Falcon 9 Block 5 | Starlink Group 6-1",
                  "mission_description": "Starlink launch."}
        assert m._satellites_deployed(launch) == m._SATS_PER_STARLINK_LAUNCH

    def test_non_starlink_falcon_counts_none(self):
        m = _fetcher()
        assert m._satellites_deployed({"rocket": "Falcon 9", "name": "Falcon 9 | NROL-132",
                                       "mission_description": "A batch of 21 satellites"}) == 0

    def test_starship_reads_the_curated_record_never_the_falcon_average(self):
        m = _fetcher()
        ship = {"rocket": "Starship", "name": "Starship | Starlink Group 31-2 (Starship Flight 15)",
                "net": "2026-11-13T22:47:36Z", "mission_description": "15th test flight."}
        assert m._satellites_deployed(ship, {"2026-11-13": 26}) == 26
        assert m._satellites_deployed(ship, {}) == 0

    def test_curated_counts_reach_the_estimate(self):
        m = _fetcher()
        by_date = m._starship_sats_by_date(_metrics()["starship_flights"])
        assert by_date.get("2026-09-28") == 26 and by_date.get("2026-11-13") == 26

    def test_monthly_breakdown_uses_the_counts(self):
        m = _fetcher()
        launches = [
            {"rocket": "Falcon 9", "name": "Starlink Group 15-18", "net": "2026-10-31T00:00:00Z",
             "mission_description": "A batch of 27 satellites."},
            {"rocket": "Starship", "name": "Starlink Group 31-2 (Starship Flight 15)",
             "net": "2026-11-13T22:47:36Z"},
        ]
        mb = m._monthly_breakdown(launches, 2, {"2026-11-13": 26}, today=dt.date(2026, 11, 20))
        assert [(b["month"], b["satellites"]) for b in mb] == [("2026-10", 27), ("2026-11", 26)]


class TestCompleteMonths:
    def test_every_month_after_the_oldest_record_is_recomputed(self):
        m = _fetcher()
        now = dt.datetime(2026, 12, 20, tzinfo=dt.timezone.utc)
        prev = [{"net": "2026-12-19T00:00:00Z"}, {"net": "2024-12-28T00:00:00Z"}]
        assert m._complete_months(prev, now) == 24  # 2025-01 .. 2026-12

    def test_never_fewer_than_the_chart_window(self):
        m = _fetcher()
        now = dt.datetime(2026, 12, 20, tzinfo=dt.timezone.utc)
        assert m._complete_months([{"net": "2026-11-01T00:00:00Z"}], now) == 12
        assert m._complete_months([], now) == 12

    def test_payload_charts_stay_twelve_months(self):
        import inspect
        src = inspect.getsource(_fetcher().build_payload)
        assert "monthly = full[-12:]" in src
        assert "_update_metrics_timeseries(full, now)" in src


class TestAnnualSeries:
    def test_current_year_says_how_many_suborbital_flights_it_left_out(self):
        m = _fetcher()
        now = dt.datetime(2026, 12, 20, tzinfo=dt.timezone.utc)
        launches = [
            {"rocket": "Falcon 9", "net": "2025-12-31T00:00:00Z", "status": "Success"},
            {"rocket": "Falcon 9", "net": "2026-03-01T00:00:00Z", "status": "Success"},
            {"rocket": "Starship", "name": "Starship | Flight 13", "orbit": "Suborbital",
             "net": "2026-07-24T00:00:00Z", "status": "Success"},
            {"rocket": "Starship", "name": "Starship | Flight 14", "orbit": "Low Earth Orbit",
             "net": "2026-09-28T00:00:00Z", "status": "Success"},
        ]
        out = m.merge_annual_launches({"years": []}, launches, now)
        cur = {y["year"]: y for y in out["years"]}["2026"]
        assert cur["launches"] == 2 and cur["suborbital_excluded"] == 1

    def test_finished_years_follow_the_orbital_rule(self):
        # Published Falcon totals; no Starship flight reached orbit before 2026.
        years = {y["year"]: y["launches"] for y in _metrics()["annual_launches"]["years"]}
        assert years["2023"] == 96
        assert years["2024"] == 134
        assert years["2025"] == 165

    def test_page_explains_the_gap_to_the_ytd_tile(self):
        t = (ROOT / "templates/spacex_dashboard.html.j2").read_text(encoding="utf-8")
        assert "suborbital_excluded" in t
        assert "Starship flights that reach orbit" in t


class TestStarshipRecord:
    def test_flight_15_is_curated_with_the_ship_catch(self):
        flights = {f["flight"]: f for f in _metrics()["starship_flights"]["flights"]}
        f15 = flights["IFT-15"]
        assert f15.get("ship_caught") is True
        assert "source" not in f15  # curated, no longer the record's own sentence
        assert "caught" in f15["milestone"]

    def test_flight_12_does_not_call_simulators_satellites(self):
        flights = {f["flight"]: f for f in _metrics()["starship_flights"]["flights"]}
        assert "deployed 22 satellites" not in flights["IFT-12"]["milestone"]
        assert "simulators" in flights["IFT-12"]["milestone"]

    def test_catch_tile_counts_booster_and_ship_flags(self):
        t = (ROOT / "templates/spacex_dashboard.html.j2").read_text(encoding="utf-8")
        assert "f.booster_caught===true" in t and "f.ship_caught===true" in t
        flights = _metrics()["starship_flights"]["flights"]
        catches = (sum(1 for f in flights if f.get("booster_caught") is True)
                   + sum(1 for f in flights if f.get("ship_caught") is True))
        assert catches >= 4


class TestTesla:
    # Tesla's published deliveries 2012-2018 (2,650 + 22,477 + 31,655 +
    # 50,580 + 76,230 + 101,312 + 245,240); the file's annual series starts 2019.
    PRE_2019_DELIVERIES = 530_144

    def _data(self):
        return json.loads((ROOT / "site/data/tesla_metrics.json").read_text(encoding="utf-8"))

    def test_lifetime_deliveries_reconcile_with_the_series(self):
        d = self._data()
        annual = {int(y["year"]): y["vehicles"] for y in d["deliveries_annual"]}
        last_year = max(annual)
        total = self.PRE_2019_DELIVERIES + sum(annual.values())
        total += sum(q["delivered"] for q in d["deliveries_quarterly"]
                     if int(q["quarter"][:4]) > last_year)
        hl = {h["label"]: h["value"] for h in d["highlights"]}["Cumulative vehicles delivered"]
        shown = float(hl.rstrip("M+")) * 1_000_000
        # "N.NM+" must be the total rounded DOWN to 0.1M.
        assert shown <= total < shown + 100_000, (hl, total)

    def test_previous_close_is_a_daily_bar_never_fast_info(self):
        src = (ROOT / "scripts/fetch_tesla_dashboard.py").read_text(encoding="utf-8")
        assert 'getattr(fi, "previous_close"' not in src
        assert "closes[-2]" in src

    def test_committed_change_matches_the_price_cache(self):
        dash = json.loads((ROOT / "api/tesla_dashboard.json").read_text(encoding="utf-8"))
        cache = json.loads((ROOT / "api/tsla.json").read_text(encoding="utf-8"))
        if dash.get("price") == cache.get("price") and cache.get("prev_close"):
            assert abs(dash["prev_close"] - cache["prev_close"]) < 0.01


class TestMissionControlRepoSize:
    def test_music_beds_are_not_episode_audio(self, monkeypatch):
        sys.path.insert(0, str(ROOT / "scripts"))
        import generate_dashboard as gd

        listing = b'assets/music/spacex.mp3\n"assets/music/\\320\\244.mp3"\ndigests/spacex/ep1.mp3\n'
        monkeypatch.setattr(gd.subprocess, "check_output", lambda *a, **k: listing)
        assert gd._git_tracked_mp3_count(ROOT) == 1

    def test_no_episode_audio_never_fails_on_size_alone(self, monkeypatch):
        sys.path.insert(0, str(ROOT / "scripts"))
        import generate_dashboard as gd
        monkeypatch.setattr(gd, "_git_tracked_mp3_count", lambda root: 0)
        monkeypatch.setattr(gd, "_dir_bytes", lambda path: 1100 * 1024 * 1024)
        r = gd.item_1_repo_size(ROOT)
        assert r["status"] == "warn" and "R2 migration" not in r["details"]
