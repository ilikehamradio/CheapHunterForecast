"""A busy database never costs the owner a change (db.py "one writer at a time", api.busy_answer). While something else
holds the write lock (a batch job, another process), a change waits; if it still can't be saved the answer is a plain
"busy, try again" (503, X-Busy), never a 500, and nothing of it is saved: a "Wrong animal?" fix and its counts are one
transaction. Batch jobs that write back to back let waiting changes go first."""
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import corrections, db, forecast, merge, pipeline, recount, selfcheck, teach
from chforecast.api import create_app
from chforecast.sources import Entry
from tests.conftest import FakeSource, jpeg
from tests.test_merge import photos_of, processed_backup, quick_kdf, server, stage  # noqa: F401 (quick_kdf: a fixture)
from tests.test_uploads import begin, lib, lib_settings, put  # noqa: F401 (fixtures)

A = {"X-API-Token": "test-token"}
T0 = datetime(2026, 10, 3, 6, 0)
TABLES = ("photos", "detections", "user_labels", "corrections", "label_history", "sightings", "visits", "refills",
          "settings", "cameras", "properties", "feeders", "share_keys", "devices", "meta")


@pytest.fixture
def svc(service, source):
    for i in range(12):
        source.add(f"creek/IMG_{i:04d}.JPG", T0 + timedelta(minutes=20 * i))
    service.poll_once()
    service.work_once()
    return service


@pytest.fixture
def client(svc):
    # a server error is an answer here, as over the network (not an exception in the test)
    return TestClient(create_app(svc), raise_server_exceptions=False)


def everything(path):
    con = sqlite3.connect(path)
    try:
        return {t: [tuple(r) for r in con.execute(f"SELECT * FROM {t} ORDER BY 1")] for t in TABLES}
    finally:
        con.close()


@contextmanager
def held(path):
    """Another connection (as another thread's) holds the write lock."""
    con = sqlite3.connect(path, timeout=30, check_same_thread=False)
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
    finally:
        con.rollback()
        con.close()


HOLD = """
import sqlite3, sys, time
con = sqlite3.connect(sys.argv[1], timeout=30)
con.execute("BEGIN IMMEDIATE")
print("held", flush=True)
time.sleep(float(sys.argv[2]))
con.rollback()
"""


