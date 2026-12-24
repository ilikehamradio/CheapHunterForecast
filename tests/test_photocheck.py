"""Settings → Advanced → "Sync photos with storage": the check (photocheck.py). The sync itself:
test_photosync.py."""
import json
import shutil
import subprocess
import threading
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import photocache, photocheck
from chforecast.api import create_app

ADMIN = {"X-API-Token": "test-token"}
T0 = datetime(2026, 11, 1, 6)
URL = "/web/api/admin/photos/check"


class Wrapped:
    """The test's FakeSource, with a hook in list() and a read counter."""
    def __init__(self, inner, on_list=None):
        self.inner, self.on_list, self.reads = inner, on_list, 0

    def describe(self):
        return "fake"

    def list(self):
        if self.on_list:
            self.on_list()
        return self.inner.list()

    def read(self, path):
        self.reads += 1
        return self.inner.read(path)


@pytest.fixture
def processed(service, source):
    for i in range(6):
        source.add(f"ridge/{i:02d}.jpg", T0 + timedelta(hours=i))
    service.poll_once()
    service.work_once()
    return service, source


def run(service, **kw):
    service.photo_check.start(service, background=False, **kw)
    return service.photo_check.status(details=True)


def test_all_found_empties_the_cache_and_lists_without_reading(processed):
    service, source = processed
    service.source = Wrapped(source)
    d = photocache.cache_dir(service.settings.data_dir)
    d.mkdir(exist_ok=True)
    (d / "stale.jpg").write_bytes(b"x")
    st = run(service, prebuild=False)
    assert st["state"] == "done" and (st["checked"], st["found"], st["missing"], st["changed"]) == (6, 6, 0, 0)
    assert service.source.reads == 0                       # a listing only: no photo downloaded
    assert not (d / "stale.jpg").exists()
    assert st["missing_paths"] == st["changed_paths"] == [] and st["finished_at"]


def test_missing_and_changed_size(processed):
    service, source = processed
    del source.files["ridge/01.jpg"]
    source.files["ridge/02.jpg"] += b"more"
    st = run(service, prebuild=False)
    assert (st["checked"], st["found"], st["missing"], st["changed"]) == (6, 4, 1, 1)
    assert st["missing_paths"] == ["ridge/01.jpg"] and st["changed_paths"] == ["ridge/02.jpg"]


def test_source_unreachable(processed):
    service, source = processed

    def down():
        raise RuntimeError("couldn't list the photos: the server didn't answer")
    service.source = Wrapped(source, on_list=down)
    st = run(service)
    assert st["state"] == "failed" and st["error"] == "couldn't list the photos: the server didn't answer"
    assert st["checked"] == 0


def test_prebuild_makes_a_few_thumbnails_throttled(processed, monkeypatch):
    service, source = processed
    slept = []
    service.photo_check = photocheck.Checker(sleep=slept.append)
    monkeypatch.setattr(photocheck, "PREBUILD_MAX", 4)
    with service.writer() as c:
        c.execute("UPDATE sightings SET label = 'buck' WHERE photo_id = (SELECT min(photo_id) FROM photos)")
    st = run(service)
    assert st["state"] == "done" and st["thumbs_total"] == st["thumbs_done"] == 4
    assert len(list(photocache.cache_dir(service.settings.data_dir).glob("*.jpg"))) == 4
    assert len(slept) == 4 and all(0 < x < 1 for x in slept)           # size / THROTTLE_BYTES_PER_S
    # the newest buck first, then the newest of anything
    con = service.reader()
    pids = photocheck.first_shown(con, {r[0] for r in con.execute("SELECT photo_id FROM photos")}, 4)
    newest = [r[0] for r in con.execute("SELECT photo_id FROM sightings ORDER BY ts DESC")]
    buck = con.execute("SELECT photo_id FROM sightings WHERE label = 'buck'").fetchone()[0]
    assert pids == [buck] + [p for p in newest if p != buck][:3]
    # the prebuilt thumbnail is the one the page then serves, without reading the source again
    service.source = Wrapped(source)
    client = TestClient(create_app(service))
    assert client.get(f"/web/api/photos/{buck}/thumb", headers=ADMIN).status_code == 200
    assert service.source.reads == 0


