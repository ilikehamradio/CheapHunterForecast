"""Fingerprints for older photos: the SHA-256 of photos processed before the server kept one (photo_hashes), so a
photo the owner moved AND renamed in a storage is known by its content too (photosync.settle_moves) and counts once.

Photos processed now get their fingerprint when they're read (pipeline.process_one). This one-time job reads the
older ones again, only to hash them, until every one has its fingerprint; then it stops by itself (it looks again
at start, when a storage changes or answers again, and once an hour: one count in the database).

How gently: one photo at a time, at the lowest read priority (sources/pool.py), a few photos then a pause,
throttled to HASH_MB_S, and only while the server is otherwise idle: no photos waiting for the detector, no look
for new photos, no "Sync photos with storage", no import, no other background job (thumbnails, animal labels),
no recount or relabel waiting, and no page reading photos. It waits again before every read.
Read-only: it reads photos through each storage's own photo source and writes only to the database.
Where it got to is the database itself (photo_hashes, and hash_backfill for the photos it couldn't read), so it
carries on after a restart. A storage that's stopped, paused or not answering is skipped and tried later; a photo
that can't be read while its storage answers (another of its photos reads fine) is tried again later, at most
MAX_TRIES times, then left out (gone from the storage: Sync photos with storage removes it). When a run hashed photos, the next look for new photos comes at once, so settle_moves
compares by content with the new fingerprints (it does at every look anyway).
Its progress shows as one line in Settings → Folders & cameras and in /api/v1/status `fingerprints`.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from datetime import datetime, timedelta

from . import db, pipeline
from .sources import pool

log = logging.getLogger(__name__)

HASH_MB_S = 2.0              # read at most this fast (a slow NAS reads ~2.5 MB/s)
BATCH = 5                    # photos read one after another...
PAUSE = 2.0                  # ...then a pause (seconds)
IDLE_CHECK = 5.0             # seconds between looks at whether it may go on, while the server is busy
RECHECK = 3600.0             # seconds between looks for photos to hash once done (or while a storage is offline)
MAX_TRIES = 3                # a photo that can't be read this often (its storage answering) is left out
RETRY_AFTER = timedelta(hours=1)
PROCESSED = ("done", "duplicate")


# --------------------------------------------------------------------------- what's left
def counts(con, skip=()) -> dict:
    """Processed photos of the storages there (not removed): total, done (fingerprinted, or left out after
    MAX_TRIES), left, and of those left, how many are on a storage that can't be read now (skip)."""
    out = {"total": 0, "done": 0, "left": 0, "waiting": 0}
    for r in con.execute(
            "SELECT p.source_id, count(*), sum(h.photo_id IS NOT NULL OR coalesce(b.tries, 0) >= ?) FROM photos p "
            "LEFT JOIN sources s ON s.source_id = p.source_id "
            "LEFT JOIN photo_hashes h ON h.photo_id = p.photo_id AND h.size = p.size "
            "LEFT JOIN hash_backfill b ON b.photo_id = p.photo_id AND b.size = p.size "
            "WHERE p.status IN ('done', 'duplicate') AND s.removed_at IS NULL GROUP BY p.source_id", (MAX_TRIES,)):
        total, done = r[1], r[2] or 0
        out["total"] += total
        out["done"] += done
        out["left"] += total - done
        if r[0] in skip:
            out["waiting"] += total - done
    return out


def progress(con, skip=()) -> dict:
    """/api/v1/status `fingerprints` and the Folders & cameras line: counts, and whether it's finished."""
    c = counts(con, skip)
    return {**c, "finished": c["left"] == 0}


