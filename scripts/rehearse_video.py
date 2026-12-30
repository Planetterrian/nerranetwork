#!/usr/bin/env python3
"""Rehearse the video job on an episode that is already published.

Renders exactly what the video job renders (render-video.yml → run_show.py
--video-phase): the Grok Imagine scenes, the long-form, the Shorts, the
thumbnails, the X clip — and publishes NOTHING. Every publishing credential
but R2's is removed from the environment before anything is imported
(YouTube, X, the X queue, Buttondown, the webhook); R2 stays because the
render READS from it (the gallery library's scenes and b-roll), and every S3
call that is not a read is refused at botocore's single API entry point.
Every YouTube write is replaced by a fake that saves the finished file. No feed, blog, X post, commit or
homepage refresh. What it leaves is a folder of MP4s and thumbnails plus a
timing and outcome report, which render-video.yml attaches to the run.

Buys no pictures unless told to. By default it shows the episode's own, read
back from the gallery (:class:`StoredPictures`), so it costs the text calls
alone, under ten cents. ``--pictures new`` buys a new set and real clips, as
the video job does, for a change to the pictures themselves: about $1, more
with dubs. The report says what was spent.

``--dubs ru,fr`` rehearses the dub channels' videos after the English one, cut
from the pictures and clips it just made (:class:`LocalShelf`), as the
multilingual sweep would an hour later.

Every kept video also leaves a contact sheet: evenly spaced frames in one
small JPEG, printed into the job's log as text, because a run's artifact is
not readable from everywhere its log is. ``--sheets-from`` turns a saved log
back into pictures.

    python scripts/rehearse_video.py spacex --date 2026-10-18 --out rehearsal/
    python scripts/rehearse_video.py spacex --date 2026-12-27 --dubs ru,fr
    python scripts/rehearse_video.py spacex --date 2026-12-27 --pictures new
    python scripts/rehearse_video.py --sheets-from job.log --out sheets/
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

#: Environment the rehearsal must never see: anything that could publish.
#: GROK_API_KEY (images, scene briefs, titles), PEXELS_API_KEY and the R2
#: credentials (read-only — see block_s3_writes) stay.
DROP_PREFIXES = ("X_", "NERRANETWORK_X_", "PLANETTERRIAN_X_", "YOUTUBE_",
                 "BUTTONDOWN", "PERSONAL_", "INSTAGRAM_", "IG_", "TIKTOK_",
                 "VOICES_SUPABASE", "SHORT_PREVIEW_R2")
DROP_EXACT = ("NOTIFICATION_WEBHOOK_URL", "NERRA_AUDIO_FIRST_PUSH", "NERRA_VIDEO_JOB",
              "GITHUB_TOKEN", "GH_TOKEN")


def scrub_environment(environ=os.environ) -> list:
    dropped = [k for k in list(environ)
               if k.startswith(DROP_PREFIXES) or k in DROP_EXACT]
    for k in dropped:
        environ.pop(k, None)
    return sorted(dropped)


#: The only S3 operations a rehearsal may make.
S3_READ_OPERATIONS = frozenset({"GetObject", "HeadObject", "ListObjects", "ListObjectsV2",
                                "HeadBucket", "GetBucketLocation"})


def block_s3_writes() -> list:
    """Refuse every S3 operation but a read, at botocore's one API entry
    point (upload_file, put_object and multipart uploads all pass through
    it). Returns the list the refused operation names are appended to."""
    import botocore.client
    from botocore.exceptions import ClientError

    blocked: list = []
    original = botocore.client.BaseClient._make_api_call

    def guarded(self, operation_name, api_params):
        if operation_name not in S3_READ_OPERATIONS:
            blocked.append(operation_name)
            raise ClientError({"Error": {"Code": "RehearsalReadOnly",
                                         "Message": "rehearsal: writes are refused"}},
                              operation_name)
        return original(self, operation_name, api_params)

    botocore.client.BaseClient._make_api_call = guarded
    return blocked


def refuse_r2_uploads() -> list:
    """Make engine.storage.upload_to_r2 — the one R2 upload helper — refuse
    at once (returns "", the helper's own failure value). Behind the botocore
    guard; without this every refused upload spent ~8 s in the helper's
    retries, which inflated a rehearsal's video-stage time by 5-7 minutes
    (Oct 18 2026 rehearsal: 39-54 refused uploads per flagship). Install it
    before anything imports the helper by name."""
    import engine.storage as storage

    refused: list = []

    def refuse(local_path, remote_key, **_kw):
        refused.append(str(remote_key))
        return ""

    storage.upload_to_r2 = refuse
    return refused


ROOT = Path(__file__).resolve().parent.parent


def published_handoff(config, digests_dir: Path, day: dt.date) -> dict:
    """The handoff the audio job would have written, rebuilt from what it
    committed: the digest for *day* and its summaries record."""
    stamp = f"{day:%Y%m%d}"
    pat = re.compile(rf"^{re.escape(config.episode.prefix)}_Ep(\d+)_{stamp}\.md$")
    matches = [(int(m.group(1)), p) for p in digests_dir.glob(f"*_{stamp}.md")
               if (m := pat.match(p.name))]
    if not matches:
        raise SystemExit(f"No {config.slug} digest dated {day} in {digests_dir}")
    episode_num, digest_md = max(matches)
    from engine.summaries_io import load_summaries
    _wrapper, records = load_summaries(ROOT / config.publishing.summaries_json)
    record = next((r for r in records
                   if str(r.get("episode_num")) == str(episode_num)), None)
    audio_url = str((record or {}).get("audio_url") or "")
    if not audio_url:
        raise SystemExit(f"No published audio URL for {config.slug} Ep{episode_num}")
    return {"episode_num": episode_num, "digest_md": digest_md.name,
            "mp3": audio_url.rsplit("/", 1)[-1], "audio_url": audio_url,
            "date": day.isoformat()}


class FakeYouTube:
    """Stands in for every engine.youtube write; keeps what would have gone up."""

    def __init__(self, out_dir: Path):
        self.out = out_dir
        self.uploads: list = []
        #: Whose videos are being kept: the English channel's, then a dub's.
        self.channel = "en"

    def upload_video(self, video_path, *, title="", thumbnail_path=None,
                     publish_at=None, description="", **_kw):
        from engine.youtube import UploadResult
        n = len(self.uploads) + 1
        src = Path(video_path)
        dst = self.out / f"{n:02d}_{src.name}"
        shutil.copy2(src, dst)
        thumb = ""
        if thumbnail_path and Path(thumbnail_path).exists():
            tdst = self.out / f"{n:02d}_{Path(thumbnail_path).name}"
            shutil.copy2(thumbnail_path, tdst)
            thumb = tdst.name
        self.uploads.append({"file": dst.name, "channel": self.channel, "title": title,
                             "thumbnail": thumb, "description": description,
                             "publish_at": publish_at.isoformat() if publish_at else "",
                             **probe(dst)})
        vid = f"REHEARSAL{n:02d}"
        return UploadResult(video_id=vid, watch_url=f"https://www.youtube.com/watch?v={vid}")

    def install(self, module) -> None:
        module.get_channel_credentials_from_env = lambda *a, **k: object()
        module.upload_video = self.upload_video
        module.add_video_to_playlist = lambda *a, **k: True
        module.update_video_title = lambda *a, **k: True
        module.post_video_comment = lambda *a, **k: "rehearsal-comment"
        module.video_has_comment = lambda *a, **k: False
        module.upload_caption_track = lambda *a, **k: True
        module.upload_caption_track_detailed = lambda *a, **k: (True, "rehearsal")


#: The address of a file a rehearsal kept instead of uploading.
LOCAL_URL = "rehearsal://"


class LocalShelf:
    """The gallery and the shared hook clips, on this machine.

    A dub is cut from what the English video published: its upright pictures,
    read back from the gallery, and its hook clips, read back from R2. A
    rehearsal uploads neither, so this keeps both and answers for them at the
    edges (the upload and the download); everything between is the code that
    runs in production, the manifest it reads included.
    """

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.rows: list = []

    def upload_image(self, image_bytes, metadata, *, gallery_config=None):
        from engine.gallery_uploader import UploadResult, compute_image_id

        image_id = compute_image_id(image_bytes)
        name = (f"{metadata.episode_id}_{metadata.intended_use}"
                f"_{len(self.rows):02d}.jpg")
        (self.folder / name).write_bytes(image_bytes)
        url = f"{LOCAL_URL}{name}"
        self.rows.append({
            "image_id": image_id, "show_slug": metadata.show_slug,
            "episode_id": metadata.episode_id, "intended_use": metadata.intended_use,
            "prompt": metadata.prompt, "original_url": url,
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat()})
        return UploadResult(image_id=image_id, original_url=url,
                            thumbnail_url="", sidecar_url="", original_key=name,
                            thumbnail_key="", sidecar_key="")

    def upload_clip(self, clip, config, episode, beat=0) -> str:
        name = f"clip_ep{int(episode):03d}_b{int(beat)}.mp4"
        shutil.copyfile(clip, self.folder / name)
        return f"{LOCAL_URL}{name}"

    def manifest(self, *_a, **_k) -> Path:
        """The gallery manifest as its builder writes it, newest first: this
        run's pictures where the published episode's stand, and every other
        episode's, because a long video borrows from those."""
        from engine.gallery_library import load_manifest

        mine = {(row["show_slug"], row["episode_id"]) for row in self.rows}
        others = [row for row in load_manifest().get("images") or []
                  if (row.get("show_slug"), row.get("episode_id")) not in mine]
        path = self.folder / "gallery-manifest.json"
        path.write_text(json.dumps({"images": self.rows[::-1] + others}),
                        encoding="utf-8")
        return path

    def install(self) -> None:
        from engine import (gallery_library, gallery_uploader, hook_motion_share,
                            http_download, lang_dub, ru_dub)

        fetch_entry = gallery_library._download_entry
        fetch_file = http_download.download_to

        def download_entry(entry, cache_dir, failures=None):
            url = str(entry.get("original_url") or "")
            if not url.startswith(LOCAL_URL):
                return fetch_entry(entry, cache_dir, failures)
            dest = Path(cache_dir) / url[len(LOCAL_URL):]
            shutil.copyfile(self.folder / dest.name, dest)
            return dest

        def download_to(url, dest, **kw):
            if not str(url).startswith(LOCAL_URL):
                return fetch_file(url, dest, **kw)
            shutil.copyfile(self.folder / str(url)[len(LOCAL_URL):], dest)
            return Path(dest).stat().st_size

        gallery_uploader.upload_image = self.upload_image
        gallery_library._download_entry = download_entry
        hook_motion_share._upload = self.upload_clip
        http_download.download_to = download_to
        ru_dub._fresh_manifest_path = lang_dub._fresh_manifest_path = self.manifest


class StoredPictures:
    """The published episode's own pictures, handed out where a rehearsal would
    buy new ones.

    Pictures and clips were nine tenths of what a rehearsal cost, and most
    rehearsals are about something else: cuts, captions, names, cards, the end
    of a Short. This answers for xAI at the one call each kind goes through;
    everything between is the code that runs in production. The n-th upright
    picture asked for is the episode's n-th upright one, in story order; an
    episode with fewer than the plan wants shows them again. A clip is a slow
    push into the picture it would have animated.
    """

    #: A stand-in clip's frame rate, and how far it has moved in at its end.
    FPS, PUSH = 24, 0.12

    def __init__(self, show_slug: str, episode_num: int, folder: Path):
        from engine.ru_dub import gallery_entries_for_episode

        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.rows = {
            upright: gallery_entries_for_episode(show_slug, episode_num, intended_use=use)
            for upright, use in ((False, "segment_card"), (True, "social"))}
        self.given = {False: 0, True: 0}
        self.clips: list = []
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return sum(len(rows) for rows in self.rows.values())

    def next(self, aspect: str) -> Path:
        """The next picture of that shape, or of the other when it has none."""
        from engine import gallery_library

        wide, tall = (int(n) for n in (aspect or "16:9").split(":"))
        upright = tall > wide
        with self._lock:
            rows = self.rows[upright] or self.rows[not upright]
            row = rows[self.given[upright] % len(rows)]
            self.given[upright] += 1
            picture = gallery_library._download_entry(row, self.folder)
        if picture is None:
            raise RuntimeError(f"stored picture {row.get('image_id')} could not be read")
        return picture

    def image(self, _prompt, *, aspect_ratio=None, **_kw) -> bytes:
        return self.next(aspect_ratio).read_bytes()

    def clip(self, _prompt, *, duration_s, aspect_ratio="16:9", image_url=None, **_kw) -> str:
        from engine.grok_video import image_data_uri

        uri = image_url or image_data_uri(self.next(aspect_ratio), aspect=aspect_ratio)
        with self._lock:
            name = f"clip_{len(self.clips):02d}"
            self.clips.append(name)
        still = self.folder / f"{name}.jpg"
        still.write_bytes(base64.b64decode(uri.split(",", 1)[1]))
        size, frames = probe(still), int(duration_s * self.FPS)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(still), "-vf",
             f"zoompan=z='1+{self.PUSH}*on/{frames}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2'"
             f":d={frames}:s={size['width'] // 2 * 2}x{size['height'] // 2 * 2}:fps={self.FPS}",
             "-frames:v", str(frames), "-pix_fmt", "yuv420p", "-c:v", "libx264",
             "-preset", "veryfast", str(self.folder / f"{name}.mp4")],
            check=True, capture_output=True, timeout=120)
        return name

    def save_clip(self, url, output_path, *_a, **_kw) -> bool:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.folder / f"{url.rsplit('/', 1)[1]}.mp4", output_path)
        return True

    def install(self) -> None:
        from engine import grok_imagine, grok_video

        grok_imagine._request_one_image = self.image
        grok_video._request_one_video = self.clip
        grok_video._check_video_status_once = lambda name, **_kw: {
            "status": "done", "url": f"https://rehearsal.invalid/{name}"}
        grok_video._download_video = self.save_clip
        # Nothing is bought, so nothing is priced: the cost ceilings and the
        # report read these.
        grok_imagine.MODEL_COST_USD = dict.fromkeys(grok_imagine.MODEL_COST_USD, 0.0)
        grok_video.video_cost_per_second = lambda *_a, **_kw: 0.0
        grok_video.IMAGE_INPUT_COST_USD = 0.0


