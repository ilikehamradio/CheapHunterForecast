"""Validate the server pipeline against an archive processed by the older DeerCam pipeline (HANDOFF step 6).

Runs the real pipeline (photo source -> detector -> crops -> embedder -> classifier -> visits -> forecast) into a
data dir of its own, then compares the results with the DeerCam database. Reads the archive only: DeerCam.db is
opened read-only and immutable, and nothing is ever written next to it.

    # 1. a fresh data dir: cameras and their clocks, the property location, the archive's stored weather
    .venv/bin/python tools/validate_archive.py prepare DATA --camera main=always_dst --camera trail=local \\
        --lat 33.30 --lon -108.45 --weather ARCHIVE/_analysis/data/weather.json \\
        --forecast-weather ARCHIVE/_analysis/data/forecast.json --deercam-config ARCHIVE/_analysis/config.json
    # 2. the pipeline itself, with no network (weather comes from step 1). It classifies every animal box from
    #    --floor up, so step 3 can try any MIN_ANIMAL_CONF >= floor (containment works on stored boxes anyway)
    .venv/bin/python tools/validate_archive.py run DATA --source local:ARCHIVE --models MODELS_DIR
    # 3. compare with DeerCam (camera ids that changed: --camera-map OLD=NEW)
    .venv/bin/python tools/validate_archive.py compare DATA --deercam-db ARCHIVE/DeerCam.db \\
        --camera-map feed=main --conf 0.5 --contain 0.9 [--sweep] [--json out.json]
    # 4. contact sheets of photos where the two disagree, for a look by eye (written under OUT only)
    .venv/bin/python tools/validate_archive.py sheets DATA --deercam-db ARCHIVE/DeerCam.db --source local:ARCHIVE \\
        --conf 0.5 --out /some/dir

Every step takes --tz, the cameras' time zone (default: the server's default zone). ARCHIVE is wherever the archive
or a private copy of it lives, outside any repo; nothing here reads a fixed path.

compare re-derives sightings and visits from the stored detections in an in-memory copy of forecast.db (the data
dir is not changed), with the same code the worker uses (pipeline.labeled_from_rows, pipeline.add_sightings,
models.suppress_contained). The repeat-detection filter (repeats.py) and the "none" override (models.counted_label)
are on unless --repeat off / --none-override off; sheets --group repeat draws the photos with repeat boxes (cyan).
The reference side is the same copy with DeerCam's sightings put in place of the server's, so visits, season
stats and the forecast differ only by what the detector and classifier saw.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from chforecast import db, forecast, models, pipeline, places, repeats  # noqa: E402
from chforecast.config import Settings  # noqa: E402
from chforecast.models import DEER  # noqa: E402

ISO = "%Y-%m-%dT%H:%M:%S"
SEASON = {"deer_all": DEER, "buck": ("buck",), "doe": ("doe",)}


def settings(a, data_dir: Path | None = None) -> Settings:
    return Settings(data_dir=data_dir or a.data_dir, tz=a.tz, weather_enabled=False,
                    visit_gap_minutes=a.visit_gap)


# --------------------------------------------------------------------------- prepare
def load_weather(path: Path) -> dict:
    """An Open-Meteo hourly cache: {"hours": {"YYYY-MM-DDTHH:00": {"temperature_2m": ..., ...}}}."""
    return json.loads(path.read_text())["hours"]


def cmd_prepare(a):
    s = settings(a)
    if s.db_path.exists():
        sys.exit(f"{s.db_path} exists: use a fresh data dir")
    a.data_dir.mkdir(parents=True, exist_ok=True)
    con = db.init(s.db_path)
    now = db.now_local(s.zone)
    with con:
        if a.lat is not None and a.lon is not None:
            con.execute("UPDATE properties SET lat = ?, lon = ? WHERE property_id = 1", (a.lat, a.lon))
        for spec in a.camera:
            cam, _, clock = spec.partition("=")
            if clock not in ("local", "always_dst", "always_std"):
                sys.exit(f"--camera {spec}: clock must be local, always_dst or always_std")
            con.execute("INSERT INTO cameras (camera, name, clock, created_at) VALUES (?, ?, ?, ?)",
                        (cam, cam, clock, now))
        point = places.place_of(con, s, 1).point
        if (a.weather or a.forecast_weather) and not point:
            sys.exit("--weather needs --lat and --lon")
        if a.weather:
            con.executemany(
                "INSERT INTO weather_hourly (point, ts, temp_f, humidity, precip_in, pressure_hpa, cloud_pct, "
                "wind_mph, final) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)",
                [(point, ts, w.get("temperature_2m"), w.get("relative_humidity_2m"), w.get("precipitation"),
                  w.get("pressure_msl"), w.get("cloud_cover"), w.get("wind_speed_10m"))
                 for ts, w in load_weather(a.weather).items()])
        if a.forecast_weather:
            con.executemany(
                "INSERT INTO weather_forecast (point, ts, temp_f, precip_in, pressure_hpa, cloud_pct, wind_mph, "
                "fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(point, ts, w.get("temperature_2m"), w.get("precipitation"), w.get("pressure_msl"),
                  w.get("cloud_cover"), w.get("wind_speed_10m"), now)
                 for ts, w in load_weather(a.forecast_weather).items()])
        if a.deercam_config:
            cfg = json.loads(a.deercam_config.read_text())
            af = cfg.get("auto_feeder") or {}
            if af.get("times"):
                con.execute("UPDATE feeders SET enabled = 1, since = ?, times = ?, seconds = ? WHERE property_id = 1",
                            (af.get("since"), json.dumps(af["times"]), af.get("seconds")))
    print(f"prepared {s.db_path}", file=sys.stderr)


# --------------------------------------------------------------------------- run
def cmd_run(a):
    from chforecast.service import Service
    s = settings(a)
    if not s.db_path.exists():
        sys.exit(f"no {s.db_path}: run prepare first")
    s.source, s.models_dir, s.min_animal_conf = a.source, a.models, a.floor
    det, cls = models.load(a.models)
    if det is None:
        sys.exit(f"no megadetector.onnx in {a.models}")
    svc = Service(s, detector=det, classifier=cls)
    t0 = time.monotonic()
    svc.poll_once()
    t1 = time.monotonic()
    n = svc.work_once()                     # drains the queue, then rebuilds the forecast
    t2 = time.monotonic()
    con = svc.reader()
    crops = con.execute("SELECT count(*) FROM detections WHERE label IS NOT NULL").fetchone()[0]
    info = {"photos_processed": n, "queue": pipeline.queue_counts(con), "crops_classified": crops,
            "ingest_s": round(t1 - t0, 1), "process_and_forecast_s": round(t2 - t1, 1),
            "s_per_photo": round((t2 - t1) / max(1, n), 3), "floor": a.floor,
            "finished_at": db.now_local(s.zone)}
    db.set_meta(con, "validate_run", json.dumps(info))
    con.commit()
    print(json.dumps(info, indent=2))


# --------------------------------------------------------------------------- derive and compare
def memory_copy(path: Path) -> sqlite3.Connection:
    src = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    mem = sqlite3.connect(":memory:")
    src.backup(mem)
    src.close()
    mem.row_factory = sqlite3.Row
    with mem:
        db._migrate_2_to_3(mem)         # a run from before schema 3: add the columns the counting reads
    return mem


def derive(con, s: Settings, conf: float, contain: float | None) -> int:
    """Rebuild sightings and visits from stored detections at MIN_ANIMAL_CONF = conf, with containment
    suppression at contain (None: off), the way the server counts them (pipeline.labeled_from_rows: repeat flags
    and the "none" override included). Returns how many counted animal boxes containment dropped."""
    dropped = 0
    s = replace(s, min_animal_conf=conf)
    dets = defaultdict(list)
    for r in con.execute("SELECT * FROM detections ORDER BY det_id"):
        dets[r["photo_id"]].append(r)
    with con:
        con.execute("DELETE FROM sightings")
        con.execute("DELETE FROM visits")
        for p in con.execute("SELECT photo_id, ts, camera, ir FROM photos WHERE status = 'done' AND ts IS NOT NULL "
                             "ORDER BY ts").fetchall():
            rows = dets.get(p["photo_id"], [])
            if any(r["cat"] == "animal" and r["conf"] >= conf and r["label"] is None for r in rows):
                raise SystemExit(f"a box at conf >= {conf} has no label: --conf is below the run's floor")
            labeled = pipeline.labeled_from_rows(rows, s)
            dropped += len(pipeline.counted(labeled, None)) - len(pipeline.counted(labeled, contain))
            pipeline.add_sightings(con, p["photo_id"], datetime.strptime(p["ts"], ISO), p["camera"],
                                   bool(p["ir"]), labeled, s, contain)
    return dropped


def apply_rules(base, s: Settings, a) -> dict:
    """Set the repeat flags (repeats.find) on the in-memory copy, or clear them (--repeat off), and turn the "none"
    override off if asked (--none-override off: the copy forgets the runner-up labels). Returns what was done, for
    the report. A run from before schema 3 has no runner-up labels: run `chforecast recount` on a copy of its data
    dir, then `run` again to reprocess the photos it queues."""
    with base:
        base.execute("UPDATE detections SET flag = NULL")
        marked = repeats.find(base, s) if a.repeat else set()
        base.executemany("UPDATE detections SET flag = ? WHERE det_id = ?", [(repeats.FLAG, d) for d in marked])
    missing_alt = base.execute("SELECT count(*) FROM detections WHERE label = 'none' AND label_source = 'model' "
                               "AND alt_label IS NULL AND conf >= ?", (models.NONE_OVERRIDE_CONF,)).fetchone()[0]
    if not a.none_override:                 # without a runner-up, models.counted_label keeps "none"
        with base:
            base.execute("UPDATE detections SET alt_label = NULL, alt_prob = NULL WHERE label = 'none'")
    return {"repeat_marked": len(marked), "none_override": a.none_override,
            "none_boxes_without_runner_up": missing_alt}


def read_deercam(path: Path, camera_map: dict) -> dict:
    """DeerCam's sightings per photo path: {path: {"ts", "camera", "labels": Counter, "rows": [...]}}."""
    ref = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    ref.row_factory = sqlite3.Row
    out = {}
    for r in ref.execute("SELECT * FROM sightings ORDER BY sighting_id"):
        e = out.setdefault(r["image"], {"ts": f"{r['date']}T{r['time']}", "camera": camera_map.get(r["camera"],
                                        r["camera"]), "labels": Counter(), "rows": []})
        e["labels"][r["label"]] += r["count"]
        e["rows"].append(dict(r))
    visits = ref.execute("SELECT count(*) FROM visits").fetchone()[0]
    ref.close()
    return {"photos": out, "visits": visits}


