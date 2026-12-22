"""Settings → Photos → Photo source → "Sync photos with storage": the check's preview, then the sync
(photocheck.Checker.sync, photosync.apply)."""
import json
import shutil
import subprocess
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import access, photocheck, photosync, pipeline
from chforecast.api import create_app

ADMIN = {"X-API-Token": "test-token"}
T0 = datetime(2026, 11, 1, 6)
URL = "/web/api/admin/photos"


@pytest.fixture
def processed(service, source):
    for i in range(6):
        source.add(f"ridge/{i:02d}.jpg", T0 + timedelta(hours=i))
    for i in range(3):
        source.add(f"creek/{i:02d}.jpg", T0 + timedelta(days=1, hours=i))
    service.poll_once()
    service.work_once()
    return service, source


def check(service):
    service.photo_check.start(service, prebuild=False, background=False)
    return service.photo_check.status(details=True)


def sync(service, **kw):
    service.photo_check.sync(service, background=False, **kw)
    return service.photo_check.status(details=True)


def q(service, sql, *args):
    return service.reader().execute(sql, args).fetchall()


def counts(service):
    return {t: q(service, f"SELECT count(*) FROM {t}")[0][0] for t in ("photos", "detections", "sightings", "visits")}


def test_nothing_changed_syncs_to_nothing(processed):
    service, _ = processed
    before = counts(service)
    st = check(service)
    assert st["state"] == "done" and st["can_sync"] and (st["in_storage"], st["found"], st["new"]) == (9, 9, 0)
    assert [(f["folder"], f["files"], f["found"], f["camera"]) for f in st["folders"]] == [
        ("creek", 3, 3, "creek"), ("ridge", 6, 6, "ridge")]
    assert {c["camera"]: c["photos"] for c in st["cameras"]} == {"creek": 3, "ridge": 6}
    st = sync(service)
    assert st["state"] == "synced" and st["sync"] == {"removed": 0, "queued": 0, "moved": 0, "cameras_added": [],
                                                       "cameras_removed": []}
    assert counts(service) == before and not st["can_sync"]          # a new sync needs a new check
    with pytest.raises(photocheck.NotReady):
        service.photo_check.sync(service, background=False)


def test_lost_storage_replaced_by_another_with_other_folders(processed, source):
    """The old storage is gone; other photos (other file names: not the same photos moved) are on a new one,
    under other folder names."""
    service, _ = processed
    with service.writer() as con:
        con.execute("UPDATE cameras SET name = 'Ridge stand', lat = 1.5, lon = 2.5 WHERE camera = 'ridge'")
    source.files.clear()
    for i in range(4):
        source.add(f"RidgeCam/r{i:02d}.jpg", T0 + timedelta(hours=i))
    source.add("CreekCam/c00.jpg", T0 + timedelta(days=1))
    st = check(service)
    assert (st["found"], st["missing"], st["new"]) == (0, 9, 5)
    assert [f["camera"] for f in st["folders"]] == ["CreekCam", "RidgeCam"]       # new cameras unless picked
    with pytest.raises(photosync.SyncError):                  # none of them left: needs the explicit yes
        photosync.apply(service.reader(), service.settings, dict.fromkeys(source.files, 1), "9999")
    st = sync(service, mapping={"RidgeCam": "ridge", "CreekCam": photosync.NEW})
    assert st["state"] == "done" and "none of the 9 photos" in st["error"]            # refused, preview kept
    assert counts(service)["photos"] == 9
    st = sync(service, mapping={"RidgeCam": "ridge", "CreekCam": photosync.NEW}, remove_all=True)
    assert st["state"] == "synced"
    assert st["sync"] == {"removed": 9, "queued": 5, "moved": 0, "cameras_added": ["CreekCam"],
                          "cameras_removed": ["creek"]}
    assert counts(service) == {"photos": 5, "detections": 0, "sightings": 0, "visits": 0}
    assert dict(q(service, "SELECT folder, camera FROM folder_cameras")) == {"RidgeCam": "ridge"}
    assert dict(q(service, "SELECT path, camera FROM photos WHERE path LIKE 'Ridge%' ORDER BY path LIMIT 1")) == {
        "RidgeCam/r00.jpg": "ridge"}
    ridge = q(service, "SELECT name, lat, lon FROM cameras WHERE camera = 'ridge'")[0]
    assert tuple(ridge) == ("Ridge stand", 1.5, 2.5)                    # the camera's settings stay
    service.work_once()
    assert dict(q(service, "SELECT camera, count(*) FROM sightings GROUP BY camera")) == {"CreekCam": 1, "ridge": 4}
    source.add("RidgeCam/09.jpg", T0 + timedelta(hours=9))               # new photos there land on the camera too
    service.poll_once()
    assert q(service, "SELECT camera FROM photos WHERE path = 'RidgeCam/09.jpg'")[0][0] == "ridge"


