"""No location saved: the real cause is named (pct_reason "no_location"), never "Not reliable yet"; camera spots are
used when nothing else is set; a location change checks the forecast again at once. Settings as a real owner may
leave them: no default location, no property location, the default time zone, an old stored check."""
import shutil
import threading
import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import db, forecast, pipeline, places, selfcheck
from chforecast.api import create_app
from chforecast.config import Settings
from tests.test_forecast_accuracy import demo  # noqa: F401  (the module's demo season)

ADMIN = {"Authorization": "Bearer test-token"}


def bare(d, **kw):
    """The user's real setup: nothing saved in Location & time (the time zone left at its default)."""
    return Settings(data_dir=d, weather_enabled=False, **kw)


def strip_locations(con, cameras=True):
    with con:
        con.execute("UPDATE properties SET lat = NULL, lon = NULL")
        if cameras:
            con.execute("UPDATE cameras SET lat = NULL, lon = NULL")


@pytest.fixture
def copy(demo, tmp_path):  # noqa: F811
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    return db.connect(tmp_path / "forecast.db"), tmp_path


# ------------------------------------------------------------------ places: the fallback order
def test_no_location_anywhere_means_none(copy):
    con, d = copy
    strip_locations(con)
    s = bare(d)
    assert all(p.lat is None and p.source is None for p in places.places(con, s).values())
    assert places.default_location(con, s) == (None, None, None)
    assert places.missing_locations(con, s)                         # named, for the banner


def test_camera_spots_are_used_when_nothing_else_is_set(copy):
    con, d = copy
    strip_locations(con, cameras=False)                              # the demo's cameras have spots
    s = bare(d)
    pls = places.places(con, s)
    assert all(p.source == "cameras" and p.has_location and not p.own_location for p in pls.values())
    lat, lon, src = places.default_location(con, s)
    assert src == "cameras" and 33 < lat < 34 and -109 < lon < -108
    assert places.missing_locations(con, s) == []
    # a saved default wins over the cameras; a property's own location wins over both
    s2 = bare(d, lat=36.07, lon=-84.87)
    assert {p.source for p in places.places(con, s2).values()} == {"default"}
    with con:
        con.execute("UPDATE properties SET lat = 33.3, lon = -108.4 WHERE property_id = 1")
    assert places.places(con, s2)[1].source == "own"


def test_a_property_without_located_cameras_uses_every_cameras_middle(copy):
    con, d = copy
    strip_locations(con)
    with con:
        pid = con.execute("INSERT INTO properties (name, created_at) VALUES ('Empty lease', '2026-01-01')").lastrowid
        cam = con.execute("SELECT camera FROM cameras LIMIT 1").fetchone()[0]
        con.execute("UPDATE cameras SET lat = 33.31, lon = -108.46 WHERE camera = ?", (cam,))
    p = places.places(con, bare(d))[pid]
    assert (p.lat, p.lon, p.source) == (33.31, -108.46, "cameras")


def test_no_cameras_at_all(tmp_path):
    con = db.init(tmp_path / "forecast.db")
    s = bare(tmp_path)
    assert places.default_location(con, s) == (None, None, None)
    assert forecast.build(con, s)["status"] == "no_data"


# ------------------------------------------------------------------ the forecast says why
def test_no_location_names_the_cause_not_not_reliable(copy):
    con, d = copy
    strip_locations(con)
    s = bare(d)
    with con:
        pipeline.relight(con, s)
    model = selfcheck.run(con, s)
    for g in model["groups"].values():   # as it failed on a real season (fixed 6 am to 6 pm light, no weather)
        g["show_pct"] = False
    selfcheck.save(con, model)
    f = forecast.build(con, s)
    assert f["location_missing"] is True
    assert f["animals"], f["skipped"]
    for g, a in f["animals"].items():
        assert not a["show_pct"]
        assert a["pct_reason"] == "no_location", g                   # never "not_reliable" or "checking"
        assert a["pct_note"] == forecast.PCT_NO_LOCATION and "Settings → Location & time" in a["pct_note"]
    assert any("Location & time" in n for n in f["notes"])
    assert all(p["location_set"] is False for p in f["properties"])
    # before the first check too: the real cause first
    with con:
        con.execute("DELETE FROM meta WHERE key = ?", (selfcheck.MODEL_META,))
    assert forecast.build(con, s)["animals"]["deer_all"]["pct_reason"] == "no_location"


