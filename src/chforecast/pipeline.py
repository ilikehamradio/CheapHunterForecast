"""Ingest (list the source, queue new photos) and the worker (process one photo at a time, commit each).

Visits are kept up to date incrementally: a new animal photo joins every visit within the visit gap of it
(merging them if it bridges two), or starts a new one. Photos may arrive in any order.
"""
from __future__ import annotations

import hashlib
import json
import logging
from collections import Counter
from datetime import datetime, timedelta
from pathlib import PurePosixPath

from . import astro, db, places
from .config import Settings
from .extract import read_photo
from . import models
from .models import square_crop
from .sources import TOP, camera_name, camera_of, default_camera

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
PERSON_CONF = 0.5
ISO = "%Y-%m-%dT%H:%M:%S"
DAMAGED = "damaged image: only the readable part was checked"   # kept in photos.error of a 'done' photo


# --------------------------------------------------------------------------- ingest
def ingest(con, source, s: Settings, retry_failed: bool = False, sid: int = 1, entries=None,
           listed_at: str | None = None, stats: dict | None = None) -> int:
    """Queue photos of storage sid not seen before, or whose size changed. retry_failed: also queue again the
    photos that failed ('error') and are in the listing unchanged, e.g. after they failed while the source couldn't
    be read. entries: the source's full listing when the caller made it already (listed_at: when it started), so
    the slow listing needn't hold the caller's lock. Photos moved inside the storage keep their results
    (photosync.settle_moves); stats["moved"] says how many. Returns how many were queued."""
    from . import photosync
    if entries is None:
        listed_at = db.now_local(s.zone)
        entries = source.list()
    with con:
        moved = photosync.settle_moves(con, s, {e.path: e.size for e in entries}, sid, listed_at,
                                       hash_of=lambda p: hashlib.sha256(source.read(p)).hexdigest())
        # read once (a scan of the storage's photos): queueing can't change it, as the top's photos wait
        waits = main_waits(con, sid)
        n = queue_entries(con, entries, s, retry_failed, sid, waits)
        _note_waiting(con, entries, sid, waits)
    if stats is not None:
        stats["moved"] = stats.get("moved", 0) + moved
    if n:
        log.info("ingest: %d photos queued or tried again from %s", n, source.describe())
    return n


def waiting_key(sid: int) -> str:
    """meta key: how many photos the last full listing of storage sid found at its top while they wait for the
    owner to pick their camera (main_waits); /api/v1/status `waiting_for_camera`."""
    return f"top_waiting:{sid}"


def _note_waiting(con, entries, sid: int, waits: bool | None = None) -> None:
    if waits is None:
        waits = main_waits(con, sid)
    n = sum(1 for e in entries if camera_of(e.path) == TOP) if waits else 0
    if str(n) != db.get_meta(con, waiting_key(sid), "0"):
        db.set_meta(con, waiting_key(sid), n)


def waiting_for_camera(con) -> dict:
    """Photos waiting at the top of a storage for the owner to pick their camera (Folders & cameras), from each
    storage's last full listing: {"total", "storages": [{"storage", "photos"}]} (only storages with some)."""
    out = []
    for r in con.execute("SELECT s.source_id, m.value FROM sources s JOIN meta m ON m.key = 'top_waiting:' || "
                         "s.source_id WHERE s.spec != '' AND s.removed_at IS NULL AND s.enabled = 1 "
                         "AND m.value != '0' ORDER BY s.source_id"):
        if main_waits(con, r[0]):                 # a camera picked since the listing: not waiting any more
            out.append({"storage": r[0], "photos": int(r[1])})
    return {"total": sum(x["photos"] for x in out), "storages": out}


NOT_HERE = "not in the photo source yet"     # error of a photo that waits for its file to turn up (merge.py)


def queue_entries(con, entries, s: Settings, retry_failed: bool = False, sid: int = 1,
                  waits: bool | None = None) -> int:
    """ingest's work on a listing of storage sid (entries: path and size), inside the caller's transaction. A photo
    is its storage, path and size: the same listing twice queues nothing new. Folders the owner unchecked
    (Folders & cameras) are left out. waits: main_waits(con, sid) if the caller read it already."""
    known = {r["path"]: r["size"] for r in con.execute("SELECT path, size FROM photos WHERE source_id = ?", (sid,))}
    failed = {r[0] for r in con.execute("SELECT path FROM photos WHERE status = 'error' AND source_id = ?",
                                        (sid,))} if retry_failed else set()
    fmap, skip = folder_map(con, sid), unread_folders(con, sid)
    if main_waits(con, sid) if waits is None else waits:
        skip = skip | {TOP}
    now = db.now_local(s.zone)
    new, again, listed = [], [], set()
    for e in entries:
        if skip and camera_of(e.path) in skip:
            continue
        listed.add(e.path)
        if known.get(e.path) != e.size:
            new.append(e)
        elif e.path in failed:
            again.append(e.path)
    # a photo kept only for the owner's label (merge.py), and now it's here
    again += [p for p, in con.execute("SELECT path FROM photos WHERE source_id = ? AND status = 'error' AND error = ?",
                                      (sid, NOT_HERE)) if p in listed and p not in failed]
    con.executemany("UPDATE photos SET status = 'queued', attempts = 0, error = NULL, queued_at = ? "
                    "WHERE source_id = ? AND path = ? AND status = 'error'", [(now, sid, p) for p in again])
    seen, rows = set(), []               # cameras there for sure; the new photos, written in one go at the end
    for e in new:
        if e.path in known:              # changed file: reprocess from scratch
            pid = con.execute("SELECT photo_id FROM photos WHERE source_id = ? AND path = ?",
                              (sid, e.path)).fetchone()[0]
            remove_photo(con, pid, s)
            con.execute("UPDATE photos SET size = ?, status = 'queued', attempts = 0, error = NULL, "
                        "processed_at = NULL, queued_at = ? WHERE photo_id = ?", (e.size, now, pid))
            forget_labels(con, pid, changed=True)      # another file: what the owner said was about the old one
        else:
            cam = camera_for(e.path, fmap)
            if cam not in seen:
                ensure_camera(con, cam, s)
                seen.add(cam)
            rows.append((sid, e.path, e.size, cam, now))
    con.executemany("INSERT INTO photos (source_id, path, size, status, camera, queued_at) "
                    "VALUES (?, ?, ?, 'queued', ?, ?)", rows)
    if again:
        log.info("ingest: %d photos that failed before are tried again", len(again))
    return len(new) + len(again)


# --------------------------------------------------------------------------- folders and cameras
def folder_map(con, sid: int = 1) -> dict[str, str]:
    """The top folders of storage sid read as another camera (folder_cameras: set by Sync photos with storage,
    photosync.py, or Folders & cameras, folders.py). A folder with no camera picked on this storage follows the
    same folder on another storage (inherited_map): a copy of the same photos (a cloud copy of the NAS) is the
    same camera, so its photos count once (process_one marks the copies 'duplicate')."""
    own = {r[0]: r[1] for r in con.execute("SELECT folder, camera FROM folder_cameras WHERE source_id = ? AND "
                                           "camera IS NOT NULL", (sid,))}
    eff = {**inherited_map(con, sid), **own}
    return {f: c for f, c in eff.items() if c != default_camera(f)}


def inherited_map(con, sid: int = 1) -> dict[str, str]:
    """The top folders given to another camera on the other storages (the lowest storage id first, when two
    differ): what a folder of storage sid with no pick of its own is read as. Never the top of a storage (TOP):
    loose photos at the top of each storage wait for their own pick, whatever another storage's top is read as."""
    out: dict[str, str] = {}
    for f, c in con.execute("SELECT folder, camera FROM folder_cameras WHERE source_id != ? AND camera IS NOT NULL "
                            "AND camera != folder AND folder != ? ORDER BY source_id", (sid, TOP)):
        out.setdefault(f, c)
    return out


def own_folders(con, sid: int = 1) -> set[str]:
    """The top folders of storage sid with a camera picked on it (then they don't follow another storage)."""
    return {r[0] for r in con.execute("SELECT folder FROM folder_cameras WHERE source_id = ? AND camera IS NOT NULL",
                                      (sid,))}


