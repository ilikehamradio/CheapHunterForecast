"""Background thumbnails: the thumbnails of every sighting are made ahead, so pages show them from the cache
instead of waiting for the photo source (a slow NAS can take seconds a photo).

When: at start (it carries on where it was: thumbnails already in the cache are skipped, so nothing is made twice),
after the photo source changes, after a restore or merge or a cache clear, and after new photos are processed.
What: first the photos the pages show first (photocheck.first_shown: the newest bucks and sightings), then every other
sighting's photo, newest first; then the Gallery's small pictures of the newest photos that have none (a new photo gets
its own while it's processed: service._gallery_thumb). The same cache names as the pages use (photocache.key), so a page finds them.
How gently: one photo at a time, at the lowest priority (pages, then the detector, go first: sources/pool.py),
paused while a page is reading photos, while photos wait for the detector, and while "Sync photos with storage"
checks or syncs, and throttled to Settings → "Background thumbnails speed (MB/s)" (0: automatic, 1 MB/s). The
"Background thumbnails" switch turns them off.
With too little room on the disk to keep them (gallery.Cache.FREE_MIN), the Gallery's aren't made, so no photo is read for
nothing; the next look for new photos that finds room starts it again (service.poll_once).
It shows as a job, "Making thumbnails: X of Y", with Cancel; canceled, it waits for the next reason to run.
"""
from __future__ import annotations

import logging
import threading
import time

from . import gallery, photocache, pipeline
from .sources import pool

log = logging.getLogger(__name__)

CANCEL = "web/api/thumbs/warmup/cancel"
IDLE_CHECK = 3.0                  # seconds between looks at whether it may go on, while paused
WHOLE = "whole"                   # in place of the box: the whole photo, for the Gallery
DEFAULT_MB_S = 1.0                # well under a slow NAS's ~2.5 MB/s


