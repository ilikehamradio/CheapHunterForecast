"""SQLite store. WAL mode: the API reads while the worker writes, and every read sees the last commit.

Times are local wall-clock time in the configured time zone, as 'YYYY-MM-DDTHH:MM:SS' text, so they sort
and compare as strings.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta

from . import clock
from pathlib import Path

SCHEMA_VERSION = 23

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS properties (   -- hunting locations; each camera belongs to one
    property_id  INTEGER PRIMARY KEY,        -- 1 always exists: new cameras land there
    name         TEXT NOT NULL,
    note         TEXT NOT NULL DEFAULT '',
    lat          REAL,                       -- NULL: use the server's LAT/LON
    lon          REAL,
    created_at   TEXT NOT NULL,
    rut_peak     TEXT NOT NULL DEFAULT '',   -- "MM-DD" peak of the rut here; '': the server's "Peak of the rut"
    rut_source   TEXT NOT NULL DEFAULT '',   -- preset (rut.py's table, from the location) | manual (set by the owner) | ''
    rut_preset   TEXT NOT NULL DEFAULT '',   -- the table's typical date for its location ("Reset to typical"); '': none
    rut_region   TEXT NOT NULL DEFAULT ''    -- the table's region it was for (a state or province code); '': none
);
CREATE TABLE IF NOT EXISTS cameras (
    camera       TEXT PRIMARY KEY,           -- id: the photo's top folder in the source, or 'main' (or as folder_cameras says)
    property_id  INTEGER NOT NULL DEFAULT 1 REFERENCES properties(property_id),
    lat          REAL,                       -- where the camera is, if known (photo GPS or set by hand)
    lon          REAL,
    name         TEXT NOT NULL,
    note         TEXT NOT NULL DEFAULT '',
    clock        TEXT NOT NULL DEFAULT 'local',  -- local | always_dst | always_std
    offset_hours REAL NOT NULL DEFAULT 0,    -- extra manual correction
    created_at   TEXT NOT NULL,
    name_set     INTEGER NOT NULL DEFAULT 0, -- 1: the owner named it; 0: named after its folder, and follows a rename
    facing       INTEGER,                    -- the way it faces: whole degrees clockwise from true north (0-359)
    fov          INTEGER,                    -- how wide it sees: field of view in whole degrees (1-360); both NULL: unknown
    range_m      INTEGER,                    -- how far it sees, in meters (views.py); NULL: views.DEFAULT_RANGE_M
    view_group   INTEGER,                    -- "same view" set by hand (views.py): NULL from the map; 0 on its own
    is_default   INTEGER NOT NULL DEFAULT 0  -- 1: the owner's camera for new uploads; at most one (init: cameras_default)
);
CREATE TABLE IF NOT EXISTS photos (
    photo_id     INTEGER PRIMARY KEY,
    source_id    INTEGER NOT NULL DEFAULT 1, -- the storage it's in (sources); 1: the one from before schema 11
    path         TEXT NOT NULL,              -- relative to that storage's folder
    size         INTEGER NOT NULL,
    status       TEXT NOT NULL,              -- queued | done | duplicate | error
    attempts     INTEGER NOT NULL DEFAULT 0,
    error        TEXT,
    camera       TEXT REFERENCES cameras(camera),
    profile      TEXT,                       -- camera profile used to read time and temperature
    cam_time     TEXT,                       -- as the camera stamped it
    ts           TEXT,                       -- corrected local time
    temp_f       INTEGER,                    -- camera sensor (OCR), if the profile has one
    ir           INTEGER,                    -- 1 = infrared (night) frame
    persons      INTEGER NOT NULL DEFAULT 0,
    queued_at    TEXT NOT NULL,
    processed_at TEXT,
    ts_utc       TEXT,                       -- the exact moment of ts, in UTC (moments.py); NULL: not worked out yet
    UNIQUE (source_id, path)                 -- a photo is its storage, path and size (a changed size: processed again)
);
CREATE INDEX IF NOT EXISTS photos_status ON photos(status, source_id, path);
CREATE INDEX IF NOT EXISTS photos_ts ON photos(ts);
CREATE INDEX IF NOT EXISTS photos_camera ON photos(camera, status, ts);  -- per-camera counts and last photo (status)
CREATE INDEX IF NOT EXISTS photos_cam_time ON photos(camera, cam_time);   -- the same card read twice (process_one)
CREATE INDEX IF NOT EXISTS photos_gallery ON photos(ts, photo_id, camera) WHERE status = 'done';   -- the Gallery (gallery.py)
CREATE INDEX IF NOT EXISTS photos_processed ON photos(status, processed_at);   -- the season page's "anything new?" (web.py)
CREATE TABLE IF NOT EXISTS detections (
    det_id       INTEGER PRIMARY KEY,
    photo_id     INTEGER NOT NULL REFERENCES photos(photo_id) ON DELETE CASCADE,
    cat          TEXT NOT NULL,              -- animal | person | vehicle
    conf         REAL NOT NULL,
    x REAL NOT NULL, y REAL NOT NULL, w REAL NOT NULL, h REAL NOT NULL,   -- normalized, top-left origin
    label        TEXT,                       -- species label for animal boxes (the classifier's top class)
    label_prob   REAL,
    label_source TEXT,
    label_head   TEXT,                       -- fingerprint of the species head that made the label (teach.py)
    label_model  TEXT,                       -- which model made it, in words: "starter", "custom+trained", ... (+lookalikes)
    alt_label    TEXT,                       -- the classifier's runner-up class (models.counted_label)
    alt_prob     REAL,
    flag         TEXT                        -- not counted: 'repeat', a static false trigger (repeats.py), or 'object',
                                             -- a thing the owner said is no animal (statics.py)
);
CREATE INDEX IF NOT EXISTS detections_photo ON detections(photo_id);
CREATE TABLE IF NOT EXISTS visits (          -- photos of any animal no more than the visit gap apart
    visit_id      INTEGER PRIMARY KEY,
    property_id   INTEGER NOT NULL DEFAULT 1,  -- photos at different properties are never one visit
    start_ts      TEXT NOT NULL,
    end_ts        TEXT NOT NULL,
    photos        INTEGER NOT NULL,
    animals_max   TEXT NOT NULL,             -- JSON {label: max seen at once}
    bucks         INTEGER NOT NULL,
    does          INTEGER NOT NULL,
    best_photo_id INTEGER REFERENCES photos(photo_id),
    cameras       TEXT NOT NULL              -- comma-separated camera ids
);
CREATE INDEX IF NOT EXISTS visits_start ON visits(property_id, start_ts);
CREATE INDEX IF NOT EXISTS visits_end ON visits(end_ts);
CREATE INDEX IF NOT EXISTS visits_best ON visits(best_photo_id);   -- a photo removed: the visits it was best of
-- the longest visit on a property (pipeline.assign_visit looks only that far back); VISIT_SPAN is this expression
CREATE INDEX IF NOT EXISTS visits_span ON visits(property_id, julianday(end_ts) - julianday(start_ts));
CREATE TABLE IF NOT EXISTS sightings (       -- one row per photo x species
    sighting_id INTEGER PRIMARY KEY,
    photo_id    INTEGER NOT NULL REFERENCES photos(photo_id) ON DELETE CASCADE,
    visit_id    INTEGER REFERENCES visits(visit_id),
    ts          TEXT NOT NULL,
    camera      TEXT NOT NULL,
    label       TEXT NOT NULL,
    count       INTEGER NOT NULL,
    confidence  REAL NOT NULL,
    score       REAL NOT NULL,               -- label prob x box conf of the best box, picks the best photo
    id_source   TEXT NOT NULL,
    light       TEXT NOT NULL,
    moon        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sightings_ts ON sightings(ts);
CREATE INDEX IF NOT EXISTS sightings_visit ON sightings(visit_id);
CREATE INDEX IF NOT EXISTS sightings_photo ON sightings(photo_id);   -- counting photos again reads and rewrites theirs
CREATE INDEX IF NOT EXISTS sightings_label_ts ON sightings(label, ts);
CREATE TABLE IF NOT EXISTS weather_hourly (  -- Open-Meteo, recorded
    point     TEXT NOT NULL,                 -- 'lat,lon' rounded to 0.1 degree (weather.point)
    ts        TEXT NOT NULL,                 -- local hour 'YYYY-MM-DDTHH:00'
    temp_f    REAL, humidity REAL, precip_in REAL, pressure_hpa REAL, cloud_pct REAL, wind_mph REAL,
    final     INTEGER NOT NULL DEFAULT 0,    -- 1 = from the archive, won't change
    PRIMARY KEY (point, ts)
);
CREATE TABLE IF NOT EXISTS weather_forecast (
    point     TEXT NOT NULL,
    ts        TEXT NOT NULL,
    temp_f    REAL, precip_in REAL, pressure_hpa REAL, cloud_pct REAL, wind_mph REAL,
    fetched_at TEXT NOT NULL,
    wind_dir  REAL,                          -- degrees it blows from (0: north)
    PRIMARY KEY (point, ts)
);
CREATE TABLE IF NOT EXISTS refills (       -- the owner's own trips to the cameras ("I was at a camera")
    refill_id   INTEGER PRIMARY KEY,
    property_id INTEGER NOT NULL DEFAULT 1,
    ts          TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    camera      TEXT,                        -- which camera; NULL: not said (older entries: the whole property)
    kind        TEXT NOT NULL DEFAULT ''     -- card, refill, check, other, or a camera event (events.KINDS); '': not said
);
CREATE TABLE IF NOT EXISTS feeders (         -- automatic feeder schedule, one per property
    property_id INTEGER PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0,
    since   TEXT,
    times   TEXT NOT NULL DEFAULT '[]',      -- JSON ["06:30", "17:00"]
    seconds INTEGER
);
CREATE TABLE IF NOT EXISTS feeder_log (      -- the feeder's settings each time they changed (events.py)
    log_id      INTEGER PRIMARY KEY,
    property_id INTEGER NOT NULL,
    changed_at  TEXT NOT NULL,
    enabled     INTEGER NOT NULL,
    since       TEXT,
    times       TEXT NOT NULL,
    seconds     INTEGER
);
CREATE TABLE IF NOT EXISTS issued (          -- each day's forecast as it was given the day before, to check it later (issued.py)
    property_id INTEGER NOT NULL,
    animal      TEXT NOT NULL,
    date        TEXT NOT NULL,
    made_at     TEXT NOT NULL,
    model       TEXT NOT NULL,
    day_pct     INTEGER,
    hours       TEXT NOT NULL,               -- JSON [[hour, chance], ...]
    PRIMARY KEY (property_id, animal, date)
);
CREATE TABLE IF NOT EXISTS weather_issued (  -- the weather forecast as it was on each day, to check past weeks with it (weather.py)
    point   TEXT NOT NULL,
    made_on TEXT NOT NULL,
    hours   TEXT NOT NULL,                   -- JSON [[hour, temp_f, precip_in, pressure_hpa, cloud_pct, wind_mph], ...]
    PRIMARY KEY (point, made_on)
);
CREATE TABLE IF NOT EXISTS forecasts (    -- cache of built forecasts, one row per camera selection
    forecast_id INTEGER PRIMARY KEY,
    selection   TEXT NOT NULL DEFAULT '',    -- sorted camera ids, comma-separated; '' = every camera
    built_at    TEXT NOT NULL,
    data_as_of  TEXT,
    payload     TEXT NOT NULL                -- JSON served by /api/v1/forecast
);
CREATE TABLE IF NOT EXISTS devices (         -- more devices the owner signed in with a pairing code (devices.py)
    device_id    INTEGER PRIMARY KEY,
    label        TEXT NOT NULL,              -- "CheapHunter app on Android", "Browser on iPad"
    token_hash   TEXT NOT NULL UNIQUE,       -- SHA-256 of its device key; the key itself is never stored
    created_at   TEXT NOT NULL,
    last_used_at TEXT
);
CREATE TABLE IF NOT EXISTS share_keys (      -- read-only keys the admin hands out (access.py)
    key_id       INTEGER PRIMARY KEY,
    label        TEXT NOT NULL,
    token_hash   TEXT NOT NULL UNIQUE,       -- SHA-256 of the key; the key itself is never stored
    hint         TEXT NOT NULL,              -- its last 4 characters, to tell keys apart
    scopes       TEXT NOT NULL,              -- JSON ["forecast", ...]
    properties   TEXT,                       -- JSON [property_id, ...]: all their cameras, now and later
    cameras      TEXT,                       -- JSON ["camera id", ...]; both NULL = every camera
    created_at   TEXT NOT NULL,
    last_used_at TEXT,
    revoked_at   TEXT,                       -- set: it no longer works (kept to restore or delete)
    photos_ack_version INTEGER,              -- the photos warning the owner accepted (access.PHOTOS_DISCLAIMER)
    photos_ack_at      TEXT,                 -- and when; both NULL: no photos, whatever scopes says
    tier         TEXT NOT NULL DEFAULT 'standard', -- standard or privileged (access.TIERS)
    relation     TEXT NOT NULL DEFAULT ''    -- who they are, the owner's own words; shown to the admin only
);
CREATE TABLE IF NOT EXISTS embeddings (      -- the embedding of each classified animal box (training.py), all from the
                                             -- embedder in use (meta 'embedder'; switch.py)
    det_id  INTEGER PRIMARY KEY REFERENCES detections(det_id) ON DELETE CASCADE,
    vec     BLOB NOT NULL                    -- float16, L2-normalized (BioCLIP 512 values: 1 KB a box; BioCLIP 2 768)
);
CREATE TABLE IF NOT EXISTS embeddings_stash ( -- another embedder's embeddings kept while it isn't the one in use (switch.py)
    model   TEXT NOT NULL,                   -- models.EMBEDDERS id (bioclip or bioclip2)
    det_id  INTEGER NOT NULL REFERENCES detections(det_id) ON DELETE CASCADE,
    vec     BLOB NOT NULL,
    PRIMARY KEY (model, det_id)
);
CREATE TABLE IF NOT EXISTS label_vec_stash (  -- the same for the copies in user_labels.vec
    model    TEXT NOT NULL,
    label_id INTEGER NOT NULL REFERENCES user_labels(label_id) ON DELETE CASCADE,
    vec      BLOB NOT NULL,
    PRIMARY KEY (model, label_id)
);
CREATE TABLE IF NOT EXISTS user_labels (     -- what the owner said a box is: the Teach page, and "Wrong animal?" (corrections.py)
    label_id    INTEGER PRIMARY KEY,
    det_id      INTEGER UNIQUE REFERENCES detections(det_id) ON DELETE SET NULL,
    photo_id    INTEGER REFERENCES photos(photo_id) ON DELETE SET NULL,
    label       TEXT NOT NULL,               -- what it trains as: a class (buck, doe, raccoon, none, ...), 'notdeer', or
                                             -- one training skips (skip, person, vehicle, extra)
    vec         BLOB NOT NULL,               -- a copy of the embedding ('' when the box had none yet): it outlives a reprocessed photo
    labeled_at  TEXT NOT NULL,
    counted     TEXT,                        -- what the box counts as, whatever the model says: a class, 'none', 'person',
                                             -- 'vehicle' or 'extra' (not a separate animal); NULL: the model's label counts
    correction_id INTEGER,                   -- the "Wrong animal?" it came from (corrections); NULL: the Teach page
    x REAL, y REAL, w REAL, h REAL,          -- the box, to find it again after the photo is processed again
    model_label TEXT,                        -- what the model said when the owner labeled it
    model_prob  REAL
);
CREATE INDEX IF NOT EXISTS user_labels_photo ON user_labels(photo_id);
CREATE INDEX IF NOT EXISTS embeddings_stash_det ON embeddings_stash(det_id);   -- a box removed: its stashed copies
CREATE INDEX IF NOT EXISTS label_vec_stash_label ON label_vec_stash(label_id);
CREATE TABLE IF NOT EXISTS corrections (     -- each "Wrong animal?" the owner made, for the list and Undo (corrections.py)
    correction_id INTEGER PRIMARY KEY,
    made_at     TEXT NOT NULL,
    made_by     TEXT NOT NULL,               -- 'web' or 'app' (the admin's own sign-in; share keys can't correct)
    label       TEXT NOT NULL,               -- what the owner picked
    count       INTEGER,                     -- how many at once, if the owner said
    target      TEXT NOT NULL,               -- JSON: the photo, visit or day card it was made on
    photos      TEXT NOT NULL,               -- JSON [photo id, ...] it changed
    prev        TEXT NOT NULL,               -- JSON: the labels it replaced on those boxes, put back by Undo
    undone_at   TEXT
);
CREATE TABLE IF NOT EXISTS label_history (   -- every change of a box's label, by the owner or a model run (corrections.py)
    hist_id     INTEGER PRIMARY KEY,
    det_id      INTEGER NOT NULL,
    photo_id    INTEGER,
    job         TEXT NOT NULL,               -- what changed it: 'correction:<id>', 'undo:<id>', 'teach', 'reclassify',
                                             -- 'recheck:<id>', 'backfill', 'reprocess'
    old_label   TEXT, old_prob REAL, old_source TEXT, old_alt TEXT, old_alt_prob REAL, old_head TEXT, old_model TEXT,
    new_label   TEXT, new_prob REAL, new_source TEXT, new_model TEXT,
    changed_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS label_history_det ON label_history(det_id);
CREATE INDEX IF NOT EXISTS label_history_job ON label_history(job);
CREATE TABLE IF NOT EXISTS static_objects (  -- things in a camera's view that aren't animals: a stump, a salt block (statics.py)
    object_id   INTEGER PRIMARY KEY,
    camera      TEXT NOT NULL,
    made_at     TEXT NOT NULL,
    ended_at    TEXT,                        -- set: the camera was moved or turned; later photos aren't compared with it
    ended_photo INTEGER,                     -- the last photo it's compared with, once it has ended
    removed_at  TEXT                         -- set: the owner removed it (kept, so the marks don't bring it back)
);
CREATE TABLE IF NOT EXISTS static_looks (    -- the photos of an object: the boxes the owner marked or cleared
    look_id     INTEGER PRIMARY KEY,
    object_id   INTEGER NOT NULL REFERENCES static_objects(object_id) ON DELETE CASCADE,
    label_id    INTEGER,                     -- the owner's "Not an animal" (user_labels); NULL: cleared from the offer
    batch       INTEGER,                     -- the boxes cleared together, for Undo
    photo_id    INTEGER REFERENCES photos(photo_id) ON DELETE SET NULL,
    after_photo INTEGER NOT NULL,            -- photos added after this one are compared with it by themselves
    ir          INTEGER NOT NULL DEFAULT 0,  -- by night (infrared) or by day: only compared with the same
    ts          TEXT,
    x REAL, y REAL, w REAL, h REAL,
    vec         BLOB NOT NULL                -- what it looks like (the box's embedding; '' when it had none)
);
CREATE INDEX IF NOT EXISTS static_looks_object ON static_looks(object_id);
CREATE INDEX IF NOT EXISTS static_looks_photo ON static_looks(photo_id);
CREATE TABLE IF NOT EXISTS job_history (
    id INTEGER PRIMARY KEY,
    label TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    seconds INTEGER NOT NULL,
    state TEXT NOT NULL,
    done INTEGER,
    total INTEGER
);
CREATE TABLE IF NOT EXISTS imports (         -- SD-card, SFTP and upload imports (imports.py, uploads.py)
    import_id      TEXT PRIMARY KEY,
    source         TEXT NOT NULL,            -- sd | sftp | upload
    state          TEXT NOT NULL,            -- detected | copying | verifying | done | failed | cancelled
    card_label     TEXT,
    card_key       TEXT,                     -- the card's file system type and serial number, never shown
    camera         TEXT,
    files_total    INTEGER,
    files_done     INTEGER NOT NULL DEFAULT 0,
    files_skipped  INTEGER NOT NULL DEFAULT 0,
    files_failed   INTEGER NOT NULL DEFAULT 0,   -- uploads: not a photo, too big, or not saved
    bytes_total    INTEGER,
    bytes_done     INTEGER NOT NULL DEFAULT 0,
    started_at     TEXT NOT NULL,            -- ISO 8601 UTC
    finished_at    TEXT,
    error          TEXT,                     -- plain words, no paths
    safe_to_remove INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS imports_finished ON imports(finished_at);
CREATE INDEX IF NOT EXISTS imports_started ON imports(started_at);
CREATE TABLE IF NOT EXISTS card_cameras (    -- which camera an SD card belongs to, asked once (sdcard.py)
    card_key    TEXT PRIMARY KEY,
    camera      TEXT NOT NULL,
    label       TEXT,
    assigned_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS write_acks (      -- the owner accepted uploads.WRITE_WARNING for this storage
    target      TEXT PRIMARY KEY,            -- "library", or "rclone:<connection>:<folder>"
    version     INTEGER NOT NULL,
    accepted_at TEXT NOT NULL                -- ISO 8601 UTC
);
CREATE TABLE IF NOT EXISTS uploaded_files (  -- photos uploaded to a storage, so the same photo isn't saved twice
    target      TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    path        TEXT NOT NULL,               -- relative to the storage
    size        INTEGER NOT NULL,
    uploaded_at TEXT NOT NULL,
    source_id   INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (target, sha256)
);
CREATE TABLE IF NOT EXISTS folder_cameras (  -- a top folder of a storage: read or not, and its camera (photosync.py, folders.py)
    source_id INTEGER NOT NULL DEFAULT 1,
    folder  TEXT NOT NULL,                   -- sources.camera_of of its photos' paths ('/': the top, loose/dated/card)
    camera  TEXT,                            -- the camera its photos belong to; NULL: the camera named like the folder
    read    INTEGER NOT NULL DEFAULT 1,      -- 0: the owner unchecked it, its photos aren't read
    PRIMARY KEY (source_id, folder)
);
CREATE TABLE IF NOT EXISTS sources (         -- every storage the server reads photos from, all at once (storages.py)
    source_id  INTEGER PRIMARY KEY,
    spec       TEXT NOT NULL,                -- local:/photos, local:<library>, rclone:<connection>:<folder>
    enabled    INTEGER NOT NULL DEFAULT 1,   -- 0: "Stop reading" (kept, nothing listed or read)
    is_default INTEGER NOT NULL DEFAULT 0,   -- where imports and uploads go (exactly one, storages.settle)
    added_at   TEXT NOT NULL,
    removed_at TEXT                          -- set: removed by the owner; its photos may stay (rows are never deleted)
);
CREATE UNIQUE INDEX IF NOT EXISTS sources_spec ON sources(spec) WHERE spec != '';
CREATE TABLE IF NOT EXISTS photo_hashes (    -- what a processed photo's file held, to know it after a move and rename (photosync.settle_moves)
    photo_id INTEGER PRIMARY KEY REFERENCES photos(photo_id) ON DELETE CASCADE,
    size     INTEGER NOT NULL,               -- the file's size when it was hashed (a changed file: the hash is old)
    sha256   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS photo_hashes_sha ON photo_hashes(sha256);
CREATE TABLE IF NOT EXISTS hash_backfill (   -- older photos the fingerprint job couldn't read yet (hashfill.py)
    photo_id INTEGER PRIMARY KEY REFERENCES photos(photo_id) ON DELETE CASCADE,
    size     INTEGER NOT NULL,               -- the photo's size when it was tried (another size: tried afresh)
    tries    INTEGER NOT NULL,               -- MAX_TRIES of them, its storage answering: left out
    tried_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tidy_jobs (      -- loose photos at the top of a storage moved into a folder (tidy.py)
    job_id      INTEGER PRIMARY KEY,
    source_id   INTEGER NOT NULL,
    folder      TEXT NOT NULL,               -- the new top folder they go into
    camera      TEXT NOT NULL,               -- its camera
    target      TEXT NOT NULL,               -- the storage's write_acks key (uploads.Target.key)
    state       TEXT NOT NULL,               -- running | stopped | done | failed
    error       TEXT,
    created_at  TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS tidy_files (     -- one photo of a tidy job: copied, checked, then the original deleted
    job_id INTEGER NOT NULL REFERENCES tidy_jobs(job_id) ON DELETE CASCADE,
    src    TEXT NOT NULL,                    -- where it was (relative to the storage)
    dest   TEXT,                             -- where it goes: set before the copy starts, never an existing file
    size   INTEGER NOT NULL,
    sha256 TEXT,                             -- of the original, read before the copy
    state  TEXT NOT NULL DEFAULT 'todo',     -- todo | copying | done | skipped | failed
    error  TEXT,
    PRIMARY KEY (job_id, src)
);
CREATE TABLE IF NOT EXISTS merge_undo (      -- while results are brought in: how to take each step back (merge.py)
    seq  INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,                      -- start, camera, property, fill, photo
    data TEXT NOT NULL                       -- JSON
);
CREATE TABLE IF NOT EXISTS settings (        -- server settings changed in the web app; override .env (settings_store.py)
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL                      -- JSON
);
"""