def test_set_location_and_the_percentages_come_back(copy):
    """No location: Any deer fails the check. Set it (here: the cameras' spots are used): it passes again."""
    con, d = copy
    strip_locations(con)
    s = bare(d)
    selfcheck.save(con, selfcheck.run(con, s))
    without = selfcheck.load(con)["groups"]["deer_all"]["show_pct"]
    s = bare(d, lat=33.30, lon=-108.45)
    with con:
        pipeline.relight(con, s)
    assert selfcheck.due(con, s=s)                                   # the location changed since the check
    selfcheck.save(con, selfcheck.run(con, s))
    a = forecast.build(con, s)["animals"]["deer_all"]
    assert a["show_pct"] and a["pct_reason"] is None and not forecast.build(con, s)["location_missing"]
    assert not selfcheck.due(con, datetime.fromisoformat(selfcheck.load(con)["checked_at"]) + timedelta(hours=1), s=s)
    print("Any deer shown without a location:", without, "with:", a["show_pct"])


def test_the_setup_mark_changes_with_what_the_check_depends_on(copy):
    con, d = copy
    with con:        # two properties that borrow the server's location, as on a server from before it was required
        con.execute("UPDATE properties SET lat = NULL, lon = NULL WHERE property_id != 2")
    s = bare(d, lat=33.30, lon=-108.45, tz="America/Denver")
    m = selfcheck.setup_mark(con, s)
    assert m == selfcheck.setup_mark(con, s) and len(m) == 16           # a hash: no coordinates kept with the check
    assert selfcheck.setup_mark(con, bare(d, lat=33.40, lon=-108.45, tz="America/Denver")) != m
    assert selfcheck.setup_mark(con, bare(d, lat=33.30, lon=-108.45, tz="America/Chicago")) != m
    assert selfcheck.setup_mark(con, bare(d, lat=33.30, lon=-108.45, tz="America/Denver", visit_gap_minutes=45)) != m
    assert selfcheck.setup_mark(con, bare(d, lat=33.3001, lon=-108.45, tz="America/Denver")) == m   # ~10 m: same
    with con:        # a property's peak of the rut changed (an upgrade filled it in, the owner fine-tuned it)
        con.execute("UPDATE properties SET rut_peak = '11-02' WHERE property_id = 2")
    assert selfcheck.setup_mark(con, s) != m


def test_an_old_stored_check_without_a_setup_mark_runs_again(copy):
    con, d = copy
    s = bare(d, lat=33.30, lon=-108.45, tz="America/Denver")
    m = selfcheck.load(con)
    m.pop("setup", None)
    m["checked_at"] = db.now_local(s.zone)
    selfcheck.save(con, m)
    assert selfcheck.due(con, s=s)


# ------------------------------------------------------------------ a change checks again, within a minute
@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def calls_of(service, monkeypatch):
    calls = []
    monkeypatch.setattr(service, "request_forecast", lambda *a, **k: calls.append("forecast"))
    real = service.request_selfcheck
    monkeypatch.setattr(service, "request_selfcheck",
                        lambda urgent=False: (calls.append("selfcheck!" if urgent else "selfcheck"), real(urgent)))
    return calls


@pytest.mark.parametrize("body", [{"lat": 33.30, "lon": -108.45}, {"tz": "America/Chicago"}, {"visit_gap_minutes": 45}])
def test_saving_a_setting_the_check_depends_on_asks_for_it_now(client, service, monkeypatch, body):
    calls = calls_of(service, monkeypatch)
    r = client.put("/web/api/admin/settings", headers=ADMIN, json=body)
    assert r.status_code == 200, r.text
    assert "forecast" in calls and "selfcheck!" in calls
    assert service._selfcheck_urgent.is_set() and service._selfcheck_wanted.is_set()


def test_saving_other_settings_doesnt(client, service, monkeypatch):
    calls = calls_of(service, monkeypatch)
    assert client.put("/web/api/admin/settings", headers=ADMIN, json={"poll_minutes": 7}).status_code == 200
    assert "selfcheck!" not in calls


def test_a_property_location_asks_for_the_check(client, service, source, monkeypatch):
    calls = calls_of(service, monkeypatch)
    r = client.patch("/api/v1/properties/1", headers=ADMIN, json={"lat": 33.3, "lon": -108.45})
    assert r.status_code == 200 and calls[-2:] == ["forecast", "selfcheck!"]
    calls.clear()
    assert client.patch("/api/v1/properties/1", headers=ADMIN, json={"name": "Home"}).status_code == 200
    assert "selfcheck!" not in calls


