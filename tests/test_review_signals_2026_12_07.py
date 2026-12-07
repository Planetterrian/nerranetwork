"""Dec 7 2026: the review signals report this week's state.

A repeated-critical issue closes once the show's next three reviewed
episodes are free of its critical, and the network review's snapshot counts
the ledger's tracked spoken shapes in this week's scripts, so a P0 cannot be
carried forward from older ledger rows (the Dec 4 review listed sourcing talk
and the Starlink/.TO shapes as P0 while the week's 133 scripts had none).
"""

import datetime as dt
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from tests.test_daily_audit_instrument_2026_11_03 import _FakeGh, _history  # noqa: E402

TITLE = "Daily Review 2026-11-10: repeated critical — spacex: AI review: Repetitive"
CRIT = ["AI review: Repetitive"]


def _rv():
    return importlib.import_module("review_episodes")


class TestRepeatedCriticalClears:

    def _gh(self):
        return _FakeGh([{"number": 1691, "title": TITLE, "url": "u"},
                        {"number": 1616, "title": "Daily Review — rolling", "url": "r"}])

    def test_three_clean_episodes_after_the_issue_close_it(self):
        rv = _rv()
        rows = _history("spacex", [("2026-11-09", CRIT), ("2026-11-11", CRIT),
                                   ("2026-12-01", []), ("2026-12-02", []), ("2026-12-03", [])])
        gh = self._gh()
        assert rv.close_cleared_repeated_criticals(gh, rows) == 1
        number, comment = gh.closed[0]
        assert number == 1691 and "Ep102" in comment and "Ep104" in comment

    def test_a_critical_in_the_last_three_keeps_it_open(self):
        rv = _rv()
        rows = _history("spacex", [("2026-12-01", []), ("2026-12-02", CRIT), ("2026-12-03", [])])
        gh = self._gh()
        assert rv.close_cleared_repeated_criticals(gh, rows) == 0 and not gh.closed

    def test_fewer_than_three_later_reviews_keep_it_open(self):
        rv = _rv()
        rows = _history("spacex", [("2026-11-09", []), ("2026-11-10", []),
                                   ("2026-11-12", []), ("2026-11-13", [])])
        gh = self._gh()
        assert rv.close_cleared_repeated_criticals(gh, rows) == 0

    def test_another_shows_clean_run_never_closes_it(self):
        rv = _rv()
        rows = _history("tesla", [("2026-12-01", []), ("2026-12-02", []), ("2026-12-03", [])])
        assert rv.close_cleared_repeated_criticals(self._gh(), rows) == 0

    def test_the_rolling_issue_is_never_touched(self):
        rv = _rv()
        rows = _history("spacex", [("2026-12-01", []), ("2026-12-02", []), ("2026-12-03", [])])
        gh = self._gh()
        rv.close_cleared_repeated_criticals(gh, rows)
        assert [n for n, _ in gh.closed] == [1691]

    def test_the_daily_issue_run_closes_cleared_issues(self):
        rv = _rv()
        rows = _history("spacex", [("2026-12-01", []), ("2026-12-02", []), ("2026-12-03", [])])
        gh = self._gh()
        rv.create_github_issue("2026-12-03", [], client=gh, history_rows=rows)
        assert 1691 in [n for n, _ in gh.closed]


def _script(root, show, name, text):
    d = root / "digests" / show
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(text, encoding="utf-8")


class TestNetworkSnapshotCountsThisWeek:

    def test_each_tracked_shape_is_counted_in_this_weeks_files_only(self, tmp_path):
        import review_snapshot as rs
        _script(tmp_path, "omni_view_north_america", "NA_Ep020_20261205_tts.txt",
                "The Guardian is the source for the order.\nPlain line.\n")
        _script(tmp_path, "spacex", "SpaceX_Ep129_20261206_tts.txt",
                "Flight twenty with the Starlink fifteen to twenty-five mission.\n"
                "Starlink satellites to comply with the rule.\n")
        _script(tmp_path, "modern_investing", "MIT_Ep194_20261207_tts.txt",
                "We picked DOL.TO after a screen.\n")
        _script(tmp_path, "modern_investing", "MIT_Ep180_20261101_tts.txt",
                "Old pick BTE.TO.\n")
        doc = rs.spoken_shape_counts(tmp_path, dt.date(2026, 12, 7))
        assert doc["files"] == 3
        assert [c for _, c, _ in doc["shapes"]] == [1, 1, 1]

    def test_the_network_snapshot_carries_the_section(self, tmp_path):
        import review_snapshot as rs
        lines = rs.spoken_shapes_section(tmp_path, dt.date(2026, 12, 7))
        assert lines[0].startswith("## Spoken shapes in this week's scripts (0 ")
        assert any("not carried forward" in line for line in lines)

    def test_the_output_contract_requires_a_current_p0(self):
        text = (ROOT / "scripts" / "run_show_review.py").read_text(encoding="utf-8")
        assert "A P0 must be true in this week's" in text
