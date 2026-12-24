"""Tidy the top of a storage (tidy.py): the quick look for loose photos, the offer, and the move into a folder of
their own (copy, check, then delete the original, one photo at a time), only with the owner's yes and the
accepted write warning, never over a file that's there, resumable after a crash, results and Teach labels kept.
Also the top of a storage's own folder key (sources.TOP: a real main/ folder is a camera folder), card folders
(DCIM/100MEDIA) as part of the top, each storage's top waiting for its own pick, and the schema 12 upgrade.
Made-up photos in temporary folders only (and a real rclone writing into one)."""
from __future__ import annotations

import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast import db, photosync, pipeline, storage, tidy, uploads
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service
from chforecast.sources import TOP, camera_name, camera_of, nice_name, open_source, top_keys
from tests.conftest import FakeClassifier, FakeDetector, jpeg

ADMIN = {"X-API-Token": "test-token"}
ACK = {"accept": True, "version": uploads.WRITE_WARNING_VERSION}
T0 = datetime(2026, 11, 3, 6, 0)
HAS_RCLONE = shutil.which("rclone") is not None


def put(root: Path, rel: str, i: int = 0) -> bytes:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    data = jpeg(T0 + timedelta(minutes=13 * i), color=((i * 37) % 255, (i * 91) % 255, 60))
    p.write_bytes(data)
    return data


def lib_settings(tmp_path) -> Settings:
    s = Settings(data_dir=tmp_path / "data", source="", tz="America/Denver", weather_enabled=False,
                 api_token="test-token")
    s.source = storage.library_source(s)
    storage.ensure_dirs(s)
    return s


def make(s: Settings):
    svc = Service(s, detector=FakeDetector(), classifier=FakeClassifier(),
                  source=open_source(s.source, s.data_dir))
    return svc, TestClient(create_app(svc))


def messy_top(root: Path) -> dict[str, bytes]:
    """A storage as a card dump leaves it: loose photos, a dated folder, a card's DCIM tree, a camera folder,
    hidden files and a video."""
    out = {}
    for i, rel in enumerate(["IMG_0001.JPG", "IMG_0002.JPG", "2026-11-03/IMG_0003.JPG", "2026-11-03/IMG_0004.JPG",
                             "DCIM/100MEDIA/IMG_0005.JPG", "DCIM/100MEDIA/IMG_0001.JPG"]):
        out[rel] = put(root, rel, i)
    put(root, "creek/IMG_0100.JPG", 20)
    (root / "._IMG_0001.JPG").write_bytes(b"mac")              # hidden: left alone
    (root / ".hidden.jpg").write_bytes(b"x")
    for rel, data in VIDEOS.items():                         # trail-cam videos: they move too (any case)
        (root / rel).write_bytes(data)
    (root / "notes.txt").write_bytes(b"x")                    # not a photo or a video: left alone
    (root / "DCIM" / "100MEDIA" / "._IMG_0005.JPG").write_bytes(b"mac")
    (root / "._VID_0002.MP4").write_bytes(b"mac")             # hidden: left alone
    return out


VIDEOS = {"DCIM/100MEDIA/VID_0001.MP4": b"video", "clip.avi": b"avi", "2026-11-03/PICT0009.Mov": b"mov"}


def q(svc, sql, *a):
    return [tuple(r) for r in svc.reader().execute(sql, a)]


def start(client, sid=1, folder="Unsorted 2026-12-22", warning=ACK, **kw):
    body = {"folder": folder, **kw}
    if warning is not None:
        body["warning"] = warning
    return client.post(f"/web/api/admin/storages/{sid}/tidy/start", headers=ADMIN, json=body)


@pytest.fixture
def lib(tmp_path):
    s = lib_settings(tmp_path)
    root = storage.library_dir(s)
    files = messy_top(root)
    svc, client = make(s)
    yield svc, client, root, files
    svc.tidy.stop_soon()


# --------------------------------------------------------------------------- names and the top's folder key
def test_the_top_has_a_key_no_folder_can_have():
    assert TOP == "/" and camera_of("IMG_1.JPG") == TOP and camera_of("10-03-2026/IMG_1.JPG") == TOP
    assert camera_of("main/IMG_1.JPG") == "main"                    # a real folder named main is a camera folder
    assert camera_of("DCIM/100MEDIA/IMG_1.JPG") == TOP and camera_of("dcim/x.jpg") == TOP
    assert camera_of("100BMCIM/IMG_1.JPG") == TOP                   # a card's folder copied by itself
    assert camera_of("creek/DCIM/100MEDIA/IMG_1.JPG") == "creek"
    assert top_keys([("DCIM", True), ("main", True), ("creek", True)]) == {TOP, "main", "creek"}


