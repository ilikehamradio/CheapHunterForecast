"""Settings → Advanced → "Sync photos with storage": make the server's photos match the storage.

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

from . import astro, db, pipeline
from .reroot import _share_keys
from .sources import TOP, Entry, camera_name, camera_of, default_camera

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
        st["camera"] = fmap.get(f) or (st["cameras"].most_common(1)[0][0] if st["cameras"] else default_camera(f))
        st["cameras"] = dict(st["cameras"])
    return sorted(out.values(), key=lambda st: (st["folder"] == TOP, st["folder"].lower()))


def _folder_name(f: str) -> str:
    return "Photos at the top and in dated folders" if f == TOP else f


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
            c = default_camera(f)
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
    if pipeline.main_waits(con, sid) and TOP not in (mapping or {}):
        target.pop(TOP, None)        # loose photos at the top wait for their camera: none is made up for them
    # photos moved inside the storage keep their results, on the camera their new folder goes to
    settle_moves(con, s, listing, sid, listed_at, cam_for=lambda p: target.get(camera_of(p)))
    rows = con.execute("SELECT photo_id, path, size, camera, cam_time, queued_at FROM photos WHERE source_id = ?",
                       (sid,)).fetchall()
    gone = [r["photo_id"] for r in rows if r["path"] not in listing and r["queued_at"] <= listed_at
            and (max_id is None or r["photo_id"] <= max_id)]
    if gone and len(gone) == len(rows) and not remove_all:
        raise SyncError(f"the storage has none of the {len(gone):,} photos the server knows: if that's right, check "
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
    con.execute("DELETE FROM folder_cameras WHERE source_id = ? AND read = 1", (sid,))   # unchecked ones stay
    inherited = pipeline.inherited_map(con, sid)       # a folder as on the other storages needs no row of its own
    dflt = lambda f: inherited.get(f, default_camera(f))
    con.executemany("INSERT INTO folder_cameras (source_id, folder, camera) VALUES (?, ?, ?) ON CONFLICT "
                    "(source_id, folder) DO UPDATE SET camera = excluded.camera",
                    [(sid, f, c if c != dflt(f) else None) for f, c in sorted(target.items())
                     if c != dflt(f) or f == TOP])   # the top keeps a row: its camera is set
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
    Never anything in a storage. A copy of a removed photo (the same card on another storage, or in another folder:
    'duplicate', counted through the one removed) is queued to count as a photo of its own (settle_copies)."""
    if not ids:
        return 0
    con.execute("CREATE TEMP TABLE IF NOT EXISTS sync_gone (photo_id INTEGER PRIMARY KEY)")
    con.execute("DELETE FROM sync_gone")
    con.executemany("INSERT INTO sync_gone VALUES (?)", [(p,) for p in ids])
    cams = {r[0] for r in con.execute("SELECT DISTINCT camera FROM photos WHERE status = 'done' AND photo_id IN "
                                      "(SELECT photo_id FROM sync_gone)")}
    vids = {r[0] for r in con.execute("SELECT DISTINCT visit_id FROM sightings WHERE visit_id IS NOT NULL AND "
                                      "photo_id IN (SELECT photo_id FROM sync_gone)")}
    spots = pipeline.sighting_spots(con, "photo_id IN (SELECT photo_id FROM sync_gone)")
    shas = {r[0] for r in con.execute("SELECT h.sha256 FROM photo_hashes h JOIN photos p USING (photo_id) WHERE "
                                      "h.size = p.size AND p.status = 'done' AND p.photo_id IN "
                                      "(SELECT photo_id FROM sync_gone)")}
    con.execute("DELETE FROM sightings WHERE photo_id IN (SELECT photo_id FROM sync_gone)")
    pipeline.regroup(con, vids, s)
    pipeline.settle_around(con, s, spots)
    con.execute("UPDATE visits SET best_photo_id = NULL WHERE best_photo_id IN (SELECT photo_id FROM sync_gone)")
    con.execute("DELETE FROM uploaded_files WHERE path IN (SELECT path FROM photos WHERE photo_id IN "   # uploadable
                "(SELECT photo_id FROM sync_gone))" + ("" if sid is None else f" AND source_id = {int(sid)}"))
    con.execute("DELETE FROM photos WHERE photo_id IN (SELECT photo_id FROM sync_gone)")   # detections cascade
    con.execute("DROP TABLE sync_gone")
    settle_copies(con, cams, shas)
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
        if not db.usable_ts(r["cam_time"]) or a is None or (a["clock"], a["offset_hours"]) == (b["clock"], b["offset_hours"]):
            continue
        ts = astro.corrected_time(db.parse_ts(r["cam_time"]), b["clock"], b["offset_hours"],
                                  s.zone).strftime(pipeline.ISO)
        con.execute("UPDATE photos SET ts = ? WHERE photo_id = ?", (ts, r["photo_id"]))
        con.execute("UPDATE sightings SET ts = ? WHERE photo_id = ?", (ts, r["photo_id"]))
    settle_copies(con, {r["camera"] for r, _ in moves} | {new for _, new in moves})
    if after:
        _regroup_moved(con, s, moves, cams)
        con.execute("DELETE FROM forecasts WHERE selection != ''")
        db.set_meta(con, "counts_changed_at", db.now_local(s.zone))


