"""The long-form thumbnail, redesigned, and tested on click-through (Nov 29 2026).

WHY (docs/reviews/video_review_2026_11_29.md §2): YouTube shows the English
long-forms about 770 times each in their first week and 1.3% click. Every
thumbnail was the same template — white DejaVu capitals centred over the
lower half, the show name in 10-pixel type, an "Ep N — date" footer, no show
colour — and the picture was the first chapter's scene, not the headline's
(Tesla Ep679 "Optimus Gen 3 production" showed a boardroom with no robot).
Titles that name a thing people know earned about twice the clicks.

The new design, ``v2``:

- the SUBJECT (the named thing) on its own line in a box of the show's
  colour, the PAYOFF under it in white with a black stroke, both in Inter
  ExtraBold; text on the side of the frame away from the subject;
- a show-colour edge bar and a white chip with the show's name in DM Sans;
- no episode number and no date (YouTube prints the age itself);
- the picture drawn for the HEADLINE (one ``grok-imagine-image-2.0``
  image, $0.04, composed with the subject on the right third), falling back
  to the episode's first scene.

It ships as an A/B (experiment ``thumbnail-v2-ab-2026-11-29``): the arm is a
hash of the show and the episode, never episode or date parity, because on a
daily show those move together and the map-cut A/B already splits on odd
episodes. The arm is recorded on the video index (``thumbnail``) and as the
episode metric ``thumbnail_design``; the readout is week-one CTR at 30
videos an arm. Everything here is best-effort: any failure renders today's
thumbnail and records ``v1``.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
FONT_HEADLINE = ROOT / "assets" / "fonts" / "Inter-ExtraBold.otf"
FONT_CHIP = ROOT / "assets" / "fonts" / "DMSans-Bold.ttf"

DESIGN_V1 = "v1"
DESIGN_V2 = "v2"
MODES = ("v1", "v2", "ab")

#: Pinned, never a floating alias (CLAUDE.md). Nov 30 2026: was
#: ``grok-imagine-image-quality``, which xAI retired on Nov 2 and routed,
#: with no error, to ``grok-imagine-image-2.0-low`` -- every headline
#: picture from Nov 2 to Nov 30 was drawn by the low tier.
#: ``scripts/check_model_ids.py`` now flags a retired pin the night after.
HEADLINE_IMAGE_MODEL = "grok-imagine-image-2.0"

W, H = 1280, 720
_EDGE = 14
_MARGIN = 60
_TEXT_FRAC = 0.60
_FALLBACK_COLOR = "#6B47FF"
_DARK_TEXT = (11, 13, 20)


def _mode(config) -> str:
    yt = getattr(config, "youtube", None)
    mode = str(getattr(yt, "thumbnail_design", DESIGN_V1) or DESIGN_V1).strip().lower()
    return mode if mode in MODES else DESIGN_V1


def arm_for(slug: str, episode: int) -> str:
    """``v1`` or ``v2`` for this episode: a stable hash, half and half."""
    digest = hashlib.sha256(f"thumbnail-v2:{slug}:{int(episode)}".encode()).digest()
    return DESIGN_V2 if digest[-1] % 2 == 0 else DESIGN_V1


def design_for(config, episode: int) -> str:
    """The design this episode's long-form thumbnail uses."""
    mode = _mode(config)
    if mode == "ab":
        return arm_for(getattr(config, "slug", "") or "", episode)
    return mode


def show_color(slug: str) -> str:
    try:
        from engine.share_cards import _registry_entry

        color = str(_registry_entry(slug).get("brand_color") or "").strip()
        if color.startswith("#") and len(color) == 7:
            return color
    except Exception:  # noqa: BLE001
        pass
    return _FALLBACK_COLOR


