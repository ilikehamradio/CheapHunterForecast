"""Bring in results from another server: the photo-processing results in a backup file, merged into this server
(Settings → Backup and restore → Bring in results from another server, or `chforecast merge-results FILE`). For
when the same photos were processed somewhere else already, so this server doesn't spend days doing it again.

The file is checked exactly as a restore checks it (backup.check_archive: size, members, integrity, schema), and
only its forecast.db is read. Nothing else in the file is used, and from the database only results are taken:
never its settings, admin token, share keys, setup state, storage sign-ins or SFTP keys, its Teach labels, or its
feeders and refills. This server keeps its own of all of those.

What's brought in, per photo: its status, time, temperature, infrared flag and people count, its detection boxes
with their species labels and repeat flags, and the boxes' embeddings. Sightings and visits aren't copied: they are
worked out again here from those boxes at this server's settings (pipeline.add_sightings), so they always fit this
server's other photos. Cameras and properties are added only when this server has none by that id (cameras) or
name (properties); one of yours is never changed, except that a camera location this server doesn't know yet is
filled in, as the worker does from a photo's GPS.

Matching: a photo gets results only when this server already has it in its list (its poller found it) at the same
path and the same size, and it isn't processed here yet (queued, or failed). Paths are relative to the photo
source's folder. If one server's source is the folder and the other's is its parent, every path differs by one
leading folder: the merge tries that (adding or removing one leading folder) and uses whichever matches the most
photos, and the preview says so. Photos this server hasn't found yet are skipped by default: it can't tell yet
whether they'll ever show up under that path. --add-unseen (or the checkbox) adds them as processed anyway, so
the poller skips them when it finds them; use it only when the source holds the very same files.

The incoming database is migrated to this version's schema on a private copy first (db.init), so a backup from
an older version works. The merge is safe while the server runs: short write transactions of a few hundred photos
each, and the worker never overwrites a photo that was merged while it was reading it (pipeline.process_one claims
the photo first). Running it twice changes nothing the second time: merged photos aren't queued any more.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import tempfile
from collections import Counter
from pathlib import Path

from . import astro, backup, db, photocache, pipeline, switch
from .sources import camera_name

log = logging.getLogger(__name__)
BATCH = 200
OPEN_LOCAL = ("queued", "error")          # local photos that may still get results
RESULTS = ("done", "duplicate")           # incoming photos that have results to give
PREFIX_CANDIDATES = 20
STAGED_GLOB = ".merge-*.db"
# emptied in the staged copy: never brought in (a write warning must be accepted on this server itself)
DROPPED = ("share_keys", "devices", "settings", "user_labels", "corrections", "label_history", "imports", "card_cameras",
           "forecasts", "weather_hourly", "weather_forecast", "refills", "feeders", "write_acks", "uploaded_files", "tidy_files", "tidy_jobs")
ISO = pipeline.ISO


class MergeError(backup.BackupError):
    pass


# --------------------------------------------------------------------------- reading the file
def open_file(s, upload: Path, password: str | None, out: Path) -> int:
    """Check a backup file as a restore would, and keep only its database, migrated to this version's schema, at
    `out` (0600). Returns the schema version the file was made with."""
    with tempfile.TemporaryDirectory(dir=s.data_dir, prefix=".merge-") as tmp:
        plain = backup._plain(upload, Path(tmp), password)
        work = Path(tmp) / "x"
        work.mkdir()
        backup.check_archive(plain, work)
        src = work / backup.DB_NAME
        ro = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
        try:
            version = backup._schema(ro)
        finally:
            ro.close()
        copy = Path(tmp) / "incoming.db"
        fd = os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with open(src, "rb") as f, os.fdopen(fd, "wb") as o:
            shutil.copyfileobj(f, o, 1024 * 1024)
        try:
            con = db.init(copy)                       # the migrations, on the private copy only
            with con:                                 # what's never brought in isn't kept either, even staged
                for table in DROPPED:
                    con.execute(f"DELETE FROM {table}")
                con.execute("DELETE FROM meta WHERE key != 'schema_version'")
            bad = odd_values(con)
            if bad:
                con.close()
                raise MergeError(f"this file has values a CheapHunter Forecast server never writes ({bad}): it was "
                                 "edited or is damaged, so nothing was merged. Merge an unchanged backup instead")
            con.execute("PRAGMA journal_mode = DELETE")
            con.execute("VACUUM")
            con.close()
        except (sqlite3.DatabaseError, RuntimeError, KeyError):
            raise MergeError("the backup's database couldn't be read") from None
        for side in ("-wal", "-shm"):
            Path(str(copy) + side).unlink(missing_ok=True)
        os.replace(copy, out)
    return version


# Values merged in as they are (merge copies rows, so the API's own checks never see them) must be ones a server
# writes: numbers where numbers go, labels of plain words. Anything else (text in a camera's facing, markup in a
# label) would reach the web app's pages, so a file holding it is turned down whole (odd_values).
_NUM = "typeof({c}) NOT IN ('integer', 'real')"
_RANGES = {
    "cameras": {"lat": (-90, 90), "lon": (-180, 180), "facing": (0, 360), "fov": (0, 360), "range_m": (0, 10000),
                "offset_hours": (-48, 48)},
    "properties": {"lat": (-90, 90), "lon": (-180, 180)},
    "photos": {"temp_f": (-200, 300), "ir": (0, 1), "persons": (0, 10000)},
    "detections": {"conf": (0, 1), "x": (-1, 2), "y": (-1, 2), "w": (0, 2), "h": (0, 2), "label_prob": (0, 1),
                   "alt_prob": (0, 1)},
}
_WORDS = {"detections": ("label", "alt_label", "label_source", "label_head")}   # [a-z0-9 _.-], at most 64


def odd_values(con) -> str | None:
    """The first value in a staged file that no server writes, in plain words ("camera 'creek': facing"), or None."""
    def cols(table):
        return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
    for table, ranges in _RANGES.items():
        have = cols(table)
        for c, (lo, hi) in ranges.items():
            if c not in have:
                continue
            r = con.execute(f"SELECT rowid FROM {table} WHERE {c} IS NOT NULL AND ({_NUM.format(c=c)} OR {c} < ? "
                            f"OR {c} > ?) LIMIT 1", (lo, hi)).fetchone()
            if r:
                return _where(con, table, r[0], c)
    if "clock" in cols("cameras"):
        r = con.execute("SELECT rowid FROM cameras WHERE clock IS NOT NULL AND clock NOT IN "
                        "('local', 'always_dst', 'always_std') LIMIT 1").fetchone()
        if r:
            return _where(con, "cameras", r[0], "clock")
    r = con.execute("SELECT rowid FROM detections WHERE cat NOT IN ('animal', 'person', 'vehicle') LIMIT 1").fetchone()
    if r:
        return _where(con, "detections", r[0], "cat")
    for table, words in _WORDS.items():
        have = cols(table)
        for c in words:
            if c not in have:
                continue
            r = con.execute(f"SELECT rowid FROM {table} WHERE {c} IS NOT NULL AND (typeof({c}) != 'text' "
                            f"OR length({c}) > 64 OR {c} GLOB '*[^a-z0-9 _.-]*') LIMIT 1").fetchone()
            if r:
                return _where(con, table, r[0], c)
    return None


def _where(con, table: str, rowid: int, col: str) -> str:
    if table == "cameras":
        cam = con.execute("SELECT camera FROM cameras WHERE rowid = ?", (rowid,)).fetchone()[0]
        return f"camera {str(cam)[:40]!r}: {col}"
    return f"{table.rstrip('s').replace('propertie', 'property')} {rowid}: {col}"


def _incoming(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


# --------------------------------------------------------------------------- matching
def _top(paths, n=PREFIX_CANDIDATES) -> list[str]:
    c = Counter(p.split("/", 1)[0] for p in paths if "/" in p)
    return [x for x, _ in c.most_common(n)]


def _sid(con) -> int:
    """Results brought in are for the photos on the default storage (its paths are the ones that match)."""
    from .storages import default_id
    return default_id(con) or 1


def _mapper(kind: str, prefix: str):
    if kind == "add":
        return lambda p: f"{prefix}/{p}"
    if kind == "strip":
        return lambda p: p[len(prefix) + 1:] if p.startswith(prefix + "/") else None
    return lambda p: p


def find_mapping(local: dict, incoming: dict) -> tuple[str, str]:
    """How the file's paths become this server's: ('', '') as they are, ('add', X) with X/ in front, or
    ('strip', X) without a leading X/. The one with the most matches (path and size) wins; ties keep the paths as
    they are."""
    best, best_n = ("", ""), -1
    cands = [("", "")] + [("add", x) for x in _top(local) if x not in set(_top(incoming))] \
        + [("strip", x) for x in _top(incoming) if x not in set(_top(local))]
    for kind, prefix in cands:
        f = _mapper(kind, prefix)
        n = 0
        for p, size in incoming.items():
            q = f(p)
            if q is not None and q in local and local[q]["size"] == size:
                n += 1
        if n > best_n:
            best, best_n = (kind, prefix), n
    return best if best_n > 0 else ("", "")


def plan(con, inc, add_unseen: bool = False) -> dict:
    """Which incoming photos get results here, and why the others don't. Reads only."""
    sid = _sid(con)
    local = {r["path"]: r for r in con.execute("SELECT photo_id, path, size, status, camera FROM photos "
                                               "WHERE source_id = ?", (sid,))}
    rows = {r["path"]: r for r in inc.execute("SELECT * FROM photos")}
    have = {p: r["size"] for p, r in rows.items() if r["status"] in RESULTS}
    kind, prefix = find_mapping(local, have)
    f = _mapper(kind, prefix)
    out = {"match": [], "unseen": []}
    counts = Counter()
    for p, r in rows.items():
        if r["status"] not in RESULTS:
            counts["not_processed"] += 1
            continue
        q = f(p)
        if q is None:
            counts["unseen"] += 1
            continue
        loc = local.get(q)
        if loc is None:
            counts["unseen"] += 1
            out["unseen"].append((r, q))
        elif loc["size"] != r["size"]:
            counts["different"] += 1
        elif loc["status"] in OPEN_LOCAL:
            counts["match"] += 1
            out["match"].append((r, q))
        else:
            counts["already"] += 1
    use = out["match"] + (out["unseen"] if add_unseen else [])
    # cameras: the local camera each photo lands on, and the file's camera it came from
    local_cams = {r["camera"]: r for r in con.execute("SELECT * FROM cameras")}
    inc_cams = {r["camera"]: r for r in inc.execute("SELECT * FROM cameras")}
    target = {}                                       # local camera id -> incoming camera id
    fmap = pipeline.folder_map(con, sid)
    for r, q in use:
        cam = local[q]["camera"] if q in local else pipeline.camera_for(q, fmap)
        target.setdefault(cam, r["camera"])
    add = [c for c in sorted(target) if c not in local_cams]
    fill = [c for c in sorted(target) if c in local_cams and local_cams[c]["lat"] is None
            and target[c] in inc_cams and inc_cams[target[c]]["lat"] is not None]
    local_props = {r["name"].strip().lower(): r["property_id"] for r in con.execute("SELECT * FROM properties")}
    inc_props = {r["property_id"]: r for r in inc.execute("SELECT * FROM properties")}
    new_props = []
    for c in add:
        ic = inc_cams.get(target[c])
        ip = inc_props.get(ic["property_id"]) if ic is not None else None
        if ip is not None and ip["property_id"] != 1 and ip["name"].strip().lower() not in local_props \
                and ip["name"] not in new_props:
            new_props.append(ip["name"])
    return {"use": use, "target": target, "inc_cams": inc_cams, "inc_props": inc_props, "add": add, "fill": fill,
            "summary": {"photos_in_file": len(rows), "match": counts["match"], "already": counts["already"],
                        "different": counts["different"], "unseen": counts["unseen"],
                        "not_processed": counts["not_processed"], "add_unseen": add_unseen,
                        "path_change": {"kind": kind, "folder": prefix} if kind else None,
                        "cameras_to_add": [{"id": c, "name": _cam_name(inc_cams.get(target[c]), c)} for c in add],
                        "properties_to_add": new_props,
                        "camera_locations_to_fill": fill}}


