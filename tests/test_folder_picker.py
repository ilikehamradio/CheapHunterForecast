"""The folder picker: the camera preview, the "did you mean the folder inside?" check, the warning when the
source's folder changes, and moving the photos already known one folder up or down without processing them again
(reroot.py). Local folders only."""
import shutil
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from chforecast import admin_web, pipeline, reroot
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service
from chforecast.sources import Entry, LocalSource, camera_summary, root_relation, wrapper_folder

from .conftest import FakeClassifier, FakeDetector, jpeg

A = {"X-API-Token": "test-token"}


def E(*paths):
    return [Entry(p, 1) for p in paths]


# ---------------------------------------------------------------- the rules, on a listing
def test_camera_summary_follows_camera_of():
    cams = camera_summary(E("2026-10-03/a.jpg", "2026-10-04/b.jpg", "2026-10-04/c.jpg", "x.jpg",
                            "north_ridge/d.jpg"))
    assert cams == [{"id": "main", "name": "Main camera", "photos": 4, "date_folders": 2, "loose": 1},
                    {"id": "north_ridge", "name": "North Ridge", "photos": 1, "date_folders": 0, "loose": 0}]
    assert camera_summary([]) == []


def test_wrapper_folder_heuristic():
    # one folder holding date folders and a camera folder: two cameras inside, so "did you mean it?"
    w = wrapper_folder(E("Archive/2026-10-03/a.jpg", "Archive/2026-10-04/b.jpg", "Archive/creek/c.jpg"))
    assert w["folder"] == "Archive" and [c["id"] for c in w["cameras"]] == ["main", "creek"]
    # photos right in the chosen folder, or more than one folder: it isn't a wrapper
    assert wrapper_folder(E("x.jpg", "Archive/creek/c.jpg", "Archive/ridge/d.jpg")) is None
    assert wrapper_folder(E("creek/a.jpg", "ridge/b.jpg")) is None
    # one camera folder with its date folders: that's a camera, fine as it is
    assert wrapper_folder(E("creek/2026-10-03/a.jpg", "creek/2026-10-04/b.jpg")) is None
    assert wrapper_folder([]) is None


def test_root_relation():
    assert root_relation("local:/photos", "local:/photos/Archive") == ("strip", "Archive")
    assert root_relation("local:/photos/Archive/", "local:/photos") == ("add", "Archive")
    assert root_relation("rclone:nas:", "rclone:nas:share") == ("strip", "share")
    assert root_relation("rclone:nas:share/Archive", "rclone:nas:share") == ("add", "Archive")
    for old, new in (("local:/photos", "local:/photos"), ("local:/photos", "local:/photos/a/b"),
                     ("local:/photos", "local:/other"), ("rclone:nas:a", "rclone:cloud:a/b"),
                     ("local:/photos", "rclone:nas:photos/x")):
        assert root_relation(old, new) is None, (old, new)


def test_quick_listing_stops_early(tmp_path):
    for i in range(5):
        (tmp_path / "cam" / "a" / "b" / "c").mkdir(parents=True, exist_ok=True)
        (tmp_path / "cam" / f"p{i}.jpg").write_bytes(b"x")
    (tmp_path / "cam" / "a" / "b" / "c" / "deep.jpg").write_bytes(b"x")
    src = LocalSource(str(tmp_path))
    got, cut = src.sample(max_files=3)
    assert len(got) == 3 and cut
    got, cut = src.sample(max_depth=2)
    assert {e.path for e in got} == {f"cam/p{i}.jpg" for i in range(5)} and cut
    got, cut = src.sample()
    assert len(got) == 6 and not cut


# ---------------------------------------------------------------- a server on a local folder
def photo(root, rel, ts):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(jpeg(ts))


