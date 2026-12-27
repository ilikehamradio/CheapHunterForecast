"""Speed-ups for big servers (hundreds of thousands of photos, tools/scale_db.py) that must give exactly what the slower
code gave, and cheap guards that the slow ways don't come back: every foreign key has an index, a visit is found
without reading every visit before it, path splitting is pathlib's, and the big answers are FastAPI's bytes."""
import random
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

import pytest

from chforecast import db, pipeline, sources
from chforecast.config import Settings
from chforecast.sources import Entry

ROOT = Path(__file__).resolve().parents[1]
ISO = "%Y-%m-%dT%H:%M:%S"


# --------------------------------------------------------------------------- paths
def pathlib_camera_of(path):
    parts = PurePosixPath(path).parts
    if len(parts) < 2 or sources.top_like(parts[0]):
        return sources.TOP
    return parts[0]


def pathlib_wanted(path, names):
    p = PurePosixPath(path)
    if any(part.startswith((".", "_")) for part in p.parts[:-1]):
        return False
    if p.name.startswith(".") or not p.name.lower().endswith((".jpg", ".jpeg")):
        return False
    return not (sources.UBIA_THUMB_RE.match(p.name) and p.name[:-4] + "H.jpg" in names)


def pathlib_filter(entries):
    by_dir = {}
    for e in entries:
        p = PurePosixPath(e.path)
        by_dir.setdefault(str(p.parent), set()).add(p.name)
    return sorted((e for e in entries if pathlib_wanted(e.path, by_dir[str(PurePosixPath(e.path).parent)])),
                  key=lambda e: e.path)


PIECES = ["cam", "Cam 2", ".", "..", "", "_x", ".hid", "DCIM", "100MEDIA", "10-03-2026", "a.jpg", "B.JPG",
          "._c.jpg", "d.jpeg", "e.png", "ünï", "231105_063000_1_2_P.jpg", "231105_063000_1_2_H.jpg", "f\\g.jpg"]


def odd_paths(n=4000):
    rnd = random.Random(1)
    out = {"", ".", "/", "//", "a", "a/", "/a", "./a", "a/.", "a//b", "a/./b", "./", "../k.jpg", "cam/x.jpg"}
    while len(out) < n:
        out.add("/".join(rnd.choice(PIECES) for _ in range(rnd.randint(1, 5))))
    return sorted(out)


def test_path_splitting_matches_pathlib_on_odd_paths():
    for p in odd_paths():
        pp = PurePosixPath(p)
        assert sources.path_parts(p) == pp.parts, p
        assert sources.parent_and_name(p) == (str(pp.parent), pp.name), p
        assert sources.camera_of(p) == pathlib_camera_of(p), p
        for names in (set(), {"231105_063000_1_2_H.jpg"}):
            assert sources.wanted(p, names) == pathlib_wanted(p, names), p


def test_listing_filter_matches_pathlib():
    entries = [Entry(p, i) for i, p in enumerate(odd_paths())]
    random.Random(2).shuffle(entries)
    assert sources._filter(entries) == pathlib_filter(entries)


# --------------------------------------------------------------------------- indexes
SMALL = {("cameras", "property_id")}       # a handful of rows: a scan is the fastest way


def test_every_foreign_key_has_an_index(tmp_path):
    # without one, every delete of a parent row (a photo processed again, a box removed) scans the child table:
    # sightings by photo was 3 s of every 300 photos processed with 100,000 photos
    con = db.init(tmp_path / "f.db")
    missing = []
    for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
        firsts = set()
        for idx in con.execute(f"PRAGMA index_list({t})").fetchall():
            cols = con.execute(f"PRAGMA index_info({idx[1]})").fetchall()
            if cols and cols[0][2] is not None:
                firsts.add(cols[0][2])
        pk = [r[1] for r in sorted(con.execute(f"PRAGMA table_info({t})"), key=lambda r: r[5]) if r[5]]
        if pk:
            firsts.add(pk[0])
        for fk in con.execute(f"PRAGMA foreign_key_list({t})"):
            if fk[3] not in firsts and (t, fk[3]) not in SMALL:
                missing.append(f"{t}.{fk[3]}")
    assert not missing, f"foreign keys without an index: {missing}"


