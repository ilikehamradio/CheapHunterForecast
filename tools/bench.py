"""Time the server's work on a big database (tools/scale_db.py makes one): ingest, the worker, visits, recount, the
forecast and its self-check, and the main web app and API routes. Each step runs in a process of its own, on a copy
of the database (the one given is never changed), so its peak memory is its own.

    .venv/bin/python tools/bench.py /path/to/scale-data [--only ingest,forecast,api] [--json out.json]

Steps:
  ingest_new    a first listing of every photo into an empty database (queued only)
  poll_again    the same listing again on the full database: what every poll costs
  sd_dump       an SD card dumped weeks late: 1,500 new photos listed, then 300 of them processed by fake models
  regroup       every visit grouped again (a changed visit gap; a camera moved)
  recount       every photo counted again from its stored boxes (a new counting rule)
  forecast      forecast.rebuild: every camera, then each property
  forecast_cam  one camera's forecast, built on first request
  selfcheck     selfcheck.run
  api           the main routes, first call (cold) and the median of 5 more (warm)
"""
from __future__ import annotations

import argparse
import io
import json
import os
import random
import resource
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

STEPS = ["ingest_new", "poll_again", "sd_dump", "regroup", "recount", "forecast", "forecast_cam", "selfcheck", "api"]
API = [("cameras", "/api/v1/cameras"), ("properties", "/api/v1/properties"), ("status", "/api/v1/status"),
       ("camera-views", "/api/v1/camera-views"), ("forecast", "/api/v1/forecast?days=8"),
       ("visits", "/api/v1/visits"), ("visits 2 weeks", "/api/v1/visits?from={d14}"),
       ("sightings", "/api/v1/sightings"), ("season", "/web/api/season"),
       ("season 1 property", "/web/api/season?properties=2"), ("config", "/web/api/config"),
       ("settings", "/web/api/admin/settings"), ("folders", "/web/api/admin/folders"),
       ("corrections", "/api/v1/corrections"), ("refills", "/api/v1/refills"),
       ("photo info", "/web/api/photos/{pid}/info")]


class Clock:
    """Wall and CPU seconds since it was made (CPU: this process, all threads). CPU time hardly moves when other
    work shares the machine, so before and after compare on it."""

    def __init__(self):
        self.wall, self.cpu = time.perf_counter(), time.process_time()

    def lap(self) -> tuple[float, float]:
        return time.perf_counter() - self.wall, time.process_time() - self.cpu


def rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def copy_db(src: Path, dst_dir: Path) -> Path:
    dst_dir.mkdir(parents=True, exist_ok=True)
    a = sqlite3.connect(src)
    b = sqlite3.connect(dst_dir / "forecast.db")
    a.backup(b)
    a.close()
    b.close()
    return dst_dir


class Listing:
    """A photo source that lists the given entries; read() makes a small JPEG with the photo's time in EXIF."""

    def __init__(self, entries, times=None):
        from chforecast.sources import _filter
        self.entries = _filter(entries)
        self.times = times or {}

    def describe(self):
        return "bench"

    def list(self):
        return list(self.entries)

    def read(self, path):
        from PIL import Image
        im = Image.new("RGB", (320, 180), (90, 120, 60))
        ex = Image.Exif()
        ex[306] = self.times[path].strftime("%Y:%m:%d %H:%M:%S")
        buf = io.BytesIO()
        im.save(buf, "JPEG", exif=ex)
        return buf.getvalue()


class Detector:
    def detect(self, im):
        from chforecast.models import Det
        return [Det("animal", 0.9, (0.2, 0.2, 0.3, 0.3))]


class Classifier:
    def classify(self, crop):
        return "doe", 0.8, "model"


def done(t: Clock) -> dict:
    wall, cpu = t.lap()
    return {"seconds": round(wall, 2), "cpu_seconds": round(cpu, 2)}


