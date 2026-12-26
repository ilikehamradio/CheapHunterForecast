"""Bugs found by running a release on a real database, rebuilt here with made-up data only:

1. no location saved: the camera's own thermometer (known only for hours with a photo) told the model the answer;
2. a steady camera whose photos all come after the busy camera's last one counted for nothing, without a word;
3. a location change checks the forecast again at once (default, property, cleared);
4. the daily check compares UTC with UTC, whatever zone the process or the owner is in;
5. a huge score overflowed exp() in the fit.
"""
import json
import os
import time
import warnings
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from chforecast import db, fcmodel as M, forecast, selfcheck
from chforecast.config import Settings

ISO = "%Y-%m-%dT%H:%M:%S"
START = datetime(2026, 9, 20)              # 70 days to Nov 29: the US clock change (Nov 1) is inside
DAYS = 70


def bare(d, **kw):
    """Settings as an owner who never opened Location & time leaves them (the default time zone, no location)."""
    return Settings(data_dir=d, weather_enabled=False, **kw)


def make_db(path, photos, cams=None):
    """A database from made-up photos: (camera, time, label or None, camera temperature or None)."""
    con = db.init(path)
    now = "2026-12-01T00:00:00"
    with con:
        for c in sorted(cams or {p[0] for p in photos}):
            con.execute("INSERT OR IGNORE INTO cameras (camera, name, created_at) VALUES (?, ?, ?)", (c, c, now))
        for n, (cam, t, label, temp) in enumerate(photos):
            ts = t.strftime(ISO)
            pid = con.execute("INSERT INTO photos (path, size, status, camera, ts, temp_f, ir, queued_at) VALUES "
                              "(?, 1, 'done', ?, ?, ?, 0, ?)", (f"{cam}/{n}.jpg", cam, ts, temp, now)).lastrowid
            if label:
                con.execute("INSERT INTO sightings (photo_id, ts, camera, label, count, confidence, score, id_source, "
                            "light, moon) VALUES (?, ?, ?, ?, 1, 0.9, 0.9, 'model', 'day', 'new')",
                            (pid, ts, cam, label))
    return con


def random_season(seed=7, rate=0.10, temp=True, cam="cam1", days=DAYS, start=START):
    """A motion camera: a photo only when something walks by. Deer come at random hours (nothing predicts them),
    and now and then the wind sets it off. Every photo carries the camera's own temperature."""
    rng = np.random.default_rng(seed)
    out = []
    for h in range(days * 24):
        t = start + timedelta(hours=h, minutes=int(rng.integers(0, 60)))
        u = rng.random()
        if u < rate:
            out.append((cam, t, "doe", int(40 + 20 * rng.random()) if temp else None))
        elif u < rate + 0.01:
            out.append((cam, t, None, int(40 + 20 * rng.random()) if temp else None))
    return out


def all_cams(con):
    return {r[0] for r in con.execute("SELECT camera FROM cameras")}


# ------------------------------------------------------------------ 1. the camera's thermometer told the answer
def test_random_deer_hours_with_no_location_never_earn_a_percentage(tmp_path):
    con = make_db(tmp_path / "forecast.db", random_season())
    s = bare(tmp_path)
    assert not s.has_location
    model = selfcheck.run(con, s)
    assert model["groups"], "enough visits for a check"
    for g, gm in model["groups"].items():
        assert not gm["show_pct"], (g, gm["scores"])
        # nothing predicts a random hour: about a coin toss, not the 0.83-0.94 the thermometer gave
        assert gm["scores"]["auc"] < 0.65, (g, gm["scores"])
    selfcheck.save(con, model)
    f = forecast.build(con, s)
    for a in f["animals"].values():
        assert not a["show_pct"] and a["accuracy_note"] is None and a["pct_reason"] == "no_location"


def test_random_deer_hours_with_a_location_but_no_stored_weather_neither(tmp_path):
    """The same leak with a location saved and the weather never fetched (or switched off): every hour's
    temperature came from the camera, so only hours with a photo had one."""
    con = make_db(tmp_path / "forecast.db", random_season(seed=11))
    model = selfcheck.run(con, bare(tmp_path, lat=33.30, lon=-108.45))
    assert model["groups"]
    for g, gm in model["groups"].items():
        assert not gm["show_pct"] and gm["scores"]["auc"] < 0.65, (g, gm["scores"])


def test_a_photo_in_an_hour_tells_the_model_nothing_about_that_hour(tmp_path):
    """Every fact the model can use (the default ones and the ones kept for backtests) is the same for an hour
    whether or not the camera took a photo in it. Only "since people" may change, and only for later hours."""
    base = random_season(seed=3)
    taken = {t.replace(minute=0, second=0) for _, t, _, _ in base}
    h = next(START + timedelta(days=30, hours=k) for k in range(48) if START + timedelta(days=30, hours=k) not in taken)
    a = make_db(tmp_path / "a.db", base)
    b = make_db(tmp_path / "b.db", base + [("cam1", h + timedelta(minutes=20), "doe", 55)])
    for s in (bare(tmp_path), bare(tmp_path, lat=33.30, lon=-108.45)):
        pa, = M.gather(a, s, {"cam1"})
        pb, = M.gather(b, s, {"cam1"})
        assert h in pa.act and pa.act == pb.act
        assert pa.rows == pb.rows
        assert all(r["temp"] is None and r["tanom"] is None for r in pb.rows)     # no weather stored: unknown, always


def test_stored_weather_is_used_and_missing_hours_stay_unknown(tmp_path):
    con = make_db(tmp_path / "forecast.db", random_season(seed=5))
    s = bare(tmp_path, lat=33.30, lon=-108.45)
    point = "33.3,-108.5"
    cols = [r[1] for r in con.execute("PRAGMA table_info(weather_hourly)")]
    assert {"point", "ts", "temp_f"} <= set(cols)
    with con:        # weather for the first 10 days only; one hour's temperature missing (a null from the provider)
        for k in range(240):
            con.execute("INSERT INTO weather_hourly (point, ts, temp_f) VALUES (?, ?, ?)",
                        (point, (START + timedelta(hours=k)).strftime(ISO), None if k == 5 else 45.0))
    p, = M.gather(con, s, {"cam1"})
    assert p.pl.point == point
    by = dict(zip(p.act, p.rows))
    known = [h for h in p.act if h < START + timedelta(hours=240) and h != START + timedelta(hours=5)]
    assert known and all(by[h]["temp"] == "40s" for h in known)
    assert by[START + timedelta(hours=5)]["temp"] is None
    assert all(by[h]["temp"] is None for h in p.act if h >= START + timedelta(hours=240))