@pytest.fixture
def lib(tmp_path, monkeypatch):
    """/photos holds one wrapper folder, 'Archive', holding two date folders and a camera folder."""
    base = tmp_path / "photos"
    photo(base, "Archive/2026-10-03/a.jpg", datetime(2026, 10, 3, 6, 0))
    photo(base, "Archive/2026-10-03/b.jpg", datetime(2026, 10, 3, 6, 5))
    photo(base, "Archive/2026-10-04/c.jpg", datetime(2026, 10, 4, 7, 0))
    photo(base, "Archive/creek/d.jpg", datetime(2026, 10, 3, 6, 2))
    photo(base, "Archive/creek/e.jpg", datetime(2026, 10, 5, 19, 0))
    monkeypatch.setattr(admin_web, "LOCAL_BASE", base)
    return base


def server(tmp_path, root):
    s = Settings(data_dir=tmp_path / "data", source=f"local:{root}", tz="America/Denver", weather_enabled=False,
                 api_token="test-token")
    svc = Service(s, detector=FakeDetector(), classifier=FakeClassifier())
    pick_top(svc)
    svc.poll_once()
    svc.work_once()
    return svc


def pick_top(svc):
    """The owner picked a camera for the date folders at the top (else they wait for one: pipeline.main_waits)."""
    with svc.writer() as con:
        con.execute("INSERT OR IGNORE INTO folder_cameras (source_id, folder, camera, read) VALUES (1, '/', NULL, 1)")


def state(svc):
    con = svc.reader()
    photos = {r["photo_id"]: (r["path"], r["camera"], r["status"], r["ts"]) for r in con.execute("SELECT * FROM photos")}
    sightings = sorted((r["photo_id"], r["camera"], r["label"], r["ts"]) for r in con.execute("SELECT * FROM sightings"))
    cams = {r["camera"]: r["name"] for r in con.execute("SELECT * FROM cameras")}
    visits = sorted((r["start_ts"], r["cameras"]) for r in con.execute("SELECT * FROM visits"))
    return photos, sightings, cams, visits


def test_preview_warns_about_the_wrapper_folder(tmp_path, lib):
    svc = server(tmp_path, lib)
    c = TestClient(create_app(svc))
    t = c.post("/web/api/admin/sources/test", headers=A, json={"source": f"local:{lib}"}).json()
    assert t["ok"] and t["photos"] == 5 and t["change"] is None          # the current source
    assert [(x["id"], x["photos"]) for x in t["camera_list"]] == [("Archive", 5)]
    w = t["wrapper"]
    assert w["folder"] == "Archive" and w["source"] == f"local:{lib}/Archive"
    assert [(x["id"], x["photos"], x["date_folders"]) for x in w["cameras"]] == [("main", 3, 2), ("creek", 2, 0)]


def test_preview_of_a_root_change_offers_the_remap(tmp_path, lib):
    svc = server(tmp_path, lib)
    c = TestClient(create_app(svc))
    t = c.post("/web/api/admin/sources/test", headers=A, json={"source": f"local:{lib}/Archive"}).json()
    assert t["wrapper"] is None and [x["id"] for x in t["camera_list"]] == ["main", "creek"]
    assert t["change"]["processed"] == 5
    assert {k: t["change"]["remap"][k] for k in ("kind", "folder", "photos", "processed", "clash", "cut")} == {
        "kind": "strip", "folder": "Archive", "photos": 5, "processed": 5, "clash": 0, "cut": False}
    # somewhere unrelated: the warning, no remap
    other = tmp_path / "photos" / "Archive" / "creek"
    t = c.post("/web/api/admin/sources/test", headers=A, json={"source": f"local:{other}"}).json()
    assert t["change"] == {"processed": 5, "found": 0, "missing": 5, "new": 2, "cut": False, "remap": None}


# ---------------------------------------------------------------- the warning: matched by path and size, as ingest does
def preview(c, spec):
    return c.post("/web/api/admin/sources/test", headers=A, json={"source": spec}).json()["change"]


