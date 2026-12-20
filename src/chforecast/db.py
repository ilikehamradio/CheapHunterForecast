"""SQLite store. WAL mode: the API reads while the worker writes, and every read sees the last commit.

Times are local wall-clock time in the configured time zone, as 'YYYY-MM-DDTHH:MM:SS' text, so they sort
and compare as strings.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cameras (
    camera       TEXT PRIMARY KEY,           -- id: the photo's top folder in the source, or 'main'
    name         TEXT NOT NULL,
    note         TEXT NOT NULL DEFAULT '',
    clock        TEXT NOT NULL DEFAULT 'local',  -- local | always_dst | always_std
    offset_hours REAL NOT NULL DEFAULT 0,    -- extra manual correction
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS photos (
    photo_id     INTEGER PRIMARY KEY,
    path         TEXT NOT NULL UNIQUE,       -- relative to the source root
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
    processed_at TEXT
);
CREATE INDEX IF NOT EXISTS photos_status ON photos(status, path);
CREATE INDEX IF NOT EXISTS photos_ts ON photos(ts);
CREATE TABLE IF NOT EXISTS detections (
    det_id       INTEGER PRIMARY KEY,
    photo_id     INTEGER NOT NULL REFERENCES photos(photo_id) ON DELETE CASCADE,
    cat          TEXT NOT NULL,              -- animal | person | vehicle
    conf         REAL NOT NULL,
    x REAL NOT NULL, y REAL NOT NULL, w REAL NOT NULL, h REAL NOT NULL,   -- normalized, top-left origin
    label        TEXT,                       -- species label for animal boxes
    label_prob   REAL,
    label_source TEXT
);
CREATE INDEX IF NOT EXISTS detections_photo ON detections(photo_id);
CREATE TABLE IF NOT EXISTS visits (          -- photos of any animal no more than the visit gap apart
    visit_id      INTEGER PRIMARY KEY,
    start_ts      TEXT NOT NULL,
    end_ts        TEXT NOT NULL,
    photos        INTEGER NOT NULL,
    animals_max   TEXT NOT NULL,             -- JSON {label: max seen at once}
    bucks         INTEGER NOT NULL,
    does          INTEGER NOT NULL,
    best_photo_id INTEGER REFERENCES photos(photo_id),
    cameras       TEXT NOT NULL              -- comma-separated camera ids
);
CREATE INDEX IF NOT EXISTS visits_start ON visits(start_ts);
CREATE INDEX IF NOT EXISTS visits_end ON visits(end_ts);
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
CREATE INDEX IF NOT EXISTS sightings_label_ts ON sightings(label, ts);
CREATE TABLE IF NOT EXISTS weather_hourly (  -- Open-Meteo, recorded
    ts        TEXT PRIMARY KEY,              -- local hour 'YYYY-MM-DDTHH:00'
    temp_f    REAL, humidity REAL, precip_in REAL, pressure_hpa REAL, cloud_pct REAL, wind_mph REAL,
    final     INTEGER NOT NULL DEFAULT 0     -- 1 = from the archive, won't change
);
CREATE TABLE IF NOT EXISTS weather_forecast (
    ts        TEXT PRIMARY KEY,
    temp_f    REAL, precip_in REAL, pressure_hpa REAL, cloud_pct REAL, wind_mph REAL,
    fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS refills (
    refill_id INTEGER PRIMARY KEY,
    ts        TEXT NOT NULL,
    note      TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS feeder (
    id      INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 0,
    since   TEXT,
    times   TEXT NOT NULL DEFAULT '[]',      -- JSON ["06:30", "17:00"]
    seconds INTEGER
);
CREATE TABLE IF NOT EXISTS forecasts (
    forecast_id INTEGER PRIMARY KEY,
    built_at    TEXT NOT NULL,
    data_as_of  TEXT,
    payload     TEXT NOT NULL                -- JSON served by /api/v1/forecast
);
CREATE TABLE IF NOT EXISTS share_keys (      -- read-only keys the admin hands out (access.py)
    key_id       INTEGER PRIMARY KEY,
    label        TEXT NOT NULL,
    token_hash   TEXT NOT NULL UNIQUE,       -- SHA-256 of the key; the key itself is never stored
    hint         TEXT NOT NULL,              -- its last 4 characters, to tell keys apart
    scopes       TEXT NOT NULL,              -- JSON ["forecast", ...]
    cameras      TEXT,                       -- JSON ["camera id", ...]; NULL = every camera
    created_at   TEXT NOT NULL,
    last_used_at TEXT
);
CREATE TABLE IF NOT EXISTS settings (        -- server settings changed in the web app; override .env (settings_store.py)
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL                      -- JSON
);
"""


def now_local(zone) -> str:
    return datetime.now(zone).replace(tzinfo=None).isoformat(timespec="seconds")


def connect(path: Path | str) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=30, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode = WAL")
    con.execute("PRAGMA synchronous = NORMAL")
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 30000")
    return con


def init(path: Path | str) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = connect(path)
    with con:
        con.executescript(SCHEMA)
        row = con.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if row is None:
            con.execute("INSERT INTO meta VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        elif int(row[0]) > SCHEMA_VERSION:
            raise RuntimeError(f"database schema {row[0]} is newer than this version ({SCHEMA_VERSION})")
        con.execute("INSERT OR IGNORE INTO feeder (id) VALUES (1)")
    return con


def get_meta(con, key, default=None):
    row = con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(con, key, value):
    con.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)))
