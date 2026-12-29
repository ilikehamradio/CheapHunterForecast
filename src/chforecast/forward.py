"""SD-card and SFTP-inbox imports go to the default storage (storages.py), not to the server's own disk.

The SD-card helper and the SFTP inbox copy into storage.import_dir: the photo library when that IS the default
storage (nothing more to do: it's read like any storage), otherwise the staging folder on the server's disk. From
there each file is sent on to the default storage (an S3 bucket, an offsite SFTP server, the NAS...), into
<camera's folder>/<date>/<name>, exactly as if someone had copied it there by hand:

1. `rclone copyto --ignore-existing` (never overwrites: a name that's taken gets the next free one, IMG_0001~2.JPG;
   the same name and size already there counts as there);
2. the copy is checked on the storage (its size, read back with rclone);
3. only then the staged file is deleted, and the photo is queued for that storage (it would be found at the next
   look anyway, as the same storage, path and size).

When the default storage can't take writes (a read-only key or sign-in, a folder mounted read-only), isn't
answering, or its write warning (uploads.WRITE_WARNING, once per storage) isn't accepted yet, the files stay staged,
Status says why in plain words, and it's tried again at every look for new photos (POLL_MINUTES) and after every
import. A photo is never deleted before its copy is verified, so none is lost.

Only the owner's own storage is written to, through the same connections and the same rules as Upload photos.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
from pathlib import Path, PurePosixPath

from . import connect, imports, pipeline, storage, uploads
from .sources import Entry, wanted

log = logging.getLogger(__name__)

NOT_WRITABLE = ("{n} imported photos wait on this server: the default storage ({where}) can't take writes. "
                "Pick a default storage that can (Settings → Photos & storage → Folders and cameras), or give its login write "
                "access. Nothing is lost.")
NEEDS_ACK = ("{n} imported photos wait on this server: accept the warning about the server writing to {where} "
             "first (Settings → Upload photos). Nothing is lost.")
DOWN = ("{n} imported photos wait on this server: the default storage ({where}) isn't answering. They're sent as "
        "soon as it answers again. Nothing is lost.")
FAILED = ("{n} imported photos wait on this server: sending them to {where} failed ({why}). Tried again at the next "
          "look for new photos. Nothing is lost.")


class Forwarder:
    def __init__(self, service):
        self.service = service
        self._lock = threading.Lock()
        self.state = {"waiting": 0, "problem": None, "sent": 0, "where": None}

    @property
    def s(self):
        return self.service.settings

    def staged(self) -> list[tuple[Path, str, int]]:
        """(file, path relative to the staging folder, size) of everything waiting, oldest folders first. Hidden
        files (the import index, half-copied .part files) stay."""
        root = storage.staging_dir(self.s)
        out = []
        if not root.is_dir():
            return out
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            for fn in sorted(filenames):
                if fn.startswith(".") or fn.endswith(".part"):
                    continue
                f = Path(dirpath) / fn
                try:
                    out.append((f, f.relative_to(root).as_posix(), f.stat().st_size))
                except OSError:
                    continue
        return out

    def status(self) -> dict:
        return dict(self.state)

    def run_once(self) -> dict:
        """Send what's staged to the default storage. Safe to call any time; one run at a time."""
        if not self._lock.acquire(blocking=False):
            return self.status()
        try:
            self._run()
        except Exception:
            log.exception("imports: sending staged photos to the default storage failed")
        finally:
            self._lock.release()
        return self.status()

    def _run(self):
        files = self.staged()
        if not files:
            self.state.update(waiting=0, problem=None)
            return
        s, svc = self.s, self.service
        t = uploads.target(s)
        self.state["where"] = t.where
        n = len(files)
        if t.kind == "library":                   # the library is the default now: they move in, and are read there
            self._into_library(files, t.library)
            return
        if t.kind is None:
            return self._wait(n, NOT_WRITABLE.format(n=n, where=t.where or "not set"))
        if svc.storages.default in svc.storages.down:
            return self._wait(n, DOWN.format(n=n, where=t.where))
        if not uploads.ack_ok(svc.reader(), t.key):
            return self._wait(n, NEEDS_ACK.format(n=n, where=t.where))
        listings: dict[str, dict[str, int]] = {}
        sent = 0
        for f, rel, size in files:
            try:
                dest = self._send(t, f, rel, size, listings)
            except uploads.WriteError as e:
                why = connect.friendly(str(e))
                log.warning("imports: couldn't send %s to the default storage: %s", rel, why[:300])
                left = len(self.staged())
                return self._wait(left, FAILED.format(n=left, where=t.where, why=why[:200]))
            f.unlink(missing_ok=True)
            sent += 1
            if dest and wanted(dest, set()):
                with svc.writer() as con:
                    pipeline.queue_entries(con, [Entry(dest, size)], s, sid=svc.storages.default)
        self._tidy()
        self.state.update(waiting=0, problem=None, sent=self.state["sent"] + sent)
        if sent:
            log.info("imports: %d photos and videos sent to %s", sent, t.where)
            svc.wake()

    def _wait(self, n: int, msg: str):
        if self.state.get("problem") != msg:
            log.warning("imports: %s", msg)
        self.state.update(waiting=n, problem=msg)

    def _dest_rel(self, rel: str) -> str:
        """The staged path on the default storage: its top folder is the camera's folder there."""
        p = PurePosixPath(rel)
        if len(p.parts) < 2:
            return rel
        with_cam = pipeline.folder_for(self.service.reader(), p.parts[0], self.service.storages.default)
        return PurePosixPath(with_cam, *p.parts[1:]).as_posix()

    def _send(self, t, f: Path, rel: str, size: int, listings: dict) -> str | None:
        """Copy one staged file and check it arrived whole. Returns its path on the storage (None: the very same
        file, by name and size, was there already)."""
        run = self.service.uploads._run
        conn, top = t.remote.split(":", 1)
        dest = self._dest_rel(rel)
        folder, name = str(PurePosixPath(dest).parent), PurePosixPath(dest).name
        folder = "" if folder == "." else folder

        def at(*rest):                  # the storage's folder as it is (it may start with '/'), then the rest
            head, tail = top.rstrip("/"), "/".join(x.strip("/") for x in rest if x and x.strip("/"))
            return f"{conn}:{head}{'/' if head and tail else ''}{tail}"
        base = at(folder)
        names = listings.get(folder)
        if names is None:
            try:
                items = json.loads(run("lsjson", "--files-only", "--no-mimetype", "--no-modtime", *connect.NET_FLAGS,
                                       base) or "[]")
            except uploads.WriteError as e:
                if "directory not found" not in str(e).lower() and "not found" not in str(e).lower():
                    raise
                items = []
            names = listings[folder] = {i["Name"]: int(i["Size"]) for i in items}
        if names.get(name) == size:
            return None
        for _ in range(5):
            free = uploads._free(names, name)
            run("copyto", "--ignore-existing", *connect.NET_FLAGS, str(f), at(folder, free), timeout=1800)
            st = json.loads(run("lsjson", "--stat", "--no-mimetype", "--no-modtime", *connect.NET_FLAGS,
                                at(folder, free)) or "{}")
            got = int(st.get("Size", -1)) if isinstance(st, dict) else -1
            names[free] = got
            if got == size:
                return f"{folder}/{free}" if folder else free
        raise uploads.WriteError("couldn't find a free name for a photo in its camera's folder")

    def _into_library(self, files, lib: Path):
        moved = 0
        for f, rel, size in files:
            dest = imports.unique_dest(lib / rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(dest))
            moved += 1
        self._tidy()
        self.state.update(waiting=0, problem=None, sent=self.state["sent"] + moved)
        if moved:
            log.info("imports: %d staged photos and videos moved into the photo library", moved)

    def _tidy(self):
        root = storage.staging_dir(self.s)
        for dirpath, dirnames, filenames in sorted(os.walk(root, topdown=False), key=lambda x: -len(x[0])):
            p = Path(dirpath)
            if p != root and not p.name.startswith(".") and not any(p.iterdir()):
                try:
                    p.rmdir()
                except OSError:
                    pass
