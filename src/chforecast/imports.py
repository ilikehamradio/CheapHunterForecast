"""Imports into the photo library: SD cards (sdcard.py, copied by the sdcard helper) and SFTP uploads (sftp.py).

The engine here is shared. Every new file is copied to a hidden temporary name, synced, read back from the drive
and compared with the source by size and SHA-256, and only then given its real name, so a half-copied file never
shows up as a photo. Files already in the library (same SHA-256, from any earlier import) are skipped. The source
is only ever opened for reading: nothing on a card is ever written, renamed or deleted (the card is mounted
read-only as well, sdcard.py).

`Hub` keeps the import records for the API (docs/api.md, /api/v1/admin/imports): the latest state of each in
memory, finished ones in the `imports` table, and pushes changes to the Server-Sent Events listeners, at most once
a second per import while it copies.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from . import db

log = logging.getLogger(__name__)

PHOTO_EXT = {".jpg", ".jpeg"}
VIDEO_EXT = {".mp4", ".mov", ".avi", ".m4v", ".mts", ".3gp", ".asf", ".wmv"}
MEDIA_EXT = PHOTO_EXT | VIDEO_EXT
SKIP_DIRS = {"system volume information", "$recycle.bin", "lost.dir", "found.000", "recycled", "recycler"}
ACTIVE = ("detected", "copying", "verifying")
FINAL = ("done", "failed", "cancelled")
STATES = ACTIVE + FINAL
INDEX_NAME = ".chf-import-index.db"
CHUNK = 1024 * 1024
IN_MEMORY = 64 * 1024 * 1024      # smaller files are read once into memory, hashed, then written
RESERVE = 200 * 1024 * 1024       # always leave this much free on the drive
EMIT_EVERY = 1.0                  # seconds between progress events while copying
RECENT = 20
CAMERA_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}$")


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return "imp_" + secrets.token_hex(6)


def clean_camera(name: str | None) -> str | None:
    """A camera id that is also a safe folder name (the top folder in the library is the camera)."""
    if name is None:
        return None
    name = re.sub(r"\s+", " ", str(name)).strip()
    if not CAMERA_RE.match(name) or name.endswith("."):
        raise ValueError("a camera name is letters, numbers, spaces, dots, dashes or underscores (up to 64), "
                         "starting with a letter or number")
    return name


@dataclass
class Import:
    """One import, as the API shows it (docs/api.md). `card_key` stays inside the server."""
    id: str
    source: str                       # sd | sftp | upload (uploads.py)
    state: str = "detected"
    card_label: str | None = None
    camera: str | None = None
    files_total: int | None = None
    files_done: int = 0               # new files copied and verified
    files_skipped: int = 0            # already in the library (same content)
    files_failed: int = 0             # uploads only: not a photo, too big, or not saved
    bytes_total: int | None = None
    bytes_done: int = 0
    started_at: str = field(default_factory=utcnow)
    finished_at: str | None = None
    error: str | None = None          # plain words, no paths or secrets
    safe_to_remove: bool = False
    card_key: str | None = None

    API_FIELDS = ("id", "source", "card_label", "camera", "state", "files_total", "files_done", "files_skipped",
                  "files_failed",
                  "bytes_total", "bytes_done", "rate_bps", "eta_s", "started_at", "finished_at", "error",
                  "safe_to_remove")

    def to_api(self, rate_bps: int | None = None) -> dict:
        d = asdict(self)
        d.pop("card_key", None)
        eta = None
        if rate_bps and self.state == "copying" and self.bytes_total is not None:
            eta = max(0, int((self.bytes_total - self.bytes_done) / rate_bps))
        d["rate_bps"] = rate_bps if self.state == "copying" else None
        d["eta_s"] = eta
        return {k: d[k] for k in self.API_FIELDS}

    @classmethod
    def from_dict(cls, d: dict) -> "Import":
        keys = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in keys})


class Cancelled(Exception):
    pass


class ImportError_(Exception):
    """An import failure with a plain-words message for the user (no paths)."""


# --------------------------------------------------------------------------- the library's index of imported files
class Index:
    """SHA-256 of every file imported into a library, kept on the drive next to the photos (so it moves with them).
    Shared by the server (SFTP) and the sdcard helper: SQLite does the locking."""

    def __init__(self, library: Path):
        self.path = Path(library) / INDEX_NAME
        Path(library).mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        self._con.execute("PRAGMA journal_mode = DELETE")      # also safe on FAT and exFAT
        self._con.execute("CREATE TABLE IF NOT EXISTS files (sha256 TEXT PRIMARY KEY, size INTEGER NOT NULL, "
                          "path TEXT NOT NULL, source TEXT NOT NULL, imported_at TEXT NOT NULL)")
        self._con.commit()
        self._lock = threading.Lock()

    def has(self, sha: str) -> bool:
        with self._lock:
            return self._con.execute("SELECT 1 FROM files WHERE sha256 = ?", (sha,)).fetchone() is not None

    def add(self, sha: str, size: int, rel: str, source: str) -> None:
        with self._lock, self._con:
            self._con.execute("INSERT OR IGNORE INTO files VALUES (?, ?, ?, ?, ?)", (sha, size, rel, source, utcnow()))

    def count(self) -> int:
        with self._lock:
            return self._con.execute("SELECT count(*) FROM files").fetchone()[0]

    def close(self):
        self._con.close()


# --------------------------------------------------------------------------- copying with verification
def is_media(name: str) -> bool:
    return PurePosixPath(name).suffix.lower() in MEDIA_EXT and not name.startswith(".")


def find_media(root: Path) -> list[tuple[str, int]]:
    """(relative path, size) of every photo and video under root, in a stable order. Read-only: only lists."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d.lower() not in SKIP_DIRS)
        for fn in sorted(filenames):
            if not is_media(fn):
                continue
            full = Path(dirpath) / fn
            try:
                st = full.lstat()
            except OSError:
                continue
            if not os.path.isfile(full) or os.path.islink(full):
                continue
            out.append((full.relative_to(root).as_posix(), st.st_size))
    return out