@contextmanager
def held_by_a_process(path, seconds):
    p = subprocess.Popen([sys.executable, "-c", HOLD, str(path), str(seconds)], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "held"
        yield p
    finally:
        p.kill()
        p.wait()
        p.stdout.close()


def first_photo(sv):
    return sv.reader().execute("SELECT photo_id FROM sightings ORDER BY photo_id LIMIT 1").fetchone()[0]


def fix(client, pid, label="turkey"):
    return client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": pid}, "label": label})


CHANGES = {
    "fix": lambda c, pid: fix(c, pid),
    "visit": lambda c, pid: c.post("/api/v1/refills", headers=A, json={"ts": "2026-10-04T07:00", "camera": "creek",
                                                                      "kind": "card", "note": "pulled the card"}),
    "settings": lambda c, pid: c.put("/web/api/admin/settings", headers=A, json={"min_animal_conf": 0.55}),
    "location": lambda c, pid: c.put("/web/api/admin/settings", headers=A, json={"lat": 33.3, "lon": -108.45}),
    "camera": lambda c, pid: c.patch("/api/v1/cameras/creek", headers=A, json={"name": "Creek crossing",
                                                                                "offset_hours": 1}),
    "property": lambda c, pid: c.post("/api/v1/properties", headers=A, json={"name": "North place",
                                                                                 "lat": 33.3, "lon": -108.45}),
    "feeder": lambda c, pid: c.put("/api/v1/feeder", headers=A, json={"enabled": True, "times": ["07:00"]}),
    "share key": lambda c, pid: c.post("/api/v1/share-keys", headers=A, json={"label": "A friend",
                                                                             "scopes": ["forecast"]}),
}


@pytest.mark.parametrize("what", CHANGES)
def test_a_change_waits_for_a_short_job(client, svc, what):
    pid = first_photo(svc)
    with held_by_a_process(svc.settings.db_path, 0.7):
        r = CHANGES[what](client, pid)
    assert r.status_code in (200, 201), r.text
    assert everything(svc.settings.db_path) != {}


@pytest.mark.parametrize("by", ["thread", "process"])
@pytest.mark.parametrize("what", CHANGES)
def test_a_change_that_cant_be_saved_says_so_and_saves_nothing(client, svc, monkeypatch, what, by):
    monkeypatch.setattr(db, "REQUEST_WAIT", 0.3)
    pid, path = first_photo(svc), svc.settings.db_path
    settings = (svc.settings.min_animal_conf, svc.settings.lat, svc.settings.lon)
    before = everything(path)
    job = svc.jobs.begin("merge", "Bringing in results")
    with held(path) if by == "thread" else held_by_a_process(path, 30):
        r = CHANGES[what](client, pid)
    job.end()
    assert r.status_code == 503, r.text
    assert r.headers["x-busy"] == "1" and r.headers["retry-after"]
    assert r.json() == {"busy": True, "detail": 'Not saved, and nothing was changed: the server is busy with '
                                               '"Bringing in results". Try again in a minute.'}
    assert everything(path) == before
    assert (svc.settings.min_animal_conf, svc.settings.lat, svc.settings.lon) == settings   # nor in memory
    assert CHANGES[what](client, pid).status_code in (200, 201)     # the very same change, sent again, is saved


def test_undo_teach_and_devices_are_all_or_nothing_too(client, svc, monkeypatch):
    monkeypatch.setattr(db, "REQUEST_WAIT", 0.2)
    path, pid = svc.settings.db_path, first_photo(svc)
    cid = fix(client, pid).json()["correction_id"]
    code = client.post("/web/api/pairing/code", headers=A, json={}).json()["code"]
    before = everything(path)
    with held(path):
        assert client.delete(f"/api/v1/corrections/{cid}", headers=A).status_code == 503
        assert client.post("/api/v1/pair/redeem", json={"code": code}).status_code == 503
        assert client.post("/web/api/login", json={"token": code}).status_code == 503
        assert client.post("/api/v1/recheck/pause", headers=A).status_code == 503
    assert everything(path) == before
    assert client.post("/api/v1/pair/redeem", json={"code": code}).status_code == 200    # the code wasn't used up
    assert client.delete(f"/api/v1/corrections/{cid}", headers=A).status_code == 200


def test_other_database_errors_are_still_errors(client, svc, monkeypatch):
    def broken(*a, **k):
        raise sqlite3.OperationalError("no such table: corrections")
    monkeypatch.setattr(corrections, "listing", broken)
    assert client.get("/api/v1/corrections", headers=A).status_code == 500


@pytest.mark.parametrize("at", ["_run_of", "_wanted", "_key"])
def test_a_fix_that_fails_while_counting_again_leaves_nothing(svc, monkeypatch, at):
    """The old order saved the label first and counted after: a failure between them left the card saying one animal and
    the picker another."""
    pid, path = first_photo(svc), svc.settings.db_path
    before = everything(path)

    def stop(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(recount, at, stop)
    con = svc.reader()
    with pytest.raises(sqlite3.OperationalError):
        corrections.apply(con, svc.settings, svc.classifier, {"photo_id": pid}, "turkey")
    assert not con.in_transaction and everything(path) == before
    monkeypatch.undo()
    c = corrections.apply(con, svc.settings, svc.classifier, {"photo_id": pid}, "turkey")
    before = everything(path)
    monkeypatch.setattr(recount, at, stop)
    with pytest.raises(sqlite3.OperationalError):
        corrections.undo(con, svc.settings, c["correction_id"])
    assert everything(path) == before


def test_teach_label_and_its_counts_are_one(svc, monkeypatch):
    con, pid = svc.reader(), first_photo(svc)
    det = con.execute("SELECT det_id FROM detections WHERE photo_id = ?", (pid,)).fetchone()[0]
    with con:
        con.execute("INSERT INTO embeddings VALUES (?, ?)", (det, b"\0" * 1024))
    before = everything(svc.settings.db_path)
    with pytest.raises(RuntimeError):
        with db.transaction(con):
            teach.add_label(con, det, "turkey", svc.settings.zone)
            corrections.recount_around(con, svc.settings, [pid])
            raise RuntimeError("the server stopped here")
    assert everything(svc.settings.db_path) == before


# --------------------------------------------------------------------------- jobs that write batch after batch
def back_to_back(path, stop, hold=0.25):
    """A job as recounts, relabels and merges are: the lock taken again the instant it's freed."""
    con = db.connect(path)
    while not stop.is_set():
        con.execute("BEGIN IMMEDIATE")
        con.execute("INSERT INTO meta VALUES ('busy_test', '1') ON CONFLICT(key) DO UPDATE SET value = '1'")
        time.sleep(hold)
        con.commit()
    con.close()


def test_a_batch_job_lets_waiting_changes_go_first(client, svc, monkeypatch):
    monkeypatch.setattr(db, "REQUEST_WAIT", 3)
    stop = threading.Event()
    t = threading.Thread(target=back_to_back, args=(svc.settings.db_path, stop), daemon=True)
    t.start()
    try:
        time.sleep(0.1)
        pid = first_photo(svc)
        for i in range(8):
            t0 = time.monotonic()
            r = fix(client, pid, ("turkey", "raccoon")[i % 2])
            assert r.status_code == 201, r.text
            assert time.monotonic() - t0 < 2
    finally:
        stop.set()
        t.join(5)


def test_a_batch_job_lets_another_process_in(svc, monkeypatch):
    """The CLI, or the SD-card helper, can't be counted as waiting: the job rests for longer than SQLite's 100 ms."""
    monkeypatch.setattr(db, "REST_EVERY", 0.5)
    stop = threading.Event()
    t = threading.Thread(target=back_to_back, args=(svc.settings.db_path, stop, 0.1), daemon=True)
    t.start()
    try:
        write = ("import sqlite3, sys; c = sqlite3.connect(sys.argv[1], timeout=4); "
                 "c.execute(\"INSERT INTO meta VALUES ('from_another_process', '1')\"); c.commit()")
        r = subprocess.run([sys.executable, "-c", write, str(svc.settings.db_path)], capture_output=True, text=True,
                           timeout=30)
        assert r.returncode == 0, r.stderr
    finally:
        stop.set()
        t.join(5)


def log_visits(client, sv, until, wait):
    """Log visits and fix photos while a job runs: every one is saved, and none waits long."""
    n, pid = 0, first_photo(sv)
    while not until.is_set() or n < 3:
        t0 = time.monotonic()
        r = client.post("/api/v1/refills", headers=A, json={"ts": "2026-10-04T07:00", "note": f"trip {n}"})
        assert r.status_code == 201, r.text
        r = fix(client, pid, ("turkey", "raccoon")[n % 2])
        assert r.status_code == 201, r.text
        assert time.monotonic() - t0 < wait
        n += 1
    notes = [r[0] for r in sv.reader().execute("SELECT note FROM refills ORDER BY refill_id")]
    assert notes == [f"trip {i}" for i in range(n)]
    return n


def during(client, sv, job, wait=3.0):
    err, over = [], threading.Event()

    def run():
        try:
            job()
        except BaseException as e:                 # noqa: BLE001 (told to the test below)
            err.append(e)
        finally:
            over.set()
    t = threading.Thread(target=run, daemon=True)
    t.start()
    n = log_visits(client, sv, over, wait)
    t.join(60)
    assert not err, err
    return n


def test_changes_during_a_long_merge(tmp_path, monkeypatch):
    """Bringing in another server's results writes batch after batch for as long as it takes: longer here than a change
    waits, and still every change is saved."""
    src = photos_of(30, cam_folder="ridge")
    _, f = processed_backup(tmp_path, src)
    mine = server(tmp_path, "mine", src)
    mine.poll_once()
    for _ in range(3):
        pipeline.process_one(mine.reader(), mine.storages, mine.detector, mine.classifier, mine.settings)
    monkeypatch.setattr(db, "REQUEST_WAIT", 2)
    monkeypatch.setattr(merge, "BATCH", 2)
    real = merge._merge_photo

    def slow(*a, **k):
        time.sleep(0.1)
        return real(*a, **k)
    monkeypatch.setattr(merge, "_merge_photo", slow)
    c = TestClient(create_app(mine), raise_server_exceptions=False)
    staged, got = stage(mine.settings, f), {}
    assert during(c, mine, lambda: got.update(merge.apply(mine.settings, staged))) >= 3
    assert got["merged"] >= 50


def test_changes_while_photos_come_in_and_a_full_recount(client, svc, source, monkeypatch):
    monkeypatch.setattr(db, "REQUEST_WAIT", 3)
    for i in range(60):
        source.add(f"ridge/IMG_{i:04d}.JPG", T0 + timedelta(days=3, minutes=3 * i))

    def job():
        svc.poll_once()
        svc.request_recount()
        svc.work_once()
    during(client, svc, job)
    con = svc.reader()
    assert pipeline.queue_counts(con).get("queued") is None
    assert con.execute("SELECT count(*) FROM photos WHERE status = 'done'").fetchone()[0] == 72


def test_changes_during_a_self_check(client, svc):
    def job():
        con = db.connect(svc.settings.db_path)
        for _ in range(3):
            selfcheck.save(con, selfcheck.run(con, svc.settings))
        forecast.rebuild(con, svc.settings)
        con.close()
    during(client, svc, job)


def test_uploads_while_the_database_is_busy(lib, monkeypatch):  # noqa: F811
    sv, client, _ = lib
    imp = begin(client, files=2, size=4000).json()["id"]
    data = jpeg(T0)
    with held_by_a_process(sv.settings.db_path, 1.0):
        r = put(client, imp, "IMG_0001.JPG", data)
    assert r.status_code == 200 and r.json()["result"] == "added", r.text
    # longer than a request waits: the photo is in the storage already, so its place in the queue still follows
    monkeypatch.setattr(db, "REQUEST_WAIT", 0.2)
    with held_by_a_process(sv.settings.db_path, 1.0):
        r = put(client, imp, "IMG_0002.JPG", jpeg(T0 + timedelta(minutes=5)))
    assert r.status_code == 200 and r.json()["result"] == "added", r.text
    with held_by_a_process(sv.settings.db_path, 1.0):
        assert client.post(f"/api/v1/admin/uploads/{imp}/finish", headers=A).status_code == 200
    con = sv.reader()
    assert con.execute("SELECT count(*) FROM photos").fetchone()[0] == 2
    assert con.execute("SELECT state FROM imports WHERE import_id = ?", (imp,)).fetchone()[0] == "done"


# --------------------------------------------------------------------------- what follows a saved change, reads, the loops
def test_a_saved_setting_is_always_followed_through(client, svc, monkeypatch):
    """The location is saved, then every sighting's light is worked out again: the lock taken in between doesn't leave
    the one without the other."""
    monkeypatch.setattr(db, "REQUEST_WAIT", 0.2)
    real, took = svc._after_settings, []

    def after(old):
        cm = held_by_a_process(svc.settings.db_path, 1.0)
        cm.__enter__()
        took.append(cm)
        return real(old)
    monkeypatch.setattr(svc, "_after_settings", after)
    before = svc.reader().execute("SELECT group_concat(light) FROM sightings").fetchone()[0]
    r = client.put("/web/api/admin/settings", headers=A, json={"lat": 33.3, "lon": -108.45})
    took[0].__exit__(None, None, None)
    assert r.status_code == 200, r.text
    assert svc.reader().execute("SELECT group_concat(light) FROM sightings").fetchone()[0] != before


def test_reading_never_waits_for_a_write(client, svc):
    forecast.rebuild(svc.reader(), svc.settings)
    key = client.post("/api/v1/share-keys", headers=A, json={"label": "A friend", "scopes": ["forecast"]}).json()["token"]
    with held(svc.settings.db_path):
        t0 = time.monotonic()
        # a share key's first use notes when (last used), and a new choice of cameras is built and kept
        assert client.get("/api/v1/whoami", headers={"X-API-Token": key}).status_code == 200
        assert client.get("/api/v1/forecast?cameras=creek", headers=A).status_code == 200
        assert client.get("/web/api/season", headers=A).status_code == 200
        assert time.monotonic() - t0 < 5
    assert client.get("/api/v1/whoami", headers={"X-API-Token": key}).status_code == 200
    assert svc.reader().execute("SELECT last_used_at FROM share_keys").fetchone()[0] is not None


def test_a_busy_database_is_not_a_bad_photo(svc, source, monkeypatch):
    source.add("creek/late.JPG", T0 + timedelta(days=9))
    svc.poll_once()
    monkeypatch.setattr(db, "BACKGROUND_WAIT", 0.1)
    with held(svc.settings.db_path):
        for _ in range(8):
            with pytest.raises(sqlite3.OperationalError):
                pipeline.process_one(svc.reader(), svc.storages, svc.detector, svc.classifier, svc.settings)
    row = svc.reader().execute("SELECT status, attempts FROM photos WHERE path = 'creek/late.JPG'").fetchone()
    assert tuple(row) == ("queued", 0)


def test_the_worker_goes_on_after_an_error(svc, source, monkeypatch):
    import chforecast.service as service_mod
    monkeypatch.setattr(service_mod, "WORK_RETRY", 0.05)
    n = []

    def once():
        n.append(1)
        if len(n) == 1:
            raise sqlite3.OperationalError("database is locked")
        svc._stop.set()
        svc._wake.set()
    monkeypatch.setattr(svc, "work_once", once)
    t = threading.Thread(target=svc._work_loop, daemon=True)
    t.start()
    t.join(5)
    assert len(n) == 2


def rows_of(sv):
    con = sv.reader()
    return (con.execute("SELECT p.path, s.ts, s.label, s.count, s.confidence, s.score, s.light FROM sightings s "
                        "JOIN photos p USING (photo_id) ORDER BY 1, 3").fetchall(),
            con.execute("SELECT property_id, start_ts, end_ts, photos, animals_max, cameras, (SELECT group_concat(path) "
                        "FROM (SELECT DISTINCT p.path FROM sightings s JOIN photos p USING (photo_id) WHERE s.visit_id = "
                        "v.visit_id ORDER BY 1)) FROM visits v ORDER BY 2, 6").fetchall(),
            con.execute("SELECT path, ts, status FROM photos ORDER BY 1").fetchall())


@pytest.mark.parametrize("batch", [1, 3, 7])
@pytest.mark.parametrize("hours", [1, -1, 0.01, 30])
def test_photo_times_worked_out_in_batches_come_out_the_same(tmp_path, monkeypatch, batch, hours):
    """A clock change goes through a camera's photos some at a time (the lock is free in between): the same sightings,
    bursts and visits as in one go, with a second camera and mixed animals in the bursts."""
    import random
    from chforecast.models import Det

    class Mixed:
        n = 0

        def classify(self, crop):
            Mixed.n += 1
            r = random.Random(Mixed.n)
            return r.choice(["doe", "buck", "turkey", "raccoon"]), r.choice([0.45, 0.6, 0.72, 0.95]), "model"

    class Some:
        def detect(self, im):
            return [Det("animal", 0.9, (0.1, 0.1, 0.2, 0.2)), Det("animal", 0.8, (0.6, 0.5, 0.2, 0.3))]
    out = []
    for name in ("one", "many"):
        src, rnd, t = FakeSource(), random.Random(5), T0
        Mixed.n = 0
        for i in range(40):
            t += timedelta(seconds=rnd.choice([10, 20, 40, 300, 3590, 3600]))
            src.add(f"{rnd.choice(['creek', 'creek', 'ridge'])}/IMG_{rnd.randrange(10**6):06d}.JPG", t)
        sv = server(tmp_path, name, src)
        sv.detector, sv.classifier = Some(), Mixed()
        sv.poll_once()
        sv.work_once()
        con = sv.reader()
        con.execute("UPDATE cameras SET offset_hours = ? WHERE camera = 'creek'", (hours,))
        con.commit()
        monkeypatch.setattr(pipeline, "RETIME_BATCH", 10 ** 6 if name == "one" else batch)
        breaks = []
        con.execute("BEGIN IMMEDIATE")
        st = pipeline.retime_camera(con, "creek", sv.settings,
                                    between=lambda: (breaks.append(1), recount._immediate(con)))
        con.commit()
        assert bool(breaks) == (name == "many") and st["changed"] == st["photos"] > 20
        out.append([[tuple(r) for r in x] for x in rows_of(sv)])
    assert out[0] == out[1]


def test_ingest_of_nothing_new_is_harmless(svc):
    assert pipeline.ingest(svc.reader(), svc.source, svc.settings, entries=[Entry("creek/IMG_0000.JPG", 1)]) >= 0


# --------------------------------------------------------------------------- a fix is saved at once
class Steps(db.Connection):
    """Counts the statements of each write transaction. Statements, not seconds: the same on any machine."""
    longest = now = 0

    def _run(self, call, sql, args):
        before = self.in_transaction
        out = super()._run(call, sql, args)
        self.now = (self.now if before else 0) + 1 if self.in_transaction else 0
        type(self).longest = max(type(self).longest, self.now)
        return out


@pytest.fixture
def steps(monkeypatch):
    real = sqlite3.connect
    monkeypatch.setattr(Steps, "longest", 0)
    monkeypatch.setattr(db.sqlite3, "connect", lambda *a, **k: real(*a, **{**k, "factory": Steps}))
    return Steps


def season_of(tmp_path, n, gap_s, name="big"):
    """A server with n photos on one camera, gap_s apart, two boxes each."""
    sv = server(tmp_path, name, FakeSource())
    con = sv.reader()
    with con:
        con.execute("INSERT INTO cameras (camera, name, created_at) VALUES ('creek', 'Creek', '2026-10-01T00:00:00')")
        for i in range(n):
            ts = (T0 + timedelta(seconds=gap_s * i)).strftime(pipeline.ISO)
            pid = con.execute("INSERT INTO photos (path, size, status, camera, profile, cam_time, ts, ir, persons, "
                              "queued_at, processed_at) VALUES (?, 1, 'done', 'creek', 'x', ?, ?, 0, 0, ?, ?)",
                              (f"creek/{i}.jpg", ts, ts, ts, ts)).lastrowid
            for k in range(2):
                con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) "
                            "VALUES (?, 'animal', 0.9, ?, 0.3, 0.2, 0.2, 'doe', 0.8, 'model')", (pid, 0.1 + 0.5 * k))
    corrections.recount_around(con, sv.settings, [r[0] for r in con.execute("SELECT photo_id FROM photos")])
    return sv