def test_change_where_every_processed_photo_matches(tmp_path, lib):
    """Another folder holding the same photos at the same places (a copy, or the same share reached another way):
    nothing would be processed again."""
    svc = server(tmp_path, lib)
    copy = tmp_path / "copy"
    shutil.copytree(lib, copy)
    ch = preview(TestClient(create_app(svc)), f"local:{copy}")
    assert ch == {"processed": 5, "found": 5, "missing": 0, "new": 0, "cut": False, "remap": None}
    svc.change_source(f"local:{copy}")
    assert svc.poll_once() is None and pipeline_counts(svc) == {"done": 5}    # and indeed nothing is queued


def pipeline_counts(svc):
    return pipeline.queue_counts(svc.reader())


def test_change_with_some_photos_matching(tmp_path, lib):
    svc = server(tmp_path, lib)
    copy = tmp_path / "copy"
    shutil.copytree(lib, copy)
    (copy / "Archive" / "creek" / "e.jpg").unlink()                                  # gone
    (copy / "Archive" / "2026-10-04" / "c.jpg").write_bytes(jpeg(datetime(2026, 10, 4, 7, 0)) + b"x")  # changed
    photo(copy, "Archive/creek/f.jpg", datetime(2026, 10, 6, 6, 0))                # new
    ch = preview(TestClient(create_app(svc)), f"local:{copy}")
    assert {k: ch[k] for k in ("processed", "found", "missing", "new")} == {"processed": 5, "found": 3, "missing": 2,
                                                                             "new": 2}
    svc.change_source(f"local:{copy}")
    svc.poll_once()
    assert pipeline_counts(svc) == {"done": 4, "queued": 2}       # c.jpg changed, f.jpg new: the 2 it said


def test_change_from_an_empty_current_source(tmp_path, lib):
    """No photo source set (a restored database, say): no re-map offered, and the counts still from the listing."""
    svc = server(tmp_path, lib)
    copy = tmp_path / "copy"
    shutil.copytree(lib, copy)
    svc.settings.source = ""
    ch = preview(TestClient(create_app(svc)), f"local:{copy}")
    assert ch == {"processed": 5, "found": 5, "missing": 0, "new": 0, "cut": False, "remap": None}
    ch = preview(TestClient(create_app(svc)), f"local:{lib}/Archive")
    assert ch == {"processed": 5, "found": 0, "missing": 5, "new": 5, "cut": False, "remap": None}


def test_change_from_a_partial_listing(tmp_path, lib, monkeypatch):
    svc = server(tmp_path, lib)
    copy = tmp_path / "copy"
    shutil.copytree(lib, copy)
    photo(copy, "Archive/creek/f.jpg", datetime(2026, 10, 6, 6, 0))
    real = LocalSource.sample
    monkeypatch.setattr(LocalSource, "sample", lambda self: real(self, max_files=4))
    ch = preview(TestClient(create_app(svc)), f"local:{copy}")
    assert ch["cut"] and ch["found"] + ch["missing"] == 5 and ch["found"] <= 4 and ch["missing"] >= 1


