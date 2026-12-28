"""The Gallery's list, pictures and zip (gallery.py, gallery_web.py). Every photo here is made up."""
import io
import os
import random
import threading
import zipfile
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from chforecast import access, db, gallery, gallery_web, photocache
from chforecast.api import create_app
from chforecast.sources import LocalSource, pool
from tests.conftest import api_routes

A = {"Authorization": "Bearer test-token"}
G = "/api/v1/gallery"
READS = [G, G + "/days", G + "/{pid}/thumb", G + "/{pid}/full", G + "/{pid}/original", G + "/{pid}/clean"]
ODD = "cam1/Buck \"8\" ünter\r\n;x.JPG"


def photo(w=640, h=360, orientation=None) -> bytes:
    """A made-up photo with everything a camera hides in one: GPS, maker, a serial number, a comment, a profile."""
    im = Image.new("RGB", (w, h), (90, 120, 60))
    im.paste((200, 30, 30), (0, 0, w // 8, h // 8))                    # which corner is the top left
    ex = Image.Exif()
    ex[271], ex[272], ex[306] = "SecretMaker", "SecretModel", "2026:11:02 06:41:00"
    ex.get_ifd(0x8769)[0xA431] = "SERIAL-12345"
    ex.get_ifd(0x8825).update({1: "N", 2: (33.0, 18.0, 0.0), 3: "W", 4: (108.0, 27.0, 0.0)})
    if orientation:
        ex[274] = orientation
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=ex, comment=b"secret comment", icc_profile=b"secretprofile" * 20)
    return buf.getvalue()


def add(con, path, ts, camera="cam1", status="done", size=1000, sid=1) -> int:
    con.execute("PRAGMA foreign_keys = OFF")
    with con:
        return con.execute("INSERT INTO photos (source_id, path, size, status, camera, ts, queued_at) VALUES "
                           "(?, ?, ?, ?, ?, ?, '2026-01-01T00:00:00')", (sid, path, size, status, camera, ts)).lastrowid


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def walk(client, limit=3, **q):
    out, cur = [], None
    for _ in range(1000):
        r = client.get(G, headers=A, params={**q, "limit": limit, **({"cursor": cur} if cur else {})})
        assert r.status_code == 200, r.text
        out += r.json()["photos"]
        cur = r.json()["next"]
        if cur is None:
            return out
    raise AssertionError("the list never ends")


# --------------------------------------------------------------------------- the list
def test_nothing_yet(client):
    assert client.get(G, headers=A).json() == {"photos": [], "next": None}
    assert client.get(G + "/days", headers=A).json() == {"days": [], "undated": 0, "total": 0}


def test_newest_first_with_the_undated_last_and_only_whole_photos(client, service):
    c = service.reader()
    a = add(c, "a.jpg", "2026-11-02T06:41:00")
    b = add(c, "b.jpg", "2026-11-02T06:41:00")                      # the same second: the newer id first
    n1 = add(c, "n1.jpg", None, camera=None)
    old = add(c, "old.jpg", "2000-01-01T00:00:00")                  # a clock never set
    fut = add(c, "fut.jpg", "2099-05-05T05:05:05")
    junk = [add(c, f"j{i}.jpg", t) for i, t in enumerate(("2026-02-30T01:00:00", "0202-11-02T01:00:00", "9999-01-01T00:00:00",
                                                          "", "soon", "2026-11-02", "2026-11-02T25:00:00"))]
    for i, st in enumerate(("duplicate", "error", "queued")):
        add(c, f"no{i}.jpg", "2026-11-02T06:41:00", status=st)
    undated = [*reversed(junk), n1]
    for limit in (1, 2, 3, 4, 5, 11, 200):
        got = walk(client, limit)
        assert [p["id"] for p in got] == [fut, b, a, old, *undated], limit
    assert got[1] == {"id": b, "ts": "2026-11-02T06:41:00", "camera": "cam1", "size": 1000, "w": None, "h": None}
    assert [p["ts"] for p in got[4:]] == [None] * 8 and got[-1]["camera"] is None
    assert client.get(G + "/days", headers=A).json() == {
        "days": [["2099-05-05", 1], ["2026-11-02", 2], ["2000-01-01", 1]], "undated": 8, "total": 12}
    assert [p["id"] for p in walk(client, until="0001-01-01")] == undated      # how the pages go straight to "No date"


def test_filter_by_camera_and_start_at_a_day(client, service):
    c, long = service.reader(), "A camera & its very long name / with everything"
    ids = {(d, cam): add(c, f"{cam}/{d}.jpg", f"2026-11-0{d}T23:59:59", camera=cam)
           for d in range(1, 6) for cam in ("cam1", "cam2", long)}
    none = add(c, "none.jpg", None, camera="cam2")
    assert [p["id"] for p in walk(client, 2, camera="cam2")] == [ids[d, "cam2"] for d in (5, 4, 3, 2, 1)] + [none]
    two = walk(client, 2, camera=["cam1", long])
    assert len(two) == 10 and {p["camera"] for p in two} == {"cam1", long}
    got = walk(client, 2, camera="cam2", until="2026-11-03")
    assert [p["id"] for p in got] == [ids[d, "cam2"] for d in (3, 2, 1)] + [none]
    assert walk(client, camera="nope") == []
    assert client.get(G + "/days", headers=A, params={"camera": "cam2"}).json() == {
        "days": [[f"2026-11-0{d}", 1] for d in (5, 4, 3, 2, 1)], "undated": 1, "total": 6}
    assert client.get(G + "/days", headers=A, params={"camera": "nope"}).json()["total"] == 0
    assert len(walk(client, until="9999-12-31")) == 16


def test_a_photo_added_while_scrolling_moves_nothing(client, service):
    c = service.reader()
    ids = [add(c, f"{i}.jpg", f"2026-11-02T06:00:{i:02d}") for i in range(10)]
    p1 = client.get(G, headers=A, params={"limit": 4}).json()
    add(c, "new.jpg", "2026-11-03T00:00:00")
    with c:
        c.execute("DELETE FROM photos WHERE photo_id = ?", (p1["photos"][-1]["id"],))      # the very photo it stopped at
    p2 = client.get(G, headers=A, params={"limit": 200, "cursor": p1["next"]}).json()
    assert [p["id"] for p in p1["photos"] + p2["photos"]] == ids[::-1] and p2["next"] is None


@pytest.mark.parametrize("q", [
    {"limit": 0}, {"limit": 201}, {"limit": "x"}, {"cursor": ""}, {"cursor": "!!"}, {"cursor": "a" * 5000}, {"cursor": "W10"},
    {"cursor": gallery.encode_cursor("2026-02-30T00:00:00", 1)}, {"cursor": gallery.encode_cursor("x' OR 1=1", 1)},
    {"cursor": gallery.encode_cursor(None, 0)}, {"cursor": gallery.encode_cursor(None, 2 ** 70)},
    {"cursor": gallery.encode_cursor(None, True)}, {"cursor": gallery.encode_cursor(None, 1.5)}, {"cursor": "W1tb"},
    {"until": ""}, {"until": "2026-02-30"}, {"until": "11/02/2026"}, {"until": "20261102"}, {"until": "2026-11-02T00:00"},
    {"until": "0000-01-01"}, {"until": "２０２６-11-02"}, {"camera": ["c"] * 501}])
def test_bad_questions_get_a_plain_422(client, q):
    r = client.get(G, headers=A, params=q)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str), r.text


