"""Upload photos (uploads.py, upload_web.py): owner only, saved into the photo source itself (this server's library or
connected storage that can be written), never into a read-only one, never overwriting anything, only after the
write warning is accepted for that storage. Checked by content, limited in size, safe names, duplicates skipped,
EXIF date kept, queued for the detector at once. All local: a temporary folder, or a real rclone writing into one."""
import io
import os
import shutil
import stat
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from chforecast import db, pipeline, storage, uploads
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.sources import open_source
from tests.conftest import FakeClassifier, FakeDetector, jpeg
from tests.oldschema import drop_columns

ADMIN = {"X-API-Token": "test-token"}
ACK = {"accept": True, "version": uploads.WRITE_WARNING_VERSION}
TS = datetime(2026, 10, 3, 6, 41, 12)
HAS_RCLONE = shutil.which("rclone") is not None


def make(settings, source=None):
    from chforecast.service import Service
    svc = Service(settings, detector=FakeDetector(), classifier=FakeClassifier(),
                  source=source or open_source(settings.source, settings.data_dir))
    return svc, TestClient(create_app(svc))


@pytest.fixture
def lib_settings(tmp_path):
    s = Settings(data_dir=tmp_path / "data", source="", tz="America/Denver", weather_enabled=False,
                 api_token="test-token")
    s.source = storage.library_source(s)
    storage.ensure_dirs(s)
    return s


@pytest.fixture
def lib(lib_settings):
    svc, client = make(lib_settings)
    return svc, client, storage.library_dir(lib_settings)


def begin(client, camera="North feeder", files=1, size=1000, warning=ACK):
    body = {"camera": camera, "files": files, "bytes": size}
    if warning is not None:
        body["warning"] = warning
    return client.post("/api/v1/admin/uploads", headers=ADMIN, json=body)


def put(client, imp, name, data):
    return client.put(f"/api/v1/admin/uploads/{imp}/files", headers=ADMIN, params={"name": name}, content=data)


def files_under(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()
                  and not p.name.startswith("."))


# --------------------------------------------------------------------------- the warning
def test_nothing_is_written_until_the_warning_is_accepted(lib):
    svc, client, library = lib
    info = client.get("/api/v1/admin/uploads", headers=ADMIN).json()
    assert info["target"]["ok"] and info["target"]["kind"] == "library" and not info["accepted"]
    w = info["warning"]
    assert w["version"] == uploads.WRITE_WARNING_VERSION and w["accept"]
    text = " ".join(w["points"]).lower()
    for must in ("write", "delete", "backup", "separate folder", "responsible", "no warranty", "sections 15",
                 "lost"):
        assert must in text, must
    r = begin(client, warning=None)
    assert r.status_code == 409 and r.json()["needs_ack"] and r.json()["warning"]["version"] == w["version"]
    assert begin(client, warning={"accept": True, "version": 0}).status_code == 409
    assert begin(client, warning={"accept": False, "version": uploads.WRITE_WARNING_VERSION}).status_code == 409
    assert files_under(library) == []
    assert svc.reader().execute("SELECT count(*) FROM write_acks").fetchone()[0] == 0
    r = begin(client)
    assert r.status_code == 201, r.text
    a = svc.reader().execute("SELECT version, accepted_at FROM write_acks WHERE target = 'library'").fetchone()
    assert a[0] == uploads.WRITE_WARNING_VERSION and a[1]
    # accepted once: later batches don't ask again
    assert begin(client, warning=None).status_code == 201
    assert client.get("/api/v1/admin/uploads", headers=ADMIN).json()["accepted"]


def test_a_new_warning_version_asks_again(lib, monkeypatch):
    svc, client, _ = lib
    assert begin(client).status_code == 201
    nxt = uploads.WRITE_WARNING_VERSION + 1
    monkeypatch.setattr(uploads, "WRITE_WARNING_VERSION", nxt)
    monkeypatch.setitem(uploads.WRITE_WARNING, "version", nxt)
    assert not client.get("/api/v1/admin/uploads", headers=ADMIN).json()["accepted"]
    r = begin(client, warning=None)
    assert r.status_code == 409 and r.json()["needs_ack"]
    assert begin(client, warning=ACK).status_code == 409          # the old version's acceptance isn't enough
    assert begin(client, warning={"accept": True, "version": nxt}).status_code == 201


