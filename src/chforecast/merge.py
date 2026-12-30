"""Bring in results from another server: the photo-processing results in a backup file, merged into this server
(Settings → Backup and restore → Bring in results from another server, or `chforecast merge-results FILE`). For
when the same photos were processed somewhere else already, so this server doesn't spend days doing it again.

The file is checked exactly as a restore checks it (backup.check_archive: size, members, integrity, schema), and
only its forecast.db is read. Nothing else in the file is used, and from the database only results are taken:
never its settings, admin token, share keys, setup state, storage sign-ins or SFTP keys, its Teach labels, or its
feeders and refills. This server keeps its own of all of those.

What's brought in, per photo: its status, time, temperature, infrared flag and people count, its detection boxes
with their species labels and repeat flags, and the boxes' embeddings. Sightings and visits aren't copied: they are
worked out again here from those boxes at this server's settings (recount.recount, once all of it is in), so they always fit this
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
an older version works.

All or nothing, without holding anyone up: the merge writes in short transactions (about HOLD seconds each), with a
pause for other saves in between, and each notes how to take it back (table merge_undo). Whatever stops it, a value
the up-front check (odd_values) didn't know to refuse, a full disk, a bug, a crash, is taken back from those notes, at
once or at the server's next look (recover), and the message says nothing was brought in. What others changed
meanwhile stays. The check still refuses known-bad files first, in plain words, but the promise doesn't rest on it.
While it runs, the photos turn up as processed bit by bit, but their animals are counted only once everything is in.
The worker never overwrites a photo that was merged while it was reading it (pipeline.process_one claims the photo
first). Running it twice changes nothing the second time: merged photos aren't queued any more.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from . import astro, backup, db, fcmodel, photocache, pipeline, rut, switch
from .model_download import _FileLock
from .sources import camera_name

log = logging.getLogger(__name__)
BATCH = 200               # photos per write transaction, at most
HOLD = 0.15               # seconds a transaction writes, about: other saves wait no longer than that
REST_EVERY, REST = 0.3, 0.12     # a pause for other processes' saves (they look again every 0.1 s at most)
OPEN_LOCAL = ("queued", "error")          # local photos that may still get results
RESULTS = ("done", "duplicate")           # incoming photos that have results to give
PREFIX_CANDIDATES = 20
STAGED_GLOB = ".merge-*.db"
# emptied in the staged copy: never brought in (a write warning must be accepted on this server itself)
DROPPED = ("share_keys", "devices", "settings", "user_labels", "corrections", "label_history", "static_looks", "static_objects", "imports", "card_cameras",
           "forecasts", "issued", "weather_hourly", "weather_forecast", "weather_issued", "refills", "feeders", "feeder_log", "write_acks", "uploaded_files", "tidy_files", "tidy_jobs", "merge_undo")
ISO = pipeline.ISO


class MergeError(backup.BackupError):
    pass


# --------------------------------------------------------------------------- its files in the data folder
@contextmanager
def workdir(s):
    """A private folder (.merge-XXXX) in the data folder, gone afterward. Locked while it's in use, so clear_leftovers
    can tell one a killed run left from one in use (the CLI's, while the server starts)."""
    with tempfile.TemporaryDirectory(dir=s.data_dir, prefix=".merge-") as tmp:
        lock = _DirLock(Path(tmp))
        lock.acquire()
        try:
            yield tmp
        finally:
            lock.release()


class _DirLock(_FileLock):
    def acquire(self) -> bool:
        import fcntl
        self.fd = os.open(self.path, os.O_RDONLY)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.release()
            return False
        return True


def clear_leftovers(s) -> None:
    """At the server's start: what a killed run left (its .merge-XXXX folder, an upload cut short, a checked file)."""
    clear_staged(s)
    for p in s.data_dir.glob(".merge-*"):
        try:
            if p.is_symlink():
                continue
            if p.is_dir():
                lock = _DirLock(p)
                if lock.acquire():               # nobody's using it
                    shutil.rmtree(p, ignore_errors=True)
                    lock.release()
            elif p.name.startswith(".merge-upload-"):
                p.unlink(missing_ok=True)
        except OSError as e:
            log.warning("couldn't clean up after an earlier merge: %s", type(e).__name__)


# --------------------------------------------------------------------------- reading the file
def open_file(s, upload: Path, password: str | None, out: Path) -> int:
    """Check a backup file as a restore would, and keep only its database, migrated to this version's schema, at
    `out` (0600). Returns the schema version the file was made with."""
    with workdir(s) as tmp:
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
                _settle_times(con)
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
# writes: numbers where numbers go, times it can read, text where text goes. A file holding anything else (text in a
# camera's facing, a photo time that isn't one, a photo path that leaves the photo folder) is turned down whole,
# before anything is merged (odd_values), so a merge never stops halfway on it.
#
# Species labels may be any text at all, of any length: a server takes them from the species list in its models
# folder as they are (models.read_head sets no limit), so whatever that list can hold a backup can hold. Photo paths
# and camera ids are file and folder names as the photo source lists them, and a real name can hold a tab or a line
# break, or (on an object store) an empty folder name ("cams//IMG.JPG"); only a path that leaves the photo folder
# (absolute, or with a ".." step) is one no source lists. Names and notes are the owner's own words. What keeps such
# text harmless is that every page escapes it where it is shown, not this check. Only what no server stores is
# refused here: text that isn't text, and for the fields a server writes itself, control characters and absurd
# lengths.
_NUM = "typeof({c}) NOT IN ('integer', 'real')"
_RANGES = {
    "cameras": {"lat": (-90, 90), "lon": (-180, 180), "facing": (0, 360), "fov": (0, 360), "range_m": (0, 10000),
                "offset_hours": (-48, 48), "name_set": (0, 1)},
    "properties": {"lat": (-90, 90), "lon": (-180, 180)},
    "photos": {"size": (0, 2 ** 62), "temp_f": (-200, 300), "ir": (0, 1), "persons": (0, 10000)},
    "detections": {"conf": (0, 1), "x": (-1, 2), "y": (-1, 2), "w": (0, 2), "h": (0, 2), "label_prob": (0, 1),
                   "alt_prob": (0, 1)},
}
# never empty in a server's own database (the merge needs them as they are)
_NEEDED = {"cameras": ("camera",), "properties": ("name",), "photos": ("path", "size", "status"),
           "detections": ("photo_id", "cat", "conf", "x", "y", "w", "h")}
# a box with a species has its score and where the species came from, always (pipeline.process_one writes the three
# together, and counting a sighting needs all three: pipeline.sighting_values, sightings.id_source)
_WITH_LABEL = ("label_prob", "label_source")
# text: column -> (the most characters or None for any length, the control characters it may hold). Far above what
# a server writes.
_NO_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_LINES = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")       # tab, new line and return allowed
_FILE_NAME = re.compile(r"\x00")                # a file or folder name: anything a file system takes
_ANY = None
_TEXT = {
    "cameras": {"camera": (4096, _FILE_NAME), "name": (300, _LINES), "note": (20000, _LINES)},
    "properties": {"name": (300, _LINES), "note": (20000, _LINES)},
    "photos": {"path": (4096, _FILE_NAME), "status": (40, _NO_CONTROL), "camera": (4096, _FILE_NAME),
               "profile": (200, _NO_CONTROL), "error": (20000, _LINES), "queued_at": (40, _NO_CONTROL),
               "processed_at": (40, _NO_CONTROL)},
    "detections": {"label": (None, _ANY), "alt_label": (None, _ANY), "label_source": (100, _NO_CONTROL),
                   "label_head": (100, _NO_CONTROL), "flag": (100, _NO_CONTROL)},
}
# photos: NULL (not read; '' is made NULL in the staged copy, so an empty time is never stored: the recount can't
# read one), else 'YYYY-MM-DDTHH:MM:SS' in the years a server keeps (db.cam_time_ok). The corrected
# time (ts) gets room for the camera's clock setting (offset_hours up to 48, an hour of DST).
_TIMES = {"ts": timedelta(days=4), "cam_time": timedelta(0)}
_PLAIN_ID = re.compile(r"[A-Za-z0-9 _.-]{1,40}")


_A_TIME = "'" + "-".join(("[0-9]" * 4, "[0-9]" * 2, "[0-9]" * 2)) + "T" + ":".join(("[0-9]" * 2,) * 3) + "'"
_KEPT = {"ts": db.TS_YEARS, "cam_time": f"cam_time >= '{db.CAM_TIME_MIN.isoformat()}' AND cam_time < "
                                     f"'{db.CAM_TIME_MAX.isoformat()}'"}


def _settle_times(con) -> None:
    """The staged copy's photo times, as this server keeps them. '' for "no time" becomes NULL. A photo stamped
    with a year no server keeps now (db.cam_time_ok: year 1066 or 9999 from a broken EXIF field, which a server
    before that rule did process) counts as not processed in the file: it is left for this server to read itself,
    which ends as it would have without the file ("no time in EXIF or file name"). So a real backup holding one is
    never called damaged, and such a time never gets in. What isn't a time at all is refused (odd_values)."""
    for c in _TIMES:
        if c in {r[1] for r in con.execute("PRAGMA table_info(photos)")}:
            con.execute(f"UPDATE photos SET {c} = NULL WHERE {c} = ''")
            con.execute(f"UPDATE photos SET status = 'error', ts = NULL, cam_time = NULL, error = 'its time is in a "
                        f"year no camera has' WHERE typeof({c}) = 'text' AND {c} GLOB {_A_TIME} AND NOT ({_KEPT[c]})")


def _odd_text(v, most: int | None, banned) -> bool:
    return not isinstance(v, str) or (most is not None and len(v) > most) or bool(banned and banned.search(v))


def _leaves_folder(p: str) -> bool:
    """A photo path that isn't inside the photo folder: absolute, or with a ".." step. No source lists one (each
    lists what is under its folder), and none reads one (LocalSource.read, RcloneSource.read)."""
    return p.startswith("/") or ".." in p.split("/")


def _odd_time(v, slack: timedelta = timedelta(0)) -> bool:
    """Not a time as every version has stored it ('YYYY-MM-DDTHH:MM:SS', what db.parse_ts reads; '' is not one), or
    one outside the years a server keeps (db.cam_time_ok: the photo reader's own rule)."""
    try:
        t = db.parse_ts(v)
    except (ValueError, TypeError):
        return True
    return t.isoformat() != v or not db.cam_time_ok(t, slack)


def odd_values(con) -> str | None:
    """The first value in a staged file that no server writes, in plain words ("camera 'creek': facing", never the
    value itself), or None."""
    def cols(table):
        return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
    have = {t: cols(t) for t in ("cameras", "properties", "photos", "detections", "embeddings")}
    for table, needed in _NEEDED.items():
        for c in needed:
            r = con.execute(f"SELECT rowid FROM {table} WHERE {c} IS NULL LIMIT 1").fetchone()
            if r:
                return _where(con, table, r[0], c)
    r = con.execute("SELECT rowid FROM photos WHERE path = '' LIMIT 1").fetchone()
    if r:
        return _where(con, "photos", r[0], "path", "path (it is empty)")
    for c in _WITH_LABEL:
        r = con.execute(f"SELECT rowid FROM detections WHERE label IS NOT NULL AND {c} IS NULL LIMIT 1").fetchone()
        if r:
            return _where(con, "detections", r[0], c)
    for table, ranges in _RANGES.items():
        for c, (lo, hi) in ranges.items():
            if c not in have[table]:
                continue
            r = con.execute(f"SELECT rowid FROM {table} WHERE {c} IS NOT NULL AND ({_NUM.format(c=c)} OR {c} < ? "
                            f"OR {c} > ?) LIMIT 1", (lo, hi)).fetchone()
            if r:
                return _where(con, table, r[0], c)
    if "clock" in have["cameras"]:
        r = con.execute("SELECT rowid FROM cameras WHERE clock IS NOT NULL AND clock NOT IN "
                        "('local', 'always_dst', 'always_std') LIMIT 1").fetchone()
        if r:
            return _where(con, "cameras", r[0], "clock")
    r = con.execute("SELECT rowid FROM detections WHERE cat NOT IN ('animal', 'person', 'vehicle') LIMIT 1").fetchone()
    if r:
        return _where(con, "detections", r[0], "cat")
    r = con.execute("SELECT rowid FROM embeddings WHERE typeof(vec) != 'blob' LIMIT 1").fetchone()
    if r:
        return "a box's stored features"
    for table, texts in _TEXT.items():
        for c, (most, banned) in texts.items():
            if c not in have[table]:
                continue
            r = con.execute(f"SELECT rowid FROM {table} WHERE {c} IS NOT NULL AND typeof({c}) != 'text' "
                            "LIMIT 1").fetchone()
            if r:
                return _where(con, table, r[0], c)
            if _first_odd(con, table, c, lambda v: _odd_text(v, most, banned)):
                return _where(con, table, None, c)
    if _first_odd(con, "photos", "path", _leaves_folder):
        return _where(con, "photos", None, "path", "path (it must stay inside the photo folder)")
    for c, slack in _TIMES.items():
        if c not in have["photos"]:
            continue
        r = con.execute(f"SELECT rowid FROM photos WHERE {c} IS NOT NULL AND typeof({c}) != 'text' LIMIT 1").fetchone()
        if r:
            return _where(con, "photos", r[0], c)
        if _first_odd(con, "photos", c, lambda v: _odd_time(v, slack)):
            return _where(con, "photos", None, c)
    return None


def _first_odd(con, table: str, c: str, odd) -> bool:
    """Whether any text in the column is odd. Text that isn't readable text at all (broken UTF-8) is odd too."""
    try:
        return any(odd(v) for (v,) in con.execute(f"SELECT DISTINCT {c} FROM {table} WHERE {c} IS NOT NULL"))
    except sqlite3.OperationalError:
        return True


_FIELDS = {"ts": "time", "cam_time": "camera time", "label": "animal label", "alt_label": "second animal label",
           "vec": "stored features", "camera": "folder name", "label_prob": "label_prob (the animal label's score)",
           "label_source": "label_source (where the animal label came from)"}
_THINGS = {"cameras": "camera", "properties": "property", "photos": "photo", "detections": "box"}


def _where(con, table: str, rowid: int | None, col: str, field: str | None = None) -> str:
    """Where the odd value is, in words. Nothing from the file is repeated, except a camera's id when it is plain
    letters and digits."""
    field = field or _FIELDS.get(col, col)
    if table == "cameras" and rowid is not None:
        cam = con.execute("SELECT camera FROM cameras WHERE rowid = ?", (rowid,)).fetchone()[0]
        if isinstance(cam, str) and _PLAIN_ID.fullmatch(cam):
            return f"camera {cam!r}: {field}"
    return f"a {_THINGS[table]}'s {field}"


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
                    peak = fcmodel.md_text(ip["rut_peak"] if "rut_peak" in ip.keys() else "")
                    # a date the owner set there stays theirs; a typical one is looked up again here (rut.apply)
                    manual = peak and (ip["rut_source"] if "rut_source" in ip.keys() else "manual") == "manual"
                    local_props[key] = con.execute(
                        "INSERT INTO properties (name, note, lat, lon, created_at, rut_peak, rut_source) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (ip["name"], ip["note"] or "", ip["lat"], ip["lon"], now, peak if manual else "",
                         "manual" if manual else "")).lastrowid
                    rut.apply(con, local_props[key])
                    con.execute("INSERT OR IGNORE INTO feeders (property_id) VALUES (?)", (local_props[key],))
                    added_props.append(ip["name"])
                    _note(con, "property", _row(con, "properties", "property_id", local_props[key]))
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
        _note(con, "camera", _row(con, "cameras", "camera", cam))
    for cam in p["fill"]:
        ic = p["inc_cams"][p["target"][cam]]
        was = _row(con, "cameras", "camera", cam)
        if was is None or was["lat"] is not None:
            continue                                   # removed, or placed, since the plan was made
        con.execute("UPDATE cameras SET lat = ?, lon = ? WHERE camera = ? AND lat IS NULL", (ic["lat"], ic["lon"], cam))
        con.execute("UPDATE cameras SET facing = ? WHERE camera = ? AND facing IS NULL", (ic["facing"], cam))
        con.execute("UPDATE cameras SET fov = ? WHERE camera = ? AND fov IS NULL", (ic["fov"], cam))
        con.execute("UPDATE cameras SET range_m = ? WHERE camera = ? AND range_m IS NULL", (_range(ic), cam))
        now_ = _row(con, "cameras", "camera", cam)
        _note(con, "fill", {"camera": cam, "was": {k: was[k] for k in FILLED}, "set": {k: now_[k] for k in FILLED}})
    return added_cams, added_props