def spent(tracker: dict, counters: dict) -> dict:
    """What the English part of a rehearsal cost at xAI, in dollars."""
    steps = ((tracker.get("services") or {}).get("grok_api") or {}).values()
    text = sum(float(s.get("estimated_cost_usd") or 0.0) for s in steps if isinstance(s, dict))
    pictures = float(counters.get("grok_image_cost_usd") or 0.0)
    clips = sum(float(counters.get(k) or 0.0)
                for k in ("hook_short_motion_cost_usd", "long_form_motion_cost_usd"))
    return {"text": round(text, 3), "pictures": round(pictures, 3), "clips": round(clips, 3),
            "total": round(text + pictures + clips, 2)}


#: A contact sheet's grid and frame width: 18 frames of a Short (one every two
#: seconds), 36 of a long video.
SHEET_SHORT = (6, 3, 216)
SHEET_LONG = (6, 6, 256)
_SHEET_LINE = 4000


def contact_sheet(video: Path, out: Path) -> bool:
    """Evenly spaced frames of *video* in one JPEG at *out*."""
    info = probe(video)
    length = float(info.get("duration_s") or 0.0)
    if length <= 0:
        return False
    upright = int(info.get("height") or 0) > int(info.get("width") or 0)
    columns, rows, width = SHEET_SHORT if upright else SHEET_LONG
    # A long video is sampled from its key frames: no need to decode it all.
    keys_only = [] if upright else ["-skip_frame", "nokey"]
    try:
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", *keys_only, "-i", str(video), "-an", "-vf",
             f"fps={columns * rows}/{length:.3f},scale={width}:-2,tile={columns}x{rows}",
             "-frames:v", "1", "-q:v", "6", str(out)],
            check=True, capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"no contact sheet for {video.name}: {exc}")
        return False
    return out.exists() and out.stat().st_size > 0


