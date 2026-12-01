"""Dec 1 2026 network performance pass.

Measured over the two weeks to Dec 1 (5,469 workflow runs; step timings for
1,624 of them; 130 job logs): an episode took a median 12.6 minutes from its
dispatch to published audio, and 2.8 of those minutes were setup before its
pipeline started. Guards for what this pass changed:

* the per-show smoke tests run beside the shows, never in front of them;
* the dependency install uses a pinned uv, with pip as the fallback;
* a paced host (Reddit) that refuses two feeds in a run is not asked again
  in that run.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import requests
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _wf(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


class TestSmokeTestsRunBesideTheShows:
    def test_no_run_job_step_is_the_smoke_tests(self):
        run = _wf("run-show.yml")["jobs"]["run"]
        names = [st.get("name") for st in run["steps"]]
        assert "Run smoke tests" not in names

    def test_the_smoke_job_needs_only_the_gate(self):
        jobs = _wf("run-show.yml")["jobs"]
        smoke = jobs["smoke"]
        assert smoke["needs"] == "gate"
        names = [st.get("name") for st in smoke["steps"]]
        assert "Run smoke tests" in names
        assert "matrix" not in str(smoke.get("strategy", "")), "once per run, not once per show"
        for name, job in jobs.items():
            needs = job.get("needs", [])
            needs = [needs] if isinstance(needs, str) else needs
            assert "smoke" not in needs, f"{name} must never wait on the smoke tests"


class TestDependenciesInstallWithUv:
    ACTION = (ROOT / ".github/actions/setup-python/action.yml").read_text(encoding="utf-8")

    def test_uv_is_pinned(self):
        m = re.search(r'UV_VERSION:\s*"(\d+\.\d+\.\d+)"', self.ACTION)
        assert m, "uv must be pinned to an exact version"
        assert '"uv==${UV_VERSION}"' in self.ACTION

    def test_pip_is_the_fallback(self):
        assert 'python -m pip install --disable-pip-version-check -r "$REQ_FILE"' in self.ACTION
        assert 'pip install -r "$REQ_FILE"' in self.ACTION

    def test_inputs_reach_the_shell_through_env(self):
        step = self.ACTION[self.ACTION.index("- name: Install dependencies"):]
        run = step[step.index("run: |"):]
        assert "${{ inputs." not in run


class _Resp:
    def __init__(self, status: int):
        self.status_code = status
        self.content = b"<rss><channel></channel></rss>"

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Client Error", response=self)


@pytest.fixture()
def fake_reddit(monkeypatch):
    from engine import fetcher
    calls: list = []
    status = {"reddit": 429, "other": 200}

    def fake_get(url, headers=None, timeout=None):
        calls.append(url)
        return _Resp(status["reddit"] if "reddit.com" in url else status["other"])

    monkeypatch.setattr(fetcher.requests, "get", fake_get)
    monkeypatch.setattr(fetcher, "_pacing_sleep", lambda s: None)
    monkeypatch.setattr(fetcher, "_host_last_request", {})
    monkeypatch.setattr(fetcher._fetch_url_with_retry.retry, "sleep", lambda s: None)
    fetcher._host_refusals.clear()
    return fetcher, calls, status


REDDIT = ["https://www.reddit.com/r/investing/.rss",
          "https://www.reddit.com/r/stocks/.rss",
          "https://www.reddit.com/r/CanadianInvestor/.rss"]


class TestARefusingHostIsAskedLess:
    def _fetch(self, fetcher, url):
        try:
            fetcher._fetch_feed_url(url)
            return "ok"
        except Exception as exc:  # noqa: BLE001 — the type IS the result
            return type(exc).__name__

    def test_two_refused_feeds_stop_the_rest(self, fake_reddit):
        fetcher, calls, _ = fake_reddit
        out = [self._fetch(fetcher, u) for u in REDDIT]
        assert out == ["ThrottledError", "ThrottledError", "HostRefusedError"]
        # Three attempts each for the first two; nothing sent for the third.
        assert len(calls) == 6

    def test_a_later_pass_of_the_ladder_asks_nothing(self, fake_reddit):
        fetcher, calls, _ = fake_reddit
        for u in REDDIT:
            self._fetch(fetcher, u)
        before = len(calls)
        for u in REDDIT:  # the 48 h / 72 h widening passes
            assert self._fetch(fetcher, u) == "HostRefusedError"
        assert len(calls) == before

    def test_a_404_from_the_host_is_a_refusal(self, fake_reddit):
        fetcher, calls, status = fake_reddit
        status["reddit"] = 404
        out = [self._fetch(fetcher, u) for u in REDDIT]
        assert out == ["HTTPError", "HTTPError", "HostRefusedError"]
        assert len(calls) == 2, "a 404 is never retried"

    def test_an_answer_resets_the_count(self, fake_reddit):
        fetcher, calls, status = fake_reddit
        assert self._fetch(fetcher, REDDIT[0]) == "ThrottledError"
        status["reddit"] = 200
        assert self._fetch(fetcher, REDDIT[1]) == "ok"
        status["reddit"] = 429
        assert self._fetch(fetcher, REDDIT[2]) == "ThrottledError"
        assert self._fetch(fetcher, REDDIT[0]) == "ThrottledError", "one refusal since the answer"

    def test_other_hosts_are_never_skipped(self, fake_reddit):
        fetcher, calls, status = fake_reddit
        for u in REDDIT:
            self._fetch(fetcher, u)
        status["other"] = 429
        for _ in range(4):
            assert self._fetch(fetcher, "https://example.com/feed.rss") == "ThrottledError"
        assert calls.count("https://example.com/feed.rss") == 12

    def test_a_skipped_feed_is_a_failed_feed_with_a_reason(self, fake_reddit, caplog):
        fetcher, calls, _ = fake_reddit
        out = fetcher.fetch_rss_articles([{"url": u} for u in REDDIT], cutoff_hours=24,
                                         max_workers=1)
        assert out == []
        assert len(calls) == 6
        assert "refused 2 feeds this run" in caplog.text