class Warmer:
    def __init__(self, service, sleep=time.sleep):
        self.service = service
        self._sleep = sleep
        self._want = threading.Event()
        self._stop = threading.Event()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.job = None
        self.made = 0                 # thumbnails made since start (tests, logs)
        self.last_run: dict | None = None
        self.no_room = False          # the Gallery's wait for room on the disk
        self._unkept = False          # the last one made couldn't be kept

    # ---------------------------------------------------------------- control
    def kick(self, new_photos: bool = False):
        """There may be thumbnails to make: a new source, a cleared cache, a restart, or (new_photos) photos just
        processed. After Cancel, only the first three start it again."""
        if new_photos and self._cancel.is_set():
            return
        self._cancel.clear()
        self._want.set()

    def kick_if_room(self):
        """The Gallery's pictures waited for room on the disk: on with them once there is some."""
        if self.no_room and self.service.gallery_cache.room():
            self.no_room = False
            self.kick(new_photos=True)

    def cancel(self) -> bool:
        running = self.job is not None
        self._cancel.set()
        return running

    def start(self):
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="thumbnails", daemon=True)
            self._thread.start()
        self.kick()

    def stop(self, timeout: float = 5):
        self._stop.set()
        self._want.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _loop(self):
        while not self._stop.is_set():
            self._want.wait()
            self._want.clear()
            if self._stop.is_set():
                return
            try:
                self.run_once()
            except Exception:
                log.exception("background thumbnails stopped on an unexpected error")

    # ---------------------------------------------------------------- the work
    def _rate(self) -> float:
        s = self.service.settings
        if not getattr(s, "thumb_warmup", True):
            return 0.0                                   # turned off
        return float(getattr(s, "thumb_warmup_mb_s", 0) or DEFAULT_MB_S)   # 0: automatic

    def todo(self, con) -> list[tuple[int, str, int, tuple | None, str]]:
        """(photo_id, path, size, box, cache name, storage) of every sighting's photo without a cached thumbnail, in order,
        then the Gallery's (box WHOLE)."""
        from . import photocheck, web
        s = self.service.settings
        ids = [r[0] for r in con.execute(
            "SELECT s.photo_id FROM sightings s JOIN photos p USING (photo_id) WHERE p.status = 'done' "
            "GROUP BY s.photo_id ORDER BY max(s.ts) DESC")]
        first = photocheck.first_shown(con, set(ids))
        seen = set(first)
        order = first + [i for i in ids if i not in seen]
        d = photocache.cache_dir(s.data_dir)
        out = []
        for pid in order:
            row = con.execute("SELECT path, size, source_id FROM photos WHERE photo_id = ?", (pid,)).fetchone()
            det = con.execute("SELECT x, y, w, h FROM detections WHERE photo_id = ? AND cat = 'animal' "
                              "ORDER BY conf DESC LIMIT 1", (pid,)).fetchone()
            box = tuple(det) if det else None
            name = photocache.key(self.service.spec_for(row["source_id"]), row["path"], row["size"], box, web.THUMB_PX)
            if not (d / f"{name}.jpg").exists():
                out.append((pid, row["path"], row["size"], box, name, row["source_id"]))
        self.no_room = not self.service.gallery_cache.room()
        if self.no_room:
            return out
        out += [(pid, path, size, WHOLE, name, sid) for pid, path, size, name, sid in
                gallery.ahead(con, self.service.spec_for, self.service.gallery_cache)]
        return out

    def _why_wait(self, con) -> str | None:
        """Why it should wait now, or None to go on."""
        svc = self.service
        if not self._readable():
            return "the photo source is paused"
        if self._rate() <= 0:
            return "off"
        checker = getattr(svc, "photo_check", None)
        if checker is not None and checker.running():
            return "waiting for the photo sync"
        for _, src in svc.storages.items():
            gate = getattr(src, "gate", None)
            if gate is not None and gate.pages_busy():
                return "waiting while a page loads photos"
        if svc.detector is not None and pipeline.next_queued(con, svc.storages.skip()) is not None:
            return "waiting while new photos are processed"
        return None

    def _readable(self) -> bool:
        """Some storage can be read now (not every one paused, stopped or not answering)."""
        op = self.service.storages
        return any(sid not in op.skip() for sid, _ in op.items())

    def _whole(self, path, name, sid, unreadable: set) -> bytes | None:
        """One of the Gallery's small pictures; None when a page made it meanwhile or the photo can't be read."""
        cache = self.service.gallery_cache
        with photocache.making("gallery-" + name):       # the same lock the Gallery takes (gallery_web.py)
            if cache.get(name) is not None:
                return None
            try:
                data = gallery.picture(gallery.read(self.service.source_for(sid), path), gallery.THUMB_PX)
            except gallery.CantOpen as e:
                if e.kind in (photocache.NOT_CONNECTED, photocache.SOURCE_ERROR):
                    unreadable.add(sid)
                return None
            self._unkept = not cache.put(name, data)
            return None if self._unkept else data

    def run_once(self) -> int:
        """Make the missing thumbnails. Returns how many were made."""
        from . import web
        svc = self.service
        con = svc.reader()
        if self._rate() <= 0 or not self._readable():
            return 0
        todo = self.todo(con)
        if not todo:
            return 0
        self.job = svc.jobs.begin("thumbnails", "Making thumbnails", len(todo), cancel=CANCEL)
        made = done = 0
        stopped = None
        self._unkept = False
        op = svc.storages                          # the storages opened now: they change, the run starts over
        unreadable: set[int] = set()
        try:
            with pool.reading_as(pool.WARM):
                for pid, path, size, box, name, sid in todo:
                    if sid in op.skip() or sid in unreadable:
                        done += 1                       # its storage can't be read now: when it answers, kicked again
                        continue
                    while not (self._stop.is_set() or self._cancel.is_set()):
                        why = self._why_wait(con)
                        if why is None:
                            break
                        if why == "off":
                            self._cancel.set()
                            break
                        self.job.update(note=why[0].upper() + why[1:])
                        self._sleep(IDLE_CHECK)
                    if self._stop.is_set() or self._cancel.is_set():
                        stopped = "cancelled"
                        break
                    if svc.storages is not op:         # a storage changed: start over
                        stopped = "the photo source changed"
                        self._want.set()
                        break
                    self.job.update(note="")
                    f = photocache.cache_dir(svc.settings.data_dir) / f"{name}.jpg"
                    data = None
                    if box == WHOLE:                    # these are last: nothing after them needs doing
                        self.no_room = not svc.gallery_cache.room()
                        if not self.no_room:
                            data = self._whole(path, name, sid, unreadable)
                        if self.no_room or self._unkept:
                            stopped = "no room on the disk for more of the Gallery's pictures"
                            break
                        if all(x in unreadable or x in op.skip() for x, _ in op.items()):
                            stopped = "the photo source can't be read"
                            break
                        if data is not None:
                            made += 1
                            self.made += 1
                            if self._rate() > 0:
                                self._sleep(size / (self._rate() * 1_000_000))
                        done += 1
                        self.job.update(done)
                        continue
                    with photocache.making(name):       # the same lock a page takes for this thumbnail
                        if not f.exists():              # a page may have made it meanwhile
                            try:
                                data = web.render(svc.source_for(sid), path, box, web.THUMB_PX, crop=True)
                            except web.Unavailable as e:
                                if e.kind in (photocache.NOT_CONNECTED, photocache.SOURCE_ERROR):
                                    unreadable.add(sid)     # the next poll that reaches it kicks it again
                                    if all(x in unreadable or x in op.skip() for x, _ in op.items()):
                                        stopped = "the photo source can't be read"
                                        break
                            if data is not None and photocache.store(svc.settings.data_dir, name, data) is not None:
                                made += 1
                                self.made += 1
                    if data is not None:
                        rate = self._rate()
                        if rate > 0:
                            self._sleep(size / (rate * 1_000_000))      # gentle on a slow source
                    done += 1
                    self.job.update(done)
        finally:
            self.job.end("cancelled" if stopped == "cancelled" else "stopped" if stopped else None)
            self.job = None
        self.last_run = {"made": made, "checked": done, "total": len(todo), "stopped": stopped}
        log.info("background thumbnails: %d made, %d of %d done%s", made, done, len(todo),
                 f" ({stopped})" if stopped else "")
        return made