def _range(ic):
    """How far the other server's camera sees (range_m; older files don't say). Its "same view" groups aren't
    brought over: their numbers are that server's, so the merged cameras are grouped from the map here."""
    return ic["range_m"] if "range_m" in ic.keys() else None


def _merge_photo(con, inc, r, q: str, s, stats: Counter) -> tuple | None:
    """One photo, inside the caller's transaction, with how to take it back (_note). Its sightings aren't written here:
    they're counted once everything is in (apply). Returns (camera, ts) of a merged 'done' photo, else None."""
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
    if r["status"] == "duplicate" and loc is not None and con.execute(
            "SELECT 1 FROM sightings WHERE photo_id = ?1 UNION SELECT 1 FROM user_labels WHERE photo_id = ?1",
            (loc["photo_id"],)).fetchone():
        stats["needs_models"] += 1                     # it counts from before, or the owner labeled it: the worker settles it
        return None
    same = None
    if loc is not None and con.execute("SELECT 1 FROM user_labels WHERE photo_id = ?", (loc["photo_id"],)).fetchone():
        h = inc.execute("SELECT sha256 FROM photo_hashes WHERE photo_id = ? AND size = ?", (r["photo_id"], r["size"])).fetchone()
        same = pipeline.same_file(con, loc["photo_id"], h[0] if h else None)
        if same is False:
            stats["needs_models"] += 1                 # the results are of another file than the one the owner labeled
            return None
    processed = r["processed_at"] or db.now_local(s.zone)
    if loc is None:
        cam = pipeline.camera_for(q, pipeline.folder_map(con, sid))
        new_cam = _row(con, "cameras", "camera", cam) is None
        pipeline.ensure_camera(con, cam, s)
        if new_cam:
            _note(con, "camera", _row(con, "cameras", "camera", cam))
        pid = con.execute("INSERT INTO photos (source_id, path, size, status, camera, queued_at) "
                          f"VALUES ({sid}, ?, ?, 'queued', ?, ?)",
                          (q, r["size"], cam, r["queued_at"] or db.now_local(s.zone))).lastrowid
    else:
        pid, cam = loc["photo_id"], loc["camera"]
    _note_photo(con, pid, loc is None, processed)
    con.execute("DELETE FROM detections WHERE photo_id = ?", (pid,))   # anything left from an earlier try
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
        rows.append({**{k: d[k] for k in pipeline.DET_COLS}, "det_id": did})
    stats["boxes"] += len(rows)
    if loc is not None:                                # the owner's word stays, whatever the file says
        pipeline.relink_labels(con, pid, rows, same_file=same, job=JOB)
    con.execute("UPDATE photos SET status = 'done', attempts = 0, profile = ?, cam_time = ?, ts = ?, temp_f = ?, "
                "ir = ?, persons = ?, error = ?, processed_at = ? WHERE photo_id = ?",
                (r["profile"], r["cam_time"], ts, r["temp_f"], r["ir"], r["persons"] or 0, r["error"], processed,
                 pid))
    stats["photos"] += 1
    return cam, ts


