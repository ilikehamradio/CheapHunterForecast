"""Settings → Advanced → "Sync photos with storage": one run at a time, in the background.

The check (start):
1. The thumbnail cache is emptied (photocache.clear); pages make thumbnails again as they need them.
2. The photo source is listed once (rclone lsjson or a folder walk: names and sizes only, no photo is downloaded),
   and every photo the server has is looked up in that listing: found, missing, or changed size. The preview
   (photosync.folder_stats) says what each top folder holds and which camera it's read as.
3. Optionally, thumbnails for the photos the pages show first (the newest sightings and bucks) are made ahead,
   at most PREBUILD_MAX of them and throttled to THROTTLE_BYTES_PER_S, so a slow NAS (an old one manages about
   2.5 MB/s) isn't swamped.

The check changes nothing in the photo source or the database. The sync (sync) then applies the preview with the
owner's camera picks to the database (photosync.apply), from the listing the check made, while it is fresh
(SYNC_MAX_AGE_S) and the photo source is the same. The photo source is never written to.

The status has counts only; the missing and changed photos' paths (relative to the source, no address, password
or key), the folders and the cameras come from the admin-only details route.
"""
from __future__ import annotations

import logging
import threading
import time

from . import db, photocache, photosync, pipeline
from .sources import camera_of

log = logging.getLogger(__name__)

FOLDERS_MAX = photosync.FOLDERS_MAX
CHUNK = 500                          # photos compared per step (cancel and progress are checked between steps)
PREBUILD_MAX = 48                    # thumbnails made ahead at most
THROTTLE_BYTES_PER_S = 1_000_000     # while making them: well under a slow NAS's ~2.5 MB/s
LIST_MAX = 500                       # missing / changed paths kept for the Details list
SYNC_MAX_AGE_S = 30 * 60             # a sync uses the check's listing only this long

# states: idle (never run) -> listing -> comparing -> thumbnails -> done (the preview) | cancelled | failed;
# then done -> syncing -> synced | failed
RUNNING = ("listing", "comparing", "thumbnails", "syncing")
CANCEL = "web/api/admin/photos/check/cancel"     # the Cancel button on its lines in the banner and the card


class Busy(Exception):
    pass


class NotReady(Exception):
    """No fresh check of this photo source to sync from."""


