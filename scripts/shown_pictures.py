#!/usr/bin/env python3
"""What a published video showed, picture by picture, beside the words. Free.

    python scripts/shown_pictures.py                      # the newest of every show
    python scripts/shown_pictures.py mag7 ai_chips:99 --out /tmp/sheets

The video job writes down which gallery picture stood at every cut of a long
video (``digests/<show>/long_pictures.json``) and which older ones the hook Short
showed (``short_pictures.json``). This prints each older picture beside the words
that were said over it, and with ``--out`` draws the whole video as one sheet. It
reads what is committed and the gallery's public previews: no key, no model,
nothing bought.

It is the look by eye that ``long-form-library-body-2026-12-29`` and
``shorts-library-pictures-2026-12-30`` are read by (docs/experiments.yaml).
"""

from __future__ import annotations

import argparse
import logging
import sys
import tempfile
import textwrap
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import dub_long, short_library, story_body  # noqa: E402
from engine.http_download import download_to  # noqa: E402

COLUMNS, WIDTH, HEIGHT, CAPTION = 7, 250, 141, 76


@dataclass(frozen=True)
class Look:
    """One picture on screen, and what is said while it is up."""
    image_id: str
    said: str
    at: float = 0.0
    seconds: float = 0.0
    framing: str = ""


def long_looks(config, row: Mapping, root: Path = ROOT) -> List[Look]:
    """Every cut of the long video that *row* wrote down."""
    from engine.visual_reuse import _shift_words, load_transcript_words

    folder = Path(root) / config.episode.output_dir
    found = sorted(folder.glob(f"*Ep{int(row['episode']):03d}_*_transcript.json"))
    words = _shift_words(load_transcript_words(found[-1]) if found else [],
                         float(getattr(config.audio, "voice_intro_delay", 0) or 0))
    total = float(row.get("seconds") or 0)
    cuts = row.get("cuts") or []
    ends = [cut[0] * total for cut in cuts[1:]] + [total]
    return [Look(str(key), story_body._words_between(words, share * total, end),
                 share * total, end - share * total, how[0] if how else "")
            for (share, key, *how), end in zip(cuts, ends)]


def short_looks(row: Mapping) -> List[Look]:
    """The older pictures that *row*'s hook Short showed."""
    said = row.get("said") or {}
    return [Look(str(key), str(said.get(beat) or "")) for beat, key in (row.get("older") or {}).items()]


def _is_older(entry: Mapping, slug: str, date: str) -> bool:
    return bool(entry) and (entry.get("show_slug") != slug or entry.get("episode_date") != date)


def _drawn_for(entry: Mapping) -> str:
    return f"{entry.get('show_slug') or 'not in the gallery'} {str(entry.get('episode_date') or '')[5:]}".strip()


def in_words(slug: str, row: Mapping, looks: Sequence[Look], gallery: Mapping[str, Mapping],
             name: str) -> List[str]:
    """One line on the video, then one for every older picture in it."""
    date = str(row.get("date") or "")
    pictures = {look.image_id for look in looks}
    older = {i for i in pictures if _is_older(gallery.get(i, {}), slug, date)}
    seen: set = set()
    again = 0
    for look in looks:
        again += (look.image_id, look.framing) in seen
        seen.add((look.image_id, look.framing))
    lines = [f"{slug} ep{row['episode']} {date}, {name}: {len(looks)} cuts, {len(pictures)} pictures, "
             f"{len(older)} of them older, {again} of the cuts repeat a look"]
    told: set = set()
    for look in looks:
        if look.image_id in older and look.image_id not in told:
            told.add(look.image_id)
            entry = gallery[look.image_id]
            lines.append(f"  {look.at:4.0f}s ({_drawn_for(entry)}) {str(entry.get('prompt') or '')[:110]}"
                         f"  <-  {look.said[:110]}")
    return lines