def _cam_name(ic, cam) -> str:
    return ic["name"] if ic is not None and ic["name"] else cam


def preview(s, staged: Path, add_unseen: bool = False) -> dict:
    con = db.connect(s.db_path)
    inc = _incoming(staged)
    try:
        return plan(con, inc, add_unseen)["summary"]
    finally:
        inc.close()
        con.close()


# --------------------------------------------------------------------------- merging
def _immediate(con):
    if con.in_transaction:
        con.commit()
    con.execute("BEGIN IMMEDIATE")


def _add_cameras(con, p: dict, s):
    """The file's cameras this server doesn't have (and their properties, when missing by name)."""
    local_props = {r["name"].strip().lower(): r["property_id"] for r in con.execute("SELECT * FROM properties")}
    added_cams, added_props = [], []
    now = db.now_local(s.zone)
    for cam in p["add"]:
        if con.execute("SELECT 1 FROM cameras WHERE camera = ?", (cam,)).fetchone():
            continue
        ic = p["inc_cams"].get(p["target"][cam])
        prop = 1
        if ic is not None:
            ip = p["inc_props"].get(ic["property_id"])
            if ip is not None and ip["property_id"] != 1:
                key = ip["name"].strip().lower()
                if key not in local_props:
                    local_props[key] = con.execute(
                        "INSERT INTO properties (name, note, lat, lon, created_at) VALUES (?, ?, ?, ?, ?)",
                        (ip["name"], ip["note"] or "", ip["lat"], ip["lon"], now)).lastrowid
                    con.execute("INSERT OR IGNORE INTO feeders (property_id) VALUES (?)", (local_props[key],))
                    added_props.append(ip["name"])
                prop = local_props[key]
        if ic is None:
            pipeline.ensure_camera(con, cam, s)
        else:
            # whether the owner named it there: from the file, or (older files) a name other than its folder's
            named = ic["name_set"] if "name_set" in ic.keys() else int(bool(ic["name"]) and ic["name"] != camera_name(cam))
            con.execute("INSERT INTO cameras (camera, property_id, lat, lon, name, note, clock, offset_hours, "
                        "created_at, name_set, facing, fov, range_m) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (cam, prop, ic["lat"], ic["lon"], ic["name"] or cam, ic["note"] or "", ic["clock"],
                         ic["offset_hours"] or 0, now, named, ic["facing"], ic["fov"], _range(ic)))
        added_cams.append(cam)
    for cam in p["fill"]:
        ic = p["inc_cams"][p["target"][cam]]
        con.execute("UPDATE cameras SET lat = ?, lon = ? WHERE camera = ? AND lat IS NULL", (ic["lat"], ic["lon"], cam))
        con.execute("UPDATE cameras SET facing = ? WHERE camera = ? AND facing IS NULL", (ic["facing"], cam))
        con.execute("UPDATE cameras SET fov = ? WHERE camera = ? AND fov IS NULL", (ic["fov"], cam))
        con.execute("UPDATE cameras SET range_m = ? WHERE camera = ? AND range_m IS NULL", (_range(ic), cam))
    return added_cams, added_props


