"""Recount from stored detections, the repeat-detection filter and the "none" override, on synthetic data."""
import json
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import cli, db, pipeline, recount, repeats
from chforecast.api import create_app
from chforecast.models import Det

A = {"X-API-Token": "test-token"}


class ColorDetector:
    """Boxes by the photo's red value (the fake source paints whole photos one color): {red: [Det, ...]}."""

    def __init__(self, table):
        self.table = table

    def detect(self, im):
        r = im.getpixel((5, 5))[0]
        return list(self.table[min(self.table, key=lambda k: abs(k - r))])


class NoneClassifier:
    """Says "none" (not sure) with "deer" as the runner-up for every crop."""

    def classify_full(self, crop):
        return "none", 0.40, "model", "deer", 0.35


def make_service(settings, source, table, classifier=None):
    from chforecast.service import Service

    from .conftest import FakeClassifier
    return Service(settings, detector=ColorDetector(table), classifier=classifier or FakeClassifier(), source=source)


def run(svc):
    svc.poll_once()
    return svc.work_once()


def visits(svc):
    return [tuple(r) for r in svc.reader().execute("SELECT start_ts, end_ts, photos FROM visits ORDER BY start_ts")]


BOX = (0.2, 0.2, 0.3, 0.3)
TABLE = {50: [Det("animal", 0.65, BOX), Det("animal", 0.55, (0.7, 0.7, 0.1, 0.1))],
         150: [Det("animal", 0.95, BOX)]}


@pytest.fixture
def svc(settings, source):
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6, 0), color=(50, 50, 50))
    source.add("feeder/b.jpg", datetime(2026, 11, 1, 6, 5), color=(150, 150, 150))
    source.add("feeder/c.jpg", datetime(2026, 11, 1, 8, 0), color=(50, 50, 50))
    s = make_service(settings, source, TABLE)
    run(s)
    return s


def test_recount_follows_threshold_without_the_models(svc):
    assert visits(svc) == [("2026-11-01T06:00:00", "2026-11-01T06:05:00", 2), ("2026-11-01T08:00:00", "2026-11-01T08:00:00", 1)]
    svc.detector = None                                   # raising the threshold needs no model at all
    svc.settings.min_animal_conf = 0.7
    st = recount.recount(svc.reader(), svc.settings)
    assert st["changed"] == 2 and st["requeued"] == 0
    assert visits(svc) == [("2026-11-01T06:05:00", "2026-11-01T06:05:00", 1)]
    assert svc.reader().execute("SELECT count(*) FROM detections").fetchone()[0] == 5      # boxes are kept
    assert recount.recount(svc.reader(), svc.settings)["changed"] == 0                     # nothing left to do
    svc.settings.min_animal_conf = 0.6                    # back again: the same visits as the worker made
    recount.recount(svc.reader(), svc.settings)
    assert visits(svc) == [("2026-11-01T06:00:00", "2026-11-01T06:05:00", 2), ("2026-11-01T08:00:00", "2026-11-01T08:00:00", 1)]
    last = json.loads(db.get_meta(svc.reader(), "last_recount"))
    assert last["full"] is True and db.get_meta(svc.reader(), "count_rules") == str(recount.RULES_VERSION)


def test_lower_threshold_requeues_photos_with_unclassified_boxes(svc):
    svc.settings.min_animal_conf = 0.5                    # the 0.55 boxes were never classified
    st = recount.recount(svc.reader(), svc.settings, requeue=False)
    assert st["needs_models"] == 2 and st["requeued"] == 0 and pipeline.queue_counts(svc.reader()) == {"done": 3}
    st = recount.recount(svc.reader(), svc.settings)
    assert st["requeued"] == 2 and pipeline.queue_counts(svc.reader()) == {"done": 1, "queued": 2}
    assert svc.work_once() == 2                           # the worker classifies them now
    n = svc.reader().execute("SELECT sum(count) FROM sightings").fetchone()[0]
    assert n == 5 and len(visits(svc)) == 2


def test_settings_change_recounts_on_the_worker(svc):
    svc._selfcheck_wanted.clear()
    svc.update_settings({"min_animal_conf": 0.7})
    assert svc.recount_pending
    assert not svc._selfcheck_wanted.is_set()             # not before the recount: it would check the old counts
    svc.work_once()
    assert not svc.recount_pending and visits(svc) == [("2026-11-01T06:05:00", "2026-11-01T06:05:00", 1)]
    # every count may have changed: the self-check runs again, on the new ones
    assert svc._selfcheck_wanted.is_set()
    svc._selfcheck_wanted.clear()
    svc.update_settings({"repeat_filter": not svc.settings.repeat_filter})
    svc.work_once()
    assert svc._selfcheck_wanted.is_set()