class Checker:
    def __init__(self, sleep=time.sleep, jobs=None):
        from .progress import Jobs
        self.jobs = jobs if jobs is not None else Jobs()      # the page banner's job list (progress.py)
        self._job = None
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._sleep = sleep
        self._thread: threading.Thread | None = None
        self._now = lambda: time.strftime("%Y-%m-%dT%H:%M:%S")
        self._clock = time.monotonic
        self._listing: dict[str, int] | None = None     # the check's listing, for the sync
        self._listed: tuple | None = None    # (source spec, listed_at local time, highest photo id, monotonic, storage)
        self.s = self._blank("idle")

    @staticmethod
    def _blank(state: str) -> dict:
        return {"state": state, "total": 0, "checked": 0, "found": 0, "missing": 0, "changed": 0,
                "thumbs_total": 0, "thumbs_done": 0, "error": None, "started_at": None, "finished_at": None,
                "in_storage": 0, "new": 0, "missing_paths": [], "changed_paths": [], "folders": [], "cameras": [],
                "folders_more": 0, "sync": None, "storage": None}

    def _set(self, **kw):
        with self._lock:
            self.s.update(kw)

    def running(self) -> bool:
        with self._lock:
            return self.s["state"] in RUNNING

    def status(self, details: bool = False) -> dict:
        with self._lock:
            out = dict(self.s)
        out["running"] = out["state"] in RUNNING
        out["percent"] = _percent(out)
        out["can_sync"] = out["state"] == "done" and self._fresh(None)
        if not details:
            for k in ("missing_paths", "changed_paths", "folders", "cameras"):
                out.pop(k)
        else:
            for k in ("missing_paths", "changed_paths", "folders", "cameras"):
                out[k] = list(out[k])
        return out

    def _fresh(self, spec: str | None) -> bool:
        """A listing to sync from, made less than SYNC_MAX_AGE_S ago (of this source spec, when given)."""
        if self._listing is None or self._listed is None:
            return False
        return (spec is None or self._listed[0] == spec) and self._clock() - self._listed[3] < SYNC_MAX_AGE_S

    def cancel(self) -> bool:
        """Stops a check; a sync is one transaction and runs to its end."""
        with self._lock:
            if self.s["state"] not in ("listing", "comparing", "thumbnails"):
                return False
        self._cancel.set()
        return True

    def start(self, service, prebuild: bool = True, background: bool = True, sid: int | None = None) -> dict:
        """Check one storage (sid; the default storage when None)."""
        sid = service.storages.default if sid is None else sid
        with self._lock:
            if self.s["state"] in RUNNING:
                raise Busy("a check is running already")
            self._cancel.clear()
            self._listing = self._listed = None
            self.s = self._blank("listing")
            self.s["started_at"] = _now(service)
            self.s["storage"] = sid
        if background:
            self._thread = threading.Thread(target=self._run, args=(service, prebuild, sid), name="photocheck",
                                            daemon=True)
            self._thread.start()
        else:
            self._run(service, prebuild, sid)
        return self.status()

    def join(self, timeout: float | None = None):
        if self._thread:
            self._thread.join(timeout)

    # ------------------------------------------------------------------ the run
    def _run(self, service, prebuild: bool, sid: int | None = None):
        s = service.settings
        self._now = lambda: _now(service)
        con = None
        try:
            photocache.clear(s.data_dir)
            self._job = self.jobs.begin("linkcheck", "Checking storage", None, cancel=CANCEL,
                                        note="listing the photo source (names and sizes only)")
            sid = service.storages.default if sid is None else sid
            source = service.source_for(sid)
            spec = service.spec_for(sid)
            if getattr(service, "copies", None) is not None:
                service.copies.recover(sid)        # a copy still under its passing name gets its own back first
            listed_at = db.now_local(s.zone)
            self._list_mono = time.monotonic()     # a move of loose photos after this makes the listing stale (tidy)
            with db.connect(s.db_path) as c0:      # photos added from here on are newer than the listing
                max_id = c0.execute("SELECT coalesce(max(photo_id), 0) FROM photos").fetchone()[0]
            c0.close()
            try:
                skip = pipeline.unread_folders(service.reader(), sid)    # unchecked: as if not there
                listing = {e.path: e.size for e in source.list() if not skip or camera_of(e.path) not in skip}
            except Exception as e:
                kind, reason = photocache.classify(source, e)
                log.warning("photo link check: couldn't list the photo source (%s): %s", kind, reason)
                return self._finish("failed", error=reason)
            if self._cancel.is_set():
                return self._finish("cancelled")
            con = db.connect(s.db_path)
            rows = con.execute("SELECT photo_id, path, size FROM photos WHERE source_id = ? ORDER BY photo_id",
                               (sid,)).fetchall()
            self._set(state="comparing", total=len(rows))
            self._job.update(0, len(rows), note="")
            found: set[int] = set()
            for i in range(0, len(rows), CHUNK):
                if self._cancel.is_set():
                    return self._finish("cancelled")
                f = m = c = 0
                miss, changed = [], []
                for r in rows[i:i + CHUNK]:
                    size = listing.get(r["path"])
                    if size is None:
                        m += 1
                        miss.append(r["path"])
                    elif size != r["size"]:
                        c += 1
                        changed.append(r["path"])
                    else:
                        f += 1
                        found.add(r["photo_id"])
                with self._lock:
                    st = self.s
                    st["found"] += f
                    st["missing"] += m
                    st["changed"] += c
                    st["checked"] += f + m + c
                    st["missing_paths"].extend(miss[:max(0, LIST_MAX - len(st["missing_paths"]))])
                    st["changed_paths"].extend(changed[:max(0, LIST_MAX - len(st["changed_paths"]))])
                    checked = st["checked"]
                self._job.update(checked)
            known = {r["path"] for r in rows}
            folders = photosync.folder_stats(con, listing, sid)
            self._set(in_storage=len(listing), new=sum(1 for p in listing if p not in known),
                      folders=folders[:FOLDERS_MAX], folders_more=max(0, len(folders) - FOLDERS_MAX),
                      cameras=photosync.camera_list(con))
            if prebuild:
                self._prebuild(service, con, found)
                if self._cancel.is_set():
                    return self._finish("cancelled")
            st = self.status()
            log.info("photo link check: %d photos checked: %d found, %d missing, %d changed size, %d new; %d "
                     "thumbnails made ahead", st["checked"], st["found"], st["missing"], st["changed"], st["new"],
                     st["thumbs_done"])
            with self._lock:
                self._listing, self._listed = listing, (spec, listed_at, max_id, self._clock(), sid)
            self._finish("done")
        except Exception:
            log.exception("photo link check failed")
            self._finish("failed", error="the check stopped on an unexpected error (see the server log)")
        finally:
            if con is not None:
                con.close()

    def _prebuild(self, service, con, found: set[int]):
        from . import web
        s = service.settings
        pids = first_shown(con, found)
        self._set(state="thumbnails", thumbs_total=len(pids))
        self._job.end()
        self._job = self.jobs.begin("thumbnails", "Rebuilding thumbnails", len(pids), cancel=CANCEL)
        for i, pid in enumerate(pids):
            self._job.update(i)
            if self._cancel.is_set():
                return
            try:
                path, size, box, sid = web.photo_row(con, pid)
                data = web.render(service.source_for(sid), path, box, web.THUMB_PX, crop=True)
            except Exception:              # one photo that can't be read: the page shows its placeholder
                continue
            photocache.store(s.data_dir, photocache.key(service.spec_for(sid), path, size, box, web.THUMB_PX), data)
            with self._lock:
                self.s["thumbs_done"] += 1
            self._sleep(size / THROTTLE_BYTES_PER_S)       # gentle on a slow source

    # ------------------------------------------------------------------ the sync
    def sync(self, service, mapping: dict[str, str] | None = None, remove_all: bool = False,
             background: bool = True) -> dict:
        """Apply the last check to the database with the owner's camera picks (photosync.apply)."""
        with self._lock:
            if self.s["state"] in RUNNING:
                raise Busy("a check or sync is running already")
            if self.s["state"] != "done" or self._listed is None or \
                    not self._fresh(service.spec_for(self._listed[4])):
                raise NotReady("check the storage first: a sync uses a check of this photo source from the last "
                               f"{SYNC_MAX_AGE_S // 60} minutes")
            listing, listed_at, max_id, sid = self._listing, self._listed[1], self._listed[2], self._listed[4]
            tidy = getattr(service, "tidy", None)
            if tidy is not None and tidy.touched(sid, getattr(self, "_list_mono", 0.0)):
                raise NotReady("photos were moved inside this storage since it was checked (Folders and cameras): "
                               "check the storage again first")
            self.s.update(state="syncing", error=None, sync=None)
        self._job = self.jobs.begin("sync", "Syncing photos with storage", None)
        if background:
            self._thread = threading.Thread(target=self._sync, args=(service, listing, listed_at, max_id, mapping,
                                                                       remove_all, sid),
                                            name="photosync", daemon=True)
            self._thread.start()
        else:
            self._sync(service, listing, listed_at, max_id, mapping, remove_all, sid)
        return self.status()

    def _sync(self, service, listing, listed_at, max_id, mapping, remove_all, sid=1):
        try:
            with service.sync_lock():
                tidy = getattr(service, "tidy", None)  # a move that began while the sync waited for the lock
                if tidy is not None and tidy.touched(sid, getattr(self, "_list_mono", 0.0)):
                    raise photosync.SyncError("photos were moved inside this storage since it was checked (Folders "
                                              "& cameras): check the storage again first")
                with db.patient(), service.writer() as con:
                    result = photosync.apply(con, service.settings, listing, listed_at, mapping, remove_all,
                                             max_id=max_id, sid=sid)
        except photosync.SyncError as e:
            self._set(state="done")              # the preview stays: fix the picks or check the box, and sync again
            self._job_end()
            with self._lock:
                self.s["error"] = str(e)
            return
        except Exception:
            log.exception("photo sync failed")
            return self._finish("failed", error="the sync stopped on an unexpected error (see the server log); "
                                                "nothing was changed")
        log.info("photo sync: %d photos removed, %d queued, %d moved to another camera; cameras added %s, removed %s",
                 result["removed"], result["queued"], result["moved"], result["cameras_added"],
                 result["cameras_removed"])
        with self._lock:
            self._listing = self._listed = None
        service.after_sync(result)
        self._set(sync=result)
        self._finish("synced")

    def _job_end(self):
        if self._job is not None:
            self._job.end()
            self._job = None

    def _finish(self, state: str, error: str | None = None):
        if self._job is not None:
            self._job.end(state if state in ("failed", "cancelled") else "done")
            self._job = None
        with self._lock:
            self.s.update(state=state, error=error, finished_at=self._now())


def first_shown(con, found: set[int], n: int | None = None) -> list[int]:
    """The photos the report shows first, found ones only: up to half the newest bucks, then the newest sightings
    of anything. n: at most this many (PREBUILD_MAX)."""
    n = PREBUILD_MAX if n is None else n
    def newest(where: str, limit: int, skip: list[int]) -> list[int]:
        out: list[int] = []
        for (pid,) in con.execute(f"SELECT photo_id FROM sightings {where} ORDER BY ts DESC LIMIT ?", (n * 4,)):
            if len(out) >= limit:
                break
            if pid in found and pid not in out and pid not in skip:
                out.append(pid)
        return out
    bucks = newest("WHERE label = 'buck'", n // 2, [])
    return bucks + newest("", n - len(bucks), bucks)


def _percent(st: dict) -> int | None:
    if st["state"] == "comparing" and st["total"]:
        return min(100, st["checked"] * 100 // st["total"])
    if st["state"] == "thumbnails" and st["thumbs_total"]:
        return min(100, st["thumbs_done"] * 100 // st["thumbs_total"])
    return None


def _now(service) -> str:
    return db.now_local(service.settings.zone)