def plan(con, sql, args=()):
    return " ".join(r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql, args))


def test_the_worker_s_lookups_use_indexes(tmp_path):
    con = db.init(tmp_path / "f.db")
    assert "sightings_photo" in plan(con, "SELECT DISTINCT visit_id FROM sightings WHERE photo_id = ? "
                                          "AND visit_id IS NOT NULL", (1,))
    assert "photos_cam_time" in plan(con, "SELECT photo_id FROM photos WHERE status = 'done' AND camera = ? AND "
                                          "cam_time = ? AND size = ? AND photo_id != ?", ("a", "b", 1, 2))
    assert "visits_span" in plan(con, f"SELECT max({pipeline.VISIT_SPAN}) FROM visits WHERE property_id = ?", (1,))
    p = plan(con, "SELECT visit_id FROM visits WHERE property_id = ? AND start_ts <= ? AND end_ts >= ? "
                  "AND start_ts >= ? ORDER BY visit_id", (1, "b", "a", "a"))
    assert "start_ts>? AND start_ts<?" in p


def test_an_older_database_gets_the_indexes_at_start(tmp_path):
    con = db.init(tmp_path / "f.db")
    for name in ("sightings_photo", "photos_cam_time", "visits_span", "visits_best", "user_labels_photo"):
        con.execute(f"DROP INDEX {name}")
    con.close()
    con = db.init(tmp_path / "f.db")
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert {"sightings_photo", "photos_cam_time", "visits_span", "visits_best", "user_labels_photo"} <= have


# --------------------------------------------------------------------------- visits
def visit_db(tmp_path, name):
    s = Settings(data_dir=tmp_path / name, source="local:/nowhere", tz="America/Denver", weather_enabled=False)
    con = db.init(s.db_path)
    with con:
        con.execute("INSERT INTO properties (property_id, name, created_at) VALUES (2, 'Two', '2026-01-01T00:00:00')")
        for cam, pid in (("a", 1), ("b", 1), ("c", 2)):
            con.execute("INSERT INTO cameras (camera, property_id, name, created_at) VALUES (?, ?, ?, "
                        "'2026-01-01T00:00:00')", (cam, pid, cam))
    return con, s