def test_progress_states_and_cancel(processed):
    service, source = processed
    seen, go, listing = [], threading.Event(), threading.Event()

    def hold():
        seen.append(service.photo_check.status()["state"])
        listing.set()
        go.wait(5)
    service.source = Wrapped(source, on_list=hold)
    assert service.photo_check.status()["state"] == "idle"
    st = service.photo_check.start(service)
    assert st["state"] == "listing" and st["running"]
    assert listing.wait(5)
    with pytest.raises(photocheck.Busy):                   # one run at a time
        service.photo_check.start(service)
    assert service.photo_check.cancel() is True
    go.set()
    service.photo_check.join(5)
    st = service.photo_check.status()
    assert seen == ["listing"] and st["state"] == "cancelled" and not st["running"]
    assert service.photo_check.cancel() is False           # nothing to cancel


def test_states_in_order(processed, monkeypatch):
    service, source = processed
    states = []
    chk = service.photo_check = photocheck.Checker(sleep=lambda s: states.append(chk.status()["state"]))
    real = chk._set

    def spy(**kw):
        real(**kw)
        states.append(chk.status()["state"])
    monkeypatch.setattr(chk, "_set", spy)
    run(service)
    assert states[0] == "comparing" and "thumbnails" in states and chk.status()["state"] == "done"
    assert chk.status()["percent"] is None


def test_the_check_reports_into_the_job_list(processed):
    service, source = processed
    seen = []
    go = threading.Event()

    def hold():
        seen.append(service.jobs.list())
        go.wait(5)
    service.source = Wrapped(source, on_list=hold)
    service.photo_check.start(service, prebuild=False)
    for _ in range(100):
        if seen:
            break
        threading.Event().wait(0.02)
    client = TestClient(create_app(service))
    jobs = client.get("/api/v1/status", headers=ADMIN).json()["activity"]["jobs"]
    assert [(j["kind"], j["label"], j["total"], j["cancel"]) for j in jobs] == [
        ("linkcheck", "Checking storage", None, photocheck.CANCEL)]
    go.set()
    service.photo_check.join(5)
    assert service.jobs.list() == []                       # gone when it ends


def test_routes_auth_and_status(processed):
    service, _ = processed
    client = TestClient(create_app(service))
    key = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast", "activity"]})
    share = {"Authorization": "Bearer " + key.json()["token"]}
    for method, url in (("GET", URL), ("POST", URL), ("POST", URL + "/cancel")):
        assert client.request(method, url, json={}).status_code == 401
        assert client.request(method, url, json={}, headers={"X-API-Token": "wrong"}).status_code == 401
        assert client.request(method, url, json={}, headers=share).status_code == 403
    assert client.get(URL, headers=ADMIN).json()["state"] == "idle"
    r = client.post(URL, headers=ADMIN, json={"prebuild": False})
    assert r.status_code == 202
    service.photo_check.join(5)
    st = client.get(URL, headers=ADMIN).json()
    assert st["state"] == "done" and st["found"] == 6 and "missing_paths" in st
    lc = client.get("/api/v1/status", headers=ADMIN).json()["activity"]["linkcheck"]
    assert lc["state"] == "done" and "missing_paths" not in lc        # counts only in the status
    assert client.post(URL + "/cancel", headers=ADMIN, json={}).json() == {"cancelled": False}


