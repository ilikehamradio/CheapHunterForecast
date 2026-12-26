from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast.api import create_app

H = {"Authorization": "Bearer test-token"}


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def test_health_is_open_everything_else_needs_token(client):
    assert client.get("/api/v1/health").json()["ok"]
    assert client.get("/api/v1/status").status_code == 401
    assert client.get("/api/v1/status", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/api/v1/status", headers=H).status_code == 200
    # alternate header, for proxies that use HTTP Basic auth in front of the API
    both = {"Authorization": "Basic dXNlcjpwYXNz", "X-API-Token": "test-token"}
    assert client.get("/api/v1/status", headers=both).status_code == 200


def test_status_visits_and_forecast(client, service, source):
    start = datetime(2026, 11, 1)
    for d in range(20):                       # a dawn visit every day for 20 days
        source.add(f"feeder/{d:02d}.jpg", start + timedelta(days=d, hours=6))
        source.add(f"feeder/{d:02d}b.jpg", start + timedelta(days=d, hours=14))
    service.poll_once()
    service.work_once()
    st = client.get("/api/v1/status", headers=H).json()
    assert st["queue"]["done"] == 40 and st["queue"]["pending"] == 0
    assert st["cameras"][0]["camera"] == "feeder"
    v = client.get("/api/v1/visits", headers=H, params={"from": "2026-11-05", "to": "2026-11-06"}).json()
    assert len(v) == 2 and v[0]["animals_max"] == {"doe": 1}
    s = client.get("/api/v1/sightings", headers=H, params={"label": "doe", "limit": 5}).json()
    assert len(s) == 5
    fc = client.get("/api/v1/forecast", headers=H).json()
    assert "doe" in fc["animals"] and fc["animals"]["doe"]["n_visits"] == 40
    assert client.get("/api/v1/forecast", headers=H, params={"animal": "bear"}).status_code == 404


def test_refills_feeder_and_camera_patch(client, service, source):
    r = client.post("/api/v1/refills", headers=H, json={"ts": "2026-11-02T08:00", "note": "50 lb"})
    assert r.status_code == 201
    rid = r.json()["refill_id"]
    assert client.get("/api/v1/refills", headers=H).json()[0]["note"] == "50 lb"
    assert client.delete(f"/api/v1/refills/{rid}", headers=H).status_code == 204
    assert client.post("/api/v1/refills", headers=H, json={"ts": "yesterday"}).status_code == 422

    body = {"enabled": True, "since": "2026-10-01", "times": ["06:30", "17:00"], "seconds": 6}
    assert client.put("/api/v1/feeder", headers=H, json=body).status_code == 200
    assert client.get("/api/v1/feeder", headers=H).json()["times"] == ["06:30", "17:00"]

    source.add("feeder/a.jpg", datetime(2026, 1, 10, 7))
    service.poll_once()
    service.work_once()
    r = client.patch("/api/v1/cameras/feeder", headers=H, json={"name": "Corn feeder", "clock": "always_dst"})
    assert r.json()["name"] == "Corn feeder"
    assert service.reader().execute("SELECT status FROM photos").fetchone()[0] == "done"    # times only: retime
    assert service.retime_pending
    assert client.patch("/api/v1/cameras/nope", headers=H, json={"name": "x"}).status_code == 404
    assert client.patch("/api/v1/cameras/feeder", headers=H, json={"clock": "bogus"}).status_code == 422


def test_camera_patch_with_unchanged_clock_keeps_photos(client, service, source):
    # regression: the web form always sends clock and offset, and any such PATCH reprocessed every photo
    source.add("feeder/a.jpg", datetime(2026, 1, 10, 7))
    service.poll_once()
    service.work_once()
    r = client.patch("/api/v1/cameras/feeder", headers=H,
                     json={"name": "Corn feeder", "note": "", "clock": "local", "offset_hours": 0})
    assert r.json()["name"] == "Corn feeder"
    assert service.reader().execute("SELECT status FROM photos").fetchone()[0] == "done"
    assert not service.retime_pending
    client.patch("/api/v1/cameras/feeder", headers=H, json={"offset_hours": 1})
    assert service.retime_pending
    service.work_once()
    assert tuple(service.reader().execute("SELECT status, ts FROM photos").fetchone()) == ("done", "2026-01-10T08:00:00")


def test_blank_names_are_refused_and_names_are_trimmed(client, service, source):
    # a camera, property or share key named "" or only spaces showed up as an empty chip in the week grid and an empty
    # Property cell in the Cameras table (QA round 2): the API refuses them, in plain words, and trims the rest
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6))
    service.poll_once()
    for blank in ("", "   "):
        r = client.patch("/api/v1/cameras/feeder", headers=H, json={"name": blank})
        assert r.status_code == 422 and r.json()["detail"] == "name: can't be empty"
        assert client.post("/api/v1/properties", headers=H, json={"name": blank}).status_code == 422
        assert client.patch("/api/v1/properties/1", headers=H, json={"name": blank}).status_code == 422
        r = client.post("/api/v1/share-keys", headers=H, json={"label": blank, "scopes": ["forecast"]})
        assert r.status_code == 422 and r.json()["detail"] == "label: can't be empty"
    cams = {c["camera"]: c["name"] for c in client.get("/api/v1/cameras", headers=H).json()}
    assert cams["feeder"].strip()
    assert client.patch("/api/v1/cameras/feeder", headers=H, json={"name": "  Creek  "}).json()["name"] == "Creek"
    assert client.post("/api/v1/properties", headers=H, json={"name": " River farm ", "lat": 36.07, "lon": -84.87}).json()["name"] == "River farm"
    key = client.post("/api/v1/share-keys", headers=H, json={"label": " Buddy ", "scopes": ["forecast"]}).json()
    assert key["label"] == "Buddy"
    k = key["key_id"]
    assert client.patch(f"/api/v1/share-keys/{k}", headers=H, json={"label": "  "}).status_code == 422
    assert client.patch(f"/api/v1/share-keys/{k}", headers=H, json={"label": "x" * 81}).json()["detail"] == "label: is too long"
    # leaving the name out still changes nothing else's name
    assert client.patch("/api/v1/cameras/feeder", headers=H, json={"note": "by the creek"}).json()["name"] == "Creek"