def main_waits(con, sid: int = 1) -> bool:
    """Loose photos at the top of storage sid (with its dated and card folders: the folder TOP) wait for the owner
    to pick their camera (Folders & cameras), or to move them into a folder of their own (tidy.py): the top of a
    storage isn't a camera of its own. Not when the owner picked one for the top of THIS storage (another storage's
    pick doesn't count: each top waits for its own), nor when photos there were read already (a server from
    before this rule, where they're the camera "Main camera": that stays as it is)."""
    if con.execute("SELECT 1 FROM folder_cameras WHERE folder = ? AND source_id = ?", (TOP, sid)).fetchone():
        return False
    return not any(camera_of(r[0]) == TOP for r in con.execute(
        "SELECT path FROM photos WHERE source_id = ? AND (instr(path, '/') = 0 OR substr(path, 1, 1) BETWEEN '0' "
        "AND '9' OR upper(substr(path, 1, 5)) = 'DCIM/')", (sid,)))


def unread_folders(con, sid: int = 1) -> set[str]:
    """The top folders of storage sid the owner unchecked: nothing new is read from them."""
    return {r[0] for r in con.execute("SELECT folder FROM folder_cameras WHERE source_id = ? AND read = 0", (sid,))}


def camera_for(path: str, fmap: dict[str, str]) -> str:
    """The camera of a photo at this path: its top folder's (sources.camera_of), unless the owner gave that folder
    to another camera."""
    f = camera_of(path)
    return fmap.get(f, default_camera(f))


def folder_for(con, camera: str, sid: int = 1) -> str:
    """The top folder new photos of this camera go into on storage sid (uploads, imports): a folder given to it,
    else the folder named like it (when that folder is given to another camera, a new photo there would land on
    that one; logged)."""
    fmap = folder_map(con, sid)
    mine = sorted(f for f, c in fmap.items() if c == camera and f != TOP)
    if mine:
        return mine[0]
    if fmap.get(camera, camera) != camera:
        log.warning("folder %s is read as camera %s, not as camera %s", camera, fmap[camera], camera)
    return camera


def ensure_camera(con, cam: str, s: Settings):
    con.execute("INSERT OR IGNORE INTO cameras (camera, name, clock, created_at) VALUES (?, ?, ?, ?)",
                (cam, camera_name(cam), s.camera_clock,
                 db.now_local(s.zone)))


# --------------------------------------------------------------------------- worker
def next_queued(con, skip=(), after: int | None = None):
    """The next queued photo, by path within a storage. With several storages they take turns (after: the storage
    of the photo before), so a big one never starves the others. Storages in skip (stopped, paused, not
    answering) are passed over: their photos wait without using up their tries."""
    sids = [r[0] for r in con.execute("SELECT DISTINCT source_id FROM photos WHERE status = 'queued' "
                                      "ORDER BY source_id") if r[0] not in skip]
    if not sids:
        return None
    if after is not None:
        later = [x for x in sids if x > after]
        sids = later + [x for x in sids if x <= after]
    return con.execute("SELECT * FROM photos WHERE status = 'queued' AND source_id = ? ORDER BY path LIMIT 1",
                       (sids[0],)).fetchone()


def _reader(source, sid: int):
    """The photo source to read a photo of storage sid from: a storages.Open picks it; a plain source is it."""
    pick = getattr(source, "for_id", None)
    return pick(sid) if pick is not None else source


def process_one(con, source, detector, classifier, s: Settings, on_read=None) -> bool:
    """Process the next queued photo. source: one photo source, or every storage (storages.Open). Returns False
    when the queue is empty (or holds only photos of storages that can't be read now). on_read(row, file's bytes): called
    for each photo that isn't a copy (the Gallery's small picture, so its file isn't read twice)."""
    skip = source.skip() if hasattr(source, "skip") else ()
    row = next_queued(con, skip, getattr(source, "last_sid", None))
    if row is None:
        return False
    pid = row["photo_id"]
    if hasattr(source, "last_sid"):
        source.last_sid = row["source_id"]
    try:
        data = _reader(source, row["source_id"]).read(row["path"])
        sha = hashlib.sha256(data).hexdigest()
        facts = read_photo(data, PurePosixPath(row["path"]).name)
        if facts.cam_time is None:
            raise ValueError("no time in EXIF or file name")
        cam = con.execute("SELECT clock, offset_hours FROM cameras WHERE camera = ?", (row["camera"],)).fetchone()
        ts = astro.corrected_time(facts.cam_time, cam["clock"], cam["offset_hours"], s.zone)
        dup = con.execute("SELECT photo_id FROM photos WHERE status = 'done' AND camera = ? AND cam_time = ? "
                          "AND size = ? AND photo_id != ?",
                          (row["camera"], facts.cam_time.strftime(ISO), row["size"], pid)).fetchone() \
            or same_content(con, sha, pid)
        if dup:                               # the same card copied twice, or the same file under another name
            with con:
                claim(con, pid)
                remove_photo(con, pid, s)         # a photo processed again: its old results go now
                hand_over_labels(con, pid, dup[0], s, sha)
                con.execute("UPDATE photos SET status = 'duplicate', cam_time = ?, processed_at = ? WHERE photo_id = ?",
                            (facts.cam_time.strftime(ISO), db.now_local(s.zone), pid))
                keep_hash(con, pid, row["size"], sha)
            return True
        if on_read is not None:
            on_read(row, data)
        del data
        dets = detector.detect(facts.image)
        rows, vecs = [], []
        head = getattr(classifier, "fingerprint", None)       # which head made the labels (teach.py)
        model = models.model_name(classifier)
        for d in dets:
            lab, vec = (None,) * 5, None
            if d.cat == "animal" and d.conf >= s.min_animal_conf:
                crop = square_crop(facts.image, d.bbox)
                if hasattr(classifier, "classify_embedding"):
                    *lab, vec = classifier.classify_embedding(crop)
                else:
                    lab = models.classify_full(classifier, crop)
            rows.append({"cat": d.cat, "conf": d.conf, "x": d.bbox[0], "y": d.bbox[1], "w": d.bbox[2], "h": d.bbox[3],
                         "label": lab[0], "label_prob": lab[1], "label_source": lab[2], "alt_label": lab[3],
                         "alt_prob": lab[4], "flag": None})
            vecs.append(vec)
        with con:
            claim(con, pid)
            remove_photo(con, pid, s)             # a photo processed again kept its old results until now
            for r, vec in zip(rows, vecs):
                did = con.execute(
                    "INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source, "
                    "alt_label, alt_prob, label_head, label_model) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (pid, *(r[k] for k in DET_COLS), *((head, model) if r["label_source"] == "model" else (None, None)))
                ).lastrowid
                r["det_id"] = did
                if vec is not None:
                    con.execute("INSERT INTO embeddings (det_id, vec) VALUES (?, ?)", (did, pack(vec)))
            # the owner's labels from before, on the same boxes again
            fixes = relink_labels(con, pid, rows, same_file=same_file(con, pid, sha))
            for r in rows:
                r["fix"] = fixes.get(r["det_id"])
            persons = sum(1 for d in dets if d.cat == "person" and d.conf >= PERSON_CONF)
            con.execute("UPDATE photos SET status = 'done', profile = ?, cam_time = ?, ts = ?, temp_f = ?, ir = ?, "
                        "persons = ?, error = ?, processed_at = ? WHERE photo_id = ?",
                        (facts.profile, facts.cam_time.strftime(ISO), ts.strftime(ISO), facts.temp_f,
                         int(facts.ir), persons, DAMAGED if facts.damaged else None, db.now_local(s.zone), pid))
            keep_hash(con, pid, row["size"], sha)
            if facts.gps and con.execute("SELECT 1 FROM cameras WHERE camera = ? AND lat IS NULL",
                                         (row["camera"],)).fetchone():
                # fill in where the camera is, unless someone set it already; a property with no location of its
                # own (and no server default) uses its cameras' spots, so its sightings' light is worked out again
                # (the self-check sees the new location by itself: selfcheck.setup_mark)
                before = places.locations(con, s)
                con.execute("UPDATE cameras SET lat = ?, lon = ? WHERE camera = ?", (*facts.gps, row["camera"]))
                after = places.locations(con, s)
                moved = {q for q in after if after[q] != before.get(q)}
                if moved:
                    relight(con, s, [c for c, q in places.camera_props(con).items() if q in moved])
            add_sightings(con, pid, ts, row["camera"], bool(facts.ir), labeled_from_rows(rows, s), s)
        return True
    except NotQueued:                         # results came in meanwhile (merge.py): keep those
        log.info("photo %s: got its results meanwhile, skipped", row["path"])
        return True
    except Exception as e:                    # bad file, network hiccup: retry a few times, then give up
        if db.is_busy(e):                     # not the photo's fault: it stays queued, and this isn't counted as a try
            raise
        log.warning("photo %s: %s", row["path"], e)
        if row["processed_at"] is not None:   # processed before and queued again: it never fails, see redo_failed
            redo_failed(con, row, s)
            return True
        with con:
            con.execute("UPDATE photos SET attempts = attempts + 1, error = ?, "
                        "status = CASE WHEN attempts + 1 >= ? THEN 'error' ELSE 'queued' END WHERE photo_id = ?",
                        (repr(e)[:500], MAX_ATTEMPTS, pid))
        return True