def _rgb(hex_: str) -> Tuple[int, int, int]:
    h = hex_.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _luminance(rgb) -> float:
    def ch(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def label_text_color(box_rgb) -> Tuple[int, int, int]:
    """White on the show colour, unless white would read under 3:1 (amber)."""
    ratio = 1.05 / (_luminance(box_rgb) + 0.05)
    return (255, 255, 255) if ratio >= 3.0 else _DARK_TEXT


# ---------------------------------------------------------------------------
# Lines
# ---------------------------------------------------------------------------

def thumbnail_lines(subject: str, punch: str) -> Tuple[str, str]:
    """``(subject, payoff)`` in capitals; the payoff never repeats the subject.

    With no subject the punch is the whole message and goes in the box.
    """
    subj = " ".join(str(subject or "").upper().split()).strip(" .,:;!-")
    pay = " ".join(str(punch or "").upper().split()).strip(" .,:;!-")
    if subj and pay:
        if pay.startswith(subj + " "):
            pay = pay[len(subj) + 1:].strip()
        elif pay == subj:
            pay = ""
    if not subj and pay:
        return pay, ""
    return subj, pay


# ---------------------------------------------------------------------------
# The headline picture
# ---------------------------------------------------------------------------

def headline_image_prompt(title: str, hook: str = "", descriptor: str = "") -> str:
    """One picture for the headline, composed for text on its left side."""
    from engine.grok_imagine import NO_TEXT_HINT, QUALITY_HINT
    from engine.picture_people import anonymise

    subject = anonymise(" ".join(str(title or hook or "").split()).rstrip("."))
    style = (descriptor or "photorealistic editorial news photograph").strip()
    return ", ".join([
        f"A single striking image of the news story: {subject}",
        "the story's main subject large, close and instantly recognisable on "
        "the RIGHT third of the frame, the left third darker open space",
        style,
        "wide 16:9 framing",
        QUALITY_HINT,
        "no close-up faces of real people",
        NO_TEXT_HINT,
    ])


def generate_headline_image(work_dir: Path, episode: int, *, title: str,
                            hook: str = "", descriptor: str = "",
                            model: str = HEADLINE_IMAGE_MODEL):
    """``(path_or_None, cost_usd)``: one image drawn for the headline."""
    try:
        import os

        from engine.grok_imagine import (
            MODEL_COST_USD,
            _request_one_image,
        )

        api_key = (os.getenv("GROK_API_KEY", "").strip()
                   or os.getenv("XAI_API_KEY", "").strip())
        if not api_key or not (title or hook):
            return None, 0.0
        raw = _request_one_image(
            headline_image_prompt(title, hook, descriptor),
            api_key=api_key, model=model, size="1280x720",
            aspect_ratio="16:9", resolution="2k",
        )
        out = Path(work_dir) / f"thumbnail_headline_ep{int(episode):03d}.jpg"
        out.parent.mkdir(parents=True, exist_ok=True)
        from io import BytesIO

        from PIL import Image

        with Image.open(BytesIO(raw)) as im:
            im.convert("RGB").save(out, "JPEG", quality=92)
        return out, float(MODEL_COST_USD.get(model, 0.05))
    except Exception as exc:  # noqa: BLE001 — the scene is the fallback
        logger.warning("Headline thumbnail image failed: %s", exc)
        return None, 0.0


# ---------------------------------------------------------------------------
# Render
# ---------------------------------------------------------------------------

def _fill(img, w=W, h=H):
    from PIL import Image

    r = img.width / img.height
    nw, nh = (int(h * r), h) if r > w / h else (w, int(w / r))
    img = img.resize((max(1, nw), max(1, nh)), Image.LANCZOS)
    left, top = (nw - w) // 2, (nh - h) // 2
    return img.crop((left, top, left + w, top + h))


def text_side(img) -> str:
    """The half of the picture with less detail, where the text goes."""
    try:
        from PIL import ImageFilter, ImageStat

        g = img.convert("L").resize((320, 180)).filter(ImageFilter.FIND_EDGES)
        left = ImageStat.Stat(g.crop((0, 0, 160, 180))).mean[0]
        right = ImageStat.Stat(g.crop((160, 0, 320, 180))).mean[0]
        return "left" if left <= right else "right"
    except Exception:  # noqa: BLE001
        return "left"


def _font(path: Path, size: int):
    from PIL import ImageFont

    return ImageFont.truetype(str(path), size)


def _fit(draw, text: str, path: Path, max_w: int, start: int, floor: int):
    size = start
    while size > floor and draw.textlength(text, font=_font(path, size)) > max_w:
        size -= 4
    return _font(path, size), draw.textlength(text, font=_font(path, size)) <= max_w


def _wrap_two(draw, text: str, path: Path, max_w: int, start: int, floor: int):
    """One line when it fits at *floor* or above, else the best two lines."""
    font, ok = _fit(draw, text, path, max_w, start, floor)
    words = text.split()
    if ok or len(words) < 2:
        return [text], font
    best = None
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        longest = max(a, b, key=lambda s: draw.textlength(s, font=_font(path, floor)))
        f, fits = _fit(draw, longest, path, max_w, start, floor)
        score = (fits, f.size)
        if best is None or score > best[0]:
            best = (score, [a, b], f)
    return best[1], best[2]


def render(base_image: Path, out: Path, *, subject: str, payoff: str,
           show_name: str, color: str = _FALLBACK_COLOR,
           side: Optional[str] = None) -> Path:
    """Draw the v2 thumbnail over *base_image* at 1280x720. Raises on failure."""
    from PIL import Image, ImageDraw, ImageEnhance

    with Image.open(base_image) as src:
        img = _fill(src.convert("RGB"))
    img = ImageEnhance.Contrast(img).enhance(1.10)
    img = ImageEnhance.Color(img).enhance(1.12)
    side = side if side in ("left", "right") else text_side(img)

    # Horizontal shade on the text side: dark under the words, clear by 70%.
    shade = Image.new("RGBA", (W, 1))
    for x in range(W):
        t = x / W if side == "left" else 1 - x / W
        shade.putpixel((x, 0), (6, 8, 16, int(225 * max(0.0, 1 - t / 0.70) ** 1.4)))
    img = Image.alpha_composite(img.convert("RGBA"), shade.resize((W, H)))
    d = ImageDraw.Draw(img)
    c = _rgb(color)

    bx = 0 if side == "left" else W - _EDGE
    d.rectangle([bx, 0, bx + _EDGE, H], fill=c + (255,))

    max_w = int(W * _TEXT_FRAC)
    x0 = _MARGIN if side == "left" else W - _MARGIN - max_w

    # Show chip.
    chip = " ".join(str(show_name or "").upper().split())
    if chip:
        cf, _ = _fit(d, chip, FONT_CHIP, max_w - 36, 30, 18)
        tw = d.textlength(chip, font=cf)
        cx = x0 if side == "left" else W - _MARGIN - tw - 36
        d.rounded_rectangle([cx, 46, cx + tw + 36, 98], radius=10,
                            fill=(255, 255, 255, 235))
        cb = d.textbbox((0, 0), chip, font=cf)
        d.text((cx + 18, 72 - (cb[1] + cb[3]) / 2), chip, font=cf, fill=c)

    subj = subject.strip()
    pay = payoff.strip()
    f1, _ = _fit(d, subj, FONT_HEADLINE, max_w, 150, 64) if subj else (None, True)
    pay_lines, f2 = (_wrap_two(d, pay, FONT_HEADLINE, max_w, 92, 52)
                     if pay else ([], None))

    gap_box = 46
    line_gap = 14
    h1 = 0
    b1 = (0, 0, 0, 0)
    if subj:
        b1 = d.textbbox((0, 0), subj, font=f1)
        h1 = b1[3] - b1[1]
    pay_boxes = [d.textbbox((0, 0), ln, font=f2) for ln in pay_lines]
    h2 = sum(b[3] - b[1] for b in pay_boxes) + line_gap * max(0, len(pay_boxes) - 1)
    y = H - 70 - h2 - (gap_box if pay_lines else 0) - h1

    if subj:
        w1 = b1[2] - b1[0]
        xa = x0 if side == "left" else W - _MARGIN - w1
        d.rectangle([xa - 20, y - 18, xa + w1 + 20, y + h1 + 22], fill=c + (255,))
        d.text((xa - b1[0], y - b1[1]), subj, font=f1, fill=label_text_color(c))
        y += h1 + gap_box
    for ln, b in zip(pay_lines, pay_boxes):
        w2 = b[2] - b[0]
        xb = x0 if side == "left" else W - _MARGIN - w2
        d.text((xb - b[0], y - b[1]), ln, font=f2, fill=(255, 255, 255),
               stroke_width=6, stroke_fill=(0, 0, 0))
        y += (b[3] - b[1]) + line_gap

    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out, "JPEG", quality=92)
    return out