def test_all_caps_names_arent_mangled():
    assert nice_name("DCIM") == "DCIM" and nice_name("north_ridge") == "North Ridge"
    assert nice_name("McCoy cam") == "McCoy Cam" and nice_name("cam08") == "Cam08"
    assert camera_name(TOP) == "Main camera" and camera_name("BTC8E") == "BTC8E"


def test_a_real_main_folder_is_read_like_any_camera_folder(tmp_path):
    root = tmp_path / "photos"
    put(root, "main/IMG_0001.JPG", 1)
    put(root, "IMG_0002.JPG", 2)                                     # loose at the top: waits
    s = Settings(data_dir=tmp_path / "data", source=f"local:{root}", tz="America/Denver", weather_enabled=False,
                 api_token="test-token")
    svc, client = make(s)
    svc.poll_once()
    assert q(svc, "SELECT path, camera FROM photos") == [("main/IMG_0001.JPG", "main")]
    f = {x["folder"]: x for x in client.get("/web/api/admin/folders", headers=ADMIN).json()["storages"][0]["folders"]}
    assert f["main"]["photos"] == 1 and not f["main"]["waiting"] and not f["main"]["top"]
    assert f[TOP]["waiting"] and f[TOP]["top"]


def test_a_card_tree_at_the_top_waits_like_loose_photos(tmp_path):
    root = tmp_path / "photos"
    put(root, "DCIM/100MEDIA/IMG_0001.JPG", 1)
    put(root, "creek/IMG_0002.JPG", 2)
    s = Settings(data_dir=tmp_path / "data", source=f"local:{root}", tz="America/Denver", weather_enabled=False,
                 api_token="test-token")
    svc, _ = make(s)
    svc.poll_once()
    assert q(svc, "SELECT camera FROM cameras") == [("creek",)]       # no "Dcim" camera


def test_each_storage_top_waits_for_its_own_pick(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    put(a, "IMG_0001.JPG", 1)
    put(a, "creek/IMG_0002.JPG", 2)
    put(b, "IMG_0003.JPG", 3)                                        # loose at the top of the second storage
    put(b, "Ridge/IMG_0004.JPG", 4)
    put(a, "Ridge/IMG_0005.JPG", 5)
    s = Settings(data_dir=tmp_path / "data", source=f"local:{a}", tz="America/Denver", weather_enabled=False,
                 api_token="test-token")
    svc, client = make(s)
    svc.poll_once()
    r = client.post("/web/api/admin/folders", headers=ADMIN, json={"folders": [
        {"storage": 1, "folder": TOP, "read": True, "camera": "creek"},
        {"storage": 1, "folder": "Ridge", "read": True, "new_name": "Ridge stand"}]})
    assert r.status_code == 200, r.text
    sid = svc.add_storage(f"local:{b}")["id"]
    svc.poll_once()
    with svc.reader() as con:
        assert pipeline.main_waits(con, 1) is False and pipeline.main_waits(con, sid) is True
        assert TOP not in pipeline.inherited_map(con, sid)
    got = dict(q(svc, "SELECT path, camera FROM photos WHERE source_id = ?", sid))
    assert "IMG_0003.JPG" not in got                                  # waits for its own pick
    assert got["Ridge/IMG_0004.JPG"] == q(svc, "SELECT camera FROM photos WHERE path = 'Ridge/IMG_0005.JPG'")[0][0]
    ov = client.get("/web/api/admin/folders", headers=ADMIN).json()
    top2 = next(f for st in ov["storages"] if st["id"] == sid for f in st["folders"] if f["folder"] == TOP)
    assert top2["waiting"] and top2["camera"] is None


# --------------------------------------------------------------------------- the schema 12 upgrade
def test_upgrade_gives_the_top_its_own_key_and_keeps_card_cameras(tmp_path):
    path = tmp_path / "old.db"
    con = db.init(path)
    con.execute("UPDATE meta SET value = '11' WHERE key = 'schema_version'")
    con.execute("INSERT INTO sources (source_id, spec, enabled, is_default, added_at) VALUES (2, 'local:/b', 1, 0, "
                "'2026-10-01T00:00:00') ON CONFLICT DO NOTHING")
    con.execute("INSERT INTO folder_cameras (source_id, folder, camera, read) VALUES (1, 'main', 'creek', 1)")
    con.execute("INSERT INTO folder_cameras (source_id, folder, camera, read) VALUES (2, 'DCIM', NULL, 1)")
    for cam, name in (("creek", "Creek"), ("DCIM", "Dcim"), ("north_ridge", "North Ridge")):
        con.execute("INSERT INTO cameras (camera, name, clock, created_at) VALUES (?, ?, 'local', '2026-10-01')",
                    (cam, name))
    con.execute("INSERT INTO photos (source_id, path, size, status, camera, queued_at) VALUES "
                "(2, 'DCIM/100MEDIA/IMG_1.JPG', 5, 'done', 'DCIM', '2026-10-01T00:00:00')")
    con.commit()
    con.close()
    con = db.init(path)
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION) == "14"
    rows = {(r[0], r[1]): r[2] for r in con.execute("SELECT source_id, folder, camera FROM folder_cameras")}
    assert rows == {(1, TOP): "creek", (2, TOP): "DCIM"}             # the card folder's camera is the top's now
    names = dict(con.execute("SELECT camera, name FROM cameras").fetchall())
    assert names["DCIM"] == "DCIM" and names["north_ridge"] == "North Ridge" and names["creek"] == "Creek"
    assert pipeline.camera_for("DCIM/101MEDIA/IMG_2.JPG", pipeline.folder_map(con, 2)) == "DCIM"
    assert con.execute("SELECT count(*) FROM tidy_jobs").fetchone()[0] == 0