@pytest.mark.parametrize("photos", [
    [],                                                                        # no photos at all
    [("cam1", START, "doe", None)],                                            # one photo, no thermometer
    [("cam1", datetime(2099, 1, 1, 6), "doe", 50)],                            # only a photo dated in the future
    random_season(temp=False, days=10),                                        # a first week, null temperatures
])
def test_sparse_and_junk_seasons_with_no_location_dont_crash_or_show_a_percentage(tmp_path, photos):
    con = make_db(tmp_path / "forecast.db", photos, cams={"cam1"})
    s = bare(tmp_path)
    model = selfcheck.run(con, s)
    assert json.loads(json.dumps(model, default=selfcheck._jsonable))["version"] == selfcheck.MODEL_VERSION
    assert not any(g["show_pct"] for g in model["groups"].values())
    selfcheck.save(con, model)
    f = forecast.build(con, s)
    assert f["status"] in ("no_data", "not_enough_visits", "ok")
    assert not any(a["show_pct"] for a in f["animals"].values())


def _passed(version=None):
    """A stored check that says the percentages are reliable (as the thermometer once made it say)."""
    g = {"config": M.DEFAULT, "cal": {"a": 0.0, "b": 1.0}, "show_pct": True, "checked_hours": 900, "pooled_ok": True,
         "accuracy": {"weeks": 6, "best_hit": 0.9, "all_hit": 0.2, "sits": 200},
         "range": {"half": 0.05, "weeks": 6, "tested_weeks": 4, "held": 4, "coverage": 1.0, "ok": True},
         "recent": {"weeks": 2, "said": 0.2, "seen": 0.2, "ok": True}}
    return {"version": version or selfcheck.MODEL_VERSION, "checked_at": "2026-12-01T00:00:00",
            "checked_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "groups": {"deer_all": dict(g), "doe": dict(g), "any": dict(g)}}


def test_an_upgrade_drops_the_check_that_passed_on_the_thermometer(tmp_path):
    con = make_db(tmp_path / "forecast.db", random_season())
    s = bare(tmp_path)
    assert selfcheck.MODEL_VERSION >= 6
    selfcheck.save(con, _passed(version=5))                 # as the release before stored it
    assert selfcheck.load(con) is None and selfcheck.due(con, s=s)       # ignored, and checked again at once
    f = forecast.build(con, s)
    assert f["self_check"]["pending"]
    for a in f["animals"].values():
        assert not a["show_pct"] and a["accuracy_note"] is None and a["pct_reason"] == "no_location"
        assert all(w["p"] is None and w["pct"] is None for w in a["windows"])


def test_a_stored_pass_shows_nothing_while_a_location_is_missing(tmp_path):
    """The check passed with a location; the owner then cleared it. Until the check has run again (at once, but
    it takes a moment) the stored pass must not show a percentage or a range."""
    con = make_db(tmp_path / "forecast.db", random_season())
    selfcheck.save(con, _passed())
    f = forecast.build(con, bare(tmp_path))
    assert f["location_missing"] and f["animals"]
    for a in f["animals"].values():
        assert not a["show_pct"] and not a["show_range"] and a["range"] is None and a["accuracy_note"] is None
        assert a["pct_reason"] == "no_location" and a["pct_note"] == forecast.PCT_NO_LOCATION


def test_the_check_says_when_a_location_was_missing(tmp_path):
    con = make_db(tmp_path / "forecast.db", random_season())
    assert selfcheck.run(con, bare(tmp_path))["location_missing"] is True
    assert selfcheck.run(con, bare(tmp_path, lat=33.30, lon=-108.45))["location_missing"] is False


# ------------------------------------------------------------------ 5. the fit ran away on a rare animal
def _old_fit(X, y, c=0.5, wt=None, iters=50, offset=None):
    """The fit as it was (plain Newton steps), to show normal inputs give the same answer."""
    n, d = X.shape
    off = np.zeros(n) if offset is None else np.asarray(offset, np.float64)
    wt = np.ones(n) if wt is None else np.asarray(wt, np.float64)
    A = np.hstack([X, np.ones((n, 1))])
    w = np.zeros(d + 1)
    reg = np.full(d + 1, 1 / c)
    reg[-1] = 0
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(A @ w + off)))
        g = A.T @ (wt * (p - y)) + reg * w
        H = (A * (wt * p * (1 - p))[:, None]).T @ A + np.diag(reg) + 1e-9 * np.eye(d + 1)
        step = np.linalg.solve(H, g)
        w -= step
        if np.abs(step).max() < 1e-8:
            break
    return w[:-1], float(w[-1])


def _rare(seed, n=900, k=45, lo=-7.2, hi=-5.5):
    """A rare animal (a bird that shows up in bursts): the model said about 0.2% an hour and 5% happened."""
    rng = np.random.default_rng(seed)
    y = np.zeros(n)
    y[rng.choice(n, k, replace=False)] = 1
    return M.sigmoid(rng.uniform(lo, hi, n)), y


def _loss(z, y, a, b, prior):
    t = a + b * z
    return float(np.sum(np.logaddexp(0, t) - y * t) + (b - 1) ** 2 / (2 * prior))


@pytest.mark.parametrize("seed", range(8))
def test_the_calibration_of_a_rare_animal_doesnt_run_away(seed):
    """Newton's first step from a chance 25 times too low overshot, exp() overflowed (numpy's "overflow encountered
    in exp", seen for birds only) and the calibration came out as a = -6e11: every chance 0. Each step is now
    halved until it doesn't make the fit worse."""
    p, y = _rare(seed)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        cal = M.platt(p, y, prior=0.02)
        said = M.calibrate(p, cal)
    assert abs(cal["a"]) < 50 and abs(cal["b"]) < 50, cal
    assert said.mean() == pytest.approx(y.mean(), abs=1e-3)          # the intercept is free: said = seen on average
    z = M.logit(p)                                                   # and it's the best fit: no nearby one is better
    best = _loss(z, y, cal["a"], cal["b"], 0.02)
    for da, db_ in ((.01, 0), (-.01, 0), (0, .01), (0, -.01)):
        assert _loss(z, y, cal["a"] + da, cal["b"] + db_, 0.02) >= best - 1e-6


