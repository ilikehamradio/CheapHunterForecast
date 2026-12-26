"""Review round 3 (merged fix/realdata-bugs + fix/review-r1): attempts to break the fixes. Tests marked FAILS show
a remaining problem; the others are the reviewer's own confirmations (they pass). Made-up data only."""
import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import fcmodel as M, forecast, selfcheck
from chforecast.api import create_app
from tests.test_realdata_bugs import bare, make_db, random_season
from tests.test_forecast_accuracy import demo  # noqa: F401
from tests.test_review_r1 import ADMIN, ISO, add_photo, season, start, until


def cams(service):
    return {r[0] for r in service.reader().execute("SELECT camera FROM cameras")}


# round 3 ruling: a newer camera never ends the wait, so with two stopped busy cameras the wait is for the earlier
# one (this test expected the "replaced" guess before: until at the new one's last photo and gone == ["replaced"])
def test_a_replacement_that_is_itself_waiting_is_waited_for(service):
    t0 = start(100)
    with service.writer() as con:
        season(con, "old", t0, range(40))
        season(con, "new", t0, range(40, 62))
        season(con, "cell", t0, range(0, 99, 2), hours=(12,))
        ps = M.gather(con, service.settings, cams(service))
        notes = forecast.build(con, service.settings)["notes"]
    assert ps[0].until == t0 + timedelta(days=39, hours=18)
    assert ps[0].gone == []
    assert not [n for n in notes if "taken its place" in n] and [n for n in notes if "Checked through" in n]


# FAILS (Medium): a new motion-only camera's set-up burst (walk tests) and then a photo every other day counts as a
# "clear replacement" of the busy SD camera, because the rate is photos / days and the burst carries it. The busy
# camera's card is still out there, and the sparse hours since are learned from as if nothing were missing.
def test_a_setup_burst_then_a_sparse_camera_isnt_a_replacement(service):
    t0 = start(80)
    with service.writer() as con:
        season(con, "sd", t0, range(40))
        for i in range(120):                                             # put up on day 41: 30 minutes of walk tests
            add_photo(con, "new", t0 + timedelta(days=41, seconds=15 * i))
        season(con, "new", t0, range(43, 79, 2), hours=(9,))             # then a photo every other day
    assert until(service, cams(service)) == t0 + timedelta(days=39, hours=18)


# confirmation: an equally busy twin from the start, and a third busy camera put up when the first stopped
# round 3 ruling: the busy third camera no longer ends the wait (this case expected False before)
@pytest.mark.parametrize("third, waits", [("busy", True), ("sparse", True), (None, True)])
def test_an_equal_twin_with_a_third_camera(service, third, waits):
    t0 = start(80)
    with service.writer() as con:
        season(con, "sd", t0, range(40))
        season(con, "twin", t0, range(79))
        if third == "busy":
            season(con, "new", t0, range(41, 79))
        elif third == "sparse":
            season(con, "new", t0, range(41, 79, 2), hours=(9,))
    got = until(service, cams(service))
    assert (got is not None) == waits, got


# FAILS (Medium): one visit row whose time isn't a plain local time stops the whole forecast and the self-check
# (gather: datetime.fromisoformat without a guard; taken_down has one). The API refuses such a time, so it takes a
# hand edit, an old backup or a restore from another tool: but then every forecast is gone, with no hint why.
@pytest.mark.parametrize("ts", ["", "not a date", "2026-02-30T10:00:00", "2026-11-01T10:00:00+05:00", 7])
def test_a_junk_visit_time_doesnt_stop_the_forecast(service, ts):
    t0 = start(60)
    with service.writer() as con:
        season(con, "sd", t0, range(59))
        con.execute("INSERT INTO refills (property_id, ts, kind) VALUES (1, ?, 'card')", (ts,))
        assert M.gather(con, service.settings, {"sd"})
        forecast.build(con, service.settings)
        selfcheck.run(con, service.settings)


