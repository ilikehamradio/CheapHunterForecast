"""Messy real-world storages, read through real local folders: a Mac's hidden "._" files, a drive unplugged or a
folder that can't be read, a camera folder renamed, and a copy of a photo on another storage when the photo it
counted through goes. Made-up photos only."""
from __future__ import annotations

import os
import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service
from chforecast.sources import Entry, LocalSource, _filter, top_keys
from tests.conftest import FakeClassifier, FakeDetector, jpeg
from tests.oldschema import drop_columns

ADMIN = {"X-API-Token": "test-token"}
T0 = datetime(2026, 10, 3, 6, 0)


def put(root: Path, rel: str, i: int):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(jpeg(T0 + timedelta(minutes=13 * i), color=((i * 37) % 255, (i * 91) % 255, 60)))


def make(tmp_path, photos: Path):
    s = Settings(data_dir=tmp_path / "data", source="local:" + str(photos), tz="America/Denver",
                 weather_enabled=False, api_token="test-token")
    svc = Service(s, detector=FakeDetector(), classifier=FakeClassifier())
    return svc, TestClient(create_app(svc))


def run(svc, n=2):
    for _ in range(n):
        svc.poll_once()
        svc.work_once()


def q(svc, sql, *a):
    return [tuple(r) for r in svc.reader().execute(sql, a)]


def counted(client) -> dict[str, int]:
    return {c["camera"]: c["photos"] for c in client.get("/api/v1/status", headers=ADMIN).json()["cameras"]}


# --------------------------------------------------------------------------- hidden files
def test_hidden_files_are_not_photos():
    # a Mac writes "._IMG_0001.JPG" (not a photo) beside each photo it copies to a shared drive or a FAT card
    got = _filter([Entry("ridge/IMG_0001.JPG", 10), Entry("ridge/._IMG_0001.JPG", 4), Entry(".hidden.jpg", 3),
                   Entry("._IMG_0002.JPG", 4)])
    assert [e.path for e in got] == ["ridge/IMG_0001.JPG"]
    assert top_keys([("._IMG_0002.JPG", False), ("ridge", True)]) == {"ridge"}   # no "top of the storage" row


def test_a_macs_hidden_files_never_fail(tmp_path):
    photos = tmp_path / "photos"
    for i in range(3):
        put(photos, f"ridge/IMG_{i:04d}.JPG", i)
    (photos / "ridge/._IMG_0000.JPG").write_bytes(b"\x00\x05\x16\x07 not a photo")
    svc, client = make(tmp_path, photos)
    run(svc)
    assert q(svc, "SELECT status, count(*) FROM photos GROUP BY status") == [("done", 3)]


# --------------------------------------------------------------------------- a folder that can't be read
def test_a_folder_that_isnt_there_is_a_storage_down(tmp_path):
    with pytest.raises(FileNotFoundError):
        LocalSource(str(tmp_path / "unplugged")).list()
    photos = tmp_path / "photos"
    put(photos, "ridge/IMG_0000.JPG", 0)
    svc, client = make(tmp_path, photos)
    run(svc)
    shutil.move(photos, tmp_path / "away")                         # the drive unplugged
    run(svc)
    st = client.get("/api/v1/status", headers=ADMIN).json()
    assert st["storages"][0]["state"] == "down" and "isn't there" in st["last_poll_error"]
    assert counted(client) == {"ridge": 1}                         # nothing lost meanwhile


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
def test_a_folder_that_cant_be_read_is_never_taken_for_deleted_photos(tmp_path):
    # the bug: a folder that couldn't be read was left out of the listing without a word, so the storage showed
    # as fine and Sync photos with storage offered to remove that folder's photos and results
    photos = tmp_path / "photos"
    for i in range(3):
        put(photos, f"ridge/IMG_{i:04d}.JPG", i)
    put(photos, "creek/IMG_0010.JPG", 10)
    svc, client = make(tmp_path, photos)
    run(svc)
    os.chmod(photos / "ridge", 0)
    try:
        with pytest.raises(RuntimeError, match="couldn't read the folder"):
            LocalSource(str(photos)).list()
        run(svc)
        assert client.get("/api/v1/status", headers=ADMIN).json()["storages"][0]["state"] == "down"
        svc.photo_check.start(svc, background=False)
        st = client.get("/web/api/admin/photos/check", headers=ADMIN).json()
        assert st["state"] == "failed" and not st["can_sync"] and st["missing"] == 0
    finally:
        os.chmod(photos / "ridge", 0o755)
    assert counted(client) == {"creek": 1, "ridge": 3}