# --------------------------------------------------------------------------- taking it back
# The merge writes in many short transactions, so other saves get their turn, and each notes in the same transaction
# how to take it back (table merge_undo). Its last one empties that table: from then on the results are in for good.
# Until then anything that stops the merge, a crash or a power cut too, is taken back from those notes, last first:
# by apply() itself, or by the server (recover: at its start, and whenever its worker looks).
FILLED = ("lat", "lon", "facing", "fov", "range_m")
SET = ("status", "attempts", "error", "profile", "cam_time", "ts", "temp_f", "ir", "persons", "processed_at")
DETS = ("det_id", "photo_id", "cat", "conf", "x", "y", "w", "h", "label", "label_prob", "label_source", "label_head",
        "label_model", "alt_label", "alt_prob", "flag")
SEEN = ("ts", "camera", "label", "count", "confidence", "score", "id_source", "light", "moon")
LOCK = ".merge.lock"
JOB = "merge"               # label_history: the owner's label put on a box that was brought in


class NotTakenBack(MergeError):
    """The merge stopped and couldn't be taken back right then: the server goes on with that by itself (recover)."""

    def __init__(self):
        super().__init__("it stopped, and what was written so far isn't all taken back yet. The server does that by "
                         "itself, in the background: wait a few minutes, then check the file again")


