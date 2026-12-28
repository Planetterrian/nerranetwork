#!/usr/bin/env python3
"""Find and check photographs for the videos' real-photo library (Dec 28 2026).

``data/real_photos.json`` (read by ``engine.real_photos``) holds only
photographs somebody has LOOKED at: what they show, whose they are, that
nobody in them can be recognised, and that the crop holds the subject. This is
the tool for looking. It runs from Actions ("Find real photos"), where NASA's
library and Wikimedia Commons can be reached, and prints numbered contact
sheets into the job log, which ``scripts/rehearse_video.py --sheets-from``
turns back into pictures.

Three uses::

    # what there is for the subjects in data/real_photo_wants.json
    python scripts/find_real_photos.py
    # the library as the videos will crop it, both ways up
    python scripts/find_real_photos.py --check
    # keep every crop that is not kept yet with the network's own files
    python scripts/find_real_photos.py --store

A candidate is dropped before anyone looks at it when its own text says it is
not a photograph (an artist's concept, a chart), belongs to somebody else, or
is about people. Only the public domain, CC0 and CC BY are let through: a
share-alike or non-commercial picture has no place in a video that carries
sponsors. Looking needs no secret and commits nothing; storing needs the R2
keys and writes under ``photos/`` only.
"""

from __future__ import annotations

import argparse
import html
import io
import json
import logging
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                    format="%(levelname)s %(message)s")
logger = logging.getLogger("find_real_photos")

WANTS = _ROOT / "data" / "real_photo_wants.json"
NASA_API = "https://images-api.nasa.gov/search"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
#: The widths Commons keeps copies in. It asks a tool to take one of these and
#: not the original, and turns away (429) one that goes for the originals.
COMMONS_WIDTHS = (3840, 1920, 1280, 960)
HEADERS = {"User-Agent": "photo-library-finder/1.0 (python-requests)"}
TIMEOUT_S = 40

#: A contact sheet: columns, and the side of one square tile.
SHEET_COLUMNS = 6
SHEET_TILE = 240
DEFAULT_LIMIT = 18

#: The text of a picture that is not a photograph of the thing itself.
_NOT_A_PHOTO_RE = re.compile(
    r"\bartist'?s?'? (?:concept|rendering|impression|illustration|rendition|view|depiction)"
    r"|\billustrat|\bconcept art\b|\binfographic|\bdiagram|\bchart\b|\bgraph(?:ic)?s?\b"
    r"|\banimation\b|\bposter\b|\blogo\b|\binsignia\b|\bmission patch\b|\bpatch\b"
    r"|\brender(?:ing|ed)?\b|\bsimulat|\bannotat|\blabel(?:l)?ed\b|\bmap of\b|\bspectr(?:um|a)\b"
    r"|\bcollage\b|\bscreenshot\b|\bdrawing\b|\bpainting\b|\bmock-?up\b|\bscale model\b", re.I)
#: The text of a picture that is about people.
_PEOPLE_RE = re.compile(
    r"\bastronauts?\b|\bcosmonauts?\b|\bcrew ?members?\b|\bcommander\b|\bpilot\b"
    r"|\bengineers?\b|\btechnicians?\b|\bworkers?\b|\badministrator\b|\bdirector\b"
    r"|\bbriefing\b|\bnews conference\b|\bpress conference\b|\bportrait\b|\bposes?\b"
    r"|\bspeaks?\b|\bguests?\b|\bstudents?\b|\bfamil(?:y|ies)\b|\bemployees?\b"
    r"|\bceremony\b|\bpanel\b|\bwalkout\b|\bsuit(?:ed)? up\b|\bvisitors?\b|\bpresident\b"
    r"|\bmanagers?\b|\bscientists?\b|\bhosts?\b|\breporters?\b|\bmembers of\b", re.I)
#: Somebody other than NASA took it, or it may not be reused.
_THIRD_PARTY_RE = re.compile(
    r"copyright|©|\bgetty\b|\ball rights reserved\b|\bused with permission\b"
    r"|(?:credit|courtesy)[^.\n]{0,20}(?:SpaceX|Boeing|Blue Origin|Rocket Labs?|ULA|"
    r"United Launch Alliance|Lockheed|Northrop|Axiom|Sierra|Firefly|Intuitive|JAXA|"
    r"Roscosmos|CNES|Arianespace)", re.I)
