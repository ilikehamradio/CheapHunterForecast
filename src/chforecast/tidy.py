"""Tidy the top of a storage: move loose photos into a folder of their own, with the owner's yes.

Photos right at the top of a storage, in dated card dumps there (2026-11-03/) or in a memory card's own folders
there (DCIM/100MEDIA) aren't a camera (sources.TOP): they wait unread until the owner picks their camera
(pipeline.main_waits). When a storage is added, and whenever the owner asks in its Folders & cameras box, a quick
look at its top (scan) counts them. If there are any, Folders & cameras offers to move them into a new folder the
owner names ("Unsorted 2026-12-22"), as a camera the owner picks or creates. The owner can rename or split that
folder later; or leave the photos where they are and pick a camera for the top instead.

The move writes to the owner's storage, so:

- it's only offered where the server may write (the same check as Upload photos: uploads.target, the photo
  library on this server or connected storage that can be written), and only after the owner accepted the
  per-storage write warning (uploads.WRITE_WARNING, the same acceptance as uploads);
- it runs only after the owner's explicit yes, one photo at a time: the original is read (its size and SHA-256),
  copied into the new folder under a name nobody has (a taken name gets IMG_0001~2.JPG: nothing is ever
  overwritten), the copy is read back and compared, and only then is the original deleted;
- only photos (JPEG, what the server reads) at the top level being tidied move: loose photos at the top and the
  photos inside the dated and card folders there. Hidden files and folders (and '_' folders) are left alone, and
  so are videos and other files. Folders emptied by the move are removed if they're empty (never one with
  anything left in it);
- every step is recorded (tidy_jobs, tidy_files) before it's taken, so a crash or restart picks up where it
  stopped (resume): a copy made but not yet checked is checked, and an original is deleted only when its copy is
  there and matches. If it stops partway, every photo is in one place or the other, never lost;
- results stay: each photo the server had read before keeps its record (its path changes, its results and Teach
  labels stay), and the new folder's camera gets them (photosync.move_photos): nothing is checked again. Polls and
  Sync photos with storage leave this storage alone while a move runs (touched), so a listing made meanwhile
  can't undo it.

Admin only (the central guard refuses share keys: access.SHARE_ROUTES lists none of these routes).
"""
from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import re
import secrets
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath

from . import db, folders, photosync, pipeline, uploads
from .sources import CARD_DIR, DATE_DIR, TOP, spec_parts, top_like

log = logging.getLogger(__name__)

SCAN_MAX = 100_000        # photos the quick look counts at most...
SCAN_SECONDS = 120        # ...for at most this long
CHUNK = 256 * 1024
NAME_MAX = 100
DEFAULT_PREFIX = "Unsorted"


VIDEO_EXT = (".mp4", ".avi", ".mov", ".m4v", ".3gp", ".mts", ".m2ts", ".mkv", ".wmv", ".asf", ".mpg", ".mpeg")


def is_photo(name: str) -> bool:
    return not name.startswith(".") and name.lower().endswith((".jpg", ".jpeg"))


def is_video(name: str) -> bool:
    """A trail-cam video: moved along with the photos of the same card dump, never analyzed."""
    return not name.startswith(".") and name.lower().endswith(VIDEO_EXT)


def default_folder(today: date | None = None) -> str:
    return f"{DEFAULT_PREFIX} {(today or date.today()).isoformat()}"


class TidyError(Exception):
    """The move can't start or go on (status for the API, plain words for the owner)."""

    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra


class Gone(Exception):
    """The file isn't there."""


FULL = (errno.ENOSPC, errno.EDQUOT)
STOPPERS = (*FULL, errno.EROFS)      # a local storage that's full or read-only: the move stops (Continue later)


class NoDelete(Exception):
    """The storage let the server copy, but not delete."""


READ_ONLY_MOVE = ("The storage said no: the server isn't allowed to write there. Nothing was lost: every photo is "
                  "in one place or the other. Give its login write access, or pick a camera for the loose photos "
                  "instead.")
NO_DELETE = ("The storage let the server copy photos but not delete them, and moving a photo means deleting the "
             "original once its copy is checked. The photo it stopped on is in the folder and still at the top too. "
             "Give the login permission to delete in this folder and press Continue, or delete the originals "
             "yourself once you've checked the copies.")
FULL_MOVE = "The storage is full. Nothing was lost: every photo is in one place or the other. Free up space and " \
            "press Continue."


def check_folder(name: str) -> str:
    """The new folder's name, as the owner typed it: a plain folder name at the top, never hidden, a date, a card
    folder or something with slashes in it."""
    n = re.sub(r"\s+", " ", str(name or "")).strip()
    if not n or len(n) > NAME_MAX or len(n.encode("utf-8")) > 255:   # storages allow 255 bytes a name
        raise TidyError(422, f"Give the new folder a name (at most {NAME_MAX} letters).")
    if not folders.FOLDER_OK.match(n) or n.startswith((".", "_")) or n in (".", "..") or n.endswith("."):
        raise TidyError(422, "That can't be a folder name: no slashes, and it can't start with a dot or '_'.")
    if top_like(n):
        raise TidyError(422, "That name looks like a date or a memory card's folder (DCIM, 100MEDIA): the server "
                             "would read it as the top of the storage again. Pick another name.")
    return n