def _lock(s) -> _FileLock | None:
    """The one merge (or taking back) that may run on this data folder, whichever process it's in; None: another is."""
    lock = _FileLock(s.data_dir / LOCK)
    return lock if lock.acquire() else None


def _row(con, table: str, key: str, v) -> dict | None:
    r = con.execute(f"SELECT * FROM {table} WHERE {key} = ?", (v,)).fetchone()
    return dict(r) if r else None


def _note(con, kind: str, data: dict) -> None:
    con.execute("INSERT INTO merge_undo (kind, data) VALUES (?, ?)", (kind, json.dumps(data)))


def _seen(con, pid) -> list:
    return [list(r) for r in con.execute(f"SELECT {', '.join(SEEN)} FROM sightings WHERE photo_id = ? "
                                         "ORDER BY sighting_id", (pid,))]


def _note_photo(con, pid, added: bool, processed: str) -> None:
    d = {"id": pid, "added": added, "set": processed}
    if not added:
        d["was"] = dict(con.execute(f"SELECT {', '.join(SET)} FROM photos WHERE photo_id = ?", (pid,)).fetchone())
        dets = [list(r) for r in con.execute(f"SELECT {', '.join(DETS)} FROM detections WHERE photo_id = ?", (pid,))]
        if dets:                                       # a photo queued again keeps its old boxes until new ones come
            mine = "det_id IN (SELECT det_id FROM detections WHERE photo_id = ?)"
            d["dets"] = dets
            d["vecs"] = [[r[0], r[1].hex()] for r in con.execute(f"SELECT det_id, vec FROM embeddings WHERE {mine}", (pid,))]
            d["stash"] = [[r[0], r[1], r[2].hex()] for r in con.execute(
                f"SELECT model, det_id, vec FROM embeddings_stash WHERE {mine}", (pid,))]
            d["labels"] = [list(r) for r in con.execute(f"SELECT label_id, det_id FROM user_labels WHERE {mine}", (pid,))]
        d["seen"] = _seen(con, pid)
        if con.execute("SELECT 1 FROM user_labels WHERE photo_id = ?", (pid,)).fetchone():
            d["own"] = [list(r) for r in con.execute(
                "SELECT label_id, x, y, w, h FROM user_labels WHERE photo_id = ?", (pid,))]
            d["listed"] = pid in db.fixes_to_check(con)
            d["hist"] = con.execute("SELECT coalesce(max(hist_id), 0) FROM label_history").fetchone()[0]
    _note(con, "photo", d)


