"""Dec 1 2026: a show cover never ships its 3000 px podcast master to a page.

``assets/covers/<show>.jpg`` is the 3000x3000 artwork podcast directories
need (360-460 KB each). Every page shows it at 32-360 px, and the 400/800/
1400 px WebP copies already sit beside it. Four templates still asked for
the master: the blog hub (/blog/, 31 covers at 48 px) and the press kit.
Measured with every lazy image scrolled in (Playwright, 1280x900): /blog/
10.8 MB -> 1.1 MB, press.html 10.5 MB -> 2.2 MB, card boxes identical.
"""

from __future__ import annotations

import re
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
IMG = re.compile(r"<img\b[^>]*podcast_image[^>]*>", re.S)


def test_every_cover_img_offers_the_small_copies():
    bare = []
    for path in sorted(TEMPLATES.glob("*.j2")):
        text = path.read_text(encoding="utf-8")
        for m in IMG.finditer(text):
            tag = m.group(0)
            if "srcset" in tag:
                continue
            before = text[: m.start()]
            if before.rfind("<picture") > before.rfind("</picture>"):
                continue  # inside a <picture> with a WebP <source>
            line = text.count("\n", 0, m.start()) + 1
            bare.append(f"{path.name}:{line}")
    assert bare == [], f"a cover <img> loads the 3000 px master: {bare}"


def test_every_cover_has_its_small_copies():
    covers = TEMPLATES.parent / "assets" / "covers"
    missing = [
        jpg.name for jpg in covers.glob("*.jpg")
        if not all((covers / f"{jpg.stem}{suffix}.webp").exists()
                   for suffix in ("-400", "-800", ""))
    ]
    assert missing == []