def test_the_fit_is_the_same_on_ordinary_inputs():
    rng = np.random.default_rng(0)
    for trial in range(60):
        n, d = int(rng.integers(200, 1500)), int(rng.integers(2, 25))
        X = np.zeros((n, d))
        X[np.arange(n), rng.integers(0, d, n)] = 1
        y = (rng.random(n) < M.sigmoid(-2 + X @ rng.normal(0, 1, d))).astype(float)
        wt = None if trial % 2 else 0.5 ** (rng.random(n) * 3)
        w0, b0 = _old_fit(X, y, 0.5, wt)
        w1, b1 = M.fit(X, y, 0.5, wt)
        assert np.allclose(w0, w1, rtol=0, atol=1e-9) and b0 == pytest.approx(b1, abs=1e-9)
        p = M.sigmoid(X @ w1 + b1)
        for prior in (None, 0.02):
            z = M.logit(p)
            old = _old_fit(z[:, None], y, c=100.0 if prior is None else prior, offset=None if prior is None else z)
            new = M.platt(p, y, prior=prior)
            assert new == {"a": round(old[1], 5), "b": round((0 if prior is None else 1) + float(old[0][0]), 5)}


@pytest.mark.parametrize("z", [[-1e6, -800.0, -710.0, 0.0, 710.0, 800.0, 1e6], [float("-inf"), float("inf")]])
def test_sigmoid_takes_huge_scores_without_a_warning(z):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        p = M.sigmoid(np.array(z))
    assert np.all((p >= 0) & (p <= 1)) and p[0] < 1e-300 and p[-1] == 1.0
    assert M.sigmoid(np.array([-3.0, 0.0, 2.5])).tolist() == (1 / (1 + np.exp(-np.array([-3.0, 0.0, 2.5])))).tolist()


@pytest.mark.parametrize("case", ["all_zero", "all_one", "one_row", "separable", "huge_offset", "zero_weights"])
def test_the_fit_on_junk_never_warns_or_returns_nan(case):
    rng = np.random.default_rng(2)
    n = 1 if case == "one_row" else 300
    X = rng.integers(0, 2, (n, 3)).astype(float)
    y = {"all_zero": np.zeros(n), "all_one": np.ones(n), "one_row": np.ones(n), "separable": X[:, 0].copy(),
         "huge_offset": (rng.random(n) < 0.1).astype(float), "zero_weights": (rng.random(n) < 0.3).astype(float)}[case]
    off = np.full(n, -900.0) if case == "huge_offset" else None
    wt = np.zeros(n) if case == "zero_weights" else None
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        w, b = M.fit(X, y, 0.5, wt, offset=off)
    assert np.all(np.isfinite(w)) and np.isfinite(b)


# ------------------------------------------------------------------ 4. the daily check and the clocks
ZONES = ["UTC", "America/Chicago", "Europe/Berlin", "Asia/Tokyo", "Pacific/Kiritimati", "Pacific/Pago_Pago"]


@pytest.fixture
def process_zone():
    """Sets the zone of the process's own clock (a Docker container runs in UTC; a bare install in the host's)."""
    old = os.environ.get("TZ")

    def set_(name):
        os.environ["TZ"] = name
        time.tzset()
    yield set_
    if old is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = old
    time.tzset()


def _stored(con, s, **kw):
    m = {"version": selfcheck.MODEL_VERSION, "groups": {}, "setup": selfcheck.setup_mark(con, s), **selfcheck.photo_mark(con)}
    m.update(kw)
    selfcheck.save(con, m)


def _utc(ago: timedelta) -> str:
    return (datetime.now(timezone.utc) - ago).isoformat(timespec="seconds")


def _local(zone, ago: timedelta) -> str:
    return (datetime.now(ZoneInfo(zone)) - ago).replace(tzinfo=None).isoformat(timespec="seconds")


@pytest.mark.parametrize("proc", ["UTC", "America/Chicago", "Asia/Tokyo"])
@pytest.mark.parametrize("tz", ZONES)
def test_the_check_is_due_a_day_after_it_ran_in_any_zone(tmp_path, process_zone, proc, tz):
    con = make_db(tmp_path / "forecast.db", random_season(days=3))
    s = bare(tmp_path, tz=tz)
    process_zone(proc)
    selfcheck.save(con, selfcheck.run(con, s))                 # as the server stores it
    m = selfcheck.load(con)
    assert m["checked_utc"].endswith("+00:00") and m["checked_at"] == _local(tz, timedelta(0))[:16] + m["checked_at"][16:]
    assert not selfcheck.due(con, s=s)                         # not at every 10-minute look (east of UTC it was)
    for ago, due in ((timedelta(hours=18, minutes=5), False), (timedelta(hours=23, minutes=55), False),
                     (timedelta(hours=24, minutes=1), True), (timedelta(days=9), True)):
        _stored(con, s, checked_at=_local(tz, ago), checked_utc=_utc(ago))
        assert selfcheck.due(con, s=s) is due, (proc, tz, ago)


@pytest.mark.parametrize("proc", ["UTC", "Asia/Tokyo"])
@pytest.mark.parametrize("tz", ZONES)
def test_a_check_stored_without_utc_is_read_in_the_owners_zone(tmp_path, process_zone, proc, tz):
    """Checks stored before checked_utc existed have only checked_at, in the owner's zone. Read against the
    process's clock it was due after 18 h in America/Chicago and at every look east of UTC."""
    con = make_db(tmp_path / "forecast.db", random_season(days=3))
    s = bare(tmp_path, tz=tz)
    process_zone(proc)
    for ago, due in ((timedelta(minutes=1), False), (timedelta(hours=18, minutes=5), False),
                     (timedelta(hours=23, minutes=55), False), (timedelta(hours=24, minutes=1), True)):
        _stored(con, s, checked_at=_local(tz, ago))
        assert selfcheck.due(con, s=s) is due, (proc, tz, ago)