def test_a_camera_spot_that_moves_the_location_asks_for_the_check(client, service, source, monkeypatch):
    source.add("north/1.jpg", datetime(2026, 11, 1, 6))
    service.poll_once()
    service.work_once()
    calls = calls_of(service, monkeypatch)
    r = client.patch("/api/v1/cameras/north", headers=ADMIN, json={"lat": 33.3, "lon": -108.45})
    assert r.status_code == 200 and "selfcheck!" in calls              # nothing else set: the spot is the location
    calls.clear()
    monkeypatch.setattr(service.settings, "lat", 36.07)
    monkeypatch.setattr(service.settings, "lon", -84.87)
    assert client.patch("/api/v1/cameras/north", headers=ADMIN, json={"lat": 33.31, "lon": -108.45}).status_code == 200
    assert "selfcheck!" not in calls                                  # a saved default: the spot moves nothing


def test_an_urgent_check_doesnt_wait_for_queued_photos(service, monkeypatch):
    from chforecast import service as svc_mod
    with service.writer() as con:
        selfcheck.save(con, {"version": selfcheck.MODEL_VERSION, "checked_at": db.now_local(service.settings.zone),
                             "groups": {}, "setup": selfcheck.setup_mark(con, service.settings)})
    monkeypatch.setattr(svc_mod, "SELFCHECK_DELAY", 0)
    monkeypatch.setattr(svc_mod, "SELFCHECK_WAKE", 600)               # only a request wakes it
    monkeypatch.setattr(pipeline, "queue_counts", lambda con: {"queued": 500})
    ran = threading.Event()
    monkeypatch.setattr(selfcheck, "run", lambda con, s: ran.set() or {"version": selfcheck.MODEL_VERSION,
                                                                       "checked_at": db.now_local(s.zone), "groups": {}})
    monkeypatch.setattr(service, "request_forecast", lambda: None)
    t = threading.Thread(target=service._selfcheck_loop, daemon=True)
    t.start()
    time.sleep(0.2)
    assert not ran.is_set()
    service.update_settings({"lat": 33.30, "lon": -108.45})            # as Save in Location & time does
    assert ran.wait(5)                                                 # at once, with 500 photos still queued
    service._stop.set()
    service._selfcheck_wake.set()
    t.join(5)


# ------------------------------------------------------------------ junk and half-filled location values
@pytest.mark.parametrize("body,code", [
    ({"lat": 33.3}, 422),                               # one box filled
    ({"lat": 33.3, "lon": None}, 422),
    ({"lat": 200, "lon": -108.45}, 422),                # out of range
    ({"lat": 33.3, "lon": -500}, 422),
    ({"lat": "abc", "lon": -108.45}, 422),
    ({"lat": "33.30, -108.45", "lon": None}, 422),      # a pasted pair sent as one value (the page splits it)
    ({"lat": 0, "lon": 0}, 422),                        # an empty GPS fix
    ({"lat": None, "lon": None}, 200),                  # both empty: clears it
    ({"lat": "33.30", "lon": "-108.45"}, 200),          # numbers as text are fine
])
def test_junk_location_values_get_a_plain_message(client, body, code):
    r = client.put("/web/api/admin/settings", headers=ADMIN, json=body)
    assert r.status_code == code, r.text
    if code == 422 and body.get("lat") == 0:
        assert "ocean" in r.json()["detail"]


def test_the_location_card_says_when_it_uses_the_cameras(client, service, source):
    source.add("north/1.jpg", datetime(2026, 11, 1, 6))
    service.poll_once()
    service.work_once()
    used = client.get("/web/api/admin/settings", headers=ADMIN).json()["location_used"]
    assert used == {"source": None, "lat": None, "lon": None}
    client.patch("/api/v1/cameras/north", headers=ADMIN, json={"lat": 33.301, "lon": -108.452})
    used = client.get("/web/api/admin/settings", headers=ADMIN).json()["location_used"]
    assert used == {"source": "cameras", "lat": 33.3, "lon": -108.45}


def test_a_share_key_never_sees_the_location_used(client, service, source):
    from chforecast import access
    source.add("north/1.jpg", datetime(2026, 11, 1, 6))
    service.poll_once()
    service.work_once()
    client.patch("/api/v1/cameras/north", headers=ADMIN, json={"lat": 33.301, "lon": -108.452})
    with service.writer() as con:
        _, tok = access.create(con, "guest", ["forecast", "activity"], db.now_local(service.settings.zone))
    for path in ("/api/v1/forecast", "/web/api/season"):
        r = client.get(path, headers={"Authorization": "Bearer " + tok})
        assert "33.30" not in r.text and "108.45" not in r.text and "location_used" not in r.text
