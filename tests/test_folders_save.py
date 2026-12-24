"""Folders & cameras: Save always answers (never stuck behind a slow listing of a big storage), photos moved inside a
storage count once and keep their results (photosync.settle_moves), and the top of a storage isn't a camera of its
own until the owner picks one (pipeline.main_waits). Made-up photos in a fake storage only."""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import photosync, pipeline
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service
from chforecast.sources import top_keys
from tests.conftest import FakeClassifier, FakeDetector
from tests.conftest import FakeSource as _Fake

ADMIN = {"X-API-Token": "test-token"}
T0 = datetime(2026, 10, 3, 6, 0)
URL = "/web/api/admin/folders"


def make(tmp_path, src):
    s = Settings(data_dir=tmp_path / "data", source="local:" + str(tmp_path / "photos"), tz="America/Denver",
                 weather_enabled=False, api_token="test-token")
    svc = Service(s, detector=FakeDetector(), classifier=FakeClassifier(), source=src)
    return svc, TestClient(create_app(svc))


def q(svc, sql, *a):
    return [tuple(r) for r in svc.reader().execute(sql, a)]


def card(client, sid=1):
    st = {s["id"]: s for s in client.get(URL, headers=ADMIN).json()["storages"]}[sid]
    return st, {f["folder"]: f for f in st["folders"]}


class FakeSource(_Fake):
    """With its top level, as the card looks at it (one listing, nothing deeper)."""
    def top(self):
        tops = {p.split("/", 1)[0] for p in self.files}
        return top_keys((n, any(p.startswith(n + "/") for p in self.files)) for n in tops)


def pick_top(svc, camera=None):
    with svc.writer() as con:
        con.execute("INSERT INTO folder_cameras (source_id, folder, camera, read) VALUES (1, '/', ?, 1)", (camera,))


def files(src, prefix, n, color=(90, 120, 60)):
    for i in range(n):
        src.add(f"{prefix}IMG_{i:04d}.JPG", T0 + timedelta(minutes=7 * i), color=color)


def move(src, old_prefix, new_prefix):
    for p in [p for p in src.files if p.startswith(old_prefix)]:
        src.files[new_prefix + p[len(old_prefix):]] = src.files.pop(p)


# --------------------------------------------------------------------------- Save always answers
class SlowSource(FakeSource):
    """A big remote storage: its full listing takes a while."""
    def __init__(self):
        super().__init__()
        self.listing, self.go = threading.Event(), threading.Event()

    def list(self):
        self.listing.set()
        self.go.wait(20)
        return super().list()


def test_save_doesnt_wait_for_a_slow_listing(tmp_path):
    # the bug: a poll held the lock through the whole listing of the storage, so Save hung (its button disabled,
    # no toast) for as long as the listing took
    src = SlowSource()
    src.go.set()
    files(src, "creek/", 3)
    files(src, "ridge/", 2, color=(10, 20, 30))
    svc, client = make(tmp_path, src)
    svc.poll_once()
    svc.work_once()
    src.go.clear()
    src.listing.clear()
    poll = threading.Thread(target=svc.poll_once)
    poll.start()
    try:
        assert src.listing.wait(5)                                   # the poll is listing the storage now
        t = time.monotonic()
        r = client.post(URL, headers=ADMIN, json={"folders": [{"storage": 1, "folder": "creek", "camera": "ridge"}]})
        assert r.status_code == 200, r.text
        assert time.monotonic() - t < 5 and r.json()["moved"] == 3
    finally:
        src.go.set()
        poll.join(20)
    assert q(svc, "SELECT camera, count(*) FROM photos GROUP BY camera") == [("ridge", 5)]


def test_save_says_so_when_it_cant_start(tmp_path, monkeypatch):
    src = FakeSource()
    files(src, "creek/", 2)
    svc, client = make(tmp_path, src)
    svc.poll_once()
    monkeypatch.setattr(Service, "SAVE_WAIT", 0.2)
    with svc._source_lock:                                           # a sync or a source change running
        r = client.post(URL, headers=ADMIN, json={"folders": [{"storage": 1, "folder": "creek", "new_name": "Back forty"}]})
    assert r.status_code == 503 and r.json()["detail"].startswith("Not saved:")
    assert "Save changes again" in r.json()["detail"]
    assert q(svc, "SELECT count(*) FROM cameras WHERE name = 'Back forty'") == [(0,)]


