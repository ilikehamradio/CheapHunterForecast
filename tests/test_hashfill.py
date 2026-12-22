"""The one-time fingerprinting of older photos (hashfill.py): photos processed before the server kept a SHA-256 of
each get one, read slowly and only while the server is idle, so a photo moved AND renamed later still counts once.
It carries on after a restart, skips a storage that can't be read, shows its progress (Folders & cameras,
/api/v1/status) and never writes to a storage. Made-up photos in a fake storage or a temporary folder only."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import hashfill
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service
from chforecast.sources import open_source
from tests.conftest import FakeClassifier, FakeDetector, jpeg
from tests.conftest import FakeSource as _Fake

ADMIN = {"X-API-Token": "test-token"}
T0 = datetime(2026, 10, 3, 6, 0)


class FakeSource(_Fake):
    """Lists and reads only (it has no way to write); counts reads; can go offline."""
    def __init__(self):
        super().__init__()
        self.reads: list[str] = []
        self.offline = False

    def list(self):
        if self.offline:
            raise OSError("not answering")
        return super().list()

    def read(self, path):
        if self.offline:
            raise OSError("not answering")
        self.reads.append(path)
        return super().read(path)


def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data", source="local:" + str(tmp_path / "photos"), tz="America/Denver",
                    weather_enabled=False, api_token="test-token")


def make(tmp_path, src, sleep=None):
    svc = Service(settings(tmp_path), detector=FakeDetector(), classifier=FakeClassifier(), source=src)
    svc.hasher._sleep = sleep or (lambda s: None)
    return svc


def q(svc, sql, *a):
    return [tuple(r) for r in svc.reader().execute(sql, a)]


def files(src, prefix, n, color=(90, 120, 60), start=T0):
    for i in range(n):
        src.add(f"{prefix}IMG_{i:04d}.JPG", start + timedelta(minutes=7 * i), color=color)


def work(svc):
    svc.poll_once()
    while svc.work_once():
        pass


def make_old(svc):
    """As if processed by a server from before fingerprints."""
    with svc.writer() as con:
        con.execute("DELETE FROM photo_hashes")


@pytest.fixture
def old(tmp_path):
    src = FakeSource()
    files(src, "creek/", 3)
    files(src, "ridge/", 3, color=(10, 20, 30), start=T0 + timedelta(days=1))
    svc = make(tmp_path, src)
    work(svc)
    make_old(svc)
    src.reads.clear()
    svc._poll_now.clear()
    return svc, src


# --------------------------------------------------------------------------- progress
def test_progress_counts_and_the_status_field(old):
    svc, src = old
    client = TestClient(create_app(svc))
    assert hashfill.progress(svc.reader()) == {"total": 6, "done": 0, "left": 6, "waiting": 0, "finished": False}
    assert client.get("/api/v1/status", headers=ADMIN).json()["fingerprints"]["left"] == 6
    assert client.get("/web/api/admin/folders", headers=ADMIN).json()["fingerprints"]["total"] == 6
    assert svc.hasher.run_once() == 6
    assert sorted(src.reads) == sorted(src.files)
    assert q(svc, "SELECT count(*) FROM photo_hashes h JOIN photos p USING (photo_id) WHERE h.size = p.size") == [(6,)]
    want = {p: hashlib.sha256(b).hexdigest() for p, b in src.files.items()}
    assert dict(q(svc, "SELECT p.path, h.sha256 FROM photo_hashes h JOIN photos p USING (photo_id)")) == want
    st = client.get("/api/v1/status", headers=ADMIN).json()["fingerprints"]
    assert st == {"total": 6, "done": 6, "left": 0, "waiting": 0, "finished": True}
    assert client.get("/web/api/admin/folders", headers=ADMIN).json()["fingerprints"] is None   # the line goes
    assert svc._poll_now.is_set()            # the next look compares by content with the new fingerprints
    src.reads.clear()
    assert svc.hasher.run_once() == 0 and src.reads == []        # finished: nothing read again


def test_only_new_photos_are_hashed_once_finished(old):
    # new photos get theirs from the pipeline: the job has nothing to do
    svc, src = old
    svc.hasher.run_once()
    files(src, "creek/2026-11-01/", 2, start=T0 + timedelta(days=30))
    work(svc)
    assert hashfill.progress(svc.reader())["left"] == 0
    src.reads.clear()
    assert svc.hasher.run_once() == 0 and src.reads == []


# --------------------------------------------------------------------------- idle only
def test_it_waits_while_the_server_is_busy(old):
    svc, src = old
    h, con = svc.hasher, svc.reader()
    assert h.why_wait(con) is None
    svc.activity.check_started()
    assert h.why_wait(con) == "looking for or processing photos"
    svc.activity.check_ended()
    svc.activity.pass_begin()
    assert h.why_wait(con) == "looking for or processing photos"
    svc.activity.pass_end()
    job = svc.jobs.begin("thumbnails", "Making thumbnails", 3)
    assert h.why_wait(con) == "another background job"
    job.end()
    svc.request_recount()
    assert h.why_wait(con) == "a recount"
    svc._recount_wanted.clear()
    svc.photo_check.running = lambda: True
    assert h.why_wait(con) == "syncing photos with storage"
    del svc.photo_check.running
    files(src, "creek/2026-11-01/", 1, start=T0 + timedelta(days=30))
    svc.poll_once()                                   # queued for the detector
    assert h.why_wait(con) == "new photos to process"


def test_it_reads_only_once_the_queue_is_empty(tmp_path):
    src = FakeSource()
    files(src, "creek/", 3)
    events = []

    def sleep(s):
        if s == hashfill.IDLE_CHECK:                  # busy: the worker gets on with the queue meanwhile
            events.append(("wait", len(src.reads)))
            while svc.work_once():
                pass
    svc = make(tmp_path, src, sleep)
    work(svc)
    make_old(svc)
    files(src, "ridge/", 2, start=T0 + timedelta(days=1))
    svc.poll_once()
    src.reads.clear()
    assert svc.hasher.run_once() == 3
    assert events == [("wait", 0)]                    # waited before reading anything for itself
    assert src.reads[:2] == ["ridge/IMG_0000.JPG", "ridge/IMG_0001.JPG"]    # the detector's reads came first
    assert sorted(src.reads[2:]) == ["creek/IMG_0000.JPG", "creek/IMG_0001.JPG", "creek/IMG_0002.JPG"]


def test_it_is_slow(old, monkeypatch):
    svc, src = old
    slept = []
    svc.hasher._sleep = slept.append
    svc.hasher.run_once()
    assert slept.count(hashfill.PAUSE) == 2           # 6 photos, 5 at a time: a pause after each few
    size = sum(len(b) for b in src.files.values())
    assert sum(s for s in slept if s != hashfill.PAUSE) == pytest.approx(size / (hashfill.HASH_MB_S * 1e6))


# --------------------------------------------------------------------------- restart, offline, unreadable
def test_it_carries_on_after_a_restart(old, tmp_path, monkeypatch):
    svc, src = old
    monkeypatch.setattr(hashfill, "BATCH", 2)
    svc.hasher._sleep = lambda s: svc.hasher._stop.set() if s == hashfill.PAUSE else None   # the server stops
    assert svc.hasher.run_once() == 2
    svc.stop()
    first = list(src.reads)
    src.reads.clear()
    again = make(tmp_path, src)
    assert hashfill.progress(again.reader())["done"] == 2
    assert again.hasher.run_once() == 4
    assert not set(first) & set(src.reads) and len(src.reads) == 4    # nothing read twice
    assert hashfill.progress(again.reader())["finished"]
    again.stop()


def test_a_storage_that_cant_be_read_is_skipped_and_tried_later(old):
    svc, src = old
    svc.storages.down.add(1)                          # the last look couldn't reach it
    assert svc.hasher.run_once() == 0 and src.reads == []
    assert hashfill.progress(svc.reader(), svc.storages.skip())["waiting"] == 6
    svc.storages.down.discard(1)
    src.offline = True                                # not answering, though the last look could
    assert svc.hasher.run_once() == 0
    assert q(svc, "SELECT count(*) FROM hash_backfill") == [(0,)]       # no photo counted as unreadable
    src.offline = False
    assert svc.hasher.run_once() == 6


def test_a_photo_that_cant_be_read_is_tried_a_few_times_then_left_out(old):
    svc, src = old
    data = src.files.pop("creek/IMG_0001.JPG")        # gone from the storage (moved, deleted)
    assert svc.hasher.run_once() == 5
    assert q(svc, "SELECT tries FROM hash_backfill") == [(1,)]
    assert svc.hasher.run_once() == 0 and q(svc, "SELECT tries FROM hash_backfill") == [(1,)]   # not again at once
    for n in range(2, hashfill.MAX_TRIES + 1):
        with svc.writer() as con:
            con.execute("UPDATE hash_backfill SET tried_at = '2000-01-01T00:00:00'")
        svc.hasher.run_once()
        assert q(svc, "SELECT tries FROM hash_backfill") == [(n,)]
    with svc.writer() as con:
        con.execute("UPDATE hash_backfill SET tried_at = '2000-01-01T00:00:00'")
    src.reads.clear()
    assert svc.hasher.run_once() == 0 and src.reads == []
    assert hashfill.progress(svc.reader()) == {"total": 6, "done": 6, "left": 0, "waiting": 0, "finished": True}
    src.files["creek/IMG_0001.JPG"] = data


# --------------------------------------------------------------------------- what it's for
def test_an_old_photo_moved_and_renamed_after_the_backfill_counts_once(old):
    svc, src = old
    pid = q(svc, "SELECT photo_id FROM photos WHERE path = 'creek/IMG_0002.JPG'")[0][0]
    svc.hasher.run_once()
    src.files["ridge/IMG_0002 (1).JPG"] = src.files.pop("creek/IMG_0002.JPG")   # a file manager's rename on a clash
    work(svc)
    assert q(svc, "SELECT count(*) FROM photos") == [(6,)]
    assert q(svc, "SELECT photo_id, camera, status FROM photos WHERE path = 'ridge/IMG_0002 (1).JPG'") == \
        [(pid, "ridge", "done")]                     # the same record, moved: not read as a new photo
    assert q(svc, "SELECT count(*) FROM sightings") == [(6,)]


def test_without_the_backfill_it_would_count_twice(old):
    # what the job fixes: an old photo without a fingerprint, moved and renamed, is read as a new one
    svc, src = old
    src.files["ridge/IMG_0002 (1).JPG"] = src.files.pop("creek/IMG_0002.JPG")
    work(svc)
    assert q(svc, "SELECT count(*) FROM photos WHERE status = 'done'") == [(7,)]


# --------------------------------------------------------------------------- read-only
def test_it_never_writes_to_a_storage(tmp_path):
    root = tmp_path / "photos"
    for i in range(4):
        p = root / ("creek" if i % 2 else "ridge") / f"IMG_{i:04d}.JPG"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(jpeg(T0 + timedelta(minutes=7 * i)))

    def snapshot():
        return sorted((str(p.relative_to(root)), p.stat().st_mtime_ns, p.stat().st_mode,
                       hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "")
                      for p in [root, *root.rglob("*")])
    svc = make(tmp_path, open_source("local:" + str(root), tmp_path / "data"))
    work(svc)
    make_old(svc)
    before = snapshot()
    os.chmod(root, 0o555)                             # a write would fail loudly
    try:
        assert svc.hasher.run_once() == 4
    finally:
        os.chmod(root, 0o755)
    assert snapshot() == before
    assert hashfill.progress(svc.reader())["finished"]


# --------------------------------------------------------------------------- the line in Folders & cameras
@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_progress_line():
    from chforecast.web import WEB_DIR
    cases = [{"total": 37000, "done": 12300, "left": 24700, "waiting": 0, "finished": False},
             {"total": 37000, "done": 36000, "left": 1000, "waiting": 1000, "finished": False},
             {"total": 37000, "done": 37000, "left": 0, "waiting": 0, "finished": True}, None]
    js = ("globalThis.window = globalThis; require(%s);"
          "console.log(JSON.stringify(%s.map(c => window.chfFolders.fingerprintHtml(c))))") % (
        json.dumps(str(WEB_DIR / "folders.js")), json.dumps(cases))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert "Fingerprinting older photos so moved ones are recognized: 12,300 of 37,000." in out[0]
    assert "Waiting for a storage" not in out[0] and "Waiting for a storage" in out[1]
    assert out[2] == "" and out[3] == ""


def test_it_waits_while_loose_photos_are_moved(old):
    # a move reads and deletes photos in a storage: the fingerprint job doesn't read meanwhile (a photo moved under
    # it would count as a failed read)
    svc, src = old
    h, con = svc.hasher, svc.reader()
    assert h.why_wait(con) is None
    with svc.tidy._lock:
        svc.tidy._running = 1
    try:
        assert h.why_wait(con) == "moving loose photos into a folder"
    finally:
        with svc.tidy._lock:
            svc.tidy._running = None
    assert h.why_wait(con) is None