RELINK_IOU = 0.5      # a box found again after the photo is processed again: overlaps the labeled box this much
RELINK_SURE = 0.8     # the same when nobody knows whether the file is still the one the owner labeled


def same_file(con, pid, sha: str | None) -> bool | None:
    """Whether photo pid's file, now with fingerprint sha, is the one its results and labels are from: True, False, or
    None when that isn't known (no fingerprint of one of them)."""
    r = con.execute("SELECT h.sha256 FROM photo_hashes h JOIN photos p USING (photo_id) WHERE photo_id = ? AND "
                    "h.size = p.size", (pid,)).fetchone()
    return None if r is None or not sha else r[0] == sha


def _to_check(con, pid) -> None:
    ids = db.fixes_to_check(con)
    if pid not in ids:
        db.set_fixes_to_check(con, [*ids, pid])


def forget_labels(con, pid, changed: bool = False) -> None:
    """Photo pid is another file now: the owner's labels without a box don't count on it any more (they stay as
    examples to learn from), and the photo goes on the list to look at. A person or vehicle the owner saw keeps the
    photo from share keys (web.shown_photos), but goes on no box. changed: it's another file for sure, so a box cleared
    on it (statics.py) isn't cleared on the new one either. In the caller's transaction."""
    if changed:
        con.execute("UPDATE static_looks SET photo_id = NULL WHERE photo_id = ? AND label_id IS NULL", (pid,))
    lost = con.execute("SELECT counted FROM user_labels WHERE photo_id = ? AND det_id IS NULL", (pid,)).fetchall()
    if any(r[0] is not None for r in lost):
        _to_check(con, pid)
    con.execute("UPDATE user_labels SET photo_id = CASE WHEN counted IN ('person', 'vehicle') THEN photo_id END, "
                "x = NULL, y = NULL, w = NULL, h = NULL WHERE photo_id = ? AND det_id IS NULL", (pid,))


def relink_labels(con, pid, rows, same_file: bool | None, job: str = "reprocess") -> dict:
    """The owner's labels of photo pid whose box went when its boxes were replaced (user_labels.det_id NULL, the box
    kept in x, y, w, h). Every path that replaces a photo's boxes calls this (process_one, merge.py), in the caller's
    transaction. same_file (the function above) says how far they go:
    - True: back on the new box that overlaps the old one most (IoU RELINK_IOU and up); an animal named where no box
      was found this time gets its box back (added to rows).
    - None, not known: only onto a box that is clearly the same (RELINK_SURE); the others don't count any more, and
      the photo goes on the list for the owner to look at (db.fixes_notice).
    - False, another file: none of them (forget_labels).
    Returns {det_id: counted label} for the new boxes."""
    if same_file is False:
        forget_labels(con, pid, changed=True)
        return {}
    lost = con.execute("SELECT label_id, x, y, w, h, counted FROM user_labels WHERE photo_id = ? AND det_id IS NULL "
                       "AND x IS NOT NULL ORDER BY label_id DESC", (pid,)).fetchall()       # the newest word first
    taken, out = set(), {}
    for u in lost:
        best, bi = None, RELINK_IOU if same_file else RELINK_SURE
        for r in rows:
            if r["cat"] != "animal" or r["det_id"] in taken:
                continue
            v = iou((u["x"], u["y"], u["w"], u["h"]), (r["x"], r["y"], r["w"], r["h"]))
            if v >= bi:
                best, bi = r, v
        if (best is None and same_file and u["counted"] not in (None, "none", *NOT_ANIMAL_FIXES)
                and not any(iou((u["x"], u["y"], u["w"], u["h"]), (r["x"], r["y"], r["w"], r["h"])) >= RELINK_IOU
                            for r in rows if r["det_id"] in taken)):
            best = {"cat": "animal", "conf": 1.0, "x": u["x"], "y": u["y"], "w": u["w"], "h": u["h"], "flag": None,
                    "label": u["counted"], "label_prob": 1.0, "label_source": "user", "alt_label": None, "alt_prob": None}
            best["det_id"] = con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h) VALUES "
                                         "(?, 'animal', 1.0, ?, ?, ?, ?)", (pid, u["x"], u["y"], u["w"], u["h"])).lastrowid
            rows.append(best)
        if best is not None:
            taken.add(best["det_id"])
            con.execute("UPDATE user_labels SET det_id = ? WHERE label_id = ?", (best["det_id"], u["label_id"]))
            if u["counted"] is not None:
                from . import labelhist
                labelhist.mark_user(con, best["det_id"], u["counted"], job)
    if taken:
        q = ",".join("?" * len(taken))
        out = {r[0]: r[1] for r in con.execute(f"SELECT det_id, counted FROM user_labels WHERE det_id IN ({q})",
                                                sorted(taken))}
    if same_file is None:
        if any(u["counted"] is not None for u in lost):
            _to_check(con, pid)
        forget_labels(con, pid)       # what found no box: a later look can't tell which file it was about
    return out


def hand_over_labels(con, pid, kept, s: Settings, sha: str) -> None:
    """Photo pid (its file's fingerprint: sha) turned out to be a copy of kept: what the owner said about pid counts on
    kept, unless the owner labeled kept too. In the caller's transaction."""
    if con.execute("SELECT 1 FROM user_labels WHERE photo_id = ?", (pid,)).fetchone() is None:
        return
    mine, theirs = same_file(con, pid, sha), same_file(con, kept, sha)
    if mine is False:
        return forget_labels(con, pid, changed=True)
    if con.execute("SELECT 1 FROM user_labels WHERE photo_id = ?", (kept,)).fetchone():
        return
    from . import recount
    con.execute("UPDATE user_labels SET photo_id = ? WHERE photo_id = ?", (kept, pid))
    relink_labels(con, kept, [dict(r) for r in con.execute("SELECT * FROM detections WHERE photo_id = ?", (kept,))],
                  same_file=True if mine and theirs else None)
    recount.recount_labels(con, s, [kept])


def iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    iw = min(ax + aw, bx + bw) - max(ax, bx)
    ih = min(ay + ah, by + bh) - max(ay, by)
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    return inter / max(1e-12, aw * ah + bw * bh - inter)


def keep_hash(con, pid, size: int, sha: str) -> None:
    """What the photo's file held (SHA-256, with its size): a photo moved and renamed in the storage is known by
    it (photosync.settle_moves)."""
    con.execute("INSERT INTO photo_hashes (photo_id, size, sha256) VALUES (?, ?, ?) ON CONFLICT (photo_id) DO UPDATE "
                "SET size = excluded.size, sha256 = excluded.sha256", (pid, size, sha))


def same_content(con, sha: str, pid: int):
    """A processed photo ('done') whose file holds exactly these bytes (SHA-256), other than photo pid: the same
    photo under another name, in another folder or on another storage (a re-upload, the SFTP inbox and an SD-card
    import of one card, a cloud copy of the NAS). Counted once, whichever camera its folder is read as."""
    return con.execute("SELECT p.photo_id FROM photo_hashes h JOIN photos p USING (photo_id) WHERE h.sha256 = ? "
                       "AND h.size = p.size AND p.status = 'done' AND p.photo_id != ? ORDER BY p.photo_id LIMIT 1",
                       (sha, pid)).fetchone()