def test_remap_down_then_up_keeps_every_result(tmp_path, lib):
    svc = server(tmp_path, lib)
    c = TestClient(create_app(svc))
    before, sight0, cams0, _ = state(svc)
    assert cams0 == {"Archive": "Archive"} and {v[2] for v in before.values()} == {"done"}
    assert len(sight0) == 5

    r = c.post("/web/api/admin/sources/use", headers=A, json={"source": f"local:{lib}/Archive", "remap": True})
    assert r.status_code == 200, r.text
    out = r.json()["remap"]
    assert out["moved"] == 5 and out["cameras_added"] == ["creek", "main"] and out["cameras_removed"] == ["Archive"]
    assert svc.settings.source == f"local:{lib}/Archive"
    svc.poll_once()                                     # the new folder: nothing is new
    after, sight, cams, visits = state(svc)
    assert set(after) == set(before)                    # same ids
    assert {pid: v[2] for pid, v in after.items()} == {pid: "done" for pid in before}
    assert {v[0]: v[1] for v in after.values()} == {"2026-10-03/a.jpg": "main", "2026-10-03/b.jpg": "main",
                                                   "2026-10-04/c.jpg": "main", "creek/d.jpg": "creek",
                                                   "creek/e.jpg": "creek"}
    assert cams == {"main": "Main camera", "creek": "Creek"}
    assert [(p, lab, ts) for p, _, lab, ts in sight] == [(p, lab, ts) for p, _, lab, ts in sight0]
    assert {p: cam for p, cam, _, _ in sight} == {pid: v[1] for pid, v in after.items()}
    assert ("2026-10-03T06:00:00", "creek,main") in visits   # the visit spans both cameras now
    assert svc._recount_wanted.is_set()
    svc.work_once()
    assert state(svc)[0] == after                       # the recount changed nothing it shouldn't

    r = c.post("/web/api/admin/sources/use", headers=A, json={"source": f"local:{lib}", "remap": True})
    assert r.status_code == 200, r.text
    assert r.json()["remap"]["cameras_removed"] == ["creek", "main"]
    svc.poll_once()
    back, sight2, cams2, visits2 = state(svc)
    assert back == before and cams2 == {"Archive": "Archive"}
    assert [(p, lab, ts) for p, _, lab, ts in sight2] == [(p, lab, ts) for p, _, lab, ts in sight0]
    assert all(v[1] == "Archive" for v in visits2)


def test_remap_keeps_camera_settings_and_names_on_a_plain_rename(tmp_path):
    base = tmp_path / "photos"
    photo(base, "Wrap/creek/a.jpg", datetime(2026, 10, 3, 6, 0))
    photo(base, "Wrap/creek/b.jpg", datetime(2026, 10, 3, 9, 0))
    svc = server(tmp_path, base / "Wrap")
    with svc.writer() as con:
        con.execute("UPDATE cameras SET name = 'Creek stand', note = 'by the oak', lat = 1.5, lon = 2.5")
    svc.change_source(f"local:{base}", remap=True)
    cam = dict(svc.reader().execute("SELECT * FROM cameras").fetchone())
    assert cam["camera"] == "Wrap" and (cam["name"], cam["note"], cam["lat"]) == ("Creek stand", "by the oak", 1.5)


def test_remap_redoes_times_when_the_clock_setting_differs(tmp_path, lib):
    svc = server(tmp_path, lib)
    with svc.writer() as con:          # a 'creek' camera from before, on another clock setting
        con.execute("INSERT INTO cameras (camera, name, clock, offset_hours, created_at) "
                    "VALUES ('creek', 'Creek', 'local', 1, '2026-01-01T00:00:00')")
    svc.change_source(f"local:{lib}/Archive", remap=True)
    con = svc.reader()
    p = con.execute("SELECT photo_id, ts FROM photos WHERE path = 'creek/d.jpg'").fetchone()
    assert p["ts"] == "2026-10-03T07:02:00"
    assert con.execute("SELECT ts FROM sightings WHERE photo_id = ?", (p["photo_id"],)).fetchone()[0] == p["ts"]


def test_remap_never_widens_a_share_key(tmp_path, lib):
    svc = server(tmp_path, lib)
    c = TestClient(create_app(svc))
    k = c.post("/api/v1/share-keys", headers=A, json={"label": "n", "scopes": ["forecast"],
                                                      "cameras": ["Archive"]}).json()
    svc.change_source(f"local:{lib}/Archive", remap=True)
    import json as j
    got = j.loads(svc.reader().execute("SELECT cameras FROM share_keys WHERE key_id = ?",
                                       (k["key_id"] if "key_id" in k else k["id"],)).fetchone()[0])
    assert sorted(got) == ["creek", "main"]            # its photos, on their new cameras
    # back up: 'Archive' gets both cameras' photos, and the key had both, so it keeps them all
    svc.change_source(f"local:{lib}", remap=True)
    assert j.loads(svc.reader().execute("SELECT cameras FROM share_keys").fetchone()[0]) == ["Archive"]