def settle_copies(con, cameras, shas=()) -> tuple[int, int]:
    """After photos changed camera: the same photo twice on one camera (its camera time and size, as process_one
    tells copies apart: the same card on two storages, or in two folders) counts once. The copies become
    'duplicate' and lose their results (the one kept: one with taught labels, else the first one processed). A
    'duplicate' left without its photo (on its camera, nor a photo with the same bytes anywhere: shas, the
    fingerprints of photos just removed, pipeline.same_content) is queued to be processed as a photo of its own. Inside the
    caller's transaction; the caller regroups the visits of these cameras' properties (_regroup_moved).
    Returns (copies marked, photos queued)."""
    cams = sorted(c for c in cameras if c)
    if not cams and not shas:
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
    hq = ",".join("?" * len(shas))
    alone = [r["photo_id"] for r in con.execute(
        "SELECT p.photo_id, p.camera, p.cam_time, p.size, h.sha256 FROM photos p LEFT JOIN photo_hashes h ON "
        f"h.photo_id = p.photo_id AND h.size = p.size WHERE p.status = 'duplicate' AND (p.camera IN ({q}) "
        f"OR h.sha256 IN ({hq}))", [*cams, *shas])
        if (r["camera"], r["cam_time"], r["size"]) not in first
        and not (r["sha256"] and pipeline.same_content(con, r["sha256"], r["photo_id"]))]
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
            new, old = now.get(f, default_camera(f)), was.get(f, default_camera(f))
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


# --------------------------------------------------------------------------- photos moved inside a storage
def _tail(path: str) -> str:
    """A path without its camera folder: where a photo sits inside it ('creek/2026-10-03/IMG.JPG' and the same
    card's '2026-10-03/IMG.JPG' at the top have the same tail)."""
    return path if camera_of(path) == TOP else path.split("/", 1)[1]


def moves_key(sid: int) -> str:
    """meta key: when storage sid's folder was switched without keeping results (service._after_settings). Photos
    from before then aren't taken for moved ones (settle_moves): the owner asked for them to be processed again."""
    return f"moves_since:{sid}"


