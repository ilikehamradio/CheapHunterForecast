"""Review round 2 of fix/realdata-bugs: attempts to break the fixes. Tests marked FAILS show a remaining problem;
the others are the reviewer's own confirmations (they pass). Made-up data only."""
import json
import warnings
from datetime import timedelta

import numpy as np
import pytest

from chforecast import db, fcmodel as M, forecast, selfcheck
from chforecast.config import Settings
from tests.test_realdata_bugs import START, all_cams, bare, make_db, random_season, two_cameras, SD_LAST


def old_fit(X, y, c=0.5, wt=None, iters=50, offset=None):
    """The fit as it was on work/next (bfdc539), for comparing."""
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


# confirmation: 300 ordinary fits (one-hot facts, rates 1-30%, with and without weights and a calibration-style
# offset) come out the same as before, to 1e-9
@pytest.mark.parametrize("seed", range(6))
def test_ordinary_fits_are_unchanged(seed):
    rng = np.random.default_rng(seed)
    for k in range(50):
        n, d = int(rng.integers(200, 3000)), int(rng.integers(3, 25))
        X = (rng.random((n, d)) < 0.2).astype(float)
        y = (rng.random(n) < rng.uniform(0.01, 0.3) * (1 + X[:, 0])).astype(float)
        wt = rng.uniform(0.1, 1, n) if k % 2 else None
        off = rng.normal(0, 1, n) if k % 3 == 0 else None
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            w0, b0 = old_fit(X, y, 0.5, wt, offset=off)
            w1, b1 = M.fit(X, y, 0.5, wt, offset=off)
        assert np.allclose(w0, w1, atol=1e-9) and abs(b0 - b1) < 1e-9, (seed, k)


def three_props(tmp_path):
    """Two properties; A has its own location, B has none; no default location, no camera spots."""
    ph = random_season(seed=7, cam="a1") + random_season(seed=8, cam="b1")
    con = make_db(tmp_path / "forecast.db", ph)
    with con:
        con.execute("UPDATE properties SET lat = 33.30, lon = -108.45 WHERE property_id = 1")
        pid = con.execute("INSERT INTO properties (name, created_at) VALUES ('Back forty', '2026-01-01')").lastrowid
        con.execute("UPDATE cameras SET property_id = ? WHERE camera = 'b1'", (pid,))
    return con


# FAILS (Medium): one property with no location takes the % away from a property that has one. The stored check
# marks every animal show_pct False (run(): located = all(...)), so even a look at the located property alone
# (which has sun times and could have weather) gets none, and there the reason reads "not_reliable" or
# "more_weeks", not the real cause: another property's missing location.
def test_a_located_property_isnt_called_unreliable_because_another_has_no_location(tmp_path):
    con = three_props(tmp_path)
    s = bare(tmp_path)
    m = selfcheck.run(con, s)
    assert m["location_missing"]
    selfcheck.save(con, m)
    f = forecast.build(con, s, cameras={"a1"})                # the located property on its own
    assert not f["location_missing"]
    # (adapted when fixed: the located property is now checked on its own, so with these random hours its real
    # verdict is "not reliable" or "more weeks"; what must not happen is "pick All cameras", which led in a circle)
    notes = " ".join(a["pct_note"] or "" for a in f["animals"].values())
    assert "All cameras" not in notes and m["checked_props"] == [1], notes[:200]
    assert all("Back forty" in a["pct_note"] for a in forecast.build(con, s)["animals"].values())


# FAILS (Low): a share key scoped to the camera that keeps running is told, in self_check, the hour the check
# stopped at: the last photo of a camera outside its scope (the server-wide check's cutoff).
def test_a_scoped_view_doesnt_learn_an_out_of_scope_cameras_last_photo(tmp_path):
    con = make_db(tmp_path / "forecast.db", two_cameras())
    s = bare(tmp_path, lat=33.30, lon=-108.45)
    selfcheck.save(con, selfcheck.run(con, s))
    f = forecast.build(con, s, cameras={"cell"})              # what a key limited to the cellular camera gets
    assert f["fit_through"] is None                            # nothing waits inside its own scope
    blob = json.dumps(f["self_check"])
    assert SD_LAST.strftime("%Y-%m-%dT%H") not in blob, f["self_check"]


# confirmation: with weather stored for only part of the season, "temperature known" follows the stored weather,
# never the photos
def test_partial_weather_follows_the_weather_not_the_photos(tmp_path):
    ph = random_season(seed=12)
    con = make_db(tmp_path / "forecast.db", ph)
    s = bare(tmp_path, lat=33.30, lon=-108.45)
    p, = M.gather(con, s, {"cam1"})
    point = p.pl.point
    half = [h for h in p.act if h < START + timedelta(days=35)]
    with con:
        con.executemany("INSERT INTO weather_hourly (point, ts, temp_f, final) VALUES (?, ?, 45, 1)",
                        [(point, h.strftime("%Y-%m-%dT%H:00")) for h in half])
    p, = M.gather(con, s, {"cam1"})
    known = {h for h, r in zip(p.act, p.rows) if r["temp"] is not None}
    assert known == set(half)


# FAILS (Medium; the author's open item): the season log's "best temperature" still falls back to the camera's
# thermometer. With no weather stored its "hours the cameras ran" at a temperature are only hours with a photo,
# so the band the wind set the camera off least in wins: here deer come at random, the same in every band.
def test_the_season_logs_best_temperature_needs_real_exposure(tmp_path):
    from chforecast import web
    rng = np.random.default_rng(1)
    ph = []
    for h in range(70 * 24):
        t = START + timedelta(hours=h, minutes=5)
        cold = (h // 24) % 2 == 0                               # every other day is a cold one
        if rng.random() < 0.10:
            ph.append(("cam1", t, "doe", 25 if cold else 65))
        elif not cold and rng.random() < 0.30:                  # warm days: the wind sets it off a lot
            ph.append(("cam1", t, None, 65))
    con = make_db(tmp_path / "forecast.db", ph)
    out = web.season(con, bare(tmp_path))
    blob = json.dumps(out)
    assert '"best_temp": "' not in blob.replace("null", ""), [x for x in blob.split('"best_temp"')[1:3]]
