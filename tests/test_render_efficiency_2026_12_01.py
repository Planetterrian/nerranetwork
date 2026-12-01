"""Dec 1 2026: the video job spends less time on work that changes nothing.

Two measured costs of every render, each removed without changing a pixel
or a file the job publishes:

* The outro card was decoded for the WHOLE episode (``-loop 1`` with no
  duration) and overlaid with an ``enable`` window, so a 12-minute render
  scaled and blended a still picture 21,600 times to show it for 4 s. It
  now starts at its window (``-itsoffset``) and lasts its window plus one
  second (``-t``). framemd5 of a 24 s render with the card at 20-24 s was
  identical frame for frame; a 180 s render went from 106 s to 87 s.
* Scene images were requested one at a time (a median 124 s per video job
  across 69 render logs, ~11 s each). They now go out
  ``DEFAULT_IMAGE_CONCURRENCY`` at a time and are collected by prompt
  index, so file names, order, logs and cost are what the serial loop
  produced; a 429/503 is retried after a backoff instead of losing the
  image.
"""

from __future__ import annotations

import base64
import threading
import time
from pathlib import Path

import pytest

from engine import grok_imagine
from engine import video

TINY_PNG = base64.b64decode(
    b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR4nGNgAAIAAAUAAeImBZsAAAAASUVORK5CYII="
)


class TestTheOutroCardIsDecodedOnlyInItsWindow:
    def test_input_starts_at_the_window_and_lasts_it(self):
        args = video._outro_card_input("outro.png", fps=30, start=716.0, end=720.0)
        assert args[args.index("-itsoffset") + 1] == "716.00"
        assert args[args.index("-t") + 1] == "5.00"
        assert args[args.index("-loop") + 1] == "1"
        assert args[-2:] == ["-i", "outro.png"]
        # The offset must come before the input it shifts.
        assert args.index("-itsoffset") < args.index("-i")

    def test_both_long_form_builders_use_it(self):
        import inspect
        for fn in (video._single_pass_long_form_cmd, video._long_form_cmd):
            src = inspect.getsource(fn)
            if "outro_card_in" in src:
                assert "_outro_card_input(" in src, fn.__name__

    def test_no_window_is_never_negative(self):
        args = video._outro_card_input("o.png", fps=30, start=5.0, end=3.0)
        assert float(args[args.index("-t") + 1]) >= 1.0


class TestSceneImagesAreRequestedTogether:
    def _run(self, tmp_path, monkeypatch, fake, prompts, env=None):
        monkeypatch.setenv("GROK_API_KEY", "sk-test")
        if env is not None:
            monkeypatch.setenv("NERRA_IMAGE_CONCURRENCY", env)
        cover = tmp_path / "cover.jpg"
        cover.write_bytes(b"\xff\xd8\xff\xd9")
        monkeypatch.setattr(grok_imagine, "_request_one_image", fake)
        return grok_imagine.fetch_scene_images_grok(
            work_dir=tmp_path, episode_num=7, prompts=prompts,
            fallback_cover=cover, model="grok-imagine-image",
        )

    def test_requests_overlap_and_results_keep_prompt_order(self, tmp_path, monkeypatch):
        lock = threading.Lock()
        live = {"now": 0, "max": 0}

        def fake(prompt, **_kw):
            with lock:
                live["now"] += 1
                live["max"] = max(live["max"], live["now"])
            # Later prompts finish first, to prove order is by index.
            time.sleep(0.05 * (6 - int(prompt[1:])))
            with lock:
                live["now"] -= 1
            return TINY_PNG

        prompts = [f"p{i}" for i in range(6)]
        result = self._run(tmp_path, monkeypatch, fake, prompts)
        assert live["max"] == grok_imagine.DEFAULT_IMAGE_CONCURRENCY
        names = [s.path.name for s in result.scene_set.scenes]
        assert names == [f"grok_{i:02d}.jpeg" for i in range(6)]
        assert result.images_generated == 6

    def test_one_failure_still_costs_only_its_image(self, tmp_path, monkeypatch):
        def fake(prompt, **_kw):
            if prompt == "p2":
                raise grok_imagine.GrokImagineError("HTTP 400: rejected")
            return TINY_PNG

        result = self._run(tmp_path, monkeypatch, fake, [f"p{i}" for i in range(5)])
        assert result.images_generated == 4
        assert result.failures == ["prompt[2]: HTTP 400: rejected"]
        assert [s.path.name for s in result.scene_set.scenes] == [
            "grok_00.jpeg", "grok_01.jpeg", "grok_03.jpeg", "grok_04.jpeg"]

    def test_one_restores_the_serial_loop(self, tmp_path, monkeypatch):
        live = {"now": 0, "max": 0}

        def fake(prompt, **_kw):
            live["now"] += 1
            live["max"] = max(live["max"], live["now"])
            live["now"] -= 1
            return TINY_PNG

        self._run(tmp_path, monkeypatch, fake, ["a", "b", "c"], env="1")
        assert live["max"] == 1

    @pytest.mark.parametrize("raw, expected", [("", 3), ("x", 3), ("0", 1), ("99", 6), ("2", 2)])
    def test_concurrency_is_bounded(self, monkeypatch, raw, expected):
        monkeypatch.setenv("NERRA_IMAGE_CONCURRENCY", raw)
        assert grok_imagine._image_concurrency() == expected


class TestAThrottleIsAskedAgain:
    class _R:
        def __init__(self, code, data=None):
            self.status_code = code
            self._d = data or {}
            self.text = "slow down" if code >= 400 else ""

        def json(self):
            return self._d

    def test_429_then_success_returns_the_image(self, monkeypatch):
        codes = [429, 200]

        def fake_post(payload, api_key, timeout_s):
            code = codes.pop(0)
            data = {"data": [{"b64_json": base64.b64encode(b"img").decode()}]}
            return self._R(code, data if code == 200 else None)

        monkeypatch.setattr(grok_imagine, "_post_image_request", fake_post)
        monkeypatch.setattr(grok_imagine._request_one_image.retry, "sleep", lambda _s: None)
        out = grok_imagine._request_one_image(
            "p", api_key="k", model="m", size="2048x1152",
            aspect_ratio="16:9", resolution="2k")
        assert out == b"img"
        assert codes == []

    def test_a_400_still_fails_fast(self, monkeypatch):
        calls = []

        def fake_post(payload, api_key, timeout_s):
            calls.append(1)
            return self._R(401)

        monkeypatch.setattr(grok_imagine, "_post_image_request", fake_post)
        with pytest.raises(grok_imagine.GrokImagineError):
            grok_imagine._request_one_image("p", api_key="k", model="m", size="1024x1024")
        assert len(calls) == 1


def test_module_paths_exist():
    assert Path(video.__file__).exists() and Path(grok_imagine.__file__).exists()