def test_strong_box_overrides_unsure_none(settings, source):
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6, 0), color=(50, 50, 50))
    source.add("feeder/b.jpg", datetime(2026, 11, 1, 9, 0), color=(150, 150, 150))
    svc = make_service(settings, source, {50: [Det("animal", 0.7, BOX)], 150: [Det("animal", 0.95, BOX)]},
                       NoneClassifier())
    run(svc)
    rows = svc.reader().execute("SELECT label, alt_label FROM detections").fetchall()
    assert {tuple(r) for r in rows} == {("none", "deer")}                 # stored as the classifier said
    sight = svc.reader().execute("SELECT ts, label FROM sightings").fetchall()
    assert [tuple(r) for r in sight] == [("2026-11-01T09:00:00", "deer")]  # only the 0.95 box counts


def test_old_none_rows_without_runner_up_are_reprocessed(settings, source):
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6, 0), color=(150, 150, 150))
    svc = make_service(settings, source, {150: [Det("animal", 0.95, BOX)]}, NoneClassifier())
    run(svc)
    with svc.writer() as con:                             # as a run from before schema 3 left it
        con.execute("UPDATE detections SET alt_label = NULL, alt_prob = NULL")
        con.execute("DELETE FROM sightings")
        con.execute("DELETE FROM visits")
    st = recount.recount(svc.reader(), svc.settings)
    assert st["requeued"] == 1
    svc.work_once()
    assert [r[0] for r in svc.reader().execute("SELECT label FROM sightings")] == ["deer"]


def test_recount_alongside_an_open_reader(svc, settings):
    other = db.connect(settings.db_path)                  # e.g. the API in the middle of a read
    other.execute("BEGIN")
    before = other.execute("SELECT count(*) FROM sightings").fetchone()[0]
    svc.settings.min_animal_conf = 0.7
    recount.recount(svc.reader(), svc.settings, batch=1)  # one photo per transaction
    assert other.execute("SELECT count(*) FROM sightings").fetchone()[0] == before   # its snapshot holds
    other.rollback()
    assert other.execute("SELECT count(*) FROM sightings").fetchone()[0] == 1
    other.close()


# --------------------------------------------------------------------------- repeat-detection filter
STATIC = (0.02, 0.40, 0.05, 0.10)      # a bucket at the left edge
FEEDER = (0.40, 0.40, 0.20, 0.30)      # where deer stand to feed
BED = (0.70, 0.55, 0.15, 0.10)         # where a deer beds down for hours


def scene(con, days=4, static_days=None):
    """A camera with photos every 40 minutes for days days. The static object is boxed in 7 of 10 photos (on the
    days in static_days, default all); deer feed in every 5th photo; on day 2 a deer beds for 3 hours (a burst of
    photos 9 minutes apart). Returns {name: [det_id, ...]} of classified boxes."""
    con.execute("INSERT INTO cameras (camera, name, created_at) VALUES ('cam', 'Cam', '2026-01-01')")
    out = {"static": [], "feeder": [], "feeder_sure": [], "bed": []}
    t0 = datetime(2026, 10, 1, 0, 10)
    static_days = range(days) if static_days is None else static_days

    def photo(t, k):
        pid = con.execute("INSERT INTO photos (path, size, status, camera, ts, ir, queued_at) VALUES "
                          "(?, 1, 'done', 'cam', ?, 0, '')", (f"cam/{k}.jpg", t.strftime(pipeline.ISO))).lastrowid
        return pid

    def box(pid, b, conf, label="raccoon"):
        return con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) "
                           "VALUES (?, 'animal', ?, ?, ?, ?, ?, ?, 0.8, 'model')",
                           (pid, conf, *b, label if conf >= 0.6 else None, )).lastrowid
    k = 0
    for i in range(days * 36):
        t = t0 + timedelta(minutes=40 * i)
        pid = photo(t, k)
        k += 1
        if (t - t0).days in static_days and i % 10 < 7:
            conf = 0.65 if i % 2 else 0.35                # scores near the threshold, as static objects do
            d = box(pid, (STATIC[0] + 0.003 * (i % 3), *STATIC[1:]), conf)
            if conf >= 0.6:
                out["static"].append(d)
        if i % 5 == 0:
            out["feeder"].append(box(pid, FEEDER, 0.8, "doe"))
            out["feeder_sure"].append(box(pid, FEEDER, 0.95, "doe"))
    bed0 = t0 + timedelta(days=1, hours=12, minutes=3)
    for j in range(20):
        out["bed"].append(box(photo(bed0 + timedelta(minutes=9 * j), k), BED, 0.85, "doe"))
        k += 1
    return out


def test_repeat_filter_marks_scenery_not_animals(settings):
    con = db.init(settings.db_path)
    with con:
        ids = scene(con)
    marked = repeats.find(con, settings)
    assert set(ids["static"]) <= marked                                     # the bucket, every day
    assert not marked & set(ids["feeder"] + ids["feeder_sure"] + ids["bed"])  # feeding and bedded deer stay