def test_some_photos_gone(processed, source):
    service, _ = processed
    with service.writer() as con:
        con.execute("INSERT INTO uploaded_files (target, sha256, path, size, uploaded_at) VALUES ('library', 'abc', 'ridge/01.jpg', 1, '2026-01-01')")
    del source.files["ridge/01.jpg"]
    del source.files["creek/02.jpg"]
    source.files["ridge/03.jpg"] += b"more"
    source.add("ridge/07.jpg", T0 + timedelta(hours=7))
    st = check(service)
    assert (st["checked"], st["found"], st["missing"], st["changed"], st["new"]) == (9, 6, 2, 1, 1)
    st = sync(service)
    assert st["sync"]["removed"] == 2 and st["sync"]["queued"] == 2 and not st["sync"]["cameras_removed"]
    paths = {r[0] for r in q(service, "SELECT path FROM photos")}
    assert "ridge/01.jpg" not in paths and "creek/02.jpg" not in paths and "ridge/07.jpg" in paths
    assert q(service, "SELECT count(*) FROM uploaded_files")[0][0] == 0          # can be uploaded again
    assert q(service, "SELECT count(*) FROM visits WHERE best_photo_id NOT IN (SELECT photo_id FROM photos)")[0][0] == 0
    service.work_once()
    assert q(service, "SELECT count(*) FROM sightings")[0][0] == 8
    assert q(service, "SELECT count(*) FROM photos WHERE status != 'done'")[0][0] == 0


def test_a_photo_queued_after_the_check_stays(processed, source):
    service, _ = processed
    del source.files["ridge/00.jpg"]
    check(service)
    with service.writer() as con:                      # an upload after the listing was made
        con.execute("INSERT INTO photos (path, size, status, camera, queued_at) VALUES "
                    "('ridge/new.jpg', 9, 'queued', 'ridge', '9999-01-01T00:00:00')")
    st = sync(service)
    assert st["sync"]["removed"] == 1
    assert q(service, "SELECT count(*) FROM photos WHERE path = 'ridge/new.jpg'")[0][0] == 1


def test_a_folder_moved_to_another_camera_keeps_its_results(processed):
    service, _ = processed
    with service.writer() as con:
        con.execute("INSERT INTO properties (property_id, name, created_at) VALUES (2, 'Lease', '2026-01-01')")
        con.execute("UPDATE cameras SET offset_hours = 1, property_id = 2 WHERE camera = 'ridge'")
    before = dict(q(service, "SELECT photo_id, processed_at FROM photos WHERE camera = 'creek'"))
    ts = dict(q(service, "SELECT photo_id, ts FROM photos WHERE camera = 'creek'"))
    check(service)
    st = sync(service, mapping={"creek": "ridge"})
    assert st["sync"]["moved"] == 3 and st["sync"]["queued"] == 0 and st["sync"]["cameras_removed"] == ["creek"]
    assert dict(q(service, "SELECT photo_id, processed_at FROM photos WHERE path LIKE 'creek/%'")) == before
    assert {r[0] for r in q(service, "SELECT camera FROM sightings")} == {"ridge"}
    moved_ts = dict(q(service, "SELECT photo_id, ts FROM photos WHERE path LIKE 'creek/%'"))
    assert moved_ts != ts                                           # worked out again with the ridge's clock
    assert dict(q(service, "SELECT photo_id, ts FROM sightings WHERE photo_id IN (%s)" % ",".join(map(str, ts)))) \
        == moved_ts
    assert {r[0] for r in q(service, "SELECT property_id FROM visits")} == {2}
    assert dict(q(service, "SELECT folder, camera FROM folder_cameras")) == {"creek": "ridge"}
    st = check(service)                                         # the preview shows it as it is now
    assert {f["folder"]: f["camera"] for f in st["folders"]} == {"creek": "ridge", "ridge": "ridge"}


def test_picks_are_checked(processed):
    service, _ = processed
    before = counts(service)
    check(service)
    for mapping in ({"creek": "nope"}, {"elsewhere": "ridge"}):
        st = sync(service, mapping=mapping)
        assert st["state"] == "done" and st["error"] and st["can_sync"]
    assert counts(service) == before and not q(service, "SELECT * FROM folder_cameras")


def test_empty_storage_removes_all_only_when_asked_and_keeps_sd_card_cameras(processed, source):
    service, _ = processed
    with service.writer() as con:
        con.execute("INSERT INTO card_cameras VALUES ('k', 'creek', 'Card', '2026-01-01')")
        access.create(con, "Buddy", ["forecast"], "2026-01-01", cameras=["ridge", "creek"])
    source.files.clear()
    check(service)
    st = sync(service)
    assert st["state"] == "done" and st["error"] and counts(service)["photos"] == 9
    st = sync(service, remove_all=True)
    assert st["sync"]["removed"] == 9 and st["sync"]["cameras_removed"] == ["ridge"]
    assert counts(service) == {"photos": 0, "detections": 0, "sightings": 0, "visits": 0}
    assert [r[0] for r in q(service, "SELECT camera FROM cameras")] == ["creek"]
    assert json.loads(q(service, "SELECT cameras FROM share_keys")[0][0]) == ["creek"]