def _undo_photo(con, d: dict, s) -> None:
    pid = d["id"]
    r = con.execute("SELECT status, processed_at FROM photos WHERE photo_id = ?", (pid,)).fetchone()
    if r is None or r["processed_at"] != d["set"]:
        return                                         # removed, or the worker read it itself since: its results stay
    seen = d.get("seen") or []
    if _seen(con, pid) != seen:                        # counted meanwhile (a recount around a new photo)
        spots = pipeline.sighting_spots(con, "photo_id = ?", (pid,))
        vids = {x[0] for x in con.execute("SELECT DISTINCT visit_id FROM sightings WHERE photo_id = ? AND visit_id IS "
                                          "NOT NULL", (pid,))}
        con.execute("DELETE FROM sightings WHERE photo_id = ?", (pid,))
        pipeline.regroup(con, vids, s)
        pipeline.settle_around(con, s, spots)
        con.executemany(f"INSERT INTO sightings (photo_id, {', '.join(SEEN)}) VALUES (?{', ?' * len(SEEN)})",
                        [(pid, *x) for x in seen])
        pipeline.rebuild_visits(con, (), {pipeline.places.property_of_camera(con, x[1]) for x in seen}, s)
    con.execute("DELETE FROM detections WHERE photo_id = ?", (pid,))
    if "hist" in d:
        con.execute("DELETE FROM label_history WHERE hist_id > ? AND job = ? AND photo_id = ?", (d["hist"], JOB, pid))
        con.executemany("UPDATE user_labels SET photo_id = ?, x = ?, y = ?, w = ?, h = ? WHERE label_id = ? AND "
                        "(photo_id IS NULL OR x IS NULL)", [(pid, *x[1:], x[0]) for x in d["own"]])
        if not d["listed"] and pid in (ids := db.fixes_to_check(con)):
            db.set_fixes_to_check(con, [x for x in ids if x != pid])
    if d["added"] and con.execute("SELECT 1 FROM user_labels WHERE photo_id = ?", (pid,)).fetchone():
        # the owner labeled it meanwhile: the photo stays, without results, for that label to come back on once its
        # file turns up (pipeline.queue_entries) or the results are brought in again
        con.execute("UPDATE photos SET status = 'error', attempts = 0, error = ?, profile = NULL, cam_time = NULL, "
                    "ts = NULL, temp_f = NULL, ir = NULL, persons = 0, processed_at = NULL WHERE photo_id = ?",
                    (pipeline.NOT_HERE, pid))
        return
    if d["added"]:
        con.execute("UPDATE visits SET best_photo_id = NULL WHERE best_photo_id = ?", (pid,))
        con.execute("DELETE FROM photos WHERE photo_id = ?", (pid,))
        return
    ids = {}
    for x in d.get("dets") or []:                      # the same ids, unless another photo's box took one meanwhile
        free = con.execute("SELECT 1 FROM detections WHERE det_id = ?", (x[0],)).fetchone() is None
        ids[x[0]] = con.execute(f"INSERT INTO detections ({', '.join(DETS)}) VALUES ({', '.join('?' * len(DETS))})",
                                (x[0] if free else None, *x[1:])).lastrowid
    con.executemany("INSERT INTO embeddings (det_id, vec) VALUES (?, ?)",
                    [(ids[i], bytes.fromhex(v)) for i, v in d.get("vecs") or []])
    con.executemany("INSERT INTO embeddings_stash (model, det_id, vec) VALUES (?, ?, ?)",
                    [(m, ids[i], bytes.fromhex(v)) for m, i, v in d.get("stash") or []])
    con.executemany("UPDATE user_labels SET det_id = ? WHERE label_id = ? AND det_id IS NULL",
                    [(ids[i], label) for label, i in d.get("labels") or []])
    # queued again meanwhile: it stays queued
    keep = r["status"] not in RESULTS
    was = {k: v for k, v in d["was"].items() if k in SET and not (keep and k in ("status", "attempts", "error"))}
    con.execute(f"UPDATE photos SET {', '.join(k + ' = ?' for k in was)} WHERE photo_id = ?", (*was.values(), pid))