def substitute(con, s: Settings, ref: dict) -> int:
    """Put DeerCam's sightings in place of the server's (matched by photo path) and regroup visits. Returns how
    many DeerCam photos had no match."""
    ids = {r["path"]: r["photo_id"] for r in con.execute("SELECT path, photo_id FROM photos WHERE status = 'done'")}
    missing = 0
    with con:
        con.execute("DELETE FROM sightings")
        con.execute("DELETE FROM visits")
        rows = []
        for path, e in ref["photos"].items():
            pid = ids.get(path)
            if pid is None:
                missing += 1
                continue
            for r in e["rows"]:
                rows.append((pid, e["ts"], e["camera"], r["label"], r["count"], r["confidence"], r["confidence"],
                             r["id_source"], r["light"], r["moon"]))
        con.executemany("INSERT INTO sightings (photo_id, ts, camera, label, count, confidence, score, id_source, "
                        "light, moon) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        pipeline.regroup_all(con, s)
    return missing


def species_visits(sightings, labs, gap: timedelta) -> list[datetime]:
    """Visit start times of one animal group (any camera), the same rule as the season table."""
    starts, last = [], None
    for t in sorted(datetime.strptime(r["ts"], ISO) for r in sightings if r["label"] in labs):
        if last is None or t - last > gap:
            starts.append(t)
        last = t
    return starts


def summarize(con, s: Settings, with_forecast: bool) -> dict:
    gap = timedelta(minutes=s.visit_gap_minutes)
    sight = con.execute("SELECT s.photo_id, p.path, s.ts, s.label, s.count FROM sightings s "
                        "JOIN photos p USING (photo_id)").fetchall()
    per_photo = defaultdict(Counter)
    for r in sight:
        per_photo[r["path"]][r["label"]] += r["count"]
    labels = sorted({r["label"] for r in sight})
    out = {"visits": con.execute("SELECT count(*) FROM visits").fetchone()[0],
           "photos_with_animals": sum(1 for c in per_photo.values() if any(k != "none" for k in c)),
           "per_photo": per_photo,
           "class_photos": {lab: sum(1 for c in per_photo.values() if c.get(lab)) for lab in labels},
           "class_animals": {lab: sum(c.get(lab, 0) for c in per_photo.values()) for lab in labels},
           "species_visits": {lab: len(species_visits(sight, (lab,), gap)) for lab in labels},
           "season": {}}
    for g, labs in SEASON.items():
        st = species_visits(sight, labs, gap)
        out["season"][g] = [len(st), len({t.date() for t in st})]
    if with_forecast:
        fc = forecast.build(con, s)
        out["forecast"] = {"status": fc.get("status"), "animals": {
            g: {"n_visits": v["n_visits"], "usual": v["usual"], "windows": v["windows"],
                "hours": [h["p"] for h in v["hours"]]} for g, v in fc.get("animals", {}).items()}}
    return out


def photo_agreement(mine: dict, ref: dict, paths: list[str]) -> dict:
    tp = fp = fn = tn = 0
    for p in paths:
        m = any(k != "none" for k in mine.get(p, {}))
        r = any(k != "none" for k in ref.get(p, {}))
        tp += m and r
        fp += m and not r
        fn += r and not m
        tn += not m and not r
    prec, rec = tp / max(1, tp + fp), tp / max(1, tp + fn)
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": round(prec, 4), "recall": round(rec, 4),
            "f1": round(2 * prec * rec / max(1e-9, prec + rec), 4), "agreement": round((tp + tn) / max(1, len(paths)), 4)}


