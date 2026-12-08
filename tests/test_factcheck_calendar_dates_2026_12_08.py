"""A calendar bullet keeps its own date (fact-check 2026-12-08).

``engine.generator._strip_hallucinated_timestamps`` removes a stamp the
model invents after a headline ("Tesla Q4 results: May 06, 2026, 9:04 AM
PDT"). Its leading separator class ``[:\\-—]`` also matched the ``- `` list
marker that OPENS a bullet, so a calendar bullet whose date carries a year
lost the date and its marker: AI Chips' "On the Horizon" shipped
": Jensen Huang is scheduled to testify..." (Ep068, the bullet was
"- December 3, 2026: ..."), ", 10 a.m. ET: ..." (Ep069) and
" a.m. EST: ..." (Ep073, "- December 3, 2026, 10:00 a.m. EST: ...") on the
blog and newsletter while the script kept the dates. 15 bullets in 10
committed digests, Ep010 (Oct 1) to Ep073 (Dec 3).

The inputs below are the reconstructed originals; the guard reads no
committed output, so it is not a ``live_data`` test.
"""

from __future__ import annotations

import pytest

from engine.generator import _strip_hallucinated_timestamps as strip


# Reconstructed On the Horizon bullets -> the damaged text that shipped.
SHIPPED_DAMAGE = [
    ("- December 3, 2026: Jensen Huang is scheduled to testify publicly.",
     ": Jensen Huang is scheduled to testify publicly."),
    ("- December 24, 2026: KBTX reported this as the JETI deadline.",
     ": KBTX reported this as the JETI deadline."),
    ("- December 3, 2026, 10 a.m. ET: Jensen Huang is the sole witness.",
     ", 10 a.m. ET: Jensen Huang is the sole witness."),
    ("- December 3, 2026, 10:00 a.m. EST: the Senate Banking Committee "
     "holds an open hearing.",
     " a.m. EST: the Senate Banking Committee holds an open hearing."),
    ("- Thursday, December 17, 2026: Howard Lutnick's public hearing.",
     ": Howard Lutnick's public hearing."),
]


@pytest.mark.parametrize("bullet,damaged", SHIPPED_DAMAGE)
def test_a_leading_date_on_a_bullet_is_kept(bullet, damaged):
    out = strip(bullet)
    assert out == bullet
    assert out != damaged


@pytest.mark.parametrize("marker", ["- ", "  - ", "— ", "-\t"])
def test_any_bullet_marker_keeps_its_date(marker):
    line = f"{marker}October 13, 2026, 9:30 AM PT: AMD keynote at OCP."
    assert strip(line) == line


def test_a_whole_horizon_section_is_unchanged():
    section = (
        "### On the Horizon\n"
        "- December 3, 2026, 10:00 a.m. EST: Senate Banking hearing.\n"
        "- December 9–11: SEMICON Japan 2026 at Tokyo Big Sight.\n"
        "- December 17, 2026: Howard Lutnick's sworn appearance.\n"
        "- First half of 2027: TSMC's Tainan 3-nanometer fab ramps."
    )
    assert strip(section) == section


def test_every_kept_bullet_still_opens_on_its_date():
    """The shape the guard protects: marker, then a date or period word."""
    import re
    section = "\n".join(b for b, _ in SHIPPED_DAMAGE)
    for line in strip(section).splitlines():
        assert re.match(
            r"^- (?:[A-Z][a-z]+,? )?[A-Z][a-z]+ \d{1,2}", line), line


# The stamp the stripper exists for still goes.

def test_a_trailing_stamp_after_headline_text_still_goes():
    text = (
        "- Tesla announces Q4 results — May 06, 2026, 9:04 AM PDT\n"
        "1. Tesla Semi incentives: May 06, 2026, 9:04 AM PDT\n"
        "**Tesla recall affects 200K vehicles: May 6, 2026**"
    )
    out = strip(text)
    assert "May 06, 2026" not in out
    assert "May 6, 2026" not in out
    assert "- Tesla announces Q4 results" in out
    assert "1. Tesla Semi incentives" in out
    assert "**Tesla recall affects 200K vehicles**" in out


def test_a_dated_bullet_with_a_stamp_keeps_its_date_and_loses_the_stamp():
    line = "- December 3, 2026: Huang hearing: December 1, 2026, 9:04 AM PDT"
    assert strip(line) == "- December 3, 2026: Huang hearing"