# --------------------------------------------------------------------------- the library on this server
def test_upload_into_the_library_keeps_exif_and_queues_for_the_detector(lib):
    svc, client, library = lib
    data = jpeg(TS)
    imp = begin(client, files=1, size=len(data)).json()
    assert imp["source"] == "upload" and imp["state"] == "copying" and imp["camera"] == "North feeder"
    r = put(client, imp["id"], "IMG_0001.JPG", data)
    assert r.status_code == 200 and r.json()["result"] == "added" and r.json()["saved_as"] == "IMG_0001.JPG"
    day = datetime.now().strftime("%Y-%m-%d")
    saved = library / "North feeder" / day / "IMG_0001.JPG"
    assert saved.read_bytes() == data                       # byte for byte: the EXIF date is still in it
    row = svc.reader().execute("SELECT * FROM photos").fetchone()
    assert row["path"] == f"North feeder/{day}/IMG_0001.JPG" and row["status"] == "queued"
    assert row["camera"] == "North feeder" and row["size"] == len(data)
    # the detector reads it from the photo source like any other photo: the camera's time is the EXIF date
    while pipeline.process_one(svc.reader(), svc.source, svc.detector, svc.classifier, svc.settings):
        pass
    row = svc.reader().execute("SELECT * FROM photos").fetchone()
    assert row["status"] == "done" and row["cam_time"] == TS.isoformat()
    # and a later look at the source doesn't queue it again (same path and size)
    assert pipeline.ingest(svc.reader(), svc.source, svc.settings) == 0
    done = client.post(f"/api/v1/admin/uploads/{imp['id']}/finish", headers=ADMIN).json()
    assert done["state"] == "done" and done["files_done"] == 1 and done["files_failed"] == 0
    listed = client.get("/api/v1/admin/imports", headers=ADMIN).json()["recent"][0]
    assert listed["id"] == imp["id"] and listed["source"] == "upload"
    # finished: no more photos into it
    r = put(client, imp["id"], "IMG_0002.JPG", jpeg(TS, color=(1, 2, 3)))
    assert r.status_code == 409 and r.json()["finished"]


def test_duplicates_are_skipped_and_nothing_is_overwritten(lib):
    svc, client, library = lib
    a, b = jpeg(TS), jpeg(TS, color=(200, 10, 10))
    imp = begin(client, files=5).json()["id"]
    assert put(client, imp, "IMG_0001.JPG", a).json()["result"] == "added"
    assert put(client, imp, "IMG_0001.JPG", a).json()["result"] == "already"         # same content
    assert put(client, imp, "copy of it.jpg", a).json()["result"] == "already"       # same content, other name
    r = put(client, imp, "IMG_0001.JPG", b).json()                                     # same name, other photo
    assert r["result"] == "added" and r["saved_as"] == "IMG_0001~2.JPG"
    day = datetime.now().strftime("%Y-%m-%d")
    assert (library / "North feeder" / day / "IMG_0001.JPG").read_bytes() == a       # the first one untouched
    assert (library / "North feeder" / day / "IMG_0001~2.JPG").read_bytes() == b
    client.post(f"/api/v1/admin/uploads/{imp}/finish", headers=ADMIN)
    # a later batch, a later day: still the same photos
    imp2 = begin(client, files=2).json()["id"]
    assert put(client, imp2, "IMG_0001.JPG", a).json()["result"] == "already"
    assert put(client, imp2, "IMG_0001.JPG", b).json()["result"] == "already"
    # a photo the SD-card import brought in already (the library's own index) is skipped too
    c = jpeg(TS, color=(5, 200, 5))
    from chforecast import imports
    (library / "x").mkdir()
    (library / "x" / "c.jpg").write_bytes(c)
    idx = imports.Index(library)
    import hashlib
    idx.add(hashlib.sha256(c).hexdigest(), len(c), "x/c.jpg", "sd")
    idx.close()
    assert put(client, imp2, "c.jpg", c).json()["result"] == "already"
    d = client.post(f"/api/v1/admin/uploads/{imp2}/finish", headers=ADMIN).json()
    assert d["files_skipped"] == 3 and d["files_done"] == 0