def settle_same_content(con, s: Settings) -> int:
    """Processed photos that hold the same bytes (SHA-256) count once: the copies become 'duplicate' and lose their
    results (the one kept: one with taught labels, else the first one processed), their visits rebuilt and the
    bursts around them settled. For photos read before process_one looked for the same content, or fingerprinted
    later (hashfill.py). Inside the caller's transaction. Returns how many copies were marked."""
    rows = con.execute(
        "SELECT h.sha256, p.photo_id, p.photo_id IN (SELECT photo_id FROM user_labels WHERE photo_id IS NOT NULL) "
        "AS taught FROM photo_hashes h JOIN photos p USING (photo_id) WHERE h.size = p.size AND p.status = 'done' "
        "AND h.sha256 IN (SELECT h2.sha256 FROM photo_hashes h2 JOIN photos p2 USING (photo_id) WHERE "
        "h2.size = p2.size AND p2.status = 'done' GROUP BY h2.sha256 HAVING count(*) > 1)").fetchall()
    if not rows:
        return 0
    kept: dict[str, int] = {}
    copies = []
    for r in sorted(rows, key=lambda r: (r["sha256"], not r["taught"], r["photo_id"])):
        if r["sha256"] in kept:
            copies.append(r["photo_id"])
        else:
            kept[r["sha256"]] = r["photo_id"]
    q = ",".join("?" * len(copies))
    vids = {r[0] for r in con.execute(f"SELECT DISTINCT visit_id FROM sightings WHERE photo_id IN ({q}) "
                                      "AND visit_id IS NOT NULL", copies)}
    spots = sighting_spots(con, f"photo_id IN ({q})", copies)
    con.execute(f"DELETE FROM sightings WHERE photo_id IN ({q})", copies)
    con.execute(f"DELETE FROM detections WHERE photo_id IN ({q})", copies)
    con.execute(f"UPDATE visits SET best_photo_id = NULL WHERE best_photo_id IN ({q})", copies)
    con.execute(f"UPDATE photos SET status = 'duplicate' WHERE photo_id IN ({q})", copies)
    regroup(con, vids, s)
    settle_around(con, s, spots)
    log.info("%d photos were copies of other photos (the same file twice) and now count once", len(copies))
    return len(copies)


def hashes(con, sid: int = 1) -> dict[int, str]:
    """photo id -> SHA-256 of storage sid's photos hashed at their present size."""
    return {r[0]: r[1] for r in con.execute("SELECT h.photo_id, h.sha256 FROM photo_hashes h JOIN photos p USING "
                                            "(photo_id) WHERE p.source_id = ? AND h.size = p.size", (sid,))}


def requeue(con, pid):
    """Queue a processed photo to run the models on it again. Its results stay until new ones replace them
    (process_one), so a photo that can't be read now (the source is unset, offline or moved) loses nothing."""
    con.execute("UPDATE photos SET status = 'queued', attempts = 0 WHERE photo_id = ?", (pid,))


def redo_failed(con, row, s: Settings):
    """A photo queued again (requeue) that couldn't be read: tried again a few times, then put back as it was,
    'done' with its old results and sightings, for the next recount to queue again (after the source changes or
    answers again: service.py). A done photo never becomes 'error' because its file can't be read."""
    pid = row["photo_id"]
    with con:
        if row["attempts"] + 1 < MAX_ATTEMPTS:
            con.execute("UPDATE photos SET attempts = attempts + 1 WHERE photo_id = ? AND status = 'queued'", (pid,))
            return
        if con.execute("UPDATE photos SET status = 'done', attempts = 0 WHERE photo_id = ? AND status = 'queued'",
                       (pid,)).rowcount != 1:
            return
        vids = {r[0] for r in con.execute("SELECT DISTINCT visit_id FROM sightings WHERE photo_id = ? "
                                          "AND visit_id IS NOT NULL", (pid,))}
        con.execute("DELETE FROM sightings WHERE photo_id = ?", (pid,))
        regroup(con, vids, s)
        if db.usable_ts(row["ts"]):           # its sightings again, from the stored boxes (as retime_camera does)
            rows = con.execute(DET_SELECT + " WHERE d.photo_id = ? ORDER BY d.det_id", (pid,)).fetchall()
            add_sightings(con, pid, db.parse_ts(row["ts"]), row["camera"], bool(row["ir"]),
                          labeled_from_rows(rows, s), s)
    log.warning("photo %s: couldn't be read to process it again, its old results are kept", row["path"])


class NotQueued(Exception):
    pass


def claim(con, pid):
    """The first write of a photo's results: takes the write lock, and gives up (NotQueued, rolling back) if the
    photo isn't queued any more, e.g. it got its results from another server's backup meanwhile (merge.py)."""
    if con.execute("UPDATE photos SET status = status WHERE photo_id = ? AND status = 'queued'", (pid,)).rowcount != 1:
        raise NotQueued(pid)


def pack(vec) -> bytes:
    """An embedding as stored: float16 (1 KB for BioCLIP's 512 values, 1.5 KB for BioCLIP 2's 768)."""
    import numpy as np
    return np.asarray(vec, np.float16).tobytes()


DET_COLS = ("cat", "conf", "x", "y", "w", "h", "label", "label_prob", "label_source", "alt_label", "alt_prob")


# Stored detections with the owner's label for each box (user_labels.counted, corrections.py), the way they're counted.
# The owner's label is kept apart from the model's (detections.label), so a model run again never overwrites it.
DET_SELECT = ("SELECT d.*, u.counted AS fix FROM detections d "
              "LEFT JOIN user_labels u ON u.det_id = d.det_id AND u.counted IS NOT NULL")
NOT_ANIMAL_FIXES = ("person", "vehicle", "extra")    # the owner said: not an animal to count (a person, a vehicle, a
                                                     # second box on an animal already counted)


def fix_of(r):
    """The owner's label for a stored box (DET_SELECT's fix), or None."""
    try:
        return r["fix"]
    except (KeyError, IndexError):
        return None


def labeled_from_rows(rows, s: Settings) -> list:
    """Stored detections as (box, (label, prob, source) or None) pairs, the way they are counted: animal boxes at
    MIN_ANIMAL_CONF and up that were classified and aren't flagged (a repeat detection, repeats.py) get their
    counted label (models.counted_label: "none" may give way to the runner-up). The rest get None. A box the owner
    labeled (fix_of: "Wrong animal?" or the Teach page) counts as that, whatever the model, the threshold or the
    repeat filter says ("user": checked by you); one the owner called a person, a vehicle or not a separate animal
    doesn't count as an animal."""
    out = []
    for r in rows:
        d = models.Det(r["cat"], r["conf"], (r["x"], r["y"], r["w"], r["h"]))
        lab, fix = None, fix_of(r)
        if fix is None and r["label_source"] == "user":
            fix = r["label"]                  # marked by the owner (labelhist), e.g. in results brought in from a backup
        if fix is not None and r["cat"] == "animal":
            lab = None if fix in NOT_ANIMAL_FIXES else (fix, 1.0, "user")
        elif r["cat"] == "animal" and r["conf"] >= s.min_animal_conf and r["label"] is not None and not r["flag"]:
            label, prob = models.counted_label(r["conf"], r["label"], r["label_prob"], r["alt_label"], r["alt_prob"])
            lab = (label, prob or 0.0, r["label_source"] or "model")     # an odd old row: counted, never an error
        out.append((d, lab))
    return out


def needs_models(rows, s: Settings) -> bool:
    """True if counting this photo at the current settings needs the models again: an animal box at MIN_ANIMAL_CONF
    or up was never classified (it was below the threshold when processed), or a "none" box strong enough for
    models.counted_label was classified before the runner-up label was stored."""
    for r in rows:
        if r["cat"] != "animal" or r["conf"] < s.min_animal_conf or fix_of(r) is not None:
            continue
        if r["label"] is None:
            return True
        if (r["label"] == "none" and r["label_source"] == "model" and r["alt_label"] is None
                and r["conf"] >= models.NONE_OVERRIDE_CONF):
            return True
    return False