def test_a_long_visit_is_fixed_in_one_short_write(tmp_path, steps):
    """The work of a fix grows with its photos by a few statements each, never with their square nor with the boxes: the
    old way took over 30 a photo for this visit, and as many reads again of every photo within hours."""
    used = {}
    for n in (40, 160):
        sv = season_of(tmp_path, n, 20, f"visit{n}")
        steps.longest = 0
        c = corrections.apply(sv.reader(), sv.settings, sv.classifier, {"visit_id": 1}, "buck")
        assert c["photos"] == n and c["boxes"] == 2 * n
        used[n] = steps.longest
    assert used[160] < 160 * 8 + 60, used
    assert used[160] < used[40] * 4.5, used


def test_no_job_holds_the_lock_for_long(tmp_path, steps):
    """Every job over a whole season (here 400 photos) ends its write every few photos: the most statements in one write
    stays the same however long the season is. A new job that writes everything in one go fails here."""
    most = {}
    for n in (150, 400):
        sv = season_of(tmp_path, n, 400, f"season{n}")
        con, s = sv.reader(), sv.settings

        def job(name, fn):
            steps.longest = 0
            fn()
            most[name, n] = steps.longest
        s.min_animal_conf = 0.95                                 # every photo's counts change
        job("recount", lambda: recount.recount(con, s, requeue=False))
        s.min_animal_conf = 0.5
        job("recount back", lambda: recount.recount(con, s, requeue=False))
        with con:
            con.execute("UPDATE detections SET label = 'turkey'")
        job("relabeled photos", lambda: teach.recount_photos(con, s, range(1, n + 1)))
        with sv.writer() as c:
            c.execute("UPDATE cameras SET offset_hours = 1")
            sv.request_retime(c, ["creek"])
        sv._retime_wanted.set()
        job("photo times", lambda: sv._retime(con))
        assert con.execute("SELECT min(ts) FROM photos").fetchone()[0] == "2026-10-03T07:00:00"
        job("self-check", lambda: selfcheck.save(con, selfcheck.run(con, s)))
        job("forecast", lambda: forecast.rebuild(con, s))
    for name in {k for k, _ in most}:
        assert most[name, 400] <= max(20, most[name, 150] * 1.3), (name, most)
        assert most[name, 400] < 1500, (name, most)