def test_a_photo_the_server_read_already_is_skipped_under_any_name_or_camera(lib):
    """A re-upload of a photo that came in another way (the SFTP inbox, an SD-card import, a connected storage):
    the same bytes are "Already there.", whatever its name or camera, so it isn't counted twice."""
    import hashlib
    svc, client, library = lib
    a = jpeg(TS, color=(40, 90, 160))
    with svc.writer() as con:
        pipeline.ensure_camera(con, "Creek", svc.settings)
        pid = con.execute("INSERT INTO photos (path, size, status, camera, queued_at) VALUES (?, ?, 'done', ?, ?)",
                          ("Creek/2026-10-03/PICT0042.JPG", len(a), "Creek", "2026-10-03T00:00:00")).lastrowid
        pipeline.keep_hash(con, pid, len(a), hashlib.sha256(a).hexdigest())
    imp = begin(client).json()["id"]
    r = put(client, imp, "IMG_0001.JPG", a).json()
    assert r["result"] == "already" and r["message"] == "Already there."
    d = client.post(f"/api/v1/admin/uploads/{imp}/finish", headers=ADMIN).json()
    assert d["files_skipped"] == 1 and d["files_done"] == 0
    assert svc.reader().execute("SELECT count(*) FROM photos").fetchone()[0] == 1


def test_same_name_and_size_already_in_that_camera_is_skipped(lib):
    svc, client, library = lib
    a = jpeg(TS)
    with svc.writer() as con:
        pipeline.ensure_camera(con, "North feeder", svc.settings)
        con.execute("INSERT INTO photos (path, size, status, camera, queued_at) VALUES (?, ?, 'done', ?, ?)",
                    ("North feeder/2026-10-03/IMG_0009.JPG", len(a), "North feeder", "2026-10-03T00:00:00"))
    imp = begin(client).json()["id"]
    assert put(client, imp, "IMG_0009.JPG", a).json()["result"] == "already"


def test_have_lists_the_photos_already_there_by_name_and_size(lib):
    # the page asks first and leaves those out, so sending the same 300 photos again after a reload sends only the rest
    svc, client, library = lib
    a, b = jpeg(TS), jpeg(TS, color=(200, 10, 10))
    imp = begin(client, files=2).json()["id"]
    assert put(client, imp, "IMG_0001.JPG", a).json()["result"] == "added"
    client.post(f"/api/v1/admin/uploads/{imp}/finish", headers=ADMIN)
    imp2 = begin(client, files=303).json()["id"]
    many = [["IMG_0001.JPG", len(a)], ["IMG_0001.JPG", len(a) + 1], ["IMG_0002.JPG", len(b)]] + \
        [[f"IMG_{n:04d}.JPG", 5_000_000] for n in range(300)]
    r = client.post(f"/api/v1/admin/uploads/{imp2}/have", headers=ADMIN, json={"files": many})
    assert r.status_code == 200 and r.json() == {"have": [0]}
    # counted as skipped, like a photo sent and found there; the rest still go
    assert put(client, imp2, "IMG_0002.JPG", b).json()["result"] == "added"
    d = client.post(f"/api/v1/admin/uploads/{imp2}/finish", headers=ADMIN).json()
    assert d["files_skipped"] == 1 and d["files_done"] == 1
    # another camera doesn't have it; a finished batch and a share key get no answer
    imp3 = begin(client, camera="Creek", files=1).json()["id"]
    assert client.post(f"/api/v1/admin/uploads/{imp3}/have", headers=ADMIN, json={"files": many[:1]}).json() == {"have": []}
    assert client.post(f"/api/v1/admin/uploads/{imp2}/have", headers=ADMIN, json={"files": many[:1]}).status_code == 409
    assert client.post(f"/api/v1/admin/uploads/{imp3}/have", json={"files": many[:1]}).status_code in (401, 403)
    too_many = [["x.jpg", 1]] * (uploads.MAX_FILES + 1)
    assert client.post(f"/api/v1/admin/uploads/{imp3}/have", headers=ADMIN, json={"files": too_many}).status_code == 422