PHOTOS_11 = SCHEMA[SCHEMA.index("CREATE TABLE IF NOT EXISTS photos ("):SCHEMA.index("CREATE INDEX IF NOT EXISTS photos_status")]
FOLDERS_11 = SCHEMA[SCHEMA.index("CREATE TABLE IF NOT EXISTS folder_cameras ("):SCHEMA.index("CREATE TABLE IF NOT EXISTS sources (")]


def parse_ts(ts: str) -> datetime:
    """A stored time ('YYYY-MM-DDTHH:MM:SS', see the top) as a naive datetime: what datetime.strptime(ts, ISO) gives,
    without its locale lookup and lock (about 10x faster, which counts in loops over every photo). Anything else
    goes to strptime, so it parses, or fails, exactly as before."""
    if (len(ts) == 19 and ts[4] == ts[7] == "-" and ts[10] == "T" and ts[13] == ts[16] == ":" and ts.isascii()
            and (ts[:4] + ts[5:7] + ts[8:10] + ts[11:13] + ts[14:16] + ts[17:]).isdigit()
            and ts[11:13] != "24"):          # fromisoformat reads T24:00 as the next midnight; strptime refuses it
        return datetime.fromisoformat(ts)
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S")


# The camera times a server keeps (photos.cam_time): 1970 through 2199. A camera that was never set stamps 2000 or
# 1970, and a clock set wrong lands within a few years of now; anything outside is a broken EXIF field, not a time.
# Years under 1000 don't even survive being stored (strftime drops their leading zeros, and parse_ts then can't read
# them), and years near 9999 overflow as soon as a week is added. One rule for the reader of a photo
# (extract.read_photo) and for results brought in from another server (merge.odd_values), so they can't disagree.
CAM_TIME_MIN, CAM_TIME_MAX = datetime(1970, 1, 1), datetime(2200, 1, 1)