def label_agreement(mine: dict, ref: dict, paths: list[str]) -> dict:
    """Of the photos both call an animal photo: same set of labels, and same main (most numerous) label."""
    both = [p for p in paths if any(k != "none" for k in mine.get(p, {})) and any(k != "none" for k in ref.get(p, {}))]
    same_set = sum(1 for p in both if set(mine[p]) - {"none"} == set(ref[p]) - {"none"})
    same_top = sum(1 for p in both if mine[p].most_common(1)[0][0] == ref[p].most_common(1)[0][0])
    deer = lambda c: sum(v for k, v in c.items() if k in DEER)  # noqa: E731
    same_deer = sum(1 for p in both if (deer(mine[p]) > 0) == (deer(ref[p]) > 0))
    return {"photos": len(both), "same_labels": round(same_set / max(1, len(both)), 4),
            "same_main_label": round(same_top / max(1, len(both)), 4),
            "same_deer_yes_no": round(same_deer / max(1, len(both)), 4)}


def windows_overlap(a: list, b: list) -> float:
    """Share of a's top windows that overlap one of b's."""
    if not a:
        return 0.0
    hit = 0
    for x in a:
        xs, xe = x["start"], x["end"]
        hit += any(y["start"] < xe and xs < y["end"] for y in b)
    return round(hit / len(a), 2)


