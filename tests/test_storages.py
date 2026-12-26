"""Every storage read at once (storages.py, folders.py, forward.py): the schema 11 upgrade, folders and cameras across
storages, several storages queued without duplicates, a storage that doesn't answer, the default storage, and
imports sent on to the default storage. All local: temporary folders, and a real rclone writing into one."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import subprocess
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast import db, pipeline, storage, storages, uploads
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service
from tests.conftest import FakeClassifier, FakeDetector, FakeSource, jpeg

ADMIN = {"X-API-Token": "test-token"}
TS = datetime(2026, 10, 3, 6, 41, 12)
HAS_RCLONE = shutil.which("rclone") is not None


def photos_dir(root: Path, files: dict[str, bytes]) -> Path:
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return root


def make(tmp_path, source_dir: Path, source=None) -> tuple[Service, TestClient]:
    s = Settings(data_dir=tmp_path / "data", source="local:" + str(source_dir), tz="America/Denver",
                 weather_enabled=False, api_token="test-token")
    svc = Service(s, detector=FakeDetector(), classifier=FakeClassifier(), source=source)
    return svc, TestClient(create_app(svc))


def q(svc, sql, *a):
    return [tuple(r) for r in svc.reader().execute(sql, a)]


def drain(svc):
    while pipeline.process_one(svc.reader(), svc.storages, svc.detector, svc.classifier, svc.settings):
        pass


@pytest.fixture
def two(tmp_path):
    """Storage 1 (a folder, the photo source from before) and storage 2 (another folder) with the same paths."""
    a = photos_dir(tmp_path / "a", {"ridge/IMG_0001.JPG": jpeg(TS), "creek/IMG_0002.JPG": jpeg(TS, color=(1, 2, 3))})
    b = photos_dir(tmp_path / "b", {"ridge/IMG_0001.JPG": jpeg(TS.replace(hour=7), color=(9, 9, 9)),
                                    "cam07/IMG_0100.JPG": jpeg(TS, color=(50, 60, 70))})
    svc, client = make(tmp_path, a)
    sid = svc.add_storage("local:" + str(b))["id"]
    return svc, client, a, b, sid


# --------------------------------------------------------------------------- the upgrade
V10 = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT INTO meta VALUES ('schema_version', '10');
CREATE TABLE cameras (camera TEXT PRIMARY KEY, property_id INTEGER NOT NULL DEFAULT 1, lat REAL, lon REAL,
    name TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', clock TEXT NOT NULL DEFAULT 'local',
    offset_hours REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE TABLE photos (photo_id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE, size INTEGER NOT NULL,
    status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, error TEXT, camera TEXT REFERENCES cameras(camera),
    profile TEXT, cam_time TEXT, ts TEXT, temp_f INTEGER, ir INTEGER, persons INTEGER NOT NULL DEFAULT 0,
    queued_at TEXT NOT NULL, processed_at TEXT);
CREATE TABLE detections (det_id INTEGER PRIMARY KEY,
    photo_id INTEGER NOT NULL REFERENCES photos(photo_id) ON DELETE CASCADE, cat TEXT NOT NULL, conf REAL NOT NULL,
    x REAL NOT NULL, y REAL NOT NULL, w REAL NOT NULL, h REAL NOT NULL, label TEXT, label_prob REAL,
    label_source TEXT, label_head TEXT, alt_label TEXT, alt_prob REAL, flag TEXT);
CREATE TABLE sightings (sighting_id INTEGER PRIMARY KEY,
    photo_id INTEGER NOT NULL REFERENCES photos(photo_id) ON DELETE CASCADE, visit_id INTEGER, ts TEXT NOT NULL,
    camera TEXT NOT NULL, label TEXT NOT NULL, count INTEGER NOT NULL, confidence REAL NOT NULL, score REAL NOT NULL,
    id_source TEXT NOT NULL, light TEXT NOT NULL, moon TEXT NOT NULL);
CREATE TABLE folder_cameras (folder TEXT PRIMARY KEY, camera TEXT NOT NULL);
CREATE TABLE uploaded_files (target TEXT NOT NULL, sha256 TEXT NOT NULL, path TEXT NOT NULL, size INTEGER NOT NULL,
    uploaded_at TEXT NOT NULL, PRIMARY KEY (target, sha256));
INSERT INTO cameras (camera, name, created_at) VALUES ('ridge', 'Ridge cam', 't');
INSERT INTO photos (photo_id, path, size, status, camera, queued_at, cam_time) VALUES
    (7, 'ridge/IMG_0001.JPG', 10, 'done', 'ridge', 't', '2026-10-03T06:41:12'),
    (9, 'RidgeCam/IMG_0002.JPG', 11, 'done', 'ridge', 't', '2026-10-03T06:41:12');
INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label) VALUES (7, 'animal', .9, 0, 0, 1, 1, 'doe'),
    (9, 'animal', .9, 0, 0, 1, 1, 'buck');
INSERT INTO sightings (photo_id, ts, camera, label, count, confidence, score, id_source, light, moon) VALUES
    (7, 't', 'ridge', 'doe', 1, 1, 1, 'model', 'day', 'new'), (9, 't', 'ridge', 'buck', 1, 1, 1, 'model', 'day', 'new');
INSERT INTO folder_cameras VALUES ('RidgeCam', 'ridge');
INSERT INTO uploaded_files VALUES ('library', 'abc', 'ridge/IMG_0001.JPG', 10, 't');
"""


