"""Build a forecast.db for developing the web app and API. Makes no network requests: weather is made up.

--fake: made-up photos (small solid-color JPEGs) at three properties with five cameras, so the multi-property
web UI has something to show. Needs nothing but this repo:

    .venv/bin/python tools/demo_db.py /path/to/demo-data --fake [--photos tools/screenshots/demo-photos]

--now 2026-11-20T09:00 builds it as if it were that moment (in the demo's time zone) instead of today: the tests use
it, with the forecast's clock (chforecast.clock) pinned to the same moment, so they never depend on the day they run.

With --photos, every made-up sighting shows a real trail-camera photo of that animal from the folder instead (by day
or by infrared at night, as the made-up photo's hour asks), with the photo's own boxes; a photo with no animal shows
the bare ground beside one. The folder holds the photos and photos.json (file, label, ir, boxes); see tools/screenshots/demo-photos/README.md.
    DATA_DIR=/path/to/demo-data PHOTO_SOURCE=local:/path/to/demo-data/photos WEATHER_ENABLED=false \
        LAT=33.30 LON=-108.45 TZ=America/Denver chforecast serve

Otherwise: from the old DeerCam pipeline's results, as if this server had processed the archive (for checking
against DeerCam, HANDOFF step 6):

    .venv/bin/python tools/demo_db.py /path/to/demo-data --archive /path/to/DeerCamArchive --tz Area/City \
        [--reference /path/to/private/reference/deercam]
    DATA_DIR=/path/to/demo-data PHOTO_SOURCE=local:/path/to/DeerCamArchive WEATHER_ENABLED=false \
        LAT=33.30 LON=-108.45 TZ=Area/City chforecast serve     # TZ: the archive cameras' zone

DeerCam.db and config.json (the automatic feeder) are read from the archive, or else from --reference (or the
CHF_REFERENCE environment variable): a private copy of the old DeerCam folder, kept outside any repo.

Photos keep their archive paths and sizes, so serving with PHOTO_SOURCE at the archive queues nothing new and the
web app can show the photos. New camera ids come from the archive's folders, as the server would derive them: the
old `feed` camera (date-named card folders) becomes `main`, and the old `trail2` becomes its own folder's name.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import os
import random
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from chforecast import astro, clock as fclock, db, forecast, pipeline, places, recount, rut, selfcheck  # noqa: E402
from chforecast.config import Settings  # noqa: E402
from chforecast.sources import camera_of as _folder_of, default_camera  # noqa: E402


def camera_of(path):
    return default_camera(_folder_of(path))

# archive mode: old DeerCam camera id -> (display name, clock)
OLD_CAMS = {"feed": ("Main camera", "always_dst"), "trail2": ("Trail cam", "local")}
ISO = "%Y-%m-%dT%H:%M:%S"
# The demo location: inside a national forest wilderness, public land open to hunting, so every shot taken from
# --fake data shows public land only. Property offsets in FAKE_PROPS stay small enough to keep them inside it.
DEMO_LAT, DEMO_LON, DEMO_TZ = 33.30, -108.45, "America/Denver"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data_dir", type=Path)
    ap.add_argument("--archive", type=Path, help="the DeerCam archive folder (read only); needed without --fake")
    ap.add_argument("--lat", type=float, default=DEMO_LAT)
    ap.add_argument("--lon", type=float, default=DEMO_LON)
    ap.add_argument("--tz", help=f"time zone (default: {DEMO_TZ} for --fake, the demo location's zone; "
                    "for the archive, its cameras' zone; default: the server default)")
    ap.add_argument("--reference", type=Path, default=os.environ.get("CHF_REFERENCE") or None,
                    help="archive mode: private copy of the old DeerCam folder (DeerCam.db, config.json) for files "
                    "the archive lacks; default $CHF_REFERENCE")
    ap.add_argument("--fake", action="store_true", help="made-up photos at several properties; no archive needed")
    ap.add_argument("--days", type=int, default=60, help="--fake: days of photos")
    ap.add_argument("--photos", type=Path, help="--fake: a folder of real animal photos with photos.json, shown "
                    "for the made-up sightings (tools/screenshots/demo-photos)")
    ap.add_argument("--now", help="build as if it were this moment (2026-11-20T09:00, in the demo's time zone, or "
                    "with its own offset) instead of the computer's clock: the tests use it so the made-up season "
                    "doesn't change with the day they run. Default: now")
    a = ap.parse_args()
    if a.now:
        try:
            moment = datetime.fromisoformat(a.now)
        except ValueError:
            ap.error(f"--now: {a.now!r} isn't a date and time like 2026-11-20T09:00")
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=Settings(data_dir=a.data_dir, tz=a.tz or DEMO_TZ).zone)
        fclock.pin(moment)
    if a.fake:
        return fake(a)
    if a.archive is None:
        ap.error("--archive is required without --fake")
    data = a.archive / "_analysis" / "data"
    ref_db = find_ref(a, "DeerCam.db")
    if ref_db is None:
        ap.error("DeerCam.db not found in --archive or --reference")
    a.data_dir.mkdir(parents=True, exist_ok=True)
    s = Settings(data_dir=a.data_dir, source=f"local:{a.archive}", lat=a.lat, lon=a.lon,
                 tz=a.tz or Settings().tz, weather_enabled=False)
    if s.db_path.exists():
        sys.exit(f"{s.db_path} exists: remove it first")
    con = db.init(s.db_path)
    # read-only and immutable: never writes to the archive (not even -wal/-shm files)
    ref = sqlite3.connect(f"file:{ref_db}?mode=ro&immutable=1", uri=True)
    ref.row_factory = sqlite3.Row
    now = db.now_local(s.zone)
    point = places.place_of(con, s, 1).point
    sighted_ts = {r[0]: r[1] for r in ref.execute("SELECT image, min(date || 'T' || time) FROM sightings GROUP BY image")}

    # new camera id = the folder of the old camera's photos, as camera_of() derives it for any photo there
    old_to_new = {old: camera_of(img) for old, img in ref.execute(
        "SELECT camera, min(image) FROM sightings GROUP BY camera")}
    cams = {old_to_new.get(old, old): (old, name, clock) for old, (name, clock) in OLD_CAMS.items()}

    with con:
        for cam, (old, name, clock) in cams.items():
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
                    datetime.fromisoformat(p["cam_time"]), cams[cam][2], 0, s.zone).strftime(ISO)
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
            rows.append((pid, r["date"] + "T" + r["time"], old_to_new[r["camera"]], r["label"], r["count"], r["confidence"],
                         r["confidence"], r["id_source"], r["light"], r["moon"]))
        con.executemany("INSERT INTO sightings (photo_id, ts, camera, label, count, confidence, score, id_source, "
                        "light, moon) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        # recorded weather from the DeerCam Open-Meteo cache
        wx = json.loads((data / "weather.json").read_text())["hours"]
        con.executemany(
            "INSERT INTO weather_hourly (point, ts, temp_f, humidity, precip_in, pressure_hpa, cloud_pct, wind_mph, "
            "final) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)",
            [(point, ts, w.get("temperature_2m"), w.get("relative_humidity_2m"), w.get("precipitation"),
              w.get("pressure_msl"), w.get("cloud_cover"), w.get("wind_speed_10m")) for ts, w in wx.items()])
        # the automatic feeder, as configured in DeerCam
        cfg_path = find_ref(a, "config.json")
        cfg = json.loads(cfg_path.read_text()) if cfg_path else {}
        af = cfg.get("auto_feeder") or cfg.get("feeder") or {}
        if af.get("times"):
            con.execute("UPDATE feeders SET enabled = 1, since = ?, times = ?, seconds = ? WHERE property_id = 1",
                        (af.get("since"), json.dumps(af["times"]), af.get("seconds")))
        # made-up forecast weather for the next 8 days: a daily temperature swing and a front midweek
        start = fclock.now(s.zone).replace(tzinfo=None, minute=0, second=0, microsecond=0)
        fc = []
        for i in range(8 * 24):
            h = start + timedelta(hours=i)
            day = i / 24
            temp = 38 + 12 * math.sin((h.hour - 9) / 24 * 2 * math.pi) - (8 if 3 <= day < 5 else 0)
            fc.append((h.strftime("%Y-%m-%dT%H:00"), round(temp, 1), 0.05 if 3 <= day < 3.5 else 0.0,
                       1018 - (10 if 2.5 <= day < 3.5 else 0), 80 if 2.5 <= day < 4 else 20,
                       6 + 6 * (2.5 <= day < 3.5), now))
        con.executemany("INSERT INTO weather_forecast (point, ts, temp_f, precip_in, pressure_hpa, cloud_pct, "
                        "wind_mph, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [(point, *x) for x in fc])

    print(f"{len(photo_ids)} photos, {len(rows)} sightings ({missing} without a photo); grouping visits...",
          file=sys.stderr)
    with con:
        for (ts,) in con.execute("SELECT DISTINCT ts FROM sightings ORDER BY ts").fetchall():
            pipeline.assign_visit(con, datetime.fromisoformat(ts), s, 1)
        # the sightings are DeerCam's, not derived from these (unlabeled) boxes: keep the server from recounting
        # them on start. A recount by hand would empty them; use validate_archive.py to recount an archive run.
        db.set_meta(con, "count_rules", recount.RULES_VERSION)
    selfcheck.save(con, selfcheck.run(con, s))     # the forecast's own check (the server runs it once a day)
    fc = forecast.rebuild(con, s)
    n = con.execute("SELECT count(*) FROM visits").fetchone()[0]
    print(f"{n} visits; forecast {fc['status']} for {sorted(fc['animals'])}", file=sys.stderr)


def find_ref(a, name: str) -> Path | None:
    """An old DeerCam file: from the archive itself, else from the private --reference folder."""
    for d in (a.archive, a.reference):
        if d is not None and (Path(d) / name).is_file():
            return Path(d) / name
    return None


# --------------------------------------------------------------------------- --fake
# (name, lat/lon offset from --lat/--lon or None for the default location, cameras: id -> (name, busyness))
FAKE_PROPS = [
    ("West Fork", (0.0, 0.0), {"water": ("Water hole", 1.0), "trail": ("Trail", 0.5)}),
    ("Clear Creek", (0.02, 0.03), {"creek": ("Creek crossing", 0.7), "meadow": ("Meadow", 0.6)}),
    ("North ridge", (0.01, -0.01), {"ridge": ("Ridge", 0.4)}),
]
# made-up camera spots, as offsets from the demo location (--lat/--lon; by default inside the Gila Wilderness) with
# the way each faces: creek and meadow look at the same crossing
DEMO_PLACES = {"creek": (0.0201, 0.0302, 135), "meadow": (0.02002, 0.03032, 170),
               "water": (0.0012, -0.0011, 40), "trail": (0.0015, -0.0005, 300)}
FAKE_ANIMALS = [("doe", 1.0, (190, 150, 90)), ("buck", 0.35, (120, 90, 60)), ("turkey", 0.3, (60, 60, 70)),
                ("raccoon", 0.25, (110, 110, 110)), ("coyote", 0.08, (170, 140, 110))]


def fake_weather(h: datetime, seed: int) -> tuple:
    """(temp_f, humidity, precip_in, pressure_hpa, cloud_pct, wind_mph): a daily swing plus slow fronts."""
    d = h.toordinal() + h.hour / 24 + seed * 0.37
    front = math.sin(d / 4.3 * 2 * math.pi)
    temp = 42 + 11 * math.sin((h.hour - 9) / 24 * 2 * math.pi) - 9 * front - (h.toordinal() % 365) / 40
    cloud = max(0, min(100, 45 + 50 * front))
    return (round(temp, 1), 70, 0.04 if front > 0.8 else 0.0, round(1016 - 9 * front, 1), round(cloud),
            round(6 + 5 * abs(front), 1))


class DemoPhotos:
    """Real animal photos for the made-up sightings (--photos): photos.json lists each file with its label, whether
    it's an infrared (night) shot, and its animal boxes (x, y, w, h, 0 to 1). Each photo is converted to JPEG once
    and copied wherever it's used, each copy made unique (unique_jpeg)."""

    def __init__(self, folder: Path, cache: Path):
        from PIL import Image
        meta = json.loads((folder / "photos.json").read_text())["photos"]
        cache.mkdir(parents=True, exist_ok=True)
        self.pools: dict = {}
        for m in meta:
            src = cache / (Path(m["file"]).stem + ".jpg")
            Image.open(folder / m["file"]).convert("RGB").save(src, "JPEG", quality=88)
            with Image.open(folder / m["file"]) as im:
                bare = empty_part(im.convert("RGB"), m["boxes"])
            if bare:                       # the photos with no animal: the bare ground beside one
                bsrc = cache / (Path(m["file"]).stem + "-empty.jpg")
                bare.save(bsrc, "JPEG", quality=88)
                self.pools.setdefault((None, bool(m["ir"])), []).append((bsrc, []))
            entry = (src, [tuple(b) for b in m["boxes"]])
            self.pools.setdefault((m["label"], bool(m["ir"])), []).append(entry)
            self.pools.setdefault((m["label"], None), []).append(entry)
        self.turn: dict = {}

    def pick(self, label: str, ir: bool):
        """The next photo of label, by day or night as asked if there is one; None if the folder has no label."""
        key = (label, ir) if (label, ir) in self.pools else (label, None)
        pool = self.pools.get(key)
        if not pool:
            return None
        k = self.turn.get(key, 0)
        self.turn[key] = k + 1
        return pool[k % len(pool)]

    @staticmethod
    def place(src: Path, f: Path, tag: str):
        f.write_bytes(unique_jpeg(src.read_bytes(), tag))