def messy_sightings(n=900, seed=4):
    """(camera, time, label) in the order they're processed: mostly in order, SD cards dumped weeks late, and a
    camera that sees deer every few minutes for two days (one visit spanning days)."""
    rnd = random.Random(seed)
    t, out = datetime(2026, 10, 1, 6), []
    for _ in range(n):
        t += timedelta(minutes=rnd.choice([1, 3, 8, 15, 45, 240, 600]))
        out.append((rnd.choice("abc"), t, rnd.choice(["doe", "buck", "raccoon"])))
    chain = datetime(2026, 10, 9, 5)
    out += [("b", chain + timedelta(minutes=7 * k), "doe") for k in range(420)]
    late = [x for x in out if x[0] == "a" and x[1].day % 3 == 0]
    rest = [x for x in out if x not in late]
    rnd.shuffle(late)
    return rest[: len(rest) // 2] + late + rest[len(rest) // 2:]


def grow(con, s, rows):
    with con:
        for i, (cam, t, lab) in enumerate(rows):
            pid = con.execute("INSERT INTO photos (path, size, status, camera, ts, queued_at) VALUES "
                              "(?, 1, 'done', ?, ?, '2026-01-01T00:00:00')", (f"{cam}/{i}.jpg", cam,
                                                                                t.strftime(ISO))).lastrowid
            pipeline.insert_sightings(con, pid, t, cam, False, [(lab, 1, 0.9, 0.8, "model")], s)


def visits_of(con):
    return con.execute("SELECT * FROM visits ORDER BY visit_id").fetchall(), \
        con.execute("SELECT sighting_id, visit_id FROM sightings ORDER BY sighting_id").fetchall()


def test_visits_found_near_a_photo_match_reading_every_visit(tmp_path, monkeypatch):
    rows = messy_sightings()
    fast, s = visit_db(tmp_path, "fast")
    grow(fast, s, rows)
    slow, s2 = visit_db(tmp_path, "slow")
    monkeypatch.setattr(pipeline, "earliest_start", lambda con, pid, lo: "")    # no bound: every visit before
    grow(slow, s2, rows)
    assert visits_of(fast) == visits_of(slow)
    longest = fast.execute(f"SELECT max({pipeline.VISIT_SPAN}) FROM visits").fetchone()[0]
    assert longest > 2                       # the two-day visit is there, and nothing near it was missed
    # and after a regroup too (a changed visit gap): the same visits as before
    with fast:
        pipeline.regroup_all(fast, s)
    with slow:
        pipeline.regroup_all(slow, s2)
    assert [tuple(r)[1:] for r in visits_of(fast)[0]] == [tuple(r)[1:] for r in visits_of(slow)[0]]


def test_a_visit_with_an_odd_stored_time_turns_the_bound_off(tmp_path):
    con, s = visit_db(tmp_path, "odd")
    with con:
        con.execute("INSERT INTO visits (property_id, start_ts, end_ts, photos, animals_max, bucks, does, cameras) "
                    "VALUES (1, 'not a time', '2026-10-01T06:00:00', 0, '{}', 0, 0, '')")
        con.execute("INSERT INTO visits (property_id, start_ts, end_ts, photos, animals_max, bucks, does, cameras) "
                    "VALUES (1, '2026-09-01T06:00:00', '2026-09-01T06:30:00', 0, '{}', 0, 0, '')")
    assert pipeline.earliest_start(con, 1, datetime(2026, 10, 1)) == ""
    assert pipeline.earliest_start(con, 2, datetime(2026, 10, 1)) == ""        # no visits: no bound needed


def test_finding_a_visit_doesn_t_grow_with_the_season(tmp_path):
    # a scale guard without a clock: SQLite's own step count for one late photo's visit lookup stays flat as the
    # season's visits double (reading every earlier visit doubled it, and grouping a season took minutes)
    def steps(n):
        con, s = visit_db(tmp_path, f"n{n}")
        t0 = datetime(2026, 1, 1, 6)
        with con:
            con.executemany("INSERT INTO visits (property_id, start_ts, end_ts, photos, animals_max, bucks, does, "
                            "cameras) VALUES (1, ?, ?, 1, '{}', 0, 0, 'a')",
                            [((t0 + timedelta(hours=3 * k)).strftime(ISO),
                              (t0 + timedelta(hours=3 * k, minutes=20)).strftime(ISO)) for k in range(n)])
        count = [0]

        def tick():
            count[0] += 1
        con.set_progress_handler(tick, 100)
        late = t0 + timedelta(hours=3 * n - 30)           # near the end: every visit before it would be read
        lo = late - timedelta(minutes=s.visit_gap_minutes)
        con.execute("SELECT visit_id FROM visits WHERE property_id = 1 AND start_ts <= ? AND end_ts >= ? "
                    "AND start_ts >= ? ORDER BY visit_id",
                    ((late + timedelta(minutes=10)).strftime(ISO), lo.strftime(ISO),
                     pipeline.earliest_start(con, 1, lo))).fetchall()
        con.set_progress_handler(None, 0)
        return count[0]
    small, big = steps(2000), steps(8000)
    assert big <= small + 5, (small, big)


# --------------------------------------------------------------------------- big answers
def test_season_and_forecast_bytes_are_what_fastapi_sent(service, source):
    import json
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient
    from chforecast import forecast, web
    from chforecast.api import create_app
    start = datetime(2026, 11, 1)
    for d in range(25):
        for k in range(3):
            source.add(f"cam{k}/{d:02d}.jpg", start.replace(day=1 + d, hour=6 + 5 * k))
    service.poll_once()
    service.work_once()
    c = TestClient(create_app(service))
    h = {"Authorization": "Bearer test-token"}
    con = service.reader()
    want = JSONResponse(jsonable_encoder(web.season(con, service.settings, None))).body
    for enc in ("gzip", "identity", "gzip"):          # zipped once and kept; plain for a client without gzip
        r = c.get("/web/api/season", headers={**h, "Accept-Encoding": enc})
        assert r.headers["content-type"] == "application/json"
        assert r.headers.get("content-encoding") == (None if enc == "identity" else "gzip")
        assert r.headers.get_list("vary") == ["Accept-Encoding"]        # once, not doubled
        assert r.content == want                       # decoded by the client: the same bytes either way
    r = c.get("/api/v1/forecast?days=8", headers=h)
    want = forecast.get(con, service.settings, None)
    assert r.json()["animals"].keys() == want["animals"].keys()
    assert r.content == JSONResponse(jsonable_encoder(json.loads(r.content))).body


def test_season_log_by_label_matches_reading_every_sighting(tmp_path):
    from chforecast import places, web
    con, s = visit_db(tmp_path, "log")
    rows = messy_sightings(600, seed=9)
    rnd = random.Random(3)
    rows += [(c, t, "fawn") for c, t, _ in rnd.sample(rows, 80)]            # two labels at the same time
    grow(con, s, sorted(rows, key=lambda x: x[1]))
    full = web.season(con, s, None)
    cp = places.camera_props(con)
    sightings = con.execute("SELECT s.photo_id, s.ts, s.camera, s.label, s.count, s.confidence, s.score, "
                            "s.id_source, s.light, p.temp_f FROM sightings s JOIN photos p USING (photo_id) "
                            "ORDER BY s.ts").fetchall()
    gap = timedelta(minutes=s.visit_gap_minutes)
    defs = web.group_defs({r["label"] for r in sightings})
    for g in full["groups"]:
        want = sorted((v for q in (1, 2) for v in web.group_log([r for r in sightings if cp[r["camera"]] == q],
                                                                 defs[g][1], gap)), key=lambda v: v[0])
        assert full["log"][g] == want, g


# --------------------------------------------------------------------------- the forecast's history
def test_running_hours_per_camera_match_each_camera_s_photos(tmp_path):
    from chforecast import fcmodel
    con, s = visit_db(tmp_path, "hours")
    s.lat, s.lon = 33.30, -108.45
    rows = messy_sightings(700, seed=5)
    grow(con, s, rows)
    out = fcmodel.gather(con, s, {"a", "b", "c"})
    times = defaultdict(list)
    for cam, ts in con.execute("SELECT camera, ts FROM photos"):
        times[cam].append(db.parse_ts(ts))
    by_pid = {p.pl.property_id: p for p in out}
    assert by_pid[1].keyhours == {c: set(fcmodel.active_hours(times[c])) for c in ("a", "b")}
    assert by_pid[2].keyhours == {"c": set(fcmodel.active_hours(times["c"]))}
    assert by_pid[1].act == sorted(set(fcmodel.active_hours(times["a"])) | set(fcmodel.active_hours(times["b"])))


# --------------------------------------------------------------------------- the generator
def test_scale_generator_makes_messy_data(tmp_path):
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import scale_db
    finally:
        sys.path.remove(str(ROOT / "tools"))
    s = scale_db.build(tmp_path, photos=3000, n_cams=30, days=120, fc=False, log=lambda m: None)
    con = sqlite3.connect(s.db_path)
    q = lambda sql: con.execute(sql).fetchone()[0]
    assert 2500 < q("SELECT count(*) FROM photos") <= 3000
    assert q("SELECT count(*) FROM cameras") == 30
    assert q("SELECT count(*) FROM photos WHERE status = 'error' AND ts IS NULL") > 0
    assert q("SELECT count(*) FROM photos WHERE status = 'duplicate'") > 0
    assert q("SELECT count(*) FROM cameras WHERE lat IS NULL") >= 10                  # no location of their own
    assert q("SELECT count(*) FROM properties WHERE lat IS NULL") >= 1
    # SD cards: photos that arrived weeks after they were taken
    assert q("SELECT count(*) FROM photos WHERE julianday(processed_at) - julianday(ts) > 14") > 100
    # motion-only cameras: mostly empty frames
    done, seen = con.execute("SELECT count(*), count(DISTINCT s.photo_id) FROM photos p LEFT JOIN sightings s "
                             "USING (photo_id) WHERE p.camera LIKE '%motion' AND p.status = 'done'").fetchone()
    assert seen < done / 2
    assert q("SELECT count(*) FROM visits") > 0
    # demo locations only (Gila Wilderness), and no feeder on public land
    for lat, lon in con.execute("SELECT lat, lon FROM cameras WHERE lat IS NOT NULL UNION ALL "
                                "SELECT lat, lon FROM properties WHERE lat IS NOT NULL"):
        assert abs(lat - 33.30) < 0.1 and abs(lon + 108.45) < 0.1
    assert not q("SELECT count(*) FROM cameras WHERE camera LIKE '%feed%'")
    assert not q("SELECT count(*) FROM feeders WHERE enabled")


def test_numpy_uses_one_thread_unless_told_otherwise():
    # OpenBLAS threads only spin on the forecast's small matrices (12x the CPU for the same self-check)
    import os
    import subprocess
    code = "import os, chforecast, numpy; print(os.environ['OPENBLAS_NUM_THREADS'])"
    env = {k: v for k, v in os.environ.items() if k != "OPENBLAS_NUM_THREADS"}
    env["PYTHONPATH"] = str(ROOT / "src")
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "1"
    out = subprocess.run([sys.executable, "-c", code], env={**env, "OPENBLAS_NUM_THREADS": "4"},
                         capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "4"



# --------------------------------------------------------------------------- beside a busy thread
def test_a_visit_s_fix_and_a_recount_take_few_database_steps(tmp_path):
    """After every row and statement Python waits its turn with the busy threads (0.5 ms on the server): a fix of a
    1,000-photo visit during a self-check took seconds, a whole recount a minute. Read and written many rows at a time."""
    from chforecast import corrections, recount
    con, s = visit_db(tmp_path, "steps")
    t0 = datetime(2026, 11, 3, 6)
    with con:
        for i in range(600):                             # one visit; a burst now and then, two animals in some
            t = t0 + timedelta(minutes=2 * (i - i % 3))
            pid = con.execute("INSERT INTO photos (path, size, status, camera, ts, queued_at) VALUES (?, 1, 'done', 'a', "
                              "?, '')", (f"a/{i}.jpg", t.strftime(ISO))).lastrowid
            con.executemany("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) "
                            "VALUES (?, 'animal', 0.9, ?, 0.2, 0.1, 0.1, 'doe', 0.9, 'model')",
                            [(pid, 0.1 + 0.3 * k) for k in range(1 + i % 2)])
    recount.recount(con, s)
    assert con.execute("SELECT count(*), max(photos) FROM visits").fetchone()[:] == (1, 600)
    ran = []
    con.set_trace_callback(ran.append)
    corrections.apply(con, s, None, {"visit_id": 1}, "raccoon")
    con.set_trace_callback(None)
    assert sum(q.startswith("INSERT INTO sightings") for q in ran) <= 7      # 600 rows, 90 at a time
    rows = {r[:] for r in con.execute("SELECT label, count(*), sum(count) FROM sightings GROUP BY label")}
    assert rows == {("raccoon", 600, 900)}
    assert con.execute("SELECT photos, animals_max FROM visits").fetchone()[:] == (600, '{"raccoon": 2}')
    ran.clear()
    con.set_trace_callback(ran.append)
    recount.recount(con, s)
    con.set_trace_callback(None)
    # one row at a time only where there's one: every other read is one step for all of its rows
    many = [q for q in ran if q.startswith("SELECT") and "photo_id IN (" in q and "photo_hashes" not in q
            and "json_group_array" not in q and "LIMIT 0" not in q]
    assert not many, many[0][:200]


def test_a_recount_writes_a_batch_in_the_order_of_the_paths(tmp_path):
    """Not in whatever order an index gives them: it decides which of two equal photos stands for a visit."""
    from chforecast import recount
    con, s = visit_db(tmp_path, "order")
    with con:
        for name in ("a/9.jpg", "a/2.jpg", "a/5.jpg", "a/1.jpg"):
            pid = con.execute("INSERT INTO photos (path, size, status, camera, ts, queued_at) VALUES (?, 1, 'done', 'a', "
                              "'2026-11-03T06:00:00', '')", (name,)).lastrowid
            con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) "
                        "VALUES (?, 'animal', 0.9, 0.1, 0.2, 0.1, 0.1, 'doe', 0.9, 'model')", (pid,))
    recount.recount(con, s)
    assert [r[0] for r in con.execute("SELECT path FROM sightings JOIN photos USING (photo_id) ORDER BY sighting_id")] \
        == ["a/1.jpg", "a/2.jpg", "a/5.jpg", "a/9.jpg"]
