"""Dec 15 2026 — the EN long-form narrowing test.

The first full reach read showed an EN long-form offered ~570 times in its
first week at 1.74% clicks; Modern Investing (0.53%) and Models & Agents for
Beginners (0.79%) were lowest. Patrick chose a four-week test: those two
publish no EN long-form, and the readout asks whether the other shows are
shown more. The hold is a date in the show YAML, applied after the adaptive
policy, and it ends by itself.
"""

from __future__ import annotations

import datetime as dt
import importlib
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))


class TestTheHold:
    def test_a_hold_covers_the_days_before_its_date_only(self):
        from engine.youtube_policy import long_form_hold_active as held

        assert held("2027-01-13", dt.date(2026, 12, 16)) is True
        assert held("2027-01-13", dt.date(2027, 1, 12)) is True
        assert held("2027-01-13", dt.date(2027, 1, 13)) is False
        assert held("2027-01-13", dt.date(2027, 2, 1)) is False

    def test_no_value_or_a_typo_is_never_a_hold(self):
        from engine.youtube_policy import long_form_hold_active as held

        for bad in ("", None, "soon", "2027-13-45"):
            assert held(bad, dt.date(2026, 12, 20)) is False

    def test_only_the_two_shows_carry_it_and_the_default_is_none(self):
        from engine.config import YouTubeConfig

        assert YouTubeConfig().long_form_hold_until == ""
        carrying = {}
        for path in (ROOT / "shows").glob("*.yaml"):
            if path.name.startswith("_"):
                continue
            cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            value = (cfg.get("youtube") or {}).get("long_form_hold_until")
            if value:
                carrying[cfg.get("slug")] = value
        assert carrying == {"modern_investing": "2027-01-13",
                            "models_agents_beginners": "2027-01-13"}
        defaults = yaml.safe_load((ROOT / "shows" / "_defaults.yaml").read_text(encoding="utf-8"))
        assert not (defaults.get("youtube") or {}).get("long_form_hold_until")

    def test_the_config_loader_reads_it(self):
        from engine.config import load_config

        cfg = load_config(str(ROOT / "shows" / "modern_investing.yaml"))
        assert cfg.youtube.long_form_hold_until == "2027-01-13"
        # The shows stay on YouTube: Shorts and the policy are untouched.
        assert cfg.youtube.enabled is True and cfg.youtube.publish_long_form is True

    def test_run_show_applies_it_after_the_policy_and_records_it(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        policy = src.index('logger.warning("yt policy resolution failed (%s) — YAML behavior", exc)')
        hold = src.index("long_form_hold_active(")
        cover = src.index("# Resolve cover image.")
        assert policy < hold < cover
        block = src[hold:cover]
        assert "_policy_publish_long = False" in block
        assert 'result["yt_long_form_hold"] = True' in block
        assert 'metrics.record("yt_long_form_hold"' in (
            ROOT / "engine" / "pipeline.py").read_text(encoding="utf-8")


def _reach(rows):
    """rows: (id, show, published, {day: [impressions, clicks]})."""
    meta = {i: {"kind": "long", "channel": "en", "show": s, "published": p}
            for i, s, p, _ in rows}
    reads = {i: {"channel": "en", "days": d} for i, _, _, d in rows if d is not None}
    return {"videos": meta}, {"videos": reads}


def _week(pub, impressions, clicks):
    d = dt.date.fromisoformat(pub)
    return {(d + dt.timedelta(days=k)).isoformat(): [impressions / 7, clicks / 7]
            for k in range(7)}


class TestTheReadout:
    def _rows(self, after_impr):
        rows = []
        n = 0
        for show in ("tesla", "spacex", "ai_chips"):
            for k in range(6):
                pub = (dt.date(2026, 12, 1) + dt.timedelta(days=k)).isoformat()
                rows.append((f"b{n}", show, pub, _week(pub, 700, 14)))
                pub = (dt.date(2026, 12, 16) + dt.timedelta(days=k)).isoformat()
                rows.append((f"a{n}", show, pub, _week(pub, after_impr, after_impr / 50)))
                n += 1
        for k in range(3):
            pub = (dt.date(2026, 12, 16) + dt.timedelta(days=k)).isoformat()
            rows.append((f"x{k}", "tesla", pub, _week(pub, after_impr, 10)))
        return rows

    def test_more_reach_needs_the_ratio_and_the_sample(self):
        g = importlib.import_module("build_youtube_growth")
        meta, reads = _reach(self._rows(1050))
        out = g.narrowing_test(meta, reads, ["modern_investing"], dt.date(2027, 1, 20))
        assert out["after"]["videos"] == 21 and out["before"]["videos"] == 18
        assert out["after_over_before_by_show"] == 1.5
        assert out["verdict"] == "more_reach"
        assert out["before"]["ctr_pct"] == 2.0

        meta, reads = _reach(self._rows(720))
        assert g.narrowing_test(meta, reads, [], dt.date(2027, 1, 20))["verdict"] == "no_difference"

    def test_a_held_show_and_an_unread_video_are_left_out(self):
        g = importlib.import_module("build_youtube_growth")
        rows = self._rows(1050)
        rows.append(("h1", "modern_investing", "2026-12-02", _week("2026-12-02", 9000, 9)))
        rows.append(("u1", "tesla", "2026-12-17", None))
        meta, reads = _reach(rows)
        out = g.narrowing_test(meta, reads, ["modern_investing"], dt.date(2027, 1, 20))
        assert "modern_investing" not in out["shows"]
        assert out["after"]["videos"] == 21

    def test_no_verdict_before_the_weeks_are_in(self):
        g = importlib.import_module("build_youtube_growth")
        meta, reads = _reach(self._rows(1050))
        out = g.narrowing_test(meta, reads, [], dt.date(2026, 12, 18))
        assert out["after"]["videos"] == 0 and out["verdict"] is None
        assert out["after"]["impressions_per_video"] is None

    def test_the_committed_file_carries_the_block_and_the_held_shows(self):
        import json

        doc = json.loads((ROOT / "api" / "youtube_growth.json").read_text(encoding="utf-8"))
        block = doc["en_long_narrowing"]
        assert block["start"] == "2026-12-16"
        assert block["held_shows"] == ["models_agents_beginners", "modern_investing"]

    def test_the_register_entry_can_be_read(self):
        doc = yaml.safe_load((ROOT / "docs" / "experiments.yaml").read_text(encoding="utf-8"))
        entry = [e for e in doc["experiments"] if e["id"] == "en-long-narrowing-2026-12-15"][0]
        assert "en_long_narrowing.verdict" in entry["criteria"]
        assert entry["readout_plan"] and str(entry["readout"]) == "2027-01-22"