def test_a_photo_arrives_in_pieces_and_is_written_off_the_event_loop(lib, monkeypatch):
    # several MB come in many small chunks: written and hashed about 1 MB at a time in a worker thread, whole
    from chforecast import upload_web
    import threading
    svc, client, library = lib
    loop_thread, writers = threading.get_ident(), set()
    big = Image.frombytes("RGB", (1600, 1200), os.urandom(1600 * 1200 * 3))     # noise: a big JPEG
    buf, ex = io.BytesIO(), Image.Exif()
    ex[306] = TS.strftime("%Y:%m:%d %H:%M:%S")
    big.save(buf, "JPEG", quality=95, exif=ex)
    data = buf.getvalue()
    assert len(data) > 2 * upload_web.CHUNK
    real = upload_web.run_in_threadpool

    async def spy(fn, *a, **k):
        def wrapped(*a2, **k2):
            writers.add(threading.get_ident())
            return fn(*a2, **k2)
        return await real(wrapped, *a, **k)
    monkeypatch.setattr(upload_web, "run_in_threadpool", spy)
    imp = begin(client, files=1, size=len(data)).json()["id"]

    def pieces():
        for i in range(0, len(data), 64 * 1024):
            yield data[i:i + 64 * 1024]
    r = client.put(f"/api/v1/admin/uploads/{imp}/files", headers=ADMIN, params={"name": "BIG.JPG"}, content=pieces())
    assert r.json()["result"] == "added"
    day = datetime.now().strftime("%Y-%m-%d")
    assert (library / "North feeder" / day / "BIG.JPG").read_bytes() == data
    assert writers and loop_thread not in writers


def test_only_jpeg_photos_by_content(lib):
    svc, client, library = lib
    png = io.BytesIO()
    Image.new("RGB", (40, 30), (1, 2, 3)).save(png, "PNG")
    imp = begin(client, files=5).json()["id"]
    for name, data in (("photo.jpg", png.getvalue()), ("photo.jpg", b"not a photo at all"),
                       ("clip.jpg", b"\x00\x00\x00\x18ftypheic" + b"\x00" * 100), ("empty.jpg", b""),
                       ("fake.jpg", b"\xff\xd8\xff" + b"\x00" * 50)):
        r = put(client, imp, name, data)
        assert r.status_code == 200 and r.json()["result"] == "not_photo", name
    # a real JPEG with another name ending still counts, and is saved as .jpg so the server reads it
    r = put(client, imp, "IMG_0003.png", jpeg(TS)).json()
    assert r["result"] == "added" and r["saved_as"] == "IMG_0003.jpg"
    d = client.post(f"/api/v1/admin/uploads/{imp}/finish", headers=ADMIN).json()
    assert d["files_failed"] == 5 and d["files_done"] == 1
    assert [p for p in files_under(library) if not p.endswith(".db")] == \
        [f"North feeder/{datetime.now():%Y-%m-%d}/IMG_0003.jpg"]


def test_too_big(lib, monkeypatch):
    svc, client, library = lib
    monkeypatch.setattr(uploads, "MAX_FILE_BYTES", 1000)
    data = jpeg(TS)
    assert len(data) > 1000
    imp = begin(client, files=2).json()["id"]
    r = put(client, imp, "big.jpg", data)                      # told by Content-Length: refused before reading
    assert r.status_code == 413 and r.json()["result"] == "too_big"

    def chunks():                                               # no length given: cut off while streaming
        yield data[:900]
        yield data[900:]
    r = client.put(f"/api/v1/admin/uploads/{imp}/files", headers=ADMIN, params={"name": "big2.jpg"}, content=chunks())
    assert r.status_code == 200 and r.json()["result"] == "too_big"
    assert files_under(library) == []
    assert not any((svc.settings.data_dir / "upload-tmp").iterdir())     # nothing left behind