def compare_forecasts(mine: dict, ref: dict) -> dict:
    out = {}
    for g in sorted(set(mine.get("animals", {})) | set(ref.get("animals", {}))):
        m, r = mine["animals"].get(g), ref["animals"].get(g)
        if not m or not r:
            out[g] = {"mine": bool(m), "ref": bool(r)}
            continue
        import numpy as np
        hm, hr = np.array(m["hours"]), np.array(r["hours"])
        corr = float(np.corrcoef(hm, hr)[0, 1]) if len(hm) == len(hr) and len(hm) > 2 and hm.std() and hr.std() else None
        out[g] = {"n_visits": [m["n_visits"], r["n_visits"]], "usual": [m["usual"], r["usual"]],
                  "hourly_corr": None if corr is None else round(corr, 3),
                  "top_windows_overlap": windows_overlap(m["windows"], r["windows"]),
                  "top_windows": [[w["start"][5:16] for w in m["windows"]], [w["start"][5:16] for w in r["windows"]]]}
    return out


def evaluate(base: sqlite3.Connection, s: Settings, ref: dict, ref_sum: dict, conf, contain, with_forecast):
    con = sqlite3.connect(":memory:")
    base.backup(con)
    con.row_factory = sqlite3.Row
    dropped = derive(con, s, conf, contain)
    mine = summarize(con, s, with_forecast)
    paths = [r[0] for r in con.execute("SELECT path FROM photos WHERE status = 'done'")]
    res = {"conf": conf, "contain": contain, "contained_dropped": dropped,
           "photo": photo_agreement(mine["per_photo"], ref_sum["per_photo"], paths),
           "labels": label_agreement(mine["per_photo"], ref_sum["per_photo"], paths),
           "mine": {k: v for k, v in mine.items() if k not in ("per_photo", "forecast")}}
    if with_forecast:
        res["forecast"] = compare_forecasts(mine["forecast"], ref_sum["forecast"])
    con.close()
    return res, mine


