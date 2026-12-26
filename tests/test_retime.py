"""A time zone or camera clock change works the photo times out again from the stored camera times (photos.cam_time)
and rebuilds sightings and visits from the stored detections: no photo is read or processed again, and the result
is the same as processing every photo again with the new setting."""
import json
import logging
import shutil
import subprocess
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from chforecast import forecast, progress
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.models import Det
from chforecast.service import Service

from .conftest import FakeClassifier, FakeSource

H = {"Authorization": "Bearer test-token"}

# camera stamps on both sides of both DST changes (America/Denver and America/Chicago: 2026-03-08 02:00 and
# 2026-11-01 02:00), including the hour that doesn't exist in spring and the one that happens twice in fall; bursts
# close enough to make visits, on several days, so the repeat filter has something to look at
STAMPS = [datetime(2026, 3, d, h, m) for d in (6, 7, 8, 9) for h, m in ((1, 0), (1, 40), (2, 10), (2, 30), (3, 5),
                                                                      (6, 0), (6, 5), (18, 0))] + \
         [datetime(2026, 10, d, h, m) for d in (30, 31) for h, m in ((0, 55), (1, 30), (6, 0), (19, 0))] + \
         [datetime(2026, 11, d, h, m) for d in (1, 2) for h, m in ((0, 55), (1, 0), (1, 30), (1, 59), (2, 0),
                                                                    (2, 20), (6, 0), (6, 10), (17, 30))]
CAMERAS = {"plain": ("local", 0), "dst": ("always_dst", 0), "std": ("always_std", 0), "shift": ("local", 1.5),
           "both": ("always_dst", -2)}


class CountingDetector:
    """An animal in every photo, at a spot and score that depend on the photo's color (so some boxes repeat and
    some don't); counts how many photos it saw."""
    def __init__(self):
        self.calls = 0

    def detect(self, im):
        self.calls += 1
        r = im.getpixel((5, 5))[0]
        if r % 3 == 0:
            return [Det("animal", 0.7, (0.1, 0.1, 0.2, 0.2))]                 # the same spot: a repeat candidate
        return [Det("animal", 0.95, (0.3 + (r % 7) / 20, 0.3, 0.2, 0.3)), Det("animal", 0.8, (0.05, 0.6, 0.1, 0.1))]


def fill(source: FakeSource):
    for k, cam in enumerate(CAMERAS):       # each camera's photos its own (a file in two cameras would be a copy)
        for i, t in enumerate(STAMPS):
            source.add(f"{cam}/{i:03d}.jpg", t, color=(30 + (i * 7 + len(cam)) % 200, 120 + 8 * k, 60))


def make(tmp_path, name, tz="America/Denver", repeat_filter=True):
    s = Settings(data_dir=tmp_path / name, source="local:" + str(tmp_path / "photos"), tz=tz, weather_enabled=False,
                 api_token="test-token", lat=40.0, lon=-100.0, repeat_filter=repeat_filter)
    src = FakeSource()
    fill(src)
    return Service(s, detector=CountingDetector(), classifier=FakeClassifier(), source=src)


def set_clocks(svc, clocks):
    with svc.writer() as c:
        for cam, (clock, off) in clocks.items():
            c.execute("UPDATE cameras SET clock = ?, offset_hours = ? WHERE camera = ?", (clock, off, cam))


def reprocessed(tmp_path, name, tz, clocks, repeat_filter=True):
    """The reference: every photo processed from scratch with these settings."""
    svc = make(tmp_path, name, tz, repeat_filter)
    svc.poll_once()
    set_clocks(svc, clocks)
    svc.work_once()
    return svc


def outcome(svc) -> dict:
    con = svc.reader()
    photos = sorted(tuple(r) for r in con.execute("SELECT path, status, cam_time, ts FROM photos"))
    sightings = sorted(tuple(r) for r in con.execute(
        "SELECT p.path, s.ts, s.camera, s.label, s.count, round(s.confidence, 6), round(s.score, 6), s.id_source, "
        "s.light, s.moon FROM sightings s JOIN photos p USING (photo_id)"))
    visits = sorted(tuple(r) for r in con.execute(
        "SELECT v.start_ts, v.end_ts, v.photos, v.animals_max, v.bucks, v.does, v.cameras, p.path, "
        "(SELECT group_concat(pp.path) FROM (SELECT DISTINCT ph.path FROM sightings ss JOIN photos ph "
        "USING (photo_id) WHERE ss.visit_id = v.visit_id ORDER BY ph.path) pp) "
        "FROM visits v LEFT JOIN photos p ON p.photo_id = v.best_photo_id"))
    flags = sorted(tuple(r) for r in con.execute(
        "SELECT p.path, d.det_id - (SELECT min(det_id) FROM detections WHERE photo_id = d.photo_id), d.flag "
        "FROM detections d JOIN photos p USING (photo_id)"))
    return {"photos": photos, "sightings": sightings, "visits": visits, "flags": flags}