def test_the_list_reads_its_index_and_stays_quick_with_50000_photos(tmp_path):
    con, rnd = db.init(tmp_path / "forecast.db"), random.Random(1)
    con.execute("PRAGMA foreign_keys = OFF")
    t0 = datetime(2025, 7, 1)
    with con:
        con.executemany("INSERT INTO photos (path, size, status, camera, ts, queued_at) VALUES (?, 1, ?, ?, ?, '')", [
            (f"{i}.jpg", "done" if i % 25 else "duplicate", f"cam{i % 12}",
             None if i % 500 == 1 else (t0 + timedelta(seconds=rnd.randrange(500 * 86400))).isoformat()) for i in range(50000)])
    steps = [0]
    con.set_progress_handler(lambda: steps.__setitem__(0, steps[0] + 1), 100)
    seen, cur = set(), None
    for n in range(1000):
        steps[0] = 0
        p = gallery.page(con, 200, gallery.decode_cursor(cur) if cur else None)
        if p["photos"][-1]["ts"]:
            assert steps[0] < 200, n                  # the last page costs what the first does
        seen |= {x["id"] for x in p["photos"]}
        if (cur := p["next"]) is None:
            break
    con.set_progress_handler(None, 0)
    assert len(seen) == 48000 == gallery.days(con)["total"]


