"""Settings → Photos & storage → Folders & cameras: every storage, its top folders, which are read and the camera of each.

- overview: each storage read now (storages.py) with its top folders: the ones in the storage (one look at its top
  level, never a full listing) and the ones the server has photos from. Per folder: its place in plain words
  ("NAS › creek"), its photos here, read or not, and its camera (the one given to it, else the camera the same
  folder on another storage is given to, else the camera most of its photos are on, else the camera named like the
  folder: the old rule, so nothing changes until the owner picks). The same folder on two storages (a cloud copy of
  the NAS) is one camera unless the owner picks another for one of them, so its photos count once.
- save: the owner's checkboxes and picks. A folder given to another camera takes its photos along, with their results
  (photosync.move_photos: nothing is processed again); a new camera gets the name the owner typed. An unchecked
  folder isn't read any more; its photos and results stay (Sync photos with storage removes them, after asking).
- the storages themselves: add one, stop or start reading one, pick the default, remove one (keeping its photos
  and results, or removing them).

Admin only (the central guard refuses share keys: access.SHARE_ROUTES lists none of these). Nothing is written to
a storage here: storages are only listed.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, wait

from . import db, hashfill, imports, photosync, pipeline, storage, storages
from .sources import TOP, camera_name, camera_of, default_camera, top_like

log = logging.getLogger(__name__)

TOP_TTL = 60            # seconds a storage's top-level listing is reused
TOP_WAIT = 15           # seconds the card waits for the listings; slower ones show the folders known so far
FOLDERS_MAX = 300       # folders shown per storage
MAIN_NAME = "Photos at the top and in dated folders"
LOOSE_NAME = "Loose photos at the top"     # not read until the owner picks their camera (pipeline.main_waits)


class FolderError(ValueError):
    pass


class Busy(RuntimeError):
    """Save couldn't start: another change to the photos holds the lock (service.save_folders)."""


class Overview:
    """The card's data, with the storages' top-level listings cached for TOP_TTL."""

    def __init__(self, service):
        self.service = service
        self._cache: dict[int, tuple[float, set[str] | None, str | None]] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="folders")
        self._pending: dict[int, tuple[object, int]] = {}
        self._gen: dict[int, int] = {}          # per storage: bumped by forget, so a listing begun before isn't kept

    def forget(self, sid: int | None = None):
        with self._lock:
            for s in (list(self._gen) if sid is None else [sid]):
                self._gen[s] = self._gen.get(s, 0) + 1
            if sid is None:
                self._cache.clear()
            else:
                self._cache.pop(sid, None)

    def _tops(self, sids: list[int], fresh: bool) -> dict[int, tuple[set[str] | None, str | None]]:
        """sid -> (top folder keys or None when not known yet, error). One listing per storage at a time."""
        now = time.monotonic()
        futs = {}
        with self._lock:
            for sid in sids:
                c = self._cache.get(sid)
                if c and not fresh and now - c[0] < TOP_TTL:
                    continue
                gen = self._gen.setdefault(sid, 0)
                f, fgen = self._pending.get(sid, (None, None))
                if f is None or f.done() or fgen != gen:         # none running, or one begun before a forget
                    f = self._pool.submit(self._list, sid, gen)
                    self._pending[sid] = (f, gen)
                futs[sid] = f
        if futs:
            wait(list(futs.values()), timeout=TOP_WAIT)
        with self._lock:
            out = {sid: (self._cache[sid][1], self._cache[sid][2]) if sid in self._cache else (None, None)
                   for sid in sids}
        for sid, f in futs.items():
            # the listing this call waited for, even when a forget (a quick look at the storage ending, another
            # storage added) dropped it from the cache meanwhile: before, the card then showed no folders at all
            if f.done() and f.exception() is None:
                out[sid] = f.result()
        return out

    def _list(self, sid: int, gen: int = 0) -> tuple[set[str] | None, str | None]:
        src = self.service.source_for(sid)
        try:
            keys, err = set(src.top()), None
        except Exception as e:                      # offline, paused: the folders known so far still show
            keys, err = None, str(e)[:300]
        with self._lock:
            if self._gen.get(sid, 0) == gen:        # forgotten meanwhile: not kept for the next look
                self._cache[sid] = (time.monotonic(), keys, err)
        return keys, err

    def get(self, fresh: bool = False) -> dict:
        svc = self.service
        con = svc.reader()
        sts = svc.storage_status()
        readable = [st["id"] for st in sts if st["state"] in ("ok", "waiting")]
        tops = self._tops(readable, fresh)
        counts: dict[int, Counter] = defaultdict(Counter)
        copies: dict[int, Counter] = defaultdict(Counter)     # the same file as a photo counted already
        on: dict[tuple[int, str], Counter] = defaultdict(Counter)
        for sid, f, cam, n, dup in folder_counts(con):
            counts[sid][f] += n
            copies[sid][f] += dup
            on[sid, f][cam] += n
        rows = {(r[0], r[1]): (r[2], r[3]) for r in
                con.execute("SELECT source_id, folder, camera, read FROM folder_cameras")}
        follows = {st["id"]: pipeline.inherited_map(con, st["id"]) for st in sts}
        cams = {c["camera"] for c in photosync.camera_list(con)}
        out = []
        for st in sts:
            sid = st["id"]
            keys, err = tops.get(sid, (None, None))
            names = set(counts[sid]) | {f for (s2, f) in rows if s2 == sid} | (keys or set())
            folders = []
            for f in sorted(names, key=lambda x: (x == TOP, x.lower())):
                if f == TOP and keys is not None and f not in keys:
                    continue        # the top holds no photos now: no row (photos moved from it keep their results)
                if f == TOP and not counts[sid][f] and _no_photos_left(svc, sid):
                    continue        # only videos or hidden files left there (a tidy's last look says so)
                mapped, read = rows.get((sid, f), (None, 1))
                cam = mapped or follows[sid].get(f) or (on[sid, f].most_common(1)[0][0] if on[sid, f] else
                                                        default_camera(f))
                waits = f == TOP and pipeline.main_waits(con, sid)
                folders.append({"folder": f, "top": f == TOP,
                                "name": (LOOSE_NAME if waits else MAIN_NAME) if f == TOP else f,
                                "place": storages.place(st["short"], f), "photos": counts[sid][f],
                                "copies": copies[sid][f],
                                "read": bool(read) and not waits, "camera": None if waits else cam,
                                "camera_exists": not waits and cam in cams, "waiting": waits,
                                "new_camera_name": camera_name(f),
                                "in_storage": None if keys is None else f in keys,
                                "new": keys is not None and f in keys and not counts[sid][f] and (sid, f) not in rows})
            more = max(0, len(folders) - FOLDERS_MAX)
            top_there = keys is not None and TOP in keys
            tidy = svc.tidy.brief(con, sid, top_there, pipeline.main_waits(con, sid)) if st["enabled"] else None
            out.append({**st, "folders": folders[:FOLDERS_MAX], "folders_more": more, "tidy": tidy,
                        "top_there": top_there,
                        "listed": keys is not None, "list_error": err if keys is None and st["state"] in
                        ("ok", "waiting") else None})
        active = [st for st in sts if st["enabled"]]
        fp = hashfill.progress(con, svc.storages.skip())
        return {"storages": out, "cameras": photosync.camera_list(con), "show_default": len(active) > 1,
                "default": svc.storages.default, "default_note": storages.note(con),
                "fingerprints": fp if not fp["finished"] else None,
                "imports_waiting": svc.forward.status() if svc.forward.state.get("waiting") else None,
                "library": {"spec": storage.library_source(svc.settings),
                            "added": storages.by_spec(con, storage.library_source(svc.settings)) is not None}}