@pytest.mark.parametrize("name,want", [
    ("../../etc/passwd.jpg", "passwd.jpg"), ("..\\..\\Windows\\evil.JPG", "evil.JPG"), ("/abs/x.jpeg", "x.jpeg"),
    (".hidden.jpg", "hidden.jpg"), ("..", "photo.jpg"), ("a/../../b.jpg", "b.jpg"), ("IMG 0001 (2).JPG", "IMG 0001 (2).JPG"),
    ("ünïcødé\x00\n.jpg", "unic_de__.jpg"), ("photo.heic", "photo.jpg"), ("x" * 300 + ".jpg", "x" * 95 + ".jpg"),
    ("", "photo.jpg"), ("...jpg", "jpg.jpg")])
def test_safe_names(name, want):
    got = uploads.safe_name(name)
    assert got == want
    assert "/" not in got and "\\" not in got and not got.startswith(".") and len(got) <= uploads.MAX_NAME


def test_no_path_traversal(lib, tmp_path):
    svc, client, library = lib
    imp = begin(client, files=3).json()["id"]
    for i, name in enumerate(("../../../outside.jpg", "..\\..\\outside2.jpg", "/tmp/outside3.jpg")):
        r = put(client, imp, name, jpeg(TS, color=(i * 40, 9, 9))).json()
        assert r["result"] == "added" and "/" not in r["saved_as"]
    day = datetime.now().strftime("%Y-%m-%d")
    assert [p for p in files_under(library) if not p.endswith(".db")] == \
        sorted(f"North feeder/{day}/{n}" for n in ("outside.jpg", "outside2.jpg", "outside3.jpg"))
    assert not list(tmp_path.glob("outside*")) and not (library.parent / "outside.jpg").exists()


@pytest.mark.parametrize("camera", ["../etc", "a/b", ".hidden", "2026-10-03", "", "x" * 65])
def test_bad_camera_names(lib, camera):
    svc, client, _ = lib
    assert begin(client, camera=camera).status_code == 422


def test_batch_limits(lib, monkeypatch):
    svc, client, _ = lib
    assert begin(client, files=uploads.MAX_FILES + 1).status_code == 422
    assert begin(client, files=0).status_code == 422
    assert begin(client, size=uploads.MAX_BATCH_BYTES + 1).status_code == 422
    monkeypatch.setattr("chforecast.imports.free_bytes", lambda p: 10)
    r = begin(client)
    assert r.status_code == 507 and "full" in r.json()["detail"]


def test_cancel_and_idle_batches_close(lib, monkeypatch):
    svc, client, _ = lib
    imp = begin(client, files=3).json()["id"]
    assert client.post(f"/api/v1/admin/imports/{imp}/cancel", headers=ADMIN).status_code == 202
    assert put(client, imp, "a.jpg", jpeg(TS)).status_code == 409
    imp = begin(client, files=3).json()["id"]
    put(client, imp, "a.jpg", jpeg(TS))
    monkeypatch.setattr(uploads, "IDLE_CLOSE", -1)
    svc.uploads.sweep()
    assert svc.hub.get(imp).state == "done"
    assert put(client, imp, "b.jpg", jpeg(TS, color=(3, 3, 3))).json()["finished"]


