"""The web app's thumbnail cache, the "Photo not available" placeholder, and why photos can't be shown.

Photos are always fetched by this server from the photo source and sent to the browser through the admin-only
/web/api/photos routes: the browser never links to the source itself, so photos show wherever the web app is opened,
even when the source (a NAS, say) is only reachable at home.

A cached thumbnail is named after a hash of what it shows (the source setting, the photo's path and size, and the
box it's cropped to), never after the photo id alone: ids are reused when a database is restored, merged or rebuilt,
and an id-named cache would then show the wrong photo for a sighting. The cache is also emptied on restore and merge.
"""
from __future__ import annotations

import hashlib
import io
import logging
import re
import shutil
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

DIR = "thumbs"
OLD_NAME = re.compile(r"^\d+\.(jpg|tmp)$")       # before v0.1.8: thumbs/{photo_id}.jpg, keyed by the id alone
BANNER = "Photos can't be shown: the photo source isn't connected. Set it in Settings → Photos → Photo source."
LOG_EVERY = 600                                   # seconds: the same cause is logged again after this long at most
HEADER = "X-CHF-Photo"
# Bumped whenever thumbnails would look different: v3 keeps crops inside the photo (no black bands at the edges);
# v4 drops the original file's JPEG comment too (web.render), so no cached thumbnail keeps one. The cache is
# emptied once when it was made by another version (drop_old), so no old thumbnail stays.
VERSION = "v4"
STAMP = ".version"


def cache_dir(data_dir: Path) -> Path:
    return Path(data_dir) / DIR


def key(source_spec: str, path: str, size: int, box=None, px: int = 0) -> str:
    """The cache name of one thumbnail: changes whenever it would show something else."""
    raw = "\0".join([VERSION, source_spec or "", path, str(size), ",".join(f"{v:.4f}" for v in box or ()), str(px)])
    return hashlib.sha256(raw.encode()).hexdigest()


on_clear: list = []          # called after clear(data_dir): the background thumbnails start again (warmup.py)


def clear(data_dir: Path) -> None:
    """Empty the cache (restore, merge, anything that rebuilds the photos table). It's rebuilt on demand, and in
    the background (warmup.py)."""
    d = cache_dir(data_dir)
    if d.is_dir():
        shutil.rmtree(d, ignore_errors=True)
    for fn in list(on_clear):
        try:
            fn(Path(data_dir))
        except Exception:
            log.exception("after emptying the thumbnail cache")


def drop_old(data_dir: Path) -> int:
    """Remove thumbnails an older version made: id-named ones from before the cache was keyed by photo identity,
    and every one made before the last VERSION change (they'd never be used again). They're safe to delete."""
    d, n = cache_dir(data_dir), 0
    if d.is_dir():
        stamp = d / STAMP
        try:
            old = stamp.read_text().strip() != VERSION
        except OSError:
            old = True
        for p in d.iterdir():
            if p.is_file() and p.name != STAMP and (old or OLD_NAME.match(p.name)):
                p.unlink(missing_ok=True)
                n += 1
    _stamp(d)
    return n


def _stamp(d: Path) -> None:
    try:
        d.mkdir(parents=True, exist_ok=True)
        (d / STAMP).write_text(VERSION + "\n")
    except OSError:
        pass


_making: dict[str, threading.Lock] = {}
_making_lock = threading.Lock()


def making(name: str) -> threading.Lock:
    """One lock per thumbnail being made: two requests for the same thumbnail at once (a page shown twice, a quick
    re-render) read the photo source once; the second waits and then finds it in the cache."""
    with _making_lock:
        if len(_making) > 256:                    # forget idle ones now and then
            for k in [k for k, v in _making.items() if not v.locked()]:
                del _making[k]
        return _making.setdefault(name, threading.Lock())


def store(data_dir: Path, name: str, data: bytes) -> Path | None:
    """Put one thumbnail in the cache (atomically). None if it couldn't be written (the cache was just emptied by a
    merge, or the disk is full): the caller serves the bytes anyway."""
    d = cache_dir(data_dir)
    f = d / f"{name}.jpg"
    tmp = d / f"{name}.{threading.get_ident()}.part"
    try:
        if not d.is_dir():
            _stamp(d)
        tmp.write_bytes(data)
        tmp.replace(f)
        return f
    except OSError:
        tmp.unlink(missing_ok=True)
        return None