def _shared_with(con, col: str, v) -> bool:
    """Whether a share key names this camera or property (its id must not be freed for another one)."""
    return any(v in (json.loads(x or "[]") or []) for (x,) in con.execute(f"SELECT {col} FROM share_keys"))


def _undo_step(con, kind: str, d: dict, s) -> None:
    if kind == "photo":
        _undo_photo(con, d, s)
    elif kind == "fill":                               # only where nobody changed it since
        for k in FILLED:
            con.execute(f"UPDATE cameras SET {k} = ? WHERE camera = ? AND {k} IS ?", (d["was"][k], d["camera"], d["set"][k]))
    elif kind == "camera":                             # kept if it's in use or was changed since
        cam = d["camera"]
        used = any(con.execute(f"SELECT 1 FROM {t} WHERE camera = ? LIMIT 1", (cam,)).fetchone()
                   for t in ("photos", "sightings", "refills", "folder_cameras", "card_cameras"))
        if not used and _row(con, "cameras", "camera", cam) == d and not _shared_with(con, "cameras", cam):
            con.execute("DELETE FROM cameras WHERE camera = ?", (cam,))
    elif kind == "property":
        pid = d["property_id"]
        used = any(con.execute(f"SELECT 1 FROM {t} WHERE property_id = ? LIMIT 1", (pid,)).fetchone()
                   for t in ("cameras", "refills", "visits")) \
            or con.execute("SELECT 1 FROM feeders WHERE property_id = ? AND (enabled OR times != '[]')", (pid,)).fetchone()
        if not used and _row(con, "properties", "property_id", pid) == d and not _shared_with(con, "properties", pid):
            for t in ("feeders", "feeder_log", "issued"):      # its number can be given to another property later
                con.execute(f"DELETE FROM {t} WHERE property_id = ?", (pid,))
            con.execute("DELETE FROM properties WHERE property_id = ?", (pid,))
    elif kind == "start":
        # photos the worker took for copies of ones brought in: looked at again
        con.execute("UPDATE photos SET status = 'queued', attempts = 0 WHERE status = 'duplicate' AND processed_at >= ?",
                    (d["at"],))


