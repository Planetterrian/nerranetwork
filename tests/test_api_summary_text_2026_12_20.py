"""``summary_text`` in api/episodes.json (Dec 20 2026): the apps' clean
summary. No tags, no URLs, no show-name line, clipped on words."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT)]

import generate_api as g  # noqa: E402


def test_plain_summary_is_clean_and_clipped():
    desc = (
        "SpaceX Daily\n<b>REAL-TIME SPCX price:</b> $120 ▲ $2\n\n"
        "<b>Falcon 9 flew again today.</b>\n\nTop News\n\n"
        "See [the launch](https://example.com/a) at https://example.com/b. "
        + "More words follow here. " * 30
    )
    out = g.plain_summary(desc, show_name="SpaceX Daily")
    assert out.startswith("Falcon 9 flew again today.")
    assert "<" not in out and "http" not in out and "Top News" not in out
    assert "price" not in out.lower()
    assert "the launch" in out
    assert len(out) <= g.SUMMARY_TEXT_MAX


def test_empty_description():
    assert g.plain_summary("", show_name="X") == ""