def test_share_key_on_one_camera_doesnt_get_a_merged_one(tmp_path, lib):
    svc = server(tmp_path, lib / "Archive")
    c = TestClient(create_app(svc))
    c.post("/api/v1/share-keys", headers=A, json={"label": "n", "scopes": ["forecast"], "cameras": ["creek"]})
    svc.change_source(f"local:{lib}", remap=True)
    import json as j
    assert j.loads(svc.reader().execute("SELECT cameras FROM share_keys").fetchone()[0]) == []


def test_remap_refuses_clashing_paths_and_changes_nothing(tmp_path):
    base = tmp_path / "photos"
    photo(base, "a.jpg", datetime(2026, 10, 3, 6, 0))
    photo(base, "Wrap/a.jpg", datetime(2026, 10, 3, 7, 0))
    svc = server(tmp_path, base)
    before = state(svc)
    c = TestClient(create_app(svc))
    t = c.post("/web/api/admin/sources/test", headers=A, json={"source": f"local:{base}/Wrap"}).json()
    assert t["change"]["remap"]["clash"] == 1
    r = c.post("/web/api/admin/sources/use", headers=A, json={"source": f"local:{base}/Wrap", "remap": True})
    assert r.status_code == 400 and "without re-mapping" in r.json()["detail"]
    assert state(svc) == before and svc.settings.source == f"local:{base}"


def test_use_without_remap_switches_and_warned_photos_are_queued(tmp_path, lib):
    svc = server(tmp_path, lib)
    c = TestClient(create_app(svc))
    r = c.post("/web/api/admin/sources/use", headers=A, json={"source": f"local:{lib}/Archive"})
    assert r.status_code == 200 and r.json()["remap"] is None
    svc.poll_once()
    assert svc.reader().execute("SELECT count(*) FROM photos WHERE status = 'queued'").fetchone()[0] == 5


def test_remap_only_one_level(tmp_path, lib):
    svc = server(tmp_path, lib)
    c = TestClient(create_app(svc))
    r = c.post("/web/api/admin/sources/use", headers=A, json={"source": f"local:{lib}/Archive/creek", "remap": True})
    assert r.status_code == 400 and svc.settings.source == f"local:{lib}"
    assert c.post("/web/api/admin/sources/use", headers=A, json={"source": "ftp://x"}).status_code == 400
    assert c.post("/web/api/admin/sources/use", headers=A,
                  json={"source": "local:/no/such/dir"}).status_code == 400


def test_auth_matrix(tmp_path, lib):
    svc = server(tmp_path, lib)
    c = TestClient(create_app(svc))
    k = c.post("/api/v1/share-keys", headers=A, json={"label": "n", "scopes": ["forecast", "activity"]}).json()
    share = {"Authorization": "Bearer " + k["token"]}
    body = {"source": f"local:{lib}/Archive", "remap": True}
    for h, code in (({}, 401), ({"X-API-Token": "wrong"}, 401), (share, 403)):
        assert c.post("/web/api/admin/sources/use", headers=h, json=body).status_code == code
        assert c.post("/web/api/admin/sources/test", headers=h, json=body).status_code == code
    assert svc.settings.source == f"local:{lib}"


def test_reroot_plan_counts(tmp_path, lib):
    svc = server(tmp_path, lib)
    listing = {e.path: e.size for e in LocalSource(str(lib / "Archive")).list()}
    listing["creek/e.jpg"] += 1                         # a different file now: not matched
    s = reroot.summary(svc.reader(), "strip", "Archive", listing)
    assert s == {"photos": 4, "processed": 4, "not_found": 1, "clash": 0, "mixed": [], "reason": None}