# --------------------------------------------------------------------------- the storage, for reading and writing
class LocalStore:
    """A folder on this server (the photo library, or a folder the server reads)."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def _p(self, rel: str) -> Path:
        p = PurePosixPath(rel)
        if p.is_absolute() or ".." in p.parts or not p.parts:
            raise ValueError(f"not a path inside the storage: {rel}")
        return self.root.joinpath(*p.parts)

    def top(self) -> list[tuple[str, bool, int, float | None]]:
        out = []
        with os.scandir(self.root) as it:
            for e in it:
                try:
                    st = e.stat(follow_symlinks=False)
                    out.append((e.name, e.is_dir(follow_symlinks=False), st.st_size, st.st_mtime))
                except OSError:
                    continue
        return out

    def walk(self, d: str) -> list[tuple[str, int, float | None]]:
        out = []
        for dirpath, dirnames, filenames in os.walk(self._p(d)):
            dirnames[:] = sorted(x for x in dirnames if not x.startswith((".", "_")))
            for fn in sorted(filenames):
                full = Path(dirpath) / fn
                try:
                    if full.is_symlink():
                        continue
                    st = full.stat()
                except OSError:
                    continue
                out.append((full.relative_to(self.root).as_posix(), st.st_size, st.st_mtime))
        return out

    def stat(self, rel: str) -> int | None:
        p = self._p(rel)
        try:
            return p.stat().st_size if p.is_file() and not p.is_symlink() else None
        except OSError:
            return None

    def fetch(self, rel: str, tmp: Path) -> tuple[int, str]:
        h, n = hashlib.sha256(), 0
        try:
            src = open(self._p(rel), "rb")
        except FileNotFoundError:
            raise Gone(rel)
        with src, open(tmp, "wb") as out:
            while chunk := src.read(CHUNK):
                h.update(chunk)
                out.write(chunk)
                n += len(chunk)
        return n, h.hexdigest()

    def digest(self, rel: str) -> tuple[int, str] | None:
        p = self._p(rel)
        if not p.is_file():
            return None
        h, n = hashlib.sha256(), 0
        with open(p, "rb") as f:
            try:
                os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)   # read it back from the drive
            except (AttributeError, OSError):
                pass
            while chunk := f.read(CHUNK):
                h.update(chunk)
                n += len(chunk)
        return n, h.hexdigest()

    def put(self, tmp: Path, rel: str) -> None:
        """tmp to rel, never over a file there: a hidden part file in the folder, then a hard link to the name
        (which fails if the name is taken), then the part file goes."""
        dest = self._p(rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(f".{dest.name}.{secrets.token_hex(4)}.chf-part")
        try:
            with open(tmp, "rb") as src, open(part, "xb") as out:
                while chunk := src.read(CHUNK):
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            os.link(part, dest)
        finally:
            part.unlink(missing_ok=True)

    def drop_parts(self, rel: str, older_than: float) -> None:
        """The hidden part files put left for rel when the server was killed in the middle of it (a kill -9 or a
        power cut never runs put's own clean-up). Only rel's own, and only from before older_than (the restart):
        a part file being written now, by a card import say, is left alone."""
        dest = self._p(rel)
        try:
            with os.scandir(dest.parent) as it:
                for e in it:
                    if (e.name.startswith(f".{dest.name}.") and e.name.endswith(".chf-part")
                            and e.is_file(follow_symlinks=False) and e.stat(follow_symlinks=False).st_mtime
                            < older_than):
                        Path(e.path).unlink(missing_ok=True)
        except FileNotFoundError:
            pass

    def delete(self, rel: str) -> None:
        self._p(rel).unlink()

    def move(self, rel: str, to: str) -> None:
        """Rename inside the storage. to: a name nobody has (the caller makes it up)."""
        os.rename(self._p(rel), self._p(to))

    def rmdir(self, rel: str) -> None:
        try:
            self._p(rel).rmdir()              # only an empty folder
        except OSError:
            pass


class RcloneStore:
    """Connected storage, through rclone (uploads.Uploads._run: the server's rclone.conf, secrets scrubbed)."""

    def __init__(self, remote: str, run, tmp_dir: Path):
        name, _, folder = remote.partition(":")
        self.base = f"{name}:{folder.rstrip('/')}" if folder.strip("/") else f"{name}:{folder}"
        self.run, self.tmp_dir = run, tmp_dir

    def _r(self, rel: str) -> str:
        p = PurePosixPath(rel)
        if p.is_absolute() or ".." in p.parts or not p.parts:
            raise ValueError(f"not a path inside the storage: {rel}")
        if not rel:
            return self.base
        return self.base + rel if self.base.endswith((":", "/")) else f"{self.base}/{rel}"

    @staticmethod
    def _missing(e: Exception) -> bool:
        t = str(e).lower()
        return "not found" in t or "doesn't exist" in t or "does not exist" in t or "no such file" in t

    @staticmethod
    def _mtime(i: dict) -> float | None:
        try:
            return datetime.fromisoformat(i["ModTime"].replace("Z", "+00:00")).timestamp()
        except (KeyError, ValueError, AttributeError):
            return None

    def top(self):
        items = json.loads(self.run("lsjson", "--max-depth", "1", "--no-mimetype", *uploads.connect.NET_FLAGS,
                                    self.base, timeout=300) or "[]")
        return [(i.get("Name", ""), bool(i.get("IsDir")), int(i.get("Size") or 0), self._mtime(i)) for i in items]

    def walk(self, d: str):
        try:
            items = json.loads(self.run("lsjson", "-R", "--files-only", "--no-mimetype", *uploads.connect.NET_FLAGS,
                                        self._r(d), timeout=900) or "[]")
        except uploads.WriteError as e:
            if self._missing(e):
                return []
            raise
        out = []
        for i in items:
            p = i.get("Path", "")
            if any(part.startswith((".", "_")) for part in PurePosixPath(p).parts[:-1]):
                continue
            out.append((f"{d}/{p}", int(i.get("Size") or 0), self._mtime(i)))
        return sorted(out)

    def stat(self, rel: str) -> int | None:
        try:
            st = json.loads(self.run("lsjson", "--stat", "--no-mimetype", "--no-modtime", *uploads.connect.NET_FLAGS,
                                     self._r(rel)) or "{}")
        except uploads.WriteError as e:
            if self._missing(e):
                return None
            raise
        if not isinstance(st, dict) or st.get("IsDir"):
            return None
        return int(st.get("Size", -1))

    def fetch(self, rel: str, tmp: Path) -> tuple[int, str]:
        try:
            self.run("copyto", *uploads.connect.NET_FLAGS, self._r(rel), str(tmp), timeout=1800)
        except uploads.WriteError as e:
            if self._missing(e):
                raise Gone(rel)
            raise
        if not tmp.is_file():
            raise Gone(rel)
        return tmp.stat().st_size, _hash(tmp)

    def digest(self, rel: str) -> tuple[int, str] | None:
        if self.stat(rel) is None:
            return None
        tmp = self.tmp_dir / f".check-{secrets.token_hex(8)}"
        try:
            return self.fetch(rel, tmp)
        except Gone:
            return None
        finally:
            tmp.unlink(missing_ok=True)

    def put(self, tmp: Path, rel: str) -> None:
        # --ignore-existing: a file already at that name (someone else's) is never touched
        self.run("copyto", "--ignore-existing", *uploads.connect.NET_FLAGS, str(tmp), self._r(rel), timeout=1800)

    def delete(self, rel: str) -> None:
        self.run("deletefile", *uploads.connect.NET_FLAGS, self._r(rel))

    def move(self, rel: str, to: str) -> None:
        self.run("moveto", *uploads.connect.NET_FLAGS, self._r(rel), self._r(to), timeout=1800)

    def rmdir(self, rel: str) -> None:
        try:
            self.run("rmdir", *uploads.connect.NET_FLAGS, self._r(rel))     # only an empty folder
        except uploads.WriteError:
            pass


def _hash(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------- the quick look
def scan(store, max_files: int = SCAN_MAX, seconds: float = SCAN_SECONDS) -> dict:
    """What's at the top of a storage that isn't in a camera folder: loose photos, dated folders and a memory
    card's folders (DCIM/100MEDIA), their photos (path -> size), the other files there, and the photos' dates (by
    file date). Hidden files and folders are left out."""
    t0 = time.monotonic()
    loose, dated, card, files, others, cut, videos = 0, [], [], {}, 0, False, 0
    stamps = []
    for name, is_dir, size, mtime in sorted(store.top()):
        if name.startswith((".", "_")):
            continue
        if not is_dir:
            if is_photo(name):
                loose += 1
                files[name] = size
                stamps.append(mtime)
            elif is_video(name):
                videos += 1
                files[name] = size
            else:
                others += 1 if not name.startswith(".") else 0
            continue
        if DATE_DIR.match(name):
            dated.append(name)
        elif CARD_DIR.match(name):
            card.append(name)
    for d in dated + card:
        if len(files) >= max_files or time.monotonic() - t0 > seconds:
            cut = True
            break
        for rel, size, mtime in store.walk(d):
            name = PurePosixPath(rel).name
            if name.startswith("."):
                continue
            if is_photo(name):
                files[rel] = size
                stamps.append(mtime)
            elif is_video(name):
                videos += 1
                files[rel] = size
            else:
                others += 1
    stamps = [x for x in stamps if x]
    day = lambda x: datetime.fromtimestamp(x, timezone.utc).date().isoformat()
    return {"photos": len(files) - videos, "videos": videos, "bytes": sum(files.values()), "loose": loose, "dated": dated, "card": card,
            "other_files": others, "first": day(min(stamps)) if stamps else None,
            "last": day(max(stamps)) if stamps else None, "cut": cut, "files": files}


def public_scan(sc: dict | None) -> dict | None:
    if sc is None:
        return None
    return {k: v for k, v in sc.items() if k != "files"}


# --------------------------------------------------------------------------- the jobs
class Tidy:
    """The quick looks (in memory, per storage) and the one move that runs at a time (in the database)."""

    def __init__(self, service):
        self.service = service
        self._lock = threading.Lock()
        self._scans: dict[int, dict] = {}
        self._scanning: dict[int, threading.Thread] = {}
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._shutdown = threading.Event()       # the server stops: the move goes on at the next start
        self._touched: dict[int, float] = {}
        self._running: int | None = None          # the storage a move runs on
        self._starting = threading.Lock()         # one start or continue at a time (a double-clicked Move)
        self._started = time.time()               # part files from before this are a killed server's

    @property
    def s(self):
        return self.service.settings

    def tmp_dir(self) -> Path:
        d = Path(self.s.data_dir) / "tidy-tmp"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _clear_tmp(self):
        """The copies a killed server left in its own folder (one move runs at a time, so none is in use now)."""
        for f in self.tmp_dir().glob(".tidy-*"):
            try:
                if f.stat().st_mtime < self._started:
                    f.unlink(missing_ok=True)
            except OSError:
                pass

    # ----------------------------------------------------------- where it reads and writes
    def read_store(self, sid: int):
        spec = self.service.spec_for(sid)
        parts = spec_parts(spec)
        if parts is None:
            raise TidyError(409, "That storage can't be looked at right now.")
        if parts[0] == "local":
            return LocalStore(Path(parts[1]))
        name, _, folder = spec[len("rclone:"):].partition(":")
        return RcloneStore(f"{name}:{folder}", self.service.uploads._run, self.tmp_dir())

    def write_target(self, sid: int):
        t = self.service.uploads.target(sid)
        if t.kind is None or t.becomes_source:
            return t, None
        if t.kind == "library":
            return t, LocalStore(t.library)
        return t, RcloneStore(t.remote, self.service.uploads._run, self.tmp_dir())

    # ----------------------------------------------------------- polls and syncs leave a storage alone meanwhile
    def touched(self, sid: int, since: float) -> bool:
        """A move runs on storage sid, or one moved photos there after `since` (time.monotonic()): a listing made
        from then on mustn't be applied."""
        with self._lock:
            return self._running == sid or self._touched.get(sid, -1.0) >= since

    def running(self) -> int | None:
        """The storage a move runs on now, or None."""
        with self._lock:
            return self._running

    def _touch(self, sid: int):
        with self._lock:
            self._touched[sid] = time.monotonic()

    # ----------------------------------------------------------- the quick look
    def scan(self, sid: int, wait: bool = True) -> dict | None:
        """Look at the top of storage sid now (wait), or start looking in the background."""
        with self._lock:
            th = self._scanning.get(sid)
            if th is None or not th.is_alive():
                th = self._scanning[sid] = threading.Thread(target=self._scan, args=(sid,), name="tidy-scan",
                                                            daemon=True)
                th.start()
        if wait:
            th.join(SCAN_SECONDS + 60)
        with self._lock:
            return self._scans.get(sid)

    def _scan(self, sid: int):
        try:
            sc = scan(self.read_store(sid))
            sc["error"] = None
        except Exception as e:                      # offline, paused: said in plain words, nothing else happens
            log.warning("tidy: couldn't look at the top of storage %s: %s", sid, str(e)[:300])
            sc = {"photos": 0, "error": "Couldn't look at the top of this storage just now: " + str(e)[:300],
                  "files": {}}
        sc["scanned_at"] = db.now_local(self.s.zone)
        with self._lock:
            self._scans[sid] = sc
        self.service.folders.forget(sid)

    def scanned(self, sid: int) -> dict | None:
        with self._lock:
            return self._scans.get(sid)

    def forget(self, sid: int):
        with self._lock:
            self._scans.pop(sid, None)

    def scanning(self, sid: int) -> bool:
        with self._lock:
            th = self._scanning.get(sid)
            return th is not None and th.is_alive()

    # ----------------------------------------------------------- what Folders & cameras shows
    def dismissed(self, con, sid: int) -> bool:
        return db.get_meta(con, f"tidy_dismissed:{sid}") is not None

    def dismiss(self, sid: int, on: bool = True):
        with self.service.writer() as con:
            if on:
                con.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                            (f"tidy_dismissed:{sid}", db.now_local(self.s.zone)))
            else:
                con.execute("DELETE FROM meta WHERE key = ?", (f"tidy_dismissed:{sid}",))
        self.service.folders.forget(sid)

    def job(self, con, sid: int | None = None, job_id: int | None = None) -> dict | None:
        """The latest move on storage sid (or this one), with its counts."""
        if job_id is not None:
            r = con.execute("SELECT * FROM tidy_jobs WHERE job_id = ?", (job_id,)).fetchone()
        else:
            r = con.execute("SELECT * FROM tidy_jobs WHERE source_id = ? ORDER BY job_id DESC LIMIT 1",
                            (sid,)).fetchone()
        if r is None:
            return None
        n = {k: 0 for k in ("todo", "copying", "done", "skipped", "failed")}
        b = {k: 0 for k in n}
        for st, c, size in con.execute("SELECT state, count(*), coalesce(sum(size), 0) FROM tidy_files WHERE "
                                       "job_id = ? GROUP BY state", (r["job_id"],)):
            n[st], b[st] = c, size
        vids = {k: 0 for k in n}
        for st, src in con.execute("SELECT state, src FROM tidy_files WHERE job_id = ?", (r["job_id"],)):
            if is_video(PurePosixPath(src).name):
                vids[st] += 1
        fails = [{"path": x[0], "error": x[1]} for x in con.execute(
            "SELECT src, error FROM tidy_files WHERE job_id = ? AND state = 'failed' ORDER BY src LIMIT 20",
            (r["job_id"],))]
        return {"id": r["job_id"], "storage": r["source_id"], "folder": r["folder"], "camera": r["camera"],
                "state": r["state"], "error": r["error"], "created_at": r["created_at"],
                "finished_at": r["finished_at"], "total": sum(n.values()), "done": n["done"],
                "skipped": n["skipped"], "failed": n["failed"], "left": n["todo"] + n["copying"],
                "bytes_total": sum(b.values()), "bytes_done": b["done"] + b["skipped"] + b["failed"],
                "videos": sum(vids.values()), "videos_done": vids["done"], "failures": fails}

    def brief(self, con, sid: int, top_there: bool, waits: bool) -> dict:
        """For the storage's box in Folders & cameras: whether to show the offer, and the move's progress."""
        j = self.job(con, sid)
        sc = self.scanned(sid)
        if sc is None and top_there and waits and j is None and not self.scanning(sid):
            self.scan(sid, wait=False)               # a storage added: the quick look runs once by itself
        try:
            tg, store = self.write_target(sid)
        except Exception:
            tg, store = None, None
        return {"scan": public_scan(sc), "scanning": self.scanning(sid), "dismissed": self.dismissed(con, sid),
                "writable": store is not None, "problem": None if store is not None else _read_only_words(tg),
                "accepted": bool(tg and tg.key and uploads.ack_ok(con, tg.key)),
                "warning": None if store is None or uploads.ack_ok(con, tg.key) else uploads.warning_for(tg.where, tg.kind),
                "default_folder": default_folder(),
                "job": j if j and (j["state"] in ("running", "stopped", "failed") or not j["finished_at"]
                                   or j["finished_at"] >= _recent()) else None}

    def offer(self, sid: int) -> dict:
        """Everything the offer step needs: the quick look, where the move would write and whether it may, the
        write warning when it isn't accepted yet, the cameras, and the move running or last made."""
        con = self.service.reader()
        if sid not in self.service.storages.srcs:
            raise TidyError(404, "That storage isn't read now.")
        t, store = self.write_target(sid)
        acked = t.key is not None and uploads.ack_ok(con, t.key)
        return {"storage": sid, "scan": public_scan(self.scanned(sid)), "scanning": self.scanning(sid),
                "writable": store is not None, "problem": None if store is not None else _read_only_words(t),
                "where": t.where, "accepted": acked,
                "warning": None if acked or store is None else uploads.warning_for(t.where, t.kind),
                "default_folder": default_folder(), "cameras": photosync.camera_list(con),
                "job": self.job(con, sid), "dismissed": self.dismissed(con, sid)}

    # ----------------------------------------------------------- the move
    def start(self, sid: int, folder: str, camera: str | None, new_name: str | None, warning,
              existing: bool = False) -> dict:
        """The owner's yes: move the loose photos and videos at the top into `folder`: a new folder (with the
        camera picked, or a new one), or with existing, a camera folder that's there (they join its camera)."""
        folder = check_folder(folder) if not existing else re.sub(r"\s+", " ", str(folder or "")).strip()
        if sid not in self.service.storages.srcs:
            raise TidyError(404, "That storage isn't read now.")
        if not self._starting.acquire(blocking=False):
            raise TidyError(409, "Photos are being moved already. Wait until that's done.")
        try:
            return self._start(sid, folder, camera, new_name, warning, existing)
        finally:
            self._starting.release()

    def _start(self, sid, folder, camera, new_name, warning, existing) -> dict:
        with self._lock:
            if self._running is not None:
                raise TidyError(409, "Photos are being moved already. Wait until that's done.")
        con = self.service.reader()
        if con.execute("SELECT 1 FROM tidy_jobs WHERE state IN ('running', 'stopped')").fetchone():
            raise TidyError(409, "A move that was stopped partway isn't finished yet: continue it first.")
        t, store = self.write_target(sid)
        if store is None:
            raise TidyError(409, _read_only_words(t), read_only=True)
        with self.service.writer() as w:
            if not uploads.ack_ok(w, t.key):
                if not uploads.accepted(warning):
                    raise TidyError(409, uploads.NEEDS_ACK, needs_ack=True, warning=uploads.warning_for(t.where, t.kind))
                uploads.record_ack(w, t.key, uploads.utcnow())
        try:
            items = store.top()
            tops = {n.lower(): n for n, is_dir, _, _ in items if is_dir}
            names = {n.lower() for n, _, _, _ in items}
            sc = scan(store)
        except Exception as e:
            raise TidyError(409, "Couldn't look at the top of this storage: " + str(e)[:300])
        if existing:
            there = tops.get(folder.lower())
            if there is None or there.startswith((".", "_")) or top_like(there):
                raise TidyError(409, f"There's no camera folder named “{folder}” at the top of this storage now. "
                                     "Reload the page.")
            folder = there
            if folder in pipeline.unread_folders(con, sid):
                raise TidyError(409, f"The folder “{folder}” isn't read (it's unchecked in Folders and cameras): check "
                                     "it and save first, or pick another folder.")
        elif folder.lower() in names:
            raise TidyError(409, f"There's already a folder named “{folder}” at the top of this storage. Pick it "
                                 "from the folders that are there, or give the new folder another name.")
        if not sc["files"]:
            raise TidyError(409, "There are no loose photos or videos at the top of this storage now.")
        lock = self.service.sync_lock()
        if not lock.acquire(timeout=30):
            raise TidyError(503, "The server is busy changing its photos (a sync or a storage change). Try again "
                                 "in a minute.")
        try:
            with self.service.writer() as w:
                if not existing:
                    try:
                        folders.save(w, self.s, [{"storage": sid, "folder": folder, "read": True, "camera":
                                                  camera or None, "new_name": (new_name or "").strip() or None}])
                    except folders.FolderError as e:
                        raise TidyError(409, str(e))
                cam = pipeline.camera_for(f"{folder}/x.jpg", pipeline.folder_map(w, sid))
                pipeline.ensure_camera(w, cam, self.s)
                jid = w.execute("INSERT INTO tidy_jobs (source_id, folder, camera, target, state, created_at) VALUES "
                                "(?, ?, ?, ?, 'running', ?)", (sid, folder, cam, t.key,
                                                               db.now_local(self.s.zone))).lastrowid
                w.executemany("INSERT INTO tidy_files (job_id, src, size) VALUES (?, ?, ?)",
                              [(jid, p, n) for p, n in sorted(sc["files"].items())])
                w.execute("DELETE FROM meta WHERE key = ?", (f"tidy_dismissed:{sid}",))
        finally:
            lock.release()
        log.info("tidy: moving %d loose files at the top of storage %s into %s folder", len(sc["files"]), sid,
                 "an existing" if existing else "a new")
        self._go(jid, sid)
        return self.job(self.service.reader(), job_id=jid)

    def stop(self, sid: int) -> dict | None:
        """Stop after the photo being moved now. Every photo is in one place or the other. Only a move on this
        storage: Stop in another storage's box leaves it running."""
        with self._lock:
            if self._running != sid:
                th = None
            else:
                self._stop.set()
                th = self._thread
        if th is not None:
            th.join(120)
        return self.job(self.service.reader(), sid)

    def resume(self, sid: int, warning=None) -> dict:
        if not self._starting.acquire(blocking=False):
            raise TidyError(409, "Photos are being moved already. Wait until that's done.")
        try:
            with self._lock:
                if self._running is not None:
                    raise TidyError(409, "Photos are being moved already. Wait until that's done.")
            return self._resume(sid, warning)
        finally:
            self._starting.release()

    def _resume(self, sid: int, warning=None) -> dict:
        con = self.service.reader()
        r = con.execute("SELECT job_id, target FROM tidy_jobs WHERE source_id = ? AND state IN ('running', "
                        "'stopped', 'failed') ORDER BY job_id DESC LIMIT 1", (sid,)).fetchone()
        if r is None:
            raise TidyError(404, "There's no move to continue on this storage.")
        t, store = self.write_target(sid)
        if store is None:
            raise TidyError(409, _read_only_words(t), read_only=True)
        if not uploads.ack_ok(con, t.key):
            if not uploads.accepted(warning):
                raise TidyError(409, uploads.NEEDS_ACK, needs_ack=True, warning=uploads.warning_for(t.where, t.kind))
            with self.service.writer() as w:
                uploads.record_ack(w, t.key, uploads.utcnow())
        with self.service.writer() as w:
            w.execute("UPDATE tidy_jobs SET state = 'running', error = NULL, finished_at = NULL WHERE job_id = ?",
                      (r[0],))
            w.execute("UPDATE tidy_files SET state = 'todo', error = NULL WHERE job_id = ? AND state = 'failed'",
                      (r[0],))
        self._go(r[0], sid)
        return self.job(self.service.reader(), job_id=r[0])

    def resume_all(self):
        """At start: a move that was running when the server stopped goes on (its write warning still accepted
        and the storage still writable; else it waits, stopped, for the owner)."""
        con = self.service.reader()
        for jid, sid, key in con.execute("SELECT job_id, source_id, target FROM tidy_jobs WHERE state = 'running' "
                                         "ORDER BY job_id").fetchall():
            t, store = self.write_target(sid) if sid in self.service.storages.srcs else (None, None)
            if store is None or t.key != key or not uploads.ack_ok(con, key):
                with self.service.writer() as w:
                    w.execute("UPDATE tidy_jobs SET state = 'stopped', error = ? WHERE job_id = ?",
                              ("The server restarted and can't write to this storage right now. Continue the move "
                               "when it can.", jid))
                continue
            log.info("tidy: a move on storage %s was running when the server stopped: it goes on", sid)
            self._go(jid, sid)
            return

    def stop_soon(self):
        """The server stops: the photo being moved now is finished, the job stays 'running' for resume_all."""
        self._shutdown.set()
        th = self._thread
        if th is not None:
            th.join(30)

    def wait(self, timeout: float | None = None):
        th = self._thread
        if th is not None:
            th.join(timeout)

    def _go(self, jid: int, sid: int):
        with self._lock:
            if self._running is not None:
                raise TidyError(409, "Photos are being moved already. Wait until that's done.")
            self._running = sid
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, args=(jid, sid), name="tidy", daemon=True)
            self._thread.start()

    def _set_job(self, jid: int, **kw):
        cols = ", ".join(f"{k} = ?" for k in kw)
        with self.service.writer() as w:
            w.execute(f"UPDATE tidy_jobs SET {cols} WHERE job_id = ?", (*kw.values(), jid))

    def _run(self, jid: int, sid: int):
        try:
            t, store = self.write_target(sid)
            if store is None:
                self._set_job(jid, state="failed", error=_read_only_words(t))
                return
            job = self.service.reader().execute("SELECT * FROM tidy_jobs WHERE job_id = ?", (jid,)).fetchone()
            self._clear_tmp()
            while True:
                if self._shutdown.is_set():
                    return
                if self._stop.is_set():
                    self._set_job(jid, state="stopped", error=None)
                    return
                f = self.service.reader().execute(
                    "SELECT * FROM tidy_files WHERE job_id = ? AND state IN ('copying', 'todo') ORDER BY "
                    "state = 'todo', src LIMIT 1", (jid,)).fetchone()
                if f is None:
                    break
                self._touch(sid)
                try:
                    self.move_one(job, store, dict(f))
                except NoDelete as e:
                    log.warning("tidy: the storage wouldn't delete an original: %s", str(e)[:300])
                    self._set_job(jid, state="failed", error=NO_DELETE)
                    return
                except PermissionError:
                    self._set_job(jid, state="failed", error=READ_ONLY_MOVE)
                    return
                except uploads.WriteError as e:
                    kind = uploads.write_problem(str(e))
                    log.warning("tidy: the storage said: %s", str(e)[:300])
                    if kind:
                        self._set_job(jid, state="failed", error=READ_ONLY_MOVE if kind == "read_only" else FULL_MOVE)
                        return
                    self._file(jid, f["src"], state="failed", error="Couldn't move it: " + uploads.connect.friendly(
                        str(e))[:300] + " It's still where it was.")
                except Exception as e:                    # one photo: noted, the others go on; nothing is lost
                    if isinstance(e, OSError) and e.errno in STOPPERS:     # full or read-only: stop, Continue later
                        log.warning("tidy: the storage said: %s", e)
                        self._set_job(jid, state="failed", error=FULL_MOVE if e.errno in FULL else READ_ONLY_MOVE)
                        return
                    log.warning("tidy: couldn't move %s: %s", f["src"], str(e)[:300])
                    self._file(jid, f["src"], state="failed", error="Couldn't move it (" + str(e)[:200] +
                               "). It's still where it was.")
                self._touch(sid)
            self._finish(job, store)
        except Exception:
            log.exception("tidy: the move stopped on an unexpected error")
            self._set_job(jid, state="failed", error="The move stopped on an unexpected error (see the server "
                                                     "log). Every photo is still in one place or the other.")
        finally:
            self._touch(sid)
            with self._lock:
                self._running = None
            self.forget(sid)
            if not self._shutdown.is_set():
                self._scan(sid)                     # what's left at the top (videos, hidden files: no photos)
            self.service.folders.forget(sid)

    def _file(self, jid: int, src: str, **kw):
        cols = ", ".join(f"{k} = ?" for k in kw)
        with self.service.writer() as w:
            w.execute(f"UPDATE tidy_files SET {cols} WHERE job_id = ? AND src = ?", (*kw.values(), jid, src))

    def _free(self, store, folder: str, src: str) -> str:
        dest = f"{folder}/{src}"
        if store.stat(dest) is None:
            return dest
        p = PurePosixPath(dest)
        for i in range(2, 1000):
            c = str(p.with_name(f"{p.stem}~{i}{p.suffix}"))
            if store.stat(c) is None:
                return c
        raise RuntimeError("too many files with the same name")

    def move_one(self, job, store, f: dict) -> str:
        """One photo: copy, check, then delete the original. Resumes a photo whose copy was started (copying).
        Returns its state afterward."""
        jid, sid, src = job["job_id"], job["source_id"], f["src"]
        if f["state"] == "copying" and f["dest"]:
            drop = getattr(store, "drop_parts", None)      # a server killed inside put left its part file
            if drop is not None:
                drop(f["dest"], older_than=self._started)
            d = store.digest(f["dest"])
            if d is not None and d == (f["size"], f["sha256"]):
                if store.stat(src) is not None:
                    if store.digest(src) != (f["size"], f["sha256"]):
                        self._file(jid, src, state="failed", error="The original changed while it was being moved. "
                                   "Both are kept: the original where it was, the copy in the new folder.")
                        return "failed"
                    self._delete(store, src)
                return self._done(job, f, f["dest"])
            if d is None and store.stat(src) is None:
                self._file(jid, src, state="failed", error="Neither the original nor its copy can be found now.")
                return "failed"
            # no copy yet (or a file there that isn't this photo, left alone): copy again, to a free name
        if store.stat(src) is None:
            self._file(jid, src, state="skipped", error="It isn't there any more.")
            return "skipped"
        tmp = self.tmp_dir() / f".tidy-{secrets.token_hex(8)}"
        try:
            try:
                size, sha = store.fetch(src, tmp)
            except Gone:
                self._file(jid, src, state="skipped", error="It isn't there any more.")
                return "skipped"
            dest = self._free(store, job["folder"], src)
            self._file(jid, src, dest=dest, size=size, sha256=sha, state="copying")   # recorded before it's made
            store.put(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)
        if store.digest(dest) != (size, sha):
            self._file(jid, src, state="failed", error="The copy didn't match the original, so the original was "
                       "kept where it was.")
            return "failed"
        self._delete(store, src)
        return self._done(job, {**f, "size": size, "sha256": sha}, dest)

    @staticmethod
    def _delete(store, src: str):
        try:
            store.delete(src)
        except uploads.WriteError as e:
            if uploads.write_problem(str(e)) == "read_only":
                raise NoDelete(str(e))
            raise
        except PermissionError as e:
            raise NoDelete(str(e))

    def _done(self, job, f: dict, dest: str) -> str:
        """The original is gone and its checked copy is at dest: the server's record follows it (results kept)."""
        sid = job["source_id"]
        with self.service.writer() as w:
            w.execute("UPDATE tidy_files SET state = 'done', dest = ?, error = NULL WHERE job_id = ? AND src = ?",
                      (dest, job["job_id"], f["src"]))
            if not w.execute("SELECT 1 FROM photos WHERE source_id = ? AND path = ?", (sid, dest)).fetchone():
                w.execute("UPDATE photos SET path = ?, size = ? WHERE source_id = ? AND path = ?",
                          (dest, f["size"], sid, f["src"]))
                w.execute("UPDATE uploaded_files SET path = ? WHERE source_id = ? AND path = ?", (dest, sid, f["src"]))
        return "done"

    def _finish(self, job, store):
        """Every photo moved (or noted): emptied folders go, and photos the server had read go to the new folder's
        camera with their results. Nothing is checked again."""
        jid, sid, folder, cam = job["job_id"], job["source_id"], job["folder"], job["camera"]
        con = self.service.reader()
        dirs = set()
        for (src,) in con.execute("SELECT src FROM tidy_files WHERE job_id = ? AND state = 'done'", (jid,)):
            p = PurePosixPath(src).parent
            while str(p) not in (".", ""):
                dirs.add(str(p))
                p = p.parent
        for d in sorted(dirs, key=lambda x: (-x.count("/"), x)):
            if top_like(d.split("/")[0]):
                store.rmdir(d)
        moved = 0
        lock = self.service.sync_lock()
        with lock:
            with self.service.writer() as w:
                dests = {r[0] for r in w.execute("SELECT dest FROM tidy_files WHERE job_id = ? AND state = 'done'",
                                                 (jid,))}           # only what this move brought in
                rows = [r for r in w.execute("SELECT photo_id, path, camera, cam_time FROM photos WHERE source_id = ?",
                                             (sid,)) if r["path"] in dests and r["camera"] != cam]
                if rows:
                    pipeline.ensure_camera(w, cam, self.s)
                    photosync.move_photos(w, self.s, [(r, cam) for r in rows])
                    photosync.drop_empty_cameras(w, {cam}, only={r["camera"] for r in rows})
                    moved = len(rows)
                w.execute("UPDATE tidy_jobs SET state = 'done', error = NULL, finished_at = ? WHERE job_id = ?",
                          (db.now_local(self.s.zone), jid))
        j = self.job(self.service.reader(), job_id=jid)
        log.info("tidy: storage %s: %d photos moved into the new folder (%d skipped, %d not moved); %d the server "
                 "had read keep their results", sid, j["done"], j["skipped"], j["failed"], moved)
        if moved:
            self.service.request_recount()
        self.service.request_forecast()
        self.service.poll_soon()


def _recent() -> str:
    """Moves that finished in the last day still show their result in Folders & cameras."""
    from datetime import timedelta
    return (datetime.now() - timedelta(days=1)).isoformat(timespec="seconds")


def _read_only_words(t) -> str:
    tail = "Pick the camera they're from instead, and they're read where they are."
    if t is None or not t.problem:
        return "The server can't write to this storage, so it can't move these photos. " + tail
    why = re.split(r",? so uploads can.t be saved there", t.problem)[0].rstrip(".,")
    return f"{why}, so the server can't move these photos. {tail}"