def test_no_sync_without_a_fresh_check_of_this_source(processed, source, monkeypatch):
    service, _ = processed
    with pytest.raises(photocheck.NotReady):
        service.photo_check.sync(service, background=False)

    def down():
        raise RuntimeError("the server didn't answer")
    monkeypatch.setattr(source, "list", down)
    assert check(service)["state"] == "failed"
    with pytest.raises(photocheck.NotReady):                     # a failed listing never removes anything
        service.photo_check.sync(service, background=False)
    monkeypatch.undo()
    assert check(service)["can_sync"]
    service.settings.source = "local:/elsewhere"
    with pytest.raises(photocheck.NotReady):                     # the photo source changed since
        service.photo_check.sync(service, background=False)
    service.settings.source = service.env_settings.source
    clock = service.photo_check._clock
    service.photo_check._clock = lambda: clock() + photocheck.SYNC_MAX_AGE_S + 1
    assert not service.photo_check.status()["can_sync"]
    with pytest.raises(photocheck.NotReady):                     # too old
        service.photo_check.sync(service, background=False)


def test_uploads_go_into_the_folder_given_to_the_camera(processed):
    service, _ = processed
    con = service.reader()
    assert pipeline.folder_for(con, "ridge") == "ridge"
    with service.writer() as c:
        c.execute("INSERT INTO folder_cameras (folder, camera) VALUES ('RidgeCam', 'ridge')")
    assert pipeline.folder_for(con, "ridge") == "RidgeCam"
    assert pipeline.camera_for("RidgeCam/2026/x.jpg", pipeline.folder_map(con)) == "ridge"
    assert pipeline.camera_for("ridge/x.jpg", pipeline.folder_map(con)) == "ridge"


def test_routes(processed, source):
    service, _ = processed
    client = TestClient(create_app(service))
    key = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast", "activity"]})
    share = {"Authorization": "Bearer " + key.json()["token"]}
    assert client.post(URL + "/sync", json={}).status_code == 401
    assert client.post(URL + "/sync", json={}, headers=share).status_code == 403
    r = client.post(URL + "/sync", headers=ADMIN, json={})
    assert r.status_code == 409 and "check the storage first" in r.json()["detail"]
    del source.files["ridge/00.jpg"]
    client.post(URL + "/check", headers=ADMIN, json={"prebuild": False})
    service.photo_check.join(5)
    d = client.get(URL + "/check", headers=ADMIN).json()
    assert d["can_sync"] and d["folders"] and d["cameras"]
    lc = client.get("/api/v1/status", headers=ADMIN).json()["activity"]["linkcheck"]
    assert "folders" not in lc and "cameras" not in lc and lc["can_sync"]     # counts only in the status
    r = client.post(URL + "/sync", headers=ADMIN, json={"cameras": {"creek": "ridge"}})
    assert r.status_code == 202
    service.photo_check.join(5)
    d = client.get(URL + "/check", headers=ADMIN).json()
    assert d["state"] == "synced" and d["sync"]["removed"] == 1 and d["sync"]["moved"] == 3


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_preview_words_follow_the_picks():
    from chforecast.web import WEB_DIR
    c = {"missing": 3, "new": 4, "changed": 1, "folders_more": 0,
         "folders": [{"folder": "RidgeCam", "camera": "RidgeCam", "cameras": {}},
                     {"folder": "creek", "camera": "creek", "cameras": {"creek": 5}}],
         "cameras": [{"camera": "ridge", "name": "Ridge <stand>", "sd_card": False},
                     {"camera": "creek", "name": "Creek", "sd_card": False},
                     {"camera": "old", "name": "Old", "sd_card": True}]}
    picks = {"default": {}, "ridge": {"RidgeCam": "ridge"}, "move": {"RidgeCam": "ridge", "creek": "ridge"}}
    js = ("globalThis.window = globalThis; require(%s); const S = window.chfSync, c = %s, P = %s;"
          "console.log(JSON.stringify(Object.fromEntries(Object.entries(P).map(([k, p]) => {"
          "const e = S.syncEffects(c, p); return [k, {...e, html: S.effectsHtml(e)}]; }))))"
          % (json.dumps(str(WEB_DIR / "sync.js")), json.dumps(c), json.dumps(picks)))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    d, r, m = out["default"], out["ridge"], out["move"]
    assert (d["removed"], d["queued"], d["moved"], d["added"], d["gone"]) == (3, 5, 0, ["RidgeCam"], ["Ridge <stand>"])
    assert "Ridge &lt;stand&gt;" in d["html"] and "<stand>" not in d["html"]       # names are escaped
    assert (r["added"], r["gone"]) == ([], [])                                     # the SD card's camera stays
    assert (m["moved"], m["gone"]) == (5, ["Creek"])
    nothing = {"removed": 0, "queued": 0, "moved": 0, "added": [], "gone": []}
    js = "globalThis.window = globalThis; require(%s); console.log(window.chfSync.effectsHtml(%s))" % (
        json.dumps(str(WEB_DIR / "sync.js")), json.dumps(nothing))
    assert "changes nothing" in subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout


def test_sync_js_loads_before_app_js():
    from chforecast.web import WEB_DIR
    page = (WEB_DIR / "index.html").read_text()
    assert page.index("static/sync.js") < page.index("static/app.js")
    assert "window.chfSync" in (WEB_DIR / "app.js").read_text()