def test_what_was_logged_about_a_camera_follows_its_renamed_folder(tmp_path, lib):
    svc = server(tmp_path, lib)
    with svc.writer() as con:
        cams = {r[0] for r in con.execute("SELECT camera FROM cameras")}
        con.executemany("INSERT INTO refills (ts, note, property_id, camera, kind) VALUES ('2026-10-02T08:00', '', 1, ?, 'off')", [(c,) for c in sorted(cams)])
        before = {r[0]: r[1] for r in con.execute("SELECT photo_id, camera FROM photos")}
        reroot.apply(con, svc.settings, "strip", "Archive", {e.path: e.size for e in LocalSource(str(lib / "Archive")).list()})
        after = {r[0]: r[1] for r in con.execute("SELECT photo_id, camera FROM photos")}
        logged = [r[0] for r in con.execute("SELECT camera FROM refills ORDER BY refill_id")]
    went = {}
    for i, c in before.items():
        went.setdefault(c, set()).add(after[i])
    assert any({c} != went[c] for c in went)                                  # something did move
    assert logged == [next(iter(went[c])) if len(went.get(c, ())) == 1 else c for c in sorted(cams)]


@pytest.mark.skipif(__import__("shutil").which("rclone") is None, reason="rclone not installed")
def test_rclone_quick_listing_stops_early_and_reports_errors(tmp_path):
    from chforecast.sources import RcloneSource
    for i in range(4):
        photo(tmp_path / "lib", f"cam/p{i}.jpg", datetime(2026, 10, 3, 6, i))
    src = RcloneSource(str(tmp_path / "lib"))           # rclone's local backend: a plain path, nothing contacted
    got, cut = src.sample()
    assert len(got) == 4 and not cut and got == src.list()
    got, cut = src.sample(max_files=2)
    assert len(got) == 2 and cut
    with pytest.raises(RuntimeError, match="couldn't list the photos"):
        RcloneSource(str(tmp_path / "missing")).sample()


# ---------------------------------------------------------------- cameras on different properties never merge
def two_properties(svc, creek_on="Lease"):
    """'main' on Home (property 1), 'creek' on creek_on (a new property, or Home)."""
    with svc.writer() as con:
        con.execute("UPDATE properties SET name = 'Home' WHERE property_id = 1")
        pid = 1
        if creek_on != "Home":
            pid = con.execute("INSERT INTO properties (name, created_at) VALUES (?, '2026-01-01')",
                              (creek_on,)).lastrowid
        con.execute("UPDATE cameras SET name = 'Creek stand', property_id = ? WHERE camera = 'creek'", (pid,))
        con.execute("UPDATE cameras SET name = 'Ridge' WHERE camera = 'main'")
    return pid


def db_bytes(svc):
    """The database file and its write-ahead log (-shm is only the readers' shared index)."""
    d = svc.settings.data_dir
    return {p.name: p.read_bytes() for p in sorted(d.glob("*.db*")) if not p.name.endswith("-shm")}


def visible(svc, token):
    from chforecast import access
    con = svc.reader()
    cams = access.lookup(con, token).allowed(con)
    return {r["photo_id"] for r in con.execute("SELECT photo_id, camera FROM photos")
            if cams is None or r["camera"] in cams}


def test_remap_refuses_to_merge_cameras_on_different_properties_and_changes_nothing(tmp_path, lib):
    svc = server(tmp_path, lib / "Archive")
    two_properties(svc)
    c = TestClient(create_app(svc))
    k = c.post("/api/v1/share-keys", headers=A, json={"label": "n", "scopes": ["forecast"], "properties": [1]}).json()
    seen = visible(svc, k["token"])
    con = svc.reader()
    dump, raw = list(con.iterdump()), db_bytes(svc)
    r = c.post("/web/api/admin/sources/use", headers=A, json={"source": f"local:{lib}", "remap": True})
    assert r.status_code == 400
    assert r.json()["detail"] == ("Can't keep results: 'Creek stand' (Lease) and 'Ridge' (Home) would become one "
                                  "camera, and they belong to different properties. Put them in separate camera "
                                  "folders, or switch without keeping results.")
    assert list(svc.reader().iterdump()) == dump and db_bytes(svc) == raw      # byte for byte
    assert svc.settings.source == f"local:{lib}/Archive"
    assert visible(svc, k["token"]) == seen
    with pytest.raises(reroot.RerootError):                                     # the service refuses it too
        svc.change_source(f"local:{lib}", remap=True)
    assert db_bytes(svc) == raw