def settle_moves(con, s, listing: dict[str, int], sid: int = 1, listed_at: str | None = None,
                 cam_for=None, hash_of=None) -> int:
    """Photos the owner moved inside storage sid (from the top into a camera folder, or from one folder into
    another) count once and keep their results. listing: the storage's FULL listing (path -> size), made from
    listed_at on (photos queued after it can't be in it). A photo the server has that isn't in the listing any
    more is the same photo as one in it with the same file name and size, when only one of each has that name and
    size (else the one at the same place inside its folder): its record takes the new path and the new folder's
    camera, so nothing is processed again. When the server has read the new path too, the two records become one:
    the one with Teach labels is kept, else the processed one, else the older; the other one's labels go along.
    cam_for(path): the camera a new path is read as (None: not read, so not moved there); default: as ingest
    reads it. A photo moved AND renamed (a file manager's "IMG_0002 (1).JPG" on a name clash) is found by its
    content instead (_by_content): same size and same SHA-256. hash_of(path): the SHA-256 of a file in the listing
    (read from the storage), for the few same-size candidates the server hasn't hashed; None: only hashes the
    server has. Only database rows change, never a file. Inside the caller's transaction. Returns how many moved."""
    if not listing:
        return 0
    rows = con.execute("SELECT photo_id, path, size, status, camera, cam_time, queued_at FROM photos WHERE "
                       "source_id = ?", (sid,)).fetchall()
    since = db.get_meta(con, moves_key(sid))
    gone = [r for r in rows if r["path"] not in listing and (listed_at is None or r["queued_at"] <= listed_at)
            and (since is None or r["queued_at"] > since)]
    if not gone:
        return 0
    known = {r["path"]: r for r in rows}
    name = lambda p: p.rsplit("/", 1)[-1]
    want = Counter((name(r["path"]), r["size"]) for r in gone)
    there: dict[tuple, list[str]] = defaultdict(list)
    for p, n in listing.items():
        if (name(p), n) in want:
            there[name(p), n].append(p)
    by_key: dict[tuple, list] = defaultdict(list)
    for r in gone:
        by_key[name(r["path"]), r["size"]].append(r)
    pairs = []
    for k, olds in by_key.items():
        news = there.get(k, [])
        if not news:
            continue
        if len(olds) == 1 and len(news) == 1:
            pairs.append((olds[0], news[0]))
            continue
        for r in olds:                                   # several: only the one at the same place inside its folder
            same = [p for p in news if _tail(p) == _tail(r["path"])]
            if len(same) == 1 and sum(_tail(o["path"]) == _tail(r["path"]) for o in olds) == 1:
                pairs.append((r, same[0]))
    have = pipeline.hashes(con, sid)
    pairs = [(r, p) for r, p in pairs if _same(r, known.get(p), have)]
    pairs += _by_content(con, sid, listing, gone, pairs, known, have, hash_of)
    if not pairs:
        return 0
    taught = {r[0] for r in con.execute("SELECT DISTINCT photo_id FROM user_labels WHERE photo_id IS NOT NULL")}
    if cam_for is None:
        _keep_renamed(con, listing, sid, pairs, known)
        fmap, waits = pipeline.folder_map(con, sid), pipeline.main_waits(con, sid)
        cam_for = lambda p: None if waits and camera_of(p) == TOP else pipeline.camera_for(p, fmap)
    drop, relabel, repath, moves, count = [], [], [], [], 0
    for old, new in pairs:
        twin = known.get(new)
        if twin is None and cam_for(new) is None:
            continue                                     # a folder that isn't read: the photo isn't read there
        if twin is not None:
            rank = lambda r: (r["photo_id"] in taught, r["status"] == "done", -r["photo_id"])
            keep, other = (old, twin) if rank(old) >= rank(twin) else (twin, old)
            drop.append(other["photo_id"])
            relabel.append((keep["photo_id"], other["photo_id"]))
            if keep is twin:
                count += 1
                continue
            cam = twin["camera"]
        else:
            cam = cam_for(new)
        repath.append((new, listing[new], old["photo_id"], old["path"]))
        count += 1
        if cam != old["camera"]:
            pipeline.ensure_camera(con, cam, s)
            moves.append((old, cam))
    if not count:
        return 0
    if drop:
        con.executemany("UPDATE user_labels SET photo_id = ? WHERE photo_id = ?", relabel)
        con.executemany("UPDATE static_looks SET photo_id = ? WHERE photo_id = ?", relabel)
        con.execute("CREATE TEMP TABLE IF NOT EXISTS sync_merged (photo_id INTEGER PRIMARY KEY)")
        con.execute("DELETE FROM sync_merged")
        con.executemany("INSERT INTO sync_merged VALUES (?)", [(p,) for p in drop])
        vids = {r[0] for r in con.execute("SELECT DISTINCT visit_id FROM sightings WHERE visit_id IS NOT NULL AND "
                                          "photo_id IN (SELECT photo_id FROM sync_merged)")}
        con.execute("DELETE FROM sightings WHERE photo_id IN (SELECT photo_id FROM sync_merged)")
        pipeline.regroup(con, vids, s)
        con.execute("UPDATE visits SET best_photo_id = NULL WHERE best_photo_id IN (SELECT photo_id FROM sync_merged)")
        con.execute("DELETE FROM photos WHERE photo_id IN (SELECT photo_id FROM sync_merged)")  # detections cascade
        con.execute("DROP TABLE sync_merged")
    con.executemany("UPDATE photos SET path = ?, size = ? WHERE photo_id = ?", [(p, n, i) for p, n, i, _ in repath])
    con.executemany("UPDATE uploaded_files SET path = ? WHERE path = ? AND source_id = ?",
                    [(p, was, sid) for p, _, _, was in repath])
    cams_before = {r["camera"]: dict(r) for r in con.execute("SELECT * FROM cameras")}
    if moves:
        move_photos(con, s, moves, after=False)
        _regroup_moved(con, s, moves, cams_before)
        drop_empty_cameras(con, {c for _, c in moves}, only={r["camera"] for r, _ in moves})
    con.execute("DELETE FROM forecasts WHERE selection != ''")
    db.set_meta(con, "counts_changed_at", db.now_local(s.zone))
    pipeline.log.info("storage %s: %d photos moved inside it keep their results (%d records merged)", sid,
                      count, len(drop))
    return count


