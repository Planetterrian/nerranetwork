"""A quiet commute is still a commute (Dec 17 2026).

The commute prompt asks for "a few plain words" on a route with nothing
reported, and the brief parser's 30-word floor threw every such answer away:
"local brief rejected at 13 / 20 / 12 words" in the Dec 15, 16 and 17 batch
runs, so the member who asked for their routes heard nothing about them on
exactly the days the routes were clear. The commute now has its own floor
(``engine.personal_travel.COMMUTE_MIN_WORDS``); every other brief keeps 30.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
import types
from pathlib import Path

from engine import personal_layout as pl
from engine import personal_travel as pt
from engine.personal_edition import PersonalSpec, parse_local_brief

ROOT = Path(__file__).resolve().parent.parent
WED = dt.date(2026, 12, 16)
QUIET = ("South Surrey to Granville Island by car. "
         "Nothing reported affects it today.")


def _builder():
    spec = importlib.util.spec_from_file_location(
        "build_personal_feeds_quiet", ROOT / "scripts" / "build_personal_feeds.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _spec() -> PersonalSpec:
    return PersonalSpec(
        token="c" * 32, shows=["spacex", "tesla"], city="Vancouver, BC",
        addons=["traffic"],
        routes=pt.clean_routes([{"from": "South Surrey", "to": "Granville Island",
                                 "mode": "car", "days": "daily"}]))


class TestFloors:
    def test_researched_briefs_keep_thirty(self):
        assert parse_local_brief(QUIET) is None
        assert parse_local_brief("word " * 30)

    def test_commute_floor_takes_a_quiet_route_and_refuses_a_fragment(self):
        lo = pt.COMMUTE_MIN_WORDS
        assert 5 <= lo < len(QUIET.split())
        assert parse_local_brief(QUIET, min_words=lo) == QUIET
        assert parse_local_brief("South Surrey to Granville Island.", min_words=lo) is None
        assert parse_local_brief("SKIP", min_words=lo) is None


class TestBuilder:
    def test_generate_commute_keeps_the_quiet_answer(self, monkeypatch):
        mod = _builder()
        fake = types.ModuleType("digests.xai_grok")
        fake.grok_generate_text = lambda **kw: (QUIET, {})
        monkeypatch.setitem(sys.modules, "digests.xai_grok", fake)
        spec = _spec()
        assert pt.wants_commute(spec.effective_addons(), spec.routes, WED)
        assert mod.generate_commute(spec, WED) == QUIET

    def test_a_quiet_commute_is_whole_in_your_morning(self):
        layout = pl.plan_layout(
            [pl.Item("commute", "commute", pt.COMMUTE_CHAPTER_TITLE, QUIET)], 3)
        assert QUIET in layout.morning
        assert layout.details == [] and layout.covered == ["commute"]