def test_an_old_check_across_the_clock_change_counts_real_hours(tmp_path, process_zone):
    con = make_db(tmp_path / "forecast.db", random_season(days=3))
    s = bare(tmp_path, tz="America/Chicago")
    process_zone("UTC")
    _stored(con, s, checked_at="2026-10-31T12:00:00")           # noon CDT = 17:00 UTC; the clocks go back that night
    at = lambda hh, mm: datetime(2026, 11, 1, hh, mm, tzinfo=timezone.utc)
    assert not selfcheck.due(con, at(16, 59), s=s)              # 10:59 CST: 23 h 59 min later, not 22 h 59
    assert selfcheck.due(con, at(17, 0), s=s)
    _stored(con, s, checked_at="2026-03-07T12:00:00")           # and forward in spring: noon CST = 18:00 UTC
    assert not selfcheck.due(con, datetime(2026, 3, 8, 17, 59, tzinfo=timezone.utc), s=s)
    assert selfcheck.due(con, datetime(2026, 3, 8, 18, 0, tzinfo=timezone.utc), s=s)


@pytest.mark.parametrize("kw", [
    {"checked_utc": "not a date", "checked_at": "Feb 30"}, {"checked_utc": 12}, {"checked_utc": None, "checked_at": None},
    {}, {"checked_at": ""}, {"checked_at": "2026-02-30T10:00:00"}, {"checked_utc": ["x"]},
    {"checked_utc": "2099-01-01T00:00:00+00:00"},              # a check "from the future" (the clock was set back)
])
def test_junk_check_times_run_the_check_again_without_a_crash(tmp_path, kw):
    con = make_db(tmp_path / "forecast.db", random_season(days=3))
    s = bare(tmp_path)
    _stored(con, s, **kw)
    assert selfcheck.due(con, s=s) is True
    assert selfcheck.due(con) is True


def test_a_utc_time_stored_without_its_zone_is_still_utc(tmp_path, process_zone):
    con = make_db(tmp_path / "forecast.db", random_season(days=3))
    s = bare(tmp_path, tz="Asia/Tokyo")
    process_zone("Asia/Tokyo")
    naive = datetime.now(timezone.utc).replace(tzinfo=None)
    _stored(con, s, checked_utc=(naive - timedelta(hours=2)).isoformat(timespec="seconds"), checked_at="junk")
    assert not selfcheck.due(con, s=s)
    _stored(con, s, checked_utc=(naive - timedelta(hours=25)).isoformat(timespec="seconds"), checked_at="junk")
    assert selfcheck.due(con, s=s)


# ------------------------------------------------------------------ 3. a location change checks again at once
ADMIN = {"Authorization": "Bearer test-token"}
HERE = {"lat": 33.30, "lon": -108.45}
GONE = {"lat": None, "lon": None}


@pytest.fixture
def client(service):
    from fastapi.testclient import TestClient
    from chforecast.api import create_app
    return TestClient(create_app(service))


def _calls(service, monkeypatch):
    calls = []
    monkeypatch.setattr(service, "request_forecast", lambda *a, **k: calls.append("forecast"))
    real = service.request_selfcheck
    monkeypatch.setattr(service, "request_selfcheck",
                        lambda urgent=False: (calls.append("selfcheck!" if urgent else "selfcheck"), real(urgent)))
    return calls


def _change(client, what, body):
    if what == "default":
        return client.put("/web/api/admin/settings", headers=ADMIN, json=body)
    return client.patch("/api/v1/properties/1", headers=ADMIN, json=body)


@pytest.mark.parametrize("what", ["default", "property"])
def test_setting_moving_and_clearing_a_location_each_ask_for_the_check_at_once(client, service, monkeypatch, what):
    """From an owner's real start: nothing saved in Location & time. Not only the forecast is built again: the
    self-check is asked for as urgent (it doesn't wait for queued photos)."""
    assert not service.settings.has_location
    calls = _calls(service, monkeypatch)
    for body in (HERE, {"lat": 33.45, "lon": -108.45}, *([GONE] if what == "default" else [])):   # set, move, clear (a property's can't be)
        calls.clear()
        service._selfcheck_urgent.clear()
        service._selfcheck_wanted.clear()
        r = _change(client, what, body)
        assert r.status_code == 200, r.text
        assert "forecast" in calls and "selfcheck!" in calls, (what, body, calls)
        assert service._selfcheck_urgent.is_set() and service._selfcheck_wanted.is_set()


@pytest.mark.parametrize("what,body", [("default", HERE), ("default", GONE), ("property", HERE)],
                         ids=["set-default", "clear-default", "set-property"])
def test_the_check_really_runs_after_a_location_change_with_photos_queued(client, service, monkeypatch, what, body):
    import threading
    from chforecast import pipeline, service as svc_mod
    if body is GONE:                                                   # something to clear
        assert _change(client, what, HERE).status_code == 200
    with service.writer() as con:                                      # a fresh check of this version is stored
        selfcheck.save(con, {"version": selfcheck.MODEL_VERSION, "checked_at": db.now_local(service.settings.zone),
                             "checked_utc": _utc(timedelta(0)), "groups": {},
                             "setup": selfcheck.setup_mark(con, service.settings), **selfcheck.photo_mark(con)})
        assert not selfcheck.due(con, s=service.settings)
    service._selfcheck_urgent.clear()
    service._selfcheck_wanted.clear()
    monkeypatch.setattr(svc_mod, "SELFCHECK_DELAY", 0)
    monkeypatch.setattr(svc_mod, "SELFCHECK_WAKE", 600)                # only a request wakes it
    monkeypatch.setattr(pipeline, "queue_counts", lambda con: {"queued": 500})
    ran = threading.Event()
    real_run = selfcheck.run
    monkeypatch.setattr(selfcheck, "run", lambda con, s: (ran.set(), real_run(con, s))[1])
    t = threading.Thread(target=service._selfcheck_loop, daemon=True)
    t.start()
    try:
        time.sleep(0.3)
        assert not ran.is_set()                                        # nothing changed: it waits for its day
        assert _change(client, what, body).status_code == 200
        assert ran.wait(10)                                            # at once, with 500 photos still queued
    finally:
        service._stop.set()
        service._selfcheck_wake.set()
        t.join(10)
    assert not t.is_alive()