# --------------------------------------------------------------------------- the quick look
def test_scan_counts_the_loose_photos_and_nothing_else(tmp_path):
    root = tmp_path / "s"
    files = messy_top(root)
    sc = tidy.scan(tidy.LocalStore(root))
    assert sc["photos"] == 6 and sc["videos"] == 3 and set(sc["files"]) == set(files) | set(VIDEOS)
    assert sc["loose"] == 2 and sc["dated"] == ["2026-11-03"] and sc["card"] == ["DCIM"]
    assert sc["other_files"] == 1                                     # notes.txt; hidden files aren't counted
    assert sc["first"] and sc["last"] and sc["first"] <= sc["last"]
    assert not any(p.startswith("creek/") or "/." in p or p.startswith(".") for p in sc["files"])


def test_the_offer_after_adding_a_storage(lib):
    svc, client, root, files = lib
    svc.tidy.scan(1, wait=True)
    ov = client.get("/web/api/admin/folders", headers=ADMIN).json()["storages"][0]
    assert ov["tidy"]["scan"]["photos"] == 6 and "files" not in ov["tidy"]["scan"]
    o = client.get("/web/api/admin/storages/1/tidy", headers=ADMIN).json()
    assert o["writable"] and not o["accepted"] and o["warning"]["version"] == uploads.WRITE_WARNING_VERSION
    assert any("deletes the original" in p for p in o["warning"]["points"])
    assert o["default_folder"].startswith("Unsorted ")
    assert client.post("/web/api/admin/storages/1/tidy/dismiss", headers=ADMIN).json()["overview"]["storages"][0][
        "tidy"]["dismissed"]