def test_a_second_start_is_refused_over_http(processed):
    service, source = processed
    go = threading.Event()
    service.source = Wrapped(source, on_list=lambda: go.wait(5))
    client = TestClient(create_app(service))
    assert client.post(URL, headers=ADMIN, json={}).status_code == 202
    assert client.post(URL, headers=ADMIN, json={}).status_code == 409
    assert client.post(URL + "/cancel", headers=ADMIN, json={}).json() == {"cancelled": True}
    go.set()
    service.photo_check.join(5)
    assert client.get(URL, headers=ADMIN).json()["state"] == "cancelled"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_card_words():
    from chforecast.web import WEB_DIR
    base = {"total": 18840, "checked": 18840, "found": 18840, "missing": 0, "changed": 0, "thumbs_total": 0,
            "thumbs_done": 0, "error": None, "percent": None, "in_storage": 18840, "new": 0, "sync": None}
    states = {"done": {**base, "state": "done"}, "pre": {**base, "state": "done", "thumbs_done": 48},
              "some": {**base, "state": "done", "found": 18838, "missing": 1, "changed": 1},
              "cancelled": {**base, "state": "cancelled", "checked": 500},
              "cancelled0": {**base, "state": "cancelled", "checked": 0},
              "failed": {**base, "state": "failed", "error": "the server didn't answer"},
              "listing": {**base, "state": "listing"},
              "comparing": {**base, "state": "comparing", "checked": 1000, "percent": 5},
              "idle": {**base, "state": "idle"},
              "syncing": {**base, "state": "syncing"},
              "synced": {**base, "state": "synced", "sync": {"removed": 2, "queued": 5, "moved": 0,
                                                             "cameras_added": [], "cameras_removed": ["x"]}}}
    act = {"phase": "idle", "counts": {"done": 1, "waiting": 0, "failed": 0, "duplicates": 0}, "last_check": None,
           "last_check_ago_s": None, "next_check_in_s": None, "checking": False, "last_pass": None, "error": None}
    js = ("globalThis.window = globalThis; require(%s); const A = window.chfActivity, S = %s, act = %s;"
          "console.log(JSON.stringify(Object.fromEntries(Object.entries(S).map(([k, c]) => [k, "
          "{sum: A.checkSummary(c), line: A.checkLine(c), html: A.html({...act, linkcheck: c}, 'x')}]))))"
          % (json.dumps(str(WEB_DIR / "activity.js")), json.dumps(states), json.dumps(act)))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["done"]["sum"] == ("Storage checked. 18,840 photos in storage: 18,840 already here, 0 new, 0 changed size"
                                  " · 0 here but no longer in storage")
    assert out["pre"]["sum"].endswith(" · 48 thumbnails made ahead")
    assert out["some"]["sum"] == ("Storage checked. 18,840 photos in storage: 18,838 already here, 0 new, 1 changed size"
                                  " · 1 here but no longer in storage")
    assert out["cancelled"]["sum"] == "Cancelled. 500 of 18,840 photos checked. Nothing was changed."
    assert out["cancelled0"]["sum"] == "Cancelled. No photos were checked."
    assert out["failed"]["sum"] == "Couldn’t finish: the server didn't answer"
    assert out["listing"]["sum"] == "" and "no photo is downloaded" in out["listing"]["line"]
    assert out["comparing"]["line"] == "Checking storage: 1,000 of 18,840 photos"
    assert out["idle"]["sum"] == "" and out["syncing"]["sum"] == ""
    assert out["syncing"]["line"] == "Syncing photos with storage…"
    assert out["synced"]["sum"] == ("Synced: 2 removed, 5 added to be checked for animals, 0 moved to another camera"
                                    " · 1 camera with no photos left removed")


def test_card_is_wired_into_its_advanced_card():
    from chforecast.web import WEB_DIR
    app = (WEB_DIR / "app.js").read_text()
    assert "Sync photos with storage</button>" in app and "Rebuild thumbnails" not in app
    assert 'api("web/api/admin/photos/sync"' in app and ">Sync now</button>" in app
    assert 'api("web/api/admin/photos/check"' in app and photocheck.CANCEL.startswith("web/api/admin/photos/check")
    assert "data-jobcancel" in app
    assert '$("synccard").innerHTML = checkSection(' in app and "bindCheck();" in app
    assert "<details><summary>" in app and "esc(p)" in app                # the missing paths, escaped