def cam_time_ok(t: datetime, slack: timedelta = timedelta(0)) -> bool:
    """Whether t is a camera time a server keeps. slack: room for a corrected time (photos.ts: the camera's clock
    setting moves it by hours)."""
    return CAM_TIME_MIN - slack <= t < CAM_TIME_MAX + slack


# A stored photo time that can be used (photos.ts, sightings.ts): 'YYYY-MM-DDTHH:MM:SS' exactly, a day the calendar
# has, in the years above with TS_SLACK of room for a clock correction. One rule in two forms that answer the same for
# any value: TS_OK in SQL (the recount, the repeat filter, the forecast) and usable_ts in Python.
TS_SLACK = timedelta(days=4)
# (+ts: these two never pick the index range. Beside "ts BETWEEN ? AND ?" SQLite took them for it and read the camera's
# whole history for every photo of a visit.)
TS_YEARS = f"+ts >= '{(CAM_TIME_MIN - TS_SLACK).isoformat()}' AND +ts < '{(CAM_TIME_MAX + TS_SLACK).isoformat()}'"
# ('+0 seconds': SQLite works the date out anew. Without it, 3.40 (the Docker image's) hands Feb 30 back as it is, and 3.45
# hour 24.)
TS_OK = f"({TS_YEARS} AND strftime('%Y-%m-%dT%H:%M:%S', ts, '+0 seconds') IS ts)"