HASH_READS_MAX = 50          # files read from the storage at one look to hash them (the rest: at the next look)


def _same(old, twin, have: dict[int, str]) -> bool:
    """Whether a gone photo and the server's record of the file taken for it (None: none yet) can be one photo:
    not when their camera times differ, nor when both were hashed and the hashes differ (a look-alike: same name,
    size and second, another picture)."""
    if twin is None:
        return True
    if twin["cam_time"] and old["cam_time"] and twin["cam_time"] != old["cam_time"]:
        return False
    a, b = have.get(old["photo_id"]), have.get(twin["photo_id"])
    return a is None or b is None or a == b


def _by_content(con, sid: int, listing: dict[str, int], gone, pairs, known, have, hash_of=None) -> list[tuple]:
    """Gone photos the name match didn't pair, paired with a file in the listing of the same size whose content is
    the same (SHA-256): a photo moved and renamed. Only gone photos the server hashed (pipeline.keep_hash) and
    files of their sizes not paired yet; a file is hashed from the server's record of it, else read (hash_of, at
    most HASH_READS_MAX). A different hash is another photo, never merged; a hash two gone photos or two files
    share (copies) pairs nothing: no telling which is which."""
    paired = {r["photo_id"] for r, _ in pairs}
    taken = {p for _, p in pairs}
    rest = [r for r in gone if r["photo_id"] not in paired and r["photo_id"] in have]
    if not rest:
        return []
    olds = Counter(have[r["photo_id"]] for r in rest)
    sizes = {r["size"] for r in rest}
    cands = sorted(p for p, n in listing.items() if n in sizes and p not in taken)
    reads, of = 0, {}
    for p in cands:
        k = known.get(p)
        h = have.get(k["photo_id"]) if k is not None else None
        if h is None and hash_of is not None and reads < HASH_READS_MAX:
            reads += 1
            try:
                h = hash_of(p)
            except Exception as e:                          # unreadable now: tried again at the next look
                pipeline.log.info("storage %s: couldn't read %s to compare: %s", sid, p, e)
            if h is not None and k is not None and k["status"] in ("done", "duplicate") and k["size"] == listing[p]:
                pipeline.keep_hash(con, k["photo_id"], k["size"], h)       # read anyway: kept for next time
        if h is not None:
            of[p] = (h, listing[p])
    news = Counter(of.values())
    by = {v: p for p, v in of.items()}
    out = []
    for r in rest:
        v = (have[r["photo_id"]], r["size"])
        if olds[v[0]] == 1 and news[v] == 1:
            out.append((r, by[v]))
    if out:
        pipeline.log.info("storage %s: %d photos moved and renamed found by their content", sid, len(out))
    return out