# confirmation: the oddest times the API does accept don't break anything
@pytest.mark.parametrize("ts", ["0001-01-01", "9999-12-31T23:59", "2026-11-01"])
def test_the_oddest_visit_times_the_api_takes_dont_stop_the_forecast(service, ts):
    t0 = start(60)
    with service.writer() as con:
        season(con, "sd", t0, range(30), hours=(5, 6, 7, 17, 18, 19))
        season(con, "cell", t0, range(0, 59, 2), hours=(12,))
    client = TestClient(create_app(service))
    for kind in ("removed", "card"):
        r = client.post("/api/v1/refills", headers=ADMIN, json={"ts": ts, "camera": "sd", "kind": kind})
        # round 3 (R3-7): a taken-down visit dated in the future is refused at entry, in plain words
        if ts.startswith("9999"):              # round 4 (R4-9): any visit dated in the future, not only this kind
            assert r.status_code == 422 and "in the future" in r.json()["detail"], r.text
            with service.writer() as con:      # stored anyway (a hand edit, an older server): still no crash
                con.execute("INSERT INTO refills (property_id, ts, camera, kind) VALUES (1, ?, 'sd', 'removed')", (ts,))
            continue
        assert r.status_code == 201, r.text
    with service.writer() as con:
        assert M.gather(con, service.settings, {"sd", "cell"})
        forecast.build(con, service.settings)
        selfcheck.run(con, service.settings)


# FAILS (Low): a taken-down visit with a typo'd year (the API takes any year to 9999) is believed for good: the
# camera goes back out, takes photos for weeks, its card isn't pulled, and it's never waited for again.
def test_a_taken_down_visit_dated_in_the_far_future_doesnt_end_every_later_wait(service):
    t0 = start(90)
    with service.writer() as con:
        season(con, "sd", t0, range(30), hours=(5, 6, 7, 17, 18, 19))
        season(con, "cell", t0, range(0, 89, 2), hours=(12,))
    client = TestClient(create_app(service))
    r = client.post("/api/v1/refills", headers=ADMIN, json={"ts": "2062-01-01T10:00", "camera": "sd", "kind": "removed"})
    # refused at entry (this test expected 201 before), and not believed when it's in the table anyway
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == ("That date is in the future, so the camera can’t have been taken down then. "
                                  "Check the year.")
    r = client.post("/api/v1/refills", headers=ADMIN, json={"ts": "2062-01-01T10:00", "camera": "sd", "kind": "card"})
    assert r.status_code == 422 and r.json()["detail"] == (                # round 4 (R4-9): any kind of visit
        "That date is in the future. A visit is logged once it has happened: check the year.")
    with service.writer() as con:
        con.execute("INSERT INTO refills (property_id, ts, camera, kind) VALUES (1, '2062-01-01T10:00', 'sd', 'removed')")
        assert M.gather(con, service.settings, {"sd", "cell"})[0].until is not None
    with service.writer() as con:                              # back out 10 days later, for 20 days; card not pulled
        season(con, "sd", t0 + timedelta(days=40), range(20), hours=(5, 6, 7, 17, 18, 19))
    assert until(service, {"sd", "cell"}) is not None


def three(tmp_path):
    """Three properties: Home and Creek have a location, Back forty has none. One camera each."""
    ph = random_season(seed=7, cam="a1") + random_season(seed=8, cam="b1") + random_season(seed=9, cam="c1")
    con = make_db(tmp_path / "forecast.db", ph)
    with con:
        con.execute("UPDATE properties SET name = 'Home', lat = 33.30, lon = -108.45 WHERE property_id = 1")
        for cam, name, lat in (("b1", "Creek bottom", 33.40), ("c1", "Back forty", None)):
            pid = con.execute("INSERT INTO properties (name, lat, lon, created_at) VALUES (?, ?, ?, '2026-01-01')",
                              (name, lat, -108.45 if lat else None)).lastrowid
            con.execute("UPDATE cameras SET property_id = ? WHERE camera = ?", (pid, cam))
    return con


# confirmation: three properties, one without a location. No view names a property outside it.
def test_three_properties_no_view_names_a_property_outside_it(tmp_path):
    con = three(tmp_path)
    s = bare(tmp_path)
    m = selfcheck.run(con, s)
    selfcheck.save(con, m)
    assert m["location_missing"] and m["checked_props"] == [1, 2]
    names = {"a1": "Home", "b1": "Creek bottom", "c1": "Back forty"}
    for sel in ({"a1"}, {"b1"}, {"c1"}, {"a1", "b1"}, {"a1", "c1"}, {"b1", "c1"}):
        f = forecast.for_guest(forecast.build(con, s, cameras=sel))
        blob = json.dumps(f)
        for cam, name in names.items():
            if cam not in sel:
                assert name not in blob and cam not in blob, (sel, name)
        assert f["location_missing"] == ("c1" in sel)
    whole = forecast.build(con, s, cameras={"a1", "b1"})
    assert whole["self_check"]["checked_through"] == m["checked_through"]
    f = forecast.build(con, s)
    assert all("Back forty" in a["pct_note"] and "Home and Creek bottom alone" in a["pct_note"]
               for a in f["animals"].values())