def test_a_new_storage_gets_its_quick_look(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    put(a, "creek/IMG_0001.JPG", 1)
    put(b, "IMG_0002.JPG", 2)
    s = Settings(data_dir=tmp_path / "data", source=f"local:{a}", tz="America/Denver", weather_enabled=False,
                 api_token="test-token")
    svc, client = make(s)
    sid = svc.add_storage(f"local:{b}")["id"]
    for _ in range(50):
        if svc.tidy.scanned(sid):
            break
        import time
        time.sleep(0.05)
    assert svc.tidy.scanned(sid)["photos"] == 1


# --------------------------------------------------------------------------- the move
def test_the_write_warning_comes_first_and_is_shared_with_uploads(lib):
    svc, client, root, files = lib
    r = start(client, warning=None)
    assert r.status_code == 409 and r.json()["needs_ack"] and r.json()["warning"]["points"]
    assert (root / "IMG_0001.JPG").is_file() and not (root / "Unsorted 2026-12-22").exists()   # nothing moved
    assert q(svc, "SELECT count(*) FROM tidy_jobs") == [(0,)]
    r = start(client, warning={"accept": True, "version": uploads.WRITE_WARNING_VERSION - 1})
    assert r.status_code == 409 and r.json()["needs_ack"]                            # an older warning: no
    r = start(client)
    assert r.status_code == 200, r.text
    svc.tidy.wait(30)
    key = q(svc, "SELECT target FROM tidy_jobs")[0][0]
    assert uploads.ack_ok(svc.reader(), key)          # the same acceptance as uploads: uploads don't ask again
    assert client.get("/api/v1/admin/uploads", headers=ADMIN).json()["accepted"]


def test_move_copies_checks_then_deletes_and_leaves_everything_else(lib):
    svc, client, root, files = lib
    r = start(client, new_name="Card dump")
    assert r.status_code == 200, r.text
    svc.tidy.wait(30)
    new = root / "Unsorted 2026-12-22"
    for rel, data in {**files, **VIDEOS}.items():
        assert not (root / rel).exists() and (new / rel).read_bytes() == data      # byte for byte, videos too
    assert (root / "creek" / "IMG_0100.JPG").is_file() and not (new / "creek").exists()
    assert (root / "._IMG_0001.JPG").read_bytes() == b"mac" and (root / ".hidden.jpg").is_file()
    assert (root / "notes.txt").is_file() and (root / "._VID_0002.MP4").is_file()   # other and hidden: left there
    assert (root / "DCIM" / "100MEDIA" / "._IMG_0005.JPG").is_file()                # so the card folder stays
    assert not (root / "2026-11-03").exists()                                        # emptied: gone
    assert not list(new.rglob("*.chf-part"))
    j = client.get("/web/api/admin/storages/1/tidy", headers=ADMIN).json()["job"]
    assert j["state"] == "done" and j["done"] == 9 and j["failed"] == 0 and j["left"] == 0
    assert j["videos"] == 3 and j["videos_done"] == 3
    svc.poll_once()
    cams = dict(q(svc, "SELECT path, camera FROM photos"))
    cam = q(svc, "SELECT camera FROM cameras WHERE name = 'Card dump'")[0][0]
    assert {p: c for p, c in cams.items() if p.startswith("Unsorted")} == {f"Unsorted 2026-12-22/{r}": cam
                                                                          for r in files}   # no video rows
    ov = client.get("/web/api/admin/folders", headers=ADMIN).json()["storages"][0]
    f = {x["folder"]: x for x in ov["folders"]}
    assert f["Unsorted 2026-12-22"]["camera"] == cam and TOP not in f              # the top is empty now


def test_a_folder_name_thats_there_or_looks_like_the_top_is_refused(lib):
    svc, client, root, files = lib
    assert start(client, folder="creek").status_code == 409             # a new folder can't be one that's there
    assert start(client, folder="CREEK").status_code == 409
    assert start(client, folder="notes.txt").status_code == 409         # nor a file's name
    for bad in ("2026-11-03", "DCIM", "100MEDIA", ".hidden", "_x", "a/b", ""):
        assert start(client, folder=bad).status_code in (409, 422), bad
    assert (root / "IMG_0001.JPG").is_file()


def test_videos_of_any_case_move_and_get_no_photo_row(tmp_path):
    root = tmp_path / "s"
    for rel in ("A.MP4", "b.avi", "c.Mov", "d.m4v", "2026-11-03/E.MTS", "DCIM/100MEDIA/F.AVI"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(rel.encode())
    (root / "._A.MP4").write_bytes(b"mac")
    (root / "readme.txt").write_bytes(b"x")
    sc = tidy.scan(tidy.LocalStore(root))
    assert sc["photos"] == 0 and sc["videos"] == 6 and sc["other_files"] == 1
    assert tidy.is_video("X.MP4") and tidy.is_video("x.mov") and not tidy.is_video("._X.MP4")
    assert not tidy.is_video("x.jpg") and not tidy.is_video("x.txt")


def test_only_videos_at_the_top_still_get_the_offer_and_move(tmp_path):
    s = lib_settings(tmp_path)
    root = storage.library_dir(s)
    put(root, "creek/IMG_0001.JPG", 1)
    (root / "CLIP0001.MP4").write_bytes(b"v1")
    (root / "clip0002.avi").write_bytes(b"v2")
    svc, client = make(s)
    svc.tidy.scan(1, wait=True)
    assert svc.tidy.scanned(1)["videos"] == 2
    assert start(client, folder="Clips").status_code == 200
    svc.tidy.wait(30)
    assert (root / "Clips" / "CLIP0001.MP4").read_bytes() == b"v1" and not (root / "CLIP0001.MP4").exists()
    assert (root / "Clips" / "clip0002.avi").read_bytes() == b"v2"
    svc.poll_once()
    assert not [p for (p,) in q(svc, "SELECT path FROM photos") if p.startswith("Clips/")]   # never analyzed
    svc.tidy.stop_soon()


def test_move_into_a_camera_folder_thats_there(lib):
    svc, client, root, files = lib
    clash = put(root, "creek/IMG_0001.JPG", 30)                   # a photo of that name is there already
    svc.poll_once()
    with svc.writer() as w:                                       # creek is read as a camera the owner named
        from chforecast import folders
        folders.save(w, svc.settings, [{"storage": 1, "folder": "creek", "read": True, "camera": None,
                                        "new_name": "Creek bottom"}])
    cam = q(svc, "SELECT camera FROM cameras WHERE name = 'Creek bottom'")[0][0]
    n_cams = q(svc, "SELECT count(*) FROM cameras")[0][0]
    r = start(client, folder="CREEK", existing=True)              # any case: the folder that's there
    assert r.status_code == 200, r.text
    svc.tidy.wait(30)
    j = svc.tidy.job(svc.reader(), 1)
    assert j["state"] == "done" and j["folder"] == "creek" and j["camera"] == cam and j["done"] == 9
    assert (root / "creek" / "IMG_0001.JPG").read_bytes() == clash          # never overwritten
    assert (root / "creek" / "IMG_0001~2.JPG").read_bytes() == files["IMG_0001.JPG"]   # gets ~2
    assert (root / "creek" / "IMG_0100.JPG").is_file()
    assert (root / "creek" / "2026-11-03" / "IMG_0003.JPG").read_bytes() == files["2026-11-03/IMG_0003.JPG"]
    assert not (root / "IMG_0001.JPG").exists() and not (root / "IMG_0002.JPG").exists()
    svc.poll_once()
    moved = {p: c for p, c in q(svc, "SELECT path, camera FROM photos") if p.startswith("creek/")}
    assert len(moved) == 8 and set(moved.values()) == {cam}       # 6 moved + the 2 that were there
    assert q(svc, "SELECT count(*) FROM cameras")[0][0] == n_cams  # no new camera
    assert q(svc, "SELECT name FROM cameras WHERE camera = ?", cam) == [("Creek bottom",)]


def test_an_existing_folder_must_be_there_and_read(lib):
    svc, client, root, files = lib
    for bad in ("nope", "2026-11-03", "DCIM", "notes.txt", ".hidden.jpg"):
        assert start(client, folder=bad, existing=True).status_code == 409, bad
    with svc.writer() as w:
        from chforecast import folders
        folders.save(w, svc.settings, [{"storage": 1, "folder": "creek", "read": False, "camera": None,
                                        "new_name": None}])
    r = start(client, folder="creek", existing=True)
    assert r.status_code == 409 and "unchecked" in r.json()["detail"]
    assert (root / "IMG_0001.JPG").is_file() and q(svc, "SELECT count(*) FROM tidy_jobs") == [(0,)]


def test_never_over_a_file_thats_there(tmp_path):
    root = tmp_path / "s"
    put(root, "IMG_0001.JPG", 1)
    (root / "New").mkdir()
    (root / "New" / "IMG_0001.JPG").write_bytes(b"someone else's")
    st = tidy.LocalStore(root)
    tmp = tmp_path / "t"
    tmp.write_bytes(b"ours")
    with pytest.raises(FileExistsError):
        st.put(tmp, "New/IMG_0001.JPG")
    assert (root / "New" / "IMG_0001.JPG").read_bytes() == b"someone else's"
    t = tidy.Tidy.__new__(tidy.Tidy)
    assert t._free(st, "New", "IMG_0001.JPG") == "New/IMG_0001~2.JPG"


def test_results_and_teach_labels_stay_and_nothing_is_checked_again(tmp_path):
    """A server from before the top waited read it as "Main camera": the moved photos keep their records."""
    s = lib_settings(tmp_path)
    root = storage.library_dir(s)
    put(root, "IMG_0001.JPG", 1)
    put(root, "2026-11-03/IMG_0002.JPG", 2)
    svc, client = make(s)
    with svc.writer() as con:
        pipeline.ensure_camera(con, "main", s)
        for rel in ("IMG_0001.JPG", "2026-11-03/IMG_0002.JPG"):
            con.execute("INSERT INTO photos (source_id, path, size, status, camera, queued_at) VALUES "
                        "(1, ?, ?, 'queued', 'main', '2026-11-03T00:00:00')", (rel, (root / rel).stat().st_size))
    svc.work_once()
    before = q(svc, "SELECT photo_id, path, status, processed_at FROM photos ORDER BY photo_id")
    assert all(r[2] == "done" for r in before)
    pid = before[0][0]
    with svc.writer() as con:
        con.execute("INSERT INTO user_labels (photo_id, label, vec, labeled_at) VALUES (?, 'buck', x'00', "
                    "'2026-11-04')", (pid,))
    sightings = q(svc, "SELECT count(*) FROM sightings")[0][0]
    assert sightings
    r = start(client, new_name="Field cam")
    assert r.status_code == 200, r.text
    svc.tidy.wait(30)
    svc.poll_once()
    svc.work_once()
    cam = q(svc, "SELECT camera FROM cameras WHERE name = 'Field cam'")[0][0]
    after = q(svc, "SELECT photo_id, path, status, processed_at, camera FROM photos ORDER BY photo_id")
    assert [(a[0], a[2], a[3]) for a in after] == [(b[0], b[2], b[3]) for b in before]   # same records, not redone
    assert [a[1] for a in after] == ["Unsorted 2026-12-22/IMG_0001.JPG", "Unsorted 2026-12-22/2026-11-03/IMG_0002.JPG"]
    assert {a[4] for a in after} == {cam}
    assert q(svc, "SELECT count(*), min(camera) FROM sightings") == [(sightings, cam)]
    assert q(svc, "SELECT photo_id, label FROM user_labels") == [(pid, "buck")]
    assert q(svc, "SELECT count(*) FROM cameras WHERE camera = 'main'") == [(0,)]       # emptied: gone


def test_settle_moves_takes_the_moved_files_for_the_same_photos(tmp_path):
    """Had the database not followed (a move made by hand, or a crash between the delete and the record), the
    poll's settle_moves would still take them for the same photos: same name and size, same place inside."""
    s = lib_settings(tmp_path)
    root = storage.library_dir(s)
    put(root, "IMG_0001.JPG", 1)
    put(root, "2026-11-03/IMG_0001.JPG", 2)                   # the same name twice: told apart by the place inside
    svc, client = make(s)
    with svc.writer() as con:
        pipeline.ensure_camera(con, "main", s)
        for rel in ("IMG_0001.JPG", "2026-11-03/IMG_0001.JPG"):
            con.execute("INSERT INTO photos (source_id, path, size, status, camera, queued_at) VALUES "
                        "(1, ?, ?, 'queued', 'main', '2026-11-03T00:00:00')", (rel, (root / rel).stat().st_size))
        con.execute("INSERT INTO folder_cameras (source_id, folder, camera, read) VALUES (1, 'Unsorted', 'main', 1)")
    svc.work_once()
    ids = dict(q(svc, "SELECT path, photo_id FROM photos"))
    (root / "Unsorted" / "2026-11-03").mkdir(parents=True)
    (root / "IMG_0001.JPG").rename(root / "Unsorted" / "IMG_0001.JPG")
    (root / "2026-11-03" / "IMG_0001.JPG").rename(root / "Unsorted" / "2026-11-03" / "IMG_0001.JPG")
    svc.poll_once()
    got = dict(q(svc, "SELECT path, photo_id FROM photos"))
    assert got == {"Unsorted/IMG_0001.JPG": ids["IMG_0001.JPG"],
                   "Unsorted/2026-11-03/IMG_0001.JPG": ids["2026-11-03/IMG_0001.JPG"]}
    assert q(svc, "SELECT count(*) FROM photos WHERE status != 'done'") == [(0,)]


class Crash(BaseException):
    """The server stopping dead (not an error the move would note and go on from)."""


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
@pytest.mark.parametrize("where", ["after_copy", "after_delete", "mid_copy"])
def test_a_crash_partway_loses_nothing_and_the_move_goes_on_at_restart(tmp_path, monkeypatch, where):
    s = lib_settings(tmp_path)
    root = storage.library_dir(s)
    files = messy_top(root)
    svc, client = make(s)
    calls = {"n": 0}
    real_delete, real_done, real_put = tidy.LocalStore.delete, tidy.Tidy._done, tidy.LocalStore.put

    def boom_delete(self, rel):
        calls["n"] += 1
        if calls["n"] == 3:
            raise Crash()                    # the copy is there and checked, the original too
        return real_delete(self, rel)

    def boom_done(self, job, f, dest):
        calls["n"] += 1
        if calls["n"] == 3:
            raise Crash()                    # the original is gone, the record not updated yet
        return real_done(self, job, f, dest)

    def boom_put(self, tmp, rel):
        calls["n"] += 1
        if calls["n"] == 3:
            p = self._p(rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"half a photo")   # a part written at the final name, then nothing
            raise Crash()
        return real_put(self, tmp, rel)
    target, name, fn = {"after_copy": (tidy.LocalStore, "delete", boom_delete),
                        "after_delete": (tidy.Tidy, "_done", boom_done),
                        "mid_copy": (tidy.LocalStore, "put", boom_put)}[where]
    real = getattr(target, name)
    monkeypatch.setattr(target, name, fn)
    assert start(client).status_code == 200
    svc.tidy.wait(30)
    j = svc.tidy.job(svc.reader(), 1)
    assert j["state"] == "running" and j["done"] == 2                # stopped dead on the third photo
    new = root / "Unsorted 2026-12-22"
    for rel, data in {**files, **VIDEOS}.items():                    # every file in one place or the other
        assert (root / rel).exists() or (new / rel).read_bytes() == data
    monkeypatch.setattr(target, name, real)
    svc2, client2 = make(s)                                          # the restart
    svc2.tidy.resume_all()
    svc2.tidy.wait(30)
    j = svc2.tidy.job(svc2.reader(), 1)
    assert j["state"] == "done" and j["done"] == 9 and j["failed"] == 0
    for rel, data in {**files, **VIDEOS}.items():
        assert not (root / rel).exists()
        assert (new / rel).read_bytes() == data or (where == "mid_copy" and any(
            p.read_bytes() == data for p in new.rglob(Path(rel).stem + "~*")))
    if where == "mid_copy":                                          # the odd file is left, never overwritten
        assert any(p.read_bytes() == b"half a photo" for p in new.rglob("*") if p.is_file())
    svc2.tidy.stop_soon()


def test_stop_and_continue(lib, monkeypatch):
    svc, client, root, files = lib
    real = tidy.Tidy.move_one

    def slow(self, job, store, f):
        out = real(self, job, store, f)
        if svc.tidy.job(svc.reader(), 1)["done"] == 2:
            self._stop.set()
        return out
    monkeypatch.setattr(tidy.Tidy, "move_one", slow)
    assert start(client).status_code == 200
    svc.tidy.wait(30)
    j = client.get("/web/api/admin/storages/1/tidy", headers=ADMIN).json()["job"]
    assert j["state"] == "stopped" and j["done"] == 2 and j["left"] == 7
    assert start(client, folder="Other").status_code == 409          # finish this one first
    svc.poll_once()                                                  # a poll in between changes nothing
    r = client.post("/web/api/admin/storages/1/tidy/resume", headers=ADMIN, json={})
    assert r.status_code == 200, r.text
    svc.tidy.wait(30)
    assert svc.tidy.job(svc.reader(), 1)["state"] == "done"


def test_polls_leave_the_storage_alone_while_photos_move(lib, monkeypatch):
    svc, client, root, files = lib
    import time
    since = time.monotonic()
    with svc.tidy._lock:
        svc.tidy._running = 1
    try:
        listed = []
        monkeypatch.setattr(svc.storages.srcs[1], "list", lambda: listed.append(1) or [])
        svc.poll_once()
        assert not listed                                            # not even listed
        assert svc.tidy.touched(1, since)
    finally:
        with svc.tidy._lock:
            svc.tidy._running = None


def test_a_read_only_storage_isnt_offered_the_move(tmp_path):
    root = tmp_path / "photos"
    files = messy_top(root)
    s = Settings(data_dir=tmp_path / "data", source=f"local:{root}", tz="America/Denver", weather_enabled=False,
                 api_token="test-token")
    svc, client = make(s)
    o = client.get("/web/api/admin/storages/1/tidy", headers=ADMIN).json()
    assert not o["writable"] and "can't move these photos" in o["problem"] and "Pick the camera" in o["problem"]
    assert o["warning"] is None
    r = start(client)
    assert r.status_code == 409 and r.json()["read_only"]
    for rel, data in files.items():
        assert (root / rel).read_bytes() == data
    assert q(svc, "SELECT count(*) FROM tidy_jobs") == [(0,)] and q(svc, "SELECT count(*) FROM write_acks") == [(0,)]


def test_share_keys_cant_reach_it(lib):
    svc, client, root, files = lib
    from chforecast import access
    with svc.writer() as con:
        _, key = access.create(con, "k", ["forecast", "activity"], "2026-12-01T00:00:00")
    h = {"X-API-Token": key}
    assert client.get("/web/api/admin/storages/1/tidy", headers=h).status_code in (401, 403)
    r = client.post("/web/api/admin/storages/1/tidy/start", headers=h, json={"folder": "X", "warning": ACK})
    assert r.status_code in (401, 403)
    assert (root / "IMG_0001.JPG").is_file()


# --------------------------------------------------------------------------- connected storage (a real rclone)
@pytest.mark.skipif(not HAS_RCLONE, reason="needs rclone")
def test_move_on_connected_storage_with_rclone(tmp_path, monkeypatch):
    monkeypatch.setattr(uploads, "TEST_TYPES", {"local"})
    folder = tmp_path / "nas" / "Trailcams"
    files = messy_top(folder)
    s = Settings(data_dir=tmp_path / "data", source=f"rclone:nas:{folder}", tz="America/Denver",
                 weather_enabled=False, api_token="test-token")
    d = Path(s.data_dir) / "rclone"
    d.mkdir(parents=True, exist_ok=True)
    (d / "rclone.conf").write_text("[nas]\ntype = local\n")
    svc, client = make(s)
    svc.tidy.scan(1, wait=True)
    assert svc.tidy.scanned(1)["photos"] == 6, svc.tidy.scanned(1)
    o = client.get("/web/api/admin/storages/1/tidy", headers=ADMIN).json()
    assert o["writable"], o
    (folder / "Unsorted 2026-12-22").mkdir()                          # taken: refused
    assert start(client).status_code == 409
    r = start(client, folder="Card dump")
    assert r.status_code == 200, r.text
    svc.tidy.wait(60)
    j = svc.tidy.job(svc.reader(), 1)
    assert j["state"] == "done" and j["done"] == 9 and j["videos_done"] == 3, j
    for rel, data in {**files, **VIDEOS}.items():
        assert not (folder / rel).exists() and (folder / "Card dump" / rel).read_bytes() == data
    assert (folder / "._IMG_0001.JPG").is_file() and (folder / "notes.txt").is_file()
    svc.tidy.stop_soon()


def test_the_move_tables_are_left_out_of_a_merge():
    from chforecast import merge
    assert {"tidy_jobs", "tidy_files"} <= set(merge.DROPPED)


def test_the_move_tables_are_made(tmp_path):
    con = db.init(tmp_path / "x.db")
    cols = {r[1] for r in con.execute("PRAGMA table_info(tidy_files)")}
    assert {"job_id", "src", "dest", "size", "sha256", "state"} <= cols


# --------------------------------------------------------------------------- the offer's words (folders.js)
@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_offer_words_for_each_state():
    import json
    import subprocess
    from chforecast.web import WEB_DIR
    sc = {"photos": 214, "loose": 12, "dated": ["2026-11-03"], "card": ["DCIM"], "first": "2026-11-03",
          "last": "2026-11-12", "cut": False}
    job = {"id": 1, "folder": "Unsorted 2026-12-22", "camera": "u", "total": 214, "done": 87, "skipped": 0,
           "failed": 0, "left": 127, "failures": [], "error": None}
    cases = {
        "offer": {"scan": sc, "writable": True, "default_folder": "Unsorted 2026-12-22"},
        "readonly": {"scan": sc, "writable": False, "problem": "Read-only, so the server can't move these photos."},
        "running": {"scan": sc, "writable": True, "job": {**job, "state": "running"}},
        "stopped": {"scan": sc, "writable": True, "job": {**job, "state": "stopped"}},
        "done": {"scan": sc, "writable": True, "job": {**job, "state": "done", "done": 214, "left": 0}},
        "dismissed": {"scan": sc, "writable": True, "dismissed": True},
    }
    js = ("globalThis.window = globalThis; require(%s); const F = window.chfFolders, ov = {cameras: []}, c = %s;"
          "const out = {}; for (const k in c) out[k] = F.tidyHtml(ov, {id: 2, enabled: true, tidy: c[k]}, {});"
          "console.log(JSON.stringify(out))") % (json.dumps(str(WEB_DIR / "folders.js")), json.dumps(cases))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert "We found 214 photos" in out["offer"] and "data-tidygo" in out["offer"] and "Leave them" in out["offer"]
    assert "DCIM" in out["offer"] and "Unsorted 2026-12-22" in out["offer"]
    assert "data-tidygo" not in out["readonly"] and "Pick their camera" in out["readonly"]
    assert "87 of 214 photos" in out["running"] and "data-tidystop" in out["running"]
    assert "data-tidyresume" in out["stopped"] and "Nothing was lost" in out["stopped"]
    assert "Done: 214 photos moved" in out["done"]
    assert out["dismissed"] == ""
    assert "A new folder" in out["offer"] and "data-tidydest" in out["offer"]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_offer_counts_videos_and_lists_folders_to_join():
    import json
    import subprocess
    from chforecast.web import WEB_DIR
    sc = {"photos": 214, "videos": 12, "loose": 12, "dated": [], "card": ["DCIM"], "first": "2026-11-03",
          "last": "2026-11-12", "cut": False}
    folders = [{"folder": "/", "top": True, "read": False, "waiting": True, "camera": None},
               {"folder": "creek", "read": True, "camera": "c1"},
               {"folder": "old", "read": False, "camera": "c2"},
               {"folder": "gone", "read": True, "camera": "c3", "in_storage": False}]
    tidy_ = {"scan": sc, "writable": True, "default_folder": "Unsorted 2026-12-22"}
    js = ("globalThis.window = globalThis; require(%s); const F = window.chfFolders, ov = {cameras: [{camera: 'c1', "
          "name: 'Creek bottom'}]}, s = {id: 2, enabled: true, tidy: %s, folders: %s};"
          "console.log(JSON.stringify({a: F.tidyHtml(ov, s, {}), b: F.tidyHtml(ov, s, {2: {dest: 'creek'}}),"
          "w: [F.itemsWords(3, 0), F.itemsWords(0, 2), F.itemsWords(1, 1)]}))") % (
        json.dumps(str(WEB_DIR / "folders.js")), json.dumps(tidy_), json.dumps(folders))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert "We found 214 photos and 12 videos" in out["a"] and "Move 214 photos and 12 videos" in out["a"]
    assert 'value="creek"' in out["a"] and 'value="old"' not in out["a"] and 'value="gone"' not in out["a"]
    assert 'value="/"' not in out["a"] and "data-tidyfolder" in out["a"]
    assert "data-tidyfolder" not in out["b"] and "They join the folder <b>creek</b>" in out["b"]
    assert "Creek bottom" in out["b"]
    assert out["w"] == ["3 photos", "2 videos", "1 photo and 1 video"]