# --------------------------------------------------------------------------- photos moved inside the storage
@pytest.fixture
def moved_top(tmp_path):
    """The date folders at the top were read as the camera 'Ridge stand'; then the owner moved them into a
    camera folder 'creek' on the same storage."""
    src = FakeSource()
    files(src, "10-03-2026/", 6)
    files(src, "ridge/", 2, color=(10, 20, 30))
    svc, client = make(tmp_path, src)
    with svc.writer() as con:
        pipeline.ensure_camera(con, "stand", svc.settings)
        con.execute("UPDATE cameras SET name = 'Ridge stand' WHERE camera = 'stand'")
    pick_top(svc, "stand")
    svc.poll_once()
    svc.work_once()
    assert q(svc, "SELECT camera, count(*) FROM photos GROUP BY camera") == [("ridge", 2), ("stand", 6)]
    return svc, client, src


def results(svc):
    return sorted(q(svc, "SELECT p.photo_id, p.camera, s.label FROM sightings s JOIN photos p USING (photo_id)"))


def test_moved_photos_keep_their_results_and_count_once(moved_top):
    svc, client, src = moved_top
    before = results(svc)
    ids = q(svc, "SELECT photo_id FROM photos WHERE path LIKE '10-03-2026/%' ORDER BY path")
    move(src, "10-03-2026/", "creek/10-03-2026/")
    svc.poll_once()
    assert q(svc, "SELECT count(*) FROM photos") == [(8,)]                       # once, not twice
    assert q(svc, "SELECT photo_id FROM photos WHERE path LIKE 'creek/%' ORDER BY path") == ids   # the same records
    assert q(svc, "SELECT count(*) FROM photos WHERE status != 'done'") == [(0,)]   # nothing checked again
    after = results(svc)
    assert [(p, lab) for p, _, lab in after] == [(p, lab) for p, _, lab in before]
    assert {c for _, c, _ in after if (c != "ridge")} == {"creek"}               # read as their new folder's camera
    st, f = card(client)
    assert "/" not in f                                                      # no "top folder" row any more
    assert f["creek"]["photos"] == 6 and st["photos"] == 8
    assert q(svc, "PRAGMA foreign_key_check") == []


def test_a_server_that_read_the_moved_photos_twice_is_merged(moved_top, monkeypatch):
    """The user's case: the moved photos were read again at their new place, so every one counted twice. The old
    records (not in the storage any more) and the new ones become one; Teach labels stay; no file is touched."""
    svc, client, src = moved_top
    move(src, "10-03-2026/", "creek/10-03-2026/")
    with monkeypatch.context() as m:                                # what the server did before the fix
        m.setattr(photosync, "settle_moves", lambda *a, **k: 0)
        m.setattr(pipeline, "same_content", lambda *a, **k: None)   # nor knew a copy by its content
        svc.poll_once()
        svc.work_once()
    assert q(svc, "SELECT count(*) FROM photos") == [(14,)]
    st, f = card(client)
    assert st["photos"] == 14 and "/" not in f                    # the top has no photos now: no row
    old = q(svc, "SELECT photo_id FROM photos WHERE path = '10-03-2026/IMG_0001.JPG'")[0][0]
    new = q(svc, "SELECT photo_id FROM photos WHERE path = 'creek/10-03-2026/IMG_0002.JPG'")[0][0]
    with svc.writer() as con:                                       # taught on an old record and on a new one
        for pid, label in ((old, "buck"), (new, "doe")):
            det = con.execute("SELECT det_id FROM detections WHERE photo_id = ?", (pid,)).fetchone()[0]
            con.execute("INSERT INTO user_labels (det_id, photo_id, label, vec, labeled_at) VALUES (?, ?, ?, ?, 't')",
                        (det, pid, label, b"\0" * 8))
    snapshot = dict(src.files)
    svc.poll_once()
    assert src.files == snapshot                                    # the storage is never changed
    assert q(svc, "SELECT count(*) FROM photos") == [(8,)]
    assert q(svc, "SELECT count(*) FROM photos WHERE path LIKE '10-03-2026/%'") == [(0,)]
    assert q(svc, "SELECT count(*) FROM photos WHERE status = 'done'") == [(8,)]
    assert q(svc, "SELECT count(*) FROM sightings") == [(8,)]
    labels = dict(q(svc, "SELECT l.label, p.path FROM user_labels l JOIN photos p USING (photo_id)"))
    assert labels == {"buck": "creek/10-03-2026/IMG_0001.JPG", "doe": "creek/10-03-2026/IMG_0002.JPG"}
    assert q(svc, "SELECT photo_id FROM photos WHERE path = 'creek/10-03-2026/IMG_0001.JPG'") == [(old,)]
    assert q(svc, "SELECT photo_id FROM photos WHERE path = 'creek/10-03-2026/IMG_0002.JPG'") == [(new,)]
    st, f = card(client)
    assert st["photos"] == 8 and f["creek"]["photos"] == 6
    assert q(svc, "PRAGMA foreign_key_check") == []
    svc.poll_once()                                                 # and again: nothing changes
    assert q(svc, "SELECT count(*) FROM photos") == [(8,)]