def test_repeat_filter_needs_several_days(settings):
    con = db.init(settings.db_path)
    with con:
        ids = scene(con, days=4, static_days=[1, 2])        # only 2 days: not enough to call it scenery
    assert not repeats.find(con, settings) & set(ids["static"])


def test_repeat_filter_never_marks_very_sure_boxes(settings):
    con = db.init(settings.db_path)
    with con:
        ids = scene(con)
        con.execute(f"UPDATE detections SET conf = 0.93 WHERE det_id IN ({','.join(map(str, ids['static']))})")
    assert not repeats.find(con, settings) & set(ids["static"])


def test_recount_flags_repeats_and_keeps_boxes(settings):
    con = db.init(settings.db_path)
    with con:
        ids = scene(con)
    st = recount.recount(con, settings)
    assert st["repeat_set"] >= len(ids["static"])
    flagged = {r[0] for r in con.execute("SELECT det_id FROM detections WHERE flag = 'repeat'")}
    assert set(ids["static"]) <= flagged
    labels = {r[0] for r in con.execute("SELECT DISTINCT label FROM sightings")}
    assert labels == {"doe"}                                # the "raccoon" bucket isn't counted
    n_boxes = con.execute("SELECT count(*) FROM detections").fetchone()[0]
    settings.repeat_filter = False                          # off: flags cleared, the bucket counts again
    st = recount.recount(con, settings)
    assert st["repeat_cleared"] == len(flagged) and not con.execute(
        "SELECT count(*) FROM detections WHERE flag IS NOT NULL").fetchone()[0]
    assert {r[0] for r in con.execute("SELECT DISTINCT label FROM sightings")} == {"doe", "raccoon"}
    assert con.execute("SELECT count(*) FROM detections").fetchone()[0] == n_boxes


def test_recount_around_new_photos_only_touches_their_window(settings):
    con = db.init(settings.db_path)
    with con:
        scene(con, days=8)
    recount.recount(con, settings)
    st = recount.recount(con, settings, around=[("cam", "2026-10-01T00:10:00")])
    total = con.execute("SELECT count(*) FROM photos").fetchone()[0]
    assert 0 < st["photos"] < total and st["changed"] == 0


