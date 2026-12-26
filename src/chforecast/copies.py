"""Delete files that are exact copies of photos already counted, with the owner's yes.

A photo marked 'duplicate' (pipeline.process_one) is the same file as a counted one (SHA-256), or only has its camera
time and size: that second kind is never proof, so it's never offered. What's offered is a copy with the same SHA-256
as a counted photo ('done') in the SAME storage. A copy in another storage stays (it may be the owner's backup, or
the same folder reached two ways).

The recorded hash only makes the list. Right before a file goes, for each pair (delete_one):

1. both files are read fresh from the storage and compared byte for byte, and the counted one still holds what was
   counted (its recorded SHA-256) and opens as a photo;
2. the copy is renamed to a made-up name beside it. If the counted photo is then gone, the two names were one file
   (a linked folder, letter case, a share mounted twice): the name is put back and nothing is deleted;
3. both are read and compared again, the copy under its passing name, so a change since step 1 is caught;
4. only then the renamed copy is deleted, and its row leaves the database. Links are refused before step 2 where the
   server can see them (a folder on this server).

The passing name is recorded first (meta ASIDE), so a crash in between is put right at the next start (recover).
Deleting is final: no storage here has a trash the server could use. Same write permission and
warning as uploads (accepted once); that a delete is final is asked every time (copies.js askHtml).
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import threading
from pathlib import PurePosixPath

from . import db, photosync, pipeline, uploads
from .tidy import CHUNK, Gone, LocalStore, TidyError, _hash

log = logging.getLogger(__name__)

ASIDE = "copies_aside"           # meta: the copy being deleted now: {sid, path, aside}
AT_MOST = 500                    # copies one list shows
SAME_BYTES = ("FROM photos d JOIN photo_hashes h ON h.photo_id = d.photo_id AND h.size = d.size "
              "JOIN photo_hashes k ON k.sha256 = h.sha256 AND k.photo_id != d.photo_id "
              "JOIN photos p ON p.photo_id = k.photo_id AND p.size = k.size AND p.status = 'done' "
              "WHERE d.status = 'duplicate'")

LOOKS_ALIKE = "Looks alike, but isn't the same file. It stays."
ELSEWHERE = "Its other copy is in another storage. This one may be your backup, so it stays."
NOT_YET = "Not compared yet. The server does that by itself: look again later."
READ_ONLY = "The server can't delete files here. To remove these copies, delete them yourself:"
NO_DELETE = "The storage said no: the server isn't allowed to delete files there. Delete these copies yourself."
BUSY = "Photos are being moved or deleted already. Try again when that's done."


def same_bytes(a, b) -> bool:
    """Every byte of both files. (Not filecmp: it remembers answers by size and time, and rclone keeps the times.)"""
    with open(a, "rb") as f, open(b, "rb") as g:
        while True:
            x, y = f.read(CHUNK), g.read(CHUNK)
            if x != y:
                return False
            if not x:
                return True


class Skip(Exception):
    """This pair stays as it is, and why (plain words)."""


class Copies:
    def __init__(self, service):
        self.service = service
        self._lock = threading.Lock()          # one deletion (or repair) at a time

    # ----------------------------------------------------------- what can go, what can't
    def _kept(self, con, pid: int, sid: int):
        """The counted photo with the same bytes in the same storage."""
        return con.execute("SELECT p.photo_id, p.path, p.size, p.camera, p.ts, p.cam_time, h.sha256 "
                           + SAME_BYTES + " AND d.photo_id = ? AND p.source_id = ? ORDER BY p.camera != d.camera, "
                           "p.photo_id LIMIT 1", (pid, sid)).fetchone()

    def _why_not(self, con, d) -> str:
        if con.execute("SELECT 1 " + SAME_BYTES + " AND d.photo_id = ?", (d["photo_id"],)).fetchone():
            return ELSEWHERE
        mine = con.execute("SELECT sha256 FROM photo_hashes WHERE photo_id = ? AND size = ?",
                           (d["photo_id"], d["size"])).fetchone()
        twin = con.execute("SELECT h.sha256 FROM photos p JOIN photo_hashes h ON h.photo_id = p.photo_id AND "
                           "h.size = p.size WHERE p.status = 'done' AND p.camera = ? AND p.cam_time = ? AND p.size = ?",
                           (d["camera"], d["cam_time"], d["size"])).fetchone()
        return LOOKS_ALIKE if mine and twin and mine[0] != twin[0] else NOT_YET

    def cameras_deletable(self, con) -> set[str]:
        """The cameras with exact copies on a storage the server can write to (/status)."""
        out, can = set(), {}
        for cam, sid in con.execute("SELECT DISTINCT d.camera, d.source_id " + SAME_BYTES
                                    + " AND p.source_id = d.source_id"):
            if sid not in can:
                can[sid] = sid in self.service.storages.srcs and self._target(sid)[1] is not None
            if can[sid]:
                out.add(cam)
        return out

    def _target(self, sid: int):
        try:
            return self.service.tidy.write_target(sid)
        except Exception as e:
            log.warning("copies: storage %s can't be used now: %s", sid, str(e)[:200])
            return uploads.Target(None, problem="That storage can't be used right now."), None

    def listing(self, camera: str) -> dict:
        self.recover()
        con = self.service.reader()
        rows = con.execute("SELECT photo_id, source_id, path, size, camera, cam_time FROM photos WHERE status = "
                           "'duplicate' AND camera = ? ORDER BY path", (camera,)).fetchall()
        items, stays, read_only, targets = [], [], {}, {}
        warning = None
        for d in rows:
            sid, name = d["source_id"], PurePosixPath(d["path"]).name
            k = self._kept(con, d["photo_id"], sid)
            if k is None:
                stays.append({"path": d["path"], "name": name, "reason": self._why_not(con, d)})
                continue
            if sid not in targets:
                targets[sid] = self._target(sid) if sid in self.service.storages.srcs else (None, None)
            t, store = targets[sid]
            if store is None:
                read_only.setdefault(sid, {"message": READ_ONLY, "files": []})["files"].append(d["path"])
                continue
            if warning is None and not uploads.ack_ok(con, t.key):
                warning = uploads.warning_for(t.where, t.kind)
            items.append({"id": d["photo_id"], "path": d["path"], "name": name, "size": d["size"],
                          "ts": k["ts"], "kept": {"id": k["photo_id"], "path": k["path"],
                                                  "name": PurePosixPath(k["path"]).name}})
        return {"camera": camera, "total": len(rows), "items": items[:AT_MOST], "more": max(0, len(items) - AT_MOST),
                "stays": stays, "read_only": list(read_only.values()), "warning": warning}

    # ----------------------------------------------------------- deleting
    def delete(self, ids: list[int], warning=None) -> dict:
        """The owner's yes for these photos. -> {deleted: [ids], skipped: [{id, name, reason}], problem}"""
        tidy = self.service.tidy
        if not self._lock.acquire(timeout=5):
            raise TidyError(409, BUSY)
        try:
            if not tidy._starting.acquire(blocking=False):
                raise TidyError(409, BUSY)
            try:
                if tidy.running() is not None:
                    raise TidyError(409, BUSY)
                self._recover()
                if db.get_meta(self.service.reader(), ASIDE) is not None:
                    raise TidyError(409, "The storage of the last copy doesn't answer now. Try again when it does.")
                return self._delete(ids, warning)
            finally:
                tidy._starting.release()
        finally:
            self._lock.release()

    def _delete(self, ids, warning) -> dict:
        out = {"deleted": [], "skipped": [], "problem": None}
        for pid in dict.fromkeys(ids):
            con = self.service.reader()
            d = con.execute("SELECT photo_id, source_id, path, size, status FROM photos WHERE photo_id = ?",
                            (pid,)).fetchone()
            if d is None:
                out["deleted"].append(pid)            # gone already: a sync, or this list pressed twice
                continue
            sid, name = d["source_id"], PurePosixPath(d["path"]).name
            t, store = self._target(sid) if sid in self.service.storages.srcs else (None, None)
            try:
                if store is None:
                    raise Skip("The server can't delete files in this storage.")
                if not uploads.ack_ok(con, t.key):
                    if not uploads.accepted(warning):
                        raise TidyError(409, uploads.NEEDS_ACK, needs_ack=True,
                                        warning=uploads.warning_for(t.where, t.kind))
                    with self.service.writer() as w:
                        uploads.record_ack(w, t.key, uploads.utcnow())
                lock = self.service.sync_lock()
                if not lock.acquire(timeout=60):
                    raise TidyError(503, "The server is busy changing its photos. Try again in a minute.")
                try:
                    self.service.tidy._touch(sid)     # a listing made while the copy has its passing name is stale
                    self.delete_one(store, sid, pid)
                finally:
                    self.service.tidy._touch(sid)
                    lock.release()
                out["deleted"].append(pid)
            except Skip as e:
                out["skipped"].append({"id": pid, "name": name, "reason": str(e)})
            except (uploads.WriteError, OSError) as e:
                log.warning("copies: the storage said: %s", str(e)[:300])
                if isinstance(e, PermissionError) or getattr(e, "errno", None) == 30 \
                        or uploads.write_problem(str(e)) == "read_only":
                    out["problem"] = NO_DELETE
                    break
                out["skipped"].append({"id": pid, "name": name, "reason": "The storage didn't answer properly. "
                                       "Nothing was deleted: try again."})
        if out["deleted"]:
            self.service.folders.forget()
        return out

    def delete_one(self, store, sid: int, pid: int) -> None:
        """One copy (see the top of this file). Raises Skip when anything isn't exactly right."""
        con = self.service.reader()
        d = con.execute("SELECT path, status FROM photos WHERE photo_id = ? AND source_id = ?", (pid, sid)).fetchone()
        k = self._kept(con, pid, sid) if d is not None and d["status"] == "duplicate" else None
        if k is None:
            raise Skip("It's no longer a copy of a counted photo.")
        path, keep = d["path"], k["path"]
        tmp = self.service.tidy.tmp_dir()
        a, b = (tmp / f".copies-{secrets.token_hex(8)}" for _ in range(2))
        try:
            try:
                _, sha = store.fetch(keep, b)
            except Gone:
                raise Skip("The counted photo isn't in the storage any more, so this copy stays.")
            if sha != k["sha256"] or not uploads.is_jpeg(b):
                raise Skip("The counted photo changed or doesn't open, so this copy stays.")
            try:
                store.fetch(path, a)
            except Gone:                              # deleted by hand meanwhile; the counted one was just read
                self._drop(pid, sid)
                return
            if not same_bytes(a, b):
                raise Skip("The two files aren't the same any more.")
            if isinstance(store, LocalStore):
                self._two_files(store, path, keep)
            aside = str(PurePosixPath(path).with_name(f"{PurePosixPath(path).name}.{secrets.token_hex(6)}.chf-copy"))
            with self.service.writer() as w:          # recorded before it's renamed
                db.set_meta(w, ASIDE, json.dumps({"sid": sid, "path": path, "aside": aside}))
            try:
                store.move(path, aside)
                for f, rel in ((b, keep), (a, aside)):
                    f.unlink(missing_ok=True)
                    try:
                        store.fetch(rel, f)
                    except Gone:
                        raise Skip("The two names are one and the same file, so nothing was deleted.")
                if not same_bytes(a, b) or _hash(b) != sha:
                    raise Skip("The file changed just now, so it stays.")
                store.delete(aside)
            except BaseException:
                self._put_back(store, path, aside)
                raise
            self._drop(pid, sid)
        finally:
            a.unlink(missing_ok=True)
            b.unlink(missing_ok=True)

    @staticmethod
    def _two_files(store: LocalStore, path: str, keep: str) -> None:
        root = os.path.realpath(store.root)
        for rel in (path, keep):
            if os.path.realpath(store._p(rel)) != os.path.join(root, *PurePosixPath(rel).parts):
                raise Skip("One of the two is a link, not a file of its own, so nothing was deleted.")
        if os.path.samefile(store._p(path), store._p(keep)):
            raise Skip("The two names are one and the same file, so nothing was deleted.")

    def _drop(self, pid: int, sid: int) -> None:
        """The copy's file is gone: its row goes too. It counted nowhere, so no visit or count changes."""
        with db.patient(), self.service.writer() as w:
            photosync.remove_photos(w, self.service.settings, [pid], sid)
            w.execute("DELETE FROM meta WHERE key = ?", (ASIDE,))

    def _put_back(self, store, path: str, aside: str, last: bool = False) -> None:
        """The copy gets its own name back. The record stays when the storage doesn't answer, or when neither name is
        there (it was deleted after all): recover looks again (last)."""
        try:
            if store.stat(aside) is None:
                if store.stat(path) is None and not last:
                    return
            else:
                if store.stat(path) is None:
                    store.move(aside, path)
                elif store.digest(aside) == store.digest(path):     # a storage that renames by copying, cut short
                    store.delete(aside)
            with db.patient(), self.service.writer() as w:
                w.execute("DELETE FROM meta WHERE key = ?", (ASIDE,))
        except Exception as e:
            log.warning("copies: couldn't put a copy's name back yet (it's tried again): %s", str(e)[:300])

    # ----------------------------------------------------------- after a crash
    def recover(self) -> None:
        if self._lock.acquire(blocking=False):
            try:
                self._recover()
            finally:
                self._lock.release()

    def recover_soon(self) -> None:
        if db.get_meta(self.service.reader(), ASIDE) is not None:
            threading.Thread(target=self.recover, name="copies-recover", daemon=True).start()

    def _recover(self) -> None:
        """A server stopped between renaming a copy and deleting it: its name is put back. Stopped right after
        deleting it: its row goes when the counted photo is there."""
        raw = db.get_meta(self.service.reader(), ASIDE)
        if raw is None:
            return
        j = json.loads(raw)
        sid = j["sid"]
        t, store = self._target(sid) if sid in self.service.storages.srcs else (None, None)
        if store is None:
            return                                    # tried again when the storage can be used
        with self.service.sync_lock():
            self.service.tidy._touch(sid)
            try:
                if store.stat(j["aside"]) is None and store.stat(j["path"]) is None:
                    con = self.service.reader()
                    r = con.execute("SELECT photo_id FROM photos WHERE source_id = ? AND path = ? AND status = "
                                    "'duplicate'", (sid, j["path"])).fetchone()
                    k = self._kept(con, r[0], sid) if r else None
                    if k is not None and store.stat(k["path"]) is not None:
                        self._drop(r[0], sid)
                        return
            except Exception as e:
                log.warning("copies: storage %s doesn't answer yet: %s", sid, str(e)[:200])
                return
            self._put_back(store, j["path"], j["aside"], last=True)
            self.service.tidy._touch(sid)
