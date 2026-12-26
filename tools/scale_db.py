"""Build a big made-up forecast.db for performance work: 100,000 to 300,000 photos from 30 cameras, with the mess
real servers see. Makes no network requests and writes no photo files (the web app shows a placeholder for each
photo): only the database, so 300,000 photos take a minute or two.

    .venv/bin/python tools/scale_db.py /path/to/scale-data --photos 300000 [--cameras 30] [--days 365]

What's in it (all made up, at the demo location in the Gila Wilderness):
- busy cameras at water (many bursts), plain trail cameras, motion-only cameras (mostly empty frames: wind and
  grass), sparse cameras (a few photos a week, with dead weeks: battery or a full card);
- most cameras are read off SD cards: their photos arrive in batches weeks after they were taken (queued_at and
  processed_at), and the newest weeks of some of them haven't arrived yet; the rest are cellular (minutes late);
- one property with its own location, one without (it borrows the server's), and one without any location at all
  when --no-server-location is given; a third of the cameras have no location of their own;
- a few photos that failed (no time in them), copies of the same card read twice ('duplicate'), people at the
  cameras, and the owner's trips to them.

Visits are grouped with the server's own code (pipeline.regroup_all). --no-forecast skips the self-check and the
forecast at the end. tools/bench.py times the server's work on the result.
"""
from __future__ import annotations

import argparse
import math
import random
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from chforecast import astro, db, forecast, pipeline, places, recount, selfcheck  # noqa: E402
from chforecast.config import Settings  # noqa: E402

DEMO_LAT, DEMO_LON, DEMO_TZ = 33.30, -108.45, "America/Denver"
ISO = "%Y-%m-%dT%H:%M:%S"
# kind: (share of the photos per camera, chance a trigger is empty, burst length range)
KINDS = {"water": (3.0, 0.10, (2, 6)), "trail": (1.0, 0.30, (1, 4)), "motion": (2.0, 0.80, (1, 3)),
         "sparse": (0.12, 0.30, (1, 3))}
MIX = ["water"] * 6 + ["trail"] * 12 + ["motion"] * 6 + ["sparse"] * 6
ANIMALS = [("doe", 1.0), ("buck", 0.35), ("turkey", 0.3), ("raccoon", 0.25), ("coyote", 0.08), ("hog", 0.06),
           ("fawn", 0.1), ("deer", 0.15), ("bear", 0.02), ("bobcat", 0.02)]
PROPS = [("West Fork", None), ("Clear Creek", (0.02, 0.03)), ("North ridge", None), ("Back forty", (-0.03, 0.02))]


def settings_for(data_dir: Path, server_location: bool = True) -> Settings:
    return Settings(data_dir=data_dir, source=f"local:{data_dir / 'photos'}",
                    lat=DEMO_LAT if server_location else None, lon=DEMO_LON if server_location else None,
                    tz=DEMO_TZ, weather_enabled=False, api_token="bench-token")


def fake_weather(h: datetime, seed: int) -> tuple:
    d = h.toordinal() + h.hour / 24 + seed * 0.37
    front = math.sin(d / 4.3 * 2 * math.pi)
    temp = 42 + 11 * math.sin((h.hour - 9) / 24 * 2 * math.pi) - 9 * front
    return (round(temp, 1), 70, 0.04 if front > 0.8 else 0.0, round(1016 - 9 * front, 1),
            round(max(0, min(100, 45 + 50 * front))), round(6 + 5 * abs(front), 1))


def cameras(n: int, rnd: random.Random) -> list[dict]:
    out = []
    for i in range(n):
        kind = MIX[i % len(MIX)]
        out.append({"camera": f"cam{i + 1:02d}_{kind}", "kind": kind, "prop": i % len(PROPS),
                    "sd": i % 3 != 0,                       # two in three are read off SD cards, weeks late
                    "lat": None if i % 3 == 2 else round(DEMO_LAT + rnd.uniform(-0.03, 0.03), 4),
                    "lon": None if i % 3 == 2 else round(DEMO_LON + rnd.uniform(-0.03, 0.03), 4)})
    return out


