"""A camera's facing (whole degrees clockwise from true north, or null) and field of view (fov: whole degrees 1-360,
or null): the schema 14 upgrade, the PATCH rules, where the admin sees them, and that no share key ever gets them
(nor a camera's or property's lat/lon)."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from chforecast import db, forecast
from tests.test_share_guard import ADMIN, client, keys_in, world  # noqa: F401  (client, world: fixtures)
from tests.test_properties import two_properties

CAM_KEYS = {"camera", "name", "note", "clock", "offset_hours", "property_id", "lat", "lon", "facing", "fov", "range_m",
            "view", "default"}


# --------------------------------------------------------------------------- the schema 14 upgrade
# The cameras table exactly as schema 13 made it (v0.1.20's db.py). An older database is built with it, not by
# dropping the new columns: ALTER TABLE ... DROP COLUMN on SQLite 3.40 (Debian bookworm, the Docker base image) fails
# with "incomplete input" when the last column of a table written with -- comments is dropped.
CAMERAS_13 = """CREATE TABLE cameras (
    camera       TEXT PRIMARY KEY,           -- id: the photo's top folder in the source, or 'main' (or as folder_cameras says)
    property_id  INTEGER NOT NULL DEFAULT 1 REFERENCES properties(property_id),
    lat          REAL,                       -- where the camera is, if known (photo GPS or set by hand)
    lon          REAL,
    name         TEXT NOT NULL,
    note         TEXT NOT NULL DEFAULT '',
    clock        TEXT NOT NULL DEFAULT 'local',  -- local | always_dst | always_std
    offset_hours REAL NOT NULL DEFAULT 0,    -- extra manual correction
    created_at   TEXT NOT NULL,
    name_set     INTEGER NOT NULL DEFAULT 0  -- 1: the owner named it; 0: named after its folder, and follows a rename
)"""
COLS_13 = "camera, property_id, lat, lon, name, note, clock, offset_hours, created_at, name_set"


def cameras_table(path, create: str, cols: str = COLS_13):
    """Rebuild the cameras table of the database at path with another CREATE statement, keeping its rows (SQLite's
    own table-rebuild steps: works on every SQLite version, unlike DROP COLUMN)."""
    import sqlite3
    con = sqlite3.connect(path, isolation_level=None)
    con.execute("PRAGMA foreign_keys = OFF")
    con.execute("BEGIN")
    con.execute(create.replace("CREATE TABLE cameras (", "CREATE TABLE cameras_rebuilt (", 1))
    con.execute(f"INSERT INTO cameras_rebuilt ({cols}) SELECT {cols} FROM cameras")
    con.execute("DROP TABLE cameras")
    con.execute("ALTER TABLE cameras_rebuilt RENAME TO cameras")
    assert not con.execute("PRAGMA foreign_key_check").fetchall()
    con.execute("COMMIT")
    con.close()


def test_the_schema_13_fixture_is_schema_13(tmp_path):
    path = tmp_path / "old.db"
    db.init(path).close()
    cameras_table(path, CAMERAS_13)
    import sqlite3
    con = sqlite3.connect(path)
    assert [r[1] for r in con.execute("PRAGMA table_info(cameras)")] == COLS_13.split(", ")
    # photos still point at the cameras table (the rebuild must not leave them on the old one)
    photos = con.execute("SELECT sql FROM sqlite_master WHERE name = 'photos'").fetchone()[0]
    assert "REFERENCES cameras(camera)" in photos
    con.close()


def test_schema_13_gets_facing_and_runs_twice(tmp_path):
    path = tmp_path / "old.db"
    con = db.init(path)
    with con:
        con.execute("INSERT INTO cameras (camera, name, created_at, lat, lon) VALUES ('creek', 'Creek', '2026-01-01', "
                    "33.3, -108.45)")
        con.execute("UPDATE meta SET value = '13' WHERE key = 'schema_version'")
    con.close()
    cameras_table(path, CAMERAS_13)
    con = db.init(path)
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION)
    assert {"facing", "fov"} <= db._columns(con, "cameras")
    r = con.execute("SELECT name, lat, lon, facing, fov FROM cameras WHERE camera = 'creek'").fetchone()
    assert tuple(r) == ("Creek", 33.3, -108.45, None, None)               # kept; facing and fov unknown
    db._migrate_13_to_14(con)                                             # again: nothing happens
    with con:
        con.execute("UPDATE meta SET value = '13' WHERE key = 'schema_version'")
    con.close()
    con = db.init(path)                                                   # the whole upgrade again
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION)
    cols = [r[1] for r in con.execute("PRAGMA table_info(cameras)")]
    assert cols.count("facing") == 1 and cols.count("fov") == 1
    con.close()


def test_a_half_done_upgrade_adds_only_whats_missing(tmp_path):
    path = tmp_path / "half.db"
    db.init(path).close()
    half = CAMERAS_13.replace("DEFAULT 0  -- 1:", "DEFAULT 0, -- 1:").replace("\n)", "\n    facing INTEGER\n)")
    cameras_table(path, half)                                             # facing there, fov not
    con = db.init(path)                                                   # schema 14 already: no upgrade runs
    assert "fov" not in db._columns(con, "cameras")
    db._migrate_13_to_14(con)
    cols = [r[1] for r in con.execute("PRAGMA table_info(cameras)")]
    assert cols.count("facing") == 1 and cols.count("fov") == 1
    con.close()


def test_a_new_database_has_facing(tmp_path):
    con = db.init(tmp_path / "new.db")
    cols = {r[1]: r for r in con.execute("PRAGMA table_info(cameras)")}
    for c in ("facing", "fov"):
        assert cols[c][2] == "INTEGER" and cols[c][3] == 0 and cols[c][4] is None   # nullable, NULL
    con.close()


# --------------------------------------------------------------------------- PATCH
@pytest.fixture
def cams(service, source):
    from fastapi.testclient import TestClient
    from chforecast.api import create_app
    client = TestClient(create_app(service))
    pid = two_properties(client, service, source, days=3)
    return client, pid


@pytest.mark.parametrize("sent, saved", [(0, 0), (1, 1), (137, 137), (359, 359), (360, 0)])
def test_facing_is_saved(cams, sent, saved):
    client, _ = cams
    r = client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"facing": sent})
    assert r.status_code == 200, r.text
    assert r.json()["facing"] == saved
    got = {c["camera"]: c for c in client.get("/api/v1/cameras", headers=ADMIN).json()}
    assert got["creek"]["facing"] == saved and got["north"]["facing"] is None


@pytest.mark.parametrize("bad", [-1, 361, 720, 45.5, 45.0, "45", "NE", True, [90], {"deg": 90}])
def test_any_other_facing_is_422(cams, bad):
    client, _ = cams
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"facing": 90}).status_code == 200
    r = client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"facing": bad})
    assert r.status_code == 422, (bad, r.text)
    got = {c["camera"]: c["facing"] for c in client.get("/api/v1/cameras", headers=ADMIN).json()}
    assert got["creek"] == 90                                             # unchanged


def test_null_clears_facing_and_leaving_it_out_keeps_it(cams):
    client, _ = cams
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"facing": 200}).json()["facing"] == 200
    r = client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"note": "by the creek"}).json()
    assert r["facing"] == 200 and r["note"] == "by the creek"
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"facing": None}).json()["facing"] is None


@pytest.mark.parametrize("sent", [1, 50, 90, 359, 360])
def test_fov_is_saved(cams, sent):
    client, _ = cams
    r = client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"fov": sent})
    assert r.status_code == 200, r.text
    assert r.json()["fov"] == sent and r.json()["facing"] is None        # one doesn't need the other
    got = {c["camera"]: c for c in client.get("/api/v1/cameras", headers=ADMIN).json()}
    assert got["creek"]["fov"] == sent and got["north"]["fov"] is None


@pytest.mark.parametrize("bad", [0, -1, 361, 50.5, 50.0, "50", "wide", True, [50], {"deg": 50}])
def test_any_other_fov_is_422(cams, bad):
    client, _ = cams
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"fov": 50, "facing": 90}).status_code == 200
    r = client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"fov": bad, "facing": 180})
    assert r.status_code == 422, (bad, r.text)
    got = {c["camera"]: c for c in client.get("/api/v1/cameras", headers=ADMIN).json()}
    assert (got["creek"]["fov"], got["creek"]["facing"]) == (50, 90)     # nothing changed, not even the facing


def test_null_clears_fov_and_leaving_it_out_keeps_it(cams):
    client, _ = cams
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"facing": 10, "fov": 60}).json()["fov"] == 60
    r = client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"facing": None}).json()
    assert r["fov"] == 60 and r["facing"] is None
    r = client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"fov": None}).json()
    assert r["fov"] is None


def test_facing_never_reprocesses_or_retimes(cams, service, monkeypatch):
    client, _ = cams
    calls = []
    monkeypatch.setattr(service, "request_retime", lambda *a, **k: calls.append("retime"))
    monkeypatch.setattr(service, "retime_soon", lambda *a, **k: calls.append("soon"))
    monkeypatch.setattr(service, "request_forecast", lambda *a, **k: calls.append("forecast"))
    before = service.reader().execute("SELECT photo_id, status, processed_at, ts FROM photos ORDER BY photo_id").fetchall()
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"facing": 45}).status_code == 200
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"fov": 55}).status_code == 200
    assert client.patch("/api/v1/cameras/north", headers=ADMIN, json={"facing": 300, "fov": None}).status_code == 200
    assert calls == []
    after = service.reader().execute("SELECT photo_id, status, processed_at, ts FROM photos ORDER BY photo_id").fetchall()
    assert [tuple(r) for r in after] == [tuple(r) for r in before]
    assert not service.reader().execute("SELECT 1 FROM photos WHERE status = 'queued'").fetchone()


def test_facing_is_admin_only_to_change(world):
    client = world["client"]
    for who in ("full", "photos", "one_cam"):
        for body in ({"facing": 90}, {"fov": 50}):
            r = client.patch("/api/v1/cameras/creek", headers=world[who], json=body)
            assert r.status_code in (401, 403), (who, r.status_code)
    assert client.get("/api/v1/cameras", headers=ADMIN).json()
    assert all(c["facing"] is None and c["fov"] is None for c in client.get("/api/v1/cameras", headers=ADMIN).json())


# --------------------------------------------------------------------------- what the admin sees
def test_admin_shapes(cams):
    client, pid = cams
    # before anything is set: every key is there, as null (the app tells the server supports them by the keys)
    for c in client.get("/api/v1/cameras", headers=ADMIN).json():
        assert set(c) == CAM_KEYS and c["facing"] is None and c["fov"] is None
    for p in client.get("/api/v1/properties", headers=ADMIN).json():
        for c in p["cameras"]:
            assert set(c) == {"camera", "name", "lat", "lon", "facing", "fov", "range_m", "default"}
            assert c["facing"] is None and c["fov"] is None
    for c in client.get("/web/api/season", headers=ADMIN).json()["cameras"]:
        assert "facing" in c and "fov" in c
    client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"facing": 270, "fov": 48, "lat": 33.3, "lon": -108.45})
    lst = client.get("/api/v1/cameras", headers=ADMIN).json()
    assert all(set(c) == CAM_KEYS for c in lst)
    creek = next(c for c in lst if c["camera"] == "creek")
    got = (creek["lat"], creek["lon"], creek["facing"], creek["fov"], creek["property_id"])
    assert got == (33.3, -108.45, 270, 48, pid)
    props = client.get("/api/v1/properties", headers=ADMIN).json()
    pc = {c["camera"]: c for p in props for c in p["cameras"]}
    assert all(set(c) == {"camera", "name", "lat", "lon", "facing", "fov", "range_m", "default"} for c in pc.values())
    assert tuple(pc["creek"][k] for k in ("lat", "lon", "facing", "fov")) == (33.3, -108.45, 270, 48)
    assert pc["north"]["facing"] is None and pc["north"]["fov"] is None
    season = client.get("/web/api/season", headers=ADMIN).json()       # the web app's Cameras card reads this
    sc = next(c for c in season["cameras"] if c["camera"] == "creek")
    assert (sc["facing"], sc["fov"]) == (270, 48)


def test_the_admin_season_follows_a_facing_change(cams):
    client, _ = cams
    assert next(c for c in client.get("/web/api/season", headers=ADMIN).json()["cameras"]
                if c["camera"] == "creek")["facing"] is None
    client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"facing": 90})
    assert next(c for c in client.get("/web/api/season", headers=ADMIN).json()["cameras"]
                if c["camera"] == "creek")["facing"] == 90                # not the cached season from before
    client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"fov": 40})
    assert next(c for c in client.get("/web/api/season", headers=ADMIN).json()["cameras"]
                if c["camera"] == "creek")["fov"] == 40


# --------------------------------------------------------------------------- never to a share key
NEVER = {"facing", "fov", "lat", "lon", "range_m", "view", "views"}


@pytest.mark.parametrize("who", ["full", "fc_only", "act_only", "one_cam", "photos", "one_cam_photos"])
def test_no_share_key_gets_facing_fov_or_locations(world, service, who):
    client, hdr = world["client"], world[who]
    for cam in ("north", "south", "creek"):
        assert client.patch(f"/api/v1/cameras/{cam}", headers=ADMIN,
                            json={"facing": 137, "fov": 52, "lat": 33.123456, "lon": -108.654321}).status_code == 200
    assert client.patch(f"/api/v1/properties/{world['pid']}", headers=ADMIN,
                        json={"lat": 33.123456, "lon": -108.654321}).status_code == 200
    forecast.rebuild(service.reader(), service.settings)
    me = client.get("/api/v1/whoami", headers=hdr).json()
    routes = ["/api/v1/properties", "/web/api/season", "/web/api/season?cameras=creek"]
    if "forecast" in me["scopes"]:
        routes += ["/api/v1/forecast", "/api/v1/forecast?cameras=creek"]
    if "activity" in me["scopes"]:
        routes += ["/api/v1/visits", "/api/v1/sightings", "/api/v1/visits?cameras=creek"]
    for path in routes:
        r = client.get(path, headers=hdr)
        assert r.status_code == 200, (who, path, r.text)
        assert not (keys_in(r.json()) & NEVER), (who, path, keys_in(r.json()) & NEVER)
        assert "108.65" not in r.text and "33.12" not in r.text, (who, path)
    # the admin-only camera list stays closed to it
    assert client.get("/api/v1/cameras", headers=hdr).status_code in (401, 403)


WEBAPP = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
TOOLS = Path(os.environ.get("SHOTS_TOOLS", Path.home() / ".cache" / "chforecast-screenshots"))


def test_the_cameras_card_uses_the_facing_control(client):
    js = (WEBAPP / "app.js").read_text()
    assert "window.chfFacing.html(c.facing, c.fov)" in js and "window.chfFacing.read(f)" in js
    assert 'if (fv[k] !== (c[k] == null ? null : c[k])) body[k] = fv[k];   // only a change is sent' in js
    page = client.get("/").text
    assert page.index("static/unsaved.js") < page.index("static/app.js")
    assert page.index("static/facing.js") < page.index("static/app.js")
    assert client.get("/static/facing.js").status_code == 200


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_facing_control_parts():
    """Sliders and number boxes from the values; the plain-words hints; the preview's cone; nothing from outside."""
    js = ("globalThis.window = globalThis; require(%s); const F = window.chfFacing;"
          "console.log(JSON.stringify({words: [0, 22, 23, 45, 90, 135, 180, 270, 315, 338, 359, 360, '', '400', '4.5', 'NE']"
          ".map(v => F.word(v, 'facing')), fov: [1, 50, 359, 360, '', 0, 361, '50.5'].map(v => F.word(v, 'fov')),"
          "unset: F.html(null, null), set: F.html(135, 50), cone50: F.cone(50, 44), cone360: F.cone(360, 44),"
          "cone270: F.cone(270, 44)}));" % json.dumps(str(WEBAPP / "facing.js")))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["words"] == ["faces north (N)", "faces north (N)", "faces northeast (NE)", "faces northeast (NE)",
                            "faces east (E)", "faces southeast (SE)", "faces south (S)", "faces west (W)",
                            "faces northwest (NW)", "faces north (N)", "faces north (N)", "faces north (N)", "not set",
                            *["use a whole number from 0 to 359"] * 3]
    assert out["fov"] == ["sees 1° wide", "sees 50° wide", "sees 359° wide", "sees all around", "not set",
                          *["use a whole number from 1 to 360"] * 3]
    u, s = out["unset"], out["set"]
    for h in (u, s):
        assert 'type="range" name="facing_range" min="0" max="359" step="1"' in h
        assert 'type="number" name="facing" min="0" max="359" step="1"' in h and 'name="facing_set"' in h
        assert 'type="range" name="fov_range" min="1" max="360" step="1"' in h
        assert 'type="number" name="fov" min="1" max="360" step="1"' in h and 'name="fov_set"' in h
        assert h.count("data-nodirty") == 2 and 'class="facing-preview"' in h and 'class="fp-mid"' in h
        assert "0 = north, 90 = east, 180 = south, 270 = west" in h and "http" not in h and "url(" not in h
    assert 'class="facing nofacing"' in u and u.count('placeholder="not set" aria-label') == 2
    assert " checked" not in u and 'class="fp-cone typical"' in u and 'aria-label="Facing not set"' in u
    assert 'class="facing"' in s and 'value="135"' in s and 'value="50"' in s and s.count(" checked") == 2
    assert 'transform="rotate(135)"' in s and 'class="fp-cone"' in s and out["cone50"] in s
    assert 'aria-label="Camera faces southeast (SE), sees 50° wide"' in s
    assert 'aria-valuetext="135 degrees, faces southeast (SE)"' in s
    assert 'aria-valuetext="50 degrees, sees 50° wide"' in s
    # the cone: from the hub, as wide as the field of view, centered on north before it's turned
    assert out["cone50"] == "M0,0 L-18.60,-39.88 A44,44 0 0 1 18.60,-39.88 Z"
    assert " 0 1 1 " in out["cone270"] and out["cone360"].startswith("M0,-44 A44,44")


@pytest.mark.skipif(not (shutil.which("node") and (TOOLS / "node_modules" / "playwright").is_dir()),
                    reason="browser check: needs node and Playwright (tools/screenshots/shoot.sh installs it)")
def test_the_facing_control_in_a_browser():
    """Moving either slider (keys, mouse drag, touch) updates its number, its hint and the preview (the cone turns with
    the facing and widens with the field of view); typing moves the slider; the checkboxes set or clear them; the "Not
    saved yet" marker follows. A throwaway browser, no server, no network."""
    env = {**os.environ, "NODE_PATH": str(TOOLS / "node_modules"), "PLAYWRIGHT_BROWSERS_PATH": str(TOOLS / "browsers")}
    r = subprocess.run(["node", str(Path(__file__).resolve().parents[1] / "tools" / "screenshots" / "facing_check.cjs"),
                        str(WEBAPP)], env=env, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0 and "Facing OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]