def test_a_missed_signal_is_caught_by_the_stored_setup(tmp_path):
    """Belt and braces: a location that changed while the server was off (a restore, a hand edit, .env) is seen at
    the check's next look, from the hash of the setup stored with it."""
    con = make_db(tmp_path / "forecast.db", random_season(days=10))
    s0 = bare(tmp_path)
    selfcheck.save(con, selfcheck.run(con, s0))
    assert not selfcheck.due(con, s=s0)
    s1 = bare(tmp_path, **HERE)
    assert selfcheck.due(con, s=s1)                                    # the default location was set
    selfcheck.save(con, selfcheck.run(con, s1))
    assert not selfcheck.due(con, s=s1)
    with con:
        con.execute("UPDATE properties SET lat = 36.07, lon = -84.87 WHERE property_id = 1")
    assert selfcheck.due(con, s=s1)                                    # the property got its own
    selfcheck.save(con, selfcheck.run(con, s1))
    with con:
        con.execute("UPDATE properties SET lat = NULL, lon = NULL")
    assert selfcheck.due(con, s=s1)                                    # ... and lost it
    selfcheck.save(con, selfcheck.run(con, s1))
    assert selfcheck.due(con, s=s0)                                    # the default was cleared


# ------------------------------------------------------------------ 2. a steady camera that counted for nothing
SD_LAST = START + timedelta(days=50, hours=7, minutes=40)        # Nov 9: the SD card hasn't been pulled since


def two_cameras(seed=4, cell_from=53, cell_to=DAYS):
    """The busy SD-card camera's photos stop on day 50 (its card is still in the woods). The cellular camera was
    put up on day 53 and sends a photo every few hours: every one of its photos is newer than the card's last."""
    sd = [x for x in random_season(seed=seed, cam="sd") if x[1] < SD_LAST] + [("sd", SD_LAST, "doe", 48)]
    rng = np.random.default_rng(seed + 1)
    cell = [("cell", START + timedelta(days=cell_from, hours=5 * k, minutes=int(rng.integers(0, 60))),
             "doe" if rng.random() < 0.5 else None, None) for k in range(int((cell_to - cell_from) * 24 / 5))]
    return sd + cell


def test_the_cutoff_and_the_hours_left_out_are_in_the_payload(tmp_path):
    con = make_db(tmp_path / "forecast.db", two_cameras())
    s = bare(tmp_path, lat=33.30, lon=-108.45)
    p, = M.gather(con, s, all_cams(con))
    cut = SD_LAST.replace(minute=0)
    assert p.until == cut
    left = [h for h in p.act if h > cut]
    assert len(left) > 300 and M.left_out(p) == (len(left), 1)       # the cellular camera's every hour
    model = selfcheck.run(con, s)
    assert model["checked_through"] == cut.strftime(ISO)
    assert model["hours_left_out"] == len(left) and model["cameras_left_out"] == 1
    assert all(g["checked_hours"] <= len(p.act) - len(left) for g in model["groups"].values())
    selfcheck.save(con, model)
    f = forecast.build(con, s)
    assert f["data_as_of"] > f["fit_through"] == cut.strftime(ISO)   # the newest photo is later than what counts
    assert f["fit_hours_left_out"] == len(left) and f["cameras_left_out"] == 1
    assert f["fit_hours"] == len(p.act)                              # still every running hour, as before
    pr, = f["properties"]
    assert (pr["fit_through"], pr["fit_hours_left_out"], pr["cameras_left_out"]) == (cut.strftime(ISO), len(left), 1)
    assert f["self_check"]["checked_through"] == cut.strftime(ISO) and f["self_check"]["hours_left_out"] == len(left)
    note = "Checked through Nov 9, when one camera’s photos stop (likely a card not pulled yet). Newer photos from 1 camera count after the next card pull."
    assert f["fit_note"] == note
    assert f"{pr['name']}: {note}" in f["notes"]
    assert not any("as of" in n.lower() for n in f["notes"])
    assert json.dumps(f)                                             # plain JSON all the way down


def test_nothing_is_left_out_when_every_camera_reports(tmp_path):
    con = make_db(tmp_path / "forecast.db", random_season())
    s = bare(tmp_path, lat=33.30, lon=-108.45)
    model = selfcheck.run(con, s)
    assert model["hours_left_out"] == 0 and model["cameras_left_out"] == 0
    last = max(M.gather(con, s, {"cam1"})[0].act)
    assert model["checked_through"] == last.strftime(ISO)
    selfcheck.save(con, model)
    f = forecast.build(con, s)
    assert f["fit_through"] is None and f["fit_hours_left_out"] == 0 and f["cameras_left_out"] == 0
    assert f["fit_note"] is None and f["properties"][0]["fit_through"] is None
    assert not any("card pull" in n for n in f["notes"])


def test_the_accuracy_note_drops_your_last_when_newer_photos_wait():
    acc = {"weeks": 6, "best_hit": 0.31, "all_hit": 0.21}
    assert selfcheck.accuracy_note(acc, "Any deer") == (
        "Checked against your last 6 weeks of photos: the sits it rated best had a deer visit 31% of the time, "
        "against 21% for a usual sit.")
    assert selfcheck.accuracy_note(acc, "Any deer", through="2026-11-09T07:00:00") == (
        "Checked against 6 weeks of your photos: the sits it rated best had a deer visit 31% of the "
        "time, against 21% for a usual sit.")
    for none in ("", None, 0):                                       # nothing left out: the usual wording
        assert selfcheck.accuracy_note(acc, "Any deer", through=none).startswith("Checked against your last 6 weeks")


def test_the_forecast_words_the_accuracy_with_the_cutoff(tmp_path):
    con = make_db(tmp_path / "forecast.db", two_cameras())
    s = bare(tmp_path, lat=33.30, lon=-108.45)
    m = _passed()
    m.update(checked_through=SD_LAST.replace(minute=0).strftime(ISO), hours_left_out=400, cameras_left_out=1,
             setup=selfcheck.setup_mark(con, s), **selfcheck.photo_mark(con))
    selfcheck.save(con, m)
    a = forecast.build(con, s)["animals"]["deer_all"]
    assert a["show_pct"] and a["accuracy_note"].startswith("Checked against 6 weeks of your photos:")
    # round 4 (R4-7): while a cutoff note is shown right under it (a camera here waits: fit_through), the accuracy
    # note never says "your last N weeks", whatever the stored check says about its own end (this test expected
    # "your last 6 weeks" in these cases before)
    last = lambda: (forecast.build(con, s)["fit_note"] is not None and forecast.build(con, s)["animals"]["deer_all"][
        "accuracy_note"].startswith("Checked against 6 weeks of your photos:"))
    # the check ran to the newest day at another property
    m.update(checked_through=forecast.build(con, s)["data_as_of"])
    selfcheck.save(con, m)
    assert last()
    for junk in (12, None, "", ["x"]):                       # a junk date stored: the plain wording
        m.update(checked_through=junk)
        selfcheck.save(con, m)
        assert last()
    m.update(checked_through=SD_LAST.strftime(ISO), hours_left_out=0, cameras_left_out=0)
    selfcheck.save(con, m)
    assert last()