def usable_ts(ts) -> bool:
    """Whether a stored photo time can be used (TS_OK, the same rule in SQL). For readers of data that may be older
    than the checks that keep such values out: they leave such a photo out instead of failing on it."""
    try:
        t = parse_ts(ts)
        return t.isoformat() == ts and cam_time_ok(t, TS_SLACK)
    except (ValueError, TypeError):
        return False


def now_local(zone) -> str:
    return clock.now(zone).replace(tzinfo=None).isoformat(timespec="seconds")


def visit_time(ts) -> datetime | None:
    """A stored visit time (refills.ts) as a plain local time, or None when it isn't one: "", words, Feb 30, a
    number, a year the calendar can't hold. A time with an offset loses the offset (the wall time is kept)."""
    if not isinstance(ts, str):
        return None
    try:
        return datetime.fromisoformat(ts).replace(tzinfo=None)
    except (ValueError, OverflowError):
        return None


FUTURE_SLACK_DAYS = 1      # a photo dated more than this after now has a wrong camera clock (set to 2099, say)


def future_cutoff(zone=None) -> str:
    """Photo times after this are in the future: a camera clock set wrong. They're kept and listed (status, the
    forecast's notes) but not counted as the newest data, so one 2099 photo can't make every later photo look
    late or the forecast think the cameras stopped. With no zone, a day more covers any time zone."""
    now = clock.now(zone).replace(tzinfo=None) if zone else clock.now()
    return (now + timedelta(days=FUTURE_SLACK_DAYS + (0 if zone else 1))).isoformat(timespec="seconds")


def future_photos(con, zone) -> list[dict]:
    """Cameras with photos dated in the future, for a plain note naming the camera and the fix."""
    return [dict(r) for r in con.execute(
        "SELECT p.camera, coalesce(c.name, p.camera) AS name, count(*) AS photos, max(p.ts) AS newest "
        "FROM photos p LEFT JOIN cameras c ON c.camera = p.camera WHERE p.status = 'done' AND p.ts > ? "
        "GROUP BY p.camera ORDER BY p.camera", (future_cutoff(zone),))]


ODD_SEEN_META = "odd_times_seen"      # how many the owner has been told about (closed the notice)


