"""Core of the cataloguing Function (Fisa 1).

Validates one media file, extracts its technical metadata, writes a preview and
builds the catalog record. No Azure dependencies: the same code runs locally
(scripts/catalog_local.py) and inside the Function App.

Decisions encoded here:
- one record per blob path; id = sha1(path), so reprocessing a file overwrites
  its record (upsert) instead of creating a duplicate
- same bytes under another name = another record; contentHash lets the report
  find such duplicates
- every container FFmpeg can read is accepted (MP4, MOV, MKV, OGG, AVI); the
  container is recorded
- display size: video rotation and EXIF orientation are applied
- iPhone MPO images are catalogued as JPEG (formatDetail keeps "MPO")
- no GPS or other personal EXIF fields are stored
"""
from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from PIL import Image, ImageOps, UnidentifiedImageError

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".ogv", ".avi", ".divx"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
PREVIEW_MAX_PX = 320
SCHEMA_VERSION = 1


class MediaError(Exception):
    """The file cannot be read as the media type its name suggests."""


# ---------- names, ids, film catalog ----------

def media_type_of(name: str) -> str:
    ext = PurePosixPath(name).suffix.lower()
    return "video" if ext in VIDEO_EXT else "image" if ext in IMAGE_EXT else "other"


def record_id(blob_path: str) -> str:
    """Deterministic Cosmos DB id: the same path always maps to the same record."""
    return hashlib.sha1(blob_path.encode("utf-8")).hexdigest()


def film_id_of(name: str) -> str | None:
    """Naming rule: <film_id>__<variant>.<ext>"""
    base = PurePosixPath(name).name
    return base.split("__", 1)[0] if "__" in base else None


def preview_path_for(blob_path: str) -> str:
    """raw/clipuri/a.mp4 -> previews/clipuri/a.mp4.jpg (outside raw/, so no new trigger)."""
    parts = PurePosixPath(blob_path).parts
    return str(PurePosixPath("previews", *parts[1:])) + ".jpg"