# --------------------------------------------------------------------------- a camera folder renamed
def test_a_renamed_camera_folder_stays_the_same_camera(tmp_path):
    # the bug: renaming "ridge" to "Ridge Stand" in the storage made a new camera and dropped the old one, with its
    # name, property, place, clock and its place on share keys (a key limited to it then saw nothing)
    photos = tmp_path / "photos"
    for i in range(4):
        put(photos, f"ridge/IMG_{i:04d}.JPG", i)
    put(photos, "creek/IMG_0010.JPG", 10)
    svc, client = make(tmp_path, photos)
    run(svc)
    prop = client.post("/api/v1/properties", headers=ADMIN, json={"name": "Back lease", "lat": 40.0,
                                                                  "lon": -100.0}).json()["property_id"]
    assert client.patch("/api/v1/cameras/ridge", headers=ADMIN, json={"property_id": prop, "lat": 40.1, "lon": -100.1,
                                                                      "name": "Ridge stand"}).status_code == 200
    key = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "friend", "scopes": ["forecast", "activity"],
                                                                 "cameras": ["ridge"]}).json()
    ids = q(svc, "SELECT photo_id FROM photos WHERE camera = 'ridge' ORDER BY path")
    shutil.move(photos / "ridge", photos / "Ridge Stand")
    put(photos, "Ridge Stand/IMG_0099.JPG", 99)                    # and a new photo since
    run(svc)
    assert q(svc, "SELECT camera, name, property_id, lat, lon FROM cameras ORDER BY camera") == [
        ("creek", "Creek", 1, None, None), ("ridge", "Ridge stand", prop, 40.1, -100.1)]
    assert q(svc, "SELECT photo_id FROM photos WHERE path LIKE 'Ridge Stand/%' AND path != 'Ridge Stand/IMG_0099.JPG' "
                  "ORDER BY path") == ids                           # the same records: nothing read again
    assert counted(client) == {"creek": 1, "ridge": 5}
    f = {x["folder"]: x for x in client.get("/web/api/admin/folders", headers=ADMIN).json()["storages"][0]["folders"]}
    assert f["Ridge Stand"]["camera"] == "ridge" and "ridge" not in f
    keys = client.get("/api/v1/share-keys", headers=ADMIN).json()["keys"]
    assert [k["cameras"] for k in keys] == [["ridge"]]
    r = client.get("/api/v1/visits", headers={"Authorization": "Bearer " + key["token"]})
    assert r.status_code == 200 and len(r.json()) == 5


def test_a_camera_never_named_follows_its_folders_new_name(tmp_path):
    # "ridge" was never named by the owner: after the folder became "Ridge Stand" the app said "Ridge" still.
    # "creek" was named by the owner ("Creek bottom"): that name stays when its folder is renamed.
    photos = tmp_path / "photos"
    for i in range(2):
        put(photos, f"ridge/IMG_{i:04d}.JPG", i)
        put(photos, f"creek/IMG_{i + 10:04d}.JPG", i + 10)
    svc, client = make(tmp_path, photos)
    run(svc)
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"name": "Creek bottom"}).status_code == 200
    assert client.patch("/api/v1/cameras/ridge", headers=ADMIN, json={"name": "Ridge", "note": "by the oak"}).status_code == 200
    assert q(svc, "SELECT camera, name_set FROM cameras ORDER BY camera") == [("creek", 1), ("ridge", 0)]  # same name: not owner's
    shutil.move(photos / "ridge", photos / "Ridge Stand")
    shutil.move(photos / "creek", photos / "lower_creek")
    run(svc)
    assert q(svc, "SELECT camera, name, note FROM cameras ORDER BY camera") == [
        ("creek", "Creek bottom", ""), ("ridge", "Ridge Stand", "by the oak")]
    shutil.move(photos / "Ridge Stand", photos / "north_ridge")        # and again: it keeps following
    run(svc)
    assert q(svc, "SELECT name FROM cameras WHERE camera = 'ridge'") == [("North Ridge",)]
    assert client.patch("/api/v1/cameras/ridge", headers=ADMIN, json={"name": "Big oak"}).status_code == 200
    shutil.move(photos / "north_ridge", photos / "oak")                # named now: it stays
    run(svc)
    assert q(svc, "SELECT name, name_set FROM cameras WHERE camera = 'ridge'") == [("Big oak", 1)]
    assert counted(client) == {"creek": 2, "ridge": 2}


