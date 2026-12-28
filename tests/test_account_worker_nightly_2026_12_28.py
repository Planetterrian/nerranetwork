"""The nightly calls to the account Worker: billing and email tags (Dec 28 2026)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import reconcile_billing  # noqa: E402
import sync_email_tags  # noqa: E402


class Answer:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


@pytest.fixture
def worker(monkeypatch):
    """Answers with ``worker.answer``; keeps each (url, bearer) it was asked."""
    class Worker:
        answer: object = Answer(200, {"ok": True})
        asked: list = []

    w = Worker()
    w.asked = []

    def post(url, headers, timeout):
        w.asked.append((url.split(".com")[1], headers["Authorization"]))
        if isinstance(w.answer, Exception):
            raise w.answer
        return w.answer

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setenv("PERSONAL_DEMAND_TOKEN", "counts\n")
    monkeypatch.delenv("PERSONAL_ADMIN_TOKEN", raising=False)
    return w


def test_both_use_the_counts_token(worker, capsys):
    worker.answer = Answer(200, {"ok": True, "members": 2, "past_due": 1, "billed_unmatched": 0,
                                 "paid": 2, "who": "someone@example.com"})
    assert reconcile_billing.main() == 0
    assert sync_email_tags.main([]) == 0
    assert worker.asked == [("/api/admin/reconcile-billing", "Bearer counts"),
                            ("/api/admin/sync-email-tags", "Bearer counts")]
    log = capsys.readouterr().out
    assert '"past_due": 1' in log and '"paid": 2' in log
    assert "example.com" not in log          # this log is public


def test_the_lineup_backfill_still_needs_the_admin_token(worker, monkeypatch, capsys):
    assert sync_email_tags.main(["--lineups"]) == 0
    assert worker.asked == [] and "no PERSONAL_ADMIN_TOKEN" in capsys.readouterr().out
    monkeypatch.setenv("PERSONAL_ADMIN_TOKEN", "admin")
    assert sync_email_tags.main(["--lineups"]) == 0
    assert worker.asked == [("/api/admin/sync-email-tags?lineups=1", "Bearer admin")]


@pytest.mark.parametrize("answer,said", [
    (Answer(404), "HTTP 404 (is workers/gallery deployed?)"), (Answer(503), "HTTP 503"),
    (requests.ConnectionError("x"), "could not reach the Worker")])
def test_a_failure_is_said_and_never_fails_the_nightly(worker, capsys, answer, said):
    worker.answer = answer
    assert reconcile_billing.main() == 0
    assert sync_email_tags.main([]) == 0
    log = capsys.readouterr().out
    assert log.count("::warning::") == 2 and said in log


def test_no_token_is_a_warning_not_a_silent_skip(worker, monkeypatch, capsys):
    monkeypatch.delenv("PERSONAL_DEMAND_TOKEN")
    assert reconcile_billing.main() == 0 and sync_email_tags.main([]) == 0
    assert capsys.readouterr().out.count("::warning::") == 2 and worker.asked == []


def test_the_counts_it_prints_are_the_ones_the_worker_sends():
    src = (ROOT / "workers/gallery/src/personal.ts").read_text(encoding="utf-8")
    body = src.split("export async function handleReconcileBilling")[1].split("const host")[0]
    for name in reconcile_billing.COUNTS:
        assert f"{name}:" in body, name
