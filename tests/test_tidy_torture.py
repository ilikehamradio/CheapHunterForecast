"""Torture tests for the move of loose photos (tidy.py): a double-clicked Move, two storages at once, a full or
read-only destination, a name too long for the storage, a sync that started just before a move, and a real kill -9
of the server at random points of the move (then a restart). Made-up photos in temporary folders only."""
from __future__ import annotations

import errno
import os
import random
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from chforecast import storage, tidy, uploads
from tests.test_tidy import ACK, VIDEOS, lib, lib_settings, make, messy_top, put, q, start  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]


def _slow_top(monkeypatch, delay=0.3):
    real = tidy.LocalStore.top

    def slow(self):
        time.sleep(delay)
        return real(self)
    monkeypatch.setattr(tidy.LocalStore, "top", slow)


def test_a_double_clicked_move_runs_once_and_leaves_no_orphan_job(lib, monkeypatch):
    svc, client, root, files = lib
    _slow_top(monkeypatch)                    # both clicks get past the first checks before either job is made
    out = []
    ts = [threading.Thread(target=lambda: out.append(start(client))) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    svc.tidy.wait(30)
    assert sorted(r.status_code for r in out) == [200, 409], [r.text for r in out]
    assert q(svc, "SELECT count(*) FROM tidy_jobs") == [(1,)]
    assert q(svc, "SELECT state FROM tidy_jobs") == [("done",)]
    new = root / "Unsorted 2026-12-22"
    for rel, data in {**files, **VIDEOS}.items():
        assert (new / rel).read_bytes() == data


def test_a_second_storage_cant_start_while_one_moves_and_nothing_is_left_running(tmp_path, monkeypatch):
    s = lib_settings(tmp_path)
    messy_top(storage.library_dir(s))
    svc, client = make(s)
    try:
        gate = threading.Event()
        real = tidy.Tidy.move_one

        def held(self, job, store, f):
            gate.wait(20)
            return real(self, job, store, f)
        monkeypatch.setattr(tidy.Tidy, "move_one", held)
        assert start(client).status_code == 200
        with svc.tidy._lock:
            running = svc.tidy._running
        assert running == 1
        # a resume asked for meanwhile (an old stopped job) must not mark anything 'running' it can't run
        r = client.post("/web/api/admin/storages/1/tidy/resume", headers={"X-API-Token": "test-token"}, json={})
        assert r.status_code == 409
        gate.set()
        svc.tidy.wait(30)
        assert q(svc, "SELECT state FROM tidy_jobs") == [("done",)]
    finally:
        svc.tidy.stop_soon()


@pytest.mark.parametrize("err", [errno.ENOSPC, errno.EROFS, errno.EDQUOT])
def test_a_full_or_read_only_local_destination_stops_the_move_with_plain_words(lib, monkeypatch, err):
    svc, client, root, files = lib
    real = tidy.LocalStore.put
    n = {"i": 0}

    def put_(self, tmp, rel):
        n["i"] += 1
        if n["i"] >= 3:
            raise OSError(err, os.strerror(err))
        return real(self, tmp, rel)
    monkeypatch.setattr(tidy.LocalStore, "put", put_)
    assert start(client).status_code == 200
    svc.tidy.wait(30)
    j = svc.tidy.job(svc.reader(), 1)
    assert j["state"] == "failed" and j["done"] == 2
    assert j["error"] == (tidy.FULL_MOVE if err in (errno.ENOSPC, errno.EDQUOT) else tidy.READ_ONLY_MOVE)
    assert n["i"] == 3                         # it stopped there: it didn't try every other photo too
    new = root / "Unsorted 2026-12-22"
    for rel, data in {**files, **VIDEOS}.items():          # every photo in one place or the other
        assert (root / rel).exists() or (new / rel).read_bytes() == data
    assert not list(new.rglob("*.chf-part"))
    monkeypatch.setattr(tidy.LocalStore, "put", real)       # space freed: Continue finishes it
    assert client.post("/web/api/admin/storages/1/tidy/resume", headers={"X-API-Token": "test-token"},
                       json={}).status_code == 200
    svc.tidy.wait(30)
    j = svc.tidy.job(svc.reader(), 1)
    assert j["state"] == "done" and j["done"] == 9 and j["failed"] == 0


def test_a_folder_name_too_long_for_the_storage_is_refused_up_front(lib):
    svc, client, root, files = lib
    name = "\U0001F98C" * 80                    # 80 letters, but 320 bytes: more than a folder name may have
    r = start(client, folder=name)
    assert r.status_code == 422, r.text
    assert (root / "IMG_0001.JPG").is_file() and q(svc, "SELECT count(*) FROM tidy_jobs") == [(0,)]
    assert tidy.check_folder("Hirsch \u00e9t\u00e9 \u00fc\u00df " + "\u00e9" * 50)   # unicode that fits is fine


def test_unicode_names_move_byte_for_byte(tmp_path):
    s = lib_settings(tmp_path)
    root = storage.library_dir(s)
    files = {rel: put(root, rel, i) for i, rel in enumerate(
        ["Hirsch_\u00fc.JPG", "2026-11-03/\u9e7f IMG 1.jpeg", "DCIM/100MEDIA/caf\u00e9 (2).JPG"])}
    svc, client = make(s)
    try:
        assert start(client, folder="Unsorted \u00e9t\u00e9").status_code == 200
        svc.tidy.wait(30)
        new = root / "Unsorted \u00e9t\u00e9"
        for rel, data in files.items():
            assert (new / rel).read_bytes() == data and not (root / rel).exists()
    finally:
        svc.tidy.stop_soon()


def test_a_sync_that_started_just_before_a_move_doesnt_apply_its_old_listing(lib, monkeypatch):
    svc, client, root, files = lib
    import chforecast.photosync as ps
    svc.poll_once()
    pc = svc.photo_check
    pc.start(svc, prebuild=False, background=False)
    assert pc.status()["state"] == "done", pc.status()
    applied = []
    real = ps.apply
    monkeypatch.setattr(ps, "apply", lambda *a, **k: applied.append(1) or real(*a, **k))
    lock = svc.sync_lock()
    lock.acquire()                            # the move holds the lock while it makes its job...
    try:
        pc.sync(svc, {}, background=True)     # ...the sync's own check came first and passed
        with svc.tidy._lock:
            svc.tidy._running = 1             # then the move starts
    finally:
        lock.release()
    pc._thread.join(30)
    with svc.tidy._lock:
        svc.tidy._running = None
    assert not applied                        # the listing from before the move is never applied
    assert "check the storage again" in (pc.status().get("error") or ""), pc.status()


# --------------------------------------------------------------------------- a real kill -9, then a restart
CHILD = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from chforecast import storage, tidy, uploads
from tests.test_tidy import lib_settings, make, start
tmp = Path(sys.argv[2])
s = lib_settings(tmp)
real_put, real_delete = tidy.LocalStore.put, tidy.LocalStore.delete
def slow_put(self, tmp_, rel):
    time.sleep(0.02); real_put(self, tmp_, rel); time.sleep(0.02)
def slow_delete(self, rel):
    time.sleep(0.02); real_delete(self, rel)
tidy.LocalStore.put, tidy.LocalStore.delete = slow_put, slow_delete
svc, client = make(s)
if sys.argv[3] == "start":
    r = start(client)
    print("started", r.status_code, flush=True)
else:
    svc.tidy.resume_all()
    print("resumed", flush=True)
svc.tidy.wait(120)
print("finished", flush=True)
"""


@pytest.mark.filterwarnings("ignore::ResourceWarning")
def test_kill_9_at_random_points_then_restart_loses_and_doubles_nothing(tmp_path):
    s = lib_settings(tmp_path)
    root = storage.library_dir(s)
    files = messy_top(root)
    for i in range(40):                       # enough photos that the kills land at every step
        files[f"2026-11-04/IMG_{i:04d}.JPG"] = put(root, f"2026-11-04/IMG_{i:04d}.JPG", 30 + i)
    allfiles = {**files, **VIDEOS}
    new = root / "Unsorted 2026-12-22"
    rnd = random.Random(7)
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    py = os.environ.get("PYTHON", sys.executable)
    mode, seen = "start", []
    import sqlite3
    for round_ in range(12):
        p = subprocess.Popen([py, "-c", CHILD, str(ROOT), str(tmp_path), mode], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, env=env, cwd=str(ROOT))
        first = p.stdout.readline()              # the move started (or went on): kill it somewhere in there
        assert first.startswith(("started 200", "resumed")), (first, p.stderr.read()[-2000:])
        time.sleep(rnd.uniform(0.0, 0.5))
        p.send_signal(signal.SIGKILL)
        out, err = p.communicate(30)
        if "finished" in out:
            break
        mode = "resume"
        c = sqlite3.connect(s.db_path)
        seen.append(c.execute("SELECT group_concat(state) FROM (SELECT state FROM tidy_files ORDER BY src)")
                    .fetchone()[0])
        c.close()
        for rel, data in allfiles.items():    # after every kill: each file in one place or the other
            src_ok = (root / rel).is_file() and (root / rel).read_bytes() == data
            dst = [x for x in new.rglob(Path(rel).name.rsplit(".", 1)[0] + "*") if x.is_file()
                   and x.read_bytes() == data] if new.exists() else []
            assert src_ok or dst, (round_, rel, err[-2000:])
    assert len(set(seen)) >= 4, seen          # killed at several different points of the move
    p = subprocess.run([py, "-c", CHILD, str(ROOT), str(tmp_path), "resume"], capture_output=True, text=True,
                       env=env, cwd=str(ROOT), timeout=300)
    assert "finished" in p.stdout, p.stderr[-3000:]
    svc, client = make(s)
    try:
        j = svc.tidy.job(svc.reader(), 1)
        assert j["state"] == "done" and j["failed"] == 0 and j["left"] == 0, j
        assert q(svc, "SELECT count(*) FROM tidy_jobs") == [(1,)]
        for rel, data in allfiles.items():
            assert not (root / rel).exists(), rel
            copies = [x for x in new.rglob("*") if x.is_file() and x.read_bytes() == data]
            assert copies, rel
        assert not list(root.rglob("*.chf-part"))
        svc.poll_once()
        paths = [r[0] for r in q(svc, "SELECT path FROM photos")]
        assert len(paths) == len(set(paths))
        assert not [p for p in paths if not p.startswith(("Unsorted", "creek"))]
    finally:
        svc.tidy.stop_soon()


# A kill -9 at a fixed point of LocalStore.put (the copy into its hidden .chf-part file): a killed server never runs
# put's own clean-up, so the restart must clear the part file the killed move left (what CI once caught by chance).
KILL_AT = r"""
import os, signal, sys, types
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from chforecast import tidy
from tests.test_tidy import lib_settings, make, start
point, n = sys.argv[3], {"puts": 0}
fake = types.SimpleNamespace(**{k: getattr(os, k) for k in dir(os) if not k.startswith("__")})
def die():
    os.kill(os.getpid(), signal.SIGKILL)
def fsync(fd):                       # the part file is written, not linked yet
    os.fsync(fd)
    if point == "copied" and n["puts"] == 3:
        die()
def link(a, b):                      # the photo has its name, the part file isn't gone yet
    os.link(a, b)
    if point == "linked" and n["puts"] == 3:
        die()
fake.fsync, fake.link = fsync, link
tidy.os = fake                       # only tidy's own os calls
real_put = tidy.LocalStore.put
def put(self, tmp, rel):
    n["puts"] += 1
    return real_put(self, tmp, rel)
tidy.LocalStore.put = put
svc, client = make(lib_settings(Path(sys.argv[2])))
print("started", start(client).status_code, flush=True)
svc.tidy.wait(120)
print("finished", flush=True)
"""


@pytest.mark.filterwarnings("ignore::ResourceWarning")
@pytest.mark.parametrize("point", ["copied", "linked"])
def test_a_kill_9_inside_put_leaves_no_part_file_after_the_restart(tmp_path, point):
    s = lib_settings(tmp_path)
    root = storage.library_dir(s)
    files = messy_top(root)
    new = root / "Unsorted 2026-12-22"
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    py = os.environ.get("PYTHON", sys.executable)
    p = subprocess.run([py, "-c", KILL_AT, str(ROOT), str(tmp_path), point], capture_output=True, text=True,
                       env=env, cwd=str(ROOT), timeout=300)
    assert p.returncode == -signal.SIGKILL and "finished" not in p.stdout, (p.stdout, p.stderr[-2000:])
    assert len(list(new.rglob("*.chf-part"))) == 1          # what the killed server left
    p = subprocess.run([py, "-c", CHILD, str(ROOT), str(tmp_path), "resume"], capture_output=True, text=True,
                       env=env, cwd=str(ROOT), timeout=300)
    assert "finished" in p.stdout, p.stderr[-3000:]
    assert not list(root.rglob("*.chf-part"))
    assert not list((s.data_dir / "tidy-tmp").glob(".tidy-*"))  # nor its copy in the server's own folder
    svc, client = make(s)
    try:
        j = svc.tidy.job(svc.reader(), 1)
        assert j["state"] == "done" and j["failed"] == 0 and j["left"] == 0, j
        for rel, data in {**files, **VIDEOS}.items():
            assert not (root / rel).exists(), rel
            assert [x for x in new.rglob("*") if x.is_file() and x.read_bytes() == data] == [new / rel], rel
    finally:
        svc.tidy.stop_soon()


def test_a_part_file_the_move_didnt_leave_is_left_alone(tmp_path):
    # another writer's part file (a card import running now), or one from this run: not this restart's to clear
    store = tidy.LocalStore(tmp_path)
    (tmp_path / "Unsorted").mkdir()
    live = tmp_path / "Unsorted" / ".IMG_0001.JPG.0a1b2c3d.chf-part"
    live.write_bytes(b"being written")
    other = tmp_path / "Unsorted" / ".IMG_0002.JPG.0a1b2c3d.chf-part"
    other.write_bytes(b"x")
    os.utime(other, (1, 1))
    store.drop_parts("Unsorted/IMG_0001.JPG", older_than=time.time() - 60)
    assert live.exists() and other.exists()
    store.drop_parts("Unsorted/IMG_0001.JPG", older_than=time.time() + 60)
    assert not live.exists() and other.exists()               # only that photo's own part files


# --------------------------------------------------------------------------- a login with no delete, and odd files
ADMIN = {"X-API-Token": "test-token"}


def test_a_login_that_can_copy_but_not_delete(lib, monkeypatch):
    svc, client, root, files = lib
    real = tidy.LocalStore.delete

    def nodelete(self, rel):
        raise PermissionError(13, "Permission denied", rel)
    monkeypatch.setattr(tidy.LocalStore, "delete", nodelete)
    assert start(client).status_code == 200
    svc.tidy.wait(30)
    j = svc.tidy.job(svc.reader(), 1)
    assert j["state"] == "failed" and j["error"] == tidy.NO_DELETE and j["done"] == 0
    first = q(svc, "SELECT src, dest FROM tidy_files WHERE state = 'copying'")
    assert len(first) == 1 and (root / first[0][1]).read_bytes() == (root / first[0][0]).read_bytes()
    monkeypatch.setattr(tidy.LocalStore, "delete", real)       # delete allowed now: Continue
    assert client.post("/web/api/admin/storages/1/tidy/resume", headers=ADMIN, json={}).status_code == 200
    svc.tidy.wait(30)
    j = svc.tidy.job(svc.reader(), 1)
    assert j["state"] == "done" and j["done"] == 9
    new = root / "Unsorted 2026-12-22"
    assert not list(new.rglob("*~2*"))                         # the checked copy was kept, not made again
    for rel, data in {**files, **VIDEOS}.items():
        assert (new / rel).read_bytes() == data and not (root / rel).exists()


def test_an_original_changed_or_gone_mid_move(lib, monkeypatch):
    svc, client, root, files = lib
    real = tidy.Tidy.move_one
    seen = []

    def meddle(self, job, store, f):
        seen.append(f["src"])
        if f["src"] == "IMG_0001.JPG":
            (root / "IMG_0002.JPG").unlink()                   # the owner deleted another one meanwhile
        return real(self, job, store, f)
    monkeypatch.setattr(tidy.Tidy, "move_one", meddle)
    assert start(client).status_code == 200
    svc.tidy.wait(30)
    st = dict(q(svc, "SELECT src, state FROM tidy_files"))
    assert st["IMG_0002.JPG"] == "skipped" and st["IMG_0001.JPG"] == "done"
    assert svc.tidy.job(svc.reader(), 1)["state"] == "done"


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_copy_made_then_the_original_edited_before_the_restart_keeps_both(tmp_path, monkeypatch):
    s = lib_settings(tmp_path)
    root = storage.library_dir(s)
    files = messy_top(root)
    svc, client = make(s)

    class Crash(BaseException):
        pass

    def crash(self, rel):
        raise Crash()
    real = tidy.LocalStore.delete
    monkeypatch.setattr(tidy.LocalStore, "delete", crash)
    assert start(client).status_code == 200
    svc.tidy.wait(30)
    src, dest = q(svc, "SELECT src, dest FROM tidy_files WHERE state = 'copying'")[0]
    (root / src).write_bytes(b"edited by the owner")             # the original changed before the restart
    monkeypatch.setattr(tidy.LocalStore, "delete", real)
    svc2, _ = make(s)
    svc2.tidy.resume_all()
    svc2.tidy.wait(30)
    st = dict(q(svc2, "SELECT src, state FROM tidy_files"))
    j2 = svc2.tidy.job(svc2.reader(), 1)
    assert st[src] == "failed", (j2["state"], j2["error"], st[src])
    assert (root / src).read_bytes() == b"edited by the owner" and (root / dest).is_file()   # both kept
    svc2.tidy.stop_soon()


def test_a_restart_without_the_write_warning_waits_for_the_owner(tmp_path, monkeypatch):
    s = lib_settings(tmp_path)
    root = storage.library_dir(s)
    messy_top(root)
    svc, client = make(s)
    real = tidy.Tidy.move_one

    def then_shut_down(self, *a):
        self._shutdown.set()                                     # the server stops after this photo
        return real(self, *a)
    monkeypatch.setattr(tidy.Tidy, "move_one", then_shut_down)
    assert start(client).status_code == 200
    svc.tidy.wait(30)
    monkeypatch.setattr(tidy.Tidy, "move_one", real)
    with svc.writer() as w:
        w.execute("DELETE FROM write_acks")                      # e.g. the warning got a new version
    svc2, _ = make(s)
    svc2.tidy.resume_all()
    j = svc2.tidy.job(svc2.reader(), 1)
    assert j["state"] == "stopped" and "Continue the move" in j["error"]
    assert svc2.tidy.running() is None


def test_an_acceptance_of_the_old_write_warning_must_be_given_again(lib):
    # v1 of the warning didn't say a move deletes originals: an owner who accepted only v1 is asked again
    svc, client, root, files = lib
    t = svc.uploads.target(1)
    with svc.writer() as w:
        w.execute("INSERT INTO write_acks (target, version, accepted_at) VALUES (?, 1, '2026-12-01T00:00:00')",
                  (t.key,))
    o = client.get("/web/api/admin/storages/1/tidy", headers=ADMIN).json()
    assert not o["accepted"] and o["warning"]["version"] == uploads.WRITE_WARNING_VERSION
    r = start(client, warning={"accept": True, "version": 1})
    assert r.status_code == 409 and r.json()["needs_ack"]
    assert (root / "IMG_0001.JPG").is_file() and q(svc, "SELECT count(*) FROM tidy_jobs") == [(0,)]
    assert start(client).status_code == 200                          # the current one, accepted
    svc.tidy.wait(30)
    assert q(svc, "SELECT version FROM write_acks") == [(uploads.WRITE_WARNING_VERSION,)]


def test_stop_in_another_storages_box_leaves_the_move_running(lib, monkeypatch):
    svc, client, root, files = lib
    gate = threading.Event()
    real = tidy.Tidy.move_one

    def held(self, job, store, f):
        gate.wait(20)
        return real(self, job, store, f)
    monkeypatch.setattr(tidy.Tidy, "move_one", held)
    assert start(client).status_code == 200
    client.post("/web/api/admin/storages/2/tidy/stop", headers=ADMIN)
    assert not svc.tidy._stop.is_set() and svc.tidy.running() == 1
    gate.set()
    svc.tidy.wait(30)
    assert svc.tidy.job(svc.reader(), 1)["state"] == "done"