# --------------------------------------------------------------------------- where it may and may not write
def test_a_read_only_photo_folder_is_never_written(tmp_path):
    photos = tmp_path / "photos"
    (photos / "creek").mkdir(parents=True)
    (photos / "creek" / "a.jpg").write_bytes(jpeg(TS))
    s = Settings(data_dir=tmp_path / "data", source="local:" + str(photos), tz="America/Denver",
                 weather_enabled=False, api_token="test-token")
    svc, client = make(s)
    info = client.get("/api/v1/admin/uploads", headers=ADMIN).json()
    assert not info["target"]["ok"] and "only read" in info["target"]["problem"]
    r = begin(client)
    assert r.status_code == 409 and "can't be saved there" in r.json()["detail"]
    assert files_under(photos) == ["creek/a.jpg"]
    assert not storage.library_dir(s).exists() or files_under(storage.library_dir(s)) == []


def test_nothing_set_up_yet_uses_the_library_which_becomes_the_source(tmp_path):
    s = Settings(data_dir=tmp_path / "data", source="local:" + str(tmp_path / "nothing-here"), tz="America/Denver",
                 weather_enabled=False, api_token="test-token")
    svc, client = make(s)
    t = client.get("/api/v1/admin/uploads", headers=ADMIN).json()["target"]
    assert t["ok"] and t["kind"] == "library" and t["becomes_source"]
    imp = begin(client).json()["id"]
    assert s.source == storage.library_source(s)
    assert put(client, imp, "a.jpg", jpeg(TS)).json()["result"] == "added"


def _conf(s, text):
    d = Path(s.data_dir) / "rclone"
    d.mkdir(parents=True, exist_ok=True)
    (d / "rclone.conf").write_text(text)


@pytest.mark.parametrize("conf,name,want", [
    ("[gd]\ntype = drive\nscope = drive.readonly\n", "gd", "connected read-only"),
    ("[od]\ntype = onedrive\naccess_scopes = Files.Read offline_access\n", "od", "connected read-only"),
    ("[publink]\ntype = webdav\nurl = https://cloud.example.com/public.php/webdav\n", "publink", "shared link"),
    ("[web]\ntype = http\nurl = https://example.com/\n", "web", "no longer supported")])
def test_read_only_connections_refuse_uploads(tmp_path, conf, name, want):
    s = Settings(data_dir=tmp_path / "data", source=f"rclone:{name}:Trailcams", tz="America/Denver",
                 weather_enabled=False, api_token="test-token")
    _conf(s, conf)
    from tests.conftest import FakeSource
    svc, client = make(s, FakeSource())
    info = client.get("/api/v1/admin/uploads", headers=ADMIN).json()
    assert not info["target"]["ok"] and want in info["target"]["problem"]
    assert begin(client).status_code == 409


@pytest.fixture
def remote(tmp_path, monkeypatch):
    """A real rclone writing into a local folder (a "local" connection, allowed for tests only)."""
    if not HAS_RCLONE:
        pytest.skip("needs rclone")
    monkeypatch.setattr(uploads, "TEST_TYPES", {"local"})
    folder = tmp_path / "nas" / "Trailcams"
    (folder / "creek").mkdir(parents=True)
    s = Settings(data_dir=tmp_path / "data", source=f"rclone:nas:{folder}", tz="America/Denver",
                 weather_enabled=False, api_token="test-token")
    _conf(s, "[nas]\ntype = local\n")
    from tests.conftest import FakeSource
    svc, client = make(s, FakeSource())
    return svc, client, folder


def test_upload_into_connected_storage_with_rclone(remote):
    svc, client, folder = remote
    t = client.get("/api/v1/admin/uploads", headers=ADMIN).json()["target"]
    assert t["ok"] and t["kind"] == "remote" and t["key"] == f"rclone:nas:{folder}"
    assert begin(client, warning=None).json()["needs_ack"]
    a, b = jpeg(TS), jpeg(TS, color=(9, 99, 9))
    day = datetime.now().strftime("%Y-%m-%d")
    existing = folder / "creek" / day / "IMG_0001.JPG"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"someone else's file, not a photo of ours")
    imp = begin(client, camera="creek", files=4).json()["id"]
    r = put(client, imp, "IMG_0001.JPG", a).json()
    assert r["result"] == "added" and r["saved_as"] == "IMG_0001~2.JPG"
    assert existing.read_bytes() == b"someone else's file, not a photo of ours"         # never overwritten
    assert (folder / "creek" / day / "IMG_0001~2.JPG").read_bytes() == a
    assert put(client, imp, "IMG_0001.JPG", a).json()["result"] == "already"
    assert put(client, imp, "IMG_0002.JPG", b).json()["result"] == "added"
    rows = {r["path"]: r["status"] for r in svc.reader().execute("SELECT path, status FROM photos")}
    assert rows == {f"creek/{day}/IMG_0001~2.JPG": "queued", f"creek/{day}/IMG_0002.JPG": "queued"}
    d = client.post(f"/api/v1/admin/uploads/{imp}/finish", headers=ADMIN).json()
    assert (d["files_done"], d["files_skipped"]) == (2, 1)