# A path 'x/.../name' is in top folder x, as camera_of reads it: grouped by that in SQL. Any other path (no folder,
# starting with '/' or './', ending in '/' or '/.') goes to camera_of whole.
_FOLDER_OK = ("instr(path, '/') > 1 AND substr(path, 1, 2) != './' AND path NOT LIKE '%/' AND path NOT LIKE '%/.'")
FOLDER_COUNTS_SQL = (
    f"SELECT source_id, CASE WHEN {_FOLDER_OK} THEN substr(path, 1, instr(path, '/') - 1) END, "
    f"CASE WHEN {_FOLDER_OK} THEN NULL ELSE path END AS odd, camera, count(*), sum(status = 'duplicate') "
    "FROM photos GROUP BY 1, 2, odd, camera ORDER BY min(photo_id)")


def folder_counts(con) -> list[tuple]:
    """(storage, top folder, camera, photos, copies) for every photo, as camera_of(path) of each would count them,
    in the order of each group's first photo (so ties in Counter.most_common break as before). Grouped in SQL:
    camera_of on every path was most of the Folders & cameras page's time with many photos."""
    return [(sid, camera_of(top + "/x" if top is not None else odd), cam, n, dup)
            for sid, top, odd, cam, n, dup in con.execute(FOLDER_COUNTS_SQL)]


def _no_photos_left(svc, sid: int) -> bool:
    sc = svc.tidy.scanned(sid)
    return bool(sc) and not sc.get("error") and sc.get("photos") == 0 and not sc.get("cut")


# --------------------------------------------------------------------------- the owner's picks
def new_camera_id(con, name: str) -> str:
    """A camera id for a camera the owner names: a safe folder name, never a date, unique."""
    cam = imports.clean_camera(name)
    if not cam or top_like(cam):
        raise FolderError("a camera name can't be empty, look like a date or be a memory card's folder name "
                          "(DCIM, 100MEDIA): that's how the top of a storage is read")
    base, n = cam, 1
    while con.execute("SELECT 1 FROM cameras WHERE camera = ?", (cam,)).fetchone():
        n += 1
        cam = f"{base}-{n}"
    return cam


FOLDER_OK = re.compile(r"^[^/\\\x00-\x1f]{1,255}$")


