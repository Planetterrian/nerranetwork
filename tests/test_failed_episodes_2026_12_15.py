"""Guards for the Dec 15 2026 failed-episodes pass.

Two episodes missed Nerra Daily on Dec 15:

* Fascinating Frontiers Ep284: the digest stream stayed open for 1,700 s
  against a 900 s wall (the wall was only checked when a chunk arrived),
  then xAI ended it with "Service temporarily unavailable" and the run
  FAILED, which gets no same-morning retry.
* Vancouver Ep084: GitHub delivered the previous day's 16:45 nightly cron
  at 13:01 UTC, 15 minutes outside the 20 h "already ran" window; it
  rewrote every blog_<show>.rss mid-slate and Vancouver's push stopped on
  blog_vancouver.rss (recovery PR #1961).
"""

from __future__ import annotations

import datetime
import json
import subprocess
import time
from pathlib import Path

import openai
import pytest

from engine import generator as G
from engine import skip_retry

ROOT = Path(__file__).resolve().parent.parent


class _SilentStream:
    """A stream whose connection stays open and never yields a chunk."""

    def __init__(self, hold: float):
        self._hold = hold
        self.closed = False

    def __iter__(self):
        time.sleep(self._hold)
        return iter(())

    def close(self):
        self.closed = True


class _ChunkStream:
    def __init__(self, pieces):
        self._pieces = pieces

    def __iter__(self):
        for i, p in enumerate(self._pieces):
            last = i == len(self._pieces) - 1
            delta = type("D", (), {"content": p})()
            choice = type("Ch", (), {"delta": delta,
                                     "finish_reason": "stop" if last else None})()
            yield type("K", (), {"choices": [choice], "usage": None})()

    def close(self):
        pass


class _Client:
    def __init__(self, stream):
        self.chat = type("C", (), {})()
        self.chat.completions = type("X", (), {})()
        self.chat.completions.create = lambda **kw: stream


class TestStreamWallDeadline:
    def test_a_silent_open_stream_times_out_at_the_wall(self):
        stream = _SilentStream(hold=30)
        started = time.monotonic()
        with pytest.raises(openai.APITimeoutError):
            G._stream_completion(_Client(stream), {"model": "m", "messages": []},
                                 wall_timeout=0.5, model="m")
        assert time.monotonic() - started < 10

    def test_a_normal_stream_still_reads_whole(self):
        text, finish, _usage, ttft = G._stream_completion(
            _Client(_ChunkStream(["Hello", ", ", "world"])),
            {"model": "m", "messages": []}, wall_timeout=30, model="m")
        assert text == "Hello, world"
        assert finish == "stop"
        assert ttft is not None


class TestUpstreamOutageIsARetryableSkip:
    def test_reason_is_retryable(self):
        assert "llm_unavailable" in skip_retry.RETRYABLE_SKIP_REASONS
        marker = {"date": "2026-12-15", "reason": "llm_unavailable", "skips_today": 1}
        go, _ = skip_retry.retry_decision(marker, today_iso="2026-12-15",
                                          published_today=False)
        assert go

    def test_run_show_skips_on_an_outage(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        i = src.index("x_thread = generate_digest(template_vars, config, tracker=tracker)")
        window = src[i:i + 6000]
        assert "except _MODEL_UNAVAILABLE_ERRORS" in window
        assert '"llm_unavailable"' in window

    def test_server_errors_are_an_outage(self):
        assert openai.InternalServerError in G._MODEL_UNAVAILABLE_ERRORS
        assert openai.APITimeoutError in G._MODEL_UNAVAILABLE_ERRORS

    def test_an_outage_skip_stays_a_missed_episode_for_the_audit(self, tmp_path, monkeypatch):
        import review_episodes as R
        slug = "fascinating_frontiers"
        info = R.SHOW_REGISTRY[slug]
        day = datetime.date(2026, 12, 15)
        out = tmp_path / info["output_dir"]
        out.mkdir(parents=True)
        (out / ".skip_20261215.json").write_text(json.dumps(
            {"date": day.isoformat(), "reason": "llm_unavailable"}))
        monkeypatch.setattr(R, "PROJECT_ROOT", tmp_path)
        issues = R.check_missed_episodes(day, [], show_filter=slug)
        assert issues and issues[0].severity == "critical"
        assert "Missed episode" in issues[0].title


def _is_regenerable(path: str) -> bool:
    script = ROOT / "scripts" / "push_show_artifacts.sh"
    cmd = (f'eval "$(sed -n \'/^is_regenerable()/,/^}}/p\' {script})"; '
           f'is_regenerable "{path}"')
    return subprocess.run(["bash", "-c", cmd]).returncode == 0


class TestBlogFeedConflict:
    def test_a_show_blog_feed_is_regenerable(self):
        assert _is_regenerable("blog_vancouver.rss")

    def test_the_network_aggregate_is_not(self):
        assert not _is_regenerable("blog.rss")
        assert not _is_regenerable("vancouver_podcast.rss")


def test_late_nightly_cron_window_covers_a_day_late_delivery():
    wf = (ROOT / ".github" / "workflows" / "nightly-maintenance.yml").read_text()
    assert "date -u -d '28 hours ago'" in wf