class _Turns:
    """The merge's write transactions, each short, with room for everyone else's saves in between."""

    def __init__(self, con):
        self.con, self.rested = con, time.monotonic()

    def begin(self):
        if time.monotonic() - self.rested >= REST_EVERY:
            time.sleep(REST)
            self.rested = time.monotonic()
        self.con.execute(db.BATCH_BEGIN)               # lets this process's waiting saves go first
        self.until = time.monotonic() + HOLD

    @property
    def over(self) -> bool:
        return time.monotonic() >= self.until


def _take_back(con, s) -> int:
    """Undo what the notes say, last first. Each step and its note go in one transaction, so this too can be stopped
    anywhere and go on later. Returns how many steps there were."""
    if con.in_transaction:
        con.rollback()
    turns, n = _Turns(con), 0
    while True:
        turns.begin()
        try:
            while True:
                r = con.execute("SELECT seq, kind, data FROM merge_undo ORDER BY seq DESC LIMIT 1").fetchone()
                if r is None:
                    break
                _undo_step(con, r["kind"], json.loads(r["data"]), s)
                con.execute("DELETE FROM merge_undo WHERE seq = ?", (r["seq"],))
                n += 1
                if turns.over:
                    break
            con.commit()
        except BaseException:
            con.rollback()
            raise
        if r is None:
            return n


def unfinished(con) -> bool:
    return con.execute("SELECT 1 FROM merge_undo LIMIT 1").fetchone() is not None


def recover(s, con) -> bool:
    """Take back a merge that was cut short (the server or the terminal was killed). Nothing to do, or a merge is
    running right now: False."""
    if not unfinished(con):
        return False
    lock = _lock(s)
    if lock is None:
        return False
    try:
        n = _take_back(con, s)
    finally:
        lock.release()
    if n:
        log.warning("bringing in results was cut short: taken back, nothing was brought in (%d steps)", n)
        photocache.clear(s.data_dir)
    return bool(n)


# --------------------------------------------------------------------------- all of it
NOTHING_MERGED = ("nothing was brought in: this server's data is exactly as it was. Check the file again and bring it "
                  "in once more; if it stops again, the server's log says where")