def draw(looks: Sequence[Look], gallery: Mapping[str, Mapping], slug: str, date: str,
         title: str, out: Path, folder: Path) -> Path:
    """The looks as one sheet: today's pictures in green, older ones in blue."""
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.load_default(11)
    cell = HEIGHT + CAPTION
    rows = max(1, -(-len(looks) // COLUMNS))
    sheet = Image.new("RGB", (COLUMNS * (WIDTH + 6), rows * cell + 20), "white")
    pen = ImageDraw.Draw(sheet)
    pen.text((4, 3), title, fill="black", font=font)
    with ThreadPoolExecutor(8) as pool:
        ids = {look.image_id for look in looks}
        previews = dict(zip(ids, pool.map(lambda i: _preview(gallery.get(i, {}), folder), ids)))
    for n, look in enumerate(looks):
        x, y = (n % COLUMNS) * (WIDTH + 6), 20 + (n // COLUMNS) * cell
        entry = gallery.get(look.image_id, {})
        preview = previews[look.image_id]
        if preview is None:         # a real photograph, or a preview that is gone
            pen.rectangle((x, y, x + WIDTH, y + HEIGHT), outline="gray")
            pen.text((x + 4, y + 4), look.image_id[:40], fill="gray", font=font)
        else:
            with Image.open(story_body.framed(preview, look.framing)) as im:
                im = im.convert("RGB")
                im.thumbnail((WIDTH, HEIGHT))
                sheet.paste(im, (x + (WIDTH - im.width) // 2, y))
        older = _is_older(entry, slug, date)
        pen.text((x, y + HEIGHT + 1),
                 f"{look.at:.0f}s +{look.seconds:.0f}s {look.framing} {_drawn_for(entry)}",
                 fill="blue" if older else "green", font=font)
        pen.multiline_text((x, y + HEIGHT + 15), "\n".join(textwrap.wrap(look.said, 42)[:4]),
                           fill="black", font=font, spacing=2)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=85)
    return out


def _preview(entry: Mapping, folder: Path) -> Optional[Path]:
    """The gallery's public preview of a picture; None when there is none."""
    url = str(entry.get("thumbnail_url") or "")
    path = folder / url.rsplit("/", 1)[-1]
    try:
        if url and not path.exists():
            download_to(url, path, attempts=2)
        return path if url else None
    except Exception as exc:  # noqa: BLE001 — the sheet says which one is missing
        logging.warning("no preview of %s: %s", entry.get("image_id"), exc)
        return None


def _config(slug: str):
    from engine.config import load_config

    return load_config(ROOT / "shows" / f"{slug}.yaml")


def _records(config, root: Path) -> List[Tuple[str, Path]]:
    return [("long video", dub_long.record_path(config, root)),
            ("Short", short_library.record_path(config, root))]


def shows_with_a_record(root: Path = ROOT) -> List[str]:
    """Every show that wrote one down (Tesla's folder is not called after its slug)."""
    slugs = sorted(p.stem for p in (ROOT / "shows").glob("*.yaml")
                   if not p.stem.startswith("_") and p.stem != "network_meta")
    return [s for s in slugs if any(path.exists() for _, path in _records(_config(s), root))]


def look_at(spec: str, gallery: Mapping[str, Mapping], out: Optional[Path], folder: Path,
            root: Path = ROOT) -> List[str]:
    """The lines on one ``show[:episode]``, its sheets drawn into *out*."""
    slug, _, episode = spec.partition(":")
    config = _config(slug)
    lines: List[str] = []
    for name, path in _records(config, root):
        row = (dub_long.row_of(path, int(episode)) if episode
               else next(iter(dub_long.rows_before(path, sys.maxsize, 1)), None))
        if not row:
            continue
        looks = long_looks(config, row, root) if name == "long video" else short_looks(row)
        said = in_words(slug, row, looks, gallery, name)
        lines += said
        if out and looks:
            file = out / f"{slug}_ep{row['episode']}_{name.split()[0].lower()}.jpg"
            lines.append(f"  {draw(looks, gallery, slug, str(row.get('date') or ''), said[0], file, folder)}")
    return lines or [f"{spec}: nothing written down"]


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("shows", nargs="*", help="show or show:episode (default: every show, newest)")
    parser.add_argument("--out", type=Path, help="draw the sheets into this folder")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    from engine.gallery_library import load_manifest

    gallery: Dict[str, Mapping] = {str(e.get("image_id")): e for e in load_manifest().get("images") or []}
    with tempfile.TemporaryDirectory() as folder:
        for spec in args.shows or shows_with_a_record():
            print("\n".join(look_at(spec, gallery, args.out, Path(folder))), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