def run_step(step: str, data: Path, work: Path) -> dict:
    from scale_db import settings_for
    from chforecast import db
    s0 = settings_for(data)
    out: dict = {}
    if step == "ingest_new":
        from chforecast import pipeline
        src = sqlite3.connect(s0.db_path)
        from chforecast.sources import Entry
        entries = [Entry(p, n) for p, n in src.execute("SELECT path, size FROM photos")]
        src.close()
        s = settings_for(work)
        con = db.init(s.db_path)
        t = Clock()
        n = pipeline.ingest(con, Listing(entries), s)
        out.update(**done(t), queued=n)
        return out
    s = settings_for(copy_db(s0.db_path, work))
    t = Clock()
    db.init(s.db_path).close()            # as the server does at start: a newer version's indexes are made here
    out["start_seconds"] = round(t.lap()[0], 2)
    con = db.connect(s.db_path)
    if step == "poll_again":
        from chforecast import pipeline
        from chforecast.sources import Entry
        entries = [Entry(p, n) for p, n in con.execute("SELECT path, size FROM photos")]
        t = Clock()
        n = pipeline.ingest(con, Listing(entries), s)
        out.update(**done(t), queued=n)
    elif step == "sd_dump":
        from chforecast import pipeline
        from chforecast.sources import Entry
        entries = [Entry(p, n) for p, n in con.execute("SELECT path, size FROM photos")]
        cam = con.execute("SELECT camera FROM cameras ORDER BY camera LIMIT 1 OFFSET 1").fetchone()[0]
        rnd = random.Random(5)
        t0 = datetime.now().replace(microsecond=0) - timedelta(days=40)
        times = {}
        for i in range(1500):                 # five weeks of a busy camera, read all at once
            t0 += timedelta(seconds=rnd.choice([5, 10, 30, 600, 3600, 7200]))
            p = f"{cam}/DCIM/101MEDIA/late_{i:05d}.JPG"
            times[p] = t0
            entries.append(Entry(p, 1000 + i))
        src = Listing(entries, times)
        t = Clock()
        n = pipeline.ingest(con, src, s)
        wall, cpu = t.lap()
        out.update(list_seconds=wall, list_cpu_seconds=cpu, queued=n)
        t, k = Clock(), 0
        while k < 300 and pipeline.process_one(con, src, Detector(), Classifier(), s):
            k += 1
        dt, dc = t.lap()
        out.update(processed=k, ms_per_photo=round(1000 * dt / max(1, k), 1), cpu_ms_per_photo=round(1000 * dc / max(1, k), 1),
                   seconds=out["list_seconds"] + dt, cpu_seconds=out["list_cpu_seconds"] + dc)
    elif step == "regroup":
        from chforecast import pipeline
        t = Clock()
        with con:
            pipeline.regroup_all(con, s)
        out.update(**done(t),
                   visits=con.execute("SELECT count(*) FROM visits").fetchone()[0])
    elif step == "recount":
        from chforecast import recount
        t = Clock()
        st = recount.recount(con, s)
        out.update(**done(t), stats=st if isinstance(st, dict) else None)
    elif step == "forecast":
        from chforecast import forecast
        t = Clock()
        fc = forecast.rebuild(con, s)
        out.update(**done(t), status=fc.get("status"), animals=sorted(fc.get("animals", {})))
    elif step == "forecast_cam":
        from chforecast import forecast
        cam = con.execute("SELECT camera FROM cameras ORDER BY camera LIMIT 1").fetchone()[0]
        t = Clock()
        forecast.build(con, s, [cam])
        out.update(**done(t))
    elif step == "selfcheck":
        from chforecast import selfcheck
        t = Clock()
        m = selfcheck.run(con, s)
        out.update(**done(t), groups=sorted((m or {}).get("groups", {}) or {}))
    elif step == "api":
        out.update(api(con, s))
    con.close()
    return out


def api(con, s) -> dict:
    import logging
    logging.disable(logging.WARNING)
    from fastapi.testclient import TestClient
    from chforecast.api import create_app
    from chforecast.service import Service
    d14 = (datetime.now() - timedelta(days=14)).date().isoformat()
    pid = con.execute("SELECT photo_id FROM photos WHERE status = 'done' ORDER BY ts DESC LIMIT 1").fetchone()[0]
    svc = Service(s, detector=Detector(), classifier=Classifier(), source=Listing([]))
    c = TestClient(create_app(svc))
    h = {"Authorization": "Bearer " + s.api_token, "Accept-Encoding": "gzip"}
    res = {}
    for name, url in API:
        url = url.format(d14=d14, pid=pid)
        times, cpus, size = [], [], 0
        for _ in range(6):
            t = Clock()
            r = c.get(url, headers=h)
            wall, cpu = t.lap()
            times.append(wall)
            cpus.append(cpu)
            size = len(r.content)
            if r.status_code != 200:
                res[name] = {"error": r.status_code}
                break
        else:
            res[name] = {"cold_ms": round(times[0] * 1000, 1), "warm_ms": round(statistics.median(times[1:]) * 1000, 1),
                         "cold_cpu_ms": round(cpus[0] * 1000, 1),
                         "warm_cpu_ms": round(statistics.median(cpus[1:]) * 1000, 1), "kb": round(size / 1024, 1)}
    return {"routes": res}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("data_dir", type=Path)
    ap.add_argument("--only", help="comma-separated steps: " + ", ".join(STEPS))
    ap.add_argument("--json", type=Path, help="also write the results here")
    ap.add_argument("--step", help=argparse.SUPPRESS)
    ap.add_argument("--work", type=Path, help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.step:
        r = run_step(a.step, a.data_dir, a.work)
        r["peak_mb"] = round(rss_mb())
        print(json.dumps(r, default=str))
        return
    steps = a.only.split(",") if a.only else STEPS
    results = {}
    for step in steps:
        work = Path(tempfile.mkdtemp(prefix=f"bench-{step}-", dir=a.data_dir.parent))
        try:
            p = subprocess.run([sys.executable, __file__, str(a.data_dir), "--step", step, "--work", str(work)],
                               capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if p.returncode:
            print(f"{step}: failed\n{p.stderr[-2000:]}", file=sys.stderr)
            continue
        r = json.loads(p.stdout.strip().splitlines()[-1])
        results[step] = r
        if step == "api":
            print(f"api (peak {r['peak_mb']} MB):")
            for name, v in r["routes"].items():
                print(f"  {name:20s} " + (f"cold {v['cold_ms']:8.1f} ms (cpu {v['cold_cpu_ms']:8.1f})  "
                                          f"warm {v['warm_ms']:8.1f} ms (cpu {v['warm_cpu_ms']:8.1f})  {v['kb']:8.1f} KB"
                                          if "cold_ms" in v else f"error {v['error']}"))
        else:
            extra = {k: v for k, v in r.items() if k not in ("seconds", "cpu_seconds", "peak_mb")}
            print(f"{step:13s} {r['seconds']:8.2f} s (cpu {r['cpu_seconds']:8.2f})  peak {r['peak_mb']:5d} MB  "
                  f"{json.dumps(extra, default=str)}")
        sys.stdout.flush()
    if a.json:
        a.json.write_text(json.dumps(results, indent=1, default=str))


if __name__ == "__main__":
    main()