def build(data_dir: Path, photos: int = 100_000, n_cams: int = 30, days: int = 365, seed: int = 11,
          server_location: bool = True, visits: bool = True, fc: bool = True, log=print) -> Settings:
    rnd = random.Random(seed)
    data_dir.mkdir(parents=True, exist_ok=True)
    s = settings_for(data_dir, server_location)
    if s.db_path.exists():
        sys.exit(f"{s.db_path} exists: remove it first")
    con = db.init(s.db_path)
    t0 = time.perf_counter()
    today = datetime.now(s.zone).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    start = (today - timedelta(days=days)).replace(hour=0)
    now = db.now_local(s.zone)
    cams = cameras(n_cams, rnd)
    weight = {c["camera"]: KINDS[c["kind"]][0] for c in cams}
    total_w = sum(weight.values())
    with con:
        for i, (name, off) in enumerate(PROPS):
            loc = (None, None)
            if off is not None:
                loc = (round(DEMO_LAT + off[0], 2), round(DEMO_LON + off[1], 2))
            if i == 0:
                con.execute("UPDATE properties SET name = ?, lat = ?, lon = ? WHERE property_id = 1", (name, *loc))
            else:
                con.execute("INSERT INTO properties (property_id, name, lat, lon, created_at) VALUES (?, ?, ?, ?, ?)",
                            (i + 1, name, *loc, now))
                con.execute("INSERT OR IGNORE INTO feeders (property_id) VALUES (?)", (i + 1,))
        for c in cams:
            con.execute("INSERT INTO cameras (camera, property_id, name, lat, lon, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (c["camera"], c["prop"] + 1, c["camera"].replace("_", " ").title(), c["lat"], c["lon"], now))
    pls = places.places(con, s)
    animals, aw = [a for a, _ in ANIMALS], [w for _, w in ANIMALS]
    n_ph = n_sight = 0
    for c in cams:
        share, empty, (b_lo, b_hi) = KINDS[c["kind"]]
        want = int(photos * weight[c["camera"]] / total_w)
        # dead stretches: a battery or a full card (sparse cameras: several), and SD dumps every 2 to 5 weeks
        dead = [start + timedelta(days=rnd.randrange(days)) for _ in range(6 if c["kind"] == "sparse" else 1)]
        dead_len = timedelta(days=rnd.randint(5, 21))
        dumps, d = [], start
        while d < today:
            d += timedelta(days=rnd.randint(14, 35))
            dumps.append(min(d, today))
        if c["sd"] and rnd.random() < 0.5:
            dumps[-1] = today - timedelta(days=rnd.randint(8, 25))   # the newest card isn't pulled yet
        pl = pls[c["prop"] + 1]
        times: list[tuple[datetime, str | None]] = []
        while len(times) < want:
            day = start + timedelta(days=rnd.randrange(days))
            if any(x <= day < x + dead_len for x in dead):
                continue
            lab = None if rnd.random() < empty else rnd.choices(animals, aw)[0]
            if lab is None:
                hr = rnd.choice(range(8, 18)) if c["kind"] == "motion" else rnd.randrange(24)
            elif lab == "turkey":
                hr = rnd.choice([8, 9, 10, 14, 15])
            else:
                hr = rnd.choice([5, 6, 7, 7, 8, 16, 17, 17, 18, 18, 19, 21, 23, 2])
            t = day + timedelta(hours=hr, minutes=rnd.randrange(60), seconds=rnd.randrange(60))
            for k in range(rnd.randint(b_lo, b_hi)):
                times.append((t + timedelta(seconds=(5 if c["kind"] == "water" else 30) * k), lab))
        times.sort(key=lambda x: x[0])
        prows, drows, srows = [], [], []
        for j, (t, lab) in enumerate(times):
            if t > today:
                continue
            if c["sd"]:
                when = next((x for x in dumps if x >= t), None)
                if when is None:
                    continue                           # still on the card
                got = when + timedelta(hours=rnd.randint(9, 18))
            else:
                got = t + timedelta(minutes=rnd.randint(1, 20))
            got_s = min(got, today).strftime(ISO)
            ts = t.strftime(ISO)
            rel = f"{c['camera']}/DCIM/100MEDIA/{t:%Y%m%d_%H%M%S}_{j:05d}.JPG"
            ir = int(not 6 <= t.hour < 18)
            status, cam_time, error = "done", ts, None
            r = rnd.random()
            if r < 0.003:
                status, cam_time, ts, error = "error", None, None, "ValueError('no time in EXIF or file name')"
            elif r < 0.013:
                status = "duplicate"
            persons = int(lab is None and rnd.random() < 0.01)
            pid = n_ph + len(prows) + 1
            prows.append((pid, rel, rnd.randint(300_000, 2_500_000), status, c["camera"], "demo", cam_time, ts,
                          round(fake_weather(t, 0)[0] + rnd.uniform(-4, 4)) if status == "done" else None,
                          ir, persons, got_s, None if status == "error" else got_s, error,
                          3 if status == "error" else 0))
            if status != "done":
                continue
            if persons:
                drows.append((pid, "person", 0.9, 0.5, 0.2, 0.2, 0.6, None, None, None))
            if lab is None:
                if rnd.random() < 0.2:                 # a weak box on grass: under the animal threshold
                    drows.append((pid, "animal", round(rnd.uniform(0.1, 0.5), 2), 0.4, 0.4, 0.2, 0.2, None, None,
                                  None))
                continue
            n = rnd.choice([1, 1, 1, 2, 3]) if lab in ("doe", "turkey", "hog") else 1
            conf = round(rnd.uniform(0.55, 0.97), 2)
            src = "manual" if rnd.random() < 0.05 else "model"
            for _ in range(n):
                drows.append((pid, "animal", max(conf, s.min_animal_conf), round(rnd.uniform(0.02, 0.7), 3),
                              round(rnd.uniform(0.05, 0.7), 3), round(rnd.uniform(0.2, 0.28), 3),
                              round(rnd.uniform(0.2, 0.28), 3), lab, conf, src))
            srows.append((pid, ts, c["camera"], lab, n, conf, conf * max(conf, s.min_animal_conf), src,
                          astro.light(t, pl.lat, pl.lon, s.zone, ir) if pl.has_location else "Unknown",
                          astro.moon_phase(t.date())))
        with con:
            con.executemany("INSERT INTO photos (photo_id, path, size, status, camera, profile, cam_time, ts, temp_f, "
                            "ir, persons, queued_at, processed_at, error, attempts) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", prows)
            con.executemany("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", drows)
            con.executemany("INSERT INTO sightings (photo_id, ts, camera, label, count, confidence, score, id_source, "
                            "light, moon) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", srows)
        n_ph += len(prows)
        n_sight += len(srows)
    with con:
        points = {pl.point for pl in places.places(con, s).values() if pl.point}
        for k, pt in enumerate(sorted(points)):
            rows, h = [], start
            while h < today:
                rows.append((pt, h.strftime("%Y-%m-%dT%H:00"), *fake_weather(h, k)))
                h += timedelta(hours=1)
            con.executemany("INSERT INTO weather_hourly (point, ts, temp_f, humidity, precip_in, pressure_hpa, "
                            "cloud_pct, wind_mph, final) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)", rows)
            fcr = []
            for i in range(16 * 24):
                h = today + timedelta(hours=i)
                w = fake_weather(h, k)
                fcr.append((pt, h.strftime("%Y-%m-%dT%H:00"), w[0], w[2], w[3], w[4], w[5], now))
            con.executemany("INSERT INTO weather_forecast (point, ts, temp_f, precip_in, pressure_hpa, cloud_pct, "
                            "wind_mph, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", fcr)
        for k in range(0, days, 9):                    # the owner's trips to the cameras
            c = cams[k % len(cams)]
            con.execute("INSERT INTO refills (property_id, ts, note, camera, kind) VALUES (?, ?, '', ?, ?)",
                        (c["prop"] + 1, (start + timedelta(days=k, hours=15)).strftime(ISO), c["camera"],
                         "card" if c["sd"] else "check"))
        db.set_meta(con, "count_rules", recount.RULES_VERSION)
    log(f"{n_ph} photos, {n_sight} sightings from {len(cams)} cameras in {time.perf_counter() - t0:.0f} s")
    if visits:
        t1 = time.perf_counter()
        with con:
            pipeline.regroup_all(con, s)
        nv = con.execute("SELECT count(*) FROM visits").fetchone()[0]
        log(f"{nv} visits grouped in {time.perf_counter() - t1:.1f} s")
    con.execute("ANALYZE")
    if fc:
        t1 = time.perf_counter()
        selfcheck.save(con, selfcheck.run(con, s))
        out = forecast.rebuild(con, s)
        log(f"self-check and forecast in {time.perf_counter() - t1:.0f} s: {out['status']}")
    con.close()
    return s


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("data_dir", type=Path)
    ap.add_argument("--photos", type=int, default=100_000)
    ap.add_argument("--cameras", type=int, default=30)
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--no-server-location", action="store_true",
                    help="no LAT/LON for the server: properties without their own location have none at all")
    ap.add_argument("--no-visits", action="store_true", help="skip grouping visits")
    ap.add_argument("--no-forecast", action="store_true", help="skip the self-check and forecast")
    a = ap.parse_args()
    build(a.data_dir, a.photos, a.cameras, a.days, a.seed, not a.no_server_location, not a.no_visits,
          not a.no_forecast, log=lambda m: print(m, file=sys.stderr))


if __name__ == "__main__":
    main()