def photo_facts(base, folder: Path) -> dict:
    """Camera time, temperature (OCR) and IR flag per photo vs DeerCam's photos*.jsonl scan records."""
    ref = read_scan(folder)
    n = same_time = same_ir = temp_both = same_temp = temp_only_ref = temp_only_mine = 0
    diffs = []
    persons = Counter()                     # (server says people, DeerCam says people) -> photos
    for r in base.execute("SELECT path, cam_time, temp_f, ir, persons FROM photos WHERE cam_time IS NOT NULL"):
        e = ref.get(r["path"])
        if not e:
            continue
        n += 1
        ref_persons = sum(1 for d in e.get("dets") or [] if d["cat"] == "person" and d["conf"] >= pipeline.PERSON_CONF)
        persons[f"server {'yes' if r['persons'] else 'no'} / deercam {'yes' if ref_persons else 'no'}"] += 1
        same_time += e.get("cam_time") == r["cam_time"]
        same_ir += bool(e.get("ir")) == bool(r["ir"])
        rt, mt = e.get("temp_f"), r["temp_f"]
        if rt is not None and mt is not None:
            temp_both += 1
            same_temp += rt == mt
            if rt != mt and len(diffs) < 10:
                diffs.append((r["path"], mt, rt))
        temp_only_ref += rt is not None and mt is None
        temp_only_mine += mt is not None and rt is None
    return {"photos": n, "same_cam_time": same_time, "same_ir": same_ir, "temp_both": temp_both,
            "same_temp": same_temp, "temp_only_deercam": temp_only_ref, "temp_only_server": temp_only_mine,
            "temp_diffs": diffs, "people": dict(persons)}


def read_scan(folder: Path) -> dict:
    ref = {}
    for f in sorted(folder.glob("photos*.jsonl")):
        for line in f.open():
            r = json.loads(line)
            ref.setdefault(r["path"], r)
    return ref


def person_sweep(base, scan: dict, thresholds) -> list[dict]:
    """Person detections at each threshold vs DeerCam's (MegaDetector v5a boxes at PERSON_CONF), per photo, and
    the people trips (an hour or more apart) the forecast would see."""
    best = defaultdict(float)
    for r in base.execute("SELECT photo_id, max(conf) FROM detections WHERE cat = 'person' GROUP BY photo_id"):
        best[r[0]] = r[1]
    photos = base.execute("SELECT photo_id, path, ts FROM photos WHERE status = 'done' AND ts IS NOT NULL "
                          "ORDER BY ts").fetchall()
    ref = {p["path"]: any(d["cat"] == "person" and d["conf"] >= pipeline.PERSON_CONF for d in e.get("dets") or [])
           for p in photos if (e := scan.get(p["path"]))}

    def trips(flags):
        out, last = 0, None
        for p in photos:
            if flags(p):
                t = datetime.strptime(p["ts"], ISO)
                if last is None or t - last >= timedelta(hours=1):
                    out += 1
                last = t
        return out
    rows = [{"threshold": "deercam", "photos": sum(ref.values()), "trips": trips(lambda p: ref.get(p["path"]))}]
    for t in thresholds:
        mine = {p["path"]: best.get(p["photo_id"], 0) >= t for p in photos}
        both = sum(1 for k, v in ref.items() if v and mine.get(k))
        rows.append({"threshold": t, "photos": sum(mine.values()), "both": both,
                     "server_only": sum(1 for k, v in ref.items() if mine.get(k) and not v),
                     "deercam_only": sum(1 for k, v in ref.items() if v and not mine.get(k)),
                     "trips": trips(lambda p, mine=mine: mine[p["path"]])})
    return rows


def floats(spec: str) -> list[float]:
    lo, hi, step = (float(x) for x in spec.split(":"))
    out, v = [], lo
    while v <= hi + 1e-9:
        out.append(round(v, 3))
        v += step
    return out


def on_off(v: str) -> bool:
    if v.lower() not in ("on", "off"):
        raise argparse.ArgumentTypeError("on or off")
    return v.lower() == "on"


def contain_arg(v: str):
    return None if v.lower() in ("off", "none", "0") else float(v)


