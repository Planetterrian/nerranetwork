"""Dec 8 2026: Vancouver's local slots are on Vancouver's clock.

B.C. stays on UTC-7 all year from Nov 1 2026 (tests/test_times_are_pacific.py).
engine.release_schedule timed Vancouver's hook Short and newsletter in
America/Los_Angeles, an hour behind Vancouver every winter.
"""
import datetime as dt

from engine import release_schedule as rs

UTC = dt.timezone.utc


def test_the_local_zone_is_vancouver():
    assert str(rs.PACIFIC) == "America/Vancouver"


def test_winter_short_is_seven_vancouver_not_eight():
    # Dec 8 2026, 13:00 UTC = 6:00 Vancouver (UTC-7).
    t = rs.youtube_short_time("vancouver", dt.datetime(2026, 12, 8, 13, 0, tzinfo=UTC))
    assert t == dt.datetime(2026, 12, 8, 14, 0, tzinfo=UTC)  # 7:00 Vancouver


def test_winter_newsletter_is_six_vancouver():
    t = rs.newsletter_send_time("vancouver", dt.datetime(2026, 12, 8, 12, 0, tzinfo=UTC))
    assert t == dt.datetime(2026, 12, 8, 13, 0, tzinfo=UTC)  # 6:00 Vancouver
    # Past 6:00 Vancouver it sends at once.
    assert rs.newsletter_send_time("vancouver", dt.datetime(2026, 12, 8, 13, 20, tzinfo=UTC)) is None


def test_summer_is_unchanged():
    # Before Nov 2026 the two zones agreed in summer (both UTC-7).
    t = rs.youtube_short_time("vancouver", dt.datetime(2026, 7, 8, 12, 15, tzinfo=UTC))
    assert t == dt.datetime(2026, 7, 8, 14, 0, tzinfo=UTC)