def test_upgrade_keeps_every_photo_result_and_folder_on_storage_1(tmp_path):
    path = tmp_path / "data" / "forecast.db"
    path.parent.mkdir()
    con = sqlite3.connect(path)
    con.executescript(V10)
    con.close()
    con = db.init(path)
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION)
    assert q2(con, "SELECT photo_id, source_id, path, status FROM photos ORDER BY photo_id") == [
        (7, 1, "ridge/IMG_0001.JPG", "done"), (9, 1, "RidgeCam/IMG_0002.JPG", "done")]
    assert q2(con, "SELECT count(*) FROM detections") == [(2,)] and q2(con, "SELECT count(*) FROM sightings") == [(2,)]
    assert q2(con, "SELECT source_id, folder, camera, read FROM folder_cameras") == [(1, "RidgeCam", "ridge", 1)]
    assert q2(con, "SELECT source_id FROM uploaded_files") == [(1,)]
    assert q2(con, "PRAGMA foreign_keys") == [(1,)] and q2(con, "PRAGMA foreign_key_check") == []
    con.execute("DELETE FROM photos WHERE photo_id = 7")          # results still go with their photo
    con.commit()
    assert q2(con, "SELECT count(*) FROM detections") == [(1,)]
    con.close()
    # the server names storage 1 after the photo source setting; a second start changes nothing
    for _ in range(2):
        svc, _ = make(tmp_path, tmp_path / "photos", source=FakeSource())
        assert q(svc, "SELECT source_id, spec, is_default FROM sources") == [(1, "local:" + str(tmp_path / "photos"), 1)]
        assert pipeline.folder_for(svc.reader(), "ridge") == "RidgeCam"


def q2(con, sql):
    return [tuple(r) for r in con.execute(sql)]


# --------------------------------------------------------------------------- several storages at once
def test_two_storages_are_read_without_duplicates(two):
    svc, _, a, b, sid = two
    svc.poll_once()
    svc.poll_once()                                              # the same listings again: nothing new
    assert q(svc, "SELECT source_id, path, camera FROM photos ORDER BY source_id, path") == [
        (1, "creek/IMG_0002.JPG", "creek"), (1, "ridge/IMG_0001.JPG", "ridge"),
        (sid, "cam07/IMG_0100.JPG", "cam07"), (sid, "ridge/IMG_0001.JPG", "ridge")]
    drain(svc)
    assert q(svc, "SELECT count(*) FROM photos WHERE status = 'done'") == [(4,)]
    assert svc.storages.last_sid in (1, sid)
    # each photo is read from its own storage: the thumbnails show
    client = TestClient(create_app(svc))
    for (pid,) in q(svc, "SELECT photo_id FROM photos"):
        r = client.get(f"/web/api/photos/{pid}/thumb", headers=ADMIN)
        assert r.status_code == 200 and r.headers.get("X-CHF-Photo") != "unavailable", pid


def test_the_same_card_on_two_storages_counts_once(tmp_path):
    same = jpeg(TS)
    a = photos_dir(tmp_path / "a", {"ridge/IMG_0001.JPG": same})
    b = photos_dir(tmp_path / "b", {"ridge/2026-10-03/IMG_0001.JPG": same})
    svc, _ = make(tmp_path, a)
    svc.add_storage("local:" + str(b))
    svc.poll_once()
    drain(svc)
    assert sorted(q(svc, "SELECT status FROM photos")) == [("done",), ("duplicate",)]


def test_storages_take_turns(two):
    svc, *_ = two
    svc.poll_once()
    con = svc.reader()
    order = []
    while (row := pipeline.next_queued(con, svc.storages.skip(), svc.storages.last_sid)) is not None:
        order.append(row["source_id"])
        svc.storages.last_sid = row["source_id"]
        con.execute("UPDATE photos SET status = 'done' WHERE photo_id = ?", (row["photo_id"],))
    assert order[:2] in ([1, 2], [2, 1]) and order[2:] in ([1, 2], [2, 1])


# --------------------------------------------------------------------------- a storage that doesn't answer
class Offline(FakeSource):
    def list(self):
        raise RuntimeError("couldn't list the photos: connection timed out")

    def read(self, path):
        raise RuntimeError("couldn't read a photo: connection timed out")


def test_a_storage_that_doesnt_answer_doesnt_hold_up_the_others(two):
    svc, client, a, b, sid = two
    svc.poll_once()
    real = svc.storages.srcs[sid]
    svc.storages.srcs[sid] = Offline()
    photos_dir(a, {"ridge/IMG_0003.JPG": jpeg(TS.replace(hour=8), color=(4, 4, 4))})
    svc.poll_once()
    assert sid in svc.storages.down and "connection timed out" in svc.last_poll_error
    assert q(svc, "SELECT count(*) FROM photos WHERE source_id = 1 AND path = 'ridge/IMG_0003.JPG'") == [(1,)]
    drain(svc)                                                   # its photos wait, without using up their tries
    assert q(svc, "SELECT status, attempts FROM photos WHERE source_id = ? ORDER BY path", sid) == \
        [("queued", 0), ("queued", 0)]
    assert q(svc, "SELECT count(*) FROM photos WHERE source_id = 1 AND status = 'done'") == [(3,)]
    st = {x["id"]: x for x in client.get("/web/api/admin/folders", headers=ADMIN).json()["storages"]}
    assert st[sid]["state"] == "down" and "timed out" in st[sid]["error"] and st[1]["state"] == "ok"
    assert [f["folder"] for f in st[sid]["folders"]] == ["cam07", "ridge"]           # what's known still shows
    svc.storages.srcs[sid] = real                                # it answers again
    svc.poll_once()
    assert sid not in svc.storages.down and svc.last_poll_error is None
    drain(svc)
    assert q(svc, "SELECT status, count(*) FROM photos GROUP BY status") == [("done", 5)]


# --------------------------------------------------------------------------- folders and cameras
def test_folders_card_names_each_storage_and_folder(two):
    svc, client, a, b, sid = two
    svc.poll_once()
    ov = client.get("/web/api/admin/folders", headers=ADMIN).json()
    assert ov["show_default"] and ov["default"] == 1
    s1, s2 = ov["storages"]
    assert (s1["short"], s1["where"], s1["default"]) == ("Folder", "On this server", True)
    assert s2["short"] == "Folder 2" and not s2["default"]              # never two the same: "Folder 2 › ridge"
    assert [f["place"] for f in s2["folders"]] == ["Folder 2 › cam07", "Folder 2 › ridge"]
    assert all(f["read"] and f["in_storage"] for f in s2["folders"])
    assert {f["folder"]: f["camera"] for f in s1["folders"]} == {"creek": "creek", "ridge": "ridge"}