def empty_part(im, boxes, least=0.63):
    """The widest part of a demo photo with no animal in it, in the photo's own shape and size; None if it's too narrow."""
    cur, best = 0.0, (0.0, 0.0)
    for x, x2 in sorted((b[0] - 0.02, b[0] + b[2] + 0.02) for b in boxes) + [(1.0, 1.0)]:
        best = max(best, (x - cur, cur))
        cur = max(cur, x2)
    wide, left = best
    if wide < least:
        return None
    w, h = im.size
    x, y = round(left * w), round(h * (1 - wide))
    return im.crop((x, y, x + int(wide * w), h)).resize((w, h))


def unique_jpeg(data: bytes, tag: str) -> bytes:
    """A JPEG with a comment (COM segment) naming its own file, right after the start marker: the picture is the
    same, but no two demo files hold the same bytes. The server's duplicate check (same SHA-256 = the same photo
    twice, counted once) would otherwise take the reused demo photos for copies, and the demo's counts would
    shrink as its background fingerprinting goes along."""
    assert data[:2] == b"\xff\xd8", "not a JPEG"
    note = ("chforecast demo " + tag).encode()
    return data[:2] + b"\xff\xfe" + (len(note) + 2).to_bytes(2, "big") + note + data[2:]


def fake(a):
    """Made-up photos at several properties. Photos are real (tiny) files under data_dir/photos so the web app can
    show them; serving with PHOTO_SOURCE pointed there queues nothing new."""
    from PIL import Image
    rnd = random.Random(7)
    brnd = random.Random(8)                 # box positions only, so the rest of the demo stays as it was
    photos_dir = a.data_dir / "photos"
    s = Settings(data_dir=a.data_dir, source=f"local:{photos_dir}", lat=a.lat, lon=a.lon, tz=a.tz or DEMO_TZ,
                 weather_enabled=False)
    if s.db_path.exists():
        sys.exit(f"{s.db_path} exists: remove it first")
    con = db.init(s.db_path)
    real = DemoPhotos(a.photos, a.data_dir / "demo-photo-cache") if a.photos else None
    now = db.now_local(s.zone)
    today = fclock.now(s.zone).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    start = (today - timedelta(days=a.days)).replace(hour=0)
    n_photos = n_sight = 0
    with con:
        for i, (pname, off, cams) in enumerate(FAKE_PROPS):
            pid = 1 if i == 0 else None
            loc = (None, None) if off is None else (round(a.lat + off[0], 2), round(a.lon + off[1], 2))
            if pid == 1:
                con.execute("UPDATE properties SET name = ?, lat = ?, lon = ? WHERE property_id = 1", (pname, *loc))
            else:
                pid = con.execute("INSERT INTO properties (name, lat, lon, created_at) VALUES (?, ?, ?, ?)",
                                  (pname, *loc, now)).lastrowid
                con.execute("INSERT OR IGNORE INTO feeders (property_id) VALUES (?)", (pid,))
            pl = places.place_of(con, s, pid)
            rut.apply(con, pid)      # its typical rut date, from its own location
            for cam, (cname, busy) in cams.items():
                con.execute("INSERT INTO cameras (camera, property_id, name, created_at) VALUES (?, ?, ?, ?)",
                            (cam, pid, cname, now))
                if cam in DEMO_PLACES:  # made-up spots for the Cameras card: creek and meadow see one spot
                    dlat, dlon, facing = DEMO_PLACES[cam]
                    con.execute("UPDATE cameras SET lat = ?, lon = ?, facing = ?, fov = 50 WHERE camera = ?",
                                (round(a.lat + dlat, 5), round(a.lon + dlon, 5), facing, cam))
                (photos_dir / cam).mkdir(parents=True, exist_ok=True)
                gaps = {start + timedelta(days=rnd.randrange(a.days)) for _ in range(2)} if cam == "ridge" else set()
                for d in range(a.days + 1):
                    day0 = start + timedelta(days=d)
                    if any(g <= day0 < g + timedelta(days=4) for g in gaps):
                        continue            # card full / battery dead: no camera coverage
                    times = []
                    for _ in range(rnd.randrange(1, 4)):                       # the camera's own heartbeat
                        times.append((day0 + timedelta(minutes=rnd.randrange(1440)), None))
                    for lab, rate, _ in FAKE_ANIMALS:
                        for _ in range(int(rnd.random() < busy * rate) + int(rnd.random() < busy * rate / 2)):
                            hr = rnd.choice([6, 7, 7, 8, 17, 17, 18, 18, 19, 22, 2]) if lab != "turkey" \
                                else rnd.choice([8, 9, 10, 14, 15])
                            t = day0 + timedelta(hours=hr, minutes=rnd.randrange(60))
                            for k in range(rnd.randrange(1, 4)):                # a short burst of photos
                                times.append((t + timedelta(minutes=2 * k), lab))
                    for j, (t, lab) in enumerate(sorted(times, key=lambda x: x[0])):
                        if t > today:
                            continue
                        color = next((c for x, _, c in FAKE_ANIMALS if x == lab), (70, 90, 60))
                        rel = f"{cam}/{t:%Y%m%d_%H%M}_{j}.jpg"
                        f = photos_dir / rel
                        ir = not 6 <= t.hour < 18
                        shown = real.pick(lab, ir) if real else None
                        if shown:
                            real.place(shown[0], f, rel)
                        else:
                            buf = io.BytesIO()
                            Image.new("RGB", (320, 180), color).save(buf, "JPEG", quality=60)
                            f.write_bytes(unique_jpeg(buf.getvalue(), rel))
                        temp = round(fake_weather(t, i)[0] + rnd.uniform(-3, 3))
                        ph = con.execute(
                            "INSERT INTO photos (path, size, status, camera, profile, cam_time, ts, temp_f, ir, persons, "
                            "queued_at, processed_at) VALUES (?, ?, 'done', ?, 'demo', ?, ?, ?, ?, ?, ?, ?)",
                            (rel, f.stat().st_size, cam, t.strftime(ISO), t.strftime(ISO), temp, int(ir),
                             int(lab is None and rnd.random() < 0.03), now, now)).lastrowid
                        n_photos += 1
                        if lab is None:
                            continue
                        n = rnd.choice([1, 1, 1, 2, 3]) if lab in ("doe", "turkey") else 1
                        conf = round(rnd.uniform(0.55, 0.97), 2)
                        src = "manual" if rnd.random() < 0.2 else "model"
                        # one box per animal, where a recount finds them again: at or above MIN_ANIMAL_CONF,
                        # scattered (no repeat detections), too alike in size to count as nested boxes
                        bconf = max(conf, s.min_animal_conf)
                        boxes = [(round(brnd.uniform(0.02, 0.7), 3), round(brnd.uniform(0.05, 0.7), 3),
                                  round(brnd.uniform(0.2, 0.28), 3), round(brnd.uniform(0.2, 0.28), 3))
                                 for _ in range(n)]
                        if shown:
                            # the photo's own boxes and count; sure boxes, so the repeat filter never takes the
                            # same photo shown again for a static object
                            boxes, n, bconf = shown[1], len(shown[1]), max(bconf, 0.95)
                        con.executemany(
                            "INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) "
                            "VALUES (?, 'animal', ?, ?, ?, ?, ?, ?, ?, ?)",
                            [(ph, bconf, *b, lab, conf, src) for b in boxes])
                        con.execute("INSERT INTO sightings (photo_id, ts, camera, label, count, confidence, score, "
                                    "id_source, light, moon) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                    (ph, t.strftime(ISO), cam, lab, n, conf, conf * bconf, src,
                                     astro.light(t, pl.lat, pl.lon, s.zone, ir), astro.moon_phase(t.date())))
                        n_sight += 1
        # weather for every location in use: recorded for the past, made up for the coming 8 days
        points = {}
        for pid, pl in places.places(con, s).items():
            if pl.point:
                points.setdefault(pl.point, pid)
        for pt, seed in points.items():
            h = start
            while h < today:
                con.execute("INSERT INTO weather_hourly (point, ts, temp_f, humidity, precip_in, pressure_hpa, "
                            "cloud_pct, wind_mph, final) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)",
                            (pt, h.strftime("%Y-%m-%dT%H:00"), *fake_weather(h, seed)))
                h += timedelta(hours=1)
            for k in range(8 * 24):
                h = today + timedelta(hours=k)
                w = fake_weather(h, seed)
                way = (300 + 80 * math.sin(k / 30)) % 360        # west to north, turning slowly
                con.execute("INSERT INTO weather_forecast (point, ts, temp_f, precip_in, pressure_hpa, cloud_pct, "
                            "wind_mph, wind_dir, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (pt, h.strftime("%Y-%m-%dT%H:00"), w[0], w[2], w[3], w[4], w[5], way, now))
        # No feeder anywhere: the demo is on public land, where baiting is banned or restricted in most places.
        # Trips to the cameras only.
        # Which camera and what was done ("I was at a camera"); one older-style entry with neither.
        for k, cam, kind, note in ((5, "creek", "card", ""), (19, "meadow", "other", "Changed batteries"),
                                   (33, "water", "card", ""), (47, None, "", "Checked cameras")):
            pid = con.execute("SELECT property_id FROM cameras WHERE camera = ?", (cam,)).fetchone()[0] if cam else 2
            con.execute("INSERT INTO refills (property_id, ts, note, camera, kind) VALUES (?, ?, ?, ?, ?)",
                        (pid, (start + timedelta(days=k, hours=15)).strftime(ISO), note, cam, kind))
    print(f"{n_photos} photos, {n_sight} sightings at {len(FAKE_PROPS)} properties; grouping visits...", file=sys.stderr)
    with con:
        pipeline.regroup_all(con, s)
        db.set_meta(con, "count_rules", recount.RULES_VERSION)    # counted already (a recount changes nothing)
    selfcheck.save(con, selfcheck.run(con, s))     # the forecast's own check (the server runs it once a day)
    fc = forecast.rebuild(con, s)
    n = con.execute("SELECT count(*) FROM visits").fetchone()[0]
    print(f"{n} visits; forecast {fc['status']} for {sorted(fc['animals'])}", file=sys.stderr)


if __name__ == "__main__":
    main()
