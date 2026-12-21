"""Settings → Photos → Photo source → "Rebuild thumbnails and check photo links": one run at a time, in the background.

1. The thumbnail cache is emptied (photocache.clear); pages make thumbnails again as they need them.
2. The photo source is listed once (rclone lsjson or a folder walk: names and sizes only, no photo is downloaded),
   and every processed photo is looked up in that listing: found, missing, or changed size.
3. Optionally, thumbnails for the photos the pages show first (the newest sightings and bucks) are made ahead,
   at most PREBUILD_MAX of them and throttled to THROTTLE_BYTES_PER_S, so a slow NAS (an old one manages about
   2.5 MB/s) isn't swamped.

Nothing is changed in the photo source or the database. The status has counts only; the missing and changed
photos' paths (relative to the source, no address, password or key) come from the admin-only details route.
"""
from __future__ import annotations

import logging
import threading
import time

from . import db, photocache

log = logging.getLogger(__name__)

CHUNK = 500                          # photos compared per step (cancel and progress are checked between steps)
PREBUILD_MAX = 48                    # thumbnails made ahead at most
THROTTLE_BYTES_PER_S = 1_000_000     # while making them: well under a slow NAS's ~2.5 MB/s
LIST_MAX = 500                       # missing / changed paths kept for the Details list

# states: idle (never run) -> listing -> comparing -> thumbnails -> done | cancelled | failed
RUNNING = ("listing", "comparing", "thumbnails")
CANCEL = "web/api/admin/photos/check/cancel"     # the Cancel button on its lines in the banner and the card


class Busy(Exception):
    pass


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
        self.s = self._blank("idle")

    @staticmethod
    def _blank(state: str) -> dict:
        return {"state": state, "total": 0, "checked": 0, "found": 0, "missing": 0, "changed": 0,
                "thumbs_total": 0, "thumbs_done": 0, "error": None, "started_at": None, "finished_at": None,
                "missing_paths": [], "changed_paths": []}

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
        if not details:
            out.pop("missing_paths")
            out.pop("changed_paths")
        else:
            out["missing_paths"], out["changed_paths"] = list(out["missing_paths"]), list(out["changed_paths"])
        return out

    def cancel(self) -> bool:
        if not self.running():
            return False
        self._cancel.set()
        return True

    def start(self, service, prebuild: bool = True, background: bool = True) -> dict:
        with self._lock:
            if self.s["state"] in RUNNING:
                raise Busy("a check is running already")
            self._cancel.clear()
            self.s = self._blank("listing")
            self.s["started_at"] = _now(service)
        if background:
            self._thread = threading.Thread(target=self._run, args=(service, prebuild), name="photocheck",
                                            daemon=True)
            self._thread.start()
        else:
            self._run(service, prebuild)
        return self.status()

    def join(self, timeout: float | None = None):
        if self._thread:
            self._thread.join(timeout)

    # ------------------------------------------------------------------ the run
    def _run(self, service, prebuild: bool):
        s = service.settings
        self._now = lambda: _now(service)
        con = None
        try:
            photocache.clear(s.data_dir)
            self._job = self.jobs.begin("linkcheck", "Checking photo links", None, cancel=CANCEL,
                                        note="listing the photo source (names and sizes only)")
            source = service.source
            try:
                listing = {e.path: e.size for e in source.list()}
            except Exception as e:
                kind, reason = photocache.classify(source, e)
                log.warning("photo link check: couldn't list the photo source (%s): %s", kind, reason)
                return self._finish("failed", error=reason)
            if self._cancel.is_set():
                return self._finish("cancelled")
            con = db.connect(s.db_path)
            rows = con.execute("SELECT photo_id, path, size FROM photos WHERE status = 'done' "
                               "ORDER BY photo_id").fetchall()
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
            if prebuild:
                self._prebuild(service, con, found)
                if self._cancel.is_set():
                    return self._finish("cancelled")
            st = self.status()
            log.info("photo link check: %d photos checked: %d found, %d missing, %d changed size; %d thumbnails "
                     "made ahead", st["checked"], st["found"], st["missing"], st["changed"], st["thumbs_done"])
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
                path, size, box = web.photo_row(con, pid)
                data = web.render(service.source, path, box, web.THUMB_PX, crop=True)
            except Exception:              # one photo that can't be read: the page shows its placeholder
                continue
            photocache.store(s.data_dir, photocache.key(s.source, path, size, box, web.THUMB_PX), data)
            with self._lock:
                self.s["thumbs_done"] += 1
            self._sleep(size / THROTTLE_BYTES_PER_S)       # gentle on a slow source

    def _finish(self, state: str, error: str | None = None):
        if self._job is not None:
            self._job.end()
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
