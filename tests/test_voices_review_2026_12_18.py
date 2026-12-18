"""Guards from the Dec 18 2026 Nerra Voices / Age of AI review.

* The weekly lessons pass queried PostgREST with a "+00:00" timestamp, so
  every Monday run since Oct 21 returned HTTP 400 for both shows, caught the
  exception per show and exited 0: eight green runs, nothing adopted,
  merged, dropped or retired.
* Narration judged every take against 2.4 words a second; Mira reads at about
  3.1, so every checkable paragraph was recorded three times.
"""

from __future__ import annotations

import datetime as dt
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipelines" / "voices"))


def _fresh(name: str):
    sys.modules.pop(name, None)
    return importlib.import_module(name)


class TestWeeklyLessonsQuery:
    def test_since_is_a_z_instant(self):
        W = _fresh("adopt_lessons_weekly")
        now = dt.datetime(2026, 12, 21, 14, 51, 0, 123456, tzinfo=dt.timezone.utc)
        since = W._since(now)
        assert since.endswith("Z")
        assert "+" not in since
        assert since.startswith("2026-12-14T14:51:00")

    def test_since_converts_a_local_clock_to_utc(self):
        W = _fresh("adopt_lessons_weekly")
        vancouver = dt.timezone(dt.timedelta(hours=-7))
        since = W._since(dt.datetime(2026, 12, 21, 7, 51, tzinfo=vancouver))
        assert since.startswith("2026-12-14T14:51:00") and since.endswith("Z")

    def test_week_rooms_sends_no_plus_sign(self, monkeypatch):
        W = _fresh("adopt_lessons_weekly")
        seen = []
        monkeypatch.setattr(W, "sb_select", lambda table, q="": seen.append(q) or [])
        W.week_rooms("age_of_ai", dt.datetime(2026, 12, 21, tzinfo=dt.timezone.utc))
        assert seen and all("+" not in q for q in seen)

    def test_a_failed_show_fails_the_job(self, monkeypatch):
        W = _fresh("adopt_lessons_weekly")

        def boom(slug, dry_run=False):
            raise RuntimeError("400 Client Error")

        monkeypatch.setattr(W, "run", boom)
        monkeypatch.setattr(sys, "argv", ["adopt_lessons_weekly.py", "--show", "age_of_ai"])
        assert W.main() == 1

    def test_a_clean_pass_exits_zero(self, monkeypatch):
        W = _fresh("adopt_lessons_weekly")
        monkeypatch.setattr(W, "run", lambda slug, dry_run=False: {})
        monkeypatch.setattr(sys, "argv", ["adopt_lessons_weekly.py", "--show", "age_of_ai"])
        assert W.main() == 0


class TestNarrationPace:
    def test_a_complete_read_at_her_measured_pace_is_not_retaken(self):
        N = _fresh("narrate")
        # The slowest complete reads in the Nov 13 - Dec 9 logs ran at 0.71 of
        # the old 2.4 w/s estimate, i.e. about 3.4 s per 10 words.
        old_ratio = 0.71
        new_ratio = old_ratio * N.WORDS_PER_SEC / 2.4
        assert new_ratio >= N.RETAKE_RATIO

    def test_the_cut_off_check_still_catches_a_one_sentence_take(self):
        N = _fresh("narrate")
        # A paragraph of 60 words that came back as its first sentence (~12
        # words) at her real pace is far under the cut-off line.
        words, kept = 60, 12
        actual = kept / 3.1
        assert actual < (words / N.WORDS_PER_SEC) * N.SHORT_TAKE_RATIO
