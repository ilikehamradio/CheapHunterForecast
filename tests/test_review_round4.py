"""Review round 4 (fix/server-r3): attempts to break the round 3 fixes and the new work. Tests marked FAILS show a
remaining problem; the others are the reviewer's own confirmations. Made-up data only; nothing leaves the test."""
import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast import clock, db, fcmodel as M, forecast, selfcheck, weather
from chforecast.api import create_app
from chforecast.config import Settings
from tests.test_forecast_accuracy import demo  # noqa: F401
from tests.test_review_r1 import ADMIN, ISO, season, start, until
from tests.test_review_round3 import _fake_weather


ROOT = Path(__file__).resolve().parent.parent


def _copy(demo, tmp_path, **kw):  # noqa: F811
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    s = Settings(data_dir=tmp_path, tz="America/Denver", weather_enabled=True, **kw)
    return db.connect(tmp_path / "forecast.db"), s


JUNK = {
    "times that aren't times": lambda h: {**h, "time": ["banana"] * len(h["time"])},
    "numbers for times": lambda h: {**h, "time": list(range(len(h["time"])))},
    "words for temperatures": lambda h: {**h, "temperature_2m": ["hot"] * len(h["time"])},
    "lists for temperatures": lambda h: {**h, "temperature_2m": [[1]] * len(h["time"])},
    "not a number": lambda h: {**h, "temperature_2m": [float("nan")] * len(h["time"])},
    "a huge number": lambda h: {**h, "wind_speed_10m": [1e308] * len(h["time"])},
    "times with an offset": lambda h: {**h, "time": [t + "+05:00" for t in h["time"]]},
}


# FAILS where marked in ROUND4.md: an answer whose lists line up but hold junk is stored as it is; the forecast and
# the self-check must still run, and no junk may reach a card.
@pytest.mark.parametrize("what", sorted(JUNK))
def test_a_junk_weather_answer_never_stops_the_forecast(demo, tmp_path, monkeypatch, what):  # noqa: F811
    con, s = _copy(demo, tmp_path, lat=33.30, lon=-108.45)
    good = _fake_weather([], [False])
    monkeypatch.setattr(weather, "_get", lambda url, q: JUNK[what](good(url, q)))
    with con:
        con.execute("DELETE FROM weather_forecast")
        con.execute("DELETE FROM meta WHERE key LIKE 'forecast_wx_fetched:%'")
        con.execute("UPDATE weather_hourly SET final = 0 WHERE ts >= (SELECT max(ts) FROM weather_hourly) || ''")
        con.execute("DELETE FROM weather_hourly WHERE ts >= '2026-12-20'")
    forecast.update_weather(con, s)
    f = forecast.build(con, s)
    selfcheck.run(con, s)
    blob = json.dumps(f)
    assert "NaN" not in blob and "Infinity" not in blob and "banana" not in blob
    for a in f["animals"].values():
        for w in a["windows"]:
            assert w["pct"] is None or 0 <= w["pct"] <= 100


# confirmation: one property's weather fails, the other's is stored, the failure is remembered and cleared
def test_one_property_failing_keeps_the_others_weather_and_is_tried_again(demo, tmp_path, monkeypatch):  # noqa: F811
    con, s = _copy(demo, tmp_path)
    pts = sorted({p.point for p in __import__("chforecast.places", fromlist=["x"]).places(con, s).values() if p.point})
    if len(pts) < 2:
        pytest.skip("the demo has one weather point")
    bad = pts[0]
    good = _fake_weather([], [False])

    def get(url, q):
        if f"{q['latitude']},{q['longitude']}" == bad:
            raise OSError("made-up outage at one point")
        return good(url, q)
    monkeypatch.setattr(weather, "_get", get)
    with con:
        con.execute("DELETE FROM weather_forecast")
        con.execute("DELETE FROM meta WHERE key LIKE 'forecast_wx_fetched:%'")
    assert forecast.update_weather(con, s) is False
    assert db.get_meta(con, forecast.WEATHER_FAILED_META)
    got = {r[0] for r in con.execute("SELECT DISTINCT point FROM weather_forecast")}
    assert got and pts[0] not in got
    monkeypatch.setattr(weather, "_get", good)
    assert forecast.update_weather(con, s) is True
    assert not db.get_meta(con, forecast.WEATHER_FAILED_META)


# FAILS (Low): a share key still reads the owner's own log in the second person.
def test_a_guest_isnt_told_you_logged_it(service):
    t0 = start(60)
    with service.writer() as con:
        season(con, "sd", t0, range(30), hours=(5, 6, 7, 17, 18, 19))
        season(con, "cell", t0, range(0, 59, 2), hours=(12,))
        last = t0 + timedelta(days=29, hours=19)
        con.execute("INSERT INTO refills (property_id, ts, camera, kind) VALUES (1, ?, 'sd', 'removed')", (last.strftime(ISO),))
        f = forecast.for_guest(forecast.build(con, service.settings))
    text = json.dumps(f, ensure_ascii=False)
    assert "you logged" not in text, [n for n in f["notes"] if "you logged" in n]