def load_films(csv_path) -> dict:
    films = {}
    with open(csv_path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            for key in ("an", "durata_min"):
                if row.get(key, "").isdigit():
                    row[key] = int(row[key])
            films[row["film_id"]] = row
    return films


def sha256_of(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------- groupings for the Power BI report ----------

def resolution_class(width: int, height: int) -> str:
    """By the long side, so portrait and landscape of the same size land together."""
    side = max(width, height)
    for limit, label in ((3840, "≥3840 px"), (1920, "1920–3839 px"), (1280, "1280–1919 px"), (640, "640–1279 px")):
        if side >= limit:
            return label
    return "<640 px"


def orientation_of(width: int, height: int) -> str:
    return "portrait" if height > width else "landscape" if width > height else "square"


def duration_bucket(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    for limit, label in ((10, "<10 s"), (60, "10–60 s"), (300, "1–5 min")):
        if seconds < limit:
            return label
    return ">5 min"


# ---------- video ----------

def _ratio(text: str | None) -> float | None:
    num, _, den = (text or "0/0").partition("/")
    try:
        n, d = float(num), float(den or 1)
    except ValueError:
        return None
    return n / d if n and d else None


def container_label(format_name: str, name: str) -> str:
    ext = PurePosixPath(name).suffix.lower()
    names = set(format_name.split(","))
    if names & {"mp4", "mov"}:
        return "MOV" if ext == ".mov" else "MP4"
    if names & {"matroska", "webm"}:
        return "WEBM" if ext == ".webm" else "MKV"
    if "ogg" in names:
        return "OGG"
    if "avi" in names:
        return "AVI"
    return (format_name.split(",")[0] or "unknown").upper()


def probe_video(path, ffprobe: str = "ffprobe", name: str | None = None) -> dict:
    r = subprocess.run([ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if r.returncode != 0:
        msg = (r.stderr.strip().splitlines() or ["ffprobe failed"])[-1]
        raise MediaError("unreadable video: " + msg.split(": ", 1)[-1])
    info = json.loads(r.stdout or "{}")
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if video is None:
        raise MediaError("no video stream")
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = info.get("format", {})

    width, height = video.get("width"), video.get("height")
    if not width or not height:
        raise MediaError("video stream without dimensions")
    rotation = next((int(sd["rotation"]) for sd in video.get("side_data_list") or [] if "rotation" in sd), 0)
    if abs(rotation) % 180 == 90:          # phones store portrait clips as landscape + rotation
        width, height = height, width

    avg, nominal = _ratio(video.get("avg_frame_rate")), _ratio(video.get("r_frame_rate"))
    fps = avg or nominal                  # Ogg/Theora reports avg_frame_rate 0/0
    duration = float(fmt.get("duration") or video.get("duration") or 0) or None
    bit_rate = fmt.get("bit_rate", "")
    return {
        "width": width,
        "height": height,
        "resolutionClass": resolution_class(width, height),
        "orientation": orientation_of(width, height),
        "rotation": rotation,
        "durationS": round(duration, 2) if duration else None,
        "durationBucket": duration_bucket(duration),
        "fps": round(fps, 3) if fps else None,
        # phones record at a slightly variable rate: 29.992 average vs 30 nominal
        "variableFrameRate": bool(avg and nominal and abs(avg - nominal) > 0.001),
        "videoCodec": video.get("codec_name"),
        "container": container_label(fmt.get("format_name", ""), name or str(path)),
        "hasAudio": audio is not None,
        "audioCodec": audio.get("codec_name") if audio else None,
        "bitrateKbps": round(int(bit_rate) / 1000) if bit_rate.isdigit() else None,
    }


def make_video_preview(src, dst: Path, ffmpeg: str = "ffmpeg", duration: float | None = None) -> None:
    at = min(5.0, (duration or 0) * 0.1)  # a frame 10% in, at most 5 s: skips black intros
    dst.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([ffmpeg, "-v", "error", "-y", "-ss", f"{at:.2f}", "-i", str(src), "-frames:v", "1",
                        "-vf", f"scale={PREVIEW_MAX_PX}:{PREVIEW_MAX_PX}:force_original_aspect_ratio=decrease",
                        "-q:v", "4", str(dst)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if r.returncode != 0 or not dst.exists():
        raise MediaError("preview failed: " + (r.stderr.strip().splitlines() or ["ffmpeg failed"])[-1])


# ---------- image ----------

def _clean(value):
    return value.strip("\x00 ").strip() if isinstance(value, str) else value


def probe_image(path) -> dict:
    try:
        with Image.open(path) as im:
            fmt, (width, height), mode = im.format, im.size, im.mode
            exif = im.getexif()
            has_alpha = "A" in im.getbands() or "transparency" in im.info
            im.load()                       # decode the pixels: a truncated file fails here, not at open()
    except UnidentifiedImageError:
        raise MediaError("not an image") from None
    except OSError as e:
        raise MediaError(f"damaged image: {e}") from None
    orientation = exif.get(274) if exif else None
    if orientation in (5, 6, 7, 8):         # EXIF says: rotate 90 degrees when displaying
        width, height = height, width
    tech = {
        "width": width,
        "height": height,
        "resolutionClass": resolution_class(width, height),
        "orientation": orientation_of(width, height),
        "format": "JPEG" if fmt == "MPO" else fmt,
        "formatDetail": fmt if fmt == "MPO" else None,
        "colorMode": mode,
        "hasAlpha": has_alpha,
        "exifOrientation": orientation,
    }
    camera = {k: _clean(exif.get(tag)) for k, tag in (("make", 271), ("model", 272), ("dateTime", 306))} if exif else {}
    camera = {k: v for k, v in camera.items() if v}
    if camera:
        tech["exif"] = camera               # deliberately no GPS or owner fields
    return tech


def make_image_preview(src, dst: Path) -> None:
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        im.thumbnail((PREVIEW_MAX_PX, PREVIEW_MAX_PX))
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            im = im.convert("RGBA")
            flat = Image.new("RGB", im.size, (255, 255, 255))
            flat.paste(im, mask=im.getchannel("A"))
            im = flat
        else:
            im = im.convert("RGB")
        dst.parent.mkdir(parents=True, exist_ok=True)
        im.save(dst, "JPEG", quality=80, optimize=True)


# ---------- the record ----------

def build_record(blob_path: str, local_file, films: dict, ffprobe: str = "ffprobe", ffmpeg: str = "ffmpeg",
                 preview_root: Path | None = None) -> dict:
    """Process one file. Never raises for bad media: problems end up in status/error."""
    t0 = time.perf_counter()
    name = PurePosixPath(blob_path).name
    media = media_type_of(name)
    size = Path(local_file).stat().st_size
    film_id = film_id_of(name)
    rec = {
        "id": record_id(blob_path),
        "path": blob_path,
        "fileName": name,
        "extension": PurePosixPath(name).suffix.lower(),
        "sizeBytes": size,
        "contentHash": sha256_of(local_file),
        "mediaType": media,
        "status": "ok",
        "error": None,
        "technical": None,
        "preview": None,
        "filmId": film_id if film_id in films else None,
        "film": films.get(film_id) if film_id else None,
        "filmMatch": "matched" if film_id in films else ("unknown film id" if film_id else "no film id"),
        "schemaVersion": SCHEMA_VERSION,
    }
    try:
        if media == "other":
            rec["status"], rec["error"] = "skipped", "not a media file"
        elif size == 0:
            raise MediaError("empty file")
        else:
            rec["technical"] = probe_video(local_file, ffprobe, name) if media == "video" else probe_image(local_file)
            if preview_root is not None:
                rel = preview_path_for(blob_path)
                out = Path(preview_root) / rel
                if media == "video":
                    make_video_preview(local_file, out, ffmpeg, rec["technical"]["durationS"])
                else:
                    make_image_preview(local_file, out)
                rec["preview"] = rel
    except MediaError as e:
        rec["status"], rec["error"] = "error", str(e)
    rec["processedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rec["processingMs"] = round((time.perf_counter() - t0) * 1000)
    return rec