def odd_photos(con) -> dict | None:
    """Processed photos whose stored time can't be used (TS_OK): a year no camera has, from before this server left
    such photos out. {"photos", "cameras": [names], "example": a path, "note"}, or None when there are none."""
    rows = con.execute(
        "SELECT coalesce(c.name, p.camera, '') AS name, count(*) AS photos, min(p.path) AS path FROM "
        f"(SELECT camera, path, ts FROM photos WHERE status = 'done' AND ts IS NOT NULL AND NOT {TS_OK}) p "
        "LEFT JOIN cameras c ON c.camera = p.camera GROUP BY p.camera ORDER BY p.camera").fetchall()
    if not rows:
        return None
    n, names = sum(r["photos"] for r in rows), [r["name"] for r in rows if r["name"]]
    where = " from " + ", ".join(names[:3]) + (" and others" if len(names) > 3 else "") if names else ""
    one = n == 1
    return {"photos": n, "cameras": names, "example": rows[0]["path"], "note": (
        f"{n:,} photo{'' if one else 's'}{where} {'has' if one else 'have'} a date no camera has (before 1970, or 2200 "
        f"and later), so {'it is' if one else 'they are'} left out of the season and the forecast. Nothing was "
        f"deleted: look in your photo folder, {'at' if one else 'for example at'} {rows[0]['path']}, and check the "
        "date on that camera.")}


def odd_notice(con) -> dict | None:
    """odd_photos until the owner closes the notice; again only if there are more of them later."""
    odd = odd_photos(con)
    try:
        seen = int(get_meta(con, ODD_SEEN_META) or 0)
    except ValueError:
        seen = 0
    return odd if odd and odd["photos"] > seen else None


FIXES_META = "fixes_to_check"        # JSON [photo id, ...]: photos the owner fixed whose file may be another one now
FIXES_MOST = 500


def fixes_to_check(con) -> list[int]:
    try:
        v = json.loads(get_meta(con, FIXES_META) or "[]")
    except ValueError:
        return []
    return [x for x in v if isinstance(x, int)] if isinstance(v, list) else []


def set_fixes_to_check(con, ids: list[int]) -> None:
    if ids:
        set_meta(con, FIXES_META, json.dumps(ids[-FIXES_MOST:]))
    else:
        con.execute("DELETE FROM meta WHERE key = ?", (FIXES_META,))


def fixes_notice(con) -> dict | None:
    """The photos on that list for the owner to look at, until closed: {"photos", "list": [{photo_id, path}], "note"}."""
    ids = fixes_to_check(con)
    rows = [dict(r) for r in con.execute(
        f"SELECT photo_id, path FROM photos WHERE photo_id IN ({','.join('?' * len(ids))}) ORDER BY path", ids)] if ids else []
    if not rows:
        return None
    one = len(rows) == 1
    return {"photos": len(rows), "list": rows, "note": (
        f"{len(rows):,} photo{'' if one else 's'} you fixed with Wrong animal? {'was' if one else 'were'} read again, and "
        f"the file{'' if one else 's'} may have changed since. Look at {'it' if one else 'them'}, and fix the animal "
        "again where it's wrong.")}


def future_note(rows: list[dict]) -> str | None:
    if not rows:
        return None
    n = sum(r["photos"] for r in rows)
    names = ", ".join(r["name"] for r in rows[:3]) + (" and others" if len(rows) > 3 else "")
    newest = max(r["newest"] for r in rows)[:10]
    return (f"{n} photo{'s' if n != 1 else ''} from {names} {'are' if n != 1 else 'is'} dated in the future "
            f"(as late as {newest}): that camera's clock is wrong. They're left out of the forecast and Patterns. Set the date "
            "and time on the camera; to move the photos it already took, open the camera in Settings > "
            "Cameras & properties and use Photo times wrong?")


# --------------------------------------------------------------------------- one writer at a time
# SQLite lets one connection write at a time; the others wait, looking again at most every 100 ms. A job that writes
# batch after batch (a recount, a relabel, a merge) frees the lock only for an instant between batches, so a write that
# waits could miss every one of those instants and give up ("database is locked") although no batch takes long. So:
# - every connection counts the writes waiting for the lock (Connection, _Gate), and a batch job (BEGIN IMMEDIATE)
#   lets them go first; now and then it also rests long enough for another process (the CLI) to get its turn;
# - a web request waits REQUEST_WAIT for the lock, then answers "busy, try again" (is_busy, api.py); everything else
#   (the background jobs, and what has to be finished once a request's first change is saved: patient()) waits
#   BACKGROUND_WAIT, so a long job never costs a photo its results.
REQUEST_WAIT = 15        # seconds; less than the 20 s after which the CheapHunter app stops waiting for an answer
BACKGROUND_WAIT = 900
DEFAULT_WAIT = 120       # a connection of its own (the CLI, a merge)
GIVE_WAY_MAX = 10.0      # a batch job lets waiting writes go first for at most this long
REST_EVERY, REST = 2.0, 0.12    # a batch job's rest for other processes: longer than SQLite's 100 ms between looks
IN_REQUEST: ContextVar[bool] = ContextVar("chf_in_request", default=False)     # set for each web request (api.py)
BATCH_BEGIN = "BEGIN IMMEDIATE"
FIRST_BEGIN = "BEGIN IMMEDIATE TRANSACTION"    # the same to SQLite; not a batch job's: it doesn't let others go first
_WRITES = ("INSERT", "UPDATE", "DELETE", "REPLACE", "BEGIN")


class _Gate:
    def __init__(self):
        self.waiting: set[object] = set()      # one mark per write; adding and dropping one needs no lock of its own
        self.rested = 0.0


_gates: dict[str, _Gate] = {}
_gates_lock = threading.Lock()


class Connection(sqlite3.Connection):
    """A connection that counts its writes while they wait for the lock, so batch jobs let them go first."""
    gate: _Gate | None = None
    wait: float | None = None          # its busy timeout, in seconds (wait_for)

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.columns: dict[str, list[str]] = {}        # at_once

    def _run(self, call, sql, args):
        if self.gate is None or self.in_transaction or not sql.lstrip()[:7].upper().startswith(_WRITES):
            return call(sql, *args)
        if sql == BATCH_BEGIN:
            self._give_way()
        me = object()
        self.gate.waiting.add(me)
        try:
            return call(sql, *args)
        finally:
            self.gate.waiting.discard(me)

    def execute(self, sql, *args):
        return self._run(super().execute, sql, args)

    def executemany(self, sql, *args):
        return self._run(super().executemany, sql, args)

    def _give_way(self):
        g, start = self.gate, time.monotonic()
        while g.waiting and time.monotonic() - start < GIVE_WAY_MAX:
            time.sleep(0.005)
        now = time.monotonic()
        if now - g.rested >= REST_EVERY:
            first, g.rested = g.rested == 0.0, now
            if not first:
                time.sleep(REST)
                g.rested = time.monotonic()

    def wait_for(self, seconds: float) -> None:
        """How long a write waits for the lock before it gives up (is_busy)."""
        if seconds != self.wait:
            super().execute(f"PRAGMA busy_timeout = {int(seconds * 1000)}")
            self.wait = seconds


def is_busy(e: BaseException) -> bool:
    """A write (or, rarely, a read) that gave up waiting for the database's lock. Nothing of it was saved."""
    return isinstance(e, sqlite3.OperationalError) and ("locked" in str(e) or "busy" in str(e))


@contextmanager
def patient():
    """What has to be finished now that the request's first change is saved: waits as long as a background job."""
    t = IN_REQUEST.set(False)
    try:
        yield
    finally:
        IN_REQUEST.reset(t)