@pytest.mark.parametrize("n_cell", [1, 3])
def test_several_cameras_left_out_are_counted(tmp_path, n_cell):
    ph = two_cameras()
    for k in range(1, n_cell):
        ph += [(f"cell{k}", t + timedelta(minutes=1), lab, temp) for c, t, lab, temp in two_cameras() if c == "cell"]
    con = make_db(tmp_path / "forecast.db", ph)
    f = forecast.build(con, bare(tmp_path, lat=33.30, lon=-108.45))
    assert f["cameras_left_out"] == n_cell
    assert ("Newer photos from 1 camera count" if n_cell == 1 else f"Newer photos from {n_cell} cameras count") in f["fit_note"]


def test_a_selection_without_the_waiting_camera_has_no_cutoff(tmp_path):
    """Picking the steady camera on its own: its hours all count for its own forecast (no card to wait for)."""
    con = make_db(tmp_path / "forecast.db", two_cameras())
    f = forecast.build(con, bare(tmp_path, lat=33.30, lon=-108.45), cameras=["cell"])
    assert f["fit_through"] is None and f["fit_hours_left_out"] == 0 and f["fit_note"] is None


def test_two_properties_name_the_one_that_waits(tmp_path):
    ph = two_cameras() + random_season(seed=9, cam="far")
    con = make_db(tmp_path / "forecast.db", ph)
    with con:
        con.execute("INSERT INTO properties (property_id, name, created_at) VALUES (2, 'Back forty', '2026-01-01T00:00:00')")
        con.execute("UPDATE cameras SET property_id = 2 WHERE camera = 'far'")
    s = bare(tmp_path, lat=33.30, lon=-108.45)
    f = forecast.build(con, s)
    by = {p["property_id"]: p for p in f["properties"]}
    assert by[2]["fit_through"] is None and by[2]["fit_hours_left_out"] == 0
    assert by[1]["fit_through"] == f["fit_through"] and by[1]["fit_hours_left_out"] == f["fit_hours_left_out"] > 0
    assert f["fit_note"].startswith(by[1]["name"] + ": Checked through Nov 9")
    model = selfcheck.run(con, s)                 # the check went on at the other property: its latest hour
    assert model["checked_through"] > f["fit_through"] and model["hours_left_out"] == f["fit_hours_left_out"]


def test_a_share_key_sees_counts_and_dates_only(tmp_path):
    """Hunting-law rule: nothing about where a camera is. The new fields are a date, two counts and a sentence."""
    con = make_db(tmp_path / "forecast.db", two_cameras())
    with con:
        con.execute("UPDATE cameras SET lat = 33.3123, lon = -108.4567")
    f = forecast.build(con, bare(tmp_path))
    blob = json.dumps({k: f[k] for k in ("fit_through", "fit_hours_left_out", "cameras_left_out", "fit_note", "notes")})
    assert "33.3" not in blob and "108.4" not in blob and "sd" not in f["fit_note"] and "cell" not in f["fit_note"]


def test_a_future_dated_photo_doesnt_move_the_cutoff(tmp_path):
    con = make_db(tmp_path / "forecast.db", two_cameras() + [("cell", datetime(2099, 1, 1, 6), "doe", None)])
    f = forecast.build(con, bare(tmp_path, lat=33.30, lon=-108.45))
    assert f["fit_through"] == SD_LAST.replace(minute=0).strftime(ISO) and f["data_as_of"] < "2027"


# ------------------------------------------------------------------ the reviewer's failing tests (R3, R7, R8), adopted
def _add(con, camera, ts, temp=None, n=[0]):
    n[0] += 1
    t = ts.strftime(ISO)
    con.execute("INSERT OR IGNORE INTO cameras (camera, name, created_at) VALUES (?, ?, ?)", (camera, camera, t))
    return con.execute("INSERT INTO photos (path, size, status, camera, cam_time, ts, temp_f, queued_at, processed_at) "
                       "VALUES (?, 1, 'done', ?, ?, ?, ?, ?, ?)", (f"{camera}/r{n[0]}.jpg", camera, t, t, temp, t, t)).lastrowid


def test_a_camera_with_a_future_clock_doesnt_make_a_fresh_check_outdated(service):
    """R3: a camera whose clock is a year ahead, with as many photos as the rest, is left out of what the check saw
    and of what has grown since, so a fresh check isn't out of date at once (and "Checking…" for good)."""
    now = datetime.now().replace(microsecond=0)
    with service.writer() as con:
        for i in range(250):
            _add(con, "good", now - timedelta(days=30, minutes=7 * i))
            _add(con, "wrongclock", now + timedelta(days=400, minutes=7 * i))
        s = service.settings
        fresh = {"version": selfcheck.MODEL_VERSION, "checked_at": db.now_local(s.zone), "checked_utc": _utc(timedelta(0)),
                 "groups": {}, "setup": selfcheck.setup_mark(con, s), **selfcheck.photo_mark(con)}
        assert fresh["photo_count"] == 250 and fresh["photo_max_ts"] < (now + timedelta(days=2)).strftime(ISO)
        assert not selfcheck.outdated(con, fresh) and not selfcheck.grown(con, fresh) and not selfcheck.late_photos(con, fresh)
        selfcheck.save(con, fresh)
        assert not selfcheck.due(con, s=s)
        for i in range(300):                                # more wrong-clock photos arrive: still not "grown"
            _add(con, "wrongclock", now + timedelta(days=500, minutes=7 * i))
        assert not selfcheck.outdated(con, fresh) and not selfcheck.due(con, s=s)
        real = selfcheck.run(con, s)                        # and the real check stores the same marks
        assert real["photo_count"] == 250 and not selfcheck.outdated(con, real)