def test_the_answer_to_a_fix_waits_for_nothing_else(client, svc, monkeypatch):
    """Learning from it, the re-check and the forecast are other threads' work: none of it runs before the answer."""
    def never(*a, **k):
        raise AssertionError("done before the answer")
    for obj, name in ((corrections, "learn"), (corrections, "refresh_examples"), (forecast, "rebuild"),
                      (selfcheck, "run"), (recount, "recount"), (teach, "train"), (pipeline, "relight")):
        monkeypatch.setattr(obj, name, never)
    assert fix(client, first_photo(svc)).status_code == 201
    assert svc._learn_wanted.is_set() and svc._forecast_wanted.is_set()      # they know


def test_a_quick_second_fix_and_a_closed_page_lose_nothing(client, svc):
    pid = first_photo(svc)
    got = []
    ts = [threading.Thread(target=lambda lab=lab: got.append(fix(client, pid, lab).status_code))
          for lab in ("turkey", "raccoon", "buck", "coyote")]
    for t in ts:                                                 # nobody waits for the answers
        t.start()
    for t in ts:
        t.join(20)
    con = svc.reader()
    assert got == [201] * 4
    last = con.execute("SELECT label FROM corrections ORDER BY correction_id DESC LIMIT 1").fetchone()[0]
    assert [r[0] for r in con.execute("SELECT label FROM sightings WHERE photo_id = ?", (pid,))] == [last]
    assert con.execute("SELECT count(*) FROM corrections").fetchone()[0] == 4