def _drop_cache(fd: int) -> None:
    try:
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    except (AttributeError, OSError):
        pass


def _hash_file(path: Path, cancel: threading.Event | None = None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        _drop_cache(f.fileno())                  # read it back from the drive, not from memory
        while chunk := f.read(CHUNK):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            h.update(chunk)
    return h.hexdigest()


def unique_dest(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem, suf = dest.stem, dest.suffix
    for i in range(2, 10_000):
        c = dest.with_name(f"{stem}~{i}{suf}")
        if not c.exists():
            return c
    raise ImportError_("too many files with the same name")


_NAMING = threading.Lock()


def free_bytes(path: Path) -> int | None:
    try:
        st = os.statvfs(path)
        return st.f_bavail * st.f_frsize
    except OSError:
        return None


def copy_verified(src: Path, dest: Path, size: int, index: Index, rel_for_index: str, source: str,
                  cancel: threading.Event, on_bytes) -> Path | None:
    """Copy src to dest (or a free name next to it: nothing is ever overwritten) and verify it. Returns where it was
    saved, or None if the library already had the content (nothing is written then). src is only read."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    free = free_bytes(dest.parent)
    if free is not None and free - size < RESERVE:
        raise ImportError_("The drive is full. Photos copied so far are kept; free up space and try again.")
    h = hashlib.sha256()
    tmp = dest.with_name(f".{dest.name}.{secrets.token_hex(4)}.chf-part")
    try:
        with open(src, "rb") as f:
            if size <= IN_MEMORY:
                data = bytearray()
                while chunk := f.read(CHUNK):
                    if cancel.is_set():
                        raise Cancelled()
                    data += chunk
                    h.update(chunk)
                    on_bytes(len(chunk))
                got = len(data)
                sha = h.hexdigest()
                if got != size:
                    raise ImportError_("A file changed size while it was being read. Try again.")
                if index.has(sha):
                    return None
                with open(tmp, "xb") as o:
                    o.write(data)
                    o.flush()
                    os.fsync(o.fileno())
            else:
                got = 0
                with open(tmp, "xb") as o:
                    while chunk := f.read(CHUNK):
                        if cancel.is_set():
                            raise Cancelled()
                        o.write(chunk)
                        h.update(chunk)
                        got += len(chunk)
                        on_bytes(len(chunk))
                    o.flush()
                    os.fsync(o.fileno())
                sha = h.hexdigest()
                if got != size:
                    raise ImportError_("A file changed size while it was being read. Try again.")
                if index.has(sha):
                    tmp.unlink()
                    return None
        if tmp.stat().st_size != size or _hash_file(tmp, cancel) != sha:
            raise ImportError_("A copied file didn't match the original. The drive may be failing: check it.")
        with _NAMING:                    # picking a free name and taking it is one step for this server's threads
            final = unique_dest(dest)
            os.rename(tmp, final)
        _fsync_dir(final.parent)
        index.add(sha, size, str(PurePosixPath(rel_for_index).with_name(final.name)), source)
        return final
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _fsync_dir(d: Path) -> None:
    try:
        fd = os.open(d, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def plain_os_error(e: OSError, removed: bool = False, source: str = "sd") -> str:
    import errno
    if removed or e.errno in (errno.EIO, errno.ENODEV, errno.ENXIO, errno.ENOMEDIUM):
        if source == "sftp":
            return "The drive stopped answering. Check its cable, then plug it back in. Photos sorted so far are kept."
        return "The card stopped answering (removed too early, or damaged). Photos copied so far are kept."
    if e.errno == errno.ENOSPC:
        return "The drive is full. Photos copied so far are kept; free up space and try again."
    if e.errno == errno.EROFS:
        return "The drive is read-only, usually after an error. Check it on a computer, then plug it back in."
    if e.errno in (errno.EACCES, errno.EPERM):
        return "The server isn't allowed to write to the drive. See Storage in the setup guide."
    return "Copying failed (" + (os.strerror(e.errno) if e.errno else "unknown error") + "). Photos copied so far are kept."


class Tracker:
    """Progress for one import: counts and bytes, reported through `report` (the hub's update, or the sdcard
    helper's socket), throttled to EMIT_EVERY while copying."""

    def __init__(self, imp: Import, report):
        self.imp, self.report = imp, report
        self._last = 0.0

    def state(self, state: str, **kw):
        self.imp.state = state
        for k, v in kw.items():
            setattr(self.imp, k, v)
        if state in FINAL and self.imp.finished_at is None:
            self.imp.finished_at = utcnow()
        self._last = time.monotonic()
        self.report(self.imp, True)

    def bytes(self, n: int):
        self.imp.bytes_done += n
        self.tick()

    def tick(self, force: bool = False):
        now = time.monotonic()
        if force or now - self._last >= EMIT_EVERY:
            self._last = now
            self.report(self.imp, False)


def copy_tree(src_root: Path, library: Path, camera: str, tracker: Tracker, cancel: threading.Event,
              source: str = "sd", day: str | None = None) -> None:
    """Copy every photo and video under src_root (a mounted card) into library/<camera>/<day>/..., skipping
    content the library already has. Sets the tracker's counts; raises Cancelled, ImportError_ or OSError."""
    imp = tracker.imp
    camera = clean_camera(camera)
    files = find_media(src_root)
    imp.files_total, imp.bytes_total = len(files), sum(n for _, n in files)
    tracker.state("copying")
    index = Index(library)
    day = day or datetime.now().strftime("%Y-%m-%d")
    try:
        for rel, size in files:
            if cancel.is_set():
                raise Cancelled()
            dest = library / camera / day / rel
            before = imp.bytes_done
            new = copy_verified(src_root / rel, dest, size, index, f"{camera}/{day}/{rel}", source, cancel,
                                tracker.bytes)
            imp.bytes_done = before + size
            if new:
                imp.files_done += 1
            else:
                imp.files_skipped += 1
            tracker.tick()
        # every new file was read back and compared already; this last step syncs the folders to the drive
        tracker.state("verifying")
        if (library / camera / day).exists():
            _fsync_dir(library / camera / day)
    finally:
        index.close()


# --------------------------------------------------------------------------- the hub (server side)
class Hub:
    """Import records for the API and live listeners. Thread-safe: updates come from the SFTP thread and the
    sdcard client thread; listeners are asyncio queues on the web server's loop."""

    def __init__(self, connect, ping_every: float = 15.0):
        self._connect = connect                # () -> sqlite connection for this thread
        self._lock = threading.Lock()
        self._live: dict[str, Import] = {}     # active imports, and finished ones not yet stored
        self._rate: dict[str, tuple[float, int, float]] = {}   # id -> (time, bytes, rate) for rate_bps
        self._last_emit: dict[str, tuple[float, str]] = {}
        self._subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
        self.ping_every = ping_every
        self.cancel_handlers: dict[str, object] = {}   # source -> fn(import_id) that stops it
        self.on_done = None                            # fn(Import) after an import ends as done
        self._mark_interrupted()

    def _mark_interrupted(self):
        """Imports that were running when the server stopped can't go on: they end as failed."""
        try:
            con = self._connect()
            with con:
                con.execute("UPDATE imports SET state = 'failed', finished_at = ?, error = ? WHERE state IN "
                            "('detected', 'copying', 'verifying')",
                            (utcnow(), "The server restarted during this import. Files copied before it are kept."))
        except sqlite3.Error:
            log.exception("imports: couldn't tidy up after a restart")

    # ----------------------------------------------------------- updates
    def update(self, imp: Import, force: bool = False) -> None:
        """Record the import's new state; stores it when it changes state, emits at most once a second while it
        copies (always on a state change, or with force)."""
        now = time.monotonic()
        with self._lock:
            prev = self._live.get(imp.id)
            changed_state = prev is None or prev.state != imp.state
            self._live[imp.id] = Import.from_dict(asdict(imp))
            t0, b0, r0 = self._rate.get(imp.id, (now, imp.bytes_done, 0.0))
            if imp.state == "copying" and now - t0 >= 1.0:
                inst = (imp.bytes_done - b0) / (now - t0)
                r0 = inst if not r0 else 0.6 * r0 + 0.4 * inst
                self._rate[imp.id] = (now, imp.bytes_done, r0)
            elif imp.id not in self._rate or imp.state != "copying":
                self._rate[imp.id] = (now, imp.bytes_done, r0 if imp.state == "copying" else 0.0)
            last = self._last_emit.get(imp.id)
            emit = force or changed_state or last is None or now - last[0] >= EMIT_EVERY or imp.state in FINAL
            if emit:
                self._last_emit[imp.id] = (now, imp.state)
            if imp.state in FINAL:
                self._live.pop(imp.id, None)
                self._rate.pop(imp.id, None)
                self._last_emit.pop(imp.id, None)
        if imp.state in FINAL:
            with db.patient():                    # how it ended is always kept, however busy the database is
                self._store(imp)
        elif changed_state:
            self._store(imp)
        if emit:
            self._emit(self.api(imp))
        if imp.state == "done" and changed_state and self.on_done is not None:
            try:
                self.on_done(imp)
            except Exception:
                log.exception("imports: on_done")

    def _store(self, imp: Import) -> None:
        try:
            con = self._connect()
            with con:
                con.execute(
                    "INSERT INTO imports (import_id, source, state, card_label, card_key, camera, files_total, "
                    "files_done, files_skipped, files_failed, bytes_total, bytes_done, started_at, finished_at, "
                    "error, safe_to_remove) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT (import_id) "
                    "DO UPDATE SET state = excluded.state, card_label = excluded.card_label, "
                    "camera = excluded.camera, files_total = excluded.files_total, files_done = excluded.files_done, "
                    "files_skipped = excluded.files_skipped, files_failed = excluded.files_failed, bytes_total = excluded.bytes_total, "
                    "bytes_done = excluded.bytes_done, finished_at = excluded.finished_at, error = excluded.error, "
                    "safe_to_remove = excluded.safe_to_remove",
                    (imp.id, imp.source, imp.state, imp.card_label, imp.card_key, imp.camera, imp.files_total,
                     imp.files_done, imp.files_skipped, imp.files_failed, imp.bytes_total, imp.bytes_done, imp.started_at,
                     imp.finished_at, imp.error, int(imp.safe_to_remove)))
        except sqlite3.Error:
            log.exception("imports: couldn't store %s", imp.id)

    def rate(self, imp_id: str) -> int | None:
        r = self._rate.get(imp_id)
        return int(r[2]) if r and r[2] > 0 else None

    def api(self, imp: Import) -> dict:
        return imp.to_api(self.rate(imp.id))

    # ----------------------------------------------------------- reading
    def get(self, imp_id: str) -> Import | None:
        with self._lock:
            if imp_id in self._live:
                return Import.from_dict(asdict(self._live[imp_id]))
        r = self._connect().execute("SELECT * FROM imports WHERE import_id = ?", (imp_id,)).fetchone()
        return _row(r) if r else None

    def copying(self) -> list[dict]:
        """Every import copying or verifying right now, as the API shows it (for the activity's job list)."""
        with self._lock:
            live = [Import.from_dict(asdict(i)) for i in self._live.values() if i.state in ("copying", "verifying")]
        return [self.api(i) for i in sorted(live, key=lambda i: i.started_at)]

    def active(self) -> Import | None:
        with self._lock:
            live = [i for i in self._live.values() if i.state in ACTIVE]
        if not live:
            return None
        # a copy in progress first, then the newest
        live.sort(key=lambda i: (i.state == "copying", i.started_at), reverse=True)
        return live[0]

    def listing(self) -> dict:
        a = self.active()
        rows = [_row(r) for r in self._connect().execute(
            "SELECT * FROM imports ORDER BY started_at DESC, rowid DESC LIMIT ?", (RECENT,))]
        with self._lock:
            live = {i.id: Import.from_dict(asdict(i)) for i in self._live.values()}
        merged = {i.id: i for i in rows}
        merged.update(live)
        recent = sorted(merged.values(), key=lambda i: i.started_at, reverse=True)[:RECENT]
        return {"active": self.api(a) if a else None, "recent": [self.api(i) for i in recent]}

    def cancel(self, imp_id: str) -> Import | None:
        """Ask the import's owner to stop it. None if there is no such import."""
        imp = self.get(imp_id)
        if imp is None:
            return None
        if imp.state in ACTIVE:
            fn = self.cancel_handlers.get(imp.source)
            if fn is not None:
                fn(imp_id)
        return imp

    # ----------------------------------------------------------- live listeners
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        with self._lock:
            self._subs.append((asyncio.get_running_loop(), q))
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs = [(lp, x) for lp, x in self._subs if x is not q]

    def _emit(self, data: dict) -> None:
        with self._lock:
            subs = list(self._subs)
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(_put, q, data)
            except RuntimeError:          # that loop is closed
                self.unsubscribe(q)


def _put(q: asyncio.Queue, data: dict) -> None:
    if q.full():                          # a slow listener: drop its oldest event, keep the newest
        try:
            q.get_nowait()
        except asyncio.QueueEmpty:
            pass
    q.put_nowait(data)


def _row(r) -> Import:
    return Import(id=r["import_id"], source=r["source"], state=r["state"], card_label=r["card_label"],
                  camera=r["camera"], files_total=r["files_total"], files_done=r["files_done"],
                  files_skipped=r["files_skipped"], files_failed=r["files_failed"] or 0, bytes_total=r["bytes_total"], bytes_done=r["bytes_done"],
                  started_at=r["started_at"], finished_at=r["finished_at"], error=r["error"],
                  safe_to_remove=bool(r["safe_to_remove"]), card_key=r["card_key"])
