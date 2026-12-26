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

The passing name is recorded first (meta ASIDE, one record a file), and the record stays until the file is seen under
its own name again, or is known to be gone. A crash or a dropped connection in between is put right at the next start,
the next look at that storage, or the next list (recover); a job stops at the first name it couldn't put back.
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

ASIDE = "copies_aside:"          # meta, one a file: renamed for its check: {sid, target, path, aside, kept}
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


class Waiting(Exception):
    """A renamed copy couldn't be named back yet."""


def waiting_words(j: dict) -> str:
    return (f"The storage stopped answering while “{j['path']}” was being checked. That file may be named "
            f"“{PurePosixPath(j['aside']).name}” for now: don't delete it. The server gives it its name back by itself "
            "when the storage answers. No more copies are deleted there until then.")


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
        waiting = [waiting_words(j) for _, j in self.pending(con)]
        return {"camera": camera, "waiting": waiting, "total": len(rows), "items": items[:AT_MOST], "more": max(0, len(items) - AT_MOST),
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
                return self._delete(ids, warning, self._recover())
            finally:
                tidy._starting.release()
        finally:
            self._lock.release()

    def _delete(self, ids, warning, held: dict[int, dict]) -> dict:
        out = {"deleted": [], "skipped": [], "problem": None}
        for pid in dict.fromkeys(ids):
            con = self.service.reader()
            d = con.execute("SELECT photo_id, source_id, path, size, status FROM photos WHERE photo_id = ?",
                            (pid,)).fetchone()
            if d is None:
                out["deleted"].append(pid)            # gone already: a sync, or this list pressed twice
                continue
            sid, name = d["source_id"], PurePosixPath(d["path"]).name
            if sid in held:                           # one there still waits for its own name
                out["problem"] = waiting_words(held[sid])
                break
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
                    self.delete_one(store, sid, pid, t.key)
                finally:
                    self.service.tidy._touch(sid)
                    lock.release()
                out["deleted"].append(pid)
            except Waiting as e:                      # the job stops here: nothing else is renamed or deleted
                out["problem"] = str(e)
                break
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

    def delete_one(self, store, sid: int, pid: int, target: str | None = None) -> None:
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
            key, j = ASIDE + secrets.token_hex(8), {"sid": sid, "target": target, "path": path, "aside": aside,
                                                     "kept": keep}
            with self.service.writer() as w:          # recorded before it's renamed
                db.set_meta(w, key, json.dumps(j))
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
            except Exception as e:
                was = self._put_back(store, key, j)
                if was == "gone" and not isinstance(e, Skip):
                    return                            # deleted after all: only the storage's answer got lost
                if was not in ("back", "gone"):
                    raise Waiting(waiting_words(j)) from e
                raise
            except BaseException:                     # the server is being stopped
                self._put_back(store, key, j)
                raise
            self._drop(pid, sid, key)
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

    def _drop(self, pid: int | None, sid: int, key: str | None = None) -> None:
        """The copy's file is gone: its row goes too (and its record). It counted nowhere, so no visit or count
        changes."""
        with db.patient(), self.service.writer() as w:
            if pid is not None:
                photosync.remove_photos(w, self.service.settings, [pid], sid)
            if key is not None:
                w.execute("DELETE FROM meta WHERE key = ?", (key,))

    # ----------------------------------------------------------- a renamed copy gets its own name back
    def pending(self, con, sid: int | None = None) -> list[tuple[str, dict]]:
        """The records of copies renamed for their check and not seen under their own name since."""
        out = [(r[0], json.loads(r[1])) for r in con.execute(
            "SELECT key, value FROM meta WHERE key >= ? AND key < ? ORDER BY key", (ASIDE, ASIDE[:-1] + ";"))]
        return [x for x in out if sid is None or x[1]["sid"] == sid]

    def _put_back(self, store, key: str, j: dict, same_target: bool = True) -> str:
        """The copy gets its own name back. -> "back" (seen there), "gone" (deleted, seen from the photos beside it),
        "wait" (the storage doesn't answer or let it) or "unknown" (it answers, but shows neither the file nor any
        photo beside it, like a drive that isn't mounted). The record stays for the last two."""
        sid, path, aside = j["sid"], j["path"], j["aside"]
        try:
            if store.stat(aside) is not None:
                if store.stat(path) is not None:
                    one, other = store.digest(aside), store.digest(path)
                    if one is None or other is None:
                        return "wait"
                    if one == other:                  # a storage that renames by copying, cut short
                        store.delete(aside)
                    else:                             # another file took the name meanwhile: the next free one
                        path = self._free(store, path)
                        store.move(aside, path)
                else:
                    store.move(aside, path)
                if store.stat(path) is None or store.stat(aside) is not None:
                    return "wait"
                self._drop(None, sid, key)
                return "back"
            if store.stat(path) is not None:
                self._drop(None, sid, key)
                return "back"
            # neither name: gone only when the storage is really there, and still shows neither after that
            if not same_target or not self._really_there(store, sid, j["kept"]):
                return "unknown"
            if store.stat(aside) is not None or store.stat(path) is not None:
                return "wait"
            con = self.service.reader()
            r = con.execute("SELECT photo_id FROM photos WHERE source_id = ? AND path = ? AND status = 'duplicate'",
                            (sid, path)).fetchone()
            self._drop(r[0] if r and store.stat(j["kept"]) is not None else None, sid, key)
            return "gone"
        except Exception as e:
            log.warning("copies: couldn't put a copy's name back yet (it's tried again): %s", str(e)[:300])
            return "wait"

    @staticmethod
    def _free(store, path: str) -> str:
        p = PurePosixPath(path)
        for i in range(2, 1000):
            c = str(p.with_name(f"{p.stem}~{i}{p.suffix}"))
            if store.stat(c) is None:
                return c
        raise RuntimeError("too many files with the same name")

    def _really_there(self, store, sid: int, kept: str) -> bool:
        """A photo the server counted in the same camera folder can be seen: the storage is mounted and answers."""
        top = kept.split("/", 1)[0] + "/" if "/" in kept else ""
        rows = self.service.reader().execute(
            "SELECT path FROM photos WHERE source_id = ? AND status = 'done' AND substr(path, 1, ?) = ? "
            "ORDER BY path != ?, path LIMIT 4", (sid, len(top), top, kept)).fetchall()
        return any(store.stat(r[0]) is not None for r in rows)

    def recover(self, sid: int | None = None) -> None:
        """Try the names still waiting (of storage sid): at the start, before each look at a storage and each list."""
        if self.pending(self.service.reader(), sid) and self._lock.acquire(blocking=False):
            try:
                self._recover(sid)
            finally:
                self._lock.release()

    def recover_soon(self) -> None:
        if self.pending(self.service.reader()):
            threading.Thread(target=self.recover, name="copies-recover", daemon=True).start()

    def _recover(self, only: int | None = None) -> dict[int, dict]:
        """-> the storages where a renamed copy still waits (nothing is deleted there): {sid: its record}."""
        held = {}
        for key, j in self.pending(self.service.reader(), only):
            sid = j["sid"]
            t, store = self._target(sid) if sid in self.service.storages.srcs else (None, None)
            if store is None:
                held[sid] = j
                continue
            with self.service.sync_lock():
                self.service.tidy._touch(sid)
                was = self._put_back(store, key, j, same_target=j.get("target") in (None, t.key))
                self.service.tidy._touch(sid)
            if was == "wait":
                held[sid] = j
        return held
