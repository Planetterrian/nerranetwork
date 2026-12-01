"""Guards for the nightly X read (Dec 1 2026, scripts/fetch_x_metrics.py).

Proposal 5 of docs/reviews/video_review_2026_11_29.md. Dormant until the
repo variable X_METRICS_READ is 1 (Patrick's call: the X API read is paid).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("fxm", ROOT / "scripts" / "fetch_x_metrics.py")
fxm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fxm)

NOW = dt.datetime(2026, 12, 10, 6, 0, tzinfo=dt.timezone.utc)


def _row(i, days_ago, prefix="NERRANETWORK_X_", kind="post"):
    return {"id": str(1000 + i), "show_slug": "spacex", "episode_num": 170 + i,
            "env_prefix": prefix, "kind": kind, "media_kind": "video",
            "posted": NOW - dt.timedelta(days=days_ago)}


class TestDormant:
    def test_off_without_the_variable(self, monkeypatch, tmp_path):
        monkeypatch.delenv("X_METRICS_READ", raising=False)
        out = tmp_path / "x.json"
        assert fxm.main(["--out", str(out)]) == 0
        assert not out.exists()

    def test_nightly_step_is_gated_on_the_variable(self):
        wf = (ROOT / ".github" / "workflows" / "nightly-maintenance.yml").read_text()
        i = wf.index("run: python scripts/fetch_x_metrics.py")
        step = wf[wf.rfind("- name:", 0, i):i]
        assert "vars.X_METRICS_READ == '1'" in step
        assert "api/x_posts.json" in wf


class TestFixedAges:
    def test_only_the_three_ages_are_read(self):
        rows = [_row(i, d) for i, d in enumerate((0.5, 1.2, 3.5, 7.1, 12, 28.5, 31))]
        plan = fxm.plan_reads(rows, {"posts": {}}, NOW)
        ages = sorted(r["age"] for r in plan["NERRANETWORK_X_"])
        assert ages == [1, 7, 28]

    def test_an_age_already_read_is_never_read_again(self):
        rows = [_row(0, 7.2)]
        data = {"posts": {"1000": {"by_age": {"7": {"impressions": 5}}}}}
        assert fxm.plan_reads(rows, data, NOW) == {}

    def test_nightly_cap(self):
        rows = [_row(i, 1.5) for i in range(400)]
        plan = fxm.plan_reads(rows, {"posts": {}}, NOW, limit=150)
        assert sum(len(v) for v in plan.values()) == 150

    def test_accounts_read_with_their_own_credentials(self):
        rows = [_row(0, 1.5), _row(1, 1.5, prefix="X_")]
        assert set(fxm.plan_reads(rows, {"posts": {}}, NOW)) == {"NERRANETWORK_X_", "X_"}


class TestHonesty:
    def test_unreturned_metric_is_absent_never_zero(self):
        t = SimpleNamespace(public_metrics={"like_count": 3}, non_public_metrics={},
                            attachments={})
        assert fxm._metrics(t, {}) == {"likes": 3}

    def test_video_views_from_the_media(self):
        t = SimpleNamespace(public_metrics={"impression_count": 900},
                            non_public_metrics={"url_link_clicks": 4},
                            attachments={"media_keys": ["m1"]})
        media = {"m1": SimpleNamespace(public_metrics={"view_count": 310})}
        assert fxm._metrics(t, media) == {"impressions": 900, "link_clicks": 4,
                                          "video_views": 310}

    def test_a_failed_read_never_overwrites_the_file(self, tmp_path):
        out = tmp_path / "x.json"
        out.write_text(json.dumps({"schema_version": 1, "posts": {"9": {"x": 1}}}))
        before = out.read_text()

        def boom(acct, ids):
            raise RuntimeError("402 payment required")

        got = fxm.run(now=NOW, out_path=out, rows=[_row(0, 1.5)], reader=boom)
        assert got["read"] == 0 and out.read_text() == before

    def test_a_read_is_kept_per_age_and_summarised_over_min_n(self, tmp_path):
        out = tmp_path / "x.json"
        rows = [_row(i, 7.3) for i in range(6)]

        def reader(acct, ids):
            return {i: {"impressions": 100, "link_clicks": 2, "video_views": 40} for i in ids}

        fxm.run(now=NOW, out_path=out, rows=rows, reader=reader)
        data = json.loads(out.read_text())
        assert data["posts"]["1000"]["by_age"]["7"]["impressions"] == 100
        g = data["summary"]["groups"]["account:NERRANETWORK_X_"]
        assert g["posts"] == 6 and g["median_impressions"] == 100
        assert g["link_clicks_per_1000_impressions"] == 20.0
        # Under MIN_N posts a median is null, never a number from too few.
        fxm.MIN_N, old = 10, fxm.MIN_N
        try:
            assert fxm.summarise(data)["groups"]["account:NERRANETWORK_X_"][
                "median_impressions"] is None
        finally:
            fxm.MIN_N = old

    def test_status_id(self):
        assert fxm.status_id("https://x.com/i/status/1865") == "1865"
        assert fxm.status_id("") == ""