def _range(ic):
    """How far the other server's camera sees (range_m; older files don't say). Its "same view" groups aren't
    brought over: their numbers are that server's, so the merged cameras are grouped from the map here."""
    return ic["range_m"] if "range_m" in ic.keys() else None


def _merge_photo(con, inc, r, q: str, s, stats: Counter) -> tuple | None:
    """One photo, inside the caller's transaction. Returns (camera, ts) of a merged 'done' photo, else None."""
    sid = _sid(con)
    loc = con.execute("SELECT photo_id, size, status, camera FROM photos WHERE source_id = ? AND path = ?",
                      (sid, q)).fetchone()
    if loc is not None and (loc["size"] != r["size"] or loc["status"] not in OPEN_LOCAL):
        stats["changed_meanwhile"] += 1                # the worker got to it first, or the file changed
        return None
    dets = inc.execute("SELECT * FROM detections WHERE photo_id = ? ORDER BY det_id", (r["photo_id"],)).fetchall()
    if r["status"] == "done" and pipeline.needs_models(dets, s):
        stats["needs_models"] += 1                     # boxes this server's settings want classified: process here
        return None
    if loc is None:
        cam = pipeline.camera_for(q, pipeline.folder_map(con, sid))
        pipeline.ensure_camera(con, cam, s)
        pid = con.execute("INSERT INTO photos (source_id, path, size, status, camera, queued_at) "
                          f"VALUES ({sid}, ?, ?, 'queued', ?, ?)",
                          (q, r["size"], cam, r["queued_at"] or db.now_local(s.zone))).lastrowid
    else:
        pid, cam = loc["photo_id"], loc["camera"]
        pipeline.remove_photo(con, pid, s)             # anything left from an earlier try
    processed = r["processed_at"] or db.now_local(s.zone)
    if r["status"] == "duplicate":
        con.execute("UPDATE photos SET status = 'duplicate', attempts = 0, error = NULL, cam_time = ?, "
                    "processed_at = ? WHERE photo_id = ?", (r["cam_time"], processed, pid))
        stats["duplicates"] += 1
        return None
    ts = r["ts"]
    if r["cam_time"]:                                  # this server's clock setting for the camera, as the worker would
        c = con.execute("SELECT clock, offset_hours FROM cameras WHERE camera = ?", (cam,)).fetchone()
        ts = astro.corrected_time(db.parse_ts(r["cam_time"]), c["clock"], c["offset_hours"],
                                  s.zone).strftime(ISO)
    rows = []
    for d in dets:
        did = con.execute(
            "INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source, alt_label, "
            "alt_prob, flag, label_head) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (pid, *(d[k] for k in pipeline.DET_COLS), d["flag"],
             # the other server's head: the same as this one's, or labels from another model (teach.py)
             d["label_head"] if "label_head" in d.keys() and d["label_head"] != db.PRE7 else None)).lastrowid
        e = inc.execute("SELECT vec FROM embeddings WHERE det_id = ?", (d["det_id"],)).fetchone()
        if e is not None:
            # another embedder's (the other server has BioCLIP, this one BioCLIP 2, or the other way): kept aside
            # for that model (switch.py), never mixed in
            theirs, ours = switch.model_of_len(len(e["vec"])), switch.stored(con)
            if ours is None or theirs == ours:
                con.execute("INSERT INTO embeddings (det_id, vec) VALUES (?, ?)", (did, e["vec"]))
                stats["embeddings"] += 1
            elif theirs is not None:
                con.execute("INSERT OR REPLACE INTO embeddings_stash (model, det_id, vec) VALUES (?, ?, ?)",
                            (theirs, did, e["vec"]))
        rows.append(d)
    stats["boxes"] += len(rows)
    con.execute("UPDATE photos SET status = 'done', attempts = 0, profile = ?, cam_time = ?, ts = ?, temp_f = ?, "
                "ir = ?, persons = ?, error = ?, processed_at = ? WHERE photo_id = ?",
                (r["profile"], r["cam_time"], ts, r["temp_f"], r["ir"], r["persons"] or 0, r["error"], processed,
                 pid))
    if ts:
        pipeline.add_sightings(con, pid, db.parse_ts(ts), cam, bool(r["ir"]),
                               pipeline.labeled_from_rows(rows, s), s)
    stats["photos"] += 1
    return cam, ts


