"""Settings → Photos → Photo source → "Sync photos with storage": make the server's photos match the storage.

The check (photocheck.py) lists the storage once (names and sizes only) and keeps that listing. This module turns
it into a preview (folder_stats: each top folder, its photos and the camera it's read as) and, when the owner
presses Sync, applies it in one transaction (apply):

1. Photos the server has that the listing hasn't are removed with their results (sightings, detections, boxes,
   visits rebuilt). A photo added or queued after the listing was made is kept: the listing can't know it.
2. Each top folder of the storage goes to the camera the owner picked: one already there, or a new camera named
   like the folder. A folder given to another camera is kept in folder_cameras, so new photos in it land on that
   camera too (pipeline.camera_for). Processed photos whose camera changes move with their sightings; their
   times are worked out again when the clock setting differs. No photo is processed again for a move.
3. Photos in the listing the server hasn't, and photos whose size changed, are queued (pipeline.queue_entries).
4. Cameras left without photos go (unless an SD card is assigned to one), and leave share keys' camera lists.

Nothing is written to the storage: it is only listed. When the listing has none of the server's photos, the
removal needs the owner's explicit yes (remove_all), since that's what an empty or wrong folder looks like.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime

from . import astro, db, pipeline
from .reroot import _share_keys
from .sources import Entry, camera_name, camera_of

NEW = "+new"                 # the picker's "new camera named like the folder"
FOLDERS_MAX = 500            # top folders shown in the preview


class SyncError(ValueError):
    pass


def folder_stats(con, listing: dict[str, int], sid: int = 1) -> list[dict]:
    """Each top folder in the listing: its photos, how many the server has (same size), changed size or new, the
    cameras those it has are on, and the camera the folder is read as now (a folder given to a camera, else the
    camera most of its known photos are on, else the camera named like the folder)."""
    known = {r["path"]: (r["size"], r["camera"]) for r in con.execute("SELECT path, size, camera FROM photos "
                                                                  "WHERE source_id = ?", (sid,))}
    fmap = pipeline.folder_map(con, sid)
    out: dict[str, dict] = {}
    for path, size in listing.items():
        f = camera_of(path)
        st = out.setdefault(f, {"folder": f, "name": _folder_name(f), "files": 0, "found": 0, "changed": 0, "new": 0,
                                "cameras": Counter()})
        st["files"] += 1
        k = known.get(path)
        if k is None:
            st["new"] += 1
            continue
        st["found" if k[0] == size else "changed"] += 1
        st["cameras"][k[1]] += 1
    for f, st in out.items():
        st["camera"] = fmap.get(f) or (st["cameras"].most_common(1)[0][0] if st["cameras"] else f)
        st["cameras"] = dict(st["cameras"])
    return sorted(out.values(), key=lambda st: (st["folder"] == "main", st["folder"].lower()))


def _folder_name(f: str) -> str:
    return "Photos at the top and in dated folders" if f == "main" else f


def camera_list(con) -> list[dict]:
    """The cameras there now, for the preview's pickers: name, property, photos, and whether an SD card is
    assigned to it (then it stays even without photos)."""
    cards = {r[0] for r in con.execute("SELECT DISTINCT camera FROM card_cameras")}
    n = Counter({r[0]: r[1] for r in con.execute("SELECT camera, count(*) FROM photos WHERE status != 'duplicate' "
                                                 "GROUP BY camera")})     # a copy (another storage) counts once
    return [{"camera": r["camera"], "name": r["name"] or camera_name(r["camera"]), "property": r["pname"] or "",
             "photos": n[r["camera"]], "sd_card": r["camera"] in cards}
            for r in con.execute("SELECT c.camera, c.name, p.name AS pname FROM cameras c LEFT JOIN properties p "
                                 "ON p.property_id = c.property_id ORDER BY lower(c.name), c.camera")]


def targets(con, listing: dict[str, int], mapping: dict[str, str] | None, sid: int = 1) -> dict[str, str]:
    """Folder -> camera: the owner's picks over the preview's defaults. A pick is a camera there now, or NEW."""
    cams = {r[0] for r in con.execute("SELECT camera FROM cameras")}
    out = {st["folder"]: st["camera"] for st in folder_stats(con, listing, sid)}
    for f, c in (mapping or {}).items():
        if f not in out:
            raise SyncError(f"the folder '{f}' isn't in the storage's listing any more: check the storage again")
        if c == NEW:
            c = f
        elif c not in cams:
            raise SyncError(f"there's no camera '{c}' any more: check the storage again")
        out[f] = c
    return out


def apply(con, s, listing: dict[str, int], listed_at: str, mapping: dict[str, str] | None = None,
          remove_all: bool = False, max_id: int | None = None, sid: int = 1) -> dict:
    """Sync the database with a listing (path -> size) made at listed_at, when max_id was the highest photo id
    (None: no limit), inside the caller's transaction. mapping: folder -> camera id or NEW, for the folders the
    owner changed. Only storage sid's photos and folders. Raises SyncError when it can't be done."""
    target = targets(con, listing, mapping, sid)
    rows = con.execute("SELECT photo_id, path, size, camera, cam_time, queued_at FROM photos WHERE source_id = ?",
                       (sid,)).fetchall()
    gone = [r["photo_id"] for r in rows if r["path"] not in listing and r["queued_at"] <= listed_at
            and (max_id is None or r["photo_id"] <= max_id)]
    if gone and len(gone) == len(rows) and not remove_all:
        raise SyncError(f"the storage has none of the {len(gone):,} photos the server knows: if that's right, tick "
                        "the box to remove them all; otherwise check that the photo source is the right folder")
    cams = {r["camera"]: dict(r) for r in con.execute("SELECT * FROM cameras")}
    cams_before = cams

    # 1. photos no longer in the storage, with their results
    remove_photos(con, s, gone, sid)

    # 2. folders to cameras: new cameras, the owner's picks kept, photos moved
    added = []
    for c in sorted(set(target.values())):
        if c not in cams:
            pipeline.ensure_camera(con, c, s)
            added.append(c)
    con.execute("DELETE FROM folder_cameras WHERE source_id = ? AND read = 1", (sid,))   # unticked ones stay
    inherited = pipeline.inherited_map(con, sid)       # a folder as on the other storages needs no row of its own
    con.executemany("INSERT INTO folder_cameras (source_id, folder, camera) VALUES (?, ?, ?) ON CONFLICT "
                    "(source_id, folder) DO UPDATE SET camera = excluded.camera",
                    [(sid, f, c) for f, c in sorted(target.items()) if c != inherited.get(f, f)])
    moves = [(r, target[camera_of(r["path"])]) for r in rows
             if r["path"] in listing and r["camera"] != target[camera_of(r["path"])]]
    move_photos(con, s, moves, after=False)

    # 3. new photos, and photos whose size changed
    queued = pipeline.queue_entries(con, [Entry(p, n) for p, n in sorted(listing.items())], s, retry_failed=True,
                                    sid=sid)

    # 4. cameras left without photos
    removed = drop_empty_cameras(con, set(target.values()))

    if moves:
        _regroup_moved(con, s, moves, cams_before)
    if gone or moves or removed:
        con.execute("DELETE FROM forecasts WHERE selection != ''")     # keyed by camera ids: built again when asked
        db.set_meta(con, "counts_changed_at", db.now_local(s.zone))
    return {"removed": len(gone), "queued": queued, "moved": len(moves), "cameras_added": added,
            "cameras_removed": removed}


# --------------------------------------------------------------------------- shared with Folders & cameras (folders.py)
def remove_photos(con, s, ids, sid: int | None = None) -> int:
    """Remove these photos and their results (sightings, boxes, visits rebuilt), inside the caller's transaction.
    Never anything in a storage."""
    if not ids:
        return 0
    con.execute("CREATE TEMP TABLE IF NOT EXISTS sync_gone (photo_id INTEGER PRIMARY KEY)")
    con.execute("DELETE FROM sync_gone")
    con.executemany("INSERT INTO sync_gone VALUES (?)", [(p,) for p in ids])
    vids = {r[0] for r in con.execute("SELECT DISTINCT visit_id FROM sightings WHERE visit_id IS NOT NULL AND "
                                      "photo_id IN (SELECT photo_id FROM sync_gone)")}
    con.execute("DELETE FROM sightings WHERE photo_id IN (SELECT photo_id FROM sync_gone)")
    pipeline.regroup(con, vids, s)
    con.execute("UPDATE visits SET best_photo_id = NULL WHERE best_photo_id IN (SELECT photo_id FROM sync_gone)")
    con.execute("DELETE FROM uploaded_files WHERE path IN (SELECT path FROM photos WHERE photo_id IN "   # uploadable
                "(SELECT photo_id FROM sync_gone))" + ("" if sid is None else f" AND source_id = {int(sid)}"))
    con.execute("DELETE FROM photos WHERE photo_id IN (SELECT photo_id FROM sync_gone)")   # detections cascade
    con.execute("DROP TABLE sync_gone")
    return len(ids)


def move_photos(con, s, moves, after: bool = True) -> None:
    """Photos to other cameras ((row with photo_id, camera, cam_time; new camera) pairs) with their sightings,
    inside the caller's transaction. Nothing is processed again: a time is worked out again only when the clock
    setting differs. after: also regroup visits and drop cached forecasts (apply does that itself)."""
    if not moves:
        return
    cams = {r["camera"]: dict(r) for r in con.execute("SELECT * FROM cameras")}
    con.executemany("UPDATE photos SET camera = ? WHERE photo_id = ?", [(new, r["photo_id"]) for r, new in moves])
    con.executemany("UPDATE sightings SET camera = ? WHERE photo_id = ?", [(new, r["photo_id"]) for r, new in moves])
    for r, new in moves:            # on a camera with another clock setting: its time as the worker would work it out
        a, b = cams.get(r["camera"]), cams[new]
        if not r["cam_time"] or a is None or (a["clock"], a["offset_hours"]) == (b["clock"], b["offset_hours"]):
            continue
        ts = astro.corrected_time(datetime.strptime(r["cam_time"], pipeline.ISO), b["clock"], b["offset_hours"],
                                  s.zone).strftime(pipeline.ISO)
        con.execute("UPDATE photos SET ts = ? WHERE photo_id = ?", (ts, r["photo_id"]))
        con.execute("UPDATE sightings SET ts = ? WHERE photo_id = ?", (ts, r["photo_id"]))
    settle_copies(con, {r["camera"] for r, _ in moves} | {new for _, new in moves})
    if after:
        _regroup_moved(con, s, moves, cams)
        con.execute("DELETE FROM forecasts WHERE selection != ''")
        db.set_meta(con, "counts_changed_at", db.now_local(s.zone))


def settle_copies(con, cameras) -> tuple[int, int]:
    """After photos changed camera: the same photo twice on one camera (its camera time and size, as process_one
    tells copies apart: the same card on two storages, or in two folders) counts once. The copies become
    'duplicate' and lose their results (the one kept: one with taught labels, else the first one processed). A
    'duplicate' left without its photo on its camera is queued to be processed as a photo of its own. Inside the
    caller's transaction; the caller regroups the visits of these cameras' properties (_regroup_moved).
    Returns (copies marked, photos queued)."""
    cams = sorted(c for c in cameras if c)
    if not cams:
        return 0, 0
    q = ",".join("?" * len(cams))
    taught = {r[0] for r in con.execute("SELECT DISTINCT photo_id FROM user_labels WHERE photo_id IS NOT NULL")}
    first: dict[tuple, int] = {}
    copies = []
    for r in sorted(con.execute(f"SELECT photo_id, camera, cam_time, size FROM photos WHERE status = 'done' AND "
                                f"cam_time IS NOT NULL AND camera IN ({q})", cams),
                    key=lambda r: (r["photo_id"] not in taught, r["photo_id"])):
        k = (r["camera"], r["cam_time"], r["size"])
        if k in first:
            copies.append(r["photo_id"])
        else:
            first[k] = r["photo_id"]
    if copies:
        con.execute("CREATE TEMP TABLE IF NOT EXISTS sync_copies (photo_id INTEGER PRIMARY KEY)")
        con.execute("DELETE FROM sync_copies")
        con.executemany("INSERT INTO sync_copies VALUES (?)", [(p,) for p in copies])
        con.execute("DELETE FROM sightings WHERE photo_id IN (SELECT photo_id FROM sync_copies)")
        con.execute("DELETE FROM detections WHERE photo_id IN (SELECT photo_id FROM sync_copies)")
        con.execute("UPDATE visits SET best_photo_id = NULL WHERE best_photo_id IN (SELECT photo_id FROM sync_copies)")
        con.execute("UPDATE photos SET status = 'duplicate' WHERE photo_id IN (SELECT photo_id FROM sync_copies)")
        con.execute("DROP TABLE sync_copies")
    alone = [r["photo_id"] for r in con.execute(f"SELECT photo_id, camera, cam_time, size FROM photos WHERE "
                                                f"status = 'duplicate' AND camera IN ({q})", cams)
             if (r["camera"], r["cam_time"], r["size"]) not in first]
    con.executemany("UPDATE photos SET status = 'queued', attempts = 0, error = NULL WHERE photo_id = ?",
                    [(p,) for p in alone])
    return len(copies), len(alone)


def follow_folders(con, s, before: dict[int, dict[str, str]] | None = None) -> dict:
    """Photos of folders with no camera picked on their own storage go with the same folder on another storage
    (pipeline.inherited_map), with their results, after a pick changed (before: each storage's folder_map then).
    before None: as the server read them before folders followed each other (each its own folder's camera), which
    repairs a copy of a folder that became a camera of its own. Inside the caller's transaction."""
    sids = [r[0] for r in con.execute("SELECT DISTINCT source_id FROM photos")]
    moves, left, targets = [], set(), set()
    for sid in sids:
        now = pipeline.folder_map(con, sid)
        was = (before or {}).get(sid, {})
        own = pipeline.own_folders(con, sid)
        if not now and not was:
            continue
        for r in con.execute("SELECT photo_id, path, camera, cam_time FROM photos WHERE source_id = ?", (sid,)):
            f = camera_of(r["path"])
            new, old = now.get(f, f), was.get(f, f)
            if f in own or new == old or r["camera"] != old:
                continue
            moves.append((r, new))
            left.add(old)
            targets.add(new)
    if not moves:
        return {"moved": 0, "cameras_removed": []}
    for c in sorted(targets):
        pipeline.ensure_camera(con, c, s)
    move_photos(con, s, moves)
    return {"moved": len(moves), "cameras_removed": drop_empty_cameras(con, targets, only=left - targets)}


def _regroup_moved(con, s, moves, cams_before) -> None:
    cams = {r["camera"]: dict(r) for r in con.execute("SELECT * FROM cameras")}
    pipeline.relight(con, s, sorted({new for _, new in moves}))
    props = {c["property_id"] for r, new in moves for c in (cams_before.get(r["camera"]), cams.get(new)) if c}
    for prop in sorted(props):
        pipeline.regroup_property(con, prop, s)


def drop_empty_cameras(con, keep: set, only: set | None = None) -> list[str]:
    """Cameras left with no photo go (unless an SD card is assigned to one, or it's in keep; of only these, when
    given), and leave share keys' camera lists. Returns them."""
    cards = {r[0] for r in con.execute("SELECT DISTINCT camera FROM card_cameras")}
    used = {r[0] for r in con.execute("SELECT DISTINCT camera FROM photos WHERE camera IS NOT NULL")}
    cams = [r[0] for r in con.execute("SELECT camera FROM cameras")]
    removed = sorted(c for c in cams if c not in used and c not in cards and c not in keep
                     and (only is None or c in only))
    con.executemany("DELETE FROM cameras WHERE camera = ?", [(c,) for c in removed])
    if removed:
        _share_keys(con, defaultdict(Counter), set(), set(removed))
    return removed
