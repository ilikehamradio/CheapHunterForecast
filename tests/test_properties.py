"""Properties: cameras grouped by hunting location, forecasts for any camera selection, per-property data."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import db, forecast
from chforecast.api import create_app

H = {"X-API-Token": "test-token"}
LOC = {"lat": 36.07, "lon": -84.87}      # every property needs a location (a demo spot: its typical rut date is Nov 24)


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def two_properties(client, service, source, days=20):
    """Property 1 ('Main property') has cameras north and south; property 2 ('River farm') has camera creek."""
    start = datetime(2026, 11, 1)
    for d in range(days):
        source.add(f"north/{d:02d}.jpg", start + timedelta(days=d, hours=6))
        source.add(f"south/{d:02d}.jpg", start + timedelta(days=d, hours=6, minutes=10))   # same deer, 10 min later
        source.add(f"creek/{d:02d}.jpg", start + timedelta(days=d, hours=6, minutes=5))
        source.add(f"creek/{d:02d}b.jpg", start + timedelta(days=d, hours=17))
    service.poll_once()
    service.work_once()
    pid = client.post("/api/v1/properties", headers=H, json={"name": "River farm", **LOC}).json()["property_id"]
    assert client.patch("/api/v1/cameras/creek", headers=H, json={"property_id": pid}).status_code == 200
    return pid


def test_new_install_has_one_default_property(client):
    props = client.get("/api/v1/properties", headers=H).json()
    assert [(p["property_id"], p["name"], p["default"]) for p in props] == [(1, "Main property", True)]
    assert client.delete("/api/v1/properties/1", headers=H).status_code == 409


def test_visits_never_span_properties(client, service, source):
    pid = two_properties(client, service, source)
    v = client.get("/api/v1/visits", headers=H, params={"from": "2026-11-03", "to": "2026-11-04"}).json()
    # north + south 10 min apart are one visit on property 1; creek at 06:05 is its own visit on property 2
    by_prop = sorted((x["property_id"], x["cameras"]) for x in v)
    assert by_prop == [(1, ["north", "south"]), (pid, ["creek"]), (pid, ["creek"])]


def test_forecast_for_any_selection(client, service, source):
    pid = two_properties(client, service, source)
    forecast.rebuild(service.reader(), service.settings)
    everything = client.get("/api/v1/forecast", headers=H).json()
    assert everything["selection"]["all"] and everything["selection"]["properties"] == [1, pid]
    assert [p["property_id"] for p in everything["properties"]] == [1, pid]
    assert everything["animals"]["doe"]["n_visits"] == 20 + 40     # one per day on 1, two per day on 2
    one = client.get("/api/v1/forecast", headers=H, params={"properties": str(pid)}).json()
    assert one["selection"]["cameras"] == ["creek"] and one["animals"]["doe"]["n_visits"] == 40
    cam = client.get("/api/v1/forecast", headers=H, params={"cameras": "north"}).json()
    assert cam["selection"]["cameras"] == ["north"] and cam["animals"]["doe"]["n_visits"] == 20
    mixed = client.get("/api/v1/forecast", headers=H, params={"cameras": "north", "properties": str(pid)}).json()
    assert mixed["selection"]["cameras"] == ["creek", "north"] and mixed["selection"]["properties"] == [1, pid]
    assert client.get("/api/v1/forecast", headers=H, params={"cameras": "nope"}).status_code == 404
    assert client.get("/api/v1/forecast", headers=H, params={"properties": "x"}).status_code == 422


def test_fit_days_are_calendar_days_not_added_up_per_property(client, service, source):
    # "How it works" said "… hours over 191 days" for a 61-day season at three properties: the top-level fit_days
    # added each property's days together (QA round 2). It counts calendar days; each property keeps its own.
    pid = two_properties(client, service, source)
    forecast.rebuild(service.reader(), service.settings)
    f = client.get("/api/v1/forecast", headers=H).json()
    per = {p["property_id"]: p["fit_days"] for p in f["properties"]}
    assert per[1] == per[pid] and per[1] >= 20
    assert f["fit_days"] == per[1]
    assert f["fit_hours"] == sum(p["fit_hours"] for p in f["properties"])


def test_share_key_limited_to_a_property(client, service, source):
    pid = two_properties(client, service, source)
    forecast.rebuild(service.reader(), service.settings)
    key = client.post("/api/v1/share-keys", headers=H, json={"label": "Neighbor", "scopes": ["forecast", "activity"],
                                                            "properties": [pid]}).json()
    k = {"X-API-Token": key["token"]}
    props = client.get("/api/v1/properties", headers=k).json()
    assert [(p["property_id"], [c["camera"] for c in p["cameras"]]) for p in props] == [(pid, ["creek"])]
    assert "lat" not in props[0] and "note" not in props[0]
    fc = client.get("/api/v1/forecast", headers=k).json()            # default: everything the key can see
    assert fc["selection"]["cameras"] == ["creek"]
    assert client.get("/api/v1/forecast", headers=k, params={"properties": "1"}).status_code == 403
    assert client.get("/api/v1/forecast", headers=k, params={"cameras": "north"}).status_code == 403
    assert {x["camera"] for x in client.get("/api/v1/sightings", headers=k).json()} == {"creek"}
    # a camera moved onto the property later is covered too
    client.patch("/api/v1/cameras/south", headers=H, json={"property_id": pid})
    assert client.get("/api/v1/forecast", headers=k).json()["selection"]["cameras"] == ["creek", "south"]
    # a property a key uses can't be deleted out from under it
    client.patch("/api/v1/cameras/creek", headers=H, json={"property_id": 1})
    client.patch("/api/v1/cameras/south", headers=H, json={"property_id": 1})
    assert client.delete(f"/api/v1/properties/{pid}", headers=H).status_code == 409


def test_property_crud_and_camera_location(client, service, source):
    r = client.post("/api/v1/properties", headers=H, json={"name": "Ridge", "lat": 38.5})
    assert r.status_code == 422                                     # both or neither
    pid = client.post("/api/v1/properties", headers=H, json={"name": "Ridge", "lat": 38.5, "lon": -90.4}).json()["property_id"]
    # a location can't be taken away again: said in plain words, and nothing is saved (not the new name either)
    r = client.patch(f"/api/v1/properties/{pid}", headers=H, json={"name": "North ridge", "lat": None, "lon": None})
    assert r.status_code == 422 and r.json()["detail"].startswith("Every property needs its location: sunrise, sunset")
    r = client.patch(f"/api/v1/properties/{pid}", headers=H, json={"name": "North ridge"})
    assert r.json()["name"] == "North ridge" and (r.json()["lat"], r.json()["lon"]) == (38.5, -90.4)
    source.add("stand/a.jpg", datetime(2026, 11, 1, 7))
    service.poll_once()
    service.work_once()
    r = client.patch("/api/v1/cameras/stand", headers=H, json={"lat": 38.51, "lon": -90.41, "property_id": pid})
    assert (r.json()["lat"], r.json()["property_id"]) == (38.51, pid)
    assert client.delete(f"/api/v1/properties/{pid}", headers=H).status_code == 409   # has a camera
    client.patch("/api/v1/cameras/stand", headers=H, json={"property_id": 1})
    assert client.delete(f"/api/v1/properties/{pid}", headers=H).status_code == 204
    assert client.patch("/api/v1/cameras/stand", headers=H, json={"property_id": 99}).status_code == 404


def test_refills_and_feeders_are_per_property(client):
    pid = client.post("/api/v1/properties", headers=H, json={"name": "River farm", **LOC}).json()["property_id"]
    client.post("/api/v1/refills", headers=H, json={"ts": "2026-11-02T08:00", "property_id": pid})
    client.post("/api/v1/refills", headers=H, json={"ts": "2026-11-03T08:00"})
    assert [r["property_id"] for r in client.get("/api/v1/refills", headers=H, params={"property": pid}).json()] == [pid]
    body = {"enabled": True, "since": "2026-10-01", "times": ["06:30"], "seconds": 5}
    assert client.put("/api/v1/feeder", headers=H, params={"property": pid}, json=body).status_code == 200
    assert client.get("/api/v1/feeder", headers=H, params={"property": pid}).json()["enabled"] is True
    assert client.get("/api/v1/feeder", headers=H).json()["enabled"] is False
    assert client.post("/api/v1/refills", headers=H, json={"ts": "2026-11-02T08:00", "property_id": 99}).status_code == 404


def test_season_stats_follow_the_selection(client, service, source):
    pid = two_properties(client, service, source, days=5)
    all_ = client.get("/web/api/season", headers=H).json()
    creek = client.get("/web/api/season", headers=H, params={"properties": str(pid)}).json()
    assert all_["tiles"]["photos"] == 20 and creek["tiles"]["photos"] == 10
    assert creek["focus_property"] == pid and creek["selection"]["cameras"] == ["creek"]
    assert [p["name"] for p in all_["properties"]] == ["Main property", "River farm"]
    # the week grid's per-property tabs: each selected property's coming week and feeder
    assert sorted(all_["week"]) == ["1", str(pid)] and len(all_["week"]["1"]) == 8
    assert list(creek["week"]) == [str(pid)] and list(creek["feeders"]) == [str(pid)]
    client.put("/api/v1/feeder", headers=H, params={"property": pid},
               json={"enabled": True, "since": "2026-10-01", "times": ["06:30"]})
    again = client.get("/web/api/season", headers=H).json()     # the cache notices feeder changes
    assert again["feeders"][str(pid)]["times"] == ["06:30"] and again["feeder"]["enabled"] is False


def test_v1_database_migrates(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO meta VALUES ('schema_version', '1'), ('forecast_wx_fetched', '2026-01-01T00:00:00');
        CREATE TABLE cameras (camera TEXT PRIMARY KEY, name TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
            clock TEXT NOT NULL DEFAULT 'local', offset_hours REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
        INSERT INTO cameras (camera, name, created_at) VALUES ('feeder', 'Feeder', '2026-01-01');
        CREATE TABLE visits (visit_id INTEGER PRIMARY KEY, start_ts TEXT NOT NULL, end_ts TEXT NOT NULL,
            photos INTEGER NOT NULL, animals_max TEXT NOT NULL, bucks INTEGER NOT NULL, does INTEGER NOT NULL,
            best_photo_id INTEGER, cameras TEXT NOT NULL);
        CREATE TABLE refills (refill_id INTEGER PRIMARY KEY, ts TEXT NOT NULL, note TEXT NOT NULL DEFAULT '');
        INSERT INTO refills (ts) VALUES ('2026-11-01T08:00:00');
        CREATE TABLE feeder (id INTEGER PRIMARY KEY CHECK (id = 1), enabled INTEGER NOT NULL DEFAULT 0, since TEXT,
            times TEXT NOT NULL DEFAULT '[]', seconds INTEGER);
        INSERT INTO feeder VALUES (1, 1, '2026-10-01', '["06:30"]', 6);
        CREATE TABLE weather_hourly (ts TEXT PRIMARY KEY, temp_f REAL, humidity REAL, precip_in REAL,
            pressure_hpa REAL, cloud_pct REAL, wind_mph REAL, final INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE weather_forecast (ts TEXT PRIMARY KEY, temp_f REAL, precip_in REAL, pressure_hpa REAL,
            cloud_pct REAL, wind_mph REAL, fetched_at TEXT NOT NULL);
        CREATE TABLE forecasts (forecast_id INTEGER PRIMARY KEY, built_at TEXT NOT NULL, data_as_of TEXT,
            payload TEXT NOT NULL);
        CREATE TABLE share_keys (key_id INTEGER PRIMARY KEY, label TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,
            hint TEXT NOT NULL, scopes TEXT NOT NULL, cameras TEXT, created_at TEXT NOT NULL, last_used_at TEXT);
    """)
    con.close()
    con = db.init(path)
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION) and db.get_meta(con, "forecast_wx_fetched") is None
    assert con.execute("SELECT property_id FROM cameras").fetchone()[0] == 1
    assert con.execute("SELECT property_id FROM refills").fetchone()[0] == 1
    assert tuple(con.execute("SELECT enabled, since, seconds FROM feeders WHERE property_id = 1").fetchone()) == (1, "2026-10-01", 6)
    assert con.execute("SELECT name FROM properties").fetchone()[0] == "Main property"
    assert "point" in {r[1] for r in con.execute("PRAGMA table_info(weather_hourly)")}
    assert "feeder" not in {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    db.init(path).close()                                             # running again changes nothing


def test_deer_sex_unknown_gets_a_forecast(client, service, source):
    """"deer" (sex unknown) is a deer label but was in no forecast group, so it never got a forecast."""
    start = datetime(2026, 11, 1)
    for d in range(20):
        source.add(f"north/{d:02d}.jpg", start + timedelta(days=d, hours=6))
        source.add(f"north/{d:02d}b.jpg", start + timedelta(days=d, hours=17))
    service.poll_once()
    service.work_once()
    with service.writer() as c:      # the evening photos become "deer (sex unknown)"
        c.execute("UPDATE sightings SET label = 'deer' WHERE ts LIKE '%T17:%'")
    forecast.rebuild(service.reader(), service.settings)
    f = client.get("/api/v1/forecast", headers=H).json()
    assert f["animals"]["deer"]["n_visits"] == 20 >= forecast.MIN_VISITS
    assert f["animals"]["deer"]["name"] == "Deer (sex unknown)"
    assert f["animals"]["doe"]["n_visits"] == 20 and f["animals"]["deer_all"]["n_visits"] == 40
    # every animal the web app's selector offers has a forecast or a note saying why not
    season = client.get("/web/api/season", headers=H).json()
    assert "deer" in season["groups"]
    for g in season["groups"]:
        assert g in f["animals"] or g in f["skipped"], g


def test_every_selector_option_maps_to_a_forecast_group():
    from chforecast import web
    from chforecast.models import LABELS
    every = set(LABELS)
    assert set(web.group_defs(every)) <= set(forecast.group_defs(every))
    for lab in LABELS:
        assert set(web.group_defs({lab})) <= set(forecast.group_defs({lab})), lab
    assert "deer" in forecast.GROUPS and "none" not in forecast.group_defs(every)


def test_skipped_group_note_says_why(client, service, source):
    start = datetime(2026, 11, 1)
    for d in range(3):
        source.add(f"north/{d:02d}.jpg", start + timedelta(days=d, hours=6))
    service.poll_once()
    service.work_once()
    forecast.rebuild(service.reader(), service.settings)
    f = client.get("/api/v1/forecast", headers=H).json()
    sk = f["skipped"]["doe"]
    assert "doe" not in f["animals"] and sk["reason"] == "few_visits" and sk["n_visits"] == 3
    assert sk["note"].startswith("Not enough doe visits to forecast yet (3 so far; it takes about 12)")
    assert f["skipped"]["deer_all"]["note"].startswith("Not enough deer visits")      # "Any deer" -> "deer"
    assert forecast.skip_note("Any animal", 0, "few_visits").startswith("Not enough animal visits")
    every = forecast.skip_note("Deer (sex unknown)", 400, "every_hour")
    assert "not enough" not in every.lower() and "every hour the cameras were running" in every
    assert every.startswith("No forecast for deer (sex unknown):")


def test_group_with_a_visit_in_every_hour_is_skipped_as_every_hour(monkeypatch, client, service, source):
    start = datetime(2026, 11, 1)
    for d in range(20):
        source.add(f"north/{d:02d}.jpg", start + timedelta(days=d, hours=6))
    service.poll_once()
    service.work_once()
    # the camera "ran" only in the hours it took a photo: every running hour has a visit
    monkeypatch.setattr(forecast.M, "active_hours", lambda ts, zone=None: sorted({t.replace(minute=0, second=0) for t in ts}))
    f = forecast.build(service.reader(), service.settings)
    assert "doe" not in f["animals"] and f["skipped"]["doe"]["reason"] == "every_hour"
    assert f["skipped"]["doe"]["n_visits"] == 20 and "not enough" not in f["skipped"]["doe"]["note"].lower()


def _loc(client):
    st = client.get("/api/v1/status", headers=H).json()
    return st["location_set"], st["properties_without_location"]


def test_location_set_counts_property_locations_not_just_the_default(client, service, source):
    """location_set (the app's "No location set" note) is true when weather works at every property with cameras:
    its own location, or the server default to fall back on. Made-up coordinates only."""
    source.add("north/00.jpg", datetime(2026, 11, 1, 6))
    service.poll_once()
    assert _loc(client) == (False, ["Main property"])                    # neither
    client.patch("/api/v1/properties/1", headers=H, json={"lat": 33.3, "lon": -108.45})
    assert _loc(client) == (True, [])                                    # only the property's own
    client.patch("/api/v1/properties/1", headers=H, json={"lat": None, "lon": None})
    client.put("/web/api/admin/settings", headers=H, json={"lat": 33.3, "lon": -108.45})
    assert _loc(client) == (True, [])                                    # only the default


def test_location_set_false_when_one_property_lacks_one(client, service, source):
    pid = two_properties(client, service, source)
    client.patch(f"/api/v1/properties/{pid}", headers=H, json={"lat": 33.3, "lon": -108.45})
    assert _loc(client) == (False, ["Main property"])                    # named for the admin
    season = client.get("/web/api/season", headers=H, params={"properties": str(pid)}).json()
    assert season["location_set"] and season["properties_without_location"] == []
    season = client.get("/web/api/season", headers=H).json()
    assert not season["location_set"] and season["properties_without_location"] == ["Main property"]
    # a share key never gets the admin status (or other properties' names); the helper keeps to a key's cameras
    key = client.post("/api/v1/share-keys", headers=H, json={"label": "Neighbor", "scopes": ["forecast"],
                                                            "properties": [pid]}).json()
    assert client.get("/api/v1/status", headers={"X-API-Token": key["token"]}).status_code in (401, 403)
    from chforecast import places
    assert places.missing_locations(service.reader(), service.settings, {"creek"}) == []
    assert places.missing_locations(service.reader(), service.settings, {"north"}) == ["Main property"]


def test_week_weather_comes_from_the_property_with_photos(client, service, source):
    """The week grid's Weather column read the season's focus, the lowest property id with any camera: an empty
    camera on a property without a location left the column blank while the forecast (from the property with
    photos) had weather. The focus is now a property with photos; location_set ignores the empty camera."""
    source.add("north/00.jpg", datetime(2026, 11, 1, 6))
    service.poll_once()
    service.work_once()
    pid = client.post("/api/v1/properties", headers=H, json={"name": "Ridge", "lat": 33.3, "lon": -108.45}).json()["property_id"]
    client.patch("/api/v1/cameras/north", headers=H, json={"property_id": pid})
    t0 = datetime.now(service.settings.zone).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    with service.writer() as con:
        con.execute("INSERT INTO cameras (camera, property_id, name, created_at) VALUES ('empty', 1, 'Empty', '2026-11-01T00:00:00')")   # no photos yet
        con.executemany("INSERT INTO weather_forecast VALUES ('33.3,-108.5', ?, ?, 0, 1015, 50, 8, 'x', NULL)",
                        [((t0 + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00"), 40 + h % 24) for h in range(24 * 8)])
    season = client.get("/web/api/season", headers=H).json()
    assert season["focus_property"] == pid and season["location_set"]
    assert season["days"][t0.date().isoformat()][1] is not None          # the Weather column's high
    assert _loc(client) == (True, [])


def test_why_a_property_cant_be_deleted_is_said_up_front(client, service, source):
    # the web app grays out Delete with the reason, instead of asking first and then being refused
    pid = two_properties(client, service, source)
    props = {p["property_id"]: p for p in client.get("/api/v1/properties", headers=H).json()}
    assert "first property" in props[1]["delete_blocked"]
    assert props[pid]["delete_blocked"] == "move this property's cameras to another property first"
    r = client.delete(f"/api/v1/properties/{pid}", headers=H)
    assert r.status_code == 409 and r.json()["detail"] == props[pid]["delete_blocked"]
    client.patch("/api/v1/cameras/creek", headers=H, json={"property_id": 1})
    client.post("/api/v1/share-keys", headers=H, json={"label": "friend", "scopes": ["forecast"], "properties": [pid]})
    why = {p["property_id"]: p for p in client.get("/api/v1/properties", headers=H).json()}[pid]["delete_blocked"]
    assert why and "friend" in why
    assert client.delete(f"/api/v1/properties/{pid}", headers=H).json()["detail"] == why
    k = client.get("/api/v1/share-keys", headers=H).json()["keys"][0]
    assert client.delete(f"/api/v1/share-keys/{k['key_id']}", headers=H).status_code == 204
    assert {p["property_id"]: p for p in client.get("/api/v1/properties", headers=H).json()}[pid]["delete_blocked"] is None
    assert client.delete(f"/api/v1/properties/{pid}", headers=H).status_code == 204


def test_each_property_has_its_own_rut_peak(client, service, source, monkeypatch):
    from chforecast import fcmodel as M
    pid = two_properties(client, service, source)
    asked = []
    monkeypatch.setattr(service, "request_selfcheck", lambda urgent=False: asked.append(urgent))
    # the first property has no location (and the server none): no date. River farm got its state's typical date
    assert [p["rut_peak"] for p in client.get("/api/v1/properties", headers=H).json()] == ["", "11-24"]
    for bad in ("13-01", "11/10", "soon", "2-30"):
        assert client.patch(f"/api/v1/properties/{pid}", headers=H, json={"rut_peak": bad}).status_code == 422
    r = client.patch(f"/api/v1/properties/{pid}", headers=H, json={"rut_peak": "2026-11-5"})
    assert r.status_code == 200 and r.json()["rut_peak"] == "11-05" and asked == [True]   # checked again at once
    assert client.patch(f"/api/v1/properties/{pid}", headers=H, json={"rut_peak": "11-05"}).status_code == 200
    assert asked == [True]                                # unchanged: no new check
    assert client.patch(f"/api/v1/properties/{pid}", headers=H, json={"name": "River farm"}).status_code == 200
    assert client.get("/api/v1/properties", headers=H).json()[1]["rut_peak"] == "11-05"   # kept when not sent
    con = db.connect(service.settings.db_path)
    blocks = {b.pl.property_id: b for b in M.gather(con, service.settings, {"north", "south", "creek"})}
    assert blocks[pid].dates["rut"] == (11, 5) and blocks[1].dates["rut"] is None
    assert blocks[pid].rows[0]["rut"] == "peak rut" and blocks[1].rows[0]["rut"] is None   # no date: no rut stretch
    f = forecast.build(con, service.settings)
    # the note names the screen that sets it (no dead end)
    assert "Main property: no rut date, so the forecast leaves the rut out. Enter one in Settings → Cameras & " \
           "properties → Properties if you know it." in f["notes"]
    assert not [n for n in f["notes"] if n.startswith("River farm: no rut date")]
    service.settings.rut_peak = "11-20"                   # the server-wide date: the fallback
    blocks = {b.pl.property_id: b for b in M.gather(con, service.settings, {"north", "south", "creek"})}
    assert blocks[pid].dates["rut"] == (11, 5) and blocks[1].dates["rut"] == (11, 20)
    assert not [n for n in forecast.build(con, service.settings)["notes"] if "no rut date" in n]
    con.execute("UPDATE properties SET rut_peak = 'junk' WHERE property_id = ?", (pid,))   # never a crash
    con.commit()
    assert {b.pl.property_id: b for b in M.gather(con, service.settings, {"creek"})}[pid].dates["rut"] == (11, 20)
    # "" (an older client's "clear"): back to the typical date for where it is
    assert client.patch(f"/api/v1/properties/{pid}", headers=H, json={"rut_peak": ""}).json()["rut_peak"] == "11-24"


def test_schema_18_gets_a_rut_peak_per_property_and_runs_twice(tmp_path):
    from tests.oldschema import drop_columns
    path = tmp_path / "old.db"
    con = db.init(path)
    drop_columns(con, "properties", "rut_peak", "rut_source", "rut_preset", "rut_region")
    with con:
        con.execute("UPDATE meta SET value = '18' WHERE key = 'schema_version'")
    con.close()
    con = db.init(path)
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION)
    assert con.execute("SELECT name, rut_peak FROM properties WHERE property_id = 1").fetchone()[:] == ("Main property", "")
    db._migrate_18_to_19(con)
    assert [r[1] for r in con.execute("PRAGMA table_info(properties)")].count("rut_peak") == 1
    con.close()