def apply(s, staged: Path, add_unseen: bool = False, progress=None) -> dict:
    """Merge the staged file into this server's database. Returns the preview it worked from and what it did.
    progress(done, total) is called after each batch."""
    con = db.connect(s.db_path)
    inc = _incoming(staged)
    try:
        p = plan(con, inc, add_unseen)
        stats = Counter()
        _immediate(con)
        try:
            cams, props = _add_cameras(con, p, s)
            con.commit()
        except Exception:
            con.rollback()
            raise
        work = sorted(p["use"], key=lambda x: (x[0]["ts"] or "", x[1]))
        total, merged = len(work), []
        if progress:
            progress(0, total)
        for i in range(0, total, BATCH):
            _immediate(con)
            try:
                for r, q in work[i:i + BATCH]:
                    got = _merge_photo(con, inc, r, q, s, stats)
                    if got and got[1]:
                        merged.append(got)
                con.commit()
            except Exception:
                con.rollback()
                raise
            if progress:
                progress(min(i + BATCH, total), total)
        result = {**p["summary"], "merged": stats["photos"], "duplicates": stats["duplicates"],
                  "boxes": stats["boxes"], "embeddings": stats["embeddings"], "needs_models": stats["needs_models"],
                  "changed_meanwhile": stats["changed_meanwhile"], "cameras_added": cams, "properties_added": props,
                  "at": db.now_local(s.zone)}
        with con:
            db.set_meta(con, "counts_changed_at", db.now_local(s.zone))
            db.set_meta(con, "last_merge", json.dumps(result))
        log.info("merge: %d photos brought in (%d duplicates), %d boxes; %d already here, %d not found here",
                 result["merged"], result["duplicates"], result["boxes"], result["already"], result["unseen"])
        return result
    finally:
        inc.close()
        con.close()
        photocache.clear(s.data_dir)        # even after a partial merge: thumbnails are rebuilt on demand


