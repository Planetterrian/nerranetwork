"""Nerra Daily email polish (Dec 1 2026): one release time per card when the
long-form and the Short share a slot, and compact alt text for clients that
block pictures."""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import engine.nerra_daily_email as E  # noqa: E402

NOW = dt.datetime(2026, 12, 1, 11, 0, tzinfo=dt.timezone.utc)


def _pick():
    show = SimpleNamespace(slug="tesla")
    story = {"episode_num": 682, "post_url": "blog/tesla/ep682.html"}
    return SimpleNamespace(show=show, story=story)


def test_a_shared_release_time_is_said_once(monkeypatch):
    monkeypatch.setattr(E, "_release_note", lambda at, now: " (from 7:15 AM ET)" if at else "")
    vids = {682: {"long": "https://y/l", "short": "https://y/s", "long_at": "x", "short_at": "x"}}
    html = E._actions_html(_pick(), now=NOW, videos=vids)
    assert html.count("(from 7:15 AM ET)") == 1
    assert html.rstrip("</div>").endswith("(from 7:15 AM ET)")


def test_different_release_times_each_stay(monkeypatch):
    notes = {"a": " (from 7:15 AM ET)", "b": " (from 9:15 AM ET)"}
    monkeypatch.setattr(E, "_release_note", lambda at, now: notes.get(at, ""))
    vids = {682: {"long": "https://y/l", "short": "https://y/s", "long_at": "a", "short_at": "b"}}
    html = E._actions_html(_pick(), now=NOW, videos=vids)
    assert "7:15" in html and "9:15" in html


def test_pictures_carry_compact_alt_text_styles():
    src = (ROOT / "engine" / "nerra_daily_email.py").read_text(encoding="utf-8")
    assert src.count("{_ALT_TEXT}") == 2
    assert "font-size:11px" in E._ALT_TEXT and "#64748b" in E._ALT_TEXT