# confirmation: taken-down dates around "now" (today is fine, tomorrow isn't), and a property named like a to-do
@pytest.mark.parametrize("ahead, code", [(timedelta(0), 201), (timedelta(hours=-1), 201), (timedelta(days=2), 422),
                                         (timedelta(days=400), 422)])
def test_taken_down_dates_around_now(service, ahead, code):
    t0 = start(60)
    with service.writer() as con:
        season(con, "sd", t0, range(30), hours=(5, 6, 7, 17, 18, 19))
        season(con, "cell", t0, range(0, 59, 2), hours=(12,))
    client = TestClient(create_app(service))
    ts = (clock.now(service.settings.zone).replace(tzinfo=None) + ahead).strftime("%Y-%m-%dT%H:%M")
    r = client.post("/api/v1/refills", headers=ADMIN, json={"ts": ts, "camera": "sd", "kind": "removed"})
    assert r.status_code == code, r.text
    assert (until(service, {"sd", "cell"}) is None) == (code == 201)


# FAILS (Low): the guest filter works on words, so a property whose name holds one of them loses its real note.
@pytest.mark.parametrize("name", ["Settings Creek", "Pick Hollow"])
def test_a_property_name_doesnt_trip_the_guest_filter(service, name):
    t0 = start(60)
    with service.writer() as con:
        con.execute("UPDATE properties SET name = ?, lat = 33.3, lon = -108.45 WHERE property_id = 1", (name,))
        season(con, "sd", t0, range(30), hours=(5, 6, 7, 17, 18, 19))
        season(con, "cell", t0, range(0, 59, 2), hours=(12,))
        own = forecast.build(con, service.settings)
        f = forecast.for_guest(forecast.build(con, service.settings))
    cut = [n for n in own["notes"] if "Checked through" in n]
    assert cut and [n for n in f["notes"] if "Checked through" in n], f["notes"]
    assert "The owner has a setting to finish" not in json.dumps(f)


# FAILS (Medium): one property of several (an owner's pick, or a share key limited to it) is called "not reliable"
# for good, on a server whose forecast passed its check. The card's big words become "Not reliable yet"; the true
# reason is that this part isn't checked on its own.
def test_a_part_of_the_cameras_isnt_called_not_reliable_when_the_whole_passed(demo, tmp_path):  # noqa: F811
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    s = Settings(data_dir=tmp_path, tz="America/Denver", weather_enabled=False)
    selfcheck.save(con, selfcheck.run(con, s))
    whole = forecast.build(con, s)
    passed = [g for g, a in whole["animals"].items() if a["show_pct"]]
    assert passed, "the demo season passes its check for some animal"
    cams = [r[0] for r in con.execute("SELECT camera FROM cameras WHERE property_id = 2")]
    part = forecast.build(con, s, cameras=set(cams))
    for g in passed:
        if g in part["animals"]:
            assert part["animals"][g]["pct_reason"] != "not_reliable", (g, part["animals"][g]["pct_note"])


# ------------------------------------------------------------------ round 4 fixes: more cases (all made-up data)
@pytest.mark.parametrize("ts, temp", [("banana", 40.0), ("7", 40.0), ("2026-12-25T10:00+05:00", 40.0),
                                      ("2026-12-25T10:00", "hot"), ("2026-12-25T11:00", b"\x00"), ("", None)])
def test_a_bad_weather_row_already_stored_is_skipped(demo, tmp_path, ts, temp):  # noqa: F811
    """R4-4: rows an older server stored (or a hand edit) never stop the forecast or the self-check."""
    from chforecast import selfcheck, weather
    con, s = _copy(demo, tmp_path, lat=33.30, lon=-108.45)
    pt = con.execute("SELECT point FROM weather_forecast LIMIT 1").fetchone()[0]
    good = len(weather.forecast(con, pt)), len(weather.recorded(con, pt))
    with con:
        con.execute("INSERT OR REPLACE INTO weather_forecast VALUES (?, ?, ?, 0, 1015, 0, 5, '2026-12-25T00:00:00')", (pt, ts, temp))
        con.execute("INSERT OR REPLACE INTO weather_hourly VALUES (?, ?, ?, 50, 0, 1015, 0, 5, 1)", (pt, ts, temp))
    assert len(weather.forecast(con, pt)) <= good[0] and len(weather.recorded(con, pt)) <= good[1]
    assert all(k.tzinfo is None for k in weather.forecast(con, pt))
    s.weather_enabled = False
    f = forecast.build(con, s)
    assert "banana" not in json.dumps(f) and "hot" not in json.dumps([p["hours"] for p in f["properties"]])
    selfcheck.run(con, s)