def test_camera_temperature_alone_doesnt_tell_the_model_which_hours_had_photos(service):
    """R7: a photo at 6 and at 18 every day, each with the camera's temperature, and no location."""
    t0 = datetime.now().replace(minute=0, second=0, microsecond=0) - timedelta(days=40)
    with service.writer() as con:
        for d in range(38):
            for h in (6, 18):
                _add(con, "cam", t0 + timedelta(days=d, hours=h, minutes=5), temp=41)
        p = M.gather(con, service.settings, {"cam"})[0]
    assert not p.rec and len(p.act) > 800
    assert not hasattr(p, "cam_temp")
    assert not any(r["temp"] is not None or r["tanom"] is not None for r in p.rows)


def test_the_waiting_cutoff_is_in_the_payload(service):
    """R8: the cutoff is a field, not only a sentence, next to data_as_of (still the newest photo)."""
    t0 = datetime.now().replace(minute=0, second=0, microsecond=0) - timedelta(days=60)
    with service.writer() as con:
        for d in range(30):                                            # the busy SD-card camera: stops 30 days ago
            for h in (5, 6, 7, 17, 18, 19):
                _add(con, "sd", t0 + timedelta(days=d, hours=h))
        for d in range(0, 59, 2):                                      # the steady motion camera: still going
            _add(con, "cell", t0 + timedelta(days=d, hours=12))
        p = M.gather(con, service.settings, {"sd", "cell"})[0]
        assert p.until is not None
        f = forecast.build(con, service.settings)
    assert f["fit_through"] == p.until.strftime(ISO) < f["data_as_of"]
    assert f["fit_hours_left_out"] == sum(h > p.until for h in p.act) > 0 and f["cameras_left_out"] == 1
    assert f["fit_note"].startswith("Checked through ") and "1 camera count after the next card pull" in f["fit_note"]


def test_the_web_app_shows_the_cutoff_in_the_servers_words():
    """Under the best sits and in How it works: fit_note as sent (escaped), and the hours actually used."""
    from pathlib import Path
    js = (Path(forecast.__file__).parent / "webapp" / "app.js").read_text()
    assert "const fitNoteHtml = () => F && F.fit_note ? '<p class=\"note fitnote\">' + esc(F.fit_note)" in js
    assert '+ "</p>" + fitNoteHtml() : ""));' in js
    assert "(F.fit_hours - (F.fit_hours_left_out || 0)).toLocaleString()" in js
    assert '(F && F.fit_note ? esc(F.fit_note) + " " : "")' in js


# ------------------------------------------------------------------ review round 2
def _weather(con, s, hours, temp):
    point = M.gather(con, s, all_cams(con))[0].pl.point
    with con:
        con.executemany("INSERT OR REPLACE INTO weather_hourly (point, ts, temp_f) VALUES (?, ?, ?)",
                        [(point, h.strftime(ISO), temp(h)) for h in hours])


def test_the_season_logs_best_temperature_uses_stored_weather_only(tmp_path):
    """R2-2. No weather: no best temperature and a plain reason. Weather for part of the season: worked out on
    those hours only, whatever the camera's own thermometer said."""
    from chforecast import web
    con = make_db(tmp_path / "forecast.db", random_season())          # every photo has a camera temperature
    for s in (bare(tmp_path), bare(tmp_path, lat=33.30, lon=-108.45)):
        out = web.season(con, s)
        assert out["summary"] and all(r["best_temp"] is None for r in out["summary"])
        assert out["temp_note"].startswith("No best temperature: it needs the weather for the hours your cameras ran")
        assert "Settings → Location & time" in out["temp_note"]
    s = bare(tmp_path, lat=33.30, lon=-108.45)
    hours = [START + timedelta(hours=k) for k in range(30 * 24)]
    _weather(con, s, hours, lambda h: 45.0 if h.day % 2 else None)    # a null from the provider every other day
    out = web.season(con, s)
    assert out["temp_note"] is None and {r["best_temp"] for r in out["summary"]} == {"40s"}
    empty = web.season(make_db(tmp_path / "empty.db", [], cams={"cam1"}), s)
    assert empty["summary"] == [] and empty.get("temp_note") is None  # nothing to explain with no photos


def test_the_patterns_table_says_why_theres_no_temperature():
    from pathlib import Path
    js = (Path(forecast.__file__).parent / "webapp" / "app.js").read_text()
    assert '(S.temp_note ? " " + esc(S.temp_note) : "") + "</p>"' in js


def _mixed(tmp_path, third=False):
    """Property 1 has its own location, "Back forty" has none (no default, no camera spots); third: "Ridge" has one."""
    ph = random_season(seed=7, cam="a1") + random_season(seed=8, cam="b1") + (random_season(seed=9, cam="c1") if third else [])
    con = make_db(tmp_path / "forecast.db", ph)
    with con:
        con.execute("UPDATE properties SET lat = 33.30, lon = -108.45 WHERE property_id = 1")
        con.execute("INSERT INTO properties (property_id, name, created_at) VALUES (2, 'Back forty', '2026-01-01T00:00:00')")
        con.execute("UPDATE cameras SET property_id = 2 WHERE camera = 'b1'")
        if third:
            con.execute("INSERT INTO properties (property_id, name, lat, lon, created_at) VALUES (3, 'Ridge', 33.31, -108.45, "
                        "'2026-01-01T00:00:00')")
            con.execute("UPDATE cameras SET property_id = 3 WHERE camera = 'c1'")
    return con


def _scores(m):
    return {g: (v["show_pct"], v["scores"], v["checked_hours"]) for g, v in m["groups"].items()}


def test_a_property_without_a_location_is_left_out_of_the_check_not_the_others(tmp_path):
    """R2-1: the check scores the located property exactly as if the other one weren't there."""
    con = _mixed(tmp_path)
    s = bare(tmp_path)
    m = selfcheck.run(con, s)
    assert m["location_missing"] is True and m["checked_props"] == [1]
    (tmp_path / "alone").mkdir()
    alone = make_db(tmp_path / "alone" / "forecast.db", random_season(seed=7, cam="a1"))
    with alone:
        alone.execute("UPDATE properties SET lat = 33.30, lon = -108.45 WHERE property_id = 1")
    m1 = selfcheck.run(alone, bare(tmp_path / "alone"))
    assert m1["location_missing"] is False and m1["checked_props"] == [1]
    assert _scores(m) == _scores(m1)
    # nothing located at all: scored, never shown
    with con:
        con.execute("UPDATE properties SET lat = NULL, lon = NULL")
    m0 = selfcheck.run(con, s)
    assert m0["checked_props"] == [] and m0["location_missing"] and not any(g["show_pct"] for g in m0["groups"].values())