# FAILS (Low): a share key limited to a located property is told to change a setting it can't reach, and that the
# owner has another property with no location (the owner's to-do, like the rut note that for_guest takes out).
def test_a_guest_isnt_sent_to_settings_for_a_property_outside_its_view(tmp_path):
    con = three(tmp_path)
    s = bare(tmp_path)
    selfcheck.save(con, selfcheck.run(con, s))
    f = forecast.for_guest(forecast.build(con, s, cameras={"a1"}))
    notes = " ".join(a["pct_note"] or "" for a in f["animals"].values()) + " ".join(f["notes"])
    assert "another property has no location" not in notes and "Settings" not in notes, notes[:300]


# FAILS (Low-Medium): the first location is set on a server whose stored check had none. Until the new check is done
# (seconds on a small server, minutes on a slow one with a season of photos), All cameras doesn't say "Checking…":
# it says the percentages are checked on all cameras together "not on this selection alone" (it IS every camera),
# and pct_reason is not_reliable. Seen on the archive copy for 3 s and on the made-up demo for 1.3 s.
def test_setting_the_first_location_says_checking_until_the_new_check_is_done(tmp_path):
    con = make_db(tmp_path / "forecast.db", random_season())
    s = bare(tmp_path)
    selfcheck.save(con, selfcheck.run(con, s))                 # checked with no location: checked_props == []
    s = bare(tmp_path, lat=33.30, lon=-108.45)                 # the owner sets the location; the new check isn't in yet
    f = forecast.build(con, s)
    assert f["self_check"]["pending"]
    a = f["animals"]["any"]
    assert a["pct_reason"] == "checking", (a["pct_reason"], a["pct_note"])
    assert "not on this selection alone" not in a["pct_note"]


# ------------------------------------------------------------------ round 3 fixes: more cases (all made-up data)
def test_a_test_that_leaves_the_clock_pinned_fails_itself_and_the_next_one_runs():
    """R3-9: run in a child pytest so the culprit's own result can be read."""
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    probe = root / "tests" / "_pin_probe_tmp.py"
    probe.write_text(
        "from datetime import datetime, timezone\n"
        "from chforecast import clock\n\n\n"
        "def test_culprit():\n    clock.pin(datetime(2026, 11, 1, tzinfo=timezone.utc))\n\n\n"
        "def test_innocent():\n    assert clock.pinned() is None\n")
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", str(probe)],
                           capture_output=True, text=True, timeout=300, cwd=root)
    finally:
        probe.unlink()
    out = r.stdout
    assert "ERROR tests/_pin_probe_tmp.py::test_culprit" in out and "left the clock pinned" in out, out[-1500:]
    assert "PASSED tests/_pin_probe_tmp.py::test_innocent" in out, out[-1500:]
    assert "test_innocent - " not in out


def test_a_guest_gets_no_owner_to_dos_anywhere_in_the_payload(tmp_path):
    """R3-8: no Settings, no "another property", no "pick …", no log-it hint, in any note at any level."""
    con = three(tmp_path)
    s = bare(tmp_path)
    selfcheck.save(con, selfcheck.run(con, s))
    for cameras in ({"a1"}, {"c1"}, {"a1", "c1"}, None):
        f = forecast.for_guest(forecast.build(con, s, cameras=cameras))
        text = json.dumps(f, ensure_ascii=False)
        assert "Settings" not in text and "another property" not in text and "log it" not in text.lower(), cameras
        assert f.get("fit_hint") is None
        for a in f["animals"].values():
            assert a["pct_note"] is None or "pick " not in a["pct_note"].lower()
    owner = forecast.build(con, s, cameras={"c1"})                     # the owner still gets the way to fix it
    assert "Settings → Location & time" in json.dumps(owner, ensure_ascii=False)
    assert forecast.for_guest({}) == {} and forecast.for_guest({"notes": None, "animals": None}) is not None


