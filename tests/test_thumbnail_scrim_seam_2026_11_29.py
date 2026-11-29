"""The thumbnail scrim has no seam (Nov 29 2026).

``engine.publisher._draw_bottom_scrim`` started its alpha at 30 on the first
scrim row, so every long-form thumbnail carried a hard horizontal line at 42%
of its height. The floor now eases in; the text bed below is unchanged.
"""
from PIL import Image

from engine.publisher import _draw_bottom_scrim


def _column(start_frac=0.42, h=720):
    img = Image.new("RGB", (8, h), (255, 255, 255))
    _draw_bottom_scrim(img, start_frac=start_frac)
    return [img.getpixel((4, y))[0] for y in range(h)]


def test_no_step_where_the_scrim_starts():
    col = _column()
    steps = [abs(col[y] - col[y + 1]) for y in range(len(col) - 1)]
    # A seam was a ~30/255 jump in one row; a smooth ramp moves a few levels.
    assert max(steps) <= 4


def test_text_bed_is_as_dark_as_before():
    h, start = 720, int(720 * 0.42)
    col = _column()
    band = h - start
    for y in range(start + int(band * 0.15) + 1, h, 37):
        t = (y - start) / band
        old_alpha = int(30 + 170 * (t ** 1.15))
        expected = round(255 * (1 - old_alpha / 255))
        assert abs(col[y] - expected) <= 2