@pytest.mark.parametrize("seed", range(6))
def test_counting_only_whats_near_gives_what_counting_everything_gives(tmp_path, seed):
    """recount_labels after fixes on mixed photos, bursts, several cameras and properties: a full recount after it
    finds nothing to change, and the visits are the ones a rebuild from nothing gives."""
    import random
    rnd, sv = random.Random(seed), server(tmp_path, "s", FakeSource())
    con, s, t = sv.reader(), sv.settings, T0
    labels = ["doe", "buck", "turkey", "raccoon", "none"]
    with con:
        con.execute("INSERT INTO properties (property_id, name, created_at) VALUES (2, 'North', '2026-10-01T00:00:00')")
        for cam, prop in (("creek", 1), ("ridge", 1), ("field", 2)):
            con.execute("INSERT INTO cameras (camera, name, property_id, created_at) VALUES (?, ?, ?, '2026-10-01T00:00:00')",
                        (cam, cam, prop))
        for i in range(90):
            t += timedelta(seconds=rnd.choice([0, 15, 40, 60, 61, 300, 600, 601, 4000]))
            cam, ts = rnd.choice(["creek", "ridge", "field"]), t.strftime(pipeline.ISO)
            pid = con.execute("INSERT INTO photos (path, size, status, camera, profile, cam_time, ts, ir, persons, queued_at, "
                              "processed_at) VALUES (?, 1, ?, ?, 'x', ?, ?, 0, 0, ?, ?)",
                              (f"{cam}/{i}.jpg", rnd.choice(["done"] * 12 + ["duplicate"]), cam, ts, ts, ts, ts)).lastrowid
            for k in range(rnd.randrange(4)):
                con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source, "
                            "alt_label, alt_prob) VALUES (?, 'animal', ?, ?, ?, 0.2, 0.2, ?, ?, 'model', 'none', 0.1)",
                            (pid, rnd.choice([0.3, 0.7, 0.9]), rnd.random() * 0.8, rnd.random() * 0.8,
                             rnd.choice(labels), rnd.choice([0.4, 0.7, 0.95])))
    recount.recount(con, s, requeue=False)
    done = []
    for _ in range(12):
        pid, only = rnd.randrange(1, 91), None
        others = lambda: sorted(tuple(r) for r in con.execute(  # noqa: E731
            "SELECT photo_id, label, count, confidence, score, id_source FROM sightings WHERE photo_id != ?", (pid,)))
        had = others()
        try:
            if done and rnd.random() < 0.25:
                corrections.undo(con, s, done.pop())
            else:
                v = con.execute("SELECT visit_id FROM sightings WHERE photo_id = ?", (pid,)).fetchone()
                target = {"visit_id": v[0]} if v and rnd.random() < 0.5 else {"photo_id": pid}
                only = "photo_id" in target
                done.append(corrections.apply(con, s, sv.classifier, target, rnd.choice([*labels, "person", "elk"]),
                                              rnd.choice([None, 1, 2]))["correction_id"])
        except LookupError:
            continue
        assert not only or others() == had               # a fix of one photo: no other photo counts as anything else
        assert recount.recount(con, s, requeue=False)["changed"] == 0
        visits = lambda: sorted(tuple(r) for r in con.execute(  # noqa: E731
            "SELECT property_id, start_ts, end_ts, photos, animals_max, bucks, does, cameras, best_photo_id FROM visits"))
        mine = visits()
        assert con.execute("SELECT count(*) FROM sightings WHERE visit_id IS NULL OR visit_id NOT IN "
                           "(SELECT visit_id FROM visits)").fetchone()[0] == 0
        with con:
            con.execute("SAVEPOINT x")
            pipeline.regroup_all(con, s)
            fresh = visits()
        # the same visits; animals_max's order can differ for a tie
        assert [(*m[:4], sorted(__import__("json").loads(m[4]).items()), *m[5:]) for m in mine] == \
            [(*m[:4], sorted(__import__("json").loads(m[4]).items()), *m[5:]) for m in fresh]


