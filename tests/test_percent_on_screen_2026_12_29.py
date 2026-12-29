"""A line with a percent sign is drawn like any other (Dec 29 2026).

``drawtext`` reads ``%`` as the start of an expansion. The escape sent it one
backslash, the option parser ate that, and ffmpeg drew nothing at all of the
line: figure cards without their figure, Shorts whose opening words lacked a
row. The string test pinned the wrong escape, so these tests look at pixels.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageChops

from engine import video

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")

LINES = [
    "42%",
    "dans 90% des oreilles traitées",
    "Акции выросли на 5,4% за день",
    "Up 4.4%: it's a record, [so far]; $1.2B",
    "between 39% and 62%",
    "100%{pts} literal",
]


def _frame(chain: str, out: Path, size: str, at: float = 0.0) -> Image.Image:
    """One frame of a black picture with *chain* (``[0:v]`` to ``[v]``) on it."""
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=black:s={size}:r=10:d=12",
         "-filter_complex", chain, "-map", "[v]", "-ss", str(at), "-frames:v", "1",
         "-update", "1", str(out)], check=True, capture_output=True, timeout=60)
    with Image.open(out) as im:
        return im.convert("RGB")


@pytest.mark.parametrize("line", LINES)
def test_the_line_drawn_is_the_line_written(line, tmp_path):
    font = video._drawtext_escape(video._find_font())
    look = "fontsize=36:fontcolor=white:x=10:y=12"
    drawn = _frame(f"[0:v]drawtext=fontfile='{font}':text='{video._drawtext_escape(line)}':"
                   f"{look}[v]", tmp_path / "a.png", "900x64")
    # The same words from a file, where nothing is escaped or expanded.
    words = tmp_path / "words.txt"
    words.write_text(line.replace("'", "’"), encoding="utf-8")
    meant = _frame(f"[0:v]drawtext=fontfile='{font}':textfile='{words}':expansion=none:"
                   f"{look}[v]", tmp_path / "b.png", "900x64")
    assert meant.getbbox(), "nothing to compare with"
    assert ImageChops.difference(drawn, meant).getbbox() is None


@pytest.mark.parametrize("stage, size", [
    (video._long_form_fact_cards_stage, "1920x1080"),
    (video._short_form_fact_cards_stage, "1080x1920"),
])
def test_a_figure_card_shows_its_figure(stage, size, tmp_path):
    chain, last = stage("[0:v]", [(6.0, "28%", "In one day")])
    frame = _frame(chain.lstrip(";") + f";{last}null[v]", tmp_path / "card.png", size, at=8.0)
    # The figure is the only thing on the card in the network's cyan.
    red, _green, blue = frame.split()
    cyan = ImageChops.subtract(blue, red).point(lambda v: 255 if v > 150 else 0)
    box = cyan.getbbox()
    assert box and box[2] - box[0] > 100, "the card stands without its figure"
