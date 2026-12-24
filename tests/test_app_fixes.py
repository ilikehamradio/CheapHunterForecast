"""Bugs the CheapHunter app's sanity check found on the server: a photo moved AND renamed inside a storage counts once
(photosync.settle_moves matches it by content), uploads take any camera the server has (even one whose folder name
the strict new-name rule wouldn't allow), a new camera named like one there already is that camera, the top of a
storage's internal key is never a new camera's name, and /api/v1/status says how many photos wait at the top of a
storage for their camera. Made-up photos in a fake storage or a temporary library only."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import photosync, pipeline, storage, uploads
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service
from chforecast.sources import camera_of, open_source, top_keys
from tests.conftest import FakeClassifier, FakeDetector, jpeg
from tests.conftest import FakeSource as _Fake

ADMIN = {"X-API-Token": "test-token"}
ACK = {"accept": True, "version": uploads.WRITE_WARNING_VERSION}
T0 = datetime(2026, 10, 3, 6, 0)


class FakeSource(_Fake):
    def __init__(self):
        super().__init__()
        self.reads: list[str] = []

    def read(self, path):
        self.reads.append(path)
        return super().read(path)

    def top(self):
        tops = {p.split("/", 1)[0] for p in self.files}
        return top_keys((n, any(p.startswith(n + "/") for p in self.files)) for n in tops)


def make(tmp_path, src):
    s = Settings(data_dir=tmp_path / "data", source="local:" + str(tmp_path / "photos"), tz="America/Denver",
                 weather_enabled=False, api_token="test-token")
    svc = Service(s, detector=FakeDetector(), classifier=FakeClassifier(), source=src)
    return svc, TestClient(create_app(svc))


def q(svc, sql, *a):
    return [tuple(r) for r in svc.reader().execute(sql, a)]


def files(src, prefix, n, color=(90, 120, 60), start=T0):
    for i in range(n):
        src.add(f"{prefix}IMG_{i:04d}.JPG", start + timedelta(minutes=7 * i), color=color)


def work(svc):
    svc.poll_once()
    while svc.work_once():
        pass


# --------------------------------------------------------------------------- 1. moved and renamed
@pytest.fixture
def two_cams(tmp_path):
    """Two camera folders whose cameras both number from IMG_0000: moving one into the other clashes by name."""
    src = FakeSource()
    files(src, "creek/", 3)
    files(src, "ridge/", 3, color=(10, 20, 30), start=T0 + timedelta(days=1))
    svc, client = make(tmp_path, src)
    work(svc)
    assert q(svc, "SELECT camera, count(*) FROM photos WHERE status = 'done' GROUP BY camera") == \
        [("creek", 3), ("ridge", 3)]
    return svc, client, src


def test_a_moved_and_renamed_photo_counts_once(two_cams):
    # the bug: a file manager renamed it on the name clash ("IMG_0002 (1).JPG"), so name + size found no match:
    # the old record stayed done and the new path was read again, so it counted twice
    svc, client, src = two_cams
    pid = q(svc, "SELECT photo_id FROM photos WHERE path = 'creek/IMG_0002.JPG'")[0][0]
    labels = q(svc, "SELECT s.label FROM sightings s WHERE photo_id = ?", pid)
    src.files["ridge/IMG_0002 (1).JPG"] = src.files.pop("creek/IMG_0002.JPG")
    src.reads.clear()
    svc.poll_once()
    assert q(svc, "SELECT count(*) FROM photos") == [(6,)]
    assert q(svc, "SELECT photo_id, camera, status FROM photos WHERE path = 'ridge/IMG_0002 (1).JPG'") == \
        [(pid, "ridge", "done")]                                      # the same record, moved: nothing read again
    assert q(svc, "SELECT s.label FROM sightings s WHERE photo_id = ?", pid) == labels
    assert q(svc, "SELECT count(*) FROM photos WHERE status = 'queued'") == [(0,)]
    assert src.reads == ["ridge/IMG_0002 (1).JPG"]                    # only the one same-size candidate was read
    assert q(svc, "PRAGMA foreign_key_check") == []


def test_a_moved_and_renamed_photo_read_twice_is_merged(two_cams, monkeypatch):
    """A server that read it again before this fix (or when the storage couldn't be read for the check): both
    records have the photo's hash, so they become one, Teach labels kept."""
    svc, client, src = two_cams
    old = q(svc, "SELECT photo_id FROM photos WHERE path = 'creek/IMG_0001.JPG'")[0][0]
    src.files["ridge/IMG_0001 (1).JPG"] = src.files.pop("creek/IMG_0001.JPG")
    with monkeypatch.context() as m:
        m.setattr(photosync, "settle_moves", lambda *a, **k: 0)
        m.setattr(pipeline, "same_content", lambda *a, **k: None)   # nor knew a copy by its content
        work(svc)
    assert q(svc, "SELECT count(*) FROM photos WHERE status = 'done'") == [(7,)]
    new = q(svc, "SELECT photo_id FROM photos WHERE path = 'ridge/IMG_0001 (1).JPG'")[0][0]
    with svc.writer() as con:
        det = con.execute("SELECT det_id FROM detections WHERE photo_id = ?", (new,)).fetchone()[0]
        con.execute("INSERT INTO user_labels (det_id, photo_id, label, vec, labeled_at) VALUES (?, ?, 'buck', ?, 't')",
                    (det, new, b"\0" * 8))
    svc.poll_once()
    assert q(svc, "SELECT count(*) FROM photos") == [(6,)]
    assert q(svc, "SELECT count(*) FROM photos WHERE photo_id = ?", old) == [(0,)]    # the taught one is kept
    assert q(svc, "SELECT l.label, p.path FROM user_labels l JOIN photos p USING (photo_id)") == \
        [("buck", "ridge/IMG_0001 (1).JPG")]
    assert q(svc, "SELECT count(*) FROM sightings") == [(6,)]
    assert q(svc, "PRAGMA foreign_key_check") == []


def test_a_renamed_look_alike_is_never_merged(two_cams):
    # same size, different content: another photo, so both stay (the old one goes only with a Sync)
    svc, client, src = two_cams
    pid = q(svc, "SELECT photo_id FROM photos WHERE path = 'creek/IMG_0002.JPG'")[0][0]
    data = src.files.pop("creek/IMG_0002.JPG")
    i = len(data) // 2
    src.files["ridge/IMG_0002 (1).JPG"] = data[:i] + bytes([data[i] ^ 0xFF]) + data[i + 1:]
    svc.poll_once()
    assert q(svc, "SELECT photo_id, path FROM photos WHERE photo_id = ?", pid) == [(pid, "creek/IMG_0002.JPG")]
    assert q(svc, "SELECT status FROM photos WHERE path = 'ridge/IMG_0002 (1).JPG'") == [("queued",)]


def test_two_copies_of_one_photo_are_left_alone(two_cams):
    # the photo went to two new places at once: no telling which is the moved one, so neither takes its record
    svc, client, src = two_cams
    data = src.files.pop("creek/IMG_0002.JPG")
    src.files["ridge/IMG_0002 (1).JPG"] = data
    src.files["ridge/IMG_0002 (2).JPG"] = data
    svc.poll_once()
    assert q(svc, "SELECT count(*) FROM photos WHERE path = 'creek/IMG_0002.JPG'") == [(1,)]
    assert q(svc, "SELECT count(*) FROM photos WHERE path LIKE 'ridge/IMG_0002 (%' AND status = 'queued'") == [(2,)]


def test_hashes_go_with_their_photo(two_cams):
    svc, client, src = two_cams
    assert q(svc, "SELECT count(*) FROM photo_hashes") == [(6,)]
    del src.files["creek/IMG_0000.JPG"]                   # gone, and Sync removes it with its results
    svc.photo_check.start(svc, prebuild=False, background=False)
    svc.photo_check.sync(svc, background=False)
    assert q(svc, "SELECT count(*) FROM photos") == [(5,)]
    assert q(svc, "SELECT count(*) FROM photo_hashes") == [(5,)]
    assert q(svc, "SELECT count(*) FROM photo_hashes WHERE photo_id NOT IN (SELECT photo_id FROM photos)") == [(0,)]


def test_look_alikes_with_the_same_name_size_and_second_stay_apart(tmp_path):
    # same name, same size, same camera time, another picture: before hashes these were merged into one
    src = FakeSource()
    files(src, "creek/", 1)
    files(src, "ridge/", 1, color=(10, 20, 30))
    svc, client = make(tmp_path, src)
    work(svc)
    a = q(svc, "SELECT photo_id FROM photos WHERE path = 'creek/IMG_0000.JPG'")[0][0]
    b = q(svc, "SELECT photo_id FROM photos WHERE path = 'ridge/IMG_0000.JPG'")[0][0]
    del src.files["creek/IMG_0000.JPG"]
    svc.poll_once()
    assert q(svc, "SELECT photo_id, path FROM photos ORDER BY photo_id") == [(a, "creek/IMG_0000.JPG"),
                                                                           (b, "ridge/IMG_0000.JPG")]


# --------------------------------------------------------------------------- 2-4. upload cameras
@pytest.fixture
def lib(tmp_path):
    s = Settings(data_dir=tmp_path / "data", source="", tz="America/Denver", weather_enabled=False,
                 api_token="test-token")
    s.source = storage.library_source(s)
    storage.ensure_dirs(s)
    svc = Service(s, detector=FakeDetector(), classifier=FakeClassifier(), source=open_source(s.source, s.data_dir))
    return svc, TestClient(create_app(svc)), storage.library_dir(s)


def begin(client, camera, files=1, size=1000):
    return client.post("/api/v1/admin/uploads", headers=ADMIN,
                       json={"camera": camera, "files": files, "bytes": size, "warning": ACK})


@pytest.mark.parametrize("folder", ["Ridge Cam (2)", "Cam #3 (Ridge)", "Feeder, back"])
def test_upload_takes_a_camera_read_from_a_folder(lib, folder):
    # the bug: the upload screen listed these cameras, then the upload was refused (422) by the new-name rule
    svc, client, library = lib
    with svc.writer() as con:
        pipeline.ensure_camera(con, folder, svc.settings)
    cams = [c["camera"] for c in client.get("/api/v1/admin/uploads", headers=ADMIN).json()["cameras"]]
    assert folder in cams
    data = jpeg(T0)
    r = begin(client, folder, size=len(data))
    assert r.status_code == 201, r.text
    assert r.json()["camera"] == folder
    imp = r.json()["id"]
    put = client.put(f"/api/v1/admin/uploads/{imp}/files", headers=ADMIN, params={"name": "IMG_0001.JPG"},
                     content=data)
    assert put.json()["result"] == "added"
    assert q(svc, "SELECT camera FROM photos") == [(folder,)]
    assert q(svc, "SELECT count(*) FROM cameras") == [(1,)]
    assert (library / folder).is_dir()


@pytest.mark.parametrize("camera", ["../etc", "a/b", "..", ".", "a\\b", "Cam #3 (Ridge)"])
def test_new_cameras_keep_the_strict_rule(lib, camera):
    svc, client, _ = lib
    assert begin(client, camera).status_code == 422
    assert q(svc, "SELECT count(*) FROM cameras") == [(0,)]


def test_an_existing_camera_cant_lead_out_of_its_storage(lib):
    svc, client, _ = lib
    with svc.writer() as con:                       # can't come from a folder name; made by hand to be sure
        pipeline.ensure_camera(con, "../out", svc.settings)
    assert begin(client, "../out").status_code == 422


@pytest.mark.parametrize("asked", ["North Feeder", "north feeder", "NORTH_FEEDER", " North  Feeder ", "north_feeder"])
def test_a_new_camera_named_like_one_there_is_that_camera(lib, asked):
    svc, client, _ = lib
    with svc.writer() as con:
        pipeline.ensure_camera(con, "north_feeder", svc.settings)      # its name: "North Feeder"
    r = begin(client, asked)
    assert r.status_code == 201, r.text
    assert r.json()["camera"] == "north_feeder"
    assert q(svc, "SELECT camera, name FROM cameras") == [("north_feeder", "North Feeder")]


def test_a_camera_matches_by_its_own_name_too(lib):
    svc, client, _ = lib
    with svc.writer() as con:
        pipeline.ensure_camera(con, "cam07", svc.settings)
        con.execute("UPDATE cameras SET name = 'Creek Bottom' WHERE camera = 'cam07'")
    assert begin(client, "creek_bottom").json()["camera"] == "cam07"
    assert begin(client, "Creek bottoms").json()["camera"] == "Creek bottoms"    # only the same name


@pytest.mark.parametrize("camera", ["main", "Main", "MAIN", camera_of("IMG_0001.JPG")])
def test_a_new_camera_cant_take_the_top_of_storage_key(lib, camera):
    svc, client, _ = lib
    r = begin(client, camera)                 # the top's key ("/") isn't even a name: refused before it's checked
    assert r.status_code == 422 and ("reserved" in r.json()["detail"] or "/" in camera)
    assert q(svc, "SELECT count(*) FROM cameras") == [(0,)]


# --------------------------------------------------------------------------- 5. /status
def test_status_counts_photos_waiting_at_the_top(tmp_path):
    src = FakeSource()
    files(src, "", 2)                                     # loose at the top
    files(src, "10-03-2026/", 3, color=(1, 2, 3))         # a dated card dump at the top
    files(src, "creek/", 1, color=(10, 20, 30))
    svc, client = make(tmp_path, src)
    st = client.get("/api/v1/status", headers=ADMIN).json()
    assert st["waiting_for_camera"] == {"total": 0, "storages": []}     # not looked yet
    svc.poll_once()
    st = client.get("/api/v1/status", headers=ADMIN).json()
    assert st["waiting_for_camera"] == {"total": 5, "storages": [{"storage": 1, "photos": 5}]}
    r = client.post("/web/api/admin/folders", headers=ADMIN,
                    json={"folders": [{"storage": 1, "folder": "/", "read": True, "camera": "creek"}]})
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/status", headers=ADMIN).json()["waiting_for_camera"]["total"] == 0
    svc.poll_once()
    assert client.get("/api/v1/status", headers=ADMIN).json()["waiting_for_camera"] == {"total": 0, "storages": []}