_placeholder: dict[int, bytes] = {}


def placeholder(px: int = 360) -> bytes:
    """A small gray JPEG that says "Photo not available", served instead of a broken image. Never cached."""
    if px not in _placeholder:
        from PIL import Image, ImageDraw, ImageFont
        w, h = px, px * 3 // 4
        im = Image.new("RGB", (w, h), (70, 74, 70))
        dr = ImageDraw.Draw(im)
        try:
            font = ImageFont.load_default(size=max(12, w // 14))
        except TypeError:                        # Pillow before 10.1: one small built-in size
            font = ImageFont.load_default()
        text = "Photo not available"
        l, t, r, b = dr.textbbox((0, 0), text, font=font)
        dr.text(((w - (r - l)) / 2 - l, (h - (b - t)) / 2 - t), text, fill=(225, 228, 222), font=font)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=80)
        _placeholder[px] = buf.getvalue()
    return _placeholder[px]


# --------------------------------------------------------------------------- why photos can't be read
NOT_CONNECTED, SOURCE_ERROR, MISSING, UNREADABLE = "not_connected", "source_error", "missing", "unreadable"


def classify(source, exc: Exception) -> tuple[str, str]:
    """(kind, a short reason without secrets) for a failed source.read(). Rclone errors are already scrubbed of
    secrets (sources.RcloneSource._run); other errors are named by type only, so no path or address is repeated."""
    if getattr(source, "paused", False):
        return NOT_CONNECTED, (getattr(source, "MESSAGE", "") or "the photo source is paused").removeprefix("Paused: ")
    root = getattr(source, "root", None)
    if isinstance(root, Path) and not root.is_dir():
        return NOT_CONNECTED, "the photo folder isn't there"
    if isinstance(exc, (FileNotFoundError, KeyError)):
        return MISSING, "the photo file isn't in the photo source any more"
    if isinstance(exc, RuntimeError):            # rclone: its message, already scrubbed
        return SOURCE_ERROR, str(exc)[:300]
    return SOURCE_ERROR, f"couldn't read a photo ({type(exc).__name__})"


class PhotoTrouble:
    """The last failed photo read, for the web app's banner, and logging once per batch: a page of thumbnails that
    all fail for the same reason logs one line (and how many failed), not one per photo."""

    def __init__(self):
        self._lock = threading.Lock()
        self.kind: str | None = None
        self.reason: str | None = None
        self.at: float | None = None
        self._logged: tuple[str, str] | None = None
        self._logged_at = 0.0
        self._quiet = 0

    def failed(self, kind: str, reason: str) -> None:
        now = time.monotonic()
        with self._lock:
            self.kind, self.reason, self.at = kind, reason, time.time()
            if self._logged == (kind, reason) and now - self._logged_at < LOG_EVERY:
                self._quiet += 1
                return
            more = f" ({self._quiet} more since the last notice)" if self._quiet else ""
            self._logged, self._logged_at, self._quiet = (kind, reason), now, 0
        log.warning("photos can't be shown in the web app (%s): %s%s", kind, reason, more)

    def ok(self) -> None:
        with self._lock:
            if self.kind is not None and self.kind != MISSING:
                log.info("photos can be shown in the web app again")
            self.kind = self.reason = self.at = None
            self._logged, self._quiet = None, 0

    def source_down(self) -> bool:
        return self.kind in (NOT_CONNECTED, SOURCE_ERROR)


def unavailable(source, problem: dict | None, trouble: PhotoTrouble | None) -> dict | None:
    """Why no photos can be shown right now, for the one banner in the web app; None when they can (single missing
    files don't count: those show the placeholder only)."""
    if problem:
        return {"message": BANNER, "detail": problem.get("message", "")}
    if getattr(source, "paused", False):
        return {"message": BANNER, "detail": classify(source, RuntimeError())[1]}
    root = getattr(source, "root", None)
    if isinstance(root, Path) and not root.is_dir():
        return {"message": BANNER, "detail": "the photo folder isn't there"}
    if trouble is not None and trouble.source_down():
        return {"message": BANNER, "detail": trouble.reason or ""}
    return None