def apply(s, staged: Path, add_unseen: bool = False, progress=None) -> dict:
    """Merge the staged file into this server's database, all or nothing, while everything else goes on: short
    transactions of at most BATCH photos or about HOLD seconds, each with how to take it back. Anything that stops it
    (MergeError for what the caller should hear in plain words, any other exception as it is) takes the whole of it
    back. Meanwhile the photos turn up as processed bit by bit; their animals aren't counted before all of it is in:
    then the next whole recount does (the caller asks for it; count_rules is cleared, so a server that's stopped
    before that recounts at its next start). Returns the preview it worked from and what it did. progress(done, total)
    is called after every transaction."""
    lock = _lock(s)
    if lock is None:
        raise MergeError("results are being brought in already: wait for that to finish")
    con = inc = None
    try:
        con = db.connect(s.db_path)
        inc = _incoming(staged)
        _take_back(con, s)                            # one that was cut short before
        stats, turns = Counter(), _Turns(con)
        try:
            p = plan(con, inc, add_unseen)            # each photo and camera is looked at again when it's written
            turns.begin()
            _note(con, "start", {"at": db.now_local(s.zone)})
            cams, props = _add_cameras(con, p, s)
            con.commit()
            work = sorted(p["use"], key=lambda x: (x[0]["ts"] or "", x[1]))
            total, i = len(work), 0
            if progress:
                progress(0, total)
            while i < total:
                turns.begin()
                for r, q in work[i:i + BATCH]:
                    _merge_photo(con, inc, r, q, s, stats)
                    i += 1
                    if turns.over:
                        break
                con.commit()
                if progress:
                    progress(i, total)
            result = {**p["summary"], "merged": stats["photos"], "duplicates": stats["duplicates"],
                      "boxes": stats["boxes"], "embeddings": stats["embeddings"],
                      "needs_models": stats["needs_models"], "changed_meanwhile": stats["changed_meanwhile"],
                      "cameras_added": cams, "properties_added": props, "at": db.now_local(s.zone)}
            turns.begin()
            db.set_meta(con, "counts_changed_at", db.now_local(s.zone))
            db.set_meta(con, "last_merge", json.dumps(result))
            if stats["photos"]:
                con.execute("DELETE FROM meta WHERE key = 'count_rules'")
            con.execute("DELETE FROM merge_undo")     # in for good
            con.commit()
        except BaseException:
            try:
                _take_back(con, s)
            except Exception:
                log.exception("the merge couldn't be taken back yet: the server goes on with it")
                raise NotTakenBack() from None
            raise
        log.info("merge: %d photos brought in (%d duplicates), %d boxes; %d already here, %d not found here",
                 result["merged"], result["duplicates"], result["boxes"], result["already"], result["unseen"])
        photocache.clear(s.data_dir)                  # thumbnails of the photos that changed are rebuilt on demand
        return result
    finally:
        for c in (inc, con):
            if c is not None:
                c.close()
        lock.release()


# --------------------------------------------------------------------------- the web app's staged file
def staged_path(s, token: str) -> Path:
    return s.data_dir / f".merge-{token}.db"


def clear_staged(s) -> None:
    """The checked file waiting to be brought in, if any."""
    for p in s.data_dir.glob(STAGED_GLOB):
        if p.is_file():
            p.unlink(missing_ok=True)


def shown(text) -> str:
    """Text from a file as one line of a terminal shows it: a line break, a tab or an escape code in a camera's name
    is written out ("creek\\nnorth"), never acted on. For display only: what is stored stays as it is."""
    return "".join(ch if ch.isprintable() else ch.encode("unicode_escape").decode() for ch in str(text))


def describe(summary: dict) -> str:
    """The preview in plain words (the CLI's; the web app words its own). Each name on one line (shown)."""
    lines = [f"{summary['match']} photos match and will get their results from the file."]
    if summary.get("path_change"):
        pc = summary["path_change"]
        lines.append(("This server's paths start with " if pc["kind"] == "add" else "The file's paths start with ")
                     + f"'{shown(pc['folder'])}/' and the other's don't: matched with that in mind.")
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
        lines.append("Cameras to add: " + ", ".join(f"{shown(c['name'])} ({shown(c['id'])})"
                                                   for c in summary["cameras_to_add"]))
    if summary["properties_to_add"]:
        lines.append("Properties to add: " + ", ".join(map(shown, summary["properties_to_add"])))
    if summary["camera_locations_to_fill"]:
        lines.append("Camera locations to fill in (none set here yet): " + ", ".join(map(shown, summary["camera_locations_to_fill"])))
    return "\n".join(lines)
