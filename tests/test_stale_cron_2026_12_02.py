"""Dec 2 2026: a GitHub cron that arrives after UTC midnight is yesterday's slot.

The run-show gate dates a scheduled run by the clock, so Dec 1's crons,
delivered 21-22 hours late, published 19 shows' Dec 2 episodes between
06:13 and 09:09 UTC (01:13-04:09 Eastern), hours before their slots, and
turned the scheduler Worker's on-time dispatches into duplicate skips. The
gate now drops such a cron as a known no-op.
"""

import datetime
import re
import textwrap
from pathlib import Path

_WF = (Path(__file__).resolve().parent.parent / ".github" / "workflows"
       / "run-show.yml").read_text(encoding="utf-8")


def _crossed_midnight():
    m = re.search(r"( +)def _cron_crossed_midnight\(expr, now\):\n(?:\1 .*\n)+", _WF)
    assert m, "the gate lost its stale-cron check"
    ns = {}
    exec(textwrap.dedent(m.group(0)), ns)
    return ns["_cron_crossed_midnight"]


def _at(h, m):
    return datetime.datetime(2026, 12, 2, h, m, tzinfo=datetime.timezone.utc)


def test_a_cron_delivered_after_midnight_is_stale():
    f = _crossed_midnight()
    # Unintended Consequences' 09:00 cron arrived at 06:13 UTC on Dec 2.
    assert f("0 9 * * *", _at(6, 13))
    # Omni View World's 11:10 cron arrived at 00:00 UTC on Dec 1.
    assert f("10 11 * * *", _at(0, 0))


def test_an_on_time_or_same_day_late_cron_still_runs():
    f = _crossed_midnight()
    assert not f("0 9 * * *", _at(9, 0))
    assert not f("0 9 * * *", _at(9, 7))
    # Six hours late, the same UTC day: still the fallback for that slot.
    assert not f("0 9 * * *", _at(15, 30))
    assert not f("15 13 * * *", _at(23, 59))


def test_the_gate_applies_it_before_the_day_filters_and_never_warns_unknown():
    i = _WF.index("if entry and _cron_crossed_midnight(event_schedule, now_utc):")
    assert i < _WF.index("show_slug, day_filter = entry")
    block = _WF[i:_WF.index("if entry:\n", i)]
    assert "known_noop = True" in block
    # A dropped stale cron is not an "unknown cron expression".
    assert "elif event_schedule:" in _WF