#: A photograph NASA's library only passes on: whose it is stays the company's.
_COMPANY_RE = re.compile(
    r"^\W*(?:SpaceX|Boeing|Blue Origin|Rocket Labs?|ULA|United Launch Alliance|Lockheed.*"
    r"|Northrop.*|Axiom.*|Sierra Space|Firefly.*|Intuitive Machines|Astrobotic|ISRO|JAXA"
    r"|Roscosmos|CNES|Arianespace)\W*$", re.I)
_LICENCES = {
    "public domain": "public domain", "pd": "public domain", "cc0": "CC0",
    "cc by 2.0": "CC BY 2.0", "cc by 2.5": "CC BY 2.5",
    "cc by 3.0": "CC BY 3.0", "cc by 4.0": "CC BY 4.0",
}


def _plain(value) -> str:
    """Text of a field that may hold HTML."""
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    return " ".join(html.unescape(text).split())


def licence_name(raw: str) -> str:
    """The licence as the library writes it, or ``""`` when it is not one the
    videos may use (share-alike, non-commercial, no derivatives, unknown)."""
    return _LICENCES.get(" ".join(str(raw or "").lower().split()), "")


def reject_reason(row: dict, *, people_ok: bool = False) -> str:
    """Why this candidate is not worth looking at, or ``""``."""
    text = " ".join(str(row.get(k) or "") for k in ("title", "description", "keywords"))
    if not row.get("licence"):
        return "licence"
    if _THIRD_PARTY_RE.search(f"{text} {row.get('credit') or ''}"):
        return "third party"
    if row.get("source") == "nasa" and _COMPANY_RE.search(str(row.get("credit") or "")):
        return "a company's"
    if _NOT_A_PHOTO_RE.search(text):
        return "not a photograph"
    if not people_ok and _PEOPLE_RE.search(f"{row.get('title') or ''} "
                                           f"{str(row.get('description') or '')[:400]}"):
        return "people"
    width, height = int(row.get("w") or 0), int(row.get("h") or 0)
    if width and height and max(width, height) < 1600:
        return "small"
    return ""


def _get(url: str, params: Optional[dict] = None):
    """One GET with two patient retries (Commons answers 429 to a burst)."""
    import requests

    for attempt in range(3):
        resp = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT_S)
        if resp.status_code not in (429, 500, 502, 503) or attempt == 2:
            resp.raise_for_status()
            return resp
        time.sleep(4 * (attempt + 1))
    raise RuntimeError("unreachable")


def nasa_rows(items: List[dict]) -> List[dict]:
    """The API's items as candidates (pure)."""
    rows = []
    for item in items or []:
        data = (item.get("data") or [{}])[0]
        nasa_id = str(data.get("nasa_id") or "")
        links = [x for x in item.get("links") or [] if x.get("render", "image") == "image"]
        sizes: Dict[str, dict] = {}
        for link in links:
            m = re.search(r"~(orig|large|medium|small|thumb)\.(jpe?g|png|tiff?)$",
                          str(link.get("href") or ""), re.I)
            if m:
                sizes[m.group(1).lower()] = link
        if not nasa_id or not links:
            continue
        thumb = (sizes.get("small") or sizes.get("medium") or sizes.get("thumb")
                 or links[0])["href"]
        full = sizes.get("orig") or sizes.get("large") or {}
        if str(full.get("href") or "").lower().endswith(("tif", "tiff")):
            full = sizes.get("large") or full
        credit = _plain(data.get("secondary_creator") or data.get("photographer") or "")
        rows.append({
            "id": nasa_id, "source": "nasa", "title": _plain(data.get("title")),
            "description": _plain(data.get("description"))[:900],
            "keywords": ", ".join(str(k) for k in data.get("keywords") or [])[:200],
            "credit": credit or f"NASA/{_plain(data.get('center'))}".rstrip("/"),
            "licence": "public domain", "date": str(data.get("date_created") or "")[:10],
            "page": f"https://images.nasa.gov/details/{nasa_id}",
            "url": str(full.get("href") or ""), "thumb": str(thumb),
            "w": int(full.get("width") or 0), "h": int(full.get("height") or 0),
        })
    return rows