def test_sightings_get_the_weather_of_their_own_hour_and_property(client, service, source):
    # /sightings reads only the hours its rows fall in (P5): each row still gets its own hour at its own point,
    # an hour with no recorded weather gets nulls, and other recorded hours don't leak in
    from chforecast import places
    for i, (cam, h) in enumerate([("north", 6), ("north", 7), ("south", 6), ("south", 9)]):
        source.add(f"{cam}/{i}.jpg", datetime(2026, 11, 3, h, 10 + i))   # distinct times: not duplicates
    service.poll_once()
    service.work_once()
    pid = client.post("/api/v1/properties", headers=H, json={"name": "South", "lat": 36.07, "lon": -84.87}).json()["property_id"]
    assert client.patch("/api/v1/cameras/south", headers=H, json={"property_id": pid}).status_code == 200
    client.patch("/api/v1/properties/1", headers=H, json={"lat": 33.30, "lon": -108.45})
    con = service.reader()
    pls = places.places(con, service.settings)
    n, s_ = pls[1].point, pls[pid].point
    assert n and s_ and n != s_
    with service.writer() as c:
        rows = [(n, "2026-11-03T06:00", 40.0), (n, "2026-11-03T07:00", 41.0), (n, "2026-11-03T09:00", 99.0),
                (s_, "2026-11-03T06:00", 50.0)]          # south 09:00: none recorded
        rows += [(n, f"2025-01-{d:02d}T{h:02d}:00", -1.0) for d in range(1, 29) for h in range(24)]
        c.executemany("INSERT OR REPLACE INTO weather_hourly (point, ts, temp_f) VALUES (?, ?, ?)", rows)
    got = {(x["camera"], x["ts"][11:13]): x["air_temp_f"] for x in client.get("/api/v1/sightings", headers=H).json()}
    assert got == {("north", "06"): 40.0, ("north", "07"): 41.0, ("south", "06"): 50.0, ("south", "09"): None}