def test_the_lock_test_would_catch_a_job_in_one_write(tmp_path, steps, monkeypatch):
    """The old photo-time update (a camera's whole season in one write) does fail test_no_job_holds_the_lock_for_long."""
    monkeypatch.setattr(pipeline, "RETIME_BATCH", 10 ** 6)
    most = {}
    for n in (150, 400):
        sv = season_of(tmp_path, n, 400, f"one{n}")
        with sv.writer() as c:
            c.execute("UPDATE cameras SET offset_hours = 1")
            sv.request_retime(c, ["creek"])
        sv._retime_wanted.set()
        steps.longest = 0
        sv._retime(sv.reader())
        most[n] = steps.longest
    assert most[400] > most[150] * 2


def test_a_season_keeps_its_photo_index(svc):
    """Without it every photo counted again reads the whole season's sightings: that is what held the lock so long."""
    plan = " ".join(r[3] for r in svc.reader().execute(
        "EXPLAIN QUERY PLAN SELECT * FROM sightings WHERE photo_id IN (1, 2, 3)"))
    assert "SEARCH" in plan and "sightings_photo" in plan


def test_a_password_shown_once_isnt_lost_to_a_busy_database(client, svc, monkeypatch):
    monkeypatch.setattr(db, "REQUEST_WAIT", 0.2)
    turn_on = lambda: client.put("/web/api/admin/sftp", headers=A, json={"enabled": True})  # noqa: E731
    with held(svc.settings.db_path):
        assert turn_on().status_code == 503
    assert not svc.inbox.login.summary()["user"]                 # none made while it couldn't be shown
    r = turn_on()
    assert r.status_code == 200 and r.json()["password"]