def commons_copy(thumb: str, width: int) -> str:
    """The largest of Commons' own copies of a file *width* pixels wide, from
    the address of its small one, or ``""`` when it has none that is any use."""
    size = next((w for w in COMMONS_WIDTHS if w < width), 0)
    small = str(thumb or "").split("?")[0]
    return re.sub(r"/\d+px-", f"/{size}px-", small) if size and "/thumb/" in small else ""


def commons_rows(pages: dict) -> List[dict]:
    """The API's file pages as candidates, in search order (pure)."""
    rows = []
    for page in sorted((pages or {}).values(), key=lambda p: p.get("index", 0)):
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}

        def field(name: str) -> str:
            return _plain((meta.get(name) or {}).get("value"))

        if not str(info.get("mime") or "").startswith(("image/jpeg", "image/png")):
            continue
        rows.append({
            "id": str(page.get("title") or ""), "source": "commons",
            "title": field("ObjectName") or str(page.get("title") or ""),
            "description": field("ImageDescription")[:900], "keywords": "",
            "credit": field("Artist")[:120],
            "licence": licence_name(field("LicenseShortName")),
            "date": field("DateTimeOriginal")[:10],
            "page": str(info.get("descriptionurl") or ""),
            "url": (commons_copy(info.get("thumburl"), int(info.get("width") or 0))
                    or str(info.get("url") or "")),
            "thumb": str(info.get("thumburl") or ""),
            "w": int(info.get("width") or 0), "h": int(info.get("height") or 0),
        })
    return rows


def search(source: str, query: str, limit: int) -> List[dict]:
    if source == "nasa":
        data = _get(NASA_API, {"q": query, "media_type": "image",
                               "page_size": max(30, limit * 3)}).json()
        return nasa_rows((data.get("collection") or {}).get("items") or [])
    data = _get(COMMONS_API, {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": f"{query} filetype:bitmap", "gsrnamespace": 6,
        "gsrlimit": min(50, max(20, limit * 2)), "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 500,
    }).json()
    return commons_rows((data.get("query") or {}).get("pages") or {})


def candidates(want: dict) -> List[dict]:
    """One subject's candidates: every query's first fits, taken by turns, so
    one query never fills the sheet."""
    limit = int(want.get("limit") or DEFAULT_LIMIT)
    keep = re.compile(want["keep"], re.I) if want.get("keep") else None
    lists, dropped = [], {}
    for source in ("nasa", "commons"):
        for query in want.get(source) or []:
            try:
                rows = search(source, query, limit)
            except Exception as exc:  # noqa: BLE001 - one query is not the sheet
                logger.warning("%s %r: %s", source, query, str(exc)[:160])
                continue
            good = []
            for row in rows:
                why = reject_reason(row, people_ok=bool(want.get("people_ok")))
                if not why and keep and not keep.search(f"{row['title']} {row['description']}"):
                    why = "off subject"
                if why:
                    dropped[why] = dropped.get(why, 0) + 1
                else:
                    good.append(row)
            lists.append(good)
            time.sleep(0.4)
    out, seen = [], set()
    for i in range(max((len(x) for x in lists), default=0)):
        for rows in lists:
            if i < len(rows) and rows[i]["id"] not in seen and len(out) < limit:
                seen.add(rows[i]["id"])
                out.append(rows[i])
    logger.info("  %d candidates; dropped %s", len(out), dropped or "none")
    return out