def test_a_card_at_a_located_property_never_says_location_needed(demo, tmp_path):  # noqa: F811
    """R3-5: in a mixed selection each card carries its own reason. The demo season: one property loses its location."""
    import shutil
    from chforecast import db
    from chforecast.config import Settings
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    with con:
        pid = con.execute("SELECT property_id FROM cameras GROUP BY property_id ORDER BY count(*) LIMIT 1").fetchone()[0]
        con.execute("UPDATE properties SET lat = NULL, lon = NULL WHERE property_id = ?", (pid,))
        con.execute("UPDATE cameras SET lat = NULL, lon = NULL")           # no spot to fall back on
        others = con.execute("SELECT count(*) FROM properties WHERE property_id != ? AND lat IS NULL", (pid,)).fetchone()[0]
        con.execute("UPDATE properties SET lat = 33.30, lon = -108.45 WHERE property_id != ?", (pid,))
    s = Settings(data_dir=tmp_path, tz="America/Denver", weather_enabled=False)     # no default location
    selfcheck.save(con, selfcheck.run(con, s))
    f = forecast.build(con, s)
    located = {p["property_id"] for p in f["properties"] if p["location_set"]}
    assert located and pid not in located and len(located) < len(f["properties"]), (located, others)
    seen = set()
    for pr in f["properties"]:
        for a in pr["animals"].values():
            for w in a["windows"]:
                seen.add((w["property_id"] in located, w["pct_reason"]))
                assert (w["pct_reason"] == "no_location") == (w["property_id"] not in located), w
                assert w["pct"] is None or w["pct_reason"] is None
    assert any(loc for loc, _ in seen), seen
    for a in f["animals"].values():
        assert a["pct_reason"] == "no_location"                  # the selection as a whole: as before
        for w in a["windows"]:
            assert (w["pct_reason"] == "no_location") == (w["property_id"] not in located), w


def test_the_web_banner_matches_the_cards_and_the_note_is_said_once():
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "src/chforecast/webapp/app.js").read_text()
    assert '" Until then there’s no forecast for the coming week" + (all ? "." : " there.")' in js
    assert 'nl.slice(0, -1).join(", ") + " and " + nl[nl.length - 1]' in js           # named as the server names them
    assert "const locBanner = () => !GUEST && !!S && !S.location_set;" in js
    assert "noPctLabel(m, w)" in js and "w && w.pct_reason ? w.pct_reason" in js
    assert "!GUEST && F.fit_hint" in js and 'href="#settings/cameras">Log it</a>' in js


@pytest.mark.parametrize("ts", ["", "not a date", "2026-02-30T10:00:00", "2026-11-01T10:00:00+05:00", 7, None, "99999-01-01"])
def test_a_junk_visit_time_doesnt_stop_the_season_view_either(service, ts):
    from chforecast import db
    t0 = start(60)
    with service.writer() as con:
        season(con, "sd", t0, range(30), hours=(5, 6, 7, 17, 18, 19))
        con.execute("PRAGMA ignore_check_constraints = ON")
        try:
            con.execute("INSERT INTO refills (property_id, ts, camera, kind) VALUES (1, ?, 'sd', 'removed')", (ts,))
        except Exception:
            pytest.skip("the table itself refuses this value")
    assert db.visit_time(ts) is None or isinstance(db.visit_time(ts), datetime)
    client = TestClient(create_app(service))
    assert client.get("/web/api/season", headers=ADMIN).status_code == 200
    assert client.get("/api/v1/forecast", headers=ADMIN).status_code == 200