def test_an_older_database_gets_the_index(tmp_path):
    con = db.init(tmp_path / "forecast.db")
    con.execute("DROP INDEX photos_gallery")
    con.close()
    assert gallery.page(db.init(tmp_path / "forecast.db"), 10) == {"photos": [], "next": None}


# --------------------------------------------------------------------------- the pictures
@pytest.fixture
def one(client, service, source):
    source.files[ODD] = photo(4000, 2250)
    return add(service.reader(), ODD, "2026-11-02T06:41:00")


def opened(r):
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg", r.text[:200]
    return Image.open(io.BytesIO(r.content))


def test_every_picture_is_the_whole_photo(client, one):
    for what, size in (("thumb", (360, 202)), ("full", (1600, 900)), ("clean", (4000, 2250)), ("original", (4000, 2250))):
        im = opened(client.get(f"{G}/{one}/{what}", headers=A))
        assert abs(im.width - size[0]) <= 1 and abs(im.height - size[1]) <= 1, (what, im.size)
        px = im.convert("RGB").getpixel((im.width // 30, im.height // 30))
        assert px[0] > 150 and px[1] < 80, what                    # the corner is there: nothing cropped


def test_only_the_original_keeps_the_hidden_details(client, source, one):
    raw = source.files[ODD]
    assert client.get(f"{G}/{one}/original", headers=A).content == raw
    assert b"SERIAL-12345" in raw and b"secret comment" in raw
    for what in ("thumb", "full", "clean"):
        r = client.get(f"{G}/{one}/{what}", headers=A)
        im = opened(r)
        assert not im.getexif() and not {"comment", "icc_profile", "exif"} & set(im.info)
        for word in (b"Secret", b"SERIAL", b"secret", b"Exif", b"2026"):
            assert word not in r.content, (what, word)


def test_a_sideways_photo_is_turned_upright(client, service, source):
    source.files["s.jpg"] = photo(640, 360, orientation=6)
    pid = add(service.reader(), "s.jpg", None)
    assert opened(client.get(f"{G}/{pid}/clean", headers=A)).size == (360, 640)
    assert opened(client.get(f"{G}/{pid}/thumb", headers=A)).size[0] < 210


@pytest.mark.parametrize("path, name", [
    ("cam/IMG_0001.JPG", "IMG_0001.JPG"), ("a/../../etc/passwd", "photo.jpg"), ("a/x\r\nSet-Cookie: a=b.jpg", "x__Set-Cookie_ a_b.jpg"),
    ('a/"; filename="evil.exe.jpg', "__ filename__evil.exe.jpg"), ("a/.jpg", "photo.jpg"), ("a/...jpg", "photo.jpg"),
    ("a\\b\\c.jpg", "a_b_c.jpg"), ("a/" + "x" * 300 + ".jpg", "x" * 116 + ".jpg"), ("ünter.jpg", "ünter.jpg"), ("a/run.exe", "photo.jpg")])
def test_the_saved_file_has_a_safe_name(path, name):
    assert gallery.safe_name(path) == name


def test_save_is_a_download_from_memory_and_from_disk(client, service, one, tmp_path):
    r = client.get(f"{G}/{one}/original", headers=A)
    assert r.headers["content-disposition"] == "attachment; filename*=utf-8''Buck%20_8_%20%C3%BCnter___x.JPG"
    assert r.headers["cache-control"] == "no-store"
    d = tmp_path / "disk"
    (d / "cam").mkdir(parents=True)
    (d / "cam" / "IMG_1.JPG").write_bytes(photo())
    service.source_for = lambda sid: LocalSource(str(d))
    pid = add(service.reader(), "cam/IMG_1.JPG", None)
    r = client.get(f"{G}/{pid}/original", headers=A)
    assert r.content == (d / "cam" / "IMG_1.JPG").read_bytes()
    assert r.headers["content-disposition"] == 'attachment; filename="IMG_1.JPG"' and r.headers["cache-control"] == "no-store"


def test_a_path_never_leads_out_of_the_photo_folder(client, service, tmp_path):
    d = tmp_path / "disk"
    d.mkdir()
    (tmp_path / "secret.jpg").write_bytes(photo())
    os.symlink(tmp_path / "secret.jpg", d / "link.jpg")
    service.source_for = lambda sid: LocalSource(str(d))
    for path in ("../secret.jpg", str(tmp_path / "secret.jpg"), "link.jpg", "a/../../secret.jpg"):
        pid = add(service.reader(), path, None)
        for what in ("thumb", "full", "clean", "original"):
            r = client.get(f"{G}/{pid}/{what}", headers=A)
            assert r.status_code == 503 and str(tmp_path) not in r.text, (path, what)
        r = client.post(G + "/zip", headers=A, json={"ids": [pid]})
        assert zipfile.ZipFile(io.BytesIO(r.content)).namelist() == ["Photos not included.txt"]


def test_photos_that_cant_be_shown_say_why(client, service, source):
    c = service.reader()
    source.files["junk.jpg"] = b"\xff\xd8 not a photo"
    source.files["empty.jpg"] = b""
    gone, junk, empty = add(c, "gone.jpg", None), add(c, "junk.jpg", None), add(c, "empty.jpg", None)
    dup = add(c, "dup.jpg", None, status="duplicate")
    for what in ("thumb", "full", "clean"):
        r = client.get(f"{G}/{gone}/{what}", headers=A)
        assert r.status_code == 404 and "isn't in the photo folder" in r.json()["detail"]
        assert r.headers["cache-control"] == "no-store"
        for pid in (junk, empty):
            r = client.get(f"{G}/{pid}/{what}", headers=A)
            assert r.status_code == 415 and "damaged" in r.json()["detail"]
        for pid in (dup, 999999, 0, -1, 2 ** 63 - 1, 2 ** 80):
            assert client.get(f"{G}/{pid}/{what}", headers=A).status_code == 404, pid
        assert client.get(f"{G}/abc/{what}", headers=A).status_code == 422
    assert client.get(f"{G}/{gone}/original", headers=A).status_code == 404
    assert client.get(f"{G}/{junk}/original", headers=A).content == source.files["junk.jpg"]    # still theirs to save


def test_a_photo_cut_short_shows_what_is_there(client, service, source):
    raw = photo(2000, 1200)
    source.files["cut.jpg"] = raw[:len(raw) * 2 // 3]
    pid = add(service.reader(), "cut.jpg", None)
    assert opened(client.get(f"{G}/{pid}/thumb", headers=A)).width == 360


def test_a_storage_thats_offline_then_back(client, source, one):
    was = source.read

    def down(path):
        raise RuntimeError("couldn't read a photo: host nas.example.com is down")
    source.read = down
    for what in ("thumb", "full", "clean", "original"):
        r = client.get(f"{G}/{one}/{what}", headers=A)
        assert r.status_code == 503 and "can't be reached" in r.json()["detail"] and "nas" not in r.text
    source.read = was
    assert client.get(f"{G}/{one}/thumb", headers=A).status_code == 200


def test_too_many_pixels_never_fill_the_memory(monkeypatch):
    monkeypatch.setattr(gallery, "PIXELS_MAX", 200_000)
    assert Image.open(io.BytesIO(gallery.picture(photo(640, 360), None))).size == (320, 180)     # opened at half size
    buf = io.BytesIO()
    Image.new("RGB", (640, 360)).save(buf, "PNG")
    with pytest.raises(gallery.CantOpen):
        gallery.picture(buf.getvalue(), None)
    monkeypatch.setattr(gallery, "FILE_MAX", 100)
    with pytest.raises(gallery.CantOpen):
        gallery.picture(photo(), 360)


# --------------------------------------------------------------------------- the small pictures kept
def test_a_small_picture_is_made_once_and_stays_when_the_storage_is_off(client, service, source, one):
    reads, was = [], source.read
    source.read = lambda p: reads.append(p) or was(p)
    a = client.get(f"{G}/{one}/thumb", headers=A)
    source.files.clear()
    b = client.get(f"{G}/{one}/thumb", headers=A)
    assert a.content == b.content and len(reads) == 1
    assert a.headers["cache-control"].startswith("private") and "Cookie" in a.headers["vary"]
    d = photocache.cache_dir(service.settings.data_dir) / "gallery"
    assert len(list(d.iterdir())) == 1
    photocache.clear(service.settings.data_dir)                     # a restore or merge empties it with the others
    assert not d.exists() and client.get(f"{G}/{one}/thumb", headers=A).status_code == 404


def test_the_cache_never_grows_past_its_cap_and_drops_the_least_seen(tmp_path):
    c = gallery.Cache(tmp_path, most=10_000)
    for i in range(9):
        c.put(f"p{i}", b"x" * 1000)
        os.utime(c.dir / f"p{i}.jpg", (1000 + i, 1000 + i))
    assert c.get("p0") is not None                                  # looked at again: now the last of these to go
    for i in range(9, 12):
        c.put(f"p{i}", b"x" * 1000)
        assert sum(f.stat().st_size for f in c.dir.iterdir()) <= 10_000
    assert c.get("p0") and not c.get("p1") and c.get("p11")
    c2 = gallery.Cache(tmp_path, most=3_000)                         # after a restart it's counted again
    c2.put("last", b"x" * 1000)
    assert c2.get("last") and sum(f.stat().st_size for f in c.dir.iterdir()) <= 3_000


def test_a_nearly_full_disk_keeps_nothing(tmp_path, monkeypatch):
    c = gallery.Cache(tmp_path)
    monkeypatch.setattr(gallery.Cache, "FREE_MIN", 1 << 62)
    assert not c.room() and c.put("p", b"x") is False
    assert c.get("p") is None and not list(c.dir.iterdir())


def test_small_pictures_wait_beside_the_detector_not_ahead_of_it(client, source, one):
    seen, was = [], source.read
    source.read = lambda p: seen.append((pool.priority.get(), threading.current_thread().name)) or was(p)
    client.get(f"{G}/{one}/thumb", headers=A)
    client.get(f"{G}/{one}/full", headers=A)
    assert seen[0][0] == pool.DETECT and seen[0][1].startswith("gallery-small")
    assert seen[1][0] == pool.INTERACTIVE and seen[1][1].startswith("gallery-open")
    assert gallery_web.THUMB_THREADS <= 2


def test_small_pictures_are_there_before_anyone_looks(service, source):
    """New photos get theirs while they're processed, from the bytes just read; older ones in the background, newest first."""
    d = photocache.cache_dir(service.settings.data_dir) / "gallery"
    for i in range(3):
        source.add(f"cam1/{i}.jpg", datetime(2026, 11, 2, 6, i))
    reads, was = [], source.read
    source.read = lambda p: reads.append(p) or was(p)
    service.poll_once()
    service.work_once()
    assert sorted(reads) == [f"cam1/{i}.jpg" for i in range(3)] and len(list(d.iterdir())) == 3
    reads.clear()
    client = TestClient(create_app(service))
    for p in client.get(G, headers=A).json()["photos"]:
        assert client.get(f"{G}/{p['id']}/thumb", headers=A).status_code == 200
    assert reads == []
    photocache.clear(service.settings.data_dir)                     # a server from before the Gallery has none
    con = service.reader()
    todo = service.warmer.todo(con)
    assert [t[0] for t in todo if t[3] == "whole"] == [p["id"] for p in client.get(G, headers=A).json()["photos"]]
    assert [t[0] for t in gallery.ahead(con, service.spec_for, service.gallery_cache, most=1)] == [todo[-3][0]]
    service.warmer._sleep = lambda s: None
    service.warmer._why_wait = lambda con: None
    assert service.warmer.run_once() == 6 and len(list(d.iterdir())) == 3 and service.warmer.run_once() == 0


def test_with_no_room_no_photo_is_read_and_it_goes_on_when_there_is(service, source, monkeypatch):
    """Under Cache.FREE_MIN nothing is kept, so a photo read for it would be read again on every run (5,000, off a NAS)."""
    for i in range(4):
        source.add(f"cam1/{i}.jpg", datetime(2026, 11, 2, 6, i))
    service.poll_once()
    service.work_once()
    w, cache = service.warmer, service.gallery_cache
    w._sleep, w._why_wait = (lambda s: None), (lambda con: None)
    photocache.clear(service.settings.data_dir)
    w.run_once()                                                    # the sightings' own thumbnails, and these
    for f in cache.dir.iterdir():
        f.unlink()
    reads, was, free = [], source.read, [0]
    source.read = lambda p: reads.append(p) or was(p)
    monkeypatch.setattr(gallery.Cache, "room", lambda self: free[0] > 0)
    for _ in range(3):
        assert w.run_once() == 0
    assert reads == [] and w.no_room
    w._want.clear()
    service.poll_once()
    assert not w._want.is_set()                                     # still none
    free[0], put = 1, cache.put
    monkeypatch.setattr(cache, "put", lambda n, d: (put(n, d), free.__setitem__(0, 0 if len(reads) == 2 else 1))[0])
    service.poll_once()
    assert w._want.is_set() and not w.no_room
    assert w.run_once() == 2 and len(reads) == 2 and w.no_room      # it ran out midway: stopped there
    assert "no room" in w.last_run["stopped"] and w.job is None
    free[0] = 1
    monkeypatch.setattr(cache, "put", put)
    service.poll_once()
    assert w._want.is_set() and w.run_once() == 2 and len(reads) == 4 and w.run_once() == 0


def test_a_picture_that_cant_be_kept_stops_the_run_and_isnt_counted(service, source, monkeypatch):
    for i in range(3):
        source.add(f"cam1/{i}.jpg", datetime(2026, 11, 2, 6, i))
    service.poll_once()
    service.work_once()
    w, cache = service.warmer, service.gallery_cache
    w._sleep, w._why_wait = (lambda s: None), (lambda con: None)
    w.run_once()
    for f in cache.dir.iterdir():
        f.unlink()
    reads, was = [], source.read
    source.read = lambda p: reads.append(p) or was(p)
    monkeypatch.setattr(cache, "put", lambda n, d: False)
    assert w.run_once() == 0 and len(reads) == 1


def test_the_switch_for_background_thumbnails_covers_these_too(service, source):
    service.settings.thumb_warmup = False
    source.add("cam1/1.jpg", datetime(2026, 11, 2, 6, 0))
    service.poll_once()
    service.work_once()
    assert service.warmer.run_once() == 0 and service.gallery_cache.names() == set()


def test_a_small_picture_that_fails_never_fails_the_photo(service, source, monkeypatch):
    def broken(*a):
        raise MemoryError()
    monkeypatch.setattr(gallery, "picture", broken)
    source.add("cam1/1.jpg", datetime(2026, 11, 2, 6, 0))
    service.poll_once()
    service.work_once()
    assert service.reader().execute("SELECT status, attempts FROM photos").fetchone()["status"] == "done"


# --------------------------------------------------------------------------- several as one zip
def test_a_zip_holds_the_originals_under_their_own_names_once_each(client, service, source):
    c, ids = service.reader(), []
    for path, ts in (("cam1/IMG_0001.JPG", "2026-11-02T06:41:00"), ("cam2/IMG_0001.JPG", None), ("cam3/img_0001.jpg", "1970-01-02T00:00:00"),
                     ("../../evil.jpg", "2026-11-02T06:41:00")):
        source.files[path] = photo(320 + len(ids) * 10, 180)
        ids.append(add(c, path, ts))
    before = [tuple(r) for r in c.execute("SELECT * FROM photos")]
    r = client.post(G + "/zip", headers=A, json={"ids": [*ids, ids[0]]})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert r.headers["content-disposition"] == 'attachment; filename="trail-photos.zip"' and r.headers["cache-control"] == "no-store"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.testzip() is None
    assert z.namelist() == ["IMG_0001.JPG", "IMG_0001 (2).JPG", "img_0001 (3).jpg", "evil.jpg"]
    assert [z.read(n) for n in z.namelist()] == list(source.files.values())
    assert z.infolist()[0].date_time == (2026, 11, 2, 6, 41, 0) and z.infolist()[2].date_time[0] == 1980
    assert [tuple(r) for r in c.execute("SELECT * FROM photos")] == before


def test_a_zip_says_which_photos_it_couldnt_get(client, service, source, one):
    c = service.reader()
    gone, dup = add(c, "cam/gone.jpg", None), add(c, "cam/dup.jpg", None, status="duplicate")
    z = zipfile.ZipFile(io.BytesIO(client.post(G + "/zip", headers=A, json={"ids": [gone, one, dup, 999]}).content))
    assert len(z.namelist()) == 2 and z.namelist()[-1] == "Photos not included.txt"
    text = z.read("Photos not included.txt").decode()
    assert text.startswith("3 photos couldn't") and "gone.jpg: " in text and f"Photo {dup}: " in text and "Photo 999: " in text
    assert client.post(G + "/zip", headers=A, json={"ids": [dup, 999]}).status_code == 404


@pytest.mark.parametrize("kw", [
    {"json": {"ids": []}}, {"json": {"ids": list(range(1, 52))}}, {"json": {"ids": "1"}}, {"json": {"ids": ["1"]}}, {"json": {"ids": [True]}},
    {"json": {"ids": [0]}}, {"json": {"ids": [-1]}}, {"json": {"ids": [2 ** 63]}}, {"json": {"ids": [1.5]}}, {"json": {"ids": None}},
    {"json": [1]}, {"json": None}, {"content": b""}, {"content": b"\xff\xfe"}, {"content": b"[" * 3000}, {"content": b"x" * 100000},
    {"data": {"ids": "1"}}])
def test_a_bad_list_for_a_zip_is_a_plain_422(client, one, kw):
    r = client.post(G + "/zip", headers=A, **kw)
    assert r.status_code == 422 and r.json()["detail"] == "Pick 1 to 50 photos for one zip file."


def test_a_zip_is_sent_photo_by_photo_and_keeps_none(service):
    z, raw = gallery.Zip(), photo(2000, 1200)
    for i in range(50):
        assert raw in z.add("cam/IMG.JPG", None, raw) and not z._out.parts
    assert len(z.end()) < 20_000                                    # only the list of names is left for the end


def test_a_zips_address_works_once_and_not_for_long(client, one, monkeypatch):
    def link():
        r = client.post(G + "/zip/link", headers=A, json={"ids": [one]})
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        return r.json()["url"]
    url = link()
    assert url.startswith(G + "/zip/") and len(url) > 45 and url != link()
    assert client.get(url).status_code == 401                       # the address alone opens nothing, and isn't used up by it
    r = client.get(url, headers=A)
    assert len(zipfile.ZipFile(io.BytesIO(r.content)).namelist()) == 1 and r.headers["content-disposition"].startswith("attachment")
    assert client.get(url, headers=A).status_code == 404            # once
    url = link()
    monkeypatch.setattr(gallery_web, "LINK_SECONDS", -1)
    late = link()
    assert client.get(late, headers=A).status_code == 404
    monkeypatch.setattr(gallery_web, "LINK_SECONDS", 120)
    for _ in range(gallery_web.LINKS_MAX):
        link()
    assert client.get(url, headers=A).status_code == 404            # only so many wait at once: the oldest goes
    assert client.post(G + "/zip/link", headers=A, json={"ids": list(range(1, 52))}).status_code == 422
    assert client.get(G + "/zip/nope", headers=A).status_code == 404


def test_a_download_says_how_long_it_is_and_never_redirects(client, one):
    for what in ("original", "clean"):
        r = client.get(f"{G}/{one}/{what}", headers=A, follow_redirects=False)
        assert r.status_code == 200 and int(r.headers["content-length"]) == len(r.content)


# --------------------------------------------------------------------------- who may see it
@pytest.mark.parametrize("scopes", [["forecast"], ["activity"], ["forecast", "activity", "photos"]])
def test_no_share_key_reaches_any_of_it(client, one, scopes):
    body = {"label": "Buddy", "scopes": scopes}
    if "photos" in scopes:
        body["photos_ack"] = {"accept": True, "version": access.PHOTOS_DISCLAIMER_VERSION}
    tok = client.post("/api/v1/share-keys", headers=A, json=body).json()["token"]
    link = client.post(G + "/zip/link", headers=A, json={"ids": [one]}).json()["url"].rsplit("/", 1)[1]
    for h, want in (({}, 401), ({"Authorization": "Bearer wrong"}, 401), ({"Authorization": "Bearer " + tok}, 403),
                    ({"X-API-Token": tok}, 403)):
        answers = [client.get(p.replace("{pid}", str(one)), headers=h) for p in READS]
        answers += [client.post(G + "/zip", headers=h, json={"ids": [one]}), client.post(G + "/zip", headers=h, content=b"junk"),
                    client.post(G + "/zip/link", headers=h, json={"ids": [one]}), client.get(G + "/zip/" + link, headers=h)]
        for r in answers:
            assert r.status_code == want and set(r.json()) == {"detail"}, (r.request.url, h)


def test_another_site_cant_start_a_zip_with_the_owners_sign_in(client, one):
    client.cookies.set("chf_token", "test-token")
    for h, want in (({"Sec-Fetch-Site": "cross-site"}, 403), ({"Sec-Fetch-Site": "same-site"}, 403), ({"Sec-Fetch-Site": "same-origin"}, 200),
                    ({"Origin": "http://testserver"}, 200)):          # the last: the page on a plain http address
        assert client.post(G + "/zip", headers=h, json={"ids": [one]}).status_code == want, h


def test_a_caller_limited_to_some_cameras_gets_only_their_photos(service, source):
    """The routes' one check (gallery_web.who) with a caller who may see cam2 only: every route keeps to it, and a caller
    with no camera left sees nothing, never everything."""
    from fastapi import FastAPI
    c, ids = service.reader(), {}
    for cam in ("cam1", "cam2"):
        with c:
            c.execute("INSERT INTO cameras (camera, name, created_at) VALUES (?, ?, '')", (cam, cam))
        source.files[f"{cam}/a.jpg"] = photo(320, 180)
        ids[cam] = add(c, f"{cam}/a.jpg", "2026-11-02T06:41:00", camera=cam)
    nocam = add(c, "x.jpg", None, camera=None)
    for cameras, seen in ((("cam2",), [ids["cam2"]]), ((), [])):
        app = FastAPI()
        app.include_router(gallery_web.router(service, lambda: access.Principal(
            "share", 1, scopes=frozenset(["gallery", "save"]), cameras=cameras, tier=access.PRIVILEGED)))
        lim = TestClient(app)
        assert [p["id"] for p in lim.get(G).json()["photos"]] == seen
        assert lim.get(G, params={"camera": "cam1"}).json()["photos"] == []
        assert lim.get(G + "/days").json()["total"] == len(seen)
        for pid in (*ids.values(), nocam):
            for what in ("thumb", "full", "clean", "original"):
                assert lim.get(f"{G}/{pid}/{what}").status_code == (200 if pid in seen else 403)
        r = lim.post(G + "/zip", json={"ids": list(ids.values())})
        if seen:
            z = zipfile.ZipFile(io.BytesIO(r.content))
            assert z.namelist() == ["trail-photo 2026-11-02 06.41.jpg", "Photos not included.txt"]
        else:
            assert r.status_code == 404


def test_only_these_routes_and_a_share_key_never_gets_a_zips_address(service):
    have = {(m, p) for m, p in api_routes(create_app(service)) if p.startswith(G)}
    assert have == {("GET", p) for p in READS} | {("POST", G + "/zip"), ("POST", G + "/zip/link"), ("GET", G + "/zip/{key}"),
                                                   ("GET", G + "/animals"), ("GET", G + "/{pid}/animals")}
    assert not have & access.PUBLIC_ROUTES
    assert have - set(access.SHARE_ROUTES) == {("POST", G + "/zip/link"), ("GET", G + "/zip/{key}"), ("GET", G + "/{pid}/animals")}
