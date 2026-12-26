"""A11/F16 "I was at a camera": a logged trip says which camera and what was done (both optional, so older apps
still work), keeps the property-wide "since people were there" input of the forecast, and old rows survive."""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from chforecast import db, forecast
from chforecast.api import create_app

from .test_properties import two_properties

H = {"X-API-Token": "test-token"}


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def test_older_app_posting_the_old_fields_still_works(client):
    r = client.post("/api/v1/refills", headers=H, json={"ts": "2026-11-02T08:00:00", "note": "50 lb"})
    assert r.status_code == 201
    assert r.json() == {"refill_id": r.json()["refill_id"], "property_id": 1, "ts": "2026-11-02T08:00:00",
                        "note": "50 lb", "camera": None, "kind": ""}
    row = client.get("/api/v1/refills", headers=H).json()[0]
    assert (row["camera"], row["kind"], row["note"], row["property_id"]) == (None, "", "50 lb", 1)
    # the app before A11 sent ts and note with property_id
    pid = client.post("/api/v1/properties", headers=H, json={"name": "River farm", "lat": 36.07, "lon": -84.87}).json()["property_id"]
    r = client.post("/api/v1/refills", headers=H, json={"ts": "2026-11-03T08:00:00", "note": "", "property_id": pid})
    assert r.status_code == 201 and r.json()["property_id"] == pid


def test_camera_and_kind(client, service, source):
    pid = two_properties(client, service, source, days=3)
    r = client.post("/api/v1/refills", headers=H, json={"ts": "2026-11-02T12:00:00", "camera": "creek", "kind": "card"})
    assert r.status_code == 201
    assert (r.json()["property_id"], r.json()["camera"], r.json()["kind"]) == (pid, "creek", "card")
    # the camera's property, also when the same property is sent along
    assert client.post("/api/v1/refills", headers=H, json={"ts": "2026-11-02T13:00:00", "camera": "creek",
                                                          "property_id": pid, "kind": "refill"}).status_code == 201
    got = client.get("/api/v1/refills", headers=H, params={"property": pid}).json()
    assert [(x["camera"], x["kind"]) for x in got] == [("creek", "refill"), ("creek", "card")]
    # a camera on another property than the one sent, an unknown camera, an unknown kind
    assert client.post("/api/v1/refills", headers=H, json={"ts": "2026-11-02T12:00:00", "camera": "creek",
                                                          "property_id": 1}).status_code == 422
    assert client.post("/api/v1/refills", headers=H, json={"ts": "2026-11-02T12:00:00", "camera": "nope"}).status_code == 404
    for kind in ("stalking", "CARD", " card"):
        assert client.post("/api/v1/refills", headers=H, json={"ts": "2026-11-02T12:00:00", "kind": kind}).status_code == 422
    assert client.post("/api/v1/refills", headers=H, json={"ts": "2026-11-02T12:00:00", "camera": ""}).status_code == 422
    for kind in ("check", "other", ""):
        assert client.post("/api/v1/refills", headers=H, json={"ts": "2026-11-02T12:00:00", "kind": kind}).status_code == 201


def test_share_keys_never_reach_the_visit_log(client):
    k = client.post("/api/v1/share-keys", headers=H, json={"label": "buddy", "scopes": ["forecast", "activity"]}).json()
    g = {"X-API-Token": k["token"]}
    assert client.get("/api/v1/refills", headers=g).status_code in (401, 403)
    assert client.post("/api/v1/refills", headers=g, json={"ts": "2026-11-02T12:00:00", "camera": "x"}).status_code in (401, 403)
    assert client.get("/web/api/season", headers=g).json().get("people", []) == []


def test_a_camera_visit_counts_for_its_whole_property_in_the_forecast(client, service, source, monkeypatch):
    pid = two_properties(client, service, source, days=12)
    when = "2026-11-05T12:00:00"
    client.post("/api/v1/refills", headers=H, json={"ts": when, "camera": "creek", "kind": "card"})
    seen = []
    real = forecast.M.since_people
    monkeypatch.setattr(forecast.M, "since_people", lambda h, people: seen.append(tuple(people)) or real(h, people))
    con = service.reader()
    forecast.build(con, service.settings, cameras=["creek"])
    t = datetime.fromisoformat(when)
    assert seen and all(t in p for p in seen)          # the creek property's hours count from the logged visit
    seen.clear()
    forecast.build(con, service.settings, cameras=["north"])
    assert seen and not any(t in p for p in seen)      # the other property's don't
    # and the Season log's people (the owner's ● and day panel) for the creek property
    season = client.get("/web/api/season", headers=H, params={"properties": str(pid)}).json()
    assert when in season["people"]
    main = client.get("/web/api/season", headers=H, params={"properties": "1"}).json()
    assert when not in main["people"]


def test_v14_database_migrates_keeping_old_visits(tmp_path):
    path = tmp_path / "v14.db"
    con = db.init(path)
    con.executescript("""
        DROP TABLE refills;
        CREATE TABLE refills (refill_id INTEGER PRIMARY KEY, property_id INTEGER NOT NULL DEFAULT 1,
            ts TEXT NOT NULL, note TEXT NOT NULL DEFAULT '');
        INSERT INTO refills (property_id, ts, note) VALUES (1, '2026-11-01T08:00:00', 'Swapped SD card');
        UPDATE meta SET value = '14' WHERE key = 'schema_version';
    """)
    con.close()
    con = db.init(path)
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION)
    row = con.execute("SELECT property_id, ts, note, camera, kind FROM refills").fetchone()
    assert tuple(row) == (1, "2026-11-01T08:00:00", "Swapped SD card", None, "")
    con.close()
    db._migrate_14_to_15(db.connect(path))                             # running it again changes nothing
    db.init(path).close()