# --------------------------------------------------------------------------- the web app's staged file
def staged_path(s, token: str) -> Path:
    return s.data_dir / f".merge-{token}.db"


def clear_staged(s) -> None:
    for p in s.data_dir.glob(STAGED_GLOB):
        if p.is_file():
            p.unlink(missing_ok=True)


def describe(summary: dict) -> str:
    """The preview in plain words (the CLI's; the web app words its own)."""
    lines = [f"{summary['match']} photos match and will get their results from the file."]
    if summary.get("path_change"):
        pc = summary["path_change"]
        lines.append(("This server's paths start with " if pc["kind"] == "add" else "The file's paths start with ")
                     + f"'{pc['folder']}/' and the other's don't: matched with that in mind.")
    for k, text in (("already", "are processed here already (skipped)"),
                    ("different", "have a different size here (a different file: skipped)"),
                    ("not_processed", "weren't processed in the file either (skipped)")):
        if summary[k]:
            lines.append(f"{summary[k]} {text}.")
    if summary["unseen"]:
        lines.append(f"{summary['unseen']} aren't on this server's list yet: "
                     + ("they'll be added as processed." if summary["add_unseen"] else
                        "skipped (--add-unseen adds them as processed)."))
    if summary["cameras_to_add"]:
        lines.append("Cameras to add: " + ", ".join(f"{c['name']} ({c['id']})" for c in summary["cameras_to_add"]))
    if summary["properties_to_add"]:
        lines.append("Properties to add: " + ", ".join(summary["properties_to_add"]))
    if summary["camera_locations_to_fill"]:
        lines.append("Camera locations to fill in (none set here yet): " + ", ".join(summary["camera_locations_to_fill"]))
    return "\n".join(lines)