# ------------------------------------------------------------------ the time zone changed and changed back, with a
# FAKE weather source (weather._get is replaced: nothing leaves the test)
def _fake_weather(calls, fail):
    from chforecast import clock, weather

    def get(url, q):
        calls.append((url.rsplit("/", 1)[-1], q.get("timezone")))
        if fail[0]:
            raise OSError("made-up outage")
        if "start_date" in q:
            a, b = datetime.fromisoformat(q["start_date"]), datetime.fromisoformat(q["end_date"]) + timedelta(days=1)
        else:
            a = clock.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
            b = a + timedelta(days=17)
        times = [(a + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(int((b - a).total_seconds() // 3600))]
        out = {"time": times}
        for k in set(weather.REC_VARS) | set(weather.FC_VARS):
            out[k] = [1015.0 if "pressure" in k else 40.0 if "temp" in k else 5.0 if "wind" in k else 0.0] * len(times)
        return out
    return get


def test_a_time_zone_changed_and_back_fetches_the_weather_again_and_a_failed_fetch_says_so_and_retries(
        demo, tmp_path, source, monkeypatch):  # noqa: F811
    import shutil
    from chforecast import db, service as service_mod, weather
    from chforecast.config import Settings
    from chforecast.service import Service
    from tests.conftest import FakeClassifier, FakeDetector
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    s = Settings(data_dir=tmp_path, tz="America/Denver", lat=33.30, lon=-108.45, weather_enabled=True, api_token="t")
    calls, fail = [], [False]
    monkeypatch.setattr(weather, "_get", _fake_weather(calls, fail))
    svc = Service(s, detector=FakeDetector(), classifier=FakeClassifier(), source=source)
    client = TestClient(create_app(svc))
    H = {"Authorization": "Bearer t"}

    def state():
        svc.work_once()
        f = client.get("/api/v1/forecast", headers=H).json()
        con = svc.reader()
        n = con.execute("SELECT count(*) FROM weather_forecast").fetchone()[0]
        cards = sum(len(a["windows"]) for a in f["animals"].values())
        return f, n, cards, db.get_meta(con, forecast.WEATHER_FAILED_META)

    f, n, cards, failed = state()
    assert n and cards and not failed and calls
    for tz in ("America/Chicago", "America/Denver"):                 # changed, then changed back
        calls.clear()
        assert client.put("/web/api/admin/settings", headers=H, json={"tz": tz}).status_code == 200
        con = svc.reader()
        assert con.execute("SELECT count(*) FROM weather_forecast").fetchone()[0] == 0       # wiped: old zone's hours
        assert con.execute("SELECT count(*) FROM weather_hourly").fetchone()[0] == 0
        f, n, cards, failed = state()
        assert n and cards and not failed, (tz, n, cards)                                    # fetched again: cards back
        assert calls and {z for _, z in calls} == {tz}, calls
        assert not [x for x in f["notes"] if "weather forecast" in x.lower()]
    # the fetch fails after the change: said plainly, nothing stale shown, and it's tried again within minutes
    fail[0] = True
    calls.clear()
    assert client.put("/web/api/admin/settings", headers=H, json={"tz": "America/Chicago"}).status_code == 200
    f, n, cards, failed = state()
    assert n == 0 and cards == 0 and failed and calls
    assert [x for x in f["notes"] if "the server couldn’t fetch it and tries again by itself" in x], f["notes"]
    assert f["weather_off"] is False
    calls.clear()
    svc.work_once()
    assert not calls                                                  # not hammered: nothing before the retry time
    svc.last_forecast_at -= service_mod.WEATHER_RETRY + timedelta(seconds=1)
    svc.work_once()
    assert calls and svc.reader().execute("SELECT count(*) FROM weather_forecast").fetchone()[0] == 0
    assert service_mod.WEATHER_RETRY < service_mod.FORECAST_EVERY
    fail[0] = False                                                   # the source is back
    svc.last_forecast_at -= service_mod.WEATHER_RETRY + timedelta(seconds=1)
    f, n, cards, failed = state()
    assert n and cards and not failed
    assert not [x for x in f["notes"] if "couldn’t fetch" in x]


@pytest.mark.parametrize("junk", [{}, {"time": []}, {"time": ["2026-12-25T00:00"], "temperature_2m": [None]}, None, "words"])
def test_a_weather_answer_that_is_junk_is_a_failed_fetch_not_a_crash(demo, tmp_path, monkeypatch, junk):  # noqa: F811
    import shutil
    from chforecast import db, weather
    from chforecast.config import Settings
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    with con:
        con.execute("DELETE FROM weather_forecast")
        con.execute("DELETE FROM weather_hourly")
        con.execute("DELETE FROM meta WHERE key LIKE 'forecast_wx_fetched%'")
    s = Settings(data_dir=tmp_path, tz="America/Denver", lat=33.30, lon=-108.45, weather_enabled=True)
    monkeypatch.setattr(weather, "_get", lambda url, q: junk)
    forecast.rebuild(con, s)                                           # no crash
    f = forecast.build(con, s)
    assert sum(len(a["windows"]) for a in f["animals"].values()) == 0
    assert db.get_meta(con, forecast.WEATHER_FAILED_META)
    assert [x for x in f["notes"] if "couldn’t fetch" in x]


def test_the_log_it_button_sits_on_its_own_line_under_the_cutoff_note():
    from pathlib import Path
    css = (Path(__file__).resolve().parent.parent / "src/chforecast/webapp/app.css").read_text()
    assert ".fitnote .bannerbtn{display:table;margin:8px 0 2px;padding:3px 10px;font-size:13px;text-decoration:none}" in css
