"""A queued teaser waits for its clip before it goes out as text (Dec 9 2026).

Modern Investing Ep254 (Dec 7) met one X 503 on the clip upload and the
teaser went out as bare text on the first attempt, although the queue had two
more attempts half an hour apart. The queue now holds the row for the clip on
every attempt but the last; the last attempt still posts the text alone, so a
post is never lost to a media outage.
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import x_post, x_queue  # noqa: E402

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 7, 14, 35, tzinfo=UTC)


def _row(attempts):
    return {"id": "1", "show_slug": "modern_investing", "episode_num": 254, "text": "t",
            "media_url": "https://audio.nerranetwork.com/x_queue/mit/a.mp4",
            "env_prefix": "NERRANETWORK_X_", "attempts": attempts,
            "due_at": "2026-12-07T14:30:00Z", "created_at": "2026-12-07T11:00:00Z"}


def _run(monkeypatch, row, *, fetch_ok=True, upload_ok=False):
    patches = []

    def rest(method, path, params=None, json=None, prefer=""):
        if method == "GET":
            return [] if params.get("status") == "eq.posted" else [row]
        if json and json.get("status") == "posting":
            return [{"id": "1"}]
        patches.append(json)
        return []

    def download(url, dest):
        if not fetch_ok:
            raise OSError("IncompleteRead")
        p = Path(dest) / "clip.mp4"
        p.write_bytes(b"x")
        return str(p)

    posted_with = []
    monkeypatch.setattr(x_queue, "_rest", rest)
    monkeypatch.setattr(x_queue, "_download", download)
    monkeypatch.setattr(x_queue, "_forget_media", lambda url: None)
    monkeypatch.setattr(x_post, "x_credentials", lambda prefix: {"k": "v"})
    import engine.x_media as x_media
    monkeypatch.setattr(x_media, "upload_media",
                        lambda path, creds: "m1" if upload_ok else None)
    import engine.publisher as publisher

    def post_to_x(text, media_ids=None, **creds):
        posted_with.append(media_ids)
        return "https://x.com/i/status/1"
    monkeypatch.setattr(publisher, "post_to_x", post_to_x)
    return x_queue.post_due(now=NOW), patches, posted_with


def test_a_failed_clip_upload_waits_for_the_next_attempt(monkeypatch):
    out, patches, posted = _run(monkeypatch, _row(0))
    assert posted == []
    assert out[0]["status"] == "retry" and out[0]["error"] == "upload_failed"
    assert patches[-1]["status"] == "queued"


def test_the_last_attempt_still_posts_the_text(monkeypatch):
    out, patches, posted = _run(monkeypatch, _row(x_queue.MAX_ATTEMPTS - 1))
    assert posted == [None] and out[0]["status"] == "posted"
    assert patches[-1]["error"] == "posted without media"


def test_a_failed_clip_download_waits_too(monkeypatch):
    out, patches, posted = _run(monkeypatch, _row(0), fetch_ok=False)
    assert posted == [] and out[0]["status"] == "retry"


def test_a_clip_that_uploads_posts_on_the_first_attempt(monkeypatch):
    out, patches, posted = _run(monkeypatch, _row(0), upload_ok=True)
    assert posted == [["m1"]] and out[0]["status"] == "posted"


def test_post_media_keeps_its_text_fallback_by_default(monkeypatch, tmp_path):
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    monkeypatch.setattr(x_post, "x_credentials", lambda prefix: {"k": "v"})
    import engine.x_media as x_media
    import engine.publisher as publisher
    monkeypatch.setattr(x_media, "upload_media", lambda path, creds: None)
    monkeypatch.setattr(publisher, "post_to_x", lambda text, media_ids=None, **c: "u")
    assert x_post.post_media(env_prefix="X_", text="t", media_paths=[clip],
                             label="l")[:2] == (True, "no_media")
    assert x_post.post_media(env_prefix="X_", text="t", media_paths=[clip], label="l",
                             text_fallback=False)[:2] == (False, "upload_failed")