def _keep_renamed(con, listing: dict[str, int], sid: int, pairs, known) -> list[tuple[str, str]]:
    """A camera folder the owner renamed in the storage ('Ridge' became 'Ridge Stand') stays the same camera, with
    its name, property, place, clock and share keys: the new folder is given to it (folder_cameras), so its photos
    and the ones added later go on counting there. A rename is: the old folder is gone from the listing, all its
    photos found moved went into one folder, and that folder is new (no photos read from it, no camera picked for
    it here or on another storage, no camera named like it). A camera the owner never named takes the new folder's
    name; one they named keeps it. Photos moved into a folder there already go to that folder's camera as before. Returns the (old folder, new folder) pairs."""
    there = {camera_of(p) for p in listing}
    known_folders = {camera_of(p) for p in known}
    fmap, unread = pipeline.folder_map(con, sid), pipeline.unread_folders(con, sid)
    picked = {r[0] for r in con.execute("SELECT folder FROM folder_cameras WHERE camera IS NOT NULL")}
    cams = {r[0] for r in con.execute("SELECT camera FROM cameras")}
    went: dict[str, set[str]] = defaultdict(set)
    cam_of: dict[str, set[str]] = defaultdict(set)
    for old, new in pairs:
        a, b = camera_of(old["path"]), camera_of(new)
        went[a].add(b)
        cam_of[a].add(old["camera"])
    out = []
    for a, bs in sorted(went.items()):
        if len(bs) != 1 or len(cam_of[a]) != 1 or a == TOP or a in there or a in unread:
            continue
        b, cam = next(iter(bs)), next(iter(cam_of[a]))
        if b == TOP or b in known_folders or b in picked or b in fmap or b in cams or b == cam:
            continue
        con.execute("INSERT INTO folder_cameras (source_id, folder, camera, read) VALUES (?, ?, ?, 1) ON CONFLICT "
                    "(source_id, folder) DO UPDATE SET camera = excluded.camera", (sid, b, cam))
        # a camera named after its folder follows the new name; a name the owner gave stays
        con.execute("UPDATE cameras SET name = ? WHERE camera = ? AND name_set = 0", (camera_name(b), cam))
        out.append((a, b))
        pipeline.log.info("storage %s: folder %s was renamed %s: still camera %s", sid, a, b, cam)
    return out


def _regroup_moved(con, s, moves, cams_before) -> None:
    cams = {r["camera"]: dict(r) for r in con.execute("SELECT * FROM cameras")}
    pipeline.relight(con, s, sorted({new for _, new in moves}))
    props = {c["property_id"] for r, new in moves for c in (cams_before.get(r["camera"]), cams.get(new)) if c}
    for prop in sorted(props):
        pipeline.regroup_property(con, prop, s)
    # the bursts the photos left and joined are counted again (pipeline.fold_burst)
    ts = {r[0]: r[1] for r in con.execute("SELECT photo_id, ts FROM photos WHERE photo_id IN (%s)"
                                          % ",".join(str(int(r["photo_id"])) for r, _ in moves))}
    pipeline.settle_around(con, s, {(c, ts.get(r["photo_id"])) for r, new in moves for c in (r["camera"], new)})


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
