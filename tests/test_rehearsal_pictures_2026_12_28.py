"""Dec 28 2026: a video rehearsal buys no pictures unless it is told to.

Rehearsing a video cost about $1, nine tenths of it new pictures and clips of
an episode that already had its own, and a day of testing (about $26) helped
run the one xAI account dry in the middle of a morning's shows. Most of those
rehearsals were about cuts, captions, names and cards. Now the published
episode's own pictures stand in at the one call each purchase goes through.
"""

import io
import json
import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import rehearse_video as rv  # noqa: E402


def _picture(colour, size) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def stored(tmp_path, monkeypatch):
    """A published episode with three wide pictures and two upright ones, and
    an xAI that must not be reached."""
    from engine import gallery_library, grok_imagine, grok_video, ru_dub

    files = {f"wide{i}": _picture((i * 40, 0, 0), (160, 90)) for i in range(3)}
    files.update({f"tall{i}": _picture((0, i * 90, 0), (90, 160)) for i in range(2)})
    rows = [{"show_slug": "s", "episode_id": "ep007", "image_id": name,
             "intended_use": "segment_card" if name.startswith("wide") else "social",
             "generated_at": f"2026-12-28T10:00:{i:02d}+00:00",
             "original_url": f"https://gallery.example/{name}.png"}
            for i, name in enumerate(files)]
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"images": rows[::-1]}))   # newest first, as built

    def download(row, folder, failures=None):
        path = Path(folder) / f"{row['image_id']}.png"
        path.write_bytes(files[row["image_id"]])
        return path

    def refused(*_a, **_k):
        raise AssertionError("a rehearsal went to xAI for a picture")

    monkeypatch.setattr(ru_dub.gallery_entries_for_episode, "__kwdefaults__",
                        {"intended_use": "segment_card", "manifest_path": manifest})
    monkeypatch.setattr(gallery_library, "_download_entry", download)
    monkeypatch.setattr(grok_imagine.requests, "post", refused)
    for module, names in ((grok_imagine, ("_request_one_image", "MODEL_COST_USD")),
                          (grok_video, ("_request_one_video", "_check_video_status_once",
                                        "_download_video", "video_cost_per_second",
                                        "IMAGE_INPUT_COST_USD"))):
        for name in names:
            monkeypatch.setattr(module, name, getattr(module, name))
    shelf = rv.StoredPictures("s", 7, tmp_path / "stored")
    shelf.install()
    return shelf, files


def _made(tmp_path, aspect, prompts):
    from engine.grok_imagine import fetch_scene_images_grok

    return fetch_scene_images_grok(
        work_dir=tmp_path, episode_num=7, prompts=prompts, api_key="k", aspect=aspect,
        fallback_cover=tmp_path / "cover.jpg", label_suffix=aspect.replace(":", "x"))


def test_the_episodes_own_pictures_in_story_order_and_for_nothing(tmp_path, stored, monkeypatch):
    monkeypatch.setenv("NERRA_IMAGE_CONCURRENCY", "1")
    shelf, files = stored
    assert len(shelf) == 5
    wide = _made(tmp_path, "16:9", ["a", "b", "c", "d"])
    assert [s.path.read_bytes() for s in wide.scene_set.scenes] == [
        files[n] for n in ("wide0", "wide1", "wide2", "wide0")]   # more than it has: again
    tall = _made(tmp_path, "9:16", ["a", "b"])
    assert [s.path.read_bytes() for s in tall.scene_set.scenes] == [files["tall0"], files["tall1"]]
    assert wide.images_generated == 4 and wide.cost_usd == tall.cost_usd == 0.0


def test_an_episode_without_upright_pictures_shows_its_wide_ones(stored):
    shelf, files = stored
    shelf.rows[True] = []
    assert shelf.image("p", aspect_ratio="9:16") == files["wide0"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_a_clip_is_a_slow_push_into_its_picture(tmp_path, stored, monkeypatch):
    from engine.grok_video_clips import generate_short_clips

    monkeypatch.setenv("GROK_API_KEY", "k")
    source = tmp_path / "beat.png"
    source.write_bytes(_picture((10, 20, 30), (900, 1600)))
    for model, picture in (("grok-imagine-video-1.5-lite", source), ("grok-imagine-video", None)):
        made = generate_short_clips(work_dir=tmp_path / model, episode_num=7, count=1, seconds=2,
                                    aspect="9:16", model=model, image_path=picture, hook="h")
        assert made.failures == [] and made.total_cost_usd == 0.0
        info = rv.probe(made.paths[0])
        assert info["height"] > info["width"] and info["duration_s"] == 2.0


def test_the_report_says_what_was_spent():
    tracker = {"services": {"grok_api": {
        "model": "grok-4.3", "total_cost_usd": 9.0,
        "scene_briefs": {"estimated_cost_usd": 0.004}, "youtube_titles": {"estimated_cost_usd": 0.032}}}}
    assert rv.spent(tracker, {"grok_image_cost_usd": 0.86, "hook_short_motion_cost_usd": 0.13,
                              "long_form_motion_cost_usd": 0.19}) == {
        "text": 0.036, "pictures": 0.86, "clips": 0.32, "total": 1.22}


def test_new_pictures_are_bought_only_when_asked_for():
    text = (ROOT / ".github" / "workflows" / "render-video.yml").read_text(encoding="utf-8")
    pictures = yaml.safe_load(text)[True]["workflow_dispatch"]["inputs"]["pictures"]
    assert pictures["default"] == "own" and pictures["options"] == ["own", "new"]
    assert "IN_PICTURES: ${{ inputs.pictures }}" in text
    assert '--pictures "${IN_PICTURES:-own}"' in text