def same(a: dict, b: dict):
    for k in a:
        assert a[k] == b[k], k


@pytest.mark.parametrize("repeat_filter", [True, False])
def test_recomputed_times_match_a_full_reprocess(tmp_path, repeat_filter):
    svc = make(tmp_path, "live", repeat_filter=repeat_filter)
    svc.poll_once()
    svc.work_once()
    seen = svc.detector.calls
    assert seen == len(CAMERAS) * len(STAMPS)
    client = TestClient(create_app(svc))
    # 1. camera clocks and offsets change (the web form): every mode, offsets either way
    for cam, (clock, off) in CAMERAS.items():
        r = client.patch(f"/api/v1/cameras/{cam}", headers=H, json={"clock": clock, "offset_hours": off})
        assert r.status_code == 200
    assert svc.reader().execute("SELECT count(*) FROM photos WHERE status != 'done'").fetchone()[0] == 0
    svc.work_once()
    ref = reprocessed(tmp_path, "ref1", "America/Denver", CAMERAS, repeat_filter)
    got = outcome(svc)
    same(got, outcome(ref))
    assert got["sightings"] and len(got["visits"]) > 5
    if repeat_filter:
        assert any(f for *_, f in got["flags"]) and not all(f for *_, f in got["flags"])
    # 2. then the time zone changes
    svc.update_settings({"tz": "America/Chicago"})
    svc.work_once()
    same(outcome(svc), outcome(reprocessed(tmp_path, "ref2", "America/Chicago", CAMERAS, repeat_filter)))
    # 3. and back to every camera on local time (the times as stamped)
    for cam in CAMERAS:
        client.patch(f"/api/v1/cameras/{cam}", headers=H, json={"clock": "local", "offset_hours": 0})
    svc.work_once()
    same(outcome(svc), outcome(reprocessed(tmp_path, "ref3", "America/Chicago", {}, repeat_filter)))
    assert svc.detector.calls == seen                  # not one photo was run through the detector again


def test_time_zone_change_updates_times_without_requeueing(service, source, monkeypatch):
    source.add("feeder/a.jpg", datetime(2026, 1, 10, 7, 0))        # standard time
    source.add("feeder/b.jpg", datetime(2026, 7, 10, 7, 0))        # daylight time
    source.add("north/c.jpg", datetime(2026, 1, 10, 7, 0), color=(90, 140, 60))     # not a copy of a.jpg
    service.poll_once()
    service.work_once()
    with service.writer() as c:
        c.execute("UPDATE cameras SET clock = 'always_dst' WHERE camera = 'feeder'")
    rebuilt = []
    monkeypatch.setattr(forecast, "rebuild", lambda con, s: rebuilt.append(1))
    service.last_forecast_at = datetime.now()                      # not due by itself
    service._forecast_stamp = "9999"
    service.update_settings({"tz": "America/Chicago"})
    con = service.reader()
    assert con.execute("SELECT count(*) FROM photos WHERE status != 'done'").fetchone()[0] == 0
    assert service.retime_pending
    assert service.work_once() == 0                                 # nothing processed
    assert not service.retime_pending and rebuilt == [1]            # the forecast follows
    ts = dict(con.execute("SELECT path, ts FROM photos").fetchall())
    assert ts == {"feeder/a.jpg": "2026-01-10T06:00:00", "feeder/b.jpg": "2026-07-10T07:00:00",
                  "north/c.jpg": "2026-01-10T07:00:00"}
    st = sorted(tuple(r) for r in con.execute("SELECT camera, ts FROM sightings"))
    assert st == [("feeder", "2026-01-10T06:00:00"), ("feeder", "2026-07-10T07:00:00"),
                  ("north", "2026-01-10T07:00:00")]
    vis = sorted(tuple(r) for r in con.execute("SELECT start_ts, cameras FROM visits"))
    assert vis == [("2026-01-10T06:00:00", "feeder"), ("2026-01-10T07:00:00", "north"),
                   ("2026-07-10T07:00:00", "feeder")]
    assert con.execute("SELECT value FROM meta WHERE key = 'retime_pending'").fetchone()[0] == "{}"


def test_camera_clock_change_updates_times_without_requeueing(service, source, monkeypatch):
    source.add("feeder/a.jpg", datetime(2026, 1, 10, 7, 0))
    source.add("feeder/b.jpg", datetime(2026, 1, 10, 7, 10))
    service.poll_once()
    service.work_once()
    rebuilt = []
    monkeypatch.setattr(forecast, "rebuild", lambda con, s: rebuilt.append(1))
    service.last_forecast_at = datetime.now()
    service._forecast_stamp = "9999"
    client = TestClient(create_app(service))
    client.patch("/api/v1/cameras/feeder", headers=H, json={"clock": "always_dst", "offset_hours": 0.5})
    con = service.reader()
    assert con.execute("SELECT count(*) FROM photos WHERE status != 'done'").fetchone()[0] == 0
    assert service.work_once() == 0 and rebuilt == [1]
    assert [r[0] for r in con.execute("SELECT ts FROM photos ORDER BY path")] == ["2026-01-10T06:30:00",
                                                                                  "2026-01-10T06:40:00"]
    assert [tuple(r) for r in con.execute("SELECT start_ts, end_ts, photos FROM visits")] == [
        ("2026-01-10T06:30:00", "2026-01-10T06:40:00", 2)]
    assert [r[0] for r in con.execute("SELECT ts FROM sightings ORDER BY ts")] == ["2026-01-10T06:30:00",
                                                                                   "2026-01-10T06:40:00"]