def test_look_alike_photos_are_never_taken_for_each_other(tmp_path):
    # the same file name and size twice (cards often restart at IMG_0001): only the one at the same place in its
    # folder is taken for the moved one, else the one with the same content; with no way to tell, nothing is merged
    src = FakeSource()
    files(src, "creek/a/", 1)
    src.add("creek/b/IMG_0000.JPG", T0 + timedelta(days=1))          # the same size, another photo
    svc, client = make(tmp_path, src)
    svc.poll_once()
    svc.work_once()
    a, b = (q(svc, "SELECT photo_id FROM photos WHERE path = ?", f"creek/{x}/IMG_0000.JPG")[0][0] for x in "ab")
    move(src, "creek/", "ridge/")                                    # a renamed camera folder
    svc.poll_once()
    assert q(svc, "SELECT photo_id, path FROM photos ORDER BY path") == [(a, "ridge/a/IMG_0000.JPG"),
                                                                       (b, "ridge/b/IMG_0000.JPG")]
    src.files["ridge/c/IMG_0000.JPG"] = src.files.pop("ridge/a/IMG_0000.JPG")
    src.files["ridge/d/IMG_0000.JPG"] = src.files.pop("ridge/b/IMG_0000.JPG")
    svc.poll_once()                                                 # the place can't tell: their content does
    assert q(svc, "SELECT photo_id, path FROM photos ORDER BY path") == [(a, "ridge/c/IMG_0000.JPG"),
                                                                       (b, "ridge/d/IMG_0000.JPG")]
    assert q(svc, "SELECT count(*) FROM photos WHERE status = 'queued'") == [(0,)]
    with svc.writer() as con:                                       # and with no hashes (read by an older server)
        con.execute("DELETE FROM photo_hashes")
    src.files["ridge/e/IMG_0000.JPG"] = src.files.pop("ridge/c/IMG_0000.JPG")
    src.files["ridge/f/IMG_0000.JPG"] = src.files.pop("ridge/d/IMG_0000.JPG")
    svc.poll_once()                                                 # no way to tell which is which: read as new
    assert q(svc, "SELECT count(*) FROM photos WHERE status = 'queued'") == [(2,)]


def test_sync_keeps_the_results_of_moved_photos(moved_top):
    svc, client, src = moved_top
    move(src, "10-03-2026/", "creek/10-03-2026/")
    svc.photo_check.start(svc, prebuild=False, background=False)
    svc.photo_check.sync(svc, background=False)
    st = svc.photo_check.status(details=True)
    assert st["state"] == "synced" and st["sync"]["removed"] == 0 and st["sync"]["queued"] == 0
    assert q(svc, "SELECT count(*) FROM photos WHERE path LIKE 'creek/%' AND status = 'done'") == [(6,)]


# --------------------------------------------------------------------------- the top of a storage
def test_loose_photos_at_the_top_wait_for_a_camera(tmp_path):
    src = FakeSource()
    files(src, "", 3)                                               # loose at the top
    files(src, "creek/", 2, color=(10, 20, 30))
    svc, client = make(tmp_path, src)
    svc.poll_once()
    assert q(svc, "SELECT DISTINCT camera FROM photos") == [("creek",)]
    assert q(svc, "SELECT camera FROM cameras") == [("creek",)]       # no camera made up from the top
    _, f = card(client)
    top = f["/"]
    assert top["waiting"] and top["name"] == "Loose photos at the top" and top["camera"] is None
    assert not top["read"] and not top["camera_exists"]
    r = client.post(URL, headers=ADMIN, json={"folders": [{"storage": 1, "folder": "/", "read": True}]})
    assert r.status_code == 409 and "pick the camera" in r.json()["detail"]
    assert q(svc, "SELECT count(*) FROM cameras") == [(1,)]
    r = client.post(URL, headers=ADMIN, json={"folders": [{"storage": 1, "folder": "/", "read": True,
                                                           "camera": "creek"}]})
    assert r.status_code == 200, r.text
    svc.poll_once()
    assert q(svc, "SELECT camera, count(*) FROM photos GROUP BY camera") == [("creek", 5)]
    _, f = card(client)
    assert not f["/"]["waiting"] and f["/"]["camera"] == "creek" and f["/"]["read"]
    svc.photo_check.start(svc, prebuild=False, background=False)  # a Sync keeps the owner's pick
    svc.photo_check.sync(svc, background=False)
    assert q(svc, "SELECT folder, camera FROM folder_cameras WHERE folder = '/'") == [("/", "creek")]


