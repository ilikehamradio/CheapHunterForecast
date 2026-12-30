"""A copy of the history for troubleshooting or a second opinion on the statistics, with nothing private in it.

A new database is written with only the columns named here: never a copy with things deleted from it, whose free pages
could still hold them. Left out: every key, token, password and sign-in, storage names and paths, file names, notes,
property and camera names (they're numbered), and every location. What stays: when photos were taken and what was on
them, the weather by the hour, the camera events and the feeder. Made only when the owner asks, and sent nowhere.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

COLUMNS = {
    "properties": ("property_id", "rut_peak"),
    "cameras": ("camera", "property_id", "clock", "offset_hours", "view_group", "fov", "range_m"),
    "photos": ("photo_id", "camera", "status", "cam_time", "ts", "temp_f", "ir", "persons", "processed_at"),
    "detections": ("det_id", "photo_id", "cat", "conf", "label", "label_prob", "label_source", "flag"),
    "visits": ("visit_id", "property_id", "start_ts", "end_ts", "photos", "animals_max"),
    "sightings": ("sighting_id", "photo_id", "visit_id", "ts", "camera", "label", "count", "confidence", "score", "id_source", "light", "moon"),
    "weather_hourly": ("point", "ts", "temp_f", "humidity", "precip_in", "pressure_hpa", "cloud_pct", "wind_mph", "final"),
    "weather_issued": ("point", "made_on", "hours"),
    "refills": ("refill_id", "property_id", "ts", "camera", "kind"),
    "feeders": ("property_id", "enabled", "since", "times", "seconds"),
    "feeder_log": ("property_id", "changed_at", "enabled", "since", "times", "seconds"),
    "issued": ("property_id", "animal", "date", "made_at", "model", "day_pct", "hours"),
}
SETTINGS = ("tz", "visit_gap_minutes", "rut_peak", "season_opener")


def write(con, dest: Path, s) -> dict:
    """Write it to dest (which mustn't exist). Returns the rows of each table. con: any connection; only read."""
    dest = Path(dest)
    if dest.exists():
        raise FileExistsError(dest)
    cams = {r[0]: f"camera_{i}" for i, r in enumerate(con.execute("SELECT camera FROM cameras ORDER BY created_at, camera"), 1)}
    points: dict = {}
    out, rows = sqlite3.connect(dest), {}
    try:
        for t, cols in COLUMNS.items():
            names = ", ".join(cols)
            out.execute(f"CREATE TABLE {t} ({names})")
            swap = {cols.index(c): of for c, of in (("camera", lambda v: v and cams.get(v, "camera_other")),
                                                   ("point", lambda v: points.setdefault(v, f"place_{len(points) + 1}"))) if c in cols}

            def clean(r):
                r = list(r)
                for i, of in swap.items():
                    r[i] = of(r[i])
                return r
            n = out.executemany(f"INSERT INTO {t} VALUES ({', '.join('?' * len(cols))})", (clean(r) for r in con.execute(f"SELECT {names} FROM {t}"))).rowcount
            rows[t] = max(0, n)
        out.execute("CREATE TABLE settings (key, value)")
        out.executemany("INSERT INTO settings VALUES (?, ?)", [(k, None if getattr(s, k, None) is None else str(getattr(s, k))) for k in SETTINGS])
        out.commit()
    except BaseException:
        out.close()
        dest.unlink(missing_ok=True)
        raise
    out.close()
    return rows