def cmd_compare(a):
    s = settings(a, Path("/nonexistent"))
    base = memory_copy(a.data_dir / "forecast.db")
    rules = apply_rules(base, s, a)
    cmap = dict(x.split("=", 1) for x in a.camera_map)
    ref = read_deercam(a.deercam_db, cmap)
    # sanity: the server's corrected times must match DeerCam's for the same photos
    ts = {r["path"]: r["ts"] for r in base.execute("SELECT path, ts FROM photos WHERE status = 'done'")}
    cams = {r["path"]: r["camera"] for r in base.execute("SELECT path, camera FROM photos")}
    shared = [p for p in ref["photos"] if p in ts]
    clock_off = Counter()
    for p in shared:
        d = datetime.strptime(ts[p], ISO) - datetime.strptime(ref["photos"][p]["ts"], ISO)
        clock_off[(cams[p], round(d.total_seconds() / 3600, 2))] += 1
    facts = photo_facts(base, a.deercam_photos) if a.deercam_photos else None
    refcon = sqlite3.connect(":memory:")
    base.backup(refcon)
    refcon.row_factory = sqlite3.Row
    missing = substitute(refcon, s, ref)
    ref_sum = summarize(refcon, s, True)
    statuses = dict(Counter(r[0] for r in base.execute("SELECT status FROM photos")))
    report = {"photos": statuses, "deercam_photos_with_sightings": len(ref["photos"]),
              "deercam_photos_not_in_server": missing,
              "clock_check": {f"{c} {h:+g} h": n for (c, h), n in sorted(clock_off.items())},
              "deercam": {"visits_in_db": ref["visits"], **{k: v for k, v in ref_sum.items()
                                                           if k not in ("per_photo", "forecast")}},
              "photo_facts": facts, "run": json.loads(db.get_meta(base, "validate_run") or "null"), "rules": rules}
    res, _ = evaluate(base, s, ref, ref_sum, a.conf, a.contain, True)
    report["result"] = res
    if a.sweep:
        report["sweep_conf"] = [evaluate(base, s, ref, ref_sum, c, a.contain, False)[0]
                                for c in floats(a.sweep_range)]
        report["sweep_contain"] = [evaluate(base, s, ref, ref_sum, a.conf, t, False)[0]
                                   for t in [None, 0.7, 0.8, 0.85, 0.9, 0.95]]
        if a.deercam_photos:
            report["sweep_person"] = person_sweep(base, read_scan(a.deercam_photos),
                                                  [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9])
    print_report(report)
    if a.json:
        a.json.write_text(json.dumps(report, indent=1, default=str))


def print_report(rep: dict):
    p = lambda *x: print(*x)  # noqa: E731
    r, d, m = rep["result"], rep["deercam"], rep["result"]["mine"]
    p(f"photos: {rep['photos']}; DeerCam photos with sightings: {rep['deercam_photos_with_sightings']} "
      f"({rep['deercam_photos_not_in_server']} not in the server's DB)")
    p(f"clock check (server ts - DeerCam ts, photos): {rep['clock_check']}")
    if rep.get("photo_facts"):
        p(f"photo facts vs DeerCam scan: {rep['photo_facts']}")
    if rep.get("run"):
        p(f"run: {rep['run']}")
    p(f"counting rules: {rep['rules']}")
    p(f"\nMIN_ANIMAL_CONF {r['conf']}, containment {r['contain']} ({r['contained_dropped']} boxes dropped)")
    p(f"photo animal/no animal vs DeerCam: {r['photo']}")
    p(f"labels on photos both call animal: {r['labels']}")
    p(f"\n| | server | DeerCam |\n|---|---|---|")
    p(f"| visits (any animal) | {m['visits']} | {d['visits']} (DB: {d['visits_in_db']}) |")
    p(f"| photos with animals | {m['photos_with_animals']} | {d['photos_with_animals']} |")
    for g in SEASON:
        p(f"| season {g} visits/days | {'/'.join(map(str, m['season'][g]))} | {'/'.join(map(str, d['season'][g]))} |")
    labs = sorted(set(m["class_photos"]) | set(d["class_photos"]), key=lambda k: -d["class_photos"].get(k, 0))
    p("\n| label | photos (server / DeerCam) | animals | species visits |\n|---|---|---|---|")
    for k in labs:
        p(f"| {k} | {m['class_photos'].get(k, 0)} / {d['class_photos'].get(k, 0)} | "
          f"{m['class_animals'].get(k, 0)} / {d['class_animals'].get(k, 0)} | "
          f"{m['species_visits'].get(k, 0)} / {d['species_visits'].get(k, 0)} |")
    if rep.get("sweep_person"):
        p("\n| person threshold | photos | both | server only | DeerCam only | people trips |\n|---|---|---|---|---|---|")
        for x in rep["sweep_person"]:
            p(f"| {x['threshold']} | {x['photos']} | {x.get('both', '')} | {x.get('server_only', '')} | "
              f"{x.get('deercam_only', '')} | {x['trips']} |")
    p("\nforecast (server vs DeerCam sightings, same weather):")
    for g, v in r.get("forecast", {}).items():
        p(f"  {g}: {v}")
    for key, col in (("sweep_conf", "conf"), ("sweep_contain", "contain")):
        if rep.get(key):
            p(f"\n| {col} | precision | recall | F1 | visits | deer_all | buck | doe | animals | dropped |\n"
              "|---|---|---|---|---|---|---|---|---|---|")
            for x in rep[key]:
                sm = x["mine"]["season"]
                p(f"| {x[col]} | {x['photo']['precision']} | {x['photo']['recall']} | {x['photo']['f1']} | "
                  f"{x['mine']['visits']} | {'/'.join(map(str, sm['deer_all']))} | {'/'.join(map(str, sm['buck']))} | "
                  f"{'/'.join(map(str, sm['doe']))} | {sum(x['mine']['class_animals'].values())} | "
                  f"{x['contained_dropped']} |")