def test_connected_storage_that_refuses_writes_says_so(remote):
    svc, client, folder = remote
    os.chmod(folder, stat.S_IRUSR | stat.S_IXUSR)
    try:
        if os.access(folder, os.W_OK):
            pytest.skip("running as a user who can write anywhere")
        imp = begin(client, camera="newcam", files=2).json()["id"]
        r = put(client, imp, "IMG_0001.JPG", jpeg(TS))
        assert r.status_code == 409 and r.json()["read_only"] and "read-only" in r.json()["detail"]
        assert svc.hub.get(imp).state == "failed"
        assert svc.reader().execute("SELECT count(*) FROM photos").fetchone()[0] == 0
    finally:
        os.chmod(folder, 0o755)
    assert sorted(p.name for p in folder.iterdir()) == ["creek"]


def test_save_with_another_connection_must_reach_the_same_folder(remote, tmp_path):
    svc, client, folder = remote
    other = tmp_path / "elsewhere"
    other.mkdir()
    _conf(svc.settings, "[nas]\ntype = local\n\n[nas2]\ntype = local\n\n[gd]\ntype = drive\nscope = drive.readonly\n")
    info = client.get("/api/v1/admin/uploads", headers=ADMIN).json()
    assert {c["name"] for c in info["connections"]} == {"nas", "nas2"}               # never the read-only sign-in
    r = client.post("/api/v1/admin/uploads/connection", headers=ADMIN, json={"name": "gd"})
    assert r.status_code == 409 and "read-only" in r.json()["detail"]
    r = client.post("/api/v1/admin/uploads/connection", headers=ADMIN, json={"name": "nas2"})
    assert r.status_code == 200, r.text                      # local paths: the same folder, so the same listing
    t = r.json()["target"]
    assert t["connection"] == "nas2" and t["key"] == f"rclone:nas2:{folder}"
    assert not r.json()["accepted"]                           # a new storage key: the warning is asked again
    assert client.post("/api/v1/admin/uploads/connection", headers=ADMIN, json={"name": ""}).json()["target"][
        "connection"] == "nas"


def test_uploads_tables_never_come_in_with_a_merge():
    from chforecast import merge
    assert {"write_acks", "uploaded_files"} <= set(merge.DROPPED)


def test_migration_adds_the_failed_count(tmp_path):
    con = db.init(tmp_path / "x.db")
    drop_columns(con, "imports", "files_failed")
    con.execute("UPDATE meta SET value = '8' WHERE key = 'schema_version'")
    con.commit()
    con.close()
    con = db.init(tmp_path / "x.db")
    assert "files_failed" in {r[1] for r in con.execute("PRAGMA table_info(imports)")}
    assert {"write_acks", "uploaded_files"} <= {r[0] for r in con.execute("SELECT name FROM sqlite_master")}


