"""A camera's facing (whole degrees clockwise from true north, or null): the schema 14 upgrade, the PATCH rules,
where the admin sees it, and that no share key ever gets it (nor a camera's or property's lat/lon)."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from chforecast import db, forecast
from tests.test_share_guard import ADMIN, client, keys_in, world  # noqa: F401  (client, world: fixtures)
from tests.test_properties import two_properties

CAM_KEYS = {"camera", "name", "note", "clock", "offset_hours", "property_id", "lat", "lon", "facing"}


# --------------------------------------------------------------------------- the schema 14 upgrade
def test_schema_13_gets_facing_and_runs_twice(tmp_path):
    path = tmp_path / "old.db"
    con = db.init(path)
    with con:
        con.execute("INSERT INTO cameras (camera, name, created_at, lat, lon) VALUES ('creek', 'Creek', '2026-01-01', "
                    "33.3, -108.45)")
        con.execute("ALTER TABLE cameras DROP COLUMN facing")
        con.execute("UPDATE meta SET value = '13' WHERE key = 'schema_version'")
    con.close()
    con = db.init(path)
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION) == "14"
    assert "facing" in db._columns(con, "cameras")
    r = con.execute("SELECT name, lat, lon, facing FROM cameras WHERE camera = 'creek'").fetchone()
    assert tuple(r) == ("Creek", 33.3, -108.45, None)                     # kept; facing unknown
    db._migrate_13_to_14(con)                                             # again: nothing happens
    with con:
        con.execute("UPDATE meta SET value = '13' WHERE key = 'schema_version'")
    con.close()
    con = db.init(path)                                                   # the whole upgrade again
    assert db.get_meta(con, "schema_version") == "14"
    assert [c for c in db._columns(con, "cameras") if c == "facing"] == ["facing"]
    con.close()


def test_a_new_database_has_facing(tmp_path):
    con = db.init(tmp_path / "new.db")
    cols = {r[1]: r for r in con.execute("PRAGMA table_info(cameras)")}
    assert cols["facing"][2] == "INTEGER" and cols["facing"][3] == 0 and cols["facing"][4] is None   # nullable, NULL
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


def test_facing_never_reprocesses_or_retimes(cams, service, monkeypatch):
    client, _ = cams
    calls = []
    monkeypatch.setattr(service, "request_retime", lambda *a, **k: calls.append("retime"))
    monkeypatch.setattr(service, "retime_soon", lambda *a, **k: calls.append("soon"))
    monkeypatch.setattr(service, "request_forecast", lambda *a, **k: calls.append("forecast"))
    before = service.reader().execute("SELECT photo_id, status, processed_at, ts FROM photos ORDER BY photo_id").fetchall()
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"facing": 45}).status_code == 200
    assert calls == []
    after = service.reader().execute("SELECT photo_id, status, processed_at, ts FROM photos ORDER BY photo_id").fetchall()
    assert [tuple(r) for r in after] == [tuple(r) for r in before]
    assert not service.reader().execute("SELECT 1 FROM photos WHERE status = 'queued'").fetchone()


def test_facing_is_admin_only_to_change(world):
    client = world["client"]
    for who in ("full", "photos", "one_cam"):
        r = client.patch("/api/v1/cameras/creek", headers=world[who], json={"facing": 90})
        assert r.status_code in (401, 403), (who, r.status_code)
    assert client.get("/api/v1/cameras", headers=ADMIN).json()
    assert all(c["facing"] is None for c in client.get("/api/v1/cameras", headers=ADMIN).json())


# --------------------------------------------------------------------------- what the admin sees
def test_admin_shapes(cams):
    client, pid = cams
    client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"facing": 270, "lat": 33.3, "lon": -108.45})
    lst = client.get("/api/v1/cameras", headers=ADMIN).json()
    assert all(set(c) == CAM_KEYS for c in lst)
    creek = next(c for c in lst if c["camera"] == "creek")
    assert (creek["lat"], creek["lon"], creek["facing"], creek["property_id"]) == (33.3, -108.45, 270, pid)
    props = client.get("/api/v1/properties", headers=ADMIN).json()
    pc = {c["camera"]: c for p in props for c in p["cameras"]}
    assert all(set(c) == {"camera", "name", "lat", "lon", "facing"} for c in pc.values())
    assert (pc["creek"]["lat"], pc["creek"]["lon"], pc["creek"]["facing"]) == (33.3, -108.45, 270)
    assert pc["north"]["facing"] is None
    season = client.get("/web/api/season", headers=ADMIN).json()       # the web app's Cameras card reads this
    assert next(c for c in season["cameras"] if c["camera"] == "creek")["facing"] == 270


def test_the_admin_season_follows_a_facing_change(cams):
    client, _ = cams
    assert next(c for c in client.get("/web/api/season", headers=ADMIN).json()["cameras"]
                if c["camera"] == "creek")["facing"] is None
    client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"facing": 90})
    assert next(c for c in client.get("/web/api/season", headers=ADMIN).json()["cameras"]
                if c["camera"] == "creek")["facing"] == 90                # not the cached season from before


# --------------------------------------------------------------------------- never to a share key
NEVER = {"facing", "lat", "lon"}


@pytest.mark.parametrize("who", ["full", "fc_only", "act_only", "one_cam", "photos", "one_cam_photos"])
def test_no_share_key_gets_facing_or_locations(world, service, who):
    client, hdr = world["client"], world[who]
    for cam in ("north", "south", "creek"):
        assert client.patch(f"/api/v1/cameras/{cam}", headers=ADMIN,
                            json={"facing": 137, "lat": 33.123456, "lon": -108.654321}).status_code == 200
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
    assert "window.chfFacing.html(c.facing)" in js and "window.chfFacing.read(f)" in js
    assert 'if (facing !== (c.facing == null ? null : c.facing)) body.facing = facing;' in js   # only a change is sent
    page = client.get("/").text
    assert page.index("static/unsaved.js") < page.index("static/app.js")
    assert page.index("static/facing.js") < page.index("static/app.js")
    assert client.get("/static/facing.js").status_code == 200


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_facing_control_parts():
    """Slider and number box from one value; the plain-words hint; what the form sends."""
    js = ("globalThis.window = globalThis; require(%s); const F = window.chfFacing;"
          "console.log(JSON.stringify({words: [0, 22, 23, 45, 90, 135, 180, 270, 315, 338, 359, 360, '', '400', '4.5', 'NE']"
          ".map(F.word), unset: F.html(null), set: F.html(135)}));" % json.dumps(str(WEBAPP / "facing.js")))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["words"] == ["faces north (N)", "faces north (N)", "faces northeast (NE)", "faces northeast (NE)",
                            "faces east (E)", "faces southeast (SE)", "faces south (S)", "faces west (W)",
                            "faces northwest (NW)", "faces north (N)", "faces north (N)", "faces north (N)", "not set",
                            *["use a whole number from 0 to 359"] * 3]
    u, s = out["unset"], out["set"]
    for h in (u, s):
        assert 'type="range" name="facing_range" min="0" max="359" step="1"' in h and "data-nodirty" in h
        assert 'type="number" name="facing" min="0" max="359" step="1"' in h and 'name="facing_set"' in h
        assert "0 = north, 90 = east, 180 = south, 270 = west" in h and "http" not in h.replace('xmlns="http', "")
    assert 'class="facing unset"' in u and 'value=""' in u and "checked" not in u and ">not set<" in u
    assert 'class="facing"' in s and 'value="135"' in s and " checked" in s and "rotate(135)" in s
    assert ">faces southeast (SE)<" in s and 'aria-valuetext="135 degrees, faces southeast (SE)"' in s


@pytest.mark.skipif(not (shutil.which("node") and (TOOLS / "node_modules" / "playwright").is_dir()),
                    reason="browser check: needs node and Playwright (tools/screenshots/shoot.sh installs it)")
def test_the_facing_control_in_a_browser():
    """Moving the slider (keys, mouse drag, touch) updates the number, the arrow and the hint; typing moves the slider;
    the tick sets or clears it; the "Not saved yet" marker follows. A throwaway browser, no server, no network."""
    env = {**os.environ, "NODE_PATH": str(TOOLS / "node_modules"), "PLAYWRIGHT_BROWSERS_PATH": str(TOOLS / "browsers")}
    r = subprocess.run(["node", str(Path(__file__).resolve().parents[1] / "tools" / "screenshots" / "facing_check.cjs"),
                        str(WEBAPP)], env=env, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0 and "Facing OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]