@contextmanager
def transaction(con):
    """All or nothing: takes the write lock first, so a busy database is found out before anything is changed.
    Inside another transaction() it's part of that one."""
    if con.in_transaction:
        yield con
        return
    con.execute(FIRST_BEGIN)
    try:
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise


def at_once(con, sql: str, args=()) -> list[dict]:
    """The rows of a SELECT as dicts, in no particular order, read in one step. Row by row, Python waits for its turn
    with the busy threads before every row: 6,000 rows take half a second during a recount instead of 0.02 s. For what
    the owner waits for. The values are exactly the stored ones (a float is written with 17 digits)."""
    known = getattr(con, "columns", {})          # a query's column names: asked once per connection
    if (cols := known.get(sql)) is None:
        cols = [c[0] for c in con.execute(f"SELECT * FROM ({sql}) LIMIT 0", args).description]
        if len(known) < 500:
            known[sql] = cols
    each = ", ".join(f"""CASE typeof("{c}") WHEN 'real' THEN 'r' || printf('%!.17g', "{c}") WHEN 'text' THEN 't' || "{c}" """
                     f"""WHEN 'blob' THEN 'b' || hex("{c}") ELSE "{c}" END""" for c in cols)
    kinds = {"r": float, "t": str, "b": bytes.fromhex}
    js = con.execute(f"SELECT json_group_array(json_array({each})) FROM ({sql})", args).fetchone()[0]
    return [{c: kinds[v[0]](v[1:]) if isinstance(v, str) else v for c, v in zip(cols, row)} for row in json.loads(js)]


@contextmanager
def no_wait(con):
    """For writes that may be skipped (a "last used" time, a cached answer): if the database is busy, they are."""
    was = con.wait if getattr(con, "wait", None) is not None else DEFAULT_WAIT
    con.wait_for(0)
    try:
        with con:
            yield con
    except sqlite3.OperationalError as e:
        if not is_busy(e):
            raise
    finally:
        con.wait_for(was)


def connect(path: Path | str) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=DEFAULT_WAIT, check_same_thread=False, factory=Connection)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode = WAL")
    con.execute("PRAGMA synchronous = NORMAL")
    con.execute("PRAGMA foreign_keys = ON")
    con.wait_for(DEFAULT_WAIT)
    key = str(Path(path).resolve())
    with _gates_lock:
        con.gate = _gates.setdefault(key, _Gate())
    return con


def _columns(con, table) -> set[str]:
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}


def _migrate_1_to_2(con):
    """Properties. Weather is a cache keyed by location now: the old tables are dropped and refetched."""
    for table, col, decl in (("cameras", "property_id", "INTEGER NOT NULL DEFAULT 1"), ("cameras", "lat", "REAL"),
                             ("cameras", "lon", "REAL"), ("visits", "property_id", "INTEGER NOT NULL DEFAULT 1"),
                             ("refills", "property_id", "INTEGER NOT NULL DEFAULT 1"),
                             ("share_keys", "properties", "TEXT"), ("forecasts", "selection", "TEXT NOT NULL DEFAULT ''")):
        if table in _tables(con) and col not in _columns(con, table):
            con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    con.execute("DROP TABLE IF EXISTS weather_hourly")
    con.execute("DROP TABLE IF EXISTS weather_forecast")
    con.execute("DELETE FROM meta WHERE key = 'forecast_wx_fetched'")
    if "feeder" in _tables(con):
        con.execute("CREATE TABLE IF NOT EXISTS feeders (property_id INTEGER PRIMARY KEY, "
                    "enabled INTEGER NOT NULL DEFAULT 0, since TEXT, times TEXT NOT NULL DEFAULT '[]', seconds INTEGER)")
        con.execute("INSERT OR IGNORE INTO feeders SELECT 1, enabled, since, times, seconds FROM feeder WHERE id = 1")
        con.execute("DROP TABLE feeder")


def _tables(con) -> set[str]:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _migrate_2_to_3(con):
    """The classifier's runner-up label and the repeat-detection flag on detections (recount.py)."""
    for col, decl in (("alt_label", "TEXT"), ("alt_prob", "REAL"), ("flag", "TEXT")):
        if "detections" in _tables(con) and col not in _columns(con, "detections"):
            con.execute(f"ALTER TABLE detections ADD COLUMN {col} {decl}")


def _migrate_3_to_4(con):
    """Embeddings and the admin's labels: new tables only (created from SCHEMA)."""


def _migrate_4_to_5(con):
    """SD-card and SFTP imports, and the cards' cameras: new tables only (created from SCHEMA)."""


def _migrate_5_to_6(con):
    """Share keys can be revoked (kept, grayed, restorable) before they're deleted."""
    if "share_keys" in _tables(con) and "revoked_at" not in _columns(con, "share_keys"):
        con.execute("ALTER TABLE share_keys ADD COLUMN revoked_at TEXT")


def _migrate_6_to_7(con):
    """Which species head made each label (detections.label_head, teach.py). Boxes with a stored embedding were
    labeled by this server's code with its head of the time: they get the PRE7 mark, which a server upgraded in
    place takes as its own (teach.KNOWN_FILE). Boxes without one (results from before embeddings were stored, a
    restored old backup) keep NULL: labels from another model, never overwritten by a guess."""
    if "detections" not in _tables(con):
        return
    if "label_head" not in _columns(con, "detections"):
        con.execute("ALTER TABLE detections ADD COLUMN label_head TEXT")
    if "embeddings" in _tables(con):
        con.execute("UPDATE detections SET label_head = ? WHERE label_head IS NULL AND label IS NOT NULL "
                    "AND det_id IN (SELECT det_id FROM embeddings)", (PRE7,))


def _migrate_7_to_8(con):
    """Share keys can include photos, opt-in per key: the owner's acceptance of the photos warning. Every key made
    before has none, so none of them gets photos (access._scopes)."""
    if "share_keys" not in _tables(con):
        return
    for col, decl in (("photos_ack_version", "INTEGER"), ("photos_ack_at", "TEXT")):
        if col not in _columns(con, "share_keys"):
            con.execute(f"ALTER TABLE share_keys ADD COLUMN {col} {decl}")


def _migrate_8_to_9(con):
    """Uploads (uploads.py): their failed-file count on imports; the write warning's acceptances and the uploaded
    photos are new tables (created from SCHEMA)."""
    if "imports" in _tables(con) and "files_failed" not in _columns(con, "imports"):
        con.execute("ALTER TABLE imports ADD COLUMN files_failed INTEGER NOT NULL DEFAULT 0")


def _migrate_9_to_10(con):
    """Folders read as another camera (Sync photos with storage, photosync.py): a new table only (created from
    SCHEMA)."""


def _migrate_10_to_11(con):
    """Several storages read at once (storages.py): photos and folder_cameras get the storage they're in. Every photo
    and folder of the old single photo source goes to storage 1, whose spec the server fills in at start from the
    photo source setting (storages.seed). Paths, sizes and photo ids stay: nothing is read or processed again.
    SQLite can't change a UNIQUE constraint, so both tables are rebuilt; init() turns foreign keys off around this
    (dropping photos with them on would delete every detection and sighting) and checks them afterward."""
    tables = _tables(con)
    if "photos" in tables and "source_id" not in _columns(con, "photos"):
        con.execute(PHOTOS_11.replace("IF NOT EXISTS photos", "photos_new"))
        cols = [c for c in ("photo_id", "path", "size", "status", "attempts", "error", "camera", "profile", "cam_time",
                            "ts", "temp_f", "ir", "persons", "queued_at", "processed_at") if c in _columns(con, "photos")]
        con.execute(f"INSERT INTO photos_new (source_id, {', '.join(cols)}) SELECT 1, {', '.join(cols)} FROM photos")
        con.execute("DROP TABLE photos")
        con.execute("ALTER TABLE photos_new RENAME TO photos")
    if "folder_cameras" in tables and "source_id" not in _columns(con, "folder_cameras"):
        con.execute("ALTER TABLE folder_cameras RENAME TO folder_cameras_old")
        con.execute(FOLDERS_11)
        con.execute("INSERT INTO folder_cameras (source_id, folder, camera, read) SELECT 1, folder, camera, 1 "
                    "FROM folder_cameras_old")
        con.execute("DROP TABLE folder_cameras_old")
    if "uploaded_files" in tables and "source_id" not in _columns(con, "uploaded_files"):
        con.execute("ALTER TABLE uploaded_files ADD COLUMN source_id INTEGER NOT NULL DEFAULT 1")


