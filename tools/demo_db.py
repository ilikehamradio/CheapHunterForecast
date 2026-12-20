"""Build a forecast.db from the old DeerCam pipeline's results, as if this server had processed the archive.
For developing the web app and API, and for checking against DeerCam (HANDOFF step 6). Makes no network requests:
the coming week's weather is made up.

    .venv/bin/python tools/demo_db.py /path/to/demo-data [--archive /path/to/DeerCamArchive]
    DATA_DIR=/path/to/demo-data PHOTO_SOURCE=local:/path/to/DeerCamArchive WEATHER_ENABLED=false \
        LAT=33.30 LON=-108.45 chforecast serve

Photos keep their archive paths and sizes, so serving with PHOTO_SOURCE at the archive queues nothing new and the
web app can show the photos. Old camera ids map to new ones: feed -> main, trail2 -> trail_cam.
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from chforecast import astro, db, forecast, pipeline  # noqa: E402
from chforecast.config import Settings  # noqa: E402
from chforecast.sources import camera_of  # noqa: E402

CAMS = {"main": ("Feed spot", "always_dst"), "trail_cam": ("Trail cam", "local")}
OLD = {"feed": "main", "trail2": "trail_cam"}
ISO = "%Y-%m-%dT%H:%M:%S"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data_dir", type=Path)
    ap.add_argument("--archive", type=Path, default=Path("/path/to/DeerCamArchive"))
    ap.add_argument("--lat", type=float, default=33.30)
    ap.add_argument("--lon", type=float, default=-108.45)
    a = ap.parse_args()
    data = a.archive / "_analysis" / "data"
    ref_db = a.archive / "DeerCam.db"
    if not ref_db.exists():
        ref_db = ROOT / "reference" / "deercam" / "DeerCam.db"
    a.data_dir.mkdir(parents=True, exist_ok=True)
    s = Settings(data_dir=a.data_dir, source=f"local:{a.archive}", lat=a.lat, lon=a.lon, tz="America/Denver",
                 weather_enabled=False)
    if s.db_path.exists():
        sys.exit(f"{s.db_path} exists: remove it first")
    con = db.init(s.db_path)
    ref = sqlite3.connect(ref_db)
    ref.row_factory = sqlite3.Row
    now = db.now_local(s.zone)
    sighted_ts = {r[0]: r[1] for r in ref.execute("SELECT image, min(date || 'T' || time) FROM sightings GROUP BY image")}

    with con:
        for cam, (name, clock) in CAMS.items():
            old = next(k for k, v in OLD.items() if v == cam)
            note = (ref.execute("SELECT note FROM cameras WHERE camera = ?", (old,)).fetchone() or [""])[0] or ""
            con.execute("INSERT INTO cameras (camera, name, note, clock, created_at) VALUES (?, ?, ?, ?, ?)",
                        (cam, name, note, clock, now))
        photo_ids = {}
        for f in sorted(data.glob("photos*.jsonl")):
            for line in f.open():
                p = json.loads(line)
                if p["path"] in photo_ids or not p.get("cam_time"):
                    continue
                cam = camera_of(p["path"])
                ts = sighted_ts.get(p["path"]) or astro.corrected_time(
                    datetime.fromisoformat(p["cam_time"]), CAMS[cam][1], 0, s.zone).strftime(ISO)
                dets = p.get("dets") or []
                persons = sum(1 for d in dets if d["cat"] == "person" and d["conf"] >= pipeline.PERSON_CONF)
                pid = con.execute(
                    "INSERT INTO photos (path, size, status, camera, profile, cam_time, ts, temp_f, ir, persons, "
                    "queued_at, processed_at) VALUES (?, ?, 'done', ?, 'deercam', ?, ?, ?, ?, ?, ?, ?)",
                    (p["path"], p["size"], cam, p["cam_time"], ts, p.get("temp_f"), int(bool(p.get("ir"))),
                     persons, now, now)).lastrowid
                photo_ids[p["path"]] = pid
                con.executemany("INSERT INTO detections (photo_id, cat, conf, x, y, w, h) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                [(pid, d["cat"], d["conf"], *d["bbox"]) for d in dets])
        missing = 0
        rows = []
        for r in ref.execute("SELECT * FROM sightings"):
            pid = photo_ids.get(r["image"])
            if pid is None:
                missing += 1
                continue
            rows.append((pid, r["date"] + "T" + r["time"], OLD[r["camera"]], r["label"], r["count"], r["confidence"],
                         r["confidence"], r["id_source"], r["light"], r["moon"]))
        con.executemany("INSERT INTO sightings (photo_id, ts, camera, label, count, confidence, score, id_source, "
                        "light, moon) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        # recorded weather from the DeerCam Open-Meteo cache
        wx = json.loads((data / "weather.json").read_text())["hours"]
        con.executemany(
            "INSERT INTO weather_hourly (ts, temp_f, humidity, precip_in, pressure_hpa, cloud_pct, wind_mph, final) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 1)",
            [(ts, w.get("temperature_2m"), w.get("relative_humidity_2m"), w.get("precipitation"),
              w.get("pressure_msl"), w.get("cloud_cover"), w.get("wind_speed_10m")) for ts, w in wx.items()])
        # the automatic feeder, as configured in DeerCam
        cfg = json.loads((ROOT / "reference" / "deercam" / "config.json").read_text())
        af = cfg.get("auto_feeder") or cfg.get("feeder") or {}
        if af.get("times"):
            con.execute("UPDATE feeder SET enabled = 1, since = ?, times = ?, seconds = ? WHERE id = 1",
                        (af.get("since"), json.dumps(af["times"]), af.get("seconds")))
        # made-up forecast weather for the next 8 days: a daily temperature swing and a front midweek
        start = datetime.now(s.zone).replace(tzinfo=None, minute=0, second=0, microsecond=0)
        fc = []
        for i in range(8 * 24):
            h = start + timedelta(hours=i)
            day = i / 24
            temp = 38 + 12 * math.sin((h.hour - 9) / 24 * 2 * math.pi) - (8 if 3 <= day < 5 else 0)
            fc.append((h.strftime("%Y-%m-%dT%H:00"), round(temp, 1), 0.05 if 3 <= day < 3.5 else 0.0,
                       1018 - (10 if 2.5 <= day < 3.5 else 0), 80 if 2.5 <= day < 4 else 20,
                       6 + 6 * (2.5 <= day < 3.5), now))
        con.executemany("INSERT INTO weather_forecast (ts, temp_f, precip_in, pressure_hpa, cloud_pct, wind_mph, "
                        "fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?)", fc)

    print(f"{len(photo_ids)} photos, {len(rows)} sightings ({missing} without a photo); grouping visits...",
          file=sys.stderr)
    with con:
        for (ts,) in con.execute("SELECT DISTINCT ts FROM sightings ORDER BY ts").fetchall():
            pipeline.assign_visit(con, datetime.fromisoformat(ts), s)
    fc = forecast.rebuild(con, s)
    n = con.execute("SELECT count(*) FROM visits").fetchone()[0]
    print(f"{n} visits; forecast {fc['status']} for {sorted(fc['animals'])}", file=sys.stderr)


if __name__ == "__main__":
    main()