# --------------------------------------------------------------------------- sheets
def cmd_sheets(a):
    """Contact sheets of disagreeing photos: server-only animals (FP vs DeerCam) and DeerCam-only (FN)."""
    import io
    import random

    from PIL import Image, ImageDraw, ImageFont

    from chforecast.sources import open_source
    s = settings(a, Path("/nonexistent"))
    base = memory_copy(a.data_dir / "forecast.db")
    apply_rules(base, s, a)
    ref = read_deercam(a.deercam_db, dict(x.split("=", 1) for x in a.camera_map))
    derive(base, s, a.conf, a.contain)
    mine = summarize(base, s, False)["per_photo"]
    refp = {p: e["labels"] for p, e in ref["photos"].items()}
    paths = [r[0] for r in base.execute("SELECT path FROM photos WHERE status = 'done'")]
    has = lambda c: any(k != "none" for k in c)  # noqa: E731
    groups = {"server_only": [p for p in paths if has(mine.get(p, {})) and not has(refp.get(p, {}))],
              "deercam_only": [p for p in paths if has(refp.get(p, {})) and not has(mine.get(p, {}))],
              "repeat": [r[0] for r in base.execute(
                  "SELECT DISTINCT p.path FROM photos p JOIN detections d USING (photo_id) WHERE d.flag = ? "
                  "AND d.conf >= ? ORDER BY p.path", (repeats.FLAG, a.conf))]}
    if a.group:
        groups = {k: v for k, v in groups.items() if k in a.group}
    src = open_source(a.source, Path("/nonexistent"))
    a.out.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(1)
    for name, ps in groups.items():
        pick = sorted(rnd.sample(ps, min(a.n, len(ps))))
        font = ImageFont.load_default(size=22)
        tiles = []
        for path in pick:
            full = Image.open(io.BytesIO(src.read(path)))
            full.draft("RGB", (full.width // 2, full.height // 2))
            full = full.convert("RGB")
            pid = base.execute("SELECT photo_id FROM photos WHERE path = ?", (path,)).fetchone()[0]
            boxes = [r for r in base.execute("SELECT * FROM detections WHERE photo_id = ? AND cat = 'animal' "
                                             "AND conf >= ? ORDER BY conf DESC", (pid, a.floor))]
            tile = Image.new("RGB", (960, 360))
            im = full.resize((640, 360))
            dr = ImageDraw.Draw(im)
            for r in boxes:
                col = "cyan" if r["flag"] else "red" if r["conf"] >= a.conf else "yellow"
                dr.rectangle((r["x"] * 640, r["y"] * 360, (r["x"] + r["w"]) * 640, (r["y"] + r["h"]) * 360),
                             outline=col, width=2)
            tile.paste(im, (0, 0))
            for j, r in enumerate([r for r in boxes if r["conf"] >= a.conf][:2]):   # zoomed crops, right side
                crop = models.square_crop(full, (r["x"], r["y"], r["w"], r["h"])).resize((180, 180))
                ImageDraw.Draw(crop).text((4, 150), f"{r['conf']:.2f} {r['label'] or ''}{' R' if r['flag'] else ''}",
                                          fill="red", font=font)
                tile.paste(crop, (640 + (j % 2) * 160, 0 if j == 0 else 180))
            td = ImageDraw.Draw(tile)
            td.text((6, 4), path, fill="white", font=font)
            td.text((6, 30), f"server {dict(mine.get(path, {}))}", fill="white", font=font)
            td.text((6, 56), f"deercam {dict(refp.get(path, {}))}", fill="white", font=font)
            tiles.append(tile)
        for k in range(0, len(tiles), 4):
            sheet = Image.new("RGB", (1920, 720))
            for j, t in enumerate(tiles[k:k + 4]):
                sheet.paste(t, ((j % 2) * 960, (j // 2) * 360))
            sheet.save(a.out / f"{name}_{k // 4:02d}.jpg", quality=85)
        print(f"{name}: {len(ps)} photos, {len(pick)} drawn", file=sys.stderr)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("data_dir", type=Path)
        p.add_argument("--tz", default=Settings().tz, help="the cameras' time zone (default: the server default)")
        p.add_argument("--visit-gap", type=int, default=10, help="minutes")
        return p

    p = common(sub.add_parser("prepare", help="a fresh data dir with cameras, location, stored weather"))
    p.add_argument("--camera", action="append", default=[], metavar="ID=CLOCK",
                   help="camera id (top folder, or 'main' for date folders) and clock: local|always_dst|always_std")
    p.add_argument("--lat", type=float)
    p.add_argument("--lon", type=float)
    p.add_argument("--weather", type=Path, help="recorded hourly weather (Open-Meteo cache JSON)")
    p.add_argument("--forecast-weather", type=Path, help="forecast hourly weather (same format)")
    p.add_argument("--deercam-config", type=Path, help="DeerCam config.json, for the automatic feeder")
    p = common(sub.add_parser("run", help="run the pipeline over the source"))
    p.add_argument("--source", required=True, help="local:/path or rclone:remote:path")
    p.add_argument("--models", type=Path, required=True, help="folder with megadetector.onnx etc.")
    p.add_argument("--floor", type=float, default=0.3, help="classify animal boxes from this confidence up")
    for name in ("compare", "sheets"):
        p = common(sub.add_parser(name))
        p.add_argument("--deercam-db", type=Path, required=True)
        p.add_argument("--camera-map", action="append", default=[], metavar="OLD=NEW")
        p.add_argument("--conf", type=float, default=Settings().min_animal_conf, help="MIN_ANIMAL_CONF to apply")
        p.add_argument("--contain", type=contain_arg, default=models.CONTAIN, help="a threshold, or off")
        p.add_argument("--repeat", type=on_off, default=True, help="repeat-detection filter: on (default) or off")
        p.add_argument("--none-override", type=on_off, default=True,
                       help="let a strong detector score override the classifier's 'none': on (default) or off")
        if name == "compare":
            p.add_argument("--deercam-photos", type=Path, help="folder with DeerCam's photos*.jsonl, to compare "
                           "camera time, temperature and IR per photo")
            p.add_argument("--sweep", action="store_true", help="also sweep MIN_ANIMAL_CONF and containment")
            p.add_argument("--sweep-range", default="0.3:0.8:0.05", help="lo:hi:step")
            p.add_argument("--json", type=Path, help="write the full report here")
        else:
            p.add_argument("--source", required=True)
            p.add_argument("--out", type=Path, required=True)
            p.add_argument("--n", type=int, default=36, help="photos per group")
            p.add_argument("--floor", type=float, default=0.3, help="draw animal boxes from this confidence up")
            p.add_argument("--group", action="append", choices=["server_only", "deercam_only", "repeat"],
                           help="only these sheets; repeatable (default: all; repeat = photos with repeat boxes)")
    a = ap.parse_args(argv)
    {"prepare": cmd_prepare, "run": cmd_run, "compare": cmd_compare, "sheets": cmd_sheets}[a.cmd](a)


if __name__ == "__main__":
    main()