def test_photos_without_a_stored_camera_time_are_read_again_and_counted(service, source, caplog):
    source.add("feeder/a.jpg", datetime(2026, 1, 10, 7, 0))
    source.add("feeder/b.jpg", datetime(2026, 1, 11, 7, 0))
    service.poll_once()
    service.work_once()
    with service.writer() as c:
        c.execute("UPDATE photos SET cam_time = NULL WHERE path = 'feeder/b.jpg'")   # e.g. from an old version
    client = TestClient(create_app(service))
    client.patch("/api/v1/cameras/feeder", headers=H, json={"offset_hours": 1})
    calls = []
    real = service.detector.detect
    service.detector.detect = lambda im: calls.append(1) or real(im)
    with caplog.at_level(logging.INFO, logger="chforecast.service"):
        assert service.work_once() == 1                             # only that one is processed again
    assert "1 photos had no stored camera time" in caplog.text
    assert "'requeued': 1" in caplog.text
    con = service.reader()
    assert calls == [1]
    rows = {r[0]: tuple(r)[1:] for r in con.execute("SELECT path, status, cam_time, ts FROM photos")}
    assert rows["feeder/a.jpg"] == ("done", "2026-01-10T07:00:00", "2026-01-10T08:00:00")
    assert rows["feeder/b.jpg"] == ("done", "2026-01-11T07:00:00", "2026-01-11T08:00:00")
    assert con.execute("SELECT count(*) FROM sightings").fetchone()[0] == 2


def test_a_request_made_while_one_runs_is_done_again(service, source):
    source.add("feeder/a.jpg", datetime(2026, 1, 10, 7, 0))
    service.poll_once()
    service.work_once()
    from chforecast import pipeline
    real = pipeline.retime_camera

    def meanwhile(con, cam, s, on_photo=None, **kw):
        out = real(con, cam, s, on_photo)
        con.execute("UPDATE cameras SET offset_hours = 2 WHERE camera = ?", (cam,))   # as if saved meanwhile
        service.request_retime(con, [cam])
        return out
    pipeline.retime_camera = meanwhile
    try:
        with service.writer() as c:
            service.request_retime(c, ["feeder"])
        service.retime_soon()
        service.work_once()
    finally:
        pipeline.retime_camera = real
    # the second request stays: it's done next time, with the offset it saw
    assert '"feeder": 2' in service.reader().execute("SELECT value FROM meta WHERE key = 'retime_pending'").fetchone()[0]
    service.retime_soon()
    service.work_once()
    assert service.reader().execute("SELECT ts FROM photos").fetchone()[0] == "2026-01-10T09:00:00"


def test_status_shows_the_job_while_it_runs(service, source, monkeypatch):
    from chforecast import pipeline
    source.add("feeder/a.jpg", datetime(2026, 1, 10, 7, 0))
    source.add("feeder/b.jpg", datetime(2026, 1, 11, 7, 0))
    service.poll_once()
    service.work_once()
    seen = []
    real = pipeline.retime_camera

    def spy(con, cam, s, on_photo=None, **kw):
        out = real(con, cam, s, on_photo)
        seen.append([j for j in service.activity_status(pipeline.queue_counts(con))["jobs"] if j["kind"] == "retime"])
        return out
    monkeypatch.setattr(pipeline, "retime_camera", spy)
    with service.writer() as c:
        service.request_retime(c, ["feeder"])
    service.retime_soon()
    service.work_once()
    assert len(seen) == 1 and len(seen[0]) == 1
    job = seen[0][0]
    assert (job["label"], job["done"], job["total"], job["percent"]) == ("Updating photo times", 2, 2, 100)
    assert not [j for j in service.activity_status(pipeline.queue_counts(service.reader()))["jobs"]
                if j["kind"] == "retime"]                       # gone when done


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_card_words_for_the_job():
    from chforecast.web import WEB_DIR
    j = progress.Jobs(clock=lambda: 0.0).begin("retime", "Updating photo times", 18430)
    j.update(1200)
    js = ("globalThis.window = globalThis; require(%s); console.log(JSON.stringify(window.chfActivity.jobLines("
          "{jobs: [%s]})))" % (json.dumps(str(WEB_DIR / "activity.js")), json.dumps(j.to_api(0.0))))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out[0]["text"].startswith("Updating photo times: 1,200 of 18,430") and out[0]["pct"] == 6