def test_a_part_gets_its_own_reason_only_when_the_whole_passed(demo, tmp_path):  # noqa: F811
    """R4-3: "part" for a camera or a property picked alone and for a share key's view, when the check passed for
    that animal; an animal that didn't pass keeps its own reason; all cameras never say "part"."""
    from chforecast import selfcheck
    con, s = _copy(demo, tmp_path, lat=33.30, lon=-108.45)
    s.weather_enabled = False
    m = selfcheck.load(con)
    whole = forecast.build(con, s)
    assert all(a["pct_reason"] != "part" for a in whole["animals"].values())
    cams = sorted(r[0] for r in con.execute("SELECT camera FROM cameras"))
    seen = set()
    for sel in ({cams[0]}, set(cams[:2])):
        for f in (forecast.build(con, s, cameras=sel), forecast.for_guest(forecast.build(con, s, cameras=sel))):
            assert "_guest" not in forecast.for_owner(dict(f))
            for g, a in f["animals"].items():
                passed = bool(m["groups"].get(g, {}).get("show_pct"))
                seen.add((passed, a["pct_reason"]))
                assert a["show_pct"] is False and (a["pct_reason"] == "part") == passed, (g, a["pct_reason"])
                assert all(w["pct_reason"] == a["pct_reason"] and w["pct"] is None for w in a["windows"])
    assert (True, "part") in seen
    js = (ROOT / "src/chforecast/webapp/app.js").read_text()
    assert 'r === "part" ? "All cameras only"' in js
    lay = (ROOT / "tools/screenshots/layout.cjs").read_text()
    assert r"/^(\d{1,2}%|\d+ of \d+ days|All cameras only|Not enough data yet)$/" in lay


def test_a_guest_reads_the_owners_photos_not_your_and_the_owner_payload_has_no_guest_block(demo, tmp_path):  # noqa: F811
    """R4-6, and the block that carries the guest wording never leaves the server."""
    con, s = _copy(demo, tmp_path, lat=33.30, lon=-108.45)
    s.weather_enabled = False
    built = forecast.build(con, s)
    assert isinstance(built.get("_guest"), dict)
    owner = forecast.for_owner(json.loads(json.dumps(built)))
    guest = forecast.for_guest(json.loads(json.dumps(built)))
    assert "_guest" not in owner and "_guest" not in guest
    notes = [a["accuracy_note"] for a in owner["animals"].values() if a["accuracy_note"]]
    assert notes and all("your last" in n or "of your photos" in n for n in notes)
    gnotes = [a["accuracy_note"] for a in guest["animals"].values() if a["accuracy_note"]]
    assert len(gnotes) == len(notes) and all("the owner’s" in n and "your" not in n for n in gnotes), gnotes


def test_the_api_never_sends_the_guest_block(service):
    t0 = start(40)
    with service.writer() as con:
        season(con, "sd", t0, range(39), hours=(5, 6, 7, 17, 18, 19))
        forecast.rebuild(con, service.settings)
    client = TestClient(create_app(service))
    r = client.get("/api/v1/forecast", headers=ADMIN)
    assert r.status_code == 200 and "_guest" not in r.json()


@pytest.mark.parametrize("kind", ["", "card", "refill", "check", "other", "removed"])
def test_no_visit_of_any_kind_is_taken_for_a_day_that_hasnt_come(service, kind):
    """R4-9."""
    t0 = start(40)
    with service.writer() as con:
        season(con, "sd", t0, range(39), hours=(5, 6, 7, 17, 18, 19))
    client = TestClient(create_app(service))
    now = datetime.now()
    for ahead, code in ((timedelta(days=400), 422), (timedelta(days=3), 422), (timedelta(hours=-2), 201)):
        r = client.post("/api/v1/refills", headers=ADMIN,
                        json={"ts": (now + ahead).strftime("%Y-%m-%dT%H:%M"), "camera": "sd", "kind": kind})
        assert r.status_code == code, (kind, ahead, r.text)
        if code == 422:
            assert "in the future" in r.json()["detail"] and "Input should" not in r.text
    r = client.post("/api/v1/refills", headers=ADMIN, json={"ts": "2099-01-01", "kind": kind, "property_id": 1})
    assert r.status_code == 422                                   # a date with no time, a whole property: the same


def test_the_banner_button_is_on_its_own_line_on_a_phone():
    """R4-8."""
    css = (ROOT / "src/chforecast/webapp/app.css").read_text()
    assert "@media (max-width:520px){.banner .bannerbtn{display:table;margin:8px 0 2px}}" in css


def test_every_camera_with_one_property_unlocated_never_says_all_cameras_only(demo, tmp_path):  # noqa: F811
    """A mixed selection can be every camera: "part" (All cameras only) would be false there."""
    from chforecast import selfcheck
    con, s = _copy(demo, tmp_path)
    s.weather_enabled = False
    with con:
        pid = con.execute("SELECT property_id FROM cameras GROUP BY property_id ORDER BY count(*) LIMIT 1").fetchone()[0]
        con.execute("UPDATE cameras SET lat = NULL, lon = NULL")
        con.execute("UPDATE properties SET lat = 33.30, lon = -108.45")
        con.execute("UPDATE properties SET lat = NULL, lon = NULL WHERE property_id = ?", (pid,))
    selfcheck.save(con, selfcheck.run(con, s))
    f = forecast.build(con, s)
    assert f["location_missing"]
    for a in f["animals"].values():
        assert a["pct_reason"] == "no_location"
        assert all(w["pct_reason"] != "part" for w in a["windows"])
