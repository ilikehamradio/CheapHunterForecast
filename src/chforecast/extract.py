"""Per-photo facts read from the image itself: camera time, temperature (OCR), infrared flag, GPS."""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import threading

from PIL import Image, ImageFile, ImageOps

from . import db, profiles


@dataclass
class PhotoFacts:
    profile: str
    cam_time: datetime | None
    temp_f: int | None
    ir: bool
    image: Image.Image          # decoded RGB, half resolution (enough for detection at 640 px)
    gps: tuple[float, float] | None = None   # (lat, lon) if the camera geotags (many cellular cams do)
    damaged: bool = False       # the JPEG data is cut short or corrupt: only the readable part was decoded


def _exif_gps(exif) -> tuple[float, float] | None:
    try:
        g = exif.get_ifd(0x8825)
        if not g or 2 not in g or 4 not in g:
            return None

        def deg(v, ref):
            d = float(v[0]) + float(v[1]) / 60 + float(v[2]) / 3600
            return -d if str(ref).upper() in ("S", "W") else d
        lat, lon = deg(g[2], g.get(1, "N")), deg(g[4], g.get(3, "E"))
    except (TypeError, ValueError, ZeroDivisionError, IndexError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    return round(lat, 5), round(lon, 5)


def _exif_time(exif) -> datetime | None:
    raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)     # DateTimeOriginal / DateTime
    if not raw:
        return None
    try:
        return datetime.strptime(str(raw).strip()[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def _is_ir(im: Image.Image, skip_rows: int) -> bool:
    small = np.asarray(im.resize((64, 36)), dtype=np.int16)[skip_rows:32 + skip_rows]
    return bool(np.abs(small[..., 0] - small[..., 2]).mean() < 4
                and np.abs(small[..., 0] - small[..., 1]).mean() < 4)


def ocr_temp(bar_img: Image.Image) -> int | None:
    """bar_img: a strip of the info bar around the thermometer icon (white text on black).
    Drops the icon (first glyph cluster) and OCRs the rest with tesseract. None if unreadable."""
    if not shutil.which("tesseract"):
        return None
    g = np.asarray(ImageOps.grayscale(bar_img)) > 128
    cols = g.any(axis=0)
    runs, x = [], 0
    while x < len(cols):
        if cols[x]:
            s = x
            while x < len(cols) and cols[x]:
                x += 1
            runs.append([s, x])
        else:
            x += 1
    groups, gap = [], max(2, g.shape[0] // 3)
    for r in runs:
        if groups and r[0] - groups[-1][1] < gap:
            groups[-1][1] = r[1]
        else:
            groups.append(r)
    if len(groups) < 2:
        return None
    x0, x1 = groups[1]
    if len(groups) > 2 and groups[2][0] - groups[1][1] < g.shape[0]:
        x1 = groups[2][1]                                   # digits plus the "F"
    t = Image.fromarray(~g[:, max(0, x0 - 2):x1 + 2]).convert("L")
    k = 120 / t.height
    t = ImageOps.expand(t.resize((max(1, int(t.width * k)), 120), Image.LANCZOS), 30, fill=255)
    with tempfile.NamedTemporaryFile(suffix=".png") as f:
        t.save(f.name)
        raw = subprocess.run(
            ["tesseract", f.name, "-", "--psm", "7", "-c", "tessedit_char_whitelist=0123456789-F"],
            capture_output=True, text=True, env=dict(os.environ, OMP_THREAD_LIMIT="1")).stdout.strip()
    m = re.search(r"(-?\d{1,3})\s*F", raw) or re.fullmatch(r"(-?\d{1,3})", raw)
    val = int(m.group(1)) if m else None
    return val if val is not None and -40 <= val <= 120 else None


_truncated_lock = threading.Lock()


def _decode_half(data: bytes) -> tuple[Image.Image, bool]:
    """Decodes at half resolution (enough for detection at 640 px). Returns (image, damaged). Trail cameras
    sometimes write a photo only partly (battery, full card): the header and EXIF time are fine but the image data
    stops early. Such a photo is decoded as far as it goes (the rest is gray) instead of failing, so its time
    still counts as camera coverage and anything in the readable part is still found."""
    def half():
        im = Image.open(io.BytesIO(data))
        im.draft("RGB", (im.width // 2, im.height // 2))      # fast half-resolution JPEG decode
        return im.convert("RGB")
    try:
        return half(), False
    except OSError:
        with _truncated_lock:                                  # a process-wide Pillow switch: set it briefly
            ImageFile.LOAD_TRUNCATED_IMAGES = True
            try:
                return half(), True
            finally:
                ImageFile.LOAD_TRUNCATED_IMAGES = False


def _camera_time(exif, filename: str) -> tuple[profiles.Profile, datetime | None]:
    """The camera's profile, and when the photo says it was taken: from its file name or its EXIF, None when neither has a
    time a server keeps. ValueError: a file name of that kind with a day the calendar doesn't have."""
    prof = profiles.find(filename, str(exif.get(271, "")), str(exif.get(272, "")))
    if prof.filename_re is not None:
        m = prof.filename_re.match(filename)
        d, t = m.groups()
        cam_time = datetime(2000 + int(d[:2]), int(d[2:4]), int(d[4:]), int(t[:2]), int(t[2:4]), int(t[4:]))
    else:
        cam_time = _exif_time(exif)
    if cam_time is not None and not db.cam_time_ok(cam_time):
        cam_time = None                   # year 1 or 9999 in a broken EXIF field: no time, as when there is none
    return prof, cam_time


def has_time(path, filename: str) -> bool:
    """Whether read_photo will find a time in this photo (its header only: the picture isn't decoded)."""
    try:
        with Image.open(path) as im:
            return _camera_time(im.getexif(), filename)[1] is not None
    except Exception:                     # whatever a broken header throws: reading the photo would fail the same way
        return False


def read_photo(data: bytes, filename: str) -> PhotoFacts:
    im = Image.open(io.BytesIO(data))
    exif = im.getexif()
    prof, cam_time = _camera_time(exif, filename)
    im, damaged = _decode_half(data)
    temp = None
    if prof.temp_box:
        a, b, c, d = prof.temp_box
        temp = ocr_temp(im.crop((int(a * im.width), int(b * im.height), int(c * im.width), int(d * im.height))))
    return PhotoFacts(prof.name, cam_time, temp, _is_ir(im, prof.ir_skip_top_rows), im, _exif_gps(exif), damaged)