def test_a_short_body_is_refused_and_nothing_is_kept(lib):
    # a connection that ends cleanly mid-photo: fewer bytes than its Content-Length. Nothing is stored, it doesn't
    # count as there for /have, and the same photo sent whole afterward is added
    svc, client, library = lib
    data = jpeg(TS)
    imp = begin(client, files=1, size=len(data)).json()["id"]
    url = f"/api/v1/admin/uploads/{imp}/files"
    for body in (data[: len(data) // 2], data[:-1], b""):
        r = client.put(url, headers={**ADMIN, "Content-Length": str(len(data))}, params={"name": "IMG_0001.JPG"},
                       content=body)
        assert r.status_code == 400, len(body)
        assert r.json()["incomplete"] is True and r.json()["result"] == "failed"
        assert "incomplete" in r.json()["detail"]
    r = client.put(url, headers={**ADMIN, "Content-Length": str(len(data))}, params={"name": "IMG_0001.JPG"},
                   content=data + b"extra")                       # more than announced: refused too
    assert r.status_code == 400
    assert files_under(library) == []
    assert not any((svc.settings.data_dir / "upload-tmp").iterdir())     # nothing left behind
    assert client.post(f"/api/v1/admin/uploads/{imp}/have", headers=ADMIN,
                       json={"files": [["IMG_0001.JPG", len(data)]]}).json()["have"] == []
    r = put(client, imp, "IMG_0001.JPG", data).json()
    assert r["result"] == "added"
    d = client.post(f"/api/v1/admin/uploads/{imp}/finish", headers=ADMIN).json()
    assert d["files_done"] == 1 and d["files_failed"] == 0


def test_a_photo_cut_short_on_the_phone_is_not_saved(lib):
    # the whole file arrives, but the file itself is cut short (no JPEG end marker): not saved, said plainly
    svc, client, library = lib
    data = jpeg(TS, color=(10, 200, 30))
    big = Image.open(io.BytesIO(data)).resize((1600, 1200))
    buf = io.BytesIO()
    Image.effect_noise((1600, 1200), 60).convert("RGB").save(buf, "JPEG", quality=95, exif=big.getexif())
    whole = buf.getvalue()
    assert len(whole) > 3 * uploads.JPEG_END_WINDOW and whole.endswith(b"\xff\xd9")
    imp = begin(client, files=2).json()["id"]
    r = put(client, imp, "IMG_0002.JPG", whole[: len(whole) * 2 // 3]).json()
    assert r["result"] == "failed" and "cut short" in r["message"] and r["saved_as"] is None
    assert files_under(library) == []
    # a few bytes of padding after the end marker, as some cameras write, are fine
    assert put(client, imp, "IMG_0003.JPG", whole + b"\x00" * 300).json()["result"] == "added"
    d = client.post(f"/api/v1/admin/uploads/{imp}/finish", headers=ADMIN).json()
    assert d["files_failed"] == 1 and d["files_done"] == 1


def test_jpeg_end_marker(tmp_path):
    f = tmp_path / "a.jpg"
    f.write_bytes(jpeg(TS))
    assert uploads.jpeg_ends(f)
    f.write_bytes(jpeg(TS)[:-2])
    assert not uploads.jpeg_ends(f)
    assert not uploads.jpeg_ends(tmp_path / "missing.jpg")


# --------------------------------------------------------------------------- without the animal models
def test_without_the_models_the_page_says_new_photos_wait(lib):
    """No detector yet: "being checked for animals now" would be wrong, the photos wait in line until it's there."""
    svc, client, library = lib
    assert client.get("/api/v1/admin/uploads", headers=ADMIN).json()["detector_installed"] is True
    svc.detector = None
    assert client.get("/api/v1/admin/uploads", headers=ADMIN).json()["detector_installed"] is False
    js = (Path(uploads.__file__).parent / "webapp" / "upload.js").read_text()
    i = js.index("const nextWords")
    code = js[i:js.index("\n\n", i)]
    if shutil.which("node"):
        import json
        import subprocess
        out = json.loads(subprocess.run(
            ["node", "-e", code + "\nconsole.log(JSON.stringify([{detector_installed: false}, {detector_installed: true}, {}].map(nextWords)))"],
            capture_output=True, text=True, check=True).stdout)
        assert "wait in line" in out[0] and "being checked" not in out[0]
        assert "being checked" in out[1] and out[2] == out[1]
    assert "nextWords(INFO)" in js