def test_preview_flags_a_cross_property_merge(tmp_path, lib):
    svc = server(tmp_path, lib / "Archive")
    two_properties(svc)
    c = TestClient(create_app(svc))
    m = c.post("/web/api/admin/sources/test", headers=A, json={"source": f"local:{lib}"}).json()["change"]["remap"]
    assert m["photos"] == 5 and m["clash"] == 0
    assert m["mixed"] == [{"camera": "Archive", "from": [
        {"camera": "creek", "name": "Creek stand", "property": "Lease"},
        {"camera": "main", "name": "Ridge", "property": "Home"}]}]
    assert m["reason"].startswith("Can't keep results: 'Creek stand' (Lease) and 'Ridge' (Home)")


def test_remap_into_an_existing_camera_on_another_property_is_refused(tmp_path, lib):
    svc = server(tmp_path, lib)                       # one camera, 'Archive', on Home
    with svc.writer() as con:                         # a 'creek' camera from before, on Lease
        pid = con.execute("INSERT INTO properties (name, created_at) VALUES ('Lease', '2026-01-01')").lastrowid
        con.execute("INSERT INTO cameras (camera, name, property_id, created_at) "
                    "VALUES ('creek', 'Creek', ?, '2026-01-01T00:00:00')", (pid,))
    raw = db_bytes(svc)
    s = reroot.summary(svc.reader(), "strip", "Archive",
                       {e.path: e.size for e in LocalSource(str(lib / "Archive")).list()})
    assert [x["camera"] for x in s["mixed"]] == ["creek"]
    with pytest.raises(reroot.RerootError, match="different properties"):
        svc.change_source(f"local:{lib}/Archive", remap=True)
    assert db_bytes(svc) == raw and svc.settings.source == f"local:{lib}"


def test_a_same_property_merge_still_works_and_share_keys_gain_nothing(tmp_path, lib):
    svc = server(tmp_path, lib / "Archive")
    home = two_properties(svc, creek_on="Home")
    with svc.writer() as con:                         # a second property with no cameras: a key for it sees nothing
        other = con.execute("INSERT INTO properties (name, created_at) VALUES ('Lease', '2026-01-01')").lastrowid
    c = TestClient(create_app(svc))
    keys = [c.post("/api/v1/share-keys", headers=A, json={"label": "n", "scopes": ["forecast"], **lim}).json()
            for lim in ({"properties": [home]}, {"properties": [other]}, {"cameras": ["creek"]})]
    seen = [visible(svc, k["token"]) for k in keys]
    t = c.post("/web/api/admin/sources/test", headers=A, json={"source": f"local:{lib}"}).json()
    assert t["change"]["remap"]["mixed"] == [] and t["change"]["remap"]["reason"] is None
    r = c.post("/web/api/admin/sources/use", headers=A, json={"source": f"local:{lib}", "remap": True})
    assert r.status_code == 200, r.text
    assert r.json()["remap"]["moved"] == 5 and "check_property" not in r.json()["remap"]
    con = svc.reader()
    assert con.execute("SELECT property_id FROM cameras WHERE camera = 'Archive'").fetchone()[0] == home
    after = [visible(svc, k["token"]) for k in keys]
    assert after[0] == seen[0] and after[1] == seen[1] == set()
    assert after[2] <= seen[2] and after[2] == set()   # a one-camera key doesn't get the merged camera


