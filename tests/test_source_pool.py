"""One shared connection to the photo source (sources/pool.py), one strict limit on reads from it, photo routes that
never hold up the rest of the web app, and background thumbnails (warmup.py). Live tests use rclone's own SFTP
server on 127.0.0.1 behind a proxy (lagproxy.py) that slows each login down like an old NAS's SSH handshake and
counts the logins and the sessions open at once."""
import asyncio
import base64
import logging
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast import photocache, web
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service
from chforecast.sources import RcloneSource, pool
from .conftest import FakeClassifier, FakeDetector, jpeg
from .lagproxy import LagProxy

A = {"X-API-Token": "test-token"}
PW = "pool-test-Pw-51"
T0 = datetime(2026, 11, 1, 6)
has_rclone = pytest.mark.skipif(shutil.which("rclone") is None, reason="rclone not installed")


def wait_until(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


# --------------------------------------------------------------------------- the queue (Gate)
def test_the_limit_holds_and_the_rest_wait():
    g = pool.Gate(3)
    inside, peak, lock = [0], [0], threading.Lock()

    def one():
        with g.slot(pool.DETECT):
            with lock:
                inside[0] += 1
                peak[0] = max(peak[0], inside[0])
            time.sleep(0.02)
            with lock:
                inside[0] -= 1
    ts = [threading.Thread(target=one) for _ in range(20)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert peak[0] == g.peak == 3


def test_pages_go_first_then_the_detector_then_thumbnails_in_order():
    g = pool.Gate(1)
    order, started = [], []
    hold = threading.Event()

    def holder():
        with g.slot(pool.DETECT):
            hold.wait()

    def reader(level, tag):
        with g.slot(level):
            order.append(tag)
    h = threading.Thread(target=holder)
    h.start()
    assert wait_until(lambda: g._active == 1)
    for level, tag in ((pool.WARM, "warm1"), (pool.DETECT, "detect"), (pool.WARM, "warm2"),
                       (pool.INTERACTIVE, "page1"), (pool.INTERACTIVE, "page2")):
        t = threading.Thread(target=reader, args=(level, tag))
        t.start()
        started.append(t)
        assert wait_until(lambda: len(g._waiting) == len(started))
    assert g.pages_busy()
    hold.set()
    for t in [h, *started]:
        t.join(5)
    assert order == ["page1", "page2", "detect", "warm1", "warm2"]


def test_a_dropped_read_leaves_the_queue_without_reading():
    g = pool.Gate(1)
    ev, got = threading.Event(), []

    def waiter():
        try:
            with g.slot(pool.INTERACTIVE, ev):
                got.append("read")
        except pool.Cancelled:
            got.append("dropped")
    with g.slot(pool.DETECT):
        t = threading.Thread(target=waiter)
        t.start()
        assert wait_until(lambda: len(g._waiting) == 1)
        ev.set()
        t.join(5)
    assert got == ["dropped"] and g._waiting == [] and g._active == 0 and g.interactive == 0


def test_the_limit_can_change_while_running():
    g = pool.Gate(1)
    g.set_limit(5)
    assert g.limit == 5
    g.set_limit(0)
    assert g.limit == 1


def test_sftp_reads_two_at_once_the_others_four(tmp_path):
    conf = tmp_path / "rclone.conf"
    conf.write_text("[nas]\ntype = sftp\nhost = 127.0.0.1\n\n[box]\ntype = webdav\nurl = http://127.0.0.1:9/\n")
    assert RcloneSource("nas:photos", conf).gate.limit == 2
    assert RcloneSource("box:", conf).gate.limit == 4
    assert RcloneSource("nas:photos", conf, reads=5).gate.limit == 5
    assert RcloneSource(str(tmp_path)).gate.limit == 4


# --------------------------------------------------------------------------- the routes never starve the web app
class SlowSource:
    """Every read waits until released, like a NAS that takes ages."""
    def __init__(self, inner):
        self.inner = inner
        self.release = threading.Event()
        self.reads = 0
        self.gate = pool.Gate(4)

    def describe(self):
        return "slow"

    def list(self):
        return self.inner.list()

    def read(self, path):
        with self.gate.slot():
            self.reads += 1
            self.release.wait(30)
            return self.inner.read(path)


@pytest.fixture
def processed(service, source):
    for i in range(6):
        source.add(f"feeder/IMG_{i}.jpg", T0 + timedelta(hours=i), color=(40 * i, 120, 60))
    service.poll_once()
    service.work_once()
    return [r[0] for r in service.reader().execute("SELECT photo_id FROM photos WHERE status = 'done'")]


def test_pending_photos_never_hold_up_the_other_routes(service, source, processed):
    """More slow photo fetches than the API's shared threadpool has threads (40): the status and config routes
    still answer at once."""
    slow = service.source = SlowSource(source)
    with TestClient(create_app(service)) as c:
        results = []
        ts = [threading.Thread(target=lambda pid=pid: results.append(
            c.get(f"/web/api/photos/{pid}/thumb", headers=A).status_code)) for pid in processed * 10]
        for t in ts:
            t.start()
        assert wait_until(lambda: slow.reads == 4)          # 4 reading, 56 waiting
        for path in ("/api/v1/status", "/web/api/config", "/web/api/season"):
            t0 = time.monotonic()
            r = c.get(path, headers=A)
            assert r.status_code == 200 and time.monotonic() - t0 < 3, path
        assert slow.gate.peak == 4
        slow.release.set()
        for t in ts:
            t.join(30)
    assert results.count(200) == 60


def test_a_browser_that_left_gets_its_queued_fetch_dropped():
    g = pool.Gate(1)
    reads = []

    def read():
        with g.slot():
            reads.append(1)
            return b"x"

    class Leaving:
        def __init__(self):
            self.n = 0

        async def is_disconnected(self):
            self.n += 1
            return self.n > 1                       # there at first, gone a moment later

    class Left:
        async def is_disconnected(self):
            return True

    with g.slot(pool.DETECT):                       # the source is busy: the page's read waits in the queue
        with pytest.raises(web.Gone):
            asyncio.run(web.off_loop(Leaving(), read))
        with pytest.raises(web.Gone):               # already gone: not even queued
            asyncio.run(web.off_loop(Left(), read))
    assert wait_until(lambda: g._waiting == [])
    time.sleep(0.3)
    assert reads == [] and g._active == 0


def test_photo_routes_stay_admin_only(service, processed):
    c = TestClient(create_app(service))
    key = c.post("/api/v1/share-keys", headers=A, json={"label": "Neighbor", "scopes": ["forecast", "activity"]})
    assert key.status_code == 201
    share = {"Authorization": "Bearer " + key.json()["token"]}
    pid = processed[0]
    for path in (f"/web/api/photos/{pid}/thumb", f"/web/api/photos/{pid}", "/web/api/thumbs/warmup/cancel"):
        method = c.post if path.endswith("cancel") else c.get
        assert method(path).status_code == 401
        assert method(path, headers=share).status_code == 403
        assert method(path, headers=A).status_code == 200


# --------------------------------------------------------------------------- background thumbnails
class CountingSource:
    def __init__(self, inner):
        self.inner, self.reads = inner, 0
        self.gate = pool.Gate(2)

    def describe(self):
        return "fake"

    def list(self):
        return self.inner.list()

    def read(self, path):
        with self.gate.slot():
            self.reads += 1
            return self.inner.read(path)


def cached(service):
    d = photocache.cache_dir(service.settings.data_dir)
    return sorted(d.glob("*.jpg")) if d.is_dir() else []


def test_warm_up_makes_every_thumbnail_once_and_resumes(service, source, processed):
    service.source = src = CountingSource(source)
    w = service.warmer
    w._sleep = lambda s: None
    seen = []
    real_begin = service.jobs.begin

    def begin(*a, **kw):
        j = real_begin(*a, **kw)
        seen.append(j)
        return j
    service.jobs.begin = begin
    assert w.run_once() == 6 and src.reads == 6 and len(cached(service)) == 6
    assert seen[0].label == "Making thumbnails" and seen[0].total == 6 and seen[0].done == 6
    assert seen[0].cancel == "web/api/thumbs/warmup/cancel"
    assert service.jobs.list() == []                       # ended
    c = TestClient(create_app(service))                    # the pages now read them from the cache
    for pid in processed:
        assert c.get(f"/web/api/photos/{pid}/thumb", headers=A).status_code == 200
    assert src.reads == 6
    for f in cached(service)[:2]:                          # after a restart only the missing ones are made
        f.unlink()
    again = Service(service.settings, detector=FakeDetector(), classifier=FakeClassifier(), source=src)
    again.warmer._sleep = lambda s: None
    assert again.warmer.run_once() == 2 and src.reads == 8
    assert again.warmer.run_once() == 0 and src.reads == 8


def test_warm_up_shows_progress_and_can_be_canceled(service, source, processed):
    service.source = CountingSource(source)
    w = service.warmer
    notes = []

    def sleep(s):                                         # canceled while it throttles after the 2nd thumbnail
        notes.append(service.jobs.list()[0])
        if len(notes) == 2:
            TestClient(create_app(service)).post("/web/api/thumbs/warmup/cancel", headers=A)
    w._sleep = sleep
    assert w.run_once() == 2 and len(cached(service)) == 2
    assert notes[0]["label"] == "Making thumbnails" and notes[0]["total"] == 6 and notes[1]["done"] == 1
    assert notes[0]["cancel"] == "web/api/thumbs/warmup/cancel"
    assert w.last_run["stopped"] == "cancelled" and service.jobs.list() == []
    w._want.clear()
    w.kick(new_photos=True)                               # new photos don't undo a Cancel...
    assert not w._want.is_set()
    photocache.clear(service.settings.data_dir)           # ...a cleared cache does (as do a new source, a restart)
    assert w._want.is_set() and not w._cancel.is_set()


def test_warm_up_runs_in_the_background_after_start(service, source, processed):
    service.source = CountingSource(source)
    service.warmer._sleep = lambda s: time.sleep(0.01)
    service.warmer.start()
    try:
        assert wait_until(lambda: len(cached(service)) == 6)
    finally:
        service.warmer.stop()


def test_warm_up_throttles_to_the_setting(service, source, processed):
    service.source = CountingSource(source)
    service.settings.thumb_warmup_mb_s = 0.5
    sleeps = []
    service.warmer._sleep = sleeps.append
    service.warmer.run_once()
    sizes = [r[0] for r in service.reader().execute("SELECT size FROM photos")]
    assert sorted(sleeps) == sorted(s / 500_000 for s in sizes)
    service.settings.thumb_warmup = False                  # off (the switch; a speed of 0 is automatic)
    photocache.clear(service.settings.data_dir)
    assert service.warmer.run_once() == 0 and cached(service) == []


def test_warm_up_waits_for_pages_and_the_detector(service, source, processed):
    service.source = src = CountingSource(source)
    w = service.warmer
    con = service.reader()
    assert w._why_wait(con) is None
    with src.gate.slot(pool.INTERACTIVE):
        assert "page" in w._why_wait(con)
    assert w._why_wait(con) is not None                    # a page read a moment ago: still waits
    src.gate.last_interactive = 0
    source.add("feeder/new.jpg", T0 + timedelta(days=1))
    service.poll_once()                                    # queued, not processed yet
    assert "new photos" in w._why_wait(con)
    service.work_once()
    assert wait_until(lambda: w._why_wait(con) is None, 3)


def test_new_photos_and_a_new_source_start_it(service, source, processed, tmp_path):
    w = service.warmer
    w._want.clear()
    source.add("feeder/later.jpg", T0 + timedelta(days=2))
    service.poll_once()
    service.work_once()
    assert w._want.is_set()
    w._want.clear()
    (tmp_path / "other").mkdir()
    service.update_settings({"source": "local:" + str(tmp_path / "other")})
    assert w._want.is_set()


def test_the_expert_settings(service):
    c = TestClient(create_app(service))
    r = c.put("/web/api/admin/settings", headers=A, json={"photo_reads": 3, "thumb_warmup_mb_s": 0.25})
    assert r.status_code == 200, r.text
    assert service.settings.photo_reads == 3 and service.settings.thumb_warmup_mb_s == 0.25
    assert c.put("/web/api/admin/settings", headers=A, json={"photo_reads": 17}).status_code in (400, 422)
    assert c.put("/web/api/admin/settings", headers=A, json={"thumb_warmup_mb_s": -1}).status_code in (400, 422)
    vals = c.get("/web/api/admin/settings", headers=A).json()["values"]
    assert vals["photo_reads"] == 3 and vals["thumb_warmup_mb_s"] == 0.25


@has_rclone
def test_the_read_limit_follows_the_setting(service, tmp_path):
    (tmp_path / "lib").mkdir()
    service.source = RcloneSource(str(tmp_path / "lib"))
    service.update_settings({"photo_reads": 7})
    assert service.source.gate.limit == 7
    service.update_settings({"photo_reads": 0})            # automatic again
    assert service.source.gate.limit == 4


def test_favicon(tmp_path):
    svc = Service(Settings(data_dir=tmp_path, source="local:" + str(tmp_path), weather_enabled=False,
                           api_token="test-token"), detector=FakeDetector(), classifier=FakeClassifier())
    c = TestClient(create_app(svc))
    r = c.get("/favicon.ico")
    assert r.status_code == 200 and r.headers["content-type"] == "image/x-icon" and r.content[:4] == b"\0\0\1\0"
    assert c.get("/static/favicon.svg").status_code == 200
    html = c.get("/").text
    assert 'rel="icon" href="static/favicon.svg"' in html and 'href="static/favicon.ico"' in html


# --------------------------------------------------------------------------- live: rclone serve over SFTP
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _connects(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
        return True
    except OSError:
        return False


@pytest.fixture
def nas(tmp_path):
    """An SFTP server with photos (rclone serve sftp), behind a proxy adding 0.3 s to each login."""
    if shutil.which("rclone") is None or shutil.which("ssh-keygen") is None:
        pytest.skip("rclone or ssh-keygen not installed")
    root = tmp_path / "served"
    for i in range(30):
        d = root / "trailcam" / ("feeder" if i % 2 else "creek")
        d.mkdir(parents=True, exist_ok=True)
        (d / f"IMG_{i:02d}.JPG").write_bytes(jpeg(T0 + timedelta(hours=i), color=(8 * i, 120, 60)))
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(tmp_path / "host")], check=True)
    port = free_port()
    p = subprocess.Popen(["rclone", "serve", "sftp", str(root), "--addr", f"127.0.0.1:{port}", "--read-only",
                          "--user", "hunter", "--pass", PW, "--key", str(tmp_path / "host"),
                          "--config", str(tmp_path / "serve-none.conf")],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert wait_until(lambda: _connects(port), 20)
    proxy = LagProxy(port, delay=0.3)
    yield root, proxy
    proxy.close()
    p.terminate()
    p.wait(10)


@pytest.fixture
def nas_service(settings, nas):
    root, proxy = nas
    conf = settings.data_dir / "rclone" / "rclone.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    obscured = subprocess.run(["rclone", "obscure", PW], capture_output=True, text=True, check=True).stdout.strip()
    conf.write_text(f"[nas]\ntype = sftp\nhost = 127.0.0.1\nport = {proxy.port}\nuser = hunter\n"
                    f"pass = {obscured}\n")
    settings.source = "rclone:nas:trailcam"
    svc = Service(settings, detector=FakeDetector(), classifier=FakeClassifier())
    yield svc, proxy, root
    svc.stop()


def serve_of(svc):
    return svc.source._serve


def test_one_connection_for_every_photo_read(nas_service):
    svc, proxy, root = nas_service
    svc.poll_once()                                      # the listing: rclone lsjson, as before (its own login)
    after_list = proxy.connections
    svc.update_settings({"photo_reads": 1})              # one read at a time: exactly one login for all of them
    svc.work_once()                                      # the detector reads all 30 photos...
    assert svc.reader().execute("SELECT count(*) FROM photos WHERE status = 'done'").fetchone()[0] == 30
    assert serve_of(svc).starts == 1 and proxy.connections == after_list + 1      # ...over one login
    c = TestClient(create_app(svc))
    pids = [r[0] for r in svc.reader().execute("SELECT photo_id FROM photos")][:8]
    for pid in pids * 2:                                 # thumbnails (then from the cache) and full photos
        assert c.get(f"/web/api/photos/{pid}/thumb", headers=A).headers.get(photocache.HEADER) is None
        assert c.get(f"/web/api/photos/{pid}", headers=A).status_code == 200
    assert serve_of(svc).starts == 1 and proxy.connections == after_list + 1


def test_thirty_thumbnails_at_once_open_at_most_two_sessions(nas_service):
    """The real NAS showed ~50 SSH sessions while thumbnails were made. Now: at most the limit (2 for SFTP), for
    the listing, the detector, 30 thumbnails asked for at once and background thumbnails together."""
    svc, proxy, root = nas_service
    assert svc.source.gate.limit == 2
    svc.poll_once()
    svc.work_once()
    photocache.clear(svc.settings.data_dir)
    pids = [r[0] for r in svc.reader().execute("SELECT photo_id FROM photos")]
    assert len(pids) == 30
    svc.warmer._sleep = lambda s: None
    warm = threading.Thread(target=svc.warmer.run_once)
    with TestClient(create_app(svc)) as c:
        codes = []
        ts = [threading.Thread(target=lambda pid=pid: codes.append(
            c.get(f"/web/api/photos/{pid}/thumb", headers=A).headers.get(photocache.HEADER))) for pid in pids]
        for t in ts:
            t.start()
        warm.start()
        for t in ts:
            t.join(120)
        warm.join(120)
    assert codes == [None] * 30
    assert svc.source.gate.peak <= 2 and proxy.peak <= 2, (svc.source.gate.peak, proxy.peak)
    assert serve_of(svc).starts == 1


def test_started_again_after_it_is_killed(nas_service):
    svc, proxy, root = nas_service
    data = svc.source.read("feeder/IMG_01.JPG")
    pid = serve_of(svc).pid()
    os.kill(pid, signal.SIGKILL)
    assert wait_until(lambda: not serve_of(svc).running())
    assert svc.source.read("feeder/IMG_01.JPG") == data
    assert serve_of(svc).starts == 2 and serve_of(svc).pid() != pid


def test_stopped_when_the_source_changes(nas_service, tmp_path):
    svc, proxy, root = nas_service
    svc.source.read("creek/IMG_00.JPG")
    pid = serve_of(svc).pid()
    (tmp_path / "elsewhere").mkdir()
    svc.update_settings({"source": "local:" + str(tmp_path / "elsewhere")})
    assert wait_until(lambda: gone(pid))


def test_stopped_when_the_server_stops(nas_service):
    svc, proxy, root = nas_service
    others = {s for s in pool._running if s.running()}       # another test's, still stopping: not this server's
    svc.start()
    svc.source.read("creek/IMG_00.JPG")
    pid = serve_of(svc).pid()
    svc.stop()
    assert wait_until(lambda: gone(pid))
    assert not [s for s in pool._running if s.running() and s not in others]


def test_no_orphan_when_the_server_process_dies(tmp_path):
    """Killed outright (no clean stop): rclone goes with it."""
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "a.jpg").write_bytes(b"a")
    src_dir = Path(__file__).resolve().parents[1] / "src"
    code = ("import sys, time; sys.path.insert(0, %r)\n"
            "from chforecast.sources import RcloneSource\n"
            "s = RcloneSource(%r); s.read('a.jpg'); print(s._serve.pid(), flush=True); time.sleep(60)\n"
            % (str(src_dir), str(tmp_path / "lib")))
    p = subprocess.Popen([os.environ.get("PYTHON", __import__("sys").executable), "-c", code],
                         stdout=subprocess.PIPE, text=True)
    child = int(p.stdout.readline())
    assert not gone(child)
    p.kill()
    p.wait()
    assert wait_until(lambda: gone(child) or _zombie_or_gone(child), 10)


def _zombie_or_gone(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(")")[-1].split()[0] == "Z"
    except (FileNotFoundError, ProcessLookupError):   # reaped while being read
        return True


@has_rclone
def test_stopped_when_idle_and_started_again_when_needed(tmp_path):
    (tmp_path / "lib" / "cam").mkdir(parents=True)
    (tmp_path / "lib" / "cam" / "a.jpg").write_bytes(b"photo-a")
    src = RcloneSource(str(tmp_path / "lib"))
    src._serve = pool.ServeHttp(src.remote, src.env, idle_seconds=0.4)
    try:
        assert src.read("cam/a.jpg") == b"photo-a"
        pid = src._serve.pid()
        assert wait_until(lambda: gone(pid), 10)
        assert src.read("cam/a.jpg") == b"photo-a" and src._serve.starts == 2
    finally:
        src.close()


@has_rclone
def test_a_photo_newer_than_its_folder_listing_is_still_read(tmp_path):
    (tmp_path / "lib" / "cam").mkdir(parents=True)
    (tmp_path / "lib" / "cam" / "a.jpg").write_bytes(b"photo-a")
    src = RcloneSource(str(tmp_path / "lib"))
    try:
        assert src.read("cam/a.jpg") == b"photo-a"           # rclone now remembers the folder's listing
        (tmp_path / "lib" / "cam" / "b c%#.jpg").write_bytes(b"photo-b")
        assert src.read("cam/b c%#.jpg") == b"photo-b"
        with pytest.raises(RuntimeError):
            src.read("cam/missing.jpg")
        assert src._serve.starts == 1
    finally:
        src.close()


def test_no_secret_in_the_process_list_logs_or_api(nas_service, caplog):
    svc, proxy, root = nas_service
    caplog.set_level(logging.DEBUG)
    svc.poll_once()
    svc.work_once()
    s = serve_of(svc)
    user, pw = base64.b64decode(s._auth.split()[1]).decode().split(":", 1)
    with open(f"/proc/{s.pid()}/cmdline", "rb") as f:
        cmdline = f.read().decode()
    assert pw not in cmdline and user not in cmdline and PW not in cmdline
    assert "127.0.0.1" in cmdline and "--read-only" in cmdline and "--sftp-connections\x002" in cmdline
    assert pw not in caplog.text and PW not in caplog.text
    c = TestClient(create_app(svc))
    for path in ("/api/v1/status", "/web/api/config", "/web/api/admin/settings", "/web/api/admin/sources"):
        r = c.get(path, headers=A)
        assert r.status_code == 200 and pw not in r.text and PW not in r.text, path
    svc.stop()
    assert pw not in caplog.text and s._auth == ""


def test_the_shared_connection_is_read_only(nas_service):
    svc, proxy, root = nas_service
    svc.source.read("creek/IMG_00.JPG")
    import http.client
    s = serve_of(svc)
    for method in ("PUT", "DELETE", "POST", "MKCOL"):
        conn = http.client.HTTPConnection("127.0.0.1", s._port, timeout=10)
        conn.request(method, "/creek/IMG_00.JPG", body=b"x", headers={"Authorization": s._auth})
        assert conn.getresponse().status >= 400, method
        conn.close()
    assert (root / "trailcam" / "creek" / "IMG_00.JPG").exists()
    conn = http.client.HTTPConnection("127.0.0.1", s._port, timeout=10)    # and it wants the password
    conn.request("GET", "/creek/IMG_00.JPG")
    assert conn.getresponse().status == 401