def test_give_a_folder_to_a_camera_and_untick_another(two):
    svc, client, a, b, sid = two
    svc.poll_once()
    drain(svc)
    r = client.post("/web/api/admin/folders", headers=ADMIN, json={"folders": [
        {"storage": sid, "folder": "cam07", "camera": "creek"},
        {"storage": sid, "folder": "ridge", "read": False, "camera": "ridge"}]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["moved"] == 1 and out["read_off"] == 1 and out["cameras_removed"] == ["cam07"]
    assert q(svc, "SELECT camera FROM photos WHERE path = 'cam07/IMG_0100.JPG'") == [("creek",)]
    assert q(svc, "SELECT s.camera FROM sightings s JOIN photos p USING (photo_id) WHERE p.path = 'cam07/IMG_0100.JPG'") \
        == [("creek",)]
    # an unchecked folder: new photos there aren't read; the ones here stay
    photos_dir(b, {"ridge/IMG_0009.JPG": jpeg(TS.replace(hour=9)), "cam07/IMG_0101.JPG": jpeg(TS.replace(hour=10))})
    svc.poll_once()
    assert q(svc, "SELECT path, camera FROM photos WHERE source_id = ? ORDER BY path", sid) == [
        ("cam07/IMG_0100.JPG", "creek"), ("cam07/IMG_0101.JPG", "creek"), ("ridge/IMG_0001.JPG", "ridge")]
    f = {x["folder"]: x for x in client.get("/web/api/admin/folders", headers=ADMIN).json()["storages"][1]["folders"]}
    assert f["ridge"]["read"] is False and f["cam07"]["camera"] == "creek"


def test_a_new_camera_gets_the_name_typed(two):
    svc, client, a, b, sid = two
    svc.poll_once()
    r = client.post("/web/api/admin/folders", headers=ADMIN, json={"folders": [
        {"storage": sid, "folder": "cam07", "new_name": "Back forty"}]}).json()
    assert r["cameras_added"] == ["Back forty"]
    assert q(svc, "SELECT name FROM cameras WHERE camera = 'Back forty'") == [("Back forty",)]
    r = client.post("/web/api/admin/folders", headers=ADMIN, json={"folders": [
        {"storage": 1, "folder": "creek", "new_name": "Back forty"}]}).json()
    assert r["cameras_added"] == ["Back forty-2"]                        # a name taken: its own id
    bad = client.post("/web/api/admin/folders", headers=ADMIN, json={"folders": [
        {"storage": 1, "folder": "creek", "new_name": "10-03-2026"}]})
    assert bad.status_code == 409 and "date" in bad.json()["detail"]
    assert client.post("/web/api/admin/folders", headers=ADMIN, json={"folders": [
        {"storage": 99, "folder": "creek"}]}).status_code == 409
    assert client.post("/web/api/admin/folders", headers=ADMIN, json={"folders": [
        {"storage": 1, "folder": "creek", "camera": "no-such-camera"}]}).status_code == 409


def test_a_new_storage_reads_its_folders_ticked(tmp_path):
    a = photos_dir(tmp_path / "a", {"ridge/IMG_0001.JPG": jpeg(TS)})
    b = photos_dir(tmp_path / "b", {"newcam/IMG_0001.JPG": jpeg(TS, color=(3, 3, 3))})
    svc, client = make(tmp_path, a)
    r = client.post("/web/api/admin/storages", headers=ADMIN, json={"source": "local:" + str(b)})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    f = r.json()["overview"]["storages"][1]["folders"]
    assert [(x["folder"], x["read"], x["new"]) for x in f] == [("newcam", True, True)]
    svc.poll_once()
    assert q(svc, "SELECT source_id, camera FROM photos WHERE path = 'newcam/IMG_0001.JPG'") == [(sid, "newcam")]


def test_folders_show_when_the_quick_look_ends_during_the_listing(tmp_path, monkeypatch):
    """Adding a storage starts a quick look at its top (tidy.py) that, when done, drops the cached folder listing.
    When it ended just after the card's own listing finished, the card showed the new storage with no folders
    (and Save then had nothing to tick). Made-up storages; the forget is forced into exactly that moment."""
    from chforecast import folders
    a = photos_dir(tmp_path / "a", {"ridge/IMG_0001.JPG": jpeg(TS)})
    b = photos_dir(tmp_path / "b", {"newcam/IMG_0001.JPG": jpeg(TS, color=(3, 3, 3))})
    svc, client = make(tmp_path, a)
    sid = svc.add_storage("local:" + str(b))["id"]
    real_wait = folders.wait

    def wait_then_forget(fs, timeout=None):
        out = real_wait(fs, timeout=timeout)
        svc.folders.forget(sid)                      # the quick look ends right after the listing
        return out
    monkeypatch.setattr(folders, "wait", wait_then_forget)
    st = {x["id"]: x for x in svc.folders.get(fresh=True)["storages"]}
    assert [(x["folder"], x["read"], x["new"]) for x in st[sid]["folders"]] == [("newcam", True, True)]
    assert st[sid]["listed"]


def test_a_listing_begun_before_a_forget_is_shown_but_not_kept(tmp_path):
    a = photos_dir(tmp_path / "a", {"ridge/IMG_0001.JPG": jpeg(TS)})
    svc, client = make(tmp_path, a)
    src = svc.source_for(1)
    real_top, calls = src.top, []

    def top():
        calls.append(1)
        out = real_top()
        if len(calls) == 1:
            svc.folders.forget(1)                    # something changed on the storage while it was listed
        return out
    src.top = top
    first = svc.folders.get()["storages"][0]
    assert [x["folder"] for x in first["folders"]] == ["ridge"]
    svc.folders.get()                                # the listing from before the change wasn't reused
    assert len(calls) == 2
    svc.folders.get()                                # this one was: within its minute
    assert len(calls) == 2


# --------------------------------------------------------------------------- the same folder on two storages (a copy)
COPY = {"CreekCam/IMG_0001.JPG": jpeg(TS), "CreekCam/IMG_0002.JPG": jpeg(TS.replace(hour=7), color=(5, 6, 7))}


def cams_seen(svc, client):
    """What the phone app's Server section shows: each camera with its photos and last photo (/api/v1/status)."""
    st = client.get("/api/v1/status", headers=ADMIN).json()
    return sorted((c["camera"], c["photos"], c["last_photo"]) for c in st["cameras"])


def test_a_copy_of_a_named_folder_on_another_storage_is_the_same_camera(tmp_path):
    """A folder given to a named camera on one storage, and the same photos on a second storage (a cloud copy of
    the NAS): one camera, its photos counted once. Before, the copy became a second camera named like the folder,
    with the same photo count and last photo."""
    a = photos_dir(tmp_path / "a", COPY)
    svc, client = make(tmp_path, a)
    svc.poll_once()
    drain(svc)
    r = client.post("/web/api/admin/folders", headers=ADMIN, json={"folders": [
        {"storage": 1, "folder": "CreekCam", "new_name": "Creek stand"}]})
    assert r.status_code == 200, r.text
    one = cams_seen(svc, client)
    sightings = q(svc, "SELECT count(*) FROM sightings")
    assert [c[:2] for c in one] == [("Creek stand", 2)]
    b = photos_dir(tmp_path / "b", COPY)
    sid = svc.add_storage("local:" + str(b))["id"]
    svc.poll_once()
    drain(svc)
    assert q(svc, "SELECT DISTINCT camera FROM photos") == [("Creek stand",)]
    assert cams_seen(svc, client) == one
    assert q(svc, "SELECT camera FROM cameras") == [("Creek stand",)]
    assert sorted(q(svc, "SELECT source_id, status FROM photos")) == [(1, "done"), (1, "done"),
                                                                     (sid, "duplicate"), (sid, "duplicate")]
    assert q(svc, "SELECT count(*) FROM sightings") == sightings             # the forecast counts each once
    ov = client.get("/web/api/admin/folders", headers=ADMIN).json()
    assert [(f["folder"], f["camera"]) for st in ov["storages"] for f in st["folders"]] == [
        ("CreekCam", "Creek stand"), ("CreekCam", "Creek stand")]
    assert [(c["camera"], c["photos"]) for c in ov["cameras"]] == [("Creek stand", 2)]   # the copies count once


def test_a_folder_given_after_the_copy_was_read_takes_the_copy_along(tmp_path):
    a, b = photos_dir(tmp_path / "a", COPY), photos_dir(tmp_path / "b", COPY)
    svc, client = make(tmp_path, a)
    sid = svc.add_storage("local:" + str(b))["id"]
    svc.poll_once()
    drain(svc)
    r = client.post("/web/api/admin/folders", headers=ADMIN, json={"folders": [
        {"storage": 1, "folder": "CreekCam", "new_name": "Creek stand"}]})
    assert r.status_code == 200, r.text
    assert r.json()["cameras_removed"] == ["CreekCam"]
    assert q(svc, "SELECT DISTINCT camera FROM photos") == [("Creek stand",)]
    assert [c[:2] for c in cams_seen(svc, client)] == [("Creek stand", 2)]
    # the owner can still keep the copy apart as a camera of its own, but the same files still count once there
    # (pipeline.same_content): only its own new photos count on it
    r = client.post("/web/api/admin/folders", headers=ADMIN, json={"folders": [
        {"storage": sid, "folder": "CreekCam", "camera": None}]})
    assert r.status_code == 200, r.text
    drain(svc)
    assert [c[:2] for c in cams_seen(svc, client)] == [("Creek stand", 2), ("CreekCam", 0)]
    assert q(svc, "SELECT source_id, camera, status FROM photos WHERE source_id = ? ORDER BY path", sid) == [
        (sid, "CreekCam", "duplicate"), (sid, "CreekCam", "duplicate")]
    photos_dir(b, {"CreekCam/IMG_0003.JPG": jpeg(TS.replace(hour=9), color=(8, 8, 8))})
    svc.poll_once()                                               # its own pick holds for new photos too
    assert q(svc, "SELECT camera FROM photos WHERE path = 'CreekCam/IMG_0003.JPG'") == [("CreekCam",)]


def test_two_folders_given_to_one_camera_count_a_photo_in_both_once(tmp_path):
    a = photos_dir(tmp_path / "a", {"ridge/IMG_0001.JPG": jpeg(TS), "ridge-copy/IMG_0001.JPG": jpeg(TS)})
    svc, client = make(tmp_path, a)
    svc.poll_once()
    drain(svc)
    assert len(cams_seen(svc, client)) == 2
    r = client.post("/web/api/admin/folders", headers=ADMIN, json={"folders": [
        {"storage": 1, "folder": "ridge-copy", "camera": "ridge"}]})
    assert r.status_code == 200, r.text
    assert [c[:2] for c in cams_seen(svc, client)] == [("ridge", 1)]
    assert sorted(q(svc, "SELECT status FROM photos")) == [("done",), ("duplicate",)]


def test_a_server_with_the_copy_as_its_own_camera_is_repaired_at_start(tmp_path):
    """A database from before the fix: the copy on storage 2 was read as the camera named like the folder."""
    a, b = photos_dir(tmp_path / "a", COPY), photos_dir(tmp_path / "b", COPY)
    svc, client = make(tmp_path, a)
    svc.poll_once()
    drain(svc)
    client.post("/web/api/admin/folders", headers=ADMIN, json={"folders": [
        {"storage": 1, "folder": "CreekCam", "new_name": "Creek stand"}]})
    sid = svc.add_storage("local:" + str(b))["id"]
    with svc.writer() as c:                                       # what the old code did: no pick of its own
        c.execute("INSERT INTO folder_cameras (source_id, folder, camera) VALUES (?, 'CreekCam', 'CreekCam')", (sid,))
    svc.poll_once()
    drain(svc)
    with svc.writer() as c:
        c.execute("DELETE FROM folder_cameras WHERE source_id = ?", (sid,))
    # the same files on the copy's camera count once already (pipeline.same_content)
    assert [c[:2] for c in cams_seen(svc, client)] == [("Creek stand", 2), ("CreekCam", 0)]
    svc, client = make(tmp_path, a)                               # the next start
    assert [c[:2] for c in cams_seen(svc, client)] == [("Creek stand", 2)]
    assert q(svc, "SELECT camera FROM cameras") == [("Creek stand",)]
    assert sorted(q(svc, "SELECT source_id, status FROM photos")) == [(1, "done"), (1, "done"),
                                                                     (sid, "duplicate"), (sid, "duplicate")]
    assert q(svc, "SELECT count(*) FROM sightings s JOIN photos p USING (photo_id) WHERE p.source_id = ?", sid) == [(0,)]
    assert q(svc, "SELECT count(*) FROM detections d JOIN photos p USING (photo_id) WHERE p.source_id = ?", sid) == [(0,)]
    assert q(svc, "PRAGMA foreign_key_check") == []
    svc, client = make(tmp_path, a)                               # and again: nothing changes
    assert [c[:2] for c in cams_seen(svc, client)] == [("Creek stand", 2)]


# --------------------------------------------------------------------------- the default storage
def library(svc) -> Path:
    lib = storage.library_dir(svc.settings)
    lib.mkdir(parents=True, exist_ok=True)
    return lib


def test_one_storage_is_the_default_without_a_choice(tmp_path):
    svc, client = make(tmp_path, photos_dir(tmp_path / "a", {"ridge/x.jpg": jpeg(TS)}))
    ov = client.get("/web/api/admin/folders", headers=ADMIN).json()
    assert not ov["show_default"] and ov["storages"][0]["default"]
    assert client.post("/web/api/admin/storages/1/stop", headers=ADMIN).status_code == 409       # the only one
    assert client.post("/web/api/admin/storages/1/remove", headers=ADMIN, json={}).status_code == 409


def test_pick_the_default_and_it_moves_when_stopped_or_removed(two):
    svc, client, a, b, sid = two
    lib = library(svc)
    photos_dir(lib, {"ridge/IMG_0050.JPG": jpeg(TS.replace(hour=11))})
    lsid = client.post("/web/api/admin/storages", headers=ADMIN,
                       json={"source": storage.library_source(svc.settings)}).json()["id"]
    r = client.post(f"/web/api/admin/storages/{sid}/default", headers=ADMIN).json()
    assert r["default"] == sid and not r["writable"] and svc.settings.source == "local:" + str(b)
    assert svc.storages.default == sid
    # the default stops: the next one that can take writes (the library) takes over, and it's said
    r = client.post(f"/web/api/admin/storages/{sid}/stop", headers=ADMIN).json()
    note = r["default_note"]
    assert note and note["to_id"] == lsid and note["writable"] and "was stopped" in note["message"]
    assert svc.storages.default == lsid and svc.settings.source == storage.library_source(svc.settings)
    assert client.get("/web/api/admin/folders", headers=ADMIN).json()["default_note"]["to_id"] == lsid
    assert storage.import_dir(svc.settings) == lib                       # imports now go straight to the library
    client.post("/web/api/admin/storages/note/seen", headers=ADMIN)
    assert client.get("/web/api/admin/folders", headers=ADMIN).json()["default_note"] is None
    # removing the default (keeping its photos): no storage that can take writes is left, so the first one, said
    svc.poll_once()
    r = client.post(f"/web/api/admin/storages/{lsid}/remove", headers=ADMIN, json={"photos": "keep"}).json()
    assert r["photos_kept"] == 1 and r["default_note"]["to_id"] == 1 and not r["default_note"]["writable"]
    assert "can't take writes" in r["default_note"]["message"]
    assert q(svc, "SELECT count(*) FROM photos WHERE source_id = ?", lsid) == [(1,)]
    # back again: the same storage, with its photos
    again = client.post("/web/api/admin/storages", headers=ADMIN,
                        json={"source": storage.library_source(svc.settings)}).json()
    assert again["id"] == lsid


def test_remove_a_storage_with_its_photos(two):
    svc, client, a, b, sid = two
    svc.poll_once()
    drain(svc)
    r = client.post(f"/web/api/admin/storages/{sid}/remove", headers=ADMIN, json={"photos": "remove"}).json()
    assert r["photos_removed"] == 2 and "cam07" in r["cameras_removed"]
    assert q(svc, "SELECT count(*) FROM photos WHERE source_id = ?", sid) == [(0,)]
    assert q(svc, "SELECT count(*) FROM sightings WHERE camera = 'cam07'") == [(0,)]
    assert [x["id"] for x in r["overview"]["storages"]] == [1]
    assert (a / "ridge" / "IMG_0001.JPG").exists() and (b / "cam07" / "IMG_0100.JPG").exists()   # storage untouched


# --------------------------------------------------------------------------- imports go to the default storage
def staged(svc, rel: str, data: bytes) -> Path:
    p = storage.staging_dir(svc.settings) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_imports_stage_unless_the_library_is_the_default(tmp_path):
    svc, _ = make(tmp_path, photos_dir(tmp_path / "a", {"ridge/x.jpg": jpeg(TS)}))
    assert storage.import_dir(svc.settings) == storage.staging_dir(svc.settings)
    assert svc.sd_config()["library"] == str(storage.staging_dir(svc.settings))
    lib = library(svc)
    svc.add_storage(storage.library_source(svc.settings), make_default=True)
    assert storage.import_dir(svc.settings) == lib and svc.sd_config()["library"] == str(lib)


def test_staged_photos_wait_when_the_default_cant_take_writes(tmp_path):
    svc, _ = make(tmp_path, photos_dir(tmp_path / "a", {"ridge/x.jpg": jpeg(TS)}))
    f = staged(svc, "north/2026-10-03/IMG_0001.JPG", jpeg(TS))
    svc.poll_once()
    st = svc.forward.status()
    assert f.exists() and st["waiting"] == 1 and "can't take writes" in st["problem"]
    assert "Nothing is lost" in st["problem"]
    assert svc.status_extra()["imports_waiting"]["waiting"] == 1


def test_staged_photos_move_into_the_library_when_it_becomes_the_default(tmp_path):
    svc, _ = make(tmp_path, photos_dir(tmp_path / "a", {"ridge/x.jpg": jpeg(TS)}))
    staged(svc, "north/2026-10-03/IMG_0001.JPG", jpeg(TS))
    lib = library(svc)
    sid = svc.add_storage(storage.library_source(svc.settings), make_default=True)["id"]
    svc.poll_once()
    assert (lib / "north/2026-10-03/IMG_0001.JPG").exists() and not svc.forward.staged()
    assert q(svc, "SELECT source_id, camera FROM photos WHERE path = 'north/2026-10-03/IMG_0001.JPG'") == \
        [(sid, "north")]


@pytest.fixture
def remote(tmp_path, monkeypatch):
    """The default storage is a real rclone connection writing into a local folder (allowed for tests only)."""
    if not HAS_RCLONE:
        pytest.skip("needs rclone")
    monkeypatch.setattr(uploads, "TEST_TYPES", {"local"})
    folder = tmp_path / "offsite" / "Trailcams"
    (folder / "north").mkdir(parents=True)
    s = Settings(data_dir=tmp_path / "data", source=f"rclone:nas:{folder}", tz="America/Denver",
                 weather_enabled=False, api_token="test-token")
    d = Path(s.data_dir) / "rclone"
    d.mkdir(parents=True, exist_ok=True)
    (d / "rclone.conf").write_text("[nas]\ntype = local\n")
    svc = Service(s, detector=FakeDetector(), classifier=FakeClassifier(), source=FakeSource())
    return svc, folder


def accept(svc):
    with svc.writer() as con:
        uploads.record_ack(con, uploads.target(svc.settings).key, "2026-10-03T00:00:00+00:00")


def test_imports_are_sent_to_the_default_storage_and_checked(remote):
    svc, folder = remote
    a = staged(svc, "north/2026-10-03/IMG_0001.JPG", jpeg(TS))
    staged(svc, "north/2026-10-03/CLIP0001.MP4", b"a video, copied too")
    (folder / "north" / "2026-10-03").mkdir()
    (folder / "north" / "2026-10-03" / "IMG_0001.JPG").write_bytes(b"someone else's file")
    svc.forward.run_once()                                        # the write warning isn't accepted yet: it waits
    assert a.exists() and "accept the warning" in svc.forward.status()["problem"]
    accept(svc)
    svc.storages.down.add(svc.storages.default)                   # not answering: it waits
    svc.forward.run_once()
    assert a.exists() and "isn't answering" in svc.forward.status()["problem"]
    svc.storages.down.clear()
    svc.forward.run_once()
    assert not svc.forward.staged() and svc.forward.status() == {**svc.forward.status(), "waiting": 0, "problem": None}
    day = folder / "north" / "2026-10-03"
    assert (day / "IMG_0001.JPG").read_bytes() == b"someone else's file"                # never overwritten
    assert (day / "IMG_0001~2.JPG").read_bytes() == jpeg(TS) and (day / "CLIP0001.MP4").exists()
    assert q(svc, "SELECT source_id, path, camera, status FROM photos") == [
        (1, "north/2026-10-03/IMG_0001~2.JPG", "north", "queued")]                       # the video isn't a photo
    assert storage.staging_dir(svc.settings).is_dir() and not list(storage.staging_dir(svc.settings).glob("north"))


def test_imports_go_into_the_folder_given_to_the_camera(remote):
    svc, folder = remote
    accept(svc)
    with svc.writer() as con:
        con.execute("INSERT INTO cameras (camera, name, created_at) VALUES ('north', 'North', 't')")
        con.execute("INSERT INTO folder_cameras (source_id, folder, camera) VALUES (1, 'North feeder', 'north')")
    staged(svc, "north/2026-10-03/IMG_0001.JPG", jpeg(TS))
    svc.forward.run_once()
    assert (folder / "North feeder" / "2026-10-03" / "IMG_0001.JPG").exists()
    assert q(svc, "SELECT camera FROM photos") == [("north",)]


def test_a_failed_send_keeps_the_photo_and_tries_again(remote):
    svc, folder = remote
    accept(svc)
    f = staged(svc, "north/2026-10-03/IMG_0001.JPG", jpeg(TS))
    os.chmod(folder / "north", stat.S_IRUSR | stat.S_IXUSR)
    try:
        if os.access(folder / "north", os.W_OK):
            pytest.skip("running as a user who can write anywhere")
        svc.poll_once()
        st = svc.forward.status()
        assert f.exists() and st["waiting"] == 1 and "failed" in st["problem"] and "Nothing is lost" in st["problem"]
    finally:
        os.chmod(folder / "north", 0o755)
    svc.poll_once()                                               # the next look: sent
    assert not f.exists() and (folder / "north" / "2026-10-03" / "IMG_0001.JPG").exists()


# --------------------------------------------------------------------------- the words
def test_storage_words(tmp_path):
    d = tmp_path / "data"
    (d / "rclone").mkdir(parents=True)
    (d / "rclone" / "rclone.conf").write_text(
        "[nas]\ntype = smb\nhost = nas.example.com\nuser = cams\n\n[nas2]\ntype = smb\nhost = nas2.example.com\n\n"
        "[bucket]\ntype = s3\nprovider = Wasabi\n\n[pi]\ntype = sftp\nhost = pi.example.com\n")
    lib = "local:/drive/CheapHunter/photos"
    w = storages.describe("rclone:nas:trailcam", d, lib)
    assert (w["short"], w["where"]) == ("NAS", "On your NAS (SMB)") and "folder trailcam" in w["detail"]
    w = storages.describe("rclone:bucket:my-bucket/cams", d, lib)
    assert w["where"] == "On Wasabi (S3)" and "bucket my-bucket" in w["detail"]
    assert storages.describe("rclone:pi:photos", d, lib)["where"] == "On your server (SFTP)"
    assert storages.describe(lib, d, lib)["where"] == "On this server"
    assert storages.describe("rclone:gone:x", d, lib)["kind"] == "gone"
    rows = storages.labelled([{"spec": "rclone:nas:a"}, {"spec": "rclone:nas2:b"}], d, lib)
    assert [r["short"] for r in rows] == ["NAS", "NAS 2"]
    assert storages.place("NAS", "creek") == "NAS › creek" and storages.place("NAS", "/") == "NAS › top folder"
    for r in rows:                                                # never a secret in the words
        assert "pass" not in str(r).lower()


# --------------------------------------------------------------------------- Upload photos → Save to
def test_upload_save_to_another_storage(two):
    svc, client, a, b, sid = two
    lib = library(svc)
    lsid = svc.add_storage(storage.library_source(svc.settings))["id"]
    svc.poll_once()
    info = client.get("/api/v1/admin/uploads", headers=ADMIN).json()
    assert not info["target"]["ok"]                                   # the default is a folder it can only read
    ch = info["choices"]
    assert ch["default"] == 1 and {x["id"]: x["ok"] for x in ch["storages"]} == {1: False, sid: False, lsid: True}
    assert ch["camera_storage"] == {}                                  # no camera has photos where uploads can go
    ack = {"accept": True, "version": uploads.WRITE_WARNING_VERSION}
    r = client.post("/api/v1/admin/uploads", headers=ADMIN, json={"camera": "ridge", "files": 1, "bytes": 1000,
                                                                   "storage": lsid, "warning": ack})
    assert r.status_code == 201, r.text
    data = jpeg(TS.replace(hour=12))
    put = client.put(f"/api/v1/admin/uploads/{r.json()['id']}/files", headers=ADMIN,
                     params={"name": "IMG_0500.JPG"}, content=data).json()
    assert put["result"] == "added"
    rel = q(svc, "SELECT path FROM photos WHERE source_id = ?", lsid)[0][0]
    assert rel.startswith("ridge/") and (lib / rel).read_bytes() == data
    assert client.get("/api/v1/admin/uploads", headers=ADMIN).json()["choices"]["camera_storage"] == {"ridge": lsid}


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_folder_card_words_name_the_storage_and_send_only_changes():
    # folders.js: "Save will do this" names each folder with its storage, and only changed folders are sent
    from chforecast.web import WEB_DIR
    ov = {"cameras": [{"camera": "water", "name": "Water <hole>"}],
          "storages": [{"id": 2, "folders": [
              {"folder": "WaterHole2", "place": "NAS › WaterHole2", "photos": 12, "read": True, "camera": "WaterHole2",
               "camera_exists": False, "new_camera_name": "WaterHole2"},
              {"folder": "Food plot", "place": "NAS › Food plot", "photos": 0, "read": True, "camera": "Food plot",
               "camera_exists": False, "new_camera_name": "Food Plot"},
              {"folder": "Old", "place": "NAS › Old", "photos": 3, "read": True, "camera": "old",
               "camera_exists": True, "new_camera_name": "Old"},
              {"folder": "same", "place": "NAS › same", "photos": 5, "read": True, "camera": "water",
               "camera_exists": True, "new_camera_name": "Same"}]},
              {"id": 3, "folders": [{"folder": "WaterHole2", "place": "Wasabi › WaterHole2", "photos": 4, "read": False,
                                     "camera": "WaterHole2", "camera_exists": False, "new_camera_name": "WaterHole2"}]}]}
    js = ("globalThis.window = globalThis; require(%s); const F = window.chfFolders, ov = %s;"
          "const a = F.initial(ov), b = JSON.parse(JSON.stringify(a));"
          "b['2|WaterHole2'].cam = 'water'; b['2|Food plot'].cam = F.NEWCAM; b['2|Food plot'].name = ' Back forty ';"
          "b['2|Old'].read = false; b['3|WaterHole2'].read = true;"
          "const c = JSON.parse(JSON.stringify(b)); c['2|Food plot'].name = '';"
          "console.log(JSON.stringify({send: F.changes(ov, a, b), say: F.effects(ov, a, b), unnamed: F.changes(ov, a, c),"
          " ask: F.effects(ov, a, c), none: F.changes(ov, a, a)}))") % (json.dumps(str(WEB_DIR / "folders.js")), json.dumps(ov))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    send = {(x["storage"], x["folder"]): x for x in out["send"]}
    assert set(send) == {(2, "WaterHole2"), (2, "Food plot"), (2, "Old"), (3, "WaterHole2")}     # "same" isn't sent
    assert send[(2, "WaterHole2")]["camera"] == "water" and send[(2, "Food plot")]["new_name"] == "Back forty"
    assert send[(2, "Old")]["read"] is False and send[(3, "WaterHole2")]["read"] is True
    say = " ".join(out["say"])
    assert "NAS › WaterHole2 → Water &lt;hole&gt;: 12 photos move there" in say          # storage named, escaped
    assert "NAS › Food plot → new camera “Back forty”" in say
    assert "NAS › Old isn’t read any more" in say and "Wasabi › WaterHole2 is read again" in say
    assert (2, "Food plot") not in {(x["storage"], x["folder"]) for x in out["unnamed"]}   # no name yet: not sent
    assert any("NAS › Food plot: type the new camera’s name" in x for x in out["ask"])
    assert out["none"] == []


# --------------------------------------------------------------------------- keep photos on this server
def test_older_photos_still_show_after_keep_photos_on_this_server(tmp_path):
    """Settings > Photos > Keep photos on this server > Storage: "use the library" makes this server's own photo
    library the default storage. The photos read before, from the old storage, must still show (on 0.1.16 they were
    "Photo not available": the old photos were looked for in the library). Also after a restart."""
    from chforecast import photocache
    old = photos_dir(tmp_path / "elsewhere", {"ridge/IMG_0001.JPG": jpeg(TS), "creek/IMG_0002.JPG": jpeg(TS, color=(1, 2, 3))})
    svc, client = make(tmp_path, old)
    svc.poll_once()
    drain(svc)
    before = [r[0] for r in q(svc, "SELECT photo_id FROM photos WHERE status = 'done' ORDER BY photo_id")]
    assert len(before) == 2

    def shows(client, pid):
        for url in (f"/web/api/photos/{pid}/thumb", f"/web/api/photos/{pid}"):
            r = client.get(url, headers=ADMIN)
            assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg", (url, r.status_code)
            assert photocache.HEADER not in r.headers, f"{url}: Photo not available"

    d = client.post("/web/api/admin/storage/use-library", headers=ADMIN).json()
    assert d["drive"]["uses_library"]
    lib = storage.library_dir(svc.settings)
    assert svc.settings.source == storage.library_source(svc.settings)
    # a new photo in the library is read too, and the old storage is still read
    photos_dir(lib, {"feeder/IMG_0003.JPG": jpeg(TS.replace(hour=8), color=(70, 80, 90))})
    svc.poll_once()
    drain(svc)
    done = q(svc, "SELECT photo_id, source_id, path FROM photos WHERE status = 'done' ORDER BY photo_id")
    assert len(done) == 3 and done[2][2] == "feeder/IMG_0003.JPG" and done[2][1] != done[0][1]
    shutil.rmtree(photocache.cache_dir(svc.settings.data_dir), ignore_errors=True)     # nothing kept: read again
    for pid, *_ in done:
        shows(client, pid)
    # after a restart, the same
    svc2, client2 = make(tmp_path, old)
    for pid, *_ in done:
        shows(client2, pid)


# ------------------------------------------------------------------ Upload photos: a photo folder it can only read
def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(root.rglob("*")) if p.is_file()}


def test_read_only_folder_offers_keep_uploads_on_this_server(tmp_path):
    a = photos_dir(tmp_path / "photos", {"ridge/IMG_0001.JPG": jpeg(TS)})
    svc, client = make(tmp_path, a)
    svc.poll_once()
    before = _tree(a)
    t = client.get("/api/v1/admin/uploads", headers=ADMIN).json()["target"]
    assert not t["ok"] and t["problem"] == uploads.READ_ONLY_FOLDER          # the app's words are unchanged
    assert t["fix"] == {"kind": "use_library", "button": "Keep uploads on this server",
                        "message": "Your photos live in a folder this server can only read. To add photos from this "
                                   "computer, the server needs its own place to keep them."}
    # the one tap: the same change as Settings → Photos → Read photos from here
    d = client.post("/web/api/admin/storage/use-library", headers=ADMIN).json()
    assert d["drive"]["uses_library"] and svc.settings.source == storage.library_source(svc.settings)
    t = client.get("/api/v1/admin/uploads", headers=ADMIN).json()["target"]
    assert t["ok"] and t["kind"] == "library" and t["fix"] is None
    lib = storage.library_dir(svc.settings)
    assert lib.is_dir() and not list(lib.rglob("*.chf-write-check-*")) and not a.samefile(lib)
    assert not str(lib).startswith(str(a))                                     # its own place, not in the photos
    # the photos where they were: untouched, and still read
    assert _tree(a) == before
    assert [r["spec"] for r in storages.active(svc.reader())] == ["local:" + str(a), storage.library_source(svc.settings)]


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_keep_uploads_on_this_server_fails_plainly_and_changes_nothing(tmp_path):
    a = photos_dir(tmp_path / "photos", {"ridge/IMG_0001.JPG": jpeg(TS)})
    svc, client = make(tmp_path, a)
    root = storage.storage_root(svc.settings)
    (root / "photos").mkdir(parents=True)
    for d in ("photos", "inbox"):
        (root / d).mkdir(exist_ok=True)
    (root / "photos").chmod(0o500)                                             # there, but it can't be written
    try:
        r = client.post("/web/api/admin/storage/use-library", headers=ADMIN)
    finally:
        (root / "photos").chmod(0o700)
    assert r.status_code == 500
    msg = r.json()["detail"]
    assert msg.startswith("The server couldn't make its own photo folder (permission denied), so nothing was changed.")
    assert "try again" in msg and "Errno" not in msg and str(root) not in msg
    assert svc.settings.source == "local:" + str(a)
    assert client.get("/api/v1/admin/uploads", headers=ADMIN).json()["target"]["fix"]["kind"] == "use_library"


def test_read_only_sign_in_and_link_get_plain_words_too(tmp_path):
    s = Settings(data_dir=tmp_path / "data", source="rclone:gd:Trailcams", tz="America/Denver",
                 weather_enabled=False, api_token="test-token")
    d = Path(s.data_dir) / "rclone"
    d.mkdir(parents=True)
    (d / "rclone.conf").write_text("[gd]\ntype = drive\nscope = drive.readonly\ntoken = {}\n")
    t = uploads.target(s)
    assert t.kind is None and t.problem.startswith("Your photo storage (")
    assert t.out()["fix"]["message"].startswith("Your photos live in ") and "which this server can only read" in t.plain
    # a storage that's down, or a login that isn't allowed to write: no "keep uploads here", it's fixed where it is
    assert uploads.target(s, spec="rclone:gone:x").out()["fix"] is None


def test_share_keys_never_reach_upload_or_the_storage_change(tmp_path):
    a = photos_dir(tmp_path / "photos", {"ridge/IMG_0001.JPG": jpeg(TS)})
    svc, client = make(tmp_path, a)
    key = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast", "activity"]})
    bearer = {"Authorization": "Bearer " + key.json()["token"]}
    for method, path in (("GET", "/api/v1/admin/uploads"), ("POST", "/web/api/admin/storage/use-library")):
        assert client.request(method, path, headers=bearer).status_code == 403
        assert client.request(method, path).status_code == 401
    assert svc.settings.source == "local:" + str(a)