def test_the_located_property_shows_its_percentage_and_the_other_is_named(tmp_path):
    con = _mixed(tmp_path)
    s = bare(tmp_path)
    selfcheck.save(con, dict(_passed(), checked_props=[1], location_missing=True, setup=selfcheck.setup_mark(con, s),
                             **selfcheck.photo_mark(con)))
    own = forecast.build(con, s, cameras=["a1"])                       # the located property on its own
    assert not own["location_missing"]
    a = own["animals"]["deer_all"]
    assert a["show_pct"] and a["pct_reason"] is None and a["pct_note"] is None
    every = forecast.build(con, s)                                     # All cameras: named, with the way out
    name1 = next(p["name"] for p in every["properties"] if p["property_id"] == 1)
    for a in every["animals"].values():
        assert not a["show_pct"] and not a["show_range"] and a["pct_reason"] == "no_location"
        assert a["pct_note"] == (
            "No location for Back forty: set it in Settings → Location & time for sunrise, sunset and weather. Until "
            f"then the percentages can’t be checked there; pick {name1} alone to see the percentages checked so far. "
            "Better or worse than usual is still a rough guide.")
    far = forecast.build(con, s, cameras=["b1"])                       # the one without: the plain single note
    assert all(a["pct_note"] == forecast.PCT_NO_LOCATION and a["pct_reason"] == "no_location" for a in far["animals"].values())


def test_the_real_check_never_sends_the_owner_in_a_circle(tmp_path):
    """With the real check's own result (random hours never pass): looking at the located property alone never
    says "pick All cameras", and All cameras names the property that needs a location."""
    con = _mixed(tmp_path)
    s = bare(tmp_path)
    selfcheck.save(con, selfcheck.run(con, s))
    own = forecast.build(con, s, cameras={"a1"})
    assert not own["location_missing"]
    for a in own["animals"].values():
        assert a["pct_note"] != forecast.PCT_NOTE_PART and "All cameras" not in (a["pct_note"] or "")
        assert a["pct_reason"] in ("not_reliable", "more_weeks")      # the check's own verdict on this property
    assert all("Back forty" in a["pct_note"] for a in forecast.build(con, s)["animals"].values())


def test_a_part_of_the_located_cameras_is_told_about_the_location_without_a_name(tmp_path):
    con = _mixed(tmp_path, third=True)
    s = bare(tmp_path)
    selfcheck.save(con, dict(_passed(), checked_props=[1, 3], location_missing=True, setup=selfcheck.setup_mark(con, s),
                             **selfcheck.photo_mark(con)))
    part = forecast.build(con, s, cameras=["a1"])["animals"]["deer_all"]
    assert not part["show_pct"] and part["pct_note"] == forecast.PCT_NOTE_PART_LOC
    assert "location" in part["pct_note"] and "Back forty" not in part["pct_note"] and "All cameras" not in part["pct_note"]
    both = forecast.build(con, s, cameras=["a1", "c1"])["animals"]["deer_all"]      # every located property: checked
    assert both["show_pct"] and both["pct_note"] is None
    every = forecast.build(con, s)["animals"]["deer_all"]
    assert not every["show_pct"] and "No location for Back forty" in every["pct_note"] and "Ridge alone" in every["pct_note"]
    with con:                                                          # two without one: "them", both named
        con.execute("UPDATE properties SET lat = NULL, lon = NULL WHERE property_id = 3")
    two = forecast.build(con, s)["animals"]["deer_all"]["pct_note"]
    assert two.startswith("No location for Back forty and Ridge: set them in Settings → Location & time")


def test_a_check_stored_without_checked_props_keeps_the_old_rule(tmp_path):
    con = make_db(tmp_path / "forecast.db", two_cameras())
    s = bare(tmp_path, lat=33.30, lon=-108.45)
    selfcheck.save(con, dict(_passed(), setup=selfcheck.setup_mark(con, s), **selfcheck.photo_mark(con)))
    assert forecast.build(con, s)["animals"]["deer_all"]["show_pct"]
    one = forecast.build(con, s, cameras=["sd"])["animals"]["deer_all"]
    assert not one["show_pct"] and one["pct_note"] == forecast.PCT_NOTE_PART
    for junk in ("x", 5, {"a": 1}, None):                              # junk stored: the old rule, never a crash
        selfcheck.save(con, dict(_passed(), checked_props=junk, setup=selfcheck.setup_mark(con, s), **selfcheck.photo_mark(con)))
        assert forecast.build(con, s)["animals"]["deer_all"]["show_pct"]


def test_the_web_app_shows_the_naming_note_with_the_fix_button():
    from pathlib import Path
    js = (Path(forecast.__file__).parent / "webapp" / "app.js").read_text()
    assert '/^No location for /.test(m.pct_note) ? esc(m.pct_note) + \' <a class="btn bannerbtn" href="#settings/location">Set the location</a>\' : locFixHtml()' in js


def test_a_scoped_view_gets_no_cutoff_from_cameras_outside_it(tmp_path):
    """R2-4: self_check.checked_through is the whole server's; a selection the check didn't score as such (one
    camera, a share key's cameras) gets null and 0, as its own fit_through says."""
    con = make_db(tmp_path / "forecast.db", two_cameras())
    s = bare(tmp_path, lat=33.30, lon=-108.45)
    selfcheck.save(con, selfcheck.run(con, s))
    cut = SD_LAST.replace(minute=0).strftime(ISO)
    assert forecast.build(con, s)["self_check"]["checked_through"] == cut           # every camera: its own cutoff
    for cams in (["cell"], ["sd"]):
        f = forecast.build(con, s, cameras=cams)
        assert f["self_check"]["checked_through"] is None and f["self_check"]["hours_left_out"] == 0
        assert SD_LAST.strftime("%Y-%m-%dT%H") not in json.dumps(f["self_check"])
    assert forecast.build(con, s, cameras=["cell"])["fit_through"] is None
    with con:                                                                       # no check stored yet: no crash
        con.execute("DELETE FROM meta WHERE key = ?", (selfcheck.MODEL_META,))
    assert forecast.build(con, s, cameras=["cell"])["self_check"]["pending"]