def test_switch_without_remap_drops_the_old_folders_queue(tmp_path, lib):
    """Setup before the models were in: the wrapper folder's photos were queued, never processed. Switching to the
    folder inside ("Process them again") left all of them queued at paths the new folder doesn't have, so each one
    failed once the models came, and their camera ('Archive') stayed, empty. Processed photos keep their results;
    a re-map keeps the queue (it moved with the photos)."""
    s = Settings(data_dir=tmp_path / "data", source=f"local:{lib}", tz="America/Denver", weather_enabled=False,
                 api_token="test-token")
    svc = Service(s, detector=None, classifier=FakeClassifier())          # no models yet: photos wait
    svc.poll_once()
    con = svc.reader()
    assert con.execute("SELECT count(*) FROM photos WHERE status = 'queued'").fetchone()[0] == 5
    with svc.writer() as w:                                               # a key limited to the old camera
        w.execute("INSERT INTO share_keys (label, token_hash, hint, scopes, cameras, created_at) VALUES "
                  "('k', 'h', 'x', '[\"forecast\"]', '[\"Archive\"]', '2026-10-01T00:00:00')")
    c = TestClient(create_app(svc))
    r = c.post("/web/api/admin/sources/use", headers=A, json={"source": f"local:{lib}/Archive"})
    assert r.status_code == 200
    assert con.execute("SELECT count(*) FROM photos").fetchone()[0] == 0
    assert "Archive" not in {r[0] for r in con.execute("SELECT camera FROM cameras")}
    assert con.execute("SELECT cameras FROM share_keys").fetchone()[0] == "[]"      # never widened
    pick_top(svc)                                  # the owner picked a camera for the date folders at the top
    svc.poll_once()
    rows = con.execute("SELECT path, camera, status FROM photos ORDER BY path").fetchall()
    assert [tuple(r) for r in rows] == [("2026-10-03/a.jpg", "main", "queued"), ("2026-10-03/b.jpg", "main", "queued"),
                                        ("2026-10-04/c.jpg", "main", "queued"), ("creek/d.jpg", "creek", "queued"),
                                        ("creek/e.jpg", "creek", "queued")]
    svc.detector = FakeDetector()
    svc.work_once()
    assert dict(con.execute("SELECT status, count(*) FROM photos GROUP BY status").fetchall()) == {"done": 5}


def test_switch_without_remap_keeps_processed_results_and_a_remap_keeps_the_queue(tmp_path, lib):
    svc = server(tmp_path, lib)                                           # all five processed under 'Archive'
    before = state(svc)
    photo(lib, "Archive/creek/f.jpg", datetime(2026, 10, 6, 6, 0))
    svc.poll_once()                                                       # one more, queued
    svc.change_source(f"local:{lib}/Archive", remap=True)
    con = svc.reader()
    assert con.execute("SELECT path FROM photos WHERE status = 'queued'").fetchall()[0][0] == "creek/f.jpg"
    photo(lib, "Archive/creek/g.jpg", datetime(2026, 10, 7, 6, 0))
    svc.poll_once()
    svc.change_source(f"local:{lib}", remap=False)                        # back up, processing again
    assert con.execute("SELECT count(*) FROM photos WHERE status = 'queued'").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM photos WHERE status = 'done'").fetchone()[0] == len(before[0])
    assert {r[0] for r in con.execute("SELECT camera FROM cameras")} >= {"main", "creek"}   # they keep their results


def test_switch_without_remap_keeps_photos_queued_to_be_processed_again(tmp_path, lib):
    """A recount queues processed photos again, keeping their results until new ones replace them
    (pipeline.requeue): a source switch must not drop those with the never-processed ones."""
    from chforecast import pipeline
    svc = server(tmp_path, lib)
    con = svc.reader()
    pid, n = con.execute("SELECT photo_id, (SELECT count(*) FROM sightings) FROM photos WHERE path LIKE '%creek/d.jpg'").fetchone()
    with svc.writer() as w:
        pipeline.requeue(w, pid)
    svc.change_source(f"local:{lib}/Archive", remap=False)
    row = con.execute("SELECT status, processed_at FROM photos WHERE photo_id = ?", (pid,)).fetchone()
    assert row["status"] == "queued" and row["processed_at"] is not None
    assert con.execute("SELECT count(*) FROM sightings").fetchone()[0] == n