def test_loose_photos_at_the_top_can_be_left_unread(tmp_path):
    src = FakeSource()
    files(src, "", 2)
    files(src, "creek/", 1, color=(10, 20, 30))
    svc, client = make(tmp_path, src)
    svc.poll_once()
    r = client.post(URL, headers=ADMIN, json={"folders": [{"storage": 1, "folder": "/", "read": False}]})
    assert r.status_code == 200, r.text
    svc.poll_once()
    assert q(svc, "SELECT DISTINCT camera FROM photos") == [("creek",)] and q(svc, "SELECT count(*) FROM cameras") == [(1,)]
    _, f = card(client)
    assert not f["/"]["read"] and not f["/"]["waiting"]


def test_a_sync_makes_up_no_camera_for_the_top(tmp_path):
    src = FakeSource()
    files(src, "10-03-2026/", 2)
    files(src, "creek/", 1, color=(10, 20, 30))
    svc, client = make(tmp_path, src)
    svc.poll_once()
    svc.photo_check.start(svc, prebuild=False, background=False)
    svc.photo_check.sync(svc, background=False)
    assert q(svc, "SELECT camera FROM cameras") == [("creek",)]
    assert q(svc, "SELECT count(*) FROM photos") == [(1,)]


def test_a_top_read_before_keeps_being_read(tmp_path):
    """A server from before this rule read the top as "Main camera" with no pick: it stays as it was."""
    src = FakeSource()
    files(src, "creek/", 1, color=(10, 20, 30))
    svc, client = make(tmp_path, src)
    with svc.writer() as con:
        pipeline.ensure_camera(con, "main", svc.settings)
        con.execute("INSERT INTO photos (source_id, path, size, status, camera, queued_at) VALUES "
                    "(1, '10-02-2026/IMG_9000.JPG', 5, 'done', 'main', '2026-10-02T00:00:00')")
    src.add("10-02-2026/IMG_9000.JPG", T0)
    src.files["10-02-2026/IMG_9000.JPG"] = b"x" * 5
    files(src, "10-03-2026/", 2)
    svc.poll_once()
    assert q(svc, "SELECT camera, count(*) FROM photos GROUP BY camera") == [("creek", 1), ("main", 3)]
    _, f = card(client)
    assert not f["/"]["waiting"] and f["/"]["camera"] == "main" and f["/"]["read"]


def test_a_top_given_to_a_camera_stays_given(moved_top):
    svc, client, src = moved_top
    files(src, "10-04-2026/", 1, color=(5, 5, 5))
    svc.poll_once()
    assert q(svc, "SELECT camera FROM photos WHERE path LIKE '10-04-2026/%'") == [("stand",)]


# --------------------------------------------------------------------------- the card (folders.js)
@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_card_words_for_the_top_and_the_save_button():
    from chforecast.web import WEB_DIR
    ov = {"cameras": [{"camera": "creek", "name": "Creek"}],
          "storages": [{"id": 1, "folders": [
              {"folder": "/", "place": "SFTP › top folder", "photos": 0, "read": False, "camera": None,
               "camera_exists": False, "waiting": True, "new_camera_name": "Main camera"},
              {"folder": "creek", "place": "SFTP › creek", "photos": 4, "read": True, "camera": "creek",
               "camera_exists": True, "new_camera_name": "Creek"}]}]}
    js = ("globalThis.window = globalThis; require(%s); const F = window.chfFolders, ov = %s;"
          "const a = F.initial(ov), b = JSON.parse(JSON.stringify(a)), c = JSON.parse(JSON.stringify(a));"
          "b['1|/'].read = true;"                                 # checked, no camera yet
          "c['1|/'].read = true; c['1|/'].cam = 'creek';"
          "console.log(JSON.stringify({start: a['1|/'], tick: F.changes(ov, a, b), tickSay: F.effects(ov, a, b),"
          " pick: F.changes(ov, a, c), pickSay: F.effects(ov, a, c), html: F.effectsHtml(F.effects(ov, a, c), 1),"
          " none: F.effectsHtml([], 0), labels: [F.saveLabel(0), F.saveLabel(1), F.saveLabel(3)]}))") % (
        json.dumps(str(WEB_DIR / "folders.js")), json.dumps(ov))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["start"]["cam"] == "?" and out["start"]["read"] is False
    assert out["tick"] == [] and "pick the camera" in " ".join(out["tickSay"])
    assert out["pick"] == [{"storage": 1, "folder": "/", "read": True, "camera": "creek", "new_name": None}]
    assert "SFTP › top folder → Creek" in " ".join(out["pickSay"])
    assert "Not saved yet" in out["html"] and "Not saved yet" not in out["none"]
    assert out["labels"] == ["Save changes", "Save 1 change", "Save 3 changes"]