def _migrate_11_to_12(con):
    """Cameras remember whether the owner named them (name_set), so a camera named after its folder can follow a
    rename of that folder (photosync._keep_renamed) while a name the owner gave stays. A camera whose name is the
    one made from its id or from a folder read as it counts as named after its folder; any other name, as the
    owner's."""
    if "cameras" not in _tables(con) or "name_set" in _columns(con, "cameras"):
        return
    from .sources import camera_name
    con.execute("ALTER TABLE cameras ADD COLUMN name_set INTEGER NOT NULL DEFAULT 0")
    folders: dict[str, set[str]] = {}
    if "folder_cameras" in _tables(con):
        for folder, cam in con.execute("SELECT folder, camera FROM folder_cameras WHERE camera IS NOT NULL"):
            folders.setdefault(cam, set()).add(folder)
    owned = [(cam,) for cam, name in con.execute("SELECT camera, name FROM cameras")
             if name not in {camera_name(f) for f in {cam} | folders.get(cam, set())}]
    con.executemany("UPDATE cameras SET name_set = 1 WHERE camera = ?", owned)


def _migrate_12_to_13(con):
    """The top of a storage gets a folder key no real folder can have ('/', sources.TOP) instead of 'main', so a
    real folder named main/ is a camera folder like any other. A memory card's DCIM/100MEDIA folders at the top
    are part of the top now: a storage whose card folders were read as a camera keeps that camera for its top
    (unless its loose photos were on another one). Cameras named by the old title-casing ('Dcim') get the name
    now made from their id ('DCIM'). Nothing is read or processed again. The tidy tables are new (SCHEMA)."""
    from .sources import CARD_DIR, DATE_DIR, TOP, camera_name
    tables = _tables(con)
    if "folder_cameras" in tables:
        con.execute("UPDATE folder_cameras SET folder = ? WHERE folder = 'main'", (TOP,))
    if "photos" in tables and "folder_cameras" in tables:
        card: dict[int, dict[str, set]] = {}
        for sid, path, cam in con.execute("SELECT source_id, path, camera FROM photos"):
            parts = path.split("/")
            if len(parts) < 2:
                kind = "top"
            elif CARD_DIR.match(parts[0]):
                kind = "card"
            elif DATE_DIR.match(parts[0]):
                kind = "top"
            else:
                continue
            card.setdefault(sid, {"card": set(), "top": set(), "folders": set()})[kind].add(cam)
            if kind == "card":
                card[sid]["folders"].add(parts[0])
        for sid, k in card.items():
            if not k["card"]:
                continue
            rows = {r[0]: (r[1], r[2]) for r in con.execute("SELECT folder, camera, read FROM folder_cameras WHERE "
                                                             "source_id = ?", (sid,))}
            if TOP not in rows and len(k["card"]) == 1 and k["top"] <= k["card"]:
                cam = next(iter(k["card"]))
                unread = any(rows.get(f, (None, 1))[1] == 0 for f in k["folders"])
                if cam != "main" or unread:
                    con.execute("INSERT INTO folder_cameras (source_id, folder, camera, read) VALUES (?, ?, ?, ?)",
                                (sid, TOP, None if cam == "main" else cam, 0 if unread else 1))
            con.executemany("DELETE FROM folder_cameras WHERE source_id = ? AND folder = ?",
                            [(sid, f) for f in k["folders"] if f in rows])
    if "cameras" in tables:
        for cam, name in con.execute("SELECT camera, name FROM cameras").fetchall():
            if cam != "main" and name == cam.replace("_", " ").title() and camera_name(cam) != name:
                con.execute("UPDATE cameras SET name = ? WHERE camera = ?", (camera_name(cam), cam))
                if "name_set" in _columns(con, "cameras"):       # the old automatic name: not the owner's
                    con.execute("UPDATE cameras SET name_set = 0 WHERE camera = ?", (cam,))


def _migrate_13_to_14(con):
    """Cameras get the way they face (facing: whole degrees clockwise from true north) and how wide they see (fov:
    field of view in whole degrees), NULL: unknown. Admin only, like a camera's location; nothing is read or
    processed again. Each column is added only when it's missing, so this is safe to run again."""
    if "cameras" not in _tables(con):
        return
    cols = _columns(con, "cameras")
    for col in ("facing", "fov"):
        if col not in cols:
            con.execute(f"ALTER TABLE cameras ADD COLUMN {col} INTEGER")


def _migrate_14_to_15(con):
    """Logged trips to the cameras say which camera (camera, NULL: not said) and what was done (kind: card, refill,
    check, other; '': not said). Old rows keep their property, time and note, with neither filled in. Each column is
    added only when it's missing, so this is safe to run again."""
    if "refills" not in _tables(con):
        return
    cols = _columns(con, "refills")
    if "camera" not in cols:
        con.execute("ALTER TABLE refills ADD COLUMN camera TEXT")
    if "kind" not in cols:
        con.execute("ALTER TABLE refills ADD COLUMN kind TEXT NOT NULL DEFAULT ''")


def _migrate_15_to_16(con):
    """The owner's labels count at once (user_labels.counted) and keep their box; "Wrong animal?" corrections are a new
    table (SCHEMA); detections say which model labeled them in words (label_model). A Teach label of a class (or
    "none") now counts as that class; "not a deer" and "skip" leave the model's label. The count rules change with it
    (recount.RULES_VERSION), so everything is counted again once. Safe to run again."""
    if "detections" in _tables(con) and "label_model" not in _columns(con, "detections"):
        con.execute("ALTER TABLE detections ADD COLUMN label_model TEXT")
    if "user_labels" not in _tables(con):
        return
    cols = _columns(con, "user_labels")
    for col, decl in (("counted", "TEXT"), ("correction_id", "INTEGER"), ("x", "REAL"), ("y", "REAL"), ("w", "REAL"),
                      ("h", "REAL"), ("model_label", "TEXT"), ("model_prob", "REAL")):
        if col not in cols:
            con.execute(f"ALTER TABLE user_labels ADD COLUMN {col} {decl}")
    con.execute("UPDATE user_labels SET counted = label WHERE counted IS NULL AND correction_id IS NULL "
                "AND label NOT IN ('skip', 'notdeer')")
    con.execute("UPDATE user_labels SET x = (SELECT x FROM detections d WHERE d.det_id = user_labels.det_id), "
                "y = (SELECT y FROM detections d WHERE d.det_id = user_labels.det_id), "
                "w = (SELECT w FROM detections d WHERE d.det_id = user_labels.det_id), "
                "h = (SELECT h FROM detections d WHERE d.det_id = user_labels.det_id), "
                "model_label = (SELECT label FROM detections d WHERE d.det_id = user_labels.det_id), "
                "model_prob = (SELECT label_prob FROM detections d WHERE d.det_id = user_labels.det_id) "
                "WHERE x IS NULL AND det_id IS NOT NULL")
    # the boxes the owner labeled say so on the box too (label_source 'user'), so no model run relabels them
    con.execute("UPDATE detections SET label = (SELECT counted FROM user_labels u WHERE u.det_id = detections.det_id), "
                "label_prob = 1.0, label_source = 'user' WHERE det_id IN (SELECT det_id FROM user_labels "
                "WHERE counted IS NOT NULL AND det_id IS NOT NULL)")