# One animal is counted once. Two boxes of different species that cover the same animal (RT-DETR boxed the whole
# deer and its back half; the classifier called one deer, the other raccoon) are one animal: the box with the best
# label x box score keeps its label and the other is only its runner-up. "The same animal": the boxes' IoU is at
# least SAME_ANIMAL_IOU, or the smaller lies at least SAME_ANIMAL_CONTAIN inside the bigger and is at least
# SAME_ANIMAL_RATIO of its area. On the hand-labelled validation archive no two real animals of different species
# overlapped that much (the most: IoU 0.19); a raccoon in front of a deer is a small box inside a big one, kept.
SAME_ANIMAL_IOU = 0.4
SAME_ANIMAL_CONTAIN = 0.8
SAME_ANIMAL_RATIO = 0.4


def same_animal(a, b) -> bool:
    """Two boxes (normalized x, y, w, h) that cover one animal (see SAME_ANIMAL_IOU)."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    iw = min(ax + aw, bx + bw) - max(ax, bx)
    ih = min(ay + ah, by + bh) - max(ay, by)
    if iw <= 0 or ih <= 0:
        return False
    inter = iw * ih
    small, big = sorted((max(0.0, aw * ah), max(0.0, bw * bh)))
    if small <= 0:
        return False
    return (inter / (small + big - inter) >= SAME_ANIMAL_IOU
            or (inter / small >= SAME_ANIMAL_CONTAIN and small >= SAME_ANIMAL_RATIO * big))


def one_label_per_animal(animals: list) -> list:
    """(box, label) pairs with a box of another species on the same animal (same_animal) left out: the best
    label x box score wins. Keeps the input order."""
    if len(animals) < 2:
        return list(animals)
    kept: list = []
    for it in sorted(animals, key=lambda p: -(p[1][1] * p[0].conf)):
        if not any(models.species_group(k[1][0]) != models.species_group(it[1][0])
                   and same_animal(k[0].bbox, it[0].bbox) for k in kept):
            kept.append(it)
    order = {id(it): i for i, it in enumerate(animals)}
    return sorted(kept, key=lambda it: order[id(it)])


def counted(labeled, contain: float | None = models.CONTAIN) -> list:
    """The (box, label) pairs that count as animals: classified, not 'none', not a duplicate box nested in a
    bigger box of the same species group (models.suppress_contained), and not a second label on the same animal
    (one_label_per_animal)."""
    animals = [(d, lab) for d, lab in labeled if lab and lab[0] != "none"]
    animals = models.suppress_contained(animals, contain, det=lambda p: p[0],
                                        kind=lambda p: models.species_group(p[1][0]))
    return one_label_per_animal(animals)


def sighting_values(labeled, contain: float | None = models.CONTAIN) -> list[tuple]:
    """One (label, count, confidence, score, id_source) per species in the photo, sorted by label."""
    counts, best = Counter(), {}
    for d, lab in counted(labeled, contain):
        label, prob, src = lab
        counts[label] += 1
        score = prob * d.conf
        if label not in best or score > best[label][0]:
            best[label] = (score, prob, src)
    return [(lab, n, best[lab][1], best[lab][0], best[lab][2]) for lab, n in sorted(counts.items())]


def values_key(vals) -> list:
    """Sighting values in a form to compare (recount: only photos whose counts change are rewritten)."""
    return sorted((lab, n, round(conf, 6), round(score, 6), src) for lab, n, conf, score, src in vals)


# --------------------------------------------------------------------------- bursts
# A burst: one camera's photos of animals, each no more than BURST_SECONDS after the one before (multi-shot mode,
# or an animal that keeps setting the camera off). Its frames show the same animals, so a species the model saw in
# only some frames, never beside the burst's main species in one frame, is that animal mislabeled: it's counted
# as the main species (the frames stay; their label changes). The main species: one checked by eye, else the one
# in the most frames, else the best score. A species stays as it is when it was checked by eye, when it's in a
# frame together with the main species (two animals), when it's in more frames than the main species, or when the
# model was sure of it (FOLD_MAX_PROB, the galleries' bar, or more sure than of the main species).
# "Wrong animal?" on one photo changes that photo only: its burst is judged by what the photo counted as before the
# fix (before_photo_fixes), so the frames beside it count as they did. A fix of a whole visit, and a label from the
# Teach page, do count as checked by eye here.
BURST_SECONDS = 60
FOLD_MAX_PROB = 0.75
GUESS = ("model", "zero-shot")      # id sources that are the models' guesses (web.checked)


def before_photo_fixes(con, pids) -> dict[int, dict]:
    """{det_id: the box's columns as they were before} for the boxes in these photos that a "Wrong animal?" on one photo
    holds: the model's label, or what a fix of a whole visit or the Teach page had said before it."""
    held = []
    pids = list(pids)
    for i in range(0, len(pids), 500):
        part = pids[i:i + 500]
        held += db.at_once(con, "SELECT det_id, correction_id, model_label, model_prob FROM user_labels WHERE det_id IS "
                                "NOT NULL AND correction_id IS NOT NULL AND counted IS NOT NULL AND photo_id IN "
                                f"({','.join('?' * len(part))})", part)
    if not held:
        return {}
    made: dict = {}                              # correction id: (its target, undone, {det_id: what it replaced})

    def correction(cid):
        if cid not in made:
            r = con.execute("SELECT target, prev, undone_at FROM corrections WHERE correction_id = ?", (cid,)).fetchone()
            made[cid] = ({}, False, {}) if r is None else (
                json.loads(r["target"]), bool(r["undone_at"]), {x["det_id"]: x for x in json.loads(r["prev"])})
        return made[cid]

    def one_photo(cid) -> bool:
        """Made on one photo, or a fix of such a fix."""
        seen = set()
        while cid is not None and cid not in seen:
            seen.add(cid)
            target = correction(cid)[0]
            if target.get("photo_id") is not None:
                return True
            cid = target.get("correction_id")
        return False

    out = {}
    for h in held:
        if not one_photo(h["correction_id"]):
            continue
        cid, was, seen = h["correction_id"], None, set()
        while cid is not None and cid not in seen and (one_photo(cid) or correction(cid)[1]):
            seen.add(cid)
            was = correction(cid)[2].get(h["det_id"]) or {}
            cid = was.get("correction_id")
        out[h["det_id"]] = {"fix": (was or {}).get("counted"), "label": h["model_label"], "label_prob": h["model_prob"],
                            "label_source": "model", "alt_label": None, "alt_prob": None}
    ids = [d for d, x in out.items() if x["fix"] is None]
    for i in range(0, len(ids), 500):            # the model's label with its runner-up, as labelhist.unmark puts it back
        part = ids[i:i + 500]
        for r in sorted(db.at_once(con, "SELECT hist_id, det_id, old_label, old_prob, old_source, old_alt, old_alt_prob "
                                        "FROM label_history WHERE new_source = 'user' AND COALESCE(old_source, '') != 'user' "
                                        f"AND det_id IN ({','.join('?' * len(part))})", part), key=lambda r: r["hist_id"]):
            out[r["det_id"]].update(label=r["old_label"], label_prob=r["old_prob"], label_source=r["old_source"] or "model",
                                    alt_label=r["old_alt"], alt_prob=r["old_alt_prob"])
    return out


def values_before(con, rows_of: dict, s: Settings, contain: float | None = models.CONTAIN) -> dict:
    """{photo id: sighting values without its one-photo fixes}, for the photos that have any (fold_burst's before).
    rows_of: {photo id: its boxes (DET_SELECT)}."""
    old = before_photo_fixes(con, [pid for pid, rows in rows_of.items() if any(fix_of(r) is not None for r in rows)])
    return {pid: sighting_values(labeled_from_rows([{**dict(r), **old.get(r["det_id"], {})} for r in rows], s), contain)
            for pid, rows in rows_of.items() if any(r["det_id"] in old for r in rows)} if old else {}


def fold_burst(frames: list, before: dict | None = None) -> dict:
    """frames: [(photo id, sighting values)] of one burst. before: {photo id: its values without the owner's fixes of
    just that photo} (values_before): the burst is judged by those. Returns {photo id: sighting values as counted}."""
    out = {pid: list(vals) for pid, vals in frames}
    if len(frames) < 2:
        return out
    groups: dict = {}
    for pid, vals in frames:
        for lab, n, conf, score, src in (before or {}).get(pid, vals):
            g = groups.setdefault(models.species_group(lab), {"frames": set(), "checked": False, "conf": 0.0,
                                                              "score": 0.0, "labels": Counter()})
            g["frames"].add(pid)
            g["checked"] = g["checked"] or src not in GUESS
            g["conf"] = max(g["conf"], conf)
            g["score"] = max(g["score"], score)
            g["labels"][lab] += score + (1.0 if src not in GUESS else 0.0)
    if len(groups) < 2:
        return out
    main = max(groups, key=lambda k: (groups[k]["checked"], len(groups[k]["frames"]), groups[k]["score"], k))
    m = groups[main]
    label = max(m["labels"], key=lambda lab: (m["labels"][lab], lab))
    fold = {k for k, g in groups.items() if k != main and not g["checked"] and not (g["frames"] & m["frames"])
            and len(g["frames"]) <= len(m["frames"]) and g["conf"] < FOLD_MAX_PROB and g["conf"] < m["conf"]}
    if not fold:
        return out
    for pid, vals in frames:
        # (checked by eye: only in a photo fixed on its own, and it stays what the owner said)
        if not any(models.species_group(v[0]) in fold and v[4] in GUESS for v in vals):
            continue
        merged: dict = {}
        for lab, n, conf, score, src in vals:
            if models.species_group(lab) in fold and src in GUESS:   # never the best photo of the main species: score 0
                lab, score = label, 0.0
            if lab in merged:
                o = merged[lab]
                merged[lab] = (lab, o[1] + n, max(o[2], conf), max(o[3], score), o[4] if o[4] not in GUESS else src)
            else:
                merged[lab] = (lab, n, conf, score, src)
        out[pid] = [merged[k] for k in sorted(merged)]
    return out


def _frames(con, camera: str, lo: str, hi: str, s: Settings, contain: float | None = models.CONTAIN) -> list[tuple[int, str]]:
    """(photo id, ts) of this camera's photos that make bursts between two times, oldest first: the ones with
    sightings, going by what a photo fixed on its own counted as before (one now "Not an animal" is still a frame)."""
    rows = {(r[0], r[1]) for r in con.execute("SELECT DISTINCT photo_id, ts FROM sightings WHERE camera = ? AND ts >= ? "
                                              "AND ts <= ? AND " + db.TS_OK, (camera, lo, hi))}
    fixed = {r[0]: r[1] for r in con.execute(
        "SELECT p.photo_id, p.ts FROM photos p WHERE p.camera = ? AND p.ts >= ? AND p.ts <= ? AND p.status = 'done' "
        f"AND {db.TS_OK} AND EXISTS (SELECT 1 FROM user_labels u WHERE u.photo_id = p.photo_id AND u.correction_id IS NOT NULL)",
        (camera, lo, hi))}
    if fixed:
        for pid, vals in values_before(con, _boxes(con, list(fixed)), s, contain).items():
            (rows.add if vals else rows.discard)((pid, fixed[pid]))
    return sorted(rows, key=lambda r: (r[1], r[0]))


def _boxes(con, pids: list) -> dict[int, list]:
    """{photo id: its boxes (DET_SELECT), in order}."""
    out: dict = {}
    for i in range(0, len(pids), 500):
        part = pids[i:i + 500]
        for r in con.execute(DET_SELECT + f" WHERE d.photo_id IN ({','.join('?' * len(part))}) ORDER BY d.det_id", part):
            out.setdefault(r["photo_id"], []).append(r)
    return out


def burst_members(con, camera: str, ts: str, s: Settings, contain: float | None = models.CONTAIN) -> list[tuple[int, str]]:
    """(photo id, ts) of the photos (_frames) in the burst on this camera that holds ts, oldest first."""
    gap = timedelta(seconds=BURST_SECONDS)
    t = db.parse_ts(ts)
    span = timedelta(minutes=30)
    while True:
        rows = _frames(con, camera, (t - span).strftime(ISO), (t + span).strftime(ISO), s, contain)
        times = [db.parse_ts(r[1]) for r in rows]
        if not rows or t not in times:
            return []
        i = times.index(t)
        lo = i
        while lo > 0 and times[lo] - times[lo - 1] <= gap:
            lo -= 1
        hi = max(k for k, x in enumerate(times) if x == t)
        while hi < len(times) - 1 and times[hi + 1] - times[hi] <= gap:
            hi += 1
        if (times[lo] - (t - span) > gap and (t + span) - times[hi] > gap) or span > timedelta(days=2):
            return [(r[0], r[1]) for r in rows[lo:hi + 1]]
        span *= 4                             # the burst reaches the edge of what was read: read more


def settle_burst(con, camera: str, ts: str, s: Settings, contain: float | None = models.CONTAIN) -> int:
    """Count the burst on this camera that holds ts (a sighting's time) the way fold_burst says, from the stored
    boxes: the sightings of its photos that change are written again and their visits rebuilt. Inside the
    caller's transaction. Returns how many photos changed."""
    members = burst_members(con, camera, ts, s, contain)
    if not members or (len(members) == 1 and not _folded(con, members[0][0])):
        return 0
    pids = [pid for pid, _ in members]
    q = ",".join("?" * len(pids))
    dets = _boxes(con, pids)
    want = fold_burst([(pid, sighting_values(labeled_from_rows(dets.get(pid, []), s), contain)) for pid in pids],
                      values_before(con, dets, s, contain))
    have: dict = {}
    for r in con.execute(f"SELECT photo_id, label, count, confidence, score, id_source FROM sightings "
                         f"WHERE photo_id IN ({q})", pids):
        have.setdefault(r["photo_id"], []).append(tuple(r))  # (photo id, label, ...)
    changed = [pid for pid in pids if values_key(want[pid]) != values_key([h[1:] for h in have.get(pid, [])])]
    if not changed:
        return 0
    q = ",".join("?" * len(changed))
    vids = {r[0] for r in con.execute(f"SELECT DISTINCT visit_id FROM sightings WHERE photo_id IN ({q}) "
                                      "AND visit_id IS NOT NULL", changed)}
    con.execute(f"DELETE FROM sightings WHERE photo_id IN ({q})", changed)
    regroup(con, vids, s)
    info = {r["photo_id"]: r for r in con.execute(f"SELECT photo_id, ts, ir FROM photos WHERE photo_id IN ({q})",
                                                  changed)}
    when = dict(members)
    for pid in changed:
        insert_sightings(con, pid, db.parse_ts(when[pid]), camera, bool(info[pid]["ir"]) if pid in info
                         else False, want[pid], s)
    return len(changed)


def _folded(con, pid) -> bool:
    """A photo whose sightings carry a label folded into its burst's main species (score 0, fold_burst)."""
    return con.execute("SELECT 1 FROM sightings WHERE photo_id = ? AND score = 0", (pid,)).fetchone() is not None


def settle_around(con, s: Settings, pairs) -> int:
    """After sightings were removed or moved: settle the bursts next to each (camera, ts), the nearest photo with
    sightings before and after it on that camera, within BURST_SECONDS (removing a frame may split a burst or
    change its main species). Inside the caller's transaction. Returns how many photos changed."""
    n = 0
    gap = timedelta(seconds=BURST_SECONDS)
    for cam, ts in sorted({(c, t) for c, t in pairs if c and db.usable_ts(t)}):
        t = db.parse_ts(ts)
        lo, hi = (t - gap).strftime(ISO), (t + gap).strftime(ISO)
        times = [x for _, x in _frames(con, cam, lo, hi, s)]
        near = [max((x for x in times if x <= ts), default=None), min((x for x in times if x > ts), default=None)]
        for x in near:
            if x:
                n += settle_burst(con, cam, x, s)
    return n


def sighting_spots(con, where: str, args=()) -> set[tuple[str, str]]:
    """(camera, ts) of the sightings matching where (before they're removed: settle_around them after)."""
    return {(r[0], r[1]) for r in con.execute(f"SELECT DISTINCT camera, ts FROM sightings WHERE {where}", args)}


def add_sightings(con, pid, ts: datetime, camera, ir, labeled, s: Settings, contain: float | None = models.CONTAIN):
    """A photo's sightings from its boxes (labeled), then its burst settled (settle_burst): a burst frame the
    model gave another species is counted as the burst's main one."""
    vals = sighting_values(labeled, contain)
    if not vals and not con.execute("SELECT 1 FROM user_labels WHERE photo_id = ? AND correction_id IS NOT NULL",
                                    (pid,)).fetchone():     # (fixed to nothing: still a frame of its burst)
        return
    insert_sightings(con, pid, ts, camera, ir, vals, s)
    settle_burst(con, camera, ts.strftime(ISO), s, contain)


def insert_sightings(con, pid, ts: datetime, camera, ir, vals, s: Settings):
    """Write a photo's sighting values and put them into a visit."""
    if vals:
        assign_visit(con, ts, s, write_sightings(con, pid, ts, camera, ir, vals, s))


def write_sightings(con, pid, ts: datetime, camera, ir, vals, s: Settings, spots: dict | None = None,
                    later: list | None = None) -> int:
    """Write a photo's sighting values, not in a visit yet (assign_visit, rebuild_visits). Returns its property.
    spots: {camera: (property, place)}, kept between the photos of one job (looked up and filled in here). later: the
    rows go in this list instead, for insert_rows to write them all at once."""
    spots = {} if spots is None else spots
    if camera not in spots:
        p = places.property_of_camera(con, camera)
        spots[camera] = p, places.place_of(con, s, p)
    pid_, pl = spots[camera]
    lt = astro.light(ts, pl.lat, pl.lon, s.zone, ir)
    moon = astro.moon_phase(ts.date())
    rows = [(pid, ts.strftime(ISO), camera, lab, n, conf, score, src, lt, moon) for lab, n, conf, score, src in vals]
    if later is None:
        insert_rows(con, rows)
    else:
        later += rows
    return pid_


def insert_rows(con, rows: list) -> None:
    """Write rows of sightings, many per statement: after each one Python waits its turn with the busy threads."""
    for i in range(0, len(rows), 90):                    # (under 999 values each, whatever this SQLite's limit is)
        part = rows[i:i + 90]
        con.execute("INSERT INTO sightings (photo_id, ts, camera, label, count, confidence, score, id_source, light, moon) "
                    "VALUES " + ", ".join(["(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"] * len(part)), [v for r in part for v in r])


def rebuild_visits(con, vids, props, s: Settings, all_of_them: bool = False) -> None:
    """Put the sightings of these visits, and those not in a visit yet on these properties, into visits again: runs no
    more than the visit gap apart, joined with the visits they touch. The same visits as assign_visit makes one
    sighting time after another, but each is worked out once. all_of_them: these properties have no other visits, so
    none is looked for."""
    gap = timedelta(minutes=s.visit_gap_minutes)
    vids, props = set(vids), set(props)
    for part in [sorted(vids)[i:i + 500] for i in range(0, len(vids), 500)]:
        q = ",".join("?" * len(part))
        props |= {r[0] for r in con.execute(f"SELECT DISTINCT property_id FROM visits WHERE visit_id IN ({q})", part)}
        con.execute(f"UPDATE sightings SET visit_id = NULL WHERE visit_id IN ({q})", part)
        con.execute(f"DELETE FROM visits WHERE visit_id IN ({q})", part)
    for prop in sorted(props):
        times = [db.parse_ts(t) for t in sorted(r["ts"] for r in db.at_once(
            con, "SELECT DISTINCT ts FROM sightings WHERE visit_id IS NULL AND " + db.TS_OK + " AND camera IN "
            "(SELECT camera FROM cameras WHERE property_id = ?)", (prop,)))]
        runs = []
        for t in times:
            if runs and t - runs[-1][1] <= gap:
                runs[-1][1] = t
            else:
                runs.append([t, t])
        for a, b in runs:
            hits = [] if all_of_them else [r[0] for r in con.execute(
                "SELECT visit_id FROM visits WHERE property_id = ? AND start_ts <= ? AND end_ts >= ? AND start_ts >= ? "
                "ORDER BY visit_id",
                (prop, (b + gap).strftime(ISO), (a - gap).strftime(ISO), earliest_start(con, prop, a - gap)))]
            if hits:
                keep = hits[0]
                for other in hits[1:]:
                    con.execute("UPDATE sightings SET visit_id = ? WHERE visit_id = ?", (keep, other))
                    con.execute("DELETE FROM visits WHERE visit_id = ?", (other,))
            else:
                keep = con.execute("INSERT INTO visits (property_id, start_ts, end_ts, photos, animals_max, bucks, does, "
                                   "cameras) VALUES (?, ?, ?, 0, '{}', 0, 0, '')",
                                   (prop, a.strftime(ISO), b.strftime(ISO))).lastrowid
            # +visit_id: found by time, not through every sighting that waits for its visit
            con.execute("UPDATE sightings SET visit_id = ? WHERE +visit_id IS NULL AND ts BETWEEN ? AND ? AND camera IN "
                        "(SELECT camera FROM cameras WHERE property_id = ?)",
                        (keep, a.strftime(ISO), b.strftime(ISO), prop))
            refresh_visit(con, keep)


def assign_visit(con, ts: datetime, s: Settings, property_id: int):
    """Put the unassigned sightings at ts on this property's cameras into a visit, merging visits they bridge."""
    gap = timedelta(minutes=s.visit_gap_minutes)
    lo, hi = (ts - gap).strftime(ISO), (ts + gap).strftime(ISO)
    hits = [r[0] for r in con.execute("SELECT visit_id FROM visits WHERE property_id = ? AND start_ts <= ? "
                                      "AND end_ts >= ? AND start_ts >= ? ORDER BY visit_id",
                                      (property_id, hi, lo, earliest_start(con, property_id, ts - gap)))]
    t = ts.strftime(ISO)
    if hits:
        keep = hits[0]
        for other in hits[1:]:
            con.execute("UPDATE sightings SET visit_id = ? WHERE visit_id = ?", (keep, other))
            con.execute("DELETE FROM visits WHERE visit_id = ?", (other,))
    else:
        keep = con.execute("INSERT INTO visits (property_id, start_ts, end_ts, photos, animals_max, bucks, does, "
                           "cameras) VALUES (?, ?, ?, 0, '{}', 0, 0, '')", (property_id, t, t)).lastrowid
    con.execute("UPDATE sightings SET visit_id = ? WHERE +visit_id IS NULL AND ts = ? "
                "AND camera IN (SELECT camera FROM cameras WHERE property_id = ?)", (keep, t, property_id))
    refresh_visit(con, keep)


VISIT_SPAN = "julianday(end_ts) - julianday(start_ts)"     # the visits_span index's expression (db.py)


def earliest_start(con, property_id: int, lo: datetime) -> str:
    """The earliest start a visit of this property ending at lo or later can have: lo less its longest visit (the
    visits_span index), so assign_visit reads only the visits near a photo instead of every visit before it (which
    made grouping a season's visits take minutes). '' (no bound) when a visit's times aren't stored times."""
    # two lookups in the index (one query with both would read all of the property's visits)
    span = con.execute(f"SELECT max({VISIT_SPAN}) FROM visits WHERE property_id = ?", (property_id,)).fetchone()[0]
    if span is None or con.execute(f"SELECT 1 FROM visits WHERE property_id = ? AND {VISIT_SPAN} IS NULL LIMIT 1",
                                   (property_id,)).fetchone():
        return ""
    # a second more than the longest visit: julianday's rounding can never leave one out
    return (lo - timedelta(days=span, seconds=1)).strftime(ISO)


def refresh_visit(con, vid):
    # the best photo of a tie: the first, whatever the order they were written in
    rows = sorted(db.at_once(con, "SELECT sighting_id, photo_id, ts, camera, label, count, score FROM sightings WHERE "
                             "visit_id = ?", (vid,)), key=lambda r: (r["ts"], r["photo_id"], r["sighting_id"]))
    if not rows:
        con.execute("DELETE FROM visits WHERE visit_id = ?", (vid,))
        return
    v = visit_values(rows)
    con.execute("UPDATE visits SET " + ", ".join(f"{c} = ?" for c in v) + " WHERE visit_id = ?", (*v.values(), vid))


def visit_values(rows) -> dict:
    """A visit's columns from its sightings, oldest first."""
    mx, best = Counter(), {}
    for r in rows:
        mx[r["label"]] = max(mx[r["label"]], r["count"])
        best[r["photo_id"]] = max(best.get(r["photo_id"], 0), r["score"])
    return {"start_ts": min(r["ts"] for r in rows), "end_ts": max(r["ts"] for r in rows), "photos": len(best),
            "animals_max": json.dumps(dict(mx.most_common())), "bucks": mx.get("buck", 0), "does": mx.get("doe", 0),
            "best_photo_id": max(best, key=best.get), "cameras": ",".join(sorted({r["camera"] for r in rows}))}


def remove_photo(con, pid, s: Settings):
    """Drop a photo's results (when the file changed), splitting or shrinking its visit."""
    vids = {r[0] for r in con.execute("SELECT DISTINCT visit_id FROM sightings WHERE photo_id = ? "
                                      "AND visit_id IS NOT NULL", (pid,))}
    spots = sighting_spots(con, "photo_id = ?", (pid,))
    con.execute("DELETE FROM sightings WHERE photo_id = ?", (pid,))
    con.execute("DELETE FROM detections WHERE photo_id = ?", (pid,))
    regroup(con, vids, s)
    settle_around(con, s, spots)              # the frames of its burst, counted without it


def reset_camera(con, camera: str, s: Settings):
    """Drop every result from one camera (its clock setting changed), so its photos can be reprocessed."""
    vids = {r[0] for r in con.execute("SELECT DISTINCT visit_id FROM sightings WHERE camera = ? "
                                      "AND visit_id IS NOT NULL", (camera,))}
    con.execute("DELETE FROM sightings WHERE camera = ?", (camera,))
    con.execute("DELETE FROM detections WHERE photo_id IN (SELECT photo_id FROM photos WHERE camera = ?)",
                (camera,))
    regroup(con, vids, s)


RETIME_BATCH = 25         # photos per write transaction (retime_camera's between)


def retime_camera(con, camera: str, s: Settings, on_photo=None, between=None) -> dict:
    """Work out one camera's photo times again from the stored camera times (photos.cam_time), the way
    process_one does, after its clock setting or the time zone changed; then rebuild its sightings and visits from
    the stored detections. The same result as processing its photos again, without reading or detecting anything.
    Done photos without a stored cam_time are put back in the queue (they need reading anyway). Runs in the
    caller's transaction; on_photo(n) is told how many photos are done so far. between: called after every
    RETIME_BATCH photos to end that transaction and begin another, so other writes get their turn (a season on one
    camera takes minutes); cut short, it can be run again from the start with the same result. Returns
    {"photos", "changed", "requeued"}."""
    cam = con.execute("SELECT clock, offset_hours FROM cameras WHERE camera = ?", (camera,)).fetchone()
    rows = con.execute("SELECT photo_id, cam_time, ts, ir FROM photos WHERE camera = ? AND status = 'done' "
                       "ORDER BY path", (camera,)).fetchall()
    stats = {"photos": len(rows), "changed": 0, "requeued": 0}
    if cam is None or not rows:
        return stats
    missing = [r["photo_id"] for r in rows if not r["cam_time"]]
    for pid in missing:
        requeue(con, pid)
    stats["requeued"] = len(missing)
    for i in range(0, len(rows), RETIME_BATCH):
        if i and between:
            between()
        _retime_batch(con, camera, cam, rows[i:i + RETIME_BATCH], s, stats)
        if on_photo:
            on_photo(min(i + RETIME_BATCH, len(rows)))
    return stats


def _retime_batch(con, camera: str, cam, rows, s: Settings, stats: dict) -> None:
    """Some of a camera's photos, in the caller's transaction: their sightings go and come back at the right times. The
    photos are read again first: since the batch before, the owner may have fixed, moved or removed some."""
    q = ",".join("?" * len(rows))
    now = {r["photo_id"]: r for r in con.execute(
        f"SELECT photo_id, status, cam_time, ts, ir FROM photos WHERE camera = ? AND photo_id IN ({q})",
        (camera, *(r["photo_id"] for r in rows)))}
    if not now:
        return
    ids, q = list(now), ",".join("?" * len(now))
    vids = {r[0] for r in con.execute(f"SELECT DISTINCT visit_id FROM sightings WHERE photo_id IN ({q}) "
                                      "AND visit_id IS NOT NULL", ids)}
    spots = sighting_spots(con, f"photo_id IN ({q})", ids)
    con.execute(f"DELETE FROM sightings WHERE photo_id IN ({q})", ids)
    regroup(con, vids, s)
    settle_around(con, s, spots)
    dets: dict = {}
    for r in con.execute(DET_SELECT + f" WHERE d.photo_id IN ({q}) ORDER BY d.det_id", ids):
        dets.setdefault(r["photo_id"], []).append(r)
    for x in rows:
        r = now.get(x["photo_id"])
        if r is None or r["status"] != "done" or not db.usable_ts(r["cam_time"]):
            continue
        ts = astro.corrected_time(db.parse_ts(r["cam_time"]), cam["clock"], cam["offset_hours"], s.zone)
        if ts.strftime(ISO) != r["ts"]:
            con.execute("UPDATE photos SET ts = ? WHERE photo_id = ?", (ts.strftime(ISO), r["photo_id"]))
            stats["changed"] += 1
        else:               # the same local time can be another moment under the new clock setting (moments.py)
            con.execute("UPDATE photos SET ts_utc = NULL WHERE photo_id = ?", (r["photo_id"],))
        add_sightings(con, r["photo_id"], ts, camera, bool(r["ir"]), labeled_from_rows(dets.get(r["photo_id"], []), s), s)


def regroup(con, vids, s: Settings):
    """Rebuild the given visits from their remaining sightings (a visit may shrink, split or vanish)."""
    if vids:
        rebuild_visits(con, vids, (), s)


def regroup_property(con, property_id: int, s: Settings):
    """Rebuild every visit on one property from its sightings (its cameras or the visit gap changed)."""
    con.execute("UPDATE sightings SET visit_id = NULL WHERE visit_id IN "
                "(SELECT visit_id FROM visits WHERE property_id = ?)", (property_id,))
    con.execute("DELETE FROM visits WHERE property_id = ?", (property_id,))
    rebuild_visits(con, (), (property_id,), s, all_of_them=True)


def regroup_all(con, s: Settings):
    for (pid,) in con.execute("SELECT property_id FROM properties").fetchall():
        regroup_property(con, pid, s)


def move_camera(con, camera: str, property_id: int, s: Settings):
    """Put a camera on another property: its sightings get that property's sun times and join its visits."""
    old = places.property_of_camera(con, camera)
    if old == property_id:
        return
    con.execute("UPDATE cameras SET property_id = ? WHERE camera = ?", (property_id, camera))
    relight(con, s, [camera])
    regroup_property(con, old, s)
    regroup_property(con, property_id, s)


def relight(con, s: Settings, cameras=None):
    """Recompute dawn/day/dusk/night for sightings (cameras None: all), after a location changed."""
    pls = places.places(con, s)
    cp = places.camera_props(con)
    q = "SELECT s.sighting_id, s.ts, s.camera, p.ir FROM sightings s JOIN photos p USING (photo_id)"
    for r in con.execute(q).fetchall():
        if not db.usable_ts(r["ts"]) or cameras is not None and r["camera"] not in cameras:
            continue
        pl = pls.get(cp.get(r["camera"], places.DEFAULT_PROPERTY)) or pls[places.DEFAULT_PROPERTY]
        con.execute("UPDATE sightings SET light = ? WHERE sighting_id = ?",
                    (astro.light(db.parse_ts(r["ts"]), pl.lat, pl.lon, s.zone, bool(r["ir"])),
                     r["sighting_id"]))


def queue_counts(con) -> dict:
    return {r[0]: r[1] for r in con.execute("SELECT status, count(*) FROM photos GROUP BY status")}
