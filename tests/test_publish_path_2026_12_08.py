"""Dec 8 2026 code-health pass: a failed R2 upload still published.

``run_publish_phase`` set ``r2_upload_failed`` "to let the caller decide how
to abort" and nothing read it: the feed item and the summaries record fell
back to a GitHub Pages path for the MP3, which is gitignored (a 404 under a
GUID no app re-fetches). The phase now tells a failed upload from a run
with no credentials, and run_show stops before any feed write on a failure.
"""
from __future__ import annotations

import datetime as dt
import types
from pathlib import Path

import pytest

import engine.storage as storage
from engine.config import AnalyticsConfig, StorageConfig
from engine.pipeline import run_publish_phase

ROOT = Path(__file__).resolve().parent.parent
_ENVS = ("R2_ENDPOINT_URL", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")


def _config():
    return types.SimpleNamespace(
        slug="tesla", storage=StorageConfig(provider="r2", public_base_url="https://audio.example"),
        analytics=AnalyticsConfig(enabled=True))


def _run(tmp_path):
    mp3 = tmp_path / "Ep1.mp3"
    mp3.write_bytes(b"ID3")
    return run_publish_phase(
        _config(), episode_num=1, today=dt.date(2026, 12, 8), today_str="x",
        hook="", digest_text="", final_mp3=mp3, digests_dir=tmp_path,
        metrics=None, args=None)


def test_a_failed_upload_with_credentials_is_a_failure(tmp_path, monkeypatch):
    for name in _ENVS:
        monkeypatch.setenv(name, "set")
    monkeypatch.setattr(storage, "upload_to_r2", lambda *a, **k: (_ for _ in ()).throw(OSError("boom")))
    out = _run(tmp_path)
    assert out.get("r2_upload_failed") is True
    assert "rss_audio_url" not in out


def test_no_credentials_is_not_a_failure(tmp_path, monkeypatch):
    for name in _ENVS:
        monkeypatch.delenv(name, raising=False)
    out = _run(tmp_path)
    assert "r2_upload_failed" not in out and out.get("r2_credentials_missing") is True


def test_a_good_upload_gets_the_op3_prefix(tmp_path, monkeypatch):
    for name in _ENVS:
        monkeypatch.setenv(name, "set")
    monkeypatch.setattr(storage, "upload_to_r2", lambda *a, **k: "https://audio.example/tesla/Ep1.mp3")
    out = _run(tmp_path)
    assert out["r2_audio_url"] == "https://audio.example/tesla/Ep1.mp3"
    assert out["rss_audio_url"].startswith("https://op3.dev/e/")


@pytest.mark.parametrize("provider, envs, want", [
    ("r2", _ENVS, True), ("r2", _ENVS[:2], False), ("github", _ENVS, False)])
def test_credentials_present(monkeypatch, provider, envs, want):
    for name in _ENVS:
        monkeypatch.delenv(name, raising=False)
    for name in envs:
        monkeypatch.setenv(name, "v")
    cfg = types.SimpleNamespace(storage=StorageConfig(provider=provider))
    assert storage.r2_credentials_present(cfg) is want


def test_run_show_stops_before_the_feed_write():
    src = (ROOT / "run_show.py").read_text(encoding="utf-8")
    body = src[src.index("publish_outcomes = run_publish_phase("):]
    guard = body.index('if publish_outcomes.get("r2_upload_failed"):')
    assert guard < body.index("_write_rss_feed()")
    assert guard < body.index("save_summary_to_github_pages(")
    assert "raise RuntimeError(" in body[guard:body.index("_write_rss_feed()")]


def test_a_missing_hook_never_speaks_the_digest_header(monkeypatch):
    """``run_generation_phase`` took the digest's raw first line as the
    {hook} whenever the extracted hook was empty, so the sanitised fallback
    written after DP Pod Ep001 spoke a markdown header could never run."""
    import engine.generator as g
    from engine.config import load_config
    from engine.pipeline import run_generation_phase

    seen = {}

    def fake_script(tv, config, tracker=None, **_kw):
        seen["hook"] = tv.get("hook")
        return "Host: hi.\n"

    monkeypatch.setattr(g, "generate_podcast_script", fake_script)
    monkeypatch.setattr(g, "take_combined_script", lambda: None)
    cfg = load_config(ROOT / "shows" / "tesla.yaml")
    digest = ("# Tesla Shorts Time — Daily Digest\n━━━━━━━━\n"
              "**Tesla expands robotaxi to three more cities tonight**\n\n### Top News\n...")
    _x, _s, _c, hook = run_generation_phase(
        cfg, episode_num=700, today_str="December 08, 2026", hook=None,
        x_thread=digest, extra_context={}, template_vars={"news_section": ""})
    assert hook == "Tesla expands robotaxi to three more cities tonight"
    assert seen["hook"] == hook


@pytest.mark.parametrize("url", [
    "https://en.wikipedia.org/wiki/Apple_II_(original)",
    "https://www.cell.com/cell/fulltext/S0092-8674(24)00123-4",
    "https://example.com/plain/path",
])
def test_a_link_with_parentheses_keeps_its_whole_url(url):
    """28 committed feed links pointed at "…/Apple_II_(original" because the
    link regex stopped at the first ")"."""
    from engine.publisher import _markdown_to_rss_html
    html = _markdown_to_rss_html(f"Source: [the page]({url}) and more.")
    assert f'<a href="{url}">the page</a>' in html, html
    assert html.rstrip().endswith("and more.") or "and more." in html


def test_the_summaries_file_is_replaced_whole(tmp_path):
    import json
    from engine.publisher import save_summary_to_github_pages
    path = tmp_path / "summaries_x.json"
    path.write_text(json.dumps({"podcast": "x", "summaries": [{"episode_num": 1}]}))
    out = save_summary_to_github_pages(
        summary_text="t", summaries_json_path=path, podcast_name="x",
        episode_num=2, episode_title="Ep 2", audio_url="https://a/2.mp3",
        rss_url="https://a/x.rss")
    assert out == path
    data = json.loads(path.read_text())
    assert [s["episode_num"] for s in data["summaries"]] == [2, 1]
    assert [p.name for p in tmp_path.iterdir()] == ["summaries_x.json"]
    assert oct(path.stat().st_mode & 0o777) == "0o644"
