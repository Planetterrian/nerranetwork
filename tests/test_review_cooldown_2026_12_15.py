"""Dec 15 2026 (weekly quality review, items 1 and 2).

1. A show whose review merged under a week ago is not dispatched for a
   critical (MAG 7 was reviewed and its prompt edited Dec 8, 9, 10 and 11),
   and once eligible its recent rate counts only episodes after the review.
2. Planetterrian's fact floor is 14 (11 left three first-run skips in a week).
"""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _dq():
    spec = importlib.util.spec_from_file_location(
        "dispatch_quality_reviews", ROOT / "scripts" / "dispatch_quality_reviews.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rows(show, days_crit):
    return [{"date": d, "show": show, "episode": i + 1, "critical": c}
            for i, (d, c) in enumerate(days_crit)]


def _history(show, recent_crit=1):
    prior = [(f"2026-11-{d:02d}", 0) for d in range(1, 29)]
    recent = [(f"2026-12-{d:02d}", recent_crit) for d in range(8, 15)]
    return _rows(show, prior + recent)


TODAY = "2026-12-14"
DATA = {"date": TODAY, "episodes": [{"show": "mag7", "critical": 2}]}


class TestCooldown:

    def test_a_review_merged_yesterday_holds_the_show(self):
        dq = _dq()
        assert dq.pick_review_candidate(DATA, _history("mag7"), None,
                                        {"mag7": "2026-12-13"}, TODAY) is None

    def test_the_hold_ends_after_seven_days(self):
        dq = _dq()
        assert dq.in_cooldown("mag7", {"mag7": "2026-12-08"}, "2026-12-14")
        assert not dq.in_cooldown("mag7", {"mag7": "2026-12-07"}, "2026-12-14")

    def test_no_ledger_keeps_the_old_rule(self):
        dq = _dq()
        assert dq.pick_review_candidate(DATA, _history("mag7"), None, {}, TODAY) == "mag7"

    def test_another_shows_review_never_holds_this_one(self):
        dq = _dq()
        assert dq.pick_review_candidate(DATA, _history("mag7"), None,
                                        {"tesla": "2026-12-13"}, TODAY) == "mag7"

    def test_a_must_have_miss_is_not_held(self):
        dq = _dq()
        contracts = {"shows": {"mag7": {"today": [{"checks": [
            {"ok": False, "severity": "page"}]}]}}}
        assert dq.pick_review_candidate(DATA, _history("mag7"), contracts,
                                        {"mag7": "2026-12-13"}, TODAY) == "mag7"

    def test_the_date_defaults_to_the_audit_day(self):
        dq = _dq()
        assert dq.pick_review_candidate(DATA, _history("mag7"), None,
                                        {"mag7": "2026-12-13"}) is None


class TestRateAfterTheReview:

    def test_episodes_before_the_review_never_count(self):
        dq = _dq()
        rows = _rows("mag7", [(f"2026-11-{d:02d}", 0) for d in range(1, 29)]
                     + [(f"2026-12-{d:02d}", 1) for d in range(1, 8)]
                     + [(f"2026-12-{d:02d}", 0) for d in range(9, 12)])
        assert dq.critical_rate_rise(rows, "mag7") > dq.RATE_MARGIN
        assert dq.critical_rate_rise(rows, "mag7", "2026-12-08") <= 0

    def test_ledger_dates_come_from_the_committed_ledgers(self, tmp_path):
        dq = _dq()
        (tmp_path / "mag7.yaml").write_text(
            "entries:\n  - date: '2026-12-08'\n  - date: '2026-12-11'\n", encoding="utf-8")
        assert dq.last_review_dates(tmp_path) == {"mag7": "2026-12-11"}


class TestPlanetterrianFactFloor:

    def test_the_floor_is_fourteen_and_the_skip_floor_did_not_move(self):
        from engine.config import load_config
        cfg = load_config(ROOT / "shows" / "planetterrian.yaml")
        assert cfg.llm.min_digest_facts == 14
        assert cfg.llm.min_podcast_publish_words == 750
