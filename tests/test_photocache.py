"""The thumbnail cache never shows the wrong photo; a photo that can't be read shows a placeholder and one banner."""
import io
import logging
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from chforecast import backup, db, photocache
from chforecast.api import create_app
from chforecast.service import PausedSource
from chforecast.sources import LocalSource

H = {"X-API-Token": "test-token"}
T0 = datetime(2026, 11, 1, 6)

class CountingSource:
    """FakeSource-like, counting reads, and failing on demand."""
    def __init__(self, inner):
        self.inner, self.reads, self.fail = inner, 0, None

    def describe(self):
        return "fake"

    def list(self):
        return self.inner.list()

    def read(self, path):
        self.reads += 1
        if self.fail:
            raise self.fail
        return self.inner.read(path)

@pytest.fixture
def setup(service, source):
    source.add("feeder/a.jpg", T0, color=(200, 30, 30))
    source.add("feeder/b.jpg", T0 + timedelta(hours=1), color=(30, 30, 200))
    service.poll_once()
    service.work_once()
    service.source = CountingSource(source)
    con = service.reader()
    pids = dict(con.execute("SELECT path, photo_id FROM photos").fetchall())
    return TestClient(create_app(service)), service, pids

def color(data: bytes):
    im = Image.open(io.BytesIO(data)).convert("RGB")
    return im.getpixel((im.width // 2, im.height // 2))

def is_placeholder(r):
    return r.status_code == 200 and r.headers.get(photocache.HEADER) == "unavailable" \
        and r.headers["cache-control"] == "no-store" and r.headers["content-type"] == "image/jpeg"

def cached(service):
    d = photocache.cache_dir(service.settings.data_dir)
    return sorted(p.name for p in d.iterdir() if p.is_file() and p.name != photocache.STAMP)   # the Gallery's own are in a folder beside them if d.is_dir() else []

# --------------------------------------------------------------------------- the cache
def test_cache_hits_for_the_same_photo(setup):
    client, service, pids = setup
    a = pids["feeder/a.jpg"]
    one = client.get(f"/web/api/photos/{a}/thumb", headers=H)
    two = client.get(f"/web/api/photos/{a}/thumb", headers=H)
    assert one.status_code == two.status_code == 200 and one.content == two.content
    assert service.source.reads == 1 and len(cached(service)) == 1
    assert photocache.HEADER not in one.headers
    assert color(one.content)[0] > 150                  # the red photo

def test_a_reused_photo_id_gets_a_fresh_thumbnail(setup):
    client, service, pids = setup
    a, b = pids["feeder/a.jpg"], pids["feeder/b.jpg"]
    assert color(client.get(f"/web/api/photos/{a}/thumb", headers=H).content)[0] > 150
    # a restored or swapped database: the same id is now another photo
    w = db.connect(service.settings.db_path)
    with w:                     # swap the two photos' files: each id now names the other photo
        sz = {p: len(b) for p, b in service.source.inner.files.items()}
        w.execute("UPDATE photos SET path = 'x' WHERE photo_id = ?", (b,))
        w.execute("UPDATE photos SET path = 'feeder/b.jpg', size = ? WHERE photo_id = ?", (sz["feeder/b.jpg"], a))
        w.execute("UPDATE photos SET path = 'feeder/a.jpg', size = ? WHERE photo_id = ?", (sz["feeder/a.jpg"], b))
    w.close()
    t = client.get(f"/web/api/photos/{a}/thumb", headers=H)
    assert t.status_code == 200 and color(t.content)[2] > 150        # the blue photo, not the cached red one
    assert service.source.reads == 2

def test_a_changed_source_setting_misses_the_cache(setup):
    client, service, pids = setup
    a = pids["feeder/a.jpg"]
    client.get(f"/web/api/photos/{a}/thumb", headers=H)
    service.settings.source = "rclone:other:photos"
    client.get(f"/web/api/photos/{a}/thumb", headers=H)
    assert service.source.reads == 2

def test_old_id_named_thumbnails_are_removed_at_start(service):
    d = photocache.cache_dir(service.settings.data_dir)
    d.mkdir()
    (d / photocache.STAMP).write_text(photocache.VERSION)
    (d / "1.jpg").write_bytes(b"old")
    (d / "2.tmp").write_bytes(b"old")
    keep = d / (photocache.key("local:/x", "a.jpg", 1) + ".jpg")
    keep.write_bytes(b"new")
    TestClient(create_app(service))
    assert cached(service) == [keep.name]

@pytest.mark.parametrize("stamp", [None, "v2", "v3"])
def test_thumbnails_from_another_version_are_removed_at_start(service, stamp):
    # thumbnails made before v3 can have black bands (crops past the photo’s edge), before v4 the file’s comment: none stays
    d = photocache.cache_dir(service.settings.data_dir)
    d.mkdir()
    if stamp:
        (d / photocache.STAMP).write_text(stamp)
    (d / (photocache.key("local:/x", "a.jpg", 1) + ".jpg")).write_bytes(b"old")
    TestClient(create_app(service))
    assert cached(service) == [] and (d / photocache.STAMP).read_text().strip() == photocache.VERSION

def test_the_cache_version_is_in_the_key():
    assert photocache.VERSION != "v2"
    assert photocache.key("s", "p", 1, (0.1, 0.1, 0.2, 0.2), 360) != photocache.key("s", "p", 1, (0.1, 0.1, 0.2, 0.2), 0)

def test_a_thumbnail_asked_for_twice_at_once_reads_the_source_once(setup):
    import threading
    import time
    client, service, pids = setup
    a = pids["feeder/a.jpg"]
    inner_read = service.source.inner.read

    def slow(path):
        time.sleep(0.3)
        return inner_read(path)
    service.source.inner.read = slow
    out = []
    ts = [threading.Thread(target=lambda: out.append(client.get(f"/web/api/photos/{a}/thumb", headers=H)))
          for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert [r.status_code for r in out] == [200] * 3 and len({r.content for r in out}) == 1
    assert service.source.reads == 1 and len(cached(service)) == 1

def test_restore_empties_the_cache(settings):
    con = db.init(settings.db_path)
    con.close()
    out, _ = backup.create(settings, str(settings.data_dir / "b.tar.gz"))
    d = photocache.cache_dir(settings.data_dir)
    d.mkdir()
    (d / (photocache.key("s", "p", 1) + ".jpg")).write_bytes(b"x")
    backup.restore(settings, str(out), force=True)
    assert not d.exists()

def test_merge_empties_the_cache(tmp_path, monkeypatch):
    from chforecast import merge
    from . import test_merge as tm
    monkeypatch.setattr(backup, "SCRYPT_LOG_N", 12)
    _, f = tm.processed_backup(tmp_path, tm.photos_of())
    me = tm.server(tmp_path, "me", tm.photos_of())
    me.poll_once()
    d = photocache.cache_dir(me.settings.data_dir)
    d.mkdir()
    (d / "x.jpg").write_bytes(b"x")
    merge.apply(me.settings, tm.stage(me.settings, f))
    assert not d.exists()

# --------------------------------------------------------------------------- photos that can't be shown
def test_no_source_shows_the_placeholder_and_the_banner(setup, tmp_path):
    client, service, pids = setup
    a = pids["feeder/a.jpg"]
    service.source = LocalSource(str(tmp_path / "not-there"))        # the setting was lost: the default folder
    for url in (f"/web/api/photos/{a}/thumb", f"/web/api/photos/{a}"):
        r = client.get(url, headers=H)
        assert is_placeholder(r), url
        Image.open(io.BytesIO(r.content)).verify()
    assert cached(service) == []                                     # placeholders are never cached
    st = client.get("/api/v1/status", headers=H).json()
    assert st["photos_unavailable"]["message"] == photocache.BANNER
    assert str(tmp_path) not in st["photos_unavailable"]["detail"]

def test_a_paused_source_shows_the_placeholder_and_the_banner(setup):
    client, service, pids = setup
    service.source = PausedSource(service.source, "Paused: this connection isn't supported any more.")
    assert is_placeholder(client.get(f"/web/api/photos/{pids['feeder/a.jpg']}/thumb", headers=H))
    st = client.get("/api/v1/status", headers=H).json()
    assert st["photos_unavailable"]["detail"] == "this connection isn't supported any more."

def test_a_source_error_shows_the_placeholder_logs_once_and_clears(setup, caplog):
    client, service, pids = setup
    service.source.fail = RuntimeError("couldn't read a photo: the server didn't answer")
    with caplog.at_level(logging.WARNING, logger="chforecast.photocache"):
        for pid in pids.values():
            for _ in range(3):
                assert is_placeholder(client.get(f"/web/api/photos/{pid}/thumb", headers=H))
    notices = [r for r in caplog.records if r.name == "chforecast.photocache"]
    assert len(notices) == 1 and "didn't answer" in notices[0].getMessage()
    assert cached(service) == []
    st = client.get("/api/v1/status", headers=H).json()
    assert st["photos_unavailable"] == {"message": photocache.BANNER,
                                        "detail": "couldn't read a photo: the server didn't answer"}
    service.source.fail = None                                         # back again
    assert not is_placeholder(client.get(f"/web/api/photos/{pids['feeder/a.jpg']}/thumb", headers=H))
    assert client.get("/api/v1/status", headers=H).json()["photos_unavailable"] is None

def test_other_errors_are_named_by_type_only(setup):
    client, service, pids = setup
    service.source.fail = OSError("connect to 192.0.2.7 port 22: secret-ish detail")
    assert is_placeholder(client.get(f"/web/api/photos/{pids['feeder/a.jpg']}", headers=H))
    detail = client.get("/api/v1/status", headers=H).json()["photos_unavailable"]["detail"]
    assert "192.0.2.7" not in detail and "OSError" in detail

def test_a_missing_file_shows_the_placeholder_without_the_banner(setup):
    client, service, pids = setup
    del service.source.inner.files["feeder/a.jpg"]
    assert is_placeholder(client.get(f"/web/api/photos/{pids['feeder/a.jpg']}/thumb", headers=H))
    assert service.photo_trouble.kind == photocache.MISSING
    assert client.get("/api/v1/status", headers=H).json()["photos_unavailable"] is None
    assert not is_placeholder(client.get(f"/web/api/photos/{pids['feeder/b.jpg']}/thumb", headers=H))

def test_an_unreadable_file_shows_the_placeholder(setup):
    client, service, pids = setup
    service.source.inner.files["feeder/a.jpg"] = b"not a jpeg"
    assert is_placeholder(client.get(f"/web/api/photos/{pids['feeder/a.jpg']}", headers=H))
    assert client.get("/api/v1/status", headers=H).json()["photos_unavailable"] is None

def test_unknown_photo_is_still_404(setup):
    client, _, _ = setup
    assert client.get("/web/api/photos/99999/thumb", headers=H).status_code == 404
    assert client.get("/web/api/photos/99999", headers=H).status_code == 404

def test_photos_need_the_admin_token(setup):
    client, _, pids = setup
    assert client.get(f"/web/api/photos/{pids['feeder/a.jpg']}/thumb").status_code == 401

# --------------------------------------------------------------------------- the banner's logic
def test_banner_logic(tmp_path):
    t = photocache.PhotoTrouble()
    ok = type("S", (), {})()
    assert photocache.unavailable(ok, None, t) is None
    assert photocache.unavailable(ok, {"message": "Removed service."}, t)["detail"] == "Removed service."
    assert photocache.unavailable(LocalSource(str(tmp_path / "gone")), None, t)["message"] == photocache.BANNER
    assert photocache.unavailable(LocalSource(str(tmp_path)), None, t) is None
    t.failed(photocache.MISSING, "gone")
    assert photocache.unavailable(ok, None, t) is None                 # one missing file: no banner
    t.failed(photocache.SOURCE_ERROR, "down")
    assert photocache.unavailable(ok, None, t)["detail"] == "down"
    t.ok()
    assert photocache.unavailable(ok, None, t) is None

def test_a_successful_poll_clears_a_source_error(setup):
    _, service, _ = setup
    service.photo_trouble.failed(photocache.SOURCE_ERROR, "down")
    service.poll_once()
    assert not service.photo_trouble.source_down()

def test_the_web_app_shows_one_banner_from_the_status():
    from pathlib import Path
    js = (Path(photocache.__file__).parent / "webapp" / "app.js").read_text()
    banners = js[js.index("function renderBanners"):js.index("function renderReport")]
    assert "ST.photos_unavailable" in banners and "if (pu)" in banners
    assert "else if (ST && ST.source_problem)" in banners          # never two source banners at once
    assert "onerror" not in js                                     # no per-image error handling

def test_placeholder_is_a_jpeg():
    for px in (360, 800):
        im = Image.open(io.BytesIO(photocache.placeholder(px)))
        assert im.format == "JPEG" and im.width == px