def draw_sheet(tiles: List[Optional[object]], captions: List[str], out: Path, *,
               columns: int = SHEET_COLUMNS,
               tile: Tuple[int, int] = (SHEET_TILE, SHEET_TILE)) -> bool:
    """Captioned tiles on one JPEG. A tile that never arrived stays black."""
    from PIL import Image, ImageDraw, ImageFont

    if not tiles:
        return False
    try:
        font = ImageFont.load_default(15)
    except TypeError:  # an older Pillow has one size
        font = ImageFont.load_default()
    wide, high = tile
    rows = (len(tiles) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * wide, rows * high))
    draw = ImageDraw.Draw(sheet)
    for i, (image, caption) in enumerate(zip(tiles, captions)):
        x, y = (i % columns) * wide, (i // columns) * high
        if image is not None:
            image.thumbnail((wide - 4, high - 4))
            sheet.paste(image, (x + (wide - image.width) // 2, y + (high - image.height) // 2))
        width = draw.textlength(caption, font=font)
        draw.rectangle((x, y, x + width + 8, y + 19), fill=(0, 0, 0))
        draw.text((x + 4, y + 2), caption, fill=(255, 230, 90), font=font)
    sheet.save(out, quality=72)
    return True


def _tile(row: dict):
    from PIL import Image

    try:
        return Image.open(io.BytesIO(_get(row["thumb"]).content)).convert("RGB")
    except Exception as exc:  # noqa: BLE001 - the tile stays black
        logger.warning("  no thumbnail for %s (%s)", row["id"], str(exc)[:100])
        return None


def find(wants: Dict[str, dict], only: List[str], out_dir: Path) -> int:
    from scripts.rehearse_video import print_sheet

    found = 0
    for subject, want in wants.items():
        if only and subject not in only:
            continue
        logger.info("== %s", subject)
        rows = candidates(want)
        with ThreadPoolExecutor(max_workers=6) as pool:
            tiles = list(pool.map(_tile, rows))
        for i, row in enumerate(rows):
            print("CAND " + json.dumps({"subject": subject, "n": i, **row}, ensure_ascii=False))
        sheet = out_dir / f"find_{subject}.jpg"
        if draw_sheet(tiles, [f"{i}  {r['w']}x{r['h']}" for i, r in enumerate(rows)], sheet):
            print_sheet(sheet)
        found += len(rows)
    logger.info("%d candidates in all", found)
    return 0 if found or not wants else 1


def _chosen(only: List[str], part: str = "1/1") -> Dict[int, object]:
    """``{place in the library: photo}``, for this part of the work: ``2/4`` is
    the second quarter (the workflow runs the quarters side by side)."""
    from engine import real_photos

    chosen = [(i, p) for i, p in enumerate(real_photos.library().photos)
              if not only or p.id in only or set(only) & set(p.subjects)]
    n, of = (int(x) for x in part.split("/"))
    return dict(chosen[len(chosen) * (n - 1) // of:len(chosen) * n // of])


def _aspects(photo) -> List[str]:
    return [a for a, on in (("16:9", photo.wide), ("9:16", photo.upright)) if on]


def _each(photos, work):
    """``work(photo)`` for each, in order, as they are done: NASA's server takes
    a few at a time, Commons one after the other, and patiently."""
    from PIL import Image

    from engine import real_photos

    Image.MAX_IMAGE_PIXELS = None  # these have been looked at; some are 16,000 px wide
    real_photos.RETRY_WAITS_S = (8, 20, 45)
    commons = [p for p in photos if "wikimedia" in p.url]
    others = [p for p in photos if "wikimedia" not in p.url]
    with ThreadPoolExecutor(max_workers=6) as many, ThreadPoolExecutor(max_workers=1) as one:
        jobs = {p.id: many.submit(work, p) for p in others}
        jobs.update({p.id: one.submit(work, p) for p in commons})
        for photo in photos:
            yield jobs[photo.id].result()


def check(only: List[str], out_dir: Path, part: str = "1/1") -> int:
    """Every library photo as a video would crop it: wide, and beside it upright."""
    from PIL import Image

    from engine import real_photos
    from scripts.rehearse_video import print_sheet

    chosen = _chosen(only, part)
    photos = list(chosen.values())
    high = 200

    def pair(photo):
        """The two crops side by side, and their sizes."""
        cell = Image.new("RGB", (476, high), (70, 0, 0))
        sizes, x = [], 0
        for aspect, width in (("16:9", 356), ("9:16", 113)):
            path = (real_photos.prepare(photo, aspect, out_dir, stored=False,
                                        max_bytes=real_photos.STORE_MAX_BYTES)
                    if aspect in _aspects(photo) else None)
            if path is not None:
                with Image.open(path) as im:
                    sizes.append(f"{im.width}x{im.height}")
                    cell.paste(im.convert("RGB").resize((width, high)), (x, 0))
                path.unlink()
            else:
                sizes.append("failed" if aspect in _aspects(photo) else "-")
            x += width + 7
        for left in out_dir.glob(f"real_{real_photos.source_name(photo)}"):
            left.unlink()
        return cell, sizes

    # Each sheet is printed when its photographs are done: a job that runs out
    # of time has still shown most of them.
    per_sheet, cells, failed = 24, [], 0
    for (i, photo), (cell, sizes) in zip(chosen.items(), _each(photos, pair)):
        failed += "failed" in sizes
        print(f"PHOTO {i} {photo.id} | {' '.join(sizes)} | {photo.shows} | {photo.credit_line}",
              flush=True)
        cells.append((cell, f"{i} {' '.join(photo.subjects)}"))
        if len(cells) == per_sheet or photo is photos[-1]:
            sheet = out_dir / f"check_to_{i:03d}.jpg"
            if draw_sheet([c for c, _t in cells], [t for _c, t in cells], sheet,
                          columns=4, tile=(480, high + 4)):
                print_sheet(sheet)
            cells = []
    logger.info("%d photos, %d could not be prepared", len(photos), failed)
    return 1 if failed else 0


def store(only: List[str], out_dir: Path, part: str = "1/1") -> int:
    """Keep each crop with the network's own files, unless it is there."""
    import os

    import requests

    from engine import real_photos
    from engine.short_preview import R2_BUCKET, R2_PUBLIC_BASE
    from engine.storage import upload_to_r2

    keys = [os.getenv(n, "").strip() for n in
            ("R2_ENDPOINT_URL", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")]
    if not all(keys):
        logger.error("The R2 keys are not set: nothing stored")
        return 1

    def keep(photo):
        """``(kept, already there, failed)`` of its crops."""
        kept = there = failed = 0
        for aspect in _aspects(photo):
            name = real_photos.crop_name(photo, aspect)
            if requests.head(f"{real_photos.STORE}/{name}", timeout=TIMEOUT_S).ok:
                there += 1
                continue
            path = real_photos.prepare(photo, aspect, out_dir, stored=False,
                                       max_bytes=real_photos.STORE_MAX_BYTES)
            if path is None:
                failed += 1
                continue
            upload_to_r2(path, f"{real_photos.R2_PREFIX}/{name}", bucket=R2_BUCKET,
                         endpoint_url=keys[0], access_key=keys[1], secret_key=keys[2],
                         public_base_url=R2_PUBLIC_BASE, content_type="image/jpeg")
            path.unlink()
            kept += 1
        for left in out_dir.glob(f"real_{real_photos.source_name(photo)}"):
            left.unlink()
        return kept, there, failed

    photos = list(_chosen(only, part).values())
    totals = [sum(col) for col in zip(*_each(photos, keep))] or [0, 0, 0]
    logger.info("%d crops stored, %d already there, %d failed", *totals)
    return 1 if totals[2] else 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--wants", default=str(WANTS))
    parser.add_argument("--only", default="", help="subjects (or photo ids), comma-separated")
    parser.add_argument("--check", action="store_true", help="look at the library itself")
    parser.add_argument("--store", action="store_true", help="keep the library's crops on R2")
    parser.add_argument("--part", default="1/1", help="2/4 = the second quarter of the library")
    parser.add_argument("--out", default="real_photo_sheets")
    args = parser.parse_args(argv)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    only = [s.strip() for s in args.only.split(",") if s.strip()]
    if args.check:
        return check(only, out_dir, args.part)
    if args.store:
        return store(only, out_dir, args.part)
    wants = json.loads(Path(args.wants).read_text(encoding="utf-8"))
    return find(wants, only, out_dir)


if __name__ == "__main__":
    raise SystemExit(main())