def test_older_databases_count_a_name_other_than_the_folders_as_the_owners(tmp_path):
    from chforecast import db
    path = tmp_path / "chf.db"
    con = db.init(path)
    con.execute("INSERT INTO cameras (camera, name, created_at) VALUES ('ridge', 'Ridge', 'x'), ('creek', 'Creek bottom', 'x'),"
                " ('main', 'Main camera', 'x'), ('old_oak', 'Old Oak', 'x'), ('cam2', 'Ridge Stand', 'x'), ('cam3', 'Mine', 'x')")
    con.execute("INSERT INTO folder_cameras (source_id, folder, camera) VALUES (1, 'Ridge Stand', 'cam2'), (1, 'x', 'cam3')")
    con.commit()
    # back to schema 11: no name_set column
    drop_columns(con, "cameras", "name_set")
    con.execute("UPDATE meta SET value = '11' WHERE key = 'schema_version'")
    con.commit()
    con.close()
    con = db.init(path)
    assert [tuple(r) for r in con.execute("SELECT camera, name_set FROM cameras ORDER BY camera")] == [
        ("cam2", 0), ("cam3", 1), ("creek", 1), ("main", 0), ("old_oak", 0), ("ridge", 0)]
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION)


def test_a_new_camera_named_in_folders_and_cameras_is_the_owners(tmp_path):
    photos = tmp_path / "photos"
    put(photos, "cam07/IMG_0001.JPG", 1)
    svc, client = make(tmp_path, photos)
    run(svc)
    r = client.post("/web/api/admin/folders", headers=ADMIN, json={"folders": [
        {"storage": 1, "folder": "cam07", "read": True, "camera": None, "new_name": "Back forty"}]})
    assert r.status_code == 200, r.text
    run(svc)
    assert ("Back forty", 1) in q(svc, "SELECT name, name_set FROM cameras")


def test_photos_moved_into_a_camera_folder_there_already_go_to_its_camera(tmp_path):
    photos = tmp_path / "photos"
    for i in range(2):
        put(photos, f"ridge/IMG_{i:04d}.JPG", i)
    put(photos, "creek/IMG_0010.JPG", 10)
    svc, client = make(tmp_path, photos)
    run(svc)
    for p in (photos / "ridge").iterdir():
        shutil.move(p, photos / "creek" / p.name)
    (photos / "ridge").rmdir()
    run(svc)
    assert counted(client) == {"creek": 3}


# --------------------------------------------------------------------------- copies on another storage
def two_storages(tmp_path):
    nas, cloud = tmp_path / "nas", tmp_path / "cloud"
    for i in range(3):
        put(nas, f"ridge/IMG_{i:04d}.JPG", i)
    shutil.copytree(nas, cloud)
    svc, client = make(tmp_path, nas)
    run(svc)
    assert client.post("/web/api/admin/storages", headers=ADMIN, json={"source": "local:" + str(cloud)}).status_code == 200
    run(svc)
    assert q(svc, "SELECT source_id, status, count(*) FROM photos GROUP BY 1, 2") == [(1, "done", 3), (2, "duplicate", 3)]
    return svc, client


def test_removing_a_storage_keeps_the_copies_on_another_one_counted(tmp_path):
    # the bug: the copies on the cloud stayed 'duplicate' of photos that were gone, so they counted nowhere
    svc, client = two_storages(tmp_path)
    r = client.post("/web/api/admin/storages/1/remove", headers=ADMIN, json={"photos": "remove"})
    assert r.status_code == 200 and r.json()["photos_removed"] == 3
    run(svc)
    assert q(svc, "SELECT source_id, status, count(*) FROM photos GROUP BY 1, 2") == [(2, "done", 3)]
    assert counted(client) == {"ridge": 3}
    assert q(svc, "SELECT count(*) FROM sightings") == [(3,)]


def test_sync_removing_a_photo_keeps_its_copy_counted(tmp_path):
    from chforecast import photosync
    svc, client = two_storages(tmp_path)
    (tmp_path / "nas/ridge/IMG_0000.JPG").unlink()
    listing = {e.path: e.size for e in LocalSource(str(tmp_path / "nas")).list()}
    with svc.writer() as con:
        out = photosync.apply(con, svc.settings, listing, "9999-01-01T00:00:00", sid=1)
    assert out["removed"] == 1
    run(svc)
    assert counted(client) == {"ridge": 3}                         # the cloud's copy counts now
    assert q(svc, "SELECT source_id, status, count(*) FROM photos GROUP BY 1, 2") == [
        (1, "done", 2), (2, "done", 1), (2, "duplicate", 2)]