def todo(con, sids, limit: int, now: str) -> list:
    """Up to limit processed photos of these storages without a fingerprint, oldest first, not tried within
    RETRY_AFTER and tried fewer than MAX_TRIES times."""
    sids = list(sids)
    if not sids:
        return []
    cutoff = (datetime.fromisoformat(now) - RETRY_AFTER).isoformat(timespec="seconds")
    return con.execute(
        "SELECT p.photo_id, p.path, p.size, p.source_id FROM photos p "
        "LEFT JOIN photo_hashes h ON h.photo_id = p.photo_id AND h.size = p.size "
        "LEFT JOIN hash_backfill b ON b.photo_id = p.photo_id AND b.size = p.size "
        f"WHERE p.status IN ('done', 'duplicate') AND p.source_id IN ({','.join('?' * len(sids))}) "
        "AND h.photo_id IS NULL AND (b.photo_id IS NULL OR (b.tries < ? AND b.tried_at < ?)) "
        "ORDER BY p.photo_id LIMIT ?", (*sids, MAX_TRIES, cutoff, limit)).fetchall()


def keep(con, pid: int, size: int, sha: str, s=None) -> bool:
    """The fingerprint read, kept if the photo is still the same file (not changed, queued or removed meanwhile).
    With the settings s: a processed photo holding the same bytes as another counts once from now on
    (pipeline.settle_same_content)."""
    with con:
        if con.execute("SELECT 1 FROM photos WHERE photo_id = ? AND size = ? AND status IN ('done', 'duplicate')",
                       (pid, size)).fetchone() is None:
            return False
        pipeline.keep_hash(con, pid, size, sha)
        con.execute("DELETE FROM hash_backfill WHERE photo_id = ?", (pid,))
        if s is not None and pipeline.same_content(con, sha, pid):
            if pipeline.settle_same_content(con, s):
                db.set_meta(con, "counts_changed_at", db.now_local(s.zone))   # the forecast is built again
    return True


def failed(con, pid: int, size: int, now: str) -> None:
    with con:
        con.execute("INSERT INTO hash_backfill (photo_id, size, tries, tried_at) VALUES (?, ?, 1, ?) ON CONFLICT "
                    "(photo_id) DO UPDATE SET tries = CASE WHEN size = excluded.size THEN tries + 1 ELSE 1 END, "
                    "size = excluded.size, tried_at = excluded.tried_at", (pid, size, now))