# --------------------------------------------------------------------------- schema, CLI, web app
def test_v2_database_gets_the_new_columns(tmp_path):
    path = tmp_path / "v2.db"
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO meta VALUES ('schema_version', '2');
        CREATE TABLE detections (det_id INTEGER PRIMARY KEY, photo_id INTEGER NOT NULL, cat TEXT NOT NULL,
            conf REAL NOT NULL, x REAL NOT NULL, y REAL NOT NULL, w REAL NOT NULL, h REAL NOT NULL, label TEXT,
            label_prob REAL, label_source TEXT);
        INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label) VALUES (1, 'animal', 0.9, 0, 0, 1, 1, 'doe');
    """)
    con.close()
    con = db.init(path)
    cols = {r[1] for r in con.execute("PRAGMA table_info(detections)")}
    assert {"alt_label", "alt_prob", "flag"} <= cols and db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION)
    assert tuple(con.execute("SELECT label, flag FROM detections").fetchone()) == ("doe", None)
    db.init(path).close()


def test_cli_recount_uses_web_app_settings(svc, settings, monkeypatch, capsys):
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls: settings.__class__(
        data_dir=settings.data_dir, tz=settings.tz, weather_enabled=False)))
    svc.update_settings({"min_animal_conf": 0.7})        # saved in the database, as the web app does
    cli.main(["recount"])
    out = json.loads(capsys.readouterr().out)
    assert out["min_animal_conf"] == 0.7 and out["changed"] == 2
    assert db.get_meta(svc.reader(), "counts_changed_at")


def test_server_rebuilds_forecast_after_outside_recount(svc, monkeypatch):
    from chforecast import forecast
    calls = []
    monkeypatch.setattr(forecast, "rebuild", lambda con, s: calls.append(1))
    svc.work_once()                                       # built within the hour, nothing new: no rebuild
    assert calls == []
    with svc.writer() as con:
        db.set_meta(con, "counts_changed_at", "2999-01-01T00:00:00")   # as `chforecast recount` leaves it
    svc.work_once()
    assert calls == [1]


def test_web_app_recount_button_is_admin_only(svc):
    client = TestClient(create_app(svc))
    r = client.post("/web/api/admin/recount", headers=A)
    assert r.status_code == 200 and r.json()["recount"]["pending"] is True
    svc.work_once()
    r = client.get("/web/api/admin/settings", headers=A).json()
    assert r["recount"]["pending"] is False and r["recount"]["last"]["full"] is True
    k = client.post("/api/v1/share-keys", headers=A, json={"label": "n", "scopes": ["forecast", "activity"]}).json()
    assert client.post("/web/api/admin/recount", headers={"X-API-Token": k["token"]}).status_code == 403
    r = client.put("/web/api/admin/settings", headers=A, json={"repeat_filter": False}).json()
    assert r["values"]["repeat_filter"] is False and r["recount"]["pending"] is True


def snapshot(svc):
    con = svc.reader()
    return ([tuple(r) for r in con.execute("SELECT photo_id, status FROM photos ORDER BY photo_id")],
            [tuple(r) for r in con.execute("SELECT photo_id, ts, label, count FROM sightings ORDER BY photo_id")],
            visits(svc), con.execute("SELECT count(*) FROM detections").fetchone()[0])


def test_restored_old_database_without_the_photos_keeps_every_done_photo(settings, source):
    """A database from before schema 3, restored on a server whose photo source isn't set yet: the first start's
    full recount queues the old "none" boxes again for the models, the photos can't be read, and they used to end
    up 'error' with their results gone (done 18,840 became 18,782 done and 58 failed). Now they stay done, results
    and all, and are processed again once the photos can be read."""
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6, 0), color=(150, 150, 150))
    source.add("feeder/b.jpg", datetime(2026, 11, 1, 9, 0), color=(50, 50, 50))
    svc = make_service(settings, source, {150: [Det("animal", 0.95, BOX)], 50: [Det("animal", 0.9, BOX)]})
    run(svc)
    with svc.writer() as con:                             # as a run from before schema 3 left it: no runner-up
        con.execute("UPDATE detections SET label = 'none', alt_label = NULL, alt_prob = NULL "
                    "WHERE photo_id = (SELECT photo_id FROM photos WHERE path = 'feeder/a.jpg')")
        con.execute("DELETE FROM meta WHERE key = 'count_rules'")
    recount.recount(svc.reader(), svc.settings, requeue=False)   # its sightings as the old server had them
    before = snapshot(svc)
    files, source.files = source.files, {}                # the photo source isn't set: nothing can be read
    if db.get_meta(svc.reader(), "count_rules") != str(recount.RULES_VERSION):
        svc.request_recount()                             # what start() does
    for _ in range(5):
        svc.poll_once()
        svc.work_once()
    assert pipeline.queue_counts(svc.reader()) == {"done": 2}
    assert snapshot(svc) == before                        # results, sightings and visits as they were
    source.files = files                                  # the photos are back (the source is set)
    svc.update_settings({"source": "local:/elsewhere"})
    svc.source = source
    svc.poll_once()
    svc.work_once()                                       # the recount queues it again...
    svc.work_once()                                       # ...and the worker, woken, processes it
    assert pipeline.queue_counts(svc.reader()) == {"done": 2}
    assert svc.reader().execute("SELECT label FROM detections d JOIN photos p USING (photo_id) "
                                "WHERE p.path = 'feeder/a.jpg'").fetchone()[0] == "doe"     # processed again


def test_failed_photos_are_tried_again_when_the_source_is_back(settings, source):
    """New photos that failed while their files couldn't be read are queued again on the next start, after the
    source changes and when it answers again."""
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6, 0), color=(150, 150, 150))
    svc = make_service(settings, source, {150: [Det("animal", 0.95, BOX)]})
    svc.poll_once()
    files, source.files = dict(source.files), {}
    source.read = lambda path: (_ for _ in ()).throw(OSError("offline"))
    for _ in range(3):
        svc.work_once()
    assert pipeline.queue_counts(svc.reader()) == {"error": 1}
    del source.read
    source.files = files
    svc.poll_once()                                       # an ordinary poll: not tried again
    assert pipeline.queue_counts(svc.reader()) == {"error": 1}
    real = source.list
    source.list = lambda: (_ for _ in ()).throw(OSError("offline"))
    svc.poll_once()
    assert svc.last_poll_error
    source.list = real
    svc.poll_once()                                       # it answers again
    assert pipeline.queue_counts(svc.reader()) == {"queued": 1}
    svc.work_once()
    assert pipeline.queue_counts(svc.reader()) == {"done": 1}


def test_a_new_server_tries_failed_photos_again(settings, source):
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6, 0), color=(150, 150, 150))
    svc = make_service(settings, source, {150: [Det("animal", 0.95, BOX)]})
    svc.poll_once()
    with svc.writer() as con:
        con.execute("UPDATE photos SET status = 'error', attempts = 3, error = 'offline'")
    again = make_service(settings, source, {150: [Det("animal", 0.95, BOX)]})    # restarted
    again.poll_once()
    again.work_once()
    assert pipeline.queue_counts(again.reader()) == {"done": 1}