def save(con, s, picks: list[dict]) -> dict:
    """Apply the owner's checkboxes and camera picks, inside the caller's transaction. picks: [{storage, folder, read,
    camera (an id there now, or None: the camera named like the folder), new_name (a new camera)}]."""
    known = {r["source_id"] for r in storages.rows(con)}
    before = {sid: pipeline.folder_map(con, sid) for (sid,) in con.execute("SELECT DISTINCT source_id FROM photos")}
    cams = {r[0] for r in con.execute("SELECT camera FROM cameras")}
    added, moved, on, off, targets, left = [], 0, 0, 0, set(), set()
    for p in picks:
        sid, folder = p.get("storage"), str(p.get("folder") or "")
        if sid not in known:
            raise FolderError("that storage isn't there any more: reload the page")
        if folder != TOP and (not FOLDER_OK.match(folder) or folder.startswith(".")):
            raise FolderError(f"'{folder[:60]}' isn't a folder name")
        new_name = (p.get("new_name") or "").strip()
        if folder == TOP and not new_name and not p.get("camera") and not _top_read(con, sid):
            if p.get("read", True):          # never a camera made up from the top of a storage
                raise FolderError("pick the camera the loose photos at the top are from")
            con.execute("INSERT INTO folder_cameras (source_id, folder, camera, read) VALUES (?, ?, NULL, 0) "
                        "ON CONFLICT (source_id, folder) DO UPDATE SET read = 0", (sid, TOP))
            continue
        if new_name:
            cam = new_camera_id(con, new_name)
            pipeline.ensure_camera(con, cam, s)
            con.execute("UPDATE cameras SET name = ?, name_set = 1 WHERE camera = ?", (new_name[:64], cam))
            cams.add(cam)
            added.append(cam)
        else:
            cam = p.get("camera") or default_camera(folder)
            if cam not in cams:
                if cam != default_camera(folder):
                    raise FolderError(f"there's no camera '{cam}' any more: reload the page")
                pipeline.ensure_camera(con, cam, s)
                cams.add(cam)
                added.append(cam)
        read = bool(p.get("read", True))
        was = con.execute("SELECT read FROM folder_cameras WHERE source_id = ? AND folder = ?",
                          (sid, folder)).fetchone()
        was_read = True if was is None else bool(was[0])
        on += read and not was_read
        off += was_read and not read
        default = pipeline.inherited_map(con, sid).get(folder, default_camera(folder))   # as on another storage
        if cam == default and read and folder != TOP:     # the top keeps its row: the owner picked its camera
            con.execute("DELETE FROM folder_cameras WHERE source_id = ? AND folder = ?", (sid, folder))
        else:
            con.execute("INSERT INTO folder_cameras (source_id, folder, camera, read) VALUES (?, ?, ?, ?) ON CONFLICT "
                        "(source_id, folder) DO UPDATE SET camera = excluded.camera, read = excluded.read",
                        (sid, folder, None if cam == default else cam, int(read)))
        targets.add(cam)
        rows = [r for r in con.execute("SELECT photo_id, path, camera, cam_time FROM photos WHERE source_id = ?",
                                       (sid,)) if camera_of(r["path"]) == folder and r["camera"] != cam]
        photosync.move_photos(con, s, [(r, cam) for r in rows])
        moved += len(rows)
        left |= {r["camera"] for r in rows}
    removed = photosync.drop_empty_cameras(con, targets, only=left) if left else []
    follow = photosync.follow_folders(con, s, before)       # the same folder on the other storages goes along
    return {"moved": moved + follow["moved"], "cameras_added": added,
            "cameras_removed": sorted(set(removed) | set(follow["cameras_removed"])), "read_on": on, "read_off": off}


def _top_read(con, sid: int) -> bool:
    """The top of storage sid has a camera already: one picked for it here, or photos there read before the top
    waited for a pick (a server from before then: "Main camera")."""
    r = con.execute("SELECT camera FROM folder_cameras WHERE source_id = ? AND folder = ?", (sid, TOP)).fetchone()
    if r is not None and r[0]:
        return True
    return not pipeline.main_waits(con, sid) and r is None


def remove_storage(con, s, sid: int, drop_photos: bool) -> dict:
    """Stop reading a storage for good. Its photos and results stay (shown from the thumbnails already made), or,
    with drop_photos, go with their results. Nothing is changed in the storage itself."""
    ids = [r[0] for r in con.execute("SELECT photo_id FROM photos WHERE source_id = ?", (sid,))]
    gone, cams = 0, []
    if drop_photos and ids:
        gone = photosync.remove_photos(con, s, ids, sid)
        cams = photosync.drop_empty_cameras(con, set(), only={r[0] for r in con.execute(
            "SELECT camera FROM cameras")})
        con.execute("DELETE FROM forecasts WHERE selection != ''")
        db.set_meta(con, "counts_changed_at", db.now_local(s.zone))
    if drop_photos:
        con.execute("DELETE FROM folder_cameras WHERE source_id = ?", (sid,))
    storages.remove(con, sid)
    return {"photos_removed": gone, "photos_kept": 0 if drop_photos else len(ids), "cameras_removed": cams}
