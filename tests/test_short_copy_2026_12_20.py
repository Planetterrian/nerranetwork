"""Guards for the network's own copy of each Short (Dec 20 2026).

The Nerra app plays the network's own video files, so each Short is kept on
R2 under the ``video/`` keyspace and its URL is recorded as ``video_url`` on
the Short's row in ``youtube_videos.json``. What these pin: the key shape,
that a failure or missing credentials returns "" and never raises, that the
row carries the URL only when set, and that run_show wires both.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import short_copy as SC  # noqa: E402
from engine import youtube_index as YI  # noqa: E402
from engine.config import YouTubeConfig  # noqa: E402


def test_key_sits_in_the_video_keyspace_outside_audio():
    assert SC.short_copy_r2_key("tesla", 638, 1) == "video/tesla/shorts/ep638-short1.mp4"
    assert SC.short_copy_r2_key("spacex", 7, 2) == "video/spacex/shorts/ep007-short2.mp4"


def test_no_credentials_or_no_file_returns_empty(tmp_path, monkeypatch):
    for name in ("R2_ENDPOINT_URL", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.delenv(name, raising=False)
    clip = tmp_path / "short.mp4"
    clip.write_bytes(b"x" * 10)
    assert SC.upload_short_copy(clip, "tesla", 1) == ""
    assert SC.upload_short_copy(tmp_path / "missing.mp4", "tesla", 1) == ""
    assert SC.upload_short_copy(clip, "", 1) == ""


def test_upload_uses_the_key_and_video_mp4(tmp_path, monkeypatch):
    for name in ("R2_ENDPOINT_URL", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "set")
    seen = {}

    def fake_upload(path, key, **kw):
        seen.update(key=key, **kw)
        return f"https://audio.nerranetwork.com/{key}"

    import engine.storage as storage
    monkeypatch.setattr(storage, "upload_to_r2", fake_upload)
    clip = tmp_path / "short.mp4"
    clip.write_bytes(b"x" * 10)
    url = SC.upload_short_copy(clip, "tesla", 638, 1)
    assert url == "https://audio.nerranetwork.com/video/tesla/shorts/ep638-short1.mp4"
    assert seen["content_type"] == "video/mp4"


def test_an_upload_error_never_raises(tmp_path, monkeypatch):
    for name in ("R2_ENDPOINT_URL", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "set")
    import engine.storage as storage

    def boom(*a, **k):
        raise RuntimeError("r2 down")

    monkeypatch.setattr(storage, "upload_to_r2", boom)
    clip = tmp_path / "short.mp4"
    clip.write_bytes(b"x" * 10)
    assert SC.upload_short_copy(clip, "tesla", 1) == ""


def test_an_oversized_file_is_not_a_short(tmp_path, monkeypatch):
    monkeypatch.setattr(SC, "SHORT_COPY_MAX_BYTES", 5)
    clip = tmp_path / "short.mp4"
    clip.write_bytes(b"x" * 10)
    assert SC.upload_short_copy(clip, "tesla", 1) == ""


def test_row_carries_video_url_only_when_set(tmp_path):
    index = tmp_path / "youtube_videos.json"
    url = "https://audio.nerranetwork.com/video/tesla/shorts/ep638-short1.mp4"
    assert YI.record_video(video_id="a1", show_slug="tesla", episode=638, kind="short",
                           video_url=url, index_path=index)
    assert YI.record_video(video_id="b2", show_slug="tesla", episode=639, kind="short",
                           index_path=index)
    rows = {r["video_id"]: r for r in json.loads(index.read_text())["videos"]}
    assert rows["a1"]["video_url"] == url
    assert "video_url" not in rows["b2"]


def test_reader_accepts_only_an_https_mp4():
    good = "https://audio.nerranetwork.com/video/tesla/shorts/ep638-short1.mp4"
    assert SC.video_url({"video_url": good}) == good
    assert SC.video_url({"video_url": "http://x/y.mp4"}) == ""
    assert SC.video_url({"video_url": "https://x/y.webm"}) == ""
    assert SC.video_url({}) == ""


def test_long_copy_is_off_by_default_and_uses_the_video_podcast_key(tmp_path, monkeypatch):
    assert YouTubeConfig().app_long_copy is False
    assert SC.long_copy_r2_key("vancouver", "V_Ep090_20261220.mp4") == (
        "video/vancouver/V_Ep090_20261220.mp4")
    for name in ("R2_ENDPOINT_URL", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.delenv(name, raising=False)
    clip = tmp_path / "long.mp4"
    clip.write_bytes(b"x")
    assert SC.upload_long_copy(clip, "vancouver") == ""
    source = (ROOT / "run_show.py").read_text()
    assert "upload_long_copy(" in source
    assert 'result.get("video_podcast_url")' in source


def test_switch_is_declared_and_run_show_wires_it():
    assert YouTubeConfig().app_short_copy is True
    source = (ROOT / "run_show.py").read_text()
    assert "upload_short_copy(" in source
    assert "video_url=_short_copy_url" in source