def print_sheet(path: Path, stream=None) -> None:
    """Write a picture into the log as text :func:`read_sheets` can undo."""
    data = path.read_bytes()
    text = base64.b64encode(data).decode("ascii")
    stream = stream or sys.stdout
    print(f"SHEET {path.name} {len(data)} {hashlib.sha256(data).hexdigest()}", file=stream)
    for i in range(0, len(text), _SHEET_LINE):
        print(text[i:i + _SHEET_LINE], file=stream)
    print("SHEET END", file=stream, flush=True)


def read_sheets(log_text: str) -> dict:
    """``{name: bytes}`` of every sheet printed in a job's log. A sheet whose
    bytes do not match its own checksum is left out."""
    sheets: dict = {}
    name, digest, chunks = "", "", []
    for raw in log_text.splitlines():
        # GitHub puts a timestamp in front of every line.
        line = re.sub(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ", "", raw).strip()
        start = re.fullmatch(r"SHEET (\S+) (\d+) ([0-9a-f]{64})", line)
        if start:
            name, digest, chunks = start[1], start[3], []
        elif line == "SHEET END" and name:
            try:
                data = base64.b64decode("".join(chunks), validate=True)
            except ValueError:
                data = b""
            if hashlib.sha256(data).hexdigest() == digest:
                sheets[Path(name).name] = data
            name = ""
        elif name:
            chunks.append(line)
    return sheets


def rehearse_dub(config, episode_num: int, lang: str) -> dict:
    """One dub channel's videos of the episode; its own status record."""
    started = time.monotonic()
    try:
        if lang == "ru":
            from engine.ru_dub import publish_ru_dub
            outcome = dict(publish_ru_dub(config, episode_num))
        else:
            from engine.lang_dub import publish_lang_dub
            outcome = dict(publish_lang_dub(config, episode_num, lang))
    except Exception as exc:  # noqa: BLE001 — the report records it
        outcome = {"status": f"{type(exc).__name__}: {exc}"}
    outcome["seconds"] = round(time.monotonic() - started, 1)
    return outcome


def probe(path: Path) -> dict:
    """Duration, size and frame size of a rendered file (ffprobe)."""
    out = {"bytes": path.stat().st_size}
    try:
        res = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height:format=duration", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=60)
        data = json.loads(res.stdout or "{}")
        stream = (data.get("streams") or [{}])[0]
        out.update(width=stream.get("width"), height=stream.get("height"),
                   duration_s=round(float((data.get("format") or {}).get("duration") or 0), 1))
    except Exception:  # noqa: BLE001 — the report says what it could read
        pass
    return out


REPORT_KEYS = (
    "youtube_publish_duration_s", "long_form_render_duration_s", "long_form_render_need_s",
    "long_form_skipped_budget", "long_form_render_budget_s", "youtube_long_form_uploaded",
    "youtube_short_uploaded", "shorts_count_requested", "shorts_count_uploaded",
    "yt_policy_tier", "yt_policy_long_skipped", "yt_policy_shorts", "visual_mode",
    "scene_fresh_count", "scene_library_count", "grok_images_generated",
    "grok_image_cost_usd", "grok_image_px_max", "grok_slideshow_degraded",
    "shorts_fill_modes", "shorts_caption_mode", "youtube_title", "thumbnail_punch_text",
    "short_previews_uploaded", "x_long_url", "render_look_version",
    "shorts_storyboard_beats", "shorts_storyboard_pictures", "shorts_storyboard_shots",
    "shorts_long_pictures", "long_form_repeat_share", "long_form_library_body",
    "long_form_library_body_reason", "long_form_library_pictures",
    "shorts_library_pictures",
    "hook_short_motion", "hook_short_motion_clips", "hook_short_motion_cost_usd",
    "hook_short_motion_reason", "long_form_motion", "long_form_motion_cost_usd",
    "shorts_map_cut_s", "caption_names_respelled",
    "shorts_end_card_generated", "x_clip_variant", "real_photos_long",
    "real_photos_short",
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("show", nargs="?")
    parser.add_argument("--date", default=None, help="YYYY-MM-DD (default today, UTC)")
    parser.add_argument("--out", default="rehearsal")
    parser.add_argument("--dubs", default="",
                        help="dub languages to rehearse after the English video (ru,fr)")
    parser.add_argument("--pictures", choices=("own", "new"), default="own",
                        help="own: the episode's stored pictures, nothing bought (default); "
                             "new: buy new pictures and clips, about $1")
    parser.add_argument("--sheets-from", default=None, metavar="LOG",
                        help="write the contact sheets printed in a saved job log to --out")
    args = parser.parse_args(argv)
    if args.sheets_from:
        found = read_sheets(Path(args.sheets_from).read_text(encoding="utf-8"))
        Path(args.out).mkdir(parents=True, exist_ok=True)
        for name, data in found.items():
            (Path(args.out) / name).write_bytes(data)
        print(f"{len(found)} contact sheets written to {args.out}")
        return 0 if found else 1
    if not args.show:
        parser.error("a show is required")
    dubs = [code.strip().lower() for code in args.dubs.split(",") if code.strip()]

    dropped = scrub_environment()
    blocked_writes = block_s3_writes()
    sys.path.insert(0, str(ROOT))
    refused_uploads = refuse_r2_uploads()
    import run_show  # noqa: E402 — after the scrub, so nothing reads a credential
    # The video job's watchdog and budget, from the moment the rehearsal
    # starts (run_show no longer arms it on import).
    run_show.arm_pipeline_watchdog()
    from engine import youtube as _youtube
    from engine.config import load_config
    from engine.metrics import PipelineMetrics
    from engine.tracking import create_tracker

    day = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(
        dt.timezone.utc).date()
    out_dir = Path(args.out).resolve() / args.show
    out_dir.mkdir(parents=True, exist_ok=True)
    fake = FakeYouTube(out_dir)
    fake.install(_youtube)
    LocalShelf(out_dir / "shelf").install()

    config = load_config(ROOT / "shows" / f"{args.show}.yaml")
    digests_dir = ROOT / config.episode.output_dir
    handoff = published_handoff(config, digests_dir, day)
    episode_num = handoff["episode_num"]
    stored = None
    if args.pictures == "own":
        stored = StoredPictures(config.slug, episode_num, out_dir / "stored")
        if not stored:
            raise SystemExit(f"{config.slug} Ep{episode_num} has no pictures in the gallery;"
                             " rehearse another episode, or buy new ones with --pictures new")
        stored.install()
    digest_md = digests_dir / handoff["digest_md"]
    x_thread = digest_md.read_text(encoding="utf-8")
    final_mp3 = digests_dir / handoff["mp3"]
    t_fetch = time.monotonic()
    if not final_mp3.exists():
        run_show._fetch_episode_mp3(handoff["audio_url"], final_mp3)
    fetch_s = round(time.monotonic() - t_fetch, 1)
    hook = run_show._extract_hook(x_thread) if hasattr(run_show, "_extract_hook") else ""
    metrics = PipelineMetrics(show_slug=config.slug, episode_num=episode_num)
    tracker = create_tracker(config.name, episode_num)
    ns = argparse.Namespace(show=args.show, test=False, dry_run=False, rehearse=False,
                            skip_youtube=False, skip_x=True, skip_newsletter=True,
                            skip_podcast=False, resume_publish=False,
                            resume_youtube=False, video_phase=True, date=day.isoformat(),
                            force_video=False)

    def _noop(*_a, **_k):
        return None

    # A scratch copy of the show's summaries file, so the video-podcast
    # step runs against the real record and writes only here (Dec 1 2026:
    # the file did not exist and that step failed in every rehearsal).
    scratch_summaries = out_dir / "summaries_scratch.json"
    real_summaries = Path(run_show.PROJECT_ROOT) / config.publishing.summaries_json
    if real_summaries.exists() and not scratch_summaries.exists():
        shutil.copyfile(real_summaries, scratch_summaries)

    t0 = time.monotonic()
    error = ""
    extra_context: dict = {}
    try:
        run_show._run_video_stage(
            args=ns, config=config, metrics=metrics, tracker=tracker,
            digests_dir=digests_dir, episode_num=episode_num, extra_context=extra_context,
            final_mp3=final_mp3, hook=hook or None, r2_audio_url=handoff["audio_url"],
            summaries_json=scratch_summaries,
            today=day, today_str=day.strftime("%B %d, %Y"), x_thread=x_thread,
            _write_blog_post=_noop, _write_rss_feed=_noop,
        )
    except BaseException as exc:  # noqa: BLE001 — the report records it
        error = f"{type(exc).__name__}: {exc}"
    stage_s = round(time.monotonic() - t0, 1)
    x_clip = Path(str(extra_context.get("x_clip_path") or ""))
    if x_clip.is_file():
        shutil.copy2(x_clip, out_dir / "x_clip.mp4")
    dub_outcomes: dict = {}
    for lang in dubs:
        fake.channel = lang
        dub_outcomes[lang] = rehearse_dub(config, episode_num, lang)
        if not str(dub_outcomes[lang].get("status") or "").startswith(
                ("done", "policy_long_skipped")):
            error = error or f"{lang} dub: {dub_outcomes[lang].get('status')}"

    c = metrics.counters
    cost = spent(tracker, c)
    report = {
        "show": config.slug, "episode_num": episode_num, "date": day.isoformat(),
        "pictures": args.pictures, "spent_usd": cost,
        "mp3_fetch_s": fetch_s, "video_stage_s": stage_s, "error": error,
        "credentials_removed": dropped,
        "s3_writes_refused": blocked_writes,
        "r2_uploads_refused": refused_uploads,
        "image_cost_usd": round(float(c.get("grok_image_cost_usd") or 0.0), 3),
        "metrics": {k: c[k] for k in REPORT_KEYS if k in c},
        "videos": fake.uploads,
        "dubs": dub_outcomes,
    }
    (out_dir / "report.json").write_text(json.dumps(report, indent=2, default=str))
    lines = [f"## {config.name} Ep{episode_num} ({day})", "",
             f"- video stage: {stage_s / 60:.1f} min (MP3 fetch {fetch_s} s)",
             f"- error: {error or 'none'}",
             "- pictures: " + (
                 f"the episode's own {len(stored)}, nothing bought; a clip is a slow push"
                 " into its picture (`pictures: new` for a change to the pictures)"
                 if stored else "new ones"),
             f"- spent at xAI: about ${cost['total']:.2f} (text ${cost['text']},"
             f" pictures ${cost['pictures']}, clips ${cost['clips']}"
             + ("; the dubs' text not counted)" if dubs else ")"),
             f"- publishing: nothing ({len(refused_uploads)} R2 uploads and"
             f" {len(blocked_writes)} other S3 writes refused,"
             f" {len(fake.uploads)} YouTube uploads kept as files)",
             f"- long-form rendered: {bool(c.get('youtube_long_form_uploaded'))}"
             f" (render {c.get('long_form_render_duration_s', '—')} s,"
             f" need {c.get('long_form_render_need_s', '—')} s)",
             f"- Shorts: {c.get('shorts_count_uploaded', 0)} of"
             f" {c.get('shorts_count_requested', 0)} (tier {c.get('yt_policy_tier', '—')})",
             f"- scenes: {c.get('grok_images_generated', 0)} fresh images"
             f" (${report['image_cost_usd']}), visual mode {c.get('visual_mode', '—')}",
             f"- hook Short: {c.get('hook_short_motion', '—')},"
             + (f" {c['shorts_long_pictures']} of the long video's pictures in"
                if c.get("shorts_long_pictures") else
                f" {c.get('shorts_storyboard_pictures', 0)} pictures in")
             + f" {c.get('shorts_storyboard_shots', 0)} shots,"
             f" {c.get('hook_short_motion_clips', 0)} clips"
             f" (${float(c.get('hook_short_motion_cost_usd') or 0):.2f})",
             f"- real photographs: {len(c.get('real_photos_long') or [])} in the"
             f" long-form, {len(c.get('real_photos_short') or [])} in the hook Short"]
    lines += [f"- {lang} dub: {o.get('status')} in {o['seconds'] / 60:.1f} min"
              for lang, o in dub_outcomes.items()]
    lines += ["", "| file | channel | duration | size | frame | title |",
              "|---|---|---|---|---|---|"]
    for v in fake.uploads:
        lines.append(f"| {v['file']} | {v['channel']} | {v.get('duration_s', '—')} s |"
                     f" {v['bytes'] / 1e6:.1f} MB | {v.get('width')}x{v.get('height')} |"
                     f" {v['title']} |")
    (out_dir / "report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print("REPORT " + json.dumps(report["metrics"], default=str))
    for video in sorted(out_dir.glob("*.mp4")):
        sheet = out_dir / f"{video.stem}_sheet.jpg"
        if contact_sheet(video, sheet):
            print_sheet(sheet)
    final_mp3.unlink(missing_ok=True)
    return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
