"""The "Next start line" cards move on by themselves (27 December 2026).

They were pinned by hand to the Route du Rhum and stood at zero for two months
after it started on 1 November 2026."""
import datetime as dt

import generate_html as gh

UTC = dt.timezone.utc
RECORD = [
    {"label": "Village", "when": "2026-10-20T00:00:00+02:00"},
    {"label": "Vendee", "when": "2028-11-12T13:02:00+01:00", "start_line": True},
    {"label": "Rhum", "when": "2026-11-01T13:02:00+01:00", "start_line": True},
    {"label": "RORC", "when": "2027-01-10T00:00:00+00:00", "start_line": True, "date_only": True},
]


def _at(*a):
    return gh._next_start_line(RECORD, now=dt.datetime(*a, tzinfo=UTC)).get("label")


def test_counts_to_the_nearest_start_still_ahead():
    assert _at(2026, 10, 1) == "Rhum"          # an event that is no start is never picked
    assert _at(2026, 11, 1, 12, 1) == "Rhum"
    assert _at(2026, 11, 1, 12, 3) == "RORC"   # the minute after the gun
    assert _at(2026, 12, 27) == "RORC"


def test_a_start_without_a_time_stays_next_for_its_whole_day():
    assert _at(2027, 1, 10, 23, 59) == "RORC"
    assert _at(2027, 1, 11, 0, 1) == "Vendee"


def test_nothing_ahead_or_nothing_on_record():
    assert _at(2030, 1, 1) == "Vendee"
    assert gh._next_start_line([]) == {} and gh._next_start_line(None) == {}
    assert gh._next_start_line([{"label": "x", "when": "soon", "start_line": True}]) == {}
