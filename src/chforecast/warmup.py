"""Background thumbnails: the thumbnails of every sighting are made ahead, so pages show them from the cache
instead of waiting for the photo source (a slow NAS can take seconds a photo).

When: at start (it carries on where it was: thumbnails already in the cache are skipped, so nothing is made twice),
after the photo source changes, after a restore or merge or a cache clear, and after new photos are processed.
What: the photos the pages show first (photocheck.first_shown: the newest bucks and sightings), then every other
sighting's photo, newest first. The same cache names as the pages use (photocache.key), so a page finds them.
How gently: one photo at a time, at the lowest priority (pages, then the detector, go first: sources/pool.py),
paused while a page is reading photos, while photos wait for the detector, and while "Rebuild thumbnails and check
photo links" runs, and throttled to Settings → "Background thumbnails (MB/s)" (0 turns it off).
It shows as a job, "Making thumbnails: X of Y", with Cancel; cancelled, it waits for the next reason to run.
"""
from __future__ import annotations

import logging
import threading
import time

from . import photocache, pipeline
from .sources import pool

log = logging.getLogger(__name__)

CANCEL = "web/api/thumbs/warmup/cancel"
IDLE_CHECK = 3.0                  # seconds between looks at whether it may go on, while paused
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

    # ---------------------------------------------------------------- control
    def kick(self, new_photos: bool = False):
        """There may be thumbnails to make: a new source, a cleared cache, a restart, or (new_photos) photos just
        processed. After Cancel, only the first three start it again."""
        if new_photos and self._cancel.is_set():
            return
        self._cancel.clear()
        self._want.set()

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
        return float(getattr(self.service.settings, "thumb_warmup_mb_s", DEFAULT_MB_S) or 0)

    def todo(self, con) -> list[tuple[int, str, int, tuple | None, str]]:
        """(photo_id, path, size, box, cache name) of every sighting's photo without a cached thumbnail, in order."""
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
            row = con.execute("SELECT path, size FROM photos WHERE photo_id = ?", (pid,)).fetchone()
            det = con.execute("SELECT x, y, w, h FROM detections WHERE photo_id = ? AND cat = 'animal' "
                              "ORDER BY conf DESC LIMIT 1", (pid,)).fetchone()
            box = tuple(det) if det else None
            name = photocache.key(s.source, row["path"], row["size"], box, web.THUMB_PX)
            if not (d / f"{name}.jpg").exists():
                out.append((pid, row["path"], row["size"], box, name))
        return out

    def _why_wait(self, con) -> str | None:
        """Why it should wait now, or None to go on."""
        svc = self.service
        if getattr(svc.source, "paused", False):
            return "the photo source is paused"
        if self._rate() <= 0:
            return "off"
        checker = getattr(svc, "photo_check", None)
        if checker is not None and checker.running():
            return "waiting for the photo link check"
        gate = getattr(svc.source, "gate", None)
        if gate is not None and gate.pages_busy():
            return "waiting while a page loads photos"
        if svc.detector is not None and pipeline.next_queued(con) is not None:
            return "waiting while new photos are processed"
        return None

    def run_once(self) -> int:
        """Make the missing thumbnails. Returns how many were made."""
        from . import web
        svc = self.service
        con = svc.reader()
        if self._rate() <= 0 or getattr(svc.source, "paused", False):
            return 0
        todo = self.todo(con)
        if not todo:
            return 0
        self.job = svc.jobs.begin("thumbnails", "Making thumbnails", len(todo), cancel=CANCEL)
        made = done = 0
        stopped = None
        spec = svc.settings.source
        try:
            with pool.reading_as(pool.WARM):
                for pid, path, size, box, name in todo:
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
                    if svc.settings.source != spec:         # the cache names change with it: start over
                        stopped = "the photo source changed"
                        self._want.set()
                        break
                    self.job.update(note="")
                    f = photocache.cache_dir(svc.settings.data_dir) / f"{name}.jpg"
                    data = None
                    with photocache.making(name):       # the same lock a page takes for this thumbnail
                        if not f.exists():              # a page may have made it meanwhile
                            try:
                                data = web.render(svc.source, path, box, web.THUMB_PX, crop=True)
                            except web.Unavailable as e:
                                if e.kind in (photocache.NOT_CONNECTED, photocache.SOURCE_ERROR):
                                    stopped = "the photo source can't be read"
                                    break               # the next poll that reaches it kicks it again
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
            self.job.end()
            self.job = None
        self.last_run = {"made": made, "checked": done, "total": len(todo), "stopped": stopped}
        log.info("background thumbnails: %d made, %d of %d done%s", made, done, len(todo),
                 f" ({stopped})" if stopped else "")
        return made