def _migrate_16_to_17(con):
    """Embeddings say which embedder made them (meta 'embedder'; the stash tables are in SCHEMA): everything stored
    so far is BioCLIP's. Safe to run again."""
    if "embeddings" in _tables(con) and con.execute("SELECT 1 FROM embeddings LIMIT 1").fetchone():
        con.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('embedder', 'bioclip')")


def _migrate_17_to_18(con):
    """Cameras get how far they see (range_m) and the owner's "same view" setting (view_group), both NULL: worked
    out from the map (views.py). Safe to run again."""
    if "cameras" not in _tables(con):
        return
    cols = _columns(con, "cameras")
    for col in ("range_m", "view_group"):
        if col not in cols:
            con.execute(f"ALTER TABLE cameras ADD COLUMN {col} INTEGER")


def _migrate_18_to_19(con):
    """Each property gets its own peak of the rut (rut_peak, "MM-DD"), '' meaning the server-wide setting. Safe to
    run again."""
    if "properties" in _tables(con) and "rut_peak" not in _columns(con, "properties"):
        con.execute("ALTER TABLE properties ADD COLUMN rut_peak TEXT NOT NULL DEFAULT ''")


def _migrate_19_to_20(con):
    """Each property's typical rut date from its location (rut.py): where its date came from, the table's value for
    "Reset to typical" and its region. A date already set by hand stays, marked manual; a property with its own
    location and no date gets the table's. Safe to run again."""
    if "properties" not in _tables(con):
        return
    for col in ("rut_source", "rut_preset", "rut_region"):
        if col not in _columns(con, "properties"):
            con.execute(f"ALTER TABLE properties ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
    if "rut_peak" not in _columns(con, "properties"):     # skipped 18 -> 19 in an odd copy
        con.execute("ALTER TABLE properties ADD COLUMN rut_peak TEXT NOT NULL DEFAULT ''")
    from . import rut
    for pid, old in con.execute("SELECT property_id, rut_peak FROM properties WHERE rut_peak != ''").fetchall():
        md = rut.loose_md(old)           # a readable date written loosely ("11-5") stays, tidied; junk goes
        if md and md != old:
            con.execute("UPDATE properties SET rut_peak = ? WHERE property_id = ?", (md, pid))
    con.execute("UPDATE properties SET rut_source = 'manual' WHERE rut_peak != '' AND rut_source = ''")
    for (pid,) in con.execute("SELECT property_id FROM properties").fetchall():
        rut.apply(con, pid)


def _migrate_20_to_21(con):
    """One camera can be the default for new uploads (is_default); none is yet. Safe to run again."""
    if "cameras" in _tables(con) and "is_default" not in _columns(con, "cameras"):
        con.execute("ALTER TABLE cameras ADD COLUMN is_default INTEGER NOT NULL DEFAULT 0")


def _migrate_21_to_22(con):
    """The forecast's wind direction. The stored hours don't have it: the next rebuild fetches afresh. Safe to run again."""
    if "weather_forecast" in _tables(con) and "wind_dir" not in _columns(con, "weather_forecast"):
        con.execute("ALTER TABLE weather_forecast ADD COLUMN wind_dir REAL")
        con.execute("DELETE FROM meta WHERE key LIKE 'forecast_wx_fetched:%'")


PRE7 = "pre7"
def _migrate_22_to_23(con):
    """Share keys have a tier (access.TIERS): every key made before is Standard, as it was; and the owner's own words for
    who the person is, empty. Safe to run again."""
    if "share_keys" not in _tables(con):
        return
    for col, start in (("tier", "standard"), ("relation", "")):
        if col not in _columns(con, "share_keys"):
            con.execute(f"ALTER TABLE share_keys ADD COLUMN {col} TEXT NOT NULL DEFAULT '{start}'")


MIGRATIONS = {1: _migrate_1_to_2, 2: _migrate_2_to_3, 3: _migrate_3_to_4, 4: _migrate_4_to_5, 5: _migrate_5_to_6,
              6: _migrate_6_to_7, 7: _migrate_7_to_8, 8: _migrate_8_to_9,
              9: _migrate_9_to_10, 10: _migrate_10_to_11, 11: _migrate_11_to_12,
              12: _migrate_12_to_13, 13: _migrate_13_to_14, 14: _migrate_14_to_15,
              15: _migrate_15_to_16, 16: _migrate_16_to_17, 17: _migrate_17_to_18,
              18: _migrate_18_to_19, 19: _migrate_19_to_20,
              20: _migrate_20_to_21, 21: _migrate_21_to_22,
              22: _migrate_22_to_23}


def init(path: Path | str) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = connect(path)
    version = None
    if "meta" in _tables(con):
        row = con.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        version = int(row[0]) if row else None
    if version is not None and version > SCHEMA_VERSION:
        con.close()
        raise RuntimeError(f"database schema {version} is newer than this version ({SCHEMA_VERSION})")
    rebuild = version is not None and version < 11
    if rebuild:              # tables are rebuilt (_migrate_10_to_11): no ON DELETE CASCADE may run meanwhile
        con.execute("PRAGMA foreign_keys = OFF")
    with con:
        while version is not None and version < SCHEMA_VERSION:
            MIGRATIONS[version](con)
            version += 1
        # not a schema step: an older version still opens this file (it never reads the column)
        if "photos" in _tables(con) and "ts_utc" not in _columns(con, "photos"):
            con.execute("ALTER TABLE photos ADD COLUMN ts_utc TEXT")
        con.executescript(SCHEMA)
        # whoever changes a photo's time: its moment is worked out again
        con.execute("CREATE TRIGGER IF NOT EXISTS photos_moment AFTER UPDATE OF ts, cam_time ON photos WHEN new.ts_utc IS NOT NULL "
                    "AND (old.ts IS NOT new.ts OR old.cam_time IS NOT new.cam_time) BEGIN UPDATE photos SET ts_utc = NULL WHERE photo_id = new.photo_id; END")
        if "is_default" in _columns(con, "cameras"):
            con.execute("CREATE UNIQUE INDEX IF NOT EXISTS cameras_default ON cameras(is_default) WHERE is_default = 1")
        con.execute("INSERT INTO meta VALUES ('schema_version', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (str(SCHEMA_VERSION),))
        con.execute("INSERT OR IGNORE INTO properties (property_id, name, created_at) VALUES (1, 'Main property', ?)",
                    (datetime.now().isoformat(timespec="seconds"),))
        con.execute("INSERT OR IGNORE INTO feeders (property_id) SELECT property_id FROM properties")
        con.execute("INSERT OR IGNORE INTO sources (source_id, spec, enabled, is_default, added_at) "
                    "VALUES (1, '', 1, 1, ?)", (datetime.now().isoformat(timespec="seconds"),))
        from . import access   # keys whose photos were accepted one by one count as the server's acceptance
        access.migrate_photos_ack(con)
    if rebuild:
        bad = con.execute("PRAGMA foreign_key_check").fetchall()
        if bad:              # from before the upgrade (the rebuild keeps every id): noted, never "fixed" by deleting
            import logging
            logging.getLogger(__name__).warning("database: %d rows point at rows that aren't there", len(bad))
        con.execute("PRAGMA foreign_keys = ON")
    return con


def get_meta(con, key, default=None):
    row = con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(con, key, value):
    con.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)))