# --------------------------------------------------------------------------- the job
class Hasher:
    def __init__(self, service, sleep=time.sleep):
        self.service = service
        self._sleep = sleep
        self._want = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.job = None
        self.hashed = 0               # fingerprints made since start (tests, logs)
        self.last_run: dict | None = None

    def kick(self):
        """There may be photos to hash: a restart, a storage added, changed or answering again."""
        self._want.set()

    def start(self):
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="fingerprints", daemon=True)
            self._thread.start()
        self.kick()

    def stop(self, timeout: float = 5):
        self._stop.set()
        self._want.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _loop(self):
        while not self._stop.is_set():
            self._want.wait(RECHECK)
            self._want.clear()
            if self._stop.is_set():
                return
            try:
                self.run_once()
            except Exception:
                log.exception("fingerprinting older photos stopped on an unexpected error")

    def why_wait(self, con) -> str | None:
        """Why it should wait now (the server is doing something else), or None to go on."""
        svc = self.service
        facts = svc.activity.facts()
        if facts["checking"] or facts["in_pass"]:
            return "looking for or processing photos"
        if svc.photo_check.running():
            return "syncing photos with storage"
        if any(j["kind"] != "fingerprints" for j in svc.jobs.list()):
            return "another background job"
        tidy = getattr(svc, "tidy", None)
        if tidy is not None and tidy.running() is not None:
            return "moving loose photos into a folder"
        if svc.hub.active() is not None:
            return "an import"
        if svc.recount_pending or svc.reclassify_pending or svc.retime_pending:
            return "a recount"
        for _, src in svc.storages.items():
            gate = getattr(src, "gate", None)
            if gate is not None and gate.pages_busy():
                return "a page loading photos"
        if svc.detector is not None and pipeline.next_queued(con, svc.storages.skip()) is not None:
            return "new photos to process"
        return None

    def _idle(self, con) -> bool:
        """Waits until the server is idle. False if stopped meanwhile."""
        while not self._stop.is_set():
            reason = self.why_wait(con)
            if self.job:
                self.job.update(note=f"Waiting for {reason}" if reason else "")
            if reason is None:
                return True
            self._sleep(IDLE_CHECK)
        return False

    def _answers(self, con, op, sid: int, but: int) -> bool:
        """Whether storage sid reads now: one of its photos fingerprinted already reads fine (so a photo that didn't
        is gone or unreadable itself). None fingerprinted there yet: not known, so nothing is counted against it."""
        r = con.execute("SELECT p.path FROM photos p JOIN photo_hashes h ON h.photo_id = p.photo_id AND h.size = p.size "
                        "WHERE p.source_id = ? AND p.photo_id != ? ORDER BY p.photo_id DESC LIMIT 1",
                        (sid, but)).fetchone()
        if r is None:
            return False
        try:
            n = len(op.for_id(sid).read(r[0]))
        except Exception:
            return False
        self._sleep(n / (HASH_MB_S * 1_000_000))
        return True

    def run_once(self) -> int:
        """Hash the photos left on the storages that can be read now, a few at a time while the server is idle.
        Returns how many were hashed."""
        try:
            made = self._run()
        except BaseException:
            if self.job:
                self.job.end("failed")
            raise
        else:
            if self.job:
                stopped = self._stop.is_set() or self.last_run["stopped"]
                self.job.end("stopped" if stopped else "partial" if made < self.job.total else "done")
            return made
        finally:
            self.job = None

    def _run(self):
        svc = self.service
        con = svc.reader()
        op = svc.storages                       # the storages opened now: they change, the run ends
        unreadable: set[int] = set()            # failed this run before any of its photos was read: offline
        good: set[int] = set()                  # read fine this run: a failure there is the photo's own
        made = tried = 0
        stopped = None
        with pool.reading_as(pool.WARM):
            while not self._stop.is_set():
                skip = op.skip()
                sids = [sid for sid, _ in op.items() if sid not in skip and sid not in unreadable]
                batch = todo(con, sids, BATCH, db.now_local(svc.settings.zone))
                if not batch:
                    break
                for r in batch:
                    if not self._idle(con):
                        break
                    if svc.storages is not op:
                        stopped = "the storages changed"
                        break
                    sid = r["source_id"]
                    if sid in op.skip() or sid in unreadable:
                        continue
                    if self.job is None:
                        remaining = counts(con, skip)
                        self.job = svc.jobs.begin("fingerprints", "Fingerprinting older photos",
                                                  remaining["left"] - remaining["waiting"])
                    tried += 1
                    try:
                        data = op.for_id(sid).read(r["path"])
                    except Exception as e:
                        if sid in good or self._answers(con, op, sid, r["photo_id"]):
                            good.add(sid)
                            failed(con, r["photo_id"], r["size"], db.now_local(svc.settings.zone))
                            log.info("fingerprints: couldn't read %s (storage %s): %s", r["path"], sid, e)
                        else:                   # the storage itself doesn't answer: tried again later
                            unreadable.add(sid)
                            log.info("fingerprints: storage %s can't be read now, tried later: %s", sid, e)
                        continue
                    good.add(sid)
                    sha = hashlib.sha256(data).hexdigest()
                    n = len(data)
                    del data
                    if n == r["size"] and keep(con, r["photo_id"], r["size"], sha, svc.settings):
                        made += 1
                        self.hashed += 1
                        self.job.update(made)
                    elif n != r["size"]:       # the file changed: the next look queues it, the pipeline hashes it
                        failed(con, r["photo_id"], r["size"], db.now_local(svc.settings.zone))
                    self._sleep(n / (HASH_MB_S * 1_000_000))
                if self._stop.is_set() or stopped:
                    break
                self._sleep(PAUSE)
        left = counts(con, op.skip())
        self.last_run = {"hashed": made, "tried": tried, "left": left["left"], "stopped": stopped}
        if stopped:
            self._want.set()
        if made:
            log.info("fingerprints: %d older photos fingerprinted, %d of %d done%s", made, left["done"],
                     left["total"], f" ({stopped})" if stopped else "")
            poll = getattr(svc, "_poll_now", None)
            if poll is not None and not self._stop.is_set():
                poll.set()                      # compare by content with the new fingerprints now
        return made
